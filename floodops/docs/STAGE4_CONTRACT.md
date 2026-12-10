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

**Status (updated 2026-12-07).** Implemented since this section was written, each documented in its own section below:
the V1-V6 sequence checks (`sequence_checks.py`), the R-A repair rule for Adapted Plan A (`repair.py`) and the Plan A
generator (`planning.py`). **Still not implemented (open; nothing here approves them):** bridge selection and its
non-degeneracy criterion; the adaptation engine (state update and re-plan triggering); Plan B
for Family 2 (Part 1 and Part 2); the Family 2 stress library after failures; gates, metrics, selection policy and any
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
applies no gate, policy or sweep, contains no link id, and does not use the legacy hand-picked fixture. Plan A is built by
tests from shortest paths, since no Plan A builder exists yet.

**Not stored yet.** The runner does not record these diagnostics: idle units and reachable-but-unserved demand are returned by
`repair_plan_a` only, and are not yet written to any runner row, report or gate record. The runner outcome vocabulary and gate
recording are unchanged. Plan B (Part 1 and Part 2), the Family 2 stress library, metrics and selection remain open.

## Family 2 Plan A generator and component responsibilities (documented 2026-12-08; PLAN A ONLY)
`stage4/planning.py` (tests in `tests/test_stage4_planning.py`) produces Plan A for a Family 2 (SYNTHETIC DECK SCENARIO)
scenario by calling the solver of record, `allocation.solve`. Reports carry `family: "F2"` and the label
`SYNTHETIC DECK SCENARIO`. It is a prototype; no Family 2 result exists.

**Component responsibilities (unchanged; no new component).** The five agreed components are the drainage simulation, the ML
engine, the optimization engine, the adaptation engine, and validation / stress testing (which may sit inside the optimizer
workflow). `planning.py` and `repair.py` are part of the OPTIMIZATION ENGINE: they decide units and routes. `sequence_checks.py`
and the stress library belong to validation / stress testing. The ADAPTATION engine is responsible for updating the
operational state and triggering re-planning; it does not assign routes or units. When it is built it may CALL the optimizer
(`planning.py`, and `repair.py` as optimizer-side repair logic); it never assigns anything itself. The adaptation engine is
NOT implemented yet.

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

**Scope.** `planning.py` does not import or modify the runner, and calls no stress library, gate, metric or policy. It builds
no Plan B, performs no adaptation and implements no Part 2. The caller supplies the demand vector (Stage 3 predictions, a
simulated index, not people) and `capacity_per_unit = D_ref / divisor`.

**Tests.** Parity: candidates equal `Runner._candidates` on 12 Family 2 network states and 25 flooded G1 networks, and the
plan equals `Runner.run`'s Part 1 on all 27 G1 rows with depot access plus 4 run-level `no_access` rows. The objective equals
the independent `brute_force` oracle. The result feeds `repair_plan_a` and the V1-V6 checks unchanged. Source scan: no link id
and no runner or legacy import. Deliberate mutations are caught (K_ROUTES, ignoring T, wrong candidate, applying named
failures, skipping `no_access`, a mislabelled zone state, a lexicographic reordering). The tests assert no experimental outcome.

## Known limits found while building (2026-12-06)
* Depot's own access link maps (P10) to zone_marol, whose simulator depth is 0.57 m even at 30 mm/hr. Under the approved
  grid the depot is isolated (`no_access`) in 513 of 540 runs; the other 27 are all 30 mm/hr with d_block 0.75 m.
* In those 27 runs no zone is ever over the service-time limit, so T has no effect on any approved-grid result.
* `depot_access_exempt` exists only as a flagged DIAGNOSTIC variant; it is not part of this contract.
* Part 2 is feasible-superset of Part 1 by construction, so B(Part 2) >= B(Part 1) always; the margin is the information.
