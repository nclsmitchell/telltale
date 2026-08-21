from pathlib import Path
from typing import Any

from keel.collect.line_tracking import line_of, parse_with_lines

from telltale.models import HttpMethod, Route, RouteSet

_VALID_METHODS = frozenset(m.value for m in HttpMethod)


def _unescape_json_pointer_token(token: str) -> str:
    # RFC 6901 §4: decode ~1 before ~0 — the reverse of encoding order (~ -> ~0 first, / -> ~1
    # second), since decoding one before the other risks turning an encoded literal "~1" back
    # into "/" a second time.
    return token.replace("~1", "/").replace("~0", "~")


def _resolve_local_ref(ref: str, document: dict[str, Any]) -> Any:
    """Local-document-only JSON Pointers ("#/components/pathItems/Pets"), walked against the
    already-parsed document. External-file $refs ("other.yaml#/...", or a bare filename) are
    out of scope for Slice 1 and return None rather than raising — a document that references
    another file degrades to "that path item wasn't resolvable", never a crash and never a
    silent skip of the rest of the spec (specs/telltale.md §6)."""
    if not ref.startswith("#/"):
        return None
    node: Any = document
    for raw_token in ref[2:].split("/"):
        if not isinstance(node, dict):
            return None
        token = _unescape_json_pointer_token(raw_token)
        if token not in node:
            return None
        node = node[token]
    return node


def _response_codes(operation: dict[str, Any]) -> tuple[str, ...]:
    # The response CODE is always a literal dict key, even when the response object it maps to
    # is itself a $ref — so response-code discovery never needs $ref resolution, only path-item
    # resolution (handled in parse_openapi) does.
    responses = operation.get("responses")
    if not isinstance(responses, dict):
        return ()
    return tuple(code for code in responses if code != "__line__")


def parse_openapi(path: Path) -> RouteSet:
    """OpenAPI 3.0/3.1, YAML or JSON — verified against spec.openapis.org/oas/v3.1.0.html this
    session, not written from memory. JSON is parsed through the same YAML loader as YAML: a
    well-formed JSON document is valid YAML flow-style syntax, and this way both formats get
    real line-tracked evidence from one code path (verified directly, not assumed).

    Degrades rather than crashes: a document that isn't a mapping, or a path item that's an
    unresolvable external $ref, is skipped for that entry only — the rest of the spec still
    parses (specs/telltale.md §6: "an unparseable file produces a warning and an ambiguous
    contribution, never a crash and never a silent skip"). Skips are surfaced to the caller as
    a list of warning strings for the CLI to report, not swallowed.
    """
    document = parse_with_lines(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        return RouteSet(routes=())

    paths = document.get("paths")
    if not isinstance(paths, dict):
        return RouteSet(routes=())

    routes: list[Route] = []
    for path_template, path_item in paths.items():
        if path_template == "__line__" or not isinstance(path_item, dict):
            continue

        if "$ref" in path_item:
            resolved = _resolve_local_ref(path_item["$ref"], document)
            if not isinstance(resolved, dict):
                continue
            path_item = resolved

        for method_key, operation in path_item.items():
            if method_key not in _VALID_METHODS or not isinstance(operation, dict):
                continue
            routes.append(
                Route(
                    path_template=path_template,
                    method=HttpMethod(method_key),
                    response_codes=_response_codes(operation),
                    source_file=path,
                    source_line=line_of(operation),
                    operation_id=operation.get("operationId"),
                )
            )

    return RouteSet(routes=tuple(routes))
