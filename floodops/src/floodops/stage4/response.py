"""Stage 4: the OPTIMIZATION WORKFLOW (`respond`) that READS the operational state (SYNTHETIC; prototype; merged from the other session's bundle and adapted to this chain's Part 2 API).

This is the optimization engine's own decision step. The adaptation engine only updates the state and notifies; it never calls
this module. `respond(world, state, settings, prior)` is a function of the state and the optimizer's own previous Response, and
can be called with or without adaptation. It never changes the state.

DECISION ORDER (every rule uses something that already exists; no new selection criterion is introduced)
 1. Inputs. Needs ML demand for EVERY zone and observed units in the state; otherwise `waiting_for_inputs`, nothing is planned.
 2. Network. Built from CONFIRMED failures only (`closure.effective_graph`); a prediction never closes a road. No depot access
    (`closure.depot_has_access`) -> `no_access`; the prior plan is kept but marked not valid. Never an invented plan.
 3. Unchanged. Same confirmed failures, units and demand as the prior response -> keep the plan, say why.
 4. Still valid. Every prior assignment is valid on the new network (`sequence_checks.assignment_valid`) and its units fit -> keep.
 5. Prepared contingency. If the prior response PREPARED a plan for exactly the failure set now confirmed, re-check it on the real
    network and activate it. Otherwise:
 6. Choose by the confirmed state, with the existing planners:
      no failures                                    -> Plan A            (`planning.plan_coverage_max`)
      prior active is Plan A and one failure         -> Adapted Plan A    (`repair.repair_plan_a`, rule R-A, unchanged)
      otherwise                                      -> Plan B Part 1 (`plan_coverage_max`) and Plan B Part 2
                                                        (`planning.plan_b_part2_on`), evaluated by `stress_eval` and selected by
                                                        the agreed rule `stress_eval.compare_part2_to_part1` (within 2 pp of
                                                        Part 1's baseline, Metric B better by more than 0.5 pp).
 7. Contingency preparation (ML or any source says a link is LIKELY to fail). For each predicted link risk at or above
    `settings.risk_threshold`, the optimizer builds a HYPOTHETICAL network (confirmed failures plus that link), asks whether the
    active plan survives it, and if not prepares a replacement with the same rules. A prepared plan is stored, labelled as
    prepared for a PREDICTED event, and never becomes active until the failure is CONFIRMED. A predicted event is never treated
    as confirmed.

Gates G1, G3, G4 and G5 are not defined in the contract and are reported "not evaluated". The risk threshold is ONE provisional,
simulated constant (`RISK_THRESHOLD`), not derived from data, never tuned against results; `None` switches preparation off.
Demand is a simulated index, not people.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from . import closure as C
from . import family2 as F2
from . import planning as P
from . import repair as RP
from . import stress_eval as SE
from .allocation import units_needed
from .sequence_checks import assignment_valid
from ..world.model import World

LABEL = "SYNTHETIC"
RISK_THRESHOLD = 0.5          # PROVISIONAL, SIMULATED: one number for "flag as a risk" and "start preparing" ("more likely than not"; chosen by the author, not from data).
GATES_NOT_EVALUATED = ("G1", "G3", "G4", "G5")
STATUSES = ("waiting_for_inputs", "invalid_input", "no_access", "solver_failure", "ok")


@dataclass(frozen=True)
class ResponseSettings:
    service_time_min: float                  # T
    capacity_per_unit: float                 # D_ref / divisor, supplied by the caller
    risk_threshold: float | None = RISK_THRESHOLD


@dataclass(frozen=True)
class ActivePlan:
    label: str                               # Plan A | Adapted Plan A | Plan B Part 1 | Plan B Part 2
    assignments: dict                        # zone -> Candidate (objects returned by the planners; never built here)
    zone_states: dict
    units_used: int
    served_demand: float
    assumed_failed: tuple                    # the confirmed failures this plan was made for


@dataclass(frozen=True)
class Prepared:
    """A plan prepared for a PREDICTED failure. Not active."""
    trigger_link: str
    assumed_failed: tuple
    decision: str                            # "prepared" | "no_new_plan_needed" | "not_prepared"
    reason: str
    plan: ActivePlan | None
    candidates: tuple = ()


@dataclass(frozen=True)
class Response:
    revision: int
    status: str
    decision: str
    reason: str
    active: ActivePlan | None
    active_valid: bool | None
    candidates: tuple = ()
    comparison: dict | None = None
    prepared: tuple = ()
    dropped_prepared: tuple = ()
    flagged_risks: tuple = ()
    missing: tuple = ()
    signature: tuple = ()
    unserved_zones: tuple = ()
    unmet_demand: float | None = None
    notes: tuple = ()

    def as_dict(self) -> dict:
        def plan(a):
            return None if a is None else dict(
                label=a.label, assumed_failed=list(a.assumed_failed), units_used=a.units_used,
                served_demand=a.served_demand, zone_states=dict(sorted(a.zone_states.items())),
                assignments={z: dict(route=list(c.route), links=sorted(c.links), minutes=round(c.minutes, 4))
                             for z, c in sorted(a.assignments.items())})
        return dict(label=LABEL, based_on_revision=self.revision, status=self.status, decision=self.decision, reason=self.reason,
                    active=plan(self.active), active_valid=self.active_valid, candidates=list(self.candidates),
                    comparison=self.comparison, unserved_zones=list(self.unserved_zones), unmet_demand=self.unmet_demand,
                    prepared=[dict(trigger_link=p.trigger_link, assumed_failed=list(p.assumed_failed), decision=p.decision,
                                   reason=p.reason, status="PREPARED FOR A PREDICTED EVENT; NOT ACTIVE", plan=plan(p.plan),
                                   candidates=list(p.candidates)) for p in self.prepared],
                    dropped_prepared=[dict(trigger_link=l, reason=r) for l, r in self.dropped_prepared],
                    flagged_risks=[dict(link_id=l, risk=r) for l, r in self.flagged_risks], missing=list(self.missing),
                    gates_not_evaluated=list(GATES_NOT_EVALUATED), notes=list(self.notes),
                    demand_note="simulated demand index, not people")


# ------------------------------------------------------------------------------------------------------ network
def network_from_failures(world: World, failed) -> object:
    """Road network after ANY number of confirmed failures (flood closures off). Same rule as `family2.multipliers`, without its
    two-failure cap; a test pins them equal for 0..2 failures."""
    routing = {l.link_id for l in C.routing_links(world)}
    bad = [l for l in failed if l not in routing]
    if bad:
        raise ValueError(f"not routing links of this world: {bad}")
    failed = set(failed)
    return C.effective_graph(world, {l: (0.0 if l in failed else 1.0) for l in sorted(routing)})


# ------------------------------------------------------------------------------------------------------ helpers
def _active_from_planresult(pr, failed) -> ActivePlan:
    return ActivePlan(pr.label, dict(pr.chosen), dict(pr.zone_states), pr.units_used, pr.served_demand, tuple(failed))


def _plan_ok(graph, plan: ActivePlan, demand, settings, units) -> bool:
    if not all(assignment_valid(graph, c, settings.service_time_min) for c in plan.assignments.values()):
        return False
    return sum(units_needed(demand[z], settings.capacity_per_unit) for z in plan.assignments) <= units


def _unserved(world, active, demand):
    if active is None:
        return (), None
    zs = tuple(z.zone_id for z in world.zones if z.zone_id not in active.assignments)
    return zs, round(sum(demand[z] for z in zs), 4)


def _routes(chosen: dict) -> dict:
    """zone -> route and minutes of a plan a planner returned (a read-only view; nothing is built here)."""
    return {z: dict(route=list(c.route), links=sorted(c.links), minutes=round(c.minutes, 4)) for z, c in sorted(chosen.items())}


def _risk_weighted(ev, risks):
    """The risk-weighted stress figure of an evaluated plan, or None when the state lacks a ML risk for some candidate closure.
    Reported beside Metric B; it never enters the selection rule."""
    if not risks or set(ev.sets.candidate_ids) - set(risks):
        return None
    v = SE.risk_weighted_coverage(ev, risks)["value"]
    return None if v is None else round(float(v), 6)


def _choose(world, graph, failed, prior_active, demand, units, settings, rainfall, risks=None):
    """The planner rule of step 6. Returns (status, active, decision, reason, candidates, comparison)."""
    T, c = settings.service_time_min, settings.capacity_per_unit
    if not failed:
        pr = P.plan_coverage_max(world, graph, T, demand, c, units, label="Plan A")
        if pr.status == "no_access":
            return "no_access", None, "no_access", "the depot reaches no zone", (), None
        if not pr.solved:
            return "solver_failure", None, "solver_failure", "Plan A solve failed", (), None
        return "ok", _active_from_planresult(pr, failed), "plan_a", "no confirmed failures: Plan A", \
            (dict(label="Plan A", status=pr.status, served_demand=pr.served_demand, units_used=pr.units_used),), None
    note = ""
    if prior_active is not None and prior_active.label == "Plan A" and len(failed) == 1:
        try:                           # rainfall is required to be positive by the scenario type; R-A never reads it
            scenario = F2.SyntheticBridgeScenario(rainfall if rainfall and rainfall > 0 else 1.0, units, T, False, tuple(failed))
            ra = RP.repair_plan_a(world, scenario, prior_active.assignments, demand, c)
        except ValueError as e:
            note = f" (R-A could not run: {e}; fell back to a fresh solve)"
        else:
            act = ActivePlan("Adapted Plan A", dict(ra.assignments), dict(ra.zone_states), ra.units_held,
                             round(sum(demand[z] for z in ra.assignments), 4), tuple(failed))
            return "ok", act, "adapted_plan_a", "Plan A plus one confirmed failure: rule R-A", \
                (dict(label="Adapted Plan A", status="repaired", served_demand=act.served_demand, units_used=act.units_used,
                      preserved=sorted(z for z, o in ra.origin.items() if o == "preserved"),
                      repaired=sorted(z for z, o in ra.origin.items() if o == "repaired"), unrepaired=dict(ra.unrepaired)),), None
    p1 = P.plan_coverage_max(world, graph, T, demand, c, units, label="Plan B Part 1")
    if p1.status == "no_access":
        return "no_access", None, "no_access", "the depot reaches no zone", (), None
    if not p1.solved:
        return "solver_failure", None, "solver_failure", "Plan B Part 1 solve failed", (), None
    sets = SE.closure_sets(world, graph, failed)
    cand1 = dict(label="Plan B Part 1", status=p1.status, served_demand=p1.served_demand, units_used=p1.units_used,
                 assignments=_routes(p1.chosen))
    r2 = P.plan_b_part2_on(world, graph, failed, T, units, demand, c, sets.optimized, p1)
    if not r2.solved:
        return "ok", _active_from_planresult(p1, failed), "plan_b_part1", \
            f"Plan B Part 1 (Part 2 {r2.status}: {r2.reason or 'solver failure'})" + note, (cand1,), None
    e1, e2 = SE.evaluate_plan(p1.chosen, demand, sets), SE.evaluate_plan(r2.plan.chosen, demand, sets)
    cmp_ = SE.compare_part2_to_part1(e1, e2)
    cand1["evaluation"], cand1["risk_weighted_stress"] = e1.as_dict(), _risk_weighted(e1, risks)
    cand2 = dict(label="Plan B Part 2", status=r2.status, served_demand=r2.plan.served_demand, units_used=r2.plan.units_used,
                 assignments=_routes(r2.plan.chosen), evaluation=e2.as_dict(), risk_weighted_stress=_risk_weighted(e2, risks))
    pick2 = cmp_["selected"] == "part2"        # None (no stress candidates) falls back to Part 1
    chosen = _active_from_planresult(r2.plan if pick2 else p1, failed)
    return "ok", chosen, "plan_b_part2" if pick2 else "plan_b_part1", \
        f"Plan B Part {2 if pick2 else 1} selected by the agreed rule: {cmp_['reason']}" + note, (cand1, cand2), cmp_


# ------------------------------------------------------------------------------------------------------ the workflow
def respond(world: World, state, settings: ResponseSettings, prior: Response | None = None) -> Response:
    rev = state.revision
    demand = {z: d for z, s, d in state.predicted.zone_impact}
    zone_ids = [z.zone_id for z in world.zones]
    missing = tuple(f"demand:{z}" for z in zone_ids if z not in demand) + \
        (() if state.confirmed.units_available is not None else ("units_available",))
    keep_active = prior.active if prior else None
    if missing:
        un, um = _unserved(world, keep_active, demand) if keep_active and not any(m.startswith("demand") for m in missing) else ((), None)
        return Response(rev, "waiting_for_inputs", "none", "inputs missing: " + ", ".join(missing), keep_active,
                        prior.active_valid if prior else None, missing=missing, unserved_zones=un, unmet_demand=um,
                        prepared=prior.prepared if prior else (), notes=("nothing is planned until every input exists",))
    units, failed = state.confirmed.units_available, state.confirmed.failed_links
    sig = (failed, units, tuple(sorted(demand.items())))
    try:
        graph = network_from_failures(world, failed)
    except ValueError as e:
        return Response(rev, "invalid_input", "none", str(e), keep_active, None if keep_active is None else False, signature=sig)
    flagged = tuple(sorted((l, r) for l, r in state.predicted.link_failure_risk
                           if settings.risk_threshold is not None and r >= settings.risk_threshold))
    notes = []

    def finish(status, decision, reason, active, valid, cands=(), cmp_=None):
        un, um = _unserved(world, active, demand) if status == "ok" else ((), None)
        prepared, dropped = _contingency(world, state, settings, active, demand, units, failed, prior, status) \
            if status == "ok" else ((), ())
        return Response(rev, status, decision, reason, active, valid, cands, cmp_, prepared, dropped, flagged, (), sig, un, um,
                        tuple(notes))

    if not C.depot_has_access(world, graph):
        return finish("no_access", "no_access", "the depot reaches no zone; the prior plan is kept but marked not valid",
                      keep_active, None if keep_active is None else False)
    if prior and prior.active and prior.status == "ok" and prior.signature == sig:
        return finish("ok", "kept_no_change", "confirmed failures, units and demand are unchanged since the last response",
                      prior.active, True)
    if prior and prior.active and _plan_ok(graph, prior.active, demand, settings, units):
        return finish("ok", "kept_still_valid", "the active plan is still valid on the confirmed network and within the units",
                      prior.active, True)
    if prior:
        for pp in prior.prepared:
            if pp.plan is not None and set(pp.assumed_failed) == set(failed) and _plan_ok(graph, pp.plan, demand, settings, units):
                act = ActivePlan(pp.plan.label, pp.plan.assignments, pp.plan.zone_states, pp.plan.units_used,
                                 pp.plan.served_demand, tuple(failed))
                notes.append(f"prepared for the predicted failure of {pp.trigger_link}; the failure is now CONFIRMED")
                return finish("ok", "activated_prepared", "a plan prepared for exactly this confirmed failure set is still valid",
                              act, True)
    status, act, decision, reason, cands, cmp_ = _choose(world, graph, failed, keep_active, demand, units, settings,
                                                         state.confirmed.rainfall_mm_hr, dict(state.predicted.link_failure_risk))
    if status != "ok":
        return Response(rev, status, decision, reason, keep_active, None if keep_active is None else False, signature=sig,
                        flagged_risks=flagged)
    return finish("ok", decision, reason, act, True, cands, cmp_)


def _contingency(world, state, settings, active, demand, units, failed, prior, status):
    """Step 7. Plans for PREDICTED failures; never activates anything."""
    if settings.risk_threshold is None:
        return (), ()
    routing = {l.link_id for l in C.routing_links(world)}
    prepared, now = [], set()
    for link, risk in sorted(state.predicted.link_failure_risk):
        if risk < settings.risk_threshold or link in failed:
            continue
        now.add(link)
        assumed = tuple(failed) + (link,)
        if link not in routing:
            prepared.append(Prepared(link, assumed, "not_prepared", "not a routing link of this world", None))
            continue
        g = network_from_failures(world, assumed)
        if active is not None and _plan_ok(g, active, demand, settings, units):
            prepared.append(Prepared(link, assumed, "no_new_plan_needed",
                                     "the active plan survives this predicted failure", None))
            continue
        st, act, dec, why, cands, _ = _choose(world, g, assumed, active, demand, units, settings, state.confirmed.rainfall_mm_hr,
                                              dict(state.predicted.link_failure_risk))
        if st != "ok":
            prepared.append(Prepared(link, assumed, "not_prepared", f"{st}: {why}", None))
        else:
            prepared.append(Prepared(link, assumed, "prepared", f"{dec}: {why}", act, cands))
    dropped = []
    if prior:
        for pp in prior.prepared:
            if pp.trigger_link in now:
                continue
            if pp.trigger_link in failed:
                dropped.append((pp.trigger_link, "the failure is now confirmed; the prepared plan was consumed or re-planned"))
            else:
                dropped.append((pp.trigger_link, "the predicted risk is no longer at or above the threshold"))
    return tuple(prepared), tuple(dropped)
