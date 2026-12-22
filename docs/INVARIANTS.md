# Financial invariants

The oracle reads provider snapshots and separately recorded merchant effects.
It never asks the merchant whether a test passed. All amounts are integer
minor units. USD is the modeled currency.

- **Exactly once fulfillment** expects one side effect for a paid logical
  purchase and zero for unpaid work. A missing effect remains pending until recovery.
- **Event idempotency** counts fulfillment effects per original event, independent
  of delivery count.
- **No duplicate payment** checks that only one successful provider payment exists
  for the logical purchase.
- **Amount consistency** matches capture amount and currency against the order.
- **Refund consistency** compares multisets of completed refund IDs and amounts.
  A duplicate merchant record fails immediately. A missing record is pending
  until recovery.
- **Refund bounds** checks that completed refunds do not exceed a capture.
- **Valid paid state** catches stale changes that reverse paid status after
  fulfillment or recovery.

Each result records its status, expected value, observed value, and evidence IDs.
Property tests exercise the oracle with many valid schedules, alongside explicit
assertions for known failures. A passing bounded run means only that the checks
found no violations on those evaluated schedules.
