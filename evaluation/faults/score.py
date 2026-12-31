"""Compare the tests that really failed with the tests we recommend, and with simple baselines.

Usage: uv run --project backend python evaluation/faults/score.py FAULTS_FOLDER RUNS.json [split]

Each method picks tests for the changed function. We report, over the faults that at least one
test noticed:
  recall   average share of the failing tests that were picked
  caught   share of faults with at least one failing test among the picked ones
  skipped  average share of the suite that need not be run
"""

import json
import sys
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path, PurePosixPath
from statistics import mean

from changeripple.analysis import assess
from changeripple.core.config import RepoConfig
from changeripple.core.model import Analysis, Change, ChangeKind, IndexDocument, NodeKind
from changeripple.history.mine import History

Pick = Callable[[str, Analysis], set[str]]


def test_id(nodeid: str) -> str:
    """`tests/test_a.py::TestX::test_y[1]` becomes `tests/test_a.py#TestX.test_y:test`."""
    file, *names = nodeid.split("[")[0].split("::")
    return f"{file}#{'.'.join(names)}:test"


class Suite:
    def __init__(self, folder: Path, runs: Path) -> None:
        self.index = IndexDocument.model_validate_json((folder / "index.json").read_text("utf-8"))
        self.nodes = {n.id: n for n in self.index.nodes}
        # Browser tests aren't part of the suite that ran.
        self.tests = {
            n.id for n in self.index.nodes if n.kind is NodeKind.TEST and n.file.endswith(".py")
        }
        data = json.loads(runs.read_text("utf-8"))
        # Tests that fail without any fault tell us nothing.
        self.unstable = {test_id(f) for run in data["unchanged"] for f in run["failed"]}
        self.faults = data["faults"]
        self.unchanged = [run["summary"] for run in data["unchanged"]]

    def analyse(self, symbol: str) -> Analysis:
        node = self.nodes[symbol]
        change = Change(
            id=symbol, kind=ChangeKind.BODY, file=node.file, start=node.start, end=node.end
        )
        # A fault only changes one function's body, so both graphs are the same.
        return assess(self.index, self.index, (change,), RepoConfig(), History((), ()))

    def same_folder_or_name(self, symbol: str, _: Analysis) -> set[str]:
        path = PurePosixPath(self.nodes[symbol].file)
        name = path.stem.strip("_")
        return {
            t
            for t in self.tests
            if (test := PurePosixPath(self.nodes[t].file)).parent == path.parent
            or test.stem in (f"test_{name}", f"test_{name}s", f"{name}_test")
        }

    def direct_users(self, symbol: str, _: Analysis) -> set[str]:
        """All tests in files that use anything from the changed file."""
        file = self.nodes[symbol].file
        files = {
            self.nodes[e.source].file for e in self.index.edges if self.nodes[e.target].file == file
        }
        return {t for t in self.tests if self.nodes[t].file in files}


def top(count: int) -> Pick:
    return lambda _, result: {t.id for t in result.tests[:count]}


def above(score: float) -> Pick:
    return lambda _, result: {t.id for t in result.tests if t.score >= score}


def main() -> None:
    suite = Suite(Path(sys.argv[1]), Path(sys.argv[2]))
    split = sys.argv[3] if len(sys.argv) > 3 else None
    chosen = [f for f in suite.faults if split in (None, f["split"])]
    size = len(suite.tests)
    cases, unnoticed, broken, unknown = [], [], [], set()
    for fault in chosen:
        failed = {test_id(f) for f in fault["failed"]}
        unknown |= {f for f in failed if "::" in f or f not in suite.nodes}
        failed = (failed & suite.tests) - suite.unstable
        if fault["exit"] not in (0, 1):
            broken.append(fault["name"])  # nothing could be imported, or it ran out of time
        elif not failed:
            unnoticed.append(fault["name"])
        else:
            cases.append((fault, failed, suite.analyse(fault["symbol"])))

    print(
        f"Suite: {size} tests, unstable without faults: {len(suite.unstable)} {sorted(suite.unstable)}"
    )
    print(f"Unchanged runs: {suite.unchanged}")
    print(f"{len(chosen)} faults: {len(cases)} noticed by tests, {len(unnoticed)} unnoticed, "
          f"{len(broken)} broke the whole run {broken}")  # fmt: skip
    if unknown:
        print(f"Failing tests missing from our index: {sorted(unknown)[:10]}")
    print(f"Failing tests per fault: average {mean(len(f) for _, f, _ in cases):.1f}\n")

    methods: list[tuple[str, Pick]] = [
        ("same folder or name", suite.same_folder_or_name),
        ("uses the file directly", suite.direct_users),
        ("ours: all reached", lambda _, r: {t.id for t in r.tests}),
        *((f"ours: score >= {s}", above(s)) for s in (0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5)),
        *((f"ours: top {n}", top(n)) for n in (5, 10, 25, 50, 100)),
    ]
    print(f"{'method':<26}{'recall':>8}{'caught':>8}{'skipped':>9}{'precision':>11}")
    for name, pick in methods:
        rows = []
        for fault, failed, result in cases:
            picked = pick(fault["symbol"], result) & suite.tests
            hits = len(picked & failed)
            rows.append(
                (hits / len(failed), hits > 0, 1 - len(picked) / size, hits / max(1, len(picked)))
            )
        recall, caught, skipped, precision = (mean(column) for column in zip(*rows, strict=True))
        print(f"{name:<26}{recall:>8.0%}{caught:>8.0%}{skipped:>9.0%}{precision:>11.0%}")

    # Recommended tests that passed, in a fixed random-like order, to be checked by hand
    alarms = sorted(
        (sha256(f"{fault['name']}{t.id}".encode()).hexdigest(), fault, t)
        for fault, failed, result in cases
        for t in result.tests
        if t.id in suite.tests and t.id not in failed and t.id not in suite.unstable
    )
    print(f"\nSample of {len(alarms)} recommended tests that passed:")
    for _, fault, test in alarms[:10]:
        print(
            f"  {test.score:.2f} {fault['symbol']} line {fault['line']} ({fault['what']}) <- {test.id}"
        )
        print("       " + " <- ".join(f"{e.source.split('#')[1]} [{e.kind}]" for e in test.path))

    print("\nWorst misses, all reached tests:")
    misses = sorted(
        (
            len(failed & {t.id for t in result.tests}) / len(failed),
            fault["name"],
            fault,
            failed,
            result,
        )
        for fault, failed, result in cases
    )
    for share, _, fault, failed, result in misses[:12]:
        if share < 1:
            missed = sorted(failed - {t.id for t in result.tests})
            print(f"  {share:.0%} {fault['name']} {fault['symbol']} ({fault['what']}): {len(missed)} missed, "
                  f"such as {missed[:2]}")  # fmt: skip


if __name__ == "__main__":
    main()
