# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the mizink GUI (Windows, one file, windowed).

Build from the repo root:

    .\\.venv\\Scripts\\pyinstaller --noconfirm mizink-gui.spec

Result: ``dist/mizink-gui.exe``.

Notes:

- `mizink/gui.py` uses relative imports, so the Analysis script is the tiny
  launcher in ``tools/mizink_gui_entry.py``.
- customtkinter ships its themes/fonts as data (``assets/``), not as imports;
  without `collect_data_files` the frozen exe dies at import time.
- This spec is Windows-only on purpose: it excludes the macOS pyobjc transport.
  The platform facade never imports it on Windows.
"""

import os
import sys

from PyInstaller.utils.hooks import collect_data_files

_RAIZ = os.path.abspath(SPECPATH)
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

_ENTRADA = os.path.join(_RAIZ, "tools", "mizink_gui_entry.py")
if not os.path.isfile(_ENTRADA):
    raise SystemExit(f"mizink-gui.spec: no encuentro {_ENTRADA}")

_CTK_DATAS = collect_data_files("customtkinter")

a = Analysis(
    [_ENTRADA],
    pathex=[_RAIZ],
    binaries=[],
    datas=_CTK_DATAS
    + [
        ("LICENSE", "."),
        ("NOTICE", "."),
        ("THIRD_PARTY_NOTICES.md", "."),
    ],
    hiddenimports=["PIL._tkinter_finder"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "mizink.transport_macos",
        "Foundation",
        "IOBluetooth",
        "objc",
        "AppKit",
        "pyobjc",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="mizink-gui",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
