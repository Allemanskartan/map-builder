"""SPIKE (#105 step 1): NVDB road network → OSM PBF for a small routable test map.

Builds the network from NVDB's own topology (`Net_VAG_Link`, `Net_VAG_Node`), not from
Topografi 50: every link becomes one or more ways, split where an attribute changes along
it, and links share an OSM node exactly where NVDB has a node – so grade-separated
crossings have no junction.

Attributes refer to a link sequence (`ELEMENT_ID` = `LINKSEQUENCE_OID`) with a measure range
0–1; a link covers part of its sequence (`START_MEASURE`–`END_MEASURE`). Ways are written in
sequence direction, so `DIRECTION` maps directly:

- Vagtrafiknat `Nattyp` bilnät / cykelnät / gångnät → `nvdb:net=bil|cykel|gang`
- ForbjudenFardriktning `Med` (forbidden along the sequence) → `oneway=-1`, `Mot` → `yes`;
  time-limited bans are ignored
- Hastighetsgrans `Hogsta_tillatna_hastighet` (lowest of the directions) → `maxspeed`
- FunkVagklass `Klass` 0–9 → `nvdb:class`; Motorvag / Motortrafikled → `nvdb:motorway`
- Gatunamn `Namn` → `name`
- ForbjudenSvang → `type=restriction` relations (from way, via node, to way); bans for some
  vehicles only and time-limited bans are skipped, `Galler_inte` → `except`

Usage: uv run python spikes/15-nvdb-road-map/nvdb_osm.py <nvdb county .gpkg> <out.osm.pbf>
       [--municipality 0160] [--pad 1500]
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import osmium
import pyogrio
import shapely
from pyproj import Transformer

from lm_garmin.administrative import named_regions

CURRENT = 99991231
EXCEPT = {"buss": "bus", "cykel": "bicycle", "moped": "moped", "moped klass II": "moped",
          "fordon i linjetrafik": "psv", "taxi": "taxi", "transporter": "delivery"}


def read_sql(gpkg, layer, bbox, cols):
    """For layers pyogrio cannot open (Net_VAG_*: geometry type with Z and M)."""
    x0, y0, x1, y1 = bbox
    with sqlite3.connect(gpkg) as c:
        rows = c.execute(
            f'SELECT t.geom, {", ".join(f"t.{k}" for k in cols)} FROM "{layer}" t '
            f'JOIN "rtree_{layer}_geom" r ON t.id = r.id '
            "WHERE r.maxx >= ? AND r.minx <= ? AND r.maxy >= ? AND r.miny <= ?",
            (x0, x1, y0, y1),
        ).fetchall()
    env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}
    geoms = [shapely.from_wkb(r[0][8 + env[(r[0][3] >> 1) & 7]:]) for r in rows]
    cols_out = {k: [r[i + 1] for r in rows] for i, k in enumerate(cols)}
    return shapely.force_2d(np.array(geoms, dtype=object)), cols_out


def read(gpkg, layer, bbox, cols):
    meta, _, wkb, f = pyogrio.raw.read(gpkg, layer=layer, bbox=bbox, columns=cols)
    if wkb is None or not len(wkb):
        return [], {}
    return shapely.force_2d(shapely.from_wkb(wkb)), dict(zip(meta["fields"], f, strict=True))


def timed(cols, i):
    keys = [k for k in cols if k.startswith("Tidsintervall__")]
    return any(cols[k][i] not in (None, "", 0) and cols[k][i] == cols[k][i] for k in keys)


def extents(gpkg, layer, bbox, value_cols, keep=lambda cols, i: True):
    """{element_id: [(start, end, row index)]} and the column arrays."""
    _, cols = read(gpkg, layer, bbox, ["ELEMENT_ID", "START_MEASURE", "END_MEASURE",
                                       "VALID_TO", *value_cols])
    out = defaultdict(list)
    for i, e in enumerate(cols.get("ELEMENT_ID", [])):
        if int(cols["VALID_TO"][i] or CURRENT) < CURRENT or not keep(cols, i):
            continue
        s, t = sorted((float(cols["START_MEASURE"][i]), float(cols["END_MEASURE"][i])))
        out[e].append((s, t, i))
    return out, cols


def at(ext, m):
    return [i for s, t, i in ext if s - 1e-9 <= m <= t + 1e-9]


def kmh(v):
    s = str(v or "").strip()
    return int(s) if s.isdigit() else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("gpkg", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--municipality", default="0160")
    ap.add_argument("--pad", type=float, default=1500)
    a = ap.parse_args()
    cache = Path.home() / ".cache/lm-garmin"
    (region,) = named_regions("municipality", [a.municipality], cache / "gpkg",
                              cache / "admin-index.zip")
    x0, y0, x1, y1 = region.bbox
    bbox = (x0 - a.pad, y0 - a.pad, x1 + a.pad, y1 + a.pad)
    g = a.gpkg

    lg, lc = read_sql(g, "Net_VAG_Link", bbox, ["LINKSEQUENCE_OID", "START_NODE_OID",
                                              "END_NODE_OID", "START_MEASURE", "END_MEASURE",
                                              "VALID_TO"])
    net, nc = extents(g, "NVDB_DK_O_88_Vagtrafiknat", bbox, ["Nattyp"])
    ow, oc = extents(g, "NVDB_DK_O_77_ForbjudenFardriktning", bbox, ["DIRECTION"],
                     keep=lambda c, i: not timed(c, i))
    sp, sc = extents(g, "NVDB_DK_O_48_Hastighetsgrans", bbox, ["Hogsta_tillatna_hastighet"])
    fk, fc = extents(g, "NVDB_DK_O_38_FunkVagklass", bbox, ["Klass"])
    nm, nmc = extents(g, "NVDB_DK_O_20_Gatunamn", bbox, ["Namn"])
    mw, _ = extents(g, "NVDB_DK_O_19_Motorvag", bbox, [])
    mt, _ = extents(g, "NVDB_DK_O_18_Motortrafikled", bbox, [])

    tr = Transformer.from_crs(3006, 4326, always_xy=True)
    node_id: dict[str, int] = {}
    nodes: list[tuple[int, float, float]] = []
    next_id = [1]

    coords: dict[int, tuple[float, float]] = {}

    def new_node(x, y):
        i = next_id[0]
        next_id[0] += 1
        lon, lat = tr.transform(x, y)
        nodes.append((i, lon, lat))
        coords[i] = (x, y)
        return i

    def nvdb_node(oid, x, y):
        if oid not in node_id:
            node_id[oid] = new_node(x, y)
        return node_id[oid]

    ways = []  # (id, [node ids], tags)
    link_ways = defaultdict(list)  # seq -> [(m0, m1, way index, first node, last node)]
    stats = Counter()
    for k, geom in enumerate(lg):
        if int(lc["VALID_TO"][k] or CURRENT) < CURRENT or geom is None or geom.is_empty:
            continue
        seq = lc["LINKSEQUENCE_OID"][k]
        ms, me = float(lc["START_MEASURE"][k]), float(lc["END_MEASURE"][k])
        line = geom if geom.geom_type == "LineString" else shapely.line_merge(geom)
        if line.geom_type != "LineString":
            stats["multipart_links"] += 1
            continue
        a_node, b_node = lc["START_NODE_OID"][k], lc["END_NODE_OID"][k]
        if ms > me:  # geometry against the sequence: write it in sequence direction
            line, ms, me, a_node, b_node = line.reverse(), me, ms, b_node, a_node
        cuts = {ms, me}
        for ext in (net.get(seq, ()), ow.get(seq, ()), sp.get(seq, ()), fk.get(seq, ()),
                    nm.get(seq, ()), mw.get(seq, ()), mt.get(seq, ())):
            for s, t, _ in ext:
                cuts.update(m for m in (s, t) if ms < m < me)
        cuts = sorted(cuts)
        c0 = shapely.get_coordinates(line)
        first = nvdb_node(a_node, *c0[0])
        last_end = nvdb_node(b_node, *c0[-1])
        prev = first
        for p0, p1 in zip(cuts, cuts[1:], strict=False):
            if p1 - p0 < 1e-9:
                continue
            mid = (p0 + p1) / 2
            nets = {nc["Nattyp"][i] for i in at(net.get(seq, ()), mid)}
            if not nets:
                stats["no_net_m"] += line.length * (p1 - p0) / (me - ms)
                prev = None
                continue
            f0, f1 = (p0 - ms) / (me - ms), (p1 - ms) / (me - ms)
            piece = shapely.LineString(_substring(c0, line, f0, f1))
            pc = shapely.get_coordinates(piece)
            start = prev if prev is not None else new_node(*pc[0])
            end = last_end if p1 >= me - 1e-9 else new_node(*pc[-1])
            ids = [start, *(new_node(x, y) for x, y in pc[1:-1]), end]
            tags = {"nvdb:net": "bil" if "bilnät" in nets else
                    "cykel" if "cykelnät" in nets else "gang"}
            dirs = {oc["DIRECTION"][i] for i in at(ow.get(seq, ()), mid)}
            if dirs == {"Med"}:
                tags["oneway"] = "-1"
            elif dirs == {"Mot"}:
                tags["oneway"] = "yes"
            speeds = [kmh(sc["Hogsta_tillatna_hastighet"][i]) for i in at(sp.get(seq, ()), mid)]
            speeds = [s for s in speeds if s]
            if speeds:
                tags["maxspeed"] = str(min(speeds))
            cls = [int(fc["Klass"][i]) for i in at(fk.get(seq, ()), mid)
                   if fc["Klass"][i] is not None]
            if cls:
                tags["nvdb:class"] = str(min(cls))
            names = [nmc["Namn"][i] for i in at(nm.get(seq, ()), mid) if nmc["Namn"][i]]
            if names:
                tags["name"] = names[0]
            if at(mw.get(seq, ()), mid):
                tags["nvdb:motorway"] = "motorväg"
            elif at(mt.get(seq, ()), mid):
                tags["nvdb:motorway"] = "motortrafikled"
            ways.append((len(ways) + 1, ids, tags))
            link_ways[seq].append((p0, p1, len(ways) - 1, ids[0], ids[-1]))
            stats["ways"] += 1
            stats[f"km_{tags['nvdb:net']}"] += piece.length / 1000
            if "oneway" in tags:
                stats["km_oneway"] += piece.length / 1000
            prev = end

    # Turn restrictions.
    _, rc = read(g, "NVDB_DK_O_76_ForbjudenSvang", bbox, None)
    rels = []
    for i in range(len(rc.get("ELEMENT_ID", []))):
        stats["turn_bans"] += 1
        if int(rc["VALID_TO"][i] or CURRENT) < CURRENT or timed(rc, i):
            stats["turn_bans_timed"] += 1
            continue
        if rc["Galler_fordon1"][i]:
            stats["turn_bans_some_vehicles"] += 1
            continue
        fseq, tseq = rc["FROM_LINKSEQUENCE_OID"][i], rc["TO_LINKSEQUENCE_OID"][i]
        fr = sorted((float(rc["FROM_FROM_MEASURE"][i]), float(rc["FROM_TO_MEASURE"][i])))
        to = sorted((float(rc["TO_FROM_MEASURE"][i]), float(rc["TO_TO_MEASURE"][i])))
        fw = [w for w in link_ways.get(fseq, ()) if w[0] < fr[1] + 1e-9 and w[1] > fr[0] - 1e-9]
        tw = [w for w in link_ways.get(tseq, ()) if w[0] < to[1] + 1e-9 and w[1] > to[0] - 1e-9]
        found = None
        for f in fw:
            for t in tw:
                via = {f[3], f[4]} & {t[3], t[4]}
                if via and f[2] != t[2]:
                    found = (f[2], next(iter(via)), t[2])
        if not found:
            stats["turn_bans_unmatched"] += 1
            continue
        ex = {EXCEPT.get(rc[k][i]) for k in ("Galler_inte_fordon_trafikant1",
                                              "Galler_inte_fordon_trafikant2",
                                              "Galler_inte_fordon_trafikant3") if rc[k][i]}
        tags = {"type": "restriction", "restriction": turn_kind(ways, coords, *found)}
        if ex - {None}:
            tags["except"] = ";".join(sorted(ex - {None}))
        rels.append((len(rels) + 1, found, tags))
        stats["turn_bans_written"] += 1

    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.unlink(missing_ok=True)
    w = osmium.SimpleWriter(str(a.out))
    for i, lon, lat in nodes:
        w.add_node(osmium.osm.mutable.Node(id=i, location=(lon, lat)))
    for i, ids, tags in ways:
        w.add_way(osmium.osm.mutable.Way(id=i, nodes=ids, tags=tags))
    for i, (fw_, via, tw_), tags in rels:
        members = [("w", ways[fw_][0], "from"), ("n", via, "via"), ("w", ways[tw_][0], "to")]
        w.add_relation(osmium.osm.mutable.Relation(id=i, members=members, tags=tags))
    w.close()
    stats["nodes"] = len(nodes)
    print(json.dumps({k: round(v, 1) if isinstance(v, float) else v for k, v in stats.items()},
                     indent=1, ensure_ascii=False))


def turn_kind(ways, coords, fw, via, tw):
    """OSM restriction type for the turn from way fw over node via onto way tw.

    mkgmap drops a restriction whose type does not match the angle between the ways, so
    the type comes from the geometry: the heading into the via node along the from way and
    out of it along the to way.
    """
    f, t = ways[fw][1], ways[tw][1]
    a = coords[f[-2]] if f[-1] == via else coords[f[1]]
    b = coords[t[1]] if t[0] == via else coords[t[-2]]
    v = coords[via]
    h_in = math.atan2(v[1] - a[1], v[0] - a[0])
    h_out = math.atan2(b[1] - v[1], b[0] - v[0])
    turn = math.degrees((h_out - h_in + math.pi) % (2 * math.pi) - math.pi)  # + = left
    if abs(turn) <= TURN_STRAIGHT:
        return "no_straight_on"
    if abs(turn) >= TURN_U:
        return "no_u_turn"
    return "no_left_turn" if turn > 0 else "no_right_turn"


TURN_STRAIGHT, TURN_U = 45, 150  # degrees


def _substring(coords, line, f0, f1):
    """Coordinates of the part of `line` between normalised positions f0 and f1."""
    d = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(coords, axis=0).T))])
    L = d[-1]
    a, b = f0 * L, f1 * L
    out = [tuple(line.interpolate(a).coords[0])]
    out += [tuple(c) for c, dd in zip(coords, d, strict=True) if a < dd < b]
    out.append(tuple(line.interpolate(b).coords[0]))
    if len(out) == 2 and math.isclose(out[0][0], out[1][0]) and math.isclose(out[0][1], out[1][1]):
        out[1] = (out[1][0] + 0.01, out[1][1])
    return out


if __name__ == "__main__":
    main()
