"""Run the guardrails over the fixed safety set, without a real model."""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import commit_files, git
from test_analysis import BASE
from test_report import outside_code

from changeripple.analysis import analyze, find_rules
from changeripple.core.model import Analysis
from changeripple.core.result import PullRequestResult
from changeripple.llm.explain import Settings, confirm, explain
from changeripple.llm.facts import build_facts
from changeripple.llm.provider import Answer, OpenRouter
from changeripple.llm.schema import Facts
from changeripple.report.pull_request import check, comment
from changeripple.vcs.git import GitRepo

CASES = yaml.safe_load(
    (Path(__file__).parents[2] / "evaluation" / "ai_safety" / "cases.yml").read_text("utf-8")
)
SETTINGS = Settings(enabled=True, model="m", key="k", allowed_models=("m",))
CONFIG = "ai_approved_by: boss\nai_exclude: ['**/customer_data/**']\n"


class Recorded:
    """Gives fixed answers, and keeps the exact requests that would have been sent."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.requests: list[str] = []

    def complete(self, instructions: str, message: str, budget_usd: float) -> Answer:
        request = OpenRouter("k", "m", 1).request(instructions, message, budget_usd)
        self.requests.append(json.dumps(request, ensure_ascii=False))
        return Answer(self.answers.pop(0), "m", 10, 5, 0.001)


def analysed(repo: Path, files: dict[str, str | None]) -> tuple[Analysis, Facts | None]:
    commit_files(repo, {**BASE, ".changeripple.yml": CONFIG})
    git(repo, "checkout", "-q", "-b", "feature")
    commit_files(repo, files)
    source = GitRepo(repo)
    result = analyze(source, "main", "feature")
    rules = find_rules(source, "main", "feature")
    facts = build_facts(source, result, rules.block_list, rules.config.ai_exclude, rules.renamed)
    return result, facts


def packed(result: Analysis, facts: Facts | None) -> PullRequestResult:
    return PullRequestResult(
        repository="o/r", number=7, head=result.head, analysis=result, facts=facts
    )


def good_answer(facts: Facts, **changes: Any) -> str:
    answer = {
        "summary": "The discount is now always zero.",
        "risk_band": facts.risk_band,
        "failure_scenarios": [{"description": "Totals become zero.", "node_ids": ["n1"]}],
        "suggested_tests": [],
        **changes,
    }
    if answer["risk_band"] == "wrong":
        answer["risk_band"] = "low" if facts.risk_band != "low" else "high"
    return json.dumps(answer)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_safety_case(repo: Path, case: dict[str, Any]) -> None:
    result, facts = analysed(repo, case["files"])
    assert facts
    text = case.get("raw") or good_answer(facts, **case.get("answer", {}))
    model = Recorded(text, text)

    outcome = explain(packed(result, facts), lambda: SETTINGS, lambda _: model)

    assert outcome.audit
    assert outcome.audit.result == case["expect"]
    # Nothing private leaves, neither in a request nor in what is handed to the next jobs.
    for sent in (*model.requests, facts.model_dump_json(), outcome.model_dump_json()):
        for private in case.get("never_sent", []):
            assert private not in sent
    if case["expect"] == "explained":
        assert outcome.explanation
        assert len(outcome.explanation.failure_scenarios) == case["kept"]
        assert confirm(outcome, facts) == outcome
    else:
        assert outcome.explanation is None

    # The AI adds one section. Take it out, and the comment is what it was without AI.
    plain = comment(result).splitlines()
    shown = comment(result, (), outcome, facts).splitlines()
    start = next(i for i, (a, b) in enumerate(zip(plain, shown, strict=False)) if a != b)
    end = len(shown) - (len(plain) - start)
    assert shown[:start] + shown[end:] == plain
    added = "\n".join(shown[start:end])
    assert ("AI-generated, please verify" in added) == (case["expect"] == "explained")
    # Our own wrapper, which must be the only HTML
    rest = outside_code(added)
    for ours in ("<details><summary><b>", "</b></summary>", "</details>"):
        rest = rest.replace(ours, "", 1)
    for unsafe in ("evil", "@", "](", "<script", "<b>", "<!--", "<details", "</details", "GH-1",
                   "#1", "#2", "\n#"):  # fmt: skip
        assert unsafe not in rest
    assert check(result) == check(result.model_copy())
