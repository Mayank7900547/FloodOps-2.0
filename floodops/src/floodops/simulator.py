"""
Drainage Intervention Simulator ("How can we reduce the flooding?").

A hydraulic PROXY model, not a calibrated hydrology engine: it is built to be
internally consistent and monotonic (more effective capacity -> less
flooding), in the same "illustrative prototype" spirit as the source deck's
own worked examples. It is the ground-truth generator used later to label
training data for the ML Prediction Engine, and the engine the Drainage
Intervention Simulator panel of the dashboard drives directly.
"""

from __future__ import annotations
from dataclasses import dataclass

from . import geography as geo

INTERVENTIONS = ["none", "clear", "add", "relocate", "combine"]

# Reference inflow (L/s) for each catchment at a reference storm intensity of
# 60 mm/hr, tuned relative to each zone's base drain capacity so that the
# six zones show a believable spread of risk and a believable spread of
# "which intervention is enough" -- some zones are fixed by a simple clear,
# others genuinely need combine/relocate. This is the one place in the
# model that is hand-tuned rather than derived; see module docstring.
REFERENCE_INFLOW_L_S = {
    "zone_subway":    466,   # chronic hotspot -- needs more than a simple clear
    "zone_chakala":   338,
    "zone_seepz":     360,
    "zone_marol":     420,
    "zone_jb_nagar":  360,
    "zone_saki_naka": 364,
}
REFERENCE_RAINFALL_MM_HR = 60.0

ADD_SECONDARY_CAPACITY_L_S = 150
RELOCATE_CAPACITY_BONUS = 0.20     # relocated drain is 20% more efficient
RELOCATE_RESIDUAL_BLOCKAGE = 0.05  # new alignment still has minor siltation

WATER_RISE_PER_OVERFLOW_RATIO = 1.9   # meters of rise per unit of (inflow/capacity - 1)
BASE_PUDDLE_M = 0.15
MAX_WATER_LEVEL_M = 3.6


@dataclass
class ScenarioResult:
    zone: str
    intervention: str
    rainfall_mm_hr: float
    inflow_l_s: float
    effective_capacity_l_s: float
    discharge_l_s: float
    water_level_m: float
    flood_reduction_pct: float
    risk: str


def _drain_after(zone: str, intervention: str, drains=None) -> tuple[float, float]:
    """(nominal capacity L/s, blockage fraction) AFTER the intervention.

    `drains` optionally overrides geography.DRAIN_SEGMENTS (zone -> dict with
    capacity_l_s / blockage / has_secondary). Default None keeps the original
    behaviour; the lookup happens at call time so code that temporarily patches
    geo.DRAIN_SEGMENTS (ml_prediction) keeps working.
    """
    seg = (geo.DRAIN_SEGMENTS if drains is None else drains)[zone]
    capacity = seg["capacity_l_s"]
    blockage = seg["blockage"]

    if intervention == "none":
        pass
    elif intervention == "clear":
        blockage = 0.0
    elif intervention == "add":
        # NOTE (unconfirmed model intent): both branches add the same capacity,
        # so `has_secondary` currently has no effect here. Preserved as-is;
        # locked by a regression test until the intended model is confirmed.
        if seg["has_secondary"]:
            capacity += ADD_SECONDARY_CAPACITY_L_S
        else:
            capacity += ADD_SECONDARY_CAPACITY_L_S  # new parallel drain, Drain B
    elif intervention == "relocate":
        blockage = RELOCATE_RESIDUAL_BLOCKAGE
        capacity *= (1 + RELOCATE_CAPACITY_BONUS)
    elif intervention == "combine":
        blockage = RELOCATE_RESIDUAL_BLOCKAGE
        capacity = capacity * (1 + RELOCATE_CAPACITY_BONUS) + ADD_SECONDARY_CAPACITY_L_S
    else:
        raise ValueError(f"unknown intervention {intervention!r}")
    return capacity, blockage


def _effective_capacity(zone: str, intervention: str, drains=None) -> float:
    capacity, blockage = _drain_after(zone, intervention, drains)
    return capacity * (1 - blockage)


def _risk_level(water_level_m: float) -> str:
    if water_level_m >= 3.0:
        return "CRITICAL"
    if water_level_m >= 2.0:
        return "HIGH"
    if water_level_m >= 1.0:
        return "MODERATE"
    if water_level_m >= 0.3:
        return "LOW"
    return "SAFE"


def run_scenario(zone: str, intervention: str, rainfall_mm_hr: float, drains=None) -> ScenarioResult:
    if zone not in geo.CATCHMENTS:
        raise ValueError(f"unknown zone {zone!r}")
    if intervention not in INTERVENTIONS:
        raise ValueError(f"unknown intervention {intervention!r}")

    rain_factor = rainfall_mm_hr / REFERENCE_RAINFALL_MM_HR
    inflow = REFERENCE_INFLOW_L_S[zone] * rain_factor

    eff_capacity = _effective_capacity(zone, intervention, drains)
    discharge = min(inflow, eff_capacity)

    overflow_ratio = max(0.0, (inflow / eff_capacity) - 1.0) if eff_capacity > 0 else 10.0
    elevation = geo.CATCHMENTS[zone]["elevation_m"]
    elevation_factor = max(0.4, (9.0 - elevation) / 9.0)  # low-lying zones retain more water

    water_level = BASE_PUDDLE_M + overflow_ratio * WATER_RISE_PER_OVERFLOW_RATIO * elevation_factor
    water_level = min(water_level, MAX_WATER_LEVEL_M)

    # baseline (no intervention) water level, for the reduction % metric
    if intervention == "none":
        baseline_level = water_level
    else:
        base_eff_capacity = _effective_capacity(zone, "none", drains)
        base_overflow_ratio = max(0.0, (inflow / base_eff_capacity) - 1.0) if base_eff_capacity > 0 else 10.0
        baseline_level = min(
            MAX_WATER_LEVEL_M,
            BASE_PUDDLE_M + base_overflow_ratio * WATER_RISE_PER_OVERFLOW_RATIO * elevation_factor,
        )

    reduction_pct = 0.0
    if baseline_level > 1e-9:
        reduction_pct = max(0.0, (baseline_level - water_level) / baseline_level * 100)

    return ScenarioResult(
        zone=zone,
        intervention=intervention,
        rainfall_mm_hr=rainfall_mm_hr,
        inflow_l_s=round(inflow, 1),
        effective_capacity_l_s=round(eff_capacity, 1),
        discharge_l_s=round(discharge, 1),
        water_level_m=round(water_level, 2),
        flood_reduction_pct=round(reduction_pct, 1),
        risk=_risk_level(water_level),
    )


def run_all_zones(intervention_by_zone: dict[str, str], rainfall_mm_hr: float) -> dict[str, ScenarioResult]:
    """Run every zone with its own chosen intervention (used by the dashboard's
    'best configuration across the whole study area' view)."""
    return {
        zone: run_scenario(zone, intervention_by_zone.get(zone, "none"), rainfall_mm_hr)
        for zone in geo.CATCHMENTS
    }
