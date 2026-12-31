#!/usr/bin/env python3
"""GitHub Actions 풀자동 쇼츠 렌더러 v2.2.2 (2026-12-28 — Gemini TTS 키 풀 1~20 → 1~30 확장 · 중복 제거).
v2.2 (2026-12-23 — TTS 3.8 speech_metadata·자동 누수 차단·TTS_MODEL 3.8 전환).
- 일반 채널(kr/jp/rescenews):
  1080x1920, 상단 320 / 미디어 1240 / 하단 360
  하단 자막은 '중앙 영상 아래 검은 띠'(1560~1920) 안 중앙(중심 y=1730) — 초기 업로드 영상과 동일
  TTS 무음 자동 압축(초압축 템포) + 다중 소스/다중 구간 자동 컷 분할(중복 구간 0건) + 브금대통령 BGM
- 숏까뜨(sk/shortkkatte):
  노션 지침서 v4 — 상단 320 / 미디어 1200 / 하단 400
  도입 TTS -> 본편(오디오 에너지 기반 하이라이트 자동 추출, 원본 육성 100%) -> 마무리 TTS (30~45초)
- 모든 채널 공통: 화면 내 출처/BGM 글씨 미표기(유튜브 설명란에만 표기)
- TTS: 기본은 Gemini TTS(Puck/Umbriel), 리쎈뉴스(rescenews)는 01~05편과 같은
  Google Cloud TTS `ko-KR-Chirp3-HD-Enceladus`(CHANNEL_VOICE 에 Chirp3-HD 이름을 넣으면 Cloud TTS 로 간다)
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:  # 화려한 모션·그래픽(fancy) 레이어 — 없으면 기존 렌더로 자동 폴백
    import shorts_fx as FX
except Exception as _fx_exc:  # pragma: no cover
    FX = None
    print(f"[fx] shorts_fx import failed: {_fx_exc}", file=sys.stderr)

try:  # 🎨 디자인 테마 4종(news·glass·coral·mint) — 없으면 클래식 3단으로 자동 폴백
    import shorts_theme as TH
except Exception as _th_exc:  # pragma: no cover
    TH = None
    print(f"[theme] shorts_theme import failed: {_th_exc}", file=sys.stderr)

# 🎬 컷 전환·모션 엔진(MoneyPrinterTurbo 이식 shorts_tx)은 2026-12-04 사용자 지시로 전면 폐기.
#    컷은 원본 타임스탬프 그대로 연속 재생하고 전환·줌패닝을 쓰지 않는다.
TX = None

SHORTS_VERSION = "2.3.0"   # 2026-12-29 — 5인 피드백 패치: crop 타임라인 · 원음 우선 믹스 · 48kHz 스테레오 정규화 · 키 동적 스캔 · hw 주석 정정
try:  # v2.1 (2026-12-23) — TTS 입력 전용 한글 숫자 독음 변환(화면 자막은 건드리지 않는다)
    from tts_ko_numerals import numerals_to_tts_stats as _tts_numerals_stats  # type: ignore
except Exception as _e_kn:  # noqa: BLE001
    print(f"[warn] tts_ko_numerals import 실패: {_e_kn}", file=sys.stderr)
    _tts_numerals_stats = None

try:  # ✒️ 밑줄 자막(@껄그룹 스틸블루) — job["sub_style"]="밑줄 자막" 일 때 자막만 교체
    import underline_subtitles as UL
except Exception as _ul_exc:  # pragma: no cover
    UL = None
    print(f"[ul] underline_subtitles import failed: {_ul_exc}", file=sys.stderr)


def _ul_on(job: dict) -> bool:
    """자막 스타일 옵션 — sub_style/subtitle_style 이 '밑줄 자막'(underline)인지."""
    return bool(UL is not None and UL.enabled(job))


# ── 🎯 지정 시각에만 울리는 예능 효과음 · 순간 효과 (2026-12-04 신규) ────────
#   자동 효과음·컷 전환은 폐기 상태 그대로 두고, **payload 에 시각을 적었을 때만** 얹는다.
#     "sfx":      [{"t": 3.2, "kind": "pop", "gain": 0.9}, {"t": "0:12", "kind": "sparkle"}]
#     "sfx_volume": 0.35            # 트랙 전체 볼륨(기본 0.35 = 나레이션을 가리지 않게 낮게)
#     "fx_hits":   [{"t": 5.1, "type": "punch", "strength": 0.12, "dur": 0.28},
#                   {"t": 9.0, "type": "shake"}, {"t": 1.0, "type": "flash"}]
#   아무것도 없으면 빈 문자열·무음 — 기존 렌더 결과가 1비트도 바뀌지 않는다.
def _sfx_points(job: dict) -> list[tuple[float, str, float]]:
    """job 의 효과음 지정을 [(시각, 종류, 게인)] 으로 정리한다."""
    raw = (job or {}).get("sfx")
    if raw in (None, "", []):
        raw = (job or {}).get("sfx_points")
    if raw in (None, "", []):
        raw = (job or {}).get("sfx_events")
    if isinstance(raw, str):
        rows = []
        for part in re.split(r"[,;]", raw):
            bits = [b.strip() for b in part.replace(" ", "").split(":") if b.strip()]
            if len(bits) >= 2:
                rows.append([bits[0], bits[1]] + bits[2:])
        raw = rows
    out: list[tuple[float, str, float]] = []
    for ev in raw or []:
        try:
            if isinstance(ev, dict):
                t = _time_s(ev.get("t", ev.get("time", ev.get("at"))), 0.0)
                kind = ev.get("kind") or ev.get("type") or "pop"
                gain = float(ev.get("gain", ev.get("vol", 1.0)) or 1.0)
            elif isinstance(ev, (list, tuple)) and len(ev) >= 2:
                t = _time_s(ev[0], 0.0)
                kind = ev[1]
                gain = float(ev[2]) if len(ev) > 2 and ev[2] not in (None, "") else 1.0
            else:
                continue
        except (TypeError, ValueError):
            continue
        out.append((round(max(0.0, float(t)), 3), str(kind).strip() or "pop", gain))
    return sorted(out, key=lambda x: x[0])


def _fx_hits(job: dict) -> list[dict]:
    """job 의 순간 효과(punch/shake/flash) 지정을 정리한다."""
    raw = (job or {}).get("fx_hits")
    if raw in (None, "", []):
        raw = (job or {}).get("hits")
    if isinstance(raw, str):
        rows = []
        for part in re.split(r"[,;]", raw):
            bits = [b.strip() for b in part.replace(" ", "").split(":") if b.strip()]
            if len(bits) >= 2:
                rows.append([bits[0], bits[1]])
        raw = rows
    out: list[dict] = []
    for ev in raw or []:
        try:
            if isinstance(ev, dict):
                t = _time_s(ev.get("t", ev.get("time", ev.get("at"))), 0.0)
                typ = str(ev.get("type") or ev.get("kind") or "").strip().lower()
                strength = ev.get("strength", ev.get("amount", ev.get("power")))
                dur = ev.get("dur", ev.get("d"))
            elif isinstance(ev, (list, tuple)) and len(ev) >= 2:
                t, typ = _time_s(ev[0], 0.0), str(ev[1]).strip().lower()
                strength = ev[2] if len(ev) > 2 else None
                dur = ev[3] if len(ev) > 3 else None
            else:
                continue
        except (TypeError, ValueError):
            continue
        if not typ:
            continue
        row = {"t": round(max(0.0, float(t)), 3), "type": typ}
        if strength not in (None, ""):
            try:
                row["strength"] = float(strength)
            except (TypeError, ValueError):
                pass
        if dur not in (None, ""):
            try:
                row["dur"] = float(dur)
            except (TypeError, ValueError):
                pass
        out.append(row)
    return out


def hits_vf(media_h: int, hits: list[dict], fps: int = 30) -> str:
    """지정 시각의 순간 효과를 [0:v](이미 1080x{media_h}, 30fps) 에 얹는 필터 체인.

    punch — 그 시각에 최대 strength 배로 확대했다가 dur 안에 원래대로(zoompan).
    shake — 1.06배 키운 뒤 고정 크기로 크롭하면서 x/y 만 프레임마다 흔든다(20px 내외).
    flash — 화면 밝기를 dur 동안 순간적으로 올렸다 내린다(eq, 프레임 단위).
    효과는 영상 영역에만 걸린다 — 상단 띠·하단 띠·자막은 흔들리지 않는다.
    hits 가 비면 "" 를 돌려주어 기존 렌더와 완전히 같은 그래프가 된다.
    """
    if not hits:
        return ""
    punches: list[tuple[float, float, float]] = []
    shakes: list[tuple[float, float, float]] = []
    flashes: list[tuple[float, float, float]] = []
    for h in hits:
        typ = str(h.get("type") or "").strip().lower()
        t = float(h.get("t") or 0.0)
        s = h.get("strength")
        d = h.get("dur")
        if typ in ("punch", "zoom", "펀치", "줌"):
            punches.append((t, float(s) if s else 0.12, float(d) if d else 0.30))
        elif typ in ("shake", "흔들림", "셰이크"):
            shakes.append((t, float(s) if s else 1.0, float(d) if d else 0.35))
        elif typ in ("flash", "플래시", "강조", "white"):
            flashes.append((t, float(s) if s else 0.55, float(d) if d else 0.10))
    chain: list[str] = []
    if punches:
        # zoompan 식 안에서는 t 대신 출력 프레임 번호(on)를 쓴다 — on/FPS 가 그 프레임의 시각
        terms = "+".join(f"{s:.3f}*max(0,1-abs(on/{fps:.3f}-{t:.3f})/{max(0.05, d):.3f})"
                         for t, s, d in punches)
        top = 1.0 + max(s for _, s, _ in punches)
        chain.append(f"zoompan=z='min(1+{terms},{top + 0.001:.3f})'"
                     f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1"
                     f":s={W}x{media_h}:fps={fps},setsar=1")
    if shakes:
        ax = "+".join(f"{max(6.0, 20.0 * min(2.0, s)):.1f}*sin(2*PI*13*(t-{t:.3f}))"
                      f"*max(0,1-abs(t-{t:.3f})/{max(0.05, d):.3f})" for t, s, d in shakes)
        ay = "+".join(f"{max(6.0, 16.0 * min(2.0, s)):.1f}*sin(2*PI*17*(t-{t:.3f})+1.1)"
                      f"*max(0,1-abs(t-{t:.3f})/{max(0.05, d):.3f})" for t, s, d in shakes)
        sw, sh = W * 106 // 100 // 2 * 2, media_h * 106 // 100 // 2 * 2
        chain.append(f"scale={sw}:{sh},crop={W}:{media_h}"
                     f":x='(iw-{W})/2+({ax})':y='(ih-{media_h})/2+({ay})',setsar=1")
    if flashes:
        terms = "+".join(f"{max(0.05, min(1.0, s)):.3f}*max(0,1-abs(t-{t:.3f})/{max(0.04, d):.3f})"
                         for t, s, d in flashes)
        chain.append(f"eq=brightness='{terms}':eval=frame")
    if chain:
        print(f"[fx] 순간 효과 punch {len(punches)} · shake {len(shakes)} · flash {len(flashes)}")
    return ",".join(chain)

ROOT = Path(__file__).resolve().parent
FONT_DIR = ROOT / "fonts"
BGM_DIR = ROOT / "bgm"
OUT_DIR = Path(os.environ.get("OUT_DIR", "out"))
OUT_DIR.mkdir(parents=True, exist_ok=True)

W, H = 1080, 1920
TOP_H = 320
FPS = 30


# ══ 인코딩 속도 프리셋 (2026-12-07 추가) ════════════════════════════════════
#   job["speed"] 또는 환경변수 TABLET_SPEED 로 고른다. 모르는 값이면 normal.
#   normal : 현행 libx264 medium crf22 5.6M — 기본값, 기존 동작과 완전히 동일
#   hw     : h264_mediacodec(퀄컴 하드웨어) — 2026-12-28 태블릿 실측에서 normal(libx264)이 더 빠르고 작았다.
#            (10s 720p24: normal 0.90s/4.06MB vs hw 2.16s/5.49MB — 2.4배 느리고 35% 큼). 기본값은 normal. 실험용으로만 둔다.
#   fast   : libx264 veryfast crf18 — 8.3s→4.4s, 화질은 medium crf22 이상
#   qc     : 검수용 540x960 ultrafast crf26 — 8.3s→1.3s, 자막·컷 흐름 확인용
ENCODE_SPEED = "normal"
_HW_OK = None            # None=아직 확인 전, True/False=확인 결과
_HW_RUNTIME_FAIL = False  # v2.1 — h264_mediacodec 런타임 실패 시 libx264 로 1회 재시도
SHORTS_FIXED_GAIN_DB = 3.0
SHORTS_ALIMIT_LIMIT = "0.89"


def _fixed_gain_chain(gain_db: float | None = None, limit: str | None = None) -> str:
    """확정 오디오 체인 후단 — 단일패스 동적 loudnorm 대신 고정 게인 + alimiter (2026-12-23)."""
    g = SHORTS_FIXED_GAIN_DB if gain_db is None else gain_db
    lim = SHORTS_ALIMIT_LIMIT if limit is None else limit
    return f"volume={g:+.2f}dB,alimiter=limit={lim}:attack=5:release=50:level=false"
_SPEED_ALIAS = {"": "normal", "default": "normal", "medium": "normal", "orig": "normal",
                "preview": "qc", "draft": "qc", "quick": "qc",
                "fast-hw": "hw", "gpu": "hw", "hardware": "hw",
                "ultra": "fast", "veryfast": "fast"}
_SPEEDS = ("normal", "hw", "fast", "qc")


def speed_from_job(job: dict) -> str:
    """job/환경변수에서 속도 프리셋 이름을 정한다."""
    raw = str(job.get("speed") or job.get("encode")
              or os.environ.get("TABLET_SPEED") or "").strip().lower()
    raw = _SPEED_ALIAS.get(raw, raw)
    return raw if raw in _SPEEDS else "normal"


def hw_encoder_ok() -> bool:
    """MediaCodec 인코더가 이 기기에서 실제로 도는지 프로세스당 한 번만 확인한다."""
    global _HW_OK
    if _HW_OK is None:
        try:
            r = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=0.4",
                 "-pix_fmt", "nv12", "-c:v", "h264_mediacodec", "-profile:v", "main",
                 "-g", "30", "-b:v", "2M", "-f", "null", "-"],
                capture_output=True, text=True, timeout=180)
            _HW_OK = r.returncode == 0
            if not _HW_OK:
                print(f"[enc] MediaCodec 불가 → 소프트웨어 인코딩 대체 ({r.stderr.strip()[:120]})")
        except Exception as e:  # noqa: BLE001
            _HW_OK = False
            print(f"[enc] MediaCodec 확인 실패({type(e).__name__}) → 소프트웨어 인코딩 대체")
    return bool(_HW_OK)


def _seg_vargs() -> list[str]:
    """중간 세그먼트 인코딩(최종 합성 전). 검수 모드에서만 바꾼다."""
    if ENCODE_SPEED == "qc":
        return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]


def _enc_vargs() -> list[str]:
    """최종 출력 영상 인자 — 프리셋별 인코더."""
    if ENCODE_SPEED == "qc":
        # 검수용: 540x960 초고속(자막·컷 흐름 확인). 20초 클립 인코딩 약 1.3초
        return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
                "-pix_fmt", "yuv420p", "-s", "540x960"]
    if ENCODE_SPEED == "hw" and not _HW_RUNTIME_FAIL and hw_encoder_ok():
        # 하드웨어: 퀄컴 MediaCodec — 태블릿 실측에서는 normal 이 더 빠르고 작았다(2.4배 느림 · 35% 큼). 실험용.
        return ["-c:v", "h264_mediacodec", "-profile:v", "main", "-g", "30",
                "-b:v", "8M", "-maxrate", "8M", "-bufsize", "8M", "-pix_fmt", "nv12"]
    if ENCODE_SPEED in ("hw", "fast"):
        # fast 이거나, hw 를 요청했는데 하드웨어가 안 될 때의 안전한 고속 경로
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "22", "-maxrate", "5.6M",
            "-bufsize", "11M", "-pix_fmt", "yuv420p"]


def _enc_vargs_tl() -> list[str]:
    """타임라인 최종 합성용 — normal 은 기존 값(crf21 6M 12M)을 그대로 지킨다."""
    if ENCODE_SPEED == "normal":
        return ["-c:v", "libx264", "-preset", "medium", "-crf", "21",
                "-maxrate", "6M", "-bufsize", "12M", "-pix_fmt", "yuv420p"]
    return _enc_vargs()


def _enc_aargs() -> list[str]:
    """최종 출력 오디오 인자. 검수 모드는 용량·속도를 위해 96k — 항상 48kHz 스테레오로 정규화(v2.3.0)."""
    if ENCODE_SPEED == "qc":
        return ["-c:a", "aac", "-aac_coder", "fast", "-b:a", "96k", "-ar", "48000", "-ac", "2"]
    return ["-c:a", "aac", "-aac_coder", "fast", "-b:a", "192k", "-ar", "48000", "-ac", "2"]


# ══ 자막만 빠르게 교체하는 '클린 베이스' 캐시 (2026-12-07 추가) ═════════════
#   컷편집·TTS 결과(tl_video.mp4 + tl_voice.wav)를 잡 폴더 밖에 저장해 두고,
#   자막·제목 문구만 바뀐 재요청은 그것을 그대로 써서 컷편집·TTS를 통째로 건너뛴다.
#   job.base_cache=true → 저장, job.reuse_base=true → 재사용(상단 제목·하단 자막만 재합성)
BASE_CACHE_ROOT = ROOT.parent / "basecache"


def base_cache_key(job: dict) -> str:
    """자막·제목 '문구'는 빼고 미디어 스펙(소스·컷 구간·크롭·나레이션)만으로 키를 만든다."""
    import hashlib
    spec = []
    for e in (job.get("timeline") or []):
        spec.append([e.get("src"), e.get("start"), e.get("dur"), e.get("crop"), e.get("punch"),
                     e.get("w"), e.get("voice"), e.get("say"), e.get("audio"), e.get("bed"),
                     e.get("vol"), e.get("af"), e.get("freeze")])
    payload = {"tl": spec, "ch": job.get("channel"), "src": job.get("source_url"),
               "voices": job.get("voices"), "tempo": job.get("tts_tempo"),
               "voice": job.get("voice")}
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:14]


def base_cache_dir(job: dict) -> Path:
    return BASE_CACHE_ROOT / base_cache_key(job)


# ── 3단 배치 (2026-12-01 초기 업로드 영상 실측 기준 · 1080x1920) ──
#   상단 제목 0~320 / 중앙 영상 320~1560(최대 높이 1240) / 하단 검은 띠 1560~1920
#   자막은 언제나 '중앙 영상 아래 하단 검은 띠' 안 중앙(중심 y=1730)에만 찍는다.
#   실측: 초기 1편(iVlb1h4KsQA) 영상 끝 1566·자막 글자 1673~1787,
#         PC방 편(f1naXDKOtfA) 영상 끝 1566·자막 1684~1785 → 두 편 모두 중심 1730 부근.
MEDIA_Y = 320                       # 중앙 영상 시작 y
SUB_BAND_TOP = 1560                 # 하단 검은 띠 시작 y (= 중앙 영상이 넘을 수 없는 선)
SUB_BAND_H = H - SUB_BAND_TOP       # 360
MEDIA_MAX_H = SUB_BAND_TOP - MEDIA_Y  # 1240 — 세로로 긴 원본도 이 높이로 제한(검은 띠 확보)
# ── 자막 규격 (노션 02 - 채널 규칙 요약 · shorts-today/pipeline.py 와 동일) ──
# 별별해외이슈·ショッと見て·리센뉴스: 하단 검은 띠(1560~1920) 안, 중심 y=1730
#   1줄 68px / 2줄 54px · 최대 2줄 · 폭 920px · 반투명 검정 박스 rgba(0,0,0,0.68) · 골드 #F4CE09
SUB_CENTER = 1730
SUB_SAFE_TOP, SUB_SAFE_BOT = SUB_CENTER - 60, SUB_CENTER + 60  # 1670~1790
SUB_SAFE_PX1, SUB_SAFE_PX2 = 68, 54
SUB_SAFE_MAX_W = 920
SUB_BOX_ALPHA = 0.68
GOLD = (244, 206, 9)
WHITE = (255, 255, 255)
# 숏까뜨 v4: 하단 400px 띠 · 1줄 y=1592 / 2줄 y=1560·1668 · 74px(≤11자)·68px(≤14자)·60px · 검은 테두리 5px
SK_SUB_Y1, SK_SUB_Y2A, SK_SUB_Y2B = 1592, 1560, 1668
SUB_MAX_CHARS = 14
# 2026-12-23 v2.2 (3차 마감) — gemini-3.8-flash-tts 공식 스타일 전달 방식을 실측 검증하고 기본값 전환.
#   · Gemini 3.8 TTS 는 part별 `speech_metadata.style` 로 지시문을 받고 `text` 는 낭독 대본으로만 취급한다.
#     (구방식: text 에 style+대본을 한 덩어리로 → 969자 지시문을 그대로 낭독 — EP17 20261223-161602-8e8b6a 사고)
#     실측 2026-12-23: 구방식 95.24s(영어 지시문 29초 낭독) → speech_metadata 39.90s(한국어 대본만 1회·영문 0단어)
#     · EP17 실대본 1516자 전체: 3.8 speech_metadata 231.24s / Groq whisper-large-v3 전사 char_precision 0.975·누수 0.
#     · systemInstruction 은 3.8 TTS 에서 400 INVALID_ARGUMENT("Developer instruction is not enabled for this model").
#   · gemini-2.5-flash-preview-tts (2027-01-30 종료 예정) 는 예전처럼 text 안에 style+대본을 넣는다(누수 없음 실측).
#   · 구 3.8 누수 시절 생성분이 캐시로 재사용되지 않도록 캐시 키에 tts_api 태그(tts_api_tag)를 넣는다.
TTS_MODEL = "gemini-3.8-flash-tts"
# 2026-12-28 최신화(여름): 폴백을 2.5-flash-preview-tts(2027-01-30 종료 예정) → gemini-3.8-flash-lite-tts 로 교체.
#   speech_metadata 경로(3.8 계열) 자동 사용 · 2026-12-28 speech_metadata 호출 200 실측. 2.5 모델을 명시로 넘길 때의 prompt_inline 분기는 그대로 유지.
TTS_LEGACY_MODEL = "gemini-3.8-flash-lite-tts"   # 누수 가드 폴백 전용(3.8 백업 모델)
TTS_NEW_SCHEMA_MIN = (3, 8)                        # gemini-3.8 이상 TTS 는 speech_metadata.style 스키마
TTS_GUARD_EVENTS: list[dict] = []                  # 누수 가드 판정 기록(진단용)
# 한 편에 말하는 컷이 여러 개여도 같은 화자면 TTS는 1회만 부른다(2026-12-05 사용자 확정).
#   이 키로 묶인 컷들은 대본을 통으로 합성한 뒤 무음 구간으로 경계를 나눈다.
NARRATION_KEY = "_narration"
TTS_CALLS: list[str] = []   # 이 프로세스에서 실제로 나간 TTS 호출 기록(편당 호출 수 확인용)
# 리쎈뉴스는 01~05편과 같은 Google Cloud TTS(Chirp3-HD Enceladus) 음성으로 합성한다.
#   Chirp3-HD 이름이 들어오면 synthesize_tts() 가 Cloud TTS 로 보낸다(나머지 채널은 Gemini TTS).
CHANNEL_VOICE = {
    "kr": "Puck",
    "jp": "Umbriel",
    "sk": "Umbriel",
    "shortkkatte": "Umbriel",
    "rescenews": "ko-KR-Chirp3-HD-Enceladus",
}
# ── Google Cloud Text-to-Speech (Chirp3-HD) ─────────────────────
#   무료 한도: Chirp3-HD 월 100만 자(매월 1일 00:00 PT 리셋) — 25초 쇼츠 대본은 250~400자라 안전.
#   인증: 서비스 계정 JSON. ① GOOGLE_TTS_SA_JSON(base64 또는 원문) ② GOOGLE_TTS_SA_FILE
#         ③ 드라이브 🔐 백업 폴더(노션 '07 - AI·디자인·TTS API 전체 정리')에서 기존 GOOGLE_DRIVE_* OAuth 로 내려받기.
CLOUD_TTS_ENDPOINT = "https://texttospeech.googleapis.com/v1/text:synthesize"
CLOUD_TTS_SA_DRIVE_ID = "1DBE0XnqRyylfehmHTaSPX7y8m347Vl5c"
CLOUD_TTS_RATE = 24000          # WAV 24kHz 16bit mono (Gemini TTS 와 같은 규격)
CLOUD_TTS_MAX_BYTES = 4200      # Cloud TTS 요청 본문 5000바이트 제한 — 문장 단위로 나눠 보낸다
CLOUD_TTS_GAP_S = 0.12          # 문장 사이 무음(이후 trim_silence 가 대부분 깎아낸다)

# ── BGM — 『엑스의 고백』 전용 AI 생성 오리지널 29곡 + 케이스 404 7곡 = 총 36곡 (저작권 0 · Content ID 0%) ──
#   2026-12-24 태쁘님 승인: 외부 저작권 BGM(브금대통령 11 · YouTube Audio Library 39 · CC0 40 = 90곡)을
#   태블릿·저장소에서 전부 삭제하고, `music` 명령으로 만든 AI BGM 20곡(xgb_01~17 롱폼 · xgs_01~03 쇼츠)을
#   정식 등록했다. 같은 날 xgb_18~24 추가 승인분 7곡(내용증명·반전·폭로·심리전·번아웃·허탈)을 더해 27곡.
#   2026-12-26 태쁘님 지시("우리 신나는 bgm 하나 만들자" → "바로 올려줘")로 xgb_25(신나는 업비트 팝 펑크 · 장사·대박·활기찬 몽타주)를 더해 28곡.
#   2026-12-26 사용자 승인("응 등록해") xgb_26(자조·현실 자각·씁쓸한 헛웃음 몽타주 · 드라이 아이러닉)을 더해 29곡.
#   파일명은 render/bgm/ai_music/ 에 실제로 들어 있는 이름과 같아야 한다(없으면 자동 폴백).
#   (파일명, 표시 이름, 시작 오프셋(초), 볼륨)
#   · 삭제된 외부 곡 키가 레거시 잡·기록에서 들어와도 BGM_LEGACY_ALIASES 로 신규 AI 곡에 자동 치환한다.
BGM_DEFAULT_KEY = "ai_music_xgb_02_decline_fade"

BGM_TRACKS = {
    # 🎵 『엑스의 고백』 전용 AI 생성 BGM — 롱폼 17곡 (xgb_01 ~ xgb_17 · 2026-12-24 등록)
    "ai_music_xgb_01_bright_open": ("ai_music/xgb_01_bright_open.mp3", "AI 생성 BGM - Bright Open (희망찬 창업 오프닝 팝)", 0.0, 0.13),
    "ai_music_xgb_02_decline_fade": ("ai_music/xgb_02_decline_fade.mp3", "AI 생성 BGM - Decline Fade (단조 로우파이 앰비언트 피아노 · 롱폼 기본)", 0.0, 0.13),
    "ai_music_xgb_03_tension_crack": ("ai_music/xgb_03_tension_crack.mp3", "AI 생성 BGM - Tension Crack (미니멀 서스펜스)", 0.0, 0.13),
    "ai_music_xgb_04_calm_recall": ("ai_music/xgb_04_calm_recall.mp3", "AI 생성 BGM - Calm Recall (따뜻한 소프트 펠트 피아노)", 0.0, 0.14),
    "ai_music_xgb_05_reveal_pulse": ("ai_music/xgb_05_reveal_pulse.mp3", "AI 생성 BGM - Reveal Pulse (깔끔한 일렉트로닉 펄스)", 0.0, 0.12),
    "ai_music_xgb_06_modern_daily": ("ai_music/xgb_06_modern_daily.mp3", "AI 생성 BGM - Modern Daily (모던 어쿠스틱/일렉)", 0.0, 0.13),
    "ai_music_xgb_07_aftermath_dawn": ("ai_music/xgb_07_aftermath_dawn.mp3", "AI 생성 BGM - Aftermath Dawn (어쿠스틱 기타 + 스트링 패드)", 0.0, 0.14),
    "ai_music_xgb_08_dark_betrayal": ("ai_music/xgb_08_dark_betrayal.mp3", "AI 생성 BGM - Dark Betrayal (낮은 현악 + 멜랑콜릭 피아노)", 0.0, 0.13),
    "ai_music_xgb_09_hollow_ruin": ("ai_music/xgb_09_hollow_ruin.mp3", "AI 생성 BGM - Hollow Ruin (차갑고 텅 빈 앰비언트)", 0.0, 0.13),
    "ai_music_xgb_10_dawn_home": ("ai_music/xgb_10_dawn_home.mp3", "AI 생성 BGM - Dawn Home (잔잔한 피아노 + 기타 야간 발라드)", 0.0, 0.14),
    "ai_music_xgb_11_contract_trap": ("ai_music/xgb_11_contract_trap.mp3", "AI 생성 BGM - Contract Trap (미니멀 다크 앤더스코어)", 0.0, 0.13),
    "ai_music_xgb_12_night_office": ("ai_music/xgb_12_night_office.mp3", "AI 생성 BGM - Night Office (차분한 로우파이 일렉 피아노)", 0.0, 0.13),
    "ai_music_xgb_13_empty_store": ("ai_music/xgb_13_empty_store.mp3", "AI 생성 BGM - Empty Store (펠트 피아노 + 먹먹한 방 공기)", 0.0, 0.14),
    "ai_music_xgb_14_rumor_whisper": ("ai_music/xgb_14_rumor_whisper.mp3", "AI 생성 BGM - Rumor Whisper (미니멀 피치카토 + 서스펜스 패드)", 0.0, 0.13),
    "ai_music_xgb_15_debt_call": ("ai_music/xgb_15_debt_call.mp3", "AI 생성 BGM - Debt Call (낮은 다크 신스 펄스)", 0.0, 0.13),
    "ai_music_xgb_16_fake_friend": ("ai_music/xgb_16_fake_friend.mp3", "AI 생성 BGM - Fake Friend (씁쓸한 단조 일렉 피아노)", 0.0, 0.13),
    "ai_music_xgb_17_rainy_window": ("ai_music/xgb_17_rainy_window.mp3", "AI 생성 BGM - Rainy Window (앰비언트 펠트 피아노 + 빗소리)", 0.0, 0.14),
    # 🎵 『엑스의 고백』 전용 AI 생성 BGM 3차 7곡 (xgb_18 ~ xgb_24 · 2026-12-24 승인·등록)
    "ai_music_xgb_18_court_verdict": ("ai_music/xgb_18_court_verdict.mp3", "AI 생성 BGM - Court Verdict (엄숙한 로우 스트링 + 절제된 단조 피아노)", 0.0, 0.13),
    "ai_music_xgb_19_sudden_twist": ("ai_music/xgb_19_sudden_twist.mp3", "AI 생성 BGM - Sudden Twist (저음 펄스 + 차가운 스타카토 피아노)", 0.0, 0.13),
    "ai_music_xgb_20_silent_burnout": ("ai_music/xgb_20_silent_burnout.mp3", "AI 생성 BGM - Silent Burnout (느린 앰비언트 피아노 + 얇은 패드)", 0.0, 0.14),
    "ai_music_xgb_21_scheme_exposed": ("ai_music/xgb_21_scheme_exposed.mp3", "AI 생성 BGM - Scheme Exposed (절제된 베이스 펄스 + 낮은 피치카토)", 0.0, 0.13),
    "ai_music_xgb_22_ironic_reveal": ("ai_music/xgb_22_ironic_reveal.mp3", "AI 생성 BGM - Ironic Reveal (건조·씁쓸한 단조 피치카토 + 일렉 피아노)", 0.0, 0.13),
    "ai_music_xgb_23_tone_flip": ("ai_music/xgb_23_tone_flip.mp3", "AI 생성 BGM - Tone Flip (로우파이 피아노 -> 차가운 저음 패드 전환)", 0.0, 0.13),
    "ai_music_xgb_24_hollow_aftermath": ("ai_music/xgb_24_hollow_aftermath.mp3", "AI 생성 BGM - Hollow Aftermath (담담·쓸쓸한 어쿠스틱 + 펠트 피아노)", 0.0, 0.14),
    # 🎵 『엑스의 고백』 전용 AI 생성 BGM 4차 1곡 (xgb_25 · 2026-12-26 추가 — 신나는 업비트 팝 펑크 · 장사·대박·활기찬 몽타주)
    "ai_music_xgb_25_upbeat_montage": ("ai_music/xgb_25_upbeat_montage.mp3", "AI 생성 BGM - Upbeat Montage (신나는 업비트 팝 펑크 · 신스 브라스 + 펑키 베이스 + 일렉 기타)", 0.0, 0.12),
    # 🎵 『엑스의 고백』 전용 AI 생성 BGM 4차 2곡 (xgb_26 · 2026-12-26 추가 — 자조·현실 자각·씁쓸한 헛웃음 몽타주 · 드라이 아이러닉)
    "ai_music_xgb_26_ironic_reality_check": ("ai_music/xgb_26_ironic_reality_check.mp3", "AI 생성 BGM - Ironic Reality Check (자조·현실 자각·씁쓸한 헛웃음 몽타주 · 피치카토 현악 + 로즈 피아노 + 업라이트 베이스)", 0.0, 0.10),
    # 🎵 쇼츠용 AI 생성 BGM 3곡 (xgs_01 ~ xgs_03 · 2026-12-24 등록)
    "ai_music_xgs_01_news_pulse": ("ai_music/xgs_01_news_pulse.mp3", "AI 생성 BGM - News Pulse (뉴스·이슈 펄스 일렉트로닉 · 쇼츠)", 0.0, 0.12),
    "ai_music_xgs_02_bright_hook": ("ai_music/xgs_02_bright_hook.mp3", "AI 생성 BGM - Bright Hook (경쾌·어그로 오프닝 팝 · 쇼츠)", 0.0, 0.12),
    "ai_music_xgs_03_quirky_twist": ("ai_music/xgs_03_quirky_twist.mp3", "AI 생성 BGM - Quirky Twist (황당·코믹 피치카토 · 쇼츠)", 0.0, 0.12),
    # 🎵 AI 생성 BGM (케이스 404 · 2026-12-22 등록 · 기존 유지)
    #    롱폼 제작실 「AI 생성 BGM」 탭 선택 시 job bgm.track 으로 이 id 가 온다.
    "ai_music_case404_epic_suspense": ("ai_music/case404_epic_suspense_bgm.mp3", "AI 생성 BGM - Epic Suspense (케이스 404)", 0.0, 0.13),
    "ai_music_case404_trailer_choir": ("ai_music/case404_trailer_choir_bgm.mp3", "AI 생성 BGM - Trailer Choir & BRAAAM (케이스 404)", 0.0, 0.11),
    "ai_music_case404_calm_underscore": ("ai_music/case404_calm_underscore_bgm.mp3", "AI 생성 BGM - Calm Investigation Underscore (케이스 404)", 0.0, 0.14),
    "ai_music_case404_tension_riser": ("ai_music/case404_tension_riser_bgm.mp3", "AI 생성 BGM - Tension Riser Build (케이스 404)", 0.0, 0.12),
    "ai_music_case404_dark_eerie": ("ai_music/case404_dark_eerie_bgm.mp3", "AI 생성 BGM - Dark Eerie Cold Case (케이스 404)", 0.0, 0.13),
    "ai_music_case404_plot_twist": ("ai_music/case404_plot_twist_cut.mp3", "AI 생성 BGM - Plot Twist Reveal (케이스 404)", 0.0, 0.12),
    "ai_music_case404_ending_piano": ("ai_music/case404_ending_piano_bgm.mp3", "AI 생성 BGM - Ending Memorial Piano (케이스 404)", 0.0, 0.14),
    "ai_music_20261230_01_mystery_dark_investigation": ("ai_music/ai_20261230/01_mystery_dark_investigation.mp3", "AI 생성 BGM - Mystery Dark Investigation · 미제 사건 오프닝·수사 다큐 언더스코어 (2026-12-30)", 0.0, 0.13),
    "ai_music_20261230_02_mystery_suspense_tension": ("ai_music/ai_20261230/02_mystery_suspense_tension.mp3", "AI 생성 BGM - Mystery Suspense Tension · 나레이션 밑 긴장 고조·추리 구간 (2026-12-30)", 0.0, 0.13),
    "ai_music_20261230_03_dark_eerie_ambient": ("ai_music/ai_20261230/03_dark_eerie_ambient.mp3", "AI 생성 BGM - Dark Eerie Ambient · 산악·실종·기이한 현장의 미드나잇 분위기 (2026-12-30)", 0.0, 0.13),
    "ai_music_20261230_04_sad_piano_tragedy": ("ai_music/ai_20261230/04_sad_piano_tragedy.mp3", "AI 생성 BGM - Sad Piano Tragedy · 비극 엔딩·추모·여운 (2026-12-30)", 0.0, 0.14),
    "ai_music_20261230_05_warm_nostalgic_story": ("ai_music/ai_20261230/05_warm_nostalgic_story.mp3", "AI 생성 BGM - Warm Nostalgic Story · 잔잔한 회상·일상 사연 (2026-12-30)", 0.0, 0.13),
    "ai_music_20261230_06_comic_slice_of_life": ("ai_music/ai_20261230/06_comic_slice_of_life.mp3", "AI 생성 BGM - Comic Slice of Life · 황당·웃긴 에피소드 언더스코어 (2026-12-30)", 0.0, 0.12),
    "ai_music_20261230_07_bright_hopeful_outro": ("ai_music/ai_20261230/07_bright_hopeful_outro.mp3", "AI 생성 BGM - Bright Hopeful Outro · 밝은 오프닝·아웃트로 (2026-12-30)", 0.0, 0.13),
    "ai_music_20261230_08_dramatic_climax_reveal": ("ai_music/ai_20261230/08_dramatic_climax_reveal.mp3", "AI 생성 BGM - Dramatic Climax Reveal · 반전 공개·클라이맥스 (2026-12-30)", 0.0, 0.12),
}

# 2026-12-24 삭제한 외부 저작권 BGM(브금대통령 11 · lucky7 · YouTube Audio Library · CC0 · 옛 Pixabay) 키 → 신규 AI BGM 키.
#   레거시 잡·기록·저장값이 옛 키를 보내도 렌더가 깨지지 않도록 pick_bgm 이 여기서 자동 치환한다.
#   (롱폼 쪽 차이: lucky7/trendy_* → ai_music_xgb_01_bright_open, singularity → ai_music_xgb_05_reveal_pulse — render_longform 참조)
BGM_LEGACY_ALIASES = {
    # 브금대통령 11곡
    "modern_times": "ai_music_xgb_06_modern_daily",
    "14-modern-times": "ai_music_xgb_06_modern_daily",
    "sunrise": "ai_music_xgb_07_aftermath_dawn",
    "16-sunrise": "ai_music_xgb_07_aftermath_dawn",
    "ready_to_eat": "ai_music_xgs_02_bright_hook",
    "17-ready-to-eat": "ai_music_xgs_02_bright_hook",
    "the_last_message": "ai_music_xgb_02_decline_fade",
    "18-the-last-message": "ai_music_xgb_02_decline_fade",
    "beautiful_chaos": "ai_music_xgs_03_quirky_twist",
    "19-beautiful-chaos": "ai_music_xgs_03_quirky_twist",
    "singularity": "ai_music_xgs_01_news_pulse",
    "20-singularity": "ai_music_xgs_01_news_pulse",
    "nice_try": "ai_music_xgs_03_quirky_twist",
    "31-nice-try": "ai_music_xgs_03_quirky_twist",
    "starry_winter_night_3": "ai_music_xgb_10_dawn_home",
    "32-starry-winter-night-3": "ai_music_xgb_10_dawn_home",
    "little_steps": "ai_music_xgs_03_quirky_twist",
    "33-little-steps": "ai_music_xgs_03_quirky_twist",
    "cutie_trombone": "ai_music_xgs_03_quirky_twist",
    "134-cutie-trombone": "ai_music_xgs_03_quirky_twist",
    "bum_bum": "ai_music_xgs_03_quirky_twist",
    "135-bum-bum": "ai_music_xgs_03_quirky_twist",
    # lucky7 (2026-12-23 Content ID 저작권 주장으로 제거)
    "lucky7": "ai_music_xgs_02_bright_hook",
    "13-lucky7": "ai_music_xgs_02_bright_hook",
    "lucky 7": "ai_music_xgs_02_bright_hook",
    "브금대통령 - lucky 7": "ai_music_xgs_02_bright_hook",
    # 2026-12-21 삭제한 Pixabay 무료 음원 10곡
    "tension_suspense": "ai_music_xgb_03_tension_crack",
    "21-tension-suspense": "ai_music_xgb_03_tension_crack",
    "suspense_tense": "ai_music_xgb_03_tension_crack",
    "22-suspense-tense": "ai_music_xgb_03_tension_crack",
    "comedy_cartoon": "ai_music_xgs_03_quirky_twist",
    "23-comedy-cartoon": "ai_music_xgs_03_quirky_twist",
    "comedy_quirky": "ai_music_xgs_03_quirky_twist",
    "24-comedy-quirky": "ai_music_xgs_03_quirky_twist",
    "emotional_piano": "ai_music_xgb_04_calm_recall",
    "25-emotional-piano": "ai_music_xgb_04_calm_recall",
    "emotional_epic": "ai_music_xgb_07_aftermath_dawn",
    "26-emotional-epic": "ai_music_xgb_07_aftermath_dawn",
    "trendy_upbeat_pop": "ai_music_xgs_02_bright_hook",
    "27-trendy-upbeat-pop": "ai_music_xgs_02_bright_hook",
    "trendy_fashion_house": "ai_music_xgs_02_bright_hook",
    "28-trendy-fashion-house": "ai_music_xgs_02_bright_hook",
    "calm_white_clouds": "ai_music_xgb_04_calm_recall",
    "29-calm-white-clouds": "ai_music_xgb_04_calm_recall",
    "calm_soft_piano": "ai_music_xgb_04_calm_recall",
    "30-calm-soft-piano": "ai_music_xgb_04_calm_recall",
}

# 분위기 → 곡 후보 (전부 AI 생성 오리지널 곡으로 교체 · shorts-bgm-credit.js 와 같은 목록·순서를 유지해야 자동 선곡이 일치한다).
#   2026-12-24: 외부 곡 전면 삭제 → AI BGM 29곡 중 자동 선곡 풀만 사용. detect_mood_key 의 분위기 키 이름은 그대로 둔다.
#   (3차 7곡 xgb_18~24 · 4차 xgb_25~26 은 롱폼 전용 큐라 자동 선곡 풀 BGM_MOODS 는 변경하지 않고 수동 선택용으로만 등록한다)
BGM_MOODS = {
    "tension": ["ai_music_xgb_03_tension_crack", "ai_music_xgb_05_reveal_pulse", "ai_music_xgb_11_contract_trap"],
    "comic": ["ai_music_xgs_03_quirky_twist", "ai_music_xgs_02_bright_hook"],
    "emotional": ["ai_music_xgb_02_decline_fade", "ai_music_xgb_07_aftermath_dawn", "ai_music_xgb_10_dawn_home"],
    "trendy": ["ai_music_xgs_02_bright_hook", "ai_music_xgb_01_bright_open"],
    "calm": ["ai_music_xgb_04_calm_recall", "ai_music_xgb_06_modern_daily", "ai_music_xgb_12_night_office"],
    "food": ["ai_music_xgb_06_modern_daily", "ai_music_xgs_03_quirky_twist"],
    "news": ["ai_music_xgs_01_news_pulse", "ai_music_xgb_05_reveal_pulse"],
    "default": ["ai_music_xgb_02_decline_fade", "ai_music_xgb_10_dawn_home", "ai_music_xgb_06_modern_daily"],
}


def is_sk_channel(channel: str) -> bool:
    return (channel or "").strip().lower() in ("sk", "shortkkatte")


def detect_mood_key(channel: str, script: str) -> str:
    """대본 문장으로 분위기를 고른다(기존 자동 선곡 규칙 유지 + 분위기 확장)."""
    txt = script or ""
    if any(k in txt for k in ("눈물", "감동", "구조", "기적", "울었", "어머니", "강아지")):
        return "emotional"
    if any(k in txt for k in ("음식", "라면", "도시락", "편의점", "먹", "맛")):
        return "food"
    if any(k in txt for k in ("황당", "어이없", "실수", "엉뚱", "코믹", "웃음")):
        return "comic"
    if is_sk_channel(channel) or channel == "rescenews" or any(k in txt for k in ("논란", "충격", "반전", "폭로", "결국", "실제")):
        return "news"
    if any(k in txt for k in ("긴장", "위험", "사고", "경고", "수사")):
        return "tension"
    return "default"


def resolve_bgm_key(name: str) -> str | None:
    """트랙 표기(신규 id·파일명·삭제된 외부 곡 레거시 키) → BGM_TRACKS 키. 못 찾으면 None."""
    raw = str(name or "").strip().lower()
    if not raw:
        return None
    if raw in BGM_TRACKS:
        return raw
    cand = raw.replace("\\", "/").split("/")[-1]
    for suffix in (".mp3", ".wav", ".m4a", ".ogg"):
        if cand.endswith(suffix):
            cand = cand[:-len(suffix)]
    if cand in BGM_TRACKS:
        return cand
    for k, v in BGM_TRACKS.items():
        stem = v[0].split("/")[-1].lower().rsplit(".", 1)[0]
        if cand == stem or cand == k.lower():
            return k
    if cand in BGM_LEGACY_ALIASES:
        return BGM_LEGACY_ALIASES[cand]
    if ("ai_music_" + cand) in BGM_TRACKS:   # xgb_06_modern_daily → ai_music_xgb_06_modern_daily
        return "ai_music_" + cand
    return None


def pick_bgm(bgm_opt: str, channel: str, script: str) -> tuple[Path, str, float, float] | None:
    opt = (bgm_opt or "auto").strip().lower()
    if opt == "none":
        return None
    if opt not in BGM_TRACKS and opt not in BGM_MOODS and opt != "auto":
        resolved = resolve_bgm_key(opt)
        if resolved:
            print(f"[bgm] '{bgm_opt}'은(는) 외부 저작권 BGM 삭제로 옛 키입니다 — '{resolved}'로 자동 치환합니다")
            opt = resolved
    if opt in BGM_TRACKS:
        key = opt
    else:
        pool = BGM_MOODS.get(opt) or BGM_MOODS.get(detect_mood_key(channel, script)) or BGM_MOODS["default"]
        # 같은 대본이면 항상 같은 곡이 나오게 대본 글자 합으로 고정한다
        key = pool[sum(script.encode("utf-8")) % len(pool)] if pool else BGM_DEFAULT_KEY
    fn, label, start_s, vol = BGM_TRACKS[key]
    p = BGM_DIR / fn
    if not p.exists():
        print(f"[bgm] {fn} 파일이 없어 기본 곡으로 대체합니다", file=sys.stderr)
        for alt in (BGM_DEFAULT_KEY, "ai_music_xgb_06_modern_daily", "ai_music_xgb_10_dawn_home"):
            ap = BGM_DIR / BGM_TRACKS[alt][0]
            if ap.exists():
                fn, label, start_s, vol = BGM_TRACKS[alt]
                p = ap
                break
        else:
            return None
    return (p, label, start_s, 0.06 if is_sk_channel(channel) else vol)


def find_sub_font(channel: str) -> str:
    """하단 자막 전용 폰트 — 상단 타이틀(GmarketSansBold)과 결은 맞추되 다른 체.

    한국어: Pretendard-ExtraBold (모던·중후한 무료 오픈 폰트, 상단과 같은 폰트로 보이지 않게 구분)
    일본어: ZenKakuGothicNew-Black (기존 두꺼운 일본어 폰트 유지)
    폰트에 공백 글리프가 없어도 자막은 모두 낱말 단위 렌더(_draw_words)라 □(tofu)가 생기지 않는다.
    """
    if channel == "jp":
        jp = FONT_DIR / "ZenKakuGothicNew-Black.ttf"
        if jp.exists():
            return str(jp)
    for name in ("Pretendard-ExtraBold.otf", "Pretendard-Bold.otf", "NanumSquareRoundEB.ttf",
                 "GmarketSansBold.otf"):
        p = FONT_DIR / name
        if p.exists():
            return str(p)
    for p in (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf",
    ):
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


def trim_silence(wav_path: Path) -> None:
    """TTS 문장 사이 불필요한 무음을 바짝 잘라내어 25초 초압축 템포를 만든다."""
    tmp = wav_path.with_suffix(".trimmed.wav")
    r = subprocess.run([
        "ffmpeg", "-y", "-i", str(wav_path),
        "-af", "silenceremove=start_periods=1:start_duration=0:start_threshold=-42dB:stop_periods=-1:stop_duration=0.16:stop_threshold=-42dB",
        str(tmp),
    ], capture_output=True, text=True)
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 4000:
        tmp.replace(wav_path)
    elif tmp.exists():
        tmp.unlink()


def resolve_cloud_tts_voice(voice: str) -> str | None:
    """Google Cloud TTS(Chirp3-HD) 음성이면 전체 이름을, 아니면 None.

    `ko-KR-Chirp3-HD-Enceladus` 같은 전체 이름과, 01~05편 때 쓰던 짧은 이름 `Enceladus` 를 받는다.
    다른 채널(Puck/Umbriel)은 그대로 Gemini TTS 로 간다.
    """
    v = (voice or "").strip()
    if not v:
        return None
    if "chirp3-hd" in v.lower():
        return v
    if v.lower() == "enceladus":
        return "ko-KR-Chirp3-HD-Enceladus"
    return None


def _load_cloud_tts_sa() -> dict | None:
    """Cloud TTS 서비스 계정 JSON — 환경변수 → 파일 → 드라이브 🔐 백업 순서."""
    raw = (os.environ.get("GOOGLE_TTS_SA_JSON") or "").strip()
    if raw:
        try:
            if raw.startswith("{"):
                return json.loads(raw)
            return json.loads(base64.b64decode(raw).decode("utf-8"))
        except Exception as e:  # pragma: no cover
            print(f"[tts] GOOGLE_TTS_SA_JSON 해석 실패: {e}", file=sys.stderr)
    path = (os.environ.get("GOOGLE_TTS_SA_FILE") or "").strip()
    if path and Path(path).is_file():
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception as e:  # pragma: no cover
            print(f"[tts] GOOGLE_TTS_SA_FILE 해석 실패: {e}", file=sys.stderr)
    fid = (os.environ.get("GOOGLE_TTS_SA_DRIVE_ID") or CLOUD_TTS_SA_DRIVE_ID).strip()
    cached = OUT_DIR / "_work" / "google_tts_sa.json"
    cached.parent.mkdir(parents=True, exist_ok=True)
    try:
        if download_from_drive_oauth(fid, cached, min_bytes=500):
            return json.loads(cached.read_text(encoding="utf-8"))
    except Exception as e:  # pragma: no cover
        print(f"[tts] 드라이브 서비스 계정 키 내려받기 실패: {e}", file=sys.stderr)
    return None


def _cloud_tts_token(sa: dict) -> str:
    """서비스 계정 키로 OAuth 액세스 토큰 발급(RS256 JWT → 구글 토큰 엔드포인트)."""
    try:
        import jwt  # PyJWT — `pip install PyJWT cryptography`
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("PyJWT 가 없어 Cloud TTS 인증을 못 합니다(pip install PyJWT cryptography)") from e
    now = int(time.time())
    claim = {
        "iss": sa["client_email"],
        "scope": "https://www.googleapis.com/auth/cloud-platform",
        "aud": sa["token_uri"],
        "iat": now,
        "exp": now + 3600,
    }
    assertion = jwt.encode(claim, sa["private_key"], algorithm="RS256")
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": assertion,
    }).encode()
    req = urllib.request.Request(sa["token_uri"], data=body, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))["access_token"]


def _cloud_tts_chunks(text: str, limit: int = CLOUD_TTS_MAX_BYTES) -> list[str]:
    """요청 본문 5000바이트 제한에 걸리지 않게 문장 단위로 나누고, 한 문장이 너무 길면 글자로 자른다."""
    text = text.strip()
    if not text:
        return []
    chunks: list[str] = []
    cur = ""
    for sent in re.split(r"(?<=[.!?。！？])\s*", text):
        if not sent:
            continue
        while len(sent.encode("utf-8")) > limit:  # 쉼표도 없는 긴 문장은 글자 수로 강제 분할
            cut = sent.encode("utf-8")[:limit].decode("utf-8", "ignore")
            if not cut:
                cut = sent[: limit // 3]
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(cut)
            sent = sent[len(cut):].lstrip()
        if len((cur + " " + sent).encode("utf-8")) > limit and cur:
            chunks.append(cur)
            cur = sent
        else:
            cur = (cur + " " + sent).strip() if cur else sent
    if cur:
        chunks.append(cur)
    return chunks


def _cloud_tts_pcm(text: str, voice: str, token: str, speaking_rate: float = 1.0) -> bytes:
    lang = voice[:5] if re.match(r"^[a-z]{2}-[A-Z]{2}-", voice) else "ko-KR"
    body = {
        "input": {"text": text},
        "voice": {"languageCode": lang, "name": voice},
        "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": CLOUD_TTS_RATE,
                        "speakingRate": max(0.25, min(4.0, float(speaking_rate or 1.0))),
                        "pitch": 0.0},
    }
    req = urllib.request.Request(
        CLOUD_TTS_ENDPOINT, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return base64.b64decode(data["audioContent"])


def cloud_tts_synthesize(text: str, voice: str, out_wav: Path, trim: bool = True,
                         speaking_rate: float = 1.0) -> None:
    """Google Cloud TTS(Chirp3-HD)로 WAV(24kHz 16bit mono) 합성 — 기존 trim·후처리와 동일하게 연결.

    speaking_rate: 1.0 이 아니면 Cloud TTS 의 speakingRate 로 직접 속도를 바꾼다(피치 유지).
    """
    sa = _load_cloud_tts_sa()
    if not sa:
        raise RuntimeError("Google Cloud TTS 서비스 계정 키가 없습니다(GOOGLE_TTS_SA_JSON/드라이브 백업 확인).")
    token = _cloud_tts_token(sa)
    chunks = _cloud_tts_chunks(text)
    if not chunks:
        raise RuntimeError("Cloud TTS 로 보낼 대본이 비어 있습니다.")
    gap = b"\x00\x00" * int(CLOUD_TTS_RATE * CLOUD_TTS_GAP_S)
    pcm = b""
    for i, chunk in enumerate(chunks, 1):
        piece = _cloud_tts_pcm(chunk, voice, token, speaking_rate=speaking_rate)
        if pcm and piece:
            pcm += gap
        pcm += piece
    if len(pcm) < 2000:
        raise RuntimeError("Cloud TTS 응답에 오디오가 없습니다.")
    out_wav.write_bytes(pcm_to_wav(pcm, CLOUD_TTS_RATE))
    if trim:
        trim_silence(out_wav)
    print(f"[tts] cloud ok ({voice}, {len(chunks)}요청, speed={speaking_rate:.2f}, "
          f"{len(pcm) / 2 / CLOUD_TTS_RATE:.2f}s, {out_wav.stat().st_size} bytes)")


def apply_atempo(wav_path: Path, speed: float) -> bool:
    """피치를 유지한 채 속도만 바꾼다(atempo). 실패하면 원본을 그대로 둔다."""
    speed = float(speed or 1.0)
    if abs(speed - 1.0) < 0.01:
        return True
    tmp = wav_path.with_suffix(".tempo.wav")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_path),
                        "-filter:a", f"atempo={speed:.3f}", str(tmp)],
                       capture_output=True, text=True)
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
        tmp.replace(wav_path)
        print(f"[tts] atempo {speed:.2f} 적용 ({wav_path.stat().st_size} bytes)", file=sys.stderr)
        return True
    if tmp.exists():
        tmp.unlink()
    print(f"[tts] atempo 실패({speed:.2f}): {r.stderr[-200:]}", file=sys.stderr)
    return False


# ── 2026-12-23 v2.2 — Gemini 3.8 TTS 스타일 누수 근본 수정 + 자동 누수 차단 ─────────────
#   · Gemini 3.8 TTS 는 `text` 를 낭독 대본으로만 취급한다 — 스타일 지시문은 part 별
#     `speech_metadata.style` 로 보내야 지시로 반영되고 본문으로 읽히지 않는다(실측 검증).
#   · 2.5 이하 구모델은 예전처럼 text 안에 style+대본을 한 덩어리로 넣는다(지시를 읽지 않는 것 실측 확인).
def tts_model_uses_speech_metadata(model: str) -> bool:
    """gemini-3.8 이상 TTS 모델이면 True (part별 speech_metadata.style 스키마)."""
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", str(model or "").lower())
    if not m or "tts" not in str(model or "").lower():
        return False
    return (int(m.group(1)), int(m.group(2) or 0)) >= TTS_NEW_SCHEMA_MIN


def tts_api_tag(model: str | None = None) -> str:
    """TTS 캐시 키에 넣는 API 방식 태그 — 구 3.8 누수 시절 캐시와 분리한다."""
    return "speech_metadata_v1" if tts_model_uses_speech_metadata(model or TTS_MODEL) else "prompt_v1"


def tts_build_payload(script: str, style: str, voice: str, model: str,
                      temperature: float | None = None) -> dict:
    """Gemini TTS 요청 본문 — 모델 세대에 맞는 스타일 전달 방식을 고른다."""
    if tts_model_uses_speech_metadata(model):
        part: dict = {"text": script.strip()}
        if style:
            part["speech_metadata"] = {"style": style}
        gen_cfg: dict = {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"voice": voice}},
        }
        if temperature is not None:
            try:
                gen_cfg["temperature"] = float(temperature)
            except (TypeError, ValueError):
                pass
        return {"contents": [{"role": "user", "parts": [part]}], "generationConfig": gen_cfg}
    prompt = f"{style}\n\n{script.strip()}"
    gen_cfg = {
        "responseModalities": ["AUDIO"],
        "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
    }
    if temperature is not None:
        try:
            gen_cfg["temperature"] = float(temperature)
        except (TypeError, ValueError):
            pass
    return {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen_cfg}


# ── 자동 누수 차단(이중 안전장치) ─────────────────────────────────────────────
#   ① 생성 직후 길이 이상치(글자수 기대 길이의 1.08배 + 3초 초과) 또는 구 프롬프트 방식+긴 스타일(>=300자)을 의심한다.
#   ② 의심되면 Whisper(Groq whisper-large-v3 → 실패 시 Gemini 오디오 전사)로 받아써서
#      대본 대비 문자 정밀도(char_precision) < 0.75 또는 길이비(len_ratio) > 1.35 면 '스타일 지시문 낭독(누수)' 판정.
#   ③ 누수면 같은 모델·스타일 제거로 1회 재시도 → gemini-3.8-flash-lite-tts 폴백 1회 → 그래도 누수거나 확인
#      불가면 TTS_STYLE_LEAK HARD FAIL(렌더 중단 · 누수 오디오를 최종본으로 쓰지 않는다).
_TTS_GUARD_MIN_CHARS = 12
_TTS_GUARD_CHARS_PER_SEC = 5.5     # 한국어 기대 말속도(공백 포함 글자/초) — 3.8 6.1~6.6 · 2.5 6.8 실측
_TTS_GUARD_SLOW_FACTOR = 1.08
_TTS_GUARD_SLOW_PAD_S = 3.0
_TTS_GUARD_PROMPT_STYLE_RISK_CHARS = 300
_TTS_GUARD_MIN_PRECISION = 0.75
_TTS_GUARD_MAX_LEN_RATIO = 1.35
TTS_LEAK_FALLBACK_MODEL = TTS_LEGACY_MODEL
TTS_LEAK_HARD_FAIL = "TTS_STYLE_LEAK"


def _tts_guard_norm(s: str) -> str:
    return re.sub(r"[^0-9a-z가-힣ぁ-んァ-ヶ一-龯]", "", str(s or "").lower())


def _tts_wav_seconds(path: Path) -> float:
    try:
        import wave
        with wave.open(str(path)) as w:
            return w.getnframes() / max(1, w.getframerate())
    except Exception:  # noqa: BLE001
        try:
            return float(probe_duration(path))
        except Exception:  # noqa: BLE001
            return 0.0


def tts_expected_seconds(script: str, channel: str = "") -> float:
    """대본 글자수로 본 대략적인 기대 재생 길이(초) — 아템포 적용 전 원음 기준."""
    n = len(re.sub(r"\s+", " ", str(script or "").strip()))
    rate = 5.0 if str(channel or "").lower() == "jp" else _TTS_GUARD_CHARS_PER_SEC
    return n / rate if n else 0.0


def tts_leak_metrics(transcript: str, script: str) -> dict:
    """전사문 ↔ 대본 비교 지표 — char_precision(전사 중 대본과 일치한 비율) 이 누수 판정의 핵심."""
    import difflib
    t = _tts_guard_norm(transcript)
    s = _tts_guard_norm(script)
    if not s or not t:
        return {"t_len": len(t), "s_len": len(s), "len_ratio": 0.0,
                "char_precision": 0.0, "seq_ratio": 0.0}
    sm = difflib.SequenceMatcher(None, t, s)
    matched = sum(b.size for b in sm.get_matching_blocks())
    return {"t_len": len(t), "s_len": len(s),
            "len_ratio": round(len(t) / max(1, len(s)), 3),
            "char_precision": round(matched / max(1, len(t)), 3),
            "seq_ratio": round(sm.ratio(), 3)}


def tts_guard_lang(script: str, channel: str = "") -> str:
    """역전사 언어 — 채널이 아니라 대본 문자로 고른다.
    『엑스의 고백』은 channel=jp 여도 한국어 대본이라, 채널만 보면 ja 로 잘못 받아쓴다(2026-12-23 실측)."""
    s = str(script or "")
    if re.search(r"[가-힣]", s):
        return "ko"
    if re.search(r"[ぁ-んァ-ヶ]", s):
        return "ja"
    return "ja" if str(channel or "").lower() == "jp" else "ko"


def _tts_guard_asr(wav_path: Path, lang: str = "ko") -> dict:
    """누수 확인용 역전사 — Groq whisper-large-v3 우선(태블릿 ~/.groq_key 실측 동작). 없으면 Gemini 오디오 전사."""
    try:
        import longform_qc as _lqc  # 같은 폴더 — transcribe_chunk 가 Groq Whisper → Gemini 순서로 시도한다
        d = _lqc.transcribe_chunk(str(wav_path), backend="auto", lang=lang)
        return {"text": str(d.get("text") or ""), "backend": str(d.get("_backend") or "longform_qc")}
    except Exception as e:  # noqa: BLE001
        return {"text": "", "backend": f"unavailable:{type(e).__name__}:{e}"}


def tts_leak_guard(wav_path: Path, script: str, channel: str = "", dur: float | None = None,
                   model: str | None = None, style: str | None = None) -> dict:
    """생성 직후 누수 검사.

    status: ok(통과) / skipped(대본이 너무 짧아 생략) / leak(누수 확인) / unverified(의심되나 확인 불가)
    """
    d = float(dur if dur is not None else _tts_wav_seconds(wav_path))
    n_chars = len(str(script or "").strip())
    exp = tts_expected_seconds(script, channel)
    out: dict = {"dur": round(d, 2), "expected_s": round(exp, 2), "chars": n_chars,
                 "model": model or "", "checked": False, "status": "skipped",
                 "backend": "", "metrics": {}, "reason": ""}
    if not exp or n_chars < _TTS_GUARD_MIN_CHARS:
        out["reason"] = "대본이 너무 짧아 길이 검사 생략"
        return out
    limit = exp * _TTS_GUARD_SLOW_FACTOR + _TTS_GUARD_SLOW_PAD_S
    slow = d > limit
    prompt_style_risk = (not tts_model_uses_speech_metadata(model or TTS_MODEL)) and len(str(style or "")) >= _TTS_GUARD_PROMPT_STYLE_RISK_CHARS
    if not slow and not prompt_style_risk:
        out["status"] = "ok"
        out["reason"] = f"길이 정상({d:.1f}s ≤ {limit:.1f}s)"
        return out
    out["suspicion"] = ("slow" if slow else "") + ("+prompt_style_risk" if prompt_style_risk else "")
    out["checked"] = True
    lang = tts_guard_lang(script, channel)
    out["lang"] = lang
    asr = _tts_guard_asr(wav_path, lang)
    out["backend"] = asr["backend"]
    text = asr["text"].strip()
    if not text:
        out["status"] = "unverified"
        out["reason"] = f"길이/스타일 의심({out['suspicion']}) — Whisper 확인 불가: {asr['backend'][:160]}"
        return out
    m = tts_leak_metrics(text, script)
    out["metrics"] = m
    leak = (m["char_precision"] < _TTS_GUARD_MIN_PRECISION) or (m["len_ratio"] > _TTS_GUARD_MAX_LEN_RATIO)
    out["status"] = "leak" if leak else "ok"
    out["reason"] = ("스타일 지시문 낭독(누수) 의심 — char_precision %.2f · len_ratio %.2f"
                     % (m["char_precision"], m["len_ratio"])) if leak else                     ("길이 의심이나 Whisper 확인 결과 대본만 읽음 — char_precision %.2f" % m["char_precision"])
    return out


def _tts_guard_record(wav_path: Path, rec: dict) -> None:
    """누수 가드 판정을 out 폴더의 tts_leak_guard.json 에 누적 (진단·증빙용, 실패는 무시)."""
    try:
        TTS_GUARD_EVENTS.append(rec)
        p = Path(wav_path).parent / "tts_leak_guard.json"
        old = []
        if p.exists():
            try:
                old = json.loads(p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                old = []
        old.append(rec)
        p.write_text(json.dumps(old[-50:], ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def gemini_tts_keys() -> list[str]:
    """Gemini TTS 키 풀 — GEMINI_TTS_KEYS(쉼표) → 환경변수 GEMINI_TTS_KEY / _N 전체를 동적 스캔 · 중복 제거.

    v2.3.0 (2026-12-29) — 1..30 하드코딩 폐기(tts_tab2.py range(2,20) 누락 사고 재발 방지).
    """
    keys: list[str] = []
    for k in (os.environ.get("GEMINI_TTS_KEYS", "") or "").split(","):
        k = (k or "").strip()
        if k and k not in keys:
            keys.append(k)
    env_keys: dict[int, str] = {}
    for name, val in os.environ.items():
        m = re.match(r"^GEMINI_TTS_KEY(?:_(\d+))?$", str(name or ""))
        if not m:
            continue
        idx = int(m.group(1)) if m.group(1) else 1
        v = (val or "").strip()
        if v:
            env_keys.setdefault(idx, v)
    for idx in sorted(env_keys):
        k = env_keys[idx]
        if k not in keys:
            keys.append(k)
    return keys


def synthesize_tts(script: str, voice: str, channel: str, out_wav: Path, trim: bool = True,
                   style: str | None = None, speaking_rate: float | None = None,
                   gemini_speed: float | None = None, model: str | None = None,
                   temperature: float | None = None, no_style: bool = False) -> str:
    """대본 → WAV. 반환값은 실제로 쓴 엔진(`cloud` | `gemini`).

    style: Gemini TTS 감정·톤 지시문(없으면 채널 기본).
    speaking_rate: Cloud TTS speakingRate(1.10 = 1.1배속, 피치 유지).
    model: Gemini TTS 모델 이름(없으면 TTS_MODEL). 롱폼 확정 TTS 는 gemini-3.8-flash-tts 를 넘긴다.
    gemini_speed: Gemini 로 대체 합성했을 때 사후 atempo 배속(피치 유지).
    temperature: Gemini generationConfig.temperature (블렌드 음색 지침: 1.0).
    """
    # v2.1 (2026-12-23) — TTS 입력 직전에만 아라비아 숫자 → 한글 독음 변환(자막은 호출자가 원문 유지)
    if _tts_numerals_stats is not None and script:
        try:
            _conv_script, _nconv = _tts_numerals_stats(script)
            if _nconv:
                print(f"[tts] 아라비아 숫자 → 한글 독음 변환 {_nconv}건 (TTS 입력 전용)")
                script = _conv_script
        except Exception as _e_num:  # noqa: BLE001
            print(f"[warn] tts_ko_numerals 변환 실패 — 원문 유지: {_e_num}", file=sys.stderr)
    cloud_voice = resolve_cloud_tts_voice(voice)
    if cloud_voice:
        try:
            cloud_tts_synthesize(script, cloud_voice, out_wav, trim=trim,
                                 speaking_rate=speaking_rate or 1.0)
            return "cloud"
        except Exception as e:
            # 렌더가 통째로 막히지 않게 Gemini TTS 같은 이름의 음성으로 대체(로그를 크게 남긴다)
            fallback = cloud_voice.rsplit("-", 1)[-1]
            print(f"[tts] !! Google Cloud TTS 실패 → Gemini TTS '{fallback}' 로 대체 합성: {e}", file=sys.stderr)
            voice = fallback
    # Gemini TTS 무료 키 풀(1~30)을 돌려 쓴다 — 429(한도)·5xx(과부하)·402(선불 소진)·
    # 401/403(키 오류)면 곧바로 다음 키로 넘어간다.
    # GEMINI_TTS_KEYS 에 쉼표로 구분해 넣어도 된다(태블릿·다른 비서가 한 줄로 넘길 때).
    # 2026-12-27 — 풀 10 → 20 확장: GEMINI_TTS_KEY_11..20 = fforleaf 1~10 (중복 키 제거).
    # 2026-12-28 — 풀 20 → 30 확장: GEMINI_TTS_KEY_21..30 = 4forleaf 1~10 (중복 키 제거).
    keys = gemini_tts_keys()
    if not keys:
        raise RuntimeError("GEMINI_TTS_KEY(1~30) 또는 GEMINI_TTS_KEYS 가 하나도 설정되지 않았습니다.")

    if no_style:
        style = ""        # 누수 재시도 ① — 스타일 지시를 아예 보내지 않는다
    elif style:
        pass  # 호출자가 준 감정·톤 지시문을 그대로 쓴다(롱폼 Algenib 슬픔·중저음 등)
    elif is_sk_channel(channel):
        style = "Read in a calm, warm, natural Korean male YouTube Shorts narrator tone at normal speaking speed."
    elif channel == "jp":
        style = "Read in a clear, brisk, engaging Japanese YouTube Shorts narrator tone."
    else:
        style = "Read in a crisp, energetic, confident Korean YouTube Shorts narrator tone. Keep pacing tight and punchy with zero hesitation."

    model_used = str(model or TTS_MODEL).strip() or TTS_MODEL
    # 대본 전체를 1회로 합성할 때(블렌드 음색 등)는 응답이 오래 걸릴 수 있어 글자 수에 따라 늘린다.
    tts_timeout = max(90, min(900, 90 + int(len(script) * 0.15)))

    def _gemini_call_once(script_in: str, style_in: str, model_in: str, temp_in) -> None:
        """Gemini TTS 1회 합성 → out_wav 기록. 성공한 키에서 바로 반환, 전부 실패하면 RuntimeError."""
        payload = json.dumps(tts_build_payload(script_in, style_in or "", voice, model_in, temp_in)).encode("utf-8")
        last_err = None
        for idx, key in enumerate(keys, 1):
            TTS_CALLS.append(f"gemini#{idx} {len(script_in)}자")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_in}:generateContent?key={key}"
            req = urllib.request.Request(url, data=payload, method="POST", headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=tts_timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, dict) and data.get("error"):
                    # HTTP 200 본문에 429 쿼터 오류가 오는 응답이 있다 — 다음 키로 넘긴다
                    _er = data["error"]
                    last_err = RuntimeError(f"HTTP {_er.get('code')} {str(_er.get('message'))[:160]}")
                    print(f"[tts] key #{idx}/{len(keys)} failed: {last_err} → 다음 키", file=sys.stderr)
                    continue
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
                        if trim:
                            trim_silence(out_wav)
                        if gemini_speed:
                            apply_atempo(out_wav, gemini_speed)
                        print(f"[tts] key #{idx} succeeded ({voice}, {out_wav.stat().st_size} bytes)")
                        return
                raise RuntimeError("Gemini TTS 응답에 오디오가 없습니다.")
            except urllib.error.HTTPError as e:
                # 429=한도 초과, 5xx=과부하·서버 오류, 401/403=키 폐기 — 모두 다음 키로 즉시 넘긴다
                last_err = e
                body = ""
                try:
                    body = e.read().decode("utf-8", "ignore")[:300]
                except Exception:
                    pass
                kind = "선불 소진" if e.code == 402 else ("한도·과부하" if (e.code == 429 or e.code >= 500) else "키 오류")
                print(f"[tts] key #{idx}/{len(keys)} failed: HTTP {e.code} ({kind}) → 다음 키 {body}",
                      file=sys.stderr)
            except Exception as e:
                last_err = e
                print(f"[tts] key #{idx}/{len(keys)} failed: {e} → 다음 키", file=sys.stderr)
        raise RuntimeError(f"모든 Gemini TTS 키({len(keys)}개) 실패: {last_err}")

    _gemini_call_once(script, style, model_used, temperature)
    # ── 자동 누수 차단 (v2.2) — 길이 이상치·구 프롬프트 긴 스타일 의심 → Whisper 확인 → 재시도 → HARD FAIL
    guard = tts_leak_guard(out_wav, script, channel, model=model_used, style=style)
    _tts_guard_record(out_wav, {"phase": "primary", "model": model_used, "style_chars": len(style or ""), **guard})
    if guard["status"] == "leak" or guard["status"] == "unverified":
        print(f"[tts][guard] ⚠ {guard['status']} — {guard['reason']} → 재시도 시퀀스 시작", file=sys.stderr)
        attempts: list[tuple[str, str, str, bool]] = [
            ("style_removed", model_used, "", True),
            ("fallback_lite", TTS_LEAK_FALLBACK_MODEL, style or "", False),
        ]
        accepted = False
        last_reason = guard["reason"]
        for tag, mdl, st_in, no_st in attempts:
            if no_st and not style:
                continue                      # 스타일이 없었다면 '스타일 제거' 재시도는 무의미
            if tag == "fallback_lite" and mdl == model_used and no_st:
                continue
            if tag == "fallback_lite" and mdl == model_used and (style or "") == (st_in or ""):
                continue                      # 같은 모델·같은 스타일이면 중복 재시도 금지
            try:
                print(f"[tts][guard] 재시도 {tag}: model={mdl} style={'제거' if no_st else f'{len(st_in)}자'}",
                      file=sys.stderr)
                _gemini_call_once(script, st_in, mdl, temperature)
            except Exception as e:  # noqa: BLE001
                last_reason = f"{tag} 재시도 실패: {type(e).__name__}: {e}"
                print(f"[tts][guard] {last_reason}", file=sys.stderr)
                continue
            g2 = tts_leak_guard(out_wav, script, channel, model=mdl, style=st_in)
            _tts_guard_record(out_wav, {"phase": tag, "model": mdl, "style_chars": len(st_in), **g2})
            if g2["status"] in ("ok", "skipped") or (g2["status"] == "unverified" and no_st):
                # 스타일을 아예 보내지 않은 결과는 지시문 누수 구조 자체가 불가능 — 길이 의심만 남으면 통과
                print(f"[tts][guard] ✅ {tag} 결과 채택 ({g2['status']}) — {g2['reason']}")
                accepted = True
                break
            last_reason = g2["reason"]
            print(f"[tts][guard] ⚠ {tag} 결과도 {g2['status']} — {g2['reason']}", file=sys.stderr)
        if not accepted:
            raise RuntimeError(
                f"{TTS_LEAK_HARD_FAIL}: TTS 스타일 지시문 누수를 차단했습니다 — {last_reason} "
                f"(model={model_used}, script={len(script)}자). 이 오디오는 최종본으로 쓰지 않습니다.")
    return "gemini"


def probe_duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(r.stdout.strip())


def detect_silence_gaps(wav_path: Path, noise_db: int = -38, min_gap: float = 0.08) -> list[tuple[float, float]]:
    """ffmpeg silencedetect 로 무음 구간 [(start, end)] 목록을 얻는다."""
    r = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav_path),
         "-af", f"silencedetect=noise={noise_db}dB:d={min_gap}", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    gaps: list[tuple[float, float]] = []
    cur = None
    for line in (r.stderr or "").splitlines():
        m = re.search(r"silence_start:\s*(-?[0-9.]+)", line)
        if m:
            cur = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end:\s*(-?[0-9.]+)", line)
        if m and cur is not None:
            gaps.append((cur, float(m.group(1))))
            cur = None
    return gaps


def split_by_silence(wav_path: Path, count: int, total: float | None = None,
                     noise_db: int = -38, min_gap: float = 0.08) -> list[tuple[float, float]]:
    """통으로 합성한 나레이션 WAV 를 count 개 구간으로 나눈다.

    경계는 문장 사이 무음의 가운데를 쓴다. 무음이 모자라면(한 호흡으로 읽힌 경우)
    남은 경계는 글자 수 비례 위치로 채운다.
    """
    dur = total if total and total > 0 else probe_duration(wav_path)
    if count <= 1:
        return [(0.0, dur)]
    mids = [(a + b) / 2 for a, b in detect_silence_gaps(wav_path, noise_db=noise_db, min_gap=min_gap)
            if 0.2 < (a + b) / 2 < dur - 0.2]
    picks: list[float] = []
    for k in range(1, count):
        target = dur * k / count
        cand = [m for m in mids if all(abs(m - p) > 0.25 for p in picks)]
        best = min(cand, key=lambda m: abs(m - target)) if cand else None
        picks.append(best if (best is not None and abs(best - target) <= dur * 0.18) else target)
    picks.sort()
    bounds = [0.0]
    for p in picks:                      # 최소 0.3초는 남도록 단조 보정
        bounds.append(max(p, bounds[-1] + 0.3))
    bounds.append(max(dur, bounds[-1] + 0.3))
    return [(bounds[i], bounds[i + 1]) for i in range(count)]


def has_audio_stream(path: Path) -> bool:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    return bool(r.stdout.strip())


def download_from_drive_oauth(file_id: str, dst: Path, min_bytes: int = 10000) -> bool:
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
    return dst.exists() and dst.stat().st_size > min_bytes


# ── 태블릿(샤오신 패드) 다운로드 서버 — 원본 1순위 ──────────────
# 태희님 샤오신 패드 13 Pro(Termux + yt-dlp)가 집 네트워크에서 원본을 받아 mp4 로 넘겨준다.
# GitHub Actions 데이터센터 IP 를 유튜브가 봇으로 막는 문제를 근본적으로 피하는 경로다.
# Cloudflare quick tunnel 이라 주소가 바뀌면 저장소 Secret(TABLET_DL_URL)만 갱신하면 된다.
# 태블릿이 꺼져 있거나 응답이 이상하면 조용히 기존 yt-dlp 경로로 폴백한다.
TABLET_DL_QUALITY = os.environ.get("TABLET_DL_QUALITY", "720").strip() or "720"
TABLET_DL_TIMEOUT = float(os.environ.get("TABLET_DL_TIMEOUT", "240"))
TABLET_DL_MAX_BYTES = int(os.environ.get("TABLET_DL_MAX_MB", "600")) * 1024 * 1024


def tablet_server_ready() -> bool:
    return bool(
        os.environ.get("TABLET_DL_URL", "").strip()
        and os.environ.get("TABLET_DL_TOKEN", "").strip()
    )


def looks_like_mp4(path: Path) -> bool:
    """앞부분 박스가 ftyp/moov/mdat 이면 mp4 로 본다(에러 페이지가 video 로 오는 경우 차단)."""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
        return len(head) >= 12 and head[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"wide")
    except OSError:
        return False


def download_from_tablet(url: str, dst: Path) -> bool:
    """태블릿 서버 /dl 로 먼저 시도. 200 + video/* + 정상 mp4 + 10KB 초과일 때만 성공."""
    if not tablet_server_ready():
        return False
    base = os.environ["TABLET_DL_URL"].strip().rstrip("/")
    query = urllib.parse.urlencode({
        "token": os.environ["TABLET_DL_TOKEN"].strip(),
        "q": TABLET_DL_QUALITY,
        "url": url,
    })
    endpoint = f"{base}/dl?{query}"
    print(f"[source] tablet server 시도: {base}/dl?q={TABLET_DL_QUALITY}&url={url}")
    part = dst.with_name(dst.stem + ".part.mp4")
    try:
        req = urllib.request.Request(endpoint, headers={"User-Agent": "pickle-meeting-room/render"})
        with urllib.request.urlopen(req, timeout=TABLET_DL_TIMEOUT) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if resp.status != 200 or not ctype.startswith("video/"):
                print(
                    f"[source] tablet server 응답 거절 (status={resp.status}, type={ctype or '?'}) — 기존 경로로 폴백",
                    file=sys.stderr,
                )
                return False
            total = 0
            with open(part, "wb") as f:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > TABLET_DL_MAX_BYTES:
                        raise RuntimeError(f"{TABLET_DL_MAX_BYTES // (1024 * 1024)}MB 초과")
                    f.write(chunk)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001 — 본문을 못 읽어도 폴백은 그대로
            pass
        print(f"[source] tablet server 실패 HTTP {e.code} {detail} — 기존 경로로 폴백", file=sys.stderr)
        part.unlink(missing_ok=True)
        return False
    except Exception as e:  # noqa: BLE001 — 태블릿 서버 문제는 렌더링을 막지 않는다
        print(f"[source] tablet server 실패({type(e).__name__}: {e}) — 기존 경로로 폴백", file=sys.stderr)
        part.unlink(missing_ok=True)
        return False

    size = part.stat().st_size if part.exists() else 0
    if size <= 10000 or not looks_like_mp4(part):
        print(f"[source] tablet server 응답이 mp4 가 아님/너무 작음({size} bytes) — 기존 경로로 폴백", file=sys.stderr)
        part.unlink(missing_ok=True)
        return False
    part.replace(dst)
    print(f"[source] tablet server OK ({size} bytes, q={TABLET_DL_QUALITY})")
    return True


# ── 유튜브 다운로드 (yt-dlp 봇 차단 우회 폴백) ──────────────────
# 유튜브는 데이터센터 IP(GitHub Actions)에서 'sign in to confirm you're not a bot'·403 으로
# 막는 경우가 많다. android → ios → tv_embedded → 기본(web) 순서로 player_client 를 바꿔가며
# 1080p 이하 mp4(영상+음성 병합)를 시도하고, 모두 막히면 드라이브 업로드 폴백을 안내한다.
YTDLP_CLIENTS = ("android", "ios", "tv_embedded", "web")
YTDLP_FORMAT = "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b[ext=mp4]/b"
BOT_BLOCK_HINTS = (
    "sign in to confirm",
    "confirm you're not a bot",
    "confirm your age",
    "not a bot",
    "http error 403",
    "403 forbidden",
    "this content isn't available",
    "please sign in",
    "cookies",
)
YOUTUBE_BLOCKED = False
_ytdlp_upgraded = False

DRIVE_FALLBACK_GUIDE = """
============================================================
❌ 유튜브가 이 서버(GitHub Actions)를 봇으로 막았습니다.
   (403 / Sign in to confirm you're not a bot / Please sign in)

   ✔ 해결 방법 — 구글 드라이브 업로드함으로 폴백하세요
     1) 원본 영상을 내려받아 구글 드라이브 '쇼츠 업로드함' 폴더에 올립니다.
        https://drive.google.com/drive/folders/1hrK0h2ZKoFS2iBwsjnesNY4oP519mI08
     2) 쇼츠 제작실의 '📁 드라이브 최신 영상 고르기'에서 그 영상을 고르거나,
        원본 주소 간에 drive:<파일ID> 를 직접 넣습니다.
     3) 다시 '🎬 자동 영상 만들기'를 누르면 드라이브에서 바로 렌더링합니다.
   · 오래 걸리는 우회를 반복하지 않고 바로 이 방법을 쓰는 게 가장 빠릅니다.
============================================================
"""


def maybe_upgrade_ytdlp() -> None:
    """yt-dlp 최신 버전 유지 — 유튜브 쪽 변경을 따라가려면 최신이 가장 중요하다."""
    global _ytdlp_upgraded
    if _ytdlp_upgraded:
        return
    _ytdlp_upgraded = True
    if (os.environ.get("YTDLP_UPGRADE", "1").strip() == "0"):
        return
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "--quiet", "yt-dlp"],
            capture_output=True, text=True, timeout=180,
        )
        if r.returncode == 0:
            print("[yt-dlp] 최신 버전으로 업그레이드 완료")
        else:
            print(f"[yt-dlp] 업그레이드 건너뜀: {r.stderr.strip()[-160:]}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001 — 업그레이드 실패는 렌더링을 막지 않는다
        print(f"[yt-dlp] 업그레이드 실패(무시): {e}", file=sys.stderr)


def looks_bot_blocked(stderr: str) -> bool:
    s = (stderr or "").lower()
    return any(h in s for h in BOT_BLOCK_HINTS)


def download_youtube(url: str, dst: Path) -> bool:
    """player_client 를 바꿔가며 다운로드. 하나도 안 되면 봇 차단인지 돌려준다."""
    global YOUTUBE_BLOCKED
    maybe_upgrade_ytdlp()
    for client in YTDLP_CLIENTS:
        args = ["yt-dlp"]
        if client != "web":
            args += ["--extractor-args", f"youtube:player_client={client}"]
        args += [
            "-f", YTDLP_FORMAT,
            "--merge-output-format", "mp4",
            "--no-playlist", "--no-warnings", "--retries", "3", "--fragment-retries", "3",
            "--socket-timeout", "20",
            "-o", str(dst), url,
        ]
        print(f"[source] YouTube try player_client={client}")
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            print(f"[source] yt-dlp({client}) 시간 초과", file=sys.stderr)
            continue
        if r.returncode == 0 and dst.exists() and dst.stat().st_size > 10000:
            print(f"[source] YouTube OK (player_client={client}, {dst.stat().st_size} bytes)")
            return True
        tail = (r.stderr or "").strip().splitlines()[-3:]
        print(f"[source] yt-dlp({client}) 실패: {' | '.join(tail)[-300:]}", file=sys.stderr)
        if looks_bot_blocked(r.stderr):
            print(f"[source] 봇 차단 응답 감지 (player_client={client})", file=sys.stderr)
    # 모든 클라이언트 실패 — 유튜브 봇 차단으로 본다(다른 소스는 계속 시도한다)
    YOUTUBE_BLOCKED = True
    print(DRIVE_FALLBACK_GUIDE, file=sys.stderr)
    print(DRIVE_FALLBACK_GUIDE)
    return False


def download_one_source(url: str, dst: Path) -> bool:
    if not re.match(r"^(?:drive:|https?://)", url) and Path(url).is_file():
        shutil.copy(url, dst)   # 로컬 시험 렌더용
        return dst.exists() and dst.stat().st_size > 10000
    m = re.match(r"^drive:([A-Za-z0-9_-]{15,})$", url) or re.search(r"(?:drive\.google\.com/file/d/|id=)([A-Za-z0-9_-]{20,})", url)
    if m:
        fid = m.group(1)
        print(f"[source] downloading from Google Drive id={fid}")
        if download_from_drive_oauth(fid, dst):
            return True
        r = subprocess.run(["gdown", f"https://drive.google.com/uc?id={fid}", "-O", str(dst)], capture_output=True)
        return r.returncode == 0 and dst.exists() and dst.stat().st_size > 10000

    # 1순위: 태희님 태블릿 다운로드 서버 (유튜브·X·기타 플랫폼 공통)
    if download_from_tablet(url, dst):
        return True

    if "youtube.com" in url or "youtu.be" in url:
        print(f"[source] downloading YouTube via yt-dlp: {url}")
        return download_youtube(url, dst)

    print(f"[source] downloading direct URL: {url}")
    urllib.request.urlretrieve(url, dst)
    return dst.exists() and dst.stat().st_size > 10000


def download_sources(source_url: str, work_dir: Path, allow_placeholder: bool, duration: float) -> list[Path]:
    """쉼표·줄바꿈·공백으로 구분된 여러 소스 URL을 모두 내려받는다."""
    raw = (source_url or "").strip()
    urls = [u.strip() for u in re.split(r"[\s,]+", raw) if u.strip()]
    out_paths: list[Path] = []
    for i, u in enumerate(urls[:8]):
        dst = work_dir / f"source_{i:02d}.mp4"
        try:
            if download_one_source(u, dst):
                out_paths.append(dst)
        except Exception as e:
            print(f"[source] item #{i} failed ({u}): {e}", file=sys.stderr)

    if out_paths:
        return out_paths

    if not allow_placeholder:
        if YOUTUBE_BLOCKED or (urls and any("youtube.com" in u or "youtu.be" in u for u in urls)):
            raise RuntimeError(
                "유튜브 봇 차단(403/Sign in to confirm)으로 직접 다운로드가 막혔습니다. "
                "구글 드라이브 쇼츠 업로드함에 원본을 올린 뒤 source_url 에 drive:<파일ID> 를 넣어 주세요."
            )
        raise RuntimeError("영상 소스 링크가 없거나 내려받을 수 없습니다.")

    print("[source] generating placeholder clip (test mode)")
    dst = work_dir / "source_00.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1080x1240:rate={FPS}:duration={max(duration, 6.0):.2f}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dst),
    ], check=True)
    return [dst]


def parse_start_time(raw) -> float:
    """시작 시간 입력을 초로 바꿉니다 — 'MM:SS' · 'HH:MM:SS' · '초'(숫자) 모두 허용.
    비었거나 이상한 값이면 0(자동)으로 둔다."""
    s = str(raw or "").strip()
    if not s:
        return 0.0
    s = s.replace("：", ":").replace(" ", "")
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        v = float(s)
    else:
        parts = s.split(":")
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            return 0.0
        if len(nums) == 2:
            v = nums[0] * 60 + nums[1]
        elif len(nums) == 3:
            v = nums[0] * 3600 + nums[1] * 60 + nums[2]
        else:
            return 0.0
    if v < 0 or v > 6 * 3600:
        return 0.0
    return round(v, 3)


# ── ✂️ 컷 구간 · 크롭/확대 · 원본 소리 (2026-12-02) ─────────────────────────────
#   쇼츠 제작실 '편집' 패널이 넘기는 값
#     cuts        [{"start": "0:12", "end": "0:16", "volume": 80}, …] 또는 "0:12-0:16, 0:30-0:35"
#     crop        {"top": 0, "bottom": 18, "left": 0, "right": 0}   (각 0~40 %)
#     zoom        1.0 ~ 1.6 배 (가운데 기준 확대)
#     orig_volume 원본 영상 소리 0(음소거) ~ 100(%)
CUT_RANGE_RE = re.compile(r"^\s*([0-9:.]+)\s*(?:-|~|–|—|→|to|부터)\s*([0-9:.]*)\s*$", re.I)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _time_or_none(raw) -> float | None:
    """'0:12' · '1:02:15' · '12.5' → 초. 비었거나 이상하면 None(자동)."""
    s = str(raw if raw is not None else "").strip().replace("：", ":").replace(" ", "")
    if not s:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        v = float(s)
    else:
        try:
            nums = [float(p) for p in s.split(":")]
        except ValueError:
            return None
        if len(nums) == 2:
            v = nums[0] * 60 + nums[1]
        elif len(nums) == 3:
            v = nums[0] * 3600 + nums[1] * 60 + nums[2]
        else:
            return None
    if v < 0 or v > 6 * 3600:
        return None
    return round(v, 3)


def parse_cuts_arg(raw) -> list[dict]:
    """컷 목록 — dict 리스트 · '시작-끝' 문자열 리스트 · 한 줄 문자열 모두 받는다."""
    if raw is None or raw == "":
        return []
    if isinstance(raw, dict):
        items: list = [raw]
    elif isinstance(raw, list):
        items = raw
    else:
        items = [p for p in re.split(r"[,;\n|]+", str(raw)) if p.strip()]
    out: list[dict] = []
    for it in items:
        crop = None
        zoom = None
        if isinstance(it, dict):
            st = _time_or_none(it.get("start", it.get("from", "")))
            en = _time_or_none(it.get("end", it.get("to", "")))
            vol = it.get("volume", it.get("vol"))
            # v2.3.0 — 컷별 crop(타임라인) · zoom 정식 지원(dict % 또는 [x,y,w,h] 픽셀)
            if isinstance(it.get("crop"), (dict, list, tuple)):
                crop = it.get("crop")
            if it.get("zoom") not in (None, ""):
                zoom = it.get("zoom")
        else:
            m = CUT_RANGE_RE.match(str(it))
            if not m:
                print(f"[cuts] 무시한 구간: {it!r} (예: 0:12-0:16)", file=sys.stderr)
                continue
            st, en = _time_or_none(m.group(1)), _time_or_none(m.group(2))
            vol = None
        if st is None:
            continue
        try:
            vol = None if vol in (None, "") else _clamp(float(vol), 0.0, 100.0)
        except (TypeError, ValueError):
            vol = None
        if en is not None and en <= st + 0.05:
            print(f"[cuts] 끝이 시작보다 빠른 구간을 건너뜁니다: {st:.2f}~{en:.2f}", file=sys.stderr)
            continue
        out.append({"start": round(st, 3), "end": round(en, 3) if en is not None else None, "volume": vol,
                    "crop": crop, "zoom": zoom})
    return out


def parse_crop(raw) -> dict:
    """상/하/좌/우 크롭(%) — 로고·박힌 자막을 잘라내는 값. 각 0~40%."""
    d = raw if isinstance(raw, dict) else {}

    def g(k: str) -> float:
        try:
            return _clamp(float(str(d.get(k, 0) or 0).replace("%", "")), 0.0, 40.0)
        except (TypeError, ValueError):
            return 0.0

    l, r, t, b = g("left"), g("right"), g("top"), g("bottom")
    if l + r > 80:
        r = max(0.0, 80.0 - l)
    if t + b > 80:
        b = max(0.0, 80.0 - t)
    return {"left": round(l, 1), "right": round(r, 1), "top": round(t, 1), "bottom": round(b, 1)}


def parse_zoom(raw) -> float:
    try:
        z = float(str(raw or 1.0).replace("x", "").strip())
    except (TypeError, ValueError):
        z = 1.0
    return round(_clamp(z, 1.0, 2.0), 2)


def parse_volume(raw, default: float = 0.0) -> float:
    """0~100(%) 또는 0~1 배율 → 0~1 배율. 비면 default(기존 렌더처럼 원본 음소거 = 0)."""
    if raw is None or raw == "":
        return default
    try:
        v = float(str(raw).replace("%", "").strip())
    except (TypeError, ValueError):
        return default
    if v > 1.0:
        v = v / 100.0
    return round(_clamp(v, 0.0, 1.0), 3)


def cut_media_filter(media_h: int, crop: dict | None = None, zoom: float = 1.0) -> str:
    """컷 한 구간의 화면 필터 — 크롭(잘라내기) → 확대(cover) 순서.

    크롭은 원본 좌표에서 먼저 잘라내고, 그 다음 확대 배율만큼 키워 1080xmedia_h에
    꽉 채운 뒤 가운데 기준으로 다시 잘라 낸다(원본 비율 유지).
    """
    vf: list[str] = []
    c = crop or {}
    l, r = float(c.get("left", 0)) / 100.0, float(c.get("right", 0)) / 100.0
    t, b = float(c.get("top", 0)) / 100.0, float(c.get("bottom", 0)) / 100.0
    if l or r or t or b:
        vf.append(
            f"crop=w=floor(iw*(1-{l:.4f}-{r:.4f})/2)*2"
            f":h=floor(ih*(1-{t:.4f}-{b:.4f})/2)*2"
            f":x=floor(iw*{l:.4f}/2)*2:y=floor(ih*{t:.4f}/2)*2"
        )
    z = parse_zoom(zoom)
    zw, zh = int(round(W * z / 2) * 2), int(round(media_h * z / 2) * 2)
    vf.append(f"scale={zw}:{zh}:force_original_aspect_ratio=increase,crop={W}:{media_h}")
    vf.append(f"fps={FPS},setsar=1")
    return ",".join(vf)


def find_audio_highlight_start(src_mp4: Path, src_dur: float, target_dur: float) -> float:
    """원본이 target_dur보다 길 때, 무음이 아닌 반응·발화 에너지가 가장 높은 시작 지점(초)을 자동 탐색."""
    if src_dur <= target_dur + 3.0:
        return 0.0
    # 5초 단위로 슬라이딩하면서 ffmpeg volumedetect로 mean_volume 비교 (최대 10개 지점)
    step = max(5.0, (src_dur - target_dur) / 8.0)
    best_t, best_vol = 0.0, -999.0
    t = 0.0
    while t + target_dur <= src_dur + 0.5:
        r = subprocess.run([
            "ffmpeg", "-y", "-ss", f"{t:.2f}", "-t", f"{min(12.0, target_dur):.2f}",
            "-i", str(src_mp4), "-af", "volumedetect", "-f", "null", "-",
        ], capture_output=True, text=True)
        m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", r.stderr)
        if m:
            vol = float(m.group(1))
            if vol > best_vol:
                best_vol = vol
                best_t = t
        t += step
    print(f"[highlight] best_start={best_t:.2f}s (mean_vol={best_vol:.1f}dB, src_dur={src_dur:.2f}s)")
    return best_t


def plan_segments(sources: list[Path], cut_durs: list[float], cuts: list[dict] | None = None,
                  start_at: float = 0.0, extra: float = 0.0) -> tuple[list[dict], bool]:
    """화면에 붙일 구간 계획을 세운다 — (plan, 사용자가 지정한 컷인가?).

    plan 항목: {"src": 소스 번호, "ss": 시작 초, "dt": 길이(초), "volume": 컷별 원본 소리(0~100|None)}
    지정 컷이 있으면 그 구간만 정확히 뽑고, 대본(음성)이 더 길면 같은 컷 목록을 반복해 채운다.
    지정 컷이 없으면 기존처럼 순서대로/하이라이트 기준으로 나눈다(동작 그대로 유지).
    """
    src_durs = [probe_duration(p) for p in sources]
    n_src = len(sources)
    trans_total = sum(cut_durs) + extra

    if cuts:
        base: list[dict] = []
        for i, c in enumerate(cuts):
            s_idx = i % n_src
            sdur = src_durs[s_idx]
            ss = min(max(0.0, float(c["start"])), max(0.0, sdur - 0.30))
            en = c.get("end")
            if en is None:
                en = ss + max(1.5, (trans_total / max(1, len(cuts))) if cut_durs else 3.0)
            dt = min(float(en) - ss, max(0.4, sdur - ss))
            dt = max(0.4, dt)
            if float(en) > sdur + 0.05:
                print(f"[cuts] #{i+1} 끝 {float(en):.2f}s 가 원본 길이 {sdur:.2f}s 를 넘어 잘립니다",
                      file=sys.stderr)
            # 전환(xfade)이 컷 앞머리를 잡아먹지 않게 전환 길이만큼 더 뽑아 둔다
            base.append({"src": s_idx, "ss": round(ss, 3), "dt": round(dt + extra, 3),
                         "volume": c.get("volume"), "crop": c.get("crop"), "zoom": c.get("zoom")})
        plan = [dict(b) for b in base]
        over = extra * max(0, len(plan) - 1)
        net = sum(b["dt"] for b in plan) - over
        reps = 1
        while base and net < trans_total - 0.05 and reps < 12:
            for b in base:
                if net >= trans_total - 0.05:
                    break
                take = min(b["dt"], max(0.4, trans_total - net))
                plan.append({**b, "dt": round(take, 3)})
                net += take
            over = extra * max(0, len(plan) - 1)
            net = sum(b["dt"] for b in plan) - over
            reps += 1
        # 목표(대본)보다 살짝 짧으면 마지막 구간을 조금 늘려 영상이 먼저 끝나지 않게 한다
        if base and net < trans_total - 0.02:
            plan[-1]["dt"] = round(plan[-1]["dt"] + (trans_total - net), 3)
            net = trans_total
        print(f"[cuts] 지정 {len(cuts)}컷 → {len(plan)}구간 (합 {net:.2f}s / 대본 {trans_total:.2f}s)")
        if reps > 1:
            print(f"[cuts] 지정한 컷 합계가 대본보다 짧아 컷 목록을 {reps}회 반복해 채웠습니다")
        return plan, True

    plan = []
    cursors = [0.0] * n_src
    taken = 0.0
    for i, dt in enumerate(cut_durs):
        s_idx = i % n_src
        sdur = src_durs[s_idx]
        seg_dt = dt + extra
        if start_at > 0 and n_src == 1:
            span = max(dt + 0.4, sdur - start_at - 0.2)
            off = (taken + 0.25 * i) % span
            ss = min(start_at + off, max(0.0, sdur - seg_dt - 0.1))
            taken += dt
        elif start_at > 0:
            ss = min(start_at, max(0.0, sdur - seg_dt - 0.1))
        elif n_src == 1 and sdur > sum(cut_durs) * 1.1:
            stride = max(dt + 2.0, (sdur - dt) / max(1, len(cut_durs) - 1))
            ss = min(max(0.0, sdur - seg_dt - 0.2), i * stride)
        else:
            ss = cursors[s_idx]
            if ss + seg_dt > sdur:
                ss = 0.0
            cursors[s_idx] = ss + seg_dt + (2.0 if sdur > seg_dt * 2 else 0.0)
        plan.append({"src": s_idx, "ss": round(ss, 3), "dt": round(seg_dt, 3), "volume": None,
                     "crop": None, "zoom": None})
    return plan, False


def build_multicut_video(sources: list[Path], cut_durs: list[float], media_h: int, out_vid: Path,
                         start_at: float = 0.0, fancy: bool = False, xfade_dur: float = 0.28,
                         cuts: list[dict] | None = None, crop: dict | None = None,
                         zoom: float = 1.0) -> list[dict]:
    """여러 소스/구간을 이어 붙인다(뽑아 쓴 구간 계획을 돌려준다).

    fancy=True 면 컷마다 은은한 줌인/줌아웃 모션 + xfade 전환(줌인·슬라이드·화이트 플래시)을 넣는다.
    구간 길이에 전환 길이를 더해 뽑아 두어 최종 길이가 오디오(TTS)보다 짧아지지 않게 한다.
    cuts 를 주면 그 시작~끝 구간만 정확히 뽑고, crop/zoom 으로 로고·박힌 자막을 잘라낸다.
    """
    n_cuts = len(cut_durs)
    extra = xfade_dur if (fancy and n_cuts > 1) else 0.0
    plan, explicit = plan_segments(sources, cut_durs, cuts=cuts, start_at=start_at, extra=extra)
    # 화이트 플래시·거친 슬라이드는 어색하다는 피드백 → 부드러운 줌/원형/크로스페이드만
    trans = ["zoomin", "circleopen", "smoothleft", "fade", "dissolve"]
    segs: list[Path] = []

    for i, seg in enumerate(plan):
        s_idx, ss, seg_dt = seg["src"], seg["ss"], seg["dt"]
        seg_path = out_vid.parent / f"seg_{i:02d}.mp4"
        _seg_crop = seg.get("crop")
        _seg_zoom = seg.get("zoom")
        z_eff = parse_zoom(_seg_zoom) if _seg_zoom not in (None, "") else zoom
        if isinstance(_seg_crop, (list, tuple)) and len(_seg_crop) == 4:
            # 컷별 픽셀 crop [x,y,w,h] — 타임라인과 같은 규칙
            vf = _timeline_crop_vf(_seg_crop) + cut_media_filter(media_h, None, z_eff)
        elif isinstance(_seg_crop, dict):
            vf = cut_media_filter(media_h, parse_crop(_seg_crop), z_eff)
        else:
            vf = cut_media_filter(media_h, crop, z_eff)
        if fancy:
            nf = max(2, int(seg_dt * FPS))
            z = (f"1.0+0.075*on/{nf}" if i % 2 == 0 else f"1.075-0.075*on/{nf}")
            vf += (f",zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                   f":d=1:s={W}x{media_h}:fps={FPS}")
        subprocess.run([
            "ffmpeg", "-y", "-stream_loop", "-1", "-ss", f"{ss:.3f}", "-i", str(sources[s_idx]),
            "-t", f"{seg_dt:.3f}", "-an",
            "-vf", vf,
            *_seg_vargs(), str(seg_path),
        ], check=True)
        segs.append(seg_path)
        print(f"[cut #{i+1}] src={s_idx} ss={ss:.2f}s dt={seg_dt:.2f}s{' (motion)' if fancy else ''}"
              f"{' (지정 구간)' if explicit else ''}")

    if not segs:
        raise RuntimeError("재생할 컷 구간이 없습니다 — 시작/끝 시간을 확인해 주세요.")

    # 컷 전환 — xfade 체인(실패하면 기존 이어붙이기로 폴백)
    if fancy and len(segs) > 1:
        try:
            inputs: list[str] = []
            for pth in segs:
                inputs += ["-i", str(pth)]
            fc = []
            for i in range(len(segs)):
                fc.append(f"[{i}:v]settb=AVTB,fps={FPS},format=yuv420p[s{i}]")
            prev = "s0"
            cum = plan[0]["dt"]
            for i in range(1, len(segs)):
                off = max(0.0, cum - xfade_dur)
                fc.append(f"[{prev}][s{i}]xfade=transition={trans[(i - 1) % len(trans)]}"
                          f":duration={xfade_dur}:offset={off:.3f}[x{i}]")
                prev = f"x{i}"
                cum = off + plan[i]["dt"]
            subprocess.run([
                "ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", f"[{prev}]",
                *_seg_vargs(),
                "-movflags", "+faststart", str(out_vid),
            ], check=True, capture_output=True)
            print(f"[cuts] xfade transitions applied ({len(segs)-1} cuts)")
            return plan
        except subprocess.CalledProcessError as e:
            print(f"[cuts] xfade failed, falling back to concat: {e.stderr[:200] if e.stderr else e}",
                  file=sys.stderr)

    list_txt = out_vid.parent / "concat.txt"
    list_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in segs), encoding="utf-8")
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_txt),
        "-c", "copy", str(out_vid),
    ], check=True)
    return plan


def build_orig_audio(plan: list[dict], sources: list[Path], base_vol: float, out_wav: Path) -> Path | None:
    """지정 컷의 원본 소리만 이어 붙인 오디오 트랙을 만든다(0%면 만들지 않음).

    컷별 볼륨(cut volume)이 있으면 그 값을, 없으면 전체 원본 볼륨(base_vol)을 쓴다.
    소리에 트랙이 없는 원본은 같은 길이의 무음으로 채워 컷 길이를 맞춘다.
    """
    parts: list[Path] = []
    any_audible = False
    for i, seg in enumerate(plan):
        vol = seg.get("volume")
        vol = base_vol if vol is None else parse_volume(vol, base_vol)
        if vol <= 0.001:
            continue
        src = sources[seg["src"]]
        part = out_wav.parent / f"orig_{i:02d}.wav"
        if has_audio_stream(src):
            cmd = [
                "ffmpeg", "-y", "-ss", f"{seg['ss']:.3f}", "-t", f"{seg['dt']:.3f}", "-i", str(src),
                "-vn", "-af", f"aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={vol:.3f}",
                "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(part),
            ]
        else:
            cmd = [
                "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                "-t", f"{seg['dt']:.3f}", "-c:a", "pcm_s16le", str(part),
            ]
        r = subprocess.run(cmd, capture_output=True)
        if r.returncode == 0 and part.exists():
            parts.append(part)
            any_audible = any_audible or has_audio_stream(src)
        else:
            print(f"[orig] 컷 #{i+1} 원본 소리 추출 실패: {r.stderr[:160] if r.stderr else ''}", file=sys.stderr)
    if not parts or not any_audible:
        return None
    list_txt = out_wav.parent / "orig_concat.txt"
    list_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in parts), encoding="utf-8")
    r = subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_txt),
        "-c:a", "pcm_s16le", str(out_wav),
    ], capture_output=True)
    if r.returncode != 0 or not out_wav.exists():
        print(f"[orig] 원본 소리 합치기 실패: {r.stderr[:200] if r.stderr else ''}", file=sys.stderr)
        return None
    print(f"[orig] 원본 소리 {len(parts)}구간 · 기본 볼륨 {int(base_vol*100)}% → {out_wav.name}")
    return out_wav


def make_top_band(line1: str, line2: str, channel: str, out_png: Path) -> None:
    im = Image.new("RGBA", (W, TOP_H), (0, 0, 0, 255))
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


def make_bottom_band(bot_y: int, out_png: Path, label: str = "") -> None:
    # 하단 띠 — 기본은 깔끔한 검은 띠. label 이 있으면 채널명만 가운데에 넣는다.
    #   2026-12-04 사용자 지시: "하단은 그냥 자막으로 리쎈뉴스 하기로 했잖아"
    #   → 노란 점 등 장식 없이 텍스트만.
    im = Image.new("RGBA", (W, H - bot_y), (0, 0, 0, 255))
    label = (label or "").strip()
    if label:
        f = None
        for cand in (FONT_DIR / "GmarketSansBold.otf", FONT_DIR / "Pretendard-Black.otf"):
            try:
                if cand.exists():
                    f = ImageFont.truetype(str(cand), 46)
                    break
            except OSError:
                continue
        if f is not None:
            d = ImageDraw.Draw(im)
            cy = (H - bot_y) / 2
            d.text((W / 2, cy), label, font=f, fill=(238, 238, 238, 255), anchor="mm")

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
    sents = [p.strip() for p in re.split(r"(?<=[.!?。！？])\s+", (script or "").strip()) if p.strip()]
    if len(sents) >= 3:
        return " ".join(sents[:2]), sents[-1]
    if len(sents) == 2:
        return sents[0], sents[1]
    return (sents[0] if sents else ""), ""


def _sub_font(font_path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(font_path, size)


def _space_px(px: int) -> int:
    return max(6, int(px * 0.26))


def _text_width(text: str, f: ImageFont.FreeTypeFont, px: int) -> float:
    """공백 글리프를 찍지 않고 낱말 폭 + 고정 간격으로 폭을 잰다(폰트에 공백 글리프가 없어도 안전)."""
    words = [w for w in (text or "").split() if w]
    if not words:
        return 0.0
    return sum(f.getlength(w) for w in words) + _space_px(px) * (len(words) - 1)


def _wrap_two(text: str, f: ImageFont.FreeTypeFont, max_w: int, px: int) -> list[str]:
    """폭이 넘을 때만 단어 경계에서 최대 2줄로 — 두 줄 폭이 가장 고른 지점에서 나눈다."""
    text = (text or "").strip()
    if not text:
        return [""]
    if _text_width(text, f, px) <= max_w:
        return [text]
    words = text.split()
    if len(words) < 2:
        return [text]
    best = None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        w = max(_text_width(a, f, px), _text_width(b, f, px))
        if best is None or w < best[0]:
            best = (w, a, b)
    return [best[1], best[2]]


def _draw_words(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    text: str,
    f: ImageFont.FreeTypeFont,
    fill,
    px: int,
    bold: int = 2,
    stroke_width: int = 0,
    stroke_fill=None,
) -> None:
    """낱말 단위로 그린다 — 공백 글리프가 없는 폰트에서도 네모(tofu)가 생기지 않는다."""
    words = [w for w in (text or "").split() if w]
    if not words:
        return
    gap = _space_px(px)
    widths = [f.getlength(w) for w in words]
    total = sum(widths) + gap * (len(words) - 1)
    x = cx - total / 2
    for w, ww in zip(words, widths):
        wcx = x + ww / 2
        offsets = [(0, 0)] if bold <= 0 else [
            (dx, dy) for dx in range(-bold, bold + 1) for dy in range(-bold, bold + 1)
            if dx * dx + dy * dy <= bold * bold
        ]
        for dx, dy in offsets:
            d.text((wcx + dx, cy + dy), w, font=f, fill=fill, anchor="mm",
                   stroke_width=stroke_width, stroke_fill=stroke_fill)
        x += ww + gap




def _chunk_text(p: str, max_chars: int = SUB_MAX_CHARS) -> list[str]:
    """한 문장을 화면 자막 길이(8~14자)로 끊는다 — 어절 경계 우선, 띄어쓰기 없으면 글자 단위."""
    p = (p or "").strip()
    if not p:
        return []
    if len(p) <= max_chars:
        return [p]
    words = p.split()
    if len(words) >= 2:
        out, cur = [], ""
        for w in words:
            cand = (cur + " " + w).strip()
            if len(cand) <= max_chars:
                cur = cand
            else:
                if cur:
                    out.append(cur)
                cur = w
                while len(cur) > max_chars:
                    out.append(cur[:max_chars])
                    cur = cur[max_chars:]
        if cur:
            out.append(cur)
        return out
    return [p[i:i + max_chars] for i in range(0, len(p), max_chars)]


def split_subs(script: str, subs_raw: str) -> list[str]:
    """화면 자막 — 노션 02 규격(각 8~14자)대로 문장을 끊는다."""
    if subs_raw.strip():
        lines = [ln.strip() for ln in subs_raw.splitlines() if ln.strip()]
        if lines:
            out = []
            for ln in lines:
                out.extend(_chunk_text(ln))
            return out
    parts = [p.strip() for p in re.split(r"(?<=[.!?。！？])\s+", script.strip()) if p.strip()]
    out = []
    for p in parts:
        out.extend(_chunk_text(p))
    return out or _chunk_text(script.strip())


def _plain_sub(job: dict) -> bool:
    """박스 없는 글자 자막인가 — sub_style=plain/text/nobox 또는 sub_box=false (2026-12-11 사용자 지시)."""
    raw = str(job.get("sub_style") or "").strip().lower()
    if raw in ("plain", "text", "nobox", "글자"):
        return True
    box = job.get("sub_box")
    return box is not None and str(box).strip().lower() in ("false", "0", "no", "off", "끄기")


def make_subtitle_png(text: str, font_path: str, out_png: Path, style: str = "safe",
                      color: tuple[int, int, int] | None = None) -> None:
    """자막 한 장 — style='safe'(별별해외이슈·ショッと見て·리센뉴스 안전영역) / 'sk'(숏까뜨 v4 하단 띠)
    / 'plain'(박스 없이 흰 글자 + 검은 테두리·그림자)."""
    if style == "sk":
        make_subtitle_png_sk(text, font_path, out_png)
        return
    if style in ("plain", "text", "nobox", "글자"):
        text = (text or "").strip()
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        f68 = _sub_font(font_path, SUB_SAFE_PX1)
        if _text_width(text, f68, SUB_SAFE_PX1) <= SUB_SAFE_MAX_W:
            px, f, lines = SUB_SAFE_PX1, f68, [text]
        else:
            px = SUB_SAFE_PX2
            f = _sub_font(font_path, px)
            lines = _wrap_two(text, f, SUB_SAFE_MAX_W, px)
        while px > 34 and max(_text_width(l, f, px) for l in lines) + 60 > W - 24:
            px -= 2
            f = _sub_font(font_path, px)
            if len(lines) > 1:
                lines = _wrap_two(text, f, SUB_SAFE_MAX_W, px)
        gap = 8
        heights = [int(px * 1.24)] * len(lines)
        block_h = sum(heights) + gap * (len(lines) - 1)
        y = (SUB_SAFE_TOP + SUB_SAFE_BOT - block_h) // 2
        y = max(SUB_BAND_TOP + 10, min(y, H - 12 - block_h))
        yy = y
        for line, h in zip(lines, heights):
            _draw_words(d, W // 2, yy + h // 2, line, f, WHITE + (255,), px, bold=1,
                        stroke_width=5, stroke_fill=(0, 0, 0, 235))
            yy += h + gap
        im.save(out_png)
        return
    text = (text or "").strip()
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # 1줄이면 68px 고정, 920px를 넘으면 54px 2줄
    f68 = _sub_font(font_path, SUB_SAFE_PX1)
    if _text_width(text, f68, SUB_SAFE_PX1) <= SUB_SAFE_MAX_W:
        px, f, lines = SUB_SAFE_PX1, f68, [text]
    else:
        px = SUB_SAFE_PX2
        f = _sub_font(font_path, px)
        lines = _wrap_two(text, f, SUB_SAFE_MAX_W, px)
    # 띄어쓰기 없는 긴 문자열은 안전영역 폭에 맞게 글자 크기를 줄인다
    while px > 34 and max(_text_width(l, f, px) for l in lines) + 60 > W - 24:
        px -= 2
        f = _sub_font(font_path, px)
        if len(lines) > 1:
            lines = _wrap_two(text, f, SUB_SAFE_MAX_W, px)
    gap = 8
    heights = [int(px * 1.24)] * len(lines)
    block_h = sum(heights) + gap * (len(lines) - 1)
    box_h = block_h + 30
    box_w = int(max(_text_width(l, f, px) for l in lines)) + 60
    # 하단 검은 띠 안 중앙 — 띠 밖(중앙 영상 쪽)으로는 절대 올라가지 않게 클램프한다
    y = (SUB_SAFE_TOP + SUB_SAFE_BOT - box_h) // 2
    y = max(SUB_BAND_TOP + 10, min(y, H - 12 - box_h))
    d.rounded_rectangle([(W - box_w) // 2, y, (W + box_w) // 2, y + box_h],
                        radius=20, fill=(0, 0, 0, int(255 * SUB_BOX_ALPHA)))
    yy = y + 15
    for line, h in zip(lines, heights):
        _draw_words(d, W // 2, yy + h // 2, line, f, (color or GOLD) + (255,), px, bold=2)
        yy += h + gap
    im.save(out_png)


def make_subtitle_png_sk(text: str, font_path: str, out_png: Path) -> None:
    """숏까뜨 v4 자막 — 하단 400px 띠, 1줄 y=1592 / 2줄 1560·1668, 74/68/60px, 검은 테두리 5px."""
    text = (text or "").strip()
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    lines = _wrap_two(text, _sub_font(font_path, 60), W - 80, 60)
    if len(lines) > 2:
        lines = lines[:2]
    longest = max(len(l) for l in lines)
    px = 74 if longest <= 11 else (68 if longest <= 14 else 60)
    f = _sub_font(font_path, px)
    ys = [SK_SUB_Y2A, SK_SUB_Y2B] if len(lines) > 1 else [SK_SUB_Y1]
    for line, y in zip(lines, ys):
        _draw_words(d, W // 2, y + int(px * 0.62), line, f, WHITE + (255,), px,
                    bold=0, stroke_width=5, stroke_fill=(0, 0, 0, int(255 * 0.85)))
    im.save(out_png)


def run_sk_render(job: dict, work: Path, fancy: bool = False, layout: str = "classic") -> tuple[Path, Path]:
    """숏까뜨 지침서 v4: 상단 320 / 중단 1200 / 하단 400, 도입 TTS -> 본편(원본 육성 100%, 하이라이트 자동 추출) -> 마무리 TTS (30~45초)."""
    channel = job.get("channel", "sk")
    voice = job.get("voice") or CHANNEL_VOICE.get(channel, "Umbriel")
    script = job["script"]
    top1 = job.get("top_line1", "")
    top2 = job.get("top_line2", "")
    source_url = job.get("source_url", "")
    bgm_opt = job.get("bgm", "auto")
    allow_placeholder = str(job.get("allow_placeholder", "false")).lower() == "true"
    start_at = parse_start_time(job.get("start_time") or os.environ.get("START_TIME", ""))

    media_y, media_h = 320, 1200
    bot_y = 1520
    # 자막 규격은 make_subtitle_png style='sk'(숏까뜨 v4)가 갖고 있다

    intro_txt, outro_txt = split_sk_intro_outro(script)
    intro_wav = work / "intro.wav"
    outro_wav = work / "outro.wav"
    intro_dur = 0.0
    outro_dur = 0.0

    def _cut_wav(src_wav: Path, st: float, en: float, dst: Path) -> None:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{st:.3f}", "-to", f"{en:.3f}",
                        "-i", str(src_wav), "-af", "aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo",
                        "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000", str(dst)], check=True)

    # 도입·마무리도 '한 편 1회 통호출' 원칙(2026-12-05) — 두 문단을 한 번에 읽혀 무음 경계로 나눈다.
    #   무음 경계를 못 찾으면(한 호흡으로 읽힘) 잘못 자르지 않고 기존처럼 2회 호출로 되돌린다.
    used_one_call = False
    if intro_txt and outro_txt:
        both_wav = work / "sk_tts.wav"
        joined = intro_txt.strip()
        if joined and joined[-1] not in ".!?。！？…":
            joined += "."
        joined += "\n\n" + outro_txt.strip()
        synthesize_tts(joined, voice, channel, both_wav, trim=True)
        total = probe_duration(both_wav)
        mids = [(a + b) / 2 for a, b in detect_silence_gaps(both_wav)]
        cand = [m for m in mids if abs(m - total / 2) <= max(0.6, total * 0.25)]
        if cand:
            cut = min(cand, key=lambda m: abs(m - total / 2))
            _cut_wav(both_wav, 0.0, cut, intro_wav)
            _cut_wav(both_wav, cut, total, outro_wav)
            used_one_call = True
            print(f"[tts] 숏까뜨 도입+마무리 1회 통호출 → 무음 경계 {cut:.2f}s 로 분리 "
                  f"(도입 {cut:.2f}s · 마무리 {total - cut:.2f}s)")
        else:
            print("[tts] 도입·마무리 무음 경계를 못 찾아 2회 호출로 분리 합성", file=sys.stderr)

    if intro_txt and not used_one_call:
        synthesize_tts(intro_txt, voice, channel, intro_wav, trim=True)
    if outro_txt and not used_one_call:
        synthesize_tts(outro_txt, voice, channel, outro_wav, trim=True)
    if intro_txt:
        intro_dur = probe_duration(intro_wav)
    if outro_txt:
        outro_dur = probe_duration(outro_wav)

    sources = download_sources(source_url, work, allow_placeholder, 30.0)
    src_mp4 = sources[0]
    src_dur = probe_duration(src_mp4)
    src_has_audio = has_audio_stream(src_mp4)

    max_main = max(15.0, 44.0 - intro_dur - outro_dur)
    main_dur = min(src_dur, max_main)
    total_dur = intro_dur + main_dur + outro_dur
    if start_at > 0:
        # 사용자가 시작 시간을 지정한 경우: 자동 하이라이트 탐색보다 그 지점을 우선한다
        hl_start = min(start_at, max(0.0, src_dur - main_dur - 0.2))
        print(f"[sk] start_time={start_at:.2f}s 지정 → hl_start={hl_start:.2f}s")
    else:
        hl_start = find_audio_highlight_start(src_mp4, src_dur, main_dur) if src_has_audio else 0.0
    print(f"[sk] intro={intro_dur:.2f}s main={main_dur:.2f}s(start={hl_start:.2f}s,src={src_dur:.2f}s) outro={outro_dur:.2f}s total={total_dur:.2f}s audio={src_has_audio}")

    bgm_pick = pick_bgm(bgm_opt, channel, script)
    if bgm_pick:
        print(f"[bgm] selected {bgm_pick[1]} (start={bgm_pick[2]}s, vol={bgm_pick[3]})")

    top_png = work / "top.png"
    bot_png = work / "bot.png"
    if fancy:
        FX.make_top_band(top1, top2, channel, find_top_font(channel), top_png)
        FX.make_bottom_band(bot_y, bot_png)
    else:
        make_top_band(top1, top2, channel, top_png)
        make_bottom_band(bot_y, bot_png)

    subs = split_subs(script, job.get("subs", ""))
    sub_font = find_sub_font(channel)
    ul_on = _ul_on(job)     # ✒️ 밑줄 자막이면 자막 PNG 대신 자막 레이어 mov 하나로 얹는다
    weights = [max(1, len(s)) for s in subs]
    total_w = sum(weights)
    sub_files = []
    spans = []
    t = 0.0
    for idx, (txt, w) in enumerate(zip(subs, weights)):
        dt = total_dur * (w / total_w)
        sp = None
        if not fancy and not ul_on:
            sp = work / f"sub_{idx:02d}.png"
            make_subtitle_png(txt, sub_font, sp, "sk")
        sub_files.append((sp, t, t + dt))
        spans.append((txt, t, t + dt))
        t += dt

    # 긴 원본 영상이나 일부 손상된 패킷이 있는 MP4에서도 끊기지 않도록 ignore_err + discardcorrupt 적용
    hl_clip = work / "hl_clip.mp4"
    extract_ok = False
    for try_ss in (hl_start, 0.0):
        r = subprocess.run([
            "ffmpeg", "-y", "-err_detect", "ignore_err", "-fflags", "+genpts+discardcorrupt",
            "-ss", f"{try_ss:.3f}", "-i", str(src_mp4),
            "-t", f"{min(src_dur - try_ss, total_dur + 2.0):.3f}",
            *_seg_vargs(),
            *(["-c:a", "aac", "-b:a", "192k", "-ar", "48000"] if src_has_audio else ["-an"]),
            str(hl_clip),
        ], capture_output=True, text=True)
        if r.returncode == 0 and hl_clip.exists() and hl_clip.stat().st_size > 10000:
            extract_ok = True
            break
        print(f"[sk] extract failed at ss={try_ss:.2f}s, retrying fallback...", file=sys.stderr)
    if not extract_ok:
        # 최후 수단: 재인코딩 없이 출력 길이 제한 없이 에러 무시 추출
        subprocess.run([
            "ffmpeg", "-y", "-err_detect", "ignore_err", "-fflags", "+genpts+discardcorrupt",
            "-i", str(src_mp4), "-t", f"{min(src_dur, total_dur + 2.0):.3f}",
            *_seg_vargs(),
            *(["-c:a", "aac", "-b:a", "192k", "-ar", "48000"] if src_has_audio else ["-an"]),
            str(hl_clip),
        ], check=True)

    # 2026-12-03 — 3단 프리셋(idol/gauge/hook/cine_3tier)을 이름으로 고른 경우만
    #   3단 디자인 경로(_render_sk_3tier)로 간다. layout 값만으로는 클래식 고정 유지.
    if layout == "3tier" and TH is not None:
        parts, parts_why = _theme_parts(job, subs[0] if subs else "")
        if not parts.is_empty():
            print(f"[theme] {parts} ({parts_why}) · 3단 프리셋")
            return _render_sk_3tier(job, work, channel, hl_clip, total_dur, intro_wav, intro_dur,
                                    outro_wav, outro_dur, src_has_audio, spans, subs, bgm_pick, main_dur)
    if fancy:
        return _render_sk_fancy(job, work, channel, hl_clip, total_dur, media_y, media_h, bot_y,
                                intro_wav, intro_dur, outro_wav, outro_dur, src_has_audio,
                                spans, sub_font, bgm_pick, main_dur)

    inputs = ["-stream_loop", "-1", "-i", str(hl_clip), "-i", str(top_png), "-i", str(bot_png)]
    next_idx = 3
    outro_ov = build_outro_overlay(total_dur, channel, work, bot_y, "outro")
    outro_ov_idx = None
    if outro_ov is not None:
        outro_ov_idx = next_idx
        inputs.extend(["-i", str(outro_ov[0])])
        next_idx += 1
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

    ul_mov = None
    if ul_on:
        ul_mov = UL.caption_layer(job, UL.items_from_spans(job, spans), total_dur,
                                  work / "ul_subs.mov", band_top=bot_y, band_bottom=H)
    sub_start_idx = next_idx
    if ul_mov is not None:
        inputs.extend(["-i", str(ul_mov[0])])
        next_idx += 1
    else:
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
    if ul_mov is not None:
        fc.append(f"[{prev}][{sub_start_idx}:v]overlay=0:{ul_mov[1]}:eof_action=pass[vul]")
        prev = "vul"
    else:
        for i, (_, st, en) in enumerate(sub_files):
            inp_idx = sub_start_idx + i
            nxt = f"vs{i}"
            fc.append(f"[{prev}][{inp_idx}:v]overlay=0:0:enable='between(t,{st:.3f},{en:.3f})'[{nxt}]")
            prev = nxt

    # 마지막 1.5초 구독·좋아요 아웃트로 (일반 모드에서도 항상 붙는다)
    if outro_ov_idx is not None:
        prev = _overlay_outro(fc, prev, outro_ov_idx, outro_ov[1])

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
        fc.append(f"[0:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,volume='{vol_expr}':eval=frame[srca]")
        audio_parts.append("[srca]")
    else:
        fc.append(f"anullsrc=r=48000:cl=stereo:d={total_dur:.3f}[sila]")
        audio_parts.append("[sila]")

    if intro_idx is not None:
        fc.append(f"[{intro_idx}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo[inta]")
        audio_parts.append("[inta]")
    if outro_idx is not None:
        delay_ms = int((intro_dur + main_dur) * 1000)
        fc.append(f"[{outro_idx}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,adelay={delay_ms}|{delay_ms}[outa]")
        audio_parts.append("[outa]")
    if bgm_idx is not None:
        fc.append(f"[{bgm_idx}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={bgm_pick[3]}[bgma]")
        audio_parts.append("[bgma]")

    fc.append(f"{''.join(audio_parts)}amix=inputs={len(audio_parts)}:duration=first:normalize=0," + _fixed_gain_chain() + "[aout]")

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"

    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", ";".join(fc),
        "-map", f"[{prev}]", "-map", "[aout]",
        *_enc_vargs(),
        *_enc_aargs(),
        "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ]
    subprocess.run(cmd, check=True)
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(2.0, total_dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    return out_mp4, out_thumb


def _sk_audio_graph(fc: list[str], src_has_audio: bool, intro_idx: int | None, intro_dur: float,
                    outro_idx: int | None, outro_dur: float, main_dur: float, total_dur: float,
                    bgm_idx: int | None, bgm_pick) -> str:
    """숏까뜨 오디오 — 원본 육성(도입·마무리 구간 12%) + 도입/마무리 TTS + BGM 덕킹.

    (2026-12-04 폐기) 합성 효과음(sfx) 트랙은 사용자 지시로 엔진 전체에서 제거했다.
    """
    voice_parts: list[str] = []
    if src_has_audio:
        if intro_dur > 0 and outro_dur > 0:
            vol_expr = f"if(lt(t,{intro_dur:.3f})+gt(t,{intro_dur + main_dur:.3f}),0.12,1.0)"
        elif intro_dur > 0:
            vol_expr = f"if(lt(t,{intro_dur:.3f}),0.12,1.0)"
        elif outro_dur > 0:
            vol_expr = f"if(gt(t,{main_dur:.3f}),0.12,1.0)"
        else:
            vol_expr = "1.0"
        fc.append(f"[0:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,volume='{vol_expr}':eval=frame[srca]")
        voice_parts.append("[srca]")
    else:
        fc.append(f"anullsrc=r=48000:cl=stereo:d={total_dur:.3f}[sila]")
        voice_parts.append("[sila]")
    if intro_idx is not None:
        fc.append(f"[{intro_idx}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo[inta]")
        voice_parts.append("[inta]")
    if outro_idx is not None:
        delay_ms = int((intro_dur + main_dur) * 1000)
        fc.append(f"[{outro_idx}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,adelay={delay_ms}|{delay_ms}[outa]")
        voice_parts.append("[outa]")

    fc.append(f"{''.join(voice_parts)}amix=inputs={len(voice_parts)}:duration=longest"
              f":dropout_transition=2:normalize=0[voiceraw]")
    mix_parts: list[str] = []
    if bgm_idx is not None:
        fc.append("[voiceraw]asplit=2[voice][key]")
        fc.append(f"[{bgm_idx}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={bgm_pick[3]}[bgmr]")
        fc.append("[bgmr][key]sidechaincompress=threshold=0.02:ratio=7:attack=15:release=320:makeup=1[bgmd]")
        mix_parts += ["[voice]", "[bgmd]"]
    else:
        fc.append("[voiceraw]anull[voice]")
        mix_parts.append("[voice]")
    fc.append(f"{''.join(mix_parts)}amix=inputs={len(mix_parts)}:duration=first:normalize=0," + _fixed_gain_chain() + "[aout]")
    return "[aout]"


def _render_sk_3tier(job: dict, work: Path, channel: str, hl_clip: Path, total_dur: float,
                     intro_wav: Path, intro_dur: float, outro_wav: Path, outro_dur: float,
                     src_has_audio: bool, spans: list[tuple[str, float, float]], subs: list[str],
                     bgm_pick, main_dur: float) -> tuple[Path, Path]:
    """숏까뜨 3단 + 테마 — v4 구도(320/1200/400)를 지키고 밴드만 테마 룩으로 칠한다."""
    parts, _spec, _why, top_png, band_png, stat_png, stat_img = _tier3_assets(job, work, channel, subs)
    ul_on = _ul_on(job)     # ✒️ 밑줄 자막이면 밴드 안 기본 자막 대신 자막 레이어를 얹는다
    cap_items = [] if ul_on else _tier3_captions(job, work, channel, parts, spans)
    stat_xy = (0, 0)
    if stat_img is not None:
        cap_y = cap_items[0][3] if cap_items else None
        try:
            stat_xy = TH.preset_stat_xy(parts.stat, stat_img, _spec, cap_y)
        except Exception:
            stat_xy = TH.tier_stat_xy(stat_img, job.get("stat_pos") or "tl")
    outro = build_outro_overlay(total_dur, channel, work, TH.TIER_SUB_TOP, "outro")

    still = ["-loop", "1", "-framerate", str(FPS), "-t", f"{total_dur:.3f}", "-i"]
    inputs = ["-stream_loop", "-1", "-i", str(hl_clip), *still, str(top_png), *still, str(band_png)]
    idx: dict = {"top": 1, "band": 2}
    n_in = 3
    if stat_png is not None:
        idx["stat"] = n_in
        inputs += [*still, str(stat_png)]
        n_in += 1
    idx["cap0"] = n_in
    for p, _, _, _ in cap_items:
        inputs += ["-i", str(p)]
        n_in += 1
    ul_idx = None
    if ul_on:
        ul_mov = UL.caption_layer(job, UL.items_from_spans(job, spans), total_dur,
                                  work / "ul_subs.mov", band_top=TH.TIER_SUB_TOP,
                                  band_bottom=H)
        if ul_mov is not None:
            ul_idx = n_in
            inputs += ["-i", str(ul_mov[0])]
            n_in += 1
    outro_idx = None
    if outro is not None:
        outro_idx = n_in
        inputs += ["-i", str(outro[0])]
        n_in += 1
    intro_idx = None
    if intro_dur > 0:
        intro_idx = n_in
        inputs += ["-i", str(intro_wav)]
        n_in += 1
    outro_a_idx = None
    if outro_dur > 0:
        outro_a_idx = n_in
        inputs += ["-i", str(outro_wav)]
        n_in += 1
    bgm_idx = None
    if bgm_pick:
        bgm_idx = n_in
        inputs += ["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])]

    fc, vout = _tier3_video_graph(total_dur, TH.TIER_MEDIA_H, idx, cap_items, stat_xy,
                                  outro_idx, outro[1] if outro else 0, zoom=True,
                                  top_fade=0.0 if _is_preset_parts(parts) else 0.30,
                                  ul_idx=ul_idx, ul_y=TH.TIER_SUB_TOP)
    aout = _sk_audio_graph(fc, src_has_audio, intro_idx, intro_dur, outro_a_idx, outro_dur,
                           main_dur, total_dur, bgm_idx, bgm_pick)

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"
    subprocess.run([
        "ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc),
        "-map", f"[{vout}]", "-map", aout,
        *_enc_vargs(),
        *_enc_aargs(),
        "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ], check=True)
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(2.0, total_dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    print(f"[theme] {parts} 3단 적용 (sk · top 320 · video 320~{TH.TIER_SUB_TOP} · sub 400)")
    return out_mp4, out_thumb


def _render_sk_fancy(job: dict, work: Path, channel: str, hl_clip: Path, total_dur: float,
                     media_y: int, media_h: int, bot_y: int, intro_wav: Path, intro_dur: float,
                     outro_wav: Path, outro_dur: float, src_has_audio: bool,
                     spans: list[tuple[str, float, float]], sub_font: str, bgm_pick,
                     main_dur: float) -> tuple[Path, Path]:
    """숏까뜨 fancy 합성 — v4 규격(320/1200/400)을 유지한 채 모션·배지·아웃트로·덕킹."""
    top_png = work / "top.png"
    bot_png = work / "bot.png"
    if _ul_on(job):        # ✒️ 밑줄 자막 — 자막 레이어만 교체
        subs_mov = UL.caption_layer(job, UL.items_from_spans(job, spans), total_dur,
                                    work / "ul_subs.mov", band_top=bot_y,
                                    band_bottom=H)[0]
    else:
        subs_mov = FX.render_subtitle_overlay(
            spans, sub_font, total_dur, work / "subs.mov", style="sk", band_top=bot_y,
            band_h=H - bot_y, sk_pos=(SK_SUB_Y1, SK_SUB_Y2A, SK_SUB_Y2B), sk_px=(74, 68, 60),
            channel=channel)
    badge_mov = FX.render_badge_overlay(
        spans, find_top_font(channel), total_dur, work / "badges.mov", y0=media_y, band_h=300,
        channel=channel)
    outro_y = bot_y - 260
    outro_mov = FX.render_outro_overlay(total_dur, find_top_font(channel), channel,
                                        work / "outro.mov", y0=outro_y, band_h=260)
    stat_png, stat_xy = _center_stat_asset(job, work, channel, spans[0][0] if spans else "",
                                           media_y, media_h)

    inputs = [
        "-stream_loop", "-1", "-i", str(hl_clip),
        "-loop", "1", "-framerate", str(FPS), "-t", f"{total_dur:.3f}", "-i", str(top_png),
        "-i", str(bot_png),
        "-i", str(subs_mov),
        "-i", str(badge_mov),
        "-i", str(outro_mov),
    ]
    next_idx = 6
    intro_idx = None
    outro_idx = None
    if intro_dur > 0:
        intro_idx = next_idx
        inputs += ["-i", str(intro_wav)]
        next_idx += 1
    if outro_dur > 0:
        outro_idx = next_idx
        inputs += ["-i", str(outro_wav)]
        next_idx += 1
    bgm_idx = None
    if bgm_pick:
        bgm_idx = next_idx
        inputs += ["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])]
        next_idx += 1
    stat_i = None
    if stat_png is not None:
        stat_i = next_idx
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total_dur:.3f}", "-i", str(stat_png)]
        next_idx += 1

    fc, vout = _fancy_overlay_graph(media_y, bot_y, 1, 2, 3, 4, 5, outro_y, total_dur,
                                    media_h, media_zoom=True, stat_i=stat_i, stat_xy=stat_xy,
                                    stat_until=(total_dur - 1.5) if stat_i is not None else None)

    aout = _sk_audio_graph(fc, src_has_audio, intro_idx, intro_dur, outro_idx, outro_dur,
                           main_dur, total_dur, bgm_idx, bgm_pick)

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"
    subprocess.run([
        "ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc),
        "-map", f"[{vout}]", "-map", "[aout]",
        *_enc_vargs(),
        *_enc_aargs(),
        "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ], check=True)
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(2.0, total_dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    print("[fx] fancy preset applied (sk · subs motion · badges · outro · ducking)")
    return out_mp4, out_thumb


def _fx_enabled(job: dict) -> bool:
    """fx 프리셋 — 기본 fancy(화려한 모션·그래픽). normal/off 면 기존 렌더."""
    val = str(job.get("fx", os.environ.get("SHORTS_FX", "fancy"))).strip().lower()
    return FX is not None and val not in ("normal", "off", "none", "0", "false", "simple")


# ── 🎨 디자인 테마 (2026-12-03) ───────────────────────────────────────────
#   news(방송 뉴스형) · glass(모던 글래스) · coral(에디토리얼) · mint(민트 알약)
#   · job["theme"] = auto | mix | mint | coral | glass | news | classic
#   · classic 은 예전 3단 배치(상단 제목+중앙 영상+하단 검은 띠) 그대로.
#   · 부위별 지정: job["stat_theme"] (배지 룩) · job["title_theme"]·job["caption_theme"]
#
#   ⚠️ 2026-12-03 사용자 확정 — 상·하단 띠는 **언제나 클래식 검은 띠**다.
#     "위아래는 디자인 안 통하게 원래 우리 하는 것처럼, 가운데만 편집 기능 예쁘게"
#     · layout·theme 을 무엇으로 주더라도 풀블리드·테마 그래픽 밴드로 바뀌지 않는다.
#     · 테마는 **가운데 영상 안 숫자 배지 룩**에만 쓴다(stat_theme · stat_pos).
#     · title_theme·caption_theme 은 받아도 무시한다(밴드는 클래식 고정).
#   · 테마 밴드/풀블리드 함수(shorts_theme.render_top_band·render_main_overlay 등)는
#     지우지 않고 실험용으로 남긴다 — 엔진 진입점에서는 호출하지 않는다.
THEME_DEFAULT = os.environ.get("SHORTS_THEME", "classic")
THEME_CHANNEL_LABEL = {"kr": "별별해외이슈", "jp": "ショッと見て", "sk": "숏까뜨",
                       "shortkkatte": "숏까뜨", "rescenews": "리센뉴스"}


# ── 🎞️ 3단 + 테마 모드 (2026-12-03, 엔진 진입점에서 제외) ────────────
#   한때 job["layout"]="3tier" 로 상·하단 밴드를 테마 그래픽으로 칠했으나,
#   사용자 확정("위아래는 원래 우리 것 그대로, 가운데만") 후 엔진은 클래식 고정이다.
#   아래 TIER3_LAYOUTS·_render_main_3tier·_render_sk_3tier·shorts_theme 밴드 함수는
#   지우지 않고 실험/미리보기용으로만 남긴다 — 어떤 job 으로도 자동 진입하지 않는다.
#   배지 자리: job["stat_pos"] = tl(기본) · bl · tr · br · tc · bc — 영상 안쪽에만 놓인다.
TIER3_LAYOUTS = ("3tier", "3-tier", "tier3", "triple", "3단")


def _layout_mode(job: dict) -> str:
    """밴드 레이아웃 — 기본은 **클래스 3단 고정**(2026-12-03 사용자 확정).

    layout("full"·"3tier"·"3단" …)만으로는 바뀌지 않는다. 다만 3단 프리셋
    (idol_3tier·gauge_3tier·hook_3tier·cine_3tier)을 이름으로 고르면 그 프리셋의
    상·하단 띠 디자인을 쓰기 위해 "3tier" 를 돌려준다.
    """
    if _preset_key(job, quiet=True):
        return "3tier"
    raw = str(job.get("layout") or os.environ.get("SHORTS_LAYOUT", "")).strip().lower()
    if raw and raw not in ("classic", "band", "3band", "기본"):
        print(f"[layout] layout={raw!r} 요청 — 밴드는 클래식 3단 고정, 가운데 액션만 적용")
    return "classic"


def _is_preset_parts(parts) -> bool:
    """Parts 가 3단 프리셋인가 — 상단 띠 페이드인을 끕지 판단한다."""
    t = str(getattr(parts, "title", parts)).strip().lower()
    return t in getattr(TH, "PRESET_META", {}) if TH is not None else False


def _preset_key(job: dict, quiet: bool = False) -> str:
    """job 의 theme/preset → 3단 프리셋 키(없으면 "").

    · theme="idol_3tier" 처럼 이름으로 고른 경우
    · theme="auto3tier" → 제목·대본 키워드로 4종 중 하나(pick_preset_auto)
    · 그 밖(mint·news·auto·classic …)은 프리셋 아님
    """
    if TH is None or not hasattr(TH, "resolve_preset"):
        return ""
    raw = job.get("preset") or job.get("theme")
    if raw in (None, ""):
        raw = THEME_DEFAULT
    text = " ".join(str(job.get(k) or "") for k in (
        "title", "top_line1", "top_line2", "topic", "category", "script", "tag", "caption"))
    try:
        key, why = TH.resolve_preset(raw, text, str(job.get("channel") or ""))
    except Exception as e:
        print(f"[preset] 해석 실패({raw!r}) — 클래식으로 진행: {e}", file=sys.stderr)
        return ""
    if key and not quiet:
        print(f"[preset] {key} ({why})")
    return key

def _theme_resolve(job: dict, caption: str = "") -> tuple[str, str]:
    """job 의 theme 값을 (테마, 이유)로. auto면 분위기로 고른다."""
    if TH is None:
        return "classic", "shorts_theme 없음"
    raw = job.get("theme")
    if raw in (None, ""):
        raw = THEME_DEFAULT
    text = " ".join(str(job.get(k) or "") for k in ("title", "top_line1", "top_line2", "topic",
                                                     "category", "script", "tag")) + " " + caption
    return TH.resolve_theme(raw, title=text, channel=str(job.get("channel") or ""))


def _theme_parts(job: dict, caption: str = ""):
    """job 의 theme + 부위별 지정(title_theme·stat_theme·caption_theme) → (Parts, 이유).

    · theme="mint" 하나만 주면 예전처럼 세 부위 모두 민트 (하위호환)
    · theme="mix" → 뉴스 제목 + 민트 배지 + 글래스 자막
    · 부위별 지정이 있으면 그 부위만 바뀌고, 없으면 theme 을 따른다.
    """
    if TH is None:
        return "classic", "shorts_theme 없음"
    raw = job.get("theme")
    if raw in (None, ""):
        raw = THEME_DEFAULT
    text = " ".join(str(job.get(k) or "") for k in ("title", "top_line1", "top_line2", "topic",
                                                     "category", "script", "tag")) + " " + caption
    spec = _theme_spec(job, caption)
    title_len = len((str(spec.get("title1") or "") + str(spec.get("title2") or "")).replace(" ", ""))
    cap_len = len(str(caption or spec.get("caption") or "").replace(" ", ""))
    # ⚠️ job["stat"]·job["title"]·job["caption"] 은 '내용'이라 테마가 아니다 — _theme 키만 읽는다.
    overrides = {k: job.get(k + "_theme") for k in ("title", "stat", "caption")}
    return TH.resolve_parts_full(raw, overrides, text=text, channel=str(job.get("channel") or ""),
                                 title_len=title_len, caption_len=cap_len)


def _theme_spec(job: dict, caption: str = "") -> dict:
    """렌더 job → 테마 오버레이 스펙(제목·강조어·태그·통계·채널명)."""
    channel = str(job.get("channel") or "kr")
    t1 = str(job.get("top_line1") or "")
    t2 = str(job.get("top_line2") or "")
    hl = str(job.get("hl") or job.get("highlight") or "")
    if not hl:
        hl = TH.pickup_highlight(t2, t2) if TH else ""
    cap = str(job.get("caption") or caption or "")
    if not cap and TH:
        cap = TH.pickup_highlight("", t2)
    spec = {
        "title1": t1, "title2": t2, "hl": hl,
        "tag": str(job.get("tag") or job.get("category") or "현장")[:8],
        "category": str(job.get("category") or "")[:8],
        "channel_label": str(job.get("channel_label") or THEME_CHANNEL_LABEL.get(channel, ""))[:12],
        "stat_num": str(job.get("stat_num") or job.get("stat") or ""),
        "stat_unit": str(job.get("stat_unit") or ""),
        "stat_label": str(job.get("stat_label") or ""),
        "caption": cap,
        "cap_hl": TH.pickup_highlight(cap, cap) if (TH and cap) else "",
        "script": str(job.get("script") or "")[:400],
        # ── 3단 프리셋용 추가 정보 (없으면 프리셋이 알아서 기본값을 쓴다) ──
        "credit": str(job.get("credit") or job.get("bottom_credit") or ""),
        "speaker": str(job.get("speaker") or ""),
        "point_title": str(job.get("point_title") or ""),
        "point_sub": str(job.get("point_sub") or ""),
        "gauge_label": str(job.get("gauge_label") or ""),
        "progress": job.get("progress"),
        "year": str(job.get("year") or ""),
        "episode": str(job.get("episode") or ""),
        "time_label": str(job.get("time_label") or ""),
        "kicker": str(job.get("kicker") or ""),
        "stat_pos": str(job.get("stat_pos") or ""),
    }
    return spec


def _center_stat_part(job: dict) -> str | None:
    """가운데 영상 안 숫자 배지의 테마 룩만 고른다 — 제목·자막 밴드에는 쓰지 않는다.

    · stat_theme 이 있으면 그것만 (- "none"/"classic" = 배지 없음)
    · 없으면 theme 이 **명시된** 경우에만 그 테마의 stat 룩 (auto·빈값·classic = 배지 없음)
    """
    if TH is None:
        return None
    raw = job.get("stat_theme")
    if raw in (None, ""):
        raw = job.get("theme")
    key = str(raw or "").strip().lower()
    if key in ("", "auto", "자동", "ai", "classic", "기본", "legacy", "3band", "normal", "none", "없음", "off"):
        return None
    try:
        parts, _why = TH.resolve_parts(key, text=str(job.get("top_line1") or ""),
                                       channel=str(job.get("channel") or ""))
    except Exception as e:  # 테마 이름이 이상해도 본편은 클래식으로 계속
        print(f"[theme] 배지 테마 {key!r} 해석 실패 — 배지 없이 진행: {e}", file=sys.stderr)
        return None
    return None if parts.stat in getattr(TH, "NO_DRAW", ("none", "classic")) else parts.stat


def _center_stat_asset(job: dict, work: Path, channel: str, caption: str,
                       media_y: int, media_h: int, stat_theme: str | None = None
                       ) -> tuple[Path | None, tuple[int, int]]:
    """가운데 영상 안에 붙일 숫자 배지 PNG 와 좌표 — 없으면 (None, (0,0)).

    좌표는 영상 영역(media_y~media_y+media_h) 안에서만 고른다. 아웃트로(마지막 1.5초)와
    겹치지 않도록 합성 쪽에서 그 전까지만 켠다.
    """
    part = stat_theme or _center_stat_part(job)
    if TH is None or not part:
        return None, (0, 0)
    block = TH.render_stat_block(part, _theme_spec(job, caption), channel)
    if block is None or block.width <= 1 or block.height <= 1:
        return None, (0, 0)
    out = work / "center_stat.png"
    block.save(out)
    pos = str(job.get("stat_pos") or "tl").strip().lower()
    xy = TH.tier_stat_xy(block, pos, media_y=media_y, media_h=media_h)
    print(f"[fx] 가운데 배지 {part} · pos={pos} · xy={xy} · {block.size[0]}x{block.size[1]}")
    return out, xy


def _cap_hl(job: dict, text: str) -> str:
    """컷 자막 강조어 — job["hl"] 가 자막에 있으면 그것, 없으면 자동."""
    if TH is None:
        return ""
    hl = str(job.get("hl") or job.get("highlight") or "")
    if hl and hl in text:
        return hl
    return TH.pickup_highlight("", text)


# ── 마지막 1.5초 '구독 · 좋아요' 아웃트로 — 모든 렌더 모드 공통 기본값 ──────────
#   태희님 지시(2026-12-02): 일반·숏까뜨·타임라인 어느 모드로 렌더하든 마지막에 붙는다.
#   하단 자막 띠(bot_y~1920)는 절대 침범하지 않고, 그 바로 위 260px 밴드에만 얹는다.
OUTRO_BAND_H = 260
OUTRO_LIFT = 260


def build_outro_overlay(total_dur: float, channel: str, work: Path,
                        bot_y: int = SUB_BAND_TOP,
                        prefix: str = "outro") -> tuple[Path, int] | None:
    """구독·좋아요 아웃트로 mov(1080x260, RGBA)를 만들어 (경로, y)를 돌려준다.

    FX(shorts_fx)가 없거나 영상이 1초 미만이면 None — 호출부는 아웃트로 없이 렌더한다.
    아웃트로 렌더가 실패해도 본편 렌더는 계속되도록 경고만 남기고 None 을 돌려준다.
    """
    if FX is None or total_dur < 1.0:
        return None
    y = max(0, bot_y - OUTRO_LIFT)
    try:
        mov = FX.render_outro_overlay(total_dur, find_top_font(channel), channel,
                                      work / f"{prefix}.mov", y0=y, band_h=OUTRO_BAND_H)
    except Exception as e:  # 아웃트로 때문에 본편이 날아가면 안 된다 — 로그는 남긴다
        print(f"[outro] 아웃트로 생성 실패 — 아웃트로 없이 진행합니다: {e}", file=sys.stderr)
        return None
    print(f"[outro] 구독·좋아요 아웃트로 y={y} (마지막 1.5초)")
    return mov, y


def _overlay_outro(fc: list[str], prev: str, outro_idx: int, outro_y: int,
                   tag: str = "vot") -> str:
    """아웃트로 mov 를 영상 위에 얹는 필터 2줄. mov 자체가 끝 1.5초 전까지 투명하다."""
    fc.append(f"[{outro_idx}:v]format=rgba[ot0]")
    fc.append(f"[{prev}][ot0]overlay=0:{outro_y}:eof_action=pass[{tag}]")
    return tag


def _fancy_media_filters(media_h: int, zoom: bool = False) -> str:
    """원본 색감·선명도 보정 + 은은한 비네팅 (+ 필요하면 느린 줌)."""
    f = (f"scale={W}:{media_h}:force_original_aspect_ratio=increase,crop={W}:{media_h},"
         f"fps={FPS},setsar=1,"
         f"eq=contrast=1.06:saturation=1.13:brightness=0.012:gamma=1.02,"
         f"unsharp=5:5:0.55:3:3:0.0,"
         f"vignette=angle=PI/5.5")
    if zoom:
        f += (f",zoompan=z='min(1.0+0.0008*on,1.07)':x='iw/2-(iw/zoom/2)'"
              f":y='ih/2-(ih/zoom/2)':d=1:s={W}x{media_h}:fps={FPS}")
    return f


def _fancy_overlay_graph(media_y: int, bot_y: int, top_i: int, bot_i: int, subs_i: int,
                         badge_i: int, outro_i: int, outro_y: int, dur: float,
                         media_h: int, media_zoom: bool = False,
                         stat_i: int | None = None, stat_xy: tuple[int, int] = (0, 0),
                         stat_until: float | None = None,
                         hits: str = "") -> tuple[list[str], str]:
    """영상 → 상단 타이틀(클래식) → 하단 띠 → 자막 → 배지 → (가운데 테마 배지) → 아웃트로.

    stat_i 가 있으면 영상 안 좌표(stat_xy)에 붙이고, stat_until(아웃트로 시작) 전까지만 켠다.
    상·하단 띠는 언제나 클래식 그대로다. hits 는 지정 시각의 순간 효과 필터(선택).
    """
    media_chain = _fancy_media_filters(media_h, media_zoom)
    if hits:                       # 🎯 지정 시각 punch/shake/flash — 영상 영역에만
        media_chain += "," + hits
    fc = [
        f"[0:v]{media_chain}[vid]",
        f"color=c=#0c0c0c:s={W}x{H}:r={FPS}:d={dur:.3f}[bg]",
        f"[bg][vid]overlay=0:{media_y}:shortest=1[v0]",
        f"[{top_i}:v]format=rgba,fade=t=in:st=0:d=0.45:alpha=1[topf]",
        f"[v0][topf]overlay=x=0:y='-320*pow(1-min(t/0.5,1),2)'[v1]",
        f"[v1][{bot_i}:v]overlay=0:{bot_y}[v2]",
        f"[v2][{subs_i}:v]overlay=0:{bot_y}[v3]",
        f"[v3][{badge_i}:v]overlay=0:{media_y}[v4]",
    ]
    prev = "v4"
    if stat_i is not None:
        enable = f":enable='lt(t,{stat_until:.3f})'" if stat_until else ""
        fc.append(f"[{prev}][{stat_i}:v]overlay={stat_xy[0]}:{stat_xy[1]}{enable}[vst]")
        prev = "vst"
    fc.append(f"[{prev}][{outro_i}:v]overlay=0:{outro_y}[v5]")
    return fc, "v5"


def _orig_priority(job: dict) -> bool:
    """v2.3.0 — 클립 원음 우선 믹스(나레이션에 눌러 덕킹) 옵션.

    job orig_priority=true / orig_first=true / clip_audio="orig" / audio_mix="orig" 면 켜진다.
    """
    for k in ("orig_priority", "orig_first", "clip_audio", "audio_mix"):
        v = job.get(k)
        if v is True:
            return True
        if isinstance(v, str) and v.strip().lower() in ("orig", "orig_first", "orig-first", "duck",
                                                         "clip_first", "on", "true", "1"):
            return True
    return False


def _fancy_audio_graph(voice_i: int, bgm_i: int | None, bgm_vol: float,
                       total_dur: float, orig_i: int | None = None,
                       sfx_i: int | None = None, orig_duck: bool = False) -> tuple[list[str], str]:
    """TTS가 나오는 구간에만 BGM을 낮추는 오토 덕킹 + 원본 소리 + 음량/음질 보정.

    (2026-12-04 폐기) 자동 효과음 트랙 제거. sfx_i 는 payload 에 시각을 지정했을 때만 들어온다.
    v2.3.0 — orig_duck=True: 원음 우선 믹스(나레이션이 들어오면 원음을 sidechaincompress 로 덕킹).
    """
    fc: list[str] = []
    parts: list[str] = []
    _need_origkey = bool(orig_i is not None and orig_duck)
    if bgm_i is not None:
        _labs = "[voice][key][origkey]" if _need_origkey else "[voice][key]"
        _ns = 3 if _need_origkey else 2
        fc.append(f"[{voice_i}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,asplit={_ns}{_labs}")
        fc.append(f"[{bgm_i}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={bgm_vol}[bgmr]")
        # 내레이션(키)이 들어오면 BGM을 부드럽게 눌렀다가, 끝나면 천천히 복구
        fc.append("[bgmr][key]sidechaincompress=threshold=0.02:ratio=7:attack=15:release=320:makeup=1[bgmd]")
        parts += ["[voice]", "[bgmd]"]
    else:
        if _need_origkey:
            fc.append(f"[{voice_i}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,asplit=2[voice][origkey]")
        else:
            fc.append(f"[{voice_i}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo[voice]")
        parts.append("[voice]")
    if orig_i is not None:
        # 컷별 볼륨은 뽑을 때 이미 입혔다 — 여기서는 이어 붙인 원본 소리를 그대로 섞는다
        if orig_duck:
            fc.append(f"[{orig_i}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo[orig0]")
            fc.append("[orig0][origkey]sidechaincompress=threshold=0.035:ratio=5:attack=15:release=300[orig]")
        else:
            fc.append(f"[{orig_i}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo[orig]")
        parts.append("[orig]")
    if sfx_i is not None:
        fc.append(f"[{sfx_i}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo[sfxp]")
        parts.append("[sfxp]")
    fc.append(f"{''.join(parts)}amix=inputs={len(parts)}:duration=first:normalize=0," + _fixed_gain_chain() + "[aout]")
    return fc, "[aout]"


def _render_main_themed(job: dict, work: Path, tts_wav: Path, dur: float, sources: list[Path],
                        bgm_pick, channel: str, subs: list[str], theme) -> tuple[Path, Path]:
    """🎨 테마 모드(일반 채널) — 영상 풀블리드 + 테마 오버레이 + 컷별 테마 자막.

    기존 3단 배치(`_render_main_fancy`)는 그대로 두고, theme 이 classic 이 아닐 때만 이 경로로 온다.
    """
    media_h = H

    weights = [max(1, len(x)) for x in subs]
    total_w = sum(weights)
    spans: list[tuple[str, float, float]] = []
    cut_durs: list[float] = []
    t = 0.0
    for txt, w in zip(subs, weights):
        dt = dur * (w / total_w)
        cut_durs.append(dt)
        spans.append((txt, t, t + dt))
        t += dt

    cuts = parse_cuts_arg(job.get("cuts"))
    crop = parse_crop(job.get("crop"))
    zoom = parse_zoom(job.get("zoom"))
    orig_vol = parse_volume(job.get("orig_volume"), 0.0)

    concat_vid = work / "multicut.mp4"
    plan = build_multicut_video(sources, cut_durs, media_h, concat_vid,
                                parse_start_time(job.get("start_time") or ""), fancy=True,
                                cuts=cuts, crop=crop, zoom=zoom)
    xfade = 0.28 if (len(plan) > 1) else 0.0
    video_dur = sum(p["dt"] for p in plan) - xfade * max(0, len(plan) - 1)
    total_dur = max(dur, video_dur)

    orig_wav = None
    if orig_vol > 0.001 or any((c.get("volume") is not None and float(c["volume"]) > 0) for c in cuts):
        orig_wav = build_orig_audio(plan, sources, orig_vol, work / "orig.wav")

    spec = _theme_spec(job, subs[0] if subs else "")
    ov, _ = TH.render_main_overlay(theme, spec, channel)  # theme: 세트 이름 또는 부위 조합(Parts)
    theme_png = work / "theme_main.png"
    ov.save(theme_png)

    cap_items = []
    for i, (txt, st, en) in enumerate(spans):
        cap, cy = TH.render_caption(theme, txt, _cap_hl(job, txt), channel)
        p = work / f"cap_{i:02d}.png"
        cap.save(p)
        cap_items.append((p, st, en, cy))

    outro = build_outro_overlay(total_dur, channel, work, 1540, "outro")

    inputs = ["-i", str(concat_vid), "-i", str(tts_wav),
              "-loop", "1", "-framerate", str(FPS), "-t", f"{total_dur:.3f}", "-i", str(theme_png)]
    n_in = 3
    cap_base = n_in
    for p, _, _, _ in cap_items:
        inputs += ["-i", str(p)]
        n_in += 1
    outro_idx = None
    if outro is not None:
        outro_idx = n_in
        inputs += ["-i", str(outro[0])]
        n_in += 1
    bgm_idx = None
    if bgm_pick:
        bgm_idx = n_in
        inputs += ["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])]
        n_in += 1
    orig_idx = None
    if orig_wav is not None:
        orig_idx = n_in
        inputs += ["-i", str(orig_wav)]
        n_in += 1

    fc = [f"color=c=#0c0c0c:s={W}x{H}:r={FPS}:d={total_dur:.3f}[bg]",
          f"[0:v]{_fancy_media_filters(media_h)}[vid]",
          "[bg][vid]overlay=0:0:shortest=1[v0]",
          "[2:v]format=rgba,fade=t=in:st=0:d=0.30:alpha=1[thf]",
          "[v0][thf]overlay=0:0[v1]"]
    prev = "v1"
    for i, (_, st, en, sy) in enumerate(cap_items):
        nxt = f"vc{i}"
        fc.append(f"[{prev}][{cap_base + i}:v]overlay=0:{sy}:"
                  f"enable='gte(t,{st:.3f})*lt(t,{en:.3f})'[{nxt}]")
        prev = nxt
    if outro_idx is not None:
        prev = _overlay_outro(fc, prev, outro_idx, outro[1])
    afc, aout = _fancy_audio_graph(1, bgm_idx, bgm_pick[3] if bgm_pick else 0.13,
                                   total_dur, orig_idx, orig_duck=_orig_priority(job))
    fc += afc

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"
    r = subprocess.run([
        "ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc),
        "-map", f"[{prev}]", "-map", aout,
        *_enc_vargs(),
        *_enc_aargs(),
        "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ], capture_output=True, text=True)
    if r.returncode != 0:
        print("[theme] final ffmpeg stderr:\n" + (r.stderr or "")[-3000:], file=sys.stderr)
        raise RuntimeError("테마 렌더 최종 합성 실패")
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(1.5, total_dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    print(f"[theme] {theme} 적용 (풀블리드 · 테마 자막 {len(cap_items)}개 · 아웃트로)")
    return out_mp4, out_thumb


    # ── 🎞️ 3단 + 테마 모드 ──────────────────────────────────────────

def _tier3_assets(job: dict, work: Path, channel: str, subs: list[str]):
    """3단 모드 밴드 PNG 3장(상단·하단·배지)과 해석된 Parts 를 만든다."""
    seed = subs[0] if subs else ""
    parts, why = _theme_parts(job, seed)
    spec = _theme_spec(job, seed)
    top_png = work / "tier_top.png"
    TH.render_top_band(parts.title, spec, channel).save(top_png)
    band_png = work / "tier_sub.png"
    TH.render_sub_band(parts.caption, channel, spec).save(band_png)
    stat_img = TH.render_stat_block(parts.stat, spec, channel)
    stat_png = None
    if stat_img is not None:
        stat_png = work / "tier_stat.png"
        stat_img.save(stat_png)
    return parts, spec, why, top_png, band_png, stat_png, stat_img


def _tier3_captions(job: dict, work: Path, channel: str, parts, spans) -> list[tuple]:
    """컷별 자막 밴드 — 하단 400px 안 중앙 정렬 좌표까지 같이 돌려준다."""
    items = []
    for i, (txt, st, en) in enumerate(spans):
        cap, cy = TH.render_tier_caption(parts.caption, txt, _cap_hl(job, txt), channel)
        p = work / f"cap_{i:02d}.png"
        cap.save(p)
        items.append((p, st, en, cy))
    return items


def _tier3_video_graph(total_dur: float, media_h: int, idx: dict, cap_items: list[tuple],
                       stat_xy: tuple[int, int], outro_idx: int | None = None,
                       outro_y: int = 0, zoom: bool = False,
                       top_fade: float = 0.30, ul_idx: int | None = None,
                       ul_y: int = 0) -> tuple[list[str], str]:
    """영상(320~1520) → 배지 → 상단 밴드 → 하단 밴드 → 자막 → 아웃트로 순서 합성."""
    media_y, sub_top = TH.TIER_MEDIA_Y, TH.TIER_SUB_TOP
    fc = [
        f"color=c=#0c0c0c:s={W}x{H}:r={FPS}:d={total_dur:.3f}[bg]",
        f"[0:v]{_fancy_media_filters(media_h, zoom)}[vid]",
        f"[bg][vid]overlay=0:{media_y}:shortest=1[v0]",
    ]
    prev = "v0"
    if idx.get("stat") is not None:
        fc.append(f"[{prev}][{idx['stat']}:v]overlay={stat_xy[0]}:{stat_xy[1]}[vs]")
        prev = "vs"
    tf = f",fade=t=in:st=0:d={top_fade:.2f}:alpha=1" if top_fade > 0 else ""
    fc.append(f"[{idx['top']}:v]format=rgba{tf}[topf]")
    fc.append(f"[{prev}][topf]overlay=0:0[vt]")
    fc.append(f"[vt][{idx['band']}:v]overlay=0:{sub_top}[vb]")
    prev = "vb"
    for i, (_, st, en, sy) in enumerate(cap_items):
        nxt = f"vc{i}"
        fc.append(f"[{prev}][{idx['cap0'] + i}:v]overlay=0:{sy}:"
                  f"enable='gte(t,{st:.3f})*lt(t,{en:.3f})'[{nxt}]")
        prev = nxt
    if ul_idx is not None:
        # ✒️ 밑줄 자막 레이어 — 밴드 위에 한 번에 얹고, 아웃트로는 그 위에 그대로
        fc.append(f"[{prev}][{ul_idx}:v]overlay=0:{ul_y}:eof_action=pass[vul]")
        prev = "vul"
    if outro_idx is not None:
        prev = _overlay_outro(fc, prev, outro_idx, outro_y)
    return fc, prev


def _render_main_3tier(job: dict, work: Path, tts_wav: Path, dur: float, sources: list[Path],
                       bgm_pick, channel: str, subs: list[str], parts) -> tuple[Path, Path]:
    """🎞️ 3단 + 테마 모드(일반 채널) — 영상은 320~1520 에만, 밴드만 테마 룩."""
    media_h = TH.TIER_MEDIA_H

    weights = [max(1, len(x)) for x in subs]
    total_w = sum(weights)
    spans: list[tuple[str, float, float]] = []
    cut_durs: list[float] = []
    t = 0.0
    for txt, w in zip(subs, weights):
        dt = dur * (w / total_w)
        cut_durs.append(dt)
        spans.append((txt, t, t + dt))
        t += dt

    cuts = parse_cuts_arg(job.get("cuts"))
    crop = parse_crop(job.get("crop"))
    zoom = parse_zoom(job.get("zoom"))
    orig_vol = parse_volume(job.get("orig_volume"), 0.0)

    concat_vid = work / "multicut.mp4"
    plan = build_multicut_video(sources, cut_durs, media_h, concat_vid,
                                parse_start_time(job.get("start_time") or ""), fancy=True,
                                cuts=cuts, crop=crop, zoom=zoom)
    xfade = 0.28 if (len(plan) > 1) else 0.0
    video_dur = sum(p["dt"] for p in plan) - xfade * max(0, len(plan) - 1)
    total_dur = max(dur, video_dur)

    orig_wav = None
    if orig_vol > 0.001 or any((c.get("volume") is not None and float(c["volume"]) > 0) for c in cuts):
        orig_wav = build_orig_audio(plan, sources, orig_vol, work / "orig.wav")

    _parts, spec, _why, top_png, band_png, stat_png, stat_img = _tier3_assets(job, work, channel, subs)
    ul_on = _ul_on(job)     # ✒️ 밑줄 자막이면 밴드 안 기본 자막 대신 자막 레이어를 얹는다
    cap_items = [] if ul_on else _tier3_captions(job, work, channel, parts, spans)
    stat_xy = (0, 0)
    if stat_img is not None:
        cap_y = cap_items[0][3] if cap_items else None
        try:
            stat_xy = TH.preset_stat_xy(parts.stat, stat_img, spec, cap_y)
        except Exception:
            stat_xy = TH.tier_stat_xy(stat_img, job.get("stat_pos") or "tl")
    outro = build_outro_overlay(total_dur, channel, work, TH.TIER_SUB_TOP, "outro")

    still = ["-loop", "1", "-framerate", str(FPS), "-t", f"{total_dur:.3f}", "-i"]
    inputs = ["-i", str(concat_vid), "-i", str(tts_wav), *still, str(top_png), *still, str(band_png)]
    idx: dict = {"top": 2, "band": 3}
    n_in = 4
    if stat_png is not None:
        idx["stat"] = n_in
        inputs += [*still, str(stat_png)]
        n_in += 1
    idx["cap0"] = n_in
    for p, _, _, _ in cap_items:
        inputs += ["-i", str(p)]
        n_in += 1
    ul_idx = None
    if ul_on:
        ul_mov = UL.caption_layer(job, UL.items_from_spans(job, spans), total_dur,
                                  work / "ul_subs.mov", band_top=TH.TIER_SUB_TOP,
                                  band_bottom=H)
        if ul_mov is not None:
            ul_idx = n_in
            inputs += ["-i", str(ul_mov[0])]
            n_in += 1
    outro_idx = None
    if outro is not None:
        outro_idx = n_in
        inputs += ["-i", str(outro[0])]
        n_in += 1
    bgm_idx = None
    if bgm_pick:
        bgm_idx = n_in
        inputs += ["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])]
        n_in += 1
    orig_idx = None
    if orig_wav is not None:
        orig_idx = n_in
        inputs += ["-i", str(orig_wav)]

    fc, vout = _tier3_video_graph(total_dur, media_h, idx, cap_items, stat_xy,
                                  outro_idx, outro[1] if outro else 0,
                                  top_fade=0.0 if _is_preset_parts(parts) else 0.30,
                                  ul_idx=ul_idx, ul_y=TH.TIER_SUB_TOP)
    afc, aout = _fancy_audio_graph(1, bgm_idx, bgm_pick[3] if bgm_pick else 0.13,
                                   total_dur, orig_idx, orig_duck=_orig_priority(job))
    fc += afc

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"
    r = subprocess.run([
        "ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc),
        "-map", f"[{vout}]", "-map", aout,
        *_enc_vargs(),
        *_enc_aargs(),
        "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ], capture_output=True, text=True)
    if r.returncode != 0:
        print("[theme] 3단 ffmpeg stderr:\n" + (r.stderr or "")[-3000:], file=sys.stderr)
        raise RuntimeError("3단 테마 렌더 최종 합성 실패")
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(1.5, total_dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    print(f"[theme] {parts} 3단 적용 (top 320 · video 320~{TH.TIER_SUB_TOP} · sub 400 · "
          f"자막 {len(cap_items)}개 · 배지 {stat_xy if stat_png else '없음'} · 아웃트로)")
    return out_mp4, out_thumb


def _render_main_fancy(job: dict, work: Path, tts_wav: Path, dur: float, sources: list[Path],
                       bgm_pick, channel: str, subs: list[str], sub_font: str,
                       stat_theme: str | None = None) -> tuple[Path, Path]:
    """클래식 3단(320/1240/360) + 가운데 영상 액션(fancy).

    상·하단 띠는 언제나 클래식 검은 띠 — 테마 밴드·풀블리드는 쓰지 않는다.
    stat_theme 이 있으면 영상 안에 테마 룩 숫자 배지만 추가한다.
    """
    media_y = MEDIA_Y
    media_h = min(MEDIA_MAX_H, SUB_BAND_TOP - media_y)
    bot_y = media_y + media_h

    top_png = work / "top.png"
    bot_png = work / "bot.png"
    FX.make_top_band(job.get("top_line1", ""), job.get("top_line2", ""), channel,
                     find_top_font(channel), top_png)
    FX.make_bottom_band(bot_y, bot_png)

    weights = [max(1, len(x)) for x in subs]
    total_w = sum(weights)
    spans: list[tuple[str, float, float]] = []
    cut_durs: list[float] = []
    t = 0.0
    for txt, w in zip(subs, weights):
        dt = dur * (w / total_w)
        cut_durs.append(dt)
        spans.append((txt, t, t + dt))
        t += dt

    # ✂️ 컷 구간 · 크롭/확대 · 원본 소리 (지정이 없으면 기존 동작 그대로)
    cuts = parse_cuts_arg(job.get("cuts"))
    crop = parse_crop(job.get("crop"))
    zoom = parse_zoom(job.get("zoom"))
    orig_vol = parse_volume(job.get("orig_volume"), 0.0)

    concat_vid = work / "multicut.mp4"
    plan = build_multicut_video(sources, cut_durs, media_h, concat_vid,
                                parse_start_time(job.get("start_time") or ""), fancy=True,
                                cuts=cuts, crop=crop, zoom=zoom)
    xfade = 0.28 if (len(plan) > 1) else 0.0
    video_dur = sum(p["dt"] for p in plan) - xfade * max(0, len(plan) - 1)
    total_dur = max(dur, video_dur)          # 지정 컷이 대본보다 길면 그만큼 더 보여 준다
    if total_dur > dur + 0.05:
        print(f"[edit] 지정 컷 {video_dur:.2f}s 가 대본 {dur:.2f}s 보다 길어 영상 끝까지 재생합니다")

    orig_wav = None
    if orig_vol > 0.001 or any((c.get("volume") is not None and float(c["volume"]) > 0) for c in cuts):
        orig_wav = build_orig_audio(plan, sources, orig_vol, work / "orig.wav")

    if _ul_on(job):        # ✒️ 밑줄 자막 — 자막 레이어만 교체(밴드·모션·배지 그대로)
        subs_mov = UL.caption_layer(job, UL.items_from_spans(job, spans), total_dur,
                                    work / "ul_subs.mov", band_top=bot_y,
                                    band_bottom=H)[0]
    else:
        subs_mov = FX.render_subtitle_overlay(
            spans, sub_font, total_dur, work / "subs.mov", style="safe", band_top=bot_y,
            band_h=H - bot_y, sub_center=SUB_CENTER, px1=SUB_SAFE_PX1, px2=SUB_SAFE_PX2,
            max_w=SUB_SAFE_MAX_W, channel=channel)
    badge_mov = FX.render_badge_overlay(
        spans, find_top_font(channel), total_dur, work / "badges.mov", y0=media_y, band_h=300, channel=channel)
    outro_y = bot_y - 260
    outro_mov = FX.render_outro_overlay(total_dur, find_top_font(channel), channel,
                                        work / "outro.mov", y0=outro_y, band_h=260)
    stat_png, stat_xy = _center_stat_asset(job, work, channel, subs[0] if subs else "",
                                           media_y, media_h, stat_theme)

    inputs = [
        "-i", str(concat_vid),
        "-loop", "1", "-framerate", str(FPS), "-t", f"{total_dur:.3f}", "-i", str(top_png),
        "-i", str(bot_png),
        "-i", str(subs_mov),
        "-i", str(badge_mov),
        "-i", str(outro_mov),
        "-i", str(tts_wav),
    ]
    next_i = 7
    bgm_i = None
    if bgm_pick:
        bgm_i = next_i
        inputs += ["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])]
        next_i += 1
    orig_i = None
    if orig_wav is not None:
        orig_i = next_i
        inputs += ["-i", str(orig_wav)]
        next_i += 1
    stat_i = None
    if stat_png is not None:
        stat_i = next_i
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total_dur:.3f}", "-i", str(stat_png)]
        next_i += 1

    # 🎯 지정 시각 효과음(선택) — 없으면 예전과 완전히 같다
    sfx_i = None
    _sfx_ev = _sfx_points(job)
    if _sfx_ev and FX is not None and hasattr(FX, "build_sfx_points"):
        try:
            _sfx_vol = float(job.get("sfx_volume", 0.35) or 0.35)
        except (TypeError, ValueError):
            _sfx_vol = 0.35
        _sfx_wav = FX.build_sfx_points(_sfx_ev, total_dur, work / "sfx_points.wav", master=_sfx_vol)
        sfx_i = next_i
        inputs += ["-i", str(_sfx_wav)]
        next_i += 1

    fc, vout = _fancy_overlay_graph(media_y, bot_y, 1, 2, 3, 4, 5, outro_y, total_dur, media_h,
                                    stat_i=stat_i, stat_xy=stat_xy,
                                    stat_until=(total_dur - 1.5) if stat_i is not None else None,
                                    hits=hits_vf(media_h, _fx_hits(job)))
    afc, aout = _fancy_audio_graph(6, bgm_i, bgm_pick[3] if bgm_pick else 0.13, total_dur, orig_i,
                                   sfx_i, orig_duck=_orig_priority(job))
    fc += afc

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"
    subprocess.run([
        "ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc),
        "-map", f"[{vout}]", "-map", aout,
        *_enc_vargs(),
        *_enc_aargs(),
        "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ], check=True)
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(1.5, total_dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    print(f"[fx] fancy preset applied (subs motion · badges · outro · ducking)"
          f"{' · 원본소리 ' + str(int(orig_vol * 100)) + '%' if orig_wav else ''}"
          f"{' · 크롭 ' + str(crop) if any(crop.values()) else ''}"
          f"{' · 줌 ' + str(zoom) + 'x' if zoom > 1.001 else ''}")
    return out_mp4, out_thumb


# ── 🎬 타임라인 렌더 모드 (2026-12-02) ────────────────────────────────────────
#   컷 한 줄마다 (소스·시작초·길이·크롭·확대·자막·나레이션·원음)을 지정한다.
#   · "voices": {"a": "나레이션 문장들"} 로 묶고, 컷에 "voice": "a", "w": 1.2 를 주면
#     한 번 합성한 나레이션을 컷 무게(w)대로 이어서 나눠 쓴다(TTS 호출 수를 줄인다).
#   · "audio": "orig" 인 컷은 원본 육성(방송 인터뷰 음성)을 그대로 쓴다 — TTS 없음.
#   · "bed": 0.4 — 나레이션이 있는 컷에서도 원본 현장음을 40%로 깔아 준다(나레이션 구간만
#     사이드체인으로 눌러 줌). 현장음이 중요한 편은 나레이션 컷에 bed, 현장음만 들려줄
#     컷은 {"audio": "orig", "vol": 1.0} 로 번갈아 쓰면 된다.
#   · 컷 길이는 나레이션 길이에서 자동 계산되므로 자막·육성이 정확히 맞는다.
#   · "badges": [{"pos": "tl", "kicker": "…", "value": "1위", "label": "…", "note": "…",
#     "rows": ["…"], "t": 0.2, "dur": 5.4}] — 중앙 영상 위에 숫자·부문 팝업 카드를 띄운다.
#     pos 는 tl·tr·tc·bl·br·bc(중앙 영상 안쪽)뿐이다. 상단 제목·하단 자막 영역은 건드리지 않는다.

def _time_s(raw, default=0.0):
    """'0:12' · '1:02:15' · '12.5' · 12.5 → 초."""
    if raw is None or raw == "":
        return default
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip().replace("：", ":").replace(" ", "")
    if not s:
        return default
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)
    try:
        nums = [float(p) for p in s.split(":")]
    except ValueError:
        return default
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    return default


def _timeline_crop_vf(crop):
    """crop = [x, y, w, h](원본 픽셀) 또는 {top,bottom,left,right}(%) → ffmpeg crop 필터 조각."""
    if not crop:
        return ""
    if isinstance(crop, (list, tuple)) and len(crop) == 4:
        x, y, w, h = [int(round(float(v))) for v in crop]
        w -= w % 2
        h -= h % 2
        x -= x % 2
        y -= y % 2
        return f"crop={w}:{h}:{x}:{y},"
    if isinstance(crop, dict):
        e = parse_crop(crop)
        if any(e.values()):
            l, r = e["left"] / 100.0, e["right"] / 100.0
            t, b = e["top"] / 100.0, e["bottom"] / 100.0
            return (f"crop=w=floor(iw*(1-{l:.4f}-{r:.4f})/2)*2"
                    f":h=floor(ih*(1-{t:.4f}-{b:.4f})/2)*2"
                    f":x=floor(iw*{l:.4f}/2)*2:y=floor(ih*{t:.4f}/2)*2,")
    return ""


def _tl_media_vf(media_h: int, crop=None, punch: float = 0.0, dur: float = 1.0,
                 motion: str = "", fill: bool = False, fill_x: float = 0.5) -> str:
    """컷 한 구간의 화면 필터 — 폭 1080 기준으로 맞추고 남는 자리는 **순수 검정**으로 채운다.

    2026-12-05 사용자 지시: 뿌연 블러 패드(16:9 원본을 1080×1240에 넣으며 위아래를
    흐리게 늘려 채우던 효과) 전면 폐기. 이제는
      · 원본이 밴드보다 세로로 길면(세로 영상) 가운데를 잘라 밴드를 꽉 채우고(cover),
      · 원본이 밴드보다 세로로 짧으면(가로 영상) 위아래를 #000000 으로 채운다(letterbox).
    블러·반투명 배경은 어떤 경우에도 쓰지 않는다.

    2026-12-12 태희님 지시: 가로 원본도 위아래 검정 없이 중앙 밴드를 100% 채운다.
      job["media_fill"]=true(또는 컷별 "fill":true)면 세로를 밴드 높이에 맞춰 키우고
      남는 좌우를 잘라 낸다 — fill_x(0~1)로 남길 가로 위치를 정한다(기본 0.5 = 가운데).
      기본값 False 는 기존 letterbox 동작 그대로.
    """
    s = _timeline_crop_vf(crop)
    if fill:
        bx = min(1.0, max(0.0, float(fill_x if fill_x is not None else 0.5)))
        s += (f"scale={W}:{media_h}:force_original_aspect_ratio=increase:flags=lanczos,"
              f"crop={W}:{media_h}:(iw-{W})*{bx:.3f}:(ih-{media_h})/2,"
              "unsharp=5:5:0.7:5:5:0.0,"
              f"fps={FPS},setsar=1")
    else:
        s += (f"scale={W}:-2:flags=lanczos,"
              f"crop={W}:'min(ih,{media_h})':0:'(ih-min(ih,{media_h}))/2',"
              f"pad={W}:{media_h}:0:'({media_h}-ih)/2':color=0x000000,"
              "unsharp=5:5:0.7:5:5:0.0,"
              f"fps={FPS},setsar=1")
    if punch and punch > 0.001:
        frames = max(1, int(round(dur * FPS)))
        s += (f",zoompan=z='min(1+{punch:.3f}*on/{frames},{1 + punch:.3f})'"
              f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{media_h}:fps={FPS}")
        s += ",setsar=1"
    if motion:                      # 줌/팬 모션(MPT 이식) — punch 와 겹치면 짧은 쪽만 준다
        s += "," + motion
    return s


def _tl_fit_wav(src_wav: Path, dur: float, out_wav: Path, tempo: float = 1.0) -> None:
    """나레이션을 그룹 전체 길이에 맞춘다 — 길면 atempo 로 압축, 짧으면 뒤를 무음으로 채운다."""
    d = probe_duration(src_wav) / max(0.01, tempo)
    st = 1.0 / max(0.01, tempo)
    af = []
    if st > 1.001:
        af.append(f"atempo={st:.4f}")
    if d > dur + 0.02:
        af.append(f"atempo={min(1.5, d / dur):.4f}")
    af += ["aresample=48000", "aformat=channel_layouts=stereo",
           f"apad,atrim=0:{dur:.3f}"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src_wav), "-af", ",".join(af),
                    "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000", str(out_wav)], check=True)


def _tl_orig_wav(src: Path, start: float, dur: float, out_wav: Path, vol: float = 1.0,
                 af: str = "") -> None:
    chain = ["aresample=48000", "aformat=channel_layouts=stereo"]
    if af:
        chain.append(af)
    chain += [f"volume={vol:.2f}", "afade=t=in:st=0:d=0.03",
              f"apad,atrim=0:{dur:.3f}",
              f"afade=t=out:st={max(0.0, dur - 0.05):.3f}:d=0.05"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}",
                    "-i", str(src), "-vn", "-af", ",".join(chain), "-c:a", "pcm_s16le",
                    "-ac", "2", "-ar", "48000", str(out_wav)], check=True)


def _mean_volume_db(path: Path) -> float | None:
    """volumedetect 의 mean_volume(dBFS) — 원본 현장음이 작은 영상에서 bed 레벨을 맞추는 데 쓴다."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect",
                        "-f", "null", "-"], capture_output=True, text=True)
    m = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?) dB", r.stderr or "")
    return float(m.group(1)) if m else None


def _tl_silence(dur: float, out_wav: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{dur:.3f}",
                    "-c:a", "pcm_s16le", str(out_wav)], check=True)


def _tl_slice(src_wav: Path, start: float, dur: float, out_wav: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, start):.3f}",
                    "-t", f"{dur:.3f}", "-i", str(src_wav), "-c:a", "pcm_s16le",
                    "-ac", "2", "-ar", "48000", str(out_wav)], check=True)


TL_SUB_Y, TL_SUB_H = SUB_BAND_TOP, SUB_BAND_H

# ── 컷별 팝업 그래픽(숫자·순위·부문 배지) ──────────────────────────
#   타임라인 컷마다 "badges" 를 적으면 중앙 영상 위에 유리 카드가 떠오른다.
#   ["badges": [{"pos": "tl", "kicker": "2026 유튜브 연말결산", "value": "1위",
#                 "label": "최고 인기 크리에이터", "note": "구독자 247만",
#                 "rows": ["인기 주제", "최고 인기곡 3위"], "t": 0.2, "dur": 5.4}]]
#   pos: tl·tr·tc·bl·br·bc (중앙 영상 안쪽 · 상단 제목/하단 자막과 겹치지 않음)
TL_BADGE_MARGIN = 40
TL_BADGE_MAX_W = 720
GOLD_TOP, GOLD_BOT = (255, 246, 178), (243, 158, 12)


def _tl_words(text: str, font, px: int) -> float:
    words = [w for w in (text or "").split() if w]
    if not words:
        return 0.0
    return sum(font.getlength(w) for w in words) + _space_px(px) * (len(words) - 1)


def _tl_draw_words(d: ImageDraw.ImageDraw, x: float, cy: float, text: str, font,
                   px: int, fill, stroke: int = 0, stroke_fill=None) -> None:
    gap = _space_px(px)
    for w in [w for w in (text or "").split() if w]:
        d.text((x, cy), w, font=font, fill=fill, anchor="lm",
               stroke_width=stroke, stroke_fill=stroke_fill)
        x += font.getlength(w) + gap


def _tl_badge_card(spec: dict, font_path: str) -> Image.Image:
    """배지 한 장을 RGBA 카드로 그린다 — kicker(작은 금색 라벨) · value(큰 숫자/순위) ·
    label(흰 문장) · note(작은 설명) · rows(부문 목록) 를 있는 것만 위에서 아래로 쌓는다."""
    kicker = str(spec.get("kicker") or "").strip()
    value = str(spec.get("value") or "").strip()
    unit = str(spec.get("unit") or "").strip()
    label = str(spec.get("label") or "").strip()
    note = str(spec.get("note") or "").strip()
    rows = [str(r).strip() for r in (spec.get("rows") or []) if str(r).strip()]
    rows = [r for r in rows if r]
    tone = str(spec.get("tone") or "gold").lower()
    accent = (255, 82, 122) if tone == "red" else ((150, 200, 255) if tone == "blue" else (255, 226, 96))

    f_kick = ImageFont.truetype(font_path, 26)
    f_lab = ImageFont.truetype(font_path, 42)
    f_note = ImageFont.truetype(font_path, 27)
    f_row = ImageFont.truetype(font_path, 30)
    vpx = 92
    f_val = ImageFont.truetype(font_path, vpx)
    while vpx > 46 and _tl_words(value, f_val, vpx) > TL_BADGE_MAX_W - 150:
        vpx -= 4
        f_val = ImageFont.truetype(font_path, vpx)
    f_unit = ImageFont.truetype(font_path, max(30, int(vpx * 0.42)))

    pad, gap = 30, 8
    inner = 0.0
    for txt, fnt, px in ((kicker, f_kick, 26), (label, f_lab, 42), (note, f_note, 27)):
        if txt:
            inner = max(inner, _tl_words(txt, fnt, px))
    if value:
        inner = max(inner, _tl_words(value, f_val, vpx) + ((_tl_words(unit, f_unit, int(vpx * 0.42)) + 14) if unit else 0))
    for r in rows:
        inner = max(inner, _tl_words(r, f_row, 30) + 34)
    inner = max(inner, 210)
    bw = int(min(TL_BADGE_MAX_W, inner + pad * 2 + 16))

    hs = []
    if kicker:
        hs.append(36)
    if value:
        hs.append(int(vpx * 1.16))
    if label:
        hs.append(54)
    if note:
        hs.append(36)
    if rows:
        hs.append(14 + 44 * len(rows))
    bh = int(sum(hs) + pad * 2 + gap * max(0, len(hs) - 1))

    card = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    sh = Image.new("RGBA", (bw + 40, bh + 40), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([20, 24, 20 + bw, 24 + bh], radius=26, fill=(0, 0, 0, 150))
    card.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14)).crop((0, 0, bw, bh)))

    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw - 1, bh - 1], radius=26, fill=255)
    grad = Image.new("RGBA", (bw, bh))
    gd = ImageDraw.Draw(grad)
    for yy in range(bh):
        a = int(238 - 22 * yy / max(1, bh))
        gd.line([(0, yy), (bw, yy)], fill=(20, 17, 13, a))
    card.alpha_composite(Image.composite(grad, Image.new("RGBA", (bw, bh), (0, 0, 0, 0)), mask))

    d = ImageDraw.Draw(card)
    d.rounded_rectangle([0, 0, bw - 1, bh - 1], radius=26, outline=(244, 206, 9, 130), width=2)
    acc = Image.new("RGBA", (10, bh - 36))
    ad = ImageDraw.Draw(acc)
    for yy in range(bh - 36):
        p = yy / max(1, bh - 37)
        ad.line([(0, yy), (10, yy)], fill=(int(accent[0]), int(accent[1] * (1 - 0.25 * p)), int(accent[2] * (1 - 0.35 * p)), 245))
    card.alpha_composite(acc, (18, 18))

    x = pad + 18
    y = pad
    if kicker:
        _tl_draw_words(d, x, y + 18, kicker, f_kick, 26, (255, 220, 90, 255))
        y += 36 + gap
    if value:
        vmask = Image.new("L", (bw, bh), 0)
        vm = ImageDraw.Draw(vmask)
        vw = _tl_words(value, f_val, vpx)
        _tl_draw_words(vm, x, y + int(vpx * 0.58), value, f_val, vpx, 255)
        vh = int(vpx * 1.1)
        vg = Image.new("RGBA", (bw, vh))
        vgd = ImageDraw.Draw(vg)
        for yy in range(vh):
            p = yy / max(1, vh - 1)
            vgd.line([(0, yy), (bw, yy)], fill=(int(GOLD_TOP[0] + (GOLD_BOT[0] - GOLD_TOP[0]) * p),
                                                int(GOLD_TOP[1] + (GOLD_BOT[1] - GOLD_TOP[1]) * p),
                                                int(GOLD_TOP[2] + (GOLD_BOT[2] - GOLD_TOP[2]) * p), 255))
        card.alpha_composite(Image.composite(vg, Image.new("RGBA", (bw, vh), (0, 0, 0, 0)),
                                             vmask.crop((0, y, bw, y + vh))), (0, y))
        if unit:
            _tl_draw_words(d, x + vw + 14, y + int(vpx * 0.62), unit, f_unit, int(vpx * 0.42), (255, 240, 170, 255))
        y += int(vpx * 1.16) + gap
    if label:
        _tl_draw_words(d, x, y + 26, label, f_lab, 42, (255, 255, 255, 255), 2, (0, 0, 0, 180))
        y += 54 + gap
    if note:
        _tl_draw_words(d, x, y + 17, note, f_note, 27, (226, 226, 226, 230))
        y += 36 + gap
    if rows:
        y += 6
        for r in rows:
            d.rounded_rectangle([x, y + 14, x + 12, y + 26], radius=4, fill=(244, 206, 9, 240))
            _tl_draw_words(d, x + 26, y + 20, r, f_row, 30, (255, 255, 255, 235))
            y += 44
    return card


def _tl_badge_xy(spec: dict, card: Image.Image, media_y: int, media_h: int) -> tuple[int, int]:
    pos = str(spec.get("pos") or "tr").lower()
    if pos not in ("tl", "tr", "tc", "bl", "br", "bc"):
        pos = "tr"
    m = int(spec.get("margin", TL_BADGE_MARGIN))
    if pos[-1] == "l":
        x = m
    elif pos[-1] == "r":
        x = W - m - card.width
    else:
        x = (W - card.width) // 2
    y = media_y + m if pos[0] == "t" else media_y + media_h - m - card.height
    return int(x), int(y)


def render_tl_badges(entries: list[dict], font_path: str, media_y: int, media_h: int,
                     work: Path, fps: int = FPS) -> list[tuple[Path, int, int, float, float]]:
    """컷별 배지를 컷 구간만큼의 RGBA 영상으로 미리 렌더한다(팝인·페이드아웃).
    돌려주는 값: (mov, x, y, 컷 시작, 컷 끝) — 최종 합성에서 그 구간에만 얹는다."""
    if FX is None:
        print("[tl:badge] shorts_fx 가 없어 배지를 건너뜁니다", file=sys.stderr)
        return []
    items: list[tuple[Path, int, int, float, float]] = []
    t = 0.0
    for e in entries:
        cut_st, dur = t, e["dur"]
        t += dur
        specs = e.get("badges") or []
        if not specs:
            continue
        events = []
        for s in specs:
            if not isinstance(s, dict):
                continue
            card = _tl_badge_card(s, font_path)
            x, y = _tl_badge_xy(s, card, media_y, media_h)
            at = float(s.get("t", 0.18) or 0)
            ed = float(s.get("dur", 0) or 0) or max(0.4, dur - at - 0.12)
            events.append({"at": at, "dur": min(ed, max(0.4, dur - at)), "card": card, "x": x, "y": y})
        if not events:
            continue
        x0 = max(0, min(ev["x"] for ev in events) - 24)
        x1 = min(W, max(ev["x"] + ev["card"].width for ev in events) + 24)
        y0 = max(0, min(ev["y"] for ev in events) - 24)
        y1 = min(H, max(ev["y"] + ev["card"].height for ev in events) + 24)
        x0 -= x0 % 2; y0 -= y0 % 2
        x1 -= (x1 - x0) % 2; y1 -= (y1 - y0) % 2
        bw, bh = x1 - x0, y1 - y0
        n = int(round(dur * fps)) + 1

        def frames(events=events, bw=bw, bh=bh, n=n, x0=x0, y0=y0):
            for i in range(n):
                tl = i / fps
                frame = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
                for ev in events:
                    if not (ev["at"] - 0.02 <= tl < ev["at"] + ev["dur"]):
                        continue
                    dt = tl - ev["at"]
                    out_t = ev["at"] + ev["dur"] - tl
                    p = min(1.0, dt / 0.26)
                    scale = 0.74 + 0.26 * FX._ease_out_back(p)
                    alpha = min(1.0, dt / 0.12)
                    if out_t < 0.20:
                        alpha *= max(0.0, out_t / 0.20)
                    dy = 18 * (1 - FX._ease_out_cubic(p))
                    cw, ch = ev["card"].width, ev["card"].height
                    w = max(2, int(cw * scale)); h = max(2, int(ch * scale))
                    im2 = ev["card"].resize((w, h), Image.BILINEAR)
                    if alpha < 0.999:
                        im2.putalpha(im2.getchannel("A").point(lambda v: int(v * alpha)))
                    frame.alpha_composite(im2, (ev["x"] - x0 + (cw - w) // 2,
                                                ev["y"] - y0 + (ch - h) // 2 + int(dy)))
                yield frame

        mov = work / f"tl_badge_{e['i']:02d}.mov"
        FX._encode_frames(frames(), (bw, bh), fps, mov)
        items.append((mov, x0, y0, cut_st, cut_st + dur))
        print(f"[tl:badge] 컷 #{e['i'] + 1} 배지 {len(events)}개 · 밴드 {bw}x{bh}")
    return items


def run_timeline_render(job: dict, work: Path) -> tuple[Path, Path]:
    channel = job.get("channel", "kr")
    voice = job.get("voice") or CHANNEL_VOICE.get(channel, "Puck")
    timeline = job.get("timeline") or []
    if not timeline:
        raise RuntimeError("timeline 이 비어 있습니다.")
    voices = job.get("voices") or {}
    tempo = float(job.get("tts_tempo", 1.0) or 1.0)
    # 2026-12-03 사용자 확정 — 타임라인 기본은 상단 320 / 영상 1240 / 하단 360 클래식 고정.
    #   단, theme 에 3단 프리셋 이름(hook_3tier 등)을 **명시**한 경우만 프리셋 룩으로 그린다
    #   (프리셋은 상단 320 / 영상 1200 / 하단 400 — 프리셋 밴드 좌표와 맞춘다).
    preset = _preset_key(job, quiet=True)
    # 2026-12-12 태희님 지시 — 가로 원본도 중앙 1080×1240 칸을 꺼 채운다(검정 여백 없음)
    fill_mode = str(job.get("media_fill", "")).strip().lower() in ("1", "true", "yes", "on", "fill", "cover")
    media_y, media_h = MEDIA_Y, min(MEDIA_MAX_H, SUB_BAND_TOP - MEDIA_Y)
    bot_y = media_y + media_h
    if preset and TH is not None:
        media_y, media_h, bot_y = TH.TIER_MEDIA_Y, TH.TIER_MEDIA_H, TH.TIER_SUB_TOP
        print(f"[tl:preset] {preset} — 타임라인도 프리셋 룩(상단 320 · 영상 1200 · 하단 400)")
    elif TH is not None and str(job.get("tier_1200") or "").lower() in ("1", "true", "yes", "on"):
        media_y, media_h, bot_y = TH.TIER_MEDIA_Y, TH.TIER_MEDIA_H, TH.TIER_SUB_TOP
        print("[tl:layout] 3단 1200/400 — 상단 320 · 영상 1200 · 하단 400 (tier_1200)")

    entries = []
    for i, e in enumerate(timeline):
        entries.append({
            "i": i,
            "src": int(e.get("src", 0)),
            "start": round(_time_s(e.get("start"), 0.0), 3),
            "dur": round(_time_s(e.get("dur"), 0.0), 3) if e.get("dur") not in (None, "") else None,
            "crop": e.get("crop"),
            "punch": float(e.get("punch", 0) or 0),
            # 2026-12-12: 중앙 밴드를 검정 없이 꺼 채우기(cover) — job 전역 또는 컷별
            "fill": bool(e.get("fill", False)),
            "fill_x": float(e.get("fill_x", 0.5) if e.get("fill_x") not in (None, "") else 0.5),
            "sub": (e.get("sub") or "").strip(),
            "color": (e.get("color") or "gold").strip().lower(),
            "voice": (e.get("voice") or "").strip(),
            "w": float(e.get("w", 1) or 1),
            "say": (e.get("say") or "").strip(),
            "audio": (e.get("audio") or ("tts" if (e.get("voice") or e.get("say")) else "mute")).strip().lower(),
            "vol": float(e.get("vol", 1.0) or 0),
            # bed: 나레이션 컷에서도 원본 현장음을 아래에 깔아 주는 볼륨(0~1). 0이면 기존과 동일.
            "bed": float(e.get("bed", 0) or 0),
            "af": (e.get("af") or "").strip(),
            "freeze": bool(e.get("freeze", False)),
            "badges": [b for b in (e.get("badges") or []) if isinstance(b, dict)],
            # ✒️ 밑줄 자막 화자 — 컷의 speaker 또는 job['speakers'][voice]
            "speaker": (e.get("speaker") or "").strip(),
            # 🎬 컷별 전환·모션 지정(선택) — 없으면 job 전체 설정을 따른다
            # transition·motion 은 2026-12-04 폐기 — 받아도 쓰지 않는다
        })

    sources = download_sources(job.get("source_url", ""), work,
                               str(job.get("allow_placeholder", "false")).lower() == "true", 30.0)

    # ── 나레이션 그룹 합성 — TTS 호출은 '화자(그룹)당 1회' ───────────
    #  2026-12-05 사용자 확정: 문장별·컷별 개별 호출 금지. 말하는 컷이 9개여도 대본 전체를
    #  1회 통호출로 합성하고, 합성 뒤 무음 구간으로 컷 경계를 나눈다(split_by_silence).
    groups: dict[str, dict] = {}
    for e in entries:
        if e["voice"]:
            groups.setdefault(e["voice"], {"items": []})["items"].append(e)
        elif e["say"]:
            groups.setdefault(NARRATION_KEY, {"items": []})["items"].append(e)
            e["voice"] = NARRATION_KEY

    tracks = job.get("voice_tracks") or {}

    def _join_say(items: list[dict]) -> str:
        """컷 문장들을 한 번에 읽힐 대본으로 잇는다 — 문장 끝에 마침표가 없으면 붙여 호흡을 만든다."""
        parts = []
        for x in items:
            t = (x.get("say") or "").strip()
            if not t:
                continue
            if t[-1] not in ".!?。！？…":
                t += "."
            parts.append(t)
        return " ".join(parts)

    # ⚡ 자막 교체 모드(reuse_base) — 캐시된 클린 컷이 있으면 TTS·컷편집을 건너뛴다
    base_dir = base_cache_dir(job)
    reuse_ok = False
    if job.get("reuse_base"):
        try:
            meta = json.loads((base_dir / "base_meta.json").read_text(encoding="utf-8"))
            durs = meta.get("durs") or []
            if (base_dir / "tl_video.mp4").exists() and len(durs) == len(entries):
                for e, d in zip(entries, durs):
                    e["dur"] = round(float(d), 3)
                shutil.copy2(base_dir / "tl_video.mp4", work / "tl_video_base.mp4")
                if (base_dir / "tl_voice.wav").exists():
                    shutil.copy2(base_dir / "tl_voice.wav", work / "tl_voice_base.wav")
                groups.clear()          # 아래 TTS 루프를 비운다
                reuse_ok = True
                print(f"[base] 자막 교체 모드 — 캐시 {base_dir.name} 재사용 (다운로드·컷편집·TTS 생략)")
            else:
                print(f"[base] 캐시 길이 불일치({len(durs)} != 컷 {len(entries)}) → 전체 렌더")
        except Exception as _ex:  # noqa: BLE001
            print(f"[base] 캐시 재사용 불가({type(_ex).__name__}) → 전체 렌더")

    for key, g in groups.items():
        text = voices.get(key) or _join_say(g["items"])
        raw = work / f"tl_tts_{key}.wav"
        track = str(tracks.get(key, "")).strip()
        if track:  # 이미 만들어 둔 나레이션(드라이브) — TTS 한도와 무관하게 그대로 쓴다
            fid = track[6:] if track.startswith("drive:") else ""
            if not fid and Path(track).is_file():   # 로컬 시험 렌더용
                shutil.copy(track, raw)
                ok = True
            else:
                ok = download_from_drive_oauth(fid, raw) if fid else download_one_source(track, raw)
            if not ok or not raw.exists():
                raise RuntimeError(f"나레이션 트랙 '{key}' 를 내려받지 못했습니다: {track}")
            print(f"[tl:{key}] voice_tracks 사용")
        else:
            if not text.strip():
                raise RuntimeError(f"나레이션 '{key}' 의 문장이 없습니다.")
            synthesize_tts(text, voice, channel, raw, trim=True)
        g["len"] = probe_duration(raw) / max(0.01, tempo)
        g["raw"] = raw
        segs = None
        # 통호출한 나레이션을 무음으로 문장 경계에 맞춰 자른다(작성자가 dur 를 지정한 컷은 그 값을 존중).
        if key == NARRATION_KEY and len(g["items"]) > 1 and all(x["dur"] is None for x in g["items"]):
            segs = split_by_silence(raw, len(g["items"]))   # 합성 WAV 실제 시간 기준
            for x, (st, en) in zip(g["items"], segs):
                x["dur"] = round(max(0.4, (en - st) / max(0.01, tempo)), 3)
            # 마지막 컷은 합성 길이에 정확히 맞춰 atempo 없이 경계를 유지한다
            used = sum(x["dur"] for x in g["items"][:-1])
            g["items"][-1]["dur"] = round(max(0.4, g["len"] - used), 3)
            print("[tl:align] 무음 경계로 컷 길이 배분: " +
                  " · ".join(f"{x['dur']:.2f}s" for x in g["items"]))
        g["align"] = segs
        total_w = sum(x["w"] for x in g["items"]) or 1.0
        for x in g["items"]:
            if x["dur"] is None:
                x["dur"] = round(g["len"] * x["w"] / total_w, 3)
        g["dur"] = sum(x["dur"] for x in g["items"])
        fitted = work / f"tl_fit_{key}.wav"
        _tl_fit_wav(raw, g["dur"], fitted, tempo)
        g["fitted"] = fitted
        print(f"[tl:{key}] tts {g['len']:.2f}s → 컷 {len(g['items'])}개 {g['dur']:.2f}s")

    for e in entries:
        if e["dur"] is None or e["dur"] <= 0:
            raise RuntimeError(f"timeline #{e['i'] + 1} 의 길이를 알 수 없습니다(dur 또는 voice 필요).")
    total = round(sum(e["dur"] for e in entries), 3)
    print(f"[tl] 컷 {len(entries)}개 · 총 {total:.2f}s · 소스 {len(sources)}개")

    # ── 🎬 전환·모션 없음 (2026-12-04 사용자 지시: 효과 엔진 전면 폐기) ──
    #   job 에 transition/motion 값이 남아 있어도 무시한다. 컷은 잘라 붙일 뿐
    #   원본 타임스탬프를 그대로 이어 재생하고, 전환·줌패닝은 쓰지 않는다.
    tx_plan = None
    if job.get("transition") not in (None, "", "none") or job.get("motion") not in (None, "", "none"):
        print("[tx] transition/motion 요청은 폐기됨 — 무전환으로 렌더합니다", file=sys.stderr)

    # ── 컷 영상·오디오 만들기 ──────────────────────────────────
    video_parts, audio_parts = [], []
    for e in ([] if reuse_ok else entries):
        src = sources[e["src"] % len(sources)]
        vout = work / f"tl_v_{e['i']:02d}.mp4"
        tp = None
        xt = 0.0
        pre = 0.0
        mv = ""
        vf = _tl_media_vf(media_h, e["crop"], e["punch"], e["dur"], motion=mv,
                          fill=(fill_mode or e["fill"]), fill_x=e["fill_x"])
        if xt - pre > 0.001:        # 원본 앞부분이 모자라면 첫 프레임을 복제해 채운다
            vf += f",tpad=start_mode=clone:start_duration={xt - pre:.3f}"
        seg_len = e["dur"] + xt
        if e["freeze"]:
            png = work / f"tl_freeze_{e['i']:02d}.png"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{e['start']:.3f}",
                            "-i", str(src), "-frames:v", "1", str(png)], check=True)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(png),
                            "-t", f"{seg_len:.3f}", "-vf", vf, "-an",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                            "-pix_fmt", "yuv420p", str(vout)], check=True)
        else:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{e['start'] - pre:.3f}",
                            "-t", f"{seg_len:.3f}", "-i", str(src), "-an", "-vf", vf,
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                            "-pix_fmt", "yuv420p", str(vout)], check=True)
        video_parts.append(vout)

        aout = work / f"tl_a_{e['i']:02d}.wav"
        if e["audio"] == "orig":
            _tl_orig_wav(src, e["start"], e["dur"], aout, e["vol"], e["af"])
        elif e["voice"] and e["audio"] != "mute":
            g = groups[e["voice"]]
            off = 0.0
            for x in g["items"]:
                if x["i"] == e["i"]:
                    break
                off += x["dur"]
            _tl_slice(g["fitted"], off, e["dur"], aout)
            if e["bed"] > 0.001:
                # 원본 현장음을 나레이션 아래에 깔고, 나레이션이 나올 때만 살짝 눌러 준다(사이드체인)
                # 원본 현장음이 작은 영상이 많아, bed 는 '나레이션보다 20log10(bed) dB 아래'로 자동 레벨을 맞춘다.
                bed = work / f"tl_bed_{e['i']:02d}.wav"
                _tl_orig_wav(src, e["start"], e["dur"], bed, 1.0, e["af"])
                v_db, b_db = _mean_volume_db(aout), _mean_volume_db(bed)
                if v_db is not None and b_db is not None:
                    # bed 0.4 → 나레이션보다 약 -8dB (들리되 말소리를 가리지 않는 정도)
                    gain = (v_db + 20 * math.log10(max(0.02, e["bed"]))) - b_db
                else:
                    gain = 20 * math.log10(max(0.02, e["bed"]))
                gain = max(-12.0, min(30.0, gain))
                mixed = work / f"tl_mix_{e['i']:02d}.wav"
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(aout), "-i", str(bed),
                                "-filter_complex",
                                "[0:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,asplit=2[v1][vk];"
                                f"[1:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={gain:.2f}dB[b0];"
                                "[b0][vk]sidechaincompress=threshold=0.09:ratio=2:attack=20:release=300[bd];"
                                "[v1][bd]amix=inputs=2:duration=first:normalize=0[a]",
                                "-map", "[a]", "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000",
                                str(mixed)], check=True)
                aout = mixed
                print(f"[tl] 컷 #{e['i'] + 1} 나레이션 + 원본 현장음 {int(e['bed'] * 100)}% 믹싱 "
                      f"(현장음 {gain:+.1f}dB 조정)")
        else:
            if e["bed"] > 0.001:
                _tl_orig_wav(src, e["start"], e["dur"], aout, 1.0, e["af"])
                b_db = _mean_volume_db(aout)
                if b_db is not None:
                    gain = max(-12.0, min(30.0, (-22.0 + 20 * math.log10(max(0.02, e["bed"]))) - b_db))
                    tmp = work / f"tl_bedg_{e['i']:02d}.wav"
                    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(aout), "-af",
                                    f"volume={gain:.2f}dB", "-c:a", "pcm_s16le", str(tmp)], check=True)
                    aout = tmp
            else:
                _tl_silence(e["dur"], aout)
        audio_parts.append(aout)

    # ── 이어 붙이기 ────────────────────────────────────────────
    #   🎬 전환이 있으면 xfade 로 잇는다(컷 경계는 계획된 누적 시간 그대로).
    #   실패하면 안에서 무전환 concat 으로 폴백해 본편이 날아가지 않게 한다.
    if reuse_ok:      # 캐시에서 온 클린 컷·오디오를 그대로 이어 붙이기 입력으로 쓴다
        video_parts = [work / "tl_video_base.mp4"]
        audio_parts = [work / "tl_voice_base.wav"]

    concat_vid = work / "tl_video.mp4"
    joined = False
    if tx_plan and len(video_parts) > 1:
        joined = TX.build_xfade_video(video_parts, [e["dur"] for e in entries], tx_plan,
                                      concat_vid, W, media_h, pre_padded=True, total=total)
    if not joined:
        vlist = work / "tl_concat_v.txt"
        vlist.write_text("\n".join(f"file '{p.resolve()}'" for p in video_parts), encoding="utf-8")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(vlist),
                        "-c", "copy", str(concat_vid)], check=True)

    alist = work / "tl_concat_a.txt"
    alist.write_text("\n".join(f"file '{p.resolve()}'" for p in audio_parts), encoding="utf-8")
    voice_wav = work / "tl_voice.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(alist),
                    "-c", "copy", str(voice_wav)], check=True)

    # ⚡ 클린 베이스 캐시 저장 — 상단 제목·하단 자막을 얹기 '전' 상태(중단 영상 + 오디오 믹스)
    if job.get("base_cache") and not reuse_ok and (work / "tl_video.mp4").exists():
        try:
            base_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(work / "tl_video.mp4", base_dir / "tl_video.mp4")
            if (work / "tl_voice.wav").exists():
                shutil.copy2(work / "tl_voice.wav", base_dir / "tl_voice.wav")
            (base_dir / "base_meta.json").write_text(json.dumps(
                {"durs": [round(e["dur"], 3) for e in entries], "total": total,
                 "channel": channel, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")},
                ensure_ascii=False), encoding="utf-8")
            print(f"[base] 클린 베이스 캐시 저장 {base_dir.name} ({total:.2f}s)")
        except Exception as _ex:  # noqa: BLE001
            print(f"[base] 캐시 저장 실패({type(_ex).__name__}: {_ex})")

    # ── 상·하단 띠·자막 (기본 클래식 · 프리셋을 고른 타임라인은 프리셋 룩) ──────
    job_text = job.get("script") or " ".join(voices.get(k, "") for k in voices)
    top1 = job.get("top_line1", "")
    top2 = job.get("top_line2", "")
    top_png, bot_png = work / "tl_top.png", work / "tl_bot.png"
    parts = _spec = None
    stat_png = stat_img = None
    if preset:
        # 🎞️ 프리셋 타임라인 — 상·하단 밴드·자막·POINT 카드를 시안 룩으로
        seed = entries[0]["sub"] if entries else ""
        parts, why = _theme_parts(job, seed)
        _spec = _theme_spec(job, seed)
        if not job.get("time_label"):
            job["time_label"] = f"{int(total) // 60:02d}:{int(total) % 60:02d}"
            _spec["time_label"] = job["time_label"]
        TH.render_top_band(parts.title, _spec, channel).save(top_png)
        TH.render_sub_band(parts.caption, channel, _spec).save(bot_png)
        stat_img = TH.render_stat_block(parts.stat, _spec, channel)
        if stat_img is not None:
            stat_png = work / "tl_stat.png"
            stat_img.save(stat_png)
        print(f"[tl:preset] 밴드 {parts} ({why}) · POINT 카드 {'있음' if stat_png else '없음'}")
    else:
        if str(job.get("title_flat") or "").lower() in ("1", "true", "yes", "on"):
            make_top_band_flat(top1, top2, channel, top_png)
        else:
            make_top_band(top1, top2, channel, top_png)
        _bl = job.get("bottom_band")
        if _bl is True or str(_bl).strip().lower() in ("true", "auto", "채널명"):
            _bl = THEME_CHANNEL_LABEL.get(channel, "")
        make_bottom_band(bot_y, bot_png, str(_bl or ""))

    sub_font = find_sub_font(channel)
    sub_style = "sk" if is_sk_channel(channel) else "safe"
    if _plain_sub(job):
        sub_style = "plain"
    span_items: list[tuple[str, float, float]] = []
    span_colors: list = []
    t = 0.0
    for e in entries:
        if e["sub"]:
            span_items.append((e["sub"], round(t, 3), round(t + e["dur"], 3)))
            span_colors.append(GOLD if e["color"] == "gold" else WHITE)
        t += e["dur"]

    subs_mov = None
    subs_y = TL_SUB_Y
    sub_items: list[tuple[Path, float, float, int]] = []   # (png, 시작, 끝, y) — FX 없는 경우의 옛 경로
    ul_mov = None
    if _ul_on(job):
        # ✒️ 밑줄 자막 — 프리셋·FX·정지PNG 어느 경로든 자막만 이 레이어로 바꾼다
        _rows, _t = [], 0.0
        for e in entries:
            if e["sub"]:
                _rows.append({"text": e["sub"], "start": round(_t, 3), "end": round(_t + e["dur"], 3),
                              "speaker": UL.speaker_for_timeline(job, e, e["i"])})
            _t += e["dur"]
        _ul_top = int(job.get("sub_band_top") or bot_y)
        _ul_bot = int(job.get("sub_band_bottom") or H)
        ul_mov = UL.caption_layer(job, UL.items_from_spans_dicts(job, _rows), total,
                                  work / "ul_subs.mov", band_top=_ul_top, band_bottom=_ul_bot)
    if ul_mov is not None:
        subs_mov, subs_y = ul_mov
        print(f"[tl:ul] 밑줄 자막 {len(span_items)}개 (띠 {bot_y}~{H})")
    elif preset and span_items:
        # 프리셋 자막 — 하단 밴드 안 고대비 박스(훅·게이지 등 프리셋 좌표 그대로)
        for i, (txt, st, en) in enumerate(span_items):
            cap, cy = TH.render_tier_caption(parts.caption, txt, _cap_hl(job, txt), channel)
            cp = work / f"tl_cap_{i:02d}.png"
            cap.save(cp)
            sub_items.append((cp, st, en, cy))
        print(f"[tl:preset] 프리셋 자막 {len(sub_items)}장 (y={sub_items[0][3] if sub_items else 0})")
    elif FX is not None and span_items:
        # 클래식 하단 검은 띠 그대로 위에, 말풍선 유리 필 + 팝인 모션 + 핵심어 하이라이트
        subs_mov = FX.render_subtitle_overlay(
            span_items, sub_font, total, work / "tl_subs.mov", style=sub_style,
            band_top=TL_SUB_Y, band_h=TL_SUB_H, sub_center=SUB_CENTER,
            channel=channel, deco=False, colors=span_colors)
        print(f"[tl:sub] 말풍선 자막 {len(span_items)}장 · 팝인·핵심어 하이라이트 (띠 {TL_SUB_Y}~{TL_SUB_Y + TL_SUB_H})")
    else:
        if FX is None:
            print("[tl:sub] shorts_fx 가 없어 정지 자막 PNG 로 대체합니다", file=sys.stderr)
        t = 0.0
        for e in entries:
            if e["sub"]:
                sp = work / f"tl_sub_{e['i']:02d}.png"
                make_subtitle_png(e["sub"], sub_font, sp, sub_style,
                                  color=GOLD if e["color"] == "gold" else WHITE)
                # 자막 띠만 잘라 작은 PNG 로 — 1080x1920 풀프레임 24장을 얹으면 메모리가 터진다
                small = work / f"tl_sub_{e['i']:02d}_c.png"
                with Image.open(sp) as im:
                    im.crop((0, TL_SUB_Y, W, TL_SUB_Y + TL_SUB_H)).save(small)
                sub_items.append((small, t, t + e["dur"], TL_SUB_Y))
            t += e["dur"]

    badge_items = render_tl_badges(entries, sub_font if channel == "jp" else find_top_font(channel),
                                   media_y, media_h, work)

    inputs = ["-i", str(concat_vid), "-i", str(voice_wav)]
    n_in = 2
    # 밴드 PNG 는 전체 길이만큼 반복 입력한다 — 마지막 꼬리(freeze) 컷에서 제목 띠가
    #   빈 프레임과 함께 사라지던 현상을 막는다(2026-12-11).
    _band_t = f"{total:.3f}"
    inputs += ["-loop", "1", "-t", _band_t, "-i", str(top_png),
               "-loop", "1", "-t", _band_t, "-i", str(bot_png)]
    top_idx, bot_idx = n_in, n_in + 1
    n_in += 2
    stat_idx = None
    if stat_png is not None:
        stat_idx = n_in
        inputs += ["-i", str(stat_png)]
        n_in += 1
    # ── 영상 영역 하단 그라데이션(원본 방송 자막 가림 + 자막 가독성). job.media_grad_bottom=true 일 때만.
    grad_idx = None
    grad_h = 0
    if str(job.get("media_grad_bottom") or "").lower() in ("1", "true", "yes", "on"):
        try:
            grad_h = max(40, min(media_h, int(job.get("media_grad_h") or 190)))
        except (TypeError, ValueError):
            grad_h = 190
        _gp = work / "tl_media_grad.png"
        _g = Image.new("RGBA", (W, grad_h), (0, 0, 0, 0))
        _gd = ImageDraw.Draw(_g)
        _full = max(1.0, grad_h * 0.5)
        for _y in range(grad_h):
            _a = int(255 * min(1.0, _y / _full) ** 0.9)
            _gd.line([(0, _y), (W, _y)], fill=(0, 0, 0, _a))
        _g.save(_gp)
        grad_idx = n_in
        inputs += ["-i", str(_gp)]
        n_in += 1
        print(f"[tl:grad] 영상 하단 {grad_h}px 그라데이션")
    sub_base = n_in
    if subs_mov is not None:
        inputs += ["-i", str(subs_mov)]
        n_in += 1
    else:
        for sp, _, _, _ in sub_items:
            inputs += ["-i", str(sp)]
            n_in += 1
    badge_base = n_in
    for mov, _, _, _, _ in badge_items:
        inputs += ["-i", str(mov)]
        n_in += 1
    # 마지막 1.5초 구독·좋아요 아웃트로 — 자막 띠 바로 위에 얹는다
    _no_outro = str(job.get("no_outro") or "").lower() in ("1", "true", "yes", "on")
    outro = None if _no_outro else build_outro_overlay(total, channel, work, bot_y, "tl_outro")
    outro_idx = None
    if outro is not None:
        outro_idx = n_in
        inputs += ["-i", str(outro[0])]
        n_in += 1
    bgm_pick = pick_bgm(job.get("bgm", "auto"), channel, job_text)
    bgm_idx = None
    if bgm_pick:
        bgm_idx = n_in
        inputs += ["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])]
        n_in += 1
        print(f"[tl] bgm {bgm_pick[1]} (start={bgm_pick[2]}s)")

    # 🎯 지정 시각 효과음 — payload 에 적은 곳에만 울린다(없으면 무음 트랙도 만들지 않는다)
    sfx_idx = None
    _sfx_ev = _sfx_points(job)
    if _sfx_ev and FX is not None and hasattr(FX, "build_sfx_points"):
        try:
            _sfx_vol = float(job.get("sfx_volume", 0.35) or 0.35)
        except (TypeError, ValueError):
            _sfx_vol = 0.35
        _sfx_wav = FX.build_sfx_points(_sfx_ev, total, work / "sfx_points.wav", master=_sfx_vol)
        sfx_idx = n_in
        inputs += ["-i", str(_sfx_wav)]
        n_in += 1

    hv = hits_vf(media_h, _fx_hits(job))
    fc = []
    if hv:
        fc.append(f"[0:v]{hv}[med]")
    fc += [f"color=c=#000000:s={W}x{H}:r={FPS}:d={total:.3f}[bg]",
           f"[bg][{'med' if hv else '0:v'}]overlay=0:{media_y}:shortest=1[v0]",
           f"[v0][{top_idx}:v]overlay=0:0[v1]",
           f"[v1][{bot_idx}:v]overlay=0:{bot_y}[v2]"]
    prev = "v2"
    if grad_idx is not None:
        fc.append(f"[v2][{grad_idx}:v]overlay=0:{media_y + media_h - grad_h}[vg]")
        prev = "vg"
    if stat_idx is not None and stat_img is not None:
        # POINT 카드 — 첫 컷(훅)에서만. 이후 컷의 유리 배지와 자리가 겹치지 않게 한다.
        sx, sy = TH.preset_stat_xy(parts.stat, stat_img, _spec)
        first_badge = next((b[3] for b in badge_items if b[3] > 0.3), None)
        stat_end = min(total, first_badge if first_badge else total)
        fc.append(f"[{prev}][{stat_idx}:v]overlay={sx}:{sy}:enable='lt(t,{stat_end:.3f})'[vst]")
        print(f"[tl:preset] POINT 카드 xy=({sx},{sy}) · 0~{stat_end:.2f}s")
        prev = "vst"
    if subs_mov is not None:
        # 자막 mov 하나를 전체 구간에 얹는다 — 팝인·페이드아웃은 mov 안에 이미 들어 있다
        fc.append(f"[{prev}][{sub_base}:v]overlay=0:{subs_y}:eof_action=pass[vsub]")
        prev = "vsub"
    else:
        for i, (_, st, en, sy) in enumerate(sub_items):
            nxt = f"vs{i}"
            fc.append(f"[{prev}][{sub_base + i}:v]overlay=0:{sy}:"
                      f"enable='gte(t,{st:.3f})*lt(t,{en:.3f})'[{nxt}]")
            prev = nxt

    # 컷별 팝업 그래픽 — 컷 구간에만, 시작 시각으로 시각을 밀어(pts) 팝인 애니메이션을 살린다
    for j, (_, bx, by, st, en) in enumerate(badge_items):
        idx = badge_base + j
        fc.append(f"[{idx}:v]setpts=PTS+{st:.3f}/TB,format=rgba[bd{j}]")
        nxt = f"vb{j}"
        fc.append(f"[{prev}][bd{j}]overlay={bx}:{by}:eof_action=pass:"
                  f"enable='gte(t,{st:.3f})*lt(t,{en:.3f})'[{nxt}]")
        prev = nxt

    # 마지막 1.5초 아웃트로(구독·좋아요) — 자막 띠 위, 배지보다 항상 위에 깔린다
    if outro_idx is not None:
        prev = _overlay_outro(fc, prev, outro_idx, outro[1])

    # 자동 덕킹: 나레이션·인터뷰 육성이 나올 때 BGM 을 눌러 준다
    #   (2026-12-04 폐기) 합성 효과음(sfx) 자동 트랙 제거 — 나레이션 + BGM + (지정 효과음)만 섞는다.
    if bgm_idx is None and sfx_idx is None:
        fc.append("[1:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                  + _fixed_gain_chain() + "[aout]")
    else:
        mix_ins = []
        if bgm_idx is not None:
            fc.append("[1:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,asplit=2[vo][vk]")
            fc.append(f"[{bgm_idx}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                      f"volume={bgm_pick[3]:.3f}[bgm0]")
            fc.append("[bgm0][vk]sidechaincompress=threshold=0.035:ratio=9:attack=6:release=280[bgmd]")
            mix_ins += ["[vo]", "[bgmd]"]
        else:
            fc.append("[1:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo[vo]")
            mix_ins.append("[vo]")
        if sfx_idx is not None:
            fc.append(f"[{sfx_idx}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo[sfxp]")
            mix_ins.append("[sfxp]")
        fc.append(f"{''.join(mix_ins)}amix=inputs={len(mix_ins)}:duration=first:normalize=0,"
                  + _fixed_gain_chain() + "[aout]")

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    if os.environ.get("SHORTS_DEBUG_FILTER"):
        print("[debug] inputs:", " ".join(inputs))
        print("[debug] filter:", ";".join(fc))
    r = subprocess.run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc),
                        "-map", f"[{prev}]", "-map", "[aout]",
                        *_enc_vargs_tl(),
                        "-c:a", "aac", "-aac_coder", "fast", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                        "-t", f"{total:.3f}", "-movflags", "+faststart", str(out_mp4)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("[tl] final ffmpeg stderr:\n" + (r.stderr or "")[-3000:], file=sys.stderr)
        raise RuntimeError("최종 합성 실패")

    out_thumb = OUT_DIR / "thumb.png"
    thumb_src = work / "tl_thumb.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "0.05", "-i", str(out_mp4),
                    "-frames:v", "1", str(thumb_src)], check=True)
    shutil.copy(thumb_src, out_thumb)
    if preset:
        # 🖼️ 풀화면 커버 — 밴드·자막이 박히지 않은 컷 영상에서 프레임을 뽑아 글씨 겹침을 막는다
        _emit_cover(job, work, channel, out_mp4, out_thumb,
                    [entries[0]["sub"] if entries else ""], frame_src=concat_vid)
    print(f"[tl] done {out_mp4} ({out_mp4.stat().st_size} bytes)")
    return out_mp4, out_thumb


def _job_from_script(job: dict) -> dict:
    """워크플로 입력칸을 그대로 쓰기 위해, script 칸에 실어 보낸 job JSON(TLJOB:<base64>)을 읽는다.

    쇼츠 제작실 화면은 정해진 입력만 넘길 수 있어서, 타임라인처럼 긴 설정은
    'script' 칸에 TLJOB:<base64(JSON)> 형태로 실어 보낸다.
    """
    raw = (job.get("script") or "").strip()
    tag = "TLJOB:"
    if not raw.startswith(tag):
        return job
    try:
        payload = raw[len(tag):].strip()
        pad = "=" * (-len(payload) % 4)
        emb = json.loads(base64.urlsafe_b64decode(payload + pad).decode("utf-8"))
    except Exception as e:
        print(f"[job] TLJOB 해석 실패: {e}", file=sys.stderr)
        return job
    if not isinstance(emb, dict) or not emb.get("timeline"):
        return job
    merged = dict(job)
    merged.update(emb)
    print(f"[job] script 로 넘어온 타임라인 job 사용 (컷 {len(merged['timeline'])}개)")
    return merged


def _prepend_cover(mp4: Path, cover: Path, secs: float = 0.18) -> None:
    """영상 맨 앞에 썸네일 커버 프레임 0.18초를 붙인다(소리는 0.18초 무음 패딩)."""
    tmp = mp4.with_name(mp4.stem + "_cover.mp4")
    fc = (f"[1:v]fps={FPS},scale={W}:{H},setsar=1,format=yuv420p[c];"
          f"[0:v]fps={FPS},setsar=1,format=yuv420p[v0];"
          f"[c][v0]concat=n=2:v=1:a=0[v];"
          f"[2:a][0:a]concat=n=2:v=0:a=1[a]")
    r = subprocess.run([
        "ffmpeg", "-y", "-i", str(mp4), "-loop", "1", "-t", f"{secs:.3f}", "-i", str(cover),
        "-f", "lavfi", "-t", f"{secs:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
        "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
        *_enc_vargs(),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(tmp),
    ], capture_output=True, text=True)
    if r.returncode == 0 and tmp.exists():
        tmp.replace(mp4)
        print(f"[cover] 첫 {secs:.2f}초 썸네일 커버 프레임 삽입")
    else:
        print("[cover] prepend 실패 — 원본 유지:\n" + (r.stderr or "")[-1200:], file=sys.stderr)


def _emit_cover(job: dict, work: Path, channel: str, mp4: Path, thumb: Path,
                subs: list[str], frame_src: Path | None = None) -> Path:
    """🎨 풀화면 썸네일/커버 PNG — cover=off 면 안 만들고, cover_prepend 면 영상 앞에 붙인다.

    job["cover"]      = auto(기본) | off | hook_full | news_full | cine_full
    job["thumb_style"]= 커버 종류 강제 지정(선택)  ·  job["cover_prepend"] = 1/true
    frame_src        = 배경 프레임을 뺄 영상(기본: 완성 MP4). 타임라인처럼 밴드가 이미
                       박힌 MP4 대신 밴드 없는 컷 영상을 주면 커버에 글씨가 겹치지 않는다.
    """
    if TH is None or not hasattr(TH, "render_full_cover"):
        return thumb
    mode = str(job.get("cover") if job.get("cover") is not None
               else os.environ.get("SHORTS_COVER", "auto")).strip().lower()
    if mode in ("off", "none", "no", "0", "false"):
        return thumb
    spec = _theme_spec(job, subs[0] if subs else "")
    text = " ".join([str(job.get("top_line1") or ""), str(job.get("top_line2") or ""),
                     str(job.get("tag") or ""), str(job.get("script") or "")[:200]])
    kind = TH.resolve_cover_kind(job.get("thumb_style") or mode, text)
    frame = work / "cover_src.png"
    src = frame_src if (frame_src is not None and Path(frame_src).exists()) else mp4
    subprocess.run(["ffmpeg", "-y", "-ss", "1.2" if src is not mp4 else "0.4", "-i", str(src),
                    "-vframes", "1", str(frame)], capture_output=True)
    if not frame.exists():
        frame = thumb
    out = OUT_DIR / "cover.png"
    try:
        TH.render_full_cover(kind, spec, frame, out, channel)
        print(f"[cover] {kind} → {out}")
    except Exception as e:              # 커버 때문에 본편이 날아가면 안 된다
        print(f"[cover] 커버 생성 실패 — 건너뜀: {e}", file=sys.stderr)
        return thumb
    prepend = str(job.get("cover_prepend") or os.environ.get("SHORTS_COVER_PREPEND", ""))
    if prepend.strip().lower() in ("1", "true", "yes", "on"):
        _prepend_cover(mp4, out)
    return thumb


# ── 리센뉴스 새 포맷(2026-12-05) — 기울임 없는 2줄 제목 (1줄 흰색 / 2줄 노랑 #F4CE09, 92px)
def make_top_band_flat(line1: str, line2: str, channel: str, out_png: Path) -> None:
    im = Image.new("RGBA", (W, TOP_H), (0, 0, 0, 255))
    font_path = find_top_font(channel)
    d = ImageDraw.Draw(im)

    def measure(text: str, f) -> float:
        words = [w for w in text.split() if w]
        if not words:
            return 0.0
        gap = f.size * 0.26
        return sum(d.textlength(w, font=f) for w in words) + gap * (len(words) - 1)

    def fit(text: str, px: int = 92, max_w: int = 980):
        size = px
        while size > 40:
            f = ImageFont.truetype(font_path, size)
            if measure(text, f) <= max_w:
                return f
            size -= 2
        return ImageFont.truetype(font_path, 40)

    def draw_line(text: str, f, col, cy: float) -> None:
        words = [w for w in text.split() if w]
        if not words:
            return
        gap = f.size * 0.26
        widths = [d.textlength(w, font=f) for w in words]
        total = sum(widths) + gap * (len(words) - 1)
        x = (W - total) / 2
        for w, wd in zip(words, widths):
            d.text((x, cy), w, font=f, fill=col, anchor="lm")
            x += wd + gap

    items = []
    if (line1 or "").strip():
        t1 = line1.strip()
        items.append((t1, fit(t1), (255, 255, 255, 255)))
    if (line2 or "").strip():
        t2 = line2.strip()
        items.append((t2, fit(t2), (244, 206, 9, 255)))
    if not items:
        im.save(out_png)
        return
    line_h = [int(f.size * 1.16) for _, f, _ in items]
    total_h = sum(line_h)
    y = max(16, (TOP_H - total_h) // 2)
    for (txt, f, col), lh in zip(items, line_h):
        draw_line(txt, f, col, y + lh / 2)
        y += lh
    im.save(out_png)


def main() -> None:
    job_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("job.json")
    job = _job_from_script(json.loads(job_path.read_text(encoding="utf-8")))
    global ENCODE_SPEED
    ENCODE_SPEED = speed_from_job(job)
    print(f"[enc] speed={ENCODE_SPEED}" + (" (mediacodec ok)" if ENCODE_SPEED == "hw" and hw_encoder_ok() else ""))

    channel = job.get("channel", "kr")
    work = OUT_DIR / "_work"
    work.mkdir(parents=True, exist_ok=True)
    layout = _layout_mode(job)              # 프리셋이면 3tier, 아니면 클래식 3단 고정
    fancy = _fx_enabled(job)                # 가운데 영상 효과만 옵션
    stat_theme = _center_stat_part(job)     # 테마는 가운데 숫자 배지 룩에만
    preset = _preset_key(job)               # 🎞️ 3단 프리셋(상·하단 띠 디자인까지)
    if preset:
        print(f"[preset] 3단 프리셋 렌더 — {preset} (top 320 · video 1200 · sub 400)")
    elif job.get("title_theme") or job.get("caption_theme"):
        print("[theme] title_theme·caption_theme 은 무시 — 상·하단 띠는 클래식 고정", file=sys.stderr)

    if job.get("timeline"):
        out_mp4, out_thumb = run_timeline_render(job, work)
        print(f"[done] {out_mp4} ({out_mp4.stat().st_size} bytes), {out_thumb}")
        return

    if is_sk_channel(channel):
        out_mp4, out_thumb = run_sk_render(job, work, fancy, layout)
        print(f"[done] {out_mp4} ({out_mp4.stat().st_size} bytes), {out_thumb}")
        return

    voice = job.get("voice") or CHANNEL_VOICE.get(channel, "Puck")
    script = job["script"]
    top1 = job.get("top_line1", "")
    top2 = job.get("top_line2", "")
    source_url = job.get("source_url", "")
    bgm_opt = job.get("bgm", "auto")
    allow_placeholder = str(job.get("allow_placeholder", "false")).lower() == "true"
    start_at = parse_start_time(job.get("start_time") or os.environ.get("START_TIME", ""))

    media_y = MEDIA_Y
    media_h = min(MEDIA_MAX_H, SUB_BAND_TOP - media_y)
    bot_y = media_y + media_h
    print(f"[layout] top=0~{TOP_H} video={media_y}~{bot_y}(h={media_h}) sub_band={bot_y}~{H} sub_center={SUB_CENTER} fx={'fancy' if fancy else 'normal'}")

    tts_wav = work / "tts.wav"
    synthesize_tts(script, voice, channel, tts_wav, trim=True)
    dur = probe_duration(tts_wav)
    print(f"[audio] duration={dur:.2f}s")

    sources = download_sources(source_url, work, allow_placeholder, dur)
    bgm_pick = pick_bgm(bgm_opt, channel, script)
    if bgm_pick:
        print(f"[bgm] selected {bgm_pick[1]} (start={bgm_pick[2]}s, vol={bgm_pick[3]})")

    subs = split_subs(script, job.get("subs", ""))
    sub_font = find_sub_font(channel)
    if not job.get("time_label"):
        job["time_label"] = f"{int(dur // 60):02d}:{int(round(dur % 60)):02d}"

    if preset:
        # 🎞️ 3단 프리셋 — 상단 밴드·하단 밴드·자막·배지를 시안 디자인으로
        parts, why = _theme_parts(job, subs[0] if subs else "")
        if not parts.is_empty():
            print(f"[theme] {parts} ({why}) · 3단 프리셋")
            out_mp4, out_thumb = _render_main_3tier(job, work, tts_wav, dur, sources, bgm_pick,
                                                    channel, subs, parts)
            out_thumb = _emit_cover(job, work, channel, out_mp4, out_thumb, subs)
            print(f"[done] {out_mp4} ({out_mp4.stat().st_size} bytes), {out_thumb}")
            return

    if fancy:
        # 풀블리드·테마 밴드 경로(_render_main_themed·_render_main_3tier)는 쓰지 않는다.
        out_mp4, out_thumb = _render_main_fancy(job, work, tts_wav, dur, sources, bgm_pick,
                                                channel, subs, sub_font, stat_theme=stat_theme)
        out_thumb = _emit_cover(job, work, channel, out_mp4, out_thumb, subs)
        print(f"[done] {out_mp4} ({out_mp4.stat().st_size} bytes), {out_thumb}")
        return

    top_png = work / "top.png"
    bot_png = work / "bot.png"
    make_top_band(top1, top2, channel, top_png)
    make_bottom_band(bot_y, bot_png)

    ul_on = _ul_on(job)     # ✒️ 밑줄 자막이면 자막 PNG 대신 자막 레이어 mov 하나로 얹는다
    weights = [max(1, len(x)) for x in subs]
    total_w = sum(weights)
    sub_files = []
    spans = []
    cut_durs = []
    t = 0.0
    for idx, (txt, w) in enumerate(zip(subs, weights)):
        dt = dur * (w / total_w)
        cut_durs.append(dt)
        sp = None
        if not ul_on:
            sp = work / f"sub_{idx:02d}.png"
            make_subtitle_png(txt, sub_font, sp, "plain" if _plain_sub(job) else "safe")
        sub_files.append((sp, t, t + dt))
        spans.append((txt, t, t + dt))
        t += dt

    # ✂️ 컷 구간 · 크롭/확대 · 원본 소리 (지정이 없으면 기존 동작 그대로)
    cuts = parse_cuts_arg(job.get("cuts"))
    crop = parse_crop(job.get("crop"))
    zoom = parse_zoom(job.get("zoom"))
    orig_vol = parse_volume(job.get("orig_volume"), 0.0)

    concat_vid = work / "multicut.mp4"
    plan = build_multicut_video(sources, cut_durs, media_h, concat_vid, start_at,
                                cuts=cuts, crop=crop, zoom=zoom)
    video_dur = sum(p["dt"] for p in plan)
    total_dur = max(dur, video_dur)

    orig_wav = None
    if orig_vol > 0.001 or any((c.get("volume") is not None and float(c["volume"]) > 0) for c in cuts):
        orig_wav = build_orig_audio(plan, sources, orig_vol, work / "orig.wav")

    ul_mov = None
    if ul_on:
        ul_mov = UL.caption_layer(job, UL.items_from_spans(job, spans), total_dur,
                                  work / "ul_subs.mov", band_top=bot_y, band_bottom=H)

    inputs = ["-i", str(concat_vid), "-i", str(tts_wav), "-i", str(top_png), "-i", str(bot_png)]
    first_sub_idx = 4
    # 마지막 1.5초 구독·좋아요 아웃트로 — 일반 모드에서도 항상 붙는다
    outro_ov = build_outro_overlay(total_dur, channel, work, bot_y, "outro")
    outro_ov_idx = None
    if outro_ov is not None:
        outro_ov_idx = first_sub_idx
        inputs.extend(["-i", str(outro_ov[0])])
        first_sub_idx += 1
    ul_idx = None
    if ul_mov is not None:
        ul_idx = first_sub_idx
        inputs.extend(["-i", str(ul_mov[0])])
        first_sub_idx += 1
    for sp, _, _ in ([] if ul_mov is not None else sub_files):
        inputs.extend(["-i", str(sp)])
    n_sub = 1 if ul_mov is not None else len(sub_files)
    bgm_idx = None
    if bgm_pick:
        bgm_idx = first_sub_idx + n_sub
        inputs.extend(["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])])
    orig_idx = None
    if orig_wav is not None:
        orig_idx = (bgm_idx + 1) if bgm_idx is not None else (first_sub_idx + n_sub)
        inputs.extend(["-i", str(orig_wav)])

    fc = [
        f"color=c=#0c0c0c:s={W}x{H}:r={FPS}:d={total_dur:.3f}[bg]",
        f"[bg][0:v]overlay=0:{media_y}:shortest=1[v0]",
        f"[v0][2:v]overlay=0:0[v1]",
        f"[v1][3:v]overlay=0:{bot_y}[v2]",
    ]
    prev = "v2"
    if ul_idx is not None:
        fc.append(f"[{prev}][{ul_idx}:v]overlay=0:{ul_mov[1]}:eof_action=pass[vul]")
        prev = "vul"
    else:
        for i, (_, st, en) in enumerate(sub_files):
            inp_idx = first_sub_idx + i
            nxt = f"vs{i}"
            fc.append(f"[{prev}][{inp_idx}:v]overlay=0:0:enable='between(t,{st:.3f},{en:.3f})'[{nxt}]")
            prev = nxt

    if outro_ov_idx is not None:
        prev = _overlay_outro(fc, prev, outro_ov_idx, outro_ov[1])

    mix = ["[1:a]"]
    if bgm_idx is not None:
        fc.append(f"[{bgm_idx}:a]volume={bgm_pick[3]}[bgm]")
        mix.append("[bgm]")
    if orig_idx is not None:
        fc.append(f"[{orig_idx}:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo[orig]")
        mix.append("[orig]")
    if len(mix) > 1:
        fc.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:dropout_transition=2,"
                  + _fixed_gain_chain() + "[aout]")
    else:
        fc.append("[1:a]aresample=48000:resampler=soxr,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                  + _fixed_gain_chain() + "[aout]")
    audio_map = "[aout]"
    if orig_wav is not None:
        print(f"[orig] 원본 소리 {int(orig_vol * 100)}% 믹싱")

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"

    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", ";".join(fc),
        "-map", f"[{prev}]", "-map", audio_map,
        *_enc_vargs(),
        *_enc_aargs(),
        "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ]
    subprocess.run(cmd, check=True)
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(1.5, total_dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    print(f"[done] {out_mp4} ({out_mp4.stat().st_size} bytes), {out_thumb}")


def _measure_loudness_norm(path: Path) -> dict:
    """loudnorm 1패스 JSON에서 input_i(통합 라우드니스)·input_tp(트루피크)를 읽는다."""
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0",
                            "-af", "loudnorm=I=-14.5:TP=-2.0:LRA=11:print_format=json",
                            "-f", "null", "-"], capture_output=True, text=True, timeout=900)
        txt = r.stderr or ""
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for key in ("input_i", "input_lra", "input_tp", "input_thresh"):
        m = re.search(rf'"{key}"\s*:\s*"?(-?\d+(?:\.\d+)?)"?', txt)
        if m:
            out[key] = m.group(1)
    return out


def _autofix_out_loudness(mp4: Path, max_tries: int = 2) -> dict:
    """출력 쇼츠 라우드니스 자동 보정 — -14.5 ±0.4 LUFS · TP ≤ -2.0 dBFS (고정 게인 + alimiter, 최대 2회)."""
    res: dict = {"ok": False, "attempts": 0}
    if not mp4.exists():
        return res
    cur = _measure_loudness_norm(mp4)
    if not cur.get("input_i"):
        return res
    for attempt in range(1, max_tries + 1):
        try:
            i_val = float(cur.get("input_i", "nan"))
            tp_val = float(cur.get("input_tp", "nan"))
        except (TypeError, ValueError):
            break
        if abs(i_val - (-14.5)) <= 0.4 and tp_val <= -2.0 + 0.001:
            res["ok"] = True
            break
        gain = (-14.5 - i_val) if abs(i_val - (-14.5)) > 0.4 else 0.0
        gain = max(-12.0, min(12.0, gain))
        af = f"volume={gain:+.2f}dB,alimiter=limit=0.76:attack=5:release=50:level=false"
        tmp = mp4.with_name(mp4.stem + ".heal.mp4")
        try:
            r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4),
                                "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-af", af,
                                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                                "-movflags", "+faststart", str(tmp)],
                               capture_output=True, text=True, timeout=600)
        except Exception:  # noqa: BLE001
            break
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 10000:
            tmp.replace(mp4)
            cur = _measure_loudness_norm(mp4)
            res["attempts"] = attempt
            res["i"] = cur.get("input_i")
            res["tp"] = cur.get("input_tp")
            print(f"[audio] Auto-Heal #{attempt} — gain {gain:+.2f}dB · I={res['i']} LUFS · TP={res['tp']} dBTP")
        else:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            break
    if not res["ok"]:
        try:
            res["ok"] = (abs(float(cur.get("input_i", "nan")) + 14.5) <= 0.4
                         and float(cur.get("input_tp", "nan")) <= -2.0 + 0.001)
        except (TypeError, ValueError):
            pass
    res.setdefault("i", cur.get("input_i"))
    res.setdefault("tp", cur.get("input_tp"))
    return res


def _run_main_with_hw_fallback() -> None:
    """main() 실행 + h264_mediacodec 런타임 실패 시 libx264 1회 재시도 + 출력 라우드니스 자동 보정."""
    global ENCODE_SPEED, _HW_RUNTIME_FAIL
    try:
        main()
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        if ENCODE_SPEED == "hw" and not _HW_RUNTIME_FAIL and hw_encoder_ok():
            _HW_RUNTIME_FAIL = True
            ENCODE_SPEED = "fast"
            print("[enc] ⚠ h264_mediacodec 런타임 실패 → libx264 로 1회 자동 재시도", file=sys.stderr)
            main()
        else:
            raise
    try:
        _autofix_out_loudness(OUT_DIR / "shorts_final.mp4")
    except Exception as e:  # noqa: BLE001
        print(f"[warn] 출력 라우드니스 자동 보정 실패(무시): {e}", file=sys.stderr)


if __name__ == "__main__":
    _run_main_with_hw_fallback()


