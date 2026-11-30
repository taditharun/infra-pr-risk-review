"""Evidence-constrained explanation orchestration; reusable provider/state boundaries."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
from time import sleep

from ..read_plan import _unique_object, _reject_nonfinite_number
from ..risk_engine import RULES
from .config import Settings
from .knowledge import KnowledgeBase, VectorIndex
from .provider import GeminiProvider, ProviderError
from .state import LocalState
from .dynamo import DynamoState


KINDS = ("explanations", "impacts", "remediations")
PROMPT_VERSION = "evidence-selection-v1"
KNOWLEDGE_PATH = Path(__file__).resolve().parents[2] / "knowledge" / "curated.json"
SAVED_SAMPLE_PATH = Path(__file__).with_name("saved_sample.json")
SAVED_SAMPLE = json.loads(SAVED_SAMPLE_PATH.read_text(encoding="utf-8"))


def safe_rule_ids(rule_ids):
    if not isinstance(rule_ids, (list, tuple)) or len(rule_ids) > 100:
        raise ValueError("Unsupported explanation request.")
    if any(not isinstance(rule, str) or rule not in RULES for rule in rule_ids):
        raise ValueError("Unsupported explanation request.")
    return sorted(set(rule_ids))


def fallback(rule_ids, reason):
    return {"status": "fallback", "source": "bundled_rules", "reason": reason,
            "evidence_trace": {"retrieved_material": [], "model_inference": "none",
                               "evidence_missing": True}, "items": [
        {"rule_id": rule, "explanations": [{"text": RULES[rule][1], "citation": None}],
         "impacts": [{"text": "Impact depends on the affected resource and deployment context.", "citation": None}],
         "remediations": [{"text": RULES[rule][2], "citation": None}]}
        for rule in rule_ids
    ]}


def saved_sample(reason):
    advisory = deepcopy(SAVED_SAMPLE["advisory"])
    advisory["reason"] = reason
    return advisory


class SecretUnavailable(Exception):
    pass


def _load_api_key():
    hosted = bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME")) or os.getenv("INFRAGUARD_ENV", "local") != "local"
    if not hosted:
        return os.getenv("GEMINI_API_KEY", "")

    parameter_name = os.getenv("GEMINI_PARAMETER_NAME", "")
    if not parameter_name:
        return ""
    import boto3
    from botocore.config import Config
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        client = boto3.client("ssm", config=Config(
            connect_timeout=2, read_timeout=3,
            retries={"mode": "standard", "total_max_attempts": 2}))
        value = client.get_parameter(Name=parameter_name, WithDecryption=True)["Parameter"]["Value"]
        if not isinstance(value, str) or not value:
            raise SecretUnavailable
        return value
    except (BotoCoreError, ClientError, KeyError, TypeError):
        raise SecretUnavailable from None


class ExplanationService:
    def __init__(self, settings: Settings, knowledge=None, index=None, provider=None, state=None,
                 unavailable_reason="disabled", pause=sleep):
        self.settings, self.knowledge, self.index = settings, knowledge, index
        self.provider, self.state, self.pause = provider, state, pause
        self.unavailable_reason = unavailable_reason

    def _call(self, method, input_bound, output_bound, tenant, *args):
        if input_bound > self.settings.max_input_tokens:
            raise ProviderError()
        for attempt in range(self.settings.attempts):
            if not self.state.reserve(input_bound, output_bound, tenant):
                raise ProviderError()
            try:
                return method(*args)
            except ProviderError as error:
                if not error.retryable or attempt + 1 == self.settings.attempts:
                    raise
                self.pause(0.1 * (attempt + 1))
        raise ProviderError()

    def build_index(self):
        if not self.settings.enabled or not self.provider or not self.state or not self.knowledge:
            raise ProviderError()
        texts = [chunk.text for chunk in self.knowledge.chunks]
        # UTF-8 bytes plus a fixed envelope allowance conservatively bound text
        # input tokens, avoiding a separate count-tokens API request.
        bound = sum(len(text.encode("utf-8")) for text in texts) + 512
        vectors = self._call(self.provider.embed, bound, 0, "index-ingestion", texts, "RETRIEVAL_DOCUMENT")
        self.index = VectorIndex(self.knowledge, vectors, self.settings.embedding_model, self.settings.dimensions)
        self.index.save(self.settings.index_path)

    def _validate(self, payload, chunk_ids, rule_ids, status):
        if not isinstance(payload, dict) or set(payload) != {"items"} or not isinstance(payload["items"], list):
            raise ValueError("Invalid evidence response.")
        if not set(chunk_ids) <= self.knowledge.chunk_by_id.keys():
            raise ValueError("Invalid evidence context.")
        allowed = self.knowledge.allowed_claims(chunk_ids, rule_ids)
        items, seen = [], set()
        for item in payload["items"]:
            if not isinstance(item, dict) or set(item) != {"rule_id", *KINDS}:
                raise ValueError("Invalid evidence fields.")
            rule = item["rule_id"]
            if not isinstance(rule, str) or rule not in rule_ids or rule in seen:
                raise ValueError("Invalid rule selection.")
            seen.add(rule)
            output = {"rule_id": rule}
            for kind in KINDS:
                identifiers = item[kind]
                if (not isinstance(identifiers, list) or not 1 <= len(identifiers) <= 2
                        or any(not isinstance(value, str) for value in identifiers)
                        or len(set(identifiers)) != len(identifiers)):
                    raise ValueError("Invalid evidence selection.")
                output[kind] = []
                for identifier in identifiers:
                    claim = allowed.get(identifier)
                    if not claim or claim["kind"] != kind or rule not in claim["rules"]:
                        raise ValueError("Unsupported evidence selection.")
                    document = self.knowledge.documents[claim["document_id"]]
                    output[kind].append({"text": claim["text"], "citation": {
                        "url": document["url"], "title": document["title"], "chunk_id": claim["chunk_id"],
                    }})
            items.append(output)
        if seen != set(rule_ids):
            raise ValueError("Incomplete evidence response.")
        retrieved = []
        seen_sources = set()
        for item in items:
            for kind in KINDS:
                for entry in item[kind]:
                    citation = entry["citation"]
                    identity = (citation["url"], citation["chunk_id"])
                    if identity not in seen_sources:
                        seen_sources.add(identity)
                        retrieved.append(citation)
        return {"status": status, "source": "retrieved_material", "reason": "validated_evidence",
                "evidence_trace": {"retrieved_material": retrieved,
                                   "model_inference": "selected_vetted_statement_ids_only",
                                   "evidence_missing": False}, "items": items}

    def explain(self, rule_ids, tenant="local"):
        rules = safe_rule_ids(rule_ids)
        if not isinstance(tenant, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", tenant):
            raise ValueError("Invalid explanation tenant.")
        if not rules:
            return fallback(rules, "no_findings")
        if not self.settings.enabled or not all((self.provider, self.state, self.index, self.knowledge)):
            return fallback(rules, self.unavailable_reason)
        identity = {"tenant": tenant, "rules": rules, "model": self.settings.model,
                    "embedding_model": self.settings.embedding_model, "dimensions": self.settings.dimensions,
                    "corpus": self.knowledge.fingerprint, "prompt": PROMPT_VERSION,
                    "retrieval": [self.settings.top_k, self.settings.min_similarity],
                    "catalog": RULES, "output_tokens": self.settings.max_output_tokens}
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        try:
            cached = self.state.get(key)
            if cached is not None:
                try:
                    return self._validate(cached["response"], cached["chunks"], rules, "cached")
                except (ValueError, KeyError, TypeError):
                    pass
            queries = [RULES[rule][1] + " " + RULES[rule][2] for rule in rules]
            vectors = self._call(self.provider.embed, sum(len(query.encode()) for query in queries) + 512,
                                 0, tenant, queries, "RETRIEVAL_QUERY")
            if len(vectors) != len(rules):
                return fallback(rules, "invalid_embeddings")
            groups = self.index.search(vectors, self.settings.top_k, self.settings.min_similarity)
            chunks = list(dict.fromkeys(chunk for group in groups for chunk in group))[:8]
            allowed = self.knowledge.allowed_claims(chunks, rules)
            if not all(any(claim["kind"] == kind and rule in claim["rules"] for claim in allowed.values())
                       for rule in rules for kind in KINDS):
                return fallback(rules, "insufficient_evidence")
            context = {"task": "Select evidence for each deterministic risk rule. Return IDs only.",
                       "rule_ids": rules,
                       "retrieved_chunks": [{"id": chunk, "text": self.knowledge.chunk_by_id[chunk].text} for chunk in chunks],
                       "allowed_statements": [{"id": identifier, "kind": claim["kind"], "rules": claim["rules"],
                                                "chunk_id": claim["chunk_id"]} for identifier, claim in allowed.items()]}
            prompt = json.dumps(context, sort_keys=True)
            enum = sorted(allowed)
            item_schema = {"type": "object", "additionalProperties": False,
                           "required": ["rule_id", *KINDS],
                           "properties": {"rule_id": {"type": "string", "enum": rules}, **{
                               kind: {"type": "array", "minItems": 1, "maxItems": 2,
                                      "items": {"type": "string", "enum": enum}} for kind in KINDS}}}
            schema = {"type": "object", "additionalProperties": False, "required": ["items"],
                      "properties": {"items": {"type": "array", "minItems": len(rules),
                                                "maxItems": len(rules), "items": item_schema}}}
            raw = self._call(self.provider.generate, len(prompt.encode()) + len(json.dumps(schema).encode()) + 512,
                             self.settings.max_output_tokens, tenant, prompt, schema)
            if not isinstance(raw, str) or len(raw.encode()) > 8192:
                return fallback(rules, "invalid_response")
            payload = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_nonfinite_number)
            result = self._validate(payload, chunks, rules, "generated")
            self.state.put(key, {"response": payload, "chunks": chunks})
            return result
        except Exception:
            # Neither upstream exception text nor unvalidated output reaches logs,
            # reports, or cache. Deterministic findings remain available.
            return fallback(rules, "enrichment_unavailable")

    def close(self):
        if self.provider:
            self.provider.close()


def create_service(settings: Settings, *, for_index=False, state=None):
    if not settings.enabled:
        return ExplanationService(settings)
    hosted = os.getenv("AWS_LAMBDA_FUNCTION_NAME") or os.getenv("INFRAGUARD_ENV", "local") != "local"
    if hosted and not (isinstance(state, DynamoState) and state.hosted_verified):
        return ExplanationService(settings, unavailable_reason="distributed_quota_required")
    provider = None
    try:
        knowledge = KnowledgeBase(KNOWLEDGE_PATH)
        index = None if for_index else VectorIndex.load(settings.index_path, knowledge,
                                                        settings.embedding_model, settings.dimensions)
        try:
            api_key = _load_api_key()
        except SecretUnavailable:
            return ExplanationService(settings, unavailable_reason="secret_unavailable")
        if not api_key:
            return ExplanationService(settings, unavailable_reason="missing_api_key")
        provider = GeminiProvider(settings, api_key)
        state = state or LocalState(settings.state_path, settings)
        return ExplanationService(settings, knowledge, index, provider, state,
                                  unavailable_reason="index_unavailable")
    except Exception:
        if provider:
            provider.close()
        return ExplanationService(settings, unavailable_reason="configuration_or_index_unavailable")
