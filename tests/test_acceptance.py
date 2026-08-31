import shutil
import warnings
from pathlib import Path

import pytest
from keel.finding import Verdict

from telltale.check import run_check, run_check_full
from telltale.findings import to_findings
from telltale.models import CoverageStatus, HttpMethod, SignalType

FIXTURE_SERVICE = Path(__file__).parent / "fixtures" / "fixture_service"


def status_of(matrix, path_template, method, signal_type, error_mode=None):  # type: ignore[no-untyped-def]
    return next(
        c.status
        for c in matrix.cells
        if c.route.path_template == path_template
        and c.route.method == method
        and c.signal_type == signal_type
        and c.error_mode == error_mode
    )


def test_fixture_service_produces_the_expected_coverage_matrix() -> None:
    """CLAUDE_CODE_PLAN.md Session 9's acceptance test, extended in Session 11 (OTel/Grafana)
    and Session 12 (the error-mode dimension): one fixture service (a small Todo API, a
    Prometheus rules file, an OTel Collector config, and a Grafana dashboard) exercises the
    full pipeline — every parser, and the matcher's three-state, method-narrowed,
    route-template-normalized, error-mode-aware logic — end to end, not each piece in
    isolation."""
    matrix = run_check(FIXTURE_SERVICE)

    routes = {(c.route.path_template, c.route.method) for c in matrix.cells}
    assert routes == {
        ("/todos", HttpMethod.GET),
        ("/todos", HttpMethod.POST),
        ("/todos/{id}", HttpMethod.GET),
        ("/todos/{id}", HttpMethod.DELETE),
        ("/healthz", HttpMethod.GET),
    }
    # 5 routes x 4 signal types (route-level) + 2 routes that individually document an error
    # code x 4 signal types: GET /todos documents "5XX", GET /todos/{id} documents "404".
    # POST /todos ("201"), DELETE /todos/{id} ("204") and GET /healthz ("200") document none —
    # error modes are per (route, method), never shared across methods on the same path.
    assert len(matrix.cells) == (5 * 4) + (2 * 4)

    # ALERT — Prometheus rules (Session 9), route-level.
    # GET /todos: TodosListGetErrorRate is scoped to method="GET" — matches.
    assert status_of(matrix, "/todos", HttpMethod.GET, SignalType.ALERT) == CoverageStatus.PRESENT
    # POST /todos: same path template, but the alert is GET-only — must not leak across
    # methods (specs/telltale.md: a false "present" is worse than a false "absent").
    assert status_of(matrix, "/todos", HttpMethod.POST, SignalType.ALERT) == CoverageStatus.ABSENT
    # /todos/{id}: TodoByIdNotFoundSpike has no method label, so it covers both GET and DELETE.
    assert (
        status_of(matrix, "/todos/{id}", HttpMethod.GET, SignalType.ALERT) == CoverageStatus.PRESENT
    )
    assert (
        status_of(matrix, "/todos/{id}", HttpMethod.DELETE, SignalType.ALERT)
        == CoverageStatus.PRESENT
    )

    # ERROR MODE — DEC-03 (Session 12). TodosListGetErrorRate's own expr scopes to
    # code=~"5.." (the standard PromQL wildcard-class idiom), which GET /todos documents as
    # "5XX" — a real match, not fixture data added just to make this pass.
    assert (
        status_of(matrix, "/todos", HttpMethod.GET, SignalType.ALERT, error_mode="5XX")
        == CoverageStatus.PRESENT
    )
    # TodoByIdNotFoundSpike's own expr scopes to code="404", which GET /todos/{id} documents
    # exactly. DELETE /todos/{id} documents only "204" (a distinct Route, its own
    # response_codes — the fixture's DELETE operation never claims to return 404), so it has
    # no error-mode cell for "404" at all, correctly: error modes are per (route, method), not
    # shared across every method on the same path template.
    assert (
        status_of(matrix, "/todos/{id}", HttpMethod.GET, SignalType.ALERT, error_mode="404")
        == CoverageStatus.PRESENT
    )
    assert not any(
        c.route.path_template == "/todos/{id}"
        and c.route.method == HttpMethod.DELETE
        and c.error_mode is not None
        for c in matrix.cells
    )

    # METRIC — Grafana dashboard (Session 11): one panel covers GET /todos only, route-level
    # (its query has no code label, so it contributes no error-mode evidence).
    assert status_of(matrix, "/todos", HttpMethod.GET, SignalType.METRIC) == CoverageStatus.PRESENT
    assert status_of(matrix, "/todos", HttpMethod.POST, SignalType.METRIC) == CoverageStatus.ABSENT
    assert (
        status_of(matrix, "/todos", HttpMethod.GET, SignalType.METRIC, error_mode="5XX")
        == CoverageStatus.ABSENT
    )

    # TRACE — OTel Collector filter processor (Session 11): covers /todos/{id}, no method
    # label, so both GET and DELETE match. Its condition has no status-code attribute, so no
    # error-mode evidence either.
    assert (
        status_of(matrix, "/todos/{id}", HttpMethod.GET, SignalType.TRACE) == CoverageStatus.PRESENT
    )
    assert (
        status_of(matrix, "/todos/{id}", HttpMethod.DELETE, SignalType.TRACE)
        == CoverageStatus.PRESENT
    )
    assert status_of(matrix, "/todos", HttpMethod.GET, SignalType.TRACE) == CoverageStatus.ABSENT
    assert (
        status_of(matrix, "/todos/{id}", HttpMethod.GET, SignalType.TRACE, error_mode="404")
        == CoverageStatus.ABSENT
    )

    # /healthz has no evidence anywhere, and documents no error code at all — every extractor
    # ran and genuinely found nothing, and there's no error-mode dimension to even ask about.
    for signal_type in SignalType:
        assert status_of(matrix, "/healthz", HttpMethod.GET, signal_type) == CoverageStatus.ABSENT
    assert not any(
        c.route.path_template == "/healthz" and c.error_mode is not None for c in matrix.cells
    )

    # LOG has a real extractor (OTel Collector filter processors can carry a logs.log_record
    # section) but the fixture's collector.yaml doesn't have one — an extractor ran across the
    # whole repo and genuinely found nothing, so every route is honestly absent, not ambiguous.
    for path_template, method in routes:
        assert status_of(matrix, path_template, method, SignalType.LOG) == CoverageStatus.ABSENT


def test_adding_a_matching_alert_flips_exactly_one_cell(tmp_path: Path) -> None:
    """specs/telltale.md §9's definition of done: "Adding an alert rule to the fixture flips
    exactly one cell from absent to present." Copies the fixture, adds one alert covering
    POST /todos (previously absent), and checks nothing else moved."""
    service = tmp_path / "service"
    shutil.copytree(FIXTURE_SERVICE, service)

    before = run_check(service)
    assert status_of(before, "/todos", HttpMethod.POST, SignalType.ALERT) == CoverageStatus.ABSENT

    (service / "prometheus" / "extra.yaml").write_text(
        """
        groups:
          - name: extra
            rules:
              - alert: TodosPostErrorRate
                expr: rate(http_requests_total{route="/todos", method="POST"}[5m]) > 0.05
        """
    )

    after = run_check(service)

    changed = [
        (c.route.path_template, c.route.method, c.signal_type, c.error_mode)
        for before_cell, c in zip(sorted_cells(before), sorted_cells(after), strict=True)
        if before_cell.status != c.status
    ]
    assert changed == [("/todos", HttpMethod.POST, SignalType.ALERT, None)]
    assert status_of(after, "/todos", HttpMethod.POST, SignalType.ALERT) == CoverageStatus.PRESENT


def sorted_cells(matrix):  # type: ignore[no-untyped-def]
    return sorted(
        matrix.cells,
        key=lambda c: (
            c.route.path_template,
            c.route.method.value,
            c.signal_type.value,
            c.error_mode or "",
        ),
    )


def write_minimal_service(tmp_path: Path) -> Path:
    service = tmp_path / "service"
    service.mkdir()
    (service / "openapi.yaml").write_text(
        'paths: {"/healthz": {"get": {"responses": {"200": {}}}}}'
    )
    return service


def test_malformed_signal_yaml_produces_unknown_never_false_absence(tmp_path: Path) -> None:
    service = write_minimal_service(tmp_path)
    (service / "rules.yaml").write_text("{ not: valid: yaml: [")

    with pytest.warns(UserWarning):
        matrix, signal_set = run_check_full(service)

    assert signal_set.attempted_types == frozenset()
    for signal_type in SignalType:
        assert (
            status_of(matrix, "/healthz", HttpMethod.GET, signal_type) is CoverageStatus.AMBIGUOUS
        )
    assert {finding.verdict for finding in to_findings(matrix, (), service)} == {Verdict.UNKNOWN}


def test_malformed_grafana_json_only_invalidates_metric_absence(tmp_path: Path) -> None:
    service = write_minimal_service(tmp_path)
    (service / "dashboard.json").write_text('{"panels": [}')

    with pytest.warns(UserWarning):
        matrix, signal_set = run_check_full(service)

    assert SignalType.METRIC not in signal_set.attempted_types
    assert (
        status_of(matrix, "/healthz", HttpMethod.GET, SignalType.METRIC) is CoverageStatus.AMBIGUOUS
    )
    for signal_type in (SignalType.ALERT, SignalType.LOG, SignalType.TRACE):
        assert status_of(matrix, "/healthz", HttpMethod.GET, signal_type) is CoverageStatus.ABSENT


def test_an_ordinary_jsonc_build_file_never_triggers_the_collection_warning(
    tmp_path: Path,
) -> None:
    """R14: reproduced live scanning the real langfuse/langfuse repo — turbo.json (a `//` line
    comment) is an ordinary build-tool file, not a Grafana dashboard, but the old strict
    json.loads pre-check treated its parse failure as a repo-wide 'coverage unknown' signal.
    A file with no `panels` key must be silently skipped like any other unrelated .json file,
    the same way an unrelated .yaml file already is."""
    service = write_minimal_service(tmp_path)
    (service / "turbo.json").write_text(
        '{\n  "tasks": {\n    "build": {\n      // a real comment\n'
        '      "outputs": []\n    }\n  }\n}'
    )

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        matrix, signal_set = run_check_full(service)

    assert SignalType.METRIC in signal_set.attempted_types
    assert status_of(matrix, "/healthz", HttpMethod.GET, SignalType.METRIC) is CoverageStatus.ABSENT


def test_collection_warning_names_the_file_without_echoing_customer_content(tmp_path: Path) -> None:
    service = write_minimal_service(tmp_path)
    secret_marker = "customer-secret-must-not-appear"
    malformed = service / "rules.yaml"
    malformed.write_text(f"{{ {secret_marker}: [")

    with pytest.warns(UserWarning) as caught:
        run_check_full(service)

    assert len(caught) == 1
    message = str(caught[0].message)
    assert str(malformed) in message
    assert secret_marker not in message


def test_confirmed_evidence_stays_present_when_another_signal_file_is_malformed(
    tmp_path: Path,
) -> None:
    service = write_minimal_service(tmp_path)
    (service / "rules.yaml").write_text(
        """
        groups:
          - name: health
            rules:
              - alert: HealthDown
                expr: up{route="/healthz"} == 0
        """
    )
    (service / "broken.yaml").write_text("{ not: valid: yaml: [")

    with pytest.warns(UserWarning):
        matrix, signal_set = run_check_full(service)

    assert SignalType.ALERT not in signal_set.attempted_types
    assert status_of(matrix, "/healthz", HttpMethod.GET, SignalType.ALERT) is CoverageStatus.PRESENT


def test_registered_http_auto_instrumentation_makes_trace_ambiguous_not_absent(
    tmp_path: Path,
) -> None:
    """R16: telltale read declared config only, so a repo that instruments in code — the real
    langfuse/langfuse shape, an OTel NodeSDK with HttpInstrumentation and no committed
    Prometheus/Grafana/Collector config — had every route reported as having no telemetry at
    all. Its routes *are* traced at runtime.

    TRACE becomes ambiguous rather than present on purpose: nothing here proves the
    instrumented app is the one the OpenAPI document describes, and specs/telltale.md holds a
    false `present` to be worse than a false `absent`. The other three signal types must be
    untouched — "nothing alerts on these routes" is still true and is the real finding."""
    service = write_minimal_service(tmp_path)
    (service / "observability.config.ts").write_text(
        'import { NodeSDK } from "@opentelemetry/sdk-node";\n'
        'import { HttpInstrumentation } from "@opentelemetry/instrumentation-http";\n'
        "const sdk = new NodeSDK({ instrumentations: [new HttpInstrumentation()] });\n"
    )

    matrix, signal_set = run_check_full(service)

    assert SignalType.TRACE not in signal_set.attempted_types
    assert (
        status_of(matrix, "/healthz", HttpMethod.GET, SignalType.TRACE) is CoverageStatus.AMBIGUOUS
    )
    for signal_type in (SignalType.ALERT, SignalType.METRIC, SignalType.LOG):
        assert status_of(matrix, "/healthz", HttpMethod.GET, signal_type) is CoverageStatus.ABSENT


def test_a_repository_with_no_instrumentation_still_claims_trace_absence(
    tmp_path: Path,
) -> None:
    """The detector must not make every repository ambiguous — LangChain, verified live, has no
    instrumentation bootstrap at all, and its TRACE absence is a real answer."""
    service = write_minimal_service(tmp_path)

    matrix, signal_set = run_check_full(service)

    assert SignalType.TRACE in signal_set.attempted_types
    assert status_of(matrix, "/healthz", HttpMethod.GET, SignalType.TRACE) is CoverageStatus.ABSENT
