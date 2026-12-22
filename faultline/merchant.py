"""In-process merchant fixtures for synthetic reliability experiments."""

from dataclasses import dataclass, field
from typing import Protocol

from .provider import Event, Payment


class ChargeProvider(Protocol):
    def create(self, amount: int, currency: str, key: str | None) -> Payment: ...
    def confirm(self, payment_id: str, decline: bool = False) -> Payment: ...


@dataclass
class Merchant:
    resilient: bool
    amount: int
    order: bool = False
    status: str = "pending"
    payment_id: str | None = None
    fulfilled: list[tuple[str, str]] = field(default_factory=list)
    refund_records: list[tuple[str, int]] = field(default_factory=list)
    processed: set[str] = field(default_factory=set)

    def charge(self, provider: ChargeProvider, decline: bool, lost_response: bool) -> None:
        payment = provider.create(self.amount, "usd", "order-1/charge" if self.resilient else None)
        provider.confirm(payment.id, decline)
        if not lost_response:
            self.payment_id = payment.id

    def deliver(self, event: Event, delivery_id: str, interrupted: bool = False) -> None:
        if self.resilient and event.id in self.processed:
            return
        if self.resilient and interrupted:
            return  # In-memory rollback model. No persistence guarantee is implied.
        if event.kind == "payment.succeeded":
            self.status = "paid"
            if not interrupted and (not self.resilient or not self.fulfilled):
                self.fulfilled.append((event.id, delivery_id))
        elif event.kind == "payment.failed":
            if not self.resilient or self.status != "paid":
                self.status = "failed"
        elif event.kind == "refund.succeeded" and event.refund_id is not None:
            existing = {refund_id for refund_id, _ in self.refund_records}
            if not self.resilient or event.refund_id not in existing:
                self.refund_records.append((event.refund_id, event.amount))
        if not interrupted:
            self.processed.add(event.id)

    def reconcile(self, events: list[Event]) -> None:
        if self.resilient:
            for event in events:
                self.deliver(event, f"reconcile:{event.id}")

    def snapshot(self) -> dict[str, object]:
        return {
            "order": self.order,
            "amount": self.amount,
            "currency": "usd",
            "status": self.status,
            "payment_id": self.payment_id,
            "fulfilled": list(self.fulfilled),
            "refund_records": list(self.refund_records),
            "processed": sorted(self.processed),
        }
