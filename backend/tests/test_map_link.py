"""The link to the interactive map, read back with the page's own code."""

import json
import random
import shutil
import string
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_analysis import run
from test_report import HOSTILE
from test_rich_report import CASES, SOURCE, spread

from changeripple.core.model import Analysis, Change, ChangeKind, NodeKind
from changeripple.report import pull_request as report
from changeripple.report.map_link import MAX_LINK, map_link
from changeripple.report.pull_request import MAX_COMMENT, comment

PAGE = "https://example.github.io/map/"
READER = Path(__file__).parents[2] / "indexer-ts" / "tests" / "read-map.mjs"


def link(result: Analysis, room: int = MAX_COMMENT, source: str = SOURCE) -> str | None:
    return map_link(result, PAGE, source, 7, room)


def read(*links: str | None) -> list[dict[str, Any]]:
    node = shutil.which("node")
    assert node
    data = json.dumps([(url or "").partition("#")[2] for url in links])
    done = subprocess.run(  # noqa: S603, our own script
        [node, READER], input=data, capture_output=True, text=True, check=True
    )
    found: list[dict[str, Any]] = json.loads(done.stdout)
    return found


def wide(count: int) -> Analysis:
    """Names that hardly compress, as in a very large change."""
    chance = random.Random(1)  # noqa: S311, only test data
    return spread(["".join(chance.choices(string.ascii_letters, k=24)) for _ in range(count)], 60)


def test_the_page_reads_what_python_writes(repo: Path) -> None:
    result = run(repo, {"app/pricing.py": "def discount(p):\n    return 0\n"})
    [found] = read(link(result))
    assert (found["repo"], found["pr"], found["head"]) == ("o/r", 7, result.head)
    assert result.risk
    assert (found["score"], found["band"]) == (result.risk.score, result.risk.band)
    reached = [i for i in result.impacted if i.kind != NodeKind.FILE]
    assert len(found["nodes"]) == found["total"] == len(result.changes) + len(reached)
    for item in reached:
        [node] = [
            n for n in found["nodes"]
            if (n["path"], n["line"], len(n["way"])) == (item.file, item.start, len(item.path) + 1)
            and item.id == f"{n['path']}#{n['name']}:{item.kind.value}"
        ]  # fmt: skip
        assert node["url"].endswith(f"/{result.head}/{item.file}#L{item.start}")


def test_a_large_map_keeps_the_strongest_with_their_whole_way() -> None:
    result = wide(900)
    whole, small = link(result), link(result, 5_000)
    assert whole and small
    assert len(whole) <= MAX_LINK
    assert len(small) <= 5_000
    for found in read(whole, small):
        assert 1 < len(found["nodes"]) < found["total"] == 1 + 4 * 900
        assert all(n["way"][0] == "core" for n in found["nodes"])
    assert link(result, 300) is None


def test_hostile_names_stay_text() -> None:
    [found] = read(link(spread(HOSTILE)))
    assert len(found["nodes"]) == 1 + 4 * len(HOSTILE)
    for node in found["nodes"]:
        assert node["url"] is None or node["url"].startswith("https://github.com/o/r/blob/")


def test_renamed_and_deleted_code() -> None:
    result = spread(["a"])
    old = result.changes[0]
    renamed = old.model_copy(
        update={"id": "app/new.py#new:function", "file": "app/new.py", "previous_id": old.id}
    )
    gone = Change(id="x.py#gone:function", kind=ChangeKind.DELETED, file="x.py", start=2, end=3)
    [found] = read(link(result.model_copy(update={"changes": (renamed, gone)})))
    assert [n["way"][0] for n in found["nodes"]] == ["new", "gone", *["new"] * 4]
    assert f"/blob/{result.base}/x.py#L2" in found["nodes"][1]["url"]


@pytest.mark.parametrize("source", ["", "https://ghe.example.com/o/r", "https://github.com/o"])
def test_no_link_without_a_github_repository(source: str) -> None:
    assert link(spread(["a"]), source=source) is None


def with_link(result: Analysis) -> str:
    return comment(result, source=SOURCE, map_page=PAGE, number=7)


@pytest.mark.parametrize("name", CASES)
def test_the_comment_only_gains_one_line(name: str) -> None:
    before = comment(CASES[name], source=SOURCE)
    after = with_link(CASES[name])
    added = [line for line in after.split("\n") if PAGE in line]
    assert len(added) == ("### Impact map" in before)
    for line in added:
        after = after.replace(f"{line}\n\n", "", 1)
    assert after == before


def test_the_comment_with_the_link_stays_within_the_limit() -> None:
    result = wide(900)
    before, after = comment(result, source=SOURCE), with_link(result)
    assert len(before) < len(after) <= MAX_COMMENT
    assert before.count("<details>") == after.count("<details>")


def test_a_problem_with_the_link_does_not_cost_the_report(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object) -> None:
        raise ValueError

    monkeypatch.setattr(report, "map_link", broken)
    assert with_link(CASES["small"]) == comment(CASES["small"], source=SOURCE)
