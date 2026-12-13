import json
import shutil

import pytest

from allemanskartan import __version__, tools
from allemanskartan.build import build
from allemanskartan.offline import make_layout
from allemanskartan.region import Region

pytestmark = pytest.mark.integration


def test_layout_build_writes_one_file_per_region(data_dir, tmp_path):
    if not tools.find_java():
        pytest.skip("java not found")
    source = tmp_path / "data"
    source.mkdir()
    shutil.copyfile(data_dir / "fjall_727_51_05.gpkg", source / "fixture.gpkg")
    region = Region("test", (515000, 7270000, 520000, 7275000))
    cache = tmp_path / "cache"

    build(source, region, tmp_path / "plain", cache, products=["topo50"], jobs=1, max_nodes=20_000)
    densities = next((cache / "stages" / "split").glob("*/tiles/densities-out.txt"))
    layout = tmp_path / "layout"
    made = make_layout(densities, layout, 2, 20_000, 57500001, {"01": "Väster"})
    tiles = sum(len(r["tiles"]) for r in made["regions"])
    assert tiles >= 2

    out = tmp_path / "out"
    report = build(source, region, out, cache, products=["topo50"], jobs=1, layout=layout)
    assert report["outputs"]["topo50"]["tiles"] == tiles
    manifest = json.loads((out / "offline" / "manifest.json").read_text())
    assert [a["id"] for a in manifest["areas"]] == ["01", "02"]
    assert manifest["areas"][0]["name"] == "Väster"
    for area in manifest["areas"]:
        (file,) = area["files"]
        assert file["file"].startswith(f"allemanskartan-{area['id']}")
        assert (out / "offline" / file["file"]).stat().st_size == file["bytes"]
        assert len(file["sha256"]) == 64
    assert manifest["sources"]["topografi50"]

    # The version is in the names mkgmap writes, for the full map and each region file (#184).
    versioned = f"Allemanskartan {__version__}".encode()
    assert versioned in (out / report["outputs"]["topo50"]["file"]).read_bytes()
    for area in manifest["areas"]:
        image = (out / "offline" / area["files"][0]["file"]).read_bytes()
        assert versioned in image[0x200:]  # family and series names outside the IMG header
        head = image[:0x200]
        # The description is stored in two header fields (20 + 30 characters).
        desc = (head[0x49:0x5D] + head[0x65:0x83]).decode("ascii").rstrip()
        assert desc.startswith(f"Allemanskartan {__version__} {area['id']}")
