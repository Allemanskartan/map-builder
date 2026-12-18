"""Offline v1 reference decoder and shortest-distance checks, independent of the writer."""

import hashlib
import heapq
import json
import struct
import sys
from pathlib import Path

import numpy as np


def require(ok):
    if not ok:
        raise ValueError("Invalid foot graph or shape block")


def varints(buf):
    value = shift = 0
    for b in buf:
        value |= (b & 127) << shift
        if b & 128:
            shift += 7
            require(shift <= 28)
        else:
            yield value
            value = shift = 0
    require(shift == 0)


def checked(folder, ref):
    buf = (folder / ref["file"]).read_bytes()
    require(len(buf) == ref["bytes"] and hashlib.sha256(buf).hexdigest() == ref["sha256"])
    return buf


def shapes(buf, base):
    magic, v, index, e, c, d = struct.unpack_from("<4s5I", buf)
    require((magic, v, index) == (b"AKFS", 1, base) and len(buf) == 24 + c + d)
    at = 24 + c
    count = 0
    for size in varints(buf[24:at]):
        delta = list(varints(buf[at : at + size]))
        require(len(delta) % 2 == 0)
        at += size
        count += 1
        yield [(x >> 1) ^ -(x & 1) for x in delta]
    require(count == e and at == len(buf))


class Network:
    def __init__(self, folder):
        meta = json.loads((folder / "foot-graph.json").read_text())
        require(meta["version"] == 1)
        self.blocks = meta["blocks"]
        totals = meta["counts"]
        n, m, e = (totals[k] for k in ("nodes", "arcs", "edges"))
        require(n > 0 and m == 2 * e and self.blocks)
        for key in ("graph", "shape"):
            require(sum(r[key]["bytes"] for r in self.blocks) == totals[key + "_bytes"])
        self.xy = np.empty((2, n), np.int32)
        self.first = np.empty(n + 1, np.int64)
        self.head, self.dm, self.edge = np.empty((3, m), np.uint32)
        self.flags, self.kind = np.empty((2, m), np.uint8)
        self.bans = set()
        node = arc = edge = 0
        for r in self.blocks:
            require((node, arc, edge) == (r["node"], r["arc"], r["edge"]))
            buf = checked(folder, r["graph"])
            magic, v, start, k, a, arc_count, b, res = struct.unpack_from("<4s7I", buf)
            require((magic, v, start, a, res) == (b"AKFG", 1, node, arc, 0))
            require(len(buf) == 36 + 12 * k + 14 * arc_count + 8 * b)
            self.xy[:, node : node + k] = np.frombuffer(buf, "<i4", 2 * k, 32).reshape(2, k)
            csr = np.frombuffer(buf, "<u4", k + 1, 32 + 8 * k)
            require(k > 0 and node + k <= n and arc + arc_count <= m)
            require(csr[0] == 0 and csr[-1] == arc_count and np.all(csr[1:] > csr[:-1]))
            self.first[node : node + k + 1] = csr + arc
            off = 36 + 12 * k
            s = slice(arc, arc + arc_count)
            for column in (self.head, self.dm, self.edge):
                column[s] = np.frombuffer(buf, "<u4", arc_count, off)
                off += 4 * arc_count
            for i, j in struct.iter_unpack("<II", buf[off : off + 8 * b]):
                require(i < m and arc <= j < arc + arc_count)
                self.bans.add((i, j))
            off += 8 * b
            self.flags[s] = np.frombuffer(buf, "u1", arc_count, off)
            self.kind[s] = np.frombuffer(buf, "u1", arc_count, off + arc_count)
            node += k
            arc += arc_count
            edge += sum(1 for _ in shapes(checked(folder, r["shape"]), edge))
        require((node, arc, edge, len(self.bans)) == (n, m, e, totals["bans"]))
        require(np.all(self.head < n) and np.all(self.dm > 0) and np.all(self.edge < e))
        require(np.all(self.flags & 1) and np.all(self.kind <= 28))
        for reverse in (False, True):
            ids = self.edge[((self.flags & 8) != 0) == reverse]
            require(np.all(np.bincount(ids, minlength=e) == 1))
        forward = (self.flags & 8) == 0
        tails = np.repeat(np.arange(n, dtype=np.uint32), np.diff(self.first))
        twin = np.empty(e, np.int64)
        twin[self.edge[forward]] = np.flatnonzero(forward)
        other = twin[self.edge[~forward]]
        require(np.array_equal(self.head[other], tails[~forward]))
        require(np.array_equal(tails[other], self.head[~forward]))
        require(np.array_equal(self.dm[other], self.dm[~forward]))
        self.via = set()
        for i, j in self.bans:
            u = int(self.head[i])
            require(self.first[u] <= j < self.first[u + 1] and self.flags[i] & self.flags[j] & 2)
            self.via.add(u)

    def snap(self, lat, lon, mode):
        active = np.logical_or.reduceat((self.flags & mode) != 0, self.first[:-1])
        active[self.head[(self.flags & mode) != 0]] = True
        require(active.any())
        d = (self.xy[0] - lat * 1e6) ** 2 + (
            (self.xy[1] - lon * 1e6) * np.cos(np.radians(lat))
        ) ** 2
        return int(np.argmin(np.where(active, d, np.inf)))

    def route(self, start, end, mode):
        """Return decimetres and arc IDs. Remember the arrival arc at restricted nodes."""
        return shortest(self, start, end, self.dm, mode)


def shortest(graph, start, end, weights, mode=None):
    """Dijkstra on CSR arcs. Cars use all arcs, bicycles use turn bans and walkers ignore them."""
    root = (start, -1)
    heap = [(0, root)]
    best = {root: 0}
    prev = {}
    while heap:
        cost, state = heapq.heappop(heap)
        if cost != best[state]:
            continue
        u, incoming = state
        if u == end:
            path = []
            while state != root:
                state, a = prev[state]
                path.append(a)
            return cost, path[::-1]
        for a in range(graph.first[u], graph.first[u + 1]):
            if (mode and not graph.flags[a] & mode) or (incoming, a) in graph.bans:
                continue
            v = int(graph.head[a])
            dest = (v, a if mode != 1 and v in graph.via else -1)
            new = cost + int(weights[a])
            if new < best.get(dest, float("inf")):
                best[dest] = new
                prev[dest] = (state, a)
                heapq.heappush(heap, (new, dest))
    return None


PROBES = [
    ("Stockholm-Uppsala", (59.330, 18.058), (59.858, 17.646)),
    ("Taby-Nasbypark", (59.445, 18.071), (59.429105, 18.080183)),
    ("Uppsala-Ultuna", (59.858, 17.646), (59.819103, 17.650987)),
    ("Hemavan-Syterstugan", (65.817878, 15.102322), (65.891831, 15.397690)),
]

if __name__ == "__main__":
    net = Network(Path(sys.argv[1]))
    starts = [r["arc"] for r in net.blocks]
    for name, p, q in PROBES:
        for mode in [1, 2]:
            a, b = net.snap(*p, mode), net.snap(*q, mode)
            trip = net.route(a, b, mode)
            print(
                name,
                mode,
                a,
                b,
                net.xy[:, a],
                net.xy[:, b],
                (trip[0] / 10000, len(set(np.searchsorted(starts, trip[1], side="right"))))
                if trip
                else "unreachable",
                flush=True,
            )
