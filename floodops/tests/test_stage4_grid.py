import json, pathlib
from floodops.stage4 import grid as g

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_main_grid_is_540_unique_and_matches_the_stated_axes():
    s = g.main_grid()
    assert len(s) == 540 == 5 * 4 * 3 * 3 * 3
    assert len({x.key for x in s}) == 540
    assert {x.capacity_divisor for x in s} == {10}


def test_calibration_grid_is_separate_and_not_in_the_main_grid():
    c = g.calibration_grid()
    assert len(c) == 1080 and {x.capacity_divisor for x in c} == {8, 12}
    assert not {x.key for x in c} & {x.key for x in g.main_grid()}


def test_d_free_is_always_below_d_block():
    for s in g.main_grid():
        if s.style != "binary":
            assert 0 < s.d_free_m < s.d_block_m


def test_speed_multiplier_boundaries_and_the_visible_cliff():
    # binary: full speed below d_block, closed at d_block
    assert g.speed_multiplier(0.29, 0.3, None) == 1.0 and g.speed_multiplier(0.3, 0.3, None) == 0.0
    # graded: 1 up to d_free, linear down, 0.2 just below d_block, closed at d_block
    d_free = 0.33 * 0.3
    assert g.speed_multiplier(d_free, 0.3, d_free) == 1.0
    assert abs(g.speed_multiplier(0.3 - 1e-9, 0.3, d_free) - g.M_MIN) < 1e-6      # the cliff
    assert g.speed_multiplier(0.3, 0.3, d_free) == 0.0
    mid = g.speed_multiplier((d_free + 0.3) / 2, 0.3, d_free)
    assert g.M_MIN < mid < 1.0
    depths = [d_free + i * (0.3 - d_free) / 20 for i in range(20)]
    ms = [g.speed_multiplier(d, 0.3, d_free) for d in depths]
    assert all(a >= b for a, b in zip(ms, ms[1:]))                                # monotone non-increasing


def test_statuses_are_distinct_and_solved_hides_nothing():
    assert set(g.RUN_STATUSES) == {"no_access", "solved_optimal", "solved_feasible", "solver_failure"}
    assert "solved" not in g.RUN_STATUSES


def test_exported_definition_matches_the_module():
    exported = json.loads((ROOT / "data/sweep_grid.json").read_text())
    assert exported == json.loads(json.dumps(g.definition()))


def test_every_provisional_value_is_listed():
    assert [p[0] for p in g.PROVISIONAL] == ["P17", "P18", "P19", "P20", "P21", "P22", "P23"]
