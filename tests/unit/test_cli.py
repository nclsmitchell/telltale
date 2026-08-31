import subprocess
from pathlib import Path

import pytest
from keel.report import ReportError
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


def test_check_format_sarif_is_valid_json_with_the_telltale_driver_name(tmp_path: Path) -> None:
    import json

    service = make_service(tmp_path)

    result = runner.invoke(app, ["check", str(service), "--format", "sarif"])

    assert result.exit_code == 0
    log = json.loads(result.stdout)
    assert log["runs"][0]["tool"]["driver"]["name"] == "telltale"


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


def test_report_defaults_to_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = make_service(tmp_path)
    calls = []
    monkeypatch.setattr("telltale.cli.maybe_report", lambda **kwargs: calls.append(kwargs))

    result = runner.invoke(app, ["check", str(service)])

    assert result.exit_code == 0
    assert calls == []


def test_report_flag_calls_maybe_report_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = make_service(tmp_path)
    calls = []
    monkeypatch.setattr("telltale.cli.maybe_report", lambda **kwargs: calls.append(kwargs))

    result = runner.invoke(app, ["check", str(service), "--report"])

    assert result.exit_code == 0
    assert calls[0]["enabled"] is True
    assert calls[0]["product"] == "telltale"


def test_report_alone_attaches_a_real_triage_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = make_service(tmp_path)
    calls = []
    monkeypatch.setattr("telltale.cli.maybe_report", lambda **kwargs: calls.append(kwargs))

    result = runner.invoke(app, ["check", str(service), "--report"])

    assert result.exit_code == 0
    assert calls[0]["triage"] is not None


def test_report_and_triage_json_format_together_compute_triage_exactly_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import telltale.cli as telltale_cli

    service = make_service(tmp_path)
    calls = []
    monkeypatch.setattr("telltale.cli.maybe_report", lambda **kwargs: calls.append(kwargs))
    real_build_triage = telltale_cli.build_triage
    call_count = {"n": 0}

    def spy(*args: object, **kwargs: object) -> object:
        call_count["n"] += 1
        return real_build_triage(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("telltale.cli.build_triage", spy)

    result = runner.invoke(app, ["check", str(service), "--format", "triage-json", "--report"])

    assert result.exit_code == 0
    assert call_count["n"] == 1
    assert calls[0]["triage"] is not None


def test_plain_check_never_computes_triage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = make_service(tmp_path)

    def fail_if_called(*args: object, **kwargs: object) -> object:
        raise AssertionError("build_triage should not be called for a plain --format table check")

    monkeypatch.setattr("telltale.cli.build_triage", fail_if_called)

    result = runner.invoke(app, ["check", str(service)])

    assert result.exit_code == 0


def test_gate_defaults_to_off_and_makes_no_network_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, base_branch = make_git_service(tmp_path)
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "rules.yaml").write_text("groups: []\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "feature: removed the alert")

    def fail_if_called(**kwargs: object) -> object:
        raise AssertionError("maybe_fetch_gate should not be called when --gate is absent")

    monkeypatch.setattr("telltale.cli.maybe_fetch_gate", fail_if_called)

    result = runner.invoke(app, ["check", str(repo), "--base", base_branch])

    assert result.exit_code == 1


def test_gate_without_base_is_a_noop_and_makes_no_network_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = make_service(tmp_path)

    def fail_if_called(**kwargs: object) -> object:
        raise AssertionError("maybe_fetch_gate should not be called without --base")

    monkeypatch.setattr("telltale.cli.maybe_fetch_gate", fail_if_called)

    result = runner.invoke(app, ["check", str(service), "--gate"])

    assert result.exit_code == 0


def test_gate_excludes_a_baselined_regression_from_the_exit_decision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from keel.gate import Baseline, GateResponse

    from telltale.findings import compute_identity
    from telltale.models import HttpMethod, SignalType

    repo, base_branch = make_git_service(tmp_path)
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "rules.yaml").write_text("groups: []\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "feature: removed the alert")
    identity = compute_identity("/todos", HttpMethod.GET.value, SignalType.ALERT.value, None)
    monkeypatch.setattr(
        "telltale.cli.maybe_fetch_gate",
        lambda **kwargs: GateResponse(baseline=Baseline(name="main", identities=[identity])),
    )

    result = runner.invoke(app, ["check", str(repo), "--base", base_branch, "--gate"])

    assert result.exit_code == 0
    assert "gate: 1 finding(s) excluded (1 baselined)" in result.stdout


def test_gate_fetch_error_exits_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from keel.gate import GateFetchError

    repo, base_branch = make_git_service(tmp_path)
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "rules.yaml").write_text("groups: []\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "feature: removed the alert")

    def raise_gate_error(**kwargs: object) -> None:
        raise GateFetchError("FORETOP_TOKEN is not set")

    monkeypatch.setattr("telltale.cli.maybe_fetch_gate", raise_gate_error)

    result = runner.invoke(app, ["check", str(repo), "--base", base_branch, "--gate"])

    assert result.exit_code == 2


def test_gate_and_baseline_file_together_exits_2(tmp_path: Path) -> None:
    repo, base_branch = make_git_service(tmp_path)
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "rules.yaml").write_text("groups: []\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "feature: removed the alert")
    baseline_path = tmp_path / "baseline.yaml"
    baseline_path.write_text("name: main\nidentities: []\n")

    result = runner.invoke(
        app,
        [
            "check",
            str(repo),
            "--base",
            base_branch,
            "--gate",
            "--baseline-file",
            str(baseline_path),
        ],
    )

    assert result.exit_code == 2


def test_baseline_file_excludes_a_baselined_regression_without_foretop_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from telltale.findings import compute_identity
    from telltale.models import HttpMethod, SignalType

    monkeypatch.delenv("FORETOP_TOKEN", raising=False)
    repo, base_branch = make_git_service(tmp_path)
    run_git(repo, "checkout", "-q", "-b", "feature")
    (repo / "rules.yaml").write_text("groups: []\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "feature: removed the alert")
    identity = compute_identity("/todos", HttpMethod.GET.value, SignalType.ALERT.value, None)
    baseline_path = tmp_path / "baseline.yaml"
    baseline_path.write_text(f"name: main\nidentities: [{identity}]\n")

    result = runner.invoke(
        app,
        ["check", str(repo), "--base", base_branch, "--baseline-file", str(baseline_path)],
    )

    assert result.exit_code == 0
    assert "gate: 1 finding(s) excluded (1 baselined)" in result.stdout


def test_report_error_exits_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = make_service(tmp_path)

    def raise_report_error(**kwargs: object) -> None:
        raise ReportError("FORETOP_TOKEN is not set")

    monkeypatch.setattr("telltale.cli.maybe_report", raise_report_error)

    result = runner.invoke(app, ["check", str(service), "--report"])

    assert result.exit_code == 2
