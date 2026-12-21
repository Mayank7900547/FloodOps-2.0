"""Stage 4: ML LINK FLOOD-BLOCK RISK predictor (SYNTHETIC; simulator-trained; prototype).

WHAT IT IS. The ML engine's "this MAY happen" output for roads: for each routing link, the estimated PROBABILITY that the link
becomes flood-blocked (the same rule `closure.py` applies: the water level of the link's nearest zone, P10, reaches the blocking
level, P9) under a FORECAST rainfall and the chosen drainage interventions. It is a risk, never an event: it closes nothing, it
makes no plan, and it carries no knowledge of any plan. The ML engine only predicts; the optimization engine decides what, if
anything, to prepare (`response.py`, which reads these numbers from the operational state's predicted tier).

WHAT "FAILURE" MEANS HERE. Flood blocking, as the simulator defines it. This is NOT structural failure of a bridge: the code has
no structural model and no inspection data, so a structural bridge-collapse probability cannot be predicted from anything real.
The labels say so.

HOW IT IS TRAINED (same pattern as `impact_prediction.py`, same settings, nothing tuned). The training set is
`ml_prediction.generate_training_data()` (simulator sweep of rainfall x intervention x drain-blockage jitter). The label is the
simulator's own rule, `water_level_m >= threshold_m` (threshold default = `world.defaults.DEFAULT_BLOCKED_WATER_LEVEL_M`, P9).
The model is a `GradientBoostingClassifier`; its probability comes from the drain-blockage jitter the sweep already contains,
which a forecast cannot know. NO LEAKAGE: the realised (jittered) blockage and the water level are NOT features. The features are
what a forecast knows: forecast rainfall, the intervention, the zone's configured drain (capacity, base blockage, secondary
drain) and its elevation and density. The model is trained on SIMULATOR-GENERATED scenarios, not real incident data, so its
numbers reflect the simulator's assumptions and have no real-world accuracy claim. No model file is written to the repository.

LINK -> ZONE. A link takes the risk of its nearest zone (`world.residual.link_zone_map`, provisional P10, not geographically
validated), so links in one zone share a probability. Only routing links are reported (hospital and shelter spurs cannot change
any route and are never in the planning network).

BOUNDARIES (a test scans this source). No import of the optimizer, the planners, the repair rule, validation or the response
workflow, and no import of the operational state: converting predictions into state updates is the caller's job.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import accuracy_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split

from .. import geography as geo
from .. import ml_prediction as mlp
from .. import simulator as sim
from ..world import defaults as D
from ..world.model import World
from ..world.residual import ResidualFloodState, link_zone_map
from . import closure as C

LABEL = "SYNTHETIC"
BASIS = ("ML estimate trained on simulator-generated scenarios; not real incident data. 'Failure' means flood blocking by the "
         "simulator's rule, not structural failure. Link-to-zone mapping is provisional (P10) and not geographically validated.")
FEATURES = (["rainfall_mm_hr"] + [f"intervention_{i}" for i in sim.INTERVENTIONS]
            + ["capacity_l_s", "base_blockage", "has_secondary", "elevation_m", "population_density"])


@dataclass(frozen=True)
class LinkRiskModels:
    model: GradientBoostingClassifier
    threshold_m: float               # the blocking water level the labels were built with
    metrics: dict
    seed: int


@dataclass(frozen=True)
class LinkRisk:
    link_id: str
    zone_id: str                     # the zone whose water level decides this link (P10)
    risk: float                      # estimated probability of flood blocking, 0..1


@dataclass(frozen=True)
class LinkRiskPrediction:
    rainfall_mm_hr: float            # the FORECAST rainfall the prediction was made for
    threshold_m: float
    links: tuple                     # LinkRisk, routing links in world order
    model_metrics: dict
    label: str = LABEL
    basis: str = BASIS

    def risk_by_link(self) -> dict:
        return {l.link_id: l.risk for l in self.links}

    def as_dict(self) -> dict:
        return dict(label=self.label, basis=self.basis, kind="predicted_link_flood_block_risk",
                    rainfall_mm_hr=self.rainfall_mm_hr, threshold_m=self.threshold_m,
                    links=[dict(link_id=l.link_id, zone_id=l.zone_id, risk=l.risk) for l in self.links],
                    model_metrics=dict(self.model_metrics))


# ---------------------------------------------------------------------------------------------------- features
def _features(rows: list) -> pd.DataFrame:
    """rows of (rainfall, intervention, capacity, base_blockage, has_secondary, elevation, density) -> the feature frame."""
    out = []
    for rain, iv, cap, blk, sec, elev, dens in rows:
        if iv not in sim.INTERVENTIONS:
            raise ValueError(f"unknown intervention {iv!r}")
        r = {"rainfall_mm_hr": float(rain), "capacity_l_s": float(cap), "base_blockage": float(blk),
             "has_secondary": int(bool(sec)), "elevation_m": float(elev), "population_density": float(dens)}
        r.update({f"intervention_{i}": int(i == iv) for i in sim.INTERVENTIONS})
        out.append(r)
    return pd.DataFrame(out)[FEATURES]


def training_set(df: pd.DataFrame | None = None, threshold_m: float = D.DEFAULT_BLOCKED_WATER_LEVEL_M):
    """(X, y) from the simulator sweep. y = the simulator's own blocking rule on the realised water level."""
    df = mlp.generate_training_data() if df is None else df
    rows = [(r.rainfall_mm_hr, r.intervention, r.capacity_l_s, geo.DRAIN_SEGMENTS[r.zone]["blockage"], r.has_secondary,
             r.elevation_m, r.population_density) for r in df.itertuples(index=False)]
    return _features(rows), (df["water_level_m"].to_numpy() >= threshold_m).astype(int)


# ---------------------------------------------------------------------------------------------------- training
def train_link_risk_models(df: pd.DataFrame | None = None, threshold_m: float = D.DEFAULT_BLOCKED_WATER_LEVEL_M,
                           seed: int = mlp.RNG_SEED) -> LinkRiskModels:
    X, y = training_set(df, threshold_m)
    if len(set(y.tolist())) < 2:
        raise ValueError("the training labels contain one class only; a blocking level this extreme cannot be learned")
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=seed)
    model = GradientBoostingClassifier(random_state=seed, n_estimators=200, max_depth=3).fit(Xtr, ytr)   # same settings as impact models
    p = model.predict_proba(Xte)[:, 1]
    metrics = dict(accuracy=float(accuracy_score(yte, p >= 0.5)), roc_auc=float(roc_auc_score(yte, p)),
                   brier=float(brier_score_loss(yte, p)), blocked_share_test=float(np.mean(yte)),
                   n_train=len(Xtr), n_test=len(Xte), threshold_m=threshold_m,
                   trained_on="simulator-generated scenarios (not real incident data)")
    return LinkRiskModels(model, float(threshold_m), metrics, seed)


# ---------------------------------------------------------------------------------------------------- prediction
def predict_link_risk(world: World, state: ResidualFloodState, models: LinkRiskModels) -> LinkRiskPrediction:
    """Per-link blocking risk for the FORECAST in `state` (a residual flood state built at the forecast rainfall with the chosen
    interventions). Reads the world and the state; changes neither."""
    zinfo = {z.zone_id: z for z in world.zones}
    drains = {x.zone_id: x for x in world.drains}
    rows, order = [], []
    for zs in state.zones:
        z, dr = zinfo[zs.zone_id], drains[zs.zone_id]
        rows.append((zs.rainfall_mm_hr, zs.intervention, dr.capacity_l_s, dr.blockage, dr.has_secondary, z.elevation_m,
                     z.population_density))
        order.append(zs.zone_id)
    prob = dict(zip(order, np.clip(models.model.predict_proba(_features(rows))[:, 1], 0.0, 1.0)))
    zmap = link_zone_map(world)
    links = tuple(LinkRisk(l.link_id, zmap[l.link_id], round(float(prob[zmap[l.link_id]]), 4)) for l in C.routing_links(world))
    return LinkRiskPrediction(state.rainfall_mm_hr, models.threshold_m, links, dict(models.metrics))
