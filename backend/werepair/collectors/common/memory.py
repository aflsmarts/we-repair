"""Memory: usage, swap/pagefile, module speed and hardware errors."""
from __future__ import annotations

from typing import Any

import psutil

from werepair.collectors.base import Collector
from werepair.core.platform import IS_WINDOWS

GB = 1024 ** 3


def parse_memory_modules(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarise Win32_PhysicalMemory rows."""
    modules = []
    for r in rows:
        modules.append({
            "slot": r.get("DeviceLocator"),
            "manufacturer": (r.get("Manufacturer") or "").strip() or None,
            "capacity_gb": round(int(r.get("Capacity") or 0) / GB, 1),
            "speed_mhz": r.get("Speed"),
            "configured_mhz": r.get("ConfiguredClockSpeed"),
            "part_number": (r.get("PartNumber") or "").strip() or None,
        })
    rated = max((m["speed_mhz"] or 0 for m in modules), default=0) or None
    configured = min((m["configured_mhz"] or 0 for m in modules if m["configured_mhz"]), default=0) or None
    return {"modules": modules, "rated_speed_mhz": rated, "speed_mhz": configured, "slots_used": len(modules)}


def parse_pagefile(cs: dict[str, Any], usage: list[dict[str, Any]], os_row: dict[str, Any]) -> dict[str, Any]:
    """Pagefile + commit charge from Win32_ComputerSystem/PageFileUsage/OperatingSystem."""
    total_virtual = int(os_row.get("TotalVirtualMemorySize") or 0)
    free_virtual = int(os_row.get("FreeVirtualMemory") or 0)
    commit = round((1 - free_virtual / total_virtual) * 100, 1) if total_virtual else None
    return {
        "pagefile_auto_managed": cs.get("AutomaticManagedPagefile"),
        "pagefile_enabled": bool(usage) or bool(cs.get("AutomaticManagedPagefile")),
        "pagefile_size_mb": sum(int(u.get("AllocatedBaseSize") or 0) for u in usage) or None,
        "commit_percent": commit,
    }


class MemoryCollector(Collector):
    name = "memory"
    label = "Memory"

    def collect(self) -> dict[str, Any]:
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        data: dict[str, Any] = {
            "total_gb": round(vm.total / GB, 1),
            "available_gb": round(vm.available / GB, 1),
            "used_percent": round(vm.percent, 1),
            "swap_total_gb": round(sw.total / GB, 1),
            "swap_used_percent": round(sw.percent, 1),
            "speed_mhz": None,
            "rated_speed_mhz": None,
            "modules": [],
            "pagefile_enabled": sw.total > 0,
            "pagefile_auto_managed": None,
            "commit_percent": None,
        }
        if IS_WINDOWS:
            from werepair.collectors.windows.ps import cim
            try:
                data.update(parse_memory_modules(cim("Win32_PhysicalMemory",
                    ["DeviceLocator", "Manufacturer", "Capacity", "Speed", "ConfiguredClockSpeed", "PartNumber"])))
            except Exception:  # noqa: BLE001
                pass
            try:
                cs = cim("Win32_ComputerSystem", ["AutomaticManagedPagefile"])[0]
                usage = cim("Win32_PageFileUsage", ["Name", "AllocatedBaseSize", "CurrentUsage"])
                os_row = cim("Win32_OperatingSystem", ["TotalVirtualMemorySize", "FreeVirtualMemory"])[0]
                data.update(parse_pagefile(cs, usage, os_row))
            except Exception:  # noqa: BLE001
                pass
        return data
