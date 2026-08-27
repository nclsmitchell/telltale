import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import Path

from keel.finding import (
    Confidence,
    Evidence,
    Finding,
    FindingState,
    ProductCode,
    Severity,
    Verdict,
)
from keel.owner import owners_from_codeowners

from telltale import __version__ as ENGINE_VERSION  # noqa: N812
from telltale.models import CoverageCell, CoverageStatus, Matrix, Route
from telltale.regression import Regression

RULE_ID = "telltale.coverage"

# CoverageStatus is telltale's own three-state answer; Verdict is the suite-wide one. ABSENT is
# DRIFT rather than BREAK because DEC-04 already decided a missing signal is not by itself worth
# failing a check over — only *losing* confirmed coverage is (see _verdict_for below). AMBIGUOUS
# maps to UNKNOWN and never to CLEAR, which is the suite's own hard invariant: a check that
# cannot see something must say so.
_VERDICT_BY_STATUS = {
    CoverageStatus.PRESENT: Verdict.CLEAR,
    CoverageStatus.ABSENT: Verdict.DRIFT,
    CoverageStatus.AMBIGUOUS: Verdict.UNKNOWN,
}
_SEVERITY_BY_STATUS = {
    CoverageStatus.PRESENT: Severity.INFO,
    CoverageStatus.ABSENT: Severity.MEDIUM,
    CoverageStatus.AMBIGUOUS: Severity.LOW,
}
_CONFIDENCE_BY_STATUS = {
    CoverageStatus.PRESENT: Confidence.CERTAIN,
    CoverageStatus.ABSENT: Confidence.PROBABLE,
    CoverageStatus.AMBIGUOUS: Confidence.AMBIGUOUS,
}


def compute_identity(
    path_template: str, method: str, signal_type: str, error_mode: str | None
) -> str:
    """SUITE_ARCHITECTURE.md §3.1 specifies telltale's identity as "route template + method +
    signal type". `error_mode` is included as a fourth component because a route-level cell and
    a per-failure-mode cell for the same route/signal are two different findings that must not
    collide — both live in one Matrix by design (see CoverageCell's own docstring).

    Deliberately excludes `Route.source_file`/`source_line`: reformatting the OpenAPI document,
    or moving an operation within it, must not invent a new finding. Same rule and same hashed
    shape as ebb's own compute_identity.
    """
    raw = f"telltale|{path_template}|{method}|{signal_type}|{error_mode or '-'}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _subject_for(cell: CoverageCell) -> str:
    subject = f"{cell.route.method.value.upper()} {cell.route.path_template}"
    if cell.error_mode:
        subject += f" [{cell.error_mode}]"
    return subject


def _content_hash(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        # A spec file that vanished between the scan and this call — honest empty hash beats
        # crashing a whole run over one cell, matching the suite's own "a per-item failure is a
        # recorded status, never an exception that kills the batch" rule.
        return ""


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _owner_for(path: Path, root: Path) -> str | None:
    """H7: CODEOWNERS-only, no git-blame fallback — a coverage cell anchors on the route's own
    definition (a file), not a line the way ebb's occurrences do, so there is nothing for
    git-blame to attribute against."""
    owners = owners_from_codeowners(path, root)
    return owners[0] if owners else None


def _evidence_for(cell: CoverageCell, root: Path, retrieved_at: datetime) -> list[Evidence]:
    """`Finding.evidence` may never be empty — but an ABSENT cell's own `evidence` tuple *is*
    empty, because that is what absent means. The anchor used instead is the route's own
    definition in the OpenAPI document: "here is the operation we checked and found no signal
    for." That is not a new invention for this adapter — render/annotations.py's own docstring
    already settled it, saying a coverage gap "has no location of its own the way an ebb Finding
    does... the route's own definition is the closest real evidence-backed anchor available."

    A PRESENT cell carries the route anchor *and* every matched Signal's own location, so the
    reader can see both what was checked and what satisfied it.
    """
    route: Route = cell.route
    evidence = [
        Evidence(
            source_uri=_relative(route.source_file, root),
            locator=str(route.source_line),
            excerpt=f"{route.method.value.upper()} {route.path_template}",
            retrieved_at=retrieved_at,
            content_hash=_content_hash(route.source_file),
        )
    ]
    for signal in cell.evidence:
        evidence.append(
            Evidence(
                source_uri=_relative(signal.evidence_path, root),
                locator=str(signal.evidence_line),
                excerpt=signal.name,
                retrieved_at=retrieved_at,
                content_hash=_content_hash(signal.evidence_path),
            )
        )
    return evidence


def _verdict_for(cell: CoverageCell, regressed: bool) -> Verdict:
    # A regressed cell is BREAK regardless of its current status: DEC-04's whole gate is that
    # losing confirmed coverage is the failure, so that is the finding worth escalating.
    return Verdict.BREAK if regressed else _VERDICT_BY_STATUS[cell.status]


def _regressed_keys(regressions: tuple[Regression, ...]) -> set[tuple[str, str, str, str | None]]:
    return {
        (r.path_template, r.method.value, r.signal_type.value, r.error_mode) for r in regressions
    }


def to_findings(
    matrix: Matrix,
    regressions: tuple[Regression, ...],
    root: Path,
    *,
    run_id: str | None = None,
    retrieved_at: datetime | None = None,
) -> list[Finding]:
    """Maps telltale's own domain model onto the suite-wide Finding schema (keel.finding).

    telltale's Matrix/CoverageCell/Regression are unchanged and remain its real internal shape;
    this is an adapter, not a replacement. It exists because every paid feature in
    NEXT_STEPS.md §4 is a query across products, and that needs one row shape.

    `owner` resolves via CODEOWNERS against the route's own source file (H7, `keel.owner`) —
    None when no CODEOWNERS rule matches, which is a real, common outcome, not an error.
    `deadline` is always None — SUITE_ARCHITECTURE.md §3 states telltale has none. `state` is
    always NEW, matching ebb's own stateless-CLI note; real lifecycle state needs the hub's
    baselines (H6).
    """
    run_id = run_id or f"run-{uuid.uuid4()}"
    retrieved_at = retrieved_at or datetime.now(UTC)
    regressed = _regressed_keys(regressions)

    findings = []
    for cell in matrix.cells:
        key = (
            cell.route.path_template,
            cell.route.method.value,
            cell.signal_type.value,
            cell.error_mode,
        )
        is_regressed = key in regressed
        verdict = _verdict_for(cell, is_regressed)
        subject = _subject_for(cell)

        findings.append(
            Finding(
                identity=compute_identity(
                    cell.route.path_template,
                    cell.route.method.value,
                    cell.signal_type.value,
                    cell.error_mode,
                ),
                product=ProductCode.TELLTALE,
                rule_id=RULE_ID,
                subject=subject,
                severity=Severity.HIGH if is_regressed else _SEVERITY_BY_STATUS[cell.status],
                confidence=_CONFIDENCE_BY_STATUS[cell.status],
                title=_title_for(subject, cell, is_regressed),
                detail_md=_detail_md_for(cell, is_regressed),
                evidence=_evidence_for(cell, root, retrieved_at),
                owner=_owner_for(cell.route.source_file, root),
                deadline=None,
                verdict=verdict,
                state=FindingState.NEW,
                first_seen_run=run_id,
                # telltale has no versioned registry the way ebb does — its rules are the
                # matchers in code (match.py, response_code.py), so the engine version *is* the
                # rule version here. Kept as its own field rather than dropped, so a hub row
                # from telltale is shaped identically to one from ebb.
                rule_version=ENGINE_VERSION,
                engine_version=ENGINE_VERSION,
            )
        )
    return findings


def _title_for(subject: str, cell: CoverageCell, is_regressed: bool) -> str:
    signal = cell.signal_type.value
    if is_regressed:
        return f"{subject} lost {signal} coverage"
    if cell.status is CoverageStatus.PRESENT:
        return f"{subject} has {signal} coverage"
    if cell.status is CoverageStatus.ABSENT:
        return f"{subject} has no {signal} coverage"
    return f"{subject} {signal} coverage could not be determined"


def _detail_md_for(cell: CoverageCell, is_regressed: bool) -> str:
    signal = cell.signal_type.value
    if is_regressed:
        return (
            f"`{signal}` coverage was present at the merge base and is not present now. "
            "This is the condition telltale fails a check on (DEC-04) — a regression, never an "
            "absolute coverage threshold."
        )
    if cell.status is CoverageStatus.PRESENT:
        names = ", ".join(f"`{s.name}`" for s in cell.evidence)
        return f"Satisfied by {names}." if names else f"`{signal}` coverage found."
    if cell.status is CoverageStatus.ABSENT:
        return (
            f"No `{signal}` signal was found for this operation. The evidence below is the "
            "route's own definition — what was checked, not what was found."
        )
    return (
        f"A `{signal}` signal was found but could not be attributed to this operation with "
        "confidence. Reported as unknown rather than present: a false `present` is worse than a "
        "false `absent` (specs/telltale.md)."
    )
