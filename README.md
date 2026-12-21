# FloodOps 2.0

**An AI-assisted urban flood mitigation and adaptive emergency-response planning research prototype for Andheri East, Mumbai.**

FloodOps explores how simplified flood and drainage scenarios, machine-learning estimates, road-network analysis, constrained resource allocation and operator approval can support emergency-response planning when flooding disrupts access.

> **Research prototype — simulated data.** FloodOps is not an operational emergency-management product. It has no live municipal sensor feed, incident feed or emergency-dispatch integration, and its flood and network assumptions have not been validated for real-world operations.

## Interactive dashboards

- **[Open the integrated FloodOps 2.0 dashboard](https://mayank7900547.github.io/FloodOps-2.0/FloodOps_Dashboard_final.html)** — static, single-file demonstration of the integrated dashboard and its embedded synthetic scenario outputs. On GitHub Pages it does not connect to a remote Python backend.
- **[Open the original Drainage Intervention Simulator](https://mayank7900547.github.io/FloodOps-2.0/)** — the earlier standalone module demonstration retained at `index.html`.

For locally served, engine-backed workflows, clone the repository and follow the setup instructions below. The local server and the static GitHub Pages dashboard have different execution modes; do not assume that a static Pages session is connected to the local Python engine.

## Modules

| Module | Purpose |
|---|---|
| Drainage Simulation | Explores five synthetic drainage-intervention scenarios and their modeled zone-level water-level and road-accessibility effects. |
| ML Predictions | Displays flood-impact and zone-demand estimates, road flood-block risk, stress-test comparisons and a separate approved reference-demo view. |
| Bridge Scenario | Demonstrates the event timeline across initial Plan A, bridge disruptions, adapted planning, contingency preparation and operator approval. |
| Resource Allocation | Demonstrates zone-wise allocation of ambulance and fire-brigade fleets under modeled availability and response-time constraints. |
| Adaptation & Validation | Shows modeled state updates, plan checks and validation information. |

The dashboard is a decision-support demonstration. Module outputs have different provenance: the Drainage Simulation is an independent synthetic scenario model and is not produced by the flood simulator used by the other engine modules.

## Engine and source code

The Python project is in [`floodops/`](floodops/). Important areas include:

- `src/floodops/` — flood simulation, geography, ML impact estimation, optimization and Stage 4 response/adaptation workflows.
- `src/floodops/drainage/` — independent synthetic drainage model and scenario configuration.
- `dashboard/` — dashboard templates, map assets, mode logic and build/patch scripts.
- `scripts/` — build and local server entry points.
- `tests/` — unit, model, dashboard and event-ledger tests.
- `data/` — source manifests, OpenStreetMap extracts and supporting scenario inputs.
- `docs/` — data/design notes, pipeline notes, reference screenshots and known issues.

## Run locally

Use Python 3.10 or later. From the `floodops/` directory:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
$env:PYTHONPATH = "src"
```

On Windows, the launch scripts are:

- `Start-FloodOps.bat` — starts the local dashboard service on `127.0.0.1:8765`.
- `Start-Drainage.bat` — starts the standalone drainage demonstration.

The dashboard build and service details are documented in [`floodops/README.md`](floodops/README.md), [`floodops/docs/PIPELINE.md`](floodops/docs/PIPELINE.md) and [`floodops/docs/RUN_LOCAL.md`](floodops/docs/RUN_LOCAL.md).

## Tests and known issues

Run the drainage model tests:

```powershell
$env:PYTHONPATH = "src"
python -m pytest tests/test_drainage_model.py -q
```

The hand-over notes record known stale dashboard tests and the current limits of the reproducible final-dashboard build pipeline. Review [`floodops/docs/KNOWN_ISSUES.md`](floodops/docs/KNOWN_ISSUES.md) before treating the entire suite or build chain as clean. Passing tests verify behavior against the included synthetic assumptions; they do not establish real-world accuracy.

## Modeling assumptions and limitations

- Drainage capacities, blockage values, water levels, intervention effects, fleet availability and some road/facility attributes are modeled or provisional assumptions.
- The drainage model is a scalar zone-level scenario model, not a calibrated hydraulic or hydrodynamic solver. It does not move water between zones or conserve physical water volume.
- ML labels are generated from simulator scenarios rather than a comprehensive dataset of observed flood incidents. Outputs require validation against real observations.
- Road-failure and bridge-disruption scenarios are simulated inputs; predicted flood-block risk is not a structural bridge-failure forecast.
- Population and demand figures are estimates, not verified headcounts.
- The operator-facing workflow is a prototype. Human approval remains part of the demonstrated decision process; the project does not dispatch real emergency services.

## Data attribution and licences

The code licence is in the repository-root [`LICENSE`](LICENSE) file. Data and derived datasets have separate licensing conditions; review [`floodops/data/DATA_LICENSE.md`](floodops/data/DATA_LICENSE.md) and [`floodops/data/manifest.json`](floodops/data/manifest.json). OpenStreetMap data requires attribution: **© OpenStreetMap contributors** and is subject to ODbL terms. The MIT code licence does not override external data licences.

---

**FloodOps 2.0 — simulated decision-support research prototype.**
