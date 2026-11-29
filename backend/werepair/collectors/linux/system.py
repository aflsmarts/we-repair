"""Linux collectors (development / future support). They fill the same schema as Windows where
they can and report "Not available" otherwise. macOS collectors can follow the same pattern."""
from __future__ import annotations

import getpass
import os
import platform
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

from werepair.collectors.base import Collector, NotAvailable

LINUX = frozenset({"linux"})


def _run(cmd: list[str], timeout: float = 15) -> str:
    if not shutil.which(cmd[0]):
        raise NotAvailable(f"{cmd[0]} is not installed")
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout


class LinuxOsCollector(Collector):
    name = "os"
    label = "Operating system"
    platforms = LINUX

    def collect(self) -> dict[str, Any]:
        try:
            rel = platform.freedesktop_os_release()
        except OSError:
            rel = {}
        boot = datetime.fromtimestamp(psutil.boot_time(), tz=timezone.utc)
        return {
            "name": rel.get("PRETTY_NAME") or f"Linux {platform.release()}",
            "version": platform.release(),
            "build": rel.get("VERSION_ID"),
            "display_version": rel.get("VERSION_CODENAME"),
            "architecture": platform.machine(),
            "hostname": platform.node(),
            "username": getpass.getuser(),
            "install_date": None,
            "uptime_days": round((datetime.now(timezone.utc) - boot).total_seconds() / 86400, 1),
            "pending_reboot": Path("/var/run/reboot-required").exists(),
            "last_update_days": None,
            "supported": None,
            "end_of_support": None,
        }


class LinuxBoardCollector(Collector):
    name = "board"
    label = "Motherboard & BIOS"
    platforms = LINUX

    def collect(self) -> dict[str, Any]:
        base = Path("/sys/class/dmi/id")
        if not base.exists():
            raise NotAvailable("DMI information is not exposed on this system")

        def rd(n: str) -> str | None:
            try:
                return (base / n).read_text().strip() or None
            except OSError:
                return None
        bios_date = rd("bios_date")
        age = None
        if bios_date:
            try:
                age = (datetime.now() - datetime.strptime(bios_date, "%m/%d/%Y")).days
            except ValueError:
                pass
        return {
            "system_manufacturer": rd("sys_vendor"), "system_model": rd("product_name"),
            "is_laptop": rd("chassis_type") in {"8", "9", "10", "14"},
            "board_manufacturer": rd("board_vendor"), "board_product": rd("board_name"), "board_serial": None,
            "bios_vendor": rd("bios_vendor"), "bios_version": rd("bios_version"), "bios_date": bios_date,
            "bios_age_days": age, "bios_serial": None,
        }


class LinuxGpuCollector(Collector):
    name = "gpu"
    label = "Graphics"
    platforms = LINUX

    def collect(self) -> dict[str, Any]:
        out = _run(["lspci"])
        gpus = []
        for line in out.splitlines():
            if re.search(r"VGA|3D controller|Display controller", line):
                name = line.split(": ", 1)[-1]
                vendor = next((v for v in ("nvidia", "amd", "intel") if v in name.lower()), None)
                gpus.append({"name": name, "vendor": vendor, "driver_version": None, "driver_date": None,
                             "driver_age_days": None, "memory_mb": None, "resolution": None, "refresh_hz": None,
                             "status": "OK", "is_basic_driver": False, "temperature_c": None, "driver_page": None})
        if not gpus:
            raise NotAvailable("No GPU found")
        return {"gpus": gpus, "count": len(gpus)}


class LinuxServicesCollector(Collector):
    name = "services"
    label = "System services"
    platforms = LINUX

    def collect(self) -> dict[str, Any]:
        out = _run(["systemctl", "--failed", "--plain", "--no-legend", "--no-pager"])
        failed = []
        for line in out.splitlines():
            parts = line.split(None, 4)
            if parts:
                failed.append({"name": parts[0], "display_name": parts[4] if len(parts) > 4 else parts[0],
                               "state": "failed", "start_mode": "Auto", "exit_code": None})
        return {"failed": failed, "failed_count": len(failed)}


class LinuxStartupCollector(Collector):
    name = "startup"
    label = "Startup programs"
    platforms = LINUX

    def collect(self) -> dict[str, Any]:
        items = []
        for d in (Path.home() / ".config/autostart", Path("/etc/xdg/autostart")):
            for f in sorted(d.glob("*.desktop")) if d.exists() else []:
                text = f.read_text(errors="ignore")
                name = re.search(r"^Name=(.+)$", text, re.M)
                cmd = re.search(r"^Exec=(.+)$", text, re.M)
                hidden = re.search(r"^(Hidden|X-GNOME-Autostart-enabled)=(true|false)$", text, re.M)
                enabled = not (hidden and ((hidden.group(1) == "Hidden") == (hidden.group(2) == "true")))
                items.append({"name": name.group(1) if name else f.stem, "command": cmd.group(1) if cmd else "",
                              "scope": "user" if str(d).startswith(str(Path.home())) else "system",
                              "enabled": enabled, "requires_admin": not str(d).startswith(str(Path.home()))})
        return {"items": items, "enabled_count": sum(1 for i in items if i["enabled"]), "total_count": len(items)}


class LinuxAppsCollector(Collector):
    name = "apps"
    label = "Installed apps"
    platforms = LINUX

    def collect(self) -> dict[str, Any]:
        if shutil.which("dpkg-query"):
            out = _run(["dpkg-query", "-W", "-f=${Package}\t${Version}\n"])
        elif shutil.which("rpm"):
            out = _run(["rpm", "-qa", "--qf", "%{NAME}\t%{VERSION}\n"])
        else:
            raise NotAvailable("No supported package manager found")
        apps = [{"name": n, "version": v, "publisher": None, "size_mb": None}
                for n, _, v in (line.partition("\t") for line in out.splitlines() if line)]
        return {"installed": apps[:500], "count": len(apps)}


class LinuxPowerCollector(Collector):
    name = "power"
    label = "Power profile"
    platforms = LINUX

    def collect(self) -> dict[str, Any]:
        prof = _run(["powerprofilesctl", "get"]).strip()
        bat = psutil.sensors_battery()
        return {"plans": [], "plan_guid": None, "plan_name": prof,
                "plan_kind": {"power-saver": "Power saver", "balanced": "Balanced",
                              "performance": "High performance"}.get(prof, "Custom"),
                "is_laptop": bat is not None, "on_ac": bat.power_plugged if bat else True}


class LinuxSecurityCollector(Collector):
    name = "security"
    label = "Firewall"
    platforms = LINUX

    def collect(self) -> dict[str, Any]:
        if not shutil.which("systemctl"):
            raise NotAvailable("systemd not present")
        states = {}
        for svc in ("ufw", "firewalld", "nftables"):
            r = subprocess.run(["systemctl", "is-active", svc], capture_output=True, text=True, timeout=5)
            states[svc] = r.stdout.strip() == "active"
        on = any(states.values())
        return {"antivirus": [], "antivirus_active": None, "antivirus_up_to_date": None, "defender_realtime": None,
                "defender_signature_age_days": None, "tamper_protection": None,
                "firewall": {"host": on}, "firewall_all_on": on, "firewall_off_profiles": [] if on else ["host"],
                "uac_enabled": None, "secure_boot": None, "tpm_present": Path("/sys/class/tpm/tpm0").exists() or None,
                "tpm_version": None}


class LinuxEventsCollector(Collector):
    name = "events"
    label = "System journal"
    platforms = LINUX

    def collect(self) -> dict[str, Any]:
        out = _run(["journalctl", "-p", "3", "--since", "-7d", "--no-pager", "-o", "short-iso", "-q"], timeout=20)
        lines = [line for line in out.splitlines() if line.strip()]
        if not lines and os.geteuid() != 0:
            raise NotAvailable("Journal not readable without elevated rights")
        crashes = sum(1 for line in lines if re.search(r"segfault|core dumped", line))
        return {"bsod_30d": 0, "unexpected_shutdowns_30d": 0, "app_crashes_7d": crashes, "app_hangs_7d": 0,
                "disk_errors_30d": sum(1 for line in lines if re.search(r"I/O error|ata\d+.*error", line)),
                "whea_errors_30d": sum(1 for line in lines if "mce" in line.lower()), "whea_memory_30d": 0,
                "display_driver_resets_30d": 0, "service_failures_7d": 0,
                "recent": [{"time": line[:25], "source": "journal", "id": None, "level": "Error", "message": line[26:266]}
                           for line in lines[-15:]]}
