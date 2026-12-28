from __future__ import annotations

import math
from dataclasses import dataclass

from packages.prediction_engine.models.dixon_coles import dixon_coles_tau, validate_dixon_coles_matrix
from packages.prediction_engine.validation.inputs import validate_lambda, validate_rho, validate_probability


@dataclass(frozen=True)
class ScoreMatrix:
    home_lambda: float
    away_lambda: float
    rho: float
    max_goals: int
    values: list[list[float]]
    home_marginal: list[float]
    away_marginal: list[float]
    total: float


def poisson_pmf(k: int, lam: float) -> float:
    lam = validate_lambda(lam)
    if k < 0:
        raise ValueError("k must be >= 0")
    return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))


def build_score_matrix(
    lambda_home: float,
    lambda_away: float,
    rho: float = 0.0,
    max_goals: int = 10,
) -> ScoreMatrix:
    lh = validate_lambda(lambda_home, "lambda_home")
    la = validate_lambda(lambda_away, "lambda_away")
    rho = validate_rho(rho, lh, la)
    if max_goals < 3 or max_goals > 20:
        raise ValueError("max_goals must be between 3 and 20")

    home_pmf = [poisson_pmf(i, lh) for i in range(max_goals + 1)]
    away_pmf = [poisson_pmf(j, la) for j in range(max_goals + 1)]
    raw = [[home_pmf[i] * away_pmf[j] * dixon_coles_tau(i, j, lh, la, rho)
            for j in range(max_goals + 1)] for i in range(max_goals + 1)]
    validate_dixon_coles_matrix(raw, rho)
    total = sum(sum(row) for row in raw)
    if total <= 0:
        raise ValueError("Score matrix total probability is zero")
    values = [[cell / total for cell in row] for row in raw]
    home_marginal = [sum(row) for row in values]
    away_marginal = [sum(values[i][j] for i in range(max_goals + 1)) for j in range(max_goals + 1)]
    return ScoreMatrix(lh, la, rho, max_goals, values, home_marginal, away_marginal, total)


def home_win(matrix: ScoreMatrix) -> float:
    return sum(
        matrix.values[i][j]
        for i in range(matrix.max_goals + 1)
        for j in range(0, i)
    )


def draw_probability(matrix: ScoreMatrix) -> float:
    return sum(matrix.values[i][i] for i in range(matrix.max_goals + 1))


def away_win(matrix: ScoreMatrix) -> float:
    return sum(matrix.values[i][j] for i in range(matrix.max_goals + 1) for j in range(i + 1, matrix.max_goals + 1))


def one_x_two(matrix: ScoreMatrix) -> dict[str, float]:
    return {"HOME": home_win(matrix), "DRAW": draw_probability(matrix), "AWAY": away_win(matrix)}


def total_goals_distribution(matrix: ScoreMatrix) -> dict[int, float]:
    dist: dict[int, float] = {}
    for i in range(matrix.max_goals + 1):
        for j in range(matrix.max_goals + 1):
            dist[i + j] = dist.get(i + j, 0.0) + matrix.values[i][j]
    return dist


def over_under_goals(matrix: ScoreMatrix, line: float) -> tuple[float, float]:
    dist = total_goals_distribution(matrix)
    over = sum(p for goals, p in dist.items() if goals > line)
    under = sum(p for goals, p in dist.items() if goals < line)
    return validate_probability(over), validate_probability(under)


def btts(matrix: ScoreMatrix) -> tuple[float, float]:
    yes = sum(cell for i in range(1, matrix.max_goals + 1) for j in range(1, matrix.max_goals + 1)
              for cell in [matrix.values[i][j]])
    return validate_probability(yes), validate_probability(1.0 - yes)


def team_goals_over_under(matrix: ScoreMatrix, side: str, line: float) -> tuple[float, float]:
    marginal = matrix.home_marginal if side == "HOME" else matrix.away_marginal
    over = sum(p for goals, p in enumerate(marginal) if goals > line)
    return validate_probability(over), validate_probability(1.0 - over)


def double_chance(matrix: ScoreMatrix, side: str) -> float:
    probs = one_x_two(matrix)
    if side == "HOME_DRAW":
        return validate_probability(probs["HOME"] + probs["DRAW"])
    if side == "HOME_AWAY":
        return validate_probability(probs["HOME"] + probs["AWAY"])
    if side == "DRAW_AWAY":
        return validate_probability(probs["DRAW"] + probs["AWAY"])
    raise ValueError(f"Unsupported double chance side: {side}")


def draw_no_bet(matrix: ScoreMatrix, side: str) -> tuple[float, float]:
    """Return (win, push) probabilities after excluding the draw."""
    probs = one_x_two(matrix)
    win = probs["HOME" if side == "HOME" else "AWAY"]
    push = probs["DRAW"]
    normalized = win / (1.0 - push) if push < 1.0 else 0.0
    return validate_probability(normalized), validate_probability(push)


def correct_score(matrix: ScoreMatrix, home_goals: int, away_goals: int) -> float:
    if 0 <= home_goals <= matrix.max_goals and 0 <= away_goals <= matrix.max_goals:
        return validate_probability(matrix.values[home_goals][away_goals])
    return 0.0
