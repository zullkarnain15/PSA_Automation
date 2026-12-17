# -*- mode: python ; coding: utf-8 -*-
import runpy

from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, collect_submodules


customtkinter_datas, customtkinter_binaries, customtkinter_hidden = collect_all("customtkinter")
playwright_datas, playwright_binaries, playwright_hidden = collect_all("playwright")
rapidocr_datas, rapidocr_binaries, rapidocr_hidden = collect_all("rapidocr")

# UI resources are bundled into the PyInstaller Onedir internal tree. External
# models/templates are intentionally absent from the executable and remain
# beside the executable in the portable distribution.
datas = [
    ("assets/branding", "assets/branding"),
    ("assets/icons", "assets/icons"),
    ("assets/create_nik", "assets/create_nik"),
    ("src/psa_automation/trusted_update_public_key.pem", "psa_automation"),
]
datas += customtkinter_datas + playwright_datas + rapidocr_datas

binaries = customtkinter_binaries + playwright_binaries + rapidocr_binaries
binaries += collect_dynamic_libs("onnxruntime")

hiddenimports = customtkinter_hidden + playwright_hidden + rapidocr_hidden
hiddenimports += collect_submodules("keyring.backends")
hiddenimports += [
    "psa_automation.ai.registry",
    "psa_automation.ai.runtime",
    "psa_automation.id_card.modnet",
    "onnxruntime",
    "psa_automation.update_manifest",
    "psa_automation.update_service",
    "psa_automation.updater_runtime",
    "cryptography",
    "cryptography.hazmat.primitives.asymmetric.ed25519",
    "packaging",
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
    version=runpy.run_path("tools/windows_version.py")["version_info"](),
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
