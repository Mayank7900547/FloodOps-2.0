"""Stage 4: TWO-FLEET ALLOCATION engine for HYPOTHETICAL, operator-entered scenarios (prototype; part of the OPTIMIZATION engine's own logic).

WHAT IT IS. The solver behind the dashboard's Resource Allocation tab. A scenario is a handful of zones, each with the people who can
be saved if the zone is served, the vehicles it needs from each FLEET (for example ambulances and fire brigades) and the minutes to
reach it, plus the size of every fleet and a response-time limit. It chooses which zones to serve, shows the resource ledger
(available, requested, allocated, remaining, shortfall) and explains the choice. Every input is typed by a person and is
HYPOTHETICAL; nothing here is predicted, measured or real, and every result says so. It does not read the world, the operational
state or any plan, and does not touch the flood workflow (`planning`, `repair`, `response`).

DECISION RULE (a zone is served whole or not at all; there is no partial coverage):
  1  maximize the people saved                           (the core objective: lives)
  2  then minimize the total travel minutes of served zones (x100, integers)
  3  then minimize the vehicles used, summed over fleets (minimal resources)
  4  then prefer serving the earlier-listed zones         (a fixed, deterministic tie-break)
A zone is NOT eligible if its minutes exceed the time limit, or if it needs more of any fleet than that whole fleet has.
Provisional (to be reviewed): vehicles of different fleets count one each in rule 3.

HOW IT SEARCHES. With at most MAX_ZONES zones the search is EXHAUSTIVE: every combination of eligible zones (2^n, vectorised) is scored
under the rule above, so the answer is exact and the number of combinations checked is reported. A staged CP-SAT model solves the same
problem independently and the two must agree; if they ever disagree the result is reported as a solver failure, never guessed.
"The thousands of simulated combinations" are therefore real, countable combinations, not a simulation.

EXPLANATION. Every statement in `explanation` is generated from the computed numbers (the ranking, the ledger and re-solves with a
zone forced in or a fleet enlarged). Nothing is hand-written about a particular scenario.

Not here: partial coverage, route search, travel times computed from a network, uncertainty, the flood workflow.
"""
from __future__ import annotations
from dataclasses import dataclass
from math import isfinite
import numpy as np
from ortools.sat.python import cp_model

LABEL = "HYPOTHETICAL (operator-entered scenario)"
MAX_ZONES = 16
MAX_FLEETS = 4
TOP_K = 5
EPS = 1e-9
TIME_LIMIT_S = 10.0
MAX_EXTRA_SEARCH = 60
ZONE_STATES = ("served", "over_time_limit", "needs_more_than_the_fleet", "not_chosen")
RULE = [
    "Maximize People Reached: serve the zones that reach the most people.",
    "If several plans save the same number of people, use the least total travel time.",
    "If still tied, use the fewest vehicles in total.",
    "If still tied, prefer the zones listed first.",
    "A zone is served whole or not at all. A zone is ruled out if it is over the time limit or needs more of a fleet than the whole fleet has.",
]


class ScenarioError(ValueError):
    """The entered scenario is not valid."""


@dataclass(frozen=True)
class Zone:
    name: str
    people: int                 # people who can be saved if this zone is served (entered)
    needs: tuple                # vehicles needed from each fleet, same order as Scenario.fleets (entered)
    minutes: float              # response time to reach the zone (entered)
    note: str = ""              # free-text display label only


@dataclass(frozen=True)
class Scenario:
    fleets: tuple               # ((name, available), ...)
    zones: tuple
    time_limit_min: float
    label: str = ""


def _isint(v):
    return isinstance(v, int) and not isinstance(v, bool)


def validate(s: Scenario) -> Scenario:
    if not isinstance(s.fleets, tuple) or not 1 <= len(s.fleets) <= MAX_FLEETS:
        raise ScenarioError(f"a scenario needs between 1 and {MAX_FLEETS} fleets")
    fn = [f[0] for f in s.fleets]
    if any(not isinstance(n, str) or not n.strip() for n in fn) or len(set(fn)) != len(fn):
        raise ScenarioError("fleet names must be distinct non-empty strings")
    if any(not _isint(f[1]) or f[1] < 0 for f in s.fleets):
        raise ScenarioError("every fleet size must be an integer >= 0")
    if not isinstance(s.zones, tuple) or not s.zones:
        raise ScenarioError("a scenario needs at least one zone")
    if len(s.zones) > MAX_ZONES:
        raise ScenarioError(f"at most {MAX_ZONES} zones are accepted")
    names = [z.name for z in s.zones]
    if any(not isinstance(n, str) or not n.strip() for n in names) or len(set(names)) != len(names):
        raise ScenarioError("zone names must be distinct non-empty strings")
    for z in s.zones:
        if not _isint(z.people) or z.people < 0:
            raise ScenarioError(f"{z.name}: people must be an integer >= 0")
        if not isinstance(z.needs, tuple) or len(z.needs) != len(s.fleets) or any(not _isint(v) or v < 0 for v in z.needs):
            raise ScenarioError(f"{z.name}: needs must be one integer >= 0 per fleet")
        if isinstance(z.minutes, bool) or not isinstance(z.minutes, (int, float)) or not isfinite(z.minutes) or z.minutes < 0:
            raise ScenarioError(f"{z.name}: minutes must be a finite number >= 0")
        if not isinstance(z.note, str):
            raise ScenarioError(f"{z.name}: note must be text")
    if isinstance(s.time_limit_min, bool) or not isinstance(s.time_limit_min, (int, float)) or not isfinite(s.time_limit_min) \
            or s.time_limit_min <= 0:
        raise ScenarioError("time_limit_min must be a finite number > 0")
    return s


def _m100(minutes: float) -> int:
    return int(round(minutes * 100))


def eligibility(s: Scenario) -> dict:
    """zone name -> None if eligible, else ('over_time_limit', None) or ('needs_more_than_the_fleet', fleet name)."""
    out = {}
    for z in s.zones:
        if z.minutes > s.time_limit_min + EPS:
            out[z.name] = ("over_time_limit", None)
            continue
        over = next((f[0] for f, n in zip(s.fleets, z.needs) if n > f[1]), None)
        out[z.name] = ("needs_more_than_the_fleet", over) if over else None
    return out


# ------------------------------------------------------------------------------------------------ the exhaustive search
class _Table:
    """Every combination (bitmask) of the eligible zones with its totals. Row i of every array is combination i."""

    def __init__(self, zones: list, fleets: tuple):
        n = len(zones)
        self.zones, self.n = zones, n
        masks = np.arange(1 << n, dtype=np.int64)
        self.masks = masks
        self.people = np.zeros(1 << n, dtype=np.int64)
        self.m100 = np.zeros(1 << n, dtype=np.int64)
        self.use = np.zeros((len(fleets), 1 << n), dtype=np.int64)
        self.weight = np.zeros(1 << n, dtype=np.int64)          # earlier-listed zones weigh more
        for i, z in enumerate(zones):
            bit = (masks >> i) & 1
            self.people += bit * z.people
            self.m100 += bit * _m100(z.minutes)
            for j in range(len(fleets)):
                self.use[j] += bit * z.needs[j]
            self.weight += bit * (1 << (n - 1 - i))
        self.vehicles = self.use.sum(axis=0)
        self.avail = np.array([f[1] for f in fleets], dtype=np.int64)
        self.feasible = (self.use <= self.avail[:, None]).all(axis=0)

    def ranked(self, avail=None, force_in: int | None = None):
        """Indices of feasible combinations, best first (people desc, minutes asc, vehicles asc, earlier zones)."""
        feas = self.feasible if avail is None else (self.use <= np.array(avail, dtype=np.int64)[:, None]).all(axis=0)
        if force_in is not None:
            feas = feas & (((self.masks >> force_in) & 1) == 1)
        idx = np.nonzero(feas)[0]
        if idx.size == 0:
            return idx
        order = np.lexsort((-self.weight[idx], self.vehicles[idx], self.m100[idx], -self.people[idx]))
        return idx[order]

    def key(self, i: int):
        return (int(self.people[i]), -int(self.m100[i]), -int(self.vehicles[i]), int(self.weight[i]))

    def names(self, i: int):
        return [z.name for k, z in enumerate(self.zones) if (int(i) >> k) & 1]


def _cp_sat_key(zones: list, fleets: tuple):
    """Independent solver of record check: staged CP-SAT, same four-level order. Returns the key tuple of the optimum."""
    n = len(zones)
    if n == 0:
        return (0, 0, 0, 0)

    def model():
        m = cp_model.CpModel()
        x = [m.NewBoolVar(f"x{i}") for i in range(n)]
        for j, f in enumerate(fleets):
            m.Add(sum(z.needs[j] * x[i] for i, z in enumerate(zones)) <= f[1])
        return m, x

    exprs = lambda x: (sum(z.people * x[i] for i, z in enumerate(zones)),
                       sum(_m100(z.minutes) * x[i] for i, z in enumerate(zones)),
                       sum(sum(z.needs) * x[i] for i, z in enumerate(zones)),
                       sum((1 << (n - 1 - i)) * x[i] for i in range(n)))
    fixed, key = [], []
    for stage, sense in enumerate((1, -1, -1, 1)):
        m, x = model()
        e = exprs(x)
        for k, v in fixed:
            m.Add(e[k] == v)
        (m.Maximize if sense == 1 else m.Minimize)(e[stage])
        sv = cp_model.CpSolver()
        sv.parameters.max_time_in_seconds = TIME_LIMIT_S
        sv.parameters.num_workers = 1
        st = sv.Solve(m)
        if st != cp_model.OPTIMAL:
            return None
        v = int(round(sv.ObjectiveValue()))
        fixed.append((stage, v))
        key.append(v)
    return (key[0], -key[1], -key[2], key[3])


# ------------------------------------------------------------------------------------------------ the result
def _pp(x):
    return f"{x:g}"


def _plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _d(fleet: str) -> str:
    return fleet.replace("_", " ")


def solve(s: Scenario) -> dict:
    """Solve a scenario and return the full, JSON-friendly result (see `RULE` for the decision rule)."""
    validate(s)
    elig = eligibility(s)
    el = [z for z in s.zones if elig[z.name] is None]
    fleets = s.fleets
    fnames = [f[0] for f in fleets]
    tab = _Table(el, fleets)
    order = tab.ranked()
    best = int(order[0])                      # the empty combination is always feasible, so this exists
    status = "solved_optimal"
    ck = _cp_sat_key(el, fleets)
    if ck is None or ck != tab.key(best):
        status = "solver_failure"             # the two methods must agree; never report a guess
    chosen = set(tab.names(best))
    by = {z.name: z for z in s.zones}
    served = [z for z in s.zones if z.name in chosen]
    total_people = sum(z.people for z in s.zones)
    saved = sum(z.people for z in served)
    used = [sum(z.needs[j] for z in served) for j in range(len(fleets))]

    def plan_row(i, rank):
        return dict(rank=rank, zones=tab.names(i), people_saved=int(tab.people[i]), minutes_total=round(int(tab.m100[i]) / 100, 2),
                    vehicles={fn: int(tab.use[j, i]) for j, fn in enumerate(fnames)}, vehicles_total=int(tab.vehicles[i]),
                    people_gap=int(tab.people[best] - tab.people[i]))
    ranking = [plan_row(int(i), r + 1) for r, i in enumerate(order[:TOP_K])]

    # ledger: one shared pool of vehicles per fleet; the same numbers serve manual entry and the optimizer output
    ledger = []
    for j, (fn, av) in enumerate(fleets):
        req_all = sum(z.needs[j] for z in s.zones)
        ledger.append(dict(fleet=fn, available=av, requested_all=req_all, requested_eligible=sum(z.needs[j] for z in el), allocated=used[j],
                           remaining=av - used[j], utilization=(used[j] / av if av else None), shortfall=max(0, req_all - av),
                           request_exceeds_fleet=req_all > av))

    # why each zone was or was not served
    zrows, facts = [], []
    for z in s.zones:
        e = elig[z.name]
        row = dict(name=z.name, people=z.people, needs={fn: z.needs[j] for j, fn in enumerate(fnames)}, minutes=z.minutes, note=z.note)
        if z.name in chosen:
            row.update(state="served", why=f"served: {z.people} people for {', '.join(f'{z.needs[j]} {_d(fnames[j])}' for j in range(len(fleets)) if z.needs[j]) or 'no vehicles'}, {_pp(z.minutes)} min")
        elif e is not None and e[0] == "over_time_limit":
            row.update(state="over_time_limit", why=f"cannot be served: {_pp(z.minutes)} min is over the {_pp(s.time_limit_min)} min limit")
        elif e is not None:
            row.update(state="needs_more_than_the_fleet", why=f"cannot be served: needs {z.needs[fnames.index(e[1])]} {_d(e[1])}, the whole fleet has {fleets[fnames.index(e[1])][1]}")
        else:
            k = next(i for i, q in enumerate(el) if q.name == z.name)
            alt = tab.ranked(force_in=k)
            ai = int(alt[0]) if alt.size else None
            if ai is None:
                row.update(state="not_chosen", why="no plan can include this zone", alternative=None)
            else:
                gap = int(tab.people[best] - tab.people[ai])
                dropped = [n for n in chosen if n not in tab.names(ai)]
                if gap > 0:
                    why = f"serving it too is possible only by dropping {', '.join(dropped) if dropped else 'nothing'}, which reaches {gap} fewer people overall"
                else:
                    kb, ka = tab.key(best), tab.key(ai)
                    lvl = next(t for t in range(4) if kb[t] != ka[t])
                    why = "a plan that includes it reaches the same number of people but " + ("takes more travel time" if lvl == 1 else "uses more vehicles" if lvl == 2 else "ranks later by the zone-order tie-break")
                row.update(state="not_chosen", why=why, alternative=dict(zones=tab.names(ai), people_saved=int(tab.people[ai]), people_gap=gap))
        zrows.append(row)

    # explanation facts, all generated from the numbers above
    facts.append(dict(topic="objective", text=f"The chosen plan serves {_plural(len(served), 'zone')} and reaches {saved} of {total_people} people; {total_people - saved} are not reached.",
                      data=dict(saved=saved, total=total_people)))
    for r in zrows:
        if r["state"] != "served":
            facts.append(dict(topic="zone", zone=r["name"], text=f"{r['name']}: {r['why']}.", data=dict(state=r["state"])))
    for L in ledger:
        blocked = [r["name"] for r in zrows if r["state"] == "not_chosen" and by[r["name"]].needs[fnames.index(L["fleet"])] > L["remaining"]]
        txt = f"{_d(L['fleet'])}: {L['allocated']} of {L['available']} used, {L['remaining']} left."
        if blocked:
            txt += f" {', '.join(blocked)} could not be added because only {L['remaining']} {_d(L['fleet'])} are left."
        facts.append(dict(topic="fleet", fleet=L["fleet"], text=txt, data=dict(blocked=blocked)))
    # a bigger fleet can also unlock a zone that needs more than today's whole fleet, so this search uses every zone inside the time limit
    time_ok = [z for z in s.zones if z.minutes <= s.time_limit_min + EPS]
    tab_t = _Table(time_ok, fleets) if len(time_ok) > len(el) else tab
    for j, (fn, av) in enumerate(fleets):
        gained = None
        for extra in range(1, MAX_EXTRA_SEARCH + 1):
            av2 = [f[1] + (extra if q == j else 0) for q, f in enumerate(fleets)]
            o2 = tab_t.ranked(avail=av2)
            if o2.size and int(tab_t.people[o2[0]]) > saved:
                gained = (extra, int(tab_t.people[o2[0]]) - saved)
                break
        if gained:
            facts.append(dict(topic="marginal", fleet=fn, text=f"Adding {gained[0]} to the {_d(fn)} fleet would reach {gained[1]} more people.", data=dict(extra=gained[0], gain=gained[1])))
        else:
            facts.append(dict(topic="marginal", fleet=fn, text=f"A bigger {_d(fn)} fleet would not reach more people in this scenario (up to {MAX_EXTRA_SEARCH} more tried).", data=dict(extra=None, gain=0)))
    if len(ranking) > 1:
        a, b = ranking[0], ranking[1]
        facts.append(dict(topic="runner_up", text=f"The next-best plan serves {', '.join(b['zones']) or 'no zone'} and reaches {b['people_saved']} people"
                          + (f" ({b['people_gap']} fewer)." if b["people_gap"] else f" (the same number); it loses on {'travel time' if b['minutes_total'] > a['minutes_total'] else 'vehicles used' if b['vehicles_total'] > a['vehicles_total'] else 'zone order'}."),
                          data=dict(people_gap=b["people_gap"])))
    if served:
        ppv = sorted(((z.people / max(1, sum(z.needs)), z.name) for z in served), reverse=True)
        facts.append(dict(topic="priority", text="People reached per vehicle in the served zones: " + ", ".join(f"{n} {v:.1f}" for v, n in ppv) + ".", data=dict(order=[n for _, n in ppv])))

    ok_all = all(not L["request_exceeds_fleet"] for L in ledger) and not any(r["state"] != "served" for r in zrows)
    return dict(
        label=LABEL, scenario=as_dict(s), status=status, rule=RULE,
        search=dict(eligible_zones=len(el), combinations_checked=1 << len(el), feasible_combinations=int(tab.feasible.sum()), method="exhaustive, cross-checked with CP-SAT"),
        chosen=dict(zones=[z.name for z in served], people_saved=saved, people_total=total_people, people_unserved=total_people - saved,
                    minutes_total=round(sum(z.minutes for z in served), 2), minutes_avg=round(sum(z.minutes for z in served) / len(served), 2) if served else None,
                    minutes_max=max((z.minutes for z in served), default=None), vehicles={fn: used[j] for j, fn in enumerate(fnames)}, vehicles_total=sum(used)),
        ledger=ledger, zones=zrows, ranking=ranking, explanation=facts,
        request_fully_met=ok_all)


# ------------------------------------------------------------------------------------------------ input and output as plain data
def as_dict(s: Scenario) -> dict:
    fn = [f[0] for f in s.fleets]
    return dict(label=s.label, fleets={n: a for n, a in s.fleets}, time_limit_min=s.time_limit_min,
                zones=[dict(name=z.name, people=z.people, needs={fn[j]: z.needs[j] for j in range(len(fn))}, minutes=z.minutes, note=z.note) for z in s.zones])


def from_dict(d: dict) -> Scenario:
    """Build a Scenario from plain data (for example JSON from the page). Raises ScenarioError on anything malformed."""
    if not isinstance(d, dict):
        raise ScenarioError("the scenario must be an object")
    fl = d.get("fleets")
    if not isinstance(fl, dict) or not fl:
        raise ScenarioError("'fleets' must be an object of fleet name -> size")
    fleets = tuple((k, v) for k, v in fl.items())
    zs = d.get("zones")
    if not isinstance(zs, list):
        raise ScenarioError("'zones' must be a list")
    zones = []
    for z in zs:
        if not isinstance(z, dict):
            raise ScenarioError("every zone must be an object")
        nd = z.get("needs", {})
        if not isinstance(nd, dict) or any(k not in fl for k in nd):
            raise ScenarioError(f"{z.get('name')}: 'needs' must be an object over the scenario's fleets")
        zones.append(Zone(name=z.get("name"), people=z.get("people"), needs=tuple(nd.get(k, 0) for k in fl), minutes=z.get("minutes"), note=z.get("note", "")))
    return validate(Scenario(fleets=fleets, zones=tuple(zones), time_limit_min=d.get("time_limit_min"), label=str(d.get("label", ""))))


def what_changed(before: dict, after: dict) -> dict:
    """Plain comparison of two results of `solve`."""
    b, a = set(before["chosen"]["zones"]), set(after["chosen"]["zones"])
    dp = after["chosen"]["people_saved"] - before["chosen"]["people_saved"]
    dv = after["chosen"]["vehicles_total"] - before["chosen"]["vehicles_total"]
    parts = []
    if a - b:
        parts.append(f"now serves {', '.join(sorted(a - b))}")
    if b - a:
        parts.append(f"no longer serves {', '.join(sorted(b - a))}")
    return dict(summary="; ".join(parts) if parts else "the same zones are served",
                gained=sorted(a - b), lost=sorted(b - a), people_saved_change=dp, vehicles_total_change=dv)


# ------------------------------------------------------------------------------------------------ the six preset scenarios
# HYPOTHETICAL demonstration inputs, written down BEFORE the optimizer was run on them. Each row is (people who can be saved,
# ambulances needed, fire brigades needed, minutes to reach). They are not ML output and not data about any real zone.
PRESET_SOURCE = "SYNTHETIC SCENARIO INPUT — PRECONFIGURED ML-PREDICTION DEMONSTRATION"
MANUAL_SOURCE = "MANUALLY SUPPLIED SCENARIO — NOT AN ML PREDICTION"
FLEETS_DEFAULT = (("ambulances", 40), ("fire_brigades", 60))
PRESETS = [
    dict(key="S1", situation='A localized flooding incident concentrates demand in {Z2}. The other five zones have comparatively lighter demand. The fleets are large enough to serve every zone.', context='All six zones are affected.', title="Localized flooding", fleets=FLEETS_DEFAULT, time_limit_min=20,
         blurb="One zone is badly hit, the rest lightly. The fleets are large enough to serve every zone.",
         rows=[(12, 1, 2, 10), (58, 6, 8, 14), (9, 1, 1, 12), (15, 2, 2, 13), (6, 1, 1, 15), (10, 1, 2, 11)]),
    dict(key="S2", situation='Two major demand concentrations need different kinds of resource: {Z2} needs ambulances only and {Z4} needs fire brigades only. The other four zones have smaller mixed requirements. This is why two separately constrained fleets are needed rather than one generic pool.', context='', title="Two-zone emergency", fleets=FLEETS_DEFAULT, time_limit_min=20,
         blurb="One zone needs ambulances only, another needs fire brigades only. Two different fleets are drawn on at once.",
         rows=[(8, 2, 2, 12), (46, 20, 0, 15), (5, 1, 1, 14), (37, 0, 30, 18), (6, 1, 2, 16), (4, 1, 1, 13)]),
    dict(key="S3", situation='Flooding affects all six zones at the same time and demand escalates across the whole operational area. The total ambulance request is slightly above the ambulance fleet, so not every zone can be served in full.', context='', title="Multi-zone escalation", fleets=FLEETS_DEFAULT, time_limit_min=20,
         blurb="Every zone is hit and the requests add up to slightly more ambulances than exist, so one zone has to wait.",
         rows=[(58, 6, 8, 14), (142, 10, 12, 18), (35, 6, 4, 16), (96, 8, 10, 17), (42, 5, 4, 15), (61, 6, 6, 16)]),
    dict(key="S4", situation='A simulated access disruption raises the estimated response times to two major zones, {Z2} and {Z4}. The solver represents the disruption only through those response times.', context='Hospital closure, hospital capacity and road closure are NOT modelled. The disruption is expressed only through the estimated response times, which are inputs.', title="Hospital access disruption", fleets=FLEETS_DEFAULT, time_limit_min=20,
         blurb="Two of the larger zones have response times over the 20 minute limit (an input; no closure is modelled).",
         rows=[(40, 4, 5, 12), (90, 8, 9, 24), (30, 5, 3, 14), (70, 7, 8, 22), (25, 3, 3, 16), (50, 5, 6, 15)]),
    dict(key="S5", situation='All six zones have substantial rescue needs, and fire brigade demand is far higher than ambulance demand. The fire brigade fleet is the main bottleneck.', context='', title="High-demand rescue", fleets=FLEETS_DEFAULT, time_limit_min=20,
         blurb="Rescue needs are heavy on fire brigades. Ambulances are plentiful, fire brigades are the limit.",
         rows=[(60, 4, 24, 15), (150, 6, 36, 18), (45, 3, 18, 14), (110, 5, 30, 17), (38, 3, 15, 16), (75, 4, 20, 16)]),
    dict(key="S6", situation='A citywide emergency affects all six zones at once. Both fleets receive requests above what they hold, so the optimizer has to trade zones off while respecting both fleet limits.', context='', title="Citywide emergency", fleets=FLEETS_DEFAULT, time_limit_min=20,
         blurb="All six zones have large needs and both fleets fall short, so the optimizer must trade zones off.",
         rows=[(80, 8, 10, 14), (160, 12, 14, 18), (55, 7, 8, 16), (120, 10, 12, 17), (65, 8, 9, 15), (90, 9, 11, 16)]),
]


def preset_scenario(p: dict, zone_names) -> Scenario:
    names = list(zone_names)
    if len(names) != len(p["rows"]):
        raise ScenarioError("a preset needs one zone name per row")
    return validate(Scenario(fleets=p["fleets"], time_limit_min=p["time_limit_min"], label=f"{p['key']} {p['title']}",
                             zones=tuple(Zone(n, r[0], (r[1], r[2]), r[3]) for n, r in zip(names, p["rows"]))))
