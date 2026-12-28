from __future__ import annotations

from dataclasses import dataclass, field
import math
import re

import numpy as np

from packages.prediction_engine.basketball.markets.catalog import BASKETBALL_CATALOG, BASKETBALL_COMBO_MARKETS
from packages.prediction_engine.basketball.markets.grading import BasketballScore, condition_holds
from packages.prediction_engine.markets.generators import MarketPrediction


@dataclass
class BasketballFeatures:
    home_recent: list[tuple[int, int]] = field(default_factory=list)
    away_recent: list[tuple[int, int]] = field(default_factory=list)
    h2h_recent: list[tuple[int, int]] = field(default_factory=list)
    league_avg_points: float = 112.0
    home_advantage: float = 3.0
    recent_limit: int = 12
    shrinkage_games: float = 6.0


def _decayed_mean(values: list[float], weights: list[float], prior: float, prior_weight: float) -> float:
    if not values:
        return prior
    w = np.asarray(weights[:len(values)], dtype=float)
    v = np.asarray(values, dtype=float)
    return float((v * w).sum() + prior * prior_weight) / (float(w.sum()) + prior_weight)


def estimate_match_points(features: BasketballFeatures) -> tuple[float, float, float, float]:
    k = features.shrinkage_games
    base = features.league_avg_points
    home_recent = features.home_recent[-features.recent_limit:]
    away_recent = features.away_recent[-features.recent_limit:]
    home_weights = [0.88 ** i for i in range(len(home_recent) - 1, -1, -1)]
    away_weights = [0.88 ** i for i in range(len(away_recent) - 1, -1, -1)]

    home_off = _decayed_mean([h for h, _ in home_recent], home_weights, base, k)
    home_def = _decayed_mean([a for _, a in home_recent], home_weights, base, k)
    away_off = _decayed_mean([a for _, a in away_recent], away_weights, base, k)
    away_def = _decayed_mean([h for h, _ in away_recent], away_weights, base, k)

    home_mean = min(max(home_off * (away_def / base) + features.home_advantage / 2, 70.0), 155.0)
    away_mean = min(max(away_off * (home_def / base) - features.home_advantage / 2, 70.0), 155.0)
    return home_mean, away_mean, 1.25 * math.sqrt(home_mean), 1.25 * math.sqrt(away_mean)


def points_distribution(mean: float, sd: float) -> np.ndarray:
    points = np.arange(40, 191, dtype=float)
    z = (points - mean) / max(sd, 1.0)
    pmf = np.exp(-0.5 * z * z)
    return pmf / pmf.sum()


def _over_under(pmf: np.ndarray, line: float, over: bool) -> float:
    points = np.arange(40, 191)
    return float(pmf[points > line].sum() if over else pmf[points < line].sum())


def _combo_probability(market_id: str, joint: np.ndarray, points: np.ndarray) -> float:
    conditions = BASKETBALL_COMBO_MARKETS[market_id]
    mask = np.zeros_like(joint, dtype=bool)
    for i, h in enumerate(points):
        for j, a in enumerate(points):
            score = BasketballScore(int(h), int(a))
            if all(condition_holds(c, market_id, score) for c in conditions):
                mask[i, j] = True
    return float(joint[mask].sum())


def generate_basketball_predictions(features: BasketballFeatures) -> list[MarketPrediction]:
    home_mean, away_mean, sd_home, sd_away = estimate_match_points(features)
    home_pmf = points_distribution(home_mean, sd_home)
    away_pmf = points_distribution(away_mean, sd_away)
    joint = np.outer(home_pmf, away_pmf)
    points = np.arange(40, 191)
    totals = points[:, None] + points[None, :]

    predictions: list[MarketPrediction] = []
    for market_id, spec in BASKETBALL_CATALOG.items():
        probability: float | None = None
        if market_id in ("BK_ML_HOME", "BK_ML_AWAY"):
            home_win = float(joint[np.triu_indices(len(points), k=1)].sum())
            probability = home_win if market_id == "BK_ML_HOME" else (1.0 - home_win)
        elif market_id.startswith("BK_SPREAD_"):
            match = re.search(r"BK_SPREAD_(HOME|AWAY)_([+-]\d+(?:\.\d+)?)", market_id)
            if match:
                side, line = match.group(1), float(match.group(2))
                mask = ((points[:, None] + line) > points[None, :]) if side == "HOME" else ((points[None, :] + line) > points[:, None])
                probability = float(joint[mask].sum())
        elif market_id.startswith("BK_TOTAL_"):
            match = re.search(r"BK_TOTAL_(OVER|UNDER)_(\d+(?:\.\d+)?)", market_id)
            if match:
                direction, line = match.group(1), float(match.group(2))
                probability = float(joint[totals > line].sum() if direction == "OVER" else joint[totals < line].sum())
        elif market_id.startswith("BK_TEAM_PTS_"):
            match = re.search(r"BK_TEAM_PTS_(HOME|AWAY)_(OVER|UNDER)_(\d+(?:\.\d+)?)", market_id)
            if match:
                side, direction, line = match.group(1), match.group(2), float(match.group(3))
                probability = _over_under(home_pmf if side == "HOME" else away_pmf, line, direction == "OVER")
        elif market_id in BASKETBALL_COMBO_MARKETS:
            probability = _combo_probability(market_id, joint, points)

        if probability is None or probability <= 1e-9:
            continue
        probability = min(max(probability, 1e-6), 1 - 1e-6)
        predictions.append(MarketPrediction(
            market=market_id, selection="YES", raw_probability=probability,
            fair_odds=1 / probability, model_family=spec.model_family,
        ))
    return predictions
