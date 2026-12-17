# Changelog

All notable changes to PSA Automation are recorded here. Historical versions are not reconstructed from commit names; none are recorded in this repository yet.

## [Unreleased]

### Added

- Added the offline `APPLICATION UPDATE` tab, signed ZIP package generator, independent `PSA_Updater.exe`, transactional installation, startup verification, backup, rollback, and update history. This remains an unreleased Sprint 3 implementation; no production version was invented or deployed.
- Added Ed25519 manifest validation and trusted public-key metadata. The private test signing key remains outside the repository.
- Added the reproducible Onedir build orchestrator and Sprint 2 packaging report.
- Included the declared RapidOCR local model assets in the frozen package for offline OCR initialization.
- Recorded the Sprint 1 release audit and explicit production blockers in `docs/RELEASE_AUDIT.md`.
- Standardized the production release SOP in `RELEASE_GUIDE.md`.
- Added `version.json` for application, build, database, dependency, model, and channel metadata.
- Defined portable PyInstaller Onedir packaging with external, integrity-checked AI models.
- Documented that IDCraft Studio must retain its PDF menu alongside direct Windows Print Spooler printing.

### Changed

- Packaging configuration and the portable assembler now target Onedir staging directories. No business logic was changed.
- Portable assembly now includes the complete production asset/model metadata and license contract.

### Fixed

- Prevented the portable assembler from copying into a non-empty destination.
- Removed the solid background strip below auto-cropped IDCraft Studio subjects.
- Kept the Manual Photo Editor preview and `SAVE ADJUSTMENT` action visible on scaled Windows displays.
- Added an optional `REMEMBER SOURCE FOLDER` preference for IDCraft Studio photo scanning.
- Fixed Print Label so a named printer is passed to the Windows `printto` action.

### Breaking changes

- A production package must be an Onedir distribution; the former Onefile layout is supported only as a migration source and rollback artifact.

### Migration notes

- Back up the complete selected workspace before an application update or database migration.
- Keep the legacy Onefile package untouched until the Onedir package passes frozen-EXE and migration validation.
- No production release or deployment was performed for this entry.
- Sprint 1 audit status is BLOCKED until the mandatory frozen-package, clean-machine, migration, update/rollback, authenticity, and user-data exclusion gates are verified.

### Sprint 4 validation — 2026-12-17

- Validated the Sprint 3 Onedir candidate against isolated copies of the actual legacy Onefile installation and Workspace; production was not modified.
- Recorded frozen startup/resource measurements, package exclusion checks, and current release-gate results in `docs/RELEASE_VALIDATION_REPORT.md`.
- Added the manual clean-Windows and production UAT procedure in `docs/PRODUCTION_UAT_CHECKLIST.md`.
- Production release remains BLOCKED: clean Windows, legacy schema migration, complete UI/updater E2E, fault injection, and repeatable regression stability are not yet all verified.

### Sprint 4 remediation — 2026-12-17

- Fixed the active-job false positive by basing protection on explicit live workers and added focused coverage for idle, active, dialog, and PDF-split workers.
- Isolated the Playwright portal fixture per test; the full regression suite passed three consecutive runs.
- Added migration validation fixtures from the actual migration history for main schema 13→14 and Create NIK schema 5→6, including backup and rollback-copy checks.
- Rebuilt the disposable Onedir candidate and verified frozen CPU model loading, Settings Application Update, Component Update, Full Release, obsolete-file removal, restart/startup verification, and Update History.
- Production release remains BLOCKED because clean-Windows UAT, complete manual regression, Windows fault injection, final production signing, and complete legacy executable migration evidence remain unverified.
## 1.0.0-rc.1 — pilot

Kandidat Onedir dengan metadata versi Windows, updater offline dan paket simulasi pemasangan ulang model FP32. Hasil pengujian pilot dicatat di docs/FINAL_RELEASE_REPORT.md.
