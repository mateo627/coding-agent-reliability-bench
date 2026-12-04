# coding-agent-reliability-bench

A reproducible harness for comparing coding agents on identical software engineering tasks, with grading that goes beyond Pass@1. Python 3.11+ standard library only. No dependencies.

Each submission (a patch plus the agent's own tests) is graded three ways:

1. **Hidden tests** run in an isolated `python -I -B` subprocess in a throwaway directory, with a timeout and a nonce-authenticated report.
2. **AST vacuity check**: are the agent's tests actually asserting anything?
3. **Mutation check**: do the agent's tests catch hand-written mutants of the reference solution?

Every trajectory is written as one JSONL record with a label from an 11-class failure taxonomy, and the summary reports Pass@k (unbiased estimator), Wilson intervals, task-level bootstrap intervals and paired McNemar tests.

> **The four bundled reference agents are deterministic simulations, not language models.** They exist to exercise the grader and the statistics end to end and to make every number reproducible. Use `--adapter` to evaluate a real agent. See [PAPER.md](PAPER.md), Section 6.

## Quick start

```
python -m bench tasks             # list the 12 tasks
python -m bench verify-tasks      # prove every task's invariants (about 10 s)
python -m bench run --out results/latest
python -B -m unittest discover -s tests -v
```

`run` writes `trajectories.jsonl`, `summary.md`, `summary.json` and `manifest.json` (config plus SHA-256 of each output). The default config (seeds 0,1,2; 5 runs; 4 policies; 12 tasks; 720 trajectories) reproduces `results/reference/` byte for byte. The test suite and CI both check this.

## Reference results (simulated policies)

| Policy | Pass@1 [Wilson 95%] | Verified [Wilson 95%] | Mutation score | Vacuous tests | Cost / verified (USD, notional) |
|---|---|---|---:|---:|---:|
| zero-shot-naive | 56.7% [49.4, 63.7] | 8.9% [5.5, 14.0] | 27.7% | 46.1% | 0.0319 |
| single-pass-tested | 56.7% [49.4, 63.7] | 31.7% [25.3, 38.8] | 62.0% | 13.9% | 0.0104 |
| retry-with-error-feedback | 83.3% [77.2, 88.1] | 45.0% [37.9, 52.3] | 61.8% | 13.3% | 0.0108 |
| cross-model-verifier-loop | 91.1% [86.0, 94.5] | 82.2% [76.0, 87.1] | 92.6% | 0.0% | 0.0167 |

Full tables, McNemar tests and the failure taxonomy: [results/reference/summary.md](results/reference/summary.md).

## Tasks

| Task | Category | What the hidden edge check catches |
|---|---|---|
| leftmost-search | bug fix | target above every element, empty list |
| csv-quoted-split | parser | unterminated quote must raise |
| cursor-pagination | API pagination | repeating cursor must raise instead of looping |
| sql-quoting | SQL quoting | `bool` is a subclass of `int` |
| retry-backoff | retry backoff | delays capped at `cap` |
| once-initializer | concurrency | retry after the initializer raises |
| lru-cache | data structure | updating a key refreshes its recency |
| merge-intervals | algorithm | touching closed intervals merge |
| semver-compare | parser | numeric pre-release identifiers (`alpha.9 < alpha.10`) |
| safe-path-join | security | trailing slash on the base directory |
| token-bucket | rate limiting | clock moving backwards |
| topo-build-order | graph | lexicographic tie-break |

Each task has a buggy module, a reference fix, a partial patch that passes the public checks but fails the hidden ones, a wrong patch, public, hidden and edge checks, and 3 to 5 mutants. `verify-tasks` enforces all of these relationships.

## Record schema (`trajectories.jsonl`)

| Field | Meaning |
|---|---|
| `task_id`, `agent_id`, `seed`, `run_idx` | trial identity; pairs for McNemar match on (task_id, seed, run_idx) |
| `attempts` | generation rounds used |
| `passed` | patch passed the hidden checks |
| `verified` | passed, and the agent's tests are non-vacuous, pass on the reference and kill every mutant |
| `mutants_killed`, `mutants_total` | mutation score of the agent's tests |
| `vacuous_tests`, `tests_valid` | AST vacuity flag; tests pass on the reference fix |
| `elapsed_ms`, `tokens`, `cost_usd` | simulated for reference policies; as measured or reported for adapters |
| `failure_class` | `none`, `adapter_error`, `syntax_error`, `no_change`, `timeout`, `crash`, `import_error`, `test_failure`, `vacuous_tests`, `invalid_tests`, `weak_tests` |

## Evaluating a real agent

An adapter is any command that reads one JSON task on stdin and prints one JSON reply:

```
stdin : {"task_id", "title", "prompt", "buggy_source", "public_tests", "seed", "run_idx"}
stdout: {"solution": "<full solution.py>", "tests": "<test module>", "tokens": 0, "cost_usd": 0.0}
```

```
python -m bench run --seeds 0 --runs 5 --agent-id my-agent --out results/my-agent \
    --adapter python examples/adapters/command_adapter.py
```

`--adapter` must come last; everything after it is the command's argv. `examples/adapters/noop_adapter.py` is a smoke test (it is graded `no_change`). `examples/adapters/command_adapter.py` forwards the task to any CLI named in `AGENT_COMMAND`. Add `--policies zero-shot-naive,...` to run reference policies in the same report.

The grader is not a security sandbox. Run untrusted agents inside a container or VM ([FAILURE_MODES.md](FAILURE_MODES.md)).

## Layout

```
bench/tasks.py      12 tasks, checks and mutants
bench/graders.py    subprocess harness, AST vacuity check, mutation scoring, failure taxonomy
bench/stats.py      Pass@k, Wilson, McNemar, bootstrap
bench/runner.py     simulated policies, adapter protocol, summaries
bench/cli.py        tasks | verify-tasks | run | report
results/reference/  committed reference run
tests/              unittest suite (30 tests)
```

## License

MIT, see [LICENSE](LICENSE).
