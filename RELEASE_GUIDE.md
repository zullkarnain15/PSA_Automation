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

`AUDIT → VALIDATE → TEST → BUILD → FROZEN EXE TEST → MIGRATION TEST → PACKAGE VALIDATION → RELEASE APPROVAL`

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

```powershell
$py = (Resolve-Path '.\.venv\Scripts\python.exe').Path
$stage = Join-Path $PWD 'build\release-0.1.0-staging'
if (Test-Path -LiteralPath $stage) { throw "Refusing to reuse staging directory: $stage" }
New-Item -ItemType Directory -Path $stage | Out-Null
& $py -m pip install -r requirements-build.txt
& $py -m PyInstaller --clean --noconfirm `
  --distpath (Join-Path $stage 'pyinstaller-dist') `
  --workpath (Join-Path $stage 'pyinstaller-work') `
  PSA_Automation.spec
& $py tools\prepare_portable_distribution.py `
  --distribution (Join-Path $stage 'pyinstaller-dist\PSA_Automation') `
  --destination (Join-Path $stage 'PSA_Automation') `
  --report (Join-Path $stage 'package-report.json')
```

The spec must continue to use `COLLECT`/Onedir and must not include `.onnx` files. `assets/branding`, `assets/icons`, and `assets/create_nik` are bundled UI resources. Models and templates remain external beside `PSA_Automation.exe`.

OCR, OpenCV, NumPy, ONNX Runtime, and model sessions remain lazy-loaded at the existing code boundaries. `paddleocr` is an optional source adapter and is not declared in the current requirements; do not invent or silently add it to a release. The frozen package must still pass the installed/fallback OCR paths and IDCraft model self-test.

### 5. FROZEN EXE TEST

On a clean Windows machine with no Python installed, copy the staged Onedir folder to a non-admin, user-writable local path and run:

```powershell
$report = Join-Path $PWD 'frozen-self-test.json'
& '.\PSA_Automation\PSA_Automation.exe' --self-test-report $report --self-test-model
if ($LASTEXITCODE -ne 0) { throw "Frozen self-test failed: $LASTEXITCODE" }
```

The report must be `PASS`, show `frozen: true`, load the external model registry, validate both production models, and import the required runtime dependencies. Launch the UI as a non-admin and verify workspace selection, restart, and reuse of an existing workspace. Verify installed Edge is detected without installing a browser. In IDCraft Studio, verify both direct Windows Print Spooler output and the existing PDF menu; neither path may require administrator rights when the printer is already installed.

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
templates/
```

Check that every required path exists, the EXE is runnable, the model sizes and SHA-256 values match the registry, the package contains no user data/credentials/browser profiles/logs/development caches, and no unexpected `.onnx` file is present. Generate a file-hash manifest and retain it with the candidate. A missing or extra required resource is a blocker.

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
