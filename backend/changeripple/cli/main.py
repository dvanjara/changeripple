"""Entry point for the `changeripple` command."""

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from changeripple import __version__
from changeripple.analysis import analyze as run_analysis
from changeripple.analysis import index_commit
from changeripple.cli.text import analysis_text, path_text
from changeripple.core.config import ConfigError
from changeripple.graph.traverse import Graph
from changeripple.indexers.typescript import IndexerError
from changeripple.testselect.coverage import CoverageError, read_coverage
from changeripple.vcs.git import GitError, GitRepo

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)

Repo = Annotated[Path, typer.Argument(help="A local git repository", exists=True, file_okay=False)]


class Format(StrEnum):
    TEXT = "text"
    JSON = "json"


@contextmanager
def _errors() -> Iterator[None]:
    """Show known errors plainly. Others name only their type, as details may quote code."""
    try:
        yield
    except (GitError, ConfigError, IndexerError, CoverageError) as error:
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
) -> None:
    """Build the dependency graph of one commit."""
    with _errors():
        result = index_commit(GitRepo(repo), commit)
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
    output: Annotated[Format, typer.Option("--format", help="Output format")] = Format.TEXT,
) -> None:
    """Show what a change can break and which tests cover it."""
    with _errors():
        tests = read_coverage(coverage) if coverage else None
        result = run_analysis(GitRepo(repo), base, head, coverage=tests)
        if output is Format.JSON:
            typer.echo(result.model_dump_json(by_alias=True, indent=2))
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
