"""Verify that the release routing matches the implemented API and frontend calls."""

import ast
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_API_ROUTES = {
    "/api/health",
    "/api/scenarios",
    "/api/scenarios/{identifier}",
    "/api/analyze",
    "/api/explanations",
}


def fail(message):
    print(f"FAIL: {message}", file=sys.stderr)
    raise SystemExit(1)


def api_routes():
    tree = ast.parse((ROOT / "src/api/app.py").read_text(encoding="utf-8"))
    routes = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if (isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and isinstance(decorator.func.value, ast.Name)
                    and decorator.func.value.id == "app"
                    and decorator.func.attr in {"get", "post", "put", "patch", "delete"}
                    and decorator.args
                    and isinstance(decorator.args[0], ast.Constant)
                    and isinstance(decorator.args[0].value, str)
                    and decorator.args[0].value.startswith("/api/")):
                routes.add(decorator.args[0].value)
    return routes


def main():
    actual_routes = api_routes()
    if actual_routes != EXPECTED_API_ROUTES:
        fail(f"API routes changed: expected {sorted(EXPECTED_API_ROUTES)}, got {sorted(actual_routes)}")

    frontend_api = (ROOT / "frontend/src/api.js").read_text()
    frontend_app = (ROOT / "frontend/src/App.jsx").read_text()
    if "`${base}/api${path}`" not in frontend_api:
        fail("frontend/src/api.js does not preserve the /api prefix")
    for path in ("/health", "/scenarios/", "/analyze", "/explanations"):
        if path not in frontend_app and path not in frontend_api:
            fail(f"frontend does not reference the expected API suffix {path}")

    terraform = "\n".join(path.read_text() for path in sorted((ROOT / "infra").glob("*.tf")))
    required_fragments = {
        'route_key = "ANY /api/{proxy+}"': "API Gateway route",
        'path_pattern': "CloudFront API behavior",
        'default_root_object = "index.html"': "CloudFront frontend root object",
        '4135ea2d-6df8-44a3-9df3-4b5a84be39ad': "CloudFront disabled API cache policy",
        'b689b0a8-53d0-40ab-baf2-68738e2966ac': "CloudFront API origin request policy",
        'INFRAGUARD_AI_ENABLED': "hosted AI lock",
        'INFRAGUARD_DISTRIBUTED_QUOTAS_VERIFIED': "distributed quota safety latch",
        'INFRAGUARD_QUOTA_TABLE': "DynamoDB quota table configuration",
        'aws_dynamodb_table" "ai_quota"': "on-demand quota table",
        'billing_mode = "PAY_PER_REQUEST"': "on-demand quota billing",
        'ssm:GetParameter': "scoped SSM secret access",
        'regex("^.+@sha256:[0-9a-f]{64}$"': "immutable Lambda image validation",
    }
    for fragment, name in required_fragments.items():
        if fragment not in terraform:
            fail(f"Terraform is missing the {name} contract")
    if 'path_pattern             = "/api/*"' not in terraform:
        fail("Terraform is missing the CloudFront /api/* path pattern")
    variables = (ROOT / "infra/variables.tf").read_text(encoding="utf-8")
    if 'default     = ["*"]' in variables:
        fail("Terraform must not allow wildcard CORS")
    if 'default     = ["https://taditharun.github.io"]' not in variables:
        fail("Terraform CORS default does not match the approved site origin")
    if 'variable "hosted_ai_enabled"' not in variables or 'default     = false' not in variables:
        fail("Hosted AI must be disabled by default")
    if 'variable "distributed_quotas_verified"' not in variables or 'default     = false' not in variables:
        fail("Distributed quota verification must be disabled by default")

    if re.search(r"custom_error_response", terraform):
        fail("CloudFront custom error rewrites are not allowed because they can rewrite API errors to index.html")

    print("PASS: API routes, frontend /api calls, exact CORS origin, quota guards, CloudFront routing, disabled AI defaults, and digest-gated Lambda contract agree")


if __name__ == "__main__":
    main()
