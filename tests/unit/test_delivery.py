"""Portable delivery checks using synthetic reports and local files only."""

import copy
import json

import pytest

from allemanskartan import cli, delivery


def report(folder, outputs, **updates):
    folder.mkdir(exist_ok=True)
    data = dict(
        allemanskartan="0.10.0",
        regions=[{"id": "sweden"}],
        tools={},
        dev=False,
        steps=[
            {
                "name": "convert:sweden",
                "detail": {"features": 100, "road_network": {"join_nodes": 10}},
            }
        ],
        outputs=outputs,
        nvdb={"betraktelsedatum": ["2026-11-17"]},
    )
    data.update(updates)
    (folder / "build-report.json").write_text(json.dumps(data))


@pytest.fixture
def tree(tmp_path):
    a = tmp_path / "device"
    report(a, {"topo50": {"file": "base.img", "tiles": 2, "bytes": 3}})
    (a / "base.img").write_bytes(b"img")
    b = tmp_path / "site"
    report(b, {"car-graph": {"dir": "graph", "bytes": 6}})
    g = b / "graph"
    g.mkdir()
    for name in ("graph", "shape"):
        (g / name).write_bytes(b"abc")
    (g / "car-graph.json").write_text(json.dumps({"version": 1, "files": {"graph": 3, "shape": 3}}))
    return tmp_path


def create(tree):
    return delivery.create(
        tree,
        ["device/build-report.json", "site/build-report.json"],
        "a" * 40,
        "LM123",
        "2026-10-16",
    )


def test_portable_and_verify(tree):
    m = create(tree)
    assert str(tree) not in json.dumps(m)
    assert m["metrics"]["convert:sweden.join_nodes"] == 10
    assert m["metrics"]["car-graph.files"] == 3
    delivery.save(tree, m)
    assert cli.main(["delivery", "verify", str(tree)]) == 0
    (tree / "site/graph/shape").write_bytes(b"xyz")
    assert cli.main(["delivery", "verify", str(tree)]) == 2
    (tree / "site/graph/shape").unlink()
    with pytest.raises(FileNotFoundError):
        create(tree)


def test_compare(tree):
    m = create(tree)
    c = copy.deepcopy(m)
    c["metrics"]["convert:sweden.features"] = 95
    assert not delivery.compare(m, c)
    c["metrics"]["convert:sweden.features"] = 94
    del c["metrics"]["topo50.tiles"]
    del c["products"]["topo50"]
    c["products"]["car-graph"]["format"] = 2
    assert len(delivery.compare(m, c)) == 4
    c["dev"] = True
    with pytest.raises(ValueError, match="Incompatible"):
        delivery.compare(m, c)


def test_inconsistent_reports(tree):
    report(tree / "site", {}, nvdb={"betraktelsedatum": ["2026-12-01"]})
    with pytest.raises(ValueError, match="NVDB"):
        create(tree)
    report(tree / "site", {"topo50": {}})
    with pytest.raises(ValueError, match="Duplicate"):
        create(tree)


def test_paths_and_declared_sizes(tree):
    (tree / "device/base.img").write_bytes(b"truncated")
    with pytest.raises(ValueError, match="Inconsistent"):
        create(tree)
    report(tree / "device", {"topo50": {"file": "../site/graph/shape", "tiles": 1}})
    with pytest.raises(ValueError, match="Outside"):
        create(tree)


def test_search_pack_and_source_date(tree):
    folder = tree / "site"
    idx = {"version": 1, "sources": {"topografi50": "2026-10-16"}, "files": {"a": 1}}
    raw = json.dumps(idx)
    report(folder, {"search": {"dir": "s", "files": 2, "bytes": len(raw) + 2}})
    (folder / "s").mkdir()
    (folder / "s/index.json").write_text(raw)
    (folder / "s/a.json").write_text("[]")
    (folder / "s/pack.txt").write_text("pack")
    assert create(tree)["metrics"]["search.bytes"] == len(raw) + 6
    idx["sources"]["topografi50"] = "2027-01-01"
    (folder / "s/index.json").write_text(json.dumps(idx))
    with pytest.raises(ValueError, match="topografi50"):
        create(tree)


def test_region_manifest_and_corrupted_area(tree):
    from hashlib import sha256

    folder = tree / "site"
    report(folder, {"offline": {"folder": "offline", "areas": 1}})
    d = folder / "offline"
    d.mkdir()
    (d / "a.img").write_bytes(b"img")
    f = {"file": "a.img", "bytes": 3, "sha256": sha256(b"img").hexdigest()}
    index = {"version": 1, "areas": [{"id": "01", "files": [f]}], "shared": []}
    (d / "manifest.json").write_text(json.dumps(index))
    assert create(tree)["metrics"]["offline.region.01.bytes"] == 3
    (d / "a.img").write_bytes(b"bad")
    with pytest.raises(ValueError, match="Inconsistent"):
        create(tree)


def test_cli_compare_and_reject_missing_columns(tree):
    args = [
        "delivery",
        "create",
        str(tree),
        "device/build-report.json",
        "site/build-report.json",
        "--revision",
        "a" * 40,
        "--topografi50",
        "2026-10-16",
        "--delivery",
        "LM123",
    ]
    assert cli.main(args) == 0
    file = str(tree / "delivery.json")
    assert cli.main(["delivery", "compare", file, file]) == 0
    report(tree / "site", {}, missing_columns=["missing"])
    assert cli.main(args) == 2
    assert cli.main(["delivery", "verify", str(tree)]) == 0


def test_foot_blocks_and_sprites(tree):
    from hashlib import sha256

    folder = tree / "site"
    report(folder, {"foot-graph": {"dir": "graph", "bytes": 6}, "style": {"file": "style.json"}})
    directory = folder / "graph"
    refs = {
        k: {"file": k, "bytes": 3, "sha256": sha256(b"abc").hexdigest()} for k in ("graph", "shape")
    }
    (directory / "foot-graph.json").write_text(json.dumps({"version": 1, "blocks": [refs]}))
    (folder / "style.json").write_text('{"version":8}')
    for name in ("sprite", "sprite@2x"):
        for ext in (".png", ".json"):
            (folder / (name + ext)).write_bytes(b"sprite")
    m = create(tree)
    assert m["metrics"]["foot-graph.blocks"] == 1
    assert m["metrics"]["style.files"] == 5
    (folder / "sprite@2x.png").unlink()
    with pytest.raises(FileNotFoundError):
        create(tree)


def test_night_sprite_integrity(tree):
    folder = tree / "site"
    report(folder, {"style": {"file": "style.json", "night": "maplibre-night.json"}})
    (folder / "style.json").write_text('{"version":8,"sprite":"sprite"}')
    (folder / "maplibre-night.json").write_text('{"sprite":"sprite-night"}')
    for sheet in ("sprite", "sprite-night"):
        for suffix in ("", "@2x"):
            for ext in (".png", ".json"):
                (folder / (sheet + suffix + ext)).write_bytes(b"sprite")
    manifest = create(tree)
    target = folder / "sprite-night@2x.png"
    target.write_bytes(b"edited")
    with pytest.raises(ValueError, match="changed file"):
        delivery.verify(tree, manifest)
    target.unlink()
    with pytest.raises(FileNotFoundError):
        create(tree)


def test_nvdb_corrections_per_region(tree):
    old = create(tree)
    matched = {"issue": 199, "status": "matched", "rows": 1}
    stale = {"issue": 199, "status": "unmatched", "rows": 0}
    audit = {"first": matched, "second": stale}

    def update(folder, rules):
        path = tree / folder / "build-report.json"
        data = json.loads(path.read_text())
        data["steps"][0]["detail"]["road_network"]["nvdb_corrections"] = rules
        path.write_text(json.dumps(data))

    for folder in ("device", "site"):
        update(folder, audit)
    before = create(tree)
    assert before["nvdb_corrections"] == {"sweden": audit}
    assert not delivery.compare(before, before)
    assert "not reported" in delivery.compare(old, before)[0]
    swapped = {"first": stale, "second": matched}
    update("site", swapped)
    with pytest.raises(ValueError, match="Inconsistent NVDB corrections"):
        create(tree)
    update("device", swapped)
    after = create(tree)
    assert before["metrics"] == after["metrics"]
    changes = delivery.compare(before, after, percent=100)
    assert len(changes) == 2
    assert "first: matched" in changes[0] and "-> unmatched" in changes[0]
    assert "second: unmatched" in changes[1] and "-> matched" in changes[1]
    after["nvdb_corrections"]["sweden"]["second"]["rows"] = 2
    assert len(delivery.compare(create(tree), after, percent=100)) == 1
