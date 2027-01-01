import re
from pathlib import Path

from changeripple.core.config import RepoConfig, parse_config

TEMPLATE = Path(__file__).parents[2] / "examples" / "changeripple-settings.yml"


def test_the_settings_template_changes_nothing_until_edited() -> None:
    assert parse_config(TEMPLATE.read_text("utf-8")) == RepoConfig()


def test_the_settings_template_shows_every_setting() -> None:
    text = re.sub(r"(?m)^# (?=[a-z_]+: )", "", TEMPLATE.read_text("utf-8"))
    assert parse_config(text).model_fields_set == RepoConfig.model_fields.keys()
