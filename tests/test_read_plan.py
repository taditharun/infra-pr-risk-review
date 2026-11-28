import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class TestReadPlan(unittest.TestCase):
    def test_prints_only_the_plan_summary(self):
        result = subprocess.run(
            [sys.executable, "src/read_plan.py", "fixtures/plan.json"],
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(result.stdout.strip(), "aws_s3_bucket.demo: create")

    def test_warns_about_planned_deletion(self):
        result = subprocess.run(
            [sys.executable, "src/read_plan.py", "fixtures/delete-plan.json"],
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(
            result.stdout.strip(),
            "aws_s3_bucket.old_reports: delete [Review required]",
        )

    def test_warns_about_delete_then_create_replacement(self):
        result = subprocess.run(
            [sys.executable, "src/read_plan.py", "fixtures/replace-delete-create-plan.json"],
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(
            result.stdout.strip(),
            "aws_s3_bucket.reports: delete -> create [Review required]",
        )

    def test_warns_about_create_then_delete_replacement(self):
        result = subprocess.run(
            [sys.executable, "src/read_plan.py", "fixtures/replace-create-delete-plan.json"],
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(
            result.stdout.strip(),
            "aws_s3_bucket.reports: create -> delete [Review required]",
        )

    def test_prints_update_without_deletion_warning(self):
        result = subprocess.run(
            [sys.executable, "src/read_plan.py", "fixtures/update-plan.json"],
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(result.stdout.strip(), "aws_s3_bucket.demo: update")

    def test_prints_no_op_without_deletion_warning(self):
        result = subprocess.run(
            [sys.executable, "src/read_plan.py", "fixtures/no-op-plan.json"],
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(result.stdout.strip(), "aws_s3_bucket.demo: no-op")

    def run_plan_content(self, content):
        with tempfile.TemporaryDirectory() as directory:
            plan_path = Path(directory) / "plan.json"
            plan_path.write_text(content, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "src/read_plan.py", str(plan_path)],
                capture_output=True,
                text=True,
                check=False,
            )

    def assert_plan_error(self, result, message):
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.startswith("error: "))
        self.assertIn(message, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("SYNTHETIC_PRIVATE_VALUE", result.stderr)

    def test_prints_nothing_for_explicitly_empty_resource_changes(self):
        result = self.run_plan_content('{"resource_changes": []}')

        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_accepts_empty_plan_with_omitted_resource_changes(self):
        result = subprocess.run(
            [sys.executable, "src/read_plan.py", "fixtures/empty-plan.json"],
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_prints_multiple_resources_and_actions_in_plan_order(self):
        result = subprocess.run(
            [sys.executable, "src/read_plan.py", "fixtures/multiple-resources-plan.json"],
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(
            result.stdout,
            "aws_s3_bucket.new_reports: create\n"
            "module.web.aws_instance.app[0]: update\n"
            "aws_s3_bucket.old_reports: delete [Review required]\n"
            "aws_s3_bucket.reports: delete -> create [Review required]\n"
            "aws_instance.worker: create -> delete [Review required]\n"
            "aws_s3_bucket.unchanged: no-op\n"
            "data.aws_ami.example: read\n",
        )
        self.assertEqual(result.stderr, "")

    def test_keeps_unknown_and_sensitive_attributes_out_of_output(self):
        result = subprocess.run(
            [sys.executable, "src/read_plan.py", "fixtures/unknown-sensitive-plan.json"],
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(result.stdout, "aws_db_instance.example: update\n")
        self.assertEqual(result.stderr, "")

    def test_warns_about_deletion_regardless_of_unknown_or_sensitive_values(self):
        for actions in (["delete"], ["delete", "create"], ["create", "delete"]):
            with self.subTest(actions=actions):
                plan = json.loads(
                    Path("fixtures/unknown-sensitive-plan.json").read_text(encoding="utf-8")
                )
                plan["resource_changes"][0]["change"]["actions"] = actions

                result = self.run_plan_content(json.dumps(plan))

                self.assertEqual(result.returncode, 0)
                self.assertEqual(
                    result.stdout,
                    f"aws_db_instance.example: {' -> '.join(actions)} [Review required]\n",
                )
                self.assertEqual(result.stderr, "")

    def test_reports_empty_or_malformed_json_without_echoing_values(self):
        for content in ("", '{"example": "SYNTHETIC_PRIVATE_VALUE",'):
            with self.subTest(content=content):
                result = self.run_plan_content(content)
                self.assert_plan_error(result, "Invalid JSON at line")

    def test_reports_invalid_structure_without_echoing_values(self):
        cases = (
            ("null", "Plan must be a JSON object"),
            ("{}", "Plan must contain"),
            ('{"resource_changes": null}', "resource_changes must be a list"),
            ('{"resource_changes": [{"address": "SYNTHETIC_PRIVATE_VALUE"}]}',
             "resource_changes[0].change must be an object"),
        )
        for content, message in cases:
            with self.subTest(content=content):
                self.assert_plan_error(self.run_plan_content(content), message)

    def test_rejects_invalid_later_resource_without_partial_stdout(self):
        content = json.dumps(
            {
                "resource_changes": [
                    {"address": "aws_s3_bucket.old", "change": {"actions": ["delete"]}},
                    {"address": "SYNTHETIC_PRIVATE_VALUE", "change": {"actions": []}},
                ]
            }
        )

        self.assert_plan_error(
            self.run_plan_content(content), "resource_changes[1].change.actions"
        )

    def test_reports_missing_file_and_directory_input(self):
        with tempfile.TemporaryDirectory() as directory:
            for plan_path in (Path(directory) / "missing.json", Path(directory)):
                with self.subTest(plan_path=plan_path):
                    result = subprocess.run(
                        [sys.executable, "src/read_plan.py", str(plan_path)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assert_plan_error(result, "Cannot read plan file")

    def test_reports_invalid_utf8(self):
        with tempfile.TemporaryDirectory() as directory:
            plan_path = Path(directory) / "plan.json"
            plan_path.write_bytes(b"\xff\xfe")
            result = subprocess.run(
                [sys.executable, "src/read_plan.py", str(plan_path)],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assert_plan_error(result, "UTF-8 encoded JSON")

    def test_rejects_duplicate_fields_that_could_hide_deletions(self):
        cases = (
            '{"resource_changes": [{"address": "aws_s3_bucket.old", '
            '"change": {"actions": ["delete"]}}], "resource_changes": []}',
            '{"resource_changes": [{"address": "aws_s3_bucket.old", '
            '"change": {"actions": ["delete"], "actions": ["create"]}}]}',
        )
        for content in cases:
            with self.subTest(content=content):
                self.assert_plan_error(self.run_plan_content(content), "duplicate fields")

    def test_rejects_non_json_numeric_constants(self):
        for number in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(number=number):
                content = '{"resource_changes": [], "example": ' + number + "}"
                self.assert_plan_error(self.run_plan_content(content), "non-finite numbers")

    def test_failed_or_incomplete_plans_do_not_print_summaries(self):
        cases = (
            ({"errored": True}, "planning error"),
            ({"complete": False}, "incomplete"),
            ({"deferred_changes": [{"reason": "instance_count_unknown"}]}, "deferred changes"),
        )
        for fields, message in cases:
            with self.subTest(fields=fields):
                plan = {"resource_changes": []}
                plan.update(fields)
                self.assert_plan_error(self.run_plan_content(json.dumps(plan)), message)
