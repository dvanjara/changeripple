"""Which tool runs a test file, read from imports and dependency files as text."""

import json
import re
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from changeripple.core.model import RunnerTool, TestRunner

_IMPORTS = {
    "@playwright/test": RunnerTool.PLAYWRIGHT,
    "vitest": RunnerTool.VITEST,
    "@jest/globals": RunnerTool.JEST,
}
_PYTHON_PROJECT = ("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini")
_PYTEST = re.compile(r"(?i)\bpytest\b")


def find_runners(root: Path, files: Iterable[str], tests: Iterable[str]) -> tuple[TestRunner, ...]:
    """Files whose tool isn't clear are left out, rather than guessed."""
    names = set(files)
    requirements = [
        f for f in names if re.fullmatch(r"requirements[^/]*\.(txt|in)", PurePosixPath(f).name)
    ]
    texts: dict[str, str] = {}

    def text(file: str) -> str:
        if file not in texts:
            texts[file] = (root / file).read_text("utf-8", "replace")
        return texts[file]

    def python(folder: PurePosixPath) -> tuple[RunnerTool, str] | None:
        for parent in (folder, *folder.parents):
            here = [str(parent / n) for n in _PYTHON_PROJECT if str(parent / n) in names]
            here += [f for f in requirements if PurePosixPath(f).parent == parent]
            if any(_PYTEST.search(text(f)) for f in here):
                return RunnerTool.PYTEST, str(parent)
        return None

    def script(file: str) -> tuple[RunnerTool, str] | None:
        package = next(
            (p for p in PurePosixPath(file).parents if str(p / "package.json") in names), None
        )
        if package is None:
            return None
        for module, tool in _IMPORTS.items():
            if re.search(rf"(?:from|require\()\s*[\"']{re.escape(module)}[\"']", text(file)):
                return tool, str(package)
        try:
            data = json.loads(text(str(package / "package.json")))
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        groups = [data.get("dependencies"), data.get("devDependencies")]
        known = {n for g in groups if isinstance(g, dict) for n in g} & {"vitest", "jest"}
        return (RunnerTool(known.pop()), str(package)) if len(known) == 1 else None

    found = []
    for test in sorted(set(tests) & names):
        answer = python(PurePosixPath(test).parent) if test.endswith(".py") else script(test)
        if answer:
            found.append(TestRunner(file=test, tool=answer[0], folder=answer[1]))
    return tuple(found)
