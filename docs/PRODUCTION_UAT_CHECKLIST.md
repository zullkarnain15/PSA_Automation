# Production UAT Checklist — Sprint 4/5

## Pilot Sprint 5

Kandidat 1.0.0-rc.1 berada di releases/pilot-1.0.0-rc.1. Catat hash ZIP, nama operator, versi Windows/Edge dan apakah akun berhak administrator. Gunakan Full Release untuk instalasi awal. Untuk uji Application Update siapkan pula salinan baseline 0.1.0. Setelah restart ke RC, pilih Component Update dan cek hash model serta Update History. Jalankan seluruh butir manual di bawah pada profil uji, dengan data sintetis dan portal mock. Lampirkan hasil setiap modul, bukti cetak/PDF, rollback serta keputusan operator.

## Status remediation 2026-12-17

Kandidat yang dipakai: `build/sprint4-remediation-onedir-20261217-203000/PSA_Automation`. Source regression 3x, frozen self-test, active-job unit test, fixture migration, dan updater Application/Component/Full pada disposable sudah PASS. Clean Windows, manual UAT seluruh menu, dan fault injection Windows tetap **NOT TESTED**; akibatnya production release tetap **BLOCKED**.

Bukti rinci berada di `docs/RELEASE_VALIDATION_REPORT.md`. Checklist di bawah tetap harus diisi operator pada clean Windows; jangan mencentang item tanpa log, screenshot, atau exit code yang dapat ditelusuri.

Checklist ini wajib dijalankan pada salinan Onedir kandidat, bukan production. Tidak boleh ada Python requirement, download runtime, atau transaksi PeopleSoft production.

## Identitas dan persiapan

- [ ] Catat path candidate, `version.json`, build timestamp, Windows version, Edge version, dan operator.
- [ ] Pastikan backup Workspace lengkap, termasuk database `-wal`/`-shm` bila ada.
- [ ] Pastikan `bootstrap.json` menunjuk Workspace uji; jangan gunakan `D:\PSA_DATA` sebagai target test.
- [ ] Pastikan aplikasi legacy Onefile dan Workspace asli tetap utuh.
- [ ] Pastikan mock portal dipakai untuk Playwright.

## Clean Windows

- [ ] Mesin uji tidak memiliki Python, virtual environment, source tree, atau development cache.
- [ ] Jalankan `PSA_Automation.exe` tanpa administrator bila kebijakan IT mengizinkan.
- [ ] Tidak ada console window yang tidak diperlukan.
- [ ] Startup, close, dan restart berhasil.
- [ ] Microsoft Edge existing terdeteksi; tidak ada browser download.
- [ ] Semua model/OCR lokal ter-load tanpa internet.
- [ ] Catat startup time dan RAM idle.

## Workspace dan migrasi

- [ ] Jalankan legacy Onefile hanya pada salinan Workspace.
- [ ] Jalankan Onedir pada salinan yang sama melalui `bootstrap.json`.
- [ ] Bandingkan file count, byte size, SHA-256 manifest, dan row count sebelum/sesudah.
- [ ] Verifikasi database utama schema 14 dan Create NIK schema 6.
- [ ] Uji fixture schema lama yang disetujui dan verifikasi backup/rollback.
- [ ] Verifikasi settings, history, templates, reports, logs, screenshots, output, dan cache tetap tersedia.
- [ ] Pastikan legacy package tidak dihapus sebelum migrasi PASS.

## Manual regression

Untuk setiap menu, catat PASS/FAIL, waktu, screenshot/log, dan alasan bila dilewati:

- [ ] Dashboard dan refresh data.
- [ ] BPJS Kesehatan — import/validation dengan data sintetis.
- [ ] BPJS Data IDN — import/validation dengan data sintetis.
- [ ] Upload Document dan PDF tools — scan, preview, export, queue, recovery.
- [ ] Create NIK — scan, extract, review, template, mock PeopleSoft.
- [ ] IDCraft Studio — template, label, PDF, preview, print spooler/printer availability.
- [ ] History — filter, detail, report/export.
- [ ] Settings — semua fungsi existing, workspace switch, restart.
- [ ] Application Update — Browse, validation, release notes, progress, history, error state.

## Offline updater

- [ ] Pilih ZIP valid lokal; status default sebelum memilih adalah `No Package Selected`.
- [ ] `Update Available` hanya tampil setelah manifest, signature, hash, compatibility, dan path validation PASS.
- [ ] Uji Full Release, Application Update, dan Component Update.
- [ ] Uji obsolete-file removal hanya pada Application Directory.
- [ ] Uji downgrade, duplicate, incompatible base, invalid signature/hash, corrupt ZIP, traversal, absolute path, symlink, dan workspace path; semuanya harus ditolak.
- [ ] Uji active-job blocking pada setiap modul.
- [ ] Uji file lock, permission denied, insufficient disk, interruption, updater crash, dan startup verification failure.
- [ ] Verifikasi backup, staging, transactional swap, automatic restart, Update History, dan rollback.
- [ ] Verifikasi updater self-update melalui staging/handoff.
- [ ] Verifikasi Workspace dan database tidak berubah di luar migrasi yang disetujui.

## Security and release approval

- [ ] Verifikasi trusted public-key signature dan SHA-256 semua payload.
- [ ] Pastikan private signing key, credential, database, log, cache, user data, dan browser executable tidak berada dalam ZIP.
- [ ] Pastikan manifest tidak memiliki path User Workspace.
- [ ] Pastikan `version.json`, manifest, dan CHANGELOG konsisten.
- [ ] Simpan evidence setiap gate dan exit code test.
- [ ] Tandai setiap gate hanya PASS, FAIL, atau NOT TESTED.
- [ ] Jika satu mandatory gate FAIL/NOT TESTED, status produksi wajib BLOCKED.

## UAT sign-off

Candidate: ____________________  Version/build: ____________________  
Windows/Edge: __________________  Tester/date: ____________________  

Mandatory gates PASS:  [ ] Ya  [ ] Tidak  [ ] Belum diuji  
Production release:   [ ] Approved  [ ] BLOCKED  
Blocker/evidence reference: ______________________________________
