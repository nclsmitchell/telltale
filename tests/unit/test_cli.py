import subprocess
from pathlib import Path

from typer.testing import CliRunner

from telltale.cli import app

runner = CliRunner()


def make_service(tmp_path: Path) -> Path:
    service = tmp_path / "service"
    service.mkdir()
    (service / "openapi.yaml").write_text(
        """
        paths:
          /healthz:
            get:
              responses: {"200": {}}
        """
    )
    return service


def test_check_autodetects_the_spec_and_exits_zero(tmp_path: Path) -> None:
    service = make_service(tmp_path)

    result = runner.invoke(app, ["check", str(service)])

    assert result.exit_code == 0
    assert "/healthz" in result.stdout
    assert "GET" in result.stdout


def test_check_accepts_an_explicit_spec_path(tmp_path: Path) -> None:
    service = tmp_path / "service"
    service.mkdir()
    custom = service / "my-api.yaml"
    custom.write_text('paths: {"/x": {"get": {"responses": {"200": {}}}}}')

    result = runner.invoke(app, ["check", str(service), "--spec", str(custom)])

    assert result.exit_code == 0
    assert "/x" in result.stdout


def test_check_exits_2_when_no_spec_is_found(tmp_path: Path) -> None:
    service = tmp_path / "empty-service"
    service.mkdir()

    result = runner.invoke(app, ["check", str(service)])

    assert result.exit_code == 2


def test_check_default_path_is_the_current_directory(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    service = make_service(tmp_path)
    monkeypatch.chdir(service)

    result = runner.invoke(app, ["check"])

    assert result.exit_code == 0
    assert "/healthz" in result.stdout


def run_git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def make_git_service(tmp_path: Path) -> tuple[Path, str]:
    """A real git repo with an alert covering /todos, one commit in. Returns (repo, its own
    branch name) so callers can branch off and mutate without hardcoding "main" vs "master"."""
    repo = tmp_path / "service"
    repo.mkdir()
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.email", "test@example.com")
    run_git(repo, "config", "user.name", "Test")
    (repo / "openapi.yaml").write_text(
        """
        paths:
          /todos:
            get:
              responses: {"200": {}}
        """
    )
    (repo / "rules.yaml").write_text(
        """
        groups:
          - name: todos
            rules:
              - alert: TodosDown
                expr: up{route="/todos"} == 0
        """
    )
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "base: has an alert")
    base_branch = run_git(repo, "branch", "--show-current")
    return repo, base_branch


def test_check_with_base_exits_1_on_a_real_regression(tmp_path: Path) -> None:
    repo, base_branch = make_git_service(tmp_path)
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "rules.yaml").write_text("groups: []\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "feature: removed the alert")

    result = runner.invoke(app, ["check", str(repo), "--base", base_branch])

    assert result.exit_code == 1
    assert "regression" in result.stdout.lower()


def test_check_with_base_exits_0_when_nothing_regressed(tmp_path: Path) -> None:
    repo, base_branch = make_git_service(tmp_path)
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "README.md").write_text("unrelated change\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "feature: unrelated")

    result = runner.invoke(app, ["check", str(repo), "--base", base_branch])

    assert result.exit_code == 0


def test_check_with_base_exits_2_on_an_unknown_ref(tmp_path: Path) -> None:
    repo, _base_branch = make_git_service(tmp_path)

    result = runner.invoke(app, ["check", str(repo), "--base", "totally-not-a-real-ref"])

    assert result.exit_code == 2


def test_check_rejects_an_unknown_format(tmp_path: Path) -> None:
    service = make_service(tmp_path)

    result = runner.invoke(app, ["check", str(service), "--format", "yaml"])

    assert result.exit_code == 2


def test_check_format_markdown_renders_a_table(tmp_path: Path) -> None:
    service = make_service(tmp_path)

    result = runner.invoke(app, ["check", str(service), "--format", "markdown"])

    assert result.exit_code == 0
    assert "### telltale coverage" in result.stdout
    assert "`/healthz`" in result.stdout


def test_check_format_markdown_includes_regressions_when_base_is_given(tmp_path: Path) -> None:
    repo, base_branch = make_git_service(tmp_path)
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "rules.yaml").write_text("groups: []\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "feature: removed the alert")

    result = runner.invoke(app, ["check", str(repo), "--base", base_branch, "--format", "markdown"])

    assert result.exit_code == 1
    assert "### Regressions vs merge base" in result.stdout


def test_check_format_annotations_is_empty_without_base(tmp_path: Path) -> None:
    service = make_service(tmp_path)

    result = runner.invoke(app, ["check", str(service), "--format", "annotations"])

    assert result.exit_code == 0
    assert result.stdout == ""


def test_check_format_annotations_emits_a_workflow_command_on_regression(tmp_path: Path) -> None:
    repo, base_branch = make_git_service(tmp_path)
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "rules.yaml").write_text("groups: []\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "feature: removed the alert")

    result = runner.invoke(
        app, ["check", str(repo), "--base", base_branch, "--format", "annotations"]
    )

    assert result.exit_code == 1
    assert "::error file=openapi.yaml" in result.stdout
