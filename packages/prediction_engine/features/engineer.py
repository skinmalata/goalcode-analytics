from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from packages.prediction_engine.validation.inputs import (
    validate_data_completeness,
    validate_expected_goals_input,
    ExpectedGoalsInput,
)


@dataclass(frozen=True)
class FixtureFeatures:
    fixture_id: str
    kickoff_at: str
    competition_id: str
    season_id: str | None
    home_team_id: str
    away_team_id: str
    home_recent_matches: list[dict[str, Any]]
    away_recent_matches: list[dict[str, Any]]
    home_venue_matches: list[dict[str, Any]]
    away_venue_matches: list[dict[str, Any]]
    head_to_head: list[dict[str, Any]]
    competition_baseline_goals: float
    competition_baseline_corners: float | None = None
    competition_baseline_cards: float | None = None
    recent_home_corners: list[float] | None = None
    recent_away_corners: list[float] | None = None
    recent_home_opponent_corners: list[float] | None = None
    recent_away_opponent_corners: list[float] | None = None
    recent_home_cards: list[float] | None = None
    recent_away_cards: list[float] | None = None
    recent_home_opponent_cards: list[float] | None = None
    recent_away_opponent_cards: list[float] | None = None
    home_rest_days: float | None = None
    away_rest_days: float | None = None
    home_team_rating: float | None = None
    away_team_rating: float | None = None
    home_first_half_goal_share: float | None = None
    away_first_half_goal_share: float | None = None
    home_first_half_conceded_share: float | None = None
    away_first_half_conceded_share: float | None = None

    def to_feature_snapshot(self) -> dict[str, Any]:
        return {
            "fixture_id": self.fixture_id,
            "kickoff_at": self.kickoff_at,
            "competition_id": self.competition_id,
            "season_id": self.season_id,
            "home_team_id": self.home_team_id,
            "away_team_id": self.away_team_id,
            "competition_baseline_goals": self.competition_baseline_goals,
            "competition_baseline_corners": self.competition_baseline_corners,
            "competition_baseline_cards": self.competition_baseline_cards,
            "home_rest_days": self.home_rest_days,
            "away_rest_days": self.away_rest_days,
            "home_team_rating": self.home_team_rating,
            "away_team_rating": self.away_team_rating,
            "recent_sample_sizes": {
                "home_recent": len(self.home_recent_matches),
                "away_recent": len(self.away_recent_matches),
                "home_venue": len(self.home_venue_matches),
                "away_venue": len(self.away_venue_matches),
                "h2h": len(self.head_to_head),
                "home_corners": len(self.recent_home_corners or []),
                "away_corners": len(self.recent_away_corners or []),
                "home_cards": len(self.recent_home_cards or []),
                "away_cards": len(self.recent_away_cards or []),
            },
        }


def filter_prior_matches(
    matches: list[dict[str, Any]],
    kickoff_at: Any,
) -> list[dict[str, Any]]:
    """Return only matches strictly before kickoff to prevent future-information leakage."""
    result = []
    for match in matches:
        played_at = match.get("played_at")
        if played_at is None:
            continue
        if str(played_at) < str(kickoff_at):
            result.append(match)
    return sorted(result, key=lambda m: str(m["played_at"]), reverse=True)


def exponential_weight(played_at: Any, kickoff_at: Any, half_life_days: float = 90.0) -> float:
    from datetime import datetime, timezone

    def parse(value: Any) -> datetime:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        text = str(value).replace("Z", "+00:00")
        return datetime.fromisoformat(text)

    age_days = (parse(kickoff_at) - parse(played_at)).total_seconds() / 86400.0
    if age_days < 0:
        raise ValueError("Cannot weight a future match")
    decay = 0.5 ** (age_days / half_life_days)
    return max(decay, 1e-6)


def weighted_mean(values: list[float], weights: list[float]) -> float:
    if not values:
        return 0.0
    total_weight = sum(weights)
    if total_weight <= 0:
        return sum(values) / len(values)
    return sum(v * w for v, w in zip(values, weights)) / total_weight


def compute_recent_form(
    matches: list[dict[str, Any]],
    team_id: str,
    kickoff_at: Any,
    half_life_days: float = 90.0,
    max_matches: int = 10,
) -> dict[str, float]:
    prior = filter_prior_matches(matches, kickoff_at)[:max_matches]
    if not prior:
        return {"matches": 0, "points_per_game": 0.0, "goals_for": 0.0, "goals_against": 0.0}
    weights = [exponential_weight(m["played_at"], kickoff_at, half_life_days) for m in prior]
    gf, ga, points = [], [], []
    for m in prior:
        is_home = str(m.get("home_team_id")) == str(team_id)
        scored = float(m["home_score"] if is_home else m["away_score"])
        conceded = float(m["away_score"] if is_home else m["home_score"])
        gf.append(scored)
        ga.append(conceded)
        points.append(3.0 if scored > conceded else (1.0 if scored == conceded else 0.0))
    return {
        "matches": float(len(prior)),
        "points_per_game": weighted_mean(points, weights),
        "goals_for": weighted_mean(gf, weights),
        "goals_against": weighted_mean(ga, weights),
        "clean_sheet_rate": sum(1 for v in ga if v == 0) / len(ga),
        "failed_to_score_rate": sum(1 for v in gf if v == 0) / len(gf),
    }


def compute_team_strength_ratings(
    all_matches: list[dict[str, Any]],
    kickoff_at: Any,
    half_life_days: float = 120.0,
    iterations: int = 15,
) -> dict[str, float]:
    """Iterative goal-difference strength rating with temporal decay (prior matches only)."""
    prior = filter_prior_matches(all_matches, kickoff_at)
    teams: set[str] = set()
    for m in prior:
        teams.add(str(m["home_team_id"]))
        teams.add(str(m["away_team_id"]))
    ratings = {team: 1.0 for team in teams}
    if not prior:
        return ratings
    weights = [exponential_weight(m["played_at"], kickoff_at, half_life_days) for m in prior]
    for _ in range(iterations):
        new_ratings = dict(ratings)
        for team in teams:
            weighted_gd = 0.0
            weight_total = 0.0
            for m, w in zip(prior, weights):
                h, a = str(m["home_team_id"]), str(m["away_team_id"])
                if h != team and a != team:
                    continue
                scored = float(m["home_score"] if h == team else m["away_score"])
                conceded = float(m["away_score"] if h == team else m["home_score"])
                opponent = a if h == team else h
                opponent_rating = ratings.get(opponent, 1.0)
                adjusted = (scored / opponent_rating) - (conceded * opponent_rating)
                weighted_gd += adjusted * w
                weight_total += w
            if weight_total > 0:
                new_ratings[team] = max(0.4, min(2.5, 1.0 + 0.06 * (weighted_gd / weight_total)))
        ratings = new_ratings
    return ratings


def compute_h2h_summary(
    head_to_head: list[dict[str, Any]],
    home_team_id: str,
    kickoff_at: Any,
    max_matches: int = 6,
) -> dict[str, float]:
    prior = filter_prior_matches(head_to_head, kickoff_at)[:max_matches]
    if not prior:
        return {"matches": 0, "home_wins": 0, "draws": 0, "away_wins": 0, "home_goals": 0, "away_goals": 0}
    home_wins = draws = away_wins = 0
    home_goals = away_goals = 0.0
    for m in prior:
        h = float(m["home_score"])
        a = float(m["away_score"])
        home_goals += h if str(m["home_team_id"]) == str(home_team_id) else a
        away_goals += a if str(m["home_team_id"]) == str(home_team_id) else h
        if h == a:
            draws += 1
        elif (h > a) == (str(m["home_team_id"]) == str(home_team_id)):
            home_wins += 1
        else:
            away_wins += 1
    return {
        "matches": float(len(prior)),
        "home_wins": float(home_wins),
        "draws": float(draws),
        "away_wins": float(away_wins),
        "home_goals": home_goals,
        "away_goals": away_goals,
    }


def build_features(
    fixture: dict[str, Any],
    all_historical_matches: list[dict[str, Any]],
    *,
    competition_baseline_goals: float,
    competition_baseline_corners: float | None = None,
    competition_baseline_cards: float | None = None,
    head_to_head: list[dict[str, Any]] | None = None,
    half_life_days: float = 90.0,
    minimum_sample: int = 5,
) -> FixtureFeatures:
    kickoff = fixture["kickoff_at"]
    home_id = str(fixture["home_team_id"])
    away_id = str(fixture["away_team_id"])
    prior = filter_prior_matches(all_historical_matches, kickoff)

    def team_matches(team_id: str) -> list[dict[str, Any]]:
        return [m for m in prior if str(m["home_team_id"]) == team_id or str(m["away_team_id"]) == team_id]

    def venue_matches(team_id: str, venue: str) -> list[dict[str, Any]]:
        key = "home_team_id" if venue == "home" else "away_team_id"
        return [m for m in prior if str(m[key]) == team_id]

    ratings = compute_team_strength_ratings(prior, kickoff, half_life_days=half_life_days)
    rest_days = {}
    for team_id in (home_id, away_id):
        matches = team_matches(team_id)
        if matches:
            from datetime import datetime, timezone

            def parse(value: Any) -> datetime:
                if isinstance(value, datetime):
                    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
                return datetime.fromisoformat(str(value).replace("Z", "+00:00"))

            rest_days[team_id] = (parse(kickoff) - parse(matches[0]["played_at"])).total_seconds() / 86400.0
        else:
            rest_days[team_id] = None

    def metric_series(
        matches: list[dict[str, Any]], key: str, team_id: str, opponent: bool = False, limit: int = 10
    ) -> list[float] | None:
        values: list[float] = []
        for m in matches[:limit]:
            is_home = str(m["home_team_id"]) == team_id
            prefix = ("away" if is_home else "home") if opponent else ("home" if is_home else "away")
            val = m.get(f"{prefix}_{key}")
            if val is not None:
                values.append(float(val))
        return values if values else None

    home_recent = team_matches(home_id)
    away_recent = team_matches(away_id)
    home_venue = venue_matches(home_id, "home")
    away_venue = venue_matches(away_id, "away")

    return FixtureFeatures(
        fixture_id=str(fixture["id"]),
        kickoff_at=str(kickoff),
        competition_id=str(fixture["competition_id"]),
        season_id=str(fixture["season_id"]) if fixture.get("season_id") else None,
        home_team_id=home_id,
        away_team_id=away_id,
        home_recent_matches=home_recent[:max(minimum_sample * 3, 15)],
        away_recent_matches=away_recent[:max(minimum_sample * 3, 15)],
        home_venue_matches=home_venue[:max(minimum_sample * 3, 15)],
        away_venue_matches=away_venue[:max(minimum_sample * 3, 15)],
        head_to_head=filter_prior_matches(head_to_head or [], kickoff),
        competition_baseline_goals=float(competition_baseline_goals),
        competition_baseline_corners=competition_baseline_corners,
        competition_baseline_cards=competition_baseline_cards,
        recent_home_corners=metric_series(home_recent, "corners", home_id),
        recent_away_corners=metric_series(away_recent, "corners", away_id),
        recent_home_opponent_corners=metric_series(home_recent, "corners", home_id, opponent=True),
        recent_away_opponent_corners=metric_series(away_recent, "corners", away_id, opponent=True),
        recent_home_cards=metric_series(home_recent, "cards", home_id),
        recent_away_cards=metric_series(away_recent, "cards", away_id),
        recent_home_opponent_cards=metric_series(home_recent, "cards", home_id, opponent=True),
        recent_away_opponent_cards=metric_series(away_recent, "cards", away_id, opponent=True),
        home_rest_days=rest_days[home_id],
        away_rest_days=rest_days[away_id],
        home_team_rating=ratings.get(home_id, 1.0),
        away_team_rating=ratings.get(away_id, 1.0),
    )
