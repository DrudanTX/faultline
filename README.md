# Faultline

**Discover payment failures before your customers do.**

A successful payment is only half the job. The merchant still needs to record it
and fulfill the right order exactly once, even when responses disappear and events
arrive twice. Faultline explores payment schedules, checks independently observed provider and application records, and produces reproducible counterexamples. Start with the built-in sample stores or connect an authorized local Python application.

[Try the public demo](https://faultlinepayments.vercel.app/) in your browser without installing anything.
Choose **Explore Faultline** to see the recorded Stripe comparison, then **Run Discovery Demo** to simulate duplicate fulfillment.
Open **Stripe evidence** for the previously recorded sandbox comparison.

In the recorded demo, seeded exploration found **two fulfillments for one
payment**, shortened the schedule from **five operations to four**, and replayed
it against the resilient fixture, which fulfilled once. The generated pytest
assertion passes on the resilient fixture and fails on the vulnerable fixture.
See the [recorded HTML report](evidence/report.html) and [JSON evidence](evidence/report.json).

![Recorded Stripe sandbox comparison showing $99.98 versus $49.99 for one order](docs/public-demo.png)

## Quickstart

Connecting your own Python application? Use `faultline init`,
`faultline doctor`, and `faultline test` with a disposable local app. See the
[integration guide and FastAPI example](docs/PYTHON_INTEGRATION.md). For an
explicitly authorized full simulation adapter with scoped reset and verification,
`faultline discover` also runs bounded automated exploration, minimization and replay
against the connected application.

Install Python 3.12 and [uv](https://docs.astral.sh/uv/getting-started/installation/),
then run these commands from the repository root. The core demo needs no
Stripe account, credentials, Ruby, or Docker.

```sh
make setup
make demo
make dev
```

Open [127.0.0.1:8765](http://127.0.0.1:8765). On first visit, choose **Explore Faultline**, then **Run Discovery Demo**, or
open the latest saved run under **Overview**. The console reads the same SQLite evidence as the CLI and shows
expected and actual outcomes, the minimized schedule, and the causal graph.

For a native installation without uv, create an environment with
`python3.12 -m venv .venv`, activate it, and run
`python -m pip install -e '.[console,yaml,sandbox,dev]'`.
The uv installation uses the checked-in lock. The core engine itself uses only the
Python standard library; FastAPI serves the local console and the separate public demo. On macOS, use the arm64 or Intel Python build for your
machine. A loopback-published container configuration is provided under
`compose.yml`; its Docker build has not been verified on this machine.

```sh
uv run --no-sync faultline explore --target vulnerable --depth 8 --max-paths 1000 --seed 42
uv run --no-sync faultline run duplicate --merchant resilient
uv run --no-sync faultline failures list
uv run --no-sync faultline reproduce 70b58dc9d38a4dcd90030bf32cba3d78 --from-report evidence/report.json
make test
```

The first and fourth commands intentionally exit with status 1 when they confirm
a violation. Other exit codes are 0 for successful command completion, 2 for
invalid configuration, 3 for I/O failure, and 4 for blocked, awaiting, or
unsupported sandbox verification.

## Public demo

The Vercel deployment has a separate read-only entrypoint. It exposes only a fixed
500-path synthetic experiment, public assets, scenario descriptions, and historical sanitized Stripe sandbox evidence. It does
not accept application targets, credentials, webhooks, or custom experiment budgets.
Use the local console for connected application testing and genuine sandbox verification.

## Connect an application

From the application's own directory, configure a dedicated local test instance and run:

```sh
faultline init
faultline doctor
faultline test
faultline dashboard --project . --port 8766
```

The dashboard guides setup, checks connectivity, and runs the supported tests. For a full
simulation adapter with declared operations and verified scoped reset, click **Run Discovery**
to explore up to 24 operation sequences and inspect the results directly in the browser.
The equivalent CLI is `faultline discover --authorize-discovery --algorithm bfs`. The
[adapter guide](docs/PYTHON_INTEGRATION.md) covers test credentials, manual setup, supported
operations, and limits. No Stripe network access is required for discovery.

## How it works

```mermaid
flowchart LR
    Search["BFS or seeded search"] --> Schedule["Valid action schedule"]
    Schedule --> Runner["Fresh execution"]
    Runner --> Provider["Provider records"]
    Runner --> Merchant["Merchant effects"]
    Provider --> Oracle["Independent invariant checks"]
    Merchant --> Oracle
    Oracle --> Min["Replay and minimize"]
    Min --> Report["JSON, pytest, causal console"]
```

The engine implements bounded breadth-first search with canonical-state pruning
and seeded random walks. Every evaluated prefix runs in an isolated provider and
merchant fixture. Checks compare provider records with the merchant's observed
fulfillments, refund records, and order status. Chunk deletion finds a locally
minimized schedule while keeping commands valid and preserving the direction of
the observed failure.

The simulated provider supports capture, decline, idempotency, event queues, and
refunds in integer USD minor units. The runner supports duplicate delivery,
newest-first delivery, virtual delay, suppressed attempts, timeouts before or
after provider execution, and an in-memory interruption checkpoint. The resilient
fixture uses stable operation keys, duplicate-event protection, idempotent
fulfillment, and reconciliation.

## Verified results

- **Stripe sandbox.** After Faultline suppressed a successful payment response and
  retried, the vulnerable sample merchant produced two distinct $49.99 captures.
  The resilient sample merchant reused stable idempotency keys and produced one.
  Independent PaymentIntent and Charge reads confirmed all three captures as
  sandbox-only, and Faultline matched three authenticated webhooks. The comparison
  used 14 Stripe requests.
- **Pay for Rails.** In the pinned upstream Rails test app, Pay stored one
  $49.99 USD charge and retained exactly one after two sequential deliveries of
  the same sandbox event. A read-only probe matched the Charge ID, amount,
  currency, and status with Stripe. Each local delivery completed one job with
  none pending. **Pay passed this scenario. No previously unknown external defect
  was discovered.**

- **Independent FastAPI demo store.** A separate application with a catalog, cart, checkout,
  signed webhooks, and persistent orders accepted a genuine $49.99 Stripe sandbox
  payment. A repeated checkout returned the same PaymentIntent, and two locally re-signed
  deliveries produced one stored fulfillment and one recorded event. Connected simulation
  discovery explored 24 paths with BFS and 24 with seeded random search, reaching seven
  declared operations. Both runs had zero observed failures and reported 12 unsupported
  checks. A synthetic faulty-adapter regression demonstrated six-to-four-step minimization.
  [Recorded summary](evidence/connected-store-summary.json).

See the [case studies and raw evidence](docs/CASE_STUDIES.md), the
[Stripe setup guide](docs/STRIPE_SANDBOX.md), and the
[reproducible Pay test](examples/pay_rails/README.md).

## Local benchmark

Nine 500-replay samples per method on an Apple M2, macOS 26.6.2, and
CPython 3.12.16. Values below are medians.

| Method | Replays/s | Unique states | Time to first failure |
| --- | ---: | ---: | ---: |
| Predefined scenarios | 25,283 | 11 | 0.099 ms |
| Breadth-first | 24,939 | 292 | 0.354 ms |
| Seeded random | 28,491 | 179 | 0.249 ms |

All three detected five invariant categories. The fixed suite repeats known
scenarios. The searches explore valid prefixes and reach more states under the
same replay cap. See [methodology, minimization results, and raw measurements](docs/BENCHMARKS.md).

## Limitations and development

The local engine models one USD purchase at a time. Its in-memory fixtures do
not establish database durability or concurrent behavior. The Pay adapter
tests a bounded sequence and does not participate in automated exploration.
Its result does not cover refunds, fulfillment, concurrent delivery, or
production queues. The connected Python discovery mode explores declared synthetic
operations with HTTP probes and verified reset. It does not infer arbitrary
application internals or execute sandbox payments as part of discovery. Faultline
is independent of Stripe and Pay.

`make test`, `make lint`, `make typecheck`, and `make benchmark` exercise the
project locally. See [limitations](docs/LIMITATIONS.md), [contributing](CONTRIBUTING.md),
and [the security model](SECURITY.md). For a walkthrough, see the
[90-second script](DEMO.md) and [technical interview guide](ENGINEERING_GUIDE.md).
The independent demo store is supplied separately in the reviewer bundle. The core demo and tests run without it. Original code is available under the [MIT license](LICENSE).
