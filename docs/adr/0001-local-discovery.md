# ADR 0001 — Separate discovery from sandbox verification

**Accepted.** Execute the search in a synthetic provider and reset the entire
fixture for each candidate. Use a dedicated Stripe sandbox only to verify a
small representative counterexample.

Concrete replay makes state isolation easy to check, at the cost of repeating
common prefixes. A symbolic-only engine would be faster but could report
predictions that the fixture never exhibits. Exploring directly against a
sandbox would introduce network scheduling, API limits, and test object churn.
We report local and sandbox evidence separately.
