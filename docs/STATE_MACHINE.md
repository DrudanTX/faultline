# State machine reference

The [transition table](ARCHITECTURE.md#state-and-transitions) describes the
enabled operations. The provider's payment state lives separately from merchant
order status. A provider capture can therefore exist while the order is pending.
This distinction is necessary to model the gap between payment and delivery.

The provider goes from `requires_confirmation` to `failed` or `succeeded`.
The simulation permits a previously failed intent to succeed upon another
confirmation. A successful intent stays successful. Local refunds attach to a
captured intent and leave its original capture intact. The refund balance is
the capture minus completed refunds.

The merchant moves from `pending` to `paid` or `failed` after processing a
notification. A resilient merchant prevents late declines from reversing a
known paid order. A fulfillment is a record of a side effect, independent of
the order status field. Running reconciliation checks the provider's event
history and opens the oracle's convergence boundary.
