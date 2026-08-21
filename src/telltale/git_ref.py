import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from keel.git_ref import GitError, merge_base, toplevel

__all__ = ["GitError", "checkout_ref", "merge_base", "toplevel"]


@contextmanager
def checkout_ref(repo_root: Path, ref: str) -> Iterator[Path]:
    """Materializes `ref` into a real, temporary git worktree — not a bare `git show`/tarball
    extraction, so telltale's own gitignore-aware walker sees exactly what a normal checkout
    would, same as any other run. `--detach` avoids "branch already checked out" failures when
    `ref` happens to name a branch that's checked out elsewhere (the merge-base commit itself
    is always safe to pass here, since it's a bare SHA, but this stays correct for any ref).
    Always cleaned up, even on error — the worktree lives inside its own TemporaryDirectory, so
    the outer cleanup succeeds even if `git worktree remove` itself fails.

    Telltale-specific (unlike `toplevel`/`merge_base`, this stays local rather than moving to
    `keel.git_ref`): telltale needs the whole tree re-parsed at the old ref, since it has no
    single lockfile-shaped artifact to diff the way charter's `charter.lock` gives it.
    """
    with tempfile.TemporaryDirectory(prefix="telltale-worktree-") as tmp:
        worktree_path = Path(tmp) / "worktree"
        result = subprocess.run(
            ["git", "worktree", "add", "--detach", str(worktree_path), ref],
            cwd=repo_root,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise GitError(f"git worktree add {ref!r} failed: {result.stderr.strip()}")
        try:
            yield worktree_path
        finally:
            subprocess.run(
                ["git", "worktree", "remove", "--force", str(worktree_path)],
                cwd=repo_root,
                capture_output=True,
                text=True,
            )
