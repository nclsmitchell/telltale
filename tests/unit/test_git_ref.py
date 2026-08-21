import subprocess
from pathlib import Path

import pytest

from telltale.git_ref import GitError, checkout_ref

# toplevel/merge_base are now keel.git_ref's own (packages/keel/tests/unit/test_git_ref.py) —
# extracted alongside GitError itself, since telltale.git_ref re-exports it unchanged. Only
# checkout_ref (telltale-specific: full worktree materialization) has tests here.


def run_git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.email", "test@example.com")
    run_git(repo, "config", "user.name", "Test")
    return repo


def commit(repo: Path, filename: str, content: str, message: str) -> str:
    (repo / filename).write_text(content)
    run_git(repo, "add", filename)
    run_git(repo, "commit", "-q", "-m", message)
    return run_git(repo, "rev-parse", "HEAD")


def test_checkout_ref_materializes_the_files_at_that_ref(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    first = commit(repo, "app.py", "x = 1\n", "first")
    commit(repo, "app.py", "x = 2\n", "second")

    with checkout_ref(repo, first) as worktree:
        assert (worktree / "app.py").read_text() == "x = 1\n"

    # The current repo's own working tree is untouched — still has the second commit's content.
    assert (repo / "app.py").read_text() == "x = 2\n"


def test_checkout_ref_cleans_up_after_itself(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    first = commit(repo, "app.py", "x = 1\n", "first")

    with checkout_ref(repo, first) as worktree:
        worktree_path = worktree

    assert not worktree_path.exists()


def test_checkout_ref_raises_on_an_unknown_ref(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    commit(repo, "a.txt", "1", "base")

    with pytest.raises(GitError), checkout_ref(repo, "totally-not-a-real-ref"):
        pass


def test_checkout_ref_cleans_up_even_when_the_caller_raises(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    first = commit(repo, "app.py", "x = 1\n", "first")

    worktree_path = None
    with pytest.raises(ValueError, match="boom"), checkout_ref(repo, first) as worktree:
        worktree_path = worktree
        raise ValueError("boom")

    assert worktree_path is not None
    assert not worktree_path.exists()
