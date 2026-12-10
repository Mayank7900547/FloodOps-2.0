"""
Provenance for every simulated FloodOps object and output.

FloodOps 2.0 is a hackathon prototype running on SIMULATED data. Every
object the world layer creates (zones, facilities, depot, resources, road
links, drain segments, failure links) and every output derived from it
(graph, summaries, reports) carries a `Provenance` record so it can never
be mistaken for real emergency-response data:

  tag        always "SIMULATED" (construction fails for anything else)
  seed       the integer seed the generating run was given
  generator  dotted name of the code that produced the object
  basis      short plain-language statement of what is real vs. modeled

`provenance` is a required field on every model class (no default), so an
object cannot be built without one.
"""

from __future__ import annotations
from dataclasses import dataclass, asdict

SIMULATED_TAG = "SIMULATED"

BANNER = (
    "*** SIMULATED DATA -- FloodOps 2.0 hackathon prototype. "
    "Not real emergency-response data; not for operational use. ***"
)


@dataclass(frozen=True)
class Provenance:
    seed: int
    generator: str
    basis: str
    tag: str = SIMULATED_TAG

    def __post_init__(self):
        if self.tag != SIMULATED_TAG:
            raise ValueError(
                f"Provenance.tag must be {SIMULATED_TAG!r}; FloodOps only "
                f"carries simulated data (got {self.tag!r})."
            )
        if isinstance(self.seed, bool) or not isinstance(self.seed, int):
            raise TypeError("Provenance.seed must be an int")
        if not self.generator:
            raise ValueError("Provenance.generator must be non-empty")
        if not self.basis:
            raise ValueError("Provenance.basis must be non-empty")

    def as_dict(self) -> dict:
        return asdict(self)


def has_provenance(obj) -> bool:
    """True iff `obj` (a model object, or a dict-like with a 'provenance'
    entry) carries a valid SIMULATED Provenance."""
    p = obj.get("provenance") if isinstance(obj, dict) else getattr(obj, "provenance", None)
    if isinstance(p, dict):
        p = Provenance(**p)
    return isinstance(p, Provenance) and p.tag == SIMULATED_TAG
