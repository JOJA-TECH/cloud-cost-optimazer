"""Model specifications and artifacts for the walk-forward training CLI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


@dataclass
class ModelSpec:
    """Specification of a model family and its hyperparameters."""

    family: str = "random_forest"
    params: dict[str, Any] = field(default_factory=dict)
    configuration: str = ""

    @property
    def name(self) -> str:
        return self.configuration or self.family


def build_matrix(frame: pd.DataFrame, columns: list[str], target: str):
    if target in columns:
        raise ValueError("the target cannot be an input feature")
    return frame.loc[:, columns].astype(float), frame[target].astype(float)


def model_metadata(
    spec: ModelSpec, columns: list[str], *, extra: dict[str, Any], **metrics
):
    return {
        "model_name": spec.name,
        "model_version": "1.0.0",
        "model_kind": spec.family,
        "hyperparameters": spec.params,
        "feature_list": columns,
        **metrics,
        **extra,
    }


def fit_model(spec: ModelSpec, X: pd.DataFrame, y: pd.Series) -> BaseEstimator:
    """Fit a scikit-learn pipeline according to ``spec``."""
    model = build_estimator(spec)
    model.fit(X, y)
    return model


def build_estimator(spec: ModelSpec) -> BaseEstimator:
    """Build (but do not fit) a scikit-learn pipeline according to ``spec``."""
    params = spec.params.copy()
    seed = params.pop("random_state", 42)
    if spec.family in ("linear", "linear_regression"):
        regressor = LinearRegression(**spec.params)
    elif spec.family == "ridge":
        regressor = Ridge(**spec.params)
    elif spec.family == "gradient_boosting":
        regressor = GradientBoostingRegressor(random_state=seed, **params)
    elif spec.family == "random_forest":
        defaults = {"max_depth": 4, "min_samples_leaf": 4, "n_estimators": 300}
        regressor = RandomForestRegressor(random_state=seed, **(defaults | params))
    else:
        raise ValueError(f"unknown model family: {spec.family}")
    return Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("regressor", regressor),
        ]
    )


def predict_model(model: BaseEstimator, X: pd.DataFrame) -> np.ndarray:
    """Predict with a fitted model."""
    return np.asarray(model.predict(X)).reshape(-1)


def default_catalogue(seed: int = 42) -> list[ModelSpec]:
    """Catálogo por defecto de modelos candidatos para entrenamiento."""
    specs = [
        ModelSpec(family="linear", params={}),
        ModelSpec(
            family="random_forest",
            params={
                "max_depth": 3,
                "min_samples_leaf": 4,
                "n_estimators": 100,
                "random_state": seed,
            },
        ),
        ModelSpec(
            family="random_forest",
            params={
                "max_depth": 4,
                "min_samples_leaf": 4,
                "n_estimators": 300,
                "random_state": seed,
            },
        ),
    ]
    return specs
