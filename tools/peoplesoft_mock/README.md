# PSA PeopleSoft Mock Portal

Portal HTML lokal untuk menguji selector dan urutan Playwright PSA tanpa membuka PeopleSoft production.

## Cara pakai dari aplikasi

1. Buka `index.html` di Microsoft Edge, lalu salin URL `file:///.../index.html`.
2. Isi **PeopleSoft Base URL** pada Settings dengan URL tersebut.
3. Isi username `mock_user` dan password mock `test123`.
4. Import data uji dengan NIK maksimal 11 digit, lalu klik **LOGIN & PROSES**.

Selector login, menu, pencarian, Correct History, field BPJS, dan Save sama dengan selector adapter PSA.

Untuk melihat demo otomatis di Edge:

```powershell
.\.venv\Scripts\python.exe tools\peoplesoft_mock\run_visual_demo.py
```

> Jangan gunakan password production pada portal mock ini.
