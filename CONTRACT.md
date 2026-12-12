# Loom Protocol — binding contract

Concurrency as textile. Warp threads are long-lived structure; weft requests
interlace through sheds opened by a pattern draft. Python 3 stdlib only.
No fabricated numbers: benchmarks run against the merged core at integration.

## Model (Slice A implements exactly this)
- A **job** (weft pick): `id`, `arrival` tick, `work` units (int >= 1),
  `row` = pattern row it belongs to (0..R-1).
- **Warp threads**: W long-lived workers. Each has tension; a broken warp
  thread does no work until rethreaded (`repair_ticks` after breaking).
- **Draft**: R pattern rows; each row is a bitmask/subset of warp threads
  raised (the shed). The loom cycles rows in draft order, one row per tick
  (skipping rows with no queued work is allowed if documented + tested).
  A job progresses only on ticks where the current row == job.row, using
  raised, unbroken warp threads; each such thread contributes 1 work unit
  per tick, assigned FIFO within the row.
- **Tension faults**: warp tension drifts; a thread whose tension leaves the
  safe band produces defects (rework: +1 work unit on the current job) until
  retensioned. Model + parameters documented in code; deterministic per seed.
- **Baselines, identical seeded job stream**:
  - `thread_pool`: W workers, FIFO, any worker takes any job, 1 unit/tick
    each; a broken worker stalls only its current job until repair.
  - `event_loop`: single loop, 1 unit/tick total shared cooperatively
    (round-robin), context-switch cost per switch; a blocking/fault job
    stalls the whole loop for its fault duration.
- **Scenarios**: `uniform` (rows uniform), `patterned` (jobs clustered on
  rows the draft raises often / wide sheds), `mismatched` (jobs clustered
  on narrow/rare rows), `bursty` (arrival bursts), `fault` (warp/worker
  breaks mid-run + tension faults), each deterministic per seed.
- **Metrics** per policy/scenario: completed, throughput (jobs/tick),
  mean + p95 latency (completion-arrival), makespan, defect/rework count,
  fault blast radius (share of jobs delayed by a fault vs no-fault twin run).
- Honest expectation to test, not assume: loom wastes capacity under
  uniform/mismatched load; any win should appear in patterned load and/or
  fault isolation. Publish whatever the numbers say.

## Slice A — core (`loom-protocol-a`, branch `slice-a-core`)
`loom/__init__.py`, `loom/core.py` implementing the model above with a
documented public API: job generation per scenario+seed, `simulate(policy,
scenario, seed, **params) -> dict` of metrics (JSON-serialisable), policies
`loom` / `thread_pool` / `event_loop`. Deterministic: same seed, same result.
`tests/test_core.py` (unittest): determinism, conservation (work done ==
work submitted for completed jobs), shed constraint (no progress off-row),
broken-thread isolation, baselines complete jobs, metric sanity.

## Slice B — SPEC + bench + CLI (`loom-protocol-b`, branch `slice-b-spec-bench`)
`SPEC.md` RFC-style (explicitly not IETF): warp/weft/draft/shed vocabulary
mapped to concurrency, scheduling rules, broken-thread + tension fault
handling, abuse (pattern gaming, tension spoofing, thread starvation),
honest limits. `bench/bench.py`: runs core across scenarios x policies x
>=5 seeds, writes `bench/results.json`; MUST refuse (exit 2, no results
file) if core is absent — never fabricate. `bin/loom` CLI: `demo|bench|sim`
exit 0/2/1. `tests/test_bench_cli.py`.

## Slice C — demo (`loom-protocol-c`, branch `slice-c-demo`)
`web/index.html` + `web/loom.js`, root `index.html` redirect to `web/`.
Canvas loom weaving a visible pattern: warp threads vertical, weft picks
horizontal, shed opening per draft row, broken-thread + tension-fault
controls, pattern selector, live counters in words, honestly labelled
in-browser simulation, loading state, keyboard + reduced-motion, zero
external resources. `tests/test_demo.py` (static checks).

## Integration (coordinator)
Merge PRs only after green CI (Python 3.10 + 3.12). Run real benchmark,
screenshots/GIF (headless Chromium, unique port, ffmpeg), full README with
honest losses, exec-bit fix if API push drops it, fresh-clone verification,
CI green on final main, Pages 200 by curl.
