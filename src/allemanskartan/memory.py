"""Peak memory of this process and of external tools, for the build and convert reports.

On macOS the peak is the process's lifetime maximum physical footprint (what `/usr/bin/time -l`
prints as "peak memory footprint"; Activity Monitor's "Memory"). Unlike `ru_maxrss` it counts
pages the kernel compressed or swapped out, so it does not shrink when the machine is under
memory pressure: the same convert job reported 2.5 GB and 3.2 GB RSS in two runs and peaked
at 3.5 GB on its own. On other systems it is `ru_maxrss`.
"""

from __future__ import annotations

import ctypes
import os
import resource
import subprocess
import sys

# What the reports' `peak_mb` measures on this system.
METRIC = "phys_footprint" if sys.platform == "darwin" else "ru_maxrss"

_RUSAGE_INFO_V4 = 4


class _RusageInfoV4(ctypes.Structure):
    """`struct rusage_info_v4` of <sys/resource.h>."""

    _fields_ = [("ri_uuid", ctypes.c_uint8 * 16)] + [
        (f"ri_{name}", ctypes.c_uint64)
        for name in [
            "user_time",
            "system_time",
            "pkg_idle_wkups",
            "interrupt_wkups",
            "pageins",
            "wired_size",
            "resident_size",
            "phys_footprint",
            "proc_start_abstime",
            "proc_exit_abstime",
            "child_user_time",
            "child_system_time",
            "child_pkg_idle_wkups",
            "child_interrupt_wkups",
            "child_pageins",
            "child_elapsed_abstime",
            "diskio_bytesread",
            "diskio_byteswritten",
            "cpu_time_qos_default",
            "cpu_time_qos_maintenance",
            "cpu_time_qos_background",
            "cpu_time_qos_utility",
            "cpu_time_qos_legacy",
            "cpu_time_qos_user_initiated",
            "cpu_time_qos_user_interactive",
            "billed_system_time",
            "serviced_system_time",
            "logical_writes",
            "lifetime_max_phys_footprint",
            "instructions",
            "cycles",
            "billed_energy",
            "serviced_energy",
            "interval_max_phys_footprint",
            "runnable_time",
            "flags",
        ]
    ]


def _footprint_mb(pid: int) -> float | None:
    """Lifetime peak physical footprint of a process (also of a zombie), None if unknown."""
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        info = _RusageInfoV4()
        if libc.proc_pid_rusage(pid, _RUSAGE_INFO_V4, ctypes.byref(info)) != 0:
            return None
    except (OSError, AttributeError):
        return None
    return round(info.ri_lifetime_max_phys_footprint / 1e6, 1)


def _maxrss_mb(ru_maxrss: int) -> float:
    return round(ru_maxrss / (1e6 if sys.platform == "darwin" else 1e3), 1)


def peak_mb() -> float:
    """Peak memory of this process in MB."""
    if METRIC == "phys_footprint" and (mb := _footprint_mb(os.getpid())) is not None:
        return mb
    return _maxrss_mb(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def wait_peak_mb(p: subprocess.Popen) -> float:
    """Wait for a child process to exit; set its returncode and return its peak memory in MB.

    On macOS the child is left a zombie (`WNOWAIT`) while its footprint is read, then reaped.
    """
    footprint = None
    if METRIC == "phys_footprint":
        os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOWAIT)
        footprint = _footprint_mb(p.pid)
    _, status, ru = os.wait4(p.pid, 0)
    p.returncode = os.waitstatus_to_exitcode(status)
    return footprint if footprint is not None else _maxrss_mb(ru.ru_maxrss)
