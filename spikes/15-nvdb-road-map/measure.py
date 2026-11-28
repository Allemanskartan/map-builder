"""SPIKE (#116, #105 step 2a): measurements that decide the rules for the NVDB routing network.

For one municipality (Topografi 50 from the gpkg cache, NVDB from a full county file):

1. coverage – Topografi 50 road length (vaglinje 1801–1811) with no NVDB car link within
   COVER m, and with no NVDB link of any net within COVER m;
2. doubled paths – per Topografi 50 path type, the share of length within ALONG m of an NVDB
   cycle/footway link, and of an NVDB car link;
3. bridges – path × NVDB crossings, and how many fall on an NVDB bridge, underpass or tunnel
   (`NVDB_DK_O_25_Bro_och_tunnel`).

Usage: uv run python spikes/15-nvdb-road-map/measure.py <municipality> <nvdb county .gpkg>
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pyogrio
import shapely

from lm_garmin.administrative import named_regions

COVER, ALONG, STEP = 15.0, 10.0, 10.0
CACHE = Path.home() / ".cache/lm-garmin"
T50 = CACHE / "gpkg/kommunikation_sverige.gpkg"
PATHS = {"ovrig_vag": None}  # layer → types (None: all routable)


def read(gpkg, layer, bbox, cols, where=None):
    meta, _, wkb, f = pyogrio.raw.read(gpkg, layer=layer, bbox=bbox, columns=cols, where=where)
    if wkb is None or not len(wkb):
        return np.array([], dtype=object), {}
    return shapely.force_2d(shapely.from_wkb(wkb)), dict(zip(meta["fields"], f, strict=True))


def samples(g):
    n = max(1, int(g.length // STEP))
    return shapely.line_interpolate_point(g, (np.arange(n) + 0.5) / n, normalized=True)


def share_near(lines, tree, dist):
    """Length of `lines` whose sample points lie within `dist` of a tree geometry."""
    near = total = 0.0
    for g in lines:
        pts = samples(g)
        hit = np.zeros(len(pts), bool)
        idx_p, _ = tree.query(pts, predicate="dwithin", distance=dist)
        hit[np.unique(idx_p)] = True
        near += g.length * hit.mean()
        total += g.length
    return near, total


def main() -> None:
    mun, nvdb = sys.argv[1], Path(sys.argv[2])
    (region,) = named_regions("municipality", [mun], CACHE / "gpkg", CACHE / "admin-index.zip")
    bbox = region.bbox
    clip = region.geometry
    pad = (bbox[0] - 100, bbox[1] - 100, bbox[2] + 100, bbox[3] + 100)

    def inside(gs):
        gs = shapely.intersection(gs, clip) if clip is not None else gs
        return [p for g in gs for p in shapely.get_parts(g) if p.length > 0]

    out = {"municipality": region.name}
    net, nc = read(nvdb, "NVDB_DK_O_88_Vagtrafiknat", pad, ["Nattyp"])
    kind = np.array(nc["Nattyp"])
    car = shapely.STRtree(net[kind == "bilnät"])
    gc = shapely.STRtree(net[kind != "bilnät"])
    every = shapely.STRtree(net)

    # 1. Coverage of Topografi 50 roads.
    roads, rc = read(T50, "vaglinje", bbox, ["objekttypnr"], "objekttypnr BETWEEN 1801 AND 1811")
    by_type = defaultdict(lambda: [0.0, 0.0, 0.0])
    for g, t in zip(roads, rc["objekttypnr"], strict=True):
        for p in inside([g]):
            c, total = share_near([p], car, COVER)
            a, _ = share_near([p], every, COVER)
            by_type[int(t)][0] += total
            by_type[int(t)][1] += total - c
            by_type[int(t)][2] += total - a
    km = sum(v[0] for v in by_type.values()) / 1000
    out["roads_km"] = round(km, 1)
    out["roads_without_nvdb_car_km"] = round(sum(v[1] for v in by_type.values()) / 1000, 1)
    out["roads_without_any_nvdb_km"] = round(sum(v[2] for v in by_type.values()) / 1000, 1)
    out["roads_without_nvdb_car_by_type_km"] = {
        t: round(v[1] / 1000, 1) for t, v in sorted(by_type.items()) if v[1] > 50}

    # 2. Doubled walking/cycling networks.
    paths, pc = read(T50, "ovrig_vag", bbox, ["objekttypnr"], "objekttypnr <> 1848")
    per = defaultdict(lambda: [0.0, 0.0, 0.0])
    for g, t in zip(paths, pc["objekttypnr"], strict=True):
        for p in inside([g]):
            n_gc, total = share_near([p], gc, ALONG)
            n_car, _ = share_near([p], car, ALONG)
            per[int(t)][0] += total
            per[int(t)][1] += n_gc
            per[int(t)][2] += n_car
    out["paths"] = {t: {"km": round(v[0] / 1000, 1),
                        "along_nvdb_gc": round(v[1] / v[0], 3) if v[0] else 0,
                        "along_nvdb_car": round(v[2] / v[0], 3) if v[0] else 0}
                    for t, v in sorted(per.items())}

    # 3. Path × NVDB crossings on bridges, underpasses and tunnels.
    bt, bc = read(nvdb, "NVDB_DK_O_25_Bro_och_tunnel", pad, ["Konstruktion"])
    btree = shapely.STRtree(bt) if len(bt) else None
    cross = Counter()
    for g in inside(list(paths)):
        for i in every.query(g, predicate="intersects"):
            for p in shapely.get_parts(shapely.intersection(g, net[i])):
                if p.geom_type != "Point":
                    continue
                cross["total"] += 1
                if btree is not None:
                    hit = btree.query(p, predicate="dwithin", distance=2.0)
                    if len(hit):
                        cross[str(bc["Konstruktion"][hit[0]])] += 1
    out["path_crossings"] = dict(cross)
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
