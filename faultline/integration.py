"""Isolated developer integration configuration and HTTP fixtures."""

import hashlib
import hmac
import http.client
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from .project_scan import FRAMEWORKS, ROUTE, scan
from .provider import LocalProvider
from .sdk import DISCOVERY_OPERATIONS, PaymentState, TestOrder

CONFIG_NAME = "faultline.yaml"
ADAPTER_NAME = "faultline_adapter.py"
HOOKS = (
    "reset",
    "reset_verified",
    "create_order",
    "start_payment",
    "read_payment",
    "read_order",
    "read_fulfillments",
    "read_refunds",
)
REQUIRED_SETUP = {"create_order", "start_payment"}
TEMPLATE = '''"""Optional trusted test hooks. Add only operations your app supports."""

# from faultline.sdk import PaymentState, ReadClient, TestClient, TestOrder
#
# def create_order(client: TestClient, order: TestOrder) -> None: ...
# def start_payment(client: TestClient, order: TestOrder) -> None: ...
# def read_payment(client: ReadClient, order: TestOrder) -> PaymentState: ...
# def read_order(client: ReadClient, order: TestOrder) -> str: ...
# def read_fulfillments(client: ReadClient, order: TestOrder) -> int: ...
# def read_refunds(client: ReadClient, order: TestOrder) -> int: ...
# def reset(client: TestClient, order: TestOrder) -> None: ...
# def reset_verified(client: ReadClient, order: TestOrder) -> bool: ...
# DISCOVERY_OPERATIONS = ("order", "charge", "deliver", "duplicate")
'''


@dataclass(frozen=True)
class Config:
    framework: str
    address: str
    health: str
    webhook: str
    level: str
    mode: str
    authorized_local: bool


def local_target(address: str) -> tuple[str, int]:
    if not re.fullmatch(r"http://(?:localhost|127\.0\.0\.1|\[::1\]):[1-9][0-9]{0,4}/?", address):
        raise ValueError("Use an explicit loopback HTTP address and port")
    url = urlsplit(address)
    assert url.netloc
    port = int(url.netloc.rsplit(":", 1)[1])
    if port > 65535:
        raise ValueError("Local port is outside the valid range")
    return ("::1" if url.hostname == "::1" else "127.0.0.1"), port


def validate(data: Any) -> Config:
    fields = {"framework", "address", "health", "webhook", "level", "mode", "authorized_local"}
    if not isinstance(data, dict) or set(data) != fields:
        raise ValueError("Invalid configuration fields")
    if data["authorized_local"] is not True:
        raise ValueError("Explicit authorization for an isolated local test instance is required")
    if any(not isinstance(data[key], str) for key in fields - {"authorized_local"}):
        raise ValueError("Invalid configuration values")
    if (
        data["framework"] not in (*FRAMEWORKS, "other")
        or data["level"] not in {"basic", "full"}
        or data["mode"] not in {"simulation", "sandbox"}
    ):
        raise ValueError("Invalid framework, level or mode")
    if data["mode"] == "sandbox" and data["level"] != "basic":
        raise ValueError("Sandbox event replay currently supports basic integration only")
    local_target(data["address"])
    if not all(ROUTE.fullmatch(data[key]) for key in ("health", "webhook")):
        raise ValueError("Use absolute local route paths without parameters or query strings")
    if data["health"] == data["webhook"]:
        raise ValueError("Health and webhook paths must be different")
    return Config(**data)


def load(root: Path) -> Config:
    path = root / CONFIG_NAME
    if path.is_symlink() or not path.is_file():
        raise ValueError("Run faultline init to create a local faultline.yaml")
    with path.open("rb") as handle:
        raw = handle.read(8193)
    if len(raw) > 8192:
        raise ValueError("Integration configuration exceeds 8 KiB")
    try:
        return validate(json.loads(raw))
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        raise ValueError("faultline.yaml uses the JSON-compatible YAML subset") from None


def initialize(root: Path, args: Any) -> dict[str, Any]:
    hints = scan(root)
    if not args.yes:
        print(json.dumps({"detected_hints": hints}, indent=2))

    def value(name: str, label: str, default: str) -> str:
        supplied = getattr(args, name)
        if supplied:
            return str(supplied)
        if args.yes:
            return default
        return input(f"{label} [{default}]: ").strip() or default

    config = {
        "framework": value(
            "framework", "Framework", "other" if args.yes else next(iter(hints["frameworks"]), "other")
        ),
        "address": value("address", "Local test app address", "http://127.0.0.1:8000"),
        "health": value("health", "Isolated test health route", "/faultline-health"),
        "webhook": value(
            "webhook",
            "Confirm webhook route",
            "/webhooks/stripe"
            if args.yes
            else next(iter(hints["webhook_candidates"]), "/webhooks/stripe"),
        ),
        "mode": value("mode", "Payment mode (simulation/sandbox)", "simulation"),
        "level": value("level", "State inspection (basic/full Python hooks)", "basic"),
        "authorized_local": args.authorize_local
        or (
            not args.yes
            and input(
                "Authorize payment-success replay to this isolated local instance? [y/N]: "
            ).lower()
            == "y"
        ),
    }
    validate(config)
    paths = (root / CONFIG_NAME, root / ADAPTER_NAME)
    if any(path.exists() or path.is_symlink() for path in paths):
        raise ValueError("Existing integration files were left unchanged")
    for path, content in zip(paths, (json.dumps(config, indent=2) + "\n", TEMPLATE), strict=True):
        with path.open("x", encoding="utf-8") as handle:
            handle.write(content)
    return {
        "created": [CONFIG_NAME, ADAPTER_NAME],
        "integration": config["level"],
        "operations": "Payment success and repeat delivery; additional coverage depends on hooks",
    }


@dataclass
class RequestBudget:
    remaining: int
    used: int = 0


class LocalClient:
    def __init__(self, config: Config, budget: RequestBudget | None = None, limit: int = 16) -> None:
        self.host, self.port = local_target(config.address)
        self.remaining = limit
        self.budget = budget

    def request(
        self, method: str, path: str, body: bytes | None = None, signature: str | None = None
    ) -> tuple[int, dict[str, str], bytes]:
        if (
            not ROUTE.fullmatch(path)
            or self.remaining <= 0
            or (self.budget is not None and self.budget.remaining <= 0)
        ):
            raise ValueError("Local route or request budget rejected")
        self.remaining -= 1
        if self.budget is not None:
            self.budget.remaining -= 1
            self.budget.used += 1
        headers = {"Content-Type": "application/json", "X-Faultline-Test": "1"}
        if signature:
            headers["Stripe-Signature"] = signature
        connection = http.client.HTTPConnection(self.host, self.port, timeout=1)
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            if 300 <= response.status < 400:
                raise ValueError("Local target redirects are disabled")
            data = response.read(8193)
            if len(data) > 8192:
                raise ValueError("Local response exceeded 8 KiB")
            return response.status, {key.lower(): val for key, val in response.getheaders()}, data
        except (OSError, http.client.HTTPException):
            raise ValueError("Local test application did not respond within the request limit") from None
        finally:
            connection.close()

    def get(self, path: str) -> dict[str, object]:
        status, _, body = self.request("GET", path)
        if status != 200:
            raise ValueError("Read-only application probe failed")
        data = json.loads(body)
        if not isinstance(data, dict):
            raise TypeError("Application probe returned an invalid response")
        return data

    def post(self, path: str, payload: dict[str, object]) -> None:
        if not 200 <= self.request("POST", path, json.dumps(payload).encode())[0] < 300:
            raise ValueError("Synthetic fixture setup request failed")


class LocalReadProbe:
    """Expose GET only through the supported probe interface."""

    def __init__(self, client: LocalClient) -> None:
        self.get = client.get


def signature(body: bytes, key: str) -> str:
    stamp = str(int(time.time()))
    digest = hmac.new(key.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={digest}"


def diagnostics(root: Path, config: Config, client: LocalClient | None = None) -> dict[str, Any]:
    import ast

    rows = [
        {"check": "configuration", "status": "PASS"},
        {"check": "operator_authorization", "status": "PASS"},
    ]
    client = client or LocalClient(config)
    discovery_marker = False
    try:
        status, headers, _ = client.request("GET", config.health)
        discovery_marker = headers.get("x-faultline-discovery") == "scoped-reset"
        isolated = status == 200 and headers.get("x-faultline-test-mode") == "isolated"
        rows.append(
            {
                "check": "isolated_local_target",
                "status": "PASS" if isolated else "FAIL",
                "detail": "Health route must return X-Faultline-Test-Mode: isolated",
            }
        )
        if isolated:
            status, headers, _ = client.request("OPTIONS", config.webhook)
            allowed = "POST" in {verb.strip() for verb in headers.get("allow", "").split(",")}
            rows.append(
                {
                    "check": "webhook_route",
                    "status": "PASS" if allowed else "FAIL" if status == 404 else "SKIPPED",
                    "detail": "Checked with OPTIONS; no webhook was delivered",
                }
            )
    except ValueError as exc:
        rows.append({"check": "connection", "status": "FAIL", "detail": str(exc)})
    key = os.environ.get("FAULTLINE_TEST_WEBHOOK_SECRET", "")
    rows.append(
        {
            "check": "test_signing_secret",
            "status": "PASS" if re.fullmatch(r"whsec_[A-Za-z0-9_]{12,}", key) else "FAIL",
            "detail": "Set FAULTLINE_TEST_WEBHOOK_SECRET to the isolated app's test signing secret",
        }
    )
    if config.mode == "sandbox":
        stripe_key = os.environ.get("STRIPE_SECRET_KEY", "")
        installed = importlib.util.find_spec("stripe") is not None
        enabled = os.environ.get("FAULTLINE_ENABLE_SANDBOX") == "1"
        rows.append(
            {
                "check": "sandbox_configuration",
                "status": "PASS"
                if installed and enabled and re.fullmatch(r"(sk|rk)_test_[A-Za-z0-9_]+", stripe_key)
                else "FAIL",
                "detail": "Requires sandbox extra, explicit opt-in, and a test key; no Stripe API call made",
            }
        )
    hooks = []
    declared_ops: list[str] = []
    declaration_valid = True
    if config.level == "full":
        path = root / ADAPTER_NAME
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
                raise ValueError
            tree = ast.parse(path.read_bytes())
            for node in tree.body:
                if isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == "DISCOVERY_OPERATIONS"
                    for target in node.targets
                ):
                    value = ast.literal_eval(node.value)
                    if (
                        isinstance(value, (tuple, list))
                        and all(isinstance(item, str) and item in DISCOVERY_OPERATIONS for item in value)
                        and len(set(value)) == len(value)
                    ):
                        declared_ops = list(value)
                    else:
                        declaration_valid = False
                if (
                    isinstance(node, ast.FunctionDef)
                    and node.name in HOOKS
                    and len(node.args.args) == 2
                    and not (node.args.posonlyargs or node.args.kwonlyargs or node.args.vararg)
                ):
                    hooks.append(node.name)
            rows.append(
                {
                    "check": "adapter_shape",
                    "status": "PASS" if REQUIRED_SETUP.issubset(hooks) else "FAIL",
                    "detail": "Static check only; hook results are validated during test",
                }
            )
        except (OSError, ValueError, SyntaxError, RecursionError):
            rows.append(
                {"check": "adapter_shape", "status": "FAIL", "detail": "Use a local Python adapter file"}
            )
    supported = ["webhook_acceptance", "repeat_webhook_acceptance"]
    supported.extend(name for name in HOOKS if name.startswith("read_") and name in hooks)
    return {
        "framework": config.framework,
        "address": config.address,
        "webhook": config.webhook,
        "level": config.level,
        "mode": config.mode,
        "checks": rows,
        "supported": supported,
        "missing_hooks": [name for name in HOOKS if name not in hooks],
        "discovery": {
            "scoped_reset": discovery_marker,
            "declared_operations": declared_ops,
            "declaration_valid": declaration_valid,
            "reset_hooks": all(name in hooks for name in ("reset", "reset_verified")),
        },
    }


def tested(root: Path, config: Config, event_id: str | None = None) -> dict[str, Any]:
    connection = diagnostics(root, config)
    rows: list[dict[str, Any]] = []
    run: dict[str, Any] = {
        "id": uuid4().hex,
        "connection": connection,
        "results": rows,
        "sandbox_status": "not_run",
    }
    if any(row["status"] == "FAIL" for row in connection["checks"]):
        rows.append({"check": "connection", "status": "inconclusive"})
        return run
    adapter = None
    if config.level == "full":
        spec = importlib.util.spec_from_file_location("_faultline_adapter", root / ADAPTER_NAME)
        if not spec or not spec.loader:
            raise ValueError("Unable to load the trusted adapter")
        adapter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(adapter)
    client = LocalClient(config)
    provider = LocalProvider()
    payment = provider.confirm(provider.create(4999, "usd", run["id"]).id)
    order = TestOrder(run["id"], payment.id)
    event: Any = {
        "id": "evt_faultline_" + run["id"],
        "type": "payment_intent.succeeded",
        "livemode": False,
        "data": {
            "object": {
                "id": "pi_" + order.id,
                "amount_received": order.amount,
                "currency": order.currency,
                "status": payment.status,
                "livemode": False,
                "metadata": {"faultline_order": order.id},
            }
        },
    }
    order = TestOrder(order.id, event["data"]["object"]["id"])
    if config.mode == "sandbox":
        if not event_id or not re.fullmatch(r"evt_[A-Za-z0-9_]+", event_id):
            rows.append(
                {
                    "check": "sandbox_event",
                    "status": "inconclusive",
                    "detail": "Supply an explicitly authorized test event ID",
                }
            )
            return run
        from .stripe_sandbox import StripeSandbox, sandbox_object

        stripe = StripeSandbox(os.environ["STRIPE_SECRET_KEY"], limit=1)
        event = stripe.event(event_id)
        sandbox_object(event["data"]["object"])
        if event["id"] != event_id or event["type"] != "payment_intent.succeeded":
            raise ValueError("A sandbox payment_intent.succeeded event is required")
        run["sandbox_status"] = "stripe_event_retrieved_locally_resigned"
    if adapter:
        for hook in ("reset", "create_order", "start_payment"):
            function = getattr(adapter, hook, None)
            if function:
                function(client, order)
    body = json.dumps(event, separators=(",", ":")).encode()
    key = os.environ["FAULTLINE_TEST_WEBHOOK_SECRET"]
    for check in ("webhook_acceptance", "repeat_webhook_acceptance"):
        status, _, _ = client.request("POST", config.webhook, body, signature(body, key))
        rows.append(
            {"check": check, "status": "pass" if 200 <= status < 300 else "fail", "http_status": status}
        )
        expected: dict[str, object] = {
            "read_payment": PaymentState(order.payment_id, order.amount, order.currency, payment.status),
            "read_order": "paid",
            "read_fulfillments": 1,
            "read_refunds": 0,
        }
        for hook, value in expected.items():
            probe = getattr(adapter, hook, None)
            if not probe:
                result = "unsupported"
            elif not 200 <= status < 300:
                result = "inconclusive"
            else:
                actual = probe(LocalReadProbe(client), order)
                result = "pass" if type(actual) is type(value) and actual == value else "fail"
            row: dict[str, Any] = {"check": hook, "stage": check, "status": result}
            if result == "fail":
                # Report only bounded, non-identifying observations, never raw adapter values.
                if hook == "read_payment":
                    row.update(expected=True, observed=False)
                elif hook == "read_order":
                    observed: int | str = (
                        actual
                        if type(actual) is str
                        and actual in {"paid", "pending", "awaiting_event", "failed"}
                        else "other status"
                    )
                    row.update(expected=value, observed=observed)
                else:
                    observed = (
                        actual if type(actual) is int and 0 <= actual <= 1000000 else "invalid count"
                    )
                    row.update(expected=value, observed=observed)
            rows.append(row)
    rows.extend(
        {"check": name, "status": "unsupported"}
        for name in ("recovery", "refund_execution", "concurrent_delivery")
    )
    return run


def run_project(
    root: Path, action: str, event_id: str | None = None, discovery_options: dict[str, Any] | None = None
) -> dict[str, Any]:
    # A separate process bounds a blocking socket or trusted adapter call.
    args = [sys.executable, "-m", "faultline.integration", action, str(root)]
    if action == "discover":
        args.append(json.dumps(discovery_options or {}))
    if event_id:
        if not re.fullmatch(r"evt_[A-Za-z0-9_]+", event_id):
            raise ValueError("Invalid Stripe event identifier")
        args.append(event_id)
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=25, check=False)
        if result.returncode:
            raise ValueError("Integration worker could not complete")
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict):
            raise TypeError("Invalid integration worker response")
    except (subprocess.TimeoutExpired, OSError, ValueError, TypeError):
        return {
            "results": [
                {
                    "check": "worker",
                    "status": "inconclusive",
                    "detail": "The local worker failed or exceeded 25 seconds",
                }
            ]
        }
    if action in {"test", "discover"} and "id" in payload:
        rows = payload.get("results", [])
        payload["summary"] = {
            status: sum(row["status"] == status for row in rows)
            for status in (
                ("pass", "fail", "unsupported", "inconclusive", "pending")
                if action == "discover"
                else ("pass", "fail", "unsupported", "inconclusive")
            )
        }
        directory = root / ".faultline"
        directory.mkdir(exist_ok=True, mode=0o700)
        if directory.is_symlink():
            raise ValueError("Integration output directory cannot be a symlink")
        filename = (
            directory / f"{'discovery' if action == 'discover' else 'integration'}-{payload['id']}.json"
        )
        fd = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        payload["report"] = filename.relative_to(root).as_posix()
        with os.fdopen(fd, "w") as handle:
            json.dump(payload, handle, indent=2)
    return payload


@contextmanager
def discovery_lock(root: Path) -> Iterator[None]:
    """Serialize connected discovery for a single trusted project across CLI workers."""
    import fcntl

    directory = root / ".faultline"
    directory.mkdir(exist_ok=True, mode=0o700)
    if directory.is_symlink():
        raise ValueError("Integration output directory cannot be a symlink")
    fd = os.open(directory / "discovery.lock", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def worker() -> None:
    action, project, *rest = sys.argv[1:]
    root = Path(project).resolve()
    try:
        config = load(root)
    except ValueError as error:
        print(
            json.dumps({"checks": [{"check": "configuration", "status": "FAIL", "detail": str(error)}]})
        )
        return
    # Do not expose hook output or upstream exception text in CLI/API results.
    try:
        with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
            sys.path.insert(0, str(root))
            if action == "discover":
                from .connected import discover

                with discovery_lock(root):
                    result = discover(root, config, json.loads(rest[0]))
            else:
                result = (
                    diagnostics(root, config)
                    if action == "doctor"
                    else tested(root, config, rest[0] if rest else None)
                )
    except Exception:  # noqa: BLE001 - extension boundary; never expose arbitrary hook errors.
        result = {
            "id": uuid4().hex,
            "sandbox_status": "not_run" if action == "discover" else "inconclusive",
            "results": [
                {
                    "check": "execution",
                    "status": "inconclusive",
                    "detail": "A local request, adapter hook, or provider check could not complete",
                }
            ],
        }
    print(json.dumps(result))


if __name__ == "__main__":
    worker()
