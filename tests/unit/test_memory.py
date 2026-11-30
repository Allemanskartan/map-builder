import subprocess
import sys

import pytest

from allemanskartan import memory

ALLOC_MB = 200


def test_peak_mb_of_this_process_counts_its_allocations():
    before = memory.peak_mb()
    block = bytearray(ALLOC_MB * 1_000_000)
    block[:: 1 << 12] = b"x" * len(block[:: 1 << 12])  # touch every page
    assert memory.peak_mb() >= before
    assert memory.peak_mb() > ALLOC_MB * 0.9


def test_wait_peak_mb_measures_the_child_and_sets_returncode():
    code = f"b = bytearray({ALLOC_MB} * 1_000_000); b[::4096] = b'x' * len(b[::4096]); exit(3)"
    p = subprocess.Popen([sys.executable, "-c", code])
    peak = memory.wait_peak_mb(p)
    assert p.returncode == 3
    assert peak > ALLOC_MB * 0.9
    if sys.platform == "darwin":  # Linux's ru_maxrss of a child starts at the parent's at fork
        assert peak < ALLOC_MB * 4


@pytest.mark.skipif(sys.platform != "darwin", reason="phys_footprint is macOS only")
def test_macos_reports_the_footprint():
    assert memory.METRIC == "phys_footprint"
    assert memory._footprint_mb(1 << 30) is None  # no such process
