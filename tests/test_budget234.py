"""The tile budget maps must vary only in the number of tiles."""

import runpy
from pathlib import Path

import pytest
from shapely import box, union_all

from allemanskartan.products import PRODUCTS

spike = runpy.run_path(str(Path(__file__).parents[1] / "spikes/budget234.py"))
areas, LAYOUT = spike["wide"]["areas"], spike["wide"]["LAYOUT"]


def cells(bounds):
    return [box(x, y, right, top) for y, x, top, right in bounds]


@pytest.mark.parametrize("count", [*spike["SIZES"].values(), 180])
def test_same_footprint_in_the_wanted_number_of_tiles(count):
    bounds = spike["layout"](LAYOUT, count)
    assert len(bounds) == count
    assert all(v % spike["STEP"] == 0 for rect in bounds for v in rect)
    tiles = cells(bounds)
    footprint = union_all(tiles)
    assert footprint.area == sum(t.area for t in tiles)
    assert footprint.equals(union_all(cells(areas(LAYOUT, True))))


def test_own_family_for_every_map():
    used = {5831, 5832, 5833}  # Wide 12, Wide 514; 5833 is #244's, and was used for #243
    assert not used & spike["SIZES"].keys()
    assert not spike["DEEP"].keys() & (used | spike["SIZES"].keys())


@pytest.mark.parametrize(
    ("deep", "added", "range_"), [((14,), ", 3:14", "14-16"), ((14, 12), ", 3:14, 4:12", "12-16")]
)
def test_deep_map_only_adds_levels(deep, added, range_):
    plain, levels = spike["styles"](PRODUCTS["topo50"])
    files, deep_levels = spike["styles"](PRODUCTS["topo50"], deep)
    assert deep_levels == levels + added
    assert {k for k in plain if plain[k] != files[k]} == {"options", "points", "lines", "polygons"}
    for name in ("points", "lines", "polygons"):
        assert files[name].replace(range_, "16-16") == plain[name]
