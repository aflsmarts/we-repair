"""Battery: charge, design vs. full capacity (wear) and cycle count."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import psutil

from werepair.collectors.base import Collector, NotAvailable
from werepair.core.platform import IS_LINUX, IS_WINDOWS


def wear_percent(design: float | None, full: float | None) -> float | None:
    if not design or not full or design <= 0:
        return None
    return round(max(0.0, (1 - full / design) * 100), 1)


def parse_windows_battery(static: list[dict[str, Any]], full: list[dict[str, Any]],
                          cycles: list[dict[str, Any]]) -> dict[str, Any]:
    """Combine root/wmi BatteryStaticData, BatteryFullChargedCapacity and BatteryCycleCount."""
    design = sum(int(r.get("DesignedCapacity") or 0) for r in static) or None
    fullc = sum(int(r.get("FullChargedCapacity") or 0) for r in full) or None
    cyc = max((int(r.get("CycleCount") or 0) for r in cycles), default=0) or None
    return {"design_capacity_mwh": design, "full_capacity_mwh": fullc, "wear_percent": wear_percent(design, fullc),
            "cycle_count": cyc}


def _linux_battery() -> dict[str, Any]:
    for bat in sorted(Path("/sys/class/power_supply").glob("BAT*")):
        def rd(n: str) -> float | None:
            try:
                return float((bat / n).read_text().strip())  # noqa: B023 - used within this iteration
            except (OSError, ValueError):
                return None
        design = rd("energy_full_design") or rd("charge_full_design")
        full = rd("energy_full") or rd("charge_full")
        cyc = rd("cycle_count")
        return {"design_capacity_mwh": design and round(design / 1000), "full_capacity_mwh": full and round(full / 1000),
                "wear_percent": wear_percent(design, full), "cycle_count": int(cyc) if cyc else None}
    return {}


class BatteryCollector(Collector):
    name = "battery"
    label = "Battery"

    def collect(self) -> dict[str, Any]:
        b = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        if b is None:
            raise NotAvailable("No battery detected (desktop PC)")
        data: dict[str, Any] = {
            "present": True,
            "percent": round(b.percent, 0),
            "plugged": b.power_plugged,
            "design_capacity_mwh": None, "full_capacity_mwh": None, "wear_percent": None, "cycle_count": None,
        }
        if IS_WINDOWS:
            from werepair.collectors.windows.ps import cim
            try:
                data.update(parse_windows_battery(
                    cim("BatteryStaticData", ["DesignedCapacity"], namespace="root/wmi"),
                    cim("BatteryFullChargedCapacity", ["FullChargedCapacity"], namespace="root/wmi"),
                    cim("BatteryCycleCount", ["CycleCount"], namespace="root/wmi")))
            except Exception:  # noqa: BLE001
                pass
        elif IS_LINUX:
            data.update(_linux_battery())
        return data
