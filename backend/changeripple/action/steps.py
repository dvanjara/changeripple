"""Decide what an event asks for, fetch it, and analyse it.

`fetch` has a token and network access, but only moves git objects. `run` reads code, and
gets neither. They exchange one small file, the target.
`explain` holds the AI key, and sees only the masked facts in the result.
`publish` may write to the pull request, and sees only the finished result.
"""

import json
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from changeripple.analysis import TooLargeError, analyze, find_graph_key, find_rules, index_commit
from changeripple.core.hidden import hidden_characters
from changeripple.core.model import Analysis, HiddenCharacter, NodeKind
from changeripple.core.result import PullRequestResult, ResultError, read_outcome, read_result
from changeripple.llm.explain import Settings, confirm, explain
from changeripple.llm.facts import build_facts
from changeripple.llm.schema import Outcome, Problem
from changeripple.report import pull_request as report
from changeripple.report.markdown import code, table
from changeripple.store.graphs import GraphStore
from changeripple.vcs.git import GitRepo
from changeripple.vcs.github import GitHubError
from changeripple.vcs.provider import Check, PullRequest, VCSProvider
from changeripple.vcs.workcopy import load_config

BASE = "refs/changeripple/base"
HEAD = "refs/changeripple/head"
SUMMARY = "summary.md"


class ActionError(Exception):
    pass


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["index", "analyse", "skip"]
    repository: str
    key: str = ""
    ai: bool = False  # a repository admin has agreed to the AI explanation
    number: int = 0
    reason: str = ""


def _asked_for(name: str, event: Mapping[str, Any], github: VCSProvider) -> PullRequest | str:
    """The pull request an event is about, or the reason to skip it."""
    if name == "workflow_dispatch":
        number = str((event.get("inputs") or {}).get("number", ""))
        if not number.isascii() or not number.isdigit() or int(number) == 0:
            raise ActionError("the pull request number must be a positive whole number")
        pull = github.pull_request(int(number))
    elif name == "workflow_run":
        # The trigger runs the pull request's own copy of the workflow, so believe only what
        # GitHub itself says about the run, never anything the run produced.
        run = event["workflow_run"]
        source = run["head_repository"]
        if run["event"] != "pull_request" or source is None:
            return "the trigger was not a pull request"
        found = github.find_pull_request(
            source["owner"]["login"], run["head_branch"], source["id"], run["head_sha"]
        )
        if found is None:
            return "no open pull request has this commit as its latest one"
        pull = found
    else:
        raise ActionError(f"the event {name} is not supported")
    if not pull.open:
        return "the pull request is closed"
    return "the pull request is a draft" if pull.draft else pull


def _ai_approved(repo: GitRepo, github: VCSProvider) -> bool:
    """Only a current admin's name counts, read from the base branch."""
    name = load_config(repo, repo.commit(BASE)).ai_approved_by
    if name is None:
        return False
    try:
        return github.is_admin(name)
    except GitHubError:
        return False


def fetch(
    name: str, event: Mapping[str, Any], repository: str, github: VCSProvider, to: Path
) -> Target:
    repo_folder = to / "repo"
    if name == "push":
        if event.get("deleted"):
            return Target(mode="skip", repository=repository, reason="the branch was deleted")
        github.fetch(repo_folder, {event["ref"]: BASE})
        repo = GitRepo(repo_folder)
        return Target(mode="index", repository=repository, key=find_graph_key(repo, BASE, BASE))

    pull = _asked_for(name, event, github)
    if isinstance(pull, str):
        return Target(mode="skip", repository=repository, reason=pull)
    github.fetch(
        repo_folder,
        {f"refs/heads/{pull.base_branch}": BASE, f"refs/pull/{pull.number}/head": HEAD},
    )
    repo = GitRepo(repo_folder)
    if repo.commit(HEAD) != pull.head:
        reason = "the pull request has a newer commit"
        return Target(mode="skip", repository=repository, reason=reason)
    return Target(
        mode="analyse",
        repository=repository,
        number=pull.number,
        key=find_graph_key(repo, BASE, HEAD),
        ai=_ai_approved(repo, github),
    )


def _summary(title: str, rows: list[tuple[str, str]]) -> str:
    """For the run's page. It holds only counts and times: no code, names or paths."""
    return "\n".join([f"### ChangeRipple {title}", "", *table(("", ""), rows), ""])


def _numbers(analysis: Analysis) -> list[tuple[str, str]]:
    risk = analysis.risk
    affected = sum(1 for i in analysis.impacted if i.kind not in (NodeKind.TEST, NodeKind.FILE))
    return [
        ("Result", analysis.status.value),
        ("Risk", f"{risk.band.value}, {risk.score} of 100" if risk else "not assessed"),
        ("Analysis confidence", analysis.confidence.level.value),
        ("Changed, affected, tests", f"{len(analysis.changes)}, {affected}, {len(analysis.tests)}"),
        ("Changed files not assessed", str(len(analysis.not_assessed) + len(analysis.sensitive))),
    ]


def run(folder: Path) -> str:
    """Analyse what was fetched. Returns one line for the log, and leaves a summary."""
    started = time.monotonic()
    target = Target.model_validate_json((folder / "target.json").read_bytes())
    repo = GitRepo(folder / "repo")
    graphs = GraphStore(folder / "graphs")
    if target.mode == "skip":
        return f"Skipped: {target.reason}"
    if target.mode == "index":
        try:
            found = index_commit(repo, BASE, graphs)
        except TooLargeError as error:
            # A push must not fail for this. Pull requests say it in their comment.
            (folder / SUMMARY).write_text(
                _summary("graph", [("Result", f"none: {error}")]), "utf-8"
            )
            return f"Not indexed: {error}"
        document = found.document
        rows = [
            ("Nodes, edges", f"{len(document.nodes)}, {len(document.edges)}"),
            ("Time", f"{time.monotonic() - started:.1f} s"),
        ]
        (folder / SUMMARY).write_text(_summary("graph of the default branch", rows), "utf-8")
        return f"Indexed {found.commit}: {len(document.nodes)} nodes"
    reused = graphs.load(target.key) is not None
    analysis = analyze(repo, BASE, HEAD, graphs=graphs)
    facts = None
    if target.ai:
        rules = find_rules(repo, BASE, HEAD)
        facts = build_facts(
            repo, analysis, rules.block_list, rules.config.ai_exclude, rules.renamed
        )
    result = PullRequestResult(
        repository=target.repository,
        number=target.number,
        head=analysis.head,
        analysis=analysis,
        facts=facts,
    )
    (folder / "result.json").write_text(result.model_dump_json(by_alias=True), "utf-8")
    how = "a saved graph" if reused else "a new graph"
    rows = [
        *_numbers(analysis),
        ("Graph of the base commit", "from the cache" if reused else "not in the cache"),
        ("Time", f"{time.monotonic() - started:.1f} s"),
    ]
    (folder / SUMMARY).write_text(_summary("analysis", rows), "utf-8")
    return f"Pull request {target.number}: {analysis.status.value}, using {how} for the base"


def write_explanation(result_file: Path, to: Path, read: Callable[[], Settings]) -> str:
    """Ask the model, and save the outcome. Returns the audit record for the job summary."""
    result = read_result(result_file)
    outcome = explain(result, read)
    to.write_text(outcome.model_dump_json(), "utf-8")
    answer = outcome.problem.value if outcome.problem else outcome.status
    lines = ["### ChangeRipple AI explanation", "", f"Result: {answer}"]
    if outcome.audit:
        lines += ["", *table(("Record", "Value"), [
            (name.replace("_", " "), code(str(value)))
            for name, value in outcome.audit.model_dump().items()
        ])]  # fmt: skip
    return "\n".join(lines)


def _explanation(result: PullRequestResult, file: Path | None) -> Outcome | None:
    """`file` is None when no AI step was meant to run."""
    if file is None:
        return None
    outcome = read_outcome(file, result)
    if outcome is None:
        return Outcome(
            head=result.head, number=result.number, status="failed", problem=Problem.MISSING
        )
    if result.facts is None:
        # An explanation without facts can't be checked, so never show one.
        return None if outcome.status == "explained" else outcome
    return confirm(outcome, result.facts)


def publish(
    name: str,
    event: Mapping[str, Any],
    repository: str,
    github: VCSProvider,
    result_file: Path,
    run_url: str,
    explanation: Path | None = None,
    source: str = "",
    map_page: str = "",
) -> str:
    """Post the result, or say that there is none. Returns one line for the log.

    The pull request is looked up again rather than taken from the result, so that a wrong
    result can't reach another pull request.
    """
    pull = _asked_for(name, event, github)
    if isinstance(pull, str):
        return f"Not published: {pull}"
    try:
        result = read_result(result_file)
        if (result.repository, result.number) != (repository, pull.number):
            raise ResultError("the result file is about another pull request")
    except ResultError as error:
        body, check = report.failure(run_url)
        log = f"Published a failure notice: {error}"
    else:
        if result.head != pull.head:
            return "Not published: the pull request has a newer commit"
        in_text = [
            HiddenCharacter(file=part, line=line, code_point=point)
            for part, text in (("title", pull.title), ("description", pull.body))
            for line, point in hidden_characters(text.replace("\r\n", "\n"))
        ]
        outcome = _explanation(result, explanation)
        body = report.comment(
            result.analysis, in_text, outcome, result.facts, source, map_page, pull.number
        )
        check = report.check(result.analysis, in_text, source)
        log = f"Published to pull request {pull.number}: {check.title}"
    _publish_both(github, pull, body, check)
    return log


def _publish_both(github: VCSProvider, pull: PullRequest, body: str, check: Check) -> None:
    """A problem with one of the two must not hold back the other."""
    try:
        github.publish_check(pull.head, check)
    finally:
        github.publish_comment(pull.number, body)


def write_target(folder: Path, target: Target, outputs: Path | None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "target.json").write_text(target.model_dump_json(), "utf-8")
    if outputs:
        with outputs.open("a", encoding="utf-8") as file:
            file.write(f"mode={target.mode}\nkey={target.key}\nai={str(target.ai).lower()}\n")


def read_event(path: Path) -> Mapping[str, Any]:
    try:
        event = json.loads(path.read_bytes())
    except OSError, ValueError:
        raise ActionError("the event file can't be read") from None
    if not isinstance(event, dict):
        raise ActionError("the event file is invalid")
    return event
