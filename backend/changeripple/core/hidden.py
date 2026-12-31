"""Find characters that are invisible or reorder text, and so can hide what code really does.

Normal uses are left alone: joined emoji, flags, scripts that need joiners, direction marks
in right-to-left text, and a byte-order mark at the start of a file.
"""

import unicodedata
from collections.abc import Iterator

_BOM = "\ufeff"
_ZWNJ, _ZWJ = "\u200c", "\u200d"
_MARKS = {"\u200e", "\u200f", "\u061c"}
_TAG_END = "\U000e007f"
# The three flags that Unicode recommends: England, Scotland and Wales
_FLAGS = {
    "\U0001f3f4" + "".join(chr(0xE0000 + ord(c)) for c in region) + _TAG_END
    for region in ("gbeng", "gbsct", "gbwls")
}
# Invisible, although Unicode counts them as letters or marks
_BLANK = {"\u115f", "\u1160", "\u3164", "\uffa0", "\u034f", "\u17b4", "\u17b5", "\u2800"}
# Format characters that do have a visible form
_VISIBLE = {*range(0x600, 0x606), 0x6DD, 0x70F, 0x890, 0x891, 0x8E2, 0x110BD, 0x110CD}
_JOINING_SCRIPTS = (
    (0x600, 0x8FF), (0x900, 0xDFF), (0xF00, 0x109F), (0x1780, 0x18AF), (0xFB50, 0xFDFF),
    (0xFE70, 0xFEFC), (0x11000, 0x11FFF), (0x1E900, 0x1E95F),
)  # fmt: skip


def _is_selector(char: str) -> bool:
    return "\ufe00" <= char <= "\ufe0f" or "\U000e0100" <= char <= "\U000e01ef"


def _is_suspect(char: str) -> bool:
    if char in "\t\n\r\f" or ord(char) in _VISIBLE:
        return False
    return (
        unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp")
        or char in _BLANK
        or _is_selector(char)
    )


def _joins_script(char: str) -> bool:
    return any(low <= ord(char) <= high for low, high in _JOINING_SCRIPTS)


def _is_symbol(char: str) -> bool:
    """An emoji, or part of one."""
    return unicodedata.category(char) in ("So", "Sk") or char == "\ufe0f"


def _is_normal(line: str, at: int) -> bool:
    char = line[at]
    before, after = line[at - 1 : at], line[at + 1 : at + 2]
    if char in _MARKS:
        return any(unicodedata.bidirectional(c) in ("R", "AL") for c in line if c not in _MARKS)
    if char in (_ZWJ, _ZWNJ) and before and _joins_script(before):
        return True
    if char == _ZWJ:
        return bool(before and after) and _is_symbol(before) and _is_symbol(after)
    if "\ufe00" <= char <= "\ufe0f":
        # After a symbol, or in keycaps such as 1️⃣. A chain of them can carry a message.
        keycap = before in tuple("0123456789#*") and after == "\u20e3"
        plain = bool(before) and not before.isspace() and not before.isascii()
        return keycap or (plain and not _is_suspect(before))
    if _is_selector(char):
        return bool(before) and unicodedata.name(before, "").startswith("CJK")
    return False


def hidden_characters(text: str) -> Iterator[tuple[int, str]]:
    """The line and code point, such as `U+202E`, of each suspicious character."""
    # Split on "\n" only: other line separators are among the characters to report.
    for number, line in enumerate(text.removeprefix(_BOM).split("\n"), 1):
        if line.isascii() and line.isprintable():
            continue
        skip: set[int] = set()
        for flag in _FLAGS:
            start = line.find(flag)
            while start >= 0:
                skip |= set(range(start, start + len(flag)))
                start = line.find(flag, start + len(flag))
        for at, char in enumerate(line):
            if _is_suspect(char) and at not in skip and not _is_normal(line, at):
                yield number, code_point(char)


def code_point(char: str) -> str:
    return f"U+{ord(char):04X}"


def reveal(text: str) -> str:
    """Replace every invisible or control character with its code point."""
    return "".join(f"[{code_point(c)}]" if _is_suspect(c) or c in "\r\f" else c for c in text)


def strip_hidden(text: str) -> str:
    """Remove every invisible or control character, including harmless ones."""
    return "".join(c for c in text if not _is_suspect(c))
