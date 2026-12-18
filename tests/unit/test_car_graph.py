"""The website's car routing graph (#182): a tiny network written as convert-stage PBFs."""

from __future__ import annotations

import json

import numpy as np
import osmium
import pytest

from allemanskartan import car_graph as cg

# Points in WGS84 (lon, lat) near Stockholm; about 570 m between B and C.
P = {
    1: (18.00, 59.30),  # A
    2: (18.005, 59.3006),  # shape point between A and B, about 67 m off the line
    3: (18.01, 59.30),  # B
    4: (18.02, 59.30),  # C
    5: (18.01, 59.31),  # D
    6: (18.01, 59.70),  # E, across a 44 km ferry from D
    7: (18.03, 59.30),  # F, past a closed road
}


def write_stage(d):
    d.mkdir()
    with osmium.SimpleWriter(str(d / cg.NODE_FILE)) as w:
        for i in (1, 3):  # join nodes live in the kommunikation file
            w.add_node(osmium.osm.mutable.Node(id=i, location=P[i]))
    with osmium.SimpleWriter(str(d / cg.WAY_FILE)) as w:
        for i in (2, 4, 5, 6, 7):
            w.add_node(osmium.osm.mutable.Node(id=i, location=P[i]))
        road = {"lm:net": "bil", "maxspeed": "50", "lm:klass": "5"}
        for wid, nodes, extra in (
            (11, [1, 2, 3], {}),
            (12, [3, 4], {"oneway": "yes", "lm:motorvag": "motorvag", "maxspeed": "110"}),
            (13, [3, 5], {}),
            (14, [5, 6], {"lm:farja": "yes"}),
            (15, [4, 7], {"lm:stangd": "motorfordon"}),
            (16, [1, 5], {"lm:net": "cykel"}),
        ):
            w.add_way(osmium.osm.mutable.Way(id=wid, nodes=nodes, tags={**road, **extra}))
        w.add_relation(
            osmium.osm.mutable.Relation(
                id=21,
                members=[("w", 11, "from"), ("n", 3, "via"), ("w", 13, "to")],
                tags={"type": "restriction", "restriction": "no_left_turn"},
            )
        )


def read_files(d):
    g = np.fromfile(d / cg.GRAPH, np.uint8)
    magic, version, N, M, B, _ = np.frombuffer(g[:24], np.uint32)
    o = 24

    def take(dtype, n):
        nonlocal o
        a = np.frombuffer(g[o : o + n * np.dtype(dtype).itemsize], dtype)
        o += a.nbytes
        return a

    out = {"magic": magic, "version": version}
    out["lat"], out["lon"] = take(np.int32, N), take(np.int32, N)
    out["first"], out["head"] = take(np.uint32, N + 1), take(np.uint32, M)
    out["time"] = take(np.uint32, M)
    out["bans"] = take(np.uint32, 2 * B).reshape(-1, 2)
    out["flags"] = take(np.uint8, M)
    assert o == len(g)
    s = np.fromfile(d / cg.SHAPE, np.uint8)
    smagic, _, sM, ncounts, ndata, _ = np.frombuffer(s[:24], np.uint32)
    assert smagic == cg.SHAPE_MAGIC and sM == M and 24 + ncounts + ndata == len(s)
    counts = leb128(s[24 : 24 + ncounts])
    assert len(counts) == M
    out["shape_bytes"] = counts
    out["shape"] = s[24 + ncounts :]
    return out


def leb128(b):
    vals, v, shift = [], 0, 0
    for byte in b.tolist():
        v |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            vals.append(v)
            v, shift = 0, 0
    return vals


def unzig(v):
    return (v >> 1) ^ -(v & 1)


def tail_of(f, a):
    return int(np.searchsorted(f["first"], a, side="right") - 1)


def node_at(f, lon, lat):
    d = (f["lon"] - lon * 1e6) ** 2 + (f["lat"] - lat * 1e6) ** 2
    return int(np.argmin(d))


def arc(f, a, b):
    for i in range(f["first"][a], f["first"][a + 1]):
        if f["head"][i] == b:
            return i
    return None


def shape_of(f, a):
    """Inner points of arc a in travel order, as (lon, lat) in 1e-6 degrees."""
    if f["flags"][a] & cg.TWIN_BIT:
        t, h = tail_of(f, a), int(f["head"][a])
        return shape_of(f, arc(f, h, t))[::-1]
    start = sum(f["shape_bytes"][:a])
    vals = leb128(f["shape"][start : start + f["shape_bytes"][a]])
    t = tail_of(f, a)
    y, x, pts = int(f["lat"][t]), int(f["lon"][t]), []
    for dy, dx in zip(vals[0::2], vals[1::2], strict=True):
        y, x = y + unzig(dy), x + unzig(dx)
        pts.append((x, y))
    return pts


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d = tmp_path_factory.mktemp("car")
    write_stage(d / "convert")
    graph = cg.build(cg.read([d / "convert"]))
    detail = cg.write(graph, d / "out", {"built": "2026-12-11"})
    return read_files(d / "out"), detail, d / "out"


def test_nodes_arcs_and_what_is_left_out(built):
    f, detail, _ = built
    assert f["magic"] == cg.GRAPH_MAGIC and f["version"] == cg.VERSION
    # A, B, C, D, E; the closed road to F and the cycle way are not in the graph.
    assert detail["nodes"] == 5 and detail["closed_ways"] == 1
    A, B, C = node_at(f, *P[1]), node_at(f, *P[3]), node_at(f, *P[4])
    assert arc(f, B, C) is not None and arc(f, C, B) is None  # one-way
    assert arc(f, A, B) is not None and arc(f, B, A) is not None
    assert detail["arcs"] == 7  # AB, BA, BC, BD, DB, DE, ED
    assert f["flags"][arc(f, B, C)] & cg.MOTORWAY_BIT


def test_time_follows_speed_class_and_ferry(built):
    f, _, _ = built
    A, B, D, E = (node_at(f, *P[i]) for i in (1, 3, 5, 6))
    ab = cg._metres(*P[1], *P[2]) + cg._metres(*P[2], *P[3])
    assert f["time"][arc(f, A, B)] == pytest.approx(ab / (50 * cg.CLASS_FACTOR[5] / 3.6) * 10, 1e-3)
    de = cg._metres(*P[5], *P[6])
    _, kmh, wait = cg.FERRY[2]  # a 44 km line
    assert f["time"][arc(f, D, E)] == pytest.approx((de / (kmh / 3.6) + wait * 60) * 10, 1e-3)
    assert f["flags"][arc(f, D, E)] & cg.FERRY_BIT
    # E is only reached by the ferry, so leaving it is boarding from a pier with no land road.
    assert f["time"][arc(f, E, D)] == pytest.approx(de / (kmh / 3.6) * 10, 1e-3)


def test_turn_ban_is_a_pair_of_arcs(built):
    f, detail, _ = built
    A, B, D = (node_at(f, *P[i]) for i in (1, 3, 5))
    assert detail["bans"] == 1 and detail["restrictions_unmatched"] == 0
    assert f["bans"].tolist() == [[arc(f, A, B), arc(f, B, D)]]


def test_shape_keeps_the_bend_and_twins_share_it(built):
    f, _, _ = built
    A, B = node_at(f, *P[1]), node_at(f, *P[3])
    there = shape_of(f, arc(f, A, B))
    assert there == [(round(P[2][0] * 1e6), round(P[2][1] * 1e6))]
    back = arc(f, B, A)
    assert f["flags"][back] & cg.TWIN_BIT and f["shape_bytes"][back] == 0
    assert shape_of(f, back) == there
    assert shape_of(f, arc(f, B, node_at(f, *P[5]))) == []  # straight


def test_metadata(built):
    _, detail, out = built
    meta = json.loads((out / cg.META).read_text())
    assert meta["version"] == cg.VERSION and meta["built"] == "2026-12-11"
    assert meta["files"] == {
        cg.GRAPH: detail["graph_bytes"],
        cg.SHAPE: detail["shape_bytes"],
        cg.LIMITS: detail["limits_bytes"],
        cg.NAMES: detail["names_bytes"],
    }
    assert meta["limits"]["graph_crc32"] == read_limits(out)["crc"]
    assert meta["names"] == {"version": 1, "graph_crc32": read_names(out)["crc"], "count": 0}
    assert meta["counts"]["nodes"] == 5


def test_varints_round_trip():
    v = np.array([0, 1, 127, 128, 16_383, 16_384, 2**28, 2**35 - 1], np.uint64)
    data, n = cg.varints(v)
    assert leb128(data) == v.tolist() and n.tolist() == [1, 1, 1, 2, 2, 3, 5, 5]
    assert [unzig(int(z)) for z in cg.zigzag(np.array([0, -1, 1, -64, 64]))] == [0, -1, 1, -64, 64]


# A four-arm roundabout (#203), about 30 m across, driven anticlockwise: N → W → X → S → E → N.
# The west arm has split carriageways: in at W, out at X. The north exit is banned from the ring.
# The east arm meets a side road 60 m out, an ordinary junction near the roundabout.
R = {
    101: (18.1000, 59.30027),  # N on the ring
    102: (18.09948, 59.30000),  # W
    103: (18.09963, 59.29981),  # X, the west exit
    104: (18.1000, 59.29973),  # S
    105: (18.10052, 59.30000),  # E
    111: (18.1000, 59.3010),  # north arm end
    112: (18.0980, 59.30010),  # west entry carriageway start
    113: (18.0980, 59.29985),  # west exit carriageway end
    114: (18.1000, 59.2990),  # south arm end
    115: (18.1015, 59.30000),  # on the east arm, 60 m out: the side road
    116: (18.1030, 59.30000),  # east arm end
    117: (18.1015, 59.3008),  # side road end
}


def write_roundabout(d):
    d.mkdir()
    with osmium.SimpleWriter(str(d / cg.NODE_FILE)) as w:
        for i in (101, 102, 103, 104, 105, 115):
            w.add_node(osmium.osm.mutable.Node(id=i, location=R[i]))
    with osmium.SimpleWriter(str(d / cg.WAY_FILE)) as w:
        for i in (111, 112, 113, 114, 116, 117):
            w.add_node(osmium.osm.mutable.Node(id=i, location=R[i]))
        road = {"lm:net": "bil", "maxspeed": "50", "lm:klass": "5"}
        ring = {**road, "junction": "roundabout", "oneway": "yes", "maxspeed": "30"}
        for wid, nodes, extra in (
            (201, [101, 102], ring),
            (202, [102, 103], ring),
            (203, [103, 104], ring),
            (204, [104, 105], ring),
            (205, [105, 101], ring),
            (211, [101, 111], road),  # north, two-way
            (212, [112, 102], {**road, "oneway": "yes"}),  # west in
            (213, [103, 113], {**road, "oneway": "yes"}),  # west out
            (214, [104, 114], road),  # south, two-way
            (215, [105, 115], road),  # east, two-way
            (216, [115, 116], road),
            (217, [115, 117], road),  # side road
        ):
            w.add_way(osmium.osm.mutable.Way(id=wid, nodes=nodes, tags=extra))
        w.add_relation(
            osmium.osm.mutable.Relation(
                id=221,
                members=[("w", 205, "from"), ("n", 101, "via"), ("w", 211, "to")],
                tags={"type": "restriction", "restriction": "no_right_turn"},
            )
        )


@pytest.fixture(scope="module")
def roundabout(tmp_path_factory):
    d = tmp_path_factory.mktemp("roundabout")
    write_roundabout(d / "convert")
    graph = cg.build(cg.read([d / "convert"]))
    detail = cg.write(graph, d / "out", {"built": "2026-12-15"})
    return read_files(d / "out"), detail, d / "out"


def test_roundabout_arcs_are_flagged_in_the_direction_of_travel(roundabout):
    f, detail, out = roundabout
    n = {k: node_at(f, *R[k]) for k in R}
    ring = [(101, 102), (102, 103), (103, 104), (104, 105), (105, 101)]
    for a, b in ring:
        assert f["flags"][arc(f, n[a], n[b])] & cg.ROUNDABOUT_BIT, (a, b)
        assert arc(f, n[b], n[a]) is None  # one-way: no arc against the ring
    # Approaches and exits are not on the roundabout, in either direction, also where the reverse
    # arc shares the shape of the forward one (twin).
    for a, b in (
        (101, 111),
        (111, 101),
        (112, 102),
        (103, 113),
        (104, 114),
        (114, 104),
        (105, 115),
        (115, 105),
        (115, 117),
    ):
        x = arc(f, n[a], n[b])
        assert x is not None and not f["flags"][x] & cg.ROUNDABOUT_BIT, (a, b)
    assert f["flags"][arc(f, n[111], n[101])] & cg.TWIN_BIT
    # The entry-only carriageway has no way out of the ring at W, the exit-only none in at X.
    assert arc(f, n[102], n[112]) is None and arc(f, n[113], n[103]) is None
    # The banned exit is a pair of arcs, as any other ban.
    assert f["bans"].tolist() == [[arc(f, n[105], n[101]), arc(f, n[101], n[111])]]
    assert detail["roundabout_ways"] == 5 and detail["roundabout_arcs"] == 5
    assert detail["roundabout_two_way"] == 0
    meta = json.loads((out / cg.META).read_text())
    assert meta["flags"]["roundabout"] == cg.ROUNDABOUT_BIT == 8
    assert meta["counts"]["roundabout_arcs"] == 5 and meta["version"] == 1


def test_roads_without_the_tag_are_not_flagged(built):
    f, detail, _ = built
    assert not np.any(f["flags"] & cg.ROUNDABOUT_BIT)
    assert detail["roundabout_arcs"] == 0
    assert not np.any(f["flags"] & cg.RAMP_BIT)
    assert detail["ramp_arcs"] == 0


# A motorway with an exit and an entrance (#202), eastbound only: M1 → M2 → M3 → M4. The exit
# leaves M2 at a shallow angle and forks at F: north to a local road, east to J, from where the
# entrance merges at M3. A slower ordinary road runs beside the exit between M2 and F, and a
# local road runs parallel to the motorway without touching it.
Q = {
    301: (18.000, 59.4000),  # M1
    302: (18.010, 59.4000),  # M2, the diverge
    303: (18.030, 59.4000),  # M3, the merge
    304: (18.040, 59.4000),  # M4
    311: (18.013, 59.4004),  # shape point on the exit
    312: (18.016, 59.4010),  # F, the fork on the exit
    313: (18.017, 59.4030),  # north local road end
    314: (18.022, 59.4012),  # J, the local junction
    315: (18.025, 59.4030),  # local road
    321: (18.000, 59.3990),  # the parallel road
    322: (18.040, 59.3990),
}


def write_ramps(d):
    d.mkdir()
    with osmium.SimpleWriter(str(d / cg.NODE_FILE)) as w:
        for i in (302, 303, 312, 314):
            w.add_node(osmium.osm.mutable.Node(id=i, location=Q[i]))
    with osmium.SimpleWriter(str(d / cg.WAY_FILE)) as w:
        for i in (301, 304, 311, 313, 315, 321, 322):
            w.add_node(osmium.osm.mutable.Node(id=i, location=Q[i]))
        road = {"lm:net": "bil", "maxspeed": "50", "lm:klass": "5"}
        mway = {**road, "oneway": "yes", "maxspeed": "110", "lm:motorvag": "motorvag", "ref": "E4"}
        ramp = {**road, "lm:ramp": "yes", "maxspeed": "70"}
        for wid, nodes, extra in (
            (401, [301, 302], mway),
            (402, [302, 303], mway),
            (403, [303, 304], mway),
            (411, [302, 311, 312], {**ramp, "oneway": "yes"}),  # the exit, two arcs with 412
            (412, [312, 313], ramp),  # the fork's north branch, two-way
            (413, [312, 314], {**ramp, "oneway": "yes"}),  # the fork's east branch
            (414, [314, 303], {**ramp, "oneway": "yes"}),  # the entrance
            (421, [302, 312], {**road, "maxspeed": "20"}),  # slower road beside the exit
            (422, [314, 315], road),
            (423, [313, 315], road),
            (424, [321, 322], road),  # parallel to the motorway, not joined to it
        ):
            w.add_way(osmium.osm.mutable.Way(id=wid, nodes=nodes, tags=extra))


@pytest.fixture(scope="module")
def ramps(tmp_path_factory):
    d = tmp_path_factory.mktemp("ramps")
    write_ramps(d / "convert")
    graph = cg.build(cg.read([d / "convert"]))
    detail = cg.write(graph, d / "out", {"built": "2026-12-15"})
    return read_files(d / "out"), detail, d / "out"


def test_ramp_arcs_are_flagged_and_survive_parallel_and_twin_arcs(ramps):
    f, detail, out = ramps
    n = {k: node_at(f, *Q[k]) for k in (301, 302, 303, 304, 312, 313, 314, 315, 321, 322)}
    flag = {(a, b): int(f["flags"][arc(f, n[a], n[b])]) for a, b in [
        (301, 302), (302, 303), (303, 304),  # motorway
        (302, 312), (312, 313), (313, 312), (312, 314), (314, 303),  # ramps
        (312, 302), (314, 315), (321, 322), (322, 321),  # ordinary roads
    ]}  # fmt: skip
    for k in ((302, 312), (312, 313), (313, 312), (312, 314), (314, 303)):
        assert flag[k] & cg.RAMP_BIT and not flag[k] & cg.MOTORWAY_BIT, k
    for k in ((301, 302), (302, 303), (303, 304)):
        assert flag[k] & cg.MOTORWAY_BIT and not flag[k] & cg.RAMP_BIT, k
    for k in ((312, 302), (314, 315), (321, 322), (322, 321)):
        assert not flag[k] & (cg.RAMP_BIT | cg.ROUNDABOUT_BIT), k
    # The faster ramp wins the parallel pair M2 → F; against it, only the slow road goes back.
    # Both arcs of the two-way branch are ramps, also the twin that borrows the other's shape.
    assert flag[(313, 312)] & cg.TWIN_BIT or flag[(312, 313)] & cg.TWIN_BIT
    # The exit's shape point stays a bend in the shape, not a node: a ramp of two ways has two arcs.
    assert len(shape_of(f, arc(f, n[302], n[312]))) == 1
    assert detail["ramp_ways"] == 4 and detail["ramp_arcs"] == 5
    meta = json.loads((out / cg.META).read_text())
    assert meta["flags"]["ramp"] == cg.RAMP_BIT == 16
    assert meta["counts"]["ramp_arcs"] == 5 and meta["version"] == 1


# Posted limits (#200). A road A–B–C–D eastwards, each piece its own way as roadnet writes
# them where the tags change, plus a ferry and a road without a limit.
L = {
    31: (18.00, 59.40),  # A
    32: (18.01, 59.40),  # B: the limit changes here, between junctions
    33: (18.02, 59.40),  # C
    34: (18.03, 59.40),  # D
    35: (18.03, 59.45),  # E, across a ferry from D
    36: (18.04, 59.40),  # F, on a road with no limit in NVDB
}
LIMIT_WAYS = (
    # A–B: 70 eastbound, 50 westbound, a deviating limit westbound at some times.
    (
        41,
        [31, 32],
        {
            "lm:hastighet_fram": "70",
            "lm:hastighet_bak": "50",
            "lm:hastighet_bak_villkor": "yes",
            "maxspeed": "50",
        },
    ),
    # B–C: 30 both ways, but banned to through traffic: walking pace for routing.
    (42, [32, 33], {"lm:hastighet_fram": "30", "lm:hastighet_bak": "30", "maxspeed": "5"}),
    # C–D: speed rows that disagree eastbound, walking pace westbound.
    (
        43,
        [33, 34],
        {"lm:hastighet_fram": "konflikt", "lm:hastighet_bak": "gångfart", "maxspeed": "5"},
    ),
    (44, [34, 35], {"lm:farja": "yes"}),
    (45, [34, 36], {}),  # no speed row
)


def write_limits(d, posted=True):
    d.mkdir()
    with osmium.SimpleWriter(str(d / cg.NODE_FILE)):
        pass
    with osmium.SimpleWriter(str(d / cg.WAY_FILE)) as w:
        for i, xy in L.items():
            w.add_node(osmium.osm.mutable.Node(id=i, location=xy))
        for wid, nodes, extra in LIMIT_WAYS:
            tags = {"lm:net": "bil", "lm:klass": "5", **extra}
            if not posted:
                tags = {k: v for k, v in tags.items() if not k.startswith("lm:hastighet")}
            w.add_way(osmium.osm.mutable.Way(id=wid, nodes=nodes, tags=tags))


def read_limits(d):
    b = np.fromfile(d / cg.LIMITS, np.uint8)
    magic, version, M, crc = np.frombuffer(b[:16], np.uint32)
    assert magic == cg.LIMITS_MAGIC and version == cg.LIMITS_VERSION
    assert len(b) == 16 + 2 * M
    return {"crc": int(crc), "limit": b[16 : 16 + M], "info": b[16 + M :]}


@pytest.fixture(scope="module")
def limits(tmp_path_factory):
    d = tmp_path_factory.mktemp("limits")
    write_limits(d / "convert")
    detail = cg.write(cg.build(cg.read([d / "convert"])), d / "out", {"built": "2026-12-16"})
    return read_files(d / "out"), read_limits(d / "out"), detail, d / "out"


def _arc(f, a, b):
    """The arc from node near point a to node near point b."""
    lat, lon = f["lat"] / 1e6, f["lon"] / 1e6

    def node(p):
        return int(np.argmin((lon - L[p][0]) ** 2 + (lat - L[p][1]) ** 2))

    u, v = node(a), node(b)
    (arc,) = [e for e in range(f["first"][u], f["first"][u + 1]) if f["head"][e] == v]
    return arc


def test_posted_limits_follow_the_direction_of_travel(limits):
    f, lim, _, _ = limits
    east, west = _arc(f, 31, 32), _arc(f, 32, 31)
    assert (lim["limit"][east], lim["info"][east]) == (70, 0)
    assert (lim["limit"][west], lim["info"][west]) == (50, cg.LIMIT_CONDITIONAL)


def test_a_limit_change_between_junctions_is_a_node(limits):
    f, lim, _, _ = limits
    assert lim["limit"][_arc(f, 31, 32)] == 70
    assert lim["limit"][_arc(f, 32, 33)] == 30  # from B, which only the change makes a node


def test_a_routing_penalty_keeps_the_posted_limit(limits):
    f, lim, _, _ = limits
    arc = _arc(f, 32, 33)
    assert lim["limit"][arc] == 30
    assert f["time"][arc] == 4970  # 566 m at 5 km/h × 0.82 in deciseconds; at 30 it is 828


def test_no_numeric_limit_says_why(limits):
    f, lim, detail, _ = limits
    for a, b, info in (
        (33, 34, cg.LIMIT_CONFLICT),
        (34, 33, cg.LIMIT_WALKING),
        (34, 35, 0),  # ferry
        (34, 36, 0),  # no speed row
    ):
        arc = _arc(f, a, b)
        assert (lim["limit"][arc], lim["info"][arc]) == (0, info)
    assert detail["limit_missing_arcs"] == 4  # the ferry and the road without, both ways
    assert detail["limit_conflict_arcs"] == detail["limit_walking_arcs"] == 1
    assert detail["limit_conditional_arcs"] == 1


def test_posted_limits_leave_the_graph_unchanged(limits, tmp_path):
    """Routing reads `maxspeed` only: without the posted tags the graph is the same, byte
    for byte, and the limits file is tied to it by its checksum."""
    f, lim, _, out = limits
    write_limits(tmp_path / "convert", posted=False)
    cg.write(cg.build(cg.read([tmp_path / "convert"])), tmp_path / "out", {"built": "2026-12-16"})
    assert (tmp_path / "out" / cg.GRAPH).read_bytes() == (out / cg.GRAPH).read_bytes()
    assert (tmp_path / "out" / cg.SHAPE).read_bytes() == (out / cg.SHAPE).read_bytes()
    assert not read_limits(tmp_path / "out")["limit"].any()
    import zlib

    assert lim["crc"] == zlib.crc32((out / cg.GRAPH).read_bytes())


def test_posted_limit_values():
    assert cg.posted_limit("110", False) == (110, 0)
    assert cg.posted_limit("30", True) == (30, cg.LIMIT_CONDITIONAL)
    assert cg.posted_limit("gångfart", False) == (0, cg.LIMIT_WALKING)
    assert cg.posted_limit("varierande", True) == (0, cg.LIMIT_VARIABLE | cg.LIMIT_CONDITIONAL)
    assert cg.posted_limit("konflikt", False) == (0, cg.LIMIT_CONFLICT)
    assert cg.posted_limit(None, False) == (0, 0)
    assert cg.posted_limit("999", False) == (0, 0)


# Names (#212). A street with a bend (so one direction borrows the other's shape), a road
# named by its number, a road without a name and a name with odd spacing.
NM = {
    51: (18.00, 59.50),  # A
    52: (18.005, 59.5006),  # shape point between A and B
    53: (18.01, 59.50),  # B
    54: (18.02, 59.50),  # C
    55: (18.01, 59.51),  # D
}
NAME_WAYS = (
    (61, [51, 52, 53], {"name": "Storgatan"}),
    (62, [53, 54], {"name": "E18", "ref": "E18", "oneway": "yes", "lm:motorvag": "motorvag"}),
    (63, [53, 55], {}),
    (64, [55, 54], {"name": " Åsgränd\n  norra "}),
)


def write_names(d, named=True):
    d.mkdir()
    with osmium.SimpleWriter(str(d / cg.NODE_FILE)):
        pass
    with osmium.SimpleWriter(str(d / cg.WAY_FILE)) as w:
        for i, xy in NM.items():
            w.add_node(osmium.osm.mutable.Node(id=i, location=xy))
        for wid, nodes, extra in NAME_WAYS:
            tags = {"lm:net": "bil", "lm:klass": "5", "maxspeed": "50", **extra}
            if not named:
                tags = {k: v for k, v in tags.items() if k not in ("name", "ref")}
            w.add_way(osmium.osm.mutable.Way(id=wid, nodes=nodes, tags=tags))


def read_names(d):
    b = np.fromfile(d / cg.NAMES, np.uint8)
    magic, version, M, crc, L, S = np.frombuffer(b[:24], np.uint32)
    assert magic == cg.NAMES_MAGIC and version == cg.NAMES_VERSION
    assert len(b) == 24 + 3 * M + S
    index = b[24 : 24 + 3 * M].reshape(-1, 3).astype(np.uint32)
    index = index[:, 0] | index[:, 1] << 8 | index[:, 2] << 16
    text = bytes(b[24 + 3 * M :]).decode("utf-8")
    names = text.split("\n") if text else []
    assert len(names) == L
    return {"crc": int(crc), "index": index, "names": names}


@pytest.fixture(scope="module")
def named(tmp_path_factory):
    d = tmp_path_factory.mktemp("names")
    write_names(d / "convert")
    detail = cg.write(cg.build(cg.read([d / "convert"])), d / "out", {"built": "2026-12-17"})
    return read_files(d / "out"), read_names(d / "out"), detail, d / "out"


def _name_arc(f, a, b):
    lat, lon = f["lat"] / 1e6, f["lon"] / 1e6

    def node(p):
        return int(np.argmin((lon - NM[p][0]) ** 2 + (lat - NM[p][1]) ** 2))

    u, v = node(a), node(b)
    (arc,) = [e for e in range(f["first"][u], f["first"][u + 1]) if f["head"][e] == v]
    return arc


def test_each_arc_has_its_ways_name(named):
    f, nm, detail, _ = named
    assert nm["names"] == ["E18", "Storgatan", "Åsgränd norra"]

    def name(a, b):
        i = nm["index"][_name_arc(f, a, b)]
        return nm["names"][i - 1] if i else None

    # Both directions of the bent street, one of them borrowing the other's shape.
    assert name(51, 53) == name(53, 51) == "Storgatan"
    twins = [f["flags"][_name_arc(f, *ab)] & cg.TWIN_BIT for ab in ((51, 53), (53, 51))]
    assert sorted(bool(t) for t in twins) == [False, True]
    assert name(53, 54) == "E18"  # a motorway is named by its number (#143)
    assert name(53, 55) is None and name(55, 53) is None
    assert name(55, 54) == "Åsgränd norra"  # spaces and line breaks collapsed
    assert detail["names"] == 3 and detail["named_arcs"] == 5


def test_names_leave_the_graph_unchanged(named, tmp_path):
    """Names add no node: without them the graph is the same, byte for byte, and the names
    file is tied to it by its checksum."""
    import zlib

    f, nm, _, out = named
    write_names(tmp_path / "convert", named=False)
    cg.write(cg.build(cg.read([tmp_path / "convert"])), tmp_path / "out", {"built": "2026-12-17"})
    assert (tmp_path / "out" / cg.GRAPH).read_bytes() == (out / cg.GRAPH).read_bytes()
    assert (tmp_path / "out" / cg.SHAPE).read_bytes() == (out / cg.SHAPE).read_bytes()
    bare = read_names(tmp_path / "out")
    assert bare["names"] == [] and not bare["index"].any()
    assert nm["crc"] == zlib.crc32((out / cg.GRAPH).read_bytes())
    meta = json.loads((out / cg.META).read_text())
    assert meta["names"] == {"version": 1, "graph_crc32": nm["crc"], "count": 3}


def test_regression_reader(built):
    from allemanskartan.route_check import Car, restricted

    car = Car(built[2])
    a, b, c, d = (car.snap(lat, lon) for lon, lat in (P[1], P[3], P[4], P[5]))
    assert 580 < car.route(a, b) < 595
    assert car.route(a, b) == pytest.approx(car.route(b, a))
    assert car.route(c, b) is None
    assert restricted(car, a, d)
    assert car.route(a, d) is None
    car.bans.clear()
    assert not restricted(car, a, d)
    assert car.route(a, d) is not None


def test_route_regression_thresholds():
    from allemanskartan.route_check import result

    assert result("gate", "car", 100, 110)["passed"]
    assert not result("gate", "car", 100, 89)["passed"]
    assert not result("path", "bike", 100, 106)["passed"]
    assert not result("path", "walk", 100, None)["passed"]
    assert not result("turn", "car", 100, 100, turn_banned=False)["passed"]


def test_route_report_rejects_mixed_dates(tmp_path, monkeypatch):
    from allemanskartan import route_check

    for key, day in (("car-graph", "2026-11-17"), ("foot-graph", "2026-11-18")):
        folder = tmp_path / key
        folder.mkdir()
        (folder / (key + ".json")).write_text(
            json.dumps({"sources": {"nvdb": [day], "region": "sweden"}})
        )
    monkeypatch.setattr("sys.argv", ["route_check", str(tmp_path)])
    with pytest.raises(SystemExit) as exc:
        route_check.main()
    assert exc.value.code == 2
