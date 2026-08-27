import json
from pathlib import Path

from telltale.models import CoverageCell, CoverageStatus, HttpMethod, Matrix, Route, SignalType
from telltale.regression import Regression
from telltale.render.sarif import render_sarif


def make_route(**overrides: object) -> Route:
    defaults: dict[str, object] = {
        "path_template": "/todos",
        "method": HttpMethod.GET,
        "response_codes": (),
        "source_file": Path("/repo/openapi.yaml"),
        "source_line": 3,
    }
    defaults.update(overrides)
    return Route(**defaults)  # type: ignore[arg-type]


def make_cell(**overrides: object) -> CoverageCell:
    defaults: dict[str, object] = {
        "route": make_route(),
        "signal_type": SignalType.ALERT,
        "error_mode": None,
        "status": CoverageStatus.ABSENT,
        "evidence": (),
    }
    defaults.update(overrides)
    return CoverageCell(**defaults)  # type: ignore[arg-type]


def test_output_is_json_serializable() -> None:
    log = render_sarif([])

    json.dumps(log)  # must not raise


def test_top_level_shape_carries_the_telltale_driver_name() -> None:
    log = render_sarif([])

    assert log["version"] == "2.1.0"
    assert "$schema" in log
    assert log["runs"][0]["tool"]["driver"]["name"] == "telltale"  # type: ignore[index]


def test_empty_matrix_produces_no_results() -> None:
    from telltale.findings import to_findings

    matrix = Matrix(cells=())
    findings = to_findings(matrix, (), Path("/repo"))

    log = render_sarif(findings)

    assert log["runs"][0]["results"] == []  # type: ignore[index]


def test_a_regressed_cell_produces_a_break_level_result() -> None:
    from telltale.findings import to_findings

    cell = make_cell(status=CoverageStatus.PRESENT)
    matrix = Matrix(cells=(cell,))
    regression = Regression(
        path_template=cell.route.path_template,
        method=cell.route.method,
        signal_type=cell.signal_type,
        error_mode=cell.error_mode,
        before=CoverageStatus.PRESENT,
        after=CoverageStatus.ABSENT,
        route_source_file=cell.route.source_file,
        route_source_line=cell.route.source_line,
    )
    findings = to_findings(matrix, (regression,), Path("/repo"))

    log = render_sarif(findings)

    results = log["runs"][0]["results"]  # type: ignore[index]
    assert len(results) == 1
    assert results[0]["level"] == "error"
    assert results[0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == (
        "openapi.yaml"
    )
