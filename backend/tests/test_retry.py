"""Short outages are tried again, lasting problems are not, and nothing is posted twice."""

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from test_action import EDIT
from test_ai_safety import SETTINGS, analysed, good_answer, packed

from changeripple.core.retry import WAITS, asked_wait
from changeripple.llm.explain import explain
from changeripple.llm.provider import Answer, ProviderError, ProviderOutageError
from changeripple.llm.schema import Problem
from changeripple.vcs.github import GitHub, GitHubError
from changeripple.vcs.provider import MARKER, Check

BOT = {"login": "github-actions[bot]", "type": "Bot"}


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The waits that were asked for. None of them really happens."""
    found: list[float] = []
    monkeypatch.setattr("changeripple.core.retry.time.sleep", found.append)
    return found


class Api:
    """A GitHub that answers with `plan` first: a status, headers, and if it still did the work."""

    def __init__(self) -> None:
        self.plan: list[tuple[int, dict[str, str], bool]] = []
        self.calls: list[str] = []
        self.comments: list[dict[str, Any]] = []

    def answer(self, method: str, path: str, content: Any) -> tuple[int, dict[str, str], Any]:
        self.calls.append(f"{method} {path.partition('?')[0].rpartition('/')[2]}")
        status, headers, does_work = self.plan.pop(0) if self.plan else (200, {}, True)
        if method == "POST" and path.endswith("/comments") and does_work:
            self.comments.append({"id": 1, "user": BOT, **content})
        return status, headers, self.comments if method == "GET" else {}


@pytest.fixture
def api() -> Iterator[tuple[Api, GitHub]]:
    found = Api()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            content = json.loads(self.rfile.read(size)) if size else None
            status, headers, body = found.answer(self.command, self.path, content)
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        do_GET = do_POST = do_PATCH = _reply  # noqa: N815 - names that Python expects

        def log_message(self, *_: Any) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    yield found, GitHub("o/r", "token-0", api=f"http://127.0.0.1:{server.server_port}")
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_an_outage_is_tried_again(api: tuple[Api, GitHub], waits: list[float], status: int) -> None:
    site, github = api
    site.plan = [(status, {}, False)] * 2
    github.publish_check("a" * 40, Check("neutral", "t", "s", ""))
    assert site.calls == ["POST check-runs"] * 3
    assert waits == list(WAITS)


def test_a_lasting_outage_ends_with_an_error(api: tuple[Api, GitHub], waits: list[float]) -> None:
    site, github = api
    site.plan = [(503, {}, False)] * 9
    with pytest.raises(GitHubError, match="GitHub answered 503 to GET /pulls/7"):
        github.pull_request(7)
    assert len(site.calls) == 1 + len(WAITS)


@pytest.mark.parametrize("status", [401, 403, 404, 422])
def test_a_clear_no_is_not_tried_again(
    api: tuple[Api, GitHub], waits: list[float], status: int
) -> None:
    site, github = api
    site.plan = [(status, {}, False)]
    with pytest.raises(GitHubError):
        github.pull_request(7)
    assert (len(site.calls), waits) == (1, [])


def test_the_wait_that_github_asks_for_is_kept(api: tuple[Api, GitHub], waits: list[float]) -> None:
    site, github = api
    site.plan = [(403, {"Retry-After": "20"}, False)]
    github.publish_comment(7, MARKER)
    assert waits == [20]

    site.plan = [(429, {"Retry-After": "3600"}, False)]
    with pytest.raises(GitHubError):  # not worth holding up the run
        github.pull_request(7)
    assert waits == [20]


def test_a_rate_limit_names_its_own_end() -> None:
    reset = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 30)}
    assert 25 < (asked_wait(reset) or 0) <= 30
    assert asked_wait({"retry-after": "Fri, 01 Jan 2027 00:00:00 GMT"}) is None


def test_a_comment_is_never_added_twice(api: tuple[Api, GitHub], waits: list[float]) -> None:
    """GitHub adds the comment, but its answer gets lost."""
    site, github = api
    site.plan = [(200, {}, True), (502, {}, True)]
    github.publish_comment(7, f"{MARKER} report")
    assert len(site.comments) == 1
    assert site.calls == ["GET comments", "POST comments", "GET comments", "PATCH 1"]


def test_an_unreachable_github(waits: list[float]) -> None:
    with pytest.raises(GitHubError, match="can't be reached"):
        GitHub("o/r", "token-0", api="http://127.0.0.1:9").pull_request(7)
    assert waits == list(WAITS)


def test_a_failed_fetch_is_tried_again(tmp_path: Path, waits: list[float]) -> None:
    github = GitHub("o/missing", "token-0", server=tmp_path.as_uri())
    with pytest.raises(GitHubError, match="git fetch failed"):
        github.fetch(tmp_path / "to", {"refs/heads/main": "refs/x"})
    assert waits == list(WAITS)


def test_the_ai_gets_one_more_try_within_the_same_budget(repo: Path, waits: list[float]) -> None:
    result, facts = analysed(repo, EDIT)
    assert facts
    good = Answer(good_answer(facts), "m", 10, 5, 0.01)

    def ask(*replies: Answer | ProviderError) -> tuple[Any, list[float]]:
        left = list(replies)
        budgets: list[float] = []

        class Host:
            def complete(self, instructions: str, message: str, budget_usd: float) -> Answer:
                budgets.append(budget_usd)
                reply = left.pop(0)
                if isinstance(reply, ProviderError):
                    raise reply
                return reply

        return explain(packed(result, facts), lambda: SETTINGS, lambda _: Host()), budgets

    outcome, budgets = ask(ProviderOutageError(), good)
    assert outcome.status == "explained"
    assert outcome.audit.attempts == 2
    assert sum(budgets) <= SETTINGS.run_limit_usd
    assert waits == [WAITS[0]]

    outcome, budgets = ask(ProviderOutageError(), ProviderOutageError(), good)
    assert (outcome.problem, len(budgets)) == (Problem.PROVIDER, 2)

    outcome, budgets = ask(ProviderError(), good)  # for example no credit, or a wrong key
    assert (outcome.problem, len(budgets)) == (Problem.PROVIDER, 1)

    outcome, budgets = ask(ProviderOutageError(wait=3600), good)
    assert (outcome.problem, len(budgets)) == (Problem.PROVIDER, 1)
