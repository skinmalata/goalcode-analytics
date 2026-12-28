from datetime import datetime, timedelta, timezone

import pytest

from packages.prediction_engine.features.engineer import (
    build_features,
    compute_recent_form,
    exponential_weight,
    filter_prior_matches,
)
from packages.prediction_engine.models.xg import estimate_distribution_rate, estimate_expected_goals
from packages.prediction_engine.validation.inputs import ValidationError, validate_expected_goals_input, ExpectedGoalsInput


def _match(played_at, home, away, hs, as_, **extra):
    return {
        "id": f"{home}-{away}-{played_at}",
        "played_at": played_at.isoformat(),
        "competition_id": "comp-1",
        "home_team_id": home,
        "away_team_id": away,
        "home_score": hs,
        "away_score": as_,
        **extra,
    }


def test_filter_prior_matches_prevents_future_leakage():
    kickoff = datetime(2026, 3, 1, 15, tzinfo=timezone.utc)
    matches = [
        _match(kickoff + timedelta(hours=1), "A", "B", 2, 1),
        _match(kickoff - timedelta(days=1), "A", "C", 1, 0),
        _match(kickoff - timedelta(days=3), "B", "C", 0, 0),
    ]
    prior = filter_prior_matches(matches, kickoff.isoformat())
    assert len(prior) == 2
    assert all(str(m["played_at"]) < str(kickoff) for m in prior)


def test_exponential_weight_decays():
    kickoff = datetime(2026, 3, 1, tzinfo=timezone.utc)
    w_recent = exponential_weight((kickoff - timedelta(days=1)).isoformat(), kickoff.isoformat(), 90)
    w_old = exponential_weight((kickoff - timedelta(days=180)).isoformat(), kickoff.isoformat(), 90)
    assert w_recent > w_old
    assert w_old == pytest.approx(0.25, abs=1e-6)


def _history(kickoff, count=12):
    matches = []
    for i in range(count):
        day = kickoff - timedelta(days=(i + 1) * 3)
        matches.append(_match(day, "H", f"O{i}", 2, 1, home_corners=6, away_corners=3, home_cards=2, away_cards=1))
        matches.append(_match(day, f"O{i}", "A", 1, 2, home_corners=4, away_corners=5, home_cards=1, away_cards=2))
    return matches


def test_xg_estimation_and_feature_snapshot():
    kickoff = datetime(2026, 3, 1, 15, tzinfo=timezone.utc)
    history = _history(kickoff)
    fixture = {"id": "F1", "kickoff_at": kickoff.isoformat(), "competition_id": "comp-1", "season_id": None, "home_team_id": "H", "away_team_id": "A"}
    features = build_features(fixture, history, competition_baseline_goals=2.6)
    xg = estimate_expected_goals(features)
    assert 0.1 < xg.home < 6.0
    assert 0.1 < xg.away < 6.0
    assert xg.home > xg.away
    assert features.to_feature_snapshot()["fixture_id"] == "F1"
    assert compute_recent_form(features.home_recent_matches, "H", features.kickoff_at)["matches"] == 10


def test_insufficient_sample_rejected():
    kickoff = datetime(2026, 3, 1, tzinfo=timezone.utc)
    history = _history(kickoff, count=2)
    fixture = {"id": "F1", "kickoff_at": kickoff.isoformat(), "competition_id": "comp-1", "season_id": None, "home_team_id": "H", "away_team_id": "A"}
    features = build_features(fixture, history, competition_baseline_goals=2.6)
    with pytest.raises(ValueError, match="Insufficient historical sample"):
        estimate_expected_goals(features)


def test_invalid_expected_goals_inputs_rejected():
    with pytest.raises(ValidationError):
        validate_expected_goals_input(ExpectedGoalsInput(-1, 1, 1, 1, 2.6))
    with pytest.raises(ValidationError):
        validate_expected_goals_input(ExpectedGoalsInput(1, 1, 1, 1, 0))


def test_distribution_rate_requires_sample():
    assert estimate_distribution_rate([5, 6], 10.0, minimum_sample=5) is None
    rate = estimate_distribution_rate([5, 6, 7, 6, 5, 6, 8, 4, 5, 6], 10.0, minimum_sample=5)
    assert rate is not None and 0 < rate < 20
