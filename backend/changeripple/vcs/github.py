"""Read pull requests and commits from GitHub. PR content is treated as untrusted data."""

import base64
import json
import os
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

_TIMEOUT_SECONDS = 30
_FETCH_SECONDS = 600


class GitHubError(Exception):
    pass


@dataclass(frozen=True)
class PullRequest:
    number: int
    base_branch: str
    head: str
    head_repository: int | None
    open: bool
    draft: bool


def _pull_request(data: Mapping[str, Any]) -> PullRequest:
    # The head repository is missing when a fork has been deleted.
    source = data["head"]["repo"]
    return PullRequest(
        number=int(data["number"]),
        base_branch=str(data["base"]["ref"]),
        head=str(data["head"]["sha"]),
        head_repository=int(source["id"]) if source else None,
        open=data["state"] == "open",
        draft=bool(data["draft"]),
    )


class GitHub:
    def __init__(
        self,
        repository: str,
        token: str,
        api: str = "https://api.github.com",
        server: str = "https://github.com",
    ) -> None:
        self._repository = repository
        self._token = token
        self._api = api.rstrip("/")
        self._server = server.rstrip("/")

    def _get(self, path: str, **query: str) -> Any:
        url = f"{self._api}/repos/{self._repository}{path}"
        request = Request(  # noqa: S310 - the address comes from the runner's own settings
            f"{url}?{urlencode(query)}" if query else url,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self._token}",
                "User-Agent": "changeripple",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with urlopen(request, timeout=_TIMEOUT_SECONDS) as response:  # noqa: S310
                return json.load(response)
        except HTTPError as error:
            raise GitHubError(f"GitHub answered {error.code} for {path}") from None
        except URLError, TimeoutError, ValueError:
            raise GitHubError(f"GitHub can't be reached for {path}") from None

    def pull_request(self, number: int) -> PullRequest:
        return _pull_request(self._get(f"/pulls/{number}"))

    def find_pull_request(
        self, owner: str, branch: str, repository: int, head: str
    ) -> PullRequest | None:
        """The open pull request whose latest commit is `head`, or None if it has moved on.

        If one branch is offered to several base branches, the oldest pull request is used.
        """
        found = self._get("/pulls", state="open", head=f"{owner}:{branch}", per_page="100")
        matching = [
            pull
            for pull in map(_pull_request, found)
            if pull.head == head and pull.head_repository == repository
        ]
        return min(matching, key=lambda p: p.number, default=None)

    def fetch(self, folder: Path, refs: Mapping[str, str]) -> None:
        """Fetch refs as objects into a bare repository. Nothing is ever checked out."""
        folder.mkdir(parents=True, exist_ok=True)
        secret = base64.b64encode(f"x-access-token:{self._token}".encode()).decode()
        environment = {
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "GIT_TERMINAL_PROMPT": "0",
            # Settings in the environment never reach the command line or a file.
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"http.{self._server}/.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {secret}",
        }
        source = f"{self._server}/{quote(self._repository)}.git"
        specs = [f"+{remote}:{local}" for remote, local in refs.items()]
        for command in (
            ["init", "--quiet", "--bare", "."],
            ["fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
             "--no-auto-maintenance", source, *specs],
        ):  # fmt: skip
            try:
                done = subprocess.run(  # noqa: S603 - fixed program, no shell
                    ["git", "-C", str(folder), *command],  # noqa: S607
                    capture_output=True,
                    env=environment,
                    timeout=_FETCH_SECONDS,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                raise GitHubError(f"git {command[0]} took too long") from None
            if done.returncode != 0:
                raise GitHubError(f"git {command[0]} failed with exit code {done.returncode}")
