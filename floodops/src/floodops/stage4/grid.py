"""Stage 4 sweep: GRID DEFINITION ONLY (no solver, no closure logic yet).

Everything here is a chosen grid of tested combinations, not a probability
distribution. A statement such as "holds in k of N" means only that: k of the N
combinations listed here. Changing the grid changes the percentage. Every
value below is PROVISIONAL (see PROVISIONAL) and is listed for review before
any sweep is run. Nothing in this file is tuned to any outcome.
"""
from __future__ import annotations
from dataclasses import dataclass
from itertools import product

# ---- main grid (5 x 4 x 3 x 3 x 3 = 540) -----------------------------------
RAINFALL_MM_HR = (30, 45, 60, 75, 90)
D_BLOCK_M = (0.15, 0.30, 0.50, 0.75)
STYLES = ("binary", "graded-0.33", "graded-0.67")   # graded: d_free = fraction * d_block
RESOURCE_UNITS = (5, 10, 15)
SERVICE_TIME_MIN = (15, 20, 30)
INTERVENTION = "none"                               # first sweep: no preventive intervention

# ---- fixed (not swept) provisional modelling values ---------------------------
M_MIN = 0.2                         # speed multiplier just below d_block (graded styles)
CAPACITY_DIVISOR = 10               # c = D_ref / CAPACITY_DIVISOR  (simulated demand capacity per unit)
REFERENCE_RAINFALL_MM_HR = 60       # D_ref = total demand of all zones here, no intervention
CALIBRATION_DIVISORS = (8, 12)      # separate side-sweep, reported on its own, never merged
TIE_BAND_PP = 0.5                   # Part 2 beats Part 1 only if metric B higher by more than this
LOSS_LIMIT_PP = 2.0                 # ...and metric A no more than this much lower

# ---- statuses -----------------------------------------------------------------
RUN_STATUSES = ("no_access", "solved_optimal", "solved_feasible", "solver_failure")
ZONE_STATES = ("served", "unreachable", "over_time_limit", "unserved_capacity")
COMPARISON_OUTCOMES = ("part2_wins", "part1_wins", "tie", "not_comparable")


@dataclass(frozen=True)
class Scenario:
    rainfall_mm_hr: int
    d_block_m: float
    style: str
    units: int
    service_time_min: int
    capacity_divisor: int = CAPACITY_DIVISOR

    @property
    def d_free_m(self) -> float | None:
        if self.style == "binary":
            return None
        return round(float(self.style.split("-")[1]) * self.d_block_m, 4)

    @property
    def key(self) -> str:
        return (f"r{self.rainfall_mm_hr}_b{self.d_block_m}_{self.style}"
                f"_u{self.units}_t{self.service_time_min}_k{self.capacity_divisor}")


def main_grid() -> list[Scenario]:
    return [Scenario(r, b, s, u, t) for r, b, s, u, t in
            product(RAINFALL_MM_HR, D_BLOCK_M, STYLES, RESOURCE_UNITS, SERVICE_TIME_MIN)]


def calibration_grid() -> list[Scenario]:
    return [Scenario(r, b, s, u, t, k) for k in CALIBRATION_DIVISORS
            for r, b, s, u, t in product(RAINFALL_MM_HR, D_BLOCK_M, STYLES, RESOURCE_UNITS, SERVICE_TIME_MIN)]


def speed_multiplier(depth_m: float, d_block_m: float, d_free_m: float | None) -> float:
    """1 up to d_free; linear to M_MIN just below d_block; 0 (closed) at or above d_block.
    Binary style (d_free None): 1 below d_block, 0 at or above. The cliff at d_block is a
    provisional rule, not a validated flood-speed relationship."""
    if depth_m >= d_block_m:
        return 0.0
    if d_free_m is None or depth_m <= d_free_m:
        return 1.0
    return 1.0 - (1.0 - M_MIN) * (depth_m - d_free_m) / (d_block_m - d_free_m)


def definition() -> dict:
    return {
        "kind": "GRID SENSITIVITY definition: tested combinations, not probabilities",
        "main_grid": {"rainfall_mm_hr": RAINFALL_MM_HR, "d_block_m": D_BLOCK_M, "styles": STYLES,
                      "resource_units": RESOURCE_UNITS, "service_time_min": SERVICE_TIME_MIN,
                      "intervention": INTERVENTION, "size": len(main_grid())},
        "fixed": {"m_min": M_MIN, "capacity_divisor": CAPACITY_DIVISOR,
                  "reference_rainfall_mm_hr": REFERENCE_RAINFALL_MM_HR,
                  "tie_band_pp": TIE_BAND_PP, "loss_limit_pp": LOSS_LIMIT_PP},
        "calibration_side_grid": {"capacity_divisors": CALIBRATION_DIVISORS, "size": len(calibration_grid()),
                                  "note": "reported separately; never merged into the main counts"},
        "statuses": {"run": RUN_STATUSES, "zone": ZONE_STATES, "comparison": COMPARISON_OUTCOMES},
    }


PROVISIONAL = [
    ("P17", "Minimum speed multiplier", "0.2", "fixed, not swept; applies just below d_block"),
    ("P18", "Graded d_free fractions", "0.33 and 0.67 of d_block", "keeps d_free < d_block for every d_block"),
    ("P19", "Capacity per unit", "D_ref / 10, D_ref = total demand at 60 mm/hr, no intervention",
     "simulated assistance-demand capacity, not people or real vehicles; divisors 8 and 12 in a side-sweep"),
    ("P20", "Allocation", "units indivisible, whole to one zone; a zone may get several; "
     "zone served all-or-nothing with ceil(demand / c) units", "rounding makes small zones cost a whole unit"),
    ("P21", "Stress library", "16 non-spur links (14 existing + 2 SYNTHETIC detours) minus flood-closed links, fixed per scenario, same for both plans",
     "the 2 detours are synthetic/provisional, not real mapped roads; Metric B is reported for all library links and separately for the 14 existing links; "
     "stress cases re-check the fixed plan, no re-solve; only technical evaluation failures are excluded, for both plans"),
    ("P22", "Plan B comparison", "metric A (current coverage), metric B (mean coverage over stress library); "
     "Part 2 wins iff B higher by > 0.5 pp and A no more than 2 pp lower", "ties within 0.5 pp are reported as ties"),
    ("P23", "Link-to-zone depth mapping", "inherited P10 nearest zone centre", "can create artificial closures; "
     "closures are not geographically validated"),
]
