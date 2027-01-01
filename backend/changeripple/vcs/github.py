"""Read pull requests and commits from GitHub, and publish results. PR text is untrusted."""

import base64
import json
import os
import subprocess
from collections.abc import Mapping
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from changeripple.core.retry import TemporaryError, asked_wait, is_temporary, retrying
from changeripple.vcs.provider import MARKER, Check, PullRequest

_TIMEOUT_SECONDS = 30
_FETCH_SECONDS = 600
_PAGE = 100
# The author of everything posted with the token of a workflow run
_AUTHOR = "github-actions[bot]"


class GitHubError(Exception):
    pass


class _OutageError(GitHubError, TemporaryError):
    """GitHub is busy or can't be reached."""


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
        title=str(data.get("title") or ""),
        body=str(data.get("body") or ""),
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
        return self._send("GET", f"{path}?{urlencode(query)}" if query else path)

    def _send(self, method: str, path: str, content: Mapping[str, Any] | None = None) -> Any:
        return retrying(lambda: self._send_once(method, path, content))

    def _send_once(self, method: str, path: str, content: Mapping[str, Any] | None = None) -> Any:
        request = Request(  # noqa: S310 - the address comes from the runner's own settings
            f"{self._api}/repos/{self._repository}{path}",
            data=None if content is None else json.dumps(content).encode(),
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
                "User-Agent": "changeripple",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            method=method,
        )
        try:
            with urlopen(request, timeout=_TIMEOUT_SECONDS) as response:  # noqa: S310
                return json.load(response)
        except HTTPError as error:
            message = f"GitHub answered {error.code} to {method} {path}"
            headers = {k.lower(): v for k, v in error.headers.items()}
            if is_temporary(error.code, headers):
                raise _OutageError(message, asked_wait(headers)) from None
            raise GitHubError(message) from None
        except OSError, HTTPException, ValueError:
            raise _OutageError(f"GitHub can't be reached for {method} {path}") from None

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

    def is_admin(self, user: str) -> bool:
        return bool(self._get(f"/collaborators/{quote(user)}/permission")["permission"] == "admin")

    def _own_comment(self, number: int) -> int | None:
        """Our comment. Anyone can copy the marker, so its author must match as well."""
        page = 1
        while True:
            comments = self._get(f"/issues/{number}/comments", per_page=str(_PAGE), page=str(page))
            for found in comments:
                author = found["user"] or {}
                if (
                    author.get("login") == _AUTHOR
                    and author.get("type") == "Bot"
                    and str(found["body"]).startswith(MARKER)
                ):
                    return int(found["id"])
            if len(comments) < _PAGE:
                return None
            page += 1

    def publish_comment(self, number: int, body: str) -> None:
        """Update our comment on the pull request, or add it the first time."""
        retrying(lambda: self._publish_comment_once(number, body))

    def _publish_comment_once(self, number: int, body: str) -> None:
        # An outage can hide that the comment was added, so each attempt looks for it again.
        found = self._own_comment(number)
        if found is None:
            self._send_once("POST", f"/issues/{number}/comments", {"body": body})
        else:
            self._send_once("PATCH", f"/issues/comments/{found}", {"body": body})

    def publish_check(self, commit: str, check: Check) -> None:
        output = {"title": check.title, "summary": check.summary}
        if check.text:
            output["text"] = check.text
        content = {
            "name": "ChangeRipple risk",
            "head_sha": commit,
            "status": "completed",
            "conclusion": check.conclusion,
            "output": output,
        }
        self._send("POST", "/check-runs", content)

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
        self._git(folder, environment, ["init", "--quiet", "--bare", "."])
        # Git doesn't say whether a failure is temporary, so always try again.
        retrying(
            lambda: self._git(
                folder, environment,
                ["fetch", "--quiet", "--no-tags", "--no-recurse-submodules",
                 "--no-write-fetch-head", "--no-auto-maintenance", source, *specs],
            )
        )  # fmt: skip

    @staticmethod
    def _git(folder: Path, environment: Mapping[str, str], command: list[str]) -> None:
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
            raise _OutageError(f"git {command[0]} failed with exit code {done.returncode}")
