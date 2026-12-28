from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

import numpy as np
from scipy.optimize import minimize
from sklearn.isotonic import IsotonicRegression

from packages.prediction_engine.calibration.metrics import (
    brier_score,
    expected_calibration_error,
    log_loss,
    reliability_curve,
)


def _logit(p: np.ndarray, eps: float = 1e-6) -> np.ndarray:
    p = np.clip(p, eps, 1.0 - eps)
    return np.log(p / (1.0 - p))


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30.0, 30.0)))


@dataclass(frozen=True)
class CalibrationResult:
    method: str
    parameters: dict[str, float] | None
    holdout_brier: float
    holdout_log_loss: float
    holdout_ece: float
    holdout_accuracy: float
    reliability: list[dict[str, float]]
    train_size: int
    holdout_size: int
    calibrated_holdout: list[float] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "method": self.method,
            "parameters": self.parameters,
            "holdout_brier": self.holdout_brier,
            "holdout_log_loss": self.holdout_log_loss,
            "holdout_ece": self.holdout_ece,
            "holdout_accuracy": self.holdout_accuracy,
            "reliability": self.reliability,
            "train_size": self.train_size,
            "holdout_size": self.holdout_size,
        }


def fit_platt(
    probabilities: Sequence[float],
    outcomes: Sequence[bool],
    *,
    holdout_fraction: float = 0.3,
) -> CalibrationResult:
    """Fit Platt scaling on an ordered training slice and evaluate on an untouched holdout.

    Inputs must be chronologically ordered (oldest first). Calibration never uses the
    holdout data for fitting.
    """
    if len(probabilities) != len(outcomes) or len(probabilities) < 20:
        raise ValueError("At least 20 paired observations are required for calibration")
    if not 0.1 <= holdout_fraction <= 0.5:
        raise ValueError("holdout_fraction must be between 0.1 and 0.5")

    p = np.asarray(probabilities, dtype=float)
    y = np.asarray(outcomes, dtype=float)
    split = int(len(p) * (1.0 - holdout_fraction))
    x_train, y_train = _logit(p[:split]), y[:split]
    x_holdout, y_holdout = p[split:], y[split:]

    def loss(params: np.ndarray) -> float:
        preds = _sigmoid(params[0] * x_train + params[1])
        preds = np.clip(preds, 1e-12, 1.0 - 1e-12)
        return float(-np.mean(y_train * np.log(preds) + (1.0 - y_train) * np.log(1.0 - preds)))

    optim = minimize(loss, x0=np.array([1.0, 0.0]), method="BFGS")
    a, b = (float(optim.x[0]), float(optim.x[1])) if optim.success else (1.0, 0.0)
    calibrated = _sigmoid(a * _logit(x_holdout) + b).tolist()
    y_bool = y_holdout.astype(bool).tolist()
    return CalibrationResult(
        method="platt_scaling",
        parameters={"a": a, "b": b},
        holdout_brier=brier_score(calibrated, y_bool),
        holdout_log_loss=log_loss(calibrated, y_bool),
        holdout_ece=expected_calibration_error(calibrated, y_bool),
        holdout_accuracy=float(np.mean((np.asarray(calibrated) >= 0.5) == y_holdout)),
        reliability=reliability_curve(calibrated, y_bool),
        train_size=split,
        holdout_size=len(y_holdout),
        calibrated_holdout=calibrated,
    )


def fit_isotonic(
    probabilities: Sequence[float],
    outcomes: Sequence[bool],
    *,
    holdout_fraction: float = 0.3,
) -> CalibrationResult:
    if len(probabilities) != len(outcomes) or len(probabilities) < 20:
        raise ValueError("At least 20 paired observations are required for calibration")
    split = int(len(probabilities) * (1.0 - holdout_fraction))
    model = IsotonicRegression(out_of_bounds="clip", y_min=0.001, y_max=0.999)
    model.fit(np.asarray(probabilities[:split], dtype=float), np.asarray(outcomes[:split], dtype=float))
    holdout_p = np.asarray(probabilities[split:], dtype=float)
    calibrated = model.predict(holdout_p).tolist()
    y_bool = np.asarray(outcomes[split:], dtype=bool).tolist()
    return CalibrationResult(
        method="isotonic_regression",
        parameters=None,
        holdout_brier=brier_score(calibrated, y_bool),
        holdout_log_loss=log_loss(calibrated, y_bool),
        holdout_ece=expected_calibration_error(calibrated, y_bool),
        holdout_accuracy=float(np.mean((np.asarray(calibrated) >= 0.5) == np.asarray(outcomes[split:]))),
        reliability=reliability_curve(calibrated, y_bool),
        train_size=split,
        holdout_size=len(y_bool),
        calibrated_holdout=calibrated,
    )


def apply_platt(probability: float, parameters: dict[str, float]) -> float:
    a = parameters.get("a", 1.0)
    b = parameters.get("b", 0.0)
    return float(_sigmoid(np.array([a * _logit(np.array([probability]))[0] + b]))[0])
