"""Offline, deterministic Terraform risk rules. No AI or cloud client is required."""

import argparse
from dataclasses import dataclass
import ipaddress
import json
from pathlib import Path
import sys
from time import monotonic

if __package__:
    from .read_plan import (
        PlanError, ResourceChange, format_change, load_plan_document, parse_plan,
        _reject_nonfinite_number, _unique_object,
    )
else:
    from read_plan import (
        PlanError, ResourceChange, format_change, load_plan_document, parse_plan,
        _reject_nonfinite_number, _unique_object,
    )


UNAVAILABLE = object()
DATABASES = {"aws_db_instance", "aws_rds_cluster"}
STATEFUL = DATABASES | {
    "aws_dynamodb_table", "aws_s3_bucket", "aws_ebs_volume", "aws_efs_file_system",
}
ENCRYPTION_FIELDS = {
    "aws_db_instance": "storage_encrypted",
    "aws_rds_cluster": "storage_encrypted",
    "aws_ebs_volume": "encrypted",
}
IAM_POLICIES = {
    "aws_iam_policy", "aws_iam_role_policy", "aws_iam_user_policy", "aws_iam_group_policy",
}

# Messages are authored here, never interpolated from resource attribute values.
# severity, explanation, recommended reviewer action
RULES = {
    "IG001": (
        "high", "The action list deletes an existing infrastructure object.",
        "Confirm the intended removal, dependencies, backups, and recovery plan.",
    ),
    "IG002": (
        "high", "The replacement includes deletion, even when creation happens first.",
        "Review cutover order, downtime, dependencies, and rollback or recovery options.",
    ),
    "IG003": (
        "high", "A resource that can hold persistent data is deleted or replaced; data loss is possible.",
        "Verify retention settings and a tested restore or migration procedure.",
    ),
    "IG004": (
        "high", "The planned configuration explicitly sets storage encryption to false.",
        "Confirm provider behavior and encryption requirements before accepting the change.",
    ),
    "IG005": (
        "medium", "The planned database configuration enables public accessibility; reachability is not proven.",
        "Review subnet routing, security groups, authentication, and the need for public access.",
    ),
    "IG006": (
        "high", "The planned configuration explicitly disables deletion protection.",
        "Confirm the change is intentional and that backups and recovery procedures are adequate.",
    ),
    "IG007": (
        "high", "The database configuration skips a final snapshot on deletion.",
        "Verify a usable recovery point or arrange a final snapshot before removal.",
    ),
    "IG008": (
        "medium", "Planned ingress includes an IPv4 or IPv6 source covering the whole Internet.",
        "Review protocol and ports, routing, and whether the source range can be restricted.",
    ),
    "IG009": (
        "high", "Public ingress covers all protocols, all ports, or TCP administrative ports.",
        "Restrict source ranges and ports; verify whether administrative access is required.",
    ),
    "IG010": (
        "high", "An Allow statement combines wildcard actions and resources; other policy controls may constrain access.",
        "Review conditions, permission boundaries, and organization policies; narrow the permissions.",
    ),
    "IG011": (
        "medium", "The planned bucket ACL grants a public access setting; other controls may block access.",
        "Review S3 Block Public Access, bucket policies, and the intended sharing requirements.",
    ),
}


@dataclass(frozen=True)
class Finding:
    rule_id: str
    address: str
    resource_type: str | None
    actions: tuple[str, ...]
    severity: str
    explanation: str
    reviewer_action: str


@dataclass(frozen=True)
class ResourceAssessment:
    resource: ResourceChange
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Assessment:
    resources: tuple[ResourceAssessment, ...]

    @property
    def findings(self) -> tuple[Finding, ...]:
        return tuple(finding for entry in self.resources for finding in entry.findings)


def _at(value: object, path: tuple) -> object:
    for step in path:
        if isinstance(value, dict) and isinstance(step, str):
            value = value.get(step, UNAVAILABLE)
        elif isinstance(value, list) and type(step) is int and 0 <= step < len(value):
            value = value[step]
        else:
            return UNAVAILABLE
    return value


def _masked(mask: object, path: tuple) -> bool:
    """Treat malformed masks conservatively; never descend through a true ancestor."""
    if mask is True:
        return True
    if mask is False:
        return False
    if isinstance(mask, dict):
        if not path:
            return _subtree_masked(mask)
        if not mask:
            return False
        if not isinstance(path[0], str):
            return True
        return _masked(mask.get(path[0], False), path[1:])
    if isinstance(mask, list):
        if not path:
            return _subtree_masked(mask)
        index = path[0]
        if type(index) is not int:
            return True
        return _masked(mask[index], path[1:]) if 0 <= index < len(mask) else True
    return True


def _subtree_masked(mask: object) -> bool:
    pending = [mask]
    while pending:
        value = pending.pop()
        if value is False:
            continue
        if isinstance(value, dict):
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        else:
            return True
    return False


def _known(change: dict, phase: str, path: tuple) -> object:
    masks = [change.get(f"{phase}_sensitive", {})]
    if phase == "after":
        masks.append(change.get("after_unknown", {}))
    if any(_masked(mask, path) for mask in masks):
        return UNAVAILABLE
    return _at(change.get(phase, UNAVAILABLE), path)


def _new_boolean(resource: ResourceChange, change: dict, field: str, value: bool) -> bool:
    return (
        _known(change, "after", (field,)) is value
        and ("create" in resource.actions or _known(change, "before", (field,)) is not value)
    )


def _ingress_facts(resource_type: str | None, change: dict, phase: str) -> set[tuple]:
    values = change.get(phase)
    if not isinstance(values, dict):
        return set()
    if resource_type == "aws_security_group":
        ingress = values.get("ingress")
        if not isinstance(ingress, list):
            return set()
        paths = [("ingress", index) for index in range(len(ingress))]
        cidr_fields, protocol_field = ("cidr_blocks", "ipv6_cidr_blocks"), "protocol"
    elif resource_type == "aws_security_group_rule":
        if _known(change, phase, ("type",)) != "ingress":
            return set()
        paths = [()]
        cidr_fields, protocol_field = ("cidr_blocks", "ipv6_cidr_blocks"), "protocol"
    elif resource_type == "aws_vpc_security_group_ingress_rule":
        paths = [()]
        cidr_fields, protocol_field = ("cidr_ipv4", "cidr_ipv6"), "ip_protocol"
    else:
        return set()

    facts = set()
    for path in paths:
        protocol = _known(change, phase, path + (protocol_field,))
        lower = _known(change, phase, path + ("from_port",))
        upper = _known(change, phase, path + ("to_port",))
        protocol = protocol if isinstance(protocol, str) else None
        lower = lower if type(lower) is int else None
        upper = upper if type(upper) is int else None
        for field in cidr_fields:
            cidr_path = path + (field,)
            raw = _at(values, cidr_path)
            candidates = [cidr_path + (index,) for index in range(len(raw))] if isinstance(raw, list) else [cidr_path]
            for candidate in candidates:
                cidr = _known(change, phase, candidate)
                if not isinstance(cidr, str):
                    continue
                try:
                    network = ipaddress.ip_network(cidr, strict=False)
                except ValueError:
                    continue
                if network.prefixlen == 0:
                    facts.add((network.version, protocol, lower, upper))
    return facts


def _high_ingress(fact: tuple) -> bool:
    _, protocol, lower, upper = fact
    if protocol == "-1":
        return True
    if protocol not in ("tcp", "6", "udp", "17"):
        return False
    if lower is None or upper is None or not 0 <= lower <= upper <= 65535:
        return False
    return (lower == 0 and upper == 65535) or (
        protocol in ("tcp", "6") and any(lower <= port <= upper for port in (22, 3389))
    )


def _broad_iam_policy(value: object) -> bool:
    if isinstance(value, str):
        try:
            value = json.loads(value, object_pairs_hook=_unique_object, parse_constant=_reject_nonfinite_number)
        except (ValueError, RecursionError):
            return False
    if not isinstance(value, dict):
        return False
    statements = value.get("Statement", [])
    if isinstance(statements, dict):
        statements = [statements]
    if not isinstance(statements, list):
        return False
    for statement in statements:
        if not isinstance(statement, dict) or statement.get("Effect") != "Allow":
            continue
        actions = statement.get("Action", [])
        resources = statement.get("Resource", [])
        actions = [actions] if isinstance(actions, str) else actions
        resources = [resources] if isinstance(resources, str) else resources
        if isinstance(actions, list) and isinstance(resources, list) and "*" in resources:
            if any(isinstance(action, str) and (action == "*" or action.endswith(":*")) for action in actions):
                return True
    return False


def _assess_resource(resource: ResourceChange, change: dict) -> ResourceAssessment:
    rule_ids = []
    resource_type = resource.resource_type
    if resource.requires_review:
        rule_ids.append("IG002" if "create" in resource.actions else "IG001")
        if resource_type in STATEFUL:
            rule_ids.append("IG003")
        if resource_type in DATABASES and _known(change, "before", ("skip_final_snapshot",)) is True:
            rule_ids.append("IG007")

    if "create" in resource.actions or "update" in resource.actions:
        encryption = ENCRYPTION_FIELDS.get(resource_type)
        if encryption and _new_boolean(resource, change, encryption, False):
            rule_ids.append("IG004")
        if resource_type in DATABASES:
            if _new_boolean(resource, change, "publicly_accessible", True):
                rule_ids.append("IG005")
            if _new_boolean(resource, change, "deletion_protection", False):
                rule_ids.append("IG006")
            if _new_boolean(resource, change, "skip_final_snapshot", True):
                rule_ids.append("IG007")
        if resource_type == "aws_dynamodb_table" and _new_boolean(resource, change, "deletion_protection_enabled", False):
            rule_ids.append("IG006")

        ingress = _ingress_facts(resource_type, change, "after")
        if "create" not in resource.actions:
            ingress -= _ingress_facts(resource_type, change, "before")
        if ingress:
            rule_ids.append("IG009" if any(_high_ingress(fact) for fact in ingress) else "IG008")

        if resource_type in IAM_POLICIES:
            after = _known(change, "after", ("policy",))
            before = _known(change, "before", ("policy",))
            if ("create" in resource.actions or after != before) and _broad_iam_policy(after):
                rule_ids.append("IG010")
        if resource_type in {"aws_s3_bucket", "aws_s3_bucket_acl"}:
            after = _known(change, "after", ("acl",))
            if isinstance(after, str) and after in {"public-read", "public-read-write"}:
                if "create" in resource.actions or after != _known(change, "before", ("acl",)):
                    rule_ids.append("IG011")

    findings = []
    for rule_id in dict.fromkeys(rule_ids):
        severity, explanation, reviewer_action = RULES[rule_id]
        findings.append(Finding(rule_id, resource.address, resource_type, resource.actions,
                                severity, explanation, reviewer_action))
    return ResourceAssessment(resource, tuple(findings))


def analyze_plan(plan: object) -> Assessment:
    """Validate first, then inspect only known, non-sensitive fields for supported rules."""
    resources = parse_plan(plan)
    changes = plan.get("resource_changes", [])
    return Assessment(tuple(
        _assess_resource(resource, raw["change"])
        for resource, raw in zip(resources, changes, strict=True)
    ))


def render_text(assessment: Assessment) -> str:
    lines = ["InfraGuard AI | deterministic infrastructure review",
             f"Resources: {len(assessment.resources)} | Findings: {len(assessment.findings)}"]
    for entry in assessment.resources:
        lines.append(format_change(entry.resource))
        for finding in entry.findings:
            lines.append(f"  [{finding.severity.upper()}] {finding.rule_id}: {finding.explanation}")
            lines.append(f"    Review: {finding.reviewer_action}")
    lines.append("Only supported rules and known, non-sensitive fields were assessed; no findings is not an assurance of safety.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="InfraGuard AI offline infrastructure risk review.")
    parser.add_argument("plan_file", type=Path)
    parser.add_argument("--log-json", action="store_true", help="Emit counts-only structured logs to stderr.")
    parser.add_argument("--format", choices=("text", "json", "markdown"), default="text")
    parser.add_argument("--fail-on", choices=("none", "low", "medium", "high", "critical"), default="none")
    args = parser.parse_args(argv)
    started = monotonic()
    try:
        assessment = analyze_plan(load_plan_document(args.plan_file))
    except PlanError as error:
        if args.log_json:
            print(json.dumps({"service": "infraguard-ai", "event": "analysis.failed",
                              "error_code": "invalid_plan"}), file=sys.stderr)
        else:
            print(f"error: {error}", file=sys.stderr)
        return 1
    if __package__:
        from .reporting import report_dict, render_markdown, threshold_exceeded
    else:
        from reporting import report_dict, render_markdown, threshold_exceeded
    report = report_dict(assessment, args.fail_on)
    if args.format == "json":
        print(json.dumps(report, indent=2))
    elif args.format == "markdown":
        print(render_markdown(report))
    else:
        print(render_text(assessment))
    if args.log_json:
        print(json.dumps({"service": "infraguard-ai", "event": "analysis.completed",
                          "resource_count": len(assessment.resources),
                          "finding_count": len(assessment.findings),
                          "duration_ms": round((monotonic() - started) * 1000, 3)}), file=sys.stderr)
    return 3 if threshold_exceeded(assessment, args.fail_on) else 0


if __name__ == "__main__":
    sys.exit(main())
