# InfraGuard AI implementation roadmap

This extends the original project milestone sequence. Work proceeds one milestone
at a time, preserving existing CLI behavior and running the full automated suite
after each implementation milestone. Documentation describes the destination;
unchecked capabilities below are not implemented.

| Milestone | Status | Deliverable and acceptance checks |
| --- | --- | --- |
| 1. Action review | Complete | Creation/update/no-op, deletion, both replacement orders; original action order and deletion warning preserved. |
| 2. Robust parser | Complete | Strict decoding, metadata validation, empty/multiple-resource plans, safe diagnostics, unknown/sensitive fixture coverage. |
| 3. Deterministic risk intelligence | Complete | Eleven offline rules, authored explanations, severity/reviewer actions, terminal report, nested-mask handling, safe structured logs; original 38 tests preserved. |
| 4. Reports, policy, and CI | Complete locally | Versioned JSON/Markdown schema, severity exit codes, six tested Rego policies, pinned Conftest installer, Trivy configuration, and a safe synthetic PR job summary. GitHub-hosted jobs/Trivy have not been executed locally; real plan generation and automatic PR comments remain deferred. |
| 5. AI cost and privacy boundary | Complete for local use | AI disabled by default; built-in rule-ID allowlist, transactional SQLite request/token/cost reservations, tenant-scoped TTL cache, SDK timeout, bounded retries and fallback. Concurrency and failure tests pass. Distributed DynamoDB admission remains mandatory before hosted AI. |
| 6. Optional explanations and RAG | Complete offline | Official Google GenAI SDK, configurable Flash-Lite model, six curated official-document sources, chunking, Gemini embedding adapter, FAISS retrieval, trusted vector artifacts, evidence/citation validation, and mocked SDK transport tests. No live API calls made; live smoke test requires approval. |
| 7. Local API, UI, distributed controls | Complete locally | Bounded FastAPI endpoints, React themes/scenarios/uploads/findings/downloads, honest disconnected observability, DynamoDB atomic admission/cache, hosted verification lock, API/UI/concurrency tests, production static build, Docker and Mangum packaging. Real quota-table verification is still approval-gated. |
| 8. AWS and cost configuration | Planned, approval-gated | Terraform for Lambda/API Gateway/private S3/CloudFront, DDB, SSM access, CloudWatch/Powertools, SNS, EventBridge, AWS Budgets. Validate without applying; estimate gross costs and obtain explicit approval before provisioning. |
| 9. Incident observability | Planned | Alarm validation, idempotency, debounce, incident history, quota-aware Gemini summaries, deterministic template fallback, separate SNS outputs, no notification loops. Test duplicate events and AI/storage failure paths. |
| 10. Release and portfolio | Planned | End-to-end synthetic demo; security/reliability review; package/cold-start measurements; measured cost evidence if deployment approved; runbook, threat model, architecture, interview walkthrough. |

## Milestone 3 delivered

- [Existing reader](../src/read_plan.py): loader reuse without changing the action
  summary interface or existing warning logic.
- [Risk engine](../src/risk_engine.py): no network/API dependencies; authored
  findings for deletion/replacement, persistent-data risk, encryption, database
  settings, three security-group representations, IAM wildcards, and bucket ACLs.
- [Tests](../tests/test_risk_engine.py): positive and negative cases, nested masks,
  unchanged configuration, deterministic results, no input mutation, CLI fallback,
  and counts-only logs. This milestone originally passed 71 test methods with
  additional subtests; later milestones extend that suite.
- [Demo fixture](../fixtures/risky-plan.json): synthetic inputs only; eight findings
  across three resources. [Rule coverage](risk-rules.md) documents limitations.
- [Dockerfile](../Dockerfile) and [allowlist](../.dockerignore): package the new
  engine while preserving the original entry point and sample plan.

## Reporting and AI milestones delivered

[Versioned reports](../src/reporting.py) and [report schema](../schemas/report-v1.json)
are the common deterministic evidence contract. The CLI supports JSON/Markdown
and `--fail-on`; threshold failures exit `3`. [Conftest policy](../policy/risk.rego)
denies high/critical findings independently of any advisory text. The read-only CI
workflow publishes only synthetic examples and supplies no cloud or model keys.

The [AI implementation](ai-integration.md) adds the official SDK, bounded local
admission, optional FAISS retrieval, and evidence-constrained explanations. Model
outputs can select vetted statements but cannot introduce citations, novel
recommendations, severities, or policy decisions. Tests use fake embeddings,
mocked generation/HTTP responses, real FAISS, and a socket blocker. No actual
Gemini index has been generated in this repository.

## Next milestone boundaries

The [API/dashboard milestone](api-dashboard.md) reuses reports and the explanation
service. Anonymous AI accepts approved scenario IDs only. The DynamoDB adapter is
implemented, but real contention/IAM tests are required before opening the explicit
hosted-AI verification lock. Next prepare milestone 8 Terraform: serverless topology,
identity, gateway throttling, reserved concurrency, private assets, SSM, budgets,
alarms, and log retention, without applying it. Authorized live smoke testing and
provisioning require explicit approval. Routine tests need no cloud/model credentials.

## Cost and deployment gates

Local tests now demonstrate cache bypass, atomic admission, and quota-store outage
fallback. Before public deployment, repeat those checks against a distributed
store, validate actual model prices, and implement cloud alarms/budgets. The local
reservation allowance is not an AWS or Google billing cap.

Before deployment, verify AWS region, user authentication, data/privacy tier,
current model prices, reserved concurrency, log retention, data retention, alert
recipients, and the stated credit-expiry date. No region, budget resource, alarm,
SNS subscription, or SSM parameter has been created by this milestone.

AWS promotional credits are stated to expire May 19, 2027. Plan a reminder for
May 12 and a public-demo pause review by May 18. Confirm the account's exact terms
and expiry time before deployment. Offline CLI analysis remains available after
credits expire; destructive cleanup still requires approval.
