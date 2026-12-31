"""Entry point for the `changeripple` command."""

import typer

from changeripple import __version__

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """Predict the regression risk of a code change before it is merged."""


@app.command()
def version() -> None:
    """Print the installed version."""
    typer.echo(__version__)
