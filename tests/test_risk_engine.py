from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from src.read_plan import PlanError
from src.risk_engine import analyze_plan, render_text


class TestRiskEngine(unittest.TestCase):
    def plan(self, resource_type=None, after=None, before=None, actions=None, **masks):
        resource = {
            "address": "example.resource",
            "change": {
                "actions": ["create"] if actions is None else actions,
                "after": after,
                "before": before,
                **masks,
            },
        }
        if resource_type is not None:
            resource["type"] = resource_type
        return {"resource_changes": [resource]}

    def ids(self, plan):
        return {finding.rule_id for finding in analyze_plan(plan).findings}

    def test_deletion_and_both_replacements_always_require_review(self):
        for actions, rule in ((["delete"], "IG001"), (["delete", "create"], "IG002"),
                              (["create", "delete"], "IG002"), (["future", "delete"], "IG001")):
            with self.subTest(actions=actions):
                assessment = analyze_plan(self.plan(actions=actions, after_unknown=True,
                                                    before_sensitive=True, after_sensitive=True))
                self.assertEqual({finding.rule_id for finding in assessment.findings}, {rule})
                self.assertEqual(assessment.findings[0].actions, tuple(actions))
                self.assertIn("[Review required]", render_text(assessment))

    def test_non_deletion_actions_do_not_get_deletion_findings(self):
        for actions in (["create"], ["update"], ["no-op"], ["read"], ["future-action"]):
            with self.subTest(actions=actions):
                self.assertEqual(self.ids(self.plan(actions=actions)), set())

    def test_stateful_destruction_explains_potential_data_loss(self):
        for kind in ("aws_db_instance", "aws_rds_cluster", "aws_dynamodb_table",
                     "aws_s3_bucket", "aws_ebs_volume", "aws_efs_file_system"):
            with self.subTest(kind=kind):
                self.assertEqual(self.ids(self.plan(kind, actions=["delete"])), {"IG001", "IG003"})

    def test_database_deletion_with_skipped_snapshot_is_flagged(self):
        plan = self.plan("aws_db_instance", before={"skip_final_snapshot": True}, actions=["delete"])
        self.assertEqual(self.ids(plan), {"IG001", "IG003", "IG007"})

    def test_encryption_false_is_detected_for_supported_resources(self):
        for kind, field in (("aws_db_instance", "storage_encrypted"),
                            ("aws_rds_cluster", "storage_encrypted"),
                            ("aws_ebs_volume", "encrypted")):
            with self.subTest(kind=kind):
                self.assertEqual(self.ids(self.plan(kind, after={field: False})), {"IG004"})
                self.assertEqual(self.ids(self.plan(kind, after={field: False}, before={field: True},
                                                   actions=["update"])), {"IG004"})

    def test_does_not_infer_encryption_from_missing_null_or_wrong_types(self):
        for after in ({}, {"encrypted": None}, {"encrypted": 0}, {"encrypted": "false"},
                      {"encrypted": True}, None, "not-an-object"):
            with self.subTest(after=after):
                self.assertEqual(self.ids(self.plan("aws_ebs_volume", after=after)), set())

    def test_unknown_or_sensitive_encryption_is_not_treated_as_disabled(self):
        for name in ("after_unknown", "after_sensitive"):
            for mask in (True, {"encrypted": True}, {"encrypted": None}, None, "invalid"):
                with self.subTest(name=name, mask=mask):
                    self.assertEqual(self.ids(self.plan("aws_ebs_volume", after={"encrypted": False},
                                                       **{name: mask})), set())

    def test_false_masks_allow_known_values(self):
        plan = self.plan("aws_ebs_volume", after={"encrypted": False},
                         after_unknown={"encrypted": False}, after_sensitive=False)
        self.assertEqual(self.ids(plan), {"IG004"})

    def test_database_configuration_rules_are_independent(self):
        plan = self.plan("aws_db_instance", after={"publicly_accessible": True,
                         "deletion_protection": False, "skip_final_snapshot": True})
        self.assertEqual(self.ids(plan), {"IG005", "IG006", "IG007"})

    def test_dynamodb_deletion_protection_is_detected_without_encryption_assumptions(self):
        plan = self.plan("aws_dynamodb_table", after={"deletion_protection_enabled": False,
                         "server_side_encryption": [{"enabled": False}]})
        self.assertEqual(self.ids(plan), {"IG006"})

    def test_unchanged_configuration_is_not_reported_on_unrelated_updates(self):
        cases = (("aws_db_instance", {"storage_encrypted": False, "publicly_accessible": True,
                  "deletion_protection": False, "skip_final_snapshot": True}),
                 ("aws_s3_bucket_acl", {"acl": "public-read"}))
        for kind, values in cases:
            with self.subTest(kind=kind):
                self.assertEqual(self.ids(self.plan(kind, after=values, before=deepcopy(values),
                                                   actions=["update"])), set())

    def test_no_op_and_data_reads_do_not_get_configuration_findings(self):
        for actions in (["no-op"], ["read"]):
            with self.subTest(actions=actions):
                self.assertEqual(self.ids(self.plan("aws_db_instance", actions=actions,
                                 after={"storage_encrypted": False, "publicly_accessible": True})), set())

    def test_vpc_public_admin_ingress_for_both_ip_families(self):
        for field, cidr in (("cidr_ipv4", "0.0.0.0/0"), ("cidr_ipv6", "::/0")):
            with self.subTest(field=field):
                after = {field: cidr, "ip_protocol": "tcp", "from_port": 22, "to_port": 22}
                self.assertEqual(self.ids(self.plan("aws_vpc_security_group_ingress_rule", after=after)), {"IG009"})

    def test_inline_and_legacy_ingress_rules(self):
        rule = {"cidr_blocks": ["0.0.0.0/0"], "protocol": "tcp", "from_port": 3389, "to_port": 3389}
        self.assertEqual(self.ids(self.plan("aws_security_group", after={"ingress": [rule]})), {"IG009"})
        self.assertEqual(self.ids(self.plan("aws_security_group_rule", after={"type": "ingress", **rule})), {"IG009"})

    def test_public_web_ingress_is_a_review_need_without_asserting_reachability(self):
        after = {"cidr_ipv4": "0.0.0.0/0", "ip_protocol": "tcp", "from_port": 443, "to_port": 443}
        self.assertEqual(self.ids(self.plan("aws_vpc_security_group_ingress_rule", after=after)), {"IG008"})

    def test_all_protocols_and_all_transport_ports_are_high_risk(self):
        for protocol, lower, upper in (("-1", None, None), ("tcp", 0, 65535), ("udp", 0, 65535)):
            with self.subTest(protocol=protocol):
                after = {"cidr_ipv4": "0.0.0.0/0", "ip_protocol": protocol,
                         "from_port": lower, "to_port": upper}
                self.assertEqual(self.ids(self.plan("aws_vpc_security_group_ingress_rule", after=after)), {"IG009"})

    def test_unknown_protocol_or_ports_do_not_prove_administrative_exposure(self):
        for mask in ({"ip_protocol": True}, {"from_port": True}, {"to_port": True}):
            with self.subTest(mask=mask):
                after = {"cidr_ipv4": "0.0.0.0/0", "ip_protocol": "tcp", "from_port": 22, "to_port": 22}
                self.assertEqual(self.ids(self.plan("aws_vpc_security_group_ingress_rule", after=after,
                                                   after_unknown=mask)), {"IG008"})

    def test_known_public_source_survives_unrelated_unknown_nested_attributes(self):
        rule = {"cidr_blocks": ["0.0.0.0/0", "10.0.0.0/8"], "protocol": "tcp", "from_port": 443, "to_port": 443}
        plan = self.plan("aws_security_group", after={"ingress": [rule]},
                         after_unknown={"ingress": [{"description": True, "cidr_blocks": [False, True]}]})
        self.assertEqual(self.ids(plan), {"IG008"})

    def test_ancestor_or_leaf_masks_block_public_source_inference(self):
        rule = {"cidr_blocks": ["0.0.0.0/0"], "protocol": "tcp", "from_port": 22, "to_port": 22}
        for name in ("after_unknown", "after_sensitive"):
            for mask in (True, {"ingress": True}, {"ingress": [True]},
                         {"ingress": [{"cidr_blocks": [True]}]}):
                with self.subTest(name=name, mask=mask):
                    plan = self.plan("aws_security_group", after={"ingress": [rule]}, **{name: mask})
                    self.assertEqual(self.ids(plan), set())

    def test_private_sources_malformed_rules_and_egress_do_not_match(self):
        for cidr in ("10.0.0.0/8", "2001:db8::/32", "invalid", None, 0):
            with self.subTest(cidr=cidr):
                after = {"cidr_ipv4": cidr, "ip_protocol": "-1"}
                self.assertEqual(self.ids(self.plan("aws_vpc_security_group_ingress_rule", after=after)), set())
        self.assertEqual(self.ids(self.plan("aws_security_group_rule", after={"type": "egress",
                         "cidr_blocks": ["0.0.0.0/0"], "protocol": "-1"})), set())
        self.assertEqual(self.ids(self.plan("aws_security_group", after={"ingress": [None, "bad"]})), set())

    def test_incomplete_list_masks_do_not_establish_public_ingress(self):
        rule = {"cidr_blocks": ["0.0.0.0/0"], "protocol": "tcp", "from_port": 22, "to_port": 22}
        for name in ("after_unknown", "after_sensitive"):
            for mask in ({"ingress": []}, {"ingress": [{"cidr_blocks": []}]}):
                with self.subTest(name=name, mask=mask):
                    self.assertEqual(self.ids(self.plan("aws_security_group", after={"ingress": [rule]},
                                                       **{name: mask})), set())

    def test_unchanged_public_ingress_is_not_reported_on_unrelated_updates(self):
        after = {"cidr_ipv4": "0.0.0.0/0", "ip_protocol": "tcp", "from_port": 22, "to_port": 22}
        self.assertEqual(self.ids(self.plan("aws_vpc_security_group_ingress_rule", after=after,
                                           before=deepcopy(after), actions=["update"])), set())

    def test_wildcard_allow_policies_support_string_or_array_actions(self):
        for action in ("*", ["s3:*"], ["s3:GetObject", "*"]):
            with self.subTest(action=action):
                policy = {"Statement": {"Effect": "Allow", "Action": action, "Resource": ["*"],
                                       "Condition": {"StringEquals": {"example": "SYNTHETIC_PRIVATE_VALUE"}}}}
                plan = self.plan("aws_iam_role_policy", after={"policy": json.dumps(policy)})
                result = analyze_plan(plan)
                self.assertEqual({finding.rule_id for finding in result.findings}, {"IG010"})
                self.assertNotIn("SYNTHETIC_PRIVATE_VALUE", repr(result) + render_text(result))
                self.assertIn("may constrain", result.findings[0].explanation)

    def test_narrow_deny_malformed_and_masked_iam_policies_do_not_match(self):
        statements = ({"Effect": "Deny", "Action": "*", "Resource": "*"},
                      {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "*"},
                      {"Effect": "Allow", "Action": "*", "Resource": "specific-resource"},
                      {"Effect": "Allow", "Action": {}, "Resource": "*"})
        for statement in statements:
            with self.subTest(statement=statement):
                self.assertEqual(self.ids(self.plan("aws_iam_policy", after={"policy": json.dumps({"Statement": [statement]})})), set())
        for policy in ("not-json", "null", '{"Statement": [], "Statement": []}'):
            with self.subTest(policy=policy):
                self.assertEqual(self.ids(self.plan("aws_iam_policy", after={"policy": policy})), set())
        broad = json.dumps({"Statement": {"Effect": "Allow", "Action": "*", "Resource": "*"}})
        for name in ("after_unknown", "after_sensitive"):
            self.assertEqual(self.ids(self.plan("aws_iam_policy", after={"policy": broad}, **{name: {"policy": True}})), set())
        self.assertEqual(self.ids(self.plan("aws_iam_policy", after={"policy": broad},
                         before={"policy": broad}, actions=["update"])), set())

    def test_public_bucket_acl_is_conditional_exposure(self):
        for acl in ("public-read", "public-read-write"):
            with self.subTest(acl=acl):
                result = analyze_plan(self.plan("aws_s3_bucket_acl", after={"acl": acl}))
                self.assertEqual({finding.rule_id for finding in result.findings}, {"IG011"})
                self.assertIn("may block", result.findings[0].explanation)
        self.assertEqual(self.ids(self.plan("aws_s3_bucket_acl", after={"acl": "private"})), set())

    def test_invalid_metadata_is_rejected_before_assessment(self):
        with self.assertRaises(PlanError):
            analyze_plan({"resource_changes": [{"address": "example.resource"}]})

    def test_deterministic_results_and_no_input_mutation(self):
        plan = json.loads(Path("fixtures/risky-plan.json").read_text(encoding="utf-8"))
        original = deepcopy(plan)
        self.assertEqual(analyze_plan(plan), analyze_plan(plan))
        self.assertEqual(plan, original)
        for finding in analyze_plan(plan).findings:
            self.assertIn(finding.severity, ("high", "medium"))
            self.assertTrue(finding.explanation)
            self.assertTrue(finding.reviewer_action)

    def test_duplicate_addresses_are_reported_per_change_object(self):
        first = self.plan(actions=["delete"])["resource_changes"][0]
        second = deepcopy(first)
        second["change"]["actions"] = ["create", "delete"]
        result = analyze_plan({"resource_changes": [first, second]})
        report = render_text(result)
        self.assertEqual(report.count("IG001"), 1)
        self.assertEqual(report.count("IG002"), 1)

    def test_empty_and_unmatched_plans_do_not_claim_safety(self):
        for plan in ({"planned_values": {}}, self.plan("unrecognized_type", after={"encrypted": False})):
            with self.subTest(plan=plan):
                result = analyze_plan(plan)
                self.assertFalse(result.findings)
                self.assertIn("not an assurance of safety", render_text(result))


class TestRiskCli(unittest.TestCase):
    def run_cli(self, path, *args, module=True):
        command = [sys.executable, "-m", "src.risk_engine"] if module else [sys.executable, "src/risk_engine.py"]
        return subprocess.run(command + [str(path), *args], capture_output=True, text=True, check=False)

    def test_module_and_direct_script_work_without_ai_or_cloud_dependencies(self):
        for module in (True, False):
            with self.subTest(module=module):
                result = self.run_cli("fixtures/risky-plan.json", module=module)
                self.assertEqual(result.returncode, 0)
                self.assertIn("delete -> create [Review required]", result.stdout)
                self.assertIn("IG009", result.stdout)
                self.assertIn("IG010", result.stdout)
                self.assertEqual(result.stderr, "")

    def test_structured_logs_contain_counts_only(self):
        result = self.run_cli("fixtures/risky-plan.json", "--log-json")
        self.assertEqual(result.returncode, 0)
        event = json.loads(result.stderr)
        self.assertEqual(event["event"], "analysis.completed")
        self.assertEqual(event["resource_count"], 3)
        self.assertGreater(event["finding_count"], 0)
        self.assertEqual(set(event), {"service", "event", "resource_count", "finding_count", "duration_ms"})
        self.assertNotIn("aws_db_instance", result.stderr)

    def test_invalid_plan_outputs_no_partial_report_and_safe_logs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.json"
            path.write_text('{"resource_changes": [{"address": "SYNTHETIC_PRIVATE_VALUE"}]}', encoding="utf-8")
            for args in ((), ("--log-json",)):
                with self.subTest(args=args):
                    result = self.run_cli(path, *args)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stdout, "")
                    self.assertNotIn("SYNTHETIC_PRIVATE_VALUE", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    if args:
                        self.assertEqual(json.loads(result.stderr)["error_code"], "invalid_plan")

    def test_sensitive_and_unknown_fixture_does_not_leak_or_infer_risk(self):
        result = self.run_cli("fixtures/unknown-sensitive-plan.json", "--log-json")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stderr)["finding_count"], 0)
        self.assertNotIn("SYNTHETIC_", result.stdout + result.stderr)
