from typer.testing import CliRunner

from changeripple import __version__
from changeripple.cli.main import app

runner = CliRunner()


def test_version_prints_the_package_version() -> None:
    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_unknown_command_fails() -> None:
    assert runner.invoke(app, ["no-such-command"]).exit_code != 0
