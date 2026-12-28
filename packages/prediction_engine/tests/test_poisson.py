import pytest

from packages.prediction_engine.models.poisson import (
    away_win,
    btts,
    build_score_matrix,
    correct_score,
    double_chance,
    draw_no_bet,
    draw_probability,
    home_win,
    one_x_two,
    over_under_goals,
    poisson_pmf,
    team_goals_over_under,
    total_goals_distribution,
)
from packages.prediction_engine.validation.inputs import ValidationError


@pytest.mark.parametrize("lh,la,rho", [(1.2, 1.0, 0.0), (1.8, 0.9, -0.13), (0.4, 2.4, -0.05)])
def test_score_matrix_sums_to_one(lh, la, rho):
    matrix = build_score_matrix(lh, la, rho)
    assert sum(sum(row) for row in matrix.values) == pytest.approx(1.0, abs=1e-9)
    assert sum(matrix.home_marginal) == pytest.approx(1.0, abs=1e-9)
    assert sum(matrix.away_marginal) == pytest.approx(1.0, abs=1e-9)
    assert all(cell >= 0 for row in matrix.values for cell in row)


def test_poisson_pmf_matches_known_value():
    assert poisson_pmf(0, 1.5) == pytest.approx(0.2231301601, abs=1e-9)
    assert poisson_pmf(3, 1.5) == pytest.approx(0.1255107151, abs=1e-9)


def test_one_x_two_sums_to_one_and_matches_components():
    matrix = build_score_matrix(1.6, 1.1, -0.13)
    probs = one_x_two(matrix)
    assert sum(probs.values()) == pytest.approx(1.0, abs=1e-9)
    assert home_win(matrix) == pytest.approx(probs["HOME"])
    assert draw_probability(matrix) == pytest.approx(probs["DRAW"])
    assert away_win(matrix) == pytest.approx(probs["AWAY"])


def test_over_under_consistency():
    matrix = build_score_matrix(1.5, 1.2, -0.1)
    for line in (0.5, 1.5, 2.5, 3.5):
        over, under = over_under_goals(matrix, line)
        assert 0 <= over <= 1 and 0 <= under <= 1
        assert over + under == pytest.approx(1.0, abs=1e-9)
        assert sum(v for k, v in total_goals_distribution(matrix).items() if k > line) == pytest.approx(over)


def test_btts_consistency():
    matrix = build_score_matrix(1.4, 1.3, -0.13)
    yes, no = btts(matrix)
    assert 0 <= yes <= 1
    assert yes + no == pytest.approx(1.0, abs=1e-9)
    assert yes == pytest.approx(1.0 - matrix.home_marginal[0] - matrix.away_marginal[0] + correct_score(matrix, 0, 0), abs=1e-9)


def test_double_chance_identity():
    matrix = build_score_matrix(1.7, 1.0, -0.13)
    probs = one_x_two(matrix)
    assert double_chance(matrix, "HOME_DRAW") == pytest.approx(probs["HOME"] + probs["DRAW"])
    assert double_chance(matrix, "HOME_AWAY") == pytest.approx(probs["HOME"] + probs["AWAY"])
    assert double_chance(matrix, "DRAW_AWAY") == pytest.approx(probs["DRAW"] + probs["AWAY"])


def test_draw_no_bet_normalisation():
    matrix = build_score_matrix(1.2, 1.2, -0.13)
    win, push = draw_no_bet(matrix, "HOME")
    assert win + push > 0
    assert win == pytest.approx(one_x_two(matrix)["HOME"] / (1 - push))
    assert 0 <= win <= 1


def test_team_goals_over_under():
    matrix = build_score_matrix(1.8, 0.7, -0.13)
    over, under = team_goals_over_under(matrix, "HOME", 1.5)
    assert over + under == pytest.approx(1.0, abs=1e-9)
    assert over == pytest.approx(1 - sum(matrix.home_marginal[:2]))


@pytest.mark.parametrize("bad_lambda", [-1, 0, float("nan"), float("inf"), 25])
def test_invalid_lambda_rejected(bad_lambda):
    with pytest.raises(ValidationError):
        build_score_matrix(bad_lambda, 1.0)
