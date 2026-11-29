"""UAC elevation for fixes that need administrator rights.

The app itself always runs as a normal user. When a fix needs admin rights, we write a small request
file and relaunch *this same executable* with ``--elevated-fix <request>`` through ``ShellExecuteEx``
with the ``runas`` verb, which shows the standard UAC prompt. The elevated helper:

* accepts only fix ids from the built-in registry (allow-list) and re-validates parameters,
* runs the same safety pipeline (restore point -> apply) as the normal process,
* writes the result JSON next to the request and exits.

If the user declines the UAC prompt, :class:`ElevationCancelled` is raised and nothing changes.
"""
from __future__ import annotations

import ctypes
import json
import logging
import subprocess
import tempfile
import uuid
from ctypes import wintypes
from pathlib import Path
from typing import Any

from werepair.core.platform import IS_WINDOWS
from werepair.fixes.base import python_cmd

log = logging.getLogger(__name__)
ERROR_CANCELLED = 1223


class ElevationCancelled(Exception):
    """The user declined the UAC prompt."""


class ElevationUnavailable(Exception):
    """Elevation is not possible on this platform/session."""


class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def _shell_execute_runas(exe: str, params: str, timeout_s: int) -> int:
    SEE_MASK_NOCLOSEPROCESS = 0x00000040
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = exe
    info.lpParameters = params
    info.nShow = 0  # SW_HIDE
    shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        err = ctypes.GetLastError()  # type: ignore[attr-defined]
        if err == ERROR_CANCELLED:
            raise ElevationCancelled("Administrator permission was not granted.")
        raise ElevationUnavailable(f"ShellExecuteEx failed with error {err}")
    kernel32.WaitForSingleObject(info.hProcess, timeout_s * 1000)
    code = wintypes.DWORD()
    kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    kernel32.CloseHandle(info.hProcess)
    return code.value


def run_elevated(request: dict[str, Any], timeout_s: int = 5400) -> dict[str, Any]:
    """Run one fix request in an elevated helper process and return its result dict."""
    if not IS_WINDOWS:
        raise ElevationUnavailable("This fix needs administrator rights. Run We Repair as root/sudo on this OS.")
    work = Path(tempfile.gettempdir()) / "WeRepair"
    work.mkdir(exist_ok=True)
    rid = uuid.uuid4().hex
    req_path = work / f"req_{rid}.json"
    res_path = work / f"res_{rid}.json"
    req_path.write_text(json.dumps({**request, "result_path": str(res_path)}), encoding="utf-8")
    cmd = python_cmd()
    params = subprocess.list2cmdline(cmd[1:] + ["--elevated-fix", str(req_path)])
    try:
        log.info("Requesting elevation for fix %s", request.get("fix_id"))
        _shell_execute_runas(cmd[0], params, timeout_s)
        if not res_path.exists():
            raise ElevationUnavailable("The elevated helper did not return a result.")
        return json.loads(res_path.read_text(encoding="utf-8"))
    finally:
        for p in (req_path, res_path):
            try:
                p.unlink()
            except OSError:
                pass


def elevated_main(req_file: str) -> int:
    """Entry point of the elevated helper (``--elevated-fix``)."""
    from werepair.fixes.service import FixService
    req = json.loads(Path(req_file).read_text(encoding="utf-8"))
    out_path = Path(req["result_path"])
    try:
        svc = FixService(store=None)
        if req.get("op") == "undo":
            result = svc.undo_local(req["fix_id"], req.get("undo_data") or {}).to_dict()
        else:
            result = svc.apply_local(req["fix_id"], req.get("params") or {}, dry_run=False,
                                     allow_no_restore_point=bool(req.get("allow_no_restore_point"))).to_dict()
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "message": f"Elevated fix failed: {exc}", "dry_run": False, "actions": [], "output": "",
                  "undo_data": None, "reboot_required": False, "status": "error"}
    out_path.write_text(json.dumps(result), encoding="utf-8")
    return 0
