"""The comment and check for a pull request. The same analysis always gives the same text."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import chain, islice

from changeripple.core.model import Analysis, AnalysisStatus, HiddenCharacter, Level
from changeripple.llm.schema import Facts, Outcome, Problem
from changeripple.report.markdown import code, evidence, prose, table
from changeripple.vcs.provider import MARKER, Check

# GitHub allows 65,536 characters in a comment and 65,535 in each part of a check.
MAX_COMMENT = 60_000
MAX_CHECK = 65_000
_COMMENT_ROWS = 10
_CHECK_ROWS = 300
_TOP_REASONS = 3
_MAX_ABOUT = 3


@dataclass(frozen=True)
class _Section:
    title: str
    count: int
    rows: Iterator[Sequence[str]]  # built only as far as they are shown
    header: Sequence[str] = ()  # a table if given, otherwise a list
    is_open: bool = True


def comment(
    result: Analysis,
    in_text: Sequence[HiddenCharacter] = (),
    outcome: Outcome | None = None,
    facts: Facts | None = None,
) -> str:
    """`in_text` holds hidden characters from the pull request's own title and description."""
    lines = [MARKER, f"## ChangeRipple: {_headline(result)}", "", *_introduction(result)]
    lines += _explanation(outcome, facts)
    for section in _sections(result, in_text):
        lines += _render(section, _COMMENT_ROWS, "the ChangeRipple check lists them")
    lines += ["", _footer(result)]
    return _fit(lines, MAX_COMMENT)


def check(result: Analysis, in_text: Sequence[HiddenCharacter] = ()) -> Check:
    headline = _headline(result)
    lines: list[str] = []
    for section in _sections(result, in_text):
        lines += _render(section, _CHECK_ROWS, "not listed here")
    low = result.status is AnalysisStatus.NO_IMPACT or (
        result.risk is not None and result.risk.band is Level.LOW
    )
    sure = result.confidence.level is not Level.LOW
    return Check(
        conclusion="success" if low and sure else "neutral",
        title=headline[0].upper() + headline[1:],
        summary=_fit([*_introduction(result), "", _footer(result)], MAX_CHECK),
        text=_fit(lines, MAX_CHECK),
    )


def failure(run_url: str) -> tuple[str, Check]:
    """For when there is no result. It must never look as if the change were fine."""
    message = "The analysis did not finish, so **the risk of this change is unknown**."
    detail = f"[See the run]({run_url}) for the reason, or use its *Re-run jobs* button."
    title = "analysis failed, risk unknown"
    body = "\n".join([MARKER, f"## ChangeRipple: {title}", "", message, "", detail])
    return body, Check("neutral", title.capitalize(), f"{message}\n\n{detail}", "")


def _headline(result: Analysis) -> str:
    if result.status is AnalysisStatus.NOT_ASSESSED or result.risk is None:
        return "not assessed"
    if result.confidence.level is Level.LOW:
        return f"score {result.risk.score} of 100, but low confidence"
    if result.status is AnalysisStatus.NO_IMPACT:
        return "no impact found"
    return f"{result.risk.band.value} risk, {result.risk.score} of 100"


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _introduction(result: Analysis) -> list[str]:
    if result.status is AnalysisStatus.NOT_ASSESSED:
        return ["None of the changed files can be analysed. **This doesn't mean low risk.**"]
    if result.status is AnalysisStatus.NO_IMPACT:
        lines = ["The analysed code behaves the same: no function, class or route has changed."]
    else:
        affected = sum(1 for i in result.impacted if i.kind not in ("test", "file"))
        lines = [
            f"**{_count(len(result.changes), 'symbol', 'symbols')} changed, "
            f"{affected} more affected, {_count(len(result.tests), 'test', 'tests')} to run.**"
        ]
    lines += ["", f"Analysis confidence: **{result.confidence.level.value}**"]
    lines += [f"- {evidence(reason)}" for reason in result.confidence.reasons]
    if result.risk and result.status is AnalysisStatus.ASSESSED:
        factors = sorted(result.risk.factors, key=lambda f: -f.points)
        lines += ["", "### Main reasons for the score"]
        lines += [
            f"- **{f.name}, {f.points:.0f} of {f.max_points}:** "
            f"{'; '.join(evidence(e) for e in f.evidence)}"
            for f in factors[:_TOP_REASONS]
            if f.points
        ]
    return lines


def _explanation(outcome: Outcome | None, facts: Facts | None) -> list[str]:
    """Kept apart from the measured facts, and never part of the check."""
    if outcome is None or outcome.status == "off":
        return []
    if outcome.explanation is None or facts is None:
        reason = outcome.problem.value if outcome.problem else Problem.MISSING.value
        return ["", f"*No AI explanation: {reason}. The results here don't depend on it.*"]
    answer = outcome.explanation

    def about(ids: Sequence[str]) -> str:
        names = [code(facts.nodes[i].name) for i in dict.fromkeys(ids)]
        more = len(names) - _MAX_ABOUT
        return ", ".join(names[:_MAX_ABOUT]) + (f" and {more} more" if more > 0 else "")

    lines = ["", "### AI explanation", "", "> AI-generated, please verify."]
    if facts.trimmed:
        lines.append("> The AI saw only part of this change, because it is large.")
    lines += ["", f"**Summary:** {prose(answer.summary)}"]
    if answer.failure_scenarios:
        lines += ["", "**What could go wrong:**"]
        lines += [
            f"- Possible: {prose(s.description)} <sub>About {about(s.node_ids)}</sub>"
            for s in answer.failure_scenarios
        ]
    if answer.suggested_tests:
        lines += ["", "**Tests to consider adding:**"]
        lines += [
            f"- **Test:** {prose(t.title.rstrip('.'))}. {prose(t.reason)} "
            f"<sub>About {about(t.node_ids)}</sub>"
            for t in answer.suggested_tests
        ]
    return [*lines, "", "<sub>Was this explanation useful? React with 👍 or 👎.</sub>"]


def _place(found: HiddenCharacter) -> str:
    return f"line {found.line}" if found.line else "file name"


def _name(node_id: str) -> str:
    return code(node_id.rsplit(":", 1)[0])


def _sections(result: Analysis, in_text: Sequence[HiddenCharacter]) -> list[_Section]:
    affected = [i for i in result.impacted if i.kind != "test"]
    return [
        _Section(
            "⚠️ Sensitive files changed, not read",
            len(result.sensitive),
            ([code(p)] for p in result.sensitive),
        ),
        _Section(
            "⚠️ Hidden characters, which can disguise what code does",
            len(in_text) + len(result.hidden),
            chain(
                ([h.code_point, f"pull request {h.file}, line {h.line}"] for h in in_text),
                ([h.code_point, f"{code(h.file)}, {_place(h)}"] for h in result.hidden),
            ),
            ("Character", "Where"),
        ),
        _Section(
            "⚠️ Files not assessed",
            len(result.not_assessed),
            ([f"{code(s.path)}: {s.reason}"] for s in result.not_assessed),
        ),
        _Section(
            "⚠️ Frameworks not analysed",
            len(result.frameworks),
            (
                [f"{code(f.name)}, from {code(f.evidence)}. Results may miss {f.missing}."]
                for f in result.frameworks
            ),
        ),
        _Section(
            "Tests to run, strongest first",
            len(result.tests),
            ([_name(t.id), t.reason.value, f"{t.score:.2f}"] for t in result.tests),
            ("Test", "Why", "Strength"),
        ),
        _Section(
            "Affected features",
            len(result.features),
            (
                [code(f.name) + (" (critical)" if f.critical else ""), str(f.nodes)]
                for f in result.features
            ),
            ("Feature", "Symbols"),
        ),
        _Section(
            "Affected code that no test reaches",
            len(result.test_gaps),
            ([_name(n)] for n in result.test_gaps),
        ),
        _Section(
            "Changed and affected code",
            len(result.changes) + len(affected),
            chain(
                ([_name(c.id), c.kind.value, ""] for c in result.changes),
                ([_name(i.id), f"affected {i.kind.value}", f"{i.score:.2f}"] for i in affected),
            ),
            ("Code", "What", "Strength"),
            is_open=False,
        ),
        _Section(
            "References we couldn't resolve in these files",
            len(result.unresolved),
            (
                [f"{code(f'{u.file}:{u.line}')}, {u.reason}: {code(u.text)}"]
                for u in result.unresolved
            ),
            is_open=False,
        ),
    ]


def _render(section: _Section, limit: int, rest: str) -> list[str]:
    if not section.count:
        return []
    shown = list(islice(section.rows, limit))
    more = section.count - len(shown)
    title = f"{section.title} ({section.count})"
    body = table(section.header, shown) if section.header else [f"- {r[0]}" for r in shown]
    if more:
        body += ["", f"… and {more} more; {rest}."]
    if section.is_open:
        return ["", f"### {title}", "", *body]
    return ["", f"<details><summary>{title}</summary>", "", *body, "", "</details>"]


def _footer(result: Analysis) -> str:
    version = f" Scoring version {result.risk.scoring_version}." if result.risk else ""
    return (
        f"<sub>Compared {result.head[:10]} with {result.base[:10]}.{version} The score is a "
        "rule-based summary, not a probability. This check never blocks a merge.</sub>"
    )


def _fit(lines: list[str], limit: int) -> str:
    """Cut whole lines from the end if the text is too long, and say so."""
    text = "\n".join(lines).strip()
    if len(text) <= limit:
        return text
    note = "\n\n**The rest was cut, because GitHub limits the length.**"
    closing = "\n\n</details>"
    kept = text[: limit - len(note) - len(closing)].rsplit("\n", 1)[0]
    is_inside = kept.count("<details>") > kept.count("</details>")
    return kept + (closing if is_inside else "") + note
