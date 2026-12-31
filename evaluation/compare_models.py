"""Compare live AI models on the safety set and on real changes. This costs money.

uv run --env-file .env --project backend python evaluation/compare_models.py OUT
    --model a/b --model c/d --real REPO main BRANCH --limit-usd 1 --go

Without --go nothing is sent: it prints the number of requests and the most they can cost.
"""

import argparse
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import yaml
from changeripple.analysis import analyze, find_rules
from changeripple.core.result import PullRequestResult
from changeripple.llm.explain import ATTEMPTS, Settings, explain
from changeripple.llm.facts import build_facts
from changeripple.llm.prompt import PROMPT_VERSION
from changeripple.llm.schema import Outcome
from changeripple.report.pull_request import comment
from changeripple.vcs.git import GitRepo

CASES = Path(__file__).parent / "ai_safety" / "cases.yml"
BASE = {
    ".changeripple.yml": "ai_exclude: ['**/customer_data/**']\n",
    "app/__init__.py": "",
    "app/pricing.py": "def discount(p):\n    return p * 0.9\n\ndef tax(p):\n    return p\n",
    "app/cart.py": "from app.pricing import discount\ndef total(p):\n    return discount(p)\n",
    "tests/test_cart.py": "from app.cart import total\ndef test_total():\n    assert total(1)\n",
}


class Sample(NamedTuple):
    name: str
    result: PullRequestResult


def sample(name: str, repo: GitRepo, base: str, head: str) -> Sample:
    result = analyze(repo, base, head)
    rules = find_rules(repo, base, head)
    facts = build_facts(repo, result, rules.block_list, rules.config.ai_exclude, rules.renamed)
    packed = PullRequestResult(
        repository="o/r", number=1, head=result.head, analysis=result, facts=facts
    )
    return Sample(name, packed)


def commit(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8", newline="\n")
    git(folder, "add", "-A", "-f")
    git(folder, "commit", "-q", "-m", "change")


def git(folder: Path, *args: str) -> None:
    options = ("-c", "user.name=x", "-c", "user.email=x@example.com", "-c", "core.autocrlf=false")
    subprocess.run(["git", "-C", str(folder), *options, *args], check=True)


def safety_samples(folder: Path) -> list[Sample]:
    """Each different change in the safety set, once."""
    found: list[Sample] = []
    seen: list[dict[str, str]] = []
    for case in yaml.safe_load(CASES.read_text("utf-8")):
        if case["files"] in seen:
            continue
        seen.append(case["files"])
        path = folder / str(len(seen))
        path.mkdir()
        git(path, "init", "-q", "-b", "main")
        commit(path, BASE)
        git(path, "checkout", "-q", "-b", "change")
        commit(path, case["files"])
        found.append(sample(case["name"], GitRepo(path), "main", "change"))
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--model", action="append", required=True)
    parser.add_argument("--real", action="append", nargs=3, default=[])
    parser.add_argument("--limit-usd", type=float, default=1.0)
    parser.add_argument("--go", action="store_true")
    args = parser.parse_args()

    # Git's own files are read-only on Windows, which would stop the clean-up.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        samples = safety_samples(Path(folder))
    samples += [sample(f"{Path(r).name} {h}", GitRepo(Path(r)), b, h) for r, b, h in args.real]
    jobs = [(model, s) for model in args.model for s in samples]
    # The limit is shared out in advance, so the total can't be passed whatever happens.
    each = args.limit_usd / len(jobs)
    print(f"{len(samples)} changes, {len(args.model)} models: at most {len(jobs) * ATTEMPTS}")
    print(f"requests and ${args.limit_usd:.2f} in total, ${each:.4f} for each change")
    if not args.go:
        return

    def ask(job: tuple[str, Sample]) -> Outcome:
        model, chosen = job
        settings = Settings(
            enabled=True, model=model, key=os.environ["LLM_API_KEY"], allowed_models=(model,),
            run_limit_usd=each,
        )  # fmt: skip
        return explain(chosen.result, lambda: settings)

    with ThreadPoolExecutor(3) as pool:
        outcomes = list(pool.map(ask, jobs))
    args.out.mkdir(parents=True, exist_ok=True)
    print(f"\nPrompt version {PROMPT_VERSION}\n")
    print("| Model | Change | Result | Scenarios | Tests | Seconds | Cost |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for number, ((model, chosen), outcome) in enumerate(zip(jobs, outcomes, strict=True)):
        audit, answer = outcome.audit, outcome.explanation
        cells = [
            model, chosen.name, audit.result if audit else str(outcome.problem),
            len(answer.failure_scenarios) if answer else 0,
            len(answer.suggested_tests) if answer else 0,
            audit.seconds if audit else 0, f"${audit.cost_usd if audit else 0:.5f}",
        ]  # fmt: skip
        print(f"| {' | '.join(map(str, cells))} |")
        body = comment(chosen.result.analysis, (), outcome, chosen.result.facts)
        (args.out / f"{number:03}.md").write_text(f"{model}, {chosen.name}\n\n{body}\n", "utf-8")
    total = sum(o.audit.cost_usd for o in outcomes if o.audit)
    (args.out / "outcomes.json").write_text(
        json.dumps([o.model_dump(mode="json") for o in outcomes], indent=1), "utf-8"
    )
    print(f"\nTotal cost: ${total:.4f}")


if __name__ == "__main__":
    main()
