import json
from pathlib import Path

from allemanskartan import cli, verify


def test_verify_fails_only_for_budgeted_class_and_reports_counts(tmp_path, monkeypatch, capsys):
    features = [
        {"tile": "test", "level": 0, "kind": "line", "type": "0x20", "label": ""},
        {"tile": "test", "level": 4, "kind": "polygon", "type": "0x50", "label": ""},
        {"tile": "test", "level": 4, "kind": "polygon", "type": "0x50", "label": ""},
    ]
    monkeypatch.setattr(
        verify,
        "decode",
        lambda *_, **__: iter({"type": "Feature", "properties": p} for p in features),
    )
    expect = tmp_path / "expect.json"
    expect.write_text(
        json.dumps({"types": {"line": ["0x20"]}, "max_features_by_level": {"4": {"polygon": 1}}})
    )
    args = ["verify", "map.img", "--level-counts", "--expect", str(expect)]
    assert cli.main(args) == 1
    result = capsys.readouterr()
    assert "level 0: point=0, line=1, polygon=0" in result.out
    assert "level 4: point=0, line=0, polygon=2" in result.out
    assert "level 4 polygon count 2 exceeds budget 1" in result.err


def test_verify_rejects_missing_budgeted_levels():
    expect = {"max_features_by_level": {"4": {"line": 0}}}
    problems = verify.check(verify.Summary("map.img", tiles={"test"}), expect)
    assert problems == ["map.img: missing budgeted level 4"]


def test_verify_counts_one_way_roads_and_turn_restrictions(tmp_path, monkeypatch, capsys):
    road = {"tile": "t", "level": 0, "kind": "line", "type": "0x13", "label": "", "road": True}
    records = [
        {"type": "Feature", "properties": road},
        {"type": "Feature", "properties": {**road, "oneway": True}},
        {"type": "Feature", "properties": {**road, "level": 1, "oneway": True}},
        {"type": "Tile", "properties": {"tile": "t", "route_centres": 2, "restrictions": 3}},
    ]
    monkeypatch.setattr(verify, "decode", lambda *_, **__: iter(records))
    s = verify.summarize(Path("map.img"))
    assert (s.roads, s.oneway, s.restrictions) == (2, 1, 3)
    assert verify.check(s, {"min_oneway": 1, "min_restrictions": 3}) == []
    assert verify.check(s, {"min_oneway": 2, "min_restrictions": 4}) == [
        "map.img: 1 one-way roads, expected ≥ 2",
        "map.img: 3 turn restrictions, expected ≥ 4",
    ]
    expect = tmp_path / "expect.json"
    expect.write_text(json.dumps({"min_restrictions": 3}))
    assert cli.main(["verify", "map.img", "--expect", str(expect)]) == 0
    assert "routing: 2 roads, 1 one-way, 3 turn restrictions" in capsys.readouterr().out
