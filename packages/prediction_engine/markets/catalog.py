from __future__ import annotations

from dataclasses import dataclass

from packages.prediction_engine.markets.combos import COMBO_CONDITIONS, COMBO_MARKETS


@dataclass(frozen=True)
class MarketSpec:
    market_id: str
    label: str
    category: str
    model_family: str
    required_data: tuple[str, ...]
    outcome_space: str


MARKET_CATALOG: dict[str, MarketSpec] = {}


def _register(spec: MarketSpec) -> None:
    MARKET_CATALOG[spec.market_id] = spec


for _selection, _label in (("HOME", "Home win"), ("DRAW", "Draw"), ("AWAY", "Away win")):
    _register(MarketSpec(f"1X2_{_selection}", f"1X2 - {_label}", "1X2", "poisson_dixon_coles", ("goals",), "home_draw_away"))

for _selection, _label in (
    ("HOME_DRAW", "Home or draw"), ("HOME_AWAY", "Home or away"), ("DRAW_AWAY", "Draw or away")
):
    _register(MarketSpec(f"DOUBLE_CHANCE_{_selection}", f"Double chance - {_label}", "Double chance", "poisson_dixon_coles", ("goals",), "binary"))

for _selection in ("HOME", "AWAY"):
    _register(MarketSpec(f"DNB_{_selection}", f"Draw no bet - {_selection}", "Draw no bet", "poisson_dixon_coles", ("goals",), "binary_push"))

for _line in ("0.5", "1.5", "2.5", "3.5"):
    _register(MarketSpec(f"OVER_{_line}", f"Over {_line} goals", "Over/under goals", "poisson_dixon_coles", ("goals",), "binary"))
    _register(MarketSpec(f"UNDER_{_line}", f"Under {_line} goals", "Over/under goals", "poisson_dixon_coles", ("goals",), "binary"))

for _selection in ("YES", "NO"):
    _register(MarketSpec(f"BTTS_{_selection}", f"Both teams to score - {_selection}", "BTTS", "poisson_dixon_coles", ("goals",), "binary"))

for _side in ("HOME", "AWAY"):
    for _line in ("0.5", "1.5"):
        _register(MarketSpec(f"{_side}_GOALS_OVER_{_line}", f"{_side.title()} over {_line} goals", "Team goals", "poisson_dixon_coles", ("goals",), "binary"))
    _register(MarketSpec(f"{_side}_GOALS_UNDER_1.5", f"{_side.title()} under 1.5 goals", "Team goals", "poisson_dixon_coles", ("goals",), "binary"))
    _register(MarketSpec(f"CLEAN_SHEET_{_side}", f"{_side.title()} clean sheet", "Clean sheet", "poisson_dixon_coles", ("goals",), "binary"))
    _register(MarketSpec(f"TEAM_TO_SCORE_{_side}", f"{_side.title()} to score", "Team to score", "poisson_dixon_coles", ("goals",), "binary"))
    _register(MarketSpec(f"WIN_EITHER_HALF_{_side}", f"{_side.title()} to win either half", "Win either half", "two_half_joint", ("goals", "first_half_share"), "binary"))
    for _line in ("3.5",):
        _register(MarketSpec(f"TEAM_CORNERS_OVER_{_line}_{_side}", f"{_side.title()} over {_line} team corners", "Team corners", "negative_binomial", ("corners",), "binary"))
        _register(MarketSpec(f"TEAM_CORNERS_UNDER_{_line}_{_side}", f"{_side.title()} under {_line} team corners", "Team corners", "negative_binomial", ("corners",), "binary"))

for _line in ("0.5", "1.5"):
    _register(MarketSpec(f"FIRST_HALF_OVER_{_line}", f"First half over {_line} goals", "First-half goals", "poisson_dixon_coles", ("goals", "first_half_share"), "binary"))
    _register(MarketSpec(f"FIRST_HALF_UNDER_{_line}", f"First half under {_line} goals", "First-half goals", "poisson_dixon_coles", ("goals", "first_half_share"), "binary"))

for _selection in ("HOME", "DRAW", "AWAY"):
    _register(MarketSpec(f"HT_{_selection}", f"Half-time result - {_selection}", "Half-time result", "poisson_dixon_coles", ("goals", "first_half_share"), "home_draw_away"))

for _ht in ("HOME", "DRAW", "AWAY"):
    for _ft in ("HOME", "DRAW", "AWAY"):
        _register(MarketSpec(f"HTFT_{_ht}_{_ft}", f"HT/FT - {_ht}/{_ft}", "Half-time/full-time", "two_half_joint", ("goals", "first_half_share"), "binary"))

for _home_goals in range(5):
    for _away_goals in range(5):
        _register(MarketSpec(f"CORRECT_SCORE_{_home_goals}_{_away_goals}", f"Correct score {_home_goals}-{_away_goals}", "Correct score", "poisson_dixon_coles", ("goals",), "binary"))

for _line in ("8.5", "9.5"):
    _register(MarketSpec(f"TOTAL_CORNERS_OVER_{_line}", f"Over {_line} corners", "Total corners", "negative_binomial", ("corners",), "binary"))
    _register(MarketSpec(f"TOTAL_CORNERS_UNDER_{_line}", f"Under {_line} corners", "Total corners", "negative_binomial", ("corners",), "binary"))

_register(MarketSpec("CORNER_HANDICAP_HOME_MINUS_1", "Corner handicap -1 home", "Corner handicap", "negative_binomial", ("corners",), "binary_push"))
_register(MarketSpec("CORNER_HANDICAP_HOME_PLUS_1", "Corner handicap +1 home", "Corner handicap", "negative_binomial", ("corners",), "binary_push"))

for _line in ("3.5", "4.5"):
    _register(MarketSpec(f"CARDS_OVER_{_line}", f"Over {_line} cards", "Cards", "negative_binomial", ("cards",), "binary"))
    _register(MarketSpec(f"CARDS_UNDER_{_line}", f"Under {_line} cards", "Cards", "negative_binomial", ("cards",), "binary"))


for _combo_id, _conditions in COMBO_MARKETS.items():
    _label = " + ".join(COMBO_CONDITIONS[c] for c in _conditions)
    _register(MarketSpec(_combo_id, f"Combo - {_label}", "Combo", "poisson_dixon_coles_joint", ("goals",), "binary"))


def get_market_spec(market_id: str) -> MarketSpec | None:
    return MARKET_CATALOG.get(market_id)


def market_category(market_id: str) -> str:
    spec = MARKET_CATALOG.get(market_id)
    return spec.category if spec else "Unknown"


def list_market_specs() -> list[MarketSpec]:
    return list(MARKET_CATALOG.values())
