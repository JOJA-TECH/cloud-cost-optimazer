"""Tests para forecasting.transforms (módulo puro, sin dependencias externas)."""

import numpy as np
import pandas as pd
import pytest

from forecasting.models import ModelSpec
from forecasting.transforms import DifferencedPredictor


class _FakeModel:
    """Modelo falso que aprende la media de y y la predice."""

    def __init__(self, value: float):
        self.value = float(value)

    def predict(self, X):
        return np.full(len(X), self.value)


def _fit_predict(X_train, y_train, X_pred):
    model = _FakeModel(float(np.mean(y_train.to_numpy(dtype=float))))
    return model.predict(X_pred)


# ---------------------------------------------------------------------------
# DifferencedPredictor
# ---------------------------------------------------------------------------
def test_differenced_predictor_fit_and_predict_reintegrates_level():
    # X tiene la columna "level" en la posición 0
    X = pd.DataFrame({"level": [10.0, 20.0, 30.0, 40.0, 50.0]})
    # y = level + delta, donde delta es constante +5
    y = pd.Series([15.0, 25.0, 35.0, 45.0, 55.0])

    spec = ModelSpec(family="linear_regression", params={})
    predictor = DifferencedPredictor(spec=spec, level_index=0)
    predictor.fit(X, y)

    # En predicción, el modelo falso devuelve la media del delta entrenado (5.0)
    # y se reintegra: delta_hat + level
    X_pred = pd.DataFrame({"level": [100.0, 200.0]})
    result = predictor.predict(X_pred)
    np.testing.assert_allclose(result, [105.0, 205.0])


def test_differenced_predictor_half_delta():
    X = pd.DataFrame({"level": [10.0, 20.0, 30.0]})
    y = pd.Series([12.0, 22.0, 32.0])  # delta = +2

    spec = ModelSpec(family="linear_regression", params={})
    predictor = DifferencedPredictor(spec=spec, level_index=0)
    predictor.fit(X, y)

    X_pred = pd.DataFrame({"level": [50.0]})
    result = predictor.predict(X_pred)
    np.testing.assert_allclose(result, [52.0])


def test_differenced_predictor_predict_before_fit_raises():
    X = pd.DataFrame({"level": [1.0, 2.0]})
    y = pd.Series([2.0, 3.0])
    predictor = DifferencedPredictor(
        spec=ModelSpec(family="linear_regression", params={}), level_index=0
    )
    with pytest.raises(AttributeError):
        predictor.predict(X)
