"""Put untrusted text into Markdown safely.

Names, paths and code come from the pull request. Inside a code span nothing is interpreted:
no links, mentions, images, HTML or issue references.
"""

import re
from collections.abc import Sequence

from changeripple.core.hidden import reveal

_MAX_LENGTH = 160
# Letters and digits of any script, with hyphens, apostrophes and decimal points inside
_WORD = re.compile(
    r"([(\"']*)((?:[^\W_]|[\u0300-\u036f])+(?:[-'\u2019](?:[^\W_])+|(?<=\d)[.,]\d+)*%?)([.,;:!?)\"']*)"
)
_AROUND = re.compile(r"([(\"']*)(.*?)([.,;:!?)\"']*)")
_PLAIN = re.compile(r"[A-Za-z0-9 .,;()%/-]*")


def code(text: str) -> str:
    """A code span that is also safe inside a table."""
    # Cut first as well, since looking for hidden characters in a long text is slow.
    is_long = len(text) > _MAX_LENGTH
    text = reveal(" ".join(text[-_MAX_LENGTH:].split())) or " "
    if is_long or len(text) > _MAX_LENGTH:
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


def prose(text: str) -> str:
    """Sentences from the AI. Any word that Markdown or GitHub could interpret becomes code."""
    return " ".join(_word(w) for w in text.split())


def _word(word: str) -> str:
    if re.search(r"://|\bwww\.|\]\(", word, re.IGNORECASE):
        return "[link removed]"
    match = _WORD.fullmatch(word)
    # Commit IDs, and issues such as GH-1, become links
    if match and not re.fullmatch(r"(?=.*\d)[0-9a-f]{7,}|[a-z]+-\d+", match[2], re.IGNORECASE):
        return word
    before, inner, after = _AROUND.fullmatch(word).groups()  # type: ignore[union-attr]
    return f"{before}{code(inner)}{after}" if inner else code(word)


def _is_plain(text: str) -> bool:
    # GitHub turns names such as www.example.com, and long commit IDs, into links by itself.
    risky = re.search(r"[A-Za-z]\.\w|\w\.[A-Za-z]|/|\b[0-9a-f]{7,}\b", text)
    return len(text) <= _MAX_LENGTH and _PLAIN.fullmatch(text) is not None and not risky


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    def line(cells: Sequence[str]) -> str:
        return f"| {' | '.join(cells)} |"

    return [line(header), line(["---"] * len(header)), *map(line, rows)]
