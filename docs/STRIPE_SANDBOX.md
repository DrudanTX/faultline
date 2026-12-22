# Stripe sandbox verification

The sandbox path uses the official Stripe Python SDK pinned by `uv.lock`. The
default Stripe API version is the version selected by that SDK. Set
`STRIPE_API_VERSION` to override it. Faultline records the actual selection.
Consult [Stripe testing](https://docs.stripe.com/testing),
[sandbox isolation](https://docs.stripe.com/sandboxes),
[webhook signatures](https://docs.stripe.com/webhooks), and
[idempotent requests](https://docs.stripe.com/api/idempotent_requests).

## Configure the local environment

In the repository root, run `umask 077`, `test -e .env || cp .env.example .env`,
and `chmod 600 .env`. Confirm Git ignores it with `git check-ignore .env`.
Open it locally in your editor. Use the sandbox account picker to obtain a test
secret key for a dedicated sandbox. The verifier rejects live keys. If using a
restricted test key, grant PaymentIntent read/write and Charge read access.

Sign in to the Stripe CLI for the same sandbox and start:

```sh
stripe listen --events payment_intent.succeeded \
  --forward-to http://127.0.0.1:8765/webhooks/stripe
```

Copy the listener's signing secret into `.env`. Keep the listener running.
Fill `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET` locally, set
`FAULTLINE_ENABLE_SANDBOX=1`, and keep the request budget at 14 for the
retry comparison. Avoid putting credentials in chat, command history, or Git.
In both the dashboard and verification shells, from the project root, load
the file with `set -a; source ./.env; set +a`. Start or restart the dashboard
after loading it and use the same `FAULTLINE_DB` for both processes.

## Verify duplicate payment after a lost response

Run a small local exploration to find a `no_duplicate_payment` counterexample:

```sh
uv run faultline explore --target vulnerable --depth 4 --max-paths 100 --fault timeout_after
uv run faultline verify FAILURE_ID --mode sandbox
```

Choose the finding minimized to `order → timeout_after → charge`. The
verifier sends the same schedule through the vulnerable and resilient merchant
charge paths. It independently retrieves each unique PaymentIntent and Charge,
checks the captured amount and currency, and saves both traces. It makes at most
14 SDK requests per comparison and uses the documented test payment method only.
Webhooks are authenticated and recorded separately. The capture verdict comes
from the Stripe API reads, so it can finish before webhook delivery.

Open the same finding and expand **Stripe sandbox verification** in Faultline.
Use **Refresh sandbox results** to show newly received events, or use
`uv run faultline verify --run-id SANDBOX_RUN_ID` to read saved JSON evidence.

## Verify duplicate webhook delivery

1. Select an isolated sandbox and configure the Stripe CLI to forward sandbox
   events to the app. Start `stripe listen --events payment_intent.succeeded
   --forward-to http://127.0.0.1:8765/webhooks/stripe`.
2. Export the sandbox secret key and CLI signing secret into the shell that
   launches Faultline. Set `FAULTLINE_ENABLE_SANDBOX=1`. The app does not
   automatically source `.env`. Keep secrets out of history and Git.
3. Start `uv run faultline dashboard` and keep the listener running.
4. After `make demo`, get the duplicate event failure ID printed in its output.
   Run `uv run faultline verify FAILURE_ID --mode sandbox` in the same project
   directory with the sandbox environment variables set.
5. After event arrival, run `uv run faultline verify --run-id SANDBOX_RUN_ID`.
   This evaluates the stored authenticated event twice through the fixture's
   internal delivery path. The second delivery is an internal replay, with no
   implication that Stripe sent it twice.

The first stage makes four bounded SDK calls to create and confirm a test
PaymentIntent, retrieve it independently, and verify its captured Charge.
The SDK checks also support full and partial refunds and Event retrieval.
The webhook signing path only accepts the supported PaymentIntent success event
for the recorded run and payment ID. Tests with genuine Stripe infrastructure
are skipped without a dedicated sandbox key and explicit opt-in. The local signed
webhook fixture is synthetic evidence.
