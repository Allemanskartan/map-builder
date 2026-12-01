"""The Planetiler schema for vector.pmtiles is generated from mapping.csv (ADR-0012)."""

from __future__ import annotations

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
    assert webgen.zooms(rule(resolution="18")) == ("water", 10)
    assert webgen.zooms(rule(resolution="18-22")) == ("water", 10)
    assert webgen.zooms(rule(resolution="24")) == ("water", webgen.MAX_ZOOM)
    assert webgen.zooms(rule(web="water:6")) == ("water", 6)
    with pytest.raises(ValueError):
        webgen.zooms(rule(web="Water"))
    with pytest.raises(ValueError):
        webgen.zooms(rule(web="water:15"))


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
