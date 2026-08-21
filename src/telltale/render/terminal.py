from collections import defaultdict
from io import StringIO

from rich.console import Console
from rich.table import Table

from telltale.models import CoverageCell, CoverageStatus, Matrix, Route, SignalType
from telltale.regression import Regression

_STATUS_STYLE = {
    CoverageStatus.PRESENT: "green",
    CoverageStatus.ABSENT: "red",
    CoverageStatus.AMBIGUOUS: "yellow",
}


def _status_cell(status: CoverageStatus, no_color: bool) -> str:
    style = _STATUS_STYLE[status]
    return status.value if no_color else f"[{style}]{status.value}[/{style}]"


def render_terminal(matrix: Matrix, *, no_color: bool = False) -> str:
    """Two tables: route-level coverage (one row per route — Session 9), then, only if any
    route documents a 4xx/5xx response code, error-mode coverage (one row per route x
    documented code — DEC-03, Session 12, "the actual differentiator"). Kept as two tables
    rather than one, since `error_mode=None` (route-level) and `error_mode="404"` (that
    specific documented failure) are different questions with different granularity — merging
    them into one table's rows would make it unclear which question a given row answers.

    `no_color`/`force_terminal` follow the same pattern ebb's terminal renderer settled on
    (apps/ebb/src/ebb/render/terminal.py): a Console writing into an internal StringIO is never
    itself a real tty, so Rich's own terminal autodetection can't be trusted — the caller's
    real isatty() decision is passed in explicitly and force_terminal makes it authoritative
    either way.
    """
    route_level = [c for c in matrix.cells if c.error_mode is None]
    error_mode = [c for c in matrix.cells if c.error_mode is not None]

    buffer = StringIO()
    console = Console(
        file=buffer,
        width=120,
        no_color=no_color,
        highlight=not no_color,
        force_terminal=not no_color,
    )
    console.print(_route_level_table(route_level, no_color))
    if error_mode:
        console.print(_error_mode_table(error_mode, no_color))
    console.print(_summary_line(matrix, len({c.route for c in route_level})))
    return buffer.getvalue()


def _route_level_table(cells: list[CoverageCell], no_color: bool) -> Table:
    table = Table(title="telltale coverage")
    table.add_column("Method")
    table.add_column("Route")
    for signal_type in SignalType:
        table.add_column(signal_type.value.upper())

    by_route: dict[Route, dict[SignalType, CoverageCell]] = defaultdict(dict)
    for cell in cells:
        by_route[cell.route][cell.signal_type] = cell

    for route, cells_by_type in by_route.items():
        row = [route.method.value.upper(), route.path_template]
        row += [_status_cell(cells_by_type[st].status, no_color) for st in SignalType]
        table.add_row(*row)
    return table


def _error_mode_table(cells: list[CoverageCell], no_color: bool) -> Table:
    table = Table(title="telltale coverage — error modes")
    table.add_column("Method")
    table.add_column("Route")
    table.add_column("Code")
    for signal_type in SignalType:
        table.add_column(signal_type.value.upper())

    by_key: dict[tuple[Route, str], dict[SignalType, CoverageCell]] = defaultdict(dict)
    for cell in cells:
        assert cell.error_mode is not None
        by_key[(cell.route, cell.error_mode)][cell.signal_type] = cell

    for (route, error_mode), cells_by_type in by_key.items():
        row = [route.method.value.upper(), route.path_template, error_mode]
        row += [_status_cell(cells_by_type[st].status, no_color) for st in SignalType]
        table.add_row(*row)
    return table


def render_regressions(regressions: tuple[Regression, ...], *, no_color: bool = False) -> str:
    """One row per cell that was PRESENT at the merge base and isn't now — DEC-04's actual CI
    failure mode ("fail on regression... vs the merge base," never an absolute threshold).
    Only called by the CLI when --base is given and at least one regression exists."""
    table = Table(title="telltale — regressions vs merge base")
    table.add_column("Method")
    table.add_column("Route")
    table.add_column("Signal")
    table.add_column("Error mode")
    table.add_column("Before → After")

    for regression in regressions:
        before_after = f"{regression.before.value} → {regression.after.value}"
        table.add_row(
            regression.method.value.upper(),
            regression.path_template,
            regression.signal_type.value.upper(),
            regression.error_mode or "—",
            before_after if no_color else f"[red]{before_after}[/red]",
        )

    buffer = StringIO()
    console = Console(
        file=buffer,
        width=120,
        no_color=no_color,
        highlight=not no_color,
        force_terminal=not no_color,
    )
    console.print(table)
    console.print(f"{len(regressions)} regression(s) vs merge base")
    return buffer.getvalue()


def _summary_line(matrix: Matrix, route_count: int) -> str:
    present = sum(1 for c in matrix.cells if c.status == CoverageStatus.PRESENT)
    absent = sum(1 for c in matrix.cells if c.status == CoverageStatus.ABSENT)
    ambiguous = sum(1 for c in matrix.cells if c.status == CoverageStatus.AMBIGUOUS)

    decided = present + absent
    coverage = "no data" if decided == 0 else f"{100 * present / decided:.0f}%"

    return (
        f"{route_count} route(s), {coverage} coverage across route-level and error-mode cells "
        f"({present} present, {absent} absent, {ambiguous} ambiguous)"
    )
