"""Churn, past fixes and files that change together, from commits up to the merge base."""

import re
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass

from changeripple.core.model import CoChange, FileHistory
from changeripple.vcs.git import GitRepo, LogEntry

MAX_COMMITS = 2000
_YEAR = 365 * 24 * 3600
_MAX_FILES = 30
_MIN_SHARED = 5
_MIN_SHARE = 0.5
_FIX = re.compile(r"(?i)\b(fix(es|ed)?|bug(fix)?|hotfix|regression|revert(s|ed)?)\b")
_NOT_A_FIX = re.compile(r"(?i)\b(typos?|docs?|documentation|lint|format(ting)?|ci|spelling|test)\b")


@dataclass(frozen=True)
class History:
    files: tuple[FileHistory, ...]
    co_changes: tuple[CoChange, ...]


def is_fix(subject: str) -> bool:
    return bool(_FIX.search(subject)) and not _NOT_A_FIX.search(subject)


def mine_history(repo: GitRepo, merge_base: str, changed: Collection[str]) -> History:
    """Time is counted back from the merge base, so the result never depends on today's date."""
    return summarise(repo.log(merge_base, MAX_COMMITS), changed)


def summarise(log: list[LogEntry], changed: Collection[str]) -> History:
    if not log:
        return History((), ())
    recent = [entry for entry in log if entry.time > log[0].time - _YEAR]
    churn = Counter(file for entry in recent for file in entry.files)
    fixes = Counter(file for entry in recent if is_fix(entry.subject) for file in entry.files)

    small = [set(entry.files) for entry in log if len(entry.files) <= _MAX_FILES]
    pairs = []
    for file in sorted(changed):
        commits = [files for files in small if file in files]
        shared = Counter(other for files in commits for other in files if other != file)
        pairs += [
            CoChange(file=other, changed_file=file, shared=count, commits=len(commits))
            for other, count in sorted(shared.items())
            if count >= _MIN_SHARED and count / len(commits) >= _MIN_SHARE and other not in changed
        ]
    return History(
        tuple(
            FileHistory(file=file, commits=churn[file], fixes=fixes[file])
            for file in sorted(changed)
        ),
        tuple(pairs),
    )
