"""NVDB road network: extract tables and routable ways (#112)."""

from pathlib import Path

import pytest
import shapely

from lm_garmin import nvdb_network, roadnet
from lm_garmin.nvdb_network import Link, Network

FIXTURE = Path(__file__).parents[1] / "data" / "nvdb" / "tatort_659_67_00.nvdb.gpkg"


def net(links, extents, turnbans=()):
    ext = {}
    for seq, m0, m1, kind, d, v in extents:
        ext.setdefault(seq, []).append((m0, m1, kind, d, v))
    return Network(links, ext, list(turnbans))


def link(seq, n0, n1, *xy, m0=0.0, m1=1.0):
    return Link(seq, m0, m1, n0, n1, shapely.LineString(xy))


def test_link_split_where_an_attribute_changes():
    n = net(
        [link("s", "a", "b", (0, 0), (100, 0))],
        [
            ("s", 0, 1, "net", "", "bilnät"),
            ("s", 0, 0.4, "speed", "Med och mot", "50"),
            ("s", 0.4, 1, "speed", "Med", "70"),
            ("s", 0.4, 1, "speed", "Mot", "60"),
            ("s", 0.4, 1, "forbidden", "Med", ""),
        ],
    )
    r = roadnet.build(n)
    assert [w.tags.get("maxspeed") for w in r.ways] == ["50", "60"]
    assert [w.tags.get("oneway") for w in r.ways] == [None, "-1"]  # Med = banned along
    assert r.xy[r.ways[0].nodes[-1]] == pytest.approx((40, 0))
    assert r.ways[0].nodes[-1] == r.ways[1].nodes[0]


def test_links_share_nodes_only_at_nvdb_nodes():
    under = [link("u", "u0", "x1", (0, -50), (0, 0)), link("u", "x1", "u1", (0, 0), (0, 50))]
    over = link("o", "o0", "o1", (-50, 0), (50, 0))  # crosses at (0, 0) without a node
    r = roadnet.build(
        net([*under, over], [("u", 0, 1, "net", "", "bilnät"), ("o", 0, 1, "net", "", "bilnät")])
    )
    first, second, bridge = r.ways
    assert first.nodes[-1] == second.nodes[0]
    assert not set(bridge.nodes) & set(first.nodes + second.nodes)


def test_pieces_outside_the_network_are_dropped():
    r = roadnet.build(
        net([link("s", "a", "b", (0, 0), (100, 0))], [("s", 0, 0.5, "net", "", "cykelnät")])
    )
    assert len(r.ways) == 1 and r.ways[0].tags["lm:net"] == "cykel"
    assert r.stats["no_net_pieces"] == 1


@pytest.mark.parametrize(
    ("to_end", "kind"),
    [((0, 50), "no_left_turn"), ((0, -50), "no_right_turn"), ((50, 0), "no_straight_on")],
)
def test_turn_ban_type_follows_the_angle(to_end, kind):
    links = [link("f", "a", "v", (-50, 0), (0, 0)), link("t", "v", "b", (0, 0), to_end)]
    n = net(
        links,
        [("f", 0, 1, "net", "", "bilnät"), ("t", 0, 1, "net", "", "bilnät")],
        [("f", 0.9, 1.0, "t", 0.0, 0.1, "buss")],
    )
    r = roadnet.build(n)
    ((fw, via, tw, tags),) = r.restrictions
    assert tags == {"type": "restriction", "restriction": kind, "except": "bus"}
    assert r.ways[fw].nodes[-1] == via == r.ways[tw].nodes[0]


def test_fixture_extract_and_build(tmp_path):
    out = tmp_path / "net.gpkg"
    counts = nvdb_network.copy_network(FIXTURE, out)
    assert counts.links > 500 and counts.turnbans == 1
    assert nvdb_network.has_network(out)
    nvdb_network.copy_network(FIXTURE, out)  # a county read twice keeps each row once
    n = nvdb_network.read([out], (670000, 6590000, 675000, 6595000))
    assert len(n.links) == counts.links
    r = roadnet.build(n)
    assert r.stats["km_bil"] > 10 and r.stats["km_oneway"] > 0
    assert r.stats["turnbans_written"] == 1
    lines = [r.line(w) for w in r.ways]
    assert all(g.length > 0 for g in lines)


def test_pieces_with_the_same_tags_are_joined():
    # KommunLanReg rows are cut where other attributes change; same tags give one way.
    r = roadnet.build(
        net(
            [link("s", "a", "b", (0, 0), (100, 0))],
            [
                ("s", 0, 1, "net", "", "bilnät"),
                ("s", 0, 0.3, "kommun", "", "Täby"),
                ("s", 0.3, 1, "kommun", "", "Täby"),
                ("s", 0, 1, "lan", "", "Stockholms län"),
            ],
        )
    )
    (way,) = r.ways
    assert way.tags["lm:kommun"] == "Täby" and way.tags["lm:lan"] == "Stockholms län"
    assert len(way.nodes) == 2


def test_fixture_network_has_names_and_places(tmp_path):
    out = tmp_path / "net.gpkg"
    nvdb_network.copy_network(FIXTURE, out)
    r = roadnet.build(nvdb_network.read([out], (670000, 6590000, 675000, 6595000)))
    car = [w for w in r.ways if w.tags["lm:net"] == "bil"]
    assert sum("name" in w.tags for w in car) > len(car) / 2
    assert {w.tags.get("lm:kommun") for w in car} == {"Danderyd", "Täby"}  # on the border


def test_convert_writes_the_road_network(tmp_path):
    import osmium

    from lm_garmin import convert
    from lm_garmin.region import Region

    net_file = tmp_path / "net.gpkg"
    nvdb_network.copy_network(FIXTURE, net_file)
    region = Region("test", (670000, 6590000, 675000, 6595000), None)
    stats = convert.convert_roadnet(region, tmp_path, [net_file])
    assert stats.road_network["turnbans_written"] == 1 and stats.road_network["km_bil"] > 10
    base = convert.id_base(convert.NVDB_THEME)
    kinds = {"n": 0, "w": 0, "r": 0}
    for obj in osmium.FileProcessor(str(tmp_path / "nvdb_vagnat.osm.pbf")):
        kinds[obj.type_str()] += 1
        assert base <= obj.id < base + convert.ID_STRIDE
        if obj.type_str() == "r":
            assert [m.role for m in obj.members] == ["from", "via", "to"]
    assert kinds == {"n": stats.nodes, "w": stats.ways, "r": 1}
