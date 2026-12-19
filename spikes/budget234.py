"""Wide maps with the same content in about 100, 200 and 300 tiles (#234).

Continues standalone234.py: Wide 12 covers the Montana's 50 km view, Wide 514 does not.
Everything except the tile layout is shared with those maps. See spikes/budget234.md.
"""

import argparse
import json
import runpy
import shutil
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from allemanskartan import build, tools
from allemanskartan.products import PRODUCTS
from allemanskartan.verify import decode

wide = runpy.run_path(str(Path(__file__).with_name("standalone234.py")))
RUN_TOOL = build.run_tool
STEP = 2048  # splitter's tile grid in map units
SIZES = {5840: 100, 5841: 200, 5842: 300}
# Maps with the same content also at wider levels: tiles and those resolutions.
DEEP = {5843: (300, (14,)), 5844: (180, (14, 12))}


def halves(rect, centres):
    """Cut the longer side (on the ground) where it halves the production tiles."""
    y, x, top, right = rect
    axis = 0 if (top - y) >= (right - x) / 2 else 1  # a degree east is about half as long
    low, high = (y, top) if axis == 0 else (x, right)
    if high - low < 2 * STEP:
        raise ValueError(f"Cannot divide {rect}")
    values = sorted(c[axis] for c in centres)
    middle = values[len(values) // 2] if values else (low + high) // 2
    cut = min(max(round(middle / STEP) * STEP, low + STEP), high - STEP)
    first = (y, x, cut, right) if axis == 0 else (y, x, top, cut)
    second = (cut, x, top, right) if axis == 0 else (y, cut, top, right)
    return [
        (r, [c for c in centres if (c[axis] >= cut) == side])
        for side, r in ((False, first), (True, second))
    ]


def layout(folder, count):
    """Divide the 12 regions into `count` tiles, as dense in each place as the 514."""
    detail = wide["areas"](folder, False)
    centres = [((a + c) / 2, (b + d) / 2) for a, b, c, d in detail]
    parts = [
        (r, [c for c in centres if r[0] < c[0] < r[2] and r[1] < c[1] < r[3]])
        for r in wide["areas"](folder, True)
    ]
    while len(parts) < count:
        # The part with the most production tiles next; the list stays in south–north order.
        i = max(range(len(parts)), key=lambda i: len(parts[i][1]))
        parts[i : i + 1] = halves(*parts[i])
    return [r for r, _ in parts]


def labels(img):
    return Counter(
        f["properties"]["label"] for f in decode(img) if f["properties"]["kind"] == "point"
    )


def styles(product, deep=()):
    """The Wide style, with the resolutions in `deep` as wider levels. Returns files and levels."""
    files, levels = wide["styles"](product), wide["LEVELS"]
    if deep:
        for name in ("points", "lines", "polygons"):
            files[name] = files[name].replace("resolution 16-16", f"resolution {min(deep)}-16")
        wider = levels + "".join(f", {n}:{res}" for n, res in enumerate(deep, 3))
        files["options"] = files["options"].replace(levels, wider)
        levels = wider
    return files, levels


def check_deep(img, towns, deep):
    """Every type and town of level 2 must also be at the wider levels, and nothing closer in."""
    types, names, tiles = defaultdict(Counter), defaultdict(Counter), set()
    for f in decode(img):
        p = f["properties"]
        types[p["level"]][p["type"]] += 1
        tiles.add(p["tile"])
        if p["kind"] == "point":
            names[p["level"]][p["label"]] += 1
    print(img, len(tiles), dict(types))
    if set(types) != set(range(2, 3 + len(deep))):
        raise ValueError(f"{img}: levels {sorted(types)}")
    for level in types:
        if types[level].keys() != types[2].keys() or names[level] != towns:
            raise ValueError(f"{img}: level {level} lacks types or towns: {types[level]}")
    return len(tiles)


def keep_small_shapes(cmd, log):
    """mkgmap drops polygons below 8 pixels: half the sea and most forest at resolution 12."""
    if "--gmapsupp" in cmd:
        at = cmd.index("-jar") + 2
        cmd = [*cmd[:at], "--min-size-polygon=0", *cmd[at:]]
    return RUN_TOOL(cmd, log)


def make(args, fid, count, towns, java):
    deep = DEEP.get(fid, (count, ()))[1]
    bounds = layout(wide["LAYOUT"], count)
    product = replace(
        PRODUCTS["topo50"],
        name=f"AK234 Wide {count}" + "".join(f" L{res}" for res in deep[-1:]),
        family_id=fid,
        mapid_base=fid * 10000 + 1,
        transparent=True,
        draw_priority=28,
    )
    style, levels = styles(product, deep)
    product = replace(product, levels=levels)
    work = args.out / str(fid)
    work.mkdir()
    areas = work / "areas.list"
    areas.write_text(
        "".join(
            f"{product.mapid_base + i}: {a},{b} to {c},{d}\n"
            for i, (a, b, c, d) in enumerate(bounds)
        )
    )
    inputs = [args.inputs / "extra.osm.pbf", args.inputs / "green.osm.pbf"]
    build.split(java, inputs, work / "tiles", product, 2, 1600000, split_file=areas)
    tiles = sorted((work / "tiles").glob("*.osm.pbf"))
    build._write_style(work / "style", style)
    build.compile_img(java, tiles, work / "style", work / "img", product, 2, "2g")
    img = args.out / f"ak234-wide-{count}{''.join(f'-l{res}' for res in deep[-1:])}.img"
    shutil.copyfile(work / "img/gmapsupp.img", img)
    # Tiles over open water or Finland have no features, so count the compiled ones as well.
    drawn = check_deep(img, towns, deep) if deep else wide["check"](img, towns)
    if len(list((work / "img").glob(f"{fid}????.img"))) != count or drawn < count - 2:
        raise ValueError(f"{img}: tile count changed")
    return {
        "file": img.name,
        "family": fid,
        "tiles": count,
        "tiles_with_features": drawn,
        "bytes": img.stat().st_size,
        "sha256": tools.sha256_file(img),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs", type=Path, required=True, help="output of standalone234.py")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--deep", type=int, choices=DEEP, help="only this family, with wider levels"
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    towns = labels(args.inputs / "ak234-wide-12.img")
    java = tools.find_java()
    if args.deep and 12 in DEEP[args.deep][1]:
        build.run_tool = keep_small_shapes
    with ThreadPoolExecutor(3) as pool:
        made = list(
            pool.map(
                lambda s: make(args, *s, towns, java),
                ({args.deep: DEEP[args.deep][0]} if args.deep else SIZES).items(),
            )
        )
    (args.out / "maps.json").write_text(json.dumps(made, indent=1) + "\n")
    print(json.dumps(made, indent=1))


if __name__ == "__main__":
    main()
