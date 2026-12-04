"""Prepare build-only overview data from the nationwide Topografi 100, 250 and 1M.

Topografi 100 and 250 give the land cover of the Garmin overview levels and the web's middle zooms.
Topografi 1M is only for the web: the whole map at zoom 0–7, with lines and names. So are the names,
contours, spot heights and trails of Topografi 250 for zoom 8–11.
"""

from pathlib import Path

import numpy as np
import pyogrio
import pyogrio.raw
import shapely
from pyproj import Transformer
from shapely.geometry import box

from .convert import BATCH_SIZE, ID_STRIDE, THEMES, OsmSink, _to_wgs84
from .region import Region
from .tags import feature_tags, read_columns

RESOLUTIONS = {100: 20, 250: 18}
LAYERS = ("mark", "sankmark")
# The towns of Topografi 250, for the web's low zooms (#155). Its text sizes rank the towns for a
# small scale; Topografi 50 gives Arjeplog the same size as Stockholm.
TOWNS = "textpunkt250"
TOWN_SCALE = 250
# The biggest size, 8, has seven towns, and at zoom 4–5 Uppsala and Västerås pushed out Stockholm.
METROPOLISES = {"Stockholm", "Göteborg", "Malmö"}
METROPOLIS_SIZE = "9"

# Topografi 1M (scale 1000) is written to a PBF of its own, because the Garmin map does not use it.
SMALL_SCALE = 1000
SMALL_SCALE_LINES = {  # theme file → layers
    "kommunikation": ("vaglinje", "ralstrafik", "farjeled"),
    "hydrografi": ("hydrolinje",),
    "administrativindelning": ("administrativ_grans",),
}
# Lines are cut this far outside the region, so that a border along its edge is kept: Topografi 1M
# draws it up to some hundred metres from where Topografi 50 has it.
SMALL_SCALE_MARGIN = 1000  # m
# "Ej karterat område" of Topografi 1M is a frame around Sweden with straight edges of up to
# 1,580 km and no points between the corners. A straight line in SWEREF 99 TM is a curve in
# longitude and latitude: drawn straight, the northern edge crossed the tip of Sweden, 9 km inside
# it, and Planetiler then dropped the hole (#155). With this much between the points the error is
# a few metres.
SMALL_SCALE_EDGE = 10_000  # m
SMALL_SCALE_NAMES = ("Hydrografi", "Terrängnamn")

# The rest of Topografi 250 for the web's middle zooms (#168). It has a PBF of its own too, so that
# the Garmin map gets the same input as before. The themes are optional.
MIDDLE_SCALE = 250
MIDDLE_SCALE_LAYERS = {  # theme file → layers
    "hojd": ("hojdlinje", "hojdpunkt"),
    "kommunikation": ("ovrig_vag",),
    "text": ("textpunkt",),
}
MIDDLE_SCALE_NAMES = ("Bebyggelse", "Hydrografi", "Terrängnamn")  # the towns are in write_polygons


def small_scale_files(folder: Path) -> list[Path]:
    """The theme files of Topografi 1M that the web uses."""
    return [folder / f"{theme}_sverige.gpkg" for theme in ("mark", *SMALL_SCALE_LINES, "text")]


def middle_scale_files(folder: Path) -> list[Path]:
    """The theme files of Topografi 250 that only the web uses, as far as they are there."""
    files = (folder / f"{theme}_sverige.gpkg" for theme in MIDDLE_SCALE_LAYERS)
    return [file for file in files if file.is_file()]


def text_file(source: Path) -> Path:
    """The text theme next to a scale's land-cover theme."""
    return source.with_name("text_sverige.gpkg")


def _read(path: Path, layer: str, region: Region, extent, where: str | None = None):
    """(geometry, columns, values) of the features of a layer that reach into the region."""
    meta, _, geometry, fields = pyogrio.raw.read(path, layer=layer, bbox=region.bbox, where=where)
    if meta["crs"] != "EPSG:3006":
        raise ValueError(f"{path}:{layer} must use SWEREF 99 TM (EPSG:3006)")
    names = list(meta["fields"])
    columns = read_columns(names)
    geometries = shapely.from_wkb(geometry)
    for i in shapely.intersects(geometries, extent).nonzero()[0]:
        values = (fields[names.index(c)][i] for c in columns)
        yield geometries[i], columns, tuple(None if v != v else v for v in values)  # NaN: no value


def _write_towns(path: Path, region: Region, extent, project, sink: OsmSink) -> None:
    for point, columns, row in _read(path, "textpunkt", region, extent, "textkategori = 'Tätort'"):
        tags = feature_tags(TOWNS, columns, row)
        if tags.get("name") in METROPOLISES:
            tags["lm:textstorleksklass"] = METROPOLIS_SIZE
        sink.point(*project.transform(point.x, point.y), tags)


def _polygons(geometry):
    if geometry is None or geometry.is_empty:
        return
    if geometry.geom_type == "Polygon":
        yield geometry
    elif geometry.geom_type in {"MultiPolygon", "GeometryCollection"}:
        for part in shapely.get_parts(geometry):
            yield from _polygons(part)


def _write_land_cover(
    path: Path, scale: int, region: Region, extent, project, sink: OsmSink, mapped
) -> int:
    """Write the land cover and wetland of one scale, clipped to the region; the polygon count."""
    count = 0
    for layer in LAYERS:
        tagged_layer = f"{layer}{scale}"
        with pyogrio.open_arrow(
            path,
            layer=layer,
            columns=["objekttypnr"],
            bbox=region.bbox,
            batch_size=BATCH_SIZE,
            use_pyarrow=True,
            IMMUTABLE="YES",
        ) as (meta, reader):
            if meta["crs"] != "EPSG:3006":
                raise ValueError(f"{path}:{layer} must use SWEREF 99 TM (EPSG:3006)")
            geom_column = meta["geometry_name"] or "wkb_geometry"
            for batch in reader:
                geom = shapely.from_wkb(batch.column(geom_column).to_numpy(zero_copy_only=False))
                clipped = shapely.intersection(shapely.make_valid(geom), extent)
                if scale == SMALL_SCALE:
                    clipped = shapely.segmentize(clipped, SMALL_SCALE_EDGE)
                for geometry, code in zip(
                    _to_wgs84(clipped, project),
                    batch.column("objekttypnr").to_pylist(),
                    strict=True,
                ):
                    for polygon in _polygons(geometry):
                        _check_mapped(path, layer, str(code), mapped[tagged_layer])
                        sink.polygon(
                            [shapely.get_coordinates(r) for r in shapely.get_rings(polygon)],
                            {"lm:l": tagged_layer, "lm:t": str(code)},
                        )
                        count += 1
    if not count:
        raise ValueError(f"{path} has no overview polygons in {region.id}")
    return count


def _check_mapped(path: Path, layer: str, code: str, codes: set[str]) -> None:
    if code not in codes:
        raise ValueError(f"{path}:{layer} has unmapped object type {code}")


def write_polygons(
    sources: dict[int, Path], region: Region, dest: Path, mapped: dict[str, set[str]]
) -> dict[int, int]:
    """Append a separate PBF to the base-map inputs, without changing the Topografi 50 cache."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    project = Transformer.from_crs(3006, 4326, always_xy=True)
    extent = region.geometry if region.geometry is not None else box(*region.bbox)
    sink = OsmSink(dest, (len(THEMES) + 1) * ID_STRIDE, project.transform_bounds(*region.bbox))
    counts = {}
    try:
        for scale, path in sources.items():
            counts[scale] = _write_land_cover(path, scale, region, extent, project, sink, mapped)
            if scale == TOWN_SCALE and text_file(path).is_file():
                _write_towns(text_file(path), region, extent, project, sink)
    finally:
        sink.close()
    return counts


def _write_line(geometry, extent, tags: dict[str, str], project, sink: OsmSink) -> int:
    """Write the parts of a line inside the extent; how many there are."""
    cut = shapely.intersection(shapely.force_2d(geometry), extent)
    parts = shapely.get_parts(_to_wgs84(np.array([cut]), project)[0])
    lines = [p for p in parts if p.geom_type == "LineString"]  # not a point where it touches
    for line in lines:
        sink.way(shapely.get_coordinates(line), tags)
    return len(lines)


def write_small_scale(folder: Path, region: Region, dest: Path, mapped: dict[str, set[str]]) -> int:
    """Write Topografi 1M for the web's low zooms: land cover, lines and names; the object count."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    project = Transformer.from_crs(3006, 4326, always_xy=True)
    extent = region.geometry if region.geometry is not None else box(*region.bbox)
    near = shapely.buffer(extent, SMALL_SCALE_MARGIN)
    sink = OsmSink(dest, (len(THEMES) + 2) * ID_STRIDE, project.transform_bounds(*region.bbox))
    try:
        land = folder / "mark_sverige.gpkg"
        count = _write_land_cover(land, SMALL_SCALE, region, extent, project, sink, mapped)
        for theme, layers in SMALL_SCALE_LINES.items():
            path = folder / f"{theme}_sverige.gpkg"
            for layer in layers:
                tagged_layer = f"{layer}{SMALL_SCALE}"
                for geometry, columns, row in _read(path, layer, region, extent):
                    tags = feature_tags(tagged_layer, columns, row)
                    _check_mapped(path, layer, tags["lm:t"], mapped[tagged_layer])
                    count += _write_line(geometry, near, tags, project, sink)
        where = f"textkategori IN {SMALL_SCALE_NAMES}"
        path = folder / "text_sverige.gpkg"
        for point, columns, row in _read(path, "textpunkt", region, extent, where):
            tags = feature_tags(f"textpunkt{SMALL_SCALE}", columns, row)
            sink.point(*project.transform(point.x, point.y), tags)
            count += 1
    finally:
        sink.close()
    return count


def write_middle_scale(
    folder: Path, region: Region, dest: Path, mapped: dict[str, set[str]]
) -> int:
    """Write the names, contours, spot heights and trails of Topografi 250; the object count."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    project = Transformer.from_crs(3006, 4326, always_xy=True)
    extent = region.geometry if region.geometry is not None else box(*region.bbox)
    sink = OsmSink(dest, (len(THEMES) + 3) * ID_STRIDE, project.transform_bounds(*region.bbox))
    count = 0
    try:
        for path in middle_scale_files(folder):
            for layer in MIDDLE_SCALE_LAYERS[path.name.removesuffix("_sverige.gpkg")]:
                names = layer == "textpunkt"
                where = f"textkategori IN {MIDDLE_SCALE_NAMES}" if names else None
                tagged_layer = f"{layer}{MIDDLE_SCALE}"
                for geometry, columns, row in _read(path, layer, region, extent, where):
                    tags = feature_tags(tagged_layer, columns, row)
                    if not names:
                        _check_mapped(path, layer, tags["lm:t"], mapped[tagged_layer])
                    if shapely.get_dimensions(geometry) == 0:
                        for point in shapely.get_parts(geometry):
                            sink.point(*project.transform(point.x, point.y), tags)
                            count += 1
                    else:
                        count += _write_line(geometry, extent, tags, project, sink)
    finally:
        sink.close()
    return count
