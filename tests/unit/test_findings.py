from pathlib import Path

from keel.finding import Confidence, ProductCode, Severity, Verdict

from telltale.findings import compute_identity, to_findings
from telltale.models import (
    CoverageCell,
    CoverageStatus,
    HttpMethod,
    Matrix,
    Route,
    Signal,
    SignalType,
)
from telltale.regression import Regression

ROOT = Path("/repo")


def make_route(
    path_template: str = "/todos",
    method: HttpMethod = HttpMethod.GET,
    source_line: int = 12,
    root: Path = ROOT,
) -> Route:
    return Route(
        path_template=path_template,
        method=method,
        response_codes=("200", "404"),
        source_file=root / "openapi.yaml",
        source_line=source_line,
    )


def make_signal(name: str = "TodoAlert") -> Signal:
    return Signal(
        signal_type=SignalType.ALERT,
        name=name,
        route_template="/todos",
        method=None,
        status_code=None,
        evidence_path=ROOT / "rules.yaml",
        evidence_line=7,
    )


def make_cell(
    status: CoverageStatus = CoverageStatus.ABSENT,
    *,
    route: Route | None = None,
    error_mode: str | None = None,
    evidence: tuple[Signal, ...] = (),
) -> CoverageCell:
    return CoverageCell(
        route=route or make_route(),
        signal_type=SignalType.ALERT,
        status=status,
        evidence=evidence,
        error_mode=error_mode,
    )


def make_regression(path_template: str = "/todos", error_mode: str | None = None) -> Regression:
    return Regression(
        path_template=path_template,
        method=HttpMethod.GET,
        signal_type=SignalType.ALERT,
        error_mode=error_mode,
        before=CoverageStatus.PRESENT,
        after=CoverageStatus.ABSENT,
        route_source_file=ROOT / "openapi.yaml",
        route_source_line=12,
    )


# --- identity: the property SUITE_ARCHITECTURE.md §3.1 demands -----------------------------


def test_identity_survives_the_route_moving_in_the_document() -> None:
    """ "Reformat the input, identity is unchanged" — a route sliding down the OpenAPI file must
    not invent a brand-new finding, or every run shows spurious "new" and users disable it."""
    before = to_findings(Matrix(cells=(make_cell(route=make_route(source_line=12)),)), (), ROOT)
    after = to_findings(Matrix(cells=(make_cell(route=make_route(source_line=480)),)), (), ROOT)

    assert before[0].identity == after[0].identity


def test_identity_changes_when_the_route_template_changes() -> None:
    """ "Change the meaning, identity changes"."""
    a = compute_identity("/todos", "get", "alert", None)
    b = compute_identity("/todos/{id}", "get", "alert", None)

    assert a != b


def test_identity_separates_method_signal_type_and_error_mode() -> None:
    base = compute_identity("/todos", "get", "alert", None)

    assert base != compute_identity("/todos", "post", "alert", None)
    assert base != compute_identity("/todos", "get", "metric", None)
    # A route-level cell and a per-failure-mode cell for the same route/signal are two
    # different findings and must never collide.
    assert base != compute_identity("/todos", "get", "alert", "404")


# --- the evidence-never-empty problem ------------------------------------------------------


def test_an_absent_cell_still_carries_evidence_anchored_at_the_route() -> None:
    """Finding.evidence may never be empty, but an ABSENT cell has no signals by definition.
    The route's own definition is the anchor: what was checked, not what was found."""
    findings = to_findings(Matrix(cells=(make_cell(CoverageStatus.ABSENT),)), (), ROOT)

    evidence = findings[0].evidence
    assert len(evidence) == 1
    assert evidence[0].source_uri == "openapi.yaml"
    assert evidence[0].locator == "12"
    assert evidence[0].excerpt == "GET /todos"


def test_a_present_cell_carries_the_route_and_every_matched_signal() -> None:
    cell = make_cell(CoverageStatus.PRESENT, evidence=(make_signal("A"), make_signal("B")))

    findings = to_findings(Matrix(cells=(cell,)), (), ROOT)

    sources = [(e.source_uri, e.excerpt) for e in findings[0].evidence]
    assert sources == [
        ("openapi.yaml", "GET /todos"),
        ("rules.yaml", "A"),
        ("rules.yaml", "B"),
    ]


# --- verdict mapping ------------------------------------------------------------------------


def test_present_is_clear() -> None:
    findings = to_findings(Matrix(cells=(make_cell(CoverageStatus.PRESENT),)), (), ROOT)

    assert findings[0].verdict is Verdict.CLEAR
    assert findings[0].severity is Severity.INFO
    assert findings[0].confidence is Confidence.CERTAIN


def test_absent_is_drift_not_break() -> None:
    """DEC-04: a missing signal is not by itself worth failing a check over."""
    findings = to_findings(Matrix(cells=(make_cell(CoverageStatus.ABSENT),)), (), ROOT)

    assert findings[0].verdict is Verdict.DRIFT


def test_ambiguous_is_unknown_and_never_clear() -> None:
    """The suite's hard invariant: a check that cannot see something says so."""
    findings = to_findings(Matrix(cells=(make_cell(CoverageStatus.AMBIGUOUS),)), (), ROOT)

    assert findings[0].verdict is Verdict.UNKNOWN
    assert findings[0].verdict is not Verdict.CLEAR
    assert findings[0].confidence is Confidence.AMBIGUOUS
    assert "collection was incomplete" in findings[0].detail_md
    assert "signal was found" not in findings[0].detail_md


def test_a_regressed_cell_is_break() -> None:
    findings = to_findings(
        Matrix(cells=(make_cell(CoverageStatus.ABSENT),)), (make_regression(),), ROOT
    )

    assert findings[0].verdict is Verdict.BREAK
    assert findings[0].severity is Severity.HIGH
    assert "lost alert coverage" in findings[0].title


def test_a_regression_for_a_different_route_does_not_mark_this_cell() -> None:
    findings = to_findings(
        Matrix(cells=(make_cell(CoverageStatus.ABSENT),)),
        (make_regression(path_template="/other"),),
        ROOT,
    )

    assert findings[0].verdict is Verdict.DRIFT


def test_a_regression_for_a_different_error_mode_does_not_mark_the_route_level_cell() -> None:
    findings = to_findings(
        Matrix(cells=(make_cell(CoverageStatus.ABSENT, error_mode=None),)),
        (make_regression(error_mode="404"),),
        ROOT,
    )

    assert findings[0].verdict is Verdict.DRIFT


# --- schema conformance ---------------------------------------------------------------------


def test_findings_are_tagged_as_telltale_with_no_deadline_and_no_owner() -> None:
    findings = to_findings(Matrix(cells=(make_cell(),)), (), ROOT)

    f = findings[0]
    assert f.product is ProductCode.TELLTALE
    assert f.rule_id == "telltale.coverage"
    assert f.deadline is None  # SUITE_ARCHITECTURE.md §3: telltale has no deadlines
    assert f.owner is None  # no CODEOWNERS file at this fixture root


def test_owner_resolves_via_codeowners_at_the_routes_source_file(tmp_path: Path) -> None:
    """H7: telltale gets CODEOWNERS attribution the same way ebb already does, anchored on the
    route's own source file — a real repo, a real rule, a real match."""
    (tmp_path / "CODEOWNERS").write_text("openapi.yaml @api-team\n")

    findings = to_findings(
        Matrix(cells=(make_cell(route=make_route(root=tmp_path)),)), (), tmp_path
    )

    assert findings[0].owner == "@api-team"


def test_one_run_id_is_shared_across_every_finding_from_one_call() -> None:
    matrix = Matrix(
        cells=(
            make_cell(route=make_route("/a")),
            make_cell(route=make_route("/b")),
        )
    )

    findings = to_findings(matrix, (), ROOT)

    assert len({f.first_seen_run for f in findings}) == 1


def test_error_mode_appears_in_the_subject() -> None:
    findings = to_findings(Matrix(cells=(make_cell(error_mode="404"),)), (), ROOT)

    assert findings[0].subject == "GET /todos [404]"


def test_an_empty_matrix_yields_no_findings() -> None:
    assert to_findings(Matrix(cells=()), (), ROOT) == []
