from pathlib import Path

from telltale.models import CoverageStatus, HttpMethod, SignalType
from telltale.regression import Regression
from telltale.render.terminal import render_regressions


def make_regression(**overrides: object) -> Regression:
    defaults: dict[str, object] = {
        "path_template": "/todos",
        "method": HttpMethod.GET,
        "signal_type": SignalType.ALERT,
        "error_mode": None,
        "before": CoverageStatus.PRESENT,
        "after": CoverageStatus.ABSENT,
        "route_source_file": Path("openapi.yaml"),
        "route_source_line": 1,
    }
    defaults.update(overrides)
    return Regression(**defaults)  # type: ignore[arg-type]


def test_renders_method_route_and_signal() -> None:
    output = render_regressions((make_regression(),), no_color=True)
    assert "GET" in output
    assert "/todos" in output
    assert "ALERT" in output


def test_renders_the_before_and_after_status() -> None:
    output = render_regressions((make_regression(),), no_color=True)
    assert "present" in output
    assert "absent" in output


def test_error_mode_none_renders_as_an_em_dash() -> None:
    output = render_regressions((make_regression(error_mode=None),), no_color=True)
    assert "—" in output


def test_a_real_error_mode_is_shown() -> None:
    output = render_regressions((make_regression(error_mode="404"),), no_color=True)
    assert "404" in output


def test_summary_line_counts_regressions() -> None:
    output = render_regressions((make_regression(), make_regression()), no_color=True)
    assert "2 regression(s)" in output


def test_empty_regressions_still_renders_a_zero_summary() -> None:
    output = render_regressions((), no_color=True)
    assert "0 regression(s)" in output
