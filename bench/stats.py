"""Statistics for comparing coding agents, standard library only.

* ``pass_at_k``: the unbiased estimator of Chen et al. (2021), "Evaluating
  Large Language Models Trained on Code", computed in the numerically stable
  product form.
* ``wilson_interval``: Wilson score interval for a binomial proportion.
* ``mcnemar``: paired comparison of two agents on identical task instances,
  exact two-sided binomial p-value plus the continuity-corrected chi-square.
* ``bootstrap_ci``: deterministic percentile bootstrap with a fixed seed.
"""

from __future__ import annotations

import math
import random
from typing import Callable, Sequence

Z_95 = 1.959963984540054  # two-sided 95% standard normal quantile


def pass_at_k(n: int, c: int, k: int) -> float:
    """Probability that at least one of k samples (drawn without replacement
    from n generated samples, c of them correct) is correct."""
    if not (0 <= c <= n) or n < 1:
        raise ValueError("need 0 <= c <= n and n >= 1 (got n=%r, c=%r)" % (n, c))
    if not (1 <= k <= n):
        raise ValueError("need 1 <= k <= n (got k=%r, n=%r)" % (k, n))
    if n - c < k:
        return 1.0
    prod = 1.0
    for i in range(n - c + 1, n + 1):
        prod *= 1.0 - k / i
    return 1.0 - prod


def mean_pass_at_k(per_task: Sequence[tuple], k: int) -> float:
    """Average pass@k over tasks; ``per_task`` holds (n, c) pairs."""
    if not per_task:
        raise ValueError("no tasks")
    return sum(pass_at_k(n, c, k) for n, c in per_task) / len(per_task)


def wilson_interval(successes: int, n: int, z: float = Z_95) -> tuple:
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= successes <= n:
        raise ValueError("successes must be within [0, n]")
    p = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = (p + z2 / (2.0 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1.0 - p) / n + z2 / (4.0 * n * n))
    return (max(0.0, centre - half), min(1.0, centre + half))


def binom_two_sided_p(k: int, n: int) -> float:
    """Exact two-sided p-value for k successes in n Bernoulli(0.5) trials."""
    if n == 0:
        return 1.0
    k = min(k, n - k)
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / (2 ** n)
    return min(1.0, 2.0 * tail)


def chi2_sf_df1(x: float) -> float:
    """Survival function of the chi-square distribution with 1 d.o.f."""
    if x <= 0:
        return 1.0
    return math.erfc(math.sqrt(x / 2.0))


def mcnemar(pairs: Sequence[tuple]) -> dict:
    """Paired test. ``pairs`` are (a_success, b_success) booleans on identical
    task instances. b counts A-only successes, c counts B-only successes."""
    b = sum(1 for a, bb in pairs if a and not bb)
    c = sum(1 for a, bb in pairs if bb and not a)
    n = b + c
    exact_p = binom_two_sided_p(b, n)
    if n == 0:
        chi2, chi2_p = 0.0, 1.0
    else:
        chi2 = (abs(b - c) - 1.0) ** 2 / n if abs(b - c) >= 1 else 0.0
        chi2_p = chi2_sf_df1(chi2)
    return {
        "n_pairs": len(pairs),
        "a_only": b,
        "b_only": c,
        "discordant": n,
        "exact_p": exact_p,
        "chi2_cc": chi2,
        "chi2_p": chi2_p,
    }


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolation percentile (q in [0, 1]) of pre-sorted values."""
    if not sorted_values:
        raise ValueError("empty sequence")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = q * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    frac = pos - lo
    return float(sorted_values[lo]) * (1.0 - frac) + float(sorted_values[hi]) * frac


def bootstrap_ci(
    values: Sequence[float],
    stat: Callable[[Sequence[float]], float] | None = None,
    n_resamples: int = 2000,
    alpha: float = 0.05,
    seed: int = 0,
) -> tuple:
    """Deterministic percentile bootstrap CI of ``stat`` (default: mean)."""
    if not values:
        raise ValueError("empty sequence")
    stat = stat or (lambda xs: sum(xs) / len(xs))
    rng = random.Random(seed)
    n = len(values)
    reps = sorted(stat([values[rng.randrange(n)] for _ in range(n)]) for _ in range(n_resamples))
    return (percentile(reps, alpha / 2.0), percentile(reps, 1.0 - alpha / 2.0))


def paired_bootstrap_diff_ci(
    a: Sequence[float], b: Sequence[float], n_resamples: int = 2000, alpha: float = 0.05, seed: int = 0
) -> tuple:
    """Bootstrap CI of mean(a) - mean(b) resampling paired units together."""
    if len(a) != len(b) or not a:
        raise ValueError("paired samples must be non-empty and equal length")
    rng = random.Random(seed)
    n = len(a)
    reps = []
    for _ in range(n_resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        reps.append(sum(a[i] - b[i] for i in idx) / n)
    reps.sort()
    return (percentile(reps, alpha / 2.0), percentile(reps, 1.0 - alpha / 2.0))
