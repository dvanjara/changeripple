"""Find what depends on a change, by walking the edges backwards."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from changeripple.core.model import Edge, EdgeKind, IndexDocument, NodeKind


@dataclass(frozen=True)
class Limits:
    """How far a change is followed. See PLAN.md section 8 for how these were chosen."""

    hop_factor: float = 0.8
    min_score: float = 0.05
    max_hops: int = 12


@dataclass(frozen=True)
class Reach:
    """The best way a change reaches a node. `edge` leads from this node to the previous one."""

    node: str
    score: float
    hops: int
    edge: Edge | None = None
    previous: Reach | None = None

    def path(self) -> tuple[Edge, ...]:
        """The edges from the changed symbol out to this node."""
        edges: list[Edge] = []
        current: Reach | None = self
        while current and current.edge:
            edges.append(current.edge)
            current = current.previous
        return tuple(reversed(edges))


@dataclass(frozen=True)
class Impact:
    reached: dict[str, Reach]
    # Dependents that were found but lie beyond the limits
    cut_off: frozenset[str]


class Graph:
    def __init__(self, document: IndexDocument) -> None:
        self.nodes = {n.id: n for n in document.nodes}
        self._dependents: defaultdict[str, list[Edge]] = defaultdict(list)
        self._dependencies: defaultdict[str, list[Edge]] = defaultdict(list)
        for edge in sorted(document.edges, key=lambda e: (e.source, e.target)):
            self._dependents[edge.target].append(edge)
            self._dependencies[edge.source].append(edge)

    def dependents(self, node: str) -> list[Edge]:
        return self._dependents[node]

    def dependencies(self, node: str) -> list[Edge]:
        return self._dependencies[node]

    def reached_by_tests(self) -> set[str]:
        """Everything a test depends on, directly or not."""
        queue = [n.id for n in self.nodes.values() if n.kind == NodeKind.TEST]
        seen = set(queue)
        while queue:
            for edge in self._dependencies[queue.pop()]:
                if edge.kind != EdgeKind.CO_CHANGES and edge.target not in seen:
                    seen.add(edge.target)
                    queue.append(edge.target)
        return seen

    def impact(self, changed: Iterable[str], limits: Limits | None = None) -> Impact:
        """Best path per node. Working one hop at a time keeps the hop limit exact."""
        limits = limits or Limits()
        best = {node: Reach(node, 1.0, 0) for node in sorted(changed) if node in self.nodes}
        frontier = list(best.values())
        cut_off: set[str] = set()
        while frontier:
            improved: dict[str, Reach] = {}
            for reach in frontier:
                # Files that often change together say nothing about what comes after them.
                if reach.edge and reach.edge.kind == EdgeKind.CO_CHANGES:
                    continue
                for edge in self._dependents[reach.node]:
                    if edge.kind == EdgeKind.CO_CHANGES and reach.hops > 0:
                        continue
                    score = reach.score * edge.confidence * limits.hop_factor
                    known = improved.get(edge.source) or best.get(edge.source)
                    if known and known.score >= score:
                        continue
                    if score < limits.min_score or reach.hops >= limits.max_hops:
                        cut_off.add(edge.source)
                        continue
                    improved[edge.source] = Reach(edge.source, score, reach.hops + 1, edge, reach)
            best |= improved
            frontier = [improved[node] for node in sorted(improved)]
        return Impact(best, frozenset(cut_off - best.keys()))

    def path(self, source: str, target: str) -> Reach | None:
        """How `source` depends on `target`, without any limits."""
        return self.impact([target], Limits(min_score=0, max_hops=len(self.nodes))).reached.get(
            source
        )
