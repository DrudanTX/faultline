"""A small integration contract for independently developed test applications."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ChargeRecord:
    charge_id: str
    amount: int
    currency: str
    status: str


@dataclass(frozen=True)
class Delivery:
    http_status: int
    jobs_completed: int
    jobs_pending: int
    stripe_requests: int


class PaymentApplication(Protocol):
    def charge(self) -> str: ...
    def observe(self) -> Sequence[ChargeRecord]: ...
    def deliver_and_settle(self, event: Mapping[str, object]) -> Delivery: ...


def compare_charges(observed: Sequence[ChargeRecord], provider: ChargeRecord) -> Mapping[str, bool]:
    return {
        "charge_count": len(observed) == 1,
        "charge_id": len(observed) == 1 and observed[0].charge_id == provider.charge_id,
        "amount": len(observed) == 1 and observed[0].amount == provider.amount,
        "currency": len(observed) == 1 and observed[0].currency == provider.currency,
        "status": len(observed) == 1 and observed[0].status == provider.status == "succeeded",
    }
