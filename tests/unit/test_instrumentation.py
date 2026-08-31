"""R16: telltale only ever read *declared* telemetry config — Prometheus rules, OTel Collector
pipelines, Grafana dashboards — and asserted route-level absence from that alone.

Reproduced live against the real langfuse/langfuse repo: it declares none of those three, so
telltale reported all 126 documented operations as having no telemetry, and the case-study
headline said exactly that. It is false. Langfuse registers a full OpenTelemetry `NodeSDK` in
`web/src/observability.config.ts` with `HttpInstrumentation` and an OTLP trace exporter, so
every one of those routes emits a server span at runtime.

specs/telltale.md DEC-02 already scoped "parse instrumentation code" for static v1; only the
config half was ever built. This closes that gap conservatively: a registered HTTP
auto-instrumentation makes TRACE *ambiguous*, not present. Marking those routes `present`
would need proof that the instrumented app is the same one the OpenAPI document describes,
which nothing here establishes — and specs/telltale.md is explicit that a false `present` is
worse than a false `absent`. Ambiguous is the state that already means "cannot assert absence."
"""

from pathlib import Path

from telltale.instrumentation import (
    detect_http_auto_instrumentation,
)

FIXTURES = Path(__file__).parent.parent / "fixtures"


def write(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_the_real_langfuse_bootstrap_shape_is_detected(tmp_path: Path) -> None:
    """Reduced from the real web/src/observability.config.ts fetched live on 2026-09-01 — the
    import list and `instrumentations` array are copied from it, not invented."""
    write(
        tmp_path,
        "observability.config.ts",
        """
        import { NodeSDK } from "@opentelemetry/sdk-node";
        import { OTLPTraceExporter } from "@opentelemetry/exporter-trace-otlp-proto";
        import { HttpInstrumentation } from "@opentelemetry/instrumentation-http";
        import { IORedisInstrumentation } from "@opentelemetry/instrumentation-ioredis";

        const sdk = new NodeSDK({
          traceExporter: new OTLPTraceExporter(),
          instrumentations: [new HttpInstrumentation(), new IORedisInstrumentation()],
        });
        sdk.start();
        """,
    )

    found = detect_http_auto_instrumentation(tmp_path)

    assert found is not None
    assert found.library == "@opentelemetry/instrumentation-http"
    assert found.evidence_path.name == "observability.config.ts"
    assert found.evidence_line > 0


def test_a_python_asgi_auto_instrumentation_is_detected(tmp_path: Path) -> None:
    write(
        tmp_path,
        "telemetry.py",
        """
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        def setup(app):
            FastAPIInstrumentor.instrument_app(app)
        """,
    )

    found = detect_http_auto_instrumentation(tmp_path)

    assert found is not None
    assert found.library == "opentelemetry.instrumentation.fastapi"


def test_a_non_http_instrumentation_alone_is_not_route_coverage(tmp_path: Path) -> None:
    """Instrumenting Redis or a database client says nothing about whether HTTP routes are
    traced. Treating it as if it did would be the false `present` this design exists to
    avoid."""
    write(
        tmp_path,
        "telemetry.ts",
        """
        import { NodeSDK } from "@opentelemetry/sdk-node";
        import { IORedisInstrumentation } from "@opentelemetry/instrumentation-ioredis";
        const sdk = new NodeSDK({ instrumentations: [new IORedisInstrumentation()] });
        """,
    )

    assert detect_http_auto_instrumentation(tmp_path) is None


def test_merely_depending_on_otel_is_not_registering_it(tmp_path: Path) -> None:
    """A package.json dependency, or an unused import, is not evidence that anything is
    actually instrumented at runtime."""
    write(
        tmp_path,
        "package.json",
        '{"dependencies": {"@opentelemetry/instrumentation-http": "^0.57.0"}}',
    )

    assert detect_http_auto_instrumentation(tmp_path) is None


def test_a_repository_with_no_instrumentation_at_all_reports_none(tmp_path: Path) -> None:
    write(tmp_path, "main.py", "def handler():\n    return {}\n")

    assert detect_http_auto_instrumentation(tmp_path) is None


def test_a_commented_out_registration_is_not_evidence(tmp_path: Path) -> None:
    write(
        tmp_path,
        "telemetry.ts",
        """
        // import { HttpInstrumentation } from "@opentelemetry/instrumentation-http";
        // new HttpInstrumentation()
        """,
    )

    assert detect_http_auto_instrumentation(tmp_path) is None
