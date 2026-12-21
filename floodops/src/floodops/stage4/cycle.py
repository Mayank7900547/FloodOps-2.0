"""Stage 4: the COORDINATOR (`Cycle`) and the snapshot it records (SYNTHETIC; prototype).

WHAT IT IS. A thin loop that runs, in a fixed order, what the five responsibilities already do: incoming information is folded into
the operational state by the adaptation engine (which notifies), the ML engine may refresh its predictions, and the optimization
engine's `respond` is called ONCE per step with the new state and its own previous response. After each step the cycle records one
SNAPSHOT: plain data assembled from the engines' own outputs, which is all the dashboard displays.

WHAT IT MUST NOT DO (a test scans this source). It makes no decision: it does not check plan validity, choose a plan type, call a
planner or repair rule, build or change an assignment, or open a link. Which updates arrive, and when an ML refresh happens, is
decided by the CALLER (a scripted scenario, a test, later a live feed). The cycle never changes a state: updates go through
`AdaptationEngine.update`, and `respond` only reads the state.

SNAPSHOT. Every value is copied from an engine output: the state and its history (adaptation), the ML impact and link-risk
predictions (ML), and the response record, pool and zone table (optimization). The only arithmetic here is reading fields back out
(for example a zone's route from the plan the planner returned). A test checks that every plan route in a snapshot is an object the
optimizer returned. Everything is labelled SYNTHETIC; demand is a simulated index, not people.
"""
from __future__ import annotations
from . import operational_state as OS
from . import response as RS
from .allocation import units_needed
from ..impact_prediction import predict_impact
from . import link_risk as LR
from ..world.residual import build_residual_state

LABEL = "SYNTHETIC"


def _impact_panel(pred, models) -> dict:
    return dict(label=LABEL, kind="predicted_zone_impact", rainfall_mm_hr=pred.rainfall_mm_hr,
                basis="ML estimate trained on simulator-generated scenarios; not real incident data",
                zones=[dict(zone_id=z.zone_id, intervention=z.intervention, severity=z.predicted_severity, risk=z.predicted_risk,
                            demand=z.predicted_demand, demand_score=z.demand_score, rank=z.impact_rank, high_impact=z.high_impact)
                       for z in pred.zones],
                model_metrics={k: v for k, v in models.metrics.items()})


class Cycle:
    def __init__(self, world, settings: RS.ResponseSettings, impact_models, link_models, provenance: str = LABEL):
        self.world, self.settings = world, settings
        self.impact_models, self.link_models = impact_models, link_models
        self.engine = OS.AdaptationEngine(OS.initial_state(provenance))
        self.prior = None
        self.snapshots = []
        self._ml = dict(impact=None, link_risk=None)
        self._notified = []
        self.engine.subscribe(lambda state, entry: self._notified.append(f"{entry.tier}:{entry.kind}"))

    # ------------------------------------------------------------------------------------------ ML refresh (the caller decides when)
    def ml_impact(self, rain: float, interventions: dict | None = None):
        """(updates, panel): the ML engine's zone-impact prediction for a forecast, as predicted-tier updates."""
        st = build_residual_state(self.world, rain, interventions or {})
        pred = predict_impact(self.world, st, self.impact_models)
        ups = [OS.RainfallForecast(rain)] + [OS.ZoneImpactPredicted(z.zone_id, z.predicted_severity, z.predicted_demand) for z in pred.zones]
        return ups, ("impact", _impact_panel(pred, self.impact_models))

    def ml_link_risk(self, rain: float, interventions: dict | None = None):
        """(updates, panel): the ML engine's link flood-block risk for a forecast, as predicted-tier updates."""
        st = build_residual_state(self.world, rain, interventions or {})
        pred = LR.predict_link_risk(self.world, st, self.link_models)
        return [OS.LinkFailureRisk(l.link_id, l.risk) for l in pred.links], ("link_risk", pred.as_dict())

    # ------------------------------------------------------------------------------------------ one step
    def step(self, key: str, title: str, story: str, updates=(), panels=(), source: str = "") -> dict:
        before = len(self.engine.state.history)
        self._notified = []
        for u in updates:
            self.engine.update(u, source)                      # adaptation: fold in, keep history, notify
        for name, panel in panels:
            self._ml[name] = dict(panel, refreshed_at_step=len(self.snapshots))
        state = self.engine.state
        resp = RS.respond(self.world, state, self.settings, self.prior)      # optimization: reads the state, decides for itself
        snap = self._snapshot(key, title, story, state, before, resp, [n for n, _ in panels])
        self.prior = resp
        self.snapshots.append(snap)
        return snap

    # ------------------------------------------------------------------------------------------ the record
    def _snapshot(self, key, title, story, state, before, resp, refreshed) -> dict:
        d = resp.as_dict()
        c = self.settings.capacity_per_unit
        demand = {z: dm for z, sv, dm in state.predicted.zone_impact}
        sev = {z: sv for z, sv, dm in state.predicted.zone_impact}
        active = resp.active
        zones = []
        for z in self.world.zones:
            a = None if active is None else active.assignments.get(z.zone_id)
            zones.append(dict(zone_id=z.zone_id, name=z.name, demand=demand.get(z.zone_id), severity=sev.get(z.zone_id),
                              units_needed=None if z.zone_id not in demand else units_needed(demand[z.zone_id], c),
                              state=None if active is None else active.zone_states.get(z.zone_id),
                              route=None if a is None else list(a.route), minutes=None if a is None else round(a.minutes, 4)))
        prev = self.prior
        activated = None
        if resp.decision == "activated_prepared" and prev is not None:
            for pp in prev.prepared:
                if pp.plan is not None and set(pp.assumed_failed) == set(state.confirmed.failed_links):
                    activated = dict(trigger_link=pp.trigger_link, reason=pp.reason, candidates=list(pp.candidates))
        sd = state.as_dict()
        new_hist = sd["history"][before:]
        return dict(
            label=LABEL, key=key, index=len(self.snapshots), title=title, story=story,
            notified=list(self._notified), revision=state.revision, provenance=state.provenance,
            state=dict(confirmed=sd["confirmed"],
                       predicted=dict(rainfall_forecast_mm_hr=sd["predicted"]["rainfall_forecast_mm_hr"],
                                      link_failure_risk=sd["predicted"]["link_failure_risk"],
                                      zone_impact=sd["predicted"]["zone_impact"])),
            history_new=new_hist, history_total=len(sd["history"]),
            ml=dict(impact=self._ml["impact"], link_risk=self._ml["link_risk"], refreshed=list(refreshed),
                    risk_threshold=self.settings.risk_threshold),
            optimizer=dict(
                response=d,
                pool=dict(units_available=state.confirmed.units_available,
                          units_used=None if active is None else active.units_used,
                          units_idle=None if active is None else state.confirmed.units_available - active.units_used,
                          unit_type="response unit (one interchangeable pool)"),
                zones=zones, activated_from_prepared=activated,
                previous_active_label=None if prev is None or prev.active is None else prev.active.label,
                demand_unit="simulated demand index (not people)"),
        )
