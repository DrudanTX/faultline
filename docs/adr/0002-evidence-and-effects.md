# ADR 0002 — Verify outcomes at the provider and effect boundaries

**Accepted.** Read captured payments and completed refunds separately from
merchant order state and fulfillment effects. Represent money in integer
minor units. Group defects from observed evidence and preserve action
preconditions in every candidate replay.

An order flag alone cannot prove a business effect occurred once. A locally
observed reply also cannot prove that an ambiguous provider operation failed.
Stable provider keys, application event processing, side-effect idempotency,
and reconciliation belong to different boundaries and require different checks.
