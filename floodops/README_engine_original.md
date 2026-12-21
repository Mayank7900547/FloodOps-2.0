# FloodOps 2.0

**An AI-assisted urban flood-response planning research prototype for Andheri East, Mumbai.**

FloodOps explores how a simplified flood simulation, machine-learning estimates, road-network analysis and constrained optimization can support emergency-response planning when urban flooding disrupts access.

> **Project status: research prototype / work in progress.** This repository contains implemented engine modules and tests, but it is not a finished operational product. There is no deployed operations dashboard, no live sensor integration, and no validated real-world dispatch capability.

## The problem

During urban flooding, road accessibility and emergency demand can change. A response plan that was feasible before a road disruption may no longer be useful. FloodOps investigates a workflow that models a flood scenario, estimates zone-level impact, generates response assignments and evaluates how plans behave under additional network disruptions.

## System workflow

1. **Scenario and world model** — represents zones, facilities, drainage assets and a simplified road network for the Andheri East study area.
2. **Drainage / residual flood simulation** — applies modeled drainage interventions and estimates zone-level residual flood conditions.
3. **ML impact prediction** — estimates flood severity and emergency demand from simulator-generated scenarios.
4. **Response optimization** — assigns response resources to reachable zones under modeled network constraints.
5. **Plan repair and validation** — checks and repairs plans after modeled link failures, and evaluates fixed plans under additional stress cases.
6. **Operator-facing dashboard** — planned; not implemented in this repository snapshot.

The architecture diagram is currently available in the FloodOps presentation deck. It has not been recreated as a standalone repository asset yet.

## Current code areas

| Area | Main files | Purpose |
|---|---|---|
| Flood / drainage simulation | `src/floodops/simulator.py`, `world/residual.py` | Modeled drainage interventions and residual zone conditions |
| Geographic and road model | `src/floodops/geography.py`, `roadgraph.py`, `world/` | Study-area representation, graph and world-state construction |
| ML prediction | `src/floodops/ml_prediction.py`, `impact_prediction.py` | Simulator-trained prediction of impact and demand |
| Response optimization | `src/floodops/optimization.py`, `stage4/planning.py`, `stage4/allocation.py` | Resource-to-zone planning under modeled constraints |
| Adaptation / repair logic | `src/floodops/stage4/repair.py` | Plan repair logic for modeled disruptions; this is not a complete live operational adaptation service |
| Integrated drainage-to-response scenario | `src/floodops/stage4/integrated.py` | Synthetic scenario in which a drainage intervention changes residual flooding, ML impact estimates, road closures and the Plan A optimization |
| Operational state and adaptation engine | `src/floodops/stage4/operational_state.py` | Folds modeled updates (link failures, rainfall, units, forecasts, predicted risk) into a confirmed / predicted state with history; prototype, it does not plan |
| Response workflow | `src/floodops/stage4/response.py` | `respond()` reads the state and chooses Plan A, an adapted Plan A or a contingency Plan B, and prepares contingency plans in advance; prototype |
| ML link flood-block risk | `src/floodops/stage4/link_risk.py` | Simulator-trained estimate of the chance each road is flood-blocked; a warning input to the optimizer, not a structural-failure model |
| Zone what-if solver | `src/floodops/stage4/whatif.py` | Hypothetical scenarios typed by an operator (people, units, minutes); exact optimizer with an independent brute-force check |
| Coordinator, story and dashboard | `src/floodops/stage4/cycle.py`, `story.py`, `dashboard/`, `scripts/build_dashboard.py`, `scripts/serve_dashboard.py` | Runs the scripted incident story through the real engines and shows it in a single-file dashboard (seven tabs, including Bridge Scenario and Resource Allocation; map with bundled OpenStreetMap roads); the local app runs the two-fleet allocation solver live; simulated data only |
| Two-fleet allocation | `src/floodops/stage4/fleetplan.py`, `bridge.py` | `fleetplan`: exhaustive exact search (cross-checked with CP-SAT) over which zones to serve with an ambulance fleet and a fire-brigade fleet, for hypothetical operator-entered scenarios; `bridge`: independent validation checks and plain-language 'why' facts for the bridge scenario |
| Stress testing and sequence checks | `src/floodops/validation.py`, `src/floodops/stage4/` | Fixed-plan stress evaluation, scenario runners and sequence checks |
| Tests | `tests/` | Automated checks for individual modules and workflows |
| Data provenance | `data/manifest.json`, `data/DATA_LICENSE.md` | Source notes, status and licensing information for included data |

## Important modeling assumptions and limitations

- **Synthetic / provisional model inputs:** drainage capacities, blockages, resource availability, some facilities and parts of the road graph are modeled assumptions. They are not a verified operational inventory.
- **Simplified flood model:** the drainage simulator is a proxy, not a calibrated hydraulic or hydrodynamic model. Do not interpret its zone-level values as measured flood depths or claim that it physically routes water between zones.
- **ML training data:** model labels are generated by this project's simulator, not by a comprehensive dataset of observed flood incidents. Predictions therefore reflect the simulator's assumptions and require validation against real observations.
- **Depot:** the depot is real in location only (location real, role and fleet simulated).
- **Geographic accuracy:** the study-area representation is provisional. The data manifest and data notes identify source status; downloaded or checked data should not be described as integrated into the engines unless the code actually uses it.
- **No live operations:** no live municipal sensor feed, incident feed, emergency dispatch integration or production dashboard is included.
- **Decision support only:** this work is an experimental planning prototype, not an autonomous dispatch system or a substitute for emergency-management authorities.

## Repository structure

```text
floodops/
├── src/floodops/       # simulation, ML, optimization and validation modules
│   ├── world/          # modeled world and residual flood state
│   └── stage4/         # planning, repair, stress evaluation and sequence checks
├── tests/              # automated tests
├── data/               # data manifest, source extracts and model inputs
├── docs/               # design notes and Stage 4 contract
├── scripts/            # supporting data / grid scripts
├── requirements.txt
└── README.md
```

## Setup

Use Python 3.10 or later (the project has not yet been packaged as an installable application).

```bash
git clone https://github.com/Mayank7900547/FloodOps-2.0.git
cd FloodOps-2.0/floodops
python -m venv .venv
```

Activate the environment, then install dependencies:

```bash
# Windows PowerShell
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# macOS / Linux
source .venv/bin/activate
pip install -r requirements.txt
```

## Running the current demo

From the `floodops/` folder (the one that contains `src/` and `tests/`):

```bash
# macOS / Linux
PYTHONPATH=src python -m floodops.demo

# Windows PowerShell
$env:PYTHONPATH = "src"
python -m floodops.demo
```

### Dashboard

```bash
PYTHONPATH=src python scripts/build_dashboard.py      # writes dashboard/index.html (open it in a browser)
PYTHONPATH=src python scripts/serve_dashboard.py      # local app on 127.0.0.1:8765; the Resource Allocation form then runs the real engine
```

The street and satellite map layers need internet; without it the page shows the bundled OpenStreetMap roads (ODbL, (c) OpenStreetMap contributors). Everything shown is simulated. Zone areas are nearest-centre approximations and network links are drawn as straight lines between node positions.

The demo exercises the current engine workflow using modeled inputs. Its outputs are simulation results, not real-world forecasts or field-validated response recommendations.

## Running tests

```bash
# macOS / Linux
PYTHONPATH=src python -m pytest tests/ -q

# Windows PowerShell
$env:PYTHONPATH = "src"
python -m pytest tests/ -q
```

Tests cover individual components and selected integrated workflows (618 tests at the time of writing). Passing tests demonstrate software behavior against the included assumptions; they do not establish real-world predictive accuracy or operational readiness.

## Roadmap

- Connect rainfall and forecast updates to demand and road-closure changes (today they are recorded in the operational state only).
- Add an ML link-failure-risk predictor and calibrate the provisional re-planning trigger threshold.
- Build the coordinator that connects state updates to `respond()`, and an exporter of dashboard-ready snapshots.
- Review provisional geography, facilities, road links and drainage assumptions against authoritative sources.
- Validate the flood model and ML outputs against observed incident data.
- Build the operator dashboard using actual engine outputs.
- Add reproducible scenario examples, result artifacts and deployment guidance only after those workflows are verified.

## Data and attribution

Review [`data/DATA_LICENSE.md`](data/DATA_LICENSE.md) and [`data/manifest.json`](data/manifest.json) before redistributing data. Where OpenStreetMap data is included, attribution and Open Database Licence requirements apply: © OpenStreetMap contributors.

## Contributing / status

This is an actively evolving prototype. Interfaces, assumptions and scenario definitions may change. Issues and pull requests should identify the relevant module, scenario and reproducible test case.

---

**FloodOps 2.0 — research prototype.** Built to explore adaptive flood-response planning, not to claim deployment-ready emergency operations.
