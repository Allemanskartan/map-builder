"""The Planetiler schema for vector.pmtiles is generated from mapping.csv (ADR-0012)."""

from __future__ import annotations

import itertools
import json
import re
import struct
import zlib
from dataclasses import replace
from pathlib import Path

import numpy as np
import osmium
import pytest

from allemanskartan import convert, stylegen, webgen, websymbols

ROOT = Path(__file__).resolve().parents[2]
TOPO50 = ROOT / "styles" / "topo50"
LAYERS = {
    "water",
    "landcover",
    "roads",
    "paths",
    "places",
    "contours",
    "buildings",
    "boundaries",
    "structures",
    "line_names",
} | {"symbols"}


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
    """Topografi 1M, 100 and 50 draw the same type in zoom ranges that do not overlap."""
    rules = stylegen.load(TOPO50 / "mapping.csv")
    ranges: dict[tuple[str, str], list] = {}
    for r in rules:
        if r.web and r.layer.rstrip("0125") in ("mark", "sankmark"):
            _, lo, hi = webgen.zooms(r)
            ranges.setdefault((r.layer.rstrip("0125"), r.type), []).append((lo, hi, r.layer))
    lake = sorted(ranges[("mark", "0x3c")])
    assert [x[2] for x in lake][:2] == ["mark1000", "mark100"]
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


def _looks():
    return webgen.load_look(TOPO50 / webgen.LOOK_FILE)


def _style():
    return webgen.style(stylegen.load(TOPO50 / "mapping.csv"), _looks(), "topo50")


def _layer(id_: str) -> dict:
    return next(layer for layer in _style()["layers"] if layer["id"] == id_)


def test_style_is_up_to_date():
    text = (TOPO50 / webgen.STYLE_FILE).read_text(encoding="utf-8")
    expected = webgen.render_style(stylegen.load(TOPO50 / "mapping.csv"), _looks(), "topo50")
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
        type_filter = [
            f
            for f in layer.get("filter", [])[1:]
            if isinstance(f, list) and len(f) == 3 and f[1] == ["get", "type"]
        ]
        for f in type_filter:
            assert (layer["source-layer"], f[2]) in written, layer["id"]


def test_look_does_not_come_from_the_garmin_style():
    """Both maps imitate Karta 1:50 000; changing the device's look must not change the web."""
    rules = stylegen.load(TOPO50 / "mapping.csv")
    other = [replace(r, colour="#123456", colour2="", width="9", pattern="dots") for r in rules]
    assert webgen.style(other, _looks(), "topo50") == _style()


def test_look_is_the_raster_maps():
    assert _layer("landcover-0x10f01")["paint"]["fill-color"] == "#E3F7C7"  # Lövskog
    # Wetland is a light colour at the low zooms, and the raster's lines from zoom 9.
    low, marsh = _layer("landcover-0x51"), _layer("landcover-0x51-2")
    assert "fill-color" in low["paint"] and low["maxzoom"] == marsh["minzoom"] == 9
    assert marsh["paint"]["fill-pattern"] == "marsh" and "maxzoom" not in marsh
    path = _layer("paths-0x16")  # Gångstig: grey dots
    assert path["paint"]["line-color"] == "#666666"
    assert path["paint"]["line-dasharray"][0] == 0 and path["layout"]["line-cap"] == "round"
    # Huvudgata and Landsväg liten share a Garmin type but not a look.
    main_street, road = _layer("roads-0x04-1809"), _layer("roads-0x04-1805")
    assert main_street["paint"]["line-color"] != road["paint"]["line-color"]
    assert main_street["filter"][-1] == ["==", ["get", "t"], "1809"]


def test_every_type_in_the_tiles_has_a_look():
    rules, looks = stylegen.load(TOPO50 / "mapping.csv"), _looks()
    without = [x for x in looks if x.type != "0x16"]  # Gångstig, Nationalpark
    with pytest.raises(ValueError, match="no look"):
        webgen.style(rules, without, "topo50")
    unknown = [*looks, replace(looks[0], type="0x77")]
    with pytest.raises(ValueError, match="not in the tiles"):
        webgen.style(rules, unknown, "topo50")


def test_object_types_in_web_csv_exist():
    """A wrong `t` would silently draw nothing."""
    rules = stylegen.load(TOPO50 / "mapping.csv")
    for look in _looks():
        kind = {"icon": "point", "line": "line"}.get(look.kind, "polygon")
        rows = [r for r in rules if webgen._web_kind(r) == (kind, look.type)]
        if any(r.layer in webgen.T_TAGS for r in rows):
            continue
        types = {r.t for r in rows}
        for key, _, values in webgen._tests(look.t):
            if key == "t":
                assert "" in types or set(values) <= types, look
            else:  # the attribute must be in the tiles
                assert types <= set(webgen.TRAILS), look


@pytest.mark.parametrize(
    "row",
    [
        "dot,0x01,,,#000000,,1,,,,,,50k",  # unknown kind
        "line,0x01,,,#000000,,,,,,,,50k",  # no width
        "fill,0x01,,,#000000,,1,,,,,,50k",  # a fill with a width
        "fill,0x01,,,,,,,,,,,50k",  # neither colour nor pattern
        "fill,0x01,,,,,,,,,,tartan,50k",  # unknown pattern
        "fill,0x01,,,#000000,,,,,,,,guess",  # unknown source
        "line,0x01,colour=Ja,,#000000,,1,,,,,,50k",  # not an attribute of the tiles
        "line,0x01,side=Ja&,,#000000,,1,,,,,,50k",  # half a test
        "icon,0x01,1|2,,,,,,,,,lighthouse,50k",  # an icon has one value
    ],
)
def test_bad_look_row(tmp_path, row):
    header = "kind,type,t,name,colour,opacity,width,dash,offset,gap,cap,pattern,source"
    path = tmp_path / "web.csv"
    path.write_text(f"{header}\n{row}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        webgen.load_look(path)


def test_sprites_are_up_to_date():
    """Compared by pixels: zlib versions compress the same image to different bytes, and a sample
    on the edge of a shape may fall on either side on another machine."""
    for ratio, suffix in ((1, ""), (2, "@2x")):
        sheet, index = websymbols.sprite_sheet(ratio)
        height, width = sheet.shape[:2]
        meta = json.loads((TOPO50 / f"sprite{suffix}.json").read_text(encoding="utf-8"))
        assert meta == index
        data = (TOPO50 / f"sprite{suffix}.png").read_bytes()
        assert struct.unpack(">2I", data[16:24]) == (width, height)
        size = struct.unpack(">I", data[33:37])[0]
        rows = np.frombuffer(zlib.decompress(data[41 : 41 + size]), np.uint8)
        stored = rows.reshape(height, width * 4 + 1)[:, 1:].reshape(height, width, 4)
        assert np.abs(stored.astype(int) - sheet).mean() < 0.05


def test_every_image_is_used_and_exists():
    looks = _looks()
    icons = {x.pattern for x in looks if x.kind in ("along", "icon")}
    assert icons | {"shield", "shield-e"} == set(websymbols.SYMBOLS)
    assert {x.pattern for x in looks if x.kind == "fill" and x.pattern} == set(websymbols.PATTERNS)


def test_symbols_are_centred_on_the_point():
    """MapLibre puts the middle of the image on the point and turns it around that."""
    for name in websymbols.SYMBOLS:
        height, width = websymbols.symbol(name, 1).shape[:2]
        assert height == width or name.startswith("shield")
        assert height % 2 == 0
    house = websymbols.symbol("house", 2)
    assert (house == house[::-1, ::-1]).all()


def _evaluate(match: list, **properties):
    """A `match` on `type` and `t`, as MapLibre evaluates it."""
    while isinstance(match, list) and match[0] == "match":
        value = properties.get(match[1][1])
        cases = dict(zip(match[2:-1:2], match[3:-1:2], strict=True))
        match = cases.get(value, match[-1])
    return match


def test_symbol_layer_picks_the_image():
    layout = _layer("symbols-icon")["layout"]
    image = layout["icon-image"]
    assert _evaluate(image, type="0x6404", t="1042") == "church"
    assert _evaluate(image, type="0x11518", t="Badplats") == "bathing"
    assert _evaluate(image, type="0x11518", t="Travbana") == ""  # not drawn in the raster map
    assert _evaluate(image, type="0x1170d", t="2511") == "ancient-monument"
    order = layout["symbol-sort-key"]
    assert _evaluate(order, type="0x11507") > _evaluate(
        order, type="0x1151c"
    )  # hut over turning place
    houses = _layer("buildings-icon")["layout"]["icon-image"]
    assert _evaluate(houses, type="0x6402", t="2045") == "house"


def test_road_numbers():
    green, blue = _layer("roads-shield-e"), _layer("roads-shield")
    assert green["layout"]["icon-image"] == "shield-e"
    condition, main = blue["filter"][-1][1:]
    assert condition == ["!", green["filter"][-1]]
    assert [">=", ["zoom"], 11] in main  # minor county roads later
    assert green["minzoom"] < blue["minzoom"]
    data = webgen.schema(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    roads = next(layer for layer in data["layers"] if layer["id"] == "roads")
    attrs = {a["key"]: a for a in roads["features"][0]["attributes"]}
    assert "min_zoom" not in attrs["ref"]
    assert attrs["name"]["min_zoom"] == _layer("roads-label")["minzoom"]


def test_glacier_contours_are_told_apart():
    assert _layer("contours-0x22-Ja")["paint"] != _layer("contours-0x22-Nej")["paint"]


def test_contours():
    rules = stylegen.load(TOPO50 / "mapping.csv")
    data = webgen.schema(rules, "topo50")
    contours = next(layer for layer in data["layers"] if layer["id"] == "contours")
    by_type = {}
    for f in contours["features"]:
        source = next(x["lm:l"] for x in _flat([f["include_when"]]) if "lm:l" in x)
        by_type[source, f["attributes"][0]["value"]] = f
    for source in ("hojdlinje", "hojdlinje250"):  # index contours are not also drawn as ordinary
        assert {"lm:stodkurva": "Ja"} in by_type[source, "0x22"]["include_when"]["__all__"]
        assert "lm:stodkurva" in json.dumps(by_type[source, "0x20"]["exclude_when"])
    # Topografi 250 has every 100 m from zoom 9 and every 25 m from zoom 10, Topografi 50 the rest.
    assert by_type["hojdlinje250", "0x22"]["min_zoom"] == 9
    assert by_type["hojdlinje250", "0x20"]["min_zoom"] == 10
    for type_ in ("0x20", "0x22"):
        last = by_type["hojdlinje250", type_]["max_zoom"]
        assert by_type["hojdlinje", type_]["min_zoom"] == last + 1


def test_contour_labels_are_lantmateriets_own_points():
    """`hojdkurvstext` is not on the device (`drop`), but the web draws it."""
    rules = stylegen.load(TOPO50 / "mapping.csv")
    row = next(r for r in rules if r.layer == webgen.CONTOUR_LABELS)
    assert row.kind == "drop" and row.web
    data = webgen.schema(rules, "topo50")
    contours = next(layer for layer in data["layers"] if layer["id"] == "contours")
    label = next(f for f in contours["features"] if f["geometry"] == "point")
    assert {a["key"]: a.get("tag_value") for a in label["attributes"]} == {
        "type": None,
        "ele": "lm:karttext",
        "rot": "lm:textriktning",
    }
    layer = _layer("contours-label")
    # 90° is an upright figure on an east-west contour.
    assert layer["layout"]["text-rotate"] == ["-", 90, ["coalesce", ["get", "rot"], 90]]
    assert "contours-hojdkurvstext" not in {x["id"] for x in _style()["layers"]}


def test_drop_rows_without_a_web_value_are_nowhere():
    data = webgen.schema([rule(kind="drop", type="", web=""), rule()], "t")
    assert len(data["layers"][0]["features"]) == 1


def test_names_are_coloured_by_category():
    paint = _layer("places-0x2800")["paint"]["text-color"]
    by_class = dict(zip(paint[2:-1:2], paint[3:-1:2], strict=True))
    assert by_class["Hydrografi"] == "#0080E6" and by_class["Bebyggelse"] == "#000000"
    font = _layer("places-0x2800")["layout"]["text-font"]
    assert font[-1] == ["literal", webgen.FONT_ITALIC]


def test_style_draw_order():
    ids = [layer["id"] for layer in _style()["layers"]]
    # Land cover below water, road bands below every centre line, main roads on top, labels last.
    assert ids.index("landcover-0x50") < ids.index("water-0x3c")
    assert ids.index("roads-0x06-1811") < ids.index("roads-0x04-1809") < ids.index("roads-0x01")
    assert ids.index("roads-0x01") < ids.index("roads-0x03-1804-2")
    # MapLibre places the labels of the last layers first: big towns win over everything.
    labels = ["roads-0x01", "contours-label", "roads-label", "symbols-height", "places-0x2800"]
    labels += ["places-0x0c00", "roads-shield", "roads-shield-e", "places-0x0a00"]
    labels += ["places-0x0800", "places-0x0400"]
    assert sorted(labels, key=ids.index) == labels
    assert ids[-1] == "places-0x0400"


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
    edge, band = layers["boundaries-0x16-outline"], layers["boundaries-0x16-outline-2"]
    assert edge["type"] == "line" and edge["source-layer"] == "boundaries"
    assert "line-offset" not in edge["paint"]
    assert band["paint"]["line-offset"][-1] < 0  # the pale band is outside the edge
    assert "boundaries-0x16" not in layers
    ids = list(layers)
    assert ids.index("boundaries-0x1e") < ids.index("paths-0x16") < ids.index("roads-0x05")


def test_animal_and_culture_reserves_have_a_thin_edge():
    layers = {layer["id"]: layer for layer in _style()["layers"]}
    thin = layers["boundaries-0x10f15-5606-5607-outline"]
    assert thin["filter"][-1] == ["in", ["get", "t"], ["literal", ["5606", "5607"]]]
    assert thin["paint"]["line-color"] == "#323232" and "line-dasharray" in thin["paint"]
    green = layers["boundaries-0x10f15-5604-5605-5608-outline"]
    assert green["paint"]["line-color"] == "#56CB2C"


def _drawn(type_: str, **attributes) -> list[tuple[str, float, bool]]:
    """(colour, offset at z13, dashed) of the strokes the style draws on a trail."""

    def holds(test: list) -> bool:
        if test[0] == "!":
            return not holds(test[1])
        value = attributes.get(test[1][1])
        return value in test[2][1] if test[0] == "in" else value == test[2]

    out = []
    for layer in _style()["layers"]:
        f = layer.get("filter", [])
        if layer.get("source-layer") != "paths" or f[2][2] != type_ or not all(map(holds, f[3:])):
            continue
        paint = layer["paint"]
        offset = paint.get("line-offset")
        shift = offset[offset.index(13) + 1] if offset else 0
        out.append((paint["line-color"], shift, "line-dasharray" in paint))
    return out


def test_snowmobile_routes_lie_beside_the_winter_trail():
    orange, magenta = "#FF9600", "#C44982"
    no = {"side": "Nej", "rusk": "Nej"}
    assert _drawn("0x10e05", skoter="Ja", **no) == [(orange, -5.3, True), (magenta, 0, True)]
    assert _drawn("0x10e05", skoter="Påbjuden", **no) == [(orange, -5.3, False), (magenta, 0, True)]
    assert _drawn("0x10e05", skoter="Nej", **no) == [(magenta, 0, True)]
    assert _drawn("0x10", skoter="Ja", **no) == [(orange, -5.3, True), (magenta, 0, False)]
    # Beside a road, both make room for it.
    assert _drawn("0x10e05", skoter="Ja", side="Ja") == [
        (orange, -8.7, True),
        (magenta, -5.3, True),
    ]
    assert _drawn("0x10e05", skoter="Nej", side="Ja") == [(magenta, 0, True)]
    assert _drawn("0x10", skoter="Nej", side="Ja") == [(magenta, -5.3, False)]
    # Data without the attributes still has the trails.
    assert _drawn("0x10e05") == [(magenta, 0, True)] and len(_drawn("0x0f")) == 2


def test_trails_over_lakes_have_shorter_dashes():
    ids = {layer["id"]: layer["paint"] for layer in _style()["layers"] if "paint" in layer}
    lake, land = ids["paths-0x10e05-rusk-Ja"], ids["paths-0x10e05-rusk-not-Ja-side-not-Ja"]
    assert lake["line-dasharray"][0] < land["line-dasharray"][0] / 2
    assert len(_drawn("0x10e05", rusk="Ja", side="Nej", skoter="Ingen information")) == 1


def test_restriction_areas_are_polygons_on_the_web():
    """The band lies on one side of the edge, which a line does not know; the device has lines."""
    layers = {layer["id"]: layer for layer in _style()["layers"]}
    all_year = layers["boundaries-0x10d04-5602-outline"]
    part_of_year = layers["boundaries-0x10d04-5611-outline"]
    assert all_year["filter"][1] == ["==", ["geometry-type"], "Polygon"]
    assert all_year["paint"]["line-offset"][-1] > 0 > part_of_year["paint"]["line-offset"][-1]
    rule = next(r for r in stylegen.load(TOPO50 / "mapping.csv") if r.layer == "restriktionsomrade")
    assert rule.kind == "line" and webgen._web_kind(rule) == ("polygon", "0x10d04")


def test_patterns_continue_in_the_next_tile():
    """A triangle over the right or bottom edge goes on at the left or top."""
    tile = websymbols.pattern("boulders", 1)
    assert tile.shape == (36, 36, 4)
    assert tile[:, 0, 3].any() and tile[:, -1, 3].any() and tile[0, :, 3].any()


def test_symbols_have_the_rasters_size_at_zoom_13():
    """1 raster pixel is 1 CSS px at about z12.7, and 1:10 000 looks the same at z15."""
    width = webgen._scaled(4)
    stops = dict(zip(width[3::2], width[4::2], strict=True))
    assert stops[13] == 4
    assert stops[8] < stops[13] < stops[18]
    assert stops[15] < 1.25 * stops[13]


def _stops(expression: list) -> dict:
    return dict(zip(expression[3::2], expression[4::2], strict=True))


def test_road_bands_grow_to_their_width_in_1_to_10_000():
    """1:50 000 up to z14, the 1:10 000 width at z15.25, then √2 per zoom (#155)."""
    width = _stops(webgen._road_width(1.6, 10))
    plain = _stops(webgen._scaled(1.6, webgen.MIN_WIDTH))
    assert all(width[z] == plain[z] for z in plain if z <= webgen.ROAD_FROM)
    assert width[webgen.ROAD_ZOOM] == 10
    assert width[17] == pytest.approx(10 * 2 ** ((17 - webgen.ROAD_ZOOM) / 2), abs=0.01)


def test_no_road_is_narrower_than_a_narrower_one_in_1_to_50_000():
    """Karta 1:10 000 draws streets wider than main roads; the legend's order holds here."""
    roads = [x for x in webgen._keep_road_order(_looks()) if x.width10k and x.name]
    assert len(roads) >= 11
    by_width = sorted(roads, key=lambda x: float(x.width))
    widths = [float(x.width10k) for x in by_width]
    assert widths == sorted(widths)
    measured = {x.name: x.width10k for x in _looks() if x.width10k and x.name}
    assert measured["Huvudgata"] == "9" and measured["Lokalgata liten"] == "10"
    huvudgata = _layer("roads-0x04-1809")["paint"]["line-width"]
    assert _stops(huvudgata)[webgen.ROAD_ZOOM] == 10


def test_road_colours_and_centre_lines_keep_the_1_to_50_000_look():
    """Only the bands with a width10k change; the legend is drawn at z14 and stays the same."""
    for look in _looks():
        if look.width10k:
            assert look.kind == "line" and not (look.dash or look.offset or look.gap)
    centre = _layer("roads-0x01-3")["paint"]["line-width"]
    assert centre == webgen._scaled(1.2, webgen.MIN_WIDTH)


def test_trails_beside_a_road_move_out_as_it_grows():
    """The distance between a trail beside a road and the road's edge is that of 1:50 000."""
    look = next(x for x in _looks() if x.type == "0x0f" and x.t == "side=Ja")
    offset = _stops(_layer("paths-0x0f-side-Ja")["paint"]["line-offset"])
    plain = _stops(webgen._scaled(float(look.offset), scales=webgen.THIN_SCALE))
    assert all(offset[z] == plain[z] for z in plain if z <= webgen.ROAD_FROM)
    road = webgen._road_width(*(float(v) for v in webgen.SIDE_ROAD))
    road_plain = webgen._scaled(float(webgen.SIDE_ROAD[0]))
    for zoom in (16, 17):
        gained = (webgen._at(road, zoom) - webgen._at(road_plain, zoom)) / 2
        own = webgen._at(webgen._scaled(float(look.offset), scales=webgen.THIN_SCALE), zoom)
        assert offset[zoom] == pytest.approx(own - gained, abs=0.01)


def test_width10k_is_only_for_solid_lines(tmp_path):
    header = (
        "kind,type,t,name,colour,opacity,width,dash,offset,gap,cap,pattern,source,zoom,width10k"
    )
    path = tmp_path / "web.csv"
    path.write_text(f"{header}\nline,0x0f,,Led,#C44982,,3,,-5,,,,50k,,10\n", encoding="utf-8")
    with pytest.raises(ValueError, match="width10k"):
        webgen.load_look(path)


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
        joined = bool(lines) and layer["id"] != webgen.LINE_NAMES
        assert ("tile_post_process" in layer) == joined, layer["id"]
        if joined:
            assert layer["tile_post_process"]["merge_line_strings"]["min_length"] == 0


def test_names_along_lines_are_whole_and_drawn_once():
    """Joining would merge the lines of two names, and a clipped line has another middle."""
    data = webgen.schema(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    tiles = next(x for x in data["layers"] if x["id"] == webgen.LINE_NAMES)
    assert tiles["buffer"] == webgen.LINE_NAME_BUFFER
    (feature,) = tiles["features"]
    assert {"key": "name", "tag_value": "lm:karttext"} in feature["attributes"]
    layer = {x["id"]: x for x in _style()["layers"]}["line-names"]
    assert layer["layout"]["symbol-placement"] == "line-center"


def test_tilted_names_follow_textriktning():
    """`textriktning` 335 reads down to the right (Simaskalbäcken), so MapLibre turns by 25."""
    layers = {x["id"]: x for x in _style()["layers"]}
    tilted, upright = layers["places-0x2800-tilted"], layers["places-0x2800"]
    assert tilted["layout"]["text-rotate"] == ["-", 0, ["get", "rot"]]
    assert tilted["layout"]["text-rotation-alignment"] == "map"
    assert "text-rotate" not in upright["layout"]
    # Every name is in exactly one of the two layers.
    assert upright["filter"][-1] == ["!", tilted["filter"][-1]]


def test_power_lines_lie_over_the_roads():
    ids = list({x["id"]: x for x in _style()["layers"]})
    assert ids.index("structures-0x29") > ids.index("roads-0x14")
    dots = {x["id"]: x for x in _style()["layers"]}["structures-0x29-2"]
    assert dots["layout"]["symbol-placement"] == "line"
    assert dots["layout"]["icon-image"] == "pylon-largest"


def test_names_below_zoom_11_come_from_topografi_250():
    data = webgen.schema(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    features = next(x for x in data["layers"] if x["id"] == "places")["features"]
    zoom = {}
    for f in features:
        terms = f["include_when"]["__all__"]
        if terms[0] == {"lm:l": "textpunkt1000"}:  # names of waters and land
            continue
        if terms[0] == {"lm:l": "textpunkt"}:
            assert f["min_zoom"] >= 10 and "max_zoom" not in f
            continue
        category = next(x["lm:textkategori"] for x in _flat(terms) if "lm:textkategori" in x)
        size = re.search(r"textstorleksklass\D+(\d)", json.dumps(terms))[1]
        assert f["max_zoom"] == (9 if category == "Tätort" else 10)
        zoom[category, size] = f["min_zoom"]
    # The biggest come first.
    towns = {"9": 4, "8": 5, "7": 5, "6": 6, "4": 8, "2": 8}
    assert {s: z for (c, s), z in zoom.items() if c == "Tätort"} == towns
    assert {s: z for (c, s), z in zoom.items() if c == "Bebyggelse"} == {"3": 8, "2": 9}
    assert {s: z for (c, s), z in zoom.items() if c == "Terrängnamn"} == {"4": 8, "3": 9, "2": 10}


def test_topografi_1m_is_only_on_the_web_and_shares_the_looks():
    """Its rows are `drop` rows with a type, so the Garmin style never sees them."""
    rules = [r for r in stylegen.load(TOPO50 / "mapping.csv") if r.layer.endswith("1000")]
    assert {r.kind for r in rules} == {"drop"}
    data = webgen.schema(stylegen.load(TOPO50 / "mapping.csv"), "topo50")
    kinds = {}
    for layer in data["layers"]:
        for f in layer["features"]:
            source = next(x["lm:l"] for x in _flat([f["include_when"]]) if "lm:l" in x)
            if source.endswith("1000"):
                assert f["max_zoom"] == (10 if source == "hydrolinje1000" else 7)
                kinds.setdefault(source, set()).add((layer["id"], f["geometry"]))
    assert kinds["mark1000"] == {("water", "polygon"), ("landcover", "polygon")}
    assert kinds["vaglinje1000"] == {("roads", "line")}
    assert kinds["textpunkt1000"] == {("places", "point")}


def test_no_road_class_disappears_between_the_sources():
    rules = stylegen.load(TOPO50 / "mapping.csv")
    for low in (r for r in rules if r.layer == "vaglinje1000" and r.web):
        last = webgen.zooms(low)[2]
        high = [r for r in rules if r.layer == "vaglinje" and r.t == low.t and r.web]
        assert min(webgen.zooms(r)[1] for r in high) == last + 1, low.t


def _flat(terms):
    for x in terms:
        yield from _flat(x["__all__"]) if "__all__" in x else [x]


def _region_pbfs(folder: Path, y: float, nodes: int) -> list[Path]:
    """Two theme files as convert writes them: the second uses a node of the first (#113)."""
    folder.mkdir()
    box = (14.0, y, 15.0, y + 1)
    paths = [folder / "kommunikation.osm.pbf", folder / "nvdb_vagnat.osm.pbf"]
    a = convert.OsmSink(paths[0], convert.id_base("kommunikation"), box)
    a.way(np.array([[14 + i / 100, y] for i in range(nodes)]), {"lm:y": str(y)})
    shared = a.last_node
    a.polygon([np.array([[14, y], [15, y], [15, y + 1], [14, y]])] * 2, {"lm:y": str(y)})
    a.close()
    b = convert.OsmSink(paths[1], convert.id_base(convert.NVDB_THEME), box)
    b.way_of([*b.node_ids(np.array([[14.0, y]])), shared], {"lm:y": str(y)})
    b.close()
    return paths


def test_regions_keep_their_objects_when_merged(tmp_path):
    """Each region's conversion starts at the same ids; the web tiles need them all."""
    ys, sizes = (56.0, 60.0, 64.0), (5, 3, 9)
    regions = [_region_pbfs(tmp_path / str(y), y, n) for y, n in zip(ys, sizes, strict=True)]
    before = [p.read_bytes() for r in regions for p in r]
    merged = webgen.merge_pbf(regions, tmp_path / "merged.osm.pbf")

    nodes, ways, relations = {}, {}, {}
    for o in osmium.FileProcessor(str(merged)):
        if o.is_node():
            nodes[o.id] = o.location.lat
        elif o.is_way():
            ways[o.id] = (o.tags.get("lm:y"), [n.ref for n in o.nodes])
        else:
            relations[o.id] = (o.tags["lm:y"], [m.ref for m in o.members])
    assert len(ways) == 4 * len(ys) and len(relations) == len(ys)
    for y, refs in ways.values():
        lats = [nodes[r] for r in refs]
        assert max(lats) - min(lats) <= 1
        assert y is None or lats[0] == float(y)
    for y, refs in relations.values():
        assert [nodes[ways[r][1][0]] for r in refs] == [float(y)] * 2
    # Every id stays in its theme's range, below Planetiler's limit.
    themes = {i // convert.ID_STRIDE for i in [*nodes, *ways, *relations]}
    assert themes == {
        convert.id_base(t) // convert.ID_STRIDE for t in ("kommunikation", convert.NVDB_THEME)
    }
    assert [p.read_bytes() for r in regions for p in r] == before  # the .img build reads them


def test_too_many_objects_for_the_id_range_is_an_error(tmp_path):
    regions = []
    for name in ("a", "b"):
        path = tmp_path / f"{name}.osm.pbf"
        sink = convert.OsmSink(path, int(1.6 * convert.ID_STRIDE), (14, 56, 15, 57))  # 60 % full
        sink.point(14.5, 56.5, {"lm:l": "textpunkt"})
        sink.close()
        regions.append([path])
    with pytest.raises(ValueError, match="fewer or smaller regions"):
        webgen.merge_pbf(regions, tmp_path / "merged.osm.pbf")


def test_large_names_of_nature_come_before_the_villages():
    """The hut Syterstugan hid Norra Storfjället at zoom 9; the last layer is placed first."""
    ids = [layer["id"] for layer in _style()["layers"]]
    order = ["places-0x2800", "places-0x0a00", "places-0x2800-large", "places-0x0800"]
    assert sorted(order, key=ids.index) == order
    small, large = _layer("places-0x2800"), _layer("places-0x2800-large")
    size = next(x for x in large["filter"] if x[0] == ">=")
    assert ["!", size] in small["filter"]


def test_night_is_up_to_date():
    text = (TOPO50 / webgen.NIGHT_FILE).read_text(encoding="utf-8")
    expected = webgen.render_night(stylegen.load(TOPO50 / "mapping.csv"), _looks(), "topo50")
    assert text == expected, (
        "styles/topo50/maplibre-night.json is stale – run `allemanskartan style generate`"
    )


def test_night_sprites_are_up_to_date():
    """The dark sheet has the day sheet's index and its own pixels, compared as in the day test."""
    for ratio, suffix in ((1, ""), (2, "@2x")):
        sheet, index = websymbols.sprite_sheet(ratio, night=True)
        assert index == websymbols.sprite_sheet(ratio)[1]
        height, width = sheet.shape[:2]
        name = f"sprite{websymbols.NIGHT}{suffix}"
        assert json.loads((TOPO50 / f"{name}.json").read_text(encoding="utf-8")) == index
        data = (TOPO50 / f"{name}.png").read_bytes()
        assert struct.unpack(">2I", data[16:24]) == (width, height)
        size = struct.unpack(">I", data[33:37])[0]
        rows = np.frombuffer(zlib.decompress(data[41 : 41 + size]), np.uint8)
        stored = rows.reshape(height, width * 4 + 1)[:, 1:].reshape(height, width, 4)
        assert np.abs(stored.astype(int) - sheet).mean() < 0.05


def _lightness(colour: str) -> float:
    rgb = [int(colour[i : i + 2], 16) for i in (1, 3, 5)]
    return (max(rgb) + min(rgb)) / 510


def test_night_colours_follow_the_garmin_night():
    """Areas and halos turn dark, lines and text light; a grey centre line over a road's band and a
    white line turn dark, so the band shows round them."""
    paint = webgen.night_paint(_style())
    assert paint["background"]["background-color"] == stylegen.night("#FFFFEA", "fill")
    assert _lightness(paint["water-0x28"]["fill-color"]) < 0.35
    band = paint["roads-0x01"]["line-color"]
    centre = paint["roads-0x01-3"]["line-color"]
    assert band == stylegen.night(_layer("roads-0x01")["paint"]["line-color"], "ink")
    assert _lightness(band) > 0.5 > _lightness(centre)
    assert _lightness(paint["paths-0x10e0c-2"]["line-color"]) < 0.4
    # A wider line of the same row (railway sleepers) stays light.
    assert _lightness(paint["roads-0x14-2"]["line-color"]) > 0.5
    halo = paint["places-0x0400"]["text-halo-color"]
    assert halo.startswith("#") and _lightness(halo) < 0.4
    # Every colour in the day style is changed; layer ids and properties exist in it.
    layers = {layer["id"]: layer for layer in _style()["layers"]}
    for id_, props in paint.items():
        assert set(props) <= set(layers[id_]["paint"])
    coloured = {
        layer["id"]
        for layer in _style()["layers"]
        if any(k in webgen.NIGHT_ROLES for k in layer.get("paint", {}))
    }
    assert coloured == set(paint)


def test_night_keeps_the_alpha_of_rgba():
    assert webgen._night_value("rgba(255, 255, 255, 0.7)", "fill") == "rgba(82, 82, 82, 0.7)"
    assert webgen._night_value(["get", "x"], "ink") == ["get", "x"]
