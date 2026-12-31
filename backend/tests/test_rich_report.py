"""The layout, diagrams, links and commands of the comment."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from conftest import commit_files, git
from test_analysis import BASE, run
from test_report import HOSTILE, analysis

from changeripple.core.model import (
    Analysis,
    AnalysisStatus,
    Change,
    ChangeKind,
    Confidence,
    Edge,
    EdgeKind,
    HiddenCharacter,
    Impacted,
    Level,
    NodeKind,
    RankReason,
    RecommendedTest,
    RunnerTool,
    SkippedFile,
    TestRunner,
)
from changeripple.indexers.runners import find_runners
from changeripple.report import pull_request as report
from changeripple.report.diagram import MAX_FEATURES, MAX_NODES, impact_map
from changeripple.report.pull_request import MAX_CHECK, MAX_COMMENT, check, comment, failure

SAMPLES = Path(__file__).parent / "samples"
PARSER = Path(__file__).parents[2] / "indexer-ts" / "tests" / "parse-mermaid.mjs"
SOURCE = "https://github.com/o/r"


def spread(names: list[str], files: int = 1, **changes: Any) -> Analysis:
    """One changed function, and a chain of routes, pages and tests for each name."""
    changed = "app/core.py#core:function"
    impacted, tests, gaps, folders = [], [], [], {"app/core.py": "core"}
    for number, name in enumerate(names):
        file = f"f{number % files}/{name}.py"
        folders[file] = f"feature {number % files} {name}"
        path: tuple[Edge, ...] = ()
        source = changed
        kinds = (NodeKind.FUNCTION, NodeKind.ROUTE, NodeKind.PAGE, NodeKind.TEST)
        for step, kind in enumerate(kinds, 1):
            node = f"{file}#{name}{step}:{kind.value}"
            edge = Edge(
                source=node, target=source, kind=EdgeKind.CALLS, file=file, line=step,
                confidence=1.0 if step % 2 else 0.6,
            )  # fmt: skip
            path = (*path, edge)
            impacted.append(
                Impacted(id=node, kind=kind, file=file, start=step, score=0.9**step, path=path)
            )
            source = node
        gaps.append(f"{file}#{name}2:route")
        tests.append(
            RecommendedTest(
                id=source, file=file, start=4, reason=RankReason.GRAPH, score=0.5, path=path
            )
        )
    return analysis(
        **{
            "changes": (
                Change(id=changed, kind=ChangeKind.BODY, file="app/core.py", start=3, end=9),
            ),
            "impacted": tuple(sorted(impacted, key=lambda i: (-i.score, i.id))),
            "tests": tuple(tests),
            "test_gaps": tuple(gaps),
            "file_features": folders,
            "runners": tuple(
                TestRunner(file=t.file, tool=RunnerTool.PYTEST, folder=".") for t in tests
            ),
            **changes,
        }
    )


NOT_ASSESSED = analysis(
    status=AnalysisStatus.NOT_ASSESSED, risk=None, confidence=Confidence(level=Level.LOW),
    sensitive=(".env",), not_assessed=(SkippedFile(path="a.md", reason="file type not analysed"),),
)  # fmt: skip
CASES = {
    "small": spread(["cart"]),
    "large": spread([f"part{n}" for n in range(40)], files=20),
    "warnings": spread(
        ["cart"], confidence=Confidence(level=Level.LOW, reasons=("unresolved references: 9",)),
        sensitive=(".env",), hidden=(HiddenCharacter(file="a.py", line=2, code_point="U+202E"),),
    ),
    "no-impact": analysis(status=AnalysisStatus.NO_IMPACT),
    "not-assessed": NOT_ASSESSED,
}  # fmt: skip


def diagrams(markdown: str) -> list[str]:
    return re.findall(r"```mermaid\n(.*?)\n```", markdown, re.DOTALL)


def parse(texts: list[str]) -> list[dict[str, Any]]:
    node = shutil.which("node")
    assert node
    done = subprocess.run(  # noqa: S603 - our own script
        [node, str(PARSER)], input=json.dumps(texts).encode(), capture_output=True, check=True
    )
    found: list[dict[str, Any]] = json.loads(done.stdout)
    return found


@pytest.mark.parametrize("name", [*CASES, "failed"])
def test_samples_always_give_the_same_comment(name: str) -> None:
    """After a wanted change, delete the sample file and run this once to write it again."""
    if name == "failed":
        text = failure("https://github.com/o/r/actions/runs/1")[0]
    else:
        text = comment(CASES[name], source=SOURCE)
    file = SAMPLES / f"{name}.md"
    if not file.exists():
        file.parent.mkdir(exist_ok=True)
        file.write_text(text + "\n", "utf-8", newline="\n")
        pytest.fail(f"wrote {file.name}: read it, then run again")
    assert text + "\n" == file.read_text("utf-8")


def test_mermaid_accepts_every_diagram() -> None:
    hostile = [*HOSTILE, "end", 'x"] --> y["', "click n1 href", "%%{init: {}}%%", "subgraph",
               "a\nb", "#35;", "__init__", "[id]", "1. item", "🙂", "割引"]  # fmt: skip
    texts = [d for name in ("small", "large", "warnings") for d in diagrams(comment(CASES[name]))]
    ordinary = len(texts)
    for name in hostile:
        texts += diagrams(comment(spread([name])))
    texts += diagrams(comment(spread(hostile, files=len(hostile))))
    results = parse([*texts, 'flowchart LR\n n1["a"b"]'])

    assert ordinary == 4  # the large case has an overview as well
    assert "error" in results.pop()  # the parser does notice mistakes
    for text, found in zip(texts, results, strict=True):
        assert "error" not in found, (found, text)
        # A name that broke out of its label would add a box, an arrow or a link.
        assert len(found["labels"]) == text.count("]:::") + text.count("more[")
        assert len(found["edges"]) == text.count(" --> ") + text.count(" -.-> ")
        assert found["links"] == 0
        for label in re.findall(r'"(.*)"\]', text):
            assert not re.search(r"[`<>|@%\"]|https?:|www\.", label)


def test_the_map_shows_whole_paths_and_each_kind() -> None:
    lines, shown, total = impact_map(CASES["large"]) or ([], 0, 0)
    text = "\n".join(lines)

    assert (shown, total) == (MAX_NODES, 161)
    for word in ("changed", "no test", "test", "affected"):
        assert f"{word}: " in text
    boxes = re.findall(r"^ +(n\d+)\[", text, re.MULTILINE)
    arrows = re.findall(r"(n\d+) (?:-->|-\.->) (n\d+)", text)
    # Every box but the change itself is reached by an arrow from a box that is shown.
    assert len(boxes) == MAX_NODES
    assert {b for _, b in arrows} == set(boxes) - {"n1"}
    assert {a for a, _ in arrows} <= set(boxes)


def test_the_overview_has_no_circles_and_is_limited() -> None:
    [_, overview] = diagrams(comment(CASES["large"]))

    assert overview.count("]:::") == MAX_FEATURES
    assert "and 29 more features" in overview
    targets = re.findall(r"--> (f\d+)", overview)
    assert len(targets) == len(set(targets)) == MAX_FEATURES - 1


def test_a_broken_diagram_does_not_cost_the_report(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_: Analysis) -> None:
        raise KeyError

    monkeypatch.setattr(report, "impact_map", broken)
    text = comment(CASES["small"])

    assert "The diagram couldn't be drawn" in text
    assert "Tests to run" in text


def test_a_very_long_comment_loses_closed_parts_from_the_bottom() -> None:
    wide = ["é" * 75 + str(n) for n in range(60)]
    full = comment(spread(wide, files=60), source=SOURCE)
    assert "Left out" not in full

    blocks = [
        report._Block("", ["head"]),
        report._Block("Tests", ["t" * 100]),
        report._Block("First", ["1" * 300], is_open=False),
        report._Block("Second", ["2" * 300], is_open=False),
        report._Block("Third", ["3" * 300], is_open=False),
        report._Block("", ["footer"]),
    ]
    text = report._assemble(blocks, 700)

    assert len(text) <= 700
    assert "t" * 100 in text
    assert "1" * 300 in text
    assert "limits the length: Second, Third.*" in text
    assert text.endswith("footer")


@pytest.mark.parametrize("name", ["é", "|`", "a b"])
def test_large_changes_stay_within_the_limits(name: str) -> None:
    result = spread([name * 80 + str(n) for n in range(400)], files=100)

    assert len(comment(result, source=SOURCE)) <= MAX_COMMENT
    found = check(result, source=SOURCE)
    assert len(found.text) <= MAX_CHECK
    assert len(found.summary) <= MAX_CHECK


def test_unknown_is_never_green() -> None:
    for name in ("warnings", "not-assessed"):
        assert "⚪" in comment(CASES[name]).splitlines()[1]
    assert "🟢" in comment(CASES["small"]).splitlines()[1]


def test_links_point_to_the_analysed_commit(repo: Path) -> None:
    result = run(repo, {"app/pricing.py": "\n\ndef discount(p):\n    return 0\n"})
    text = comment(result, source=SOURCE)

    # What was deleted exists only in the old commit.
    assert f"({SOURCE}/blob/{result.head}/app/pricing.py#L3)" in text
    assert f"({SOURCE}/blob/{result.base}/app/pricing.py#L4)" in text
    assert "](" not in comment(result)

    odd = spread(["a b(c)[d]#?é"])
    [target] = re.findall(r"blob/[^ ]+f0/([^ ]+)#L4\)", comment(odd, source=SOURCE))
    assert target == "a%20b%28c%29%5Bd%5D%23%3F%C3%A9.py"


def test_commands_hold_only_plain_file_names() -> None:
    bad = ["x;curl evil", "$(id)", "`id`", "-rf", "a b", "x&y", "a\nb", "../../x|y"]
    text = comment(spread([*bad, "good"], files=9))

    commands = re.findall(r"```sh\n(.*?)\n```", text, re.DOTALL)
    assert commands == ["pytest f3/-rf.py f8/good.py"]
    assert "7 test files are not in these commands." in text
    assert "```sh" not in comment(spread(["cart"], runners=()))


def test_runners_are_found_but_never_guessed(tmp_path: Path) -> None:
    files = {
        "backend/pyproject.toml": 'dev = ["pytest>=8"]',
        "backend/tests/test_a.py": "",
        "other/test_b.py": "",
        "web/package.json": '{"devDependencies": {"vitest": "1"}}',
        "web/a.test.ts": "",
        "web/b.spec.ts": 'import { test } from "@playwright/test"',
        "both/package.json": '{"devDependencies": {"vitest": "1", "jest": "1"}}',
        "both/a.test.ts": "",
        "odd/package.json": "[]",
        "odd/a.test.ts": "",
        "loose.test.ts": "",
    }
    for name, content in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(content)
    tests = [f for f in files if "test" in f or "spec" in f]

    found = {r.file: (r.tool.value, r.folder) for r in find_runners(tmp_path, files, tests)}

    assert found == {
        "backend/tests/test_a.py": ("pytest", "backend"),
        "web/a.test.ts": ("vitest", "web"),
        "web/b.spec.ts": ("playwright", "web"),
    }


def test_a_real_analysis_has_a_command_and_features(repo: Path) -> None:
    commit_files(repo, {"requirements-dev.txt": "pytest\n"})
    result = run(repo, {"app/pricing.py": "def discount(p):\n    return 0\n"})

    assert "```sh\npytest tests/test_cart.py\n```" in comment(result)
    assert result.file_features["app/cart.py"] == "app"
    assert git(repo, "status", "--short") == ""
    assert BASE
