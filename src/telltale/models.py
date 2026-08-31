from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from telltale.instrumentation import AutoInstrumentation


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
    """`attempted_types` records which SignalTypes were collected completely enough to assert
    absence. A type is omitted when no extractor exists or any eligible input failed to parse.
    Confirmed signals may still prove individual cells present despite an incomplete type; an
    unmatched cell is then `ambiguous`, never falsely `absent` (specs/telltale.md: "never claim
    coverage that does not exist... ambiguous is its own outcome")."""

    signals: tuple[Signal, ...]
    attempted_types: frozenset[SignalType]
    auto_instrumentation: "AutoInstrumentation | None" = None
    """The registered HTTP auto-instrumentation that made TRACE unassertable, if one was found
    (R16). `attempted_types` records *that* a type cannot be asserted; this records *why*, for
    the one cause that is not a parse failure — without it the triage notice would tell a
    reader "an input could not be parsed" when nothing failed to parse at all. Optional and
    defaulted so every existing construction of this dataclass stays valid."""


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
