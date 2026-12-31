"""Check that Tree-sitter and Jedi can handle a repository's Python code.

Usage: uv run --project backend python evaluation/check_parsers.py REPO SOURCE_ROOT

Every name imported from the repository's own packages, and every use of such a name,
should resolve to a file inside the repository. Unresolved names are listed for review:
a name re-exported from an outside package is expected there. The exit code is 1 only when
a file can't be parsed or analysed. The code is read, never run.
"""

import ast
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import jedi
import tree_sitter_python
from tree_sitter import Language, Parser


def use_own_cache(parent: str) -> None:
    """Jedi's disk cache breaks when several processes share it."""
    jedi.settings.cache_directory = tempfile.mkdtemp(dir=parent)


def check(repo: Path, source_root: Path, path: Path) -> tuple[Counter[str], list[str]]:
    counts: Counter[str] = Counter(files=1)
    problems: list[str] = []
    where = path.relative_to(repo).as_posix()
    source = path.read_bytes()
    if Parser(Language(tree_sitter_python.language())).parse(source).root_node.has_error:
        counts["syntax_errors"] += 1
        problems.append(f"{where}: Tree-sitter reported a syntax error")

    text = source.decode("utf-8")
    tree = ast.parse(text)
    lines = text.splitlines()
    packages = {p.name for p in source_root.iterdir() if (p / "__init__.py").exists()}
    imported = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and (node.level or (node.module or "").split(".")[0] in packages)
        for alias in node.names
    }
    # Use our own interpreter, never a virtual environment found in the repository.
    script = jedi.Script(
        text,
        path=path,
        project=jedi.Project(source_root, smart_sys_path=False, added_sys_path=[str(source_root)]),
        environment=jedi.InterpreterEnvironment(),
    )
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Name) and node.id in imported):
            continue
        column = len(lines[node.lineno - 1].encode()[: node.col_offset].decode())
        counts["references"] += 1
        found = script.goto(node.lineno, column, follow_imports=True)
        if any(d.module_path and d.module_path.is_relative_to(repo) for d in found):
            counts["resolved"] += 1
        else:
            problems.append(f"{where}:{node.lineno}: {node.id} not resolved")
    return counts, problems


def main() -> int:
    repo, source_root = (Path(arg).resolve() for arg in sys.argv[1:3])
    files = [p for p in sorted(repo.rglob("*.py")) if not {".venv", "node_modules"} & set(p.parts)]
    total: Counter[str] = Counter()
    problems: list[str] = []
    failures = 0
    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as cache,
        ProcessPoolExecutor(3, initializer=use_own_cache, initargs=(cache,)) as pool,
    ):
        jobs = [pool.submit(check, repo, source_root, path) for path in files]
        for path, job in zip(files, jobs, strict=True):
            try:
                counts, found = job.result()
            except Exception as error:
                failures += 1
                problems.append(f"{path.relative_to(repo).as_posix()}: {error!r}")
            else:
                total += counts
                failures += counts["syntax_errors"]
                problems += found
    print("\n".join(problems))
    print(
        f"{total['files']} of {len(files)} files checked, "
        f"{total['resolved']} of {total['references']} internal references resolved"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
