# Failure modes

Ways this benchmark could give a wrong answer, and what guards against each. "Test" names refer to `tests/test_bench.py`.

## Tasks

| Failure mode | Consequence | Guard |
|---|---|---|
| Hidden checks too weak to reject a wrong patch | Wrong patches counted as passes | Every mutant must be killed by the hidden checks (`verify-tasks`, `test_every_task_satisfies_its_invariants`) |
| Partial patch accidentally correct | The overfitting case disappears and retry looks perfect | Partial must pass public and fail hidden checks; `test_verifier_rejects_a_task_whose_partial_patch_is_correct` proves the check fires |
| Equivalent mutant (no test can kill it) | Strong agent tests are penalised forever | Strong and full suites must kill every mutant; `test_verifier_rejects_an_equivalent_mutant` proves an equivalent mutant is caught |
| Ambiguous mutation site | A mutant silently edits the wrong line | `Task.mutant_source` requires the site to occur exactly once (`test_mutation_site_must_be_unique`) |
| Reference fix wrong | Every score is meaningless | Fix must pass public and hidden checks and all four agent suites |
| Flaky concurrency check | Non-reproducible results | The run-once task uses an 8-thread barrier and a 50 ms critical section, so the racy version fails every time; results are hashed and compared in CI on two OSes |

## Grader

| Failure mode | Consequence | Guard |
|---|---|---|
| Submission exits early with status 0 | Counted as a pass | Pass requires an authenticated sentinel report (`test_early_exit_cannot_fake_a_pass`) |
| Submission prints a fake report | Counted as a pass | Report must carry a nonce read from stdin before submitted code runs (`test_forged_sentinel_without_nonce_is_rejected`) |
| Infinite loop or deadlock | Benchmark hangs | Per-run timeout, classified `timeout` (`test_infinite_loop_times_out`, deadlocking `wrong` patch of the run-once task) |
| Submission reads or writes the repository | Cross-run contamination | Fresh temporary working directory, `python -I` (no script dir, no user site, no `PYTHON*` variables); `test_submission_runs_outside_the_repository_and_leaves_no_files` |
| Test module with zero tests | Vacuous suite passes | Zero collected tests is an `error`, never a pass (`test_zero_collected_tests_is_an_error_not_a_pass`) |
| `assert True` style tests | Agent gets credit for tests that check nothing | AST vacuity check (`VacuousTestDetectionTests`) and zero mutant kills |
| Agent tests that fail on correct code | Mutants "killed" by broken tests | Tests must pass on the reference first, otherwise 0 kills and `invalid_tests` |
| Hostile submission (network, filesystem reads, introspection of the harness) | Grader subverted | **Not defended.** The harness is not a sandbox. Run untrusted agents in a container or VM. |

## Statistics

| Failure mode | Consequence | Guard |
|---|---|---|
| Biased Pass@k (for example 1 - (1 - p)^k) | Inflated Pass@k | Unbiased estimator, checked against exact rational arithmetic for all n up to 20 |
| Wrong interval formula | Misleading uncertainty | Wilson checked against an independent quadratic solution; chi-square tail against published critical values |
| Treating correlated trials as independent | Overconfident intervals | Task-level bootstrap reported beside Wilson; limitation stated in PAPER.md |
| Unpaired comparison of paired data | Lost power or wrong p-values | McNemar on (task, seed, run) matched pairs |
| Non-deterministic bootstrap | Summaries change between runs | Fixed seeds derived with SHA-256 of agent names, never Python's randomised `hash()` |

## Reproducibility

| Failure mode | Consequence | Guard |
|---|---|---|
| Output depends on worker count or scheduling | Different hashes per machine | Content-addressed result cache; `test_same_config_gives_identical_bytes_with_independent_graders` |
| Committed results drift from code | Paper numbers are stale | `test_committed_reference_results_reproduce_byte_for_byte` and the CI hash comparison step |
| Line-ending conversion on Windows checkouts | Hash mismatch | Outputs written with `\n`; `.gitattributes` forces LF |
| Slow or overloaded machine | A valid run times out and changes the hashes | Not fully defended: 5 s timeout leaves about 50x headroom over observed run times. Increase `--timeout` if needed (it is recorded in the manifest) |

## Interpretation

| Failure mode | Consequence | Guard |
|---|---|---|
| Reading simulated policy numbers as model results | False claims about real agents | Stated in the module docstring, README, CLI help and PAPER.md Section 6 |
| Adapter reports invented token or cost figures | Wrong cost metrics | Recorded as reported; adapter metrics are the adapter author's responsibility |
