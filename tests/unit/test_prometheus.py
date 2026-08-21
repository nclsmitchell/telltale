from pathlib import Path

from telltale.models import SignalType
from telltale.prometheus import parse_prometheus_rules


def write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content)
    return path


def test_parses_an_alert_with_a_route_label(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "rules.yaml",
        """
        groups:
          - name: http
            rules:
              - alert: HighErrorRate
                expr: rate(http_requests_total{route="/users/{id}", code=~"5.."}[5m]) > 0.1
                labels:
                  severity: page
        """,
    )

    signals = parse_prometheus_rules(path)

    assert len(signals) == 1
    signal = signals[0]
    assert signal.signal_type == SignalType.ALERT
    assert signal.name == "HighErrorRate"
    assert signal.route_template == "/users/{id}"
    assert signal.method is None
    assert signal.status_code == "5XX"
    assert signal.evidence_path == path


def test_an_exact_status_code_is_extracted(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "rules.yaml",
        """
        groups:
          - name: http
            rules:
              - alert: NotFoundSpike
                expr: rate(http_requests_total{route="/todos/{id}", code="404"}[5m]) > 1
        """,
    )

    signals = parse_prometheus_rules(path)

    assert signals[0].status_code == "404"


def test_a_method_label_is_extracted_alongside_the_route(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "rules.yaml",
        """
        groups:
          - name: http
            rules:
              - alert: TodosPostFailing
                expr: >-
                  rate(http_requests_total{route="/todos", method="POST", code=~"5.."}[5m]) > 0.1
        """,
    )

    signals = parse_prometheus_rules(path)

    assert signals[0].route_template == "/todos"
    assert signals[0].method == "POST"


def test_evidence_line_points_at_the_alert_rule_not_the_group(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "rules.yaml",
        """
        groups:
          - name: http
            rules:
              - alert: HighErrorRate
                expr: up == 0
        """,
    )

    signals = parse_prometheus_rules(path)

    assert signals[0].evidence_line == 5


def test_recording_rules_are_not_signals(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "rules.yaml",
        """
        groups:
          - name: http
            rules:
              - record: job:http_requests:rate5m
                expr: rate(http_requests_total[5m])
        """,
    )

    assert parse_prometheus_rules(path) == ()


def test_a_regex_matcher_is_not_extracted_as_a_route_template(tmp_path: Path) -> None:
    # "=~" asserts a regex, not a literal path — extracting it as a route template would claim
    # a specific route this rule doesn't actually name.
    path = write(
        tmp_path,
        "rules.yaml",
        """
        groups:
          - name: http
            rules:
              - alert: AnyRouteDown
                expr: up{route=~"/users/.*"} == 0
        """,
    )

    signals = parse_prometheus_rules(path)

    assert signals[0].route_template is None


def test_an_unrecognized_label_name_does_not_match(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "rules.yaml",
        """
        groups:
          - name: http
            rules:
              - alert: SomethingWrong
                expr: up{totally_unrelated_label="/users/{id}"} == 0
        """,
    )

    signals = parse_prometheus_rules(path)

    assert signals[0].route_template is None


def test_an_alert_with_no_matching_selector_has_no_route_template(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "rules.yaml",
        """
        groups:
          - name: http
            rules:
              - alert: InstanceDown
                expr: up == 0
        """,
    )

    signals = parse_prometheus_rules(path)

    assert signals[0].route_template is None
    assert signals[0].status_code is None


def test_multiple_groups_and_rules_all_parse(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "rules.yaml",
        """
        groups:
          - name: http
            rules:
              - alert: A
                expr: up{route="/a"} == 0
              - alert: B
                expr: up{route="/b"} == 0
          - name: db
            rules:
              - alert: C
                expr: up{handler="/c"} == 0
        """,
    )

    signals = parse_prometheus_rules(path)

    assert {s.name for s in signals} == {"A", "B", "C"}
    assert {s.route_template for s in signals} == {"/a", "/b", "/c"}


def test_a_document_with_no_groups_key_yields_no_signals(tmp_path: Path) -> None:
    path = write(tmp_path, "rules.yaml", "not_groups: []\n")
    assert parse_prometheus_rules(path) == ()


def test_invalid_yaml_degrades_to_no_signals_not_a_crash(tmp_path: Path) -> None:
    path = write(tmp_path, "rules.yaml", "{ not: valid: yaml: [")
    assert parse_prometheus_rules(path) == ()


def test_an_alert_missing_expr_still_produces_a_signal_with_no_route_template(
    tmp_path: Path,
) -> None:
    path = write(
        tmp_path,
        "rules.yaml",
        """
        groups:
          - name: http
            rules:
              - alert: NoExprHere
        """,
    )

    signals = parse_prometheus_rules(path)

    assert len(signals) == 1
    assert signals[0].route_template is None
