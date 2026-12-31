"""The optional `.changeripple.yml` file of an analysed repository."""

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

CONFIG_FILE = ".changeripple.yml"


class ConfigError(Exception):
    """The file is invalid. Analysis stops, since its sensitive paths can't be known."""


class RepoConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    features: dict[str, list[str]] = Field(default_factory=dict)
    critical_features: list[str] = Field(default_factory=list)
    ignore: list[str] = Field(default_factory=list)
    sensitive_paths: list[str] = Field(default_factory=list)
    # The GitHub name of the repository admin who agreed to the AI explanation
    ai_approved_by: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{1,39}$")
    ai_exclude: list[str] = Field(default_factory=list)
    aliases: dict[str, str] = Field(default_factory=dict)


def parse_config(text: str) -> RepoConfig:
    try:
        return RepoConfig.model_validate(yaml.safe_load(text) or {})
    except yaml.YAMLError as error:
        raise ConfigError(f"{CONFIG_FILE} is not valid YAML") from error
    except ValidationError as error:
        # Name the settings only: the values could be sensitive.
        fields = sorted({".".join(map(str, e["loc"])) or "file" for e in error.errors()})
        raise ConfigError(f"{CONFIG_FILE} has invalid settings: {', '.join(fields)}") from None
