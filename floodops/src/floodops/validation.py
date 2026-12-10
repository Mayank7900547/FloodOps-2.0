"""
Response Plan Validation Engine ("Validation checks WHETHER IT STILL WORKS.").

Stress-tests an existing ResponsePlan against a set of failure scenarios
(additional chokepoint breaks, in this prototype) and reports:
  - PASS / FAIL per scenario (does every zone the plan currently serves
    remain reachable via its assigned checkpoint and route?),
  - whether the plan is still fully feasible, partially feasible (some
    zones drop out), or completely infeasible (every zone drops out),
  - area-coverage percentage before/after, for the "robustness" comparison
    slide (Plan B Part 1 vs Part 2 style output).

Validation NEVER re-optimizes or produces a new plan itself -- it only
evaluates a given plan and, on failure, emits a re-optimization SIGNAL for
the Response Optimization Engine to act on. That separation of concerns
(validation diagnoses, optimization prescribes) is the one thing this
module is not allowed to blur.
"""

from __future__ import annotations
from dataclasses import dataclass

from . import geography as geo
from . import roadgraph as rg
from .optimization import ResponsePlan


@dataclass
class ValidationResult:
    plan_label: str
    scenario_chokepoints: list[str]   # cumulative failed chokepoints tested against
    zones_still_served: list[str]
    zones_now_failed: list[str]
    coverage_before_pct: float
    coverage_after_pct: float
    passed: bool                      # True iff every originally-served zone is still served
    status: str                       # "feasible" | "partially_infeasible" | "completely_infeasible"
    reoptimization_signal: bool       # True iff optimization engine should be invoked again


def _route_still_valid(graph, route: list[str]) -> bool:
    """A route is still valid iff every consecutive edge in it still exists
    in the (failure-updated) graph."""
    for a, b in zip(route, route[1:]):
        if not graph.has_edge(a, b):
            return False
    return True


def stress_test(plan: ResponsePlan, additional_failed_chokepoints: list[str]) -> ValidationResult:
    """Evaluate `plan` under the network state produced by adding
    `additional_failed_chokepoints` on top of whatever was already failed
    when the plan was generated."""
    cumulative_failures = sorted(set(plan.failed_chokepoints) | set(additional_failed_chokepoints))
    base_graph = rg.build_graph()
    graph = rg.apply_failures(base_graph, cumulative_failures)

    originally_served = [a.zone for a in plan.assignments if a.served]
    still_served = []
    now_failed = []

    for a in plan.assignments:
        if not a.served:
            continue
        if a.route and _route_still_valid(graph, a.route):
            still_served.append(a.zone)
        else:
            now_failed.append(a.zone)

    total_zones = len(plan.assignments)
    coverage_before = round(100 * len(originally_served) / total_zones, 1) if total_zones else 0.0
    coverage_after = round(100 * len(still_served) / total_zones, 1) if total_zones else 0.0

    passed = len(now_failed) == 0
    if passed:
        status = "feasible"
    elif len(still_served) == 0:
        status = "completely_infeasible"
    else:
        status = "partially_infeasible"

    return ValidationResult(
        plan_label=plan.label,
        scenario_chokepoints=cumulative_failures,
        zones_still_served=still_served,
        zones_now_failed=now_failed,
        coverage_before_pct=coverage_before,
        coverage_after_pct=coverage_after,
        passed=passed,
        status=status,
        # Validation signals re-optimization on ANY failure (partial or
        # complete) -- it is the optimizer's job to decide how much of the
        # plan actually needs to change.
        reoptimization_signal=not passed,
    )


def future_scenario_coverage(plan: ResponsePlan, scenario_sets: dict[str, list[str]]) -> dict[str, ValidationResult]:
    """Run `plan` through several named future/simulated failure scenarios
    (e.g. {'current_conditions': [], 'after_another_bridge_breaks': ['bridge_3']})
    for the Plan B 'area coverage testing' robustness comparison."""
    return {
        scenario_name: stress_test(plan, extra_failures)
        for scenario_name, extra_failures in scenario_sets.items()
    }
