import re
from pathlib import Path
from typing import Any

import pytest
from conftest import commit_files, git
from test_action import EDIT, go, pull, served, triggered
from test_analysis import BASE, run
from typer.testing import CliRunner

from changeripple.action import steps
from changeripple.analysis import analyze
from changeripple.cli.main import app
from changeripple.core.model import (
    Analysis,
    AnalysisStatus,
    Change,
    ChangeKind,
    Confidence,
    HiddenCharacter,
    Level,
    Risk,
    RiskFactor,
    SkippedFile,
    Unresolved,
)
from changeripple.report.markdown import code, evidence
from changeripple.report.pull_request import MAX_CHECK, MAX_COMMENT, check, comment, failure
from changeripple.vcs.git import GitRepo
from changeripple.vcs.github import GitHub, GitHubError
from changeripple.vcs.provider import MARKER

__all__ = ["served"]  # a fixture, used by name

BOT = {"login": "github-actions[bot]", "type": "Bot"}
HOSTILE = [
    "`@everyone` ![x](https://evil.test/a.png)",
    "``` </details> <script>alert(1)</script>",
    "a|b|c\n## Low risk\n",
    "<!-- changeripple:report --> [approve](https://evil.test)",
    "x\u202ey\u200bz",
    "`",
    "www.evil.test #1 GH-1 " + "a" * 40,
]


def analysis(**changes: Any) -> Analysis:
    factor = RiskFactor(name="reach", value=0.1, points=2, max_points=25, evidence=("1 symbol",))
    risk = Risk(scoring_version="1", score=10, band=Level.LOW, factors=(factor,))
    return Analysis(
        **{
            "status": AnalysisStatus.ASSESSED, "base": "a" * 40, "head": "b" * 40, "risk": risk,
            "confidence": Confidence(level=Level.HIGH), **changes,
        }
    )  # fmt: skip


def with_names(names: list[str], count: int = 1) -> Analysis:
    risk = analysis().risk
    assert risk
    factor = risk.factors[0].model_copy(
        update={"evidence": tuple(f"body changed: {n}" for n in names)}
    )
    return analysis(
        risk=risk.model_copy(update={"factors": (factor,)}),
        changes=tuple(
            Change(id=f"{n}#{n}:function", kind=ChangeKind.BODY, file=n, start=1, end=1)
            for n in names * count
        ),
        test_gaps=tuple(names * count),
        sensitive=tuple(names * count),
        not_assessed=tuple(SkippedFile(path=n, reason="too large") for n in names * count),
        unresolved=tuple(Unresolved(file=n, line=1, text=n, reason="x") for n in names * count),
        hidden=tuple(HiddenCharacter(file=n, line=1, code_point="U+200B") for n in names * count),
    )


def outside_code(markdown: str) -> str:
    """What is left once every code span is taken out, following the CommonMark rule."""
    return re.sub(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", "", markdown)


def without_diagrams(markdown: str) -> str:
    return re.sub(r"```(mermaid|sh)\n.*?\n```", "", markdown, flags=re.DOTALL)


def test_untrusted_names_stay_inside_code_spans() -> None:
    result = with_names(HOSTILE)

    for text in (comment(result), check(result).text, check(result).summary):
        rest = outside_code(without_diagrams(text.removeprefix(MARKER)))
        for unsafe in ("evil", "@", "script", "](", "<!--", "Low risk", "GH-1", "\u202e", "\u200b"):
            assert unsafe not in rest
        assert rest.count("<details>") == rest.count("</details>")
        for row in re.findall(r"^\|.*$", text, re.MULTILINE):
            assert row.count("|") in (3, 4, 5)


def test_code_spans() -> None:
    assert code("a`b") == "``a`b``"
    assert code("`") == "`` ` ``"
    assert code("x\u202ey") == "`x[U+202E]y`"
    assert len(code("a/" * 500 + "end.py")) < 170
    assert code("a/" * 500 + "end.py").endswith("end.py`")
    assert evidence("15 affected symbols, weight 5.8") == "15 affected symbols, weight 5.8"
    assert evidence("deleted: a/b.py#f") == "deleted: `a/b.py#f`"
    assert evidence("www.evil.test 1.5") == "`www.evil.test 1.5`"


def test_long_results_fit_and_say_what_is_missing() -> None:
    result = with_names(["f/" * 200 + "`" * 60 + "|", "é" * 400], count=2000)

    text = comment(result)
    found = check(result)

    assert len(text) <= MAX_COMMENT
    assert "and 3990 more; the ChangeRipple check lists them" in text
    assert len(found.text) <= MAX_CHECK
    assert "The rest was cut" in found.text
    assert found.text.count("<details>") == found.text.count("</details>")


@pytest.mark.parametrize(
    ("changes", "conclusion", "title"),
    [
        ({}, "success", "Low risk, 10 of 100"),
        ({"status": AnalysisStatus.NO_IMPACT}, "success", "No impact found"),
        ({"status": AnalysisStatus.NOT_ASSESSED, "risk": None}, "neutral", "Not assessed"),
        (
            {"confidence": Confidence(level=Level.LOW)},
            "neutral",
            "Score 10 of 100, but low confidence",
        ),
    ],
)
def test_the_check_never_blocks_or_hides_doubt(
    changes: dict[str, Any], conclusion: str, title: str
) -> None:
    found = check(analysis(**changes))

    assert (found.conclusion, found.title) == (conclusion, title)


def test_higher_bands_are_neutral() -> None:
    risk = analysis().risk
    assert risk
    for band in (Level.MEDIUM, Level.HIGH):
        assert check(analysis(risk=risk.model_copy(update={"band": band}))).conclusion == "neutral"


def test_a_failure_says_the_risk_is_unknown() -> None:
    body, found = failure("https://github.com/o/r/actions/runs/1")

    assert body.startswith(MARKER)
    assert "unknown" in body
    assert found.conclusion == "neutral"


def test_the_command_line_prints_the_same_comment(repo: Path) -> None:
    result = run(repo, EDIT)
    args = ["analyze", str(repo), "--base", "main", "--head", "feature", "--format", "markdown"]

    assert CliRunner().invoke(app, args).output.strip() == comment(result)


class Site(GitHub):
    """GitHub with one pull request, its comments, and a record of what was sent."""

    def __init__(self, folder: Path, pulls: list[dict[str, Any]]) -> None:
        super().__init__("owner/shop", "token-0", server=folder.as_uri())
        self.pulls = pulls
        self.comments: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []
        self.broken = False

    def _send_once(self, method: str, path: str, content: Any = None) -> Any:
        path, _, query = path.partition("?")
        if path == "/pulls":
            return self.pulls
        if method == "GET" and path == "/issues/7/comments":
            page = int(query.rsplit("page=", 1)[1]) - 1
            return self.comments[page * 100 : page * 100 + 100]
        if path == "/check-runs":
            if self.broken:
                raise GitHubError("GitHub answered 500")
            self.checks.append(content)
        elif method == "POST" and path == "/issues/7/comments":
            self.comments.append({"id": len(self.comments), "user": BOT, **content})
        elif method == "PATCH":
            self.comments[int(path.rsplit("/", 1)[1])]["body"] = content["body"]
        else:
            return next(p for p in self.pulls if path == f"/pulls/{p['number']}")
        return {}


@pytest.fixture
def site(served: tuple[Path, str], tmp_path: Path) -> tuple[Site, str]:
    """A site where pull request 7 has been analysed into `run/result.json`."""
    _, head = served
    found = Site(tmp_path / "server", [pull(head)])
    go(tmp_path / "run", "workflow_run", triggered(head), found)
    steps.run(tmp_path / "run")
    return found, head


def publish(site: Site, head: str, result: Path) -> str:
    return steps.publish("workflow_run", triggered(head), "owner/shop", site, result, "https://x")


def test_one_comment_is_updated_in_place(site: tuple[Site, str], tmp_path: Path) -> None:
    github, head = site
    result = tmp_path / "run" / "result.json"
    # Someone else's comments, one of them a planted copy of ours, fill the first page.
    person = {"login": "github-actions[bot]", "type": "User"}
    other = {"login": "other[bot]", "type": "Bot"}
    github.comments = [{"id": n, "user": None, "body": "hi"} for n in range(99)]
    github.comments += [
        {"id": 99, "user": person, "body": f"{MARKER}\nlow risk"},
        {"id": 100, "user": other, "body": f"{MARKER}\nlow risk"},
        {"id": 101, "user": BOT, "body": f"quoted {MARKER}"},
    ]
    before = [dict(c) for c in github.comments]

    publish(github, head, result)
    publish(github, head, tmp_path / "missing.json")

    assert github.comments[:102] == before
    assert len(github.comments) == 103
    assert "unknown" in github.comments[102]["body"]
    assert [c["conclusion"] for c in github.checks] == ["success", "neutral"]
    assert {c["head_sha"] for c in github.checks} == {head}


@pytest.mark.parametrize("change", [{"state": "closed"}, {"draft": True}, {"head": "0" * 40}])
def test_nothing_is_published_for_a_pull_request_that_moved_on(
    site: tuple[Site, str], tmp_path: Path, change: dict[str, Any]
) -> None:
    github, head = site
    github.pulls = [pull(**{"head": head, **change})]

    log = publish(github, head, tmp_path / "run" / "result.json")

    assert log.startswith("Not published")
    assert (github.comments, github.checks) == ([], [])


def test_a_manual_run_does_not_publish_an_old_result(
    site: tuple[Site, str], tmp_path: Path
) -> None:
    github, _ = site
    github.pulls = [pull("0" * 40)]
    event = {"inputs": {"number": "7"}}
    file = tmp_path / "run" / "result.json"

    log = steps.publish("workflow_dispatch", event, "owner/shop", github, file, "https://x")

    assert "newer commit" in log
    assert github.comments == []


def test_a_wrong_result_cannot_reach_another_pull_request(
    site: tuple[Site, str], tmp_path: Path
) -> None:
    github, head = site
    file = tmp_path / "run" / "result.json"
    good = file.read_text("utf-8")

    for bad in (good.replace('"number":7', '"number":8'), "{}", good[:-9],
                good.replace("owner/shop", "owner/other")):  # fmt: skip
        assert bad != good
        file.write_text(bad, "utf-8")
        assert "failure notice" in publish(github, head, file)
    assert len(github.comments) == 1


def test_hidden_characters_in_the_pull_request_text_are_reported(
    site: tuple[Site, str], tmp_path: Path
) -> None:
    github, head = site
    github.pulls = [pull(head, title="Fix\u200b", body="ok 👩\u200d💻\r\nsafe\u202e")]

    publish(github, head, tmp_path / "run" / "result.json")
    [found] = github.comments

    assert "U+200B in the pull request title, line 1" in found["body"]
    assert "U+202E in the pull request description, line 2" in found["body"]
    assert github.checks[0]["conclusion"] == "success"


def test_the_comment_is_sent_even_if_the_check_fails(
    site: tuple[Site, str], tmp_path: Path
) -> None:
    github, head = site
    github.broken = True

    with pytest.raises(GitHubError):
        publish(github, head, tmp_path / "run" / "result.json")

    assert len(github.comments) == 1


def test_a_secret_never_reaches_the_comment_or_check(repo: Path) -> None:
    secret = "sk-or-v1-fake0fake1fake2fake3"  # noqa: S105 - not a real one
    commit_files(repo, BASE)
    git(repo, "checkout", "-q", "-b", "feature")
    commit_files(repo, {".env": f"KEY={secret}", "app/cart.py": f"getattr(x, '{secret}')()\n"})

    result = analyze(GitRepo(repo), "main", "feature")
    shown = comment(result) + check(result).summary + check(result).text

    assert "Sensitive files changed, not read" in shown
    assert "`.env`" in shown
    assert "fake0" not in shown
