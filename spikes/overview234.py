"""Build regional Garmin maps for #234 in a fresh directory."""

import argparse
import shutil
from dataclasses import replace
from pathlib import Path

import osmium
import shapely
from pyproj import Transformer

from allemanskartan import build, convert, overview, street_names, stylegen, tools
from allemanskartan.products import PRODUCTS
from allemanskartan.region import from_bbox


def towns(folder, minimum):
    import pyogrio.raw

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


def promote(source, dest, selected):
    project = Transformer.from_crs(4326, 3006, always_xy=True)
    with osmium.SimpleWriter(str(dest)) as writer:
        for obj in osmium.FileProcessor(str(source)):
            if obj.is_node() and obj.tags.get("lm:textkategori") == "Tätort":
                p = shapely.Point(*project.transform(obj.location.lon, obj.location.lat))
                if any(p.distance(q) < 1 for q in selected.get(obj.tags.get("name"), ())):
                    print("Selected", obj.tags.get("name"))
                    obj = obj.replace(tags={**dict(obj.tags), "lm:overview": "yes"})
            writer.add(obj)


def context(folder, region, dest):
    project = Transformer.from_crs(3006, 4326, always_xy=True)
    extent = shapely.box(*region.bbox)
    sink = convert.OsmSink(
        dest, (len(convert.THEMES) + 2) * convert.ID_STRIDE, project.transform_bounds(*region.bbox)
    )
    try:
        for lake, _, _ in overview._read(
            folder / "mark_sverige.gpkg", "mark", region, extent, "objekttypnr=2654"
        ):
            if lake.area < 10_000_000:
                continue
            cut = shapely.make_valid(lake).simplify(150).intersection(extent)
            for poly in overview._polygons(cut):
                wgs = shapely.transform(poly, project.transform, interleaved=False)
                sink.polygon(
                    [shapely.get_coordinates(r) for r in shapely.get_rings(wgs)],
                    {"lm:l": "mark1000", "lm:t": "2654"},
                )
        where = """objekttypnr IN (1801,1802,1803) OR
            (objekttypnr=1804 AND (vardvagnummer LIKE 'E%'
                OR CAST(vardvagnummer AS INTEGER) BETWEEN 1 AND 99))"""
        for road, columns, row in overview._read(
            folder / "kommunikation_sverige.gpkg", "vaglinje", region, extent, where
        ):
            tags = overview.feature_tags("vaglinje1000", columns, row)
            overview._write_line(
                road, extent, {"lm:l": "vaglinje1000", "lm:t": tags["lm:t"]}, project, sink
            )
    finally:
        sink.close()


def adjust(rules, mode):
    for r in rules:
        # Keep the ranked towns as pan targets, but no styled lines or areas.
        if mode == "minimal" and r.kind in ("polygon", "line") and r.resolution in ("14", "16"):
            r = replace(r, resolution="18")
        if mode != "control" and r.layer == "textpunkt" and r.type in ("0x0400", "0x0800"):
            yield replace(r, condition=r.condition + " & lm:overview=yes", resolution="15")
            r = replace(r, resolution="18")
        if mode in ("water", "roads") and r.layer == "mark1000" and r.t == "2654":
            r = replace(r, kind="polygon", resolution="16-16")
        if mode == "roads":
            if r.layer == "vaglinje" and r.t in ("1801", "1802"):
                r = replace(r, resolution="18")
            if r.layer == "vaglinje1000" and r.t in ("1801", "1802", "1803", "1804"):
                r = replace(r, kind="line", resolution="16-16")
        yield r


def variants(args, region, inputs):
    base = PRODUCTS["topo50"]
    rules = stylegen.load(base.style_dir / "mapping.csv")
    mapped = {
        layer: {r.t for r in rules if r.layer == layer} for layer in ("mark250", "sankmark250")
    }
    extra = args.out / "250.osm.pbf"
    overview.write_polygons({250: args.topo250 / "mark_sverige.gpkg"}, region, extra, mapped)
    inputs.append(extra)
    selected = match(towns(args.topo50, 0), towns(args.topo250, 6))
    print("National matches", len(selected))
    text = next(p for p in inputs if p.name == "text.osm.pbf")
    tagged = args.out / "ranked.osm.pbf"
    promote(text, tagged, selected)
    inputs[inputs.index(text)] = tagged
    one = args.out / "1m.osm.pbf"
    context(args.topo1m, region, one)
    inputs.append(one)
    java = tools.find_java()
    # Split once. Different filenames give mkgmap distinct IDs for identical PBFs.
    shared = args.out / "shared"
    build.split(java, inputs, shared, base, 6, 1_600_000)
    originals = sorted(shared.glob("*.osm.pbf"))
    if not 0 < len(originals) < 10000:
        raise ValueError(f"Unexpected tile count: {len(originals)}")
    modes = (("control", 5762), ("towns", 5763), ("water", 5764), ("roads", 5765))
    if args.pan:
        modes = (("control", 5766), ("roads", 5767), ("minimal", 5768))
    for mode, fid in modes:
        print("Building", mode)
        product = replace(
            base,
            name=f"AK234 {mode}",
            family_id=fid,
            mapid_base=fid * 10000 + 1,
            sources=f"{base.sources}, {street_names.COPYRIGHT}",
        )
        work = args.out / mode
        tile_dir = work / "tiles"
        tile_dir.mkdir(parents=True)
        for i, original in enumerate(originals):
            (tile_dir / f"{product.mapid_base + i}.osm.pbf").hardlink_to(original)
        files = stylegen.generated_files(
            base.style_dir, fid, base.levels, overview_resolutions=(18,)
        )
        changed = list(adjust(rules, mode))
        for kind in ("point", "line", "polygon"):
            current = (
                stylegen._replace_polygon_levels(changed, (18,)) if kind == "polygon" else changed
            )
            files[kind + "s"] = stylegen.render_rules(current, kind)
        build._write_style(work / "style", files)
        tiles = sorted((work / "tiles").glob("*.osm.pbf"))
        build.compile_img(java, tiles, work / "style", work / "img", product, 6, "4g")
        shutil.copyfile(work / "img/gmapsupp.img", args.out / f"ak234-{mode}.img")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("topo50", "topo250", "topo1m", "nvdb", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--pan", action="store_true", help="Build control, roads and minimal")
    parser.add_argument("--bbox", required=True)
    args = parser.parse_args()
    region = from_bbox(args.bbox)
    args.out.mkdir(parents=True)
    source = args.out / "source"
    stats = convert.convert(args.topo50, region, source, 6, nvdb=street_names.sources(args.nvdb))
    inputs = [source / s.pbf for s in stats if s.nodes]
    variants(args, region, inputs)


if __name__ == "__main__":
    main()
