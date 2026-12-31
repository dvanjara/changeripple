"""What the model is given, what it must answer, and what is recorded about the call."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FactNode(_Model):
    name: str
    role: Literal["changed", "affected", "test"]
    kind: str
    strength: float = 1
    # From this node back to the change, as aliases. Steps that were left out are not listed.
    path: tuple[str, ...] = ()


class FactDiff(_Model):
    file: str
    diff: str


class Facts(_Model):
    """The only thing a model ever sees. Nodes go by alias, so an invented one is noticed."""

    risk_band: Literal["low", "medium", "high"]
    score: int
    confidence: str
    reasons: tuple[str, ...]
    nodes: dict[str, FactNode]
    without_test: tuple[str, ...]
    diffs: tuple[FactDiff, ...]
    trimmed: bool


class Scenario(_Model):
    description: str = Field(min_length=1, max_length=1000)
    node_ids: tuple[str, ...]


class SuggestedTest(_Model):
    title: str = Field(min_length=1, max_length=300)
    reason: str = Field(min_length=1, max_length=1000)
    node_ids: tuple[str, ...]


class Explanation(_Model):
    summary: str = Field(min_length=1, max_length=2000)
    risk_band: Literal["low", "medium", "high"]
    failure_scenarios: tuple[Scenario, ...]
    suggested_tests: tuple[SuggestedTest, ...]


class Problem(StrEnum):
    """Why there is no explanation, in terms that are safe to publish."""

    NO_KEY = "no API key is set"
    MODEL = "the chosen model is not on the allowed list"
    SETTINGS = "the AI settings are incomplete"
    INPUT = "the input could not be cleaned safely"
    PROVIDER = "the AI provider did not answer"
    INVALID = "the answer had the wrong format"
    CONTRADICTION = "the answer contradicted the calculated risk"
    APPROVAL = "the answer judged whether to merge, which it must not"
    MISSING = "the AI step did not finish"


class Audit(_Model):
    """Never holds the prompt, the answer or any code."""

    model: str
    prompt_version: str
    input_hash: str
    result: str
    attempts: int
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    seconds: float = 0


class Outcome(_Model):
    head: str
    number: int
    status: Literal["explained", "off", "failed"]
    problem: Problem | None = None
    explanation: Explanation | None = None
    audit: Audit | None = None


def answer_schema() -> dict[str, Any]:
    """Written out, because strict modes accept only a small part of JSON Schema."""

    def record(**fields: Any) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": fields,
            "required": list(fields),
            "additionalProperties": False,
        }

    text = {"type": "string"}
    ids = {"type": "array", "items": text}
    return record(
        summary=text,
        risk_band={"type": "string", "enum": ["low", "medium", "high"]},
        failure_scenarios={"type": "array", "items": record(description=text, node_ids=ids)},
        suggested_tests={
            "type": "array",
            "items": record(title=text, reason=text, node_ids=ids),
        },
    )
