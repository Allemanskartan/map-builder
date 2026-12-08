"""Junctions of the routable network (#28)."""

import numpy as np
import osmium
import shapely

from allemanskartan import network
from allemanskartan.convert import OsmSink


def line(*xy):
    return shapely.LineString(xy)


def test_a_path_crossing_a_road_at_level_gets_a_shared_vertex_on_both():
    road = line((0, 0), (100, 0))
    path = line((50, -50), (50, 50))
    j = network.Junctions.of([("vaglinje", 1, road, True), ("ovrig_vag", 2, path, True)])
    assert list(j.apply("vaglinje", 1, road).coords) == [(0, 0), (50, 0), (100, 0)]
    assert (50, 0) in list(j.apply("ovrig_vag", 2, path).coords)
    assert j.shared(network.key([(50, 0)]))[0] >= 0
    assert j.stats()["inserted"] == 1


def test_no_junction_where_a_road_is_a_bridge():
    road = line((0, 0), (100, 0))
    path = line((50, -50), (50, 50))
    j = network.Junctions.of([("vaglinje", 1, road, False), ("ovrig_vag", 2, path, True)])
    assert j.apply("vaglinje", 1, road) is road
    assert j.shared(network.key([(50, 0)]))[0] == -1


def test_a_path_ending_on_a_road_joins_it_even_at_a_bridge():
    road = line((0, 0), (100, 0))
    path = line((40, 30), (40, 0))  # T-junction: the path ends on the road
    j = network.Junctions.of([("vaglinje", 1, road, False), ("ovrig_vag", 2, path, True)])
    assert list(j.apply("vaglinje", 1, road).coords) == [(0, 0), (40, 0), (100, 0)]
    assert j.shared(network.key([(40, 0)]))[0] >= 0


def test_grade_separated_crossing_gets_two_nodes():
    # Topografi 50 splits both roads at the crossing: two pieces below, two at ground level.
    under = [line((50, 20), (50, 50)), line((50, 50), (50, 80))]
    over = [line((20, 50), (50, 50)), line((50, 50), (80, 50))]
    lines = [("vaglinje", i + 1, g, False) for i, g in enumerate(under)]
    lines += [("vaglinje", i + 3, g, True) for i, g in enumerate(over)]
    j = network.Junctions.of(lines)
    low = [j.apply("vaglinje", i + 1, g) for i, g in enumerate(under)]
    high = [j.apply("vaglinje", i + 3, g) for i, g in enumerate(over)]
    assert low[0].coords[-1] == low[1].coords[0] == (50, 50 + network.LIFT)
    assert high[0].coords[-1] == high[1].coords[0] == (50, 50)
    assert np.all(j.shared(network.key([(50, 50), (50, 50 + network.LIFT)])) >= 0)
    assert low[0].coords[0] == (50, 20)  # far end unchanged
    assert j.stats()["separated"] == 1


def test_road_continuing_into_an_underpass_stays_joined():
    road = line((50, 0), (50, 30))
    under = line((50, 30), (50, 60))
    side = line((20, 30), (50, 30))  # a side road at the end of the underpass
    j = network.Junctions.of(
        [("vaglinje", 1, road, True), ("vaglinje", 2, under, False), ("vaglinje", 3, side, True)]
    )
    assert j.apply("vaglinje", 2, under) is under
    assert j.shared(network.key([(50, 30)]))[0] >= 0
    assert j.stats()["separated"] == 0


def test_a_loose_end_within_a_metre_is_moved_onto_the_line():
    road = line((0, 0), (100, 0))
    near = line((20, 30), (20, 0.6))
    far = line((80, 30), (80, 2.0))
    j = network.Junctions.of(
        [("vaglinje", 1, road, True), ("ovrig_vag", 2, near, True), ("ovrig_vag", 3, far, True)]
    )
    assert list(j.apply("ovrig_vag", 2, near).coords)[-1] == (20, 0)
    assert (20, 0) in list(j.apply("vaglinje", 1, road).coords)
    assert j.apply("ovrig_vag", 3, far) is far
    assert j.stats()["snapped"] == 1


def test_existing_shared_vertices_become_shared_nodes():
    a = line((0, 0), (10, 0))
    b = line((10, 0), (20, 5))
    j = network.Junctions.of([("vaglinje", 1, a, True), ("vaglinje", 2, b, True)])
    assert j.stats()["inserted"] == 0
    assert np.array_equal(j.shared(network.key([(10, 0), (0, 0)])) >= 0, [True, False])


def test_winter_trails_are_not_routable():
    assert network.routable("ovrig_vag", 1846)
    assert not network.routable("ovrig_vag", 1848)
    assert not network.routable("hydrolinje", 1)


def test_key_round_trips_on_a_centimetre_grid():
    xy = np.array([[674012.345, 6594001.239], [200000.0, 7680000.0]])
    assert np.allclose(network.unkey(network.key(xy)), np.round(xy, 2))


def test_sink_writes_shared_nodes_once_and_joins_split_pieces(tmp_path):
    out = tmp_path / "t.osm.pbf"
    sink = OsmSink(out, 1000, (0, 0, 1, 1), shared=np.array([[0.5, 0.5]]))
    sink.way(np.array([[0.1, 0.1], [0.5, 0.5]]), {"a": "1"}, shared=np.array([-1, 0]))
    sink.way(np.array([[0.5, 0.5], [0.9, 0.1]]), {"a": "2"}, shared=np.array([0, -1]))
    end = sink.last_node
    sink.way(np.array([[0.9, 0.1], [0.9, 0.9]]), {"a": "3"}, shared=np.array([-1, -1]), first=end)
    ring = np.array([[0.2, 0.2], [0.3, 0.2], [0.2, 0.3], [0.2, 0.2]])
    sink.way(ring, {"a": "4"}, shared=np.array([-1, -1, -1, -1]))
    sink.close()
    ways = {
        w.tags["a"]: [n.ref for n in w.nodes] for w in osmium.FileProcessor(str(out)) if w.is_way()
    }
    assert ways["1"][1] == ways["2"][0] == 1000  # the shared node, written first
    assert ways["3"][0] == ways["2"][1]
    assert ways["4"][0] == ways["4"][-1]
    nodes = [n.id for n in osmium.FileProcessor(str(out)) if n.is_node()]
    assert nodes == sorted(nodes) and len(nodes) == len(set(nodes)) == 7


# ---------------------------------------------------------------- NVDB joins (#113)


def nvdb(*ways):
    """A RoadNet of straight NVDB ways: (xy0, xy1, tags)."""
    from allemanskartan.roadnet import RoadNet, Way

    rn = RoadNet()
    for a, b, tags in ways:
        n0, n1 = len(rn.xy) + 1, len(rn.xy) + 2
        rn.xy[n0], rn.xy[n1] = a, b
        rn.ways.append(Way([n0, n1], {"lm:l": "nvdb_vag", "lm:net": "bil", **tags}, "s", 0, 1))
    return rn


def test_a_path_crossing_an_nvdb_road_gets_a_join_node():
    rn = nvdb(((0, 0), (100, 0), {}))
    path = line((50, -50), (50, 50))
    j = network.Junctions.of([("ovrig_vag", 2, path, True)], nvdb=rn, types=[1624])
    assert (50, 0) in list(j.apply("ovrig_vag", 2, path).coords)
    assert j.nvdb_points[0] == [(50.0, 0.0)]
    assert j.shared(network.key([(50, 0)]))[0] >= 0
    assert j.stats()["nvdb"]["crossings"] == 1


def test_no_join_under_or_over_an_nvdb_bridge():
    rn = nvdb(((0, 0), (100, 0), {"lm:bro": "överfart"}))
    path = line((50, -50), (50, 50))
    j = network.Junctions.of([("ovrig_vag", 2, path, True)], nvdb=rn, types=[1624])
    assert not j.nvdb_points and j.stats()["nvdb"]["grade_separated"] == 1


def test_a_loose_path_end_near_nvdb_gets_a_connector():
    rn = nvdb(((0, 0), (100, 0), {}))
    loose = line((30, 20), (30, 200))  # ends 20 m from the road
    joined = line((70, 10), (70, 200))
    other = line((60, 10), (80, 10))  # passes through the end of `joined`: not loose
    j = network.Junctions.of(
        [
            ("ovrig_vag", 1, loose, True),
            ("ovrig_vag", 2, joined, True),
            ("ovrig_vag", 3, other, True),
        ],
        nvdb=rn,
        types=[1624, 1624, 1624],
    )
    assert ((30.0, 20.0), (30.0, 0.0)) in j.connectors
    assert not [c for c in j.connectors if c[0] == (70.0, 10.0)]
    assert np.all(j.shared(network.key([(30, 20), (30, 0)])) >= 0)


def test_topografi_50_roads_that_nvdb_covers_are_not_routed():
    rn = nvdb(((0, 5), (100, 5), {}))
    covered = line((0, 0), (100, 0))  # 5 m from NVDB
    alone = line((0, 500), (100, 500))  # no NVDB road: stays as a fallback
    j = network.Junctions.of(
        [("vaglinje", 1, covered, True), ("vaglinje", 2, alone, True)],
        nvdb=rn,
        types=[1810, 1810],
    )
    assert j.excluded("vaglinje", 1) and not j.routes("vaglinje", 1, 1810)
    assert j.routes("vaglinje", 2, 1810)
    s = j.stats()["nvdb"]
    assert s["roads_replaced_km"] == 0.1 and s["roads_fallback_km"] == 0.1


def test_cycle_paths_along_the_nvdb_cycle_network_are_not_routed():
    rn = nvdb(((0, 5), (100, 5), {"lm:net": "cykel"}), ((0, 505), (100, 505), {}))
    doubled = line((0, 0), (100, 0))
    beside_a_car_road = line((0, 500), (100, 500))
    j = network.Junctions.of(
        [("ovrig_vag", 1, doubled, True), ("ovrig_vag", 2, beside_a_car_road, True)],
        nvdb=rn,
        types=[1623, 1623],
    )
    assert j.excluded("ovrig_vag", 1)
    assert not j.excluded("ovrig_vag", 2)


# ---------------------------------------------------------------- missed joins (#179)


def test_a_crossing_beside_a_vertex_of_the_path_joins_at_that_vertex():
    rn = nvdb(((0, 0), (100, 0), {}))
    # The path's vertex is 6 mm from where it crosses the road: no second node beside it.
    path = line((50, -50), (50.006, 0.004), (50, 50))
    j = network.Junctions.of([("ovrig_vag", 2, path, True)], nvdb=rn, types=[1624])
    assert j.nvdb_points[0] == [(50.006, 0.004)]
    assert j.apply("ovrig_vag", 2, path).equals(path)
    assert j.shared(network.key([(50.006, 0.004)]))[0] >= 0


def test_a_vertex_that_touches_nvdb_without_crossing_joins_it():
    rn = nvdb(((0, 0), (100, 0), {}))
    path = line((40, 50), (50, 0.02), (60, 50))  # comes within 2 cm and turns back
    j = network.Junctions.of([("ovrig_vag", 2, path, True)], nvdb=rn, types=[1624])
    assert j.nvdb_points[0] == [(50.0, 0.02)]
    assert j.stats()["nvdb"]["touches"] == 1


def test_paths_that_meet_just_short_of_nvdb_get_one_connector():
    rn = nvdb(((0, 0), (100, 0), {}))
    lines = [
        ("ovrig_vag", 1, line((20, 50), (30, 2)), True),  # meet 2 m from the road
        ("ovrig_vag", 2, line((40, 50), (30, 2)), True),
        ("ovrig_vag", 3, line((60, 50), (70, 5)), True),  # meet 5 m from it: too far
        ("ovrig_vag", 4, line((80, 50), (70, 5)), True),
    ]
    j = network.Junctions.of(lines, nvdb=rn, types=[1624] * 4)
    assert j.connectors == [((30.0, 2.0), (30.0, 0.0))]


def test_a_stretch_shared_with_nvdb_joins_at_both_ends():
    rn = nvdb(((0, 0), (100, 0), {}))
    path = line((20, 50), (30, 0), (40, 0), (50, 50))  # runs along the road for 10 m
    j = network.Junctions.of([("ovrig_vag", 2, path, True)], nvdb=rn, types=[1624])
    assert sorted(j.nvdb_points[0]) == [(30.0, 0.0), (40.0, 0.0)]


def test_two_joins_close_together_on_an_nvdb_way_both_stay():
    from allemanskartan.convert import _insert_nodes

    rn = nvdb(((0, 0), (100, 0), {}))
    rn.xy[3] = (50.0, 0.0)  # an inner vertex
    way = rn.ways[0]
    way.nodes = [1, 3, 2]
    ids = {(50.0, 0.0): 900, (50.005, 0.02): 901}
    nodes, added = _insert_nodes(
        rn, way, [10, 30, 20], list(ids), lambda p: ids[tuple(p[0])], joins=set()
    )
    assert nodes == [10, 900, 901, 20] and added == 1
