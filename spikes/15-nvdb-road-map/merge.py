"""SPIKE (#105 step 2): one routable map – Topografi 50 picture, NVDB road network, LM paths.

Reads a Topografi 50 tile PBF from the build (stage `split`, all themes, `lm:*` tags) and the
NVDB PBF from `nvdb_osm.py`, and writes one PBF in which

- the NVDB ways are the routing network on roads (ids offset by NVDB_OFFSET),
- the Topografi 50 paths and trails (routable `ovrig_vag`/`cykelvaglinje` types) stay
  routable and are joined to the NVDB network:
  - where a path crosses an NVDB line, a shared node is inserted into both;
  - a path end within REACH metres of an NVDB line (and not on one) gets a short connector
    way (`lm:connector=yes`) to a node inserted on the nearest NVDB line,
- everything else is copied unchanged (the style draws Topografi 50 roads as plain lines).

Usage: uv run python spikes/15-nvdb-road-map/merge.py <lm tile.osm.pbf> <nvdb.osm.pbf> <out>
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import osmium
import shapely
from pyproj import Transformer

NVDB_OFFSET = 8_000_000_000
NEW_OFFSET = 9_000_000_000
REACH = 25.0  # m
ON = 0.5  # m: a point this close to a line is on it
PATH_LAYERS = {"ovrig_vag", "cykelvaglinje"}
NOT_ROUTABLE = {"1848"}  # winter trails


def main() -> None:
    lm_pbf, nv_pbf, out = map(Path, sys.argv[1:4])
    to_m = Transformer.from_crs(4326, 3006, always_xy=True)
    to_ll = Transformer.from_crs(3006, 4326, always_xy=True)
    stats = Counter()

    # NVDB network.
    nv_xy: dict[int, tuple[float, float]] = {}
    nv_ways: dict[int, list[int]] = {}
    nv_tags: dict[int, dict] = {}
    nv_rels = []
    for o in osmium.FileProcessor(str(nv_pbf)):
        if o.type_str() == "n":
            nv_xy[o.id + NVDB_OFFSET] = to_m.transform(o.location.lon, o.location.lat)
        elif o.type_str() == "w":
            nv_ways[o.id + NVDB_OFFSET] = [n.ref + NVDB_OFFSET for n in o.nodes]
            nv_tags[o.id + NVDB_OFFSET] = dict(o.tags)
        else:
            nv_rels.append((o.id + NVDB_OFFSET,
                            [(m.type, m.ref + NVDB_OFFSET, m.role) for m in o.members],
                            dict(o.tags)))
    wid = list(nv_ways)
    lines = [shapely.LineString([nv_xy[n] for n in nv_ways[w]]) for w in wid]
    tree = shapely.STRtree(lines)

    # Topografi 50 paths.
    lm_xy: dict[int, tuple[float, float]] = {}
    paths: dict[int, list[int]] = {}
    for o in osmium.FileProcessor(str(lm_pbf)).with_locations():
        if o.type_str() == "w":
            t = dict(o.tags)
            if t.get("lm:l") in PATH_LAYERS and t.get("lm:t") not in NOT_ROUTABLE:
                paths[o.id] = [n.ref for n in o.nodes]
                for n in o.nodes:
                    lm_xy[n.ref] = to_m.transform(n.lon, n.lat)

    new_xy: dict[int, tuple[float, float]] = {}
    next_id = [NEW_OFFSET]

    def node_at(x, y):
        next_id[0] += 1
        new_xy[next_id[0]] = (x, y)
        return next_id[0]

    # Points to insert per way: way id -> [(position along line, node id)].
    ins_nv: dict[int, list] = defaultdict(list)
    ins_lm: dict[int, list] = defaultdict(list)
    connectors = []

    for pid, ids in paths.items():
        pl = shapely.LineString([lm_xy[n] for n in ids])
        if pl.length == 0:
            continue
        for i in tree.query(pl, predicate="intersects"):
            for p in shapely.get_parts(shapely.intersection(pl, lines[i])):
                if p.geom_type != "Point":
                    continue
                n = node_at(p.x, p.y)
                ins_lm[pid].append((pl.project(p), n))
                ins_nv[wid[i]].append((lines[i].project(p), n))
                stats["crossings"] += 1
        for end in (ids[0], ids[-1]):
            p = shapely.Point(lm_xy[end])
            near = tree.query(p, predicate="dwithin", distance=REACH)
            if not len(near):
                continue
            i = min(near, key=lambda k: lines[k].distance(p))
            d = lines[i].distance(p)
            if d < ON:
                stats["ends_on_line"] += 1  # joined by a crossing point (or very close)
                continue
            s = lines[i].project(p)
            q = lines[i].interpolate(s)
            n = node_at(q.x, q.y)
            ins_nv[wid[i]].append((s, n))
            connectors.append((end, n))
            stats["connectors"] += 1

    def apply(ids, xy, extra):
        if not extra:
            return ids
        line = shapely.LineString([xy(n) for n in ids])
        pos = [line.project(shapely.Point(xy(n))) for n in ids]
        out = list(zip(pos, ids, strict=True))
        out += extra
        out.sort(key=lambda x: x[0])
        return [n for _, n in out]

    def nv_coord(n):
        return nv_xy.get(n) or new_xy[n]

    def lm_coord(n):
        return lm_xy.get(n) or new_xy[n]

    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    w = osmium.SimpleWriter(str(out))
    for o in osmium.FileProcessor(str(lm_pbf)):
        if o.type_str() == "n":
            w.add_node(o)
    for n, (x, y) in sorted(nv_xy.items()):
        lon, lat = to_ll.transform(x, y)
        w.add_node(osmium.osm.mutable.Node(id=n, location=(lon, lat)))
    for n, (x, y) in sorted(new_xy.items()):
        lon, lat = to_ll.transform(x, y)
        w.add_node(osmium.osm.mutable.Node(id=n, location=(lon, lat)))
    for o in osmium.FileProcessor(str(lm_pbf)):
        if o.type_str() == "w":
            if o.id in ins_lm:
                ids = apply(paths[o.id], lm_coord, ins_lm[o.id])
                w.add_way(osmium.osm.mutable.Way(id=o.id, nodes=ids, tags=dict(o.tags)))
            else:
                w.add_way(o)
    for wi in sorted(nv_ways):
        ids = apply(nv_ways[wi], nv_coord, ins_nv.get(wi))
        w.add_way(osmium.osm.mutable.Way(id=wi, nodes=ids, tags=nv_tags[wi]))
    cid = NEW_OFFSET
    for a, b in connectors:
        cid += 1
        w.add_way(osmium.osm.mutable.Way(id=cid, nodes=[a, b], tags={"lm:connector": "yes"}))
    for o in osmium.FileProcessor(str(lm_pbf)):
        if o.type_str() == "r":
            w.add_relation(o)
    for rid, members, tags in nv_rels:
        w.add_relation(osmium.osm.mutable.Relation(id=rid, members=members, tags=tags))
    w.close()
    stats["paths"] = len(paths)
    stats["nvdb_ways"] = len(nv_ways)
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
