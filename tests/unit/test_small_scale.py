"""Topografi 1M for the web's low zooms: what is written, and where the lines are cut."""

import osmium
import pyarrow as pa
import pyogrio
import pytest
from shapely.geometry import LineString, Point, Polygon, box

from allemanskartan import overview
from allemanskartan.region import Region

REGION = Region("small-scale", (500000, 7270000, 520000, 7290000))


def write_layer(path, layer, geometries, **columns):
    pyogrio.write_arrow(
        pa.table({"geom": [g.wkb for g in geometries], **columns}),
        path,
        layer=layer,
        geometry_name="geom",
        geometry_type=geometries[0].geom_type,
        crs="EPSG:3006",
        append=path.exists(),
    )


@pytest.fixture
def folder(tmp_path):
    mark = tmp_path / "mark_sverige.gpkg"
    write_layer(mark, "mark", [box(*REGION.bbox)], objekttypnr=[2640])
    write_layer(mark, "sankmark", [box(505000, 7275000, 506000, 7276000)], objekttypnr=[2653])
    line = [LineString([(510000, 7280000), (600000, 7280000)])]
    for theme, layers in overview.SMALL_SCALE_LINES.items():
        for layer in layers:
            write_layer(tmp_path / f"{theme}_sverige.gpkg", layer, line, objekttypnr=[1])
    write_layer(
        tmp_path / "text_sverige.gpkg",
        "textpunkt",
        [Point(510000, 7280000), Point(511000, 7280000), Point(600000, 7280000)],
        textstrang=["Storsjön", "Staden", "Utanför"],
        textkategori=["Hydrografi", "Tätort", "Hydrografi"],
        textstorleksklass=["5", "7", "5"],
    )
    return tmp_path


def mapped():
    lines = [f"{x}1000" for layers in overview.SMALL_SCALE_LINES.values() for x in layers]
    return {"mark1000": {"2640"}, "sankmark1000": {"2653"}, **{layer: {"1"} for layer in lines}}


def test_writes_land_cover_lines_and_names_of_nature(folder, tmp_path):
    out = tmp_path / "out" / "extract.osm.pbf"
    assert overview.write_small_scale(folder, REGION, out, mapped()) == 2 + 5 + 1
    names, layers, east = [], set(), 0.0
    for obj in osmium.FileProcessor(str(out)).with_locations():
        if "lm:l" not in obj.tags:
            continue
        layers.add(obj.tags["lm:l"])
        if obj.is_node():
            names.append(obj.tags["name"])
        elif obj.tags["lm:l"] == "vaglinje1000":
            east = max(n.lon for n in obj.nodes)
    assert names == ["Storsjön"]  # the towns come from Topografi 250
    assert layers == {*mapped(), "textpunkt1000"}
    assert 15.43 < east < 15.48  # cut 1 km outside the region, not at 600000


def test_unmapped_object_type_is_an_error(folder, tmp_path):
    codes = mapped() | {"vaglinje1000": {"1801"}}
    with pytest.raises(ValueError, match="vaglinje has unmapped object type 1"):
        overview.write_small_scale(folder, REGION, tmp_path / "x.osm.pbf", codes)


def test_the_frame_around_sweden_keeps_its_hole(tmp_path):
    """Its long straight northern edge is a curve in WGS 84, which cut off the tip of Sweden."""
    region = Region("sweden", (200000, 6100000, 940000, 7680000))
    sweden = box(650000, 6200000, 750000, 7671000)  # 9 km from the edge
    folder = tmp_path / "t1m"
    folder.mkdir()
    mark = folder / "mark_sverige.gpkg"
    write_layer(mark, "mark", [box(*region.bbox).difference(sweden)], objekttypnr=[2648])
    write_layer(mark, "sankmark", [box(700000, 6300000, 701000, 6301000)], objekttypnr=[2653])
    point = [Point(0, 0)]
    for theme, layers in overview.SMALL_SCALE_LINES.items():
        for layer in layers:
            line = [LineString([(0, 0), (1, 1)])]
            write_layer(folder / f"{theme}_sverige.gpkg", layer, line, objekttypnr=[1])
    names = dict(textstrang=["x"], textkategori=["Hydrografi"], textstorleksklass=["5"])
    write_layer(folder / "text_sverige.gpkg", "textpunkt", point, **names)
    out = tmp_path / "extract.osm.pbf"
    overview.write_small_scale(folder, region, out, mapped() | {"mark1000": {"2648"}})

    rings = [
        Polygon([(n.lon, n.lat) for n in way.nodes])
        for way in osmium.FileProcessor(str(out)).with_locations()
        if way.is_way() and "lm:l" not in way.tags
    ]
    outer, hole = sorted(rings, key=lambda r: -r.area)
    assert outer.contains(hole)
