"""
Stage 3 -- ML impact prediction on the Stage 2 ResidualFloodState.

Predicts, per zone, flood severity (-> high-impact zones) and emergency demand
from the RESIDUAL state left after the chosen preventive drainage
intervention (deck slides 15 and 18: "What should we do with the remaining
emergency demand?").

Honest framing: models are trained on SIMULATOR-GENERATED scenarios (the
labels come from ml_prediction.generate_training_data, unchanged), not real
incident data. They learn the simulator's proxy physics.

Scope: prediction only. Does not touch routing, graph edges, the 0.3 m road
accessibility indicator, optimization, allocation or adaptive re-planning.
ml_prediction.py and its cached model are left untouched.
"""

from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split

from . import ml_prediction as mlp
from . import simulator as sim
from .world import defaults as d
from .world.model import World
from .world.provenance import Provenance, BANNER
from .world.residual import ResidualFloodState

GEN = "floodops.impact_prediction.predict_impact"
MODEL_PATH = mlp.MODEL_DIR / "floodops_impact_models.joblib"

FEATURES = ["rainfall_mm_hr", "inflow_l_s", "nominal_capacity_l_s",
            "blockage_after", "effective_capacity_l_s", "elevation_m",
            "population_density"]


@dataclass
class ImpactModels:
    severity_model: GradientBoostingRegressor
    demand_model: GradientBoostingRegressor
    metrics: dict
    seed: int


@dataclass(frozen=True)
class ZoneImpactPrediction:
    zone_id: str
    intervention: str
    predicted_severity: float        # 0-1
    predicted_risk: str              # simulator risk label for predicted severity
    predicted_demand: float          # raw scale (existing label definition)
    demand_score: float              # 0-1, provisional normalisation (P15)
    impact_rank: int                 # 1 = highest predicted demand
    high_impact: bool                # provisional rule (P14)
    residual_severity: float         # Stage 2 simulator value, for comparison
    provenance: Provenance


@dataclass(frozen=True)
class ImpactPrediction:
    rainfall_mm_hr: float
    high_impact_severity_threshold: float
    zones: tuple[ZoneImpactPrediction, ...]     # world zone order
    model_metrics: dict
    provenance: Provenance

    def zone(self, zone_id: str) -> ZoneImpactPrediction:
        return next(z for z in self.zones if z.zone_id == zone_id)

    def ranked(self) -> tuple[ZoneImpactPrediction, ...]:
        return tuple(sorted(self.zones, key=lambda z: z.impact_rank))

    @property
    def high_impact_zones(self) -> tuple[str, ...]:
        return tuple(z.zone_id for z in self.ranked() if z.high_impact)

    def demand_by_zone(self) -> dict[str, float]:
        """Same shape the existing optimizer takes; NOT consumed in Stage 3."""
        return {z.zone_id: z.predicted_demand for z in self.zones}

    def all_objects(self):
        yield from self.zones
        yield self

    def summary(self) -> dict:
        return dict(banner=BANNER, provenance=self.provenance.as_dict(),
                    rainfall_mm_hr=self.rainfall_mm_hr,
                    high_impact_zones=list(self.high_impact_zones),
                    model_metrics=self.model_metrics)


# ---- features --------------------------------------------------------------
def _frame(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)[FEATURES]


def training_frame(df: pd.DataFrame | None = None) -> pd.DataFrame:
    """Residual-state features derived from the existing training dataset
    (post-intervention drainage via the simulator's own _drain_after)."""
    df = mlp.generate_training_data() if df is None else df
    rows = []
    for r in df.itertuples(index=False):
        drains = {r.zone: dict(capacity_l_s=r.capacity_l_s, blockage=r.blockage,
                               has_secondary=bool(r.has_secondary))}
        cap, blk = sim._drain_after(r.zone, r.intervention, drains)
        rows.append(dict(
            rainfall_mm_hr=r.rainfall_mm_hr,
            inflow_l_s=round(sim.REFERENCE_INFLOW_L_S[r.zone] * r.rainfall_mm_hr
                             / sim.REFERENCE_RAINFALL_MM_HR, 1),
            nominal_capacity_l_s=round(cap, 1), blockage_after=round(blk, 4),
            effective_capacity_l_s=round(cap * (1 - blk), 1),
            elevation_m=r.elevation_m, population_density=r.population_density))
    return _frame(rows)


# ---- training / persistence ------------------------------------------------
def train_impact_models(df: pd.DataFrame | None = None, seed: int = mlp.RNG_SEED) -> ImpactModels:
    df = mlp.generate_training_data() if df is None else df
    X = training_frame(df)
    Xtr, Xte, st, se, dt, de = train_test_split(
        X, df["flood_severity"].to_numpy(), df["emergency_demand"].to_numpy(),
        test_size=0.2, random_state=seed)
    mk = lambda: GradientBoostingRegressor(random_state=seed, n_estimators=200, max_depth=3)
    sev, dem = mk().fit(Xtr, st), mk().fit(Xtr, dt)
    metrics = dict(severity_mae=float(mean_absolute_error(se, sev.predict(Xte))),
                   severity_r2=float(r2_score(se, sev.predict(Xte))),
                   demand_mae=float(mean_absolute_error(de, dem.predict(Xte))),
                   demand_r2=float(r2_score(de, dem.predict(Xte))),
                   n_train=len(Xtr), n_test=len(Xte),
                   trained_on="simulator-generated scenarios (not real incident data)")
    return ImpactModels(sev, dem, metrics, seed)


def save_impact_models(models: ImpactModels, path: Path | None = None) -> Path:
    path = path or MODEL_PATH
    joblib.dump(models, path)
    return path


def load_impact_models(path: Path | None = None) -> ImpactModels:
    return joblib.load(path or MODEL_PATH)


def get_impact_models(path: Path | None = None) -> ImpactModels:
    """Load the cached Stage 3 models, training and caching them if absent."""
    path = path or MODEL_PATH
    if Path(path).exists():
        return load_impact_models(path)
    m = train_impact_models()
    save_impact_models(m, path)
    return m


# ---- prediction -------------------------------------------------------------
def predict_impact(world: World, state: ResidualFloodState, models: ImpactModels,
                   high_impact_severity: float = d.HIGH_IMPACT_SEVERITY) -> ImpactPrediction:
    zinfo = {z.zone_id: z for z in world.zones}
    rows = []
    for zs in state.zones:
        dr, z = zs.drainage, zinfo[zs.zone_id]
        rows.append(dict(rainfall_mm_hr=zs.rainfall_mm_hr, inflow_l_s=dr.inflow_l_s,
                         nominal_capacity_l_s=dr.nominal_capacity_l_s,
                         blockage_after=dr.blockage,
                         effective_capacity_l_s=dr.effective_capacity_l_s,
                         elevation_m=z.elevation_m, population_density=z.population_density))
    X = _frame(rows)
    sev = np.clip(models.severity_model.predict(X), 0.0, 1.0)
    dem = np.clip(models.demand_model.predict(X), 0.0, None)
    order = sorted(range(len(dem)), key=lambda i: (-dem[i], i))
    rank = {i: r + 1 for r, i in enumerate(order)}

    seed = world.provenance.seed
    basis = ("ML prediction trained on simulator-generated scenarios; not real "
             "incident data. High-impact rule and demand score are provisional "
             "(P14, P15)")
    prov = lambda b: Provenance(seed=seed, generator=GEN, basis=b)
    zones = tuple(
        ZoneImpactPrediction(
            zone_id=zs.zone_id, intervention=zs.intervention,
            predicted_severity=round(float(sev[i]), 4),
            predicted_risk=sim._risk_level(float(sev[i]) * sim.MAX_WATER_LEVEL_M),
            predicted_demand=round(float(dem[i]), 2),
            demand_score=round(float(min(1.0, dem[i] / d.DEMAND_SCORE_MAX)), 4),
            impact_rank=rank[i], high_impact=bool(sev[i] >= high_impact_severity),
            residual_severity=zs.severity, provenance=prov(basis))
        for i, zs in enumerate(state.zones))
    return ImpactPrediction(state.rainfall_mm_hr, high_impact_severity, zones,
                            dict(models.metrics), prov(basis))
