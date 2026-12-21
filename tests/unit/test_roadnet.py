"""NVDB road network: extract tables and routable ways (#112)."""

import heapq
import shutil
import sqlite3
from pathlib import Path

import numpy as np
import pytest
import shapely

from allemanskartan import nvdb_network, roadnet
from allemanskartan.nvdb_network import Link, Network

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


def test_turn_ban_at_the_end_given_by_the_directions():
    # Two links between the same two nodes (a loop): the directions pick the junction (#127).
    links = [
        link("f", "x", "y", (0, 0), (50, 20), (100, 0)),
        link("t", "x", "y", (0, 0), (50, -20), (100, 0)),
    ]
    ext = [("f", 0, 1, "net", "", "bilnät"), ("t", 0, 1, "net", "", "bilnät")]
    for fdir, tdir, at in [(1, 2, (100, 0)), (2, 1, (0, 0))]:
        r = roadnet.build(net(links, ext, [("f", 0.0, 1.0, "t", 0.0, 1.0, "", fdir, tdir)]))
        ((fw, via, tw, _),) = r.restrictions
        assert r.xy[via] == pytest.approx(at)


@pytest.mark.parametrize("dirs", [(1, 1), ()])
def test_from_way_is_the_piece_leading_into_the_junction(dirs):
    # The from sequence runs on past the junction (a divided road): the piece after the
    # junction only touches the ban range and must not be taken as the from way (#127).
    links = [
        link("f", "a", "v", (-50, 0), (0, 0), m0=0.0, m1=0.5),
        link("f", "v", "c", (0, 0), (50, 0), m0=0.5, m1=1.0),
        link("t", "v", "b", (0, 0), (0, 50)),
    ]
    ext = [
        ("f", 0, 1, "net", "", "bilnät"),
        ("f", 0, 1, "forbidden", "Mot", ""),
        ("t", 0, 1, "net", "", "bilnät"),
    ]
    r = roadnet.build(net(links, ext, [("f", 0.4, 0.5, "t", 0.0, 0.1, "", *dirs)]))
    ((fw, via, tw, tags),) = r.restrictions
    assert r.ways[fw].m1 == 0.5 and r.ways[fw].nodes[-1] == via
    assert tags["restriction"] == "no_left_turn"


def test_u_turn_ban_on_one_way_uses_the_directions():
    links = [link("s", "a", "b", (0, 0), (50, 0), (100, 0))]
    ext = [("s", 0, 1, "net", "", "bilnät")]
    r = roadnet.build(net(links, ext, [("s", 0.0, 1.0, "s", 0.0, 1.0, "", 1, 2)]))
    ((fw, via, tw, tags),) = r.restrictions
    assert fw == tw and r.xy[via] == pytest.approx((100, 0))
    assert tags["restriction"] == "no_u_turn"
    r = roadnet.build(net(links, ext, [("s", 0.0, 1.0, "s", 0.0, 1.0, "")]))  # no directions
    assert not r.restrictions


def test_turn_ban_whose_ways_do_not_meet_at_the_given_end_is_left_out():
    links = [link("f", "a", "v", (-50, 0), (0, 0)), link("t", "v", "b", (0, 0), (0, 50))]
    ext = [("f", 0, 1, "net", "", "bilnät"), ("t", 0, 1, "net", "", "bilnät")]
    r = roadnet.build(net(links, ext, [("f", 0.0, 1.0, "t", 0.0, 1.0, "", 2, 1)]))
    assert not r.restrictions and r.stats["turnbans_wrong_end"] == 1
    r = roadnet.build(net(links, ext, [("f", 0.0, 1.0, "t", 0.0, 1.0, "")]))  # before #127
    assert len(r.restrictions) == 1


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
    assert all(b[7] in (1, 2) and b[8] in (1, 2) for b in n.turnbans)  # directions kept
    lines = [r.line(w) for w in r.ways]
    assert all(g.length > 0 for g in lines)


def test_the_geometry_column_can_have_another_name(tmp_path):
    # Lastkajen named it geom on 2026-11-17 and SHAPE on 2026-12-18 (#224).
    county = tmp_path / "county.gpkg"
    shutil.copyfile(FIXTURE, county)
    layer = nvdb_network.LINK_LAYER
    with sqlite3.connect(county) as c:
        # Renaming a column checks the R-tree triggers, which need SpatiaLite functions.
        for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
            c.execute(f'DROP TRIGGER "{name}"')
        c.execute(f'ALTER TABLE "{layer}" RENAME COLUMN geom TO SHAPE')
        c.execute(
            "UPDATE gpkg_geometry_columns SET column_name = 'SHAPE' WHERE table_name = ?", (layer,)
        )
    rows = []
    for source in (FIXTURE, county):
        out = tmp_path / f"{len(rows)}.gpkg"
        nvdb_network.copy_network(source, out)
        with sqlite3.connect(out) as c:
            rows.append(c.execute("SELECT * FROM net_link ORDER BY seq, m0").fetchall())
    assert rows[0] and rows[0] == rows[1]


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

    from allemanskartan import convert
    from allemanskartan.region import Region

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


def _filegdb_from(net_db: Path, gdb: Path) -> None:
    """Write an extract's network as Dalarna's FileGDB delivers it: TNE_RefLinkPart,
    TNE_FT_* layers with numbered columns and coded values (#112)."""
    import sqlite3

    import numpy as np
    import pyogrio

    def code(table: dict) -> dict:
        return {v: k for k, v in table.items()}

    def write(layer, columns: dict, wkb=None):
        pyogrio.raw.write(
            gdb,
            geometry=wkb,
            field_data=list(columns.values()),
            fields=list(columns),
            layer=layer,
            driver="OpenFileGDB",
            geometry_type="MultiLineString" if wkb is not None else None,
            crs="EPSG:3006" if wkb is not None else None,
            append=gdb.exists(),
        )

    with sqlite3.connect(net_db) as c:
        links = c.execute("SELECT seq, m0, m1, n0, n1, wkb FROM net_link").fetchall()
        extents = c.execute("SELECT seq, m0, m1, kind, dir, value FROM net_extent").fetchall()
        bans = c.execute("SELECT * FROM net_turnban").fetchall()
    seq, m0, m1, n0, n1, wkb = zip(*links, strict=True)
    multi = shapely.multilinestrings([[g] for g in shapely.from_wkb(list(wkb))])
    write(
        "TNE_RefLinkPart",
        {
            "REFLINK_OID": np.array(seq, dtype=object),
            "FROM_MEASURE": np.array(m0),
            "TO_MEASURE": np.array(m1),
            "FROM_REFNODE_OID": np.array(n0, dtype=object),
            "TO_REFNODE_OID": np.array(n1, dtype=object),
            "TO_DATE": np.full(len(seq), 99991231, dtype=np.int32),
        },
        shapely.to_wkb(multi),
    )
    columns = {  # kind → value column, decoding
        "net": ("Vagtr_474", nvdb_network.GDB_NET),
        "speed": ("Hogst_225", nvdb_network.GDB_SPEED),
        "class": ("Klass_181", None),
        "name": ("Namn_130", None),
        "bridge": ("Konst_190", nvdb_network.GDB_BRIDGE),
    }
    by_layer: dict[str, list] = {}
    for row in extents:
        if row[3] != "lan":  # written with kommun: KommunLanReg holds both
            by_layer.setdefault(nvdb_network.GDB_KINDS[row[3]][0], []).append(row)
    for layer, rows in by_layer.items():
        kind = rows[0][3]
        cols = {
            "ROUTE_ID": np.array([r[0] for r in rows], dtype=object),
            "FROM_MEASURE": np.array([r[1] for r in rows]),
            "TO_MEASURE": np.array([r[2] for r in rows]),
            "TO_DATE": np.full(len(rows), 99991231, dtype=np.int32),
        }
        if kind == "kommun":
            lan = {r[:3]: r[5] for r in extents if r[3] == "lan"}
            cols["Kommu_140"] = np.array([r[5] for r in rows], dtype=object)
            cols["Kommu_141"] = np.array(["0160"] * len(rows), dtype=object)
            cols["Lansn_142"] = np.array([lan[r[:3]] for r in rows], dtype=object)
        elif kind in columns:
            name, table = columns[kind]
            values = [code(table)[r[5]] if table else r[5] for r in rows]
            if kind == "name":
                cols[name] = np.array(values, dtype=object)
            else:
                cols[name] = np.array([int(v) for v in values], dtype=np.int32)
            if kind == "speed":
                cols["Hogst_432_795"] = np.full(len(rows), np.nan)  # conditional limit, unset
        if kind in nvdb_network.GDB_DIRECTED:
            cols["DIRECTION"] = np.array(
                [code(nvdb_network.GDB_DIRECTION)[r[4]] for r in rows], dtype=np.int16
            )
        if kind == "forbidden":
            cols["Timme_430_804_801_779"] = np.full(len(rows), np.nan)
        write(layer, cols)
    if bans:
        f, f0, f1, t, t0, t1, ex, fd, td = zip(*bans, strict=True)
        write(
            nvdb_network.GDB_TURNBAN_LAYER,
            {
                "TO_DATE": np.full(len(f), 99991231, dtype=np.int32),
                "Galle_426": np.full(len(f), np.nan),
                "Galle_428": np.array(
                    [code(nvdb_network.GDB_EXCEPT).get(e, np.nan) for e in ex], dtype=float
                ),
                "TURN_ROUTE_ID_FROM": np.array(f, dtype=object),
                "TURN_FROM_FROM_MEASURE": np.array(f0),
                "TURN_FROM_TO_MEASURE": np.array(f1),
                "TURN_ROUTE_ID_TO": np.array(t, dtype=object),
                "TURN_TO_FROM_MEASURE": np.array(t0),
                "TURN_TO_TO_MEASURE": np.array(t1),
                "TURN_FROM_DIRECTION": np.array(fd, dtype=np.int16),
                "TURN_TO_DIRECTION": np.array(td, dtype=np.int16),
            },
        )


def test_filegdb_network_reads_like_the_geopackage(tmp_path):
    import shutil
    import sqlite3

    county = tmp_path / "county.gpkg"
    shutil.copy(FIXTURE, county)
    with sqlite3.connect(county) as c:  # the GeoPackage writes it out, the FileGDB codes it
        c.execute(
            'UPDATE "NVDB_DK_O_48_Hastighetsgrans" SET Hogsta_tillatna_hastighet = '
            "'gångfart' WHERE rowid IN (SELECT rowid FROM \"NVDB_DK_O_48_Hastighetsgrans\" "
            "LIMIT 5)"
        )
    from_gpkg = tmp_path / "gpkg.gpkg"
    nvdb_network.copy_network(county, from_gpkg)
    gdb = tmp_path / "county.gdb"
    _filegdb_from(from_gpkg, gdb)
    from_gdb = tmp_path / "gdb.gpkg"
    counts = nvdb_network.copy_network_filegdb(str(gdb), from_gdb)
    bbox = (670000, 6590000, 675000, 6595000)
    a = roadnet.build(nvdb_network.read([from_gpkg], bbox))
    b = roadnet.build(nvdb_network.read([from_gdb], bbox))
    assert counts.links > 500 and counts.turnbans == 1
    assert [w.tags for w in a.ways] == [w.tags for w in b.ways]
    assert a.restrictions[0][3] == b.restrictions[0][3]
    assert (
        nvdb_network.read([from_gdb], bbox).turnbans
        == nvdb_network.read([from_gpkg], bbox).turnbans
    )
    assert b.stats["km_bil"] == pytest.approx(a.stats["km_bil"], rel=1e-4)  # FileGDB grid


def test_rows_without_measures_are_left_out(tmp_path):
    import shutil
    import sqlite3

    county = tmp_path / "county.gpkg"
    shutil.copy(FIXTURE, county)
    with sqlite3.connect(county) as c:
        c.execute('UPDATE "NVDB_DK_O_76_ForbjudenSvang" SET FROM_FROM_MEASURE = NULL')
    counts = nvdb_network.copy_network(county, tmp_path / "net.gpkg")
    assert counts.turnbans == 0 and counts.incomplete == 1


def test_rows_ending_after_the_view_date_are_current(tmp_path):
    """A planned VALID_TO (road works) keeps the row until that date (#120: E4 at Häggvik)."""
    import shutil
    import sqlite3

    county = tmp_path / "county.gpkg"
    shutil.copy(FIXTURE, county)
    with sqlite3.connect(county) as c:
        total = c.execute('SELECT count(*) FROM "Net_VAG_Link"').fetchone()[0]
        for (trigger,) in c.execute(  # the R-tree triggers need SpatiaLite functions
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'Net_VAG_Link'"
        ).fetchall():
            c.execute(f'DROP TRIGGER "{trigger}"')
        c.execute('UPDATE "Net_VAG_Link" SET VALID_TO = 20261206 WHERE rowid % 2 = 0')
        planned = c.execute(
            'SELECT count(*) FROM "Net_VAG_Link" WHERE VALID_TO = 20261206'
        ).fetchone()[0]
    assert planned > 0

    def links(**kw):
        out = tmp_path / f"net-{len(kw)}-{kw.get('view')}.gpkg"
        return nvdb_network.copy_network(county, out, **kw).links

    assert links() == total
    assert links(view=20261117) == total
    assert links(view=20261206) == total - planned


def test_no_piece_shorter_than_two_metres():
    """An extent ending 0.1 m from another gives no zero-length way (#120: Värtan exit)."""
    n = net(
        [link("s", "a", "b", (0, 0), (100, 0))],
        [
            ("s", 0, 1, "net", "", "bilnät"),
            ("s", 0, 0.5, "class", "", "1"),
            ("s", 0.501, 1, "class", "", "4"),  # 0.1 m without a class
            ("s", 0, 0.999, "speed", "Med och mot", "50"),  # ends 0.1 m from the link end
        ],
    )
    r = roadnet.build(n)
    lengths = [r.line(w).length for w in r.ways]
    assert min(lengths) >= roadnet.MIN_PIECE_M
    assert sum(lengths) == pytest.approx(100)
    assert r.ways[0].nodes[0] != r.ways[-1].nodes[-1] and len(r.ways) == 2


def _one(extents):
    """The tags of a one-link network with the given extents (plus car network)."""
    n = net(
        [link("s", "a", "b", (0, 0), (100, 0))],
        [("s", 0, 1, "net", "", "bilnät"), *(("s", 0, 1, *e) for e in extents)],
    )
    (way,) = roadnet.build(n).ways
    return way.tags


@pytest.mark.parametrize(
    ("ban", "closed", "oneway"),
    [
        (("trafficban", "Med och mot", "fordon"), "fordon", None),
        (("trafficban", "Med och mot", "motordrivna fordon"), "motorfordon", None),
        (("trafficban", "Med", "fordon"), None, "-1"),  # all vehicles, one direction
        (("trafficban", "Mot", "fordon"), None, "yes"),
        (("trafficban", "Med", "motordrivna fordon"), None, None),  # would close cyclists too
    ],
)
def test_traffic_bans_close_ways_to_cars(ban, closed, oneway):
    """Stora vägen, Upplands Väsby: closed to all vehicles but buses (#140)."""
    tags = _one([ban])
    assert tags.get("lm:stangd") == closed
    assert tags.get("oneway") == oneway


@pytest.mark.parametrize(
    "extent",
    [
        ("pedestrian", "", ""),
        ("walkzone", "", ""),
        ("throughban", "Med och mot", "motordrivna fordon"),
        ("speed", "Med och mot", "gångfart"),
    ],
)
def test_walking_pace_ways_stay_open_at_the_lowest_speed(extent):
    """A car may cross a pedestrian street or drive to an address on it (#141)."""
    tags = _one([("speed", "Med och mot", "30"), extent] if extent[0] != "speed" else [extent])
    assert tags["maxspeed"] == "5"
    assert "lm:stangd" not in tags


def test_roundabouts_are_marked():
    assert _one([("roundabout", "", "")])["junction"] == "roundabout"
    assert "junction" not in _one([])


@pytest.mark.parametrize(
    ("extents", "name"),
    [
        ([("roadnumber", "", "E18")], "E18"),  # unnamed motorway: not "Väg"
        ([("roadnumber", "", "262"), ("name", "", "Norrtäljevägen")], "Norrtäljevägen"),
        (
            [("roadnumber", "", "E18"), ("name", "", "Roslagsvägen"), ("motorway", "", "")],
            "E18",  # one name through the interchanges of a motorway
        ),
        ([("roadnumber", "", "1113"), ("roadnumber", "", "E4")], "E4"),
    ],
)
def test_road_numbers_name_roads_without_a_street_name(extents, name):
    """#143: the device showed "Continue to Väg" on unnamed roads."""
    assert _one(extents)["name"] == name


def test_extract_reads_bans_roundabouts_and_road_numbers(tmp_path):
    import shutil
    import sqlite3

    county = tmp_path / "county.gpkg"
    shutil.copy(FIXTURE, county)
    with sqlite3.connect(county) as c:
        seq = c.execute('SELECT LINKSEQUENCE_OID FROM "Net_VAG_Link" LIMIT 1').fetchone()[0]
        base = "ELEMENT_ID TEXT, START_MEASURE REAL, END_MEASURE REAL, VALID_TO INTEGER"
        layers = {
            "NVDB_DK_O_12_ForbudTrafik": (
                f"{base}, DIRECTION TEXT, Galler_fordon1 TEXT, Galler_genomfart TEXT, "
                "Tidsintervall__Dagslag1 TEXT",
                [
                    (seq, 0, 0.2, None, "Med och mot", "fordon", "falskt", None),
                    (seq, 0.2, 0.4, None, "Med och mot", "motordrivna fordon", "sant", None),
                    (seq, 0.4, 0.6, None, "Med och mot", "tung lastbil", "falskt", None),
                    (seq, 0.6, 0.8, None, "Med och mot", "fordon", "falskt", "vardagar"),
                ],
            ),
            "NVDB_DK_O_11_Cirkulationsplats": (
                f"{base}, DIRECTION TEXT",
                [(seq, 0, 1, None, "Med")],
            ),
            "NVDB_DK_O_111_Vagnummer": (
                f"{base}, Huvudnummer INTEGER, Europavag TEXT, Vard TEXT, Lankroll TEXT",
                [
                    (seq, 0, 1, None, 18, "Ja", "Ja", "Syskon Fram"),
                    (seq, 0, 1, None, 262, "Nej", "Nej", "Normal"),
                    (seq, 0, 1, None, 4, "Ja", "Ja", "Gren"),  # a ramp: not named E4
                ],
            ),
        }
        for name, (cols, rows) in layers.items():
            c.execute(f'CREATE TABLE "{name}" ({cols})')
            c.executemany(f'INSERT INTO "{name}" VALUES ({",".join("?" * len(rows[0]))})', rows)
            c.execute(
                "INSERT INTO gpkg_contents (table_name, data_type, identifier) "
                "VALUES (?, 'attributes', ?)",
                (name, name),
            )
    out = tmp_path / "net.gpkg"
    nvdb_network.copy_network(county, out)
    with sqlite3.connect(out) as c:
        got = sorted(
            c.execute(
                "SELECT kind, m0, value FROM net_extent WHERE seq = ? AND kind IN "
                "('trafficban', 'throughban', 'roundabout', 'roadnumber', 'ramp')",
                (seq,),
            )
        )
    assert got == [
        ("ramp", 0.0, ""),  # the E4 ramp: a ramp, not named E4
        ("roadnumber", 0.0, "E18"),  # not the non-host number 262
        ("roundabout", 0.0, ""),
        ("throughban", 0.2, "motordrivna fordon"),
        ("trafficban", 0.0, "fordon"),  # not trucks, not the time-limited ban
    ]


def test_ramps_are_marked():
    """#143: a ramp has its own type, so the device does not say "Keep left on E18"."""
    assert _one([("ramp", "", "")])["lm:ramp"] == "yes"
    assert "lm:ramp" not in _one([("ramp", "", ""), ("roundabout", "", "")])


def _gate(kind="låst grind eller bom", m=0.4, net_type="bilnät"):
    """A 100 m link with one NVDB road barrier at measure m."""
    return net(
        [link("s", "a", "b", (0, 0), (100, 0))],
        [("s", 0, 1, "net", "", net_type), ("s", m, m, "barrier", "", kind)],
    )


@pytest.mark.parametrize("kind", ["låst grind eller bom", "spårviddshinder", "stenhinder"])
def test_a_barrier_closes_a_short_piece_to_cars(kind):
    """#201: a locked gate on Hagbyvägen, Täby, was routed through by car."""
    r = roadnet.build(_gate(kind))
    before, gate, after = r.ways
    assert gate.tags["lm:stangd"] == "motorfordon"  # walking and cycling pass
    assert gate.tags["lm:hinder"] == kind
    assert r.line(gate).length == pytest.approx(2 * roadnet.MIN_PIECE_M)
    assert r.line(gate).interpolate(0.5, normalized=True).x == pytest.approx(40)
    assert "lm:stangd" not in before.tags and "lm:stangd" not in after.tags
    assert before.nodes[-1] == gate.nodes[0] and gate.nodes[-1] == after.nodes[0]
    assert r.stats["barrier_pieces"] == 1


@pytest.mark.parametrize("kind", ["eftergivlig grind", "övrigt"])
def test_barriers_that_do_not_stop_cars_leave_the_road_open(kind):
    (way,) = roadnet.build(_gate(kind)).ways
    assert "lm:stangd" not in way.tags and "lm:hinder" not in way.tags


@pytest.mark.parametrize("kind", ["låst grind eller bom", "stenhinder"])
def test_a_barrier_off_the_car_network_changes_nothing(kind):
    (way,) = roadnet.build(_gate(kind, net_type="cykelnät")).ways
    assert "lm:stangd" not in way.tags


@pytest.mark.parametrize("m", [0.0, 0.01, 0.99, 1.0])
def test_a_barrier_at_a_link_end_closes_the_end_piece(m):
    r = roadnet.build(_gate(m=m))
    closed = [w for w in r.ways if "lm:hinder" in w.tags]
    assert len(closed) == 1 and len(r.ways) == 2
    assert r.line(closed[0]).length >= roadnet.MIN_PIECE_M
    assert r.line(closed[0]).distance(shapely.Point(100 * m, 0)) < 1e-6


def test_a_barrier_keeps_a_ban_on_all_vehicles():
    n = _gate()
    n.extents["s"].append((0, 1, "trafficban", "Med och mot", "fordon"))
    assert {w.tags["lm:stangd"] for w in roadnet.build(n).ways} == {"fordon"}


def _barrier_layer(county: Path, rows: list) -> None:
    import sqlite3

    with sqlite3.connect(county) as c:
        c.execute(
            f'CREATE TABLE "{nvdb_network.BARRIER_LAYER}" (ELEMENT_ID TEXT, VALID_FROM INTEGER, '
            "VALID_TO INTEGER, MEASURE REAL, Hindertyp TEXT, Passerbar_bredd REAL)"
        )
        c.executemany(
            f'INSERT INTO "{nvdb_network.BARRIER_LAYER}" VALUES (?, 20200401, ?, ?, ?, NULL)', rows
        )
        c.execute(
            "INSERT INTO gpkg_contents (table_name, data_type, identifier) "
            "VALUES (?, 'attributes', ?)",
            (nvdb_network.BARRIER_LAYER, nvdb_network.BARRIER_LAYER),
        )


def test_extract_reads_road_barriers(tmp_path):
    import shutil
    import sqlite3

    county = tmp_path / "county.gpkg"
    shutil.copy(FIXTURE, county)
    with sqlite3.connect(county) as c:
        seq = c.execute('SELECT LINKSEQUENCE_OID FROM "Net_VAG_Link" LIMIT 1').fetchone()[0]
    _barrier_layer(
        county,
        [
            (seq, None, 0.403, "låst grind eller bom"),
            (seq, None, 0.5, "eftergivlig grind"),
            (seq, 20200101, 0.6, "pollare"),  # ended before the view date
            (seq, None, None, "pollare"),  # no measure
        ],
    )
    out = tmp_path / "net.gpkg"
    counts = nvdb_network.copy_network(county, out, view=20261117)
    with sqlite3.connect(out) as c:
        got = sorted(
            c.execute(
                "SELECT m0, m1, dir, value FROM net_extent WHERE seq = ? AND kind = 'barrier'",
                (seq,),
            )
        )
    assert got == [(0.403, 0.403, "", "låst grind eller bom"), (0.5, 0.5, "", "eftergivlig grind")]
    assert counts.incomplete == 1


def test_filegdb_barriers_are_decoded(tmp_path):
    import numpy as np
    import pyogrio

    gdb = tmp_path / "county.gdb"
    nvdb_network.copy_network(FIXTURE, tmp_path / "gpkg.gpkg")
    _filegdb_from(tmp_path / "gpkg.gpkg", gdb)
    pyogrio.raw.write(
        gdb,
        geometry=None,
        field_data=[
            np.full(5, "16565:569", dtype=object),
            np.array([0.403, 0.5, 0.6, 0.7, 0.8]),
            np.full(5, 99991231, dtype=np.int32),
            np.array([4, 2, 6, 7, 999], dtype=np.int32),  # unknown codes stay excluded
            np.full(5, np.nan),
        ],
        fields=["ROUTE_ID", "MEASURE", "TO_DATE", "Hinde_72", "Passe_73"],
        layer=nvdb_network.GDB_BARRIER_LAYER,
        driver="OpenFileGDB",
        append=True,
    )
    out = tmp_path / "gdb.gpkg"
    nvdb_network.copy_network_filegdb(str(gdb), out)
    import sqlite3

    with sqlite3.connect(out) as c:
        got = sorted(c.execute("SELECT seq, m0, value FROM net_extent WHERE kind = 'barrier'"))
    assert got == [
        ("16565:569", 0.403, "låst grind eller bom"),
        ("16565:569", 0.5, "eftergivlig grind"),
        ("16565:569", 0.6, "spårviddshinder"),
        ("16565:569", 0.7, "stenhinder"),
    ]


def test_car_graph_routes_round_a_locked_gate(tmp_path):
    """#201 end to end: extract rows → convert → car graph. A short road with a locked gate
    and a longer way round between the same two junctions: no arc crosses the gate, both
    junctions stay in the graph and the car takes the way round in both directions."""
    import osmium

    from allemanskartan import car_graph, convert
    from allemanskartan.region import Region

    x, y = 670000.0, 6590000.0

    def row(seq, n0, n1, *xy):
        line = shapely.LineString([(x + a, y + b) for a, b in xy])
        return nvdb_network._link_row(seq, 0.0, 1.0, n0, n1, line)

    links = [
        row("short", "a", "b", (0, 0), (250, 0)),
        row("round1", "a", "c", (0, 0), (0, 100), (150, 120)),
        row("round2", "c", "b", (150, 120), (250, 0)),
    ]
    extents = [(s, 0.0, 1.0, "net", "", "bilnät") for s in ("short", "round1", "round2")]
    extents.append(("short", 0.2, 0.2, "barrier", "", "låst grind eller bom"))
    extract = tmp_path / "net.gpkg"
    nvdb_network._write(extract, links, extents, [], nvdb_network.Counts())
    stage = tmp_path / "stage"
    stage.mkdir()
    with osmium.SimpleWriter(str(stage / car_graph.NODE_FILE)):
        pass  # no Topografi 50 join nodes
    region = Region("test", (x - 100, y - 100, x + 400, y + 300), None)
    convert.convert_roadnet(region, stage, [extract])
    ways = car_graph.read([stage])
    g = car_graph.build(ways)
    assert ways.closed == 1  # the gate piece; the road on either side stays
    lon, lat = g.lon / 1e6, g.lat / 1e6
    a = int(np.argmin(lon + lat))  # south-west: (0, 0)
    b = int(np.argmin(-lon + lat))  # south-east: (250, 0)

    def fastest(s, t):
        best = {s: 0}
        todo = [(0, s)]
        while todo:
            d, u = heapq.heappop(todo)
            if u == t:
                return d
            for e in range(g.first[u], g.first[u + 1]):
                v, nd = int(g.head[e]), d + int(g.time[e])
                if nd < best.get(v, 1 << 60):
                    best[v] = nd
                    heapq.heappush(todo, (nd, v))
        return None

    gate = shapely.Point(x + 50, y)  # 20 % along the short road
    near_gate = [
        i
        for i in range(len(lon))
        if convert_point(lon[i], lat[i]).distance(gate) < roadnet.MIN_PIECE_M + 0.5
    ]
    # The open roads end on either side of the gate, with no arc between their ends.
    assert len(near_gate) == 2
    u, v = near_gate
    heads = {int(g.head[e]) for n in (u, v) for e in range(g.first[n], g.first[n + 1])}
    assert not {u, v} & heads
    # Straight through would be 250 m; the way round is about 450 m, both ways.
    assert fastest(a, b) == fastest(b, a) > (250 / (50 / 3.6 * 0.6)) * 10


def convert_point(lon, lat):
    from pyproj import Transformer

    t = Transformer.from_crs(4326, 3006, always_xy=True)
    return shapely.Point(*t.transform(lon, lat))


# Posted limits per direction (#200).


def test_posted_limits_per_direction_apart_from_the_routing_speed():
    n = net(
        [link("s", "a", "b", (0, 0), (100, 0))],
        [
            ("s", 0, 1, "net", "", "bilnät"),
            ("s", 0, 0.5, "speed", "Med och mot", "50"),
            ("s", 0.5, 1, "speed", "Med", "70"),
            ("s", 0.5, 1, "speed", "Mot", "60"),
            ("s", 0.5, 1, "speedcond", "Mot", "30"),
            ("s", 0, 1, "throughban", "Med och mot", "motordrivna fordon"),
        ],
    )
    r = roadnet.build(n)
    got = [
        {k: v for k, v in w.tags.items() if k.startswith("lm:hastighet") or k == "maxspeed"}
        for w in r.ways
    ]
    assert got == [
        {"maxspeed": "5", "lm:hastighet_fram": "50", "lm:hastighet_bak": "50"},
        {
            "maxspeed": "5",
            "lm:hastighet_fram": "70",
            "lm:hastighet_bak": "60",
            "lm:hastighet_bak_villkor": "yes",
        },
    ]


def test_posted_limits_that_disagree_or_are_missing():
    n = net(
        [link("s", "a", "b", (0, 0), (100, 0))],
        [
            ("s", 0, 1, "net", "", "bilnät"),
            ("s", 0, 1, "speed", "Med", "50"),
            ("s", 0, 1, "speed", "Med och mot", "70"),  # overlaps the 50 along the way
        ],
    )
    (w,) = roadnet.build(n).ways
    assert w.tags["lm:hastighet_fram"] == "konflikt"
    assert w.tags["lm:hastighet_bak"] == "70"
    (w,) = roadnet.build(
        net([link("s", "a", "b", (0, 0), (100, 0))], [("s", 0, 1, "net", "", "bilnät")])
    ).ways
    assert not any(k.startswith("lm:hastighet") for k in w.tags)


def test_extract_reads_deviating_speed_limits(tmp_path):
    import shutil
    import sqlite3

    county = tmp_path / "county.gpkg"
    shutil.copy(FIXTURE, county)
    layer = nvdb_network.KINDS["speedcond"][0]
    column = nvdb_network.KINDS["speedcond"][1]
    with sqlite3.connect(county) as c:
        c.execute(f'ALTER TABLE "{layer}" ADD COLUMN "{column}" TEXT')
        seq, m0, m1, d, v = c.execute(
            f"SELECT ELEMENT_ID, START_MEASURE, END_MEASURE, DIRECTION, Hogsta_tillatna_hastighet "
            f'FROM "{layer}" WHERE VALID_TO IS NULL OR VALID_TO > 20261117 LIMIT 1'
        ).fetchone()
        c.execute(f'UPDATE "{layer}" SET "{column}" = ? WHERE ELEMENT_ID = ?', ("30", seq))
    out = tmp_path / "net.gpkg"
    nvdb_network.copy_network(county, out, view=20261117)
    with sqlite3.connect(out) as c:
        kinds = {
            k: (vv, dd)
            for k, dd, vv in c.execute(
                "SELECT kind, dir, value FROM net_extent WHERE seq = ? AND m0 = ? AND m1 = ? "
                "AND kind IN ('speed', 'speedcond')",
                (seq, m0, m1),
            )
        }
    assert kinds == {"speed": (v, d), "speedcond": ("30", d)}


def test_filegdb_deviating_limit_is_the_conditional_column():
    layer, prefix, codes = nvdb_network.GDB_KINDS["speedcond"]
    fields = ["OBJECTID", "Hogst_225", "Hogst_432_795", "DIRECTION"]
    assert layer == nvdb_network.GDB_KINDS["speed"][0]
    assert nvdb_network._field(fields, prefix) == "Hogst_432_795"
    assert nvdb_network._field(fields, nvdb_network.GDB_KINDS["speed"][1]) == "Hogst_225"
    assert codes[30] == "30" and "speedcond" in nvdb_network.GDB_DIRECTED
