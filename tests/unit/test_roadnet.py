"""NVDB road network: extract tables and routable ways (#112)."""

from pathlib import Path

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
