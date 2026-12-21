"""NVDB road network for routing (issue #112): extract tables and read them back.

NVDB's routing network is a set of links (`Net_VAG_Link`) between nodes, grouped in link
sequences. Attributes – net type, forbidden direction, speed limit, functional road class,
street name, bridges, municipality … – are stored per link sequence
(`ELEMENT_ID` = `LINKSEQUENCE_OID`) as extents along it, with measures 0–1. `nvdb extract`
keeps that model, without the attribute geometries, in three plain SQLite tables next to the
name layers of the extract:

- `net_link` – one row per current link: sequence, measure range, start and end node and
  its 2D geometry (WKB) with a bounding box for bbox queries;
- `net_extent` – (sequence, measure range, kind, direction, value) for every attribute
  `KINDS` lists; time-limited one-way bans are left out. Road barriers (`Vaghinder`, #201)
  are point events: kind `barrier`, m0 = m1 = their measure, the barrier type as value;
- `net_turnban` – forbidden turns from one sequence range to another, for all vehicles and
  all the time (bans for some vehicles only or at some times are left out), with the
  vehicles the ban does not apply to.

Counties overlap at their borders; the tables keep each row once. GeoPackage county files
and the FileGDB form (Dalarna, `copy_network_filegdb`) are read; the FileGDB has the same
model in other words – `TNE_RefLinkPart` for the links (`REFLINK_OID` = link sequence =
`ROUTE_ID` of the attribute layers), `TNE_FT_*` attribute layers with numbered columns
(`Vagtr_474`) and coded values, decoded here to the GeoPackage words.

`read` drops the extents that `nvdb_corrections` lists as known errors in NVDB (#199).
"""

from __future__ import annotations

import math
import sqlite3
import warnings
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pyogrio
import shapely

from . import nvdb_corrections

LINK_LAYER = "Net_VAG_Link"

# kind → (layer, value column or None for presence, direction column or None)
KINDS: dict[str, tuple[str, str | None, str | None]] = {
    "net": ("NVDB_DK_O_88_Vagtrafiknat", "Nattyp", None),
    "forbidden": ("NVDB_DK_O_77_ForbjudenFardriktning", None, "DIRECTION"),
    "speed": ("NVDB_DK_O_48_Hastighetsgrans", "Hogsta_tillatna_hastighet", "DIRECTION"),
    # A deviating limit at certain times or for certain vehicles on the same row (#200).
    "speedcond": (
        "NVDB_DK_O_48_Hastighetsgrans",
        "Avvikande_hastighet__Hogsta_tillatna_hastighet1",
        "DIRECTION",
    ),
    "class": ("NVDB_DK_O_38_FunkVagklass", "Klass", None),
    "motorway": ("NVDB_DK_O_19_Motorvag", None, None),
    "motortrafikled": ("NVDB_DK_O_18_Motortrafikled", None, None),
    "name": ("NVDB_DK_O_20_Gatunamn", "Namn", None),
    "ferry": ("NVDB_DK_O_23_Farjeled", None, None),
    "bridge": ("NVDB_DK_O_25_Bro_och_tunnel", "Konstruktion", None),
    "kommun": ("AGGREGAT_O_5_KommunLanReg", "Kommunnamn", None),
    "lan": ("AGGREGAT_O_5_KommunLanReg", "Lansnamn", None),
    # Car guidance (#140–#143)
    "trafficban": ("NVDB_DK_O_12_ForbudTrafik", "Galler_fordon1", "DIRECTION"),
    "pedestrian": ("NVDB_DK_O_13_Gagata", None, None),
    "walkzone": ("NVDB_DK_O_33_Gangfartsomrade", None, None),
    "roundabout": ("NVDB_DK_O_11_Cirkulationsplats", None, None),
    "roadnumber": ("NVDB_DK_O_111_Vagnummer", "Huvudnummer", None),
}
# Traffic bans kept (#140): on all vehicles or all motor vehicles. Bans on heavy trucks and
# other vehicle groups do not concern cars. A ban on through traffic only is its own kind.
BAN_VEHICLES = frozenset({"fordon", "motordrivna fordon"})
THROUGH_COLUMN = "Galler_genomfart"
ROADNUMBER_COLUMNS = ("Europavag", "Vard", "Lankroll")
TURNBAN_LAYER = "NVDB_DK_O_76_ForbjudenSvang"
TIMED_PREFIX = "Tidsintervall__"
# Road barriers (#201): point events on a link sequence (ELEMENT_ID, MEASURE, Hindertyp).
BARRIER_LAYER = "NVDB_DK_O_37_Vaghinder"
BARRIER_COLUMN = "Hindertyp"
EXCEPT_COLUMNS = tuple(f"Galler_inte_fordon_trafikant{i}" for i in (1, 2, 3))

SCHEMA = """
CREATE TABLE IF NOT EXISTS net_link (
  seq TEXT, m0 REAL, m1 REAL, n0 TEXT, n1 TEXT,
  minx REAL, miny REAL, maxx REAL, maxy REAL, wkb BLOB,
  PRIMARY KEY (seq, m0, m1));
CREATE INDEX IF NOT EXISTS net_link_box ON net_link (minx, maxx, miny, maxy);
-- The key is the table (no rowid): one copy of each row, found by sequence.
CREATE TABLE IF NOT EXISTS net_extent (
  seq TEXT, m0 REAL, m1 REAL, kind TEXT, dir TEXT, value TEXT,
  PRIMARY KEY (seq, m0, m1, kind, dir, value)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS net_turnban (
  from_seq TEXT, from_m0 REAL, from_m1 REAL, to_seq TEXT, to_m0 REAL, to_m1 REAL,
  except_ TEXT, from_dir INTEGER, to_dir INTEGER,
  UNIQUE (from_seq, from_m0, from_m1, to_seq, to_m0, to_m1));
"""
TABLES = ("net_link", "net_extent", "net_turnban")


def has_network(path: Path) -> bool:
    with sqlite3.connect(path) as c:
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return set(TABLES) <= names


def _gpkg_wkb(blob: bytes) -> bytes:
    """The WKB inside a GeoPackage geometry blob (header + envelope)."""
    envelope = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(blob[3] >> 1) & 7]
    return blob[8 + envelope :]


def _timed_row(d: dict) -> bool:
    """True if a row has a time interval (day, date or clock time) – a time-limited rule."""
    return any(v not in (None, "", 0) for k, v in d.items() if k.startswith(TIMED_PREFIX))


def _measures(a, b) -> tuple[float, float] | None:
    """The measure range in increasing order; None if a measure is missing."""
    if not (_set(a) and _set(b)):
        return None
    a, b = float(a), float(b)
    return (a, b) if a <= b else (b, a)


def _current(v, view: int | None) -> bool:
    """Valid on the delivery's view date (Betraktelsedatum, YYYYMMDD).

    A Lastkajen delivery holds the rows valid on that date; VALID_TO/TO_DATE is when a row
    ends, often a planned date for road works. Rows ending after the view date are current
    (#120: E4 at Häggvik ended 2026-12-06 and was left out). Without a view date every row
    of the delivery is kept.
    """
    return v is None or view is None or int(v) > view


@dataclass
class Counts:
    links: int = 0
    extents: int = 0
    turnbans: int = 0
    turnbans_skipped: int = 0  # time-limited or for some vehicles only
    incomplete: int = 0  # extents and turn bans without measures, left out


def copy_network(src: Path, out: Path, view: int | None = None) -> Counts:
    """Copy the network of one GeoPackage county file into `out` (tables created if needed).

    `view` is the delivery's Betraktelsedatum as YYYYMMDD, if known.
    """
    counts = Counts()
    with sqlite3.connect(src) as c:
        tables = {r[0] for r in c.execute("SELECT table_name FROM gpkg_contents")}
        if LINK_LAYER not in tables:
            return counts  # no routing network in this file (e.g. a names-only fixture)
        # The delivery chooses the name: geom on 2026-11-17, SHAPE on 2026-12-18 (#224).
        (geom,) = c.execute(
            "SELECT column_name FROM gpkg_geometry_columns WHERE table_name = ?", (LINK_LAYER,)
        ).fetchone()
        links = c.execute(
            f"SELECT LINKSEQUENCE_OID, START_MEASURE, END_MEASURE, START_NODE_OID, "
            f'END_NODE_OID, VALID_TO, "{geom}" FROM "{LINK_LAYER}"'
        ).fetchall()
    rows = []
    for seq, ms, me, n0, n1, valid_to, blob in links:
        if not _current(valid_to, view) or blob is None:
            continue
        row = _link_row(seq, ms, me, n0, n1, shapely.from_wkb(_gpkg_wkb(blob)))
        if row:
            rows.append(row)
    extents = []
    bans = []
    with sqlite3.connect(src) as c:
        for kind, (layer, value_col, dir_col) in KINDS.items():
            if layer not in tables:
                continue
            fields = [r[1] for r in c.execute(f'PRAGMA table_info("{layer}")')]
            cols = ["ELEMENT_ID", "START_MEASURE", "END_MEASURE", "VALID_TO"]
            cols += [x for x in (value_col, dir_col) if x]
            if kind in ("forbidden", "trafficban"):
                cols += [f for f in fields if f.startswith(TIMED_PREFIX)]
            if kind == "trafficban":
                cols += [THROUGH_COLUMN]
            if kind == "roadnumber":
                cols += list(ROADNUMBER_COLUMNS)
            if not set(cols) <= set(fields):
                continue  # not a full NVDB layer (e.g. the names-only fixture)
            for r in c.execute(f'SELECT {", ".join(f'"{k}"' for k in cols)} FROM "{layer}"'):
                d = dict(zip(cols, r, strict=True))
                timed = kind in ("forbidden", "trafficban") and _timed_row(d)
                if not _current(d["VALID_TO"], view) or timed:
                    continue
                value = d[value_col] if value_col else ""
                if value is None:
                    continue
                if kind == "trafficban":
                    kind_ = _ban_kind(value, d[THROUGH_COLUMN])
                    if kind_ is None:
                        continue
                elif kind == "roadnumber":
                    kind_, value = _road_number_extent(value, *(d[k] for k in ROADNUMBER_COLUMNS))
                    if kind_ is None:
                        continue
                else:
                    kind_ = kind
                span = _measures(d["START_MEASURE"], d["END_MEASURE"])
                if span is None:
                    counts.incomplete += 1
                    continue
                m0, m1 = span
                direction = (d[dir_col] if dir_col else "") or ""
                extents.append((d["ELEMENT_ID"], m0, m1, kind_, direction, str(value).strip()))
        if BARRIER_LAYER in tables:
            fields = [r[1] for r in c.execute(f'PRAGMA table_info("{BARRIER_LAYER}")')]
            cols = ["ELEMENT_ID", "MEASURE", "VALID_TO", BARRIER_COLUMN]
            if set(cols) <= set(fields):
                q = f'SELECT {", ".join(f'"{k}"' for k in cols)} FROM "{BARRIER_LAYER}"'
                for seq, m, valid_to, kind_of in c.execute(q):
                    if not _current(valid_to, view) or not _set(kind_of):
                        continue
                    if not _set(m):
                        counts.incomplete += 1
                        continue
                    extents.append(_barrier(seq, m, kind_of))
        if TURNBAN_LAYER in tables:
            fields = [r[1] for r in c.execute(f'PRAGMA table_info("{TURNBAN_LAYER}")')]
            for r in c.execute(f'SELECT * FROM "{TURNBAN_LAYER}"'):
                d = dict(zip(fields, r, strict=True))
                if not _current(d.get("VALID_TO"), view):
                    continue
                if _timed_row(d) or d.get("Galler_fordon1"):
                    counts.turnbans_skipped += 1
                    continue
                fm = _measures(d["FROM_FROM_MEASURE"], d["FROM_TO_MEASURE"])
                tm = _measures(d["TO_FROM_MEASURE"], d["TO_TO_MEASURE"])
                if fm is None or tm is None:
                    counts.incomplete += 1
                    continue
                (f0, f1), (t0, t1) = fm, tm
                ex = ";".join(sorted({str(d[k]) for k in EXCEPT_COLUMNS if d.get(k)}))
                dirs = (_direction(d.get("FROM_DIRECTION")), _direction(d.get("TO_DIRECTION")))
                bans.append(
                    (
                        d["FROM_LINKSEQUENCE_OID"],
                        f0,
                        f1,
                        d["TO_LINKSEQUENCE_OID"],
                        t0,
                        t1,
                        ex,
                        *dirs,
                    )
                )
    return _write(out, rows, extents, bans, counts)


def _barrier(seq, m, kind_of) -> tuple:
    """The `net_extent` row of a road barrier (#201): a point, the type as value."""
    return (seq, float(m), float(m), "barrier", "", _text(kind_of))


def _ban_kind(vehicles, through) -> str | None:
    """The extent kind of a traffic ban (#140): `trafficban`, `throughban` or None to skip."""
    if str(vehicles).strip() not in BAN_VEHICLES:
        return None
    return (
        "throughban"
        if str(through).strip().lower() in ("sant", "true", "1", "ja")
        else "trafficban"
    )


def _road_number_extent(main, european, host, role) -> tuple[str | None, str]:
    """(kind, value) of a road-number row: `ramp` for a ramp, `roadnumber` with the number,
    or (None, "") to skip (#143)."""
    if str(role).strip() == "Gren":
        return "ramp", ""
    number = _road_number(main, european, host, role)
    return ("roadnumber", number) if number else (None, "")


def _road_number(main, european, host, role) -> str | None:
    """The signed road number (#143), e.g. E18 or 262, of the host number of a road.

    Ramps (link role `Gren`) carry the number of their road too. Named like it, every exit
    and entry on E18 split "E18" from "E18", and the device said "Keep left on E18" at each
    of them; a ramp keeps its street name or none.
    """
    if not _set(main) or not _yes(host) or str(role).strip() == "Gren":
        return None
    number = _text(main)
    return f"E{number}" if _yes(european) else number


def _yes(v) -> bool:
    """NVDB yes values: Ja/sant in GeoPackage, 1 or True in FileGDB."""
    return _set(v) and str(v).strip().lower() in ("ja", "sant", "true", "1", "1.0")


def _direction(v) -> int | None:
    """Direction of travel on a turn-ban link: 1 along the sequence, 2 against (#127)."""
    return int(v) if _set(v) and int(v) in (1, 2) else None


def _write(out: Path, rows: list, extents: list, bans: list, counts: Counts) -> Counts:
    with sqlite3.connect(out) as c:
        c.executescript(SCHEMA)
        have = {r[1] for r in c.execute("PRAGMA table_info(net_turnban)")}
        for col in ("from_dir", "to_dir"):  # an extract made before #127
            if col not in have:
                c.execute(f"ALTER TABLE net_turnban ADD COLUMN {col} INTEGER")
        c.executemany("INSERT OR IGNORE INTO net_link VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        c.executemany("INSERT OR IGNORE INTO net_extent VALUES (?,?,?,?,?,?)", extents)
        c.executemany("INSERT OR IGNORE INTO net_turnban VALUES (?,?,?,?,?,?,?,?,?)", bans)
    counts.links, counts.extents, counts.turnbans = len(rows), len(extents), len(bans)
    return counts


def _link_row(seq, ms, me, n0, n1, g) -> tuple | None:
    """A `net_link` row in sequence direction, or None for an unusable geometry."""
    if g is None:
        return None
    g = shapely.force_2d(g)
    if g.geom_type == "MultiLineString":
        g = shapely.line_merge(g)
    if g.is_empty or g.geom_type != "LineString":
        return None
    if float(ms) > float(me):
        g, ms, me, n0, n1 = g.reverse(), me, ms, n1, n0
    x0, y0, x1, y1 = g.bounds
    return (seq, float(ms), float(me), n0, n1, x0, y0, x1, y1, shapely.to_wkb(g))


# ---------------------------------------------------------------- FileGDB (Dalarna)

GDB_LINK_LAYER = "TNE_RefLinkPart"
GDB_LINK_COLUMNS = (
    "REFLINK_OID",
    "FROM_MEASURE",
    "TO_MEASURE",
    "FROM_REFNODE_OID",
    "TO_REFNODE_OID",
    "TO_DATE",
)
# Coded values (FileGDB field domains tne_d_415_1, tne_d_direction, tne_d_27_1, tne_d_194_1,
# tne_d_240_1).
GDB_NET = {1: "bilnät", 2: "cykelnät", 3: "färjenät", 4: "gångnät"}
GDB_DIRECTION = {1: "Med", 2: "Mot", 3: "Med och mot"}
# tne_d_27_1: km/h, with "gångfart" (walking pace) and "varierande" (variable) as codes.
GDB_SPEED = {
    5: "gångfart",
    **{v: str(v) for v in range(20, 130, 10)},
    1000: "varierande",
}
GDB_BRIDGE = {1: "överfart", 2: "underfart", 3: "tunnel", 4: "överfart och underfart"}
GDB_EXCEPT = {
    20: "buss",
    30: "cykel",
    50: "fordon i linjetrafik",
    120: "moped",
    140: "moped klass II",
    220: "taxi",
    272: "transporter",
}
# kind → (layer, value column prefix or None for presence, decoding or None); the value column
# is the shortest name with the prefix (Hogst_225, not the conditional Hogst_432_795).
GDB_KINDS: dict[str, tuple[str, str | None, dict | None]] = {
    "net": ("TNE_FT_Vagtrafiknat_1", "Vagtr_", GDB_NET),
    "forbidden": ("TNE_FT_ForbjudenFardriktning_1", None, None),
    "speed": ("TNE_FT_Hastighetsgrans_1", "Hogst_", GDB_SPEED),
    "speedcond": ("TNE_FT_Hastighetsgrans_1", "Hogst_432", GDB_SPEED),  # #200
    "class": ("TNE_FT_FunkVagklass_1", "Klass_", None),
    "motorway": ("TNE_FT_Motorvag_1", None, None),
    "motortrafikled": ("TNE_FT_Motortrafikled_1", None, None),
    "name": ("TNE_FT_Gatunamn_1", "Namn_", None),
    "ferry": ("TNE_FT_Farjeled_1", None, None),
    "bridge": ("TNE_FT_Bro_och_tunnel_1", "Konst_", GDB_BRIDGE),
    "kommun": ("TNE_FT_KOMMUNLANREG_5_100106", "Kommu_", None),  # Kommu_140 name, _141 code
    "lan": ("TNE_FT_KOMMUNLANREG_5_100106", "Lansn_", None),
    # Car guidance (#140–#143)
    "trafficban": ("TNE_FT_ForbudTrafik_1", "Galle_447", None),  # decoded by GDB_VEHICLE
    "pedestrian": ("TNE_FT_Gagata_1", None, None),
    "walkzone": ("TNE_FT_Gangfartsomrade_1", None, None),
    "roundabout": ("TNE_FT_Cirkulationsplats_1", None, None),
    "roadnumber": ("TNE_FT_Vagnummer_1", "Huvud_", None),
}
GDB_DIRECTED = frozenset({"forbidden", "speed", "speedcond", "trafficban"})
# tne_d_407_1 (Gäller fordon), the codes that matter for cars; tne_d_25_1 (Gäller genomfart)
# 10 = sant; tne_d_linkrole 4 = Gren (ramp). Europaväg and ISHOST are -1 for yes.
GDB_VEHICLE = {
    10: "bil",
    20: "buss",
    30: "cykel",
    40: "fordon",
    90: "lastbil",
    170: "motordrivna fordon",
    280: "tung lastbil",
}
GDB_THROUGH = "Galle_453"
GDB_ROADNUMBER = ("Europ_16", "ISHOST", "ROLE")
GDB_ROLE = {1: "Normal", 2: "Syskon fram", 3: "Syskon bak", 4: "Gren"}
GDB_TURNBAN_LAYER = "TNE_FT_ForbjudenSvang_1"
# Hinde_<n> uses tne_d_414_1. Codes 6 and 7 are absent from the domain
# list but verified against GeoPackage events at identical link measures
# (Värmland, November/December 2026, see docs/data-refresh.md).
GDB_BARRIER_LAYER = "TNE_FT_Vaghinder_1"
GDB_BARRIER = {
    1: "pollare",
    2: "eftergivlig grind",
    3: "ej öppningsbar grind eller cykelfålla",
    4: "låst grind eller bom",
    5: "betonghinder",
    6: "spårviddshinder",
    7: "stenhinder",
    99: "övrigt",
}
# Time rules: start/end date, day type, start/end day, hour, minute.
GDB_TIMED = ("Start_", "Slutd_", "Dagsl_", "Timme_", "Minut_")


def _field(fields, prefix: str) -> str | None:
    found = sorted((f for f in fields if f.startswith(prefix)), key=lambda f: (len(f), f))
    return found[0] if found else None


def _set(v) -> bool:
    """False for missing values as pyogrio returns them (None, NaN, NaT, '')."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return False
    if isinstance(v, np.datetime64):
        return not np.isnat(v)
    return not (isinstance(v, float | np.floating) and math.isnan(v))


def _text(v) -> str:
    if isinstance(v, float | np.floating) and float(v).is_integer():
        return str(int(v))
    return str(v).strip()


def _gdb_read(src: str, layer: str, columns: list[str], geometry: bool = False):
    """Columns of a FileGDB layer as a dict of arrays (and the geometries)."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", "Measured", UserWarning)
        meta, _, wkb, data = pyogrio.raw.read(
            src, layer=layer, columns=columns, read_geometry=geometry, force_2d=geometry
        )
    return dict(zip(list(meta["fields"]), data, strict=True)), wkb


def copy_network_filegdb(src: str, out: Path, view: int | None = None) -> Counts:
    """Copy the network of one FileGDB county delivery (a path or /vsizip/ path) into `out`."""
    counts = Counts()
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", "Measured", UserWarning)
        layers = set(pyogrio.list_layers(src)[:, 0])
        if GDB_LINK_LAYER not in layers:
            return counts
        fields = {
            name: list(pyogrio.read_info(src, layer=name)["fields"])
            for name in {lyr for lyr, *_ in GDB_KINDS.values()}
            | {GDB_TURNBAN_LAYER, GDB_BARRIER_LAYER}
            if name in layers
        }
    cols, wkb = _gdb_read(src, GDB_LINK_LAYER, list(GDB_LINK_COLUMNS), geometry=True)
    rows = []
    geoms = shapely.from_wkb(wkb)
    for i, g in enumerate(geoms):
        if not _current(cols["TO_DATE"][i], view):
            continue
        row = _link_row(
            cols["REFLINK_OID"][i],
            cols["FROM_MEASURE"][i],
            cols["TO_MEASURE"][i],
            cols["FROM_REFNODE_OID"][i],
            cols["TO_REFNODE_OID"][i],
            g,
        )
        if row:
            rows.append(row)
    extents = []
    for kind, (layer, prefix, codes) in GDB_KINDS.items():
        have = fields.get(layer)
        if not have:
            continue
        value_col = _field(have, prefix) if prefix else None
        if prefix and not value_col:
            continue
        need = ["ROUTE_ID", "FROM_MEASURE", "TO_MEASURE", "TO_DATE"]
        need += [value_col] if value_col else []
        need += ["DIRECTION"] if kind in GDB_DIRECTED else []
        need += [GDB_THROUGH] if kind == "trafficban" else []
        need += list(GDB_ROADNUMBER) if kind == "roadnumber" else []
        timed = [f for f in have if f.startswith(GDB_TIMED)] if kind == "forbidden" else []
        if kind == "trafficban":  # the ban's own time rule, not those of its exceptions
            timed = [f for f in have if f.startswith(GDB_TIMED) and "_449_" in f]
        if not set(need) <= set(have):
            continue
        d, _ = _gdb_read(src, layer, need + timed)
        for i in range(len(d["ROUTE_ID"])):
            if not _current(d["TO_DATE"][i], view) or any(_set(d[t][i]) for t in timed):
                continue
            value = d[value_col][i] if value_col else ""
            if value_col and not _set(value):
                continue
            if codes is not None:
                value = codes.get(int(value))
                if value is None:
                    continue
            kind_ = kind
            if kind == "trafficban":
                through = d[GDB_THROUGH][i]
                value = GDB_VEHICLE.get(int(value), "")
                kind_ = _ban_kind(value, "sant" if _set(through) and int(through) == 10 else "")
                if kind_ is None:
                    continue
            elif kind == "roadnumber":
                european, host, role = (d[k][i] for k in GDB_ROADNUMBER)
                kind_, value = _road_number_extent(
                    value,
                    _set(european) and int(european) != 0,
                    _set(host) and int(host) != 0,
                    GDB_ROLE.get(int(role), "") if _set(role) else "",
                )
                if kind_ is None:
                    continue
            direction = GDB_DIRECTION.get(int(d["DIRECTION"][i]), "") if "DIRECTION" in d else ""
            span = _measures(d["FROM_MEASURE"][i], d["TO_MEASURE"][i])
            if span is None:
                counts.incomplete += 1
                continue
            m0, m1 = span
            extents.append((d["ROUTE_ID"][i], m0, m1, kind_, direction, _text(value)))
    have = fields.get(GDB_BARRIER_LAYER)
    value_col = _field(have or [], "Hinde_")
    need = ["ROUTE_ID", "MEASURE", "TO_DATE"]
    if value_col and set(need) <= set(have):
        d, _ = _gdb_read(src, GDB_BARRIER_LAYER, [*need, value_col])
        for i in range(len(d["ROUTE_ID"])):
            code = d[value_col][i]
            kind_of = GDB_BARRIER.get(int(code)) if _set(code) else None
            if not _current(d["TO_DATE"][i], view) or kind_of is None:
                continue
            if not _set(d["MEASURE"][i]):
                counts.incomplete += 1
                continue
            extents.append(_barrier(d["ROUTE_ID"][i], d["MEASURE"][i], kind_of))
    bans = []
    have = fields.get(GDB_TURNBAN_LAYER)
    if have:
        # Galle_<n>: the lower number is "Gäller fordon", the higher "Gäller inte fordon".
        galler = sorted((f for f in have if f.startswith("Galle_")), key=lambda f: (len(f), f))
        timed = [f for f in have if f.startswith(GDB_TIMED)]
        turn = [
            "TO_DATE",
            "TURN_ROUTE_ID_FROM",
            "TURN_FROM_FROM_MEASURE",
            "TURN_FROM_TO_MEASURE",
            "TURN_ROUTE_ID_TO",
            "TURN_TO_FROM_MEASURE",
            "TURN_TO_TO_MEASURE",
        ]
        if len(galler) == 2 and set(turn) <= set(have):
            applies, not_for = galler
            dir_cols = [c for c in ("TURN_FROM_DIRECTION", "TURN_TO_DIRECTION") if c in have]
            d, _ = _gdb_read(src, GDB_TURNBAN_LAYER, turn + galler + timed + dir_cols)
            for i in range(len(d["TO_DATE"])):
                if not _current(d["TO_DATE"][i], view):
                    continue
                if _set(d[applies][i]) or any(_set(d[t][i]) for t in timed):
                    counts.turnbans_skipped += 1
                    continue
                fm = _measures(d["TURN_FROM_FROM_MEASURE"][i], d["TURN_FROM_TO_MEASURE"][i])
                tm = _measures(d["TURN_TO_FROM_MEASURE"][i], d["TURN_TO_TO_MEASURE"][i])
                if fm is None or tm is None:
                    counts.incomplete += 1
                    continue
                (f0, f1), (t0, t1) = fm, tm
                ex = d[not_for][i]
                ex = GDB_EXCEPT.get(int(ex), "") if _set(ex) else ""
                seqs = (d["TURN_ROUTE_ID_FROM"][i], d["TURN_ROUTE_ID_TO"][i])
                dirs = [_direction(d[c][i]) if c in d else None for c in dir_cols] or [None, None]
                bans.append((seqs[0], f0, f1, seqs[1], t0, t1, ex, *dirs))
    return _write(out, rows, extents, bans, counts)


# ---------------------------------------------------------------- reading


@dataclass(slots=True)
class Link:
    seq: str
    m0: float
    m1: float
    n0: str
    n1: str
    line: shapely.LineString


@dataclass
class Network:
    links: list[Link]
    extents: dict[str, list[tuple[float, float, str, str, str]]]  # seq → (m0, m1, kind, dir, v)
    # (from_seq, from_m0, from_m1, to_seq, to_m0, to_m1, except, from_dir, to_dir); the
    # directions are 1 (along), 2 (against) or None for an extract made before #127.
    turnbans: list[tuple[str, float, float, str, float, float, str, int | None, int | None]]
    # The known NVDB errors (`nvdb_corrections`) that were dropped from `extents` (#199).
    corrected: list[nvdb_corrections.Correction] = field(default_factory=list)

    correction_report: dict = field(default_factory=dict)

    def at(self, seq: str, m: float, kind: str) -> list[tuple[str, str]]:
        """(direction, value) of every `kind` extent covering measure m of a sequence."""
        return [
            (d, v)
            for m0, m1, k, d, v in self.extents.get(seq, ())
            if k == kind and m0 - 1e-9 <= m <= m1 + 1e-9
        ]


def read(paths: Iterable[Path], bbox) -> Network:
    """The network inside `bbox` (EPSG:3006) from one or more extracts.

    All of Sweden has 3.4 million links and 15 million extents, so the rows are read one at a
    time and their repeated values – sequences, kinds, directions, values, the measures 0 and
    1 – are kept once (#211).
    """
    x0, y0, x1, y1 = bbox
    links: dict[tuple, Link] = {}
    extents: dict[str, list] = {}
    bans: set = set()
    shared: dict = {}
    one = shared.setdefault
    for path in paths:
        with sqlite3.connect(path) as c:
            have = {r[1] for r in c.execute("PRAGMA table_info(net_turnban)")}
            dirs = "from_dir, to_dir" if "from_dir" in have else "NULL, NULL"  # before #127
            ban_cols = f"from_seq, from_m0, from_m1, to_seq, to_m0, to_m1, except_, {dirs}"
            found: set[str] = set()
            for seq, m0, m1, n0, n1, wkb in c.execute(
                "SELECT seq, m0, m1, n0, n1, wkb FROM net_link "
                "WHERE maxx >= ? AND minx <= ? AND maxy >= ? AND miny <= ?",
                (x0, x1, y0, y1),
            ):
                seq, m0, m1 = one(seq, seq), one(m0, m0), one(m1, m1)
                found.add(seq)
                if (seq, m0, m1) not in links:
                    line = shapely.from_wkb(wkb)
                    links[seq, m0, m1] = Link(seq, m0, m1, one(n0, n0), one(n1, n1), line)
            # A sequence with no remaining attributes still occurred in this selection.
            for rule in nvdb_corrections.CORRECTIONS:
                if rule.seq in found:
                    extents.setdefault(rule.seq, [])
            seqs = sorted(found)
            del found
            for i in range(0, len(seqs), 500):
                chunk = seqs[i : i + 500]
                marks = ",".join("?" * len(chunk))
                for seq, *row in c.execute(
                    f"SELECT seq, m0, m1, kind, dir, value FROM net_extent WHERE seq IN ({marks})",
                    chunk,
                ):
                    extents.setdefault(one(seq, seq), []).append(tuple(one(v, v) for v in row))
                for row in c.execute(
                    f"SELECT {ban_cols} FROM net_turnban WHERE from_seq IN ({marks})", chunk
                ):
                    bans.add(row)
    del shared
    for rows in extents.values():  # in place: one sequence's rows at a time
        rows[:] = sorted(set(rows))
    report = {}
    corrected = nvdb_corrections.apply(extents, report=report)
    return Network(
        sorted(links.values(), key=lambda link: (link.seq, link.m0)),
        extents,
        sorted(bans, key=lambda b: tuple(-1 if v is None else v for v in b)),
        corrected,
        report,
    )


def as_array(links: list[Link]) -> np.ndarray:
    return np.array([link.line for link in links], dtype=object)
