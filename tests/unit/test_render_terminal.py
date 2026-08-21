from pathlib import Path

from telltale.match import match
from telltale.models import HttpMethod, Route, RouteSet, Signal, SignalSet, SignalType
from telltale.render.terminal import render_terminal


def make_matrix():  # type: ignore[no-untyped-def]
    route = Route(
        path_template="/users/{id}",
        method=HttpMethod.GET,
        response_codes=("200",),
        source_file=Path("openapi.yaml"),
        source_line=1,
    )
    signal = Signal(
        signal_type=SignalType.ALERT,
        name="HighErrorRate",
        route_template="/users/{id}",
        method=None,
        status_code=None,
        evidence_path=Path("rules.yaml"),
        evidence_line=1,
    )
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))
    return match(RouteSet(routes=(route,)), signals)


def test_renders_method_and_route() -> None:
    output = render_terminal(make_matrix(), no_color=True)
    assert "GET" in output
    assert "/users/{id}" in output


def test_present_and_ambiguous_cells_render_but_no_absent_cell_exists() -> None:
    output = render_terminal(make_matrix(), no_color=True)
    assert "present" in output
    assert "ambiguous" in output
    # No non-alert extractor ran, so no cell in this matrix is "absent" — only the summary
    # line's own "0 absent" count contains that substring.
    assert "0 absent" in output


def test_summary_line_reports_coverage_percentage() -> None:
    output = render_terminal(make_matrix(), no_color=True)
    assert "1 route(s)" in output
    # 1 present out of 1 decided (alert) cell; log/metric/trace are ambiguous, not decided.
    assert "100% coverage" in output
    assert "1 present" in output
    assert "3 ambiguous" in output


def test_default_is_color_capable_not_forced_plain() -> None:
    colored = render_terminal(make_matrix())
    plain = render_terminal(make_matrix(), no_color=True)
    assert colored != plain
    assert "\x1b[" in colored


def test_empty_matrix_still_renders_a_summary() -> None:
    from telltale.models import Matrix

    output = render_terminal(Matrix(cells=()), no_color=True)
    assert "0 route(s)" in output
    assert "no data" in output


def test_a_route_with_no_error_modes_renders_only_the_route_level_table() -> None:
    output = render_terminal(make_matrix(), no_color=True)
    assert "error modes" not in output


def make_matrix_with_an_error_mode():  # type: ignore[no-untyped-def]
    route = Route(
        path_template="/todos/{id}",
        method=HttpMethod.GET,
        response_codes=("200", "404"),
        source_file=Path("openapi.yaml"),
        source_line=1,
    )
    signal = Signal(
        signal_type=SignalType.ALERT,
        name="NotFoundSpike",
        route_template="/todos/{id}",
        method=None,
        status_code="404",
        evidence_path=Path("rules.yaml"),
        evidence_line=1,
    )
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))
    return match(RouteSet(routes=(route,)), signals)


def test_a_documented_error_code_renders_a_second_table() -> None:
    output = render_terminal(make_matrix_with_an_error_mode(), no_color=True)
    assert "error modes" in output
    assert "404" in output
    # Both tables should show ALERT as present: the route-level cell (no status_code
    # requirement) and the error-mode cell (status_code="404" matches exactly) — plus one more
    # "present" in the summary line's own "(2 present, ...)" count.
    assert output.count("present") == 3
