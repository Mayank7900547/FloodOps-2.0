"""Run one Stage 4 scenario: closures -> eligibility -> Plan B Part 1 and Part 2 -> stress metrics.

Plan B Part 1 = coverage-maximizing (one shortest route per zone).
Plan B Part 2 = robustness-aware: choose among up to K_ROUTES alternative routes per zone to
maximize metric B subject to metric A >= Part 1's A minus LOSS_LIMIT_PP. By construction Part 2's
B is >= Part 1's B (Part 1's own plan is feasible for Part 2), so the quantity of interest is the
MARGIN, which is always reported next to the outcome.
"""
from __future__ import annotations
import math
import networkx as nx
from ..world import build_world, build_residual_state
from ..impact_prediction import train_impact_models, predict_impact
from . import grid as G
from .allocation import Candidate, solve, units_needed, _cents
from .closure import multipliers, effective_graph, depot_has_access, link_depths
from . import stress_library as SL

K_ROUTES = 5
GATE_G2 = "G2"                                   # hard gate: depot access (spec: gates G1-G5; only G2 is recorded so far)
G2_REASON = "depot isolated: the depot reaches no zone centre after flood closures"


class TechnicalEvalError(Exception):
    pass


class Runner:
    def __init__(self, seed: int = 42):
        self.world = build_world(seed)
        self.models = train_impact_models()
        self._state, self._demand = {}, {}
        self.d_ref = sum(self.demand(G.REFERENCE_RAINFALL_MM_HR).values())

    def state(self, rain):
        if rain not in self._state:
            self._state[rain] = build_residual_state(self.world, rain)
        return self._state[rain]

    def demand(self, rain):
        if rain not in self._demand:
            pred = predict_impact(self.world, self.state(rain), self.models)
            self._demand[rain] = pred.demand_by_zone()
        return self._demand[rain]

    # ---------------------------------------------------------------------
    def _candidates(self, g, depot, T):
        out = {}
        for z in self.world.zones:
            c = z.center_node
            out[z.zone_id] = None
            if c not in g or depot not in g or not nx.has_path(g, depot, c):
                out[z.zone_id] = "unreachable"; continue
            paths = []
            for p in nx.shortest_simple_paths(g, depot, c, weight="w"):
                mins = sum(g[u][v]["w"] for u, v in zip(p, p[1:]))
                if mins > T + 1e-9:
                    break                        # simple paths come in non-decreasing length
                paths.append(Candidate(z.zone_id, tuple(p), frozenset(g[u][v]["link_id"] for u, v in zip(p, p[1:])), mins))
                if len(paths) == K_ROUTES:
                    break
            out[z.zone_id] = paths if paths else "over_time_limit"
        return out

    def _stress(self, plans: dict, library: list[str], D_cents: int, valid_links: set):
        """Re-check each FIXED plan under each single added closure (no re-solve).
        A case is excluded (for both plans) only on a technical failure."""
        cov = {k: [] for k in plans}; excluded = []
        for lk in library:
            try:
                if lk not in valid_links:
                    raise TechnicalEvalError(f"library link {lk} unknown")
                row = {}
                for name, ch in plans.items():
                    for cand in ch.values():
                        if not cand.links <= valid_links:
                            raise TechnicalEvalError(f"{name}: route uses unknown link")
                    row[name] = sum(_cents(self._d[z]) for z, cand in ch.items() if lk not in cand.links) / D_cents
            except TechnicalEvalError as e:
                excluded.append((lk, str(e))); continue
            for name in plans:
                cov[name].append(row[name])
        return cov, excluded

    def run(self, sc: G.Scenario, depot_access_exempt: bool = False) -> dict:
        w = self.world
        state, demand = self.state(sc.rainfall_mm_hr), self.demand(sc.rainfall_mm_hr)
        self._d = demand
        c = self.d_ref / sc.capacity_divisor
        D = sum(demand.values()); D_cents = _cents(D)
        mult = multipliers(w, state, sc, depot_access_exempt)
        g = effective_graph(w, mult)
        # canonical stress library (stress_library.py): non-spur links minus flood-closed links (multiplier not > 0),
        # in world.links order; defined from the world and the closed set only, so identical for both plans
        library = [s.link_id for s in SL.stress_library(w, [k for k, m in mult.items() if not (m > 0)])]
        valid_links = {l.link_id for l in w.links}
        depths = link_depths(w, state)
        row = dict(
            scenario=sc.key, params=dict(rainfall_mm_hr=sc.rainfall_mm_hr, d_block_m=sc.d_block_m, style=sc.style,
                                         d_free_m=sc.d_free_m, units=sc.units, service_time_min=sc.service_time_min,
                                         capacity_divisor=sc.capacity_divisor, intervention=G.INTERVENTION),
            depot_access_exempt=depot_access_exempt,
            zone_depths_m={z.zone_id: z.water_level_m for z in state.zones},
            demand=demand, total_demand=round(D, 2), d_ref=round(self.d_ref, 2), capacity_per_unit=round(c, 3),
            closed_links=sorted(k for k, m in mult.items() if m == 0),
            slowed_links={k: round(m, 3) for k, m in mult.items() if 0 < m < 1},
            stress_library_size=len(library),
        )
        dep = w.resources.depot_node
        if not depot_has_access(w, g):
            # RUN-LEVEL no_access (decided by graph reachability BEFORE the solver; no solver call).
            # Coverage A is a valid 0.0. Metric B is UNDEFINED (None, never 0.0): no plan exists to stress, so no stress
            # case was evaluated. The comparison is not_comparable (never a tie). Gate G2 (depot access) is recorded.
            # This is a different thing from a depot-isolating STRESS case in a connected-depot run, which stays a
            # valid 0.0 inside Metric B (see _stress).
            row.update(depot_isolated=True, zone_states={z.zone_id: "unreachable" for z in w.zones},
                       failed_gates=[GATE_G2], gate_reasons={GATE_G2: G2_REASON})
            for name in ("part1", "part2"):
                row[name] = dict(status="no_access", served={}, units_used=0, A=0.0, B=None)
            row["stress"] = dict(library_size=len(library), cases_evaluated=0, excluded=[],
                                 note="no plan exists to stress; Metric B is undefined for a run-level no_access")
            row["comparison"] = dict(outcome="not_comparable", reason="run-level no_access (G2: depot isolated); Metric B undefined",
                                     A_diff_pp=0.0, B_diff_pp=None)
            return row
        row["depot_isolated"] = False
        cands = self._candidates(g, dep, sc.service_time_min)
        zstate = {z: ("eligible" if isinstance(v, list) else v) for z, v in cands.items()}   # eligibility only
        elig = {z: v for z, v in cands.items() if isinstance(v, list)}
        p1c = {z: [v[0]] for z, v in elig.items()}                      # Part 1: the single shortest route
        st1, ch1 = solve(p1c, demand, c, sc.units)
        out = {}
        if st1 == "solver_failure":
            row["part1"] = dict(status=st1, served=None, A=None, B=None)
            row["part2"] = dict(status="not_run", served=None, A=None, B=None)
            row["comparison"] = dict(outcome="not_comparable", reason="part1 solver_failure")
            row["zone_states"] = zstate
            return row
        A1 = sum(_cents(demand[z]) for z in ch1) / D_cents
        expo = {(z, cd.route): len(library) - len(cd.links) for z, cs in elig.items() for cd in cs}
        min_cents = math.ceil((A1 - G.LOSS_LIMIT_PP / 100) * D_cents - 1e-9)
        st2, ch2 = solve(elig, demand, c, sc.units, exposure=expo, min_cents=max(min_cents, 0))
        if st2 == "solver_failure":
            row["part1"] = dict(status=st1, served=sorted(ch1), A=round(A1, 4), B=None)
            row["part2"] = dict(status=st2, served=None, A=None, B=None)
            row["comparison"] = dict(outcome="not_comparable", reason="part2 solver_failure")
            row["zone_states"] = zstate
            return row
        cov, excluded = self._stress({"part1": ch1, "part2": ch2}, library, D_cents, valid_links)
        n = len(cov["part1"])
        B = {k: (sum(v) / n if n else None) for k, v in cov.items()}
        A2 = sum(_cents(demand[z]) for z in ch2) / D_cents
        row["zone_states"] = zstate        # eligibility (eligible / unreachable / over_time_limit); final states are per plan
        for name, st, ch, A in (("part1", st1, ch1, A1), ("part2", st2, ch2, A2)):
            row[name] = dict(status=st, served=sorted(ch), routes={z: list(cd.route) for z, cd in ch.items()},
                             units_used=sum(units_needed(demand[z], c) for z in ch),
                             A=round(A, 4), B=None if B[name] is None else round(B[name], 4),
                             zone_states={z: ("served" if z in ch else ("unserved_capacity" if zstate[z] == "eligible" else zstate[z]))
                                          for z in zstate})
        row["stress"] = dict(library_size=len(library), cases_evaluated=n,
                             excluded=[dict(link=a, reason=b) for a, b in excluded])
        if B["part1"] is None:
            row["comparison"] = dict(outcome="not_comparable", reason="no valid stress cases")
        else:
            dA, dB = (A2 - A1) * 100, (B["part2"] - B["part1"]) * 100
            if dB > G.TIE_BAND_PP and dA >= -G.LOSS_LIMIT_PP - 1e-9:
                o = "part2_wins"
            elif dB < -G.TIE_BAND_PP:
                o = "part1_wins"
            else:
                o = "tie"
            row["comparison"] = dict(outcome=o, A_diff_pp=round(dA, 3), B_diff_pp=round(dB, 3))
        return row
