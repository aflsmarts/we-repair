"""Fix framework.

Every fix follows the same safety contract:

1. ``plan(params)`` describes *exactly* what will happen (commands, files, registry values) without
   changing anything. The UI shows this before asking for confirmation.
2. ``apply(params, ctx)`` performs the change through an :class:`ExecutionContext`. In dry-run mode
   the context records each action instead of performing it, so dry-run uses the same code path.
3. ``undo(undo_data, ctx)`` reverses the change where possible, using data captured by ``apply``.

Fixes never run silently: :mod:`werepair.fixes.service` requires explicit confirmation, creates a
restore point first when the plan says so, logs every action, and elevates via UAC only when needed.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import webbrowser
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from werepair.core.platform import IS_WINDOWS, platform_key

log = logging.getLogger(__name__)
CREATE_NO_WINDOW = 0x08000000


@dataclass
class FixStep:
    """One concrete action shown to the user before confirming."""

    kind: str          # command | delete | registry | open | info
    description: str
    detail: str = ""   # exact command line / path / registry value


@dataclass
class FixPlan:
    fix_id: str
    title: str
    summary: str
    steps: list[FixStep]
    requires_admin: bool
    restore_point: bool
    reversible: bool
    reboot_required: bool = False
    risk: str = "low"                  # low | medium | high
    estimated: str = "a few seconds"
    warnings: list[str] = field(default_factory=list)
    harmless: bool = False             # only opens a page/settings: no confirmation dialog needed

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FixResult:
    ok: bool
    message: str
    dry_run: bool = False
    actions: list[str] = field(default_factory=list)   # what was (or would have been) done
    output: str = ""
    undo_data: dict[str, Any] | None = None
    reboot_required: bool = False
    status: str = ""   # extra machine-readable status, e.g. "restore_point_failed"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ExecutionContext:
    """Performs (or, in dry-run mode, records) side effects for a fix."""

    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self.actions: list[str] = []
        self.output: list[str] = []

    # -- processes
    def run(self, cmd: list[str], timeout: float = 120, input_text: str | None = None,
            check: bool = False) -> subprocess.CompletedProcess[str]:
        line = subprocess.list2cmdline(cmd)
        self.actions.append(f"run: {line}")
        if self.dry_run:
            return subprocess.CompletedProcess(cmd, 0, "(dry run - not executed)", "")
        log.info("fix run: %s", line)
        kw: dict[str, Any] = {"creationflags": CREATE_NO_WINDOW} if IS_WINDOWS else {}
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, input=input_text, **kw)
        self.output.append((proc.stdout or "") + (proc.stderr or ""))
        if check and proc.returncode != 0:
            raise RuntimeError(f"{cmd[0]} failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()[:300]}")
        return proc

    def run_ps(self, script: str, timeout: float = 120, check: bool = True) -> subprocess.CompletedProcess[str]:
        return self.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                         "-Command", script], timeout=timeout, check=check)

    # -- files
    def delete_file(self, path: Path) -> bool:
        """Delete one file; returns False if it is locked or vanished (never raises)."""
        if self.dry_run:
            return True
        try:
            path.unlink()
            return True
        except OSError:
            return False

    def remove_empty_dir(self, path: Path) -> None:
        if not self.dry_run:
            try:
                path.rmdir()
            except OSError:
                pass

    def write_text(self, path: Path, text: str) -> None:
        self.actions.append(f"write file: {path}")
        if not self.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def delete_path_recorded(self, path: Path) -> None:
        self.actions.append(f"delete file: {path}")
        if not self.dry_run and path.exists():
            path.unlink()

    # -- registry (Windows)
    def reg_get(self, hive: str, key: str, name: str) -> Any:
        import winreg  # type: ignore
        root = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive]
        try:
            with winreg.OpenKey(root, key) as k:
                return winreg.QueryValueEx(k, name)[0]
        except FileNotFoundError:
            return None

    def reg_set_binary(self, hive: str, key: str, name: str, value: bytes) -> None:
        self.actions.append(f"registry: set {hive}\\{key} [{name}] = {value.hex(' ')}")
        if self.dry_run:
            return
        import winreg  # type: ignore
        root = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive]
        with winreg.CreateKeyEx(root, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_BINARY, value)

    def reg_delete_value(self, hive: str, key: str, name: str) -> None:
        self.actions.append(f"registry: delete {hive}\\{key} [{name}]")
        if self.dry_run:
            return
        import winreg  # type: ignore
        root = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive]
        try:
            with winreg.OpenKey(root, key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, name)
        except FileNotFoundError:
            pass

    # -- shell
    def open_target(self, target: str) -> None:
        self.actions.append(f"open: {target}")
        if self.dry_run:
            return
        if IS_WINDOWS and not target.startswith(("http://", "https://")):
            os.startfile(target)  # type: ignore[attr-defined]  # ms-settings:, *.msc
        else:
            webbrowser.open(target)


class FixAction(ABC):
    """Base class for one kind of fix."""

    id: str = ""
    title: str = ""
    description: str = ""
    platforms: frozenset[str] = frozenset({"windows"})
    #: eligible for "Fix all safe issues" (no admin, low risk, reversible or harmless)
    safe_auto: bool = False

    def supported(self) -> bool:
        return platform_key() in self.platforms

    def validate(self, params: dict[str, Any]) -> dict[str, Any]:
        """Return cleaned params or raise ValueError. Override for fixes that take parameters."""
        return {}

    def needs_admin(self, params: dict[str, Any]) -> bool:
        return False

    def is_safe_auto(self, params: dict[str, Any]) -> bool:
        return self.safe_auto and not self.needs_admin(params)

    @abstractmethod
    def plan(self, params: dict[str, Any]) -> FixPlan:
        """Describe what apply() will do. Must not change anything."""

    @abstractmethod
    def apply(self, params: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        """Make the change via ctx."""

    def undo(self, undo_data: dict[str, Any], ctx: ExecutionContext) -> FixResult:
        return FixResult(False, "This fix cannot be undone automatically.")

    def info(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "description": self.description, "supported": self.supported(),
                "platforms": sorted(self.platforms), "safe_auto": self.safe_auto}


def which(name: str) -> str | None:
    return shutil.which(name)


def python_cmd() -> list[str]:
    """Command that re-launches this app (frozen exe or ``python -m werepair``)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "werepair"]
