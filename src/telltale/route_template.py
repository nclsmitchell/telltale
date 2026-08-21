import re

# {param} (OpenAPI's own convention) and :param (the common alternative used by many web
# frameworks' Prometheus/OTel instrumentation) collapse to the same placeholder token.
_PARAM_PATTERN = re.compile(r"\{[^{}]+\}|:[A-Za-z_][A-Za-z0-9_]*")


def normalize_path_template(template: str) -> str:
    """So "/users/{id}" and "/users/:id" compare equal. Exact match only after normalizing —
    no fuzzy scoring, no substring matching. specs/telltale.md's explicit priority: a false
    `present` is worse than a false `absent`, so a route-template convention this doesn't
    recognize just fails to match rather than guessing at a partial one."""
    collapsed = _PARAM_PATTERN.sub("{}", template)
    return collapsed.rstrip("/") or "/"
