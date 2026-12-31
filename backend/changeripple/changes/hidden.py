"""Look for hidden characters in what a change adds. This never affects the risk score."""

from collections.abc import Mapping, Sequence

from changeripple.core.hidden import hidden_characters
from changeripple.core.model import HiddenCharacter
from changeripple.vcs.git import SUBMODULE, SYMLINK, GitRepo, TreeEntry
from changeripple.vcs.workcopy import MAX_FILE_BYTES

_MAX_FOUND = 200


def find_hidden(
    repo: GitRepo,
    before: Mapping[str, TreeEntry],
    after: Mapping[str, TreeEntry],
    readable: Sequence[str],
    renamed: Mapping[str, str],
) -> tuple[HiddenCharacter, ...]:
    """Check names and new lines of the changed files. `readable` has no sensitive files."""
    old_names = {new: old for old, new in renamed.items()}
    found = [
        HiddenCharacter(file=path, line=0, code_point=point)
        for path in readable
        if path in after and path not in before
        for _, point in hidden_characters(path)
    ]
    files = [
        after[p]
        for p in readable
        if p in after
        and after[p].mode not in (SYMLINK, SUBMODULE)
        and after[p].size <= MAX_FILE_BYTES
    ]
    for entry, content in zip(files, repo.blobs([e.blob for e in files]), strict=True):
        if b"\0" in content or (content.isascii() and not _has_control(content)):
            continue
        hits = list(hidden_characters(content.decode("utf-8", "replace")))
        if not hits:
            continue
        old = before.get(old_names.get(entry.path, entry.path))
        known: set[str] = set()
        if old and old.mode not in (SYMLINK, SUBMODULE) and old.size <= MAX_FILE_BYTES:
            known = set(next(repo.blobs([old.blob])).decode("utf-8", "replace").split("\n"))
        lines = content.decode("utf-8", "replace").split("\n")
        found += [
            HiddenCharacter(file=entry.path, line=line, code_point=point)
            for line, point in hits
            if lines[line - 1] not in known
        ]
    return tuple(found[:_MAX_FOUND])


def _has_control(content: bytes) -> bool:
    return any((byte < 32 and byte not in b"\t\n\r\f") or byte == 127 for byte in set(content))
