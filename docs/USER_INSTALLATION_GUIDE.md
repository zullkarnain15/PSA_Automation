# Instalasi dan migrasi pilot PSA 1.0.0-rc.1

Gunakan akun Windows standar, Edge lokal dan Workspace sintetis. Catat lokasi Workspace dari bootstrap.json di folder PSA Automation dalam LOCALAPPDATA.

1. Tutup PSA dan tunggu semua worker selesai. Salin seluruh Workspace dan bootstrap.json untuk pemulihan, termasuk file pendamping SQLite. Simpan executable Onefile lama.
2. Cocokkan SHA-256 ZIP dengan nilai yang diterima dari operator melalui kanal tepercaya. Jalankan Get-FileHash pada ZIP. Jika nilainya berbeda, hentikan instalasi.
3. Untuk instalasi awal, ekstrak seluruh Full Release ke folder aplikasi lokal baru yang dapat ditulis akun Anda. Pastikan PSA_Automation.exe, PSA_Updater.exe, _internal, models dan version.json berada sejajar. Simpan manifest instalasi bersama bukti rilis di luar folder aplikasi.
4. Jalankan PSA_Automation.exe. Periksa versi di Settings, lokasi Workspace dan data lama pada History, Create NIK serta IDCraft. Untuk pilot migrasi gunakan akun/profil uji dengan bootstrap menunjuk salinan Workspace.
5. Untuk simulasi Application Update mulai dari salinan baseline Sprint 4 versi 0.1.0. Pilih ZIP Application di Settings > APPLICATION UPDATE. Periksa sumber, target dan release notes, lalu konfirmasi saat idle. Tunggu restart dan periksa Update History. Gunakan ZIP Component pada RC untuk memasang ulang pasangan model lokal yang disetujui.
6. Jika update terinterupsi, tutup aplikasi/updater, simpan folder transaksi serta history. Pada salinan uji, pulihkan direktori aplikasi previous atau backup dengan ID transaksi yang cocok. Gunakan backup Workspace berpasangan hanya bila data ikut bermigrasi. Verifikasi versi, kedua database dan isi Workspace sebelum kembali bekerja.
