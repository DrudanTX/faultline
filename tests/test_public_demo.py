import json
from pathlib import Path

from fastapi.testclient import TestClient

from faultline.public_demo import app


def test_public_demo_exposes_only_fixed_synthetic_simulation():
    client = TestClient(app, base_url="https://demo.example.test")
    page = client.get("/")
    assert page.status_code == 200
    assert 'data-mode="public-demo"' in page.text
    assert "Public simulation only" in page.text
    assert client.get("/assets/console.js").status_code == 200
    assert client.get("/assets/console.css").status_code == 200
    first = client.get("/api/demo").json()
    assert first["provider"] == "local"
    assert first["summary"]["paths"] == 500
    assert first["findings"][0]["invariant"] == "event_idempotency"
    assert len(first["findings"][0]["minimized"]["observations"]["merchant"]["fulfilled"]) == 2
    assert len(first["comparison"]["observations"]["merchant"]["fulfilled"]) == 1
    assert client.get("/api/demo?paths=99999999&target=remote").json() == first
    for path in (
        "/api/integration",
        "/api/integration/discover",
        "/api/explorations",
        "/api/runs",
        "/api/config/status",
        "/webhooks/stripe",
        "/openapi.json",
        "/assets/index.html",
    ):
        assert client.get(path).status_code == 404
        assert client.post(path, json={"authorize": True}).status_code == 404
    assert client.post("/api/demo", json={}).status_code == 405


def test_public_stripe_evidence_matches_saved_verification():
    client = TestClient(app, base_url="https://demo.example.test")
    data = client.get("/api/verified-sandbox").json()
    evidence = Path(__file__).resolve().parents[1] / "evidence"
    recorded = json.loads((evidence / "stripe-sandbox-retry.json").read_text())
    retry = data["retry"]
    assert retry["status"] == recorded["status"] == "sandbox_verified"
    assert retry["stripe_requests"] == recorded["requests_used"]
    assert retry["authenticated_webhook_events"] == len(recorded["authenticated_events"])
    assert retry["expected_amount"] == recorded["expected_amount"]
    for name, case in recorded["cases"].items():
        assert retry["cases"][name]["capture_count"] == case["capture_count"]
        assert retry["cases"][name]["invariant_status"] == case["invariant"]["status"]
        assert retry["cases"][name]["provider_records"] == [
            {key: row[key] for key in ("amount", "currency", "status")}
            for row in case["provider_records"]
        ]
    pay = json.loads((evidence / "pay-rails-sandbox.json").read_text())
    assert data["pay_rails"]["charge_counts"][-1]["count"] == len(pay["checks"][-1]["records"])
    assert (
        data["independent_store"]
        == json.loads((evidence / "connected-store-summary.json").read_text())["sandbox"]
    )
    serialized = json.dumps(data)
    assert all(
        field not in serialized for field in ("payment_id", "charge_id", "customer_id", "event_id")
    )
    assert client.post("/api/verified-sandbox", json={}).status_code == 405
