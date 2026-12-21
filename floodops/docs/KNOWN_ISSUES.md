# Known issues (as of the 21-12-2026 hand-over)

Run against `FloodOps_Dashboard_20_fix3_merged (1).html` (the final dashboard). 98 passed, 5 failed, 1 skipped.

The 5 failures look like **tests written for earlier pipeline stages that the later, accepted changes superseded**. They have not been edited; decide per test whether to update or retire it.

| Test | Why it fails against the final HTML |
|---|---|
| `test_final_audit.py::test_reference_network_uses_one_display_threshold_and_bridge2_stays_unconfirmed` | expects Bridge 3 (62.4%) = "At Risk"; the newer `test_ml_logic.py` (passing) locks it as "Monitor" |
| `test_final_audit.py::test_ml_play_button_drives_the_shared_event_clock` | expects no Play/Reset on the Reference Demo; the newer ML logic pass gives it its own Replay/Reset player |
| `test_dashboard_pipeline.py::test_final_dashboard_invariants` | compares the reference-demo dataset with an earlier version of `ml_reference_demo.json` |
| `test_timeline.py::test_reference_timeline_is_complete_ordered_and_distinguishes_roles` | timeline wording changed with the event ledger (`apply_event_ledger.py`) |
| `test_timeline.py::test_live_timeline_derived_transitions_follow_their_event` | same: now "Adaptation: Publish closure to shared network" |

Other notes
- `src/floodops/stage4/response.py` in this repo is the version that passes the whole engine suite (default risk threshold 0.5).
  An alternative `response.py` (default 0.7, rewritten stress helpers) was also supplied; it reproduces the final dashboard data identically
  (`scripts/regen_dashboard_stories.py --check` = 0 diffs for both) but fails 4 engine tests. Decide which is canonical.
- The full dashboard build chain could not be re-run end to end: the base `FloodOps_Dashboard_20_bridge1_first.html`, `apply_ml_fit.py` and the final merge step were not available. See `docs/PIPELINE.md`.

## Drainage tab (21-12-2026 map update)
- Zone outlines are illustrative drawings; road-to-zone assignment still uses the nearest-centre approximation.
- The map view is widened 1.33x horizontally; the basemap is generated artwork; flow lines are not modelled.
- Key Takeaways no longer overflows its card (checked in all five scenarios at 1672 x 941; `test_key_takeaways_fit_their_card_in_every_scenario`).
- Picking a scenario runs it immediately in the current page (the earlier preview-then-run step is gone); the drainage test was updated to match.
- Dashboard tests (run with `FLOODOPS_FINAL_HTML`, `FLOODOPS_ML_HTML` and `FLOODOPS_LEDGER_HTML` pointing at the final HTML): 93 pass, and the only failures are the 5 stale tests in the table above. The earlier "does not load" error came from the test regex matching the drainage page's embedded copy of the data block; the tests now take the last data block.
