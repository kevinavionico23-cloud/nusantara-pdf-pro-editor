# Matriks Fitur — NUSANTARA PDF PRO EDITOR v2.0

Dokumen ini membedakan fitur yang sudah berjalan dari fitur yang masih membutuhkan layanan eksternal atau pengembangan tambahan.

| Area | Fitur | Status v2.0 | Catatan |
|---|---|---|---|
| Pembuatan PDF | PDF, gambar JPG/PNG/TIFF/BMP/WEBP, TXT/CSV | Tersedia | Diimpor menjadi PDF |
| Pembuatan PDF | Word/Excel/PowerPoint/HTML/RTF ke PDF | Tersedia bersyarat | Membutuhkan LibreOffice |
| Ekspor | DOCX/XLSX/PPTX/RTF/HTML/TXT/PNG | Tersedia | Ekspor Office berbasis ekstraksi teks; bukan reproduksi layout identik |
| Combine | Gabung PDF dan berbagai format | Tersedia | Urutan mengikuti pilihan file |
| Portfolio | PDF utama + lampiran | Parsial | Paket ZIP dengan manifest, bukan PDF Portfolio native |
| Edit teks | Edit/tambah/pindah teks | Tersedia sejak versi sebelumnya | Auto-reflow paragraf/kolom belum tersedia |
| Edit gambar | Daftar, ganti, rotate, crop objek gambar | Tersedia | XObject bersama dapat memengaruhi semua pemakaian |
| Organize pages | Sisipkan dari merge, hapus, putar, split, reorder | Tersedia sejak versi sebelumnya | — |
| Header/footer | Header, footer, nomor halaman, watermark | Tersedia | — |
| Bates | Bates numbering | Tersedia | — |
| Scan/OCR | OCR searchable | Tersedia sejak versi sebelumnya | Membutuhkan Tesseract dan data bahasa |
| Scan enhance | Contrast, sharpness, denoise | Tersedia | Menghasilkan salinan raster/flattened |
| Scanner hardware | WIA/TWAIN langsung | Belum tersedia | Impor hasil scan dari software scanner |
| Forms | Field teks dan checkbox AcroForm | Tersedia | Penempatan sederhana; auto-detect dan web forms belum |
| E-sign | Tanda tangan gambar | Tersedia sejak versi sebelumnya | Bukan tanda tangan digital tersertifikasi |
| Bulk e-sign/templates/track | Permintaan dan pelacakan tanda tangan | Belum tersedia | Membutuhkan server dan penyedia e-sign |
| Security | AES-256 password protection | Tersedia | Menghasilkan file unduhan terenkripsi |
| Security | Sanitasi metadata/hidden data | Tersedia | Menggunakan fitur scrub PyMuPDF |
| Security | Kandidat PII scan dan redaction permanen | Tersedia | Pola regex; hasil wajib diperiksa manual |
| Digital certificate | PKI certificate signing | Belum tersedia | Membutuhkan sertifikat dan infrastruktur kepercayaan |
| Compare | Perbandingan teks dua dokumen | Tersedia | Perbandingan visual pixel-by-pixel belum |
| Collaboration | Anotasi/komentar lokal | Tersedia sejak versi sebelumnya | Shared review/live co-edit belum |
| Send & Track | Tracking pembukaan dokumen | Belum tersedia | Membutuhkan server, akun, dan logging |
| Action Wizard | Sanitasi, header/footer, Bates | Tersedia | Rangkaian aksi lokal terbatas |
| Compression | Kompres PDF | Tersedia | Hasil bergantung isi PDF |
| Measure | Ukur jarak, luas, dan keliling kotak | Tersedia | Skala harus dikalibrasi; default 72 pt/in |
| Print preflight | Pemeriksaan ukuran, font, gambar, objek | Parsial | Bukan sertifikasi PDF/X atau preflight komersial |
| Accessibility | PDF/UA/WCAG | Belum tersedia | Memerlukan tagging dan pemeriksaan struktur khusus |
| Local assistant | Ringkasan ekstraktif/kata kunci; opsi Local LLM via Ollama | Tersedia bersyarat | Model Ollama perlu dipasang dan diaktifkan lokal |
| Data extraction | Kandidat invoice/date/email/phone/amount ke JSON/CSV | Tersedia | Pola teks sederhana; perlu validasi |
| Semantic search | Pencarian kata/frasa lintas arsip PDF | Tersedia parsial | Keyword search, bukan embedding/vector search |
| Layout translation | Terjemahan dengan layout preservation | Belum tersedia | Membutuhkan model bahasa dan rekonstruksi layout |
| Handwriting OCR | OCR tulisan tangan lokal | Belum tersedia | Tesseract standar tidak cukup andal untuk tulisan tangan |
| Smart redaction AI | Deteksi kandidat PII berbasis pola | Parsial | Pengguna memilih kandidat; bukan deteksi model/AI |
| Real-time collaboration | Co-edit, version control multi-user, audio/video notes | Belum tersedia | Membutuhkan autentikasi, database, WebSocket, storage, dan signaling |
| Cloud integrations | Microsoft 365/Drive/Dropbox/Box/WhatsApp/Slack/Notion/n8n | Belum tersedia | Memerlukan OAuth/API resmi dan konfigurasi |
| Indonesia e-sign | PSrE Privy/VIDA/TekenAja dan e-Meterai Peruri | Belum tersedia | Memerlukan kontrak, API credentials, dan proses legal/provider |
| Business model | Lifetime license | Di luar fitur teknis | Keputusan lisensi/distribusi |

## Catatan keamanan

- Jangan menganggap tanda tangan gambar setara dengan tanda tangan digital tersertifikasi.
- Selalu simpan salinan asli sebelum redaction, sanitasi, dan enhance scan.
- Jangan membuka aplikasi di internet tanpa autentikasi, HTTPS, dan pembatasan akses.
- Dokumen pada VPS diproses di VPS; administrator server dapat memiliki akses ke file sesuai hak sistem.
