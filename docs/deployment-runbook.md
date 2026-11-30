# InfraGuard AI deployment runbook

This is the release procedure for the Terraform in [`infra/`](../infra/). It is
approval-gated: ECR access was previously denied, no AWS resource has been
applied, no ECR image has been uploaded, and live smoke checks are pending. Re-run
the read-only ECR access check before proceeding. If denied, stop; do not use
another identity or workaround.

## Release contract

The approved region is **Mumbai (`ap-south-1`)**. Confirm the active AWS identity
and account before any release action; never print credentials or tokens.

CloudFront has two origins and an ordered `/api/*` behavior:

- The default origin is a private S3 bucket. CloudFront Origin Access Control
  signs S3 requests with SigV4; the bucket blocks public access and allows only
  `s3:GetObject` from this distribution.
- `/api/*` goes to the API Gateway HTTP API. The API Gateway route is
  `ANY /api/{proxy+}`, so the `/api/` prefix is preserved when the event reaches
  the existing FastAPI Lambda container.
- The API behavior uses the AWS-managed `CachingDisabled` policy and does not
  rewrite errors to `index.html`. FastAPI also returns `Cache-Control: no-store`.

The implemented API routes are `GET /api/health`, `GET /api/scenarios`,
`GET /api/scenarios/{identifier}`, `POST /api/analyze`, and
`POST /api/explanations`. The frontend calls these through the `/api` prefix.
Run the local contract check before any AWS action:

```bash
.venv/bin/python scripts/check_deployment_contract.py
```

## Exact release order

Run all commands from the repository root. Do not skip the digest step.

### 1. Bootstrap ECR only (approval required)

Check the intended account and repository in Mumbai:

```bash
export AWS_PROFILE=infraguard
export AWS_REGION=ap-south-1
aws ecr describe-repositories \
  --profile "$AWS_PROFILE" \
  --region "$AWS_REGION" \
  --repository-names infraguard-demo-lambda
```

- If the repository exists, check whether Terraform already manages it.
- If AWS returns `RepositoryNotFoundException`, prepare the bootstrap plan below.
- If AWS returns `AccessDenied` or another unexpected error, resolve it before proceeding.

Prepare and inspect the plan:

```bash
terraform -chdir=infra init
terraform -chdir=infra plan -out=ecr-bootstrap.tfplan \
  -target=aws_ecr_repository.lambda \
  -target=aws_ecr_lifecycle_policy.lambda \
  -var="aws_region=${AWS_REGION}"
terraform -chdir=infra show -no-color ecr-bootstrap.tfplan
```

Review the saved plan. For a fresh bootstrap, it should add only the ECR
repository and its lifecycle policy, with zero changes and zero destroys.
Run the following commands only after explicit approval:

```bash
terraform -chdir=infra apply ecr-bootstrap.tfplan
ECR_REPOSITORY=$(terraform -chdir=infra output -raw ecr_repository_url)
```

The ECR repository uses immutable tags, AES-256 encryption, scan-on-push,
and retention for the five newest `release-*` images, plus seven-day
cleanup for untagged images.

### 2. Build and publish the image, then capture its digest (push approval required)

Ask for approval before building/pushing or incurring any charge. This step uploads
an image. Build for the Lambda architecture
declared in Terraform (`x86_64`), use a never-reused release tag, and pass the
digest—not the tag—to the full Terraform apply.

```bash
export RELEASE_TAG="release-$(date -u +%Y%m%d-%H%M%S)"
aws ecr get-login-password --region "$AWS_REGION" \
  | docker login --username AWS --password-stdin "${ECR_REPOSITORY%/*}"
docker build --platform linux/amd64 -f Dockerfile.lambda \
  -t "${ECR_REPOSITORY}:${RELEASE_TAG}" .
docker push "${ECR_REPOSITORY}:${RELEASE_TAG}"
export IMAGE_DIGEST=$(aws ecr describe-images --region "$AWS_REGION" \
  --repository-name "${ECR_REPOSITORY##*/}" \
  --image-ids imageTag="$RELEASE_TAG" \
  --query 'imageDetails[0].imageDigest' --output text)
export LAMBDA_IMAGE_URI="${ECR_REPOSITORY}@${IMAGE_DIGEST}"
printf '%s\n' "$LAMBDA_IMAGE_URI"
```

Stop if `IMAGE_DIGEST` is not a `sha256:` value. Terraform rejects mutable tags
and the Lambda resource is not created until an immutable URI is provided.

### 3. Plan and apply the infrastructure

Budget notifications require an email subscriber. The budget is a notification
only; it does not stop, throttle, or delete resources.

```bash
export BUDGET_ALERT_EMAIL='you@example.com'
terraform -chdir=infra plan -out=release.tfplan \
  -var="aws_region=${AWS_REGION}" \
  -var="lambda_image_uri=${LAMBDA_IMAGE_URI}" \
  -var="budget_alert_email=${BUDGET_ALERT_EMAIL}"
# Stop here. Apply only after explicit user approval.
terraform -chdir=infra apply release.tfplan
terraform -chdir=infra output
```

The apply creates the Lambda function and role, scoped log/quota permissions,
seven-day Lambda/API log groups, on-demand DynamoDB quota/cache table, HTTP API,
route and stage, Lambda invoke permission, private versioned S3 bucket, CloudFront
OAC/distribution, and a $5 monthly notification-only budget at $2, $4, and $5.
Ask before applying; notifications are not a spending stop.

### 4. Build and upload the frontend last

The build is same-origin by default; do not set `VITE_API_BASE_URL` for the
CloudFront release. It must remain a public API origin if set and must never
contain a credential.

```bash
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend run build
# Ask for approval before uploading files or invalidating the distribution.
export FRONTEND_BUCKET=$(terraform -chdir=infra output -raw frontend_bucket_name)
export DISTRIBUTION_ID=$(terraform -chdir=infra output -raw cloudfront_distribution_id)

# Hashed Vite assets can be cached for a year.
aws s3 sync frontend/dist "s3://${FRONTEND_BUCKET}" --delete \
  --exclude index.html --cache-control 'public,max-age=31536000,immutable'
# Keep the entry point quickly replaceable.
aws s3 cp frontend/dist/index.html "s3://${FRONTEND_BUCKET}/index.html" \
  --cache-control 'no-cache,no-store,must-revalidate' \
  --content-type 'text/html; charset=utf-8'
aws cloudfront create-invalidation --distribution-id "$DISTRIBUTION_ID" --paths '/*'
```

## Post-deploy checks

After CloudFront has finished deploying, run the read-only synthetic checks:

```bash
export FRONTEND_URL=$(terraform -chdir=infra output -raw cloudfront_url)
.venv/bin/python scripts/smoke_deployed.py "$FRONTEND_URL"
```

The check requires `/api/health` to return 200, `Cache-Control: no-store`,
deterministic engine status, and hosted AI disabled. It then fetches the
server-owned `create-before-destroy` scenario and submits it to `/api/analyze`,
expecting the real `IG002` finding and the `create -> delete` action order.
Until this has been run against AWS, the deployment remains **AWS-only check
pending**. Do not mark the release healthy from Terraform output alone.

## Public routes and limits

All routes are public and credential-free for the small demo. API Gateway and
FastAPI allow the exact configured origin; the default is
`https://taditharun.github.io`. CORS limits browser access, not direct API calls.
Unknown paths still return FastAPI 404s.

| Area | Limit or policy |
| --- | --- |
| API Gateway | 10 requests/second steady state, 5-request burst |
| Lambda | 5 reserved concurrent executions, 30-second timeout |
| FastAPI boundary | 1 MiB JSON body, 500 Terraform resources, 30 non-health requests per process per minute |
| Synthetic scenarios | Server-owned scenarios; explanations accept only a scenario ID |
| Hosted AI | Disabled by default; 5 attempts/day, 50/month, 100,000 tokens/month, $1 reserved/month if enabled after verification |
| API caching | Disabled at CloudFront and `no-store` from FastAPI |
| Logs | Lambda and API Gateway access logs retained 7 days; request bodies and plan values are not logged |
| CORS | Exact `https://taditharun.github.io` origin by default; CloudFront same-origin calls need no CORS |

The process-local limit is a safety backstop, not a billing guarantee. API
Gateway throttling and Lambda reserved concurrency are best-effort controls, not
an account-wide or hard billing cap. CORS is not authentication.

## IAM scope

The Lambda execution role can publish logs to its log group and access only the
named DynamoDB table for quota/cache state. If hosted AI is deliberately enabled,
it can read only the externally-created `GEMINI_PARAMETER_NAME` SSM parameter
through `ssm:GetParameter`. The secret value is not in Terraform state. API
Gateway receives only explicit Lambda invoke permission. CloudFront can read
objects only from the private frontend bucket, conditioned on this distribution's
ARN; it cannot write to S3. Terraform's provisioning identity is separate from
the runtime role and is not granted to the application container.

## Rollback

### Backend image

Keep the prior ECR digest and Terraform variable value for every release. To
roll back, reuse the prior digest and apply the same stack:

```bash
export LAMBDA_IMAGE_URI='123456789012.dkr.ecr.ap-south-1.amazonaws.com/infraguard-demo-lambda@sha256:PREVIOUS_DIGEST'
terraform -chdir=infra plan -out=rollback.tfplan \
  -var="aws_region=${AWS_REGION}" \
  -var="lambda_image_uri=${LAMBDA_IMAGE_URI}" \
  -var="budget_alert_email=${BUDGET_ALERT_EMAIL}"
# Stop here. Apply only after explicit user approval.
terraform -chdir=infra apply rollback.tfplan
.venv/bin/python scripts/smoke_deployed.py "$FRONTEND_URL"
```

Do not retag or overwrite a release image. If the prior digest was removed by
the ECR lifecycle policy, publish a new image from the known-good source and
use its new digest after approval.

### Frontend release

Retain the previous `frontend/dist` directory or an approved artifact. Upload
it with the same `s3 sync` and `index.html` commands, then invalidate `/*`.
S3 versioning is enabled as a recovery aid, but a version restore is an
operator action and should be verified per object before use. Roll back the
frontend independently from the backend when the API contract remains valid.

## Cost estimate

At 100 visits/day, estimated AWS usage is **about $0.30–$1.10/month**, excluding
credits, free tier, tax, and AI provider charges. Reserving up to $1/month for
Gemini keeps the estimate below $10 under these assumptions, but it is not a hard
cap. Assumptions include 1–3 GB CloudFront transfer, 20k–40k HTTPS requests,
12k–24k API calls, 6k–24k Lambda GB-seconds, small logs, and a small number of
retained ECR and frontend versions.

The old $15–$20 figures were prior budget allocations/alert thresholds, not
usage-based estimates. The project budget is now $5 with $2/$4/$5 email alerts;
alerts do not stop usage. S3 versioning has no configured noncurrent-version
expiry, so old frontend releases can accumulate. See the [resource-level cost
table and pricing sources](cost-controls.md). Recheck the AWS Pricing Calculator
for `ap-south-1` before approving deployment.
