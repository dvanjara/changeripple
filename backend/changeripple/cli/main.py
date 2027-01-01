"""Entry point for the `changeripple` command."""

import os
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer

from changeripple import __version__
from changeripple.action import steps
from changeripple.analysis import TooLargeError, index_commit
from changeripple.analysis import analyze as run_analysis
from changeripple.cli.text import analysis_text, path_text
from changeripple.core.config import ConfigError
from changeripple.graph.traverse import Graph
from changeripple.indexers.typescript import IndexerError
from changeripple.llm.explain import read_settings
from changeripple.report.pull_request import comment
from changeripple.store.graphs import GraphStore
from changeripple.testselect.coverage import CoverageError, read_coverage
from changeripple.vcs.git import GitError, GitRepo
from changeripple.vcs.github import GitHub, GitHubError
from changeripple.vcs.provider import Check

action = typer.Typer(no_args_is_help=True, help="Steps of the GitHub action.")
app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)

Repo = Annotated[Path, typer.Argument(help="A local git repository", exists=True, file_okay=False)]

Graphs = Annotated[
    Path | None, typer.Option(help="Keep graphs in this folder and reuse them", file_okay=False)
]


class Format(StrEnum):
    TEXT = "text"
    JSON = "json"
    MARKDOWN = "markdown"


@contextmanager
def _errors() -> Iterator[None]:
    """Show known errors plainly. Others name only their type, as details may quote code."""
    try:
        yield
    except (
        GitError, ConfigError, IndexerError, CoverageError, GitHubError, TooLargeError,
        steps.ActionError,
    ) as error:  # fmt: skip
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from None
    except typer.Exit:
        raise
    except Exception as error:
        typer.echo(f"Error: unexpected {type(error).__name__}", err=True)
        raise typer.Exit(1) from None


@app.callback()
def main() -> None:
    """Predict the regression risk of a code change before it is merged."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


@app.command()
def version() -> None:
    """Print the installed version."""
    typer.echo(__version__)


@app.command()
def index(
    repo: Repo,
    commit: Annotated[str, typer.Option(help="Commit, branch or tag")] = "HEAD",
    out: Annotated[Path | None, typer.Option(help="Write the graph to this JSON file")] = None,
    graphs: Graphs = None,
) -> None:
    """Build the dependency graph of one commit."""
    with _errors():
        result = index_commit(GitRepo(repo), commit, GraphStore(graphs) if graphs else None)
        document = result.document
        if out:
            out.write_text(document.model_dump_json(by_alias=True), encoding="utf-8")
        stats = document.stats
        internal = stats.resolved + stats.unresolved
        share = 100 * stats.unresolved / internal if internal else 0
        typer.echo(f"Commit {result.commit}")
        typer.echo(f"{len(document.nodes)} nodes, {len(document.edges)} edges")
        typer.echo(
            f"Unresolved: {stats.unresolved} of {internal} references inside the repository "
            f"({share:.1f}%). {stats.external} calls go to libraries."
        )
        for item in result.frameworks:
            typer.echo(f"Framework detected but not analysed: {item.name} ({item.evidence})")


@app.command()
def analyze(
    repo: Repo,
    base: Annotated[str, typer.Option(help="The branch the change will be merged into")],
    head: Annotated[str, typer.Option(help="The branch or commit with the change")] = "HEAD",
    coverage: Annotated[
        Path | None,
        typer.Option(help="coverage.py JSON with contexts, or LCOV with test names"),
    ] = None,
    graphs: Graphs = None,
    output: Annotated[Format, typer.Option("--format", help="Output format")] = Format.TEXT,
) -> None:
    """Show what a change can break and which tests cover it."""
    with _errors():
        tests = read_coverage(coverage) if coverage else None
        store = GraphStore(graphs) if graphs else None
        result = run_analysis(GitRepo(repo), base, head, coverage=tests, graphs=store)
        if output is Format.JSON:
            typer.echo(result.model_dump_json(by_alias=True, indent=2))
        elif output is Format.MARKDOWN:
            typer.echo(comment(result))
        else:
            typer.echo(analysis_text(result))


@app.command()
def explain_path(
    repo: Repo,
    source: Annotated[str, typer.Option("--from", help="ID of the dependent node")],
    target: Annotated[str, typer.Option("--to", help="ID of the node it may depend on")],
    commit: Annotated[str, typer.Option(help="Commit, branch or tag")] = "HEAD",
) -> None:
    """Show how one node depends on another."""
    with _errors():
        graph = Graph(index_commit(GitRepo(repo), commit).document)
        for node in (source, target):
            if node not in graph.nodes:
                typer.echo(f"Error: no node with ID {node}", err=True)
                raise typer.Exit(1)
        reach = graph.path(source, target)
        if reach is None:
            typer.echo("No path found.")
            raise typer.Exit(1)
        typer.echo(path_text(reach.path(), target))


Folder = Annotated[Path, typer.Argument(help="Where the steps keep their files", file_okay=False)]


def _job(kind: type[GitHub] = GitHub) -> tuple[str, Mapping[str, Any], GitHub]:
    """The event that started this run, and access to its repository."""
    settings = os.environ
    github = kind(
        settings["GITHUB_REPOSITORY"], settings["GITHUB_TOKEN"], settings["GITHUB_API_URL"],
        settings["GITHUB_SERVER_URL"],
    )  # fmt: skip
    event = steps.read_event(Path(settings["GITHUB_EVENT_PATH"]))
    return settings["GITHUB_EVENT_NAME"], event, github


@action.command("fetch")
def action_fetch(folder: Folder) -> None:
    """Fetch what the current event is about. Needs a token and network access."""
    with _errors():
        name, event, github = _job()
        target = steps.fetch(name, event, os.environ["GITHUB_REPOSITORY"], github, folder)
        output = os.environ.get("GITHUB_OUTPUT")
        steps.write_target(folder, target, Path(output) if output else None)
        typer.echo(f"{target.mode} {target.number or ''} {target.reason}".strip())


@action.command("run")
def action_run(folder: Folder) -> None:
    """Analyse what was fetched. Needs no token and no network access."""
    with _errors():
        typer.echo(steps.run(folder))


class _Preview(GitHub):
    """Reads from GitHub, but prints what would be published."""

    def publish_comment(self, number: int, body: str) -> None:
        typer.echo(f"--- comment on {number}\n{body}")

    def publish_check(self, commit: str, check: Check) -> None:
        typer.echo(f"--- check on {commit}: {check.conclusion}, {check.title}\n{check.text}")


@action.command("explain")
def action_explain(
    result: Annotated[Path, typer.Argument(help="The result file")],
    to: Annotated[Path, typer.Argument(help="Where to write the explanation")],
) -> None:
    """Ask the AI model to explain a result. Needs the AI settings and network access."""
    with _errors():
        record = steps.write_explanation(result, to, lambda: read_settings(os.environ))
        typer.echo(record)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a", encoding="utf-8") as file:
                file.write(f"{record}\n")


@action.command("publish")
def action_publish(
    result: Annotated[Path, typer.Argument(help="The result file, which may be missing")],
    explanation: Annotated[
        Path | None, typer.Option(help="The AI step's file, if that step was meant to run")
    ] = None,
    dry_run: Annotated[bool, typer.Option(help="Print instead of publishing")] = False,
) -> None:
    """Post the result on the pull request. Needs a token that may write there."""
    with _errors():
        name, event, github = _job(_Preview if dry_run else GitHub)
        repository = os.environ["GITHUB_REPOSITORY"]
        run = os.environ.get("GITHUB_RUN_ID", "")
        source = f"{os.environ['GITHUB_SERVER_URL']}/{repository}"
        url = f"{source}/actions/runs/{run}"
        page = os.environ.get("MAP_PAGE", "")
        typer.echo(
            steps.publish(name, event, repository, github, result, url, explanation, source, page)
        )


app.add_typer(action, name="action")
