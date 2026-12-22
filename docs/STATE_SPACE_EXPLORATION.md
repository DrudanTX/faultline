# State-space exploration and minimization

The executable state machine exposes enabled actions after each prefix.
Breadth-first exploration dequeues prefixes in nondecreasing length, replays
them, checks invariants, and queues valid extensions. The root counts as an
executed prefix. The path limit counts concrete replays, even when they converge
to a known state. Pruning skips expansion of those repeated states.

The state fingerprint contains provider payments, refunds, keys, generated
events, the ready queue with relative times, merchant records and business
effects, the delivery event history, retry status, recovery status, and number
of faults consumed. Ready times are relative so an idle tick can leave things
equivalent. Causal trace IDs are reporting data and are omitted from the state key.
BFS visits a state at the shortest depth first, so extending an equal state at a
greater depth would leave fewer available steps. This argument applies to the
current deterministic fixture and its forward-looking oracle.

Random search picks among enabled actions with a local seeded random generator.
It restarts at the root when it reaches the depth limit. It records distinct
states without pruning repeated ones, which avoids changing the sampled walk.
The clock limit can truncate a seeded run at different points on different hosts.

Hypothesis generates input choices interpreted as indices into the enabled
action list. It can shrink the inputs while maintaining valid command schedules.
It also generates refund amounts, delivery permutations, and repetition counts.
Hypothesis is a test suite rather than a runtime exploration strategy.

The minimizer starts with large chunk deletions and reduces the chunk width
until single operations are tried. Candidate action lists execute against
fresh state. Invalid prefixes and candidates without the same invariant
failure are rejected. Numeric checks preserve the direction of the mismatch.
The returned sequence is locally minimized subject to the attempt budget.
The algorithm can miss improvements requiring action substitution or reorder.

Grouping uses invariant and triggering operation as a heuristic. The report
also deduplicates identical minimized schedules for the same invariant. Different
root causes can share a group and the recorded findings are representative.
