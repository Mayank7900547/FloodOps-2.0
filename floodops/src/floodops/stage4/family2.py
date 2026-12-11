"""Stage 4, Family 2 INPUTS: the synthetic Bridge 1 / Bridge 2 scenario (the deck's story).

SYNTHETIC DECK SCENARIO. Every record carries that label. Its bridge links are NAMED BY THE CALLER, as explicit
link ids; they are not mapped real assets and the results of a Family 2 run are not real-world evidence.

What this module is (inputs only):
  * a scenario type that is NOT a Family 1 `grid.Scenario` and shares no fields with it (no d_block, no style);
  * an explicit `flood_closures` input, required, whose only defined value is False (flood-driven closures off,
    to isolate the bridge failures);
  * named link failures: up to two real routing-link ids, in order (position 0 = first failure event, position 1
    = second), so outputs can use role names and never the legacy "bridge_1/2/3" numbering (the cap of two is an
    interpretation of the deck's two-event sequence, not an approved rule);
  * `multipliers`, which turns that input into the per-link dict `closure.effective_graph` already accepts
    (1.0 = open at free-flow speed, 0.0 = closed). It takes no flood state, so flood depth cannot reach it.

What it is NOT (deliberately not here): bridge selection, the V1-V6 sequence checks, Plan A / Adapted Plan A /
Plan B generation, the R-A repair rule, stress cases, gates, metrics, policy or any runner. Which links are
*eligible* to be named (for example, whether the depot link or a synthetic detour may be a "bridge") is a
selection-rule question that is still unapproved, so it is NOT enforced here: any real routing link is accepted.

Separation: keys carry an "F2_" prefix (never a G1, capacity-side-sweep or G2 key); `grid_g2.grid_id_of` already
refuses scenarios it does not know; `require_family2` refuses anything that is not a Family 2 scenario. The legacy
hand-picked fixture (optimization.py / demo.py, chokepoint tags) is not imported or used here.
"""
from __future__ import annotations
from dataclasses import dataclass
from . import closure as C
from . import grid as G
from ..world.model import World

FAMILY_ID = "F2"
LABEL = "SYNTHETIC DECK SCENARIO"
KEY_PREFIX = "F2_"
# INTERPRETATION, not a separately approved rule and not an experimental finding: the deck's sequence has two
# failure events (Bridge 1, Bridge 2), so this input layer allows at most two named failures. Revisit if the
# sequence is ever extended.
MAX_FAILURES = 2
FAILURE_ROLES = ("failure_1", "failure_2")      # role names for outputs (the legacy "bridge_N" ids stay link ids only)


@dataclass(frozen=True)
class SyntheticBridgeScenario:
    rainfall_mm_hr: float            # drives demand only; flood closures are off in this family
    units: int
    service_time_min: float
    flood_closures: bool             # REQUIRED and explicit; only False is defined (see __post_init__)
    failed_link_ids: tuple = ()      # ordered real link ids: [first failure, second failure]
    capacity_divisor: int = G.CAPACITY_DIVISOR

    def __post_init__(self):
        if self.flood_closures is not False:
            raise ValueError("Family 2 is defined with flood-driven closures OFF (flood_closures=False). "
                             "Combining bridge failures with flood closures is not specified or approved.")
        ids = self.failed_link_ids
        if isinstance(ids, list):
            ids = tuple(ids)
            object.__setattr__(self, "failed_link_ids", ids)
        if not isinstance(ids, tuple) or not all(isinstance(x, str) and x for x in ids):
            raise ValueError("failed_link_ids must be a tuple of non-empty link-id strings")
        if len(ids) > MAX_FAILURES:
            raise ValueError(f"at most {MAX_FAILURES} failures are defined (first and second failure event); got {len(ids)}")
        if len(set(ids)) != len(ids):
            raise ValueError(f"failed_link_ids must be distinct; got {list(ids)}")
        if not (isinstance(self.units, int) and not isinstance(self.units, bool) and self.units > 0):
            raise ValueError("units must be a positive integer")
        for name in ("rainfall_mm_hr", "service_time_min"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
                raise ValueError(f"{name} must be a positive number")
        if not (isinstance(self.capacity_divisor, int) and not isinstance(self.capacity_divisor, bool)
                and self.capacity_divisor > 0):
            raise ValueError("capacity_divisor must be a positive integer")

    @property
    def family(self) -> str:
        return FAMILY_ID

    @property
    def label(self) -> str:
        return LABEL

    @property
    def key(self) -> str:
        failed = "+".join(self.failed_link_ids) or "none"        # order is meaningful: first failure, second failure
        return (f"{KEY_PREFIX}r{self.rainfall_mm_hr}_u{self.units}_t{self.service_time_min}"
                f"_k{self.capacity_divisor}_closures-off_x[{failed}]")

    def record(self) -> dict:
        """Output header every Family 2 row must carry."""
        roles = {role: (self.failed_link_ids[i] if i < len(self.failed_link_ids) else None)
                 for i, role in enumerate(FAILURE_ROLES)}
        return dict(family=FAMILY_ID, label=LABEL, key=self.key,
                    rainfall_mm_hr=self.rainfall_mm_hr, units=self.units, service_time_min=self.service_time_min,
                    capacity_divisor=self.capacity_divisor, flood_closures=False,
                    failed_link_ids=list(self.failed_link_ids), failure_roles=roles)


def is_family2(scenario) -> bool:
    return isinstance(scenario, SyntheticBridgeScenario)


def require_family2(scenarios) -> str:
    """Every Family 2 runner/report must call this on the rows it counts together."""
    scenarios = list(scenarios)
    if not scenarios or not all(is_family2(s) for s in scenarios):
        raise ValueError("refusing to mix Family 2 (SYNTHETIC DECK SCENARIO) with Family 1 grid rows or anything else; "
                         "the families are reported separately")
    return FAMILY_ID


def validate_links(world: World, sc: SyntheticBridgeScenario) -> None:
    """Each named id must be a real link in the routing graph (the links `closure.effective_graph` uses)."""
    routing = {l.link_id for l in C.routing_links(world)}
    in_world = {l.link_id for l in world.links}
    for lid in sc.failed_link_ids:
        if lid in routing:
            continue
        if lid in in_world:
            raise ValueError(f"link {lid!r} is a hospital/shelter spur: it is not in the routing graph, so failing it "
                             f"would change no route")
        raise ValueError(f"unknown link id {lid!r}: not a link of this world")


def multipliers(world: World, sc: SyntheticBridgeScenario) -> dict[str, float]:
    """link_id -> speed multiplier for every routing link: 0.0 for each named failure, 1.0 for all others.
    Flood-driven closures and graded slow-downs are absent by construction (no flood state is an input)."""
    validate_links(world, sc)
    failed = set(sc.failed_link_ids)
    return {l.link_id: (0.0 if l.link_id in failed else 1.0) for l in C.routing_links(world)}
