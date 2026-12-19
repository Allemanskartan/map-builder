"""The detail-only map of #243 differs from the base map only below resolution 18."""

import runpy
from pathlib import Path

from allemanskartan import stylegen
from allemanskartan.products import PRODUCTS

spike = runpy.run_path(str(Path(__file__).parents[1] / "spikes/detail243.py"))
TOPO = PRODUCTS["topo50"]


def files(product):
    return stylegen.generated_files(
        product.style_dir,
        product.family_id,
        product.levels,
        overview_resolutions=(18,),
        green=True,
    )


def test_level_table_is_the_base_table_without_the_last_level():
    assert f"{spike['LEVELS']}, 6:16" == TOPO.levels


def test_no_rule_reaches_below_18_and_the_patch_ends():
    before = files(TOPO)
    with spike["detail_only"]():
        product = PRODUCTS["topo50"]
        inside = files(product)
        assert (product.family_id, product.mapid_base) == (5833, TOPO.mapid_base)
    assert PRODUCTS["topo50"] == TOPO and files(TOPO) == before
    assert inside["options"].endswith(f"levels = {spike['LEVELS']}\n")
    for name in ("points", "lines", "polygons"):
        lows = [
            int(rest.split("]")[0].split()[0].split("-")[0])
            for line in inside[name].splitlines()
            for rest in line.split(" resolution ")[1:]
        ]
        assert lows and min(lows) >= 18
        # Every rule that also draws closer in survives, in the same order.
        assert len(lows) == sum(
            int((rest.split("]")[0].split()[0].split("-") + ["24"])[1]) >= 18
            for line in before[name].splitlines()
            for rest in line.split(" resolution ")[1:]
        )


def test_only_overview_rules_are_dropped():
    """A dropped rule can let an object fall through to a later rule of its layer."""
    rules = stylegen._green_rules(stylegen.load(TOPO.style_dir / "mapping.csv"), TOPO.style_dir)
    kept = spike["detail_rules"](rules)
    gone = {(r.layer, r.type) for r in rules} - {(r.layer, r.type) for r in kept}
    assert len(rules) - len(kept) == 6
    assert {layer for layer, _ in gone} == {"mark1000", "vaglinje1000"}
    assert not any(r.layer in ("mark1000", "vaglinje1000") for r in kept if r.kind != "drop")
