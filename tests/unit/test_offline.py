import json
from pathlib import Path

import numpy as np
import pytest

from allemanskartan import offline
from allemanskartan.offline import Layout, make_layout, read_densities, read_regions


def write_densities(path, grid, x0=4400, y0=3300):
    lines = ["2556330,347695,3226348,1211212", "2552172,347695,3226348,1211212"]
    for y, x in zip(*np.nonzero(grid), strict=True):
        lines.append(f"{x + x0},{y + y0},{grid[y, x]}")
    path.write_text("\n".join(lines) + "\n")


@pytest.fixture
def grid():
    rng = np.random.default_rng(1)
    g = rng.integers(0, 5_000, size=(200, 120))
    g[:, :5] = 0  # an empty strip, like the sea
    g[80:95, 60:75] += 40_000  # a town
    return g


def covers(rects, whole):
    area = np.zeros((whole[1], whole[3]), dtype=int)
    for y0, y1, x0, x1 in rects:
        area[y0:y1, x0:x1] += 1
    return (area == 1).all()


def test_grid_origin_matches_splitter():
    lay = Layout(np.zeros((1, 1)), 4096, 1935)
    assert lay.lon(0) == 0 and lay.lat(0) == 0
    lay = Layout(np.zeros((1, 1)), 4096 + 411, 1935 + 1350)
    assert lay.lon(0) == pytest.approx(18.06, abs=0.05)  # Stockholm
    assert lay.lat(0) == pytest.approx(59.33, abs=0.05)


def test_read_densities(tmp_path, grid):
    write_densities(tmp_path / "d.txt", grid)
    back, x0, y0 = read_densities(tmp_path / "d.txt")
    assert (x0, y0) == (4405, 3300)  # the empty strip is not in the file
    assert back.sum() == grid.sum()


def test_regions_tile_the_area_with_equal_nodes(grid):
    lay = Layout(grid, 0, 0)
    whole = (0, grid.shape[0], 0, grid.shape[1])
    rects = lay.regions(whole, 6)
    assert len(rects) == 6 and covers(rects, whole)
    nodes = [lay.nodes(r) for r in rects]
    assert max(nodes) / min(nodes) < 1.15


def test_tiles_cover_the_region_and_stay_under_the_limit(grid):
    lay = Layout(grid, 0, 0)
    region = (0, grid.shape[0], 0, grid.shape[1])
    tiles = lay.tiles(region, 1_000_000)
    assert covers(tiles, region)
    assert all(lay.nodes(t) <= 1_000_000 for t in tiles)
    assert len(tiles) <= 1.3 * lay.nodes(region) / 1_000_000 + 1


def test_make_layout_writes_matching_files(tmp_path, grid):
    write_densities(tmp_path / "d.txt", grid)
    out = tmp_path / "layout"
    make_layout(tmp_path / "d.txt", out, 4, 800_000, 57500001, {"02": "Mitten"})
    regions = read_regions(out)
    assert [r["id"] for r in regions] == ["01", "02", "03", "04"]
    assert regions[1]["name"] == "Mitten"
    ids = [t for r in regions for t in r["tiles"]]
    assert ids == list(range(57500001, 57500001 + len(ids)))
    first = (out / "areas.list").read_text().splitlines()[2]
    assert first.startswith("57500001: ") and " to " in first
    for r in regions:
        lon0, lat0, lon1, lat1 = r["bounds"]
        assert lon0 < lon1 and lat0 < lat1


def write_img(path, sizes):
    """Only the directory of an .img: an RGN entry per tile, with a second part for each."""
    entries = [b"\1" + b" " * 11 + bytes(500)]
    for name, size in sizes.items():
        for part in (0, 1):
            head = b"\1" + str(name).encode() + b"RGN" + (0 if part else size).to_bytes(4, "little")
            entries.append((head + part.to_bytes(2, "little")).ljust(512, b"\0"))
    path.write_bytes(bytes(0x400) + b"".join(entries) + bytes(512))


def test_layout_by_size_keeps_the_regions_and_limits_the_bytes(tmp_path, grid):
    write_densities(tmp_path / "d.txt", grid)
    out = tmp_path / "layout"
    before = make_layout(tmp_path / "d.txt", out, 3, 1_000_000, 57500001)
    old = offline.read_areas(out)
    sizes = {n: 1_000_000 + 400_000 * (n % 3) for n in old}
    write_img(tmp_path / "base.img", sizes)
    assert offline.rgn_bytes(tmp_path / "base.img") == sizes
    lay = Layout(*read_densities(tmp_path / "d.txt"))
    weighed = offline.weigh(lay, out, sizes)
    assert weighed.grid.sum() == pytest.approx(sum(sizes.values()), rel=0.01)
    after = make_layout(
        tmp_path / "d.txt", out, 3, 1_000_000, 57500001, sizes=sizes, max_rgn=4_000_000
    )
    assert [r["bounds"] for r in after["regions"]] == [r["bounds"] for r in before["regions"]]
    assert after["max_rgn"] == 4_000_000 and len(read_regions(out)) == 3
    new = offline.read_areas(out)
    assert len(new) < len(old)
    with pytest.raises(ValueError, match="not built with"):
        offline.weigh(lay, out, sizes)


def test_sweden_layout_stays_within_the_montanas_tile_limit():
    tiles = offline.read_areas(Path(__file__).parents[2] / "layout/sweden")
    assert len(tiles) <= 190  # the Montana 700 stops after about 200 (#234)


def test_read_regions_rejects_a_mismatch(tmp_path, grid):
    write_densities(tmp_path / "d.txt", grid)
    out = tmp_path / "layout"
    make_layout(tmp_path / "d.txt", out, 2, 800_000, 57500001)
    data = json.loads((out / "regions.json").read_text())
    data["regions"][0]["tiles"].append(data["regions"][1]["tiles"][0])
    (out / "regions.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="disagree"):
        read_regions(out)


def test_filename():
    assert offline.filename({"id": "03", "name": "Mälardalen och Örebro"}) == (
        "allemanskartan-03-malardalen-och-orebro.img"
    )
    assert offline.filename({"id": "07", "name": ""}) == "allemanskartan-07.img"
    assert offline.filename({"id": "10", "name": "Fjällen, Hemavan–Sarek"}) == (
        "allemanskartan-10-fjallen-hemavan-sarek.img"
    )


def test_description_fits_mkgmap():
    long = offline.description("Allemanskartan 01", "Skåne, Halland och västra Småland")
    assert long == "Allemanskartan 01 Skåne"
    assert offline.description("Allemanskartan 08", "Jämtland") == "Allemanskartan 08 Jämtland"
    assert len(long) <= offline.DESCRIPTION_LIMIT


def test_description_keeps_the_version_prefix():
    prefix = "Allemanskartan 0.9.0 07"
    assert offline.description(prefix, "Härjedalen och Hälsingland") == (
        "Allemanskartan 0.9.0 07 Härjedalen och Hälsingland"
    )
    # No comma left: cut at a word, never into the prefix.
    cut = offline.description("Allemanskartan 10.10.10 07", "Härjedalen och Hälsingland")
    assert cut == "Allemanskartan 10.10.10 07 Härjedalen och"
    assert offline.description(prefix, "X" * 40) == prefix
    with pytest.raises(ValueError):
        offline.description("A" * 51, "")
