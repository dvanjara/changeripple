"""Read commits from a local git repository without checking anything out."""

import os
import re
import subprocess
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

SYMLINK = "120000"
SUBMODULE = "160000"
_FULL_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_MAX_TREES = 4  # a comparison needs two or three


class GitError(Exception):
    pass


@dataclass(frozen=True)
class TreeEntry:
    path: str
    mode: str
    blob: str
    size: int


@dataclass(frozen=True)
class LogEntry:
    commit: str
    time: int
    subject: str
    files: tuple[str, ...]


class GitRepo:
    def __init__(self, path: Path) -> None:
        self.path = path.resolve()
        self._env = {
            # Settings such as GIT_DIR would silently point git at another repository.
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",
        }
        # What a full SHA stands for never changes, unlike a branch.
        self._commits: dict[str, str] = {}
        self._trees: dict[str, tuple[TreeEntry, ...]] = {}

    def _command(self, *args: str) -> list[str]:
        return ["git", "--no-replace-objects", "-C", str(self.path), *args]

    def run(self, *args: str) -> bytes:
        done = subprocess.run(  # noqa: S603 - fixed program, no shell
            self._command(*args), capture_output=True, env=self._env, check=False
        )
        if done.returncode != 0:
            message = done.stderr.decode("utf-8", "replace").strip()
            raise GitError(f"git {args[0]} failed: {message}")
        return done.stdout

    def commit(self, ref: str) -> str:
        """Resolve a branch, tag or SHA to a full commit SHA."""
        if ref in self._commits:
            return self._commits[ref]
        out = self.run("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
        found = out.decode().strip()
        self._commits[found] = found
        return found

    def merge_base(self, base: str, head: str) -> str:
        return self.run("merge-base", self.commit(base), self.commit(head)).decode().strip()

    def tree(self, commit: str) -> tuple[TreeEntry, ...]:
        if commit in self._trees:
            return self._trees[commit]
        out = self.run("ls-tree", "-r", "-l", "-z", "--full-tree", commit)
        entries = []
        for record in out.split(b"\0")[:-1]:
            details, path = record.split(b"\t", 1)
            mode, _, blob, size = details.decode().split()
            entries.append(
                TreeEntry(os.fsdecode(path), mode, blob, 0 if size == "-" else int(size))
            )
        found = tuple(entries)
        if _FULL_SHA.fullmatch(commit):
            while len(self._trees) >= _MAX_TREES:
                del self._trees[next(iter(self._trees))]
            self._trees[commit] = found
        return found

    def log(self, commit: str, limit: int) -> list[LogEntry]:
        """Commits up to and including this one, newest first, with the files they changed."""
        out = self.run(
            "log", f"--max-count={limit}", "--no-merges", "--no-renames", "--name-only", "-z",
            "--format=%x01%H%x02%ct%x02%s%x02", commit,
        )  # fmt: skip
        entries = []
        for record in out.decode("utf-8", "replace").split("\x01")[1:]:
            sha, time, subject, files = record.split("\x02", 3)
            names = tuple(f for f in files.replace("\n", "\0").split("\0") if f)
            entries.append(LogEntry(sha, int(time), subject, names))
        return entries

    def renames(self, base: str, head: str) -> dict[str, str]:
        """Old to new paths of moved files. Git compares contents, but only names come back."""
        out = self.run(
            "diff-tree", "-r", "-M", "-z", "--diff-filter=R", "--name-status", base, head
        )
        fields = [os.fsdecode(f) for f in out.split(b"\0")[:-1]]
        return {fields[i + 1]: fields[i + 2] for i in range(0, len(fields), 3)}

    def blobs(self, blobs: Sequence[str]) -> Iterator[bytes]:
        """Yield the content of each blob, in order, exactly as stored in git."""
        with subprocess.Popen(  # noqa: S603 - fixed program, no shell
            self._command("cat-file", "--batch"),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=self._env,
        ) as process:
            assert process.stdin and process.stdout  # noqa: S101 - both are pipes
            for blob in blobs:
                process.stdin.write(f"{blob}\n".encode())
                process.stdin.flush()
                header = process.stdout.readline().split()
                if len(header) != 3 or header[1] != b"blob":
                    raise GitError(f"git object {blob} can't be read")
                yield process.stdout.read(int(header[2]))
                process.stdout.read(1)
