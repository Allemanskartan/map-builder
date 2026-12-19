"""Isolate Garmin tile count from detail, routing and search in the #234 experiment."""

import argparse
import json
import re
import shutil
from collections import Counter
from dataclasses import replace
from pathlib import Path

import shapely
from pyproj import Transformer

from allemanskartan import build, convert, garmin_overview, overview, stylegen, tools
from allemanskartan.products import PRODUCTS
from allemanskartan.region import sweden
from allemanskartan.verify import decode

LAYOUT = Path(__file__).with_name("layout514")  # the layout of v0.9-v0.12
LEVELS = "0:24, 1:18, 2:16"


def areas(layout, coarse):
    """Union each region's tile bounds in integer map units, avoiding rounding."""
    tiles = {
        int(n): tuple(map(int, coords))
        for n, *coords in re.findall(
            r"^(\d+): (\d+),(\d+) to (\d+),(\d+)", (layout / "areas.list").read_text(), re.M
        )
    }
    if not tiles:
        raise ValueError("No tiles in layout")
    if not coarse:
        return list(tiles.values())
    result = []
    used = []
    for group in json.loads((layout / "regions.json").read_text())["regions"]:
        used.extend(group["tiles"])
        bounds = [tiles[i] for i in group["tiles"]]
        y, x, top, right = zip(*bounds, strict=True)
        rect = min(y), min(x), max(top), max(right)
        if sum((c - a) * (d - b) for a, b, c, d in bounds) != (rect[2] - rect[0]) * (
            rect[3] - rect[1]
        ):
            raise ValueError("Non-rectangular group")
        result.append(rect)
    if sorted(used) != sorted(tiles):
        raise ValueError("Incomplete layout")
    return result


def extra(args, reg, path):
    to_ll = Transformer.from_crs(3006, 4326, always_xy=True)
    extent = shapely.box(*reg.bbox)
    towns = garmin_overview.spaced(garmin_overview.towns(args.topo50, 0), args.topo250)
    sink = convert.OsmSink(path, convert.ID_STRIDE, to_ll.transform_bounds(*reg.bbox))
    try:
        for name, points in towns.items():
            for point in points:
                sink.point(*to_ll.transform(point.x, point.y), {"lm:l": "textpunkt", "name": name})
        for theme, layer, code in [
            ("mark", "mark", "2631"),
            ("naturvard", "skyddadnatur", "5603"),
            ("administrativindelning", "administrativ_grans", "1562"),
            ("norrapolcirkeln", "polcirkeln", "1881"),
        ]:
            tags = {"lm:l": layer, "lm:t": code}
            theme_path = args.topo1m / f"{theme}_sverige.gpkg"
            for geom, _, _ in overview._read(theme_path, layer, reg, extent, f"objekttypnr={code}"):
                if layer in ("mark", "skyddadnatur"):
                    for polygon in overview._polygons(
                        shapely.make_valid(geom).intersection(extent)
                    ):
                        ll = shapely.transform(
                            shapely.segmentize(polygon, 10000), to_ll.transform, interleaved=False
                        )
                        sink.polygon(
                            [shapely.get_coordinates(ring) for ring in shapely.get_rings(ll)], tags
                        )
                else:
                    overview._write_line(geom, extent, tags, to_ll, sink)
    finally:
        sink.close()
    return Counter({name: len(points) for name, points in towns.items()})


def styles(product):
    folder = product.style_dir
    files = stylegen.generated_files(folder, product.family_id, LEVELS, green=True)
    rules = stylegen.load(folder / "overview/mapping.csv")
    for rule in stylegen.load(folder / "mapping.csv"):
        if (rule.layer, rule.t) in {
            ("mark", "2631"),
            ("skyddadnatur", "5603"),
            ("administrativ_grans", "1562"),
            ("polcirkeln", "1881"),
        }:
            rules.append(replace(rule, resolution="16-16"))
        if rule.layer == "textpunkt" and rule.type == "0x0400":
            rules.append(replace(rule, condition="", resolution="16-16"))
    for kind in ("point", "line", "polygon"):
        files[kind + "s"] = stylegen.render_rules(rules, kind)
    files["relations"] = stylegen.render_relations(rules)
    return files


def check(img, towns):
    counts = Counter()
    labels = Counter()
    tiles = set()
    for feature in decode(img, tiles=True):
        props = feature["properties"]
        if feature["type"] == "Tile" or props["level"] != 2 or props.get("road"):
            raise ValueError(f"Unexpected detail or routing data: {props}")
        counts[props["type"]] += 1
        tiles.add(props["tile"])
        if props["kind"] == "point":
            labels[props["label"]] += 1
    print(img, len(tiles), counts)
    if (
        labels != towns
        or not {"0x3c", "0x28", "0x10f09", "0x10e01", "0x10e02", "0x10e03"} <= counts.keys()
    ):
        raise ValueError(f"Missing overview content: {towns - labels}, extra {labels - towns}")
    return len(tiles)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("topo50", "topo250", "topo1m", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    reg = sweden(args.topo50)
    inputs = [args.out / "green.osm.pbf", args.out / "extra.osm.pbf"]
    garmin_overview.context(args.topo1m, reg, inputs[0], forest=True)
    towns = extra(args, reg, inputs[1])
    java = tools.find_java()
    for coarse, fid in [(True, 5831), (False, 5832)]:
        bounds = areas(LAYOUT, coarse)
        name = f"AK234 Wide {len(bounds)}"
        product = replace(
            PRODUCTS["topo50"],
            name=name,
            family_id=fid,
            mapid_base=fid * 10000 + 1,
            levels=LEVELS,
            transparent=True,
            draw_priority=28,
        )
        work = args.out / str(fid)
        work.mkdir()
        split = work / "areas.list"
        split.write_text(
            "".join(
                f"{product.mapid_base + i}: {a},{b} to {c},{d}\n"
                for i, (a, b, c, d) in enumerate(bounds)
            )
        )
        print("Building", name)
        build.split(java, inputs[::-1], work / "tiles", product, 4, 1600000, split_file=split)
        tiles = sorted((work / "tiles").glob("*.osm.pbf"))
        build._write_style(work / "style", styles(product))
        build.compile_img(java, tiles, work / "style", work / "img", product, 4, "3g")
        img = work / "img/gmapsupp.img"
        if check(img, towns) != len(bounds):
            raise ValueError("Tile count changed")
        shutil.copyfile(img, args.out / f"ak234-wide-{len(bounds)}.img")


if __name__ == "__main__":
    main()
