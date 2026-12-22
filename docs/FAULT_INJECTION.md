# Fault injection

Fault entries identify a controlled checkpoint and describe the behavior. The
runner's dispatch and preconditions currently implement the behavior. Every fault
is reproducible from the ordered action list and local initial values.

- `duplicate` delivers the most recently delivered event again with a separate
  delivery ID. The event's provider ID is unchanged.
- `reorder` delivers the newest ready entry instead of going through the
  queue head.
- `delay` postpones the head by two intervening scheduler ticks.
- `drop` suppresses one queued attempt. Recovery can still see the provider event.
- `timeout_before` makes the merchant eligible to retry without creating a provider record.
- `timeout_after` captures and makes the merchant eligible to retry without
  recording the response locally.
- `interrupt` visits an instrumented checkpoint after a captured event reaches the merchant.
- `decline` requests a synthetic provider decline.

Thread races, database faults, arbitrary fault plugins, and per-event scheduling
parameters remain future work. Invalid Stripe signatures are tested against the
webhook authentication boundary using a locally signed fixture.
