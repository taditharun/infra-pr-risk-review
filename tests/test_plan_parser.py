from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from src.read_plan import PlanError, load_plan, parse_plan


class TestPlanParser(unittest.TestCase):
    def make_plan(self, actions=None):
        return {
            "resource_changes": [
                {
                    "address": 'module.app.aws_s3_bucket.reports["archive"]',
                    "type": "aws_s3_bucket",
                    "change": {"actions": ["create"] if actions is None else actions},
                }
            ]
        }

    def test_extracts_metadata_and_preserves_opaque_resource_address(self):
        resource = parse_plan(self.make_plan())[0]

        self.assertEqual(resource.address, 'module.app.aws_s3_bucket.reports["archive"]')
        self.assertEqual(resource.resource_type, "aws_s3_bucket")
        self.assertEqual(resource.actions, ("create",))

    def test_keeps_missing_resource_type_unspecified(self):
        plan = self.make_plan()
        del plan["resource_changes"][0]["type"]

        self.assertIsNone(parse_plan(plan)[0].resource_type)

    def test_classifies_actions_and_preserves_both_replacement_orders(self):
        cases = [
            (["create"], "creation", False),
            (["update"], "modification", False),
            (["no-op"], "no-op", False),
            (["read"], "read", False),
            (["delete"], "deletion", True),
            (["delete", "create"], "replacement", True),
            (["create", "delete"], "replacement", True),
            (["future-action"], "other", False),
            (["future-action", "delete"], "deletion", True),
            (["create", "future-action", "delete"], "replacement", True),
        ]
        for actions, kind, review in cases:
            with self.subTest(actions=actions):
                resource = parse_plan(self.make_plan(actions))[0]
                self.assertEqual(resource.actions, tuple(actions))
                self.assertEqual(resource.change_type, kind)
                self.assertEqual(resource.requires_review, review)

    def test_does_not_modify_input_or_retain_configuration_values(self):
        plan = self.make_plan(["create", "delete"])
        plan["resource_changes"][0]["change"].update(
            {
                "after": {"example": "SYNTHETIC_PRIVATE_VALUE", "id": None},
                "after_unknown": {"id": True},
                "after_sensitive": {"example": True},
            }
        )
        original = deepcopy(plan)

        changes = parse_plan(plan)

        self.assertEqual(plan, original)
        self.assertNotIn("SYNTHETIC_PRIVATE_VALUE", repr(changes))

    def test_accepts_empty_resource_changes_and_omitted_no_change_list(self):
        for plan in (
            {"resource_changes": []},
            {"format_version": "1.0", "planned_values": {}},
        ):
            with self.subTest(plan=plan):
                self.assertEqual(parse_plan(plan), [])

    def test_rejects_non_object_plans(self):
        for plan in (None, [], "plan", 1, True):
            with self.subTest(plan=plan):
                with self.assertRaisesRegex(PlanError, "Plan must be a JSON object"):
                    parse_plan(plan)

    def test_rejects_missing_plan_fields_and_state_files(self):
        cases = ({}, {"format_version": "1.0"}, {"values": {}},
                 {"planned_values": None}, {"planned_values": []})
        for plan in cases:
            with self.subTest(plan=plan):
                with self.assertRaisesRegex(PlanError, "Plan must contain"):
                    parse_plan(plan)

    def test_rejects_invalid_resource_change_lists(self):
        for value in (None, {}, "changes", 1, False):
            with self.subTest(value=value):
                with self.assertRaisesRegex(PlanError, "resource_changes must be a list"):
                    parse_plan({"resource_changes": value})

    def test_rejects_non_object_resources(self):
        for value in (None, [], "resource", 1):
            with self.subTest(value=value):
                with self.assertRaisesRegex(PlanError, r"resource_changes\[0\] must be an object"):
                    parse_plan({"resource_changes": [value]})

    def test_rejects_missing_resource_fields(self):
        for field in ("address", "change"):
            with self.subTest(field=field):
                plan = self.make_plan()
                del plan["resource_changes"][0][field]
                with self.assertRaises(PlanError):
                    parse_plan(plan)

        plan = self.make_plan()
        del plan["resource_changes"][0]["change"]["actions"]
        with self.assertRaisesRegex(PlanError, "actions must be"):
            parse_plan(plan)

    def test_rejects_invalid_metadata_and_terminal_control_characters(self):
        for field in ("address", "type"):
            for value in (None, "", " ", [], {}, 1, "name\nforged: create", "\x1b[31mname"):
                with self.subTest(field=field, value=value):
                    plan = self.make_plan()
                    plan["resource_changes"][0][field] = value
                    with self.assertRaisesRegex(PlanError, "printable string"):
                        parse_plan(plan)

    def test_rejects_invalid_change_objects(self):
        for value in (None, [], "change", 1):
            with self.subTest(value=value):
                plan = self.make_plan()
                plan["resource_changes"][0]["change"] = value
                with self.assertRaisesRegex(PlanError, "change must be an object"):
                    parse_plan(plan)

    def test_rejects_invalid_action_lists(self):
        cases = (None, [], "delete", {}, [None], [1], [["delete"]], [""],
                 ["delete", False], ["Delete"], ["delete\n"], [" delete"])
        for value in cases:
            with self.subTest(value=value):
                plan = self.make_plan()
                plan["resource_changes"][0]["change"]["actions"] = value
                with self.assertRaisesRegex(PlanError, "actions must be"):
                    parse_plan(plan)

    def test_accepts_supported_minor_format_versions_and_extra_fields(self):
        for version in ("1.0", "1.99"):
            with self.subTest(version=version):
                plan = self.make_plan()
                plan.update({"format_version": version, "future_field": {"ignored": True}})
                self.assertEqual(len(parse_plan(plan)), 1)

    def test_rejects_unsupported_or_invalid_format_versions(self):
        for version in ("2.0", "0.1", "1", "1.0.0", "", None, 1.0):
            with self.subTest(version=version):
                plan = self.make_plan()
                plan["format_version"] = version
                with self.assertRaisesRegex(PlanError, "format_version"):
                    parse_plan(plan)

    def test_rejects_failed_incomplete_or_deferred_plans(self):
        cases = (
            ({"errored": True}, "planning error"),
            ({"complete": False}, "incomplete"),
            ({"deferred_changes": [{"reason": "instance_count_unknown"}]}, "deferred changes"),
        )
        for fields, message in cases:
            with self.subTest(fields=fields):
                plan = self.make_plan()
                plan.update(fields)
                with self.assertRaisesRegex(PlanError, message):
                    parse_plan(plan)

    def test_accepts_successful_complete_plans(self):
        plan = self.make_plan()
        plan.update({"errored": False, "complete": True, "deferred_changes": []})
        self.assertEqual(len(parse_plan(plan)), 1)

    def test_rejects_wrong_types_for_plan_status(self):
        cases = (("errored", "false"), ("complete", 1),
                 ("complete", None), ("deferred_changes", {}))
        for field, value in cases:
            with self.subTest(field=field, value=value):
                plan = self.make_plan()
                plan[field] = value
                with self.assertRaises(PlanError):
                    parse_plan(plan)

    def test_converts_decoder_recursion_errors_to_safe_input_errors(self):
        # Decoder nesting limits vary between supported Python runtimes.
        with patch("src.read_plan.json.loads", side_effect=RecursionError):
            with self.assertRaisesRegex(PlanError, "nested too deeply"):
                load_plan(Path("fixtures/plan.json"))
