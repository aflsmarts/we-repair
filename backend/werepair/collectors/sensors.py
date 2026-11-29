"""Temperature and performance sensors with per-platform fallbacks.

Windows exposes no reliable temperature API to normal programs. We try, in order:
1. LibreHardwareMonitor / OpenHardwareMonitor WMI namespaces (if the user runs either tool),
2. ``MSAcpi_ThermalZoneTemperature`` (motherboard ACPI zone, needs admin, often missing).
Anything else is reported as ``None`` ("Not available").
"""
from __future__ import annotations

import logging
from typing import Any

import psutil

from werepair.core.platform import IS_WINDOWS

log = logging.getLogger(__name__)

_HWMON_NAMESPACES = ("root/LibreHardwareMonitor", "root/OpenHardwareMonitor")


def parse_hwmon_sensors(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    """Pick CPU and GPU temperatures out of (Libre|Open)HardwareMonitor Sensor rows."""
    cpu: float | None = None
    gpu: float | None = None
    for r in rows:
        if r.get("SensorType") != "Temperature":
            continue
        name = str(r.get("Name", "")).lower()
        parent = str(r.get("Parent", "")).lower()
        value = r.get("Value")
        if value is None:
            continue
        if "cpu" in parent or "intelcpu" in parent or "amdcpu" in parent:
            if any(k in name for k in ("package", "tctl", "tdie")) or cpu is None:
                cpu = float(value)
        elif "gpu" in parent or "gpu" in name:
            gpu = max(gpu or 0.0, float(value))
    return {"cpu": cpu, "gpu": gpu}


def parse_acpi_zones(rows: list[dict[str, Any]]) -> float | None:
    """Convert ACPI thermal zones (tenths of Kelvin) to the hottest value in Celsius."""
    temps = [r["CurrentTemperature"] / 10.0 - 273.15 for r in rows if r.get("CurrentTemperature")]
    temps = [t for t in temps if 0 < t < 130]  # discard garbage some firmwares report
    return round(max(temps), 1) if temps else None


def _windows_hwmon() -> dict[str, float | None]:
    from werepair.collectors.windows.ps import cim
    for ns in _HWMON_NAMESPACES:
        try:
            rows = cim("Sensor", ["Name", "SensorType", "Value", "Parent"], namespace=ns, timeout=10)
            if rows:
                return parse_hwmon_sensors(rows)
        except Exception:  # noqa: BLE001
            continue
    return {"cpu": None, "gpu": None}


def cpu_temperature() -> float | None:
    """Best-effort CPU package temperature in Celsius, or None."""
    try:
        if IS_WINDOWS:
            t = _windows_hwmon()["cpu"]
            if t is not None:
                return round(t, 1)
            from werepair.collectors.windows.ps import cim
            return parse_acpi_zones(cim("MSAcpi_ThermalZoneTemperature", ["CurrentTemperature"],
                                        namespace="root/wmi", timeout=10))
        temps = getattr(psutil, "sensors_temperatures", lambda: {})() or {}
        for key in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
            entries = temps.get(key)
            if entries:
                pkg = [e.current for e in entries if "package" in (e.label or "").lower() or "tctl" in (e.label or "").lower()]
                return round(pkg[0] if pkg else max(e.current for e in entries), 1)
    except Exception as exc:  # noqa: BLE001
        log.debug("cpu_temperature unavailable: %s", exc)
    return None


def gpu_temperatures() -> list[float]:
    """GPU temperatures via GPUtil (NVIDIA) or hardware monitor WMI."""
    out: list[float] = []
    try:
        import GPUtil  # type: ignore
        out = [float(g.temperature) for g in GPUtil.getGPUs() if g.temperature is not None]
    except Exception:  # noqa: BLE001
        pass
    if not out and IS_WINDOWS:
        t = _windows_hwmon()["gpu"]
        if t is not None:
            out = [t]
    return out


def cpu_performance_percent() -> float | None:
    """Windows '% Processor Performance' counter (below ~60 under load means throttling)."""
    if not IS_WINDOWS:
        return None
    try:
        from werepair.collectors.windows.ps import run_ps
        out = run_ps("(Get-Counter '\\Processor Information(_Total)\\% Processor Performance')"
                     ".CounterSamples[0].CookedValue", timeout=10)
        return round(float(out.strip().replace(",", ".")), 1)
    except Exception:  # noqa: BLE001
        return None
