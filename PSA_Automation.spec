# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_all, collect_submodules


customtkinter_datas, customtkinter_binaries, customtkinter_hidden = collect_all("customtkinter")
playwright_datas, playwright_binaries, playwright_hidden = collect_all("playwright")

datas = [("assets", "assets")]
datas += customtkinter_datas + playwright_datas

binaries = customtkinter_binaries + playwright_binaries

hiddenimports = customtkinter_hidden + playwright_hidden
hiddenimports += collect_submodules("keyring.backends")

a = Analysis(
    ["app.py"],
    pathex=["src"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "unittest", "tkinter.test"],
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
    name="PSA_Automation",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=["assets/icons/LOGOPSA_F.ico"],
)
