# Final dashboard build

    python dashboard/build_final_dashboard.py --base FloodOps_Dashboard_20_bridge1_first.html --out FloodOps_Dashboard_final.html

Inputs: the Bridge-1-first dashboard (made with `scripts/regen_dashboard_stories.py --first bridge_1 --second bridge_2`),
the prabhag population layer (`population_layer.py`, `zone_population_estimates.json`, `prabhag_assignment_review.csv`),
and the separate Approved Reference Demo dataset (`ml_reference_demo.json`, embedded as `D.ml_reference_demo`).
Test: `FLOODOPS_FINAL_HTML=FloodOps_Dashboard_final.html pytest tests/test_dashboard_pipeline.py`
Requires `src/floodops/stage4/response.py` with the `assignments` / `risk_weighted_stress` patch.

## Shared scenario service (optional)

    python dashboard/scenario_server.py --html FloodOps_Dashboard_final.html --port 8765 --state scenario_state.json
    # open http://127.0.0.1:8765/ in any number of windows: one scenario id, one clock, one event history

Opened as a plain file the dashboard stays static (as before). Test: `pytest tests/test_scenario_server.py`.
