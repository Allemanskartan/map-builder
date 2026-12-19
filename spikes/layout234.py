"""Tile layout for a national map within the Montana's limit of about 200 tiles (#234).

    layout234.py --base allemanskartan.img --densities densities-out.txt --out layout

Keeps the 12 offline regions of layout/sweden and gives every tile at most LIMIT bytes of
RGN, estimated from the subfile sizes of a map built with that layout and the node counts
splitter writes to densities-out.txt.
"""

import argparse
import json
import re
import runpy
from pathlib import Path

import numpy as np

from allemanskartan import offline

PRODUCTION = Path(__file__).resolve().parents[1] / "layout/sweden"
LIMIT = 13_500_000  # 16 MB is what RGN offsets can address
MAPID_BASE = 58450001


def rectangles(folder):
    """Tile number -> y0, x0, y1, x1 in map units."""
    text = (folder / "areas.list").read_text()
    found = re.findall(r"^(\d+): (-?\d+),(-?\d+) to (-?\d+),(-?\d+)", text, re.M)
    return {int(n): tuple(map(int, rect)) for n, *rect in found}


def weights(sizes, densities):
    """The RGN bytes of each production tile, shared out by node count per grid cell."""
    nodes, nx, ny = offline.read_densities(densities)
    nx, ny = nx + offline.ORIGIN_X, ny + offline.ORIGIN_Y
    cells = {n: [v // offline.CELL for v in r] for n, r in rectangles(PRODUCTION).items()}
    y0 = min(r[0] for r in cells.values())
    x0 = min(r[1] for r in cells.values())
    shape = max(r[2] for r in cells.values()) - y0, max(r[3] for r in cells.values()) - x0
    grid = np.zeros(shape)
    height, width = min(shape[0], ny - y0 + len(nodes)), min(shape[1], nx - x0 + nodes.shape[1])
    grid[ny - y0 : height, nx - x0 : width] = nodes[: height - ny + y0, : width - nx + x0]
    for n, (a, b, c, d) in cells.items():
        part = grid[a - y0 : c - y0, b - x0 : d - x0]
        part *= sizes[n] / max(part.sum(), 1)
    return offline.Layout(grid.astype(np.int64), x0 - offline.ORIGIN_X, y0 - offline.ORIGIN_Y)


def make(sizes, densities, limit=LIMIT):
    """(areas.list, regions.json) with the production regions and fewer tiles."""
    lay = weights(sizes, densities)
    production = rectangles(PRODUCTION)
    ox, oy = lay.x0 + offline.ORIGIN_X, lay.y0 + offline.ORIGIN_Y
    data = json.loads((PRODUCTION / "regions.json").read_text())
    lines, number = ["# Written by spikes/layout234.py", "#"], MAPID_BASE
    for region in data["regions"]:
        y0, x0, y1, x1 = zip(*(production[t] for t in region["tiles"]), strict=True)
        low_y, high_y = min(y0) // offline.CELL - oy, max(y1) // offline.CELL - oy
        low_x, high_x = min(x0) // offline.CELL - ox, max(x1) // offline.CELL - ox
        region["tiles"] = []
        region["estimated_rgn_mb"] = []
        for tile in lay.tiles((low_y, high_y, low_x, high_x), limit):
            a, b, c, d = lay.units(tile)
            lines.append(f"{number}: {a},{b} to {c},{d}")
            region["tiles"].append(number)
            region["estimated_rgn_mb"].append(round(lay.nodes(tile) / 1e6, 1))
            number += 1
        region.pop("nodes")
    data.pop("max_nodes")
    return "\n".join(lines) + "\n", data


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--densities", type=Path, required=True, help="from splitter")
    parser.add_argument("--limit", type=int, default=LIMIT)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    tables = runpy.run_path(str(Path(__file__).with_name("detail243.py")))["tables"]
    sizes = {int(r["name"]): r["bytes"] for r in tables(args.base) if r["ext"] == "RGN"}
    areas, data = make(sizes, args.densities, args.limit)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "areas.list").write_text(areas)
    (args.out / "regions.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    mb = sorted(v for r in data["regions"] for v in r["estimated_rgn_mb"])
    print(f"{len(mb)} tiles, estimated RGN {mb[0]}–{mb[-1]} MB, median {mb[len(mb) // 2]}")


if __name__ == "__main__":
    main()
