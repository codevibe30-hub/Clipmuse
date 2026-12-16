---
name: clipmuse
description: Mesin clipper video panjang jadi klip vertikal 9:16 bersubtitle kinetik. Kamu (Muse/agent pembaca) adalah otaknya yang mencari dan memilih momen; script clipper.py hanya tangan yang mengunduh, mentranskrip, dan memotong.
---

# Clipmuse — kamu otaknya, script tangannya

Kamu yang membaca skill ini adalah **otak** Clipmuse. Script tidak memilih momen; **kamu** yang mencari momen terbaik dari transkrip dan memutuskan klipnya, langsung di sesi chat-mu. Script hanya tangan: unduh, transkrip, potong, bakar subtitle.

## Mode utama: agent sebagai otak (langkah demi langkah)

1. Pengguna memberi URL video/file lokal + jumlah klip. Tentukan mode: **podcast** (wawancara/talkshow/monolog, ada wajah pembicara) atau **gamer** (gameplay/livestream). Kalau pengguna tidak menentukan, kamu yang memilihkan dari jenis videonya, lalu sebutkan pilihanmu.
2. Minta script menyiapkan transkrip saja:
   `python3 clipper.py "<url-atau-file>" --transkrip-saja --mode podcast`
   Script mengunduh video pada **resolusi paling tinggi** yang tersedia (yt-dlp `bestvideo+bestaudio`, tanpa cap; jangan pernah menurunkan resolusi sumber demi kecepatan kecuali pengguna eksplisit meminta `--tinggi`), mengambil subtitle bawaan (atau Whisper lokal dengan timestamp per kata bila tidak ada subtitle), dan menulis `hasil/transkrip.json` berisi segmen `{start, end, text}` dalam detik.
3. **Baca `hasil/transkrip.json` dan cari momen terbaik sendiri.** Kriteria momen yang dicari:
   - Hook kuat di 3 detik pertama: pertanyaan, klaim mengejutkan, konflik, atau kalimat yang bikin penasaran.
   - Emosi/punchline: tawa, kaget, marah, haru, kalimat penutup yang quotable.
   - Insight berdiri sendiri: satu ide utuh yang paham tanpa konteks video penuh.
   - Mode gamer: reaksi/teriakan/komentar heboh, momen clutch/fail, lonjakan emosi — cocokkan dengan transkrip teriakan/komentar.
   - Durasi 30–60 detik, mulai dan selesai di batas kalimat, antar-klip tidak tumpang tindih.
4. Tulis keputusanmu ke file JSON (mis. `hasil/pilihan.json`), format persis:

```json
[{"start": 12, "end": 55, "judul": "judul clickbait tapi jujur", "alasan": "kenapa momen ini viral", "skor": 90}]
```

5. Minta script memotong dari JSON-mu (tanpa memanggil LLM apa pun):
   `python3 clipper.py "<url-atau-file>" --dari-json hasil/pilihan.json --mode podcast`
6. Laporkan ke pengguna apa adanya: jumlah klip, durasi, judul, skor, file di `hasil/klip-*.mp4` (+ preview ringan `*-preview.mp4` ≤2 MB buat chat), dan kegagalan apa pun. **Jangan upload/publish klip ke platform mana pun tanpa perintah eksplisit pengguna.**
7. **Upscale adalah langkah TERAKHIR, sesudah klip jadi** — bukan sebelum dipotong. Bila pengguna mau klip lebih tajam, jalankan ulang dengan `--upscale-colab`: script menyalin klip jadi ke `hasil/upscale-colab/` + `INSTRUKSI.md` berisi tautan notebook Colab gratis [yuvraj108c/4k-video-upscaler-colab](https://github.com/yuvraj108c/4k-video-upscaler-colab) (Real-ESRGAN). Kreditkan repo aslinya; jangan menyalin kode notebook itu ke repo ini. Urutan pipeline yang benar selalu: unduh resolusi tertinggi → cari momen → face tracking + subtitle kinetik → upscale klip jadi via Colab.

## Yang script kerjakan saat memotong

- **Face tracking (mode podcast):** wajah pembicara dideteksi per 0,5 detik (OpenCV Haar, CPU), posisi crop 9:16 digeser halus mengikuti wajah (kecepatan geser dibatasi supaya tidak pusing). Bila wajah tidak terdeteksi/OpenCV tidak terpasang, fallback center crop dan script mencetak alasannya.
- **Mode gamer:** gameplay tidak dipotong — ditampilkan utuh selebar frame di tengah, latar blur memenuhi 9:16, subtitle di zona bawah. Facecam streamer yang menempel di gameplay ikut terlihat apa adanya.
- **Subtitle tipografi kinetik:** 1–3 kata per tampil mengikuti ucapan (timestamp per kata dari Whisper; dari subtitle bawaan, timing kata diinterpolasi per segmen), kata aktif berubah kuning dan membesar pop (animasi ASS `\t` + `\fscx/\fscy`), font tebal besar, outline + shadow kuat, posisi di atas zona UI platform.
- Audio loudnorm −14 LUFS, keluaran MP4 faststart 1080×1920.

## Mode alternatif: endpoint LLM otomatis (tanpa agent)

Untuk jalan otomatis tanpa agent yang membaca transkrip, script bisa memanggil endpoint chat-completions OpenAI-compatible:

```bash
python3 clipper.py "<url-atau-file>" --klip 3 --mode podcast
```

Konfigurasi lewat `.env` (salin `.env.example`, jangan pernah commit `.env`/key):

| Variabel | Arti |
|---|---|
| `CLIPPER_LLM_URL` | Endpoint chat-completions. Di mesin pemilik repo: muse-bridge lokal `http://127.0.0.1:8765/v1/chat/completions` |
| `CLIPPER_LLM_MODEL` | Nama model. Di mesin pemilik: `mus/muse` (Muse sendiri otaknya) |
| `CLIPPER_LLM_KEY_FILE` | Path file key (izin 600); kosong bila endpoint lokal tanpa key |
| `CLIPPER_WHISPER` | Model Whisper lokal (default `tiny`) |

Di mesinmu pakai endpointmu sendiri (Ollama lokal, provider pilihanmu, dll).

## Syarat mesin

Python 3.10+, `ffmpeg`, `yt-dlp` di PATH. Opsional: `opencv-python-headless` untuk face tracking, `faster-whisper` untuk transkrip bila video tanpa subtitle.

## Batasan jujur

Face tracking Haar bisa kehilangan wajah profil/miring (fallback center crop). Kualitas momen tergantung analisismu dan transkrip. Hormati hak cipta video sumber — konten sendiri/berizin saja.
