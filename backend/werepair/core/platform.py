"""Platform helpers: OS detection, admin check, data directories."""
from __future__ import annotations

import ctypes
import os
import sys
from functools import lru_cache
from pathlib import Path

from werepair import APP_ID

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
IS_MAC = sys.platform == "darwin"


def platform_key() -> str:
    """Return 'windows', 'linux' or 'macos'."""
    if IS_WINDOWS:
        return "windows"
    if IS_MAC:
        return "macos"
    return "linux"


def is_admin() -> bool:
    """True when the current process is elevated (Windows) or root (POSIX)."""
    try:
        if IS_WINDOWS:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
        return os.geteuid() == 0  # type: ignore[attr-defined]
    except Exception:
        return False


@lru_cache(maxsize=1)
def data_dir() -> Path:
    """Per-user data folder. Override with the WEREPAIR_DATA_DIR environment variable."""
    override = os.environ.get("WEREPAIR_DATA_DIR")
    if override:
        base = Path(override)
    elif IS_WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_ID
    elif IS_MAC:
        base = Path.home() / "Library" / "Application Support" / APP_ID
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_ID.lower()
    base.mkdir(parents=True, exist_ok=True)
    return base


def resource_path(*parts: str) -> Path:
    """Locate bundled resources both in development and inside a PyInstaller build."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    if hasattr(sys, "_MEIPASS"):
        root = root / "werepair"
    return root.joinpath(*parts)
