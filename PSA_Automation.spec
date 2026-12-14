# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, collect_submodules


customtkinter_datas, customtkinter_binaries, customtkinter_hidden = collect_all("customtkinter")
playwright_datas, playwright_binaries, playwright_hidden = collect_all("playwright")

# UI resources are bundled into the PyInstaller Onedir internal tree. External
# models/templates are intentionally absent from the executable and remain
# beside the executable in the portable distribution.
datas = [
    ("assets/branding", "assets/branding"),
    ("assets/icons", "assets/icons"),
    ("assets/create_nik", "assets/create_nik"),
]
datas += customtkinter_datas + playwright_datas

binaries = customtkinter_binaries + playwright_binaries
binaries += collect_dynamic_libs("onnxruntime")

hiddenimports = customtkinter_hidden + playwright_hidden
hiddenimports += collect_submodules("keyring.backends")
hiddenimports += [
    "psa_automation.ai.registry",
    "psa_automation.ai.runtime",
    "psa_automation.id_card.modnet",
    "onnxruntime",
]

a = Analysis(
    ["app.py"],
    pathex=["src"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "unittest",
        "tkinter.test",
        "onnx",
        "torch",
        "torchvision",
        "tensorflow",
        "scipy",
        "reportlab",
    ],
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
    exclude_binaries=True,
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

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="PSA_Automation",
)
