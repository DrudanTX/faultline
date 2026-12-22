"""Compare three local discovery strategies under a common replay budget."""

import platform
from statistics import median, quantiles
from time import monotonic
from typing import Any

from .engine import FAULTS, Execution, replay
from .scenarios import SCENARIOS
from .search import Budget, Search, explore, minimize

METHODS = ("predefined", "bfs", "random")


def predefined(budget: Budget) -> Search[Execution]:
    suite = [
        actions
        for actions in SCENARIOS.values()
        if len(actions) <= budget.depth and sum(action in FAULTS for action in actions) <= budget.faults
    ]
    result: Search[Execution] = Search(reason="path_limit")
    states: set[str] = set()
    start = monotonic()
    while result.paths < budget.paths:
        if monotonic() - start >= budget.seconds:
            result.reason = "time_limit"
            break
        if len(states) >= budget.states:
            result.reason = "state_limit"
            break
        index = result.paths
        actions = suite[index % len(suite)]
        execution = replay(actions, "vulnerable")
        result.paths += 1
        result.replayed_actions += len(actions)
        violations = [row for row in execution.results() if row.status == "fail"]
        if violations:
            result.failing_paths += 1
            if result.first_failure_seconds is None:
                result.first_failure_seconds = monotonic() - start
                result.first_failure_path = result.paths
            if index < len(suite):
                result.findings.extend((execution, row) for row in violations)
        states.add(execution.state_key(sum(action in FAULTS for action in actions)))
    result.states = len(states)
    result.seconds = monotonic() - start
    return result


def measure(result: Search[Execution], seed: int) -> dict[str, Any]:
    start = monotonic()
    lengths = []
    attempts = 0
    for execution, outcome in result.findings:
        minimum = minimize(execution, outcome.id)
        lengths.append([len(execution.actions), len(minimum.execution.actions)])
        attempts += minimum.attempts
    return {
        "seed": seed,
        "paths": result.paths,
        "replayed_actions": result.replayed_actions,
        "states": result.states,
        "pruned": result.pruned,
        "stop_reason": result.reason,
        "seconds": result.seconds,
        "first_failure_seconds": result.first_failure_seconds,
        "first_failure_path": result.first_failure_path,
        "paths_per_second": result.paths / result.seconds,
        "failing_paths": result.failing_paths,
        "detected_oracles": sorted({row.id for _, row in result.findings}),
        "minimization_seconds": monotonic() - start,
        "minimization_attempts": attempts,
        "length_changes": lengths,
        "shortened_findings": sum(before > after for before, after in lengths),
        "removed_actions": sum(before - after for before, after in lengths),
    }


def benchmark(samples: int = 5, paths: int = 300) -> dict[str, Any]:
    if not 2 <= samples <= 30 or not 1 <= paths <= 3000:
        raise ValueError("Use 2–30 samples and 1–3000 paths")
    budget = Budget(paths=paths, states=paths + 1)
    by_method: dict[str, list[dict[str, Any]]] = {name: [] for name in METHODS}
    # Rotate method order by sample to limit the effect of timing one method first.
    for index in range(samples):
        seed = 42 + index
        offset = index % len(METHODS)
        for method in METHODS[offset:] + METHODS[:offset]:
            result = (
                predefined(budget)
                if method == "predefined"
                else explore("vulnerable", budget, method, seed)
            )
            by_method[method].append(measure(result, seed))
    methods = {}
    for method, rows in by_method.items():
        first = [
            row["first_failure_seconds"] for row in rows if row["first_failure_seconds"] is not None
        ]
        methods[method] = {
            "median_paths_per_sec": median(row["paths_per_second"] for row in rows),
            "p95_elapsed_seconds": quantiles(
                [row["seconds"] for row in rows], n=100, method="inclusive"
            )[94],
            "median_states": median(row["states"] for row in rows),
            "median_failing_paths": median(row["failing_paths"] for row in rows),
            "median_detected_oracles": median(len(row["detected_oracles"]) for row in rows),
            "median_first_failure_seconds": median(first) if first else None,
            "samples_with_failure": len(first),
            "median_shortened_findings": median(row["shortened_findings"] for row in rows),
            "median_removed_actions": median(row["removed_actions"] for row in rows),
            "samples": rows,
        }
    return {
        "host": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "path_budget": paths,
        "depth_budget": budget.depth,
        "fault_budget": budget.faults,
        "methods": methods,
        "limitation": "A path is one fresh replay. The fixed suite repeats known scenarios; searches replay prefixes.",
    }
