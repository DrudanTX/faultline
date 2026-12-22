"""A small deterministic provider model. Amounts are integer minor units."""

from dataclasses import dataclass, replace
from typing import Protocol


@dataclass(frozen=True)
class Payment:
    id: str
    amount: int
    currency: str
    status: str = "requires_confirmation"
    charge_id: str | None = None


@dataclass(frozen=True)
class Refund:
    id: str
    payment_id: str
    amount: int
    status: str = "succeeded"


@dataclass(frozen=True)
class Event:
    id: str
    kind: str
    payment_id: str
    amount: int
    refund_id: str | None = None


class PaymentProvider(Protocol):
    def create(self, amount: int, currency: str, key: str | None) -> Payment: ...
    def confirm(self, payment_id: str, decline: bool = False) -> Payment: ...
    def refund(self, payment_id: str, amount: int, key: str | None) -> Refund: ...
    def snapshot(self) -> tuple[list[Payment], list[Refund]]: ...


class LocalProvider:
    def __init__(self) -> None:
        self.payments: dict[str, Payment] = {}
        self.refunds: dict[str, Refund] = {}
        self.events: list[Event] = []
        self.payment_keys: dict[str, str] = {}
        self.refund_keys: dict[str, str] = {}

    def create(self, amount: int, currency: str, key: str | None) -> Payment:
        if type(amount) is not int or amount < 1 or currency != "usd":
            raise ValueError("Expected positive USD minor units")
        if key and key in self.payment_keys:
            payment = self.payments[self.payment_keys[key]]
            if (payment.amount, payment.currency) != (amount, currency):
                raise ValueError("Payment idempotency key reused with other parameters")
            return payment
        payment = Payment(f"sim_pi_{len(self.payments) + 1}", amount, currency)
        self.payments[payment.id] = payment
        if key:
            self.payment_keys[key] = payment.id
        return payment

    def confirm(self, payment_id: str, decline: bool = False) -> Payment:
        payment = self.payments[payment_id]
        if payment.status == "succeeded":
            return payment
        status = "failed" if decline else "succeeded"
        charge = None if decline else payment.id.replace("pi_", "ch_")
        payment = replace(payment, status=status, charge_id=charge)
        self.payments[payment_id] = payment
        self._event("payment." + status, payment.id, payment.amount)
        return payment

    def refund(self, payment_id: str, amount: int, key: str | None) -> Refund:
        if key and key in self.refund_keys:
            refund = self.refunds[self.refund_keys[key]]
            if (refund.payment_id, refund.amount) != (payment_id, amount):
                raise ValueError("Refund idempotency key reused with other parameters")
            return refund
        payment = self.payments[payment_id]
        already = sum(r.amount for r in self.refunds.values() if r.payment_id == payment_id)
        if (
            payment.status != "succeeded"
            or type(amount) is not int
            or not 0 < amount <= payment.amount - already
        ):
            raise ValueError("Refund exceeds available captured funds")
        refund = Refund(f"sim_re_{len(self.refunds) + 1}", payment_id, amount)
        self.refunds[refund.id] = refund
        if key:
            self.refund_keys[key] = refund.id
        self._event("refund.succeeded", payment_id, amount, refund.id)
        return refund

    def _event(self, kind: str, payment_id: str, amount: int, refund_id: str | None = None) -> None:
        self.events.append(Event(f"sim_evt_{len(self.events) + 1}", kind, payment_id, amount, refund_id))

    def snapshot(self) -> tuple[list[Payment], list[Refund]]:
        return list(self.payments.values()), list(self.refunds.values())
