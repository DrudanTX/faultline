"""Bounded, simulation-only discovery through explicitly opted-in Python hooks."""

import hashlib
import importlib.util
import json
import os
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import monotonic
from types import ModuleType
from typing import Any
from uuid import uuid4

from .engine import FAULTS, InvalidSequence
from .integration import (
    ADAPTER_NAME,
    Config,
    LocalClient,
    LocalReadProbe,
    RequestBudget,
    diagnostics,
    signature,
)
from .invariants import Result, compare
from .provider import LocalProvider
from .sdk import DISCOVERY_OPERATIONS, PaymentState, TestOrder
from .search import Budget, ReplayLimit, explore_replays, minimize_replays

OPERATIONS = DISCOVERY_OPERATIONS
UNSUPPORTED_OPERATIONS = (
    "decline",
    "timeout_before",
    "timeout_after",
    "reorder",
    "interrupt",
    "refund",
    "reconcile",
    "concurrent_delivery",
)
PROBES = {
    "read_payment": "payment_record_consistency",
    "read_order": "valid_paid_state",
    "read_fulfillments": "exactly_once_fulfillment",
}


@dataclass
class ConnectedCase:
    operations: tuple[str, ...]
    actions: list[str] = field(default_factory=list)
    outcomes: list[Result] = field(default_factory=list)
    trace: list[dict[str, object]] = field(default_factory=list)
    ready: int = 0
    observations: dict[str, object] = field(default_factory=dict)

    def enabled(self) -> list[str]:
        if not self.actions:
            return ["order"] if "order" in self.operations else []
        available = ["inspect"]
        if "charge" not in self.actions:
            available.append("charge")
        elif (
            "deliver" not in self.actions
            and "drop" not in self.actions
            and len(self.actions) >= self.ready
        ):
            available.extend(("deliver", "delay", "drop"))
        if "deliver" in self.actions:
            available.append("duplicate")
        return [
            operation
            for operation in OPERATIONS
            if operation in available and operation in self.operations
        ]

    def advance(self, action: str) -> None:
        if action not in self.enabled():
            raise InvalidSequence("Unavailable connected operation")
        self.actions.append(action)
        if action == "delay":
            self.ready = len(self.actions) + 1  # One intervening logical operation.

    def results(self) -> list[Result]:
        return self.outcomes

    def state_key(self, faults_used: int) -> str:
        data = (
            "order" in self.actions,
            "charge" in self.actions,
            "deliver" in self.actions,
            "drop" in self.actions,
            max(0, self.ready - len(self.actions)),
            faults_used,
            self.observations,
            [(row.id, row.status) for row in self.outcomes],
        )
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    def record(self) -> dict[str, Any]:
        return {
            "actions": self.actions,
            "trace": self.trace,
            "observations": self.observations,
            "invariants": [asdict(row) for row in self.outcomes],
        }


class ExperimentError(Exception):
    """A local target could not safely complete or reset a replay."""


@dataclass
class Runner:
    config: Config
    adapter: ModuleType
    operations: tuple[str, ...]
    requests: RequestBudget
    deadline: float
    experiments: int = 0
    completed: int = 0

    def reset(self, order: TestOrder) -> None:
        client = LocalClient(self.config, self.requests, limit=4)
        self.adapter.reset(client, order)
        if self.adapter.reset_verified(LocalReadProbe(client), order) is not True:
            raise ExperimentError("Scoped reset could not be verified")

    def replay(self, actions: Sequence[str]) -> ConnectedCase:
        case = ConnectedCase(self.operations)
        # Reject invalid minimization/replay candidates before touching the application.
        for action in actions:
            case.advance(action)
        if monotonic() >= self.deadline or self.requests.remaining < 24 or self.experiments >= 32:
            raise ReplayLimit
        self.experiments += 1
        if not actions:
            self.completed += 1
            return case
        token = uuid4().hex
        order = TestOrder(token, "pi_" + token)
        client = LocalClient(self.config, self.requests, limit=16)
        status, headers, _ = client.request("GET", self.config.health)
        if (
            status != 200
            or headers.get("x-faultline-test-mode") != "isolated"
            or headers.get("x-faultline-discovery") != "scoped-reset"
        ):
            raise ExperimentError("Isolation or discovery marker changed")
        provider = LocalProvider()
        body = b""
        deliveries = 0
        accepted = 0
        try:
            self.reset(order)
            for action in actions:
                if monotonic() >= self.deadline:
                    raise ExperimentError("Experiment time limit reached")
                entry: dict[str, object] = {"operation": action, "step": len(case.trace) + 1}
                if action == "order":
                    self.adapter.create_order(client, order)
                elif action == "charge":
                    self.adapter.start_payment(client, order)
                    payment = provider.confirm(
                        provider.create(order.amount, order.currency, order.id).id
                    )
                    body = json.dumps(
                        {
                            "id": "evt_faultline_" + order.id,
                            "type": "payment_intent.succeeded",
                            "livemode": False,
                            "data": {
                                "object": {
                                    "id": order.payment_id,
                                    "amount_received": payment.amount,
                                    "currency": payment.currency,
                                    "status": payment.status,
                                    "livemode": False,
                                    "metadata": {"faultline_order": order.id},
                                }
                            },
                        },
                        separators=(",", ":"),
                    ).encode()
                elif action in {"deliver", "duplicate"}:
                    deliveries += 1
                    status, _, _ = client.request(
                        "POST",
                        self.config.webhook,
                        body,
                        signature(body, os.environ["FAULTLINE_TEST_WEBHOOK_SECRET"]),
                    )
                    success = 200 <= status < 300
                    accepted += int(success)
                    entry["http_status"] = status
                    case.outcomes.append(
                        compare(
                            "webhook_acceptance" if action == "deliver" else "repeat_webhook_acceptance",
                            True,
                            success,
                        )
                    )
                case.trace.append(entry)
            self.observe(case, client, order, provider, deliveries, accepted)
        finally:
            # A separate reserved request allowance ensures cleanup even after a failed hook.
            self.reset(order)
        self.completed += 1
        return case

    def observe(
        self,
        case: ConnectedCase,
        client: LocalClient,
        order: TestOrder,
        provider: LocalProvider,
        deliveries: int,
        accepted: int,
    ) -> None:
        paid = any(payment.status == "succeeded" for payment in provider.payments.values())
        case.observations.update(provider_captured=paid, deliveries=deliveries, accepted=accepted)
        probe = LocalReadProbe(client)
        if hasattr(self.adapter, "read_fulfillments"):
            count = self.adapter.read_fulfillments(probe, order)
            if type(count) is not int or not 0 <= count <= 1000000:
                raise ExperimentError("Invalid fulfillment observation")
            case.observations["fulfillments"] = count
            case.outcomes.append(
                compare(
                    "exactly_once_fulfillment",
                    int(paid),
                    count,
                    pending=paid and count == 0 and not accepted,
                )
            )
        if hasattr(self.adapter, "read_order"):
            state = self.adapter.read_order(probe, order)
            if type(state) is not str:
                raise ExperimentError("Invalid order observation")
            state = state if state in {"paid", "pending", "awaiting_event", "failed"} else "other"
            case.observations["order_status"] = state
            if paid:
                case.outcomes.append(
                    compare("valid_paid_state", "paid", state, pending=not accepted and state != "paid")
                )
            elif state == "paid":
                case.outcomes.append(compare("valid_paid_state", False, True))
        if hasattr(self.adapter, "read_payment"):
            payment = self.adapter.read_payment(probe, order)
            if (
                type(payment) is not PaymentState
                or type(payment.amount) is not int
                or not 0 <= payment.amount <= 99999999
            ):
                raise ExperimentError("Invalid payment observation")
            matched = (
                payment.id == order.payment_id
                and payment.amount == order.amount
                and payment.currency == order.currency
                and payment.status == "succeeded"
            )
            case.observations["payment_matches_provider"] = matched
            if paid:
                case.outcomes.append(
                    compare(
                        "payment_record_consistency", True, matched, pending=not accepted and not matched
                    )
                )


def discover(root: Path, config: Config, options: dict[str, Any]) -> dict[str, Any]:
    run: dict[str, Any] = {"id": uuid4().hex, "sandbox_status": "not_run", "findings": [], "results": []}
    rows = run["results"]

    def blocked(reason: str, status: str = "inconclusive") -> dict[str, Any]:
        rows.append({"check": "discovery", "status": status, "detail": reason})
        return run

    if config.mode != "simulation" or config.level != "full":
        return blocked("Discovery requires full local simulation", "unsupported")
    if options.get("authorize") is not True or not config.authorized_local:
        return blocked("Explicit discovery authorization required")
    if os.environ.get("FAULTLINE_ENABLE_SANDBOX") == "1":
        return blocked("Disable Stripe sandbox verification during discovery")
    stripe_key = os.environ.get("STRIPE_SECRET_KEY", "")
    if stripe_key and not re.fullmatch(r"(?:sk|rk)_test_[A-Za-z0-9_]+", stripe_key):
        return blocked("Non-sandbox Stripe credential rejected")
    if not re.fullmatch(r"whsec_[A-Za-z0-9_]{12,}", os.environ.get("FAULTLINE_TEST_WEBHOOK_SECRET", "")):
        return blocked("Configure the isolated test signing secret")
    fields = ("algorithm", "seed", "depth", "paths", "requests", "faults")
    if not all(field in options for field in fields):
        return blocked("Discovery budget required")
    algorithm, seed, depth, paths, request_limit, faults = (options[k] for k in fields)
    if (
        algorithm not in {"bfs", "random"}
        or any(type(v) is not int for v in (seed, depth, paths, request_limit, faults))
        or not 0 <= seed <= 4294967295
        or not 1 <= depth <= 8
        or not 1 <= paths <= 24
        or not 24 <= request_limit <= 512
        or not 0 <= faults <= depth
    ):
        return blocked("Discovery budget outside permitted bounds")
    requests = RequestBudget(request_limit)
    connection = diagnostics(root, config, LocalClient(config, requests))
    run["connection"] = connection
    run["requests_used"] = requests.used
    declared = connection["discovery"]["declared_operations"]
    operations = tuple(operation for operation in OPERATIONS if operation in declared)
    run["supported_operations"] = operations
    for operation in (*OPERATIONS, *UNSUPPORTED_OPERATIONS):
        if operation not in operations:
            rows.append({"check": "operation:" + operation, "status": "unsupported"})
    for probe, invariant in PROBES.items():
        if probe not in connection["supported"]:
            rows.append({"check": invariant, "status": "unsupported"})
    for invariant in (
        "no_duplicate_payment",
        "refund_consistency",
        "refund_bounds",
        "event_idempotency",
    ):
        rows.append({"check": invariant, "status": "unsupported"})
    if any(row["status"] == "FAIL" for row in connection["checks"]) or not any(
        row["check"] == "webhook_route" and row["status"] == "PASS" for row in connection["checks"]
    ):
        return blocked("Connection diagnostics failed")
    if not connection["discovery"]["scoped_reset"] or not connection["discovery"]["reset_hooks"]:
        return blocked(
            "A discovery-enabled target and verified scoped reset hooks are required", "unsupported"
        )
    if not connection["discovery"]["declaration_valid"] or not {"order", "charge", "deliver"}.issubset(
        operations
    ):
        return blocked("Declare supported operations from the documented allowlist", "unsupported")
    # No Stripe credentials are needed by a local simulation adapter.
    os.environ.pop("STRIPE_SECRET_KEY", None)
    os.environ.pop("STRIPE_WEBHOOK_SECRET", None)
    spec = importlib.util.spec_from_file_location("_faultline_adapter", root / ADAPTER_NAME)
    if not spec or not spec.loader:
        return blocked("Adapter could not be loaded")
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    if tuple(adapter.DISCOVERY_OPERATIONS) != tuple(declared):
        return blocked("Adapter declaration changed")
    runner = Runner(config, adapter, operations, requests, monotonic() + 12)
    run.update(
        algorithm=algorithm,
        seed=seed,
        budget={
            "depth": depth,
            "paths": paths,
            "requests": request_limit,
            "faults": faults,
            "seconds": 12,
            "experiments": 32,
        },
        state_pruning=False,
        evidence_scope="synthetic_provider_and_read_only_application_probes",
    )
    try:
        replay_actions = options.get("replay")
        if replay_actions is not None:
            if (
                not isinstance(replay_actions, list)
                or not 1 <= len(replay_actions) <= depth
                or any(action not in operations for action in replay_actions)
                or sum(action in FAULTS for action in replay_actions) > faults
            ):
                return blocked("Replay requires a valid bounded list of declared operations")
            case = runner.replay(replay_actions)
            run["replay"] = case.record()
            rows.extend({"check": row.id, "status": row.status} for row in case.results())
        else:
            # The same exploration/minimization algorithms used by the sample merchant.
            # No state pruning: observed state may omit application internals.
            cases: list[ConnectedCase] = []

            def replay_case(actions: Sequence[str]) -> ConnectedCase:
                case = runner.replay(actions)
                cases.append(case)
                return case

            search = explore_replays(
                replay_case, Budget(depth, paths, paths, 10, faults), algorithm, seed, prune=False
            )
            run["exploration"] = {
                "paths": search.paths,
                "observed_states": search.states,
                "failing_paths": search.failing_paths,
                "reason": search.reason,
                "seconds": search.seconds,
                "first_failure_seconds": search.first_failure_seconds,
            }
            run["executions"] = [case.record() for case in cases]
            covered: dict[str, set[str]] = {}
            for case in cases:
                for result in case.results():
                    covered.setdefault(result.id, set()).add(result.status)
            for name, statuses in covered.items():
                if "pass" in statuses and "fail" not in statuses:
                    rows.append({"check": name, "status": "pass"})
                elif statuses == {"pending"}:
                    rows.append({"check": name, "status": "pending"})
            for original, result in search.findings:
                minimum = minimize_replays(original, result.id, runner.replay, limit=8)
                try:
                    confirmed = runner.replay(minimum.execution.actions)
                except ReplayLimit:
                    rows.append(
                        {
                            "check": result.id,
                            "status": "inconclusive",
                            "detail": "Replay budget exhausted before confirmation",
                        }
                    )
                    continue
                minimum_result = next(
                    row
                    for row in minimum.execution.results()
                    if row.id == result.id and row.status == "fail"
                )
                if not any(
                    row.id == result.id
                    and row.status == "fail"
                    and row.expected == minimum_result.expected
                    and row.observed == minimum_result.observed
                    for row in confirmed.results()
                ):
                    rows.append(
                        {
                            "check": result.id,
                            "status": "inconclusive",
                            "detail": "Failure did not reproduce",
                        }
                    )
                    continue
                run["findings"].append(
                    {
                        "invariant": result.id,
                        "original": original.record(),
                        "minimized": minimum.execution.record(),
                        "confirmation": confirmed.record(),
                        "attempts": minimum.attempts,
                        "budget_exhausted": minimum.budget_exhausted,
                    }
                )
                rows.append({"check": result.id, "status": "fail"})
            for operation in operations:
                if not any(operation in case.actions for case in cases):
                    rows.append(
                        {
                            "check": "operation:" + operation,
                            "status": "inconclusive",
                            "detail": "Not reached within the exploration budget",
                        }
                    )
    except (
        ExperimentError,
        InvalidSequence,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        ReplayLimit,
    ):
        rows.append(
            {
                "check": "execution",
                "status": "inconclusive",
                "detail": "A bounded experiment or scoped cleanup could not complete",
            }
        )
    finally:
        run.update(
            requests_used=requests.used, experiments=runner.experiments, completed=runner.completed
        )
    return run
