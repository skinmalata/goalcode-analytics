from __future__ import annotations

from packages.prediction_engine.validation.inputs import validate_lambda, validate_rho


def dixon_coles_tau(
    home_goals: int,
    away_goals: int,
    lambda_home: float,
    lambda_away: float,
    rho: float,
) -> float:
    """Dixon-Coles (1997) low-score dependence correction factor tau(x, y).

    tau(0,0) = 1 - lh*la*rho
    tau(0,1) = 1 + lh*rho
    tau(1,0) = 1 + la*rho
    tau(1,1) = 1 - rho
    tau(x,y) = 1 otherwise.
    """
    lh = validate_lambda(lambda_home, "lambda_home")
    la = validate_lambda(lambda_away, "lambda_away")
    rho = validate_rho(rho, lh, la)
    if home_goals == 0 and away_goals == 0:
        return 1.0 - lh * la * rho
    if home_goals == 0 and away_goals == 1:
        return 1.0 + lh * rho
    if home_goals == 1 and away_goals == 0:
        return 1.0 + la * rho
    if home_goals == 1 and away_goals == 1:
        return 1.0 - rho
    return 1.0


def validate_dixon_coles_matrix(matrix: list[list[float]], rho: float) -> None:
    if rho != 0 and any(cell < 0 for row in matrix for cell in row):
        raise ValueError("Dixon-Coles correction produced negative probabilities; reduce |rho|")
