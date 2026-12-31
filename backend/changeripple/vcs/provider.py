"""What the product needs from a code host, so that others can be added next to GitHub."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

# The hidden first line of our comment, by which it is found again
MARKER = "<!-- changeripple:report -->"


@dataclass(frozen=True)
class PullRequest:
    number: int
    base_branch: str
    head: str
    head_repository: int | None
    open: bool
    draft: bool
    title: str = ""
    body: str = ""


@dataclass(frozen=True)
class Check:
    """A result that never blocks: there is no failing conclusion."""

    conclusion: Literal["success", "neutral"]
    title: str
    summary: str
    text: str


class VCSProvider(Protocol):
    def pull_request(self, number: int) -> PullRequest: ...

    def find_pull_request(
        self, owner: str, branch: str, repository: int, head: str
    ) -> PullRequest | None: ...

    def is_admin(self, user: str) -> bool: ...

    def fetch(self, folder: Path, refs: Mapping[str, str]) -> None: ...

    def publish_comment(self, number: int, body: str) -> None: ...

    def publish_check(self, commit: str, check: Check) -> None: ...
