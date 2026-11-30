# Cost, quota, cache, and privacy controls

## Status and estimate

The Terraform release now defines a pay-per-request DynamoDB quota/cache table,
seven-day CloudWatch retention, exact-origin CORS, and a **$5 project budget** with
email notifications at $2, $4, and $5. These resources have not been applied.
Hosted AI remains disabled until real shared-table quota tests pass. No AWS or
Gemini charges have been observed.

Estimate assumptions: 100 visits/day (3,000/month), about 12,000–24,000 API
requests, 1–3 GB monthly delivery, 1 GB Lambda memory for 0.5–1 second per
request, and one to five retained Lambda images near the locally
built 216 MB image size. The estimate uses on-demand list pricing, **without free
tier, credits, or tax assumptions**:

| Terraform resource(s) | Pricing driver | Estimated monthly cost |
| --- | --- | ---: |
| `aws_ecr_repository.lambda`, `aws_ecr_lifecycle_policy.lambda` | Repository/policy have no base fee; image storage only. Five retained images near 216 MB each. | $0–$0.12 |
| `aws_iam_role.lambda`, `aws_iam_role_policy.lambda_logs`, `aws_iam_role_policy.ai_quota`, optional `aws_iam_role_policy.ai_parameter` | IAM roles/policies have no separate fee. | $0 |
| `aws_dynamodb_table.ai_quota` | Pay-per-request usage; small bounded quota/cache reads and writes, no provisioned capacity. | <$0.01 |
| `aws_cloudwatch_log_group.lambda`, `aws_cloudwatch_log_group.api_gateway` | Less than 50 MB ingestion/storage with seven-day retention. | $0.01–$0.05 |
| `aws_lambda_function.api` | 12k–24k requests and 6k–24k GB-seconds at 1 GB/0.5–1 sec; no provisioned concurrency. | $0.10–$0.40 |
| `aws_apigatewayv2_api.http`, `aws_apigatewayv2_integration.lambda`, `aws_apigatewayv2_route.api_proxy`, `aws_apigatewayv2_stage.default` | About 12k–24k HTTP API requests; no base fee. | $0.02–$0.05 |
| `aws_lambda_permission.api_gateway` | Permission has no separate fee. | $0 |
| `aws_s3_bucket.frontend`, ownership controls, public-access block, versioning, encryption configuration, bucket policy | Small static objects and requests. Versioning has no base fee, but retained old versions consume storage. | <$0.01 assumed |
| `aws_cloudfront_origin_access_control.frontend`, `aws_cloudfront_distribution.frontend` | Pay-as-you-go transfer (1–3 GB) and about 20k–40k HTTPS requests; no flat-rate plan. | $0.15–$0.45 |
| `aws_budgets_budget.monthly` | Notification-only budget; no budget actions configured. | $0 |
| **AWS total** | **Estimated, not an observed bill.** | **about $0.30–$1.10** |

If an SSM parameter is externally created, Standard SecureString has no monthly
storage fee; allow less than $0.01 for low request volume. Secrets Manager would add about $0.40 per secret/month, so SSM with the AWS-managed
key is the selected lower-cost option. The secret value is external to Terraform
state. The current default AI reservation is $1/month and can be configured up to
$2/month;
even reserving $2 for Gemini separately keeps the assumed total below about
$3.12/month. This is below the user's $10 target after credits expire, at the
stated traffic level.

The estimate assumes a small number of frontend releases. S3 versioning is enabled
without an automatic noncurrent-version expiration rule, so old frontend versions
can accumulate; review storage before releases and add lifecycle cleanup only after
choosing a rollback retention period. The old $15–$20 figures were budget
allocations, not usage forecasts: the old $20 envelope combined an $18 AWS
allocation with $2 AI; the old $15 Terraform
budget was an alert limit. No current service needs removal to meet the new
under-$10 estimate. Keep CloudFront pay-as-you-go; do not select its separate
$15/month flat-rate plan or add NAT, always-on compute, or a managed vector store.

This is **not a hard spending cap**. Public traffic can exceed the assumed level,
and AWS Budget alerts can arrive after charges accrue. API throttling, Lambda
concurrency, AI quotas, and budget notifications reduce risk but cannot guarantee
a maximum bill. The user accepted this best-effort approach. Verify a regional
quote with [AWS Pricing Calculator](https://calculator.aws/) before any paid
deployment. Pricing sources: [Lambda](https://aws.amazon.com/lambda/pricing/),
[API Gateway](https://aws.amazon.com/api-gateway/pricing/),
[CloudWatch](https://aws.amazon.com/cloudwatch/pricing/),
[S3](https://aws.amazon.com/s3/pricing/),
[CloudFront](https://aws.amazon.com/cloudfront/pricing/),
[ECR](https://aws.amazon.com/ecr/pricing/),
[DynamoDB](https://aws.amazon.com/dynamodb/pricing/),
[SSM Parameter Store](https://aws.amazon.com/systems-manager/pricing/),
[Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/), and
[AWS Budgets](https://aws.amazon.com/aws-cost-management/aws-budgets/pricing/).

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

## AWS monitoring and abuse bounds

- Terraform defines a $5 InfraGuard budget with $2/$4/$5 email alerts. The requested
  account-level $20 and $30 budgets are not in this project stack and have not been
  verified. Email notifications are not a spending stop.
- Use Lambda reserved concurrency 5 and API Gateway throttling; both are
  best-effort cost controls, not exact spend ceilings.
- The HTTP API accepts at most 1 MiB JSON and limits each process to 30 non-health
  requests per minute. Hosted Gemini defaults to 5 provider attempts/day,
  50/month, 100,000 tokens/month, 8,192 input tokens, 512 output tokens, and a
  $1 monthly reservation. Embeddings and retries also consume quota.
- Retain Lambda/API logs seven days. Logs contain counts and event names only, not
  plan contents, prompts, addresses, or keys. No CloudWatch alarms are configured.
- Store a hosted Gemini key as an SSM Standard SecureString using the AWS-managed
  SSM key. Terraform accepts only the parameter name and grants `ssm:GetParameter`
  on its exact ARN; it never stores the secret value. The runtime kill switch
  defaults off, and hosted AI stays off until real DynamoDB concurrency checks pass.
- DynamoDB TTL is cleanup only; UTC counters and application timestamps enforce
  quota expiry. Cache entries contain validated public evidence selections only.
- No managed vector database, NAT gateway, always-on VM, provisioned concurrency,
  paid tracing backend, or continuous log-stream AI processing is included.

## Credit-expiry plan

The user-stated expiry is **May 19, 2027**. Review gross spend and export the small
sanitized demo artifacts by May 12. Review pausing public endpoints and AI by May 18;
offline analysis remains usable. Do not assume credits cover Google API usage or
extend free-tier eligibility. Resource deletion and any paid post-credit operation
require explicit approval. Cloud alarms, budgets, quotas, and scheduled controls
must be deployed and tested before claiming that they protect a hosted demo.
