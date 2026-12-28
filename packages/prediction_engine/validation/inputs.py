from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable


class ValidationError(ValueError):
    """Raised when statistical model inputs are invalid."""


@dataclass(frozen=True)
class ExpectedGoalsInput:
    home_attack: float
    home_defense: float
    away_attack: float
    away_defense: float
    competition_goal_baseline: float
    home_advantage: float = 1.0
    opponent_strength_home: float = 1.0
    opponent_strength_away: float = 1.0


def validate_non_negative(value: float, name: str, *, allow_zero: bool = True) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise ValidationError(f"{name} must be a finite number")
    if allow_zero:
        if value < 0:
            raise ValidationError(f"{name} must be >= 0")
    elif value <= 0:
        raise ValidationError(f"{name} must be > 0")
    return float(value)


def validate_probability(value: float, name: str = "probability") -> float:
    value = validate_non_negative(value, name)
    if value > 1:
        raise ValidationError(f"{name} must be <= 1")
    return value


def validate_lambda(value: float, name: str = "lambda") -> float:
    value = validate_non_negative(value, name, allow_zero=False)
    if value > 20:
        raise ValidationError(f"{name} must be <= 20")
    return value


def validate_rho(rho: float, lambda_home: float, lambda_away: float) -> float:
    if not isinstance(rho, (int, float)) or isinstance(rho, bool) or not math.isfinite(rho):
        raise ValidationError("rho must be a finite number")
    lower = -min(1.0 / max(lambda_home, 1e-9), 1.0 / max(lambda_away, 1e-9))
    upper = 1.0 / max(1.0, max(lambda_home, lambda_away))
    if not (lower <= rho <= upper):
        raise ValidationError(f"rho must be within [{lower:.4f}, {upper:.4f}] for the given expected goals")
    return float(rho)


def validate_expected_goals_input(data: ExpectedGoalsInput) -> ExpectedGoalsInput:
    for field in (
        "home_attack", "home_defense", "away_attack", "away_defense",
        "competition_goal_baseline", "home_advantage",
        "opponent_strength_home", "opponent_strength_away",
    ):
        value = getattr(data, field)
        validate_non_negative(value, field, allow_zero=field not in {
            "home_attack", "away_attack", "competition_goal_baseline", "home_advantage"
        })
    if data.competition_goal_baseline <= 0:
        raise ValidationError("competition_goal_baseline must be > 0")
    if data.home_attack <= 0 or data.away_attack <= 0 or data.home_advantage <= 0:
        raise ValidationError("attacking strength, baseline and home advantage must be > 0")
    if data.home_defense <= 0 or data.away_defense <= 0:
        raise ValidationError("defensive strength must be > 0")
    if data.opponent_strength_home <= 0 or data.opponent_strength_away <= 0:
        raise ValidationError("opponent strength multipliers must be > 0")
    return data


def validate_data_completeness(required: Iterable[str], available: Iterable[str]) -> list[str]:
    present = set(available)
    return sorted(item for item in required if item not in present)
