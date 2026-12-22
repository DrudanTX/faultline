"""Typed hooks for a trusted Faultline adapter."""

from dataclasses import dataclass
from typing import Protocol

DISCOVERY_OPERATIONS = ("order", "charge", "deliver", "duplicate", "inspect", "delay", "drop")


@dataclass(frozen=True)
class TestOrder:
    id: str
    payment_id: str
    amount: int = 4999
    currency: str = "usd"


@dataclass(frozen=True)
class PaymentState:
    id: str
    amount: int
    currency: str
    status: str


class ReadClient(Protocol):
    def get(self, path: str) -> dict[str, object]: ...


class TestClient(ReadClient, Protocol):
    def post(self, path: str, payload: dict[str, object]) -> None: ...
