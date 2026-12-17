# Sprint 2/5 - Laporan Packaging Onedir

Tanggal: 2026-12-17  
Status build kandidat: **PASS**  
Status produksi: **BLOCKED** - artefak belum boleh dideploy sebelum gate clean-machine, legacy migration, authenticity, update/rollback, dan validasi manual printer/PDF terpenuhi.

## Kandidat build

- Staging: `build\sprint2-onedir-20261217-165200`
- Paket: `build\sprint2-onedir-20261217-165200\PSA_Automation`
- Build environment: `build\sprint2-build-env-20261217-163905`
- Python: `3.14.6` AMD64
- PyInstaller: `6.22.3`
- Platform build: Windows build `26300`
- Application/build version: `0.1.0` / `0.1.0`
- Database schema metadata: `14`
- Release channel: `unreleased`

Dependency yang terpasang di environment bersih sesuai deklarasi: CustomTkinter 5.2.2, tkcalendar 1.6.1, openpyxl 3.1.5, Pillow 12.3.0, pytest 9.2.0, Playwright 1.66.0, keyring 25.7.0, PyMuPDF 1.28.2, NumPy 2.5.5, OpenCV headless 5.1.0.95, ONNX Runtime 1.32.0, RapidOCR 3.10.0, WinRT OCR packages 4!10.0.28000.2957, dan PyInstaller 6.22.3. `pip check` PASS.

Environment lengkap disimpan di staging melalui `build-environment.json` dan `pip-freeze.txt`.

## Ukuran distribusi

| Komponen | Ukuran |
|---|---:|
| `PSA_Automation.exe` | 13,392,074 bytes / 12.78 MiB |
| `_internal` | 485,112,927 bytes / 462.65 MiB |
| `assets` di root kontrak portable | 4,873,406 bytes / 4.65 MiB |
| `models` eksternal produksi | 26,138,993 bytes / 24.93 MiB |
| Dua model produksi MODNet + YuNet | 26,121,229 bytes / 24.92 MiB |
| Total package | 529,245,581 bytes / 504.70 MiB |
| Jumlah file | 2,700 |

Komponen besar di `_internal` adalah Playwright driver `node.exe` (99.94 MB), OpenCV (90.04 MB), FFmpeg OpenCV (41.17 MB), PyMuPDF (26.30 MB), ONNX Runtime, dan NumPy/OpenBLAS. `node.exe` adalah runtime driver Playwright, bukan browser.

Model AI produksi tetap berada di luar executable dan `_internal`:

- `models/id_card/modnet.onnx`: 25,888,640 bytes, MODNet FP32.
- `models/id_card/yunet.onnx`: 232,589 bytes, YuNet FP32.
- Registry version `1.2.0`, schema `1`; size dan SHA-256 keduanya cocok.

RapidOCR memakai tiga model lokal di `_internal/rapidocr/models` karena adapter existing menggunakan default model directory RapidOCR: `ch_ppocr_mobile_v2.0_cls_mobile.onnx`, `PP-OCRv6_det_small.onnx`, dan `PP-OCRv6_rec_small.onnx`. Ketiganya tersedia di package dan tidak ada download runtime.

## Validasi package

`package-validation.json` dan `package-manifest.json` menunjukkan:

- Semua required path ada.
- Tidak ada `.onnx` tak dikenal.
- Tidak ada database, SQLite, log, browser profile, cache development, atau user-data file terlarang.
- Tidak ada browser executable Chromium, Firefox, atau WebKit. Hanya Playwright `node.exe` yang dibundel.
- `version.json`, registry, model metadata, license, assets, templates, dan hash manifest tersedia.

Build pertama sengaja gagal pada validasi karena assembler belum menyalin `assets`, `yunet_model_info.json`, dan `YUNET_LICENSE.txt`. Tooling packaging diperbaiki, lalu build final di staging baru berhasil PASS. Staging gagal dipertahankan sebagai evidence dan tidak dipakai sebagai release.

## Hasil pengujian

| Pengujian | Hasil |
|---|---|
| Full source regression pada build environment | **PASS**, 271 test, exit code 0 |
| `pip check` | **PASS** |
| Frozen self-test | **PASS**, `frozen: true`, exit code 0 |
| Frozen MODNet | **PASS**, CPUExecutionProvider only; load 0.162 s, inference 0.381 s |
| Registry size/SHA-256 final package | **PASS** untuk MODNet dan YuNet |
| RapidOCR local initialization/read | **PASS**; model lokal ditemukan dan read blank image selesai |
| Windows OCR initialization/read | **PASS** pada host dengan language pack tersedia |
| Playwright mock portal dan upload mock | **PASS** dengan marker `integration`; Edge existing terdeteksi |
| Workspace test copy | **PASS**; salinan 46,988,046 bytes tidak mengubah source workspace |
| Main database preservation | **PASS**; schema 14 dan seluruh row counts sama |
| Create NIK database preservation | **PASS**; schema 6 dan seluruh row counts sama |
| Frozen UI startup | **PASS**; window title `PSA AUTOMATION`, input idle, sekitar 5.26 s |
| Frozen UI idle memory | **MEASURED**; working set sekitar 132.54 MiB, private memory 340.46 MiB |

Pengujian UI dilakukan dengan `LOCALAPPDATA` dan workspace salinan terisolasi. Workspace asli `D:\PSA_DATA` tidak dipakai oleh frozen UI test dan tidak diubah.

## Warning dan keterbatasan

- PyInstaller melaporkan optional `rapidocr.inference_engine.tensorrt` tidak dapat dikoleksi karena TensorRT tidak terpasang. Ini expected untuk target CPU dan bukan blocker selama ONNX Runtime CPU path tetap PASS.
- Ada `SyntaxWarning` dari dependency pihak ketiga RapidOCR/tkcalendar; tidak ada error runtime pada test yang dijalankan.
- Frozen self-test dan UI test dijalankan pada host yang masih memiliki Python; clean Windows tanpa Python belum terverifikasi.
- Print Spooler, PDF menu, manual navigation seluruh halaman, dan non-admin acceptance belum diverifikasi secara manual.
- Migrasi dari legacy Onefile, updater, authenticity/signature, downgrade blocking, update rollback, dan failure recovery belum diuji. PSA_Updater.exe belum dibuat sesuai batasan Sprint 2.

## Status dan kesiapan Sprint 3

**Sprint 2 build: PASS. Production release: BLOCKED.** Kandidat Onedir siap menjadi input desain dan pengujian Sprint 3, tetapi belum menjadi paket produksi.

Sprint 3 harus memulai dari staging final ini dan menambahkan manifest package yang ditandatangani, validasi authenticity/compatibility/downgrade, backup workspace lengkap, active-job lock, application update flow, component update flow, migration rollback, dan restart otomatis. User Workspace tidak boleh pernah diganti atau dihapus.

Tidak ada production deployment pada Sprint 2.
