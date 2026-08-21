from pathlib import Path

from telltale.models import CoverageStatus, HttpMethod, SignalType
from telltale.regression import Regression
from telltale.render.annotations import render_annotations

ROOT = Path("/repo")


def make_regression(**overrides: object) -> Regression:
    defaults: dict[str, object] = {
        "path_template": "/todos",
        "method": HttpMethod.GET,
        "signal_type": SignalType.ALERT,
        "error_mode": None,
        "before": CoverageStatus.PRESENT,
        "after": CoverageStatus.ABSENT,
        "route_source_file": ROOT / "openapi.yaml",
        "route_source_line": 12,
    }
    defaults.update(overrides)
    return Regression(**defaults)  # type: ignore[arg-type]


def test_empty_regressions_produces_empty_output() -> None:
    assert render_annotations((), ROOT) == ""


def test_renders_one_error_annotation_per_regression() -> None:
    regressions = (make_regression(), make_regression(path_template="/widgets"))
    output = render_annotations(regressions, ROOT)

    lines = output.strip("\n").split("\n")
    assert len(lines) == 2
    assert all(line.startswith("::error ") for line in lines)


def test_file_is_relative_to_root() -> None:
    output = render_annotations((make_regression(),), ROOT)

    assert "file=openapi.yaml" in output
    assert "file=/repo/openapi.yaml" not in output


def test_line_comes_from_route_source_line() -> None:
    output = render_annotations((make_regression(route_source_line=42),), ROOT)

    assert "line=42" in output


def test_a_file_outside_root_falls_back_to_the_absolute_path() -> None:
    output = render_annotations(
        (make_regression(route_source_file=Path("/elsewhere/openapi.yaml")),), ROOT
    )

    assert "file=/elsewhere/openapi.yaml" in output


def test_message_includes_before_and_after_status() -> None:
    output = render_annotations((make_regression(),), ROOT)

    assert "present" in output
    assert "absent" in output


def test_message_includes_the_error_mode_when_present() -> None:
    output = render_annotations((make_regression(error_mode="404"),), ROOT)

    assert "[404]" in output


def test_method_and_route_are_in_the_message() -> None:
    output = render_annotations((make_regression(),), ROOT)

    assert "GET /todos" in output
