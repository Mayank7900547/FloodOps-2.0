"""Stage 4: WHAT-IF engine for HYPOTHETICAL, user-entered scenarios (prototype; part of the OPTIMIZATION engine's own decision logic).

WHAT IT IS. A small, exact solver for scenarios a person types in: a handful of zones, each with the people to save, the units it needs
and the minutes it takes to reach, plus ONE pool of interchangeable response units and a service-time limit. It answers "what would
the optimizer pick, and why?" and "what changes if a zone's need or the pool changes?". Every input is entered by the user and is
HYPOTHETICAL; nothing here is predicted, measured or real, and every result says so. It does not read the world, the operational
state or any plan, and it does not touch the planners used by the flood workflow (`planning`, `repair`, `response`).

DECISION RULE (mirrors the allocator's lexicographic order in `allocation.py`; a zone is served whole or not at all):
  1  maximize the people saved                      (the core objective: lives)
  2  then minimize the total travel minutes         (x100, integers)
  3  then minimize the units used                   (minimal resources)
  4  then prefer serving the earlier-named zones    (a fixed, deterministic tie-break; zones are ordered by name)
A zone is NOT eligible if its minutes exceed the time limit, or if it needs more units than the whole pool has. Units are one
interchangeable pool: a note such as "ambulances" is a display label only and does not create a second pool.

EXPLANATION. For every zone the result says why it was or was not served. For an eligible zone that was not served, it reports the
best plan that WOULD include it (computed by the same solver with that zone forced in) and how many people that plan saves compared
with the chosen one. CP-SAT is the solver of record (staged, one objective per stage); `brute_force` is an independent oracle used by
the tests. Up to 30 zones are accepted.

Not here: unit types as separate pools, route search, travel times computed from a network, uncertainty, the flood workflow.
"""
from __future__ import annotations
from dataclasses import dataclass
from itertools import product
from math import isfinite
from ortools.sat.python import cp_model

LABEL = "HYPOTHETICAL (user-entered scenario)"
MAX_ZONES = 30
EPS = 1e-9
TIME_LIMIT_S = 10.0
STATUSES = ("solved_optimal", "solved_feasible", "solver_failure")
ZONE_STATES = ("served", "over_time_limit", "needs_more_units_than_the_pool", "not_chosen")


class ScenarioError(ValueError):
    """The entered scenario is not valid."""


@dataclass(frozen=True)
class WhatIfZone:
    name: str
    people: int                 # people to save in this zone (entered)
    units_needed: int           # units the zone needs to be served (entered)
    minutes: float              # response time to reach the zone (entered)
    note: str = ""              # free-text display label only (for example "ambulances"); not a second pool


@dataclass(frozen=True)
class WhatIfScenario:
    zones: tuple
    units_available: int
    time_limit_min: float
    label: str = ""


def validate(s: WhatIfScenario) -> WhatIfScenario:
    if not isinstance(s.zones, tuple) or not s.zones:
        raise ScenarioError("a scenario needs at least one zone (as a tuple)")
    if len(s.zones) > MAX_ZONES:
        raise ScenarioError(f"at most {MAX_ZONES} zones are accepted")
    names = [z.name for z in s.zones]
    if any(not isinstance(n, str) or not n.strip() for n in names) or len(set(names)) != len(names):
        raise ScenarioError("zone names must be distinct non-empty strings")
    for z in s.zones:
        for f, v in (("people", z.people), ("units_needed", z.units_needed)):
            if isinstance(v, bool) or not isinstance(v, int):
                raise ScenarioError(f"{z.name}: {f} must be an integer")
        if z.people < 0 or z.units_needed < 1:
            raise ScenarioError(f"{z.name}: people must be >= 0 and units_needed >= 1")
        if isinstance(z.minutes, bool) or not isinstance(z.minutes, (int, float)) or not isfinite(z.minutes) or z.minutes < 0:
            raise ScenarioError(f"{z.name}: minutes must be a finite number >= 0")
    if isinstance(s.units_available, bool) or not isinstance(s.units_available, int) or s.units_available < 0:
        raise ScenarioError("units_available must be an integer >= 0")
    if isinstance(s.time_limit_min, bool) or not isinstance(s.time_limit_min, (int, float)) or not isfinite(s.time_limit_min) \
            or s.time_limit_min <= 0:
        raise ScenarioError("time_limit_min must be a finite number > 0")
    return s


def _m100(minutes: float) -> int:
    return int(round(minutes * 100))


def eligibility(s: WhatIfScenario) -> dict:
    """name -> None if eligible, else a ZONE_STATES reason."""
    out = {}
    for z in s.zones:
        if z.minutes > s.time_limit_min + EPS:
            out[z.name] = "over_time_limit"
        elif z.units_needed > s.units_available:
            out[z.name] = "needs_more_units_than_the_pool"
        else:
            out[z.name] = None
    return out


def _key(chosen: set, zones: list):
    """Score of a plan (higher is better): people, -minutes, -units, then the served-indicator vector in name order."""
    by = {z.name: z for z in zones}
    return (sum(by[n].people for n in chosen), -sum(_m100(by[n].minutes) for n in chosen),
            -sum(by[n].units_needed for n in chosen), tuple(1 if z.name in chosen else 0 for z in zones))


def brute_force(s: WhatIfScenario, force_in: str | None = None):
    """Independent oracle: (best key, chosen names) over every subset of eligible zones, or None if the forced zone cannot fit."""
    elig = eligibility(s)
    zones = sorted([z for z in s.zones if elig[z.name] is None], key=lambda z: z.name)
    best = None
    for pick in product((0, 1), repeat=len(zones)):
        chosen = {z.name for z, p in zip(zones, pick) if p}
        if force_in is not None and force_in not in chosen:
            continue
        if sum(z.units_needed for z in zones if z.name in chosen) > s.units_available:
            continue
        k = _key(chosen, zones)
        if best is None or k > best[0]:
            best = (k, chosen)
    return best


def _optimize(s: WhatIfScenario, force_in: str | None = None):
    """(status, chosen names) by staged CP-SAT. force_in = a zone that must be served (None if it cannot fit)."""
    elig = eligibility(s)
    zones = sorted([z for z in s.zones if elig[z.name] is None], key=lambda z: z.name)
    if not zones:
        return "solved_optimal", set()
    m = cp_model.CpModel()
    x = {z.name: m.NewBoolVar(f"x_{i}") for i, z in enumerate(zones)}
    m.Add(sum(z.units_needed * x[z.name] for z in zones) <= s.units_available)
    if force_in is not None:
        m.Add(x[force_in] == 1)
    n = len(zones)
    stages = [
        ("max", sum(z.people * x[z.name] for z in zones)),
        ("min", sum(_m100(z.minutes) * x[z.name] for z in zones)),
        ("min", sum(z.units_needed * x[z.name] for z in zones)),
        ("max", sum((1 << (n - 1 - i)) * x[z.name] for i, z in enumerate(zones))),     # earlier-named zones first, lexicographically
    ]
    optimal = True
    sol = None
    for sense, expr in stages:
        (m.Maximize if sense == "max" else m.Minimize)(expr)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = TIME_LIMIT_S
        solver.parameters.num_workers = 1
        solver.parameters.random_seed = 0
        st = solver.Solve(m)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return "solver_failure", set()
        optimal = optimal and st == cp_model.OPTIMAL
        sol = {z.name for z in zones if solver.Value(x[z.name]) == 1}
        value = int(round(solver.ObjectiveValue()))
        m.Add(expr == value)                                           # fix this stage's optimum before the next stage
    return ("solved_optimal" if optimal else "solved_feasible"), sol


@dataclass(frozen=True)
class WhatIfResult:
    scenario: WhatIfScenario
    status: str
    served: tuple                   # zone names, in name order
    zone_state: dict                # name -> ZONE_STATES
    people_total: int
    people_saved: int
    people_left: int
    units_available: int
    units_used: int
    units_idle: int
    total_minutes: float
    why: dict                       # name -> plain-language reason (every zone)
    alternatives: dict              # name -> {"people_saved": int, "units_used": int} of the best plan forcing that zone in; absent if impossible

    def as_dict(self) -> dict:
        s = self.scenario
        return dict(label=LABEL, scenario_label=s.label, status=self.status,
                    units=dict(available=self.units_available, used=self.units_used, idle=self.units_idle),
                    people=dict(total=self.people_total, saved=self.people_saved, left=self.people_left),
                    time_limit_min=s.time_limit_min, total_minutes=self.total_minutes, served=list(self.served),
                    zones=[dict(name=z.name, people=z.people, units_needed=z.units_needed, minutes=z.minutes, note=z.note,
                                state=self.zone_state[z.name], why=self.why[z.name],
                                best_plan_including_it=self.alternatives.get(z.name)) for z in s.zones],
                    rule=["maximize people saved", "then minimize total minutes", "then minimize units used",
                          "then prefer earlier-named zones"],
                    note="every number is entered by the user; nothing here is predicted or real")


def solve_whatif(s: WhatIfScenario) -> WhatIfResult:
    validate(s)
    elig = eligibility(s)
    status, chosen = _optimize(s)
    by = {z.name: z for z in s.zones}
    ordered = sorted(s.zones, key=lambda z: z.name)
    served = tuple(z.name for z in ordered if z.name in chosen)
    saved = sum(by[n].people for n in served)
    used = sum(by[n].units_needed for n in served)
    state, why, alts = {}, {}, {}
    for z in s.zones:
        if z.name in chosen:
            state[z.name] = "served"
            why[z.name] = f"served: {z.people} people for {z.units_needed} unit(s), {z.minutes:g} min"
        elif elig[z.name] == "over_time_limit":
            state[z.name] = "over_time_limit"
            why[z.name] = f"cannot be served: {z.minutes:g} min is over the {s.time_limit_min:g} min limit"
        elif elig[z.name] == "needs_more_units_than_the_pool":
            state[z.name] = "needs_more_units_than_the_pool"
            why[z.name] = f"cannot be served: needs {z.units_needed} units but the whole pool is {s.units_available}"
        else:
            state[z.name] = "not_chosen"
            st2, with_z = _optimize(s, force_in=z.name)
            if st2 == "solver_failure" or not with_z:
                why[z.name] = "not chosen: no plan within the pool can include it"
            else:
                p2 = sum(by[n].people for n in with_z)
                u2 = sum(by[n].units_needed for n in with_z)
                alts[z.name] = dict(people_saved=p2, units_used=u2, zones=sorted(with_z))
                if p2 < saved:
                    why[z.name] = (f"not chosen: the best plan that includes it saves {p2} people with {u2} unit(s); "
                                   f"the chosen plan saves {saved}")
                else:
                    why[z.name] = (f"not chosen: a plan including it also saves {p2} people, but the chosen plan is better on "
                                   f"travel time, then units, then name order")
    total = sum(z.people for z in s.zones)
    return WhatIfResult(s, status, served, state, total, saved, total - saved, s.units_available, used,
                        s.units_available - used, round(sum(by[n].minutes for n in served), 4), why, alts)


def what_changed(before: WhatIfResult, after: WhatIfResult) -> dict:
    """Plain comparison of two results: which zones were added or dropped, and the change in people saved and units used."""
    b, a = set(before.served), set(after.served)
    changes = []
    for n in sorted(a - b):
        changes.append(f"{n} is now served")
    for n in sorted(b - a):
        changes.append(f"{n} is no longer served")
    if not changes:
        changes.append("the same zones are served")
    return dict(added=sorted(a - b), dropped=sorted(b - a), people_saved_change=after.people_saved - before.people_saved,
                units_used_change=after.units_used - before.units_used, summary="; ".join(changes))


def from_dict(d: dict) -> WhatIfScenario:
    """Build a scenario from plain JSON (for the app); every field is validated by `validate`."""
    try:
        zones = tuple(WhatIfZone(str(z["name"]).strip(), z["people"], z["units_needed"], z["minutes"], str(z.get("note", "")))
                      for z in d["zones"])
        return validate(WhatIfScenario(zones, d["units_available"], d["time_limit_min"], str(d.get("label", ""))))
    except (KeyError, TypeError) as e:
        raise ScenarioError(f"incomplete scenario: {e!r}") from None
