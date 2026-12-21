"""APPROXIMATE people layer for the dashboard (SYNTHETIC / prototype). Not census data for these zones and not a forecast of casualties.

  zone population   = ward K/E population x (zone density index / sum of density indices)      (a split by the world's own density index)
  people at risk    = zone population x the ML flood-severity estimate for that zone            (severity treated as the share affected)
  people reached    = people at risk in the zones the plan in force serves                      (a zone is served whole or not at all)

The ward figure is the BMC (MCGM) wardwise mid-2023 estimate for ward K/E. The whole ward is larger than the six zones, so the split is
only an approximation. Treating the ML severity index as a share of people is a modelling assumption (provisional), not a measured link.
"""
from __future__ import annotations

WARD_POPULATION = 861_762
SOURCE = "BMC (MCGM) wardwise population, ward K/E, mid-year 2023 estimate: 8,61,762"
LABEL = "APPROXIMATE: ward population split by the density index; people at risk = zone population x ML severity (assumption)"


def zone_population(world, ward_population: int = WARD_POPULATION) -> dict:
    """zone_id -> approximate population; the parts add up exactly to the ward figure."""
    dens = {z.zone_id: float(z.population_density) for z in world.zones}
    tot = sum(dens.values())
    pop = {k: int(ward_population * v / tot) for k, v in dens.items()}
    pop[max(dens, key=lambda k: (dens[k], k))] += ward_population - sum(pop.values())
    return pop


def people_at_risk(population: int, severity) -> int | None:
    return None if severity is None else int(round(population * min(1.0, max(0.0, float(severity)))))
