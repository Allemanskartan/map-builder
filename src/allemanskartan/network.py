"""Routable network: junction nodes for roads, paths and trails (#28).

mkgmap connects two lines for routing only where they share an OSM node, and merges road
pieces only there. The converter gives every line its own nodes, and Topografi 50 often has
no vertex where a path crosses a road or another path at ground level (Täby: 714 of 1 536
path–road crossings, Tärnaby: 156 of 180). Before the lines are written this module finds,
per 50 km grid cell:

- crossings and T-junctions between routable lines that are not a vertex of a line yet:
  the point is inserted into every line involved, except where a road is a bridge or tunnel
  (`bro_och_tunnel`);
- line ends that stop within `SNAP` metres of another routable line: the end is moved onto
  it and the point inserted there;
- every coordinate that more than one routable line passes through (`nodes`), so the sink
  writes one shared OSM node for it;
- grade-separated crossings (#104): Topografi 50 splits both roads where one passes under
  the other, so all pieces end in one coordinate. Where at least two arms of lines below or
  above ground level (`bro_och_tunnel` Underfart, Tunnel …) and two arms at ground level meet,
  the other-level lines are moved `LIFT` metres so they get a node of their own and connect
  only to each other. An arm is a line end, or two for a line passing through.

With the NVDB road network (#113, ADR-0009 target) the Topografi 50 paths are joined to it
instead of to the Topografi 50 roads:

- Topografi 50 roads that NVDB covers (`COVERED` of the line within `NEAR` metres of an
  NVDB line) and cycle and park paths along NVDB's cycle and foot networks (`DOUBLED`) are
  not routable (`exclude`, tag `lm:route=no`): they are drawn, NVDB routes. Roads NVDB does
  not cover stay routable as a fallback;
- where a routable line crosses an NVDB way, both get a shared node (`nvdb_points`), except
  where the NVDB way is a bridge, underpass or tunnel or the line is off ground level. A
  crossing within `ON_LINE` of a vertex of the line joins at that vertex, and a stretch the
  two share joins at both its ends (#179);
- a vertex of a line within `TOUCH` metres of an NVDB way joins it without crossing it (#179);
- a loose line end (not on another routable line) within `REACH` metres of an NVDB way gets
  a connector to the nearest point on it (`connectors`); an end where other routable lines
  meet gets one within `MEET` metres (#179).

The NVDB ways use the join nodes of the kommunikation file, so `nvdb_vagnat.osm.pbf` is
routable only together with `kommunikation.osm.pbf` (splitter reads them as one).

Coordinates are keyed on a 1 cm grid in SWEREF 99 TM (`key`).
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pyogrio
import shapely

if TYPE_CHECKING:
    from .roadnet import RoadNet

# Layers whose lines are part of the routable network.
LAYERS = ("vaglinje", "ovrig_vag", "cykelvaglinje", "farjeled")
# Path types that are not routable (winter-only trails cross lakes and bogs).
NOT_ROUTABLE = {"ovrig_vag": {1848}}
LEVEL = {None, "", "Ingen information"}  # bro_och_tunnel values of a road at ground level
SNAP = 1.0  # metres
ON_LINE = 0.01  # metres: a point closer than this to a line is on it
TOUCH = 0.05  # metres: a vertex this close to an NVDB way joins it (#179)
CELL = 50_000  # metres
LIFT = 0.05  # metres: offset of the other-level node at a grade-separated crossing
# NVDB joins (#113).
NEAR = 15.0  # metres: a point of a Topografi 50 line this close to NVDB is covered
COVERED = 0.5  # share of a line that must be covered for NVDB to replace it
SAMPLE = 10.0  # metres between the points that measure the cover
REACH = 25.0  # metres: a loose path end this close to an NVDB way gets a connector
MEET = 3.0  # metres: the same for an end where other routable lines meet (#179)
# Cycle and park paths (ovrig_vag/cykelvaglinje 1623, 1842) that NVDB's cycle and foot
# networks double: 95 % of 1623 and 96 % of 1842 lie along them in Täby (#116).
DOUBLED = {"ovrig_vag": {1623, 1842}, "cykelvaglinje": {1623}}


def routable(layer: str, t: int | None) -> bool:
    return layer in LAYERS and t not in NOT_ROUTABLE.get(layer, ())


def key(xy: np.ndarray) -> np.ndarray:
    """int64 key of each coordinate (n × 2, EPSG:3006) on a 1 cm grid."""
    c = np.round(np.asarray(xy, dtype=np.float64).reshape(-1, 2) * 100).astype(np.int64)
    return (c[:, 0] << 31) | c[:, 1]


def unkey(k: np.ndarray) -> np.ndarray:
    return np.column_stack([k >> 31, k & ((1 << 31) - 1)]).astype(np.float64) / 100


def _line_key(layer: str, fid: int) -> int:
    return (LAYERS.index(layer) << 40) | fid


class Junctions:
    def __init__(self) -> None:
        # Points to insert per line (_line_key), EPSG:3006.
        self.points: dict[int, list[tuple[float, float]]] = defaultdict(list)
        self.nodes = np.empty(0, dtype=np.int64)  # sorted keys of shared coordinates
        # Coordinates where a line leaves its node for a grade-separated one (_line_key).
        self.lift: dict[int, list[tuple[float, float]]] = defaultdict(list)
        self.inserted = 0
        self.snapped = 0
        self.separated = 0
        # NVDB joins (#113).
        self.exclude: set[int] = set()  # line keys drawn but not routed
        self.nvdb_points: dict[int, list[tuple[float, float]]] = defaultdict(list)  # way index
        self.connectors: list[tuple[tuple[float, float], tuple[float, float]]] = []
        self.nvdb_keys = np.empty(0, dtype=np.int64)  # sorted keys of the NVDB join nodes
        self.decided: dict[int, tuple[str, float]] = {}  # line key → (decision, length m)
        self._measured: set[tuple[int, int]] = set()  # (line key, part start) counted
        self.nvdb_crossings = 0
        self.nvdb_touches = 0
        self.nvdb_grade_separated = 0

    def stats(self) -> dict:
        out = {
            "inserted": self.inserted,
            "snapped": self.snapped,
            "separated": self.separated,
            "nodes": len(self.nodes),
        }
        if (
            self.decided
            or self.nvdb_crossings
            or self.nvdb_touches
            or self.nvdb_grade_separated
            or self.connectors
        ):
            km: dict[str, float] = defaultdict(float)
            n: dict[str, int] = defaultdict(int)
            for what, length in self.decided.values():
                km[what] += length / 1000
                n[what] += 1
            out["nvdb"] = {
                "crossings": self.nvdb_crossings,
                "touches": self.nvdb_touches,
                "grade_separated": self.nvdb_grade_separated,
                "connectors": len(self.connectors),
                **{f"{k}_lines": n[k] for k in sorted(n)},
                **{f"{k}_km": round(km[k], 1) for k in sorted(km)},
            }
        return out

    def routes(self, layer: str, fid: int, t: int | None) -> bool:
        """True if the line is part of the routable network."""
        return routable(layer, t) and _line_key(layer, fid) not in self.exclude

    def excluded(self, layer: str, fid: int) -> bool:
        return _line_key(layer, fid) in self.exclude

    @classmethod
    def find(cls, sources: list[tuple[Path, str]], bbox, nvdb: RoadNet | None = None) -> Junctions:
        self = cls()
        sources = [(g, layer) for g, layer in sources if layer in LAYERS]
        joins = _Nvdb(nvdb) if nvdb is not None and nvdb.ways else None
        chunks = []
        x0, y0, x1, y1 = bbox
        for cx in np.arange(np.floor(x0 / CELL) * CELL, x1, CELL):
            for cy in np.arange(np.floor(y0 / CELL) * CELL, y1, CELL):
                cell = (
                    float(max(cx, x0)),
                    float(max(cy, y0)),
                    float(min(cx + CELL, x1)),
                    float(min(cy + CELL, y1)),
                )
                keys, geoms, level, types = _read(sources, cell)
                if joins is not None and geoms:
                    keys, geoms, level = self._decide(joins, keys, geoms, level, types)
                if geoms:
                    chunks.append(self._cell(keys, geoms, level, cell))
                    if joins is not None:
                        chunks.append(self._join(joins, keys, geoms, level, cell))
        if chunks:
            self.nodes = np.unique(np.concatenate(chunks))
        self._finish_joins()
        return self

    def _finish_joins(self) -> None:
        pts = [p for ps in self.nvdb_points.values() for p in ps]
        if pts:
            self.nvdb_keys = np.unique(key(np.array(pts)))

    @classmethod
    def of(
        cls,
        lines: list[tuple[str, int, object, bool]],
        nvdb: RoadNet | None = None,
        types: list[int | None] | None = None,
    ) -> Junctions:
        """Junctions of in-memory lines (layer, fid, geometry, at ground level); for tests."""
        self = cls()
        keys = [_line_key(layer, fid) for layer, fid, _, _ in lines]
        geoms = [g for _, _, g, _ in lines]
        level = [lv for *_, lv in lines]
        b = shapely.total_bounds(geoms)
        cell = (b[0] - REACH, b[1] - REACH, b[2] + REACH + 1, b[3] + REACH + 1)
        chunks = []
        joins = _Nvdb(nvdb) if nvdb is not None and nvdb.ways else None
        if joins is not None:
            keys, geoms, level = self._decide(
                joins, keys, geoms, level, types or [None] * len(keys)
            )
        if geoms:
            chunks.append(self._cell(keys, geoms, level, cell))
            if joins is not None:
                chunks.append(self._join(joins, keys, geoms, level, cell))
        self.nodes = np.unique(np.concatenate(chunks)) if chunks else self.nodes
        self._finish_joins()
        return self

    def _decide(self, joins: _Nvdb, keys, geoms, level, types):
        """Leave out the lines NVDB replaces (`exclude`); returns the routable rest."""
        keep = []
        for i, (k, g, t) in enumerate(zip(keys, geoms, types, strict=True)):
            layer = LAYERS[k >> 40]
            if k not in self.decided:
                if layer == "vaglinje":
                    cover = joins.cover(g, joins.all)
                    what = "roads_replaced" if cover >= COVERED else "roads_fallback"
                elif t in DOUBLED.get(layer, ()):
                    cover = joins.cover(g, joins.walk)
                    what = "paths_doubled" if cover >= COVERED else ""
                else:
                    what = ""
                if what:
                    self.decided[k] = (what, 0.0)
                    if what in ("roads_replaced", "paths_doubled"):
                        self.exclude.add(k)
            part = (k, int(key(shapely.get_coordinates(g)[0])[0]))
            if k in self.decided and part not in self._measured:  # each part once
                self._measured.add(part)
                what, length = self.decided[k]
                self.decided[k] = (what, length + g.length)
            if k not in self.exclude:
                keep.append(i)
        return [keys[i] for i in keep], [geoms[i] for i in keep], [level[i] for i in keep]

    def _join(self, joins: _Nvdb, keys, geoms, level, cell) -> np.ndarray:
        """Shared nodes where routable lines cross NVDB ways, and connectors from loose ends."""
        x0, y0, x1, y1 = cell

        def inside(p) -> bool:
            return x0 <= p[0] < x1 and y0 <= p[1] < y1

        arr = np.array(geoms, dtype=object)
        coords = [shapely.get_coordinates(g) for g in arr]
        added: list[tuple[float, float]] = []
        on_nvdb: set[int] = set()  # keys of line ends joined by a crossing
        a, b = joins.tree.query(arr, predicate="intersects")
        for i, w in zip(a, b, strict=True):
            for p in _meeting_points(shapely.intersection(arr[i], joins.lines[w])):
                if not inside(p):
                    continue
                if joins.bridge[w] or not level[i]:
                    self.nvdb_grade_separated += 1
                    continue
                q = joins.vertex(w, p)
                at = np.flatnonzero(np.all(np.abs(coords[i] - q) < ON_LINE, axis=1))
                if len(at):  # the line has a vertex here: join at it, not a hair beside it
                    q = (float(coords[i][at[0]][0]), float(coords[i][at[0]][1]))
                else:
                    self.points[keys[i]].append(q)
                self.nvdb_points[int(w)].append(q)
                added.append(q)
                on_nvdb.add(int(key(np.array([q]))[0]))
                self.nvdb_crossings += 1
        # Vertices that touch an NVDB way without crossing it: a path end where other paths
        # meet, or a bend that reaches the way, a few millimetres off it (#179).
        for i, c in enumerate(coords):
            if not level[i]:
                continue
            a, b = joins.tree.query(shapely.points(c), predicate="dwithin", distance=TOUCH)
            for v, w in zip(a, b, strict=True):
                p = c[v]
                k = int(key(p)[0])
                if joins.bridge[w] or k in on_nvdb or not inside(p):
                    continue
                q = (float(p[0]), float(p[1]))
                self.nvdb_points[int(w)].append(q)
                added.append(q)
                on_nvdb.add(k)
                self.nvdb_touches += 1
        # A line end is loose when no other routable line of the cell passes through it; it
        # reaches REACH metres for NVDB. An end where other lines meet reaches MEET metres
        # (#179): Topografi 50 often ends a junction of paths just short of the road.
        per_line = [np.unique(key(c)) for c in coords]
        u, n = np.unique(np.concatenate(per_line), return_counts=True)
        shared = set(u[n > 1].tolist())
        lm_tree = shapely.STRtree(arr)
        for i, c in enumerate(coords):
            for end in (c[0], c[-1]):
                k = int(key(end)[0])
                if not inside(end) or k in on_nvdb:
                    continue
                p = shapely.Point(end)
                if k in shared:
                    if not level[i]:
                        continue
                    reach = MEET
                elif any(j != i for j in lm_tree.query(p, predicate="dwithin", distance=SNAP)):
                    continue  # joined to another line (snapped in _cell)
                else:
                    reach = REACH
                near = [
                    w
                    for w in joins.tree.query(p, predicate="dwithin", distance=reach)
                    if not joins.bridge[w]
                ]
                if not near:
                    continue
                w = min(near, key=lambda w: shapely.distance(p, joins.lines[w]))
                xy = (float(end[0]), float(end[1]))
                if shapely.distance(p, joins.lines[w]) >= ON_LINE:
                    q = joins.vertex(
                        w, shapely.get_coordinates(shapely.shortest_line(p, joins.lines[w]))[1]
                    )
                    self.connectors.append((xy, q))
                    added.append(xy)
                else:  # on the way already: the end is the shared node
                    q = xy
                    self.nvdb_crossings += 1
                self.nvdb_points[int(w)].append(q)
                added.append(q)
                on_nvdb.add(k)  # once, though several lines end here
        return key(np.array(added)) if added else np.empty(0, dtype=np.int64)

    def _cell(self, keys, geoms, level, cell) -> np.ndarray:
        """Find the junctions inside one cell; returns the keys of its shared coordinates."""
        x0, y0, x1, y1 = cell

        def inside(p) -> bool:
            return x0 <= p[0] < x1 and y0 <= p[1] < y1

        arr = np.array(geoms, dtype=object)
        coords = [shapely.get_coordinates(g) for g in arr]
        tree = shapely.STRtree(arr)
        added: list[tuple[float, float]] = []

        def is_vertex(k: int, p) -> bool:
            return bool(np.any(np.all(np.abs(coords[k] - p) < ON_LINE, axis=1)))

        a, b = tree.query(arr, predicate="intersects")
        keep = a < b
        for i, j in zip(a[keep], b[keep], strict=True):
            parts = shapely.get_parts(shapely.intersection(arr[i], arr[j]))
            for p in shapely.get_coordinates(parts[shapely.get_type_id(parts) == 0]):
                if not inside(p):
                    continue
                on = [is_vertex(k, p) for k in (i, j)]
                if all(on):
                    continue
                ends = [
                    bool(np.all(np.abs(coords[k][e] - p) < ON_LINE))
                    for k in (i, j)
                    for e in (0, -1)
                ]
                if not any(ends) and not (level[i] and level[j]):
                    continue  # a crossing under or over a bridge
                for k, v in zip((i, j), on, strict=True):
                    if not v:
                        self.points[keys[k]].append((p[0], p[1]))
                added.append((p[0], p[1]))
                self.inserted += 1
        # Loose ends: move onto the nearest routable line within SNAP metres.
        for i, c in enumerate(coords):
            for end in (c[0], c[-1]):
                if not inside(end):
                    continue
                p = shapely.Point(end)
                near = [j for j in tree.query(p, predicate="dwithin", distance=SNAP) if j != i]
                if not near or any(shapely.distance(p, arr[j]) < ON_LINE for j in near):
                    continue
                j = min(near, key=lambda j: shapely.distance(p, arr[j]))
                q = shapely.get_coordinates(shapely.shortest_line(p, arr[j]))[1]
                self.points[keys[j]].append((q[0], q[1]))
                self.points[keys[i]].append((q[0], q[1]))  # the new end of line i
                added.append((q[0], q[1]))
                self.snapped += 1
        added += self._separate(keys, coords, level, inside)
        # Coordinates inside the cell that two or more lines pass through.
        per_line = [np.unique(key(c)) for c in coords]
        allk = np.concatenate(per_line)
        u, n = np.unique(allk, return_counts=True)
        shared = u[n > 1]
        xy = unkey(shared)
        shared = shared[(xy[:, 0] >= x0) & (xy[:, 0] < x1) & (xy[:, 1] >= y0) & (xy[:, 1] < y1)]
        return np.concatenate([shared, key(np.array(added))]) if added else shared

    def _separate(self, keys, coords, level, inside) -> list[tuple[float, float]]:
        """Give lines off ground level their own node at grade-separated crossings."""
        off = [i for i, lv in enumerate(level) if not lv]
        if not off:
            return []
        k_all, arms, ground = [], [], []
        for i, c in enumerate(coords):
            a = np.full(len(c), 2)
            if len(c) > 1 and not np.array_equal(c[0], c[-1]):
                a[0] = a[-1] = 1
            k_all.append(key(c))
            arms.append(a)
            ground.append(np.full(len(c), bool(level[i])))
        k_all, arms, ground = map(np.concatenate, (k_all, arms, ground))
        cand = np.unique(k_all[~ground])
        m = np.isin(k_all, cand)
        u, inv = np.unique(k_all[m], return_inverse=True)
        up = np.bincount(inv, weights=arms[m] * ground[m], minlength=len(u))
        down = np.bincount(inv, weights=arms[m] * ~ground[m], minlength=len(u))
        crossing = u[(up >= 2) & (down >= 2)]
        if not len(crossing):
            return []
        added = []
        for p in unkey(crossing):
            if not inside(p):
                continue
            self.separated += 1
            added.append((p[0], p[1] + LIFT))
        hit = set(crossing.tolist())
        for i in off:
            for kk, p in zip(key(coords[i]).tolist(), coords[i], strict=True):
                if kk in hit and inside(p):
                    self.lift[keys[i]].append((p[0], p[1]))
        return added

    def apply(self, layer: str, fid: int, g):
        """The line with its junction points inserted (ends moved when snapped) and moved off
        the ground-level node at grade-separated crossings."""
        k = _line_key(layer, fid)
        pts, lift = self.points.get(k), self.lift.get(k)
        if not pts and not lift:
            return g
        parts = [_insert(p, pts) if pts else p for p in shapely.get_parts(g)]
        if lift:
            parts = [_lift(p, lift) for p in parts]
        return parts[0] if g.geom_type == "LineString" else shapely.MultiLineString(parts)

    def shared(self, keys: np.ndarray) -> np.ndarray:
        """Index into `nodes` of each key, -1 where the coordinate is not shared."""
        idx = np.searchsorted(self.nodes, keys)
        idx[idx >= len(self.nodes)] = 0
        hit = len(self.nodes) > 0 and self.nodes[idx] == keys
        return np.where(hit, idx, -1)


def _read(sources, bbox):
    keys: list[int] = []
    geoms: list = []
    level: list[bool] = []
    types: list[int] = []
    for gpkg, layer in sources:
        info = pyogrio.read_info(gpkg, layer=layer)
        cols = ["objekttypnr"] + (["bro_och_tunnel"] if "bro_och_tunnel" in info["fields"] else [])
        _, fids, wkb, fields = pyogrio.raw.read(
            gpkg, layer=layer, bbox=bbox, columns=cols, return_fids=True
        )
        bridge = fields[1] if len(fields) > 1 else [None] * len(fids)
        for fid, g, t, b in zip(fids, shapely.from_wkb(wkb), fields[0], bridge, strict=True):
            if g is None or g.is_empty or not routable(layer, int(t)):
                continue
            for part in shapely.get_parts(g):
                keys.append(_line_key(layer, int(fid)))
                geoms.append(part)
                level.append(b in LEVEL)
                types.append(int(t))
    return keys, geoms, level, types


class _Nvdb:
    """NVDB ways as lines for the joins: a tree over all, one over the cycle/foot network."""

    def __init__(self, rn: RoadNet):
        self.lines = np.array([rn.line(w) for w in rn.ways], dtype=object)
        self.bridge = np.array(["lm:bro" in w.tags for w in rn.ways])
        walk = np.array([w.tags["lm:net"] in ("cykel", "gang") for w in rn.ways])
        self.tree = shapely.STRtree(self.lines)
        self.all = self.tree
        self.walk = shapely.STRtree(self.lines[walk])

    def vertex(self, w: int, p) -> tuple[float, float]:
        """p, or the vertex of way w it is on (so a join at an NVDB node uses that node)."""
        c = shapely.get_coordinates(self.lines[w])
        d = np.hypot(c[:, 0] - p[0], c[:, 1] - p[1])
        k = int(np.argmin(d))
        q = c[k] if d[k] < ON_LINE / 2 else p  # stays within ON_LINE of the crossing line
        return (float(q[0]), float(q[1]))

    @staticmethod
    def cover(g, tree: shapely.STRtree) -> float:
        """Share of the line within NEAR metres of a line in `tree`."""
        n = max(2, int(g.length // SAMPLE) + 1)
        pts = shapely.line_interpolate_point(g, np.linspace(0, 1, n), normalized=True)
        hit = np.unique(tree.query(pts, predicate="dwithin", distance=NEAR)[0])
        return len(hit) / n


def _meeting_points(ix) -> np.ndarray:
    """Where two lines meet: the points of their intersection, and both ends of each stretch
    they share. Lines digitised from the same source often share a stretch, sometimes one
    shorter than a centimetre, where they touch (#179)."""
    parts = shapely.get_parts(ix)
    kind = shapely.get_type_id(parts)
    pts = [shapely.get_coordinates(parts[kind == 0])]
    for line in parts[kind == 1]:
        c = shapely.get_coordinates(line)
        pts.append(c[[0, -1]])
    out = np.concatenate(pts) if pts else np.empty((0, 2))
    return out[np.unique(key(out), return_index=True)[1]] if len(out) else out


def _lift(line, pts: list[tuple[float, float]]):
    c = shapely.get_coordinates(line)
    for x, y in pts:
        at = np.all(np.abs(c - (x, y)) < ON_LINE, axis=1)
        c[at] = (round(x, 2), round(y, 2) + LIFT)  # on the key grid, like the node
    return shapely.LineString(c)


def _insert(line, pts: list[tuple[float, float]]):
    c = shapely.get_coordinates(line)
    pos = list(shapely.line_locate_point(line, shapely.points(c)))
    out = list(map(tuple, c))
    length = line.length
    for x, y in pts:
        p = shapely.Point(x, y)
        d = line.distance(p)
        if d > SNAP + ON_LINE:
            continue  # a point on another part of the feature
        s = line.project(p)
        if d >= ON_LINE:  # a snapped end of this line: move the nearer end
            out[0 if s < length / 2 else -1] = (x, y)
            continue
        near = [abs(s - q) for q in pos]
        if min(near) < ON_LINE:  # already a vertex here: make it exact
            out[int(np.argmin(near))] = (x, y)
            continue
        k = int(np.searchsorted(pos, s))
        out.insert(k, (x, y))
        pos.insert(k, s)
    return shapely.LineString(out)
