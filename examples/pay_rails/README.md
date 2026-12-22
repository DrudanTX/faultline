# Run the Pay for Rails integration test

Use Ruby 3.4, Bundler, and Faultline's Python `sandbox` extra. Keep the checkout and gem cache separate from your application workspace. From the Faultline root:

```sh
export FAULTLINE_PAY_CHECKOUT=/absolute/path/to/isolated/pay
git clone https://github.com/pay-rails/pay.git "$FAULTLINE_PAY_CHECKOUT"
git -C "$FAULTLINE_PAY_CHECKOUT" checkout --detach 540d8d834c3ec26feaa45b82591e385811a175db
export BUNDLE_GEMFILE="$PWD/examples/pay_rails/Gemfile"
export BUNDLE_PATH=/absolute/path/to/isolated/gems
bundle install
uv run --extra sandbox python examples/pay_rails/run.py --checkout "$FAULTLINE_PAY_CHECKOUT" --preflight
```

With `STRIPE_SECRET_KEY` set privately to a dedicated sandbox test key and
`FAULTLINE_ENABLE_SANDBOX=1`, run:

```sh
uv run --extra sandbox python examples/pay_rails/run.py \
  --checkout "$FAULTLINE_PAY_CHECKOUT" --evidence pay-evidence.json
```

The test uses Pay's upstream dummy Rails app and schema with a fresh SQLite
database. It exercises Pay's original charge method, webhook controller, and
Active Job test adapter. It verifies Stripe's capture independently, then
delivers the exact same Stripe Event twice through the in-process Rack stack.
Each local delivery has a fresh test signature. The event comes from Stripe's
sandbox API and the test does not require an inbound forwarding service.

The probe opens the merchant database in read-only mode and checks the entire
charge set for the one synthetic customer. For each delivery the test expects
one job to run within 15 seconds and leave no pending job or webhook record.
The Python client is capped at six requests. The Ruby client is capped at four
per charge or delivery invocation, with network retries disabled.
