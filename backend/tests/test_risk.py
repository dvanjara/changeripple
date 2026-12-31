import json
from pathlib import Path

import pytest
from conftest import commit_files, git
from test_analysis import BASE, run
from typer.testing import CliRunner

from changeripple.analysis import analyze
from changeripple.cli.main import app
from changeripple.core.config import RepoConfig
from changeripple.core.model import (
    Analysis,
    Framework,
    IndexDocument,
    Level,
    Node,
    NodeKind,
    RankReason,
)
from changeripple.history.mine import is_fix, summarise
from changeripple.risk.confidence import rate_confidence
from changeripple.risk.features import Features
from changeripple.testselect.coverage import CoverageError, read_coverage
from changeripple.vcs.git import GitRepo, LogEntry

DAY = 86400


def test_history_counts_back_from_the_last_commit() -> None:
    log = [
        LogEntry("c", 1000 * DAY, "Fix crash", ("a.py", "b.py")),
        LogEntry("b", 900 * DAY, "Fix typo in docs", ("a.py",)),
        LogEntry("a", 100 * DAY, "Fix old bug", ("a.py",)),
    ]
    history = summarise(log, {"a.py", "new.py"})

    assert [(f.file, f.commits, f.fixes) for f in history.files] == [
        ("a.py", 2, 1),
        ("new.py", 0, 0),
    ]


def test_files_that_change_together() -> None:
    together = [LogEntry(str(i), DAY, "x", ("a.py", "b.py")) for i in range(5)]
    rare = [LogEntry(f"r{i}", DAY, "x", ("a.py", "rare.py")) for i in range(4)]
    huge = [
        LogEntry(f"h{i}", DAY, "x", ("a.py", *(f"{n}.py" for n in range(40)))) for i in range(9)
    ]

    found = summarise(together + rare + huge, {"a.py"}).co_changes
    diluted = summarise(together + [LogEntry("z", DAY, "x", ("a.py",))] * 6, {"a.py"}).co_changes

    assert [(c.file, c.shared, c.commits) for c in found] == [("b.py", 5, 9)]
    assert diluted == ()


@pytest.mark.parametrize(
    ("subject", "expected"),
    [("Fix login", True), ("Bugfix: x", True), ("Revert y", True), ("fix lint", False),
     ("Add prefix", False), ("Fixture cleanup", False)],
)  # fmt: skip
def test_fix_messages(subject: str, expected: bool) -> None:
    assert is_fix(subject) is expected


def points(result: Analysis) -> dict[str, float]:
    assert result.risk
    return {f.name: f.points for f in result.risk.factors}


def test_the_score_is_explained_and_repeatable(repo: Path) -> None:
    result = run(repo, {"app/pricing.py": "def discount(p, q):\n    return p\n"})
    risk = result.risk

    assert risk
    assert risk.score == round(sum(f.points for f in risk.factors))
    assert all(f.evidence and 0 <= f.points <= f.max_points for f in risk.factors)
    assert sum(f.max_points for f in risk.factors) == 100
    assert points(result)["change type"] == 25
    assert points(result)["test gap"] == 0
    assert analyze(GitRepo(repo), "main", "feature") == result


def test_untested_code_raises_the_score_and_is_listed(repo: Path) -> None:
    result = run(repo, {"app/lonely.py": "def f(): return 1\n"})

    assert result.test_gaps == ("app/lonely.py#f:function",)
    assert points(result)["test gap"] == 20


def test_removing_unused_code_is_less_risky_than_removing_used_code(repo: Path) -> None:
    unused = run(repo, {"app/pricing.py": "def discount(p):\n    return p * 0.9\n"})
    commit_files(repo, {"app/pricing.py": "def tax(p):\n    return p\n"})
    used = analyze(GitRepo(repo), "main", "feature")

    assert points(unused)["change type"] == 10
    assert points(used)["change type"] == 25


def test_changing_only_tests_has_no_product_risk(repo: Path) -> None:
    result = run(repo, {"tests/test_cart.py": "def test_total():\n    assert True\n"})

    assert result.risk
    assert (result.risk.score, result.risk.band) == (0, Level.LOW)
    assert [t.reason for t in result.tests] == [RankReason.CHANGED]


def test_not_assessed_has_no_score(repo: Path) -> None:
    result = run(repo, {"uv.lock": "x"})

    assert result.risk is None
    assert result.confidence.level is Level.LOW


SHOP = {
    ".changeripple.yml": "features: {Checkout: ['shop/**']}\ncritical_features: [Checkout]\n",
    "shop/api.py": (
        "from fastapi import FastAPI\napp = FastAPI()\n@app.post('/pay')\ndef pay(): return 1\n"
    ),
}


def test_critical_features_count_in_full(repo: Path) -> None:
    edit = SHOP["shop/api.py"].replace("return 1", "return 2")
    result = run(repo, {"shop/api.py": edit}, dict(SHOP))

    assert [(f.name, f.critical) for f in result.features] == [("Checkout", True)]
    assert points(result)["exposure"] == 15


def test_features_come_from_routes_then_folders() -> None:
    def node(file: str, name: str, kind: NodeKind) -> Node:
        return Node(id=f"{file}#{name}:{kind}", kind=kind, file=file, start=1, end=1)

    document = IndexDocument(
        nodes=(
            node("api/a.py", "GET /api/v1/items/{id}", NodeKind.ROUTE),
            node("web/home.tsx", "/", NodeKind.PAGE),
        )
    )
    features = Features(RepoConfig(), [document])

    assert features.of("api/a.py") == ("items",)
    assert features.of("web/home.tsx") == ("home",)
    assert features.of("lib/x.py") == ("lib",)


def test_confidence_drops_with_what_was_not_analysed(repo: Path) -> None:
    full = run(repo, {"app/cart.py": "def total(p):\n    return 1\n", "README.md": "x"})
    commit_files(repo, {".env": "A=1", "Dockerfile": "FROM x", "deploy.sh": "x"})
    partial = analyze(GitRepo(repo), "main", "feature")

    assert full.confidence.level is Level.HIGH
    assert partial.confidence.level is Level.LOW
    assert "3 changed files were not assessed" in partial.confidence.reasons


def test_a_framework_warning_prevents_high_confidence() -> None:
    vue = Framework(name="Vue", evidence="package.json", folder=".", missing="pages")

    assert rate_confidence(["a.ts"], [], [], [vue], [], []).level is Level.MEDIUM


def test_tests_are_ordered_by_reason_then_score(repo: Path, tmp_path: Path) -> None:
    base = {
        **BASE,
        "tests/test_deep.py": "from app.cart import total\ndef helper(): return total(1)\n"
        "def test_deep(): helper()\n",
        "tests/test_hidden.py": "def test_hidden(): ...\n",
        "tests/test_edited.py": "def test_edited(): ...\ndef test_other(): ...\n",
    }
    run(
        repo,
        {
            "app/pricing.py": "def discount(p):\n    return 0\n\ndef tax(p):\n    return p\n",
            "tests/test_edited.py": "def test_edited(): assert 1\ndef test_other(): ...\n",
        },
        base,
    )
    report = tmp_path / "coverage.json"
    report.write_text(
        json.dumps(
            {"files": {"app/pricing.py": {"contexts": {"2": ["tests.test_hidden.test_hidden"]}}}}
        )
    )
    result = analyze(GitRepo(repo), "main", "feature", coverage=read_coverage(report))

    assert [t.id.split("#")[1] for t in result.tests] == [
        "test_edited:test",
        "test_other:test",
        "test_hidden:test",
        "test_total:test",
        "test_deep:test",
    ]


def test_coverage_formats(tmp_path: Path) -> None:
    lcov = tmp_path / "lcov.info"
    lcov.write_text("TN:adds\nSF:src\\a.ts\nDA:1,1\nDA:2,0\nend_of_record\n")
    plain = tmp_path / "plain.json"
    plain.write_text('{"files": {"a.py": {"executed_lines": [1]}}}')

    assert read_coverage(lcov) == {"src/a.ts": {1: {"adds"}, 2: set()}}
    with pytest.raises(CoverageError, match="which test ran"):
        read_coverage(plain)


def test_co_changing_files_are_shown_with_their_evidence(repo: Path) -> None:
    commit_files(repo, BASE)
    for number in range(5):
        price, rate = f"def discount(p): return {number}\n", f"R={number}\n"
        commit_files(repo, {"app/pricing.py": price, "app/rates.py": rate})
    git(repo, "checkout", "-q", "-b", "feature")
    commit_files(repo, {"app/pricing.py": "def discount(p): return 99\n"})
    args = ["analyze", str(repo), "--base", "main", "--head", "feature"]

    output = CliRunner().invoke(app, args).output

    assert "app/rates.py (5 of 6 commits to app/pricing.py)" in output
    assert "Risk: " in output
    assert "not a probability" in output


def test_equal_scores_are_ordered_by_node_id(repo: Path) -> None:
    names = ("c", "a", "b")
    base = {
        "app/pricing.py": BASE["app/pricing.py"],
        **{
            f"tests/test_{n}.py": "from app.pricing import discount\n"
            f"def test_{n}(): discount(1)\ndef test_{n}{n}(): discount(1)\n"
            for n in names
        },
    }
    result = run(repo, {"app/pricing.py": "def discount(p):\n    return 0\n"}, base)

    assert len({t.score for t in result.tests}) == 1
    assert len(result.tests) == 6
    assert [t.id for t in result.tests] == sorted(t.id for t in result.tests)
    assert [i.id for i in result.impacted] == sorted(i.id for i in result.impacted)


def test_editing_a_test_too_does_not_change_the_score(repo: Path) -> None:
    alone = run(repo, {"app/pricing.py": "def discount(p):\n    return 0\n"})
    test = f"def helper(): ...\n{BASE['tests/test_cart.py']}"
    commit_files(repo, {"tests/test_cart.py": test})
    both = analyze(GitRepo(repo), "main", "feature")

    assert "tests/test_cart.py" in {c.file for c in both.changes}
    assert both.risk == alone.risk
