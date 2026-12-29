import json
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from faultline import api
from faultline.artifacts import Store
from faultline.cli import main
from faultline.scenarios import load_scenario


def test_cli_discovers_exports_and_generates_executable_regression(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FAULTLINE_DB", str(tmp_path / "runs.db"))
    assert main(["demo", "--out", str(tmp_path)]) == 0
    captured = capsys.readouterr().out
    assert "expected 1; observed 2" in captured
    run = json.loads((tmp_path / "report.json").read_text())
    finding = run["findings"][0]
    assert len(finding["original"]["actions"]) > len(finding["minimized"]["actions"])
    assert main(["reproduce", finding["id"]]) == 1
    assert main(["reproduce", finding["id"], "--target", "resilient"]) == 0
    assert main(["reproduce", finding["id"], "--from-report", str(tmp_path / "report.json")]) == 1
    for target, expected in [("resilient", 0), ("vulnerable", 1)]:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", str(tmp_path / "test_generated.py")],
            env={**os.environ, "FAULTLINE_TEST_TARGET": target},
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == expected, result.stdout + result.stderr


def test_api_persistence_validation_comparison_and_host_boundary(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "store", Store(tmp_path / "runs.db"))
    client = TestClient(api.app, base_url="http://127.0.0.1")
    assert client.get("/").status_code == 200
    assert client.get("/assets/console.js").status_code == 200
    assert client.get("/api/runs").json() == []
    assert client.post("/api/explorations", json={"paths": 3001}).status_code == 422
    assert (
        client.post(
            "/api/explorations", headers={"Origin": "https://other.invalid"}, json={}
        ).status_code
        == 403
    )
    assert client.get("/api/runs", headers={"Host": "other.invalid"}).status_code == 400
    response = client.post("/api/explorations", json={"algorithm": "bfs", "paths": 100})
    assert response.status_code == 201
    run = response.json()
    assert client.get("/api/runs").json()[0]["id"] == run["id"]
    finding = next(row for row in run["findings"] if row["invariant"] == "event_idempotency")
    compare = client.get(f"/api/failures/{finding['id']}/compare").json()
    assert len(compare["vulnerable"]["observations"]["merchant"]["fulfilled"]) == 2
    assert len(compare["resilient"]["observations"]["merchant"]["fulfilled"]) == 1
    assert (
        client.get(f"/api/reports/{run['id']}?format=html")
        .headers["content-type"]
        .startswith("text/html")
    )


@pytest.mark.parametrize(("merchant", "expected"), [("vulnerable", 1), ("resilient", 0)])
def test_scenario_statistics_match_execution(tmp_path, monkeypatch, capsys, merchant, expected):
    monkeypatch.setenv("FAULTLINE_DB", str(tmp_path / "runs.db"))
    assert main(["run", "duplicate", "--merchant", merchant]) == expected
    run = json.loads(capsys.readouterr().out)
    summary = run["summary"]
    assert summary["replayed_actions"] == len(run["execution"]["actions"]) == 4
    assert summary["failing_paths"] == expected
    assert summary["first_failure_path"] == (1 if expected else None)
    assert summary["first_failure_seconds"] == (summary["seconds"] if expected else None)


def test_portable_report_rejects_invalid_target(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FAULTLINE_DB", str(tmp_path / "runs.db"))
    path = tmp_path / "report.json"
    case = {"actions": ["order"], "target": [], "amount": 100, "refund_amount": 50}
    report = {"schema": 1, "provider": "local", "findings": [{"id": "example", "minimized": case}]}
    path.write_text(json.dumps(report))
    assert main(["reproduce", "example", "--from-report", str(path)]) == 2
    assert "Configuration error" in capsys.readouterr().err


def test_yaml_rejects_constructor_tags_and_accepts_strict_schema(tmp_path):
    path = tmp_path / "scenario.yml"
    path.write_text("!!python/object/apply:builtins.print [unexpected]")
    with pytest.raises(ValueError, match="Invalid YAML"):
        load_scenario(path)
    path.write_text(
        "version: 1\nname: sample\ntarget: resilient\namount: 100\nactions: [order, charge, deliver]"
    )
    assert load_scenario(path).merchant.amount == 100


def test_one_click_demo_persists_real_discovery_and_resilient_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "store", Store(tmp_path / "demo.db"))
    client = TestClient(api.app, base_url="http://127.0.0.1")
    assert client.post("/api/demo").status_code == 415
    assert (
        client.post("/api/demo", json={}, headers={"Origin": "https://other.invalid"}).status_code == 403
    )
    response = client.post("/api/demo", json={})
    assert response.status_code == 201
    run = response.json()
    finding = run["findings"][0]
    assert run["provider"] == "local"
    assert run["summary"]["paths"] == 500
    assert len(finding["original"]["actions"]) == 5
    assert len(finding["minimized"]["actions"]) == 4
    assert len(finding["minimized"]["observations"]["merchant"]["fulfilled"]) == 2
    assert len(run["comparison"]["observations"]["merchant"]["fulfilled"]) == 1
    assert client.get(f"/api/runs/{run['id']}").json()["comparison"] == run["comparison"]
    assert "assert result.status" in client.get(f"/api/failures/{finding['id']}/regression").text
