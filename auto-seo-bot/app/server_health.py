"""Health of the server the bot runs on: disk space, CPU and memory (Linux).

Thresholds (environment variables):
    SERVER_DISK_WARN_GB      warn when free disk space is below this (default 1)
    SERVER_DISK_STOP_MB      below this the disk counts as full: the autopilot
                             refuses to run until space is freed (default 200)
    SERVER_CPU_WARN_PCT      warn when the 15-minute CPU load is above this % of
                             all cores; the autopilot postpones its run (default 90)
    SERVER_MEM_WARN_PCT      warn when available memory is below this % (default 10)
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


@dataclass
class Health:
    disk_free_gb: float
    disk_total_gb: float
    cpu_pct: float | None        # 15-minute load as % of all cores
    mem_available_pct: float | None

    @property
    def disk_full(self) -> bool:
        return self.disk_free_gb * 1024 < _env_float("SERVER_DISK_STOP_MB", 200)

    @property
    def disk_low(self) -> bool:
        return self.disk_free_gb < _env_float("SERVER_DISK_WARN_GB", 1)

    @property
    def cpu_high(self) -> bool:
        return self.cpu_pct is not None and self.cpu_pct > _env_float("SERVER_CPU_WARN_PCT", 90)

    @property
    def mem_low(self) -> bool:
        return self.mem_available_pct is not None and self.mem_available_pct < _env_float("SERVER_MEM_WARN_PCT", 10)


def _cpu_pct() -> float | None:
    try:
        load15 = os.getloadavg()[2]
    except OSError:
        return None
    return round(100 * load15 / (os.cpu_count() or 1), 1)


def _mem_available_pct(meminfo: str = "/proc/meminfo") -> float | None:
    try:
        values = {}
        for line in Path(meminfo).read_text().splitlines():
            key, _, rest = line.partition(":")
            values[key] = int(rest.split()[0])
        return round(100 * values["MemAvailable"] / values["MemTotal"], 1)
    except (OSError, KeyError, ValueError, IndexError):
        return None


def read(path: Path = APP_DIR) -> Health:
    usage = shutil.disk_usage(path)
    return Health(
        disk_free_gb=round(usage.free / 1024**3, 2),
        disk_total_gb=round(usage.total / 1024**3, 1),
        cpu_pct=_cpu_pct(),
        mem_available_pct=_mem_available_pct(),
    )


def checks(h: Health | None = None) -> dict[str, tuple[bool, str]]:
    """Results in the same {name: (ok, detail)} shape as the website watch."""
    h = h or read()
    results = {}
    if h.disk_full:
        results["server_disk"] = (False, f"Disk is FULL: only {h.disk_free_gb * 1024:.0f} MB free of "
                                          f"{h.disk_total_gb} GB. Autopilot is stopped until you free space.")
    elif h.disk_low:
        results["server_disk"] = (False, f"Disk almost full: {h.disk_free_gb} GB free of {h.disk_total_gb} GB.")
    else:
        results["server_disk"] = (True, f"{h.disk_free_gb} GB free of {h.disk_total_gb} GB.")
    if h.cpu_pct is not None:
        results["server_cpu"] = (not h.cpu_high, f"CPU {'OVERLOADED' if h.cpu_high else 'load'}: "
                                                 f"{h.cpu_pct}% over the last 15 minutes.")
    if h.mem_available_pct is not None:
        results["server_memory"] = (not h.mem_low, f"{'LOW memory: ' if h.mem_low else ''}"
                                                   f"{h.mem_available_pct}% of memory available.")
    return results


def autopilot_blocker(h: Health | None = None) -> str | None:
    """Why the autopilot shouldn't run right now, or None if it's fine to run."""
    h = h or read()
    if h.disk_full:
        return (f"Server disk is full ({h.disk_free_gb * 1024:.0f} MB free). Autopilot stopped to protect the "
                "server. Free some space (see README: 'Server disk full'), then run again.")
    if h.cpu_high:
        return f"Server CPU is overloaded ({h.cpu_pct}% for 15 minutes). Autopilot postponed; it will try next time."
    if h.mem_low:
        return f"Server memory is low ({h.mem_available_pct}% free). Autopilot postponed; it will try next time."
    return None
