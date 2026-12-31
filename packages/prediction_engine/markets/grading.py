from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from packages.prediction_engine.markets.combos import combo_conditions, condition_holds


@dataclass(frozen=True)
class MatchScore:
    home_score: int | None
    away_score: int | None
    status: str = "finished"
    half_time_home_score: int | None = None
    half_time_away_score: int | None = None
    home_corners: int | None = None
    away_corners: int | None = None
    total_cards: int | None = None
    home_fouls: int | None = None
    away_fouls: int | None = None


@dataclass(frozen=True)
class GradeResult:
    outcome: str
    reason: str
    profit_units: float = 0.0


def _result(home: int, away: int) -> str:
    return "HOME" if home > away else ("AWAY" if away > home else "DRAW")


def grade_prediction(
    market: str,
    selection: str,
    score: MatchScore,
    *,
    odds: float | None = None,
) -> GradeResult:
    """Grade a standardised market selection against a completed match score.

    Returns 'void' for void/postponed/abandoned matches or missing required statistics.
    Returns 'pushed' for draw-no-bet and Asian corner handicap pushes.
    """
    if score.status != "finished":
        return GradeResult("void", f"Match status is {score.status}, not finished")
    if score.home_score is None or score.away_score is None:
        return GradeResult("void", "Final score is incomplete")

    h, a = int(score.home_score), int(score.away_score)
    ft = _result(h, a)
    outcome: str
    reason: str

    if market.startswith("1X2_") or market.startswith("HT_"):
        if market.startswith("HT_"):
            if score.half_time_home_score is None or score.half_time_away_score is None:
                return GradeResult("void", "Half-time score is incomplete")
            actual = _result(int(score.half_time_home_score), int(score.half_time_away_score))
        else:
            actual = ft
        outcome = "won" if actual == selection else "lost"
        reason = f"Result {actual} vs selection {selection}"

    elif market.startswith("DOUBLE_CHANCE_"):
        sides = set(selection.split("_"))
        outcome = "won" if ft in sides else "lost"
        reason = f"Full-time result {ft} in {sorted(sides)}"

    elif market.startswith("DNB_"):
        if ft == "DRAW":
            return GradeResult("pushed", "Draw no bet stake returned", 0.0)
        outcome = "won" if ft == selection else "lost"
        reason = f"Full-time result {ft}"

    elif market.startswith("FIRST_HALF_"):
        if score.half_time_home_score is None or score.half_time_away_score is None:
            return GradeResult("void", "Half-time score is incomplete")
        goals = int(score.half_time_home_score) + int(score.half_time_away_score)
        line = float(market.split("_")[-1])
        outcome = "won" if (goals > line if "OVER" in market else goals < line) else "lost"
        reason = f"First-half goals {goals} vs line {line}"

    elif market.startswith("HTFT_"):
        if score.half_time_home_score is None or score.half_time_away_score is None:
            return GradeResult("void", "Half-time score is incomplete")
        ht = _result(int(score.half_time_home_score), int(score.half_time_away_score))
        actual = f"{ht}/{ft}"
        outcome = "won" if actual == selection else "lost"
        reason = f"HT/FT {actual} vs selection {selection}"

    elif market.startswith("WIN_EITHER_HALF_"):
        if score.half_time_home_score is None or score.half_time_away_score is None:
            return GradeResult("void", "Half-time score is incomplete")
        hh, ha = int(score.half_time_home_score), int(score.half_time_away_score)
        sh, sa = h - hh, a - ha
        if selection == "HOME":
            won = (hh > ha) or (sh > sa)
        else:
            won = (ha > hh) or (sa > sh)
        outcome = "won" if won else "lost"
        reason = f"Half scores {hh}-{ha} and {sh}-{sa}"

    elif market.startswith("OVER_") or market.startswith("UNDER_"):
        line = float(market.split("_")[-1])
        goals = h + a
        outcome = "won" if (goals > line if market.startswith("OVER") else goals < line) else "lost"
        reason = f"Total goals {goals} vs line {line}"

    elif market.startswith("BTTS_"):
        yes = h > 0 and a > 0
        outcome = "won" if (yes if selection == "YES" else not yes) else "lost"
        reason = f"Score {h}-{a}, BTTS {'Yes' if yes else 'No'}"

    elif market.startswith("CLEAN_SHEET_"):
        side = market.rsplit("_", 1)[-1]
        conceded = a if side == "HOME" else h
        outcome = "won" if conceded == 0 else "lost"
        reason = f"Conceded {conceded}"

    elif market.startswith("TEAM_TO_SCORE_"):
        side = market.rsplit("_", 1)[-1]
        scored = h if side == "HOME" else a
        outcome = "won" if scored > 0 else "lost"
        reason = f"Team scored {scored}"

    elif market.startswith("HOME_GOALS_") or market.startswith("AWAY_GOALS_"):
        side, rest = market.split("_", 1)
        _, direction, line_text = rest.split("_")
        line = float(line_text)
        goals = h if side == "HOME" else a
        outcome = "won" if (goals > line if direction == "OVER" else goals < line) else "lost"
        reason = f"{side} goals {goals} vs line {line}"

    elif market.startswith("CORRECT_SCORE_"):
        actual = f"{h}-{a}"
        outcome = "won" if actual == selection else "lost"
        reason = f"Correct score {actual} vs {selection}"

    elif market.startswith("TOTAL_CORNERS_") or market.startswith("TEAM_CORNERS_") or market.startswith("CORNER_HANDICAP_") or market.startswith("CARDS_"):
        if market.startswith("TOTAL_CORNERS_") or market.startswith("CORNER_HANDICAP_"):
            if score.home_corners is None or score.away_corners is None:
                return GradeResult("void", "Corner statistics are incomplete")
            total = int(score.home_corners) + int(score.away_corners)
            if market.startswith("TOTAL_CORNERS_"):
                line = float(market.split("_")[-1])
                outcome = "won" if (total > line if "OVER" in market else total < line) else "lost"
                reason = f"Total corners {total} vs line {line}"
            else:
                adjusted = int(score.home_corners) + (1.0 if selection == "+1" else -1.0)
                if adjusted == int(score.away_corners):
                    return GradeResult("pushed", "Corner handicap line pushed", 0.0)
                outcome = "won" if adjusted > int(score.away_corners) else "lost"
                reason = f"Adjusted home corners {adjusted} vs away {score.away_corners}"
        elif market.startswith("TEAM_CORNERS_"):
            side = market.split("_")[-1]
            corners = score.home_corners if side == "HOME" else score.away_corners
            if corners is None:
                return GradeResult("void", "Team corner statistics are incomplete")
            line = float(market.split("_")[-2])
            outcome = "won" if (corners > line if selection == "OVER" else corners < line) else "lost"
            reason = f"{side} corners {corners} vs line {line}"
        else:
            if score.total_cards is None:
                return GradeResult("void", "Card statistics are incomplete")
            line = float(market.split("_")[-1])
            outcome = "won" if (score.total_cards > line if "OVER" in market else score.total_cards < line) else "lost"
            reason = f"Total cards {score.total_cards} vs line {line}"

    elif market.startswith("TOTAL_FOULS_") or market.startswith("FOULS_") or market.startswith("TEAM_FOULS_"):
        if score.home_fouls is None or score.away_fouls is None:
            return GradeResult("void", "Foul statistics are incomplete")
        if market.startswith("TEAM_FOULS_"):
            side, direction, line_text = market.split("_")[-3:]
            fouls = int(score.home_fouls) if side == "HOME" else int(score.away_fouls)
            line = float(line_text)
            outcome = "won" if (fouls > line if direction == "OVER" else fouls < line) else "lost"
            reason = f"{side} fouls {fouls} vs line {line}"
        else:
            fouls = int(score.home_fouls) + int(score.away_fouls)
            line = float(market.split("_")[-1])
            outcome = "won" if (fouls > line if "OVER" in market else fouls < line) else "lost"
            reason = f"Total fouls {fouls} vs line {line}"

    elif market.startswith("COMBO_"):
        conditions = combo_conditions(market)
        if conditions is None:
            return GradeResult("void", f"Unsupported combo market: {market}")
        won = all(condition_holds(code, h, a) for code in conditions)
        outcome = "won" if won else "lost"
        reason = f"Combo {' + '.join(conditions)} vs {h}-{a}"

    else:
        return GradeResult("void", f"Unsupported market: {market}")

    profit = 0.0
    if odds is not None and odds > 1.0:
        profit = (odds - 1.0) if outcome == "won" else (-1.0 if outcome == "lost" else 0.0)
    return GradeResult(outcome, reason, profit)


def grade_batch(
    predictions: list[dict[str, Any]],
    score: MatchScore,
) -> list[dict[str, Any]]:
    return [
        {
            "prediction_id": p.get("id"),
            "market": p["market"],
            "selection": p["selection"],
            **asdict(grade_prediction(p["market"], p["selection"], score, odds=p.get("odds_used"))),
        }
        for p in predictions
    ]
