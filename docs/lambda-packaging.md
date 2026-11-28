# Local Lambda packaging verification

The lightweight [Lambda image](../Dockerfile.lambda) packages the deterministic
FastAPI API, its runtime requirements, curated reference metadata, and the existing
[Mangum handler](../src/api/lambda_handler.py). It uses AWS's Python 3.12 base image
and runs as user `10001:10001`. Google GenAI, NumPy, and FAISS are deliberately not
installed in this image; hosted AI remains disabled. The optional hosted RAG worker
is a future packaging milestone.

## Build and inspect

From the repository root, with the local Docker daemon running:

```bash
docker build --platform linux/amd64 --provenance=false -f Dockerfile.lambda -t infraguard-lambda:local .
docker image inspect infraguard-lambda:local --format 'platform={{.Os}}/{{.Architecture}} size_bytes={{.Size}} user={{.Config.User}} image_id={{.Id}}'
```

This selects Linux x86-64, matching the tested WSL host and the intended Lambda
`x86_64` architecture. `--provenance=false` follows the
[AWS Python container-image instructions](https://docs.aws.amazon.com/lambda/latest/dg/python-image.html#python-image-instructions).
An arm64 image needs its own build and invocation verification. Building an image
does not invoke a handler, upload to ECR, or provision anything on AWS.

## Invoke the real image entrypoint offline

These commands use the Runtime Interface Emulator bundled in the AWS base image.
Keep the image's default entrypoint and CMD. The only writable filesystem is `/tmp`;
external networking is disabled. No ports, host directories, credentials, or API
keys are exposed to the container. The smoke client executes inside the container
and POSTs synthetic API Gateway HTTP API v2 events to the emulator over loopback.

```bash
docker run --detach --rm --platform linux/amd64 --network none --read-only \
  --tmpfs /tmp:rw,nosuid,nodev,size=64m \
  --name infraguard-lambda-check \
  -e INFRAGUARD_AI_ENABLED=false \
  -e INFRAGUARD_ENV=hosted \
  -e INFRAGUARD_DISTRIBUTED_QUOTAS_VERIFIED=false \
  -e AWS_EC2_METADATA_DISABLED=true \
  infraguard-lambda:local

docker exec -i infraguard-lambda-check python - < scripts/smoke_lambda_runtime.py
docker stop infraguard-lambda-check
```

Run the stop command even if the smoke check fails. It stops only this verification
container; the local image remains available.

The [smoke check](../scripts/smoke_lambda_runtime.py) asserts:

- The emulator transport returns HTTP 200 **and** the handler's nested
  `statusCode` is 200. A transport response alone does not prove handler success.
- Health reports the deterministic engine and disabled AI, without a provider ping.
- The server-owned `database-replacement` and dashboard-default
  `create-before-destroy` scenarios both produce IG002 in JSON and Markdown.
- Original action orders remain `delete, create` and `create, delete`; both reports
  retain the deterministic failed high-severity threshold decision.
- The explanations endpoint returns the authored disabled-AI fallback.

The existing [direct smoke check](../scripts/smoke_api_image.py) can also be run:

```bash
docker run --rm -i --network none --entrypoint python infraguard-lambda:local - < scripts/smoke_api_image.py
```

That command calls Mangum directly; it checks imports and API behavior but bypasses
the Lambda runtime entrypoint. Use the emulator check to verify that entrypoint.

## Actual local result: November 28, 2026

| Check | Result |
| --- | --- |
| Previous dashboard milestone | Synthetic IG002 review, both download payloads, 26 frontend tests, and production build passed; see [UI verification](api-dashboard.md#first-review-ui-refinement). |
| Explicit `linux/amd64` image build | Passed, exit 0; dependency layer reused from the local build cache. |
| Docker-reported image size | 216,314,365 bytes (206.29 MiB), from `docker image inspect .Size`; registry transfer size can differ. |
| Direct image smoke check | Passed: non-root, health, both replacement orders, AI fallback. |
| Actual runtime/emulator invocation | Passed: emulator HTTP 200 and handler status 200, both replacement orders returned IG002, Markdown contained IG002. |
| Isolation | Non-root user, read-only root filesystem, temporary `/tmp`, external networking disabled; hosted AI disabled. |
| Complete offline Python suite | 128 tests passed in 2.984 seconds, exit 0; AWS/Gemini calls mocked. |
| Image dependency compatibility | `python -m pip check` inside the running image: no broken requirements found. |

The complete regression suite was run with the existing local environment:

```bash
env -u GEMINI_API_KEY -u GOOGLE_API_KEY \
  INFRAGUARD_AI_ENABLED=false INFRAGUARD_ENV=hosted \
  INFRAGUARD_DISTRIBUTED_QUOTAS_VERIFIED=false AWS_EC2_METADATA_DISABLED=true \
  .venv/bin/python -m unittest discover -s tests -q
```

No Dockerfile, handler, or dependency change was required. This milestone adds a
repeatable runtime smoke check and corrects the documented Lambda build flags.
No Gemini call, AWS provisioning, Terraform operation, commit, or push occurred.

## Still requires AWS verification

The local emulator is not a deployed API Gateway or Lambda environment. A separately
approved AWS verification must cover ECR image acceptance, matching function
architecture, API Gateway routing and payload format, execution-role permissions,
CloudWatch logs, cold starts, memory/latency, concurrency, throttling, and cost.
Real DynamoDB quota transactions and IAM denial behavior remain unverified; keep
the hosted AI verification lock false. SSM key retrieval and the optional native
FAISS/Gemini worker are not tested by this lightweight image. No deployment-ready
security scan result is claimed here.
