"""Windows software collectors: OS & updates, drivers, startup, apps, services, power plan."""
from __future__ import annotations

import getpass
import platform
import re
import subprocess
from datetime import date, datetime, timezone
from typing import Any

from werepair.collectors.base import Collector
from werepair.collectors.windows.ps import age_days, as_list, cim, parse_ps_date, run_ps, run_ps_json

# Consumer (Home/Pro) end-of-servicing dates. Enterprise/Education get +12 months.
# Source: Microsoft Lifecycle (learn.microsoft.com/lifecycle). Update when new releases ship.
WINDOWS_EOS: dict[str, date] = {
    "10:22H2": date(2025, 10, 14),
    "11:21H2": date(2023, 10, 10),
    "11:22H2": date(2024, 10, 8),
    "11:23H2": date(2025, 11, 11),
    "11:24H2": date(2026, 10, 13),
    "11:25H2": date(2027, 10, 12),
}


def support_status(caption: str, display_version: str | None, today: date | None = None) -> dict[str, Any]:
    """Return {'supported': bool|None, 'end_of_support': iso date|None} for a Windows release."""
    today = today or date.today()
    major = "11" if "Windows 11" in caption else "10" if "Windows 10" in caption else None
    if not major:
        return {"supported": None, "end_of_support": None}
    key = f"{major}:{(display_version or '').upper()}"
    eos = WINDOWS_EOS.get(key)
    if major == "10":  # every Windows 10 release is out of mainstream support now
        eos = eos or WINDOWS_EOS["10:22H2"]
    if eos and any(e in caption for e in ("Enterprise", "Education")) and major == "11":
        eos = eos.replace(year=eos.year + 1)
    if eos is None:
        return {"supported": None, "end_of_support": None}
    return {"supported": today <= eos, "end_of_support": eos.isoformat()}


PENDING_REBOOT_PS = r"""
$p = $false
if (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') { $p = $true }
if (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired') { $p = $true }
$r = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager' -Name PendingFileRenameOperations -ErrorAction SilentlyContinue
if ($r) { $p = $true }
$p
"""


def parse_os(os_row: dict[str, Any], display_version: str | None, last_hotfix: Any, pending_reboot: bool | None,
             today: date | None = None) -> dict[str, Any]:
    caption = (os_row.get("Caption") or "").strip()
    boot = parse_ps_date(os_row.get("LastBootUpTime"))
    data = {
        "name": caption or None,
        "version": os_row.get("Version"),
        "build": os_row.get("BuildNumber"),
        "display_version": display_version,
        "architecture": os_row.get("OSArchitecture"),
        "hostname": os_row.get("CSName") or platform.node(),
        "username": getpass.getuser(),
        "install_date": (d.date().isoformat() if (d := parse_ps_date(os_row.get("InstallDate"))) else None),
        "uptime_days": round((datetime.now(timezone.utc) - boot).total_seconds() / 86400, 1) if boot else None,
        "pending_reboot": pending_reboot,
        "last_update_days": age_days(last_hotfix),
    }
    data.update(support_status(caption, display_version, today))
    return data


class WindowsOsCollector(Collector):
    name = "os"
    label = "Windows version"
    platforms = frozenset({"windows"})

    def collect(self) -> dict[str, Any]:
        os_row = cim("Win32_OperatingSystem", ["Caption", "Version", "BuildNumber", "OSArchitecture", "CSName",
                                               "InstallDate", "LastBootUpTime"])[0]
        try:
            dv = run_ps("(Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion').DisplayVersion",
                        timeout=10).strip() or None
        except Exception:  # noqa: BLE001
            dv = None
        try:
            hotfix = run_ps_json("Get-HotFix | Where-Object InstalledOn | Sort-Object InstalledOn -Descending | "
                                 "Select-Object -First 1 -ExpandProperty InstalledOn")
        except Exception:  # noqa: BLE001
            hotfix = None
        try:
            pending = run_ps(PENDING_REBOOT_PS, timeout=10).strip().lower() == "true"
        except Exception:  # noqa: BLE001
            pending = None
        return parse_os(os_row, dv, hotfix, pending)


UPDATES_PS = r"""
$s = New-Object -ComObject Microsoft.Update.Session
$r = $s.CreateUpdateSearcher().Search("IsInstalled=0 and IsHidden=0 and Type='Software'")
$r.Updates | ForEach-Object { [pscustomobject]@{ Title = $_.Title; Severity = $_.MsrcSeverity;
  Kb = ($_.KBArticleIDs -join ','); Driver = ($_.Type -eq 2) } }
"""


def parse_updates(rows: list[dict[str, Any]]) -> dict[str, Any]:
    updates = [{"title": r.get("Title"), "severity": r.get("Severity"), "kb": r.get("Kb")} for r in rows]
    security = sum(1 for u in updates if (u["severity"] or "") in ("Critical", "Important"))
    return {"pending_count": len(updates), "pending_security_count": security, "pending": updates[:30]}


class WindowsUpdatesCollector(Collector):
    """Queries Windows Update via COM. Can take a minute, so it has its own long timeout."""

    name = "updates"
    label = "Windows Update"
    platforms = frozenset({"windows"})
    timeout = 150

    def collect(self) -> dict[str, Any]:
        return parse_updates(as_list(run_ps_json(UPDATES_PS, timeout=140)))


# Inbox drivers are dated 2006-06-21 by design; only third-party drivers are age-checked.
DRIVER_CLASSES = ("DISPLAY", "NET", "MEDIA", "BLUETOOTH", "SCSIADAPTER", "HDC", "SYSTEM")
CM_ERRORS = {1: "Not configured", 10: "Cannot start", 18: "Reinstall drivers", 22: "Disabled",
             24: "Not present / missing driver", 28: "Drivers not installed", 31: "Not working properly",
             43: "Stopped after reporting problems", 45: "Not connected", 52: "Unsigned driver"}


def parse_drivers(problem: list[dict[str, Any]], signed: list[dict[str, Any]]) -> dict[str, Any]:
    problems = []
    for p in problem:
        code = int(p.get("ConfigManagerErrorCode") or 0)
        if code in (0, 22, 45):  # disabled by user / unplugged are not faults
            continue
        problems.append({"name": p.get("Name") or p.get("PNPDeviceID"), "error_code": code,
                         "error": CM_ERRORS.get(code, f"Code {code}"), "device_class": p.get("PNPClass")})
    old = []
    for d in signed:
        if (d.get("DeviceClass") or "").upper() not in DRIVER_CLASSES:
            continue
        if (d.get("DriverProviderName") or "").lower().startswith("microsoft"):
            continue
        age = age_days(d.get("DriverDate"))
        if age is not None:
            old.append({"device": d.get("DeviceName"), "provider": d.get("DriverProviderName"),
                        "version": d.get("DriverVersion"), "age_days": age, "device_class": d.get("DeviceClass")})
    old.sort(key=lambda x: x["age_days"], reverse=True)
    return {"problem_devices": problems, "problem_count": len(problems),
            "third_party_drivers": old[:40], "old_driver_count": sum(1 for d in old if d["age_days"] > 3 * 365)}


class WindowsDriversCollector(Collector):
    name = "drivers"
    label = "Device drivers"
    platforms = frozenset({"windows"})
    timeout = 60

    def collect(self) -> dict[str, Any]:
        problem = cim("Win32_PnPEntity", ["Name", "PNPDeviceID", "PNPClass", "ConfigManagerErrorCode"],
                      where="ConfigManagerErrorCode <> 0")
        signed = cim("Win32_PnPSignedDriver", ["DeviceName", "DeviceClass", "DriverVersion", "DriverDate",
                                                "DriverProviderName"], timeout=55)
        return parse_drivers(problem, signed)


STARTUP_PS = r"""
$skip = @('PSPath','PSParentPath','PSChildName','PSDrive','PSProvider')
$base = 'Software\Microsoft\Windows\CurrentVersion'
$sets = @(
  @{Scope='HKCU';   Run="HKCU:\$base\Run"; Approved="HKCU:\$base\Explorer\StartupApproved\Run"},
  @{Scope='HKLM';   Run="HKLM:\$base\Run"; Approved="HKLM:\$base\Explorer\StartupApproved\Run"},
  @{Scope='HKLM32'; Run="HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"; Approved="HKLM:\$base\Explorer\StartupApproved\Run32"}
)
$res = @()
foreach ($s in $sets) {
  $p = Get-ItemProperty -Path $s.Run -ErrorAction SilentlyContinue
  if (-not $p) { continue }
  $a = Get-ItemProperty -Path $s.Approved -ErrorAction SilentlyContinue
  foreach ($prop in $p.PSObject.Properties) {
    if ($skip -contains $prop.Name) { continue }
    $en = $true
    if ($a -and $a.PSObject.Properties[$prop.Name]) { if (($a.($prop.Name))[0] % 2 -eq 1) { $en = $false } }
    $res += [pscustomobject]@{ Name=$prop.Name; Command=[string]$prop.Value; Scope=$s.Scope; Enabled=$en }
  }
}
$folders = @(
  @{Scope='StartupUser';   Path=[Environment]::GetFolderPath('Startup');       Approved="HKCU:\$base\Explorer\StartupApproved\StartupFolder"},
  @{Scope='StartupCommon'; Path=[Environment]::GetFolderPath('CommonStartup'); Approved="HKLM:\$base\Explorer\StartupApproved\StartupFolder"}
)
foreach ($f in $folders) {
  $a = Get-ItemProperty -Path $f.Approved -ErrorAction SilentlyContinue
  Get-ChildItem -Path $f.Path -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne 'desktop.ini' } | ForEach-Object {
    $en = $true
    if ($a -and $a.PSObject.Properties[$_.Name]) { if (($a.($_.Name))[0] % 2 -eq 1) { $en = $false } }
    $res += [pscustomobject]@{ Name=$_.Name; Command=$_.FullName; Scope=$f.Scope; Enabled=$en }
  }
}
$res
"""


def parse_startup(rows: list[dict[str, Any]]) -> dict[str, Any]:
    items = [{"name": r.get("Name"), "command": r.get("Command"), "scope": r.get("Scope"),
              "enabled": bool(r.get("Enabled")), "requires_admin": str(r.get("Scope", "")).startswith(("HKLM", "StartupCommon"))}
             for r in rows]
    return {"items": items, "enabled_count": sum(1 for i in items if i["enabled"]), "total_count": len(items)}


class WindowsStartupCollector(Collector):
    name = "startup"
    label = "Startup programs"
    platforms = frozenset({"windows"})

    def collect(self) -> dict[str, Any]:
        return parse_startup(as_list(run_ps_json(STARTUP_PS)))


APPS_PS = r"""
$paths = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
         'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
         'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*'
Get-ItemProperty $paths -ErrorAction SilentlyContinue |
  Where-Object { $_.DisplayName -and -not $_.SystemComponent -and -not $_.ParentKeyName } |
  Select-Object DisplayName, DisplayVersion, Publisher, InstallDate, EstimatedSize
"""


def parse_apps(rows: list[dict[str, Any]]) -> dict[str, Any]:
    seen: dict[str, dict[str, Any]] = {}
    for r in rows:
        name = (r.get("DisplayName") or "").strip()
        if name and name not in seen:
            seen[name] = {"name": name, "version": r.get("DisplayVersion"), "publisher": r.get("Publisher"),
                          "size_mb": round((r.get("EstimatedSize") or 0) / 1024, 1) or None}
    apps = sorted(seen.values(), key=lambda a: a["name"].lower())
    return {"installed": apps, "count": len(apps)}


class WindowsAppsCollector(Collector):
    name = "apps"
    label = "Installed apps"
    platforms = frozenset({"windows"})

    def collect(self) -> dict[str, Any]:
        return parse_apps(as_list(run_ps_json(APPS_PS)))


# Auto-start services that commonly stop on their own (trigger/delayed start) and are not faults.
BENIGN_STOPPED = {"gupdate", "gupdatem", "edgeupdate", "edgeupdatem", "sppsvc", "remoteregistry", "mapsbroker",
                  "tiledatamodelsvc", "wbiosrvc", "clr_optimization", "sysmain", "cdpsvc", "onesyncsvc",
                  "brokerinfrastructure", "wuauserv", "bits", "usosvc", "trustedinstaller", "msiserver",
                  "googleupdaterservice", "googleupdaterinternalservice"}


def parse_services(rows: list[dict[str, Any]]) -> dict[str, Any]:
    failed = []
    for r in rows:
        name = str(r.get("Name") or "")
        base = name.split("_")[0].lower()
        exit_code = int(r.get("ExitCode") or 0)
        if base in BENIGN_STOPPED or name.lower().startswith("clr_optimization") or exit_code in (0, 1077):
            continue
        failed.append({"name": name, "display_name": r.get("DisplayName"), "state": r.get("State"),
                       "start_mode": r.get("StartMode"), "exit_code": exit_code})
    return {"failed": failed, "failed_count": len(failed)}


class WindowsServicesCollector(Collector):
    name = "services"
    label = "Windows services"
    platforms = frozenset({"windows"})

    def collect(self) -> dict[str, Any]:
        rows = cim("Win32_Service", ["Name", "DisplayName", "State", "StartMode", "ExitCode"],
                   where="StartMode='Auto' AND State<>'Running'")
        return parse_services(rows)


KNOWN_PLANS = {
    "381b4222-f694-41f0-9685-ff5bb260df2e": "Balanced",
    "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "High performance",
    "a1841308-3541-4fab-bc81-f71556f20b4a": "Power saver",
    "e9a42b02-d5df-448d-aa00-03f14749eb61": "Ultimate Performance",
}
_SCHEME_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\s+\((.+?)\)(\s*\*)?", re.I)


def parse_powercfg_list(text: str) -> dict[str, Any]:
    """Parse ``powercfg /list``; the active scheme is marked with '*'."""
    plans = []
    active = None
    for m in _SCHEME_RE.finditer(text):
        guid = m.group(1).lower()
        plan = {"guid": guid, "name": m.group(2).strip(), "active": bool(m.group(3))}
        plans.append(plan)
        if plan["active"]:
            active = plan
    return {"plans": plans, "plan_guid": active["guid"] if active else None,
            "plan_name": active["name"] if active else None,
            "plan_kind": KNOWN_PLANS.get(active["guid"], "Custom") if active else None}


class WindowsPowerCollector(Collector):
    name = "power"
    label = "Power plan"
    platforms = frozenset({"windows"})

    def collect(self) -> dict[str, Any]:
        out = subprocess.run(["powercfg", "/list"], capture_output=True, text=True, timeout=15,
                             creationflags=0x08000000).stdout
        data = parse_powercfg_list(out)
        import psutil
        bat = psutil.sensors_battery()
        system = (cim("Win32_ComputerSystem", ["PCSystemType"]) or [{}])[0]
        data["is_laptop"] = system.get("PCSystemType") == 2 or bat is not None
        data["on_ac"] = bat.power_plugged if bat else True
        return data
