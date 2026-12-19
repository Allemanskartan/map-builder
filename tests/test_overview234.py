"""Guard the scope of the Montana overview experiment."""

import runpy
from pathlib import Path

from shapely import Point

from allemanskartan import stylegen
from allemanskartan.products import PRODUCTS

spike = runpy.run_path(str(Path(__file__).parents[1] / "spikes/overview234.py"))


def test_rank_requires_one_nearby_town():
    a, b = Point(0, 0), Point(5000, 0)
    detailed = [("A", a), ("A", b), ("B", b), ("C", a)]
    ranked = [("A", a), ("B", a), ("C", Point(6001, 0)), ("D", b)]
    assert spike["match"](detailed, ranked) == {"B": [b]}


def test_overview_variants():
    rules = stylegen.load(PRODUCTS["topo50"].style_dir / "mapping.csv")
    adjust = spike["adjust"]
    assert list(adjust(rules, "control")) == rules
    for mode, layers in [
        ("towns", set()),
        ("water", {"mark1000"}),
        ("roads", {"mark1000", "vaglinje1000"}),
    ]:
        changed = list(adjust(rules, mode))
        context = [r for r in changed if r.layer.endswith("1000") and r.kind != "drop"]
        assert {r.layer for r in context} == layers
        assert all(r.resolution == "16-16" and not r.name and not r.options for r in context)
        cities = [r for r in changed if r.layer == "textpunkt" and r.type == "0x0400"]
        assert [r.resolution for r in cities] == ["15", "18"]
        assert cities[0].condition == cities[1].condition + " & lm:overview=yes"
