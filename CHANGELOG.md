# Changelog

All notable changes to PSA Automation are recorded here. Historical versions are not reconstructed from commit names; none are recorded in this repository yet.

## [Unreleased]

### Added

- Standardized the production release SOP in `RELEASE_GUIDE.md`.
- Added `version.json` for application, build, database, dependency, model, and channel metadata.
- Defined portable PyInstaller Onedir packaging with external, integrity-checked AI models.
- Documented that IDCraft Studio must retain its PDF menu alongside direct Windows Print Spooler printing.

### Changed

- Packaging configuration and the portable assembler now target Onedir staging directories. No business logic was changed.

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
