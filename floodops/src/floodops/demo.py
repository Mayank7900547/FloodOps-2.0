"""
End-to-end FloodOps narrative driver.

Reproduces, with REAL computed numbers (not illustrative placeholders),
the exact 5-stage sequence the final hackathon deck describes on its
"HOW FLOODOPS ADAPTS TO CHANGING CONDITIONS" slide:

  1. INITIAL PLAN -- Response Optimization Engine generates Plan A using
     ML predictions and CURRENT real-world constraints (no failures yet).
  2. FIRST DISRUPTION -- Bridge 1 fails. Response Plan Validation Engine
     detects the changed conditions and finds that part of Plan A is no
     longer feasible (partial infeasibility: some routes broke, others
     are untouched).
  3. PLAN ADAPTATION -- Response Optimization Engine ADAPTS Plan A (not a
     full re-solve): reroutes only the zones whose route actually broke,
     preserving every unaffected assignment -> Adapted Plan A.
  4. SECOND DISRUPTION -- Bridge 2 fails on top of Bridge 1. Validation
     evaluates Adapted Plan A under the COMBINED failure and this time
     finds it completely infeasible for at least one previously-served
     zone whose only route also depended on Bridge 2.
  5. CONTINGENCY PLAN -- Response Optimization Engine RE-OPTIMIZES from
     scratch under the updated (both-bridges-failed) constraints -> Plan
     B. Validation then stress-tests Plan B's area coverage under current
     conditions versus an independent FUTURE failure (Bridge 3, which
     never appeared earlier) -- computed for two Plan B candidates:
     Part 1 (pure coverage-maximizing) and Part 2 (robustness-aware),
     mirroring the deck's two-column robustness comparison.

Validation never generates a plan anywhere in this file -- it only
evaluates and signals; every plan object here comes from `optimization.py`.

Run: python -m floodops.demo
"""

from __future__ import annotations

from . import geography as geo
from . import ml_prediction as mlp
from . import optimization as opt
from . import validation as val


def _ensure_model_trained():
    try:
        mlp.load()
    except FileNotFoundError:
        print("[setup] no trained model found -- training now "
              "(simulator-generated data, see ml_prediction.py docstring)...")
        models = mlp.train()
        path = mlp.save(models)
        print(f"[setup] saved model to {path}")
        print(f"[setup] severity R^2={models.severity_r2:.3f}  "
              f"demand R^2={models.demand_r2:.3f}  "
              f"(n_train={models.n_train}, n_test={models.n_test})")


def _demand_dict(rainfall_mm_hr: float) -> dict[str, float]:
    preds = mlp.predict_all_zones(
        rainfall_mm_hr=rainfall_mm_hr,
        intervention_by_zone={z: "none" for z in geo.CATCHMENTS},
    )
    return dict(zip(preds["zone"], preds["predicted_emergency_demand"]))


def _print_plan(plan: opt.ResponsePlan):
    print(f"\n--- {plan.label} (failed chokepoints: {plan.failed_chokepoints or 'none'}) ---")
    for a in plan.assignments:
        status = "OK  " if a.served else "FAIL"
        print(f"  [{status}] {a.zone_name:<28} demand={a.demand_score:6.1f}  {a.reason}")
    print(f"  objective (weighted demand served) = {plan.objective_value}")
    print(f"  unserved zones: {plan.unserved_zones or 'none'}")


def _print_validation(v: val.ValidationResult):
    verdict = "PASS" if v.passed else "FAIL"
    print(f"\n--- Validation: {v.plan_label} under failures {v.scenario_chokepoints} -> {verdict} ---")
    print(f"  status: {v.status}")
    print(f"  coverage before -> after: {v.coverage_before_pct}% -> {v.coverage_after_pct}%")
    if v.zones_now_failed:
        print(f"  zones that dropped out: {v.zones_now_failed}")
    print(f"  re-optimization signal raised: {v.reoptimization_signal}")


def run_narrative(rainfall_mm_hr: float = 95.0) -> dict:
    _ensure_model_trained()

    print(f"\n{'=' * 72}\nFLOODOPS 2.0 -- end-to-end narrative (rainfall = {rainfall_mm_hr} mm/hr)\n{'=' * 72}")

    # ---- ML Prediction Engine ----
    demand = _demand_dict(rainfall_mm_hr)
    print("\n--- ML Prediction Engine: predicted emergency demand ---")
    for zone, d in sorted(demand.items(), key=lambda kv: -kv[1]):
        print(f"  {geo.CATCHMENTS[zone]['name']:<28} demand={d:6.1f}")

    # ---- 1. INITIAL PLAN: Plan A under current (no-failure) constraints ----
    plan_a = opt.generate_plan(demand, failed_chokepoints=[], label="Plan A")
    _print_plan(plan_a)

    # ---- 2. FIRST DISRUPTION: Bridge 1 fails. Validation checks Plan A. ----
    v_first = val.stress_test(plan_a, additional_failed_chokepoints=["bridge_1"])
    _print_validation(v_first)

    # ---- 3. PLAN ADAPTATION: optimizer adapts Plan A (partial, preserves
    #         feasible portions) using validation's feedback ----
    adapted = None
    if v_first.reoptimization_signal:
        adapted = opt.adapt_plan(plan_a, new_failed_chokepoints=["bridge_1"], label="Adapted Plan A")
        _print_plan(adapted)

    # ---- 4. SECOND DISRUPTION: Bridge 2 fails on top of Bridge 1.
    #         Validation evaluates ADAPTED Plan A under the combined failure ----
    v_second = None
    if adapted:
        v_second = val.stress_test(adapted, additional_failed_chokepoints=["bridge_2"])
        _print_validation(v_second)

    # ---- 5. CONTINGENCY PLAN: full re-optimization -> Plan B ----
    plan_b_part1 = plan_b_part2 = None
    if v_second and v_second.reoptimization_signal:
        combined_failures = v_second.scenario_chokepoints  # bridge_1 + bridge_2
        plan_b_part1 = opt.reoptimize_plan(
            demand, failed_chokepoints=combined_failures,
            label="Plan B -- Part 1 (coverage-maximizing)", robustness_weight=0.0,
        )
        _print_plan(plan_b_part1)

        plan_b_part2 = opt.reoptimize_plan(
            demand, failed_chokepoints=combined_failures,
            label="Plan B -- Part 2 (robustness-aware)", robustness_weight=4000.0,
        )
        _print_plan(plan_b_part2)

        v_plan_b = val.stress_test(plan_b_part1, additional_failed_chokepoints=[])
        _print_validation(v_plan_b)

    # ---- Stress-test both Plan B candidates against a FUTURE, independent
    #      failure (Bridge 3) that never appeared earlier ----
    robustness_report = {}
    if plan_b_part1 and plan_b_part2:
        scenarios = {
            "current_conditions": [],
            "after_another_bridge_breaks": ["bridge_3"],
        }
        print("\n--- Plan B: area-coverage robustness, real computed values ---")
        for label, plan in [("Part 1", plan_b_part1), ("Part 2", plan_b_part2)]:
            report = val.future_scenario_coverage(plan, scenarios)
            robustness_report[label] = report
            before = report["current_conditions"].coverage_after_pct
            after = report["after_another_bridge_breaks"].coverage_after_pct
            drop = round(before - after, 1)
            print(f"  {label:<8} current={before}%  after another bridge breaks={after}%  "
                  f"drop={drop}pp")

    return dict(
        rainfall_mm_hr=rainfall_mm_hr,
        demand=demand,
        plan_a=plan_a,
        validation_first_disruption=v_first,
        adapted_plan_a=adapted,
        validation_second_disruption=v_second,
        plan_b_part1=plan_b_part1,
        plan_b_part2=plan_b_part2,
        robustness_report=robustness_report,
    )


if __name__ == "__main__":
    run_narrative()
