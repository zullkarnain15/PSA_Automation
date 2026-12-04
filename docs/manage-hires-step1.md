# Create NIK — Manage Hires sampai Add Job

## Status dan batas verifikasi

Implementasi source mencakup impor lima field bisnis, relasi ke review, validasi,
Save Person dengan checkpoint SQLite sebelum Add Job, Calculate Compensation,
upload foto, serta Save Job. Semua tahap memakai satu sesi browser dan worker
berurutan. Pengujian lokal memakai data sintetis dan HTML lokal; tidak membuat
kandidat produksi. Tidak ada build EXE pada pekerjaan ini.

**Belum terverifikasi di PeopleSoft kantor.** Adapter saat ini tidak menyatakan
`STEP 1 SELESAI` karena indikator persistensi Job dan foto belum tersedia.
Sesudah Save Job, hasil tetap `PERLU VERIFIKASI HASIL SIMPAN`. Jika Save timeout,
checkpoint dan status tersebut dipertahankan; Save tidak diklik ulang otomatis.

Retry setelah Person tersimpan dapat melanjutkan Add Job bila checkpoint belum
pernah membuka Job dan NIK server cocok. Setelah `JOB_OPENING` atau tahap Job
berikutnya, retry melakukan pemeriksaan kandidat/NIK lalu berhenti untuk
rekonsiliasi manual. **Resume otomatis Job/kontrak yang sudah dimulai belum
tersedia** sampai indikator keadaan tersimpan dapat dipastikan. Jangan mengubah
checkpoint secara manual atau menghapus NIK untuk memaksa proses ulang.

## Referensi yang belum tersedia di workspace

Audit pada 4 Desember 2026 tidak menemukan keenam berkas sumber berikut:

- `CREATE NIK.json`
- `STEP 1 MANAGE HIRE.docx`
- `recording 2.txt`
- `reocrd 2.docx.docx`
- `SAG_MANAGE_HIRE_2173.xlsx(1).xlsx`
- `Tampilan manage Hire.pdf.pdf`

Daftar selector dalam prompt dapat dibandingkan dengan source. Selector tambahan
yang sudah terdapat pada implementasi sebelumnya belum dapat dicocokkan kembali
ke berkas asli, khususnya navigasi menu, riwayat alamat KTP, serta label tab dan
pagination. Tidak ada selector baru hasil tebakan yang ditambahkan dalam audit
lanjutan ini. Sediakan rekaman yang sudah disamarkan sebelum validasi produksi.

## Uji manual satu kandidat di komputer kantor

Lakukan hanya untuk kandidat yang memang diizinkan diproses. Jangan gunakan
kandidat produksi sebagai percobaan otomatis. Catat hasil setiap langkah;
hentikan jika identitas, nilai, atau keadaan simpan tidak cocok.

1. Buka Settings. Periksa Base URL, timeout, dan format tanggal session
   (`%m/%d/%Y` atau `%d/%m/%Y`). Periksa preview Foto Default. Foto bawaan adalah
   siluet generik JPG berlatar putih, maksimal 300.000 byte. Ganti foto bila
   diperlukan; salinan disimpan di `%LOCALAPPDATA%/PSA Automation/data/create_nik`.
   Memindahkan sumber foto tidak boleh memutus salinan aplikasi.
2. Pada Create Employee ID, ekstrak dan simpan review kandidat. Lengkapi nama,
   Joint Date, data personal, alamat KTP terstruktur, telepon, agama, pendidikan,
   Salary Admin Plan, Grade, Compensation dan Employee Class `Contract`/`CTR`.
   Kode `08` dan nomor telepon harus tetap berupa teks. Konfirmasi Effective Date
   Nama dan Personal melalui Save Review sesuai aturan kantor. Tidak ada fallback
   ke tanggal hari ini atau angka contoh rekaman.
3. Buka **MANAGE HIRES / CREATE NIK**, lalu **IMPORT MANAGE HIRES**. Header dicari
   berdasarkan nama, termasuk bila ada pada baris kedua. Cek ringkasan baru,
   sudah ada, dilewati (EmplID), konflik, serta nomor baris tidak valid. Hanya
   Nama, Start Date, Jabatan, Lokasi, Company yang diambil sebagai data bisnis.
   EmplID `0` juga dilewati. Untuk tanggal teks ambigu, ubah sumber menjadi
   tanggal Excel atau `YYYY-MM-DD`.
4. Import ulang berkas yang sama: tidak boleh ada duplikasi. Perbedaan detail
   untuk Nama + Start Date yang sama harus tampil sebagai konflik. Periksa
   **TINJAU KONFLIK**; data tidak ditimpa otomatis. Bila beberapa review cocok,
   pilih ID review setelah memastikan identitas dan gunakan **HUBUNGKAN**.
5. Pilih satu kandidat, tekan **VALIDASI**, lalu lengkapi semua field yang disebut
   pada **REVIEW DATA**. Jangan lanjut jika relasi ambigu atau ada konflik.
6. Login dan mulai proses. Pastikan hanya satu session berjalan. Amati pencarian
   Workforce Administration → Personal Information → Manage Hires. Start Date
   harus mengisi tanggal awal/akhir sesuai format session. Setelah Refresh,
   periksa Nama + Start Date pada baris yang sama, termasuk seluruh halaman
   hasil. Hasil ganda harus berhenti untuk review.
7. Pada Add Person, periksa nama, kedua effective date, tanggal lahir, provinsi,
   tempat lahir, gender, pendidikan, marital status, alamat KTP, telepon, agama.
   Alamat KTP yang sudah ada harus dipakai kembali. Nilai terlalu panjang harus
   ditolak, bukan dipotong.
8. Setelah Save Person dan popup selesai, periksa NIK pada detail Manage Hires.
   Sebelum Add Job, NIK dan waktu Create NIK harus sudah tampil di aplikasi.
   Waktu disimpan sebagai timestamp UTC ISO. Jika Stop diminta setelah server
   menyimpan Person, NIK tetap harus tercatat. Retry tidak mengubah timestamp.
9. Pada Add Job, periksa First Job (`FST`), Employee Class (`CTR`), dan nomor
   kontrak. Tombol Next Contract Number tidak boleh diklik bila nomor sudah ada.
   Jika label Contract Number tidak dapat dibaca, berhenti dan catat HTML/label
   sebenarnya; jangan membuat selector tebakan atau menekan Next lagi.
10. Periksa Salary Admin Plan, Grade, Compensation; pastikan **Calculate
    Compensation** benar-benar diklik. Amati loading dan popup sampai selesai.
11. Pada Employee Photo, pastikan file input dan tombol Upload berada dalam modal
    yang sama. Upload harus selesai sebelum Save Job. Error upload harus
    menghentikan proses tanpa Save Job.
12. Setelah Save Job, catat seluruh popup dan keadaan akhir. Buka ulang data
    melalui alur resmi kantor untuk memeriksa bahwa Job, kontrak, Compensation,
    dan foto benar-benar tersimpan. Tidak adanya popup atau tertutupnya modal
    upload saja tidak cukup sebagai bukti. Aplikasi tetap menampilkan **Perlu
    verifikasi hasil simpan** sampai indikator persistensi ini diimplementasikan.
    Jangan menjalankan tahap onboarding setelah Add Job.

## Observasi kantor yang diperlukan

- HTML/label Contract Number, termasuk keadaan kosong dan sudah tersimpan.
- Halaman akhir Save Job: penanda Job tersimpan, identitas/NIK, nomor kontrak,
  foto tersimpan, dan cara membaca ulang tanpa membuat Job baru.
- Frame aktif, indikator loading/postback, tab serta navigasi/riwayat alamat.
- Pagination nyata, header Start Date dan nama pada detail kandidat.
- Popup informasi/error lokal, termasuk popup terlambat dan Save timeout.
- Konvensi effective date, format angka Compensation, kode pendidikan/agama,
  dan format tanggal session yang benar.

   Saat ekstraksi KTP, alamat dipecah menjadi Jalan, RT/RW, Kelurahan,
   Kecamatan, dan Provinsi. Kabupaten/Kota dibaca dari header KTP di bawah
   Provinsi (contoh `DKI JAKARTA` lalu `JAKARTA SELATAN`). Nama dipecah menjadi
   First/Middle/Last sesuai jumlah kata; nama satu kata memakai Last Name `.`.
   Saat mengisi State di PeopleSoft, hanya field Kode Provinsi KTP yang dikirim
   (`JR`, `JB`, dan seterusnya); teks nama provinsi tidak dikirim ke field State.
   Effective Date Nama dan Personal selalu mengikuti Join Date, Employee Class
   diisi `CTR`, dan Salary Grade mengikuti Salary Admin Plan.

Jangan sertakan password, cookie/session, atau data pribadi asli dalam fixture
atau source. Screenshot/HTML untuk diagnosis perlu disamarkan.

## Pengujian lokal

Hasil pada 4 Desember 2026:

- Run akhir seluruh suite lokal termasuk integrasi browser mock: **228 passed,
  1 deselected**, 155,01 detik. Tes manual/PeopleSoft produksi tidak dijalankan.
  Laporan mesin: `reports/local-tests.xml` (file runtime, tidak dilacak Git).
- Smoke UI dengan database sementara: halaman Create NIK, dialog Manage Hires,
  seluruh field review tambahan, dan preview Settings berhasil dibuka.
- Aset siluet sudah diperiksa secara visual: JPG, latar putih, 10.391 byte.
- `git diff --check` lulus. Packaging hanya diperiksa melalui spec/resource;
  EXE tidak dibangun.
- Salah satu run sebelumnya mengalami timeout browser saat menunggu dropdown.
  Tes tersebut lulus saat diulang tanpa perubahan kode, lalu seluruh suite akhir
  di atas lulus. Hasil ini tidak membuktikan kestabilan timing di server kantor.

Jalankan dari root repository:

```powershell
.\.venv\Scripts\python.exe -m pytest -o addopts= -m "not manual and not peoplesoft" --junitxml=reports/local-tests.xml
```

Tes `test_manage_hires_browser.py` memakai Edge headless dengan HTML sintetis;
tidak mengakses PeopleSoft. Bila Edge tidak tersedia, tes browser dilewati.
Tes aset frozen hanya mensimulasikan resolusi resource PyInstaller dan memeriksa
spec; itu bukan bukti bahwa EXE sudah dibangun atau diuji.

Audit lanjutan juga memperbaiki penutupan runtime Playwright bersama: sebelumnya
`stop()` dipanggil pada context manager yang tidak memiliki metode tersebut,
sehingga session berikutnya gagal karena event loop masih aktif. Runtime hasil
`start()` sekarang disimpan dan dihentikan, termasuk bila browser gagal dibuka.
Tes regresi membuka/menutup dua session berturut-turut sebelum menjalankan mock
BPJS dan Upload Employee Document.
