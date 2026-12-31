"""Run the project's checks: `uv run scripts/dev.py [setup|format|lint|test|check]`.

Independent steps run at the same time. Every step runs even when another fails.
"""

import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
INDEXER = ROOT / "indexer-ts"
UV = ("uv", "run", "--locked", "--project", str(BACKEND))
PY_PATHS = (str(BACKEND), str(ROOT / "scripts"), str(ROOT / "evaluation"))


class Step(NamedTuple):
    name: str
    cwd: Path
    command: tuple[str, ...]


SETUP = [
    Step("backend packages", BACKEND, ("uv", "sync", "--locked")),
    Step("indexer packages", INDEXER, ("npm", "ci")),
]
FORMAT = [Step("ruff format", ROOT, (*UV, "ruff", "format", *PY_PATHS))]
LINT = [
    Step("ruff check", ROOT, (*UV, "ruff", "check", *PY_PATHS)),
    Step("ruff format", ROOT, (*UV, "ruff", "format", "--check", *PY_PATHS)),
    Step("mypy", BACKEND, (*UV, "mypy")),
    Step("eslint", INDEXER, ("npx", "--no-install", "eslint", ".")),
    Step(
        "eslint web",
        ROOT / "web",
        (
            "node",
            "../indexer-ts/node_modules/eslint/bin/eslint.js",
            "-c",
            "../indexer-ts/eslint.web.config.js",
            ".",
        ),
    ),
    Step("tsc", INDEXER, ("npx", "--no-install", "tsc", "--noEmit")),
]
TEST = [
    Step("pytest", BACKEND, (*UV, "pytest", "-q", "-n", "3")),
    Step("vitest", INDEXER, ("npx", "--no-install", "vitest", "run")),
]
TASKS = {"setup": SETUP, "format": FORMAT, "lint": LINT, "test": TEST, "check": LINT + TEST}


def run(step: Step) -> tuple[Step, int, str]:
    program = shutil.which(step.command[0])
    if program is None:
        return step, 127, f"{step.command[0]} is not on PATH\n"
    done = subprocess.run(
        (program, *step.command[1:]),
        cwd=step.cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return step, done.returncode, done.stdout


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in TASKS:
        print(f"usage: uv run scripts/dev.py [{'|'.join(TASKS)}]", file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    failed = []
    # Three at a time keeps memory in check on a small laptop.
    with ThreadPoolExecutor(max_workers=3) as pool:
        for step, code, output in pool.map(run, TASKS[sys.argv[1]]):
            print(f"== {step.name}: {'ok' if code == 0 else f'FAILED ({code})'}\n{output}")
            if code != 0:
                failed.append(step.name)
    print(f"FAILED: {', '.join(failed)}" if failed else "All steps passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
