"""Stage 4: the OPERATIONAL STATE and the ADAPTATION engine (SYNTHETIC; prototype; REBUILT from the author's description).

RESPONSIBILITY (and nothing else). The adaptation engine folds incoming information into the operational state and keeps an
append-only history of every accepted update. It then NOTIFIES subscribers that the state changed. It does not look at what
subscribers do with the notification.

It must NOT, and this module contains no code that could: check whether any response plan is still valid, decide whether
re-planning is needed, choose or call any planner or repair rule, choose between plan variants, or create or modify any
assignment or route. The state holds no plan at all. Those decisions belong to the optimization engine, which READS the state.
A test scans this module's source for planning vocabulary and imports.

TWO TIERS, kept apart.
  confirmed  : facts that HAVE happened (link failed, link restored, observed rainfall, observed units). Only this tier describes
               the real road situation. `failed_links` changes only through LinkFailed / LinkRestored.
  predicted  : what is LIKELY (rainfall forecast, link-failure risk, per-zone impact and demand from ML). A prediction never
               closes a link and never edits the confirmed tier. A predicted failure risk is not a confirmed failure.

Any number of failures, in any order, is accepted (there is no cap). Restoration removes a failure. Link and zone ids are opaque
strings here; checking them against the world is the reader's job. No wall clock is read (a revision counter orders history).
Every state carries a provenance label (default "SYNTHETIC"): values are simulator-based estimates, not validated data.
"""
from __future__ import annotations
from dataclasses import dataclass, field, replace
from math import isfinite

PROVENANCE_DEFAULT = "SYNTHETIC"


class StateUpdateError(ValueError):
    """An update was refused. The state is unchanged."""


# ---------------------------------------------------------------------------------------------------- incoming records
@dataclass(frozen=True)
class LinkFailed:           link_id: str                      # confirmed
@dataclass(frozen=True)
class LinkRestored:         link_id: str                      # confirmed
@dataclass(frozen=True)
class RainfallObserved:     mm_hr: float                      # confirmed
@dataclass(frozen=True)
class UnitsObserved:        units: int                        # confirmed
@dataclass(frozen=True)
class RainfallForecast:     mm_hr: float                      # predicted
@dataclass(frozen=True)
class LinkFailureRisk:      link_id: str; risk: float         # predicted, 0..1; never closes a link
@dataclass(frozen=True)
class ZoneImpactPredicted:  zone_id: str; severity: float; demand: float   # predicted (ML)


CONFIRMED = (LinkFailed, LinkRestored, RainfallObserved, UnitsObserved)
PREDICTED = (RainfallForecast, LinkFailureRisk, ZoneImpactPredicted)


@dataclass(frozen=True)
class ConfirmedState:
    failed_links: tuple = ()                 # in confirmation order
    rainfall_mm_hr: float | None = None
    units_available: int | None = None


@dataclass(frozen=True)
class PredictedState:
    rainfall_forecast_mm_hr: float | None = None
    link_failure_risk: tuple = ()            # ((link_id, risk), ...) sorted by link id
    zone_impact: tuple = ()                  # ((zone_id, severity, demand), ...) sorted by zone id


@dataclass(frozen=True)
class HistoryEntry:
    revision: int
    tier: str                                # "confirmed" | "predicted"
    kind: str                                # the record's class name
    payload: tuple                           # ((field, value), ...)
    before: object
    after: object
    source: str


@dataclass(frozen=True)
class OperationalState:
    revision: int = 0
    provenance: str = PROVENANCE_DEFAULT
    confirmed: ConfirmedState = field(default_factory=ConfirmedState)
    predicted: PredictedState = field(default_factory=PredictedState)
    history: tuple = ()

    def as_dict(self) -> dict:
        return dict(revision=self.revision, provenance=self.provenance,
                    confirmed=dict(failed_links=list(self.confirmed.failed_links), rainfall_mm_hr=self.confirmed.rainfall_mm_hr,
                                   units_available=self.confirmed.units_available),
                    predicted=dict(rainfall_forecast_mm_hr=self.predicted.rainfall_forecast_mm_hr,
                                   link_failure_risk={l: r for l, r in self.predicted.link_failure_risk},
                                   zone_impact={z: dict(severity=s, demand=d) for z, s, d in self.predicted.zone_impact}),
                    history=[dict(revision=h.revision, tier=h.tier, kind=h.kind, payload=dict(h.payload), before=h.before,
                                  after=h.after, source=h.source) for h in self.history])


def initial_state(provenance: str = PROVENANCE_DEFAULT) -> OperationalState:
    if not isinstance(provenance, str) or not provenance.strip():
        raise StateUpdateError("provenance label is required")
    return OperationalState(provenance=provenance)


# ---------------------------------------------------------------------------------------------------- validation helpers
def _id(x, what):
    if not isinstance(x, str) or not x.strip():
        raise StateUpdateError(f"{what} must be a non-empty string")
    return x


def _num(x, what, lo=0.0, hi=None):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not isfinite(x) or x < lo or (hi is not None and x > hi):
        raise StateUpdateError(f"{what} must be a finite number >= {lo}" + (f" and <= {hi}" if hi is not None else ""))
    return float(x)


def apply_update(state: OperationalState, event, source: str = "") -> OperationalState:
    """Pure: returns a NEW state with one more history entry, or raises StateUpdateError (the input state is never altered)."""
    c, p = state.confirmed, state.predicted
    if isinstance(event, LinkFailed):
        l = _id(event.link_id, "link_id")
        if l in c.failed_links:
            raise StateUpdateError(f"link {l!r} is already confirmed failed")
        before, after = c.failed_links, c.failed_links + (l,)
        c, tier = replace(c, failed_links=after), "confirmed"
    elif isinstance(event, LinkRestored):
        l = _id(event.link_id, "link_id")
        if l not in c.failed_links:
            raise StateUpdateError(f"link {l!r} is not confirmed failed, so it cannot be restored")
        before, after = c.failed_links, tuple(x for x in c.failed_links if x != l)
        c, tier = replace(c, failed_links=after), "confirmed"
    elif isinstance(event, RainfallObserved):
        before, after = c.rainfall_mm_hr, _num(event.mm_hr, "observed rainfall")
        c, tier = replace(c, rainfall_mm_hr=after), "confirmed"
    elif isinstance(event, UnitsObserved):
        if isinstance(event.units, bool) or not isinstance(event.units, int) or event.units < 0:
            raise StateUpdateError("observed units must be an integer >= 0")
        before, after = c.units_available, event.units
        c, tier = replace(c, units_available=after), "confirmed"
    elif isinstance(event, RainfallForecast):
        before, after = p.rainfall_forecast_mm_hr, _num(event.mm_hr, "forecast rainfall")
        p, tier = replace(p, rainfall_forecast_mm_hr=after), "predicted"
    elif isinstance(event, LinkFailureRisk):
        l, r = _id(event.link_id, "link_id"), _num(event.risk, "failure risk", 0.0, 1.0)
        before = p.link_failure_risk
        after = tuple(sorted([x for x in before if x[0] != l] + [(l, r)]))
        p, tier = replace(p, link_failure_risk=after), "predicted"
    elif isinstance(event, ZoneImpactPredicted):
        z, sv, dm = _id(event.zone_id, "zone_id"), _num(event.severity, "severity"), _num(event.demand, "demand")
        before = p.zone_impact
        after = tuple(sorted([x for x in before if x[0] != z] + [(z, sv, dm)]))
        p, tier = replace(p, zone_impact=after), "predicted"
    else:
        raise StateUpdateError(f"unknown update record: {type(event).__name__}")
    rev = state.revision + 1
    entry = HistoryEntry(rev, tier, type(event).__name__, tuple(sorted(vars(event).items())), before, after, str(source))
    return OperationalState(rev, state.provenance, c, p, state.history + (entry,))


class AdaptationEngine:
    """Holds the current state, applies accepted updates and notifies subscribers `callback(state, entry)` after each one.

    If a subscriber raises, the error propagates from `update`; the new state has already been committed (`engine.state`)."""

    def __init__(self, state: OperationalState | None = None):
        self._state = state if state is not None else initial_state()
        self._subscribers: list = []

    @property
    def state(self) -> OperationalState:
        return self._state

    def subscribe(self, callback) -> None:
        if not callable(callback):
            raise TypeError("subscriber must be callable")
        self._subscribers.append(callback)

    def update(self, event, source: str = "") -> OperationalState:
        new = apply_update(self._state, event, source)       # refused -> raises, nothing changes, nobody is notified
        self._state = new
        for cb in list(self._subscribers):
            cb(new, new.history[-1])
        return new
