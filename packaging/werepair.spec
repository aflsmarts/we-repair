# PyInstaller spec for We Repair -> dist/WeRepair.exe (single file, windowed, runs as invoker).
# Build:  pyinstaller packaging/werepair.spec --noconfirm --clean
# The UI must be built first (npm run build in frontend/), which writes backend/werepair/web/.
# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
PKG = ROOT / "backend" / "werepair"

if not (PKG / "web" / "index.html").exists():
    raise SystemExit("UI not built: run `npm run build` in frontend/ first.")

datas = [
    (str(PKG / "web"), "werepair/web"),
    (str(PKG / "rules" / "rules.yaml"), "werepair/rules"),
    (str(PKG / "reports" / "templates"), "werepair/reports/templates"),
    (str(PKG / "demo" / "demo_scan.json"), "werepair/demo"),
]
datas += collect_data_files("reportlab")       # fonts used by xhtml2pdf
datas += collect_data_files("xhtml2pdf")

hiddenimports = [
    "uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto", "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets.auto", "uvicorn.protocols.websockets.websockets_impl", "uvicorn.lifespan.on",
    "websockets.legacy.server",
]
hiddenimports += collect_submodules("werepair")
hiddenimports += collect_submodules("xhtml2pdf")
hiddenimports += collect_submodules("reportlab.graphics.barcode")  # imported dynamically by xhtml2pdf
if sys.platform == "win32":
    hiddenimports += ["keyring.backends.Windows", "win32timezone", "webview.platforms.edgechromium",
                      "webview.platforms.winforms", "clr"]

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT / "backend")],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "numpy.tests", "pytest", "playwright"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="WeRepair",
    icon=str(ROOT / "packaging" / "werepair.ico"),
    console=False,           # windowed app; logs go to %LOCALAPPDATA%\WeRepair\logs
    uac_admin=False,         # always start as a normal user; fixes elevate individually via UAC
    upx=False,
    version=str(ROOT / "packaging" / "version_info.txt") if sys.platform == "win32" else None,
)
