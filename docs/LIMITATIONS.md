# Limits of this implementation

- Only one synthetic USD purchase per run. The simulator models a small
  payment and refund subset with deterministic logical time.
- The resilient merchant is an in-memory implementation. It does not model
  PostgreSQL constraints, a transactional outbox, durable recovery across
  process restart, or real parallel workers.
- Search considers only the implemented operations and bounded budgets. Trace
  visualization shows saved failure executions rather than the entire search tree.
- The FastAPI console uses synchronous requests and a single exploration slot.
  Cancellation, SSE, a persistent job queue, and a Next.js dashboard are open.
- Stripe sandbox verification covers selected payment and webhook cases. The
  Pay harness verifies sequential charge reconciliation in a disposable Rails
  test app. It does not extend the simulator's discovery scheduler.
- SQLite is the only implemented evidence backend. The machine used for
  verification did not have a running Docker daemon.
