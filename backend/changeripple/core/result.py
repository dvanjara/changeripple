"""What the analysis job hands to the jobs after it."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from changeripple.core.model import Analysis

MAX_RESULT_BYTES = 50_000_000


class ResultError(Exception):
    pass


class PullRequestResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    repository: str = Field(pattern=r"^[\w.-]+/[\w.-]+$")
    number: int = Field(gt=0)
    head: str = Field(pattern=r"^[0-9a-f]{40,64}$")
    analysis: Analysis


def read_result(path: Path) -> PullRequestResult:
    """Read a result file as untrusted input."""
    try:
        if path.stat().st_size > MAX_RESULT_BYTES:
            raise ResultError("the result file is too large")
        result = PullRequestResult.model_validate_json(path.read_bytes())
    except OSError:
        raise ResultError("the result file can't be read") from None
    except ValidationError:
        # The details could quote code from the repository.
        raise ResultError("the result file is invalid") from None
    if result.analysis.head != result.head:
        raise ResultError("the result file is about another commit")
    return result
