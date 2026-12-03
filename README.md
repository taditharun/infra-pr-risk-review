# InfraGuard AI

**Review Terraform changes before deployment.** InfraGuard reads a Terraform plan,
shows which resources will change, and explains risks such as deletion, exposed
administrative ports, and wildcard IAM permissions.

[Open the live demo](https://d3cq5fi5so6hho.cloudfront.net/) · [See the architecture](#deployment-architecture) · [Run locally](#run-locally)

[![InfraGuard CI](https://github.com/taditharun/infra-pr-risk-review/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/taditharun/infra-pr-risk-review/actions/workflows/tests.yml)

## Try it in 30 seconds

1. Select **Create before destroy**, then click **Run sample review**.
2. Open **IG002**. Terraform plans to create a replacement S3 bucket and then
   delete the existing one. The finding explains why deletion still needs review
   and gives the reviewer a concrete next step.
3. Download **Markdown** to share the review or **JSON** for a machine-readable report.

[![Live InfraGuard dashboard with Create before destroy selected, a high-severity review decision, and the expanded IG002 finding](docs/screenshots/live-review-desktop.jpg)](https://d3cq5fi5so6hho.cloudfront.net/)

*Desktop screenshot captured from the live AWS demo using a built-in synthetic plan.*

<details>
<summary>See the finding close up</summary>

<img src="docs/screenshots/live-review-evidence.jpg" alt="Live IG002 finding with the resource, create then delete actions, and recommended reviewer checks" width="450">

</details>

## Deployment architecture

```mermaid
flowchart LR
    Browser["Browser"] --> CloudFront["CloudFront"]
    CloudFront -->|"/"| S3["Private S3<br/>React build"]
    CloudFront -->|"/api/*"| Gateway["API Gateway HTTP API"]
    Gateway --> Lambda["AWS Lambda<br/>FastAPI and Python rules"]
    ECR["Amazon ECR"] -. Image digest .-> Lambda
    Lambda --> Logs["CloudWatch Logs"]
```

- **Frontend.** CloudFront serves the React build from a private, versioned S3
  bucket using Origin Access Control. The browser sends same-origin API requests
  through a separate, uncached CloudFront behavior.
- **Analysis.** API Gateway invokes a FastAPI container on Lambda in
  `ap-south-1`. The Python rule engine validates the plan, keeps Terraform's
  action order, and returns evidence, severity, and recommended reviewer actions.
- **Release.** Terraform defines the AWS resources. Lambda uses an immutable ECR
  image digest. Frontend releases upload hashed assets before `index.html` so the
  entry page points to available files. Previous versions support rollback.

[Architecture notes](docs/architecture.md) · [Terraform configuration](infra/) · [Deployment runbook](docs/deployment-runbook.md)

## What the review covers

| Capability | What you can see |
| --- | --- |
| **Plan changes** | Resource actions such as create, update, delete, and replace, including the order of replacement actions. |
| **Rule evidence** | Rule ID, severity, affected resource, and a suggested next step. Rules respect Terraform's unknown and sensitive attribute markers. |
| **Review threshold** | The selected severity determines whether the report requires review. The reviewer decides whether to apply the plan. |
| **Report exports** | Read the findings in the browser or download the canonical report as JSON or Markdown. |
| **Engine status** | The dashboard checks `/api/health` for the current API and guidance status. |

The public demo includes five synthetic scenarios. Use these for sharing and
screenshots. Keep real Terraform plans and reports private because they can contain
sensitive values or internal resource names. [Risk rule catalog](docs/risk-rules.md) · [API contract](docs/api-dashboard.md)

## Run locally

### CLI

The core Python CLI uses the standard library. Use Python 3.12 or later and run
from the repository root:

```bash
python3 -m src.risk_engine fixtures/risky-plan.json
python3 -m src.risk_engine fixtures/risky-plan.json --format markdown
```

To see how the CLI signals a policy failure, run:

```bash
python3 -m src.risk_engine fixtures/risky-plan.json --format json --fail-on high
```

This sample writes a JSON report and exits with code `3` because it crosses the
configured threshold. Exit code `1` indicates invalid input, and `2` indicates
invalid CLI arguments. [Report schema](schemas/report-v1.json)

### Dashboard and API

Use Python 3.12+ and Node.js 22.12+. Start the API in one terminal:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-api.txt
.venv/bin/python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000 --no-access-log
```

Start the frontend in a second terminal from the repository root:

```bash
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend run dev
```

Vite proxies `/api` to the local FastAPI service. The built-in scenarios work
with local rules and need no cloud account or API key. [Local dashboard](http://127.0.0.1:5173/) · [Local API docs](http://127.0.0.1:8000/docs)

### Docker

The default image runs the original action summary. Use the explicit entry point
to run the risk engine against the mounted synthetic fixture:

```bash
docker build -t infraguard-ai:local .
docker run --rm --network none infraguard-ai:local
docker run --rm --network none --entrypoint python \
  -v "$PWD/fixtures:/plans:ro" infraguard-ai:local \
  /opt/planguard/risk_engine.py /plans/risky-plan.json
```

## CI and release verification

GitHub Actions runs Python tests, generates synthetic reports, checks OPA/Conftest
policy, tests and builds the React app, and runs a Trivy configuration and secret
scan on pull requests and pushes to `main`. The workflow uses synthetic plans and
read-only repository permissions. [GitHub Actions workflow](.github/workflows/tests.yml)

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -v
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend test
npm --prefix frontend run build
.venv/bin/python scripts/check_deployment_contract.py
```

The public smoke check verifies API health, the uncached API behavior, and the
synthetic replacement finding. PR #6 introduced the deployed dashboard.
[Passing CI run](https://github.com/taditharun/infra-pr-risk-review/actions/runs/46947203251) · [Smoke check](scripts/smoke_deployed.py) · [Dashboard PR](https://github.com/taditharun/infra-pr-risk-review/pull/6)

## Release scope

The live demo reviews built-in or uploaded plans and offers built-in guidance.
It uses deterministic rules with hosted Gemini disabled. CloudWatch receives
service logs, and the UI presents live API health. Automatic analysis of a
pull request's own plan, metrics dashboards, and incident summaries are future
work. [Roadmap](docs/roadmap.md) · [AI integration](docs/ai-integration.md) · [Cost controls](docs/cost-controls.md)
