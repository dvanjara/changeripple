"""Resolve methods called on typed values, using Jedi. Code is read, never imported or run."""

import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import jedi

# Starting processes costs more than a few lookups.
_PARALLEL_FROM = 150
_WORKERS = 3


@dataclass(frozen=True)
class Query:
    """A name at a position. Lines start at 1, columns count characters from 0."""

    file: str
    line: int
    column: int


Location = tuple[str, int]


def _use_own_cache(parent: str) -> None:
    """Jedi's disk cache breaks when several processes share it."""
    jedi.settings.cache_directory = tempfile.mkdtemp(dir=parent)


def _lookup(
    root: Path, source_roots: tuple[str, ...], file: str, queries: list[Query]
) -> dict[Query, list[Location]]:
    path = root / file
    project = jedi.Project(
        root,
        # Our own interpreter's paths, never a virtual environment from the repository.
        added_sys_path=[str(root / r) for r in source_roots],
        smart_sys_path=False,
    )
    script = jedi.Script(
        path.read_text("utf-8", "replace"),
        path=path,
        project=project,
        environment=jedi.InterpreterEnvironment(),
    )
    found: dict[Query, list[Location]] = {}
    for query in queries:
        try:
            names = script.goto(query.line, query.column, follow_imports=True)
        except Exception:  # Jedi can fail on unusual code; the call is then unresolved
            names = []
        places: list[Location] = [
            (name.module_path.relative_to(root).as_posix(), name.line)
            for name in names
            if name.module_path and name.line and name.module_path.is_relative_to(root)
        ]
        # An empty list means unknown. A match outside the repository gives ("", 0).
        found[query] = places or [("", 0) for _ in names[:1]]
    return found


def resolve(
    root: Path, source_roots: tuple[str, ...], queries: list[Query]
) -> dict[Query, list[Location]]:
    if not queries:
        return {}
    by_file: defaultdict[str, list[Query]] = defaultdict(list)
    for query in queries:
        by_file[query.file].append(query)
    found: dict[Query, list[Location]] = {}
    previous = jedi.settings.cache_directory
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as cache:
        try:
            if len(queries) < _PARALLEL_FROM:
                _use_own_cache(cache)
                for file, items in by_file.items():
                    found |= _lookup(root, source_roots, file, items)
            else:
                with ProcessPoolExecutor(_WORKERS, None, _use_own_cache, (cache,)) as pool:
                    jobs = [
                        pool.submit(_lookup, root, source_roots, file, items)
                        for file, items in by_file.items()
                    ]
                    for job in jobs:
                        found |= job.result()
        finally:
            jedi.settings.cache_directory = previous
    return found
