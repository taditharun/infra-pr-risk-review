# API, dashboard, and distributed usage controls

Milestone 7 extends the existing engine, CLI, report schema, policy, and AI service.
No endpoint runs Terraform or deploys infrastructure.

```mermaid
flowchart TD
    React[React: scenario or transient plan upload] --> Boundary[FastAPI: byte / field / CORS / rate checks]
    Boundary --> Engine[Existing deterministic engine]
    Engine --> Report[Canonical report + Markdown + threshold decision]
    Report --> Human[Human reviewer]
    React -. approved scenario ID only .-> Rules[Recompute server-owned scenario rules]
    Rules --> Cache[Validated evidence cache]
    Cache -. miss .-> Quota[Atomic DynamoDB reservation]
    Quota -. admitted + hosted gate verified .-> RAG[Gemini + curated FAISS context]
    RAG --> Evidence[Validate evidence IDs and official citations]
    Evidence --> Human
    Quota -. denied / outage .-> Fallback[Built-in guidance]
    Fallback --> Human
```

## REST contract

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/health` | Engine status, configured AI readiness/reason, `live_provider_checked: false`, disconnected observability with `metrics: null`. No provider ping. |
| GET | `/api/scenarios` | Five approved synthetic scenario descriptions. |
| GET | `/api/scenarios/{id}` | Fresh copy of a server-owned synthetic plan; no caller paths. |
| POST | `/api/analyze` | `{"plan": {...}, "threshold": "high"}`; canonical report, Markdown, AI readiness, threshold metadata. |
| POST | `/api/explanations` | `{"scenario_id": "public-ssh"}` only; separate validated advisory or fallback. |

Report schema 1.0 is preserved. Decisions use the existing threshold function.
`policy.conftest_executed` is false: the API does not claim OPA ran. Rego enforcement
remains a separate CI step. HTTP 200 can contain a failed threshold; invalid fields
or plans return 422, unknown scenarios 404, unsupported media 415, oversized input
413, and request limits 429 with Retry-After. A browser request from a non-allowed
origin does not receive an `Access-Control-Allow-Origin` response header, so browser
JavaScript cannot read it. CORS is not authentication and does not stop non-browser
clients.

Uploads are JSON bodies, avoiding multipart spooling and extra dependencies. The
browser reads files into memory. Strict decoding rejects duplicate fields, NaN,
invalid Unicode, and excessive recursion. Errors never echo Pydantic input or
exception strings. Limits: **1 MiB including the request envelope**, **500 changes**,
256 characters per address, 128 per resource type, unique addresses at the HTTP
boundary, and a ten-second body-read deadline. The standalone parser retains its
existing duplicate handling. Chunked bodies are bounded before JSON decoding;
compressed bodies are rejected.

CORS accepts explicit `INFRAGUARD_CORS_ORIGINS`, comma separated without paths,
wildcards, or credentials. Local defaults are localhost/127.0.0.1 port 5173. The
Terraform release default is the exact origin `https://taditharun.github.io`;
same-origin CloudFront calls do not need CORS. Non-allowed browser origins cannot
read responses through JavaScript, but CORS does not prevent direct API calls. A
**30-request/minute aggregate limit
per process**, excluding health/OPTIONS, protects each worker. API Gateway
throttling and Lambda reserved concurrency are still required for hosted request
cost protection. This limiter is not distributed or an AWS billing cap.

The app does not persist plans, reports, caller IPs, or bodies. Responses contain
metadata and authored findings, not attribute values. Addresses can contain
business identifiers: keep real reports private. Logs contain event/counts only.
Use `--no-access-log` to avoid logging arbitrary query strings. API responses use
no-store and nosniff. React escapes text and restricts citation links to official
AWS/Terraform hosts. Browser storage contains only theme preference; request bodies
remain observable in browser developer tools. Configure future proxies to avoid
body logging and response caching too.

## Atomic distributed admission

[DynamoState](../src/ai/dynamo.py) implements the existing `reserve/get/put` boundary.
The table needs one string partition key `pk` and numeric TTL attribute `expires`:

- `quota:v1:day:YYYY-MM-DD`: global daily requests.
- `quota:v1:month:YYYY-MM`: global monthly requests, tokens, micro-USD.
- `quota:v1:tenant:anonymous-scenarios:YYYY-MM-DD`: server-controlled tenant requests.
- `cache:v1:<SHA256>`: vetted evidence selections and chunk IDs, never plans/keys.

Each provider attempt reserves all three counters in **one TransactWriteItems**
transaction, with conditions denying any exceeded limit. There is no read-then-write
race. A UUID ClientRequestToken makes SDK transport retries idempotent; another
provider attempt intentionally consumes another reservation. An ambiguous timeout
denies the provider call and may conservatively consume quota. Failed provider calls
are never refunded. See the official [transaction API](https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_TransactWriteItems.html).

UTC bucket names enforce resets. TTL is asynchronous cleanup, not quota enforcement.
Quota records expire after 62 days; cache expiry is checked by the app even before
DynamoDB cleanup. The existing service revalidates cached evidence. Store failures
deny paid calls; a cache write failure cannot alter a deterministic decision.

Defaults remain 5 provider requests/day, 50/month, 100,000 tokens, and $1 conservative
monthly reservations ($2/M input, $10/M output). Embedding and generation each use
a request. All workers, including a future incident worker, must use the **same
table, region, key namespace, limits, and synchronized UTC clocks**. Cache misses
can generate duplicate work across workers, but every attempt still reserves quota.
No caller can choose a tenant, submit arbitrary rule IDs, or send uploaded values
through the public AI endpoint. Verify actual model tariffs before live use.

## Hosted verification lock

AI is disabled by default. Hosted mode is detected by a Lambda function name or
`INFRAGUARD_ENV` other than `local`; API Docker images default to `hosted`. Even with
`INFRAGUARD_AI_ENABLED=true`, hosted AI requires:

1. `INFRAGUARD_DISTRIBUTED_QUOTAS_VERIFIED=true`, set by an operator **after** real
   multi-worker staging verification, not because mocked tests pass.
2. A verified DynamoState adapter, `INFRAGUARD_QUOTA_TABLE`, region, narrowly scoped
   execution-role permissions, and shared configuration.
3. The existing Gemini key, approved vector artifacts, and provider configuration.

Keep the verification flag false now. No real-table test has occurred. With the
gate explicitly opened, lazy AWS client construction can resolve credentials;
health does not test a live table or Gemini. Real staging must verify contention,
every cap, UTC rollover, retries, IAM denial, outages, expiry, and cross-worker cache
reuse before enabling public AI. Offline tests use a locked transaction simulator
and botocore Stubber; they do not prove live DynamoDB expression/IAM behavior.

The lightweight API/Lambda images omit Google/FAISS dependencies. The optional
`api-ai` Docker target includes them. The release plan supports a named,
externally-created SSM SecureString and grants `ssm:GetParameter` only to its
parameter ARN; hosted AI remains disabled until quota and packaging checks pass.
Never put a key in a `VITE_` variable. No `.env` file is automatically loaded.

## Tests and packaging

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -v
.tools/conftest verify --policy policy
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend test
npm --prefix frontend run build
docker build --target api -t infraguard-api:local .
docker run --rm -p 127.0.0.1:8000:8000 infraguard-api:local
docker build --platform linux/amd64 --provenance=false -f Dockerfile.lambda -t infraguard-lambda:local .
docker run --rm -i --network none --entrypoint python infraguard-api:local - < scripts/smoke_api_image.py
docker run --rm -i --network none --entrypoint python infraguard-lambda:local - < scripts/smoke_api_image.py
docker build --target frontend-dist --output type=local,dest=build/dashboard .
```

[Mangum](../src/api/lambda_handler.py) adapts API Gateway HTTP API v2 events. Tests
invoke the adapter offline. Image builds cannot establish deployed IAM, event
routing, latency, or cost. React targets static S3/CloudFront and FastAPI targets
on-demand Lambda; Uvicorn/Vite are local developer processes. Full AI/RAG Lambda
packaging, native wheel/cold-start measurements, and external SSM parameter
creation remain release checks.
See [local Lambda verification](lambda-packaging.md) for a reproducible invocation
through the actual runtime entrypoint, distinct from the direct adapter smoke test.
Public custom-plan workflows require reviewed authentication; anonymous AI remains
limited to synthetic scenarios. At 100 visits/day, current usage estimate is about
$0.30–$1.10/month for AWS, plus small SSM use and up to $1/month reserved Gemini use.
This is not a billing cap. No cloud resources or live metrics exist.

Frontend tests mock HTTP and exercise loading, errors, stale results, findings,
downloads, citations, source restrictions, and themes. Backend tests mock AWS/Gemini,
race independent quota adapters, verify limits/rollback and input/CORS/privacy
boundaries, and preserve the existing test suite. CI adds the same UI test/build
steps without credentials. Infrastructure deployment remains approval-gated.

## Previous milestone verification

| Check | Actual result |
| --- | --- |
| Complete Python unittest suite | 128 tests passed in an earlier run |
| Frontend Vitest suite | 26 tests passed in an earlier run |
| Vite production build | Passed in an earlier run |
| Conftest policy verification | 6 tests passed |
| API and Lambda container builds | Both built with Python 3.12 |
| Each final image, network disabled | Non-root runtime, HTTP API v2 health, both replacement orders, disabled-AI fallback passed |
| Browser interactions | Real local analysis and fallback; theme switching; 390px mobile width without horizontal overflow |
| Dependency checks | pip check passed; npm installation audit reported zero vulnerabilities |
| Source checks | Python compilation and git diff whitespace checks passed |

The sandbox blocks TestClient's thread/socket operations; API tests were rerun
outside it after a minimal independent FastAPI reproduction. All AWS/Gemini calls
remain mocked. GitHub-hosted CI, Trivy, real DynamoDB, SSM, and Gemini were not run.
The browser screenshot operation timed out; interaction and layout checks used the
browser accessibility tree and DOM measurements. No screenshot artifact is claimed.

## Files for this milestone

| Files | Purpose |
| --- | --- |
| [API package](../src/api/) | FastAPI validation/privacy boundary, scenarios, routes, Mangum handler. |
| [DynamoDB adapter](../src/ai/dynamo.py), [service](../src/ai/service.py) | Shared atomic admission/cache and stronger hosted verification gate. |
| [Frontend](../frontend/) | React UI, HTTP client, styles, Vite config, package manifest/lock, and interaction tests. |
| [API tests](../tests/test_api.py), [quota tests](../tests/test_dynamo.py) | REST/privacy/fallback, offline AWS request shape, concurrent caps/rollback. |
| [API requirements](../requirements-api.txt), [development requirements](../requirements-dev.txt) | Pinned runtime and test dependencies; current Starlette TestClient uses httpx2. |
| [Dockerfile](../Dockerfile), [Lambda Dockerfile](../Dockerfile.lambda), [smoke script](../scripts/smoke_api_image.py), [Docker context](../.dockerignore) | Lightweight API, optional AI, static export, and non-root Lambda packaging; reproducible offline image smoke checks. |
| [CI workflow](../.github/workflows/tests.yml) | Pinned Node setup plus frontend tests and production build. |
| [Example configuration](../.env.example), [ignore rules](../.gitignore) | Server-only configuration and hosted lock; exclude node modules/build artifacts. |
| [README](../README.md), [roadmap](roadmap.md), [architecture](architecture.md), [AI notes](ai-integration.md), [cost controls](cost-controls.md), this guide | Current implementation status, local commands, contracts, verification gates and remaining limits. |

Existing engine, parser, reporting, fixtures, policies, and prior user edits are
preserved. No commit, push, live model call, or cloud provisioning occurred.

## Saved offline guidance

The dashboard starts with the synthetic **Internet-facing SSH** scenario. Its
bundled advisory is explicitly marked `saved`; its trace says that no documents
were retrieved and no model inference occurred. Other unavailable explanations use
authored bundled-rule fallback. Neither is evidence retrieved for a live event.
GitHub PR triggers and incident summaries are not implemented. Current local
validation results are reported in the project status; no live service is claimed.
