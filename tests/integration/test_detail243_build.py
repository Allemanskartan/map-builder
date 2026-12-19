"""The #243 experiment on a fixture: levels end at resolution 18, the rest is the base map."""

import runpy
import zipfile
from pathlib import Path

import pytest
from shapely.geometry import LineString, Point, box
from test_official_overview import write_layer

from allemanskartan import tools
from allemanskartan.build import build
from allemanskartan.nvdb_extract import extract
from allemanskartan.region import Region

pytestmark = pytest.mark.integration

ROOT = Path(__file__).parents[2]
DATA = ROOT / "tests/data"
FX = "tatort_659_67_00"
spike = runpy.run_path(str(ROOT / "spikes/detail243.py"))


def sources(tmp_path):
    """The Täby fixture with NVDB roads, overview data at 1:250 000 and 1M, and elevation."""
    for name in ("50", "250", "1m", "nvdb", "dem"):
        (tmp_path / name).mkdir()
    (tmp_path / "50/text_sverige.gpkg").symlink_to(DATA / f"{FX}.gpkg")
    extract([DATA / "nvdb" / f"{FX}.nvdb.gpkg"], tmp_path / "nvdb/nvdb-names.gpkg", log=print)
    middle, coarse = tmp_path / "250", tmp_path / "1m"
    write_layer(
        middle / "text_sverige.gpkg",
        "textpunkt",
        Point(672500, 6592500),
        textstrang="Täby",
        textkategori="Tätort",
        textstorleksklass=8,
        textdelnr=0,
    )
    lake = box(671000, 6591000, 672000, 6592000)
    write_layer(middle / "mark_sverige.gpkg", "mark", lake, objekttypnr=2632)
    bog = box(673000, 6591000, 674000, 6592000)
    write_layer(middle / "mark_sverige.gpkg", "sankmark", bog, objekttypnr=2653)
    write_layer(coarse / "mark_sverige.gpkg", "mark", box(669000, 6589000, 676000, 6596000),
                objekttypnr=2650)  # fmt: skip
    write_layer(
        coarse / "kommunikation_sverige.gpkg",
        "vaglinje",
        LineString([(670100, 6592000), (674900, 6593000)]),
        objekttypnr=1804,
        vardvagnummer="E18",
    )
    with zipfile.ZipFile(tmp_path / "dem/65_6.zip", "w") as z:
        z.writestr(
            "65_6.xyz",
            "".join(
                f"{x},0 {y},0 {20 + (x - 669000) // 100},0\n"
                for x in range(669025, 676000, 50)
                for y in range(6589025, 6596000, 50)
            ),
        )
    return tmp_path / "50", {
        "topo250_dir": middle,
        "topo1m_dir": coarse,
        "nvdb_dir": tmp_path / "nvdb",
        "dem_dir": tmp_path / "dem",
        "jobs": 1,
        "java_mem": "1g",
    }


def test_detail_map_ends_at_18_and_leaves_the_ordinary_build_alone(tmp_path):
    if not tools.find_java():
        pytest.skip("java not found")
    gpkg, options = sources(tmp_path)
    region = Region("taby", (670000, 6590000, 675000, 6595000))
    cache = tmp_path / "cache"

    def ordinary(out):
        build(gpkg, region, out, cache, products=["topo50"], **options)
        return out / "allemanskartan.img"

    base = ordinary(tmp_path / "before")
    report = spike["build"](gpkg, region, tmp_path / "detail", cache, reuse_only=True, **options)
    img = tmp_path / "detail" / spike["OUTPUT"]
    assert report["outputs"]["topo50"]["family_id"] == 5833
    assert [s["name"] for s in report["steps"] if not s["cached"]] == ["compile:topo50"]

    # The ordinary map has the overview this map must not have.
    before, rows = spike["measure"](base), spike["tables"](base)
    assert {t for _, t in before["counts"][6]} >= spike["OVERVIEW_TYPES"] - {"0x10e01", "0x10e02"}
    (levels,) = [r["levels"] for r in rows if "levels" in r]
    assert [x[:3] for x in levels[:2]] == [[7, 15, True], [6, 16, False]]
    assert spike["problems"](rows, before)

    found, rows = spike["measure"](img), spike["tables"](img)
    assert spike["problems"](rows, found) == []
    (levels,) = [r["levels"] for r in rows if "levels" in r]
    assert levels[0][:3] == [6, 17, True]  # mkgmap's own empty top level
    assert [r["dem"] for r in rows if "dem" in r] == [spike["DEM"]]
    assert {r["name"] for r in rows if r["ext"] == "TRE"} == {"58330001"}

    # Closer in it is the same map: types, towns, names, roads and turn bans.
    assert before["tiles"][1]["restrictions"] == 1 and before["roads"]["0x13"] > 100
    assert {label for _, label, *_ in found["towns"]} >= {"Täby", "Enebyberg"}
    assert spike["compare"](before, found) == []

    # Nothing is left patched: a new ordinary compile gives the same decoded map.
    again = ordinary(tmp_path / "after")
    assert again.read_bytes() == base.read_bytes()
    build(gpkg, region, tmp_path / "fresh", tmp_path / "cache2", products=["topo50"], **options)
    assert spike["measure"](tmp_path / "fresh/allemanskartan.img") == before


def test_rejects_tiles_that_are_not_cached(tmp_path):
    gpkg, options = sources(tmp_path)
    region = Region("taby", (670000, 6590000, 675000, 6595000))
    with pytest.raises(RuntimeError, match="reuse-only"):
        spike["build"](gpkg, region, tmp_path / "out", tmp_path / "c", reuse_only=True, **options)
    assert spike["PRODUCTS"]["topo50"].family_id == 5750
