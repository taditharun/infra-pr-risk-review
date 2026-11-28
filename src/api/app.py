"""Stateless review API. Provider clients are lazy and secrets never enter responses."""

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
import json
import logging
import os
from threading import Lock
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..ai.config import Settings
from ..ai.dynamo import DynamoState
from ..ai.service import ExplanationService, create_service, fallback
from ..read_plan import PlanError, _unique_object, _reject_nonfinite_number
from ..reporting import report_dict, render_markdown
from ..risk_engine import analyze_plan
from .scenarios import catalog, scenario


LOGGER = logging.getLogger("infraguard.api")


@dataclass(frozen=True)
class ApiSettings:
    origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
    max_body_bytes: int = 1048576
    requests_per_minute: int = 30

    def __post_init__(self):
        for origin in self.origins:
            parsed = urlsplit(origin)
            if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
                    or parsed.password or parsed.path or parsed.query or parsed.fragment or "*" in origin):
                raise ValueError("CORS requires explicit origins without paths or wildcards.")
        if not 1024 <= self.max_body_bytes <= 1048576 or not 1 <= self.requests_per_minute <= 120:
            raise ValueError("Invalid API limits.")

    @classmethod
    def from_env(cls):
        origins = os.getenv("INFRAGUARD_CORS_ORIGINS")
        return cls(origins=tuple(value.strip() for value in origins.split(",") if value.strip())
                   if origins is not None else cls.origins)


class AnalyzeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: dict
    threshold: Literal["none", "low", "medium", "high", "critical"] = "high"


class ExplainInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z-]+$")


class Boundary:
    """Bound bytes before JSON decoding, including chunked requests; no body logging."""

    def __init__(self, app, settings):
        self.app, self.settings = app, settings
        self.requests, self.lock = deque(), Lock()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers", []))

        async def reject(status, message, extra=None):
            await JSONResponse({"detail": message}, status_code=status,
                               headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                        **(extra or {})})(scope, receive, send)

        if scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = headers.get(b"origin", b"").decode("latin1")
            if origin and origin not in self.settings.origins:
                return await reject(403, "Origin is not allowed.")
        if scope["path"].startswith("/api/") and scope["path"] != "/api/health" and scope["method"] != "OPTIONS":
            now = monotonic()
            with self.lock:
                while self.requests and self.requests[0] <= now - 60:
                    self.requests.popleft()
                limited = len(self.requests) >= self.settings.requests_per_minute
                if not limited:
                    self.requests.append(now)
            if limited:
                return await reject(429, "Request limit reached. Try again later.", {"Retry-After": "60"})
        if scope["method"] == "POST":
            if headers.get(b"content-encoding", b"identity") != b"identity":
                return await reject(415, "Compressed bodies are not supported.")
            if headers.get(b"content-type", b"").split(b";")[0].strip() != b"application/json":
                return await reject(415, "Send application/json.")
            try:
                length = int(headers.get(b"content-length", b"0"))
                if length < 0 or length > self.settings.max_body_bytes:
                    return await reject(413, "Request body exceeds the size limit.")
            except ValueError:
                return await reject(400, "Invalid content length.")

            async def collect():
                body = bytearray()
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        raise ValueError()
                    body.extend(message.get("body", b""))
                    if len(body) > self.settings.max_body_bytes:
                        raise OverflowError()
                    if not message.get("more_body", False):
                        return bytes(body)
            try:
                body = await asyncio.wait_for(collect(), timeout=10)
            except OverflowError:
                return await reject(413, "Request body exceeds the size limit.")
            except (ValueError, asyncio.TimeoutError):
                return await reject(408, "Request body could not be read.")

            async def bounded_receive():
                return {"type": "http.request", "body": body, "more_body": False}
            receive = bounded_receive

        async def secure_send(message):
            if message["type"] == "http.response.start":
                message["headers"] += [(b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"),
                                       (b"referrer-policy", b"no-referrer")]
            await send(message)
        await self.app(scope, receive, secure_send)


def service_from_environment():
    try:
        settings = Settings.from_env()
        hosted = bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME")) or os.getenv("INFRAGUARD_ENV", "local") != "local"
        state = None
        if hosted and settings.enabled:
            # Default closed. This latch must remain false until staging checks
            # against the real shared table pass, including concurrent workers.
            if os.getenv("INFRAGUARD_DISTRIBUTED_QUOTAS_VERIFIED", "false") != "true":
                return ExplanationService(settings, unavailable_reason="distributed_quota_required")
            import boto3
            from botocore.config import Config
            client = boto3.client("dynamodb", config=Config(connect_timeout=2, read_timeout=3,
                                 retries={"mode": "standard", "total_max_attempts": 2}))
            state = DynamoState(client, os.environ["INFRAGUARD_QUOTA_TABLE"], settings, hosted_verified=True)
        return create_service(settings, state=state)
    except Exception:
        return ExplanationService(Settings(), unavailable_reason="configuration_unavailable")


def create_app(*, settings=None, explanations=None):
    settings = settings or ApiSettings.from_env()
    service_lock = Lock()

    @asynccontextmanager
    async def lifespan(app):
        yield
        if app.state.explanations is not None:
            app.state.explanations.close()

    app = FastAPI(title="InfraGuard AI", version="0.7.0", lifespan=lifespan)
    app.state.explanations = explanations

    def ai():
        with service_lock:
            if app.state.explanations is None:
                app.state.explanations = service_from_environment()
            return app.state.explanations

    def availability():
        service = ai()
        ready = service.settings.enabled and all((service.provider, service.state, service.index, service.knowledge))
        return {"available": bool(ready), "reason": "ready" if ready else service.unavailable_reason,
                "scope": "approved_synthetic_scenarios_only", "live_provider_checked": False}

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        return JSONResponse({"detail": "Invalid request fields."}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected_error(request, error):
        LOGGER.error(json.dumps({"event": "request_failed", "service": "infraguard-api"}))
        return JSONResponse({"detail": "Request could not be completed."}, status_code=500)

    async def decode(request, model):
        try:
            value = json.loads(await request.body(), object_pairs_hook=_unique_object,
                               parse_constant=_reject_nonfinite_number)
            return model.model_validate(value)
        except (ValueError, UnicodeError, RecursionError, ValidationError):
            raise HTTPException(422, "Invalid JSON or request fields.") from None

    def review(plan, threshold):
        try:
            changes = plan.get("resource_changes", [])
            if not isinstance(changes, list) or len(changes) > 500:
                raise PlanError("Plan exceeds the 500-resource limit or has invalid changes.")
            assessment = analyze_plan(plan)
            addresses = [entry.resource.address for entry in assessment.resources]
            if len(addresses) != len(set(addresses)):
                raise PlanError("Ambiguous duplicate resource addresses.")
            if any(len(entry.resource.address) > 256 or len(entry.resource.resource_type or "") > 128
                   for entry in assessment.resources):
                raise PlanError("Resource metadata exceeds the supported length.")
            report = report_dict(assessment, threshold)
            LOGGER.info(json.dumps({"event": "analysis_completed", "service": "infraguard-api",
                                   "resources": len(assessment.resources), "findings": len(assessment.findings)}))
            return {"report": report, "markdown": render_markdown(report), "ai": availability(),
                    "policy": {"source": "deterministic_threshold", "failed": report["decision"]["failed"],
                               "conftest_executed": False}}
        except (PlanError, RecursionError, OverflowError):
            raise HTTPException(422, "Invalid or unsupported Terraform plan.") from None

    @app.get("/api/health")
    def health():
        return {"status": "ok", "engine": "deterministic", "ai": availability(),
                "observability": {"connected": False, "source": None, "metrics": None}}

    @app.get("/api/scenarios")
    def scenarios():
        return {"scenarios": catalog()}

    @app.get("/api/scenarios/{identifier}")
    def get_scenario(identifier: str):
        try:
            return {"id": identifier, **scenario(identifier)}
        except KeyError:
            raise HTTPException(404, "Unknown synthetic scenario.") from None

    @app.post("/api/analyze")
    async def analyze(request: Request):
        value = await decode(request, AnalyzeInput)
        # CPU work is bounded to 1 MiB / 500 resources; no I/O or model calls here.
        return review(value.plan, value.threshold)

    @app.post("/api/explanations")
    async def explanations_route(request: Request):
        value = await decode(request, ExplainInput)
        try:
            plan = scenario(value.scenario_id)["plan"]
        except KeyError:
            raise HTTPException(404, "Unknown synthetic scenario.") from None
        assessment = analyze_plan(plan)
        rules = sorted({finding.rule_id for finding in assessment.findings})
        # Blocking SDK work runs off the event loop. Caller cannot pick a tenant,
        # supply custom input, or turn arbitrary rule IDs into public AI requests.
        from starlette.concurrency import run_in_threadpool
        try:
            advisory = await run_in_threadpool(ai().explain, rules, tenant="anonymous-scenarios")
        except Exception:
            advisory = fallback(rules, "enrichment_unavailable")
        return {"scenario_id": value.scenario_id, "advisory": advisory, "ai": availability()}

    app.add_middleware(Boundary, settings=settings)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.origins), allow_credentials=False,
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type"], max_age=600)
    return app


app = create_app()
