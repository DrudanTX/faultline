# Connect a local Python application

Run from the Faultline source root with Python 3.12. The complete reference
uses local simulation and a temporary SQLite database.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[console]'
export FAULTLINE_REFERENCE_ISOLATED=1
export FAULTLINE_TEST_WEBHOOK_SECRET="whsec_$(python -c 'import secrets; print(secrets.token_hex(24))')"
uvicorn reference:app --app-dir examples/fastapi_integration --host 127.0.0.1 --port 8000 &
REF_PID=$!

faultline init --project examples/fastapi_integration --yes --authorize-local \
  --framework fastapi --address http://127.0.0.1:8000 --webhook /webhooks/stripe --level full
cp examples/fastapi_integration/reference_hooks.py examples/fastapi_integration/faultline_adapter.py
faultline doctor --project examples/fastapi_integration
faultline test --project examples/fastapi_integration
# Optional, while the reference app is running:
faultline dashboard --project examples/fastapi_integration
# Stop the reference application when finished:
kill "$REF_PID"
```

The copy command replaces only the stub you just generated. On repeat runs
reuse your files or start from a clean example directory. `init` refuses to
overwrite existing integration files. The private JSON report is saved under
the application directory's `.faultline/`.

In a fresh source extract on Apple M2, a scripted run took **2.40 seconds**
from cached dependency installation through boot, seven wizard answers, one
copy of the bundled 35-line adapter, and the completed report. This is elapsed
machine time with prefilled answers, not a measured human setup time or a
cold download estimate. The reference required no handwritten glue.
[Recorded simulation report](../evidence/python-integration.json)

## Connect your own test app

1. Start a disposable instance on loopback. Provide a health route returning
   HTTP 200 and `X-Faultline-Test-Mode: isolated`. Provide a Stripe-style
   webhook receiver with its own test signing secret. Never use the isolation
   header for a production-backed instance.
2. Run `faultline init` inside the project. Review the static hints and confirm
   the framework, address, routes, test mode, inspection level, and local
   authorization. FastAPI, Flask, and Django detection is advisory. FastAPI has
   the verified example. The generated `faultline.yaml` uses JSON-compatible
   YAML. It contains settings only; keep keys in environment variables.
3. **Basic** checks HTTP acceptance of payment-success notifications and repeat
   deliveries. **Full** uses trusted Python hooks for synthetic order and
   payment setup, plus optional probes. See the
   [complete reference app](../examples/fastapi_integration/reference.py)
   and [reference hooks](../examples/fastapi_integration/reference_hooks.py).
4. Run `faultline doctor` and `faultline test`. Doctor checks the health
   marker, probes method metadata with OPTIONS, and inspects hook signatures.
   It does not import the adapter, deliver a webhook, or call Stripe.
5. Read the report. **Pass** and **fail** describe observed checks.
   **Unsupported** means a check has no applicable hook or scenario.
   **Inconclusive** means execution or observation could not complete.

When a connected check fails or cannot be verified, **Copy for LLM** creates a
reviewable repair prompt with the affected check, normalized observations where
available, and the minimized sequence for confirmed discovery findings. The
prompt excludes credentials, application paths, identifiers and raw payloads.
Review the text before sharing it with an external assistant.

Full mode sends the same synthetic event twice and checks any configured
payment record, order status, fulfillment count, and refund balance after
each delivery. It does not execute a refund or test recovery or concurrency.
The existing exploration and minimization commands remain available separately.

## Sandbox and trust boundary

For an existing Stripe sandbox event, select basic and sandbox, install
`.[sandbox]`, set `FAULTLINE_ENABLE_SANDBOX=1` and a sandbox-only
`STRIPE_SECRET_KEY`, and run `faultline test --stripe-event evt_…`. Faultline
makes one Stripe read for the event you explicitly select, then re-signs
local deliveries with `FAULTLINE_TEST_WEBHOOK_SECRET`. No payment is created
and HTTP acceptance cannot prove application side effects.

The supplied HTTP client accepts only explicit loopback addresses, does not
use proxies, rejects redirects, and caps requests. The isolation marker is
an operator assertion. Faultline cannot prove the target has no connection
to production. Adapter Python is trusted and can act with the operator's
privileges. Use read-only credentials for probes. The reference probe opens
its temporary SQLite database with `mode=ro`.

## Connected automated discovery

For a reviewed Python adapter, full simulation mode can also explore connected
application behavior. Discovery is an explicit operation. After checking a compatible connection in the dashboard, click **Run Discovery** to authorize the bounded search and view its results. The CLI also supports:

```sh
faultline discover --project PATH --authorize-discovery --algorithm bfs
faultline discover --project PATH --authorize-discovery --algorithm random --seed 42
faultline discover --project PATH --authorize-discovery --replay order charge deliver duplicate
```

Use the same `init` and `doctor` setup. The isolated instance must additionally
return `X-Faultline-Discovery: scoped-reset` on its health route, configure the
private `FAULTLINE_TEST_WEBHOOK_SECRET`, and implement these trusted hooks:

```python
DISCOVERY_OPERATIONS = ("order", "charge", "deliver", "duplicate", "inspect", "delay", "drop")


def reset(client: TestClient, order: TestOrder) -> None: ...
def reset_verified(client: ReadClient, order: TestOrder) -> bool: ...
```

The literal operation declaration may select a subset containing `order`,
`charge`, and `deliver`. `create_order` and `start_payment` remain the existing
setup hooks. Reset must delete only the specified synthetic order and its
associated test effects, and the GET-only verification must establish that
these records are absent. Do not implement a database-wide reset. The target
must use an isolated synthetic provider and no production-backed resources.

`order` and `charge` call the setup hooks. `deliver` sends a signed synthetic
success notification derived from the local provider. `duplicate` repeats that
same event ID. `delay` postpones delivery by one intervening logical operation,
`drop` suppresses the queued notification, and `inspect` advances logical time
without a mutation. The engine observes every evaluated prefix after replay;
missing effects before successful delivery are pending. State probes use the
existing read-only hooks for payment-record agreement, order status and
fulfillment count. Captured payment counts, per-event fulfillment attribution,
refunds, request timeouts, recovery, reordering and concurrent deliveries lack
app-specific instrumentation and are reported as unsupported. A missing probe
is unsupported as well.

The existing BFS, seeded random search, and deletion-based minimizer execute
fresh scoped replays. Each starts with a verified reset and ends with verified
cleanup. Observed state keys are counted but never used for pruning because
external application internals may be hidden. Failures are confirmed by a fresh
replay of the reduced sequence; a failure that cannot be confirmed within the
remaining budget is inconclusive. Use `--replay` for an exact saved schedule.
The report is written privately under `.faultline/discovery-*.json`.

The CLI accepts depth 1–8, 1–24 exploration paths, 24–512 total HTTP requests,
up to 32 replay attempts (including minimization and confirmation), a 12-second
experiment deadline and the existing 25-second hard worker limit. Requests are
sequential, with one-second socket timeouts, scoped per-replay request limits
and a reserved cleanup allowance. Unix project-level locking prevents two
connected discovery workers from executing concurrently in the same project.
If reset, time, or a request fails, further discovery stops or is inconclusive.
A hard process termination can leave an unfinished fixture for the operator to
reconcile. This remains a trusted single-operator workflow.

Discovery rejects sandbox mode, a live Stripe key, and sandbox verification
opt-in before any app mutation; it drops Stripe credentials from the worker
before importing its trusted adapter. There are no Stripe requests in this
mode. Genuine Stripe sandbox event replay remains the separate `test` workflow.
