"""G2: an EXPLORATORY sensitivity grid for the blocking depth. Definition only.

Nothing here runs a sweep, closes a link or calls a solver. G2 is documentation plus
its guards:

  * G1 (data/sweep_grid.json) is the APPROVED BASELINE and is not modified by this module
    (its file hash is pinned in G1_FILE_SHA256 and tested).
  * G2 differs from G1 in ONE axis: the four blocking depths. Everything else is copied
    from G1 so the two grids can be compared slice by slice.
  * G2 is never merged into G1's counts or into the 1,080-row capacity side-sweep:
    G2 scenario keys carry a "G2_" prefix and `require_single_grid` refuses mixed rows.

Purpose: examine sensitivity to the blocking-depth choice. It does NOT replace G1 and does
NOT establish real-world flood thresholds. Every value is PROVISIONAL.

Blocking-depth rule (P24)
  d_block = the 25th, 50th, 75th and 90th percentiles of the 30 no-intervention zone water
  levels (6 zones x the 5 rainfalls of the grid) from the Stage 2 residual state.
  Percentile method (P25): numpy.percentile(..., method="linear")  [Hyndman-Fan type 7].
  Rounding (P25, approved 2026-12-06): to 0.01 m, round-half-UP, in EXACT rational arithmetic.
  The depths are converted to exact fractions from their shortest decimal text, the percentile
  is interpolated with fractions, and the result is rounded with floor(x/0.01 + 1/2) * 0.01.
  No float operation and no Python round() is involved, so there is no floating-point tie to
  fall on the wrong side. This matters because two of the four raw percentiles sit exactly on a
  half-centimetre (0.415 and 1.465): float/half-even rounding would give 1.46 for the third
  threshold instead of the approved 1.47. numpy is used only as an independent cross-check in the
  tests and to display the not-used float result.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import math
from functools import lru_cache
from itertools import product

import numpy as np

from .. import geography as geo
from ..world import build_world
from ..world.residual import build_residual_state, link_zone_map
from . import grid as g1

GRID_ID = "G2"
KEY_PREFIX = "G2_"
G1_FILE = "data/sweep_grid.json"
G1_FILE_SHA256 = "3e1f4916290a49d3cec138aa0dbe186788a86f780d02f96e3ea67d905dfcc825"   # approved baseline, 1167 bytes
G1_FILE_BYTES = 1167

PERCENTILES = (25, 50, 75, 90)
PERCENTILE_METHOD = "linear"
ROUND_STEP = Fraction(1, 100)                 # 0.01 m
ROUNDING_MODE = "ROUND_HALF_UP"               # exact ties (x.xx5) go up; thresholds are non-negative
MAX_INPUT_DECIMALS = 6                        # depths must be short exact decimals (the simulator emits 2)
ROUNDING_RULE = ("exact rational arithmetic, no floats: round to 0.01 m, half UP, as floor(x/0.01 + 1/2) * 0.01; "
                 "exact halves (0.415, 1.465) round up")
INFORMATIONAL_METHODS = ("lower", "higher", "nearest", "midpoint")   # shown only to expose the rule's own sensitivity

PROVISIONAL_G2 = [
    ("P24", "G2 blocking depths",
     "25th/50th/75th/90th percentiles of the 30 no-intervention zone depths (6 zones x 5 rainfalls)",
     "simulator-relative, anchored to the simulator's range and not to any outcome; depends on the rainfall grid "
     "and on the simulator; not a real-world flood threshold"),
    ("P25", "G2 percentile method and rounding",
     f"percentile method '{PERCENTILE_METHOD}'; {ROUNDING_RULE}",
     "approved 2026-12-06; other percentile conventions give different thresholds; the half-up rule decides the "
     "third threshold (1.465 -> 1.47)"),
]

LIMITATIONS = [
    "Exploratory sensitivity grid. Not a replacement for G1 and not an estimate of real flood thresholds.",
    "Thresholds depend on the rainfall grid: changing the rainfall values changes the 30 depths and so every threshold.",
    "Depths are simulator zone proxies mapped onto links by the provisional nearest-zone rule (P10/P23), not road-level flooding.",
    "The depot's single access link inherits Marol's zone depth, so depot access is decided by one simulated depth.",
    "The percentile method and the rounding rule are choices; other conventions give different thresholds (see rule_sensitivity).",
    "The structural previews count only whether the depot access link closes. They are not sweep results and say nothing "
    "about plans, coverage or Plan B.",
    "G2 is a grid of tested combinations, not a probability distribution: 'holds in k of N' means only that.",
    "Before proposing G2 the structure (depot reachability) was inspected; plan outcomes were not.",
]


# ------------------------------------------------------------------ scenarios
@dataclass(frozen=True)
class ScenarioG2(g1.Scenario):
    grid: str = GRID_ID

    @property
    def key(self) -> str:                       # "G2_" prefix: can never collide with a G1 or side-sweep key
        return KEY_PREFIX + g1.Scenario.key.fget(self)


# ------------------------------------------------------------------ exact arithmetic (no floats, no round())
def to_exact(value) -> Fraction:
    """Exact fraction of a short decimal. Floats are accepted only through their shortest decimal text
    (repr) and only if that text has at most MAX_INPUT_DECIMALS decimals, so float noise such as
    0.30000000000000004 is refused loudly instead of silently shifting a tie."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool):
        raise TypeError("bool is not a depth")
    if isinstance(value, float):
        value = repr(value)
    d = Decimal(value)
    if not d.is_finite() or -d.as_tuple().exponent > MAX_INPUT_DECIMALS:
        raise ValueError(f"{value!r} is not a short exact decimal (<= {MAX_INPUT_DECIMALS} decimals); "
                         f"refusing to build a threshold on float noise")
    return Fraction(d)


def round_half_up(value, step: Fraction = ROUND_STEP) -> Fraction:
    """Round a non-negative exact value to a multiple of `step`, ties UP, exactly."""
    x = to_exact(value)
    if x < 0:
        raise ValueError("round_half_up is defined here for non-negative depths only")
    return Fraction(math.floor(x / step + Fraction(1, 2))) * step


def exact_percentile(values, p: int, method: str = PERCENTILE_METHOD) -> Fraction:
    """Percentile of exact values, p in [0,100]; same definitions as numpy's methods, in exact arithmetic."""
    v = sorted(to_exact(x) for x in values)
    h = Fraction(len(v) - 1) * p / 100                    # virtual (0-based) index
    lo = math.floor(h); hi = min(lo + (1 if h != lo else 0), len(v) - 1)
    if method == "linear":
        return v[lo] + (h - lo) * (v[hi] - v[lo])
    if method == "lower":
        return v[lo]
    if method == "higher":
        return v[hi]
    if method == "midpoint":
        return (v[lo] + v[hi]) / 2
    if method == "nearest":
        return v[round(h)]                                  # Fraction.__round__: exact, ties to even (numpy's rule)
    raise ValueError(f"unknown percentile method {method!r}")


def decimal_text(x: Fraction) -> str:
    """Exact decimal text of a fraction whose denominator has only the factors 2 and 5."""
    d = x.denominator
    for f in (2, 5):
        while d % f == 0:
            d //= f
    if d != 1:
        raise ValueError(f"{x} has no finite decimal expansion")
    n = 0
    while (x * 10 ** n).denominator != 1:
        n += 1
    return f"{Decimal(int(x * 10 ** n)).scaleb(-n):f}"


# ------------------------------------------------------------------ the blocking-depth rule
@lru_cache(maxsize=1)
def _world():
    return build_world()


def no_intervention_zone_depths(rainfalls=g1.RAINFALL_MM_HR) -> dict:
    """rainfall -> {zone_id: water_level_m} from the Stage 2 residual state, no intervention."""
    w = _world()
    return {r: {z.zone_id: z.water_level_m for z in build_residual_state(w, r).zones} for r in rainfalls}


def blocking_depth_rule() -> dict:
    depths = no_intervention_zone_depths()
    vals = [v for r in g1.RAINFALL_MM_HR for v in depths[r].values()]
    exact = [exact_percentile(vals, p) for p in PERCENTILES]
    thr = [round_half_up(x) for x in exact]
    fv = np.array([float(to_exact(v)) for v in vals])        # numpy only for the NOT-USED float display below
    return {
        "source": "no-intervention zone water_level_m from the Stage 2 residual state "
                  "(floodops.world.residual.build_residual_state on build_world(), seed 42); "
                  "6 zones x 5 rainfalls = 30 values",
        "intervention": "none",
        "n_values": len(vals),
        "rainfalls_mm_hr": list(g1.RAINFALL_MM_HR),
        "depths_m": {str(r): depths[r] for r in g1.RAINFALL_MM_HR},
        "percentiles": list(PERCENTILES),
        "percentile_method": f"linear, exact rational arithmetic (same definition as numpy.percentile "
                             f"method='{PERCENTILE_METHOD}', Hyndman-Fan type 7)",
        "raw_percentiles_m_exact": [decimal_text(x) for x in exact],
        "rounding_mode": ROUNDING_MODE,
        "rounding_rule": ROUNDING_RULE,
        "exact_ties_at_rounding_step": [decimal_text(x) for x in exact if (x / ROUND_STEP).denominator == 2],
        "thresholds_m": [float(decimal_text(t)) for t in thr],
        "float_half_even_result_not_used_m": [float(np.round(np.percentile(fv, p, method=PERCENTILE_METHOD), 2))
                                              for p in PERCENTILES],
        "rule_sensitivity": {m: [float(decimal_text(round_half_up(exact_percentile(vals, p, m)))) for p in PERCENTILES]
                             for m in INFORMATIONAL_METHODS},
    }


@lru_cache(maxsize=1)
def d_block_m() -> tuple:
    return tuple(blocking_depth_rule()["thresholds_m"])


# ------------------------------------------------------------------ the grid
def g2_grid() -> list[ScenarioG2]:
    return [ScenarioG2(r, b, s, u, t) for r, b, s, u, t in
            product(g1.RAINFALL_MM_HR, d_block_m(), g1.STYLES, g1.RESOURCE_UNITS, g1.SERVICE_TIME_MIN)]


# ------------------------------------------------------------------ separation guards
@lru_cache(maxsize=1)
def _key_sets():
    return ({s.key for s in g1.main_grid()}, {s.key for s in g1.calibration_grid()}, {s.key for s in g2_grid()})


def grid_id_of(s) -> str:
    """'G1' (main), 'CAL' (capacity side-sweep) or 'G2', decided by exact key membership."""
    g1k, calk, g2k = _key_sets()
    if s.key in g2k and isinstance(s, ScenarioG2): return "G2"
    if s.key in g1k and not isinstance(s, ScenarioG2): return "G1"
    if s.key in calk and not isinstance(s, ScenarioG2): return "CAL"
    raise ValueError(f"scenario {s.key!r} belongs to no defined grid")


def require_single_grid(scenarios) -> str:
    """Every sweep runner/report must call this on the rows it counts together."""
    ids = {grid_id_of(s) for s in scenarios}
    if len(ids) != 1:
        raise ValueError(f"refusing to merge rows from different grids: {sorted(ids)}; "
                         f"G1, the capacity side-sweep and G2 are reported separately")
    return ids.pop()


# ------------------------------------------------------------------ structural previews (depot access only)
def depot_access_link() -> tuple[str, str]:
    w = _world()
    links = [l for l in w.links if geo.DEPOT in (l.a, l.b)]
    if len(links) != 1:
        raise RuntimeError("depot isolation is only implied by one link closing if the depot has exactly one link")
    return links[0].link_id, link_zone_map(w)[links[0].link_id]


def depot_access_preview(d_blocks) -> dict:
    link, zone = depot_access_link()
    depths = no_intervention_zone_depths()
    closed = sum(1 for r in g1.RAINFALL_MM_HR for b in d_blocks if depths[r][zone] >= b)
    patterns = len(g1.RAINFALL_MM_HR) * len(d_blocks)
    per = len(g1.STYLES) * len(g1.RESOURCE_UNITS) * len(g1.SERVICE_TIME_MIN)
    return {"depot_access_link": link, "mapped_zone": zone,
            "zone_depth_m_by_rainfall": {str(r): depths[r][zone] for r in g1.RAINFALL_MM_HR},
            "rule": "link closes when its mapped zone depth >= d_block; depot has one link, so a closed link = depot isolated",
            "patterns_isolated": f"{closed} of {patterns}",
            "runs_isolated": f"{closed * per} of {patterns * per}",
            "status": "STRUCTURAL PREVIEW from residual depths only; not a completed sweep result; "
                      "no plan, optimizer or closure-model output was used"}


# ------------------------------------------------------------------ exported definition
def g2_definition() -> dict:
    rule = blocking_depth_rule()
    return {
        "grid_id": GRID_ID,
        "kind": "GRID SENSITIVITY definition: tested combinations, not probabilities",
        "role": "EXPLORATORY sensitivity grid for the blocking-depth choice; does not replace G1; "
                "not evidence about real-world flood thresholds",
        "status": "defined_not_run",
        "g1_baseline": {"file": G1_FILE, "sha256": G1_FILE_SHA256, "bytes": G1_FILE_BYTES,
                        "status": "approved baseline, byte-identical, not modified by G2"},
        "main_grid": {"rainfall_mm_hr": list(g1.RAINFALL_MM_HR), "d_block_m": list(d_block_m()),
                      "styles": list(g1.STYLES), "resource_units": list(g1.RESOURCE_UNITS),
                      "service_time_min": list(g1.SERVICE_TIME_MIN), "intervention": g1.INTERVENTION,
                      "size": len(g2_grid())},
        "differs_from_g1_only_in": "d_block_m",
        "fixed": {"m_min": g1.M_MIN, "capacity_divisor": g1.CAPACITY_DIVISOR,
                  "reference_rainfall_mm_hr": g1.REFERENCE_RAINFALL_MM_HR,
                  "tie_band_pp": g1.TIE_BAND_PP, "loss_limit_pp": g1.LOSS_LIMIT_PP},
        "blocking_depth_rule": rule,
        "separation": {"not_merged_with": ["G1 main grid (540 rows, data/sweep_grid.json)",
                                           "capacity side-sweep (1,080 rows)"],
                       "key_prefix": KEY_PREFIX, "guard": "floodops.stage4.grid_g2.require_single_grid"},
        "structural_previews": {"G1": depot_access_preview(g1.D_BLOCK_M), "G2": depot_access_preview(d_block_m())},
        "provisional": [{"id": a, "name": b, "value": c, "note": d} for a, b, c, d in PROVISIONAL_G2],
        "limitations": LIMITATIONS,
        "statuses": {"run": list(g1.RUN_STATUSES), "zone": list(g1.ZONE_STATES), "comparison": list(g1.COMPARISON_OUTCOMES)},
    }
