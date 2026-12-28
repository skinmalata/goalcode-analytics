from pydantic import BaseModel, Field


class StrategyRunRequest(BaseModel):
    refresh: bool = False


class GuardPatch(BaseModel):
    is_active: bool | None = None
    max_picks_per_day: int | None = Field(default=None, ge=1, le=25)
    max_picks_per_fixture: int | None = Field(default=None, ge=1, le=3)
    target_odds_min: float | None = Field(default=None, ge=1.5, le=8.0)
    target_odds_max: float | None = Field(default=None, ge=2.0, le=12.0)
    max_p_value: float | None = Field(default=None, ge=0.001, le=0.2)
    min_wilson_lower: float | None = Field(default=None, ge=0.05, le=0.6)
    min_qualified_matches: int | None = Field(default=None, ge=1, le=25)
    max_rolling_drawdown: float | None = Field(default=None, ge=0.01, le=0.5)
