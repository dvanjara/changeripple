"""Graphs saved as compressed files, so that a commit is indexed only once.

On GitHub the folder is kept in the Actions cache. Files are named by a key that covers
everything a graph depends on, so an outdated one is never found.
"""

import gzip
import hashlib
import json
import sys
import zlib
from collections.abc import Collection
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from changeripple.core.config import RepoConfig
from changeripple.core.model import Framework, IndexDocument, TestRunner
from changeripple.vcs.workcopy import SkipReason

_MAX_BYTES = 1_000_000_000
_PACKAGE = Path(__file__).resolve().parents[1]
_PROJECT = _PACKAGE.parents[1]


@dataclass(frozen=True)
class Snapshot:
    """The graph of one commit, and what was found next to it."""

    commit: str
    document: IndexDocument
    frameworks: tuple[Framework, ...]
    skipped: dict[str, SkipReason]
    runners: tuple[TestRunner, ...] = ()


@dataclass(frozen=True)
class _Saved:
    key: str
    snapshot: Snapshot


_SAVED = TypeAdapter(_Saved)


@cache
def tool_version() -> str:
    """A hash of our own code and locked packages, since any of them can change a graph."""
    files = [
        *_PACKAGE.rglob("*.py"),
        *(_PROJECT / "indexer-ts" / "src").rglob("*.ts"),
        _PROJECT / "indexer-ts" / "package-lock.json",
        _PROJECT / "backend" / "uv.lock",
    ]
    digest = hashlib.sha256(repr(sys.version_info[:2]).encode())
    for file in sorted(files):
        content = file.read_bytes().replace(b"\r\n", b"\n")
        digest.update(file.relative_to(_PROJECT).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(content).digest())
    return digest.hexdigest()


def graph_key(commit: str, config: RepoConfig, blocked: Collection[str]) -> str:
    """`blocked` holds paths of this commit that are blocked for their content, not their name."""
    parts = [
        tool_version(),
        commit,
        config.ignore,
        config.sensitive_paths,
        sorted(config.aliases.items()),
        sorted(blocked),
    ]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


class GraphStore:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _file(self, key: str) -> Path:
        return self._folder / f"{key}.json.gz"

    def load(self, key: str) -> Snapshot | None:
        """None when there is no usable graph, which only means it must be built again."""
        try:
            with gzip.open(self._file(key)) as file:
                content = file.read(_MAX_BYTES + 1)
            if len(content) > _MAX_BYTES:
                return None
            saved = _SAVED.validate_json(content)
        except OSError, EOFError, zlib.error, ValidationError:
            return None
        return saved.snapshot if saved.key == key else None

    def save(self, key: str, snapshot: Snapshot) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        content = _SAVED.dump_json(_Saved(key, snapshot), by_alias=True)
        # Renaming at the end means a crash can't leave half a file under the real name.
        partial = self._file(key).with_suffix(".partial")
        partial.write_bytes(gzip.compress(content, mtime=0))
        partial.replace(self._file(key))
