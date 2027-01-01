"""Choose, clean and mask what a model may see (PLAN.md, sections 19 and 20).

This runs inside the isolated analysis, so nothing else ever leaves it.
"""

import difflib
from collections.abc import Collection, Mapping

from changeripple.core.blocklist import BlockList
from changeripple.core.hidden import strip_hidden
from changeripple.core.masking import mask
from changeripple.core.model import Analysis, AnalysisStatus, NodeKind
from changeripple.llm.schema import FactDiff, FactNode, Facts
from changeripple.vcs.git import SUBMODULE, SYMLINK, GitRepo, TreeEntry
from changeripple.vcs.workcopy import MAX_FILE_BYTES

MAX_DIFFS = 20_000
_MAX_DIFF = 6_000
_MAX_LINE = 300
_MAX_NAME = 200
_MAX_CHANGED, _MAX_AFFECTED, _MAX_TESTS = 20, 20, 15
# Shown when anything was left out, which also happens to small changes with a wide effect
LEFT_OUT = (
    f"The AI didn't see everything. It gets at most {_MAX_CHANGED} changed and {_MAX_AFFECTED} "
    f"affected items, {_MAX_TESTS} tests, and the first part of long diffs."
)


def build_facts(
    repo: GitRepo,
    result: Analysis,
    block_list: BlockList,
    ai_exclude: Collection[str],
    renamed: Mapping[str, str],
) -> Facts | None:
    """None if there is nothing to explain, or if masking fails."""
    if result.status is not AnalysisStatus.ASSESSED or result.risk is None:
        return None
    excluded = BlockList(ai_exclude)
    old_names = {new: old for old, new in renamed.items()}

    def allowed(path: str) -> bool:
        names = {path, old_names.get(path, path), renamed.get(path, path)}
        return not any(block_list.blocks(n) or excluded.blocks(n) for n in names)

    try:
        return _collect(repo, result, {f for f in _files(result) if allowed(f)}, old_names)
    except Exception:  # the rule is to send nothing whenever cleaning or masking fails
        return None


def _files(result: Analysis) -> set[str]:
    """Every file the result could name."""
    return {
        *(c.file for c in result.changes),
        *(i.file for i in result.impacted),
        *(t.file for t in result.tests),
        *(h.file for h in result.history),
    }


def _clean(text: str) -> str:
    # Hidden characters go first: one inside a secret would keep it from being recognised.
    return mask(strip_hidden(text))


def _name(node_id: str) -> str:
    return _clean(node_id.rsplit(":", 1)[0])[:_MAX_NAME]


def _collect(
    repo: GitRepo, result: Analysis, files: set[str], old_names: Mapping[str, str]
) -> Facts:
    assert result.risk  # noqa: S101 - checked by the caller
    changes = [c for c in result.changes if c.file in files]
    # Product code first, since tests explain less.
    changes.sort(key=lambda c: c.id.endswith(":test"))
    affected = [
        i
        for i in result.impacted
        if i.file in files and i.kind not in (NodeKind.TEST, NodeKind.FILE)
    ]
    tests = [t for t in result.tests if t.file in files]

    aliases: dict[str, str] = {}
    nodes: dict[str, FactNode] = {}

    def add(node_id: str, node: FactNode) -> None:
        if node_id not in aliases:
            aliases[node_id] = f"n{len(aliases) + 1}"
            nodes[aliases[node_id]] = node

    for change in changes[:_MAX_CHANGED]:
        name = _name(change.id)
        add(change.id, FactNode(name=name, role="changed", kind=change.kind.value))
        if change.previous_id:
            aliases.setdefault(change.previous_id, aliases[change.id])
    for item in affected[:_MAX_AFFECTED]:
        path = tuple(aliases[e.target] for e in reversed(item.path) if e.target in aliases)
        node = FactNode(
            name=_name(item.id), role="affected", kind=item.kind.value, strength=item.score,
            path=path,
        )  # fmt: skip
        add(item.id, node)
    for test in tests[:_MAX_TESTS]:
        path = tuple(aliases[e.target] for e in reversed(test.path) if e.target in aliases)
        add(
            test.id,
            FactNode(name=_name(test.id), role="test", kind="test", strength=test.score, path=path),
        )

    diffs, cut = _diffs(repo, result, [c.file for c in changes], old_names)
    hidden_names = _files(result) - files
    reasons = []
    for factor in result.risk.factors:
        proof = [e for e in factor.evidence if not any(h in e for h in hidden_names)]
        detail = f": {_clean('; '.join(proof))[:400]}" if proof else ""
        reasons.append(f"{factor.name}, {factor.points:.0f} of {factor.max_points}{detail}")
    trimmed = cut or any(
        len(found) > limit
        for found, limit in (
            (changes, _MAX_CHANGED), (affected, _MAX_AFFECTED), (tests, _MAX_TESTS),
        )
    )  # fmt: skip
    return Facts(
        risk_band=result.risk.band.value,
        score=result.risk.score,
        confidence=result.confidence.level.value,
        reasons=tuple(reasons),
        nodes=nodes,
        without_test=tuple(aliases[n] for n in result.test_gaps if n in aliases),
        diffs=diffs,
        trimmed=trimmed,
    )


def _diffs(
    repo: GitRepo, result: Analysis, files: list[str], old_names: Mapping[str, str]
) -> tuple[tuple[FactDiff, ...], bool]:
    old = {e.path: e for e in repo.tree(result.base)}
    new = {e.path: e for e in repo.tree(result.head)}
    found: list[FactDiff] = []
    left, cut = MAX_DIFFS, False
    for file in dict.fromkeys(files):
        before = _lines(repo, old.get(old_names.get(file, file)))
        after = _lines(repo, new.get(file))
        lines = list(difflib.unified_diff(before, after, n=3, lineterm=""))[2:]
        text = "\n".join(line[:_MAX_LINE] for line in lines)
        limit = min(_MAX_DIFF, left)
        if len(text) > limit:
            text, cut = text[:limit].rsplit("\n", 1)[0], True
        if text:
            left -= len(text)
            found.append(FactDiff(file=_name(f"{file}:"), diff=text))
    return tuple(found), cut


def _lines(repo: GitRepo, entry: TreeEntry | None) -> list[str]:
    if entry is None or entry.mode in (SYMLINK, SUBMODULE) or entry.size > MAX_FILE_BYTES:
        return []
    # Mask the whole file before comparing, because a key can span several lines.
    return _clean(next(repo.blobs([entry.blob])).decode("utf-8", "replace")).splitlines()
