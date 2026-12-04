"""Command line interface: ``python -m bench <command>``."""

from __future__ import annotations

import argparse
import json
import sys
import time

from . import __version__
from .graders import DEFAULT_TIMEOUT_S, Grader, verify_task
from .runner import POLICIES, POLICY_ORDER, read_jsonl, render_markdown, run_experiment, summarize, write_outputs
from .tasks import TASKS, get_task


def _seeds(text: str) -> list:
    return [int(s) for s in text.split(",") if s.strip()]


def cmd_tasks(args) -> int:
    for t in TASKS:
        kinds = {}
        for c in t.checks:
            kinds[c.kind] = kinds.get(c.kind, 0) + 1
        print("%-20s %-15s diff=%.2f checks=%s mutants=%d  %s" % (
            t.task_id, t.category, t.difficulty, json.dumps(kinds, sort_keys=True), len(t.mutants), t.title))
    return 0


def cmd_verify(args) -> int:
    grader = Grader(timeout_s=args.timeout)
    tasks = [get_task(t) for t in args.task] if args.task else list(TASKS)
    t0 = time.perf_counter()
    bad = 0
    for t in tasks:
        r = verify_task(grader, t)
        status = "ok" if r["ok"] else "FAIL"
        print("%-4s %-20s mutants=%d kills=%s" % (status, t.task_id, r["mutants"], json.dumps(r["kills"], sort_keys=True)))
        for p in r["problems"]:
            print("       - %s" % p)
        bad += not r["ok"]
    print("verified %d tasks, %d failing, %d subprocess runs, %.1fs" % (
        len(tasks), bad, grader.subprocess_runs, time.perf_counter() - t0))
    return 1 if bad else 0


def cmd_run(args) -> int:
    seeds = _seeds(args.seeds)
    if args.policies is not None:
        policies = [p for p in args.policies.split(",") if p]
    else:
        policies = [] if args.adapter else list(POLICY_ORDER)
    unknown = [p for p in policies if p not in POLICIES]
    if unknown:
        print("unknown policies: %s (known: %s)" % (", ".join(unknown), ", ".join(POLICY_ORDER)), file=sys.stderr)
        return 2
    if not policies and not args.adapter:
        print("nothing to run: pass --policies or --adapter", file=sys.stderr)
        return 2
    tasks = [get_task(t) for t in args.tasks.split(",")] if args.tasks else list(TASKS)
    grader = Grader(timeout_s=args.timeout)
    t0 = time.perf_counter()
    records = run_experiment(grader, seeds, args.runs, policies=policies, tasks=tasks,
                             adapter=args.adapter, adapter_id=args.agent_id, jobs=args.jobs)
    config = {
        "seeds": seeds,
        "runs": args.runs,
        "policies": policies,
        "tasks": [t.task_id for t in tasks],
        "adapter_id": args.agent_id if args.adapter else None,
        "timeout_s": args.timeout,
        "bootstrap_resamples": args.bootstrap,
        "bench_version": __version__,
    }
    manifest = write_outputs(args.out, records, config, bootstrap_resamples=args.bootstrap)
    with open("%s/summary.md" % args.out, encoding="utf-8") as fh:
        print(fh.read())
    print("wrote %d trajectories to %s (%d subprocess runs, %.1fs)" % (
        len(records), args.out, grader.subprocess_runs, time.perf_counter() - t0))
    print("sha256 trajectories.jsonl = %s" % manifest["sha256"]["trajectories.jsonl"])
    return 0


def cmd_report(args) -> int:
    records = read_jsonl(args.jsonl)
    print(render_markdown(summarize(records, bootstrap_resamples=args.bootstrap), {"source": args.jsonl}))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m bench", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("tasks", help="list the 12 benchmark tasks").set_defaults(func=cmd_tasks)

    v = sub.add_parser("verify-tasks", help="check every task's structural invariants")
    v.add_argument("--task", action="append", help="limit to one task id (repeatable)")
    v.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    v.set_defaults(func=cmd_verify)

    r = sub.add_parser("run", help="run an experiment and write JSONL + Markdown")
    r.add_argument("--seeds", default="0,1,2", help="comma-separated master seeds (default 0,1,2)")
    r.add_argument("--runs", type=int, default=5, help="runs per task per seed (default 5)")
    r.add_argument("--policies", default=None, help="comma-separated reference policies (default: all four)")
    r.add_argument("--tasks", default=None, help="comma-separated task ids (default: all twelve)")
    r.add_argument("--out", default="results/latest", help="output directory")
    r.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="per-subprocess timeout seconds")
    r.add_argument("--jobs", type=int, default=None, help="parallel grading workers")
    r.add_argument("--bootstrap", type=int, default=2000, help="bootstrap resamples")
    r.add_argument("--agent-id", default="external-adapter", help="agent_id recorded for --adapter runs")
    r.add_argument("--adapter", nargs=argparse.REMAINDER,
                   help="external agent command; everything after --adapter is its argv (put it last)")
    r.set_defaults(func=cmd_run)

    rep = sub.add_parser("report", help="recompute the summary from a trajectories.jsonl")
    rep.add_argument("jsonl")
    rep.add_argument("--bootstrap", type=int, default=2000)
    rep.set_defaults(func=cmd_report)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
