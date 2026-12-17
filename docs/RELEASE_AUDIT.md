# Sprint 1/5 Release Audit

Audit date: 2026-12-17  
Repository: `D:\PSA_Automation`  
Scope: source, local runtime, packaging metadata, models, workspace paths, and release documentation. No business logic, UI, packaging implementation, EXE, or deployment was changed.

## Final status

**BLOCKED for production release.** The repository is suitable for Sprint 2 planning, but mandatory frozen-package, clean-Windows, legacy migration, offline update/rollback, authenticity, and package-exclusion gates are not verified. The local virtual environment also does not contain the complete declared runtime dependency set.

The source regression suite is a separate result: **PASS** — `271` tests collected and completed with exit code `0` using `pytest` in `.venv`.

## Source-of-truth inventory

The application entry point is `app.py`; application code is under `src/psa_automation` (`105` Python files, approximately `978.71 KiB` of Python source). The current areas are:

| Area | Python files |
|---|---:|
| UI and pages | 22 |
| PeopleSoft automation | 20 |
| Create NIK | 15 |
| IDCraft / ID card | 12 |
| Employee Documents | 9 |
| Services | 5 |
| Package root | 5 |
| AI runtime and registry | 3 |
| Database | 3 |
| Validators | 3 |
| Importers | 2 |
| Domain models | 2 |
| Settings | 2 |
| Workers | 2 |

The product surface found in source and tests includes BPJS Kesehatan, BPJS Data IDN, Employee Documents and PDF preparation, Create NIK scanning/OCR/review/Manage Hires/history, IDCraft Studio photo processing/template/generation/printing/production history, Import, History, Dashboard, Settings, reports, screenshots, and SQLite recovery/migrations.

## Workspace, database, and settings audit

- `%LOCALAPPDATA%\PSA Automation\bootstrap.json` exists and selects `D:\PSA_DATA` through `workspace_folder`.
- The configured workspace contains `config`, `data`, cache, production snapshots, settings, and operational databases. It is separate from the application source directory.
- `D:\PSA_DATA\data\psa_automation.db` is `921,600` bytes and contains schema versions `1` through `14`.
- `D:\PSA_DATA\data\review_data.db` is `577,536` bytes and contains schema versions `1` through `6`; Create NIK data is therefore a separate migration surface that must be included in update testing.
- `D:\PSA_Automation\data\psa_automation.db` is a local development artifact at schema version `3`, not the configured operational database. It must not be treated as representative production data.
- Settings are JSON files under the selected workspace. The inspected settings files contain no password/secret/token-named keys; credentials are implemented through memory-only session storage or Windows Credential Manager via `keyring`.
- The current database code uses SQLite WAL and creates a timestamped database backup before applying missing migrations. Release/update procedures still require a complete workspace backup, including `-wal` and `-shm` sidecars.

**Risk:** migration validation must cover both the main application database and the separate Create NIK review database, plus cache/snapshot/output data. A schema-14 main database alone is insufficient evidence.

## Models and AI assets

Production models are external resources beside the frozen executable. The registry is schema `1`, registry version `1.2.0`, and declares lazy loading, offline CPU ONNX Runtime, file size, SHA-256, and input/output contracts.

| Asset | Size | SHA-256 / role |
|---|---:|---|
| `models/id_card/modnet.onnx` | 25,888,640 bytes / 24.69 MiB | `07c308cf0fc7e6e8b2065a12ed7fc07e1de8febb7dc7839d7b7f15dd66584df9`; MODNet FP32 portrait matting |
| `models/id_card/yunet.onnx` | 232,589 bytes / 227.14 KiB | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`; YuNet FP32 face detection |
| `models/benchmarks/modnet_int8.onnx` | 6,632,188 bytes / 6.32 MiB | benchmark-only INT8 artifact; not a production model input |

The complete `models` tree is `32,779,051` bytes / `31.26 MiB`, including registries, metadata, notices, and licenses. The production ONNX pair is approximately `24.91 MiB`. Runtime code verifies file size and SHA-256 and validates ONNX contracts when a model is loaded; NumPy, ONNX Runtime, and model sessions are lazy-loaded. No automatic model download is allowed.

## Dependency and host audit

Declared inputs are `requirements.txt` plus PyInstaller in `requirements-build.txt`. The local host measured Python `3.14.6`, Windows 10 Home Single Language build `26300`, and installed Microsoft Edge `159.0.4402.55`. The project does not declare a minimum Windows/Python version, does not pin Edge, and has no lockfile.

Measured installed distribution payloads in `.venv`:

| Dependency | Observed |
|---|---|
| `customtkinter`, `tkcalendar`, `keyring` | **not installed** |
| `opencv-python-headless`, `onnxruntime`, `rapidocr` | **not installed** |
| `winrt-runtime`, `winrt-Windows.Media.Ocr`, `winrt-Windows.Graphics.Imaging`, `winrt-Windows.Storage` | **not installed** |
| `openpyxl` 3.1.5 | 1.91 MiB |
| `Pillow` 12.3.0 | 15.61 MiB |
| `pytest` 9.1.1 | 3.35 MiB |
| `playwright` 1.61.0 | 105.59 MiB |
| `PyMuPDF` 1.28.0 | 52.75 MiB |
| `numpy` 2.5.3 | 40.02 MiB; declared exact version is 2.5.5 |
| `pyinstaller` 6.21.0 | 4.86 MiB |

`pip check` reported no broken requirements among installed packages, but this does not establish release readiness because the declared runtime set is incomplete. The environment is therefore unsuitable for dependency validation, OCR validation, model validation, or a release build.

## Packaging and legacy Onefile audit

- `PSA_Automation.spec` uses `EXE(..., exclude_binaries=True)` plus `COLLECT`, so the declared packaging target is Onedir.
- The spec bundles UI assets (`assets/branding`, `assets/icons`, `assets/create_nik`) and PyInstaller-collected Python package resources. It deliberately excludes `.onnx` files; models, model metadata/licenses, and templates are copied externally by `tools/prepare_portable_distribution.py`.
- The assembler validates model size/SHA-256, refuses a non-empty destination, copies `version.json`, registries, model metadata/licenses, models, and templates, and creates application-side `cache` and `output` directories.
- The code separates bundled assets from external resources and, when frozen, resolves external resources beside the executable. Existing workspace resolution is independent of the executable directory.
- Historical artifacts exist under `dist`, including `dist\sprint_1_1_onefile\PSA_Automation.exe` and `dist\Sprint 1.1 Portable\PSA Automation\PSA_Automation.exe`. They are evidence of legacy/local artifacts only, not release inputs. No fresh build was performed.

**Packaging risks:** the actual Onedir candidate has not been built or inspected; browser-binary exclusion, bundled user-data exclusion, external model placement, executable startup, Edge discovery, and all required resource paths remain unverified. The assembler’s application-side `cache`/`output` directories also require an explicit Sprint 2 workspace ownership decision so they cannot be confused with or replace User Workspace data.

## Mandatory release gates

| Gate | Sprint 1 result | Required evidence before approval |
|---|---|---|
| Dependency/model validation | **BLOCKED** | Complete resolved environment, exact versions, registry/hash/contract validation |
| Regression of every existing module | **PASS (source only)** | Retain 271-test result and add frozen-EXE coverage |
| Frozen EXE test | **UNVERIFIED** | Onedir self-test on Windows without Python |
| Clean Windows test | **UNVERIFIED** | Non-admin machine, no Python, installed Edge only |
| Legacy Onefile migration | **UNVERIFIED** | Disposable representative workspace, both databases, restart/recovery, rollback |
| Update and rollback | **UNVERIFIED** | Local ZIP through updater design, backup, install, verify, failure rollback |
| Package integrity/authenticity | **UNVERIFIED** | Manifest, signatures/authenticity, hashes, compatibility, downgrade blocking |
| User-data exclusion | **UNVERIFIED** | Staged package scan proving no workspace, credentials, logs, profiles, caches, or outputs |
| Changelog/version consistency | **PASS for current metadata** | Keep `version.json`, release notes, package manifest, and `CHANGELOG.md` aligned |

No production release may be approved while any mandatory gate is failed or unverified.

## Sprint 2 prerequisites

1. Establish a clean, reproducible build environment and record `pip freeze`; decide whether to add a lock/constraints file and declare supported Windows/Python minimums.
2. Install and validate the complete declared dependency set, including WinRT OCR, RapidOCR, OpenCV, ONNX Runtime, CustomTkinter, tkcalendar, and keyring.
3. Define the authoritative application-versus-workspace directory contract, including `cache`, `output`, templates, reports, history, snapshots, and SQLite sidecars.
4. Build a new Onedir candidate only after explicit EXE-build authorization; validate the candidate in a new staging directory without touching `build` or `dist` history.
5. Add a package manifest/hash/authenticity validation plan and prove that credentials, user data, browser profiles, development caches, and benchmark-only models are excluded.
6. Prepare disposable legacy Onefile migration fixtures for both database surfaces and verify restart, interrupted-operation recovery, backup, rollback, and preservation of the external workspace.
7. Turn the Sprint 3 offline updater requirements in `RELEASE_GUIDE.md` into a design with explicit package schema, authenticity mechanism, downgrade policy, active-job lock, migration rollback, and application restart flow. Do not implement it in Sprint 1.

## Files and evidence reviewed

`AGENTS.md`, `RELEASE_GUIDE.md`, `CHANGELOG.md`, `version.json`, `PSA_Automation.spec`, `requirements.txt`, `requirements-build.txt`, `tools/prepare_portable_distribution.py`, `models/model_registry.json`, model metadata/licenses, `app.py`, resource/bootstrap/path/database/AI/PeopleSoft modules, `.venv` package metadata, local workspace metadata, and the complete source regression suite.

This audit created no release artifact and performed no deployment.
