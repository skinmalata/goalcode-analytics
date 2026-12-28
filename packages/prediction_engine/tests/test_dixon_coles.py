import pytest

from packages.prediction_engine.models.dixon_coles import dixon_coles_tau
from packages.prediction_engine.models.poisson import build_score_matrix, poisson_pmf
from packages.prediction_engine.validation.inputs import ValidationError


def test_dixon_coles_known_cases():
    lh, la, rho = 1.3, 1.1, -0.13
    assert dixon_coles_tau(0, 0, lh, la, rho) == pytest.approx(1 - lh * la * rho)
    assert dixon_coles_tau(0, 1, lh, la, rho) == pytest.approx(1 + lh * rho)
    assert dixon_coles_tau(1, 0, lh, la, rho) == pytest.approx(1 + la * rho)
    assert dixon_coles_tau(1, 1, lh, la, rho) == pytest.approx(1 - rho)
    assert dixon_coles_tau(2, 2, lh, la, rho) == 1.0
    assert dixon_coles_tau(0, 3, lh, la, rho) == 1.0


def test_rho_zero_equals_independent_poisson():
    matrix = build_score_matrix(1.4, 1.2, rho=0.0)
    assert matrix.values[2][1] == pytest.approx(poisson_pmf(2, 1.4) * poisson_pmf(1, 1.2), abs=1e-6)
    assert matrix.total == pytest.approx(1.0, abs=1e-5)


def test_negative_rho_increases_zero_zero_and_one_one():
    base = build_score_matrix(1.4, 1.2, rho=0.0)
    corr = build_score_matrix(1.4, 1.2, rho=-0.13)
    assert corr.values[0][0] > base.values[0][0]
    assert corr.values[1][1] > base.values[1][1]
    assert sum(sum(row) for row in corr.values) == pytest.approx(1.0, abs=1e-9)


def test_invalid_rho_rejected():
    with pytest.raises(ValidationError):
        dixon_coles_tau(0, 0, 2.0, 2.0, -0.8)
