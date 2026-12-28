from __future__ import annotations

import math
from dataclasses import dataclass

from packages.prediction_engine.validation.inputs import validate_lambda


@dataclass(frozen=True)
class CountDistribution:
    mean: float
    dispersion: float
    max_count: int
    probabilities: list[float]


def negative_binomial_pmf(k: int, mean: float, dispersion: float) -> float:
    """Negative binomial parameterised by mean and dispersion (var = mean + dispersion * mean^2).

    dispersion == 0 reduces to the Poisson distribution.
    """
    mean = validate_lambda(mean)
    if dispersion < 0 or not math.isfinite(dispersion) or dispersion > 2.0:
        raise ValueError("dispersion must be finite and within [0, 2]")
    if k < 0:
        raise ValueError("k must be >= 0")
    if dispersion == 0:
        return math.exp(-mean + k * math.log(mean) - math.lgamma(k + 1))
    r = 1.0 / dispersion
    p = r / (r + mean)
    return math.exp(math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1) + r * math.log(p) + k * math.log(1.0 - p))


def build_count_distribution(
    mean: float,
    dispersion: float = 0.15,
    max_count: int = 20,
) -> CountDistribution:
    mean = validate_lambda(mean, "mean")
    if max_count < 5 or max_count > 40:
        raise ValueError("max_count must be between 5 and 40")
    raw = [negative_binomial_pmf(k, mean, dispersion) for k in range(max_count + 1)]
    total = sum(raw)
    if total <= 0:
        raise ValueError("Count distribution total probability is zero")
    return CountDistribution(mean, dispersion, max_count, [p / total for p in raw])


def sum_independent_distributions(a: CountDistribution, b: CountDistribution) -> CountDistribution:
    max_count = min(40, a.max_count + b.max_count)
    conv = [0.0] * (max_count + 1)
    for i, pa in enumerate(a.probabilities):
        for j, pb in enumerate(b.probabilities):
            if i + j <= max_count:
                conv[i + j] += pa * pb
    total = sum(conv)
    return CountDistribution(
        mean=a.mean + b.mean,
        dispersion=max(a.dispersion, b.dispersion),
        max_count=max_count,
        probabilities=[p / total for p in conv],
    )


def over_under_count(dist: CountDistribution, line: float) -> tuple[float, float]:
    over = sum(p for k, p in enumerate(dist.probabilities) if k > line)
    return over, max(0.0, 1.0 - over)


def handicap_cover(dist: CountDistribution, handicap: float) -> float:
    return sum(p for k, p in enumerate(dist.probabilities) if k + handicap > 0)
