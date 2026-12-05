#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""롱폼(16:9) 렌더 엔진 v1.0.0 — 태블릿 8788 워커용.

쇼츠 렌더(`render_shorts.py`)는 건드리지 않고, 16:9 롱폼만 따로 그린다.
  · 1920×1080 / 1280×720 가로 캔버스 (검은 띠 없음)
  · 장면별 배경 이미지 + Ken Burns(줌·팬)
  · 투명 워잭 캐릭터 레이어: 음량(RMS) 립싱크 · 눈 깜빡임 · 바운스/기울기
  · TTS(Cloud Chirp3-HD 또는 Gemini TTS) + 하단 자막 + BGM(일정 볼륨 믹싱)

사용 (워커가 부른다):
    OUT_DIR=<작업>/out python3 render_longform.py job.json

job.json 주요 필드
    resolution  "1080p"(기본) | "720p"        fps 30
    scenes[]    {text, image, seconds, expression, kenburns}
                image: https://… | data:image/png;base64,… | pollinations:<프롬프트> | 로컬경로
                `ai:<장소 프롬프트>` 는 한국 웹툰 배경 스타일(WEBTOON_STYLE)이 자동으로 붙는다
    character   {frames:{base,smile,surprise,sad,mouth_half,mouth_open,eyes_closed}, side, scale}
                frames 값이 없으면 builtin(assets/wojak/*.png) 사용
    tts         true 면 scenes[].text 로 음성 합성, audio[] 가 있으면 그 파일 사용
    voice       "ko-KR-Chirp3-HD-Algenib"(기본) — 실패 시 Gemini Algenib 으로 자동 대체
    speed       1.10(기본) — Cloud TTS speakingRate, Gemini 대체 시 atempo(피치 유지)
    tts_style   Gemini TTS 감정 지시문(기본: 슬픔·허탈·쓰라린 중저음 독백)
    tts_engine  "gemini" 면 Cloud TTS 를 건너뛰고 Gemini TTS 로만 합성한다(감정 지시문 반영)
    bgm         {track:"the_last_message"(기본)|"none", volume:0.11, duck:false}
                duck=false(기본) 면 BGM 을 일정 볼륨으로 amix 한다 — 장면 전환 덕킹 펌핑('띠익') 없음
    subtitle    true, font:"Pretendard-Bold.otf"

출력: <OUT_DIR>/longform_final.mp4, <OUT_DIR>/thumb.png
"""
from __future__ import annotations

import array
import base64
import json
import math
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

try:  # 쇼츠 엔진의 Cloud TTS·BGM 목록을 그대로 쓴다(중복 구현 금지)
    from render_shorts import (  # type: ignore
        BGM_DIR, BGM_TRACKS, FONT_DIR, probe_duration, synthesize_tts,
    )
except Exception as e:  # noqa: BLE001 — 단독 실행(테스트)에서도 죽지 않게
    print(f"[warn] render_shorts import 실패: {e}", flush=True)
    FONT_DIR = HERE / "fonts"
    BGM_DIR = HERE / "bgm"
    BGM_TRACKS = {}

    def probe_duration(p) -> float:  # type: ignore
        return 0.0

    def synthesize_tts(*a, **k) -> None:  # type: ignore
        raise RuntimeError("TTS 엔진을 불러오지 못했습니다")

UA = "Mozilla/5.0 (Linux; Android 13; tablet-render)"

# ── 기본값 (2026-12-04 사용자 확정) ───────────────────────────
#   내레이션: Algenib · 슬픔이 묻어나는 중저음 · 1.1배속(피치 유지)
DEFAULT_VOICE = "ko-KR-Chirp3-HD-Algenib"
DEFAULT_SPEED = 1.10
DEFAULT_TTS_STYLE = (
    "30대 후반 한국인 남성이 인생의 큰 실패를 겪고 난 뒤, 깊은 중저음 목소리에 "
    "참았던 슬픔과 허탈함, 씁쓸함이 짙게 묻어나는 톤으로 담담하게 독백하듯 말하세요"
)
# BGM 기본은 어두운 썰 톤 — 신나는/코믹/트렌디 곡은 절대 기본으로 쓰지 않는다.
DEFAULT_BGM = "the_last_message"
# 장면 끝에 붙는 여유(초) — 내레이션 wav 장면 사이 침묵도 같은 값으로 맞춰야
# 영상 장면 경계와 목소리·자막이 끝까지 어긋나지 않는다(2026-12-04).
SCENE_TAIL = 0.45
# 장면 WAV 앞/뒤 페이드(초) — 경계 클릭('띡') 제거. 시작은 0에서, 끝은 0으로.
# 12ms 선형 램프는 모서리가 각져 TTS 어택과 만나면 '띡'이 남아 45ms 코사인 램프로 늘렸다(2026-12-04 v6).
FADE_IN_S = 0.045
FADE_OUT_S = 0.030
# 장면이 바뀐 직후 목소리가 열리기 전 무음 여유(초) — 전환 지점 파형을 완전히 평평하게 둔다.
SCENE_LEAD = 0.04
# 배경 AI 프롬프트에 항상 붙는 한국 웹툰 배경 일러스트 스타일
WEBTOON_STYLE = (
    "Korean webtoon background illustration, clean crisp line art, cel shaded, "
    "detailed anime/webtoon interior or street scene, atmospheric lighting, "
    "16:9 wide angle, empty and uncluttered, no characters, no people, "
    "all signboards and posters are blank empty rectangles, product packaging is plain and unlabeled, "
    "absolutely no text, no letters, no hangul, no chinese characters, no watermark"
)


def webtoon_prompt(prompt: str) -> str:
    """장면 장소 프롬프트에 웹툰 배경 스타일을 붙인다(이미 웹툰 문구가 있으면 중복 안 함)."""
    p = (prompt or "").strip().rstrip(",")
    if not p:
        return WEBTOON_STYLE
    if "webtoon" in p.lower():
        return p
    return f"{p}, {WEBTOON_STYLE}"


BUILTIN_DIRS = [HERE.parent / "assets" / "wojak", HERE / "assets" / "wojak"]
FRAME_KEYS = ("base", "smile", "surprise", "sad", "mouth_half", "mouth_open", "eyes_closed")


# ──────────────────────────── 유틸 ────────────────────────────
def log(msg: str) -> None:
    print(msg, flush=True)


def fetch(url: str, dst: Path, timeout: int = 60) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
        if len(data) < 200:
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        return True
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 받기 실패 {url[:90]} — {type(e).__name__}: {e}")
        return False


def pollinations_url(prompt: str, w: int, h: int, seed: int = 0) -> str:
    """무료·키없음 이미지 생성(Pollinations) — 워터마크가 붙어 폴백으로만 쓴다."""
    q = urllib.parse.quote(prompt.strip()[:600])
    return (f"https://image.pollinations.ai/prompt/{q}"
            f"?width={w}&height={h}&nologo=true&seed={seed}")


def cf_image(prompt: str, dst: Path, timeout: int = 180) -> bool:
    """Cloudflare Workers AI(flux-1-schnell) — 백수탈 잉크 화풍 배경 생성. 키는 태블릿 env 에만 있다.

    무료 한도(하루 10,000 neurons)를 다 쓰면 4006/429 가 오고 다음 날 00:00 UTC 에 풀린다.
    한도 소진이면 재시도하지 않고 바로 실패로 돌려 준다(장면마다 180초씩 기다리지 않게).
    """
    acc = (os.environ.get("CF_ACCOUNT_ID") or "").strip()
    tok = (os.environ.get("CF_API_TOKEN") or "").strip()
    if not acc or not tok:
        return False
    url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    body = json.dumps({"prompt": prompt.strip()[:1800], "steps": 4}).encode()
    try:
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Authorization": f"Bearer {tok}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        b64 = (d.get("result") or {}).get("image") or ""
        if not b64:
            log(f"[warn] CF 이미지 응답에 image 없음: {str(d.get('errors'))[:160]}")
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(base64.b64decode(b64))
        return dst.stat().st_size > 5000
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "ignore")[:400]
        except Exception:
            pass
        if "daily free allocation" in body or "4006" in body:
            log("[image] ⚠ Cloudflare Workers AI 무료 한도(하루 10,000 neurons) 소진 — "
                "내일 09:00(KST) 리셋. 이 장면은 업로드 배경/그라디언트로 대체합니다.")
        else:
            log(f"[warn] CF 이미지 실패: HTTP {e.code} {body[:160]}")
        return False
    except Exception as e:  # noqa: BLE001
        log(f"[warn] CF 이미지 실패: {type(e).__name__}: {e}")
        return False


def resolve_image(spec: str, work: Path, idx: int, w: int, h: int) -> Optional[Path]:
    spec = (spec or "").strip()
    if not spec:
        return None
    if spec.startswith("data:image/"):
        try:
            head, b64 = spec.split(",", 1)
            raw = base64.b64decode(b64)
            ext = "png" if "png" in head else "jpg"
            out = work / f"scene_{idx:02d}.{ext}"
            out.write_bytes(raw)
            return out
        except Exception as e:  # noqa: BLE001
            log(f"[warn] data URL 해석 실패: {e}")
            return None
    if spec.startswith(("ai:", "pollinations:")):
        prompt = webtoon_prompt(spec.split(":", 1)[1])
        out = work / f"scene_{idx:02d}_ai.png"
        if out.exists() and out.stat().st_size > 5000:
            return out
        if cf_image(prompt, out):
            log(f"[image] scene {idx+1} Cloudflare flux")
            return out
        log(f"[image] scene {idx+1} AI 배경 실패 → 어두운 그라디언트로 대체(프롬프트·업로드 배경은 그대로 보존)")
        return None
    if spec.startswith(("http://", "https://")):
        name = re.sub(r"[^A-Za-z0-9._-]", "_", urllib.parse.urlparse(spec).path.split("/")[-1]) or f"img{idx}"
        out = work / f"s{idx:02d}_{name[:60]}"
        if out.exists() and out.stat().st_size > 500:
            return out
        return out if fetch(spec, out) else None
    p = Path(spec).expanduser()
    return p if p.exists() else None


def builtin_frame(name: str) -> Optional[Path]:
    for d in BUILTIN_DIRS:
        p = d / f"{name}.png"
        if p.exists():
            return p
    return None


def fit_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    iw, ih = img.size
    scale = max(w / iw, h / ih)
    return img.resize((max(1, int(iw * scale + 0.5)), max(1, int(ih * scale + 0.5))), Image.Resampling.BILINEAR)


def kenburns(src: Image.Image, t: float, dur: float, mode: str, w: int, h: int) -> Image.Image:
    """cover-fit 후 1.0~1.08 배율로 천천히 줌/팬. 매 프레임 크롭→리사이즈."""
    iw, ih = src.size
    p = 0.0 if dur <= 0 else min(1.0, max(0.0, t / dur))
    ease = p * p * (3 - 2 * p)  # smoothstep — 시작/끝이 부드럽다
    base = fit_cover(src, w, h) if max(w / iw, h / ih) > 0.999 else src
    bw, bh = base.size

    zmax = 1.085
    if mode == "out":
        z = zmax - (zmax - 1.0) * ease
    elif mode == "left" or mode == "right":
        z = 1.05
    else:
        z = 1.0 + (zmax - 1.0) * ease
    cw, ch = bw / z, bh / z

    # 팬: 가로로 남는 여백을 이동
    span_x, span_y = bw - cw, bh - ch
    if mode == "left":
        cx = span_x * (1.0 - ease)
    elif mode == "right":
        cx = span_x * ease
    else:
        cx = span_x / 2
    cy = span_y / 2
    frame = base.crop((cx, cy, cx + cw, cy + ch))
    if frame.size != (w, h):
        frame = frame.resize((w, h), Image.Resampling.BILINEAR)
    return frame


def rms_curve(wav_path: Path, fps: int) -> List[float]:
    """16bit PCM WAV → 프레임별 0..1 음량(말소리 게이트 포함)."""
    try:
        with wave.open(str(wav_path), "rb") as wf:
            nch, width, rate, n = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
            raw = wf.readframes(n)
    except Exception as e:  # noqa: BLE001
        log(f"[warn] RMS 실패 {wav_path.name}: {e}")
        return []
    if width != 2:
        return []
    samples = array.array("h")
    samples.frombytes(raw[: (len(raw) // 2) * 2])
    if nch > 1:
        samples = array.array("h", samples[::nch])
    per = max(1, int(rate / fps))
    out: List[float] = []
    peak = 1.0
    for i in range(0, len(samples) - per, per):
        block = samples[i:i + per]
        s = 0
        for v in block:
            s += v * v
        rms = math.sqrt(s / len(block)) / 32768.0
        out.append(rms)
    if out:
        peak = max(peak, max(out))
        out = [min(1.0, (v / peak) ** 0.75) for v in out]
    return out


def mouth_state(rms: float, prev: str, hold: int) -> Tuple[str, int]:
    if hold > 0:
        return prev, hold - 1
    if rms > 0.42:
        return "open", 2
    if rms > 0.16:
        return "half", 2
    return "closed", 0


def blink_times(dur: float, rng: random.Random) -> List[Tuple[float, float]]:
    out, t = [], rng.uniform(1.2, 2.8)
    while t < dur:
        out.append((t, t + 0.12))
        if rng.random() < 0.22 and t + 0.34 < dur:
            out.append((t + 0.20, t + 0.32))
            t += 0.36
        t += rng.uniform(2.6, 5.2)
    return out


def split_lines(text: str, font: ImageFont.FreeTypeFont, max_w: int, max_lines: int = 2) -> List[str]:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    words, lines, cur = text.split(" "), [], ""
    for word in words:
        test = (cur + " " + word).strip()
        if font.getlength(test) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:  # 넘치면 글자 단위로 다시 나눈다
        lines, cur = [], ""
        for ch in text:
            if font.getlength(cur + ch) <= max_w:
                cur += ch
            else:
                lines.append(cur)
                cur = ch
        if cur:
            lines.append(cur)
    return lines[:max_lines] if len(lines) <= max_lines else lines


UNIT_WORDS = ("원", "만", "억", "천", "년", "월", "일", "개", "명", "시", "분", "초", "번", "%", "개월", "시간")
_UNIT_RE = re.compile(r"^(원|만|억|천|년|월|일|개|명|시|분|초|번|개월|시간)(만|도|씩|째|짜리)?$|^%$")


def _balanced_cut(p: str, max_chars: int) -> int:
    """긴 한 줄을 띄어쓰기에서 자른다 — 두 줄이면 가운데, 아니면 32자 근처.

    "2,200만 | 원만" 처럼 숫자와 단위 사이가 갈라지지 않게 그런 띄어쓰기는 피한다.
    (2026-12-04: 예전엔 32자에서 그대로 잘라 "않았다." 같은 꼬리 조각이 남았다)
    """
    target = len(p) // 2 if len(p) <= max_chars * 2 else max_chars
    cands = [i for i, ch in enumerate(p) if ch == " " and 6 <= i <= max_chars]
    if not cands:
        return max_chars
    good = []
    for i in cands:
        nxt = p[i + 1:].split(" ", 1)[0]
        if _UNIT_RE.match(nxt):
            continue
        good.append(i)
    pool = good or cands
    return min(pool, key=lambda i: abs(i - target))


def sub_chunks(text: str, max_chars: int = 32) -> List[str]:
    """장면 대사를 자막 조각으로 — 문장/쉼표 우선, 너무 길면 띄어쓰기에서 균등하게."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    parts = re.split(r"(?<=[.!?。？！])\s+|(?<=,)\s+", text)
    out: List[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        while len(p) > max_chars:
            cut = _balanced_cut(p, max_chars)
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            out.append(p)
    return out or [text]


# 자막 안 숫자 강조색 — 밝은 노란색 (2026-12-05 사용자 지시)
SUB_NUM_COLOR = (255, 224, 51, 255)
_SUB_UNIT_CHARS = ("억", "만", "천", "원", "년", "개월", "월", "일", "시간", "분", "초", "마리",
                   "평", "미터", "킬로그램", "퍼센트", "대", "곳", "개", "명", "페이지", "조",
                   "째", "짜리", "%")
# 숫자 + 바로 붙은 쉼표·소수점·물결·단위까지 한 토큰으로
_SUB_NUM_RE = re.compile(
    r"\d[\d,.]*(?:\s*~\s*\d[\d,.]*)?"
    r"(?:" + "|".join(sorted(_SUB_UNIT_CHARS, key=len, reverse=True)) + r")*"
)
# '8,200만 원' 처럼 억/만/천 뒤에 띄어 쓴 단위도 같은 토큰으로 묶는다
_SUB_UNIT_WORD_RE = re.compile(
    r"^\s(원|명|마리|개|곳|평|미터|킬로그램|퍼센트|시간|분|초|년|개월|가지)"
    r"(짜리|어치|까지|부터|이나|정도|만큼)?")


def sub_segments(line: str) -> List[Tuple[str, bool]]:
    """자막 한 줄 → (글자, 숫자인가) 조각 목록. 숫자·금액·수치 단위만 True."""
    out: List[Tuple[str, bool]] = []
    pos = 0
    for m in _SUB_NUM_RE.finditer(line):
        if m.start() > pos:
            out.append((line[pos:m.start()], False))
        tok, end = m.group(0), m.end()
        if tok[-1] in "억만천":                      # 8,200만 + " 원"
            mw = _SUB_UNIT_WORD_RE.match(line[end:])
            if mw:
                tok = tok + line[end:end + mw.end()]
                end += mw.end()
        out.append((tok, True))
        pos = end
    if pos < len(line):
        out.append((line[pos:], False))
    return [(t, n) for t, n in out if t]


def draw_subtitle(canvas: Image.Image, text: str, font_path: Path, w: int, h: int,
                  speaker: str = "", speaker_color=None, sub_scale: float = 1.0,
                  hl_numbers: bool = False) -> Image.Image:
    if not text.strip():
        return canvas
    fs = max(10, int(h * 0.046 * (sub_scale or 1.0)))
    label_rgb = tuple(speaker_color) if speaker_color else (58, 96, 170)
    try:
        font = ImageFont.truetype(str(font_path), fs)
        sfont = ImageFont.truetype(str(font_path), int(fs * 0.62))
    except Exception:
        font = sfont = ImageFont.load_default()
    max_w = int(w * 0.80)
    lines = split_lines(text, font, max_w)
    if not lines:
        return canvas
    lh = int(fs * 1.28)
    pad_x, pad_y = int(fs * 0.85), int(fs * 0.48)
    label_w = 0
    if speaker:
        label_w = int(sfont.getlength(speaker) + fs * 0.8)
    box_w = max(int(max(font.getlength(l) for l in lines)) + pad_x * 2 + label_w, int(w * 0.22))
    box_h = lh * len(lines) + pad_y * 2
    x0 = (w - box_w) // 2
    y0 = h - box_h - int(h * 0.055)

    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=int(fs * 0.34),
                        fill=(12, 12, 14, 214))
    tx = x0 + pad_x + label_w
    ty = y0 + pad_y
    if speaker:
        d.rounded_rectangle([x0 + int(fs * 0.28), ty + int(fs * 0.16),
                             x0 + int(fs * 0.28) + label_w - int(fs * 0.3), ty + lh - int(fs * 0.28)],
                            radius=int(fs * 0.18), fill=label_rgb + (235,))
        d.text((x0 + int(fs * 0.42), ty + int(fs * 0.20)), speaker, font=sfont, fill=(255, 255, 255, 240))
    for i, line in enumerate(lines):
        if not hl_numbers:
            d.text((tx, ty + i * lh), line, font=font, fill=(255, 255, 255, 250))
            continue
        # 숫자 토큰만 노란색 — 조각 폭을 계산해 이어 붙여 그린다(간격 어긋남 방지)
        cx = tx
        for seg, is_num in sub_segments(line):
            d.text((cx, ty + i * lh), seg, font=font,
                   fill=SUB_NUM_COLOR if is_num else (255, 255, 255, 250))
            cx += font.getlength(seg)
    return Image.alpha_composite(canvas.convert("RGBA"), layer)


CARD_TONES = {
    "green": ((96, 226, 143), (128, 246, 164)),
    "red": ((226, 62, 62), (242, 96, 92)),
    "orange": ((232, 138, 52), (246, 168, 72)),
    "blue": ((86, 150, 232), (128, 186, 246)),
}
CARD_YELLOW = (250, 214, 92)
CARD_RED_HL = (244, 108, 104)


def _card_tokens(line: str):
    """카드 한 줄을 (글자, 색) 조각으로 나눈다. **노랑** / __빨강__ 표기 지원."""
    out, buf, i = [], "", 0
    mode = None
    while i < len(line):
        if line.startswith("**", i) or line.startswith("__", i):
            if buf:
                out.append((buf, {"y": CARD_YELLOW, "r": CARD_RED_HL}.get(mode)))
                buf = ""
            mode = None if mode else ("y" if line[i] == "*" else "r")
            i += 2
            continue
        buf += line[i]
        i += 1
    if buf:
        out.append((buf, {"y": CARD_YELLOW, "r": CARD_RED_HL}.get(mode)))
    return out


def draw_card(canvas: Image.Image, card: dict, font_path: Path, w: int, h: int, t: float) -> Image.Image:
    """좌/우 상단 정보 카드 — 백수탈 롱폼 스타일.

    card = {pos:"left"|"right", tone:"green"|"red"|"orange", title:"...", big:"...",
            big_cycle:["44%","47%",...], lines:["...", "**노랑강조**"], t:"0.8"(등장시각)}
    """
    if not card:
        return canvas
    tone = CARD_TONES.get(str(card.get("tone") or "green").lower())
    border, accent = tone if tone else CARD_TONES["green"]
    start = float(card.get("t") or 0.0)
    if t < start:
        return canvas
    alpha = max(0.0, min(1.0, (t - start) / 0.35))

    title = str(card.get("title") or "")
    big = str(card.get("big") or "")
    cycle = card.get("big_cycle") or []
    if cycle:
        big = str(cycle[int(t / 0.45) % len(cycle)])
    lines = [str(x) for x in (card.get("lines") or []) if str(x).strip()]

    f_title = ImageFont.truetype(str(font_path), max(8, int(h * 0.0315)))
    f_big = ImageFont.truetype(str(font_path), max(8, int(h * 0.045)))
    f_line = ImageFont.truetype(str(font_path), max(8, int(h * 0.0215)))

    def line_w(s: str, f) -> int:
        return int(sum(f.getlength(seg) for seg, _ in _card_tokens(s)))

    pad_x, pad_y = int(w * 0.019), int(h * 0.024)
    gap = int(h * 0.008)
    widths = [line_w(x, f_line) for x in lines]
    inner_w = max([line_w(title, f_title), line_w(big, f_big)] + widths) if (title or big) else 0
    box_w = min(int(inner_w + pad_x * 2), int(w * 0.50))
    row_h = int(h * 0.0205 * 1.5)
    box_h = pad_y * 2 + (int(h * 0.0295 * 1.25) if title else 0) + (int(h * 0.040 * 1.3) if big else 0) \
        + row_h * len(lines) + gap * (1 if (title and big) else 0)
    y0 = int(h * 0.036)
    x0 = int(w * 0.035) if str(card.get("pos") or "left") != "right" else int(w - box_w - w * 0.035)

    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    a = int(235 * alpha)
    d.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=int(h * 0.011),
                        fill=(10, 11, 13, a), outline=border + (a,), width=max(2, int(h * 0.0028)))
    cy = y0 + pad_y
    if title:
        d.text((x0 + pad_x, cy), title, font=f_title, fill=accent + (a,))
        cy += int(h * 0.0295 * 1.25)
        if big:
            cy += gap
    if big:
        d.text((x0 + pad_x, cy), big, font=f_big, fill=accent + (a,))
        cy += int(h * 0.040 * 1.3)
    for s in lines:
        cx = x0 + pad_x
        for seg, col in _card_tokens(s):
            fill = (col or (238, 240, 244)) + (a,)
            d.text((cx, cy + int(h * 0.004)), seg, font=f_line, fill=fill)
            cx += int(f_line.getlength(seg))
        cy += row_h
    return Image.alpha_composite(canvas.convert("RGBA"), layer)


def paste_char(bg: Image.Image, sprite: Image.Image, anchor: Tuple[int, int],
               bounce: float, tilt: float) -> Image.Image:
    """바닥 중앙을 고정한 채 살짝 회전·바운스시켜 얹는다."""
    ang = round(tilt * 2) / 2.0
    if abs(ang) > 0.01:
        rot = sprite_cache_rotate(sprite, ang)
    else:
        rot = sprite
    rw, rh = rot.size
    rad = math.radians(ang)
    dx = -(sprite.height / 2.0) * math.sin(rad)
    dy = (sprite.height / 2.0) * math.cos(rad)
    left = int(round(anchor[0] - (rw / 2.0 + dx)))
    top = int(round(anchor[1] + bounce - (rh / 2.0 + dy)))
    out = bg.copy()
    out.paste(rot, (left, top), rot)
    return out


_ROT_CACHE: Dict[Tuple[int, float], Image.Image] = {}


def sprite_cache_rotate(sprite: Image.Image, ang: float) -> Image.Image:
    key = (id(sprite), ang)
    hit = _ROT_CACHE.get(key)
    if hit is not None:
        return hit
    rot = sprite.rotate(ang, resample=Image.Resampling.BICUBIC, expand=True)
    _ROT_CACHE[key] = rot
    return rot


# ──────────────────────────── 오디오 ────────────────────────────
def clean_tts_wav(wav_path: Path) -> None:
    """Gemini TTS 출력 정리 — 저역 럼블(60Hz 이하)과 초고역 히스(11kHz 이상)를 걷어낸다.

    24kHz PCM 출력에서 측정된 잔여 히스는 -72dBFS 수준이라 과한 afftdn 은 쓰지 않는다
    (목소리가 몰리는 부작용만 생긴다). 필터가 실패하면 원본을 그대로 둔다.
    """
    tmp = wav_path.with_suffix(".clean.wav")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_path),
                        "-af", "highpass=f=70,lowpass=f=11000", "-ar", "24000", "-ac", "1",
                        str(tmp)], capture_output=True, text=True)
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
        tmp.replace(wav_path)
    elif tmp.exists():
        tmp.unlink()


def _audio_graphs(bgm_vol: float) -> Tuple[List[str], List[str]]:
    """(덕킹 그래프, 단순 amix 그래프) — 둘 다 라벨을 정상 분기한다.

    예전 오류: `[nar]` 라벨을 sidechaincompress 입력과 amix 입력에 두 번 썼다 →
    태블릿 ffmpeg 가 `Stream specifier 'nar' matches no streams` 로 죽었다.
    `asplit` 으로 내레이션을 두 갈래로 나눠 준다.
    """
    duck = [
        "[1:a]aresample=48000,volume=1.0,asplit=2[nar][nar_side]",
        f"[2:a]aresample=48000,volume={bgm_vol:.3f}[bg]",
        "[bg][nar_side]sidechaincompress=threshold=0.06:ratio=3:attack=20:release=350[duck]",
        "[nar][duck]amix=inputs=2:duration=first:dropout_transition=0,apad[aout]",
    ]
    plain = [
        "[1:a]aresample=48000,volume=1.0[nar]",
        f"[2:a]aresample=48000,volume={bgm_vol:.3f}[bg]",
        "[nar][bg]amix=inputs=2:duration=first:dropout_transition=0,apad[aout]",
    ]
    return duck, plain


def graph_supported(fc: List[str]) -> bool:
    """이 기기의 ffmpeg 에서 필터그래프가 실제로 돌아가는지 0.3초 무음으로 먼저 검증한다."""
    if not fc:
        return False
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono:d=0.5",
           "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono:d=0.5",
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=0.5",
           "-filter_complex", ";".join(fc), "-map", "[aout]", "-t", "0.3", "-f", "null", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except Exception as e:  # noqa: BLE001
        log(f"[warn] ffmpeg 그래프 점검 실패: {e}")
        return False
    if r.returncode != 0:
        log(f"[warn] ffmpeg 그래프 미지원 → 단순 믹스로 대체: {r.stderr.strip()[-300:]}")
        return False
    return True


def to_wav_24k(src: Path, dst: Path) -> bool:
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ar", "24000", "-ac", "1",
           "-c:a", "pcm_s16le", str(dst)]
    try:
        subprocess.run(cmd, check=True, timeout=300)
        return dst.exists() and dst.stat().st_size > 1000
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 오디오 변환 실패 {src.name}: {e}")
        return False


def fade_pcm16(data: bytes, params: Tuple[int, int, int],
               fade_in_s: float = FADE_IN_S, fade_out_s: float = FADE_OUT_S) -> bytes:
    """16-bit PCM 앞/뒤를 0부터/0까지 코사인(raised-cosine)으로 열고 닫는다 — 경계 클릭 제거.

    TTS 는 앞뒤 무음을 깎아 쓰기 때문에 첫·마지막 샘플이 0 이 아니다. 그 상태로
    장면을 이어 붙이면 파형이 계단처럼 튀어 '띡' 소리가 난다(2026-12-04 v2 결함).
    선형 램프는 시작점 기울기가 0이 아니라 여전히 꺾여 들리므로, 양끝 기울기가 0인
    `0.5*(1-cos(pi*t))` 곡선을 쓴다(2026-12-04 v6).
    """
    ch, sw, rate = params
    if sw != 2 or not data:
        return data
    a = array.array("h")
    a.frombytes(data)
    if sys.byteorder != "little":
        a.byteswap()
    n = len(a) // max(1, ch)
    fi = min(n, max(1, int(round(rate * fade_in_s))))
    fo = min(n, max(1, int(round(rate * fade_out_s))))
    for i in range(fi):  # 0 → 1
        g = 0.5 * (1.0 - math.cos(math.pi * i / float(fi)))
        for c in range(ch):
            j = i * ch + c
            a[j] = int(a[j] * g)
    for k in range(fo):  # 마지막 샘플이 정확히 0
        i = n - 1 - k
        g = 0.5 * (1.0 - math.cos(math.pi * k / float(fo)))
        for c in range(ch):
            j = i * ch + c
            a[j] = int(a[j] * g)
    if sys.byteorder != "little":
        a.byteswap()
    return a.tobytes()


def concat_wavs(paths: List[Optional[Path]], out: Path) -> List[float]:
    """장면별 WAV 를 순서대로 이어 붙이고 장면별 길이(초)를 돌려준다.

    각 장면 앞에는 SCENE_LEAD 만큼의 무음을 먼저 넣는다 — 장면이 바뀐 지점에서
    파형이 정확히 0으로 평평하게 있다가 목소리가 코사인 램프로 열린다.
    돌려주는 길이는 **앞 무음까지 포함한 실제 장면 길이**라서, 렌더 쪽
    `d = aud_len + SCENE_TAIL` 이 오디오 타임라인과 1샘플도 어긋나지 않는다.
    """
    lens: List[float] = []
    frames_all = b""
    params = None
    for p in paths:
        if not p:
            lens.append(0.0)
            continue
        try:
            with wave.open(str(p), "rb") as wf:
                params = wf_params = (wf.getnchannels(), wf.getsampwidth(), wf.getframerate())
                ch, sw, rate = wf_params
                n = wf.getnframes()
                data = fade_pcm16(wf.readframes(n), wf_params)
                bpf = max(1, ch) * max(1, sw)  # 한 프레임 바이트 수
                lead = b"\x00" * int(round(rate * SCENE_LEAD)) * bpf
                tail = b"\x00" * int(round(rate * SCENE_TAIL)) * bpf
                lens.append(SCENE_LEAD + n / float(rate))
                frames_all += lead + data + tail  # 장면 앞 무음(SCENE_LEAD) + 장면 사이 여유(SCENE_TAIL)
        except Exception as e:  # noqa: BLE001
            log(f"[warn] WAV 읽기 실패 {p.name}: {e}")
            lens.append(0.0)
    if params and frames_all:
        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(params[0])
            wf.setsampwidth(params[1])
            wf.setframerate(params[2])
            wf.writeframes(frames_all)
    return lens


# ──────────────────────────── 본체 ────────────────────────────
def render(job: dict, out_dir: Path) -> int:
    t_start = time.time()
    res = str(job.get("resolution") or "1080p")
    W, H = (1920, 1080) if res != "720p" else (1280, 720)
    fps = int(job.get("fps") or 30)
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / "_src"
    work.mkdir(exist_ok=True)

    scenes = job.get("scenes") or []
    if not scenes:
        log("[longform] ❌ scenes 가 비어 있습니다")
        return 2

    # ── 자막 폰트
    font_name = str(job.get("font") or "Pretendard-Bold.otf")
    font_path = FONT_DIR / font_name
    if not font_path.exists():
        cands = sorted(FONT_DIR.glob("*.otf")) + sorted(FONT_DIR.glob("*.ttf"))
        font_path = cands[0] if cands else Path("/system/fonts/DroidSans.ttf")

    speaker_color = None
    _sc = str(job.get("speaker_color") or "").strip().lstrip("#")
    if len(_sc) == 6:
        try:
            speaker_color = tuple(int(_sc[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            speaker_color = None
    sub_scale = float(job.get("sub_scale") or 1.0)
    hl_numbers = bool(job.get("highlight_numbers"))

    # ── 캐릭터 프레임 (job.character + job.characters{id:...} — 장면별 선택)
    def load_charset(spec: dict, tag: str) -> Optional[dict]:
        frames_spec: dict = spec.get("frames") or {}
        # 커스텀 파츠가 하나라도 있으면 기본(builtin) 파츠로 메우지 않는다.
        # (메우면 그 장면만 다른 캐릭터로 튄다 — 2026-12-04 수정)
        has_custom = any(str(v or "").strip() for v in frames_spec.values())
        sprites: Dict[str, Image.Image] = {}
        char_h = int(H * float(spec.get("scale") or 0.60))
        for key in FRAME_KEYS:
            src = frames_spec.get(key)
            if src:
                path = resolve_image(src, work, 90 + FRAME_KEYS.index(key), W, H)
            else:
                path = None if has_custom else builtin_frame(key)
            if not path:
                continue
            try:
                im = Image.open(path).convert("RGBA")
                ratio = char_h / im.height
                sprites[key] = im.resize((max(1, int(im.width * ratio)), char_h), Image.Resampling.LANCZOS)
            except Exception as e:  # noqa: BLE001
                log(f"[warn] 캐릭터 {tag}.{key} 열기 실패: {e}")
        if "base" not in sprites:
            return None
        # 이 캐릭터에 없는 파츠는 오직 **이 캐릭터의 base** 로만 대체한다(default 캐릭터 금지).
        for key in FRAME_KEYS:
            sprites.setdefault(key, sprites["base"])
        side = str(spec.get("side") or "right")
        # 기본 에셋은 왼쪽을 보고 있다. 왼쪽에 놓는 순간 자동 좌우 반전해서
        # 오른쪽(주인공)을 바라보게 한다 — `flip:false` 면 끈다.
        flip = spec.get("flip")
        flip = True if flip is None else bool(flip)
        if side == "left" and flip:
            sprites = {k: ImageOps.mirror(v) for k, v in sprites.items()}
        x = int(W * float(spec.get("x_ratio") or (0.755 if side == "right" else 0.245)))
        bottom = int(H * float(spec.get("bottom_ratio") or 1.02))
        log(f"[layout] char={tag} {W}x{H} side={side} flip={side == 'left' and flip} "
            f"scale={char_h/H:.2f} frames={','.join(k for k in FRAME_KEYS if k in frames_spec or not has_custom)}")
        return {"sprites": sprites, "x": x, "bottom": bottom, "side": side}

    charsets: Dict[str, dict] = {}
    if job.get("character"):
        cs = load_charset(job.get("character") or {}, "default")
        if cs:
            charsets["default"] = cs
    for cid, spec in (job.get("characters") or {}).items():
        cs = load_charset(spec or {}, str(cid))
        if cs:
            charsets[str(cid)] = cs
    if not charsets:
        cs = load_charset({}, "builtin")
        if not cs:
            log("[longform] ❌ 기본 캐릭터 이미지가 없습니다")
            return 2
        charsets["default"] = cs
    default_cs = charsets.get("default") or next(iter(charsets.values()))

    # ── 장면별 오디오 (TTS 또는 넘겨받은 파일)
    audio_specs = job.get("audio") or []
    tts_on = job.get("tts")
    if tts_on is None:
        tts_on = not audio_specs
    voice = str(job.get("voice") or DEFAULT_VOICE)
    try:
        tts_speed = float(job.get("speed") or DEFAULT_SPEED)
    except (TypeError, ValueError):
        tts_speed = DEFAULT_SPEED
    tts_speed = max(0.75, min(1.6, tts_speed))
    tts_style = str(job.get("tts_style") or DEFAULT_TTS_STYLE)
    channel = str(job.get("channel") or "rescenews")
    # TTS 엔진 선택 — "gemini" 면 Cloud TTS(Chirp3-HD) 를 건너뛰고 Gemini TTS 로만 합성한다.
    #   Gemini TTS 만 tts_style 감정·억양 지시문을 연기에 반영한다(2026-12-04 v4 드라마 연기 테스트).
    tts_engine = str(job.get("tts_engine") or "").strip().lower()
    log(f"[tts] voice={voice} speed={tts_speed:.2f} engine={tts_engine or 'auto'} "
        f"style={'custom' if job.get('tts_style') else 'default'}")
    scene_wavs: List[Optional[Path]] = []
    for i, sc in enumerate(scenes):
        wav: Optional[Path] = None
        if i < len(audio_specs) and audio_specs[i]:
            src = resolve_image(audio_specs[i], work, 60 + i, W, H) if str(audio_specs[i]).startswith("data:") else None
            if src is None:
                s = str(audio_specs[i])
                if s.startswith(("http://", "https://")):
                    src = work / f"a{i:02d}.wav"
                    fetch(s, src)
                else:
                    src = Path(s).expanduser()
            if src and src.exists():
                wav = work / f"scene_{i:02d}.wav"
                if not to_wav_24k(src, wav):
                    wav = None
        if wav is None and tts_on and (sc.get("text") or "").strip():
            wav = work / f"tts_{i:02d}.wav"
            # 장면별 화자 분리 — scenes[].voice / tts_style / speed 가 있으면 그 장면만 바꿔 합성한다.
            # (v2 결함: 13장면 전부 job 기본 음성 → 본사 담당자도 주인공 목소리였음, 2026-12-04 v3)
            sc_voice = str(sc.get("voice") or "").strip() or voice
            sc_style = str(sc.get("tts_style") or "").strip() or tts_style
            try:
                sc_speed = float(sc.get("speed")) if sc.get("speed") not in (None, "") else tts_speed
            except (TypeError, ValueError):
                sc_speed = tts_speed
            sc_speed = max(0.75, min(1.6, sc_speed))
            # 'gemini:ko-KR-Chirp3-HD-Algenib' 처럼 앞에 붙이면 Gemini TTS 로만 합성한다.
            #   (8788 서버가 job 의 tts_engine 필드를 걸러내므로 voice 접두어로도 지정할 수 있게 한다)
            sc_engine = str(sc.get("tts_engine") or tts_engine).strip().lower()
            if sc_voice.lower().startswith("gemini:"):
                sc_voice = sc_voice.split(":", 1)[1].strip()
                sc_engine = "gemini"
            if sc_engine == "gemini" and "-" in sc_voice:
                # ko-KR-Chirp3-HD-Algenib → Algenib : Cloud TTS 로 가지 않고 Gemini 음성으로 합성
                sc_voice = sc_voice.rsplit("-", 1)[-1]
            try:
                log(f"[tts] scene {i+1}/{len(scenes)} voice={sc_voice} speed={sc_speed:.2f} "
                    f"engine={sc_engine or 'auto'} style={'custom' if sc.get('tts_style') else 'default'}")
                # 자막은 sc["text"](아라비아 숫자) 그대로, 음성은 sc["tts_text"](한글 발음)를 읽는다
                used = synthesize_tts(str(sc.get("tts_text") or sc.get("text")), sc_voice, channel, wav, style=sc_style,
                                      speaking_rate=sc_speed, gemini_speed=sc_speed)
                if used == "gemini" and job.get("tts_clean", True) is not False:
                    clean_tts_wav(wav)
                if not (wav.exists() and wav.stat().st_size > 1000):
                    wav = None
            except Exception as e:  # noqa: BLE001
                log(f"[warn] TTS 실패 scene {i+1}: {type(e).__name__}: {e}")
                wav = None
        scene_wavs.append(wav)

    narration = work / "narration.wav"
    aud_lens = concat_wavs(scene_wavs, narration)
    has_narr = narration.exists() and narration.stat().st_size > 1000

    durations: List[float] = []
    for i, sc in enumerate(scenes):
        a = aud_lens[i] if i < len(aud_lens) else 0.0
        base = float(sc.get("seconds") or 0) or 4.5
        d = (a + SCENE_TAIL) if a > 0.2 else base
        durations.append(max(2.0, round(d, 2)))
    total = sum(durations)
    log(f"[audio] duration={total:.2f}s scenes={len(scenes)} narration={'yes' if has_narr else 'no'}")

    # ── BGM (기본은 어두운 썰 톤 — 신나는·코믹·트렌디 곡 금지)
    #    전환 효과음(sfx)·순간 효과(fx_hits)는 롱폼에서 쓰지 않는다: 넘어와도 무시한다.
    for _k in ("sfx", "sfx_volume", "fx_hits", "hits", "transitions", "whoosh"):
        if _k in job:
            job.pop(_k, None)
            log(f"[longform] '{_k}' 옵션은 롱폼에서 쓰지 않습니다(차분한 컷 전환만)")
    bgm = job.get("bgm") or {}
    track = str(bgm.get("track") or DEFAULT_BGM)
    bgm_path: Optional[Path] = None
    bgm_vol = float(bgm.get("volume") or 0.11)
    if track not in ("none", "off", ""):
        if track in BGM_TRACKS:
            bgm_path = BGM_DIR / BGM_TRACKS[track][0]
            bgm_vol = float(BGM_TRACKS[track][3])
            if bgm.get("volume") not in (None, ""):
                try:
                    bgm_vol = max(0.02, min(1.0, float(bgm["volume"])))
                except (TypeError, ValueError):
                    pass
        elif track == "auto":
            pick = DEFAULT_BGM if DEFAULT_BGM in BGM_TRACKS else "calm_soft_piano"
            bgm_path = BGM_DIR / BGM_TRACKS[pick][0] if pick in BGM_TRACKS else None
        if bgm_path and not bgm_path.exists():
            bgm_path = None
    log(f"[bgm] {bgm_path.name if bgm_path else 'none'} vol={bgm_vol}")

    # ── ffmpeg
    out_mp4 = out_dir / "longform_final.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
    if has_narr:
        cmd += ["-i", str(narration)]
    if bgm_path:
        cmd += ["-stream_loop", "-1", "-i", str(bgm_path)]

    fc = []
    if has_narr and bgm_path:
        duck_fc, plain_fc = _audio_graphs(bgm_vol)
        if bgm.get("duck", False):  # 기본은 덕킹 없이 일정 볼륨 (2026-12-04 사용자 지시: 전환 펌핑 제거)
            if graph_supported(duck_fc):
                fc = duck_fc
            else:
                log("[bgm] 덕킹 미지원 → amix 단순 믹스(BGM 볼륨만 낮춤)")
                fc = plain_fc
        else:
            fc = plain_fc
    elif has_narr:
        fc.append("[1:a]aresample=48000,apad[aout]")
    elif bgm_path:
        fc.append(f"[1:a]aresample=48000,volume={bgm_vol:.3f},apad[aout]")
    if fc:
        cmd += ["-filter_complex", ";".join(fc), "-map", "0:v", "-map", "[aout]",
                "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-shortest", "-movflags", "+faststart", str(out_mp4)]
    if not fc:
        cmd += ["-an"]

    log(f"[longform] ffmpeg 시작 ({W}x{H}@{fps}, {total:.1f}s)")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    rng = random.Random(20261204)
    thumb_done = False
    img_fail = {"n": 0}
    frames_total = max(1, int(total * fps))
    frames_done = 0
    cache: Dict[Tuple[str, str], Image.Image] = {}

    def scene_src(sc: dict, i: int) -> Image.Image:
        spec_str = str(sc.get("image") or "")
        p = resolve_image(spec_str, work, i, W, H)
        if p:
            try:
                return Image.open(p).convert("RGB")
            except Exception as e:  # noqa: BLE001
                log(f"[warn] 배경 열기 실패 scene {i+1}: {e}")
        # 배경이 없으면 잉크 화풍 느낌의 어두운 그라디언트
        if spec_str.startswith("ai:"):
            img_fail["n"] += 1
        base = Image.new("RGB", (W, H), (18, 24, 36))
        d = ImageDraw.Draw(base)
        for y in range(H):
            k = y / H
            d.line([(0, y), (W, y)], fill=(int(18 + 16 * k), int(24 + 20 * k), int(36 + 26 * k)))
        return base

    try:
        for i, sc in enumerate(scenes):
            dur = durations[i]
            nframes = max(1, int(dur * fps))
            bg_src = scene_src(sc, i)
            kb = str(sc.get("kenburns") or "in")
            expr = str(sc.get("expression") or "base")
            rms_data = rms_curve(scene_wavs[i], fps) if scene_wavs[i] else []
            blinks = blink_times(dur, rng)
            chunks = sub_chunks(str(sc.get("text") or ""))
            cw_tot = sum(max(1, len(c)) for c in chunks) or 1
            speaker = str(sc.get("speaker") or "")
            this_cs = charsets.get(str(sc.get("char") or "default")) or default_cs
            sc_char = str(sc.get("char") or "default")
            if sc_char not in charsets and sc_char not in ("", "default", "none"):
                log(f"[warn] scene {i+1} char='{sc_char}' 가 없어 default 캐릭터로 그립니다")
            sprites = this_cs["sprites"]
            char_x, char_bottom = this_cs["x"], this_cs["bottom"]
            card = sc.get("card") or {}
            hide_char = str(sc.get("char") or "") == "none"
            prev_mouth, hold = "closed", 0
            log(f"[longform] scene {i+1}/{len(scenes)} pct={int(100*frames_done/frames_total)} frames={nframes}")

            for f in range(nframes):
                t = f / fps
                frame = kenburns(bg_src, t, dur, kb, W, H)
                rms = rms_data[f] if f < len(rms_data) else 0.0
                prev_mouth, hold = mouth_state(rms, prev_mouth, hold)
                blink = any(a <= t <= b for a, b in blinks)

                # 표정 → 입/눈 프레임 (기본 표정이 아니면 그 표정을 유지)
                if expr in ("smile", "surprise", "sad") and expr in sprites:
                    key = expr
                    if blink and expr != "surprise":
                        key = "eyes_closed" if prev_mouth == "closed" else expr
                else:
                    key = "base"
                    if blink:
                        key = "eyes_closed"
                    elif prev_mouth == "open" and "mouth_open" in sprites:
                        key = "mouth_open"
                    elif prev_mouth == "half" and "mouth_half" in sprites:
                        key = "mouth_half"
                sprite = sprites.get(key) or sprites["base"]

                # 몸통 고정 — 예전엔 말할 때마다 amp/bounce/tilt 가 튀어 캐릭터가
                # 부르르 떨렸다. 이제 눈 깜빡임·입 립싱크만 움직인다(2026-12-04 v3).
                bounce = 0.0
                tilt = 0.0
                if not hide_char:
                    frame = paste_char(frame, sprite, (char_x, char_bottom), bounce, tilt)
                if card:
                    frame = draw_card(frame, card, font_path, W, H, t)

                if job.get("subtitle", True) and chunks:
                    idx, acc = 0, 0.0
                    pos = t / dur * cw_tot
                    for c in chunks:
                        acc += max(1, len(c))
                        if pos <= acc:
                            break
                        idx += 1
                    frame = draw_subtitle(frame, chunks[min(idx, len(chunks) - 1)], font_path, W, H,
                                          speaker, speaker_color, sub_scale, hl_numbers)

                if not thumb_done and frames_done >= frames_total // 3:
                    frame.convert("RGB").save(out_dir / "thumb.png")
                    thumb_done = True
                if proc.stdin:
                    proc.stdin.write(frame.convert("RGB").tobytes())
                frames_done += 1
                if frames_done % 20 == 0:
                    log(f"[longform] pct={int(100*frames_done/frames_total)} frame={frames_done}/{frames_total}")
    finally:
        if proc.stdin:
            try:
                proc.stdin.close()
            except Exception:
                pass
        rc = proc.wait()

    if rc != 0 or not out_mp4.exists():
        log(f"[longform] ❌ ffmpeg 실패 rc={rc}")
        return rc or 3
    if not thumb_done:
        Image.open(out_mp4.parent / "thumb.png").save(out_dir / "thumb.png") if (out_dir / "thumb.png").exists() else None
    if img_fail["n"]:
        log(f"[longform] ⚠ AI 배경 {img_fail['n']}장을 만들지 못해 그라디언트로 그렸습니다 "
            "(Cloudflare 무료 한도면 내일 09:00 KST 리셋 · 업로드 배경을 쓰면 바로 됩니다)")
    size_mb = out_mp4.stat().st_size / 1048576
    log(f"[done] longform_final.mp4 ({size_mb:.1f}MB, {total:.1f}s, {time.time()-t_start:.0f}s 걸림)")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: render_longform.py job.json", file=sys.stderr)
        return 2
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = Path(os.environ.get("OUT_DIR") or (HERE / "out")).expanduser()
    return render(job, out)


if __name__ == "__main__":
    sys.exit(main())
