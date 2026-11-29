"""Windows hardware collectors: GPU, motherboard/BIOS, monitors and USB devices."""
from __future__ import annotations

from typing import Any

from werepair.collectors import sensors
from werepair.collectors.base import Collector
from werepair.collectors.windows.ps import age_days, cim, parse_ps_date

BASIC_DRIVER_NAMES = ("microsoft basic display", "microsoft basic render", "standard vga")

VENDOR_DRIVER_PAGES = {
    "nvidia": "https://www.nvidia.com/en-us/drivers/",
    "amd": "https://www.amd.com/en/support/download/drivers.html",
    "advanced micro devices": "https://www.amd.com/en/support/download/drivers.html",
    "intel": "https://www.intel.com/content/www/us/en/support/detect.html",
}


def vendor_of(name: str | None, compat: str | None = None) -> str | None:
    text = f"{name or ''} {compat or ''}".lower()
    for key in ("nvidia", "amd", "radeon", "intel", "qualcomm", "microsoft"):
        if key in text:
            return "amd" if key == "radeon" else key
    return None


def parse_video_controllers(rows: list[dict[str, Any]], temps: list[float] | None = None) -> dict[str, Any]:
    """Normalise Win32_VideoController rows."""
    temps = temps or []
    gpus = []
    for i, r in enumerate(rows):
        name = (r.get("Name") or "").strip()
        vendor = vendor_of(name, r.get("AdapterCompatibility"))
        ram = r.get("AdapterRAM")
        dd = parse_ps_date(r.get("DriverDate"))
        # Inbox Microsoft drivers (basic display, Hyper-V video) carry a fixed 2006 date: not "outdated".
        inbox = vendor == "microsoft" or (dd is not None and dd.year <= 2006)
        gpus.append({
            "name": name or None,
            "vendor": vendor,
            "driver_version": r.get("DriverVersion"),
            "driver_date": dd.date().isoformat() if dd else None,
            "driver_age_days": None if inbox else age_days(r.get("DriverDate")),
            "memory_mb": int(ram) // (1024 * 1024) if ram else None,
            "resolution": (f"{r['CurrentHorizontalResolution']}x{r['CurrentVerticalResolution']}"
                           if r.get("CurrentHorizontalResolution") else None),
            "refresh_hz": r.get("CurrentRefreshRate"),
            "status": r.get("Status"),
            "is_basic_driver": any(b in name.lower() for b in BASIC_DRIVER_NAMES),
            "temperature_c": temps[i] if i < len(temps) else None,
            "driver_page": VENDOR_DRIVER_PAGES.get(vendor or "", None),
        })
    return {"gpus": gpus, "count": len(gpus)}


class WindowsGpuCollector(Collector):
    name = "gpu"
    label = "Graphics"
    platforms = frozenset({"windows"})

    def collect(self) -> dict[str, Any]:
        rows = cim("Win32_VideoController", ["Name", "AdapterCompatibility", "DriverVersion", "DriverDate",
                                             "AdapterRAM", "CurrentHorizontalResolution", "CurrentVerticalResolution",
                                             "CurrentRefreshRate", "Status"])
        return parse_video_controllers(rows, sensors.gpu_temperatures())


def parse_board(board: dict[str, Any], bios: dict[str, Any], system: dict[str, Any]) -> dict[str, Any]:
    release = parse_ps_date(bios.get("ReleaseDate"))
    return {
        "system_manufacturer": system.get("Manufacturer"),
        "system_model": system.get("Model"),
        "is_laptop": system.get("PCSystemType") == 2,
        "board_manufacturer": board.get("Manufacturer"),
        "board_product": board.get("Product"),
        "board_serial": board.get("SerialNumber"),
        "bios_vendor": bios.get("Manufacturer"),
        "bios_version": bios.get("SMBIOSBIOSVersion"),
        "bios_date": release.date().isoformat() if release else None,
        "bios_age_days": age_days(bios.get("ReleaseDate")),
        "bios_serial": bios.get("SerialNumber"),
    }


class WindowsBoardCollector(Collector):
    name = "board"
    label = "Motherboard & BIOS"
    platforms = frozenset({"windows"})

    def collect(self) -> dict[str, Any]:
        board = (cim("Win32_BaseBoard", ["Manufacturer", "Product", "SerialNumber"]) or [{}])[0]
        bios = (cim("Win32_BIOS", ["Manufacturer", "SMBIOSBIOSVersion", "ReleaseDate", "SerialNumber"]) or [{}])[0]
        system = (cim("Win32_ComputerSystem", ["Manufacturer", "Model", "PCSystemType"]) or [{}])[0]
        return parse_board(board, bios, system)


def decode_wmi_string(codes: Any) -> str | None:
    """WmiMonitorID fields are arrays of UTF-16 code units padded with zeros."""
    if not codes:
        return None
    return "".join(chr(c) for c in codes if c).strip() or None


def parse_devices(monitors: list[dict[str, Any]], usb: list[dict[str, Any]]) -> dict[str, Any]:
    mons = [{"name": decode_wmi_string(m.get("UserFriendlyName")) or "Generic monitor",
             "manufacturer": decode_wmi_string(m.get("ManufacturerName")),
             "serial": decode_wmi_string(m.get("SerialNumberID"))} for m in monitors]
    devs = [{"name": u.get("Name"), "status": u.get("Status"), "error_code": u.get("ConfigManagerErrorCode") or 0}
            for u in usb if u.get("Name")]
    return {"monitors": mons, "usb_devices": devs, "usb_problem_count": sum(1 for d in devs if d["error_code"])}


class WindowsDevicesCollector(Collector):
    name = "devices"
    label = "Monitors & USB"
    platforms = frozenset({"windows"})

    def collect(self) -> dict[str, Any]:
        try:
            mons = cim("WmiMonitorID", ["UserFriendlyName", "ManufacturerName", "SerialNumberID"], namespace="root/wmi")
        except Exception:  # noqa: BLE001
            mons = []
        usb = cim("Win32_PnPEntity", ["Name", "Status", "ConfigManagerErrorCode"], where="PNPDeviceID LIKE 'USB%'")
        return parse_devices(mons, usb)
