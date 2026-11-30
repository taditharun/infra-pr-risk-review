"""Run read-only smoke checks against a deployed CloudFront URL."""

import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def request(base_url, path, method="GET", payload=None, timeout=30):
    body = None if payload is None else json.dumps(payload).encode()
    request = Request(
        base_url.rstrip("/") + path,
        data=body,
        method=method,
        headers={"Content-Type": "application/json"} if body is not None else {},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, response.headers, json.load(response)
    except (HTTPError, URLError) as error:
        raise SystemExit(f"FAIL: {method} {path}: {error}") from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="CloudFront URL, for example https://d123.cloudfront.net")
    parser.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args()

    status, headers, health = request(args.base_url, "/api/health", timeout=args.timeout)
    assert status == 200, status
    assert health["status"] == "ok" and health["engine"] == "deterministic"
    assert health["ai"]["available"] is False
    assert health["ai"]["live_provider_checked"] is False
    assert headers.get("cache-control") == "no-store", "API response must not be cached"

    status, _, sample = request(args.base_url, "/api/scenarios/create-before-destroy", timeout=args.timeout)
    assert status == 200 and sample["id"] == "create-before-destroy"
    status, _, reviewed = request(
        args.base_url,
        "/api/analyze",
        method="POST",
        payload={"plan": sample["plan"], "threshold": "high"},
        timeout=args.timeout,
    )
    assert status == 200
    report = reviewed["report"]
    assert report["decision"] == {"source": "deterministic", "threshold": "high", "failed": True}
    assert report["resources"][0]["actions"] == ["create", "delete"]
    assert "IG002" in {finding["rule_id"] for finding in report["findings"]}
    print("PASS: /api/health 200, API no-store, hosted AI disabled, and synthetic create-before-destroy review returned IG002")


if __name__ == "__main__":
    main()
