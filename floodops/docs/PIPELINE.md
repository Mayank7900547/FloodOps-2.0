# How the dashboard HTML is produced

Engine (Python, `src/floodops`)  ->  embedded story data  ->  single-file dashboard  ->  patch scripts  ->  final HTML

1. `scripts/build_dashboard.py` builds the base dashboard from the engine (`dashboard/dashboard_template.html` + data).
2. `scripts/regen_dashboard_stories.py DATA.json OUT.json --first bridge_1 --second bridge_2` replays the scripted stories through the engine with Bridge 1 failing first. `--check` must report 0 diffs.
3. `dashboard/build_final_dashboard.py --base <bridge1_first.html> --out <final.html>` embeds the prabhag population layer and the Approved Reference Demo data and patches priority bands.
4. Patch scripts (each asserts a unique anchor and fails loudly on a changed base): `apply_timeline_fix.py`, `apply_final_audit.py`, `apply_event_ledger.py`, `apply_ml_logic.py`, `apply_ml_bridge_map.py`, `apply_ml_play.py`.
5. Final single-file page: `FloodOps_Dashboard_final.html` (see GitHub Releases).

Standalone Drainage Simulation (not part of the chain above)
- `src/floodops/drainage/` (model + `scenario_config.json` = single source of truth), `dashboard/drainage_template.html` + `drainage_app.js`.
- `python scripts/build_drainage_dashboard.py` writes the single-file page; `python scripts/serve_drainage.py` serves it with live model runs.
- Synthetic demonstration: not connected to the live Bridge/ML/Resource Allocation scenario.

Missing from this hand-over (needed to rebuild the final HTML from scratch): the base `bridge1_first` HTML, `apply_ml_fit.py`, and the merge step that produced `fix3_merged`.

## Drainage map update (21-12-2026)

    python dashboard/apply_drainage_map.py FloodOps_Dashboard_20_integrated_v8.html FloodOps_Dashboard_final.html

Applies to the integrated dashboard. The standalone Drainage Simulation (`drainage_template.html`, `drainage_app.js`) now carries the same page (map, arrows, Auto Play), so `build_drainage_dashboard.py` and `serve_drainage.py` / `Start-Drainage.bat` show it too.

    python dashboard/apply_takeaways_fix.py FloodOps_Dashboard_final.html FloodOps_Dashboard_final.html

Key Takeaways card fix (provenance line moved into the card header, tighter list); already included in the standalone template.
The `v8` input is a generated file and is not in the repository.
