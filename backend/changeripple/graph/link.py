"""Join the language indexes, matching requests to routes and visits to pages."""

from collections.abc import Sequence

from changeripple.core.model import (
    CONFIDENCE,
    Edge,
    EdgeKind,
    IndexDocument,
    Link,
    Node,
    NodeKind,
    RawIndex,
    Stats,
    Unresolved,
)

# A request such as "/items", when only "/api/v1/items" exists: the prefix is set elsewhere.
_SUFFIX_CONFIDENCE = 0.6


def _parts(path: str) -> list[str]:
    return [p for p in path.split("/") if p]


def _fit(wanted: list[str], offered: list[str]) -> int | None:
    """How well two paths match, or None. `{...}` stands for any single part."""
    if len(wanted) != len(offered):
        return None
    score = 0
    for left, right in zip(wanted, offered, strict=True):
        dynamic = ("{" in left, "{" in right)
        if left == right or all(dynamic):
            score += 2
        elif any(dynamic):
            score += 1
        else:
            return None
    return score


class _Targets:
    def __init__(self, nodes: Sequence[Node], kind: NodeKind) -> None:
        self.items: list[tuple[str, list[str], str]] = []
        for node in nodes:
            if node.kind == kind:
                name = node.id[len(node.file) + 1 :].rsplit(":", 1)[0].split("~")[0]
                method, path = name.split(" ", 1) if kind == NodeKind.ROUTE else ("GET", name)
                self.items.append((method, _parts(path), node.id))

    def match(self, link: Link) -> tuple[list[str], float]:
        wanted = _parts(link.path)
        usable = [
            (parts, target)
            for method, parts, target in self.items
            if method == link.method or "ANY" in (method, link.method)
        ]
        scored = [(s, t) for parts, t in usable if (s := _fit(wanted, parts)) is not None]
        if scored:
            best = max(score for score, _ in scored)
            return [t for score, t in scored if score == best], 1.0
        ends = [
            t
            for parts, t in usable
            if 0 < len(wanted) < len(parts) and parts[-len(wanted) :] == wanted
        ]
        return (ends, _SUFFIX_CONFIDENCE) if len(ends) == 1 else ([], 0)


def join(indexes: Sequence[RawIndex]) -> IndexDocument:
    nodes = sorted((n for i in indexes for n in i.nodes), key=lambda n: n.id)
    edges = {(e.source, e.target): e for i in indexes for e in i.edges}
    unresolved = [u for i in indexes for u in i.unresolved]
    targets = {
        "http": (_Targets(nodes, NodeKind.ROUTE), EdgeKind.HTTP_CALLS, "no matching route"),
        "visit": (_Targets(nodes, NodeKind.PAGE), EdgeKind.VISITS, "no matching page"),
    }
    for link in (link for i in indexes for link in i.links):
        candidates, kind, reason = targets[link.kind]
        matches, factor = candidates.match(link)
        for target in matches:
            confidence = min(CONFIDENCE[kind], factor)
            known = edges.get((link.source, target))
            if known is None or known.confidence < confidence:
                edges[link.source, target] = Edge(
                    source=link.source,
                    target=target,
                    kind=kind,
                    file=link.file,
                    line=link.line,
                    confidence=confidence,
                )
        # Without any routes here, the request goes to some other system.
        if not matches and candidates.items:
            unresolved.append(
                Unresolved(
                    file=link.file, line=link.line, text=f"{link.method} {link.path}", reason=reason
                )
            )
    unique = sorted(dict.fromkeys(unresolved), key=lambda u: (u.file, u.line, u.reason, u.text))
    return IndexDocument(
        nodes=tuple(nodes),
        edges=tuple(sorted(edges.values(), key=lambda e: (e.source, e.target))),
        unresolved=tuple(unique),
        stats=Stats(
            resolved=sum(i.stats.resolved for i in indexes),
            external=sum(i.stats.external for i in indexes),
            unresolved=len(unique),
        ),
    )
