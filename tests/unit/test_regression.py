from pathlib import Path

from telltale.match import match
from telltale.models import HttpMethod, Matrix, Route, RouteSet, Signal, SignalSet, SignalType
from telltale.regression import compute_regressions

FIXTURE_PATH = Path("openapi.yaml")


def make_route(
    path_template: str = "/todos",
    method: HttpMethod = HttpMethod.GET,
    response_codes: tuple[str, ...] = ("200",),
    source_file: Path = FIXTURE_PATH,
) -> Route:
    return Route(
        path_template=path_template,
        method=method,
        response_codes=response_codes,
        source_file=source_file,
        source_line=1,
    )


def make_signal(route_template: str | None, name: str = "SomeAlert") -> Signal:
    return Signal(
        signal_type=SignalType.ALERT,
        name=name,
        route_template=route_template,
        method=None,
        status_code=None,
        evidence_path=Path("rules.yaml"),
        evidence_line=1,
    )


def matrix_with(route: Route, signal_present: bool) -> Matrix:
    signals = (make_signal(route.path_template),) if signal_present else ()
    return match(
        RouteSet(routes=(route,)),
        SignalSet(signals=signals, attempted_types=frozenset({SignalType.ALERT})),
    )


def test_present_to_absent_is_a_regression() -> None:
    route = make_route()
    before = matrix_with(route, signal_present=True)
    after = matrix_with(route, signal_present=False)

    regressions = compute_regressions(before, after)

    assert len(regressions) == 1
    reg = regressions[0]
    assert reg.path_template == "/todos"
    assert reg.method == HttpMethod.GET
    assert reg.signal_type == SignalType.ALERT
    assert reg.before.value == "present"
    assert reg.after.value == "absent"
    assert reg.route_source_file == FIXTURE_PATH
    assert reg.route_source_line == 1


def test_absent_to_present_is_not_a_regression() -> None:
    route = make_route()
    before = matrix_with(route, signal_present=False)
    after = matrix_with(route, signal_present=True)

    assert compute_regressions(before, after) == ()


def test_no_change_is_not_a_regression() -> None:
    route = make_route()
    before = matrix_with(route, signal_present=True)
    after = matrix_with(route, signal_present=True)

    assert compute_regressions(before, after) == ()


def test_routes_are_matched_by_path_and_method_not_object_identity() -> None:
    # Different Route objects (different source_file, as if checked out from two different
    # temp directories) but the same logical (path_template, method) — must still compare.
    before_route = make_route(source_file=Path("/tmp/before/openapi.yaml"))
    after_route = make_route(source_file=Path("/tmp/after/openapi.yaml"))
    before = matrix_with(before_route, signal_present=True)
    after = matrix_with(after_route, signal_present=False)

    regressions = compute_regressions(before, after)

    assert len(regressions) == 1
    # The location comes from `after` (HEAD, what a PR reviewer actually has open) — never
    # `before`'s own worktree path, which won't exist once the merge-base checkout is cleaned up.
    assert regressions[0].route_source_file == Path("/tmp/after/openapi.yaml")


def test_a_route_removed_entirely_produces_no_regression() -> None:
    route = make_route()
    before = matrix_with(route, signal_present=True)
    after = match(RouteSet(routes=()), SignalSet(signals=(), attempted_types=frozenset()))

    assert compute_regressions(before, after) == ()


def test_a_route_added_entirely_produces_no_regression() -> None:
    route = make_route()
    before = match(RouteSet(routes=()), SignalSet(signals=(), attempted_types=frozenset()))
    after = matrix_with(route, signal_present=False)

    assert compute_regressions(before, after) == ()


def test_error_mode_cells_are_compared_independently_of_route_level_cells() -> None:
    route = make_route(response_codes=("200", "404"))
    signal = Signal(
        signal_type=SignalType.ALERT,
        name="NotFoundSpike",
        route_template="/todos",
        method=None,
        status_code="404",
        evidence_path=Path("rules.yaml"),
        evidence_line=1,
    )
    before = match(
        RouteSet(routes=(route,)),
        SignalSet(signals=(signal,), attempted_types=frozenset({SignalType.ALERT})),
    )
    after = match(
        RouteSet(routes=(route,)),
        SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT})),
    )

    regressions = compute_regressions(before, after)

    error_modes = {r.error_mode for r in regressions}
    assert error_modes == {None, "404"}


def test_a_signal_type_gaining_an_extractor_is_not_a_regression() -> None:
    # Before: no extractor for METRIC at all (ambiguous). After: a real extractor ran and
    # found nothing (absent). Neither state is PRESENT, so this is not a regression — going
    # from "we don't know" to "we checked and it's missing" is new information, not a loss.
    route = make_route()
    before = match(
        RouteSet(routes=(route,)),
        SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT})),
    )
    after = match(
        RouteSet(routes=(route,)),
        SignalSet(signals=(), attempted_types=frozenset({SignalType.ALERT, SignalType.METRIC})),
    )

    assert compute_regressions(before, after) == ()
