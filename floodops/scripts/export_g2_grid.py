"""Write data/sweep_grid_g2.json from stage4.grid_g2.g2_definition().
Refuses to touch data/sweep_grid.json (G1, the approved baseline).
Usage: PYTHONPATH=src python3 scripts/export_g2_grid.py"""
import json, pathlib
from floodops.stage4 import grid_g2

root = pathlib.Path(__file__).resolve().parents[1]
out = root / "data" / "sweep_grid_g2.json"
assert out.name != "sweep_grid.json"
out.write_text(json.dumps(grid_g2.g2_definition(), indent=2) + "\n")
print("wrote", out.relative_to(root))
