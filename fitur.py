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

def _skor_frame(path):
    """Frame terbaik = tajam (varians Laplacian-ish) + tidak gelap/putih total."""
    try:
        import cv2
        img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return -1
        tajam = cv2.Laplacian(img, cv2.CV_64F).var()
        terang = img.mean()
        if terang < 25 or terang > 235:
            tajam *= 0.2
        return tajam
    except ImportError:
        from PIL import Image, ImageStat
        st = ImageStat.Stat(Image.open(path).convert("L"))
        return st.var[0]

def buat_cover(klip_path: Path, judul: str, out: Path = None) -> Path:
    """Cover vertikal 9:16 JPG: frame terbaik klip + judul besar di bawah."""
    from PIL import Image, ImageDraw, ImageFont
    klip_path = Path(klip_path)
    out = out or klip_path.with_name(klip_path.stem + "-cover.jpg")
    dur = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(klip_path)],
        capture_output=True, text=True).stdout or 10)
    kandidat = []
    for i, frac in enumerate((0.15, 0.35, 0.55, 0.75, 0.9)):
        tmp = klip_path.with_name(f".cover-{i}.jpg")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(dur * frac),
                        "-i", str(klip_path), "-frames:v", "1", "-q:v", "2", str(tmp)],
                       check=True)
        kandidat.append(tmp)
    terbaik = max(kandidat, key=_skor_frame)
    img = Image.open(terbaik).convert("RGB")
    for tmp in kandidat:
        tmp.unlink(missing_ok=True)
    # paksa 1080x1920 (klip sudah 9:16, ini pengaman)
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
