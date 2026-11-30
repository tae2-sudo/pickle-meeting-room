#!/usr/bin/env python3
"""GitHub Actions 자동 쇼츠 렌더러 (1080x1920, 상단 320 / 미디어 1240 / 하단 360 + 브금대통령 BGM + 출처)."""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
FONT_DIR = ROOT / "fonts"
BGM_DIR = ROOT / "bgm"
OUT_DIR = Path(os.environ.get("OUT_DIR", "out"))
OUT_DIR.mkdir(parents=True, exist_ok=True)

W, H = 1080, 1920
TOP_H = 320
MEDIA_Y, MEDIA_H = 320, 1240
BOT_Y = MEDIA_Y + MEDIA_H  # 1560 (하단 360px)
SUB_TOP, SUB_BOT = 1342, 1462
SUB_PX = 64
FPS = 30

TTS_MODEL = "gemini-2.5-flash-preview-tts"
CHANNEL_VOICE = {
    "kr": "Puck",
    "jp": "Umbriel",
    "shortkkatte": "Puck",
    "rescenews": "Puck",
}

BGM_TRACKS = {
    "lucky7": ("13-lucky7.mp3", "브금대통령 - Lucky 7", 4.0, 0.14),
    "modern_times": ("14-modern-times.mp3", "브금대통령 - Modern Times", 4.0, 0.14),
    "sunrise": ("16-sunrise.mp3", "브금대통령 - Sunrise", 8.0, 0.14),
    "ready_to_eat": ("17-ready-to-eat.mp3", "브금대통령 - Ready To Eat", 4.0, 0.14),
}


def pick_bgm(bgm_opt: str, channel: str, script: str) -> tuple[Path, str, float, float] | None:
    opt = (bgm_opt or "auto").strip().lower()
    if opt == "none":
        return None
    if opt in BGM_TRACKS:
        fn, label, start_s, vol = BGM_TRACKS[opt]
        p = BGM_DIR / fn
        return (p, label, start_s, vol) if p.exists() else None
    # auto: 대본/채널 분위기에 맞춰 선곡
    txt = script or ""
    if any(k in txt for k in ("눈물", "감동", "구조", "기적", "울었", "어머니", "강아지")):
        key = "sunrise"
    elif any(k in txt for k in ("음식", "라면", "도시락", "편의점", "먹", "맛")):
        key = "ready_to_eat"
    elif channel in ("shortkkatte", "rescenews") or any(k in txt for k in ("논란", "충격", "반전", "폭로", "결국", "실제")):
        key = "lucky7"
    else:
        key = "modern_times"
    fn, label, start_s, vol = BGM_TRACKS[key]
    p = BGM_DIR / fn
    return (p, label, start_s, vol) if p.exists() else None


def find_sub_font(channel: str) -> str:
    if channel == "jp":
        jp = FONT_DIR / "ZenKakuGothicNew-Black.ttf"
        if jp.exists():
            return str(jp)
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf",
        str(FONT_DIR / "GmarketSansBold.otf"),
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    return str(FONT_DIR / "GmarketSansBold.otf")


def find_top_font(channel: str) -> str:
    if channel == "jp":
        jp = FONT_DIR / "ZenKakuGothicNew-Black.ttf"
        if jp.exists():
            return str(jp)
    return str(FONT_DIR / "GmarketSansBold.otf")


def pcm_to_wav(pcm: bytes, sample_rate: int = 24000) -> bytes:
    num_channels = 1
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    data_size = len(pcm)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + data_size, b"WAVE", b"fmt ", 16, 1,
        num_channels, sample_rate, byte_rate, block_align, bits_per_sample,
        b"data", data_size,
    )
    return header + pcm


def synthesize_tts(script: str, voice: str, channel: str, out_wav: Path) -> None:
    keys = [os.environ.get("GEMINI_TTS_KEY", "").strip(), os.environ.get("GEMINI_TTS_KEY_2", "").strip()]
    keys = [k for k in keys if k]
    if not keys:
        raise RuntimeError("GEMINI_TTS_KEY가 설정되지 않았습니다.")

    style = (
        "Read in a crisp, energetic, confident Korean YouTube Shorts narrator tone. "
        "Keep pacing tight and punchy with zero hesitation."
        if channel != "jp"
        else "Read in a clear, brisk, engaging Japanese YouTube Shorts narrator tone."
    )
    prompt = f"{style}\n\n{script.strip()}"

    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }).encode("utf-8")

    last_err = None
    for idx, key in enumerate(keys, 1):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{TTS_MODEL}:generateContent?key={key}"
        req = urllib.request.Request(url, data=payload, method="POST", headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parts = data["candidates"][0]["content"]["parts"]
            for part in parts:
                inline = part.get("inlineData") or {}
                b64 = inline.get("data")
                if b64:
                    raw = base64.b64decode(b64)
                    mime = inline.get("mimeType", "")
                    if "wav" in mime:
                        out_wav.write_bytes(raw)
                    else:
                        rate = 24000
                        m = re.search(r"rate=(\d+)", mime)
                        if m:
                            rate = int(m.group(1))
                        out_wav.write_bytes(pcm_to_wav(raw, rate))
                    print(f"[tts] key #{idx} succeeded ({voice}, {out_wav.stat().st_size} bytes)")
                    return
            raise RuntimeError("Gemini TTS 응답에 오디오가 없습니다.")
        except Exception as e:
            last_err = e
            print(f"[tts] key #{idx} failed: {e}", file=sys.stderr)
    raise RuntimeError(f"모든 Gemini TTS 키 실패: {last_err}")


def probe_duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(r.stdout.strip())


def download_from_drive_oauth(file_id: str, dst: Path) -> bool:
    cid = os.environ.get("GOOGLE_DRIVE_CLIENT_ID", "").strip()
    csec = os.environ.get("GOOGLE_DRIVE_CLIENT_SECRET", "").strip()
    ref = os.environ.get("GOOGLE_DRIVE_REFRESH_TOKEN", "").strip()
    if not (cid and csec and ref):
        return False
    tok_body = urllib.parse.urlencode({
        "client_id": cid, "client_secret": csec, "refresh_token": ref, "grant_type": "refresh_token",
    }).encode()
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=tok_body, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    ), timeout=20).read().decode())
    access = tok["access_token"]
    req = urllib.request.Request(
        f"https://www.googleapis.com/drive/v3/files/{file_id}?alt=media",
        headers={"Authorization": f"Bearer {access}"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp, open(dst, "wb") as f:
        shutil.copyfileobj(resp, f)
    print(f"[source] Drive OAuth download ok ({dst.stat().st_size} bytes)")
    return dst.exists() and dst.stat().st_size > 10000


def download_source(source_url: str, work_dir: Path, allow_placeholder: bool, duration: float) -> Path:
    dst = work_dir / "source.mp4"
    url = (source_url or "").strip()
    if url:
        # drive:<id> 또는 Google Drive 공유 링크
        m = re.match(r"^drive:([A-Za-z0-9_-]{15,})$", url) or re.search(r"(?:drive\.google\.com/file/d/|id=)([A-Za-z0-9_-]{20,})", url)
        if m:
            fid = m.group(1)
            print(f"[source] downloading from Google Drive id={fid}")
            if download_from_drive_oauth(fid, dst):
                return dst
            subprocess.run(["gdown", f"https://drive.google.com/uc?id={fid}", "-O", str(dst)], check=True)
            return dst

        # YouTube 링크 → yt-dlp
        if "youtube.com" in url or "youtu.be" in url:
            print(f"[source] downloading YouTube via yt-dlp: {url}")
            r = subprocess.run(
                ["yt-dlp", "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b", "--merge-output-format", "mp4", "-o", str(dst), url],
                capture_output=True, text=True,
            )
            if r.returncode == 0 and dst.exists() and dst.stat().st_size > 10000:
                return dst
            print(f"[source] yt-dlp failed: {r.stderr[-400:]}", file=sys.stderr)
            if not allow_placeholder:
                raise RuntimeError("유튜브 봇 차단으로 소스 영상을 받지 못했습니다. 드라이브 영상 고르기나 직접 MP4 주소를 사용해 주세요.")

        # 일반 직접 MP4 URL
        if url.startswith("http://") or url.startswith("https://"):
            print(f"[source] fetching direct URL: {url}")
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=90) as resp, open(dst, "wb") as f:
                shutil.copyfileobj(resp, f)
            if dst.exists() and dst.stat().st_size > 10000:
                return dst

    if not allow_placeholder:
        raise RuntimeError("유효한 소스 영상이 지정되지 않았습니다.")

    print(f"[source] generating placeholder motion clip ({duration:.2f}s)")
    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi",
        "-i", f"testsrc2=size=1080x1240:rate={FPS}:duration={duration + 0.5:.2f}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dst),
    ], check=True)
    return dst


def make_top_band(line1: str, line2: str, channel: str, out_png: Path) -> None:
    im = Image.new("RGBA", (W, TOP_H), (12, 12, 12, 255))
    font_path = find_top_font(channel)

    def render_skewed(text: str, color: tuple[int, int, int], start_px: int) -> Image.Image:
        s = start_px
        tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        while s > 34:
            f = ImageFont.truetype(font_path, s)
            b = tmp.textbbox((0, 0), text, font=f)
            if b[2] - b[0] <= 900:
                break
            s -= 3
        f = ImageFont.truetype(font_path, s)
        words = text.split(" ")
        gap_w = max(14, int(s * 0.28))
        word_boxes = [tmp.textbbox((0, 0), w, font=f) for w in words]
        word_ws = [(b[2] - b[0]) for b in word_boxes]
        total_w = sum(word_ws) + gap_w * max(0, len(words) - 1)
        max_h = max((b[3] - b[1]) for b in word_boxes) if word_boxes else s
        tw, th = total_w + 80, max_h + 60
        canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        d = ImageDraw.Draw(canvas)
        cur_x = 40
        for w, ww in zip(words, word_ws):
            d.text((cur_x + ww // 2, th // 2), w, font=f, fill=color + (255,), anchor="mm")
            cur_x += ww + gap_w
        return canvas.transform((tw + 40, th), Image.AFFINE, (1, 0.22, -20, 0, 1, 0), resample=Image.BICUBIC)

    items = []
    if line1.strip():
        items.append(render_skewed(line1.strip(), (255, 255, 255), 86))
    if line2.strip():
        items.append(render_skewed(line2.strip(), (244, 206, 9), 86))

    if len(items) == 2:
        total_h = items[0].height + items[1].height - 16
        y = max(12, (TOP_H - total_h) // 2)
        for item in items:
            im.alpha_composite(item, ((W - item.width) // 2, y))
            y += item.height - 16
    elif len(items) == 1:
        im.alpha_composite(items[0], ((W - items[0].width) // 2, (TOP_H - items[0].height) // 2))

    im.save(out_png)


def make_bottom_band(credit_lines: list[str], channel: str, out_png: Path) -> None:
    im = Image.new("RGBA", (W, H - BOT_Y), (12, 12, 12, 255))
    lines = [ln.strip() for ln in credit_lines if ln.strip()]
    if lines:
        d = ImageDraw.Draw(im)
        f = ImageFont.truetype(find_sub_font(channel), 28)
        y = 140 if len(lines) > 1 else 170
        for ln in lines:
            d.text((W // 2, y), ln, font=f, fill=(185, 185, 185, 225), anchor="mm")
            y += 42
    im.save(out_png)


def split_subs(script: str, subs_raw: str) -> list[str]:
    if subs_raw.strip():
        lines = [ln.strip() for ln in subs_raw.splitlines() if ln.strip()]
        if lines:
            return lines
    parts = [p.strip() for p in re.split(r"(?<=[.!?。！？])\s+", script.strip()) if p.strip()]
    out = []
    for p in parts:
        if len(p) <= 28:
            out.append(p)
        else:
            words = p.split()
            cur = ""
            for w in words:
                if len(cur) + len(w) + 1 <= 24:
                    cur = (cur + " " + w).strip()
                else:
                    if cur:
                        out.append(cur)
                    cur = w
            if cur:
                out.append(cur)
    return out or [script.strip()]


def make_subtitle_png(text: str, font_path: str, out_png: Path) -> None:
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(font_path, SUB_PX)
    lines = []
    if len(text) > 17 and " " in text:
        mid = len(text) // 2
        best = min((i for i, c in enumerate(text) if c == " "), key=lambda i: abs(i - mid), default=-1)
        if best > 0:
            lines = [text[:best].strip(), text[best + 1:].strip()]
    if not lines:
        lines = [text]

    line_boxes = [d.textbbox((0, 0), ln, font=f) for ln in lines]
    max_w = max(b[2] - b[0] for b in line_boxes)
    line_h = max(b[3] - b[1] for b in line_boxes)
    gap = 14
    total_h = line_h * len(lines) + gap * (len(lines) - 1)
    pad_x, pad_y = 32, 20
    cy = (SUB_TOP + SUB_BOT) // 2
    box = [(W - max_w) // 2 - pad_x, cy - total_h // 2 - pad_y, (W + max_w) // 2 + pad_x, cy + total_h // 2 + pad_y]
    d.rounded_rectangle(box, radius=18, fill=(0, 0, 0, int(255 * 0.72)))
    y = cy - total_h // 2 + line_h // 2
    for ln in lines:
        d.text((W // 2, y), ln, font=f, fill=(255, 255, 255, 255), stroke_width=4, stroke_fill=(0, 0, 0, 255), anchor="mm")
        y += line_h + gap
    im.save(out_png)


def main() -> None:
    job_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("job.json")
    job = json.loads(job_path.read_text(encoding="utf-8"))

    channel = job.get("channel", "kr")
    voice = job.get("voice") or CHANNEL_VOICE.get(channel, "Puck")
    script = job["script"]
    top1 = job.get("top_line1", "")
    top2 = job.get("top_line2", "")
    credit = (job.get("bottom_credit") or "").strip()
    source_url = job.get("source_url", "")
    bgm_opt = job.get("bgm", "auto")
    allow_placeholder = str(job.get("allow_placeholder", "false")).lower() == "true"

    work = OUT_DIR / "_work"
    work.mkdir(parents=True, exist_ok=True)

    tts_wav = work / "tts.wav"
    synthesize_tts(script, voice, channel, tts_wav)
    dur = probe_duration(tts_wav)
    print(f"[audio] duration={dur:.2f}s")

    src_mp4 = download_source(source_url, work, allow_placeholder, dur)
    bgm_pick = pick_bgm(bgm_opt, channel, script)

    credit_lines = []
    if credit:
        credit_lines.append(credit if credit.startswith("출처") or credit.startswith("원본") else f"출처: {credit}")
    if bgm_pick:
        print(f"[bgm] selected {bgm_pick[1]} (start={bgm_pick[2]}s, vol={bgm_pick[3]})")
        credit_lines.append(f"BGM: {bgm_pick[1]}")

    top_png = work / "top.png"
    bot_png = work / "bot.png"
    make_top_band(top1, top2, channel, top_png)
    make_bottom_band(credit_lines, channel, bot_png)

    subs = split_subs(script, job.get("subs", ""))
    sub_font = find_sub_font(channel)
    weights = [max(1, len(s)) for s in subs]
    total_w = sum(weights)
    sub_files = []
    t = 0.0
    for idx, (txt, w) in enumerate(zip(subs, weights)):
        dt = dur * (w / total_w)
        sp = work / f"sub_{idx:02d}.png"
        make_subtitle_png(txt, sub_font, sp)
        sub_files.append((sp, t, t + dt))
        t += dt

    inputs = ["-stream_loop", "-1", "-i", str(src_mp4), "-i", str(tts_wav), "-i", str(top_png), "-i", str(bot_png)]
    for sp, _, _ in sub_files:
        inputs.extend(["-i", str(sp)])
    bgm_idx = None
    if bgm_pick:
        bgm_idx = 4 + len(sub_files)
        inputs.extend(["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])])

    fc = [
        f"[0:v]scale={W}:{MEDIA_H}:force_original_aspect_ratio=increase,crop={W}:{MEDIA_H},fps={FPS}[vid]",
        f"color=c=#0c0c0c:s={W}x{H}:r={FPS}:d={dur:.3f}[bg]",
        f"[bg][vid]overlay=0:{MEDIA_Y}:shortest=1[v0]",
        f"[v0][2:v]overlay=0:0[v1]",
        f"[v1][3:v]overlay=0:{BOT_Y}[v2]",
    ]
    prev = "v2"
    for i, (_, st, en) in enumerate(sub_files):
        inp_idx = 4 + i
        nxt = f"vs{i}"
        fc.append(f"[{prev}][{inp_idx}:v]overlay=0:0:enable='between(t,{st:.3f},{en:.3f})'[{nxt}]")
        prev = nxt

    if bgm_idx is not None:
        fc.append(f"[{bgm_idx}:a]volume={bgm_pick[3]}[bgm]")
        fc.append(f"[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2,loudnorm=I=-14.5:TP=-1.5:LRA=11[aout]")
        audio_map = "[aout]"
    else:
        fc.append(f"[1:a]loudnorm=I=-14.5:TP=-1.5:LRA=11[aout]")
        audio_map = "[aout]"

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"

    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", ";".join(fc),
        "-map", f"[{prev}]", "-map", audio_map,
        "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-maxrate", "5.6M", "-bufsize", "11M",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", f"{dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ]
    subprocess.run(cmd, check=True)
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(1.5, dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    print(f"[done] {out_mp4} ({out_mp4.stat().st_size} bytes), {out_thumb}")


if __name__ == "__main__":
    main()
