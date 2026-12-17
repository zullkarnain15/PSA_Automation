# PSA Automation Release Guide

This is the mandatory SOP for every build, package, version bump, application update, component update, and production release. Read it before starting. A release is blocked when any mandatory gate fails.

## Release policy

- Distribution target: Windows portable PyInstaller **Onedir**. The package is copied to a user-writable local folder and does not require administrator rights.
- The frozen EXE is the release artifact. Testing Python source alone is insufficient.
- No runtime internet downloads. Do not run `playwright install` for a release and do not download models from their registry URLs at runtime.
- Use the Microsoft Edge already installed on the machine. The application calls Playwright with `channel="msedge"` and discovers `msedge.exe`; browser binaries and browser profiles are never bundled.
- Do not bundle a user's workspace, SQLite database, settings, history, reports, screenshots, output, credentials, logs, browser profile, cache, or development files.
- Do not change business logic during packaging work. Packaging-only changes must be limited to the spec, release tooling, metadata, tests, or documentation needed to keep the package contract accurate.

## Source-of-truth audit

The current entry point is `app.py`; application code is under `src/psa_automation`. The existing packaging files are `PSA_Automation.spec`, `requirements.txt`, `requirements-build.txt`, and `tools/prepare_portable_distribution.py`.

The current product surface that must remain regression-tested is:

- BPJS Kesehatan and BPJS Data IDN PeopleSoft automation;
- Employee Documents upload and PDF preparation;
- Create NIK, including scanning, OCR, review, Manage Hires, and workspace history;
- IDCraft Studio, including Photo Processing, Template Manager, Generate & Print, and Production History;
- Import, History, Dashboard, Settings, reports, screenshots, and SQLite recovery/migration.

Printing must preserve both existing paths: direct printing through the Windows Print Spooler and the existing PDF menu for generating, saving, opening, or printing PDF output. Packaging or printer support must not remove or replace the PDF menu.

The application stores the selected workspace pointer at `%LOCALAPPDATA%\PSA Automation\bootstrap.json`. The selected workspace owns `config`, `data`, `logs`, `reports`, `screenshots`, and `Upload_Staging`; the database is `data\psa_automation.db`. Preserve that workspace in place.

The declared dependency inputs are exactly the following. `requirements-build.txt` includes all of `requirements.txt` and adds `pyinstaller>=6,<7`:

```text
customtkinter>=5.2.2,<6       tkcalendar>=1.6.1,<2
openpyxl>=3.1.5,<4            Pillow>=11.0,<13
pytest>=8.3,<10               playwright>=1.50,<2
keyring>=25.6,<26             PyMuPDF>=1.24,<2
numpy==2.5.5                  opencv-python-headless==5.1.0.95
onnxruntime==1.32.0          rapidocr==3.10.0
winrt-runtime==4.2.1
winrt-Windows.Media.Ocr==4!10.0.28000.2957
winrt-Windows.Graphics.Imaging==4!10.0.28000.2957
winrt-Windows.Storage==4!10.0.28000.2957
cryptography>=44,<47          packaging>=24,<27
```

The source also contains an optional `paddleocr` adapter, but `paddleocr` is not a declared dependency and is not a release asset. The Windows OCR fallback uses the declared WinRT packages; OpenCV and ONNX Runtime are imported on demand.

## Release types

### Full Release

Replace the complete application package, bundled dependencies, static assets, external model set, and release metadata. Back up the full workspace first. Use this for a new production baseline or a change to the supported dependency/model contract.

### Application Update

Replace only the Onedir application package and its release metadata. Keep the existing workspace, database, settings, history, output, and external resources. Back up the full workspace before opening the new EXE so database migrations can be rolled back.

### Component Update

Replace only a validated external component, such as a model file plus its registry/metadata, without rebuilding the EXE. The component must be compatible with `version.json`, pass size/SHA-256 and model-contract validation, and have a rollback copy. Never replace a model in a live package in place; stage and validate a new package directory first.

## Release workflow

`AUDIT -> VALIDATE -> TEST -> BUILD -> FROZEN EXE TEST -> MIGRATION TEST -> PACKAGE VALIDATION -> RELEASE APPROVAL`

### 1. AUDIT

Read this guide, inspect the current source and `git status`, confirm the intended version in `version.json`, and record the Python, PyInstaller, Windows, Microsoft Edge, and dependency versions used. Confirm that existing production directories will not be overwritten.

### 2. VALIDATE

Confirm all required source files, package assets, external models, licenses, and metadata exist. Validate the model registry before packaging:

- `models/model_registry.json`, registry version `1.2.0`, schema version `1`;
- `models/id_card/modnet.onnx`, model `modnet.fp32`, version `xenova-fa2fa546`, size `25888640`, SHA-256 `07c308cf0fc7e6e8b2065a12ed7fc07e1de8febb7dc7839d7b7f15dd66584df9`;
- `models/id_card/yunet.onnx`, model `yunet.fp32`, version `opencv-zoo-2023mar`, size `232589`, SHA-256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`;
- the corresponding `model_info.json`, `yunet_model_info.json`, `LICENSE.apache-2.0.txt`, `YUNET_LICENSE.txt`, and `NOTICE.txt`.

The registry and runtime verify model file size, SHA-256, and ONNX input/output contracts. A mismatch is a release blocker. Benchmark artifacts under `models/benchmarks` are not production model inputs.

### 3. TEST

Run the complete source regression suite in the build environment:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q
```

The mandatory suite includes all tests under `tests/`, especially `test_create_nik*`, `test_id_card*`, `test_idcraft*`, `test_bpjs*`, `test_playwright*`, `test_upload*`, `test_employee*`, `test_history*`, and `test_database*`. Create NIK and IDCraft Studio are not optional smoke tests.

### 4. BUILD

Build only in a new staging directory. The repository currently has no lockfile; the version ranges in `requirements.txt` and `requirements-build.txt` are therefore compatibility constraints, not a byte-for-byte dependency lock. Record `pip freeze` with the candidate.

The canonical packaging orchestrator is `tools/build_onedir.py`. It refuses to reuse an existing staging directory, records `build-environment.json` and `pip-freeze.txt`, invokes PyInstaller Onedir, runs the portable assembler, generates `package-validation.json` and `package-manifest.json`, and writes `build-report.json`.

```powershell
$py = (Resolve-Path '.\build\sprint2-build-env-<unique-stamp>\Scripts\python.exe').Path
$updaterStage = Join-Path $PWD ("build\sprint3-updater-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$stage = Join-Path $PWD ("build\sprint3-onedir-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
if (Test-Path -LiteralPath $updaterStage) { throw "Refusing to reuse existing staging directory: $updaterStage" }
if (Test-Path -LiteralPath $stage) { throw "Refusing to reuse staging directory: $stage" }
& $py -m pip install -r requirements-build.txt
& $py -m PyInstaller --clean --noconfirm --distpath (Join-Path $updaterStage 'dist') --workpath (Join-Path $updaterStage 'work') PSA_Updater.spec
& $py tools\build_onedir.py --stage $stage --updater-executable (Join-Path $updaterStage 'dist\PSA_Updater.exe')
```

The spec must continue to use `COLLECT`/Onedir. Production MODNet/YuNet `.onnx` files remain external beside `PSA_Automation.exe`; RapidOCR's three declared local OCR models are packaged under `_internal/rapidocr/models` because the existing RapidOCR adapter resolves its default model directory from that package. `assets/branding`, `assets/icons`, and `assets/create_nik` are present both in the PyInstaller runtime tree and in the portable application resource contract. Templates remain external beside `PSA_Automation.exe`.

OCR, OpenCV, NumPy, ONNX Runtime, and model sessions remain lazy-loaded at the existing code boundaries. `paddleocr` is an optional source adapter and is not declared in the current requirements; do not invent or silently add it to a release. The frozen package must still pass the installed/fallback OCR paths and IDCraft model self-test.

### 5. FROZEN EXE TEST

On a clean Windows machine with no Python installed, copy the staged Onedir folder to a non-admin, user-writable local path and run:

```powershell
$report = Join-Path $PWD 'frozen-self-test.json'
& '.\PSA_Automation\PSA_Automation.exe' --self-test-report $report --self-test-model
if ($LASTEXITCODE -ne 0) { throw "Frozen self-test failed: $LASTEXITCODE" }
```

The report must be `PASS`, show `frozen: true`, load the external model registry, validate both production models, and import the required runtime dependencies. Launch the UI as a non-admin and verify workspace selection, restart, and reuse of an existing workspace. Verify installed Edge is detected without installing a browser. In IDCraft Studio, verify both direct Windows Print Spooler output and the existing PDF menu; neither path may require administrator rights when the printer is already installed.

For Sprint 2 packaging validation, also verify that RapidOCR and Windows OCR can initialize from local package resources, that no OCR model download is attempted, and that the package contains no Playwright browser executable. A Playwright `node.exe` driver is allowed; Chromium, Firefox, WebKit, and browser profile directories are not.

### 6. MIGRATION TEST

Use a disposable copy of a representative legacy workspace and a legacy Onefile installation. Close the old app, copy the complete workspace before opening the candidate, including SQLite sidecar files if present, and keep the legacy EXE untouched. Start the Onedir EXE, select the copied workspace, allow the application migration, and verify:

- the database schema reaches version `14` without losing rows;
- settings, Create NIK review/history, IDCraft production history, reports, screenshots, and user output remain present;
- the application can restart and recover interrupted operations;
- the legacy package is still available for rollback.

Never test migration against the only copy of production data. The application has migration backup behavior, but the release process still requires a full pre-update backup.

### 7. PACKAGE VALIDATION

Validate the staged package, not `dist` or an existing production folder. Required paths are:

```text
PSA_Automation.exe
version.json
assets/branding/
assets/icons/
assets/create_nik/
models/model_registry.json
models/id_card/modnet.onnx
models/id_card/yunet.onnx
models/id_card/model_info.json
models/id_card/yunet_model_info.json
models/id_card/LICENSE.apache-2.0.txt
models/id_card/YUNET_LICENSE.txt
models/id_card/NOTICE.txt
_internal/rapidocr/models/ch_ppocr_mobile_v2.0_cls_mobile.onnx
_internal/rapidocr/models/PP-OCRv6_det_small.onnx
_internal/rapidocr/models/PP-OCRv6_rec_small.onnx
templates/
```

Check that every required path exists, the EXE is runnable, the production model sizes and SHA-256 values match the registry, the package contains no user data/credentials/browser profiles/logs/development caches, and no unexpected `.onnx` file is present beyond the two production models and three declared RapidOCR local models. Generate a file-hash manifest and retain it with the candidate. A missing or extra required resource is a blocker.

### 8. RELEASE APPROVAL

Approve only after every preceding gate is recorded as PASS, the frozen EXE and migration tests pass, the package manifest and `version.json` agree, the changelog entry exists, and rollback materials are available. This task does not deploy or release production.

## Backup, update, migration, and rollback

Before any database migration or application update:

1. Exit PSA Automation and ensure no Playwright session is active.
2. Copy the entire selected workspace to a dated backup location; include `data\psa_automation.db`, any `-wal`/`-shm` sidecars, `config`, history, reports, screenshots, and output.
3. Install the candidate in a new directory. Do not overwrite the legacy Onefile or an existing production Onedir directory.
4. Keep the old package and backup until the candidate has passed the full workflow and user acceptance.

For rollback, stop the candidate, preserve its logs and diagnostics, restore the previous package directory, and restore the workspace backup if a migration changed data. Do not delete the failed candidate or its evidence. If a component update fails integrity or compatibility checks, restore the previous component and registry as a unit.

## Known blockers and compatibility notes

- Python and Windows minimum versions are not declared by the project; the current benchmark records Python `3.14.6` on Windows 11. A clean-machine compatibility result must be recorded for each release.
- Dependency requirements are range-based and not lock-pinned. Reproducible releases require recording the resolved environment; adding a lockfile is future work.
- Microsoft Edge version is not pinned; the target must have a supported installed Edge channel. No browser bundle is permitted.
- Existing `dist` and `build` contents are historical/local artifacts. They are not release inputs and must not be overwritten.

## Offline update design standard (Sprint 3 implementation)

`PSA_Updater.exe` is a separate lightweight frozen executable. The main application launches it after the selected ZIP passes validation, then exits cleanly before files are replaced. On Windows the updater hands off to a copy in `%TEMP%`, waits for the original updater process to release its file lock, and performs the transaction from the temporary working directory.

The existing Settings surface must retain all current functionality and gain an `APPLICATION UPDATE` tab. The tab must show the installed version, the selected local ZIP package version, release notes, validation result, installation progress, and update history. `Update Available` may be shown only after a selected ZIP has passed validation.

The only update source is a user-selected local ZIP package. There is no internet source, update server, shared-folder source, automatic online check, runtime download, or bundled browser download. A package manifest identifies the release type (`Full Release`, `Application Update`, or `Component Update`), application/build/schema/component versions, compatibility constraints, file hashes, release notes, and authenticity material. The updater validates the manifest, every ZIP payload hash, Ed25519 signature against `src/psa_automation/trusted_update_public_key.pem`, compatibility, package contents, writable paths, free disk space, and downgrade policy before installation. The private signing key is an external release-operator secret and must never be bundled or committed. `tools/generate_update_package.py` creates all three package types by comparing manifests and writes an obsolete-file list.

The updater must block incompatible packages, unintended downgrades, active jobs, and packages that would touch the User Workspace. It must back up the current application and complete workspace as appropriate, stage the candidate in a new directory, install and verify it, preserve the User Workspace, run only compatible database migrations, roll back on failure, retain evidence, and restart the application automatically after success. Database migration backup and rollback must cover the database and SQLite `-wal`/`-shm` sidecars. No manual file replacement is allowed after the initial Onedir migration.

The updater must never replace or delete the User Workspace. It preserves the selected workspace, database, settings, logs, reports, history, templates, screenshots, output, cache, credentials managed by the credential provider, and other operational data according to the application workspace contract. It records update history under `workspace\config\update_history.json`, retains application/workspace backups and failed candidates, and starts the application again only after startup verification passes. RapidOCR remains the documented exception: its three local models stay under `_internal/rapidocr/models` because the existing adapter resolves that package-local directory; MODNet FP32 and YuNet FP32 remain external.

### Package and signing procedure

1. Build and validate a new Onedir application and independent updater in a new staging directory.
2. Keep the Ed25519 private key outside the repository and outside the application directory.
3. Generate a package from a clean application directory:

```powershell
& $py tools\generate_update_package.py --source $candidate --baseline $baseline --destination $outZip --private-key $privateKey --package-type 'Application Update' --release-notes 'Verified release notes'
```

4. Inspect the manifest, signature verification, file hashes, obsolete list, and package contents. Never include workspace directories, credentials, databases, logs, reports, caches, or development files.
5. Test the ZIP on a disposable Onedir installation before approval. The user-facing Settings tab is the only package selection entry point; there is no online check or runtime download.

### Update and recovery procedure

The updater blocks active jobs, incompatible bases, duplicate/downgrade targets, invalid signatures/hashes, corrupt ZIPs, traversal/absolute/symlink paths, insufficient disk space, unwritable application directories, and any manifest path under the User Workspace. It copies the complete workspace and application directory to unique backup paths, extracts to staging, applies the signed file set to a candidate directory, removes only signed obsolete application paths, verifies the candidate, atomically swaps directories, and runs frozen startup verification. Any failure restores the previous directory, retains failed evidence, writes `FAILED` history, and does not start the candidate. Database migrations must use the application’s existing migration backups and compatible rollback semantics; no schema change was introduced by Sprint 3.
## Sprint 4 remediation validation status — 2026-12-17

The remediation candidate is `build/sprint4-remediation-onedir-20261217-203000/PSA_Automation`. The application and build versions remain `0.1.0`; no production version was changed and nothing was deployed.

The active-job false positive was fixed by checking explicit live worker state rather than stale UI flags or pending/history state. The Playwright fixture was isolated per test. Full `pytest -q` completed successfully three consecutive times. Actual migration-history fixtures passed for main schema 13→14 and Create NIK schema 5→6, including backup and rollback-copy checks.

The new frozen candidate passed package validation, CPU model self-test, and disposable updater tests for Application Update, Component Update, Full Release, obsolete-file removal, restart/startup verification, and Update History. Measured distribution: 2,712 files / 556,893,599 bytes; main EXE 13,848,989 bytes; updater 17,853,365 bytes; external models 26,121,229 bytes.

Release rule remains **BLOCKED**. Clean Windows without Python, complete manual UAT, Windows fault injection, final production signing, and full legacy executable migration evidence remain mandatory before approval. See `docs/RELEASE_VALIDATION_REPORT.md` and `docs/PRODUCTION_UAT_CHECKLIST.md`.
## Prosedur kandidat pilot dan promosi

Gunakan environment dengan versi yang tercatat di pip-freeze.txt milik baseline. Build kedua spec dari root repositori ke staging baru. Resource ProductVersion dan FileVersion pada kedua EXE berasal dari version.json. Sinkronkan juga versi modul Python dan changelog. Periksa nilai resource dengan Get-Item sebelum menandatangani paket.

Untuk pilot gunakan tools/assemble_pilot.py dengan --candidate (Onedir hasil build), --baseline (Onedir terpasang), --destination (folder rilis baru) dan --pilot-key (path ke kunci khusus pilot). Tool membuat tiga ZIP, memverifikasi signature, keanggotaan, ukuran dan hash seluruh payload, lalu menulis SHA256SUMS.txt. Full Release dapat diekstrak pada instalasi awal. Application Update memerlukan base app/build persis sesuai manifest. Component Update dengan versi aplikasi sama dapat memasang ulang model yang telah disetujui. Jalankan simulasi dari Settings pada salinan instalasi.

Jika updater terhenti setelah pertukaran direktori, cocokkan ID transaksi folder previous dan backup sebelum pemulihan manual. Langkah untuk operator ada di docs/USER_INSTALLATION_GUIDE.md. Simpan bukti startup dan pemeriksaan database setelah pemulihan.

Untuk produksi, masukkan public key produksi resmi ke build aplikasi dan updater sebelum membuat paket. Verifikasi fingerprint dengan pemegang kunci. Kunci privat dikelola penandatangan di luar repositori. Versi 1.0.0 dan distribusi produksi memerlukan semua gate PASS serta persetujuan akhir pengguna.
