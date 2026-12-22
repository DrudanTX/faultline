"""Disposable Stripe-style test application. Use only on loopback."""

import hmac
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

app = FastAPI(docs_url=None, redoc_url=None)
if os.environ.get("FAULTLINE_REFERENCE_ISOLATED") != "1":
    raise RuntimeError("Explicitly enable the isolated reference fixture")
key = os.environ["FAULTLINE_TEST_WEBHOOK_SECRET"]
directory = TemporaryDirectory(prefix="faultline-reference-")
database = Path(directory.name) / "orders.sqlite3"
with closing(sqlite3.connect(database)) as db, db:
    db.executescript("""
      CREATE TABLE orders (id TEXT PRIMARY KEY, payment_id TEXT NOT NULL, amount INTEGER NOT NULL,
        currency TEXT NOT NULL, status TEXT NOT NULL, fulfillment INTEGER NOT NULL, refunds INTEGER NOT NULL);
      CREATE TABLE events (id TEXT PRIMARY KEY);
    """)


class OrderInput(BaseModel):
    id: str
    payment_id: str
    amount: int
    currency: str


@app.get("/faultline-health")
def fixture_health():
    return Response(status_code=200, headers={"X-Faultline-Test-Mode": "isolated"})


@app.post("/test-orders")
def create_order(order: OrderInput):
    with closing(sqlite3.connect(database)) as db, db:
        db.execute(
            "INSERT INTO orders VALUES (?, ?, ?, ?, 'pending', 0, 0)",
            (order.id, order.payment_id, order.amount, order.currency),
        )
    return {"created": True}


@app.post("/test-orders/{order_id}/start-payment")
def start_payment(order_id: str):
    with closing(sqlite3.connect(database)) as db, db:
        cursor = db.execute(
            "UPDATE orders SET status='awaiting_event' WHERE id=? AND status='pending'", (order_id,)
        )
        if cursor.rowcount != 1:
            raise HTTPException(404, "Unknown test order")
    return {"started": True}


@app.get("/test-orders/{order_id}")
def read_order(order_id: str):
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Unknown test order")
        return dict(row)


@app.post("/webhooks/stripe")
async def stripe_webhook(request: Request):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 8192:
            raise HTTPException(413, "Test event too large")
    try:
        fields = dict(pair.split("=", 1) for pair in request.headers["Stripe-Signature"].split(","))
        timestamp = fields["t"]
        if abs(time.time() - int(timestamp)) > 30:
            raise ValueError
        # Same Stripe-style HMAC envelope, using a disposable test signing key.
        import hashlib

        digest = hmac.new(key.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(fields["v1"], digest):
            raise ValueError
        event = json.loads(raw)
        intent = event["data"]["object"]
        if not (
            event["livemode"] is False
            and intent["livemode"] is False
            and event["type"] == "payment_intent.succeeded"
        ):
            raise ValueError
        order_id = intent["metadata"]["faultline_order"]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "Invalid test event") from None
    with closing(sqlite3.connect(database)) as db, db:
        row = db.execute(
            "SELECT payment_id, amount, currency, status FROM orders WHERE id=?", (order_id,)
        ).fetchone()
        if not row:
            return {"accepted": True}  # Basic checks observe acknowledgement only.
        if row[:3] != (intent["id"], intent["amount_received"], intent["currency"]):
            raise HTTPException(400, "Synthetic payment did not match its order")
        inserted = db.execute("INSERT OR IGNORE INTO events VALUES (?)", (event["id"],)).rowcount
        if inserted:
            db.execute(
                "UPDATE orders SET status='paid', fulfillment=1 WHERE id=? AND status='awaiting_event'",
                (order_id,),
            )
    return {"accepted": True}
