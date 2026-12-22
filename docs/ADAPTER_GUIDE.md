# External merchant adapter review

## Candidate shortlist

Effort is estimated from upstream source and setup docs. Pay was subsequently
tested at its pinned revision in a disposable harness. See the [case study](CASE_STUDIES.md).

| Integration | License and local test setup | What Faultline could observe | Adapter effort |
| --- | --- | --- | --- |
| [Pay for Rails](https://github.com/pay-rails/pay/tree/540d8d834c3ec26feaa45b82591e385811a175db) | MIT. [Rails test database and suite](https://github.com/pay-rails/pay/blob/540d8d834c3ec26feaa45b82591e385811a175db/README.md), [local Stripe webhook route and Active Job processing](https://github.com/pay-rails/pay/blob/540d8d834c3ec26feaa45b82591e385811a175db/docs/stripe/5_webhooks.md). | Read [Pay's local charge records](https://github.com/pay-rails/pay/blob/540d8d834c3ec26feaa45b82591e385811a175db/app/models/pay/stripe/charge.rb) by Stripe Charge ID. Compare count, amount, currency, and refund total with independent Stripe reads after the job queue drains. | **Medium.** Requires a Rails test harness, one synthetic billable customer, and a read-only database probe. No storefront needed. |
| [Solidus Stripe](https://github.com/solidusio/solidus_stripe/tree/e3bfa7c20aaa35a3274eb493d6f811d35831b46f) | [BSD-3-Clause](https://github.com/solidusio/solidus_stripe/blob/e3bfa7c20aaa35a3274eb493d6f811d35831b46f/LICENSE). [Rails sandbox, generated test app, and local webhook forwarding](https://github.com/solidusio/solidus_stripe#development). | Correlate Solidus order and payment states, capture and refund amounts, and shipment or fulfillment records with Stripe IDs. Define the difference between authorization and capture before asserting payment completion. | **High.** Requires store, checkout, and payment-method fixtures. Best candidate when the demo needs an order lifecycle. |
| [Stripe accept-a-payment, Python Payment Element](https://github.com/stripe-samples/accept-a-payment/tree/a435916227b8faec2f9f6d5069844d03c4531852) | [MIT](https://github.com/stripe-samples/accept-a-payment/blob/a435916227b8faec2f9f6d5069844d03c4531852/LICENSE). [Local Flask and test-key setup](https://github.com/stripe-samples/accept-a-payment/blob/main/payment-element/server/python/README.md). | Observe [PaymentIntent creation and webhook handling](https://github.com/stripe-samples/accept-a-payment/blob/a435916227b8faec2f9f6d5069844d03c4531852/payment-element/server/python/server.py). The sample logs successful payments and has no durable order ledger or fulfillment record to compare. | **Low** for an HTTP smoke test. Limited value for proving merchant state correctness. |

## Adapter fit

The current adapter boundary is sufficient for the built-in Stripe verification, but too narrow for these integrations. `ChargeProvider` opens only creation and confirmation. `Execution` constructs its own sample merchant and simulator, reads their fields for action preconditions and state hashing, and passes a concrete `Merchant` to the oracle. A Rails billing integration has durable charge rows and job state, but it may have neither a local order nor fulfillment.

Smallest useful changes for a later implementation:

- Inject a target factory that creates a fresh, scoped fixture per replay. Declare supported actions, required credentials, and whether the adapter can control or observe an application checkpoint.
- Read a typed merchant snapshot independently of a provider snapshot. Use a logical purchase ID and provider IDs to correlate records. Mark absent fields and unsupported invariants explicitly. A Stripe charge is not evidence of fulfillment.
- Represent asynchronous settling explicitly. Give adapters a bounded way to drain jobs or report pending work. Disable state-hash pruning for a target until its observable snapshot and pending work support safe equivalence.
- Keep the provider independent of the merchant. Restrict any HTTP adapter to an authorized loopback test instance. Preserve Stripe signature verification and keep application-specific setup and probes out of the scheduler and dashboard.

## Recommended first demonstration

Use **Pay for Rails** in an authorized disposable harness with a synthetic customer, isolated database and worker, and a dedicated Stripe sandbox. Start with a single successful test payment and bounded webhook re-delivery. Once processing settles, independently compare Stripe's capture with the number of Pay charge records for that exact Charge ID and assert amount and currency agreement. This demonstrates merchant-side reconciliation without inventing an order or fulfillment surface. Report the observed outcome as confirmation or a failure, without assuming Pay has a bug. Leave timeout-after-capture and refunds for follow-up once the harness can observe those boundaries.

The completed harness uses the separate `PaymentApplication` contract for
charging, observing, and delivering and settling a notification. It does not
plug into the built-in exploration scheduler.
