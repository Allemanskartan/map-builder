"""Topografi 250 for the web's middle zooms: names, contours, spot heights and trails."""

import osmium
import pytest
from shapely.geometry import LineString, Point
from test_small_scale import REGION, write_layer

from allemanskartan import overview

MAPPED = {"hojdlinje250": {"2408"}, "hojdpunkt250": {"2411"}, "ovrig_vag250": {"1846"}}


@pytest.fixture
def folder(tmp_path):
    line = [LineString([(510000, 7280000), (600000, 7280000)])]
    hojd = tmp_path / "hojd_sverige.gpkg"
    write_layer(hojd, "hojdlinje", line, objekttypnr=[2408], hojdvarde=["600"], stodkurva=["Ja"])
    write_layer(hojd, "hojdpunkt", [Point(511000, 7281000)], objekttypnr=[2411], hojdvarde=[1767])
    write_layer(tmp_path / "kommunikation_sverige.gpkg", "ovrig_vag", line, objekttypnr=[1846])
    write_layer(
        tmp_path / "text_sverige.gpkg",
        "textpunkt",
        [Point(510000, 7280000), Point(511000, 7280000), Point(600000, 7280000)],
        textstrang=["Storsjön", "Staden", "Utanför"],
        textkategori=["Hydrografi", "Tätort", "Hydrografi"],
        textstorleksklass=["5", "7", "5"],
    )
    return tmp_path


def test_writes_what_the_web_adds_to_the_garmin_overview(folder, tmp_path):
    out = tmp_path / "out" / "extract.osm.pbf"
    assert overview.write_middle_scale(folder, REGION, out, MAPPED) == 4
    tags, east = {}, 0.0
    for obj in osmium.FileProcessor(str(out)).with_locations():
        if "lm:l" not in obj.tags:
            continue
        tags[obj.tags["lm:l"]] = dict(obj.tags)
        if obj.is_way():
            east = max(east, *(n.lon for n in obj.nodes))
    assert set(tags) == {*MAPPED, "textpunkt250"}
    assert tags["textpunkt250"]["name"] == "Storsjön"  # the towns are in the overview
    assert tags["hojdlinje250"]["ele"] == "600" and tags["hojdpunkt250"]["ele"] == "1767"
    assert 15.43 < east < 15.45  # cut at the region, not at 600000


def test_the_themes_are_optional(folder, tmp_path):
    (folder / "hojd_sverige.gpkg").unlink()
    assert overview.write_middle_scale(folder, REGION, tmp_path / "x.osm.pbf", MAPPED) == 2


def test_unmapped_object_type_is_an_error(folder, tmp_path):
    codes = MAPPED | {"hojdlinje250": {"2409"}}
    with pytest.raises(ValueError, match="hojdlinje has unmapped object type 2408"):
        overview.write_middle_scale(folder, REGION, tmp_path / "x.osm.pbf", codes)
