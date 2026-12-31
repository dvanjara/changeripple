"""The comment and check for a pull request. The same analysis always gives the same text."""

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import chain, islice
from urllib.parse import quote

from changeripple.core.model import (
    Analysis,
    AnalysisStatus,
    ChangeKind,
    Edge,
    HiddenCharacter,
    Level,
    RunnerTool,
)
from changeripple.llm.schema import Facts, Outcome, Problem
from changeripple.report.diagram import feature_overview, impact_map, short_name
from changeripple.report.map_link import map_link
from changeripple.report.markdown import code, evidence, prose, table
from changeripple.vcs.provider import MARKER, Check

# GitHub allows 65,536 characters in a comment and 65,535 in each part of a check.
MAX_COMMENT = 60_000
MAX_CHECK = 65_000
_COMMENT_ROWS = 10
_CHECK_ROWS = 300
_WARNING_ROWS = 5
_TOP_REASONS = 3
_MAX_EVIDENCE = 3
_MAX_ABOUT = 3
_MAX_LINK = 500
_MAX_COMMAND_FILES = 15
_MAP = "Impact map"
_LINK_TEXT = 100  # more than the words and marks around the link to the map

_ICONS = {Level.LOW: "🟢", Level.MEDIUM: "🟡", Level.HIGH: "🔴"}
_COMMANDS = {
    RunnerTool.PYTEST: "pytest",
    RunnerTool.PLAYWRIGHT: "npx playwright test",
    RunnerTool.VITEST: "npx vitest run",
    RunnerTool.JEST: "npx jest",
}
# People paste these into a shell, so a name with anything special in it is left out.
_SAFE_PATH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")


@dataclass(frozen=True)
class _Section:
    """A list or table that may be too long to show in full."""

    title: str
    count: int
    rows: Iterator[Sequence[str]]  # built only as far as they are shown
    header: Sequence[str] = ()  # a table if given, otherwise a list


@dataclass(frozen=True)
class _Block:
    """A part of the comment. Closed ones can be left out if the comment is too long."""

    title: str
    lines: Sequence[str]
    is_open: bool = True

    def text(self) -> str:
        body = "\n".join(self.lines)
        if not self.title:
            return body
        if self.is_open:
            return f"### {self.title}\n\n{body}"
        return f"<details><summary><b>{self.title}</b></summary>\n\n{body}\n\n</details>"


def comment(
    result: Analysis,
    in_text: Sequence[HiddenCharacter] = (),
    outcome: Outcome | None = None,
    facts: Facts | None = None,
    source: str = "",
    map_page: str = "",
    number: int = 0,
) -> str:
    """`in_text` holds hidden characters from the pull request's own title and description.
    `source` is the repository's web address, for links to the code. `map_page` is the address
    of the interactive map, and `number` the pull request it names."""
    rest = "the ChangeRipple check lists them"

    def rows(section: _Section, is_open: bool = False) -> _Block | None:
        if not section.count:
            return None
        title = f"{section.title} ({section.count})"
        return _Block(title, _rows(section, _COMMENT_ROWS, rest), is_open)

    link = _linker(result, source)
    blocks = [
        _Block("", [MARKER, f"## {_icon(result)} ChangeRipple: {_headline(result)}"]),
        _Block("", _introduction(result)),
        _warnings(result, in_text),
        _map(result),
        _reasons(result),
        _tests(result, link, rest),
        _breakdown(result),
        _overview(result),
        rows(_features(result)),
        rows(_affected(result, link)),
        rows(_gaps(result, link)),
        _explanation(outcome, facts),
        rows(_unresolved(result, link)),
        _Block("", [_footer(result), "<sub>Was this report useful? React with 👍 or 👎.</sub>"]),
    ]
    kept = [b for b in blocks if b and b.lines]
    text = _assemble(kept, MAX_COMMENT)
    # The map only gets the space that the report leaves.
    room = MAX_COMMENT - len(text) - _LINK_TEXT
    after = next((n for n, b in enumerate(kept, 1) if b.title == _MAP), 0)
    url = _drawn_link(result, map_page, source, number, room) if after else None
    if url is None:
        return text
    kept.insert(after, _Block("", [f"**[🌊 Open the interactive map]({url})**"]))
    return _assemble(kept, MAX_COMMENT)


def _assemble(blocks: list[_Block], limit: int) -> str:
    """Leave out closed blocks from the bottom up until the rest fits, and name them."""
    dropped: list[str] = []
    while True:
        note = f"*Left out, because GitHub limits the length: {', '.join(reversed(dropped))}.*"
        parts = [b.text() for b in blocks]
        if dropped:
            parts.insert(-1, note)
        text = "\n\n".join(parts)
        closed = [n for n, b in enumerate(blocks) if not b.is_open]
        if len(text) <= limit or not closed:
            return _fit(text.split("\n"), limit)
        dropped.append(blocks.pop(closed[-1]).title)


def check(result: Analysis, in_text: Sequence[HiddenCharacter] = (), source: str = "") -> Check:
    headline = _headline(result)
    link = _linker(result, source)
    lines: list[str] = []
    for section in (
        *_warning_sections(result, in_text),
        _test_section(result, link),
        _features(result),
        _gaps(result, link),
        _affected(result, link),
        _unresolved(result, link),
    ):
        if section.count:
            lines += ["", f"### {section.title} ({section.count})", ""]
            lines += _rows(section, _CHECK_ROWS, "not listed here")
    low = result.status is AnalysisStatus.NO_IMPACT or (
        result.risk is not None and result.risk.band is Level.LOW
    )
    sure = result.confidence.level is not Level.LOW
    summary = [*_introduction(result)]
    if reasons := _reasons(result):
        summary += ["", reasons.text()]
    return Check(
        conclusion="success" if low and sure else "neutral",
        title=headline[0].upper() + headline[1:],
        summary=_fit([*summary, "", _footer(result)], MAX_CHECK),
        text=_fit(lines, MAX_CHECK),
    )


def failure(run_url: str) -> tuple[str, Check]:
    """For when there is no result. It must never look as if the change were fine."""
    message = "The analysis did not finish, so **the risk of this change is unknown**."
    detail = f"[See the run]({run_url}) for the reason, or use its *Re-run jobs* button."
    title = "analysis failed, risk unknown"
    body = "\n".join([MARKER, f"## ⚪ ChangeRipple: {title}", "", message, "", detail])
    return body, Check("neutral", title.capitalize(), f"{message}\n\n{detail}", "")


def _icon(result: Analysis) -> str:
    if (
        result.status is AnalysisStatus.NOT_ASSESSED
        or result.risk is None
        or result.confidence.level is Level.LOW
    ):
        return "⚪"  # never green when we don't know
    return "🟢" if result.status is AnalysisStatus.NO_IMPACT else _ICONS[result.risk.band]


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
        line = "The analysed code behaves the same: no function, class or route has changed."
    else:
        affected = sum(1 for i in result.impacted if i.kind not in ("test", "file"))
        line = (
            f"**{_count(len(result.changes), 'symbol', 'symbols')} changed, "
            f"{affected} more affected, {_count(len(result.tests), 'test', 'tests')} to run.**"
        )
    reasons = "; ".join(evidence(r) for r in result.confidence.reasons)
    detail = f" ({reasons})" if reasons else ""
    return [f"{line} Analysis confidence: **{result.confidence.level.value}**{detail}"]


def _warning_sections(result: Analysis, in_text: Sequence[HiddenCharacter]) -> tuple[_Section, ...]:
    return (
        _Section(
            "Sensitive files changed, not read",
            len(result.sensitive),
            ([code(p)] for p in result.sensitive),
        ),
        _Section(
            "Hidden characters, which can disguise what code does",
            len(in_text) + len(result.hidden),
            chain(
                ([f"{h.code_point} in the pull request {h.file}, line {h.line}"] for h in in_text),
                ([f"{h.code_point} in {code(h.file)}, {_place(h)}"] for h in result.hidden),
            ),
        ),
        _Section(
            "Files not assessed",
            len(result.not_assessed),
            ([f"{code(s.path)}: {s.reason}"] for s in result.not_assessed),
        ),
        _Section(
            "Frameworks not analysed",
            len(result.frameworks),
            (
                [f"{code(f.name)}, from {code(f.evidence)}. Results may miss {f.missing}."]
                for f in result.frameworks
            ),
        ),
    )


def _warnings(result: Analysis, in_text: Sequence[HiddenCharacter]) -> _Block | None:
    lines: list[str] = []
    if result.confidence.level is Level.LOW and result.status is not AnalysisStatus.NOT_ASSESSED:
        lines.append("> **Low confidence:** much of this change couldn't be analysed.")
    for section in _warning_sections(result, in_text):
        if section.count:
            shown = [row[0] for row in islice(section.rows, _WARNING_ROWS)]
            more = section.count - len(shown)
            tail = f"; and {more} more, listed in the ChangeRipple check" if more else ""
            text = "; ".join(shown)
            lines += [">"] if lines else []
            lines.append(f"> **{section.title}:** {text}{tail}")
    return _Block("", ["> [!WARNING]", *lines]) if lines else None


def _drawn(draw: Callable[[], list[str] | None]) -> list[str]:
    """A diagram is an extra: a problem with it must never cost the report."""
    try:
        return draw() or []
    except Exception:
        return ["*The diagram couldn't be drawn. The tables have the same facts.*"]


def _drawn_link(result: Analysis, page: str, source: str, number: int, room: int) -> str | None:
    """An extra like the diagrams, so a problem with it must never cost the report either."""
    try:
        return map_link(result, page, source, number, room)
    except Exception:
        return None


def _mermaid(lines: Iterable[str]) -> list[str]:
    return ["```mermaid", *lines, "```"]


def _map(result: Analysis) -> _Block | None:
    def draw() -> list[str] | None:
        found = impact_map(result)
        if found is None:
            return None
        lines, shown, total = found
        legend = (
            "<sub>Arrows show how the change spreads, from changed code to the code and tests "
            f"that use it. A dotted arrow is a less certain link. {shown} of {total} shown.</sub>"
        )
        return [*_mermaid(lines), "", legend]

    if result.status is not AnalysisStatus.ASSESSED:
        return None
    return _Block(_MAP, _drawn(draw))


def _overview(result: Analysis) -> _Block | None:
    def draw() -> list[str] | None:
        lines = feature_overview(result)
        return _mermaid(lines) if lines else None

    return _Block("Feature overview", _drawn(draw), is_open=False)


def _proof(found: Sequence[str]) -> str:
    more = len(found) - _MAX_EVIDENCE
    text = "; ".join(evidence(e) for e in found[:_MAX_EVIDENCE])
    return text + (f"; and {more} more" if more > 0 else "")


def _reasons(result: Analysis) -> _Block | None:
    if result.risk is None or result.status is not AnalysisStatus.ASSESSED:
        return None
    factors = sorted(result.risk.factors, key=lambda f: -f.points)
    lines = [
        f"- **{f.name}, {f.points:.0f} of {f.max_points}:** {_proof(f.evidence)}"
        for f in factors[:_TOP_REASONS]
        if f.points
    ]
    return _Block("Main reasons for the score", lines)


def _breakdown(result: Analysis) -> _Block | None:
    if result.risk is None or result.status is not AnalysisStatus.ASSESSED:
        return None

    def bar(points: float, most: int) -> str:
        full = round(10 * points / most) if most else 0
        return f"`{'█' * full}{'░' * (10 - full)} {points:.0f}/{most}`"

    rows = [
        (f.name, bar(f.points, f.max_points), _proof(f.evidence) or "nothing found")
        for f in result.risk.factors
    ]
    return _Block(
        f"Risk breakdown ({result.risk.score} of 100)",
        table(("Factor", "Points", "Evidence"), rows),
        is_open=False,
    )


_Link = Callable[[str, str, int, bool], str]


def _linker(result: Analysis, source: str) -> _Link:
    def link(text: str, file: str, line: int, deleted: bool = False) -> str:
        """`text` as code, linked to the exact line at the analysed commit."""
        commit = result.base if deleted else result.head
        url = f"{source}/blob/{commit}/{quote(file)}#L{line}"
        return f"[{code(text)}]({url})" if source and len(url) <= _MAX_LINK else code(text)

    return link


def _plain_id(node_id: str) -> str:
    return node_id.rsplit(":", 1)[0]


def _test_section(result: Analysis, link: _Link) -> _Section:
    return _Section(
        "Tests to run, strongest first",
        len(result.tests),
        (
            [link(_plain_id(t.id), t.file, t.start, False), t.reason.value, f"{t.score:.2f}"]
            for t in result.tests
        ),
        ("Test", "Why", "Strength"),
    )


def _tests(result: Analysis, link: _Link, rest: str) -> _Block | None:
    if result.status is not AnalysisStatus.ASSESSED:
        return None
    if not result.tests:
        return _Block("Tests to run", ["No existing test reaches this change."])
    section = _test_section(result, link)
    lines = [*_rows(section, _COMMENT_ROWS, rest), *_commands(result)]
    return _Block(f"{section.title} ({section.count})", lines)


def _commands(result: Analysis) -> list[str]:
    """How to run the files that hold the recommended tests, in the order of the tests."""
    runners = {r.file: r for r in result.runners}
    files = list(dict.fromkeys(t.file for t in result.tests))
    groups: dict[tuple[str, RunnerTool], list[str]] = {}
    left_out = 0
    for file in files:
        runner = runners.get(file)
        inside = file if runner is None or runner.folder == "." else file[len(runner.folder) + 1 :]
        if runner is None or not _SAFE_PATH.fullmatch(inside) or len(inside) > _MAX_LINK // 2:
            left_out += 1
            continue
        groups.setdefault((runner.folder, runner.tool), []).append(inside)
    lines: list[str] = []
    for (folder, tool), names in groups.items():
        where = "the top folder" if folder == "." else code(folder)
        some = names[:_MAX_COMMAND_FILES]
        left_out += len(names) - len(some)
        lines += ["", f"Run in {where}:", "", "```sh", f"{_COMMANDS[tool]} {' '.join(some)}", "```"]
    if lines and left_out:
        files_are = _count(left_out, "test file is", "test files are")
        lines += ["", f"{files_are} not in these commands."]
    return lines


def _features(result: Analysis) -> _Section:
    return _Section(
        "Affected features",
        len(result.features),
        (
            [code(f.name) + (" (critical)" if f.critical else ""), str(f.nodes)]
            for f in result.features
        ),
        ("Feature", "Symbols"),
    )


def _path(edges: Sequence[Edge]) -> str:
    """From the changed symbol out to this one."""
    names = [short_name(edges[0].target), *(short_name(e.source) for e in edges)] if edges else []
    if len(names) > 5:
        names = [*names[:2], "…", *names[-2:]]
    return code(" → ".join(names)) if names else ""


def _affected(result: Analysis, link: _Link) -> _Section:
    affected = [i for i in result.impacted if i.kind != "test"]
    return _Section(
        "Changed and affected code",
        len(result.changes) + len(affected),
        chain(
            (
                [
                    link(_plain_id(c.id), c.file, c.start, c.kind is ChangeKind.DELETED),
                    c.kind.value, "", "",
                ]
                for c in result.changes
            ),
            (
                [
                    link(_plain_id(i.id), i.file, i.start, False),
                    f"affected {i.kind.value}", f"{i.score:.2f}", _path(i.path),
                ]
                for i in affected
            ),
        ),
        ("Code", "What", "Strength", "How the change gets there"),
    )  # fmt: skip


def _gaps(result: Analysis, link: _Link) -> _Section:
    starts = {c.id: (c.file, c.start) for c in result.changes}
    starts |= {i.id: (i.file, i.start) for i in result.impacted}
    return _Section(
        "Affected code that no test reaches",
        len(result.test_gaps),
        (
            [link(_plain_id(n), *starts[n], False)] if n in starts else [code(_plain_id(n))]
            for n in result.test_gaps
        ),
    )


def _unresolved(result: Analysis, link: _Link) -> _Section:
    return _Section(
        "References we couldn't resolve in these files",
        len(result.unresolved),
        (
            [f"{link(f'{u.file}:{u.line}', u.file, u.line, False)}, {u.reason}: {code(u.text)}"]
            for u in result.unresolved
        ),
    )


def _rows(section: _Section, limit: int, rest: str) -> list[str]:
    shown = list(islice(section.rows, limit))
    more = section.count - len(shown)
    body = table(section.header, shown) if section.header else [f"- {r[0]}" for r in shown]
    if more:
        body += ["", f"… and {more} more; {rest}."]
    return body


def _explanation(outcome: Outcome | None, facts: Facts | None) -> _Block | None:
    """Kept apart from the measured facts, and never part of the check."""
    if outcome is None or outcome.status == "off":
        return None
    if outcome.explanation is None or facts is None:
        reason = outcome.problem.value if outcome.problem else Problem.MISSING.value
        return _Block("", [f"*No AI explanation: {reason}. The results don't depend on it.*"])
    answer = outcome.explanation

    def about(ids: Sequence[str]) -> str:
        names = [code(facts.nodes[i].name) for i in dict.fromkeys(ids)]
        more = len(names) - _MAX_ABOUT
        return ", ".join(names[:_MAX_ABOUT]) + (f" and {more} more" if more > 0 else "")

    lines = []
    if facts.trimmed:
        lines += ["*The AI saw only part of this change, because it is large.*", ""]
    lines += [f"**Summary:** {prose(answer.summary)}"]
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
    return _Block("🤖 AI explanation: AI-generated, please verify", lines, is_open=False)


def _place(found: HiddenCharacter) -> str:
    return f"line {found.line}" if found.line else "file name"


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
