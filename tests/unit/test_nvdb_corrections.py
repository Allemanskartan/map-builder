"""Known NVDB errors dropped when the road network is read (#199)."""

import shapely

from allemanskartan import nvdb_corrections, nvdb_network, roadnet
from allemanskartan.nvdb_corrections import CORRECTIONS, Correction

BAN = Correction(
    id="test-ban",
    seq="s",
    m0=0.25,
    m1=1.0,
    kind="throughban",
    dir="Med och mot",
    value="motordrivna fordon",
    issue=0,
    source="test",
    why="test",
)


def test_a_correction_drops_only_the_wrong_row():
    extents = {
        "s": [
            (0.0, 1.0, "net", "", "bilnät"),
            (0.25, 1.0, "speed", "Med och mot", "30"),
            (0.25, 1.0, "throughban", "Med och mot", "motordrivna fordon"),
        ]
    }
    assert nvdb_corrections.apply(extents, (BAN,)) == [BAN]
    assert [r[2] for r in extents["s"]] == ["net", "speed"]


def test_a_changed_row_is_left_alone():
    """Once NVDB is fixed – or the row changes at all – the correction stops matching."""
    rows = [
        (0.25, 1.0, "throughban", "Med och mot", "fordon"),  # other vehicles
        (0.3, 1.0, "throughban", "Med och mot", "motordrivna fordon"),  # other measures
        (0.25, 1.0, "throughban", "Med", "motordrivna fordon"),  # one direction
        (0.25, 1.0, "trafficban", "Med och mot", "motordrivna fordon"),  # not through traffic
    ]
    extents = {
        "s": list(rows),
        "t": [(0.25, 1.0, "throughban", "Med och mot", "motordrivna fordon")],
    }
    assert nvdb_corrections.apply(extents, (BAN,)) == []
    assert extents["s"] == rows
    assert len(extents["t"]) == 1  # another sequence


def test_measures_match_within_the_tolerance():
    extents = {"s": [(0.25 + 1e-9, 1.0, "throughban", "Med och mot", "motordrivna fordon")]}
    assert nvdb_corrections.apply(extents, (BAN,)) == [BAN]
    assert extents["s"] == []


def test_every_correction_cites_its_issue_and_source():
    assert len({c.id for c in CORRECTIONS if c.id}) == len(CORRECTIONS)
    for c in CORRECTIONS:
        assert c.issue > 0
        assert c.source and c.why
        assert 0.0 <= c.m0 < c.m1 <= 1.0


def test_sandavagen_is_not_walking_pace_for_cars(tmp_path):
    """#199: the NVDB row bans all motor vehicles from through traffic on Sandavägen, the
    regulation (RDT 0114 2013:00023) only heavy trucks. Read from an extract, the stretch
    keeps its posted speed instead of walking pace."""
    sanda = next(c for c in CORRECTIONS if c.issue == 199)
    line = shapely.LineString([(660000.0, 6600000.0), (661000.0, 6600000.0)])
    links = [nvdb_network._link_row(sanda.seq, 0.0, 1.0, "a", "b", line)]
    extents = [
        (sanda.seq, 0.0, 1.0, "net", "", "bilnät"),
        (sanda.seq, 0.0, 1.0, "speed", "Med och mot", "30"),
        (sanda.seq, sanda.m0, sanda.m1, sanda.kind, sanda.dir, sanda.value),
    ]
    extract = tmp_path / "net.gpkg"
    nvdb_network._write(extract, links, extents, [], nvdb_network.Counts())
    net = nvdb_network.read([extract], (659000, 6599000, 662000, 6601000))
    assert net.corrected == [sanda]
    assert net.at(sanda.seq, 0.9, "throughban") == []
    r = roadnet.build(net)
    assert {w.tags.get("maxspeed") for w in r.ways} == {"30"}
    assert r.stats["nvdb_corrections"] == 1


def test_correction_report_counts_and_scope():
    report = {}
    row = (BAN.m0, BAN.m1, BAN.kind, BAN.dir, BAN.value)
    for extents, status, count in [
        ({}, "sequence_absent", 0),
        ({"s": []}, "unmatched", 0),
        ({"s": [(*row[:-1], "fordon")]}, "unmatched", 0),
        ({"s": [row, (BAN.m0 + 1e-9, *row[1:])]}, "matched", 2),
    ]:
        nvdb_corrections.apply(extents, (BAN,), report=report)
        assert report == {BAN.id: {"issue": BAN.issue, "status": status, "rows": count}}
