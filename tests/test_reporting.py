import json
from pathlib import Path
import subprocess
import sys
import unittest

import jsonschema

from src.reporting import report_dict, render_markdown, threshold_exceeded
from src.risk_engine import analyze_plan


class TestReporting(unittest.TestCase):
    def setUp(self):
        self.assessment = analyze_plan(json.loads(Path("fixtures/risky-plan.json").read_text()))

    def test_versioned_report_matches_schema_and_counts(self):
        report = report_dict(self.assessment, "high")
        jsonschema.validate(report, json.loads(Path("schemas/report-v1.json").read_text()))
        self.assertEqual(report["summary"]["finding_count"], 8)
        self.assertEqual(report["summary"]["resource_count"], 3)
        self.assertEqual(report["summary"]["severity_counts"]["high"], 7)
        self.assertTrue(report["decision"]["failed"])

    def test_threshold_boundaries_and_disabled_gate(self):
        for threshold, failed in (("none", False), ("low", True), ("medium", True),
                                  ("high", True), ("critical", False)):
            with self.subTest(threshold=threshold):
                self.assertEqual(threshold_exceeded(self.assessment, threshold), failed)
        self.assertFalse(threshold_exceeded(analyze_plan({"resource_changes": []}), "high"))

    def test_markdown_escapes_untrusted_addresses(self):
        plan = {"resource_changes": [{"address": '<script>@all|[click](https://evil.test)',
                                      "change": {"actions": ["delete"]}}]}
        report = render_markdown(report_dict(analyze_plan(plan)))
        for unsafe in ("<script>", "@all", "[click]", "https://evil.test"):
            self.assertNotIn(unsafe, report)
        self.assertIn("IG001", report)

    def test_json_and_markdown_cli_preserve_threshold_exit_code(self):
        for output in ("json", "markdown", "text"):
            with self.subTest(output=output):
                result = subprocess.run([sys.executable, "-m", "src.risk_engine",
                                         "fixtures/risky-plan.json", "--format", output,
                                         "--fail-on", "high"], capture_output=True, text=True)
                self.assertEqual(result.returncode, 3)
                self.assertEqual(result.stderr, "")
                if output == "json":
                    self.assertTrue(json.loads(result.stdout)["decision"]["failed"])
                else:
                    self.assertIn("IG002", result.stdout)

    def test_empty_report_states_limits(self):
        report = report_dict(analyze_plan({"planned_values": {}}))
        self.assertEqual(report["findings"], [])
        self.assertIn("not an assurance", render_markdown(report))
