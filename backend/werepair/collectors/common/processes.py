"""Running processes: top CPU and memory consumers."""
from __future__ import annotations

import os
import time
from typing import Any

import psutil

from werepair.collectors.base import Collector

MB = 1024 ** 2
_IGNORE = {"system idle process", "idle", "system", "registry", "memory compression"}


def top_processes(sample_seconds: float = 1.0, limit: int = 8) -> dict[str, Any]:
    """Sample per-process CPU over *sample_seconds* and return the top consumers."""
    procs = []
    own = os.getpid()  # never report We Repair itself (its benchmarks run in this process)
    for p in psutil.process_iter(["pid", "name"]):
        if p.pid == own:
            continue
        try:
            p.cpu_percent(None)
            procs.append(p)
        except (psutil.Error, OSError):
            continue
    time.sleep(sample_seconds)
    ncpu = psutil.cpu_count() or 1
    rows = []
    for p in procs:
        try:
            name = p.info.get("name") or "?"
            if name.lower() in _IGNORE:
                continue
            with p.oneshot():
                rows.append({
                    "pid": p.pid,
                    "name": name,
                    "cpu_percent": round(p.cpu_percent(None) / ncpu, 1),
                    "memory_mb": round(p.memory_info().rss / MB, 1),
                })
        except (psutil.Error, OSError):
            continue
    return {
        "count": len(rows),
        "top_cpu": sorted(rows, key=lambda r: r["cpu_percent"], reverse=True)[:limit],
        "top_memory": sorted(rows, key=lambda r: r["memory_mb"], reverse=True)[:limit],
    }


class ProcessCollector(Collector):
    name = "processes"
    label = "Running processes"

    def collect(self) -> dict[str, Any]:
        return top_processes()
