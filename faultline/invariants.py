"""Evaluate observations without calling any mutation or target verdict."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from .merchant import Merchant
from .provider import Payment, Refund


@dataclass(frozen=True)
class Result:
    id: str
    expected: object
    observed: object
    status: str
    evidence: tuple[str, ...]


def compare(
    name: str, expected: object, observed: object, evidence: tuple[str, ...] = (), pending: bool = False
) -> Result:
    status = "pending" if pending else ("pass" if expected == observed else "fail")
    return Result(name, expected, observed, status, evidence)


def evaluate(
    merchant: Merchant,
    payments: Sequence[Payment],
    refunds: Sequence[Refund],
    converged: bool,
) -> list[Result]:
    paid = [payment for payment in payments if payment.status == "succeeded"]
    captures = tuple(payment.id for payment in paid)
    fulfillment = tuple(delivery for _, delivery in merchant.fulfilled)
    results = []

    def check(
        name: str, expected: object, observed: object, evidence: tuple[str, ...], pending: bool = False
    ) -> None:
        results.append(compare(name, expected, observed, evidence, pending))

    check(
        "exactly_once_fulfillment",
        int(bool(paid)),
        len(fulfillment),
        captures + fulfillment,
        bool(paid and not fulfillment and not converged),
    )
    check("no_duplicate_payment", min(1, len(paid)), len(paid), captures)
    check(
        "amount_consistency",
        [(merchant.amount, "usd")] * len(paid),
        [(payment.amount, payment.currency) for payment in paid],
        captures,
    )
    counts = Counter(event for event, _ in merchant.fulfilled)
    check("event_idempotency", 1 if counts else 0, max(counts.values(), default=0), fulfillment)
    expected_refunds = sorted(
        (refund.id, refund.amount) for refund in refunds if refund.status == "succeeded"
    )
    observed_refunds = sorted(merchant.refund_records)
    missing_only = not (Counter(observed_refunds) - Counter(expected_refunds))
    check(
        "refund_consistency",
        expected_refunds,
        observed_refunds,
        tuple(r.id for r in refunds),
        missing_only and expected_refunds != observed_refunds and not converged,
    )
    overdrawn = [
        payment.id
        for payment in paid
        if sum(r.amount for r in refunds if r.payment_id == payment.id and r.status == "succeeded")
        > payment.amount
    ]
    check("refund_bounds", [], overdrawn, tuple(overdrawn))
    if paid:
        check(
            "valid_paid_state",
            "paid",
            merchant.status,
            captures,
            not merchant.fulfilled and not converged,
        )
    return results
