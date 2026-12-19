"""Build regional Garmin maps for #234 in a fresh directory."""

import argparse
import json
import shutil
from dataclasses import replace
from pathlib import Path

from allemanskartan import build, convert, overview, street_names, stylegen, tools
from allemanskartan.garmin_overview import context, match, promote, spaced, towns
from allemanskartan.products import PRODUCTS
from allemanskartan.region import from_bbox

# Independent TYP types so the original road widths survive at resolutions 18+.
PENS = {
    "1801": ("0x10e01", "4", "#B8392F"),
    "1802": ("0x10e01", "4", "#B8392F"),
    "1803": ("0x10e02", "3", "#CB5538"),
    "1804": ("0x10e03", "2", "#CD7547"),
}


def refine(rules, forest):
    for r in adjust(rules, "roads"):
        if r.layer == "vaglinje1000" and r.t in PENS:
            code, width, colour = PENS[r.t]
            r = replace(r, type=code, width=width, colour=colour, pattern="solid")
        if forest and r.layer == "mark1000" and r.t == "2650":
            r = replace(
                r,
                kind="polygon",
                type="0x10f09",
                resolution="16-16",
                colour="#DCEACC",
                order="1",
                pattern="solid",
            )
        yield r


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
    detailed = towns(args.topo50, 0)
    selected = (
        spaced(detailed, args.topo250)
        if args.refine_from
        else match(detailed, towns(args.topo250, 6))
    )
    print("National matches", len(selected))
    text = next(p for p in inputs if p.name == "text.osm.pbf")
    tagged = args.out / "ranked.osm.pbf"
    print("Selected", promote(text, tagged, selected))
    inputs[inputs.index(text)] = tagged
    one = args.out / "1m.osm.pbf"
    context(args.topo1m, region, one, forest=bool(args.refine_from))
    inputs.append(one)
    java = tools.find_java()
    # Split once. Different filenames give mkgmap distinct IDs for identical PBFs.
    shared = args.out / "shared"
    layout = args.refine_from / "shared/areas.list" if args.refine_from else None
    build.split(java, inputs, shared, base, 6, 1_600_000, split_file=layout)
    originals = sorted(shared.glob("*.osm.pbf"))
    if not 0 < len(originals) < 10000:
        raise ValueError(f"Unexpected tile count: {len(originals)}")
    modes = (("control", 5762), ("towns", 5763), ("water", 5764), ("roads", 5765))
    if args.pan:
        modes = (("control", 5766), ("roads", 5767), ("minimal", 5768))
    if args.refine_from:
        modes = (("clear", 5769), ("green", 5770))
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
        if args.refine_from:
            changed = list(refine(rules, mode == "green"))
            files[f"typ/{base.style}.txt"] = stylegen.render_typ(changed, fid)
        else:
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
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--refine-from", type=Path, help="Reuse the source and layout of a pan build"
    )
    modes.add_argument("--pan", action="store_true", help="Build control, roads and minimal")
    parser.add_argument("--bbox", required=True)
    args = parser.parse_args()
    region = from_bbox(args.bbox)
    args.out.mkdir(parents=True)
    source = args.out / "source"
    if args.refine_from:
        source = args.refine_from / "source"
        report = json.loads((source / "convert-report.json").read_text())
        if tuple(report["region"]["bbox_3006"]) != tuple(region.bbox):
            parser.error("Use the original pan bounding box")
        inputs = [source / t["pbf"] for t in report["themes"] if t["nodes"]]
    else:
        stats = convert.convert(
            args.topo50, region, source, 6, nvdb=street_names.sources(args.nvdb)
        )
        inputs = [source / s.pbf for s in stats if s.nodes]
    variants(args, region, inputs)


if __name__ == "__main__":
    main()
