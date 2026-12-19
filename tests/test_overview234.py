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
        ("minimal", set()),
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


def test_minimal_hides_only_overview_geometry():
    rules = stylegen.load(PRODUCTS["topo50"].style_dir / "mapping.csv")
    towns = list(spike["adjust"](rules, "towns"))
    minimal = list(spike["adjust"](rules, "minimal"))
    for before, after in zip(towns, minimal, strict=True):
        if before.kind in ("polygon", "line") and before.resolution in ("14", "16"):
            assert after.resolution == "18"
        else:
            assert before == after


def test_tile_comparison_ignores_only_family_prefix(monkeypatch):
    import pytest

    inspect = runpy.run_path(str(Path(__file__).parents[1] / "spikes/check234.py"))["inspect"]

    def fake_decode(path, tiles):
        assert tiles
        prefix = "5766" if path.stem == "ak234-control" else "5767"
        for number in ("0001", "0002"):
            tile = prefix + number
            yield {"type": "Feature", "properties": {"tile": tile, "level": 0, "label": number}}
            yield {
                "type": "Feature",
                "properties": {
                    "tile": tile,
                    "level": 6,
                    "kind": "line",
                    "type": "0x1",
                    "road": path.stem != "ak234-minimal",
                },
            }
            yield {
                "type": "Tile",
                "properties": {"tile": tile, "route_centres": 1, "restrictions": 0},
            }

    monkeypatch.setitem(inspect.__globals__, "decode", fake_decode)
    control, _ = inspect(Path("ak234-control.img"))
    minimal, _ = inspect(Path("ak234-minimal.img"))
    assert control == minimal
    assert control["0001"] != control["0002"]
    with pytest.raises(ValueError, match="routable"):
        inspect(Path("ak234-roads.img"))


def test_spacing_uses_rank_and_distance_not_input_order(monkeypatch):
    places = [
        ("small", Point(20000, 0)),
        ("large", Point(0, 0)),
        ("peer", Point(10000, 0)),
        ("middle", Point(5000, 0)),
        ("far", Point(35000, 0)),
    ]
    ranks = [6, 8, 8, 7, 6]
    spaced = spike["spaced"]
    monkeypatch.setitem(
        spaced.__globals__,
        "towns",
        lambda folder, minimum: [p for p, r in zip(places, ranks, strict=True) if r >= minimum],
    )
    assert set(spaced(places, None)) == {"large", "peer", "far"}


def test_refined_types_are_isolated_to_overview():
    rules = stylegen.load(PRODUCTS["topo50"].style_dir / "mapping.csv")
    original = stylegen.typ_rules(rules)
    for forest in (False, True):
        refined = list(spike["refine"](rules, forest))
        added = [r for key, r in stylegen.typ_rules(refined).items() if key not in original]
        assert [r.width for r in added if r.kind == "line"] == ["4", "3", "2"]
        assert sum(r.kind == "polygon" for r in added) == int(forest)
        assert all(r.resolution == "16-16" and not r.options and not r.name for r in added)
        assert [r for r in refined if r.layer == "textpunkt"] == [
            r for r in spike["adjust"](rules, "roads") if r.layer == "textpunkt"
        ]


def test_green_style_matches_the_montana_prototype():
    product = PRODUCTS["topo50"]
    rules = stylegen.load(product.style_dir / "mapping.csv")
    # Since the trial the overview is also drawn at resolution 14.
    prototype = [stylegen._widen(r) for r in spike["refine"](rules, True)]
    generated = stylegen.generated_files(
        product.style_dir, product.family_id, product.levels, overview_resolutions=(18,), green=True
    )
    for kind in ("point", "line", "polygon"):
        expected = (
            stylegen._replace_polygon_levels(prototype, (18,)) if kind == "polygon" else prototype
        )
        assert generated[kind + "s"] == stylegen.render_rules(expected, kind)
    assert generated["typ/topo50.txt"] == stylegen.render_typ(prototype, product.family_id)
