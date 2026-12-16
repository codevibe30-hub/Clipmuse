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
    # resolusi tertinggi tetap wajib; di tinggi yang sama pilih codec paling
    # efisien (AV1) supaya unduhan tidak membengkak 3x tanpa beda resolusi
    urut = ["-S", "res,vcodec:av01"]
    meta = subprocess.run(
        ["yt-dlp", "--no-playlist", "-f", fmt] + urut + [
         "--print", "%(id)s\t%(height)s\t%(title)s", sumber],
        capture_output=True, text=True).stdout.strip().split("\t")
    vid, tinggi_fmt, judul = (meta + ["video", "0", "video"])[:3]
    dasar = f"sumber-{vid}-{tinggi_fmt}p"
    video = kerja / f"{dasar}.mp4"
    if not video.exists():
        run(["yt-dlp", "--no-playlist", "--ignore-errors", "-f", fmt] + urut + [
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
    """Parse VTT dengan timestamp PER KATA bila ada.

    Subtitle otomatis YouTube menyimpan waktu mulai tiap kata sebagai tag
    inline (<00:14:43.440><c> ketika</c>). Versi lama membuang tag itu dan
    menginterpolasi kata rata-rata per segmen rolling — hasilnya subtitle
    telat median ~0,4 dtk (terukur di klip Raditya Dika x Dokter Tirta).
    Sekarang kata diambil persis dari tag-nya, didedupe dari rolling
    caption, lalu dikelompokkan jadi segmen yang membawa daftar "words".
    VTT manual tanpa tag kata jatuh ke parse segmen lama.
    """
    def ke_detik(s):
        h, m, d = s.split(":")
        return int(h) * 3600 + int(m) * 60 + float(d)
    ts = re.compile(r"(\d+:\d+:[\d.]+) --> (\d+:\d+:[\d.]+)")
    kata, segs, cur = [], [], None
    for line in Path(path).read_text(errors="ignore").splitlines():
        m = ts.search(line)
        if m:
            cur = {"start": ke_detik(m.group(1)), "end": ke_detik(m.group(2)), "text": ""}
            segs.append(cur)
            continue
        if cur is None or not line.strip() or "-->" in line:
            continue
        if re.search(r"<\d+:\d+:[\d.]+>", line):
            # baris bertag: kata pertama mulai di awal cue, kata berikutnya
            # mulai di tag yang mendahuluinya
            bagian = re.split(r"<(\d+:\d+:[\d.]+)>", line)
            pertama = re.sub(r"<[^>]+>", "", bagian[0]).strip()
            if pertama:
                kata.append({"w": pertama.split()[-1], "start": cur["start"]})
            for i in range(1, len(bagian) - 1, 2):
                w = re.sub(r"<[^>]+>", "", bagian[i + 1]).strip()
                if w:
                    kata.append({"w": w, "start": ke_detik(bagian[i])})
        else:
            teks = re.sub(r"<[^>]+>", "", line).strip()
            if teks and teks not in cur["text"]:
                cur["text"] = (cur["text"] + " " + teks).strip()
    if kata:
        unik, terlihat = [], set()
        for k in sorted(kata, key=lambda x: x["start"]):
            kunci = (round(k["start"], 2), k["w"].lower())
            if kunci not in terlihat:
                terlihat.add(kunci)
                unik.append(k)
        for i, k in enumerate(unik):
            berikut = unik[i + 1]["start"] if i + 1 < len(unik) else k["start"] + 0.4
            k["end"] = max(k["start"] + 0.08, min(berikut, k["start"] + 1.2))
        # kelompokkan jadi segmen: putus di jeda >1 dtk, akhir kalimat,
        # atau 14 kata — segmen membawa words asli untuk subtitle kinetik
        hasil, grup = [], []
        for k in unik:
            if grup and (k["start"] - grup[-1]["end"] > 1.0 or len(grup) >= 14):
                hasil.append(grup); grup = []
            grup.append(k)
            if len(grup) >= 6 and grup[-1]["w"].endswith((".", "?", "!")):
                hasil.append(grup); grup = []
        if grup:
            hasil.append(grup)
        return [{"start": g[0]["start"], "end": g[-1]["end"],
                 "text": " ".join(k["w"] for k in g), "words": g} for g in hasil]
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

def analisis(segs, jumlah, mode="podcast", sinyal_chat=""):
    transkrip = "\n".join(f"[{s['start']:.0f}-{s['end']:.0f}] {s['text']}" for s in segs)
    prompt = (
        "Kamu editor Shorts viral. Dari transkrip bertimestamp (detik) berikut, "
        f"pilih {jumlah} momen paling menarik/viral untuk klip vertikal. "
        + ("Mode gamer: prioritaskan momen reaksi/teriakan/komentar heboh dan lonjakan emosi. "
         if mode == "gamer" else
         "Mode podcast-quote: HANYA kalimat mandiri yang quotable — kuat tanpa "
         "konteks, hook di kata pertama, satu ide utuh, bukan potongan percakapan "
         "biasa; sertakan field quote (kalimat persisnya) dan pembicara. "
         if mode == "podcast-quote" else
         "Mode podcast dua pembicara berdekatan: prioritaskan pertukaran giliran "
         "bicara yang jelas dan punchline; hindari bagian ngomong barengan lama. "
         if mode == "podcast-dekat" else
         "Mode podcast: prioritaskan hook, punchline, dan insight yang berdiri sendiri. ")
        + ("Syarat: durasi tiap klip 8-25 detik, mulai tepat di awal kalimat quote, "
           "selesai di akhir kalimatnya, "
           if mode == "podcast-quote" else
           "Syarat: hook kuat di 3 detik pertama, durasi tiap klip 30-60 detik, ")
        + "mulai dan selesai di batas kalimat, jangan tumpang tindih. "
        "Tiap klip sertakan caption publish siap posting (2-3 kalimat, hook di kalimat "
        "pertama, ajakan komentar di akhir) dan 5-8 hashtag. "
        "Sertakan juga hook line pembuka dan judul beda per platform "
        "(judul_tiktok, judul_shorts, judul_reels). "
        + (sinyal_chat + " " if sinyal_chat else "")
        + "Balas HANYA JSON array tanpa markdown: "
        '[{"start":detik,"end":detik,"judul":"judul clickbait jujur","alasan":"kenapa viral",'
        '"skor":1-100,"hook":"hook line pembuka","quote":"kalimat quote persis (mode podcast-quote)",'
        '"pembicara":"nama pembicara quote","judul_tiktok":"...","judul_shorts":"...",'
        '"judul_reels":"...","caption":"teks postingan siap posting","hashtag":["#shorts","#viral"]}]'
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
    # Timing kata ASLI (tag VTT / word_timestamps Whisper) dipakai apa
    # adanya; interpolasi rata per segmen hanya fallback bila tidak ada
    # words sama sekali — interpolasi itulah penyebab subtitle telat.
    semua = []
    for s in segs:
        if s.get("words"):
            semua += [dict(k) for k in s["words"]
                      if mulai - 0.5 <= k["start"] <= selesai]
        elif mulai - 0.5 <= s["start"] <= selesai:
            kata = s["text"].split()
            if kata:
                dur = max(0.3, s["end"] - s["start"]) / len(kata)
                semua += [{"w": w, "start": s["start"] + i * dur,
                           "end": s["start"] + (i + 1) * dur}
                          for i, w in enumerate(kata)]
    semua.sort(key=lambda k: k["start"])
    i = 0
    while i < len(semua):
        grup = [semua[i]]
        while (len(grup) < 3 and i + len(grup) < len(semua)
               and semua[i + len(grup)]["start"] - grup[-1]["end"] < 0.7):
            grup.append(semua[i + len(grup)])
        for j, k in enumerate(grup):
            t0 = k["start"] - mulai
            berikut = (semua[i + j + 1]["start"] if i + j + 1 < len(semua)
                       else k.get("end", k["start"] + 0.4))
            t1 = min(berikut, k.get("end", berikut) + 0.25) - mulai
            t1 = max(t1, t0 + 0.12)
            if t1 < 0 or t0 > selesai - mulai:
                continue
            teks = " ".join(
                (r"{\c&H00FFFF&\fscx70\fscy70\t(0,120,\fscx125\fscy125)\t(120,240,\fscx110\fscy110)}"
                 + g["w"] + r"{\c&HFFFFFF&\fscx100\fscy100}") if n == j else g["w"]
                for n, g in enumerate(grup)).upper()
            baris.append(f"Dialogue: 0,{ts(max(0, t0))},{ts(t1)},Shorts,,0,0,0,,{teks}")
        i += len(grup)
    Path(path).write_text("\n".join(baris))


# Face tracking mode podcast — teknik dasar diadaptasi dari
# Anil-matcha/AI-Youtube-Shorts-Generator (MIT): deteksi TIAP FRAME,
# wajah terbesar = pembicara, EMA motion smoothing alpha 0,15/frame,
# tahan posisi terakhir bila wajah hilang sesaat. Di atas itu Clipmuse
# memakai detektor YuNet (DNN, jauh lebih akurat dari Haar) dan memilih
# pembicara aktif dari gerakan mulut bila ada >1 wajah.
MODEL_YUNET = Path(__file__).with_name("models") / "face_detection_yunet_2023mar.onnx"

def _detektor_wajah(cv2, lebar_det):
    """Return (nama, fungsi(frame_kecil)->[(cx_rel, lebar_rel, kotak_mulut|None)])."""
    if MODEL_YUNET.exists() and hasattr(cv2, "FaceDetectorYN"):
        det = cv2.FaceDetectorYN.create(str(MODEL_YUNET), "", (lebar_det, lebar_det * 9 // 16),
                                        0.6, 0.3, 5000)
        def deteksi_yunet(kecil):
            det.setInputSize((kecil.shape[1], kecil.shape[0]))
            _, wajah = det.detect(kecil)
            hasil = []
            for f in (wajah if wajah is not None else []):
                mulut = (int(min(f[10], f[12]) - f[2] * 0.15), int((f[11] + f[13]) / 2 - f[3] * 0.18),
                         int(max(f[10], f[12]) + f[2] * 0.15), int((f[11] + f[13]) / 2 + f[3] * 0.18))
                hasil.append(((f[0] + f[2] / 2) / kecil.shape[1], f[2] / kecil.shape[1], mulut))
            return hasil
        return "YuNet", deteksi_yunet
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    def deteksi_haar(kecil):
        abu = cv2.cvtColor(kecil, cv2.COLOR_BGR2GRAY)
        return [((x + w / 2) / kecil.shape[1], w / kecil.shape[1], None)
                for x, y, w, h in det.detectMultiScale(abu, 1.1, 5, minSize=(40, 40))]
    return "Haar", deteksi_haar

def render_tracking(video, klip, ass, out):
    """Satu pass per frame: deteksi wajah -> pilih pembicara aktif ->
    EMA smoothing -> crop 9:16 -> pipe ffmpeg (scale+subtitle+loudnorm).
    Return (berhasil, statistik) — statistik membuktikan crop bergerak."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    lebar_crop = int(H * 9 / 16)
    nama_det, deteksi = _detektor_wajah(cv2, 640)
    cap.set(cv2.CAP_PROP_POS_MSEC, klip["start"] * 1000)
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
         "-s", f"{lebar_crop}x{H}", "-r", str(fps), "-i", "-",
         "-ss", str(klip["start"]), "-to", str(klip["end"]), "-i", str(video),
         "-map", "0:v", "-map", "1:a",
         "-vf", f"scale=1080:1920:flags=lanczos,subtitles='{ass}'",
         "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-threads", "2",
         "-c:a", "aac", "-b:a", "160k", "-shortest",
         "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    trek, id_berikut, target, calon, hitung_calon = {}, 0, None, None, 0
    # pembicara barengan: TAHAN di pembicara dominan, jangan loncat-loncat.
    # Ganti target hanya bila calon jelas lebih dominan (skor >2,2x) secara
    # konsisten >=20 frame DAN target sekarang sudah ditahan >=2,5 dtk.
    # Bila keduanya sama-sama aktif terus, agent memakai --multicam (2-up).
    target_sejak, ganti_pembicara, frame_barengan = 0.0, 0, 0
    crop_cx, abu_prev = 0.5, None
    # anti-jitter eksplisit: dead zone, batas kecepatan+akselerasi geser
    DEAD_ZONE = 0.035          # wajah di zona aman ini -> crop DIAM
    V_MAKS, A_MAKS = 0.006, 0.0015        # rel/frame, gerak normal
    V_TRANSISI, A_TRANSISI = 0.02, 0.006  # ganti pembicara/shot: halus tapi cepat
    kecepatan, cut_terdeteksi = 0.0, 0
    jitter = []  # |geser crop| per frame saat pembicara di dead zone (harus ~0)
    n = int((klip["end"] - klip["start"]) * fps)
    frame_terdeteksi, crop_per_detik = 0, []
    for i in range(n):
        ok, frame = cap.read()
        if not ok:
            break
        t = klip["start"] + i / fps
        kecil = cv2.resize(frame, (640, max(2, int(640 * H / W))))
        abu = cv2.cvtColor(kecil, cv2.COLOR_BGR2GRAY)
        wajah = deteksi(kecil)
        if wajah:
            frame_terdeteksi += 1
        # cocokkan wajah ke trek (orang yang sama) berdasarkan kedekatan posisi
        terpakai = set()
        for cx, w, mulut in wajah:
            gerak = 0.0
            if mulut and abu_prev is not None:
                x0, y0 = max(0, mulut[0]), max(0, mulut[1])
                x1, y1 = min(abu.shape[1], mulut[2]), min(abu.shape[0], mulut[3])
                if x1 > x0 and y1 > y0:
                    gerak = float(cv2.absdiff(abu[y0:y1, x0:x1], abu_prev[y0:y1, x0:x1]).mean())
            dekat = [(abs(tr["cx"] - cx), tid) for tid, tr in trek.items()
                     if tid not in terpakai and abs(tr["cx"] - cx) < 0.15]
            if dekat:
                tid = min(dekat)[1]
                tr = trek[tid]
                tr["gerak"] = tr["gerak"] * 0.85 + gerak * 0.15
                # EMA posisi wajah (ala Kalman sederhana): buang noise deteksi
                tr.update(cx=tr["cx"] * 0.7 + cx * 0.3, w=w, terakhir=t)
            else:
                tid, id_berikut = id_berikut, id_berikut + 1
                trek[tid] = {"cx": cx, "w": w, "gerak": gerak, "terakhir": t}
            terpakai.add(tid)
        abu_sebelumnya, abu_prev = abu_prev, abu
        trek = {tid: tr for tid, tr in trek.items() if t - tr["terakhir"] < 1.0}
        if trek:
            skor = {tid: (tr["gerak"] + 2.0) * tr["w"] * 10 for tid, tr in trek.items()}
            terbaik = max(skor, key=skor.get)
            aktif = [tid for tid, tr in trek.items() if tr["gerak"] > 1.0]
            if len(aktif) >= 2:
                frame_barengan += 1  # dua pembicara bicara bersamaan
            if target not in trek:
                target, calon, hitung_calon = terbaik, None, 0
                target_sejak = t
            elif (terbaik != target and skor[terbaik] > skor[target] * 2.2
                  and t - target_sejak >= 2.5):
                # calon harus JELAS lebih dominan + konsisten; saat barengan
                # skor mirip-mirip sehingga crop tahan di dominan, tidak
                # loncat-loncat bolak-balik
                hitung_calon = hitung_calon + 1 if calon == terbaik else 1
                calon = terbaik
                if hitung_calon >= 20:
                    target, calon, hitung_calon = terbaik, None, 0
                    target_sejak, ganti_pembicara = t, ganti_pembicara + 1
            else:
                calon, hitung_calon = None, 0
            tujuan = trek[target]["cx"]
            # cut shot terdeteksi dari lompatan gambar keseluruhan: hanya
            # saat itu crop boleh langsung pindah ke pembicara baru
            beda_frame = (float(cv2.absdiff(abu, abu_sebelumnya).mean())
                          if abu_sebelumnya is not None else 0.0)
            selisih = tujuan - crop_cx
            if beda_frame > 28 and abs(selisih) > 0.12:
                crop_cx, kecepatan = tujuan, 0.0
                cut_terdeteksi += 1
                target_sejak = t
            elif abs(selisih) <= DEAD_ZONE:
                # dead zone: pembicara bergerak kecil -> crop diam, anti-getar
                kecepatan *= 0.5
                jitter.append(abs(kecepatan))
                crop_cx += kecepatan
            else:
                # kejar tujuan dengan batas kecepatan + akselerasi (transisi
                # halus saat ganti pembicara, tidak lompat kasar)
                transisi = abs(selisih) > 0.15
                v_maks = V_TRANSISI if transisi else V_MAKS
                a_maks = A_TRANSISI if transisi else A_MAKS
                v_tujuan = max(-v_maks, min(v_maks, selisih * 0.12))
                kecepatan += max(-a_maks, min(a_maks, v_tujuan - kecepatan))
                crop_cx += kecepatan
        if i % int(fps) == 0:
            crop_per_detik.append((round(t - klip["start"]), round(float(crop_cx), 3)))
        x0 = int(max(0, min(W - lebar_crop, crop_cx * W - lebar_crop / 2)))
        try:
            ff.stdin.write(frame[:, x0:x0 + lebar_crop].tobytes())
        except BrokenPipeError:
            break
    cap.release()
    try:
        ff.stdin.close()
    except BrokenPipeError:
        pass
    ff.wait()
    statistik = {"detektor": nama_det, "frame": n, "frame_terdeteksi": frame_terdeteksi,
                 "crop_per_detik": crop_per_detik,
                 "crop_min": float(min((c for _, c in crop_per_detik), default=0.5)),
                 "crop_max": float(max((c for _, c in crop_per_detik), default=0.5)),
                 "cut_terdeteksi": cut_terdeteksi,
                 "ganti_pembicara": ganti_pembicara,
                 "frame_pembicara_barengan": frame_barengan,
                 "jitter_rata_per_frame": round(float(sum(jitter) / len(jitter)), 5) if jitter else 0,
                 "jitter_maks_per_frame": round(float(max(jitter)), 5) if jitter else 0}
    return ff.returncode == 0, statistik

def potong(video, segs, klip, hasil: Path, nomor, mode="podcast",
           multicam=False, bilingual=False, terjemahan_file=None):
    nama = re.sub(r"[^a-z0-9]+", "-", klip["judul"].lower()).strip("-")[:50]
    out = hasil / f"klip-{nomor:02d}-{nama}.mp4"
    ass = hasil / f".klip-{nomor:02d}.ass"
    if bilingual:
        import fitur_lanjut
        terjemahan = (json.loads(Path(terjemahan_file).read_text())
                      if terjemahan_file else
                      fitur_lanjut.terjemahkan(segs, klip["start"], klip["end"]))
        fitur_lanjut.ass_bilingual(segs, klip["start"], klip["end"], ass, terjemahan)
    else:
        ass_subtitle(segs, klip["start"], klip["end"], ass)
    if mode == "podcast-quote" and klip.get("quote"):
        import podcast_lanjut
        podcast_lanjut.ass_tambah_quote(ass, klip["quote"],
                                        klip["end"] - klip["start"],
                                        klip.get("pembicara", ""))
    if mode == "podcast-dekat":
        import podcast_lanjut
        out, info = podcast_lanjut.render_dekat(video, klip, ass, out)
        klip["podcast_dekat"] = info
        print(f"  podcast-dekat: {info}")
        ass.unlink(missing_ok=True)
        return out
    if multicam and mode == "podcast":
        import fitur_lanjut
        out, info = fitur_lanjut.render_dua_up(video, klip, ass, out)
        klip["multicam"] = info
        ass.unlink(missing_ok=True)
        return out
    if mode in ("podcast", "podcast-quote"):
        try:
            berhasil, st = render_tracking(video, klip, ass, out)
        except ImportError:
            berhasil, st = False, None
        if berhasil and st and st["frame_terdeteksi"] > st["frame"] * 0.05:
            ass.unlink(missing_ok=True)
            print(f"  face tracking {st['detektor']}: wajah di {st['frame_terdeteksi']}/"
                  f"{st['frame']} frame, crop bergerak cx {st['crop_min']}..{st['crop_max']}")
            print("  crop cx per detik:", " ".join(f"{d}:{c}" for d, c in st["crop_per_detik"]))
            print(f"  anti-jitter: geser crop saat pembicara diam rata-rata "
                  f"{st['jitter_rata_per_frame']} maks {st['jitter_maks_per_frame']} rel/frame, "
                  f"cut shot terdeteksi {st['cut_terdeteksi']}x")
            klip["face_tracking"] = st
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
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-threads", "2",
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
    ap.add_argument("--klip", type=int, default=None,
                    help="jumlah klip (default 3, atau 8 dengan --batch)")
    ap.add_argument("--batch", action="store_true",
                    help="batch: satu video panjang jadi 5-10 klip sekaligus "
                         "(default 8; atur dengan --klip)")
    ap.add_argument("--mode", choices=["podcast", "gamer", "podcast-dekat", "podcast-quote"], default="podcast",
                    help="podcast: face tracking; podcast-dekat: 2 pembicara berdekatan, "
                         "switch halus/2-up; podcast-quote: momen quotable + overlay "
                         "quote; gamer: gameplay utuh + latar blur")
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
    ap.add_argument("--subtitle", metavar="FILE",
                    help="file subtitle VTT untuk sumber file lokal (mis. render "
                         "GitHub Actions); tanpa ini file lokal ditranskrip Whisper")
    ap.add_argument("--maks-durasi-sumber", type=int, default=0,
                    help="unduh N detik pertama saja (buat tes)")
    ap.add_argument("--multicam", action="store_true",
                    help="podcast multi-pembicara: layout split-screen 2-up")
    ap.add_argument("--jump-cut", action="store_true",
                    help="buang jeda diam dari tiap klip jadi (silence jump cut)")
    ap.add_argument("--chat-file", metavar="FILE",
                    help="file chat replay livestream (JSON/JSONL/live_chat yt-dlp); "
                         "keramaian chat jadi sinyal pemilihan momen")
    ap.add_argument("--resep", metavar="FILE",
                    help="file resep gaya dari style cloner (fitur_lanjut.py resep)")
    ap.add_argument("--bilingual", action="store_true",
                    help="subtitle bilingual Indonesia + Inggris")
    ap.add_argument("--terjemahan", metavar="FILE",
                    help="JSON terjemahan per indeks segmen (mode agent-otak); "
                         "tanpa ini diterjemahkan endpoint LLM")
    ap.add_argument("--rasio", action="store_true",
                    help="ekspor tiap klip ke 9:16, 1:1, dan 16:9")
    args = ap.parse_args()
    if args.klip is None:
        args.klip = 8 if args.batch else 3

    hasil = Path(args.hasil); hasil.mkdir(parents=True, exist_ok=True)
    kerja = hasil / ".kerja"; kerja.mkdir(exist_ok=True)
    video, sub, judul = unduh(args.sumber, kerja, args.maks_durasi_sumber, args.tinggi)
    print(f"Sumber: {judul} -> {video}")
    if args.subtitle:
        segs = parse_vtt(args.subtitle)
    elif sub:
        segs = parse_vtt(sub)
    else:
        segs = transkrip_whisper(video)
    if args.maks_durasi_sumber:
        segs = [s for s in segs if s["start"] < args.maks_durasi_sumber]
    print(f"Transkrip: {len(segs)} segmen "
          f"({'subtitle VTT' if (sub or args.subtitle) else 'Whisper'})")
    if not segs:
        sys.exit("Transkrip kosong, berhenti.")
    if args.transkrip_saja:
        import fitur_lanjut
        (hasil / "transkrip.json").write_text(json.dumps(
            {"sumber": args.sumber, "judul_sumber": judul, "segmen": segs,
             "kata": fitur_lanjut.indeks_kata(segs)},
            indent=2, ensure_ascii=False))
        print(f"Transkrip siap di {hasil/'transkrip.json'}. Agent: baca, pilih momen, "
              "tulis JSON klip, lalu jalankan ulang dengan --dari-json <file>.")
        return
    import fitur_lanjut
    if args.dari_json:
        pilihan = json.loads(Path(args.dari_json).read_text())
    else:
        sinyal = ""
        if args.chat_file:
            sinyal = fitur_lanjut.ringkas_panas(
                fitur_lanjut.panas_chat(args.chat_file))
        pilihan = analisis(segs, args.klip, args.mode, sinyal)
    # word-index highlight: agent boleh memilih kata_awal/kata_akhir
    pilihan = fitur_lanjut.selesaikan_word_index(segs, pilihan)
    for k in pilihan:  # hook line + judul per platform
        k.update({a: b for a, b in fitur_lanjut.judul_platform(k).items()
                  if not k.get(a)})
    if args.resep:
        print(f"Resep gaya dipakai: {args.resep} "
              f"({json.loads(Path(args.resep).read_text()).get('layout')})")
    import fitur
    laporan = {"sumber": args.sumber, "judul_sumber": judul, "mode": args.mode,
               "batch": bool(args.batch), "klip": []}
    klip_files = []
    for i, k in enumerate(pilihan, 1):
        out = potong(video, segs, k, hasil, i, args.mode,
                     multicam=args.multicam, bilingual=args.bilingual,
                     terjemahan_file=args.terjemahan)
        if args.jump_cut:
            out, st = fitur_lanjut.jump_cut(out)
            k["jump_cut"] = st
            print(f"  jump cut: {st['jeda_dibuang']} jeda dibuang, "
                  f"{st['durasi_awal']}s -> {st['durasi_akhir']}s")
        if args.rasio:
            k["rasio"] = fitur_lanjut.ekspor_rasio(out, hasil)
        preview = buat_preview(out)
        cover_info = {}
        cover = fitur.buat_cover(out, k.get("judul", f"Klip {i}"), info=cover_info)
        if args.mode == "podcast-quote" and k.get("quote"):
            import podcast_lanjut
            cover = podcast_lanjut.buat_cover_quote(
                out, k["quote"], pembicara=k.get("pembicara", ""))
        k["cover_info"] = cover_info
        caption_file = fitur.tulis_caption(k, out.with_name(out.stem + "-caption.txt"))
        print(f"Klip {i}: {k['start']:.0f}-{k['end']:.0f}s skor {k.get('skor')} -> {out} "
              f"(preview {preview.stat().st_size/1024:.0f} KB, cover {cover.name}, "
              f"caption {caption_file.name})")
        laporan["klip"].append({**k, "file": str(out), "preview": str(preview),
                                "cover": str(cover), "caption_file": str(caption_file)})
        klip_files.append(out)
    if args.upscale_colab:
        folder = siapkan_upscale_colab(klip_files, hasil)
        laporan["upscale_colab"] = {"folder": str(folder), "notebook": COLAB_NOTEBOOK,
                                     "repo": COLAB_REPO}
    laporan = fitur.rapikan_laporan(laporan)
    (hasil / "laporan.json").write_text(json.dumps(laporan, indent=2, ensure_ascii=False))
    fitur.cetak_ringkasan(laporan)
    print(f"Selesai. Laporan: {hasil/'laporan.json'}")

if __name__ == "__main__":
    main()
