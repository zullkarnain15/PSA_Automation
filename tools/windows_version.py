"""Generate the PE version resource from the portable release metadata."""
import json
from pathlib import Path
from packaging.version import Version
from PyInstaller.utils.win32.versioninfo import (
    VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct,
    VarFileInfo, VarStruct,
)


def version_info():
    data = json.loads((Path(__file__).resolve().parents[1] / "version.json").read_text())
    version = Version(data["application_version"])
    numeric = (*version.release, version.pre[1] if version.pre else 0)
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numeric, prodvers=numeric),
        kids=[StringFileInfo([StringTable("040904B0", [
            StringStruct("ProductVersion", data["application_version"]),
            StringStruct("FileVersion", data["build_version"]),
        ])]), VarFileInfo([VarStruct("Translation", [1033, 1200])])],
    )
