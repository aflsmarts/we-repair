"""PowerShell / CIM (WMI) helpers for Windows collectors.

WMI is queried through ``Get-CimInstance`` in a hidden PowerShell process and returned as JSON.
This avoids COM threading pitfalls of in-process WMI and bundles cleanly with PyInstaller.
Parsing is kept in pure functions in each collector module so it can be unit-tested with
recorded fixtures on any OS.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
from datetime import datetime, timezone
from typing import Any

from werepair.collectors.base import NotAvailable

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000


def run_ps(script: str, timeout: float = 30.0) -> str:
    """Run a PowerShell script and return stdout. Raises NotAvailable off Windows."""
    if sys.platform != "win32":
        raise NotAvailable("PowerShell is only available on Windows")
    cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
           "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=CREATE_NO_WINDOW)
    if proc.returncode != 0 and not proc.stdout.strip():
        raise RuntimeError(proc.stderr.strip()[:500] or f"PowerShell exited with {proc.returncode}")
    return proc.stdout


def run_ps_json(script: str, timeout: float = 30.0, depth: int = 4) -> Any:
    """Run a PowerShell pipeline and parse its ``ConvertTo-Json`` output (``None`` if empty)."""
    # Wrap in a script block: multi-line scripts end with a newline, and a pipe at the start of a
    # line is a parse error ("An empty pipe element is not allowed").
    out = run_ps(f"& {{\n{script.strip()}\n}} | ConvertTo-Json -Depth {depth} -Compress", timeout=timeout).strip()
    if not out:
        return None
    return json.loads(out)


def as_list(value: Any) -> list[Any]:
    """ConvertTo-Json returns a bare object for single results; normalise to a list."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def cim(class_name: str, props: list[str] | None = None, namespace: str | None = None,
        where: str | None = None, timeout: float = 30.0) -> list[dict[str, Any]]:
    """Query a CIM/WMI class and return a list of dicts."""
    ns = f" -Namespace {namespace}" if namespace else ""
    flt = f" -Filter \"{where}\"" if where else ""
    sel = f" | Select-Object {','.join(props)}" if props else ""
    return as_list(run_ps_json(f"Get-CimInstance -ClassName {class_name}{ns}{flt} -ErrorAction Stop{sel}",
                               timeout=timeout))


def parse_ps_date(value: Any) -> datetime | None:
    """Parse the date formats ConvertTo-Json emits (``/Date(ms)/`` or ISO strings, or WMI CIM_DATETIME)."""
    if value in (None, ""):
        return None
    if isinstance(value, dict) and "DateTime" in value:
        value = value.get("value") or value.get("DateTime")
    s = str(value)
    try:
        m = re.match(r"/Date\((-?\d+)", s)
        if m:
            return datetime.fromtimestamp(int(m.group(1)) / 1000, tz=timezone.utc)
        if len(s) >= 14 and s[:14].isdigit():  # CIM_DATETIME: yyyymmddHHMMSS.mmmmmm+UUU
            return datetime.strptime(s[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        if len(s) == 8 and s.isdigit():
            return datetime.strptime(s, "%Y%m%d").replace(tzinfo=timezone.utc)
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, IndexError):
        log.debug("Unparseable date %r", value)
        return None


def age_days(value: Any, now: datetime | None = None) -> int | None:
    """Days between a PowerShell date value and now."""
    dt = parse_ps_date(value)
    if dt is None:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0, (now - dt).days)
