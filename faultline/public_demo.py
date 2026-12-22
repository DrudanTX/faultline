"""Public, read-only sample simulation. Never mount the local operator API here."""

from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

from .cli import demo_run
from .scenarios import SCENARIOS

app = FastAPI(title="Faultline public simulation", docs_url=None, redoc_url=None, openapi_url=None)
assets = Path(__file__).with_name("static")


@lru_cache(maxsize=1)
def synthetic_demo() -> dict[str, Any]:
    # Fixed budget, built-in samples, no user input, network, credentials or database.
    return demo_run()


@app.get("/")
def homepage():
    return FileResponse(assets / "public-demo.html")


@app.get("/assets/console.css")
def stylesheet():
    return FileResponse(assets / "console.css", media_type="text/css")


@app.get("/assets/console.js")
def script():
    return FileResponse(assets / "console.js", media_type="application/javascript")


@app.get("/api/demo")
def demo():
    return JSONResponse(synthetic_demo(), headers={"Cache-Control": "public, max-age=60, s-maxage=3600"})


@app.get("/api/verified-sandbox")
def verified_sandbox():
    # This allowlisted snapshot contains previously recorded outcomes, no Stripe credentials or object IDs.
    return FileResponse(assets / "public-stripe-evidence.json", media_type="application/json")


@app.get("/api/scenarios")
def scenarios():
    return SCENARIOS


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": "public_simulation"}
