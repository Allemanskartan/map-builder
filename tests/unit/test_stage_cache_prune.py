"""Pruning the stage cache by last use and size (#195)."""

import os
import time
from pathlib import Path

import pytest

from allemanskartan.cli import main
from allemanskartan.stage_cache import RECENT_S, CacheBusy, StageCache

DAY = 86400


def output(cache: StageCache, stage: str, name: str, size: int, age_days: float) -> Path:
    """A stage output of `size` bytes, last used `age_days` ago."""

    def produce(dest: Path):
        (dest / "data").write_bytes(b"x" * size)
        return {}

    with cache.lease():
        art = cache.run(stage, name, produce)
    used = time.time() - age_days * DAY
    os.utime(art.path / "cache.json", (used, used))
    return art.path


def names(entries) -> set[str]:
    return {e.path.name for e in entries}


def test_reuse_records_the_last_use(tmp_path):
    cache = StageCache(tmp_path)
    path = output(cache, "convert", "a", 10, age_days=30)
    with cache.lease():
        art = cache.run("convert", "a", lambda dest: pytest.fail("not reused"))
    assert art.cached
    assert time.time() - (path / "cache.json").stat().st_mtime < 60


def test_old_outputs_go_and_recent_ones_stay(tmp_path):
    cache = StageCache(tmp_path)
    old = output(cache, "convert", "old", 100, age_days=10)
    mid = output(cache, "split", "mid", 100, age_days=3)
    new = output(cache, "car-graph", "new", 100, age_days=0.1)
    with cache.lease():
        plan = cache.plan_prune(older_than_s=5 * DAY)
        assert names(plan.remove) == {old.name}
        assert names(plan.keep) == {mid.name, new.name}
        # Not even a zero age removes what the latest builds used.
        assert names(cache.plan_prune(older_than_s=0).remove) == {old.name, mid.name}


def test_max_size_removes_the_least_recently_used_first(tmp_path):
    cache = StageCache(tmp_path)
    a = output(cache, "convert", "a", 400, age_days=9)
    b = output(cache, "compile", "b", 300, age_days=5)
    c = output(cache, "vector", "c", 200, age_days=2)
    output(cache, "dem", "d", 500, age_days=0.5)  # recent: stays even above the limit
    with cache.lease():
        # 1,400 bytes of data and four manifests of about 40: removing a is enough for 1,200.
        assert names(cache.plan_prune(max_bytes=1200).remove) == {a.name}
        assert names(cache.plan_prune(max_bytes=900).remove) == {a.name, b.name}
        over = cache.plan_prune(max_bytes=100)
        assert names(over.remove) == {a.name, b.name, c.name}
        assert over.kept > 100  # the recent output


def test_prune_removes_outputs_their_locks_and_unfinished_builds(tmp_path):
    cache = StageCache(tmp_path)
    old = output(cache, "convert", "old", 100, age_days=10)
    keep = output(cache, "convert", "keep", 100, age_days=1.5)
    left = tmp_path / "stages" / "split" / ".build-abc"
    (left / "output").mkdir(parents=True)
    (left / "output" / "part").write_bytes(b"x" * 50)
    with cache.lease():
        plan = cache.plan_prune(older_than_s=5 * DAY)
    assert {e.path for e in plan.remove} == {old, left}
    cache.prune(plan)
    assert not old.exists() and not left.exists() and keep.exists()
    assert not (old.parent / f".{old.name}.lock").exists()
    assert (keep.parent / f".{keep.name}.lock").exists()
    with cache.lease():
        assert names(cache.entries()) == {keep.name}


def test_prune_keeps_an_output_reused_after_the_plan(tmp_path):
    cache = StageCache(tmp_path)
    old = output(cache, "convert", "old", 100, age_days=10)
    with cache.lease():
        plan = cache.plan_prune(older_than_s=5 * DAY)
        cache.run("convert", "old", lambda dest: pytest.fail("not reused"))
    cache.prune(plan)
    assert old.exists()


def test_prune_refuses_while_a_build_holds_the_cache(tmp_path):
    cache = StageCache(tmp_path)
    old = output(cache, "convert", "old", 100, age_days=10)
    with cache.lease():
        plan = cache.plan_prune(older_than_s=DAY * 5)
        with pytest.raises(CacheBusy):
            cache.prune(plan)
    assert old.exists()


def test_prune_leaves_source_data_tools_and_fingerprints(tmp_path):
    cache = StageCache(tmp_path)
    output(cache, "convert", "old", 100, age_days=10)
    (tmp_path / "gpkg").mkdir()
    (tmp_path / "gpkg" / "mark.gpkg").write_text("source")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "mkgmap.jar").write_text("tool")
    source = tmp_path / "source.gpkg"
    source.write_text("data")
    cache.fingerprint(source)
    with cache.lease():
        plan = cache.plan_prune(older_than_s=0)
    cache.prune(plan)
    assert (tmp_path / "gpkg" / "mark.gpkg").exists()
    assert (tmp_path / "tools" / "mkgmap.jar").exists()
    assert any((tmp_path / "stages" / "fingerprints").iterdir())


def test_every_stage_folder_is_counted_and_cleaned(tmp_path):
    cache = StageCache(tmp_path)
    for stage in ("convert", "foot-graph", "car-graph", "future-stage"):
        output(cache, stage, "x", 10, age_days=0)
    with cache.lease():
        assert list(cache.info()) == ["convert", "foot-graph", "car-graph", "future-stage"]
    cache.clean()
    assert cache.info() == {}


def test_cli_lists_without_deleting_and_deletes_with_delete(tmp_path, capsys):
    cache = StageCache(tmp_path)
    old = output(cache, "convert", "old", 1000, age_days=10)
    assert main(["--cache", str(tmp_path), "cache", "prune"]) == 2
    assert main(["--cache", str(tmp_path), "cache", "prune", "--older-than", "5"]) == 0
    out = capsys.readouterr().out
    assert "Would remove 1 outputs" in out and "--delete" in out
    assert old.exists()
    args = ["--cache", str(tmp_path), "cache", "prune", "--older-than", "5", "--delete"]
    assert main(args) == 0
    assert "Removing 1 outputs" in capsys.readouterr().out
    assert not old.exists()


def test_recent_is_a_day():
    assert RECENT_S == DAY
