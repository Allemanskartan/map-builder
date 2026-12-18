"""`nvdb extract` → `build --nvdb-dir` writes the NVDB road network theme (#112), joined to
the Topografi 50 paths (#113), and the built map keeps its one-way roads and turn
restrictions (#115)."""

from pathlib import Path

import osmium
import pytest

from allemanskartan import convert as convert_mod
from allemanskartan import delivery, tools
from allemanskartan.build import build
from allemanskartan.nvdb_extract import extract
from allemanskartan.products import PRODUCTS
from allemanskartan.region import sweden
from allemanskartan.verify import decode, summarize

pytestmark = pytest.mark.integration

DATA = Path(__file__).parents[1] / "data"
FX = "tatort_659_67_00"


def test_build_writes_the_road_network(tmp_path):
    if not tools.find_java():
        pytest.skip("java not found")
    src = tmp_path / "src"
    src.mkdir()
    (src / f"{FX}.gpkg").symlink_to(DATA / f"{FX}.gpkg")
    nvdb = tmp_path / "nvdb" / "nvdb-names.gpkg"
    (s,) = extract([DATA / "nvdb" / f"{FX}.nvdb.gpkg"], nvdb, log=lambda *_: None)
    assert s.network["links"] > 500
    cache = tmp_path / "cache"
    out = tmp_path / "out"
    report = build(
        src,
        sweden(src),
        out,
        cache,
        products=["topo50"],
        jobs=2,
        java_mem="1g",
        log=lambda *_: None,
        nvdb_dir=nvdb.parent,
    )
    convert = next(s for s in report["steps"] if s["name"].startswith("convert"))
    rn = convert["detail"]["road_network"]
    assert rn["km_bil"] > 10 and rn["km_oneway"] > 0 and rn["turnbans_written"] == 1
    assert "nvdb_vagnat.osm.pbf" in convert["detail"]["pbf"]
    stage = next((cache / "stages").glob("convert/*/nvdb_vagnat.osm.pbf")).parent
    named = connectors = joined_ways = 0
    base = convert_mod.id_base("kommunikation")
    for o in osmium.FileProcessor(str(stage / "nvdb_vagnat.osm.pbf")):
        if o.is_way():
            named += "name" in o.tags
            connectors += o.tags.get("lm:l") == convert_mod.CONNECTOR_LAYER
            joined_ways += any(base <= n.ref < base + convert_mod.ID_STRIDE for n in o.nodes)
    assert named > 100
    # Paths are joined to NVDB (#113): NVDB ways use the kommunikation file's join nodes.
    assert connectors > 0 and joined_ways > 0
    joins = convert["detail"]["junctions"]["nvdb"]
    assert joins["crossings"] > 0 and joins["roads_replaced_km"] > 0
    replaced = sum(
        1
        for o in osmium.FileProcessor(str(stage / "kommunikation.osm.pbf"))
        if o.is_way() and o.tags.get("lm:route") == "no"
    )
    assert replaced > 0
    # The style makes the NVDB ways routable roads (#114): 0x13 car, 0x12 cycle/foot/connector.
    roads: dict[str, int] = {}
    for f in decode(out / PRODUCTS["topo50"].filename):
        q = f["properties"]
        if q["kind"] == "line" and q.get("road") and q["type"] in ("0x13", "0x12"):
            roads[q["type"]] = roads.get(q["type"], 0) + 1
    assert roads.get("0x13", 0) > 100 and roads.get("0x12", 0) > 10
    # The routing data keeps NVDB's direction of travel and its turn ban (#115).
    s = summarize(out / PRODUCTS["topo50"].filename)
    assert s.oneway > 0 and s.restrictions == rn["turnbans_written"]


def test_graph_delivery_reuses_conversion(tmp_path):
    from allemanskartan.foot_check import Network

    src = tmp_path / "src"
    src.mkdir()
    (src / f"{FX}.gpkg").symlink_to(DATA / f"{FX}.gpkg")
    nvdb = tmp_path / "nvdb" / "nvdb-names.gpkg"
    extract([DATA / "nvdb" / f"{FX}.nvdb.gpkg"], nvdb, log=lambda *_: None)
    out = tmp_path / "out"
    for cached in (False, True):
        report = build(
            src,
            sweden(src),
            out,
            tmp_path / "cache",
            products=["foot-graph", "car-graph"],
            jobs=2,
            nvdb_dir=nvdb.parent,
        )
        step = next(s for s in report["steps"] if s["name"] == "foot-graph")
        assert step["cached"] == cached
        graph = Network(out / "web" / "foot-graph")
        assert len(graph.head) == step["detail"]["arcs"] > 0
        car = next(s for s in report["steps"] if s["name"] == "car-graph")
        assert car["cached"] == cached
        manifest = delivery.create(out, ["build-report.json"], "a" * 40, "fixture", "2026-10-16")
        delivery.verify(out, manifest)
        assert manifest["metrics"]["car-graph.files"] == 5
        correction = manifest["nvdb_corrections"]["sweden"]["sandavagen-throughban"]
        assert correction == {"issue": 199, "status": "sequence_absent", "rows": 0}
        binaries = (out / "web/car-graph").glob("*.bin")
        assert report["outputs"]["car-graph"]["bytes"] == sum(f.stat().st_size for f in binaries)
