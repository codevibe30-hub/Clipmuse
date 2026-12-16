#!/usr/bin/env python3
"""Fitur lanjutan Clipmuse — 8 fungsi terinspirasi repo clipper lain.

Inspirasi teknik (bukan salinan kode; kredit di README):
- xixihhhh/hotclip (AGPL-3.0): multi-cam auto-switch, silence jump cut,
  sinyal chat livestream, style cloner. Karena AGPL, implementasi di sini
  ditulis sendiri dari idenya, tanpa mengambil kode hotclip.
- op7418/Youtube-clipper-skill (MIT): subtitle bilingual.
- mutonby/openshorts (MIT): hook line + judul per platform.
- artbyjazi/autoclip (MIT): word-index highlight, ekspor 3 rasio.

Bisa dipakai sebagai modul dari clipper.py, atau CLI mandiri:
  python3 fitur_lanjut.py jump-cut klip.mp4
  python3 fitur_lanjut.py rasio klip.mp4
  python3 fitur_lanjut.py resep referensi.mp4 --keluar resep.json
  python3 fitur_lanjut.py panas-chat chat.json
"""
import argparse, json, re, subprocess, sys
from pathlib import Path


def _run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd)[:200], flush=True)
    return subprocess.run(cmd, check=True, **kw)


# ---------------------------------------------------------------- 1. multi-cam
def _posisi_wajah(video, mulai, selesai, contoh=12):
    """Sampel posisi wajah (cx relatif) sepanjang klip. Return daftar cx unik."""
    import cv2
    from clipper import _detektor_wajah
    cap = cv2.VideoCapture(str(video))
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    _, deteksi = _detektor_wajah(cv2, 640)
    posisi = []
    for i in range(contoh):
        t = mulai + (selesai - mulai) * i / max(1, contoh - 1)
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        kecil = cv2.resize(frame, (640, max(2, int(640 * H / W))))
        for cx, w, _ in sorted(deteksi(kecil), key=lambda x: -x[1])[:3]:
            if all(abs(cx - p) > 0.12 for p in posisi):
                posisi.append(cx)
    cap.release()
    return sorted(posisi)


def render_dua_up(video, klip, ass, out):
    """Layout split-screen 2-up: dua pembicara ditumpuk vertikal 1080x1920.

    Crop tiap pembicara dari posisi wajah hasil sampling; bila wajah <2,
    fallback belah kiri/kanan frame. Subtitle kinetik tetap dibakar.
    """
    posisi = _posisi_wajah(video, klip["start"], klip["end"])
    if len(posisi) >= 2:
        cx1, cx2 = posisi[0], posisi[-1]
    else:
        cx1, cx2 = 0.28, 0.72
    # tiap panel 1080x960; crop sumber selebar ih*1080/960 dari cx pembicara
    def panel(cx, label):
        return (f"[0:v]crop='min(iw,ih*1.125)':ih:"
                f"'max(0,min(iw-min(iw,ih*1.125),{cx:.3f}*iw-min(iw,ih*1.125)/2))':0,"
                f"scale=1080:960[{label}]")
    fc = (f"{panel(cx1, 'atas')};{panel(cx2, 'bawah')};"
          f"[atas][bawah]vstack,subtitles='{ass}'[v]")
    _run(["ffmpeg", "-y", "-ss", str(klip["start"]), "-to", str(klip["end"]),
          "-i", str(video), "-filter_complex", fc,
          "-map", "[v]", "-map", "0:a",
          "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
          "-c:v", "libx264", "-preset", "medium", "-crf", "20",
          "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)],
         capture_output=True)
    return out, {"layout": "2-up", "cx_pembicara": [round(cx1, 3), round(cx2, 3)]}


# ------------------------------------------------------------- 2. silence jump cut
def deteksi_diam(path, ambang_db=-35, min_durasi=0.45):
    """Return [(mulai, selesai)] jeda diam via ffmpeg silencedetect."""
    r = subprocess.run(
        ["ffmpeg", "-i", str(path), "-af",
         f"silencedetect=noise={ambang_db}dB:d={min_durasi}", "-f", "null", "-"],
        capture_output=True, text=True)
    diam, mulai = [], None
    for baris in r.stderr.splitlines():
        m = re.search(r"silence_start: ([\d.]+)", baris)
        if m:
            mulai = float(m.group(1))
        m = re.search(r"silence_end: ([\d.]+)", baris)
        if m and mulai is not None:
            diam.append((mulai, float(m.group(1))))
            mulai = None
    return diam


def jump_cut(path, out=None, ambang_db=-35, min_durasi=0.45, sisakan=0.12):
    """Buang jeda diam dari klip jadi (jump cut). Return (out, statistik)."""
    path = Path(path)
    out = Path(out) if out else path.with_name(path.stem + "-jumpcut.mp4")
    durasi = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout)
    diam = deteksi_diam(path, ambang_db, min_durasi)
    # segmen yang dipertahankan = kebalikan jeda diam (sisakan napas kecil)
    simpan, kursor = [], 0.0
    for a, b in diam:
        if a - kursor > 0.15:
            simpan.append((kursor, min(durasi, a + sisakan)))
        kursor = max(kursor, b - sisakan)
    if durasi - kursor > 0.15:
        simpan.append((kursor, durasi))
    if not simpan or len(simpan) == 1 and simpan[0] == (0.0, durasi):
        return path, {"jeda_dibuang": 0, "durasi_awal": durasi, "durasi_akhir": durasi}
    bagian, label = [], []
    for i, (a, b) in enumerate(simpan):
        bagian.append(f"[0:v]trim={a:.3f}:{b:.3f},setpts=PTS-STARTPTS[v{i}];"
                      f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS[a{i}]")
        label.append(f"[v{i}][a{i}]")
    fc = ";".join(bagian) + ";" + "".join(label) + \
        f"concat=n={len(simpan)}:v=1:a=1[v][a]"
    _run(["ffmpeg", "-y", "-i", str(path), "-filter_complex", fc,
          "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "medium",
          "-crf", "20", "-c:a", "aac", "-b:a", "160k",
          "-movflags", "+faststart", str(out)], capture_output=True)
    akhir = sum(b - a for a, b in simpan)
    return out, {"jeda_dibuang": len(diam), "segmen": len(simpan),
                 "durasi_awal": round(durasi, 2), "durasi_akhir": round(akhir, 2)}


# ---------------------------------------------------------- 3. sinyal chat livestream
def panas_chat(path_chat, ember_detik=10):
    """Heatmap keramaian chat replay per ember waktu.

    Menerima: JSON array [{"time":detik,"text":...}], JSONL, atau file
    live-chat yt-dlp (.live_chat.json, tiap baris replayChatItemAction).
    Return [{"mulai":d,"selesai":d,"pesan":n,"panas":0-100}] terurut waktu.
    """
    teks = Path(path_chat).read_text(errors="ignore").strip()
    waktu = []
    try:
        data = json.loads(teks)
        if isinstance(data, list):
            waktu = [float(d.get("time", d.get("timestamp", 0))) for d in data
                     if isinstance(d, dict)]
    except json.JSONDecodeError:
        pass
    if not waktu:  # JSONL / live chat yt-dlp
        for baris in teks.splitlines():
            try:
                d = json.loads(baris)
            except json.JSONDecodeError:
                continue
            aksi = d.get("replayChatItemAction", {})
            if "videoOffsetTimeMsec" in aksi:
                waktu.append(int(aksi["videoOffsetTimeMsec"]) / 1000)
            elif isinstance(d, dict) and ("time" in d or "timestamp" in d):
                waktu.append(float(d.get("time", d.get("timestamp", 0))))
    if not waktu:
        return []
    ember = {}
    for t in waktu:
        k = int(t // ember_detik) * ember_detik
        ember[k] = ember.get(k, 0) + 1
    maks = max(ember.values())
    return [{"mulai": k, "selesai": k + ember_detik, "pesan": n,
             "panas": round(100 * n / maks)} for k, n in sorted(ember.items())]


def ringkas_panas(panas, ambang=60):
    """Teks ringkas jendela chat terpanas untuk prompt analisis momen."""
    panas = [p for p in panas if p["panas"] >= ambang]
    if not panas:
        return ""
    jendela = ", ".join(f"{p['mulai']}-{p['selesai']}s (panas {p['panas']})"
                        for p in panas[:20])
    return ("Sinyal chat livestream: penonton paling ramai di detik " + jendela +
            ". Prioritaskan momen yang tumpang tindih jendela panas itu.")


# ------------------------------------------------------------------ 4. style cloner
def buat_resep(video_ref, keluar="resep.json"):
    """Ekstrak profil gaya dari Shorts referensi jadi file resep JSON.

    Yang diukur: resolusi/fps/durasi, pacing (jumlah pergantian shot per
    menit via deteksi scene), dan parameter caption bawaan Clipmuse yang
    disesuaikan (ukuran font relatif tinggi frame). Resep diterapkan ke
    klip berikutnya lewat --resep.
    """
    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,r_frame_rate:format=duration", "-of", "json",
         str(video_ref)], capture_output=True, text=True).stdout)
    st = probe["streams"][0]
    durasi = float(probe["format"]["duration"])
    r = subprocess.run(
        ["ffmpeg", "-i", str(video_ref), "-vf",
         "select='gt(scene,0.4)',metadata=print", "-f", "null", "-"],
        capture_output=True, text=True)
    ganti_shot = r.stderr.count("lavfi.scene_score")
    resep = {
        "sumber_referensi": str(video_ref),
        "resolusi": [st["width"], st["height"]],
        "durasi_referensi": round(durasi, 1),
        "pacing_shot_per_menit": round(ganti_shot / max(durasi, 1) * 60, 1),
        "caption": {"font": "DejaVu Sans", "ukuran": 84,
                    "warna_aktif": "&H00FFFF", "kata_per_tampil": 3,
                    "margin_bawah": 420},
        "layout": "podcast-tracking",
    }
    Path(keluar).write_text(json.dumps(resep, indent=2, ensure_ascii=False))
    return resep


# --------------------------------------------------------------- 5. subtitle bilingual
def terjemahkan(segs, mulai, selesai, bahasa="Inggris"):
    """Terjemahkan segmen dalam rentang klip via endpoint LLM Clipmuse.

    Return dict {indeks_segmen_global: teks_terjemahan}. Mode agent-otak:
    agent boleh menulis file terjemahan JSON sendiri dan melewati fungsi ini.
    """
    import clipper
    target = [(i, s) for i, s in enumerate(segs)
              if s["end"] >= mulai and s["start"] <= selesai and s["text"]]
    if not target:
        return {}
    daftar = "\n".join(f"{i}: {s['text']}" for i, s in target)
    prompt = (f"Terjemahkan tiap baris berikut ke bahasa {bahasa}, natural untuk "
              "subtitle Shorts, singkat. Balas HANYA JSON object "
              '{"nomor": "terjemahan"} tanpa markdown.\n\n' + daftar)
    isi = clipper.panggil_llm(prompt) if hasattr(clipper, "panggil_llm") else None
    if isi is None:  # fallback: panggil endpoint yang sama seperti analisis()
        import urllib.request
        key = ""
        if Path(clipper.LLM_KEY_FILE).exists():
            key = Path(clipper.LLM_KEY_FILE).read_text().strip()
        req = urllib.request.Request(
            clipper.LLM_URL, method="POST",
            data=json.dumps({"model": clipper.LLM_MODEL, "messages":
                             [{"role": "user", "content": prompt}]}).encode())
        req.add_header("Content-Type", "application/json")
        if key:
            req.add_header("Authorization", "Bearer " + key)
        with urllib.request.urlopen(req, timeout=600) as r:
            isi = json.loads(r.read())["choices"][0]["message"]["content"]
    m = re.search(r"\{.*\}", isi, re.S)
    hasil = json.loads(m.group(0)) if m else {}
    return {int(k): v for k, v in hasil.items()}


def ass_bilingual(segs, mulai, selesai, path, terjemahan):
    """ASS dua bahasa: kinetik Indonesia di atas, Inggris statis di bawahnya."""
    from clipper import ass_subtitle
    ass_subtitle(segs, mulai, selesai, path)  # lapisan kinetik utama
    def ts(t):
        t = max(0, t)
        return f"{int(t//3600)}:{int(t//60)%60:02d}:{t%60:05.2f}"
    baris = Path(path).read_text().splitlines()
    # sisipkan style kedua sebelum [Events]
    style = ("Style: Bilingual,DejaVu Sans,52,&H00D8D8D8,&H0000FFFF,&H00000000,"
             "&H64000000,0,0,0,0,100,100,0,0,1,4,1,2,60,60,300,1")
    baris.insert(baris.index("[Events]"), style)
    for i, s in enumerate(segs):
        teks = terjemahan.get(i) or terjemahan.get(str(i))
        if not teks or s["end"] < mulai or s["start"] > selesai:
            continue
        baris.append(f"Dialogue: 1,{ts(s['start'] - mulai)},{ts(s['end'] - mulai)},"
                     f"Bilingual,,0,0,0,,{teks}")
    Path(path).write_text("\n".join(baris))
    return path


# ------------------------------------------------- 6. hook line + judul per platform
def judul_platform(klip):
    """Judul beda per platform dari judul dasar klip (deterministik, tanpa LLM).

    Agent/LLM boleh menimpa lewat field judul_tiktok/judul_shorts/judul_reels
    di JSON pilihan; fungsi ini mengisi yang kosong.
    """
    dasar = klip.get("judul", "Klip").strip()
    hook = klip.get("hook") or dasar
    return {
        "hook": hook,
        "judul_tiktok": klip.get("judul_tiktok") or f"{hook} 😱 #fyp #viral",
        "judul_shorts": klip.get("judul_shorts") or f"{dasar} #Shorts",
        "judul_reels": klip.get("judul_reels") or f"{dasar} ✨",
    }


# ------------------------------------------------------------ 7. word-index highlight
def indeks_kata(segs):
    """Daftar kata global berindeks untuk mode agent-otak.

    Agent memilih kata_awal/kata_akhir (nomor yang terlihat di transkrip),
    bukan menghitung timestamp sendiri. Butuh word timestamp (Whisper);
    dari subtitle bawaan, waktu kata diinterpolasi per segmen.
    """
    kata = []
    for s in segs:
        if s.get("words"):
            kata += [{"i": len(kata) + j, "w": w["w"],
                      "start": w["start"], "end": w["end"]}
                     for j, w in enumerate(s["words"])]
        else:
            potong = s["text"].split()
            dur = max(0.1, s["end"] - s["start"]) / max(1, len(potong))
            kata += [{"i": len(kata) + j, "w": w,
                      "start": round(s["start"] + j * dur, 3),
                      "end": round(s["start"] + (j + 1) * dur, 3)}
                     for j, w in enumerate(potong)]
    return kata


def selesaikan_word_index(segs, pilihan):
    """Ubah kata_awal/kata_akhir di pilihan klip jadi start/end detik."""
    kata = indeks_kata(segs)
    for k in pilihan:
        if "kata_awal" in k and "kata_akhir" in k and kata:
            a = kata[max(0, min(int(k["kata_awal"]), len(kata) - 1))]
            b = kata[max(0, min(int(k["kata_akhir"]), len(kata) - 1))]
            k["start"], k["end"] = a["start"], b["end"]
    return pilihan


# ------------------------------------------------------------------ 8. ekspor 3 rasio
RASIO = {"9x16": (1080, 1920), "1x1": (1080, 1080), "16x9": (1920, 1080)}


def ekspor_rasio(klip_file, hasil=None):
    """Ekspor klip jadi ke 9:16, 1:1, 16:9 (crop tengah + scale)."""
    klip_file = Path(klip_file)
    hasil = Path(hasil) if hasil else klip_file.parent
    hasil.mkdir(parents=True, exist_ok=True)
    keluaran = {}
    for nama, (w, h) in RASIO.items():
        out = hasil / f"{klip_file.stem}-{nama}.mp4"
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
              f"crop={w}:{h}")
        _run(["ffmpeg", "-y", "-i", str(klip_file), "-vf", vf,
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
              "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)],
             capture_output=True)
        keluaran[nama] = str(out)
    return keluaran


def main():
    ap = argparse.ArgumentParser(description="Fitur lanjutan Clipmuse")
    sub = ap.add_subparsers(dest="perintah", required=True)
    p = sub.add_parser("jump-cut"); p.add_argument("file")
    p = sub.add_parser("rasio"); p.add_argument("file")
    p = sub.add_parser("resep"); p.add_argument("file")
    p.add_argument("--keluar", default="resep.json")
    p = sub.add_parser("panas-chat"); p.add_argument("file")
    args = ap.parse_args()
    if args.perintah == "jump-cut":
        out, st = jump_cut(args.file)
        print(json.dumps({"file": str(out), **st}, ensure_ascii=False))
    elif args.perintah == "rasio":
        print(json.dumps(ekspor_rasio(args.file), ensure_ascii=False))
    elif args.perintah == "resep":
        print(json.dumps(buat_resep(args.file, args.keluar), ensure_ascii=False))
    elif args.perintah == "panas-chat":
        panas = panas_chat(args.file)
        print(json.dumps(panas, ensure_ascii=False))
        print(ringkas_panas(panas))


if __name__ == "__main__":
    main()
