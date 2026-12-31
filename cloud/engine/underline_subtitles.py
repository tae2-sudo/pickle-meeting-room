#!/usr/bin/env python3
"""밑줄 자막 (underline subtitle) — @껄그룹 스틸블루 스타일 범용 자막 모듈.

`@껄그룹` 레퍼런스(browser/kkel_shorts_ref-2026-12-04-051603.png)와 같은 룩을
**자막만** 바꿔 끼우는 옵션 모듈이다. 레이아웃·배경·효과·로고는 건드리지 않는다.

스타일
  · 항상 1줄, 흰 볼드 + 두꺼운 검은 외곽선
  · 글자·태그·띠 전체에 오른쪽 이탤릭(shear ≈ 0.135)
  · 글자 아래 절반만 가로지르는 얇고 각진 형광펜 띠(둥근 박스 아님)
  · 자막 바로 위 중앙에 각진 화자 태그(평행사변형)
  · 채도 낮은 어두운 5색 팔레트 — 화자 고정 매핑 + 새 화자는 자동 순환 배정
  · 프레임 단위(qtrle mov) 합성 — PNG concat 드리프트 없음

쓰는 법 (렌더 엔진 job.json)
  {"sub_style": "밑줄 자막", ...}          # "underline" · "밑줄자막" · "밑줄" 모두 같은 뜻
  {"sub_style": "밑줄 자막", "sub_y": 1780}  # 자막 블록 바닥 y 를 직접 지정(선택)
  {"speakers": {"a": "권재황", "b": "노구"}}  # 타임라인 voice 키 → 화자 이름
  {"sub_speakers": ["나레이션", "권재황"]}    # 일반(비타임라인) 자막 줄 순서대로 화자 이름
  타임라인 컷에 "speaker": "권재황" 을 직접 넣어도 된다.

엔진 연결
  import underline_subtitles as UL
  if UL.enabled(job):
      mov, y = UL.caption_layer(job, UL.items_from_spans(job, spans), total_dur,
                                work / "ul_subs.mov", band_top, band_bottom)
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import zlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ── 옵션 이름 ────────────────────────────────────────────────────────────
STYLE_KEY = "underline"

_ALIAS_KEYS = {
    "underline", "밑줄", "밑줄자막", "밑줄_자막", "underlinesubtitle", "underline자막",
}


def resolve_style(job: dict) -> str | None:
    """job['sub_style'|'subtitle_style'|'caption_style'] → 'underline' 또는 None."""
    raw = (job or {}).get("sub_style") or (job or {}).get("subtitle_style") \
        or (job or {}).get("caption_style")
    if not raw:
        return None
    key = str(raw).strip().lower().replace(" ", "").replace("-", "").replace("_", "")
    return STYLE_KEY if key in _ALIAS_KEYS else None


def enabled(job: dict) -> bool:
    return resolve_style(job) == STYLE_KEY


# ── 팔레트 (부드러운 파스텔 톤 · 화자별 고정) ────────────────────────────
#   2026-12-04 사용자 지시 ① "멤버별로 색깔을 나누면 돼" → 이름별 고정 색.
#   2026-12-04 사용자 지시 ② "원색/네온 말고 @껄그룹처럼 눈이 편한 파스텔 톤"
#   → 코랄·연보라·민트·하늘·레몬·핑크를 채도 낮춘 파스텔로 교체(원색 폐기).
#   배지 글씨는 밝기(luma)에 따라 검정/흰색이 자동으로 바뀐다(tag_text_color).
def _rgb(hex_str: str) -> tuple[int, int, int]:
    h = str(hex_str).strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


CORAL = _rgb("#F4A59B")        # 원이 · 파스텔 피치/살구
LAVENDER = _rgb("#C8B6F2")     # 리브 · 파스텔 라벤더
MINT = _rgb("#9BE0CC")         # 메이 · 파스텔 민트
SKY = _rgb("#9AD0F5")          # 미나미 · 파스텔 스카이
LEMON = _rgb("#F5DF90")        # 제나 · 파스텔 버터옐로우
PINK = _rgb("#F2B6D0")         # 메이 · 파스텔 로즈핑크
ORANGE = _rgb("#F6C39A")       # 파스텔 아프리콧
LIME = _rgb("#CFE6A6")         # 파스텔 라임
AQUA = _rgb("#A9E6E0")         # 파스텔 아쿠아
VIOLET = _rgb("#C9BEEA")       # 파스텔 바이올렛

# 화자 정보가 없는 줄(나레이션 등)의 기본 밑줄색 — 예전 다크슬레이트 대신 밝은 하늘
DEFAULT_ACCENT = SKY

# 예전 스틸블루 무드(2026-12-03) — 다른 코드가 참조할 수 있어 이름만 남긴다(색 배정에는 안 씀)
STEELBLUE = (53, 92, 138)
ROSEWINE = (140, 59, 79)
SAGEGREEN = (61, 107, 94)
COOLGRAY = (82, 92, 112)
DARKSLATE = DEFAULT_ACCENT

# 새 화자에게 돌려 쓰는 밝은 10색(서로 확실히 구분되는 색끼리 이웃해 둔다)
PALETTE = [CORAL, LAVENDER, MINT, SKY, LEMON, PINK, ORANGE, LIME, AQUA, VIOLET]

# 이름이 오면 그 색으로 고정 — 멤버·출연자마다 늘 같은 색이 나온다
KNOWN_SPEAKER_COLORS = {
    # 리센느(RESCENE) 5인 — 파스텔 고정
    "원이": CORAL,
    "리브": LAVENDER,
    "미나미": SKY,
    "제나": LEMON,
    "메이": PINK,
    "샤나": MINT,
    # 같은 그룹의 다른 표기
    "woni": CORAL, "liv": LAVENDER, "shana": MINT, "minami": SKY, "zena": LEMON, "mei": PINK,
    # 웬그막(2026-12-03) 화자 — 밝은 색으로 교체
    "권재황": CORAL,
    "노구": PINK,
    "노주현": MINT,
    "해설": SKY,
    "나레이션": LAVENDER,
    "narration": LAVENDER,
    "내레이션": LAVENDER,
}
WHITE = (255, 255, 255)
INK = (18, 18, 22)              # 밝은 배지 위 검은 글씨
TAG_MIN_LUMA = 0.66           # 이보다 밝은 색 배지에는 검은 글씨(흰 글씨가 묻히지 않게)

SS = 2                  # 슈퍼샘플링 배율
SHEAR = 0.135           # 이탤릭 shear(오른쪽으로 기움)
BAND_TOP_F = 0.42       # 띠 상단 — 한글 글자 높이의 위에서 42% 지점(아래 절반만 덮음)
BAND_BOT_F = 0.17       # 띠 하단 — 한글 하단선 아래로 이만큼(*size)
BAND_ALPHA = 250
BAND_OVER_SHADOW = False   # True 면 띠를 그림자 위에 그린다(단어 사이가 끊겨 보이지 않게)
SUB_PX = 70             # 기본 글자 크기
SUB_MIN_PX = 40
SUB_MARGIN = 18         # 띠 안쪽 바닥 여백

_fonts: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}
_font_path: str | None = None


def _font_dir() -> Path | None:
    here = Path(__file__).resolve().parent
    cands = []
    for env in ("UNDERLINE_FONT_DIR", "KKEL_FONT_DIR", "SUBTITLE_FONT_DIR"):
        if os.environ.get(env):
            cands.append(Path(os.environ[env]))
    cands += [
        here / "fonts",
        here.parent / "drama01" / "fonts",
        Path("/workspace/work/drama01/fonts"),
        Path("/data/data/com.termux/files/home/tablet-render/engine/fonts"),
    ]
    for c in cands:
        try:
            if c.is_dir() and (any(c.glob("Pretendard*Black*")) or any(c.glob("Pretendard*.otf"))):
                return c
        except OSError:
            continue
    return None


def _font_file() -> str:
    global _font_path
    if _font_path:
        return _font_path
    d = _font_dir()
    if d is not None:
        for name in ("Pretendard-Black.otf", "Pretendard-ExtraBold.otf", "Pretendard-Bold.otf"):
            p = d / name
            if p.exists():
                _font_path = str(p)
                return _font_path
        any_black = sorted(d.glob("*Black*"))
        if any_black:
            _font_path = str(any_black[0])
            return _font_path
    raise RuntimeError("굵은 한글 폰트(Pretendard-Black.otf)를 찾지 못했습니다 — UNDERLINE_FONT_DIR 로 폴더를 지정하세요.")


def font(size: int) -> ImageFont.FreeTypeFont:
    p = _font_file()
    key = (p, size)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(p, size)
    return _fonts[key]


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    from imageio_ffmpeg import get_ffmpeg_exe   # PC 폴백
    return get_ffmpeg_exe()


def _shear(img: Image.Image, k: float) -> Image.Image:
    """오른쪽으로 기운 이탤릭 — 역방향 매핑 x_src = x + k*y - k*h."""
    w, h = img.size
    nw = int(round(w + abs(k) * h)) + 2
    c = -k * h
    return img.transform((nw, h), Image.AFFINE, (1, k, c, 0, 1, 0), resample=Image.BICUBIC)


# ── 화자 색 배정 ─────────────────────────────────────────────────────────
def _luma(col: tuple[int, int, int]) -> float:
    return (0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]) / 255.0


def tag_text_color(accent: tuple[int, int, int]) -> tuple[int, int, int]:
    """배지 글씨색 — 레몬·민트처럼 밝은 배지에는 검정, 나머지는 흰색."""
    return INK if _luma(accent) > TAG_MIN_LUMA else WHITE


def assign_colors(speakers: list[str], overrides: dict | None = None) \
        -> dict[str, tuple[int, int, int]]:
    """화자 이름 → 색. 이름이 같으면 **언제나 같은 색**(등장 순서로 바뀌지 않는다).

    ① job['speaker_colors'] 로 지정한 색 ② KNOWN_SPEAKER_COLORS 사전 ③ crc32 해시 고정 배정.
    ③은 이미 쓴 색과 겹치면 결정적으로 다음 밝은 색으로 옮긴다(linear probing).
    """
    ov: dict[str, tuple[int, int, int]] = {}
    for k, v in (overrides or {}).items():
        name = str(k or "").strip()
        if not name:
            continue
        try:
            ov[name] = _rgb(v) if isinstance(v, str) else tuple(int(x) for x in v)[:3]
        except (TypeError, ValueError, IndexError):
            continue

    names: list[str] = []
    for s in speakers:
        name = (s or "").strip()
        if name and name not in names:
            names.append(name)

    out: dict[str, tuple[int, int, int]] = {}
    used: set[tuple[int, int, int]] = set()
    for name in names:                      # ① 명시 지정
        if name in ov:
            out[name] = ov[name]
            used.add(ov[name])
    for name in names:                      # ② 이름 사전
        if name in out:
            continue
        col = KNOWN_SPEAKER_COLORS.get(name)
        if col is not None:
            out[name] = col
            used.add(col)
    for name in names:                      # ③ 해시 고정 배정
        if name in out:
            continue
        idx = zlib.crc32(name.encode("utf-8")) % len(PALETTE)
        col = PALETTE[idx]
        for step in range(len(PALETTE)):
            cand = PALETTE[(idx + step) % len(PALETTE)]
            if cand not in used:
                col = cand
                break
        out[name] = col
        used.add(col)
    return out


# ── 자막 블록 한 장 ──────────────────────────────────────────────────────
_BRACKET = re.compile(r"^\s*[\[<(]\s*([^\]>)]{1,12})\s*[\])>]\s*(.+)$", re.S)


def split_speaker_tag(text: str) -> tuple[str | None, str]:
    """'[노구] 대사' 형태면 (화자, 대사)로 나눈다 — 없으면 (None, 원문)."""
    m = _BRACKET.match(text or "")
    if m and m.group(2).strip():
        return m.group(1).strip(), m.group(2).strip()
    return None, (text or "").strip()



SUB_NUM_YELLOW = (255, 212, 0, 255)  # 숫자·금액 강조색(채널 규격 #FFD400)

# 2026-12-14 — 아라비아 숫자 + 한글 수 표현(마흔둘·한 달·네 대·삼십 분)을 같은 규칙으로.
#   render_longform · longform_qc 와 guide_numhl 모듈 하나를 같이 쓴다.
#   (v1.8.0 병합 시 보리 원본에서 빠져 있어 태블릿 v1.7.0 규칙을 되살렸다 — 2026-12-17)
try:
    import guide_numhl as _NUMHL  # type: ignore
except Exception:  # noqa: BLE001 — 모듈이 없으면 예전 아라비아 전용 규칙으로 돈다
    _NUMHL = None

_NUM_TOKEN = re.compile(
    r"\d[\d,\.]*\s*"
    r"(?:만\s*원|만원|퍼센트|호점|개월|kg|%|원|만|억|명|개|곳|g|배|년|월|일|시|분|초|석|차|세|등|점)?")


def num_segments(text: str) -> list:
    """문구를 (조각, 숫자인지) 목록으로 나눈다 — 숫자와 바로 뒤 단위까지 노란색.

    2026-12-14 — guide_numhl 이 있으면 한글 수 표현까지 잡는 그 규칙을 그대로 쓴다.
    """
    if _NUMHL is not None:
        try:
            return _NUMHL.segments(text)
        except Exception:  # noqa: BLE001
            pass
    out = []
    pos = 0
    for m in _NUM_TOKEN.finditer(text or ""):
        if not m.group(0):
            continue
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m.group(0), True))
        pos = m.end()
    if pos < len(text or ""):
        out.append((text[pos:], False))
    return out or [(text, False)]


def build_block(text: str, speaker: str | None = None,
                accent: tuple[int, int, int] | None = None,
                max_w: int = 900, px: int = SUB_PX, min_px: int = SUB_MIN_PX,
                text_color: tuple[int, int, int] | None = None,
                num_color: tuple[int, int, int] | None = None,
                band_color: tuple[int, int, int] | None = None,
                band_alpha: int | None = None) -> Image.Image:
    """밑줄 자막 1줄 블록: 각진 화자 태그 + 글자 아래 절반을 덮는 각진 띠 + 흰 볼드/검은 외곽선.

    2026-12-16 v1.8.0 확장 — 와따씨식 역할 색 분기용 선택 인자(기본값은 예전과 100% 동일):
      text_color 글자색(None=흰색) · num_color 숫자 강조색(None=#FFD400)
      band_color 밑줄 띠 색(None=accent) · band_alpha 띠 불투명도(None=BAND_ALPHA)
    """
    text = (text or "").strip()
    accent = accent or (KNOWN_SPEAKER_COLORS.get((speaker or "").strip()) or DEFAULT_ACCENT)
    t_rgb = tuple(text_color) if text_color is not None else WHITE
    n_rgb = tuple(num_color) if num_color is not None else SUB_NUM_YELLOW[:3]
    b_rgb = tuple(band_color) if band_color is not None else tuple(accent)
    b_alpha = int(band_alpha) if band_alpha is not None else BAND_ALPHA

    size = px
    while size > min_px and font(size).getlength(text) > max_w:
        size -= 2
    fs = size * SS
    fnt = font(fs)
    tw = fnt.getlength(text)

    hb = fnt.getbbox("가")
    h_top, h_bot = hb[1], hb[3]
    glyph_h = h_bot - h_top

    pad_x = int(fs * 0.30)
    line_h = fs + int(fs * 0.20)
    tag_fs = int(fs * 0.50)
    tag_h = int(fs * 0.62)
    tag_gap = int(fs * 0.10)
    tag_pad = int(fs * 0.46)

    body_w = int(tw) + pad_x * 2
    tag_w = int(font(tag_fs).getlength(speaker)) + tag_pad * 2 if speaker else 0
    block_w = max(body_w, tag_w, 8)
    tag_extra = tag_h + tag_gap if speaker else 0
    block_h = tag_extra + line_h + int(fs * 0.10)

    img = Image.new("RGBA", (block_w, block_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x_text = (block_w - tw) / 2
    y_text = tag_extra

    # 형광펜 띠 — 글자 아래 절반만 가로지르는 얇고 각진 띠(글자 뒤)
    band_top = y_text + h_top + glyph_h * BAND_TOP_F
    band_bot = y_text + h_bot + fs * BAND_BOT_F
    if not BAND_OVER_SHADOW:
        d.rectangle([x_text - pad_x, band_top, x_text + tw + pad_x, band_bot],
                    fill=b_rgb + (b_alpha,))

    # 화자 태그 — 자막 위 중앙, 각진 사각형(shear 로 평행사변형)
    if speaker:
        tf = font(tag_fs)
        cx = (block_w - tag_w) / 2
        d.rectangle([cx, 0, cx + tag_w, tag_h], fill=tuple(accent) + (252,))
        # 배지 위쪽에 살짝 밝은 선 — 밝은 색 배지가 평면으로 보이지 않게
        d.line([(cx + 2, 1), (cx + tag_w - 2, 1)], fill=(255, 255, 255, 80), width=max(1, tag_h // 22))
        ink = tag_text_color(accent)
        d.text((cx + tag_w / 2, tag_h / 2 + tag_fs * 0.02), speaker, font=tf, anchor="mm",
               fill=ink, stroke_width=max(1, int(fs * 0.022)),
               stroke_fill=(0, 0, 0, 70) if ink == WHITE else (255, 255, 255, 60))

    # 그림자
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.text((x_text, y_text + int(fs * 0.06)), text, font=fnt, fill=(0, 0, 0, 210),
            stroke_width=int(fs * 0.12), stroke_fill=(0, 0, 0, 210))
    img = Image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(int(fs * 0.045))), img)

    # 띠를 그림자 위에 — 단어 사이 공백까지 한 줄 전체가 이어져 보이게
    if BAND_OVER_SHADOW:
        d2 = ImageDraw.Draw(img)
        d2.rectangle([x_text - pad_x, band_top, x_text + tw + pad_x, band_bot],
                     fill=b_rgb + (b_alpha,))
    # 흰 볼드 글자 + 두꺼운 검은 외곽선 (숫자·단위는 노란색)
    d = ImageDraw.Draw(img)
    try:
        segs = num_segments(text)
    except Exception:
        segs = [(text, False)]
    cx = x_text
    for seg, is_num in segs:
        if not seg:
            continue
        d.text((cx, y_text), seg, font=fnt,
               fill=(n_rgb + (255,)) if is_num else (t_rgb + (255,)),
               stroke_width=int(fs * 0.12), stroke_fill=(6, 6, 8, 250))
        cx += fnt.getlength(seg)

    img = _shear(img, SHEAR)
    img = img.resize((max(2, img.width // SS), max(2, img.height // SS)), Image.LANCZOS)
    # 아주 긴 한 줄은 블록째 줄여 화면 밖으로 나가지 않게 한다(잘림 방지)
    if img.width > max_w + 40:
        k = (max_w + 40) / img.width
        img = img.resize((max(2, int(img.width * k)), max(2, int(img.height * k))), Image.LANCZOS)
    return img


def ease_out_back(p: float) -> float:
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (p - 1) ** 3 + c1 * (p - 1) ** 2


# ── 항목(이벤트) 준비 헬퍼 ───────────────────────────────────────────────
def items_from_spans(job: dict, spans, speakers=None) -> list[dict]:
    """[(text, start, end)] 또는 [(text, start, end, speaker)] → 이벤트 리스트.

    화자 이름은 ① span 4번째 값 ② job['sub_speakers'][i] ③ 본문 '[이름] 대사' 순.
    """
    sp_list = speakers
    if sp_list is None:
        raw = (job or {}).get("sub_speakers")
        if raw is None:
            raw = (job or {}).get("speakers")
        if isinstance(raw, str):
            raw = [x.strip() for x in re.split(r"[,/|]", raw) if x.strip()]
        sp_list = list(raw) if isinstance(raw, (list, tuple)) else []
    items = []
    for i, sp in enumerate(spans):
        text, st, en = sp[0], float(sp[1]), float(sp[2])
        spk = (sp[3] if len(sp) > 3 else None) or (sp_list[i] if i < len(sp_list) else None)
        tag, body = split_speaker_tag(text)
        spk = (spk or tag or "").strip() or None
        items.append({"text": body, "start": st, "end": en, "speaker": spk})
    return items


def speaker_for_timeline(job: dict, entry: dict, index: int) -> str | None:
    """타임라인 컷 → 화자 이름. 컷의 'speaker' → job['speakers'][voice] → 목록 순서."""
    spk = (entry.get("speaker") or "").strip()
    if spk:
        return spk
    m = (job or {}).get("speakers")
    if isinstance(m, dict):
        v = m.get((entry.get("voice") or "").strip())
        if v:
            return str(v).strip()
        return None
    if isinstance(m, (list, tuple)) and index < len(m):
        return (str(m[index]).strip() or None) if m[index] else None
    return None


def items_from_spans_dicts(job: dict, rows) -> list[dict]:
    """이미 dict 로 만든 컷 목록([{'text','start','end','speaker'}]) 정리."""
    out = []
    for r in rows:
        tag, body = split_speaker_tag(r.get("text", ""))
        out.append({"text": body, "start": float(r["start"]), "end": float(r["end"]),
                    "speaker": (r.get("speaker") or tag or None)})
    return out


# ── 프레임 단위 자막 레이어(mov) ─────────────────────────────────────────
def _prep_block(im: Image.Image, scale: float, alpha: float, cache: dict) -> Image.Image:
    """(원본 블록, 배율, 투명도) → 합성용 이미지. 같은 조합은 캐시에서 꺼내 쓴다.

    예전에는 매 프레임마다 같은 resize/putalpha 를 다시 했다. 결과 이미지는
    같은 입력에 항상 같으므로(결정적) 캐시해도 픽셀 결과가 100% 동일하다.
    """
    key = (id(im), scale, alpha)
    b = cache.get(key)
    if b is None:
        b = im
        if abs(scale - 1.0) > 0.002:
            b = im.resize((max(2, int(im.width * scale)), max(2, int(im.height * scale))),
                          Image.BILINEAR)
        if alpha < 0.999:
            b = b.copy()
            b.putalpha(b.getchannel("A").point(lambda v: int(v * alpha)))
        cache[key] = b
    return b


def build_caption_mov(items: list[dict], total_dur: float, out_path: Path, *,
                      band_top: int, band_bottom: int, fps: int = 30,
                      frame_w: int = 1080, frame_h: int = 1920,
                      sub_y: int | None = None, margin: int = SUB_MARGIN,
                      max_w: int = 900, px: int = SUB_PX,
                      overrides: dict | None = None,
                      show_tags: bool = True) -> tuple[Path, int]:
    """자막 레이어 mov 를 만들어 (경로, overlay y=band_top) 을 돌려준다.

    mov 크기는 1080 × (band_bottom - band_top). 블록 바닥은 sub_y(없으면 band_bottom - margin).
    sub_y 가 하단 띠 위(영상 안쪽 하단)면 **실제 블록 높이만큼** 밴드를 위로 올려 딱 맞춘다.
    """
    band_top = int(band_top)
    band_bottom = int(max(band_top + 40, min(frame_h, band_bottom)))

    colors = assign_colors([it.get("speaker") or "" for it in items], overrides)
    blocks = []
    for it in items:
        spk = it.get("speaker") or None
        _tag = spk if show_tags else None
        blocks.append(build_block(it.get("text", ""), _tag, colors.get((spk or "").strip()),
                                  max_w=max_w, px=px))
    max_block_h = max([b.height for b in blocks] + [0])

    if sub_y:
        y_bottom = int(sub_y)
    else:
        # 기본 자리 — 채널 자막이 앉는 높이(하단 띠 안 66% 지점)에 블록 바닥을 맞춘다
        y_bottom = min(band_bottom - margin, band_top + int(band_bottom - band_top) * 66 // 100)
    # 하단 띠보다 위(영상 안쪽)에 자막을 둘 때는 띠 위쪽을 블록 높이만큼 끌어올린다
    if max_block_h and y_bottom - max_block_h - 4 < band_top:
        band_top = max(0, y_bottom - max_block_h - 4)
    y_bottom = max(band_top + 8, min(frame_h, y_bottom))
    if y_bottom + 8 > band_bottom:
        band_bottom = min(frame_h, y_bottom + 8)
    band_h = band_bottom - band_top

    n = int(round(total_dur * fps)) + 1
    ff = _ffmpeg()
    out_path = Path(out_path)
    cmd = [ff, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
           "-s", f"{frame_w}x{band_h}", "-r", str(fps), "-i", "pipe:0",
           "-c:v", "qtrle", "-pix_fmt", "argb", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    blank = Image.new("RGBA", (frame_w, band_h), (0, 0, 0, 0))
    prep: dict = {}          # (블록, 배율, 투명도) → 미리 만든 이미지
    prev_key = None          # 직전 프레임의 "보이는 자막 상태" 서명
    prev_data: bytes | None = None
    static_frames = 0
    try:
        for i in range(n):
            t = i / fps
            # ① 이 프레임에 보이는 자막과 그 (배율, 투명도) 상태를 먼저 계산한다.
            state = []
            for j, (it, im) in enumerate(zip(items, blocks)):
                st, en = float(it["start"]), float(it["end"])
                if not (st - 0.001 <= t < en):
                    continue
                p = min(1.0, (t - st) / 0.20)
                scale = 0.90 + 0.10 * ease_out_back(p) if p < 1 else 1.0
                alpha = min(1.0, (t - st) / 0.08)
                out_t = en - t
                if out_t < 0.10:
                    alpha *= max(0.0, out_t / 0.10)
                if alpha <= 0:
                    continue
                state.append((j, scale, alpha))
            key = tuple(state)
            # ② 상태가 직전 프레임과 같으면(정지 구간) 다시 그리지 않고 같은 프레임을 쓴다.
            if key == prev_key and prev_data is not None:
                proc.stdin.write(prev_data)
                static_frames += 1
                continue
            frame = blank.copy()
            for j, scale, alpha in state:
                b = _prep_block(blocks[j], scale, alpha, prep)
                x = (frame_w - b.width) // 2
                y = (y_bottom - band_top) - b.height
                frame.alpha_composite(b, (max(0, x), max(0, min(band_h - b.height, y))))
            data = frame.tobytes()
            proc.stdin.write(data)
            prev_key = key
            prev_data = data
    finally:
        if proc.stdin:
            try:
                proc.stdin.close()
            except Exception:
                pass
        proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("밑줄 자막 mov 인코딩 실패")
    print(f"[울자막] {out_path.name} · {band_h}px 띠 · {n}프레임 · 자막 {len(items)}개"
          f" · 정지 {static_frames}프레임 재사용 · 블록 {len(prep)}종")
    return out_path, band_top


def caption_layer(job: dict, items: list[dict], total_dur: float, out_path: Path, *,
                  band_top: int, band_bottom: int, fps: int = 30,
                  frame_w: int = 1080, frame_h: int = 1920) -> tuple[Path, int] | None:
    """job 옵션이 켜져 있을 때만 자막 레이어를 만든다(꺼져 있으면 None)."""
    if not enabled(job) or not items:
        return None
    sub_y = (job or {}).get("sub_y")
    try:
        sub_y = int(sub_y) if sub_y not in (None, "") else None
    except (TypeError, ValueError):
        sub_y = None
    return build_caption_mov(items, total_dur, out_path, band_top=band_top,
                             band_bottom=band_bottom, fps=fps,
                             frame_w=frame_w, frame_h=frame_h, sub_y=sub_y,
                             overrides=(job or {}).get("speaker_colors"),
                             show_tags=not str((job or {}).get("ul_no_tags") or "").lower() in ("1", "true", "yes", "on"))


def overlay_filter(src: str, mov_idx: int | str, y: int, out: str) -> str:
    """밑줄 자막 레이어를 한 번에 얹는 ffmpeg 필터 문자열."""
    return f"[{src}][{mov_idx}:v]overlay=0:{y}:eof_action=pass[{out}]"
