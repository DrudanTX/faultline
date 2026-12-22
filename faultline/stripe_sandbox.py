"""Explicit opt-in Stripe sandbox calls and authenticated event ingestion."""

import json
import os
import re
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import stripe

from .artifacts import Store, redact
from .invariants import evaluate
from .merchant import Merchant
from .provider import Event, Payment

RETRY_ACTIONS = ["order", "timeout_after", "charge"]
RETRY_REQUESTS = 14


def timestamp() -> str:
    return datetime.now(UTC).isoformat()


def sandbox_object(value: Any) -> Any:
    if not isinstance(value, dict) or value.get("livemode") is not False:
        raise ValueError("Expected a Stripe object marked livemode=false")
    return value


class StripeSandbox:
    def __init__(self, secret: str, limit: int = 12, version: str | None = None) -> None:
        if not re.fullmatch(r"(?:sk|rk)_test_[A-Za-z0-9_]+", secret):
            raise ValueError("Stripe requires a sandbox secret or restricted test key")
        if not 1 <= limit <= 25:
            raise ValueError("Sandbox request budget must be 1–25")
        self.remaining = limit
        self.version = version or stripe.api_version
        stripe.enable_telemetry = False
        self.client = stripe.StripeClient(
            secret,
            stripe_version=self.version,
            max_network_retries=0,
            http_client=stripe.RequestsClient(timeout=8),
        )

    def _request(self, method: Any, *args: Any, check_mode: bool = True, **kwargs: Any) -> Any:
        if not self.remaining:
            raise ValueError("Stripe sandbox request budget exhausted")
        self.remaining -= 1
        # SDK exceptions can embed response payloads; never persist or display them.
        try:
            value = method(*args, **kwargs)
        except stripe.StripeError as error:
            raise ValueError(f"Stripe sandbox request failed ({type(error).__name__})") from None
        if isinstance(value, stripe.StripeObject):
            value = value.to_dict()
        if not isinstance(value, dict):
            raise TypeError("Unexpected Stripe SDK response")
        return sandbox_object(value) if check_mode or "livemode" in value else value

    def create(
        self, amount: int, run_id: str, *, operation: str = "create", order: str = "order-1"
    ) -> Any:
        if type(amount) is not int or not 50 <= amount <= 99999999:
            raise ValueError("Sandbox test amount must be between 50 and 99999999 USD minor units")
        return self._request(
            self.client.v1.payment_intents.create,
            params={
                "amount": amount,
                "currency": "usd",
                "payment_method_types": ["card"],
                "metadata": {"faultline_run": run_id, "faultline_order": order},
            },
            options={"idempotency_key": f"{run_id}/{operation}"},
        )

    def confirm(self, payment_id: str, run_id: str, *, operation: str = "confirm") -> Any:
        return self._request(
            self.client.v1.payment_intents.confirm,
            payment_id,
            params={"payment_method": "pm_card_visa"},
            options={"idempotency_key": f"{run_id}/{operation}"},
        )

    def retrieve(self, payment_id: str) -> Any:
        return self._request(self.client.v1.payment_intents.retrieve, payment_id)

    def charge(self, charge_id: str) -> Any:
        return self._request(self.client.v1.charges.retrieve, charge_id)

    def refund(self, payment_id: str, key: str, amount: int | None = None) -> Any:
        params: dict[str, Any] = {"payment_intent": payment_id}
        if amount is not None:
            if type(amount) is not int or amount < 1:
                raise ValueError("Refund amount must be positive integer minor units")
            params["amount"] = amount
        # Refund objects lack a livemode field in API v1. Validate the intent first.
        self.retrieve(payment_id)
        return self._request(
            self.client.v1.refunds.create,
            params=params,
            options={"idempotency_key": key},
            check_mode=False,
        )

    def retrieve_refund(self, refund_id: str) -> Any:
        refund = self._request(self.client.v1.refunds.retrieve, refund_id, check_mode=False)
        self.retrieve(refund["payment_intent"])
        return refund

    def event(self, event_id: str) -> Any:
        return self._request(self.client.v1.events.retrieve, event_id)


def ingest(store: Store, raw: bytes, signature: str, secret: str) -> bool:
    if not secret.startswith("whsec_") or len(raw) > 1048576:
        raise ValueError("Invalid webhook configuration or body")
    try:
        event = stripe.Webhook.construct_event(raw, signature, secret, tolerance=300)
        envelope = sandbox_object(event.to_dict())
    except (stripe.SignatureVerificationError, ValueError, KeyError, AttributeError):
        raise ValueError("Invalid sandbox webhook") from None
    if envelope["type"] != "payment_intent.succeeded":
        return False
    intent = sandbox_object(envelope["data"]["object"])
    run_id = intent.get("metadata", {}).get("faultline_run")
    if not isinstance(run_id, str):
        return False
    with store.connection() as db:
        known = db.execute(
            "SELECT payment_id, evidence FROM sandbox_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if not known or (
            known[0] != intent["id"] and intent["id"] not in json.loads(known[1]).get("payment_ids", [])
        ):
            return False
        event = {
            "id": envelope["id"],
            "kind": envelope["type"],
            "payment_id": intent["id"],
            "created": envelope["created"],
            "received_at": timestamp(),
            "source": "stripe_authenticated",
        }
        db.execute(
            "INSERT OR IGNORE INTO sandbox_events VALUES (?, ?, ?)",
            (event["id"], run_id, json.dumps(event)),
        )
    return True


def _save(store: Store, evidence: dict[str, Any]) -> None:
    with store.connection() as db:
        db.execute(
            "INSERT INTO sandbox_runs VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE "
            "SET payment_id=excluded.payment_id, evidence=excluded.evidence",
            (evidence["id"], evidence.get("payment_id"), json.dumps(evidence)),
        )


class RetryProvider:
    """Translate the existing fixture's charge operations to scoped Stripe requests."""

    def __init__(
        self, adapter: StripeSandbox, store: Store, evidence: dict[str, Any], target: str
    ) -> None:
        self.adapter, self.store, self.evidence = adapter, store, evidence
        self.target = target
        self.operations: dict[str, str] = {}
        self.trace: list[dict[str, Any]] = []
        self.records: list[dict[str, Any]] = []
        evidence["cases"][target] = {"trace": self.trace, "provider_records": self.records}

    def log(self, action: str, **record: Any) -> None:
        self.trace.append({"at": timestamp(), "action": action, **record})
        _save(self.store, self.evidence)

    def create(self, amount: int, currency: str, key: str | None) -> Payment:
        if currency != "usd":
            raise ValueError("Stripe retry verification supports USD only")
        operation = key or f"attempt-{len(self.operations) + 1}"
        intent = self.adapter.create(
            amount,
            self.evidence["id"],
            operation=f"{self.target}/{operation}/create",
            order=f"{self.target}/order-1",
        )
        payment_id = intent["id"]
        self.operations[payment_id] = operation
        if payment_id not in self.evidence["payment_ids"]:
            self.evidence["payment_ids"].append(payment_id)
        self.log("stripe_create", payment_id=payment_id, stable_operation_key=key is not None)
        return Payment(payment_id, amount, currency)

    def confirm(self, payment_id: str, decline: bool = False) -> Payment:
        if decline:
            raise ValueError("Decline is outside the sandbox retry scenario")
        operation = f"{self.target}/{self.operations[payment_id]}/confirm"
        intent = self.adapter.confirm(payment_id, self.evidence["id"], operation=operation)
        self.log("stripe_confirm", payment_id=payment_id, status=intent["status"])
        return Payment(payment_id, intent["amount"], intent["currency"], intent["status"])

    def inspect(self) -> list[Payment]:
        payments = []
        for payment_id in self.operations:
            intent = self.adapter.retrieve(payment_id)
            self.log("stripe_retrieve_intent", payment_id=payment_id, status=intent["status"])
            if intent["status"] != "succeeded" or not isinstance(intent.get("latest_charge"), str):
                raise ValueError("Stripe did not report a completed PaymentIntent")
            charge = self.adapter.charge(intent["latest_charge"])
            record = {
                "payment_id": payment_id,
                "charge_id": charge["id"],
                "amount": charge["amount_captured"],
                "currency": charge["currency"],
                "status": intent["status"],
            }
            self.records.append(record)
            self.log("stripe_retrieve_charge", **record)
            if (
                not charge.get("paid")
                or not charge.get("captured")
                or charge.get("payment_intent") != payment_id
                or intent["id"] != payment_id
                or charge["id"] != intent["latest_charge"]
                or intent.get("amount_received") != record["amount"]
                or intent["currency"] != record["currency"]
                or intent.get("metadata", {}).get("faultline_run") != self.evidence["id"]
                or intent.get("metadata", {}).get("faultline_order") != f"{self.target}/order-1"
                or record["amount"] != self.evidence["expected_amount"]
                or record["currency"] != "usd"
            ):
                raise ValueError("Stripe records do not establish the expected sandbox capture")
            payments.append(
                Payment(payment_id, record["amount"], record["currency"], "succeeded", charge["id"])
            )
        if len({p.charge_id for p in payments}) != len(payments):
            raise ValueError("Stripe records did not identify distinct charges for distinct intents")
        return payments


def verify_retry(store: Store, adapter: StripeSandbox, finding_id: str, amount: int) -> dict[str, Any]:
    evidence: dict[str, Any] = {
        "id": uuid4().hex,
        "failure_id": finding_id,
        "expected_amount": amount,
        "api_version": adapter.version,
        "invariant": "no_duplicate_payment",
        "status": "inconclusive",
        "provider": "stripe_sandbox",
        "actions": RETRY_ACTIONS,
        "cases": {},
        "payment_ids": [],
        "requests_used": 0,
    }
    start = adapter.remaining
    _save(store, evidence)
    try:
        for target in ("vulnerable", "resilient"):
            merchant = Merchant(target == "resilient", amount, order=True)
            provider = RetryProvider(adapter, store, evidence, target)
            provider.log("order_created")
            merchant.charge(provider, decline=False, lost_response=True)
            provider.log("response_suppressed_at_merchant_boundary")
            merchant.charge(provider, decline=False, lost_response=False)
            payments = provider.inspect()
            outcome = next(
                row
                for row in evaluate(merchant, payments, [], False)
                if row.id == "no_duplicate_payment"
            )
            case = evidence["cases"][target]
            case.update(capture_count=len(payments), invariant=asdict(outcome))
            provider.log("independent_capture_check", capture_count=len(payments), status=outcome.status)
        evidence["status"] = (
            "sandbox_verified"
            if (
                evidence["cases"]["vulnerable"]["capture_count"],
                evidence["cases"]["resilient"]["capture_count"],
            )
            == (2, 1)
            else "not_reproduced_in_sandbox"
        )
    except (ValueError, TypeError, KeyError) as error:
        evidence["reason"] = (
            redact(str(error)) if not isinstance(error, KeyError) else "Incomplete Stripe response"
        )
    evidence["requests_used"] = start - adapter.remaining
    _save(store, evidence)
    return evidence


def verify(store: Store, finding_id: str | None, run_id: str | None) -> dict[str, Any]:
    if bool(finding_id) == bool(run_id):
        raise ValueError("Provide one failure ID or --run-id")
    if run_id:
        evidence = store.get("sandbox_runs", run_id)
        if evidence.get("invariant") == "no_duplicate_payment":
            return store.sandbox_result(run_id)
        if evidence["status"] != "awaiting_authenticated_event":
            return evidence
        with store.connection() as db:
            row = db.execute(
                "SELECT event FROM sandbox_events WHERE run_id = ? ORDER BY rowid LIMIT 1", (run_id,)
            ).fetchone()
        if not row:
            return evidence
        event = json.loads(row[0])
        target = evidence["target"]
        merchant = Merchant(target == "resilient", evidence["expected_amount"], order=True)
        payment = Payment(
            evidence["payment_id"],
            evidence["captured"],
            evidence["currency"],
            "succeeded",
            evidence["charge_id"],
        )
        delivered = Event(event["id"], "payment.succeeded", payment.id, payment.amount)
        deliveries = []
        for index in range(2):
            delivery_id = f"delivery-{index + 1}"
            delivery_at = timestamp()
            merchant.deliver(delivered, delivery_id)
            deliveries.append(
                {
                    "id": delivery_id,
                    "event_id": event["id"],
                    "delivered_at": delivery_at,
                    "processed_at": timestamp(),
                    "source": "controlled_internal_replay",
                }
            )
        outcomes = evaluate(merchant, [payment], [], True)
        reproduced = any(
            o.id == evidence["invariant"] and o.status == "fail" and o.observed == 2 for o in outcomes
        )
        evidence.update(
            status="sandbox_verified" if reproduced else "not_reproduced_in_sandbox",
            event=event,
            deliveries=deliveries,
            fulfillment_count=len(merchant.fulfilled),
        )
        _save(store, evidence)
        return evidence
    assert finding_id is not None
    finding = store.get("failures", finding_id)
    case = finding["minimized"]
    retry = finding["invariant"] == "no_duplicate_payment" and case["actions"] == RETRY_ACTIONS
    if not retry and (
        case["actions"] != ["order", "charge", "deliver", "duplicate"]
        or finding["invariant"]
        not in {
            "exactly_once_fulfillment",
            "event_idempotency",
        }
    ):
        return {
            "status": "unsupported",
            "reason": "Choose a duplicate-delivery or timeout-after-capture/charge counterexample",
        }
    secret = os.environ.get("STRIPE_SECRET_KEY", "")
    signing_secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
    if (
        os.environ.get("FAULTLINE_ENABLE_SANDBOX") != "1"
        or not secret
        or not signing_secret.startswith("whsec_")
    ):
        return {
            "status": "blocked",
            "reason": "Explicit sandbox opt-in, test key and webhook signing secret required",
        }
    budget = int(os.environ.get("FAULTLINE_SANDBOX_REQUEST_BUDGET", str(RETRY_REQUESTS)))
    if retry and not RETRY_REQUESTS <= budget <= 25:
        raise ValueError(
            "Duplicate-payment verification requires a budget of at least 14 and at most 25"
        )
    adapter = StripeSandbox(
        secret,
        RETRY_REQUESTS if retry else budget,
        os.environ.get("STRIPE_API_VERSION"),
    )
    if retry:
        return verify_retry(store, adapter, finding_id, case["amount"])
    evidence = {
        "id": uuid4().hex,
        "failure_id": finding_id,
        "target": case["target"],
        "expected_amount": case["amount"],
        "api_version": adapter.version,
        "invariant": finding["invariant"],
        "status": "inconclusive",
    }
    _save(store, evidence)
    try:
        created = adapter.create(case["amount"], evidence["id"])
        evidence["payment_id"] = created["id"]
        _save(store, evidence)
        adapter.confirm(created["id"], evidence["id"])
        payment_intent = adapter.retrieve(created["id"])
        if payment_intent["status"] != "succeeded" or not isinstance(
            payment_intent["latest_charge"], str
        ):
            raise ValueError("PaymentIntent has no completed charge")
        charge = adapter.charge(payment_intent["latest_charge"])
        if (
            not charge.get("paid")
            or not charge.get("captured")
            or charge.get("payment_intent") != created["id"]
        ):
            raise ValueError("Charge did not confirm capture for the expected PaymentIntent")
        evidence.update(
            status="awaiting_authenticated_event",
            charge_id=charge["id"],
            captured=charge["amount_captured"],
            currency=charge["currency"],
        )
    except (ValueError, TypeError) as error:
        evidence["reason"] = redact(str(error))
    _save(store, evidence)
    return evidence
