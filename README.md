# SE2026 Monitor — Backend Admin

Backend lokal untuk menarik data assignment SENSUS EKONOMI 2026 dari
FASIH-SM dan menyimpannya ke Google Sheets.

## Perubahan dari versi sebelumnya

Versi ini **tidak lagi menggunakan Playwright** untuk otomatisasi browser.
Sebelumnya, Playwright dipakai untuk login otomatis — tapi FASIH-SM kini
mendeteksi CDP/DevTools sebagai aktivitas bot dan memblokir aksesnya.

Pendekatan baru: login manual sekali di browser Chrome biasa, lalu export
cookie session ke file JSON. Backend Python menggunakan cookie tersebut
untuk semua request API ke FASIH-SM.

## 1. Instalasi (sekali saja)

```bash
cd backend
python -m venv venv
venv\Scripts\activate        # Windows
# atau: source venv/bin/activate  (Mac/Linux)
pip install -r requirements.txt
```

## 2. Konfigurasi

```bash
copy .env.example .env
```

Buka `.env` dan isi:
- `APPS_SCRIPT_URL` — URL Web App hasil deploy `apps_script/Code.gs`
- `APPS_SCRIPT_TOKEN` — token rahasia (harus sama dengan `SECRET_TOKEN` di `Code.gs`)

## 3. Export cookie dari browser (setiap ~8 jam atau saat token expired)

1. Buka **Chrome** (bukan Playwright), pastikan VPN ForticClient aktif
2. Buka `https://fasih-sm.bps.go.id` dan **login manual** seperti biasa
3. Setelah masuk ke halaman utama FASIH-SM, tekan **F12** → tab **Console**
4. Copy-paste seluruh isi file `cookie_exporter.js` ke Console, tekan Enter
5. File `fasih_cookies.json` akan otomatis terunduh
6. **Pindahkan file tersebut ke folder `backend/`** (sejajar dengan `app.py`)

## 4. Menjalankan backend

```bash
python app.py
```

Buka `http://localhost:5000` di browser yang sama.

## 5. Kapan perlu export cookie ulang?

Cookie session FASIH-SM biasanya berlaku ~8 jam atau hingga browser ditutup.
Kalau backend melaporkan error seperti:
- `"Cookie expired"` / `"401"` / `"403"` di log halaman admin
- `"File cookie tidak ditemukan: fasih_cookies.json"`

→ Ulangi langkah 3 di atas.

## Catatan keamanan

- File `fasih_cookies.json` dan `.env` sudah ada di `.gitignore` — **jangan
  di-commit ke git** karena berisi kredensial/sesi yang sensitif.
