# InfraGuard AI — Terraform Plan Risk Review

Terraform changes can delete data, expose services, or grant broad permissions.
InfraGuard reviews a Terraform plan before a person applies it, showing resource
actions and supported risks without applying infrastructure changes.

**Demo:** run the local risk-review CLI on a synthetic plan. It reports 3 resources
and 8 findings, including a database replacement, public admin ingress, and a
wildcard IAM policy:

```bash
.venv/bin/python -m src.risk_engine fixtures/risky-plan.json
```

## Verification status

| Feature | Status | Evidence |
| --- | --- | --- |
| Plan parsing, deterministic rules, and reports | Verified locally | 132 Python tests and the synthetic CLI run |
| API and Lambda handler | Verified locally | Python tests and local Lambda runtime smoke test |
| React dashboard | Verified locally | 27 frontend tests and production build |
| Saved fallback and evidence trace | Verified locally — offline only | Bundled sample says no retrieval or Gemini inference occurred |
| Gemini and RAG | Verified locally — mocked only | No live Gemini or embedding calls |
| ECR and AWS release | Not yet verified | ECR access denied; Terraform state is empty; nothing applied |
| GitHub PR trigger and incident summaries | Not implemented | Current demo reviews submitted plans and synthetic examples only |
| Live metrics and public URL | Not yet verified | API reports observability as not connected; no deployment verified |

No AWS deployment has been verified. GitHub Actions is configured for tests and
policy checks; a hosted workflow run was not verified in this assessment.

[View the automated tests](https://github.com/taditharun/infra-pr-risk-review/actions/workflows/tests.yml)

## Architecture

```mermaid
flowchart LR
    UI["React dashboard"] --> API["FastAPI: bounded input / CORS"]
    API --> Validator
    Plan["Terraform plan JSON"] --> Validator["Strict decoder and metadata validation"]
    Validator --> Summary["Original action summary"]
    Validator --> Rules["Offline deterministic risk engine"]
    Rules --> Report["Findings, severity and reviewer actions"]
    Rules --> Logs["Optional counts-only JSON logs"]
    Report --> UI
```

See the [target architecture](docs/architecture.md), [implementation roadmap](docs/roadmap.md),
[cost and AI controls](docs/cost-controls.md), and [rule catalog](docs/risk-rules.md).

### AWS release design — not deployed

Terraform in [`infra/`](infra/) is configured to serve the production Vite build from
a private, versioned S3 bucket through CloudFront Origin Access Control. An ordered
CloudFront `/api/*` behavior routes to an API Gateway HTTP API, preserves the
`/api/` prefix, and uses the AWS-managed disabled-cache policy. API Gateway invokes
the FastAPI Lambda container by an immutable ECR image digest. The release stack
includes an on-demand DynamoDB quota/cache table and table-scoped Lambda permissions.
Hosted AI stays disabled until real shared-quota tests pass. If configured later,
the Lambda role can read only the named SSM SecureString parameter; the secret value
is never managed in Terraform.

The exact approval-gated sequence, rollback procedure, public route limits, cost
estimate, and AWS-only pending checks are in the [deployment runbook](docs/deployment-runbook.md).
The local contract check verifies API route declarations against frontend calls and
Terraform routing without importing FastAPI. Run it directly:

```bash
.venv/bin/python scripts/check_deployment_contract.py
```

At 100 visits/day, the estimated AWS usage is about **$0.30–$1.10/month**, plus
small SSM use and up to $1/month of reserved Gemini use. This stays below
$10 under the stated assumptions and does not rely on credits or free tier. The
Terraform project budget is $5 with $2/$4/$5 email alerts. Neither these alerts nor
the public API controls guarantee a hard spending cap; traffic can exceed the
estimate. See the [cost assumptions](docs/cost-controls.md). Any AWS deployment
still requires explicit approval.

The ECR bootstrap identity should receive only the required ECR actions on
`arn:aws:ecr:ap-south-1:<account-id>:repository/infraguard-demo-lambda`:
`ecr:CreateRepository`, `ecr:DescribeRepositories`, `ecr:PutLifecyclePolicy`,
`ecr:GetLifecyclePolicy`, `ecr:ListTagsForResource`, and `ecr:TagResource`.
The last permission is needed for the planned repository tags. Do not grant
`AdministratorAccess` or broad ECR access. These permissions and the repository
have not been verified in AWS.

## Quick start

### Local CLI demos

From the repository root, run either the original action summary:

```bash
.venv/bin/python src/read_plan.py fixtures/plan.json
```

Or the deterministic risk review:

```bash
.venv/bin/python -m src.risk_engine fixtures/risky-plan.json
```

### Local dashboard and API

Use Python 3.12+ and Node 22.12+ (CI uses Node 24). From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-api.txt
.venv/bin/python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --no-access-log
```

In a second terminal:

```bash
cd frontend
npm ci --ignore-scripts
npm run dev
```

Open **http://127.0.0.1:5173** and click **Run sample review**. The default
**Internet-facing SSH** sample is synthetic and shows public ingress findings. Open a finding to see
its evidence, rule ID, and suggested next step, then use **JSON** or **Markdown**
beside the results heading. Expand **Choose another sample** to try the other
scenarios; **Upload a plan** retains the custom-plan workflow. The SSH scenario has a bundled,
saved offline advisory; the UI labels it saved and states that no evidence retrieval
or Gemini call occurred. GitHub PR triggers and incident summaries are not shipped.
Findings appear in severity order; **Resource changes** retains ordered actions,
search, and severity filters. Keyboard users can Tab to findings and open them with
Enter or Space. [Desktop screenshot](docs/screenshots/first-review-desktop.png) ·
[Mobile screenshot](docs/screenshots/first-review-mobile.png).
No registration, cloud access, or API key is needed. Vite proxies `/api` to the
backend. API documentation: **http://127.0.0.1:8000/docs**. For a separate production
API origin, set `VITE_API_BASE_URL` at build time; this is public configuration and
must never contain a key. The application does not automatically load `.env` files.

The UI displays actual report counts, ordered actions, deletion warnings, threshold
decisions, and reviewer recommendations. Download JSON/Markdown reports separately
from optional AI guidance. AI cannot change deterministic severity or policy
decisions; uploaded plans cannot invoke the public AI endpoint. Observability
explicitly shows **not connected**. See [API/dashboard controls](docs/api-dashboard.md)
for endpoints, DynamoDB design, tests, packaging, and hosted verification gates.

### Original CLI

**Run with Python 3.12 or newer**

```bash
python3 src/read_plan.py fixtures/plan.json
```

**Run with Docker**

```bash
docker build -t infraguard-ai:local .
docker run --rm --network none infraguard-ai:local
```

Both ways produce the same sample output:

```text
aws_s3_bucket.demo: create
```

To see a deletion warning:

```bash
python3 src/read_plan.py fixtures/delete-plan.json
```

```text
aws_s3_bucket.old_reports: delete [Review required]
```

Every action list containing `delete` receives this warning, including both
replacement orders: `delete -> create` and `create -> delete`. Resource order and
action order are preserved. An absent deletion warning does **not** mean the
resource or configuration is safe.

## Deterministic risk review

```bash
python3 -m src.risk_engine fixtures/risky-plan.json
```

The synthetic demo includes a database replacement, public administrative ingress,
and a wildcard IAM allow policy. Its report contains **3 resources and 8 findings**.
An excerpt:

```text
aws_db_instance.reports: delete -> create [Review required]
  [HIGH] IG002: The replacement includes deletion, even when creation happens first.
    Review: Review cutover order, downtime, dependencies, and rollback or recovery options.
```

Enable structured logs on stderr while keeping the report on stdout:

```bash
python3 -m src.risk_engine fixtures/risky-plan.json --log-json
```

Logs contain the service name, event name, counts, and duration. They do not contain
resource addresses, attribute values, raw policies, prompts, or credentials.
Findings use authored explanations, never raw configuration values. Resource
addresses remain visible in human reports and may contain business identifiers;
treat real reports as private.

To use the risk engine in Docker with a read-only fixture mount:

```bash
docker run --rm --network none --entrypoint python \
  -v "$PWD/fixtures:/plans:ro" infraguard-ai:local \
  /opt/planguard/risk_engine.py /plans/risky-plan.json
```

The original Docker entry point and default creation example are preserved.

## Plan parsing and errors

- The reader validates the whole plan's summary metadata before printing anything.
  A malformed later resource cannot produce a partial report.
- An empty `resource_changes` list prints nothing and succeeds. Terraform can omit
  this list; an input with a `planned_values` object is also accepted when the list
  is absent. A bare `{}` or a Terraform state file is rejected.
- Resource addresses and actions are required. Resource types are extracted when
  provided; the original minimal fixtures can omit them. The parser does not
  infer resource types from addresses.
- The Python parsing API classifies creation, modification, deletion, replacement,
  no-op, and data-source read actions. Other action names remain visible and are
  classified as `other`; any action list containing `delete` still requires review.
- The action-summary parser does not retain attribute values. Risk rules inspect
  only supported fields that are known and non-sensitive, respecting nested
  `after_unknown`, `before_sensitive`, and `after_sensitive` masks. Unknown,
  missing, null, or wrongly typed values do not establish insecure configuration.
  Raw configuration values are not retained in findings or printed.
- Malformed JSON, duplicate fields, non-standard numeric constants, invalid UTF-8,
  missing files, and invalid resource metadata produce concise errors on stderr.
  Diagnostics identify field locations without echoing plan values or tracebacks.
- If `format_version` is provided, only `1.x` is supported. New fields are ignored.
  Plans marked as errored, incomplete, or containing deferred changes are rejected
  because a complete resource review is unavailable.

| Exit code | Meaning |
| --- | --- |
| `0` | Summary generated, including plans requiring review, or no resource changes |
| `1` | Unreadable, invalid, or unsupported plan |
| `2` | Invalid CLI arguments |
| `3` | Configured deterministic severity threshold exceeded |

Warnings fail CI only when a threshold or Conftest policy is enabled. For example:

```bash
python3 -m src.risk_engine fixtures/risky-plan.json --format json --fail-on high
python3 -m src.risk_engine fixtures/risky-plan.json --format markdown
bash scripts/install-conftest.sh
.tools/conftest verify --policy policy
```

The first command writes its report and exits `3`. Report schema `1.0` is defined
in [report-v1.json](schemas/report-v1.json). Conftest denies high/critical findings
and invalid report envelopes; neither model output nor advisory text affects it.
Markdown escapes addresses and keeps them inside code elements.

Output changes, drift, full IAM effective permissions, and actual
network reachability are not assessed. This is a change review tool, not a complete
security scanner; no-op and data-source read actions do not trigger configuration
rules. Unchanged known settings on unrelated updates are generally skipped.

## Automated checks

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python3 -m unittest discover -s tests -v
bash scripts/install-conftest.sh
.tools/conftest verify --policy policy
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend test
npm --prefix frontend run build
```

The standard-library `unittest` suite covers the CLI contract and reusable parser:
all six agreed action cases, data-source reads, multiple resources, empty plans,
invalid input, risk classification, nested unknown/sensitive masks, false positives,
safe reports, and structured logs. Tests use
synthetic fixtures and temporary files; no cloud credentials or Terraform execution
are required. Core analysis/reporting has no third-party runtime dependencies.
The complete tests require the pinned development dependencies, including the
official Google SDK, NumPy, FAISS, and JSON Schema validation. AI tests block socket
connections and mock the provider; real FAISS indexing/search runs locally.

GitHub Actions runs the complete suite on pull requests and pushes to `main` using
Python 3.12, Node 24, and read-only repository permissions. It tests/builds React, checks thresholds, verifies
and evaluates Conftest, publishes a synthetic Markdown job summary, and configures
a pinned Trivy secret/misconfiguration scan. No privileged cloud credentials or
model keys are supplied. Real Terraform generation and automatic PR comments
remain approval-gated future integrations. GitHub-hosted jobs were not run locally.

For the deployment release, run these additional local checks before approval:

```bash
terraform -chdir=infra fmt -check -recursive
terraform -chdir=infra init -backend=false
terraform -chdir=infra validate
.venv/bin/python -m scripts.check_deployment_contract
npm --prefix frontend run build
```

The post-deploy `/api/health` and synthetic review check is
[`scripts/smoke_deployed.py`](scripts/smoke_deployed.py); it remains AWS-only
pending until run against the CloudFront output.

The default Docker target remains the small core analyzer. Build the optional AI
target with `docker build --target ai -t infraguard-ai:ai .`. Docker packages only
allowlisted source, curated public knowledge, and the original creation fixture;
it does not copy credentials, real plans, cached responses, or local indexes. Both
runtime targets use an unprivileged user. The Lambda image was built for
`linux/amd64` and passed a local runtime smoke test. AWS execution and full AI/RAG
Lambda packaging remain unverified.

## Optional Gemini and RAG

The official `google-genai` SDK uses configurable `GEMINI_MODEL` (default
`gemini-3.5-flash-lite`) and `GEMINI_EMBEDDING_MODEL` (default
`gemini-embedding-001`, 768 dimensions). These model IDs were checked against
[Google's Flash-Lite documentation](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite)
and [embedding documentation](https://ai.google.dev/gemini-api/docs/embeddings)
on November 28, 2026. Recheck support, pricing, and data terms before live use.

AI is disabled by default. This command safely demonstrates deterministic fallback:

```bash
python3 -m src.ai_cli review fixtures/risky-plan.json --fail-on high
```

The JSON output separates `report` from `advisory`; the exit code remains `3`.
The service sends only built-in rule IDs and authored documentation context, never
Terraform addresses, values, tags, passwords, CIDRs, or IAM policy documents.

Configuration names and safe defaults are listed in [.env.example](.env.example).
For approved local development, provide the real Gemini key through the
`GEMINI_API_KEY` environment variable; never put it in source, a committed file,
command history, Docker layers, or the frontend. Hosted code reads a Standard
SecureString from SSM using `GEMINI_PARAMETER_NAME`; Terraform stores only its
name and grants access to that one parameter. `.env` files are ignored and are
**not automatically loaded**.

**Only after explicit approval for live API usage**, configure the shell and build
the index once:

```bash
read -r -s -p 'Gemini API key: ' GEMINI_API_KEY
export GEMINI_API_KEY
export INFRAGUARD_AI_ENABLED=true
export GEMINI_MODEL=gemini-3.5-flash-lite
export GEMINI_EMBEDDING_MODEL=gemini-embedding-001
python3 -m src.ai_cli index --allow-live
python3 -m src.ai_cli review fixtures/risky-plan.json
```

Index creation embeds the curated public corpus; review uses query embeddings and
Gemini generation on cache misses. Both consume API requests and may incur charges.
There is no automatic document fetching or index rebuilding. Without a valid index,
key, quota, dependency, or validated response, the deterministic report still works.

Gemini selects and orders **vetted evidence statement IDs** for explanations,
potential impacts, and remediation. The application validates rule relevance and
retrieved-chunk membership, then supplies approved text and official URLs itself.
Invented links, unsupported statement IDs, extra prose, and severity/policy fields
are rejected. This intentionally limits free-form generation; it cannot guarantee
that the human-curated corpus is complete or infallible.

Defaults: 10-second request timeout, one attempt (configurable up to two), 5 total
provider requests/day, 50/month, 100,000 reserved tokens/month, 512 output tokens,
and a 24-hour tenant-scoped cache. UTF-8 byte counts plus an envelope allowance
conservatively bound input tokens; oversized context falls back. Every retry and
embedding call consumes quota. SQLite admission is transactional across local
processes, with a conservative $1 monthly reservation allowance; tariffs are
planning bounds, not authoritative billing data.

For Lambda, SDK/native dependencies must be built for the selected Linux runtime
and architecture. Use `/tmp` for disposable artifacts, or load a trusted private
S3 artifact. AI deliberately falls back in Lambda without an injected distributed
quota adapter and explicit real-table verification; per-container SQLite cannot enforce a shared budget. Provider,
retrieval, and admission interfaces can be reused by a future incident adapter.
See [AI implementation and limitations](docs/ai-integration.md).

## Target technology stack

| Layer | Selected technologies | Current status |
| --- | --- | --- |
| Analysis | Python, Terraform plan JSON | Implemented |
| Policy and delivery | OPA/Conftest, Docker, GitHub Actions, Trivy | Reports, thresholds, tested Rego, and CI scanner configuration implemented |
| API and UI | FastAPI, React | Implemented locally: scenarios, uploads, themes, reports, guarded AI |
| AI and retrieval | Gemini API, Gemini embeddings, FAISS | Implemented with mocked tests; disabled by default; no live calls made |
| AWS runtime | Lambda, API Gateway, private S3, CloudFront, on-demand DynamoDB | Terraform prepared; nothing provisioned |
| Operations | CloudWatch, Lambda Powertools, SNS, EventBridge, AWS Budgets | Local JSON logs implemented; AWS integration planned |
| State and secrets | DynamoDB quotas/cache; SSM Parameter Store SecureString | Adapter and IAM scope prepared; live verification and SSM parameter creation not done |

Kubernetes, Helm, EKS, continuously running EC2 instances, NAT gateways, and
managed vector databases are excluded. Terraform fixtures can describe resources
such as databases or instances without deploying them as platform dependencies.

## Project milestones

1. Complete: verify deletion detection and both replacement orders.
2. Complete: validate plan parsing, metadata extraction, and automated coverage.
3. Complete: offline deterministic risk rules, explanations, initial severity,
   reviewer actions, and safe local structured logging.
4. Complete locally: versioned reports, thresholds, Conftest policies, and CI scan/summary configuration.
5. Complete locally: transactional quotas, conservative cost reservations, TTL cache, and allowlisted AI input. The DynamoDB adapter is implemented and mock-tested; real-table/IAM verification is required before hosted AI is enabled.
6. Complete offline: official Gemini SDK adapter, curated-document chunking/embeddings, FAISS retrieval, citation validation, and mocked generation/fallback tests. Live validation requires approval.
7. Complete locally: FastAPI/React, input/privacy controls, distributed quota/cache adapter and hosted lock, API/UI/concurrency tests, production build, Docker/Lambda packaging.
8. Prepare approval-gated AWS Terraform and cost/observability configuration.
9. Add a separate, authenticated incident-summary pipeline and a real GitHub PR trigger; neither is implemented.
10. Validate reliability, security, cost assumptions, and the public portfolio demonstration.

The [roadmap](docs/roadmap.md) defines acceptance checks and deployment gates.
Cloud cost monitors, real distributed-table verification, GitHub PR ingestion,
incident automation, and the public deployment remain unverified. Live-provider smoke
testing needs approval; full AI/RAG Lambda packaging and cold-start measurements
remain release checks. The lightweight API and Lambda images build and pass offline
handler smoke checks; these are not deployed cloud measurements.

The tool assists human review and must not automatically apply infrastructure
changes. No warning or passing test suite is a guarantee of infrastructure safety.
