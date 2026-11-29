"""Storage: volumes and free space, physical disk SMART health, temp-file usage."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import psutil

from werepair.collectors.base import Collector
from werepair.core.platform import IS_WINDOWS

log = logging.getLogger(__name__)
GB = 1024 ** 3
_SKIP_FS = {"squashfs", "tmpfs", "devtmpfs", "overlay", "proc", "sysfs", "cgroup", "cgroup2", "nsfs", "autofs"}


def list_volumes() -> list[dict[str, Any]]:
    """Mounted volumes with free space (skips virtual filesystems and optical drives)."""
    system_root = os.environ.get("SystemDrive", "C:") + "\\" if IS_WINDOWS else "/"
    vols = []
    seen = set()
    for p in psutil.disk_partitions(all=False):
        if p.fstype.lower() in _SKIP_FS or "cdrom" in p.opts or not p.fstype:
            continue
        if p.mountpoint in seen:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except (PermissionError, OSError):
            continue
        seen.add(p.mountpoint)
        vols.append({
            "mount": p.mountpoint,
            "device": p.device,
            "fs": p.fstype,
            "total_gb": round(u.total / GB, 1),
            "free_gb": round(u.free / GB, 1),
            "free_percent": round(100 - u.percent, 1),
            "is_system": p.mountpoint.rstrip("\\/").lower() == system_root.rstrip("\\/").lower()
                         or (not IS_WINDOWS and p.mountpoint == "/"),
        })
    return vols


def parse_smartctl(doc: dict[str, Any]) -> dict[str, Any]:
    """Normalise ``smartctl -a -j`` output for one device."""
    attrs = {a.get("name"): a for a in doc.get("ata_smart_attributes", {}).get("table", [])}

    def raw(name: str) -> int | None:
        a = attrs.get(name)
        return int(a["raw"]["value"]) if a and "raw" in a else None

    nvme = doc.get("nvme_smart_health_information_log") or {}
    rot = doc.get("rotation_rate")
    return {
        "model": doc.get("model_name") or doc.get("model_family"),
        "serial": doc.get("serial_number"),
        "media_type": "HDD" if isinstance(rot, int) and rot > 0 else "SSD",
        "interface": (doc.get("device") or {}).get("protocol"),
        "smart_ok": (doc.get("smart_status") or {}).get("passed"),
        "health": None,
        "temperature_c": (doc.get("temperature") or {}).get("current"),
        "reallocated_sectors": raw("Reallocated_Sector_Ct"),
        "pending_sectors": raw("Current_Pending_Sector"),
        "wear_percent": nvme.get("percentage_used") if nvme else (
            100 - attrs["Wear_Leveling_Count"]["value"] if "Wear_Leveling_Count" in attrs else None),
        "power_on_hours": (doc.get("power_on_time") or {}).get("hours"),
        "media_errors": nvme.get("media_errors"),
    }


def parse_windows_physical(disks: list[dict[str, Any]], counters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalise Get-PhysicalDisk + Get-StorageReliabilityCounter output."""
    by_id = {str(c.get("DeviceId")): c for c in counters}
    media = {3: "HDD", 4: "SSD", 5: "SCM"}
    out = []
    for d in disks:
        c = by_id.get(str(d.get("DeviceId")), {})
        health = d.get("HealthStatus")
        health = {0: "Healthy", 1: "Warning", 2: "Unhealthy"}.get(health, health) if isinstance(health, int) else health
        out.append({
            "model": (d.get("FriendlyName") or d.get("Model") or "").strip() or None,
            "serial": (d.get("SerialNumber") or "").strip() or None,
            "media_type": media.get(d.get("MediaType"), d.get("MediaType") if isinstance(d.get("MediaType"), str) else None),
            "interface": {7: "USB", 8: "RAID", 11: "SATA", 17: "NVMe"}.get(d.get("BusType"), None),
            "smart_ok": None if health is None else str(health) == "Healthy",
            "health": health,
            "temperature_c": c.get("Temperature") or None,
            "reallocated_sectors": None,
            "pending_sectors": None,
            "wear_percent": c.get("Wear"),
            "power_on_hours": c.get("PowerOnHours"),
            "media_errors": (c.get("ReadErrorsUncorrected") or 0) + (c.get("WriteErrorsUncorrected") or 0)
            if c else None,
        })
    return out


def smartctl_disks() -> list[dict[str, Any]] | None:
    """Use smartmontools when it is installed (most detailed source)."""
    exe = shutil.which("smartctl")
    if not exe:
        return None
    try:
        scan = json.loads(subprocess.run([exe, "--scan", "-j"], capture_output=True, text=True, timeout=15).stdout)
        out = []
        for dev in scan.get("devices", []):
            proc = subprocess.run([exe, "-a", "-j", dev["name"]], capture_output=True, text=True, timeout=30)
            out.append(parse_smartctl(json.loads(proc.stdout)))
        return out
    except Exception as exc:  # noqa: BLE001
        log.debug("smartctl failed: %s", exc)
        return None


def physical_disks() -> list[dict[str, Any]]:
    disks = smartctl_disks()
    if disks is not None:
        return disks
    if IS_WINDOWS:
        from werepair.collectors.windows.ps import as_list, run_ps_json
        try:
            pd = as_list(run_ps_json("Get-PhysicalDisk | Select-Object DeviceId,FriendlyName,SerialNumber,"
                                     "MediaType,BusType,HealthStatus"))
            rc = as_list(run_ps_json("Get-PhysicalDisk | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue"
                                     " | Select-Object DeviceId,Temperature,Wear,PowerOnHours,"
                                     "ReadErrorsUncorrected,WriteErrorsUncorrected"))
            return parse_windows_physical(pd, rc)
        except Exception as exc:  # noqa: BLE001
            log.debug("Get-PhysicalDisk failed: %s", exc)
    return []


def dir_size(path: Path, limit_files: int = 200_000) -> int:
    """Total size in bytes of files under *path* (bounded, ignores errors)."""
    total = 0
    count = 0
    for root, _dirs, files in os.walk(path, onerror=lambda e: None):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
            count += 1
            if count >= limit_files:
                return total
    return total


def temp_dirs() -> list[Path]:
    """User-level temporary folders that are safe to clean."""
    dirs = {Path(tempfile.gettempdir())}
    if IS_WINDOWS and os.environ.get("LOCALAPPDATA"):
        dirs.add(Path(os.environ["LOCALAPPDATA"]) / "Temp")
    return [d for d in dirs if d.exists()]


class StorageCollector(Collector):
    name = "storage"
    label = "Storage & SMART"
    timeout = 90

    def collect(self) -> dict[str, Any]:
        temp_bytes = sum(dir_size(d) for d in temp_dirs())
        return {
            "volumes": list_volumes(),
            "physical": physical_disks(),
            "temp_gb": round(temp_bytes / GB, 2),
            "temp_paths": [str(d) for d in temp_dirs()],
        }
