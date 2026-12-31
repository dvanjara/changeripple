"""A temporary copy of one commit that never contains sensitive files (PLAN.md, section 20).

Files are written from git's object store, not checked out. No hook, filter, submodule or
symlink takes part, and a blocked file's content is never requested from git.
"""

import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from changeripple.core.blocklist import BlockList
from changeripple.core.config import CONFIG_FILE, RepoConfig, parse_config
from changeripple.vcs.git import SUBMODULE, SYMLINK, GitRepo, TreeEntry

MAX_FILE_BYTES = 2_000_000
_WINDOWS_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)")


class SkipReason(StrEnum):
    SENSITIVE = "sensitive"
    SYMLINK = "symlink"
    SUBMODULE = "submodule"
    TOO_LARGE = "too large"
    UNSAFE_NAME = "unsafe name"


@dataclass(frozen=True)
class WorkCopy:
    root: Path
    commit: str
    files: tuple[str, ...]
    skipped: dict[str, SkipReason] = field(default_factory=dict)


def load_config(repo: GitRepo, commit: str) -> RepoConfig:
    """Read the repository's settings. For a pull request, pass the base commit."""
    for entry in repo.tree(commit):
        if entry.path == CONFIG_FILE and entry.mode not in (SYMLINK, SUBMODULE):
            return parse_config(next(repo.blobs([entry.blob])).decode("utf-8", "replace"))
    return RepoConfig()


def _is_safe_name(path: str) -> bool:
    for part in path.split("/"):
        if part in ("", ".", "..") or part.casefold() == ".git":
            return False
        if os.name == "nt" and (
            re.search(r'[\\:*?"<>|\x00-\x1f]|[. ]$', part) or _WINDOWS_RESERVED.match(part)
        ):
            return False
    return True


def _skip_reason(entry: TreeEntry, block_list: BlockList) -> SkipReason | None:
    if block_list.blocks(entry.path):
        return SkipReason.SENSITIVE
    if entry.mode == SYMLINK:
        return SkipReason.SYMLINK
    if entry.mode == SUBMODULE:
        return SkipReason.SUBMODULE
    if not _is_safe_name(entry.path):
        return SkipReason.UNSAFE_NAME
    if entry.size > MAX_FILE_BYTES:
        return SkipReason.TOO_LARGE
    return None


@contextmanager
def work_copy(repo: GitRepo, commit: str, block_list: BlockList) -> Iterator[WorkCopy]:
    """Write the commit's allowed files to a temporary folder, and delete it afterwards."""
    commit = repo.commit(commit)
    allowed: list[TreeEntry] = []
    skipped: dict[str, SkipReason] = {}
    seen: set[str] = set()
    for entry in repo.tree(commit):
        reason = _skip_reason(entry, block_list)
        # Windows would write "A.py" and "a.py" to the same file.
        key = entry.path.casefold() if os.name == "nt" else entry.path
        if reason is None and key in seen:
            reason = SkipReason.UNSAFE_NAME
        if reason is None:
            seen.add(key)
            allowed.append(entry)
        else:
            skipped[entry.path] = reason

    with tempfile.TemporaryDirectory(prefix="changeripple-") as folder:
        root = Path(folder).resolve()
        for entry, content in zip(allowed, repo.blobs([e.blob for e in allowed]), strict=True):
            target = root / entry.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        yield WorkCopy(root, commit, tuple(e.path for e in allowed), skipped)
