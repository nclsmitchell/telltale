from pathlib import Path

from telltale.regression import Regression


def _escape_data(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(text: str) -> str:
    # Same as _escape_data, plus : and , — those are structurally significant in the
    # `key=value,key=value` property list. Matches @actions/core's escapeData/escapeProperty
    # exactly (verified against actions/toolkit's own source, same contract ebb's own
    # render/annotations.py already verified this session's predecessor did).
    return _escape_data(text).replace(":", "%3A").replace(",", "%2C")


def render_annotations(regressions: tuple[Regression, ...], root: Path) -> str:
    """GitHub workflow-command syntax (`::error file=...,line=...::message`) — same
    zero-extra-permission mechanism as apps/ebb/src/ebb/render/annotations.py. Only regressions
    get annotated, never the whole coverage matrix: a coverage gap that already existed at the
    merge base isn't new information for this PR, and (unlike an ebb Finding) a `CoverageCell`
    has no single file:line of its own to point at anyway — a regression's `route_source_file`/
    `route_source_line` (the route's OpenAPI definition, as of HEAD) is the only evidence-backed
    anchor available (see Regression's own docstring). Always `error`, never `warning`/`notice`:
    DEC-04 already decided a regression is worth failing the check over, so there is no lower
    severity to annotate at.

    `root` is the scan root (the same path `telltale check` was given) — Route.source_file is
    always an absolute path (telltale/check.py resolves it before parsing), and GitHub only
    matches an annotation's `file=` to a line in the PR diff when it's repo-relative.
    """
    lines = []
    for regression in regressions:
        try:
            file_prop = str(regression.route_source_file.relative_to(root))
        except ValueError:
            file_prop = str(regression.route_source_file)

        title = _escape_property(f"telltale: {regression.signal_type.value} coverage regressed")
        route_desc = f"{regression.method.value.upper()} {regression.path_template}"
        if regression.error_mode:
            route_desc += f" [{regression.error_mode}]"
        message = _escape_data(
            f"{route_desc}: {regression.signal_type.value} coverage went from "
            f"{regression.before.value} to {regression.after.value} since the merge base."
        )
        lines.append(
            f"::error file={_escape_property(file_prop)},line={regression.route_source_line},"
            f"title={title}::{message}"
        )
    return "\n".join(lines) + ("\n" if lines else "")
