"""Loom Protocol core simulation.

Concurrency as textile. Warp threads are long-lived workers; weft jobs
interlace through sheds opened by a pattern draft. This module implements
the model in CONTRACT.md exactly, plus two baselines run on the *identical*
seeded job stream:

- ``loom``: W warp threads, R pattern rows. Each row is a subset (shed) of
  warp threads raised. The loom cycles rows in draft order, one row per
  tick, **skipping rows with no queued arrived work** (documented here and
  covered by tests, as the contract allows): the draft pointer advances to
  the next row in draft order that has work waiting, so capacity is wasted
  only when every queued row's shed is narrow or broken. A job progresses
  only on ticks where the current row equals ``job.row``, using raised,
  unbroken warp threads; each such thread contributes 1 work unit per tick,
  assigned FIFO within the row (the head job is filled first, so several
  warp threads can advance one job in parallel).
- ``thread_pool``: W workers, global FIFO, any worker takes any job,
  1 unit/tick each. A broken worker stalls only its current job (it keeps
  the job) until repaired; an idle broken worker is simply unavailable.
- ``event_loop``: a single loop, 1 unit/tick total, shared cooperatively
  round-robin with a quantum of ``quantum`` units and a context-switch cost
  of ``switch_cost`` idle ticks per switch (charged only when another job
  is waiting). A fault event is a blocking job: it stalls the whole loop
  for the fault duration.

Faults
------
Broken threads: fault events are ``(tick, thread, duration)`` triples. The
named warp thread / pool worker does no work on ticks
``tick <= t < tick + duration`` (rethreading/repair), then returns. For the
event loop the same event stalls the entire loop for ``duration`` ticks.

Tension faults: each warp thread's tension performs a seeded Gaussian
random walk starting at 0.5 with per-tick sigma ``tension_drift``. When it
leaves the safe band [0.30, 0.70] the thread is out of tension: every work
unit it contributes during the episode produces a defect, modelled as
+1 rework unit added to the job it is working on. After
``retension_ticks`` the thread is retensioned (tension reset to 0.5) and
the walk resumes. Episodes are precomputed per (seed, thread) so the loom
and thread-pool baselines face the identical tension timeline; the event
loop has no warp and therefore no tension defects. Default drift is small
(0.005, defects rare) and larger in the ``fault`` scenario (0.025).

Scenarios (all deterministic per seed; the job stream depends only on
scenario + seed + sizing params, never on policy, so baselines are fed
identical work):

- ``uniform``: rows uniform, steady arrivals (~4 jobs/tick).
- ``patterned``: rows drawn proportional to each row's draft capacity
  share (draft frequency x shed width) -- load matched to the pattern.
- ``mismatched``: rows drawn proportional to the *inverse* capacity share
  -- load clustered on narrow/rare rows.
- ``bursty``: uniform rows, arrivals in bursts of 24 every 45 ticks.
- ``fault``: uniform rows, steady arrivals, plus three broken-thread
  events mid-run and elevated tension drift.

Metrics: completed, throughput (jobs/tick over makespan), mean and p95
latency (completion - arrival; p95 is nearest-rank), makespan (last
completion tick), defect/rework count, work submitted/done, and fault
blast radius: the share of jobs whose completion is later than in a
no-fault twin run (same jobs, breaks and tension disabled). Blast radius
is 0.0 when no fault events are scheduled.

Public API: ``generate_jobs``, ``draft_masks``, ``draft_order``,
``simulate(policy, scenario, seed, **params) -> dict`` (JSON-serialisable;
pass ``trace=True`` to include per-unit progress events for the loom).
Python 3 stdlib only. Deterministic: same seed, same result.
"""

from __future__ import annotations

import functools
import math
import random
from collections import deque
from dataclasses import dataclass

POLICIES = ("loom", "thread_pool", "event_loop")
SCENARIOS = ("uniform", "patterned", "mismatched", "bursty", "fault")

# Tension model parameters (see module docstring).
TENSION_START = 0.5
TENSION_BAND = (0.30, 0.70)
RETENSION_TICKS = 8
DRIFT_NORMAL = 0.005
DRIFT_FAULT = 0.025
_TENSION_HORIZON = 8000  # ticks of precomputed walk; far beyond any run


@dataclass(frozen=True)
class Job:
    """A weft pick: id, arrival tick, work units (>=1), pattern row."""

    id: int
    arrival: int
    work: int
    row: int


# --------------------------------------------------------------------------
# Draft
# --------------------------------------------------------------------------

def draft_masks(warp_threads: int = 8, rows: int = 4) -> list[list[int]]:
    """Shed per row: row r raises a rotated subset of warp threads.

    Widths taper from all W threads on row 0 down to W/rows on the last
    row (8 threads, 4 rows -> widths 8, 6, 4, 2). Subsets rotate by row so
    one broken thread does not hit every shed identically.
    """
    masks = []
    for r in range(rows):
        width = max(1, round(warp_threads * (rows - r) / rows))
        start = (r * max(1, warp_threads // rows)) % warp_threads
        masks.append(sorted((start + i) % warp_threads for i in range(width)))
    return masks


def draft_order(rows: int = 4) -> list[int]:
    """Draft cycle: row r appears (rows - r) times per cycle, interleaved.

    4 rows -> counts 4/3/2/1 over a 10-tick cycle, spread as evenly as
    possible (weighted round-robin, ties to the lower row).
    """
    counts = [rows - r for r in range(rows)]
    remaining = counts[:]
    order: list[int] = []
    for _ in range(sum(counts)):
        # Pick the row most behind its fair share so far.
        best = max(
            range(rows),
            key=lambda r: (remaining[r] / counts[r] if remaining[r] else -1, -r),
        )
        order.append(best)
        remaining[best] -= 1
    return order


def _row_weights(warp_threads: int, rows: int) -> list[float]:
    """Draft capacity share per row: frequency in cycle x shed width."""
    order = draft_order(rows)
    masks = draft_masks(warp_threads, rows)
    return [order.count(r) * len(masks[r]) for r in range(rows)]


# --------------------------------------------------------------------------
# Job generation (identical stream for every policy)
# --------------------------------------------------------------------------

def generate_jobs(
    scenario: str,
    seed: int,
    n_jobs: int = 96,
    rows: int = 4,
    warp_threads: int = 8,
) -> list[Job]:
    """Deterministic job stream for a scenario + seed.

    Work and arrival draws use ``seed`` alone so streams are comparable
    across scenarios; row assignment uses a scenario-keyed RNG. Policy is
    never an input: baselines receive identical work.
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}; expected one of {SCENARIOS}")
    if n_jobs < 1 or rows < 1 or warp_threads < 1:
        raise ValueError("n_jobs, rows and warp_threads must be >= 1")

    rng = random.Random(seed)
    works = [rng.randint(4, 12) for _ in range(n_jobs)]
    if scenario == "bursty":
        arrivals = sorted((i // 24) * 45 + rng.randint(0, 3) for i in range(n_jobs))
    else:
        arrivals = sorted(i // 4 + rng.randint(0, 2) for i in range(n_jobs))

    row_rng = random.Random(f"loom-rows:{scenario}:{seed}")
    if scenario == "patterned":
        weights = _row_weights(warp_threads, rows)
    elif scenario == "mismatched":
        weights = [1.0 / w for w in _row_weights(warp_threads, rows)]
    else:
        weights = [1.0] * rows
    job_rows = row_rng.choices(range(rows), weights=weights, k=n_jobs)

    return [
        Job(id=i, arrival=arrivals[i], work=works[i], row=job_rows[i])
        for i in range(n_jobs)
    ]


def _default_fault_events(scenario: str, warp_threads: int, repair_ticks: int):
    """Mid-run breaks for the fault scenario; none otherwise."""
    if scenario != "fault":
        return []
    return [
        (15, 0 % warp_threads, repair_ticks),
        (40, 1 % warp_threads, repair_ticks),
        (65, 2 % warp_threads, repair_ticks),
    ]


@functools.lru_cache(maxsize=64)
def _tension_episodes(seed: int, warp_threads: int, drift: float):
    """Out-of-band tick sets per thread, precomputed from the random walk.

    Shared verbatim by loom and thread_pool so both face the same tension
    timeline. An episode lasts RETENSION_TICKS, then tension resets.
    """
    if drift <= 0:
        return tuple(frozenset() for _ in range(warp_threads))
    episodes: list[set[int]] = []
    lo, hi = TENSION_BAND
    for thread in range(warp_threads):
        rng = random.Random(f"loom-tension:{seed}:{thread}")
        bad: set[int] = set()
        tension = TENSION_START
        episode_left = 0
        for tick in range(_TENSION_HORIZON):
            if episode_left > 0:
                bad.add(tick)
                episode_left -= 1
                if episode_left == 0:
                    tension = TENSION_START
                continue
            tension += rng.gauss(0.0, drift)
            if tension < lo or tension > hi:
                bad.add(tick)
                episode_left = RETENSION_TICKS - 1
                if episode_left == 0:
                    tension = TENSION_START
        episodes.append(bad)
    return tuple(frozenset(e) for e in episodes)


# --------------------------------------------------------------------------
# Simulation engines. Each returns a detail dict; simulate() shapes metrics.
# A job completes at the end of the tick its last unit lands:
# completion = tick + 1, latency = completion - arrival.
# --------------------------------------------------------------------------

class _State:
    __slots__ = ("job", "remaining", "completion")

    def __init__(self, job: Job):
        self.job = job
        self.remaining = job.work
        self.completion: int | None = None


def _broken_at(fault_events, tick: int) -> set[int]:
    return {th for (t0, th, dur) in fault_events if t0 <= tick < t0 + dur}


def _run_loom(jobs, warp_threads, rows, fault_events, tension, trace, max_ticks):
    masks = draft_masks(warp_threads, rows)
    order = draft_order(rows)
    states = [_State(j) for j in jobs]
    queues: list[deque[_State]] = [deque() for _ in range(rows)]
    pending = sorted(states, key=lambda s: (s.job.arrival, s.job.id))
    next_arrival = 0
    completed = 0
    defects = 0
    work_done = 0
    events: list[list[int]] = []
    tick = 0
    pointer = 0  # index into draft order; advances past rows with no work
    while completed < len(states) and tick < max_ticks:
        while next_arrival < len(pending) and pending[next_arrival].job.arrival <= tick:
            s = pending[next_arrival]
            queues[s.job.row].append(s)
            next_arrival += 1
        # Skip rows with no queued arrived work (see module docstring).
        row = None
        for step in range(len(order)):
            candidate = order[(pointer + step) % len(order)]
            if queues[candidate]:
                row = candidate
                pointer = (pointer + step + 1) % len(order)
                break
        if row is None:
            tick += 1  # nothing arrived yet / all queues empty: idle tick
            continue
        broken = _broken_at(fault_events, tick)
        queue = queues[row]
        for thread in masks[row]:
            if thread in broken:
                continue
            while queue and queue[0].remaining <= 0:
                queue.popleft()
            if not queue:
                break
            s = queue[0]  # FIFO within the row: fill the head job first
            s.remaining -= 1
            work_done += 1
            if trace:
                events.append([tick, row, s.job.id, thread])
            if tick in tension[thread]:
                defects += 1
                s.remaining += 1  # defect: one rework unit on this job
            if s.remaining == 0:
                s.completion = tick + 1
                completed += 1
                queue.popleft()
        tick += 1
    return states, defects, work_done, events


def _run_thread_pool(jobs, warp_threads, fault_events, tension, max_ticks):
    states = [_State(j) for j in jobs]
    pending = sorted(states, key=lambda s: (s.job.arrival, s.job.id))
    queue: deque[_State] = deque()
    workers: list[_State | None] = [None] * warp_threads
    next_arrival = 0
    completed = 0
    defects = 0
    work_done = 0
    tick = 0
    while completed < len(states) and tick < max_ticks:
        while next_arrival < len(pending) and pending[next_arrival].job.arrival <= tick:
            queue.append(pending[next_arrival])
            next_arrival += 1
        broken = _broken_at(fault_events, tick)
        for w in range(warp_threads):
            if workers[w] is None and w not in broken and queue:
                workers[w] = queue.popleft()
        for w in range(warp_threads):
            s = workers[w]
            if s is None or w in broken:
                continue  # broken worker stalls only its current job
            s.remaining -= 1
            work_done += 1
            if tick in tension[w]:
                defects += 1
                s.remaining += 1
            if s.remaining == 0:
                s.completion = tick + 1
                completed += 1
                workers[w] = None
        tick += 1
    return states, defects, work_done, []


def _run_event_loop(jobs, fault_events, quantum, switch_cost, max_ticks):
    states = [_State(j) for j in jobs]
    pending = sorted(states, key=lambda s: (s.job.arrival, s.job.id))
    ready: deque[_State] = deque()
    next_arrival = 0
    completed = 0
    work_done = 0
    stall_until = 0
    switch_until = 0
    quantum_left = quantum
    tick = 0
    while completed < len(states) and tick < max_ticks:
        while next_arrival < len(pending) and pending[next_arrival].job.arrival <= tick:
            ready.append(pending[next_arrival])
            next_arrival += 1
        for t0, _thread, dur in fault_events:
            if tick == t0:
                # Blocking fault job: whole loop stalls for its duration.
                stall_until = max(stall_until, tick + dur)
        if ready and tick >= stall_until and tick >= switch_until:
            s = ready[0]
            s.remaining -= 1
            work_done += 1
            quantum_left -= 1
            if s.remaining == 0:
                s.completion = tick + 1
                completed += 1
                ready.popleft()
                quantum_left = quantum
                if ready:
                    switch_until = tick + 1 + switch_cost
            elif quantum_left == 0:
                ready.rotate(-1)  # cooperative round-robin
                quantum_left = quantum
                if len(ready) > 1:
                    switch_until = tick + 1 + switch_cost
        tick += 1
    return states, 0, work_done, []


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------

def simulate(
    policy: str,
    scenario: str,
    seed: int,
    *,
    n_jobs: int = 96,
    warp_threads: int = 8,
    rows: int = 4,
    repair_ticks: int = 12,
    quantum: int = 2,
    switch_cost: int = 1,
    fault_events=None,
    tension_drift: float | None = None,
    trace: bool = False,
    max_ticks: int = 100000,
) -> dict:
    """Run one policy on one scenario + seed; return JSON-serialisable metrics.

    ``fault_events`` overrides the scenario default: a list of
    ``[tick, thread, duration]`` triples (pass ``[]`` for a no-fault run).
    ``tension_drift`` overrides the scenario default drift sigma.
    ``trace=True`` adds ``trace``: [tick, row, job_id, thread] per work
    unit (loom only; baselines return an empty trace).
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}; expected one of {POLICIES}")
    jobs = generate_jobs(scenario, seed, n_jobs=n_jobs, rows=rows,
                         warp_threads=warp_threads)
    if fault_events is None:
        events = _default_fault_events(scenario, warp_threads, repair_ticks)
    else:
        events = [tuple(int(x) for x in e) for e in fault_events]
    drift = tension_drift
    if drift is None:
        drift = DRIFT_FAULT if scenario == "fault" else DRIFT_NORMAL

    def run(faults, drift_sigma):
        tension = _tension_episodes(seed, warp_threads, drift_sigma)
        if policy == "loom":
            return _run_loom(jobs, warp_threads, rows, faults, tension,
                             trace, max_ticks)
        if policy == "thread_pool":
            return _run_thread_pool(jobs, warp_threads, faults, tension,
                                    max_ticks)
        return _run_event_loop(jobs, faults, quantum, switch_cost, max_ticks)

    states, defects, work_done, trace_events = run(events, drift)

    # Fault blast radius vs the no-fault twin (breaks + tension disabled).
    delayed = 0
    if events:
        twin, _d, _w, _t = run([], 0.0)
        twin_completion = {s.job.id: s.completion for s in twin}
        delayed = sum(
            1 for s in states
            if s.completion is not None
            and twin_completion[s.job.id] is not None
            and s.completion > twin_completion[s.job.id]
        )

    done = [s for s in states if s.completion is not None]
    latencies = sorted(s.completion - s.job.arrival for s in done)
    makespan = max((s.completion for s in done), default=0)
    mean_latency = sum(latencies) / len(latencies) if latencies else 0.0
    if latencies:
        rank = max(1, math.ceil(0.95 * len(latencies)))
        p95_latency = float(latencies[rank - 1])
    else:
        p95_latency = 0.0

    result = {
        "policy": policy,
        "scenario": scenario,
        "seed": seed,
        "n_jobs": n_jobs,
        "warp_threads": warp_threads,
        "rows": rows,
        "completed": len(done),
        "throughput": round(len(done) / makespan, 6) if makespan else 0.0,
        "mean_latency": round(mean_latency, 6),
        "p95_latency": p95_latency,
        "makespan": makespan,
        "defects": defects,
        "rework_units": defects,
        "work_submitted": sum(j.work for j in jobs),
        "work_done": work_done,
        "fault_events": [list(e) for e in events],
        "delayed_jobs": delayed,
        "fault_blast_radius": round(delayed / n_jobs, 6) if events else 0.0,
    }
    if trace:
        result["trace"] = trace_events
    return result
