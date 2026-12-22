"""Connected discovery safety and reproducible counterexample regression."""

import importlib.util
import json
from time import monotonic
from types import SimpleNamespace

import pytest

from faultline.connected import Runner, discover
from faultline.integration import Config, RequestBudget, discovery_lock
from faultline.search import minimize_replays

ADAPTER = """
DISCOVERY_OPERATIONS = ("order", "charge", "deliver", "duplicate", "inspect", "delay", "drop")
def reset(client, order):
    client.post("/reset/" + order.id, {})
def reset_verified(client, order):
    return client.get("/reset/" + order.id)["clear"]
def create_order(client, order):
    client.post("/order/" + order.id, {})
def start_payment(client, order):
    client.post("/charge/" + order.id, {})
def read_fulfillments(client, order):
    return client.get("/order/" + order.id)["count"]
"""


class SyntheticApp:
    """A mocked independent target with a deliberately faulty fulfillment handler."""

    def __init__(self):
        self.orders = {}
        self.calls = []
        self.marker = True
        self.reset_ok = True

    def connection(self, *args, **kwargs):
        app = self

        class Connection:
            def request(self, method, path, body, headers):
                app.calls.append((method, path))
                status, payload, response_headers = 200, {}, {}
                if path == "/health":
                    response_headers = {"X-Faultline-Test-Mode": "isolated"}
                    if app.marker:
                        response_headers["X-Faultline-Discovery"] = "scoped-reset"
                elif method == "OPTIONS":
                    response_headers = {"Allow": "POST"}
                elif path == "/webhook":
                    event = json.loads(body)
                    app.orders[event["data"]["object"]["metadata"]["faultline_order"]] += 1
                else:
                    operation, order = path.strip("/").split("/")
                    if operation == "reset":
                        if method == "POST":
                            app.orders.pop(order, None)
                        else:
                            payload = {"clear": app.reset_ok and order not in app.orders}
                    elif operation == "order" and method == "POST":
                        app.orders[order] = 0
                    elif operation == "order":
                        payload = {"count": app.orders[order]}
                self.response = SimpleNamespace(
                    status=status,
                    getheaders=lambda: list(response_headers.items()),
                    read=lambda size: json.dumps(payload).encode(),
                )

            def getresponse(self):
                return self.response

            def close(self):
                pass

        return Connection()


@pytest.fixture
def target(tmp_path, monkeypatch):
    app = SyntheticApp()
    monkeypatch.setattr("faultline.integration.http.client.HTTPConnection", app.connection)
    monkeypatch.setenv("FAULTLINE_TEST_WEBHOOK_SECRET", "whsec_fixture_aabbccddee")
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.setenv("FAULTLINE_ENABLE_SANDBOX", "0")
    (tmp_path / "faultline_adapter.py").write_text(ADAPTER)
    config = Config(
        "fastapi", "http://127.0.0.1:8000", "/health", "/webhook", "full", "simulation", True
    )
    options = {
        "authorize": True,
        "algorithm": "bfs",
        "seed": 42,
        "depth": 6,
        "paths": 24,
        "requests": 512,
        "faults": 3,
    }
    return tmp_path, config, options, app


def test_connected_discovers_minimizes_and_confirms(target):
    root, config, options, app = target
    result = discover(root, config, options)
    assert result["findings"]
    failure = next(row for row in result["findings"] if row["invariant"] == "exactly_once_fulfillment")
    assert failure["minimized"]["actions"] == ["order", "charge", "deliver", "duplicate"]
    assert failure["confirmation"]["observations"]["fulfillments"] == 2
    assert result["requests_used"] == len(app.calls) <= options["requests"]
    assert not app.orders
    replay = discover(root, config, {**options, "replay": failure["minimized"]["actions"]})
    assert replay["replay"]["observations"] == failure["confirmation"]["observations"]
    assert not app.orders
    assert "whsec_fixture" not in json.dumps(result)


@pytest.mark.parametrize(
    "blocker",
    [
        "authorization",
        "live_key",
        "sandbox_optin",
        "budget",
        "marker",
        "reset_hook",
        "reset_verification",
        "unknown_operation",
    ],
)
def test_connected_rejects_unsafe_mutation(target, monkeypatch, blocker):
    root, config, options, app = target
    if blocker == "authorization":
        options["authorize"] = False
    elif blocker == "live_key":
        monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_synthetic")
    elif blocker == "sandbox_optin":
        monkeypatch.setenv("FAULTLINE_ENABLE_SANDBOX", "1")
    elif blocker == "budget":
        options["requests"] = 513
    elif blocker == "marker":
        app.marker = False
    elif blocker == "reset_hook":
        (root / "faultline_adapter.py").write_text(ADAPTER.replace("def reset_verified", "def ignored"))
    elif blocker == "reset_verification":
        app.reset_ok = False
    elif blocker == "unknown_operation":
        (root / "faultline_adapter.py").write_text(
            ADAPTER.replace('"drop"', '"sk_live_not_a_capability"')
        )
    report = discover(root, config, options)
    assert not app.orders
    assert not any(
        path.startswith(("/order/", "/charge/")) or path == "/webhook"
        for method, path in app.calls
        if method == "POST"
    )
    assert any(row["status"] in {"unsupported", "inconclusive"} for row in report["results"])
    assert "sk_live_" not in json.dumps(report)


def test_connected_budget_and_invalid_replay(target):
    root, config, options, app = target
    result = discover(root, config, {**options, "requests": 24})
    assert result["requests_used"] <= 24 and not app.orders
    before = len(app.calls)
    result = discover(root, config, {**options, "replay": ["order", "duplicate"]})
    assert any(row["status"] == "inconclusive" for row in result["results"])
    assert not any(method == "POST" for method, _ in app.calls[before:])
    assert not app.orders


def test_discovery_lock_is_exclusive(tmp_path):
    with discovery_lock(tmp_path), pytest.raises(BlockingIOError), discovery_lock(tmp_path):
        pytest.fail("Concurrent discovery acquired the project lock")


def test_connected_minimization_removes_irrelevant_steps(target):
    root, config, _, app = target
    spec = importlib.util.spec_from_file_location("test_adapter", root / "faultline_adapter.py")
    assert spec and spec.loader
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    runner = Runner(config, adapter, adapter.DISCOVERY_OPERATIONS, RequestBudget(512), monotonic() + 10)
    original = runner.replay(["order", "inspect", "charge", "inspect", "deliver", "duplicate"])
    result = minimize_replays(original, "exactly_once_fulfillment", runner.replay, limit=20)
    assert result.execution.actions == ["order", "charge", "deliver", "duplicate"]
    assert len(result.removed) == 2 and not app.orders
