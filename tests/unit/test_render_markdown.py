from pathlib import Path

from telltale.match import match
from telltale.models import (
    CoverageStatus,
    HttpMethod,
    Route,
    RouteSet,
    Signal,
    SignalSet,
    SignalType,
)
from telltale.regression import Regression
from telltale.render.markdown import render_markdown

FIXTURE_PATH = Path("openapi.yaml")


def make_route(
    path_template: str = "/todos",
    method: HttpMethod = HttpMethod.GET,
    response_codes: tuple[str, ...] = ("200",),
) -> Route:
    return Route(
        path_template=path_template,
        method=method,
        response_codes=response_codes,
        source_file=FIXTURE_PATH,
        source_line=1,
    )


def make_signal(route_template: str | None, status_code: str | None = None) -> Signal:
    return Signal(
        signal_type=SignalType.ALERT,
        name="SomeAlert",
        route_template=route_template,
        method=None,
        status_code=status_code,
        evidence_path=Path("rules.yaml"),
        evidence_line=1,
    )


def test_renders_the_route_level_table() -> None:
    route = make_route()
    matrix = match(
        RouteSet(routes=(route,)),
        SignalSet(signals=(make_signal("/todos"),), attempted_types=frozenset({SignalType.ALERT})),
    )

    output = render_markdown(matrix)

    assert "### telltale coverage" in output
    assert "`/todos`" in output
    assert "GET" in output
    assert "present" in output


def test_renders_an_error_mode_table_only_when_a_route_documents_one() -> None:
    plain_route = make_route()
    matrix = match(
        RouteSet(routes=(plain_route,)),
        SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT})),
    )
    assert "Error modes" not in render_markdown(matrix)

    error_route = make_route(response_codes=("200", "404"))
    matrix_with_errors = match(
        RouteSet(routes=(error_route,)),
        SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT})),
    )
    output = render_markdown(matrix_with_errors)
    assert "#### Error modes" in output
    assert "404" in output


def test_includes_a_summary_line() -> None:
    route = make_route()
    matrix = match(
        RouteSet(routes=(route,)),
        SignalSet(signals=(make_signal("/todos"),), attempted_types=frozenset({SignalType.ALERT})),
    )

    output = render_markdown(matrix)

    assert "route(s)" in output
    assert "coverage" in output


def test_no_regressions_section_when_none_are_passed() -> None:
    route = make_route()
    matrix = match(
        RouteSet(routes=(route,)),
        SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT})),
    )

    assert "Regressions vs merge base" not in render_markdown(matrix)


def test_regressions_section_renders_when_present() -> None:
    route = make_route()
    matrix = match(
        RouteSet(routes=(route,)),
        SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT})),
    )
    regression = Regression(
        path_template="/todos",
        method=HttpMethod.GET,
        signal_type=SignalType.ALERT,
        error_mode=None,
        before=CoverageStatus.PRESENT,
        after=CoverageStatus.ABSENT,
        route_source_file=FIXTURE_PATH,
        route_source_line=1,
    )

    output = render_markdown(matrix, (regression,))

    assert "### Regressions vs merge base" in output
    assert "**1 regression(s)** vs merge base." in output


def test_a_pipe_in_a_route_template_cannot_break_the_table_row() -> None:
    """Regression, Session 30: before keel.render.markdown.escape_cell was wired in here, a
    route template containing a literal `|` silently added a column to its own row."""
    matrix = match(
        RouteSet(routes=(make_route(path_template="/a|b"),)),
        SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT})),
    )

    line = next(line for line in render_markdown(matrix).splitlines() if "/a" in line)

    assert "/a\\|b" in line
    # Route-level table is Method + Route + one column per SignalType.
    assert line.count("|") - line.count("\\|") == 3 + len(SignalType)
