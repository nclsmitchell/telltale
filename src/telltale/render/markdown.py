from collections import defaultdict

from keel.render.markdown import divider, escape_cell, row

from telltale.models import CoverageCell, CoverageStatus, Matrix, Route, SignalType
from telltale.regression import Regression


def render_markdown(matrix: Matrix, regressions: tuple[Regression, ...] = ()) -> str:
    """For PR comments (mirrors apps/ebb/src/ebb/render/markdown.py — same job, this app's own
    domain model). The upsert-by-marker logic that avoids posting a second comment on every
    push lives in the composite action (apps/telltale/action.yml) — this only produces the
    content. `regressions` is empty whenever the caller didn't pass --base; the regressions
    section is only rendered when there's something to say."""
    route_level = [c for c in matrix.cells if c.error_mode is None]
    error_mode = [c for c in matrix.cells if c.error_mode is not None]

    lines = ["### telltale coverage", "", *_route_level_table(route_level)]
    if error_mode:
        lines += ["", "#### Error modes", "", *_error_mode_table(error_mode)]
    lines += ["", _summary_line(matrix, len({c.route for c in route_level}))]

    if regressions:
        lines += ["", "### Regressions vs merge base", "", *_regressions_table(regressions)]

    return "\n".join(lines) + "\n"


def _route_level_table(cells: list[CoverageCell]) -> list[str]:
    header = ["Method", "Route", *(st.value.upper() for st in SignalType)]
    rows = [row(header), divider(len(header))]

    by_route: dict[Route, dict[SignalType, CoverageCell]] = defaultdict(dict)
    for cell in cells:
        by_route[cell.route][cell.signal_type] = cell

    for route, cells_by_type in by_route.items():
        cells_out = [route.method.value.upper(), f"`{escape_cell(route.path_template)}`"]
        cells_out += [cells_by_type[st].status.value for st in SignalType]
        rows.append(row(cells_out))
    return rows


def _error_mode_table(cells: list[CoverageCell]) -> list[str]:
    header = ["Method", "Route", "Code", *(st.value.upper() for st in SignalType)]
    rows = [row(header), divider(len(header))]

    by_key: dict[tuple[Route, str], dict[SignalType, CoverageCell]] = defaultdict(dict)
    for cell in cells:
        assert cell.error_mode is not None
        by_key[(cell.route, cell.error_mode)][cell.signal_type] = cell

    for (route, error_mode), cells_by_type in by_key.items():
        cells_out = [
            route.method.value.upper(),
            f"`{escape_cell(route.path_template)}`",
            escape_cell(error_mode),
        ]
        cells_out += [cells_by_type[st].status.value for st in SignalType]
        rows.append(row(cells_out))
    return rows


def _regressions_table(regressions: tuple[Regression, ...]) -> list[str]:
    header = ["Method", "Route", "Signal", "Error mode", "Before", "After"]
    rows = [row(header), divider(len(header))]
    for regression in regressions:
        rows.append(
            row(
                [
                    regression.method.value.upper(),
                    f"`{escape_cell(regression.path_template)}`",
                    regression.signal_type.value.upper(),
                    escape_cell(regression.error_mode) if regression.error_mode else "—",
                    regression.before.value,
                    regression.after.value,
                ]
            )
        )
    rows.append("")
    rows.append(f"**{len(regressions)} regression(s)** vs merge base.")
    return rows


def _summary_line(matrix: Matrix, route_count: int) -> str:
    present = sum(1 for c in matrix.cells if c.status == CoverageStatus.PRESENT)
    absent = sum(1 for c in matrix.cells if c.status == CoverageStatus.ABSENT)
    ambiguous = sum(1 for c in matrix.cells if c.status == CoverageStatus.AMBIGUOUS)

    decided = present + absent
    coverage = "no data" if decided == 0 else f"{100 * present / decided:.0f}%"

    return (
        f"**{route_count} route(s), {coverage} coverage** across route-level and error-mode "
        f"cells ({present} present, {absent} absent, {ambiguous} ambiguous)"
    )
