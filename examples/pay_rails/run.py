"""Opt-in integration test against Pay's pinned Rails dummy app and Stripe."""

import argparse
import json
import os
import re
import secrets
import sqlite3
import subprocess
from collections.abc import Mapping
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from typing import Any
from uuid import uuid4

import stripe as stripe_sdk

from faultline.external import ChargeRecord, Delivery, PaymentApplication, compare_charges
from faultline.stripe_sandbox import StripeSandbox, sandbox_object

REVISION = "540d8d834c3ec26feaa45b82591e385811a175db"
HERE = Path(__file__).resolve().parent


def verify_checkout(checkout: Path) -> str:
    git = ["git", "-C", str(checkout)]
    try:
        revision = subprocess.check_output(
            [*git, "rev-parse", "HEAD"], text=True, timeout=5, stderr=subprocess.DEVNULL
        ).strip()
        status = subprocess.check_output(
            [*git, "status", "--porcelain", "--untracked-files=all"],
            timeout=5,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Expected a readable local Pay checkout") from None
    if revision != REVISION or status:
        raise ValueError("Expected a clean checkout at the pinned Pay revision")
    return revision


class PayApplication:
    def __init__(self, checkout: Path, database: Path, key: str, run_id: str) -> None:
        self.database, self.run_id = database, run_id
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("STRIPE_")}
        self.env.update(
            FAULTLINE_PAY_CHECKOUT=str(checkout.resolve()),
            BUNDLE_GEMFILE=str(HERE / "Gemfile"),
            RAILS_ENV="test",
            DATABASE_URL=f"sqlite3:{database}",
            STRIPE_PRIVATE_KEY=key,
            STRIPE_SIGNING_SECRET="whsec_" + secrets.token_hex(32),
            STRIPE_WEBHOOK_RECEIVE_TEST_EVENTS="true",
            FAULTLINE_PAY_STRIPE_API_VERSION=stripe_sdk.api_version,
        )
        self.customer_row: int | None = None
        self.requests = 0

    def _command(self, action: str, **params: Any) -> dict[str, Any]:
        try:
            result = subprocess.run(
                ["bundle", "exec", "ruby", str(HERE / "harness.rb")],
                cwd=self.env["FAULTLINE_PAY_CHECKOUT"],
                input=json.dumps({"action": action, "run_id": self.run_id, **params}),
                capture_output=True,
                text=True,
                env=self.env,
                timeout=35,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ValueError(f"Pay harness {action} unavailable ({type(error).__name__})") from None
        if result.returncode:
            reason = re.search(r"Pay harness failed \((\w+(?:::\w+)*)\)", result.stderr)
            attempts = re.search(r"Pay Stripe attempts: (\d+)", result.stderr)
            if attempts:
                self.requests += int(attempts[1])
            if os.environ.get("FAULTLINE_PAY_DIAGNOSTICS") == "1" and reason:
                print(reason[0])
            raise ValueError(f"Pay harness {action} failed" + (f" ({reason[1]})" if reason else ""))
        response = json.loads(result.stdout.splitlines()[-1])
        self.requests += response["stripe_requests"]
        return response

    def setup(self, customer_id: str) -> None:
        self.customer_row = self._command("setup", customer=customer_id)["customer_row_id"]

    def charge(self) -> str:
        return str(self._command("charge", customer_row_id=self.customer_row)["payment_id"])

    def observe(self) -> list[ChargeRecord]:
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            rows = db.execute(
                "SELECT processor_id, amount, currency, json_extract(\"object\", '$.status') "
                "FROM pay_charges WHERE customer_id = ? ORDER BY id",
                (self.customer_row,),
            )
            return [
                ChargeRecord(charge_id, amount, currency or "", status or "")
                for charge_id, amount, currency, status in rows
            ]

    def deliver_and_settle(self, event: Mapping[str, object]) -> Delivery:
        return Delivery(**self._command("deliver", event=event))


def verify(app: PaymentApplication, stripe: StripeSandbox, run: dict[str, Any]) -> None:
    payment_id = app.charge()
    intent = stripe.retrieve(payment_id)
    charge = stripe.charge(intent["latest_charge"])
    expected = ChargeRecord(
        charge["id"], charge["amount_captured"], charge["currency"], charge["status"]
    )
    if (
        intent["id"] != payment_id
        or intent["status"] != "succeeded"
        or intent["amount_received"] != expected.amount
        or intent["currency"] != expected.currency
        or charge["payment_intent"] != payment_id
        or not charge.get("captured")
        or not charge.get("paid")
        or (expected.amount, expected.currency, expected.status) != (4999, "usd", "succeeded")
        or intent["metadata"].get("faultline_pay_run") != run["id"]
        or intent["customer"] != run["customer_id"]
    ):
        raise ValueError("Stripe did not establish the expected sandbox capture")
    run["provider"] = {"payment_id": payment_id, "livemode": False, **asdict(expected)}

    def check(stage: str, **context: Any) -> None:
        observed = app.observe()
        checks = compare_charges(observed, expected)
        run["checks"].append(
            {
                "stage": stage,
                "records": [asdict(row) for row in observed],
                "invariants": checks,
                **context,
            }
        )

    check("after_pay_charge")
    event = None
    for _ in range(3):
        batch = stripe._request(
            stripe.client.v1.events.list,
            params={
                "type": "payment_intent.succeeded",
                "created": {"gte": intent["created"]},
                "limit": 20,
            },
            check_mode=False,
        )
        event = next((row for row in batch["data"] if row["data"]["object"]["id"] == payment_id), None)
        if event:
            break
        sleep(1)
    if not event:
        raise ValueError("Matching Stripe event did not appear within the read budget")
    sandbox_object(event)
    sandbox_object(event["data"]["object"])
    run["stripe_event"] = {
        "id": event["id"],
        "type": event["type"],
        "source": "stripe_api",
        "delivery": "local_rails_test_signature",
    }
    for name in ("first_notification", "repeated_notification"):
        delivery = app.deliver_and_settle(event)
        if delivery.http_status != 200 or delivery.jobs_pending or delivery.jobs_completed != 1:
            raise ValueError("Pay did not acknowledge and settle exactly one notification job")
        check(name, **asdict(delivery))
    run["status"] = "pass" if all(all(row["invariants"].values()) for row in run["checks"]) else "fail"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument(
        "--preflight",
        action="store_true",
        help="Boot Pay and check a fresh database without network calls",
    )
    args = parser.parse_args()
    try:
        revision = verify_checkout(args.checkout)
    except ValueError as error:
        parser.error(str(error))
    key = os.environ.get("STRIPE_SECRET_KEY", "")
    if not args.preflight and (
        os.environ.get("FAULTLINE_ENABLE_SANDBOX") != "1"
        or not re.fullmatch(r"(sk|rk)_test_[A-Za-z0-9_]{12,}", key)
    ):
        parser.error("Explicit sandbox opt-in and a test-mode key are required")
    run: dict[str, Any] = {
        "id": uuid4().hex,
        "pay_revision": revision,
        "status": "inconclusive",
        "checks": [],
        "unsupported": ["fulfillment", "refunds", "concurrent_delivery", "timeout_after_capture"],
    }
    with TemporaryDirectory(prefix="faultline-pay-") as tmp:
        app = PayApplication(
            args.checkout,
            Path(tmp) / "pay.sqlite3",
            "sk_test_preflight_ok" if args.preflight else key,
            run["id"],
        )
        stripe = None
        try:
            if args.preflight:
                app.setup("cus_preflight_fixture")
                if app.observe() or app.requests:
                    raise ValueError("Preflight expected empty merchant state and no provider calls")
                run["status"] = "pass"
            else:
                stripe = StripeSandbox(key, limit=6)
                customer = stripe._request(
                    stripe.client.v1.customers.create,
                    params={
                        "email": f"faultline-{run['id']}@example.test",
                        "metadata": {"faultline_pay_run": run["id"]},
                    },
                    options={"idempotency_key": f"faultline-pay/{run['id']}/customer"},
                )
                run["customer_id"] = customer["id"]
                app.setup(customer["id"])
                verify(app, stripe, run)
        except (KeyError, TypeError, ValueError, sqlite3.Error) as error:
            run["reason"] = str(error)
        finally:
            run["faultline_stripe_requests"] = 6 - stripe.remaining if stripe else 0
            run["pay_stripe_requests"] = app.requests
    output = json.dumps(run, indent=2) + "\n"
    if args.evidence:
        args.evidence.write_text(output, encoding="utf-8")
    print(output, end="")
    return 0 if run["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
