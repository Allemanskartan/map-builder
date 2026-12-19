"""The national trial map: a smaller layout and wider levels, production untouched."""

import runpy
from pathlib import Path

from allemanskartan import offline, stylegen
from allemanskartan.products import PRODUCTS

ROOT = Path(__file__).parents[1]
spike = runpy.run_path(str(ROOT / "spikes/national234.py"))
layout = runpy.run_path(str(ROOT / "spikes/layout234.py"))


def area(rects):
    return sum((c - a) * (d - b) for a, b, c, d in rects)


def test_layout_keeps_the_regions_in_fewer_tiles():
    new = layout["rectangles"](spike["LAYOUT"])
    old = layout["rectangles"](ROOT / "layout/sweden")
    assert len(new) <= 180 and area(new.values()) == area(old.values())
    assert all(n // 10_000 == spike["FAMILY"] for n in new)
    folders = spike["LAYOUT"], ROOT / "layout/sweden"
    for a, b in zip(*map(offline.read_regions, folders), strict=True):
        assert (a["id"], a["bounds"]) == (b["id"], b["bounds"])
        assert area(new[t] for t in a["tiles"]) == area(old[t] for t in b["tiles"])
        assert max(a["estimated_rgn_mb"]) <= 13.5


def test_only_rules_of_the_widest_level_change():
    product = PRODUCTS["topo50"]
    rules = stylegen._green_rules(
        stylegen.load(product.style_dir / "mapping.csv"), product.style_dir
    )
    wider = spike["wider_rules"](rules)
    assert len(wider) == len(rules)
    changed = [(a, b) for a, b in zip(rules, wider, strict=True) if a != b]
    assert changed and all(int(a.resolution.split("-")[0]) <= 16 for a, _ in changed)
    assert {b.resolution for _, b in changed} <= {"14", "14-16"}
    with spike["fewer_tiles"]():
        assert PRODUCTS["topo50"].levels == f"{product.levels}, 7:14"
    assert PRODUCTS["topo50"] == product
