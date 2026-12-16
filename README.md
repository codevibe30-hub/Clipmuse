# Clipmuse

Mesin clipper: video panjang → klip vertikal 9:16 bersubtitle gaya Shorts, siap upload. Gratis, jalan lokal, tanpa langganan.

## Arsitektur: agent otaknya, script tangannya

Clipmuse dirancang dipakai Muse (atau agent LLM lain) sebagai otaknya. Script `clipper.py` hanya tangan: mengunduh, mentranskrip, memotong. Yang menganalisis transkrip dan memilih momen viral adalah LLM di endpoint yang kamu konfigurasi — di mesin pemilik repo ini itu muse-bridge lokal (model `mus/muse`, Muse sendiri yang berpikir); di mesinmu, endpoint LLM milikmu sendiri. Agent pembaca: baca [SKILL.md](SKILL.md), itu kontrak kerjamu.

## Cara kerja

1. **Unduh resolusi paling tinggi** dari URL (yt-dlp `bestvideo+bestaudio`, tanpa cap resolusi; cache per id+resolusi supaya sumber lama yang lebih rendah tidak terpakai lagi) atau pakai file lokal.
2. **Transkrip** dari subtitle bawaan video; kalau tidak ada, Whisper lokal (CPU, model kecil).
3. **Cari momen** — mode utama: agent (Muse pengguna) membaca transkrip bertimestamp dan memilih momen terbaik sendiri (hook 3 detik pertama, emosi/punchline, insight, klip 30–60 detik), menulis JSON klip. Mode alternatif: endpoint LLM OpenAI-compatible otomatis (default muse-bridge lokal, model `mus/muse`).
4. **Potong** pakai ffmpeg + OpenCV, dua mode:
   - `--mode podcast`: **face tracking tiap frame** — detektor YuNet (DNN, model 233 KB ikut di `models/`, CPU) mendeteksi wajah di setiap frame, pembicara aktif dipilih dari ukuran wajah + gerakan mulut (ganti pembicara hanya bila konsisten, anti lompat), crop 9:16 mengikuti dengan anti-jitter eksplisit: dead zone (wajah bergerak kecil di zona aman = crop diam), EMA posisi wajah, batas kecepatan+akselerasi geser crop, transisi halus saat ganti pembicara, dan pindah langsung hanya bila cut shot terdeteksi. Teknik dasar deteksi per frame + smoothing ini diadaptasi dari [Anil-matcha/AI-Youtube-Shorts-Generator](https://github.com/Anil-matcha/AI-Youtube-Shorts-Generator) (MIT, kredit ke penulisnya); tanpa model YuNet, fallback Haar per frame seperti aslinya; wajah tidak terdeteksi sama sekali → center crop. Script mencetak bukti gerak crop (cx per detik) tiap klip.
   - `--mode gamer`: gameplay ditampilkan utuh di tengah frame vertikal dengan latar blur, momen dari reaksi/teriakan/komentar.
   - `--mode podcast-dekat`: 2 pembicara duduk berdekatan dalam satu shot — crop bergeser halus (anti-jitter, batas kecepatan) mengikuti giliran bicara, tahan di pembicara dominan saat ngomong barengan (tidak ping-pong), split-screen 2-up otomatis bila keduanya sama aktif terus, zoom secukupnya supaya wajah tidak terlalu kecil.
   - `--mode podcast-quote`: agent hanya memilih kalimat mandiri yang quotable (kuat tanpa konteks, hook di kata pertama, 8-25 detik); klip dilengkapi overlay teks quote besar + cover quote.
   - **Subtitle tipografi kinetik**: 1–3 kata per tampil mengikuti ucapan per kata dengan timestamp kata asli (tag inline VTT YouTube / word_timestamps Whisper, bukan interpolasi segmen), kata aktif kuning dan membesar pop (animasi ASS), font tebal, outline/shadow kuat, posisi aman dari UI platform. Audio loudnorm −14 LUFS. Tiap klip juga dibuatkan preview ringan 540×960 crf 23 faststart (≤2 MB) buat dikirim ke chat.
5. **Cover + caption otomatis per klip** — cover vertikal 9:16 JPG (frame dipilih dari posisi wajah face tracking YuNet + wajah dekat tengah crop + ketajaman, crop mengikuti wajah pembicara — bukan center crop diam; tanpa wajah terdeteksi = fallback frame paling tajam + center crop, dicatat sebagai `cover_info.fallback` di laporan; + judul besar), dan `*-caption.txt` berisi caption publish siap posting + hashtag yang ditulis agent/LLM pemilih momen. Laporan `laporan.json` mengurutkan klip skor tertinggi dulu lengkap alasan viral + ringkasan batch + urutan upload yang disarankan.
6. **Batch** — `--batch`: satu video panjang jadi 5–10 klip sekaligus dalam satu perintah (default 8, atur `--klip N`), semua dengan cover + caption + preview.
7. **MCP server** — `mcp_server.py` (stdio, tanpa dependensi tambahan) supaya agent lain bisa memanggil Clipmuse sebagai tool: `clipmuse_transkrip`, `clipmuse_dari_json`, `clipmuse_clip`. Pasang di konfigurasi MCP agent-mu:
   ```json
   {"mcpServers": {"clipmuse": {"command": "python3", "args": ["/path/ke/Clipmuse/mcp_server.py"]}}}
   ```
8. **Upscale TERAKHIR (opsional)** — `--upscale-colab`: sesudah klip jadi, script menyalin klip ke `hasil/upscale-colab/` + `INSTRUKSI.md` untuk upscale via notebook Colab gratis [yuvraj108c/4k-video-upscaler-colab](https://github.com/yuvraj108c/4k-video-upscaler-colab) (Real-ESRGAN, kredit ke repo aslinya; Clipmuse hanya menautkan, tidak menyalin kodenya). Urutannya selalu: unduh resolusi tertinggi → potong momen → face tracking + subtitle kinetik → upscale klip jadi. Jangan upscale video sumber penuh.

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
python3 clipper.py "https://youtu.be/XXXX" --batch          # 8 klip sekaligus
python3 clipper.py video.mp4 --klip 2 --hasil hasil/
python3 clipper.py "https://youtu.be/XXXX" --maks-durasi-sumber 180   # tes 3 menit pertama
```

Keluaran per klip: `hasil/klip-01-<judul>.mp4` + `*-preview.mp4` + `*-cover.jpg` + `*-caption.txt`, dan `hasil/laporan.json` (peringkat, start, end, judul, alasan viral, skor, cover, caption tiap klip + ringkasan batch).

## Konfigurasi LLM (.env)

Salin `.env.example` jadi `.env`, isi endpointmu. `.env` tidak pernah di-commit.

| Variabel | Default |
|---|---|
| `CLIPPER_LLM_URL` | `http://127.0.0.1:8765/v1/chat/completions` |
| `CLIPPER_LLM_MODEL` | `mus/muse` |
| `CLIPPER_LLM_KEY_FILE` | `~/workspace/muse-bridge/user.key` |
| `CLIPPER_WHISPER` | `tiny` |

## Catatan jujur

- Face tracking YuNet jauh lebih akurat dari Haar, tapi wajah profil ekstrem/tertutup tetap bisa hilang sesaat — posisi crop ditahan di titik terakhir, bukan lompat ke tengah.
- Kualitas pilihan momen tergantung LLM dan kualitas transkrip.
- Hormati hak cipta video sumber; alat ini untuk konten sendiri / yang berizin.

Lisensi MIT.


## Render klip di GitHub Actions

Render klip tidak harus di mesin lokal: workflow `render-klip.yml` menjalankan
`clipper.py` yang sama di runner GitHub (CPU, gratis) dan mengembalikan klip +
cover + caption + `laporan.json` sebagai artifact `klip-clipmuse`. Karena
unduh YouTube dari runner kena blokir bot, bahannya berupa URL file: video
sumber + JSON pilihan klip dari agent + subtitle VTT (supaya subtitle tetap
sinkron), mis. asset release repo ini. Picu dengan
`gh workflow run render-klip.yml -f video_url=<url> -f pilihan_url=<url> -f subtitle_url=<url> -f mode=podcast -f klip=3`,
lalu unduh artifact-nya. Detail langkah untuk agent ada di SKILL.md.
Tes nyata 2026-12-16: 1 klip 36 detik 1080x1920 selesai dalam run 1m36s.


## Upscale di GitHub Actions

Klip jadi bisa di-upscale 2x gratis di runner GitHub (Real-ESRGAN-ncnn-vulkan,
CPU) lewat workflow `upscale.yml`: picu dari tab Actions atau
`gh workflow run upscale.yml -f video_url=<url-klip> -f scale=2`, lalu unduh
artifact `klip-upscale-2x`. Detail langkah untuk agent ada di SKILL.md.
Upscale selalu langkah terakhir, sesudah klip dipotong.
## Fitur lanjutan

`fitur_lanjut.py` + flag di `clipper.py`: multi-cam split-screen 2-up (`--multicam`), silence jump cut (`--jump-cut`), sinyal chat livestream (`--chat-file`), style cloner (`fitur_lanjut.py resep` + `--resep`), subtitle bilingual ID+EN (`--bilingual`), hook line + judul per platform TikTok/Shorts/Reels, word-index highlight (`kata_awal`/`kata_akhir` di JSON pilihan), ekspor 3 rasio 9:16/1:1/16:9 (`--rasio`).

### Kredit inspirasi teknik

- [xixihhhh/hotclip](https://github.com/xixihhhh/hotclip) (AGPL-3.0) — ide multi-cam auto-switch, silence jump cut, sinyal chat, style cloner; implementasi Clipmuse ditulis sendiri, tanpa kode hotclip.
- [op7418/Youtube-clipper-skill](https://github.com/op7418/Youtube-clipper-skill) (MIT) — subtitle bilingual.
- [mutonby/openshorts](https://github.com/mutonby/openshorts) (MIT) — hook line + judul per platform.
- [artbyjazi/autoclip](https://github.com/artbyjazi/autoclip) (MIT) — word-index highlight, ekspor 3 rasio.
- [Anil-matcha/AI-Youtube-Shorts-Generator](https://github.com/Anil-matcha/AI-Youtube-Shorts-Generator) (MIT) — face tracking + motion smoothing.

## Motion Remotion

Subtitle kinetik per kata (pop, highlight karaoke) + motion opsional —
zoom punch-in, shake+flash, hook banner, progress bar, emoji pop,
split-screen dua pembicara, end card — dirender Remotion di GitHub Actions
(`.github/workflows/remotion-motion.yml`, komponen `remotion/src/ClipmuseMotion.tsx`).
Agent memilih motion per klip lewat props JSON; motion clone memakai file
resep gaya (`remotion/resep-gaya.contoh.json`).

Kredit teknik: [ghost1412/shortsflow](https://github.com/ghost1412/shortsflow) (MIT,
clipper Remotion captions + face tracking) dan
[vshukla7/remotion-captions-themes](https://github.com/vshukla7/remotion-captions-themes)
(MIT, tema caption kinetik/karaoke) sebagai referensi; komponen di repo ini ditulis sendiri.
