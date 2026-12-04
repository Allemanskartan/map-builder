"""Write the area outside Sweden for the website, as a small GeoJSON (ADR-0012).

Two polygons of the world with a hole:
  border  the hole is Sweden in Topografi 1M (its "Ej karterat område"), for zoom 0-7
  sheets  the hole is the 10 km map sheets that Topografi 100 covers, for zoom 8 and up; between
          the sheets' edge and the border the tiles have "Ej karterat område" of their own

Usage: uv run python scripts/web_outside.py <Topografi 1M folder> <Topografi 100 folder> <out.json>
"""

import json
import sys
from pathlib import Path

import numpy as np
import pyogrio.raw
import shapely
from pyproj import Transformer

WORLD = shapely.box(-30, 40, 65, 80)
SHEET = 10_000  # m
OVERLAP = 15  # m: a sheet edge is a straight line here but not in the tiles
BORDER_TOLERANCE = 150  # m, half a pixel at zoom 8 in Sweden
UNMAPPED = 2648


def _read(folder: Path, where: str | None) -> np.ndarray:
    path = folder / "mark_sverige.gpkg"
    return shapely.from_wkb(pyogrio.raw.read(path, layer="mark", columns=[], where=where)[2])


def border(folder: Path) -> shapely.Geometry:
    """Sweden with its territorial sea: the hole in the biggest unmapped area."""
    parts = shapely.get_parts(_read(folder, f"objekttypnr = {UNMAPPED}"))
    biggest = max(parts, key=lambda p: p.area)
    hole = max((shapely.Polygon(r) for r in biggest.interiors), key=lambda p: p.area)
    return hole.simplify(BORDER_TOLERANCE)


def sheets(folder: Path) -> shapely.Geometry:
    """The map sheets with land cover, a little smaller than they are."""
    tree = shapely.STRtree(_read(folder, None))
    x0, y0, x1, y1 = shapely.total_bounds(tree.geometries)
    xs = np.arange(x0 // SHEET, np.ceil(x1 / SHEET)) * SHEET
    ys = np.arange(y0 // SHEET, np.ceil(y1 / SHEET)) * SHEET
    x, y = (a.ravel() for a in np.meshgrid(xs, ys))
    cells = shapely.box(x, y, x + SHEET, y + SHEET)
    inner = shapely.box(x + 50, y + 50, x + SHEET - 50, y + SHEET - 50)
    used = np.unique(tree.query(inner, predicate="intersects")[0])
    return shapely.segmentize(
        shapely.union_all(cells[used]).buffer(-OVERLAP, join_style="mitre"), SHEET
    )


def main(topo1m: str, topo100: str, out: str) -> None:
    project = Transformer.from_crs(3006, 4326, always_xy=True).transform
    features = []
    for name, area in (("border", border(Path(topo1m))), ("sheets", sheets(Path(topo100)))):
        lonlat = shapely.transform(area, lambda c: np.column_stack(project(c[:, 0], c[:, 1])))
        outside = shapely.set_precision(WORLD.difference(lonlat), 1e-5)
        print(name, round(area.area / 1e6), "km2,", shapely.get_num_coordinates(outside), "points")
        features.append(
            {
                "type": "Feature",
                "properties": {"edge": name},
                "geometry": shapely.geometry.mapping(outside),
            }
        )
    data = {"type": "FeatureCollection", "features": features}
    text = json.dumps(data, separators=(",", ":"), default=list)
    Path(out).write_text(
        json.dumps(
            json.loads(text, parse_float=lambda f: round(float(f), 5)), separators=(",", ":")
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
