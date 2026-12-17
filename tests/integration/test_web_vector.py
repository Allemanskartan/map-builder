"""Build a fixture to vector.pmtiles with Planetiler and check the archive (ADR-0012, #147).

Only reports leave the test – never map data.
"""

import json
from pathlib import Path

import pyogrio
import pytest
import shapely
from pyproj import Transformer

from allemanskartan import delivery, stylegen, tools, webgen
from allemanskartan.build import build
from allemanskartan.products import PRODUCTS
from allemanskartan.region import Region, sweden

pytestmark = pytest.mark.integration

DATA = Path(__file__).parents[1] / "data"


@pytest.fixture(scope="module")
def vector(tmp_path_factory):
    if not tools.find_java():
        pytest.skip("java not found")
    src = tmp_path_factory.mktemp("src")
    (src / "tatort_659_67_00.gpkg").symlink_to(DATA / "tatort_659_67_00.gpkg")
    out = tmp_path_factory.mktemp("out")
    report = build(
        src,
        sweden(src),
        out,
        tmp_path_factory.mktemp("cache"),
        ["vector"],
        jobs=2,
        java_mem="1g",
        log=lambda *_: None,
    )
    return out / "web" / "vector.pmtiles", report


def test_vector_archive(vector):
    path, report = vector
    assert report["outputs"]["vector"]["file"] == "web/vector.pmtiles"
    assert not any(k.endswith(".img") for k in report["outputs"])
    info = webgen.pmtiles_info(path)
    assert info["tile_type"] == "mvt"
    assert (info["min_zoom"], info["max_zoom"]) == (0, webgen.MAX_ZOOM)
    assert info["addressed_tiles"] > 0
    lon0, lat0, lon1, lat1 = info["bounds"]
    assert 10 < lon0 < lon1 < 25 and 55 < lat0 < lat1 < 70
    meta = info["metadata"]
    layers = {layer["id"]: layer for layer in meta["vector_layers"]}
    assert {"water", "landcover", "roads", "places", "paths", "buildings"} <= layers.keys()
    assert "type" in layers["roads"]["fields"] and "name" in layers["places"]["fields"]
    assert "Lantmäteriet" in meta["attribution"]
    style = path.with_name("style.json")
    assert report["outputs"]["style"]["file"] == "web/style.json"
    assert json.loads(style.read_text(encoding="utf-8"))["layers"]
    assert report["outputs"]["style"]["night"] == "web/maplibre-night.json"
    root = path.parent.parent
    manifest = delivery.create(root, ["build-report.json"], "a" * 40, "fixture", "2026-10-16")
    delivery.verify(root, manifest)
    assert manifest["metrics"]["style.files"] == 10


def test_vector_layers_match_the_schema(vector):
    path, _ = vector
    rules = stylegen.load(PRODUCTS["topo50"].style_dir / "mapping.csv")
    schema = {layer["id"] for layer in webgen.schema(rules, "topo50")["layers"]}
    built = {layer["id"] for layer in webgen.pmtiles_info(path)["metadata"]["vector_layers"]}
    assert built <= schema


def _objects(path: Path, bbox) -> dict[str, tuple[int, float]]:
    """Objects (count, length) per layer at the highest zoom within a region's bounds."""
    area = shapely.box(*bbox)
    found = {}
    for layer, _ in pyogrio.list_layers(path):
        meta, _, wkb, _ = pyogrio.raw.read(path, layer=layer)
        to_map = Transformer.from_crs(4326, meta["crs"], always_xy=True)
        geoms = shapely.from_wkb(wkb)
        geoms = geoms[
            shapely.intersects(geoms, shapely.box(*to_map.transform_bounds(*area.bounds)))
        ]
        if len(geoms):
            found[layer] = len(geoms), round(float(shapely.length(geoms).sum()))
    return found


def test_two_regions_in_one_archive(tmp_path):
    """Every region keeps its objects, as when it is built alone."""
    if not tools.find_java():
        pytest.skip("java not found")
    src = tmp_path / "src"
    src.mkdir()
    for fx in ("fjall_727_51_05", "skoter_730_51"):
        (src / f"{fx}.gpkg").symlink_to(DATA / f"{fx}.gpkg")
    regions = [
        Region("a", (515000, 7270000, 520000, 7275000)),
        Region("b", (510000, 7300000, 520000, 7310000)),
    ]

    def vector(name, regs):
        out = tmp_path / name
        cache = tmp_path / "cache"
        build(src, regs, out, cache, ["vector"], jobs=2, java_mem="1g", log=lambda *_: None)
        return out / "web" / "vector.pmtiles"

    both = vector("both", regions)
    for region in regions:
        alone = _objects(vector(region.name, [region]), webgen.bounds_wgs84([region.bbox]))
        assert {"contours", "paths", "water"} <= alone.keys()
        assert _objects(both, webgen.bounds_wgs84([region.bbox])) == alone
