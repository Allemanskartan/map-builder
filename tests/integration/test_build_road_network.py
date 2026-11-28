"""`nvdb extract` → `build --nvdb-dir` writes the NVDB road network theme (#112)."""

from pathlib import Path

import osmium
import pytest

from lm_garmin import tools
from lm_garmin.build import build
from lm_garmin.nvdb_extract import extract
from lm_garmin.region import sweden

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
    report = build(
        src,
        sweden(src),
        tmp_path / "out",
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
    (pbf,) = (cache / "stages").glob("convert/*/nvdb_vagnat.osm.pbf")
    named = sum(
        1
        for w in osmium.FileProcessor(str(pbf)).with_filter(osmium.filter.KeyFilter("name"))
        if w.is_way()
    )
    assert named > 100
