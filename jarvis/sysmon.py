"""One shared system monitor (15.0): CPU, RAM, disk and network, measured
once a second by one background thread, read by every screen.

Two bugs it fixes:

1. psutil.cpu_percent(None) measures "since the last call anywhere in the
   process". The status bar, Home and the PC page each called it on their own
   timers, so each reset the others' window and the CPU figure jumped to 0% or
   100% at random. Now only this sampler calls it, on a steady one-second beat.
2. Task Manager (Windows 8 and later) shows "% Processor Utility", which counts
   turbo boost; psutil's "% Processor Time" reads about a fifth lower on a
   boosting CPU. On Windows this reads the same counter as Task Manager.

Disk is two figures with clear names: how full the system drive is, and how
busy the disks are right now (Task Manager's "Disk" column) — taken from
Windows' disk counter, or from the disks' read/write times where that counter
is switched off.
"""

from __future__ import annotations

import os
import sys
import threading
import time

INTERVAL = 1.0

_latest: dict = {}
_lock = threading.Lock()
_thread: threading.Thread | None = None


class _WindowsCounters:  # pragma: no cover - Windows only
    """Task Manager's own counters, through PDH (pywin32)."""

    def __init__(self) -> None:
        import win32pdh

        self.pdh = win32pdh
        self.query = win32pdh.OpenQuery()
        self.cpu = win32pdh.AddEnglishCounter(self.query, r"\Processor Information(_Total)\% Processor Utility")
        self.disk = None
        try:
            self.disk = win32pdh.AddEnglishCounter(self.query, r"\PhysicalDisk(_Total)\% Idle Time")
        except Exception:
            pass                                     # switched off on some PCs: the fallback measures it
        win32pdh.CollectQueryData(self.query)

    def read(self) -> tuple[float | None, float | None]:
        self.pdh.CollectQueryData(self.query)
        cpu = self.pdh.GetFormattedCounterValue(self.cpu, self.pdh.PDH_FMT_DOUBLE)[1]
        busy = None
        if self.disk is not None:
            idle = self.pdh.GetFormattedCounterValue(self.disk, self.pdh.PDH_FMT_DOUBLE)[1]
            busy = 100.0 - min(100.0, max(0.0, idle))
        return min(100.0, max(0.0, cpu)), busy


def system_drive() -> str:
    return (os.environ.get("SystemDrive", "C:") + "\\") if sys.platform == "win32" else "/"


def _sample_forever() -> None:
    import psutil

    counters = None
    if sys.platform == "win32":
        try:
            counters = _WindowsCounters()
        except Exception:
            counters = None
    psutil.cpu_percent(None)
    psutil.cpu_percent(None, percpu=True)
    last_io = psutil.disk_io_counters()
    last_net = psutil.net_io_counters()
    last = time.monotonic()
    while True:
        time.sleep(INTERVAL)
        now = time.monotonic()
        span = max(0.1, now - last)
        try:
            cpu_psutil = psutil.cpu_percent(None)
            cores = psutil.cpu_percent(None, percpu=True)
            cpu, busy = (counters.read() if counters else (None, None))
            mem = psutil.virtual_memory()
            drive = system_drive()
            disk = psutil.disk_usage(drive)
            io = psutil.disk_io_counters()
            # Busy % only from Windows' own counter: where it is switched off, the
            # read/write timings psutil reports stay near zero even while writing
            # 250 MB/s (measured), so the speed is shown instead of a false 0%.
            disk_rate = None
            if io is not None and last_io is not None:
                moved = (io.read_bytes - last_io.read_bytes) + (io.write_bytes - last_io.write_bytes)
                disk_rate = max(0.0, moved / span)
            net = psutil.net_io_counters()
            down = (net.bytes_recv - last_net.bytes_recv) / span if last_net else 0.0
            up = (net.bytes_sent - last_net.bytes_sent) / span if last_net else 0.0
            snapshot = {
                "time": time.time(),
                "cpu": round(cpu if cpu is not None else cpu_psutil, 1),
                "cpu_source": "Task Manager (Processor Utility)" if cpu is not None else "psutil",
                "cores": cores,
                "ram": mem.percent, "ram_used": mem.total - mem.available, "ram_total": mem.total,
                "drive": drive, "drive_used": round((disk.total - disk.free) / disk.total * 100, 1),
                "drive_free": disk.free, "drive_total": disk.total,
                "disk_busy": None if busy is None else round(busy, 1),
                "disk_rate": disk_rate,
                "net_down": max(0.0, down), "net_up": max(0.0, up), "net": net,
            }
            with _lock:
                _latest.clear()
                _latest.update(snapshot)
            last_io, last_net, last = io, net, now
        except Exception:
            last = now


def start() -> None:
    """Start the sampler once; safe to call from anywhere, any number of times."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _thread = threading.Thread(target=_sample_forever, name="jarvis-sysmon", daemon=True)
        _thread.start()


def latest(wait: float = 1.5) -> dict:
    """The newest reading. The first call waits for the first sample (up to `wait` s)."""
    start()
    deadline = time.monotonic() + wait
    while True:
        with _lock:
            if _latest:
                return dict(_latest)
        if time.monotonic() >= deadline:
            return {}
        time.sleep(0.05)


def rate(value: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}/s" if unit == "B" else f"{value:.1f} {unit}/s"
        value /= 1024
    return f"{value:.1f} GB/s"
