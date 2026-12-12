"""Core model tests: determinism, conservation, shed constraint, fault
isolation, baselines, metric sanity. See CONTRACT.md Slice A."""

import json
import unittest

from loom import POLICIES, SCENARIOS, draft_masks, draft_order, generate_jobs, simulate
from loom.core import Job, _run_loom, _tension_episodes


class TestDeterminism(unittest.TestCase):
    def test_same_seed_same_result(self):
        for policy in POLICIES:
            for scenario in SCENARIOS:
                self.assertEqual(
                    simulate(policy, scenario, 42),
                    simulate(policy, scenario, 42),
                    f"{policy}/{scenario} not deterministic",
                )

    def test_different_seed_different_stream(self):
        self.assertNotEqual(generate_jobs("uniform", 1), generate_jobs("uniform", 2))

    def test_identical_stream_across_policies(self):
        # Baselines must be fed identical work: same submitted work and
        # job count for a given scenario + seed, whatever the policy.
        for scenario in SCENARIOS:
            submitted = {
                simulate(p, scenario, 7)["work_submitted"] for p in POLICIES
            }
            self.assertEqual(len(submitted), 1, scenario)
        jobs = generate_jobs("patterned", 7)
        self.assertEqual(
            sum(j.work for j in jobs),
            simulate("loom", "patterned", 7)["work_submitted"],
        )

    def test_result_json_serialisable(self):
        for policy in POLICIES:
            json.dumps(simulate(policy, "fault", 3, trace=True))


class TestConservation(unittest.TestCase):
    def test_work_done_equals_submitted_plus_rework(self):
        for policy in POLICIES:
            for scenario in SCENARIOS:
                r = simulate(policy, scenario, 11)
                self.assertEqual(r["completed"], r["n_jobs"], f"{policy}/{scenario}")
                self.assertEqual(
                    r["work_done"],
                    r["work_submitted"] + r["rework_units"],
                    f"{policy}/{scenario}",
                )

    def test_job_shape(self):
        for scenario in SCENARIOS:
            for job in generate_jobs(scenario, 5):
                self.assertGreaterEqual(job.work, 1)
                self.assertGreaterEqual(job.arrival, 0)
                self.assertTrue(0 <= job.row < 4)


class TestShedConstraint(unittest.TestCase):
    def test_no_progress_off_row(self):
        jobs = {j.id: j for j in generate_jobs("uniform", 9)}
        masks = draft_masks()
        r = simulate("loom", "uniform", 9, trace=True)
        self.assertTrue(r["trace"])
        for tick, row, job_id, thread in r["trace"]:
            self.assertEqual(row, jobs[job_id].row, "progress off-row")
            self.assertIn(thread, masks[row], "thread not raised in shed")
            self.assertGreaterEqual(tick, jobs[job_id].arrival)

    def test_rows_follow_draft_order(self):
        # Ticks may skip rows with no queued work, but the sequence of
        # rows served must be a subsequence of the repeating draft cycle.
        order = draft_order()
        r = simulate("loom", "patterned", 9, trace=True)
        served = []
        for tick, row, _job, _thread in r["trace"]:
            if not served or served[-1][0] != tick:
                served.append((tick, row))
        pointer = 0
        for _tick, row in served:
            for step in range(len(order)):
                if order[(pointer + step) % len(order)] == row:
                    pointer = (pointer + step + 1) % len(order)
                    break
            else:  # pragma: no cover - failure path
                self.fail(f"row {row} served out of draft order")

    def test_empty_rows_are_skipped(self):
        # Documented choice: rows with no queued work are skipped, so a
        # stream of only narrow-row jobs is served every tick, not one
        # tick per draft cycle.
        jobs = [Job(id=i, arrival=0, work=4, row=3) for i in range(8)]
        states, _defects, _done, _trace = _run_loom(
            jobs, 8, 4, [], _tension_episodes(0, 8, 0.0), False, 10000
        )
        makespan = max(s.completion for s in states)
        # Row 3 shed width is 2: 32 units / 2 per tick = 16 ticks.
        self.assertEqual(makespan, 16)


class TestFaultIsolation(unittest.TestCase):
    def test_broken_thread_does_no_work_and_others_continue(self):
        r = simulate(
            "loom", "uniform", 7,
            fault_events=[[5, 0, 20]], tension_drift=0.0, trace=True,
        )
        self.assertEqual(r["completed"], r["n_jobs"])
        for tick, _row, _job, thread in r["trace"]:
            self.assertFalse(
                thread == 0 and 5 <= tick < 25,
                "broken thread contributed work",
            )
        # Other threads kept weaving during the break.
        self.assertTrue(
            any(5 <= tick < 25 and thread != 0
                for tick, _row, _job, thread in r["trace"])
        )

    def test_fault_scenario_blast_radius_ordering(self):
        # A blocking fault stalls the whole event loop; warp/pool faults
        # are contained. Blast radius is vs the no-fault twin run.
        loom = simulate("loom", "fault", 7)
        pool = simulate("thread_pool", "fault", 7)
        loop = simulate("event_loop", "fault", 7)
        for r in (loom, pool, loop):
            self.assertTrue(0.0 < r["fault_blast_radius"] <= 1.0)
            self.assertGreater(r["delayed_jobs"], 0)
        self.assertEqual(loop["fault_blast_radius"], 1.0)
        self.assertLess(loom["fault_blast_radius"], loop["fault_blast_radius"])
        self.assertLess(pool["fault_blast_radius"], loop["fault_blast_radius"])

    def test_no_faults_no_blast_radius(self):
        r = simulate("loom", "fault", 7, fault_events=[])
        self.assertEqual(r["fault_blast_radius"], 0.0)
        self.assertEqual(r["delayed_jobs"], 0)

    def test_tension_faults_produce_rework(self):
        r = simulate("loom", "fault", 7)
        self.assertGreater(r["defects"], 0)
        self.assertEqual(r["defects"], r["rework_units"])
        clean = simulate("loom", "fault", 7, fault_events=[], tension_drift=0.0)
        self.assertEqual(clean["defects"], 0)


class TestBaselinesAndMetrics(unittest.TestCase):
    def test_baselines_complete_all_scenarios(self):
        for policy in ("thread_pool", "event_loop"):
            for scenario in SCENARIOS:
                r = simulate(policy, scenario, 13)
                self.assertEqual(r["completed"], r["n_jobs"], f"{policy}/{scenario}")

    def test_metric_sanity(self):
        for policy in POLICIES:
            for scenario in SCENARIOS:
                r = simulate(policy, scenario, 13)
                self.assertGreater(r["makespan"], 0)
                self.assertGreater(r["throughput"], 0)
                self.assertAlmostEqual(
                    r["throughput"], r["completed"] / r["makespan"], places=5
                )
                self.assertGreater(r["mean_latency"], 0)
                self.assertGreaterEqual(r["p95_latency"], 1)
                # p95 of a latency distribution is at least the median,
                # and no latency can exceed the makespan.
                self.assertLessEqual(r["p95_latency"], r["makespan"])
                self.assertLessEqual(r["mean_latency"], r["makespan"])

    def test_loom_patterned_beats_mismatched(self):
        # The honest expectation from the contract, as a regression check
        # on the model (not a claim about the baselines).
        patterned = simulate("loom", "patterned", 7)
        mismatched = simulate("loom", "mismatched", 7)
        self.assertLess(patterned["makespan"], mismatched["makespan"])
        self.assertLess(patterned["mean_latency"], mismatched["mean_latency"])

    def test_unknown_policy_and_scenario_rejected(self):
        with self.assertRaises(ValueError):
            simulate("warp_drive", "uniform", 1)
        with self.assertRaises(ValueError):
            simulate("loom", "chaotic", 1)


if __name__ == "__main__":
    unittest.main()
