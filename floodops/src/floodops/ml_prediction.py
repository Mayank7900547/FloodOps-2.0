"""
ML Prediction Engine.

Trains two scikit-learn regressors from simulator-generated scenarios:
  - flood severity (normalized 0-1, derived from water level)
  - emergency demand score (people needing assistance, with injected noise
    so the target isn't perfectly recoverable from the input features alone
    -- it is meant to behave like a genuinely noisy real-world signal)

This is deliberately framed as "trained on simulator-generated scenarios",
not "trained on real BMC incident data" -- there is no public dataset of
that kind to train on, and claiming otherwise would be dishonest. The
model still does real work: it generalizes the simulator's physics to
rainfall / blockage combinations it was never directly run on, which is
what lets the dashboard do instant "what-if" predictions without re-running
the simulator every time.
"""

from __future__ import annotations
import numpy as np
import pandas as pd
from pathlib import Path
from dataclasses import dataclass

from sklearn.ensemble import GradientBoostingRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.preprocessing import OneHotEncoder
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
import joblib

from . import geography as geo
from . import simulator as sim

RNG_SEED = 42
MODEL_DIR = Path(__file__).resolve().parents[2] / "models"
MODEL_DIR.mkdir(parents=True, exist_ok=True)

FEATURE_COLUMNS_NUM = [
    "rainfall_mm_hr", "blockage", "capacity_l_s", "elevation_m",
    "population_density", "has_secondary",
]
FEATURE_COLUMNS_CAT = ["zone", "intervention"]
ALL_FEATURES = FEATURE_COLUMNS_NUM + FEATURE_COLUMNS_CAT


def generate_training_data(n_samples_per_zone: int = 500, seed: int = RNG_SEED) -> pd.DataFrame:
    """Sweep rainfall, intervention, and blockage jitter through the simulator
    to build a labeled dataset. The simulator IS the ground truth here --
    this is a physics-informed synthetic dataset, documented as such."""
    rng = np.random.default_rng(seed)
    rows = []
    for zone, cparams in geo.CATCHMENTS.items():
        seg = geo.DRAIN_SEGMENTS[zone]
        for _ in range(n_samples_per_zone):
            rainfall = float(rng.uniform(10, 140))          # mm/hr
            intervention = rng.choice(sim.INTERVENTIONS)
            blockage_jitter = float(np.clip(
                seg["blockage"] + rng.normal(0, 0.08), 0.0, 0.85
            ))

            # run the simulator with the jittered blockage by temporarily
            # patching the segment (keeps simulator.py side-effect free
            # otherwise -- we restore it right after)
            original_blockage = geo.DRAIN_SEGMENTS[zone]["blockage"]
            geo.DRAIN_SEGMENTS[zone]["blockage"] = blockage_jitter
            try:
                result = sim.run_scenario(zone, intervention, rainfall)
            finally:
                geo.DRAIN_SEGMENTS[zone]["blockage"] = original_blockage

            severity = min(1.0, result.water_level_m / sim.MAX_WATER_LEVEL_M)

            # emergency demand: scales with severity and population density,
            # plus real-world-style noise (reporting variance, time-of-day,
            # etc.) so it is not perfectly recoverable from severity alone.
            base_demand = 100 * severity ** 1.3 * (0.4 + cparams["population_density"])
            demand = max(0.0, base_demand + rng.normal(0, 6.0))

            rows.append(dict(
                zone=zone,
                intervention=intervention,
                rainfall_mm_hr=rainfall,
                blockage=blockage_jitter,
                capacity_l_s=seg["capacity_l_s"],
                elevation_m=cparams["elevation_m"],
                population_density=cparams["population_density"],
                has_secondary=int(seg["has_secondary"]),
                water_level_m=result.water_level_m,
                flood_severity=severity,
                emergency_demand=demand,
            ))
    return pd.DataFrame(rows)


def _build_pipeline(target_estimator) -> Pipeline:
    pre = ColumnTransformer([
        ("cat", OneHotEncoder(handle_unknown="ignore"), FEATURE_COLUMNS_CAT),
    ], remainder="passthrough")
    return Pipeline([
        ("pre", pre),
        ("model", target_estimator),
    ])


@dataclass
class TrainedModels:
    severity_pipeline: Pipeline
    demand_pipeline: Pipeline
    severity_mae: float
    severity_r2: float
    demand_mae: float
    demand_r2: float
    n_train: int
    n_test: int


def train(df: pd.DataFrame | None = None) -> TrainedModels:
    if df is None:
        df = generate_training_data()

    X = df[ALL_FEATURES]
    y_severity = df["flood_severity"]
    y_demand = df["emergency_demand"]

    X_train, X_test, ys_train, ys_test, yd_train, yd_test = train_test_split(
        X, y_severity, y_demand, test_size=0.2, random_state=RNG_SEED
    )

    severity_pipe = _build_pipeline(
        GradientBoostingRegressor(random_state=RNG_SEED, n_estimators=200, max_depth=3)
    )
    severity_pipe.fit(X_train, ys_train)
    sev_pred = severity_pipe.predict(X_test)

    demand_pipe = _build_pipeline(
        GradientBoostingRegressor(random_state=RNG_SEED, n_estimators=200, max_depth=3)
    )
    demand_pipe.fit(X_train, yd_train)
    dem_pred = demand_pipe.predict(X_test)

    return TrainedModels(
        severity_pipeline=severity_pipe,
        demand_pipeline=demand_pipe,
        severity_mae=mean_absolute_error(ys_test, sev_pred),
        severity_r2=r2_score(ys_test, sev_pred),
        demand_mae=mean_absolute_error(yd_test, dem_pred),
        demand_r2=r2_score(yd_test, dem_pred),
        n_train=len(X_train),
        n_test=len(X_test),
    )


def save(models: TrainedModels, path: Path | None = None):
    path = path or MODEL_DIR / "floodops_models.joblib"
    joblib.dump(dict(
        severity_pipeline=models.severity_pipeline,
        demand_pipeline=models.demand_pipeline,
        metrics=dict(
            severity_mae=models.severity_mae, severity_r2=models.severity_r2,
            demand_mae=models.demand_mae, demand_r2=models.demand_r2,
            n_train=models.n_train, n_test=models.n_test,
        ),
    ), path)
    return path


_loaded_cache = None


def load(path: Path | None = None):
    global _loaded_cache
    if _loaded_cache is not None:
        return _loaded_cache
    path = path or MODEL_DIR / "floodops_models.joblib"
    _loaded_cache = joblib.load(path)
    return _loaded_cache


def predict_all_zones(rainfall_mm_hr: float, intervention_by_zone: dict[str, str]) -> pd.DataFrame:
    """Predict severity + demand for every zone given a rainfall scenario and
    per-zone intervention choice, using the trained models (no simulator
    call -- this is the 'instant what-if' path the dashboard uses)."""
    bundle = load()
    rows = []
    for zone, cparams in geo.CATCHMENTS.items():
        seg = geo.DRAIN_SEGMENTS[zone]
        intervention = intervention_by_zone.get(zone, "none")
        rows.append(dict(
            zone=zone,
            intervention=intervention,
            rainfall_mm_hr=rainfall_mm_hr,
            blockage=seg["blockage"],
            capacity_l_s=seg["capacity_l_s"],
            elevation_m=cparams["elevation_m"],
            population_density=cparams["population_density"],
            has_secondary=int(seg["has_secondary"]),
        ))
    X = pd.DataFrame(rows)[ALL_FEATURES]
    severity = bundle["severity_pipeline"].predict(X)
    demand = bundle["demand_pipeline"].predict(X)
    out = X.copy()
    out["predicted_flood_severity"] = np.clip(severity, 0, 1)
    out["predicted_emergency_demand"] = np.clip(demand, 0, None)
    out["zone_name"] = out["zone"].map(lambda z: geo.CATCHMENTS[z]["name"])
    return out.sort_values("predicted_emergency_demand", ascending=False).reset_index(drop=True)
