"""Choose the collectors for the current platform (or the demo data set)."""
from __future__ import annotations

import json
import os
import time
from typing import Any

from werepair.collectors.base import Collector, NotAvailable
from werepair.collectors.common.battery import BatteryCollector
from werepair.collectors.common.cpu import CpuCollector
from werepair.collectors.common.memory import MemoryCollector
from werepair.collectors.common.network import NetworkCollector
from werepair.collectors.common.perf import PerformanceCollector, SpeedTestCollector
from werepair.collectors.common.processes import ProcessCollector
from werepair.collectors.common.storage import StorageCollector
from werepair.core.platform import platform_key, resource_path


def _windows() -> list[Collector]:
    from werepair.collectors.windows.hardware import WindowsBoardCollector, WindowsDevicesCollector, WindowsGpuCollector
    from werepair.collectors.windows.security import WindowsEventsCollector, WindowsSecurityCollector
    from werepair.collectors.windows.system import (WindowsAppsCollector, WindowsDriversCollector, WindowsOsCollector,
                                                    WindowsPowerCollector, WindowsServicesCollector,
                                                    WindowsStartupCollector, WindowsUpdatesCollector)
    return [CpuCollector(), MemoryCollector(), StorageCollector(), WindowsGpuCollector(), BatteryCollector(),
            WindowsBoardCollector(), NetworkCollector(), WindowsDevicesCollector(), WindowsOsCollector(),
            WindowsUpdatesCollector(), WindowsDriversCollector(), WindowsStartupCollector(), ProcessCollector(),
            WindowsAppsCollector(), WindowsSecurityCollector(), WindowsEventsCollector(), WindowsServicesCollector(),
            WindowsPowerCollector(), PerformanceCollector()]


def _linux() -> list[Collector]:
    from werepair.collectors.linux.system import (LinuxAppsCollector, LinuxBoardCollector, LinuxEventsCollector,
                                                  LinuxGpuCollector, LinuxOsCollector, LinuxPowerCollector,
                                                  LinuxSecurityCollector, LinuxServicesCollector, LinuxStartupCollector)
    return [CpuCollector(), MemoryCollector(), StorageCollector(), LinuxGpuCollector(), BatteryCollector(),
            LinuxBoardCollector(), NetworkCollector(), LinuxOsCollector(), LinuxStartupCollector(), ProcessCollector(),
            LinuxAppsCollector(), LinuxSecurityCollector(), LinuxEventsCollector(), LinuxServicesCollector(),
            LinuxPowerCollector(), PerformanceCollector()]


class DemoCollector(Collector):
    """Replays one section of the bundled sample Windows scan (used by --demo and tests)."""

    def __init__(self, name: str, label: str, payload: dict[str, Any], delay: float = 0.15) -> None:
        self.name, self.label, self._payload, self._delay = name, label, payload, delay

    def collect(self) -> dict[str, Any]:
        time.sleep(self._delay)
        if self._payload.get("status") == "unavailable":
            raise NotAvailable(self._payload.get("error") or "Not available")
        return dict(self._payload.get("data", {}))


def demo_scan_data() -> dict[str, Any]:
    with open(resource_path("demo", "demo_scan.json"), encoding="utf-8") as fh:
        return json.load(fh)


def demo_collectors(delay: float | None = None) -> list[Collector]:
    """Demo collectors pause briefly so the progress bar is visible (WEREPAIR_DEMO_DELAY seconds)."""
    if delay is None:
        delay = float(os.environ.get("WEREPAIR_DEMO_DELAY", "0.6"))
    sections = demo_scan_data()["sections"]
    return [DemoCollector(k, v.get("label", k), v, delay) for k, v in sections.items()]


def get_collectors(include_benchmarks: bool = True, include_speedtest: bool = False, demo: bool = False,
                   only: set[str] | None = None) -> list[Collector]:
    """Collectors for this OS. ``only`` restricts to named sections (used for quick re-checks)."""
    if demo:
        cols = demo_collectors()
    else:
        cols = _windows() if platform_key() == "windows" else _linux()
        if include_speedtest:
            cols.append(SpeedTestCollector())
    if not include_benchmarks:
        cols = [c for c in cols if c.name != "perf"]
    if only:
        cols = [c for c in cols if c.name in only]
    return cols
