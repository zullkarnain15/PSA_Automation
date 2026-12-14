# PSA AUTOMATION - Sprint 3

PSA AUTOMATION adalah aplikasi desktop Windows untuk import template BPJS, automasi PeopleSoft **BPJS Kesehatan on Behalf Admin** dan **Maintain BPJS Data IDN**, pengolahan foto melalui **IDCraft Studio**, audit SQLite, History, Dashboard, dan export hasil.

## IDCraft Studio

**IDCraft Studio** adalah nama user-facing untuk modul pengolahan dan produksi foto ID. Navigasi memakai icon ID Card outline yang konsisten dengan aset PSA Automation. Empat tab existing tetap tersedia: **Photo Processing**, **Template Manager**, **Generate & Print**, dan **Production History**.

Background default foto baru menggunakan preset **Biru** dengan warna `#6486BF`. Warna Putih, custom HEX, dan transparan tetap tersedia; konfigurasi warna yang sudah tersimpan pada record lama tidak diubah.

Ukuran fisik foto processed ditetapkan `25,4 mm × 35,2 mm`. Output disimpan sebagai PNG `254 × 352 px` pada `254 DPI`, sehingga ukuran cetaknya exact dan menjadi satu-satunya spesifikasi ukuran yang digunakan oleh Template Manager saat fitur template diaktifkan. Interactive Crop tetap memakai bingkai 3:4; hasil crop ditempatkan pada canvas output sesuai ukuran fisik tersebut.

Rebranding ini hanya mengubah nama, icon, tooltip, dialog, dan dokumentasi yang terlihat pengguna. Page ID internal, database schema, cache directory, model registry ID, resource path, serta business logic tetap menggunakan kontrak existing agar kompatibilitas data dan proses lama tidak berubah.

## Create Employee ID — Extract & Review

Halaman **CREATE EMPLOYEE ID** memakai satu jendela terpadu untuk scan activity, ringkasan paket, Extract & Review, filter, dan tombol proses. Pada Sprint 1 halaman ini hanya melakukan scan, ekstraksi, validasi, dan review. Halaman ini tidak membuka PeopleSoft dan tidak memiliki tombol Create Employee ID. Pengguna memilih root tahun/request; scanner membaca struktur batch secara rekursif, menjadikan folder karyawan sebagai kandidat, menggabungkan PDF dan Excel dalam folder tersebut, dan mengabaikan folder processing/output yang ditentukan.

**SCAN PREVIEW** menampilkan jumlah PDF/Excel, status `NEW`, `ALREADY PROCESSED`, `CHANGED`, atau masalah paket. Nama folder disimpan sebagai `pairing_key` untuk pencocokan awal pada sprint PeopleSoft berikutnya dan tidak pernah dipakai sebagai `nama_lengkap`. SHA-256, versi ekstraksi, ukuran, modified time, path, dan status file disimpan di `data/review_data.db`; file dengan hash dan versi sama tidak di-OCR ulang, termasuk saat dipindahkan. **PROCESS NEW AND CHANGED ONLY** menggunakan manifest tersebut, sedangkan **FORCE REPROCESS** menjalankan ulang kandidat yang dipilih. **DELETE / RESET** tersedia di Scan Preview dan Extract & Review untuk menghapus riwayat database kandidat agar bisa dipindai dan diproses ulang; aksi ini tidak menghapus PDF atau Excel sumber. File sumber selalu read-only dan tidak dipindahkan, diganti, atau dihapus.

Untuk dokumen Kartu Keluarga, OCR memprioritaskan Nomor KK berlabel dan memvalidasinya sebagai 16 digit sebelum memakai fallback angka identitas pertama. Kode pos ikut diekstrak serta divalidasi sebagai 5 digit, termasuk pada scan landscape ketika urutan hasil OCR menempatkan nilainya sebelum label `Kode Pos`.

PDF dengan text layer dibaca langsung oleh PyMuPDF. PDF scan dirender sekitar 300 DPI, diproses lokal (grayscale, denoise, contrast/CLAHE, adaptive threshold, sharpen, dan deskew bila OpenCV tersedia), lalu dibaca oleh PaddleOCR bila tersedia atau RapidOCR/ONNX lokal dengan pemilihan orientasi kartu otomatis. Windows OCR offline menjadi fallback terakhir. Tidak ada API cloud dan gambar dokumen tidak dikirim keluar komputer.

**EXTRACT & REVIEW** mempertahankan urutan kolom Checkbox, Employee ID, Tanggal Create NIK, Nama, Cabang, Jabatan, Kelengkapan, Sumber, Catatan, dan Status. Rentang Tanggal Create NIK dapat difilter dengan input `DD/MM/YYYY` atau date picker berikon kalender. Employee ID dan Tanggal Create NIK tetap `—` pada Sprint 1 sampai proses Create NIK benar-benar diselesaikan. Double-click membuka form final dua kolom tanpa PDF preview; raw extraction tetap terpisah dari hasil edit manual, lengkap dengan source, page, confidence, fallback reason, conflict, reviewer, dan timestamp. Nama dari PDF KTP selalu diprioritaskan; C4 Excel hanya menjadi fallback bila nama tidak ditemukan di PDF, sedangkan nama folder tetap khusus `pairing_key`. Template Excel terbaru memakai C4 nama, C5 tanggal lahir, C6 tempat lahir, C7 provinsi lahir, C8 alamat KTP, C9 gender, C10 agama, C11 pendidikan, C12 status perkawinan, C13 NIK, C14 nomor SIM, C15/C17 masa berlaku SIM, C18 jabatan, C19 Salary Admin Plan, C20 cabang, C21 gaji pokok, C22 join date, C23 masa kontrak, C25 telepon, C26 email, C27 nomor rekening, C28 bank, C29 pemilik rekening, C30 NPWP, C31 Tax Status, C32 nama ibu, serta blok kontak darurat C33–C36 (nama, hubungan, telepon, dan alamat). Nilai formula tersimpan dipakai lebih dulu, dengan evaluator lokal untuk exact-match VLOOKUP dan referensi sel sederhana ketika cache kosong. Log batch terbaru ditulis ke `reports/extraction_log.csv`.

Checkbox antrean Create NIK tersedia untuk status `SIAP DIBUAT`, `REVIEW DISIMPAN`, serta `PERLU REVIEW` yang sudah memiliki kelengkapan 100%. Kandidat `TERBLOKIR`, `ERROR`, atau belum lengkap tetap tidak dapat dipilih. Status dan catatan review tetap ditampilkan agar konflik opsional dapat diperiksa sebelum otomasi panjang dijalankan.

Provinsi Lahir, Agama, dan Masa Kontrak tetap diisi sebagai deskripsi oleh karyawan. Sistem menormalkan deskripsi tersebut dan menyimpan `provinsi_lahir_code`, `agama_code`, serta `masa_kontrak_code` hasil mapping State, Religion, dan Contract Type PeopleSoft sebagai field turunan read-only untuk otomasi berikutnya. Variasi umum seperti `Islam`, `Kristen`, `Katolik`, serta format lama `P03 (Probation)` ikut dinormalisasi. Deskripsi yang tidak ada di mapping ditandai tidak valid dan mengubah kandidat menjadi `PERLU REVIEW`; kode tidak pernah dipercaya dari input manual.

## Upload Employee Document

Halaman **UPLOAD DOCUMENT** menyediakan Source Folder, Archive Folder, mode **Prepare & Upload**, **Prepare Only**, dan **Upload Prepared Files**, Scan & Preview, Start, Pause/Resume/Stop, Retry Failed, queue, KPI, activity log, serta export Excel.

Source dibaca read-only dari folder `NIK_NAMA KARYAWAN`, termasuk PDF dalam subfolder. Scanner mempertahankan NIK sebagai string, mengurutkan hasil secara deterministik, menghitung SHA-256, mengabaikan non-PDF, dan mencatat folder invalid, folder tanpa PDF, PDF corrupt, isi PDF duplikat, serta NIK duplikat.

PDF diproses memakai PyMuPDF dengan batas internal `1.050.000` byte. Seluruh PDF pada folder employee digabung berurutan berdasarkan nama/path, lalu halaman dipaketkan sebanyak mungkin ke setiap part. PDF besar otomatis di-split dan sisa halamannya boleh bergabung dengan PDF berikutnya. Halaman tunggal yang terlalu besar dioptimasi secara terkontrol. Checkbox **GUNAKAN NIK SEBAGAI PASSWORD PDF** aktif secara default sehingga setiap output dienkripsi AES-256 memakai NIK folder. Jika centang dilepas, field custom password menjadi aktif dan wajib diisi. Ukuran, password, jumlah halaman, dan integritas output selalu divalidasi ulang. Hasil yang tidak memenuhi batas/kualitas ditandai `NEEDS_REVIEW` dan tidak di-upload.

Maximum Split Size dapat diatur dalam KB atau MB (`1 MB = 1.000.000 byte`). Batas split pilihan user tidak mengubah hard limit upload PeopleSoft `1.050.000` byte. Output yang memenuhi batas split tetapi masih melebihi hard limit diarsipkan sebagai `NEEDS_REVIEW` dan tidak masuk queue `READY`. Ukuran file diperiksa kembali sesaat sebelum upload untuk mencegah file yang berubah setelah preparation ikut terkirim.

Tombol **PDF SPLIT FIXED / EXCEL** membuka preparation tool untuk master PDF. **Split by Fixed Pages** mendukung jumlah halaman tetap dengan mapping `NIK`/`NAMA` opsional. **Split by Excel Mapping** memakai `NIK`, `NAMA`, `START_PAGE`, dan `END_PAGE`, memblokir overlap, duplicate NIK, range invalid, serta unmapped page yang belum disetujui. Output mapped dibuat di `<workspace>/PDF_Split/<mode>/Batch_.../NIK_NAMA/`; tombol **USE AS UPLOAD SOURCE** hanya mengarahkan folder tersebut ke Source Folder dan tidak memulai upload. Split tanpa employee mapping menghasilkan nama generic dan tidak dianggap siap upload. Report tetap menggunakan **EXPORT REPORT** existing setelah preparation membuat upload queue; tidak ada Split Report Excel terpisah.

Arsip permanen memakai pola berikut dan tidak menimpa hasil lama:

```text
Upload_Staging/2026/90000000001_EMPLOYEE SAMPLE/
  90000000001_001.pdf
  90000000001_002.pdf
```

Mapping source, hash, part, ukuran, pilihan proteksi, status, attempt, timestamp upload, serta error tersimpan di SQLite. Source dengan path, SHA-256, dan pilihan proteksi yang sama direuse secara idempotent; source berubah atau pilihan proteksinya berbeda mendapat nomor part baru. `SUCCESS` dilewati saat resume. Crash ketika status upload belum pasti dipulihkan sebagai `VERIFY_REQUIRED`, tidak ikut Retry Failed otomatis.

Alur PeopleSoft menggunakan session/login yang sama: **Workforce Administration → Job Information → Upload Employee Document Files → NIK + Enter → Add Attachment → Upload → Save**. Saat berpindah NIK aplikasi memakai **Return to Search**. Edge ditutup setelah queue selesai. Setelah Upload, aplikasi menunggu link dinamis `ATTACHVIEW$...` dengan nama file yang tepat. Jika link sudah muncul, aplikasi klik Save dan menganggap berhasil selama PeopleSoft tidak menampilkan error atau dialog penolakan; indikator `SAVED_win0` tidak diwajibkan.

Satu **Attachment Description** disimpan per batch dan diterapkan ke setiap attachment dengan mencocokkan suffix baris `ATTACHVIEW$n` ke `SAG_ATTCH_DOC_H_DESCR200$n`. Jika field deskripsi tidak ditemukan atau nilainya tidak dapat diterapkan, Save tetap dilanjutkan. Upload yang berhasil dicatat sebagai `SUCCESS` dengan warning `DESCRIPTION_NOT_FILLED` pada tabel dan report.

## Instalasi dan menjalankan aplikasi

Prasyarat: Windows 10/11, Python 3.11+, Microsoft Edge desktop, dan akses PeopleSoft.

```powershell
cd D:\PSA_Automation
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Pada pembukaan pertama, aplikasi meminta satu **Folder Kerja** di disk lokal. Aplikasi lalu membuat `config/`, `data/`, `logs/`, `reports/`, dan `screenshots/` serta menginisialisasi `data/psa_automation.db` secara otomatis. Lokasinya disimpan di `%LOCALAPPDATA%\PSA Automation\bootstrap.json` dan dapat diubah dari halaman Settings. Perubahan folder berlaku setelah aplikasi dibuka ulang; database lama tidak dipindahkan atau dihapus.

Playwright menggunakan Edge lokal dengan `channel="msedge"`. Jangan menjalankan perintah instalasi browser Playwright; Chromium, Edge, profile browser, cookie, database user, settings user, credential, log, screenshot, dan report lama tidak dibundel.

## Settings dan login

Isi **PeopleSoft Base URL**, mode browser (`visible` adalah default), timeout, dan folder output. Selector login sudah menjadi bawaan aplikasi: `#userid`, `#pwd`, dan `button[name="submit"]`. `Portal Ready Selector` bersifat opsional.

Kedua halaman BPJS memakai komponen login yang sama:

1. Import batch, lalu isi Username dan Password.
2. Klik **LOGIN & PROSES** untuk membuka Edge, login otomatis, dan memproses seluruh PENDING.
3. Edge selalu tampil agar proses dapat dipantau. Session yang sama dipakai selama batch.
4. Jika credential salah atau login gagal, perbaiki input lalu klik **LOGIN & PROSES** kembali.

Password tersembunyi secara default, hanya berada sementara di memory, dan dibersihkan setelah login berhasil/gagal. Password tidak ditulis ke Settings, SQLite, log, screenshot, report, command line, atau environment. Opsi **Ingat username** hanya menyimpan username.

## Import dan modul

File Excel sumber dibaca tanpa dimodifikasi. Identifier harus bertipe Text agar nol di depan tetap utuh.

BPJS Kesehatan menjalankan navigasi menu, pencarian NIK, pemeriksaan existing values, policy conflict, Save, lalu baca ulang.

Navigator mendukung ID klasik dan link folder production (`pt_fname`/`FolderPath`). Setelah NIK diisi, pencarian selalu dijalankan dengan tombol **Enter** agar tidak salah mengeklik tombol Search/Return lain. Policy default `overwrite` mengganti isi lama menggunakan `Ctrl+A`, hapus, isi nilai baru, dan verifikasi ulang. Edge ditutup otomatis setelah seluruh antrean **LOGIN & PROSES** selesai.

BPJS Data IDN menjalankan:

```text
Maintain BPJS Data IDN (SAG_BPJS_PYE)
-> cari NIK
-> Correct History
-> isi hubungan keluarga
-> tunggu reload dan cari ulang locator
-> isi nomor registrasi, status, Effective Date, kelas, BPJS Number
-> Save
-> baca ulang enam field
```

Flow Data IDN tidak memakai Add Row dan tidak menuju menu Jamsostek. Effective Date disimpan internal sebagai `YYYY-MM-DD`, lalu diketik eksplisit sebagai `MM/DD/YYYY`. Hubungan keluarga, status (`A`/`I`), dan kelas (`1`/`2`) dipilih berdasarkan value.

## Existing value, status, Stop, Retry, dan Resume

Policy default `stop_and_review`: existing kosong diisi, existing sama menghasilkan `NO_CHANGE` tanpa Save, existing berbeda menghasilkan `CONFLICT` tanpa overwrite/Save.

Status operasi: `PENDING`, `PROCESSING`, `SUCCESS`, `NO_CHANGE`, `CONFLICT`, `FAILED`, `VALIDATION_FAILED`, dan `CANCELLED`. **STOP** memakai cancellation token dan berhenti pada safe point. Retry otomatis hanya untuk error teknis aman; credential salah, MFA, conflict, validation error, dan verification mismatch tidak diretry otomatis.

Saat startup, operasi lama `PROCESSING` dipulihkan menjadi `FAILED / INTERRUPTED_PREVIOUS_RUN` dengan tanda `session_recovered`. Resume melewati `SUCCESS`, `NO_CHANGE`, dan `CONFLICT`; hanya `PENDING` diproses biasa. **ULANGI GAGAL** secara eksplisit mengulang `FAILED/CANCELLED` dan seluruh attempt tetap tercatat.

## History, Dashboard, export, dan screenshot

Dashboard membaca SQLite nyata dan menampilkan file terakhir, seluruh status, serta progres terpisah kedua modul. History menggabungkan BPJS Kesehatan, BPJS Data IDN, dan Upload Document; seluruhnya dapat difilter menurut rentang Tanggal Mulai/Tanggal Akhir, module, status, dan NIK penuh. Kedua tanggal memakai calendar picker existing, mendukung salah satu batas dikosongkan, dan dihitung sebagai tanggal kalender Asia/Bangkok yang inklusif. Detail BPJS menampilkan source/existing/applied/verification dan field audit, sedangkan detail Upload Document menampilkan source, arsip, part, ukuran, status, error, serta attempt history.

**EXPORT EXCEL** pada History tidak memerlukan pemilihan baris dan membuat `PSA_History_YYYYMMDD_HHMMSS.xlsx` berdasarkan seluruh hasil filter aktif. Sheet `Summary` mencatat filter dan jumlah data, sedangkan sheet `History` memuat hasil gabungan BPJS dan Upload Document. Export memuat NIK penuh sesuai kebutuhan operasional, tetapi tidak memuat credential, cookie, session token, KTP/KK lengkap, atau field sensitif lain.

Screenshot kegagalan tersimpan di folder Settings (default `screenshots/`) dengan nama aman. Untuk kegagalan login, password field dikosongkan sebelum capture.

## Test

```powershell
python -m pytest
```

Suite default memakai fake PeopleSoft dan tidak mengakses production. Cakupannya meliputi dua fake end-to-end BPJS, login/security, Data IDN mapping, format tanggal, leading zero, conflict, no-change, save verification, retry, Stop, recovery/resume, History repository, Dashboard, masking, export, scanner dokumen, split/compress PDF, archive idempotent, SQLite upload queue, crash recovery, dan worker UI.

Portal HTML lokal untuk menguji alur Playwright asli tersedia di `tools/peoplesoft_mock/index.html`. Gunakan username `mock_user` dan password khusus mock `test123`; jangan gunakan credential production. Jalankan pengujian browser dengan `python -m pytest -q -m integration tests/test_playwright_mock_portal.py`.

Mock khusus Upload Employee Document tersedia di `tools/employee_document_mock/index.html` dan dapat diuji tanpa akses production:

```powershell
python -m pytest -q -m integration tests/test_upload_peoplesoft_mock.py
```

## Packaging tanpa browser

Packaging produksi wajib mengikuti [RELEASE_GUIDE.md](RELEASE_GUIDE.md): gunakan PyInstaller Onedir, simpan model AI dan template sebagai resource eksternal tervalidasi, dan jangan membundel Edge/Chromium, browser profile, database/settings user, credential, log, screenshot, report, atau cache. Edge diperiksa saat runtime; bila tidak tersedia aplikasi menampilkan pesan dan tombol login dinonaktifkan. IDCraft Studio tetap menyediakan menu PDF sekaligus mendukung cetak langsung melalui Windows Print Spooler.

## Batasan validasi langsung

Panduan Create NIK / Manage Hires sampai Add Job, batas recovery, referensi yang
masih diperlukan, dan checklist uji satu kandidat tersedia di
[Manage Hires Step 1](docs/manage-hires-step1.md).

Locator login dan Data IDN dari requirement sudah diterapkan. Validasi langsung tetap diperlukan untuk struktur frame, result row, indikator busy, teks error lokal, dialog Correct History, serta portal-ready selector pada environment production.
