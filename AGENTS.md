# Project Rules

## EXE Build Authorization

- Do not build, rebuild, package, or replace the PSA Automation EXE unless the user explicitly requests an EXE build in the current conversation.
- Code changes, tests, mock runs, and diagnostics do not imply permission to build the EXE.
- When an EXE build would be the next step but has not been requested, report that the source is ready and wait for explicit authorization.

## Release and Packaging

- Read `RELEASE_GUIDE.md` before any build, packaging, version bump, update, or production release.
- Never release if any mandatory validation or test fails.
- Packaging tasks must not change business logic.
- Documentation-only audits do not authorize an EXE build, packaging, update, or deployment.
