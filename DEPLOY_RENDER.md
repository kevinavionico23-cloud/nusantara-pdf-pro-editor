# Panduan Deployment Gratis — NUSANTARA PDF PRO EDITOR

Dokumen ini menyiapkan deployment alternatif tanpa Google Cloud Billing dan tanpa kartu pembayaran menggunakan Render Free (Docker).

## 1. Arsitektur

- Render Free menjalankan seluruh aplikasi FastAPI, halaman web, pemrosesan PDF, dan OCR dalam satu layanan Docker.
- Domain utama yang dipertahankan: `nusantarapdfeditor.my.id`.
- Region yang dipilih: Singapore.
- Autentikasi aplikasi menggunakan HTTP Basic Auth. Username dan password dimasukkan sebagai environment variables di Render, bukan ditulis di source code.

**Penting:** domain `nusantarapdfeditor.my.id` saat ini masih terhubung ke Firebase Hosting. Jangan ubah DNS atau melepas domain dari Firebase sebelum layanan Render berhasil dibuat dan diuji melalui alamat `onrender.com`.

## 2. Batasan paket gratis yang wajib dipahami

Render Free cocok untuk uji coba dan penggunaan pribadi ringan, bukan layanan produksi yang menjamin penyimpanan permanen.

- Instance Free memiliki 512 MB RAM dan 0,1 CPU.
- Layanan tidur setelah 15 menit tanpa trafik masuk. Permintaan berikutnya membangunkan layanan; proses bangun dapat memerlukan sekitar satu menit.
- Sistem berkas bersifat sementara. Semua PDF, metadata, dan riwayat edit yang disimpan aplikasi dapat hilang saat layanan tidur, restart, atau redeploy.
- Tidak tersedia persistent disk pada layanan web Free.
- Kuota instance gratis adalah 750 jam per workspace per bulan. Batas bandwidth dan build pipeline juga berlaku.
- OCR atau pemrosesan PDF besar dapat kehabisan memori pada paket 512 MB.
- Konversi Word/Excel/PowerPoint/HTML ke PDF yang membutuhkan LibreOffice tidak disediakan oleh Dockerfile ini.

**Aturan penggunaan:** unduh hasil PDF ke komputer sebelum meninggalkan aplikasi. Jangan jadikan server Free ini sebagai satu-satunya tempat menyimpan dokumen penting. Simpan file asli dan hasil akhir secara lokal.

## 3. Siapkan repository GitHub privat

1. Ekstrak `NUSANTARA_PDFProEditor_Render_Free.zip` ke folder lokal, misalnya `F:\NUSANTARA_PDFProEditor_Render_Free`.
2. Buat repository baru di GitHub dengan visibilitas **Private**. Jangan menambahkan README, `.gitignore`, atau License dari GitHub karena paket sudah menyediakannya.
3. Buka PowerShell di folder hasil ekstrak.
4. Pastikan Git tersedia:

```powershell
git --version
```

Jika Git belum dikenali, instal Git for Windows dari `https://git-scm.com/download/win`, lalu buka PowerShell baru.

5. Inisialisasi dan unggah source ke repository privat. Ganti URL dengan URL repository GitHub Anda:

```powershell
git init
git add .
git status
git commit -m "Prepare NUSANTARA PDFProEditor for Render Free"
git branch -M main
git remote add origin https://github.com/USERNAME/REPOSITORY.git
git push -u origin main
```

Folder `.venv`, file PDF, file `.env`, dan data lokal dikecualikan melalui `.gitignore`. Jangan menghapus pengecualian tersebut dan jangan mengunggah password.

## 4. Buat layanan Render dari Blueprint

1. Daftar atau login di `https://render.com/`. Paket Free dapat digunakan tanpa kartu pembayaran.
2. Hubungkan akun GitHub ke Render dan berikan akses hanya ke repository privat aplikasi ini.
3. Di Render Dashboard pilih **New + → Blueprint**.
4. Pilih repository GitHub privat yang baru dibuat.
5. Render membaca `render.yaml` di root repository. Pastikan layanan yang ditampilkan memiliki pengaturan berikut:
   - Name: `nusantara-pdf-pro-editor`
   - Runtime: Docker
   - Region: Singapore
   - Instance plan: Free
   - Health check path: `/api/health`
6. Saat Render meminta secret, isi:
   - `PDFPRO_AUTH_USER`: username login aplikasi yang Anda tentukan sendiri.
   - `PDFPRO_AUTH_PASSWORD`: password panjang dan unik yang Anda simpan di password manager.
7. Klik **Apply** atau **Create Blueprint** untuk memulai build dan deployment.

Jika nama layanan sudah digunakan di workspace Render Anda, ubah `name` pada `render.yaml` menjadi nama unik, commit, dan push kembali.

## 5. Uji layanan sebelum memindahkan domain

Setelah status deployment menjadi Live, Render menyediakan alamat seperti:

`https://nusantara-pdf-pro-editor.onrender.com`

Nama subdomain sebenarnya mengikuti nama layanan yang tersedia di akun Anda.

1. Buka `https://NAMA-LAYANAN.onrender.com/api/health`.
2. Pastikan respons JSON menunjukkan `"status":"ok"`.
3. Buka `https://NAMA-LAYANAN.onrender.com`.
4. Browser akan meminta username dan password HTTP Basic Auth. Gunakan nilai environment variables yang Anda buat di Render.
5. Unggah PDF uji berukuran kecil, lakukan satu perubahan, lalu unduh hasilnya.
6. Pastikan hasil PDF dapat dibuka di komputer.

Jangan lanjutkan migrasi domain jika health check, login, upload, edit, atau download belum berhasil.

## 6. Pindahkan domain `nusantarapdfeditor.my.id` ke Render

Lakukan tahap ini hanya setelah uji pada alamat `onrender.com` berhasil.

1. Di Render buka layanan `nusantara-pdf-pro-editor` → **Settings** → **Custom Domains** → **Add Custom Domain**.
2. Masukkan `nusantarapdfeditor.my.id` dan simpan.
3. Render menampilkan instruksi DNS khusus untuk domain tersebut. Catat nilai persis yang ditampilkan; jangan memakai IP atau CNAME dari contoh internet.
4. Buka Firebase Console → Hosting → site `nusantarapdfproeditor` → Domains. Lepaskan/hapus **pemetaan custom domain** `nusantarapdfeditor.my.id` dari Firebase Hosting. Ini tidak menghapus kepemilikan atau registrasi domain Anda dan tidak menghapus Firebase project/site.
5. Masuk ke panel DNS tempat domain `nusantarapdfeditor.my.id` dikelola.
6. Ubah record A/CNAME sesuai instruksi Render. Hapus record AAAA untuk hostname yang diarahkan ke Render jika ada, sebagaimana diminta dokumentasi Render.
7. Jangan menghapus record MX, SPF, DKIM, atau TXT lain yang digunakan untuk email dan verifikasi layanan lain. Ubah hanya record yang memang bertentangan dengan instruksi Render.
8. Kembali ke Render → Custom Domains → klik **Verify**.
9. Tunggu DNS dan sertifikat TLS selesai diproses. Render menerbitkan dan memperbarui sertifikat HTTPS secara otomatis.
10. Uji `https://nusantarapdfeditor.my.id`.

Render otomatis menambahkan pasangan `www` untuk domain root dan mengarahkannya ke domain root. Workspace Hobby menyertakan dua custom domains.

**Catatan Firebase:** alamat bawaan `nusantarapdfproeditor.web.app` tetap merupakan alamat Firebase Hosting. Setelah custom domain dipindahkan, domain utama `nusantarapdfeditor.my.id` akan melayani aplikasi dari Render. Firebase Hosting tidak lagi menjadi server aplikasi pada arsitektur ini. Jangan jalankan `firebase deploy` untuk paket Render ini.

## 7. Environment variables

Nilai berikut dikelola melalui Render Dashboard:

| Key | Nilai |
|---|---|
| `PDFPRO_REQUIRE_AUTH` | `1` |
| `PDFPRO_DATA_DIR` | `/data` |
| `PDFPRO_AUTH_USER` | Username pilihan Anda |
| `PDFPRO_AUTH_PASSWORD` | Password kuat pilihan Anda |

`render.yaml` mengatur dua variabel pertama dan meminta dua secret terakhir saat Blueprint pertama kali dibuat. Jika perlu mengubah username atau password setelahnya, lakukan di Settings → Environment pada layanan Render, lalu redeploy.

## 8. Troubleshooting

- **Build gagal:** buka Events/Logs di Render. Pastikan repository memuat `Dockerfile`, `requirements-cloud.txt`, `run_web.py`, dan folder `app`.
- **Health check gagal:** pastikan `GET /api/health` mengembalikan HTTP 200. Endpoint health sengaja dikecualikan dari Basic Auth untuk pemeriksaan Render.
- **Browser terus meminta login:** pastikan `PDFPRO_REQUIRE_AUTH=1`, `PDFPRO_AUTH_USER`, dan `PDFPRO_AUTH_PASSWORD` terisi.
- **PDF hilang setelah beberapa saat:** ini merupakan konsekuensi filesystem sementara dan spin-down pada Free plan, bukan kesalahan pengguna. Unggah kembali file sumber dan simpan hasil akhir secara lokal.
- **OCR gagal atau layanan restart:** ukuran memori Free hanya 512 MB. Coba PDF yang lebih kecil atau kurangi resolusi OCR. Dokumen besar mungkin memerlukan paket berbayar.
- **Domain belum aktif:** periksa record DNS yang ditampilkan Render, hapus AAAA record yang bertentangan, tunggu propagasi DNS, lalu klik Verify lagi.

## 9. Keamanan

- Gunakan repository GitHub privat.
- Jangan menyimpan username/password di source code, `render.yaml`, atau GitHub.
- Jangan mengirim password melalui chat.
- Aplikasi ini memakai satu akun Basic Auth bersama, bukan akun individual dan bukan pemisahan dokumen per pengguna.
- Jangan gunakan deployment Free ini untuk dokumen rahasia, data pribadi sensitif, atau arsip yang membutuhkan penyimpanan permanen.
