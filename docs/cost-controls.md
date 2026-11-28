# Cost, quota, cache, and privacy controls

## Status and envelope

Local transactional admission, DynamoDB atomic admission/cache, input allowlisting,
timeouts, and bounded retries are implemented. Hosted AI stays locked until real
distributed enforcement is verified. Cloud budgets, alarms, and incident automation
remain requirements for upcoming milestones. See [API controls](api-dashboard.md).
No paid model calls have been made. Local reservation limits are not billing caps.

Target normal use: **$1–$5 USD/month**, before promotional credits, for a small
personal demonstration. Maximum planned allocation: **$20/month combined across
AWS and Gemini**. There is no absolute infrastructure billing cap in this code.
AWS Budgets notifications can arrive after additional charges accrue; see
[AWS Budgets documentation](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html).

Planning assumptions: at most 100 analyses/month, plans no larger than 1 MiB at the
API boundary, less than 1 GB/month delivery, less than 100 MiB retained
objects, infrequent incident transitions, and a small curated retrieval corpus.
These limits are not yet enforced by the local CLI. No free-tier eligibility,
credit renewal, public traffic volume, or tax exemption is assumed.

| Category | Normal planning allocation | Design choice |
| --- | --- | --- |
| Lambda + HTTP API | $0.75 | Scale-to-zero execution; no provisioned concurrency or VPC/NAT. |
| S3 + CloudFront delivery | $0.75 | Small private static site/index; lifecycle rules; no raw-plan archive by default. |
| DynamoDB | $0.50 | On-demand, small quota/cache/history records; short retention. |
| Logs, alarms, SNS/EventBridge, key access | $1.50 | Seven-day logs, two initial standard alarms, bounded metrics, no polling loops. |
| Gemini explanations + embeddings | $1.00 | Optional, capped, cached, short requests; no paid grounding/tools. |
| Headroom | $0.50 | Region-dependent requests, transfer, and estimation error. |
| Total normal allocation | $5.00 | An allocation, not a calculated or guaranteed bill. |

Verify a region-specific estimate with [AWS Pricing Calculator](https://calculator.aws/)
before deployment. Relevant primary sources include
[Lambda pricing](https://aws.amazon.com/lambda/pricing/),
[CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/),
[Parameter Store pricing](https://aws.amazon.com/systems-manager/pricing/), and
[Gemini pricing and tier data use](https://ai.google.dev/gemini-api/docs/pricing).
Do not use expensive or preview model defaults without a fresh estimate. Gemini
charges are separate from AWS and must fit the combined budget; AWS credits do
not fund the Google API bill.

## Implemented local AI defaults

| Control | Initial default |
| --- | --- |
| Provider enabled | False; explicit configuration and authorized billing/privacy tier required. |
| Global provider attempts | 5/day and 50/calendar month, including embeddings, generation, and retries. |
| Per-tenant provider attempts | 5/day within the global allowance. Anonymous API AI uses one server-bound synthetic-scenario tenant; authenticated private tenants are deferred. |
| AI local monthly reservation allowance | $1 default, configurable up to $2; shared by generation and embeddings. |
| Per-generation input/output budget | 8,192 conservative input-token bound and 512 output tokens, including billed thinking where applicable; 100,000 reserved tokens/month. |
| Attempts and timeout | One provider attempt per admitted request; 10-second timeout; no hidden retry loop. |
| Cached response lifetime | 24 hours; local SQLite capped at 128 entries. DynamoDB TTL plus timestamp checks; public keys bounded by the approved rule/scenario catalog and config versions. Tenant/model/prompt/corpus included in key. |
| RAG | Default 2 chunks per rule, configurable up to 3; at most 8 context chunks; curated public corpus only. |
| Embedding ingestion | Explicit batch job, at most 50 chunks of 80 words, with a conservative per-text byte limit and overall input budget; no cold-start rebuild. |

Defaults are configurable Gemini 3.5 Flash-Lite and Gemini Embedding 001 with 768
dimensions, verified against official documentation on November 28, 2026. Recheck
availability/prices before approving live calls. Local cost reservations use
conservative $2/M input and $10/M output planning tariffs; these must bound actual
prices to be useful. Calculate maximum request cost using approved input/output rates,
token limits, and embedding limits. Reserve that amount atomically before the
provider call, not after it; include all billed token categories. Reject a call
if its maximum cost would cross the remaining allowance. If provider pricing or
token accounting cannot be bounded, disable that provider configuration.

SQLite transactions enforce admission on one host; the DynamoDB adapter uses
conditional transactions for global/tenant counters and the shared cost ledger.
Verify against a real shared table before unlocking hosted AI. Keys include UTC date/month; TTL is cleanup only and
must not determine quota reset or cache validity. Check application timestamps
because [DynamoDB expiry deletion is asynchronous](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/TTL.html). Count failed/time-out attempts
conservatively; reconcile cost only with trusted usage data. Deny AI calls on a
counter-store outage. The deterministic report still succeeds.

Sanitize before hashing or caching. Cache only approved facts and filtered bounded
responses, never raw plans, secrets, arbitrary logs, or IAM documents. A cache hit
bypasses the provider and does not reserve model spend. Isolate tenants even if
two users submit equivalent findings. In-memory caching helps warm Lambda requests
but is not the distributed quota authority.

## Planned AWS monitoring and abuse bounds

- Create an $18 AWS budget and a separate $2 maximum AI allocation to preserve the
  $20 combined planning envelope. Alert on gross pre-credit cost, not a deceptively
  zero net bill covered by credits; verify budget cost types during implementation.
- Notify at $5, $10, $15, and forecasted $18 AWS spend. Use SNS and operator review;
  budget alerts are delayed and cannot guarantee the combined maximum bill.
- Require authentication, an input-size bound, and per-user request quotas for the
  hosted API. Start with Lambda reserved concurrency 1 and API Gateway throttling.
  [Gateway throttles are best-effort targets](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-throttling.html),
  not an exact spend ceiling; misuse still requires monitoring.
- Use two initial alarms for Lambda errors and throttling. Track latency and quota
  rejections with bounded logs; add paid custom metrics only after reviewing cost.
- Retain logs seven days, cache 24 hours, and redacted incident history seven days.
  Expiry is enforced in application reads; TTL/lifecycle provides eventual cleanup.
- Store the Gemini key as a standard SSM SecureString and narrowly scope decryption
  access. Include applicable KMS requests in estimates; do not add a customer-managed
  KMS key's fixed cost without a reviewed need.
- Use EventBridge for the credit-expiry reminder, not periodic AI calls. On quota,
  budget, timeout, or provider failure, use static explanations/incident templates.
- No managed vector database, NAT gateway, always-on VM, provisioned concurrency,
  paid tracing backend, continuous log-stream AI processing, or paid model grounding.

## Credit-expiry plan

The user-stated expiry is **May 19, 2027**. Review gross spend and export the small
sanitized demo artifacts by May 12. Review pausing public endpoints and AI by May 18;
offline analysis remains usable. Do not assume credits cover Google API usage or
extend free-tier eligibility. Resource deletion and any paid post-credit operation
require explicit approval. Cloud alarms, budgets, quotas, and scheduled controls
must be deployed and tested before claiming that they protect a hosted demo.
