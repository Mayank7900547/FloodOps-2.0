#!/usr/bin/env python3
"""Key Takeaways card fix, applied to the integrated dashboard that apply_drainage_map.py produced (v13).

    python dashboard/apply_takeaways_fix.py FloodOps_Dashboard_final.html FloodOps_Dashboard_final.html

Only two CSS rules of the embedded drainage page change: the provenance line moves into the card header, and the
takeaway list gets slightly tighter spacing, so the third takeaway no longer runs under the provenance text.
Display only; no data, geometry or model output is touched.  The script stops if the input is not the expected build."""
import sys

EDITS = [
    ("#kt{list-style:none;margin:0.7rem 0 0;padding:0;font-size:1.16rem;line-height:1.28}",
     "#kt{list-style:none;margin:0.4rem 0 0;padding:0;font-size:1.1rem;line-height:1.25}"),
    ("#prov{position:absolute;right:1.2rem;bottom:0.5rem;font-size:0.85rem;color:#6A7FA3;text-align:right;max-width:47rem}",
     "#prov{position:absolute;right:1.2rem;top:0.9rem;bottom:auto;font-size:0.85rem;line-height:1.25;color:#6A7FA3;text-align:right;max-width:31rem}"),
]


def main(src, out):
    h = open(src, encoding="utf8", newline="").read()
    for old, new in EDITS:
        if h.count(old) != 1:
            sys.exit("input is not the expected dashboard build; nothing written")
        h = h.replace(old, new)
    open(out, "w", encoding="utf8", newline="").write(h)
    print("wrote", out)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
