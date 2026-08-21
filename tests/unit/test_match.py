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

FIXTURE_PATH = Path("openapi.yaml")


def make_route(
    path_template: str = "/users/{id}",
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


def make_signal(
    route_template: str | None,
    signal_type: SignalType = SignalType.ALERT,
    name: str = "SomeAlert",
    method: str | None = None,
    status_code: str | None = None,
) -> Signal:
    return Signal(
        signal_type=signal_type,
        name=name,
        route_template=route_template,
        method=method,
        status_code=status_code,
        evidence_path=Path("rules.yaml"),
        evidence_line=1,
    )


def cell(matrix, route, signal_type, error_mode=None):  # type: ignore[no-untyped-def]
    return next(
        c
        for c in matrix.cells
        if c.route == route and c.signal_type == signal_type and c.error_mode == error_mode
    )


def test_a_signal_types_with_no_extractor_run_are_always_ambiguous() -> None:
    route = make_route()
    routes = RouteSet(routes=(route,))
    signals = SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    for signal_type in (SignalType.LOG, SignalType.METRIC, SignalType.TRACE):
        assert cell(matrix, route, signal_type).status == CoverageStatus.AMBIGUOUS


def test_a_matching_alert_signal_makes_the_cell_present() -> None:
    route = make_route("/users/{id}")
    routes = RouteSet(routes=(route,))
    signal = make_signal("/users/{id}")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    result = cell(matrix, route, SignalType.ALERT)
    assert result.status == CoverageStatus.PRESENT
    assert result.evidence == (signal,)


def test_an_extractor_that_ran_and_found_nothing_makes_the_cell_absent_not_ambiguous() -> None:
    route = make_route("/users/{id}")
    routes = RouteSet(routes=(route,))
    signals = SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route, SignalType.ALERT).status == CoverageStatus.ABSENT


def test_a_signal_for_a_different_route_does_not_count() -> None:
    route = make_route("/users/{id}")
    routes = RouteSet(routes=(route,))
    signal = make_signal("/orders/{id}")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route, SignalType.ALERT).status == CoverageStatus.ABSENT


def test_a_signal_with_no_route_template_matches_nothing() -> None:
    route = make_route("/users/{id}")
    routes = RouteSet(routes=(route,))
    signal = make_signal(None)
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route, SignalType.ALERT).status == CoverageStatus.ABSENT


def test_template_matching_is_normalized_curly_vs_colon() -> None:
    route = make_route("/users/{id}")
    routes = RouteSet(routes=(route,))
    signal = make_signal("/users/:id")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route, SignalType.ALERT).status == CoverageStatus.PRESENT


def test_every_route_gets_all_four_signal_type_cells() -> None:
    route = make_route()
    routes = RouteSet(routes=(route,))
    signals = SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    cell_types = {c.signal_type for c in matrix.cells if c.route == route}
    assert cell_types == set(SignalType)


def test_routes_are_matched_independently() -> None:
    route_a = make_route("/a")
    route_b = make_route("/b")
    routes = RouteSet(routes=(route_a, route_b))
    signal = make_signal("/a")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route_a, SignalType.ALERT).status == CoverageStatus.PRESENT
    assert cell(matrix, route_b, SignalType.ALERT).status == CoverageStatus.ABSENT


def test_no_routes_produces_an_empty_matrix() -> None:
    matrix = match(RouteSet(routes=()), SignalSet(signals=(), attempted_types=frozenset()))
    assert matrix.cells == ()


def test_a_signal_scoped_to_a_different_method_does_not_match() -> None:
    get_route = make_route("/todos", HttpMethod.GET)
    post_route = make_route("/todos", HttpMethod.POST)
    routes = RouteSet(routes=(get_route, post_route))
    signal = make_signal("/todos", method="GET")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, get_route, SignalType.ALERT).status == CoverageStatus.PRESENT
    assert cell(matrix, post_route, SignalType.ALERT).status == CoverageStatus.ABSENT


def test_a_signal_with_no_method_label_matches_any_method_on_that_route() -> None:
    get_route = make_route("/todos", HttpMethod.GET)
    post_route = make_route("/todos", HttpMethod.POST)
    routes = RouteSet(routes=(get_route, post_route))
    signal = make_signal("/todos", method=None)
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, get_route, SignalType.ALERT).status == CoverageStatus.PRESENT
    assert cell(matrix, post_route, SignalType.ALERT).status == CoverageStatus.PRESENT


def test_method_matching_is_case_insensitive() -> None:
    route = make_route("/todos", HttpMethod.GET)
    routes = RouteSet(routes=(route,))
    signal = make_signal("/todos", method="get")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route, SignalType.ALERT).status == CoverageStatus.PRESENT


def test_multiple_matching_signals_all_appear_as_evidence() -> None:
    route = make_route("/users/{id}")
    routes = RouteSet(routes=(route,))
    signal_a = make_signal("/users/{id}", name="AlertA")
    signal_b = make_signal("/users/{id}", name="AlertB")
    signals = SignalSet(signals=(signal_a, signal_b), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    result = cell(matrix, route, SignalType.ALERT)
    assert result.status == CoverageStatus.PRESENT
    assert {s.name for s in result.evidence} == {"AlertA", "AlertB"}


def test_a_route_with_no_documented_error_codes_gets_no_error_mode_cells() -> None:
    route = make_route(response_codes=("200",))
    routes = RouteSet(routes=(route,))
    signals = SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert not any(c.error_mode is not None for c in matrix.cells)


def test_a_documented_error_code_gets_its_own_cell_per_signal_type() -> None:
    route = make_route(response_codes=("200", "404"))
    routes = RouteSet(routes=(route,))
    signals = SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    error_cells = [c for c in matrix.cells if c.error_mode is not None]
    assert {c.error_mode for c in error_cells} == {"404"}
    assert {c.signal_type for c in error_cells} == set(SignalType)


def test_success_and_redirect_codes_never_become_error_modes() -> None:
    route = make_route(response_codes=("200", "301", "default"))
    routes = RouteSet(routes=(route,))
    signals = SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert not any(c.error_mode is not None for c in matrix.cells)


def test_a_signal_scoped_to_the_matching_status_code_is_present() -> None:
    route = make_route(response_codes=("200", "404"))
    routes = RouteSet(routes=(route,))
    signal = make_signal("/users/{id}", status_code="404")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route, SignalType.ALERT, error_mode="404").status == (
        CoverageStatus.PRESENT
    )


def test_a_signal_scoped_to_a_different_status_code_does_not_satisfy_the_error_mode() -> None:
    route = make_route(response_codes=("200", "404"))
    routes = RouteSet(routes=(route,))
    signal = make_signal("/users/{id}", status_code="500")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route, SignalType.ALERT, error_mode="404").status == (CoverageStatus.ABSENT)


def test_a_wildcard_route_signal_does_not_satisfy_a_specific_documented_code() -> None:
    # A signal scoped to the broader "5XX" class doesn't prove the narrower "500" specifically
    # — never satisfied by a broader class than what the route actually documents.
    route = make_route(response_codes=("500",))
    routes = RouteSet(routes=(route,))
    signal = make_signal("/users/{id}", status_code="5XX")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route, SignalType.ALERT, error_mode="500").status == (CoverageStatus.ABSENT)


def test_a_specific_route_signal_does_not_satisfy_a_documented_wildcard_code() -> None:
    # The reverse direction: a route documenting the "5XX" class isn't proven by a signal
    # scoped to one specific member code like "503" — exact match only, no class reasoning
    # either direction (telltale/models.py's Signal docstring documents this as a known gap).
    route = make_route(response_codes=("5XX",))
    routes = RouteSet(routes=(route,))
    signal = make_signal("/users/{id}", status_code="503")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route, SignalType.ALERT, error_mode="5XX").status == (CoverageStatus.ABSENT)


def test_error_mode_cell_still_requires_method_narrowing() -> None:
    get_route = make_route("/todos", HttpMethod.GET, response_codes=("404",))
    post_route = make_route("/todos", HttpMethod.POST, response_codes=("404",))
    routes = RouteSet(routes=(get_route, post_route))
    signal = make_signal("/todos", method="GET", status_code="404")
    signals = SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, get_route, SignalType.ALERT, error_mode="404").status == (
        CoverageStatus.PRESENT
    )
    assert cell(matrix, post_route, SignalType.ALERT, error_mode="404").status == (
        CoverageStatus.ABSENT
    )


def test_error_mode_cell_is_ambiguous_when_the_signal_type_has_no_extractor() -> None:
    route = make_route(response_codes=("404",))
    routes = RouteSet(routes=(route,))
    signals = SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    assert cell(matrix, route, SignalType.LOG, error_mode="404").status == (
        CoverageStatus.AMBIGUOUS
    )


def test_duplicate_documented_codes_produce_one_error_mode_not_two() -> None:
    route = make_route(response_codes=("404", "404"))
    routes = RouteSet(routes=(route,))
    signals = SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT}))

    matrix = match(routes, signals)

    error_cells = [c for c in matrix.cells if c.error_mode is not None and c.route == route]
    assert len(error_cells) == len(SignalType)
