"""Regenerate the order-dependent parts of the dashboard's scripted-story data from the FloodOps engine.

SYNTHETIC DECK SCENARIO. The dashboard embeds four scripted stories (drainage variants). Each replays recorded operational
events (stage4.operational_state) through the optimization workflow (stage4.response.respond). The ORDER of the two confirmed
link failures is an input of that scenario (family2: position 0 = first failure event). This script replays a story's
recorded events through the engine with the failure order chosen by the caller and rebuilds every field that depends on it:
state, history, optimizer response / zones / pool / activation, and the final-step `bridge` block (plan cards, validation,
timeline text, 'why' facts). Fields that do not depend on failure order (ML impact, link-risk model output, population) are
carried over unchanged from the input data.

Usage:  python regen_dashboard_stories.py DATA.json OUT.json --first bridge_1 --second bridge_2
        python regen_dashboard_stories.py DATA.json --check          # regression: old order must reproduce DATA exactly
"""
from __future__ import annotations
import argparse, copy, json, math, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from floodops.stage4 import operational_state as OS, response as RS, runner as RN

EV = {"RainfallForecast": lambda p: OS.RainfallForecast(p["mm_hr"]), "RainfallObserved": lambda p: OS.RainfallObserved(p["mm_hr"]),
      "UnitsObserved": lambda p: OS.UnitsObserved(p["units"]), "LinkFailed": lambda p: OS.LinkFailed(p["link_id"]),
      "LinkFailureRisk": lambda p: OS.LinkFailureRisk(p["link_id"], p["risk"]),
      "ZoneImpactPredicted": lambda p: OS.ZoneImpactPredicted(p["zone_id"], p["severity"], p["demand"])}


def norm(x):
    return json.loads(json.dumps(x, default=list))


def as_assign(a):
    """Candidate objects or already-serialized {route, links, minutes} dicts -> uniform dicts."""
    return {z: (c if isinstance(c, dict) else dict(route=list(c.route), links=sorted(c.links), minutes=c.minutes)) for z, c in a.items()}


def checks(plan_assign, zone_states, failed, units_avail, units_used, demand, cap, limit):
    """The six feasibility checks shown on the dashboard, for ONE plan against the confirmed network."""
    plan_assign = as_assign(plan_assign)
    served = [z for z, s in zone_states.items() if s == "served"]
    need = sum(math.ceil(demand[z] / cap - 1e-9) for z in served)
    mx = max((c["minutes"] for c in plan_assign.values()), default=0.0)
    used = [l for c in plan_assign.values() for l in c["links"] if l in failed]
    deps = {c["route"][0] for c in plan_assign.values()}
    nserv = len([z for z in zone_states if zone_states[z] == "served"])
    return [
        dict(id="units", text="Units used are within the units available", passed=units_used <= units_avail,
             detail=f"{units_used} used of {units_avail} available"),
        dict(id="units_match", text="Units used match what the served zones need", passed=need == units_used,
             detail=f"served zones need {need}, plan uses {units_used}"),
        dict(id="no_failed_link", text="No route uses a confirmed failed link", passed=not used,
             detail=f"{len(failed)} confirmed failed link(s) avoided: {', '.join(sorted(failed))}"),
        dict(id="from_depot", text="Every route starts at the depot", passed=len(deps) <= 1,
             detail=f"{len(plan_assign)} route(s) start at {', '.join(sorted(deps)) if deps else 'the depot'}"),
        dict(id="time_limit", text="Every route is within the service time limit", passed=mx <= limit + 1e-9,
             detail=f"slowest route {mx:.1f} min, limit {limit:g} min"),
        dict(id="state_matches", text="Served and unserved zones agree with the routes",
             passed=set(plan_assign) == set(z for z, s in zone_states.items() if s == "served"),
             detail=f"{nserv} served, {len(zone_states) - nserv} not served"),
    ]


def regenerate(data: dict, first: str | None, second: str | None, runner=None) -> dict:
    """Return a deep copy of `data` with every story replayed. first/second None = keep the recorded order."""
    R = runner or RN.Runner()
    out = copy.deepcopy(data)
    res_by_story, swap_by_story = {}, {}
    for name, story in out["stories"].items():
        old_first, old_second = story["failure_links"]["first"], story["failure_links"]["second"]
        f, s2 = first or old_first, second or old_second
        swap = {old_first: f, old_second: s2}
        S = RS.ResponseSettings(story["service_time_min"], R.d_ref / 10, data["risk_threshold"])
        st, prior, res = OS.initial_state(), None, []
        for snap in story["snapshots"]:
            before_n = len(st.history)
            for h in snap["history_new"]:
                ev = copy.deepcopy(h["payload"])
                if h["kind"] == "LinkFailed":
                    ev["link_id"] = swap.get(ev["link_id"], ev["link_id"])
                st = OS.apply_update(st, EV[h["kind"]](ev), h["source"])
            r = RS.respond(R.world, st, S, prior)
            if snap["index"] == len(story["snapshots"]) - 1 and prior is not None:
                r = prior                      # the last step (validation / approval / deployment) re-presents the activated plan
            res.append((norm(st.as_dict()), st, r, prior)); prior = r if snap["index"] < len(story["snapshots"]) - 1 else prior
            snap["state"] = dict(confirmed=res[-1][0]["confirmed"], predicted=res[-1][0]["predicted"])
            snap["history_new"] = [h for h in res[-1][0]["history"][before_n:]]
            snap["history_total"] = len(st.history)
        story["failure_links"] = dict(first=f, second=s2); res_by_story[name] = res; swap_by_story[name] = swap
        for i, snap in enumerate(story["snapshots"]):
            sd, state, r, pr = res[i]
            old = snap["optimizer"]
            a = r.active
            zs = []
            for z in old["zones"]:
                asg = a.assignments.get(z["zone_id"]) if a else None
                zs.append({**z, "state": a.zone_states.get(z["zone_id"]) if a else None,
                           "route": list(asg.route) if asg else None, "minutes": round(asg.minutes, 2) if asg else None})
            used = a.units_used if a else 0
            units = state.confirmed.units_available
            act = None
            if r.decision == "activated_prepared" and pr is not None:
                for pp in pr.prepared:
                    if set(pp.assumed_failed) == set(state.confirmed.failed_links):
                        act = dict(trigger_link=pp.trigger_link, reason=pp.reason, candidates=norm(list(pp.candidates)))
            elif r.decision in ("plan_b_part1", "plan_b_part2") and i == len(story["snapshots"]) - 1:
                act = old.get("activated_from_prepared")
            if i == len(story["snapshots"]) - 1 and i > 0:      # last step re-presents the previous step's activation
                prev = story["snapshots"][i - 1]["optimizer"]
                act, prev_label = prev["activated_from_prepared"], prev["previous_active_label"]
            else:
                prev_label = pr.active.label if pr is not None and pr.active else None
            snap["optimizer"] = dict(response=norm(r.as_dict()), pool=dict(units_available=units, units_used=used, units_idle=units - used,
                                     unit_type=old["pool"]["unit_type"]), zones=zs, activated_from_prepared=act,
                                     previous_active_label=prev_label, demand_unit=old["demand_unit"])
    for name, story in out["stories"].items():
        _bridge(story, data["stories"][name], res_by_story[name], R, swap_by_story[name])
    return out


def _lname(l):
    return l.replace("_", " ")


def _bridge(story, old_story, res, R, swap):
    """Rebuild the order-dependent parts of the last snapshot's `bridge` block; everything else is carried over."""
    last = story["snapshots"][-1]; b = last["bridge"]; f, s2 = story["failure_links"]["first"], story["failure_links"]["second"]
    cap = R.d_ref / 10; limit = story["service_time_min"]
    dem = {z: v["demand"] for z, v in last["state"]["predicted"]["zone_impact"].items()}
    zone_ids = [z["zone_id"] for z in last["optimizer"]["zones"]]
    def step_checks(i):
        sd, st, r, _ = res[i]; a = r.active
        failed = list(st.confirmed.failed_links)
        if a is None:
            return []
        return checks(a.assignments, a.zone_states, failed, st.confirmed.units_available, a.units_used, dem, cap, limit)
    b["step_validation"] = [step_checks(i) for i in range(len(res) - 1)]
    old_v = old_story["snapshots"][-1]["bridge"]["validation"]
    b["validation"] = step_checks(len(res) - 1)
    rule = [x for x in old_v if x["id"] == "rule_reproduced"]
    if rule:    # the Part 1 / Part 2 rule check restates the recorded comparison; it must be unchanged by the failure order
        if old_story["snapshots"][-1]["optimizer"]["response"]["comparison"] != last["optimizer"]["response"]["comparison"]:
            raise RuntimeError("Part 1/Part 2 comparison changed with the failure order; rule_reproduced must be recomputed")
        b["validation"].append(rule[0])
        for i, old_step in enumerate(old_story["snapshots"][-1]["bridge"]["step_validation"]):
            extra = [x for x in old_step if x["id"] == "rule_reproduced"]
            if extra:
                b["step_validation"][i].append(extra[0])
    # plan cards: the two Plan B candidates evaluated at the activation step
    resp = last["optimizer"]["response"]; cands = resp.get("candidates") or (last["optimizer"].get("activated_from_prepared") or {}).get("candidates") or []
    failed = list(res[-1][1].confirmed.failed_links)
    for card in b["plans"]:
        c = next(x for x in cands if x["label"] == card["label"])
        asg = c["assignments"]
        zs = {z: ("served" if z in asg else "unserved_capacity") for z in zone_ids}
        card["validation"] = checks(asg, zs, failed, res[-1][1].confirmed.units_available, c["units_used"], dem, cap, limit)
    # timeline text and failure-risk facts use the engine's link names for the two scripted events
    risk_by = {x["link_id"]: x["risk"] for x in story["snapshots"][2]["ml"]["link_risk"]["links"]}
    ph = {swap_old: swap_new for swap_old, swap_new in swap.items()}
    def rename(t):
        o1, o2 = [_lname(k) for k in swap]; n1, n2 = [_lname(v) for v in swap.values()]
        t = t.replace(o1, "\u0001").replace(o2, "\u0002")
        return t.replace("\u0001", n1).replace("\u0002", n2)
    for e in b["timeline"]:
        e["text"] = rename(e["text"])
        m = re.search(r"at (\d+\.\d)%\.", e["text"])
        if e["step"] == 2 and e["engine"] == "ML" and m:
            e["text"] = re.sub(r"at \d+\.\d%\.", f"at {risk_by[s2] * 100:.1f}%.", e["text"])
    b["first_failure_risk"], b["second_failure_risk"] = risk_by.get(f), risk_by.get(s2)
    for w in b["why"]:
        w["text"] = rename(w["text"])


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("data"); ap.add_argument("out", nargs="?"); ap.add_argument("--first"); ap.add_argument("--second")
    ap.add_argument("--check", action="store_true"); a = ap.parse_args()
    data = json.load(open(a.data))
    new = regenerate(data, a.first, a.second)
    if a.check:
        bad = 0
        for n, st in data["stories"].items():
            for i, sn in enumerate(st["snapshots"]):
                for k in ("state", "history_new", "optimizer", "bridge"):
                    if k in sn and new["stories"][n]["snapshots"][i][k] != sn[k]:
                        bad += 1; print("DIFF", n, i, k)
        print("regression diffs:", bad)
    elif a.out:
        json.dump(new, open(a.out, "w"), separators=(",", ":"))


if __name__ == "__main__":
    main()
