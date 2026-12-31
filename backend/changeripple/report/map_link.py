"""The link to the interactive map (PLAN.md, section 13A).

The link itself carries the map, after the `#`, so nothing is stored and a browser never sends
it to the web server. It is compressed, not encrypted: it holds only what the comment and the
check already show, never source code. `web/model.js` reads this format.
"""

import base64
import json
import re
import zlib
from typing import Any

from changeripple.core.hidden import reveal
from changeripple.core.model import Analysis, Impacted, NodeKind
from changeripple.report.diagram import feature_of, short_name

FORMAT = 1
# GitHub's renderer kept links of 32,000 characters, and dropped those of 33,000.
MAX_LINK = 30_000
_SMALLEST = 400
_MAX_NAME = 120
_MAX_PATH = 300
_GITHUB = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)")


def _tidy(text: str, limit: int) -> str:
    text = reveal(text[: limit * 4])
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _strongest_with_ways(result: Analysis) -> list[Impacted]:
    """Strongest first. Each item comes after the one the change reaches it through."""
    renamed = {c.previous_id: c.id for c in result.changes if c.previous_id}
    known = {c.id for c in result.changes}
    waiting = sorted(
        (i for i in result.impacted if i.kind != NodeKind.FILE and i.path and i.id not in known),
        key=lambda i: (-i.score, len(i.path)),
    )
    ordered = []
    while waiting:
        later = []
        for item in waiting:
            parent = item.path[-1].target
            if renamed.get(parent, parent) in known:
                known.add(item.id)
                ordered.append(item)
            else:
                later.append(item)
        if len(later) == len(waiting):
            break  # the way there isn't in the result, so it can't be drawn
        waiting = later
    return ordered


def _document(
    result: Analysis, repository: str, number: int, items: list[Impacted], total: int
) -> dict[str, Any]:
    renamed = {c.previous_id: c.id for c in result.changes if c.previous_id}
    gaps = set(result.test_gaps)
    files: dict[str, int] = {}
    rows: list[list[Any]] = []
    places: dict[str, int] = {}

    def add(node: str, file: str, *rest: Any) -> None:
        places[node] = len(rows)
        kind = node.rsplit(":", 1)[-1]
        where = files.setdefault(file, len(files))
        rows.append([_tidy(short_name(node), _MAX_NAME), kind, where, *rest, int(node in gaps)])

    # name, kind, file, line, strength, parent, how it is linked, how sure, no test reaches it
    for change in result.changes:
        add(change.id, change.file, change.start, 100, -1, change.kind.value, 100)
    for item in items:
        edge = item.path[-1]
        parent = places[renamed.get(edge.target, edge.target)]
        strength, sure = round(item.score * 100), round(edge.confidence * 100)
        add(item.id, item.file, item.start, strength, parent, edge.kind.value, sure)
    return {
        "v": FORMAT,
        "repo": repository,
        "pr": number,
        "head": result.head,
        "base": result.base,
        "score": result.risk.score if result.risk else None,
        "band": result.risk.band.value if result.risk else None,
        "sure": result.confidence.level.value,
        "total": total,
        "files": [[_tidy(f, _MAX_PATH), _tidy(feature_of(result, f), _MAX_NAME)] for f in files],
        "nodes": rows,
    }


def _pack(document: dict[str, Any]) -> str:
    raw = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode()
    return base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip("=")


def map_link(result: Analysis, page: str, source: str, number: int, room: int) -> str | None:
    """A link of at most `room` characters. Large maps keep their strongest items."""
    repository = _GITHUB.fullmatch(source)
    if not page or not repository or not result.changes:
        return None
    items = _strongest_with_ways(result)
    total = len(result.changes) + len(items)
    limit = min(room, MAX_LINK) - len(page) - 1
    if limit < _SMALLEST:
        return None

    def packed(count: int) -> str:
        return _pack(_document(result, repository[1], number, items[:count], total))

    if len(data := packed(len(items))) <= limit:
        return f"{page}#{data}"
    fits, too_many = 0, len(items)
    best = packed(0)
    if len(best) > limit:
        return None
    while too_many - fits > 1:
        middle = (fits + too_many) // 2
        if len(data := packed(middle)) <= limit:
            fits, best = middle, data
        else:
            too_many = middle
    return f"{page}#{best}"
