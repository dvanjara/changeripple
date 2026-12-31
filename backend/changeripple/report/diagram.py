"""Mermaid diagrams, drawn from the graph. The AI never takes part.

Names come from the pull request. They are only ever quoted labels, in which every character
that could mean something to Mermaid, Markdown or HTML is written as a number.
"""

from collections import Counter
from collections.abc import Iterable, Sequence

from changeripple.core.hidden import reveal
from changeripple.core.model import Analysis, ChangeKind, Impacted, NodeKind

MAX_NODES = 15
MAX_FEATURES = 12
_MAX_LABEL = 40
_SOLID = 0.8
STRONG = 0.5

# White text on these is readable in GitHub's light and dark themes.
_STYLES = {
    "changed": "fill:#0969da,stroke:#54aeff,color:#ffffff",
    "strong": "fill:#b62324,stroke:#ff8182,color:#ffffff",
    "weaker": "fill:#8a5a00,stroke:#d4a72c,color:#ffffff",
    "untested": "fill:#6e40c9,stroke:#c297ff,color:#ffffff,stroke-width:3px,stroke-dasharray:6 4",
    "test": "fill:#1a7f37,stroke:#4ac26b,color:#ffffff",
}
_WORDS = {
    "changed": "📝 changed",
    "strong": "🔥 affected",
    "weaker": "💧 weaker",
    "untested": "❓ no test",
    "test": "🧪 test",
}


def label(text: str, limit: int = _MAX_LABEL) -> str:
    """Text for a quoted Mermaid label."""
    # The first cut only keeps a very long name from being slow.
    text = reveal(" ".join(text[: limit * 4].split()))
    text = text if len(text) <= limit else text[: limit - 1] + "…"
    return "".join(c if c.isalnum() or c in " …" else f"#{ord(c)};" for c in text)


def short_name(node_id: str) -> str:
    file, _, rest = node_id.partition("#")
    return rest.rsplit(":", 1)[0] or file.rsplit("/", 1)[-1]


def feature_of(result: Analysis, file: str) -> str:
    return result.file_features.get(file, "other")


def impact_map(result: Analysis) -> tuple[list[str], int, int] | None:
    """The diagram's lines, the nodes shown and all nodes. None if there is nothing to draw."""
    renamed = {c.previous_id: c.id for c in result.changes if c.previous_id}
    changed = {c.id: c for c in result.changes}
    reached = [i for i in result.impacted if i.kind != NodeKind.FILE and i.path]
    total = len(changed.keys() | {i.id for i in reached})
    if not total:
        return None

    shown: dict[str, None] = {}  # used as an ordered set
    lines: dict[tuple[str, str], float] = {}
    for item in _choose(reached):
        steps = [
            (renamed.get(e.target, e.target), renamed.get(e.source, e.source), e.confidence)
            for e in item.path
        ]
        new = {n for a, b, _ in steps for n in (a, b)} - shown.keys()
        if len(shown) + len(new) > MAX_NODES:
            continue
        for a, b, confidence in steps:
            shown.update({a: None, b: None})
            lines[a, b] = max(confidence, lines.get((a, b), 0))
    for change in changed:
        if len(shown) < MAX_NODES:
            shown.setdefault(change)

    scores = {i.id: i.score for i in result.impacted}
    kinds = {i.id: i.kind for i in result.impacted}
    gaps = set(result.test_gaps)
    ids = {node: f"n{n}" for n, node in enumerate(shown, 1)}
    groups: dict[str, list[str]] = {}
    for node in shown:
        if node.endswith(f":{NodeKind.TEST.value}") or kinds.get(node) == NodeKind.TEST:
            role, group = "test", "Tests"
        else:
            group = f"Feature: {feature_of(result, node.split('#')[0])}"
            if node in changed:
                role = "changed"
            elif node in gaps:
                role = "untested"
            else:
                role = "strong" if scores.get(node, 0) >= STRONG else "weaker"
        words = _WORDS[role]
        if node in changed and role == "test":
            words = "🧪 changed test"
        elif node in changed and changed[node].kind is ChangeKind.DELETED:
            words = "📝 deleted"
        elif node in changed and node in gaps:
            words = "📝 changed, no test"
        text = f'{ids[node]}["{words}: {label(short_name(node))}"]:::{role}'
        groups.setdefault(group, []).append(text)

    drawn = ["flowchart LR"]
    # Tests go last, since they are where the spread ends.
    for number, group in enumerate(sorted(groups, key=lambda g: g == "Tests"), 1):
        drawn.append(f'  subgraph g{number}["{label(group)}"]')
        drawn += [f"    {node}" for node in groups[group]]
        drawn.append("  end")
    for (a, b), confidence in lines.items():
        drawn.append(f"  {ids[a]} {'-->' if confidence >= _SOLID else '-.->'} {ids[b]}")
    drawn += [f"  classDef {name} {style}" for name, style in _STYLES.items()]
    return drawn, len(shown), total


def _choose(reached: Sequence[Impacted]) -> Iterable[Impacted]:
    """The strongest route, page and test first, so that each has a place. Then by strength."""
    first: dict[NodeKind, Impacted] = {}
    for item in reached:
        if item.kind in (NodeKind.ROUTE, NodeKind.PAGE, NodeKind.TEST):
            first.setdefault(item.kind, item)
    chosen = {i.id for i in first.values()}
    return [*first.values(), *(i for i in reached if i.id not in chosen)]


def feature_overview(result: Analysis) -> list[str] | None:
    """One box for each feature, only for changes too large for one map."""
    affected = [i for i in result.impacted if i.kind not in (NodeKind.FILE, NodeKind.TEST)]
    if len(affected) <= MAX_NODES:
        return None
    sources = {feature_of(result, c.file) for c in result.changes if not c.id.endswith(":test")}
    counts = Counter(feature_of(result, i.file) for i in affected)
    order = sorted(counts.keys() | sources, key=lambda f: (f not in sources, -counts[f], f))
    ids = {feature: f"f{n}" for n, feature in enumerate(order[:MAX_FEATURES], 1)}
    drawn = ["flowchart LR"]
    for feature, node in ids.items():
        parts = ["📝 changed"] if feature in sources else []
        if counts[feature]:
            parts.append(f"{counts[feature]} affected")
        role = "changed" if feature in sources else "weaker"
        drawn.append(f'  {node}["{label(feature)}: {", ".join(parts)}"]:::{role}')
    # One arrow into each feature: the strongest way the change gets there. Strength only falls
    # along a path, so these arrows can't form a circle.
    entered = set(sources)
    for item in affected:
        feature = feature_of(result, item.file)
        if feature in entered:
            continue
        entered.add(feature)
        steps = [feature_of(result, e.target.split("#")[0]) for e in item.path]
        before = next((f for f in reversed(steps) if f != feature), None)
        if before in ids and feature in ids:
            drawn.append(f"  {ids[before]} --> {ids[feature]}")
    if len(order) > len(ids):
        drawn.append(f'  more["and {len(order) - len(ids)} more features"]')
    drawn += [f"  classDef {name} {_STYLES[name]}" for name in ("changed", "weaker")]
    return drawn
