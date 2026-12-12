#!/usr/bin/env python3
"""Benchmark harness for the Loom Protocol.

Runs ``loom.core.simulate`` across scenarios x policies x seeds
(at least 5 seeds) and writes ``bench/results.json``.

Honesty rule (CONTRACT.md): if the core is absent this refuses --
exit code 2, no results file created or overwritten. Numbers are
only ever produced by running the real core; nothing is fabricated,
estimated, or filled in. ``results.json`` is generated at integration
time and is not committed by hand.

Exit codes: 0 success, 2 core absent, 1 usage/other error.
Python 3 standard library only.
"""

import argparse
import json
import os
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUTPUT = os.path.join(REPO_ROOT, "bench", "results.json")

SCENARIOS = ["uniform", "patterned", "mismatched", "bursty", "fault"]
POLICIES = ["loom", "thread_pool", "event_loop"]
DEFAULT_SEEDS = [1, 2, 3, 4, 5]
MIN_SEEDS = 5


class CoreAbsent(Exception):
    """Raised when loom.core.simulate is not available."""


class BenchError(Exception):
    """Raised for benchmark failures other than a missing core."""


def load_simulate():
    """Return loom.core.simulate, or raise CoreAbsent.

    The repo root is put on sys.path so this works when invoked as
    ``python bench/bench.py`` from anywhere, not just the repo root.
    """
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)
    try:
        from loom.core import simulate
    except Exception as exc:  # ImportError, or core broken on import
        raise CoreAbsent(
            "loom.core is not available (%s: %s). Refusing to run the "
            "benchmark: results are only generated from the real core, "
            "never fabricated." % (type(exc).__name__, exc)
        ) from exc
    if not callable(simulate):
        raise CoreAbsent(
            "loom.core.simulate is not callable. Refusing to run the "
            "benchmark: results are only generated from the real core, "
            "never fabricated."
        )
    return simulate


def run_benchmark(simulate, scenarios, policies, seeds):
    """Run every scenario x policy x seed; return the results dict.

    Raises BenchError if any run fails or returns something that is
    not a JSON-serialisable dict. Nothing is written here, so a
    failure leaves no partial results file.
    """
    runs = []
    for scenario in scenarios:
        for policy in policies:
            for seed in seeds:
                try:
                    metrics = simulate(policy, scenario, seed)
                except Exception as exc:
                    raise BenchError(
                        "simulate(policy=%r, scenario=%r, seed=%r) "
                        "failed: %s: %s"
                        % (policy, scenario, seed, type(exc).__name__, exc)
                    ) from exc
                if not isinstance(metrics, dict):
                    raise BenchError(
                        "simulate(policy=%r, scenario=%r, seed=%r) "
                        "returned %s, expected a dict of metrics"
                        % (policy, scenario, seed, type(metrics).__name__)
                    )
                try:
                    json.dumps(metrics)
                except (TypeError, ValueError) as exc:
                    raise BenchError(
                        "metrics for policy=%r, scenario=%r, seed=%r "
                        "are not JSON-serialisable: %s"
                        % (policy, scenario, seed, exc)
                    ) from exc
                runs.append(
                    {
                        "scenario": scenario,
                        "policy": policy,
                        "seed": seed,
                        "metrics": metrics,
                    }
                )
    return {
        "generated_by": "bench/bench.py via loom.core.simulate",
        "scenarios": list(scenarios),
        "policies": list(policies),
        "seeds": list(seeds),
        "runs": runs,
        "summary": summarise(runs, scenarios, policies),
    }


def summarise(runs, scenarios, policies):
    """Mean of each numeric metric per scenario/policy across seeds."""
    summary = {}
    for scenario in scenarios:
        summary[scenario] = {}
        for policy in policies:
            rows = [
                r["metrics"]
                for r in runs
                if r["scenario"] == scenario and r["policy"] == policy
            ]
            means = {}
            keys = sorted({k for row in rows for k in row})
            for key in keys:
                values = [
                    row[key]
                    for row in rows
                    if isinstance(row.get(key), (int, float))
                    and not isinstance(row.get(key), bool)
                ]
                if values:
                    means[key] = sum(values) / len(values)
            summary[scenario][policy] = {"runs": len(rows), "mean": means}
    return summary


def write_results(results, output):
    """Write results JSON atomically (temp file in same dir + rename)."""
    out_dir = os.path.dirname(os.path.abspath(output))
    os.makedirs(out_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        dir=out_dir, prefix=".results-", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(results, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_path, output)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


class _Parser(argparse.ArgumentParser):
    # Exit code 2 is reserved for "core absent"; usage errors are 1.
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(1, "%s: error: %s\n" % (self.prog, message))


def _parse_csv(value, allowed, label):
    items = [part.strip() for part in value.split(",") if part.strip()]
    if not items:
        raise BenchError("no %s given" % label)
    unknown = [item for item in items if item not in allowed]
    if unknown:
        raise BenchError(
            "unknown %s: %s (choose from %s)"
            % (label, ", ".join(unknown), ", ".join(allowed))
        )
    return items


def _parse_seeds(value):
    try:
        seeds = [int(part) for part in value.split(",") if part.strip()]
    except ValueError:
        raise BenchError("seeds must be comma-separated integers: %r" % value)
    if len(set(seeds)) < MIN_SEEDS:
        raise BenchError(
            "benchmark requires at least %d distinct seeds, got %d"
            % (MIN_SEEDS, len(set(seeds)))
        )
    return seeds


def build_parser():
    parser = _Parser(
        prog="bench.py",
        description=(
            "Run loom.core.simulate across scenarios x policies x "
            "seeds and write bench/results.json. Refuses (exit 2, no "
            "results file) if the core is absent."
        ),
    )
    parser.add_argument(
        "--seeds",
        default=",".join(str(s) for s in DEFAULT_SEEDS),
        help="comma-separated seeds, at least %d distinct "
        "(default: 1,2,3,4,5)" % MIN_SEEDS,
    )
    parser.add_argument(
        "--scenarios",
        default=",".join(SCENARIOS),
        help="comma-separated scenarios (default: all)",
    )
    parser.add_argument(
        "--policies",
        default=",".join(POLICIES),
        help="comma-separated policies (default: all)",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help="results file to write (default: bench/results.json)",
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        seeds = _parse_seeds(args.seeds)
        scenarios = _parse_csv(args.scenarios, SCENARIOS, "scenarios")
        policies = _parse_csv(args.policies, POLICIES, "policies")
    except BenchError as exc:
        print("bench: error: %s" % exc, file=sys.stderr)
        return 1

    # Core check comes before touching the output path: when the core
    # is absent we must not create, truncate, or overwrite any file.
    try:
        simulate = load_simulate()
    except CoreAbsent as exc:
        print("bench: %s" % exc, file=sys.stderr)
        return 2

    try:
        results = run_benchmark(simulate, scenarios, policies, seeds)
        write_results(results, args.output)
    except BenchError as exc:
        print("bench: error: %s" % exc, file=sys.stderr)
        return 1
    except OSError as exc:
        print("bench: error: cannot write results: %s" % exc, file=sys.stderr)
        return 1

    print(
        "bench: %d runs (%d scenarios x %d policies x %d seeds) -> %s"
        % (
            len(results["runs"]),
            len(scenarios),
            len(policies),
            len(seeds),
            args.output,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
