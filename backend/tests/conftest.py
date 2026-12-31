import subprocess
from pathlib import Path

import pytest


def git(repo: Path, *args: str, stdin: str | None = None) -> str:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    done = subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), *identity, "-c", "core.autocrlf=false", *args],  # noqa: S607
        check=True,
        capture_output=True,
        # Bytes, because text mode would turn \n into \r\n on Windows.
        input=None if stdin is None else stdin.encode(),
    )
    return done.stdout.decode().strip()


def commit_files(repo: Path, files: dict[str, str | None], message: str = "change") -> str:
    """Write files (None deletes one), commit them and return the commit SHA."""
    for name, content in files.items():
        path = repo / name
        if content is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
    git(repo, "add", "-A", "-f")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    return path
