import sys
from pathlib import Path

import typer
from rich.console import Console

from telltale.brand import BRAND
from telltale.check import NoSpecFoundError, run_check, run_check_at_merge_base
from telltale.git_ref import GitError
from telltale.models import Matrix
from telltale.regression import Regression, compute_regressions
from telltale.render.annotations import render_annotations
from telltale.render.markdown import render_markdown
from telltale.render.terminal import render_regressions, render_terminal

_FORMATS = ("table", "markdown", "annotations")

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
    matrix: Matrix, regressions: tuple[Regression, ...], fmt: str, root: Path, no_color: bool
) -> str:
    if fmt == "table":
        output = render_terminal(matrix, no_color=no_color)
        if regressions:
            output += render_regressions(regressions, no_color=no_color)
        return output
    if fmt == "markdown":
        return render_markdown(matrix, regressions)
    if fmt == "annotations":
        return render_annotations(regressions, root)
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
        "table", "--format", help="Output format: table, markdown, or annotations."
    ),
) -> None:
    """Compare an OpenAPI contract against the telemetry config a service actually ships
    (Prometheus alert rules, an OTel Collector config, Grafana dashboards), and report a
    route x signal coverage matrix, plus an error-mode breakdown for documented 4xx/5xx codes.
    """
    if fmt not in _FORMATS:
        error_console.print(f"Unknown --format {fmt!r}. Choose one of: {', '.join(_FORMATS)}.")
        raise typer.Exit(code=2)

    try:
        matrix = run_check(path, spec_path=spec)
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

    no_color = not sys.stdout.isatty()
    output = _render(matrix, regressions, fmt, path.resolve(), no_color)
    if output:
        print(output)

    if regressions:
        raise typer.Exit(code=1)
