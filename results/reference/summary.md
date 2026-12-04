# Benchmark summary

Config: `{"adapter_id": null, "bench_version": "0.1.0", "bootstrap_resamples": 2000, "policies": ["zero-shot-naive", "single-pass-tested", "retry-with-error-feedback", "cross-model-verifier-loop"], "runs": 5, "seeds": [0, 1, 2], "tasks": ["leftmost-search", "csv-quoted-split", "cursor-pagination", "sql-quoting", "retry-backoff", "once-initializer", "lru-cache", "merge-intervals", "semver-compare", "safe-path-join", "token-bucket", "topo-build-order"], "timeout_s": 5.0}`

## Reliability by agent

| Agent | Trials | Pass@1 | Wilson 95% | Task bootstrap 95% | Pass@5 | Pass@10 | Verified | Verified Wilson 95% | Mutation score | Vacuous tests | Attempts | Tokens | Cost/trial USD | Cost/verified USD |
|---|---:|---:|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|
| zero-shot-naive | 180 | 56.7% | [49.4, 63.7] | [51.7, 62.2] | 99.1% | 100.0% | 8.9% | [5.5, 14.0] | 27.7% | 46.1% | 1.00 | 473 | 0.0028 | 0.0319 |
| single-pass-tested | 180 | 56.7% | [49.4, 63.7] | [51.1, 61.7] | 99.1% | 100.0% | 31.7% | [25.3, 38.8] | 62.0% | 13.9% | 1.00 | 547 | 0.0033 | 0.0104 |
| retry-with-error-feedback | 180 | 83.3% | [77.2, 88.1] | [79.4, 86.7] | 100.0% | 100.0% | 45.0% | [37.9, 52.3] | 61.8% | 13.3% | 1.34 | 812 | 0.0049 | 0.0108 |
| cross-model-verifier-loop | 180 | 91.1% | [86.0, 94.5] | [87.8, 93.9] | 100.0% | 100.0% | 82.2% | [76.0, 87.1] | 92.6% | 0.0% | 1.44 | 1584 | 0.0137 | 0.0167 |

## Failure taxonomy (trial counts)

| Agent | no_change | none | syntax_error | test_failure | timeout | vacuous_tests | weak_tests |
|---|---:|---:|---:|---:|---:|---:|---:|
| zero-shot-naive | 6 | 16 | 13 | 54 | 5 | 45 | 41 |
| single-pass-tested | 6 | 57 | 13 | 54 | 5 | 15 | 30 |
| retry-with-error-feedback | 0 | 81 | 1 | 29 | 0 | 18 | 51 |
| cross-model-verifier-loop | 0 | 148 | 1 | 15 | 0 | 0 | 16 |

## Paired comparisons (McNemar on identical task instances)

| A | B | Metric | Rate A | Rate B | A only | B only | Exact p | Chi-square (cc) | Chi-square p | Diff bootstrap 95% |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| single-pass-tested | zero-shot-naive | passed | 56.7% | 56.7% | 0 | 0 | 1.0000 | 0.000 | 1.0000 | [0.0, 0.0] |
| single-pass-tested | zero-shot-naive | verified | 31.7% | 8.9% | 41 | 0 | <0.0001 | 39.024 | <0.0001 | [16.7, 28.9] |
| retry-with-error-feedback | zero-shot-naive | passed | 83.3% | 56.7% | 48 | 0 | <0.0001 | 46.021 | <0.0001 | [20.6, 32.8] |
| retry-with-error-feedback | zero-shot-naive | verified | 45.0% | 8.9% | 65 | 0 | <0.0001 | 63.015 | <0.0001 | [29.4, 43.3] |
| cross-model-verifier-loop | zero-shot-naive | passed | 91.1% | 56.7% | 62 | 0 | <0.0001 | 60.016 | <0.0001 | [27.8, 41.7] |
| cross-model-verifier-loop | zero-shot-naive | verified | 82.2% | 8.9% | 133 | 1 | <0.0001 | 128.067 | <0.0001 | [66.7, 80.0] |
| cross-model-verifier-loop | retry-with-error-feedback | passed | 91.1% | 83.3% | 14 | 0 | 0.0001 | 12.071 | 0.0005 | [3.9, 11.7] |
| cross-model-verifier-loop | retry-with-error-feedback | verified | 82.2% | 45.0% | 76 | 9 | <0.0001 | 51.247 | <0.0001 | [28.3, 45.6] |
