import re
from importlib import resources

import yaml

from telltale.response_code import normalize_response_code

# A PromQL instant-vector selector: an optional metric name followed by {label matchers}.
# prometheus.io/docs/prometheus/latest/querying/basics/, fetched live this session — not a
# full PromQL parser (that's out of scope, same "good enough" call ebb's detectors made about
# full AST parsing), just enough to find selector blocks inside an expr string. The body is a
# quoted-string-or-plain-char alternation, not a plain [^{}]* — a label VALUE can itself
# contain braces (a route template like "/users/{id}" is exactly this case), and a naive
# brace-class match ends the selector at that inner '{', truncating the value. Treating quoted
# strings as one opaque token keeps braces inside them from being mistaken for selector
# boundaries. Caught by a real test using a realistic route value, not spotted by inspection.
_SELECTOR_PATTERN = re.compile(r'\{((?:"(?:[^"\\]|\\.)*"|[^{}"])*)\}')
# label_name <op> "value" within a selector block. For route/method, only "=" (exact match) is
# usable — "=~" matches a regex, not a literal path, so extracting its raw string would
# misrepresent what the rule actually asserts. "!=" / "!~" exclude a value, they don't name
# one. All are still valid PromQL; only "=" produces a candidate route/method.
_LABEL_MATCHER_PATTERN = re.compile(
    r'([A-Za-z_][A-Za-z0-9_]*)\s*(=~|!~|=|!=)\s*"((?:[^"\\]|\\.)*)"'
)
# The one regex shape treated as meaningful for status codes specifically: PromQL's own
# `code=~"5.."`-style convention for "the 5xx class" is not a fuzzy pattern being guessed at —
# it's the standard, widely-used idiom for exactly this, and OpenAPI's "5XX" documents the same
# concept. Nothing broader than this exact two-dot shape is interpreted.
_WILDCARD_CLASS_REGEX = re.compile(r"^([1-5])\.\.$")


def _load_label_names() -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    text = resources.files("telltale").joinpath("rules", "label_names.yaml").read_text()
    data = yaml.safe_load(text)
    return (
        frozenset(data.get("route_label_names", [])),
        frozenset(data.get("method_label_names", [])),
        frozenset(data.get("status_code_label_names", [])),
    )


_ROUTE_LABEL_NAMES, _METHOD_LABEL_NAMES, _STATUS_CODE_LABEL_NAMES = _load_label_names()


def _status_code_from_matcher(op: str, value: str) -> str | None:
    if op == "=":
        return normalize_response_code(value)
    if op == "=~":
        wildcard = _WILDCARD_CLASS_REGEX.match(value)
        if wildcard:
            return normalize_response_code(f"{wildcard.group(1)}XX")
    return None


def route_method_and_status_from_promql(expr: str) -> tuple[str | None, str | None, str | None]:
    """Returns (route_template, method, status_code) — each None if no recognized matcher was
    found for it. Shared by the Prometheus alerting-rule parser and the Grafana dashboard
    parser: both are ultimately reading PromQL selector syntax out of a string field (`expr:`
    for an alert rule, `targets[].expr` for a Prometheus-backed panel), just from different
    container formats."""
    route_template: str | None = None
    method: str | None = None
    status_code: str | None = None
    for selector_match in _SELECTOR_PATTERN.finditer(expr):
        for label_match in _LABEL_MATCHER_PATTERN.finditer(selector_match.group(1)):
            name, op, value = label_match.groups()
            if status_code is None and name in _STATUS_CODE_LABEL_NAMES:
                status_code = _status_code_from_matcher(op, value)
            if op != "=":
                continue
            if route_template is None and name in _ROUTE_LABEL_NAMES:
                route_template = value
            elif method is None and name in _METHOD_LABEL_NAMES:
                method = value
    return route_template, method, status_code
