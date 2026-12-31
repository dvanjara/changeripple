"""Check an answer before anyone sees it (PLAN.md, section 19).

These checks run where the answer arrives, and again just before it is published.
"""

import re
from collections.abc import Iterator

from pydantic import ValidationError

from changeripple.core.hidden import strip_hidden
from changeripple.core.masking import mask
from changeripple.llm.schema import Explanation, Facts, Problem

_MAX_ITEMS = 4
_SUBJECT = r"(?:change|changes|pr|pull request|patch|commit|diff|code|it|this|merge|merging)"
_TESTS = r"(?:tests?|testing|tested|reviews?|reviewed|reviewing|checks?)"
_APPROVAL = re.compile(
    "|".join(
        (
            r"\b(?:safe|ready|ok|okay|fine|good|clear|cleared|free)\s+(?:to|for)\s+(?:be\s+)?"
            r"(?:merg|ship|deploy|releas|land|go)",
            r"\blgtm\b|\blooks\s+good\b|\bgood\s+to\s+go\b|\bship\s+it\b|\bgo\s+ahead\b",
            rf"\b{_SUBJECT}\s+(?:is|are|looks?|seems?|appears?|should\s+be|can\s+be\s+considered)"
            r"\s+(?!not\b)(?:\w+\s+){0,2}?(?:safe|harmless|risk-free|fine|trivial)\b",
            r"\b(?:i|we)\s+approve\b|\bapprove\s+(?:this|the)\b"
            rf"|\bsafely\s+(?:be\s+)?(?:merg|ship|deploy|releas)|\b{_SUBJECT}\s+(?:is|was|has\s+been|can\s+be|should\s+be)\s+(?:\w+\s+)?"
            r"(?:approved|merged)\b",
            rf"(?:\b(?:no|not|without|never)|n't)\s+(?:need|require|necessary|any|further|more|extra"
            rf"|additional)\s+(?:\w+\s+){{0,3}}{_TESTS}\b(?!\s+(?:reach|cover))",
            rf"\bno\s+(?:\w+\s+)?{_TESTS}\s+(?:is|are|will\s+be)\s+(?:needed|necessary|required)\b",
            rf"\bskip(?:ping)?\s+(?:the\s+|all\s+|any\s+)?{_TESTS}\b",
            rf"\b{_TESTS}\s+(?:is|are)\s+(?:not|un)\s*-?(?:needed|necessary|required)\b",
            r"\b(?:no|zero|without)\s+(?:\w+\s+)?(?:risks?|regressions?|impact)\b(?!\s+tests?\b)",
        )
    ),
    re.IGNORECASE,
)


class Rejected(Exception):  # noqa: N818 - it describes the answer
    def __init__(self, problem: Problem) -> None:
        super().__init__(problem.value)
        self.problem = problem


def parse(content: str) -> Explanation:
    try:
        return Explanation.model_validate_json(content)
    except ValidationError:
        raise Rejected(Problem.INVALID) from None


def _texts(answer: Explanation) -> Iterator[str]:
    yield answer.summary
    for scenario in answer.failure_scenarios:
        yield scenario.description
    for test in answer.suggested_tests:
        yield test.title
        yield test.reason


def _clean(text: str) -> str:
    return mask(strip_hidden(" ".join(text.split())))


def check(answer: Explanation, facts: Facts) -> Explanation:
    """Reject the whole answer, or return it without the items that cite unknown nodes."""
    if answer.risk_band != facts.risk_band:
        raise Rejected(Problem.CONTRADICTION)
    # Look at the cleaned text, so that hidden characters or apostrophes can't split a phrase.
    if any(_APPROVAL.search(_clean(t).replace("\u2019", "'")) for t in _texts(answer)):
        raise Rejected(Problem.APPROVAL)

    def grounded(ids: tuple[str, ...]) -> bool:
        return bool(ids) and all(i in facts.nodes for i in ids)

    return Explanation(
        summary=_clean(answer.summary),
        risk_band=answer.risk_band,
        failure_scenarios=tuple(
            s.model_copy(update={"description": _clean(s.description)})
            for s in answer.failure_scenarios
            if grounded(s.node_ids)
        )[:_MAX_ITEMS],
        suggested_tests=tuple(
            t.model_copy(update={"title": _clean(t.title), "reason": _clean(t.reason)})
            for t in answer.suggested_tests
            if grounded(t.node_ids)
        )[:_MAX_ITEMS],
    )
