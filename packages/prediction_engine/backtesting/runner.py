from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from packages.prediction_engine.calibration.metrics import (
    accuracy,
    brier_score,
    expected_calibration_error,
    hypothetical_roi,
    log_loss,
)
from packages.prediction_engine.features.engineer import build_features
from packages.prediction_engine.markets.grading import MatchScore, grade_prediction
from packages.prediction_engine.markets.generators import generate_predictions
from packages.prediction_engine.models.xg import estimate_expected_goals


@dataclass
class BacktestResult:
    market: str
    sample_size: int
    brier: float | None
    logloss: float | None
    accuracy: float | None
    roi: float | None
    calibration_error: float | None
    wins: int
    losses: int
    voids: int
    observations: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "market": self.market,
            "sample_size": self.sample_size,
            "brier_score": self.brier,
            "log_loss": self.logloss,
            "accuracy": self.accuracy,
            "roi": self.roi,
            "calibration_error": self.calibration_error,
            "wins": self.wins,
            "losses": self.losses,
            "voids": self.voids,
            "observations": self.observations,
        }


def walk_forward_backtest(
    historical_matches: list[dict[str, Any]],
    *,
    market: str,
    minimum_history: int = 5,
    baseline_goals: float = 2.6,
    rho: float = -0.13,
    calibration_fn: Callable[[float], float] | None = None,
) -> BacktestResult:
    """Evaluate a market chronologically using only matches strictly prior to each fixture."""
    ordered = sorted(historical_matches, key=lambda m: str(m["played_at"]))
    probabilities: list[float] = []
    outcomes: list[bool] = []
    odds: list[float] = []
    wins = losses = voids = 0
    observations: list[dict[str, Any]] = []

    for idx in range(minimum_history, len(ordered)):
        target = ordered[idx]
        priors = ordered[:idx]
        fixture = {
            "id": target["id"],
            "kickoff_at": target["played_at"],
            "competition_id": target.get("competition_id", "default"),
            "season_id": target.get("season_id"),
            "home_team_id": target["home_team_id"],
            "away_team_id": target["away_team_id"],
        }
        try:
            features = build_features(fixture, priors, competition_baseline_goals=baseline_goals, minimum_sample=minimum_history)
            xg = estimate_expected_goals(features, minimum_sample=minimum_history)
            preds = generate_predictions(features, xg, rho=rho, max_selections_per_fixture=None)
            match_pred = next((p for p in preds if p.market == market and p.supported), None)
            if match_pred is None:
                continue
            prob = calibration_fn(match_pred.raw_probability) if calibration_fn else match_pred.raw_probability
            score = MatchScore(
                home_score=target["home_score"],
                away_score=target["away_score"],
                status=target.get("status", "finished"),
                half_time_home_score=target.get("half_time_home_score"),
                half_time_away_score=target.get("half_time_away_score"),
                home_corners=target.get("home_corners"),
                away_corners=target.get("away_corners"),
                total_cards=target.get("total_cards"),
            )
            graded = grade_prediction(market, match_pred.selection, score, odds=match_pred.fair_odds)
            if graded.outcome in ("void", "pushed"):
                voids += 1
                continue
            won = graded.outcome == "won"
            wins += int(won)
            losses += int(not won)
            probabilities.append(prob)
            outcomes.append(won)
            odds.append(match_pred.fair_odds)
            observations.append({"fixture_id": target["id"], "probability": prob, "outcome": won})
        except (ValueError, KeyError):
            continue

    if not probabilities:
        return BacktestResult(market, 0, None, None, None, None, None, wins, losses, voids, observations)
    return BacktestResult(
        market=market,
        sample_size=len(probabilities),
        brier=brier_score(probabilities, outcomes),
        logloss=log_loss(probabilities, outcomes),
        accuracy=accuracy(probabilities, outcomes),
        roi=hypothetical_roi(probabilities, outcomes, odds),
        calibration_error=expected_calibration_error(probabilities, outcomes),
        wins=wins,
        losses=losses,
        voids=voids,
        observations=observations,
    )
