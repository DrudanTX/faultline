# A four-operation payment counterexample

```sh
make setup
make demo
uv run --no-sync pytest -q .faultline/demo/test_generated.py
FAULTLINE_TEST_TARGET=vulnerable uv run --no-sync pytest -q .faultline/demo/test_generated.py
make dev
```

The final pytest invocation intentionally fails before the dashboard starts.
The demo explores 500 prefixes with seed 42 and duplicate delivery enabled.
It does not supply the engine with the failing sequence. The recorded run
observed two fulfillments and removed one operation. The generated regression
then checked the actual event-side-effect count on both fixtures.

Open [127.0.0.1:8765](http://127.0.0.1:8765), choose **Skip introduction** if
the walkthrough appears, and click **Run Discovery Demo**. The results
show both merchants. Read the chronological timeline. Open **Technical evidence → Causal execution graph** and select **Same event delivered again** to inspect the causal path. Open **Run details and exports** for JSON
or HTML.

## 90-second script

- **0:00–0:20 — Start the demo.** “A customer can pay once and receive two
  shipments. Faultline searches payment schedules and checks what the
  provider and merchant actually recorded.” Click **Run Discovery Demo**.
- **0:20–0:50 — Read the result.** “The provider captured once. The vulnerable
  merchant fulfilled twice. Both deliveries used the same event ID. Removing
  an inspection step left a four-operation reproduction.” Open the timeline and minimization panel.
- **0:50–1:10 — Compare.** “The resilient merchant fulfilled once on the same
  schedule. The generated test asserts that outcome, so the vulnerable fixture
  fails and the resilient fixture passes.” Show the comparison and pytest link.
- **1:10–1:30 — Close with independent evidence.** “In Stripe's sandbox, the
  lost-response retry produced two captures on the vulnerable merchant and one
  with stable keys. Pay for Rails passed its tested delivery scenario. The
  independent FastAPI store showed no failures across 24 breadth-first and
  24 seeded random paths. Twelve checks were unsupported in each run. These bounded runs discovered no previously unknown external defect.”

## Five-minute walkthrough

1. Explain why the event ID and the delivery ID differ.
2. Show what actions are enabled after an order, a capture, and a delivery.
3. Compare breadth-first search with a seed-driven random walk.
4. Inspect the provider and merchant records. One capture and two side effects
   identify an application-level discrepancy.
5. Trace the event to both deliveries. Explain how minimization checks each
   deletion by running from scratch.
6. Execute the generated test against both fixtures. Explain why an idempotent
   consumer and stable keys solve different parts of the problem.
7. Show the saved [Stripe and Pay case studies](docs/CASE_STUDIES.md). Explain
   what sandbox replay and the read-only Pay probe verify.

If a terminal reports exit 1 on the flawed fixture, inspect the assertion output.
If port 8765 is in use, run `uv run --no-sync faultline dashboard --port 8766`.
Use the repository root for both CLI and API commands so they use the same database.
