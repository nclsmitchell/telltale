import json

from keel.finding import Finding


def render_json(findings: list[Finding]) -> str:
    """Deliberately identical to apps/ebb/src/ebb/render/json_renderer.py, down to the argument
    order of json.dumps — the whole point of keel.finding is that two products emit one
    envelope, so the hosted hub has one shape to ingest rather than five. If this ever needs to
    diverge from ebb's, that is a signal the schema is wrong, not that this renderer is.

    Named json_renderer.py rather than json.py for the same reason ebb's is: a module named
    `json` inside the package would shadow the stdlib import on the line above it.
    """
    return json.dumps([f.model_dump(mode="json") for f in findings], indent=2, sort_keys=True)
