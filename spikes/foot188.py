"""#188 sizing only. Run once per input and variant. No public format."""

import resource
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import osmium
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra

from allemanskartan import car_graph as cg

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
    def __init__(self, full):
        super().__init__()
        self.w = cg.Ways()
        self.full = full

    def way(self, w):
        t = w.tags
        if not self.full and t.get("lm:l") != "nvdb_vag":
            return
        access = classify(t)
        if access is None or len(w.nodes) < 2:
            return
        modes, kind = access
        for n in w.nodes:
            self.w.ids.append(n.ref)
            self.w.lon.append(n.location.x)
            self.w.lat.append(n.location.y)
        self.w.start.append(len(self.w.ids))
        self.w.oneway.append({"yes": 1, "-1": -1}.get(t.get("oneway"), 0))
        self.w.flags.append(modes | (4 if t.get("lm:farja") == "yes" else 0))
        self.w.klass.append(kind)


def read(folder, full):
    reader = Read(full)
    loc = osmium.NodeLocationsForWays(osmium.index.create_map("flex_mem"))
    entities = osmium.osm.osm_entity_bits
    osmium.apply(
        osmium.io.Reader(str(folder / cg.NODE_FILE), entities.ALL if full else entities.NODE),
        loc,
        reader,
    )
    osmium.apply(osmium.io.Reader(str(folder / cg.WAY_FILE)), loc, reader)
    return reader.w


def write(path, *arrays):
    with path.open("wb") as stream:
        for a in arrays:
            a.tofile(stream)


def build(ways, out):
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

    del along, seg, end, uniq, inv, is_node, wayof, P, same, keep, point_of, node, used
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
    write(
        out / "graph",
        np.array([0, 1, N, M, E, 0], "u4"),
        np.round(nlat * 1e6).astype("i4"),
        np.round(nlon * 1e6).astype("i4"),
        first,
        head.astype("u4"),
        dm,
        edge,
        flags,
        klass[ew[edge]],
    )
    sizes = []
    with (out / "body").open("wb") as stream:
        for i in range(0, E, 100000):
            s = slice(i, i + 100000)
            counts, data, _ = cg._shapes(
                lon, lat, pa[s], pb[s], np.zeros(len(pa[s]), bool), lon[pa[s]], lat[pa[s]]
            )
            sizes.append(cg.varints(counts)[0])
            data.tofile(stream)
    counts = np.concatenate(sizes)
    write(
        out / "shape",
        np.array([0, 1, E, len(counts), (out / "body").stat().st_size, 0], "u4"),
        counts,
    )
    with (out / "shape").open("ab") as stream:
        stream.write((out / "body").read_bytes())
    print("nodes arcs edges km", N, M, E, round(length.sum() / 1000))
    return nlon, nlat, tail, head, dm, flags


def inspect(x, y, u, v, dm, flags):
    for mode in (FOOT, BIKE):
        ok = (flags & mode) != 0
        # CSR directly preserves parallel arcs.
        first = np.r_[0, np.cumsum(np.bincount(u[ok], minlength=len(x)))]
        graph = csr_matrix((dm[ok], v[ok], first), shape=(len(x), len(x)))
        active = (first[1:] != first[:-1]) | (np.bincount(v[ok], minlength=len(x)) > 0)
        n, labels = connected_components(graph, connection="weak")
        sizes = np.bincount(labels[active])
        print(
            mode,
            "active arcs weak largest",
            active.sum(),
            ok.sum(),
            n - (~active).sum(),
            sizes.max(),
        )

        def snap(a, b, active=active):
            return np.argmin(np.where(active, ((x - a) * 0.51) ** 2 + (y - b) ** 2, np.inf))

        a, b = snap(18.058, 59.33), snap(17.646, 59.858)
        if abs(x[b] - 17.646) < 0.005 and abs(y[b] - 59.858) < 0.003:
            print(
                "Stockholm-Uppsala", x[a], y[a], x[b], y[b], dijkstra(graph, indices=a)[b] / 10000
            )
        else:
            print("Destination outside snap tolerance")
        del graph


def car_components(path):
    raw = np.memmap(path, dtype="<u4", mode="r")
    n, m = map(int, raw[2:4])
    start = 6 + 2 * n
    first = raw[start : start + n + 1]
    head = raw[start + n + 1 : start + n + 1 + m]
    graph = csr_matrix((np.ones(m, np.uint8), head, first), shape=(n, n))
    count, labels = connected_components(graph, connection="weak")
    print("car weak largest", count, np.bincount(labels).max())


if __name__ == "__main__":
    folder, variant, dest = sys.argv[1:]
    out = Path(dest)
    out.mkdir(exist_ok=True, parents=True)
    start = time.monotonic()
    if variant == "car":
        g = cg.build(cg.read([Path(folder)]))
        print(cg.write(g, out, {}))
        files = [cg.GRAPH, cg.SHAPE]
    else:
        assert variant in ("full", "nvdb")
        result = build(read(Path(folder), variant == "full"), out)
        files = ["graph", "shape"]
    print(
        "seconds RSS",
        time.monotonic() - start,
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        flush=True,
    )
    if variant != "car":
        inspect(*result)
    else:
        car_components(out / cg.GRAPH)
    for name in files:
        p = out / name
        print(
            name,
            p.stat().st_size,
            len(subprocess.check_output(["brotli", "-q", "5", "-c", str(p)])),
        )
