# Architecture and state machine

The package has six boundaries.

| Boundary | Implementation | Responsibility |
| --- | --- | --- |
| Provider | `provider.py` | Payment, refund, and event facts in integer minor units |
| Merchant | `merchant.py` | Order state, idempotency decisions, observed effects |
| Scheduler | `engine.py` | Action preconditions, deterministic faults, causal trace |
| Verification | `invariants.py` | Expected versus observed results and evidence IDs |
| Exploration | `search.py` | Budgeted enumeration, sampled paths, minimization |
| Delivery | `cli.py`, `api.py`, `artifacts.py` | SQLite, local console, reports, generated pytest |

## State and transitions

| Operation | Preconditions | Observable effect |
| --- | --- | --- |
| Order | No order | Create the fixture's single logical purchase |
| Charge or decline | An order with no attempt, or retry allowed | Confirm a new or idempotently reused provider payment |
| Timeout before / after | Same as charge | Set retry allowed. After-execution timeout also produces provider state and event |
| Deliver / interrupt | Queue head is ready, and interrupt requires a success event | Deliver the event ID with a new delivery ID. Interrupt crosses a fixture checkpoint |
| Duplicate | A prior delivery exists | Replay that event through a distinct delivery |
| Delay / drop | Queue head is ready | Move readiness forward or suppress one attempt |
| Reorder | Multiple events pending and newest is ready | Deliver newest event first |
| Refund | At least one capture and no prior refund | Create one partial or full refund for the first capture |
| Reconcile | Capture exists and current state has not converged | Read provider facts through the recovery boundary |
| Inspect | Order exists | Advance logical time without mutating financial state |

Provider state is per execution. Merchant writes and fulfillment effects are
observed in separate fields. On a resilient interruption the in-memory model
applies neither write, so reconciliation can later apply both. A SQL
transaction or an external shipping system has separate failure boundaries
that need integration testing.

## Evidence model

SQLite stores a complete versioned report per run and indexed failure records.
Separate sandbox tables keep normalized sandbox runs and authenticated webhook
events. A transaction commits a local report and its findings together.
Trace edges represent actual input dependencies such as an event produced by a
charge, or a repeat delivery referring back to its original delivery. Unrelated
events can share a logical tick or causal ancestor. Tick numbers are logical time.

## Decisions

- Use concrete replay of every candidate because copying arbitrary application
  state would risk hiding durable side effects.
- Keep provider and merchant observations separate because a merchant may
  misreport an operation after losing a reply.
- Keep discovery local because search needs thousands of fast, isolated runs.
  Verify a small selected example in a real test account.
- Use event-ID deduplication, operation keys, and idempotent fulfillment
  separately. A second payment and a repeated delivery are different events.
- Make recovery explicit so a pending delivery does not immediately count as
  an application failure.
- Use SQLite for local evidence and a process-local simulator to ship a
  reproducible first implementation. A durable merchant requires its own
  storage schema and migration path.
