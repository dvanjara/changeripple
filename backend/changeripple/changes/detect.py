"""Compare two indexes and classify what changed."""

from collections import Counter, defaultdict
from collections.abc import Mapping

from changeripple.core.model import Change, ChangeKind, EdgeKind, IndexDocument, Node, NodeKind

# An empty module, or one with only imports and definitions, has this hash.
_EMPTY = "e3b0c44298fc1c14"
_DIRECT = {EdgeKind.CALLS, EdgeKind.EXTENDS, EdgeKind.REFERENCES, EdgeKind.HANDLES}


def _label(node: Node) -> str:
    """The ID without its file: `#name:kind`."""
    return node.id[len(node.file) :]


def _pair_renames(
    deleted: dict[str, Node], added: dict[str, Node], files: Mapping[str, str]
) -> dict[str, str]:
    """Match old IDs to new ones: first by moved file, then by identical code."""
    pairs: dict[str, str] = {}

    def pair(old: str, new: str) -> None:
        pairs[old] = new
        del deleted[old], added[new]

    for node in list(deleted.values()):
        new = files.get(node.file, "") + _label(node)
        if new in added:
            pair(node.id, new)
    for same_place in (_label, lambda n: f"{n.file}:{n.kind}"):
        # Short bodies such as `pass` are common, so a match must be the only one.
        old_keys = Counter((same_place(n), n.body_hash) for n in deleted.values())
        new_nodes: defaultdict[tuple[str, str], list[Node]] = defaultdict(list)
        for node in added.values():
            new_nodes[same_place(node), node.body_hash].append(node)
        for node in list(deleted.values()):
            key = (same_place(node), node.body_hash)
            if node.body_hash and old_keys[key] == 1 and len(new_nodes[key]) == 1:
                pair(node.id, new_nodes[key][0].id)
    return pairs


def _targets(document: IndexDocument, renamed: Mapping[str, str]) -> dict[str, set[str]]:
    found: defaultdict[str, set[str]] = defaultdict(set)
    for edge in document.edges:
        if edge.kind in _DIRECT:
            found[edge.source].add(renamed.get(edge.target, edge.target))
    return found


def detect_changes(
    base: IndexDocument, head: IndexDocument, renamed_files: Mapping[str, str] | None = None
) -> tuple[Change, ...]:
    def symbols(document: IndexDocument) -> dict[str, Node]:
        return {n.id: n for n in document.nodes if n.kind != NodeKind.FILE}

    old, new = symbols(base), symbols(head)
    deleted = {i: n for i, n in old.items() if i not in new}
    added = {i: n for i, n in new.items() if i not in old}
    pairs = _pair_renames(deleted, added, renamed_files or {})
    changes: list[Change] = []

    def note(node: Node, kind: ChangeKind, previous: str | None = None) -> None:
        changes.append(
            Change(
                id=node.id,
                kind=kind,
                file=node.file,
                start=node.start,
                end=node.end,
                previous_id=previous,
            )
        )

    def is_empty(node: Node) -> bool:
        return node.kind == NodeKind.MODULE and node.body_hash == _EMPTY

    for node in deleted.values():
        if not is_empty(node):
            note(node, ChangeKind.DELETED)
    for node in added.values():
        if not is_empty(node):
            note(node, ChangeKind.ADDED)

    before, after = _targets(base, pairs), _targets(head, {})
    # Users of a deleted symbol are found by walking the old graph.
    gone = deleted.keys()
    unchanged = [(i, i) for i in old.keys() & new.keys()]
    for old_id, new_id in [*pairs.items(), *unchanged]:
        previous, current = old[old_id], new[new_id]
        moved = old_id if old_id != new_id else None
        same_name = _label(previous) == _label(current)
        if previous.signature_hash != current.signature_hash and same_name:
            note(current, ChangeKind.SIGNATURE, moved)
        elif previous.body_hash != current.body_hash:
            note(current, ChangeKind.BODY, moved)
        elif moved:
            if not is_empty(current):
                note(current, ChangeKind.RENAMED, moved)
        elif before.get(old_id, set()) - gone != after.get(new_id, set()):
            # The code is the same, but a name in it now means something else.
            note(current, ChangeKind.REWIRED)
    return tuple(sorted(changes, key=lambda c: c.id))
