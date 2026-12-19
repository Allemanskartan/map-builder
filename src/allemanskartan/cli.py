"""allemanskartan: build Garmin .img maps from Lantmäteriet's Topografi 50."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, region, tools

NOT_YET: dict[str, str] = {}


def _add_region_args(p: argparse.ArgumentParser, multi: bool = False) -> None:
    g = p.add_mutually_exclusive_group(required=True)
    act = "append" if multi else "store"
    more = " (repeatable)" if multi else ""
    g.add_argument("--bbox", action=act, help=f"xmin,ymin,xmax,ymax in SWEREF 99 TM{more}")
    g.add_argument("--bbox-wgs84", action=act, help=f"lon_min,lat_min,lon_max,lat_max{more}")
    g.add_argument("--region", choices=["sweden"], help="named region")
    g.add_argument("--county", action=act, help=f"county name or SCB code{more}")
    g.add_argument("--municipality", action=act, help=f"municipality name or SCB code{more}")
    p.add_argument("--admin-index", type=Path, help="SCB digital boundaries ZIP for named regions")
    if multi:
        g.add_argument(
            "--area",
            action="append",
            choices=sorted(region.AREAS),
            help="named development area (repeatable)",
        )


def _regions_from_args(a: argparse.Namespace, gpkg_dir: Path, cache: Path) -> list[region.Region]:
    def as_list(v):
        return v if isinstance(v, list) else [v]

    if a.bbox:
        return [region.from_bbox(b) for b in as_list(a.bbox)]
    if a.bbox_wgs84:
        return [region.from_wgs84(b) for b in as_list(a.bbox_wgs84)]
    if getattr(a, "area", None):
        return [region.from_area(n) for n in a.area]
    if a.county or a.municipality:
        from .administrative import named_regions

        kind, names = ("county", a.county) if a.county else ("municipality", a.municipality)
        regions = named_regions(
            kind, as_list(names), gpkg_dir, a.admin_index or cache / "admin-index.zip"
        )
        for selected in regions:
            print(f"{selected.id}: {selected.boundary_source}", file=sys.stderr)
        return regions
    return [region.sweden(gpkg_dir)]


def _products(a: argparse.Namespace) -> list[str] | None:
    keys = a.products.split(",") if a.products else None
    if a.web:
        from .build import WEB_PRODUCTS
        from .products import DEFAULT_PRODUCTS

        base = keys or [*DEFAULT_PRODUCTS, *(["skoter-osm"] if a.osm else [])]
        web = [
            k
            for k in WEB_PRODUCTS
            if k != "foot-graph"
            and (k != "terrain" or a.dem_dir is not None)
            and (k != "car-graph" or a.nvdb_dir is not None)
        ]
        keys = [*base, *(k for k in web if k not in base)]
    return keys


def _prune(stages, a: argparse.Namespace) -> int:
    """`cache prune`: list what the rules remove, and remove it with --delete (#195)."""
    from datetime import datetime

    from .stage_cache import RECENT_S, CacheBusy

    if a.older_than is None and a.max_size is None:
        print("cache prune: give --older-than DAYS, --max-size GB or both", file=sys.stderr)
        return 2
    with stages.lease():
        plan = stages.plan_prune(
            older_than_s=None if a.older_than is None else a.older_than * 86400,
            max_bytes=None if a.max_size is None else int(a.max_size * 1e9),
        )
    for e in plan.remove:
        used = datetime.fromtimestamp(e.used).strftime("%Y-%m-%d %H:%M")
        what = "unfinished build" if e.stale else f"last used {used}"
        print(f"{e.stage}/{e.path.name[:12]}  {e.bytes / 1e6:10.1f} MB  {what}")
    gb = 1e9
    verb = "Removing" if a.delete else "Would remove"
    print(
        f"{verb} {len(plan.remove)} outputs, {plan.freed / gb:.1f} GB; "
        f"{len(plan.keep)} stay, {plan.kept / gb:.1f} GB."
    )
    if a.max_size is not None and plan.kept > a.max_size * gb:
        print(f"Outputs used in the last {RECENT_S // 3600} hours stay even above --max-size.")
    if not a.delete:
        if plan.remove:
            print("Nothing was removed. Run again with --delete to remove them.")
        return 0
    try:
        stages.prune(plan)
    except CacheBusy as e:
        print(f"cache prune: {e}; try again when it has finished", file=sys.stderr)
        return 1
    print(f"Removed → {stages.root}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="allemanskartan", description=__doc__)
    p.add_argument("--version", action="version", version=f"allemanskartan {__version__}")
    p.add_argument(
        "--cache",
        type=Path,
        help="cache folder (default $ALLEMANSKARTAN_CACHE or ~/.cache/allemanskartan)",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    delivery_cmd = sub.add_parser("delivery", help="inventory and check completed builds")
    actions = delivery_cmd.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create", help="write delivery.json from reports relative to ROOT")
    create.add_argument("root", type=Path)
    create.add_argument("reports", nargs="+", type=Path)
    create.add_argument("--revision", required=True, help="builder commit SHA")
    create.add_argument("--delivery", required=True, help="Topografi 50 delivery ID")
    create.add_argument("--topografi50", required=True, help="data date YYYY-MM-DD")
    check = actions.add_parser("verify", help="check all recorded files against delivery.json")
    check.add_argument("root", type=Path)
    compare = actions.add_parser("compare", help="report changes from an accepted delivery")
    compare.add_argument("baseline", type=Path)
    compare.add_argument("candidate", type=Path)
    compare.add_argument("--percent", type=float, default=5)

    t = sub.add_parser("tools", help="manage pinned external tools (mkgmap, splitter)")
    tsub = t.add_subparsers(dest="tools_cmd", required=True)
    tsub.add_parser("fetch", help="download and verify mkgmap and splitter")
    tsub.add_parser("path", help="print paths of java and the tool jars")

    u = sub.add_parser("unpack", help="S0: unpack a Topografi 50 delivery into the cache")
    u.add_argument("delivery", type=Path, help="folder with the theme zips (quote the path!)")

    cache_cmd = sub.add_parser("cache", help="inspect or clean cached build stages")
    cache_actions = cache_cmd.add_subparsers(dest="cache_action", required=True)
    cache_actions.add_parser("info", help="report stage entries and disk usage")
    cache_actions.add_parser(
        "clean", help="remove build outputs while keeping source data and tools"
    )
    pr = cache_actions.add_parser(
        "prune",
        help="remove old or least recently used build outputs (a dry run without --delete)",
    )
    pr.add_argument(
        "--older-than", type=float, metavar="DAYS", help="outputs not used for this many days"
    )
    pr.add_argument(
        "--max-size",
        type=float,
        metavar="GB",
        help="then the least recently used outputs until the rest fit in this size",
    )
    pr.add_argument("--delete", action="store_true", help="remove them (default: only list)")

    c = sub.add_parser("convert", help="S1: convert GeoPackages to OSM PBF for a region")
    _add_region_args(c)
    c.add_argument("--gpkg-dir", type=Path, help="GeoPackages (default: <cache>/gpkg)")
    c.add_argument("--out", type=Path, help="output folder (default: <cache>/pbf/<region>)")
    c.add_argument("--jobs", type=int, help="parallel themes (default: CPU count)")
    c.add_argument("--nvdb-dir", type=Path, help="NVDB GeoPackages for street names (Lastkajen)")

    b = sub.add_parser("build", help="S1–S3: build the Garmin maps for a region")
    _add_region_args(b, multi=True)
    b.add_argument(
        "--dev", action="store_true", help="development map: own family ids, files lm-dev-*.img"
    )
    b.add_argument("--gpkg-dir", type=Path, help="GeoPackages (default: <cache>/gpkg)")
    b.add_argument("--topo100-dir", type=Path, help="unpacked Topografi 100 nationwide GeoPackages")
    b.add_argument("--topo250-dir", type=Path, help="unpacked Topografi 250 nationwide GeoPackages")
    b.add_argument(
        "--topo1m-dir",
        type=Path,
        help="Topografi 1M for Garmin overview (with --topo250-dir) and web zooms 0-7",
    )
    b.add_argument(
        "--nvdb-dir",
        type=Path,
        help="unpacked Trafikverket NVDB GeoPackages (Lastkajen) for street names",
    )
    b.add_argument(
        "--dem-dir",
        type=Path,
        help="Lantmäteriet Markhöjdmodell grid 50+ folder (<N>_<E>.zip) for terrain shading",
    )
    b.add_argument("--out", type=Path, default=Path("dist"), help="output folder (default: dist)")
    b.add_argument(
        "--products",
        help="comma-separated: topo50, skoter, skoter-osm (adds skoter-osm with --osm by default);"
        " vector, terrain (needs --dem-dir), search (the search index), car-graph (car routing,"
        " needs --nvdb-dir), foot-graph (walk/bike, explicit only, needs --nvdb-dir)",
    )
    b.add_argument(
        "--web",
        action="store_true",
        help="also build the web tiles and search index in <out>/web (ADR-0012); "
        "terrain with --dem-dir, the car routing graph with --nvdb-dir",
    )
    b.add_argument("--osm", type=Path, help="local .osm or .osm.pbf extract for the OSM supplement")
    b.add_argument("--jobs", type=int, help="parallel jobs (default: CPU count)")
    b.add_argument("--java-mem", default="4g", help="Java heap for mkgmap (default 4g)")
    b.add_argument("--max-nodes", type=int, default=1_600_000, help="splitter --max-nodes")
    b.add_argument(
        "--layout",
        type=Path,
        help="offline-map layout folder (areas.list, regions.json): split the base map into"
        " these tiles and write one file per region to <out>/offline with manifest.json",
    )

    lay = sub.add_parser(
        "layout", help="compute the offline-map regions and their tiles from splitter's densities"
    )
    lay.add_argument("densities", type=Path, help="densities-out.txt from a Sweden split")
    lay.add_argument("--regions", type=int, default=12, help="number of regions (default 12)")
    lay.add_argument("--max-nodes", type=int, default=1_600_000, help="nodes per tile at most")
    lay.add_argument(
        "--base",
        type=Path,
        help="base map built with the layout now in --out: limit the tiles by their size in it"
        " instead of --max-nodes",
    )
    lay.add_argument("--out", type=Path, default=Path("layout/sweden"), help="layout folder")

    s = sub.add_parser(
        "style", help="generate mkgmap styles, TYP, web tile schema and the translation table"
    )
    s.add_argument("action", choices=["generate"])

    i = sub.add_parser("install", help="copy built .img files to a Garmin device (verified)")
    i.add_argument("img", type=Path, nargs="+", help=".img files to install")
    i.add_argument(
        "--device",
        type=Path,
        default=Path("/Volumes/GARMIN"),
        help="mount point of the device (default /Volumes/GARMIN)",
    )

    v = sub.add_parser("verify", help="S4: decode built .img files and check them")
    v.add_argument("img", type=Path, nargs="+", help="tile .img or gmapsupp-style .img files")

    rend = sub.add_parser("render", help="render a Garmin map and compare it to a reference raster")
    rend.add_argument("img", type=Path, help="Garmin .img to decode")
    rend.add_argument("--bbox", help="xmin,ymin,xmax,ymax in SWEREF 99 TM (defaults to reference)")
    rend.add_argument("--reference", type=Path, help="georeferenced RGB raster")
    rend.add_argument("--out", type=Path, default=Path("dist/render"), help="PNG and report folder")
    rend.add_argument("--level", type=int, choices=range(7), default=0, help="Garmin level")
    rend.add_argument("--meters-per-pixel", type=float, default=5, help="SWEREF grid spacing")
    rend.add_argument("--style-mapping", type=Path, help="custom mapping.csv used by the build")
    v.add_argument("--expect", type=Path, help="expectations JSON (see tests/data/expect)")
    v.add_argument("--dump", type=Path, help="also write decoded features as GeoJSON lines")
    v.add_argument("--level-counts", action="store_true", help="print feature counts by level")

    coverage = sub.add_parser("coverage", help="measure GPX coverage of a built snowmobile overlay")
    coverage.add_argument("--img", type=Path, required=True, help="snowmobile overlay .img")
    coverage.add_argument("--gpx", type=Path, required=True, help="GPX file or directory of files")

    nv = sub.add_parser("nvdb", help="prepare Trafikverket NVDB data for street names")
    nv_sub = nv.add_subparsers(dest="nvdb_cmd", required=True)
    nx = nv_sub.add_parser(
        "extract", help="keep only the name layers of NVDB county files (GeoPackage or FileGDB)"
    )
    nx.add_argument("inputs", type=Path, nargs="+", help="county .zip/.gpkg/.gdb files or folders")
    nx.add_argument(
        "--out", type=Path, required=True, help="output .gpkg (put it in its own folder)"
    )

    for name, text in NOT_YET.items():
        sub.add_parser(name, help=f"{text} – not implemented yet")

    a = p.parse_args(argv)
    cache = a.cache or tools.cache_dir()

    if a.cmd == "delivery":
        from . import delivery

        try:
            if a.action == "compare":
                changes = delivery.compare(
                    delivery.load(a.baseline), delivery.load(a.candidate), a.percent
                )
                for change in changes:
                    print(change)
                print(f"{len(changes)} changes for review")
                return int(bool(changes))
            if a.action == "create":
                manifest = delivery.create(a.root, a.reports, a.revision, a.delivery, a.topografi50)
                delivery.save(a.root, manifest)
                print(a.root / "delivery.json")
            else:
                delivery.verify(a.root, delivery.load(a.root / "delivery.json"))
                print("All recorded files verified")
            return 0
        except (OSError, ValueError, TypeError, KeyError) as error:
            print(f"delivery: {error}", file=sys.stderr)
            return 2

    if a.cmd == "tools":
        if a.tools_cmd == "fetch":
            for tool in tools.TOOLS.values():
                print(f"{tool.name} {tool.version}: {tools.fetch(tool)}")
        else:
            print(f"java: {tools.find_java() or 'NOT FOUND'}")
            for tool in tools.TOOLS.values():
                jar = tools.tools_dir() / tool.jar
                print(f"{tool.name}: {jar if jar.exists() else 'not fetched'}")
        return 0

    if a.cmd == "unpack":
        from .unpack import unpack

        res = unpack(a.delivery, cache / "gpkg")
        done = [r for r in res if not r.skipped]
        print(f"{len(done)} unpacked, {len(res) - len(done)} unchanged → {cache / 'gpkg'}")
        return 0

    if a.cmd == "cache":
        from .stage_cache import StageCache

        stages = StageCache(cache)
        if a.cache_action == "clean":
            stages.clean()
            print(f"Cleaned build stages → {stages.root}")
        elif a.cache_action == "prune":
            return _prune(stages, a)
        else:
            with stages.lease():
                info = stages.info()
            for name, usage in info.items():
                print(f"{name}: {usage['entries']} entries, {usage['bytes'] / 1e6:.1f} MB")
            if not info:
                print(f"No cached build stages → {stages.root}")
        return 0

    if a.cmd == "convert":
        from .convert import convert

        gpkg_dir = a.gpkg_dir or cache / "gpkg"
        try:
            reg = _regions_from_args(a, gpkg_dir, cache)[0]
        except (ValueError, RuntimeError) as e:
            p.error(str(e))
        out = a.out or cache / "pbf" / reg.id
        nvdb = None
        if a.nvdb_dir:
            from . import street_names

            try:
                nvdb = street_names.sources(a.nvdb_dir)
            except (OSError, ValueError) as e:
                p.error(str(e))
        stats = convert(gpkg_dir, reg, out, a.jobs, nvdb=nvdb)
        total = sum(s.features for s in stats)
        print(f"{total} features in {len(stats)} themes → {out}")
        return 0

    if a.cmd == "build":
        from .build import BuildError, build

        gpkg_dir = a.gpkg_dir or cache / "gpkg"
        try:
            reg = _regions_from_args(a, gpkg_dir, cache)
        except (ValueError, RuntimeError) as e:
            p.error(str(e))
        try:
            rep = build(
                gpkg_dir,
                reg,
                a.out,
                cache,
                _products(a),
                a.jobs,
                a.java_mem,
                a.max_nodes,
                dev=a.dev,
                osm=a.osm,
                topo100_dir=a.topo100_dir,
                topo250_dir=a.topo250_dir,
                topo1m_dir=a.topo1m_dir,
                nvdb_dir=a.nvdb_dir,
                dem_dir=a.dem_dir,
                layout=a.layout,
                admin_index=a.admin_index or cache / "admin-index.zip",
            )
        except BuildError as e:
            print(f"build failed: {e}", file=sys.stderr)
            return 1
        print(f"done in {rep['seconds']}s → {a.out}")
        return 0

    if a.cmd == "layout":
        import json

        from .offline import make_layout, rgn_bytes
        from .products import PRODUCTS

        old = a.out / "regions.json"
        names = (
            {r["id"]: r["name"] for r in json.loads(old.read_text(encoding="utf-8"))["regions"]}
            if old.is_file()
            else {}
        )
        result = make_layout(
            a.densities,
            a.out,
            a.regions,
            a.max_nodes,
            PRODUCTS["topo50"].mapid_base,
            names,
            sizes=rgn_bytes(a.base) if a.base else None,
        )
        tiles = sum(len(r["tiles"]) for r in result["regions"])
        print(f"{len(result['regions'])} regions, {tiles} tiles → {a.out}")
        return 0

    if a.cmd == "style":
        from . import style_docs, stylegen, webgen
        from .products import PRODUCTS

        for prod in PRODUCTS.values():
            for f in stylegen.generate(prod.style_dir, prod.family_id, prod.levels):
                print(f)
        for style_dir in sorted({prod.style_dir for prod in PRODUCTS.values()}):
            for f in webgen.generate(style_dir):
                print(f)
        table = style_docs.TRANSLATION_TABLE
        table.write_text(style_docs.render_translation_table(), encoding="utf-8")
        print(table)
        return 0

    if a.cmd == "install":
        from .install import install

        install(a.img, a.device)
        return 0

    if a.cmd == "verify":
        from .verify import main as verify_main

        return verify_main(a.img, a.expect, a.dump, level_counts=a.level_counts)

    if a.cmd == "render":
        from .render import run
        from .verify import VerifyError

        try:
            report = run(
                a.img,
                a.out,
                bbox=region.parse_bbox(a.bbox) if a.bbox else None,
                reference=a.reference,
                level=a.level,
                metres=a.meters_per_pixel,
                mapping=a.style_mapping,
            )
        except (OSError, ValueError, VerifyError) as e:
            print(f"render failed: {e}", file=sys.stderr)
            return 1
        if report is not None:
            for name, score in report["classes"].items():
                if score["iou"] is not None:
                    print(f"{name}: IoU {score['iou']:.1%}")
        print(f"rendered → {a.out}")
        return 0

    if a.cmd == "coverage":
        from .coverage import CoverageError, measure
        from .verify import VerifyError

        try:
            print(measure(a.img, a.gpx))
        except (CoverageError, VerifyError, OSError) as e:
            print(f"coverage failed: {e}", file=sys.stderr)
            return 1
        return 0

    if a.cmd == "nvdb":
        from .nvdb_extract import extract

        try:
            sources = extract(a.inputs, a.out)
        except (OSError, ValueError) as e:
            print(f"nvdb extract failed: {e}", file=sys.stderr)
            return 1
        total = sum(sum(s.lines.values()) for s in sources)
        print(f"{a.out}: {total} name lines from {len(sources)} files")
        return 0

    print(f"allemanskartan {a.cmd}: not implemented yet – {NOT_YET[a.cmd]}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
