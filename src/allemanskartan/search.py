"""Static search index for the website (allemanskartan.se ADR-0001, issue #14 there).

Place names from the Topografi 50 text layer and street names from Trafikverket NVDB are
written as small JSON files keyed by the start of the name. The browser loads `index.json`
once, then at most one file per search. No server runs (docs/search-index.md).

- **Places.** `textpunkt` and `textlinje` with `texttyp = 'N'` (names, not notes such as
  "Naturreservat"). A name is often printed several times, or in parts (`textdelnr`); labels
  of one name and category close to each other become one hit. Large text marks a large
  feature, printed far apart (Skagerrak, Storsjön), so the gap grows with the text size.
- **Streets.** NVDB `Gatunamn` and `Övrigt vägnamn`, grouped by name and municipality; lines
  of a group within `STREET_GAP` metres of each other become one hit, so a "Kyrkvägen" in each
  village of a municipality stays apart. Property designations such as "Gunnetorp 8:1" are
  left out.
- **Municipality.** NVDB gives it for streets. A place gets the SCB municipality it lies in.

All geometry is read in SWEREF 99 TM (EPSG:3006) and written in WGS84, rounded to 5 decimals
(about 1 m).
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyogrio
import shapely
from pyproj import Transformer

from .region import Region

VERSION = 1
PLACE_GAP = {1: 3000.0, 4: 10_000.0, 6: 25_000.0, 8: 50_000.0}  # m, by text size class
STREET_GAP = 1000.0  # m
MUNICIPALITY_GAP = 15_000.0  # m; a label in a large lake still gets the nearest municipality
EXTENT_MIN = 500.0  # m; hits larger than this carry their bounding box
MAX_BYTES = 64_000  # a file above this is split by the next letter
NODE_TOP = 30  # hits kept in the file of a split prefix, for short queries
MAX_DEPTH = 8  # never split deeper than this
# A later word that ends more names than this is not a key ("väg", "naturreservat").
COMMON_WORD = 100

TEXT_LAYERS = ("textpunkt", "textlinje")
# Topografi 50 text category → kind on the site; the rest (notes) is not searchable.
KINDS = {
    "Tätort": "tatort",
    "Bebyggelse": "ort",
    "Hydrografi": "vatten",
    "Terrängnamn": "terrang",
    "Skyddad natur": "natur",
    "Kyrka": "kyrka",
    "Anläggningsområde/Byggnadsanläggning": "anlaggning",
    "Kulturhistorisk lämning": "kultur",
}
STREET_LAYERS = {"NVDB_DK_O_20_Gatunamn": "gata", "NVDB_DK_O_21_Ovrigt_vagnamn": "vag"}
STREET_RANK = 3  # between ordinary place names (2) and churches and large features (4+)
PROPERTY = re.compile(r"\d+:\d+")  # "Gunnetorp-Gunnetorp 8:1"

# Letters that NFKD does not split into a base letter and a mark.
_LETTERS = str.maketrans(
    {"ø": "o", "æ": "ae", "œ": "oe", "ß": "ss", "đ": "d", "ŋ": "n", "ŧ": "t", "ł": "l", "þ": "th"}
)


def fold(text: str) -> str:
    """The search key of a text: lower case, no accents or marks, only a–z and 0–9.

    "Åre" → "are", "Stora Le" → "storale", "S:t Eriks väg" → "steriksvag". The site folds
    the query the same way (docs/search-index.md)."""
    text = unicodedata.normalize("NFKD", text.casefold().translate(_LETTERS))
    return "".join(c for c in text if c.isascii() and c.isalnum())


def keys(name: str) -> list[str]:
    """The keys a hit is found under: the whole name, and the name from each later word on.

    "Stora Tobaksskär" is found by "sto…" and by "tob…"."""
    words = name.split()
    out = [fold(" ".join(words[i:])) for i in range(len(words))]
    return [k for k in dict.fromkeys(out) if k]


def display(name: str) -> str:
    """NVDB has some names in capitals ("KORVTJÄRNVÄGEN"); write them as a name."""
    name = " ".join(name.split())
    return name[:1] + name[1:].lower() if name.isupper() and len(name) > 3 else name


@dataclass
class Hit:
    name: str
    kind: str
    municipality: str | None
    point: shapely.Point  # EPSG:3006
    extent: tuple[float, float, float, float]  # EPSG:3006
    rank: int


def tables(path: Path) -> set[str]:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as c:
        return {r[0] for r in c.execute("SELECT table_name FROM gpkg_contents")}


def _read(path: Path, layer: str, columns: list[str], region: Region, where: str | None = None):
    meta, table = pyogrio.read_arrow(
        path, layer=layer, columns=columns, bbox=region.bbox, where=where, IMMUTABLE="YES"
    )
    if meta["crs"] != "EPSG:3006":
        raise ValueError(f"{path}:{layer} must use SWEREF 99 TM (EPSG:3006)")
    geometry = shapely.from_wkb(table[meta["geometry_name"] or "wkb_geometry"].to_pylist())
    keep = np.ones(len(geometry), dtype=bool)
    if region.geometry is not None:
        keep = shapely.intersects(geometry, region.geometry)
    values = {c: np.asarray(table[c].to_pylist(), dtype=object)[keep] for c in columns}
    return geometry[keep], values


def _clusters(geometries, gap: float) -> list[list[int]]:
    """Groups of geometries linked by chains of gaps of at most `gap` metres."""
    n = len(geometries)
    if n == 1:
        return [[0]]
    parent = list(range(n))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    tree = shapely.STRtree(geometries)
    a, b = tree.query(geometries, predicate="dwithin", distance=gap)
    for i, j in zip(a.tolist(), b.tolist(), strict=True):
        ri, rj = root(i), root(j)
        if ri != rj:
            parent[ri] = rj
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups[root(i)].append(i)
    return list(groups.values())


def places(text_files: list[Path], region: Region, municipality_of) -> list[Hit]:
    """Named places of the Topografi 50 text layer."""
    labels: dict[tuple[str, str], list[tuple[shapely.Geometry, int]]] = defaultdict(list)
    columns = ["textstrang", "textkategori", "textstorleksklass"]
    for path in text_files:
        for layer in sorted(set(TEXT_LAYERS) & tables(path)):
            geometry, values = _read(path, layer, columns, region, "texttyp = 'N'")
            if layer == "textlinje":
                geometry = shapely.line_interpolate_point(geometry, 0.5, normalized=True)
            geometry = shapely.point_on_surface(geometry)  # some text points are multipoints
            for g, name, category, size in zip(
                geometry, *(values[c] for c in columns), strict=True
            ):
                kind = KINDS.get(category)
                if kind and name and name.strip():
                    labels[(" ".join(name.split()), kind)].append((g, int(size or 2)))
    hits = []
    for (name, kind), found in labels.items():
        points = np.array([g for g, _ in found])
        largest = max(size for _, size in found)
        gap = max(g for size, g in PLACE_GAP.items() if size <= largest)
        for group in _clusters(points, gap):
            best = max(group, key=lambda i: found[i][1])
            point = points[best]
            extent = tuple(shapely.bounds(shapely.multipoints(points[group])).tolist())
            hits.append(Hit(name, kind, municipality_of(point), point, extent, found[best][1]))
    return hits


def streets(nvdb_files: list[Path], region: Region) -> list[Hit]:
    """Named streets and roads of NVDB."""
    lines: dict[tuple[str, str | None, str], list] = defaultdict(list)
    for path in nvdb_files:
        found_tables = tables(path)
        for layer, kind in STREET_LAYERS.items():
            if layer not in found_tables:
                continue
            columns = ["Namn", *(["Kommun"] if _has_column(path, layer, "Kommun") else [])]
            geometry, values = _read(path, layer, columns, region)
            municipalities = values.get("Kommun", [None] * len(geometry))
            for g, name, municipality in zip(geometry, values["Namn"], municipalities, strict=True):
                if name and name.strip() and not PROPERTY.search(name):
                    lines[(display(name), municipality, kind)].append(g)
    hits = []
    for (name, municipality, kind), found in lines.items():
        geometries = np.array(found)
        for group in _clusters(geometries, STREET_GAP):
            merged = shapely.union_all(geometries[group])
            w, s, e, n = merged.bounds
            centre = shapely.Point((w + e) / 2, (s + n) / 2)
            point = _nearest(merged, centre)
            hits.append(Hit(name, kind, municipality, point, (w, s, e, n), STREET_RANK))
    return hits


def _nearest(geometry, point) -> shapely.Point:
    """The point of a geometry nearest to another point: a street's middle lies on the street."""
    return shapely.get_point(shapely.shortest_line(geometry, point), 0)


def _has_column(path: Path, layer: str, column: str) -> bool:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as c:
        return column in {r[1] for r in c.execute(f'PRAGMA table_info("{layer}")')}


class Municipalities:
    """The SCB municipality a point lies in (the boundaries in admin-index.zip)."""

    def __init__(self, names: list[str], geometries):
        self.names = names
        self.geometries = geometries
        self.tree = shapely.STRtree(geometries)

    @classmethod
    def read(cls, index: Path) -> Municipalities:
        from .administrative import _named_shapes

        _, names, geometries = _named_shapes(index, "municipality")
        return cls(list(names), geometries)

    def __call__(self, point) -> str | None:
        found = self.tree.query(point, predicate="intersects")
        if len(found):
            return self.names[int(found[0])]
        nearest = self.tree.nearest(point)  # on an island or a skerry outside the boundaries
        if nearest is not None and self.geometries[nearest].distance(point) < MUNICIPALITY_GAP:
            return self.names[int(nearest)]
        return None


def _entry(hit: Hit, municipality_ids: dict, project) -> list:
    lon, lat = project.transform(hit.point.x, hit.point.y)
    entry = [
        hit.name,
        hit.kind,
        municipality_ids.get(hit.municipality, -1),
        round(lon, 5),
        round(lat, 5),
        hit.rank,
    ]
    w, s, e, n = hit.extent
    if max(e - w, n - s) > EXTENT_MIN:
        (x0, x1), (y0, y1) = project.transform([w, e], [s, n])
        entry.append([round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)])
    return entry


def _size(entries: list) -> int:
    return len(json.dumps(entries, ensure_ascii=False, separators=(",", ":")).encode())


def _order(item):
    key, entry = item
    return (-entry[5], key, entry[0])


def split(items: list[tuple[str, list]], prefix: str = "") -> dict[str, tuple[bool, list]]:
    """Files by key prefix: {prefix: (is_node, entries)}.

    A prefix whose hits fit in MAX_BYTES is one file with all of them. A larger one is split
    by the next letter; its own file then holds the hits whose key is exactly the prefix and
    the NODE_TOP best of the rest, for a query that is not longer than the prefix."""
    out: dict[str, tuple[bool, list]] = {}
    groups: dict[str, list] = defaultdict(list)
    for key, entry in items:
        groups[key[len(prefix) : len(prefix) + 1]].append((key, entry))
    for letter, group in sorted(groups.items()):
        here = prefix + letter
        if not letter:  # keys that end at the prefix: in the prefix's own file
            continue
        entries = [e for _, e in sorted(group, key=_order)]
        if _size(entries) <= MAX_BYTES or len(here) >= MAX_DEPTH:
            out[here] = (False, _unique(entries))
            continue
        exact = [e for k, e in group if k == here]
        rest = [(k, e) for k, e in group if k != here]
        top = [e for _, e in sorted(rest, key=_order)[:NODE_TOP]]
        out[here] = (True, _unique(sorted(exact, key=lambda e: -e[5]) + top))
        out.update(split(rest, here))
    return out


def _unique(entries: list) -> list:
    seen, out = set(), []
    for e in entries:
        mark = json.dumps(e, ensure_ascii=False)
        if mark not in seen:
            seen.add(mark)
            out.append(e)
    return out


PACK = "pack.txt"


def pack(dest: Path) -> int:
    """Write every file of the index in dest to one file, PACK, for apps that keep the whole index.

    One line per file: its name, a tab and its JSON, index.json first. JSON has no raw newlines,
    so an app can split the lines and keep each file's text as it is. Returns the bytes written."""
    index = json.loads((dest / "index.json").read_text(encoding="utf-8"))
    names = ["index.json"] + [f"{prefix}.json" for prefix in index["files"]]
    lines = [f"{name}\t{(dest / name).read_text(encoding='utf-8')}\n" for name in names]
    text = "".join(lines)
    (dest / PACK).write_text(text, encoding="utf-8")
    return len(text.encode())


def write(hits: list[Hit], dest: Path, sources: dict, built: str | None = None) -> dict:
    """Write index.json, the prefix files and PACK to dest; return counts and sizes."""
    project = Transformer.from_crs("EPSG:3006", "EPSG:4326", always_xy=True)
    municipalities = sorted({h.municipality for h in hits if h.municipality})
    ids = {m: i for i, m in enumerate(municipalities)}
    hit_keys = [keys(hit.name) for hit in hits]
    # A later word that ends many names ("Kråketorpsskogens naturreservat", "Sankt Eriks väg")
    # finds nothing in particular; the whole name is always a key.
    ends: dict[str, int] = defaultdict(int)
    for found in hit_keys:
        for key in found[1:]:
            ends[key] += 1
    items = [
        (key, entry)
        for hit, found in zip(hits, hit_keys, strict=True)
        for entry in (_entry(hit, ids, project),)
        for i, key in enumerate(found)
        if i == 0 or ends[key] <= COMMON_WORD
    ]
    files = split(items)
    dest.mkdir(parents=True, exist_ok=True)
    total = 0
    for prefix, (_, entries) in files.items():
        text = json.dumps(entries, ensure_ascii=False, separators=(",", ":"))
        (dest / f"{prefix}.json").write_text(text, encoding="utf-8")
        total += len(text.encode())
    kinds: dict[str, int] = defaultdict(int)
    for hit in hits:
        kinds[hit.kind] += 1
    index = {
        "version": VERSION,
        **({"built": built} if built else {}),
        "sources": sources,
        # entry: [name, kind, municipality (index, -1 if none), lon, lat, rank, [w, s, e, n]?]
        "municipalities": municipalities,
        "files": {p: int(node) for p, (node, _) in sorted(files.items())},
    }
    text = json.dumps(index, ensure_ascii=False, separators=(",", ":"))
    (dest / "index.json").write_text(text, encoding="utf-8")
    packed = pack(dest)
    return {
        "hits": len(hits),
        "keys": len(items),
        "kinds": dict(sorted(kinds.items())),
        "files": len(files) + 1,
        "bytes": total + len(text.encode()),
        "largest_file": max(_size(e) for _, e in files.values()) if files else 0,
        "pack_bytes": packed,
    }
