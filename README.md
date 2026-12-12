# Loom Protocol

Weaving execution threads: **warp** threads are long-lived structure
(workers), **weft** picks are requests, and a pattern **draft** decides —
row by row — which warp threads are raised to open a **shed**. A job only
progresses on its own draft row, through raised, unbroken threads. Broken
threads stall their shed until rethreaded; tension faults produce defect
rework. Concurrency as textile.

**Live demo:** https://geltraxgt.github.io/loom-protocol/
**Spec:** [SPEC.md](SPEC.md) (RFC-style, explicitly not an IETF RFC)

![Demo](docs/screenshots/demo.png)
![Weaving, then a broken thread and a tension fault](docs/screenshots/weave.gif)

## Design

- **Draft:** 4 pattern rows, shed widths tapering 8/6/4/2 of 8 warp
  threads, weighted draft order over a 10-tick cycle, empty rows skipped.
  A job progresses only on its row's ticks, FIFO within the row, each
  raised unbroken warp thread contributing 1 work unit per tick.
- **Faults:** broken warp threads do no work until rethreaded
  (`repair_ticks`); tension drifts as a seeded random walk, and work done
  by an out-of-band thread adds defect rework to the job.
- **Baselines, identical seeded job stream:** a thread pool (8 workers,
  FIFO, any worker any job) and an event loop (1 unit/tick cooperatively,
  context-switch cost, a fault stalls the whole loop).
- **Scenarios:** uniform, patterned (jobs clustered where the draft is
  wide/often), mismatched (clustered where it is narrow/rare), bursty,
  and fault (threads break mid-run + tension drift).
- The pool is row-blind, so its uniform/patterned/mismatched rows are
  identical by construction — that is the point of the comparison, not
  a bug.

## Benchmark (real run, `bench/results.json`, 5 seeds, 96 jobs)

Makespan / mean latency in ticks, means over seeds:

| scenario | loom | thread pool | event loop |
|---|---:|---:|---:|
| uniform | 210 / 68.0 | **104 / 41.2** | 1187 / 892.2 |
| patterned | 129 / 54.0 | **104 / 41.2** | 1187 / 892.2 |
| mismatched | 330 / 134.7 | **104 / 41.2** | 1187 / 892.2 |
| bursty | 209 / 26.7 | **164 / 14.9** | 1187 / 809.4 |
| fault | 234 / 79.8 | **123 / 48.5** | 1222 / 927.5 |

Fault blast radius (share of jobs delayed vs a no-fault twin run):
loom **0.812**, thread pool **0.790**, event loop **1.000**. Defect
rework in the fault scenario: loom 80.0 units, pool 81.8.

## Honest reading

**The loom never beats the thread pool on throughput or latency — not
even patterned**, its best case (129 vs 104 makespan). The draft is a
constraint, and constraints waste capacity: sheds sit idle waiting for
their row, narrow rows bottleneck, and empty-row skipping only softens
it. Mismatched load is the disaster the model predicts (330, over 3×
the pool). Fault isolation, the hoped-for edge, does not materialise
against the pool either (blast radius 0.812 vs 0.790) — a broken warp
thread hurts every shed it belongs to, while a broken pool worker hurts
one job. The loom's only clear win is against the single event loop,
which is really a statement about parallelism, not weaving.

What the draft *does* buy, unmeasured here: a legible, auditable
schedule — you can read the cloth and see exactly which structure each
job passed through, and capacity per job class is set by the pattern,
not by arrival luck. If you need throughput, use a thread pool. If you
need the schedule itself to be the artefact, weave.

## Run it

```sh
./bin/loom demo     # one simulated run, in words
./bin/loom bench    # full benchmark -> bench/results.json
./bin/loom sim --help
python3 -m unittest discover -s tests
```

Python 3 standard library only. Exit codes: 0 ok, 2 refused (core
absent — the benchmark never fabricates numbers), 1 error.

## Honest limits

Simulation only: tick-quantised, synthetic arrivals, chosen constants
(draft shape, tension band, repair time), no real threads, locks, I/O
or deployment measured. The event-loop baseline is a strawman for
parallelism, not a model of a tuned async runtime. The demo mirrors
the rules in miniature in the browser; benchmark numbers are
authoritative. Pattern gaming, tension spoofing and starvation are
discussed in the SPEC, not solved.

## Future work

Adaptive drafts that re-weave around load, per-row fairness ageing,
tension-aware shed selection, a second implementation against the SPEC.

MIT licence. A crazy-concepts research example.
