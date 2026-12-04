"""Experiment runner: reference agent policies, external adapters, summaries.

Reference policies are SIMULATED. They do not call a model. Each one draws
candidate patches and test suites from a task's fixed candidate pool with a
seeded RNG, then exercises the real grader (public checks, verifier checks,
hidden checks, mutation runs) exactly as a real agent would be graded. This
makes the harness and the statistics fully reproducible; it does not measure
any real model. Real agents plug in through ``--adapter``.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import subprocess
import time
from dataclasses import dataclass

from . import stats
from .graders import Grader, compiles
from .tasks import TASKS, Task

CANDIDATE_KINDS = ("fix", "partial", "wrong", "buggy", "syntax")
TEST_VARIANTS = ("full", "strong", "weak", "vacuous")

BASE_SKILL = 0.80
DIFFICULTY_PENALTY = 0.60
FEEDBACK_GAIN = 0.20
FEEDBACK_TOKENS = 220
VERIFIER_WEIGHTS = {"full": 0.60, "strong": 0.30, "weak": 0.10}


@dataclass(frozen=True)
class PolicySpec:
    name: str
    max_attempts: int
    runs_public_tests: bool
    retries_on_feedback: bool
    verifier: bool
    tests_weights: dict
    gen_usd_per_mtok: float = 6.0
    verifier_usd_per_mtok: float = 12.0
    description: str = ""


POLICIES = {
    "zero-shot-naive": PolicySpec(
        "zero-shot-naive", 1, False, False, False, {"vacuous": 0.50, "weak": 0.35, "strong": 0.15},
        description="One sample, no execution, tests written without running them.",
    ),
    "single-pass-tested": PolicySpec(
        "single-pass-tested", 1, True, False, False, {"vacuous": 0.10, "weak": 0.40, "strong": 0.50},
        description="One sample, runs public checks once, writes stronger tests, never retries.",
    ),
    "retry-with-error-feedback": PolicySpec(
        "retry-with-error-feedback", 3, True, True, False, {"vacuous": 0.10, "weak": 0.40, "strong": 0.50},
        description="Up to 3 attempts; public-check failures are fed back to the generator.",
    ),
    "cross-model-verifier-loop": PolicySpec(
        "cross-model-verifier-loop", 3, True, True, True, {"vacuous": 0.10, "weak": 0.40, "strong": 0.50},
        description=(
            "Up to 3 rounds; after public checks pass, an independent verifier (separate RNG "
            "stream, standing in for a different model family) writes its own tests and rejects "
            "the patch if they fail. The verifier's tests are submitted."
        ),
    ),
}
POLICY_ORDER = tuple(POLICIES)


def derive_seed(*parts) -> int:
    h = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big")


def _tokens(text: str) -> int:
    return int(math.ceil(len(text) / 4.0))


def _pick(rng: random.Random, weights: dict) -> str:
    r = rng.random()
    acc = 0.0
    items = list(weights.items())
    for key, w in items:
        acc += w
        if r < acc:
            return key
    return items[-1][0]


def sample_candidate(rng: random.Random, task: Task, feedback_rounds: int) -> str:
    q = BASE_SKILL * (1.0 - DIFFICULTY_PENALTY * task.difficulty) + FEEDBACK_GAIN * feedback_rounds
    q = min(q, 0.95)
    rest = 1.0 - q
    damp = 0.3 if feedback_rounds else 1.0
    raw = {"partial": 0.45, "wrong": 0.35, "buggy": 0.10 * damp, "syntax": 0.10 * damp}
    total = sum(raw.values())
    weights = {"fix": q}
    weights.update({k: rest * v / total for k, v in raw.items()})
    return _pick(rng, weights)


def run_policy_trial(grader: Grader, policy: PolicySpec, task: Task, master_seed: int, run_idx: int) -> dict:
    instance_seed = derive_seed("instance", master_seed, task.task_id, run_idx)
    rng = random.Random(instance_seed)  # common random numbers across policies
    vrng = random.Random(derive_seed("verifier", instance_seed))
    prompt_tokens = _tokens(task.prompt + task.buggy + task.public_tests())
    gen_tokens = 0
    ver_tokens = 0
    elapsed_ms = 0
    feedback = 0
    solution = tests = ""
    attempts = 0
    for attempt in range(1, policy.max_attempts + 1):
        attempts = attempt
        kind = sample_candidate(rng, task, feedback)
        variant = _pick(rng, policy.tests_weights)
        solution = task.candidate(kind)
        tests = task.agent_tests(variant)
        out_tokens = _tokens(solution) + _tokens(tests)
        gen_tokens += prompt_tokens + out_tokens + (FEEDBACK_TOKENS if feedback else 0)
        elapsed_ms += 900 + 12 * out_tokens
        ok = True
        if policy.runs_public_tests:
            elapsed_ms += 400
            ok = grader.run(solution, task.public_tests()).ok
        if ok and policy.verifier:
            vvariant = _pick(vrng, VERIFIER_WEIGHTS)
            vtests = task.agent_tests(vvariant)
            ver_tokens += prompt_tokens + _tokens(solution) + _tokens(vtests)
            elapsed_ms += 1200 + 12 * _tokens(vtests) + 400
            tests = vtests
            ok = grader.run(solution, vtests).ok
        if ok or not policy.retries_on_feedback:
            break
        feedback += 1
    graded = grader.grade(task, solution, tests)
    cost = gen_tokens / 1e6 * policy.gen_usd_per_mtok + ver_tokens / 1e6 * policy.verifier_usd_per_mtok
    return _record(task, policy.name, master_seed, run_idx, attempts, graded, elapsed_ms,
                   gen_tokens + ver_tokens, cost)


def _record(task, agent_id, seed, run_idx, attempts, graded, elapsed_ms, tokens, cost) -> dict:
    verified = bool(
        graded["passed"] and not graded["vacuous_tests"] and graded["tests_valid"]
        and graded["mutants_killed"] == graded["mutants_total"]
    )
    return {
        "task_id": task.task_id,
        "agent_id": agent_id,
        "seed": seed,
        "run_idx": run_idx,
        "attempts": attempts,
        "passed": graded["passed"],
        "verified": verified,
        "mutants_killed": graded["mutants_killed"],
        "mutants_total": graded["mutants_total"],
        "vacuous_tests": graded["vacuous_tests"],
        "tests_valid": graded["tests_valid"],
        "elapsed_ms": int(elapsed_ms),
        "tokens": int(tokens),
        "cost_usd": round(cost, 6),
        "failure_class": graded["failure_class"],
    }


# ---------------------------------------------------------------------------
# External adapters
# ---------------------------------------------------------------------------
def run_adapter_trial(grader: Grader, argv: list, agent_id: str, task: Task, master_seed: int,
                      run_idx: int, timeout_s: float = 600.0) -> dict:
    """Run an external agent command once.

    The command receives one JSON object on stdin with keys task_id, title,
    prompt, buggy_source, public_tests, seed and run_idx, and must print one
    JSON object with ``solution`` (module source) and ``tests`` (test module
    source), optionally ``tokens`` and ``cost_usd``. elapsed_ms is wall-clock.
    """
    payload = {
        "task_id": task.task_id,
        "title": task.title,
        "prompt": task.prompt,
        "buggy_source": task.buggy,
        "public_tests": task.public_tests(),
        "seed": master_seed,
        "run_idx": run_idx,
    }
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(argv, input=json.dumps(payload), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout_s)
        elapsed = (time.perf_counter() - t0) * 1000.0
        if proc.returncode != 0:
            raise RuntimeError("adapter exited with %d: %s" % (proc.returncode, proc.stderr.strip()[:200]))
        reply = json.loads(proc.stdout)
        solution = str(reply["solution"])
        tests = str(reply.get("tests", ""))
        tokens = int(reply.get("tokens", 0))
        cost = float(reply.get("cost_usd", 0.0))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.TimeoutExpired) as exc:
        elapsed = (time.perf_counter() - t0) * 1000.0
        rec = _record(task, agent_id, master_seed, run_idx, 1,
                      {"passed": False, "mutants_killed": 0, "mutants_total": len(task.mutants),
                       "vacuous_tests": True, "tests_valid": False, "failure_class": "adapter_error"},
                      elapsed, 0, 0.0)
        rec["adapter_error"] = "%s: %s" % (type(exc).__name__, str(exc)[:200])
        return rec
    graded = grader.grade(task, solution, tests)
    return _record(task, agent_id, master_seed, run_idx, 1, graded, elapsed, tokens, cost)


# ---------------------------------------------------------------------------
# Experiments
# ---------------------------------------------------------------------------
def prewarm(grader: Grader, tasks, jobs=None) -> None:
    """Grade every reachable (candidate, suite) pair in parallel up front so the
    sequential policy simulation only reads the cache."""
    pairs = []
    for task in tasks:
        suites = [task.public_tests(), task.hidden_tests()] + [task.agent_tests(v) for v in TEST_VARIANTS]
        for kind in CANDIDATE_KINDS:
            sol = task.candidate(kind)
            if compiles(sol):
                pairs.extend((sol, s) for s in suites)
        for v in TEST_VARIANTS:
            pairs.extend(grader.mutation_pairs(task, task.agent_tests(v)))
    grader.run_many(pairs, jobs=jobs)


def run_experiment(grader: Grader, seeds, runs: int, policies=POLICY_ORDER, tasks=TASKS,
                   adapter=None, adapter_id="external-adapter", jobs=None) -> list:
    records = []
    if policies:
        prewarm(grader, tasks, jobs=jobs)
    for name in policies:
        policy = POLICIES[name]
        for task in tasks:
            for seed in seeds:
                for r in range(runs):
                    records.append(run_policy_trial(grader, policy, task, seed, r))
    if adapter:
        for task in tasks:
            for seed in seeds:
                for r in range(runs):
                    records.append(run_adapter_trial(grader, adapter, adapter_id, task, seed, r))
    return records


def to_jsonl(records) -> str:
    return "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in records)


def read_jsonl(path: str) -> list:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


# ---------------------------------------------------------------------------
# Summaries
# ---------------------------------------------------------------------------
def summarize(records, bootstrap_resamples: int = 2000) -> dict:
    agents = list(dict.fromkeys(r["agent_id"] for r in records))
    out = {"agents": {}, "comparisons": [], "n_records": len(records)}
    by_agent = {a: [r for r in records if r["agent_id"] == a] for a in agents}
    for agent, recs in by_agent.items():
        n = len(recs)
        passed = sum(r["passed"] for r in recs)
        verified = sum(r["verified"] for r in recs)
        task_ids = list(dict.fromkeys(r["task_id"] for r in recs))
        per_task = []
        task_rates = []
        for tid in task_ids:
            tr = [r for r in recs if r["task_id"] == tid]
            per_task.append((len(tr), sum(r["passed"] for r in tr)))
            task_rates.append(sum(r["passed"] for r in tr) / len(tr))
        n_min = min(nn for nn, _ in per_task)
        pass_k = {str(k): stats.mean_pass_at_k(per_task, k) for k in (1, 5, 10) if k <= n_min}
        mut_scores = [r["mutants_killed"] / r["mutants_total"] for r in recs if r["mutants_total"]]
        failures = {}
        for r in recs:
            failures[r["failure_class"]] = failures.get(r["failure_class"], 0) + 1
        total_cost = sum(r["cost_usd"] for r in recs)
        out["agents"][agent] = {
            "trials": n,
            "tasks": len(task_ids),
            "pass_rate": passed / n,
            "pass_rate_wilson95": stats.wilson_interval(passed, n),
            "pass_rate_task_bootstrap95": stats.bootstrap_ci(task_rates, n_resamples=bootstrap_resamples,
                                                             seed=derive_seed("boot", agent) % (2 ** 31)),
            "pass_at_k": pass_k,
            "verified_rate": verified / n,
            "verified_rate_wilson95": stats.wilson_interval(verified, n),
            "mean_mutation_score": sum(mut_scores) / len(mut_scores) if mut_scores else 0.0,
            "vacuous_test_rate": sum(r["vacuous_tests"] for r in recs) / n,
            "mean_attempts": sum(r["attempts"] for r in recs) / n,
            "mean_tokens": sum(r["tokens"] for r in recs) / n,
            "mean_cost_usd": total_cost / n,
            "cost_per_verified_usd": (total_cost / verified) if verified else None,
            "mean_elapsed_ms": sum(r["elapsed_ms"] for r in recs) / n,
            "failure_classes": dict(sorted(failures.items())),
        }
    pairs_to_compare = []
    if len(agents) > 1:
        base = agents[0]
        pairs_to_compare = [(a, base) for a in agents[1:]]
        if "cross-model-verifier-loop" in agents and "retry-with-error-feedback" in agents:
            pairs_to_compare.append(("cross-model-verifier-loop", "retry-with-error-feedback"))
    for a, b in pairs_to_compare:
        ka = {(r["task_id"], r["seed"], r["run_idx"]): r for r in by_agent[a]}
        kb = {(r["task_id"], r["seed"], r["run_idx"]): r for r in by_agent[b]}
        keys = sorted(set(ka) & set(kb))
        for metric in ("passed", "verified"):
            res = stats.mcnemar([(ka[k][metric], kb[k][metric]) for k in keys])
            diff = stats.paired_bootstrap_diff_ci(
                [float(ka[k][metric]) for k in keys], [float(kb[k][metric]) for k in keys],
                n_resamples=bootstrap_resamples, seed=derive_seed("pair", a, b, metric) % (2 ** 31))
            res.update({"a": a, "b": b, "metric": metric,
                        "rate_a": sum(ka[k][metric] for k in keys) / len(keys),
                        "rate_b": sum(kb[k][metric] for k in keys) / len(keys),
                        "diff_bootstrap95": diff})
            out["comparisons"].append(res)
    return out


def _pct(x) -> str:
    return "%.1f%%" % (100.0 * x)


def _ci(ci) -> str:
    return "[%.1f, %.1f]" % (100.0 * ci[0], 100.0 * ci[1])


def _p(p) -> str:
    return "<0.0001" if p < 1e-4 else "%.4f" % p


def render_markdown(summary: dict, config: dict) -> str:
    lines = ["# Benchmark summary", ""]
    lines.append("Config: `%s`" % json.dumps(config, sort_keys=True))
    lines.append("")
    lines.append("## Reliability by agent")
    lines.append("")
    lines.append("| Agent | Trials | Pass@1 | Wilson 95% | Task bootstrap 95% | Pass@5 | Pass@10 | Verified | Verified Wilson 95% | Mutation score | Vacuous tests | Attempts | Tokens | Cost/trial USD | Cost/verified USD |")
    lines.append("|---|---:|---:|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|")
    for agent, s in summary["agents"].items():
        pk = s["pass_at_k"]
        cpv = s["cost_per_verified_usd"]
        lines.append("| %s | %d | %s | %s | %s | %s | %s | %s | %s | %s | %s | %.2f | %.0f | %.4f | %s |" % (
            agent, s["trials"], _pct(s["pass_rate"]), _ci(s["pass_rate_wilson95"]),
            _ci(s["pass_rate_task_bootstrap95"]),
            _pct(pk["5"]) if "5" in pk else "n/a", _pct(pk["10"]) if "10" in pk else "n/a",
            _pct(s["verified_rate"]), _ci(s["verified_rate_wilson95"]),
            _pct(s["mean_mutation_score"]), _pct(s["vacuous_test_rate"]), s["mean_attempts"],
            s["mean_tokens"], s["mean_cost_usd"], "%.4f" % cpv if cpv is not None else "n/a"))
    lines.append("")
    lines.append("## Failure taxonomy (trial counts)")
    lines.append("")
    classes = sorted({c for s in summary["agents"].values() for c in s["failure_classes"]})
    lines.append("| Agent | " + " | ".join(classes) + " |")
    lines.append("|---|" + "---:|" * len(classes))
    for agent, s in summary["agents"].items():
        lines.append("| %s | %s |" % (agent, " | ".join(str(s["failure_classes"].get(c, 0)) for c in classes)))
    if summary["comparisons"]:
        lines.append("")
        lines.append("## Paired comparisons (McNemar on identical task instances)")
        lines.append("")
        lines.append("| A | B | Metric | Rate A | Rate B | A only | B only | Exact p | Chi-square (cc) | Chi-square p | Diff bootstrap 95% |")
        lines.append("|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|")
        for c in summary["comparisons"]:
            lines.append("| %s | %s | %s | %s | %s | %d | %d | %s | %.3f | %s | %s |" % (
                c["a"], c["b"], c["metric"], _pct(c["rate_a"]), _pct(c["rate_b"]), c["a_only"], c["b_only"],
                _p(c["exact_p"]), c["chi2_cc"], _p(c["chi2_p"]), _ci(c["diff_bootstrap95"])))
    lines.append("")
    return "\n".join(lines)


def round_floats(obj, digits: int = 10):
    """Round floats so outputs do not depend on last-ulp differences between
    platform math libraries (erfc, exp) when hashes are compared across OSes."""
    if isinstance(obj, float):
        return float("%.*g" % (digits, obj))
    if isinstance(obj, dict):
        return {k: round_floats(v, digits) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [round_floats(v, digits) for v in obj]
    return obj


def write_outputs(out_dir: str, records, config: dict, bootstrap_resamples: int = 2000) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    jsonl = to_jsonl(records)
    summary = round_floats(summarize(records, bootstrap_resamples=bootstrap_resamples))
    md = render_markdown(summary, config)
    files = {
        "trajectories.jsonl": jsonl,
        "summary.json": json.dumps(summary, indent=2, sort_keys=True) + "\n",
        "summary.md": md,
    }
    for name, text in files.items():
        with open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    manifest = {
        "config": config,
        "sha256": {name: hashlib.sha256(text.encode("utf-8")).hexdigest() for name, text in files.items()},
    }
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest
