# Counterexample minimization

Start with an observed violation, its schedule, and a replay strategy. Try
removing chunks of the schedule. Replay each candidate through normal
preconditions with the same target and monetary values. Keep a deletion only
when the same invariant fails in the same direction. When deleting large
chunks no longer works, halve the chunk size toward single actions.

The [recorded demo](../evidence/report.md) removes an inspection step.
Deleting the provider capture, either delivery, or the order does not yield
the same valid failure. The test asserts the protected outcome, so applying
the schedule to the flawed fixture makes pytest fail for the relevant effect.

Reports retain original indices of removed actions, both execution schedules,
and the attempt count. A bounded result is locally minimized. Its minimality
does not extend to changing arguments, substituting operations, or rearranging
actions.
