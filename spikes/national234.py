"""National map the Montana can draw at every zoom: fewer tiles and wider levels (#234).

    national234.py build …             ordinary Sweden build with another layout and level table
    national234.py compare BASE IMG    against the #241 map

See spikes/national234.md.
"""

import argparse
import importlib
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from unittest import mock

from allemanskartan import build as build_mod
from allemanskartan import stylegen, tools
from allemanskartan.products import PRODUCTS
from allemanskartan.region import sweden

# A real import: the measuring runs in worker processes, which must find its functions.
sys.path.insert(0, str(Path(__file__).parent))
detail = vars(importlib.import_module("detail243"))
LAYOUT = Path(__file__).with_name("layout234")
FAMILY = 5845
MAPID_BASE = FAMILY * 10_000 + 1
NAME = "AK234 Sweden"
OUTPUT = "ak234-sweden.img"
WIDER = (14,)  # mkgmap allows 8 levels and production has 7
LEVELS = PRODUCTS["topo50"].levels + "".join(f", {n}:{r}" for n, r in enumerate(WIDER, 7))
RUN_TOOL = build_mod.run_tool
# No size filter at the added level: it would leave holes in sea and forest.
SIZES = "--polygon-size-limits=24:8,15:0"


def wider_rules(rules):
    """What the map draws at resolution 16 it also draws at the wider levels."""
    result = []
    for rule in rules:
        start, _, end = rule.resolution.partition("-")
        if rule.kind != "drop" and int(start) <= 16:
            low = min(WIDER)
            rule = replace(rule, resolution=f"{low}-{end}" if end else str(low))
        result.append(rule)
    return result


def run_tool(cmd, log):
    if "--gmapsupp" in cmd:
        at = cmd.index("-jar") + 2
        cmd = [*cmd[:at], SIZES, *cmd[at:]]
    return RUN_TOOL(cmd, log)


@contextmanager
def fewer_tiles():
    product = replace(
        PRODUCTS["topo50"],
        family_id=FAMILY,
        mapid_base=MAPID_BASE,
        name=NAME,
        levels=LEVELS,
        output=OUTPUT,
    )
    green = stylegen._green_rules
    patches = [
        mock.patch.dict(PRODUCTS, topo50=product),
        mock.patch.object(stylegen, "_green_rules", lambda *a: wider_rules(green(*a))),
        mock.patch.object(build_mod, "run_tool", run_tool),
        mock.patch.object(build_mod, "pack_regions", lambda *_: build_mod.Step("offline", 0)),
        mock.patch.object(build_mod, "write_offline", lambda *_: {}),
    ]
    for patch in patches:
        patch.start()
    try:
        yield
    finally:
        for patch in reversed(patches):
            patch.stop()


def build(gpkg_dir, region, out, cache, **options):
    if not (options.get("topo250_dir") and options.get("topo1m_dir")):
        raise ValueError("The overview needs Topografi 250 and 1M")
    with fewer_tiles():
        return build_mod.build(gpkg_dir, region, out, cache, ["topo50"], **options)


def problems(rows, found):
    """What is wrong with the level tables and the overview; an empty list is a pass."""
    bad = []
    want = [[int(n), int(b)] for n, b in (x.split(":") for x in LEVELS.split(", "))][::-1]
    dem = [[n, 3312 * 2**n] for n in range(len(want))]
    for r in rows:
        if "levels" in r and [x[:2] for x in r["levels"] if not x[2]] != want:
            bad.append(f"{r['name']}: levels {r['levels']}")
        if "dem" in r and r["dem"] != dem:
            bad.append(f"{r['name']}: DEM {r['dem']}")
        if r["ext"] == "RGN" and r["bytes"] >= 2**24:
            bad.append(f"{r['name']}: RGN {r['bytes']} bytes")
    counts = found["counts"]
    for level in range(7, 7 + len(WIDER)):
        if counts.get(level, {}).keys() != counts[6].keys():
            bad.append(f"types at level {level}: {counts.get(level, {}).keys() ^ counts[6].keys()}")
        towns = ("point", "0x400")
        if counts.get(level, {}).get(towns) != counts[6][towns]:
            bad.append(f"towns at level {level}")
    return bad


def compare(base, other):
    """Differences in content at levels 0–6 that another tile layout cannot explain."""
    bad = []
    for key in ("towns", "labels"):
        a, b = base[key], other[key]
        if key == "towns":  # positions are rounded to the tile's own grid
            a, b = (Counter((t, n) for t, n, *_ in v.elements()) for v in (a, b))
        lost, new = set(a) - set(b), set(b) - set(a)
        same = a == b
        print(
            f"{key}: {len(a)}, {len(b)}, {'identical' if same else (list(lost)[:9], list(new)[:9])}"
        )
        if not same:
            bad.append(key)
    sums = [sum(m["tiles"].values(), Counter()) for m in (base, other)]
    print("routing:", *map(dict, sums))
    if sums[0]["restrictions"] != sums[1]["restrictions"]:
        bad.append("turn restrictions")
    for level in range(7):
        a, b = base["sizes"][level], other["sizes"][level]
        if base["counts"][level].keys() != other["counts"][level].keys():
            bad.append(f"types at level {level}")
        drift = {k: (b[k] - a[k]) / a[k] for k in a if a[k]}
        worst = sorted(drift, key=lambda k: -abs(drift[k]))[:4]
        print(f"level {level}: {len(a)} types,", {k: f"{drift[k]:+.2%}" for k in worst})
        bad += [f"level {level} {k} {drift[k]:+.2%}" for k in drift if abs(drift[k]) > 0.02]
    return bad


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    cache = tools.cache_dir()
    b.add_argument("--gpkg-dir", type=Path, default=cache / "gpkg")
    for name in ("topo250-dir", "topo1m-dir", "nvdb-dir", "dem-dir", "out"):
        b.add_argument(f"--{name}", type=Path, required=True)
    b.add_argument("--layout", type=Path, default=LAYOUT)
    b.add_argument("--jobs", type=int, default=5, help="tiles are large: about 1.5 GB each")
    b.add_argument("--java-mem", default="8g")
    d = sub.add_parser("compare")
    d.add_argument("base", type=Path)
    d.add_argument("img", type=Path)
    args = vars(parser.parse_args())
    if args.pop("cmd") == "build":
        gpkg, out = args.pop("gpkg_dir"), args.pop("out")
        if out.exists():
            parser.error(f"{out} exists; use a new folder")
        report = build(gpkg, sweden(gpkg), out, cache, **args)
        for step in report["steps"]:
            print(step["name"], "reused" if step["cached"] else f"{step['seconds']} s")
        print(out / OUTPUT, tools.sha256_file(out / OUTPUT))
        return 0
    imgs = args["base"], args["img"]
    with ThreadPoolExecutor(2) as pool:
        found = list(pool.map(detail["measure"], imgs, [5, 5]))
        rows = list(pool.map(detail["tables"], imgs))
    for parts in zip(imgs, rows, found, strict=True):
        detail["describe"](*parts)
    bad = problems(rows[1], found[1]) + compare(*found)
    for problem in bad:
        print("FAIL", problem)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
