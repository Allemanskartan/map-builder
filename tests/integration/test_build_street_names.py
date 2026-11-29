"""Street names from the NVDB fixture appear on decoded roads of the built map (issue #60)."""

from collections import Counter
from pathlib import Path

import pyogrio
import pytest

from allemanskartan import tools
from allemanskartan.build import build
from allemanskartan.products import PRODUCTS
from allemanskartan.region import sweden
from allemanskartan.verify import decode

pytestmark = pytest.mark.integration

DATA = Path(__file__).parents[1] / "data"
FX = "tatort_659_67_00"
ROAD_TYPES = {"0x4", "0x6"}  # 1809 Huvudgata, 1810/1811 Lokalgata


@pytest.fixture(scope="module")
def named_build(tmp_path_factory):
    if not tools.find_java():
        pytest.skip("java not found")
    src = tmp_path_factory.mktemp("src")
    (src / f"{FX}.gpkg").symlink_to(DATA / f"{FX}.gpkg")
    out = tmp_path_factory.mktemp("out")
    report = build(
        src,
        sweden(src),
        out,
        tmp_path_factory.mktemp("cache"),
        products=["topo50"],
        jobs=2,
        java_mem="1g",
        log=lambda *_: None,
        nvdb_dir=DATA / "nvdb",
    )
    return out, report


def test_street_names_on_decoded_roads(named_build):
    out, report = named_build
    _, _, _, fields = pyogrio.raw.read(
        DATA / "nvdb" / f"{FX}.nvdb.gpkg",
        layer="NVDB_DK_O_20_Gatunamn",
        columns=["Namn"],
        read_geometry=False,
    )
    nvdb_names = {n for n in fields[0] if n}
    labels: Counter[str] = Counter()
    roads = 0
    for f in decode(out / PRODUCTS["topo50"].filename):
        p = f["properties"]
        if p["kind"] == "line" and p["level"] == 0 and p["type"] in ROAD_TYPES:
            roads += 1
            if p["label"]:
                labels[p["label"]] += 1
    assert roads
    assert sum(labels.values()) / roads > 0.8
    # Labels on town streets are NVDB names (or road numbers on main streets).
    assert sum(n for name, n in labels.items() if name in nvdb_names) / sum(labels.values()) > 0.95
    assert len(labels) > 50


def test_street_names_only_on_detailed_levels(named_build):
    """Street names at resolution 23–24 only (levels 0–1); road numbers on all levels."""
    out, _ = named_build
    by_level: dict[int, set[str]] = {}
    for f in decode(out / PRODUCTS["topo50"].filename):
        p = f["properties"]
        if p["kind"] == "line" and p["type"] in ROAD_TYPES:
            by_level.setdefault(p["level"], set()).add(p["label"])
    assert any(len(label) > 4 for label in by_level[1])  # names at resolution 23
    for level, labels in by_level.items():
        if level >= 2:
            assert all(not label or label.isdigit() for label in labels), (level, labels)


def test_report_and_copyright(named_build):
    out, report = named_build
    convert = next(s for s in report["steps"] if s["name"].startswith("convert"))
    sn = convert["detail"]["street_names"]
    assert sn["named_share_by_class"]["1811"] > 0.9
    assert report["nvdb_sources"]
    assert report["nvdb"] == {"betraktelsedatum": [], "undated": [f"{FX}.nvdb.gpkg"]}
    # The fixture predates the KommunLanReg join: the build warns and records it (#72).
    assert report["nvdb_without_places"] == [
        f"{FX}.nvdb.gpkg:NVDB_DK_O_20_Gatunamn",
        f"{FX}.nvdb.gpkg:NVDB_DK_O_21_Ovrigt_vagnamn",
    ]
    img = (out / PRODUCTS["topo50"].filename).read_bytes()
    assert b"Trafikverket (NVDB)" in img


def test_roads_and_paths_form_one_routable_network(named_build):
    """Roads, paths and trails are routable lines at level 0 and few pieces are cut off (#28)."""
    out, report = named_build
    roads: Counter[str] = Counter()
    plain: Counter[str] = Counter()
    for f in decode(out / PRODUCTS["topo50"].filename):
        p = f["properties"]
        if p["kind"] == "line" and p["level"] == 0:
            (roads if p.get("road") else plain)[p["type"]] += 1
    assert roads["0x6"] and roads["0x11"] and roads["0x16"]  # streets, cycle paths, footpaths
    assert not plain.keys() & {"0x6", "0x11", "0x16"}
    assert "0x20" in plain  # contours stay plain lines
    convert = next(s for s in report["steps"] if s["name"].startswith("convert"))
    assert convert["detail"]["junctions"]["inserted"] > 50  # level crossings without a vertex
    compile_ = next(s for s in report["steps"] if s["name"] == "compile:topo50")
    islands = compile_["detail"]["routing_islands"]
    assert islands["km"] < 10, islands  # fixture: 4.6 km in 8 pieces cut off by the clip
