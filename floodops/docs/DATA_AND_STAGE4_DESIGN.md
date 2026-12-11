# FloodOps 2.0 — Real-data integration plan and Stage 4 design

**Status: PROPOSAL for review. Nothing in this document is implemented.**
No real-world source is downloaded, checked or used. Everything the prototype
computes today is SIMULATED or PROVISIONAL. Items marked **[DECISION Dn]**
need explicit approval before any code depends on them.

---------------------------------------------------------------------------
## 0. Rules of claim (apply to the code, the demo, the deck and the README)

A source may be described as "used" only when its ledger status is `used`:

| Status | Meaning |
|---|---|
| `proposed` | Candidate named. Nothing downloaded. (Every source today.) |
| `downloaded` | File obtained; checksum, retrieval date and licence recorded in the manifest. |
| `checked` | Coverage, fields, CRS/datum, completeness and obvious errors inspected; check results recorded. |
| `used` | A named model input is built from it, and a test proves the output changes if the data changes. |

Data classes carried by every object/output: `SIMULATED`, `PROVISIONAL`,
`SOURCE_BACKED` (requires a ledger source id with status `checked` or `used`).
The scenario as a whole stays SIMULATED even when its geometry is real.

ML outputs are described as "simulator-fidelity predictions", never as
validated flood forecasts. Computed results are reported as computed; weights
and thresholds are never tuned to reproduce the deck's illustrative figures.

---------------------------------------------------------------------------
## 1. Findings from the code audit (things the earlier reports got wrong or left vague)

1. **The optimizer does not use the depot's 10 resource units.** Resources are
   limited only by per-checkpoint capacity (junction 30; hospital 40/15;
   shelter 150/120; fallback defaults 20/50). The Stage 1 `ResourcePool` is
   currently unconsumed. The README's "routes depot resources" overstates it.
2. **Checkpoint capacity never binds.** A served zone consumes
   `max(1, round(demand/5))` capacity points. Across scenarios computed with the
   Stage 3 models the total across all zones is 15–73 points and the largest
   single zone is 28, against a minimum checkpoint capacity of 30. So today
   allocation reduces to "nearest reachable checkpoint". No scarcity exists.
3. **"Completely infeasible" in validation means every zone is lost**
   (`len(still_served) == 0`). The deck uses it for "cannot feasibly serve Zone A".
   The current rule cannot express the deck's meaning.
4. **Coverage is a zone count** (`served zones / total zones`), not demand- or
   area-weighted. The deck says "area coverage".
5. **Demand has no unit.** It is a 0–~140 index from a formula
   (`100·severity^1.3·(0.4+density)` + noise). Facility capacities
   (40, 15, 150, 120) are in a different, unstated unit; `/5` is an ad hoc bridge.
6. **Optimizer weights are assumptions**: demand×1000, minutes as a small
   penalty, `robustness_weight=4000`, greedy rerouting for Adapted Plan A.
7. **Bridge 1/2/3 are modelled links**, not real assets, and their identities
   were chosen by us.

Computed context (Stage 3 models, seed 42), informational only:

| Rainfall / intervention | Total predicted demand index | Largest zone |
|---|---|---|
| 40 mm/hr, none | 95 | 47 |
| 60 mm/hr, none | 202 | 98 |
| 95 mm/hr, none | 369 | 142 |
| 95 mm/hr, combine | 78 | 27 |

Depot→zone travel minutes on the current Stage 1 graph range from 0.6 to 10.6
with no failure and up to 14.0 under Bridge 2; Bridge 2 + Bridge 3 disconnects
the Marol cluster.

---------------------------------------------------------------------------
## 2. Real-data integration plan

### 2.1 Priorities (as directed)
1. **Road geometry** and **verified facility locations**.
2. **Elevation**, if a suitable source can be obtained and checked.
3. **Stay simulated, clearly labelled:** rainfall, drain capacities/blockage,
   incidents/failures, resource counts, facility capacities, demand labels.

### 2.2 Roads — [DECISION D1]
- **Candidate:** OpenStreetMap extract of the study-area bounding box (ODbL:
  attribution required; derived databases that are distributed stay ODbL).
  Candidate only; nothing downloaded.
- **Acquisition:** the shell cannot reach Overpass. Options: (a) you download an
  extract and attach it; (b) a route you approve.
- **Checks before status `checked`:** bbox coverage; road classes present;
  connectivity; share of ways with `lanes`/`maxspeed`; list of bridges/tunnels
  (`bridge=*`, `tunnel=*`); comparison against the current 18-node skeleton
  (does each skeleton edge correspond to a real route; length differences).
- **Graph approach options:**
  (a) replace the skeleton with a simplified OSM graph (thousands of nodes; zones,
  detours and tests need redoing);
  (b) **recommended hybrid:** keep the named nodes/zones, but anchor node
  coordinates and edge lengths to real routes extracted from the OSM graph, and
  derive detours from real alternative routes instead of the provisional ×1.3
  straight-line rule (retiring P1–P3 for those links).
- **Used when:** edge lengths/routes in the Stage 1 world are built from the
  extract and a perturbation test (remove a road → travel times change) passes.

### 2.3 Facilities — [DECISION D2]
- Current entries are unverified, and `hosp_cooper_annex` is named "Community
  Health Centre, Chakala" (id/name mismatch); the depot and shelters may not exist.
- **Standard proposed:** a facility is `SOURCE_BACKED` only if its existence and
  location are confirmed in at least two independent sources (e.g. OSM plus an
  official or reputable published list). Otherwise it is relabelled as a generic
  simulated placeholder ("Simulated hospital A") at its coordinates.
- Capacities remain SIMULATED regardless (no public capacity source found).

### 2.4 Elevation — [DECISION D3]
- **Candidate:** Copernicus GLO-30 (30 m). Licence text and vertical datum not
  yet read; both must be checked. A 30 m grid is too coarse for underpass-scale
  features such as Andheri Subway; it can only inform zone-level elevation.
- **Needs a zone footprint** (zones are currently defined only by a centre node).
  Options: Voronoi of zone centres clipped to the study bbox, or a fixed radius.
- **Impact:** replacing `elevation_m` changes simulator outputs, so ML retraining
  and new golden values. Plan: introduce behind a flag
  (`elevation_source = "provisional" | "dem"`), keep the legacy golden file, add a
  versioned golden for the DEM variant. Existing behaviour stays the default until approved.

### 2.5 Provenance extension — [DECISION D4]
`Provenance` currently forces `tag == "SIMULATED"`. Proposed (backward-compatible):
add `data_class` (default `SIMULATED`), `source_id` (default `None`) and
`source_status`. Rule enforced by tests: `SOURCE_BACKED` ⇒ `source_id` exists in
the manifest with status `checked` or `used`; `SIMULATED` ⇒ no `source_id`.
Add `data/manifest.json` (source, URL/dataset, licence, retrieval date, checksum,
bbox, status) and a README table that is generated from it.

---------------------------------------------------------------------------
## 3. Model choices to settle before Stage 4/5 depend on them

### 3.1 Demand unit — [DECISION D5]
Define demand as a **simulated assistance-demand index (SADP)**: a relative
priority score, **not a head-count**. There is no population data that supports
a person-level conversion (zone density is a relative 0.5–1.0). Reports must say
"share of simulated demand served", never "people served".

### 3.2 Resource model — [DECISION D6]
Because the current optimizer has no binding resource limit, define one:
- **Resource unit:** a simulated response unit staged at the depot; counts are
  SIMULATED (current default 10, an inherited placeholder).
- **Unit capacity:** serves up to *K* SADP in one zone per planning window.
- **Calibration by principle, set before looking at results:** choose a scarcity
  fraction *X* so total capacity = X × total demand at a stated reference scenario
  (e.g. 95 mm/hr, no intervention, demand ≈ 369). Publish *X*, then run a
  sensitivity sweep. Options: (a) fixed *K*; (b) the scarcity rule (recommended).
- **Typed resources** (ambulance, boat, pump) are deferred until real counts are
  available; the model keeps a `unit_type` field so they can be added.
- **Intended behaviour change:** adding this makes capacity bind and changes plan
  outcomes versus the legacy optimizer. This must be a deliberate migration in Stage 5.

### 3.3 Checkpoint capacity — [DECISION D7]
Existing values are in an undefined unit and never bind. Options: (a) reinterpret
as SADP points and set deliberately, labelled SIMULATED; (b) drop checkpoint
capacity from the first Stage 5 model and rely on resource units only.
Recommendation: (b) first, (a) later if needed.

### 3.4 Optimizer objective and robustness — [DECISION D11]
- Objective stated as lexicographic: (1) maximize served demand, (2) minimize
  total travel time. No hidden magnitude weights.
- Plan B Part 2 defined by a measurable quantity instead of a free weight:
  **maximize expected coverage over the failure-scenario library, subject to
  served demand ≥ (1 − ε) × Part 1's**, with ε set a priori. This retires
  `robustness_weight = 4000`.
- No test asserts that Part 2 beats Part 1. If it does not, that is the result.

### 3.5 Validation rules — [DECISION D10, D12]
- **Per-zone states:** `served` / `unreachable` / `too slow` (travel time above a
  service-time limit *T*) / `capacity shortfall`.
- **Plan status:** `feasible`, `partially_infeasible`, and
  `completely_infeasible` redefined as "at least one previously served
  high-impact zone can no longer be served at all (unreachable or above *T*)",
  matching the deck's wording. This is a **deliberate change** from the legacy
  rule ("all zones lost"); the tests that encode the legacy rule must be updated
  on purpose, not silently.
- ***T*:** set a priori and published, with a sweep over a range. Setting *T* by
  working backwards from a desired outcome is not permitted.
- **Coverage metrics:** report all of (i) zone-count share (legacy),
  (ii) demand-weighted share, (iii) area-weighted share (only once zone footprints
  exist). Choose which is the headline.

---------------------------------------------------------------------------
## 4. Stage 4 design — constraints only (no optimization, no routing changes)

Stage 4 turns scenario events and Stage 2/3 outputs into a **versioned,
immutable `ConstraintSet`**. It does not solve anything.

```
ConstraintSet (frozen)
  version_id, parent_version_id, content_hash
  reason: "baseline" | "failure_event" | ...
  events: tuple[FailureEvent]        # link_id, order (1,2,...), data_class
  road_state: per link
      available: bool                # False only for failure events (hard removal)
      base_minutes, flood_multiplier, effective_minutes
      flood_mode: "report_only" | "graded"; parameters recorded
  resources: ResourcePool (units, unit_type, unit_capacity_sadp, data_class)
  checkpoints: ids (+ capacity if D7(a))
  service_time_limit_min: float | None   # D10
  provenance (+ data_class of each input)
```

- `with_failure(link_id)` returns a **new** version; the old one is never mutated.
- Baseline → v1 (first failure) → v2 (first + second failure) gives the
  Plan A → adapt → Plan B version chain the deck describes.
- **Inputs:** Stage 1 world; Stage 2 zone water levels and link accessibility;
  Stage 3 predicted demand and high-impact flags (passed alongside as scenario
  inputs, not as constraints).
- **Failures stay separate from flooding.** Bridge/link failures are hard
  removals; flood effects are an independent, parameterized layer.

### 4.1 Accessibility treatment — [DECISION D8]
Options: (a) keep report-only (current); (b) hard-block at a depth threshold
(at 0.3 m this closes essentially the whole network at ≥60 mm/hr with no
intervention); (c) **graded (recommended):** below a free-flow depth, normal
speed; between that and a blocked depth, a speed multiplier; at/above the blocked
depth, unavailable. All parameters are PROVISIONAL, no sourced wading-depth
figure exists yet, and results are reported as a sweep, not at one chosen value.
Limitation to disclose: the whole zone shares one depth.

### 4.2 Failure scenarios — [DECISION D9]
- **Bridge 1 / Bridge 2 selection by principle, not by hand:** Bridge 1 = the
  link carrying the most demand-weighted Plan A routes; Bridge 2 = the most-used
  remaining link in Adapted Plan A. This keeps the story from being engineered.
- **Future-scenario library:** every single failure of a bridge/underpass link,
  plus all pairs, enumerated from the graph; the stress test reports the
  distribution (worst case, mean, share of scenarios survived).
- **Naming:** until roads are verified, failures remain synthetic links. Once
  roads are `checked`, failures may be mapped to real bridge/underpass assets
  only with explicit approval and the label "simulated failure of a real asset".

---------------------------------------------------------------------------
## 5. Decision register

| ID | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | Road source and graph approach | replace / hybrid; acquisition route | Hybrid; you supply the extract |
| D2 | Facility verification standard | ≥2 independent sources else placeholder | As stated |
| D3 | Elevation source and zone footprint | DEM + Voronoi/radius; flag-gated | Flag-gated, after D1/D2 |
| D4 | Provenance taxonomy | add `data_class`, `source_id`, manifest | As stated |
| D5 | Demand unit | simulated index vs people | Index (SADP) |
| D6 | Resource model | fixed K vs scarcity rule X | Scarcity rule, published X, swept |
| D7 | Checkpoint capacity | reinterpret vs drop | Drop first |
| D8 | Accessibility | report-only / hard / graded | Graded with sweep |
| D9 | Failure scenarios | fixed vs computed; future library | Computed + enumerated library |
| D10 | Infeasibility rule and *T* | unreachable / time limit / capacity | Layered; *T* set a priori + sweep |
| D11 | Robustness definition | free weight vs expected coverage | Expected coverage with ε |
| D12 | Headline coverage metric | zone / demand / area | Report all; you pick headline |

---------------------------------------------------------------------------
## 6. Tests and demo checks that prove the data is actually used

- **Manifest integrity:** every `SOURCE_BACKED` object has a `source_id`;
  the manifest entry exists, status is `checked`/`used`, and the file checksum matches.
- **No false claims:** no `SIMULATED` object has a `source_id`; the demo/README
  list a source only if its ledger status is `used`.
- **Perturbation tests:** delete one real road → the affected travel times
  change; shift DEM values → zone elevations and severity change; swap the
  extract for a shuffled stand-in → outputs differ.
- **Non-vacuity:** at the reference scenario, resource capacity binds (some
  demand is unserved by capacity); otherwise the resource model does nothing.
- **Constraint immutability and versioning:** `with_failure` never mutates;
  version chain and content hashes are stable.
- **Story-agnostic:** no test asserts Part 2 > Part 1, or that any particular
  zone fails. Sensitivity sweeps (accessibility, *T*, *X*, ε) report which
  conclusions are stable across the range.
- **Demo header:** prints, per input, its data class and ledger status.
- **Legacy safety:** legacy tests and golden files stay untouched until a
  deliberate, listed migration.

---------------------------------------------------------------------------
## 7. Sequence

0. **Done:** backup and commit of Stages 1–3 (79 tests passing).
1. **You decide** D1–D12 (or the subset needed for step 2).
2. **Roads + facilities:** obtain, check, record in manifest, integrate behind
   tests (Section 6). No Stage 4 code.
3. **Elevation** (if a suitable source passes checks), flag-gated, with ML retrain
   and a versioned golden.
4. **Stage 4 implementation** only after D5–D12 are approved.
5. Stage 5 migration (optimizer onto the new world, with the intended behaviour
   changes listed one by one).
