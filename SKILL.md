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
4. Tulis keputusanmu ke file JSON (mis. `hasil/pilihan.json`), format persis. Sekalian tulis **caption publish siap posting** (2–3 kalimat, hook di kalimat pertama, ajakan komentar di akhir) + 5–8 hashtag per klip — kamu otaknya, caption juga tulisanmu:

```json
[{"start": 12, "end": 55, "judul": "judul clickbait tapi jujur", "alasan": "kenapa momen ini viral", "skor": 90, "caption": "teks postingan siap posting", "hashtag": ["#shorts", "#viral"]}]
```

   Batch: pengguna minta banyak klip sekaligus → pilih 5–10 momen tidak tumpang tindih dalam satu JSON (mode endpoint: flag `--batch`, default 8 klip).

5. Minta script memotong dari JSON-mu (tanpa memanggil LLM apa pun):
   `python3 clipper.py "<url-atau-file>" --dari-json hasil/pilihan.json --mode podcast`
6. Laporkan ke pengguna apa adanya: jumlah klip, durasi, judul, skor, file di `hasil/klip-*.mp4` (+ preview ringan `*-preview.mp4` ≤2 MB buat chat, cover `*-cover.jpg` (frame + crop mengikuti wajah pembicara hasil deteksi YuNet; cek `cover_info` di laporan — `fallback: true` berarti tidak ada wajah terdeteksi dan cover memakai center crop, laporkan itu apa adanya), caption `*-caption.txt`), urutan upload yang disarankan dari `hasil/laporan.json` (skor tertinggi dulu), dan kegagalan apa pun. **Jangan upload/publish klip ke platform mana pun tanpa perintah eksplisit pengguna.**
7. **Upscale adalah langkah TERAKHIR, sesudah klip jadi** — bukan sebelum dipotong. Bila pengguna mau klip lebih tajam, jalankan ulang dengan `--upscale-colab`: script menyalin klip jadi ke `hasil/upscale-colab/` + `INSTRUKSI.md` berisi tautan notebook Colab gratis [yuvraj108c/4k-video-upscaler-colab](https://github.com/yuvraj108c/4k-video-upscaler-colab) (Real-ESRGAN). Kreditkan repo aslinya; jangan menyalin kode notebook itu ke repo ini. Urutan pipeline yang benar selalu: unduh resolusi tertinggi → cari momen → face tracking + subtitle kinetik → upscale klip jadi via Colab.

## Yang script kerjakan saat memotong

- **Face tracking (mode podcast):** wajah dideteksi **tiap frame** (YuNet DNN, model ikut di `models/`, CPU; teknik deteksi per frame + EMA motion smoothing diadaptasi dari Anil-matcha/AI-Youtube-Shorts-Generator, MIT). Pembicara aktif dipilih dari ukuran wajah + gerakan mulut, crop 9:16 bergerak mengikuti pembicara dengan anti-jitter eksplisit: dead zone (gerak kecil = crop diam, tidak bergetar), EMA posisi wajah, batas kecepatan+akselerasi geser, transisi halus ganti pembicara, pindah langsung hanya saat cut shot terdeteksi — termasuk pindah sisi saat shot lebar dua orang. Script mencetak cx crop per detik sebagai bukti gerak; laporkan angka itu ke pengguna.
- **Pembicara bicara bersamaan (aturan wajib):** jangan crop loncat-loncat bolak-balik mengikuti dua pembicara yang bicara bersamaan. Tahan crop di **pembicara dominan** (lebih keras/lebih lama bicara, skor gerakan mulut + ukuran wajah) sampai jelas berganti: script hanya mengganti target bila calon jelas lebih dominan (skor >2,2x) secara konsisten ≥20 frame dan target sekarang sudah ditahan ≥2,5 detik (cut shot dikecualikan). Bila keduanya sama-sama aktif terus-menerus di satu klip, kamu sebagai otak pilih layout **split-screen 2-up** (`--multicam`) alih-alih crop tunggal yang berpindah-pindah. Statistik `ganti_pembicara` dan `frame_pembicara_barengan` di laporan adalah buktinya — laporkan ke pengguna. Bila wajah tidak terdeteksi sama sekali/OpenCV tidak terpasang, fallback center crop dan script mencetak alasannya.
- **Mode gamer:** gameplay tidak dipotong — ditampilkan utuh selebar frame di tengah, latar blur memenuhi 9:16, subtitle di zona bawah. Facecam streamer yang menempel di gameplay ikut terlihat apa adanya.
- **Subtitle tipografi kinetik:** 1–3 kata per tampil mengikuti ucapan (timestamp per kata ASLI: tag kata inline VTT subtitle otomatis YouTube atau word_timestamps Whisper — JANGAN interpolasi kata rata per segmen, itu penyebab subtitle telat ~0,4 dtk (terbukti 2026-12-16, median +391 ms sebelum perbaikan, 0 ms terhadap tag kata sesudahnya). Jump cut diterapkan sesudah subtitle terbakar, jadi frame+audio terpotong bersama dan sinkron terjaga), kata aktif berubah kuning dan membesar pop (animasi ASS `\t` + `\fscx/\fscy`), font tebal besar, outline + shadow kuat, posisi di atas zona UI platform.
- Audio loudnorm −14 LUFS, keluaran MP4 faststart 1080×1920.

## MCP server: Clipmuse sebagai tool agent lain

`mcp_server.py` (stdio JSON-RPC, tanpa dependensi tambahan) mengekspos tiga tool: `clipmuse_transkrip` (unduh + transkrip saja, agent pemanggil yang memilih momen), `clipmuse_dari_json` (potong dari JSON pilihan agent pemanggil), `clipmuse_clip` (pipeline penuh via endpoint LLM, `jumlah` 5–10 untuk batch). Pasang di konfigurasi MCP:

```json
{"mcpServers": {"clipmuse": {"command": "python3", "args": ["/path/ke/Clipmuse/mcp_server.py"]}}}
```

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


## Render klip di GitHub Actions (tanpa render lokal)

Render klip bisa jalan di runner GitHub (CPU, gratis) lewat workflow
`.github/workflows/render-klip.yml`, memakai `clipper.py` yang sama persis
dengan render lokal — face tracking anti-jitter, subtitle kinetik sinkron,
cover mengikuti wajah, caption, dan `laporan.json` ikut keluar sebagai
artifact `klip-clipmuse`. Pilihan momen tetap dari kamu (agent-otak);
runner tidak memanggil LLM apa pun.

Kenapa bahannya URL file, bukan link YouTube: unduh YouTube langsung dari
runner GitHub kena blokir bot. Jadi:

1. Unduh sumber resolusi tertinggi + subtitle VTT di mesin lokal seperti biasa,
   pilih momen, tulis JSON pilihan klip.
2. Upload tiga bahan sebagai asset release repo (atau URL file publik lain):
   video sumber (boleh dipotong seperlunya, mis. 180 detik pertama),
   JSON pilihan, dan VTT — VTT wajib ikut supaya timing kata subtitle tetap
   sinkron; tanpa VTT runner mentranskrip Whisper (lebih lama).
   `gh release upload <tag> sumber.mp4 pilihan.json subtitle.vtt --repo codevibe30-hub/Clipmuse --clobber`
3. Picu workflow:
   `gh workflow run render-klip.yml --repo codevibe30-hub/Clipmuse -f video_url=<url-sumber> -f pilihan_url=<url-json> -f subtitle_url=<url-vtt> -f mode=podcast -f klip=3 -f jump_cut=false`
   Mode: `podcast`, `podcast-dekat`, `podcast-quote`, `gamer`.
4. Tunggu + tarik hasil: `gh run watch <run-id> --repo codevibe30-hub/Clipmuse`
   lalu `gh run download <run-id> --repo codevibe30-hub/Clipmuse -n klip-clipmuse`.
5. Verifikasi klip dari artifact (durasi, resolusi, frame bukan hitam,
   subtitle tampil) sebelum menyerahkan ke pengguna.

Catatan hasil tes nyata (2026-12-16): sumber trim 180 detik 1080p + 1 klip
36 detik mode podcast selesai dalam run 1 menit 36 detik
(https://github.com/codevibe30-hub/Clipmuse/actions/runs/49774260343),
hasil 1080x1920, face tracking YuNet 878/900 frame, subtitle tampil sinkron.
Bahan tesnya ada di release `tes-render-klip`. Klip lebih banyak/panjang
tinggal menaikkan input `klip`; timeout workflow 120 menit.


## Upscale terakhir via GitHub Actions (gratis, tanpa GPU lokal)

Upscale adalah langkah TERAKHIR, sesudah klip jadi. Jalur resminya workflow
`.github/workflows/upscale.yml` di repo ini (Real-ESRGAN dari xinntao,
jalan di runner CPU GitHub, frame dipecah 10 job paralel). Agent yang memicu dan menarik hasilnya:

1. Taruh klip jadi sebagai asset release repo (atau URL file publik lain):
   `gh release upload <tag> klip.mp4 --repo codevibe30-hub/Clipmuse --clobber`
2. Picu workflow:
   `gh workflow run upscale.yml --repo codevibe30-hub/Clipmuse -f video_url=<url-klip> -f scale=2 -f model=realesr-animevideov3`
   Model `realesr-animevideov3` paling ringan/cepat untuk video; `realesrgan-x4plus` lebih tajam tapi jauh lebih lambat di CPU.
3. Tunggu run selesai: `gh run watch <run-id> --repo codevibe30-hub/Clipmuse`
4. Tarik artifact hasil: `gh run download <run-id> --repo codevibe30-hub/Clipmuse -n klip-upscale-2x`

Catatan jujur: runner GitHub itu CPU, upscale 1080x1920 per frame lambat.
Klip pendek (10-40 detik) masih masuk akal; video panjang jangan di-upscale
utuh, potong dulu jadi klip baru upscale.
Face tracking YuNet bisa kehilangan wajah profil ekstrem/tertutup sesaat (crop ditahan di posisi terakhir). Kualitas momen tergantung analisismu dan transkrip. Hormati hak cipta video sumber — konten sendiri/berizin saja.

## Fitur lanjutan (fitur_lanjut.py)

Delapan fungsi tambahan, semua opsional lewat flag `clipper.py`:

1. **Multi-cam auto-switch** `--multicam`: podcast multi-pembicara jadi layout split-screen 2-up (dua wajah ditumpuk); tanpa flag, crop mengikuti pembicara aktif.
2. **Silence jump cut** `--jump-cut`: jeda diam dibuang dari klip jadi.
3. **Sinyal chat livestream** `--chat-file chat.json`: keramaian chat replay (JSON/JSONL/live_chat yt-dlp) jadi sinyal pemilihan momen, terutama mode gamer.
4. **Style cloner**: `python3 fitur_lanjut.py resep referensi.mp4` mengekstrak profil gaya (pacing, caption, layout) ke `resep.json`; terapkan dengan `--resep resep.json`.
5. **Subtitle bilingual** `--bilingual`: kinetik Indonesia + Inggris di bawahnya. Mode agent-otak: tulis terjemahanmu sendiri ke JSON `{indeks_segmen: teks}` lalu `--terjemahan file.json`; tanpa itu endpoint LLM yang menerjemahkan.
6. **Hook line + judul per platform**: tiap klip di laporan punya `hook`, `judul_tiktok`, `judul_shorts`, `judul_reels`. Di JSON pilihanmu boleh kamu isi sendiri; yang kosong diisi otomatis.
7. **Word-index highlight**: `transkrip.json` menyertakan daftar `kata` berindeks. Di JSON pilihan, pakai `kata_awal`/`kata_akhir` (nomor kata) alih-alih `start`/`end` — timing diambil dari word timestamp, kamu tidak perlu menghitung detik.
8. **Ekspor 3 rasio** `--rasio`: tiap klip juga diekspor 9:16, 1:1, 16:9.

CLI mandiri: `python3 fitur_lanjut.py jump-cut|rasio|resep|panas-chat <file>`.

## Motion Remotion (remotion/) — kamu yang memilih motion per klip

Subtitle kinetik + motion dirender Remotion di GitHub Actions
(`.github/workflows/remotion-motion.yml`), bukan di VM. Komponennya
`remotion/src/ClipmuseMotion.tsx`; props JSON contoh `remotion/props-contoh.json`.

**Aturan keputusan motion (wajib):** tiap motion OPSIONAL. Kamu (agent/otaknya)
yang menilai konteks tiap klip dan hanya memakai motion yang cocok —
**jangan menumpuk semua motion di semua klip**. Di JSON pilihan klip sertakan
daftar motion yang dipilih + alasannya, mis.
`"motion": ["captionKinetik","hookBanner","punchIns"], "alasan_motion": "podcast komedi, punchline di detik 20"`.

Panduan memilih:
- **captionKinetik** (pop/slide per kata, highlight karaoke): hampir selalu, kecuali klip yang teksnya mengganggu visual.
- **hookBanner + progressBar**: klip yang hook-nya kuat dan perlu konteks; matikan banner bila 3 detik pertama sudah jelas sendiri.
- **punchIns** (zoom punch-in): hanya pas punchline/kata kunci, 1-3x per klip. Podcast serius: jarang/lembut (scale 1.1).
- **shakes** (shake+flash): hanya momen kaget/teriakan, terutama mode gamer. Jangan di podcast tenang/serius.
- **emojiPops**: hanya kata pemicu yang jelas (lucu/kaget), maks 2 per klip.
- **splitScreen**: hanya dua pembicara yang sama-sama penting terlihat.
- **endCard**: klip untuk channel yang sedang mengejar follow; matikan bila klip harus loop mulus.

**Motion clone:** dari video/Shorts referensi, kamu buat file resep gaya
(pacing, ritme hook, gaya caption, zoom, motion dipakai/dihindari) seperti
`remotion/resep-gaya.contoh.json`, lalu terapkan resep itu ke props klip
berikutnya. Resep adalah keputusanmu sebagai otak, bukan tebakan script.

Cara render bukti/klip:
`gh workflow run remotion-motion.yml --repo codevibe30-hub/Clipmuse -f sumber_url=<url> -f mulai=3 -f selesai=39 -f props_file=remotion/props-contoh.json`
lalu `gh run watch` + `gh run download -n klip-remotion-motion`.
Caption di props memakai tipe `Caption` @remotion/captions (per kata, startMs/endMs relatif awal klip).
Catatan render: URL YouTube langsung sering kena blok bot di runner GitHub
("Sign in to confirm you're not a bot"). Jalur terbukti: taruh klip mentah
sebagai asset release repo, picu workflow dengan URL asset itu + mulai=0 selesai=0.

## Mode podcast lanjutan (podcast_lanjut.py)

### `--mode podcast-dekat` — 2 pembicara duduk berdekatan, satu shot

Pakai bila dua pembicara duduk berdampingan dalam satu frame lebar.
Aturan switch transisi ke pembicara aktif (wajib):

1. Crop 9:16 **bergeser halus** mengikuti giliran bicara: anti-jitter
   (dead zone 0,035, EMA posisi wajah, batas kecepatan+akselerasi geser;
   transisi ganti pembicara lebih cepat tapi tetap halus, tidak lompat).
2. **Ngomong barengan: tahan di pembicara dominan** (skor gerakan mulut x
   ukuran wajah). Target hanya berganti bila calon >2,2x lebih dominan,
   konsisten >=20 frame, dan target sekarang sudah ditahan >=2,5 detik.
   Crop tidak pernah ping-pong bolak-balik.
3. **Keduanya sama aktif terus** (pra-pindai script: >=35% sampel dua
   mulut bergerak bersamaan) → layout **split-screen 2-up** otomatis,
   bukan crop tunggal yang berpindah-pindah.
4. **Zoom secukupnya**: lebar crop menyesuaikan ukuran wajah pembicara
   (target wajah ~20% lebar crop, dibatasi 0,5-1,0x crop 9:16 penuh)
   supaya wajah tidak terlalu kecil di shot lebar; zoom digeser halus
   (EMA + batas laju) supaya tidak memompa.
5. Pindah langsung hanya saat cut shot terdeteksi. Statistik switch
   (`ganti_pembicara`, `frame_pembicara_barengan`, `crop_per_detik`,
   `zoom_per_detik`, layout terpilih) masuk laporan — laporkan ke pengguna.

### `--mode podcast-quote` — momen yang bisa dikutip sebagai quote

Kamu sebagai otak HANYA memilih kalimat yang memang **quotable**:

- **Mandiri tanpa konteks**: paham dan kuat berdiri sendiri, tidak
  bergantung kalimat sebelum/sesudahnya, tidak ada "dia/itu/tadi"
  yang menggantung.
- **Hook di kata pertama**: kalimatnya sendiri sudah menarik sejak
  kata pertama, bukan basa-basi pembuka.
- **Satu ide utuh**: pernyataan, prinsip, punchline, atau pengakuan
  yang selesai dalam satu-dua kalimat. Bukan potongan percakapan biasa,
  bukan tanya-jawab yang butuh lawan bicara.
- **Pendek**: klip 8-25 detik, mulai tepat di awal kalimat quote,
  selesai di akhir kalimatnya (boleh tambah reaksi tawa singkat sesudahnya).
- Di JSON pilihan wajib isi `quote` (kalimat persisnya) + `pembicara`.
  Script memasang overlay teks quote besar di awal klip dan membuat
  cover quote (`*-cover-quote.jpg`). Laporkan quote terpilih apa adanya.

Catatan hasil tes nyata (2026-12-16): klip 10 detik 1080x1920 upscale 2x jadi
2160x3840 selesai dalam ±16 menit run GitHub (frame dipecah 10 job paralel).
Mesinnya Real-ESRGAN PyTorch CPU via spandrel, bukan ncnn-vulkan: binary
ncnn-vulkan wajib GPU, di runner CPU hasilnya frame hitam. Klip 36 detik
perkiraan ±1 jam; upscale hanya untuk klip final pilihan, bukan semua klip.
