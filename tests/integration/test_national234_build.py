"""The national trial map on the Täby fixture: overview at two levels, same detail."""

import runpy
from pathlib import Path

import pytest
from test_detail243_build import sources

from allemanskartan import tools
from allemanskartan.build import build
from allemanskartan.region import Region

pytestmark = pytest.mark.integration
spike = runpy.run_path(str(Path(__file__).parents[2] / "spikes/national234.py"))


def test_wider_levels_repeat_the_overview(tmp_path):
    if not tools.find_java():
        pytest.skip("java not found")
    gpkg, options = sources(tmp_path)
    region = Region("taby", (670000, 6590000, 675000, 6595000))
    cache = tmp_path / "cache"
    build(gpkg, region, tmp_path / "base", cache, products=["topo50"], **options)
    spike["build"](gpkg, region, tmp_path / "out", cache, **options)
    imgs = tmp_path / "base/allemanskartan.img", tmp_path / "out" / spike["OUTPUT"]
    base, found = map(spike["detail"]["measure"], imgs)
    rows = spike["detail"]["tables"](imgs[1])
    assert set(found["counts"]) == set(range(8))
    assert spike["problems"](rows, found) == []
    assert spike["compare"](base, found) == []
