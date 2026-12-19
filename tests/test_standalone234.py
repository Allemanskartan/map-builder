"""The two diagnostic maps must vary layout without changing style or extent."""

import runpy
from dataclasses import replace
from pathlib import Path

from shapely import box, union_all

from allemanskartan.products import PRODUCTS

spike = runpy.run_path(str(Path(__file__).parents[1] / "spikes/standalone234.py"))


def test_identical_footprint_with_fewer_tiles():
    footprints = []
    for coarse, expected in [(True, 12), (False, 514)]:
        bounds = spike["areas"](spike["LAYOUT"], coarse)
        assert len(bounds) == expected
        cells = [box(x, y, right, top) for y, x, top, right in bounds]
        footprint = union_all(cells)
        assert footprint.area == sum(c.area for c in cells)
        footprints.append(footprint)
    assert footprints[0].equals(footprints[1])


def test_wide_map_has_no_detail_or_routing_rules():
    product = replace(PRODUCTS["topo50"], family_id=5831)
    files = spike["styles"](product)
    for name in ("points", "lines", "polygons"):
        rules = [line for line in files[name].splitlines() if line.startswith("lm:l=")]
        assert rules
        assert all("resolution 16-16" in line and "road_class" not in line for line in rules)
    assert "0:24, 1:18, 2:16" in files["options"]
