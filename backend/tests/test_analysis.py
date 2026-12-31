import json
from pathlib import Path

import pytest
from conftest import commit_files, git
from typer.testing import CliRunner

from changeripple.analysis import analyze
from changeripple.cli.main import app
from changeripple.core.model import Analysis, AnalysisStatus
from changeripple.vcs.git import GitRepo

BASE: dict[str, str | None] = {
    "app/__init__.py": "",
    "app/pricing.py": "def discount(p):\n    return p * 0.9\n\ndef tax(p):\n    return p\n",
    "app/cart.py": "from app.pricing import discount\ndef total(p):\n    return discount(p)\n",
    "tests/test_cart.py": "from app.cart import total\ndef test_total():\n    assert total(1)\n",
}


def run(repo: Path, files: dict[str, str | None], base: dict[str, str | None] = BASE) -> Analysis:
    commit_files(repo, base)
    git(repo, "checkout", "-q", "-b", "feature")
    commit_files(repo, files)
    return analyze(GitRepo(repo), "main", "feature")


def changes(result: Analysis) -> dict[str, str]:
    return {c.id: c.kind.value for c in result.changes}


def impacted(result: Analysis) -> list[str]:
    return [i.id for i in result.impacted]


def test_a_change_reaches_its_callers_and_tests(repo: Path) -> None:
    result = run(
        repo, {"app/pricing.py": "def discount(p):\n    return p\n\ndef tax(p):\n    return p\n"}
    )

    assert result.status is AnalysisStatus.ASSESSED
    assert changes(result) == {"app/pricing.py#discount:function": "body changed"}
    assert impacted(result) == [
        "app/cart.py#total:function",
        "tests/test_cart.py#test_total:test",
    ]
    assert [(e.file, e.line) for e in result.impacted[1].path] == [
        ("app/cart.py", 3),
        ("tests/test_cart.py", 3),
    ]


def test_kinds_of_change(repo: Path) -> None:
    result = run(
        repo,
        {
            "app/pricing.py": "def discount(p, rate=1):\n    return p * 0.9\n\n"
            "def vat(p):\n    return p\n\nLIMIT = 5\n",
        },
    )

    assert changes(result) == {
        "app/pricing.py#discount:function": "signature changed",
        "app/pricing.py#vat:function": "renamed",
        "app/pricing.py#LIMIT:variable": "added",
    }


def test_a_deleted_function_still_shows_who_used_it(repo: Path) -> None:
    result = run(repo, {"app/pricing.py": "def tax(p):\n    return p\n"})

    assert changes(result) == {"app/pricing.py#discount:function": "deleted"}
    assert "tests/test_cart.py#test_total:test" in impacted(result)
    assert [(u.file, u.line, u.reason) for u in result.unresolved] == [
        ("app/cart.py", 1, "name not found")
    ]


def test_a_moved_file_is_a_rename(repo: Path) -> None:
    result = run(
        repo,
        {
            "app/pricing.py": None,
            "app/money.py": BASE["app/pricing.py"],
            "app/cart.py": "from app.money import discount\n"
            "def total(p):\n    return discount(p)\n",
        },
    )

    assert changes(result) == {
        "app/money.py#discount:function": "renamed",
        "app/money.py#tax:function": "renamed",
    }
    assert "tests/test_cart.py#test_total:test" in impacted(result)


def test_a_barrel_pointing_elsewhere_changes_its_users(repo: Path) -> None:
    base: dict[str, str | None] = {
        "app/__init__.py": "from app.a import save\n",
        "app/a.py": "def save(): return 1\n",
        "app/b.py": "def save(): return 2\n",
        "use.py": "from app import save\ndef run(): save()\n",
    }
    result = run(repo, {"app/__init__.py": "from app.b import save\n"}, base)

    assert changes(result) == {"use.py#run:function": "uses different code"}


def test_comments_and_formatting_have_no_impact(repo: Path) -> None:
    result = run(
        repo,
        {"app/cart.py": "from app.pricing import discount\n# note\ndef total(p):\n\n"
         "    return discount(\n        p,\n    )\n"},
    )  # fmt: skip

    assert (result.status, result.changes) == (AnalysisStatus.NO_IMPACT, ())


def test_changes_on_main_after_branching_are_not_counted(repo: Path) -> None:
    commit_files(repo, BASE)
    git(repo, "checkout", "-q", "-b", "feature")
    commit_files(repo, {"app/pricing.py": "def discount(p):\n    return 0\n"})
    git(repo, "checkout", "-q", "main")
    commit_files(repo, {"app/cart.py": "def total(p):\n    return 7\n"})

    result = analyze(GitRepo(repo), "main", "feature")

    assert "app/cart.py#total:function" not in changes(result)


@pytest.mark.parametrize(
    "files",
    [
        {"uv.lock": "version = 2", "pyproject.toml": "[project]"},
        {"style.css": "a {}", "Dockerfile": "FROM x"},
        {".env": "KEY=1"},
    ],
)
def test_changes_we_cannot_read_are_not_assessed(repo: Path, files: dict[str, str | None]) -> None:
    result = run(repo, files)

    assert result.status is AnalysisStatus.NOT_ASSESSED
    assert {s.path for s in result.not_assessed} | set(result.sensitive) == set(files)


FAKE = "sk-or-v1-" + "fake0fake1fake2fake3fake4"


def all_output(repo: Path, *names: str) -> str:
    """Everything the command line prints or writes for this repository."""
    runner, graph = CliRunner(), repo.parent / "graph.json"
    output = ""
    for args in (
        ["index", str(repo), "--commit", "feature", "--out", str(graph)],
        ["analyze", str(repo), "--base", "main", "--head", "feature"],
        ["analyze", str(repo), "--base", "main", "--head", "feature", "--format", "json"],
    ):
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.output
        output += result.output
    return output + graph.read_text("utf-8")


def test_a_sensitive_file_is_named_but_its_content_never_shown(repo: Path) -> None:
    run(repo, {".env": f"API_KEY={FAKE}", "app/cart.py": "def total(p):\n    return 1\n"})
    output = all_output(repo)

    assert FAKE not in output
    assert "Sensitive file changed, not read\n  .env" in output


def test_secrets_in_ordinary_code_are_masked(repo: Path) -> None:
    code = f"def total(n):\n    CALLS[n]('{FAKE}')\n    getattr(n, '{FAKE}' + n)('hunter22')\n"
    run(repo, {"app/cart.py": code})
    output = all_output(repo)

    assert FAKE not in output
    assert "[masked]" in output
    assert "app/cart.py:2" in output


def test_a_renamed_sensitive_file_stays_blocked(repo: Path) -> None:
    secret = f"KEY = '{FAKE}'\n" + "".join(f"SETTING_{i} = {i}\n" for i in range(20))
    base = {**BASE, "secrets/prod.py": secret}
    result = run(repo, {"secrets/prod.py": None, "app/prod.py": secret + "EXTRA = 1\n"}, base)

    assert result.sensitive == ("app/prod.py", "secrets/prod.py")
    assert result.status is AnalysisStatus.NOT_ASSESSED


def test_a_pull_request_cannot_unblock_a_path(repo: Path) -> None:
    base = {
        **BASE,
        ".changeripple.yml": "sensitive_paths: ['app/private/**']\n",
        "app/private/keys.py": "A = 1\n",
    }
    result = run(
        repo,
        {".changeripple.yml": "sensitive_paths: []\n", "app/private/keys.py": f"A = '{FAKE}'\n"},
        base,
    )

    assert result.sensitive == ("app/private/keys.py",)
    assert result.changes == ()


def test_password_reset_code_is_still_analysed(repo: Path) -> None:
    result = run(repo, {"app/password_reset.py": "def reset(): ...\n"})

    assert changes(result) == {"app/password_reset.py#reset:function": "added"}


@pytest.mark.parametrize(
    ("changed", "expected"),
    [("app/cart.py", []), ("web/main.ts", [("Vue", "web/package.json")])],
)
def test_unsupported_frameworks_warn_only_where_they_matter(
    repo: Path, changed: str, expected: list[tuple[str, str]]
) -> None:
    base = {
        **BASE,
        "web/package.json": json.dumps({"dependencies": {"vue": "3", "react": "19"}}),
        "web/main.ts": "export function start() {}\n",
        "requirements.txt": "fastapi\ndjango-filter\n",
    }
    edits: dict[str, str | None] = {
        "app/cart.py": "def total(p):\n    return 1\n",
        "web/main.ts": "export function start() { return 1; }\n",
    }
    result = run(repo, {changed: edits[changed]}, base)

    assert [(f.name, f.evidence) for f in result.frameworks] == expected


def test_results_are_identical_every_time(repo: Path) -> None:
    first = run(repo, {"app/pricing.py": "def discount(p):\n    return 0\n"})

    assert analyze(GitRepo(repo), "main", "feature") == first


def test_errors_never_quote_code(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object) -> None:
        raise ValueError(FAKE)

    commit_files(repo, BASE)
    monkeypatch.setattr("changeripple.cli.main.index_commit", broken)
    result = CliRunner().invoke(app, ["index", str(repo)])

    assert result.exit_code == 1
    assert FAKE not in result.output
    assert "ValueError" in result.output


def test_explain_path(repo: Path) -> None:
    commit_files(repo, BASE)
    args = ["explain-path", str(repo), "--from", "tests/test_cart.py#test_total:test", "--to"]
    found = CliRunner().invoke(app, [*args, "app/pricing.py#discount:function"])
    missing = CliRunner().invoke(app, [*args, "app/pricing.py#tax:function"])

    assert "calls at tests/test_cart.py:3" in found.output
    assert (missing.exit_code, missing.output.strip()) == (1, "No path found.")
