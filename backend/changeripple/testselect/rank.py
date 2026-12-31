"""Order the tests worth running: changed ones, then covered ones, then by path score."""

from collections.abc import Collection, Sequence

from changeripple.core.model import (
    Change,
    ChangeKind,
    Impacted,
    Node,
    NodeKind,
    RankReason,
    RecommendedTest,
)

_ORDER = {RankReason.CHANGED: 0, RankReason.COVERAGE: 1, RankReason.GRAPH: 2}


def rank_tests(
    nodes: Collection[Node],
    changes: Sequence[Change],
    impacted: Sequence[Impacted],
    covering: Collection[str] = (),
) -> tuple[RecommendedTest, ...]:
    tests = [n for n in nodes if n.kind == NodeKind.TEST]
    test_files = {n.file for n in tests}
    edited = {c.file for c in changes if c.file in test_files and c.kind != ChangeKind.DELETED}
    changed_ids = {c.id for c in changes}
    reached = {i.id: i for i in impacted}
    found = []
    for test in tests:
        hit = reached.get(test.id)
        if test.id in changed_ids or test.file in edited:
            reason, score = RankReason.CHANGED, 1.0 if test.id in changed_ids else 0.5
        elif test.id in covering:
            reason, score = RankReason.COVERAGE, hit.score if hit else 0.0
        elif hit:
            reason, score = RankReason.GRAPH, hit.score
        else:
            continue
        found.append(
            RecommendedTest(
                id=test.id,
                file=test.file,
                start=test.start,
                reason=reason,
                score=score,
                path=hit.path if hit else (),
            )
        )
    return tuple(sorted(found, key=lambda t: (_ORDER[t.reason], -t.score, t.id)))
