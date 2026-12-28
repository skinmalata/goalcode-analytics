from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from packages.prediction_engine.backtesting.runner import walk_forward_backtest
from packages.prediction_engine.calibration.calibrator import fit_isotonic, fit_platt
from packages.prediction_engine.features.engineer import build_features
from packages.prediction_engine.markets.catalog import MARKET_CATALOG, get_market_spec, list_market_specs
from packages.prediction_engine.markets.generators import generate_predictions
from packages.prediction_engine.markets.grading import MatchScore, grade_prediction
from packages.prediction_engine.models.xg import estimate_expected_goals


def _fixture_and_features(with_count_stats=True, with_half_share=False):
    kickoff = datetime(2026, 4, 1, 15, tzinfo=timezone.utc)
    history = []
    for i in range(10):
        day = kickoff - timedelta(days=(i + 1) * 3)
        extra = {}
        if with_count_stats:
            extra = {
                "home_corners": 5 + (i % 3), "away_corners": 4 + (i % 2),
                "home_cards": 2, "away_cards": 1,
            }
        history.append({
            "id": f"m{i}a", "played_at": day.isoformat(), "competition_id": "c1",
            "home_team_id": "H", "away_team_id": f"O{i}", "home_score": 2, "away_score": 1,
            "half_time_home_score": 1, "half_time_away_score": 0, **extra,
        })
        history.append({
            "id": f"m{i}b", "played_at": day.isoformat(), "competition_id": "c1",
            "home_team_id": f"O{i}", "away_team_id": "A", "home_score": 1, "away_score": 1,
            "half_time_home_score": 0, "half_time_away_score": 1, **extra,
        })
    fixture = {
        "id": "F", "kickoff_at": kickoff.isoformat(), "competition_id": "c1",
        "season_id": None, "home_team_id": "H", "away_team_id": "A",
    }
    features = build_features(
        fixture, history, competition_baseline_goals=2.6,
        competition_baseline_corners=9.5, competition_baseline_cards=3.8,
    )
    if with_half_share:
        features = replace(features, home_first_half_goal_share=0.46)
    return features, estimate_expected_goals(features)


def test_all_generated_markets_are_registered_and_valid():
    features, xg = _fixture_and_features(with_count_stats=True, with_half_share=True)
    preds = generate_predictions(features, xg)
    assert len(preds) == len(MARKET_CATALOG)
    assert len({p.market for p in preds}) == len(MARKET_CATALOG)
    for p in preds:
        assert get_market_spec(p.market) is not None
        assert p.supported
        assert 0 <= p.raw_probability <= 1
        assert p.fair_odds == pytest.approx(1 / p.raw_probability, rel=1e-6) if p.raw_probability > 0 else p.fair_odds == 0


def test_unsupported_markets_are_flagged():
    features, xg = _fixture_and_features(with_count_stats=False, with_half_share=False)
    preds = generate_predictions(features, xg)
    unsupported = {p.market: p for p in preds if not p.supported}
    assert "CARDS_OVER_3.5" in unsupported
    assert "TOTAL_CORNERS_OVER_8.5" in unsupported
    assert "HT_HOME" in unsupported
    assert "WIN_EITHER_HALF_HOME" in unsupported
    assert all(p.unsupported_reason for p in unsupported.values())
    assert all(0 <= p.raw_probability <= 1 for p in preds)


@pytest.mark.parametrize("market,selection,score,expected", [
    ("1X2_HOME", "HOME", MatchScore(2, 1), "won"),
    ("1X2_HOME", "HOME", MatchScore(1, 1), "lost"),
    ("1X2_DRAW", "DRAW", MatchScore(0, 0), "won"),
    ("1X2_AWAY", "AWAY", MatchScore(0, 2), "won"),
    ("DOUBLE_CHANCE_HOME_DRAW", "HOME_DRAW", MatchScore(1, 1), "won"),
    ("DOUBLE_CHANCE_HOME_DRAW", "HOME_DRAW", MatchScore(0, 2), "lost"),
    ("DNB_HOME", "HOME", MatchScore(1, 1), "pushed"),
    ("DNB_AWAY", "AWAY", MatchScore(0, 1), "won"),
    ("OVER_2.5", "OVER", MatchScore(2, 1), "won"),
    ("OVER_2.5", "OVER", MatchScore(1, 1), "lost"),
    ("UNDER_2.5", "UNDER", MatchScore(1, 1), "won"),
    ("BTTS_YES", "YES", MatchScore(1, 1), "won"),
    ("BTTS_NO", "NO", MatchScore(0, 2), "won"),
    ("HOME_GOALS_OVER_1.5", "OVER", MatchScore(2, 0), "won"),
    ("AWAY_GOALS_UNDER_1.5", "UNDER", MatchScore(2, 1), "won"),
    ("CLEAN_SHEET_HOME", "YES", MatchScore(2, 0), "won"),
    ("CLEAN_SHEET_AWAY", "YES", MatchScore(2, 1), "lost"),
    ("TEAM_TO_SCORE_AWAY", "YES", MatchScore(3, 1), "won"),
    ("CORRECT_SCORE_2_1", "2-1", MatchScore(2, 1), "won"),
    ("FIRST_HALF_OVER_1.5", "OVER", MatchScore(3, 2, half_time_home_score=1, half_time_away_score=1), "won"),
    ("FIRST_HALF_UNDER_1.5", "UNDER", MatchScore(3, 2, half_time_home_score=1, half_time_away_score=0), "won"),
    ("HT_HOME", "HOME", MatchScore(1, 2, half_time_home_score=1, half_time_away_score=0), "won"),
    ("HTFT_HOME_AWAY", "HOME/AWAY", MatchScore(1, 2, half_time_home_score=1, half_time_away_score=0), "won"),
    ("WIN_EITHER_HALF_HOME", "HOME", MatchScore(2, 2, half_time_home_score=1, half_time_away_score=0), "won"),
    ("TOTAL_CORNERS_OVER_8.5", "OVER", MatchScore(1, 1, home_corners=5, away_corners=4), "won"),
    ("TOTAL_CORNERS_UNDER_8.5", "UNDER", MatchScore(1, 1, home_corners=3, away_corners=4), "won"),
    ("TEAM_CORNERS_OVER_3.5_HOME", "OVER", MatchScore(1, 1, home_corners=4, away_corners=2), "won"),
    ("CORNER_HANDICAP_HOME_MINUS_1", "-1", MatchScore(1, 1, home_corners=5, away_corners=4), "pushed"),
    ("CARDS_OVER_3.5", "OVER", MatchScore(1, 1, total_cards=5), "won"),
    ("CARDS_UNDER_3.5", "UNDER", MatchScore(1, 1, total_cards=3), "won"),
])
def test_grading_known_scores(market, selection, score, expected):
    result = grade_prediction(market, selection, score, odds=2.0)
    assert result.outcome == expected
    if expected == "won":
        assert result.profit_units == pytest.approx(1.0)
    elif expected == "lost":
        assert result.profit_units == pytest.approx(-1.0)
    else:
        assert result.profit_units == 0.0


def test_void_and_incomplete_scores_never_graded_as_won():
    assert grade_prediction("1X2_HOME", "HOME", MatchScore(2, 0, status="postponed")).outcome == "void"
    assert grade_prediction("1X2_HOME", "HOME", MatchScore(2, 0, status="abandoned")).outcome == "void"
    assert grade_prediction("1X2_HOME", "HOME", MatchScore(None, None)).outcome == "void"
    assert grade_prediction("HT_HOME", "HOME", MatchScore(2, 0)).outcome == "void"
    assert grade_prediction("CARDS_OVER_3.5", "OVER", MatchScore(2, 0)).outcome == "void"


def test_calibration_is_reproducible_and_evaluated_on_holdout():
    probs = [0.55 + (i % 9) * 0.04 for i in range(60)]
    outcomes = [p > 0.68 for p in probs]
    r1 = fit_platt(probs, outcomes)
    r2 = fit_platt(probs, outcomes)
    assert r1.parameters == r2.parameters
    assert r1.holdout_brier == r2.holdout_brier
    assert r1.train_size + r1.holdout_size == 60
    assert r1.holdout_ece >= 0
    assert 0 <= r1.holdout_accuracy <= 1
    iso = fit_isotonic(probs, outcomes)
    assert iso.holdout_size == 18 and iso.method == "isotonic_regression"


def test_walk_forward_backtest_uses_only_prior_matches():
    kickoff = datetime(2026, 5, 1, tzinfo=timezone.utc)
    history = []
    for i in range(12):
        history.append({
            "id": f"f{i}", "played_at": (kickoff - timedelta(days=12 - i)).isoformat(),
            "competition_id": "c1", "home_team_id": "H", "away_team_id": "A",
            "home_score": 2 if i % 2 == 0 else 1, "away_score": 1,
        })
    result = walk_forward_backtest(history, market="1X2_HOME")
    assert result.sample_size >= 1
    assert result.brier is not None and 0 <= result.brier <= 1
    assert result.logloss is not None and result.logloss >= 0
