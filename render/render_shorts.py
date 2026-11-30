#!/usr/bin/env python3
"""GitHub Actions 자동 쇼츠 렌더러.
- 일반 채널(kr/jp/rescenews): 1080x1920, 상단 320 / 미디어 1240 / 하단 360 + 풀 내레이션 TTS + 브금대통령 BGM + 출처
- 숏까뜨(sk/shortkkatte): 노션 지침서 v4 — 상단 320 / 미디어 1200 / 하단 400, 도입 TTS -> 본편(원본 육성 100%) -> 마무리 TTS (30~45초)
"""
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
FPS = 30

TTS_MODEL = "gemini-2.5-flash-preview-tts"
CHANNEL_VOICE = {
    "kr": "Puck",
    "jp": "Umbriel",
    "sk": "Umbriel",
    "shortkkatte": "Umbriel",
    "rescenews": "Puck",
}

BGM_TRACKS = {
    "lucky7": ("13-lucky7.mp3", "브금대통령 - Lucky 7", 4.0, 0.14),
    "modern_times": ("14-modern-times.mp3", "브금대통령 - Modern Times", 4.0, 0.14),
    "sunrise": ("16-sunrise.mp3", "브금대통령 - Sunrise", 8.0, 0.14),
    "ready_to_eat": ("17-ready-to-eat.mp3", "브금대통령 - Ready To Eat", 4.0, 0.14),
}


def is_sk_channel(channel: str) -> bool:
    return (channel or "").strip().lower() in ("sk", "shortkkatte")


def pick_bgm(bgm_opt: str, channel: str, script: str) -> tuple[Path, str, float, float] | None:
    opt = (bgm_opt or "auto").strip().lower()
    if opt == "none":
        return None
    if opt in BGM_TRACKS:
        fn, label, start_s, vol = BGM_TRACKS[opt]
        p = BGM_DIR / fn
        if not p.exists():
            return None
        return (p, label, start_s, 0.06 if is_sk_channel(channel) else vol)
    txt = script or ""
    if any(k in txt for k in ("눈물", "감동", "구조", "기적", "울었", "어머니", "강아지")):
        key = "sunrise"
    elif any(k in txt for k in ("음식", "라면", "도시락", "편의점", "먹", "맛")):
        key = "ready_to_eat"
    elif is_sk_channel(channel) or channel == "rescenews" or any(k in txt for k in ("논란", "충격", "반전", "폭로", "결국", "실제")):
        key = "lucky7"
    else:
        key = "modern_times"
    fn, label, start_s, vol = BGM_TRACKS[key]
    p = BGM_DIR / fn
    if not p.exists():
        return None
    return (p, label, start_s, 0.06 if is_sk_channel(channel) else vol)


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

    if is_sk_channel(channel):
        style = "Read in a calm, warm, natural Korean male YouTube Shorts narrator tone at normal speaking speed."
    elif channel == "jp":
        style = "Read in a clear, brisk, engaging Japanese YouTube Shorts narrator tone."
    else:
        style = "Read in a crisp, energetic, confident Korean YouTube Shorts narrator tone. Keep pacing tight and punchy with zero hesitation."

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


def has_audio_stream(path: Path) -> bool:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    return bool(r.stdout.strip())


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
        m = re.match(r"^drive:([A-Za-z0-9_-]{15,})$", url) or re.search(r"(?:drive\.google\.com/file/d/|id=)([A-Za-z0-9_-]{20,})", url)
        if m:
            fid = m.group(1)
            print(f"[source] downloading from Google Drive id={fid}")
            if download_from_drive_oauth(fid, dst):
                return dst
            subprocess.run(["gdown", f"https://drive.google.com/uc?id={fid}", "-O", str(dst)], check=True)
            return dst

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
                raise RuntimeError("유튜브 서버 봇 차단으로 직접 다운로드가 막혔습니다. 구글 드라이브 업로드함에 올린 뒤 선택해 주세요.")
        else:
            print(f"[source] downloading direct URL: {url}")
            urllib.request.urlretrieve(url, dst)
            if dst.exists() and dst.stat().st_size > 10000:
                return dst

    if not allow_placeholder:
        raise RuntimeError("영상 소스 링크가 없거나 내려받을 수 없습니다.")

    print("[source] generating placeholder clip (test mode)")
    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1080x1240:rate={FPS}:duration={max(duration, 6.0):.2f}",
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


def make_bottom_band(credit_lines: list[str], channel: str, bot_y: int, out_png: Path) -> None:
    im = Image.new("RGBA", (W, H - bot_y), (12, 12, 12, 255))
    lines = [ln.strip() for ln in credit_lines if ln.strip()]
    if lines:
        d = ImageDraw.Draw(im)
        f = ImageFont.truetype(find_sub_font(channel), 26)
        bh = H - bot_y
        y = (bh - 55) if len(lines) == 1 else (bh - 95)
        for ln in lines:
            d.text((W // 2, y), ln, font=f, fill=(175, 175, 175, 210), anchor="mm")
            y += 38
    im.save(out_png)


def split_sk_intro_outro(script: str) -> tuple[str, str]:
    """숏까뜨 대본에서 (자막) 본편 구간을 제외한 도입/마무리 TTS 문장만 분리한다."""
    lines = [ln.strip() for ln in (script or "").splitlines() if ln.strip()]
    sub_idxs = [i for i, ln in enumerate(lines) if ln.startswith("(자막)") or ln.startswith("[자막]")]
    if sub_idxs:
        first_sub, last_sub = sub_idxs[0], sub_idxs[-1]
        intro_lines = [ln for ln in lines[:first_sub] if not ln.startswith("(")]
        outro_lines = [ln for ln in lines[last_sub + 1:] if not ln.startswith("(")]
        intro = " ".join(intro_lines).strip()
        outro = " ".join(outro_lines).strip()
        if intro or outro:
            return intro, outro
    # (자막) 표기가 없으면 첫 문장(또는 앞 2문장) = 도입, 마지막 문장 = 마무리
    sents = [p.strip() for p in re.split(r"(?<=[.!?。！？])\s+", (script or "").strip()) if p.strip()]
    if len(sents) >= 3:
        return " ".join(sents[:2]), sents[-1]
    if len(sents) == 2:
        return sents[0], sents[1]
    return (sents[0] if sents else ""), ""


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


def make_subtitle_png(text: str, font_path: str, sub_top: int, sub_bot: int, sub_px: int, out_png: Path) -> None:
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(font_path, sub_px)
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
    cy = (sub_top + sub_bot) // 2
    box = [(W - max_w) // 2 - pad_x, cy - total_h // 2 - pad_y, (W + max_w) // 2 + pad_x, cy + total_h // 2 + pad_y]
    d.rounded_rectangle(box, radius=18, fill=(0, 0, 0, int(255 * 0.72)))
    y = cy - total_h // 2 + line_h // 2
    for ln in lines:
        d.text((W // 2, y), ln, font=f, fill=(255, 255, 255, 255), stroke_width=4, stroke_fill=(0, 0, 0, 255), anchor="mm")
        y += line_h + gap
    im.save(out_png)


def run_sk_render(job: dict, work: Path) -> tuple[Path, Path]:
    """숏까뜨 지침서 v4: 상단 320 / 중단 1200 / 하단 400, 도입 TTS -> 본편(원본 육성 100%) -> 마무리 TTS (30~45초)."""
    channel = job.get("channel", "sk")
    voice = job.get("voice") or CHANNEL_VOICE.get(channel, "Umbriel")
    script = job["script"]
    top1 = job.get("top_line1", "")
    top2 = job.get("top_line2", "")
    source_url = job.get("source_url", "")
    bgm_opt = job.get("bgm", "auto")
    allow_placeholder = str(job.get("allow_placeholder", "false")).lower() == "true"

    media_y, media_h = 320, 1200
    bot_y = 1520
    sub_top, sub_bot, sub_px = 1560, 1730, 68

    intro_txt, outro_txt = split_sk_intro_outro(script)
    intro_wav = work / "intro.wav"
    outro_wav = work / "outro.wav"
    intro_dur = 0.0
    outro_dur = 0.0

    if intro_txt:
        synthesize_tts(intro_txt, voice, channel, intro_wav)
        intro_dur = probe_duration(intro_wav)
    if outro_txt:
        synthesize_tts(outro_txt, voice, channel, outro_wav)
        outro_dur = probe_duration(outro_wav)

    src_mp4 = download_source(source_url, work, allow_placeholder, 30.0)
    src_dur = probe_duration(src_mp4)
    src_has_audio = has_audio_stream(src_mp4)

    # 전체 길이가 30~45초(최대 48초)에 맞도록 본편 길이 결정
    max_main = max(15.0, 46.0 - intro_dur - outro_dur)
    main_dur = min(src_dur, max_main)
    total_dur = intro_dur + main_dur + outro_dur
    print(f"[sk] intro={intro_dur:.2f}s main={main_dur:.2f}s(src={src_dur:.2f}s) outro={outro_dur:.2f}s total={total_dur:.2f}s audio={src_has_audio}")

    bgm_pick = pick_bgm(bgm_opt, channel, script)
    credit_lines = []
    if bgm_pick:
        print(f"[bgm] selected {bgm_pick[1]} (start={bgm_pick[2]}s, vol={bgm_pick[3]})")
        credit_lines.append(f"BGM: {bgm_pick[1]}")

    top_png = work / "top.png"
    bot_png = work / "bot.png"
    make_top_band(top1, top2, channel, top_png)
    make_bottom_band(credit_lines, channel, bot_y, bot_png)

    subs = split_subs(script, job.get("subs", ""))
    sub_font = find_sub_font(channel)
    weights = [max(1, len(s)) for s in subs]
    total_w = sum(weights)
    sub_files = []
    t = 0.0
    for idx, (txt, w) in enumerate(zip(subs, weights)):
        dt = total_dur * (w / total_w)
        sp = work / f"sub_{idx:02d}.png"
        make_subtitle_png(txt, sub_font, sub_top, sub_bot, sub_px, sp)
        sub_files.append((sp, t, t + dt))
        t += dt

    # 세그먼트 조립: [도입(원본 앞부분, 소리 작게)] -> [본편(원본 전체, 소리 100%)] -> [마무리(원본 뒷부분, 소리 작게)]
    # 원본이 짧을 수 있으므로 stream_loop로 안전하게 재생하면서 각 구간의 타임스탬프를 유지
    inputs = ["-stream_loop", "-1", "-i", str(src_mp4), "-i", str(top_png), "-i", str(bot_png)]
    next_idx = 3
    intro_idx = None
    outro_idx = None
    if intro_dur > 0:
        intro_idx = next_idx
        inputs.extend(["-i", str(intro_wav)])
        next_idx += 1
    if outro_dur > 0:
        outro_idx = next_idx
        inputs.extend(["-i", str(outro_wav)])
        next_idx += 1

    sub_start_idx = next_idx
    for sp, _, _ in sub_files:
        inputs.extend(["-i", str(sp)])
        next_idx += 1

    bgm_idx = None
    if bgm_pick:
        bgm_idx = next_idx
        inputs.extend(["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])])
        next_idx += 1

    fc = [
        f"[0:v]scale={W}:{media_h}:force_original_aspect_ratio=increase,crop={W}:{media_h},fps={FPS}[vid]",
        f"color=c=#0c0c0c:s={W}x{H}:r={FPS}:d={total_dur:.3f}[bg]",
        f"[bg][vid]overlay=0:{media_y}:shortest=1[v0]",
        f"[v0][1:v]overlay=0:0[v1]",
        f"[v1][2:v]overlay=0:{bot_y}[v2]",
    ]
    prev = "v2"
    for i, (_, st, en) in enumerate(sub_files):
        inp_idx = sub_start_idx + i
        nxt = f"vs{i}"
        fc.append(f"[{prev}][{inp_idx}:v]overlay=0:0:enable='between(t,{st:.3f},{en:.3f})'[{nxt}]")
        prev = nxt

    # 오디오 믹싱: 원본 오디오를 본편 구간(intro_dur ~ intro_dur+main_dur)에서는 1.0, TTS 구간에서는 0.12로 덕킹
    audio_parts = []
    if src_has_audio:
        if intro_dur > 0 and outro_dur > 0:
            vol_expr = f"if(lt(t,{intro_dur:.3f})+gt(t,{intro_dur + main_dur:.3f}),0.12,1.0)"
        elif intro_dur > 0:
            vol_expr = f"if(lt(t,{intro_dur:.3f}),0.12,1.0)"
        elif outro_dur > 0:
            vol_expr = f"if(gt(t,{main_dur:.3f}),0.12,1.0)"
        else:
            vol_expr = "1.0"
        fc.append(f"[0:a]aresample=48000,volume='{vol_expr}':eval=frame[srca]")
        audio_parts.append("[srca]")
    else:
        fc.append(f"anullsrc=r=48000:cl=stereo:d={total_dur:.3f}[sila]")
        audio_parts.append("[sila]")

    if intro_idx is not None:
        fc.append(f"[{intro_idx}:a]aresample=48000[inta]")
        audio_parts.append("[inta]")
    if outro_idx is not None:
        delay_ms = int((intro_dur + main_dur) * 1000)
        fc.append(f"[{outro_idx}:a]aresample=48000,adelay={delay_ms}|{delay_ms}[outa]")
        audio_parts.append("[outa]")
    if bgm_idx is not None:
        fc.append(f"[{bgm_idx}:a]aresample=48000,volume={bgm_pick[3]}[bgma]")
        audio_parts.append("[bgma]")

    fc.append(f"{''.join(audio_parts)}amix=inputs={len(audio_parts)}:duration=first:normalize=0,loudnorm=I=-14.5:TP=-1.5:LRA=11[aout]")

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"

    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", ";".join(fc),
        "-map", f"[{prev}]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-maxrate", "5.6M", "-bufsize", "11M",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ]
    subprocess.run(cmd, check=True)
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(2.0, total_dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    return out_mp4, out_thumb


def main() -> None:
    job_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("job.json")
    job = json.loads(job_path.read_text(encoding="utf-8"))

    channel = job.get("channel", "kr")
    work = OUT_DIR / "_work"
    work.mkdir(parents=True, exist_ok=True)

    if is_sk_channel(channel):
        out_mp4, out_thumb = run_sk_render(job, work)
        print(f"[done] {out_mp4} ({out_mp4.stat().st_size} bytes), {out_thumb}")
        return

    voice = job.get("voice") or CHANNEL_VOICE.get(channel, "Puck")
    script = job["script"]
    top1 = job.get("top_line1", "")
    top2 = job.get("top_line2", "")
    credit = (job.get("bottom_credit") or "").strip()
    source_url = job.get("source_url", "")
    bgm_opt = job.get("bgm", "auto")
    allow_placeholder = str(job.get("allow_placeholder", "false")).lower() == "true"

    media_y, media_h = 320, 1240
    bot_y = media_y + media_h  # 1560
    sub_top, sub_bot, sub_px = 1342, 1462, 64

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
    make_bottom_band(credit_lines, channel, bot_y, bot_png)

    subs = split_subs(script, job.get("subs", ""))
    sub_font = find_sub_font(channel)
    weights = [max(1, len(s)) for s in subs]
    total_w = sum(weights)
    sub_files = []
    t = 0.0
    for idx, (txt, w) in enumerate(zip(subs, weights)):
        dt = dur * (w / total_w)
        sp = work / f"sub_{idx:02d}.png"
        make_subtitle_png(txt, sub_font, sub_top, sub_bot, sub_px, sp)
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
        f"[0:v]scale={W}:{media_h}:force_original_aspect_ratio=increase,crop={W}:{media_h},fps={FPS}[vid]",
        f"color=c=#0c0c0c:s={W}x{H}:r={FPS}:d={dur:.3f}[bg]",
        f"[bg][vid]overlay=0:{media_y}:shortest=1[v0]",
        f"[v0][2:v]overlay=0:0[v1]",
        f"[v1][3:v]overlay=0:{bot_y}[v2]",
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
