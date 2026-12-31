"""Plain text output for the command line."""

from collections.abc import Iterable, Sequence

from changeripple.core.hidden import reveal
from changeripple.core.model import (
    Analysis,
    AnalysisStatus,
    Edge,
    HiddenCharacter,
    Impacted,
    NodeKind,
)

_ROWS = 15


def path_text(path: Sequence[Edge], start: str) -> str:
    """The path from a changed symbol outwards, one step per line."""
    lines = [start]
    for edge in path:
        via = f", through {', '.join(edge.via)}" if edge.via else ""
        lines.append(f"  <- {edge.source}  [{edge.kind} at {edge.file}:{edge.line}{via}]")
    return "\n".join(lines)


def _rows(items: Sequence[str], limit: int = _ROWS) -> Iterable[str]:
    yield from (f"  {item}" for item in items[:limit])
    if len(items) > limit:
        yield f"  ... and {len(items) - limit} more (use --format json for all)"


def _impacted(items: Sequence[Impacted]) -> Iterable[str]:
    return _rows([f"{i.score:.2f}  {i.id}  ({i.file}:{i.start})" for i in items])


def where(hidden: HiddenCharacter) -> str:
    return f"line {hidden.line}" if hidden.line else "in the file name"


def analysis_text(result: Analysis) -> str:
    lines = [
        f"Result: {result.status.value.capitalize()}",
        f"Compared {result.head[:10]} with {result.base[:10]}",
    ]

    def section(title: str, rows: Iterable[str]) -> None:
        found = list(rows)
        if found:
            lines.extend(["", title, *found])

    if result.status is AnalysisStatus.NOT_ASSESSED:
        lines.append("None of the changed files can be analysed. This doesn't mean low risk.")
    if result.risk:
        lines.append(
            f"Risk: {result.risk.band.value.upper()}, {result.risk.score} of 100 "
            f"(scoring version {result.risk.scoring_version}; not a probability)"
        )
        lines.append(f"Analysis confidence: {result.confidence.level.value}")
        lines.extend(f"  - {reason}" for reason in result.confidence.reasons)
        lines.extend(["", "Why"])
        for factor in result.risk.factors:
            lines.append(
                f"  {factor.name:<12} {factor.points:>5.1f} of {factor.max_points}  "
                f"{'; '.join(factor.evidence)}"
            )
    section("Sensitive file changed, not read", _rows(result.sensitive))
    section(
        "Hidden characters, which can disguise code",
        _rows([f"{h.code_point} in {reveal(h.file)}, {where(h)}" for h in result.hidden]),
    )
    section("Not assessed", _rows([f"{s.path} ({s.reason})" for s in result.not_assessed]))
    section(
        "Framework detected but not analysed",
        _rows([f"{f.name}, from {f.evidence}. May miss {f.missing}." for f in result.frameworks]),
    )
    section(
        f"Changed ({len(result.changes)})",
        _rows([f"{c.kind}: {c.id}  ({c.file}:{c.start})" for c in result.changes]),
    )
    section(
        "Affected features",
        _rows(
            [
                f"{f.name}: {f.nodes} symbols{' (critical)' if f.critical else ''}"
                for f in result.features
            ]
        ),
    )
    section(
        f"Tests to run, strongest first ({len(result.tests)})",
        _rows([f"{t.score:.2f}  {t.id}  ({t.reason})" for t in result.tests]),
    )
    pages = [i for i in result.impacted if i.kind in (NodeKind.ROUTE, NodeKind.PAGE)]
    code = [
        i
        for i in result.impacted
        if i.kind not in (NodeKind.TEST, NodeKind.FILE, NodeKind.ROUTE, NodeKind.PAGE)
    ]
    section(f"Routes and pages reached ({len(pages)})", _impacted(pages))
    section(f"Other code reached ({len(code)})", _impacted(code))
    section(f"Affected code without a test ({len(result.test_gaps)})", _rows(result.test_gaps))
    section(
        "Files that usually change together with these",
        _rows(
            [
                f"{c.file} ({c.shared} of {c.commits} commits to {c.changed_file})"
                for c in result.co_changes
            ]
        ),
    )
    section(
        "Unresolved references in these files",
        _rows([f"{u.file}:{u.line}  {u.reason}: {u.text}" for u in result.unresolved]),
    )
    if result.cut_off:
        lines.extend(["", f"{len(result.cut_off)} weaker dependents lie beyond the search limits."])
    return "\n".join(lines)
