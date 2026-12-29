"""Bounded exploration and concrete counterexample minimization."""

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from random import Random
from time import monotonic
from typing import Protocol

from .engine import FAULTS, Execution, InvalidSequence, replay
from .invariants import Result


@dataclass(frozen=True)
class Budget:
    depth: int = 8
    paths: int = 1000
    states: int = 1000
    seconds: float = 15
    faults: int = 3

    def __post_init__(self) -> None:
        if not (
            1 <= self.depth <= 30
            and 1 <= self.paths <= 10000
            and 1 <= self.states <= 10000
            and 0 < self.seconds <= 60
            and 0 <= self.faults <= self.depth
        ):
            raise ValueError("Invalid exploration budget")


class ReplayCase(Protocol):
    actions: list[str]

    def results(self) -> list[Result]: ...
    def enabled(self) -> list[str]: ...
    def state_key(self, faults_used: int) -> str: ...


class ReplayLimit(Exception):
    """The target cannot safely start another replay."""


@dataclass
class Search[Case: ReplayCase]:
    paths: int = 0
    replayed_actions: int = 0
    failing_paths: int = 0
    states: int = 0
    pruned: int = 0
    reason: str = ""
    seconds: float = 0
    first_failure_seconds: float | None = None
    first_failure_path: int | None = None
    findings: list[tuple[Case, Result]] = field(default_factory=list)


def explore(
    target: str,
    budget: Budget,
    algorithm: str = "bfs",
    seed: int = 42,
    stop_first: bool = False,
    fault_names: set[str] | None = None,
) -> Search[Execution]:
    return explore_replays(
        lambda schedule: replay(schedule, target), budget, algorithm, seed, stop_first, fault_names
    )


def explore_replays[Case: ReplayCase](
    replay_case: Callable[[Sequence[str]], Case],
    budget: Budget,
    algorithm: str = "bfs",
    seed: int = 42,
    stop_first: bool = False,
    fault_names: set[str] | None = None,
    *,
    prune: bool = True,
) -> Search[Case]:
    if algorithm not in {"bfs", "random"}:
        raise ValueError("Choose bfs or random")
    if fault_names is not None and not fault_names.issubset(FAULTS):
        raise ValueError("Unknown fault")
    start = monotonic()
    result: Search[Case] = Search()
    rng = Random(seed)
    known: set[str] = set()
    frontier: deque[tuple[str, ...]] = deque([()])
    families: set[tuple[str, str]] = set()
    while True:
        if result.paths >= budget.paths:
            result.reason = "path_limit"
            break
        if len(known) >= budget.states:
            result.reason = "state_limit"
            break
        if monotonic() - start >= budget.seconds:
            result.reason = "time_limit"
            break
        if not frontier:
            if algorithm == "bfs":
                result.reason = "bounded_frontier_empty"
                break
            frontier.append(())
        schedule = frontier.popleft()
        try:
            execution = replay_case(schedule)
        except ReplayLimit:
            result.reason = "experiment_limit"
            break
        result.paths += 1
        result.replayed_actions += len(schedule)
        violations = [outcome for outcome in execution.results() if outcome.status == "fail"]
        if violations:
            result.failing_paths += 1
        trigger = schedule[-1] if schedule else ""
        for violation in violations:
            if result.first_failure_seconds is None:
                result.first_failure_seconds = monotonic() - start
                result.first_failure_path = result.paths
            key = (violation.id, trigger)
            if key not in families:
                families.add(key)
                result.findings.append((execution, violation))
        faults_used = sum(action in FAULTS for action in schedule)
        key_hash = execution.state_key(faults_used)
        seen = key_hash in known
        known.add(key_hash)
        if violations and stop_first:
            result.reason = "first_failure"
            break
        if prune and seen and algorithm == "bfs":
            result.pruned += 1
            continue
        if len(schedule) == budget.depth:
            continue
        enabled = [
            action
            for action in execution.enabled()
            if action not in FAULTS
            or (faults_used < budget.faults and (fault_names is None or action in fault_names))
        ]
        if enabled and algorithm == "random":
            frontier.append((*schedule, rng.choice(enabled)))
        else:
            frontier.extend((*schedule, action) for action in enabled)
    result.states = len(known)
    result.seconds = monotonic() - start
    return result


@dataclass
class Minimum[Case: ReplayCase]:
    execution: Case
    attempts: int
    removed: list[int]
    budget_exhausted: bool


def minimize(original: Execution, invariant_id: str, limit: int = 100) -> Minimum[Execution]:
    return minimize_replays(
        original,
        invariant_id,
        lambda actions: replay(
            actions, original.target, original.merchant.amount, original.refund_amount
        ),
        limit,
    )


def minimize_replays[Case: ReplayCase](
    original: Case, invariant_id: str, replay_case: Callable[[Sequence[str]], Case], limit: int = 100
) -> Minimum[Case]:
    """Delete chunks, then individual operations, retaining the oracle failure."""
    if limit < 0:
        raise ValueError("Minimization budget must be nonnegative")
    violation = next(
        (row for row in original.results() if row.id == invariant_id and row.status == "fail"), None
    )
    if violation is None:
        raise ValueError("Can only minimize a confirmed violation")

    # Preserve the failure's direction when the same invariant also catches
    # the opposite problem (e.g. one expected, zero vs. two observed).
    def identity(outcome: Result) -> tuple[str, object]:
        if type(outcome.expected) is int and type(outcome.observed) is int:
            return outcome.id, outcome.observed > outcome.expected
        return outcome.id, (outcome.expected, outcome.observed)

    kept = list(enumerate(original.actions))
    current = original
    attempts = 0
    granularity = 2
    while kept and attempts < limit:
        width = (len(kept) + granularity - 1) // granularity
        for start in range(0, len(kept), width):
            if attempts >= limit:
                break
            reduced = kept[:start] + kept[start + width :]
            attempts += 1
            try:
                candidate = replay_case([action for _, action in reduced])
            except ReplayLimit:
                return Minimum(
                    current,
                    attempts,
                    sorted(set(range(len(original.actions))) - {index for index, _ in kept}),
                    True,
                )
            except InvalidSequence:
                continue
            if any(
                row.status == "fail" and identity(row) == identity(violation)
                for row in candidate.results()
            ):
                kept, current = reduced, candidate
                granularity = max(2, granularity - 1)
                break
        else:
            if granularity >= len(kept):
                break
            granularity = min(len(kept), granularity * 2)
    indices = {index for index, _ in kept}
    return Minimum(
        current, attempts, sorted(set(range(len(original.actions))) - indices), attempts >= limit
    )


def group(findings: Sequence[tuple[Execution, Result]]) -> dict[str, int]:
    """Group by observed invariant and trigger, a heuristic only."""
    groups: dict[str, int] = {}
    for execution, outcome in findings:
        key = f"{execution.target}/{outcome.id}/{execution.actions[-1]}"
        groups[key] = groups.get(key, 0) + 1
    return groups
