# NUSANTARA PDF PRO EDITOR — Render Free Deployment

Paket deployment backend Python/FastAPI menggunakan Docker pada Render Free, tanpa Google Cloud Billing dan tanpa kartu pembayaran.

## File penting

- `render.yaml` — konfigurasi Render Blueprint (Free, Singapore, Docker, health check, dan environment variables).
- `Dockerfile` — image Python 3.11, PyMuPDF, FastAPI, Tesseract OCR bahasa Inggris/Indonesia.
- `requirements-cloud.txt` — dependensi backend cloud.
- `run_web.py` — entry point Uvicorn.
- `app/` — backend FastAPI dan antarmuka web.
- `DEPLOY_RENDER.md` — panduan lengkap GitHub, Render, keamanan, pengujian, dan pemindahan domain.

## Mulai cepat

1. Ekstrak ZIP.
2. Unggah folder ini ke repository GitHub **Private**.
3. Di Render pilih **New + → Blueprint**, lalu hubungkan repository tersebut.
4. Pilih plan **Free** dan region **Singapore** sesuai `render.yaml`.
5. Isi secret `PDFPRO_AUTH_USER` dan `PDFPRO_AUTH_PASSWORD` saat diminta Render.
6. Deploy dan uji alamat `onrender.com` terlebih dahulu.
7. Setelah uji berhasil, ikuti panduan migrasi domain dalam `DEPLOY_RENDER.md` untuk mempertahankan `nusantarapdfeditor.my.id`.

## Batasan penting Render Free

Render Free menyediakan 512 MB RAM dan 0,1 CPU; layanan tidur setelah 15 menit tanpa trafik masuk dan membutuhkan waktu untuk bangun kembali. Filesystem bersifat sementara: PDF, metadata, dan riwayat edit dapat hilang saat layanan tidur, restart, atau redeploy. Tidak ada persistent disk pada web service Free. Karena itu, unduh hasil PDF ke komputer sebelum meninggalkan aplikasi. Paket ini cocok untuk uji coba dan penggunaan pribadi ringan, bukan penyimpanan dokumen permanen atau produksi kritis.

Baca `DEPLOY_RENDER.md` sampai selesai sebelum mengubah DNS. Jangan melepaskan domain dari Firebase Hosting sampai layanan Render berhasil diuji.
