"""
Stage 1 defaults, split into two clearly separated groups.

1. INHERITED values -- already defined by the deck or existing code. The
   world builder reads these from `floodops.geography` (nodes, edges,
   catchments, drain segments, depot resources, facility capacities) and
   `floodops.roadgraph` (travel-time formula). They are NOT redefined here.
   Only DEFAULT_SEED is mirrored (from ml_prediction.RNG_SEED); a test
   asserts the two never drift apart.

2. PROVISIONAL defaults -- genuinely unspecified by the deck or code, so
   proposed here for review. Each has an id, the value used, why, and the
   question to settle. Nothing downstream (optimization, validation, ML,
   dashboard) consumes them yet; they exist so they can be reviewed and
   changed in this one file before any later stage depends on them.
"""

from __future__ import annotations
from dataclasses import dataclass

# --- inherited (mirrored, test-guarded) ------------------------------------
DEFAULT_SEED = 42  # == floodops.ml_prediction.RNG_SEED

# --- provisional (see PROVISIONAL_DEFAULTS for rationale) ------------------
DETOUR_CIRCUITY = 1.3        # P1: detour road length = straight-line km x 1.3
DETOUR_LANES = 2             # P2: detours are ordinary 2-lane roads
RESOURCE_UNIT_TYPE = "response_unit"  # P5: generic unit; count comes from the depot

# P3: detour links, as (id, node_a, node_b, bypassed failure link).
# Endpoints are existing real-place nodes only; no new places are invented.
DETOUR_LINKS = [
    ("detour_bridge_1", "chakala", "andheri_station_e", "bridge_1"),
    ("detour_bridge_2", "jb_nagar", "saki_naka", "bridge_2"),
]

# P4: roles of the three failure links in the deck's story.
FAILURE_ROLES = {
    "bridge_1": "first_disruption",   # deck slides 14-16: fails after Plan A exists
    "bridge_2": "second_disruption",  # deck slides 14, 16, 17
    "bridge_3": "future_scenario",    # deck: "after another bridge breaks" (unnamed)
}


@dataclass(frozen=True)
class ProvisionalDefault:
    id: str
    name: str
    value: str
    rationale: str
    review_question: str


PROVISIONAL_DEFAULTS = [
    ProvisionalDefault(
        "P1", "Detour circuity factor", "1.3",
        "Detours are new links between existing nodes; real road geometry is "
        "unavailable offline, so road length = great-circle km x 1.3 (a "
        "common urban circuity assumption), rounded to 0.1 km.",
        "Keep 1.3, or supply real road lengths for the detour pairs?"),
    ProvisionalDefault(
        "P2", "Detour lane count", "2",
        "Deck/code give no lane data for detours; 2 lanes matches most "
        "existing minor links and gives a slower speed (30 km/h) than the "
        "3-4 lane arterials via the existing 18 + 6 x lanes formula.",
        "Should detours be slower/faster than this?"),
    ProvisionalDefault(
        "P3", "Detour pairs", "Chakala-Andheri Stn(E) (bypasses Bridge 1); "
        "J.B. Nagar-Saki Naka (bypasses Bridge 2)",
        "Chosen by topology, not from real roads: D1 reconnects the Andheri "
        "Subway side without Bridge 1. D2 gives the Marol cluster a second "
        "entrance through Saki Naka, so it chains onto the future-scenario "
        "link (Bridge 3): Bridge 2 alone is survivable, Bridge 2 + Bridge 3 "
        "isolates the Marol cluster. That compounding is deliberate, so the "
        "later Plan B stress test has something real to test.",
        "Are these the detours you want? Should a double failure disconnect "
        "anything (currently only Bridge 2 + Bridge 3 does)?"),
    ProvisionalDefault(
        "P4", "Failure-link roles / bridge_3 id", "bridge_1=first, "
        "bridge_2=second, bridge_3=future scenario",
        "Bridge 1 and 2 ordering follows the deck. The deck never names the "
        "future-scenario link; 'bridge_3' is the id already used in code and "
        "its position (Marol Naka-Saki Naka) is my choice.",
        "Which real/synthetic link should the future scenario break?"),
    ProvisionalDefault(
        "P5", "Resource pool", "10 x 'response_unit' at the depot",
        "The unit COUNT (10) is the existing depot value in geography.py. "
        "The deck never says what resources are (ambulances, boats, pumps) "
        "or per-unit capacity, so a single generic type is used.",
        "What are the resource types, counts and capacities?"),
    ProvisionalDefault(
        "P6", "Detour link names", "'provisional detour: A - B'",
        "No real road names are asserted for the new links.",
        "Replace with real road names if known."),
    ProvisionalDefault(
        "P7", "Detour penalty threshold (tests only)", ">= 20% for Bridge 1 and 2",
        "Test-only yardstick for 'meaningful' detour. Not used by any "
        "engine. Reported measured values, not tuned to pass.",
        "Is a 20% worst-zone slowdown 'meaningful' to you?"),
    ProvisionalDefault(
        "P8", "Seed usage", "42, recorded only",
        "Stage 1 construction is fully deterministic and draws no random "
        "numbers. The seed is stamped on every object so later stochastic "
        "generators (e.g. blockage jitter) can share it.",
        "Fine as is?"),
]

# --- Stage 2 provisional defaults -------------------------------------------
DEFAULT_BLOCKED_WATER_LEVEL_M = 0.3   # P9 (configurable per call)

PROVISIONAL_DEFAULTS += [
    ProvisionalDefault(
        "P9", "Road-link blocked water level", "0.3 m (blocked when water >= 0.3 m)",
        "Not deck-specified. Chosen because 0.3 m is already the SAFE/LOW "
        "boundary in simulator._risk_level. Configurable via "
        "build_residual_state(blocked_threshold_m=...). Binary: accessible or "
        "blocked; no travel-time penalty.",
        "Keep 0.3 m? Binary or graded?"),
    ProvisionalDefault(
        "P10", "Link -> zone mapping", "nearest zone centre to the link midpoint",
        "Midpoint = mean of the two endpoint lat/lon; distance by haversine "
        "to each zone's centre node; ties go to the first zone in "
        "geography order. Depot and facilities are not zones; links touching "
        "them are mapped by midpoint like any other link.",
        "Is a purely geometric mapping acceptable?"),
    ProvisionalDefault(
        "P11", "Severity definition", "water_level_m / 3.6, clipped to [0, 1]",
        "Inherited, not new: identical to the severity label ml_prediction "
        "already trains on (MAX_WATER_LEVEL_M = 3.6). Risk label is the "
        "simulator's existing _risk_level.",
        "None -- listed for transparency."),
    ProvisionalDefault(
        "P12", "Flood accessibility vs failure links", "reported independently",
        "Stage 2 reports flood-blocked links only. Bridge failures stay in the "
        "Stage 1 failure_id mechanism; nothing here edits the graph, routing, "
        "optimization or allocation. Combining them is a later-stage decision.",
        "Confirm for Stage 4 (constraints)."),
    ProvisionalDefault(
        "P13", "Inputs still read from geography", "elevation, reference inflow",
        "Only drain segments are injectable from the World. Zone elevation and "
        "reference inflow are still read by the simulator from geography/its "
        "own constants (identical to the World's values at defaults).",
        "Should elevation also be injected from World.zones?"),
]

# --- Stage 3 provisional defaults -------------------------------------------
HIGH_IMPACT_SEVERITY = 2.0 / 3.6   # P14: simulator's HIGH risk boundary (2.0 m) / MAX_WATER_LEVEL_M
DEMAND_SCORE_MAX = 140.0           # P15: 100 * (0.4 + max population_density 1.0), from the existing label formula

PROVISIONAL_DEFAULTS += [
    ProvisionalDefault(
        "P14", "High-impact zone rule", "predicted severity >= 2.0/3.6 (~0.556)",
        "Not deck-defined. Reuses the simulator's existing HIGH risk boundary "
        "(2.0 m) expressed on the 0-1 severity scale. Configurable per call.",
        "Keep this rule, or use top-k by demand?"),
    ProvisionalDefault(
        "P15", "0-1 demand score", "predicted demand / 140, clipped to [0, 1]",
        "Slide 15 shows 0-1 'illustrative' demand scores; the existing demand "
        "label is on a ~0-140 scale (100 x severity^1.3 x (0.4 + density)). "
        "140 is that formula's maximum. Raw demand is kept unchanged.",
        "Is a fixed-maximum normalisation what you want, or rank-relative?"),
    ProvisionalDefault(
        "P16", "Stage 3 features and training data",
        "rainfall, inflow, post-intervention capacity/blockage/effective "
        "capacity, elevation, density; labels from existing simulator data",
        "Targets (water level, severity, risk) and has_secondary (ignored by "
        "the unconfirmed `add` behaviour) are excluded. Link accessibility and "
        "the 0.3 m threshold are NOT inputs. Training reuses "
        "ml_prediction.generate_training_data (seed 42): simulator-generated, "
        "not real incident data.",
        "Confirm the feature set."),
]
