"""The graph format shared by all indexers (PLAN.md, section 6)."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from changeripple.core.masking import safe_snippet


class NodeKind(StrEnum):
    FILE = "file"
    FUNCTION = "function"
    METHOD = "method"
    CLASS = "class"
    VARIABLE = "variable"
    MODULE = "module"
    ROUTE = "route"
    PAGE = "page"
    DB_TABLE = "db_table"
    TEST = "test"
    FEATURE = "feature"


class EdgeKind(StrEnum):
    CALLS = "calls"
    EXTENDS = "extends"
    READS_TABLE = "reads_table"
    WRITES_TABLE = "writes_table"
    HANDLES = "handles"
    HTTP_CALLS = "http_calls"
    REFERENCES = "references"
    MAY_CALL = "may_call"
    IMPORTS = "imports"
    VISITS = "visits"
    RENDERS = "renders"
    CO_CHANGES = "co_changes"


CONFIDENCE: dict[EdgeKind, float] = {
    EdgeKind.CALLS: 1.0,
    EdgeKind.EXTENDS: 1.0,
    EdgeKind.READS_TABLE: 1.0,
    EdgeKind.WRITES_TABLE: 1.0,
    EdgeKind.HANDLES: 1.0,
    EdgeKind.RENDERS: 1.0,
    EdgeKind.HTTP_CALLS: 0.8,
    EdgeKind.VISITS: 0.8,
    EdgeKind.REFERENCES: 0.7,
    EdgeKind.MAY_CALL: 0.6,
    EdgeKind.IMPORTS: 0.5,
    EdgeKind.CO_CHANGES: 0.3,
}


def node_id(file: str, name: str, kind: NodeKind) -> str:
    return f"{file.replace('\\', '/')}#{name}:{kind.value}"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class Node(_Model):
    id: str
    kind: NodeKind
    file: str
    start: int
    end: int
    signature_hash: str = ""
    body_hash: str = ""


class Edge(_Model):
    source: str = Field(alias="from")
    target: str = Field(alias="to")
    kind: EdgeKind
    file: str
    line: int
    confidence: float = Field(ge=0, le=1)
    via: tuple[str, ...] = ()


class Unresolved(_Model):
    file: str
    line: int
    # Masked here, so no code path can store the raw text.
    text: Annotated[str, AfterValidator(safe_snippet)]
    reason: str


class IndexDocument(_Model):
    schema_version: Literal[1] = 1
    nodes: tuple[Node, ...] = ()
    edges: tuple[Edge, ...] = ()
    unresolved: tuple[Unresolved, ...] = ()
