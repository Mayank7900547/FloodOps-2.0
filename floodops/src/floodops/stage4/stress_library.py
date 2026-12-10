"""Stage 4 stress library (approved definition, 2026-12-06).

The library is every NON-SPUR link of the world (neither end is a hospital or shelter node) minus links
already closed by flood in the scenario. With no closures that is 16 links: 14 existing links plus the 2
synthetic detours. It is defined from the world and the closed-link set ONLY, never from a plan, so the same
library is used for both plans by construction.

The two detours are SYNTHETIC / PROVISIONAL links (Stage 1 provisional defaults P1-P3), not real mapped roads.
Metric B is reported over all links in the library AND, separately, over the existing (non-detour) links as a
sensitivity breakdown.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Iterable, Mapping

from .. import geography as geo

SPUR_NODE_KINDS = ("hospital", "shelter")
DETOUR_LABEL = "SYNTHETIC / PROVISIONAL detour (Stage 1 default P1-P3); not a real mapped road"
LIBRARY_SIZE_NO_CLOSURES = 16        # 14 existing + 2 synthetic detours, recomputed from the world in tests


@dataclass(frozen=True)
class StressLink:
    link_id: str
    kind: str            # "existing" | "detour"
    length_km: float
    road: str
    label: str           # "" for existing links, DETOUR_LABEL for detours


def is_spur(link) -> bool:
    """Hospital/shelter spur link (a leaf that cannot shorten any depot-to-zone route). Single definition: the
    routing graph (closure.py) and the stress library both use it."""
    return (geo.NODES[link.a]["kind"] in SPUR_NODE_KINDS) or (geo.NODES[link.b]["kind"] in SPUR_NODE_KINDS)


def stress_library(world, closed_link_ids: Iterable[str] = ()) -> tuple[StressLink, ...]:
    """Fixed, ordered (world.links order) library for one scenario. Takes no plan argument on purpose."""
    closed = frozenset(closed_link_ids)
    return tuple(
        StressLink(l.link_id, l.kind, l.length_km, l.road, DETOUR_LABEL if l.kind == "detour" else "")
        for l in world.links
        if not is_spur(l) and l.link_id not in closed)


def non_detour_links(library: Iterable[StressLink]) -> tuple[StressLink, ...]:
    """The existing (non-detour) links: the sensitivity breakdown."""
    return tuple(s for s in library if s.kind == "existing")


def pair_valid_cases(cov_a: Mapping[str, float | None], cov_b: Mapping[str, float | None]):
    """A case whose evaluation failed technically (None) for EITHER plan is excluded for BOTH. A low coverage
    (including 0.0 from a broken route) is a valid outcome and is kept."""
    bad = {k for k in cov_a if cov_a[k] is None or cov_b.get(k) is None}
    return ({k: (None if k in bad else v) for k, v in cov_a.items()},
            {k: (None if k in bad else v) for k, v in cov_b.items()})


def metric_b_breakdown(coverage_by_link: Mapping[str, float | None], library: Iterable[StressLink]) -> dict:
    """Metric B = mean coverage over valid stress cases. Reported for all library links and, separately, for the
    existing (non-detour) links. Denominators are always reported; with zero valid cases the mean is None
    (not computable), never 0."""
    lib = tuple(library)
    ids = {s.link_id for s in lib}
    if set(coverage_by_link) != ids:
        raise ValueError("coverage must be given for exactly the library links")
    def part(links):
        vals = [coverage_by_link[s.link_id] for s in links]
        valid = [v for v in vals if v is not None]
        return {"mean": (sum(valid) / len(valid)) if valid else None, "valid": len(valid),
                "library_size": len(vals), "excluded": len(vals) - len(valid)}
    return {"all_links": part(lib), "existing_links_only": part(non_detour_links(lib)),
            "detours_in_library": sum(1 for s in lib if s.kind == "detour")}
