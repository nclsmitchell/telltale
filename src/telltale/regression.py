from dataclasses import dataclass
from pathlib import Path

from telltale.models import CoverageCell, CoverageStatus, HttpMethod, Matrix, SignalType

# Routes are compared by their logical identity, not object identity: `before` and `after`
# come from two separate checkouts (different temp directories, different Route.source_file
# values even for "the same" route), so comparing Route objects directly would never match
# anything. (path_template, method) is what actually names a route across two states of the
# same spec.
_RouteKey = tuple[str, HttpMethod]
_CellKey = tuple[_RouteKey, SignalType, str | None]


@dataclass(frozen=True, slots=True)
class Regression:
    """A cell that was PRESENT at the base ref and is not PRESENT (ABSENT or AMBIGUOUS) now.
    Only PRESENT -> not-PRESENT counts — DEC-04's "fail on regression" is about losing
    confirmed coverage, not about ABSENT/AMBIGUOUS shuffling between each other, neither of
    which represents signal that was ever actually there.

    `route_source_file`/`route_source_line` come from the `after` cell's Route — the route's
    location in the OpenAPI document as it exists right now (HEAD), not at the merge base.
    That's the file a PR reviewer actually has open, and what a GitHub Actions annotation
    (render/annotations.py) needs to point at; a coverage regression has no "location" of its
    own the way an ebb Finding does (a model-id string at a specific line), so the route's own
    definition is the closest real evidence-backed anchor available."""

    path_template: str
    method: HttpMethod
    signal_type: SignalType
    error_mode: str | None
    before: CoverageStatus
    after: CoverageStatus
    route_source_file: Path
    route_source_line: int


def _key(cell: CoverageCell) -> _CellKey:
    return (cell.route.path_template, cell.route.method), cell.signal_type, cell.error_mode


def compute_regressions(before: Matrix, after: Matrix) -> tuple[Regression, ...]:
    """Pure: (Matrix, Matrix) -> Regression list. No I/O, no git — this only compares two
    already-computed matrices. A route present in `before` but entirely absent from `after`
    (the operation was removed from the spec) produces no regression here: that is a spec
    change, not a coverage loss, and specs/telltale.md's error-mode dimension already treats a
    route's own existence as the OpenAPI parser's concern, not the matcher's or this module's.
    """
    before_by_key = {_key(cell): cell.status for cell in before.cells}

    regressions = []
    for cell in after.cells:
        was = before_by_key.get(_key(cell))
        if was == CoverageStatus.PRESENT and cell.status != CoverageStatus.PRESENT:
            regressions.append(
                Regression(
                    path_template=cell.route.path_template,
                    method=cell.route.method,
                    signal_type=cell.signal_type,
                    error_mode=cell.error_mode,
                    before=was,
                    after=cell.status,
                    route_source_file=cell.route.source_file,
                    route_source_line=cell.route.source_line,
                )
            )
    return tuple(regressions)
