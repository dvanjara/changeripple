"""Index all supported languages of a working copy."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import PurePosixPath

from changeripple.core.config import RepoConfig
from changeripple.core.model import IndexDocument
from changeripple.graph.link import join
from changeripple.indexers.python import index_python
from changeripple.indexers.typescript import CODE_FILE, index_typescript
from changeripple.vcs.workcopy import WorkCopy

_ALWAYS_IGNORED = (
    "**/node_modules/**", "**/dist/**", "**/vendor/**", "**/site-packages/**", "**/*.min.js",
)  # fmt: skip


def is_code(path: str) -> bool:
    return path.endswith(".py") or CODE_FILE.search(path) is not None


def is_ignored(path: str, config: RepoConfig) -> bool:
    return any(PurePosixPath(path).full_match(p) for p in (*_ALWAYS_IGNORED, *config.ignore))


def index_repository(copy: WorkCopy, config: RepoConfig) -> IndexDocument:
    files = [f for f in copy.files if not is_ignored(f, config)]
    with ThreadPoolExecutor(1) as pool:
        scripts = pool.submit(index_typescript, copy.root, files, config.aliases)
        python = index_python(copy.root, files)
        return join([python, scripts.result()])
