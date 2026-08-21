from pathlib import Path

from telltale.grafana import parse_grafana_dashboard
from telltale.models import SignalType


def write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content)
    return path


def test_parses_a_modern_flat_panel_with_a_prometheus_target(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "title": "Todo Service",
          "panels": [
            {
              "id": 1,
              "title": "Todos GET rate",
              "targets": [
                {
                  "expr": "rate(http_requests_total{route=\\"/todos\\", method=\\"GET\\"}[5m])",
                  "refId": "A"
                }
              ]
            }
          ]
        }
        """,
    )

    signals = parse_grafana_dashboard(path)

    assert len(signals) == 1
    signal = signals[0]
    assert signal.signal_type == SignalType.METRIC
    assert signal.name == "Todos GET rate"
    assert signal.route_template == "/todos"
    assert signal.method == "GET"
    assert signal.status_code is None
    assert signal.evidence_path == path


def test_a_status_code_is_extracted_from_the_panel_query(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "panels": [
            {
              "title": "Todos error rate",
              "targets": [
                {"expr": "rate(http_requests_total{route=\\"/todos\\", code=\\"500\\"}[5m])"}
              ]
            }
          ]
        }
        """,
    )

    signals = parse_grafana_dashboard(path)

    assert signals[0].status_code == "500"


def test_parses_a_legacy_rows_of_panels_dashboard(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "rows": [
            {
              "panels": [
                {
                  "title": "Healthz",
                  "targets": [{"expr": "up{route=\\"/healthz\\"}", "refId": "A"}]
                }
              ]
            }
          ],
          "panels": []
        }
        """,
    )

    signals = parse_grafana_dashboard(path)

    # The legacy top-level "rows" key isn't read at all — only "panels" (which is empty here).
    # This fixture exists to prove that shape doesn't crash the parser, not that it's supported;
    # see test_a_row_panel_nests_its_real_panels for the shape this parser DOES support.
    assert signals == ()


def test_a_row_panel_nests_its_real_panels(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "panels": [
            {
              "type": "row",
              "collapsed": true,
              "panels": [
                {
                  "title": "Healthz",
                  "targets": [{"expr": "up{route=\\"/healthz\\"}", "refId": "A"}]
                }
              ]
            }
          ]
        }
        """,
    )

    signals = parse_grafana_dashboard(path)

    assert len(signals) == 1
    assert signals[0].route_template == "/healthz"


def test_a_non_prometheus_target_with_no_expr_is_skipped(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "panels": [
            {
              "title": "Loki logs",
              "targets": [{"datasource": {"type": "loki"}, "refId": "A"}]
            }
          ]
        }
        """,
    )

    assert parse_grafana_dashboard(path) == ()


def test_a_loki_target_with_a_route_shaped_label_is_not_misread_as_promql(tmp_path: Path) -> None:
    # A real Loki panel's query field is also named "expr", and LogQL's stream selector
    # ({label="value"}) is syntactically close enough to PromQL that this label would otherwise
    # be picked up as real route evidence — a false `present`, the exact risk this test exists
    # to rule out. Shape verified against a real dashboard fetched live this session.
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "panels": [
            {
              "title": "Todos logs",
              "targets": [
                {
                  "datasource": {"type": "loki", "uid": "abc"},
                  "expr": "{route=\\"/todos\\", method=\\"GET\\"} |= \\"error\\"",
                  "refId": "A"
                }
              ]
            }
          ]
        }
        """,
    )

    assert parse_grafana_dashboard(path) == ()


def test_a_panel_level_non_prometheus_datasource_skips_all_its_targets(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "panels": [
            {
              "title": "Todos logs",
              "datasource": {"type": "loki", "uid": "abc"},
              "targets": [{"expr": "{route=\\"/todos\\"}", "refId": "A"}]
            }
          ]
        }
        """,
    )

    assert parse_grafana_dashboard(path) == ()


def test_a_target_with_an_explicit_prometheus_datasource_is_still_read(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "panels": [
            {
              "title": "Todos",
              "targets": [
                {
                  "datasource": {"type": "prometheus", "uid": "abc"},
                  "expr": "up{route=\\"/todos\\"}",
                  "refId": "A"
                }
              ]
            }
          ]
        }
        """,
    )

    signals = parse_grafana_dashboard(path)

    assert len(signals) == 1
    assert signals[0].route_template == "/todos"


def test_no_datasource_at_all_still_reads_expr_as_promql(tmp_path: Path) -> None:
    # The legacy "${DS_XXX}" template-variable shape (a string, not a dict) and the plain
    # no-datasource-field case both fall through here — a known, documented, narrower gap
    # (see parse_grafana_dashboard's own docstring), not something this test pretends is fixed.
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "panels": [
            {"title": "Todos", "targets": [{"expr": "up{route=\\"/todos\\"}", "refId": "A"}]}
          ]
        }
        """,
    )

    signals = parse_grafana_dashboard(path)

    assert len(signals) == 1


def test_evidence_line_points_at_the_target_not_the_file_start(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "panels": [
            {
              "title": "Todos",
              "targets": [
                {"expr": "up{route=\\"/todos\\"}", "refId": "A"}
              ]
            }
          ]
        }
        """,
    )

    signals = parse_grafana_dashboard(path)

    assert signals[0].evidence_line == 7


def test_no_panels_key_yields_no_signals(tmp_path: Path) -> None:
    path = write(tmp_path, "dashboard.json", '{"title": "Empty"}')
    assert parse_grafana_dashboard(path) == ()


def test_invalid_json_degrades_to_no_signals_not_a_crash(tmp_path: Path) -> None:
    path = write(tmp_path, "dashboard.json", "{ not valid json [")
    assert parse_grafana_dashboard(path) == ()


def test_a_panel_with_no_title_falls_back_to_a_refid_based_name(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "panels": [
            {"targets": [{"expr": "up", "refId": "A"}]}
          ]
        }
        """,
    )

    signals = parse_grafana_dashboard(path)

    assert signals[0].name == "panel:A"


def test_multiple_targets_in_one_panel_all_become_signals(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "dashboard.json",
        """
        {
          "panels": [
            {
              "title": "Combined",
              "targets": [
                {"expr": "up{route=\\"/a\\"}", "refId": "A"},
                {"expr": "up{route=\\"/b\\"}", "refId": "B"}
              ]
            }
          ]
        }
        """,
    )

    signals = parse_grafana_dashboard(path)

    assert {s.route_template for s in signals} == {"/a", "/b"}
