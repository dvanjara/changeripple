"""Put untrusted text into Markdown safely.

Names, paths and code come from the pull request. Inside a code span nothing is interpreted:
no links, mentions, images, HTML or issue references.
"""

import re
from collections.abc import Sequence

from changeripple.core.hidden import reveal

_MAX_LENGTH = 160
_PLAIN = re.compile(r"[A-Za-z0-9 .,;()%/-]*")


def code(text: str) -> str:
    """A code span that is also safe inside a table."""
    text = reveal(" ".join(text.split())) or " "
    if len(text) > _MAX_LENGTH:
        # The end of a path says more than its start.
        text = "…" + text[1 - _MAX_LENGTH :]
    # A pipe ends a table cell even inside a code span, and escaping it shows the backslash
    # outside a table. This look-alike is right in both.
    text = text.replace("|", "\u00a6")
    fence = "`" * (max((len(run) for run in re.findall("`+", text)), default=0) + 1)
    pad = " " if text[0] == "`" or text[-1] == "`" else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def evidence(text: str) -> str:
    """Our own words as they are, and anything after "label: " that isn't plain as code."""
    label, separator, rest = text.partition(": ")
    if separator and _is_plain(label):
        return f"{label}: {rest if _is_plain(rest) else code(rest)}"
    return text if _is_plain(text) else code(text)


def _is_plain(text: str) -> bool:
    # GitHub turns names such as www.example.com, and long commit IDs, into links by itself.
    risky = re.search(r"[A-Za-z]\.\w|\w\.[A-Za-z]|/|\b[0-9a-f]{7,}\b", text)
    return len(text) <= _MAX_LENGTH and _PLAIN.fullmatch(text) is not None and not risky


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    def line(cells: Sequence[str]) -> str:
        return f"| {' | '.join(cells)} |"

    return [line(header), line(["---"] * len(header)), *map(line, rows)]
