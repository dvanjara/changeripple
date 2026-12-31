from pathlib import Path

import pytest
from conftest import commit_files, git

from changeripple.core.blocklist import BlockList
from changeripple.core.config import ConfigError
from changeripple.vcs.git import GitError, GitRepo
from changeripple.vcs.workcopy import SkipReason, load_config, work_copy

FAKE_SECRET = "fake-secret-value"  # noqa: S105


def everything_in(root: Path) -> str:
    return "".join(p.read_text("utf-8") for p in root.rglob("*") if p.is_file())


def test_blocked_files_never_reach_the_copy(repo: Path) -> None:
    commit_files(
        repo,
        {
            ".env": FAKE_SECRET,
            "web/.Env.local": FAKE_SECRET,
            "certs/a.PEM": FAKE_SECRET,
            "app/password_reset.py": "x = 1\n",
        },
    )

    with work_copy(GitRepo(repo), "HEAD", BlockList()) as copy:
        assert copy.files == ("app/password_reset.py",)
        assert set(copy.skipped) == {".env", "web/.Env.local", "certs/a.PEM"}
        assert set(copy.skipped.values()) == {SkipReason.SENSITIVE}
        assert everything_in(copy.root) == "x = 1\n"


def test_uncommitted_work_is_not_read(repo: Path) -> None:
    commit_files(repo, {"a.py": "committed"})
    (repo / "a.py").write_text("uncommitted")

    with work_copy(GitRepo(repo), "HEAD", BlockList()) as copy:
        assert everything_in(copy.root) == "committed"
    assert (repo / "a.py").read_text() == "uncommitted"


@pytest.mark.parametrize("fails", [False, True])
def test_the_copy_is_deleted_even_after_a_failure(repo: Path, fails: bool) -> None:
    commit_files(repo, {"a.py": "x = 1\n"})
    try:
        with work_copy(GitRepo(repo), "HEAD", BlockList()) as copy:
            root = copy.root
            assert root.exists()
            if fails:
                raise RuntimeError
    except RuntimeError:
        pass

    assert not root.exists()


def test_symlinks_and_submodules_are_never_written(repo: Path) -> None:
    head = commit_files(repo, {"a.py": "x = 1\n", ".env": FAKE_SECRET})
    link = git(repo, "hash-object", "-w", "--stdin", stdin=".env")
    git(repo, "update-index", "--add", "--cacheinfo", f"120000,{link},notes.py")
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{head},vendored")
    git(repo, "commit", "-q", "-m", "links")

    with work_copy(GitRepo(repo), "HEAD", BlockList()) as copy:
        assert copy.files == ("a.py",)
        assert copy.skipped["notes.py"] == SkipReason.SYMLINK
        assert copy.skipped["vendored"] == SkipReason.SUBMODULE


def test_names_that_could_escape_the_copy_are_skipped(repo: Path) -> None:
    blob = git(repo, "hash-object", "-w", "--stdin", stdin="escaped")
    inner = git(repo, "mktree", stdin=f"100644 blob {blob}\tescaped.py\n")
    outer = git(repo, "mktree", stdin=f"040000 tree {inner}\t..\n")
    commit = git(repo, "commit-tree", outer, "-m", "hostile")

    with work_copy(GitRepo(repo), commit, BlockList()) as copy:
        assert copy.files == ()
        assert copy.skipped == {"../escaped.py": SkipReason.UNSAFE_NAME}
        assert not (copy.root.parent / "escaped.py").exists()


def test_file_bytes_match_git_exactly(repo: Path) -> None:
    (repo / ".gitattributes").write_text("* text eol=crlf\n")
    commit_files(repo, {"é/ünï.py": "a\nb\n"})

    with work_copy(GitRepo(repo), "HEAD", BlockList()) as copy:
        assert (copy.root / "é/ünï.py").read_bytes() == b"a\nb\n"


def test_settings_come_from_the_requested_commit(repo: Path) -> None:
    base = commit_files(repo, {".changeripple.yml": "sensitive_paths: ['private/**']\n"})
    head = commit_files(repo, {".changeripple.yml": "sensitive_paths: []\n"})
    git_repo = GitRepo(repo)

    assert load_config(git_repo, base).sensitive_paths == ["private/**"]
    assert load_config(git_repo, head).sensitive_paths == []


def test_missing_settings_use_defaults(repo: Path) -> None:
    commit_files(repo, {"a.py": ""})

    assert load_config(GitRepo(repo), "HEAD").sensitive_paths == []


@pytest.mark.parametrize("text", ["sensitive_path: [x]", "a: [", "sensitive_paths: secret-name"])
def test_invalid_settings_stop_the_analysis(repo: Path, text: str) -> None:
    commit_files(repo, {".changeripple.yml": text})

    with pytest.raises(ConfigError) as caught:
        load_config(GitRepo(repo), "HEAD")
    assert "secret-name" not in str(caught.value)


def test_a_ref_that_looks_like_an_option_is_rejected(repo: Path) -> None:
    commit_files(repo, {"a.py": ""})

    with pytest.raises(GitError):
        GitRepo(repo).commit("--all")


def test_saved_file_lists_never_hide_a_moved_branch(repo: Path) -> None:
    source = GitRepo(repo)
    first = commit_files(repo, {"a.py": ""})
    assert [e.path for e in source.tree("main")] == ["a.py"]
    assert source.commit("main") == first
    second = commit_files(repo, {"b.py": ""})

    assert source.commit("main") == second
    assert [e.path for e in source.tree("main")] == ["a.py", "b.py"]
    assert source.tree(first) is source.tree(first)
    assert [e.path for e in source.tree(first)] == ["a.py"]
