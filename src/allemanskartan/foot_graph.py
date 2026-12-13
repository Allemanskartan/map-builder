"""Joined walking and cycling graph, partitioned after routing topology is fixed (#188)."""

import hashlib
import json
from pathlib import Path

import numpy as np
import osmium

from . import car_graph as cg

META = "foot-graph.json"
VERSION = 1
BLOCK = 32768
SURFACE = {"asphalt": 1, "paved": 2, "gravel": 3, "unpaved": 4, "ground": 5, "dirt": 5}
FOOT, BIKE = 1, 2


def classify(t):
    layer = t.get("lm:l")
    if t.get("lm:route") == "no" or "lm:motorvag" in t:
        return None
    if layer == "nvdb_vag" and t.get("lm:net") in ("bil", "gang", "cykel"):
        bike = t["lm:net"] != "gang" and t.get("lm:stangd") != "fordon"
        kind = {"gang": 10, "cykel": 11}.get(t["lm:net"], int(t.get("lm:klass", "9")))
        return FOOT | (BIKE if bike else 0), kind
    if layer == "nvdb_anslutning":
        return 3, 12
    code = int(t.get("lm:t", "0") or 0)
    if layer == "vaglinje" and 1803 <= code <= 1811:
        return 3, 13 + code - 1803
    if layer == "cykelvaglinje" and code == 1623:
        return 3, 22
    if layer == "ovrig_vag" and code in (1623, 1624, 1625, 1628, 1842, 1846, 1847):
        return (1 if code in (1846, 1847) else 3), 22 + (
            1623,
            1624,
            1625,
            1628,
            1842,
            1846,
            1847,
        ).index(code)
    return None


class Read(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.w = cg.Ways()
        self.exempt = 0

    def way(self, w):
        t = w.tags
        access = classify(t)
        if access is None or len(w.nodes) < 2:
            return
        modes, kind = access
        for n in w.nodes:
            self.w.ids.append(n.ref)
            self.w.lon.append(n.location.x)
            self.w.lat.append(n.location.y)
        self.w.way_id.append(w.id)
        surface = SURFACE.get(t.get("surface", t.get("lm:surface")), 0)
        self.w.start.append(len(self.w.ids))
        self.w.oneway.append({"yes": 1, "-1": -1}.get(t.get("oneway"), 0))
        self.w.flags.append(modes | (surface << 4) | (4 if t.get("lm:farja") == "yes" else 0))
        self.w.klass.append(kind)

    def relation(self, r):
        if r.tags.get("type") != "restriction":
            return
        if "bicycle" in r.tags.get("except", "").split(";"):
            self.exempt += 1
            return
        roles = {m.role: m for m in r.members}
        if not all(
            k in roles and roles[k].type == t for k, t in (("from", "w"), ("via", "n"), ("to", "w"))
        ):
            raise ValueError(f"Unsupported turn relation {r.id}")
        self.w.restrictions.append(
            (roles["from"].ref, roles["via"].ref, roles["to"].ref, r.tags["restriction"])
        )


def read(folder):
    reader = Read()
    loc = osmium.NodeLocationsForWays(osmium.index.create_map("flex_mem"))
    entities = osmium.osm.osm_entity_bits
    osmium.apply(
        osmium.io.Reader(str(folder / cg.NODE_FILE), entities.ALL),
        loc,
        reader,
    )
    osmium.apply(osmium.io.Reader(str(folder / cg.WAY_FILE)), loc, reader)
    return reader.w, reader.exempt


def write(path, *arrays):
    with path.open("wb") as stream:
        for a in arrays:
            a.astype(a.dtype.newbyteorder("<"), copy=False).tofile(stream)
    return {
        "file": path.name,
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def turns(ways, via_ids, tail, head, arc_way, flags, first):
    """Match only relevant bike arcs. Preserve every parallel alternative."""
    from collections import defaultdict

    incoming, outgoing = defaultdict(list), defaultdict(list)
    wanted = np.array([v for _, v, _, _ in ways.restrictions], dtype=np.int64)
    via = np.isin(via_ids, wanted, kind="sort")
    bike = (flags & BIKE) != 0
    for i in np.flatnonzero(bike & via[head]):
        incoming[via_ids[head[i]], arc_way[i]].append(int(i))
    for i in np.flatnonzero(bike & via[tail]):
        outgoing[via_ids[tail[i]], arc_way[i]].append(int(i))
    pairs = set()
    missing = 0
    for f, v, t, k in ways.restrictions:
        left, right = incoming[v, f], outgoing[v, t]
        if not left or not right:
            missing += 1
            continue
        if k.startswith("only_"):
            node = head[left[0]]
            right = [i for i in range(first[node], first[node + 1]) if bike[i] and i not in right]
        for a in left:
            for b in right:
                if f != t or k != "no_u_turn" or tail[a] == head[b]:
                    pairs.add((a, b))
    return np.array(sorted(pairs, key=lambda p: (p[1], p[0])), dtype="u4").reshape(-1, 2), missing


def build(folder: Path, out: Path, meta: dict, block=BLOCK):
    out.mkdir(parents=True, exist_ok=True)
    ways, exempt = read(folder)
    ids = np.frombuffer(ways.ids, np.int64)
    if len(ids) == 0:
        raise ValueError("no ways")
    lon = np.frombuffer(ways.lon, np.int32).astype(np.float64) * 1e-7
    lat = np.frombuffer(ways.lat, np.int32).astype(np.float64) * 1e-7
    start = np.frombuffer(ways.start, np.int64)
    n_ways = len(start) - 1
    oneway = np.frombuffer(ways.oneway, np.int8)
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
    seg = cg._metres(lon[:-1], lat[:-1], lon[1:], lat[1:])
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
    order = np.argsort(cg._morton(nlon, nlat), kind="stable")
    N = len(used)
    node = np.full(len(uniq), -1, np.int64)
    node[used[order]] = np.arange(N)
    nlon, nlat = nlon[order], nlat[order]
    u, v = node[inv[pa]], node[inv[pb]]

    via_ids = uniq[used[order]]
    del along, seg, end, uniq, inv, is_node, wayof, P, same, keep, point_of, node, used
    if not E or 2 * E >= 2**32 or N >= 2**32:
        raise ValueError("Empty or oversized foot graph")
    # Own each shape in the block of its forward tail.
    perm = np.argsort(u, kind="stable")
    u, v, pa, pb, ew, length = (a[perm] for a in (u, v, pa, pb, ew, length))
    M = 2 * E
    edge = np.arange(M, dtype=np.uint32) % E
    tail, head = np.r_[u, v], np.r_[v, u]
    order = np.lexsort((head, tail))
    tail, head, edge = tail[order], head[order], edge[order]
    first = np.r_[0, np.cumsum(np.bincount(tail, minlength=N))].astype("u4")
    flags = wflags[ew[edge]].copy()
    reverse = order >= E
    flags[np.where(reverse, oneway[ew[edge]] == 1, oneway[ew[edge]] == -1)] &= 0xFD
    flags[reverse] |= 8
    dm = np.maximum(1, np.round(length[edge] * 10)).astype("u4")
    pairs, missing = turns(
        ways, via_ids, tail, head, np.frombuffer(ways.way_id, np.int64)[ew[edge]], flags, first
    )
    blocks = []
    y = np.round(nlat * 1e6).astype("i4")
    x = np.round(nlon * 1e6).astype("i4")
    for start in range(0, N, block):
        stop = min(start + block, N)
        a, b = map(int, first[[start, stop]])
        lo, hi = map(int, np.searchsorted(u, [start, stop]))
        i, j = np.searchsorted(pairs[:, 1], [a, b])
        prefix = f"{start:08x}"
        graph = write(
            out / f"{prefix}.akfg",
            np.array(
                [
                    int.from_bytes(b"AKFG", "little"),
                    VERSION,
                    start,
                    stop - start,
                    a,
                    b - a,
                    j - i,
                    0,
                ],
                "u4",
            ),
            y[start:stop],
            x[start:stop],
            first[start : stop + 1] - a,
            head[a:b].astype("u4"),
            dm[a:b],
            edge[a:b],
            pairs[i:j],
            flags[a:b],
            klass[ew[edge[a:b]]],
        )
        s = slice(lo, hi)
        if hi > lo:
            sizes, data, _ = cg._shapes(
                lon, lat, pa[s], pb[s], np.zeros(hi - lo, bool), lon[pa[s]], lat[pa[s]]
            )
            counts = cg.varints(sizes)[0]
        else:
            counts = data = np.empty(0, np.uint8)
        shape = write(
            out / f"{prefix}.akfs",
            np.array(
                [int.from_bytes(b"AKFS", "little"), VERSION, lo, hi - lo, len(counts), len(data)],
                "u4",
            ),
            counts,
            data,
        )
        blocks.append(
            dict(
                node=start,
                arc=a,
                edge=lo,
                graph=graph,
                shape=shape,
                bbox=[int(f(arr[start:stop])) for f in (min, max) for arr in (x, y)],
            )
        )
    stats = dict(
        nodes=N,
        arcs=M,
        edges=E,
        bans=len(pairs),
        exempt=exempt,
        unmatched_or_inaccessible=missing,
        km=round(float(length.sum()) / 1000),
        graph_bytes=sum(r["graph"]["bytes"] for r in blocks),
        shape_bytes=sum(r["shape"]["bytes"] for r in blocks),
    )
    manifest = dict(
        **meta, version=VERSION, counts=stats, blocks=blocks, shape_tolerance_m=cg.SHAPE_TOLERANCE
    )
    (out / META).write_text(json.dumps(manifest, indent=1) + "\n")
    return stats
