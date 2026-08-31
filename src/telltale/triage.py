"""Groups telltale's flat `Matrix` of per-cell coverage into one `keel.triage.IssueGroup` per
API operation — the fix for "2,948 findings" reading as 2,948 separate problems when it is
really 114 operations, most of which are missing the same handful of signals.

Consumes `Matrix`/`SignalSet`/`Regression` directly, not `to_findings`'s flat `Finding` list:
`Route.operation_id` and the route/error-mode cell structure aren't carried on `Finding` at all
(`Finding.subject` only ever holds `"GET /path"` or `"GET /path [404]"` as rendered text), and
rebuilding a real grouping from that would mean re-parsing rendered strings — exactly what
`scripts/build-case-studies.py::_coverage_summary` had to resort to for the marketing page,
and exactly what this module replaces.
"""

from collections import defaultdict
from pathlib import Path

from keel.finding import ProductCode
from keel.triage import IssueGroup, Lane, OccurrenceRef, TriageResult, make_fingerprint

from telltale.models import CoverageCell, CoverageStatus, Matrix, Route, SignalSet, SignalType
from telltale.regression import Regression
from telltale.route_template import normalize_path_template

_VISIBILITY_NOTICE = (
    "No telemetry configuration (Prometheus alert rules, an OTel Collector config, or a "
    "Grafana dashboard) was found anywhere in this repository. This does not prove the hosted "
    "service is unmonitored — only that none is declared here."
)
_AUTO_INSTRUMENTED_NOTICE = (
    "No telemetry configuration (Prometheus alert rules, an OTel Collector config, or a "
    "Grafana dashboard) is declared in this repository, so nothing here alerts on or "
    "dashboards these routes. They are not untraced, though: this repository registers "
    "{library} at {evidence}, which emits a server span per request, so trace coverage is "
    "reported as unknown rather than absent."
)
_COLLECTION_INCOMPLETE_NOTICE = (
    "At least one supported telemetry input could not be parsed, so repository-wide coverage "
    "remains unknown. Confirmed signals would still be shown, but absence cannot be claimed "
    "from this scan."
)


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _operation_key(route: Route) -> str:
    if route.operation_id:
        return route.operation_id
    return f"{route.method.value}|{normalize_path_template(route.path_template)}"


def _regressed_keys(
    regressions: tuple[Regression, ...],
) -> set[tuple[str, str, str, str | None]]:
    return {
        (r.path_template, r.method.value, r.signal_type.value, r.error_mode) for r in regressions
    }


def _cell_key(cell: CoverageCell) -> tuple[str, str, str, str | None]:
    return (
        cell.route.path_template,
        cell.route.method.value,
        cell.signal_type.value,
        cell.error_mode,
    )


def _occurrence_ref(cell: CoverageCell, root: Path) -> OccurrenceRef:
    route = cell.route
    context = (
        cell.signal_type.value
        if cell.error_mode is None
        else f"{cell.signal_type.value}[{cell.error_mode}]"
    )
    return OccurrenceRef(
        finding_identity=make_fingerprint(
            "telltale",
            route.path_template,
            route.method.value,
            cell.signal_type.value,
            cell.error_mode or "-",
        ),
        source_uri=_relative(route.source_file, root),
        locator=str(route.source_line),
        excerpt=f"{route.method.value.upper()} {route.path_template}",
        context=context,
    )


def _lane_and_reason(
    cells: list[CoverageCell],
    route_level: list[CoverageCell],
    missing_signals: list[str],
    regressed_keys: set[tuple[str, str, str, str | None]],
) -> tuple[Lane, str]:
    if any(_cell_key(c) in regressed_keys for c in cells):
        return Lane.ACT_NOW, "Act now · lost signal coverage confirmed present at the last baseline"

    ambiguous_signals = sorted(
        {c.signal_type.value for c in route_level if c.status is CoverageStatus.AMBIGUOUS}
    )
    # R16: this used to send the whole route to `review` the moment *any* signal was ambiguous,
    # which hid signal types that were confidently absent. It surfaced when HTTP
    # auto-instrumentation started making TRACE unassertable: on the real langfuse/langfuse repo
    # every route has no alert, metric or log config whatsoever — confirmed absence, a real and
    # actionable finding — plus an unknown trace answer, and all 126 collapsed to "coverage
    # could not be determined". A confirmed absence does not stop being actionable because
    # something else is unknown, so absence wins the lane and the unknown is disclosed
    # alongside it rather than replacing it.
    if missing_signals:
        reason = f"Plan · missing {', '.join(missing_signals)} coverage"
        if ambiguous_signals:
            reason += f" · {', '.join(ambiguous_signals)} coverage could not be determined"
        return Lane.PLAN, reason

    if ambiguous_signals:
        return (
            Lane.REVIEW,
            f"Review · coverage could not be determined for {', '.join(ambiguous_signals)}",
        )

    return Lane.INVENTORY, "Inventory · every signal type confirmed present"


def build_triage(
    matrix: Matrix, regressions: tuple[Regression, ...], signal_set: SignalSet, root: Path
) -> TriageResult:
    regressed_keys = _regressed_keys(regressions)

    by_route: dict[Route, list[CoverageCell]] = defaultdict(list)
    for cell in matrix.cells:
        by_route[cell.route].append(cell)

    groups: list[IssueGroup] = []
    for route, cells in by_route.items():
        route_level = [c for c in cells if c.error_mode is None]
        # R16: ABSENT specifically, not "anything not PRESENT" — an AMBIGUOUS cell is a signal
        # type whose coverage could not be determined, and calling it *missing* asserts an
        # absence the scan never established. It also leaked into the `missing_signals`
        # attribute, so a route whose trace answer was merely unknown reported "missing trace
        # coverage" to anyone reading the triage JSON.
        missing_signals = sorted(
            {c.signal_type.value for c in route_level if c.status is CoverageStatus.ABSENT}
        )
        error_modes = {c.error_mode for c in cells if c.error_mode is not None}
        lane, reason = _lane_and_reason(cells, route_level, missing_signals, regressed_keys)

        groups.append(
            IssueGroup(
                fingerprint=make_fingerprint("telltale", _operation_key(route)),
                product=ProductCode.TELLTALE,
                label=f"{route.method.value.upper()} {route.path_template}",
                lane=lane,
                reason=reason,
                occurrence_count=len(cells),
                context_count=len(error_modes) or 1,
                occurrences=[_occurrence_ref(c, root) for c in cells],
                deadline=None,
                attributes={
                    "operation_id": route.operation_id or "-",
                    "path_template": route.path_template,
                    "method": route.method.value,
                    "missing_signals": ",".join(missing_signals),
                },
            )
        )

    attributes = {}
    if not signal_set.signals:
        if signal_set.attempted_types == frozenset(SignalType):
            attributes["visibility_notice"] = _VISIBILITY_NOTICE
        elif signal_set.auto_instrumentation is not None:
            # R16: the reason TRACE cannot be asserted here is not a parse failure, so saying
            # "an input could not be parsed" would be plainly false. Name the real cause and
            # its evidence instead — the file and line that registered the instrumentation.
            found = signal_set.auto_instrumentation
            attributes["visibility_notice"] = _AUTO_INSTRUMENTED_NOTICE.format(
                library=found.library,
                evidence=f"{_relative(found.evidence_path, root)}:{found.evidence_line}",
            )
        else:
            attributes["visibility_notice"] = _COLLECTION_INCOMPLETE_NOTICE

    return TriageResult(
        product=ProductCode.TELLTALE,
        groups=groups,
        observations=len(matrix.cells),
        attributes=attributes,
    )
