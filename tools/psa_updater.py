"""Entry point for the independent offline PSA updater."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from tkinter import Tk, messagebox, ttk
import tkinter as tk

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from psa_automation.updater_runtime import UpdaterRuntime, _wait_for_parent  # noqa: E402


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PSA offline updater")
    parser.add_argument("--package", required=True)
    parser.add_argument("--application-dir", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--parent-pid", type=int)
    parser.add_argument("--restart-executable")
    parser.add_argument("--no-restart", action="store_true")
    parser.add_argument("--json", action="store_true", help="headless machine-readable output")
    parser.add_argument("--handoff", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--handoff-pid", type=int, help=argparse.SUPPRESS)
    return parser.parse_args()


def _handoff_if_frozen(args: argparse.Namespace) -> bool:
    if not getattr(sys, "frozen", False) or args.handoff:
        return False
    copied = Path(tempfile.gettempdir()) / f"PSA_Updater-{uuid.uuid4().hex}.exe"
    shutil.copy2(Path(sys.executable), copied)
    subprocess.Popen(
        [str(copied), *sys.argv[1:], "--handoff", "--handoff-pid", str(os.getpid())],
        cwd=tempfile.gettempdir(),
        close_fds=True,
    )
    return True


def _runtime(args: argparse.Namespace) -> UpdaterRuntime:
    return UpdaterRuntime(
        Path(args.application_dir), Path(args.workspace), Path(args.package),
        parent_pid=args.parent_pid,
        restart_executable=Path(args.restart_executable) if args.restart_executable else None,
        no_restart=args.no_restart,
    )


def _headless(args: argparse.Namespace) -> int:
    result_path = Path(tempfile.gettempdir()) / "psa-updater-last-result.json"
    try:
        result = _runtime(args).run(lambda value, text: print(json.dumps({"progress": value, "message": text}), flush=True))
        result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(result), flush=True)
        return 0
    except Exception as exc:
        result = {"status": "FAILED", "error": str(exc)}
        result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(result), flush=True)
        return 1


class UpdaterWindow:
    def __init__(self, args: argparse.Namespace) -> None:
        self.root = Tk()
        self.root.title("PSA AUTOMATION — Installing Update")
        self.root.geometry("560x210")
        self.root.resizable(False, False)
        self.root.configure(bg="#F4F7FB")
        tk.Label(self.root, text="PSA AUTOMATION", bg="#F4F7FB", fg="#071D49", font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=24, pady=(22, 4))
        self.message = tk.StringVar(value="Menyiapkan update offline…")
        tk.Label(self.root, textvariable=self.message, bg="#F4F7FB", fg="#52657C", font=("Segoe UI", 10)).pack(anchor="w", padx=24, pady=(0, 12))
        self.bar = ttk.Progressbar(self.root, maximum=100, length=510)
        self.bar.pack(padx=24)
        self.detail = tk.StringVar(value="")
        tk.Label(self.root, textvariable=self.detail, bg="#F4F7FB", fg="#10223E", font=("Segoe UI", 9)).pack(anchor="w", padx=24, pady=10)
        self.args = args
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self) -> None:
        try:
            result = _runtime(self.args).run(lambda value, text: self.root.after(0, self._progress, value, text))
            self.root.after(0, self._success, result)
        except Exception as exc:
            self.root.after(0, self._failure, str(exc))

    def _progress(self, value: int, text: str) -> None:
        self.bar["value"] = value
        self.detail.set(text)

    def _success(self, _result: dict[str, str]) -> None:
        self.message.set("Update berhasil")
        self.detail.set("PSA AUTOMATION akan dibuka kembali.")
        self.root.after(1200, self.root.destroy)

    def _failure(self, error: str) -> None:
        self.message.set("Update gagal — perubahan dipulihkan")
        self.detail.set(error)
        messagebox.showerror("PSA Update", error, parent=self.root)

    def run(self) -> int:
        self.root.mainloop()
        return 0


def main() -> int:
    args = arguments()
    if _handoff_if_frozen(args):
        return 0
    if args.handoff_pid:
        _wait_for_parent(args.handoff_pid, timeout=30.0)
    if args.json:
        return _headless(args)
    return UpdaterWindow(args).run()


if __name__ == "__main__":
    raise SystemExit(main())
