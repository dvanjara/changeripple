"""Read coverage reports that the user supplies. They are never generated here."""

import json
import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path


class CoverageError(Exception):
    pass


# Source file, line number, and the names of the tests that ran the line
Coverage = dict[str, dict[int, set[str]]]


def read_coverage(path: Path) -> Coverage:
    try:
        content = path.read_text("utf-8", "replace")
    except OSError:
        raise CoverageError(f"{path.name} can't be read") from None
    found = _read_json(content) if content.lstrip().startswith("{") else _read_lcov(content)
    if not any(tests for lines in found.values() for tests in lines.values()):
        raise CoverageError(
            f"{path.name} doesn't say which test ran which line. For coverage.py, record with "
            "dynamic_context = test_function and export with --show-contexts."
        )
    return found


def _read_json(content: str) -> Coverage:
    try:
        files = json.loads(content)["files"]
        return {
            name.replace("\\", "/"): {
                int(line): {c.split("|")[0] for c in contexts if c}
                for line, contexts in data.get("contexts", {}).items()
            }
            for name, data in files.items()
        }
    except ValueError, KeyError, TypeError, AttributeError:
        raise CoverageError("the coverage file is not a coverage.py JSON report") from None


def _read_lcov(content: str) -> Coverage:
    found: Coverage = {}
    test, lines = "", {}
    for row in content.splitlines():
        if row.startswith("TN:"):
            test = row[3:].strip()
        elif row.startswith("SF:"):
            lines = found.setdefault(row[3:].strip().replace("\\", "/"), {})
        elif match := re.match(r"DA:(\d+),(\d+)", row):
            tests = lines.setdefault(int(match[1]), set())
            if test and int(match[2]) > 0:
                tests.add(test)
    return found


def _key(name: str) -> tuple[str, ...]:
    """`tests/api/test_a.py::T::test_x[1]` and `tests.api.test_a.T.test_x` become the same."""
    parts = re.split(r"[./:#\s]+|\\", re.sub(r"\[.*\]$", "", name))
    return tuple(p for p in parts if p and p != "py")


def tests_covering(
    coverage: Coverage, ranges: Mapping[str, Iterable[tuple[int, int]]], tests: Collection[str]
) -> set[str]:
    """The test IDs whose coverage includes any of the given line ranges.

    Reports often use paths relative to a subfolder, so names are matched by their ending.
    """
    by_name: defaultdict[str, list[tuple[tuple[str, ...], str]]] = defaultdict(list)
    for test in tests:
        key = _key(test.rsplit(":", 1)[0])
        by_name[key[-1]].append((key, test))

    names: set[str] = set()
    for file, spans in ranges.items():
        for reported, lines in coverage.items():
            if file == reported or file.endswith(f"/{reported}") or reported.endswith(f"/{file}"):
                for start, end in spans:
                    names |= {t for n, hits in lines.items() if start <= n <= end for t in hits}
    found = set()
    for name in names:
        key = _key(name)
        for full, test in by_name.get(key[-1], []) if key else []:
            shorter = min(len(full), len(key))
            if full[-shorter:] == key[-shorter:]:
                found.add(test)
    return found
