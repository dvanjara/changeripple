"""Replay past commits that changed both code and existing tests.

Usage: uv run --project backend python evaluation/replay.py REPO SOURCE_FOLDER COUNT OUT.json [START]

START is the commit to go back from, HEAD if left out. It keeps tuning and reporting sets apart.

Only the code change is analysed. The test files that developers updated in the same commit are
hidden from the analysis, and then used as the answer: they show what the authors thought the
change could affect. This is weaker proof than a failing test, since authors also miss tests.
"""

import json
import sys
from pathlib import Path, PurePosixPath
from statistics import mean

from changeripple.analysis import assess, snapshot
from changeripple.changes.detect import detect_changes
from changeripple.core.blocklist import BlockList
from changeripple.core.config import RepoConfig
from changeripple.core.model import NodeKind
from changeripple.history.mine import is_fix, mine_history
from changeripple.vcs.git import GitRepo


def is_test(path: str) -> bool:
    name = PurePosixPath(path).name
    return path.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def main() -> None:
    repo, folder, count = GitRepo(Path(sys.argv[1])), sys.argv[2], int(sys.argv[3])
    rows: list[dict[str, object]] = []
    for entry in repo.log(sys.argv[5] if len(sys.argv) > 5 else "HEAD", 3000):
        if len(rows) == count:
            break
        code = [f for f in entry.files if f.startswith(f"{folder}/") and f.endswith(".py")]
        code = [f for f in code if not is_test(f) and "/alembic/" not in f]
        # Nobody can run a test that the commit deleted.
        present = {e.path for e in repo.tree(entry.commit)}
        tests = [f for f in entry.files if is_test(f) and f in present]
        # Sweeping commits, such as reformatting, say nothing about single changes.
        if not code or not tests or len(entry.files) > 30:
            continue
        parent = repo.commit(f"{entry.commit}^")
        before = snapshot(repo, parent, RepoConfig(), BlockList())
        existing = {n.file for n in before.document.nodes if n.kind is NodeKind.TEST}
        answer = existing & set(tests)
        if not answer:
            continue
        after = snapshot(repo, entry.commit, RepoConfig(), BlockList())
        changes = tuple(
            c for c in detect_changes(before.document, after.document) if c.file in code
        )
        if not changes:
            continue
        history = mine_history(repo, parent, code)
        result = assess(before.document, after.document, changes, RepoConfig(), history)
        # Best score per test file, strongest file first
        ranked = list(dict.fromkeys(t.file for t in result.tests if t.file in existing))
        named = {
            f
            for f in existing
            for c in code
            if PurePosixPath(f).stem.removesuffix("s")
            == f"test_{PurePosixPath(c).stem.strip('_')}".removesuffix("s")
            or PurePosixPath(f).parent == PurePosixPath(c).parent
        }
        nodes = {n.id: n for n in before.document.nodes}
        direct = {
            nodes[e.source].file
            for e in before.document.edges
            if e.target in nodes and nodes[e.target].file in code
        } & existing
        assert result.risk  # noqa: S101 - there are changes, so there is a score
        row = {
            "commit": entry.commit[:10],
            "fix": is_fix(entry.subject),
            "changed": len(changes),
            "risk": result.risk.score,
            "band": result.risk.band.value,
            "points": {f.name: f.points for f in result.risk.factors},
            "test_files": len(existing),
            "answer": sorted(answer),
            "ranks": [ranked.index(f) + 1 if f in ranked else None for f in sorted(answer)],
            "reached": len(ranked),
            "named": [len(named & answer), len(named)],
            "direct": [len(direct & answer), len(direct)],
        }
        rows.append(row)
        print(json.dumps(row), flush=True)
    Path(sys.argv[4]).write_text(json.dumps(rows, indent=1), "utf-8")

    def show(name: str, hits: list[tuple[int, int]]) -> None:
        recall = mean(h / len(r["answer"]) for (h, _), r in zip(hits, rows, strict=True))  # type: ignore[arg-type]
        skipped = mean(1 - n / r["test_files"] for (_, n), r in zip(hits, rows, strict=True))  # type: ignore[operator]
        print(f"{name:<26}{recall:>8.0%}{skipped:>9.0%}")

    print(f"\n{len(rows)} commits\n{'method':<26}{'recall':>8}{'skipped':>9}   (test files)")
    show("same folder or name", [tuple(r["named"]) for r in rows])  # type: ignore[misc]
    show("uses the file directly", [tuple(r["direct"]) for r in rows])  # type: ignore[misc]
    show(
        "ours: all reached", [(sum(x is not None for x in r["ranks"]), r["reached"]) for r in rows]
    )  # type: ignore[attr-defined,misc]
    for k in (3, 5, 10):
        show(
            f"ours: top {k} files",
            [
                (sum(x is not None and x <= k for x in r["ranks"]), min(k, r["reached"]))
                for r in rows
            ],  # type: ignore[attr-defined,misc,call-overload]
        )


if __name__ == "__main__":
    main()
