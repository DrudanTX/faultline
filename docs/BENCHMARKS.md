# Local benchmark

```sh
make setup
uv run --no-sync faultline benchmark --samples 9 --paths 500 --out benchmark.json
```

The [release measurements](../evidence/benchmark-release.json) ran on an Apple
M2 (8 CPU cores, 8 GiB RAM), macOS 26.6.2 (25G83), and CPython 3.12.16. There
were nine sequential samples per method, labeled with seeds 42–50. Only the
random walker uses the seed for scheduling. Method order rotated between samples.

All methods evaluated 500 fresh replays against the local vulnerable merchant
with the same invariant checks and canonical state hashing. Depth was capped at
eight operations, faults at three, and discovery at 15 seconds. Every sample
hit the replay cap. Search methods count evaluated prefixes, including the
empty prefix. The fixed baseline cycles through 12 known scenarios and
checks each completed scenario. Actual replayed actions per sample were 2,329
for the fixed suite, 2,230 for BFS, and 1,990 for random search.

| Method | Replays/s | Unique states | Failing replays | First failure | Shortened / minimized | Actions removed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Predefined | 25,283 | 11 | 291 | 0.099 ms | 7 / 11 | 17 |
| Breadth-first | 24,939 | 292 | 130 | 0.354 ms | 17 / 26 | 17 |
| Seeded random | 28,491 | 179 | 103 | 0.249 ms | 25 / 26 | 73 |

All values are medians. A failing replay is any replay with at least one
failed invariant, including repeats. All methods detected five distinct
invariant categories. The known-failure scenarios make the fixed suite quick
to flag a problem and account for its high repeat count. Failing replay counts
do not measure unique bugs or general detection accuracy.

Minimization runs after the discovery timer. The search methods minimize one
representative per invariant and triggering operation. The fixed suite minimizes
observations from its first traversal. The JSON includes every before/after
length, the number of minimization attempts, discovery and minimization timings,
and sampled failing invariant IDs. Timings include simulation, traces, checks,
and hashing. They exclude storage, reporting, dashboard rendering, and Stripe.
The [earlier benchmark](../evidence/benchmark.json) is preserved as historical evidence.
