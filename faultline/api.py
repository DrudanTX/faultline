"""Loopback-only operator console. Sandbox mutations are CLI-only."""

import os
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .artifacts import Store, record, regression, render, report
from .cli import TARGETS, demo_run, replay_record
from .engine import FAULTS
from .integration import run_project
from .scenarios import SCENARIOS
from .search import Budget, explore

app = FastAPI(title="Faultline", version="0.1.0", docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
store = Store()
job = BoundedSemaphore(1)
assets = Path(__file__).with_name("static")
app.mount("/assets", StaticFiles(directory=assets), name="assets")


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, _error: RequestValidationError):
    # FastAPI's default includes raw invalid inputs, which may contain secrets.
    return JSONResponse({"detail": "Invalid request fields or values"}, status_code=422)


class DiscoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    authorize: bool


class ExploreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    target: Literal["vulnerable", "resilient"] = "vulnerable"
    algorithm: Literal["bfs", "random"] = "random"
    depth: int = Field(default=8, ge=1, le=30)
    paths: int = Field(default=500, ge=1, le=3000)
    states: int = Field(default=1000, ge=1, le=3000)
    seconds: float = Field(default=10, gt=0, le=15)
    faults: int = Field(default=3, ge=0, le=30)
    seed: int = Field(default=42, ge=0, le=4294967295)
    stop_first: bool = False
    enabled_faults: list[str] | None = Field(default=None, max_length=12)


@app.middleware("http")
async def enforce_local_mutations(request: Request, call_next):
    if request.method == "POST" and request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
            return JSONResponse({"detail": "Cross-origin mutation rejected"}, 403)
        if request.url.path in {
            "/api/explorations",
            "/api/demo",
            "/api/integration/test",
            "/api/integration/discover",
        } and (request.headers.get("content-type", "").split(";", 1)[0] != "application/json"):
            return JSONResponse({"detail": "Expected application/json"}, 415)
    return await call_next(request)


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(assets / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": "local"}


def integration_project() -> Path:
    project = os.environ.get("FAULTLINE_INTEGRATION_PROJECT")
    if not project:
        raise HTTPException(
            404, "Start the dashboard with --project to connect a trusted local application"
        )
    return Path(project)


@app.get("/api/integration")
def integration_status():
    return run_project(integration_project(), "doctor")


@app.post("/api/integration/test")
def integration_test():
    project = integration_project()
    if not job.acquire(blocking=False):
        raise HTTPException(409, "Another test is running")
    try:
        return run_project(project, "test")
    finally:
        job.release()


@app.post("/api/integration/discover")
def integration_discover(inputs: DiscoveryRequest):
    if not inputs.authorize:
        raise HTTPException(422, "Explicit discovery authorization required")
    project = integration_project()
    if not job.acquire(blocking=False):
        raise HTTPException(409, "Another test is running")
    try:
        return run_project(
            project,
            "discover",
            discovery_options={
                "authorize": inputs.authorize,
                "algorithm": "bfs",
                "seed": 42,
                "depth": 6,
                "paths": 24,
                "requests": 512,
                "faults": 3,
            },
        )
    finally:
        job.release()


@app.get("/api/config/status")
def config_status():
    return {
        "mode": "local",
        "sandbox_cli_opt_in": os.environ.get("FAULTLINE_ENABLE_SANDBOX") == "1",
        "supported_faults": list(FAULTS),
    }


@app.get("/api/scenarios")
def scenarios():
    return SCENARIOS


@app.get("/api/runs")
def runs(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return store.recent(limit, offset)


def lookup(table: str, key: str):
    try:
        return store.get(table, key)
    except ValueError:
        raise HTTPException(404, "Identifier not found") from None


@app.get("/api/runs/{key}")
def run_detail(key: str):
    return lookup("runs", key)


@app.get("/api/failures/{key}")
def failure_detail(key: str):
    return lookup("failures", key)


@app.get("/api/failures/{key}/regression", response_class=PlainTextResponse)
def failure_regression(key: str):
    return regression(lookup("failures", key))


@app.get("/api/failures/{key}/compare")
def comparison(key: str):
    finding = lookup("failures", key)
    return {target: record(replay_record(finding["minimized"], target)) for target in TARGETS}


@app.get("/api/failures/{key}/sandbox")
def sandbox_verification(key: str):
    lookup("failures", key)
    return store.latest_sandbox_result(key)


@app.get("/api/reports/{key}")
def export(key: str, format: Literal["json", "markdown", "html"] = "json"):
    types = {"json": "application/json", "markdown": "text/plain", "html": "text/html"}
    return Response(render(lookup("runs", key), format), media_type=types[format])


@app.post("/api/explorations", status_code=201)
def start(inputs: ExploreRequest):
    if not job.acquire(blocking=False):
        raise HTTPException(409, "Another exploration is running")
    try:
        budget = Budget(inputs.depth, inputs.paths, inputs.states, inputs.seconds, inputs.faults)
        result = explore(
            inputs.target,
            budget,
            inputs.algorithm,
            inputs.seed,
            inputs.stop_first,
            set(inputs.enabled_faults) if inputs.enabled_faults is not None else None,
        )
        run = report(result, budget, inputs.target, inputs.algorithm, inputs.seed)
        run["enabled_faults"] = inputs.enabled_faults
        run["stop_first"] = inputs.stop_first
        store.put(run)
        return run
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    finally:
        job.release()


@app.post("/api/demo", status_code=201)
def start_demo():
    if not job.acquire(blocking=False):
        raise HTTPException(409, "Another exploration is running")
    try:
        run = demo_run()
        store.put(run)
        return run
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    finally:
        job.release()


@app.post("/webhooks/stripe")
async def stripe_webhook(request: Request):
    secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
    if os.environ.get("FAULTLINE_ENABLE_SANDBOX") != "1" or not secret:
        raise HTTPException(503, "Sandbox webhook receiver is disabled")
    from starlette.concurrency import run_in_threadpool

    from .stripe_sandbox import ingest

    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 1048576:
            raise HTTPException(413, "Webhook exceeds 1 MiB")
    try:
        accepted = await run_in_threadpool(
            ingest, store, bytes(raw), request.headers.get("stripe-signature", ""), secret
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(400, "Invalid sandbox webhook") from None
    return {"accepted": accepted}
