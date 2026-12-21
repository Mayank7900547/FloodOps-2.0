# FloodOps 2.0: simulated urban flood response and adaptive planning (Andheri East, Mumbai)

A **synthetic, simulated** decision-support prototype. It uses a real study area (OpenStreetMap roads, real hospital locations) with a simplified
flood model, a road network, an optimization/response engine and an operator-approval workflow. It is not an operational system and makes no
claim of real-time data, calibrated hydraulics or surveyed drain/road conditions.

The response depot is location real, role and fleet simulated: its position comes from the study area, but what it does and the vehicles it holds are simulated.

## Modules
| Module | Where |
|---|---|
| Engine: routing, optimization, adaptation, validation | `src/floodops/` |
| Bridge Scenario (event timeline, Plan A / Adapted A / Plan B, operator approval) | dashboard tab, built by `scripts/` + `dashboard/` |
| ML Predictions (Live Engine and Approved Reference Demo) | `dashboard/ml_modes.*`, `apply_ml_*.py` |
| Resource Allocation | dashboard tab |
| **Drainage Simulation** (standalone, synthetic) | `src/floodops/drainage/`, `dashboard/drainage_*` |

## Quick start
```
pip install -r requirements.txt            # engine
pip install -r requirements-dev.txt        # tests (+ `playwright install chromium` for UI tests)
set PYTHONPATH=src                         # Windows;  export PYTHONPATH=src on macOS/Linux

python scripts/build_dashboard.py out.html           # base dashboard
python scripts/build_drainage_dashboard.py           # -> FloodOps_Drainage_Simulation.html (opens as a plain file)
python scripts/serve_drainage.py --port 8766         # drainage with live Python model runs
```
Windows: `Start-FloodOps.bat`, `Start-Drainage.bat`.

The integrated static dashboard is published at the repository root as `FloodOps_Dashboard_final.html` (GitHub Pages). It uses embedded synthetic scenario outputs and does not connect to a remote Python service. The existing root `index.html` remains the earlier drainage-module demonstration. For locally served engine-backed workflows, use `Start-FloodOps.bat`; for the standalone drainage model, use `Start-Drainage.bat`.

## Tests
```
pytest -n 4 tests/ --ignore=tests/test_drainage_dashboard.py          # engine + unit tests
pytest tests/test_drainage_model.py tests/test_drainage_dashboard.py   # drainage (41 tests)
FLOODOPS_FINAL_HTML=path/to/FloodOps_Dashboard_final.html pytest tests/test_final_audit.py tests/test_ml_logic.py tests/test_event_ledger.py
```
Status and the 5 known stale tests: `docs/KNOWN_ISSUES.md`.

## Data and licences
© OpenStreetMap contributors (ODbL), GHS-POP and WorldPop (population cross-checks), BMC ward data. See `data/DATA_LICENSE.md`. Large rasters are not in the repo.

## Layout
`src/` engine and drainage package · `scripts/` build/serve · `dashboard/` templates, patch scripts, ML mode assets · `tools/` data export ·
`data/` OSM extracts and manifest · `models/` trained models · `tests/` · `docs/` (pipeline, known issues, reference screenshots)

Code licence: see the repository-root `LICENSE` file (MIT). External and derived datasets have separate terms; review `data/DATA_LICENSE.md` and `data/manifest.json`. The MIT code licence does not replace or override data licences such as ODbL.
