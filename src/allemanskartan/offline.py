"""Offline map regions: a fixed layout of rectangular regions and the tiles inside them.

The base map is split into regions of about equal size (allemanskartan.se ADR-0003). Each
region is a rectangle, and splitter's tiles are laid out inside the regions so that no tile
crosses a region edge. A region file is then mkgmap's `gmapsupp` step over its own tiles.

The layout is computed once from splitter's `densities-out.txt` (node counts per grid cell)
and kept in the repository (`layout/`), so the regions stay the same from one delivery to
the next. splitter takes the tiles through `--split-file`.

The Montana 700 draws about 200 tiles at most (#234), and mkgmap ends a tile's RGN subfile at
16 MB. With the sizes from a built map the tiles are therefore laid out by RGN bytes, which
needs fewer tiles than node counts do.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from unicodedata import normalize

import numpy as np

RESOLUTION = 13  # splitter's default --resolution, the grid of densities-out.txt
SHIFT = 24 - RESOLUTION
CELL = 1 << SHIFT  # Garmin map units per grid cell (about 0.044°)
# splitter's density grid starts at its world bounds rounded to the grid:
# longitude −180° and latitude −85.0511° (the Mercator limit).
ORIGIN_X = -(1 << 23) >> SHIFT
ORIGIN_Y = -1935
MAP_UNIT = 360 / 2**24  # degrees per map unit
MAX_RGN = 13_500_000  # leaves room for new data below mkgmap's limit of 16,777,215 bytes

Rect = tuple[int, int, int, int]  # y0, y1, x0, x1 in grid cells, end exclusive


def read_densities(path: Path) -> tuple[np.ndarray, int, int]:
    """splitter's density map → (node counts [y, x], x of column 0, y of row 0) in cells."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split(",")
        if len(parts) == 3:
            rows.append([int(p) for p in parts])
    if not rows:
        raise ValueError(f"{path}: no density cells")
    a = np.asarray(rows)
    x0, y0 = a[:, 0].min(), a[:, 1].min()
    grid = np.zeros((a[:, 1].max() - y0 + 1, a[:, 0].max() - x0 + 1), dtype=np.int64)
    grid[a[:, 1] - y0, a[:, 0] - x0] = a[:, 2]
    return grid, int(x0), int(y0)


@dataclass(frozen=True)
class Layout:
    grid: np.ndarray
    x0: int
    y0: int

    def nodes(self, r: Rect) -> int:
        y0, y1, x0, x1 = r
        return int(self.grid[y0:y1, x0:x1].sum())

    def trim(self, r: Rect) -> Rect:
        """The smallest rectangle inside r that holds all of r's nodes."""
        y0, y1, x0, x1 = r
        g = self.grid[y0:y1, x0:x1]
        ys, xs = np.nonzero(g.sum(1))[0], np.nonzero(g.sum(0))[0]
        if not len(ys):
            return r
        return (y0 + ys[0], y0 + ys[-1] + 1, x0 + xs[0], x0 + xs[-1] + 1)

    def lat(self, y: float) -> float:
        return (y + self.y0 + ORIGIN_Y) * CELL * MAP_UNIT

    def lon(self, x: float) -> float:
        return (x + self.x0 + ORIGIN_X) * CELL * MAP_UNIT

    def units(self, r: Rect) -> tuple[int, int, int, int]:
        """min lat, min lon, max lat, max lon in map units (areas.list order)."""
        y0, y1, x0, x1 = r
        oy, ox = self.y0 + ORIGIN_Y, self.x0 + ORIGIN_X
        return ((y0 + oy) * CELL, (x0 + ox) * CELL, (y1 + oy) * CELL, (x1 + ox) * CELL)

    def degrees(self, r: Rect) -> list[float]:
        """lon_min, lat_min, lon_max, lat_max (WGS84)."""
        y0, y1, x0, x1 = r
        return [round(v, 6) for v in (self.lon(x0), self.lat(y0), self.lon(x1), self.lat(y1))]

    def aspect(self, r: Rect) -> float:
        y0, y1, x0, x1 = self.trim(r)
        w = (x1 - x0) * math.cos(math.radians(self.lat((y0 + y1) / 2)))
        h = y1 - y0
        return max(w / h, h / w)

    def _cut(self, r: Rect, share: float, across_x: bool) -> tuple[Rect, Rect]:
        y0, y1, x0, x1 = r
        g = self.grid[y0:y1, x0:x1]
        profile = g.sum(0) if across_x else g.sum(1)
        cum = np.cumsum(profile)
        cut = int(np.searchsorted(cum, cum[-1] * share)) + 1
        cut = max(1, min(cut, len(profile) - 1))
        if across_x:
            return (y0, y1, x0, x0 + cut), (y0, y1, x0 + cut, x1)
        return (y0, y0 + cut, x0, x1), (y0 + cut, y1, x0, x1)

    def regions(self, r: Rect, k: int) -> list[Rect]:
        """k rectangles with about the same number of nodes, as square as the cuts allow.

        Every cut is a straight line across the whole rectangle, so the regions tile r.
        """
        if k == 1:
            return [r]
        t = self.trim(r)
        best = None
        for k1 in range(1, k):
            for across_x in (True, False):
                if (t[1] - t[0] if not across_x else t[3] - t[2]) < 2:
                    continue
                a, b = self._cut(t, k1 / k, across_x)
                score = max(self.aspect(a) ** (1 / k1), self.aspect(b) ** (1 / (k - k1)))
                if best is None or score < best[0]:
                    best = (score, k1, across_x)
        if best is None:
            raise ValueError("a region is too small to split further")
        _, k1, across_x = best
        # Cut the untrimmed rectangle at the position chosen on the trimmed one.
        ta, _ = self._cut(t, k1 / k, across_x)
        if across_x:
            a, b = (r[0], r[1], r[2], ta[3]), (r[0], r[1], ta[3], r[3])
        else:
            a, b = (r[0], ta[1], r[2], r[3]), (ta[1], r[1], r[2], r[3])
        return self.regions(a, k1) + self.regions(b, k - k1)

    def _shape(self, r: Rect) -> float:
        y0, y1, x0, x1 = r
        w = (x1 - x0) * math.cos(math.radians(self.lat((y0 + y1) / 2)))
        return max(w / (y1 - y0), (y1 - y0) / w)

    def tiles(self, r: Rect, max_nodes: int) -> list[Rect]:
        """Split a region into few tiles of at most max_nodes nodes each.

        The tiles cover the whole region, empty corners included, so that nodes a later
        delivery adds there still land in a tile. Each cut is placed where the two parts
        need no more tiles than the whole does, as square as possible.
        """
        n = self.nodes(r)
        k = math.ceil(n / max_nodes)
        if k <= 1:
            return [r]
        y0, y1, x0, x1 = r
        best = None
        for across_x in (True, False):
            profile = self.grid[y0:y1, x0:x1].sum(0 if across_x else 1)
            cum = np.cumsum(profile)
            for cut in range(1, len(profile)):
                na = int(cum[cut - 1])
                ka, kb = math.ceil(na / max_nodes), math.ceil((n - na) / max_nodes)
                if ka + kb > k or min(ka, kb) < max(1, k // 4):
                    continue
                if across_x:
                    a, b = (y0, y1, x0, x0 + cut), (y0, y1, x0 + cut, x1)
                else:
                    a, b = (y0, y0 + cut, x0, x1), (y0 + cut, y1, x0, x1)
                score = max(self._shape(a), self._shape(b))
                if best is None or score < best[0]:
                    best = (score, a, b)
        if best is None:  # no cut keeps the count: halve the longer side
            w = (x1 - x0) * math.cos(math.radians(self.lat((y0 + y1) / 2)))
            across_x = w >= y1 - y0
            if (x1 - x0 if across_x else y1 - y0) < 2:
                raise ValueError(f"one grid cell holds more than {max_nodes} nodes")
            a, b = self._cut(r, 0.5, across_x)
        else:
            _, a, b = best
        return self.tiles(a, max_nodes) + self.tiles(b, max_nodes)


def rgn_bytes(img: Path) -> dict[int, int]:
    """Tile number → size of its RGN subfile, from the directory of a Garmin .img."""
    sizes = {}
    with img.open("rb") as f:
        f.seek(0x400)
        while (entry := f.read(512)) and entry[0] == 1:
            name, part = entry[1:9].decode("latin-1"), int.from_bytes(entry[16:18], "little")
            if entry[9:12] == b"RGN" and part == 0 and name.isdigit():
                sizes[int(name)] = int.from_bytes(entry[12:16], "little")
    if not sizes:
        raise ValueError(f"{img}: no map tiles")
    return sizes


def weigh(lay: Layout, layout_dir: Path, sizes: dict[int, int]) -> Layout:
    """Bytes instead of nodes: the size of each tile in layout_dir, shared out by nodes."""
    grid = np.zeros(lay.grid.shape)
    tiles = read_areas(layout_dir)
    if tiles.keys() != sizes.keys():
        raise ValueError(f"the map was not built with the tiles of {layout_dir}")
    for n, (lat0, lon0, lat1, lon1) in tiles.items():
        y0, y1 = (max(v // CELL - lay.y0 - ORIGIN_Y, 0) for v in (lat0, lat1))
        x0, x1 = (max(v // CELL - lay.x0 - ORIGIN_X, 0) for v in (lon0, lon1))
        part = lay.grid[y0:y1, x0:x1]
        grid[y0:y1, x0:x1] = part * (sizes[n] / max(part.sum(), 1))
    return Layout(grid.astype(np.int64), lay.x0, lay.y0)


def make_layout(
    densities: Path,
    out_dir: Path,
    regions: int,
    max_nodes: int,
    mapid: int,
    names: dict[str, str] | None = None,
    sizes: dict[int, int] | None = None,
    max_rgn: int = MAX_RGN,
) -> dict:
    """Write `areas.list` (splitter --split-file) and `regions.json` to out_dir.

    With `sizes`, from a map built with the layout now in out_dir, a tile holds at most
    max_rgn bytes of RGN instead of max_nodes nodes. The regions do not depend on it.
    """
    grid, x0, y0 = read_densities(densities)
    lay = Layout(grid, x0, y0)
    whole: Rect = (0, grid.shape[0], 0, grid.shape[1])
    rects = lay.regions(whole, regions)
    content, limit = (weigh(lay, out_dir, sizes), max_rgn) if sizes else (lay, max_nodes)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = ["# Tiles for splitter --split-file, written by `allemanskartan layout`", "#"]
    entries = []
    next_id = mapid
    for n, rect in enumerate(rects, 1):
        ids = []
        for tile in content.tiles(rect, limit):
            a, b, c, d = lay.units(tile)
            lines.append(f"{next_id}: {a},{b} to {c},{d}")
            lines.append(
                f"#       : {lay.lat(tile[0]):.6f},{lay.lon(tile[2]):.6f} to "
                f"{lay.lat(tile[1]):.6f},{lay.lon(tile[3]):.6f}"
            )
            ids.append(next_id)
            next_id += 1
        entries.append(
            {
                "id": f"{n:02d}",
                "name": (names or {}).get(f"{n:02d}", ""),
                "bounds": lay.degrees(rect),
                "extent": lay.degrees(lay.trim(rect)),
                "nodes": lay.nodes(rect),
                "tiles": ids,
            }
        )
    (out_dir / "areas.list").write_text("\n".join(lines) + "\n", encoding="utf-8")
    layout = {
        "max_rgn" if sizes else "max_nodes": limit,
        "resolution": RESOLUTION,
        "regions": entries,
    }
    (out_dir / "regions.json").write_text(
        json.dumps(layout, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return layout


AREA_LINE = re.compile(r"^(\d{8}):\s*(-?\d+),(-?\d+)\s+to\s+(-?\d+),(-?\d+)\s*$")


def read_areas(layout_dir: Path) -> dict[int, tuple[int, int, int, int]]:
    """Tile number → min lat, min lon, max lat, max lon in map units, from `areas.list`."""
    lines = (layout_dir / "areas.list").read_text(encoding="utf-8").splitlines()
    found = [list(map(int, m.groups())) for line in lines if (m := AREA_LINE.match(line))]
    return {n: tuple(rect) for n, *rect in found}


def read_regions(layout_dir: Path) -> list[dict]:
    """The regions of a layout, with the tile numbers checked against `areas.list`."""
    data = json.loads((layout_dir / "regions.json").read_text(encoding="utf-8"))
    listed = read_areas(layout_dir).keys()
    used = [t for r in data["regions"] for t in r["tiles"]]
    if len(used) != len(set(used)) or set(used) != listed:
        raise ValueError(f"{layout_dir}: regions.json and areas.list disagree on the tiles")
    return data["regions"]


def filename(region: dict) -> str:
    """`allemanskartan-<id>-<name>.img`, the name folded to ASCII."""
    words = re.sub(r"[^\w]+", " ", (region.get("name") or "").casefold())
    text = normalize("NFKD", words)
    slug = re.sub(r"[^a-z0-9]+", "-", text.encode("ascii", "ignore").decode()).strip("-")
    return f"allemanskartan-{region['id']}{'-' + slug if slug else ''}.img"


def topo50_date(gpkg_dir: Path) -> str | None:
    """The newest `last_change` in the Topografi 50 GeoPackages: the delivery's data date."""
    dates = []
    for g in sorted(gpkg_dir.glob("*.gpkg")):
        if g.name.startswith("._"):
            continue
        with sqlite3.connect(f"file:{g}?mode=ro", uri=True) as c:
            row = c.execute("SELECT max(last_change) FROM gpkg_contents").fetchone()
            if row and row[0]:
                dates.append(row[0])
    return max(dates)[:10] if dates else None


DESCRIPTION_LIMIT = 50  # mkgmap's limit for --description


def description(prefix: str, name: str) -> str:
    """The map's name on the device: the prefix and the name, cut if too long.

    The name is cut at a comma first, then at a word; the prefix (product, version and
    region number, #184) is never cut, so two builds stay apart however long the name is.
    """
    if len(prefix) > DESCRIPTION_LIMIT:
        raise ValueError(f"description prefix over {DESCRIPTION_LIMIT} characters: {prefix!r}")
    name = name.strip()
    room = DESCRIPTION_LIMIT - len(prefix) - 1
    while len(name) > room and ", " in name:
        name = name.rsplit(", ", 1)[0]
    while len(name) > room and " " in name:
        name = name.rsplit(" ", 1)[0]
    if len(name) > room:
        name = ""
    return f"{prefix} {name}".strip()
