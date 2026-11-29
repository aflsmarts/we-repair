"""CPU: model, load, frequency, temperature and throttling."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import psutil

from werepair.collectors import sensors
from werepair.collectors.base import Collector


@lru_cache(maxsize=1)
def cpu_model() -> str | None:
    """CPU brand string (py-cpuinfo is slow, so cache it)."""
    try:
        import cpuinfo  # type: ignore
        return cpuinfo.get_cpu_info().get("brand_raw") or None
    except Exception:  # noqa: BLE001
        import platform
        return platform.processor() or None


def detect_throttling(load: float, freq_current: float | None, freq_max: float | None,
                      perf_percent: float | None) -> bool | None:
    """Heuristic: under real load the CPU should run near its rated clock.

    Windows: '% Processor Performance' < 60 while load > 50 %.
    Others:  current frequency < 60 % of max while load > 50 %.
    Returns None when there is not enough data to decide.
    """
    if load < 50:
        return False if (perf_percent is not None or freq_current) else None
    if perf_percent is not None:
        return perf_percent < 60
    if freq_current and freq_max:
        return freq_current < 0.6 * freq_max
    return None


class CpuCollector(Collector):
    name = "cpu"
    label = "Processor"

    def collect(self) -> dict[str, Any]:
        per_core = psutil.cpu_percent(interval=1.0, percpu=True)
        load = sum(per_core) / len(per_core) if per_core else psutil.cpu_percent(interval=None)
        freq = psutil.cpu_freq()
        perf = sensors.cpu_performance_percent()
        cur = round(freq.current) if freq and freq.current else None
        mx = round(freq.max) if freq and freq.max else None
        return {
            "model": cpu_model(),
            "cores_physical": psutil.cpu_count(logical=False),
            "cores_logical": psutil.cpu_count(logical=True),
            "load_percent": round(load, 1),
            "per_core_percent": per_core,
            "freq_current_mhz": cur,
            "freq_max_mhz": mx,
            "performance_percent": perf,
            "temperature_c": sensors.cpu_temperature(),
            "throttled": detect_throttling(load, cur, mx, perf),
        }
