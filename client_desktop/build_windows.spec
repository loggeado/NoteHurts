# -*- mode: python ; coding: utf-8 -*-
"""Especificación PyInstaller para generar NoteHurts.exe en Windows."""

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent

a = Analysis(
    [str(ROOT / "client_desktop" / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=[
        "shared",
        "shared.models",
        "shared.history",
        "shared.sync_engine",
        "client_core",
        "client_core.controller",
        "client_core.local_store",
        "client_core.api_client",
        "client_core.theme",
        "client_desktop.tk_app",
        "client_desktop.drawing_canvas_tk",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["gi", "aiohttp", "kivy"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="NoteHurts",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
)
