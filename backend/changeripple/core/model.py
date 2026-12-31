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


class Link(_Model):
    """A request or browser visit, before it is matched to a route or page."""

    source: str = Field(alias="from")
    kind: Literal["http", "visit"]
    method: str
    path: str
    file: str
    line: int


class Stats(_Model):
    """Calls by outcome. `external` means a library or built-in."""

    resolved: int = 0
    external: int = 0
    unresolved: int = 0


class RawIndex(_Model):
    """What one language indexer returns, before links are matched across languages."""

    schema_version: Literal[1] = 1
    nodes: tuple[Node, ...] = ()
    edges: tuple[Edge, ...] = ()
    links: tuple[Link, ...] = ()
    unresolved: tuple[Unresolved, ...] = ()
    stats: Stats = Stats()


class IndexDocument(_Model):
    schema_version: Literal[1] = 1
    nodes: tuple[Node, ...] = ()
    edges: tuple[Edge, ...] = ()
    unresolved: tuple[Unresolved, ...] = ()
    stats: Stats = Stats()


class Framework(_Model):
    """A framework in use that has no rules here, so some links are missing."""

    name: str
    evidence: str
    folder: str
    missing: str


class ChangeKind(StrEnum):
    ADDED = "added"
    DELETED = "deleted"
    RENAMED = "renamed"
    SIGNATURE = "signature changed"
    BODY = "body changed"
    REWIRED = "uses different code"


class Change(_Model):
    id: str
    kind: ChangeKind
    file: str
    start: int
    end: int
    previous_id: str | None = None


class Impacted(_Model):
    """A node that a change can reach, with the path that proves it."""

    id: str
    kind: NodeKind
    file: str
    start: int
    score: float
    path: tuple[Edge, ...]


class FileHistory(_Model):
    """How often a file changed in the year before the merge base."""

    file: str
    commits: int
    fixes: int


class CoChange(_Model):
    """A file that usually changes together with a changed one."""

    file: str
    changed_file: str
    shared: int
    commits: int


class FeatureImpact(_Model):
    name: str
    score: float
    nodes: int
    critical: bool = False


class RankReason(StrEnum):
    CHANGED = "test file changed"
    COVERAGE = "coverage includes the change"
    GRAPH = "depends on the change"


class RecommendedTest(_Model):
    id: str
    file: str
    start: int
    reason: RankReason
    score: float
    path: tuple[Edge, ...] = ()


class RunnerTool(StrEnum):
    PYTEST = "pytest"
    PLAYWRIGHT = "playwright"
    VITEST = "vitest"
    JEST = "jest"


class TestRunner(_Model):
    """The tool that runs a test file, and the folder to run it in."""

    __test__ = False  # not a test class, whatever pytest thinks of the name

    file: str
    tool: RunnerTool
    folder: str


class Level(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RiskFactor(_Model):
    name: str
    value: float = Field(ge=0, le=1)
    points: float
    max_points: int
    evidence: tuple[str, ...]


class Risk(_Model):
    """A rule-based score. It is not a probability."""

    scoring_version: str
    score: int = Field(ge=0, le=100)
    band: Level
    factors: tuple[RiskFactor, ...]


class Confidence(_Model):
    """How complete the analysis is, whatever the risk."""

    level: Level
    reasons: tuple[str, ...] = ()


class SkippedFile(_Model):
    path: str
    reason: str


class HiddenCharacter(_Model):
    """An invisible or reordering character. Line 0 means the file's name."""

    file: str
    line: int
    code_point: str = Field(pattern=r"^U\+[0-9A-F]{4,6}$")


class AnalysisStatus(StrEnum):
    ASSESSED = "assessed"
    NO_IMPACT = "no impact found"
    NOT_ASSESSED = "not assessed"


class Analysis(_Model):
    schema_version: Literal[1] = 1
    status: AnalysisStatus
    base: str
    head: str
    changes: tuple[Change, ...] = ()
    impacted: tuple[Impacted, ...] = ()
    # None when nothing could be assessed, which is not the same as low risk
    risk: Risk | None = None
    confidence: Confidence = Confidence(level=Level.LOW)
    tests: tuple[RecommendedTest, ...] = ()
    test_gaps: tuple[str, ...] = ()
    # How to run the recommended tests, for files where that is known
    runners: tuple[TestRunner, ...] = ()
    features: tuple[FeatureImpact, ...] = ()
    # The main feature of each changed or impacted file
    file_features: dict[str, str] = Field(default_factory=dict)
    history: tuple[FileHistory, ...] = ()
    co_changes: tuple[CoChange, ...] = ()
    # Dependents beyond the traversal limits
    cut_off: tuple[str, ...] = ()
    not_assessed: tuple[SkippedFile, ...] = ()
    sensitive: tuple[str, ...] = ()
    frameworks: tuple[Framework, ...] = ()
    hidden: tuple[HiddenCharacter, ...] = ()
    # Only those in changed or impacted files; `stats` covers the whole repository
    unresolved: tuple[Unresolved, ...] = ()
    stats: Stats = Stats()
