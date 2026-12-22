"""Replay operations against a fresh sample merchant and provider."""

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from hashlib import sha256

from .invariants import Result, evaluate
from .merchant import Merchant
from .provider import Event, LocalProvider


@dataclass(frozen=True)
class Fault:
    checkpoint: str
    description: str


FAULTS = {
    "decline": Fault("provider.confirm", "Synthetic decline"),
    "timeout_before": Fault("provider.request", "Lose request before execution"),
    "timeout_after": Fault("provider.response", "Lose response after capture"),
    "duplicate": Fault("merchant.delivery", "Repeat the original event ID"),
    "reorder": Fault("delivery.queue", "Deliver newest pending event first"),
    "delay": Fault("delivery.queue", "Defer head by two logical ticks"),
    "drop": Fault("delivery.queue", "Suppress one delivery attempt"),
    "interrupt": Fault("merchant.commit", "Interrupt payment recording before fulfillment"),
}


class InvalidSequence(ValueError):
    pass


class Execution:
    def __init__(self, target: str, amount: int = 4999, refund_amount: int | None = None) -> None:
        if target not in {"vulnerable", "resilient"}:
            raise ValueError("Choose vulnerable or resilient")
        if type(amount) is not int or not 1 <= amount <= 99999999:
            raise ValueError("Amount must be positive integer USD minor units")
        if refund_amount is not None and (
            type(refund_amount) is not int or not 1 <= refund_amount <= amount
        ):
            raise ValueError("Refund amount must be integer minor units within the purchase amount")
        self.target = target
        self.refund_amount = refund_amount if refund_amount is not None else max(1, amount // 2)
        self.provider = LocalProvider()
        self.merchant = Merchant(target == "resilient", amount)
        self.actions: list[str] = []
        self.trace: list[dict[str, object]] = []
        self.causes: dict[str, str] = {}
        self.queue: list[tuple[Event, int]] = []
        self.deliveries: list[tuple[Event, str]] = []
        self.tick = 0
        self.retry = False
        self.converged = False
        self.order_node: str | None = None
        self.retry_node: str | None = None

    def enabled(self) -> list[str]:
        if not self.merchant.order:
            return ["order"]
        actions = ["inspect"]
        if not self.provider.payments or self.retry:
            actions.extend(["charge", "decline", "timeout_before", "timeout_after"])
        if self.queue:
            if self.queue[0][1] <= self.tick:
                actions.extend(["deliver", "drop", "delay"])
                if self.queue[0][0].kind == "payment.succeeded":
                    actions.append("interrupt")
            if len(self.queue) > 1 and self.queue[-1][1] <= self.tick:
                actions.append("reorder")
        if self.deliveries:
            actions.append("duplicate")
        paid, refunds = self.provider.snapshot()
        if any(p.status == "succeeded" for p in paid):
            if not self.converged:
                actions.append("reconcile")
            if not refunds:
                actions.append("refund")
        return actions

    def log(
        self, operation: str, component: str, parents: Sequence[str] = (), **evidence: object
    ) -> str:
        node = f"n{len(self.trace) + 1}"
        self.trace.append(
            {
                "id": node,
                "operation": operation,
                "component": component,
                "tick": self.tick,
                "parents": list(dict.fromkeys(parents)),
                "evidence": evidence,
            }
        )
        return node

    def step(self, action: str) -> None:
        if action not in self.enabled():
            raise InvalidSequence(f"{action!r} is unavailable at action {len(self.actions) + 1}")
        self.actions.append(action)
        parent: tuple[str, ...] = (self.order_node,) if self.order_node else ()
        if action in {"charge", "decline", "timeout_after", "timeout_before"} and self.retry_node:
            parent += (self.retry_node,)
        fault = FAULTS.get(action)
        node = self.log(
            action,
            "fault" if fault else "runner",
            parent,
            **({"checkpoint": fault.checkpoint} if fault else {}),
        )
        if action != "inspect":
            self.converged = False
        if action == "order":
            self.merchant.order = True
            self.order_node = node
        elif action == "timeout_before":
            self.retry = True
            self.retry_node = node
        elif action in {"charge", "decline", "timeout_after", "refund"}:
            old_events = len(self.provider.events)
            if action == "refund":
                payment = next(p for p in self.provider.payments.values() if p.status == "succeeded")
                self.provider.refund(payment.id, self.refund_amount, "order-1/refund")
            else:
                self.merchant.charge(self.provider, action == "decline", action == "timeout_after")
                self.retry = action in {"timeout_after", "decline"}
                self.retry_node = node if self.retry else None
            for event in self.provider.events[old_events:]:
                self.causes[event.id] = self.log(
                    event.kind,
                    "provider",
                    (node,),
                    event=event.id,
                    payment=event.payment_id,
                    amount=event.amount,
                )
                self.queue.append((event, self.tick))
        elif action == "delay":
            self.queue[0] = (self.queue[0][0], self.tick + 3)
        elif action == "drop":
            event, _ = self.queue.pop(0)
            self.log("suppressed attempt", "delivery", (node, self.causes[event.id]), event=event.id)
        elif action in {"deliver", "duplicate", "reorder", "interrupt"}:
            parents: tuple[str, ...]
            if action == "duplicate":
                event, preceding_delivery = self.deliveries[-1]
                parents = (node, self.causes[event.id], preceding_delivery)
            else:
                event, _ = self.queue.pop(-1 if action == "reorder" else 0)
                parents = (node, self.causes[event.id])
            delivery_id = f"delivery-{len(self.deliveries) + 1}"
            delivery = self.log(
                "deliver event", "delivery", parents, event=event.id, delivery=delivery_id
            )
            self.deliveries.append((event, delivery))
            before = self.merchant.snapshot()
            self.merchant.deliver(event, delivery_id, interrupted=action == "interrupt")
            self._observe(before, delivery)
        elif action == "reconcile":
            before = self.merchant.snapshot()
            self.merchant.reconcile(self.provider.events)
            self.converged = True
            self._observe(before, node, *self.causes.values())
        self.tick += 1

    def _observe(self, before: dict[str, object], *parents: str) -> None:
        after = self.merchant.snapshot()
        for field in ("status", "fulfilled", "refund_records", "processed"):
            if before[field] != after[field]:
                self.log(
                    "record " + field, "merchant", parents, before=before[field], after=after[field]
                )

    def results(self) -> list[Result]:
        return evaluate(self.merchant, *self.provider.snapshot(), self.converged)

    def snapshot(self) -> dict[str, object]:
        payments, refunds = self.provider.snapshot()
        return {
            "payments": [asdict(p) for p in payments],
            "refunds": [asdict(r) for r in refunds],
            "merchant": self.merchant.snapshot(),
        }

    def state_key(self, faults_used: int) -> str:
        # Normalize ready times to relative ticks. Trace-only IDs are excluded
        # where they affect neither future choices nor the oracle.
        state = {
            **self.snapshot(),
            "events": [asdict(e) for e in self.provider.events],
            "queue": [(e.id, max(0, ready - self.tick)) for e, ready in self.queue],
            "deliveries": [e.id for e, _ in self.deliveries],
            "payment_keys": self.provider.payment_keys,
            "refund_keys": self.provider.refund_keys,
            "retry": self.retry,
            "converged": self.converged,
            "faults": faults_used,
        }
        return sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def replay(
    actions: Sequence[str], target: str, amount: int = 4999, refund_amount: int | None = None
) -> Execution:
    run = Execution(target, amount, refund_amount)
    for action in actions:
        run.step(action)
    return run
