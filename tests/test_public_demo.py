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
