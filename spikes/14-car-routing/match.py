"""How well do NVDB one-way and speed attributes match Topografi 50 roads? (#99, spike)

Samples every Topografi 50 car road (vaglinje 1801–1811) every STEP metres. At each sample
the NVDB pieces within BUFFER metres that run within MAX_ANGLE of the road are candidates:

- `bilnät` (Vagtrafiknat): is there a car road in NVDB at all;
- ForbjudenFardriktning: the forbidden travel direction, turned into "allowed forward",
  "allowed backward" (along the Topografi 50 line) or "both" when both are forbidden nearby
  (a divided road drawn as one line);
- Hastighetsgrans: the speed limit (max over the candidates; ambiguous if they differ).

A segment is unambiguous for an attribute when at least AGREE of its covered samples give the
same value. Prints per area: km, coverage, one-way and speed agreement, and how many segments
change value along the way (they would have to be split).

usage: uv run python spikes/14-car-routing/match.py T50.gpkg NVDB.gpkg AREA
"""

import math
import sys
from collections import Counter, defaultdict

import numpy as np
import pyogrio
import shapely

AREAS = {
    "taby": (664000, 6584000, 680000, 6600000),
    "storuman": (480000, 7220000, 620000, 7320000),
}
CAR = set(range(1801, 1812))
STEP, BUFFER, MAX_ANGLE, AGREE = 10.0, 15.0, 30.0, 0.8


def read(gpkg, layer, bbox, cols, where=None):
    meta, _, wkb, f = pyogrio.raw.read(gpkg, layer=layer, bbox=bbox, columns=cols, where=where)
    return shapely.force_2d(shapely.from_wkb(wkb)), dict(zip(meta["fields"], f))


def directed(g):
    """Unit direction vector of each NVDB line from its first to last vertex (single part)."""
    c = shapely.get_coordinates(g)
    v = c[-1] - c[0]
    n = np.hypot(*v)
    return v / n if n else v


def local_dir(line, s):
    a = shapely.line_interpolate_point(line, max(s - 2, 0))
    b = shapely.line_interpolate_point(line, min(s + 2, line.length))
    v = np.array([b.x - a.x, b.y - a.y])
    n = np.hypot(*v)
    return v / n if n else v


def near_dir(g, p):
    """Direction of NVDB line g at the point nearest p."""
    s = g.project(p)
    return local_dir(g, s)


class Layer:
    def __init__(self, geoms, values):
        parts, vals = [], []
        for g, v in zip(geoms, values):
            if g is None:
                continue
            for p in shapely.get_parts(g):
                if p.length > 0:
                    parts.append(p)
                    vals.append(v)
        self.g = np.array(parts, dtype=object)
        self.v = vals
        self.tree = shapely.STRtree(self.g)

    def at(self, p, d):
        """(value, cos) of candidates along direction d near point p."""
        out = []
        for i in self.tree.query(p, predicate="dwithin", distance=BUFFER):
            c = float(np.dot(near_dir(self.g[i], p), d))
            if abs(c) >= math.cos(math.radians(MAX_ANGLE)):
                out.append((self.v[i], c))
        return out


def main():
    t50, nvdb, area = sys.argv[1], sys.argv[2], sys.argv[3]
    bbox = AREAS[area]
    pad = (bbox[0] - 50, bbox[1] - 50, bbox[2] + 50, bbox[3] + 50)
    roads, f = read(t50, "vaglinje", bbox, ["objekttypnr"])
    types = f["objekttypnr"]
    g, f = read(nvdb, "NVDB_DK_O_88_Vagtrafiknat", pad, ["Nattyp"], "Nattyp = 'bilnät'")
    net = Layer(g, [1] * len(g))
    g, f = read(nvdb, "NVDB_DK_O_77_ForbjudenFardriktning", pad, ["DIRECTION", "Tidsintervall__Startdag1", "Tidsintervall__Klockslag__Starttid__Timme11"])
    timed = [bool(a) or (b is not None and b == b and b != 0) for a, b in zip(f["Tidsintervall__Startdag1"], f["Tidsintervall__Klockslag__Starttid__Timme11"])]
    ow = Layer(g, [(d, t) for d, t in zip(f["DIRECTION"], timed)])
    g, f = read(nvdb, "NVDB_DK_O_48_Hastighetsgrans", pad, ["Hogsta_tillatna_hastighet"])
    sp = Layer(g, list(f["Hogsta_tillatna_hastighet"]))
    print(f"== {area}: NVDB bilnät {len(net.g)}, one-way pieces {len(ow.g)} (timed {sum(timed)}), speed pieces {len(sp.g)}")

    km = Counter()
    seg = Counter()
    ow_kinds = Counter()
    speeds = Counter()
    for line, t in zip(roads, types):
        if line is None or int(t) not in CAR:
            continue
        for part in shapely.get_parts(line):
            L = part.length
            n = max(1, int(L // STEP))
            samples_cov, samples_ow, samples_sp = 0, [], []
            for k in range(n):
                s = (k + 0.5) * L / n
                p = shapely.line_interpolate_point(part, s)
                d = local_dir(part, s)
                if not net.at(p, d):
                    continue
                samples_cov += 1
                # one-way: forbidden 'Med' = forbidden along the NVDB line
                fwd_forbidden = bwd_forbidden = False
                for (direction, tm), c in ow.at(p, d):
                    if tm:
                        continue  # time-limited bans: ignore (the device cannot use them)
                    along = (direction == "Med") == (c > 0)  # forbidden along the T50 line
                    if along:
                        fwd_forbidden = True
                    else:
                        bwd_forbidden = True
                samples_ow.append(
                    "both" if not (fwd_forbidden or bwd_forbidden)
                    else "split" if fwd_forbidden and bwd_forbidden
                    else "backward" if fwd_forbidden else "forward"
                )
                v = {val for val, _ in sp.at(p, d) if val}
                samples_sp.append(max(v, key=lambda x: int(x) if str(x).isdigit() else 5) if v else None)
                if len(v) > 1:
                    samples_sp[-1] = "ambig"
            km["all"] += L
            seg["all"] += 1
            if samples_cov == 0:
                km["no_nvdb"] += L
                continue
            km["covered"] += L * samples_cov / n
            seg["covered"] += 1
            for name, smp, store in (("ow", samples_ow, ow_kinds), ("sp", samples_sp, speeds)):
                c = Counter(smp)
                top, cnt = c.most_common(1)[0]
                if cnt / len(smp) >= AGREE and top not in ("ambig", None, "split"):
                    seg[f"{name}_ok"] += 1
                    km[f"{name}_ok"] += L
                    store[top] += L
                else:
                    seg[f"{name}_mixed"] += 1
                    km[f"{name}_mixed"] += L
                    if name == "ow":
                        ow_kinds["mixed:" + "/".join(sorted(c))] += L
                if len(set(smp)) > 1:
                    seg[f"{name}_changes"] += 1
    a = km["all"]
    print(f"  roads {seg['all']} segments, {a/1000:.0f} km; without NVDB bilnät {km['no_nvdb']/a:.1%}; covered length {km['covered']/a:.1%}")
    for name in ("ow", "sp"):
        print(f"  {name}: unambiguous {km[name+'_ok']/a:.1%} of km ({seg[name+'_ok']} seg), mixed {seg[name+'_mixed']} seg, segments that change value {seg[name+'_changes']}")
    print("  one-way km:", {k: round(v / 1000, 1) for k, v in ow_kinds.most_common(8)})
    print("  speed km:", {k: round(v / 1000, 1) for k, v in speeds.most_common(10)})


main()
