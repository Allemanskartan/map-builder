from pathlib import Path

from allemanskartan.stage_cache import StageCache

BUILD_STAGES = {"convert", "extract", "split", "dem", "compile", "offline", "vector", "terrain"}


def test_clean_removes_every_stage_the_build_writes(tmp_path):
    cache = StageCache(tmp_path)

    def produce(path: Path):
        (path / "part").write_text("x")
        return {}

    with cache.lease():
        for stage in BUILD_STAGES:
            cache.run(stage, "data", produce)
        assert set(cache.info()) == BUILD_STAGES
    cache.clean()
    assert cache.info() == {}
    assert not any((tmp_path / "stages").glob("*/*"))
