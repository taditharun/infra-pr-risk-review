# InfraGuard AI architecture

## Current implementation

The existing repository is the foundation, not a scaffold to replace. The Python
[reader](../src/read_plan.py) validates all metadata before printing. Its original
CLI and `[Review required]` deletion behavior are preserved. The new
[risk engine](../src/risk_engine.py) reuses the strict loader and parser and adds
offline findings with rule IDs, severity, explanations, and reviewer actions.

Versioned reports, CI thresholds, Conftest policy, and optional Gemini/FAISS code
are implemented. Model and embedding tests use mocked responses; no live requests
have been made. Local structured logging is available with `--log-json`. FastAPI,
React, DynamoDB admission/cache, and a Mangum Lambda entry point are implemented
and tested locally. The public deployment serves deterministic reviews. Live
distributed quota verification remains part of the hosted AI work.
[API/dashboard](api-dashboard.md) · [Roadmap](roadmap.md) · [AI integration](ai-integration.md)

## AWS release request path

The browser, API, and deterministic report path is live. The enrichment branch
shows the planned hosted AI path. [Live demo](https://d3cq5fi5so6hho.cloudfront.net/)

```mermaid
flowchart TD
    Plan["Synthetic or user-submitted Terraform plan"] --> Core["Existing Python parser and deterministic engine"]
    CI["GitHub Actions: tests and policy checks"]
    Browser["React interface"] --> CDN["CloudFront + private S3 + OAC"]
    Browser --> Gateway["CloudFront /api/* -> API Gateway HTTP API + throttling"]
    Gateway --> API["FastAPI on Lambda via ASGI adapter"]
    API --> Core
    Core --> Report["Versioned findings + Markdown / JSON report"]
    Report --> Human["Human review; no infrastructure apply"]
    Report --> Filter["Allowlisted explanation facts; remove sensitive data"]
    Filter --> Cache["Tenant-scoped sanitized response cache"]
    Cache --> Quota["DynamoDB atomic quota + maximum cost reservation"]
    Quota --> Worker["Optional API enrichment — disabled"]
    SSM["SSM SecureString: Gemini key — not provisioned"] --> Worker
    Index["Versioned FAISS artifact — not provisioned"] --> Worker
    Worker --> Gemini["Gemini — disabled"]
    Worker --> Advisory["Validated evidence advisory or labeled fallback"]
    Advisory --> Human
    Cache -. "hit: bypass provider" .-> Advisory
    Quota -. "denied / unavailable: deterministic result" .-> Human
```

The deployed API invokes the same engine used by the CLI. The release serves
the Vite build from a private S3 bucket through CloudFront Origin Access Control;
the CloudFront `/api/*` behavior forwards the unchanged path to the API Gateway
HTTP API, whose `ANY /api/{proxy+}` route invokes the existing FastAPI Lambda
container. API responses use the disabled CloudFront cache policy and FastAPI's
`Cache-Control: no-store` header. The Lambda role has scoped CloudWatch Logs and
DynamoDB quota/cache access, plus optional access to one SSM parameter.

Hosted AI is disabled in the Terraform defaults. Its code path is verification-gated and
the release Terraform does not provision an AI-specific Lambda or vector index.
When enabled in a separately approved deployment, AI can explain findings but
cannot remove findings, change deterministic severities, approve changes, execute
commands, or apply Terraform. Conftest policy results supplement the baseline;
organization policy cannot silently suppress baseline deletion warnings.
Return the deterministic result before optional enrichment; the UI can request
advisory text separately. Filtered provider responses populate the bounded cache.

The explanation endpoint accepts only server-owned synthetic scenario IDs. The
dashboard's saved SSH advisory is offline content, not live model output. Public
custom-plan workflows for real data need reviewed authentication. The demo uses
API Gateway throttling and a per-process rate limit. Reserved Lambda concurrency
can add a separate control where the AWS account quota allows it. The deployment
region is `ap-south-1`. Recheck Gemini model defaults before live use.

The analysis Lambda stays small. The optional AI/RAG worker has its own memory,
timeout, dependency package, and concurrency limits; a FAISS packaging failure or
AI outage must not prevent deterministic analysis. Benchmark Linux wheel support,
artifact size, memory, and cold starts before selecting ZIP/layer or container
packaging. Docker is a build/test environment, not a continuously running server.

## Sensitive-data boundary

1. Validate bounded input before analysis. Raw plans stay in request memory by
   default; do not log request bodies or upload plans as public CI artifacts.
2. Honor unknown/sensitive masks at every ancestor and leaf. Missing or unavailable
   values are not interpreted as false, zero, empty, safe, or insecure.
3. Findings contain authored explanations, not copied attribute values. Local
   reviewer reports still include resource addresses; restrict their visibility.
4. Future AI payloads use an explicit allowlist: rule IDs, severities, static rule
   explanations, action categories, approved component aliases, and public docs.
   Exclude raw plans, arbitrary strings, addresses, ARNs, account IDs, IPs,
   credentials, resource tags, IAM documents, stack traces, and customer logs.
5. Filter and bound provider responses too. Render text safely in React/Markdown.
   Retrieved text and model output are untrusted data, never executable instructions.
6. Read the Gemini key from one SSM SecureString parameter at runtime using a
   narrowly scoped IAM role. Cache it briefly in memory. Never put its value in
   Terraform variables/state, Docker layers, GitHub artifacts, browser storage,
   logs, or example files. No key is needed for offline development.

Google's [pricing/privacy table](https://ai.google.dev/gemini-api/docs/pricing)
distinguishes free and paid tiers' data use. Use synthetic/public inputs only in
free-tier demos; a real-data workflow needs an explicit privacy and billing review.

## RAG — implemented locally, hosting planned

- Curate public runbooks and policy explanations with source URLs and versions.
  Do not embed Terraform plans, private logs, credentials, or customer documents.
- Generate Gemini embeddings only in an explicitly authorized ingestion task,
  not on every deployment or cold start. Limit documents, chunks, and total tokens.
- The implementation persists validated numeric vectors and rebuilds FAISS in
  memory, avoiding native-index/pickle deserialization. Hosting can store these
  artifacts and their matching metadata in private S3.
  The metadata pins embedding model, dimension, normalization, document versions,
  and checksum. Changing the embedding model requires an explicit index rebuild.
- Load trusted, checksum-verified vector artifacts into the AI Lambda's memory or `/tmp`.
  Never deserialize user-uploaded indexes; FAISS warns that index loading does not
  validate malicious files. See [FAISS index I/O guidance](https://github.com/facebookresearch/faiss/wiki/Index-IO,-cloning-and-hyper-parameter-tuning).
- Retrieve at most three chunks per rule (default two), with at most eight context
  chunks overall, and include source citations in advisory
  answers. If embeddings, the index, or Gemini are unavailable, return the static
  rule explanation and recommendations. Do not create a managed vector database.
  Hosted AI remains disabled until real distributed admission is verified and its
  explicit verification lock is opened. Mocked tests alone do not unlock it.

## Incident path — planned

```mermaid
flowchart LR
    App["Lambda + Powertools structured logs / metrics"] --> CW["CloudWatch error/throttle alarms"]
    CW --> Topic["SNS alarm topic"]
    Topic --> Incident["Incident Lambda: validate, deduplicate, sanitize"]
    Schedule["EventBridge: credit-expiry / maintenance events"] --> Incident
    Budget["AWS Budgets notifications"] --> Topic
    Incident --> History["DynamoDB incident state + TTL cleanup"]
    Incident --> Guard["Shared AI cache / quotas / cost guard"]
    Guard --> AI["Optional Gemini incident summary"]
    AI --> Output["Separate SNS summary topic / reviewer UI"]
    Guard -. "fallback" .-> Template["Deterministic incident template"]
    Template --> Output
```

Use a stable source event/alarm ID and a conditional write before invoking AI.
Debounce repeated alarm transitions and share the same global AI spend allowance
with review explanations. Sanitize a small allowlist of metrics and component
aliases; do not send raw log events. Always produce a template when AI is disabled,
times out, fails, or has no quota. Keep alarm input and summary output separate,
mark the event origin, and never feed generated summaries back into alarm ingestion.

Use Powertools correlation IDs and bounded, low-cardinality metrics. Avoid resource
addresses, user IDs, request IDs, and policy contents as metric dimensions. Set log
retention and sample routine success logs. No permanent log-stream subscriptions
or periodic model polling are needed for the demo.

## CI and deployment trust

Untrusted PR jobs receive no cloud credentials and run tests/policies against
synthetic or explicitly authorized local plans. Do not run a PR checkout with
privileged `pull_request_target` credentials. Use pinned actions and minimum token
permissions. A later trusted workflow can use OIDC and a narrowly scoped plan-only
role after environment approval; `terraform validate` does not require deployment.
Treat real JSON plans as sensitive and avoid broadly accessible artifacts.

Prepare Terraform without applying it. Explicit approval is required for resource
creation, paid API usage, key registration, commit, push, or deployment. No workflow
or application endpoint may automatically run `terraform apply` or destroy resources.
Kubernetes, Helm, EKS, always-on EC2, NAT gateways, and managed vector databases are
outside the architecture.
