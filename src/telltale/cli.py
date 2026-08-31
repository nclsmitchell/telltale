import sys
from datetime import UTC, datetime
from pathlib import Path

import typer
from keel.gate import (
    GateFetchError,
    GateFileError,
    gate_identities,
    load_local_gate,
    maybe_fetch_gate,
    summarize,
)
from keel.render.triage_json import render_triage_json
from keel.report import ReportError, maybe_report
from keel.triage import TriageResult
from rich.console import Console

from telltale.brand import BRAND
from telltale.check import NoSpecFoundError, run_check_at_merge_base, run_check_full
from telltale.findings import compute_identity, to_findings
from telltale.git_ref import GitError
from telltale.models import Matrix
from telltale.regression import Regression, compute_regressions
from telltale.render.annotations import render_annotations
from telltale.render.json_renderer import render_json
from telltale.render.markdown import render_markdown
from telltale.render.sarif import render_sarif
from telltale.render.terminal import render_regressions, render_terminal
from telltale.triage import build_triage

_FORMATS = ("table", "markdown", "json", "sarif", "annotations", "triage-json")

app = typer.Typer(
    name="telltale",
    help=f"{BRAND} telltale — find routes with no telemetry before an incident finds them.",
)
error_console = Console(stderr=True)


@app.callback()
def _callback() -> None:
    """Keeps `check` addressable as `telltale check PATH` — without a callback, Typer collapses
    an app with a single command into a bare `telltale PATH` invocation instead."""


def _render(
    matrix: Matrix,
    regressions: tuple[Regression, ...],
    fmt: str,
    root: Path,
    no_color: bool,
    *,
    triage: TriageResult | None = None,
) -> str:
    if fmt == "table":
        output = render_terminal(matrix, no_color=no_color)
        if regressions:
            output += render_regressions(regressions, no_color=no_color)
        return output
    if fmt == "markdown":
        return render_markdown(matrix, regressions)
    if fmt == "json":
        # The suite-wide Finding envelope (keel.finding), identical to ebb's own --format json
        # — not a telltale-shaped coverage dump. That is what makes one hosted dashboard, one
        # digest and one baseline format possible across five products.
        return render_json(to_findings(matrix, regressions, root))
    if fmt == "sarif":
        import json

        return json.dumps(
            render_sarif(to_findings(matrix, regressions, root)), indent=2, sort_keys=True
        )
    if fmt == "annotations":
        return render_annotations(regressions, root)
    if fmt == "triage-json":
        assert triage is not None  # guaranteed by the fmt == "triage-json" caller-side guard
        return render_triage_json(triage)
    raise ValueError(f"unknown format: {fmt!r}")


@app.command()
def check(
    path: Path = typer.Argument(Path("."), help="Repository path to scan."),  # noqa: B008
    spec: Path | None = typer.Option(  # noqa: B008
        None,
        "--spec",
        help="Path to the OpenAPI document. Autodetected at the repo root if unset "
        "(openapi.yaml/yml/json, swagger.yaml/yml/json).",
    ),
    base: str | None = typer.Option(
        None,
        "--base",
        help="Git ref to compare against (e.g. origin/main). Exits 1 only if coverage "
        "regressed vs the merge base with this ref (DEC-04) — never an absolute threshold.",
    ),
    fmt: str = typer.Option(
        "table",
        "--format",
        help="Output format: table, markdown, json, sarif, annotations, or triage-json.",
    ),
    report: bool = typer.Option(
        False,
        "--report",
        help="Send this run's findings to the hub (FORETOP_TOKEN required). Off by default. "
        "Always prints the exact payload before sending — findings are metadata only, "
        "never your source.",
    ),
    gate: bool = typer.Option(
        False,
        "--gate",
        help="Fetch the org's baseline/suppressions from the hub (FORETOP_TOKEN required) and "
        "exclude matching regressions from the exit-1 decision. Off by default; a no-op "
        "unless --base is also given.",
    ),
    baseline_file: Path | None = typer.Option(  # noqa: B008
        None,
        "--baseline-file",
        help="Local, no-hosted-Hub equivalent of --gate's baseline half: a hand-editable YAML "
        "file (name + identities) excluding matching regressions from the exit-1 decision. "
        "Cannot be combined with --gate.",
    ),
    suppressions_file: Path | None = typer.Option(  # noqa: B008
        None,
        "--suppressions-file",
        help="Local, no-hosted-Hub equivalent of --gate's suppressions half: a hand-editable "
        "YAML list (identity/owner/reason/expiry) excluding matching regressions from the "
        "exit-1 decision. Cannot be combined with --gate.",
    ),
) -> None:
    """Compare an OpenAPI contract against the telemetry config a service actually ships
    (Prometheus alert rules, an OTel Collector config, Grafana dashboards), and report a
    route x signal coverage matrix, plus an error-mode breakdown for documented 4xx/5xx codes.
    """
    if fmt not in _FORMATS:
        error_console.print(f"Unknown --format {fmt!r}. Choose one of: {', '.join(_FORMATS)}.")
        raise typer.Exit(code=2)
    if gate and (baseline_file or suppressions_file):
        error_console.print(
            "--gate cannot be combined with --baseline-file or --suppressions-file."
        )
        raise typer.Exit(code=2)

    try:
        matrix, signal_set = run_check_full(path, spec_path=spec)
    except NoSpecFoundError as exc:
        error_console.print(str(exc))
        raise typer.Exit(code=2) from exc

    regressions: tuple[Regression, ...] = ()
    if base is not None:
        try:
            base_matrix = run_check_at_merge_base(path, base, spec_path=spec)
        except (NoSpecFoundError, GitError) as exc:
            error_console.print(str(exc))
            raise typer.Exit(code=2) from exc
        regressions = compute_regressions(base_matrix, matrix)

    # Computed lazily, shared between --format triage-json and --report — a plain check with
    # neither flag must never pay for it, and giving both at once must not compute it twice.
    triage = (
        build_triage(matrix, regressions, signal_set, path.resolve())
        if fmt == "triage-json" or report
        else None
    )
    no_color = not sys.stdout.isatty()
    output = _render(matrix, regressions, fmt, path.resolve(), no_color, triage=triage)
    if output:
        print(output)

    if report:
        try:
            findings = to_findings(matrix, regressions, path.resolve())
            maybe_report(
                enabled=True, product="telltale", path=path, findings=findings, triage=triage
            )
        except ReportError as exc:
            error_console.print(str(exc))
            raise typer.Exit(code=2) from exc

    candidates = {
        compute_identity(r.path_template, r.method.value, r.signal_type.value, r.error_mode)
        for r in regressions
    }
    # --gate/--baseline-file/--suppressions-file are all a no-op both when unset and when there
    # are no regressions to begin with — no network call in either case. Regressions map 1:1 to
    # a finding identity (_verdict_for returns BREAK iff regressed, no other branch does), so
    # identities are derived directly via compute_identity rather than materializing the full
    # to_findings() list.
    if (gate or baseline_file or suppressions_file) and candidates:
        try:
            gate_response = (
                maybe_fetch_gate(enabled=True)
                if gate
                else load_local_gate(
                    baseline_path=baseline_file, suppressions_path=suppressions_file
                )
            )
        except (GateFetchError, GateFileError) as exc:
            error_console.print(str(exc))
            raise typer.Exit(code=2) from exc
        assert gate_response is not None  # enabled=True always returns a GateResponse
        result = gate_identities(candidates, gate_response, today=datetime.now(UTC).date())
        print(summarize(result))
        candidates -= result.excluded
    if candidates:
        raise typer.Exit(code=1)
