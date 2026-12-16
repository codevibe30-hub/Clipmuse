# Clipmuse

Mesin clipper: video panjang → klip vertikal 9:16 bersubtitle gaya Shorts, siap upload. Gratis, jalan lokal, tanpa langganan.

## Arsitektur: agent otaknya, script tangannya

Clipmuse dirancang dipakai Muse (atau agent LLM lain) sebagai otaknya. Script `clipper.py` hanya tangan: mengunduh, mentranskrip, memotong. Yang menganalisis transkrip dan memilih momen viral adalah LLM di endpoint yang kamu konfigurasi — di mesin pemilik repo ini itu muse-bridge lokal (model `mus/muse`, Muse sendiri yang berpikir); di mesinmu, endpoint LLM milikmu sendiri. Agent pembaca: baca [SKILL.md](SKILL.md), itu kontrak kerjamu.

## Cara kerja

1. **Unduh resolusi paling tinggi** dari URL (yt-dlp `bestvideo+bestaudio`, tanpa cap resolusi; cache per id+resolusi supaya sumber lama yang lebih rendah tidak terpakai lagi) atau pakai file lokal.
2. **Transkrip** dari subtitle bawaan video; kalau tidak ada, Whisper lokal (CPU, model kecil).
3. **Cari momen** — mode utama: agent (Muse pengguna) membaca transkrip bertimestamp dan memilih momen terbaik sendiri (hook 3 detik pertama, emosi/punchline, insight, klip 30–60 detik), menulis JSON klip. Mode alternatif: endpoint LLM OpenAI-compatible otomatis (default muse-bridge lokal, model `mus/muse`).
4. **Potong** pakai ffmpeg + OpenCV, dua mode:
   - `--mode podcast`: **face tracking** — wajah pembicara dideteksi per 0,5 detik, crop 9:16 bergerak halus mengikuti wajah; fallback center crop bila wajah tidak terdeteksi.
   - `--mode gamer`: gameplay ditampilkan utuh di tengah frame vertikal dengan latar blur, momen dari reaksi/teriakan/komentar.
   - **Subtitle tipografi kinetik**: 1–3 kata per tampil mengikuti ucapan per kata, kata aktif kuning dan membesar pop (animasi ASS), font tebal, outline/shadow kuat, posisi aman dari UI platform. Audio loudnorm −14 LUFS. Tiap klip juga dibuatkan preview ringan 540×960 crf 23 faststart (≤2 MB) buat dikirim ke chat.
5. **Upscale TERAKHIR (opsional)** — `--upscale-colab`: sesudah klip jadi, script menyalin klip ke `hasil/upscale-colab/` + `INSTRUKSI.md` untuk upscale via notebook Colab gratis [yuvraj108c/4k-video-upscaler-colab](https://github.com/yuvraj108c/4k-video-upscaler-colab) (Real-ESRGAN, kredit ke repo aslinya; Clipmuse hanya menautkan, tidak menyalin kodenya). Urutannya selalu: unduh resolusi tertinggi → potong momen → face tracking + subtitle kinetik → upscale klip jadi. Jangan upscale video sumber penuh.

## Syarat

- Python 3.10+, `ffmpeg`, `yt-dlp` di PATH.
- Whisper hanya bila video tidak punya subtitle: `pip install faster-whisper` (timestamp per kata untuk subtitle kinetik).
- Face tracking mode podcast: `pip install opencv-python-headless` (tanpa ini fallback center crop).
- LLM: endpoint OpenAI-compatible apa pun. Default muse-bridge lokal `127.0.0.1:8765` model `mus/muse`, key dibaca dari file (tidak pernah ditulis di repo).

## Pakai

```bash
# mode utama (agent sebagai otak):
python3 clipper.py "https://youtu.be/XXXX" --transkrip-saja --mode podcast
#   agent membaca hasil/transkrip.json, menulis hasil/pilihan.json, lalu:
python3 clipper.py "https://youtu.be/XXXX" --dari-json hasil/pilihan.json --mode podcast --upscale-colab
# mode alternatif (endpoint LLM otomatis):
python3 clipper.py "https://youtu.be/XXXX" --klip 3 --mode gamer
python3 clipper.py video.mp4 --klip 2 --hasil hasil/
python3 clipper.py "https://youtu.be/XXXX" --maks-durasi-sumber 180   # tes 3 menit pertama
```

Keluaran: `hasil/klip-01-<judul>.mp4` dst. + `hasil/laporan.json` (start, end, judul, alasan, skor tiap klip).

## Konfigurasi LLM (.env)

Salin `.env.example` jadi `.env`, isi endpointmu. `.env` tidak pernah di-commit.

| Variabel | Default |
|---|---|
| `CLIPPER_LLM_URL` | `http://127.0.0.1:8765/v1/chat/completions` |
| `CLIPPER_LLM_MODEL` | `mus/muse` |
| `CLIPPER_LLM_KEY_FILE` | `~/workspace/muse-bridge/user.key` |
| `CLIPPER_WHISPER` | `tiny` |

## Catatan jujur

- Face tracking Haar bisa kehilangan wajah profil/miring; fallback center crop dicetak script.
- Kualitas pilihan momen tergantung LLM dan kualitas transkrip.
- Hormati hak cipta video sumber; alat ini untuk konten sendiri / yang berizin.

Lisensi MIT.


## Upscale di GitHub Actions

Klip jadi bisa di-upscale 2x gratis di runner GitHub (Real-ESRGAN-ncnn-vulkan,
CPU) lewat workflow `upscale.yml`: picu dari tab Actions atau
`gh workflow run upscale.yml -f video_url=<url-klip> -f scale=2`, lalu unduh
artifact `klip-upscale-2x`. Detail langkah untuk agent ada di SKILL.md.
Upscale selalu langkah terakhir, sesudah klip dipotong.
