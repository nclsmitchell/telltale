import re
from importlib import resources
from pathlib import Path
from typing import Any

import yaml
from keel.collect.line_tracking import line_of, parse_with_lines

from telltale.models import Signal, SignalType
from telltale.response_code import normalize_response_code

# OTTL condition strings inside a filter processor's traces/metrics/logs sections look like
# `attributes["http.route"] == "/users/{id}"` (opentelemetry.io/docs/collector/configuration/,
# fetched live this session). Only exact-equality ("==") conditions are read — same reasoning
# as PromQL's "=" vs "=~" in promql.py: other OTTL operators (contains, matches(), !=) don't
# name a single literal value the way "==" does. The value is either a quoted string
# (http.route/http.request.method are string-typed) or a bare integer
# (http.response.status_code is int-typed — its own semconv example value is unquoted `200`).
_OTTL_EQUALITY_PATTERN = re.compile(
    r'attributes\["([A-Za-z0-9_.]+)"\]\s*==\s*(?:"((?:[^"\\]|\\.)*)"|(\d+))'
)

_SIGNAL_SECTIONS: tuple[tuple[str, SignalType], ...] = (
    ("traces", SignalType.TRACE),
    ("metrics", SignalType.METRIC),
    ("logs", SignalType.LOG),
)


def _load_attribute_names() -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    text = resources.files("telltale").joinpath("rules", "label_names.yaml").read_text()
    data = yaml.safe_load(text)
    return (
        frozenset(data.get("otel_route_attribute_names", [])),
        frozenset(data.get("otel_method_attribute_names", [])),
        frozenset(data.get("otel_status_code_attribute_names", [])),
    )


_ROUTE_ATTRIBUTE_NAMES, _METHOD_ATTRIBUTE_NAMES, _STATUS_CODE_ATTRIBUTE_NAMES = (
    _load_attribute_names()
)


def _route_method_and_status_from_condition(
    condition: str,
) -> tuple[str | None, str | None, str | None]:
    """Status-code range conditions (OTTL's equivalent of PromQL's `code=~"5.."` — e.g.
    `attributes["http.response.status_code"] >= 500`) are a deliberate, documented gap: unlike
    PromQL's one well-known regex idiom, OTTL range/class conditions have no single standard
    shape to recognize, and guessing at one risks a fabricated match. Only exact-equality
    status codes are read here; see telltale/README.md."""
    route: str | None = None
    method: str | None = None
    status_code: str | None = None
    for match in _OTTL_EQUALITY_PATTERN.finditer(condition):
        name, quoted_value, numeric_value = match.groups()
        value = quoted_value if quoted_value is not None else numeric_value
        if route is None and name in _ROUTE_ATTRIBUTE_NAMES:
            route = value
        elif method is None and name in _METHOD_ATTRIBUTE_NAMES:
            method = value
        elif status_code is None and name in _STATUS_CODE_ATTRIBUTE_NAMES and value is not None:
            status_code = normalize_response_code(value)
    return route, method, status_code


def parse_otel_collector_config(path: Path) -> tuple[Signal, ...]:
    """OTel Collector config (receivers/processors/exporters/service.pipelines — verified
    against opentelemetry.io's own docs live, not from memory). Deliberately narrow: most
    collector configs wire generic pipelines with no reference to individual application
    routes at all, and this parser produces evidence only where a `filter` processor's OTTL
    conditions actually name a route via `http.route`/`http.request.method` — a collector
    config with logs/metrics/traces pipelines but no such conditions contributes nothing,
    honestly, rather than guessing at route coverage a generic pipeline can't actually prove.

    A processor is only read if it's genuinely wired into a pipeline in `service.pipelines`
    — a `processors:` entry that's defined but never referenced by any pipeline is dead config
    that isn't actually affecting the deployed collector, and reading it would be evidence for
    something that isn't really happening.

    Degrades rather than crashes: a file that isn't valid YAML, or missing `processors`/
    `service.pipelines` entirely, produces zero signals.
    """
    try:
        document = parse_with_lines(path.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        return ()
    if not isinstance(document, dict):
        return ()

    processors = document.get("processors")
    service = document.get("service")
    if not isinstance(processors, dict) or not isinstance(service, dict):
        return ()
    pipelines = service.get("pipelines")
    if not isinstance(pipelines, dict):
        return ()

    active_names: set[str] = set()
    for pipeline in pipelines.values():
        if isinstance(pipeline, dict) and isinstance(pipeline.get("processors"), list):
            active_names.update(name for name in pipeline["processors"] if isinstance(name, str))

    signals: list[Signal] = []
    for processor_key, processor_config in processors.items():
        if (
            processor_key == "__line__"
            or processor_key not in active_names
            or processor_key.split("/", 1)[0] != "filter"
            or not isinstance(processor_config, dict)
        ):
            continue
        signals.extend(_signals_from_filter_processor(processor_config, path))

    return tuple(signals)


def _signals_from_filter_processor(config: dict[str, Any], path: Path) -> list[Signal]:
    signals: list[Signal] = []
    for section_key, signal_type in _SIGNAL_SECTIONS:
        section = config.get(section_key)
        if not isinstance(section, dict):
            continue
        section_line = line_of(section)
        for item_key, conditions in section.items():
            if item_key == "__line__" or not isinstance(conditions, list):
                continue
            for condition in conditions:
                if not isinstance(condition, str):
                    continue
                route, method, status_code = _route_method_and_status_from_condition(condition)
                if route is None:
                    continue
                signals.append(
                    Signal(
                        signal_type=signal_type,
                        name=f"filter:{section_key}.{item_key}",
                        route_template=route,
                        method=method,
                        status_code=status_code,
                        evidence_path=path,
                        # A plain YAML list of strings has no per-item line tracking (only
                        # mappings get tagged — see keel.collect.line_tracking) — this points
                        # at the enclosing traces:/metrics:/logs: block, the finest evidence
                        # available.
                        evidence_line=section_line,
                    )
                )
    return signals
