from __future__ import annotations

from dataclasses import dataclass
import re

from packages.prediction_engine.basketball.markets.catalog import BASKETBALL_COMBO_CONDITIONS, BASKETBALL_COMBO_MARKETS


@dataclass(frozen=True)
class BasketballScore:
    home_points: int
    away_points: int


@dataclass(frozen=True)
class BasketballGradeResult:
    market: str
    selection: str
    score: BasketballScore
    outcome: str


def _number(text: str) -> float:
    return float(text.replace("_", "."))


def _total_line(market: str) -> float | None:
    match = re.search(r"(?:BK_TOTAL_|TOTAL_)(?:OVER|UNDER)_(\d+(?:[._]\d+)?)", market)
    return _number(match.group(1)) if match else None


def _team_line(market: str) -> tuple[str, float] | None:
    match = re.search(r"(?:BK_TEAM_PTS_(HOME|AWAY)_|(HOME|AWAY)_PTS_)(?:OVER|UNDER)_(\d+(?:[._]\d+)?)", market)
    if not match:
        return None
    side = match.group(1) or match.group(2)
    return side, _number(match.group(3))


def condition_holds(condition: str, market: str, score: BasketballScore) -> bool:
    total = _total_line(market)
    team = _team_line(market)
    if condition == "BK_HOME_WIN":
        return score.home_points > score.away_points
    if condition == "BK_AWAY_WIN":
        return score.away_points > score.home_points
    if condition == "BK_TOTAL_OVER":
        return bool(total is not None and score.home_points + score.away_points > total)
    if condition == "BK_TOTAL_UNDER":
        return bool(total is not None and score.home_points + score.away_points < total)
    if condition == "BK_HOME_PTS_OVER":
        return bool(team is not None and team[0] == "HOME" and score.home_points > team[1])
    if condition == "BK_AWAY_PTS_OVER":
        return bool(team is not None and team[0] == "AWAY" and score.away_points > team[1])
    return False


def grade_basketball_prediction(market: str, selection: str, score: BasketballScore) -> BasketballGradeResult:
    outcome = "void"
    if market in ("BK_ML_HOME", "BK_ML_AWAY"):
        winner = "HOME" if score.home_points > score.away_points else "AWAY"
        outcome = "won" if market == f"BK_ML_{winner}" else "lost"
    elif market.startswith("BK_SPREAD_"):
        match = re.search(r"BK_SPREAD_(HOME|AWAY)_([+-]\d+(?:\.\d+)?)", market)
        if match:
            side, line = match.group(1), float(match.group(2))
            adjusted = (score.home_points + line) if side == "HOME" else (score.away_points + line)
            other = score.away_points if side == "HOME" else score.home_points
            outcome = "won" if adjusted > other else ("lost" if adjusted < other else "pushed")
    elif market.startswith("BK_TOTAL_"):
        total = _total_line(market)
        if total is not None and market.startswith("BK_TOTAL_OVER_"):
            combined = score.home_points + score.away_points
            outcome = "won" if combined > total else ("lost" if combined < total else "pushed")
        elif total is not None and market.startswith("BK_TOTAL_UNDER_"):
            combined = score.home_points + score.away_points
            outcome = "won" if combined < total else ("lost" if combined > total else "pushed")
    elif market.startswith("BK_TEAM_PTS_"):
        team = _team_line(market)
        if team is not None:
            side, line = team
            points = score.home_points if side == "HOME" else score.away_points
            if market.startswith("BK_TEAM_PTS_HOME_OVER_") or market.startswith("BK_TEAM_PTS_AWAY_OVER_"):
                outcome = "won" if points > line else ("lost" if points < line else "pushed")
            elif market.startswith("BK_TEAM_PTS_HOME_UNDER_") or market.startswith("BK_TEAM_PTS_AWAY_UNDER_"):
                outcome = "won" if points < line else ("lost" if points > line else "pushed")
    elif market in BASKETBALL_COMBO_MARKETS:
        conditions = BASKETBALL_COMBO_MARKETS[market]
        outcome = "won" if all(condition_holds(c, market, score) for c in conditions) else "lost"
    return BasketballGradeResult(market, selection, score, outcome)


def basketball_grade_fn(market: str, selection: str, home_points: int, away_points: int) -> str:
    return grade_basketball_prediction(market, selection, BasketballScore(home_points, away_points)).outcome
