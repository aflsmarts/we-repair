"""Performance: boot time, quick CPU / RAM / disk micro-benchmarks, optional speed test.

The benchmarks are deliberately short (about 1 s each) so they can run in every scan. They are
meant for trend comparison on the same machine, not as absolute scores.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
import time
from datetime import datetime, timezone
from typing import Any

import psutil

from werepair.collectors.base import Collector, NotAvailable
from werepair.core.platform import IS_WINDOWS

MB = 1024 ** 2


def cpu_benchmark(seconds: float = 1.0) -> int:
    """SHA-256 throughput in MB/s on one core."""
    block = os.urandom(MB)
    done = 0
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        hashlib.sha256(block).digest()
        done += 1
    return int(done / seconds)


def ram_benchmark(size_mb: int = 256) -> int:
    """Memory copy bandwidth in MB/s."""
    src = bytearray(size_mb * MB)
    start = time.perf_counter()
    for _ in range(4):
        _dst = bytes(src)
    elapsed = time.perf_counter() - start
    return int(size_mb * 4 / elapsed)


def disk_benchmark(size_mb: int = 128) -> dict[str, int]:
    """Sequential write (with fsync) and read speed in MB/s on the temp folder's drive.

    Reads are of a freshly written file and may be served from the OS cache, so the read
    value is an upper bound.
    """
    data = os.urandom(4 * MB)
    fd, path = tempfile.mkstemp(prefix="werepair_bench_")
    try:
        start = time.perf_counter()
        with os.fdopen(fd, "wb", buffering=0) as f:
            for _ in range(size_mb // 4):
                f.write(data)
            os.fsync(f.fileno())
        write = size_mb / (time.perf_counter() - start)
        start = time.perf_counter()
        with open(path, "rb", buffering=0) as f:
            while f.read(4 * MB):
                pass
        read = size_mb / (time.perf_counter() - start)
        return {"disk_write_mbps": int(write), "disk_read_mbps": int(read)}
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def windows_boot_seconds() -> float | None:
    """Last boot duration from Diagnostics-Performance event 100 (may require admin)."""
    from werepair.collectors.windows.ps import run_ps
    try:
        out = run_ps("$e = Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-Diagnostics-Performance/Operational';"
                     "Id=100} -MaxEvents 1 -ErrorAction Stop; ([xml]$e.ToXml()).Event.EventData.Data | "
                     "Where-Object {$_.Name -eq 'BootTime'} | ForEach-Object {$_.'#text'}", timeout=15)
        return round(int(out.strip()) / 1000, 1)
    except Exception:  # noqa: BLE001
        return None


class PerformanceCollector(Collector):
    name = "perf"
    label = "Performance benchmarks"
    timeout = 60

    def collect(self) -> dict[str, Any]:
        boot = datetime.fromtimestamp(psutil.boot_time(), tz=timezone.utc)
        data: dict[str, Any] = {
            "boot_seconds": windows_boot_seconds() if IS_WINDOWS else None,
            "uptime_days": round((datetime.now(timezone.utc) - boot).total_seconds() / 86400, 1),
            "last_boot": boot.isoformat(),
            "cpu_score_mbps": cpu_benchmark(),
            "ram_mbps": ram_benchmark(),
        }
        data.update(disk_benchmark())
        return data


class SpeedTestCollector(Collector):
    """Internet download/upload speed (optional; uses ~50-100 MB of data)."""

    name = "speedtest"
    label = "Internet speed test"
    timeout = 90
    optional = True

    def collect(self) -> dict[str, Any]:
        try:
            import speedtest  # type: ignore
        except ImportError as exc:
            raise NotAvailable("speedtest-cli is not installed") from exc
        st = speedtest.Speedtest(secure=True)
        st.get_best_server()
        down = st.download() / 1e6
        up = st.upload() / 1e6
        return {"download_mbps": round(down, 1), "upload_mbps": round(up, 1), "server": st.results.server.get("sponsor"),
                "ping_ms": round(st.results.ping, 1)}
