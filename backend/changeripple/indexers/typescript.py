"""Run the Node.js helper that indexes JavaScript and TypeScript."""

import json
import os
import re
import shutil
import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path

from pydantic import ValidationError

from changeripple.core.masking import safe_snippet
from changeripple.core.model import RawIndex

CODE_FILE = re.compile(r"\.(?:[cm]?[jt]s|[jt]sx)$")
_HELPER = Path(__file__).resolve().parents[3] / "indexer-ts" / "src" / "main.ts"
_TIMEOUT_SECONDS = 600
# The helper needs no secrets, so it gets none of the service's settings.
_ENVIRONMENT = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR")


class IndexerError(Exception):
    pass


def index_typescript(
    root: Path, files: Iterable[str], aliases: Mapping[str, str] | None = None
) -> RawIndex:
    listed = sorted(files)
    if not any(CODE_FILE.search(f) for f in listed):
        return RawIndex()
    node = shutil.which("node")
    if node is None:
        raise IndexerError("Node.js is needed to index JavaScript and TypeScript")
    request = {"root": str(root), "files": listed, "aliases": dict(aliases or {})}
    try:
        done = subprocess.run(  # noqa: S603 - fixed program, no shell
            [node, "--max-old-space-size=2048", str(_HELPER)],
            input=json.dumps(request).encode(),
            capture_output=True,
            env={k: v for k, v in os.environ.items() if k.upper() in _ENVIRONMENT},
            timeout=_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise IndexerError("the JavaScript and TypeScript indexer took too long") from None
    if done.returncode != 0:
        errors = re.findall(r"^\w*Error.*$", done.stderr.decode("utf-8", "replace"), re.MULTILINE)
        detail = safe_snippet(errors[0]) if errors else f"exit code {done.returncode}"
        raise IndexerError(f"the JavaScript and TypeScript indexer failed: {detail}")
    try:
        return RawIndex.model_validate_json(done.stdout)
    except ValidationError:
        # The details could quote code from the repository.
        raise IndexerError("the JavaScript and TypeScript indexer gave invalid output") from None
