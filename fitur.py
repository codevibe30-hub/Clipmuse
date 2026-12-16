"""Fitur ala AutoClip untuk Clipmuse: cover otomatis, caption publish,
laporan skor rapi. Dipakai clipper.py; tidak memilih momen (itu otak agent/LLM).
"""
import json, re, subprocess, textwrap
from pathlib import Path

def _font(tebal=True):
    kandidat = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if tebal
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf" if tebal
        else "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if tebal
        else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    return next((f for f in kandidat if Path(f).exists()), None)

MODEL_YUNET = Path(__file__).with_name("models") / "face_detection_yunet_2023mar.onnx"

def _deteksi_wajah_cover(cv2, frame):
    """Wajah di satu frame BGR -> [{cx,cy,lebar,tinggi,skor}] relatif 0..1.
    YuNet (model sama dengan face tracking clipper.py), fallback Haar."""
    H, W = frame.shape[:2]
    kecil = cv2.resize(frame, (640, max(2, int(640 * H / W))))
    if MODEL_YUNET.exists() and hasattr(cv2, "FaceDetectorYN"):
        det = cv2.FaceDetectorYN.create(str(MODEL_YUNET), "",
                                        (kecil.shape[1], kecil.shape[0]), 0.6, 0.3, 5000)
        _, wajah = det.detect(kecil)
        return [{"cx": float((f[0] + f[2] / 2) / kecil.shape[1]),
                 "cy": float((f[1] + f[3] / 2) / kecil.shape[0]),
                 "lebar": float(f[2] / kecil.shape[1]),
                 "tinggi": float(f[3] / kecil.shape[0]),
                 "skor": float(f[14])} for f in (wajah if wajah is not None else [])], "YuNet"
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    abu = cv2.cvtColor(kecil, cv2.COLOR_BGR2GRAY)
    return [{"cx": float((x + w / 2) / kecil.shape[1]), "cy": float((y + h / 2) / kecil.shape[0]),
             "lebar": float(w / kecil.shape[1]), "tinggi": float(h / kecil.shape[0]),
             "skor": 0.5} for x, y, w, h in det.detectMultiScale(abu, 1.1, 5, minSize=(40, 40))], "Haar"

def _nilai_kandidat_cover(cv2, frame):
    """Nilai frame kandidat cover: wajah terdeteksi + wajah dekat tengah
    crop + ukuran wajah pas + ketajaman. Tanpa wajah = nilai sangat rendah
    (hanya menang bila semua kandidat tidak ada wajah -> fallback)."""
    import math
    abu = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    tajam = float(cv2.Laplacian(abu, cv2.CV_64F).var())
    terang = float(abu.mean())
    if terang < 25 or terang > 235:
        tajam *= 0.2
    wajah, detektor = _deteksi_wajah_cover(cv2, frame)
    if not wajah:
        return {"nilai": math.log1p(tajam) - 100.0, "wajah": None,
                "tajam": tajam, "detektor": detektor}
    w = max(wajah, key=lambda f: f["lebar"] * f["skor"])  # pembicara = wajah terbesar
    # wajah ideal: cx di tengah, cy di sepertiga atas (bebas pita judul bawah),
    # lebar 0,25..0,55 frame (close-up terbaca, tidak kepotong)
    pusat = 1.0 - min(1.0, abs(w["cx"] - 0.5) * 2.2 + abs(w["cy"] - 0.36) * 1.6)
    ukuran = 1.0 - min(1.0, abs(w["lebar"] - 0.40) * 1.8)
    nilai = (w["skor"] * 4.0 + pusat * 3.0 + ukuran * 2.0
             + min(2.0, math.log1p(tajam) / 4.0))
    if w["cy"] + w["tinggi"] / 2 > 0.62:  # wajah masuk zona judul/subtitle
        nilai -= 2.0
    return {"nilai": nilai, "wajah": w, "tajam": tajam, "detektor": detektor}

def buat_cover(klip_path: Path, judul: str, out: Path = None, info: dict = None) -> Path:
    """Cover vertikal 9:16 JPG: frame dipilih dari posisi wajah face
    tracking (YuNet) + ketajaman, crop mengikuti wajah pembicara (bukan
    center crop diam), judul besar di bawah. Bila tidak ada wajah di
    kandidat mana pun: fallback frame paling tajam + center crop, dan
    fallback itu dicatat di `info` (masuk laporan.json)."""
    from PIL import Image, ImageDraw, ImageFont
    klip_path = Path(klip_path)
    out = out or klip_path.with_name(klip_path.stem + "-cover.jpg")
    dur = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(klip_path)],
        capture_output=True, text=True).stdout or 10)
    import cv2
    cap = cv2.VideoCapture(str(klip_path))
    kandidat = []
    for frac in [0.06 + 0.073 * i for i in range(13)]:
        cap.set(cv2.CAP_PROP_POS_MSEC, dur * frac * 1000)
        ok, frame = cap.read()
        if ok:
            kandidat.append((dur * frac, frame, _nilai_kandidat_cover(cv2, frame)))
    cap.release()
    if not kandidat:
        raise RuntimeError(f"tidak bisa membaca frame dari {klip_path}")
    detik, frame, nilai = max(kandidat, key=lambda k: k[2]["nilai"])
    wajah = nilai["wajah"]
    H, W = frame.shape[:2]
    if wajah:
        # crop 9:16 mengikuti wajah: zoom secukupnya supaya wajah terbaca,
        # wajah ditaruh di tengah horizontal + 36% dari atas crop
        lebar_crop = int(min(W, H * 9 / 16, max(W * 0.72, wajah["lebar"] * W * 2.4)))
        tinggi_crop = int(lebar_crop * 16 / 9)
        x0 = int(max(0, min(W - lebar_crop, wajah["cx"] * W - lebar_crop / 2)))
        y0 = int(max(0, min(H - tinggi_crop, wajah["cy"] * H - tinggi_crop * 0.36)))
        fallback = False
    else:
        lebar_crop = int(min(W, H * 9 / 16)); tinggi_crop = int(lebar_crop * 16 / 9)
        x0 = (W - lebar_crop) // 2; y0 = max(0, (H - tinggi_crop) // 2)
        fallback = True
    if info is not None:
        info.update({
            "detektor": nilai["detektor"], "kandidat": len(kandidat),
            "kandidat_wajah": sum(1 for _, _, n in kandidat if n["wajah"]),
            "detik_terpilih": round(float(detik), 2),
            "wajah": ({k: round(v, 3) for k, v in wajah.items()} if wajah else None),
            "crop": {"x": x0, "y": y0, "lebar": lebar_crop, "tinggi": tinggi_crop,
                     "zoom": round(W / lebar_crop, 2)},
            "fallback": fallback,
            **({"alasan_fallback": "tidak ada wajah terdeteksi di kandidat mana pun, "
                "frame paling tajam + center crop"} if fallback else {}),
        })
    print(f"  cover: frame detik {detik:.1f} detektor {nilai['detektor']} "
          f"wajah {sum(1 for _, _, n in kandidat if n['wajah'])}/{len(kandidat)} kandidat"
          + (f" cx {wajah['cx']:.2f} cy {wajah['cy']:.2f} crop x {x0} zoom {W/lebar_crop:.2f}x"
             if wajah else " FALLBACK center crop (tidak ada wajah)"))
    img = Image.fromarray(cv2.cvtColor(
        frame[y0:y0 + tinggi_crop, x0:x0 + lebar_crop], cv2.COLOR_BGR2RGB))
    img = img.resize((1080, 1920))
    # gradasi gelap di bawah supaya judul terbaca
    grad = Image.new("L", (1, 1920), 0)
    for y in range(1920):
        grad.putpixel((0, y), int(200 * max(0, (y - 1150) / 770) ** 1.5))
    hitam = Image.new("RGB", (1080, 1920), (0, 0, 0))
    img = Image.composite(hitam, img, grad.resize((1080, 1920)))
    d = ImageDraw.Draw(img)
    font_path = _font()
    ukuran = 96
    while ukuran > 40:
        font = ImageFont.truetype(font_path, ukuran) if font_path else ImageFont.load_default()
        baris = textwrap.wrap(judul.upper(), width=max(8, int(900 / (ukuran * 0.58))))
        lebar_maks = max((d.textbbox((0, 0), b, font=font)[2] for b in baris), default=0)
        if len(baris) <= 4 and lebar_maks <= 980:
            break
        ukuran -= 8
    tinggi_baris = int(ukuran * 1.18)
    y = 1920 - 180 - tinggi_baris * len(baris)
    # pita gelap di belakang judul: menutup subtitle terbakar dari frame klip
    pita = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    ImageDraw.Draw(pita).rectangle([0, y - 36, 1080, 1920], fill=(0, 0, 0, 165))
    img = Image.alpha_composite(img.convert("RGBA"), pita).convert("RGB")
    d = ImageDraw.Draw(img)
    for b in baris:
        d.text((540, y), b, font=font, fill=(255, 255, 255), anchor="ma",
               stroke_width=max(3, ukuran // 16), stroke_fill=(0, 0, 0))
        y += tinggi_baris
    img.save(out, quality=90)
    return out

def tulis_caption(klip: dict, out: Path) -> Path:
    """Caption publish siap posting: dari agent/LLM bila ada, fallback template."""
    caption = (klip.get("caption") or "").strip()
    hashtag = klip.get("hashtag") or klip.get("hashtags") or []
    if isinstance(hashtag, str):
        hashtag = hashtag.split()
    if not caption:
        caption = klip.get("judul", "Klip ini wajib ditonton sampai habis!")
        if klip.get("alasan"):
            caption += f"\n\n{klip['alasan']}"
    if not hashtag:
        kata = re.findall(r"[a-z0-9]+", klip.get("judul", "").lower())
        hashtag = ["#shorts", "#viral", "#fyp"] + [f"#{k}" for k in kata[:3] if len(k) > 3]
    hashtag = [h if h.startswith("#") else "#" + h for h in hashtag]
    Path(out).write_text(caption + "\n\n" + " ".join(hashtag) + "\n")
    return Path(out)

def _bersihkan_json(obj):
    """Ubah tipe numpy (float32 dll dari statistik face tracking) jadi tipe Python."""
    if isinstance(obj, dict):
        return {k: _bersihkan_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_bersihkan_json(v) for v in obj]
    if hasattr(obj, "item"):
        return obj.item()
    return obj

def rapikan_laporan(laporan: dict) -> dict:
    """Urutkan klip skor tertinggi dulu + ringkasan batch."""
    laporan = _bersihkan_json(laporan)
    klip = sorted(laporan.get("klip", []), key=lambda k: -k.get("skor", 0))
    for i, k in enumerate(klip, 1):
        k["peringkat"] = i
        k.setdefault("alasan", "")
        k.setdefault("skor", 0)
    laporan["klip"] = klip
    laporan["ringkasan"] = {
        "total_klip": len(klip),
        "skor_tertinggi": klip[0]["skor"] if klip else 0,
        "skor_rata_rata": round(sum(k["skor"] for k in klip) / len(klip), 1) if klip else 0,
        "urutan_upload_disarankan": [k.get("file") for k in klip],
    }
    return laporan

def cetak_ringkasan(laporan: dict):
    print("\n=== Ringkasan klip (skor tertinggi dulu) ===")
    for k in laporan.get("klip", []):
        print(f"{k['peringkat']}. [{k.get('skor', 0)}] {k.get('judul', '')} "
              f"({k['end'] - k['start']:.0f}s) — {k.get('alasan', '')}")
        print(f"   file: {k.get('file')} | cover: {k.get('cover')} | caption: {k.get('caption_file')}")
