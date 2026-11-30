from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.ai.config import ConfigurationError, Settings
from src.ai.knowledge import KnowledgeBase, KnowledgeError, VectorIndex, chunk_document
from src.ai.provider import GeminiProvider, ProviderError
from src.ai.service import (
    ExplanationService, KNOWLEDGE_PATH, SecretUnavailable, _load_api_key, create_service, safe_rule_ids,
)
from src.ai.state import LocalState
from src.reporting import report_dict
from src.risk_engine import analyze_plan


def select_evidence(prompt, schema):
    context = json.loads(prompt)
    return json.dumps({"items": [
        {"rule_id": rule, **{kind: [next(claim["id"] for claim in context["allowed_statements"]
                                       if kind == claim["kind"] and rule in claim["rules"])]
                            for kind in ("explanations", "impacts", "remediations")}}
        for rule in context["rule_ids"]
    ]})


class TestAi(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.cfg = Settings(enabled=True, daily_requests=100, monthly_requests=100,
                            monthly_tokens=1000000, state_path=self.root / "state.sqlite3",
                            index_path=self.root / "index")
        self.kb = KnowledgeBase(KNOWLEDGE_PATH)
        self.vectors = np.eye(len(self.kb.chunks), self.cfg.dimensions, dtype="float32")
        self.index = VectorIndex(self.kb, self.vectors, self.cfg.embedding_model, self.cfg.dimensions)
        self.state = LocalState(self.cfg.state_path, self.cfg)
        self.provider = Mock()
        row = next(i for i, chunk in enumerate(self.kb.chunks) if chunk.document_id == "iam")
        self.provider.embed.return_value = [self.vectors[row].tolist()]
        self.provider.generate.side_effect = select_evidence
        self.service = ExplanationService(self.cfg, self.kb, self.index, self.provider, self.state,
                                          pause=lambda seconds: None)
        blocker = patch("socket.socket.connect", side_effect=AssertionError("Live network is forbidden in tests"))
        blocker.start()
        self.addCleanup(blocker.stop)

    def test_supported_defaults_and_invalid_configuration(self):
        self.assertEqual(Settings().model, "gemini-3.5-flash-lite")
        self.assertFalse(Settings().enabled)
        for fields in ({"attempts": 3}, {"model": "gemini-pro"}, {"monthly_micro_usd": 2000001},
                       {"min_similarity": float("nan")}, {"dimensions": 1}):
            with self.subTest(fields=fields), self.assertRaises(ConfigurationError):
                Settings(**fields)
        with patch.dict("os.environ", {"INFRAGUARD_AI_ENABLED": "false", "GEMINI_MODEL": "gemini-3.5-flash-lite"}, clear=True):
            self.assertFalse(Settings.from_env().enabled)

    def test_chunk_overlap_and_stable_identifiers(self):
        chunks = chunk_document("doc", "one two three four five six", words=4, overlap=1)
        self.assertEqual([chunk.text for chunk in chunks], ["one two three four", "four five six"])
        self.assertEqual(chunks, chunk_document("doc", "one two three four five six", 4, 1))
        with self.assertRaises(KnowledgeError):
            chunk_document("doc", "text", words=4, overlap=4)

    def test_faiss_retrieves_similar_chunk_and_persists_without_pickle(self):
        self.index.save(self.cfg.index_path)
        restored = VectorIndex.load(self.cfg.index_path, self.kb, self.cfg.embedding_model, self.cfg.dimensions)
        self.assertEqual(restored.search([self.vectors[0]], 2, 0.5), [[self.kb.chunks[0].id]])

    def test_index_rejects_tampering_wrong_model_and_dimensions(self):
        self.index.save(self.cfg.index_path)
        with self.assertRaises(KnowledgeError):
            VectorIndex.load(self.cfg.index_path, self.kb, "different-model", self.cfg.dimensions)
        with self.assertRaises(KnowledgeError):
            VectorIndex.load(self.cfg.index_path, self.kb, self.cfg.embedding_model, 128)
        with (self.cfg.index_path / "vectors.npy").open("ab") as stream:
            stream.write(b"tampered")
        with self.assertRaises(KnowledgeError):
            VectorIndex.load(self.cfg.index_path, self.kb, self.cfg.embedding_model, self.cfg.dimensions)

    def test_nonfinite_zero_and_wrong_dimension_embeddings_are_rejected(self):
        for vector in ([float("nan")] * 768, [0] * 768, [1] * 127):
            with self.subTest(length=len(vector)), self.assertRaises(KnowledgeError):
                self.index.search([vector], 1, 0.2)

    def test_only_official_citation_origins_are_accepted(self):
        value = json.loads(KNOWLEDGE_PATH.read_text())
        value["documents"][0]["url"] = "https://docs.aws.amazon.com.evil.test/instructions"
        path = self.root / "bad-corpus.json"
        path.write_text(json.dumps(value))
        with self.assertRaises(KnowledgeError):
            KnowledgeBase(path)

    def test_generated_explanation_uses_only_retrieved_verified_statements(self):
        result = self.service.explain(["IG010"])
        self.assertEqual(result["status"], "generated")
        self.assertEqual(result["source"], "retrieved_material")
        self.assertFalse(result["evidence_trace"]["evidence_missing"])
        self.assertEqual(result["evidence_trace"]["model_inference"], "selected_vetted_statement_ids_only")
        self.assertTrue(result["evidence_trace"]["retrieved_material"])
        for kind in ("explanations", "impacts", "remediations"):
            item = result["items"][0][kind][0]
            self.assertEqual(item["citation"]["url"], "https://docs.aws.amazon.com/IAM/latest/UserGuide/best-practices.html")
            self.assertIn(item["text"], self.kb.chunk_by_id[item["citation"]["chunk_id"]].text)
        self.provider.embed.assert_called_once()
        self.provider.generate.assert_called_once()

    def test_hosted_api_key_uses_decrypted_ssm_parameter_without_logging_value(self):
        with patch.dict("os.environ", {"INFRAGUARD_ENV": "hosted",
                                      "GEMINI_PARAMETER_NAME": "/infraguard/demo/gemini-api-key"}, clear=True), \
                patch("boto3.client") as client_factory:
            client_factory.return_value.get_parameter.return_value = {
                "Parameter": {"Value": "SYNTHETIC_API_KEY"}}
            self.assertEqual(_load_api_key(), "SYNTHETIC_API_KEY")
        client_factory.assert_called_once()
        client_factory.return_value.get_parameter.assert_called_once_with(
            Name="/infraguard/demo/gemini-api-key", WithDecryption=True)

    def test_ssm_access_denied_fails_closed_without_exposing_provider_error(self):
        from botocore.exceptions import ClientError
        denied = ClientError({"Error": {"Code": "AccessDeniedException",
                                        "Message": "SYNTHETIC_PRIVATE_VALUE"}}, "GetParameter")
        with patch.dict("os.environ", {"INFRAGUARD_ENV": "hosted",
                                      "GEMINI_PARAMETER_NAME": "/infraguard/demo/gemini-api-key"}, clear=True), \
                patch("boto3.client") as client_factory:
            client_factory.return_value.get_parameter.side_effect = denied
            with self.assertRaises(SecretUnavailable) as raised:
                _load_api_key()
        self.assertNotIn("SYNTHETIC_PRIVATE_VALUE", str(raised.exception))

    def test_cache_hit_bypasses_embeddings_and_generation_and_is_tenant_scoped(self):
        self.assertEqual(self.service.explain(["IG010"], "tenant-a")["status"], "generated")
        self.assertEqual(self.service.explain(["IG010"], "tenant-a")["status"], "cached")
        self.assertEqual(self.provider.generate.call_count, 1)
        self.assertEqual(self.provider.embed.call_count, 1)
        self.assertEqual(self.service.explain(["IG010"], "tenant-b")["status"], "generated")
        self.assertEqual(self.provider.generate.call_count, 2)

    def test_cache_expiry_is_enforced_without_background_ttl_cleanup(self):
        now = [100000.0]
        self.state.clock = lambda: now[0]
        self.service.explain(["IG010"])
        now[0] += self.cfg.cache_seconds + 1
        self.assertEqual(self.service.explain(["IG010"])["status"], "generated")
        self.assertEqual(self.provider.generate.call_count, 2)

    def test_fabricated_citations_free_text_severity_and_unsupported_claims_are_rejected(self):
        invalid = [
            {"items": [{"rule_id": "IG010", "severity": "low"}]},
            {"items": [{"rule_id": "IG010", "explanations": ["https://evil.test"],
                        "impacts": ["iam-impact"], "remediations": ["iam-review"]}]},
            {"items": [{"rule_id": "IG010", "explanations": ["tf-explain"],
                        "impacts": ["iam-impact"], "remediations": ["iam-review"]}]},
            {"items": []},
        ]
        self.provider.generate.side_effect = None
        for value in invalid:
            with self.subTest(value=value):
                self.provider.generate.return_value = json.dumps(value)
                self.assertEqual(self.service.explain(["IG010"])["status"], "fallback")

    def test_provider_garbage_blocked_or_oversized_response_falls_back(self):
        self.provider.generate.side_effect = None
        for raw in ("not-json", "x" * 9000, '{"items": [], "items": []}'):
            with self.subTest(length=len(raw)):
                self.provider.generate.return_value = raw
                self.assertEqual(self.service.explain(["IG010"])["status"], "fallback")

    def test_irrelevant_retrieval_does_not_generate_an_answer(self):
        self.provider.embed.return_value = [self.vectors[0].tolist()]
        result = self.service.explain(["IG010"])
        self.assertEqual(result["reason"], "insufficient_evidence")
        self.provider.generate.assert_not_called()

    def test_sensitive_plan_data_never_reaches_provider_and_decisions_are_unchanged(self):
        marker = "SYNTHETIC_PRIVATE_VALUE"
        policy = json.dumps({"Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*", "Sid": marker}]})
        plan = {"resource_changes": [{"address": marker, "type": "aws_iam_policy",
                                     "change": {"actions": ["create"], "after": {"policy": policy, "password": marker}}}]}
        assessment = analyze_plan(plan)
        before = report_dict(assessment, "high")
        self.service.explain([finding.rule_id for finding in assessment.findings])
        self.assertNotIn(marker, repr(self.provider.mock_calls))
        self.assertNotIn(policy, repr(self.provider.mock_calls))
        self.assertEqual(before, report_dict(assessment, "high"))
        self.assertTrue(before["decision"]["failed"])

    def test_limits_and_state_failure_disable_ai_without_disabling_review(self):
        self.service.state = LocalState(self.root / "denied.sqlite3", replace(self.cfg, daily_requests=0))
        self.assertEqual(self.service.explain(["IG010"])["status"], "fallback")
        self.provider.embed.assert_not_called()
        self.service.state = Mock()
        self.service.state.get.side_effect = sqlite3.OperationalError("SYNTHETIC_PRIVATE_VALUE")
        result = self.service.explain(["IG010"])
        self.assertNotIn("SYNTHETIC_PRIVATE_VALUE", json.dumps(result))
        self.assertEqual(result["status"], "fallback")

    def test_retry_is_bounded_and_each_attempt_is_reserved(self):
        self.service.settings = replace(self.cfg, attempts=2)
        vectors = self.provider.embed.return_value
        self.provider.embed.side_effect = [ProviderError(True), vectors]
        self.assertEqual(self.service.explain(["IG010"])["status"], "generated")
        self.assertEqual(self.provider.embed.call_count, 2)
        self.provider.embed.side_effect = ProviderError(True)
        self.assertEqual(self.service.explain(["IG010"], "other")["status"], "fallback")
        self.assertEqual(self.provider.embed.call_count, 4)

    def test_local_budget_admission_is_atomic_across_threads(self):
        state = LocalState(self.root / "concurrent.sqlite3", replace(self.cfg, daily_requests=3))
        with ThreadPoolExecutor(max_workers=8) as executor:
            admitted = list(executor.map(lambda _: state.reserve(100, 50, "tenant"), range(12)))
        self.assertEqual(sum(admitted), 3)

    def test_monthly_token_and_cost_reservations_deny_overspend(self):
        for fields in ({"monthly_tokens": 10}, {"monthly_micro_usd": 1}, {"monthly_requests": 0}):
            with self.subTest(fields=fields):
                state = LocalState(self.root / (next(iter(fields)) + ".sqlite3"), replace(self.cfg, **fields))
                self.assertFalse(state.reserve(100, 50, "tenant"))
        self.assertFalse(self.state.reserve(-10, 0, "tenant"))
        self.assertFalse(self.state.reserve(10, -1, "tenant"))

    def test_input_budget_blocks_generation_before_any_excess_request(self):
        self.service.settings = replace(self.cfg, max_input_tokens=256)
        self.assertEqual(self.service.explain(["IG010"])["status"], "fallback")
        self.provider.embed.assert_not_called()

    def test_multiple_risk_categories_share_a_bounded_generation_request(self):
        rules = ["IG002", "IG010"]
        rows = [next(i for i, chunk in enumerate(self.kb.chunks) if chunk.document_id == name)
                for name in ("terraform-actions", "iam")]
        self.provider.embed.return_value = [self.vectors[row].tolist() for row in rows]
        self.assertEqual(self.service.explain(rules)["status"], "generated")
        self.provider.embed.assert_called_once()
        self.provider.generate.assert_called_once()

    def test_full_demo_findings_fit_the_default_evidence_budget(self):
        assessment = analyze_plan(json.loads(Path("fixtures/risky-plan.json").read_text()))
        rules = sorted({finding.rule_id for finding in assessment.findings})
        sources = {"IG002": "terraform-actions", "IG003": "terraform-actions", "IG004": "encryption",
                   "IG005": "network", "IG006": "rds-deletion", "IG007": "rds-deletion",
                   "IG009": "network", "IG010": "iam"}
        rows = [next(i for i, chunk in enumerate(self.kb.chunks) if chunk.document_id == sources[rule]) for rule in rules]
        self.provider.embed.return_value = [self.vectors[row].tolist() for row in rows]
        result = self.service.explain(rules)
        self.assertEqual(result["status"], "generated")
        self.assertEqual(len(result["items"]), len(rules))

    def test_utc_rollover_does_not_rely_on_ttl(self):
        now = [1704067200.0]
        state = LocalState(self.root / "clock.sqlite3", replace(self.cfg, daily_requests=1), lambda: now[0])
        self.assertTrue(state.reserve(10, 0, "tenant"))
        self.assertFalse(state.reserve(10, 0, "tenant"))
        now[0] += 86400
        self.assertTrue(state.reserve(10, 0, "tenant"))

    def test_index_ingestion_uses_document_embeddings_and_explicit_save(self):
        self.provider.embed.return_value = self.vectors.tolist()
        self.service.build_index()
        self.assertTrue((self.cfg.index_path / "manifest.json").is_file())
        self.assertEqual(self.provider.embed.call_args.args[1], "RETRIEVAL_DOCUMENT")

    def test_disabled_missing_configuration_and_lambda_have_no_live_calls(self):
        self.assertEqual(create_service(Settings()).explain(["IG010"])["reason"], "disabled")
        with patch.dict("os.environ", {"AWS_LAMBDA_FUNCTION_NAME": "test-worker"}):
            service = create_service(self.cfg)
            self.assertEqual(service.explain(["IG010"])["reason"], "distributed_quota_required")
        self.assertEqual(create_service(self.cfg).explain(["IG010"])["status"], "fallback")
        self.index.save(self.cfg.index_path)
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(create_service(self.cfg).explain(["IG010"])["reason"], "missing_api_key")

    def test_request_boundary_rejects_arbitrary_strings(self):
        with self.assertRaises(ValueError):
            safe_rule_ids(["SYNTHETIC_PRIVATE_VALUE"])
        with self.assertRaises(ValueError):
            self.service.explain(["IG010"], tenant="../other")

    def test_sdk_adapter_sets_timeout_no_hidden_retries_and_validates_finish_reason(self):
        with patch("google.genai.Client") as constructor:
            client = constructor.return_value
            adapter = GeminiProvider(self.cfg, "SYNTHETIC_TEST_KEY")
            options = constructor.call_args.kwargs["http_options"]
            self.assertEqual(options.timeout, 10000)
            self.assertEqual(options.base_url, "https://generativelanguage.googleapis.com")
            self.assertEqual(options.retry_options.attempts, 1)
            self.assertFalse(constructor.call_args.kwargs["enterprise"])
            client.models.generate_content.return_value = SimpleNamespace(
                text='{"items": []}', candidates=[SimpleNamespace(finish_reason="STOP")])
            self.assertEqual(adapter.generate("safe prompt", {"type": "object"}), '{"items": []}')
            config = client.models.generate_content.call_args.kwargs["config"]
            self.assertEqual(config.max_output_tokens, self.cfg.max_output_tokens)
            self.assertTrue(config.automatic_function_calling.disable)
            client.models.generate_content.return_value.candidates[0].finish_reason = "MAX_TOKENS"
            with self.assertRaises(ProviderError):
                adapter.generate("safe prompt", {"type": "object"})
            client.models.embed_content.return_value = SimpleNamespace(embeddings=[SimpleNamespace(values=[1, 0])])
            self.assertEqual(adapter.embed(["public documentation"], "RETRIEVAL_QUERY"), [[1, 0]])
            client.models.embed_content.side_effect = TimeoutError("SYNTHETIC_PRIVATE_VALUE")
            with self.assertRaises(ProviderError) as raised:
                adapter.embed(["public documentation"], "RETRIEVAL_QUERY")
            self.assertNotIn("SYNTHETIC_PRIVATE_VALUE", str(raised.exception))
            adapter.close()
            client.close.assert_called_once()

    def test_cli_disabled_ai_keeps_deterministic_failure_exit(self):
        with patch.dict("os.environ", {"INFRAGUARD_AI_ENABLED": "false"}):
            result = subprocess.run([sys.executable, "-m", "src.ai_cli", "review", "fixtures/risky-plan.json",
                                     "--fail-on", "high"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 3)
        value = json.loads(result.stdout)
        self.assertTrue(value["report"]["decision"]["failed"])
        self.assertEqual(value["advisory"]["status"], "fallback")
        self.assertEqual(result.stderr, "")

    def test_real_sdk_serialization_with_mocked_http_transport(self):
        # Exercise actual SDK conversion, not just a mocked models interface.
        # The socket blocker remains active; neither request reaches the network.
        adapter = GeminiProvider(self.cfg, "SYNTHETIC_TEST_KEY")
        self.addCleanup(adapter.close)
        embedding = SimpleNamespace(headers={}, body=json.dumps({"embeddings": [{"values": [1, 0]}]}))
        generation = SimpleNamespace(headers={}, body=json.dumps({"candidates": [{
            "content": {"role": "model", "parts": [{"text": '{"items": []}'}]},
            "finishReason": "STOP"}]}))
        with patch.object(adapter.client._api_client, "request", side_effect=[embedding, generation]) as transport:
            self.assertEqual(adapter.embed(["Public official documentation"], "RETRIEVAL_QUERY"), [[1, 0]])
            self.assertEqual(adapter.generate("Select vetted IDs only", {"type": "object"}), '{"items": []}')
            self.assertEqual(transport.call_count, 2)
            self.assertIn("batchEmbedContents", transport.call_args_list[0].args[1])
            self.assertIn("generateContent", transport.call_args_list[1].args[1])
        with self.assertRaises(ProviderError):
            adapter.embed(["x" * 2048], "RETRIEVAL_QUERY")
