"""Exercise updater failure boundaries with synthetic data and a disposable key."""
import os
import subprocess
import sys
from pathlib import Path
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psa_automation.updater_runtime import UpdaterRuntime
from tools.generate_update_package import build_package


@pytest.fixture
def transaction(tmp_path):
    app, new, workspace = (tmp_path / n for n in ("app", "new", "workspace"))
    for path in (app, new, workspace):
        path.mkdir()
    for root, version in ((app, "0.1.0"), (new, "1.0.0-rc.1")):
        (root / "version.json").write_text(json.dumps(dict(application_version=version, build_version=version, database_schema_version=14)))
    (workspace / "sentinel").write_bytes(b"synthetic")
    key = Ed25519PrivateKey.generate()
    private = tmp_path / "private.pem"
    (tmp_path / "public.pem").write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    package = tmp_path / "update.zip"
    build_package(new, app, package, private, "Application Update", "test")
    with patch("psa_automation.update_manifest._load_public_key", return_value=key.public_key()):
        yield UpdaterRuntime(app, workspace, package, no_restart=True)
    assert (workspace / "sentinel").read_bytes() == b"synthetic"


@pytest.mark.parametrize("operation", ["space", "permission", "locked", "staging", "backup", "verification"])
def test_failed_transaction_preserves_install(transaction, operation, monkeypatch):
    rt = transaction
    original = (rt.application_dir / "version.json").read_bytes()
    handle = None
    if operation == "space":
        monkeypatch.setattr("shutil.disk_usage", lambda *_: SimpleNamespace(free=0))
    if operation == "permission":
        monkeypatch.setattr("tempfile.NamedTemporaryFile", lambda **_: (_ for _ in ()).throw(PermissionError("pilot ACL")))
    if operation == "locked":
        import _winapi
        handle = _winapi.CreateFile(str(rt.application_dir / "version.json"), 0x80000000, 0, 0, 3, 0, 0)
    def progress(value, _message):
        if (operation == "staging" and value == 40) or (operation == "backup" and value == 55):
            raise InterruptedError("pilot interruption")
    try:
        expected = {"space": "Insufficient disk", "permission": "pilot ACL",
                    "staging": "pilot interruption", "backup": "pilot interruption",
                    "verification": "startup verification", "locked": "version.json"}
        with pytest.raises((RuntimeError, OSError), match=expected[operation]):
            rt.run(progress)
    finally:
        if handle is not None:
            _winapi.CloseHandle(handle)
    assert (rt.application_dir / "version.json").read_bytes() == original


def test_crash_after_swap_and_operator_recovery(transaction):
    rt = transaction
    root = rt.application_dir.parent
    previous_metadata = (rt.application_dir / "version.json").read_bytes()
    program = """
import os, sys
from pathlib import Path
from psa_automation import update_manifest
from psa_automation.updater_runtime import UpdaterRuntime
root = Path(sys.argv[1])
update_manifest.TRUSTED_PUBLIC_KEY_PATH = root / 'public.pem'
UpdaterRuntime(root/'app', root/'workspace', root/'update.zip', no_restart=True).run(
    lambda percent, _: os._exit(73) if percent == 85 else None)
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    result = subprocess.run([sys.executable, "-c", program, str(root)], env=env, timeout=30)
    assert result.returncode == 73
    assert json.loads((rt.application_dir / "version.json").read_bytes())["application_version"] == "1.0.0-rc.1"
    rt.application_dir.rename(root / "quarantine")
    previous, = root.glob("app.previous-*")
    previous.rename(rt.application_dir)
    assert (rt.application_dir / "version.json").read_bytes() == previous_metadata
