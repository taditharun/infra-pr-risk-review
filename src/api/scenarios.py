"""Approved synthetic inputs; never populated from uploads or caller paths."""

from copy import deepcopy


def resource(address, kind, actions, after, before=None):
    return {"address": address, "type": kind, "change": {
        "actions": actions, "before": before, "after": after}}


SCENARIOS = {
    "encrypted-volume": {
        "name": "Encrypted volume", "category": "Baseline", "description": "Create an encrypted EBS volume. Explore what no matched rules actually means.",
        "plan": {"format_version": "1.0", "resource_changes": [resource(
            "aws_ebs_volume.application", "aws_ebs_volume", ["create"], {"encrypted": True})]}},
    "database-replacement": {
        "name": "Database replacement", "category": "Data protection", "description": "Replace a database while disabling encryption and recovery safeguards.",
        "plan": {"format_version": "1.0", "resource_changes": [resource(
            "aws_db_instance.analytics", "aws_db_instance", ["delete", "create"],
            {"storage_encrypted": False, "deletion_protection": False, "skip_final_snapshot": True},
            {"storage_encrypted": True, "deletion_protection": True})]}},
    "public-ssh": {
        "name": "Internet-facing SSH", "category": "Network exposure", "description": "Allow inbound SSH from every IPv4 address. Review reachability and scope.",
        "plan": {"format_version": "1.0", "resource_changes": [resource(
            "aws_vpc_security_group_ingress_rule.ssh", "aws_vpc_security_group_ingress_rule", ["create"],
            {"cidr_ipv4": "0.0.0.0/0", "ip_protocol": "tcp", "from_port": 22, "to_port": 22})]}},
    "wildcard-iam": {
        "name": "Wildcard IAM policy", "category": "Identity & access", "description": "Grant wildcard actions on wildcard resources. Examine permission boundaries.",
        "plan": {"format_version": "1.0", "resource_changes": [resource(
            "aws_iam_policy.automation", "aws_iam_policy", ["create"],
            {"policy": '{"Statement":[{"Effect":"Allow","Action":"*","Resource":"*"}]}'})]}},
    "create-before-destroy": {
        "name": "Create before destroy", "category": "Replacement order", "description": "Create the new bucket before deleting the existing one. Deletion still needs review.",
        "plan": {"format_version": "1.0", "resource_changes": [resource(
            "aws_s3_bucket.reports", "aws_s3_bucket", ["create", "delete"], {}, {})]}},
}


def catalog():
    return [{"id": key, **{field: value[field] for field in ("name", "category", "description")}}
            for key, value in SCENARIOS.items()]


def scenario(identifier):
    return deepcopy(SCENARIOS[identifier])
