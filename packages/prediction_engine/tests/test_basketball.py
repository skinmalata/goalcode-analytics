import pytest

from packages.prediction_engine.basketball import (
    BASKETBALL_CATALOG,
    BasketballFeatures,
    BasketballScore,
    basketball_grade_fn,
    estimate_match_points,
    generate_basketball_predictions,
    grade_basketball_prediction,
)
from packages.prediction_engine.evidence.selection import assess_evidence


def test_basketball_catalog_and_model():
    assert {"BK_ML_HOME", "BK_SPREAD_HOME_-4.5", "BK_TOTAL_OVER_215.5", "BK_COMBO_HOME_ML_TOTAL_OVER_215_5"} <= set(BASKETBALL_CATALOG)
    features = BasketballFeatures(
        home_recent=[(120, 105), (118, 110), (125, 102)] * 4,
        away_recent=[(108, 112), (105, 115), (110, 108)] * 4,
        h2h_recent=[],
    )
    home_mean, away_mean, sd_home, sd_away = estimate_match_points(features)
    assert 100 < home_mean < 135 and 95 < away_mean < 125
    assert sd_home > 10 and sd_away > 10
    predictions = generate_basketball_predictions(features)
    assert len(predictions) >= 30
    for p in predictions:
        assert 0 < p.raw_probability < 1 and abs(p.fair_odds - 1 / p.raw_probability) < 1e-9


def test_basketball_grading_and_combos():
    score = BasketballScore(118, 109)
    assert grade_basketball_prediction("BK_ML_HOME", "YES", score).outcome == "won"
    assert grade_basketball_prediction("BK_SPREAD_HOME_-4.5", "YES", score).outcome == "won"
    assert grade_basketball_prediction("BK_SPREAD_HOME_-9.5", "YES", score).outcome == "lost"
    assert grade_basketball_prediction("BK_TOTAL_OVER_215.5", "YES", score).outcome == "won"
    assert grade_basketball_prediction("BK_TOTAL_UNDER_215.5", "YES", score).outcome == "lost"
    assert grade_basketball_prediction("BK_TEAM_PTS_HOME_OVER_110.5", "YES", score).outcome == "won"
    assert grade_basketball_prediction("BK_COMBO_HOME_ML_TOTAL_OVER_215_5", "YES", score).outcome == "won"
    assert grade_basketball_prediction("BK_COMBO_AWAY_ML_TOTAL_OVER_215_5", "YES", score).outcome == "lost"


def test_basketball_evidence_gate_uses_basketball_grading():
    h2h = [
        {"home_team_id": "H", "away_team_id": "A", "home_score": 120, "away_score": 105}
        for _ in range(5)
    ]
    form = [
        {"home_team_id": "H", "away_team_id": "X", "home_score": 120, "away_score": 105}
        for _ in range(10)
    ]
    assessment = assess_evidence(
        market="BK_TOTAL_OVER_215.5", selection="YES", model_probability=0.30,
        home_team_id="H", away_team_id="A", h2h_matches=h2h, recent_matches=form,
        grade_fn=basketball_grade_fn,
    )
    assert assessment.is_statistically_supported is True
    assert "h2h" in assessment.sources and "recent_form" in assessment.sources


def test_basketball_evidence_gate_rejects_out_of_band():
    assessment = assess_evidence(
        market="BK_ML_HOME", selection="YES", model_probability=0.80,
        home_team_id="H", away_team_id="A", h2h_matches=[], recent_matches=[],
        grade_fn=basketball_grade_fn,
    )
    assert assessment.meets_target_odds is False
    assert assessment.is_statistically_supported is False
