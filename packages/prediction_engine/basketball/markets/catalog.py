from __future__ import annotations

from dataclasses import dataclass, field

from packages.prediction_engine.markets.combos import COMBO_CONDITIONS, COMBO_MARKETS


@dataclass(frozen=True)
class BasketballMarketSpec:
    market_id: str
    label: str
    category: str
    model_family: str
    required_data: tuple[str, ...]


BASKETBALL_COMBO_CONDITIONS: dict[str, str] = {
    "BK_HOME_WIN": "Home win",
    "BK_AWAY_WIN": "Away win",
    "BK_TOTAL_OVER": "Over total points",
    "BK_TOTAL_UNDER": "Under total points",
    "BK_HOME_PTS_OVER": "Home team points over",
    "BK_AWAY_PTS_OVER": "Away team points over",
}

BASKETBALL_COMBO_MARKETS: dict[str, tuple[str, ...]] = {
    "BK_COMBO_HOME_ML_TOTAL_OVER_215_5": ("BK_HOME_WIN", "BK_TOTAL_OVER"),
    "BK_COMBO_AWAY_ML_TOTAL_OVER_215_5": ("BK_AWAY_WIN", "BK_TOTAL_OVER"),
    "BK_COMBO_HOME_ML_HOME_PTS_OVER_110_5": ("BK_HOME_WIN", "BK_HOME_PTS_OVER"),
    "BK_COMBO_AWAY_ML_AWAY_PTS_OVER_110_5": ("BK_AWAY_WIN", "BK_AWAY_PTS_OVER"),
}

BASKETBALL_CATALOG: dict[str, BasketballMarketSpec] = {}


def _register(spec: BasketballMarketSpec) -> None:
    BASKETBALL_CATALOG[spec.market_id] = spec


for _side in ("HOME", "AWAY"):
    _register(BasketballMarketSpec(f"BK_ML_{_side}", f"Basketball moneyline - {_side.title()}",
                                   "Basketball moneyline", "basketball_points", ("points",)))
    for _line in ("-4.5", "-2.5", "+2.5", "+4.5"):
        _register(BasketballMarketSpec(f"BK_SPREAD_{_side}_{_line}", f"Basketball spread {_side} {_line}",
                                       "Basketball spread", "basketball_points", ("points",)))
    for _line in ("100.5", "105.5", "110.5", "115.5"):
        _register(BasketballMarketSpec(f"BK_TEAM_PTS_{_side}_OVER_{_line}", f"{_side.title()} over {_line} points",
                                       "Basketball team points", "basketball_points", ("points",)))
        _register(BasketballMarketSpec(f"BK_TEAM_PTS_{_side}_UNDER_{_line}", f"{_side.title()} under {_line} points",
                                       "Basketball team points", "basketball_points", ("points",)))

for _line in ("205.5", "215.5", "225.5", "235.5"):
    _register(BasketballMarketSpec(f"BK_TOTAL_OVER_{_line}", f"Basketball over {_line} points",
                                   "Basketball total points", "basketball_points", ("points",)))
    _register(BasketballMarketSpec(f"BK_TOTAL_UNDER_{_line}", f"Basketball under {_line} points",
                                   "Basketball total points", "basketball_points", ("points",)))

for _combo_id, _conditions in BASKETBALL_COMBO_MARKETS.items():
    _label = " + ".join(BASKETBALL_COMBO_CONDITIONS[c] for c in _conditions)
    _register(BasketballMarketSpec(_combo_id, f"Basketball combo - {_label}",
                                   "Basketball combo", "basketball_points_joint", ("points",)))
