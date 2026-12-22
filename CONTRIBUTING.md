# Contributing

Run `make setup` and `make lint typecheck test`. Document changes to the action
preconditions and state equivalence whenever a new fault changes future behavior.
Add tests that distinguish the broken observation from the repaired outcome.
Keep generated evidence synthetic. Stripe tests require separate opt-in.

The browser suite uses `npm ci`, `npx playwright install chromium`, and
`npm run test:browser`. A system Chrome can be selected with
`CHROME_CHANNEL=chrome`. Set `FAULTLINE_BIN` if your Python environment lives
outside `.venv`.
