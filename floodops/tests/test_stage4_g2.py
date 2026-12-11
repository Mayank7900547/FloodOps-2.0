"""G2 documentation + separation tests. Nothing here runs a sweep, a solver or a closure model."""
import hashlib, json, pathlib, random
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
import numpy as np
import pytest

from floodops.stage4 import grid as g1, grid_g2 as g2

ROOT = pathlib.Path(__file__).resolve().parents[1]
G1_PATH, G2_PATH = ROOT / "data/sweep_grid.json", ROOT / "data/sweep_grid_g2.json"


# ---------------------------------------------------------------- G1 is untouched
def test_g1_file_is_byte_identical_to_the_approved_baseline():
    b = G1_PATH.read_bytes()
    assert len(b) == g2.G1_FILE_BYTES == 1167
    assert hashlib.sha256(b).hexdigest() == g2.G1_FILE_SHA256, "G1 (data/sweep_grid.json) was modified"

def test_g1_grids_and_definition_are_unchanged():
    assert g1.D_BLOCK_M == (0.15, 0.30, 0.50, 0.75)
    assert len(g1.main_grid()) == 540 and len(g1.calibration_grid()) == 1080
    assert json.loads(G1_PATH.read_text()) == json.loads(json.dumps(g1.definition()))
    assert "G2" not in G1_PATH.read_text() and "g2" not in json.dumps(g1.definition()).lower()
    assert [p[0] for p in g1.PROVISIONAL] == ["P17", "P18", "P19", "P20", "P21", "P22", "P23"]


# ---------------------------------------------------------------- the blocking-depth rule
def _independent_thresholds():
    from floodops.world import build_world
    from floodops.world.residual import build_residual_state
    w = build_world()
    vals = [z.water_level_m for r in g1.RAINFALL_MM_HR for z in build_residual_state(w, r).zones]
    assert len(vals) == 30
    out = []
    for p in (25, 50, 75, 90):
        raw = float(np.percentile(np.array(vals), p, method="linear"))
        out.append(float(Decimal(repr(round(raw, 9))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)))
    return out

def test_thresholds_are_recomputed_from_the_simulator_and_match_the_record():
    assert _independent_thresholds() == [0.42, 0.86, 1.47, 2.61] == list(g2.d_block_m())
    stored = json.loads(G2_PATH.read_text())["blocking_depth_rule"]
    assert stored["thresholds_m"] == [0.42, 0.86, 1.47, 2.61]
    assert stored["n_values"] == 30 and stored["intervention"] == "none"

def _depth_values():
    return [v for d in g2.no_intervention_zone_depths().values() for v in d.values()]

def test_rounding_rule_decides_the_third_threshold_and_is_recorded():
    r = json.loads(G2_PATH.read_text())["blocking_depth_rule"]
    assert r["raw_percentiles_m_exact"] == ["0.415", "0.86", "1.465", "2.606"]
    assert r["exact_ties_at_rounding_step"] == ["0.415", "1.465"]
    assert r["thresholds_m"][2] == 1.47 and r["float_half_even_result_not_used_m"][2] == 1.46
    assert r["rounding_mode"] == "ROUND_HALF_UP" == g2.ROUNDING_MODE
    assert "exact rational arithmetic" in r["rounding_rule"] and "no floats" in r["rounding_rule"]
    assert "exact rational arithmetic" in r["percentile_method"]

def test_exact_raw_percentiles_are_exact_fractions_not_floats():
    ex = [g2.exact_percentile(_depth_values(), p) for p in g2.PERCENTILES]
    assert all(isinstance(x, Fraction) for x in ex)
    assert ex == [Fraction(83, 200), Fraction(43, 50), Fraction(293, 200), Fraction(1303, 500)]
    assert [g2.round_half_up(x) for x in ex] == [Fraction(42, 100), Fraction(86, 100), Fraction(147, 100), Fraction(261, 100)]

def test_every_exact_tie_rounds_up_never_to_even():
    for k in range(0, 1000):                                   # x.xx5 for 0.005 .. 9.995, all exact halves
        tie = Fraction(2 * k + 1, 200)
        assert g2.round_half_up(tie) == Fraction(k + 1, 100)
        assert g2.round_half_up(str(Decimal(tie.numerator) / Decimal(tie.denominator))) == Fraction(k + 1, 100)
    assert g2.round_half_up(Fraction(1, 200)) == Fraction(1, 100) and g2.round_half_up("0.415") == Fraction(42, 100)

def test_round_half_up_matches_decimal_half_up_on_random_exact_inputs():
    rnd = random.Random(20261206)
    for _ in range(3000):
        txt = f"{rnd.randint(0, 99999) / 10000:.4f}"
        assert g2.round_half_up(txt) == Fraction(Decimal(txt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

def test_float_noise_is_refused_not_silently_rounded():
    assert g2.to_exact(0.88) == Fraction(22, 25)                              # a normal simulator depth
    for bad in (0.1 + 0.2, 1.4649999999999999, float(np.float64(1.465) * 3 / 3 + 1e-12)):
        with pytest.raises(ValueError, match="short exact decimal"):
            g2.to_exact(bad)
    with pytest.raises(ValueError): g2.round_half_up(-0.01)
    with pytest.raises(TypeError): g2.to_exact(True)

def test_exact_percentile_agrees_with_numpy_for_every_method_and_is_order_independent():
    vals = _depth_values(); fv = np.array([float(v) for v in vals])
    for m in ("linear", *g2.INFORMATIONAL_METHODS):
        for p in range(0, 101, 5):
            assert abs(float(g2.exact_percentile(vals, p, m)) - float(np.percentile(fv, p, method=m))) < 1e-9, (m, p)
    shuffled = list(vals); random.Random(1).shuffle(shuffled)
    assert [g2.exact_percentile(shuffled, p) for p in g2.PERCENTILES] == [g2.exact_percentile(vals, p) for p in g2.PERCENTILES]

def test_thresholds_are_increasing_and_inside_the_observed_depth_range():
    depths = [v for d in g2.no_intervention_zone_depths().values() for v in d.values()]
    t = list(g2.d_block_m())
    assert t == sorted(set(t)) and min(depths) <= t[0] and t[-1] <= max(depths)

def test_other_percentile_conventions_are_recorded_as_rule_sensitivity_not_used():
    s = json.loads(G2_PATH.read_text())["blocking_depth_rule"]["rule_sensitivity"]
    assert set(s) == set(g2.INFORMATIONAL_METHODS) and all(v != [0.42, 0.86, 1.47, 2.61] for v in s.values())


# ---------------------------------------------------------------- the G2 grid
def test_g2_grid_is_540_unique_and_differs_from_g1_only_in_d_block():
    s = g2.g2_grid()
    assert len(s) == 540 and len({x.key for x in s}) == 540
    assert all(x.key.startswith("G2_") and x.grid == "G2" for x in s)
    assert {x.d_block_m for x in s} == set(g2.d_block_m()) and {x.d_block_m for x in s}.isdisjoint(g1.D_BLOCK_M)
    for axis, vals in (("rainfall_mm_hr", g1.RAINFALL_MM_HR), ("style", g1.STYLES),
                       ("units", g1.RESOURCE_UNITS), ("service_time_min", g1.SERVICE_TIME_MIN)):
        assert {getattr(x, axis) for x in s} == set(vals)
    assert {x.capacity_divisor for x in s} == {g1.CAPACITY_DIVISOR}
    assert all(x.d_free_m is None or 0 < x.d_free_m < x.d_block_m for x in s)

def test_exported_g2_definition_matches_the_code():
    assert json.loads(G2_PATH.read_text()) == json.loads(json.dumps(g2.g2_definition()))

def test_g2_is_recorded_as_defined_not_run_with_limitations():
    d = json.loads(G2_PATH.read_text())
    assert d["status"] == "defined_not_run" and d["grid_id"] == "G2" and d["differs_from_g1_only_in"] == "d_block_m"
    assert d["g1_baseline"]["sha256"] == g2.G1_FILE_SHA256
    assert len(d["limitations"]) >= 6 and any("rainfall grid" in x for x in d["limitations"])
    assert "does not replace G1" in d["role"]
    assert [p["id"] for p in d["provisional"]] == ["P24", "P25"]


# ---------------------------------------------------------------- G2 can never be merged into G1 or the side-sweep
def test_g2_keys_are_disjoint_from_g1_and_the_capacity_side_sweep():
    k2 = {s.key for s in g2.g2_grid()}
    assert not k2 & {s.key for s in g1.main_grid()} and not k2 & {s.key for s in g1.calibration_grid()}

def test_main_and_calibration_grids_never_contain_g2_rows():
    assert not any(isinstance(s, g2.ScenarioG2) for s in g1.main_grid() + g1.calibration_grid())
    assert {g2.grid_id_of(s) for s in g1.main_grid()} == {"G1"}
    assert {g2.grid_id_of(s) for s in g1.calibration_grid()} == {"CAL"}
    assert {g2.grid_id_of(s) for s in g2.g2_grid()} == {"G2"}

def test_require_single_grid_accepts_one_grid_and_refuses_any_mix():
    assert g2.require_single_grid(g1.main_grid()) == "G1"
    assert g2.require_single_grid(g2.g2_grid()) == "G2"
    assert g2.require_single_grid(g1.calibration_grid()) == "CAL"
    for mixed in (g1.main_grid() + g2.g2_grid(), g1.main_grid()[:5] + g2.g2_grid()[:5],
                  g1.main_grid() + g1.calibration_grid(), g2.g2_grid()[:3] + g1.calibration_grid()[:3]):
        with pytest.raises(ValueError, match="refusing to merge"):
            g2.require_single_grid(mixed)

def test_unknown_scenarios_belong_to_no_grid():
    with pytest.raises(ValueError):
        g2.grid_id_of(g1.Scenario(30, 0.99, "binary", 5, 15))
    with pytest.raises(ValueError):                      # a G2-looking row with a non-G2 depth
        g2.grid_id_of(g2.ScenarioG2(30, 0.99, "binary", 5, 15))


# ---------------------------------------------------------------- structural previews (not sweep results)
def test_structural_previews_are_recomputed_and_labelled_as_previews():
    assert g2.depot_access_link() == ("depot_marol_fire_brigade__marol_naka", "zone_marol")
    p = json.loads(G2_PATH.read_text())["structural_previews"]
    assert (p["G1"]["patterns_isolated"], p["G1"]["runs_isolated"]) == ("19 of 20", "513 of 540")
    assert (p["G2"]["patterns_isolated"], p["G2"]["runs_isolated"]) == ("13 of 20", "351 of 540")
    assert g2.depot_access_preview(g1.D_BLOCK_M) == p["G1"] and g2.depot_access_preview(g2.d_block_m()) == p["G2"]
    for v in p.values():
        assert "not a completed sweep result" in v["status"] and "STRUCTURAL PREVIEW" in v["status"]


# ---------------------------------------------------------------- docs
def test_contract_records_g1_and_g2_without_approving_a_run():
    t = (ROOT / "docs/STAGE4_CONTRACT.md").read_text()
    for must in ("G1: approved baseline", "G2: exploratory sensitivity grid", "byte-identical", "1.47",
                 "exact rational arithmetic", "approved 2026-12-06", "no Python `round()`",
                 "0.42, 0.86, 1.47, 2.61", "513 of 540", "351 of 540", "not a completed Stage 4 sweep",
                 "NOT approval to run", "require_single_grid", "half UP", "does not replace G1"):
        assert must in t, must
