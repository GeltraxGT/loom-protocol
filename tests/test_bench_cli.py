"""Slice B tests: SPEC.md, bench/bench.py, bin/loom CLI.

The core (loom.core, Slice A) may or may not be present depending on
whether slices have been merged yet, so these tests never depend on
it. Refusal behaviour is tested in a temp tree with no core at all;
success behaviour is tested in a temp tree with a tiny stub core
(a test double whose return values are obviously synthetic and only
ever written inside the temp dir -- never a benchmark claim).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BENCH_PY = os.path.join(REPO_ROOT, "bench", "bench.py")
LOOM_CLI = os.path.join(REPO_ROOT, "bin", "loom")
SPEC_MD = os.path.join(REPO_ROOT, "SPEC.md")

STUB_CORE = '''
def simulate(policy, scenario, seed):
    return {
        "completed": seed,
        "throughput": 0.5,
        "mean_latency": float(seed),
        "p95_latency": float(seed + 1),
        "makespan": 10,
        "defects": 0,
    }
'''

BROKEN_CORE = '''
def simulate(policy, scenario, seed):
    raise RuntimeError("stub core failure")
'''


def run(args, cwd):
    return subprocess.run(
        [sys.executable] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
    )


class TempTreeTestCase(unittest.TestCase):
    """A temp copy of bench/ + bin/, optionally with a stub core."""

    def make_tree(self, core_source=None):
        tmp = tempfile.mkdtemp(prefix="loom-slice-b-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        os.makedirs(os.path.join(tmp, "bench"))
        os.makedirs(os.path.join(tmp, "bin"))
        shutil.copyfile(BENCH_PY, os.path.join(tmp, "bench", "bench.py"))
        shutil.copyfile(LOOM_CLI, os.path.join(tmp, "bin", "loom"))
        if core_source is not None:
            os.makedirs(os.path.join(tmp, "loom"))
            with open(os.path.join(tmp, "loom", "__init__.py"), "w") as fh:
                fh.write("")
            with open(os.path.join(tmp, "loom", "core.py"), "w") as fh:
                fh.write(core_source)
        return tmp


class TestSpec(unittest.TestCase):
    def test_spec_exists_and_is_explicitly_not_ietf(self):
        with open(SPEC_MD, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("not an IETF RFC", text)

    def test_spec_covers_vocabulary_faults_abuse_limits(self):
        with open(SPEC_MD, encoding="utf-8") as fh:
            text = fh.read().lower()
        for term in (
            "warp",
            "weft",
            "draft",
            "shed",
            "broken",
            "tension",
            "pattern gaming",
            "tension spoofing",
            "starvation",
            "honest limits",
        ):
            self.assertIn(term, text, "SPEC.md is missing %r" % term)


class TestBenchRefusal(TempTreeTestCase):
    def test_bench_refuses_without_core_and_writes_nothing(self):
        tree = self.make_tree(core_source=None)
        output = os.path.join(tree, "bench", "results.json")
        result = run([os.path.join(tree, "bench", "bench.py")], cwd=tree)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(os.path.exists(output))
        self.assertIn("never fabricated", result.stderr)

    def test_bench_refusal_does_not_create_output_dir(self):
        tree = self.make_tree(core_source=None)
        output = os.path.join(tree, "nowhere", "results.json")
        result = run(
            [os.path.join(tree, "bench", "bench.py"), "--output", output],
            cwd=tree,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(os.path.exists(output))
        self.assertFalse(os.path.exists(os.path.join(tree, "nowhere")))


class TestBenchSuccess(TempTreeTestCase):
    def test_bench_runs_all_scenarios_policies_seeds(self):
        tree = self.make_tree(core_source=STUB_CORE)
        result = run([os.path.join(tree, "bench", "bench.py")], cwd=tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = os.path.join(tree, "bench", "results.json")
        with open(output, encoding="utf-8") as fh:
            data = json.load(fh)
        # 5 scenarios x 3 policies x 5 seeds.
        self.assertEqual(len(data["runs"]), 75)
        self.assertEqual(len(data["seeds"]), 5)
        self.assertEqual(
            sorted(data["scenarios"]),
            ["bursty", "fault", "mismatched", "patterned", "uniform"],
        )
        self.assertEqual(
            sorted(data["policies"]),
            ["event_loop", "loom", "thread_pool"],
        )
        summary = data["summary"]["uniform"]["loom"]
        self.assertEqual(summary["runs"], 5)
        # Stub completed == seed, seeds 1..5, mean is 3.0.
        self.assertEqual(summary["mean"]["completed"], 3.0)
        self.assertEqual(summary["mean"]["throughput"], 0.5)

    def test_bench_rejects_fewer_than_five_seeds(self):
        tree = self.make_tree(core_source=STUB_CORE)
        output = os.path.join(tree, "bench", "results.json")
        result = run(
            [os.path.join(tree, "bench", "bench.py"), "--seeds", "1,2,3"],
            cwd=tree,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse(os.path.exists(output))

    def test_bench_rejects_unknown_scenario(self):
        tree = self.make_tree(core_source=STUB_CORE)
        result = run(
            [os.path.join(tree, "bench", "bench.py"),
             "--scenarios", "uniform,nope"],
            cwd=tree,
        )
        self.assertEqual(result.returncode, 1, result.stderr)

    def test_bench_core_failure_is_exit_1_and_writes_nothing(self):
        tree = self.make_tree(core_source=BROKEN_CORE)
        output = os.path.join(tree, "bench", "results.json")
        result = run([os.path.join(tree, "bench", "bench.py")], cwd=tree)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse(os.path.exists(output))


class TestCli(TempTreeTestCase):
    def test_cli_has_python_shebang(self):
        with open(LOOM_CLI, encoding="utf-8") as fh:
            self.assertTrue(fh.readline().startswith("#!/usr/bin/env python3"))

    def test_demo_and_sim_refuse_without_core(self):
        tree = self.make_tree(core_source=None)
        for command in ("demo", "sim"):
            result = run([os.path.join(tree, "bin", "loom"), command], cwd=tree)
            self.assertEqual(result.returncode, 2, (command, result.stderr))
            self.assertIn("never", result.stderr)
            self.assertEqual(result.stdout, "")

    def test_cli_bench_refuses_without_core_and_writes_nothing(self):
        tree = self.make_tree(core_source=None)
        result = run([os.path.join(tree, "bin", "loom"), "bench"], cwd=tree)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(
            os.path.exists(os.path.join(tree, "bench", "results.json"))
        )

    def test_sim_prints_json_metrics_with_core(self):
        tree = self.make_tree(core_source=STUB_CORE)
        result = run(
            [os.path.join(tree, "bin", "loom"), "sim",
             "--policy", "loom", "--scenario", "fault", "--seed", "7"],
            cwd=tree,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["policy"], "loom")
        self.assertEqual(payload["scenario"], "fault")
        self.assertEqual(payload["seed"], 7)
        self.assertEqual(payload["metrics"]["completed"], 7)

    def test_demo_prints_summary_with_core(self):
        tree = self.make_tree(core_source=STUB_CORE)
        result = run([os.path.join(tree, "bin", "loom"), "demo"], cwd=tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("policy=loom", result.stdout)
        self.assertIn("completed: 1", result.stdout)

    def test_cli_bench_with_core_writes_results(self):
        tree = self.make_tree(core_source=STUB_CORE)
        result = run([os.path.join(tree, "bin", "loom"), "bench"], cwd=tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(
            os.path.exists(os.path.join(tree, "bench", "results.json"))
        )

    def test_usage_errors_are_exit_1(self):
        tree = self.make_tree(core_source=STUB_CORE)
        cli = os.path.join(tree, "bin", "loom")
        for args in (
            [],
            ["frobnicate"],
            ["sim", "--policy", "nope"],
            ["sim", "--scenario", "nope"],
            ["sim", "--seed", "notanint"],
        ):
            result = run([cli] + args, cwd=tree)
            self.assertEqual(result.returncode, 1, (args, result.stderr))

    def test_help_is_exit_0(self):
        tree = self.make_tree(core_source=None)
        result = run([os.path.join(tree, "bin", "loom"), "--help"], cwd=tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("demo", result.stdout)


if __name__ == "__main__":
    unittest.main()
