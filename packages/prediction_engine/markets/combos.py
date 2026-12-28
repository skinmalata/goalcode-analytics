from __future__ import annotations

from packages.prediction_engine.models.poisson import ScoreMatrix

COMBO_CONDITIONS: dict[str, str] = {
    "TTS_HOME": "Home to score",
    "TTS_AWAY": "Away to score",
    "BTTS_YES": "Both teams to score",
    "OVER_1.5": "Over 1.5 goals",
    "OVER_2.5": "Over 2.5 goals",
    "OVER_3.5": "Over 3.5 goals",
    "UNDER_3.5": "Under 3.5 goals",
    "HOME_WIN": "Home win",
    "AWAY_WIN": "Away win",
    "HOME_DRAW": "Home or draw",
    "AWAY_DRAW": "Away or draw",
}

COMBO_MARKETS: dict[str, tuple[str, ...]] = {
    "COMBO_TTS_HOME_OV2": ("TTS_HOME", "OVER_2.5"),
    "COMBO_TTS_AWAY_OV2": ("TTS_AWAY", "OVER_2.5"),
    "COMBO_BTTS_OV2": ("BTTS_YES", "OVER_2.5"),
    "COMBO_TTS_HOME_WIN": ("TTS_HOME", "HOME_WIN"),
    "COMBO_TTS_AWAY_WIN": ("TTS_AWAY", "AWAY_WIN"),
    "COMBO_TTS_HOME_DRAW": ("TTS_HOME", "HOME_DRAW"),
    "COMBO_TTS_AWAY_DRAW": ("TTS_AWAY", "AWAY_DRAW"),
    "COMBO_BTTS_OV3": ("BTTS_YES", "OVER_3.5"),
    "COMBO_TTS_HOME_AWAY_OV2": ("TTS_HOME", "TTS_AWAY", "OVER_2.5"),
    "COMBO_HOME_WIN_OV2": ("HOME_WIN", "OVER_2.5"),
    "COMBO_AWAY_WIN_OV2": ("AWAY_WIN", "OVER_2.5"),
    "COMBO_HOME_WIN_BTTS": ("HOME_WIN", "BTTS_YES"),
    "COMBO_AWAY_WIN_BTTS": ("AWAY_WIN", "BTTS_YES"),
}


def condition_holds(code: str, home_goals: int, away_goals: int) -> bool:
    if code == "TTS_HOME":
        return home_goals > 0
    if code == "TTS_AWAY":
        return away_goals > 0
    if code == "BTTS_YES":
        return home_goals > 0 and away_goals > 0
    if code.startswith("OVER_"):
        return (home_goals + away_goals) > float(code.split("_")[-1])
    if code.startswith("UNDER_"):
        return (home_goals + away_goals) < float(code.split("_")[-1])
    if code == "HOME_WIN":
        return home_goals > away_goals
    if code == "AWAY_WIN":
        return away_goals > home_goals
    if code == "HOME_DRAW":
        return home_goals >= away_goals
    if code == "AWAY_DRAW":
        return away_goals >= home_goals
    raise ValueError(f"Unknown combo condition: {code}")


def combo_conditions(market: str) -> tuple[str, ...] | None:
    return COMBO_MARKETS.get(market)


def combo_probability(matrix: ScoreMatrix, market: str) -> float | None:
    conditions = COMBO_MARKETS.get(market)
    if conditions is None:
        return None
    total = 0.0
    for home_goals, row in enumerate(matrix.values):
        for away_goals, weight in enumerate(row):
            if weight <= 0:
                continue
            if all(condition_holds(code, home_goals, away_goals) for code in conditions):
                total += weight
    return total


def combo_selection(market: str) -> str:
    return "YES"
