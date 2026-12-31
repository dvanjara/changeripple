"""Check the Phase 1 acceptance points on real changes to the demo repo.

Usage: uv run --project backend python evaluation/check_demo.py REPO

The changes are made in a temporary clone. The repository itself is only read.
"""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

from changeripple.analysis import analyze
from changeripple.core.model import Analysis, AnalysisStatus, NodeKind
from changeripple.graph.traverse import Limits
from changeripple.vcs.git import GitRepo

ROUTE_EDIT = (
    "backend/app/api/routes/items.py",
    "    items_public = [",
    "    count += 0\n    items_public = [",
)
SHARED_EDIT = (
    "backend/app/api/deps.py",
    "    user = session.get(User, token_data.sub)",
    "    user = None",
)
FAKE_SECRET = "FAKE_KEY=sk-or-v1-fake0fake1fake2fake3"


def git(repo: Path, *args: str) -> None:
    identity = ("-c", "user.name=Check", "-c", "user.email=check@example.com")
    subprocess.run(["git", "-C", str(repo), *identity, *args], check=True, capture_output=True)


def change(
    repo: Path, name: str, edits: list[tuple[str, str, str]], append: dict[str, str]
) -> None:
    git(repo, "checkout", "-q", "-B", name, "base")
    for file, old, new in edits:
        path = repo / file
        text = path.read_text("utf-8")
        if text.count(old) < 1:
            raise SystemExit(f"{file} no longer contains the line this check edits")
        path.write_text(text.replace(old, new, 1), "utf-8", newline="\n")
    for file, text in append.items():
        with (repo / file).open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    git(repo, "commit", "-q", "-a", "-m", name)


def main() -> int:
    source = Path(sys.argv[1]).resolve()
    failures = []

    def check(label: str, passed: bool) -> None:
        print(f"  {'ok  ' if passed else 'FAIL'} {label}")
        if not passed:
            failures.append(label)

    def analyse(name: str, limits: Limits | None = None) -> Analysis:
        started = time.perf_counter()
        result = analyze(GitRepo(clone), "base", name, limits)
        tests = [i for i in result.impacted if i.kind is NodeKind.TEST]
        print(
            f"{name}: {result.status.value}, {len(result.changes)} changed, "
            f"{len(result.impacted)} impacted, {len(tests)} tests, {len(result.cut_off)} beyond "
            f"limits, {time.perf_counter() - started:.0f}s"
        )
        return result

    def score(result: Analysis, part: str) -> float:
        return max((i.score for i in result.impacted if part in i.id), default=0)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        clone = Path(folder) / "demo"
        git(
            source,
            "-c",
            "core.autocrlf=false",
            "clone",
            "-q",
            "--no-hardlinks",
            str(source),
            str(clone),
        )
        git(clone, "config", "core.autocrlf", "false")
        git(clone, "checkout", "-q", "-b", "base")
        change(clone, "items-route", [ROUTE_EDIT], {})
        change(clone, "shared-function", [SHARED_EDIT], {})
        change(clone, "dependencies-only", [], {"uv.lock": "\n", "backend/pyproject.toml": "\n"})
        change(clone, "sensitive-only", [], {".env": f"\n{FAKE_SECRET}\n"})

        route = analyse("items-route")
        check("finds test_items.py", score(route, "test_items.py#") > 0)
        check("finds items.spec.ts", score(route, "items.spec.ts#") > 0)
        check("reaches the items page", score(route, "#/items:page") > 0)

        shared = analyse("shared-function")
        for name in ("items", "settings", "admin"):
            check(f"reaches the {name} page", score(shared, f"#/{name}:page") > 0)
        for part in ("items.spec.ts#", "user-settings.spec.ts#", "test_items.py#"):
            check(f"reaches {part[:-1]} with score {score(shared, part)}", score(shared, part) > 0)
        old = analyse("shared-function", Limits(min_score=0.1, max_hops=8))
        print(f"  with the earlier limits, items.spec.ts scores {score(old, 'items.spec.ts#')}")

        dependencies = analyse("dependencies-only")
        check("is not assessed", dependencies.status is AnalysisStatus.NOT_ASSESSED)

        sensitive = analyse("sensitive-only")
        check("is not assessed", sensitive.status is AnalysisStatus.NOT_ASSESSED)
        check("names the file", sensitive.sensitive == (".env",))
        check("shows no content", "fake0" not in sensitive.model_dump_json())
        frameworks = [f.name for r in (route, shared) for f in r.frameworks]
        check(f"no framework warning (found {frameworks})", not frameworks)
    print(f"{len(failures)} failed" if failures else "All checks passed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
