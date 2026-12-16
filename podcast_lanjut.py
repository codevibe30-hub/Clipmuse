#!/usr/bin/env python3
"""Mode podcast lanjutan Clipmuse.

1. podcast-dekat: dua pembicara duduk BERDEKATAN dalam satu shot.
   Aturan switch (wajib, juga tertulis di SKILL.md):
   - Crop 9:16 bergeser HALUS mengikuti giliran bicara: anti-jitter
     (dead zone, EMA posisi wajah, batas kecepatan+akselerasi geser).
   - Ngomong barengan: TAHAN di pembicara dominan (skor gerakan mulut x
     ukuran wajah); ganti target hanya bila calon >2,2x lebih dominan,
     konsisten >=20 frame, dan target sekarang ditahan >=2,5 detik.
     Tidak pernah ping-pong.
   - Keduanya sama aktif terus (pra-pindai: >=35% sampel dua mulut
     bergerak): layout split-screen 2-up, bukan crop berpindah-pindah.
   - Zoom secukupnya: lebar crop menyesuaikan ukuran wajah pembicara
     (target wajah ~20% lebar crop, dibatasi 0,5-1,0x crop 9:16 penuh)
     supaya wajah tidak terlalu kecil di shot lebar; zoom digeser halus
     (EMA + batas laju), tidak memompa (pumping).
   - Pindah langsung hanya saat cut shot terdeteksi.
2. podcast-quote: momen quotable (kriteria di SKILL.md). Klip dilengkapi
   overlay teks quote besar di awal klip + cover quote.
"""
import subprocess, textwrap
from pathlib import Path

MODEL_YUNET = Path(__file__).with_name("models") / "face_detection_yunet_2023mar.onnx"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def _deteksi(cv2, kecil):
    """Return [(cx, cy, lebar_rel, kotak_mulut)] dari YuNet; Haar fallback."""
    h, w = kecil.shape[:2]
    if MODEL_YUNET.exists() and hasattr(cv2, "FaceDetectorYN"):
        if not hasattr(_deteksi, "_det"):
            _deteksi._det = cv2.FaceDetectorYN.create(
                str(MODEL_YUNET), "", (w, h), 0.6, 0.3, 5000)
        det = _deteksi._det
        det.setInputSize((w, h))
        _, wajah = det.detect(kecil)
        hasil = []
        for f in (wajah if wajah is not None else []):
            mulut = (int(min(f[10], f[12]) - f[2] * 0.15),
                     int((f[11] + f[13]) / 2 - f[3] * 0.18),
                     int(max(f[10], f[12]) + f[2] * 0.15),
                     int((f[11] + f[13]) / 2 + f[3] * 0.18))
            hasil.append(((f[0] + f[2] / 2) / w, (f[1] + f[3] / 2) / h,
                          f[2] / w, mulut))
        return hasil
    det = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    abu = cv2.cvtColor(kecil, cv2.COLOR_BGR2GRAY)
    return [((x + fw / 2) / w, (y + fh / 2) / h, fw / w, None)
            for x, y, fw, fh in det.detectMultiScale(abu, 1.1, 5, minSize=(40, 40))]


def _gerak_mulut(cv2, abu, abu_prev, mulut):
    if not mulut or abu_prev is None:
        return 0.0
    x0, y0 = max(0, mulut[0]), max(0, mulut[1])
    x1, y1 = min(abu.shape[1], mulut[2]), min(abu.shape[0], mulut[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return float(cv2.absdiff(abu[y0:y1, x0:x1], abu_prev[y0:y1, x0:x1]).mean())


def _pra_pindai(video, klip):
    """Sampel tiap 0,5 dtk: rasio frame dua mulut bergerak bersamaan."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    sampel = barengan = dua_wajah = 0
    abu_prev = None
    t = klip["start"]
    while t < klip["end"]:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if ok:
            kecil = cv2.resize(frame, (640, max(2, int(640 * H / W))))
            abu = cv2.cvtColor(kecil, cv2.COLOR_BGR2GRAY)
            wajah = _deteksi(cv2, kecil)
            if len(wajah) >= 2:
                dua_wajah += 1
                aktif = sum(1 for _, _, _, m in wajah
                            if _gerak_mulut(cv2, abu, abu_prev, m) > 1.0)
                if aktif >= 2:
                    barengan += 1
            abu_prev = abu
            sampel += 1
        t += 0.5
    cap.release()
    return {"sampel": sampel, "dua_wajah": dua_wajah,
            "rasio_barengan": round(barengan / sampel, 3) if sampel else 0.0}


def render_dekat(video, klip, ass, out):
    """Podcast 2 pembicara berdekatan. Return (out, statistik)."""
    import cv2
    pindai = _pra_pindai(video, klip)
    if pindai["rasio_barengan"] >= 0.35 and pindai["dua_wajah"] >= 4:
        # keduanya sama aktif terus: split-screen 2-up, jangan ping-pong
        import fitur_lanjut
        out, info = fitur_lanjut.render_dua_up(video, klip, ass, out)
        info = {k: ([float(x) for x in v] if isinstance(v, list) else v)
                for k, v in info.items()}
        return out, {"layout": "2-up (sama aktif)", **pindai, **info}

    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    crop_penuh = H * 9 / 16
    cap.set(cv2.CAP_PROP_POS_MSEC, klip["start"] * 1000)
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
         "-s", "540x960", "-r", str(fps), "-i", "-",
         "-ss", str(klip["start"]), "-to", str(klip["end"]), "-i", str(video),
         "-map", "0:v", "-map", "1:a",
         "-vf", f"scale=1080:1920:flags=lanczos,subtitles='{ass}'",
         "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-threads", "2",
         "-c:a", "aac", "-b:a", "160k", "-shortest",
         "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    DEAD_ZONE, V_MAKS, A_MAKS = 0.035, 0.006, 0.0015
    V_TRANSISI, A_TRANSISI = 0.02, 0.006
    trek, id_berikut, target, calon, hitung_calon = {}, 0, None, None, 0
    target_sejak, ganti, frame_barengan, cut = 0.0, 0, 0, 0
    crop_cx, crop_cy, lebar_crop, kecepatan = 0.5, 0.42, crop_penuh, 0.0
    abu_prev = None
    n = int((klip["end"] - klip["start"]) * fps)
    terdeteksi, per_detik, zoom_per_detik = 0, [], []
    for i in range(n):
        ok, frame = cap.read()
        if not ok:
            break
        t = klip["start"] + i / fps
        kecil = cv2.resize(frame, (640, max(2, int(640 * H / W))))
        abu = cv2.cvtColor(kecil, cv2.COLOR_BGR2GRAY)
        wajah = _deteksi(cv2, kecil)
        if wajah:
            terdeteksi += 1
        terpakai = set()
        for cx, cy, w, mulut in wajah:
            gerak = _gerak_mulut(cv2, abu, abu_prev, mulut)
            dekat = [(abs(tr["cx"] - cx), tid) for tid, tr in trek.items()
                     if tid not in terpakai and abs(tr["cx"] - cx) < 0.15]
            if dekat:
                tid = min(dekat)[1]; tr = trek[tid]
                tr["gerak"] = tr["gerak"] * 0.85 + gerak * 0.15
                tr.update(cx=tr["cx"] * 0.7 + cx * 0.3,
                          cy=tr["cy"] * 0.7 + cy * 0.3, w=w, terakhir=t)
            else:
                tid, id_berikut = id_berikut, id_berikut + 1
                trek[tid] = {"cx": cx, "cy": cy, "w": w, "gerak": gerak, "terakhir": t}
            terpakai.add(tid)
        abu_sebelumnya, abu_prev = abu_prev, abu
        trek = {tid: tr for tid, tr in trek.items() if t - tr["terakhir"] < 1.0}
        if trek:
            skor = {tid: (tr["gerak"] + 2.0) * tr["w"] * 10 for tid, tr in trek.items()}
            terbaik = max(skor, key=skor.get)
            if sum(1 for tr in trek.values() if tr["gerak"] > 1.0) >= 2:
                frame_barengan += 1
            if target not in trek:
                target, calon, hitung_calon, target_sejak = terbaik, None, 0, t
            elif (terbaik != target and skor[terbaik] > skor[target] * 2.2
                  and t - target_sejak >= 2.5):
                hitung_calon = hitung_calon + 1 if calon == terbaik else 1
                calon = terbaik
                if hitung_calon >= 20:
                    target, calon, hitung_calon = terbaik, None, 0
                    target_sejak, ganti = t, ganti + 1
            else:
                calon, hitung_calon = None, 0
            tr = trek[target]
            tujuan, tujuan_cy = tr["cx"], min(0.55, max(0.25, tr["cy"]))
            # zoom secukupnya: wajah ~20% lebar crop, dibatasi, digeser halus
            lebar_tujuan = max(crop_penuh * 0.5,
                               min(crop_penuh, tr["w"] * W / 0.20))
            lebar_crop += max(-crop_penuh * 0.004,
                              min(crop_penuh * 0.004,
                                  (lebar_tujuan - lebar_crop) * 0.03))
            crop_cy += (tujuan_cy - crop_cy) * 0.03
            beda = (float(cv2.absdiff(abu, abu_sebelumnya).mean())
                    if abu_sebelumnya is not None else 0.0)
            selisih = tujuan - crop_cx
            if beda > 28 and abs(selisih) > 0.12:
                crop_cx, kecepatan, cut, target_sejak = tujuan, 0.0, cut + 1, t
            elif abs(selisih) <= DEAD_ZONE:
                kecepatan *= 0.5
                crop_cx += kecepatan
            else:
                transisi = abs(selisih) > 0.15
                v_maks = V_TRANSISI if transisi else V_MAKS
                a_maks = A_TRANSISI if transisi else A_MAKS
                v_tujuan = max(-v_maks, min(v_maks, selisih * 0.12))
                kecepatan += max(-a_maks, min(a_maks, v_tujuan - kecepatan))
                crop_cx += kecepatan
        if i % int(fps) == 0:
            per_detik.append((round(t - klip["start"]), round(float(crop_cx), 3)))
            zoom_per_detik.append(round(float(crop_penuh / lebar_crop), 2))
        lc = int(lebar_crop); lh = int(lc * 16 / 9)
        x0 = int(max(0, min(W - lc, crop_cx * W - lc / 2)))
        y0 = int(max(0, min(H - lh, crop_cy * H - lh * 0.38)))
        potong = frame[y0:y0 + lh, x0:x0 + lc]
        try:
            ff.stdin.write(cv2.resize(potong, (540, 960)).tobytes())
        except BrokenPipeError:
            break
    cap.release()
    try:
        ff.stdin.close()
    except BrokenPipeError:
        pass
    ff.wait()
    statistik = {"layout": "crop switch halus", **pindai, "frame": n,
                 "frame_terdeteksi": terdeteksi, "ganti_pembicara": ganti,
                 "frame_pembicara_barengan": frame_barengan, "cut_terdeteksi": cut,
                 "crop_per_detik": per_detik, "zoom_per_detik": zoom_per_detik,
                 "zoom_maks": max(zoom_per_detik, default=1.0)}
    return out, statistik


# ------------------------------------------------------------------- quote
def ass_tambah_quote(ass_path, quote, durasi_klip, pembicara=""):
    """Sisipkan overlay teks quote besar di awal klip ke file ASS."""
    teks = quote.strip().strip('"“”')
    if not teks:
        return
    tampil = min(4.0, max(2.0, durasi_klip * 0.35))
    bungkus = "\\N".join(textwrap.wrap(f'“{teks}”', width=22))
    if pembicara:
        bungkus += f"\\N{{\\fs44\\c&H00FFFF&}}— {pembicara}"
    gaya = ("Style: Quote,DejaVu Sans,64,&H00FFFFFF,&H0000FFFF,&H00000000,"
            "&H96000000,-1,0,0,0,100,100,0,0,1,5,2,8,70,70,180,1")
    isi = Path(ass_path).read_text()
    isi = isi.replace("[Events]", gaya + "\n[Events]", 1)
    def ts(t):
        return f"{int(t//3600)}:{int(t//60)%60:02d}:{t%60:05.2f}"
    isi += (f"\nDialogue: 1,{ts(0)},{ts(tampil)},Quote,,0,0,0,,"
            r"{\fad(200,300)}" + bungkus)
    Path(ass_path).write_text(isi)


def buat_cover_quote(klip_file, quote, out=None, pembicara=""):
    """Cover quote 1080x1920: frame klip digelapkan + quote besar."""
    from PIL import Image, ImageDraw, ImageFont, ImageFilter
    klip_file = Path(klip_file)
    out = Path(out) if out else klip_file.with_name(klip_file.stem + "-cover-quote.jpg")
    frame_jpg = klip_file.with_name(".frame-quote.jpg")
    subprocess.run(["ffmpeg", "-y", "-ss", "1", "-i", str(klip_file),
                    "-frames:v", "1", str(frame_jpg)],
                   capture_output=True, check=True)
    img = Image.open(frame_jpg).convert("RGB").resize((1080, 1920))
    img = img.filter(ImageFilter.GaussianBlur(6))
    gelap = Image.new("RGB", img.size, (0, 0, 0))
    img = Image.blend(img, gelap, 0.55)
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT_BOLD, 66)
    baris = textwrap.wrap(f'“{quote.strip().strip(chr(34))}”', width=19)
    tinggi = len(baris) * 88
    y = (1920 - tinggi) // 2 - 120
    d.rectangle([70, y - 50, 1010, y + tinggi + 130], fill=(0, 0, 0))
    for b in baris:
        lebar = d.textlength(b, font=font)
        d.text(((1080 - lebar) / 2, y), b, font=font, fill=(255, 255, 255))
        y += 88
    if pembicara:
        font2 = ImageFont.truetype(FONT_BOLD, 52)
        teks = f"— {pembicara}"
        d.text(((1080 - d.textlength(teks, font=font2)) / 2, y + 20),
               teks, font=font2, fill=(255, 220, 0))
    img.save(out, quality=88)
    frame_jpg.unlink(missing_ok=True)
    return out
