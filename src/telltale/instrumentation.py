"""Detects HTTP auto-instrumentation registered in a repository's own code.

R16, and the second half of a decision that was only ever half-built: specs/telltale.md DEC-02
chose "Static: parse instrumentation code, OTel config, alert rules, dashboards-as-code" for
v1, and only the last three were implemented. Telltale therefore read *declared config* alone
and asserted route-level absence from it.

Reproduced live against the real langfuse/langfuse repo, which declares no Prometheus rule, no
OTel Collector pipeline and no Grafana dashboard — so telltale reported all 126 documented
operations as having no telemetry. That is false: `web/src/observability.config.ts` registers a
full OpenTelemetry `NodeSDK` with `HttpInstrumentation` and an OTLP trace exporter, so every
one of those routes emits a server span at runtime.

What this module deliberately does NOT do is mark those routes `present`. Doing so would
require establishing that the instrumented application is the same one the OpenAPI document
describes — a repository can hold several services, and nothing here proves that link.
specs/telltale.md is explicit that a false `present` is worse than a false `absent`, so a
detection here removes TRACE from `attempted_types` instead (see check.py): the existing,
already-tested mechanism whose exact meaning is "absence cannot be claimed for this type."
Routes then read `ambiguous` for TRACE while their ALERT/METRIC/LOG answers stand unchanged,
which keeps the real, defensible finding ("nothing alerts on these routes") intact.

Detection is intentionally narrow and evidence-bearing. It requires a *registration* — a
constructor call or an `instrument`/`instrument_app` call — not merely an import or a
dependency declaration, because neither of those proves anything runs. Only HTTP/web-framework
instrumentations count; instrumenting Redis or a database client says nothing about routes.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from telltale.walk import iter_readable_text_files

# Each entry is (library identifier, registration pattern). The library identifier is what gets
# reported as evidence, so it is the real package/module path a reader can go and look up, not a
# friendly label. Every pattern below requires a call, not an import.
#
# JavaScript/TypeScript: the OTel JS contrib packages are published as
# `@opentelemetry/instrumentation-<target>` and registered by constructing the exported class
# (verified against the real langfuse/langfuse bootstrap fetched live on 2026-09-01).
_JS_HTTP_INSTRUMENTATIONS = {
    "@opentelemetry/instrumentation-http": "HttpInstrumentation",
    "@opentelemetry/instrumentation-express": "ExpressInstrumentation",
    "@opentelemetry/instrumentation-koa": "KoaInstrumentation",
    "@opentelemetry/instrumentation-fastify": "FastifyInstrumentation",
    "@opentelemetry/instrumentation-hapi": "HapiInstrumentation",
    "@opentelemetry/instrumentation-nestjs-core": "NestInstrumentation",
    "@opentelemetry/instrumentation-undici": "UndiciInstrumentation",
}

# Python: the contrib distributions expose an `<Framework>Instrumentor` class whose
# `instrument()`/`instrument_app()` performs the registration.
_PY_HTTP_INSTRUMENTORS = {
    "opentelemetry.instrumentation.fastapi": "FastAPIInstrumentor",
    "opentelemetry.instrumentation.django": "DjangoInstrumentor",
    "opentelemetry.instrumentation.flask": "FlaskInstrumentor",
    "opentelemetry.instrumentation.starlette": "StarletteInstrumentor",
    "opentelemetry.instrumentation.asgi": "OpenTelemetryMiddleware",
    "opentelemetry.instrumentation.wsgi": "OpenTelemetryMiddleware",
    "opentelemetry.instrumentation.tornado": "TornadoInstrumentor",
    "opentelemetry.instrumentation.pyramid": "PyramidInstrumentor",
    "opentelemetry.instrumentation.falcon": "FalconInstrumentor",
}

_SOURCE_SUFFIXES = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py"})

# A line whose first non-space characters start a comment. Not a parser — telltale has no JS or
# Python AST pass and adding one for this would be a much larger change than the finding
# warrants — but it removes the one false-positive shape worth removing: a registration that
# someone has commented out rather than deleted.
_COMMENT_PREFIX = re.compile(r"^\s*(//|#|\*|/\*)")


@dataclass(frozen=True, slots=True)
class AutoInstrumentation:
    """One registered HTTP auto-instrumentation, with the file and line that registered it, so
    the reason TRACE became ambiguous is as evidence-backed as any finding."""

    library: str
    symbol: str
    evidence_path: Path
    evidence_line: int


def _registration_pattern(symbol: str) -> re.Pattern[str]:
    """A construction (`new HttpInstrumentation(`), a bare call (`HttpInstrumentation(`), or a
    Python instrumentor call (`FastAPIInstrumentor.instrument_app(`). Requires the opening
    parenthesis, so an import naming the same symbol never matches."""
    escaped = re.escape(symbol)
    return re.compile(rf"(?<![A-Za-z0-9_]){escaped}\s*(?:\.\s*instrument(?:_app)?\s*)?\(")


_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (library, _registration_pattern(symbol))
    for mapping in (_JS_HTTP_INSTRUMENTATIONS, _PY_HTTP_INSTRUMENTORS)
    for library, symbol in mapping.items()
)
_SYMBOLS: dict[str, str] = {**_JS_HTTP_INSTRUMENTATIONS, **_PY_HTTP_INSTRUMENTORS}


def detect_http_auto_instrumentation(root: Path) -> AutoInstrumentation | None:
    """The first registered HTTP auto-instrumentation found under `root`, or None.

    First rather than all: the caller's question is the binary "can this repository's routes be
    traced without any declared config," and one registration answers it. Returning the
    evidence rather than a bare bool is what lets the notice say *why* TRACE is ambiguous and
    point at the file, instead of asserting it.
    """
    for path, text in iter_readable_text_files(root):
        if path.suffix not in _SOURCE_SUFFIXES:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            if _COMMENT_PREFIX.match(line):
                continue
            for library, pattern in _PATTERNS:
                if pattern.search(line):
                    return AutoInstrumentation(
                        library=library,
                        symbol=_SYMBOLS[library],
                        evidence_path=path,
                        evidence_line=lineno,
                    )
    return None
