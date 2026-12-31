"""Decide what an event asks for, fetch it, and analyse it.

`fetch` has a token and network access, but only moves git objects. `run` reads code, and
gets neither. They exchange one small file, the target.
`publish` may write to the pull request, and sees only the finished result.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from changeripple.analysis import analyze, find_graph_key, index_commit
from changeripple.core.hidden import hidden_characters
from changeripple.core.model import HiddenCharacter
from changeripple.core.result import PullRequestResult, ResultError, read_result
from changeripple.report import pull_request as report
from changeripple.store.graphs import GraphStore
from changeripple.vcs.git import GitRepo
from changeripple.vcs.provider import Check, PullRequest, VCSProvider

BASE = "refs/changeripple/base"
HEAD = "refs/changeripple/head"


class ActionError(Exception):
    pass


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["index", "analyse", "skip"]
    repository: str
    key: str = ""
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
    )


def run(folder: Path) -> str:
    """Analyse what was fetched. Returns one line for the log."""
    target = Target.model_validate_json((folder / "target.json").read_bytes())
    repo = GitRepo(folder / "repo")
    graphs = GraphStore(folder / "graphs")
    if target.mode == "skip":
        return f"Skipped: {target.reason}"
    if target.mode == "index":
        found = index_commit(repo, BASE, graphs)
        return f"Indexed {found.commit}: {len(found.document.nodes)} nodes"
    reused = graphs.load(target.key) is not None
    analysis = analyze(repo, BASE, HEAD, graphs=graphs)
    result = PullRequestResult(
        repository=target.repository, number=target.number, head=analysis.head, analysis=analysis
    )
    (folder / "result.json").write_text(result.model_dump_json(by_alias=True), "utf-8")
    how = "a saved graph" if reused else "a new graph"
    return f"Pull request {target.number}: {analysis.status.value}, using {how} for the base"


def publish(
    name: str,
    event: Mapping[str, Any],
    repository: str,
    github: VCSProvider,
    result_file: Path,
    run_url: str,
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
        body = report.comment(result.analysis, in_text)
        check = report.check(result.analysis, in_text)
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
            file.write(f"mode={target.mode}\nkey={target.key}\n")


def read_event(path: Path) -> Mapping[str, Any]:
    try:
        event = json.loads(path.read_bytes())
    except OSError, ValueError:
        raise ActionError("the event file can't be read") from None
    if not isinstance(event, dict):
        raise ActionError("the event file is invalid")
    return event
