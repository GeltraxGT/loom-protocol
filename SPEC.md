# Loom Protocol Specification

```
Title:    Loom Protocol — concurrency as textile
Status:   Experimental, informational
Author:   GeltraxGT
Date:     2026-12-13
Category: Research example / simulation only
```

> **This is not an IETF RFC.** It borrows the RFC document style
> (numbered sections, normative keywords) for readability only. It was
> not submitted to, reviewed by, or published by the IETF, it has no
> RFC number, and it defines no interoperable wire protocol. The words
> MUST, SHOULD, and MAY below are used in their ordinary RFC 2119 sense
> as a drafting convenience for this project, nothing more.

## Abstract

The Loom Protocol models concurrent execution as weaving. Long-lived
worker threads are the **warp**: fixed structure, set up in advance.
Incoming jobs are the **weft**: inserted one pick at a time. A pattern
**draft** decides, row by row, which warp threads are raised to open a
**shed**; a job can only make progress while its row's shed is open.
Broken warp threads and out-of-band **tension** are first-class faults
with defined handling, not afterthoughts.

This document specifies the vocabulary, the scheduling rules, fault
handling, abuse cases, benchmark methodology, and — plainly — the
honest limits of the idea. The binding build contract is
[`CONTRACT.md`](CONTRACT.md); where this spec and the contract disagree,
the contract wins and this spec is the bug.

## 1. Introduction

Most schedulers treat workers as interchangeable and jobs as an
undifferentiated queue. A loom does the opposite: the pattern is
declared up front, capacity per row is fixed by the draft, and work
that does not match the current row waits, however idle the raised
threads are. That rigidity is the experiment. It plausibly wastes
capacity under uniform or mismatched load, and any win should appear
only where load is genuinely patterned, or in fault isolation when a
thread breaks. This spec exists so that claim can be tested honestly
rather than assumed (Section 9).

Everything here is a discrete-tick simulation in Python 3, standard
library only. No real operating-system threads are scheduled.

## 2. Vocabulary: textile mapped to concurrency

| Term | Textile meaning | Concurrency meaning |
| --- | --- | --- |
| **Warp thread** | Long vertical thread held under tension on the loom | A long-lived worker; `W` of them exist for the whole run |
| **Weft pick / job** | One horizontal insertion of weft yarn | One unit of submitted work: `id`, `arrival` tick, `work` units (integer >= 1), `row` |
| **Draft** | The pattern plan: which warp threads each row raises | The scheduling table: `R` rows, each row a subset (bitmask) of warp threads |
| **Row** | One line of the draft | One scheduling class, `0..R-1`; every job belongs to exactly one row |
| **Shed** | The opening between raised and lowered warp threads | The set of workers eligible to run on a tick: the current row's raised threads |
| **Raised** | Warp thread lifted for this row | Worker eligible to contribute work this tick |
| **Tension** | How taut a warp thread is | A per-worker health signal that drifts over time |
| **Broken thread** | Snapped warp thread | A worker that does no work until rethreaded |
| **Rethreading** | Repairing a broken warp thread | Worker repair, completing `repair_ticks` after the break |
| **Defect / rework** | A flaw woven into the cloth | Extra work created by a fault: +1 work unit on the current job |
| **Pattern** | The visible design the draft produces | The distribution of jobs across rows over time |

Two consequences of the mapping are deliberate:

- Warp threads are **structure, not a pool**. They exist before jobs
  arrive, they have individual state (tension, broken or not), and the
  draft — not a dispatcher — decides which of them may work when.
- Weft jobs are **patterned, not anonymous**. A job's row is part of
  its identity; a job in the wrong row cannot be "helped" by idle
  threads raised for another row.

## 3. Model

- Time advances in discrete **ticks**. There is no sub-tick timing.
- There are `W` warp threads (workers) and `R` draft rows. Each row is
  a subset of the warp threads; rows MAY raise different numbers of
  threads (wide sheds and narrow sheds).
- A **job** has an `id`, an `arrival` tick, `work` units (integer
  >= 1), and a `row` in `0..R-1`. A job is complete when it has
  received `work` units (plus any rework added by defects, Section 6).
- All policies in a comparison MUST be fed the **identical seeded job
  stream**: same jobs, same arrivals, same rows, same faults. Only the
  scheduling differs.
- A run is **deterministic per seed**: the same policy, scenario, seed,
  and parameters MUST produce the same metrics every time.

## 4. Scheduling rules (loom policy)

1. The loom cycles through draft rows in draft order, **one row per
   tick**. Skipping a row with no queued work is permitted only if the
   implementation documents it and tests it; skipping a row that has
   queued work is never permitted.
2. A job progresses **only** on ticks where the current row equals the
   job's row. Off-row progress MUST NOT happen, even if raised threads
   are idle and other rows are backlogged.
3. On a tick, each raised, unbroken warp thread contributes **1 work
   unit**, assigned **FIFO within the row**: the longest-waiting queued
   job in that row receives units first, and surplus capacity in the
   same tick spills to the next queued job in the same row rather than
   idling. A job MUST NOT receive more units than its remaining work.
4. Lowered threads and broken threads contribute nothing that tick.
   There is no borrowing capacity from another row's shed.
5. Jobs are never dropped, reordered across rows, or migrated to a
   different row by the scheduler. A job that arrives mid-cycle waits
   for its row to come around again.
6. Latency is `completion tick - arrival tick`. Throughput is
   completed jobs per tick over the makespan. Both are reported per
   policy and scenario (Section 8).

The predictable cost of these rules: under uniform load, narrow rows
queue while wide rows idle, and the loom SHOULD be expected to lose to
a plain thread pool. That loss is a result, not a defect in the
experiment.

## 5. Baselines (for comparison, not part of the loom)

Benchmarks compare the loom against two baselines on the identical
seeded job stream:

- **`thread_pool`** — `W` workers, one FIFO queue, any worker takes any
  job, 1 unit per tick each. A broken worker stalls only its current
  job until repair.
- **`event_loop`** — a single loop, 1 unit per tick total, shared
  cooperatively round-robin, with a context-switch cost per switch. A
  blocking/fault job stalls the whole loop for its fault duration.

The baselines exist to keep the loom honest. If the loom cannot beat
them somewhere, the numbers must say so.

## 6. Fault handling

### 6.1 Broken warp threads

- A broken warp thread does **no work** until it is rethreaded,
  `repair_ticks` after breaking.
- Breaking MUST NOT lose jobs, corrupt queued work, or change any
  job's row. Work already done on a job stays done.
- The rest of the shed keeps weaving: rows that do not raise the
  broken thread are unaffected, and rows that do raise it run with a
  narrower shed until repair. This is the fault-isolation hypothesis:
  one break should delay only the rows that depend on that thread.
- In the `thread_pool` baseline the equivalent fault stalls only the
  broken worker's current job; in the `event_loop` baseline a blocking
  fault stalls everything. The comparison is the point.

### 6.2 Tension faults

- Each warp thread has a tension value that **drifts** over time. The
  drift model and its parameters MUST be documented in code and MUST
  be deterministic per seed.
- A thread whose tension leaves the **safe band** produces defects:
  work it contributes adds **rework** (+1 work unit on the current
  job) until the thread is retensioned back into the band.
- Defects are counted and reported (defect/rework count, Section 8);
  they MUST NOT be silently absorbed into "work done", or conservation
  checks (work done == work submitted + rework) become meaningless.
- Retensioning is a repair action with a defined trigger in the model;
  a thread MUST NOT keep producing defects indefinitely without the
  model either retensioning it or breaking it.

### 6.3 Fault blast radius

Fault impact is measured, not asserted: run the same seeded scenario
with faults and as a **no-fault twin**, and report the share of jobs
whose completion was delayed by the fault. A policy with a small blast
radius isolates faults; a policy where one break delays everything
does not, whatever the metaphor promises.

## 7. Abuse cases and mitigations

The simulation itself has no tenants, authentication, or adversaries.
This section records what would go wrong if the model were deployed
with untrusted submitters, so the limits are named rather than
discovered later.

### 7.1 Pattern gaming

A submitter who learns the draft can label jobs with whichever row has
the widest, most frequent shed, jumping the queue that honest jobs in
narrow rows are stuck in — the pattern stops describing the work and
starts describing who gamed it best. Mitigations: the row MUST be
assigned by the system from the job's actual class, never accepted
from the submitter; per-tenant quotas per row; audit row distribution
against expected pattern and flag drift.

### 7.2 Tension spoofing

If tension telemetry comes from the workers themselves, a faulty or
malicious worker can report in-band tension while producing defects,
dodging retensioning, or report false out-of-band tension to get
itself (or, with forged identities, others) pulled from sheds.
Mitigations: tension MUST be measured independently of the worker
where possible, telemetry MUST be authenticated per thread, readings
MUST be sanity-bounded (drift rate limits), and defect counts — which
are observable in output — SHOULD be cross-checked against reported
tension. A thread producing defects while reporting perfect tension
is lying or broken; either way it leaves the shed.

### 7.3 Thread starvation

Rows with narrow or rare sheds can starve: jobs there wait many cycles
while wide rows drain, a single huge job at the head of a row blocks
everyone behind it under strict FIFO, and a bursty flood in one row
can monopolise that row's ticks for a long time. Mitigations to
evaluate before any real use: aging (a job waiting beyond a threshold
escalates), per-row admission limits, a draft redesign so no row's
shed is pathologically narrow, and a documented policy for oversized
jobs. Note the tension: every starvation fix that lets work jump rows
weakens the pattern guarantee that is the whole idea. There is no
free version.

### 7.4 Benchmark gaming

Cherry-picked seeds, scenarios, or parameters can make any scheduler
look good. Mitigations are procedural and binding here: fixed scenario
set, at least 5 seeds, all policies on identical streams, all results
published including losses, and a benchmark harness that refuses to
run at all when the core it measures is absent (Section 8).

## 8. Scenarios, metrics, and benchmark methodology

Scenarios (each deterministic per seed):

- **`uniform`** — jobs spread evenly across rows.
- **`patterned`** — jobs clustered on rows the draft raises often or
  with wide sheds: the load the loom is built for.
- **`mismatched`** — jobs clustered on narrow or rare rows: the load
  the loom should handle badly.
- **`bursty`** — arrivals come in bursts rather than evenly.
- **`fault`** — warp/worker breaks mid-run plus tension faults.

Metrics per policy and scenario: completed jobs, throughput
(jobs/tick), mean and p95 latency (completion − arrival; the p95
method MUST be documented by the implementation), makespan,
defect/rework count, and fault blast radius (Section 6.3).

`bench/bench.py` runs the core (`loom.core.simulate`) across all
scenarios × policies (`loom`, `thread_pool`, `event_loop`) × at least
5 seeds and writes `bench/results.json`. It MUST refuse — exit code 2,
no results file created — if the core is absent. **Numbers are never
fabricated**: results are generated only by running the merged core,
at integration time, and `results.json` is not committed by hand.

The `bin/loom` CLI exposes `demo`, `bench`, and `sim` subcommands with
exit codes 0 (success), 2 (core absent — refused cleanly), and 1
(usage or other error).

## 9. Honest limits

- **Simulation only.** Discrete ticks, invented tension drift, no
  operating-system threads, no I/O, no memory hierarchy, cache, NUMA,
  lock contention, or real context-switch costs except the stylised
  one in the `event_loop` baseline. Nothing here predicts production
  scheduler performance.
- **Expected losses.** Under `uniform` and `mismatched` load the loom
  wastes capacity by design and should lose to `thread_pool`. Any win
  is expected, if anywhere, in `patterned` load and fault isolation —
  and even there it must be shown by the benchmark, not claimed by the
  metaphor.
- **The draft is static.** Real workloads change pattern; this model
  has no draft adaptation, and adding one reopens every abuse case in
  Section 7.
- **Rows are a coarse class system.** Real jobs differ in more than one
  dimension; forcing each job into exactly one row is a modelling
  choice that flatters patterned workloads.
- **No fairness guarantee.** FIFO within a row plus fixed sheds means
  starvation (Section 7.3) is possible by construction.
- **Not a standard.** Not an IETF RFC, no interoperability, no wire
  format, no conformance suite. A crazy-concepts research example.

## 10. References

- `CONTRACT.md` — the binding build contract for this repository
  (slices, model, scenarios, metrics, integration rules).
- RFC 2119 — keyword conventions borrowed for drafting style only.
