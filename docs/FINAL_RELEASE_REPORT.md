# PSA Automation 1.0.0-rc.1 — hasil pilot Sprint 5

**Keputusan produksi BLOCKED.** Kandidat tersedia untuk pilot internal. Build menggunakan environment Sprint 2 dan baseline Onedir Sprint 4. Versi produk dan file Windows pada kedua EXE adalah 1.0.0-rc.1. Metadata aplikasi, generator manifest dan Settings menggunakan version.json.

## Distribusi

Folder releases/pilot-1.0.0-rc.1 terpisah dari Workspace dan staging build/s5-rc1. Total Onedir 556.897.484 byte, 2.712 file. Pemindaian paket lulus dengan nol path wajib hilang, nol ONNX tambahan dan nol file terlarang yang terdeteksi.

| ZIP | Pemakaian | Payload | Byte ZIP |
|---|---|---:|---:|
| Full Release | Ekstrak ke Application Directory baru | 2.712 | 270.700.022 |
| Application Update | Baseline 0.1.0 ke 1.0.0-rc.1 | 4 | 31.493.498 |
| Component Update | RC ke RC, pemasangan ulang model dengan bobot asli | 9 | 24.147.745 |

Setiap ZIP berisi update_manifest.json dengan release notes, ukuran, SHA-256 dan signature Ed25519 pilot. Tool membaca kembali seluruh payload dan memverifikasinya. SHA256SUMS.txt berisi hash ketiga arsip. Untuk produksi diperlukan build dengan public key produksi dan penandatanganan operator resmi.

## Gate dan bukti

| Gate | Status | Bukti dan cakupan |
|---|---|---|
| Integritas distribusi, dependensi dan model | PASS | build/s5-rc1/package-validation.json, verifikasi signature dan seluruh payload saat perakitan |
| Instalasi pertama dan frozen EXE | PASS | Self-test model CPU dari Full Release hasil ekstraksi, build/s5-legacy/first-install.json |
| Regresi seluruh modul pada baseline | PASS | Tiga putaran Sprint 4. Suite baru yang ditargetkan pada recovery lulus 7 kasus |
| Migrasi executable legacy | PASS | Onefile membuat Workspace sintetis melalui profil LOCALAPPDATA terisolasi. RC membuka Workspace lewat bootstrap yang sama. Database utama schema 9 ke 14 dan Create NIK 4 ke 6. Kedua integrity_check menghasilkan ok, dump kedua backup migrasi identik dengan database sebelum RC, settings.json identik |
| Proteksi saat file terkunci | PASS | Handle eksklusif Windows pada metadata menolak transaksi dan versi awal tetap tersedia |
| Permission denied dan disk penuh | PASS untuk simulasi | Injeksi PermissionError pada write probe dan free=0 pada disk_usage. Metadata awal dan sentinel Workspace terjaga |
| Interupsi staging dan backup | PASS untuk simulasi | Exception pada callback progress dan pemeriksaan instalasi setelah kegagalan |
| Crash setelah swap dan recovery | PASS untuk recovery manual | Child process keluar dengan kode 73 sebelum startup verification. Pemulihan folder previous mengembalikan metadata awal. Pemulihan otomatis setelah hard crash belum dibuktikan |
| Startup verification gagal dan rollback | PASS pada fixture | Target tanpa executable menghasilkan kegagalan dan versi awal pulih |
| Self-update updater frozen dan Application Update | PASS pada percobaan ulang | Percobaan awal gagal pada rename dengan WinError 5 dan baseline tetap 0.1.0. Peluncuran ulang dari direktori kerja TEMP berhasil. Hash updater terpasang identik dengan updater RC |
| Component Update model | PASS | Updater RC memasang ZIP model pada salinan yang telah di-update dan mencatat SUCCESS. Kedua transaksi Sprint 5 memakai mode tanpa restart interaktif. Restart dari Settings tercatat PASS pada Sprint 4 |
| Konsistensi update dari direktori kerja aplikasi | FAIL pada percobaan awal | Penyebab lock pertama belum terisolasi. Ulangi alur Settings pada PC pilot sebelum promosi |
| Startup dan penutupan sangat dini | FAIL | Menutup jendela saat CustomTkinter masih menerapkan warna titlebar memicu TclError. Startup dan penutupan normal setelah Dashboard siap berhasil |
| Clean Windows, non-admin dan manual UAT seluruh menu | NOT TESTED | Host pengujian memiliki Python. Gunakan docs/PRODUCTION_UAT_CHECKLIST.md pada PC pilot |
| Signing produksi dan persetujuan distribusi | NOT TESTED | Kandidat menggunakan trust anchor pilot |

Simpan bukti operator untuk printer fisik, preview/export PDF, OCR, template IDCraft, Playwright mock, responsivitas batch dan update dari Settings pada PC sasaran. Gunakan panduan instalasi di docs/USER_INSTALLATION_GUIDE.md.
