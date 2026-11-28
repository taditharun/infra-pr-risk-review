"""Versioned deterministic reports and CI decisions, independent of AI output."""

from dataclasses import asdict


SCHEMA_VERSION = "1.0"
SEVERITY = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def threshold_exceeded(assessment, threshold: str) -> bool:
    if threshold == "none":
        return False
    if threshold not in SEVERITY:
        raise ValueError("Unsupported CI threshold.")
    return any(SEVERITY[finding.severity] >= SEVERITY[threshold]
               for finding in assessment.findings)


def report_dict(assessment, threshold: str = "none") -> dict:
    counts = {name: 0 for name in SEVERITY}
    actions = {}
    resources = []
    for entry in assessment.resources:
        resource = entry.resource
        actions[resource.change_type] = actions.get(resource.change_type, 0) + 1
        resources.append({"address": resource.address, "resource_type": resource.resource_type,
                          "actions": list(resource.actions), "change_type": resource.change_type})
    findings = []
    for finding in assessment.findings:
        value = asdict(finding)
        value["actions"] = list(value["actions"])
        findings.append(value)
        counts[finding.severity] += 1
    return {
        "schema_version": SCHEMA_VERSION,
        "summary": {"resource_count": len(resources), "finding_count": len(findings),
                    "actions": actions, "severity_counts": counts},
        "resources": resources, "findings": findings,
        "decision": {"threshold": threshold,
                     "failed": threshold_exceeded(assessment, threshold),
                     "source": "deterministic"},
        "limitations": ["Only supported rules and known, non-sensitive fields were assessed.",
                        "No findings is not an assurance of infrastructure safety."],
    }


def markdown_text(value: str) -> str:
    # Encode punctuation too: user-controlled addresses cannot form links, HTML,
    # mentions, table cells, headings, or Markdown commands in a PR summary.
    return "".join(character if character.isalnum() or character == " "
                   else f"&#{ord(character)};" for character in value)


def render_markdown(report: dict) -> str:
    lines = ["# InfraGuard AI infrastructure risk report", "",
             f"Resources: {report['summary']['resource_count']} | Findings: {report['summary']['finding_count']}", "",
             "| Resource | Actions | Severity | Rule | Explanation | Reviewer action |",
             "| --- | --- | --- | --- | --- | --- |"]
    for finding in report["findings"]:
        cells = (finding["address"], " -> ".join(finding["actions"]), finding["severity"],
                 finding["rule_id"], finding["explanation"], finding["reviewer_action"])
        rendered = [markdown_text(cell) for cell in cells]
        rendered[0] = "<code>" + rendered[0] + "</code>"
        lines.append("| " + " | ".join(rendered) + " |")
    if not report["findings"]:
        lines.append("\nNo configured deterministic rules matched.")
    lines.extend(["", f"CI decision: {'FAIL' if report['decision']['failed'] else 'PASS'} "
                  f"(deterministic threshold: {report['decision']['threshold']}).", "",
                  *report["limitations"]])
    return "\n".join(lines)
