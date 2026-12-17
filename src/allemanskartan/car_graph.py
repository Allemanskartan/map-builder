"""Car routing graph for the website (issue #182, allemanskartan.se #79 and #80).

The site routes by car in the browser, with no routing server: it loads this graph into typed
arrays and runs a shortest-path search on travel time. The graph is the NVDB road network
the Garmin map routes on (`nvdb_vagnat.osm.pbf` of the convert stage, whose ways use the
join nodes of `kommunikation.osm.pbf`), so both give the same roads.

- **Ways.** `lm:net=bil`, except ways closed to motor vehicles (`lm:stangd`). Ways are split
  where they meet another way or end; those points are the graph's nodes, in Morton order
  so that nearby nodes sit together in the file.
- **Arcs.** One per direction of travel: `oneway=yes` along the way, `-1` against it. Of two
  parallel arcs between the same nodes the faster is kept.
- **Time.** Length / (`maxspeed` × `CLASS_FACTOR[lm:klass]`): a car keeps below the limit,
  more so on small roads. Ferries go at a speed by the length of their line, plus a wait
  when boarding from land (`FERRY`).
- **Roundabouts.** Arcs on a way with `junction=roundabout` carry a flag, so the site can
  give one instruction with the exit's number instead of a turn at each arm (#203).
- **Ramps.** Arcs on a way with `lm:ramp=yes` (NVDB link role *Gren* of a numbered road)
  carry a flag, so the site can say *Ta avfarten* and *Kör upp på* for shallow forks (#202).
- **Turn bans.** Each `type=restriction` relation becomes pairs of arcs (into the via node,
  out of it) that a route must not take in a row. `only_*` bans every other way out.
- **Shape.** The road between two nodes, simplified to `SHAPE_TOLERANCE` metres, in a file
  of its own (`car-shape.bin`) so that the route line follows the bends.
- **Posted limits.** The signed limit of each arc's direction of travel (`lm:hastighet_fram`
  or `_bak`), kept apart from the routing time, in a file of its own (`car-limits.bin`) tied
  to the graph by a checksum, so the site can show a speed sign (#200).
- **Names.** The `name` of each arc's way: the street name, or the road number where the road
  has no street name or is a motorway (#143), in a file of its own (`car-names.bin`) tied to
  the graph the same way, so the site can say which road a turn leads onto (#212).

Format: docs/car-graph.md. The build writes `car-graph.bin`, `car-shape.bin`,
`car-limits.bin`, `car-names.bin` and `car-graph.json` to <out>/web/car-graph/.
"""

from __future__ import annotations

import array
import json
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import osmium
import shapely

VERSION = 1
GRAPH_MAGIC = 0x47434B41  # "AKCG" little-endian
SHAPE_MAGIC = 0x53434B41  # "AKCS"
WAY_FILE, NODE_FILE = "nvdb_vagnat.osm.pbf", "kommunikation.osm.pbf"
LIMITS_MAGIC = 0x4C434B41  # "AKCL"
LIMITS_VERSION = 1
GRAPH, SHAPE, META = "car-graph.bin", "car-shape.bin", "car-graph.json"
LIMITS = "car-limits.bin"
NAMES_MAGIC = 0x4E434B41  # "AKCN"
NAMES_VERSION = 1
NAMES = "car-names.bin"

# Share of the speed limit a car keeps, by functional road class (lm:klass 0–9).
CLASS_FACTOR = (0.95, 0.92, 0.9, 0.88, 0.85, 0.82, 0.78, 0.75, 0.7, 0.6)
DEFAULT_KMH = 50  # a way without maxspeed
# Ferries by the length of their line: (from km, km/h, minutes waiting when boarding from land).
FERRY = ((0, 12, 10), (5, 20, 15), (20, 35, 30), (50, 50, 30))
SHAPE_TOLERANCE = 5.0  # metres
FERRY_BIT, MOTORWAY_BIT, TWIN_BIT = 1, 2, 4  # TWIN: the shape is the reverse arc's, reversed
ROUNDABOUT_BIT = 8  # the arc runs on a roundabout (NVDB Cirkulationsplats, #203)
RAMP_BIT = 16  # the arc runs on a ramp (NVDB Vägnummer link role Gren, #202)
EARTH_R = 6371008.8
# Posted limits (#200): km/h per arc, 0 where there is no numeric limit; why, in these bits.
LIMIT_CONDITIONAL = 1  # NVDB has a deviating limit at certain times or for certain vehicles
LIMIT_WALKING = 2  # gångfart: walking pace, no number
LIMIT_VARIABLE = 4  # varierande: set by variable signs
LIMIT_CONFLICT = 8  # speed rows that disagree
LIMIT_WORDS = {"gångfart": LIMIT_WALKING, "varierande": LIMIT_VARIABLE, "konflikt": LIMIT_CONFLICT}


def posted_limit(value: str | None, conditional: bool) -> tuple[int, int]:
    """(km/h, info bits) of an `lm:hastighet_*` value; (0, 0) where there is none."""
    info = LIMIT_CONDITIONAL if conditional else 0
    if value and value.isdigit() and 0 < int(value) < 256:
        return int(value), info
    return 0, info | LIMIT_WORDS.get(value or "", 0)


@dataclass
class Ways:
    """Car ways read from the convert stage, as flat arrays."""

    ids: array.array = field(default_factory=lambda: array.array("q"))  # node id per point
    lon: array.array = field(default_factory=lambda: array.array("i"))  # 1e-7 degrees
    lat: array.array = field(default_factory=lambda: array.array("i"))
    start: array.array = field(default_factory=lambda: array.array("q", [0]))
    way_id: array.array = field(default_factory=lambda: array.array("q"))
    oneway: array.array = field(default_factory=lambda: array.array("b"))
    kmh: array.array = field(default_factory=lambda: array.array("B"))
    klass: array.array = field(default_factory=lambda: array.array("B"))
    flags: array.array = field(default_factory=lambda: array.array("B"))
    # Posted limit and its info bits (#200), along and against the way.
    limit: array.array = field(default_factory=lambda: array.array("B"))  # 2 per way
    limit_info: array.array = field(default_factory=lambda: array.array("B"))
    # The way's name (#212), "" for none.
    name: list[str] = field(default_factory=list)
    # (from way, via node, to way, kind)
    restrictions: list[tuple[int, int, int, str]] = field(default_factory=list)
    closed: int = 0
    unlocated: int = 0


class _Reader(osmium.SimpleHandler):
    def __init__(self, ways: Ways, offset: int):
        super().__init__()
        self.w = ways
        self.offset = offset  # keeps node and way ids of separate regions apart

    def way(self, w):
        t = w.tags
        if t.get("lm:net") != "bil":
            return
        if "lm:stangd" in t:
            self.w.closed += 1
            return
        pts = []
        for n in w.nodes:
            if not n.location.valid():
                self.w.unlocated += 1
                return
            pts.append((n.ref, n.location.x, n.location.y))
        if len(pts) < 2:
            return
        W = self.w
        for ref, x, y in pts:
            W.ids.append(ref + self.offset)
            W.lon.append(x)
            W.lat.append(y)
        W.start.append(len(W.ids))
        W.way_id.append(w.id + self.offset)
        ow = t.get("oneway")
        W.oneway.append(1 if ow == "yes" else -1 if ow == "-1" else 0)
        speed = t.get("maxspeed", "")
        W.kmh.append(min(int(speed), 255) if speed.isdigit() else DEFAULT_KMH)
        k = t.get("lm:klass", "")
        W.klass.append(int(k) if k.isdigit() and int(k) < len(CLASS_FACTOR) else 9)
        W.flags.append(
            (FERRY_BIT if t.get("lm:farja") == "yes" else 0)
            | (MOTORWAY_BIT if "lm:motorvag" in t else 0)
            | (ROUNDABOUT_BIT if t.get("junction") == "roundabout" else 0)
            | (RAMP_BIT if t.get("lm:ramp") == "yes" else 0)
        )
        for side in ("fram", "bak"):
            kmh, info = posted_limit(
                t.get(f"lm:hastighet_{side}"), t.get(f"lm:hastighet_{side}_villkor") == "yes"
            )
            W.limit.append(kmh)
            W.limit_info.append(info)
        # A name never holds a line break, which separates the names in car-names.bin.
        W.name.append(" ".join(t.get("name", "").split()))

    def relation(self, r):
        kind = r.tags.get("restriction", "")
        if r.tags.get("type") != "restriction" or not kind.startswith(("no_", "only_")):
            return
        role = {m.role: m for m in r.members}
        f, via, to = role.get("from"), role.get("via"), role.get("to")
        if not (f and via and to) or f.type != "w" or to.type != "w" or via.type != "n":
            return
        self.w.restrictions.append(
            (f.ref + self.offset, via.ref + self.offset, to.ref + self.offset, kind)
        )


def read(dirs: Iterable[Path]) -> Ways:
    """Car ways and turn bans of one or more convert-stage folders (one per region).

    Regions are not joined to each other: their node ids are unrelated."""
    ways = Ways()
    for i, d in enumerate(dirs):
        idx = osmium.index.create_map("flex_mem")
        locations = osmium.NodeLocationsForWays(idx)
        locations.ignore_errors()
        osmium.apply(
            osmium.io.Reader(str(d / NODE_FILE), osmium.osm.osm_entity_bits.NODE), locations
        )
        osmium.apply(osmium.io.Reader(str(d / WAY_FILE)), locations, _Reader(ways, i << 40))
    return ways


def _metres(lon_a, lat_a, lon_b, lat_b):
    la, lb = np.radians(lat_a), np.radians(lat_b)
    h = (
        np.sin((lb - la) / 2) ** 2
        + np.cos(la) * np.cos(lb) * np.sin(np.radians(lon_b - lon_a) / 2) ** 2
    )
    return 2 * EARTH_R * np.arcsin(np.sqrt(np.minimum(h, 1.0)))


def _morton(lon, lat):
    def spread(v):
        v = v.astype(np.uint64) & np.uint64(0xFFFF)
        for s, m in ((8, 0x00FF00FF), (4, 0x0F0F0F0F), (2, 0x33333333), (1, 0x55555555)):
            v = (v | (v << np.uint64(s))) & np.uint64(m)
        return v

    x = ((lon - lon.min()) / max(np.ptp(lon), 1e-9) * 65535).round()
    y = ((lat - lat.min()) / max(np.ptp(lat), 1e-9) * 65535).round()
    return spread(x) | (spread(y) << np.uint64(1))


def varints(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """LEB128 bytes of non-negative integers below 2**35, and the byte count of each."""
    v = values.astype(np.uint64)
    n = np.ones(len(v), np.int64)
    for bits in (7, 14, 21, 28):
        n += v >= np.uint64(1 << bits)
    out = np.empty(int(n.sum()), np.uint8)
    at = np.cumsum(n) - n
    for k in range(5):
        sel = n > k
        byte = (v[sel] >> np.uint64(7 * k)) & np.uint64(0x7F)
        more = (n[sel] > k + 1).astype(np.uint64) << np.uint64(7)
        out[at[sel] + k] = (byte | more).astype(np.uint8)
    return out, n


def zigzag(v: np.ndarray) -> np.ndarray:
    v = v.astype(np.int64)
    return ((v << 1) ^ (v >> 63)).astype(np.uint64)


def _ferry_lines(u, v, ferry):
    """Line id per ferry edge: ferry edges that share a node form one line."""
    parent: dict[int, int] = {}

    def find(a):
        while parent.setdefault(a, a) != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    edges = np.nonzero(ferry)[0]
    for e in edges:
        parent[find(int(u[e]))] = find(int(v[e]))
    return {int(e): find(int(u[e])) for e in edges}


@dataclass
class Graph:
    lat: np.ndarray  # int32, 1e-6 degrees
    lon: np.ndarray
    first: np.ndarray  # uint32, N + 1
    head: np.ndarray  # uint32, M
    time: np.ndarray  # uint32 deciseconds, M
    flags: np.ndarray  # uint8, M
    limit: np.ndarray  # uint8 km/h, M: the posted limit in the arc's direction, 0 = none
    limit_info: np.ndarray  # uint8, M: LIMIT_* bits
    bans: np.ndarray  # uint32 (B, 2): from arc, to arc; sorted
    shape_bytes: np.ndarray  # int64, M: bytes of each arc's shape in `shape`
    shape: np.ndarray  # uint8
    stats: dict
    name: np.ndarray  # uint32, M: 1 + the index in `names` of the arc's name, 0 = none
    names: list[str]  # sorted


def build(ways: Ways, log: Callable[[str], None] = lambda _: None) -> Graph:
    ids = np.frombuffer(ways.ids, np.int64)
    if len(ids) == 0:
        raise ValueError("no car ways")
    lon = np.frombuffer(ways.lon, np.int32).astype(np.float64) * 1e-7
    lat = np.frombuffer(ways.lat, np.int32).astype(np.float64) * 1e-7
    start = np.frombuffer(ways.start, np.int64)
    n_ways = len(start) - 1
    oneway = np.frombuffer(ways.oneway, np.int8)
    kmh = np.frombuffer(ways.kmh, np.uint8).astype(np.float64)
    klass = np.frombuffer(ways.klass, np.uint8)
    wflags = np.frombuffer(ways.flags, np.uint8)

    # Nodes: a point is a graph node where a way ends or more than one way passes.
    uniq, inv = np.unique(ids, return_inverse=True)
    end = np.zeros(len(ids), bool)
    end[start[:-1]] = True
    end[start[1:] - 1] = True
    is_node = np.bincount(inv, minlength=len(uniq)) > 1
    is_node[inv[end]] = True
    wayof = np.repeat(np.arange(n_ways), np.diff(start))
    seg = _metres(lon[:-1], lat[:-1], lon[1:], lat[1:])
    seg[start[1:-1] - 1] = 0.0
    along = np.concatenate([[0.0], np.cumsum(seg)])

    # Edges: between consecutive graph nodes of a way.
    P = np.nonzero(is_node[inv])[0]
    same = wayof[P[:-1]] == wayof[P[1:]]
    pa, pb = P[:-1][same], P[1:][same]
    ew = wayof[pa]  # non-decreasing
    length = along[pb] - along[pa]
    keep = inv[pa] != inv[pb]  # a closed way of one edge has no use
    pa, pb, ew, length = pa[keep], pb[keep], ew[keep], length[keep]
    E = len(pa)

    # Graph node ids in Morton order.
    used = np.unique(np.concatenate([inv[pa], inv[pb]]))
    point_of = np.empty(len(uniq), np.int64)
    point_of[inv] = np.arange(len(inv))
    nlon, nlat = lon[point_of[used]], lat[point_of[used]]
    order = np.argsort(_morton(nlon, nlat), kind="stable")
    N = len(used)
    node = np.full(len(uniq), -1, np.int64)
    node[used[order]] = np.arange(N)
    nlon, nlat = nlon[order], nlat[order]
    u, v = node[inv[pa]], node[inv[pb]]

    # Time per edge.
    ferry = (wflags[ew] & FERRY_BIT) > 0
    speed = kmh[ew] * np.asarray(CLASS_FACTOR)[klass[ew]] / 3.6
    secs = length / np.maximum(speed, 0.5)
    lines = _ferry_lines(u, v, ferry)
    line_km: dict[int, float] = {}
    for e, line in lines.items():
        line_km[line] = line_km.get(line, 0.0) + length[e] / 1000
    wait = np.zeros(E)
    for e, line in lines.items():
        _, ferry_kmh, minutes = next(f for f in reversed(FERRY) if line_km[line] >= f[0])
        secs[e] = length[e] / (ferry_kmh / 3.6)
        wait[e] = minutes * 60
    land = np.zeros(N, bool)
    land[u[~ferry]] = True
    land[v[~ferry]] = True

    # Arcs.
    fw = oneway[ew] >= 0
    bw = oneway[ew] <= 0
    edge = np.concatenate([np.nonzero(fw)[0], np.nonzero(bw)[0]])
    rev = np.concatenate([np.zeros(fw.sum(), bool), np.ones(bw.sum(), bool)])
    tail = np.where(rev, v[edge], u[edge])
    head = np.where(rev, u[edge], v[edge])
    t = secs[edge] + np.where(land[tail], wait[edge], 0.0)
    o = np.lexsort((t, head, tail))
    edge, rev, tail, head, t = edge[o], rev[o], tail[o], head[o], t[o]
    first_of_pair = np.ones(len(o), bool)
    first_of_pair[1:] = (tail[1:] != tail[:-1]) | (head[1:] != head[:-1])
    edge, rev, tail, head, t = (a[first_of_pair] for a in (edge, rev, tail, head, t))
    M = len(edge)
    first = np.zeros(N + 1, np.uint32)
    first[1:] = np.cumsum(np.bincount(tail, minlength=N))
    arc_flags = wflags[ew[edge]] & (FERRY_BIT | MOTORWAY_BIT | ROUNDABOUT_BIT | RAMP_BIT)
    arc_of = np.full((E, 2), -1, np.int64)  # (edge, against) → arc
    arc_of[edge, rev.astype(np.int64)] = np.arange(M)

    # Turn bans.
    way_index = {int(w): i for i, w in enumerate(np.frombuffer(ways.way_id, np.int64))}
    edge_start = np.searchsorted(ew, np.arange(n_ways + 1))
    bans: list[tuple[int, int]] = []
    unmatched = moot = 0
    for fway, via_id, tway, kind in ways.restrictions:
        fi, ti = way_index.get(fway), way_index.get(tway)
        k = np.searchsorted(uniq, via_id)
        via = node[k] if k < len(uniq) and uniq[k] == via_id else -1
        if fi is None or ti is None or via < 0:
            unmatched += 1
            continue
        into = [
            arc_of[e, int(r)]
            for e in range(edge_start[fi], edge_start[fi + 1])
            for r, at in ((0, v[e]), (1, u[e]))
            if at == via and arc_of[e, int(r)] >= 0
        ]
        out_of = [
            arc_of[e, int(r)]
            for e in range(edge_start[ti], edge_start[ti + 1])
            for r, at in ((0, u[e]), (1, v[e]))
            if at == via and arc_of[e, int(r)] >= 0
        ]
        if not into or not out_of:
            # The turn cannot be driven anyway (a one-way street the wrong way round), or the
            # ways do not meet at the via node.
            touches = any(
                via in (u[e], v[e])
                for w in (fi, ti)
                for e in range(edge_start[w], edge_start[w + 1])
            )
            moot += touches
            unmatched += not touches
            continue
        if kind.startswith("only_"):
            out_of = [a for a in range(first[via], first[via + 1]) if a not in out_of]
        bans += [(int(a), int(b)) for a in into for b in out_of]
    ban_array = np.array(sorted(set(bans)), np.uint32).reshape(-1, 2)

    # Shape per arc, in the direction of travel. A reverse arc whose forward twin on the same
    # edge exists borrows the twin's shape, reversed (TWIN_BIT).
    twin = rev & (arc_of[edge, 0] >= 0)
    own = ~twin
    shape_bytes = np.zeros(M, np.int64)
    shape_bytes[own], shape, shape_points = _shapes(
        lon, lat, pa[edge[own]], pb[edge[own]], rev[own], nlon[tail[own]], nlat[tail[own]]
    )
    arc_flags = arc_flags | np.where(twin, TWIN_BIT, 0).astype(np.uint8)

    # Posted limits (#200): the way's limit along it, or against it for a reverse arc.
    side = ew[edge] * 2 + rev.astype(np.int64)
    limit = np.frombuffer(ways.limit, np.uint8)[side]
    limit_info = np.frombuffer(ways.limit_info, np.uint8)[side]

    # Names (#212): every arc takes its way's, in either direction.
    names = sorted(set(ways.name) - {""})
    number = {n: i + 1 for i, n in enumerate(names)}
    way_name = np.fromiter((number.get(n, 0) for n in ways.name), np.uint32, len(ways.name))
    name = way_name[ew[edge]]

    km = float(length.sum() / 1000)
    on_ring = (wflags[ew] & ROUNDABOUT_BIT) > 0
    ring_arcs = (arc_flags & ROUNDABOUT_BIT) > 0
    stats = {
        "ways": n_ways,
        "closed_ways": ways.closed,
        "nodes": N,
        "arcs": M,
        "edges": E,
        "km": round(km),
        "restrictions": len(ways.restrictions),
        "restrictions_unmatched": unmatched,
        "restrictions_moot": moot,
        "bans": len(ban_array),
        "ferry_lines": len(line_km),
        "roundabout_ways": int(np.count_nonzero(wflags & ROUNDABOUT_BIT)),
        "roundabout_arcs": int(np.count_nonzero(ring_arcs)),
        # Roundabout edges a car may drive both ways: the site gives no exit number on them.
        "roundabout_two_way": int(np.count_nonzero(on_ring & (oneway[ew] == 0))),
        "ramp_ways": int(np.count_nonzero(wflags & RAMP_BIT)),
        "ramp_arcs": int(np.count_nonzero(arc_flags & RAMP_BIT)),
        "shape_points": shape_points,
        "limit_arcs": int(np.count_nonzero(limit)),
        "limit_conditional_arcs": int(np.count_nonzero(limit_info & LIMIT_CONDITIONAL)),
        "limit_walking_arcs": int(np.count_nonzero(limit_info & LIMIT_WALKING)),
        "limit_variable_arcs": int(np.count_nonzero(limit_info & LIMIT_VARIABLE)),
        "limit_conflict_arcs": int(np.count_nonzero(limit_info & LIMIT_CONFLICT)),
        "names": len(names),
        "named_arcs": int(np.count_nonzero(name)),
        "limit_missing_arcs": int(
            np.count_nonzero((limit == 0) & ((limit_info | LIMIT_CONDITIONAL) == LIMIT_CONDITIONAL))
        ),
    }
    log(f"car-graph: {N} nodes, {M} arcs, {round(km)} km, {len(ban_array)} turn bans")
    return Graph(
        lat=np.round(nlat * 1e6).astype(np.int32),
        lon=np.round(nlon * 1e6).astype(np.int32),
        first=first,
        head=head.astype(np.uint32),
        time=np.maximum(1, np.round(t * 10)).astype(np.uint32),
        flags=arc_flags.astype(np.uint8),
        limit=limit.astype(np.uint8),
        limit_info=limit_info.astype(np.uint8),
        bans=ban_array,
        shape_bytes=shape_bytes,
        shape=shape,
        stats=stats,
        name=name,
        names=names,
    )


def _shapes(lon, lat, pa, pb, backwards, start_lon, start_lat):
    """(bytes per item, bytes, inner points) for the road between points pa and pb of each
    item, read from pb to pa where `backwards`: zigzag LEB128 deltas (lat, lon at 1e-6°) of
    the inner points after simplification, the first from the start node."""
    E = len(pa)
    count = np.abs(pb - pa) + 1
    offsets = np.cumsum(count) - count
    base = np.where(backwards, pb, pa)
    step = np.where(backwards, -1, 1)
    within = np.arange(int(count.sum())) - np.repeat(offsets, count)
    pts = np.repeat(base, count) + np.repeat(step, count) * within
    k = np.cos(np.radians(lat[pts]))  # local metres, for the tolerance
    xy = np.column_stack([lon[pts] * 111_320 * k, lat[pts] * 110_540])
    lines = shapely.linestrings(xy, indices=np.repeat(np.arange(E), count))
    simple = shapely.simplify(lines, SHAPE_TOLERANCE, preserve_topology=False)
    coords, idx = shapely.get_coordinates(simple, return_index=True)
    n = np.bincount(idx, minlength=E)
    pos = np.arange(len(idx)) - (np.cumsum(n) - n)[idx]
    inner = (pos > 0) & (pos < n[idx] - 1)
    s_lat = coords[:, 1] / 110_540
    s_lon = coords[:, 0] / (111_320 * np.cos(np.radians(s_lat)))
    y = np.round(s_lat * 1e6).astype(np.int64)
    x = np.round(s_lon * 1e6).astype(np.int64)
    py = np.concatenate([[0], y[:-1]])
    px = np.concatenate([[0], x[:-1]])
    second = pos == 1  # the first inner point follows the start node
    py[second] = np.round(start_lat[idx[second]] * 1e6).astype(np.int64)
    px[second] = np.round(start_lon[idx[second]] * 1e6).astype(np.int64)
    dy, dx = (y - py)[inner], (x - px)[inner]
    pair = np.empty(2 * len(dy), np.uint64)
    pair[0::2] = zigzag(dy)
    pair[1::2] = zigzag(dx)
    data, nbytes = varints(pair)
    per_item = np.bincount(np.repeat(idx[inner], 2), weights=nbytes, minlength=E)
    return per_item.astype(np.int64), data, int(inner.sum())


def write(g: Graph, dest: Path, meta: dict) -> dict:
    """Write the graph, the shape and the metadata to dest; return sizes for the report."""
    dest.mkdir(parents=True, exist_ok=True)
    N, M, B = len(g.lat), len(g.head), len(g.bans)
    counts, _ = varints(g.shape_bytes)
    with open(dest / GRAPH, "wb") as f:
        f.write(np.array([GRAPH_MAGIC, VERSION, N, M, B, 0], np.uint32).tobytes())
        for a in (g.lat, g.lon, g.first, g.head, g.time, g.bans, g.flags):
            f.write(np.ascontiguousarray(a).tobytes())
    with open(dest / SHAPE, "wb") as f:
        f.write(
            np.array([SHAPE_MAGIC, VERSION, M, len(counts), len(g.shape), 0], np.uint32).tobytes()
        )
        f.write(counts.tobytes())
        f.write(g.shape.tobytes())
    crc = _crc32(dest / GRAPH)
    with open(dest / LIMITS, "wb") as f:
        f.write(np.array([LIMITS_MAGIC, LIMITS_VERSION, M, crc], np.uint32).tobytes())
        f.write(np.ascontiguousarray(g.limit, np.uint8).tobytes())
        f.write(np.ascontiguousarray(g.limit_info, np.uint8).tobytes())
    if len(g.names) >= 1 << 24:
        raise ValueError(f"{len(g.names)} names do not fit the 24-bit index of {NAMES}")
    text = "\n".join(g.names).encode("utf-8")
    with open(dest / NAMES, "wb") as f:
        f.write(
            np.array(
                [NAMES_MAGIC, NAMES_VERSION, M, crc, len(g.names), len(text)], np.uint32
            ).tobytes()
        )
        f.write(np.ascontiguousarray(g.name, "<u4").view(np.uint8).reshape(-1, 4)[:, :3].tobytes())
        f.write(text)
    detail = {
        **g.stats,
        "graph_bytes": (dest / GRAPH).stat().st_size,
        "shape_bytes": (dest / SHAPE).stat().st_size,
        "limits_bytes": (dest / LIMITS).stat().st_size,
        "names_bytes": (dest / NAMES).stat().st_size,
    }
    index = {
        "version": VERSION,
        **meta,
        "files": {
            GRAPH: detail["graph_bytes"],
            SHAPE: detail["shape_bytes"],
            LIMITS: detail["limits_bytes"],
            NAMES: detail["names_bytes"],
        },
        "counts": {
            k: g.stats[k]
            for k in ("nodes", "arcs", "edges", "bans", "km", "roundabout_arcs", "ramp_arcs")
        },
        "flags": {
            "ferry": FERRY_BIT,
            "motorway": MOTORWAY_BIT,
            "twin": TWIN_BIT,
            "roundabout": ROUNDABOUT_BIT,
            "ramp": RAMP_BIT,
        },
        "speed": {
            "class_factor": list(CLASS_FACTOR),
            "default_kmh": DEFAULT_KMH,
            "ferry": [{"from_km": a, "kmh": b, "wait_min": c} for a, b, c in FERRY],
        },
        "shape_tolerance_m": SHAPE_TOLERANCE,
        "limits": {
            "version": LIMITS_VERSION,
            "graph_crc32": crc,
            "unit": "km/h",
            "info": {
                "conditional": LIMIT_CONDITIONAL,
                "walking": LIMIT_WALKING,
                "variable": LIMIT_VARIABLE,
                "conflict": LIMIT_CONFLICT,
            },
        },
        "names": {"version": NAMES_VERSION, "graph_crc32": crc, "count": len(g.names)},
    }
    (dest / META).write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    return detail


def _crc32(path: Path) -> int:
    """CRC-32 (zlib) of a file, which ties `car-limits.bin` to its `car-graph.bin`."""
    crc = 0
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            crc = zlib.crc32(chunk, crc)
    return crc
