import gzip
import json
import re
from pathlib import Path
from typing import Any

import pytest
from conftest import commit_files, git
from test_analysis import BASE

from changeripple import analysis as analysis_module
from changeripple.action import steps
from changeripple.analysis import analyze, find_graph_key, index_commit
from changeripple.core.model import AnalysisStatus
from changeripple.core.result import ResultError, read_result
from changeripple.report.pull_request import comment
from changeripple.store.graphs import GraphStore
from changeripple.vcs.git import GitRepo
from changeripple.vcs.github import GitHub, GitHubError

EDIT: dict[str, str | None] = {"app/pricing.py": "def discount(p):\n    return 0\n"}


class Server(GitHub):
    """GitHub, with git served from a folder and the API answered from a list."""

    def __init__(self, folder: Path, pulls: list[dict[str, Any]]) -> None:
        super().__init__("owner/shop", "token-0", server=folder.as_uri())
        self.pulls = pulls

    def _get(self, path: str, **query: str) -> Any:
        if path == "/pulls":
            return self.pulls
        return next(p for p in self.pulls if path == f"/pulls/{p['number']}")


def pull(head: str, number: int = 7, **changes: Any) -> dict[str, Any]:
    return {
        "number": number, "state": "open", "draft": False, "base": {"ref": "main"},
        "head": {"sha": head, "repo": {"id": 5}}, **changes,
    }  # fmt: skip


def triggered(head: str, **changes: Any) -> dict[str, Any]:
    source = {"id": 5, "owner": {"login": "someone"}}
    run = {"event": "pull_request", "head_sha": head, "head_branch": "feature"}
    return {"workflow_run": {**run, "head_repository": source, **changes}}


@pytest.fixture
def served(tmp_path: Path) -> tuple[Path, str]:
    """A repository with pull request 7, and the commit at its head."""
    path = tmp_path / "server" / "owner" / "shop.git"
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    commit_files(path, BASE)
    git(path, "checkout", "-q", "-b", "feature")
    head = commit_files(path, EDIT)
    git(path, "update-ref", "refs/pull/7/head", head)
    git(path, "checkout", "-q", "main")
    git(path, "branch", "-q", "-D", "feature")  # as for a fork: only the pull ref remains
    return path, head


def go(to: Path, name: str, event: dict[str, Any], github: GitHub) -> steps.Target:
    target = steps.fetch(name, event, "owner/shop", github, to)
    steps.write_target(to, target, to / "outputs")
    return target


def test_a_fork_pull_request_gives_the_same_result_as_the_command_line(
    served: tuple[Path, str], tmp_path: Path
) -> None:
    path, head = served
    github = Server(tmp_path / "server", [pull(head)])

    target = go(tmp_path / "run", "workflow_run", triggered(head), github)
    log = steps.run(tmp_path / "run")
    result = read_result(tmp_path / "run" / "result.json")

    assert (target.mode, target.number) == ("analyse", 7)
    assert "a new graph" in log
    assert (
        f"mode=analyse\nkey={target.key}\nai=false\n" == (tmp_path / "run" / "outputs").read_text()
    )
    assert result.analysis == analyze(GitRepo(path), "main", head)
    assert [t.id for t in result.analysis.tests] == ["tests/test_cart.py#test_total:test"]


def summary(folder: Path) -> str:
    return (folder / steps.SUMMARY).read_text("utf-8")


def test_a_push_saves_a_graph_that_pull_requests_reuse(
    served: tuple[Path, str], tmp_path: Path
) -> None:
    _, head = served
    github = Server(tmp_path / "server", [pull(head)])
    pushed = go(tmp_path / "push", "push", {"ref": "refs/heads/main"}, github)
    steps.run(tmp_path / "push")

    without = tmp_path / "without"
    go(without, "workflow_dispatch", {"inputs": {"number": "7"}}, github)
    steps.run(without)
    using = tmp_path / "using"
    target = go(using, "workflow_dispatch", {"inputs": {"number": "7"}}, github)
    (tmp_path / "push" / "graphs").rename(using / "graphs")
    log = steps.run(using)

    assert (pushed.mode, target.key) == ("index", pushed.key)
    assert "a saved graph" in log
    assert (using / "result.json").read_bytes() == (without / "result.json").read_bytes()
    assert "| Graph of the base commit | from the cache |" in summary(using)
    assert "| Graph of the base commit | not in the cache |" in summary(without)
    assert re.search(
        r"\| Nodes, edges \| \d+, \d+ \|\n\| Time \| \d+\.\d s \|", summary(tmp_path / "push")
    )
    for private in ("discount", "pricing", "app/", "token-0"):
        assert private not in summary(using) + summary(tmp_path / "push")


@pytest.mark.parametrize(
    ("pulls", "event"),
    [
        ([], {}),
        ([{"head": {"sha": "0" * 40, "repo": {"id": 5}}}], {}),
        ([{"head": {"repo": {"id": 6}}}], {}),
        ([{"head": {"repo": None}}], {}),
        ([{"draft": True}], {}),
        ([{}], {"event": "push"}),
        ([{}], {"head_repository": None}),
    ],
    ids=["none", "stale", "other fork", "deleted fork", "draft", "not a pull", "no source"],
)
def test_events_that_are_skipped(
    served: tuple[Path, str], tmp_path: Path, pulls: list[dict[str, Any]], event: dict[str, Any]
) -> None:
    _, head = served
    listed = []
    for changes in pulls:
        data = pull(head)
        data["head"] = {**data["head"], **changes.pop("head", {})}
        listed.append({**data, **changes})

    target = go(tmp_path / "r", "workflow_run", triggered(head, **event), Server(tmp_path, listed))

    assert target.mode == "skip"
    assert target.reason
    assert steps.run(tmp_path / "r").startswith("Skipped")
    assert not (tmp_path / "r" / "result.json").exists()


def test_a_commit_that_arrives_during_the_fetch_is_not_analysed(
    served: tuple[Path, str], tmp_path: Path
) -> None:
    old = "1" * 40  # what the API said just before the author pushed again
    github = Server(tmp_path / "server", [pull(old)])

    assert go(tmp_path / "r", "workflow_run", triggered(old), github).mode == "skip"


@pytest.mark.parametrize("number", ["", "0", "-1", "7; id", "x", "٣"])
def test_a_manual_run_needs_a_real_number(tmp_path: Path, number: str) -> None:
    with pytest.raises(steps.ActionError):
        go(tmp_path, "workflow_dispatch", {"inputs": {"number": number}}, Server(tmp_path, []))


def test_the_token_is_never_written_or_shown(served: tuple[Path, str], tmp_path: Path) -> None:
    _, head = served
    go(tmp_path / "r", "workflow_run", triggered(head), Server(tmp_path / "server", [pull(head)]))
    encoded = "eC1hY2Nlc3MtdG9rZW46dG9rZW4tMA=="

    for file in (tmp_path / "r").rglob("*"):
        if file.is_file():
            content = file.read_bytes()
            assert b"token-0" not in content
            assert encoded.encode() not in content
    with pytest.raises(GitHubError) as error:
        Server(tmp_path / "missing", []).fetch(tmp_path / "x", {"refs/heads/main": "refs/a"})
    assert "token-0" not in str(error.value)


def test_a_damaged_or_swapped_graph_is_built_again(repo: Path, tmp_path: Path) -> None:
    commit_files(repo, BASE)
    first = GitRepo(repo).commit("main")
    store = GraphStore(tmp_path / "graphs")
    expected = index_commit(GitRepo(repo), first, store)
    [file] = (tmp_path / "graphs").iterdir()
    good = file.read_bytes()
    other = json.loads(gzip.decompress(good)) | {"key": "0" * 64}

    for bad in (b"", b"not gzip", good[:-20], gzip.compress(b"{}"),
                gzip.compress(json.dumps(other).encode())):  # fmt: skip
        file.write_bytes(bad)
        assert index_commit(GitRepo(repo), first, store) == expected
        assert file.read_bytes() == good


def test_the_key_changes_with_everything_that_changes_a_graph(repo: Path) -> None:
    def key(files: dict[str, str | None]) -> str:
        commit = commit_files(repo, files)
        return find_graph_key(GitRepo(repo), commit, commit)

    keys = [key(BASE), key({".changeripple.yml": "ignore: ['app/**']"}), key({"a.py": ""})]
    again = GitRepo(repo).commit("HEAD")

    assert len(set(keys)) == 3
    assert find_graph_key(GitRepo(repo), again, again) == keys[2]


def test_saved_graphs_leave_out_copies_of_secrets(repo: Path, tmp_path: Path) -> None:
    text = "def fake_secret_function(): ...\n"
    commit_files(repo, {**BASE, ".env": text, "copy.py": text})

    index_commit(GitRepo(repo), "main", GraphStore(tmp_path / "graphs"))
    [file] = (tmp_path / "graphs").iterdir()

    assert b"fake_secret_function" not in gzip.decompress(file.read_bytes())


def test_a_secret_renamed_in_the_pull_request_is_not_found_in_a_saved_graph(
    repo: Path, tmp_path: Path
) -> None:
    text = "def fake_secret_function(): ...\n" * 5
    store = GraphStore(tmp_path / "graphs")
    commit_files(repo, {**BASE, "settings.py": text})
    index_commit(GitRepo(repo), "main", store)
    git(repo, "checkout", "-q", "-b", "feature")
    commit_files(repo, {**EDIT, "settings.py": None, ".env": text})

    result = analyze(GitRepo(repo), "main", "feature", graphs=store)

    assert "fake_secret_function" not in result.model_dump_json()
    assert result == analyze(GitRepo(repo), "main", "feature")


def test_results_are_read_as_untrusted_input(tmp_path: Path, served: tuple[Path, str]) -> None:
    _, head = served
    go(tmp_path / "r", "workflow_run", triggered(head), Server(tmp_path / "server", [pull(head)]))
    steps.run(tmp_path / "r")
    good = json.loads((tmp_path / "r" / "result.json").read_text("utf-8"))
    file = tmp_path / "bad.json"

    bad: list[dict[str, Any]] = [
        {"number": 0}, {"head": "main"}, {"head": "0" * 40}, {"extra": 1},
        {"repository": "a/b/../c"}, {"schema_version": 2}, {"analysis": {}},
    ]  # fmt: skip
    for change in bad:
        file.write_text(json.dumps(good | change), "utf-8")
        with pytest.raises(ResultError):
            read_result(file)


@pytest.mark.parametrize("limit", ["MAX_CODE_MB", "MAX_FILES", "MAX_MB"])
def test_a_repository_that_is_too_large_says_so_at_once(
    served: tuple[Path, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    _, head = served
    github = Server(tmp_path / "server", [pull(head)])
    go(tmp_path / "push", "push", {"ref": "refs/heads/main"}, github)
    go(tmp_path / "run", "workflow_dispatch", {"inputs": {"number": "7"}}, github)
    monkeypatch.setattr(analysis_module, limit, 0)
    monkeypatch.setattr(analysis_module, "snapshot", None)  # nothing may be indexed

    assert steps.run(tmp_path / "push").startswith("Not indexed: the repository has more than 0")
    assert "| Result | none: the repository has more than 0" in summary(tmp_path / "push")
    steps.run(tmp_path / "run")
    result = read_result(tmp_path / "run" / "result.json").analysis
    assert result.status is AnalysisStatus.NOT_ASSESSED
    assert result.risk is None
    assert {s.reason.split("0")[0] for s in result.not_assessed} == {
        "the repository has more than "
    }
    text = comment(result)
    assert "This doesn't mean low risk" in text
    assert "the repository has more than 0" in text
