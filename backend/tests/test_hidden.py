from pathlib import Path

import pytest
from conftest import commit_files, git
from test_analysis import BASE, run

from changeripple.analysis import analyze
from changeripple.core.hidden import hidden_characters, reveal
from changeripple.vcs.git import GitRepo


def points(text: str) -> list[str]:
    return [point for _, point in hidden_characters(text)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("if admin:\u202e pass", "U+202E"),
        ("a\u2066b", "U+2066"),
        ("pass\u200bword", "U+200B"),
        ("pass\u200dword", "U+200D"),
        ("x\u200e = 1", "U+200E"),
        ("x = 1\ufeff", "U+FEFF"),
        ("a\u00adb", "U+00AD"),
        ("\u3164 = 1", "U+3164"),
        ("a\u2028b", "U+2028"),
        ("a\x1b[2Kb", "U+001B"),
        ("a\ufe0f", "U+FE0F"),
        ("hello\U000e0068", "U+E0068"),
        ("\U0001f3f4\U000e0068\U000e0069\U000e007f", "U+E0068"),
        ("\U0001f600\ufe00\ufe01", "U+FE01"),
    ],
)
def test_suspicious_characters_are_found(text: str, expected: str) -> None:
    assert expected in points(text)
    assert reveal(text).isascii() or "\U0001f3f4" in text or "\U0001f600" in text


@pytest.mark.parametrize(
    "text",
    [
        "plain = 'text'\t# ok\r\n",
        "\ufeffimport os",
        "👨\u200d👩\u200d👧 ❤\ufe0f\u200d🔥 1\ufe0f\u20e3 👩🏽\u200d💻",
        "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f",
        "می\u200cخواهم",  # noqa: RUF001
        "क्\u200dष",
        "שלום\u200f!",
        "葛\U000e0100",
        "naïve café, 日本語, Привет",
    ],
    ids=["ascii", "bom", "emoji", "flag", "persian", "hindi", "hebrew", "kanji", "scripts"],
)
def test_normal_text_gives_no_warning(text: str) -> None:
    assert points(text) == []


def test_only_new_lines_and_names_are_reported(repo: Path) -> None:
    old = "a = 1  # \u200b old\n"
    result = run(
        repo,
        {"app/old.py": f"b = 2\n{old}c = 3  # \u202e\n", "docs/\u200bx.md": "hi\n"},
        {**BASE, "app/old.py": old},
    )

    assert [(h.file, h.line, h.code_point) for h in result.hidden] == [
        ("docs/\u200bx.md", 0, "U+200B"),
        ("app/old.py", 3, "U+202E"),
    ]


def test_hidden_characters_do_not_change_the_score_or_reveal_secrets(repo: Path) -> None:
    plain = run(repo, {"app/pricing.py": "def discount(p):\n    return 0\n"})
    commit_files(repo, {"app/pricing.py": "def discount(p):\n    return 0  # \u202e\n"})
    marked = analyze(GitRepo(repo), "main", "feature")
    git(repo, "checkout", "-q", "main")
    git(repo, "checkout", "-q", "-b", "other")
    commit_files(repo, {".env": "A=\u202efake\n", "notes.txt": "\u202e\n"})
    unassessed = analyze(GitRepo(repo), "main", "other")

    assert marked.hidden
    assert (marked.risk, marked.tests) == (plain.risk, plain.tests)
    assert [h.file for h in unassessed.hidden] == ["notes.txt"]
