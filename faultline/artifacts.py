"""Portable evidence, local storage, and runnable regression generation."""

import json
import os
import re
import sqlite3
from dataclasses import asdict
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any
from uuid import uuid4

from . import __version__
from .engine import FAULTS, Execution
from .search import Budget, Search, minimize


def redact(text: str) -> str:
    return re.sub(r"\b(?:(?:sk|rk)_(?:live|test)_|whsec_)[A-Za-z0-9_]+", "[redacted]", text)


def record(execution: Execution) -> dict[str, Any]:
    return {
        "target": execution.target,
        "amount": execution.merchant.amount,
        "refund_amount": execution.refund_amount,
        "actions": list(execution.actions),
        "faults": [
            {"index": i, "action": a, **asdict(FAULTS[a])}
            for i, a in enumerate(execution.actions)
            if a in FAULTS
        ],
        "observations": execution.snapshot(),
        "invariants": [asdict(row) for row in execution.results()],
        "trace": execution.trace,
    }


def report(
    result: Search[Execution], budget: Budget, target: str, algorithm: str, seed: int
) -> dict[str, Any]:
    findings = []
    known = set()
    for execution, outcome in result.findings:
        reduced = minimize(execution, outcome.id)
        signature = (outcome.id, tuple(reduced.execution.actions))
        if signature in known:
            continue
        known.add(signature)
        findings.append(
            {
                "id": uuid4().hex,
                "invariant": outcome.id,
                "family": f"{target}/{outcome.id}/{reduced.execution.actions[-1]}",
                "original": record(execution),
                "minimized": record(reduced.execution),
                "removed_indices": reduced.removed,
                "attempts": reduced.attempts,
                "minimization_budget_exhausted": reduced.budget_exhausted,
            }
        )
    return {
        "id": uuid4().hex,
        "schema": 1,
        "target_version": __version__,
        "provider": "local",
        "created_at": datetime.now(UTC).isoformat(),
        "target": target,
        "sandbox_status": "local_discovery_only",
        "algorithm": algorithm,
        "seed": seed,
        "budget": asdict(budget),
        "summary": {k: v for k, v in vars(result).items() if k != "findings"},
        "findings": findings,
    }


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or Path(os.environ.get("FAULTLINE_DB", ".faultline/runs.db"))

    def connection(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        db = sqlite3.connect(self.path)
        db.executescript("""
            CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, report TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS failures (
                id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), finding TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS failures_run ON failures(run_id);
            CREATE TABLE IF NOT EXISTS sandbox_runs (
                id TEXT PRIMARY KEY, payment_id TEXT, evidence TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sandbox_events (
                id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES sandbox_runs(id), event TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sandbox_events_run ON sandbox_events(run_id);
        """)
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def put(self, run: dict[str, Any]) -> None:
        with self.connection() as db:
            db.execute("INSERT INTO runs VALUES (?, ?)", (run["id"], json.dumps(run)))
            db.executemany(
                "INSERT INTO failures VALUES (?, ?, ?)",
                [(finding["id"], run["id"], json.dumps(finding)) for finding in run["findings"]],
            )

    def get(self, table: str, key: str) -> dict[str, Any]:
        queries = {
            "runs": "SELECT report FROM runs WHERE id = ?",
            "failures": "SELECT finding FROM failures WHERE id = ?",
            "sandbox_runs": "SELECT evidence FROM sandbox_runs WHERE id = ?",
        }
        with self.connection() as db:
            row = db.execute(queries[table], (key,)).fetchone()
        if not row:
            raise ValueError(f"Unknown {table} identifier: {key}")
        return json.loads(row[0])

    def recent(self, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT report FROM runs ORDER BY rowid DESC LIMIT ? OFFSET ?", (limit, offset)
            )
            runs = [json.loads(row[0]) for row in rows]
        return [
            {
                **run,
                "findings": [
                    {k: finding[k] for k in ("id", "invariant", "family")} for finding in run["findings"]
                ],
            }
            for run in runs
        ]

    def sandbox_result(self, run_id: str) -> dict[str, Any]:
        evidence = self.get("sandbox_runs", run_id)
        with self.connection() as db:
            rows = db.execute(
                "SELECT event FROM sandbox_events WHERE run_id = ? ORDER BY rowid", (run_id,)
            )
            evidence["authenticated_events"] = [json.loads(row[0]) for row in rows]
        return evidence

    def latest_sandbox_result(self, failure_id: str) -> dict[str, Any] | None:
        with self.connection() as db:
            row = db.execute(
                "SELECT id FROM sandbox_runs WHERE json_extract(evidence, '$.failure_id') = ? "
                "ORDER BY rowid DESC LIMIT 1",
                (failure_id,),
            ).fetchone()
        return self.sandbox_result(row[0]) if row else None


def regression(finding: dict[str, Any]) -> str:
    case = finding["minimized"]
    return (
        '"""Generated by Faultline. Run with: python -m pytest this_file.py."""\n'
        "import os\n\nfrom faultline.engine import replay\n\n\n"
        "def test_payment_behavior():\n"
        '    target = os.environ.get("FAULTLINE_TEST_TARGET", "resilient")\n'
        f"    actions = {json.dumps(case['actions'])}\n"
        f"    run = replay(actions, target, {case['amount']!r}, {case['refund_amount']!r})\n"
        f"    result = next(row for row in run.results() if row.id == {json.dumps(finding['invariant'])})\n"
        '    assert result.status == "pass", result\n'
    )


def render(run: dict[str, Any], format_: str) -> str:
    if format_ == "json":
        return json.dumps(run, indent=2)
    title = f"Faultline run {run['id']}"
    lines = [
        f"# {title}",
        "",
        f"Target: {run['target']} | provider: {run['provider']}",
        "",
        f"Exploration: {run['summary']}",
        "",
        f"Sandbox: {run['sandbox_status']}",
        "",
    ]
    for finding in run["findings"]:
        case = finding["minimized"]
        observed = next(row for row in case["invariants"] if row["id"] == finding["invariant"])
        lines.extend(
            [
                f"## {finding['invariant']}",
                "",
                f"Expected: {observed['expected']!r}. Observed: {observed['observed']!r}.",
                f"Original: {' → '.join(finding['original']['actions'])}",
                f"Minimized: {' → '.join(case['actions'])}",
                f"Minimization attempts: {finding['attempts']}",
                f"Replay: faultline reproduce {finding['id']}",
                f"Regression: faultline regression generate {finding['id']}",
                "",
                "Trace (causal parent IDs in brackets)",
                "",
            ]
        )
        lines.extend(
            f"- {node['id']}: {node['operation']} ← {node['parents']}" for node in case["trace"]
        )
        lines.extend(
            ["", "Evidence", "", "```json", json.dumps(case["observations"], indent=2), "```", ""]
        )
    markdown = "\n".join(lines)
    if format_ == "markdown":
        return markdown
    if format_ == "html":
        return (
            '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width"><title>{escape(title)}</title>'
            "<style>body{margin:3rem auto;max-width:76ch;padding:1rem;background:#171a1c;color:#ededed}"
            "pre{white-space:pre-wrap;line-height:1.55}</style>"
            f"<main><pre>{escape(markdown)}</pre></main></html>"
        )
    raise ValueError("Unknown report format")
