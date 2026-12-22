import hashlib
import hmac
import json
import os
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from faultline.artifacts import Store
from faultline.stripe_sandbox import StripeSandbox, _save, ingest, verify, verify_retry

SIGNING_SECRET = "whsec_fixture"


def signed_event(run_id, *, live=False, payment="pi_fixture", event_id="evt_fixture"):
    timestamp = int(time.time())
    body = json.dumps(
        {
            "object": "event",
            "id": event_id,
            "livemode": live,
            "type": "payment_intent.succeeded",
            "created": timestamp,
            "data": {
                "object": {
                    "object": "payment_intent",
                    "id": payment,
                    "livemode": live,
                    "metadata": {"faultline_run": run_id},
                }
            },
        }
    ).encode()
    digest = hmac.new(
        SIGNING_SECRET.encode(), str(timestamp).encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    return body, f"t={timestamp},v1={digest}"


def test_local_signatures_and_controlled_delivery(tmp_path):
    store = Store(tmp_path / "runs.db")
    _save(
        store,
        {
            "id": "sandbox_1",
            "payment_id": "pi_fixture",
            "status": "awaiting_authenticated_event",
            "charge_id": "ch_fixture",
            "target": "vulnerable",
            "expected_amount": 4999,
            "captured": 4999,
            "currency": "usd",
            "invariant": "event_idempotency",
        },
    )
    assert verify(store, None, "sandbox_1")["status"] == "awaiting_authenticated_event"
    body, signature = signed_event("sandbox_1")
    with pytest.raises(ValueError, match="Invalid sandbox webhook"):
        ingest(store, body + b" ", signature, SIGNING_SECRET)
    with pytest.raises(ValueError, match="Invalid sandbox webhook"):
        ingest(store, *signed_event("sandbox_1", live=True), SIGNING_SECRET)
    assert not ingest(store, *signed_event("sandbox_1", payment="pi_other"), SIGNING_SECRET)
    assert ingest(store, body, signature, SIGNING_SECRET)
    assert ingest(store, body, signature, SIGNING_SECRET)
    with store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM sandbox_events").fetchone()[0] == 1
    outcome = verify(store, None, "sandbox_1")
    assert outcome["fulfillment_count"] == 2
    assert all(delivery["event_id"] == "evt_fixture" for delivery in outcome["deliveries"])
    assert len({delivery["id"] for delivery in outcome["deliveries"]}) == 2


def test_sdk_configuration_live_mode_and_budget_guards():
    with pytest.raises(ValueError, match="sandbox"):
        StripeSandbox("sk_" + "live_fixture")
    adapter = StripeSandbox("sk_test_fixture", limit=1)
    assert adapter.version
    with pytest.raises(ValueError, match="livemode"):
        adapter._request(lambda: {"livemode": True})
    with pytest.raises(ValueError, match="budget"):
        adapter._request(lambda: {"livemode": False})


@pytest.mark.sandbox
def test_real_sandbox_payment_capture_refund_and_idempotency():
    key = os.environ.get("STRIPE_SECRET_KEY")
    if os.environ.get("FAULTLINE_ENABLE_SANDBOX") != "1" or not key:
        pytest.skip("Dedicated Stripe sandbox and explicit opt-in are required")
    provider = StripeSandbox(key, limit=12)
    run_id = uuid4().hex
    intent = provider.create(4999, run_id)
    assert provider.create(4999, run_id)["id"] == intent["id"]
    provider.confirm(intent["id"], run_id)
    intent = provider.retrieve(intent["id"])
    assert intent["status"] == "succeeded"
    assert provider.charge(intent["latest_charge"])["amount_captured"] == 4999
    refund = provider.refund(intent["id"], f"{run_id}/refund", 1200)
    assert provider.retrieve_refund(refund["id"])["amount"] == 1200


def test_retry_workflow_deduplicates_on_stable_keys_and_reads_charges(tmp_path):
    # Mock the SDK boundary. No Stripe objects are created by this test.
    store = Store(tmp_path / "runs.db")
    adapter = StripeSandbox("sk_test_fixture", limit=14)
    intents = {}
    creation_keys = {}
    confirmation_keys = {}
    charges = {}

    def create(*, params, options):
        key = options["idempotency_key"]
        if key not in creation_keys:
            payment_id = f"pi_fixture_{len(intents)}"
            intents[payment_id] = {**params, "id": payment_id, "livemode": False}
            creation_keys[key] = payment_id
        return intents[creation_keys[key]]

    def confirm(payment_id, *, params, options):
        assert params == {"payment_method": "pm_card_visa"}
        key = options["idempotency_key"]
        if key not in confirmation_keys:
            charge_id = f"ch_fixture_{len(charges)}"
            intent = intents[payment_id]
            charges[charge_id] = {
                "id": charge_id,
                "payment_intent": payment_id,
                "paid": True,
                "captured": True,
                "amount_captured": intent["amount"],
                "currency": intent["currency"],
                "livemode": False,
            }
            intent.update(latest_charge=charge_id, status="succeeded", amount_received=intent["amount"])
            confirmation_keys[key] = payment_id
        assert confirmation_keys[key] == payment_id
        return intents[payment_id]

    adapter.client = SimpleNamespace(
        v1=SimpleNamespace(
            payment_intents=SimpleNamespace(
                create=create, confirm=confirm, retrieve=intents.__getitem__
            ),
            charges=SimpleNamespace(retrieve=charges.__getitem__),
        )
    )
    result = verify_retry(store, adapter, "fixture-failure", 4999)
    assert result["status"] == "sandbox_verified"
    assert result["requests_used"] == 14
    assert [case["capture_count"] for case in result["cases"].values()] == [2, 1]
    assert len(creation_keys) == len(confirmation_keys) == len(charges) == 3
    for payment_id in result["payment_ids"]:
        assert ingest(
            store,
            *signed_event(result["id"], payment=payment_id, event_id="evt_" + payment_id),
            SIGNING_SECRET,
        )
    saved = store.latest_sandbox_result("fixture-failure")
    assert saved["cases"]["resilient"]["invariant"]["status"] == "pass"
    assert len(saved["authenticated_events"]) == 3
