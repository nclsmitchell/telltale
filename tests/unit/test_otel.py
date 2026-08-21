from pathlib import Path

from telltale.models import SignalType
from telltale.otel import parse_otel_collector_config


def write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content)
    return path


def test_a_trace_filter_condition_referencing_http_route_produces_a_trace_signal(
    tmp_path: Path,
) -> None:
    path = write(
        tmp_path,
        "collector.yaml",
        """
        receivers:
          otlp: {}
        processors:
          filter/http_routes:
            traces:
              span:
                - 'attributes["http.route"] == "/todos"'
        exporters:
          otlp: {}
        service:
          pipelines:
            traces:
              receivers: [otlp]
              processors: [filter/http_routes]
              exporters: [otlp]
        """,
    )

    signals = parse_otel_collector_config(path)

    assert len(signals) == 1
    signal = signals[0]
    assert signal.signal_type == SignalType.TRACE
    assert signal.route_template == "/todos"
    assert signal.status_code is None
    assert signal.evidence_path == path


def test_a_status_code_condition_is_extracted_as_a_bare_integer(tmp_path: Path) -> None:
    # http.response.status_code is int-typed in OTTL — its own semconv example value is
    # unquoted `200`, not "200" — unlike http.route/http.request.method, which are strings.
    path = write(
        tmp_path,
        "collector.yaml",
        """
        processors:
          filter:
            traces:
              span:
                - >-
                  attributes["http.route"] == "/todos" and
                  attributes["http.response.status_code"] == 500
        service:
          pipelines:
            traces:
              processors: [filter]
        """,
    )

    signals = parse_otel_collector_config(path)

    assert signals[0].status_code == "500"


def test_the_older_http_status_code_attribute_name_is_also_recognized(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "collector.yaml",
        """
        processors:
          filter:
            traces:
              span:
                - >-
                  attributes["http.route"] == "/todos" and
                  attributes["http.status_code"] == 404
        service:
          pipelines:
            traces:
              processors: [filter]
        """,
    )

    signals = parse_otel_collector_config(path)

    assert signals[0].status_code == "404"


def test_method_is_extracted_alongside_route(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "collector.yaml",
        """
        processors:
          filter:
            traces:
              span:
                - >-
                  attributes["http.route"] == "/todos" and
                  attributes["http.request.method"] == "POST"
        service:
          pipelines:
            traces:
              processors: [filter]
        """,
    )

    signals = parse_otel_collector_config(path)

    assert signals[0].route_template == "/todos"
    assert signals[0].method == "POST"


def test_the_older_http_method_attribute_name_is_also_recognized(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "collector.yaml",
        """
        processors:
          filter:
            traces:
              span:
                - 'attributes["http.route"] == "/todos" and attributes["http.method"] == "GET"'
        service:
          pipelines:
            traces:
              processors: [filter]
        """,
    )

    signals = parse_otel_collector_config(path)

    assert signals[0].method == "GET"


def test_metrics_and_logs_sections_produce_their_own_signal_types(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "collector.yaml",
        """
        processors:
          filter:
            metrics:
              datapoint:
                - 'attributes["http.route"] == "/metrics-route"'
            logs:
              log_record:
                - 'attributes["http.route"] == "/logs-route"'
        service:
          pipelines:
            metrics:
              processors: [filter]
            logs:
              processors: [filter]
        """,
    )

    signals = parse_otel_collector_config(path)

    by_type = {s.signal_type: s.route_template for s in signals}
    assert by_type == {SignalType.METRIC: "/metrics-route", SignalType.LOG: "/logs-route"}


def test_a_processor_not_wired_into_any_pipeline_is_ignored(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "collector.yaml",
        """
        processors:
          filter/unused:
            traces:
              span:
                - 'attributes["http.route"] == "/dead-config"'
        service:
          pipelines:
            traces:
              processors: [batch]
        """,
    )

    assert parse_otel_collector_config(path) == ()


def test_a_non_filter_processor_is_ignored_even_if_wired_in(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "collector.yaml",
        """
        processors:
          batch: {}
        service:
          pipelines:
            traces:
              processors: [batch]
        """,
    )

    assert parse_otel_collector_config(path) == ()


def test_a_non_equality_condition_does_not_produce_a_route(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "collector.yaml",
        """
        processors:
          filter:
            traces:
              span:
                - 'IsMatch(attributes["http.route"], "/users/.*")'
        service:
          pipelines:
            traces:
              processors: [filter]
        """,
    )

    assert parse_otel_collector_config(path) == ()


def test_missing_service_pipelines_yields_no_signals(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "collector.yaml",
        """
        processors:
          filter:
            traces:
              span:
                - 'attributes["http.route"] == "/todos"'
        """,
    )

    assert parse_otel_collector_config(path) == ()


def test_invalid_yaml_degrades_to_no_signals_not_a_crash(tmp_path: Path) -> None:
    path = write(tmp_path, "collector.yaml", "{ not: valid: [")
    assert parse_otel_collector_config(path) == ()


def test_a_condition_with_no_route_attribute_is_skipped(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "collector.yaml",
        """
        processors:
          filter:
            traces:
              span:
                - 'attributes["container.name"] == "app_1"'
        service:
          pipelines:
            traces:
              processors: [filter]
        """,
    )

    assert parse_otel_collector_config(path) == ()
