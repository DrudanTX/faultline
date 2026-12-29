import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from faultline.engine import Execution, InvalidSequence, replay
from faultline.provider import LocalProvider
from faultline.scenarios import SCENARIOS
from faultline.search import Budget, explore, minimize


def failed(execution):
    return {row.id for row in execution.results() if row.status == "fail"}


@pytest.mark.parametrize(
    ("scenario", "invariant"),
    [
        ("duplicate", "event_idempotency"),
        ("timeout_after", "no_duplicate_payment"),
        ("reorder", "valid_paid_state"),
        ("lost_delivery", "exactly_once_fulfillment"),
        ("interrupt", "exactly_once_fulfillment"),
        ("duplicate_refund", "refund_consistency"),
    ],
)
def test_seeded_defect_and_resilient_counterpart(scenario, invariant):
    schedule = SCENARIOS[scenario]
    assert invariant in failed(replay(schedule, "vulnerable"))
    assert not failed(replay(schedule, "resilient"))


@pytest.mark.parametrize("scenario", ["happy", "decline", "delay", "timeout_before", "refund"])
def test_no_false_positive_on_expected_workflows(scenario):
    assert not failed(replay(SCENARIOS[scenario], "vulnerable"))


def test_pending_until_recovery_boundary():
    run = replay(["order", "charge", "drop"], "vulnerable")
    assert next(row for row in run.results() if row.id == "exactly_once_fulfillment").status == "pending"
    run.step("reconcile")
    assert "exactly_once_fulfillment" in failed(run)


def test_delay_and_invalid_preconditions():
    run = replay(["order", "charge", "delay"], "resilient")
    with pytest.raises(InvalidSequence, match="unavailable"):
        run.step("deliver")
    run.step("inspect")
    run.step("inspect")
    run.step("deliver")
    assert len(run.merchant.fulfilled) == 1


def test_provider_idempotency_and_refund_bounds():
    provider = LocalProvider()
    payment = provider.create(100, "usd", "charge")
    assert provider.create(100, "usd", "charge").id == payment.id
    with pytest.raises(ValueError, match="reused"):
        provider.create(101, "usd", "charge")
    provider.confirm(payment.id)
    provider.confirm(payment.id)
    refund = provider.refund(payment.id, 40, "partial")
    assert provider.refund(payment.id, 40, "partial") == refund
    provider.refund(payment.id, 60, "rest")
    with pytest.raises(ValueError, match="available"):
        provider.refund(payment.id, 1, None)
    assert len(provider.events) == 3


def test_breadth_first_budget_and_order():
    assert explore("vulnerable", Budget(depth=2, paths=100, faults=2)).findings == []
    result = explore("vulnerable", Budget(paths=100), stop_first=True)
    assert result.reason == "first_failure"
    assert result.states == explore("vulnerable", Budget(paths=result.paths)).states
    assert len(result.findings[0][0].actions) == 3
    assert explore("resilient", Budget(paths=2)).paths == 2
    assert explore("resilient", Budget(states=2)).reason == "state_limit"


def test_canonical_state_keeps_unobserved_queue_transitions():
    base = replay(["order", "charge"], "resilient")
    inspected = replay(["order", "inspect", "charge"], "resilient")
    dropped = replay(["order", "charge", "drop"], "resilient")
    delayed = replay(["order", "charge", "delay"], "resilient")
    assert base.state_key(0) == inspected.state_key(0)
    assert len({execution.state_key(1) for execution in (base, dropped, delayed)}) == 3


def test_minimizer_keeps_failure_direction_and_dag_is_causal():
    schedule = ["order", "inspect", "charge", "deliver", "duplicate", "inspect"]
    original = replay(schedule, "vulnerable")
    minimum = minimize(original, "exactly_once_fulfillment")
    assert minimum.execution.actions == SCENARIOS["duplicate"]
    assert minimum.removed == [1, 5]
    assert minimum.attempts > 0
    assert len(minimum.execution.merchant.fulfilled) == 2
    seen = set()
    for node in minimum.execution.trace:
        assert set(node["parents"]).issubset(seen)
        seen.add(node["id"])
    assert len({delivery_id for _, delivery_id in minimum.execution.merchant.fulfilled}) == 2


@given(st.integers(min_value=1, max_value=100000), st.lists(st.integers(0, 50), min_size=1, max_size=25))
@settings(max_examples=120)
def test_resilient_generated_valid_fault_schedules(amount, picks):
    # Shrinking operates on schedule choices; enabled actions preserve preconditions.
    execution = Execution("resilient", amount)
    for pick in picks:
        actions = execution.enabled()
        execution.step(actions[pick % len(actions)])
    assert not failed(execution)


@given(st.integers(min_value=1, max_value=10000), st.data(), st.integers(min_value=1, max_value=8))
def test_resilient_refund_event_permutations(amount, data, duplicates):
    refund_amount = data.draw(st.integers(min_value=1, max_value=amount))
    actions = data.draw(st.sampled_from([["deliver", "deliver"], ["reorder", "deliver"]]))
    schedule = ["order", "charge", "refund", *actions, *["duplicate"] * duplicates]
    resilient = replay(schedule, "resilient", amount, refund_amount)
    assert not failed(resilient)
    assert len(resilient.merchant.refund_records) == 1
    assert failed(replay(schedule, "vulnerable", amount, refund_amount))
