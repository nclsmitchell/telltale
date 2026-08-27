from keel.finding import Finding
from keel.render.sarif import render_sarif as _render_sarif

from telltale import __version__ as ENGINE_VERSION  # noqa: N812


def render_sarif(findings: list[Finding]) -> dict[str, object]:
    """The SARIF log envelope lives in `keel.render.sarif` (Session 31), shared with ebb's own
    `render/sarif.py` — telltale's own `to_findings()` already produces the generic `Finding`
    shape that module reads, so nothing telltale-specific is needed beyond the driver name and
    engine version passed here."""
    return _render_sarif(findings, tool_name="telltale", engine_version=ENGINE_VERSION)
