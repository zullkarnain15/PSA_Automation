# PSA AUTOMATION - Sprint 3

PSA AUTOMATION adalah aplikasi desktop Windows untuk import template BPJS, automasi PeopleSoft **BPJS Kesehatan on Behalf Admin** dan **Maintain BPJS Data IDN**, audit SQLite, History, Dashboard, dan export hasil.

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

Jika memakai PyInstaller, bundel source, `psa-automation-logo-v3.png`, `psa-automation-logo-v3.ico`, theme, dan migration saja. Gunakan file `.ico` tersebut sebagai icon EXE. Exclude folder browser/cache Playwright, Edge/Chromium, database/settings user, credential, log, screenshot, dan report. Edge diperiksa saat runtime; bila tidak tersedia aplikasi menampilkan pesan dan tombol login dinonaktifkan.

## Batasan validasi langsung

Locator login dan Data IDN dari requirement sudah diterapkan. Validasi langsung tetap diperlukan untuk struktur frame, result row, indikator busy, teks error lokal, dialog Correct History, serta portal-ready selector pada environment production.
