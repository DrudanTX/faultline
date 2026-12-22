# Payment reliability case studies

## Stripe sandbox: a lost payment response and retry

Faultline replayed `order → timeout_after → charge` on both sample merchants.
Stripe successfully confirmed the first payment, then Faultline suppressed the
reply at the merchant boundary and retried. The resilient merchant reused stable
idempotency keys for creation and confirmation.

| Merchant | Independently retrieved Stripe captures | No duplicate payment invariant |
| --- | --- | --- |
| Vulnerable | Two distinct PaymentIntents and Charges, $49.99 USD each | Failed as expected (expected 1, observed 2) |
| Resilient | One PaymentIntent and Charge, $49.99 USD. The retry returned the same PaymentIntent. | Passed (expected 1, observed 1) |

Run `f1aa08fb7a4c4316941f515dbd9dd729` used 14 Stripe SDK requests. Independent
PaymentIntent and Charge reads confirmed successful captures and
`livemode=false`. Three authenticated `payment_intent.succeeded` webhooks
matched all three PaymentIntents by ID and run metadata. No real money moved.
This experiment demonstrates behavior in Faultline's sample merchants.

[Sandbox evidence with traces and invariant results](../evidence/stripe-sandbox-retry.json) ·
[Generated local regression](../evidence/test_duplicate_payment.py)

The regression uses the simulator and makes no Stripe requests. It checks the
same sequence and invariant while keeping the recorded sandbox experiment
separate.

## Pay for Rails: repeated notification preserves one charge

At Pay revision `540d8d834c3ec26feaa45b82591e385811a175db`, the stock Rails
dummy app recorded one successful **$49.99 USD** Stripe sandbox charge. A
read-only SQLite probe found the same single Charge ID, amount, currency, and
`succeeded` status after the normal payment and after each of two deliveries
of the same Stripe `payment_intent.succeeded` event. Each delivery returned
HTTP 200, completed one Active Job, and left zero pending jobs or webhook rows.

Stripe independently returned the matching sandbox PaymentIntent and Charge.
The event came from the Stripe API. The harness signed each in-process delivery
with a disposable local test secret to exercise Pay's signature verification.
Run `fe2c7912403c4226875bea828b514b78` used 12 Stripe requests, including the
check that the reused synthetic customer had no earlier PaymentIntents.

**Outcome:** Passed for one charge and sequential notification re-delivery.
Earlier setup attempts were inconclusive. The Ruby SDK's default API version
produced HTTP 400 before any PaymentIntent existed. The successful run used the
same API version as Faultline's Stripe client. Refunds, fulfillment, concurrent
delivery, ambiguous payment retries, and production queue behavior were outside
the test's scope. Pay passed the tested scenario. No previously unknown external
defect was discovered.

[Run evidence](../evidence/pay-rails-sandbox.json) ·
[Reproducible integration test](../examples/pay_rails/README.md)

## Local simulation

The flagship experiment observed one captured payment and two fulfillment
records tied to the same provider event. Its recorded counterexample is in
[the generated report](../evidence/report.html). On the protected merchant, the
second delivery left the fulfillment record count at one.

Other integration tests cover a captured payment whose response is lost and
retried under an unstable operation key, a stale decline applied after a success,
a lost delivery without recovery, an interrupted merchant write, and duplicated
refund recording. These are defects seeded in the sample fixture.

The [external compatibility review](ADAPTER_GUIDE.md) documents the candidate
selection and boundaries of the minimal adapter.
