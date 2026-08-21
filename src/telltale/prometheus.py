from pathlib import Path
from typing import Any

import yaml
from keel.collect.line_tracking import line_of, parse_with_lines

from telltale.models import Signal, SignalType
from telltale.promql import route_method_and_status_from_promql


def parse_prometheus_rules(path: Path) -> tuple[Signal, ...]:
    """groups[].rules[] (prometheus.io/docs/prometheus/latest/configuration/alerting_rules/,
    fetched live this session). Only entries with an `alert:` key become Signals — `record:`
    entries are recording rules, not alerts, and specs/telltale.md's four signal dimensions
    (log/metric/trace/alert) don't have a place for "recording rule" as its own thing.

    Degrades rather than crashes: a file that isn't valid YAML, or whose top level isn't the
    expected groups/rules shape, produces zero signals for this file rather than raising —
    the caller (walk-driven multi-file scan) is what decides whether that's worth a warning.
    """
    try:
        document = parse_with_lines(path.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        return ()
    if not isinstance(document, dict):
        return ()

    groups = document.get("groups")
    if not isinstance(groups, list):
        return ()

    signals: list[Signal] = []
    for group in groups:
        if not isinstance(group, dict):
            continue
        rules = group.get("rules")
        if not isinstance(rules, list):
            continue
        for rule in rules:
            signal = _signal_from_rule(rule, path)
            if signal is not None:
                signals.append(signal)

    return tuple(signals)


def _signal_from_rule(rule: Any, path: Path) -> Signal | None:
    if not isinstance(rule, dict) or "alert" not in rule:
        return None
    expr = rule.get("expr")
    route_template, method, status_code = (
        route_method_and_status_from_promql(expr) if isinstance(expr, str) else (None, None, None)
    )
    return Signal(
        signal_type=SignalType.ALERT,
        name=str(rule["alert"]),
        route_template=route_template,
        method=method,
        status_code=status_code,
        evidence_path=path,
        evidence_line=line_of(rule),
    )
