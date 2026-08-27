"""SARIF 2.1.0 log rendering, shared by every product whose findings are `keel.finding.Finding`
objects — extracted from `apps/ebb/src/ebb/render/sarif.py` (NEXT_STEPS.md §3.2's own target,
deferred until a second `Finding`-based consumer existed). telltale and lading both gained a
`Finding`-based `to_findings()` since (Sessions 26-27), and every field this module reads
(`rule_id`, `evidence`, `severity`, `title`, `subject`, `verdict`, `confidence`, `owner`,
`deadline`) is already part of the one shared schema — nothing left inside the function was ever
ebb-specific except the driver name and engine version, both parameters here.

`apps/charter/src/charter/render/sarif.py` is deliberately NOT replaced by this: it renders
directly from charter's own domain model (`ServerSet`/`EnumerationResult`), not through
`to_findings()`, for real, stated reasons this module would lose (multi-capability-per-tool
results, an "unrecognized tool" rule, distinguishing "never enumerated" from "enumerated, found
nothing") — genuinely different, not merely similar, `SUITE_ARCHITECTURE.md` §8's own bar for
staying a separate implementation.
"""

from keel.finding import Finding, Severity

SCHEMA_URI = (
    "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
)

# SARIF 2.1.0 has 4 result levels (none/note/warning/error); Finding has 5 severities. Verified
# against the real schema (definitions.result.properties.level.enum), not written from memory.
_SEVERITY_TO_SARIF_LEVEL: dict[Severity, str] = {
    Severity.CRITICAL: "error",
    Severity.HIGH: "error",
    Severity.MEDIUM: "warning",
    Severity.LOW: "warning",
    Severity.INFO: "note",
}


def render_sarif(
    findings: list[Finding], *, tool_name: str, engine_version: str
) -> dict[str, object]:
    """Returns the SARIF log as a dict, not a JSON string — tests validate the structure
    directly against the real fetched schema (jsonschema.validate), and a dict is what that
    needs. Serialize with json.dumps at the call site for file/stdout output."""
    rule_ids = sorted({f.rule_id for f in findings})
    rules = [{"id": rule_id, "name": rule_id} for rule_id in rule_ids]

    results: list[dict[str, object]] = []
    for finding in findings:
        locations = []
        for evidence in finding.evidence:
            physical_location: dict[str, object] = {
                "artifactLocation": {"uri": evidence.source_uri}
            }
            if evidence.locator is not None and evidence.locator.isdigit():
                physical_location["region"] = {"startLine": int(evidence.locator)}
            locations.append({"physicalLocation": physical_location})

        results.append(
            {
                "ruleId": finding.rule_id,
                "level": _SEVERITY_TO_SARIF_LEVEL[finding.severity],
                "message": {"text": finding.title},
                "locations": locations,
                "properties": {
                    "subject": finding.subject,
                    "verdict": finding.verdict.value,
                    "confidence": finding.confidence.value,
                    "owner": finding.owner,
                    "deadline": finding.deadline.isoformat() if finding.deadline else None,
                },
            }
        )

    return {
        "$schema": SCHEMA_URI,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": tool_name,
                        "version": engine_version,
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }
