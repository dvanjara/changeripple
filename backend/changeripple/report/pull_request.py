"""The comment and check for a pull request. The same analysis always gives the same text."""

from collections.abc import Sequence
from dataclasses import dataclass

from changeripple.core.model import Analysis, AnalysisStatus, HiddenCharacter, Level
from changeripple.report.markdown import code, evidence, table
from changeripple.vcs.provider import MARKER, Check

# GitHub allows 65,536 characters in a comment and 65,535 in each part of a check.
MAX_COMMENT = 60_000
MAX_CHECK = 65_000
_COMMENT_ROWS = 10
_CHECK_ROWS = 300
_TOP_REASONS = 3


@dataclass(frozen=True)
class _Section:
    title: str
    rows: Sequence[Sequence[str]]
    header: Sequence[str] = ()  # a table if given, otherwise a list
    is_open: bool = True


def comment(result: Analysis, in_text: Sequence[HiddenCharacter] = ()) -> str:
    """`in_text` holds hidden characters from the pull request's own title and description."""
    lines = [MARKER, f"## ChangeRipple: {_headline(result)}", "", *_introduction(result)]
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


def _place(found: HiddenCharacter) -> str:
    return f"line {found.line}" if found.line else "file name"


def _name(node_id: str) -> str:
    return code(node_id.rsplit(":", 1)[0])


def _sections(result: Analysis, in_text: Sequence[HiddenCharacter]) -> list[_Section]:
    found = [
        *([h.code_point, f"pull request {h.file}, line {h.line}"] for h in in_text),
        *([h.code_point, f"{code(h.file)}, {_place(h)}"] for h in result.hidden),
    ]
    return [
        _Section("⚠️ Sensitive files changed, not read", [[code(p)] for p in result.sensitive]),
        _Section(
            "⚠️ Hidden characters, which can disguise what code does",
            found,
            ("Character", "Where"),
        ),
        _Section(
            "⚠️ Files not assessed",
            [[f"{code(s.path)}: {s.reason}"] for s in result.not_assessed],
        ),
        _Section(
            "⚠️ Frameworks not analysed",
            [
                [f"{code(f.name)}, from {code(f.evidence)}. Results may miss {f.missing}."]
                for f in result.frameworks
            ],
        ),
        _Section(
            "Tests to run, strongest first",
            [[_name(t.id), t.reason.value, f"{t.score:.2f}"] for t in result.tests],
            ("Test", "Why", "Strength"),
        ),
        _Section(
            "Affected features",
            [
                [code(f.name) + (" (critical)" if f.critical else ""), str(f.nodes)]
                for f in result.features
            ],
            ("Feature", "Symbols"),
        ),
        _Section("Affected code that no test reaches", [[_name(n)] for n in result.test_gaps]),
        _Section(
            "Changed and affected code",
            [
                *([_name(c.id), c.kind.value, ""] for c in result.changes),
                *(
                    [_name(i.id), f"affected {i.kind.value}", f"{i.score:.2f}"]
                    for i in result.impacted
                    if i.kind != "test"
                ),
            ],
            ("Code", "What", "Strength"),
            is_open=False,
        ),
        _Section(
            "References we couldn't resolve in these files",
            [
                [f"{code(f'{u.file}:{u.line}')}, {u.reason}: {code(u.text)}"]
                for u in result.unresolved
            ],
            is_open=False,
        ),
    ]


def _render(section: _Section, limit: int, rest: str) -> list[str]:
    if not section.rows:
        return []
    shown = section.rows[:limit]
    more = len(section.rows) - len(shown)
    title = f"{section.title} ({len(section.rows)})"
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
