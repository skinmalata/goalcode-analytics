import pytest

from packages.prediction_engine.evidence.selection import (
    assess_evidence,
    binomial_upper_tail,
    selection_family,
    wilson_lower_bound,
)
from packages.prediction_engine.markets.combos import COMBO_MARKETS, combo_probability, condition_holds
from packages.prediction_engine.markets.grading import MatchScore, grade_prediction
from packages.prediction_engine.models.poisson import build_score_matrix


def test_combo_probabilities_match_score_matrix():
    matrix = build_score_matrix(1.6, 1.2)
    total = sum(sum(row) for row in matrix.values)
    for market in COMBO_MARKETS:
        p = combo_probability(matrix, market)
        assert p is not None and 0 <= p <= 1
        assert p <= total + 1e-9
    assert combo_probability(matrix, "UNKNOWN") is None


def test_combo_grading_matches_conditions():
    matrix = build_score_matrix(1.5, 1.1)
    for market, conditions in COMBO_MARKETS.items():
        for h in range(5):
            for a in range(5):
                expected = "won" if all(condition_holds(c, h, a) for c in conditions) else "lost"
                result = grade_prediction(market, "YES", MatchScore(h, a))
                assert result.outcome == expected


def test_wilson_and_binomial_functions():
    assert wilson_lower_bound(0, 10) == 0.0
    assert 0.2 < wilson_lower_bound(7, 10) < 0.7
    assert binomial_upper_tail(7, 10, 0.2) < 0.05
    assert binomial_upper_tail(2, 10, 0.2) > 0.5


@pytest.mark.parametrize("market,family", [
    ("TEAM_TO_SCORE_HOME", "team_to_score"),
    ("COMBO_TTS_HOME_OV2", "combo"),
    ("OVER_2.5", "match_goals"),
    ("1X2_HOME", "winner"),
    ("DOUBLE_CHANCE_HOME_DRAW", "double_chance"),
    ("DNB_AWAY", "dnb"),
    ("CORRECT_SCORE_1_0", None),
])
def test_selection_families(market, family):
    assert selection_family(market) == family


def test_evidence_gate_requires_significant_h2h_or_form():
    recent = [
        {"home_team_id": "H", "away_team_id": "X", "home_score": 2, "away_score": 2},
        {"home_team_id": "Y", "away_team_id": "H", "home_score": 2, "away_score": 2},
        {"home_team_id": "H", "away_team_id": "Z", "home_score": 3, "away_score": 1},
        {"home_team_id": "Z", "away_team_id": "H", "home_score": 1, "away_score": 3},
        {"home_team_id": "H", "away_team_id": "X", "home_score": 2, "away_score": 2},
        {"home_team_id": "Y", "away_team_id": "H", "home_score": 2, "away_score": 2},
        {"home_team_id": "H", "away_team_id": "Z", "home_score": 3, "away_score": 1},
        {"home_team_id": "Z", "away_team_id": "H", "home_score": 1, "away_score": 3},
        {"home_team_id": "H", "away_team_id": "X", "home_score": 2, "away_score": 2},
        {"home_team_id": "Y", "away_team_id": "H", "home_score": 2, "away_score": 2},
    ]
    assessment = assess_evidence(
        market="OVER_3.5", selection="OVER", model_probability=0.28,
        home_team_id="H", away_team_id="A", h2h_matches=[], recent_matches=recent,
    )
    assert assessment.meets_target_odds is True
    assert assessment.is_statistically_supported is True
    assert "recent_form" in assessment.sources
    assert assessment.recent_form.hits == 10
    assert assessment.recent_form.p_value < 0.05


def test_evidence_gate_rejects_weak_and_out_of_band():
    recent = [{"home_team_id": "H", "away_team_id": "X", "home_score": 1, "away_score": 0}] * 10
    weak = assess_evidence(
        market="OVER_3.5", selection="OVER", model_probability=0.28,
        home_team_id="H", away_team_id="A", h2h_matches=[], recent_matches=recent,
    )
    assert weak.is_statistically_supported is False
    assert weak.h2h is None
    out_of_band = assess_evidence(
        market="TEAM_TO_SCORE_HOME", selection="YES", model_probability=0.75,
        home_team_id="H", away_team_id="A", h2h_matches=[], recent_matches=recent,
    )
    assert out_of_band.meets_target_odds is False
    assert out_of_band.is_statistically_supported is False
