"""S1–S3: build Garmin .img files for a region, and the web tiles (ADR-0012).

S1 convert (GeoPackage → PBF per theme) → S2 split (splitter) → S3 compile (mkgmap + style +
TYP), once per product (base map and snowmobile overlays). The web target `vector` runs
Planetiler on the same converted PBFs. Each external step is timed and its peak memory
recorded in build-report.json.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from importlib.metadata import version
from pathlib import Path

import osmium

from . import (
    __version__,
    foot_graph,
    garmin_overview,
    memory,
    nvdb_network,
    offline,
    overview,
    search,
    street_names,
    stylegen,
    tools,
    webgen,
    websymbols,
)
from . import car_graph as car_graph_mod
from . import convert as convert_mod
from . import dem as dem_mod
from . import terrain as terrain_mod
from .convert import convert
from .products import DEFAULT_PRODUCTS, PRODUCTS, Product, dev_variant, product_version
from .region import Region
from .stage_cache import StageCache, publish

# Web targets (ADR-0012), written to <out>/web/.
WEB_PRODUCTS = ("vector", "terrain", "search", "car-graph", "foot-graph")
WEB_DIR = "web"
FAT32_LIMIT = 3_500_000_000  # stay clear of the 4 GiB per-file limit
SKOTER_TAGS = (("lm:t", "1847"), ("lm:t", "1848"), ("lm:t", "1836"))


@dataclass
class Step:
    name: str
    seconds: float
    peak_mb: float | None = 0.0  # peak memory, see memory.METRIC
    detail: dict = field(default_factory=dict)
    cached: bool = False


class BuildError(RuntimeError):
    pass


def run_tool(cmd: list[str], log_path: Path) -> tuple[float, float]:
    """Run an external tool, write its output to log_path, return (seconds, peak memory MB)."""
    t0 = time.monotonic()
    with log_path.open("w") as log:
        p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        peak = memory.wait_peak_mb(p)
    seconds = time.monotonic() - t0
    text = log_path.read_text(errors="replace")
    if p.returncode != 0 or "SEVERE" in text or "Exception in thread" in text:
        tail = "\n".join(text.splitlines()[-20:])
        raise BuildError(
            f"{Path(cmd[cmd.index('-jar') + 1]).name} failed (exit {p.returncode}), "
            f"see {log_path}:\n{tail}"
        )
    return seconds, peak


def skoter_extract(kommunikation_pbf: Path, out: Path) -> int:
    """Winter trails 1847/1848 and points 1836, with the nodes the ways need."""
    n = 0
    with osmium.BackReferenceWriter(str(out), ref_src=str(kommunikation_pbf), overwrite=True) as w:
        for obj in osmium.FileProcessor(str(kommunikation_pbf)).with_filter(
            osmium.filter.TagFilter(*SKOTER_TAGS)
        ):
            w.add(obj)
            n += 1
    return n


def split(
    java: str,
    inputs: list[Path],
    out_dir: Path,
    product: Product,
    jobs: int,
    max_nodes: int,
    mapid: int | None = None,
    split_file: Path | None = None,
) -> Step:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    jar = tools.fetch(tools.TOOLS["splitter"])
    cmd = [
        java,
        "-Xmx4g",
        "-jar",
        str(jar),
        f"--output-dir={out_dir}",
        f"--mapid={mapid or product.mapid_base}",
        *([f"--split-file={split_file}"] if split_file else [f"--max-nodes={max_nodes}"]),
        f"--max-threads={jobs}",
        "--output=pbf",
        *map(str, inputs),
    ]
    secs, rss = run_tool(cmd, out_dir / "splitter.log")
    tiles = sorted(out_dir.glob("*.osm.pbf"))
    return Step(f"split:{product.key}", round(secs, 2), rss, {"tiles": len(tiles)})


def map_names(product: Product, description: str = "", version: str = __version__) -> list[str]:
    """mkgmap's name options with the tool version, so builds differ on the device (#184).

    Garmin units show `--family-name` in the map selection screen, Garmin PC programs show
    `--series-name`, and `--description` names the tiles and `gmapsupp.img` (mkgmap docs);
    all carry the version. Region files of one build share the family name, so they still
    load as one map; only their description adds the region.
    """
    label = product.label(version)
    return [
        f"--family-name={label}",
        f"--series-name={label}",
        f"--description={description or label}",
        f"--product-version={product_version(version)}",
    ]


def compile_img(
    java: str,
    tiles: list[Path],
    style_dir: Path,
    work: Path,
    product: Product,
    jobs: int,
    java_mem: str,
    dem: list[Path] = (),
) -> Step:
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    jar = tools.fetch(tools.TOOLS["mkgmap"])
    log_config = work / "logging.properties"
    log_config.write_text(MKGMAP_LOGGING)
    cmd = [
        java,
        f"-Xmx{java_mem}",
        f"-Dlog.config={log_config}",
        "-jar",
        str(jar),
        f"--output-dir={work}",
        f"--style-file={style_dir}",
        f"--family-id={product.family_id}",
        "--product-id=1",
        *map_names(product),
        f"--copyright-message={product.copyright}",
        "--unicode",
        "--lower-case",
        # Search results show "<name>, <country abbr>"; mkgmap's default is "ABC".
        "--country-name=Sverige",
        "--country-abbr=SWE",
        # Line merging is on by default, but only joins lines that run end-to-start.
        # Topografi 50 segments have no common direction: allow reversing (#62).
        "--allow-reverse-merge",
        "--gmapsupp",
        f"--max-jobs={jobs}",
    ]
    if product.levels == stylegen.GREEN_LEVELS:
        # mkgmap drops polygons under 8 pixels, which leaves holes in sea and forest at the
        # widest level (#234).
        cmd.append("--polygon-size-limits=24:8,15:0")
    if product.transparent:
        cmd += ["--transparent", f"--draw-priority={product.draw_priority}"]
    else:
        # --net: street data for Where to? › Addresses (named roads, #72).
        # --route: NET and NOD data for routing on roads, paths and trails (#28).
        cmd += ["--index", "--route", "--drive-on=right", "--report-routing-islands"]
    if dem:
        # Elevation tiles (SRTM-style .hgt) for terrain shading on the device (#90).
        # Devices need one DEM distance per map level (BaseCamp needs one): start at
        # 3312 (about 1 arc second) on the most detailed level, doubled per level. A finer
        # first level does not keep the shading below the device's 120 m scale (#90).
        levels = product.levels.count(":")
        dists = ",".join(str(3312 * 2**i) for i in range(levels))
        cmd += [f"--dem={','.join(sorted({str(f.parent) for f in dem}))}", f"--dem-dists={dists}"]
    # Tile files are named <mapid>.osm.pbf by splitter; mkgmap takes the map number from it.
    cmd += [*map(str, tiles), str(style_dir / "typ" / f"{product.style}.txt")]
    secs, rss = run_tool(cmd, work / "mkgmap.log")
    img = work / "gmapsupp.img"
    detail: dict = {"bytes": img.stat().st_size}
    if not product.transparent:
        detail["routing_islands"] = routing_islands(work / "mkgmap.log")
        detail["restrictions_ignored"] = ignored_restrictions(work / "mkgmap.log")
    return Step(f"compile:{product.key}", round(secs, 2), rss, detail)


def pack_img(
    java: str, imgs: list[Path], typ: Path, product: Product, dest: Path, description: str
) -> Path:
    """mkgmap's gmapsupp step over compiled tiles: one region of the base map, with its own
    search index. Nothing is compiled again."""
    work = dest.parent / f".{dest.stem}"
    work.mkdir(parents=True)
    cmd = [
        java,
        "-Xmx2g",
        "-jar",
        str(tools.fetch(tools.TOOLS["mkgmap"])),
        f"--output-dir={work}",
        f"--family-id={product.family_id}",
        "--product-id=1",
        *map_names(product, description),
        "--unicode",
        "--lower-case",
        "--country-name=Sverige",
        "--country-abbr=SWE",
        "--index",
        "--gmapsupp",
        *map(str, imgs),
        str(typ),
    ]
    run_tool(cmd, work / "mkgmap.log")
    (work / "gmapsupp.img").replace(dest)
    shutil.rmtree(work)
    return dest


def pack_regions(
    java: str, img_dir: Path, regions: list[dict], product: Product, dest: Path
) -> Step:
    """One file per layout region from the compiled tiles of the base map."""
    t0 = time.monotonic()
    files = []
    for region in regions:
        imgs = [img_dir / f"{t}.img" for t in region["tiles"] if (img_dir / f"{t}.img").is_file()]
        if not imgs:
            continue
        name = region.get("name") or ""
        file = dest / offline.filename(region)
        pack_img(
            java,
            imgs,
            img_dir / f"{product.style}.typ",
            product,
            file,
            offline.description(f"{product.label(__version__)} {region['id']}", name),
        )
        files.append({"id": region["id"], "file": file.name, "tiles": len(imgs)})
    return Step(f"offline:{product.key}", round(time.monotonic() - t0, 2), None, {"regions": files})


def write_offline(
    packed, regions: list[dict], outputs: dict, out_dir: Path, gpkg_dir: Path, nvdb
) -> dict:
    """Copy the region files and the snowmobile overlay to <out>/offline with manifest.json."""
    folder = out_dir / "offline"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)

    def entry(src: Path, **extra) -> dict:
        dest = folder / src.name
        publish(src, dest)
        return {
            "format": "garmin-img",
            "file": dest.name,
            "bytes": dest.stat().st_size,
            "sha256": tools.sha256_file(dest),
            **extra,
        }

    built = {f["id"]: f for f in packed.record["detail"]["regions"]}
    areas = []
    for region in regions:
        if region["id"] not in built:
            continue
        areas.append(
            {
                "id": region["id"],
                "name": region.get("name") or "",
                "bounds": region["bounds"],
                "extent": region["extent"],
                "files": [entry(packed.path / built[region["id"]]["file"])],
            }
        )
    shared = []
    if "skoter" in outputs:
        shared.append(entry(out_dir / outputs["skoter"]["file"], role="overlay"))
    manifest = {
        "version": 1,
        "built": time.strftime("%Y-%m-%d", time.gmtime()),
        "allemanskartan": __version__,
        "sources": {
            "topografi50": offline.topo50_date(gpkg_dir),
            **({"nvdb": street_names.provenance(nvdb)["betraktelsedatum"]} if nvdb else {}),
        },
        "areas": areas,
        "shared": shared,
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return {"folder": folder.name, "areas": len(areas)}


ISLAND = re.compile(r"Routing island .* with (\d+) routing node\(s\) and total length of (\d+)m")


# mkgmap logs nothing about dropped turn restrictions at its default level (#127). These
# loggers write why a restriction is ignored, next to the routing-island report.
MKGMAP_LOGGING = """\
handlers=java.util.logging.ConsoleHandler
java.util.logging.ConsoleHandler.level=WARNING
java.util.logging.ConsoleHandler.formatter=uk.me.parabola.log.UsefulFormatter
.level=SEVERE
uk.me.parabola.imgfmt.app.net.RoadNetwork.level=WARNING
"""
IGNORED = re.compile(r"Turn restriction .*?restriction ignored because (.+?)\s*$", re.M)


def vector_tiles(
    java: str,
    regions: list[list[Path]],
    dest: Path,
    bounds: tuple[float, float, float, float],
    java_mem: str,
    jobs: int,
) -> Step:
    """Planetiler: the converted PBFs of each region → `vector.pmtiles` with the generated
    schema (ADR-0012)."""
    t0 = time.monotonic()
    work = dest / "work"
    work.mkdir()
    try:
        merged = webgen.merge_pbf(regions, work / "merged.osm.pbf", jobs)
    except ValueError as e:
        raise BuildError(f"vector: {e}") from e
    schema = webgen.build_schema(PRODUCTS["topo50"].style_dir, merged, work / "schema.yml")
    jar = tools.fetch(tools.TOOLS["planetiler"])
    cmd = [
        java,
        f"-Xmx{java_mem}",
        "-jar",
        str(jar),
        "generate-custom",
        f"--schema={schema}",
        f"--output={dest / 'vector.pmtiles'}",
        "--bounds=" + ",".join(f"{v:.6f}" for v in bounds),
        f"--maxzoom={webgen.MAX_ZOOM}",
        f"--threads={jobs}",
        f"--tmpdir={work / 'tmp'}",
        "--force",
    ]
    seconds, peak = run_tool(cmd, dest / "planetiler.log")
    shutil.rmtree(work)
    return Step(
        "vector",
        round(time.monotonic() - t0, 2),
        peak,
        {
            "bytes": (dest / "vector.pmtiles").stat().st_size,
            "planetiler_seconds": round(seconds, 2),
        },
    )


def ignored_restrictions(log: Path) -> dict[str, int]:
    """Turn restrictions mkgmap left out, by its reason (e.g. one-way in the wrong direction)."""
    found = Counter(m[1] for m in IGNORED.finditer(log.read_text(errors="replace")))
    return dict(found.most_common())


def routing_islands(log: Path) -> dict:
    """Road networks inside a tile that connect to nothing else (`--report-routing-islands`).

    The tile's main network is listed too when it touches no tile edge, as in small maps."""
    lengths = sorted(
        (int(m[2]) for m in ISLAND.finditer(log.read_text(errors="replace"))), reverse=True
    )
    return {"count": len(lengths), "km": round(sum(lengths) / 1000, 1), "largest_m": lengths[:3]}


def _write_style(style_dir: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        f = style_dir / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")


def build(
    gpkg_dir: Path,
    region: Region | list[Region],
    out_dir: Path,
    cache: Path,
    products: list[str] | None = None,
    jobs: int | None = None,
    java_mem: str = "4g",
    max_nodes: int = 1_600_000,
    log=print,
    dev: bool = False,
    osm: Path | None = None,
    *,
    topo100_dir: Path | None = None,
    topo250_dir: Path | None = None,
    topo1m_dir: Path | None = None,
    nvdb_dir: Path | None = None,
    dem_dir: Path | None = None,
    layout: Path | None = None,
    admin_index: Path | None = None,
) -> dict:
    """Build the products for one region, or several regions combined into one map.

    Each region is converted and split on its own (tile numbers offset by 1000 per region),
    then all tiles are compiled into one .img per product.
    """
    regions = region if isinstance(region, list) else [region]
    jobs = jobs or os.cpu_count() or 4
    keys = products or [*DEFAULT_PRODUCTS, *(["skoter-osm"] if osm is not None else [])]
    web_keys = [k for k in keys if k in WEB_PRODUCTS]
    keys = [k for k in keys if k not in WEB_PRODUCTS]
    if unknown := sorted(set(keys) - PRODUCTS.keys()):
        raise BuildError(f"Unknown map products: {', '.join(unknown)}")
    if "skoter-osm" in keys and (osm is None or not osm.is_file()):
        raise BuildError("skoter-osm requires --osm with a local .osm or .osm.pbf file")
    if osm is not None and "skoter-osm" not in keys:
        raise BuildError("--osm requires skoter-osm in --products (or omit --products)")
    sources = {
        scale: folder / "mark_sverige.gpkg"
        for scale, folder in ((100, topo100_dir), (250, topo250_dir))
        if folder is not None
    }
    if not keys and not web_keys:
        raise BuildError("no products to build")
    layout_regions = None
    if layout is not None:
        if "topo50" not in keys or len(regions) != 1 or dev:
            raise BuildError("--layout needs topo50, one region and no --dev")
        try:
            layout_regions = offline.read_regions(layout)
        except (OSError, ValueError) as e:
            raise BuildError(f"layout: {e}") from e
    if sources and "topo50" not in keys and "vector" not in web_keys:
        raise BuildError("--topo100-dir and --topo250-dir require topo50 or vector in --products")
    for scale, source in sources.items():
        if not source.is_file():
            raise BuildError(f"Topografi {scale}: missing {source}")
    green = topo1m_dir is not None and "topo50" in keys and topo250_dir is not None
    if topo1m_dir is not None:
        if "vector" not in web_keys and not green:
            raise BuildError("--topo1m-dir requires vector or topo50 with --topo250-dir")
        if green:
            for folder in (gpkg_dir, topo250_dir):
                if not (folder / "text_sverige.gpkg").is_file():
                    raise BuildError(f"Garmin overview needs {folder / 'text_sverige.gpkg'}")
            green_files = [
                topo1m_dir / f"{theme}_sverige.gpkg" for theme in ("mark", "kommunikation")
            ]
        for file in overview.small_scale_files(topo1m_dir) if "vector" in web_keys else green_files:
            if not file.is_file():
                raise BuildError(f"Topografi 1M: missing {file}")
    mapped = {}
    if sources or topo1m_dir is not None:
        rules = stylegen.load(PRODUCTS["topo50"].style_dir / "mapping.csv")
        mapped = {
            f"{layer}{scale}": {r.t for r in rules if r.layer == f"{layer}{scale}"}
            for scale in sources
            for layer in overview.LAYERS
        }
        mapped_1m, mapped_250 = (
            {
                layer: {r.t for r in rules if r.layer == layer}
                for layer in {r.layer for r in rules if r.layer.endswith(str(scale))}
            }
            for scale in (overview.SMALL_SCALE, overview.MIDDLE_SCALE)
        )
    nvdb: list[Path] = []
    nvdb_without_places: list[str] = []
    if nvdb_dir is not None:
        if "topo50" not in keys and not web_keys:
            raise BuildError("--nvdb-dir requires topo50 or vector in --products")
        try:
            nvdb = street_names.sources(nvdb_dir)
        except (OSError, ValueError) as e:
            raise BuildError(f"NVDB: {e}") from e
        nvdb_without_places = street_names.without_places(nvdb)
        for name in nvdb_without_places:
            log(
                f"WARNING: NVDB {name} has no {street_names.CITY_FIELD}/"
                f"{street_names.REGION_FIELD} columns – streets get no city and the device's "
                "address search cannot resolve them; re-run `allemanskartan nvdb extract` (#72)"
            )
        if not any(nvdb_network.has_network(p) for p in nvdb):
            log(
                "WARNING: the NVDB extract has no road routing network – the map gets street "
                "names but no NVDB roads to route on; re-run `allemanskartan nvdb extract` (#112)"
            )
    text_files: list[Path] = []
    if "search" in web_keys:
        if admin_index is None or not admin_index.is_file():
            raise BuildError(
                "search needs the SCB boundaries ZIP for municipality names "
                "(--admin-index, default <cache>/admin-index.zip)"
            )
        text_files = [
            p
            for p in sorted(gpkg_dir.glob("*.gpkg"))
            if not p.name.startswith("._") and set(search.TEXT_LAYERS) & search.tables(p)
        ]
        if not text_files:
            raise BuildError(f"search: no Topografi 50 text layer in {gpkg_dir}")
        if not nvdb:
            log("search: no --nvdb-dir – the index gets place names but no streets")
    if "foot-graph" in web_keys:
        if len(regions) != 1:
            raise BuildError("foot-graph needs one joined region")
        if not any(nvdb_network.has_network(p) for p in nvdb):
            raise BuildError("foot-graph needs --nvdb-dir with an NVDB routing network")
    if "car-graph" in web_keys and not nvdb:
        raise BuildError("car-graph needs --nvdb-dir: it is the NVDB road network (#182)")
    dem_squares: dict = {}
    if "terrain" in web_keys and dem_dir is None:
        raise BuildError("terrain requires --dem-dir (Markhöjdmodell grid 50+)")
    if dem_dir is not None:
        if "topo50" not in keys and "terrain" not in web_keys:
            raise BuildError("--dem-dir requires topo50 or terrain in --products")
        dem_squares = dem_mod.squares(dem_dir)
        if not dem_squares:
            raise BuildError(f"--dem-dir: no grid 50+ squares (<N>_<E>.zip) in {dem_dir}")
    prods = {k: dev_variant(PRODUCTS[k]) if dev else PRODUCTS[k] for k in keys}
    if nvdb and "topo50" in prods:
        prods["topo50"] = replace(
            prods["topo50"],
            sources=f"{prods['topo50'].sources}, {street_names.COPYRIGHT}",
        )
    needed: dict[str, set[str]] = {}
    for k in keys:
        if k in DEFAULT_PRODUCTS:
            for layer, tags in stylegen.source_tags(
                stylegen.load(PRODUCTS[k].style_dir / "mapping.csv")
            ).items():
                needed.setdefault(layer, set()).update(tags)
    missing = convert_mod.missing_columns(gpkg_dir, needed) if needed else {}
    for layer, tags in missing.items():
        log(f"WARNING: {layer} has no column for {', '.join(tags)} – the style reads it (#56)")
    java = tools.find_java()
    if not java:
        raise BuildError("java not found – install Java 21+ or set ALLEMANSKARTAN_JAVA")
    build_id = "+".join(r.id for r in regions) + ("-dev" if dev else "")
    build_id += "".join(f"-topo{scale}" for scale in sources)
    build_id += "-green" if green else ""
    build_id += "-nvdb" if nvdb else ""
    build_id += "-dem" if dem_squares else ""
    stage_cache = StageCache(cache)
    out_dir.mkdir(parents=True, exist_ok=True)
    steps: list[Step] = []
    t_all = time.monotonic()

    def run(stage, inputs, produce, name):
        artifact = stage_cache.run(stage, inputs, lambda dest: asdict(produce(dest)))
        record = artifact.record
        steps.append(
            Step(
                name,
                0 if artifact.cached else record["seconds"],
                None if artifact.cached else record["peak_mb"],
                record["detail"],
                artifact.cached,
            )
        )
        if artifact.cached:
            log(f"{name}: reused")
        return artifact

    def implementation(*modules):
        return [stage_cache.fingerprint(Path(__file__).with_name(f"{m}.py")) for m in modules]

    with stage_cache.lease():
        convert_lm = (
            "vector" in web_keys
            or "car-graph" in web_keys
            or "foot-graph" in web_keys
            or any(k in DEFAULT_PRODUCTS for k in keys)
        )
        data_inputs = [
            (p.name, stage_cache.fingerprint(p))
            for p in sorted(gpkg_dir.glob("*.gpkg"))
            if not p.name.startswith("._")
        ]
        # Fingerprint sidecars if a mutable GeoPackage has a write-ahead log.
        data_inputs.extend(
            (p.name, stage_cache.fingerprint(p)) for p in sorted(gpkg_dir.glob("*.gpkg-wal"))
        )
        conversion = [
            __version__,
            implementation(
                "convert",
                "tags",
                "region",
                "forest_overview",
                "water_overview",
                "street_names",
                "network",
                "nvdb_network",
                "nvdb_corrections",
                "roadnet",
            ),
        ]
        # NVDB is part of the conversion key: names are cached per region and NVDB checksum.
        nvdb_inputs = [(p.name, stage_cache.fingerprint(p)) for p in nvdb]
        orchestrator = implementation("build")
        dependencies = {
            pkg: version(pkg)
            for pkg in ("pyogrio", "pyproj", "shapely", "osmium", "pyarrow", "numpy")
        }
        conversion.append(dependencies)
        java_paths = (Path(java), Path(java).resolve().parent.parent / "release")
        java_input = [stage_cache.fingerprint(path) for path in java_paths if path.is_file()]
        tool_inputs = {name: tools.TOOLS[name].sha256 for name in tools.GARMIN_TOOLS}
        overview_inputs = {
            scale: [
                stage_cache.fingerprint(file)
                for file in (source, overview.text_file(source))
                if file.is_file()
            ]
            for scale, source in sources.items()
        }
        osm_input = stage_cache.fingerprint(osm) if osm is not None else None

        def region_input(reg):
            return [reg.id, reg.bbox, reg.geometry.wkb_hex if reg.geometry is not None else None]

        def overview_key(reg):
            """Cache key of a region's Topografi 100/250 overview PBF (shared by .img and web)."""
            return [
                overview_inputs,
                region_input(reg),
                conversion,
                implementation("overview"),
                {layer: sorted(codes) for layer, codes in mapped.items()},
            ]

        def convert_stage(dest, reg):
            t0 = time.monotonic()
            stats = convert(gpkg_dir, reg, dest, jobs, log=log, nvdb=nvdb or None)
            names = next((s.street_names for s in stats if s.street_names), None)
            junctions = next((s.junctions for s in stats if s.junctions), None)
            road_network = next((s.road_network for s in stats if s.road_network), None)
            return Step(
                "convert",
                round(time.monotonic() - t0, 2),
                max((s.peak_mb for s in stats), default=0),
                {
                    "features": sum(s.features for s in stats),
                    "pbf": [s.pbf for s in stats if s.nodes],
                    **({"street_names": names} if names else {}),
                    **({"junctions": junctions} if junctions else {}),
                    **({"road_network": road_network} if road_network else {}),
                },
            )

        converted = [
            run(
                "convert",
                [conversion, data_inputs, region_input(reg), *([nvdb_inputs] if nvdb else [])],
                lambda dest, reg=reg: convert_stage(dest, reg),
                f"convert:{reg.id}",
            )
            if convert_lm
            else None
            for reg in regions
        ]

        ranked = None

        def green_stage(dest, reg, text):
            nonlocal ranked
            t0 = time.monotonic()
            count = garmin_overview.context(topo1m_dir, reg, dest / "context.osm.pbf", forest=True)
            selected = 0
            if text is not None:
                if ranked is None:
                    ranked = garmin_overview.spaced(garmin_overview.towns(gpkg_dir, 0), topo250_dir)
                selected = garmin_overview.promote(text, dest / "text.osm.pbf", ranked)
            return Step(
                "green",
                round(time.monotonic() - t0, 2),
                detail={"objects": count, "towns": selected},
            )

        osm_trails = None

        def extract_stage(dest, product, reg, source):
            nonlocal osm_trails
            t0 = time.monotonic()
            pbf = dest / "extract.osm.pbf"
            if product == "skoter-osm":
                from .osm_skoter import read_trails, write_region

                try:
                    if osm_trails is None:
                        osm_trails = read_trails(osm, dest / "filtered.osm.pbf")
                        (dest / "filtered.osm.pbf").unlink()
                    count = write_region(osm_trails, gpkg_dir, reg, pbf)
                except (RuntimeError, ValueError) as e:
                    raise BuildError(f"Could not prepare OSM trails: {e}") from e
            elif product == "skoter":
                count = skoter_extract(source, pbf)
            else:
                try:
                    count = sum(overview.write_polygons(sources, reg, pbf, mapped).values())
                except (OSError, RuntimeError, ValueError) as e:
                    raise BuildError(f"Could not prepare overview polygons: {e}") from e
            return Step("extract", round(time.monotonic() - t0, 2), detail={"objects": count})

        dem: list[Path] = []
        if dem_squares and "topo50" in keys:
            union = (
                min(r.bbox[0] for r in regions),
                min(r.bbox[1] for r in regions),
                max(r.bbox[2] for r in regions),
                max(r.bbox[3] for r in regions),
            )
            dem_plan = dem_mod.plan(union, dem_squares)
            used = sorted({s for need in dem_plan.values() for s in need})
            dem_inputs = [
                implementation("dem"),
                {pkg: version(pkg) for pkg in ("rasterio", "pyproj", "numpy")},
                sorted(dem_plan.items()),
                [(dem_squares[s].name, stage_cache.fingerprint(dem_squares[s])) for s in used],
            ]

            def dem_stage(dest):
                t0 = time.monotonic()
                files = dem_mod.write_tiles(dem_squares, dem_plan, dest / "hgt", log=log)
                return Step("dem", round(time.monotonic() - t0, 2), None, {"tiles": len(files)})

            dem_artifact = run("dem", dem_inputs, dem_stage, "dem")
            dem = sorted((dem_artifact.path / "hgt").glob("*.hgt"))
            if not dem:
                raise BuildError(f"--dem-dir: no elevation data for {build_id}")

        outputs = {}
        packed = None
        for k, p in prods.items():
            tiles: list[Path] = []
            tile_inputs = []
            for i, (reg, lm) in enumerate(zip(regions, converted, strict=True)):
                inputs = (
                    [lm.path / filename for filename in lm.record["detail"]["pbf"]] if lm else []
                )
                input_keys = [lm.key] if lm else []
                extract_key = None
                source = None
                if k == "skoter-osm":
                    extract_key = [
                        osm_input,
                        data_inputs,
                        conversion,
                        implementation("osm_skoter"),
                        region_input(reg),
                    ]
                elif k == "skoter":
                    source = lm.path / "kommunikation.osm.pbf"
                    if not source.exists():
                        continue
                    extract_key = [lm.key, orchestrator]
                elif sources and inputs:
                    extract_key = overview_key(reg)

                if extract_key is not None:
                    extract = run(
                        "extract",
                        [k, extract_key],
                        lambda dest, k=k, reg=reg, source=source: extract_stage(
                            dest, k, reg, source
                        ),
                        f"extract:{k}:{reg.id}",
                    )
                    extra = (
                        [extract.path / "extract.osm.pbf"]
                        if extract.record["detail"]["objects"]
                        else []
                    )
                    if k == "topo50":
                        inputs += extra
                        input_keys.append(extract.key)
                    else:
                        inputs, input_keys = extra, [extract.key]

                if green and k == "topo50" and lm:
                    text = next((p for p in inputs if p.name == "text.osm.pbf"), None)
                    extra = run(
                        "extract",
                        [
                            "green",
                            lm.key,
                            overview_key(reg),
                            implementation("garmin_overview"),
                            [stage_cache.fingerprint(f) for f in green_files],
                        ],
                        lambda dest, reg=reg, text=text: green_stage(dest, reg, text),
                        f"green:{reg.id}",
                    )
                    if text is not None:
                        inputs[inputs.index(text)] = extra.path / "text.osm.pbf"
                    if extra.record["detail"]["objects"]:
                        inputs.append(extra.path / "context.osm.pbf")
                    input_keys.append(extra.key)

                if not inputs:
                    continue
                mapid = p.mapid_base + i * 1000
                split_file = layout / "areas.list" if layout and k == "topo50" else None
                split_result = run(
                    "split",
                    [
                        input_keys,
                        orchestrator,
                        java_input,
                        tool_inputs["splitter"],
                        mapid,
                        jobs,
                        max_nodes,
                        *([stage_cache.fingerprint(split_file)] if split_file else []),
                    ],
                    lambda dest, inputs=inputs, p=p, mapid=mapid, split_file=split_file: split(
                        java, inputs, dest / "tiles", p, jobs, max_nodes, mapid, split_file
                    ),
                    f"split:{k}:{reg.id}",
                )
                tile_inputs.append(split_result.key)
                tiles += sorted((split_result.path / "tiles").glob("*.osm.pbf"))

            if not tiles:
                if k == "topo50":
                    raise BuildError(f"{k}: no data in {build_id}")
                if k == "skoter-osm":
                    (out_dir / p.filename).unlink(missing_ok=True)
                log(f"{k}: nothing to build in {build_id}, skipped")
                continue

            resolutions = (
                tuple(overview.RESOLUTIONS[scale] for scale in sources) if k == "topo50" else ()
            )
            if green and p.levels == stylegen.DEFAULT_LEVELS:
                p = replace(p, levels=stylegen.GREEN_LEVELS)
            style_files = stylegen.generated_files(
                p.style_dir,
                p.family_id,
                p.levels,
                overview_resolutions=resolutions,
                green=green and k == "topo50",
            )

            k_dem = dem if k == "topo50" else []

            def compile_stage(dest, style_files=style_files, tiles=tiles, p=p, k_dem=k_dem):
                style_dir = dest / "style"
                _write_style(style_dir, style_files)
                return compile_img(java, tiles, style_dir, dest / "img", p, jobs, java_mem, k_dem)

            compiled = run(
                "compile",
                [
                    tile_inputs,
                    orchestrator,
                    java_input,
                    tool_inputs["mkgmap"],
                    asdict(p),
                    __version__,  # in the map names (#184)
                    style_files,
                    jobs,
                    java_mem,
                    *([dem_inputs] if k_dem else []),
                ],
                compile_stage,
                f"compile:{k}",
            )
            img = compiled.path / "img" / "gmapsupp.img"
            size = img.stat().st_size
            if size > FAT32_LIMIT:
                raise BuildError(
                    f"{k}: {size / 1e9:.2f} GB is too close to FAT32's 4 GiB limit – "
                    "build a smaller region"
                )
            dest = out_dir / p.filename
            publish(img, dest)
            outputs[k] = {
                "file": dest.name,
                "bytes": size,
                "family_id": p.family_id,
                "tiles": len(tiles),
            }
            if k == "topo50" and layout_regions is not None:
                packed = run(
                    "offline",
                    [
                        compiled.key,
                        layout_regions,
                        implementation("offline"),
                        java_input,
                        tool_inputs["mkgmap"],
                        asdict(p),
                        __version__,
                    ],
                    lambda dest, img_dir=compiled.path / "img", p=p: pack_regions(
                        java, img_dir, layout_regions, p, dest
                    ),
                    "offline:topo50",
                )
            log(f"{k}: {dest} ({size / 1e6:.1f} MB) in {steps[-1].seconds}s")

        if packed is not None:
            outputs["offline"] = write_offline(
                packed, layout_regions, outputs, out_dir, gpkg_dir, nvdb
            )

        if "vector" in web_keys:
            lm_pbfs = [  # per region: their object ids overlap
                [lm.path / name for name in lm.record["detail"]["pbf"]] if lm else []
                for lm in converted
            ]
            if not any(lm_pbfs):
                raise BuildError(f"vector: no data in {build_id}")
            # Topografi 1M fills zoom 0–7, Topografi 100 the land cover of zoom 8–9, and
            # Topografi 250 gives the town names below zoom 10 (mapping.csv `web` ranges).
            overview_keys = []
            for reg, lm, pbfs in zip(regions, converted, lm_pbfs, strict=True):
                if not (sources and lm):
                    continue
                extract = run(
                    "extract",
                    ["topo50", overview_key(reg)],
                    lambda dest, reg=reg: extract_stage(dest, "topo50", reg, None),
                    f"extract:topo50:{reg.id}",
                )
                if extract.record["detail"]["objects"]:
                    pbfs.append(extract.path / "extract.osm.pbf")
                    overview_keys.append(extract.key)
            for reg, pbfs in zip(regions, lm_pbfs, strict=True) if topo1m_dir is not None else ():

                def small_scale_stage(dest, reg=reg):
                    t0 = time.monotonic()
                    try:
                        count = overview.write_small_scale(
                            topo1m_dir, reg, dest / "extract.osm.pbf", mapped_1m
                        )
                    except (OSError, RuntimeError, ValueError) as e:
                        raise BuildError(f"Could not prepare Topografi 1M: {e}") from e
                    return Step(
                        "extract", round(time.monotonic() - t0, 2), None, {"objects": count}
                    )

                extract = run(
                    "extract",
                    [
                        "topo1m",
                        [
                            stage_cache.fingerprint(f)
                            for f in overview.small_scale_files(topo1m_dir)
                        ],
                        region_input(reg),
                        conversion,
                        implementation("overview"),
                        {layer: sorted(codes) for layer, codes in mapped_1m.items()},
                    ],
                    small_scale_stage,
                    f"extract:topo1m:{reg.id}",
                )
                pbfs.append(extract.path / "extract.osm.pbf")
                overview_keys.append(extract.key)
            middle_files = overview.middle_scale_files(topo250_dir) if topo250_dir else []
            for reg, pbfs in zip(regions, lm_pbfs, strict=True) if middle_files else ():

                def middle_scale_stage(dest, reg=reg):
                    t0 = time.monotonic()
                    try:
                        count = overview.write_middle_scale(
                            topo250_dir, reg, dest / "extract.osm.pbf", mapped_250
                        )
                    except (OSError, RuntimeError, ValueError) as e:
                        raise BuildError(f"Could not prepare Topografi 250: {e}") from e
                    return Step(
                        "extract", round(time.monotonic() - t0, 2), None, {"objects": count}
                    )

                extract = run(
                    "extract",
                    [
                        "topo250",
                        [stage_cache.fingerprint(f) for f in middle_files],
                        region_input(reg),
                        conversion,
                        implementation("overview"),
                        {layer: sorted(codes) for layer, codes in mapped_250.items()},
                    ],
                    middle_scale_stage,
                    f"extract:topo250:{reg.id}",
                )
                if extract.record["detail"]["objects"]:
                    pbfs.append(extract.path / "extract.osm.pbf")
                    overview_keys.append(extract.key)
            for option, folder, effect in (
                ("--topo1m-dir", topo1m_dir, "the map is empty below zoom 8"),
                ("--topo100-dir", topo100_dir, "no land cover at zoom 8 and 9"),
                (
                    "--topo250-dir",
                    topo250_dir,
                    "few names below zoom 11, no contours below 12",
                ),
            ):
                if folder is None:
                    log(f"vector: no {option} – {effect}")
            schema_text = webgen.render_schema(
                stylegen.load(PRODUCTS["topo50"].style_dir / "mapping.csv"), "topo50"
            )
            bounds = webgen.bounds_wgs84([r.bbox for r in regions])

            def vector_stage(dest):
                return vector_tiles(java, lm_pbfs, dest, bounds, java_mem, jobs)

            vector = run(
                "vector",
                [
                    [lm.key for lm in converted if lm],
                    overview_keys,
                    orchestrator,
                    implementation("webgen"),
                    java_input,
                    tools.TOOLS["planetiler"].sha256,
                    schema_text,
                    bounds,
                    java_mem,
                    jobs,
                ],
                vector_stage,
                "vector",
            )
            pmtiles = vector.path / "vector.pmtiles"
            dest = out_dir / WEB_DIR / "vector.pmtiles"
            dest.parent.mkdir(parents=True, exist_ok=True)
            publish(pmtiles, dest)
            size = pmtiles.stat().st_size
            outputs["vector"] = {"file": f"{WEB_DIR}/{dest.name}", "bytes": size}
            # The MapLibre style next to the tiles (#146); `pmtiles://vector.pmtiles` is relative.
            style_path = out_dir / WEB_DIR / "style.json"
            style_dir = PRODUCTS["topo50"].style_dir
            rules = stylegen.load(style_dir / "mapping.csv")
            looks = webgen.load_look(style_dir / webgen.LOOK_FILE)
            style_path.write_text(webgen.render_style(rules, looks, "topo50"), encoding="utf-8")
            night_path = dest.parent / webgen.NIGHT_FILE
            night_path.write_text(webgen.render_night(rules, looks, "topo50"), encoding="utf-8")
            websymbols.write_sprites(dest.parent)
            websymbols.write_sprites(dest.parent, night=True)
            outputs["style"] = {
                "file": f"{WEB_DIR}/{style_path.name}",
                "night": f"{WEB_DIR}/{night_path.name}",
            }
            log(f"vector: {dest} ({size / 1e6:.1f} MB) in {steps[-1].seconds}s")

        if "terrain" in web_keys:
            bounds = webgen.bounds_wgs84([r.bbox for r in regions])
            used = sorted(
                s
                for s in dem_mod.squares_for(
                    (
                        min(r.bbox[0] for r in regions),
                        min(r.bbox[1] for r in regions),
                        max(r.bbox[2] for r in regions),
                        max(r.bbox[3] for r in regions),
                    )
                )
                if s in dem_squares
            )
            if not used:
                raise BuildError(f"terrain: no elevation data for {build_id}")

            def terrain_stage(dest):
                t0 = time.monotonic()
                detail = terrain_mod.build(
                    dem_squares, bounds, dest / "terrain.pmtiles", terrain_mod.MAX_ZOOM, log=log
                )
                return Step("terrain", round(time.monotonic() - t0, 2), None, detail)

            terrain = run(
                "terrain",
                [
                    implementation("terrain", "dem"),
                    {pkg: version(pkg) for pkg in ("rasterio", "pyproj", "numpy")},
                    bounds,
                    terrain_mod.MAX_ZOOM,
                    [(dem_squares[s].name, stage_cache.fingerprint(dem_squares[s])) for s in used],
                ],
                terrain_stage,
                "terrain",
            )
            pmtiles = terrain.path / "terrain.pmtiles"
            dest = out_dir / WEB_DIR / "terrain.pmtiles"
            dest.parent.mkdir(parents=True, exist_ok=True)
            publish(pmtiles, dest)
            size = pmtiles.stat().st_size
            outputs["terrain"] = {"file": f"{WEB_DIR}/{dest.name}", "bytes": size}
            log(f"terrain: {dest} ({size / 1e6:.1f} MB) in {steps[-1].seconds}s")

        if "search" in web_keys:
            sources_dates = {
                "topografi50": offline.topo50_date(gpkg_dir),
                **({"nvdb": street_names.provenance(nvdb)["betraktelsedatum"]} if nvdb else {}),
            }

            def search_stage(dest):
                t0 = time.monotonic()
                municipality_of = search.Municipalities.read(admin_index)
                hits = []
                for r in regions:
                    hits += search.places(text_files, r, municipality_of)
                    hits += search.streets(nvdb, r)
                detail = search.write(
                    hits, dest / "search", sources_dates, time.strftime("%Y-%m-%d", time.gmtime())
                )
                return Step("search", round(time.monotonic() - t0, 2), None, detail)

            index = run(
                "search",
                [
                    implementation("search", "administrative"),
                    [(r.id, r.bbox) for r in regions],
                    [(p.name, stage_cache.fingerprint(p)) for p in [*text_files, *nvdb]],
                    stage_cache.fingerprint(admin_index),
                    sources_dates,
                ],
                search_stage,
                "search",
            )
            dest = out_dir / WEB_DIR / "search"
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(index.path / "search", dest)
            detail = steps[-1].detail
            outputs["search"] = {
                "dir": f"{WEB_DIR}/{dest.name}",
                "files": detail["files"],
                "bytes": detail["bytes"],
            }
            log(
                f"search: {dest} ({detail['hits']} names, {detail['files']} files, "
                f"{detail['bytes'] / 1e6:.1f} MB) in {steps[-1].seconds}s"
            )

        if "foot-graph" in web_keys:

            def foot_stage(dest):
                t0 = time.monotonic()
                try:
                    detail = foot_graph.build(
                        converted[0].path,
                        dest / "foot-graph",
                        {
                            "built": time.strftime("%Y-%m-%d", time.gmtime()),
                            "sources": {
                                "region": regions[0].id,
                                "conversion": converted[0].key,
                                "nvdb": street_names.provenance(nvdb)["betraktelsedatum"],
                            },
                        },
                    )
                except (ValueError, RuntimeError, OSError) as exc:
                    raise BuildError(f"foot-graph: {exc}") from exc
                return Step("foot-graph", round(time.monotonic() - t0, 2), None, detail)

            artifact = run(
                "foot-graph",
                [
                    implementation("foot_graph", "car_graph"),
                    {pkg: version(pkg) for pkg in ("osmium", "numpy", "shapely")},
                    converted[0].key,
                ],
                foot_stage,
                "foot-graph",
            )
            dest = out_dir / WEB_DIR / "foot-graph"
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(artifact.path / "foot-graph", dest)
            detail = steps[-1].detail
            outputs["foot-graph"] = {
                "dir": f"{WEB_DIR}/{dest.name}",
                "bytes": detail["graph_bytes"] + detail["shape_bytes"],
            }
            log(f"foot-graph: {dest} ({detail['nodes']} nodes, {detail['arcs']} arcs)")

        if "car-graph" in web_keys:
            if len(regions) > 1:
                log("car-graph: regions are not joined to each other; build Sweden as one region")

            def car_graph_stage(dest):
                t0 = time.monotonic()
                graph = car_graph_mod.build(
                    car_graph_mod.read([lm.path for lm in converted]), log=log
                )
                detail = car_graph_mod.write(
                    graph,
                    dest / "car-graph",
                    {
                        "built": time.strftime("%Y-%m-%d", time.gmtime()),
                        "sources": {"nvdb": street_names.provenance(nvdb)["betraktelsedatum"]},
                    },
                )
                return Step("car-graph", round(time.monotonic() - t0, 2), None, detail)

            graph = run(
                "car-graph",
                [
                    implementation("car_graph"),
                    {pkg: version(pkg) for pkg in ("osmium", "numpy", "shapely")},
                    [lm.key for lm in converted],
                ],
                car_graph_stage,
                "car-graph",
            )
            dest = out_dir / WEB_DIR / "car-graph"
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(graph.path / "car-graph", dest)
            detail = steps[-1].detail
            index = json.loads((dest / car_graph_mod.META).read_text(encoding="utf-8"))
            size = sum(index["files"].values())
            outputs["car-graph"] = {
                "dir": f"{WEB_DIR}/{dest.name}",
                "bytes": size,
            }
            log(
                f"car-graph: {dest} ({detail['nodes']} nodes, {detail['arcs']} arcs, "
                f"{detail['bans']} turn bans, "
                f"{size / 1e6:.1f} MB) "
                f"in {steps[-1].seconds}s"
            )

    report = {
        "allemanskartan": __version__,
        "regions": [
            {
                "id": r.id,
                "bbox_3006": r.bbox,
                **({"boundary_source": r.boundary_source} if r.boundary_source else {}),
            }
            for r in regions
        ],
        "dev": dev,
        "tools": {t.name: t.version for t in tools.TOOLS.values()},
        "java": java,
        "jobs": jobs,
        "peak_memory": memory.METRIC,  # what the steps' peak_mb measures
        "seconds": round(time.monotonic() - t_all, 2),
        "steps": [s.__dict__ for s in steps],
        "outputs": outputs,
    }
    if missing:
        report["missing_columns"] = missing
    if dem_squares:
        report["dem_source"] = str(dem_dir)
    if nvdb:
        report["nvdb_sources"] = [str(p) for p in nvdb]
        report["nvdb"] = street_names.provenance(nvdb)
        if nvdb_without_places:
            report["nvdb_without_places"] = nvdb_without_places
    if sources:
        report["overview_sources"] = {str(scale): str(path) for scale, path in sources.items()}
    if green:
        report["garmin_overview"] = "green"
    if topo1m_dir is not None:
        report["topo1m_source"] = str(topo1m_dir)
    (out_dir / "build-report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report
