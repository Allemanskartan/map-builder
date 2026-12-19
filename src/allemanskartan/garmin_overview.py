"""Garmin resolution 16. Keep the web and the cached Topografi 50 PBFs untouched."""

import osmium
import pyogrio.raw
import shapely
from pyproj import Transformer

from . import convert, overview


def towns(folder, minimum):
    meta, _, geometry, fields = pyogrio.raw.read(
        folder / "text_sverige.gpkg",
        layer="textpunkt",
        columns=["textstrang"],
        where=f"textkategori='Tätort' AND textstorleksklass >= {minimum} "
        "AND (textdelnr IS NULL OR textdelnr NOT IN (2,3))",
    )
    if meta["crs"] != "EPSG:3006":
        raise ValueError(f"Expected SWEREF 99 TM in {folder}")
    return zip(fields[0], shapely.from_wkb(geometry), strict=True)


def match(detailed, ranked):
    """Match nationally before clipping, so a nearby label can lie outside the test box."""
    by_name = {}
    for name, point in detailed:
        by_name.setdefault(name, []).append(point)
    selected = {}
    for name, point in ranked:
        candidates = [p for p in by_name.get(name, ()) if p.distance(point) <= 6000]
        if len(candidates) == 1:
            selected.setdefault(name, []).append(candidates[0])
    return selected


def spaced(detailed, folder):
    """Give each higher class 25 km of space, including across the crop edge."""
    detailed = list(detailed)
    result = {}
    seen = []
    for rank in (8, 7, 6):
        group = match(detailed, towns(folder, rank))
        for name, points in group.items():
            for point in points:
                if all(point.distance(other) >= 25_000 for other in seen):
                    result.setdefault(name, []).append(point)
        seen = [point for points in result.values() for point in points]
    return result


def promote(source, dest, selected):
    project = Transformer.from_crs(4326, 3006, always_xy=True)
    count = 0
    with osmium.SimpleWriter(str(dest)) as writer:
        for obj in osmium.FileProcessor(str(source)):
            if obj.is_node() and obj.tags.get("lm:textkategori") == "Tätort":
                p = shapely.Point(*project.transform(obj.location.lon, obj.location.lat))
                if any(p.distance(q) < 1 for q in selected.get(obj.tags.get("name"), ())):
                    count += 1
                    obj = obj.replace(tags={**dict(obj.tags), "lm:overview": "yes"})
            writer.add(obj)
    return count


def context(folder, region, dest, forest=False):
    project = Transformer.from_crs(3006, 4326, always_xy=True)
    extent = region.geometry if region.geometry is not None else shapely.box(*region.bbox)
    sink = convert.OsmSink(
        dest, (len(convert.THEMES) + 2) * convert.ID_STRIDE, project.transform_bounds(*region.bbox)
    )
    count = 0
    try:
        layers = [("2654", 10_000_000, 150)]
        if forest:
            layers.append(("2650", 25_000_000, 350))
        for code, minimum, tolerance in layers:
            for area, _, _ in overview._read(
                folder / "mark_sverige.gpkg", "mark", region, extent, f"objekttypnr={code}"
            ):
                if area.area < minimum:
                    continue
                cut = shapely.make_valid(area).simplify(tolerance).intersection(extent)
                for poly in overview._polygons(cut):
                    wgs = shapely.transform(poly, project.transform, interleaved=False)
                    count += 1
                    sink.polygon(
                        [shapely.get_coordinates(r) for r in shapely.get_rings(wgs)],
                        {"lm:l": "mark1000", "lm:t": code},
                    )
        where = """objekttypnr IN (1801,1802,1803) OR
            (objekttypnr=1804 AND (vardvagnummer LIKE 'E%'
                OR CAST(vardvagnummer AS INTEGER) BETWEEN 1 AND 99))"""
        for road, columns, row in overview._read(
            folder / "kommunikation_sverige.gpkg", "vaglinje", region, extent, where
        ):
            tags = overview.feature_tags("vaglinje1000", columns, row)
            count += overview._write_line(
                road, extent, {"lm:l": "vaglinje1000", "lm:t": tags["lm:t"]}, project, sink
            )
    finally:
        sink.close()
    return count
