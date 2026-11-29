"""Concrete fix executors."""
from __future__ import annotations

import os
import re
import struct
import sys
import time
from pathlib import Path
from typing import Any

from werepair.collectors.common.storage import temp_dirs
from werepair.core.platform import IS_WINDOWS
from werepair.fixes.base import ExecutionContext, FixAction, FixPlan, FixResult, FixStep, which

ALL = frozenset({"windows", "linux", "macos"})
WIN = frozenset({"windows"})
GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
SERVICE_RE = re.compile(r"^[A-Za-z0-9_.@\-]{1,80}$")
DRIVE_RE = re.compile(r"^[A-Za-z]:$")


# =============================================================================== temp files

class ClearTempFiles(FixAction):
    id = "clear_temp_files"
    title = "Clear temporary files"
    description = "Deletes files older than 24 hours from your user temp folders. Files in use are skipped."
    platforms = ALL
    safe_auto = True
    MIN_AGE_SECONDS = 24 * 3600

    def __init__(self, dirs: list[Path] | None = None) -> None:
        self._dirs = dirs

    def dirs(self) -> list[Path]:
        return self._dirs if self._dirs is not None else temp_dirs()

    def candidates(self) -> tuple[list[Path], int]:
        cutoff = time.time() - self.MIN_AGE_SECONDS
        files, total = [], 0
        for d in self.dirs():
            for root, _ds, fs in os.walk(d, onerror=lambda e: None):
                for f in fs:
                    p = Path(root) / f
                    try:
                        st = p.lstat()
                    except OSError:
                        continue
                    if st.st_mtime < cutoff and not p.name.startswith("werepair_"):
                        files.append(p)
                        total += st.st_size
        return files, total

    def plan(self, params: dict[str, Any]) -> FixPlan:
        files, total = self.candidates()
        return FixPlan(self.id, self.title,
                       f"Delete {len(files):,} temporary files ({total / 1024**2:,.0f} MB) older than 24 hours.",
                       [FixStep("delete", f"Delete old files in {d}", str(d)) for d in self.dirs()] +
                       [FixStep("info", "Files that are open in another program are skipped")],
                       requires_admin=False, restore_point=False, reversible=False, risk="low",
                       warnings=["Deleted temporary files cannot be restored (they are not sent to the Recycle Bin)."])

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        files, total = self.candidates()
        deleted = skipped = freed = 0
        for f in files:
            try:
                size = f.lstat().st_size
            except OSError:
                continue
            if ctx.delete_file(f):
                deleted += 1
                freed += size
            else:
                skipped += 1
        if not ctx.dry_run:
            for d in self.dirs():
                for root, ds, _fs in sorted(os.walk(d), key=lambda t: len(t[0]), reverse=True):
                    for sub in ds:
                        ctx.remove_empty_dir(Path(root) / sub)
        ctx.actions.append(f"delete: {deleted} files in {', '.join(map(str, self.dirs()))}")
        return FixResult(True, f"{freed / 1024**2:,.0f} MB freed ({deleted:,} files deleted, {skipped:,} in use and skipped).",
                         ctx.dry_run, ctx.actions)


# =============================================================================== startup items

STARTUP_KEYS = {
    "HKCU": ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"),
    "HKLM": ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"),
    "HKLM32": ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run32"),
    "StartupUser": ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"),
    "StartupCommon": ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"),
}


def disabled_blob(now: float | None = None) -> bytes:
    """StartupApproved value Task Manager writes when disabling: 03 00 00 00 + FILETIME."""
    ft = int(((now or time.time()) + 11644473600) * 10_000_000)
    return b"\x03\x00\x00\x00" + struct.pack("<Q", ft)


class DisableStartupItem(FixAction):
    id = "disable_startup_item"
    title = "Disable a startup program"
    description = ("Stops a program from starting with Windows, exactly like Task Manager's 'Disable'. "
                   "The program is not uninstalled and can be re-enabled with Undo.")
    platforms = frozenset({"windows", "linux"})
    safe_auto = True

    def validate(self, params: dict[str, Any]) -> dict[str, Any]:
        name, scope = str(params.get("name") or ""), str(params.get("scope") or "")
        if not name or len(name) > 260 or any(c in name for c in "\\\r\n\0"):
            raise ValueError("invalid startup item name")
        if IS_WINDOWS and scope not in STARTUP_KEYS:
            raise ValueError("invalid startup scope")
        return {"name": name, "scope": scope}

    def needs_admin(self, params: dict[str, Any]) -> bool:
        scope = str(params.get("scope", ""))
        return scope in ("HKLM", "HKLM32", "StartupCommon", "system")

    def plan(self, params: dict[str, Any]) -> FixPlan:
        p = self.validate(params)
        if IS_WINDOWS:
            hive, key = STARTUP_KEYS[p["scope"]]
            step = FixStep("registry", f"Mark '{p['name']}' as disabled in StartupApproved",
                           f"{hive}\\{key} [{p['name']}] = 03 00 00 00 ...")
        else:
            step = FixStep("registry", f"Add 'Hidden=true' to the autostart entry for '{p['name']}'",
                           str(Path.home() / ".config/autostart"))
        return FixPlan(self.id, f"Disable '{p['name']}' at startup", "The program will no longer start when you sign in.",
                       [step], requires_admin=self.needs_admin(p), restore_point=False, reversible=True)

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        p = self.validate(params)
        if IS_WINDOWS:
            hive, key = STARTUP_KEYS[p["scope"]]
            previous = ctx.reg_get(hive, key, p["name"])
            ctx.reg_set_binary(hive, key, p["name"], disabled_blob())
            undo = {"hive": hive, "key": key, "name": p["name"],
                    "previous": previous.hex() if isinstance(previous, (bytes, bytearray)) else None}
        else:
            undo = self._linux_disable(p["name"], ctx)
        return FixResult(True, f"'{p['name']}' will no longer start with Windows." if IS_WINDOWS
                         else f"'{p['name']}' will no longer start at login.", ctx.dry_run, ctx.actions, undo_data=undo)

    def _linux_disable(self, name: str, ctx: ExecutionContext) -> dict[str, Any]:
        user_dir = Path.home() / ".config/autostart"
        for d in (user_dir, Path("/etc/xdg/autostart")):
            for f in d.glob("*.desktop") if d.exists() else []:
                text = f.read_text(errors="ignore")
                m = re.search(r"^Name=(.+)$", text, re.M)
                if (m and m.group(1).strip() == name) or f.stem == name:
                    target = user_dir / f.name
                    original = target.read_text() if target.exists() else None
                    new = re.sub(r"^Hidden=.*\n?", "", text, flags=re.M).rstrip("\n") + "\nHidden=true\n"
                    ctx.write_text(target, new)
                    return {"path": str(target), "original": original}
        raise ValueError(f"Autostart entry '{name}' not found")

    def undo(self, undo_data: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        if "hive" in undo_data:
            if undo_data.get("previous"):
                ctx.reg_set_binary(undo_data["hive"], undo_data["key"], undo_data["name"], bytes.fromhex(undo_data["previous"]))
            else:
                ctx.reg_delete_value(undo_data["hive"], undo_data["key"], undo_data["name"])
        else:
            path = Path(undo_data["path"])
            if undo_data.get("original") is None:
                ctx.delete_path_recorded(path)
            else:
                ctx.write_text(path, undo_data["original"])
        return FixResult(True, "Startup entry restored.", ctx.dry_run, ctx.actions)


# =============================================================================== network

class FlushDns(FixAction):
    id = "flush_dns"
    title = "Flush DNS cache"
    description = "Clears cached website name lookups so fresh answers are fetched. Harmless; nothing to undo."
    platforms = ALL
    safe_auto = True

    def supported(self) -> bool:
        return IS_WINDOWS or sys.platform == "darwin" or bool(which("resolvectl"))

    def _cmd(self) -> list[str]:
        if IS_WINDOWS:
            return ["ipconfig", "/flushdns"]
        if sys.platform == "darwin":
            return ["dscacheutil", "-flushcache"]
        return ["resolvectl", "flush-caches"]

    def plan(self, params: dict[str, Any]) -> FixPlan:
        cmd = self._cmd()
        return FixPlan(self.id, self.title, "Clear the DNS resolver cache.",
                       [FixStep("command", "Clear the DNS cache", " ".join(cmd))],
                       requires_admin=False, restore_point=False, reversible=True)

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        proc = ctx.run(self._cmd(), timeout=30)
        ok = proc.returncode == 0
        return FixResult(ok, "DNS cache cleared." if ok else "Could not clear the DNS cache.", ctx.dry_run, ctx.actions,
                         output=proc.stdout, undo_data={})

    def undo(self, undo_data: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        return FixResult(True, "Nothing to undo: the cache refills automatically.", ctx.dry_run)


class ResetNetworkStack(FixAction):
    id = "reset_network_stack"
    title = "Reset network stack"
    description = ("Resets Winsock and TCP/IP settings to defaults. Fixes many 'connected but no internet' "
                   "problems. Requires a restart. Static IP and some VPN settings must be re-entered.")
    platforms = WIN

    CMDS = [["netsh", "winsock", "reset"], ["netsh", "int", "ip", "reset"], ["ipconfig", "/flushdns"]]

    def needs_admin(self, params: dict[str, Any]) -> bool:
        return True

    def plan(self, params: dict[str, Any]) -> FixPlan:
        steps = [FixStep("info", "Save current IP configuration to the action log", "ipconfig /all")]
        steps += [FixStep("command", "Reset network component", " ".join(c)) for c in self.CMDS]
        return FixPlan(self.id, self.title, "Reset Winsock and TCP/IP to factory defaults.", steps,
                       requires_admin=True, restore_point=True, reversible=False, reboot_required=True, risk="medium",
                       estimated="about a minute plus a restart",
                       warnings=["Static IP addresses, custom DNS servers and some VPN adapters will need to be set up again.",
                                 "The current configuration is saved in the action log first."])

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        backup = ctx.run(["ipconfig", "/all"], timeout=30).stdout
        for c in self.CMDS:
            ctx.run(c, timeout=60, check=True)
        return FixResult(True, "Network stack reset. Restart the PC to finish.", ctx.dry_run, ctx.actions,
                         output="\n".join(ctx.output), undo_data={"ipconfig_backup": backup}, reboot_required=True)


# =============================================================================== system repair

class RunSfc(FixAction):
    id = "run_sfc"
    title = "Repair system files (SFC)"
    description = "Runs System File Checker, which verifies protected Windows files and replaces damaged ones."
    platforms = WIN

    def needs_admin(self, params: dict[str, Any]) -> bool:
        return True

    def plan(self, params: dict[str, Any]) -> FixPlan:
        return FixPlan(self.id, self.title, "Scan and repair protected Windows system files.",
                       [FixStep("command", "Run System File Checker", "sfc /scannow")],
                       requires_admin=True, restore_point=True, reversible=False, risk="low", estimated="10-20 minutes",
                       warnings=["Keep the PC plugged in and do not close the window that opens."])

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        proc = ctx.run(["sfc", "/scannow"], timeout=3600)
        text = (proc.stdout or "").replace("\x00", "")
        if ctx.dry_run:
            msg = "System File Checker scans protected files and repairs damaged ones."
        elif "did not find any integrity violations" in text:
            msg = "No problems found in system files."
        elif "successfully repaired" in text:
            msg = "Damaged system files were found and repaired. Restart the PC."
        elif "unable to fix" in text:
            msg = "Some files could not be repaired. Run 'Repair Windows image (DISM)', then SFC again."
        else:
            msg = "System File Checker finished. See the output for details."
        return FixResult(proc.returncode == 0 or ctx.dry_run, msg, ctx.dry_run, ctx.actions, output=text[-4000:])


class RunDism(FixAction):
    id = "run_dism"
    title = "Repair Windows image (DISM)"
    description = "Repairs the Windows component store that SFC uses as its source. Needs internet access."
    platforms = WIN

    def needs_admin(self, params: dict[str, Any]) -> bool:
        return True

    def plan(self, params: dict[str, Any]) -> FixPlan:
        return FixPlan(self.id, self.title, "Check and repair the Windows component store.",
                       [FixStep("command", "Repair the Windows image", "DISM /Online /Cleanup-Image /RestoreHealth")],
                       requires_admin=True, restore_point=True, reversible=False, estimated="10-30 minutes",
                       warnings=["Requires an internet connection to download replacement files."])

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        proc = ctx.run(["DISM", "/Online", "/Cleanup-Image", "/RestoreHealth"], timeout=5400)
        ok = proc.returncode == 0 or ctx.dry_run
        return FixResult(ok, "Windows image repaired." if ok and not ctx.dry_run else
                         ("DISM checks and repairs the Windows image." if ctx.dry_run else "DISM reported an error; see output."),
                         ctx.dry_run, ctx.actions, output=(proc.stdout or "")[-4000:])


class ScheduleChkdsk(FixAction):
    id = "schedule_chkdsk"
    title = "Schedule a disk check (chkdsk)"
    description = "Schedules chkdsk /f to check and repair the file system at the next restart."
    platforms = WIN

    def validate(self, params: dict[str, Any]) -> dict[str, Any]:
        drive = str(params.get("drive") or os.environ.get("SystemDrive", "C:")).rstrip("\\")
        if not DRIVE_RE.match(drive):
            raise ValueError("drive must look like C:")
        return {"drive": drive.upper()}

    def needs_admin(self, params: dict[str, Any]) -> bool:
        return True

    def plan(self, params: dict[str, Any]) -> FixPlan:
        d = self.validate(params)["drive"]
        return FixPlan(self.id, f"Check drive {d} at next restart",
                       f"chkdsk will scan {d} for file-system errors before Windows starts.",
                       [FixStep("command", "Schedule the check", f"chkdsk {d} /f  (answer Y to schedule)")],
                       requires_admin=True, restore_point=False, reversible=True, reboot_required=True,
                       estimated="scheduling is instant; the check takes 5-60 minutes at restart",
                       warnings=["Do not turn the PC off while the check runs at startup."])

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        d = self.validate(params)["drive"]
        proc = ctx.run(["chkdsk", d, "/f"], timeout=60, input_text="Y\n")
        return FixResult(True, f"Disk check scheduled for {d}. Restart the PC to run it.", ctx.dry_run, ctx.actions,
                         output=proc.stdout, undo_data={"drive": d}, reboot_required=True)

    def undo(self, undo_data: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        ctx.run(["chkntfs", "/d"], timeout=30)
        return FixResult(True, "Scheduled disk check cancelled (boot-time checking restored to defaults).",
                         ctx.dry_run, ctx.actions)


# =============================================================================== power

class SetPowerPlan(FixAction):
    id = "set_power_plan"
    title = "Change power plan"
    description = "Switches the active power plan (for example from Power saver to Balanced). Undo restores the old plan."
    platforms = frozenset({"windows", "linux"})
    safe_auto = True
    LINUX_PROFILES = {"381b4222-f694-41f0-9685-ff5bb260df2e": "balanced",
                      "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "performance",
                      "a1841308-3541-4fab-bc81-f71556f20b4a": "power-saver"}

    def validate(self, params: dict[str, Any]) -> dict[str, Any]:
        guid = str(params.get("guid") or "").lower()
        if not GUID_RE.match(guid):
            raise ValueError("invalid power plan GUID")
        return {"guid": guid}

    def _current(self) -> str | None:
        import subprocess
        try:
            if IS_WINDOWS:
                out = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, text=True, timeout=10,
                                     creationflags=0x08000000).stdout
                m = re.search(r"[0-9a-f]{8}-[0-9a-f-]{27}", out, re.I)
                return m.group(0).lower() if m else None
            out = subprocess.run(["powerprofilesctl", "get"], capture_output=True, text=True, timeout=10).stdout.strip()
            return next((g for g, n in self.LINUX_PROFILES.items() if n == out), None)
        except Exception:  # noqa: BLE001
            return None

    def _cmd(self, guid: str) -> list[str]:
        if IS_WINDOWS:
            return ["powercfg", "/setactive", guid]
        return ["powerprofilesctl", "set", self.LINUX_PROFILES.get(guid, "balanced")]

    def plan(self, params: dict[str, Any]) -> FixPlan:
        g = self.validate(params)["guid"]
        from werepair.collectors.windows.system import KNOWN_PLANS
        name = KNOWN_PLANS.get(g, g)
        return FixPlan(self.id, f"Switch to the {name} power plan", f"Activate the {name} power plan.",
                       [FixStep("command", f"Activate {name}", " ".join(self._cmd(g)))],
                       requires_admin=False, restore_point=False, reversible=True)

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        g = self.validate(params)["guid"]
        previous = self._current()
        ctx.run(self._cmd(g), timeout=20, check=True)
        return FixResult(True, "Power plan changed.", ctx.dry_run, ctx.actions, undo_data={"previous": previous})

    def undo(self, undo_data: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        prev = undo_data.get("previous")
        if not prev:
            return FixResult(False, "The previous power plan is unknown.")
        ctx.run(self._cmd(prev), timeout=20, check=True)
        return FixResult(True, "Previous power plan restored.", ctx.dry_run, ctx.actions)


class SetPagefileAuto(FixAction):
    id = "set_pagefile_auto"
    title = "Let Windows manage virtual memory"
    description = "Turns on 'Automatically manage paging file size for all drives'. Takes effect after a restart."
    platforms = WIN

    def needs_admin(self, params: dict[str, Any]) -> bool:
        return True

    def plan(self, params: dict[str, Any]) -> FixPlan:
        return FixPlan(self.id, self.title, "Enable automatic page file management.",
                       [FixStep("info", "Save current page file settings to the action log"),
                        FixStep("command", "Enable automatic management",
                                "Set-CimInstance Win32_ComputerSystem -Property @{AutomaticManagedPagefile=$true}")],
                       requires_admin=True, restore_point=True, reversible=True, reboot_required=True,
                       warnings=["Undo turns automatic management off again; custom sizes are saved in the log for reference."])

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        before = ctx.run_ps("Get-CimInstance Win32_PageFileSetting | Select-Object Name,InitialSize,MaximumSize | "
                            "ConvertTo-Json -Compress", check=False).stdout
        ctx.run_ps("Get-CimInstance Win32_ComputerSystem | Set-CimInstance -Property @{AutomaticManagedPagefile=$true}")
        return FixResult(True, "Windows now manages virtual memory. Restart to apply.", ctx.dry_run, ctx.actions,
                         undo_data={"previous_settings": before}, reboot_required=True)

    def undo(self, undo_data: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        ctx.run_ps("Get-CimInstance Win32_ComputerSystem | Set-CimInstance -Property @{AutomaticManagedPagefile=$false}")
        return FixResult(True, "Automatic management turned off. Re-enter custom sizes if you had them: "
                         f"{undo_data.get('previous_settings') or 'none recorded'}", ctx.dry_run, ctx.actions,
                         reboot_required=True)


# =============================================================================== services & security

class RestartService(FixAction):
    id = "restart_service"
    title = "Start a stopped service"
    description = "Starts a service that is set to start automatically but is not running."
    platforms = frozenset({"windows", "linux"})

    def validate(self, params: dict[str, Any]) -> dict[str, Any]:
        name = str(params.get("name") or "")
        if not SERVICE_RE.match(name):
            raise ValueError("invalid service name")
        return {"name": name}

    def needs_admin(self, params: dict[str, Any]) -> bool:
        return True

    def _cmd(self, name: str) -> list[str]:
        return ["sc.exe", "start", name] if IS_WINDOWS else ["systemctl", "restart", name]

    def plan(self, params: dict[str, Any]) -> FixPlan:
        n = self.validate(params)["name"]
        return FixPlan(self.id, f"Start the '{n}' service", "Ask the service manager to start the service.",
                       [FixStep("command", "Start the service", " ".join(self._cmd(n)))],
                       requires_admin=True, restore_point=False, reversible=False)

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        n = self.validate(params)["name"]
        proc = ctx.run(self._cmd(n), timeout=60)
        ok = proc.returncode == 0 or ctx.dry_run
        return FixResult(ok, f"Service '{n}' started." if ok else f"The service did not start: {proc.stdout.strip()[:200]}",
                         ctx.dry_run, ctx.actions, output=proc.stdout)


class EnableFirewall(FixAction):
    id = "enable_firewall"
    title = "Turn on Windows Firewall"
    description = "Enables Windows Firewall for the Domain, Private and Public profiles. Undo restores the previous state."
    platforms = WIN

    def needs_admin(self, params: dict[str, Any]) -> bool:
        return True

    def plan(self, params: dict[str, Any]) -> FixPlan:
        return FixPlan(self.id, self.title, "Enable the firewall on all network profiles.",
                       [FixStep("command", "Enable all firewall profiles",
                                "Set-NetFirewallProfile -Profile Domain,Private,Public -Enabled True")],
                       requires_admin=True, restore_point=False, reversible=True)

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        import json
        before = ctx.run_ps("Get-NetFirewallProfile | Select-Object Name,@{n='Enabled';e={[bool]$_.Enabled}} | "
                            "ConvertTo-Json -Compress", check=False).stdout
        try:
            rows = json.loads(before) if before.strip().startswith(("[", "{")) else []
            rows = [rows] if isinstance(rows, dict) else rows
            prev = {r["Name"]: bool(r["Enabled"]) for r in rows}
        except (ValueError, TypeError, KeyError):
            prev = {}
        ctx.run_ps("Set-NetFirewallProfile -Profile Domain,Private,Public -Enabled True")
        return FixResult(True, "Windows Firewall is on for all profiles.", ctx.dry_run, ctx.actions, undo_data={"previous": prev})

    def undo(self, undo_data: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        off = [n for n, en in (undo_data.get("previous") or {}).items() if not en and n in ("Domain", "Private", "Public")]
        if not off:
            return FixResult(True, "All profiles were already on; nothing to restore.", ctx.dry_run)
        ctx.run_ps(f"Set-NetFirewallProfile -Profile {','.join(off)} -Enabled False")
        return FixResult(True, f"Firewall turned off again for: {', '.join(off)}.", ctx.dry_run, ctx.actions)


# =============================================================================== open pages / settings

SETTINGS_TARGETS = {
    "windows_update": ("ms-settings:windowsupdate", "Windows Update settings"),
    "security": ("windowsdefender:", "Windows Security"),
    "device_manager": ("devmgmt.msc", "Device Manager"),
    "startup_apps": ("ms-settings:startupapps", "Startup apps settings"),
    "storage": ("ms-settings:storagesense", "Storage settings"),
    "power": ("ms-settings:powersleep", "Power settings"),
    "recovery": ("ms-settings:recovery", "Recovery settings"),
    "apps": ("ms-settings:appsfeatures", "Installed apps"),
}


class OpenSettings(FixAction):
    id = "open_settings"
    title = "Open Windows settings"
    description = "Opens the right Windows settings page or tool so you can finish the fix yourself."
    platforms = WIN

    def validate(self, params: dict[str, Any]) -> dict[str, Any]:
        t = str(params.get("target") or "")
        if t not in SETTINGS_TARGETS:
            raise ValueError("unknown settings target")
        return {"target": t}

    def plan(self, params: dict[str, Any]) -> FixPlan:
        t = self.validate(params)["target"]
        uri, label = SETTINGS_TARGETS[t]
        return FixPlan(self.id, f"Open {label}", f"Opens {label}. Nothing is changed automatically.",
                       [FixStep("open", f"Open {label}", uri)], requires_admin=False, restore_point=False,
                       reversible=True, harmless=True)

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        uri, label = SETTINGS_TARGETS[self.validate(params)["target"]]
        ctx.open_target(uri)
        return FixResult(True, f"Opened {label}.", ctx.dry_run, ctx.actions, undo_data={})


class OpenUrl(FixAction):
    id = "open_url"
    title = "Open the driver download page"
    description = "Opens the vendor's official support or driver page in your browser."
    platforms = ALL

    def validate(self, params: dict[str, Any]) -> dict[str, Any]:
        url = str(params.get("url") or "")
        if not re.match(r"^https://[A-Za-z0-9.-]+(/[^\s]*)?$", url):
            raise ValueError("only https:// links can be opened")
        return {"url": url}

    def plan(self, params: dict[str, Any]) -> FixPlan:
        url = self.validate(params)["url"]
        return FixPlan(self.id, self.title, f"Open {url} in your browser.", [FixStep("open", "Open web page", url)],
                       requires_admin=False, restore_point=False, reversible=True, harmless=True)

    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        ctx.open_target(self.validate(params)["url"])
        return FixResult(True, "Opened in your browser.", ctx.dry_run, ctx.actions, undo_data={})


def all_fixes() -> list[FixAction]:
    return [ClearTempFiles(), DisableStartupItem(), FlushDns(), ResetNetworkStack(), RunSfc(), RunDism(),
            ScheduleChkdsk(), SetPowerPlan(), SetPagefileAuto(), RestartService(), EnableFirewall(), OpenSettings(),
            OpenUrl()]
