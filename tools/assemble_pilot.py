"""Prepare and verify first-install and simulation archives in a new pilot directory."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

from generate_update_package import build_package
from psa_automation.update_manifest import MANIFEST_NAME, verify_manifest_signature, sha256_file


def main():
    parser = argparse.ArgumentParser()
    for name in ("candidate", "baseline", "destination", "pilot-key"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    meta = json.loads((args.candidate / "version.json").read_bytes())
    if meta["release_channel"] != "pilot":
        raise ValueError("Pilot channel required")
    args.destination.mkdir(parents=True, exist_ok=False)
    checksums = []
    for kind, base, notes in (
        ("Application Update", args.baseline, "Migrasi aplikasi Sprint 4 ke kandidat pilot."),
        ("Component Update", args.candidate, "Simulasi pemasangan ulang MODNet dan YuNet dengan hash model identik."),
        ("Full Release", args.baseline, "Instalasi awal Onedir untuk UAT pilot."),
    ):
        archive = args.destination / (kind.replace(" ", "-") + "-" + meta["application_version"] + ".zip")
        build_package(args.candidate, base, archive, args.pilot_key, kind, notes)
        with zipfile.ZipFile(archive) as z:
            manifest = json.loads(z.read(MANIFEST_NAME))
            verify_manifest_signature(manifest)
            if sorted(z.namelist()) != sorted([MANIFEST_NAME] + [e["path"] for e in manifest["files"]]):
                raise ValueError("ZIP membership mismatch")
            for item in manifest["files"]:
                with z.open(item["path"]) as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                if digest != item["sha256"] or z.getinfo(item["path"]).file_size != item["size_bytes"]:
                    raise ValueError(item["path"])
        checksums.append(sha256_file(archive) + "  " + archive.name)
        print(kind, len(manifest["files"]), flush=True)
    (args.destination / "SHA256SUMS.txt").write_text("\n".join(checksums) + "\n", encoding="ascii")


if __name__ == "__main__":
    main()
