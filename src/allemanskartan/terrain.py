"""Elevation as RGB tiles in terrain.pmtiles for MapLibre's hillshade (issue #148, ADR-0012).

The source is the same Markhöjdmodell grid 50+ squares as the device's terrain shading
(`dem.py`). Tiles are 256 px Web Mercator raster tiles, rendered at the maximum zoom by
bilinear reprojection of the 50 m SWEREF 99 TM grid, and averaged 2 x 2 for every lower zoom.
Cells without data (sea, neighbouring countries) are written as 0 m.

Heights are packed into RGB in one of MapLibre's raster-dem encodings:

- `mapbox`: h = -10000 + (R·65536 + G·256 + B) · 0.1
- `terrarium`: h = R·256 + G + B/256 - 32768

The archive is written here (PMTiles v3, spec: github.com/protomaps/PMTiles) so the pipeline
needs no extra package: identical tiles are stored once, and the directory gets leaf
directories when it does not fit in the first 16 KiB.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import struct
import tempfile
import warnings
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

import numpy as np
from pyproj import Transformer
from rasterio.transform import from_bounds, from_origin
from rasterio.warp import Resampling, reproject

from . import dem

TILE = 256
MAX_ZOOM = 11  # about 35–43 m per pixel in Sweden; the source grid is 50 m
WORLD = 20037508.342789244  # half the Web Mercator world width, m
ENCODINGS = ("mapbox", "terrarium")
FORMATS = {"webp": 4, "png": 2}  # PMTiles tile type
ATTRIBUTION = "Lantmäteriet Markhöjdmodell grid 50+ (CC0)"
ROOT_MAX = 16384 - 127  # the header and root directory fit in the first 16 KiB

_to_sweref = Transformer.from_crs(3857, 3006, always_xy=True)


# --- tile maths -------------------------------------------------------------------------


def tile_id(z: int, x: int, y: int) -> int:
    """PMTiles tile id: tiles of lower zooms first, then a Hilbert curve within a zoom."""
    acc = ((1 << (2 * z)) - 1) // 3
    s = 1 << (z - 1) if z else 0
    while s > 0:
        rx = 1 if x & s else 0
        ry = 1 if y & s else 0
        acc += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx:
                x, y = s - 1 - x, s - 1 - y
            x, y = y, x
        s >>= 1
    return acc


def mercator_bounds(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    size = 2 * WORLD / (1 << z)
    return -WORLD + x * size, WORLD - (y + 1) * size, -WORLD + (x + 1) * size, WORLD - y * size


def tile_range(z: int, bounds: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    """x0, y0, x1, y1 (inclusive) of the tiles at zoom z covering lon/lat bounds."""
    lon0, lat0, lon1, lat1 = bounds
    n = 1 << z

    def xy(lon, lat):
        x = (lon + 180) / 360 * n
        r = math.radians(lat)
        y = (1 - math.asinh(math.tan(r)) / math.pi) / 2 * n
        return min(n - 1, max(0, math.floor(x))), min(n - 1, max(0, math.floor(y)))

    x0, y0 = xy(lon0, lat1)
    x1, y1 = xy(lon1, lat0)
    return x0, y0, x1, y1


# --- elevation encoding -----------------------------------------------------------------


def encode_rgb(h: np.ndarray, encoding: str) -> np.ndarray:
    """Heights in metres (NaN = no data, written as 0 m) as a (3, H, W) uint8 array."""
    h = np.nan_to_num(h.astype(np.float64), nan=0.0)
    if encoding == "mapbox":
        v = np.clip(np.round((h + 10000) * 10), 0, (1 << 24) - 1).astype(np.uint32)
        return np.stack([(v >> 16) & 255, (v >> 8) & 255, v & 255]).astype(np.uint8)
    if encoding == "terrarium":
        v = np.clip(np.round((h + 32768) * 256), 0, (1 << 24) - 1).astype(np.uint32)
        return np.stack([(v >> 16) & 255, (v >> 8) & 255, v & 255]).astype(np.uint8)
    raise ValueError(f"unknown encoding {encoding!r}, expected one of {ENCODINGS}")


def decode_rgb(rgb: np.ndarray, encoding: str) -> np.ndarray:
    r, g, b = (c.astype(np.float64) for c in rgb)
    if encoding == "mapbox":
        return -10000 + (r * 65536 + g * 256 + b) * 0.1
    return r * 256 + g + b / 256 - 32768


def encode_image(rgb: np.ndarray, fmt: str) -> bytes:
    """Lossless WebP or PNG via GDAL (rasterio's bundled drivers)."""
    from rasterio.errors import NotGeoreferencedWarning
    from rasterio.io import MemoryFile

    options = {"lossless": True} if fmt == "webp" else {"zlevel": 9}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with MemoryFile() as mem:
            with mem.open(
                driver=fmt.upper(),
                width=rgb.shape[2],
                height=rgb.shape[1],
                count=3,
                dtype="uint8",
                **options,
            ) as ds:
                ds.write(rgb)
            return mem.read()


def downsample(children: list[np.ndarray | None]) -> np.ndarray | None:
    """One tile from its four children (NW, NE, SW, SE), the mean of each 2 x 2 block."""
    if all(c is None for c in children):
        return None
    big = np.full((2 * TILE, 2 * TILE), np.nan, dtype=np.float32)
    for i, c in enumerate(children):
        if c is not None:
            r, k = divmod(i, 2)
            big[r * TILE : (r + 1) * TILE, k * TILE : (k + 1) * TILE] = c
    blocks = big.reshape(TILE, 2, TILE, 2)
    valid = ~np.isnan(blocks)
    count = valid.sum(axis=(1, 3))
    total = np.where(valid, blocks, 0).sum(axis=(1, 3))
    out = np.full((TILE, TILE), np.nan, dtype=np.float32)
    has = count > 0
    out[has] = total[has] / count[has]
    return out


# --- rendering --------------------------------------------------------------------------


class Source:
    """The grid 50+ squares, read on demand and kept in a small cache."""

    def __init__(self, available: dict[dem.Square, Path], keep: int = 12):
        self.available = available
        self.keep = keep
        self._loaded: OrderedDict[dem.Square, np.ndarray] = OrderedDict()

    def square(self, s: dem.Square) -> np.ndarray:
        if s in self._loaded:
            self._loaded.move_to_end(s)
        else:
            self._loaded[s] = dem.bin_square(self.available[s], s).astype(np.float32)
            if len(self._loaded) > self.keep:
                self._loaded.popitem(last=False)
        return self._loaded[s]

    def render(self, z: int, x: int, y: int) -> np.ndarray | None:
        """Heights for one tile at full resolution, or None without any data."""
        mb = mercator_bounds(z, x, y)
        box = _to_sweref.transform_bounds(*mb, densify_pts=8)
        need = [s for s in dem.squares_for(box) if s in self.available]
        if not need:
            return None
        ns = [n for n, _ in need]
        es = [e for _, e in need]
        n0, n1, e0, e1 = min(ns), max(ns), min(es), max(es)
        mosaic = np.full(
            ((n1 - n0 + 1) * dem.CELLS, (e1 - e0 + 1) * dem.CELLS), np.nan, dtype=np.float32
        )
        for n, e in need:
            r = (n1 - n) * dem.CELLS
            c = (e - e0) * dem.CELLS
            mosaic[r : r + dem.CELLS, c : c + dem.CELLS] = self.square((n, e))
        out = np.full((TILE, TILE), np.nan, dtype=np.float32)
        reproject(
            source=mosaic,
            destination=out,
            src_transform=from_origin(e0 * dem.SQUARE, (n1 + 1) * dem.SQUARE, dem.CELL, dem.CELL),
            src_crs="EPSG:3006",
            src_nodata=np.nan,
            dst_transform=from_bounds(*mb, TILE, TILE),
            dst_crs="EPSG:3857",
            dst_nodata=np.nan,
            resampling=Resampling.bilinear,
            tolerance=0,  # an approximated transform leaves seams that hillshading shows
        )
        return None if np.isnan(out).all() else out


def tiles(
    source: Source,
    bounds: tuple[float, float, float, float],
    max_zoom: int,
    min_zoom: int = 0,
) -> Iterator[tuple[int, int, int, np.ndarray]]:
    """Every tile with data in lon/lat bounds, depth first so memory stays bounded."""
    ranges = {z: tile_range(z, bounds) for z in range(max_zoom + 1)}

    def inside(z, x, y):
        x0, y0, x1, y1 = ranges[z]
        return x0 <= x <= x1 and y0 <= y <= y1

    def visit(z, x, y, out):
        if not inside(z, x, y):
            return None
        if z == max_zoom:
            h = source.render(z, x, y)
        else:
            h = downsample(
                [visit(z + 1, 2 * x + dx, 2 * y + dy, out) for dy in (0, 1) for dx in (0, 1)]
            )
        if h is not None and z >= min_zoom:
            out.append((z, x, y, h))
        return h

    x0, y0, x1, y1 = ranges[0]
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            found: list = []
            visit(0, x, y, found)
            yield from found


# --- PMTiles v3 writer ------------------------------------------------------------------


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def serialize_directory(entries: list[tuple[int, int, int, int]]) -> bytes:
    """Entries (tile_id, offset, length, run_length) as a gzipped PMTiles directory."""
    buf = bytearray(_varint(len(entries)))
    last = 0
    for tid, *_ in entries:
        buf += _varint(tid - last)
        last = tid
    for *_, run in entries:
        buf += _varint(run)
    for _, _, length, _ in entries:
        buf += _varint(length)
    for i, (_, offset, _, _) in enumerate(entries):
        prev = entries[i - 1] if i else None
        if prev and offset == prev[1] + prev[2]:
            buf += _varint(0)
        else:
            buf += _varint(offset + 1)
    return gzip.compress(bytes(buf), mtime=0)


def _directories(entries: list[tuple[int, int, int, int]]) -> tuple[bytes, bytes]:
    """Root and leaf directories, with leaves only when the root alone is too big."""
    root = serialize_directory(entries)
    if len(root) <= ROOT_MAX:
        return root, b""
    size = 4096
    while True:
        leaves = bytearray()
        root_entries = []
        for i in range(0, len(entries), size):
            chunk = entries[i : i + size]
            leaf = serialize_directory(chunk)
            root_entries.append((chunk[0][0], len(leaves), len(leaf), 0))
            leaves += leaf
        root = serialize_directory(root_entries)
        if len(root) <= ROOT_MAX:
            return root, bytes(leaves)
        size = int(size * 1.2)


@dataclass
class Writer:
    """Collects tiles in any order and writes a clustered PMTiles v3 archive."""

    tile_type: int
    spool: BinaryIO = field(repr=False)  # temporary storage for tile data, owned by the caller
    _index: list[tuple[int, int, int]] = field(default_factory=list, repr=False)
    _seen: dict[bytes, tuple[int, int]] = field(default_factory=dict, repr=False)
    _size: int = 0
    zooms: set[int] = field(default_factory=set)

    def add(self, z: int, x: int, y: int, data: bytes) -> None:
        key = hashlib.sha256(data).digest()
        if key not in self._seen:
            self.spool.write(data)
            self._seen[key] = (self._size, len(data))
            self._size += len(data)
        offset, length = self._seen[key]
        self._index.append((tile_id(z, x, y), offset, length))
        self.zooms.add(z)

    def write(
        self,
        path: Path,
        bounds: tuple[float, float, float, float],
        metadata: dict,
    ) -> dict:
        """Write the archive; tile data is laid out in tile id order (clustered)."""
        self._index.sort()
        entries: list[list[int]] = []
        placed: dict[int, int] = {}  # spool offset → offset in the archive's tile data
        order: list[tuple[int, int, int]] = []  # (spool offset, length, new offset)
        data_size = 0
        for tid, spool_off, length in self._index:
            if spool_off not in placed:
                placed[spool_off] = data_size
                order.append((spool_off, length, data_size))
                data_size += length
            off = placed[spool_off]
            last = entries[-1] if entries else None
            if last and last[1] == off and last[0] + last[3] == tid:
                last[3] += 1
            else:
                entries.append([tid, off, length, 1])
        directory = [tuple(e) for e in entries]
        root, leaves = _directories(directory)
        meta = gzip.compress(json.dumps(metadata).encode(), mtime=0)
        root_off = 127
        meta_off = root_off + len(root)
        leaf_off = meta_off + len(meta)
        data_off = leaf_off + len(leaves)
        zooms = sorted(self.zooms) or [0]
        lon0, lat0, lon1, lat1 = bounds
        header = (
            b"PMTiles"
            + bytes([3])
            + struct.pack(
                "<11Q",
                root_off,
                len(root),
                meta_off,
                len(meta),
                leaf_off,
                len(leaves),
                data_off,
                data_size,
                len(self._index),
                len(entries),
                len(placed),
            )
            + bytes([1, 2, 1, self.tile_type, zooms[0], zooms[-1]])  # clustered, gzip, none
            + struct.pack("<4i", *(round(v * 1e7) for v in (lon0, lat0, lon1, lat1)))
            + bytes([max(zooms[0], min(zooms[-1], 10))])
            + struct.pack("<2i", round((lon0 + lon1) / 2 * 1e7), round((lat0 + lat1) / 2 * 1e7))
        )
        assert len(header) == 127
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        with tmp.open("wb") as f:
            f.write(header + root + meta + leaves)
            for spool_off, length, _ in order:
                self.spool.seek(spool_off)
                f.write(self.spool.read(length))
        tmp.replace(path)
        return {
            "tiles": len(self._index),
            "unique": len(placed),
            "entries": len(entries),
            "leaves": bool(leaves),
            "bytes": path.stat().st_size,
        }


def build(
    available: dict[dem.Square, Path],
    bounds: tuple[float, float, float, float],
    dest: Path,
    max_zoom: int = MAX_ZOOM,
    encoding: str = "mapbox",
    fmt: str = "webp",
    log: Callable[[str], None] = print,
) -> dict:
    """Render, encode and write terrain.pmtiles for lon/lat bounds."""
    if encoding not in ENCODINGS:
        raise ValueError(f"unknown encoding {encoding!r}")
    source = Source(available)
    with tempfile.TemporaryFile() as spool:
        writer = Writer(FORMATS[fmt], spool)
        for count, (z, x, y, h) in enumerate(tiles(source, bounds, max_zoom), 1):
            writer.add(z, x, y, encode_image(encode_rgb(h, encoding), fmt))
            if count % 1000 == 0:
                log(f"terrain: {count} tiles")
        metadata = {
            "name": "Allemanskartan terrain",
            "type": "baselayer",
            "format": fmt,
            "encoding": encoding,
            "tileSize": TILE,
            "attribution": ATTRIBUTION,
        }
        detail = writer.write(dest, bounds, metadata)
    return detail | {
        "max_zoom": max_zoom,
        "encoding": encoding,
        "format": fmt,
    }


# --- reading (tests and checks) ---------------------------------------------------------


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    n = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        n |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            return n, pos


def deserialize_directory(data: bytes) -> list[tuple[int, int, int, int]]:
    buf = gzip.decompress(data)
    count, pos = _read_varint(buf, 0)
    cols: list[list[int]] = []
    for _ in range(4):
        col = []
        for _ in range(count):
            v, pos = _read_varint(buf, pos)
            col.append(v)
        cols.append(col)
    ids, runs, lengths, offsets = cols
    out = []
    tid = 0
    for i in range(count):
        tid += ids[i]
        off = out[-1][1] + out[-1][2] if offsets[i] == 0 and i else offsets[i] - 1
        out.append((tid, off, lengths[i], runs[i]))
    return out


def read_tile(path: Path, z: int, x: int, y: int) -> bytes | None:
    """One tile's bytes from a PMTiles v3 archive written with gzip directories."""
    want = tile_id(z, x, y)
    with path.open("rb") as f:
        head = f.read(127)
        o = struct.unpack("<11Q", head[8:96])
        f.seek(o[0])
        entries = deserialize_directory(f.read(o[1]))
        for _ in range(4):
            hit = None
            for e in entries:
                if e[0] <= want:
                    hit = e
                else:
                    break
            if hit is None:
                return None
            tid, off, length, run = hit
            if run == 0:  # leaf directory
                f.seek(o[4] + off)
                entries = deserialize_directory(f.read(length))
                continue
            if want >= tid + run:
                return None
            f.seek(o[6] + off)
            return f.read(length)
    return None


def decode_image(data: bytes) -> np.ndarray:
    from rasterio.errors import NotGeoreferencedWarning
    from rasterio.io import MemoryFile

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with MemoryFile(data) as mem, mem.open() as ds:
            return ds.read()
