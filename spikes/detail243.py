"""National detail map ending at resolution 18, for the two-map trial in #234 (#243).

    detail243.py build …             ordinary Sweden build with a shorter level table
    detail243.py check IMG           level tables, DEM distances and no overview features
    detail243.py compare BASE IMG    levels 0–5, towns and routing against the #241 map

See spikes/detail243.md.
"""

import argparse
import json
import math
import os
import subprocess
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from unittest import mock

from allemanskartan import build as build_mod
from allemanskartan import stylegen, tools
from allemanskartan.products import PRODUCTS
from allemanskartan.region import sweden
from allemanskartan.verify import IMGDUMP, norm_type

FAMILY = 5833  # 5831 and 5832 are the wide maps of standalone234.py
MAPID_BASE = FAMILY * 10_000 + 1
NAME = "AK243 Detail 18"
OUTPUT = "ak243-detail-18.img"
LOWEST = 18
LEVELS = "0:24, 1:23, 2:22, 3:21, 4:20, 5:18"
DEM = [[level, 3312 * 2**level] for level in range(6)]
# Types only the overview rules (styles/topo50/overview) write.
OVERVIEW_TYPES = {"0x10e01", "0x10e02", "0x10e03", "0x10f09"}
TOWN_TYPES = {"0x400", "0x800"}
READER = Path(__file__).with_name("Levels243.java")


def detail_rules(rules):
    """Keep what each rule draws at resolution 18 and closer.

    Without this, mkgmap would move a 16-16 rule to the nearest level it has.
    """
    result = []
    for rule in rules:
        start, _, end = rule.resolution.partition("-")
        if rule.kind != "drop":
            if int(end or 24) < LOWEST:
                continue
            if int(start) < LOWEST:
                rule = replace(rule, resolution=f"{LOWEST}-{end}" if end else str(LOWEST))
        result.append(rule)
    return result


def renumbered(tiles, folder, base):
    """Links to the split tiles under this map's own tile numbers (mkgmap reads the name)."""
    folder.mkdir()
    links = []
    for tile in tiles:
        number = int(tile.name.split(".")[0]) - base + MAPID_BASE
        link = folder / f"{number}.osm.pbf"
        link.symlink_to(tile.resolve())
        links.append(link)
    return links


@contextmanager
def detail_only(reuse_only=False):
    """Make `build` write the detail-only map inside this block; nothing else changes.

    The product keeps the base map's first tile number, which is part of the split stage's
    cache key, so a build after the ordinary one compiles the very same tiles.
    """
    base = PRODUCTS["topo50"]
    product = replace(base, family_id=FAMILY, name=NAME, levels=LEVELS, output=OUTPUT)
    green, compile_img = stylegen._green_rules, build_mod.compile_img

    def compile_tiles(java, tiles, style_dir, work, *args):
        links = renumbered(tiles, work.parent / "renumbered", base.mapid_base)
        step = compile_img(java, links, style_dir, work, *args)
        for link in links:
            link.unlink()
        links[0].parent.rmdir()
        return step

    def refuse(*_, **__):
        raise build_mod.BuildError("--reuse-only: the convert and split stages are not cached")

    patches = [
        mock.patch.dict(PRODUCTS, topo50=product),
        mock.patch.object(stylegen, "_green_rules", lambda *a: detail_rules(green(*a))),
        mock.patch.object(build_mod, "compile_img", compile_tiles),
        # The region files are cut from the base map's tile numbers; this map has none.
        mock.patch.object(build_mod, "pack_regions", lambda *_: build_mod.Step("offline", 0)),
        mock.patch.object(build_mod, "write_offline", lambda *_: {}),
    ]
    if reuse_only:
        patches += [mock.patch.object(build_mod, n, refuse) for n in ("convert", "split")]
    for patch in patches:
        patch.start()
    try:
        yield
    finally:
        for patch in reversed(patches):
            patch.stop()


def build(gpkg_dir, region, out, cache, *, reuse_only=False, **options):
    if not (options.get("topo250_dir") and options.get("topo1m_dir")):
        raise ValueError("The #241 map needs Topografi 250 and 1M")
    with detail_only(reuse_only):
        return build_mod.build(gpkg_dir, region, out, cache, ["topo50"], **options)


# ---------------------------------------------------------------- checks


def tables(img):
    jar = tools.fetch(tools.TOOLS["mkgmap"])
    cmd = [tools.find_java(), "-cp", str(jar), str(READER), str(img)]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
    return [json.loads(line) for line in out.splitlines()]


def common(rows, key, pick=lambda v: v):
    """The distinct tables in the file with the number of tiles that have each."""
    return Counter(json.dumps(pick(r[key])) for r in rows if key in r)


def _size(kind, coords):
    """Length of a line in metres or area of a polygon in m², close enough for a comparison."""
    if kind == "point":
        return 0.0
    ring = coords[0] if kind == "polygon" else coords
    kx = 111_320 * math.cos(math.radians(ring[0][1]))
    if kind == "line":
        return sum(
            math.hypot((c - a) * kx, (d - b) * 111_320)
            for (a, b), (c, d) in zip(ring, ring[1:], strict=False)
        )
    x0, y0 = ring[0]
    return (
        abs(
            sum(
                (a - x0) * (d - y0) - (c - x0) * (b - y0)
                for (a, b), (c, d) in zip(ring, ring[1:], strict=False)
            )
        )
        * kx
        * 55_660
    )


def _decode(img, part, parts):
    """`verify.decode` for every `parts`-th tile, so several can run side by side."""
    source = IMGDUMP.read_text(encoding="utf-8")
    pick = '"TRE".equals(e.getExt())'
    if source.count(pick) != 1:
        raise ValueError("ImgDump.java lists its tiles in another way now")
    chosen = f"{pick} && Integer.parseInt(e.getName()) % {parts} == {part}"
    with tempfile.TemporaryDirectory() as folder:
        java = Path(folder) / "ImgDump.java"
        java.write_text(source.replace(pick, chosen), encoding="utf-8")
        jar = tools.fetch(tools.TOOLS["mkgmap"])
        cmd = [tools.find_java(), "-Xmx1g", "-cp", str(jar), str(java), str(img)]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, encoding="utf-8") as p:
            yield from map(json.loads, p.stdout)
        if p.returncode:
            raise RuntimeError(f"ImgDump failed on {img}")


def _measure(img, part, parts):
    counts, sizes = defaultdict(Counter), defaultdict(Counter)
    towns, labels, tiles = Counter(), set(), {}
    roads = Counter()
    for f in _decode(img, part, parts):
        p = f["properties"]
        tile = tiles.setdefault(int(p["tile"]) % 10_000, Counter())
        if f["type"] == "Tile":
            tile["route_centres"] += p["route_centres"]
            tile["restrictions"] += p["restrictions"]
            continue
        level, key = p["level"], (p["kind"], norm_type(p["type"]))
        counts[level][key] += 1
        sizes[level][key] += _size(p["kind"], f["geometry"]["coordinates"])
        if level == 0:
            if p["label"]:
                labels.add((p["kind"], p["label"]))
            if p.get("road"):
                tile["roads"] += 1
                tile["oneway"] += bool(p.get("oneway"))
                roads[key[1]] += 1
            if p["kind"] == "point" and key[1] in TOWN_TYPES:
                towns[(key[1], p["label"], *f["geometry"]["coordinates"])] += 1
    return dict(counts), dict(sizes), towns, labels, tiles, roads


def measure(img, parts=1):
    """Counts and sizes per level and type, and the towns, names and routing of level 0."""
    with ThreadPoolExecutor(parts) if parts == 1 else ProcessPoolExecutor(parts) as pool:
        results = list(pool.map(_measure, [img] * parts, range(parts), [parts] * parts))
    counts, sizes = defaultdict(Counter), defaultdict(Counter)
    towns, labels, tiles, roads = Counter(), set(), {}, Counter()
    for c, s, t, names, per_tile, r in results:
        for level in c:
            counts[level] += c[level]
            sizes[level].update(s[level])
        towns += t
        labels |= names
        tiles |= per_tile
        roads += r
    return {
        "counts": dict(counts),
        "sizes": dict(sizes),
        "towns": towns,
        "labels": labels,
        "tiles": tiles,
        "roads": roads,
    }


def problems(rows, found):
    """What is wrong with a detail-only map; an empty list is a pass."""
    bad = []
    levels = common(rows, "levels", lambda v: [x[:3] for x in v if not x[2]])
    want = [[int(n), int(b), False] for n, b in (x.split(":") for x in LEVELS.split(", "))][::-1]
    if set(levels) != {json.dumps(want)}:
        bad.append(f"level tables {dict(levels)}, expected {want}")
    dem = common(rows, "dem")
    if dem and set(dem) != {json.dumps(DEM)}:
        bad.append(f"DEM levels {dict(dem)}, expected {DEM}")
    names = [int(r["name"]) for r in rows if r["ext"] == "TRE"]
    if any(n // 10_000 != FAMILY for n in names) or len(names) != len(set(names)):
        bad.append("tile numbers outside the family")
    if set(found["counts"]) != set(range(6)):
        bad.append(f"features at levels {sorted(found['counts'])}")
    for level, counts in found["counts"].items():
        types = {t for _, t in counts}
        if overview := types & OVERVIEW_TYPES:
            bad.append(f"overview types {sorted(overview)} at level {level}")
        if ("polygon", "0x4b") not in counts:
            bad.append(f"no background at level {level}")
    return bad


def describe(img, rows, found):
    print(f"{img}: {len(found['tiles'])} tiles, {img.stat().st_size} bytes")
    print(
        "  levels [n, bits, inherited]:", dict(common(rows, "levels", lambda v: [x[:3] for x in v]))
    )
    print("  DEM [n, distance]:", dict(common(rows, "dem")))
    print("  index records (1 tiles, 5 cities, 7 streets, 11 POIs):", dict(common(rows, "mdr")))
    print("  routing:", dict(sum(found["tiles"].values(), Counter())))
    for level, counts in sorted(found["counts"].items()):
        kinds = Counter()
        for (kind, _), n in counts.items():
            kinds[kind] += n
        print(f"  level {level}: {dict(kinds)}")


def compare(base, other):
    """Print every difference at levels 0–5; return what a level change cannot explain."""
    bad = []
    for key in ("towns", "labels", "roads", "tiles"):
        same = base[key] == other[key]
        print(
            f"{key}: {'identical' if same else 'DIFFERENT'} ({len(base[key])}, {len(other[key])})"
        )
        if not same:
            bad.append(key)
            if key == "tiles":
                diff = [t for t in base[key] if base[key][t] != other[key].get(t)]
                print("  ", len(diff), [(t, base[key][t], other[key].get(t)) for t in diff[:5]])
            elif key == "roads":
                print("  ", base[key], other[key])
            else:
                a, b = set(base[key]), set(other[key])
                print("  ", len(a - b), list(a - b)[:10], len(b - a), list(b - a)[:10])
    for level in range(6):
        a, b = base["counts"][level], other["counts"][level]
        if a.keys() != b.keys():
            bad.append(f"types at level {level}: {a.keys() ^ b.keys()}")
        changed = [k for k in sorted(a.keys() | b.keys()) if a[k] != b[k]]
        print(f"level {level}: {len(a)} types, {len(changed)} with other piece counts")
        for k in sorted(a.keys() | b.keys()):
            sa, sb = base["sizes"][level][k], other["sizes"][level][k]
            drift = (sb - sa) / sa if sa else 0.0
            if a[k] != b[k] or abs(drift) > 1e-6:
                print(f"  {k[0]} {k[1]}: {a[k]} → {b[k]} pieces, size {drift:+.4%}")
            if k[0] == "point" and a[k] != b[k] or abs(drift) > 0.005:
                bad.append(f"level {level} {k}")
    return bad


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    cache = tools.cache_dir()
    b.add_argument("--gpkg-dir", type=Path, default=cache / "gpkg")
    for name in ("topo250-dir", "topo1m-dir", "nvdb-dir", "dem-dir", "out"):
        b.add_argument(f"--{name}", type=Path, required=True)
    b.add_argument("--layout", type=Path, default=Path(__file__).parents[1] / "layout/sweden")
    b.add_argument("--jobs", type=int, help="as in the #241 build, to reuse its tiles")
    b.add_argument("--reuse-only", action="store_true", help="stop if the tiles are not cached")
    c = sub.add_parser("check")
    c.add_argument("img", type=Path)
    d = sub.add_parser("compare")
    d.add_argument("base", type=Path)
    d.add_argument("img", type=Path)
    args = vars(parser.parse_args())
    cmd = args.pop("cmd")
    if cmd == "build":
        gpkg, out = args.pop("gpkg_dir"), args.pop("out")
        if out.exists():
            parser.error(f"{out} exists; use a new folder")
        report = build(gpkg, sweden(gpkg), out, cache, **args)
        for step in report["steps"]:
            print(step["name"], "reused" if step["cached"] else f"{step['seconds']} s")
        print(out / OUTPUT, tools.sha256_file(out / OUTPUT))
        return 0
    imgs = [args["img"]] if cmd == "check" else [args["base"], args["img"]]
    # One JVM and one Python process per part.
    found = [measure(img, max(1, (os.cpu_count() or 2) // 2)) for img in imgs]
    rows = [tables(img) for img in imgs]
    for parts in zip(imgs, rows, found, strict=True):
        describe(*parts)
    bad = problems(rows[-1], found[-1])
    if cmd == "compare":
        bad += compare(*found)
    for problem in bad:
        print("FAIL", problem)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
