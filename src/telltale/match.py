from telltale.models import (
    CoverageCell,
    CoverageStatus,
    Matrix,
    Route,
    RouteSet,
    Signal,
    SignalSet,
    SignalType,
)
from telltale.response_code import is_error_mode, normalize_response_code
from telltale.route_template import normalize_path_template


def match(routes: RouteSet, signals: SignalSet) -> Matrix:
    """Pure: (RouteSet, SignalSet) -> Matrix. No I/O, no logging — specs/telltale.md §6: "this
    is the component you will rewrite twice; keep it isolated."

    Two granularities, one Matrix (CoverageCell.error_mode is None for the first, a normalized
    4xx/5xx code for the second):

    Route-level (Session 9): for each (route, signal_type), three-state:
      - AMBIGUOUS when signal_type isn't in signals.attempted_types: no extractor ran for it,
        so this scan has no basis to claim present OR absent. This is the whole point of
        attempted_types: without it, "no extractor exists yet" and "extractor ran, found
        nothing" would be indistinguishable, and the matrix would silently overclaim absence.
      - PRESENT when at least one signal of that type has a route_template that normalizes to
        the same thing as the route's own path_template, AND (the signal has no method label,
        or its method matches the route's) — without the method check, an alert scoped to
        GET /todos would also mark POST /todos "present" (same path template, no method to
        tell them apart), which is exactly the false `present` specs/telltale.md calls worse
        than a false `absent`.
      - ABSENT when an extractor ran for that type and nothing matched this route.

    Error-mode (DEC-03, Session 12 — "the actual differentiator"): the same three-state
    question, once per documented 4xx/5xx response code, additionally requiring the matching
    signal's own status_code to equal that code exactly after normalization (never a broader
    class satisfying a narrower one, or vice versa — same false-present-is-worse-than-false-
    absent conservatism as method narrowing; see telltale/models.py's Signal docstring).
    """
    by_type: dict[SignalType, list[Signal]] = {signal_type: [] for signal_type in SignalType}
    for signal in signals.signals:
        by_type[signal.signal_type].append(signal)

    cells = []
    for route in routes.routes:
        for signal_type in SignalType:
            candidates = by_type[signal_type]
            cells.append(_cell_for(route, signal_type, candidates, signals.attempted_types, None))
            for error_mode in _error_modes(route):
                cells.append(
                    _cell_for(route, signal_type, candidates, signals.attempted_types, error_mode)
                )
    return Matrix(cells=tuple(cells))


def _error_modes(route: Route) -> list[str]:
    normalized = (normalize_response_code(code) for code in route.response_codes)
    # dict.fromkeys, not a set: preserves the spec's own declared order, and de-duplicates a
    # route that documents the same code twice (or both "500" and "5XX" normalizing distinctly
    # — they don't collide, each stays its own error mode).
    return [code for code in dict.fromkeys(normalized) if code is not None and is_error_mode(code)]


def _cell_for(
    route: Route,
    signal_type: SignalType,
    candidates: list[Signal],
    attempted_types: frozenset[SignalType],
    error_mode: str | None,
) -> CoverageCell:
    if signal_type not in attempted_types:
        return CoverageCell(
            route=route,
            signal_type=signal_type,
            status=CoverageStatus.AMBIGUOUS,
            evidence=(),
            error_mode=error_mode,
        )

    normalized_route = normalize_path_template(route.path_template)
    evidence = tuple(
        signal
        for signal in candidates
        if signal.route_template is not None
        and normalize_path_template(signal.route_template) == normalized_route
        and (signal.method is None or signal.method.lower() == route.method.value)
        and (error_mode is None or signal.status_code == error_mode)
    )
    status = CoverageStatus.PRESENT if evidence else CoverageStatus.ABSENT
    return CoverageCell(
        route=route,
        signal_type=signal_type,
        status=status,
        evidence=evidence,
        error_mode=error_mode,
    )
