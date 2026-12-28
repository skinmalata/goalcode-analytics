from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np


def brier_score(probabilities: Sequence[float], outcomes: Sequence[bool]) -> float:
    if len(probabilities) != len(outcomes) or not probabilities:
        raise ValueError("probabilities and outcomes must be non-empty and of equal length")
    p = np.clip(np.asarray(probabilities, dtype=float), 0.0, 1.0)
    y = np.asarray(outcomes, dtype=float)
    return float(np.mean((p - y) ** 2))


def log_loss(probabilities: Sequence[float], outcomes: Sequence[bool], eps: float = 1e-12) -> float:
    if len(probabilities) != len(outcomes) or not probabilities:
        raise ValueError("probabilities and outcomes must be non-empty and of equal length")
    p = np.clip(np.asarray(probabilities, dtype=float), eps, 1.0 - eps)
    y = np.asarray(outcomes, dtype=float)
    return float(-np.mean(y * np.log(p) + (1.0 - y) * np.log(1.0 - p)))


def accuracy(probabilities: Sequence[float], outcomes: Sequence[bool], threshold: float = 0.5) -> float:
    if len(probabilities) != len(outcomes) or not probabilities:
        raise ValueError("probabilities and outcomes must be non-empty and of equal length")
    preds = np.asarray(probabilities, dtype=float) >= threshold
    return float(np.mean(preds == np.asarray(outcomes, dtype=bool)))


def reliability_curve(
    probabilities: Sequence[float],
    outcomes: Sequence[bool],
    bins: int = 10,
) -> list[dict[str, float]]:
    if len(probabilities) != len(outcomes) or not probabilities:
        raise ValueError("probabilities and outcomes must be non-empty and of equal length")
    p = np.asarray(probabilities, dtype=float)
    y = np.asarray(outcomes, dtype=float)
    edges = np.linspace(0.0, 1.0, bins + 1)
    curve: list[dict[str, float]] = []
    for i in range(bins):
        mask = (p >= edges[i]) & (p < edges[i + 1] if i < bins - 1 else p <= edges[i + 1])
        count = int(mask.sum())
        curve.append({
            "bin": i,
            "lower": float(edges[i]),
            "upper": float(edges[i + 1]),
            "count": float(count),
            "mean_predicted": float(p[mask].mean()) if count else 0.0,
            "observed_rate": float(y[mask].mean()) if count else 0.0,
        })
    return curve


def expected_calibration_error(
    probabilities: Sequence[float],
    outcomes: Sequence[bool],
    bins: int = 10,
) -> float:
    curve = reliability_curve(probabilities, outcomes, bins)
    n = sum(item["count"] for item in curve)
    if n == 0:
        raise ValueError("No observations")
    return float(sum(item["count"] * abs(item["mean_predicted"] - item["observed_rate"]) for item in curve) / n)


def hypothetical_roi(probabilities: Iterable[float], outcomes: Iterable[bool], odds: Sequence[float]) -> float:
    p_list, y_list, o_list = list(probabilities), list(outcomes), list(odds)
    if not (len(p_list) == len(y_list) == len(o_list)) or not p_list:
        raise ValueError("Inputs must be non-empty and of equal length")
    profit = sum((o - 1.0) if y else -1.0 for y, o in zip(y_list, o_list))
    return float(profit / len(p_list))
