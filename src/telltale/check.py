import warnings
from pathlib import Path

import yaml
from keel.collect.line_tracking import parse_with_lines

from telltale.git_ref import checkout_ref, merge_base, toplevel
from telltale.grafana import parse_grafana_dashboard, strip_line_comments
from telltale.instrumentation import detect_http_auto_instrumentation
from telltale.match import match
from telltale.models import Matrix, Signal, SignalSet, SignalType
from telltale.openapi import parse_openapi
from telltale.otel import parse_otel_collector_config
from telltale.prometheus import parse_prometheus_rules
from telltale.walk import iter_files

# specs/telltale.md DEC-05: "Config path + autodetect... spec generation is a rabbit hole" —
# telltale only ever looks for a spec, it never generates one. Checked in this order at the
# repo root only (autodetect means "the obvious place," not a deep search).
_SPEC_CANDIDATES = (
    "openapi.yaml",
    "openapi.yml",
    "openapi.json",
    "swagger.yaml",
    "swagger.yml",
    "swagger.json",
)

# Every signal type an extractor exists for, as of this session — this is what makes a route
# genuinely `absent` (an extractor ran across the whole repo and found nothing) rather than
# `ambiguous` (no extractor for that type exists at all). Established in Session 9 for ALERT
# and unchanged in shape since: attempted-ness is a property of "does this class of extractor
# exist," not "did this particular repo happen to have a matching file."
_ATTEMPTED_TYPES = frozenset(
    {SignalType.ALERT, SignalType.METRIC, SignalType.LOG, SignalType.TRACE}
)
_YAML_SIGNAL_TYPES = frozenset(SignalType)
_JSON_SIGNAL_TYPES = frozenset({SignalType.METRIC})


class NoSpecFoundError(Exception):
    pass


class SignalCollectionWarning(UserWarning):
    """A supported signal file could not be parsed, so absence is not knowable."""


def _signal_document_is_parseable(path: Path) -> bool:
    """Validate syntax without leaking document content into the warning.

    R14: uses the exact same parser (and, for `.json`, the same `strip_line_comments` JSONC
    tolerance) that `parse_grafana_dashboard` itself uses — this pre-check exists to predict
    whether the real extractor will succeed, so it must agree with it. Strict `json.loads` used
    to gate this instead, which is *less* tolerant than the real extractor: an ordinary JSONC
    build-tool file (`turbo.json`, a tsconfig-derived config — comments, trailing commas, never
    a Grafana dashboard) failed here even though `parse_with_lines` already handles trailing
    commas natively and now handles `//` comments via `strip_line_comments` — turning one
    irrelevant file's non-failure into a repo-wide false 'coverage unknown' signal (reproduced
    live on the real langfuse/langfuse repo, see grafana.py's own R14 note).
    """
    try:
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".json":
            text = strip_line_comments(text)
        parse_with_lines(text)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        warnings.warn(
            f"{path}: supported signal input could not be parsed ({type(exc).__name__}); "
            "unproven coverage is unknown",
            SignalCollectionWarning,
            stacklevel=2,
        )
        return False
    return True


def autodetect_spec_path(root: Path) -> Path | None:
    for candidate in _SPEC_CANDIDATES:
        path = root / candidate
        if path.is_file():
            return path
    return None


def run_check_full(root: Path, spec_path: Path | None = None) -> tuple[Matrix, SignalSet]:
    """Find the spec -> parse routes -> walk the repo for Prometheus rules, OTel Collector
    config, and Grafana dashboards -> parse signals -> match. Session 9 had only the
    Prometheus/ALERT extractor; Session 11 adds OTel (LOG/METRIC/TRACE, narrow — see
    telltale/otel.py) and Grafana (METRIC). All four SignalTypes are now in
    _ATTEMPTED_TYPES. A type remains attempted only when every eligible input was parsed
    successfully; one malformed supported input makes unproven cells `ambiguous`, never
    falsely `absent`. Confirmed evidence from other valid files can still be `present`.

    Returns the `SignalSet` alongside the `Matrix` — `run_check` (below) discards it, since
    every existing caller only ever needed the match result, but `telltale.triage` needs
    `signals.signals` itself (not just what it matched to) to tell "zero telemetry configured
    anywhere in this repo" apart from "telemetry exists, just not for this route," which the
    Matrix alone can't distinguish at the whole-repo level.
    """
    root = root.resolve()
    resolved_spec = spec_path.resolve() if spec_path else autodetect_spec_path(root)
    if resolved_spec is None:
        raise NoSpecFoundError(
            f"No OpenAPI spec found at {root} (tried {', '.join(_SPEC_CANDIDATES)}). "
            "Pass --spec to point at one explicitly."
        )

    routes = parse_openapi(resolved_spec)

    signals: list[Signal] = []
    attempted_types = set(_ATTEMPTED_TYPES)
    for path in iter_files(root):
        if path == resolved_spec:
            continue
        if path.suffix in (".yaml", ".yml"):
            if not _signal_document_is_parseable(path):
                attempted_types.difference_update(_YAML_SIGNAL_TYPES)
                continue
            signals.extend(parse_prometheus_rules(path))
            signals.extend(parse_otel_collector_config(path))
        elif path.suffix == ".json":
            if not _signal_document_is_parseable(path):
                attempted_types.difference_update(_JSON_SIGNAL_TYPES)
                continue
            signals.extend(parse_grafana_dashboard(path))

    # R16, the second half of specs/telltale.md DEC-02 ("parse instrumentation code", chosen
    # for v1 but never built): a repository can register HTTP auto-instrumentation in its own
    # code and declare no telemetry config at all, in which case its routes genuinely are
    # traced at runtime and claiming TRACE absence is simply wrong — reproduced live against
    # the real langfuse/langfuse repo, where it made every one of 126 operations read as having
    # no telemetry. Dropping TRACE from attempted_types reuses the mechanism whose meaning is
    # already exactly "absence cannot be claimed for this type", so unproven TRACE cells become
    # `ambiguous` while ALERT/METRIC/LOG keep their real answers. Deliberately not `present`:
    # see telltale/instrumentation.py's own module docstring for why that would need a link
    # between the instrumented app and this OpenAPI document that nothing here establishes.
    auto_instrumentation = detect_http_auto_instrumentation(root)
    if auto_instrumentation is not None:
        attempted_types.discard(SignalType.TRACE)

    signal_set = SignalSet(
        signals=tuple(signals),
        attempted_types=frozenset(attempted_types),
        auto_instrumentation=auto_instrumentation,
    )
    return match(routes, signal_set), signal_set


def run_check(root: Path, spec_path: Path | None = None) -> Matrix:
    """Every existing caller's own entry point, unchanged in behavior — a thin wrapper over
    `run_check_full` that keeps its historical `Matrix`-only return shape."""
    matrix, _signal_set = run_check_full(root, spec_path)
    return matrix


def run_check_at_merge_base(root: Path, ref: str, spec_path: Path | None = None) -> Matrix:
    """Runs the full pipeline against the merge-base commit of the current checkout and `ref`
    — DEC-04: "fail on regression... vs the merge base," not vs `ref`'s current tip, which can
    have moved since a PR branched. Uses a real temporary git worktree (telltale/git_ref.py) so
    the walker sees exactly what a normal checkout would; never touches the caller's own
    working tree or index.

    `root` may be any subdirectory of a larger repository (e.g. `telltale check apps/telltale`
    inside a monorepo, exactly the shape this repo's own CI would use) — `git worktree add`
    always materializes the *whole* repository, never a subtree, so the offset between `root`
    and the repo's toplevel is computed once and re-applied inside the new worktree. Caught
    before shipping, not after: an earlier version of this function scanned the worktree's own
    root regardless of where `root` actually was, which happened to work only because every
    test so far had `root` equal to the repo's toplevel.
    """
    root = root.resolve()
    repo_root = toplevel(root)
    offset = root.relative_to(repo_root)
    base_commit = merge_base(root, ref)
    with checkout_ref(root, base_commit) as worktree_toplevel:
        worktree_root = worktree_toplevel / offset
        relative_spec = None
        if spec_path is not None:
            try:
                relative_spec = worktree_root / spec_path.resolve().relative_to(root)
            except ValueError:
                # spec_path isn't inside root at all (an unusual, explicit --spec pointing
                # elsewhere) — nothing sensible to resolve inside the worktree, so fall back
                # to autodetection there instead of guessing at a path that can't exist.
                relative_spec = None
        return run_check(worktree_root, spec_path=relative_spec)
