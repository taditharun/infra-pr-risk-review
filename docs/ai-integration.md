# Evidence-backed Gemini and RAG integration

## Data flow

```mermaid
flowchart LR
    Plan["Local Terraform plan"] --> Engine["Deterministic engine"]
    Engine --> Report["Immutable report + CI decision"]
    Engine --> Rules["Only built-in rule IDs cross AI boundary"]
    Rules --> Cache["Tenant/version scoped cache"]
    Cache --> Budget["Atomic request/token/cost admission"]
    Budget --> Query["Gemini query embeddings"]
    Query --> Search["FAISS cosine retrieval"]
    Search --> Evidence["Relevant vetted statements + retrieved context"]
    Evidence --> Model["Gemini Flash-Lite: select statement IDs"]
    Model --> Validate["Strict response + evidence validation"]
    Validate --> Advice["Approved explanations / impacts / remediation + citations"]
    Cache -. "hit" .-> Advice
    Budget -. "denied or unavailable" .-> Fallback["Authored deterministic fallback"]
    Validate -. "invalid" .-> Fallback
```

The canonical report schema and Conftest decision contain no AI fields. Optional
CLI output wraps the report and advisory as separate objects. No model response
can change severity, ordered actions, findings, policy, or CI exit status.

## Modules

- [Configuration](../src/ai/config.py): bounded environment settings; no secret
  values in the settings object. Stable default `gemini-3.5-flash-lite`, configurable
  Flash-Lite model IDs; text embeddings use `gemini-embedding-001` by default.
- [Provider](../src/ai/provider.py): official Google GenAI SDK, explicit Developer
  API selection, millisecond HTTP timeout, one SDK attempt, no tools, structured
  response, bounded output, finish-reason validation, sanitized errors, client cleanup.
- [Knowledge and retrieval](../src/ai/knowledge.py): curated official URLs, stable
  overlapping word chunks, model/dimension/corpus metadata, normalized FAISS inner
  product search for cosine similarity, relevance threshold and context bounds.
- [Local state](../src/ai/state.py): SQLite `BEGIN IMMEDIATE` admission, UTC date/month
  counters, token/cost reservations, and bounded application-expiring cache. Failed
  requests retain reservations; there is no unsafe refund after an ambiguous timeout.
- [Service](../src/ai/service.py): request allowlist, tenant-isolated cache identity,
  batch query embeddings, retrieved context, limited retries with a reservation per
  attempt, strict evidence selection and fallback. A single batch covers multiple
  rule categories when enough relevant evidence fits the bounds.
- [CLI](../src/ai_cli.py): explicit index ingestion and optional report enrichment.
  Index creation requires both enabled configuration and `--allow-live`.

## Knowledge curation and citation policy

[curated.json](../knowledge/curated.json) contains short human-authored paraphrases
of official Terraform and AWS documentation, with source URLs and rule mappings.
They are reviewed evidence statements, not scraped copies of whole pages. The
model receives retrieved chunk text and the permitted statement IDs. Every selected
statement must belong to the requested rule, match the requested section, and
occur in a retrieved chunk. Citation titles, URLs, and chunk IDs are resolved
locally from that evidence. An arbitrary URL or model-authored recommendation
cannot pass validation.

This is controlled generation rather than an unrestricted chatbot. Gemini selects
and orders the evidence; the application renders the approved text. It prioritizes
auditable grounding over novel language. Curation can still be incomplete or wrong;
official documentation can change. Human review, source refresh, and corpus version
updates remain necessary. No output should imply that an infrastructure change is safe.

Chunk boundaries can prevent a statement from being fully retrieved. Missing or
low-similarity evidence causes fallback instead of an unsupported answer. Long
multi-rule contexts also fall back when the conservative token bound is exceeded.

## Index artifacts and trust

Ingestion uses `RETRIEVAL_DOCUMENT`; queries use `RETRIEVAL_QUERY`. Vectors must be
finite, nonzero, bounded float32 arrays with the configured dimension. Model IDs,
dimensions, corpus hash, and vector checksum must match on load.

Persistence uses a small non-pickle NumPy array and a JSON manifest; loading
validates byte size and array headers before constructing FAISS in memory. No
untrusted native FAISS index or pickle is deserialized. A checksum detects corruption,
not malicious replacement of both files: artifacts must come from a trusted local
ingestion job or an access-controlled, versioned S3 location. Changing corpus,
model, or dimensions requires an explicit rebuild. There is no cold-start rebuild
and no managed vector service.

## Limits, privacy, and deployment

Defaults are documented in [.env.example](../.env.example). Provider requests include
both embeddings and generation. The local ledger enforces request counts and a
conservative UTF-8-byte token bound before each attempt, plus a planned cost bound
using $2/M input and $10/M output tariffs. Verify actual provider prices fit those
assumptions before authorizing live use; this is not an invoice reconciliation
system. SDK-internal retries are disabled; the service permits one or two attempts.
The worst-case provider time is two phases times timeout times attempts, plus local
processing; size a future Lambda timeout accordingly.

Real development keys belong only in `GEMINI_API_KEY`. The application does not
load `.env` files automatically or print keys. Hosted mode reads a Standard
SecureString using `GEMINI_PARAMETER_NAME`; Terraform stores only the parameter name
and grants `ssm:GetParameter` on its exact ARN. The parameter must be created outside
Terraform. Plans, addresses, tags, policies, passwords, and exception bodies do not
enter prompts, embedding queries, cache keys, or provider error output. The public
curated corpus alone is embedded during ingestion. Cache entries contain only
validated selections of public statements.

The `public-ssh` dashboard scenario has a bundled saved advisory for offline
demonstration. It is marked `source: saved_sample`, has no citations, and its
evidence trace explicitly records that no document retrieval or live model inference
occurred. Other unavailable explanations use deterministic bundled rules. Neither
path is a live Gemini/RAG result.

SQLite is host-local coordination, not a distributed service. The
[DynamoDB adapter](../src/ai/dynamo.py) now atomically reserves global and tenant
quotas. Hosted AI stays disabled without that verified adapter and the explicit
operator verification setting described in [API controls](api-dashboard.md).
Real-table verification has not occurred. Keep deterministic reporting independent
of this store. Provider,
retrieval, and state abstractions can support a future bounded incident fact
catalog; raw CloudWatch messages must never be passed directly to this service.

The default Docker build remains core-only. The optional `ai` target installs
pinned SDK/FAISS dependencies and runs as an unprivileged user. The release
`Dockerfile.lambda` is the lightweight API-only image; hosted AI therefore remains
disabled in that image. A separate AI-enabled Lambda image, native wheels for the
Lambda Python/CPU architecture, package-size and cold-start measurements, and
writable `/tmp` validation are still required before enabling hosted RAG. No cloud
Lambda deployment has been built or invoked.

## Validation performed

Tests use a mocked Google client and fake embedding responses while exercising
real FAISS indexing, similarity search, and artifact round trips. Socket connections
are blocked inside AI tests. They cover caching, TTL, concurrency, request/token/cost
denial, bounded retries, timeout/error fallback, false citations, unsupported claims,
malformed responses, sensitive marker filtering, and unchanged CI decisions.
No live model or embedding requests were made. Live smoke testing needs approval.
