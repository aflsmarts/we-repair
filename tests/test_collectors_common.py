"""Cross-platform collectors with psutil mocked."""
from __future__ import annotations

import time
from collections import namedtuple

from werepair.collectors import base
from werepair.collectors.base import Collector, NotAvailable, run_collectors
from werepair.collectors.common import cpu, memory, perf, storage
from werepair.collectors.registry import demo_collectors, get_collectors

VM = namedtuple("VM", "total available percent used")
SW = namedtuple("SW", "total percent")


def test_memory_collector(monkeypatch):
    monkeypatch.setattr(memory.psutil, "virtual_memory", lambda: VM(16 * 1024**3, 2 * 1024**3, 87.5, 14 * 1024**3))
    monkeypatch.setattr(memory.psutil, "swap_memory", lambda: SW(0, 0.0))
    monkeypatch.setattr(memory, "IS_WINDOWS", False)
    res = memory.MemoryCollector().run()
    assert res.data["total_gb"] == 16.0 and res.data["used_percent"] == 87.5
    assert res.data["pagefile_enabled"] is False
    assert res.status.value == "partial"         # speed etc. are "Not available" off Windows


def test_cpu_collector(monkeypatch):
    F = namedtuple("F", "current min max")
    monkeypatch.setattr(cpu.psutil, "cpu_percent", lambda interval=None, percpu=False: [90.0, 80.0] if percpu else 85.0)
    monkeypatch.setattr(cpu.psutil, "cpu_freq", lambda: F(1200.0, 800.0, 3600.0))
    monkeypatch.setattr(cpu.sensors, "cpu_temperature", lambda: 91.0)
    monkeypatch.setattr(cpu.sensors, "cpu_performance_percent", lambda: None)
    d = cpu.CpuCollector().run().data
    assert d["load_percent"] == 85.0 and d["temperature_c"] == 91.0 and d["throttled"] is True


def test_throttle_heuristic():
    assert cpu.detect_throttling(20, 1000, 3000, None) is False
    assert cpu.detect_throttling(80, None, None, 45.0) is True
    assert cpu.detect_throttling(80, None, None, 110.0) is False
    assert cpu.detect_throttling(80, None, None, None) is None


def test_storage_volumes(monkeypatch):
    monkeypatch.setattr(storage, "IS_WINDOWS", False)   # POSIX mount points in this test
    P = namedtuple("P", "device mountpoint fstype opts")
    U = namedtuple("U", "total used free percent")
    monkeypatch.setattr(storage.psutil, "disk_partitions", lambda all=False: [
        P("/dev/sda1", "/", "ext4", "rw"), P("tmpfs", "/run", "tmpfs", "rw"), P("/dev/sr0", "/media/cd", "iso9660", "ro,cdrom")])
    monkeypatch.setattr(storage.psutil, "disk_usage", lambda m: U(100 * 1024**3, 96 * 1024**3, 4 * 1024**3, 96.0))
    vols = storage.list_volumes()
    assert len(vols) == 1 and vols[0]["free_percent"] == 4.0 and vols[0]["is_system"] is True


def test_dir_size(tmp_path):
    (tmp_path / "a").write_bytes(b"x" * 1000)
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b").write_bytes(b"y" * 500)
    assert storage.dir_size(tmp_path) == 1500


def test_benchmarks_run_quickly():
    assert perf.cpu_benchmark(0.1) > 0
    d = perf.disk_benchmark(8)
    assert d["disk_write_mbps"] > 0 and d["disk_read_mbps"] > 0


class Slow(Collector):
    name, label, timeout = "slow", "Slow", 0.2

    def collect(self):
        time.sleep(2)
        return {}


class Missing(Collector):
    name, label = "missing", "Missing sensor"

    def collect(self):
        raise NotAvailable("No sensor")


def test_runner_handles_timeouts_and_unavailable():
    events = []
    start = time.time()
    res = run_collectors([Slow(), Missing()], lambda e, n, d, t, r: events.append((e, n)))
    assert time.time() - start < 1.5                       # did not wait for the hung collector
    assert res["slow"].status.value == "error" and "Timed out" in res["slow"].error
    assert res["missing"].status.value == "unavailable" and res["missing"].error == "No sensor"
    assert ("done", "slow") in events and ("start", "missing") in events
    assert base._has_missing({"a": None}) and not base._has_missing({"a": 1})


def test_registry_platform_and_demo():
    names = [c.name for c in get_collectors(include_benchmarks=False)]
    assert "cpu" in names and "perf" not in names
    demo = demo_collectors(delay=0)
    assert {c.name for c in demo} >= {"cpu", "security", "startup", "updates"}
    assert all(c.run().status.value in ("ok", "partial") for c in demo)
