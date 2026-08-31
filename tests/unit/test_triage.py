from pathlib import Path

from keel.triage import Lane

from telltale.match import match
from telltale.models import (
    CoverageCell,
    CoverageStatus,
    HttpMethod,
    Matrix,
    Route,
    RouteSet,
    Signal,
    SignalSet,
    SignalType,
)
from telltale.regression import Regression
from telltale.triage import build_triage

FIXTURE_PATH = Path("openapi.yaml")
ROOT = Path("/repo")


def make_route(
    path_template: str = "/users/{id}",
    method: HttpMethod = HttpMethod.GET,
    response_codes: tuple[str, ...] = ("200",),
    operation_id: str | None = None,
) -> Route:
    return Route(
        path_template=path_template,
        method=method,
        response_codes=response_codes,
        source_file=ROOT / "openapi.yaml",
        source_line=1,
        operation_id=operation_id,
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
        evidence_path=ROOT / "rules.yaml",
        evidence_line=1,
    )


_ALL_TYPES = frozenset(SignalType)


def test_all_route_cells_fold_into_one_group_not_one_per_cell() -> None:
    """The exact fix for 2,948 -> 114: a route with 4 signal-type cells plus 2 error-mode
    cells per signal type must still collapse to a single IssueGroup."""
    route = make_route(response_codes=("200", "404", "500"))
    matrix = match(RouteSet(routes=(route,)), SignalSet(signals=(), attempted_types=_ALL_TYPES))

    result = build_triage(matrix, (), SignalSet(signals=(), attempted_types=_ALL_TYPES), ROOT)

    assert len(result.groups) == 1
    # 4 signal types x (1 route-level + 2 error-mode cells) = 12 cells folded into one group.
    assert result.groups[0].occurrence_count == 12
    assert result.observations == 12


def test_a_regressed_cell_makes_the_whole_operation_act_now() -> None:
    route = make_route()
    matrix = match(RouteSet(routes=(route,)), SignalSet(signals=(), attempted_types=_ALL_TYPES))
    regressions = (
        Regression(
            path_template=route.path_template,
            method=route.method,
            signal_type=SignalType.ALERT,
            error_mode=None,
            before=matrix.cells[0].status,
            after=matrix.cells[0].status,
            route_source_file=route.source_file,
            route_source_line=route.source_line,
        ),
    )

    result = build_triage(
        matrix, regressions, SignalSet(signals=(), attempted_types=_ALL_TYPES), ROOT
    )

    assert result.groups[0].lane is Lane.ACT_NOW
    assert "lost" in result.groups[0].reason


def test_an_operation_reports_confirmed_absence_and_unknowns_separately() -> None:
    """AMBIGUOUS (no extractor for that signal type at all) is a real "we cannot say" state and
    must never be described as missing. It does not, however, cancel a *confirmed* absence
    found alongside it: the alert extractor did run here and genuinely found nothing for this
    route, which is actionable on its own.

    R16 changed this from all-or-nothing — one ambiguous signal used to send the whole route to
    `review`, which on the real langfuse/langfuse repo hid "nothing alerts on any of these 126
    routes" behind "coverage could not be determined"."""
    route = make_route()
    attempted = frozenset({SignalType.ALERT})  # only one of four types has an extractor
    matrix = match(RouteSet(routes=(route,)), SignalSet(signals=(), attempted_types=attempted))

    result = build_triage(matrix, (), SignalSet(signals=(), attempted_types=attempted), ROOT)

    assert result.groups[0].lane is Lane.PLAN
    assert "missing alert coverage" in result.groups[0].reason
    assert "log, metric, trace coverage could not be determined" in result.groups[0].reason
    assert result.groups[0].attributes["missing_signals"] == "alert"


def test_an_operation_with_a_confirmed_absent_signal_is_plan() -> None:
    route = make_route()
    attempted = _ALL_TYPES
    matrix = match(RouteSet(routes=(route,)), SignalSet(signals=(), attempted_types=attempted))

    result = build_triage(matrix, (), SignalSet(signals=(), attempted_types=attempted), ROOT)

    assert result.groups[0].lane is Lane.PLAN
    assert "missing" in result.groups[0].reason


def test_full_coverage_is_inventory() -> None:
    route = make_route(response_codes=())
    signals = tuple(make_signal("/users/{id}", signal_type=t) for t in SignalType)
    signal_set = SignalSet(signals=signals, attempted_types=_ALL_TYPES)
    matrix = match(RouteSet(routes=(route,)), signal_set)

    result = build_triage(matrix, (), signal_set, ROOT)

    assert result.groups[0].lane is Lane.INVENTORY


def test_operation_id_is_used_for_the_fingerprint_when_present() -> None:
    """Two routes with the same operation_id are the same fingerprint by design — proving
    operation_id (parsed but previously unused anywhere, per this session's own research) is
    actually the grouping key when the spec provides one."""
    with_id_a = make_route(path_template="/a", operation_id="getThing")
    with_id_b = make_route(path_template="/a", operation_id="getThing")
    without_id = make_route(path_template="/b")
    matrix_a = match(
        RouteSet(routes=(with_id_a,)), SignalSet(signals=(), attempted_types=_ALL_TYPES)
    )
    matrix_b = match(
        RouteSet(routes=(with_id_b,)), SignalSet(signals=(), attempted_types=_ALL_TYPES)
    )
    matrix_c = match(
        RouteSet(routes=(without_id,)), SignalSet(signals=(), attempted_types=_ALL_TYPES)
    )

    result_a = build_triage(matrix_a, (), SignalSet(signals=(), attempted_types=_ALL_TYPES), ROOT)
    result_b = build_triage(matrix_b, (), SignalSet(signals=(), attempted_types=_ALL_TYPES), ROOT)
    result_c = build_triage(matrix_c, (), SignalSet(signals=(), attempted_types=_ALL_TYPES), ROOT)

    assert result_a.groups[0].fingerprint == result_b.groups[0].fingerprint
    assert result_a.groups[0].fingerprint != result_c.groups[0].fingerprint
    assert result_a.groups[0].attributes["operation_id"] == "getThing"


def test_visibility_notice_appears_only_when_zero_signals_exist_repo_wide() -> None:
    route = make_route()
    matrix = match(RouteSet(routes=(route,)), SignalSet(signals=(), attempted_types=_ALL_TYPES))

    empty = build_triage(matrix, (), SignalSet(signals=(), attempted_types=_ALL_TYPES), ROOT)
    assert "visibility_notice" in empty.attributes

    with_signal = SignalSet(signals=(make_signal("/somewhere-else"),), attempted_types=_ALL_TYPES)
    non_empty = build_triage(matrix, (), with_signal, ROOT)
    assert "visibility_notice" not in non_empty.attributes


def test_incomplete_collection_is_not_described_as_no_telemetry_configuration() -> None:
    """A malformed supported input makes coverage unknown; it does not prove the repo has
    no telemetry configuration. This is the real shape in the refreshed Langfuse report."""
    route = make_route()
    incomplete_types = _ALL_TYPES - {SignalType.METRIC}
    signal_set = SignalSet(signals=(), attempted_types=incomplete_types)
    matrix = match(RouteSet(routes=(route,)), signal_set)

    result = build_triage(matrix, (), signal_set, ROOT)

    notice = result.attributes["visibility_notice"]
    assert "could not be parsed" in notice
    assert "coverage remains unknown" in notice
    assert "No telemetry configuration" not in notice
    assert result.groups[0].reason == (
        "Plan · missing alert, log, trace coverage · metric coverage could not be determined"
    )


def test_missing_signal_chips_reflect_only_route_level_gaps() -> None:
    route = make_route(response_codes=("404",))
    signals = (make_signal("/users/{id}", signal_type=SignalType.ALERT),)
    signal_set = SignalSet(signals=signals, attempted_types=_ALL_TYPES)
    matrix = match(RouteSet(routes=(route,)), signal_set)

    result = build_triage(matrix, (), signal_set, ROOT)

    missing = result.groups[0].attributes["missing_signals"].split(",")
    assert "alert" not in missing
    assert set(missing) == {"log", "metric", "trace"}


def test_a_route_with_both_confirmed_absence_and_an_unknown_stays_actionable() -> None:
    """R16: the lane rule was all-or-nothing — one ambiguous signal sent the whole route to
    `review`, hiding signal types that were *confidently* absent. That surfaced when HTTP
    auto-instrumentation started making TRACE unassertable: on the real langfuse/langfuse repo
    every route has no alert, metric or log config at all (confirmed absence, a real and
    actionable finding) and an unknown trace answer, and all 126 collapsed to "coverage could
    not be determined".

    A confirmed absence does not stop being actionable because something else is unknown. The
    reason must state both, and must not describe the unknown one as missing."""
    route = Route(
        path_template="/orders",
        method=HttpMethod.GET,
        response_codes=("200",),
        source_file=Path("openapi.yaml"),
        source_line=1,
    )
    cells = tuple(
        CoverageCell(
            route=route,
            signal_type=signal_type,
            status=(
                CoverageStatus.AMBIGUOUS
                if signal_type is SignalType.TRACE
                else CoverageStatus.ABSENT
            ),
            evidence=(),
        )
        for signal_type in SignalType
    )
    signal_set = SignalSet(
        signals=(),
        attempted_types=frozenset(SignalType) - {SignalType.TRACE},
    )

    result = build_triage(Matrix(cells=cells), (), signal_set, Path("."))

    (group,) = result.groups
    assert group.lane is Lane.PLAN
    assert "alert" in group.reason and "metric" in group.reason and "log" in group.reason
    assert "missing trace" not in group.reason
    assert "trace" in group.reason, "the unknown must still be disclosed, not dropped"


def test_a_route_whose_only_answers_are_unknown_is_still_review() -> None:
    """Nothing is confidently absent here, so there is nothing to plan — this is the case the
    review lane exists for, and it must not be swept into `plan`."""
    route = Route(
        path_template="/orders",
        method=HttpMethod.GET,
        response_codes=("200",),
        source_file=Path("openapi.yaml"),
        source_line=1,
    )
    cells = tuple(
        CoverageCell(
            route=route,
            signal_type=signal_type,
            status=CoverageStatus.AMBIGUOUS,
            evidence=(),
        )
        for signal_type in SignalType
    )

    result = build_triage(
        Matrix(cells=cells), (), SignalSet(signals=(), attempted_types=frozenset()), Path(".")
    )

    (group,) = result.groups
    assert group.lane is Lane.REVIEW
