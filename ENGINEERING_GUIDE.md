# Engineering guide for the project owner

Faultline tests the parts of a payment workflow that a merchant controls.
Imagine paying once and receiving two shipments. The payment provider may have
done everything correctly. The merchant may have read the same payment
notification twice and shipped twice. Faultline recreates that class of failure
locally and records why its check failed.

## Follow one execution

Start with `faultline/engine.py`. `Execution.enabled` describes the commands
available in the current state. `Execution.step` runs one command, updates its
queue, and records evidence. `LocalProvider.confirm` produces a provider event.
`Merchant.deliver` consumes it and records the fulfillment. The provider event
ID stays the same when delivered again. A delivery gets its own ID even when
the underlying notification is identical.

Read `faultline/invariants.py` next. The verifier sees the provider's capture
and the fixture's fulfillment records independently. If the same event
caused two fulfillment effects, the observed maximum per event is two. The
check expects one. The verifier has no special case for a target named
`vulnerable`.

Finally, follow `faultline/search.py`. Search asks for the available operations,
replays a candidate, and runs the invariant checks. Minimization asks whether
the same check fails after removing chunks. `faultline/artifacts.py` writes the
trace, observations, and pytest source. `faultline/api.py` serves the same
results over HTTP. The console uses the browser's fetch API and displays trace
parents instead of assuming that adjacent events are causally related.

## Practice questions

1. **What does Faultline test?** Payment-integrating application behavior under
   controlled delivery and request faults.
2. **What is a webhook?** An HTTP callback carrying a provider event to an
   application.
3. **What is a PaymentIntent?** A Stripe object tracking a payment workflow
   through its state transitions.
4. **How does a PaymentIntent differ from a Charge?** The intent tracks the
   workflow. The Charge provides information about a payment attempt and
   recorded capture.
5. **What is a distributed system here?** The provider, merchant, and fulfillment
   consumer can change state independently and communicate over lossy boundaries.
6. **What makes a timeout ambiguous?** The caller may lose the response after
   the provider has already committed the operation.
7. **What is an idempotency key?** A stable token identifying a logical request
   so retries can reuse its result.
8. **Why do operation and event IDs solve different problems?** A request key
   prevents repeating a financial operation. An event ID helps a merchant
   recognize repeated notification processing.
9. **Why use integer minor units?** They preserve exact money arithmetic for the
   defined currency and amount scale.
10. **What is fault injection?** A controlled interruption or variation at an
    application boundary, such as losing a response after capture.
11. **What is a race condition?** A result changes depending on the ordering
    of overlapping actions. The current runner models serial schedules.
12. **What is a state machine?** A current state, a set of legal actions, and
    rules defining what each action changes.
13. **Why enforce preconditions?** A duplicate delivery requires an existing
    delivery. Invalid schedules would otherwise distort the findings.
14. **Why breadth first?** It gives shorter valid prefixes priority, making
    early observations easier to explain.
15. **Why random search too?** Breadth-first branching can exhaust the budget
    before reaching deeper schedules. A seeded walk samples deeper paths.
16. **What makes two states equivalent?** Future legal actions and oracle
    results agree under the model. The key includes pending work and effects.
17. **What does the seed reproduce?** The random action choices, given the same
    configuration and execution budget. Time limits can truncate the sequence.
18. **Why create fresh state?** This isolates candidates and keeps a previous
    run's effects from influencing a later check.
19. **What does Hypothesis add?** It samples combinations and shrinks inputs
    to smaller examples when an assertion fails.
20. **What does delta debugging remove?** It tries deleting chunks of actions
    and keeps reductions only when a fresh replay preserves the violation.
21. **Is the result globally shortest?** The algorithm tries deletions within
    a budget. Substitutions and alternative action orders may be shorter.
22. **Why distinguish pending results?** Payment state can be correct while a
    valid fulfillment notification is still queued.
23. **How do we know a replay failed?** The same independently observed
    invariant records the incorrect result after re-execution.
24. **What does event deduplication miss?** Separate events can relate to the
    same business operation. Provider keys and idempotent effects matter too.
25. **How would durable fulfillment work?** An atomic merchant transaction can
    record changes and an outbox record. The external consumer still needs a
    durable deduplication key for effectively-once behavior.
26. **What is stored in SQLite?** Versioned run reports, indexed findings, and
    sandbox webhook/run metadata. Merchant execution state remains in memory.
27. **Why capture real Stripe data separately?** Provider behavior and webhook
    timing differ from a simulator. A dedicated test run can verify selected
    behavior while keeping search local.
28. **How does the app trust a Stripe event?** It verifies the original request
    bytes and signature, rejects live events, and checks run association.
29. **What proves causality in the graph?** An explicit runtime dependency, such
    as the provider event that a delivery uses.
30. **What is the strongest current result?** The generated regression catches
    duplicate effects on the flawed fixture and passes on the protected fixture
    using the same minimized four-operation sequence.

## Hands-on ownership

- Run the demo without looking at the saved trace, predict the fulfillment
  counts, then check your prediction against the output.
- Add a convergence assertion for interrupted refunds and write a failing test
  before changing the fixture.
- Change the state hash to omit the queue in a temporary branch. Add a test
  demonstrating why that unsafe merge loses a useful search branch.
- Design and implement a durable idempotent fulfillment consumer with a
  Postgres test that coordinates two workers at an explicit barrier.

## Questions from an external reviewer

- **How did you prove there were two captures?** The sandbox verifier made
  independent PaymentIntent and Charge reads, checked amount and test mode,
  and matched authenticated Stripe events to three specific PaymentIntents.
  The retry reused one intent on the resilient fixture.
- **What did the Pay test cover?** The isolated Rails harness ran Pay's charge
  method and delivered the same Stripe event twice through its webhook
  controller. Each job drained, and a read-only SQLite probe still found one
  matching charge. Pay passed the scenario and no previously unknown external
  defect was discovered.
- **Why did the fixed scenarios find a failure faster than search?** The fixed
  suite contains known faults early in its order. BFS and seeded random search
  evaluate prefixes from a fresh state, so they cover more states with the same
  replay cap. The benchmark reports replayed actions and invariant categories
  separately from the raw number of failing runs.
- **What could you credibly claim about production behavior?** The recorded
  sandbox captures and sequential reconciliation are direct observations.
  Production concurrency, multi-currency behavior, and persistent queues
  were outside these experiments.

The specification and direction came from the project owner. The implementation
and documentation in this delivery were AI-assisted. Describe changes you
personally design, implement, and verify as your own work. Describe the guided
work accurately when discussing the project.
