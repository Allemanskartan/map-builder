"""The Planetiler schema for vector.pmtiles is generated from mapping.csv (ADR-0012)."""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from allemanskartan import stylegen, webgen

ROOT = Path(__file__).resolve().parents[2]
TOPO50 = ROOT / "styles" / "topo50"
LAYERS = {"water", "landcover", "roads", "paths", "places", "contours", "buildings", "boundaries"}


def rule(**kw) -> stylegen.Rule:
    base = dict(
        kind="polygon",
        layer="mark",
        t="2632",
        condition="",
        type="0x3c",
        resolution="18",
        name="",
        description="Sjö",
        colour="#CBEAFF",
        colour2="",
        width="",
        pattern="solid",
        order="3",
        options="",
        web="water",
    )
    return stylegen.Rule(**{**base, **kw})


def test_schema_is_up_to_date():
    text = (TOPO50 / webgen.SCHEMA_FILE).read_text(encoding="utf-8")
    expected = webgen.render_schema(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    assert text == expected, (
        "styles/topo50/planetiler.yml is stale – run `allemanskartan style generate`"
    )


def test_schema_layers_are_the_decided_set():
    data = webgen.schema(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    ids = [layer["id"] for layer in data["layers"]]
    assert set(ids) <= LAYERS
    assert {"water", "landcover", "roads", "places"} <= set(ids)
    assert "Lantmäteriet" in data["attribution"] and "NVDB" in data["attribution"]


def test_zoom_follows_resolution_or_web_value():
    top = webgen.MAX_ZOOM
    assert webgen.zooms(rule(resolution="18")) == ("water", 10, top)
    assert webgen.zooms(rule(resolution="18-22")) == ("water", 10, top)
    assert webgen.zooms(rule(resolution="24")) == ("water", top, top)
    assert webgen.zooms(rule(web="water:6")) == ("water", 6, top)
    assert webgen.zooms(rule(web="water:7-9")) == ("water", 7, 9)
    for bad in ("Water", "water:15", "water:9-7", "water:3-", "water:x"):
        with pytest.raises(ValueError):
            webgen.zooms(rule(web=bad))


def test_zoom_range_sets_max_zoom():
    features = webgen.schema([rule(web="water:0-6"), rule(t="2633", web="water:10")], "t")
    first, second = features["layers"][0]["features"]
    assert (first["min_zoom"], first["max_zoom"]) == (0, 6)
    assert second["min_zoom"] == 10 and "max_zoom" not in second


def test_overview_sources_take_turns_by_zoom():
    """Topografi 250, 100 and 50 draw the same type in zoom ranges that do not overlap."""
    rules = stylegen.load(TOPO50 / "mapping.csv")
    ranges: dict[tuple[str, str], list] = {}
    for r in rules:
        if r.web and r.layer.rstrip("0125") in ("mark", "sankmark"):
            _, lo, hi = webgen.zooms(r)
            ranges.setdefault((r.layer.rstrip("0125"), r.type), []).append((lo, hi, r.layer))
    lake = sorted(ranges[("mark", "0x3c")])
    assert [x[2] for x in lake][:2] == ["mark250", "mark100"]
    for spans in ranges.values():
        by_source: dict[str, tuple[int, int]] = {}
        for lo, hi, layer in spans:
            a, b = by_source.get(layer, (lo, hi))
            by_source[layer] = (min(a, lo), max(b, hi))
        merged = sorted(by_source.values())
        assert all(prev[1] < nxt[0] for prev, nxt in itertools.pairwise(merged)), spans


def test_untranslatable_earlier_rule_is_not_excluded():
    rules = [
        rule(layer="sankmark", condition="area_size()>=4000", web=""),
        rule(layer="sankmark", web="landcover"),
    ]
    feature = webgen.schema(rules, "t")["layers"][0]["features"][0]
    assert "exclude_when" not in feature


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ref=*", {"ref": "__any__"}),
        ("lm:ov!=*", {"lm:ov": ""}),
        ("lm:ov=detail", {"lm:ov": "detail"}),
        ("lm:textdelnr!=2", {"__not__": {"lm:textdelnr": "2"}}),
        ("lm:textkategori='Skyddad natur'", {"lm:textkategori": "Skyddad natur"}),
        (
            "lm:net=bil & lm:ramp=yes",
            {"__all__": [{"lm:net": "bil"}, {"lm:ramp": "yes"}]},
        ),
        (
            "a=1 & (b=2 | c=3)",
            {"__all__": [{"a": "1"}, {"__any__": [{"b": "2"}, {"c": "3"}]}]},
        ),
        (
            "lm:klass<=1",
            {"__all__": [{"lm:klass": "__any__"}, '${ double(feature.tags["lm:klass"]) <= 1.0 }']},
        ),
    ],
)
def test_condition(text, expected):
    assert webgen.condition(text) == expected


def test_every_mapping_condition_translates():
    for style in ("topo50", "skoter", "skoter-osm"):
        for r in stylegen.load(ROOT / "styles" / style / "mapping.csv"):
            if r.condition and "area_size" not in r.condition:
                webgen.condition(r.condition)


@pytest.mark.parametrize("text", ["a=1 & (b=2", "a=1 )", "area_size()>=4000"])
def test_bad_condition(text):
    with pytest.raises(ValueError):
        webgen.condition(text)


def test_first_match_wins_like_mkgmap():
    rules = [
        rule(condition="lm:ov=detail", options="continue", web=""),
        rule(condition="ref=*", web="water"),
        rule(condition="", web="water"),
        rule(t="2633", web="water"),
    ]
    features = webgen.schema(rules, "t")["layers"][0]["features"]
    assert "exclude_when" not in features[0]  # a `continue` rule takes nothing
    assert features[1]["exclude_when"] == webgen.match(rules[1])
    assert "exclude_when" not in features[2]  # other object type


def test_rows_without_web_value_are_not_tiled():
    rules = [rule(web=""), rule(t="2633")]
    data = webgen.schema(rules, "t")
    assert len(data["layers"][0]["features"]) == 1


def test_build_schema_adds_one_osm_source(tmp_path):
    osm = tmp_path / "merged.osm.pbf"
    out = webgen.build_schema(TOPO50, osm, tmp_path / "schema.yml")
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["sources"] == {"lm": {"type": "osm", "local_path": str(osm.resolve())}}


def _style():
    return webgen.style(stylegen.load(TOPO50 / "mapping.csv"), "topo50")


def test_style_is_up_to_date():
    text = (TOPO50 / webgen.STYLE_FILE).read_text(encoding="utf-8")
    expected = webgen.render_style(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    assert text == expected, (
        "styles/topo50/maplibre.json is stale – run `allemanskartan style generate`"
    )


def test_style_matches_the_schema():
    """Every style layer reads a tile layer and a Garmin type that the schema writes."""
    data = webgen.schema(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    written = {
        (layer["id"], attr["value"])
        for layer in data["layers"]
        for feature in layer["features"]
        for attr in feature["attributes"]
        if attr["key"] == "type"
    }
    style = _style()
    assert style["version"] == 8
    ids = [layer["id"] for layer in style["layers"]]
    assert len(ids) == len(set(ids))
    for layer in style["layers"]:
        if layer["type"] == "background":
            continue
        assert layer["source"] == webgen.SOURCE
        type_filter = [f for f in layer.get("filter", [])[1:] if f[1] == ["get", "type"]]
        for f in type_filter:
            assert (layer["source-layer"], f[2]) in written, layer["id"]


def test_style_uses_the_device_colours():
    rules = stylegen.load(TOPO50 / "mapping.csv")
    look = stylegen.typ_rules(rules)
    layers = {layer["id"]: layer for layer in _style()["layers"]}
    assert layers["water-0x3c"]["paint"]["fill-color"] == look[("polygon", "0x3c")].colour
    assert layers["roads-0x01"]["paint"]["line-color"] == look[("line", "0x01")].colour
    assert layers["roads-0x01-casing"]["paint"]["line-color"] == look[("line", "0x01")].colour2


def test_style_draw_order():
    ids = [layer["id"] for layer in _style()["layers"]]
    # Land cover below water, casings below every road, main roads on top, labels last.
    assert ids.index("landcover-0x50") < ids.index("water-0x3c")
    assert max(i for i, x in enumerate(ids) if x.endswith("-casing")) < ids.index("roads-0x06")
    assert ids.index("roads-0x06") < ids.index("roads-0x01")
    assert ids.index("roads-0x01") < ids.index("roads-label") < ids.index("places-0x0400")


def test_style_source_and_attribution():
    source = _style()["sources"][webgen.SOURCE]
    assert source["url"] == "pmtiles://vector.pmtiles"
    assert "Lantmäteriet" in source["attribution"] and "NVDB" in source["attribution"]


def test_names_follow_textlage():
    """Swedish and Sami names of a place stand above and below the point, not on each other."""
    data = webgen.schema(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    places = next(layer for layer in data["layers"] if layer["id"] == "places")
    for feature in places["features"]:
        attrs = {a["key"]: a for a in feature["attributes"]}
        assert attrs["pos"] == {"key": "pos", "tag_value": "lm:textlage", "type": "integer"}

    layers = [layer for layer in _style()["layers"] if layer.get("source-layer") == "places"]
    assert layers
    for layer in layers:
        low, zoom, full = layer["layout"]["text-anchor"][2:]
        assert zoom == webgen.ANCHOR_ZOOM
        assert low[2:] == [[1, 2, 3], "bottom", [7, 8, 9], "top", "center"]
        by_pos = dict(zip(full[2:-1:2], full[3:-1:2], strict=True))
        assert (by_pos[1], by_pos[7], by_pos[9]) == ("bottom-left", "top-left", "top-right")
        assert full[-1] == "center"  # 5, and tiles without `pos`


def test_protected_areas_are_outlines():
    layers = {layer["id"]: layer for layer in _style()["layers"]}
    park = layers["boundaries-0x16-outline"]
    assert park["type"] == "line" and park["source-layer"] == "boundaries"
    assert "boundaries-0x16" not in layers
    ids = list(layers)
    assert ids.index("boundaries-0x1e") < ids.index("paths-0x16") < ids.index("roads-0x06")


def test_line_width_grows_past_max_zoom():
    width = webgen._width("4", 8)
    stops = dict(zip(width[3::2], width[4::2], strict=True))
    assert stops[8] < stops[14] < stops[18]
    casing = dict(zip(*[iter(webgen._width("4", 8, casing=True)[3:])] * 2, strict=True))
    assert all(casing[z] > stops[z] for z in stops)


def test_overview_polygons_are_simplified_more():
    data = webgen.schema(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    for layer in data["layers"]:
        for feature in layer["features"]:
            if feature["geometry"] == "line":
                continue
            overview = "max_zoom" in feature and feature["geometry"] == "polygon"
            assert ("min_size" in feature) == overview
            assert ("tolerance" in feature) == overview


def test_short_line_segments_are_kept_and_joined():
    """Planetiler drops lines under 1 px by default, which left gaps in the main roads."""
    data = webgen.schema(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    for layer in data["layers"]:
        lines = [f for f in layer["features"] if f["geometry"] == "line"]
        assert all(f["min_size"] == 0 for f in lines)
        assert ("tile_post_process" in layer) == bool(lines), layer["id"]
        if lines:
            assert layer["tile_post_process"]["merge_line_strings"]["min_length"] == 0


def test_patterned_areas_are_translucent():
    layers = {layer["id"]: layer for layer in _style()["layers"]}
    assert layers["landcover-0x51"]["paint"]["fill-opacity"] < 1  # wetland, striped
    assert "fill-opacity" not in layers["landcover-0x50"]["paint"]  # forest, solid
