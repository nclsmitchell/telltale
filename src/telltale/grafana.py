from pathlib import Path
from typing import Any

import yaml
from keel.collect.line_tracking import line_of, parse_with_lines

from telltale.models import Signal, SignalType
from telltale.promql import route_method_and_status_from_promql


def strip_line_comments(text: str) -> str:
    """Blanks a `//`-to-end-of-line comment wherever it appears outside a string literal,
    replacing it with spaces rather than deleting the line so line numbers stay stable for
    parse_with_lines' own line-tracking evidence.

    R14: reproduced live scanning the real langfuse/langfuse repo — `turbo.json` and a
    tsconfig-derived `nextjs.json` are ordinary JSONC build-tool files (comments, trailing
    commas), not Grafana dashboards, but strict JSON parsing choked on the comment and the
    caller (check.py's own pre-check) turned that one irrelevant file's failure into a
    repo-wide "coverage unknown" signal. This handles exactly the one construct observed live
    — `//` line comments — not a general JSON5/JSONC implementation; trailing commas need no
    help, since parse_with_lines' own YAML-flow grammar already tolerates them (confirmed live
    against the real `nextjs.json`)."""
    out: list[str] = []
    in_string = False
    escaped = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                out.append(" ")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def parse_grafana_dashboard(path: Path) -> tuple[Signal, ...]:
    """Grafana dashboard JSON ("dashboards as code"), verified against two real public
    dashboards fetched live this session (grafana/grafana's own dev-dashboards and nginx's
    published exporter dashboard) — both the modern flat `panels[]` shape and the legacy
    `rows[].panels[]` shape use `targets[].expr` for a Prometheus-backed panel's query string.
    Only Prometheus-shaped targets are read — specs/telltale.md DEC-01 commits to OTel +
    Prometheus as the v1 telemetry stack, so a non-Prometheus datasource's query language is
    out of scope. An `expr` field alone isn't enough to tell: Loki's query field is also named
    `expr`, and LogQL's `{label="value"}` stream selector is close enough to a PromQL selector
    that a Loki panel's own labels (e.g. a `route="..."` stream label) could otherwise be
    misread as real route evidence — the exact false `present` specs/telltale.md calls worse
    than a false `absent` (found by building this parser's own golden-corpus decoy fixture,
    verified against a real Loki dashboard fetched live, not merely reasoned about). A `type`
    on the target's or panel's own `datasource` object naming anything other than "prometheus"
    is skipped (`_is_explicitly_non_prometheus`). No `datasource` at all — the legacy
    `"${DS_XXX}"` template-variable shape older exported dashboards use, which would require
    resolving against the document's own `__inputs` to know for sure — still reads `expr` as
    PromQL: a known, narrower remaining gap, not a silent one.

    A panel visualizing a metric is read as METRIC-type evidence: someone built a dashboard
    around it, the same kind of "this is being watched" signal an alert rule represents for
    ALERT, just without an alerting threshold attached.

    Parsed through the same line-tracking YAML loader the OpenAPI parser uses, not plain
    json.loads — verified directly (not assumed) that well-formed JSON parses identically
    either way, and this way evidence_line is real instead of a placeholder. `strip_line_
    comments` runs first so a hand-edited dashboard carrying a `//` comment still reads
    correctly, matching parse_with_lines' own existing tolerance for JSONC's other common
    extension (trailing commas, already valid YAML flow-mapping/sequence syntax).

    Degrades rather than crashes: a file that isn't valid JSON, or whose top level has no
    `panels` list at all, produces zero signals for this file.
    """
    try:
        document = parse_with_lines(strip_line_comments(path.read_text(encoding="utf-8")))
    except yaml.YAMLError:
        return ()
    if not isinstance(document, dict):
        return ()

    top_level_panels = document.get("panels")
    if not isinstance(top_level_panels, list):
        return ()

    signals: list[Signal] = []
    for panel in top_level_panels:
        signals.extend(_signals_from_panel(panel, path))
        # Legacy schema: a "row" panel nests its real panels one level deeper.
        if isinstance(panel, dict) and isinstance(panel.get("panels"), list):
            for nested in panel["panels"]:
                signals.extend(_signals_from_panel(nested, path))

    return tuple(signals)


def _is_explicitly_non_prometheus(datasource: Any) -> bool:
    # The modern per-target/per-panel shape (`{"type": "...", "uid": "..."}` — verified against
    # a real exported dashboard fetched live this session) says unambiguously which datasource
    # plugin owns a query. Loki's own query field is *also* named "expr" and its LogQL stream
    # selector (`{job="x", route="/y"}`) is syntactically close enough to a PromQL selector that
    # promql.py's regex cannot tell the two apart — without this check, a Loki panel's `route=`
    # label would be misread as real PromQL route evidence, exactly the false `present`
    # specs/telltale.md calls worse than a false `absent`.
    return isinstance(datasource, dict) and datasource.get("type") not in (None, "prometheus")


def _signals_from_panel(panel: Any, path: Path) -> list[Signal]:
    if not isinstance(panel, dict):
        return []
    targets = panel.get("targets")
    if not isinstance(targets, list):
        return []
    if _is_explicitly_non_prometheus(panel.get("datasource")):
        return []

    panel_title = panel.get("title")
    signals = []
    for target in targets:
        if not isinstance(target, dict):
            continue
        if _is_explicitly_non_prometheus(target.get("datasource")):
            continue
        expr = target.get("expr")
        if not isinstance(expr, str):
            continue
        route_template, method, status_code = route_method_and_status_from_promql(expr)
        name = str(panel_title) if panel_title else f"panel:{target.get('refId', '?')}"
        signals.append(
            Signal(
                signal_type=SignalType.METRIC,
                name=name,
                route_template=route_template,
                method=method,
                status_code=status_code,
                evidence_path=path,
                evidence_line=line_of(target),
            )
        )
    return signals
