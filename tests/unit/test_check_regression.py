import subprocess
from pathlib import Path

from telltale.check import run_check, run_check_at_merge_base
from telltale.models import CoverageStatus, HttpMethod, SignalType
from telltale.regression import compute_regressions

OPENAPI = """
openapi: 3.1.0
paths:
  /todos:
    get:
      operationId: listTodos
      responses:
        "200":
          description: ok
"""

RULES_WITH_ALERT = """
groups:
  - name: todos
    rules:
      - alert: TodosDown
        expr: up{route="/todos"} == 0
"""

RULES_WITHOUT_ALERT = """
groups:
  - name: todos
    rules: []
"""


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


def commit_all(repo: Path, message: str) -> str:
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", message)
    return run_git(repo, "rev-parse", "HEAD")


def test_run_check_at_merge_base_reflects_the_old_state_not_head(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    (repo / "openapi.yaml").write_text(OPENAPI)
    (repo / "rules.yaml").write_text(RULES_WITH_ALERT)
    commit_all(repo, "base: has an alert")

    base_branch = run_git(repo, "branch", "--show-current")
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "rules.yaml").write_text(RULES_WITHOUT_ALERT)
    commit_all(repo, "feature: someone removed the alert")

    base_matrix = run_check_at_merge_base(repo, base_branch)
    head_matrix = run_check(repo)

    base_cell = next(
        c
        for c in base_matrix.cells
        if c.route.path_template == "/todos" and c.signal_type == SignalType.ALERT
    )
    head_cell = next(
        c
        for c in head_matrix.cells
        if c.route.path_template == "/todos" and c.signal_type == SignalType.ALERT
    )
    assert base_cell.status == CoverageStatus.PRESENT
    assert head_cell.status == CoverageStatus.ABSENT

    # And the repo's own actual working tree was never touched by computing the base matrix.
    assert (repo / "rules.yaml").read_text() == RULES_WITHOUT_ALERT


def test_end_to_end_regression_detection_across_a_real_merge_base(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    (repo / "openapi.yaml").write_text(OPENAPI)
    (repo / "rules.yaml").write_text(RULES_WITH_ALERT)
    commit_all(repo, "base: has an alert")

    base_branch = run_git(repo, "branch", "--show-current")
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "rules.yaml").write_text(RULES_WITHOUT_ALERT)
    commit_all(repo, "feature: someone removed the alert")

    before = run_check_at_merge_base(repo, base_branch)
    after = run_check(repo)

    regressions = compute_regressions(before, after)

    assert len(regressions) == 1
    assert regressions[0].path_template == "/todos"
    assert regressions[0].method == HttpMethod.GET
    assert regressions[0].signal_type == SignalType.ALERT


def test_run_check_at_merge_base_works_when_root_is_a_subdirectory_of_a_larger_repo(
    tmp_path: Path,
) -> None:
    # `git worktree add` always materializes the *whole* repo, never a subtree — this is the
    # case that broke an earlier version of run_check_at_merge_base, which scanned the
    # worktree's own root regardless of where the caller's `root` actually was. Every other
    # test in this file has `root` equal to the repo's toplevel, which happened to hide this.
    repo = tmp_path / "monorepo"
    repo.mkdir()
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.email", "test@example.com")
    run_git(repo, "config", "user.name", "Test")
    (repo / "unrelated-app").mkdir()
    (repo / "unrelated-app" / "README.md").write_text("not telltale's concern\n")
    service = repo / "apps" / "telltale-service"
    service.mkdir(parents=True)
    (service / "openapi.yaml").write_text(OPENAPI)
    (service / "rules.yaml").write_text(RULES_WITH_ALERT)
    commit_all(repo, "base: has an alert, nested two directories deep")

    base_branch = run_git(repo, "branch", "--show-current")
    run_git(repo, "checkout", "-q", "-b", "feature")
    (service / "rules.yaml").write_text(RULES_WITHOUT_ALERT)
    commit_all(repo, "feature: removed the alert")

    before = run_check_at_merge_base(service, base_branch)
    after = run_check(service)

    regressions = compute_regressions(before, after)

    assert len(regressions) == 1
    assert regressions[0].path_template == "/todos"
