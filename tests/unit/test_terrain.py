"""terrain.pmtiles: RGB elevation tiles for MapLibre's hillshade (#148, ADR-0012)."""

from __future__ import annotations

import io

import numpy as np
import pytest
from pyproj import Transformer
from test_dem import E0, N0, _patch, _slope, _square_zip

from allemanskartan import terrain, webgen


def test_tile_id_follows_the_pmtiles_spec():
    tiles = [(0, 0, 0), (1, 0, 0), (1, 0, 1), (1, 1, 1), (1, 1, 0), (2, 0, 0)]
    assert [terrain.tile_id(*t) for t in tiles] == [0, 1, 2, 3, 4, 5]
    assert terrain.tile_id(12, 3423, 1763) == 19078479  # reference value from the spec's tests


def test_tile_range_covers_the_bounds():
    x0, y0, x1, y1 = terrain.tile_range(11, (17.97, 59.41, 18.16, 59.51))
    lon0, lat0, lon1, lat1 = Transformer.from_crs(3857, 4326, always_xy=True).transform_bounds(
        *terrain.mercator_bounds(11, x0, y0)
    )
    assert lon0 <= 17.97 < lon1 and lat0 < 59.51 <= lat1
    assert (x1 - x0, y1 - y0) == (1, 1)


@pytest.mark.parametrize(("encoding", "step"), [("mapbox", 0.1), ("terrarium", 1 / 256)])
def test_rgb_encoding_round_trips(encoding, step):
    h = np.array([[-12.3, 0.0, 1.05], [312.47, 2111.0, np.nan]])
    back = terrain.decode_rgb(terrain.encode_rgb(h, encoding), encoding)
    expected = np.nan_to_num(h)  # no data is written as 0 m
    assert np.abs(back - expected).max() <= step / 2 + 1e-9


def test_unknown_encoding():
    with pytest.raises(ValueError):
        terrain.encode_rgb(np.zeros((1, 1)), "rgb")


@pytest.mark.parametrize("fmt", ["webp", "png"])
def test_images_are_lossless(fmt):
    rng = np.random.default_rng(1)
    rgb = rng.integers(0, 256, (3, terrain.TILE, terrain.TILE), dtype=np.uint8)
    data = terrain.encode_image(rgb, fmt)
    assert data[:4] == (b"RIFF" if fmt == "webp" else b"\x89PNG")
    assert (terrain.decode_image(data) == rgb).all()


def test_downsample_averages_and_keeps_missing_children():
    t = terrain.TILE
    nw = np.full((t, t), 10.0, dtype=np.float32)
    se = np.full((t, t), np.nan, dtype=np.float32)
    se[0, 0] = 4.0
    out = terrain.downsample([nw, None, None, se])
    assert out.shape == (t, t)
    assert out[0, 0] == 10.0 and np.isnan(out[0, -1])
    assert out[t // 2, t // 2] == 4.0  # the mean ignores cells without data
    assert terrain.downsample([None] * 4) is None


def _archive(tmp_path, tiles):
    path = tmp_path / "t.pmtiles"
    with io.BytesIO() as spool:
        w = terrain.Writer(terrain.FORMATS["png"], spool)
        for (z, x, y), data in tiles.items():
            w.add(z, x, y, data)
        detail = w.write(path, (17.0, 59.0, 18.0, 60.0), {"attribution": "test"})
    return path, detail


def test_writer_round_trips_and_stores_identical_tiles_once(tmp_path):
    tiles = {(2, x, y): b"same" for x in range(4) for y in range(4)}
    tiles[(0, 0, 0)] = b"root"
    tiles[(1, 1, 0)] = b"other"
    path, detail = _archive(tmp_path, dict(reversed(tiles.items())))  # any order in
    assert detail["tiles"] == 18 and detail["unique"] == 3
    assert detail["entries"] < detail["tiles"]  # runs of the same tile collapse
    for key, data in tiles.items():
        assert terrain.read_tile(path, *key) == data
    assert terrain.read_tile(path, 1, 0, 0) is None
    info = webgen.pmtiles_info(path)
    assert info["tile_type"] == "png" and (info["min_zoom"], info["max_zoom"]) == (0, 2)
    assert info["addressed_tiles"] == 18 and info["clustered"]
    assert info["metadata"] == {"attribution": "test"}
    assert info["bounds"] == [17.0, 59.0, 18.0, 60.0]


def test_writer_adds_leaf_directories_for_big_archives(tmp_path):
    z = 10
    rng = np.random.default_rng(2)
    cells = rng.choice((1 << z) ** 2, 30_000, replace=False)
    tiles = {
        (z, int(c) % (1 << z), int(c) >> z): rng.bytes(int(rng.integers(1, 40))) + bytes([i % 251])
        for i, c in enumerate(cells)
    }
    path, detail = _archive(tmp_path, tiles)
    assert detail["leaves"]
    for key in list(tiles)[::997]:
        assert terrain.read_tile(path, *key) == tiles[key]
    missing = next((z, x, 0) for x in range(1 << z) if (z, x, 0) not in tiles)
    assert terrain.read_tile(path, *missing) is None


def test_build_renders_the_source_slope(tmp_path):
    src = {(72, 5): _square_zip(tmp_path / "72_5.zip", _patch())}
    lon, lat = Transformer.from_crs(3006, 4326, always_xy=True).transform(E0 + 1000, N0 + 1000)
    bounds = (lon - 0.005, lat - 0.003, lon + 0.005, lat + 0.003)
    dest = tmp_path / "terrain.pmtiles"
    detail = terrain.build(src, bounds, dest, max_zoom=12, log=lambda m: None)
    assert detail["tiles"] >= 13  # at least one tile per zoom 0–12
    info = webgen.pmtiles_info(dest)
    assert info["tile_type"] == "webp" and info["max_zoom"] == 12
    assert info["metadata"]["encoding"] == "mapbox"
    assert "Markhöjdmodell" in info["metadata"]["attribution"]
    # The tile over the patch centre carries the slope's height there.
    x, y, *_ = terrain.tile_range(12, (lon, lat, lon, lat))
    h = terrain.decode_rgb(terrain.decode_image(terrain.read_tile(dest, 12, x, y)), "mapbox")
    left, bottom, right, top = terrain.mercator_bounds(12, x, y)
    mx, my = Transformer.from_crs(4326, 3857, always_xy=True).transform(lon, lat)
    col = int((mx - left) / (right - left) * terrain.TILE)
    row = int((top - my) / (top - bottom) * terrain.TILE)
    assert h[row, col] == pytest.approx(_slope(E0 + 1000, N0 + 1000), abs=2)
