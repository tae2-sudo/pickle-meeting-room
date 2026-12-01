#!/usr/bin/env python3
"""GitHub Actions 풀자동 쇼츠 렌더러 v2.
- 일반 채널(kr/jp/rescenews):
  1080x1920, 상단 320 / 미디어 1240 / 하단 360
  하단 자막은 '중앙 영상 아래 검은 띠'(1560~1920) 안 중앙(중심 y=1730) — 초기 업로드 영상과 동일
  TTS 무음 자동 압축(초압축 템포) + 다중 소스/다중 구간 자동 컷 분할(중복 구간 0건) + 브금대통령 BGM
- 숏까뜨(sk/shortkkatte):
  노션 지침서 v4 — 상단 320 / 미디어 1200 / 하단 400
  도입 TTS -> 본편(오디오 에너지 기반 하이라이트 자동 추출, 원본 육성 100%) -> 마무리 TTS (30~45초)
- 모든 채널 공통: 화면 내 출처/BGM 글씨 미표기(유튜브 설명란에만 표기)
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

try:  # 화려한 모션·그래픽(fancy) 레이어 — 없으면 기존 렌더로 자동 폴백
    import shorts_fx as FX
except Exception as _fx_exc:  # pragma: no cover
    FX = None
    print(f"[fx] shorts_fx import failed: {_fx_exc}", file=sys.stderr)

ROOT = Path(__file__).resolve().parent
FONT_DIR = ROOT / "fonts"
BGM_DIR = ROOT / "bgm"
OUT_DIR = Path(os.environ.get("OUT_DIR", "out"))
OUT_DIR.mkdir(parents=True, exist_ok=True)

W, H = 1080, 1920
TOP_H = 320
FPS = 30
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
TTS_MODEL = "gemini-2.5-flash-preview-tts"
CHANNEL_VOICE = {
    "kr": "Puck",
    "jp": "Umbriel",
    "sk": "Umbriel",
    "shortkkatte": "Umbriel",
    "rescenews": "Puck",
}

# ── BGM 14곡 ──────────────────────────────────────────────────
# 1) 브금대통령(기존 4곡) · 2) Pixabay Music 무료·상업용 음원 10곡(로그인 없이 받은 실제 MP3)
#   파일명은 render/bgm/ 에 실제로 들어 있는 이름과 같아야 한다(없으면 자동 폴백).
#   (파일명, 표시 이름, 시작 오프셋(초), 볼륨)
BGM_TRACKS = {
    # 브금대통령 (기존 + 2026-12-01 추가)
    "lucky7": ("13-lucky7.mp3", "브금대통령 - Lucky 7", 4.0, 0.14),
    "modern_times": ("14-modern-times.mp3", "브금대통령 - Modern Times", 4.0, 0.14),
    "sunrise": ("16-sunrise.mp3", "브금대통령 - Sunrise", 8.0, 0.14),
    "ready_to_eat": ("17-ready-to-eat.mp3", "브금대통령 - Ready To Eat", 4.0, 0.14),
    "the_last_message": ("18-the-last-message.mp3", "브금대통령 - The Last Message", 4.0, 0.13),
    "beautiful_chaos": ("19-beautiful-chaos.mp3", "브금대통령 - Beautiful Chaos", 2.0, 0.13),
    "singularity": ("20-singularity.mp3", "브금대통령 - Singularity", 4.0, 0.13),
    # 긴장
    "tension_suspense": ("21-tension-suspense.mp3", "Pixabay - Tension Suspense", 0.0, 0.13),
    "suspense_tense": ("22-suspense-tense.mp3", "Pixabay - Suspenseful Tense", 0.0, 0.13),
    # 코믹
    "comedy_cartoon": ("23-comedy-cartoon.mp3", "Pixabay - Comedy Cartoon", 0.0, 0.12),
    "comedy_quirky": ("24-comedy-quirky.mp3", "Pixabay - Comedy Quirky", 0.0, 0.12),
    # 감동
    "emotional_piano": ("25-emotional-piano.mp3", "Pixabay - Emotional Piano", 0.0, 0.13),
    "emotional_epic": ("26-emotional-epic.mp3", "Pixabay - Emotional Epic", 0.0, 0.13),
    # 트렌디
    "trendy_upbeat_pop": ("27-trendy-upbeat-pop.mp3", "Pixabay - Trendy Upbeat Pop", 0.0, 0.13),
    "trendy_fashion_house": ("28-trendy-fashion-house.mp3", "Pixabay - Trendy Fashion House", 0.0, 0.13),
    # 잔잔
    "calm_white_clouds": ("29-calm-white-clouds.mp3", "Pixabay - White Clouds", 0.0, 0.12),
    "calm_soft_piano": ("30-calm-soft-piano.mp3", "Pixabay - Soft Piano", 0.0, 0.12),
}

# 분위기 → 곡 후보. UI 에서 분위기(lucky7·tension 등)만 골라도 되게 한다.
BGM_MOODS = {
    "tension": ["tension_suspense", "suspense_tense", "singularity", "lucky7"],
    "comic": ["beautiful_chaos", "comedy_cartoon", "comedy_quirky"],
    "emotional": ["emotional_piano", "emotional_epic", "the_last_message", "sunrise"],
    "trendy": ["trendy_upbeat_pop", "trendy_fashion_house", "lucky7"],
    "calm": ["calm_white_clouds", "calm_soft_piano", "modern_times"],
    "food": ["ready_to_eat", "trendy_upbeat_pop"],
    "news": ["singularity", "lucky7", "tension_suspense", "modern_times"],
    "default": ["modern_times", "trendy_upbeat_pop", "calm_soft_piano"],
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


def pick_bgm(bgm_opt: str, channel: str, script: str) -> tuple[Path, str, float, float] | None:
    opt = (bgm_opt or "auto").strip().lower()
    if opt == "none":
        return None
    if opt in BGM_TRACKS:
        key = opt
    else:
        pool = BGM_MOODS.get(opt) or BGM_MOODS.get(detect_mood_key(channel, script)) or BGM_MOODS["default"]
        # 같은 대본이면 항상 같은 곡이 나오게 대본 글자 합으로 고정한다
        key = pool[sum(script.encode("utf-8")) % len(pool)] if pool else "modern_times"
    fn, label, start_s, vol = BGM_TRACKS[key]
    p = BGM_DIR / fn
    if not p.exists():
        print(f"[bgm] {fn} 파일이 없어 기본 곡으로 대체합니다", file=sys.stderr)
        for alt in ("modern_times", "lucky7"):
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


def synthesize_tts(script: str, voice: str, channel: str, out_wav: Path, trim: bool = True) -> None:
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
                    if trim:
                        trim_silence(out_wav)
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
    m = re.match(r"^drive:([A-Za-z0-9_-]{15,})$", url) or re.search(r"(?:drive\.google\.com/file/d/|id=)([A-Za-z0-9_-]{20,})", url)
    if m:
        fid = m.group(1)
        print(f"[source] downloading from Google Drive id={fid}")
        if download_from_drive_oauth(fid, dst):
            return True
        r = subprocess.run(["gdown", f"https://drive.google.com/uc?id={fid}", "-O", str(dst)], capture_output=True)
        return r.returncode == 0 and dst.exists() and dst.stat().st_size > 10000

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


def build_multicut_video(sources: list[Path], cut_durs: list[float], media_h: int, out_vid: Path,
                         start_at: float = 0.0, fancy: bool = False, xfade_dur: float = 0.28) -> None:
    """여러 소스/구간을 이어 붙인다.

    fancy=True 면 컷마다 은은한 줌인/줌아웃 모션 + xfade 전환(줌인·슬라이드·화이트 플래시)을 넣는다.
    구간 길이에 전환 길이를 더해 뽑아 두어 최종 길이가 오디오(TTS)보다 짧아지지 않게 한다.
    """
    src_durs = [probe_duration(p) for p in sources]
    n_src = len(sources)
    segs: list[Path] = []
    cursors = [0.0] * n_src
    taken = 0.0
    n_cuts = len(cut_durs)
    extra = xfade_dur if (fancy and n_cuts > 1) else 0.0
    # 화이트 플래시·거친 슬라이드는 어색하다는 피드백 → 부드러운 줌/원형/크로스페이드만
    trans = ["zoomin", "circleopen", "smoothleft", "fade", "dissolve"]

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

        seg_path = out_vid.parent / f"seg_{i:02d}.mp4"
        vf = (f"scale={W}:{media_h}:force_original_aspect_ratio=increase,"
              f"crop={W}:{media_h},fps={FPS},setsar=1")
        if fancy:
            nf = max(2, int(seg_dt * FPS))
            z = (f"1.0+0.075*on/{nf}" if i % 2 == 0 else f"1.075-0.075*on/{nf}")
            vf += (f",zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                   f":d=1:s={W}x{media_h}:fps={FPS}")
        subprocess.run([
            "ffmpeg", "-y", "-stream_loop", "-1", "-ss", f"{ss:.3f}", "-i", str(sources[s_idx]),
            "-t", f"{seg_dt:.3f}", "-an",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p", str(seg_path),
        ], check=True)
        segs.append(seg_path)
        print(f"[cut #{i+1}] src={s_idx} ss={ss:.2f}s dt={seg_dt:.2f}s{' (motion)' if fancy else ''}")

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
            cum = seg_durs = cut_durs[0] + extra
            for i in range(1, len(segs)):
                off = max(0.0, cum - xfade_dur)
                fc.append(f"[{prev}][s{i}]xfade=transition={trans[(i - 1) % len(trans)]}"
                          f":duration={xfade_dur}:offset={off:.3f}[x{i}]")
                prev = f"x{i}"
                cum = off + cut_durs[i] + extra
            subprocess.run([
                "ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", f"[{prev}]",
                "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", str(out_vid),
            ], check=True, capture_output=True)
            print(f"[cuts] xfade transitions applied ({len(segs)-1} cuts)")
            return
        except subprocess.CalledProcessError as e:
            print(f"[cuts] xfade failed, falling back to concat: {e.stderr[:200] if e.stderr else e}",
                  file=sys.stderr)

    list_txt = out_vid.parent / "concat.txt"
    list_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in segs), encoding="utf-8")
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_txt),
        "-c", "copy", str(out_vid),
    ], check=True)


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


def make_bottom_band(bot_y: int, out_png: Path) -> None:
    # 화면 하단에는 출처/BGM 텍스트를 넣지 않고(유튜브 설명란에만 표기) 깔끔한 검은 띠만 둔다.
    im = Image.new("RGBA", (W, H - bot_y), (12, 12, 12, 255))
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


def make_subtitle_png(text: str, font_path: str, out_png: Path, style: str = "safe") -> None:
    """자막 한 장 — style='safe'(별별해외이슈·ショッと見て·리센뉴스 안전영역) / 'sk'(숏까뜨 v4 하단 띠)."""
    if style == "sk":
        make_subtitle_png_sk(text, font_path, out_png)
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
        _draw_words(d, W // 2, yy + h // 2, line, f, GOLD + (255,), px, bold=2)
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


def run_sk_render(job: dict, work: Path, fancy: bool = False) -> tuple[Path, Path]:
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

    if intro_txt:
        synthesize_tts(intro_txt, voice, channel, intro_wav, trim=True)
        intro_dur = probe_duration(intro_wav)
    if outro_txt:
        synthesize_tts(outro_txt, voice, channel, outro_wav, trim=True)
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
    weights = [max(1, len(s)) for s in subs]
    total_w = sum(weights)
    sub_files = []
    spans = []
    t = 0.0
    for idx, (txt, w) in enumerate(zip(subs, weights)):
        dt = total_dur * (w / total_w)
        sp = None
        if not fancy:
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
            "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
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
            "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
            *(["-c:a", "aac", "-b:a", "192k", "-ar", "48000"] if src_has_audio else ["-an"]),
            str(hl_clip),
        ], check=True)

    if fancy:
        return _render_sk_fancy(job, work, channel, hl_clip, total_dur, media_y, media_h, bot_y,
                                intro_wav, intro_dur, outro_wav, outro_dur, src_has_audio,
                                spans, sub_font, bgm_pick, main_dur)

    inputs = ["-stream_loop", "-1", "-i", str(hl_clip), "-i", str(top_png), "-i", str(bot_png)]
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
        fc.append(f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume='{vol_expr}':eval=frame[srca]")
        audio_parts.append("[srca]")
    else:
        fc.append(f"anullsrc=r=48000:cl=stereo:d={total_dur:.3f}[sila]")
        audio_parts.append("[sila]")

    if intro_idx is not None:
        fc.append(f"[{intro_idx}:a]aresample=48000,aformat=channel_layouts=stereo[inta]")
        audio_parts.append("[inta]")
    if outro_idx is not None:
        delay_ms = int((intro_dur + main_dur) * 1000)
        fc.append(f"[{outro_idx}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={delay_ms}|{delay_ms}[outa]")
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


def _render_sk_fancy(job: dict, work: Path, channel: str, hl_clip: Path, total_dur: float,
                     media_y: int, media_h: int, bot_y: int, intro_wav: Path, intro_dur: float,
                     outro_wav: Path, outro_dur: float, src_has_audio: bool,
                     spans: list[tuple[str, float, float]], sub_font: str, bgm_pick,
                     main_dur: float) -> tuple[Path, Path]:
    """숏까뜨 fancy 합성 — v4 규격(320/1200/400)을 유지한 채 모션·배지·아웃트로·덕킹."""
    top_png = work / "top.png"
    bot_png = work / "bot.png"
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
    sfx_wav = FX.build_sfx(_sfx_events(spans, total_dur), total_dur, work / "sfx.wav")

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
    sfx_idx = next_idx
    inputs += ["-i", str(sfx_wav)]
    next_idx += 1
    bgm_idx = None
    if bgm_pick:
        bgm_idx = next_idx
        inputs += ["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])]
        next_idx += 1

    fc, vout = _fancy_overlay_graph(media_y, bot_y, 1, 2, 3, 4, 5, outro_y, total_dur,
                                    media_h, media_zoom=True)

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
        fc.append(f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume='{vol_expr}':eval=frame[srca]")
        voice_parts.append("[srca]")
    else:
        fc.append(f"anullsrc=r=48000:cl=stereo:d={total_dur:.3f}[sila]")
        voice_parts.append("[sila]")
    if intro_idx is not None:
        fc.append(f"[{intro_idx}:a]aresample=48000,aformat=channel_layouts=stereo[inta]")
        voice_parts.append("[inta]")
    if outro_idx is not None:
        delay_ms = int((intro_dur + main_dur) * 1000)
        fc.append(f"[{outro_idx}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={delay_ms}|{delay_ms}[outa]")
        voice_parts.append("[outa]")

    fc.append(f"{''.join(voice_parts)}amix=inputs={len(voice_parts)}:duration=longest"
              f":dropout_transition=2:normalize=0[voiceraw]")
    mix_parts: list[str] = []
    if bgm_idx is not None:
        fc.append("[voiceraw]asplit=2[voice][key]")
        fc.append(f"[{bgm_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={bgm_pick[3]}[bgmr]")
        fc.append("[bgmr][key]sidechaincompress=threshold=0.02:ratio=7:attack=15:release=320:makeup=1[bgmd]")
        mix_parts += ["[voice]", "[bgmd]"]
    else:
        fc.append("[voiceraw]anull[voice]")
        mix_parts.append("[voice]")
    fc.append(f"[{sfx_idx}:a]aresample=48000,aformat=channel_layouts=stereo[sfx]")
    mix_parts.append("[sfx]")
    fc.append(f"{''.join(mix_parts)}amix=inputs={len(mix_parts)}:duration=first:normalize=0,"
              f"loudnorm=I=-14.5:TP=-1.5:LRA=11,alimiter=limit=0.95[aout]")

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"
    subprocess.run([
        "ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc),
        "-map", f"[{vout}]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-maxrate", "5.6M", "-bufsize", "11M",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ], check=True)
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(2.0, total_dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    print("[fx] fancy preset applied (sk · subs motion · badges · outro · sfx · ducking)")
    return out_mp4, out_thumb


def _fx_enabled(job: dict) -> bool:
    """fx 프리셋 — 기본 fancy(화려한 모션·그래픽). normal/off 면 기존 렌더."""
    val = str(job.get("fx", os.environ.get("SHORTS_FX", "fancy"))).strip().lower()
    return FX is not None and val not in ("normal", "off", "none", "0", "false", "simple")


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
                         media_h: int, media_zoom: bool = False) -> tuple[list[str], str]:
    """영상 → 상단 타이틀(슬라이드 인) → 하단 띠 → 자막 → 배지 → 아웃트로 순서 합성."""
    fc = [
        f"[0:v]{_fancy_media_filters(media_h, media_zoom)}[vid]",
        f"color=c=#0c0c0c:s={W}x{H}:r={FPS}:d={dur:.3f}[bg]",
        f"[bg][vid]overlay=0:{media_y}:shortest=1[v0]",
        f"[{top_i}:v]format=rgba,fade=t=in:st=0:d=0.45:alpha=1[topf]",
        f"[v0][topf]overlay=x=0:y='-320*pow(1-min(t/0.5,1),2)'[v1]",
        f"[v1][{bot_i}:v]overlay=0:{bot_y}[v2]",
        f"[v2][{subs_i}:v]overlay=0:{bot_y}[v3]",
        f"[v3][{badge_i}:v]overlay=0:{media_y}[v4]",
        f"[v4][{outro_i}:v]overlay=0:{outro_y}[v5]",
    ]
    return fc, "v5"


def _fancy_audio_graph(voice_i: int, sfx_i: int | None, bgm_i: int | None, bgm_vol: float,
                       total_dur: float) -> tuple[list[str], str]:
    """TTS가 나오는 구간에만 BGM을 낮추는 오토 덕킹 + 음량/음질 보정."""
    fc: list[str] = []
    parts: list[str] = []
    if bgm_i is not None:
        fc.append(f"[{voice_i}:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[voice][key]")
        fc.append(f"[{bgm_i}:a]aresample=48000,aformat=channel_layouts=stereo,volume={bgm_vol}[bgmr]")
        # 내레이션(키)이 들어오면 BGM을 부드럽게 눌렀다가, 끝나면 천천히 복구
        fc.append("[bgmr][key]sidechaincompress=threshold=0.02:ratio=7:attack=15:release=320:makeup=1[bgmd]")
        parts += ["[voice]", "[bgmd]"]
    else:
        fc.append(f"[{voice_i}:a]aresample=48000,aformat=channel_layouts=stereo[voice]")
        parts.append("[voice]")
    if sfx_i is not None:
        fc.append(f"[{sfx_i}:a]aresample=48000,aformat=channel_layouts=stereo[sfx]")
        parts.append("[sfx]")
    fc.append(f"{''.join(parts)}amix=inputs={len(parts)}:duration=first:normalize=0,"
              f"loudnorm=I=-14.5:TP=-1.5:LRA=11,alimiter=limit=0.95[aout]")
    return fc, "[aout]"


def _sfx_events(spans: list[tuple[str, float, float]], total_dur: float) -> list[tuple[float, str, float]]:
    """컷 전환 · 자막 강조 타이밍의 효과음 이벤트."""
    events: list[tuple[float, str, float]] = [(0.04, "boom", 0.45)]
    for i, (text, st, en) in enumerate(spans):
        if i > 0:
            events.append((max(0.0, st - 0.10), "whoosh", 0.40))
        events.append((st + 0.03, "pop", 0.22))
        if FX and FX.badge_token(text):
            events.append((st + 0.10, "ding", 0.20))
    return events


def _render_main_fancy(job: dict, work: Path, tts_wav: Path, dur: float, sources: list[Path],
                       bgm_pick, channel: str, subs: list[str], sub_font: str) -> tuple[Path, Path]:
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

    concat_vid = work / "multicut.mp4"
    build_multicut_video(sources, cut_durs, media_h, concat_vid,
                         parse_start_time(job.get("start_time") or ""), fancy=True)

    subs_mov = FX.render_subtitle_overlay(
        spans, sub_font, dur, work / "subs.mov", style="safe", band_top=bot_y,
        band_h=H - bot_y, sub_center=SUB_CENTER, px1=SUB_SAFE_PX1, px2=SUB_SAFE_PX2,
        max_w=SUB_SAFE_MAX_W, channel=channel)
    badge_mov = FX.render_badge_overlay(
        spans, find_top_font(channel), dur, work / "badges.mov", y0=media_y, band_h=300, channel=channel)
    outro_y = bot_y - 260
    outro_mov = FX.render_outro_overlay(dur, find_top_font(channel), channel,
                                        work / "outro.mov", y0=outro_y, band_h=260)
    sfx_wav = FX.build_sfx(_sfx_events(spans, dur), dur, work / "sfx.wav")

    inputs = [
        "-i", str(concat_vid),
        "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(top_png),
        "-i", str(bot_png),
        "-i", str(subs_mov),
        "-i", str(badge_mov),
        "-i", str(outro_mov),
        "-i", str(tts_wav),
        "-i", str(sfx_wav),
    ]
    bgm_i = None
    if bgm_pick:
        bgm_i = 8
        inputs += ["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])]

    fc, vout = _fancy_overlay_graph(media_y, bot_y, 1, 2, 3, 4, 5, outro_y, dur, media_h)
    afc, aout = _fancy_audio_graph(6, 7, bgm_i, bgm_pick[3] if bgm_pick else 0.13, dur)
    fc += afc

    out_mp4 = OUT_DIR / "shorts_final.mp4"
    out_thumb = OUT_DIR / "thumb.png"
    subprocess.run([
        "ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc),
        "-map", f"[{vout}]", "-map", aout,
        "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-maxrate", "5.6M", "-bufsize", "11M",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", f"{dur:.3f}", "-movflags", "+faststart", str(out_mp4),
    ], check=True)
    subprocess.run([
        "ffmpeg", "-y", "-ss", f"{min(1.5, dur / 2):.2f}", "-i", str(out_mp4),
        "-vframes", "1", str(out_thumb),
    ], check=True)
    print(f"[fx] fancy preset applied (subs motion · badges · outro · sfx · ducking)")
    return out_mp4, out_thumb


def main() -> None:
    job_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("job.json")
    job = json.loads(job_path.read_text(encoding="utf-8"))

    channel = job.get("channel", "kr")
    work = OUT_DIR / "_work"
    work.mkdir(parents=True, exist_ok=True)
    fancy = _fx_enabled(job)

    if is_sk_channel(channel):
        out_mp4, out_thumb = run_sk_render(job, work, fancy)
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

    if fancy:
        out_mp4, out_thumb = _render_main_fancy(job, work, tts_wav, dur, sources, bgm_pick,
                                                channel, subs, sub_font)
        print(f"[done] {out_mp4} ({out_mp4.stat().st_size} bytes), {out_thumb}")
        return

    top_png = work / "top.png"
    bot_png = work / "bot.png"
    make_top_band(top1, top2, channel, top_png)
    make_bottom_band(bot_y, bot_png)

    weights = [max(1, len(x)) for x in subs]
    total_w = sum(weights)
    sub_files = []
    cut_durs = []
    t = 0.0
    for idx, (txt, w) in enumerate(zip(subs, weights)):
        dt = dur * (w / total_w)
        cut_durs.append(dt)
        sp = work / f"sub_{idx:02d}.png"
        make_subtitle_png(txt, sub_font, sp, "safe")
        sub_files.append((sp, t, t + dt))
        t += dt

    concat_vid = work / "multicut.mp4"
    build_multicut_video(sources, cut_durs, media_h, concat_vid, start_at)

    inputs = ["-i", str(concat_vid), "-i", str(tts_wav), "-i", str(top_png), "-i", str(bot_png)]
    for sp, _, _ in sub_files:
        inputs.extend(["-i", str(sp)])
    bgm_idx = None
    if bgm_pick:
        bgm_idx = 4 + len(sub_files)
        inputs.extend(["-ss", str(bgm_pick[2]), "-stream_loop", "-1", "-i", str(bgm_pick[0])])

    fc = [
        f"color=c=#0c0c0c:s={W}x{H}:r={FPS}:d={dur:.3f}[bg]",
        f"[bg][0:v]overlay=0:{media_y}:shortest=1[v0]",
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
