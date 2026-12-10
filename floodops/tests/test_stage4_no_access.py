"""Run-level no_access (depot isolated) vs a depot-isolating STRESS case, and the statuses around them.
Nothing here runs a sweep; it exercises single scenarios of the approved G1 grid."""
import hashlib, json, pathlib
import pytest
from floodops.stage4 import grid as G, runner as RN, closure as C

ROOT = pathlib.Path(__file__).resolve().parents[1]
OPEN = G.Scenario(30, 0.75, "binary", 10, 20)           # the one G1 pattern where the depot keeps access
ISOLATED = G.Scenario(60, 0.3, "binary", 10, 20)


@pytest.fixture(scope="module")
def R():
    return RN.Runner()


# ---------------------------------------------------------------- run-level no_access
def test_run_level_no_access_has_undefined_B_and_is_not_comparable(R, monkeypatch):
    monkeypatch.setattr(RN, "solve", lambda *a, **k: (_ for _ in ()).throw(AssertionError("solver must not run")))
    row = R.run(ISOLATED)
    assert row["depot_isolated"] is True
    for part in ("part1", "part2"):
        assert row[part]["status"] == "no_access" and row[part]["A"] == 0.0 and row[part]["B"] is None
        assert row[part]["served"] == {} and row[part]["units_used"] == 0
    cmp_ = row["comparison"]
    assert cmp_["outcome"] == "not_comparable" and cmp_["outcome"] not in ("tie", "part1_wins", "part2_wins")
    assert cmp_["B_diff_pp"] is None and cmp_["A_diff_pp"] == 0.0 and "no_access" in cmp_["reason"]
    assert row["failed_gates"] == ["G2"] and "depot isolated" in row["gate_reasons"]["G2"]
    st = row["stress"]
    assert st["cases_evaluated"] == 0 and st["excluded"] == [] and st["library_size"] == row["stress_library_size"]
    assert set(row["zone_states"].values()) == {"unreachable"}


def test_no_access_is_never_a_tie_across_all_20_closure_patterns_of_g1(R):
    """One run per (rainfall, d_block) pattern. Matches the documented structural preview: 19 of 20 isolate the depot."""
    rows = [R.run(G.Scenario(r, d, "binary", 10, 20)) for r in G.RAINFALL_MM_HR for d in G.D_BLOCK_M]
    iso = [r for r in rows if r["depot_isolated"]]
    openr = [r for r in rows if not r["depot_isolated"]]
    assert (len(iso), len(openr)) == (19, 1)
    for r in iso:
        assert r["comparison"]["outcome"] == "not_comparable" and r["part1"]["B"] is None and r["part2"]["B"] is None
        assert r["failed_gates"] == ["G2"] and r["stress"]["cases_evaluated"] == 0
    for r in openr:
        assert "failed_gates" not in r                    # not evaluated != passed; see contract
        assert r["part1"]["B"] is not None and r["comparison"]["outcome"] != "not_comparable"


# ---------------------------------------------------------------- depot-isolating stress case stays INSIDE Metric B
def test_depot_isolating_stress_case_is_a_valid_zero_inside_metric_B(R, monkeypatch):
    captured = []
    orig = R._stress

    def spy(plans, library, D_cents, valid_links):
        cov, excluded = orig(plans, library, D_cents, valid_links)
        captured.append((list(library), cov, excluded))
        return cov, excluded

    monkeypatch.setattr(R, "_stress", spy)
    row = R.run(OPEN)
    assert row["depot_isolated"] is False and len(captured) == 1
    library, cov, excluded = captured[0]
    depot = R.world.resources.depot_node
    depot_links = [l.link_id for l in R.world.links if depot in (l.a, l.b)]
    assert len(depot_links) == 1 and depot_links[0] in library            # the depot's only link is a stress case
    i = library.index(depot_links[0])
    n = len(library)
    assert excluded == [] and n == row["stress"]["cases_evaluated"] == row["stress"]["library_size"]
    for part in ("part1", "part2"):
        c = cov[part]
        assert c[i] == 0.0                                                  # valid zero-coverage case, not a failure
        assert row[part]["B"] == round(sum(c) / n, 4)                       # counted in numerator AND denominator
        others = [x for j, x in enumerate(c) if j != i]
        assert row[part]["B"] <= sum(others) / len(others) + 1e-12          # inclusion can only lower B
        assert row[part]["B"] is not None and row[part]["A"] > 0
    assert row["comparison"]["outcome"] in ("part1_wins", "part2_wins", "tie")


# ---------------------------------------------------------------- the three situations stay distinct
def test_no_access_stress_isolation_and_solver_failure_are_reported_distinctly(R, monkeypatch):
    no_access = R.run(ISOLATED)
    connected = R.run(OPEN)
    monkeypatch.setattr(RN, "solve", lambda *a, **k: ("solver_failure", {}))
    failed = R.run(OPEN)
    sig = lambda r: (r["part1"]["status"], r["part1"]["A"] is None, r["part1"]["B"] is None, r["comparison"]["outcome"],
                     r["comparison"].get("reason"))
    assert no_access["part1"]["status"] == "no_access" and no_access["part1"]["A"] == 0.0        # valid, A defined
    assert failed["part1"]["status"] == "solver_failure" and failed["part1"]["A"] is None          # invalid, A null
    assert connected["part1"]["status"] in ("solved_optimal", "solved_feasible")
    assert len({sig(no_access), sig(failed), sig(connected)}) == 3
    assert "no_access" in no_access["comparison"]["reason"] and "solver_failure" in failed["comparison"]["reason"]
    assert "failed_gates" not in failed and "failed_gates" in no_access                              # only G2 is recorded


def test_solver_failure_is_still_never_scored_as_zero_and_not_a_g2_failure(R, monkeypatch):
    monkeypatch.setattr(RN, "solve", lambda *a, **k: ("solver_failure", {}))
    row = R.run(OPEN)
    assert row["part1"]["A"] is None and row["part1"]["B"] is None and row["comparison"]["outcome"] == "not_comparable"
    assert row["depot_isolated"] is False and "failed_gates" not in row


# ---------------------------------------------------------------- history and docs
def test_recorded_review_gate_output_is_a_pre_fix_historical_record():
    """data/sweep_review_gate.json predates the fix: its no_access rows show the superseded 'tie' / B=0.0.
    It must not be regenerated or relabelled silently; re-runs go in a NEW file."""
    f = ROOT / "data/sweep_review_gate.json"
    assert hashlib.sha256(f.read_bytes()).hexdigest() == "719528726c8ca78b41884048509fd369ee050a89d44c366baafcfc3c7fcc8a7d"
    rows = [r for r in json.loads(f.read_text()) if r["part1"]["status"] == "no_access"]
    assert len(rows) == 6 and all(r["comparison"]["outcome"] == "tie" and r["part1"]["B"] == 0.0 for r in rows)


def test_contract_records_the_no_access_revision():
    t = " ".join((ROOT / "docs/STAGE4_CONTRACT.md").read_text().split())      # undo line wrapping
    for must in ("Run-level `no_access` vs a depot-isolating stress case", "Metric B is undefined", "never 0.0",
                 "`not_comparable` (never `tie`)", "G2 (depot access)", "stays **inside** Metric B",
                 "does NOT mean those gates passed", "BEFORE this fix", "byte-identical"):
        assert must in t, must
