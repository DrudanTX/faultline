import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from fastapi.testclient import TestClient

from faultline import integration
from faultline.api import app
from faultline.integration import initialize, local_target, run_project
from faultline.project_scan import scan

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "fastapi_integration"


def options(port=8000, level="full"):
    return SimpleNamespace(
        yes=True,
        authorize_local=True,
        framework="fastapi",
        address=f"http://127.0.0.1:{port}",
        health=None,
        webhook=None,
        mode=None,
        level=level,
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://example.test:443",
        "http://localhost.evil:8000",
        "http://127.0.0.1:8000@evil.test",
        "http://127.0.0.1:8000/a",
        "http://127.0.0.1:8000?x=y",
        "http://0.0.0.0:8000",
    ],
)
def test_rejects_non_loopback_or_ambiguous_addresses(url):
    with pytest.raises(ValueError):
        local_target(url)


def test_scan_and_safe_setup(tmp_path, monkeypatch):
    (tmp_path / "app.py").write_text(
        "from flask import Flask\nimport stripe\nraise RuntimeError('never run')\n"
        "@app.post('/stripe-webhook')\ndef webhook(): pass\n"
    )
    (tmp_path / "requirements.txt").write_text("fastapi\ndjango\n")
    detected = scan(tmp_path)
    assert detected["frameworks"] == ["django", "fastapi", "flask"]
    assert detected["webhook_candidates"] == ["/stripe-webhook"]
    assert detected["stripe_files"] == ["app.py"]
    assert not detected["verified"]
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_must_stay_private")
    args = options()
    args.authorize_local = False
    with pytest.raises(ValueError, match="authorization"):
        initialize(tmp_path, args)
    assert not (tmp_path / "faultline.yaml").exists()
    args.authorize_local = True
    initialize(tmp_path, args)
    config = (tmp_path / "faultline.yaml").read_text()
    assert "sk_test_" not in config
    with pytest.raises(ValueError, match="unchanged"):
        initialize(tmp_path, args)
    assert (tmp_path / "faultline.yaml").read_text() == config


def test_fastapi_reference_cli_workflow(tmp_path, monkeypatch):
    with socket.socket() as tcp:
        tcp.bind(("127.0.0.1", 0))
        port = tcp.getsockname()[1]
    key = "whsec_fixture_aabbccdd11"
    monkeypatch.setenv("FAULTLINE_TEST_WEBHOOK_SECRET", key)
    monkeypatch.setenv("FAULTLINE_REFERENCE_ISOLATED", "1")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "reference:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=EXAMPLE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(40):
            try:
                with urlopen(f"http://127.0.0.1:{port}/faultline-health", timeout=0.2):
                    break
            except URLError:
                time.sleep(0.05)
        else:
            pytest.fail("Reference app did not start")
        initialize(tmp_path, options(port))
        copyfile(EXAMPLE / "reference_hooks.py", tmp_path / "faultline_adapter.py")
        doctor = run_project(tmp_path, "doctor")
        assert all(row["status"] == "PASS" for row in doctor["checks"])
        assert "read_fulfillments" in doctor["supported"]
        result = run_project(tmp_path, "test")
        outcomes = result["results"]
        assert sum(row["status"] == "pass" for row in outcomes) == 10
        assert not {row["status"] for row in outcomes}.intersection({"fail", "inconclusive"})
        report = (tmp_path / result["report"]).read_text()
        assert key not in report
        assert json.loads(report)["sandbox_status"] == "not_run"
        adapter_path = tmp_path / "faultline_adapter.py"
        original_adapter = adapter_path.read_text()
        adapter_path.write_text(
            original_adapter + "\n\ndef read_fulfillments(client, order):\n    return 2\n"
        )
        failed = run_project(tmp_path, "test")
        mismatches = [row for row in failed["results"] if row["check"] == "read_fulfillments"]
        assert all(
            row["status"] == "fail" and row["expected"] == 1 and row["observed"] == 2
            for row in mismatches
        )
        adapter_path.write_text(original_adapter)
        cfg = tmp_path / "faultline.yaml"
        cfg.write_text(json.dumps({**json.loads(cfg.read_text()), "level": "basic"}))
        basic = run_project(tmp_path, "test")
        assert sum(row["status"] == "pass" for row in basic["results"]) == 2
        assert all(
            row["status"] == "unsupported"
            for row in basic["results"]
            if row["check"].startswith("read_")
        )
        monkeypatch.setenv("FAULTLINE_INTEGRATION_PROJECT", str(tmp_path))
        client = TestClient(app, base_url="http://127.0.0.1")
        assert client.get("/api/integration").json()["level"] == "basic"
        assert (
            client.post(
                "/api/integration/test", json={}, headers={"Origin": "https://wrong.invalid"}
            ).status_code
            == 403
        )
        assert client.post("/api/integration/test", json={}).json()["report"].startswith(".faultline/")
        assert client.post("/api/integration/discover", json={}).status_code == 422
        assert client.post("/api/integration/discover", json={"authorize": False}).status_code == 422
        assert client.post("/api/integration/discover", json={"authorize": 1}).status_code == 422
        assert (
            client.post(
                "/api/integration/discover", json={"authorize": True, "project": "/tmp"}
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/integration/discover",
                json={"authorize": True},
                headers={"Origin": "https://wrong.invalid"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/integration/discover", data="{}", headers={"Content-Type": "text/plain"}
            ).status_code
            == 415
        )
        discovery = client.post("/api/integration/discover", json={"authorize": True}).json()
        assert discovery["results"][0]["status"] == "unsupported"
    finally:
        server.terminate()
        server.wait(timeout=8)


def test_no_delivery_when_health_marker_is_missing(tmp_path, monkeypatch):
    seen = []

    def respond(self, method, path):
        seen.append(method)
        return 200, {}, b"{}"

    monkeypatch.setattr(integration.LocalClient, "request", respond)
    monkeypatch.setenv("FAULTLINE_TEST_WEBHOOK_SECRET", "whsec_fixture_aabbccdd11")
    config = integration.Config(
        "fastapi", "http://localhost:8000", "/health", "/webhook", "basic", "simulation", True
    )
    assert integration.tested(tmp_path, config)["results"][0]["status"] == "inconclusive"
    assert seen == ["GET"]
