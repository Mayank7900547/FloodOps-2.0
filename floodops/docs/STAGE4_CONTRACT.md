# Stage 4 implementation contract (agreed in review, 2026-12-06)

All sweep results are **grid sensitivity**: "holds in k of N tested combinations". Not probabilities,
not confidence, not general robustness. All parameter values are provisional (`stage4/grid.py: PROVISIONAL`).

## Inputs (one row per scenario; 540 in the main grid, `data/sweep_grid.json`)
rainfall {30,45,60,75,90} mm/hr; d_block {0.15,0.3,0.5,0.75} m; style {binary, graded-0.33, graded-0.67};
units {5,10,15}; service-time T {15,20,30} min; intervention none. Fixed: m_min 0.2, capacity divisor 10.
Side-sweep (separate, never merged): divisors 8 and 12.

## Flood depth and closures
Depth = simulator `water_level_m` via the Stage 2 residual state (rule-based simulator, NOT the ML layer).
ML supplies demand only. Per-zone depths actually used are stored on every row. Link depth = depth of its
nearest zone (provisional P10; closures are not geographically validated).
Speed multiplier: 1 up to d_free; linear to 0.2 just below d_block; closed at d_block (a visible cliff, a
provisional rule, not a validated flood-speed relationship). Effective minutes = base minutes / multiplier.
Zone eligible iff depot-to-zone effective time <= T.

## Capacity and allocation
Unit capacity c = D_ref / divisor (simulated assistance-demand capacity, not people or vehicles); D_ref = total
demand at 60 mm/hr, no intervention. Units are indivisible and go WHOLE to one zone (a unit's capacity is never split across zones); a zone MAY receive several units and their capacities POOL for it; a zone is
served all-or-nothing with ceil(demand/c) units (min 1). Tested in tests/test_stage4_runner.py. Maximize served demand; ties: lower travel time, then fewer units.
CP-SAT is the solver of record; brute force over the 64 zone subsets is the test oracle.

## Statuses
Run: `no_access` (depot reaches no zone centre after closures; checked by graph reachability BEFORE the solver;
coverage 0, valid) | `solved_optimal` | `solved_feasible` | `solver_failure` (stored, null coverage, excluded from
every performance count, exclusion count stated).
Zone: `served` | `unreachable` | `over_time_limit` | `unserved_capacity`. A connected depot with some zones cut off
reports zone states, not `no_access`.

### Run-level `no_access` vs a depot-isolating stress case (revised 2026-12-07)
These are two different situations and are never conflated.
- **Run-level `no_access`**: the depot reaches no zone centre after flood closures (graph reachability, before the solver;
  no solver call). Coverage A = 0.0 for both candidates and is a valid measurement. **Metric B is undefined (`null`, never
  0.0)**, because no plan exists to stress and no stress case was evaluated (`cases_evaluated = 0`; `library_size` is still
  reported). The comparison outcome is **`not_comparable` (never `tie`)**, with a reason naming the run-level `no_access`.
  Hard gate **G2 (depot access)** is recorded as failed (`failed_gates = ["G2"]` plus a reason). It is not a solver or
  technical failure.
- **Depot-isolating stress case** (a connected-depot run where the added one-link closure removes the depot's access):
  a valid zero-coverage case that stays **inside** Metric B for both candidates, counted in numerator and denominator. It is
  identical for both candidates because no plan can serve anything once the depot is cut off.
- Only G2 is recorded so far. Gates G1, G3, G4 and G5 are not yet evaluated or recorded in runner rows, so the absence of
  `failed_gates` on a normal row does NOT mean those gates passed.
- `data/sweep_review_gate.json` was produced BEFORE this fix. Its six `no_access` rows show the superseded values
  (`tie`, B = 0.0). It is kept byte-identical as the historical record and was not regenerated or relabelled; any re-run
  must be saved under a new name with the fixed runner. A test pins its hash.

## Coverage
Denominator = total demand of all six zones in that scenario (always). Unreachable/over-time zones count as 0.

## Plan B comparison (fixed before running)
Metric A = current coverage. Metric B = mean coverage over the stress library. Part 2 wins iff B higher by more
than 0.5 pp and A no more than 2 pp below Part 1; within 0.5 pp is a tie. Same scenario, demand, resources, T.
Stress library = every non-spur link of the world (neither end is a hospital or shelter node) minus
flood-closed links: 16 links with no closures = 14 existing links + 2 SYNTHETIC detours (`detour_bridge_1`,
`detour_bridge_2`; provisional Stage 1 links, not real mapped roads). Fixed per scenario, defined from the world
and the closed-link set only (never from a plan), identical for both plans; effective size reported per row.
Metric B is reported over all library links AND, separately, over the existing (non-detour) links as a
sensitivity breakdown, each with its own valid-case denominator (`stage4/stress_library.py`). Stress cases re-check the fixed plan (no re-solve); a broken route is a VALID
outcome that lowers coverage. A case is excluded only for a technical evaluation failure, for BOTH plans, with
count and reason. A plan-building `solver_failure` makes the row `not_comparable` (excluded, counted).

## Reporting
Every table: all 540 rows, then the same excluding depot-isolated runs (sensitivity diagnostic; state the number
excluded and the change in each headline count). Actual k/N and per-slice counts. The legacy three-bridge deck
scenario stays separate, labelled synthetic, outside the sweep.
Every Metric B table shows both views (all library links; existing links only) and labels the 2 detours
synthetic/provisional. Approval history: the 16-link library was approved on 2026-12-06 (the earlier "14" omitted
the two detours that plans can route over); this approves the library definition only.

## Grids: G1 and G2 (recorded 2026-12-06; documentation only, nothing has been run)
Approval boundary: this records two grids. It is NOT approval to run either one. The closure model, the new
optimizer path, the decision policy and the sweep remain unbuilt and unapproved.

**G1: approved baseline.** The existing 540-row main grid in `data/sweep_grid.json`, unchanged and byte-identical
(1,167 bytes, sha256 `3e1f4916290a49d3cec138aa0dbe186788a86f780d02f96e3ea67d905dfcc825`, pinned in
`stage4/grid_g2.py` and tested). Its 1,080-row capacity side-sweep (divisors 8 and 12) is separate and unchanged.
Structural preview (not a sweep result): the depot's single access link maps to `zone_marol`, whose no-intervention
depth is 0.57, 1.21, 1.84, 2.47, 3.11 m at 30-90 mm/hr, so the link is closed in 19 of the 20 (rainfall x d_block)
patterns, i.e. the depot is isolated in 513 of 540 runs. This is a structural preview from residual depths only. It is
not a completed Stage 4 sweep: no closure model, plan or optimizer output was used.

**G2: exploratory sensitivity grid** (`data/sweep_grid_g2.json`, `stage4/grid_g2.py`; status `defined_not_run`).
Its purpose is to examine sensitivity to the blocking-depth choice. It does not replace G1 and does not establish
real-world flood thresholds. It differs from G1 in one axis only: d_block.
- Rule (P24): d_block = 25th, 50th, 75th and 90th percentiles of the 30 no-intervention zone water levels
  (6 zones x the 5 rainfalls), from the Stage 2 residual state (`build_residual_state`, world seed 42).
- Method (P25): linear percentile (the definition of `numpy.percentile(..., method="linear")`, Hyndman-Fan type 7),
  computed in exact rational arithmetic from the depths' decimal text. Raw values: 0.415, 0.86, 1.465, 2.606 m.
- Rounding (P25, **approved 2026-12-06**): to 0.01 m, round half UP, in exact rational arithmetic as
  floor(x/0.01 + 1/2) x 0.01. No float operation and no Python `round()` is involved, and inputs that are not short
  exact decimals are refused, so no floating-point tie can fall on the wrong side. Two raw values are exact halves
  (0.415 and 1.465), so the rule decides the third threshold: half UP gives **1.47** (approved). Float/half-even
  rounding would give 1.46; it is not used and is recorded in the file only for contrast.
- Resulting thresholds: **0.42, 0.86, 1.47, 2.61 m**. Everything else equals G1 (rainfall, styles, units, T, m_min,
  capacity divisor 10, tie band 0.5 pp, loss limit 2 pp). 540 rows, keys prefixed `G2_`.
- Structural preview (same status as above): the depot link is closed in 13 of 20 patterns, i.e. depot isolated in
  351 of 540 runs.
- Limitations carried in every report: thresholds depend on the rainfall grid and on the simulator; depths are
  zone proxies mapped to links by the provisional nearest-zone rule (P10/P23); the depot's single link inherits
  Marol's depth; other percentile conventions give different thresholds (e.g. `lower`: 0.40, 0.84, 1.27, 2.55; recorded
  in the file); the previews say nothing about plans or Plan B; grid sensitivity, not probability.

**Separation rule.** G1 counts, G2 counts and the capacity side-sweep are never merged. Any runner or report must call
`grid_g2.require_single_grid(rows)` on the rows it counts together; mixed rows raise. Tests enforce: G1 file bytes,
G2 keys disjoint from G1 and the side-sweep, and the guard itself. A change to the simulator or the rainfall grid
changes the G2 thresholds and fails the tests until the file is regenerated and re-approved.

## Family 2 inputs: synthetic Bridge 1 / Bridge 2 scenario (documented 2026-12-07; INPUTS ONLY)
Family 2 represents the deck's story (Plan A, Bridge 1 fails, Adapted Plan A, Bridge 2 fails, Plan B) as a **separate,
synthetic** scenario family. Every Family 2 record carries the label **SYNTHETIC DECK SCENARIO** and `family: "F2"`. It is
not real-world evidence, and its bridge links are named by the caller; they are not mapped real assets. Code:
`stage4/family2.py`; tests: `tests/test_stage4_family2_inputs.py` (34 test cases). **Only the input layer exists.** No
Family 2 result has been produced.

**Inputs** (`SyntheticBridgeScenario`, a frozen type that shares no fields with Family 1's `grid.Scenario`):
- `rainfall_mm_hr`: drives demand only. It cannot change closures, because no flood state is an input to the multiplier builder.
- `units`, `service_time_min`, `capacity_divisor` (default 10): as in the main grid; positive values required.
- `flood_closures`: **required and explicit; the only defined value is `False`** (flood-driven closures off, so the bridge
  failures are isolated). Omitting it is an error; `True` (or any non-`False` value) is refused. Combining bridge failures
  with flood closures is not specified or approved.
- `failed_link_ids`: an ordered tuple of 0 to 2 real routing-link ids. Position 0 is the first failure event and position 1
  the second. Outputs use the role names `failure_1` and `failure_2`; the legacy `bridge_1/2/3` numbering is never used as
  a role name (those remain ordinary link ids).

**Behaviour.** `multipliers(world, scenario)` returns, for every routing link, 0.0 for each named failure and 1.0 for all
others (open at free-flow speed). There are no flood closures and no graded slow-downs. The dict is the form
`closure.effective_graph` already accepts. Unknown ids, hospital/shelter spur links (not in the routing graph),
duplicate ids, a third failure, and non-string or empty ids are refused. The multipliers apply all named failures at once;
evaluating "after Bridge 1" versus "after both" means building a scenario with fewer failures (no helper exists).

**Interpretation, not an approved rule: the two-failure cap.** `MAX_FAILURES = 2` is a reading of the deck's two-event
sequence (Bridge 1, Bridge 2) that suits this input layer. It is **not a separately approved rule and not an experimental
finding**. Revisit it if the sequence is ever extended.

**Deliberately not enforced.** Any real routing link may be named, including the depot's own link and the two SYNTHETIC
detour links. Whether such links may serve as "bridges" depends on the bridge-selection rule, which is not approved, so
nothing here enforces it.

**Separation from Family 1 and the legacy fixture.**
- Keys carry the prefix `F2_` (never `G1_`, `G2_`, or a side-sweep key) and encode the failure order.
- `require_family2(rows)` refuses mixed rows; the existing grid guards (`grid_g2.grid_id_of`, `require_single_grid`)
  already refuse a Family 2 scenario. Family 2 counts are never pooled with G1, G2, or the 1,080-row side-sweep.
- The legacy hand-picked fixture (`optimization.py`, `demo.py`, chokepoint tags) is not imported or used by Family 2.
- The tests check inputs and separation only. They test no experimental outcome.

**Status (updated 2026-12-10).** Implemented since this section was written, each documented in its own section below:
the V1-V6 sequence checks (`sequence_checks.py`), the R-A repair rule for Adapted Plan A (`repair.py`), the Plan A
generator, the Plan B Part 1 generator, the Plan B Part 2 generator (`planning.py`, `robust.py`, `stress_eval.py`), the Family 3
integrated drainage-to-response scenario (`integrated.py`), the state-only operational state and adaptation engine
(`operational_state.py`) and the optimization workflow `respond` that reads the state (`response.py`). **Still not implemented
(open; nothing here approves them):** bridge selection and its non-degeneracy criterion; the coordinator, snapshot exporter and
dashboard; the ML link-failure predictor; flood-driven closures inside the workflow's network; reconciling the runner's older Part 2 with `plan_b_part2`; a Family 2 stress sweep (the candidate closure set itself comes from
`stress_library`); gates, metrics, selection policy and any
Family 2 runner or report (including storing the R-A diagnostics).

## Family 2 sequence checks V1-V6 (documented 2026-12-07; CHECKS ONLY)
The V1-V6 checks (`stage4/sequence_checks.py`, tests in `tests/test_stage4_sequence_checks.py`) answer one question for a
Family 2 (SYNTHETIC DECK SCENARIO) scenario: did the deck's story happen? Plan A, first failure, Adapted Plan A, second
failure, Plan B. Every report carries `family: "F2"` and the label `SYNTHETIC DECK SCENARIO`. It is not real-world evidence.

**Event order and the confirmed pair.** The first failure event is `failure_1` (the deck's "Bridge 1") and the second is
`failure_2` ("Bridge 2"). Order comes only from the position of the ids in `failed_link_ids`; the ids themselves never
define which event comes first. The pair confirmed on 2026-12-07 for the V1-V6 implementation is: first event `bridge_2`,
second event `bridge_1`. This intentionally reverses the legacy numbering, and the module contains no link id. The
confirmation basis was a non-degeneracy criterion (at least two zones remain graph-reachable after both failures). That
criterion is NOT implemented or enforced in code: bridge selection is not implemented.

**Checks** (each recomputed from the world, the two named failures and T, plus the plans handed in):
| Check | Passes when |
|---|---|
| V1 | Plan A serves at least one zone and every route is valid on the baseline network. |
| V2 | After the first failure, at least one Plan A assignment is invalid AND at least one is preserved (a partial adaptation). |
| V3 | Adapted Plan A serves at least one zone and every route is valid after the first failure. |
| V4 | After the second failure, at least one Adapted Plan A assignment is invalid. |
| V5 | After both failures, at least one zone is reachable from the depot within T. |
| V6 | At least one supplied Plan B candidate status is `solved_optimal` or `solved_feasible`. |

**Validity.** A route is valid on a network state iff every consecutive node pair is an open edge of that state's graph and its
travel time there is at most T. Network states are built with the production Family 2 multipliers for 0, 1 and 2 named failures.
Resource limits (units) are a gate matter and are not part of route validity here.

**Results.** Each check reports `pass`, `fail` or `not_evaluated`. A check whose input plan or status was not supplied is
`not_evaluated`: never a pass, never a fail. The report is `realised` (all six pass), not realised (at least one fails), or
not fully evaluated. All six checks are always reported, in order; the verdict names the first failed check. Approved
wordings: "Sequence not realised — no assignments preserved" (V2: every served zone is invalidated) and "Sequence not
realised — Bridge 2 does not invalidate any Adapted Plan A assignment" (V4). V2 also distinguishes "Bridge 1 does not
invalidate any Plan A assignment". If the sequence does not occur it is reported as such; no substitute bridge is picked.

**Scope.** The module only CHECKS plans it is given. It does not build Plan A, Adapted Plan A (the R-A repair rule is a
separate step) or Plan B; it selects no bridge; and it runs no stress case, gate, metric, selection policy or sweep. V6 reads
supplied solve statuses and does not generate or compare Part 1 and Part 2. Unknown statuses are refused (`solved` alone is not
a status). The legacy hand-picked fixture is not used. No Family 2 result exists.

**Tests.** They show the checks are recomputed and not hardcoded: an independent link-set oracle is compared with the
module over every ordered pair of real candidate links; the two event orders give different results; a source scan checks the
module contains no link id and imports no runner, legacy or G2 code; and deliberate mutations of the module are caught.

## Family 2 R-A repair rule: Adapted Plan A (documented 2026-12-07; RULE ONLY)
The R-A rule (`stage4/repair.py`, `repair_plan_a`, tests in `tests/test_stage4_repair.py`) produces Adapted Plan A from Plan A
after the first failure event. It is a PARTIAL repair, not an optimization step: re-optimizing is Plan B's job. Reports carry
`family: "F2"`, the label `SYNTHETIC DECK SCENARIO` and `rule: "R-A"`. Nothing here is real-world evidence, and no Family 2
result exists.

**The rule (agreed 2026-12-07; prototype).**
1. **Preserve.** A Plan A assignment whose route does not use the first failed link keeps its original route and units,
   unchanged, even if a different route is now shorter. It is the same object, and it must be valid on the post-failure
   network, otherwise the call is refused (Plan A was not valid on the baseline).
2. **Repair.** Only zones whose Plan A route used the first failed link are repaired. Each keeps its own units (the unit need,
   `ceil(demand / c)`, does not depend on the route) and takes its shortest open route within T on the network after the first
   failure. Routes within 1e-9 minutes of the minimum are ties; the lexicographically smallest node sequence wins.
3. **Unrepaired zones stay unserved.** A zone with no open route within T is reported `unreachable` (no open route) or
   `over_time_limit` (shortest open route exceeds T). Its units are not moved.
4. **Idle units stay idle.** Units not held by a served zone (freed by unrepaired zones, or never allocated by Plan A) are
   not reallocated, not even to a zone Plan A never served. Reallocation would be re-optimization.
5. **Diagnostics reported:** `units_available`, `units_held`, `idle_units` (= available - held), the zones that are
   reachable within T but unserved with their total demand (`reachable_unserved_zones`, `reachable_unserved_demand`), and the
   demand of affected zones that could not be repaired (`unrepaired_demand`). Plan A may hold at most the available units;
   more is refused.

**First failure only (an interpretation, not an approved rule).** R-A uses only the first named failure (`failure_1`, the
deck's "Bridge 1"). A second named failure in the scenario is ignored by this function: it belongs to the V4 check and to
Plan B. This follows the deck's sequence reading and the two-failure cap documented above, which are interpretations, not
approved rules or experimental findings. A scenario naming no failed link is refused.

**`unserved_capacity` here.** Zone states use the existing vocabulary (`served`, `unreachable`, `over_time_limit`,
`unserved_capacity`). For Adapted Plan A, `unserved_capacity` means: a route within T exists, but the zone is not served
because Plan A did not serve it and R-A adds no zones. It does not claim the zone could not have been served with more units.
It is reported even when idle units exist; that is the intended signal of what R-A leaves on the table.

**Inputs and scope.** The caller supplies Plan A (zone -> `allocation.Candidate`), the demand vector and the capacity per
unit. Plan A is not modified. The module calls no solver, builds no Plan A or Plan B, selects no bridge, scores no coverage and
applies no gate, policy or sweep, contains no link id, and does not use the legacy hand-picked fixture. The R-A tests (`tests/test_stage4_repair.py`) still build
their Plan A fixtures from shortest paths. Separately, a solver-produced Plan A generator now exists (`planning.plan_a`,
documented in its own section below); `tests/test_stage4_planning.py` passes that plan to `repair_plan_a` unchanged. `repair.py`
does not import or call `planning.py`.

**Not stored yet.** The runner does not record these diagnostics: idle units and reachable-but-unserved demand are returned by
`repair_plan_a` only, and are not yet written to any runner row, report or gate record. The runner outcome vocabulary and gate
recording are unchanged. A Family 2 stress sweep, metrics and selection policy remain open (Plan B Part 1 and Part 2 now exist; see their sections).

## Family 2 Plan A generator and component responsibilities (documented 2026-12-08)
`stage4/planning.py` (tests in `tests/test_stage4_planning.py`) produces Plan A for a Family 2 (SYNTHETIC DECK SCENARIO)
scenario by calling the solver of record, `allocation.solve`. Reports carry `family: "F2"` and the label
`SYNTHETIC DECK SCENARIO`. It is a prototype; no Family 2 result exists.

**Component responsibilities (unchanged; no new component).** The five agreed components are the drainage simulation, the ML
engine, the optimization engine, the adaptation engine, and validation / stress testing (which may sit inside the optimizer
workflow). `planning.py` and `repair.py` are part of the OPTIMIZATION ENGINE: they decide units and routes. `sequence_checks.py`
and the stress library belong to validation / stress testing. The ADAPTATION engine is responsible for updating the
operational state and keeping its history, and it TRIGGERS the optimization engine by notification (a trigger is a notification, never
a call) saying what has HAPPENED. It does not validate plans, decide about re-planning, call the repair rule or any planner, or assign
routes or units: the optimization engine decides all of that (`planning.py`, `response.py`, and `repair.py` as optimizer-side repair logic). The adaptation engine is
implemented state-only (see its section).

**Adaptation triggers (open requirement).** For now, adaptation is limited to LINK-FAILURE triggers (the named failures of a
Family 2 scenario). Rainfall and forecast-change triggers are an OPEN REQUIREMENT: nothing models a revised forecast, and no
behavior is defined or implied for it here.

**Functions.**
- `candidate_routes(world, graph, depot, limit_min, k=5)`: per zone, up to k simple routes within T, or a reason
  (`unreachable`, `over_time_limit`). This is `Runner._candidates` copied exactly.
- `plan_coverage_max(world, graph, limit_min, demand, capacity_per_unit, units)`: the coverage-maximizing plan ("Part 1"
  form) on whatever network `graph` is: the first (shortest) candidate of each eligible zone goes to `allocation.solve`,
  with no exposure term and no minimum-coverage constraint, as `Runner.run` does for Part 1. Returns a `PlanResult`:
  `status` (a `grid.RUN_STATUSES` value), `chosen` (zone -> `allocation.Candidate`, the shape `repair_plan_a` and
  `evaluate_sequence` take), `zone_states` (existing vocabulary), units available / used / idle, served demand.
  A run-level `no_access` (the depot reaches no zone) is decided by reachability before the solver, as in the runner.
- `plan_a(world, scenario, demand, capacity_per_unit)`: a thin Family 2 wrapper. It builds the NO-FAILURE network with
  `family2.multipliers` (flood closures off) and calls `plan_coverage_max`. Failures named in the scenario are IGNORED:
  Plan A is the plan before any failure event. It is not the entry point for any later stage.

**Parity with the runner and tie-breaking (an observation, not an approved rule).** Candidate selection and ordering are
preserved exactly from the current runner, which is NOT the lexicographic rule used by the R-A repair rule. On an exact tie
between equal-length routes the runner follows edge insertion order (the order of `world.links`). Over the no-failure
network, every single failure and every ordered pair of existing non-depot links (170 network states, 1,002 zone-routes), no
zone has two shortest routes within 1e-9 minutes, so the two rules give identical routes on this world today. A test fails
if the world gains such a tie. Whether Family 2 should change the rule is undecided; it must be shown with its consequences
before any change. Plan A uses interventions "none", as the runner does (`grid.INTERVENTION`).

**Scope.** `planning.py` does not import or modify the runner, and calls no stress library, gate, metric or policy. It performs no
adaptation. Plan B Part 1 and Part 2 are documented in their own sections below. The caller supplies the demand vector (Stage 3 predictions, a
simulated index, not people) and `capacity_per_unit = D_ref / divisor`.

**Tests.** Parity: candidates equal `Runner._candidates` on 12 Family 2 network states and 25 flooded G1 networks, and the
plan equals `Runner.run`'s Part 1 on all 27 G1 rows with depot access plus 4 run-level `no_access` rows. The objective equals
the independent `brute_force` oracle. The result feeds `repair_plan_a` and the V1-V6 checks unchanged. Source scan: no link id
and no runner or legacy import. Deliberate mutations are caught (K_ROUTES, ignoring T, wrong candidate, applying named
failures, skipping `no_access`, a mislabelled zone state, a lexicographic reordering). The tests assert no experimental outcome.

## Family 2 Plan B Part 1: fresh solve on the two-failure network (RECONSTRUCTED 2026-12-08; code on branch stage4-plan-b-part1-rebuilt)
**Provenance.** This section is RECONSTRUCTED from a written description of the earlier Part 1 contract update (`c6e7e4f`), which is
not available in this repository. It is not the recovered original wording. Each statement below was checked against the code and
tests in this repository, except the items marked "not re-verified".

Family 2 is the SYNTHETIC DECK SCENARIO. `stage4/planning.py` (tests in `tests/test_stage4_planning.py`) gains:
- `network_after(world, scenario, k)`: the road network after the first `k` named failures (k = 0, 1 or 2), flood closures off,
  built with `family2.multipliers` and `closure.effective_graph`. The failure order comes only from position in `failed_link_ids`.
  It refuses a Family 1 scenario, a `k` outside 0-2 and a `k` above the number of named failures. A test checks it equals the
  sequence checks' own network state for k = 0, 1 and 2.
- `plan_b_part1(world, scenario, demand, capacity_per_unit)`: requires exactly two named failures, builds `network_after(..., 2)`
  and calls `plan_coverage_max(..., label="Plan B Part 1")`. It returns the same `PlanResult` shape as Plan A.
- `plan_a` is unchanged in behavior: it is the no-failure wrapper (`network_after(..., 0)`) and ignores named failures. Neither
  wrapper is the entry point for the other; `plan_coverage_max` takes any graph.

**Fresh solve; no continuity.** Plan B Part 1 is a fresh coverage-maximizing solve with ALL available units. Adapted Plan A is not
an input, not a constraint, and no assignment is carried forward from it. CONTINUITY AND REASSIGNMENT COSTS ARE NOT MODELED in this
step: moving a unit between Adapted Plan A and Plan B costs nothing here. Part 2 is not part of this step.

**Components (unchanged).** `plan_b_part1` is an OPTIMIZATION-engine function. The ADAPTATION engine only updates the
operational state and TRIGGERS the optimization engine by notification; the optimization engine (including `repair.py` as optimizer-side
repair logic) decides about re-planning, and adaptation assigns no routes or units. Adaptation triggers are limited to link failures; rainfall and forecast-change triggers are an
open requirement. Fixed-plan checks stay in validation / stress testing (`sequence_checks.py`).

**V6 as implemented.** V6 reads the Plan B solver status only, so a solved plan that serves no zone currently passes.
Reproduced with a scratch check (service time T = 0.1): Plan B Part 1 returned `solved_optimal` with no zone served and V6 passed.
This follows V6 as written ("at least one candidate solved"). It is recorded as an OPEN contract/gate question: whether a solved
but empty plan should pass. V6 is not changed here and no non-empty-plan requirement is added.

**Observation on the three reference configurations (a test-run observation, not an experiment result; nothing was tuned).**
| Config | Plan B Part 1 serves | Units | Demand | V1-V6 |
|---|---|---|---|---|
| Reference | Chakala, JB Nagar, Marol, Saki Naka, Seepz | 7 of 10 | 104.5 of 202.22 | all pass |
| Variant 1 (5 units) | JB Nagar, Marol, Saki Naka | 5 of 5 | 87.12 | V2 fails |
| Variant 2 (T = 15) | JB Nagar, Marol, Saki Naka, Seepz | 6 of 10 | 93.64 | V4 fails |
(demand is a simulated index, not people.)

**Tests.** `network_after` against the sequence checks' network; `plan_b_part1` equals `plan_coverage_max` on the two-failure graph;
Plan A still ignores named failures while Plan B uses both, and they coincide when the failures touch no candidate route (found by
search, not hardcoded); validity of every route after both failures, units within the limit, objective equal to the independent
`brute_force` oracle; a fresh solve (spy: all units, no exposure term, one candidate per zone) that does not depend on producing an
Adapted Plan A in between; V6 mirrors the Plan B status; failure paths (fewer than two failures, Family 1, missing demand,
`no_access`, `solver_failure`). Verified by re-running the suite: 452 pass. One mutation was re-run and survives: removing the
explicit two-failure check in `plan_b_part1` is an equivalent mutant, because `network_after` already refuses fewer than two
failures. The other six mutations reported earlier (wrong network state, reversed event order, wrong units, Plan A applying
failures, the k bound, ...) were NOT re-verified in this repository.

**Open (unchanged by this section).** Part 2 is documented in its own section below; bridge selection and its non-degeneracy criterion; the adaptation engine;
rainfall and forecast triggers; a Family 2 stress sweep; the V6 empty-plan question; the tie-break question
(the runner's edge-insertion-order rule and the 170-state no-ties observation are as documented above); gates, metrics, selection
policy and storing runner rows or R-A diagnostics.

## Family 2 Plan B Part 2: robust plan, fixed-plan closure evaluation and comparison (documented 2026-12-09; code on branch stage4-plan-b-part2-rebuilt, `308a39f`)
**Provenance.** Written from the code and tests committed in `308a39f` and checked against them (the suite passes, 513 tests;
`tests/test_stage4_part2.py` has 61). This repository was rebuilt from a ZIP: the commits `5665920` and `c6e7e4f` named in
earlier notes are not in it, so its hashes differ from any original history, and nothing here claims to be merged with that history.

Family 2 is the SYNTHETIC DECK SCENARIO. No validated or official Family 2 result exists; the numbers below are test-run
observations only. Code: `stage4/robust.py` and `planning.plan_b_part2` (optimization), `stage4/stress_eval.py` (validation /
stress testing). The runner is not modified.

**Components (unchanged; no new component).** Choosing the Part 2 plan is OPTIMIZATION (`robust.solve_robust`,
`planning.plan_b_part2`). Evaluating a FIXED plan under additional closures, and the Part 1 vs Part 2 comparison arithmetic, is
VALIDATION / STRESS TESTING (`stress_eval.py`, which imports no optimizer; a test enforces it). The ADAPTATION engine only updates the
operational state and TRIGGERS the optimization engine by notification, which decides about re-planning; it assigns no routes or units,
and nothing here implements it. Adaptation triggers
remain limited to link failures; rainfall and forecast-change triggers remain an open requirement.

**Closure sets** (`stress_eval.closure_sets(world, graph, failed_link_ids) -> ClosureSets`; the graph is the two-failure network).
Defined from the world, the named failures and graph reachability only; never from a plan or a link name.
- *Candidates:* every non-spur link except the named failures, in `world.links` order (`stress_library(world, failed_ids)`).
- *Isolating:* candidates whose removal leaves the depot unable to reach any zone centre (`closure.depot_has_access`). Any plan
  has coverage 0 under them. They are reported as CATASTROPHIC DEPOT-ISOLATION cases and still count as 0 in the all-candidate mean.
- *Optimized:* candidates minus isolating. Only the worst-case objective uses it.
`ClosureSets` enforces its invariants (no duplicates; isolating and optimized are candidates, disjoint, and together exactly the
candidates), and `closure_sets` refuses a candidate that is not an open edge of the given network. The closure set is an INPUT to
`plan_b_part2`: the optimizer does not define the stress set.

**Quantities** (integer cents; D = cents of the summed demand of all six zones; demand is a simulated index, not people).
Three means are kept apart and never interchanged:
- A (baseline) = served cents / D. Cov(L) = cents of served zones whose route avoids L / D, for a fixed plan.
- *Worst-case coverage* = min of Cov over the optimized set. An additional result, not a selection criterion.
- *Optimized-set mean* = sum of Cov over the optimized set / (|optimized| x D). Labelled separately; never the selection scale.
- *Metric B (the agreed all-candidate mean)* = sum of Cov over ALL candidates / (|candidates| x D). The selection scale.
Isolating closures contribute 0, so the two means rank plans identically, but delta(B_all) = delta(optimized mean) x
|optimized| / |candidates| (13/14 on this world). `PlanEvaluation` (from `evaluate_plan`) also reports an existing-links-only
sensitivity view (worst case, optimized-set mean and Metric B over the existing, non-synthetic candidates). It is a report only.

**Optimization** (`planning.plan_b_part2(world, scenario, demand, capacity_per_unit, closures) -> Part2Outcome`). Requires a
Family 2 scenario with exactly two named failures and distinct `closures` that are routing links other than the named failures
(otherwise ValueError). Part 1 is solved first with `plan_b_part1` to fix the floor. Candidates: up to K_ROUTES (5) routes per
zone within T on the two-failure network (`candidate_routes`), not tuned, so a longer but more robust route beyond the five
shortest cannot be chosen (a stated limitation). Feasibility: units <= available; at most one route per zone, all-or-nothing;
baseline cents >= floor, where floor = max(0, ceil(A1 cents - 2 pp x D)) in exact rational arithmetic (`grid.LOSS_LIMIT_PP`).
Whenever Plan B Part 1 returns a solved plan, that plan satisfies the floor by construction. Lexicographic objective, six CP-SAT
stages each fixing the previous optimum (no weights): (1) maximize worst-case coverage over `closures`; (2) maximize the summed
coverage over `closures`; (3) maximize baseline A; (4) minimize route minutes (x100); (5) minimize units used; (6) over zones in
sorted id order, the lexicographically smallest route, an unserved zone sorting after any route. `solved_optimal` only if every
stage is proven optimal (`TIE_BREAK_LEVELS` names the reported optima). `robust.brute_force_robust` is an independent oracle using the
same key. `Part2Outcome.status`: `solved_optimal`, `solved_feasible`, `solver_failure`, `not_run` (Part 1 not solved: no baseline),
`undefined` (empty closure set: worst case has no value, never 0). If no zone is eligible the empty plan is the whole feasible set
and is returned as `solved_optimal`. Because worst case is maximized first, worst case(Part 2) >= worst case(Part 1) by construction,
but NO ordering of the all-candidate mean is guaranteed: Part 2 can have a lower mean than Part 1.

**Fixed-plan evaluation.** A served zone keeps its demand under closure L iff L is not on its route. Nothing is re-routed or
re-solved; a closure only removes links, so surviving routes keep their travel times.

**Comparability and selection** (`stress_eval.compare_part2_to_part1`; exact `Fraction` arithmetic, no float tolerance).
*Comparability (decision 2026-12-09):* `require_same_situation` refuses two evaluations unless they have the same total demand
cents, the same candidate closure ids and the same optimized closure ids. Equal counts are not enough. The ids are compared as
ORDERED tuples in `world.links` order (`closure_sets` always returns that order), so the same ids in a different order are refused,
with a message saying so; order-insensitive comparison was considered and not adopted for now. The refusal names the ids that differ.
*Selection:* Part 2 is eligible iff A2 - A1 >= -2 pp (exactly 2.00 pp is eligible). Part 2 is selected iff it is eligible and
delta(B_all) > 0.5 pp STRICTLY (exactly 0.5 is not selected); otherwise Part 1 is selected (`selected` is None, with a reason, if
there are no candidate closures). The 0.5 pp threshold is applied to the ALL-CANDIDATE mean only. Reported alongside, labelled:
the optimized-set delta, delta worst case, A difference, and each plan's catastrophic-case count. Selection does not use worst case.
The 2 pp and 0.5 pp values are the provisional `grid.LOSS_LIMIT_PP` and `grid.TIE_BAND_PP`.

**Observation on the three reference configurations (a test-run observation, not an experiment result; nothing was tuned).**
Each has 14 candidates, 1 isolating closure and 13 optimized closures. Plan B Part 2 serves the same zones and routes as Plan B
Part 1 in all three; delta A and delta Metric B are 0 pp; each plan has one catastrophic depot-isolation case; Part 1 is selected.
The solver equals the brute-force oracle on all three and, in the tests, on random small instances including forced ties.

**Tests and mutation checks.** `tests/test_stage4_part2.py` covers: closure sets against a reachability oracle and their
invariants; the evaluator against independent link-set arithmetic; the solver against `brute_force_robust` (configurations and
random instances with ties); properties (worst case >= Part 1's, baseline within 2 pp, units, determinism); `not_run`, `undefined`
and input validation; exact 0.5 pp and 2.00 pp boundaries and the all-candidate scale; comparability (same-sized but different
candidate ids, a different optimized set, a different demand total, and the ordered-id decision in both directions); a floor test
that pins both answers (serving zone a with the floor, zone b without), so a solver that ignored the floor fails; and source scans.
Nine mutation variants were applied by hand to the committed Part 2 code on 2026-12-09 and each made the Part 2 tests fail:
objective not worst-case-first, no floor, reversed tie-break, threshold on the optimized-set scale, a loose 2 pp boundary,
isolating closures left in the optimized set, comparison on candidate counts only, comparison on optimized counts only, and
order-insensitive id comparison. The mutations are not scripted in any file in the repository, so this result is reproducible only
by repeating them.

**Runner NOT changed; reconciliation is an OPEN integration decision.** `Runner.run` still computes its own, older Part 2 on the
Family 1 network: it maximizes the mean coverage over its stress library (Metric B, via an exposure weight) subject to a baseline floor,
with float arithmetic and a 1e-9 tolerance, and reports `part2_wins`, `part1_wins`, `tie` or `not_comparable`. It is unchanged.
`plan_b_part2` differs in objective order (worst case first, over a set that excludes depot-isolating closures), network (the
two-failure Family 2 network), arithmetic (exact), outcome vocabulary and result type. The two are NOT claimed to be equivalent.
Whether and how to reconcile them, or whether the runner should call `plan_b_part2`, is undecided.

**Open (unchanged by this section).** Reconciliation with the runner's Part 2; gates and gate records; runner rows and R-A
diagnostics; bridge selection and its non-degeneracy criterion; the adaptation engine; rainfall and forecast triggers; the V6
empty-plan question; the tie-break question; any Family 2 stress sweep.

## Family 3: integrated drainage-to-response scenario (documented 2026-12-10; code on branch stage4-integrated-slice1-rebuilt, `7744f26`)
**Provenance.** Written from the code and tests committed in `7744f26` and checked against them (the suite passes, 543 tests;
`tests/test_stage4_integrated.py` has 30). Family 3 is a SYNTHETIC scenario family. No validated or official Family 3 result
exists; the numbers below are test-run observations only. Family 2, the runner, `grid`, `closure`, `planning` and `allocation` are
not modified, and `integrated.py` does not import the runner.

**What it does.** One pass through the agreed flow so that a preventive drainage intervention reaches the roads and the plan:
`build_residual_state` (per-zone intervention) -> `predict_impact` on THAT flood state -> `closure.multipliers` /
`effective_graph` and the depot-access check -> `planning.plan_coverage_max` (label "Plan A (integrated)"). Family 2 keeps flood
closures off and the intervention at "none"; Family 3 is separate so the drainage-to-road link is exercised without disturbing it.

**Components (unchanged; no new component).** `integrated.py` is orchestration glue. The drainage simulation decides flood state, the
ML engine estimates demand, the optimization engine decides units and routes (`planning`). Nothing here adapts, validates or
stress-tests. The adaptation engine only updates the operational state and TRIGGERS the optimization engine by notification, which decides
about re-planning; it assigns no routes or units. Adaptation triggers remain limited to link failures; rainfall and forecast-change triggers remain an open requirement.

**Interface.** `IntegratedScenario(rainfall_mm_hr, d_block_m, style, units, service_time_min, capacity_divisor, interventions)`;
`interventions` is a tuple of (zone id, intervention) and unnamed zones are "none"; `IntegratedScenario.uniform(name, world, ...)`
applies one intervention everywhere. Unknown interventions or zone ids, and a zone named twice, are refused with ValueError.
`reference_demand_total(world, models)` equals `Runner.d_ref`. `run_integrated(world, models, d_ref, scenario) -> IntegratedResult`;
`compare_interventions(...)` runs the same scenario under each intervention in `simulator.INTERVENTIONS` order. Interventions are
predefined scenarios here: nothing chooses a drainage layout. `IntegratedResult.as_dict()` and `.summary_row()` are the first slice of
the dashboard data contract and carry the family label, a note, and per-zone modelled water level, risk, demand and zone state.

**Capacity and demand.** Capacity per unit is `d_ref / divisor`, computed once from the no-intervention reference state, never from
the intervention's own demand, so interventions are compared at the same capacity. Demand comes from `predict_impact` on the
intervention's own flood state; `demand_avoided` is the no-intervention demand minus it.

**Reporting.** The headline is ABSOLUTE unmet simulated demand, with coverage (served / this state's demand), demand avoided versus
"none", and the served and unserved zones beside it. Coverage means the share of reachable simulated demand served; demand is a
simulated index, not people. A run with no depot access is `no_access`: nothing served, coverage 0.0, unmet = that state's total, as
in the runner. A solver failure reports coverage None, never 0. CAUTION: unmet demand can fall under an intervention even when the
run is `no_access`, because less flooding means less modelled need and not because anyone was reached, so the status and
`depot_access` must always be shown beside it (a test records this).

**Limits stated, not hidden.** Water levels are a rule-based simulator's modelled change, not a hydraulic simulation of water movement.
Link depth is the depth of the link's nearest zone (provisional P10), so which links close is not geographically validated; the
depot's own access link takes its depth from its nearest zone, so depot isolation follows that zone's modelled level.

**Observation (a test-run observation, not an experiment result; nothing was tuned).** With d_block 0.75, binary style, 10 units, T 20,
the same intervention in every zone: at 45 mm/hr the depot is isolated with no intervention and reachable with each of clear, add,
relocate and combine, each serving all six zones; at 60 mm/hr the depot stays isolated with none, clear, add and relocate (the last
three reduce unmet demand without serving anyone), and only combine restores access and serves all six zones.

**Tests and mutation checks.** Parity with the runner's Part 1 (status, served zones, routes, units, zone states, demand) on every G1
row with depot access plus some `no_access` rows; flood state, closures and depot access equal the engines called directly, for each
intervention and for a per-zone mixture; demand taken from the intervention's state and constant capacity (spies); validity,
units and determinism; headline consistency and separate served and unserved reporting; `no_access`, solver failure and
label checks; refusal of bad inputs; and source scans. Six mutations were applied by hand to the committed code on 2026-12-10 and each
made the tests fail: ignoring the intervention, recomputing capacity per intervention, taking demand from the no-intervention
state, unmet = total, accepting unknown zones, and ignoring d_block in the closures. The script is not committed.

**Open (unchanged by this section).** The operational state object and the adaptation engine; the plan, validate, stress and select
loop for Family 3 plans; any ML failure-risk forecast; the dashboard; reconciliation with the runner's Part 2; whether Family 3
should also run Plan B and Part 2 after link failures.

## Adaptation engine and operational state (documented 2026-12-10; REBUILT from the author's description; PROTOTYPE)
`stage4/operational_state.py` (tests in `tests/test_stage4_operational_state.py`, 37 tests). SYNTHETIC; every state carries a provenance
label (default "SYNTHETIC"). This module was rebuilt from the author's plain-words description in this repository; an earlier version
in another session is not available here and is not claimed identical. On this chain the module and its tests were merged unchanged from the
other session's bundle (its commit 8c6c9c9), where they were rebuilt from the same description; this chain's own Part 2 (the reviewed code) is the base.

**Responsibility, and only this.** The adaptation engine folds incoming information into the OPERATIONAL STATE, keeps an append-only
history of every accepted update, and NOTIFIES subscribers that the state changed. It does not check whether any plan is still valid,
decide whether re-planning is needed, call or choose any planner or repair rule, choose between Plan B Part 1 and Part 2, or create or
modify assignments. The state holds no plan, route or assignment. Those decisions belong to the OPTIMIZATION engine, which reads the
state (and may be called with or without adaptation). A source scan enforces: stdlib imports only, no planning vocabulary, no clock.

**Two tiers.** *Confirmed* (it HAS happened): `LinkFailed`, `LinkRestored`, `RainfallObserved`, `UnitsObserved`. *Predicted* (it is
LIKELY): `RainfallForecast`, `LinkFailureRisk` (0..1), `ZoneImpactPredicted` (severity, demand; ML). `failed_links` changes only through
the two link records, so a prediction, however high its risk, never closes a link. Any number of failures is accepted in any order (no
cap); a restoration removes one. Ids are opaque strings here; checking them against the world is the reader's job.

**Behaviour.** `apply_update(state, record, source)` is pure: it returns a new state with one more `HistoryEntry` (revision, tier, kind,
payload, before, after, source) or raises `StateUpdateError`, leaving the input unchanged. Revisions are monotonic; no wall clock is read.
`AdaptationEngine.update` applies the record, commits the new state, then calls each subscriber `callback(state, entry)` in order and
ignores what they return. A refused record notifies nobody. If a subscriber raises, the error propagates but the new state is already
committed. Three assumptions of the rebuild, open to change: the `LinkRestored` and `UnitsObserved` records exist (real links reopen;
units can become unavailable), and the subscriber-error behaviour above.

**Tests.** Failures accumulate with no cap; duplicate failure, unknown restoration and malformed records are refused without change;
predictions never touch the confirmed tier; per-key replacement and ordering; history append-only with before/after; immutability and
determinism; notification for predicted and confirmed updates, none for refused ones; boundary scans. Fifteen hand-applied mutations are
each caught (a risk closing a link, overwritten history, a failure cap, an imported planner, a plan field, a clock, and others); the
script is not committed.

**Not done / open.** The optimization workflow that reads this state is implemented (see its section). Still open: the ML failure-risk
predictor (none exists; `LinkFailureRisk` is only a slot); rainfall and forecast-change handling beyond recording them; the coordinator,
snapshot exporter and dashboard. The contingency-preparation risk threshold is a PROVISIONAL constant in `response.py`, not decided here.

## Optimization workflow `respond` (documented 2026-12-10; merged from the other session's bundle and adapted to this chain; PROTOTYPE; SYNTHETIC)
`stage4/response.py` (tests in `tests/test_stage4_response.py`, 38 tests; the suite passes, 618 tests). The optimization engine's own decision step. It READS the
operational state and its own previous `Response`; adaptation never calls it, and it never edits the state. Demand is a simulated
index, not people. Merged from the other session's bundle (its commit bcb4b68) and adapted to this chain's Part 2 API (`stress_eval.closure_sets`, `evaluate_plan`, `compare_part2_to_part1`, whose result key is `selected`); this chain's own Part 2, the reviewed code, is the base.

**Two kinds of trigger.** Both the ML engine (what is PREDICTED, for example a link "most likely to fail") and the adaptation engine (what
has HAPPENED, for example a link confirmed failed) trigger the optimization engine; both reach `respond` through the operational state, tagged
predicted or confirmed. A trigger is a notification, never a call, and never an instruction: the optimizer decides whether a plan is needed.
A PREDICTED trigger can make it PREPARE a plan that is NOT executed (step 7). A CONFIRMED trigger makes it decide and, if a plan is needed,
make it the ACTIVE plan (steps 3 to 6).

**Decision order** (each rule uses existing code; no selection criterion is invented):
1. Inputs: ML demand for every zone and observed units must be in the state, else `waiting_for_inputs` (nothing planned).
2. Network from CONFIRMED failures only (`network_from_failures`, same rule as `family2.multipliers` without its two-failure cap;
   a test pins them equal for 0-2 failures). A link that is not a routing link gives `invalid_input`. No depot access
   (`closure.depot_has_access`) gives `no_access`: the prior plan is kept but marked not valid; no plan is invented.
3. Same failures, units and demand as before: keep (`kept_no_change`). 4. Every prior assignment valid on the network
   (`sequence_checks.assignment_valid`) and its units fit: keep (`kept_still_valid`).
5. A plan PREPARED for exactly the failure set now confirmed, still valid on the real network: activate (`activated_prepared`).
6. Otherwise by the confirmed state: no failures: Plan A (`plan_coverage_max`); prior active is Plan A and exactly one failure:
   Adapted Plan A (`repair_plan_a`, R-A unchanged; if R-A cannot run it falls back to a fresh solve and says so); otherwise Plan B
   Part 1 (`plan_coverage_max`) and Part 2 (`planning.plan_b_part2_on`), evaluated by `stress_eval` and selected by the agreed rule
   `compare_part2_to_part1` (within 2 pp of Part 1's baseline; Metric B over all candidates better by strictly more than 0.5 pp).
   If Part 2 is undefined or not solved, Part 1 is used and the reason is recorded. Any number of failures is handled.
7. Contingency preparation: for each predicted link risk at or above `RISK_THRESHOLD`, the optimizer builds a HYPOTHETICAL network
   (confirmed failures plus that link), asks whether the active plan survives, and if not prepares a replacement with the same rules.
   Prepared plans are labelled "PREPARED FOR A PREDICTED EVENT; NOT ACTIVE" and never become active until the failure is
   CONFIRMED. A prediction never closes a road. A prepared plan is dropped, with a recorded reason, when its prediction falls below
   the threshold or the failure is confirmed.

**Generalization of existing code (behaviour unchanged; tests pin equality):** `planning.plan_b_part2_on` (any network) with
`plan_b_part2` as its Family 2 caller. `stress_eval.closure_sets` on this chain already takes a graph and the failed ids. Part 1 function bodies
are identical to the Group 1 commit in the AST. The workflow builds no assignment (every assignment is an object a planner returned), imports no solver and
not the adaptation module; scans enforce this.

**The risk threshold.** `RISK_THRESHOLD = 0.5` is ONE provisional, SIMULATED constant, used both to flag a risk and to start preparing.
The author chose 0.5 ("more likely than not") after discussion: preparing a plan is cheap and harmless because a prepared plan is never
executed, so a missed warning costs more than a false alarm; a level near zero would prepare for almost every link. It is not derived
from data and is not tuned against results, and it stays provisional until a validated predictor exists. A risk exactly at the
threshold prepares a plan (the comparison is `>=`). `None` switches preparation off. Whether and where plan coverage or
stress coverage is "rejected" beyond the existing 2 pp / 0.5 pp rules is an open contract decision. Gates G1, G3, G4 and G5 are
undefined and reported "not evaluated".

**Observation (test-run, not an experiment result; nothing tuned).** Scripted state sequences on the three reference configurations
reproduce `plan_a`, `repair_plan_a` and Plan B exactly. In the reference configuration and variant 1 the comparison selects Part 1
(delta Metric B is 0.0 pp); in variant 2 the second failure leaves Adapted Plan A valid and the workflow keeps it.

**Tests.** Scripted sequences vs the planners; any number of failures; spies proving each branch calls exactly the right planner and
that kept plans call none; missing inputs, invalid link, no access, units dropping; predicted-only updates change nothing; prepared plans
are not active, are activated only on confirmation and only if still valid, and are dropped when the prediction goes away; boundary
scans. On this chain eight mutations were applied by hand (a prediction closing a road, R-A for any failure count, never keeping a
still-valid plan, a prepared plan activated without re-checking, a prepared plan activated for a different failure set, the risk
threshold ignored, contingency preparation never running, and always selecting Part 2). Seven were caught by the ported tests. The
eighth (activating a prepared plan for a different failure set) survived, so the test
`test_a_prepared_plan_is_not_activated_for_a_different_confirmed_failure` was added, and it is now caught. The other session reported
eighteen mutations; they were not re-run here, and the script is not committed.

**Limitations and open.** Family 2 setting only: flood-driven closures are off, so drainage does not yet change this network (the
integration of drainage and flood closures is a separate step). R-A is defined only for Plan A plus one failure. Each predicted risk is
prepared independently; combinations of predicted failures are not. Continuity and reassignment costs are not modelled. The coordinator,
the ML link-failure predictor (none exists), the snapshot exporter and the dashboard are not built. Rainfall changes are recorded in
the state but do not yet change demand or closures here.

## ML link risk, zone what-if, coordinator and dashboard (documented 2026-12-13; PROTOTYPE; SYNTHETIC)

* **`link_risk.py` (ML).** Estimates, per routing link, the chance it is flood-blocked by the simulator's rule (water level >= 0.3 m). It is not
  structural failure. Features: rainfall, intervention, drain capacity, base blockage, secondary drain, elevation, density (never the realised
  water level). Links take the risk of their nearest zone (provisional). Scores are measured on held-out simulator data only. The ML engine
  says "this may happen"; it imports no planner and no state.
* **`stress_eval.risk_weighted_coverage`.** Exact (Fractions): sum of w_L * Cov(L) / (D * sum of w_L) over the candidate closures, with w_L the ML risk
  of link L. Reported next to each Plan B candidate when ML risks exist for every candidate closure. It is information only: the agreed Plan B
  rule (eligible if A loss <= 2 pp; Part 2 chosen only if Metric B improves by more than 0.5 pp) does not use it.
* **`whatif.py`.** Hypothetical zones (people, units needed, minutes) and one unit pool. Rule: maximize people, then fewer minutes, then fewer
  units, then earlier-named zones. A zone over the time limit, or needing more units than the pool, is ineligible. Every input is typed, none is
  predicted. Verified against a brute-force oracle in the tests.
* **`cycle.py`.** Coordinator only: it hands ML output and confirmed events to the adaptation engine and the optimizer and records snapshots. It
  makes no decision.
* **`story.py`.** The scripted incident (forecast and flood -> first failure -> ML road-risk warning -> second failure) for two drainage settings.
  The two failed links (bridge_2, then bridge_1) are SCRIPTED INPUTS, not ML predictions. It also exports the drainage grid, the what-if gallery
  and the bundled OpenStreetMap road geometry (`data/raw/osm_roads_andheri_east.json`, ODbL) used only to draw the map.
* **Dashboard.** `dashboard/dashboard_template.html` is filled by `scripts/build_dashboard.py` and contains no engine logic. Validation checks shown on
  the page (units within the pool, routes avoid failed roads, routes start at the depot, routes within the time limit) are computed by the page
  from the plan data; gates G1, G3, G4 and G5 are not defined and are shown as not evaluated.
* **Known limits.** At 60 mm/hr with no drainage the ML engine flags every link, while the Family 2 planning network excludes flood closures.
  Demand is a simulated index, not people. The census people layer is not in this base.

## Two-fleet resource allocation and the bridge scenario read-outs (documented 2026-12-14; PROTOTYPE; SYNTHETIC / HYPOTHETICAL)

**`fleetplan.py` (Resource Allocation tab).** Input: up to 4 fleets (the dashboard uses ambulances and fire brigades), up to 16 zones, each with people at risk, the number of each fleet it needs, minutes to reach, a time limit. All numbers are operator-entered and labelled `HYPOTHETICAL`; none comes from the ML engine.
- Decision rule (stated, no tuned weights): most people saved; then least total travel time; then fewest vehicles (summed over fleets); then zones listed first. A zone is served whole or not at all. A zone is ruled out if it is over the time limit or needs more of one fleet than the whole fleet holds.
- Method: exhaustive search over all 2^n combinations (numpy), cross-checked against a staged CP-SAT solve; any disagreement returns `solver_failure`, never a guess.
- Output: chosen plan, ledger (available, requested, allocated, remaining, utilization, shortfall, `request_exceeds_fleet`), per-zone state and reason, top-5 ranking, and explanation facts generated from computed numbers (alternatives are found by re-solving; "adding N to a fleet saves M more" is found by re-solving up to 60 more). A request larger than a fleet is flagged, never silently allocated.
- "People saved" means the people who can be saved if the zone is served, as typed by the operator. There is no partial coverage.
- The six presets S1 to S6 are hypothetical demo inputs written before the solver was run. `POST /api/allocate` (local app only) runs a manual scenario.
- It imports no planner, state or story module (tested).

**`bridge.py` and story step 5 (Bridge Scenario tab).** The story gains a fifth step, "validate and operator approval". It changes no state and no decision; it re-checks and shows the plan in force. `validate_active` re-checks with separate code: units within the pool, units match the served zones, no route uses a confirmed failed link, every route starts at the depot, every route is within the service time, served/unserved agree with the routes, and the Part 1 / Part 2 choice follows from the recorded numbers. Each is true or false; no pass mark is invented. `why_facts` writes the explanation only from the recorded comparison numbers. Neither Part 1 nor Part 2 wins by default.
- Three scenarios: none (a prepared plan is activated, no Plan B comparison), combine (Part 1 and Part 2 identical, Part 1 kept) and "part2" (combined works, 4 units, 25 minute limit: the agreed rule picks Part 2, found by scanning 90 variants with no threshold changed; it is rare).
- Honest limits: the two failed roads are scripted inputs, not ML predictions; the ML risk shown for them is the flood-block estimate and is often small; the demand index is not people; links are drawn as straight lines; gates G1, G3, G4, G5 are not defined.

## Known limits found while building (2026-12-06)
* Depot's own access link maps (P10) to zone_marol, whose simulator depth is 0.57 m even at 30 mm/hr. Under the approved
  grid the depot is isolated (`no_access`) in 513 of 540 runs; the other 27 are all 30 mm/hr with d_block 0.75 m.
* In those 27 runs no zone is ever over the service-time limit, so T has no effect on any approved-grid result.
* `depot_access_exempt` exists only as a flagged DIAGNOSTIC variant; it is not part of this contract.
* Part 2 is feasible-superset of Part 1 by construction, so B(Part 2) >= B(Part 1) always; the margin is the information.
  (This describes the runner's Part 2 only. `planning.plan_b_part2` guarantees worst case >= Part 1's, not an ordering of the
  all-candidate mean; see its section.)
