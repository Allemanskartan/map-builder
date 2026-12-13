"""Reproducible miniature v1 interchange fixture. Run as a module to export it."""

import sys
from pathlib import Path

import osmium
import pytest

from allemanskartan import car_graph as cg
from allemanskartan import foot_graph as fg
from allemanskartan.foot_check import Network, shapes

# IDs are source IDs. Separate IDs 2 and 8 coincide on different levels.
POINTS = {
    1: (18, 59),
    2: (18.01, 59),
    3: (18.02, 59),
    4: (18.03, 59),
    5: (18.04, 59),
    6: (18.01, 59.01),
    7: (18.01, 58.99),
    8: (18.01, 59),
    9: (18.01, 59.02),
    10: (18.005, 59.001),
    11: (18.05, 59),
    12: (18.06, 59),
}
ROAD = {"lm:l": "nvdb_vag", "lm:net": "bil"}


def fixture(folder, block=2, exception="bus"):
    folder.mkdir(parents=True)
    with osmium.SimpleWriter(str(folder / cg.NODE_FILE)) as w:
        for i, p in POINTS.items():
            w.add_node(osmium.osm.mutable.Node(id=i, location=p))
        for wid, refs, code in [
            (1, [3, 4], 1846),
            (2, [4, 5], 1848),
            (3, [7, 8, 6], 1624),
            (4, [6, 9], 1847),
            (5, [1, 10, 2], 1628),
        ]:
            w.add_way(
                osmium.osm.mutable.Way(
                    id=wid, nodes=refs, tags={"lm:l": "ovrig_vag", "lm:t": str(code)}
                )
            )
    with osmium.SimpleWriter(str(folder / cg.WAY_FILE)) as w:
        for wid, refs, tags in [
            (11, [1, 2], {"oneway": "yes", "surface": "gravel", "lm:farja": "yes"}),
            (12, [2, 3], {"lm:stangd": "motorfordon"}),
            (13, [5, 11], {"lm:stangd": "fordon"}),
            (14, [11, 12], {"lm:net": "gang"}),
            (15, [2, 6], {"lm:motorvag": "motortrafikled", "lm:ramp": "yes"}),
            (16, [3, 5], {"lm:route": "no"}),
        ]:
            w.add_way(osmium.osm.mutable.Way(id=wid, nodes=refs, tags=ROAD | tags))
        w.add_relation(
            osmium.osm.mutable.Relation(
                id=100,
                members=[("w", 11, "from"), ("n", 2, "via"), ("w", 12, "to")],
                tags={"type": "restriction", "restriction": "no_straight_on", "except": exception},
            )
        )
    out = folder / "foot-graph"
    fg.build(folder, out, {"sources": {"region": "synthetic"}}, block)
    return out


def ids(g):
    return {i: g.snap(y, x, 1) for i, (x, y) in POINTS.items() if i not in (8, 10)}


def test_routes_and_blocks(tmp_path):
    out = fixture(tmp_path / "split")
    g = Network(out)
    whole = Network(fixture(tmp_path / "whole", 100))
    n = ids(g)
    assert len(g.blocks) == 5 and len(g.head) == 16
    assert g.bans == {(2, 5)}
    for a, b in [(1, 3), (3, 1), (1, 4), (5, 12), (7, 9), (2, 6), (4, 5)]:
        for mode in [1, 2]:
            assert g.route(n[a], n[b], mode) == whole.route(n[a], n[b], mode)
    for a, b in [(3, 4), (5, 11), (11, 12), (6, 9)]:
        assert g.route(n[a], n[b], 1)
        assert not g.route(n[a], n[b], 2)
    for a, b in [(4, 5), (2, 6), (3, 5)]:
        for mode in [1, 2]:
            assert not g.route(n[a], n[b], mode)
    direct = g.route(n[1], n[3], 1)
    bike = g.route(n[1], n[3], 2)
    assert direct[1] == [2, 5] and bike[1] == [1, 5]
    assert bike[0] > direct[0]
    assert list(g.kind[bike[1]]) == [25, 9]
    assert list(g.flags[direct[1]]) == [55, 3]
    assert list(g.kind[g.route(n[2], n[1], 2)[1]]) == [25]
    assert g.route(n[7], n[6], 2)
    assert not g.route(n[9], n[6], 2)
    exempt = Network(fixture(tmp_path / "except", exception="bus;bicycle"))
    assert not exempt.bans and exempt.route(n[1], n[3], 2) == direct
    decoded = [
        d for r in g.blocks for d in shapes((out / r["shape"]["file"]).read_bytes(), r["edge"])
    ]
    assert decoded[g.edge[bike[1][0]]] == [1000, 5000]
    (out / g.blocks[0]["graph"]["file"]).write_bytes(b"bad")
    with pytest.raises(ValueError):
        Network(out)


@pytest.mark.parametrize(
    "tags",
    [
        {"lm:motorvag": "motorvag"},
        {"lm:l": "vaglinje", "lm:t": "1802"},
        {"lm:l": "ovrig_vag", "lm:t": "1848"},
        {"lm:route": "no"},
    ],
)
def test_exclusions(tags):
    assert fg.classify(ROAD | tags) is None


if __name__ == "__main__":
    print(fixture(Path(sys.argv[1])))
