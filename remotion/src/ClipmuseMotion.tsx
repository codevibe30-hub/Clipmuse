import React from "react";
import {
  AbsoluteFill,
  OffthreadVideo,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import type {Caption} from "@remotion/captions";

/**
 * ClipmuseMotion — semua motion Remotion Clipmuse dalam satu komposisi.
 * Agent (otaknya) memilih motion per klip lewat props; yang tidak dipilih
 * tidak dirender. Jangan tumpuk semua motion di semua klip.
 */
export type MotionEvent = {atMs: number; durasiMs?: number};
export type ClipmuseProps = {
  /** nama file di remotion/public/ atau URL http(s) */
  videoSrc: string;
  hook: string;
  /** caption per kata, tipe Caption @remotion/captions */
  captions: Caption[];
  motions: {
    captionKinetik: boolean;
    hookBanner: boolean;
    progressBar: boolean;
    punchIns: (MotionEvent & {scale?: number})[];
    shakes: MotionEvent[];
    emojiPops: (MotionEvent & {emoji: string})[];
    splitScreen: {enabled: boolean; kiriSrc?: string; kananSrc?: string};
    endCard: {enabled: boolean; teks: string; atMs?: number};
  };
  resep?: {
    warnaAktif?: string;
    warnaTeks?: string;
    ukuranCaption?: number;
    posisiCaptionPersen?: number;
  };
};

export const defaultProps: ClipmuseProps = {
  videoSrc: "klip.mp4",
  hook: "",
  captions: [],
  motions: {
    captionKinetik: true,
    hookBanner: true,
    progressBar: true,
    punchIns: [],
    shakes: [],
    emojiPops: [],
    splitScreen: {enabled: false},
    endCard: {enabled: false, teks: "Follow buat klip berikutnya!"},
  },
};

const src = (s: string) => (s.startsWith("http") ? s : staticFile(s));

/** Kelompokkan kata jadi frasa 1-3 kata untuk caption kinetik. */
function frasa(captions: Caption[]): Caption[][] {
  const out: Caption[][] = [];
  let cur: Caption[] = [];
  for (const c of captions) {
    cur.push(c);
    const akhirKalimat = /[.!?,]$/.test(c.text.trim());
    if (cur.length >= 3 || akhirKalimat) {
      out.push(cur);
      cur = [];
    }
  }
  if (cur.length) out.push(cur);
  return out;
}

export const ClipmuseMotion: React.FC<ClipmuseProps> = (props) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames, width, height} = useVideoConfig();
  const ms = (frame / fps) * 1000;
  const m = props.motions;
  const warnaAktif = props.resep?.warnaAktif ?? "#FFD21F";
  const warnaTeks = props.resep?.warnaTeks ?? "#FFFFFF";
  const ukuran = props.resep?.ukuranCaption ?? 64;
  const posisi = props.resep?.posisiCaptionPersen ?? 71.5;

  // Zoom punch-in: scale naik cepat di atMs, tahan, turun halus.
  let scale = 1;
  for (const p of m.punchIns) {
    const t = ms - p.atMs;
    const dur = p.durasiMs ?? 900;
    if (t >= 0 && t <= dur) {
      const target = p.scale ?? 1.18;
      scale = Math.max(
        scale,
        interpolate(t, [0, 120, dur - 250, dur], [1, target, target, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        }),
      );
    }
  }
  // Shake + flash pas momen kaget/teriakan.
  let shakeX = 0;
  let shakeY = 0;
  let flash = 0;
  for (const s of m.shakes) {
    const t = ms - s.atMs;
    const dur = s.durasiMs ?? 450;
    if (t >= 0 && t <= dur) {
      const kuat = 1 - t / dur;
      shakeX = Math.sin(t / 18) * 14 * kuat;
      shakeY = Math.cos(t / 15) * 10 * kuat;
      flash = Math.max(flash, interpolate(t, [0, 60, dur], [0.55, 0.25, 0]));
    }
  }

  const frasaAktif = frasa(props.captions).find(
    (f) => ms >= f[0].startMs - 40 && ms <= f[f.length - 1].endMs + 120,
  );
  const endCardAt = m.endCard.atMs ?? (durationInFrames / fps) * 1000 - 1800;
  const endTampil = m.endCard.enabled && ms >= endCardAt;
  const endSpring = spring({
    frame: frame - Math.round((endCardAt / 1000) * fps),
    fps,
    config: {damping: 14, stiffness: 160},
  });

  return (
    <AbsoluteFill style={{backgroundColor: "#000", overflow: "hidden"}}>
      {m.splitScreen.enabled ? (
        <>
          <div style={{position: "absolute", top: 0, left: 0, width, height: height / 2, overflow: "hidden"}}>
            <OffthreadVideo src={src(m.splitScreen.kiriSrc ?? props.videoSrc)} style={{width, height: height / 2, objectFit: "cover"}} />
          </div>
          <div style={{position: "absolute", top: height / 2, left: 0, width, height: height / 2, overflow: "hidden"}}>
            <OffthreadVideo src={src(m.splitScreen.kananSrc ?? props.videoSrc)} style={{width, height: height / 2, objectFit: "cover"}} />
          </div>
        </>
      ) : (
        <AbsoluteFill style={{transform: `scale(${scale}) translate(${shakeX}px, ${shakeY}px)`}}>
          <OffthreadVideo src={src(props.videoSrc)} style={{width, height, objectFit: "cover"}} />
        </AbsoluteFill>
      )}
      {flash > 0 && <AbsoluteFill style={{backgroundColor: "#fff", opacity: flash}} />}

      {m.hookBanner && props.hook && ms < 3500 && (
        <div
          style={{
            position: "absolute", top: height * 0.09, left: width * 0.06, right: width * 0.16,
            backgroundColor: "rgba(0,0,0,0.72)", borderRadius: 18, padding: "18px 24px",
            color: "#fff", fontFamily: "Arial Black, Arial, sans-serif", fontWeight: 900,
            fontSize: 44, lineHeight: 1.15, textTransform: "uppercase",
            transform: `translateY(${interpolate(ms, [0, 250], [-30, 0], {extrapolateRight: "clamp"})}px)`,
            opacity: interpolate(ms, [0, 200, 3200, 3500], [0, 1, 1, 0]),
          }}
        >
          {props.hook}
        </div>
      )}

      {m.captionKinetik && frasaAktif && (
        <div
          style={{
            position: "absolute", top: `${posisi}%`, left: width * 0.08, right: width * 0.2,
            transform: "translateY(-50%)", textAlign: "center",
            fontFamily: "Arial Black, Arial, sans-serif", fontWeight: 900,
            fontSize: ukuran, lineHeight: 1.12, textTransform: "uppercase",
          }}
        >
          {frasaAktif.map((c, i) => {
            const aktif = ms >= c.startMs && ms <= c.endMs;
            const pop = aktif
              ? interpolate(ms - c.startMs, [0, 90, 180], [0.85, 1.12, 1], {extrapolateRight: "clamp"})
              : 1;
            return (
              <span
                key={i}
                style={{
                  display: "inline-block", margin: "0 8px",
                  color: aktif ? warnaAktif : warnaTeks,
                  transform: `scale(${pop}) translateY(${aktif ? -4 : 0}px)`,
                  textShadow: "4px 4px 0 #000, -2px -2px 0 #000, 2px -2px 0 #000, -2px 2px 0 #000",
                }}
              >
                {c.text.trim()}
              </span>
            );
          })}
        </div>
      )}

      {m.emojiPops.map((e, i) => {
        const t = ms - e.atMs;
        const dur = e.durasiMs ?? 1100;
        if (t < 0 || t > dur) return null;
        const s = spring({frame: Math.round((t / 1000) * fps), fps, config: {damping: 10, stiffness: 220}});
        return (
          <div key={i} style={{
            position: "absolute", top: height * 0.3, right: width * 0.1, fontSize: 130,
            transform: `scale(${s}) rotate(${interpolate(t, [0, dur], [-12, 8])}deg)`,
            opacity: interpolate(t, [dur - 250, dur], [1, 0], {extrapolateLeft: "clamp"}),
          }}>
            {e.emoji}
          </div>
        );
      })}

      {endTampil && (
        <AbsoluteFill style={{backgroundColor: "rgba(0,0,0,0.55)", justifyContent: "center", alignItems: "center"}}>
          <div style={{
            transform: `scale(${endSpring})`, color: "#fff", textAlign: "center",
            fontFamily: "Arial Black, Arial, sans-serif", fontWeight: 900, fontSize: 58,
            lineHeight: 1.2, padding: "0 70px", textShadow: "4px 4px 0 #000",
          }}>
            {m.endCard.teks}
          </div>
        </AbsoluteFill>
      )}

      {m.progressBar && (
        <div style={{position: "absolute", bottom: 0, left: 0, height: 10, width: `${(frame / durationInFrames) * 100}%`, backgroundColor: warnaAktif}} />
      )}
    </AbsoluteFill>
  );
};
