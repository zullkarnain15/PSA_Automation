# Sprint 4/5 - Remediation & Release Validation Report

Hasil lanjutan Sprint 5 untuk kandidat 1.0.0-rc.1 tercatat di [laporan akhir](FINAL_RELEASE_REPORT.md). Matriks di bawah adalah baseline Sprint 4.

Tanggal validasi: 2026-12-17  
Status keseluruhan: **BLOCKED**  
Production dan `D:\PSA_DATA` tidak diubah. Seluruh pengujian memakai source, staging, atau salinan disposable.

## Kandidat dan hasil utama

Kandidat Onedir terbaru:

`build/sprint4-remediation-onedir-20261217-203000/PSA_Automation`

| Item | Hasil aktual |
|---|---:|
| Application version / build version | `0.1.0 / 0.1.0` |
| Ukuran distribusi | 556,893,599 bytes |
| Jumlah file | 2.712 |
| `PSA_Automation.exe` | 13,848,989 bytes |
| `PSA_Updater.exe` | 17,853,365 bytes |
| Model eksternal | 26,121,229 bytes |
| Package validation: missing/unexpected/forbidden | 0 / 0 / 0 |
| Frozen self-test + MODNet CPU inference | PASS |

`frozen-selftest.json` mencatat `status=PASS`, `frozen=true`, `CPUExecutionProvider`, MODNet load 0.203 s, inference 0.444 s, dan elapsed 2.455 s. MODNet FP32 dan YuNet FP32 tetap eksternal; RapidOCR tetap di `_internal`. Tidak ada browser Playwright yang dibundel.

## Root cause dan perbaikan

### Active-job false positive - diperbaiki

Root cause adalah `MainWindow.has_active_jobs()` membaca flag UI generik seperti `.busy`/`.automation_busy` dan status halaman yang dapat stale, termasuk alias `hires_dialog=self`. Flag tersebut bukan bukti worker masih berjalan sehingga aplikasi idle ditolak saat update.

Perbaikan di `src/psa_automation/ui/main_window.py`:

- hanya worker eksplisit yang sedang `running=True` yang dianggap pekerjaan aktif;
- pending queue, histori, flag UI stale, dan thread idle tidak memblokir;
- dialog Manage Hires dan PDF split diperiksa melalui worker aktual;
- alias dialog ke `self` diabaikan untuk mencegah false positive/recursion;
- `start_update()` melakukan pemeriksaan ulang sebelum handoff updater.

Bukti: `tests/test_active_job_detection.py` - 9 test PASS, mencakup idle/stale, worker aktif, dialog, semua worker yang terdaftar, dan PDF split.

### Regression flaky - diperbaiki pada fixture

Root cause test flaky adalah fixture Playwright memakai browser context/page bersama antar-test; state portal sintetis dan timing iframe dapat saling memengaruhi. Fixture sekarang membuat context/page baru per-test dan menutupnya setelah test. Tidak ada test yang di-skip, assertion yang dilemahkan, atau sleep tambahan.

Bukti: full `pytest -q` dijalankan 3 kali berturut-turut; ketiganya exit code 0 dan mencapai 100%. Test migrasi dan active-job juga PASS secara terpisah.

## Migrasi database

Fixture dibangun dari migration history aktual, bukan schema rekaan:

- database utama: migrasi sampai v13, data fixture, migrasi ke schema 14;
- Create NIK: migrasi sampai v5, data fixture, migrasi ke schema 6.

Keduanya memverifikasi data lama, tabel hasil migrasi, backup otomatis sebelum migration, serta rollback dengan menyalin backup. `tests/test_database_migration_validation.py`: 2 test PASS. Tidak ada database production yang disentuh.

## Frozen build dan updater

Build Onedir diulang menggunakan virtual environment build khusus dan `requirements-build.txt`. Artefak baru berada di staging terpisah dan tidak menimpa artefak production lama.

Pada salinan disposable, Settings > APPLICATION UPDATE berhasil melakukan Application Update melalui Browse, konfirmasi, penutupan aplikasi, handoff updater, startup verification, restart otomatis, dan penulisan Update History. Workspace tetap berada di lokasi bootstrap yang sama.

Headless validation pada salinan yang sama:

| Skenario | Status | Bukti |
|---|---|---|
| Application Update | PASS | target `0.1.1.post2`, startup verification dan history |
| Component Update | PASS | source/target kompatibel, update selesai 100% |
| Full Release | PASS | target uji `0.1.1.post3` |
| Obsolete-file removal | PASS | `obsolete-test.txt` terhapus dari Application Directory |
| Workspace protection | PASS | workspace tetap ada; 391 file termasuk history update |
| Update History | PASS | entry terakhir `SUCCESS`, package type sesuai |

Paket Full Release uji memiliki 2.712 file dan 1 obsolete file. Paket-paket uji memakai signing key disposable; ini bukan signing ceremony production.

## Fault injection dan recovery

| Skenario | Status | Catatan |
|---|---|---|
| Signature invalid, hash mismatch, path traversal | PASS (evidence Sprint 3) | Validasi existing tetap digunakan |
| Downgrade, duplicate, incompatible base | PASS (evidence Sprint 3) | Ditolak sebelum perubahan |
| Startup failure dan rollback | PASS (evidence Sprint 3) | Disposable rollback evidence |
| ZIP rusak | NOT TESTED pada kandidat remediation | Belum dijalankan ulang |
| File locked | NOT TESTED | Memerlukan fixture Windows terisolasi |
| Permission denied | NOT TESTED | Memerlukan ACL Windows terisolasi |
| Ruang disk tidak cukup | NOT TESTED | Tidak disimulasikan pada volume kerja |
| Interupsi backup/staging/install | NOT TESTED | Belum dijalankan |
| Updater crash/self-update handoff | NOT TESTED pada kandidat remediation | Belum disahkan ulang |

Gate fault injection lengkap tetap belum lulus karena item NOT TESTED di atas.

## Clean Windows dan manual UAT

Clean Windows tanpa Python belum tersedia. Karena itu startup tanpa Python, seluruh navigasi manual, printer/Print Spooler, PDF preview/export, batch OCR/IDCraft RAM, dan Playwright mock pada clean machine berstatus **NOT TESTED**. Prosedur pelaksanaan tersedia di `docs/PRODUCTION_UAT_CHECKLIST.md`.

## Mandatory release gates

| Gate | Status | Bukti/catatan |
|---|---|---|
| Dependency dan model | PASS | registry, hash, frozen self-test CPU |
| Source regression 3x | PASS | tiga full run exit code 0 |
| Frozen EXE | PASS | self-test dan model inference |
| Windows bersih tanpa Python | NOT TESTED | lingkungan tidak tersedia |
| Legacy Onefile migration | NOT TESTED | preservation aktual + fixture schema 13->14 dan 5->6 PASS; migrasi executable legacy penuh masih perlu UAT |
| Manual regression seluruh modul | NOT TESTED | belum seluruhnya manual pada clean Windows |
| Updater UI end-to-end | PASS | Application Update dari Settings pada disposable |
| Application/Component/Full update | PASS | disposable package tests |
| Rollback/recovery lengkap | NOT TESTED | startup rollback existing PASS; fault matrix belum lengkap |
| Fault injection lengkap | NOT TESTED | lock/ACL/disk/interruption/crash |
| Package integrity/authenticity | PASS | staging/signature test PASS; signing ceremony production belum dilakukan |
| User data exclusion | PASS | scan candidate: database/log/credential/cache/browser 0 |
| Version/changelog consistency | PASS | production version tetap `0.1.0` |
| Performance lengkap | NOT TESTED | batch RAM, printer, dan clean-machine timing belum lengkap |

## Blocker dan kesiapan Sprint 5

Sprint 5 belum siap untuk production release. Blocker tersisa:

1. Sediakan Windows bersih tanpa Python dan jalankan manual UAT kandidat.
2. Lengkapi fault injection Windows: file lock, ACL, low disk, interruption, updater crash/self-update, dan recovery.
3. Jalankan manual regression seluruh menu, printer/PDF, batch OCR/IDCraft, dan Playwright mock pada kandidat.
4. Lengkapi bukti migrasi executable legacy Onefile end-to-end pada salinan, walaupun fixture migration PASS.
5. Lakukan final signing ceremony dan verifikasi package authenticity production.

Sampai semua item tersebut PASS dengan bukti, status produksi wajib **BLOCKED** dan tidak boleh deploy.



