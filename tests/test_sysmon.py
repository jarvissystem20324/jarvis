"""15.0: one shared system monitor. Every screen reads the same sampler, CPU
follows Task Manager's counter where Windows has it, and disk shows how full the
drive is plus how busy (or how fast) the disks are — never a made-up 0%."""

from __future__ import annotations

import pytest

from jarvis import sysmon


def test_the_sampler_gives_sane_numbers():
    stats = sysmon.latest(wait=5)
    assert stats, "the sampler never produced a reading"
    assert 0 <= stats["cpu"] <= 100 and 0 <= stats["ram"] <= 100
    assert 0 <= stats["drive_used"] <= 100 and stats["drive_total"] > 0
    assert stats["disk_busy"] is None or 0 <= stats["disk_busy"] <= 100
    assert stats["disk_rate"] is None or stats["disk_rate"] >= 0
    assert stats["net_down"] >= 0 and stats["net_up"] >= 0


def test_starting_twice_runs_one_sampler():
    sysmon.start()
    first = sysmon._thread
    sysmon.start()
    assert sysmon._thread is first and first.is_alive()


def test_nothing_else_calls_the_shared_cpu_counter():
    """Any other cpu_percent(None) caller would reset the sampler's window — the original bug."""
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parent.parent
    offenders = []
    for folder in ("jarvis", "ui", "addons"):
        for path in (root / folder).rglob("*.py"):
            if path.name == "sysmon.py":
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for match in re.finditer(r"(?<!proc\.)psutil\.cpu_percent\((None|interval=None)", text):
                offenders.append(f"{path.relative_to(root)}:{text[:match.start()].count(chr(10)) + 1}")
    assert offenders == []


@pytest.mark.parametrize("value, text", [(0, "0 B/s"), (2048, "2.0 KB/s"), (250 * 1024 * 1024, "250.0 MB/s")])
def test_rates_read_well(value, text):
    assert sysmon.rate(value) == text
