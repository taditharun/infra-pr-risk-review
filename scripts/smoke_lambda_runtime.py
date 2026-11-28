"""Exercise the image's running Lambda emulator via loopback, not a direct import.

Run through ``docker exec -i CONTAINER python - < scripts/smoke_lambda_runtime.py``.
The container must have AI disabled and can use --network none / --read-only.
Only server-owned synthetic scenarios are submitted. No host dependencies needed.
"""

import json
import os
from urllib.request import Request, urlopen


ENDPOINT = "http://127.0.0.1:8080/2015-03-31/functions/function/invocations"


def invoke(method, path, body=None):
    event = {
        "version": "2.0", "routeKey": "$default", "rawPath": path,
        "rawQueryString": "",
        "headers": {"host": "offline.test", "content-type": "application/json"},
        "requestContext": {"http": {
            "method": method, "path": path, "sourceIp": "127.0.0.1",
            "protocol": "HTTP/1.1", "userAgent": "offline-lambda-smoke",
        }},
        "body": json.dumps(body) if body is not None else None,
        "isBase64Encoded": False,
    }
    request = Request(ENDPOINT, data=json.dumps(event).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=30) as response:
        assert response.status == 200, "Emulator HTTP request failed."
        result = json.load(response)
    assert result.get("statusCode") == 200, "Handler did not return HTTP 200."
    assert not result.get("isBase64Encoded", False), "Expected a JSON text body."
    return json.loads(result["body"])


def main():
    assert os.getuid() != 0, "Runtime must use a non-root user."
    health = invoke("GET", "/api/health")
    assert health["engine"] == "deterministic"
    assert health["ai"]["available"] is False
    assert health["ai"]["reason"] == "disabled", "Disable AI before this smoke check."
    assert health["ai"]["live_provider_checked"] is False
    print("PASS: emulator HTTP 200; handler HTTP 200; hosted AI disabled", flush=True)

    for identifier, actions in (
        ("database-replacement", ["delete", "create"]),
        ("create-before-destroy", ["create", "delete"]),
    ):
        sample = invoke("GET", "/api/scenarios/" + identifier)
        payload = invoke("POST", "/api/analyze", {"plan": sample["plan"]})
        report = payload["report"]
        assert report["resources"][0]["actions"] == actions
        assert "IG002" in {finding["rule_id"] for finding in report["findings"]}
        assert "IG002" in payload["markdown"]
        assert report["decision"] == {
            "source": "deterministic", "threshold": "high", "failed": True,
        }
        print(json.dumps({
            "scenario": identifier, "emulator_http_status": 200,
            "handler_status": 200, "actions": actions, "finding": "IG002",
            "decision": report["decision"],
        }), flush=True)

    advisory = invoke("POST", "/api/explanations", {"scenario_id": "public-ssh"})["advisory"]
    assert advisory["status"] == "fallback" and advisory["reason"] == "disabled"
    print("PASS: runtime entrypoint, both replacements, Markdown, disabled-AI fallback")


if __name__ == "__main__":
    main()
