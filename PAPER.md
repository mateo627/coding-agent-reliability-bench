# Evaluating Coding Agent Reliability Beyond Pass@1: Mutation-Verified Grading and Failure Taxonomy

Mateo Cafferata, 2026. Code and data: this repository (MIT).

## Abstract

Pass@1 on hidden unit tests answers one question: did the patch pass? It does not say whether the agent's own tests would have caught a regression, whether the patch only fits the visible examples, or what each failure was. We present a small, fully reproducible harness that grades every coding-agent submission three ways: hidden tests in an isolated subprocess, AST analysis of the agent's own tests for vacuity, and mutation testing of those tests against hand-written mutants of a reference solution. Every trajectory gets one label from an eleven-class failure taxonomy. We report Pass@k (unbiased estimator), Wilson intervals, task-level bootstrap intervals and paired McNemar tests. On 12 original tasks with four simulated reference policies (720 trajectories), the policies that pass most often are not the ones whose output can be trusted: 84.3% of the zero-shot policy's passing submissions shipped tests that were vacuous or let mutants survive, against 9.8% for a cross-model verifier loop. **The bundled agents are deterministic simulations, not language models.** The numbers below test the harness and statistics end to end. They are not claims about any real model; real agents plug in through `--adapter`.

## 1. Benchmark

**Tasks.** Twelve self-contained Python modules written for this benchmark (`bench/tasks.py`): leftmost binary search, CSV quoting, cursor pagination, SQL literal and identifier quoting, capped retry backoff, a thread-safe run-once initializer, LRU recency, interval merging, semantic-version precedence, a path-traversal guard, a token-bucket limiter, and deterministic topological ordering. Each task has a buggy starting module, a reference fix, public checks shown to the agent, hidden checks, one hidden *edge* check, and 3 to 5 single-site mutants (48 in total).

**Structural invariants.** `python -m bench verify-tasks` checks, for every task, that: the fix passes all checks; the buggy module fails the hidden checks; a *partial* patch passes the public checks but fails the hidden ones (the overfitting case); a *wrong* patch fails the public checks (for the concurrency task, it deadlocks and must time out); the hidden checks kill every mutant; a "strong" test suite kills every mutant; a "weak" suite (first public check only) leaves at least one alive; and the vacuous suite kills none and is flagged by the AST check. The unit suite also shows that the verifier fails on a deliberately broken task (a partial patch that equals the fix) and on an equivalent mutant that no test can kill.

## 2. Grading

Every (solution, tests) pair runs in a fresh `python -I -B` subprocess in a throwaway temporary directory with a 5 s timeout. The harness reads a random nonce from stdin before importing submitted code and reports through one sentinel line that must carry that nonce. Early `os._exit`, forged sentinel lines, `SystemExit` at import and infinite loops are classified `crash`, `crash`, `import_error` and `timeout` (each covered by a test). Results are cached by the SHA-256 of their inputs, so an experiment's outputs do not depend on scheduling or worker count.

For a submission (patch P, agent tests T):

1. `passed`: P passes the hidden checks.
2. `vacuous_tests`: T has no test function containing a non-trivial assertion (`assert True`, `assert 1` and `assert x == x` are trivial).
3. `tests_valid`: T passes on the reference fix. Invalid tests earn no mutant credit.
4. `mutants_killed`: number of mutants of the fix on which T fails.
5. `verified`: passed, non-vacuous, valid, and every mutant killed.

`failure_class` is the first match in this order: `adapter_error`, `syntax_error`, `no_change`, `timeout`, `crash`, `import_error`, `test_failure`, `vacuous_tests`, `invalid_tests`, `weak_tests`, else `none`. The last four apply to submissions that *passed*: they mark a correct patch that arrived with tests that would not protect it.

## 3. Statistics

* **Pass@k**: unbiased estimator of Chen et al. (2021), `1 - C(n-c, k) / C(n, k)`, in its stable product form, averaged over tasks (n = 15 samples per task and agent). Tested against exact rational arithmetic for every n up to 20.
* **Wilson score 95% interval** for pass and verified rates over trials. Tested against an independent closed-form quadratic solution.
* **Task-level percentile bootstrap** (2,000 resamples, fixed seed) of mean per-task pass rate, which accounts for clustering of trials within tasks.
* **McNemar's test** on pairs matched by (task, seed, run): exact two-sided binomial p-value on discordant pairs, plus the continuity-corrected chi-square. Tested against exact binomial values and published chi-square critical values. A paired bootstrap interval of the rate difference is reported beside it.

## 4. Reference policies (simulated)

All four policies share common random numbers: the first candidate drawn for a task instance is identical across policies, so paired differences come from the policy and not from sampling luck. A candidate is drawn from {fix, partial, wrong, unchanged, syntax error} with P(fix) = min(0.95, 0.8 (1 - 0.6 d) + 0.2 r), where d is task difficulty and r the number of feedback rounds so far. The rest of the probability goes to partial, wrong, unchanged and syntax error in the ratio 45 : 35 : 10 : 10, and the last two are damped after feedback.

| Policy | Attempts | Executes public checks | Retries on failure | Verifier | Agent tests drawn as vacuous / weak / strong |
|---|---:|---|---|---|---|
| zero-shot-naive | 1 | no | no | no | 0.50 / 0.35 / 0.15 |
| single-pass-tested | 1 | yes | no | no | 0.10 / 0.40 / 0.50 |
| retry-with-error-feedback | up to 3 | yes | yes | no | 0.10 / 0.40 / 0.50 |
| cross-model-verifier-loop | up to 3 | yes | yes | yes, independent RNG stream; its tests (full 0.6, strong 0.3, weak 0.1) gate acceptance and are submitted | 0.10 / 0.40 / 0.50 |

Token counts are ceil(characters / 4) of the prompt, patch, tests and a fixed 220-token feedback message. Cost uses notional prices of $6 (generator) and $12 (verifier) per million tokens. `elapsed_ms` is simulated latency for reference policies and wall-clock time for adapters.

## 5. Results

Command: `python -m bench run --seeds 0,1,2 --runs 5 --out results/reference` (12 tasks x 3 seeds x 5 runs = 180 trials per policy, 720 total, 7.7 s on a laptop). SHA-256 of `results/reference/trajectories.jsonl`: `c15e5eacb7ef765ca4b847f79281628cdc91ee8d5b0e1e339d4d623463ad8471`. The test suite regenerates this run and compares all three output hashes.

### 5.1 Reliability

| Policy | Pass@1 [Wilson 95%] | Task bootstrap 95% | Pass@5 | Verified [Wilson 95%] | Mutation score | Vacuous tests | Mean attempts | Cost / verified (USD) |
|---|---|---|---:|---|---:|---:|---:|---:|
| zero-shot-naive | 56.7% [49.4, 63.7] | [51.7, 62.2] | 99.1% | 8.9% [5.5, 14.0] | 27.7% | 46.1% | 1.00 | 0.0319 |
| single-pass-tested | 56.7% [49.4, 63.7] | [51.1, 61.7] | 99.1% | 31.7% [25.3, 38.8] | 62.0% | 13.9% | 1.00 | 0.0104 |
| retry-with-error-feedback | 83.3% [77.2, 88.1] | [79.4, 86.7] | 100.0% | 45.0% [37.9, 52.3] | 61.8% | 13.3% | 1.34 | 0.0108 |
| cross-model-verifier-loop | 91.1% [86.0, 94.5] | [87.8, 93.9] | 100.0% | 82.2% [76.0, 87.1] | 92.6% | 0.0% | 1.44 | 0.0167 |

Share of *passing* submissions that were not verified: 84.3% (zero-shot), 44.1% (single-pass), 46.0% (retry), 9.8% (verifier loop).

### 5.2 Failure taxonomy (trials out of 180)

| Policy | none | weak_tests | vacuous_tests | test_failure | syntax_error | no_change | timeout |
|---|---:|---:|---:|---:|---:|---:|---:|
| zero-shot-naive | 16 | 41 | 45 | 54 | 13 | 6 | 5 |
| single-pass-tested | 57 | 30 | 15 | 54 | 13 | 6 | 5 |
| retry-with-error-feedback | 81 | 51 | 18 | 29 | 1 | 0 | 0 |
| cross-model-verifier-loop | 148 | 16 | 0 | 15 | 1 | 0 | 0 |

### 5.3 Paired tests (McNemar, 180 matched pairs each)

| A vs B | Metric | A only | B only | Exact p | Difference, bootstrap 95% (points) |
|---|---|---:|---:|---:|---|
| single-pass-tested vs zero-shot-naive | passed | 0 | 0 | 1.0000 | [0.0, 0.0] |
| single-pass-tested vs zero-shot-naive | verified | 41 | 0 | <0.0001 | [16.7, 28.9] |
| retry-with-error-feedback vs zero-shot-naive | passed | 48 | 0 | <0.0001 | [20.6, 32.8] |
| cross-model-verifier-loop vs zero-shot-naive | verified | 133 | 1 | <0.0001 | [66.7, 80.0] |
| cross-model-verifier-loop vs retry-with-error-feedback | passed | 14 | 0 | 0.0001 | [3.9, 11.7] |
| cross-model-verifier-loop vs retry-with-error-feedback | verified | 76 | 9 | <0.0001 | [28.3, 45.6] |

### 5.4 Reading the results

1. **Pass@1 alone cannot tell the first two policies apart, but mutation-verified grading can.** single-pass-tested and zero-shot-naive produce the same patches by construction (0 discordant pairs on `passed`), yet differ by 22.8 points on `verified` (41 vs 0 discordant pairs, p < 0.0001). A leaderboard built on Pass@1 would rank them equal.
2. **Error-feedback retries fix visible failures, not hidden ones.** Retry raises Pass@1 from 56.7% to 83.3%, but the partial patch passes the public checks by design, so the loop stops on it. 46.0% of retry's passing submissions still fail verification.
3. **An independent verifier pays for itself on the verified metric.** It spends 1.95x retry's tokens and 2.8x its cost per trial (verifier tokens are priced higher), but cost per verified solve rises only from $0.0108 to $0.0167, and the verified rate nearly doubles (45.0% to 82.2%).
4. **Pass@k with large k saturates.** With 15 samples per task, Pass@5 is at least 99.1% for every policy, so it does not separate them. In this regime, report Pass@1 with intervals and a verification metric.

## 6. Limitations and threats to validity

* **The reference agents are simulations.** They draw patches from a fixed five-item pool per task with hand-chosen probabilities. Every effect in Section 5 follows from those parameters (for example, the verifier helps because it draws hidden-edge tests 60% of the time). The results check the harness, the grader and the statistics end to end. They are not evidence about any real model or product. Real runs go through `--adapter`, and their `elapsed_ms`, `tokens` and `cost_usd` are whatever the adapter reports.
* **The simulated verifier's tests overlap the hidden checks.** "full" verifier tests contain the hidden edge check, which flatters the verifier policy compared with a real second model that must invent edge cases.
* **Small, author-written task set.** Twelve short, single-file tasks written by one author do not represent repository-scale engineering, multi-file edits or ambiguous specifications. They are new, so they cannot have leaked into training data, but they are also unvalidated by outside raters.
* **Mutants are hand-written.** 48 mutants chosen to be non-equivalent. A mutation score is relative to this set, not to the space of all plausible regressions. The verifier shows they are killable, not that they are representative.
* **Statistical caveats.** Trials within a task are correlated. Wilson intervals over trials treat them as independent and are therefore optimistic; the task-level bootstrap is the more honest interval, but with only 12 tasks it is coarse. Multiple comparisons are not corrected. Common random numbers make the matched pairs strongly correlated, which is intended for McNemar but means the policy comparisons are conditional on the simulated candidate pool.
* **Grader scope.** The subprocess harness withstands accidental and simple adversarial misbehaviour (early exit, forged report lines, hangs). It is not a security sandbox: a hostile submission can read the filesystem, use the network or inspect the harness's memory. Run untrusted agents inside a container or VM.
* **Timing.** The 5 s timeout and the concurrency task's 50 ms sleeps assume a reasonably idle machine. A heavily loaded runner could turn a pass into a timeout and change the output hashes. CI runs on Linux and Windows with Python 3.11 and 3.12.

## 7. Reproduction

```
python -m bench verify-tasks
python -m bench run --seeds 0,1,2 --runs 5 --out results/reference
python -B -m unittest discover -s tests -v
```

## References

* M. Chen et al. "Evaluating Large Language Models Trained on Code." arXiv:2107.03374, 2021 (unbiased Pass@k estimator).
* E. B. Wilson. "Probable inference, the law of succession, and statistical inference." JASA 22(158), 1927.
* Q. McNemar. "Note on the sampling error of the difference between correlated proportions or percentages." Psychometrika 12(2), 1947.
* B. Efron and R. Tibshirani. *An Introduction to the Bootstrap.* Chapman and Hall, 1993.
* Y. Jia and M. Harman. "An Analysis and Survey of the Development of Mutation Testing." IEEE TSE 37(5), 2011.
