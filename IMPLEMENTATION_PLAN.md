# Milestones

- [x] Execute isolated local provider and merchant workflows.
- [x] Explore, minimize, persist, reproduce, and generate regressions.
- [x] Implement a guarded sandbox verification path and exercise signature guards locally.
- [x] Verify genuine sandbox payment retry. Two distinct captures on vulnerable,
  one on resilient, and three authenticated events. [Case study](docs/CASE_STUDIES.md).
- [x] Add timeouts, reorder, delay, interruption, refunds, and reconciliation.
- [ ] Integrate a real local merchant adapter and expand concurrency and database fault coverage.
- [x] Demonstrate Pay for Rails charge reconciliation and repeated notification
  handling against genuine Stripe sandbox records. [Case study](docs/CASE_STUDIES.md).
- [x] Expose observed runs, evidence, and causal traces through a local console.
- [x] Add Python integration setup, local validation, and a verified FastAPI
  reference workflow without credentials. [Integration guide](docs/PYTHON_INTEGRATION.md).
- [x] Benchmark the engine and document the tested local workflows.
- [ ] Finish production release verification and publish only when authorized.

## Architecture

The search model controls which commands may be issued. Each candidate starts
with a fresh simulator and sample merchant. Provider state and fulfillment
records are read independently by the oracle. A finding includes the
observed evidence, and minimization reruns candidates against the same oracle.
The CLI and console consume the same evidence artifacts.

## Verification record

- Release review on CPython 3.12.16 and Apple M2. A fresh unpack passed locked
  setup, lint, type checking, the demo, 35 local pytest cases, and the Playwright
  console test. The separate credentialed Stripe test was deselected.
- The Pay harness preflight passed with zero Stripe requests. The credentialed
  Stripe and Pay evidence was preserved without rerunning the experiments.
- A review of release files found no matching credential values, private key
  strings, local home paths, email literals, or broken relative Markdown links.
  Runtime caches, the local database, and the private `.env` are excluded.
- Ruff lint and format checks, mypy, and the Playwright console workflow were run locally.
- The demo ran 500 prefixes, found duplicate fulfillment, and reduced a
  five-operation case to four while preserving the two observed effects. The
  protected fixture produced one fulfillment with the minimized schedule.
- The benchmark used five seeds and 300 replays per sample.
- The release benchmark used nine samples per method and 500 replays per sample.
  [Methodology and results](docs/BENCHMARKS.md).
- Docker CLI was present, but its daemon was unavailable. CI workflows are
  authored and have not been run remotely.
- The source archive passed integrity checks. A fresh unpack passed locked
  dependency installation, the demo, the YAML refund scenario, and the
  Python suite. A separate wheel build included the console assets.

- Console visual polish simplified panel styling, strengthened outcome contrast,
  and enlarged causal nodes with red fault edges. The local browser regression
  passed in Chrome, and pytest reported 52 passed and one skipped.

- Connected Python discovery reuses bounded BFS, seeded random exploration and
  counterexample minimization with scoped reset, signed synthetic events, and
  read-only application observations. The independent demo store passed its
  tested paths, and a synthetic faulty adapter regression confirmed reduction
  from six operations to four. No Stripe requests were made.

- Beginner-facing console adds guided demo and connection workflows, scenario
  explanations, chronological simulated failure timelines, expected/actual
  capture totals and contextual potential fixes. The causal graph, replay and
  raw evidence remain accessible through technical disclosure. Existing APIs
  and verified records were unchanged. Browser coverage includes a real local
  connection, unsupported outcome rendering, and a narrow-screen layout.

- The connected dashboard exposes bounded simulation discovery through an explicit Run Discovery button, using the existing worker and shared API job guard.

- Connected failure reports now offer a sanitized, copyable LLM repair prompt with bounded observations and minimized replay commands. Unsupported-only passing runs do not offer a repair prompt.

- Added a separate public, read-only synthetic demo entrypoint for Vercel. Local operator routes and security restrictions remain unchanged.

## Next implementation task

The first external integration is complete for a disposable Pay test harness.
A further application adapter, concurrency testing, and a transactional outbox
remain separate milestones. See the [adapter review](docs/ADAPTER_GUIDE.md).

A third-party adapter, the Next.js console and background jobs, and a
standalone presentation deck remain unfinished. DEMO.md contains a timed
presentation script and technical walkthrough.

## Console experience review

- Audited the rendered local and public dashboards, including sample discovery,
  merchant comparison, causal graph inspection, and connected demo-store tests.
- Reorganized the frontend into focused views with a shared navigation system,
  outcome comparisons, clearer execution states, recent-run metrics, and
  collapsible connection diagnostics. The public build retains historical
  Stripe evidence and its fixed simulation-only interface.
- Verified in isolated browser tests and with the existing Python regression
  suite. No additional Stripe payments or changes to verified evidence.

- Added a first-visit, six-step interactive introduction and a continuous
  single-page dashboard with section navigation. The walkthrough explains a
  normal purchase, a synthetic duplicate charge, and the available testing
  modes. Its experiment calls the existing demo endpoint and displays actual
  findings, expected/actual observations and replay evidence. Completion is
  stored in the browser. The original palette and sandbox restrictions remain.
  Browser coverage exercises all six steps at 1280×800, 1440×900 and 1920×1080.
