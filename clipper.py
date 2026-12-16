#!/usr/bin/env python3
"""Clipmuse — video panjang jadi klip vertikal 9:16 bersubtitle.

Pipeline: unduh resolusi PALING TINGGI (yt-dlp bestvideo+bestaudio)
-> transkrip (subtitle bawaan / Whisper lokal)
-> analisis momen (agent sebagai otak / LLM OpenAI-compatible)
-> potong ffmpeg (face tracking, crop 9:16, subtitle kinetik, loudnorm)
-> opsional TERAKHIR: upscale klip jadi via Colab gratis (--upscale-colab).

Contoh:
  python3 clipper.py "https://youtu.be/XXXX" --klip 3
  python3 clipper.py video.mp4 --klip 2 --hasil hasil/
  python3 clipper.py "https://youtu.be/XXXX" --maks-durasi-sumber 180
"""
import argparse, json, os, re, subprocess, sys, urllib.request
from pathlib import Path

# .env lokal (tidak pernah di-commit) mengisi konfigurasi endpoint LLM
_env = Path(__file__).with_name(".env")
if _env.exists():
    for _baris in _env.read_text().splitlines():
        if "=" in _baris and not _baris.strip().startswith("#"):
            _k, _v = _baris.split("=", 1)
            os.environ.setdefault(_k.strip(), os.path.expanduser(_v.strip()))

LLM_URL = os.environ.get("CLIPPER_LLM_URL", "http://127.0.0.1:8765/v1/chat/completions")
LLM_MODEL = os.environ.get("CLIPPER_LLM_MODEL", "mus/muse")
LLM_KEY_FILE = os.environ.get("CLIPPER_LLM_KEY_FILE",
                              str(Path.home() / "workspace/muse-bridge/user.key"))

def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd)[:200], flush=True)
    return subprocess.run(cmd, check=True, **kw)

def unduh(sumber, kerja: Path, maks_durasi, tinggi=0):
    """Unduh resolusi PALING TINGGI (bestvideo+bestaudio, tanpa cap).

    tinggi>0 hanya bila pengguna eksplisit membatasi. Nama cache menyertakan
    id video + tinggi format terpilih, jadi sumber lama resolusi lebih rendah
    tidak pernah terpakai lagi. Return (path_video, subtitle_vtt|None, judul).
    """
    if not sumber.startswith("http"):
        return Path(sumber), None, Path(sumber).stem
    fmt = (f"bv*[height<={tinggi}]+ba/b[height<={tinggi}]" if tinggi else "bv*+ba/b")
    meta = subprocess.run(
        ["yt-dlp", "--no-playlist", "-f", fmt,
         "--print", "%(id)s\t%(height)s\t%(title)s", sumber],
        capture_output=True, text=True).stdout.strip().split("\t")
    vid, tinggi_fmt, judul = (meta + ["video", "0", "video"])[:3]
    dasar = f"sumber-{vid}-{tinggi_fmt}p"
    video = kerja / f"{dasar}.mp4"
    if not video.exists():
        run(["yt-dlp", "--no-playlist", "--ignore-errors", "-f", fmt,
             "--merge-output-format", "mp4", "--write-auto-subs", "--write-subs",
             "--sub-langs", "id.*,en.*", "--sub-format", "vtt",
             "-o", str(kerja / f"{dasar}.%(ext)s"), sumber])
    else:
        print(f"Cache sumber {tinggi_fmt}p dipakai: {video}")
    if maks_durasi:  # potong lokal; --download-sections kena 403 di sebagian video
        potong = kerja / f"{dasar}-trim-{maks_durasi}.mp4"
        if not potong.exists():
            run(["ffmpeg", "-y", "-i", str(video), "-t", str(maks_durasi),
                 "-c", "copy", str(potong)], capture_output=True)
        video = potong
    subs = sorted(kerja.glob(f"{dasar}*.vtt"))
    return video, (subs[0] if subs else None), judul or "video"

def parse_vtt(path):
    segs, cur = [], None
    ts = re.compile(r"(\d+):(\d+):([\d.]+) --> (\d+):(\d+):([\d.]+)")
    for line in Path(path).read_text(errors="ignore").splitlines():
        m = ts.search(line)
        if m:
            g = [float(x) for x in m.groups()]
            cur = {"start": g[0]*3600+g[1]*60+g[2], "end": g[3]*3600+g[4]*60+g[5], "text": ""}
            segs.append(cur)
        elif cur is not None and line.strip() and "-->" not in line:
            teks = re.sub(r"<[^>]+>", "", line).strip()
            if teks and teks not in cur["text"]:
                cur["text"] = (cur["text"] + " " + teks).strip()
    # buang duplikat rolling-caption khas YouTube
    bersih = []
    for s in segs:
        if not s["text"]:
            continue
        if bersih and s["text"].startswith(bersih[-1]["text"]):
            bersih[-1] = s
        elif not bersih or s["text"] != bersih[-1]["text"]:
            bersih.append(s)
    return bersih

def transkrip_whisper(video):
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel(os.environ.get("CLIPPER_WHISPER", "tiny"), device="cpu")
        segmen, _ = model.transcribe(str(video), word_timestamps=True)
        return [{"start": s.start, "end": s.end, "text": s.text.strip(),
                 "words": [{"w": w.word.strip(), "start": w.start, "end": w.end} for w in (s.words or [])]} for s in segmen]
    except ImportError:
        pass
    try:
        import whisper
        model = whisper.load_model(os.environ.get("CLIPPER_WHISPER", "tiny"))
        hasil = model.transcribe(str(video))
        return [{"start": s["start"], "end": s["end"], "text": s["text"].strip()}
                for s in hasil["segments"]]
    except ImportError:
        sys.exit("Tidak ada subtitle bawaan dan Whisper belum terpasang. "
                 "Pasang: pip install faster-whisper")

def analisis(segs, jumlah, mode="podcast"):
    transkrip = "\n".join(f"[{s['start']:.0f}-{s['end']:.0f}] {s['text']}" for s in segs)
    prompt = (
        "Kamu editor Shorts viral. Dari transkrip bertimestamp (detik) berikut, "
        f"pilih {jumlah} momen paling menarik/viral untuk klip vertikal. "
        + ("Mode gamer: prioritaskan momen reaksi/teriakan/komentar heboh dan lonjakan emosi. "
         if mode == "gamer" else
         "Mode podcast: prioritaskan hook, punchline, dan insight yang berdiri sendiri. ")
        + "Syarat: hook kuat di 3 detik pertama, durasi tiap klip 30-60 detik, "
        "mulai dan selesai di batas kalimat, jangan tumpang tindih. "
        "Balas HANYA JSON array tanpa markdown: "
        '[{"start":detik,"end":detik,"judul":"judul clickbait jujur","alasan":"kenapa viral","skor":1-100}]'
        f"\n\nTRANSKRIP:\n{transkrip[:60000]}")
    key = ""
    if Path(LLM_KEY_FILE).exists():
        key = Path(LLM_KEY_FILE).read_text().strip()
    req = urllib.request.Request(LLM_URL, method="POST",
        data=json.dumps({"model": LLM_MODEL,
                         "messages": [{"role": "user", "content": prompt}]}).encode())
    req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", "Bearer " + key)
    with urllib.request.urlopen(req, timeout=600) as r:
        isi = json.loads(r.read())["choices"][0]["message"]["content"]
    m = re.search(r"\[.*\]", isi, re.S)
    if not m:
        sys.exit(f"LLM tidak mengembalikan JSON: {isi[:300]}")
    klip = json.loads(m.group(0))
    return sorted(klip, key=lambda k: -k.get("skor", 0))[:jumlah]

def ass_subtitle(segs, mulai, selesai, path):
    """Subtitle gaya Shorts: 1-3 kata per tampil, kata aktif kuning."""
    def ts(t):
        t = max(0, t)
        return f"{int(t//3600)}:{int(t//60)%60:02d}:{t%60:05.2f}"
    baris = ["""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Shorts,DejaVu Sans,84,&H00FFFFFF,&H0000FFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,60,60,420,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""]
    for s in segs:
        if s["end"] < mulai or s["start"] > selesai:
            continue
        kata = s["text"].split()
        if not kata:
            continue
        dur = max(0.3, s["end"] - s["start"]) / len(kata)
        for i in range(0, len(kata), 3):
            grup = kata[i:i+3]
            for j, _ in enumerate(grup):
                t0 = s["start"] + (i + j) * dur - mulai
                t1 = t0 + dur
                if t1 < 0 or t0 > selesai - mulai:
                    continue
                teks = " ".join(
                    (r"{\c&H00FFFF&\fscx70\fscy70\t(0,120,\fscx125\fscy125)\t(120,240,\fscx110\fscy110)}"
                     + w + r"{\c&HFFFFFF&\fscx100\fscy100}") if k == j else w
                    for k, w in enumerate(grup)).upper()
                baris.append(f"Dialogue: 0,{ts(t0)},{ts(t1)},Shorts,,0,0,0,,{teks}")
    Path(path).write_text("\n".join(baris))


def lacak_wajah(video, mulai, selesai):
    """Deteksi wajah per 0,5 dtk (OpenCV Haar, CPU). Return [(t, cx_rel)] halus,
    atau [] bila OpenCV/wajah tidak ada -> pemanggil fallback center crop."""
    try:
        import cv2
    except ImportError:
        return []
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    titik, t = [], mulai
    while t < selesai:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if ok:
            kecil = cv2.resize(frame, (frame.shape[1] // 2, frame.shape[0] // 2))
            abu = cv2.cvtColor(kecil, cv2.COLOR_BGR2GRAY)
            wajah = det.detectMultiScale(abu, 1.15, 5, minSize=(30, 30))
            if len(wajah):
                x, y, w, h = max(wajah, key=lambda f: f[2] * f[3])
                titik.append((t, (x + w / 2) / kecil.shape[1]))
        t += 0.5
    cap.release()
    if len(titik) < 3:
        return []
    # haluskan: rata-rata bergerak + batasi kecepatan geser crop
    halus, cx = [], titik[0][1]
    for t, x in titik:
        cx += max(-0.06, min(0.06, (x - cx) * 0.35))
        halus.append((t, cx))
    return halus

def render_tracking(video, klip, titik, ass, out):
    """Crop 9:16 mengikuti wajah, frame demi frame via OpenCV -> ffmpeg."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    lebar_crop = int(H * 9 / 16)
    cap.set(cv2.CAP_PROP_POS_MSEC, klip["start"] * 1000)
    # pipe crop pada resolusi aslinya (tanpa turun resolusi dulu), baru scale
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
         "-s", f"{lebar_crop}x{H}", "-r", str(fps), "-i", "-",
         "-ss", str(klip["start"]), "-to", str(klip["end"]), "-i", str(video),
         "-map", "0:v", "-map", "1:a",
         "-vf", f"scale=1080:1920:flags=lanczos,subtitles='{ass}'",
         "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20",
         "-c:a", "aac", "-b:a", "160k", "-shortest",
         "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    def cx_di(t):
        if t <= titik[0][0]: return titik[0][1]
        for (t0, x0), (t1, x1) in zip(titik, titik[1:]):
            if t0 <= t <= t1:
                return x0 + (x1 - x0) * (t - t0) / max(0.01, t1 - t0)
        return titik[-1][1]
    n = int((klip["end"] - klip["start"]) * fps)
    for i in range(n):
        ok, frame = cap.read()
        if not ok:
            break
        cx = cx_di(klip["start"] + i / fps) * W
        x0 = int(max(0, min(W - lebar_crop, cx - lebar_crop / 2)))
        potong_frame = frame[:, x0:x0 + lebar_crop]
        ff.stdin.write(potong_frame.tobytes())
    cap.release(); ff.stdin.close(); ff.wait()
    return ff.returncode == 0

def potong(video, segs, klip, hasil: Path, nomor, mode="podcast"):
    nama = re.sub(r"[^a-z0-9]+", "-", klip["judul"].lower()).strip("-")[:50]
    out = hasil / f"klip-{nomor:02d}-{nama}.mp4"
    ass = hasil / f".klip-{nomor:02d}.ass"
    ass_subtitle(segs, klip["start"], klip["end"], ass)
    if mode == "podcast":
        titik = lacak_wajah(video, klip["start"], klip["end"])
        if titik and render_tracking(video, klip, titik, ass, out):
            ass.unlink(missing_ok=True)
            print(f"  face tracking: {len(titik)} titik wajah, crop mengikuti pembicara")
            return out
        print("  wajah tidak terdeteksi, fallback center crop")
        vf = ("crop='min(iw,ih*9/16)':ih,scale=1080:1920,"
              f"subtitles='{ass}'")
    else:  # gamer: gameplay utuh di tengah, latar blur, subtitle di bawah
        vf = ("split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,"
              "crop=1080:1920,gblur=sigma=40[bg];"
              "[b]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,"
              f"subtitles='{ass}'")
    run(["ffmpeg", "-y", "-ss", str(klip["start"]), "-to", str(klip["end"]),
         "-i", str(video), "-vf", vf,
         "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)],
        capture_output=True)
    ass.unlink(missing_ok=True)
    return out

def buat_preview(klip_path: Path):
    """Preview ringan buat chat: 540x960 crf 23 faststart, target <=2 MB."""
    out = klip_path.with_name(klip_path.stem + "-preview.mp4")
    for crf in ("23", "28", "32"):
        run(["ffmpeg", "-y", "-i", str(klip_path), "-vf", "scale=540:960",
             "-c:v", "libx264", "-preset", "medium", "-crf", crf,
             "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out)],
            capture_output=True)
        if out.stat().st_size <= 2 * 1024 * 1024:
            break
    return out

# Upscale TERAKHIR (setelah klip jadi) via Colab gratis. Notebook-nya milik
# yuvraj108c (repo tanpa lisensi, jadi Clipmuse hanya menautkan, tidak menyalin).
COLAB_REPO = "https://github.com/yuvraj108c/4k-video-upscaler-colab"
COLAB_NOTEBOOK = ("https://colab.research.google.com/github/yuvraj108c/"
                  "4k-video-upscaler-colab/blob/main/"
                  "4k_Video_Upscaler_Colab_(Real_ESRGAN).ipynb")

def siapkan_upscale_colab(klip_files, hasil: Path):
    """Salin klip jadi + tulis instruksi upscale Colab. Return folder-nya."""
    import shutil
    folder = hasil / "upscale-colab"
    folder.mkdir(parents=True, exist_ok=True)
    for f in klip_files:
        shutil.copy2(f, folder / Path(f).name)
    (folder / "INSTRUKSI.md").write_text(f"""# Upscale klip via Colab gratis (langkah TERAKHIR)

Upscale dilakukan paling akhir, sesudah klip jadi — jangan upscale video
sumber penuh (buang waktu, yang dibutuhkan hanya klipnya).

Notebook: [4k Video Upscaler Colab (Real-ESRGAN)]({COLAB_NOTEBOOK})
Repo asli: {COLAB_REPO} — kredit penuh ke yuvraj108c; Clipmuse hanya
menautkan notebook-nya, tidak menyalin kodenya.

1. Buka tautan notebook di atas (butuh akun Google; pakai runtime GPU gratis).
2. Jalankan sel-selnya berurutan sesuai petunjuk notebook.
3. Saat diminta upload, unggah file klip dari folder ini satu per satu.
4. Pilih model RealESRGAN_x4plus (video nyata) dan unduh hasil upscale-nya.
5. Simpan hasil unduhan; itulah file final siap upload.
""")
    print(f"Upscale Colab siap: {folder} (buka {COLAB_NOTEBOOK})")
    return folder

def main():
    ap = argparse.ArgumentParser(description="Video panjang -> klip Shorts 9:16 bersubtitle")
    ap.add_argument("sumber", help="URL YouTube atau path file video lokal")
    ap.add_argument("--klip", type=int, default=3, help="jumlah klip (default 3)")
    ap.add_argument("--mode", choices=["podcast", "gamer"], default="podcast",
                    help="podcast: face tracking pembicara; gamer: gameplay utuh + latar blur")
    ap.add_argument("--hasil", default="hasil", help="folder keluaran")
    ap.add_argument("--tinggi", type=int, default=0,
                    help="batasi tinggi unduhan (default 0 = resolusi paling tinggi)")
    ap.add_argument("--upscale-colab", action="store_true",
                    help="langkah terakhir: siapkan klip jadi + instruksi upscale "
                         "via Colab gratis (yuvraj108c/4k-video-upscaler-colab)")
    ap.add_argument("--transkrip-saja", action="store_true",
                    help="mode agent-otak: unduh+transkrip saja, tulis hasil/transkrip.json lalu berhenti")
    ap.add_argument("--dari-json", metavar="FILE",
                    help="mode agent-otak: potong klip dari JSON pilihan agent (tanpa panggil LLM)")
    ap.add_argument("--maks-durasi-sumber", type=int, default=0,
                    help="unduh N detik pertama saja (buat tes)")
    args = ap.parse_args()

    hasil = Path(args.hasil); hasil.mkdir(parents=True, exist_ok=True)
    kerja = hasil / ".kerja"; kerja.mkdir(exist_ok=True)
    video, sub, judul = unduh(args.sumber, kerja, args.maks_durasi_sumber, args.tinggi)
    print(f"Sumber: {judul} -> {video}")
    segs = parse_vtt(sub) if sub else transkrip_whisper(video)
    if args.maks_durasi_sumber:
        segs = [s for s in segs if s["start"] < args.maks_durasi_sumber]
    print(f"Transkrip: {len(segs)} segmen ({'subtitle bawaan' if sub else 'Whisper'})")
    if not segs:
        sys.exit("Transkrip kosong, berhenti.")
    if args.transkrip_saja:
        (hasil / "transkrip.json").write_text(json.dumps(
            {"sumber": args.sumber, "judul_sumber": judul, "segmen": segs},
            indent=2, ensure_ascii=False))
        print(f"Transkrip siap di {hasil/'transkrip.json'}. Agent: baca, pilih momen, "
              "tulis JSON klip, lalu jalankan ulang dengan --dari-json <file>.")
        return
    if args.dari_json:
        pilihan = json.loads(Path(args.dari_json).read_text())
    else:
        pilihan = analisis(segs, args.klip, args.mode)
    laporan = {"sumber": args.sumber, "judul_sumber": judul, "klip": []}
    klip_files = []
    for i, k in enumerate(pilihan, 1):
        out = potong(video, segs, k, hasil, i, args.mode)
        preview = buat_preview(out)
        print(f"Klip {i}: {k['start']:.0f}-{k['end']:.0f}s skor {k.get('skor')} -> {out} "
              f"(preview {preview.stat().st_size/1024:.0f} KB)")
        laporan["klip"].append({**k, "file": str(out), "preview": str(preview)})
        klip_files.append(out)
    if args.upscale_colab:
        folder = siapkan_upscale_colab(klip_files, hasil)
        laporan["upscale_colab"] = {"folder": str(folder), "notebook": COLAB_NOTEBOOK,
                                     "repo": COLAB_REPO}
    (hasil / "laporan.json").write_text(json.dumps(laporan, indent=2, ensure_ascii=False))
    print(f"Selesai. Laporan: {hasil/'laporan.json'}")

if __name__ == "__main__":
    main()
