"""Local discovery, evidence export and bounded sandbox orchestration."""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from time import monotonic
from typing import Any

from .artifacts import Store, record, redact, regression, render, report
from .benchmark import benchmark
from .engine import Execution, replay
from .scenarios import SCENARIOS, load_scenario
from .search import Budget, Search, explore

TARGETS = ("vulnerable", "resilient")


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        prog="faultline", description="Discover payment failures before your customers do."
    )
    commands = cli.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("--project", type=Path, default=Path.cwd())
    init.add_argument(
        "--yes", action="store_true", help="Use confirmed flags and defaults without prompts"
    )
    init.add_argument("--authorize-local", action="store_true")
    for name in ("framework", "address", "health", "webhook", "level", "mode"):
        init.add_argument(f"--{name}")
    for name in ("doctor", "test"):
        command = commands.add_parser(name)
        command.add_argument("--project", type=Path, default=Path.cwd())
        if name == "test":
            command.add_argument(
                "--stripe-event", help="Existing sandbox event ID; read-only Stripe request"
            )
    discovery = commands.add_parser("discover", help="Explore an authorized local Python adapter")
    discovery.add_argument("--project", type=Path, default=Path.cwd())
    discovery.add_argument("--authorize-discovery", action="store_true")
    discovery.add_argument("--algorithm", choices=("bfs", "random"), default="bfs")
    discovery.add_argument("--seed", type=int, default=42)
    discovery.add_argument("--depth", type=int, default=6)
    discovery.add_argument("--max-paths", type=int, default=24)
    discovery.add_argument("--max-requests", type=int, default=512)
    discovery.add_argument("--max-faults", type=int)
    discovery.add_argument("--replay", nargs="+")
    search = commands.add_parser("explore")
    search.add_argument("--target", choices=(*TARGETS, "merchant"), default="vulnerable")
    search.add_argument("--algorithm", choices=("bfs", "random"), default="bfs")
    search.add_argument("--depth", type=int, default=8)
    search.add_argument("--max-paths", type=int, default=1000)
    search.add_argument("--max-states", type=int, default=1000)
    search.add_argument("--max-faults", type=int)
    search.add_argument("--seconds", type=float, default=15)
    search.add_argument("--seed", type=int, default=42)
    search.add_argument("--stop-first", action="store_true")
    search.add_argument("--fault", action="append")
    search.add_argument("--json", action="store_true")
    run = commands.add_parser("run")
    run.add_argument("scenario")
    run.add_argument("--merchant", choices=TARGETS)
    run.add_argument("--mode", choices=("local",), default="local")
    for name, subnames in (
        ("scenarios", ("list", "inspect")),
        ("failures", ("list", "inspect")),
        ("regression", ("generate",)),
    ):
        sub = commands.add_parser(name).add_subparsers(dest="operation", required=True)
        for operation in subnames:
            operation_parser = sub.add_parser(operation)
            if operation != "list":
                operation_parser.add_argument("id")
    for name in ("minimize", "reproduce", "replay", "report", "compare", "verify"):
        sub_parser = commands.add_parser(name)
        sub_parser.add_argument("id", nargs="?" if name == "verify" else None)
        if name == "report":
            sub_parser.add_argument("--format", choices=("json", "markdown", "html"), default="json")
        if name == "reproduce":
            sub_parser.add_argument("--target", choices=TARGETS)
            sub_parser.add_argument("--from-report", type=Path)
        if name == "verify":
            sub_parser.add_argument("--mode", choices=("sandbox",), default="sandbox")
            sub_parser.add_argument("--run-id")
    bench = commands.add_parser("benchmark")
    bench.add_argument("--samples", type=int, default=5)
    bench.add_argument("--paths", type=int, default=300)
    bench.add_argument("--out", type=Path)
    dashboard = commands.add_parser("dashboard")
    dashboard.add_argument("--port", type=int, default=8765)
    dashboard.add_argument(
        "--project", type=Path, help="Explicitly enable the integration panel for this trusted project"
    )
    demo = commands.add_parser("demo")
    demo.add_argument("--out", type=Path, default=Path(".faultline/demo"))
    return cli


def json_out(value: Any) -> None:
    print(json.dumps(value, indent=2))


def replay_record(case: dict[str, Any], target: str | None = None) -> Execution:
    return replay(case["actions"], target or case["target"], case["amount"], case["refund_amount"])


def print_exploration(run: dict[str, Any]) -> None:
    stats = run["summary"]
    print(f"{run['target']} · {stats['paths']} paths · {stats['states']} states · {stats['reason']}")
    print(f"Run {run['id']}")
    for finding in run["findings"]:
        case = finding["minimized"]
        observed = next(row for row in case["invariants"] if row["id"] == finding["invariant"])
        print(
            f"  {finding['invariant']}: expected {observed['expected']!r}; observed {observed['observed']!r}"
        )
        print(
            f"  {len(finding['original']['actions'])} → {len(case['actions'])} operations: {' → '.join(case['actions'])}"
        )
        print(f"  faultline reproduce {finding['id']}")


def demo_run() -> dict[str, Any]:
    budget = Budget(paths=500)
    run = report(
        explore("vulnerable", budget, "random", 42, fault_names={"duplicate"}),
        budget,
        "vulnerable",
        "random",
        42,
    )
    finding = next(
        (
            row
            for row in run["findings"]
            if row["invariant"] == "event_idempotency"
            and len(row["original"]["actions"]) > len(row["minimized"]["actions"])
        ),
        None,
    )
    if finding is None:
        raise ValueError("Demo did not find a reducible duplicate-fulfillment case")
    fixed = replay_record(finding["minimized"], "resilient")
    if any(row.status == "fail" for row in fixed.results()) or len(fixed.merchant.fulfilled) != 1:
        raise ValueError("Resilient fixture failed demo schedule")
    run["findings"] = [finding]
    run["comparison"] = record(fixed)
    run["enabled_faults"] = ["duplicate"]
    return run


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    store = Store()
    try:
        return dispatch(args, store)
    except (ValueError, KeyError, ImportError) as error:
        print(f"Configuration error: {redact(str(error))}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"I/O error: {redact(str(error))}", file=sys.stderr)
        return 3


def dispatch(args: argparse.Namespace, store: Store) -> int:
    command = args.command
    if command == "discover":
        from .integration import run_project

        data = run_project(
            args.project.resolve(),
            command,
            discovery_options={
                "authorize": args.authorize_discovery,
                "algorithm": args.algorithm,
                "seed": args.seed,
                "depth": args.depth,
                "paths": args.max_paths,
                "requests": args.max_requests,
                "faults": min(3, args.depth) if args.max_faults is None else args.max_faults,
                "replay": args.replay,
            },
        )
        json_out(data)
        statuses = {row["status"] for row in data.get("results", data.get("checks", []))}
        return 1 if "fail" in statuses else 2 if "inconclusive" in statuses or "FAIL" in statuses else 0
    if command in {"init", "doctor", "test"}:
        from .integration import initialize, run_project

        project = args.project.resolve()
        try:
            data = (
                initialize(project, args)
                if command == "init"
                else run_project(project, command, getattr(args, "stripe_event", None))
            )
        except (EOFError, KeyboardInterrupt):
            print("Setup canceled", file=sys.stderr)
            return 2
        json_out(data)
        statuses = {row["status"].lower() for row in data.get("results", data.get("checks", []))}
        return 1 if "fail" in statuses else 2 if "inconclusive" in statuses else 0
    elif command == "scenarios":
        json_out(list(SCENARIOS) if args.operation == "list" else SCENARIOS[args.id])
    elif command == "run":
        start = monotonic()
        if args.scenario in SCENARIOS:
            case = replay(SCENARIOS[args.scenario], args.merchant or "vulnerable")
        else:
            case = load_scenario(Path(args.scenario), args.merchant)
        violations = [row for row in case.results() if row.status == "fail"]
        elapsed = monotonic() - start
        result = Search(
            paths=1,
            states=1,
            replayed_actions=len(case.actions),
            failing_paths=int(bool(violations)),
            seconds=elapsed,
            first_failure_path=1 if violations else None,
            first_failure_seconds=elapsed if violations else None,
            reason="scenario_complete",
            findings=[(case, row) for row in violations],
        )
        run = report(result, Budget(paths=1), case.target, "scenario", 42)
        run["execution"] = record(case)
        store.put(run)
        json_out(run)
        return int(bool(violations))
    elif command == "explore":
        budget = Budget(
            args.depth,
            args.max_paths,
            args.max_states,
            args.seconds,
            min(3, args.depth) if args.max_faults is None else args.max_faults,
        )
        target = "vulnerable" if args.target == "merchant" else args.target
        result = explore(
            target,
            budget,
            args.algorithm,
            args.seed,
            args.stop_first,
            set(args.fault) if args.fault else None,
        )
        run = report(result, budget, target, args.algorithm, args.seed)
        run["enabled_faults"] = args.fault
        run["stop_first"] = args.stop_first
        store.put(run)
        (json_out if args.json else print_exploration)(run)
        return int(bool(run["findings"]))
    elif command in {"failures", "minimize", "reproduce", "compare", "regression"}:
        if command == "failures" and args.operation == "list":
            json_out([finding for run in store.recent(100) for finding in run["findings"]])
            return 0
        if command == "reproduce" and args.from_report:
            with args.from_report.open("rb") as handle:
                data = handle.read(16 * 1024 * 1024 + 1)
            if len(data) > 16 * 1024 * 1024:
                raise ValueError("Portable report exceeds 16 MiB")
            portable = json.loads(data)
            if (
                not isinstance(portable, dict)
                or portable.get("schema") != 1
                or portable.get("provider") != "local"
            ):
                raise ValueError("Expected a version 1 local report")
            candidates = portable.get("findings")
            if not isinstance(candidates, list):
                raise ValueError("Expected a list of findings")
            finding = next(
                (item for item in candidates if isinstance(item, dict) and item.get("id") == args.id),
                None,
            )
            if finding is None:
                raise ValueError("Finding is absent from the report")
            schedule = finding.get("minimized")
            if not isinstance(schedule, dict):
                raise ValueError("Expected a minimized execution")
            if schedule.get("target") not in TARGETS:
                raise ValueError("Invalid portable merchant target")
            actions = schedule.get("actions")
            if (
                not isinstance(actions, list)
                or len(actions) > 30
                or not all(isinstance(a, str) for a in actions)
            ):
                raise ValueError("Invalid portable action schedule")
        else:
            finding = store.get("failures", args.id)
        if command == "regression":
            print(regression(finding), end="")
        elif command == "minimize":
            json_out(finding["minimized"])
        elif command == "reproduce":
            execution = replay_record(finding["minimized"], args.target)
            json_out(record(execution))
            return int(any(row.status == "fail" for row in execution.results()))
        elif command == "compare":
            json_out({target: record(replay_record(finding["minimized"], target)) for target in TARGETS})
        else:
            json_out(finding)
    elif command in {"report", "replay"}:
        run = store.get("runs", args.id)
        if command == "report":
            print(render(run, args.format))
        else:
            cases = (
                [run["execution"]]
                if "execution" in run
                else [finding["original"] for finding in run["findings"]]
            )
            if cases:
                json_out([record(replay_record(case)) for case in cases])
            else:
                raise ValueError("No saved execution schedules in this exploration")
    elif command == "benchmark":
        measurements = benchmark(args.samples, args.paths)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(measurements, indent=2) + "\n", encoding="utf-8")
        else:
            json_out(measurements)
    elif command == "dashboard":
        import uvicorn

        if args.project:
            os.environ["FAULTLINE_INTEGRATION_PROJECT"] = str(args.project.resolve())

        uvicorn.run(
            "faultline.api:app", host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False
        )
    elif command == "verify":
        from .stripe_sandbox import verify

        evidence = verify(store, args.id, args.run_id)
        json_out(evidence)
        return 0 if evidence["status"] in {"sandbox_verified", "not_reproduced_in_sandbox"} else 4
    elif command == "demo":
        run = demo_run()
        finding = run["findings"][0]
        store.put(run)
        args.out.mkdir(parents=True, exist_ok=True)
        for format_, extension in (("json", "json"), ("markdown", "md"), ("html", "html")):
            (args.out / f"report.{extension}").write_text(render(run, format_), encoding="utf-8")
        (args.out / "test_generated.py").write_text(regression(finding), encoding="utf-8")
        print_exploration(run)
        count = len(run["comparison"]["observations"]["merchant"]["fulfilled"])
        print(f"Resilient fulfillment count: {count}. Evidence: {args.out}")
    return 0
