# Sprint 3/5 — Laporan Integrated Offline Updater

Tanggal: 2026-12-17  
Status implementasi: **SELESAI UNTUK UJI LANJUT**  
Status produksi: **BLOCKED** — belum ada deployment dan beberapa mandatory release gate belum terverifikasi.

## Hasil implementasi

- Tab `APPLICATION UPDATE` ditambahkan di dalam Settings existing. Settings lama tetap berada pada tab `GENERAL`; tidak ada menu utama baru.
- Tab menampilkan installed version, selected package version, ZIP + Browse, status validasi, release notes, progress, update history, dan `INSTALL UPDATE`.
- Default UI adalah `No Package Selected`; `Update Available` hanya ditampilkan setelah ZIP lokal lolos validasi.
- `PSA_Updater.exe` dibangun sebagai executable independen lightweight berbasis PyInstaller windowed.
- Main application meneruskan package ke updater, memeriksa active jobs, lalu keluar aman.
- Updater memakai handoff ke `%TEMP%` dan menunggu proses updater asal melepas lock Windows sebelum rename Application Directory.
- Instalasi menggunakan staging, candidate directory, backup application, backup workspace, verifikasi hash, atomic directory swap, startup verification, rollback, dan history.
- Update history disimpan di `workspace\config\update_history.json`; User Workspace tidak menjadi sumber atau target file package.
- Manifest mendukung `Full Release`, `Application Update`, dan `Component Update`, dengan source/target version, component versions, schema compatibility, file size/SHA-256, obsolete files, release notes, serta signature Ed25519.
- Public key tepercaya dibundel di `psa_automation/trusted_update_public_key.pem`; private signing key tidak berada di repository dan tidak masuk package.
- MODNet FP32 dan YuNet FP32 tetap eksternal. RapidOCR tetap di `_internal/rapidocr/models` sesuai adapter existing.

## Artefak kandidat

- Staging: `build\sprint3-onedir-20261217-185134`
- Application Directory: `build\sprint3-onedir-20261217-185134\PSA_Automation`
- Application version/build: `0.1.0` / `0.1.0` — tidak dinaikkan karena belum ada production release.
- Python: 3.14.6 AMD64; PyInstaller 6.22.3; Windows build 26300.
- Package validation: **PASS**; required paths ada, unexpected ONNX kosong, forbidden user/development files kosong.

## Ukuran aktual

| Komponen | Bytes | Perkiraan |
|---|---:|---:|
| `PSA_Automation.exe` | 13,847,219 | 13.21 MiB |
| `PSA_Updater.exe` | 17,854,223 | 17.02 MiB |
| `_internal` | 494,177,571 | 471.29 MiB |
| `assets` root | 4,873,406 | 4.65 MiB |
| `models` eksternal | 26,138,993 | 24.93 MiB |
| Total package | 556,892,687 | 531.16 MiB |
| Jumlah file | 2,712 | — |

Model produksi tetap 26,121,229 bytes: MODNet 25,888,640 bytes dan YuNet 232,589 bytes. Registry SHA-256 telah divalidasi oleh assembler.

## Pengujian yang dilakukan

| Gate / pengujian | Hasil | Catatan |
|---|---|---|
| Source regression suite | **PASS** | Seluruh test existing, 271 test, build environment bersih |
| `pip check` | **PASS** | Dependency build environment valid |
| PyInstaller Onedir build | **PASS** | Staging baru, tidak menimpa artefak lama |
| Frozen main self-test | **PASS** | `frozen: true`, external model, MODNet load 3.626 s dan inference 0.897 s pada run final |
| Package user-data exclusion | **PASS** | Tidak ada DB, log, browser profile, credential, atau cache development pada package validation |
| Signed Application Update | **PASS** | Disposable installation berpindah `0.1.0` → `0.1.1.post1`; backup dan startup verification berhasil |
| Frozen updater handoff | **PASS** | Disposable installation berpindah `0.1.1.post1` → `0.1.1.post2`; child updater menjalankan transaksi setelah lock dilepas |
| Component Update validation | **PASS** | Generator menghasilkan package valid dengan target application version tetap |
| Active-job blocking | **PASS** | Launch diblokir sebelum spawn updater |
| Invalid signature | **PASS** | Paket ditolak sebelum staging |
| ZIP payload hash mismatch | **PASS** | Paket ditolak sebelum perubahan file |
| Path traversal | **PASS** | Entry `../evil.txt` ditolak |
| Startup failure and rollback | **PASS** | EXE candidate sengaja rusak; versi tetap `0.1.1.post2`, history `FAILED`, failed evidence dipertahankan |
| Workspace protection | **PASS** | Protected top-level paths ditolak oleh manifest validator |

Semua update test memakai salinan instalasi dan workspace di `build\sprint3-update-test`; workspace produksi tidak digunakan.

## Gate yang belum terverifikasi

Status produksi tetap **BLOCKED** karena item berikut belum dilakukan atau belum memiliki bukti yang cukup:

- Clean Windows machine tanpa Python terpasang.
- Migrasi legacy Onefile → Onedir menggunakan salinan workspace legacy representatif.
- Automatic restart normal setelah update sukses; test yang tercatat menggunakan `--no-restart` untuk menjaga test harness terisolasi.
- Fault injection file locked, permission denied, ruang disk kurang, dan interupsi proses di tengah instalasi.
- Full Release package end-to-end dan update package yang benar-benar menghapus obsolete application files.
- Pengujian manual UI tab pada desktop Windows dan verifikasi seluruh navigasi Settings.
- Regression manual printer/PDF menu dan Playwright mock flow pada kandidat final.
- Authenticity key ceremony/signing dengan private key produksi; key yang dipakai adalah test key disposable di luar repository.

## Prasyarat Sprint 4

1. Jalankan seluruh gate yang masih BLOCKED pada mesin uji Windows bersih dan instalasi legacy copy.
2. Tambahkan test harness fault-injection untuk lock, permission, disk, interrupt, automatic restart, dan obsolete-file removal.
3. Review keamanan public-key distribution dan lakukan signing dengan private key release yang disimpan di luar repository.
4. Setelah seluruh gate PASS, lakukan approval release; jangan deploy dari kandidat ini sebelum itu.

