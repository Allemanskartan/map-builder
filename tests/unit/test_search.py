"""The static search index for the website (#14 in allemanskartan.se)."""

import json
from pathlib import Path

import pytest
import shapely

from allemanskartan import search
from allemanskartan.region import Region
from allemanskartan.search import Hit

DATA = Path(__file__).parents[1] / "data"
TATORT = DATA / "tatort_659_67_00.gpkg"
NVDB = DATA / "nvdb" / "tatort_659_67_00.nvdb.gpkg"


def lookup(folder: Path, query: str) -> list[list]:
    """What the site does (docs/search-index.md): pick the file, then filter by key."""
    files = json.loads((folder / "index.json").read_text(encoding="utf-8"))["files"]
    q = search.fold(query)
    prefix = next((q[:i] for i in range(len(q), 0, -1) if q[:i] in files), None)
    if prefix is None or (files[prefix] and len(q) > len(prefix)):
        return []
    entries = json.loads((folder / f"{prefix}.json").read_text(encoding="utf-8"))
    return [e for e in entries if any(k.startswith(q) for k in search.keys(e[0]))]


def hit(name, kind="ort", rank=2, x=670000.0, y=6590000.0):
    return Hit(name, kind, "Täby", shapely.Point(x, y), (x, y, x, y), rank)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("Åre", "are"),
        ("Stora Le", "storale"),
        ("S:t Eriks väg", "steriksvag"),
        ("Sárek", "sarek"),
        ("Øvre Sætra", "ovresaetra"),
        ("Čáhppesjávri", "cahppesjavri"),
    ],
)
def test_fold(text, key):
    assert search.fold(text) == key


def test_keys_find_a_name_from_each_word():
    assert search.keys("Stora Tobaksskär") == ["storatobaksskar", "tobaksskar"]
    assert search.keys("Åre") == ["are"]


def test_display_writes_capitals_as_a_name():
    assert search.display("KORVTJÄRNVÄGEN") == "Korvtjärnvägen"
    assert search.display("E4") == "E4"
    assert search.display("Storgatan  1") == "Storgatan 1"


def test_every_hit_is_found_by_each_of_its_prefixes(tmp_path, monkeypatch):
    monkeypatch.setattr(search, "MAX_BYTES", 400)
    monkeypatch.setattr(search, "NODE_TOP", 2)
    names = ["Täby", "Täby kyrkby", "Tibble", "Tibbleängen", "Tråsättra", "Torsvik", "T"]
    names += [f"Tallvägen {i}" for i in range(12)]
    hits = [hit(n, rank=i % 5) for i, n in enumerate(names)]
    search.write(hits, tmp_path, {})
    for name in names:
        key = search.fold(name)
        for end in range(len(key), 0, -1):
            found = [e[0] for e in lookup(tmp_path, key[:end])]
            # A short query that stops at a split prefix gets the best hits only.
            files = json.loads((tmp_path / "index.json").read_text())["files"]
            if files.get(key[:end]) == 1 and end < len(key):
                assert len(found) <= len([n for n in names if search.fold(n) == key[:end]]) + 2
            else:
                assert name in found, (name, key[:end])


def test_files_stay_small(tmp_path, monkeypatch):
    monkeypatch.setattr(search, "MAX_BYTES", 600)
    monkeypatch.setattr(search, "MAX_DEPTH", 20)
    monkeypatch.setattr(search, "NODE_TOP", 3)
    hits = [hit(f"Skogsvägen {i}") for i in range(40)] + [hit(f"Sjövägen {i}") for i in range(40)]
    report = search.write(hits, tmp_path, {"topografi50": "2026-10-16"})
    index = json.loads((tmp_path / "index.json").read_text())
    assert index["version"] == search.VERSION
    assert index["sources"] == {"topografi50": "2026-10-16"}
    assert index["municipalities"] == ["Täby"]
    assert report["largest_file"] <= 600
    assert report["files"] == len(index["files"]) + 1


def test_common_last_words_are_not_keys(tmp_path, monkeypatch):
    monkeypatch.setattr(search, "COMMON_WORD", 2)
    hits = [hit(f"Ås{i} väg") for i in range(3)] + [hit("Stora Tobaksskär")]
    search.write(hits, tmp_path, {})
    assert lookup(tmp_path, "väg") == []
    assert [e[0] for e in lookup(tmp_path, "tobak")] == ["Stora Tobaksskär"]


def test_entry_has_wgs84_point_and_extent(tmp_path):
    extent = (669000, 6589000, 671000, 6591000)
    big = Hit("Tibble", "ort", "Täby", shapely.Point(670000, 6590000), extent, 3)
    search.write([big, hit("Ensta")], tmp_path, {})
    name, kind, municipality, lon, lat, rank, extent = lookup(tmp_path, "tibble")[0]
    assert (name, kind, municipality, rank) == ("Tibble", "ort", 0, 3)
    assert 17.9 < lon < 18.1 and 59.4 < lat < 59.5
    assert extent[0] < lon < extent[2] and extent[1] < lat < extent[3]
    assert len(lookup(tmp_path, "ensta")[0]) == 6  # a point has no extent


def test_places_from_the_text_layer():
    region = Region("fixture", (0, 0, 1e7, 1e7))
    hits = search.places([TATORT], region, lambda point: "Täby")
    assert hits
    assert {h.kind for h in hits} <= set(search.KINDS.values())
    names = [(h.name, h.kind) for h in hits]
    assert len(names) == len(set(names)) or all(h.rank for h in hits)
    assert all(h.municipality == "Täby" for h in hits)


def test_streets_from_nvdb_skip_property_designations():
    region = Region("fixture", (0, 0, 1e7, 1e7))
    hits = search.streets([NVDB], region)
    assert hits
    assert {h.kind for h in hits} <= {"gata", "vag"}
    assert not any(search.PROPERTY.search(h.name) for h in hits)
    for h in hits:  # the point lies on the street
        assert h.extent[0] <= h.point.x <= h.extent[2]


def test_clusters_join_chains_within_the_gap():
    points = shapely.points([(0, 0), (900, 0), (1800, 0), (10_000, 0)])
    groups = sorted(sorted(g) for g in search._clusters(points, 1000))
    assert groups == [[0, 1, 2], [3]]


def test_municipality_of_a_point():
    square = shapely.box(0, 0, 10, 10)
    towns = search.Municipalities(["Täby"], [square])
    assert towns(shapely.Point(5, 5)) == "Täby"
    assert towns(shapely.Point(1000, 5)) == "Täby"  # near the shore
    assert towns(shapely.Point(1e6, 5)) is None


def test_pack_holds_every_file_as_written(tmp_path, monkeypatch):
    monkeypatch.setattr(search, "MAX_BYTES", 400)
    hits = [hit(f"Tallvägen {i}") for i in range(12)] + [hit("Täby\tkyrkby"), hit('Ö "citat"')]
    report = search.write(hits, tmp_path, {})
    text = (tmp_path / search.PACK).read_text(encoding="utf-8")
    assert report["pack_bytes"] == len(text.encode())
    lines = text.split("\n")
    assert lines.pop() == ""
    files = dict(line.split("\t", 1) for line in lines)
    assert next(iter(files)) == "index.json"
    written = {p.name for p in tmp_path.glob("*.json")}
    assert set(files) == written
    for name, body in files.items():
        assert body == (tmp_path / name).read_text(encoding="utf-8")
