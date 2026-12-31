"""The risk score: five factors, each with its evidence. No AI and no randomness."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from changeripple.core.model import (
    Change,
    ChangeKind,
    EdgeKind,
    FeatureImpact,
    FileHistory,
    Impacted,
    Level,
    NodeKind,
    Risk,
    RiskFactor,
)
from changeripple.graph.traverse import Graph

SCORING_VERSION = "1"
_CODE = {NodeKind.FUNCTION, NodeKind.METHOD, NodeKind.CLASS, NodeKind.ROUTE, NodeKind.PAGE}
_SEVERITY = {
    ChangeKind.DELETED: 1.0,
    ChangeKind.SIGNATURE: 1.0,
    ChangeKind.RENAMED: 0.7,
    ChangeKind.BODY: 0.6,
    ChangeKind.REWIRED: 0.6,
    ChangeKind.ADDED: 0.2,
}


@dataclass(frozen=True)
class RiskSettings:
    change_type: int = 25
    reach: int = 25
    test_gap: int = 20
    exposure: int = 15
    history: int = 15
    medium_from: int = 35
    high_from: int = 65
    # The values at which a factor counts in full
    full_reach: float = 50
    full_entry_points: int = 8
    full_churn: int = 20
    full_fixes: int = 5
    # A removed or changed interface that nothing else uses can't break a caller.
    unused_interface: float = 0.4


def _name(node_id: str) -> str:
    return node_id.rsplit(":", 1)[0]


def _change_type(
    changes: Sequence[Change], before: Graph, after: Graph, settings: RiskSettings
) -> tuple[float, list[str]]:
    touched = {c.previous_id or c.id for c in changes} | {c.id for c in changes}
    rated = []
    for change in changes:
        severity = _SEVERITY[change.kind]
        users = [
            e
            for graph, node in ((before, change.previous_id or change.id), (after, change.id))
            for e in graph.dependents(node)
            if e.source not in touched
        ]
        if severity > _SEVERITY[ChangeKind.BODY] and not users:
            severity = settings.unused_interface
        rated.append((-severity, change.id, f"{change.kind}: {_name(change.id)}"))
    rated.sort()
    return (-rated[0][0], [text for *_, text in rated[:3]]) if rated else (0, [])


def _test_gap(
    changes: Sequence[Change], impacted: Sequence[Impacted], after: Graph
) -> tuple[float, list[str], tuple[str, ...]]:
    tested = after.reached_by_tests()
    nodes = [c.id for c in changes if c.id in after.nodes] + [i.id for i in impacted]
    code = [n for n in dict.fromkeys(nodes) if n in after.nodes and after.nodes[n].kind in _CODE]
    gaps = tuple(n for n in code if n not in tested)
    if not code:
        return 0, ["no functions, classes, routes or pages affected"], ()
    return len(gaps) / len(code), [f"{len(gaps)} of {len(code)} symbols have no test"], gaps


def _exposure(
    changes: Sequence[Change],
    impacted: Sequence[Impacted],
    features: Sequence[FeatureImpact],
    graphs: tuple[Graph, Graph],
    settings: RiskSettings,
) -> tuple[float, list[str]]:
    nodes = {c.previous_id or c.id for c in changes} | {c.id for c in changes}
    nodes |= {i.id for i in impacted}
    entry = {i for i in nodes if i.endswith((":route", ":page"))}
    tables = {
        e.target
        for graph in graphs
        for node in nodes
        for e in graph.dependencies(node)
        if e.kind == EdgeKind.WRITES_TABLE
    }
    critical = [f.name for f in features if f.critical]
    evidence = [f"{len(entry)} routes and pages affected"]
    if tables:
        evidence.append(f"writes to {', '.join(sorted(t.split('#')[1][:-9] for t in tables))}")
    if critical:
        evidence.append(f"critical features: {', '.join(critical)}")
        return 1, evidence
    share = min(1, len(entry) / settings.full_entry_points)
    return 0.5 * share + (0.5 if tables else 0), evidence


def _history(files: Sequence[FileHistory], settings: RiskSettings) -> tuple[float, list[str]]:
    def value(file: FileHistory) -> float:
        churn = min(1, file.commits / settings.full_churn)
        return 0.5 * churn + 0.5 * min(1, file.fixes / settings.full_fixes)

    if not files:
        return 0, ["no history for the changed files"]
    worst = max(files, key=lambda f: (value(f), f.file))
    return value(worst), [
        f"{worst.file}: {worst.commits} commits and {worst.fixes} fixes in the last year"
    ]


def score_risk(
    changes: Sequence[Change],
    impacted: Sequence[Impacted],
    features: Sequence[FeatureImpact],
    history: Sequence[FileHistory],
    before: Graph,
    after: Graph,
    settings: RiskSettings | None = None,
) -> tuple[Risk, tuple[str, ...]]:
    """The risk of a change, and the affected symbols that no test reaches."""
    settings = settings or RiskSettings()
    # Changes to tests can't break the product.
    nodes = (*before.nodes.values(), *after.nodes.values())
    test_files = {n.file for n in nodes if n.kind == NodeKind.TEST}
    changes = [c for c in changes if c.file not in test_files]
    history = [h for h in history if h.file not in test_files]
    code = [i for i in impacted if i.kind not in (NodeKind.TEST, NodeKind.FILE)]

    kind, kind_evidence = _change_type(changes, before, after, settings)
    total = sum(i.score for i in code)
    reach = min(1, math.log2(1 + total) / math.log2(1 + settings.full_reach))
    gap, gap_evidence, gaps = _test_gap(changes, code, after)
    exposure, exposure_evidence = _exposure(changes, code, features, (before, after), settings)
    past, past_evidence = _history(history if changes else (), settings)
    parts = (
        ("change type", kind, settings.change_type, kind_evidence or ["no product code changed"]),
        ("reach", reach, settings.reach, [f"{len(code)} affected symbols, weight {total:.1f}"]),
        ("test gap", gap, settings.test_gap, gap_evidence),
        ("exposure", exposure if changes else 0, settings.exposure, exposure_evidence),
        ("history", past, settings.history, past_evidence),
    )
    factors = tuple(
        RiskFactor(
            name=name,
            value=round(value, 4),
            points=round(value * weight, 2),
            max_points=weight,
            evidence=tuple(evidence),
        )
        for name, value, weight, evidence in parts
    )
    score = round(sum(f.points for f in factors))
    if score >= settings.high_from:
        band = Level.HIGH
    else:
        band = Level.MEDIUM if score >= settings.medium_from else Level.LOW
    return Risk(scoring_version=SCORING_VERSION, score=score, band=band, factors=factors), gaps
