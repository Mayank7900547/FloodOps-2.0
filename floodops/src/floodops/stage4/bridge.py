"""Bridge scenario read-outs: independent validation checks and plain-language 'why' facts for the plan the optimizer put in force.

SYNTHETIC / prototype. Nothing here decides anything. The optimizer (`response.respond`) already chose; this module
  * RE-CHECKS that choice with separate, simple code (units within the pool, no route over a confirmed failed link, every route starts at
    the depot, every route inside the time limit, the Part 1 / Part 2 rule reproduced from the recorded numbers), and
  * WRITES the explanation from the recorded numbers only (no number is typed in by hand).
It invents no pass/fail threshold: a check is true or false against the inputs of the run, or it is a computed number shown as it is.
"""
from __future__ import annotations

EPS = 1e-9


def _zone_name(zones: dict, zid: str) -> str:
    return zones.get(zid, {}).get("name", zid)


def validate_assignments(snap: dict, depot: str, service_time: float, assigns: dict, units_used: int) -> list:
    """Independent checks of ONE plan's assignments (zone -> route/links/minutes) against one story snapshot's confirmed state."""
    opt = snap["optimizer"]
    failed = set(snap["state"]["confirmed"]["failed_links"])
    units = snap["state"]["confirmed"]["units_available"]
    used = [l for a in assigns.values() for l in a["links"]]
    on_failed = sorted({l for l in used if l in failed})
    bad_start = sorted(z for z, a in assigns.items() if not a["route"] or a["route"][0] != depot)
    too_slow = sorted(z for z, a in assigns.items() if a["minutes"] > service_time + EPS)
    zs = {z["zone_id"]: z for z in opt["zones"]}
    need = sum(zs[z]["units_needed"] for z in assigns) if all(z in zs for z in assigns) else None
    return [
        dict(id="units", text="Units used are within the units available", passed=units_used <= units,
             detail=f"{units_used} used of {units} available"),
        dict(id="units_match", text="Units used match what the served zones need", passed=need is not None and need == units_used,
             detail=f"served zones need {need}, plan uses {units_used}"),
        dict(id="no_failed_link", text="No route uses a confirmed failed link", passed=not on_failed,
             detail=("uses " + ", ".join(on_failed)) if on_failed else f"{len(failed)} confirmed failed link(s) avoided: {', '.join(sorted(failed))}"),
        dict(id="from_depot", text="Every route starts at the depot", passed=not bad_start and bool(assigns),
             detail=("not from the depot: " + ", ".join(bad_start)) if bad_start else f"{len(assigns)} route(s) start at {depot}"),
        dict(id="time_limit", text="Every route is within the service time limit", passed=not too_slow,
             detail=(("over the limit: " + ", ".join(too_slow)) if too_slow else f"slowest route {max((a['minutes'] for a in assigns.values()), default=0):.1f} min, limit {service_time:g} min")),
        dict(id="state_matches", text="Served and unserved zones agree with the routes",
             passed=all((z["state"] == "served") == (z["zone_id"] in assigns) for z in opt["zones"]) if snap["optimizer"]["response"].get("active") and assigns == snap["optimizer"]["response"]["active"].get("assignments") else all(z in zs for z in assigns),
             detail=f"{len(assigns)} served, {sum(1 for z in opt['zones'] if z['zone_id'] not in assigns)} not served"),
    ]


def validate_active(snap: dict, depot: str, service_time: float) -> list:
    """Independent checks of the active plan in one story snapshot. Each: id, text, passed (bool), detail."""
    resp = snap["optimizer"]["response"]
    active = resp.get("active")
    if not active:
        return [dict(id="has_plan", text="A plan is in force", passed=False, detail="the optimizer returned no active plan")]
    checks = validate_assignments(snap, depot, service_time, active.get("assignments", {}), active["units_used"])
    cmp = resp.get("comparison")
    if cmp and resp["decision"] in ("plan_b_part1", "plan_b_part2"):
        pv = cmp["provisional_values_pp"]
        eligible = cmp["delta_A_pp"] >= -pv["loss_limit"] - EPS
        pick2 = eligible and cmp["delta_B_all_pp"] > pv["tie_band"] + EPS
        checks.append(dict(id="rule_reproduced", text="The Part 1 / Part 2 choice follows from the recorded numbers", passed=pick2 == (resp["decision"] == "plan_b_part2"),
                           detail=f"change in Metric A {cmp['delta_A_pp']:+.2f} pp (limit -{pv['loss_limit']:g}), change in Metric B {cmp['delta_B_all_pp']:+.2f} pp (must exceed +{pv['tie_band']:g}), so Part {2 if pick2 else 1}"))
    return checks


def plan_cards(snap: dict, depot: str | None = None, service_time: float | None = None) -> list:
    """Plan B Part 1 and Part 2 side by side, straight from the candidates. [] when the optimizer did not compare them."""
    resp = snap["optimizer"]["response"]
    afp = snap["optimizer"].get("activated_from_prepared")
    cands = resp["candidates"] if resp.get("comparison") else ((afp or {}).get("candidates") or [])   # prepared in advance, then activated
    if len(cands) != 2:
        return []
    zs = {z["zone_id"]: z for z in snap["optimizer"]["zones"]}
    failed = set(snap["state"]["confirmed"]["failed_links"])
    units = snap["state"]["confirmed"]["units_available"]
    at_risk = {z: (zs[z].get("people_at_risk") or 0) for z in zs}
    out = []
    for c in cands:
        ev = c["evaluation"]
        served = list(c["assignments"])
        mins = [a["minutes"] for a in c["assignments"].values()]
        out.append(dict(label=c["label"], chosen=(resp["active"] or {}).get("label") == c["label"], status=c["status"], units_used=c["units_used"],
                        served_demand=c["served_demand"], metric_a=ev["A"], metric_b=ev["metric_b_all_candidates"],
                        worst_case=ev["worst_case_coverage"], worst_case_links=ev["worst_case_links"],
                        risk_weighted=c.get("risk_weighted_stress"),
                        by_closure={l: v / ev["total_demand_cents"] for l, v in ev["coverage_cents_by_closure"].items()},
                        catastrophic=sorted(ev["catastrophic_depot_isolation_cases"]), n_closures=ev["candidates"],
                        validation=(validate_assignments(snap, depot, service_time, c["assignments"], c["units_used"]) if depot is not None else None),
                        served_zones=served, minutes={z: a["minutes"] for z, a in c["assignments"].items()},
                        links={z: a["links"] for z, a in c["assignments"].items()},
                        routes={z: a["route"] for z, a in c["assignments"].items()},
                        unserved=[z for z in zs if z not in c["assignments"]],
                        people_reached=sum(at_risk[z] for z in served), people_unreached=sum(at_risk[z] for z in zs if z not in c["assignments"]),
                        max_minutes=max(mins, default=None), avg_minutes=(sum(mins) / len(mins)) if mins else None,
                        units_ok=c["units_used"] <= units, units_available=units,
                        avoids_failed=not any(l in failed for a in c["assignments"].values() for l in a["links"])))
    return out


def why_facts(snap: dict) -> list:
    """Plain-language facts, each with the numbers it came from. Neither part wins by default."""
    resp = snap["optimizer"]["response"]
    dec, cmp = resp["decision"], resp.get("comparison")
    zs = {z["zone_id"]: z for z in snap["optimizer"]["zones"]}
    facts = []
    if dec == "activated_prepared":
        afp = snap["optimizer"].get("activated_from_prepared") or {}
        if afp.get("reason"):
            facts.append(dict(topic="prepared_rule", text="Prepared in advance for this failure, then re-checked: " + afp["reason"].split(": ", 1)[-1] + ".", data={}))
        facts.append(dict(topic="decision", text="The plan prepared in advance for exactly this failure set was checked against the real network and was still valid, so it was activated. No replanning was needed.", data={}))
    elif dec == "kept_still_valid":
        facts.append(dict(topic="decision", text="The plan already in force still avoids every confirmed failed link, so it was kept.", data={}))
    elif dec in ("plan_b_part1", "plan_b_part2") and cmp:
        pv = cmp["provisional_values_pp"]
        facts.append(dict(topic="decision", text=f"No prepared plan matched this failure set, so the optimizer built Plan B twice: Part 1 and Part 2. It put {'Part 2' if dec.endswith('2') else 'Part 1'} in force.", data=dict(decision=dec)))
        facts.append(dict(topic="metric_a", text=f"Metric A (coverage with these links closed) is {cmp['A1']*100:.2f}% for Part 1 and {cmp['A2']*100:.2f}% for Part 2, a change of {cmp['delta_A_pp']:+.2f} percentage points.", data=dict(A1=cmp["A1"], A2=cmp["A2"], delta_pp=cmp["delta_A_pp"])))
        facts.append(dict(topic="metric_b", text=f"Metric B (average coverage over the other single-link stress cases) is {cmp['B_all_1']*100:.2f}% for Part 1 and {cmp['B_all_2']*100:.2f}% for Part 2, a change of {cmp['delta_B_all_pp']:+.2f} points.", data=dict(B1=cmp["B_all_1"], B2=cmp["B_all_2"], delta_pp=cmp["delta_B_all_pp"])))
        facts.append(dict(topic="worst_case", text=f"The worst single-link stress case is {cmp['worst_case_1']*100:.1f}% for Part 1 and {cmp['worst_case_2']*100:.1f}% for Part 2" + (" (the same)." if abs(cmp["worst_case_1"] - cmp["worst_case_2"]) < 1e-9 else "."), data=dict(w1=cmp["worst_case_1"], w2=cmp["worst_case_2"])))
        eligible = cmp["part2_eligible"]
        facts.append(dict(topic="rule", text=(f"Rule: Part 2 can only be chosen if it gives up no more than {pv['loss_limit']:g} points of Metric A " + ("(it does not, so it was allowed) " if eligible else "(it does, so it was ruled out) ")
                          + f"and it gains more than {pv['tie_band']:g} points of Metric B ({cmp['delta_B_all_pp']:+.2f}, " + ("so it qualified)." if cmp["delta_B_all_pp"] > pv["tie_band"] else "so it did not qualify, and Part 1 stays).")),
                          data=dict(loss_limit=pv["loss_limit"], tie_band=pv["tie_band"], eligible=eligible)))
        if abs(cmp["delta_A_pp"]) < 1e-9 and abs(cmp["delta_B_all_pp"]) < 1e-9:
            facts.append(dict(topic="same", text="Part 1 and Part 2 are identical on every measure in this run, so there is nothing to trade off here.", data={}))
        else:
            facts.append(dict(topic="tradeoff", text=f"The trade-off is real: Part 2 {'gives up' if cmp['delta_A_pp'] < 0 else 'gains'} {abs(cmp['delta_A_pp']):.2f} points of Metric A and {'gains' if cmp['delta_B_all_pp'] > 0 else 'gives up'} {abs(cmp['delta_B_all_pp']):.2f} points of Metric B.", data={}))
        if cmp.get("catastrophic_depot_isolation_links"):
            facts.append(dict(topic="catastrophic", text="If the depot's own link closed, both plans would cover nothing; that case is shown as it is and is not averaged away.", data=dict(links=cmp["catastrophic_depot_isolation_links"])))
    un = [_zone_name(zs, z) for z in resp.get("unserved_zones", [])]
    if un:
        facts.append(dict(topic="unserved", text=f"Not served in the plan in force: {', '.join(un)} (not enough units after the failures; unmet demand index {resp['unmet_demand']:.2f}).", data=dict(zones=resp["unserved_zones"])))
    return facts


# ------------------------------------------------------------------------------------------------ the simulated clock and the timeline
SIM_CLOCK = {"ml_forecast": "10:15", "plan_a": "10:20", "first_failure": "10:27", "adapted": "10:34", "ml_risk": "10:38", "prepared": "10:41",
             "second_failure": "10:43", "plan_b": "10:44", "validation": "10:45", "implementation": "10:47"}
STEP_CLOCK = ["10:20", "10:34", "10:41", "10:44", "10:47"]       # the simulated time at the end of each step
CLOCK_NOTE = "Simulated clock: fixed times attached to the scripted story. They are not real time."
_DECIDED = {"plan_a": "Generates Plan A (initial response)", "adapted_plan_a": "Plan A is affected; repairs it (Adapted Plan A)",
            "kept_still_valid": "Checks the plan: still valid, kept", "kept_no_change": "Keeps the plan in force",
            "activated_prepared": "Activates the plan prepared for exactly this failure set",
            "plan_b_part1": "Generates Plan B (Part 1 and Part 2) and puts Part 1 in force", "plan_b_part2": "Generates Plan B (Part 1 and Part 2) and puts Part 2 in force"}


def timeline_events(snaps: list, first: str, second: str, n_checks: int, n_pass: int) -> list:
    """Timeline rows from the recorded decisions: step, simulated time, engine, text. The 'implementation' row is a simulated hand-off
    that only counts as done after the operator approves it (the page decides that; nothing is dispatched)."""
    dec = lambda i: snaps[i]["optimizer"]["response"]["decision"]
    ev = lambda i: snaps[i]["state"]["predicted"]["link_failure_risk"].get(second)
    n_prep = sum(1 for p in snaps[2]["optimizer"]["response"]["prepared"] if p["decision"] == "prepared")
    nm = lambda x: x.replace("_", " ")
    return [
        dict(step=0, time=SIM_CLOCK["ml_forecast"], engine="ML", text="Predicts zone impact and emergency demand."),
        dict(step=0, time=SIM_CLOCK["plan_a"], engine="Optimization", text=_DECIDED.get(dec(0), dec(0))),
        dict(step=1, time=SIM_CLOCK["first_failure"], engine="Adaptation", text=f"{nm(first)} failure confirmed (scenario input)."),
        dict(step=1, time=SIM_CLOCK["adapted"], engine="Optimization", text=_DECIDED.get(dec(1), dec(1))),
        dict(step=2, time=SIM_CLOCK["ml_risk"], engine="ML", text=f"Estimates road flood-block risk; {nm(second)} at {ev(2) * 100:.1f}%. A prediction, not a failure."),
        dict(step=2, time=SIM_CLOCK["prepared"], engine="Optimization", text=(f"Prepares {n_prep} contingency plan(s). None is active." if n_prep else "No road reached the risk threshold, so no contingency plan was prepared.")),
        dict(step=3, time=SIM_CLOCK["second_failure"], engine="Adaptation", text=f"{nm(second)} failure confirmed (scenario input)."),
        dict(step=3, time=SIM_CLOCK["plan_b"], engine="Optimization", text=_DECIDED.get(dec(3), dec(3))),
        dict(step=4, time=SIM_CLOCK["validation"], engine="Validation", text=f"Feasibility checks: {n_pass} of {n_checks} pass."),
        dict(step=4, time=SIM_CLOCK["implementation"], engine="Implementation", text="Plan deployed (simulated), after operator approval."),
    ]
