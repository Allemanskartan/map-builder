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
  `KINDS` lists; time-limited one-way bans are left out;
- `net_turnban` – forbidden turns from one sequence range to another, for all vehicles and
  all the time (bans for some vehicles only or at some times are left out), with the
  vehicles the ban does not apply to.

Counties overlap at their borders; the tables keep each row once. Only GeoPackage county
files are supported: the FileGDB form (Dalarna) uses another network schema (#112).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import shapely

LINK_LAYER = "Net_VAG_Link"
CURRENT = 99991231

# kind → (layer, value column or None for presence, direction column or None)
KINDS: dict[str, tuple[str, str | None, str | None]] = {
    "net": ("NVDB_DK_O_88_Vagtrafiknat", "Nattyp", None),
    "forbidden": ("NVDB_DK_O_77_ForbjudenFardriktning", None, "DIRECTION"),
    "speed": ("NVDB_DK_O_48_Hastighetsgrans", "Hogsta_tillatna_hastighet", "DIRECTION"),
    "class": ("NVDB_DK_O_38_FunkVagklass", "Klass", None),
    "motorway": ("NVDB_DK_O_19_Motorvag", None, None),
    "motortrafikled": ("NVDB_DK_O_18_Motortrafikled", None, None),
    "name": ("NVDB_DK_O_20_Gatunamn", "Namn", None),
    "ferry": ("NVDB_DK_O_23_Farjeled", None, None),
    "bridge": ("NVDB_DK_O_25_Bro_och_tunnel", "Konstruktion", None),
    "kommun": ("AGGREGAT_O_5_KommunLanReg", "Kommunnamn", None),
    "lan": ("AGGREGAT_O_5_KommunLanReg", "Lansnamn", None),
}
TURNBAN_LAYER = "NVDB_DK_O_76_ForbjudenSvang"
TIMED_PREFIX = "Tidsintervall__"
EXCEPT_COLUMNS = tuple(f"Galler_inte_fordon_trafikant{i}" for i in (1, 2, 3))

SCHEMA = """
CREATE TABLE IF NOT EXISTS net_link (
  seq TEXT, m0 REAL, m1 REAL, n0 TEXT, n1 TEXT,
  minx REAL, miny REAL, maxx REAL, maxy REAL, wkb BLOB,
  PRIMARY KEY (seq, m0, m1));
CREATE INDEX IF NOT EXISTS net_link_box ON net_link (minx, maxx, miny, maxy);
CREATE TABLE IF NOT EXISTS net_extent (
  seq TEXT, m0 REAL, m1 REAL, kind TEXT, dir TEXT, value TEXT,
  UNIQUE (seq, m0, m1, kind, dir, value));
CREATE INDEX IF NOT EXISTS net_extent_seq ON net_extent (seq);
CREATE TABLE IF NOT EXISTS net_turnban (
  from_seq TEXT, from_m0 REAL, from_m1 REAL, to_seq TEXT, to_m0 REAL, to_m1 REAL,
  except_ TEXT,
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


def _measures(a, b) -> tuple[float, float]:
    a, b = float(a), float(b)
    return (a, b) if a <= b else (b, a)


def _current(v) -> bool:
    return v is None or int(v) >= CURRENT


@dataclass
class Counts:
    links: int = 0
    extents: int = 0
    turnbans: int = 0
    turnbans_skipped: int = 0


def copy_network(src: Path, out: Path) -> Counts:
    """Copy the network of one GeoPackage county file into `out` (tables created if needed)."""
    counts = Counts()
    with sqlite3.connect(src) as c:
        tables = {r[0] for r in c.execute("SELECT table_name FROM gpkg_contents")}
        if LINK_LAYER not in tables:
            return counts  # no routing network in this file (e.g. a names-only fixture)
        links = c.execute(
            f"SELECT LINKSEQUENCE_OID, START_MEASURE, END_MEASURE, START_NODE_OID, "
            f'END_NODE_OID, VALID_TO, geom FROM "{LINK_LAYER}"'
        ).fetchall()
    rows = []
    for seq, ms, me, n0, n1, valid_to, blob in links:
        if not _current(valid_to) or blob is None:
            continue
        g = shapely.force_2d(shapely.from_wkb(_gpkg_wkb(blob)))
        if g.geom_type == "MultiLineString":
            g = shapely.line_merge(g)
        if g.is_empty or g.geom_type != "LineString":
            continue
        if float(ms) > float(me):  # store links in sequence direction
            g, ms, me, n0, n1 = g.reverse(), me, ms, n1, n0
        x0, y0, x1, y1 = g.bounds
        rows.append((seq, float(ms), float(me), n0, n1, x0, y0, x1, y1, shapely.to_wkb(g)))
    extents = []
    bans = []
    with sqlite3.connect(src) as c:
        for kind, (layer, value_col, dir_col) in KINDS.items():
            if layer not in tables:
                continue
            fields = [r[1] for r in c.execute(f'PRAGMA table_info("{layer}")')]
            cols = ["ELEMENT_ID", "START_MEASURE", "END_MEASURE", "VALID_TO"]
            cols += [x for x in (value_col, dir_col) if x]
            if kind == "forbidden":
                cols += [f for f in fields if f.startswith(TIMED_PREFIX)]
            if not set(cols) <= set(fields):
                continue  # not a full NVDB layer (e.g. the names-only fixture)
            for r in c.execute(f'SELECT {", ".join(f'"{k}"' for k in cols)} FROM "{layer}"'):
                d = dict(zip(cols, r, strict=True))
                if not _current(d["VALID_TO"]) or (kind == "forbidden" and _timed_row(d)):
                    continue
                value = d[value_col] if value_col else ""
                if value is None:
                    continue
                m0, m1 = _measures(d["START_MEASURE"], d["END_MEASURE"])
                direction = (d[dir_col] if dir_col else "") or ""
                extents.append((d["ELEMENT_ID"], m0, m1, kind, direction, str(value).strip()))
        if TURNBAN_LAYER in tables:
            fields = [r[1] for r in c.execute(f'PRAGMA table_info("{TURNBAN_LAYER}")')]
            for r in c.execute(f'SELECT * FROM "{TURNBAN_LAYER}"'):
                d = dict(zip(fields, r, strict=True))
                if not _current(d.get("VALID_TO")):
                    continue
                if _timed_row(d) or d.get("Galler_fordon1"):
                    counts.turnbans_skipped += 1
                    continue
                f0, f1 = _measures(d["FROM_FROM_MEASURE"], d["FROM_TO_MEASURE"])
                t0, t1 = _measures(d["TO_FROM_MEASURE"], d["TO_TO_MEASURE"])
                ex = ";".join(sorted({str(d[k]) for k in EXCEPT_COLUMNS if d.get(k)}))
                bans.append(
                    (d["FROM_LINKSEQUENCE_OID"], f0, f1, d["TO_LINKSEQUENCE_OID"], t0, t1, ex)
                )
    with sqlite3.connect(out) as c:
        c.executescript(SCHEMA)
        c.executemany("INSERT OR IGNORE INTO net_link VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        c.executemany("INSERT OR IGNORE INTO net_extent VALUES (?,?,?,?,?,?)", extents)
        c.executemany("INSERT OR IGNORE INTO net_turnban VALUES (?,?,?,?,?,?,?)", bans)
    counts.links, counts.extents, counts.turnbans = len(rows), len(extents), len(bans)
    return counts


# ---------------------------------------------------------------- reading


@dataclass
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
    turnbans: list[tuple[str, float, float, str, float, float, str]]

    def at(self, seq: str, m: float, kind: str) -> list[tuple[str, str]]:
        """(direction, value) of every `kind` extent covering measure m of a sequence."""
        return [
            (d, v)
            for m0, m1, k, d, v in self.extents.get(seq, ())
            if k == kind and m0 - 1e-9 <= m <= m1 + 1e-9
        ]


def read(paths: Iterable[Path], bbox) -> Network:
    """The network inside `bbox` (EPSG:3006) from one or more extracts."""
    x0, y0, x1, y1 = bbox
    links: dict[tuple, Link] = {}
    extents: dict[str, set] = {}
    bans: set = set()
    for path in paths:
        with sqlite3.connect(path) as c:
            found = c.execute(
                "SELECT seq, m0, m1, n0, n1, wkb FROM net_link "
                "WHERE maxx >= ? AND minx <= ? AND maxy >= ? AND miny <= ?",
                (x0, x1, y0, y1),
            ).fetchall()
            for seq, m0, m1, n0, n1, wkb in found:
                links.setdefault((seq, m0, m1), Link(seq, m0, m1, n0, n1, shapely.from_wkb(wkb)))
            seqs = sorted({f[0] for f in found})
            for i in range(0, len(seqs), 500):
                chunk = seqs[i : i + 500]
                marks = ",".join("?" * len(chunk))
                for row in c.execute(
                    f"SELECT seq, m0, m1, kind, dir, value FROM net_extent WHERE seq IN ({marks})",
                    chunk,
                ):
                    extents.setdefault(row[0], set()).add(row[1:])
                for row in c.execute(
                    f"SELECT * FROM net_turnban WHERE from_seq IN ({marks})", chunk
                ):
                    bans.add(row)
    return Network(
        sorted(links.values(), key=lambda link: (link.seq, link.m0)),
        {k: sorted(v) for k, v in extents.items()},
        sorted(bans),
    )


def as_array(links: list[Link]) -> np.ndarray:
    return np.array([link.line for link in links], dtype=object)
