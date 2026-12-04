"""Test suite: task invariants, grader isolation, statistics, reproducibility.

Run with:  python -B -m unittest discover -s tests -v
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bench import stats  # noqa: E402
from bench.graders import Grader, analyze_tests, verify_task  # noqa: E402
from bench.runner import (  # noqa: E402
    POLICY_ORDER,
    read_jsonl,
    run_experiment,
    summarize,
    to_jsonl,
    write_outputs,
)
from bench.tasks import TASKS, Mutant, get_task  # noqa: E402

GRADER = Grader()  # shared content-addressed cache keeps the suite fast


def _run_cli(*args, timeout=600):
    return subprocess.run([sys.executable, "-B", "-m", "bench", *args], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", timeout=timeout)


class TaskInvariantTests(unittest.TestCase):
    def test_exactly_twelve_unique_tasks(self):
        self.assertEqual(len(TASKS), 12)
        self.assertEqual(len({t.task_id for t in TASKS}), 12)
        for t in TASKS:
            kinds = {c.kind for c in t.checks}
            self.assertTrue({"public", "hidden", "edge"} <= kinds, t.task_id)
            self.assertGreaterEqual(len(t.mutants), 3, t.task_id)

    def test_every_task_satisfies_its_invariants(self):
        for task in TASKS:
            with self.subTest(task=task.task_id):
                report = verify_task(GRADER, task)
                self.assertTrue(report["ok"], report["problems"])

    def test_verifier_rejects_a_task_whose_partial_patch_is_correct(self):
        broken = dataclasses.replace(get_task("merge-intervals"), partial=get_task("merge-intervals").fix)
        report = verify_task(GRADER, broken)
        self.assertFalse(report["ok"])
        self.assertIn("partial patch must fail hidden checks", report["problems"])

    def test_verifier_rejects_an_equivalent_mutant(self):
        task = get_task("leftmost-search")
        # mid = lo turns binary search into a linear scan: same results, so no check can kill it.
        equivalent = Mutant("equivalent", "mid = (lo + hi) // 2", "mid = lo")
        report = verify_task(GRADER, dataclasses.replace(task, mutants=task.mutants + (equivalent,)))
        self.assertFalse(report["ok"])
        self.assertIn("hidden checks must kill mutant equivalent", report["problems"])

    def test_mutation_site_must_be_unique(self):
        task = get_task("leftmost-search")
        with self.assertRaises(ValueError):
            task.mutant_source(Mutant("ambiguous", "lo", "hi"))


class GradingClassificationTests(unittest.TestCase):
    def grade(self, task_id, kind, variant):
        task = get_task(task_id)
        return GRADER.grade(task, task.candidate(kind), task.agent_tests(variant))

    def test_failure_classes(self):
        cases = [
            ("leftmost-search", "fix", "strong", "none", True),
            ("leftmost-search", "fix", "weak", "weak_tests", True),
            ("leftmost-search", "fix", "vacuous", "vacuous_tests", True),
            ("leftmost-search", "partial", "strong", "test_failure", False),
            ("leftmost-search", "buggy", "strong", "no_change", False),
            ("leftmost-search", "syntax", "strong", "syntax_error", False),
            ("once-initializer", "wrong", "strong", "timeout", False),
        ]
        for task_id, kind, variant, expected, passed in cases:
            with self.subTest(task=task_id, kind=kind, variant=variant):
                g = self.grade(task_id, kind, variant)
                self.assertEqual(g["failure_class"], expected)
                self.assertEqual(g["passed"], passed)

    def test_tests_that_fail_on_the_reference_earn_no_mutant_credit(self):
        task = get_task("merge-intervals")
        bad_tests = "from solution import *\n\n\ndef test_wrong_expectation():\n    assert merge_intervals([]) == [(0, 0)]\n"
        g = GRADER.grade(task, task.fix, bad_tests)
        self.assertTrue(g["passed"])
        self.assertFalse(g["tests_valid"])
        self.assertEqual(g["mutants_killed"], 0)
        self.assertEqual(g["failure_class"], "invalid_tests")


class GraderIsolationTests(unittest.TestCase):
    def setUp(self):
        self.task = get_task("merge-intervals")
        self.hidden = self.task.hidden_tests()

    def test_early_exit_cannot_fake_a_pass(self):
        sol = "import os\nos._exit(0)\n" + self.task.fix
        self.assertEqual(GRADER.run(sol, self.hidden).status, "crash")

    def test_forged_sentinel_without_nonce_is_rejected(self):
        sol = ("import os, sys\n"
               "sys.stdout.write('\\n@@CARB-HARNESS@@' + '{\"nonce\": \"x\", \"collected\": 9, \"passed\": 9, "
               "\"failures\": [], \"error\": null}' + '\\n')\nsys.stdout.flush()\nos._exit(0)\n")
        self.assertEqual(GRADER.run(sol, self.hidden).status, "crash")

    def test_sys_exit_at_import_is_an_import_error(self):
        sol = "raise SystemExit(0)\n"
        self.assertEqual(GRADER.run(sol, self.hidden).status, "error")

    def test_infinite_loop_times_out(self):
        quick = Grader(timeout_s=2.0)
        sol = "while True:\n    pass\n"
        self.assertEqual(quick.run(sol, self.hidden).status, "timeout")

    def test_submission_runs_outside_the_repository_and_leaves_no_files(self):
        probe = "probe_%s.txt" % os.getpid()
        sol = (
            "import os\n"
            "CWD = os.getcwd()\n"
            "open(%r, 'w').write('x')\n" % probe
            + self.task.fix
        )
        tests = (
            "from solution import *\nimport os, sys\n\n\n"
            "def test_isolated_cwd():\n"
            "    assert os.path.abspath(CWD) != os.path.abspath(%r)\n"
            "    assert not any(os.path.abspath(p) == os.path.abspath(%r) for p in sys.path)\n"
            % (ROOT, ROOT)
        )
        result = GRADER.run(sol, tests)
        self.assertEqual(result.status, "pass", result)
        self.assertFalse(os.path.exists(os.path.join(ROOT, probe)))
        self.assertFalse(os.path.exists(os.path.join(os.getcwd(), probe)))

    def test_zero_collected_tests_is_an_error_not_a_pass(self):
        self.assertEqual(GRADER.run(self.task.fix, "from solution import *\n").status, "error")


class VacuousTestDetectionTests(unittest.TestCase):
    def test_vacuous_patterns(self):
        vacuous = [
            "def test_a():\n    pass\n",
            "def test_a():\n    assert True\n",
            "def test_a():\n    assert 1\n",
            "def test_a():\n    x = 3\n    assert x == x\n",
            "def helper():\n    assert f() == 1\n",
            "def test_a(:\n",
            "",
        ]
        for src in vacuous:
            with self.subTest(src=src):
                self.assertTrue(analyze_tests(src)["vacuous"])

    def test_real_assertions(self):
        real = [
            "def test_a():\n    assert f(1) == 2\n",
            "def test_a(self):\n    self.assertEqual(f(1), 2)\n",
            "def test_a():\n    with pytest.raises(ValueError):\n        f(-1)\n",
            "def test_a():\n    try:\n        f(-1)\n    except ValueError:\n        pass\n    else:\n        raise AssertionError('no error')\n",
        ]
        for src in real:
            with self.subTest(src=src):
                self.assertFalse(analyze_tests(src)["vacuous"])


class StatsTests(unittest.TestCase):
    def test_pass_at_k_matches_exact_combinatorial_form(self):
        for n in range(1, 21):
            for c in range(0, n + 1):
                for k in range(1, n + 1):
                    exact = 1 - Fraction(math.comb(n - c, k), math.comb(n, k))
                    self.assertAlmostEqual(stats.pass_at_k(n, c, k), float(exact), places=12)

    def test_pass_at_k_known_values(self):
        self.assertAlmostEqual(stats.pass_at_k(5, 1, 1), 0.2)
        self.assertAlmostEqual(stats.pass_at_k(10, 3, 5), 1 - 21 / 252)
        self.assertEqual(stats.pass_at_k(10, 0, 10), 0.0)
        self.assertEqual(stats.pass_at_k(10, 6, 5), 1.0)
        with self.assertRaises(ValueError):
            stats.pass_at_k(5, 6, 1)

    def test_wilson_matches_independent_quadratic_solution(self):
        z = stats.Z_95
        for x, n in [(0, 10), (1, 10), (5, 10), (81, 263), (180, 180), (37, 120)]:
            p = x / n
            a = 1 + z * z / n
            b = -(2 * p + z * z / n)
            c = p * p
            disc = math.sqrt(b * b - 4 * a * c)
            lo, hi = (-b - disc) / (2 * a), (-b + disc) / (2 * a)
            wl, wh = stats.wilson_interval(x, n)
            self.assertAlmostEqual(wl, max(0.0, lo), places=10)
            self.assertAlmostEqual(wh, min(1.0, hi), places=10)

    def test_wilson_known_value(self):
        lo, hi = stats.wilson_interval(0, 10)
        self.assertEqual(lo, 0.0)
        self.assertAlmostEqual(hi, 3.8414588206941245 / 13.841458820694124, places=12)

    def test_mcnemar_exact_known_values(self):
        def pairs(b, c, ties=5):
            return [(True, False)] * b + [(False, True)] * c + [(True, True)] * ties
        self.assertAlmostEqual(stats.mcnemar(pairs(1, 6))["exact_p"], 0.125)
        self.assertAlmostEqual(stats.mcnemar(pairs(0, 5))["exact_p"], 0.0625)
        self.assertAlmostEqual(stats.mcnemar(pairs(3, 3))["exact_p"], 1.0)
        res = stats.mcnemar(pairs(10, 20))
        self.assertAlmostEqual(res["chi2_cc"], 2.7)
        self.assertEqual((res["a_only"], res["b_only"], res["discordant"], res["n_pairs"]), (10, 20, 30, 35))
        self.assertEqual(stats.mcnemar(pairs(0, 0))["exact_p"], 1.0)

    def test_chi_square_tail_matches_published_critical_values(self):
        for crit, alpha in [(3.841458820694124, 0.05), (6.634896601021214, 0.01), (10.827566170662733, 0.001)]:
            self.assertAlmostEqual(stats.chi2_sf_df1(crit), alpha, places=9)

    def test_bootstrap_is_deterministic_and_brackets_the_mean(self):
        values = [0.1, 0.4, 0.35, 0.8, 0.55, 0.6, 0.2, 0.9]
        a = stats.bootstrap_ci(values, seed=7)
        b = stats.bootstrap_ci(values, seed=7)
        self.assertEqual(a, b)
        mean = sum(values) / len(values)
        self.assertLess(a[0], mean)
        self.assertGreater(a[1], mean)
        self.assertEqual(stats.bootstrap_ci([0.5] * 6), (0.5, 0.5))
        self.assertEqual(stats.paired_bootstrap_diff_ci([1.0] * 5, [1.0] * 5), (0.0, 0.0))


class ReproducibilityTests(unittest.TestCase):
    def test_same_config_gives_identical_bytes_with_independent_graders(self):
        tasks = [get_task("leftmost-search"), get_task("semver-compare")]
        a = to_jsonl(run_experiment(Grader(), [3], 2, tasks=tasks, jobs=2))
        b = to_jsonl(run_experiment(GRADER, [3], 2, tasks=tasks, jobs=4))
        self.assertEqual(a, b)
        self.assertEqual(len(a.splitlines()), 2 * 2 * len(POLICY_ORDER))

    def test_committed_reference_results_reproduce_byte_for_byte(self):
        with open(os.path.join(ROOT, "results", "reference", "manifest.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        cfg = manifest["config"]
        records = run_experiment(GRADER, cfg["seeds"], cfg["runs"])
        with tempfile.TemporaryDirectory() as tmp:
            fresh = write_outputs(tmp, records, cfg, bootstrap_resamples=cfg["bootstrap_resamples"])
        self.assertEqual(fresh["sha256"], manifest["sha256"])

    def test_records_have_the_canonical_schema(self):
        recs = read_jsonl(os.path.join(ROOT, "results", "reference", "trajectories.jsonl"))
        required = {"task_id", "agent_id", "run_idx", "passed", "mutants_killed", "elapsed_ms", "tokens",
                    "cost_usd", "failure_class"}
        self.assertEqual(len(recs), 720)
        for r in recs:
            self.assertTrue(required <= set(r))
            self.assertLessEqual(r["mutants_killed"], r["mutants_total"])
            if r["verified"]:
                self.assertTrue(r["passed"])
        summary = summarize(recs)
        self.assertEqual(list(summary["agents"]), list(POLICY_ORDER))


class CliEndToEndTests(unittest.TestCase):
    def test_run_and_report_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "run")
            proc = _run_cli("run", "--tasks", "merge-intervals,lru-cache", "--seeds", "0", "--runs", "2",
                            "--out", out, "--bootstrap", "200")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("Reliability by agent", proc.stdout)
            with open(os.path.join(out, "manifest.json"), encoding="utf-8") as fh:
                manifest = json.load(fh)
            with open(os.path.join(out, "trajectories.jsonl"), "rb") as fh:
                self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), manifest["sha256"]["trajectories.jsonl"])
            rep = _run_cli("report", os.path.join(out, "trajectories.jsonl"), "--bootstrap", "200")
            self.assertEqual(rep.returncode, 0, rep.stderr)
            self.assertIn("Paired comparisons", rep.stdout)

    def test_external_adapter_is_graded_like_any_agent(self):
        adapter = os.path.join(ROOT, "examples", "adapters", "noop_adapter.py")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "adapter")
            proc = _run_cli("run", "--tasks", "token-bucket", "--seeds", "0", "--runs", "2", "--out", out,
                            "--agent-id", "noop", "--adapter", sys.executable, adapter)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            recs = read_jsonl(os.path.join(out, "trajectories.jsonl"))
        self.assertEqual(len(recs), 2)
        for r in recs:
            self.assertEqual(r["agent_id"], "noop")
            self.assertFalse(r["passed"])
            self.assertEqual(r["failure_class"], "no_change")
            self.assertTrue(r["vacuous_tests"])

    def test_broken_adapter_is_recorded_as_adapter_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "broken")
            proc = _run_cli("run", "--tasks", "token-bucket", "--seeds", "0", "--runs", "1", "--out", out,
                            "--adapter", sys.executable, "-c", "import sys; sys.exit(3)")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            recs = read_jsonl(os.path.join(out, "trajectories.jsonl"))
        self.assertEqual([r["failure_class"] for r in recs], ["adapter_error"])

    def test_verify_tasks_command(self):
        proc = _run_cli("verify-tasks", "--task", "csv-quoted-split", "--task", "safe-path-join")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("2 tasks, 0 failing", proc.stdout)


class RepositoryHygieneTests(unittest.TestCase):
    FORBIDDEN_CHARS = ("\u2014", "\u2013")
    HOME_PATH = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+\w|/home/[a-z]\w*/|/Users/[a-z]\w*/")

    def _files(self):
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in {".git", "__pycache__"}]
            for name in files:
                if name.endswith((".py", ".md", ".yml", ".json", ".jsonl", ".txt", ".toml", ".cfg")) or name in {"LICENSE", ".gitignore"}:
                    yield os.path.join(base, name)

    def test_no_long_dashes_or_home_paths(self):
        for path in self._files():
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for ch in self.FORBIDDEN_CHARS:
                self.assertNotIn(ch, text, "%s contains U+%04X" % (path, ord(ch)))
            self.assertIsNone(self.HOME_PATH.search(text), "%s contains an absolute home path" % path)


if __name__ == "__main__":
    unittest.main()
