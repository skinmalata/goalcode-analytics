from __future__ import annotations

from dataclasses import dataclass

from packages.prediction_engine.features.engineer import (
    FixtureFeatures,
    compute_h2h_summary,
    compute_recent_form,
    exponential_weight,
    weighted_mean,
)
from packages.prediction_engine.validation.inputs import (
    ExpectedGoalsInput,
    validate_expected_goals_input,
    validate_lambda,
)


@dataclass(frozen=True)
class ExpectedGoals:
    home: float
    away: float
    method: str = "strength_weighted_xg_v1"
    inputs: ExpectedGoalsInput | None = None


def estimate_expected_goals(
    features: FixtureFeatures,
    *,
    half_life_days: float = 90.0,
    home_advantage: float = 1.22,
    venue_weight: float = 0.35,
    rating_weight: float = 0.25,
    h2h_weight: float = 0.08,
    minimum_sample: int = 5,
) -> ExpectedGoals:
    """Estimate home and away expected goals from observed, strictly pre-kickoff data.

    Home goals = baseline * home_attack * (away_defense ** -1) * home_advantage * opponent_strength
    Strength ratios are bounded to avoid extrapolation from tiny samples.
    """
    baseline = features.competition_baseline_goals
    home_form = compute_recent_form(features.home_recent_matches, features.home_team_id, features.kickoff_at, half_life_days)
    away_form = compute_recent_form(features.away_recent_matches, features.away_team_id, features.kickoff_at, half_life_days)
    home_venue_form = compute_recent_form(features.home_venue_matches, features.home_team_id, features.kickoff_at, half_life_days)
    away_venue_form = compute_recent_form(features.away_venue_matches, features.away_team_id, features.kickoff_at, half_life_days)
    h2h = compute_h2h_summary(features.head_to_head, features.home_team_id, features.kickoff_at)

    home_sample = home_form["matches"]
    away_sample = away_form["matches"]
    if home_sample < minimum_sample or away_sample < minimum_sample:
        raise ValueError(
            f"Insufficient historical sample: home={home_sample:.0f}, away={away_sample:.0f}, minimum={minimum_sample}"
        )

    def blend(recent: float, venue: float, venue_count: float) -> float:
        w = venue_weight if venue_count >= max(3, minimum_sample // 2) else 0.0
        return (1.0 - w) * recent + w * venue

    neutral_baseline = baseline * 0.5
    home_attack = max(0.35, min(2.5, blend(home_form["goals_for"], home_venue_form["goals_for"], home_venue_form["matches"]) / neutral_baseline))
    away_attack = max(0.35, min(2.5, blend(away_form["goals_for"], away_venue_form["goals_for"], away_venue_form["matches"]) / neutral_baseline))
    home_defense = max(0.35, min(2.5, blend(home_form["goals_against"], home_venue_form["goals_against"], home_venue_form["matches"]) / neutral_baseline))
    away_defense = max(0.35, min(2.5, blend(away_form["goals_against"], away_venue_form["goals_against"], away_venue_form["matches"]) / neutral_baseline))

    home_rating = (features.home_team_rating or 1.0) / (features.away_team_rating or 1.0)
    away_rating = 1.0 / home_rating
    opp_strength_home = (1.0 - rating_weight) + rating_weight * away_rating
    opp_strength_away = (1.0 - rating_weight) + rating_weight * home_rating

    h2h_factor_home = 1.0
    h2h_factor_away = 1.0
    if h2h["matches"] >= 3:
        h2h_avg_for = h2h["home_goals"] / h2h["matches"]
        h2h_avg_against = h2h["away_goals"] / h2h["matches"]
        h2h_factor_home = 1.0 + h2h_weight * (h2h_avg_for - baseline * home_advantage * 0.5) / max(baseline, 0.5)
        h2h_factor_away = 1.0 + h2h_weight * (h2h_avg_against - baseline * 0.5) / max(baseline, 0.5)

    rest_factor_home = 1.0
    rest_factor_away = 1.0
    if features.home_rest_days is not None and features.away_rest_days is not None:
        rest_diff = max(-7.0, min(7.0, features.home_rest_days - features.away_rest_days))
        rest_factor_home = 1.0 + 0.01 * rest_diff
        rest_factor_away = 1.0 - 0.01 * rest_diff

    model_input = ExpectedGoalsInput(
        home_attack=home_attack,
        home_defense=home_defense,
        away_attack=away_attack,
        away_defense=away_defense,
        competition_goal_baseline=baseline,
        home_advantage=home_advantage,
        opponent_strength_home=opp_strength_home * h2h_factor_home * rest_factor_home,
        opponent_strength_away=opp_strength_away * h2h_factor_away * rest_factor_away,
    )
    validate_expected_goals_input(model_input)

    lambda_home = neutral_baseline * home_advantage * model_input.home_attack * model_input.away_defense * model_input.opponent_strength_home
    lambda_away = neutral_baseline * model_input.away_attack * model_input.home_defense * model_input.opponent_strength_away
    lambda_home = validate_lambda(max(0.05, min(6.0, lambda_home)), "expected_home_goals")
    lambda_away = validate_lambda(max(0.05, min(6.0, lambda_away)), "expected_away_goals")
    return ExpectedGoals(home=lambda_home, away=lambda_away, inputs=model_input)


def estimate_distribution_rate(
    recent_values: list[float] | None,
    baseline: float | None,
    opponent_values: list[float] | None = None,
    *,
    minimum_sample: int = 5,
    decay_half_life: float = 90.0,
) -> float | None:
    """Estimate a count rate (corners/cards) from observed values only; returns None when unsupported."""
    if baseline is None or baseline <= 0:
        return None
    if not recent_values or len(recent_values) < minimum_sample:
        return None
    weights = [0.5 ** (i / max(decay_half_life / 7.0, 1.0)) for i in range(len(recent_values))]
    observed = weighted_mean(recent_values, weights)
    opponent_adj = 1.0
    if opponent_values and len(opponent_values) >= minimum_sample:
        opp_mean = weighted_mean(opponent_values, weights[:len(opponent_values)])
        opponent_adj = max(0.6, min(1.5, 0.5 + opp_mean / (2.0 * baseline)))
    estimate = (0.65 * observed + 0.35 * baseline) * opponent_adj
    return max(0.1, min(20.0, estimate))
