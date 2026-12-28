from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from packages.prediction_engine.features.engineer import FixtureFeatures
from packages.prediction_engine.markets.catalog import get_market_spec
from packages.prediction_engine.markets.combos import COMBO_MARKETS, combo_probability, combo_selection
from packages.prediction_engine.models.distributions import (
    build_count_distribution,
    handicap_cover,
    over_under_count,
    sum_independent_distributions,
)
from packages.prediction_engine.models.poisson import (
    btts,
    build_score_matrix,
    correct_score,
    double_chance,
    draw_no_bet,
    one_x_two,
    over_under_goals,
    team_goals_over_under,
)
from packages.prediction_engine.models.xg import ExpectedGoals, estimate_distribution_rate
from packages.prediction_engine.validation.inputs import validate_probability


@dataclass(frozen=True)
class MarketPrediction:
    market: str
    selection: str
    raw_probability: float
    fair_odds: float
    model_family: str
    supported: bool = True
    unsupported_reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "market": self.market,
            "selection": self.selection,
            "raw_probability": self.raw_probability,
            "fair_odds": self.fair_odds,
            "model_family": self.model_family,
            "supported": self.supported,
            "unsupported_reason": self.unsupported_reason,
        }


def _prediction(market: str, selection: str, probability: float, model_family: str) -> MarketPrediction:
    p = validate_probability(probability)
    return MarketPrediction(
        market=market,
        selection=selection,
        raw_probability=p,
        fair_odds=1.0 / p if p > 0 else 0.0,
        model_family=model_family,
    )


def _unsupported(market: str, selection: str, model_family: str, reason: str) -> MarketPrediction:
    return MarketPrediction(market, selection, 0.0, 0.0, model_family, False, reason)


def _estimate_dispersion(values: list[float], mean: float, minimum_sample: int) -> float | None:
    if len(values) < max(minimum_sample, 5) or mean <= 0:
        return None
    variance = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    excess = (variance - mean) / (mean ** 2)
    return max(0.0, min(1.0, excess))


def _half_share(features: FixtureFeatures) -> float | None:
    shares = [
        features.home_first_half_goal_share,
        features.away_first_half_goal_share,
        features.home_first_half_conceded_share,
        features.away_first_half_conceded_share,
    ]
    valid = [s for s in shares if s is not None and 0.2 <= s <= 0.7]
    if not valid:
        return None
    return sum(valid) / len(valid)


def generate_predictions(
    features: FixtureFeatures,
    expected_goals: ExpectedGoals,
    *,
    rho: float = -0.13,
    minimum_count_sample: int = 5,
    max_selections_per_fixture: int | None = None,
) -> list[MarketPrediction]:
    """Generate standardised market probabilities from validated statistical models.

    Unsupported markets are returned with supported=False and a reason; callers must
    never publish unsupported selections.
    """
    lh, la = expected_goals.home, expected_goals.away
    matrix = build_score_matrix(lh, la, rho=rho)
    probs: list[MarketPrediction] = []

    for selection, probability in one_x_two(matrix).items():
        probs.append(_prediction(f"1X2_{selection}", selection, probability, "poisson_dixon_coles"))

    for side in ("HOME_DRAW", "HOME_AWAY", "DRAW_AWAY"):
        probs.append(_prediction(f"DOUBLE_CHANCE_{side}", side, double_chance(matrix, side), "poisson_dixon_coles"))

    for side in ("HOME", "AWAY"):
        win, _push = draw_no_bet(matrix, side)
        probs.append(_prediction(f"DNB_{side}", side, win, "poisson_dixon_coles"))

    for line in ("0.5", "1.5", "2.5", "3.5"):
        threshold = float(line)
        over, under = over_under_goals(matrix, threshold)
        probs.append(_prediction(f"OVER_{line}", "OVER", over, "poisson_dixon_coles"))
        probs.append(_prediction(f"UNDER_{line}", "UNDER", under, "poisson_dixon_coles"))

    btts_yes, btts_no = btts(matrix)
    probs.append(_prediction("BTTS_YES", "YES", btts_yes, "poisson_dixon_coles"))
    probs.append(_prediction("BTTS_NO", "NO", btts_no, "poisson_dixon_coles"))

    for side in ("HOME", "AWAY"):
        for line in ("0.5", "1.5"):
            over, _ = team_goals_over_under(matrix, side, float(line))
            probs.append(_prediction(f"{side}_GOALS_OVER_{line}", "OVER", over, "poisson_dixon_coles"))
        under, _ = team_goals_over_under(matrix, side, 1.5)
        probs.append(_prediction(f"{side}_GOALS_UNDER_1.5", "UNDER", under, "poisson_dixon_coles"))
        conceded_marginal = matrix.away_marginal if side == "HOME" else matrix.home_marginal
        probs.append(_prediction(f"CLEAN_SHEET_{side}", "YES", conceded_marginal[0], "poisson_dixon_coles"))
        probs.append(_prediction(f"TEAM_TO_SCORE_{side}", "YES", 1.0 - (matrix.home_marginal[0] if side == "HOME" else matrix.away_marginal[0]), "poisson_dixon_coles"))

    for combo_market in COMBO_MARKETS:
        p = combo_probability(matrix, combo_market)
        if p is not None:
            probs.append(_prediction(combo_market, combo_selection(combo_market), p, "poisson_dixon_coles_joint"))

    for hg in range(5):
        for ag in range(5):
            probs.append(_prediction(f"CORRECT_SCORE_{hg}_{ag}", f"{hg}-{ag}", correct_score(matrix, hg, ag), "poisson_dixon_coles"))

    share = _half_share(features)
    if share is None:
        reason = "Reliable first-half goal share statistics are unavailable"
        for line in ("0.5", "1.5"):
            probs.append(_unsupported(f"FIRST_HALF_OVER_{line}", "OVER", "poisson_dixon_coles", reason))
            probs.append(_unsupported(f"FIRST_HALF_UNDER_{line}", "UNDER", "poisson_dixon_coles", reason))
        for sel in ("HOME", "DRAW", "AWAY"):
            probs.append(_unsupported(f"HT_{sel}", sel, "poisson_dixon_coles", reason))
            for ft in ("HOME", "DRAW", "AWAY"):
                probs.append(_unsupported(f"HTFT_{sel}_{ft}", f"{sel}/{ft}", "two_half_joint", reason))
        for side in ("HOME", "AWAY"):
            probs.append(_unsupported(f"WIN_EITHER_HALF_{side}", side, "two_half_joint", reason))
    else:
        first_half = build_score_matrix(lh * share, la * share, rho=0.0, max_goals=8)
        second_half = build_score_matrix(lh * (1.0 - share), la * (1.0 - share), rho=0.0, max_goals=8)
        total_weight = sum(sum(row) for row in first_half.values) * sum(sum(row) for row in second_half.values)
        joint: dict[tuple[int, int, int, int], float] = {}
        for h1 in range(9):
            for a1 in range(9):
                for h2 in range(9):
                    for a2 in range(9):
                        if h1 + h2 > 12 or a1 + a2 > 12:
                            continue
                        w = first_half.values[h1][a1] * second_half.values[h2][a2] / total_weight
                        joint[(h1, a1, h2, a2)] = w

        def result(h: int, a: int) -> str:
            return "HOME" if h > a else ("AWAY" if a > h else "DRAW")

        fh_ht = {"HOME": 0.0, "DRAW": 0.0, "AWAY": 0.0}
        fhft = {(ht, ft): 0.0 for ht in ("HOME", "DRAW", "AWAY") for ft in ("HOME", "DRAW", "AWAY")}
        either = {"HOME": 0.0, "AWAY": 0.0}
        fh_over = {"0.5": 0.0, "1.5": 0.0}
        fh_under = {"0.5": 0.0, "1.5": 0.0}
        for (h1, a1, h2, a2), w in joint.items():
            ht = result(h1, a1)
            ft = result(h1 + h2, a1 + a2)
            fh_ht[ht] += w
            fhft[(ht, ft)] += w
            if h1 > a1 or (h1 + h2) > (a1 + a2):
                either["HOME"] += w
            if a1 > h1 or (a1 + a2) > (h1 + h2):
                either["AWAY"] += w
            fh_goals = h1 + a1
            for line in ("0.5", "1.5"):
                if fh_goals > float(line):
                    fh_over[line] += w
                if fh_goals < float(line):
                    fh_under[line] += w

        for line in ("0.5", "1.5"):
            probs.append(_prediction(f"FIRST_HALF_OVER_{line}", "OVER", fh_over[line], "two_half_joint"))
            probs.append(_prediction(f"FIRST_HALF_UNDER_{line}", "UNDER", fh_under[line], "two_half_joint"))
        for sel, p in fh_ht.items():
            probs.append(_prediction(f"HT_{sel}", sel, p, "two_half_joint"))
        for (ht, ft), p in fhft.items():
            probs.append(_prediction(f"HTFT_{ht}_{ft}", f"{ht}/{ft}", p, "two_half_joint"))
        for side, p in either.items():
            probs.append(_prediction(f"WIN_EITHER_HALF_{side}", side, p, "two_half_joint"))

    corner_model = _count_model(
        features=features,
        field="corners",
        baseline=features.competition_baseline_corners,
        minimum_sample=minimum_count_sample,
        half_life_days=90.0,
    )
    if corner_model is None:
        reason = "Insufficient verified corners statistics"
        for mkt, sel in (
            ("TOTAL_CORNERS_OVER_8.5", "OVER"), ("TOTAL_CORNERS_UNDER_8.5", "UNDER"),
            ("TOTAL_CORNERS_OVER_9.5", "OVER"), ("TOTAL_CORNERS_UNDER_9.5", "UNDER"),
            ("CORNER_HANDICAP_HOME_MINUS_1", "-1"), ("CORNER_HANDICAP_HOME_PLUS_1", "+1"),
            ("TEAM_CORNERS_OVER_3.5_HOME", "OVER"), ("TEAM_CORNERS_UNDER_3.5_HOME", "UNDER"),
            ("TEAM_CORNERS_OVER_3.5_AWAY", "OVER"), ("TEAM_CORNERS_UNDER_3.5_AWAY", "UNDER"),
        ):
            probs.append(_unsupported(mkt, sel, "negative_binomial", reason))
    else:
        home_dist, away_dist = corner_model
        total_dist = sum_independent_distributions(home_dist, away_dist)
        for line in ("8.5", "9.5"):
            over, under = over_under_count(total_dist, float(line))
            probs.append(_prediction(f"TOTAL_CORNERS_OVER_{line}", "OVER", over, "negative_binomial"))
            probs.append(_prediction(f"TOTAL_CORNERS_UNDER_{line}", "UNDER", under, "negative_binomial"))
        probs.append(_prediction("CORNER_HANDICAP_HOME_MINUS_1", "-1", handicap_cover(home_dist, -1.0), "negative_binomial"))
        probs.append(_prediction("CORNER_HANDICAP_HOME_PLUS_1", "+1", handicap_cover(home_dist, 1.0), "negative_binomial"))
        for side, dist in (("HOME", home_dist), ("AWAY", away_dist)):
            over, under = over_under_count(dist, 3.5)
            probs.append(_prediction(f"TEAM_CORNERS_OVER_3.5_{side}", "OVER", over, "negative_binomial"))
            probs.append(_prediction(f"TEAM_CORNERS_UNDER_3.5_{side}", "UNDER", under, "negative_binomial"))

    card_model = _count_model(
        features=features,
        field="cards",
        baseline=features.competition_baseline_cards,
        minimum_sample=minimum_count_sample,
        half_life_days=90.0,
    )
    if card_model is None:
        reason = "Insufficient verified cards statistics"
        for line in ("3.5", "4.5"):
            probs.append(_unsupported(f"CARDS_OVER_{line}", "OVER", "negative_binomial", reason))
            probs.append(_unsupported(f"CARDS_UNDER_{line}", "UNDER", "negative_binomial", reason))
    else:
        home_dist, away_dist = card_model
        total_cards = sum_independent_distributions(home_dist, away_dist)
        for line in ("3.5", "4.5"):
            over, under = over_under_count(total_cards, float(line))
            probs.append(_prediction(f"CARDS_OVER_{line}", "OVER", over, "negative_binomial"))
            probs.append(_prediction(f"CARDS_UNDER_{line}", "UNDER", under, "negative_binomial"))

    for p in probs:
        spec = get_market_spec(p.market)
        if spec is None:
            raise ValueError(f"Unregistered market identifier: {p.market}")

    supported = [p for p in probs if p.supported]
    if max_selections_per_fixture is not None:
        supported = sorted(supported, key=lambda p: p.raw_probability, reverse=True)[:max_selections_per_fixture]
        return supported + [p for p in probs if not p.supported]
    return probs


def _count_model(
    *,
    features: FixtureFeatures,
    field: str,
    baseline: float | None,
    minimum_sample: int,
    half_life_days: float,
) -> tuple[Any, Any] | None:
    home_values = getattr(features, f"recent_home_{field}")
    away_values = getattr(features, f"recent_away_{field}")
    home_opp = getattr(features, f"recent_home_opponent_{field}")
    away_opp = getattr(features, f"recent_away_opponent_{field}")
    if not home_values or not away_values:
        return None
    home_rate = estimate_distribution_rate(home_values, baseline, home_opp, minimum_sample=minimum_sample, decay_half_life=half_life_days)
    away_rate = estimate_distribution_rate(away_values, baseline, away_opp, minimum_sample=minimum_sample, decay_half_life=half_life_days)
    if home_rate is None or away_rate is None:
        return None
    home_mean = home_rate * 0.55
    away_mean = away_rate * 0.45
    home_disp = _estimate_dispersion(home_values, home_mean, minimum_sample) or 0.2
    away_disp = _estimate_dispersion(away_values, away_mean, minimum_sample) or 0.2
    return (
        build_count_distribution(home_mean, home_disp),
        build_count_distribution(away_mean, away_disp),
    )
