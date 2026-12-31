"""Resolve methods called on typed values, using Jedi. Code is read, never imported or run."""

import shutil
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jedi
from jedi.inference.compiled import access

# Starting processes costs more than a few lookups.
_PARALLEL_FROM = 150
_WORKERS = 3


_import_compiled = access.load_module


def _import_standard_library_only(state: Any, dotted_name: str, sys_path: list[str]) -> Any:
    """Jedi imports modules that it takes for compiled ones, and importing runs their code.

    Only Python's own modules may be imported. Jedi treats None as "can't be loaded".
    """
    if dotted_name.split(".")[0] not in sys.stdlib_module_names - {"antigravity", "this"}:
        return None
    return _import_compiled(state, dotted_name, sys_path)


# Replaced for the whole process, so no use of Jedi can go around it.
access.load_module = _import_standard_library_only


@dataclass(frozen=True)
class Query:
    """A name at a position. Lines start at 1, columns count characters from 0."""

    file: str
    line: int
    column: int


Location = tuple[str, int]


# Uses the common built-in types, so that their large stub files get parsed and cached.
_WARM_UP = """
import collections, contextlib, datetime, enum, io, json, os, pathlib, re, typing, uuid
def f(a: typing.Iterator[str], b: dict[str, int], c: bytes, d: pathlib.Path):
    a.x; b.items().x; c.decode().x; d.open().read().x; "".join([]).x; json.loads("").x
    re.compile("").match("").x; datetime.datetime.now().x; uuid.uuid4().x; io.BytesIO().x
"""


def _fill_cache(folder: str) -> None:
    """Parse Python's own type stubs once, instead of once in every worker."""
    jedi.settings.cache_directory = folder
    script = jedi.Script(_WARM_UP, environment=jedi.InterpreterEnvironment())
    for row, text in enumerate(_WARM_UP.splitlines(), 1):
        for column in (i + 1 for i in range(len(text)) if text.startswith(".x", i)):
            script.goto(row, column)


def _use_own_cache(parent: str) -> None:
    """Jedi's disk cache breaks when several processes share it, so each gets a copy."""
    own = tempfile.mkdtemp(dir=parent)
    shutil.copytree(Path(parent) / "stubs", own, dirs_exist_ok=True)
    jedi.settings.cache_directory = own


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
        stubs = Path(cache) / "stubs"
        stubs.mkdir()
        try:
            if len(queries) < _PARALLEL_FROM:
                jedi.settings.cache_directory = str(stubs)
                for file, items in by_file.items():
                    found |= _lookup(root, source_roots, file, items)
            else:
                _fill_cache(str(stubs))
                with ProcessPoolExecutor(_WORKERS, None, _use_own_cache, (cache,)) as pool:
                    jobs = [
                        pool.submit(_lookup, root, source_roots, file, items)
                        # Largest first, so one long file doesn't finish alone at the end.
                        for file, items in sorted(
                            by_file.items(), key=lambda pair: (-len(pair[1]), pair[0])
                        )
                    ]
                    for job in jobs:
                        found |= job.result()
        finally:
            jedi.settings.cache_directory = previous
    return found
