"""Run inside either API image via stdin, with --network none. No test dependencies."""

import json
import os

from src.api.lambda_handler import handler
from src.api.scenarios import scenario


def invoke(path, body=None):
    event = {
        "version": "2.0", "routeKey": "$default", "rawPath": path, "rawQueryString": "",
        "headers": {"host": "offline.test", "content-type": "application/json"},
        "requestContext": {"http": {"method": "POST" if body is not None else "GET", "path": path,
                                   "sourceIp": "127.0.0.1", "protocol": "HTTP/1.1"}},
        "body": json.dumps(body) if body is not None else None, "isBase64Encoded": False,
    }
    result = handler(event, None)
    assert result["statusCode"] == 200, result["statusCode"]
    return json.loads(result["body"])


assert os.getuid() != 0, "Runtime must use a non-root user."
health = invoke("/api/health")
assert health["engine"] == "deterministic" and health["ai"]["available"] is False
for identifier, actions in (("database-replacement", ["delete", "create"]),
                            ("create-before-destroy", ["create", "delete"])):
    report = invoke("/api/analyze", {"plan": scenario(identifier)["plan"]})["report"]
    assert report["decision"] == {"source": "deterministic", "threshold": "high", "failed": True}
    assert report["resources"][0]["actions"] == actions
    assert "IG002" in [finding["rule_id"] for finding in report["findings"]]
advisory = invoke("/api/explanations", {"scenario_id": "public-ssh"})["advisory"]
assert advisory["status"] == "saved" and advisory["source"] == "saved_sample"
assert advisory["evidence_trace"]["model_inference"] == "none"
assert advisory["evidence_trace"]["evidence_missing"] is True
print("PASS: non-root runtime, HTTP API v2 health, both replacement orders, saved offline guidance")
