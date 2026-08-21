from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class HttpMethod(StrEnum):
    """The 8 keys OpenAPI's Path Item Object recognizes as operations (spec.openapis.org
    oas/v3.1.0.html §4.8.7) — 'parameters' and other non-method keys on a Path Item are not
    operations and are skipped by the parser, not represented here."""

    GET = "get"
    PUT = "put"
    POST = "post"
    DELETE = "delete"
    OPTIONS = "options"
    HEAD = "head"
    PATCH = "patch"
    TRACE = "trace"


@dataclass(frozen=True, slots=True)
class Route:
    """One (path template, HTTP method) operation from an OpenAPI document. `response_codes`
    holds the raw response-object keys as written (e.g. "200", "5XX", "default") — stored since
    Session 9, consumed by the matcher's error-mode dimension since Session 11/12
    (telltale/response_code.py normalizes these against signal evidence)."""

    path_template: str
    method: HttpMethod
    response_codes: tuple[str, ...]
    source_file: Path
    source_line: int
    operation_id: str | None = None


@dataclass(frozen=True, slots=True)
class RouteSet:
    routes: tuple[Route, ...]


class SignalType(StrEnum):
    """The four coverage dimensions specs/telltale.md DEC-03 commits to for Slice 1. Only
    ALERT has a real extractor yet (the Prometheus rule parser) — see SignalSet.attempted_types
    for how the matcher tells "no extractor ran" apart from "extractor ran, found nothing"."""

    LOG = "log"
    METRIC = "metric"
    TRACE = "trace"
    ALERT = "alert"


@dataclass(frozen=True, slots=True)
class Signal:
    """One piece of evidence that some telemetry exists. `route_template`, when set, is the
    path-shaped value this signal's source claims to cover (e.g. a Prometheus label matcher
    value) — None means the extractor found signal but could not determine which route it
    belongs to, which the matcher must treat as not matching any route, never as matching all
    of them.

    `method`, when set, narrows a route-template match to the same HTTP method — without it,
    an alert scoped to GET /todos would also mark POST /todos "present" (same path template,
    no method to distinguish them), which is exactly the false `present` specs/telltale.md
    calls worse than a false `absent`. None means no method label was found; the matcher then
    falls back to matching on route_template alone, the best information actually available.

    `status_code`, when set, is a normalized response code or wildcard class this signal is
    scoped to (see telltale/response_code.py) — "404" or "5XX", never a raw un-normalized
    string. Powers the error-mode dimension: matched by exact string equality against a
    route's own documented code after both are normalized — a route documenting "5XX" is
    `present` only for a signal also scoped to exactly "5XX", not one scoped to the narrower
    "503" (a real, documented gap: cross-granularity matching between a wildcard class and a
    specific member code is deliberately not attempted, same conservative default as method
    narrowing's own false-present-is-worse-than-false-absent priority)."""

    signal_type: SignalType
    name: str
    route_template: str | None
    method: str | None
    status_code: str | None
    evidence_path: Path
    evidence_line: int


@dataclass(frozen=True, slots=True)
class SignalSet:
    """`attempted_types` records which SignalTypes an extractor actually ran for, independent
    of whether it found anything — this is the field that keeps a Slice 1 scan honest. Without
    it, a route with zero log/metric/trace signals (because no extractor for those exists yet)
    would be indistinguishable from a route an extractor genuinely checked and found nothing
    for; the former must be `ambiguous`, the latter `absent` (specs/telltale.md: "never claim
    coverage that does not exist... ambiguous is its own outcome")."""

    signals: tuple[Signal, ...]
    attempted_types: frozenset[SignalType]


class CoverageStatus(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True, slots=True)
class CoverageCell:
    """`error_mode` is None for a route-level cell (does this route have any signal of this
    type at all, regardless of response code — the Session 9 dimension) or a normalized 4xx/5xx
    code ("404", "5XX") for an error-mode cell (does *this documented failure* specifically
    have one — DEC-03's "actual differentiator," added Session 12). Both live in one Matrix
    rather than two separate structures, since they're the same three-state question asked at
    two granularities, not two different kinds of thing."""

    route: Route
    signal_type: SignalType
    status: CoverageStatus
    evidence: tuple[Signal, ...]
    error_mode: str | None = None


@dataclass(frozen=True, slots=True)
class Matrix:
    cells: tuple[CoverageCell, ...]
