# -*- mode: python ; coding: utf-8 -*-
import runpy

from PyInstaller.utils.hooks import collect_submodules


a = Analysis(
    ["tools/psa_updater.py"],
    pathex=["src"],
    datas=[("src/psa_automation/trusted_update_public_key.pem", "psa_automation")],
    hiddenimports=[
        "psa_automation.update_manifest",
        "psa_automation.update_service",
        "psa_automation.updater_runtime",
        "cryptography",
        "packaging",
        *collect_submodules("cryptography"),
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "customtkinter", "playwright", "onnxruntime", "numpy", "PIL"],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PSA_Updater",
    version=runpy.run_path("tools/windows_version.py")["version_info"](),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
)
