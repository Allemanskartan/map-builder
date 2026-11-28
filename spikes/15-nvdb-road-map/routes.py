"""SPIKE (#105 step 1): GPX test routes for the NVDB test map on the Montana.

- C1–C5: the car tests from #99 (spikes/14-car-routing), snapped to NVDB car roads.
- T1–T3: three NVDB turn bans (ForbjudenSvang) – from 40 m before to 40 m after the via node;
  a correct route must not make the banned turn.
- W1: a walk from an NVDB street to a Topografi 50 path that is more than 150 m from any NVDB
  line, so the route must change from the NVDB map to the LM map.

Usage: uv run python spikes/15-nvdb-road-map/routes.py <nvdb.osm.pbf> <lm .img> <out.gpx>
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from xml.sax.saxutils import escape

import osmium
import shapely
from pyproj import Transformer

from lm_garmin.verify import decode

CAR = [
    ("C1 Marknadsv NO", "Two-way road between roundabouts: direct",
     [(59.4430, 18.0711), (59.4449, 18.0752)]),
    ("C2 Marknadsv SW", "The other direction: direct", [(59.4449, 18.0752), (59.4430, 18.0711)]),
    ("C3 Jarnvagsallen", "Against a one-way street: detour",
     [(59.4466, 18.1035), (59.4484, 18.1055)]),
    ("C4 TabyC Arninge", "Ramps and carriageways on E18", [(59.4439, 18.0700), (59.4598, 18.1360)]),
    ("C5 Arninge TabyC", "The other carriageway", [(59.4598, 18.1360), (59.4439, 18.0700)]),
]
W1_START = (59.4430, 18.0711)  # Stora Marknadsvägen, Täby C


def main() -> None:
    pbf, img, out = map(Path, sys.argv[1:4])
    to_m = Transformer.from_crs(4326, 3006, always_xy=True)
    to_ll = Transformer.from_crs(3006, 4326, always_xy=True)
    ways, car, all_lines, rels = {}, [], [], []
    for o in osmium.FileProcessor(str(pbf)).with_locations():
        if o.type_str() == "w":
            t = dict(o.tags)
            xy = [to_m.transform(n.lon, n.lat) for n in o.nodes]
            ways[o.id] = ([n.ref for n in o.nodes], xy, t)
            g = shapely.LineString(xy)
            all_lines.append(g)
            if t.get("nvdb:net") == "bil":
                car.append((g, t.get("name", "")))
        elif o.type_str() == "r":
            m = {mm.role: mm.ref for mm in o.members}
            rels.append((m["from"], m["via"], m["to"], dict(o.tags)))
    tree = shapely.STRtree([g for g, _ in car])

    def snap(lat, lon):
        p = shapely.Point(to_m.transform(lon, lat))
        g, name = car[tree.nearest(p)]
        q = g.interpolate(g.project(p))
        return (*reversed(to_ll.transform(q.x, q.y)), name, p.distance(q))

    rtes = []
    for name, desc, pts in CAR:
        rp = []
        for k, (lat, lon) in enumerate(pts):
            la, lo, road, d = snap(lat, lon)
            print(f"{name} {k}: {road or '(unnamed)'} ({d:.0f} m)")
            rp.append((la, lo, f"{name.split()[0]} {'start' if k == 0 else 'mal'}"))
        rtes.append((name, desc, rp))

    # Turn bans: from 40 m before the via node to 40 m after it.
    picked = 0
    for fr, via, to, tags in rels:
        if "except" in tags or fr not in ways or to not in ways:
            continue
        fids, fxy, ft = ways[fr]
        tids, txy, tt = ways[to]
        if ft.get("nvdb:net") != "bil" or tt.get("nvdb:net") != "bil":
            continue
        f, t = shapely.LineString(fxy), shapely.LineString(txy)
        fs = f.length - 40 if fids[-1] == via else 40
        ts = 40 if tids[0] == via else t.length - 40
        if f.length < 60 or t.length < 60:
            continue
        a, b = f.interpolate(fs), t.interpolate(ts)
        picked += 1
        label = f"T{picked}"
        rp = [(*reversed(to_ll.transform(a.x, a.y)), f"{label} start"),
              (*reversed(to_ll.transform(b.x, b.y)), f"{label} mal")]
        desc = (f"Turn ban {ft.get('name', '?')} -> {tt.get('name', '?')}: "
                "the route must not turn here")
        print(label, desc, rp)
        rtes.append((f"{label} sving {ft.get('name', '')[:10]}", desc, rp))
        if picked == 3:
            break

    # W1: nearest LM path point more than 150 m from any NVDB line, 0.8–2 km from the start.
    nv = shapely.STRtree(all_lines)
    s = shapely.Point(to_m.transform(W1_START[1], W1_START[0]))
    best = None
    for feat in decode(img):
        p = feat["properties"]
        if p["level"] != 0 or not p.get("road") or p["type"] not in ("0x16", "0xa", "0xe"):
            continue
        for lon, lat in feat["geometry"]["coordinates"][::3]:
            q = shapely.Point(to_m.transform(lon, lat))
            d = q.distance(s)
            if not 800 < d < 2000:
                continue
            gap = min(q.distance(all_lines[i]) for i in nv.query(q, predicate="dwithin",
                                                                    distance=150)) \
                if len(nv.query(q, predicate="dwithin", distance=150)) else math.inf
            if gap > 150 and (best is None or d < best[0]):
                best = (d, lat, lon)
    la, lo, road, _ = snap(*W1_START)
    rtes.append(("W1 gata till stig", "Walk from an NVDB street onto a Topografi 50 path",
                 [(la, lo, "W1 start"), (best[1], best[2], "W1 mal")]))
    print("W1 end", best)

    body = "\n".join(
        f"  <rte>\n    <name>{escape(n)}</name>\n    <desc>{escape(d)}</desc>\n"
        + "\n".join(f'    <rtept lat="{la:.6f}" lon="{lo:.6f}"><name>{escape(lb)}</name></rtept>'
                    for la, lo, lb in pts)
        + "\n  </rte>"
        for n, d, pts in rtes
    )
    out.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" '
                   'creator="lm-garmin spike" xmlns="http://www.topografix.com/GPX/1/1">\n'
                   f"{body}\n</gpx>\n")
    print(f"wrote {out} ({len(rtes)} routes)")


if __name__ == "__main__":
    main()
