#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🎨 쇼츠 디자인 테마 4종 — news / glass / coral / mint (+classic)

`work/design-lab/html/opt1~4.html` 시안을 Pillow 로 그대로 옮긴 오버레이 렌더러.

⚠️ 2026-12-03 사용자 확정 — 엔진은 상·하단 띠를 **항상 클래식 검은 띠**로 쓴다.
   이 파일의 밴드/풀블리드 함수(render_main_overlay·render_top_band·render_sub_band·
   render_caption·render_tier_caption)는 지우지 않고 실험/미리보기용으로만 남긴다.
   실제 렌더에서 테마는 **가운데 영상 숫자 배지(render_stat_block·tier_stat_xy)** 룩에만 쓰인다.
· 캔버스 1080x1920(9:16) · 투명 오버레이 → 원본 영상(풀블리드) 위에 ffmpeg overlay
· 폰트: Pretendard(Black 900 / ExtraBold 800 / Bold 700 / SemiBold 600) · 일본어는 ZenKaku
· 외부 의존성 없음(Pillow 만) → GitHub Actions · 태블릿 워커 양쪽에서 동일 결과

테마
  news  📺 방송 뉴스형    종이 스트랩 + 시그널 레드 + 네이비 채널 블록 (사건·사고·통계·연예 뉴스)
  glass 🧊 모던 글래스형  흰 유리 카드 3장 + 민트/스카이 액센트 (테크·정보·제품·설명)
  coral 🍊 에디토리얼형   크림 + 코랄 · 회전 알약 · 형광펜 (감동·사연·인물·동물)
  mint  🌿 민트 알약형    민트→스카이 그라데이션 알약 · 민트 형광펜 (트렌디·반전·기본값)

공개 함수
  resolve_theme(raw, ...)            → ("mint", "이유") — auto/별칭/오타까지 정리
  render_main_overlay(theme, spec)   → (RGBA 1080x1920, y0)  정적 레이어(마크·제목·통계·베일)
  render_caption(theme, text, hl)    → (RGBA 밴드, y)        컷별 자막 밴드
  render_preview(theme, spec, bg)    → 합성 미리보기 PNG

3단(3tier) 모드 — 풀블리드가 아니라 '상단 320 / 영상 320~1520 / 하단 400' 구도를
지킨 채 각 밴드만 테마 룩으로 칠한다(job["layout"]="3tier").
  render_top_band(part, spec)        → RGBA 1080x320 불투명 상단 밴드
  render_sub_band(part)              → RGBA 1080x400 불투명 하단 배경
  render_stat_block(part, spec)      → 배지 카드(alpha bbox 로 잘라낸 조각)
  render_tier_caption(part, text)    → (RGBA 밴드, 화면 y)  400px 안 중앙 정렬
  render_tier3_preview(parts, spec)  → 3단 구성 합성 미리보기 PNG(검수용)
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import NamedTuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
FONT_DIR = Path(__file__).resolve().parent / "fonts"

# ── 팔레트 (opt1~4.html :root) ────────────────────────────────────────────
NEWS = {"paper": (244, 241, 232), "ink": (18, 20, 23), "red": (227, 6, 19), "navy": (18, 38, 79)}
GLASS = {"ink": (14, 26, 31), "mint": (47, 224, 176), "sky": (52, 207, 240),
         "blue": (41, 151, 255), "t2": (18, 58, 68), "b": (10, 126, 98), "label": (61, 107, 117)}
CORAL = {"cream": (242, 232, 210), "ink": (27, 27, 47), "coral": (255, 79, 0), "warm": (255, 246, 236)}
MINT = {"mint": (16, 185, 129), "mint_soft": (47, 224, 176), "sky": (52, 207, 240),
        "sky_deep": (14, 165, 233), "paper": (228, 255, 246), "ink": (4, 35, 28)}

THEME_META = {
    "news": {
        "label": "방송 뉴스형", "emoji": "📺",
        "desc": "종이 스트랩 · 시그널 레드 · 네이비 채널 블록",
        "best_for": "사건·사고·속보·통계·연예 뉴스(리센뉴스)처럼 '보도' 느낌이 필요한 편",
        "keywords": ["속보", "사건", "사고", "경찰", "검찰", "법원", "정부", "발표", "조사", "논란",
                     "통계", "기업", "경제", "주가", "선거", "정치", "단독", "공개", "체포", "재판",
                     "인터뷰", "브리핑", "당국", "규모", "기록"],
    },
    "glass": {
        "label": "모던 글래스형", "emoji": "🧊",
        "desc": "흰 유리 카드 3장 · 민트/스카이 액센트",
        "best_for": "테크·AI·제품·앱·금융·과학처럼 '설명·정보'가 중심인 편",
        "keywords": ["AI", "인공지능", "테크", "기술", "제품", "출시", "리뷰", "앱", "서비스",
                     "스마트폰", "반도체", "로봇", "우주", "연구", "발명", "금융", "투자", "요금",
                     "비교", "방법", "이유", "원리", "정리"],
    },
    "coral": {
        "label": "에디토리얼형", "emoji": "🍊",
        "desc": "크림+코랄 · 회전 알약 · 형광펜 밑줄",
        "best_for": "감동·사연·인물·동물·기적처럼 '이야기'가 중심인 편",
        "keywords": ["사연", "감동", "눈물", "기적", "인물", "동물", "강아지", "고양이", "가족",
                     "엄마", "아빠", "할머니", "할아버지", "구조", "화제", "훈훈", "선행", "기부",
                     "역사", "여행", "풍경", "일상"],
    },
    "mint": {
        "label": "민트 알약형", "emoji": "🌿",
        "desc": "민트→스카이 그라데이션 알약 · 민트 형광펜",
        "best_for": "트렌디·반전·충격·해외 이슈 등 기본값(가장 무난한 숏폼 룩)",
        "keywords": ["충격", "반전", "실화", "역대급", "해외", "화제", "폭로", "경악", "황당",
                     "신기", "놀라운", "이슈", "트렌드", "챌린지", "밈"],
    },
    "classic": {
        "label": "클래식 3단", "emoji": "🎬",
        "desc": "기존 상단 제목 + 중앙 영상 + 하단 검은 띠 자막",
        "best_for": "기존 업로드 영상과 똑같은 3단 배치가 필요할 때(수동 선택용)",
        "keywords": [],
    },
}

THEME_ORDER = ("mint", "coral", "glass", "news")

# ══ 부위별 자유 조합 (2026-12-03) ══════════════════════════════════════════
#   테마 4종은 원래 '제목+배지+자막' 한 세트였다. 이제 부위를 따로따로 고를 수 있다.
#     · title   : 상단 마크·제목   (news 종이 스트랩 / glass 유리 카드 / mint·coral 마크+제목)
#     · stat    : 중앙 숫자 배지   (news 통계 블록 / glass KPI 카드 / mint·coral 회전 알약)
#     · caption : 하단 자막        (news 종이 띠 / glass 유리 카드 / mint·coral 형광펜)
#   theme="mix" → 뉴스 제목 + 민트 배지 + 글래스 자막 (설계해 둔 기본 믹스)
#   부위 값 "none"(또는 classic) → 그 부위는 그리지 않는다 (예: stat_theme="none" = 배지 없음)
PARTS = ("title", "stat", "caption")
PART_LABEL = {"title": "제목", "stat": "배지", "caption": "자막"}
MIX_PRESET = {"title": "news", "stat": "mint", "caption": "glass"}
NO_DRAW = ("none", "classic")


class Parts(NamedTuple):
    """부위별 테마 — title(제목) · stat(배지) · caption(자막)."""
    title: str = "mint"
    stat: str = "mint"
    caption: str = "mint"

    def __str__(self) -> str:
        return " · ".join(f"{PART_LABEL[k]}={getattr(self, k)}" for k in PARTS)

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in PARTS}

    def is_plain(self) -> bool:
        """세 부위가 모두 같은 세트인가(기존 단일 theme 과 동일)."""
        return self.title == self.stat == self.caption

    def is_empty(self) -> bool:
        """그릴 부위가 하나도 없음(classic 과 같다)."""
        return all(getattr(self, k) in NO_DRAW for k in PARTS)

_ALIASES = {
    "mint": "mint", "mint-pill": "mint", "mintpill": "mint", "민트": "mint", "민트알약": "mint",
    "mint_pill": "mint", "4": "mint", "opt4": "mint",
    "coral": "coral", "orange": "coral", "opt3": "coral", "3": "coral", "코랄": "coral",
    "에디토리얼": "coral", "editorial": "coral",
    "glass": "glass", "opt2": "glass", "2": "glass", "글래스": "glass", "glassmorphism": "glass",
    "news": "news", "opt1": "news", "1": "news", "뉴스": "news", "broadcast": "news",
    "classic": "classic", "기본": "classic", "legacy": "classic", "3band": "classic", "normal": "classic",
    "auto": "auto", "자동": "auto", "ai": "auto", "": "auto", "none": "auto",
    # ── 🎞️ 3단 프리셋 4종 (2026-12-03) — 시안 1·2·3·5번 ──
    "idol_3tier": "idol_3tier", "idol3tier": "idol_3tier", "idol": "idol_3tier",
    "아이돌": "idol_3tier", "예능": "idol_3tier", "연예": "idol_3tier", "1번": "idol_3tier",
    "gauge_3tier": "gauge_3tier", "gauge3tier": "gauge_3tier", "gauge": "gauge_3tier",
    "복원": "gauge_3tier", "게이지": "gauge_3tier", "2번": "gauge_3tier",
    "hook_3tier": "hook_3tier", "hook3tier": "hook_3tier", "hook": "hook_3tier",
    "훅": "hook_3tier", "지식": "hook_3tier", "3번": "hook_3tier",
    "cine_3tier": "cine_3tier", "cine3tier": "cine_3tier", "cine": "cine_3tier",
    "시네마틱": "cine_3tier", "시네마": "cine_3tier", "5번": "cine_3tier",
    "auto3tier": "auto3tier", "auto_3tier": "auto3tier", "3단자동": "auto3tier",
    "자동3단": "auto3tier",
}

_HL_HINT = re.compile(r"[\[{]([^\]}]{1,14})[\]}]")


def _part_key(raw) -> str:
    """부위 지정값 → 테마 키. 빈값/auto 는 ""(상위 테마 따름), none/classic 은 "none"."""
    key = str(raw or "").strip().lower().replace(" ", "")
    if key in ("", "auto", "자동", "ai"):
        return ""
    if key in ("none", "없음", "off", "classic", "기본", "legacy", "3band", "normal"):
        return "none"
    return _ALIASES.get(key, key)


def normalize_parts(value) -> Parts:
    """str("mint"/"mix") · dict · 3-튜플 · Parts 를 모두 Parts 로 정리한다."""
    if isinstance(value, Parts):
        return value
    if isinstance(value, dict):
        base_key = _part_key(value.get("theme")) or "mint"
        base = Parts(**MIX_PRESET) if base_key == "mix" else Parts(base_key, base_key, base_key)
        return Parts(*[_part_key(value.get(k + "_theme")) or getattr(base, k) for k in PARTS])
    if isinstance(value, (list, tuple)):
        vals = list(value) + [None] * (3 - len(value))
        return Parts(*[(_part_key(v) or "mint") for v in vals[:3]])
    key = _part_key(value)
    if key == "mix":
        return Parts(**MIX_PRESET)
    key = key or "mint"
    return Parts(key, key, key)


# ══ 폰트 ═══════════════════════════════════════════════════════════════════
_FONTS: dict[tuple[str, int, str], ImageFont.FreeTypeFont] = {}
_FILES = {
    ("kr", 900): ["Pretendard-Black.otf", "Pretendard-ExtraBold.otf"],
    ("kr", 800): ["Pretendard-ExtraBold.otf", "Pretendard-Black.otf"],
    ("kr", 700): ["Pretendard-Bold.otf", "Pretendard-ExtraBold.otf"],
    ("kr", 600): ["Pretendard-SemiBold.otf", "Pretendard-Bold.otf"],
    ("jp", 900): ["ZenKakuGothicNew-Black.ttf", "Pretendard-Black.otf"],
    ("jp", 800): ["ZenKakuGothicNew-Black.ttf", "Pretendard-ExtraBold.otf"],
    ("jp", 700): ["ZenKakuGothicNew-Black.ttf", "Pretendard-Bold.otf"],
    ("jp", 600): ["ZenKakuGothicNew-Black.ttf", "Pretendard-SemiBold.otf"],
}


def font(weight: int, size: int, channel: str = "kr") -> ImageFont.FreeTypeFont:
    key = (channel if channel == "jp" else "kr", weight, size)
    if key in _FONTS:
        return _FONTS[key]
    names = _FILES.get((key[0], weight)) or _FILES[("kr", 800)]
    for name in names:
        p = FONT_DIR / name
        if p.exists():
            f = ImageFont.truetype(str(p), size)
            _FONTS[key] = f
            return f
    f = ImageFont.load_default(size)
    _FONTS[key] = f
    return f


# ══ CSS 재현 헬퍼 ══════════════════════════════════════════════════════════
def _mix(c1, c2, t: float):
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c1, c2))


def linear_gradient(size: tuple[int, int], stops, angle: float = 90.0) -> Image.Image:
    """CSS linear-gradient(stops, angle). angle 은 CSS 규격(0=위, 90=오른쪽, 115=오른아래)."""
    w, h = size
    if len(stops) < 2:
        stops = [(0.0, stops[0][1]), (1.0, stops[0][1])]
    stops = sorted(stops, key=lambda s: s[0])
    n = int(math.hypot(w, h)) + 2
    strip = Image.new("RGBA", (n, 1))
    px = strip.load()
    for i in range(n):
        pos = i / (n - 1)
        # 구간 찾기
        col = stops[0][1]
        for j in range(len(stops) - 1):
            p1, c1 = stops[j]
            p2, c2 = stops[j + 1]
            if p1 <= pos <= p2:
                col = _mix(c1, c2, (pos - p1) / (p2 - p1) if p2 > p1 else 0.0)
                break
        else:
            col = stops[-1][1] if pos > stops[-1][0] else stops[0][1]
        if len(col) == 3:
            col = (*col, 255)
        px[i, 0] = col
    big = strip.resize((n, n), Image.NEAREST)
    rot = big.rotate(90.0 - angle, resample=Image.BICUBIC, expand=False)
    left = (n - w) // 2
    top = (n - h) // 2
    return rot.crop((left, top, left + w, top + h))


def _alpha_mask(size, draw_fn) -> Image.Image:
    m = Image.new("L", size, 0)
    draw_fn(ImageDraw.Draw(m))
    return m


def _shadow_under(img: Image.Image, mask: Image.Image, dx: float, dy: float, blur: float, color):
    """CSS box-shadow 근사 — mask 를 (dx,dy) 옮기고 blur 한 뒤 color 로 깔아 준다."""
    if len(color) == 3:
        color = (*color, 255)
    if color[3] <= 0:
        return
    m = Image.new("L", img.size, 0)
    if abs(dx) >= 0.5 or abs(dy) >= 0.5:
        m.paste(mask, (int(round(dx)), int(round(dy))))
    else:
        m.paste(mask, (0, 0))
    if blur and blur > 0.2:
        # CSS blur 반지름 ≈ 가우시안 sigma*2.2
        m = m.filter(ImageFilter.GaussianBlur(blur * 0.5))
    layer = Image.new("RGBA", img.size, color[:3] + (0,))
    if color[3] < 255:
        m = m.point(lambda v, a=color[3]: int(v * a / 255))
    layer.putalpha(m)
    img.alpha_composite(layer)


def rounded_fill(img: Image.Image, box, radius: int, fill, shadows=(), border=None):
    """둥근 사각형(단색 또는 그라데이션) + CSS box-shadow 목록."""
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    r = int(min(radius, w / 2, h / 2))
    mask = _alpha_mask(img.size, lambda d: d.rounded_rectangle((x0, y0, x0 + w - 1, y0 + h - 1), r, fill=255))
    for sh in shadows:
        _shadow_under(img, mask, *sh)
    if isinstance(fill, Image.Image):
        layer = fill.resize((w, h), Image.BICUBIC)
    else:
        layer = Image.new("RGBA", (w, h), fill if len(fill) == 4 else (*fill, 255))
    cut = mask.crop((x0, y0, x0 + w, y0 + h))
    layer.putalpha(cut)
    img.alpha_composite(layer, (x0, y0))
    if border:
        bc = border[0] if len(border[0]) == 4 else (*border[0], 255)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((x0, y0, x0 + w - 1, y0 + h - 1), r, outline=bc, width=int(border[1]))


def text_width(text: str, f: ImageFont.FreeTypeFont, tracking: float = 0.0) -> float:
    if not text:
        return 0.0
    if tracking:
        return sum(f.getlength(ch) for ch in text) + tracking * (len(text) - 1)
    return f.getlength(text)


def draw_text(img: Image.Image, xy, text: str, f: ImageFont.FreeTypeFont, fill,
              tracking: float = 0.0, shadows=(), anchor_baseline: bool = False) -> float:
    """자간·그림자 지원 텍스트. 반환값 = 그려진 폭. xy 는 좌상단(또는 baseline 왼쪽)."""
    if not text:
        return 0.0
    if len(fill) == 3:
        fill = (*fill, 255)
    tw = text_width(text, f, tracking)
    asc, desc = f.getmetrics()
    x, y = float(xy[0]), float(xy[1])
    if shadows:
        for dx, dy, blur, color in shadows:
            layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(layer)
            if tracking:
                cx = x
                for ch in text:
                    d.text((cx, y), ch, font=f, fill=(*color[:3], 255))
                    cx += f.getlength(ch) + tracking
            else:
                d.text((x, y), text, font=f, fill=(*color[:3], 255))
            a = layer.getchannel("A")
            if blur:
                a = a.filter(ImageFilter.GaussianBlur(blur * 0.5))
            if color[3] < 255:
                a = a.point(lambda v, al=color[3]: int(v * al / 255))
            layer.putalpha(a)
            img.alpha_composite(layer, (int(round(dx)), int(round(dy))))
    d = ImageDraw.Draw(img)
    if tracking:
        cx = x
        for ch in text:
            d.text((cx, y), ch, font=f, fill=fill)
            cx += f.getlength(ch) + tracking
    else:
        d.text((x, y), text, font=f, fill=fill)
    return tw


def fit_size(text: str, weight: int, size: int, max_w: float, channel: str = "kr",
             min_size: int = 34) -> ImageFont.FreeTypeFont:
    """폭에 맞게 폰트 크기를 줄인다(최대 1px 단위)."""
    s = int(size)
    while s > min_size:
        f = font(weight, s, channel)
        if text_width(text, f, -s * 0.03) <= max_w:
            return f
        s -= 2
    return font(weight, min_size, channel)


# ══ 테마 해석 / 자동 추천 ═══════════════════════════════════════════════════
def resolve_theme(raw, title: str = "", category: str = "", channel: str = "",
                  script: str = "") -> tuple[str, str]:
    """job 의 theme 값을 (테마, 이유) 로 정리한다. auto/빈값이면 분위기로 고른다."""
    key = str(raw or "").strip().lower().replace(" ", "")
    if key in _ALIASES:
        t = _ALIASES[key]
        if t == "auto":
            return pick_theme_auto(" ".join([title, category, script]), channel)
        if t == "auto3tier":
            return pick_preset_auto(" ".join([title, category, script]), channel)
        return t, f"지정값 '{raw}'"
    return pick_theme_auto(" ".join([title, category, script]), channel)


def resolve_parts(raw, text: str = "", channel: str = "",
                  title_len: int = 0, caption_len: int = 0) -> tuple[Parts, str]:
    """theme 값을 부위별 (제목, 배지, 자막) 로 푼다.

    · 지정 세트(mint/coral/glass/news) → 세 부위 모두 그 세트 (기존과 100% 동일)
    · classic → 세 부위 모두 classic(오버레이 없음 → 예전 3단 배치)
    · mix → 뉴스 제목 + 민트 배지 + 글래스 자막 (설계 프리셋)
    · auto → 키워드로 세트를 고른 뒤, 제목·자막이 길어 가독성이 떨어질 때만
             그 부위를 뉴스 스트랩 / 글래스 카드로 바꿔 섞는다.
    """
    key = str(raw or "").strip().lower().replace(" ", "")
    if key in ("mix", "조합", "부위별", "mixparts", "combine"):
        return Parts(**MIX_PRESET), "믹스 프리셋(뉴스 제목 + 민트 배지 + 글래스 자막)"
    base, why = resolve_theme(raw, title=text, channel=channel)
    if base == "classic":
        return Parts("classic", "classic", "classic"), why
    if base in PRESET_META:
        return Parts(base, base, base), why
    if key in ("mint", "coral", "glass", "news"):
        return Parts(base, base, base), why
    # ── auto: 키워드 세트 + 부위별 가독성 보정 ──
    title = base
    notes: list[str] = []
    if title in ("mint", "coral") and title_len >= 22:
        title = "news"
        notes.append(f"제목 {title_len}자 → 뉴스 스트랩(가독성)")
    caption = base
    if caption in ("mint", "coral") and caption_len >= 26:
        caption = "glass"
        notes.append(f"자막 {caption_len}자 → 글래스 카드")
    return Parts(title, base, caption), " · ".join(([why] + notes) if notes else [why] + ["세트 유지"])


def resolve_parts_full(raw, overrides: dict | None = None, text: str = "", channel: str = "",
                       title_len: int = 0, caption_len: int = 0) -> tuple[Parts, str]:
    """theme + 부위별 지정(title_theme·stat_theme·caption_theme) → 최종 Parts.

    부위 지정이 없으면 그 부위는 상위 theme 을 따른다. "auto" 를 주면 그 부위만 자동 선택.
    "none"/"classic" 을 주면 그 부위를 그리지 않는다.
    """
    parts, why = resolve_parts(raw, text, channel, title_len, caption_len)
    overrides = overrides or {}
    out: dict[str, str] = {}
    picked: list[str] = []
    for k in PARTS:
        raw = overrides.get(k)
        if raw in (None, ""):
            raw = overrides.get(k + "_theme")
        key = _part_key(raw)
        if not key:
            out[k] = getattr(parts, k)
        else:
            out[k] = key
            if key not in NO_DRAW:
                picked.append(f"{PART_LABEL[k]}={key}")
            else:
                picked.append(f"{PART_LABEL[k]}=없음")
    if picked:
        why = " · ".join([why] + ["부위 지정 " + ", ".join(picked)])
    return Parts(**out), why


def pick_theme_auto(text: str, channel: str = "") -> tuple[str, str]:
    """제목·카테고리·대본의 키워드로 4테마 중 어울리는 것을 고른다(기본 mint)."""
    t = str(text or "")
    low = t.lower()
    scores = {k: 0.0 for k in THEME_ORDER}
    hits: dict[str, list[str]] = {k: [] for k in THEME_ORDER}
    for theme in THEME_ORDER:
        for kw in THEME_META[theme]["keywords"]:
            if kw and kw.lower() in low:
                scores[theme] += 2.0 if len(kw) > 1 else 0.6
                hits[theme].append(kw)
    # 채널 보정 — 리센뉴스(연예 뉴스)는 보도형이 기본, 숏까뜨는 민트
    ch = (channel or "").lower()
    if ch == "rescenews":
        scores["news"] += 1.2
    if ch in ("sk", "shortkkatte"):
        scores["mint"] += 0.8
    if ch == "jp":
        scores["mint"] += 0.3
    # 숫자+단위가 제목에 있으면 통계 강조 테마가 잘 맞는다
    if re.search(r"\d[\d,.]*\s*(%|퍼센트|배|억|만|위|년|일|개월|명|개)", t):
        scores["news"] += 0.8
        scores["mint"] += 0.4
    best = max(THEME_ORDER, key=lambda k: (scores[k], -THEME_ORDER.index(k)))
    if scores[best] <= 0:
        return "mint", "특별한 신호가 없어 기본값(민트)"
    why = ", ".join(dict.fromkeys(hits[best]))[:60]
    return best, f"키워드 {why}"


# ══ 텍스트 정리 ════════════════════════════════════════════════════════════
def strip_marks(text: str) -> str:
    """제목에 쓴 [강조] 표시를 없앤다."""
    return _HL_HINT.sub(r"\1", str(text or "")).strip()


def pickup_highlight(text: str, fallback_text: str = "") -> str:
    """[강조] 표시 → 그 단어. 없으면 핵심어(숫자·단위, 감정어) 자동 선택."""
    m = _HL_HINT.search(str(text or ""))
    if m:
        return m.group(1)
    src = strip_marks(fallback_text or text)
    m = re.search(r"\d[\d,.]*\s*(?:일|년|개월|%|퍼센트|배|억|만|위|명|개|곳|초|분|시간|원|달러)", src)
    if m:
        return m.group(0)
    for kw in ("펜치", "충격", "반전", "실화", "기적", "논란", "사고", "역대급", "폭로", "경악"):
        if kw in src:
            return kw
    # 마지막 어절
    words = [w for w in re.split(r"\s+", src) if w]
    return words[-1] if words else ""


def parse_stat(spec: dict) -> tuple[str, str]:
    """'435일' · '435'/'일' → (숫자, 단위). 지정이 없으면 제목·자막에서 뽑는다."""
    num = str(spec.get("stat_num") or spec.get("stat") or "").strip()
    unit = str(spec.get("stat_unit") or "").strip()
    if num and not unit:
        m = re.match(r"^([\d,.]+)\s*(.*)$", num)
        if m:
            num, unit = m.group(1), (m.group(2) or "").strip()
    if num:
        return num, unit
    src = " ".join(str(spec.get(k) or "") for k in ("title1", "title2", "caption", "script"))
    m = re.search(r"(\d[\d,.]*)\s*(일|년|개월|%|퍼센트|배|억|만|위|명|개|곳|초|분|시간|원|달러|엔)", src)
    if m:
        return m.group(1), m.group(2)
    return "", ""


# ══ 공통 요소 ══════════════════════════════════════════════════════════════
SHADOW_DARK = [(0, 2, 5, (0, 26, 32, 140)), (0, 10, 28, (0, 26, 32, 107))]
SHADOW_LG = [(0, 3, 8, (0, 26, 32, 153)), (0, 14, 36, (0, 26, 32, 115))]


def _veil(img: Image.Image, theme: str, where: str = "both") -> None:
    """가독성용 그라디언트 베일(박스 아님). mint 만 쓴다.

    where="top"|“bottom”|“both” — 부위를 섞을 때는 제목부/자막부 각각 필요한 쪽만 깔아
    다른 세트(뉴스 스트랩·글래스 카드)의 대비를 깎지 않는다.
    """
    if theme != "mint":
        # opt3(coral) 시안에는 베일이 없다 — 대비는 글자 그림자만으로 잡는다
        return
    if where in ("top", "both"):
        top = linear_gradient((W, 620), [(0.0, (3, 30, 36, 102)), (0.48, (3, 30, 36, 56)), (1.0, (3, 30, 36, 0))], 180)
        img.alpha_composite(top, (0, 0))
    if where in ("bottom", "both"):
        bot = linear_gradient((W, 560), [(0.0, (3, 30, 36, 0)), (0.52, (3, 30, 36, 36)), (1.0, (3, 30, 36, 82))], 180)
        img.alpha_composite(bot, (0, H - 560))


def _mark(img, theme: str, tag: str, channel: str = "kr") -> None:
    """상단 마크: 사각 + 룰 + 알약 태그 (coral·mint 공통 구조)."""
    if not tag:
        return
    pal = CORAL if theme == "coral" else MINT
    accent = pal["coral"] if theme == "coral" else pal["mint"]
    line_col = pal["cream"] if theme == "coral" else pal["paper"]
    if theme == "coral":
        sh = [(0, 4, 22, (12, 10, 20, 140))]
        square_sh = sh
    else:
        square_sh = [(0, 0, 18, (*MINT["mint"], 191)), (0, 2, 8, (0, 26, 32, 128))]
        sh = [(0, 2, 5, (0, 26, 32, 140))]
    # 사각
    rounded_fill(img, (56, 74, 76, 94), 0, accent, square_sh)
    # 룰
    rounded_fill(img, (94, 82.5, 226, 85.5), 0, line_col, sh)
    # 알약 태그
    f = font(800, 24, channel)
    tw = text_width(tag, f, 1.44)
    pw, ph = tw + 44, 41
    x0, y0 = 244, 64
    if theme == "coral":
        fill = CORAL["coral"]
        shadows = [(0, 8, 22, (110, 26, 0, 89))]
        fg = CORAL["warm"]
    else:
        fill = linear_gradient((int(pw) + 2, int(ph) + 2),
                               [(0.0, MINT["mint_soft"]), (1.0, MINT["sky"])], 120)
        shadows = [(0, 8, 24, (4, 40, 45, 97))]
        fg = MINT["ink"]
    rounded_fill(img, (x0, y0, x0 + pw, y0 + ph), 999, fill, shadows)
    draw_text(img, (x0 + 22, y0 + 7), tag, f, fg, tracking=1.44)


def _title_block(img, theme: str, spec: dict, top: int = 166, size: int = 96,
                 channel: str = "kr") -> None:
    """제목 2줄 — 2줄 안의 강조 단어만 테마 색으로."""
    t1 = strip_marks(spec.get("title1", ""))
    t2raw = str(spec.get("title2", "") or "")
    t2 = strip_marks(t2raw)
    hl = spec.get("hl") or ""
    pal = MINT if theme == "mint" else CORAL
    col_a = (255, 255, 255)
    col_b = pal["paper"] if theme == "mint" else pal["cream"]
    col_hl = MINT["mint"] if theme == "mint" else CORAL["coral"]
    if theme == "mint":
        hl_sh = [(0, 2, 5, (0, 40, 36, 191)), (0, 0, 26, (16, 185, 129, 140)), (0, 12, 32, (0, 26, 32, 128))]
        sh = SHADOW_LG
    else:
        hl_sh = [(0, 5, 24, (10, 8, 16, 150))]
        sh = [(0, 6, 26, (10, 8, 16, 153))]
    lh = 1.02
    y = top
    max_w = W - 112
    if t1:
        f1 = fit_size(t1, 900, size, max_w, channel)
        draw_text(img, (56, y), t1, f1, col_a, tracking=-size * 0.045, shadows=sh)
        y += int(f1.size * lh) + 10
    if t2:
        f2 = fit_size(t2, 900, size, max_w, channel)
        # 강조 단어 분해 (앞/강조/뒤)
        before, mid, after = t2, "", ""
        if hl and hl in t2:
            i = t2.index(hl)
            before, mid, after = t2[:i], hl, t2[i + len(hl):]
        elif hl:
            mid, after = "", ""
        cx = 56.0
        tr = -size * 0.045
        if before:
            cx += draw_text(img, (cx, y), before, f2, col_b, tracking=tr, shadows=sh)
        if mid:
            draw_text(img, (cx, y), mid, f2, col_hl, tracking=tr, shadows=hl_sh)
            cx += text_width(mid, f2, tr)
        if after:
            draw_text(img, (cx, y), after, f2, col_b, tracking=tr, shadows=sh)


def _caption_band(theme: str, text: str, hl: str, channel: str = "kr") -> tuple[Image.Image, int]:
    """하단 자막 밴드(테마별) — (RGBA 이미지, 화면 y)."""
    text = strip_marks(text).replace("\n", " ")
    if not text:
        text = " "
    canvas = Image.new("RGBA", (W, 320), (0, 0, 0, 0))
    if theme == "news":
        f = fit_size(text, 800, 56, 900, channel)
        tw = text_width(text, f, -1.7)
        bh, bx, by = 132, 40, 40
        bw = max(640, min(1000, int(tw) + 52 + 60))
        rounded_fill(canvas, (bx, by, bx + bw, by + bh), 0, NEWS["paper"], [(8, 8, 0, (18, 20, 23, 77))])
        rounded_fill(canvas, (bx, by, bx + 14, by + bh), 0, NEWS["red"], [])
        rounded_fill(canvas, (bx, by, bx + bw, by + 5), 0, (227, 6, 19, 229), [])
        draw_text(canvas, (bx + 52, by + (132 - f.size * 1.2) / 2 + 6), text, f, NEWS["ink"], tracking=-1.7)
        return canvas.crop((0, by - 12, W, by + bh + 16)), by - 12 + 1588 - 40
    if theme == "glass":
        f = fit_size(text, 700, 56, 880, channel)
        parts = _split_hl(text, hl)
        tw = sum(text_width(p, f, -1.7) for p, _ in parts)
        bx, by, bh = 60, 40, 126
        bw = max(560, min(960, int(tw) + 58 + 52))
        grad = linear_gradient((bw + 2, bh + 2), [(0.0, (255, 255, 255, 240)), (1.0, (255, 255, 255, 204))], 135)
        rounded_fill(canvas, (bx, by, bx + bw, by + bh), 30, grad,
                     [(0, 20, 56, (9, 30, 40, 71)), (0, 2, 8, (9, 30, 40, 36))],
                     border=((255, 255, 255, 235), 1))
        # sheen + accent
        sheen = linear_gradient((bw, int(bh * 0.46)), [(0.0, (255, 255, 255, 168)), (1.0, (255, 255, 255, 0))], 180)
        mask = _alpha_mask((bw, bh), lambda d: d.rounded_rectangle((0, 0, bw - 1, bh - 1), 30, fill=255))
        sheen.putalpha(Image.composite(sheen.getchannel("A"), Image.new("L", sheen.size, 0),
                                       mask.crop((0, 0, bw, sheen.height))))
        canvas.alpha_composite(sheen, (bx, by))
        rounded_fill(canvas, (bx, by + int(bh * 0.18), bx + 6, by + int(bh * 0.82)), 99, GLASS["mint"],
                     [(0, 0, 18, (*GLASS["mint"], 255))])
        cx = bx + 58.0
        cy = by + (bh - f.size * 1.15) / 2 + 4
        for p, is_hl in parts:
            col = GLASS["b"] if is_hl else GLASS["ink"]
            fnt = font(800, f.size, channel) if is_hl else f
            draw_text(canvas, (cx, cy), p, fnt, col, tracking=-1.7)
            cx += text_width(p, fnt, -1.7)
        return canvas.crop((0, by - 20, W, by + bh + 24)), by - 20 + 1572 - 40
    # coral / mint — 크림/민트 룰 + 형광펜 밑줄 (설계 시안처럼 1·2줄)
    pal = MINT if theme == "mint" else CORAL
    rule_col = (228, 255, 246, 140) if theme == "mint" else (242, 232, 210, 140)
    rounded_fill(canvas, (56, 0, 1056, 3), 0, rule_col, [(0, 2, 5, (0, 26, 32, 140))])
    tr = -2.56
    # 시안의 2줄 구성: 앞 문장(58/800) + 뒤 문장(64/900, 형광펜)
    head, tail = text, ""
    for sep in (",", "，", "、", "·"):
        if sep in text:
            i = text.rindex(sep)
            head, tail = text[:i + 1].strip(), text[i + 1:].strip()
            break
    if tail:
        f1 = fit_size(head, 800, 58, 960, channel)
        draw_text(canvas, (56, 29), head, f1, (255, 255, 255), tracking=-2.03,
                  shadows=[(0, 3, 8, (0, 26, 32, 153)), (0, 14, 36, (0, 26, 32, 115))])
        f2 = fit_size(tail, 900, 64, 960, channel)
        _hl_line(canvas, theme, [(tail, True)], f2, 112, tr)
    else:
        f1 = fit_size(text, 900, 64, 960, channel)
        _hl_line(canvas, theme, _split_hl(text, hl), f1, 34, tr)
    return canvas.crop((0, 0, W, 210)), 1552


def _split_hl(text: str, hl: str) -> list[tuple[str, bool]]:
    """본문을 (일반, 강조) 조각으로 나눈다. 강조어가 없으면 쉼표 뒤 문장/마지막 어절."""
    if hl and hl in text and len(hl) <= max(6, len(text) * 0.4):
        i = text.index(hl)
        return [(text[:i], False), (hl, True), (text[i + len(hl):], False)]
    if "," in text or "、" in text:
        i = max(text.rfind(","), text.rfind("、"))
        if text[i + 1:].strip():
            return [(text[:i + 1] + " ", False), (text[i + 1:].strip(), True)]
    words = text.split(" ")
    if len(words) >= 2:
        return [(" ".join(words[:-1]) + " ", False), (words[-1], True)]
    return [(text, False)]


def _hl_line(img: Image.Image, theme: str, parts: list[tuple[str, bool]], f, top: float,
             tr: float) -> None:
    """형광펜 밑줄이 있는 한 줄(coral·mint 자막)을 그린다."""
    pal = MINT if theme == "mint" else CORAL
    body = pal["paper"] if theme == "mint" else pal["cream"]
    cx = 56.0
    # 형광펜 바를 먼저 깔고 글씨를 그 위에
    for p, is_hl in parts:
        wds = text_width(p, f, tr)
        if is_hl and p.strip():
            if theme == "mint":
                bar = linear_gradient((max(2, int(wds) + 26), 34),
                                      [(0.0, (16, 185, 129, 255)), (0.62, (15, 184, 166, 255)),
                                       (1.0, (14, 165, 233, 255))], 90)
            else:
                bar = (255, 79, 0, 242)
            rounded_fill(img, (cx - 10, top + 26, cx + wds + 16, top + 26 + 34), 0, bar,
                         [(0, 10, 26, (2, 40, 48, 89))] if theme == "mint" else [])
        cx += wds
    cx = 56.0
    for p, is_hl in parts:
        draw_text(img, (cx, top), p, f, body, tracking=tr,
                  shadows=[(0, 2, 6, (0, 40, 48, 115))])
        cx += text_width(p, f, tr)


# ══ 3단(3tier) 테마 밴드 ════════════════════════════════════════════════════
#   2026-12-03 — 기존 3단 구도(상단 320 / 영상 320~1520 / 하단 400)를 유지하면서
#   각 밴드를 news·coral·glass·mint 룩으로 칠한다. 풀블리드용 render_main_overlay 는
#   좌표가 1920 전체 기준이라 320px 밴드에 그대로 넣을 수 없어, 밴드 전용 컴팩트
#   레이아웃을 따로 둔다(색·폰트·모티프는 기존 테마와 동일).
TIER_TOP_H = 320          # 상단 밴드 높이
TIER_MEDIA_Y = 320        # 중앙 영상 시작
TIER_MEDIA_H = 1200       # 중앙 영상 높이 (320~1520)
TIER_SUB_TOP = 1520       # 하단 밴드 시작
TIER_SUB_H = 400          # 하단 밴드 높이 (1520~1920)
TIER_PAD_X = 40           # 밴드 좌우 안전 여백
TIER_STAT_POS = ("tl", "bl", "tr", "br", "tc", "bc")   # 배지 놓을 자리


def _band_bg(size, stops, angle: float = 180.0) -> Image.Image:
    """밴드 배경 — 그라데이션을 불투명 RGBA 로 깔아 준다."""
    grad = linear_gradient(size, stops, angle).convert("RGBA")
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    out.alpha_composite(grad)
    return out


def _fit_tier_title(lines: list[str], max_w: float, max_h: float, channel: str = "kr",
                    size: int = 70, min_size: int = 26, gap: int = 4,
                    weight: int = 900) -> tuple[list, float]:
    """320px 밴드용 제목 2줄 — 폭/높이 둘 다 넘지 않을 때까지 폰트를 줄인다."""
    texts = [t for t in lines if t]
    if not texts:
        return [], 0.0
    s = int(size)
    while s > min_size:
        fonts = [fit_size(t, weight, s, max_w, channel, min_size=min_size) for t in texts]
        h = sum(int(f.size * 1.16) for f in fonts) + gap * (len(fonts) - 1)
        if h <= max_h and all(text_width(t, f, -s * 0.04) <= max_w for t, f in zip(texts, fonts)):
            break
        s -= 2
    else:
        fonts = [fit_size(t, weight, min_size, max_w, channel, min_size=min_size) for t in texts]
    h = sum(int(f.size * 1.16) for f in fonts) + gap * (len(fonts) - 1)
    return fonts, h


def _draw_tier_line(img: Image.Image, xy, text: str, f, base_col, hl: str = "", hl_col=None,
                    tracking: float = 0.0, shadows=()) -> float:
    """한 줄을 (앞 · 강조어 · 뒤)로 나눠 그린다 — 320px 밴드 공통 제목 그리기."""
    if not text:
        return 0.0
    x, y = float(xy[0]), float(xy[1])
    before, mid, after = text, "", ""
    if hl and hl in text:
        i = text.index(hl)
        before, mid, after = text[:i], hl, text[i + len(hl):]
    cx = x
    if before:
        cx += draw_text(img, (cx, y), before, f, base_col, tracking=tracking, shadows=shadows)
    if mid:
        cx += draw_text(img, (cx, y), mid, f, hl_col or base_col, tracking=tracking, shadows=shadows)
    if after:
        cx += draw_text(img, (cx, y), after, f, base_col, tracking=tracking, shadows=shadows)
    return cx - x


def _tier_top_news(spec: dict, channel: str) -> Image.Image:
    """상단 밴드(뉴스) — 네이비 배경 + 종이 스트랩 + 레드 바 + 채널 블록 + 카테고리 탭."""
    img = _band_bg((W, TIER_TOP_H), [(0.0, NEWS["navy"]), (1.0, (10, 22, 48))], 180)
    rounded_fill(img, (0, 0, W, 8), 0, NEWS["red"], [])                     # 상단 시그널 라인
    strap = (TIER_PAD_X, 40, W - TIER_PAD_X, 280)
    rounded_fill(img, strap, 4, NEWS["paper"], [(8, 10, 0, (18, 20, 23, 110))])
    rounded_fill(img, (TIER_PAD_X, 40, TIER_PAD_X + 16, 280), 0, NEWS["red"], [])
    cw = 170                                                                 # 채널 블록
    rounded_fill(img, (W - TIER_PAD_X - cw, 40, W - TIER_PAD_X, 280), 0, NEWS["navy"], [])
    rounded_fill(img, (W - TIER_PAD_X - cw, 40, W - TIER_PAD_X, 47), 0, NEWS["red"], [])
    label = str(spec.get("channel_label") or "")[:12]
    if label:
        fc = fit_size(label, 800, 27, cw - 24, channel)
        draw_text(img, (W - TIER_PAD_X - cw + (cw - text_width(label, fc, 0.4)) / 2,
                        40 + (240 - fc.size * 1.2) / 2 + 8), label, fc, NEWS["paper"], tracking=0.4)
    tag = str(spec.get("tag") or spec.get("category") or "")[:8]
    x0, y0 = TIER_PAD_X + 36, 56                                           # 카테고리 탭
    title_top = 108
    if tag:
        ft = font(800, 24, channel)
        tw = text_width(tag, ft, 2.2)
        rounded_fill(img, (x0, y0, x0 + tw + 36, y0 + 40), 0, NEWS["red"], [])
        draw_text(img, (x0 + 18, y0 + 8), tag, ft, (255, 255, 255), tracking=2.2)
        title_top = 116
    max_w = (W - TIER_PAD_X - cw - 34) - (x0 + 4)
    lines = [strip_marks(spec.get("title1", "")), strip_marks(spec.get("title2", ""))]
    fonts, h = _fit_tier_title([t for t in lines if t], max_w, 264 - title_top, channel, 68)
    y = title_top + max(0, int((264 - title_top - h) / 2))
    cols = [NEWS["ink"], NEWS["navy"]]
    for i, f in enumerate(fonts):
        draw_text(img, (x0, y), lines[i] if lines[i] else "", f, cols[i], tracking=-f.size * 0.04)
        y += int(f.size * 1.16) + 4
    return img


def _tier_top_coral(spec: dict, channel: str) -> Image.Image:
    """상단 밴드(코랄) — 크림 배경 + 코랄 알약 태그 + 잉크 제목 + 코랄 강조."""
    img = _band_bg((W, TIER_TOP_H), [(0.0, CORAL["warm"]), (1.0, CORAL["cream"])], 180)
    tag = str(spec.get("tag") or spec.get("category") or "")[:8]
    if tag:
        ft = font(800, 24, channel)
        tw = text_width(tag, ft, 2.2)
        rounded_fill(img, (TIER_PAD_X, 26, TIER_PAD_X + tw + 44, 72), 999, CORAL["coral"],
                     [(0, 6, 18, (110, 26, 0, 70))])
        draw_text(img, (TIER_PAD_X + 22, 26 + 9), tag, ft, CORAL["warm"], tracking=2.2)
    label = str(spec.get("channel_label") or "")[:12]
    if label:
        fc = font(800, 24, channel)
        lw = text_width(label, fc, 0.6)
        draw_text(img, (W - TIER_PAD_X - lw, 36), label, fc, CORAL["ink"], tracking=0.6)
        rounded_fill(img, (W - TIER_PAD_X - lw - 26, 44, W - TIER_PAD_X - lw - 14, 56), 0, CORAL["coral"], [])
    rounded_fill(img, (TIER_PAD_X, 88, W - TIER_PAD_X, 91), 0, (27, 27, 47, 46), [])
    hl = str(spec.get("hl") or "")
    lines = [strip_marks(spec.get("title1", "")), strip_marks(spec.get("title2", ""))]
    texts = [t for t in lines if t]
    fonts, h = _fit_tier_title(texts, W - 44 - 76, 292 - 112, channel, 74)
    y = 112 + max(0, int((292 - 112 - h) / 2))
    for i, f in enumerate(fonts):
        _draw_tier_line(img, (44, y), texts[i], f, CORAL["ink"], hl, CORAL["coral"],
                        tracking=-f.size * 0.04)
        y += int(f.size * 1.16) + 4
    rounded_fill(img, (0, TIER_TOP_H - 7, W, TIER_TOP_H), 0, CORAL["coral"], [])
    return img


def _tier_top_glass(spec: dict, channel: str) -> Image.Image:
    """상단 밴드(글래스) — 진한 틸 배경 + 흰 유리 카드 + 민트 액센트."""
    img = _band_bg((W, TIER_TOP_H), [(0.0, GLASS["t2"]), (1.0, GLASS["ink"])], 115)
    card = (TIER_PAD_X, 24, W - TIER_PAD_X, 296)
    _glass_card(img, card, 30, GLASS["mint"], channel)
    label = str(spec.get("channel_label") or "")[:12]
    tag = str(spec.get("tag") or "")[:8]
    head = tag or "SHORTS"
    fh = font(800, 23, channel)
    rounded_fill(img, (104, 52, 116, 64), 3, GLASS["mint"], [(0, 0, 12, (*GLASS["mint"], 255))])
    draw_text(img, (128, 44), head, fh, GLASS["label"], tracking=1.6)
    if label:
        fc = fit_size(label, 800, 23, 260, channel)
        lw = text_width(label, fc, 0.6)
        draw_text(img, (W - TIER_PAD_X - 28 - lw, 44), label, fc, GLASS["label"], tracking=0.6)
    hl = str(spec.get("hl") or "")
    lines = [strip_marks(spec.get("title1", "")), strip_marks(spec.get("title2", ""))]
    texts = [t for t in lines if t]
    fonts, h = _fit_tier_title(texts, W - TIER_PAD_X - 28 - 104, 260 - 82, channel, 68)
    y = 82 + max(0, int((260 - 82 - h) / 2))
    for i, f in enumerate(fonts):
        _draw_tier_line(img, (104, y), texts[i], f, GLASS["ink"], hl, GLASS["b"],
                        tracking=-f.size * 0.04)
        y += int(f.size * 1.16) + 4
    return img


def _tier_top_mint(spec: dict, channel: str) -> Image.Image:
    """상단 밴드(민트) — 진한 민트-틸 그라데이션 + 민트 알약 태그 + 흰 제목."""
    img = _band_bg((W, TIER_TOP_H), [(0.0, MINT["ink"]), (0.55, (6, 58, 62)), (1.0, (10, 74, 88))], 115)
    tag = str(spec.get("tag") or spec.get("category") or "")[:8]
    if tag:
        ft = font(800, 24, channel)
        tw = text_width(tag, ft, 2.2)
        pw = tw + 44
        pill = linear_gradient((int(pw) + 2, 48), [(0.0, MINT["mint_soft"]), (1.0, MINT["sky"])], 120)
        rounded_fill(img, (TIER_PAD_X, 26, TIER_PAD_X + pw, 74), 999, pill,
                     [(0, 8, 24, (4, 40, 45, 97))])
        draw_text(img, (TIER_PAD_X + 22, 26 + 9), tag, ft, MINT["ink"], tracking=2.2)
    label = str(spec.get("channel_label") or "")[:12]
    if label:
        fc = font(800, 24, channel)
        lw = text_width(label, fc, 0.6)
        draw_text(img, (W - TIER_PAD_X - lw, 36), label, fc, MINT["paper"], tracking=0.6)
        rounded_fill(img, (W - TIER_PAD_X - lw - 26, 44, W - TIER_PAD_X - lw - 14, 56), 0,
                     MINT["mint_soft"], [])
    hl = str(spec.get("hl") or "")
    lines = [strip_marks(spec.get("title1", "")), strip_marks(spec.get("title2", ""))]
    texts = [t for t in lines if t]
    fonts, h = _fit_tier_title(texts, W - 44 - 76, 296 - 104, channel, 74)
    y = 104 + max(0, int((296 - 104 - h) / 2))
    sh = [(0, 4, 14, (0, 26, 32, 130))]
    for i, f in enumerate(fonts):
        _draw_tier_line(img, (44, y), texts[i], f, (255, 255, 255), hl, MINT["mint_soft"],
                        tracking=-f.size * 0.04, shadows=sh)
        y += int(f.size * 1.16) + 4
    hair = linear_gradient((W, 7), [(0.0, (*MINT["mint_soft"], 255)), (1.0, (*MINT["sky"], 255))], 90)
    rounded_fill(img, (0, TIER_TOP_H - 7, W, TIER_TOP_H), 0, hair, [])
    return img


def render_top_band(part, spec: dict, channel: str = "kr") -> Image.Image:
    """3단 모드 상단 밴드(1080x320, 불투명) — part 는 title 부위 테마."""
    key = str(part or "").strip().lower()
    key = _ALIASES.get(key, key)
    if key in PRESET_META:
        img = _preset_top(key, spec, channel)
        if img.getchannel("A").getextrema()[0] < 255:
            img = img.convert("RGB").convert("RGBA")
        return img
    if key == "news":
        img = _tier_top_news(spec, channel)
    elif key == "coral":
        img = _tier_top_coral(spec, channel)
    elif key == "glass":
        img = _tier_top_glass(spec, channel)
    else:
        # 민트(기본) · classic/none 은 클래식 3단이 쓰이므로 여기 오지 않는다
        img = _tier_top_mint(spec, channel)
    if img.getchannel("A").getextrema()[0] < 255:
        # 유리 카드 테두리처럼 ImageDraw 가 알파를 직접 쓴 픽셀은 컴포지트가 아니라
        # 대입으로 들어가 반투명으로 남는다 — 밴드는 불투명해야 하므로 알파를 굽는다.
        img = img.convert("RGB").convert("RGBA")
    return img


def render_sub_band(part, channel: str = "kr", spec: dict | None = None) -> Image.Image:
    """3단 모드 하단 배경(1080x400, 불투명).

    기존 테마는 위쪽 액센트 라인만, 3단 프리셋은 워드마크·게이지·채널정보 카드까지 그린다.
    """
    key0 = str(part or "").strip().lower()
    key0 = _ALIASES.get(key0, key0)
    if key0 in PRESET_META:
        img = _preset_sub(key0, spec or {}, channel)
        if img.size != (W, TIER_SUB_H):
            img = img.resize((W, TIER_SUB_H), Image.LANCZOS)
        return img.convert("RGB").convert("RGBA")
    img = _band_bg((W, TIER_SUB_H), [(0.0, (18, 18, 18)), (1.0, (8, 8, 8))], 180)
    key = key0
    if key == "news":
        rounded_fill(img, (0, 0, W, 7), 0, NEWS["red"], [])
    elif key == "coral":
        rounded_fill(img, (0, 0, W, 7), 0, CORAL["coral"], [])
    elif key == "glass":
        hair = linear_gradient((W, 7), [(0.0, (*GLASS["mint"], 255)), (0.55, (*GLASS["sky"], 255)),
                                        (1.0, (*GLASS["blue"], 0))], 90)
        rounded_fill(img, (0, 0, W, 7), 0, hair, [])
    else:
        hair = linear_gradient((W, 7), [(0.0, (*MINT["mint_soft"], 255)), (1.0, (*MINT["sky"], 255))], 90)
        rounded_fill(img, (0, 0, W, 7), 0, hair, [])
    return img


def render_stat_block(part, spec: dict, channel: str = "kr") -> Image.Image | None:
    """배지 카드만 잘라낸 조각 — 풀블리드용 배지 룩을 그대로 재사용한다.

    전체 캔버스에 그린 뒤 알파 bbox 로 자르므로 테마별 룩(news 종이 상자 · glass KPI
    카드 · coral/mint 회전 알약)이 기존 영상과 똑같이 나온다. 숫자가 없으면 None.
    """
    key = str(part or "").strip().lower()
    key = _ALIASES.get(key, key)
    if key in NO_DRAW:
        return None
    if key in PRESET_META:
        return _stat_preset(key, spec, channel)
    num, _unit = parse_stat(spec)
    if not num:
        return None
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if key == "news":
        _news_stat(canvas, spec, channel)
    elif key == "glass":
        _glass_stat(canvas, spec, channel)
    elif key in ("coral", "mint"):
        _pill_overlay(canvas, key, spec, channel)
    else:
        return None
    bbox = canvas.getbbox()
    if not bbox:
        return None
    return canvas.crop(bbox)


def tier_stat_xy(block: Image.Image, pos: str = "tl", margin: int = 44,
                 media_y: int = TIER_MEDIA_Y, media_h: int = TIER_MEDIA_H) -> tuple[int, int]:
    """배지 조각을 중앙 영상 안 어디에 붙일지 — 기본 좌상단(아웃트로와 겹치지 않게)."""
    p = str(pos or "tl").lower()
    bw, bh = block.size
    if p == "bl":
        return margin, media_y + media_h - bh - margin
    if p == "tr":
        return W - bw - margin, media_y + margin
    if p == "br":
        return W - bw - margin, media_y + media_h - bh - margin
    if p == "tc":
        return (W - bw) // 2, media_y + margin
    if p == "bc":
        return (W - bw) // 2, media_y + media_h - bh - margin
    return margin, media_y + margin


def render_tier_caption(part, text: str, hl: str = "", channel: str = "kr",
                        band_top: int = TIER_SUB_TOP, band_h: int = TIER_SUB_H
                        ) -> tuple[Image.Image, int]:
    """3단 모드 컷 자막 — 하단 400px 밴드 안 중앙 정렬. (이미지, 붙일 y)."""
    key = str(part or "").strip().lower()
    key = _ALIASES.get(key, key)
    if key in NO_DRAW or not str(text or "").strip():
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), 0
    if key in PRESET_META:
        return render_tier_caption_preset(key, text, hl, channel)
    if not hl:
        hl = pickup_highlight("", text)
    img, _ = _caption_band(key, text, hl, channel)
    if img.height > band_h - 16:                      # 넘치면 밴드에 맞게 축소
        k = (band_h - 16) / img.height
        img = img.resize((W, band_h - 16), Image.LANCZOS)
    y = band_top + max(8, (band_h - img.height) // 2)
    return img, y


def render_tier3_preview(parts, spec: dict, bg_path: str | Path, out_png: str | Path,
                         channel: str = "kr", stat_pos: str = "tl") -> Path:
    """3단 구성 검수용 미리보기 — 원본 프레임을 1080x1200 으로 크롭해 밴드 사이에 끼운다."""
    parts = normalize_parts(parts)
    bg = Image.open(bg_path).convert("RGBA")
    # 1080x1200 커버 크롭(가로 꽉 채우고 세로 중앙 크롭)
    k = max(W / bg.width, TIER_MEDIA_H / bg.height)
    vid = bg.resize((max(W, int(bg.width * k)), max(TIER_MEDIA_H, int(bg.height * k))), Image.LANCZOS)
    left = (vid.width - W) // 2
    top = (vid.height - TIER_MEDIA_H) // 2
    vid = vid.crop((left, top, left + W, top + TIER_MEDIA_H))
    frame = Image.new("RGBA", (W, H), (12, 12, 12, 255))
    frame.alpha_composite(vid, (0, TIER_MEDIA_Y))
    band = render_sub_band(parts.caption, channel, spec)
    frame.alpha_composite(band, (0, TIER_SUB_TOP))
    cap, cy = render_tier_caption(parts.caption, spec.get("caption") or "", spec.get("cap_hl") or "", channel)
    stat = render_stat_block(parts.stat, spec, channel)
    if stat is not None:
        key0 = _ALIASES.get(str(parts.stat).strip().lower(), str(parts.stat).strip().lower())
        if key0 in PRESET_META:
            xy = preset_stat_xy(key0, stat, spec, cy if cy else None)
        else:
            pos = stat_pos if stat_pos != "tl" else "tl"
            xy = tier_stat_xy(stat, pos)
        frame.alpha_composite(stat, xy)
    frame.alpha_composite(render_top_band(parts.title, spec, channel), (0, 0))
    if cap.width > 1:
        frame.alpha_composite(cap, (0, cy))
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    frame.convert("RGB").save(out, quality=95)
    return out


# ══ 3단 프리셋 4종 (2026-12-03) ═════════════════════════════════════════════
#   인기 쇼츠 시안 1·2·3·5번을 '상단 검은 띠(320) / 중앙 영상(1200) / 하단 검은 띠(400)'
#   3단 구도로 옮긴 것. 밴드 배경은 검정 그대로 두고, 그 안의 배지·태그·게이지·자막만
#   시안 룩으로 그린다(가운데 영상 악션은 render_shorts 가 그대로 담당).
#
#     idol_3tier  🎤 1번 예능·아이돌 — 기울어진 주황 배지 · (ㅋㅋㅋ) 팝업 · 보라 화자 알약+자막
#                                     · 하단 워드마크 + 주황 진행 게이지
#     gauge_3tier 🔧 2번 이슈·복원 게이지 — 빨강 태그+노랑 박스 · 골드 화자 배지
#                                     · 노란 외곽선 자막 · 하단 복원 진행도 게이지
#     hook_3tier  📌 3번 지식·이슈 훅 — 골드 키커+룰선 · 노란 형광 마커 제목 · POINT 카드
#                                     · 고대비 박스 자막 · 하단 핸들·타임
#     cine_3tier  🎞️ 5번 시네마틱 — 골드 키커 + 세리프 제목 · 연도/부제 · 인용 자막
#                                     · 하단 채널명·EP·실화 고지
#
#   기존 테마(news·glass·coral·mint)는 그대로 두고, 이 4종은 이름으로 골랐을 때만 쓴다.
#   theme="auto3tier" 면 제목·대본 키워드로 4종 중 하나를 고른다.
PRESET_META = {
    "idol_3tier": {
        "label": "예능·아이돌 3단", "emoji": "🎤",
        "desc": "기울어진 주황 배지 · 화자 컬러 · (ㅋㅋㅋ) 팝업 · 보라 화자 알약 자막 · 하단 워드마크+진행 게이지",
        "best_for": "연예·아이돌·예능·인터뷰·리액션 편",
        "keywords": ["아이돌", "데뷔", "무대", "연예", "예능", "인터뷰", "리액션", "컴백",
                     "콘서트", "앨범", "멤버", "가수", "배우", "직캠", "팬", "걸그룹",
                     "보이그룹", "레전드", "웃음", "예능감"],
    },
    "gauge_3tier": {
        "label": "이슈·복원 게이지 3단", "emoji": "🔧",
        "desc": "빨강 태그 + 노랑 박스 · 골드 화자 배지 · 노란 외곽선 자막 · 복원 진행도 게이지",
        "best_for": "실제 사례·수리·복원·진행형 이슈 편",
        "keywords": ["복원", "수리", "실제 사례", "사례", "고장", "냉장고", "공사", "재건",
                     "발굴", "복구", "수리 기사", "전문가", "12년", "고쳤", "버리려다",
                     "진행도", "작업"],
    },
    "hook_3tier": {
        "label": "지식·이슈 훅 3단", "emoji": "📌",
        "desc": "골드 키커 + 룰선 · 노란 형광 마커 제목 · POINT 콜아웃 · 고대비 박스 자막 · 채널·타임",
        "best_for": "지식·통계·이슈 훅·설명형 편",
        "keywords": ["하루", "통행", "개통", "통계", "지식", "원리", "분석", "포인트",
                     "데이터", "증가", "만 명", "차로", "다리", "몰려든", "이유"],
    },
    "cine_3tier": {
        "label": "시네마틱 3단", "emoji": "🎞️",
        "desc": "골드 키커 + 세리프 제목 · 연도·부제 · 인용 자막 · 채널명·EP·실화 고지",
        "best_for": "실화·다큐·사연·역사·미스터리 편",
        "keywords": ["실화", "그날", "그때", "1987", "기록", "잊혀", "다큐", "미스터리",
                     "세월", "진실", "아무도", "믿지", "밤에", "이야기"],
    },
}
PRESET_ORDER = ("idol_3tier", "gauge_3tier", "hook_3tier", "cine_3tier")

IDOL = {"bg": (7, 7, 10), "line": (255, 77, 0), "hl": (255, 226, 61), "dim": (139, 139, 147),
        "pill": (142, 107, 226), "box": (156, 130, 228), "mark": (255, 90, 18)}
GAUGE = {"bg": (8, 8, 10), "line": (255, 196, 0), "tag": (228, 43, 33), "box": (255, 212, 0),
         "dim": (124, 124, 132), "ink": (16, 16, 20)}
HOOK = {"bg": (5, 7, 12), "gold": (255, 194, 75), "orange": (255, 90, 18),
        "marker": (255, 216, 74), "dim": (154, 154, 164)}
CINES = {"bg": (4, 5, 10), "gold": (201, 164, 76), "paper": (250, 248, 243),
         "dim": (142, 139, 132)}

CHANNEL_HANDLE = {"kr": "@별별해외이슈", "jp": "@ショッと見て", "sk": "@숏까뜨",
                  "shortkkatte": "@숏까뜨", "rescenews": "@리쎈뉴스"}
CHANNEL_WORDMARK = {"kr": "별별해외이슈", "jp": "ショッと見て", "sk": "숏까뜨",
                    "shortkkatte": "숏까뜨", "rescenews": "리센뉴스"}
CHANNEL_NOTE = {"kr": "매일 저녁 7시 · 해외 이슈", "jp": "毎日 19時 · 世界のニュース",
                "sk": "매일 저녁 7시 · 연예", "shortkkatte": "매일 저녁 7시 · 연예",
                "rescenews": "매일 저녁 7시 · 리센느 소식"}
_SERIF_PATHS = [FONT_DIR / "NotoSerifCJKkr-Regular.otf",
                Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"),
                Path("/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc"),
                Path("/usr/share/fonts/pickle-hwp/NotoSerifCJKkr-Regular.otf")]
_serif_cache: dict[int, ImageFont.FreeTypeFont] = {}


def serif_font(size: int, channel: str = "kr") -> ImageFont.FreeTypeFont:
    """시네마틱 제목용 세리프 — 없으면 GmarketSans 로 대체(렌더는 계속)."""
    if size in _serif_cache:
        return _serif_cache[size]
    for p in _SERIF_PATHS:
        try:
            if p.exists():
                f = ImageFont.truetype(str(p), size, index=0)
                _serif_cache[size] = f
                return f
        except Exception:
            continue
    f = ImageFont.truetype(str(FONT_DIR / "GmarketSansBold.otf"), size)
    _serif_cache[size] = f
    return f


def _ctext(img, y: float, text: str, f, fill, tracking: float = 0.0, shadows=()) -> float:
    """가로 가운데 정렬 텍스트 — 그린 폭을 돌려준다."""
    if not text:
        return 0.0
    tw = text_width(text, f, tracking)
    draw_text(img, ((W - tw) / 2, y), text, f, fill, tracking, shadows)
    return tw


def _fit_serif(text: str, size: int, max_w: float, channel: str = "kr",
               min_size: int = 26) -> ImageFont.FreeTypeFont:
    """세리프 제목용 폭 맞춤 — 자간 6 을 포함해 잰다."""
    s = int(size)
    while s > min_size:
        f = serif_font(s, channel)
        if text_width(text, f, 6) <= max_w:
            return f
        s -= 2
    return serif_font(min_size, channel)


def _grad_rot_badge(img, cx: float, cy: float, parts, f, deg: float = -3.0,
                    padx: int = 38, pady: int = 14, radius: int = 5, stops=None) -> None:
    """기울어진 그라데이션 배지 — 글자를 레이어에 그린 뒤 통째로 회전한다."""
    tr = -1.2
    tw = sum(text_width(t, f, tr) for t, _ in parts)
    asc, desc = f.getmetrics()
    w, h = int(tw + padx * 2), int(asc + desc + pady * 2)
    mask = _alpha_mask((w, h), lambda d: d.rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=255))
    grad = linear_gradient((w, h), stops or [(0.0, (255, 155, 33)), (0.5, (255, 90, 18)),
                                             (1.0, (240, 53, 10))], 100)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    layer.paste(grad, (0, 0), mask)
    x = float(padx)
    for t, col in parts:
        draw_text(layer, (x, pady), t, f, col, tr)
        x += text_width(t, f, tr)
    layer = layer.rotate(deg, resample=Image.BICUBIC, expand=True)
    pos = (int(cx - layer.width / 2), int(cy - layer.height / 2))
    sh = Image.new("L", img.size, 0)
    sh.paste(layer.getchannel("A"), (pos[0], pos[1] + 9))
    sh = sh.filter(ImageFilter.GaussianBlur(7))
    dark = Image.new("RGBA", img.size, (0, 0, 0, 0))
    dark.putalpha(sh.point(lambda v: int(v * 0.55)))
    img.alpha_composite(dark)
    img.alpha_composite(layer, pos)


def _marker_line(img, y: float, text: str, f, hl: str, body_col, hl_col,
                 tracking: float = -1.6, mark_col=(255, 216, 74), pad: int = 14) -> None:
    """노란 형광 마커가 깔린 한 줄 — 강조어 뒤에 마커를 먼저 깔고 글자를 얹는다."""
    tw = text_width(text, f, tracking)
    x0 = (W - tw) / 2
    if hl and hl in text:
        before = text[:text.index(hl)]
        mx0 = x0 + text_width(before, f, tracking) - pad * 0.5
        mx1 = mx0 + text_width(hl, f, tracking) + pad
        asc, desc = f.getmetrics()
        rounded_fill(img, (mx0, y + 2, mx1, y + asc + desc * 0.4), 8, mark_col, [])
    if hl and hl in text:
        i = text.index(hl)
        x = x0
        if text[:i]:
            x += draw_text(img, (x, y), text[:i], f, body_col, tracking)
        x += draw_text(img, (x, y), hl, f, hl_col, tracking)
        if text[i + len(hl):]:
            draw_text(img, (x, y), text[i + len(hl):], f, body_col, tracking)
    else:
        draw_text(img, (x0, y), text, f, body_col, tracking)


def _preset_pct(spec: dict, default: float = 0.45) -> float:
    """진행 게이지 % — spec.progress(0~1 또는 0~100) → 제목·자막의 '45%' → 기본값."""
    raw = spec.get("progress")
    if raw not in (None, ""):
        try:
            v = float(str(raw).strip().rstrip("%"))
            return max(0.0, min(1.0, v / 100.0 if v > 1 else v))
        except ValueError:
            pass
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", " ".join(
        str(spec.get(k) or "") for k in ("caption", "title2", "title1")))
    if m:
        return max(0.0, min(1.0, float(m.group(1)) / 100.0))
    return default


def _progress_bar(img, x0: float, y0: float, x1: float, y1: float, pct: float,
                  stops, radius: int, track=(255, 255, 255, 28)) -> None:
    rounded_fill(img, (x0, y0, x1, y1), radius, track, [])
    xf = x0 + (x1 - x0) * max(0.0, min(1.0, pct))
    if xf - x0 > 3:
        grad = linear_gradient((int(xf - x0), int(y1 - y0)), stops, 90)
        rounded_fill(img, (x0, y0, xf, y1), radius, grad, [])


def _credit_text(spec: dict, channel: str) -> str:
    credit = str(spec.get("credit") or spec.get("bottom_credit") or "").strip()
    if credit:
        return credit if credit.startswith("출처") else f"출처: {credit}"
    label = str(spec.get("channel_label") or CHANNEL_WORDMARK.get(channel, ""))
    return f"출처: {label}" if label else ""


def _wrap_lines(text: str, f, max_w: float, max_lines: int = 2) -> list[str]:
    """폭에 맞춰 어절 단위로 줄바꿈(최대 max_lines)."""
    text = str(text or "").strip()
    if not text:
        return []
    words = text.split(" ")
    lines: list[str] = []
    cur = ""
    for w in words:
        nxt = (cur + " " + w).strip()
        if not cur or text_width(nxt, f, -1.2) <= max_w:
            cur = nxt
        else:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines - 1:
                break
    rest = " ".join(words[sum(len(x.split()) for x in lines):]) if lines else cur
    if rest:
        lines.append(rest)
    return lines[:max_lines]


# ── 상단 밴드 (1080x320) ────────────────────────────────────────────────────
def _preset_top_idol(spec: dict, channel: str) -> Image.Image:
    img = Image.new("RGBA", (W, TIER_TOP_H), IDOL["bg"] + (255,))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 6], fill=IDOL["line"] + (255,))

    t1 = strip_marks(spec.get("title1", ""))
    if t1:
        f1 = fit_size(t1, 800, 62, 980, channel, min_size=34)
        _ctext(img, 42, t1, f1, (255, 255, 255, 246), -1.8)

    t2 = strip_marks(spec.get("title2", ""))
    if t2:
        f2 = fit_size(t2, 900, 58, 840, channel, min_size=30)
        hl = str(spec.get("hl") or "")
        parts: list[tuple[str, tuple]] = []
        if hl and hl in t2:
            i = t2.index(hl)
            if t2[:i]:
                parts.append((t2[:i], (255, 255, 255, 255)))
            parts.append((hl, IDOL["hl"] + (255,)))
            if t2[i + len(hl):]:
                parts.append((t2[i + len(hl):], (255, 255, 255, 255)))
        else:
            parts = [(t2, (255, 255, 255, 255))]
        _grad_rot_badge(img, W / 2, 182, parts, f2)
    elif t1:
        pass

    credit = _credit_text(spec, channel)
    if credit:
        _ctext(img, 268, credit, font(600, 21, channel), IDOL["dim"] + (255,), 0.2)
    return img


def _preset_top_gauge(spec: dict, channel: str) -> Image.Image:
    img = Image.new("RGBA", (W, TIER_TOP_H), GAUGE["bg"] + (255,))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 6], fill=GAUGE["line"] + (255,))

    tag = str(spec.get("tag") or spec.get("category") or "실제 사례")[:8]
    ft = font(800, 25, channel)
    tw = text_width(tag, ft, 0.6)
    rounded_fill(img, (48, 44, 48 + tw + 40, 88), 6, GAUGE["tag"], [])
    draw_text(img, (68, 52), tag, ft, (255, 255, 255, 255), 0.6)

    t1 = strip_marks(spec.get("title1", ""))
    tx = 48 + tw + 56
    if t1:
        f1 = fit_size(t1, 800, 46, W - 48 - tx, channel, min_size=24)
        draw_text(img, (tx, 48), t1, f1, (255, 255, 255, 246), -1.2)

    t2 = strip_marks(spec.get("title2", ""))
    if t2:
        f2 = fit_size(t2, 900, 54, W - 96 - 56, channel, min_size=28)
        bw = text_width(t2, f2, -1.8) + 52
        rounded_fill(img, (48, 112, 48 + bw, 200), 4, GAUGE["box"], [(5, 8, 14, (0, 0, 0, 130))])
        draw_text(img, (74, 126), t2, f2, GAUGE["ink"] + (255,), -1.8)

    credit = _credit_text(spec, channel)
    if credit:
        draw_text(img, (48, 236), credit, font(600, 22, channel), GAUGE["dim"] + (255,), 0.2)
    return img


def _preset_top_hook(spec: dict, channel: str) -> Image.Image:
    img = Image.new("RGBA", (W, TIER_TOP_H), HOOK["bg"] + (255,))
    d = ImageDraw.Draw(img)
    label = str(spec.get("channel_label") or CHANNEL_WORDMARK.get(channel, ""))[:12]
    if label:
        d.rectangle([48, 34, 62, 56], fill=HOOK["orange"] + (255,))
        draw_text(img, (74, 32), label, font(700, 22, channel), (255, 255, 255, 235), 1.4)

    kicker = str(spec.get("kicker") or "해 외 이 슈")
    fk = font(700, 20, channel)
    kw = _ctext(img, 80, kicker, fk, HOOK["gold"] + (245,), 8)
    cy = 92
    d.line([((W / 2 - kw / 2 - 104), cy), ((W / 2 - kw / 2 - 26), cy)], fill=HOOK["gold"] + (140,), width=2)
    d.line([((W / 2 + kw / 2 + 26), cy), ((W / 2 + kw / 2 + 104), cy)], fill=HOOK["gold"] + (140,), width=2)

    t1 = strip_marks(spec.get("title1", ""))
    hl = str(spec.get("hl") or "")
    if t1:
        f1 = fit_size(t1, 900, 54, 960, channel, min_size=28)
        _marker_line(img, 112, t1, f1, hl, (255, 255, 255, 252), (20, 20, 20, 255))
    t2 = strip_marks(spec.get("title2", ""))
    if t2:
        f2 = fit_size(t2, 900, 54, 960, channel, min_size=28)
        _marker_line(img, 190, t2, f2, hl if (hl and hl not in t1) else "",
                     (255, 255, 255, 252), (20, 20, 20, 255))

    credit = str(spec.get("credit") or spec.get("bottom_credit") or "").strip()
    if credit:
        _ctext(img, 278, credit if credit.startswith("출처") else f"출처: {credit}",
               font(600, 21, channel), HOOK["dim"] + (255,), 0.2)
    return img


def _preset_top_cine(spec: dict, channel: str) -> Image.Image:
    img = Image.new("RGBA", (W, TIER_TOP_H), CINES["bg"] + (255,))
    d = ImageDraw.Draw(img)
    kicker = str(spec.get("kicker") or "A  T R U E  S T O R Y")
    fk = font(700, 18, channel)
    kw = _ctext(img, 34, kicker, fk, CINES["gold"] + (240,), 5)
    d.line([((W / 2 - kw / 2 - 150), 56), ((W / 2 - kw / 2 - 100), 56)],
           fill=CINES["gold"] + (130,), width=2)
    d.line([((W / 2 + kw / 2 + 100), 56), ((W / 2 + kw / 2 + 150), 56)],
           fill=CINES["gold"] + (130,), width=2)

    t1 = strip_marks(spec.get("title1", ""))
    t2 = strip_marks(spec.get("title2", ""))
    asc, desc = serif_font(68, channel).getmetrics()
    y = 70
    for t in (t1, t2):
        if not t:
            continue
        ft = _fit_serif(t, 68, 960, channel)
        tw = text_width(t, ft, 5)
        draw_text(img, ((W - tw) / 2, y), t, ft, CINES["paper"] + (255,), 5)
        y += int(asc * 0.95) + 2

    sub = str(spec.get("year") or spec.get("eyebrow") or "").strip()
    if not sub:
        m = re.search(r"(19\d{2}|20\d{2})", t1 + " " + t2)
        if m:
            sub = "  ".join(m.group(1)) + "  ·  잊 혀 진 기 록"
    if sub:
        _ctext(img, 258, sub, font(600, 21, channel), (220, 211, 193, 240), 3)
    return img


def _preset_top(key: str, spec: dict, channel: str) -> Image.Image:
    if key == "idol_3tier":
        return _preset_top_idol(spec, channel)
    if key == "gauge_3tier":
        return _preset_top_gauge(spec, channel)
    if key == "hook_3tier":
        return _preset_top_hook(spec, channel)
    return _preset_top_cine(spec, channel)


# ── 하단 밴드 (1080x400) ────────────────────────────────────────────────────
def _preset_sub_idol(spec: dict, channel: str) -> Image.Image:
    img = Image.new("RGBA", (W, TIER_SUB_H), IDOL["bg"] + (255,))
    wordmark = str(spec.get("wordmark") or CHANNEL_WORDMARK.get(channel, ""))
    if wordmark:
        f = font(800, 54, channel)
        _ctext(img, 34, wordmark, f, IDOL["mark"] + (255,), -1.2)
    handle = str(spec.get("handle") or CHANNEL_HANDLE.get(channel, ""))
    if handle:
        _ctext(img, 106, f"YOUTUBE  ·  {handle}", font(600, 21, channel),
               (110, 110, 118, 255), 3)
    d = ImageDraw.Draw(img)
    d.line([((W / 2 - 120), 152), ((W / 2 + 120), 152)], fill=(255, 255, 255, 26), width=2)
    note = str(spec.get("sub_note") or CHANNEL_NOTE.get(channel, ""))
    if note:
        _ctext(img, 172, note, font(600, 21, channel), IDOL["dim"] + (240,), 1.2)
    pct = _preset_pct(spec, 0.46)
    d.rectangle([0, 378, W, TIER_SUB_H], fill=(27, 27, 32, 255))
    d.rectangle([0, 378, int(W * pct), TIER_SUB_H], fill=IDOL["line"] + (255,))
    return img


def _preset_sub_gauge(spec: dict, channel: str) -> Image.Image:
    img = Image.new("RGBA", (W, TIER_SUB_H), GAUGE["bg"] + (255,))
    pct = _preset_pct(spec, 0.45)
    label = str(spec.get("gauge_label") or "복원 진행도")[:16]
    draw_text(img, (48, 30), label, font(700, 34, channel), (255, 255, 255, 240))
    pct_txt = f"{int(round(pct * 100))}%"
    fp = font(900, 38, channel)
    draw_text(img, (W - 48 - text_width(pct_txt, fp), 26), pct_txt, fp, GAUGE["line"] + (255,))
    _progress_bar(img, 48, 92, W - 48, 116, pct,
                  [(0.0, (255, 224, 122)), (1.0, (255, 122, 18))], 12)
    note = str(spec.get("sub_note") or "실제 사례 재구성")
    draw_text(img, (48, 140), note, font(600, 22, channel), GAUGE["dim"] + (255,), 0.2)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 378, W, TIER_SUB_H], fill=(23, 23, 27, 255))
    d.rectangle([0, 378, int(W * pct), TIER_SUB_H], fill=GAUGE["line"] + (255,))
    return img


def _preset_sub_hook(spec: dict, channel: str) -> Image.Image:
    img = Image.new("RGBA", (W, TIER_SUB_H), HOOK["bg"] + (255,))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 4], fill=HOOK["gold"] + (60,))
    handle = str(spec.get("handle") or CHANNEL_HANDLE.get(channel, ""))
    if handle:
        draw_text(img, (48, 300), handle, font(600, 22, channel), HOOK["dim"] + (235,), 1.2)
    tlabel = str(spec.get("time_label") or "")
    if tlabel:
        ft = font(600, 22, channel)
        draw_text(img, (W - 48 - text_width(tlabel, ft, 1.2), 300), tlabel, ft,
                  HOOK["dim"] + (235,), 1.2)
    return img


def _preset_sub_cine(spec: dict, channel: str) -> Image.Image:
    img = Image.new("RGBA", (W, TIER_SUB_H), CINES["bg"] + (255,))
    d = ImageDraw.Draw(img)
    d.line([(48, 44), (W - 48, 44)], fill=(255, 255, 255, 28), width=2)
    label = str(spec.get("wordmark") or CHANNEL_WORDMARK.get(channel, ""))
    if label:
        draw_text(img, (48, 70), label, font(700, 30, channel), (255, 255, 255, 232), 5)
    ep = str(spec.get("episode") or "")
    if ep:
        fe = font(700, 26, channel)
        draw_text(img, (W - 48 - text_width(ep, fe, 3), 74), ep, fe, CINES["gold"] + (230,), 3)
    note = str(spec.get("sub_note") or "실화를 바탕으로 재구성한 이야기입니다")
    _ctext(img, 140, note, font(600, 20, channel), CINES["dim"] + (220,), 0.6)
    d.line([(0, TIER_SUB_H - 4), (W, TIER_SUB_H - 4)], fill=CINES["gold"] + (110,), width=2)
    return img


def _preset_sub(key: str, spec: dict, channel: str) -> Image.Image:
    if key == "idol_3tier":
        return _preset_sub_idol(spec, channel)
    if key == "gauge_3tier":
        return _preset_sub_gauge(spec, channel)
    if key == "hook_3tier":
        return _preset_sub_hook(spec, channel)
    return _preset_sub_cine(spec, channel)


# ── 자막 (영상 아래쪽 / 하단 밴드) ─────────────────────────────────────────
def _caption_idol(text: str, channel: str) -> Image.Image:
    f = fit_size(text, 800, 56, 900, channel, min_size=32)
    tw = text_width(text, f, -1.2)
    bw, bh = tw + 70, int(f.size * 1.6) + 8
    cv = Image.new("RGBA", (W, int(bh) + 30), (0, 0, 0, 0))
    rounded_fill(cv, ((W - bw) / 2, 10, (W + bw) / 2, 10 + bh), 8, IDOL["box"] + (214,), [])
    ImageDraw.Draw(cv).text((W / 2, 10 + bh / 2 + f.size * 0.34), text, font=f,
                            fill=(255, 255, 255, 255), anchor="mm",
                            stroke_width=2, stroke_fill=(90, 62, 160, 255))
    return cv


def _caption_gauge(text: str, channel: str) -> Image.Image:
    lines = _wrap_lines(text, font(900, 56, channel), 940, 2)
    f = font(900, 56, channel)
    if len(lines) == 2:
        f = font(900, 50, channel)
    asc, desc = f.getmetrics()
    lh = int((asc + desc) * 1.04)
    h = lh * max(1, len(lines)) + 34
    cv = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(cv)
    y = 17
    for ln in lines:
        d.text((W / 2, y), ln, font=f, fill=(255, 255, 255, 255), anchor="ma",
               stroke_width=8, stroke_fill=GAUGE["line"] + (255,))
        y += lh
    return cv


def _caption_hook(text: str, channel: str) -> Image.Image:
    f = font(800, 48, channel)
    lines = _wrap_lines(text, f, 900, 2)
    asc, desc = f.getmetrics()
    lh = int((asc + desc) * 1.06)
    bh = lh * max(1, len(lines)) + 40
    cv = Image.new("RGBA", (W, bh + 16), (0, 0, 0, 0))
    bw = max(text_width(ln, f, -1.2) for ln in lines) + 80
    rounded_fill(cv, ((W - bw) / 2, 8, (W + bw) / 2, 8 + bh), 10, (6, 8, 12, 218),
                 [(0, 6, 18, (0, 0, 0, 120))], border=((255, 255, 255, 34), 1))
    y = 26
    for ln in lines:
        tw = text_width(ln, f, -1.2)
        draw_text(cv, ((W - tw) / 2, y), ln, f, (255, 255, 255, 252), -1.2)
        y += lh
    return cv


def _caption_cine(text: str, channel: str) -> Image.Image:
    f = font(600, 44, channel)
    lines = _wrap_lines(text, f, 860, 2)
    asc, desc = f.getmetrics()
    lh = int((asc + desc) * 1.15)
    h = lh * max(1, len(lines)) + 20
    cv = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(cv)
    y = 10
    for ln in lines:
        tw = text_width(ln, f, 1.5)
        d.text(((W - tw) / 2, y), ln, font=f, fill=(242, 238, 228, 240),
               stroke_width=5, stroke_fill=(0, 0, 0, 130))
        y += lh
    return cv


def _preset_caption(key: str, text: str, channel: str) -> Image.Image:
    if key == "idol_3tier":
        return _caption_idol(text, channel)
    if key == "gauge_3tier":
        return _caption_gauge(text, channel)
    if key == "hook_3tier":
        return _caption_hook(text, channel)
    return _caption_cine(text, channel)


def preset_caption_xy(key: str, cap: Image.Image) -> int:
    """프리셋 자막을 붙일 화면 y — idol/gauge/cine 은 영상 아래, hook 은 하단 밴드."""
    if key == "hook_3tier":
        return TIER_SUB_TOP + 18
    if key == "cine_3tier":
        return TIER_MEDIA_Y + TIER_MEDIA_H - cap.height - 150
    return TIER_MEDIA_Y + TIER_MEDIA_H - 120 - cap.height


def render_tier_caption_preset(key: str, text: str, hl: str = "", channel: str = "kr"):
    """프리셋 컷 자막 — (이미지, 화면 y)."""
    text = strip_marks(text).replace("\n", " ").strip()
    if not text:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), 0
    cap = _preset_caption(key, text, channel)
    return cap, preset_caption_xy(key, cap)


# ── 배지 (영상 위 화자 알약 / POINT 카드) ─────────────────────────────────
def _stat_idol(spec: dict, channel: str) -> Image.Image | None:
    label = str(spec.get("speaker") or spec.get("tag") or "화자")[:10]
    if not label:
        return None
    f = font(700, 30, channel)
    w = text_width(label, f, 1) + 56
    h = 54
    cv = Image.new("RGBA", (int(w) + 40, h + 46), (0, 0, 0, 0))
    x0 = 20
    rounded_fill(cv, (x0, 6, x0 + w, 6 + h), 9, IDOL["pill"] + (238,), [])
    ImageDraw.Draw(cv).polygon([(x0 + w / 2 - 11, 6 + h - 2), (x0 + w / 2 + 11, 6 + h - 2),
                                (x0 + w / 2, 6 + h + 14)], fill=IDOL["pill"] + (238,))
    ImageDraw.Draw(cv).text((x0 + w / 2, 6 + h / 2 + 1), label, font=f, anchor="mm",
                            fill=(255, 255, 255, 255))
    bb = cv.getbbox()
    return cv.crop(bb) if bb else None


def _stat_gauge(spec: dict, channel: str) -> Image.Image | None:
    label = str(spec.get("speaker") or spec.get("tag") or "전문가")[:10]
    f = font(700, 30, channel)
    w = text_width(label, f, 1) + 56
    h = 54
    cv = Image.new("RGBA", (int(w) + 40, h + 30), (0, 0, 0, 0))
    x0 = 20
    _grad_badge = linear_gradient((int(w), h), [(0.0, (255, 232, 166)), (0.5, (255, 204, 92)),
                                                (1.0, (231, 160, 43))], 100)
    rounded_fill(cv, (x0, 6, x0 + w, 6 + h), 9, _grad_badge, [(0, 5, 9, (0, 0, 0, 140))])
    ImageDraw.Draw(cv).text((x0 + w / 2, 6 + h / 2 + 1), label, font=f, anchor="mm",
                            fill=(36, 24, 2, 255))
    bb = cv.getbbox()
    return cv.crop(bb) if bb else None


def _stat_hook(spec: dict, channel: str) -> Image.Image | None:
    title = str(spec.get("point_title") or spec.get("stat_label") or "").strip()
    sub = str(spec.get("point_sub") or "").strip()
    if not title:
        return None          # 포인트 정보가 없으면 카드를 그리지 않는다(제목 중복 방지)
    title = title[:16]
    sub = sub[:22]
    w, h = 430, 138
    cv = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rounded_fill(cv, (2, 6, w - 2, h - 2), 10, (12, 14, 20, 226),
                 [(0, 8, 18, (0, 0, 0, 120))], border=((255, 255, 255, 40), 1))
    d = ImageDraw.Draw(cv)
    d.rectangle([16, 28, 22, h - 28], fill=HOOK["orange"] + (255,))
    draw_text(cv, (34, 18), "POINT", font(700, 18, channel), HOOK["gold"] + (255,), 4)
    if title:
        ft = fit_size(title, 700, 30, w - 70, channel, min_size=20)
        draw_text(cv, (34, 48), title, ft, (255, 255, 255, 240), -0.6)
    if sub:
        fs = fit_size(sub, 600, 22, w - 70, channel, min_size=16)
        draw_text(cv, (34, 92), sub, fs, (169, 173, 184, 255), -0.4)
    return cv


def _stat_preset(key: str, spec: dict, channel: str) -> Image.Image | None:
    if key == "idol_3tier":
        return _stat_idol(spec, channel)
    if key == "gauge_3tier":
        return _stat_gauge(spec, channel)
    if key == "hook_3tier":
        return _stat_hook(spec, channel)
    return None


def preset_stat_pos(key: str, spec: dict) -> str:
    """프리셋 기본 배지 자리 — hook 은 영상 좌상단, 나머지는 자막 위 가운데."""
    raw = str(spec.get("stat_pos") or "").strip().lower()
    if raw in TIER_STAT_POS:
        return raw
    return "tl" if key == "hook_3tier" else "bc"


def preset_stat_xy(key: str, block: Image.Image, spec: dict,
                   cap_y: int | None = None) -> tuple[int, int]:
    """프리셋 배지 좌표 — 화자 알약은 자막 바로 위, POINT 카드는 영상 좌상단."""
    raw = str(spec.get("stat_pos") or "").strip().lower()
    if raw in TIER_STAT_POS:
        return tier_stat_xy(block, raw)
    if key == "hook_3tier":
        return tier_stat_xy(block, "tl")
    x = (W - block.width) // 2
    if cap_y is None:
        y = TIER_MEDIA_Y + TIER_MEDIA_H - 400
    else:
        y = max(TIER_MEDIA_Y + 24, cap_y - block.height - 10)
    return x, y


def resolve_preset(raw, text: str = "", channel: str = "") -> tuple[str, str]:
    """theme/preset 값 → (프리셋 키, 이유). 프리셋이 아니면 ("", "")."""
    key = str(raw or "").strip().lower().replace(" ", "")
    if not key:
        return "", ""
    if key in _ALIASES:
        key = _ALIASES[key]
    if key in PRESET_META:
        return key, f"지정값 '{raw}'"
    if key in ("auto3tier", "auto_3tier", "auto3", "3단자동", "자동3단"):
        return pick_preset_auto(text, channel)
    return "", ""


def pick_preset_auto(text: str, channel: str = "") -> tuple[str, str]:
    """제목·대본 키워드로 3단 프리셋 4종 중 하나를 고른다(신호 없으면 hook)."""
    t = str(text or "")
    low = t.lower()
    scores = {k: 0.0 for k in PRESET_ORDER}
    hits: dict[str, list[str]] = {k: [] for k in PRESET_ORDER}
    for k in PRESET_ORDER:
        for kw in PRESET_META[k]["keywords"]:
            if kw and kw.lower() in low:
                scores[k] += 2.0 if len(kw) > 1 else 0.6
                hits[k].append(kw)
    ch = (channel or "").lower()
    if ch == "rescenews":
        scores["idol_3tier"] += 1.0
    if re.search(r"\d[\d,.]*\s*(%|퍼센트|배|억|만|위|년|명|개|차로)", t):
        scores["hook_3tier"] += 0.6
    best = max(PRESET_ORDER, key=lambda k: (scores[k], -PRESET_ORDER.index(k)))
    if scores[best] <= 0:
        return "hook_3tier", "신호가 없어 기본 3단(지식·이슈 훅)"
    return best, "키워드 " + ", ".join(dict.fromkeys(hits[best]))[:60]


# ══ 풀화면 썸네일/커버 (2026-12-03) ══════════════════════════════════════════
#   본 영상은 3단이지만, 썸네일·첫 프레임 커버는 시안 3·4·5번의 **풀화면** 룩을 쓴다.
#     hook_full  📌 3번 지식·이슈 훅 (골드 키커 · 형광 마커 · POINT 카드)
#     news_full  📺 4번 속보·다큐 (레드 태그 · 대형 헤드라인 · 하단 정보 바)
#     cine_full  🎞️ 5번 시네마틱 (레터박스 · 세리프 · 인용)
COVER_META = {
    "hook_full": {"label": "지식·이슈 훅 커버", "emoji": "📌",
                  "keywords": ["하루", "통행", "개통", "통계", "지식", "원리", "분석", "포인트",
                               "데이터", "증가", "만 명", "다리", "이유"]},
    "news_full": {"label": "속보·다큐 커버", "emoji": "📺",
                  "keywords": ["속보", "사건", "사고", "경찰", "발표", "단독", "체포", "재판",
                               "긴급", "논란", "당국", "브리핑"]},
    "cine_full": {"label": "시네마틱 커버", "emoji": "🎞️",
                  "keywords": ["실화", "그날", "그때", "1987", "기록", "잊혀", "다큐",
                               "미스터리", "진실", "아무도", "믿지", "밤"]},
}
COVER_ORDER = ("hook_full", "news_full", "cine_full")


def resolve_cover_kind(raw, text: str = "") -> str:
    """커버 종류 — 지정값 또는 키워드 자동(기본 hook_full)."""
    key = str(raw or "").strip().lower().replace(" ", "")
    alias = {"hook": "hook_full", "h": "hook_full", "3": "hook_full", "knowledge": "hook_full",
             "news": "news_full", "n": "news_full", "4": "news_full", "breaking": "news_full",
             "cine": "cine_full", "c": "cine_full", "5": "cine_full", "cinematic": "cine_full"}
    key = alias.get(key, key)
    if key in COVER_META:
        return key
    low = str(text or "").lower()
    best, score = "hook_full", 0
    for k in COVER_ORDER:
        s = sum(2 if len(kw) > 1 else 1 for kw in COVER_META[k]["keywords"] if kw.lower() in low)
        if s > score:
            best, score = k, s
    return best


def _cover_bg(bg_path: str | Path | None) -> Image.Image:
    """커버 배경 — 영상 프레임을 1080x1920 로 채우고 위아래 베일을 깐다(없으면 검정)."""
    if bg_path and Path(bg_path).exists():
        src = Image.open(bg_path).convert("RGB")
        k = max(W / src.width, H / src.height)
        im = src.resize((max(W, int(src.width * k)), max(H, int(src.height * k))), Image.LANCZOS)
        left, top = (im.width - W) // 2, (im.height - H) // 2
        cv = im.crop((left, top, left + W, top + H)).convert("RGBA")
    else:
        cv = Image.new("RGBA", (W, H), (8, 9, 12, 255))
    cv.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, 55)))
    top = linear_gradient((W, int(H * 0.60)), [(0.0, (0, 0, 0, 225)), (0.55, (0, 0, 0, 120)),
                                               (1.0, (0, 0, 0, 0))], 180)
    cv.alpha_composite(top, (0, 0))
    bh = int(H * 0.55)
    bot = linear_gradient((W, bh), [(0.0, (0, 0, 0, 0)), (1.0, (0, 0, 0, 235))], 180)
    cv.alpha_composite(bot, (0, H - bh))
    return cv


def _cover_footer(img, handle: str, right: str, channel: str) -> None:
    d = ImageDraw.Draw(img)
    d.line([(48, 1800), (W - 48, 1800)], fill=(255, 255, 255, 28), width=2)
    if handle:
        draw_text(img, (48, 1832), handle, font(600, 24, channel), (154, 154, 164, 235), 1.2)
    if right:
        fr = font(600, 24, channel)
        draw_text(img, (W - 48 - text_width(right, fr, 1.2), 1832), right, fr,
                  (154, 154, 164, 235), 1.2)


def _cover_caption_box(img, text: str, channel: str, top: int = 1372, max_w: int = 960) -> None:
    text = strip_marks(text).replace("\n", " ").strip()
    if not text:
        return
    f = font(800, 52, channel)
    lines = _wrap_lines(text, f, max_w - 70, 2)
    asc, desc = f.getmetrics()
    lh = int((asc + desc) * 1.06)
    bh = lh * max(1, len(lines)) + 44
    bw = max(text_width(ln, f, -1.2) for ln in lines) + 84
    rounded_fill(img, ((W - bw) / 2, top, (W + bw) / 2, top + bh), 12, (6, 8, 12, 220),
                 [(0, 8, 20, (0, 0, 0, 130))], border=((255, 255, 255, 36), 1))
    y = top + 22
    for ln in lines:
        tw = text_width(ln, f, -1.2)
        draw_text(img, ((W - tw) / 2, y), ln, f, (255, 255, 255, 250), -1.2)
        y += lh


def render_full_cover(kind: str, spec: dict, bg_path: str | Path | None,
                      out_png: str | Path, channel: str = "kr") -> Path:
    """풀화면 쇼츠 썸네일/커버 PNG(1080x1920) — 시안 3·4·5번 룩."""
    kind = kind if kind in COVER_META else resolve_cover_kind(kind, str(spec.get("title2") or ""))
    cv = _cover_bg(bg_path)
    d = ImageDraw.Draw(cv)
    t1 = strip_marks(spec.get("title1", ""))
    t2 = strip_marks(spec.get("title2", ""))
    hl = str(spec.get("hl") or "")
    cap = str(spec.get("caption") or "")
    label = str(spec.get("channel_label") or CHANNEL_WORDMARK.get(channel, ""))[:12]
    handle = str(spec.get("handle") or CHANNEL_HANDLE.get(channel, ""))
    tlabel = str(spec.get("time_label") or "")

    if kind == "news_full":
        d.rectangle([0, 0, W, 8], fill=(227, 6, 19, 255))
        tag = str(spec.get("tag") or spec.get("category") or "속보")[:8]
        ft = font(800, 34, channel)
        tw = text_width(tag, ft, 3)
        rounded_fill(cv, (48, 96, 48 + tw + 84, 96 + 62), 6, (224, 30, 20, 255), [])
        d.ellipse([70, 118, 82, 130], fill=(255, 255, 255, 245))
        draw_text(cv, (94, 110), tag, ft, (255, 255, 255, 255), 3)
        fh = fit_size(t1, 900, 76, 960, channel, min_size=40)
        yy = 190
        if t1:
            draw_text(cv, (48, yy), t1, fh, (255, 255, 255, 250), -2)
            yy += int(fh.size * 1.12) + 6
        fh2 = fit_size(t2, 900, 80, 960, channel, min_size=40)
        if t2:
            draw_text(cv, (48, yy), t2, fh2, (255, 255, 255, 250), -2)
        if cap:
            _cover_caption_box(cv, cap, channel, top=1600)
        _cover_footer(cv, handle, "현장 영상", channel)
        d.rectangle([0, 1892, W, H], fill=(22, 22, 26, 255))
        d.rectangle([0, 1892, int(W * 0.3), H], fill=(224, 30, 20, 255))
    elif kind == "cine_full":
        d.rectangle([0, 0, W, 104], fill=(4, 5, 10, 255))
        d.rectangle([0, H - 104, W, H], fill=(4, 5, 10, 255))
        fk = font(700, 23, channel)
        kw = _ctext(cv, 420, "A  T R U E  S T O R Y", fk, CINES["gold"] + (240,), 5.5)
        d.line([((W / 2 - kw / 2 - 150), 462), ((W / 2 - kw / 2 - 100), 462)],
               fill=CINES["gold"] + (130,), width=2)
        d.line([((W / 2 + kw / 2 + 100), 462), ((W / 2 + kw / 2 + 150), 462)],
               fill=CINES["gold"] + (130,), width=2)
        yy = 560
        for t in (t1, t2):
            if not t:
                continue
            ft = _fit_serif(t, 84, 940, channel, 40)
            tw2 = text_width(t, ft, 10)
            draw_text(cv, ((W - tw2) / 2, yy), t, ft, CINES["paper"] + (255,), 10)
            yy += int(ft.getmetrics()[0] * 0.96) + 8
        d.line([((W / 2 - 45), 900), ((W / 2 + 45), 900)], fill=CINES["gold"] + (210,), width=2)
        year = str(spec.get("year") or "")
        if not year:
            m = re.search(r"(19\d{2}|20\d{2})", t1 + " " + t2)
            year = "  ".join(m.group(1)) + "  ·  잊 혀 진 기 록" if m else ""
        if year:
            _ctext(cv, 940, year, font(600, 29, channel), (220, 211, 193, 240), 4)
        if cap:
            _ctext(cv, 1230, f"\u201c{cap}\u201d", font(600, 40, channel), (228, 224, 214, 236), 1.5,
                   shadows=[(0, 3, 10, (0, 0, 0, 160))])
        d.line([(48, 1700), (W - 48, 1700)], fill=(255, 255, 255, 28), width=2)
        if label:
            draw_text(cv, (48, 1730), label, font(700, 30, channel), (255, 255, 255, 232), 5)
        ep = str(spec.get("episode") or "")
        if ep:
            fe = font(700, 28, channel)
            draw_text(cv, (W - 48 - text_width(ep, fe, 3), 1732), ep, fe, CINES["gold"] + (230,), 3)
        _ctext(cv, 1790, "실화를 바탕으로 재구성한 이야기입니다", font(600, 22, channel),
               CINES["dim"] + (220,), 0.6)
    else:  # hook_full
        d.rectangle([0, 0, W, 6], fill=HOOK["orange"] + (255,))
        if label:
            d.rectangle([48, 84, 62, 106], fill=HOOK["orange"] + (255,))
            draw_text(cv, (76, 82), label, font(700, 26, channel), (255, 255, 255, 235), 1.4)
        fk = font(700, 24, channel)
        kicker = str(spec.get("kicker") or "해 외 이 슈")
        kw = _ctext(cv, 292, kicker, fk, HOOK["gold"] + (245,), 8)
        d.line([((W / 2 - kw / 2 - 104), 306), ((W / 2 - kw / 2 - 26), 306)],
               fill=HOOK["gold"] + (140,), width=2)
        d.line([((W / 2 + kw / 2 + 26), 306), ((W / 2 + kw / 2 + 104), 306)],
               fill=HOOK["gold"] + (140,), width=2)
        yy = 400
        for t in (t1, t2):
            if not t:
                continue
            ft = fit_size(t, 900, 86, 980, channel, min_size=40)
            _marker_line(cv, yy, t, ft, hl, (255, 255, 255, 252), (20, 20, 20, 255))
            yy += int(ft.size * 1.14) + 8
        pt = str(spec.get("point_title") or (t2 and t2[:16]) or "")
        ps = str(spec.get("point_sub") or "")
        if pt:
            card = Image.new("RGBA", (470, 160), (0, 0, 0, 0))
            rounded_fill(card, (2, 6, 468, 158), 10, (12, 14, 20, 226),
                         [(0, 8, 18, (0, 0, 0, 120))], border=((255, 255, 255, 40), 1))
            dc = ImageDraw.Draw(card)
            dc.rectangle([18, 30, 24, 132], fill=HOOK["orange"] + (255,))
            draw_text(card, (38, 20), "POINT", font(700, 19, channel), HOOK["gold"] + (255,), 4)
            draw_text(card, (38, 52), pt[:16], fit_size(pt[:16], 700, 33, 380, channel, 22),
                      (255, 255, 255, 240), -0.6)
            if ps:
                draw_text(card, (38, 100), ps[:24], fit_size(ps[:24], 600, 24, 380, channel, 16),
                          (169, 173, 184, 255), -0.4)
            cv.alpha_composite(card, (48, 1010))
        if cap:
            _cover_caption_box(cv, cap, channel, top=1330)
        _cover_footer(cv, handle, tlabel, channel)
        d.rectangle([0, 1892, W, H], fill=(23, 23, 27, 255))
        d.rectangle([0, 1892, int(W * _preset_pct(spec, 0.4)), H], fill=HOOK["gold"] + (255,))

    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv.convert("RGB").save(out, quality=95)
    return out


# ══ 테마별 정적 오버레이 ═══════════════════════════════════════════════════
def _news_title(img: Image.Image, spec: dict, channel: str) -> None:
    """제목부(뉴스) — 카테고리 탭 + 종이 스트랩 + 채널 블록."""
    tag = str(spec.get("tag") or spec.get("category") or "현장")[:8]
    ch_label = str(spec.get("channel_label") or "")[:12]
    # 카테고리 탭
    ft = font(800, 26, channel)
    tw = text_width(tag, ft, 2.6)
    rounded_fill(img, (40, 136, 40 + tw + 52, 184), 0, NEWS["red"], [])
    draw_text(img, (40 + 26, 136 + 9), tag, ft, (255, 255, 255), tracking=2.6)
    # 스트랩
    rounded_fill(img, (40, 184, 1040, 416), 0, NEWS["paper"], [(8, 8, 0, (18, 20, 23, 77))])
    rounded_fill(img, (40, 184, 54, 416), 0, NEWS["red"], [])
    if ch_label:
        rounded_fill(img, (840, 184, 1040, 416), 0, NEWS["navy"], [])
        rounded_fill(img, (840, 184, 1040, 190), 0, NEWS["red"], [])
        fc = fit_size(ch_label, 800, 23, 176, channel)
        draw_text(img, (840 + (200 - text_width(ch_label, fc)) / 2, 184 + (232 - fc.size * 1.2) / 2 + 6),
                  ch_label, fc, NEWS["paper"], tracking=0.23)
    # 제목 2줄 (스트랩 안)
    y = 218
    for key, col in (("title1", NEWS["ink"]), ("title2", NEWS["navy"])):
        t = strip_marks(spec.get(key, ""))
        if not t:
            continue
        f = fit_size(t, 900, 62, 734, channel)
        draw_text(img, (92, y), t, f, col, tracking=-1.86)
        y += int(f.size * 1.12) + 8


def _news_stat(img: Image.Image, spec: dict, channel: str) -> None:
    """배지부(뉴스) — 종이 상자 + 레드 바 + 큰 숫자·단위."""
    num, unit = parse_stat(spec)
    if num:
        fn = font(900, 152, channel)
        fu = font(900, 76, channel)
        nw = text_width(num, fn, -6.0)
        uw = text_width(unit, fu, -1.5) + (8 if unit else 0)
        bw = 44 + nw + uw + 40
        bw = max(bw, 288)
        box = (64, 1140, 64 + bw, 1140 + 26 + 152 + 16 + 9 + 30)
        rounded_fill(img, box, 0, NEWS["paper"], [(6, 6, 0, (18, 20, 23, 56))])
        rounded_fill(img, (64, 1140, 76, box[3]), 0, NEWS["red"], [])
        base = 1140 + 26
        draw_text(img, (108, base), num, fn, NEWS["ink"], tracking=-6.0)
        if unit:
            draw_text(img, (108 + nw + 8, base + 152 - 84), unit, fu, NEWS["red"], tracking=-1.5)
        rounded_fill(img, (108, base + 152 + 16, 108 + 200, base + 152 + 25), 4.5, NEWS["red"], [])


def _glass_card(img: Image.Image, box, radius: int, accent: tuple, channel: str) -> None:
    x0, y0, x1, y1 = box
    w, h = int(x1 - x0), int(y1 - y0)
    grad = linear_gradient((w + 2, h + 2), [(0.0, (255, 255, 255, 240)), (1.0, (255, 255, 255, 204))], 135)
    # 바깥 글로우(민트 라디얼)는 카드 뒤에 살짝
    rounded_fill(img, box, radius, grad,
                 [(0, 20, 56, (9, 30, 40, 71)), (0, 2, 8, (9, 30, 40, 36))],
                 border=((255, 255, 255, 235), 1))
    mask = _alpha_mask((w, h), lambda d: d.rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=255))
    sheen_h = int(h * 0.46)
    sheen = linear_gradient((w, sheen_h), [(0.0, (255, 255, 255, 168)), (1.0, (255, 255, 255, 0))], 180)
    sheen.putalpha(Image.composite(sheen.getchannel("A"), Image.new("L", sheen.size, 0),
                                   mask.crop((0, 0, w, sheen_h))))
    img.alpha_composite(sheen, (int(x0), int(y0)))
    # 좌측 액센트 바 + 글로우
    bx0, bx1 = int(x0), int(x0) + 6
    by0, by1 = int(y0 + h * 0.18), int(y0 + h * 0.82)
    rounded_fill(img, (bx0, by0, bx1, by1), 99, accent, [(0, 0, 18, (*accent, 255))])


def _glass_title(img: Image.Image, spec: dict, channel: str) -> None:
    """제목부(글래스) — 흰 유리 카드 위 제목 2줄."""
    t1 = strip_marks(spec.get("title1", ""))
    t2 = str(spec.get("title2", "") or "")
    hl = spec.get("hl") or ""
    # 상단 타이틀 카드
    f1 = fit_size(t1, 800, 66, 880, channel) if t1 else font(800, 66, channel)
    f2 = fit_size(strip_marks(t2), 800, 66, 880, channel) if t2 else font(800, 66, channel)
    tw = max(text_width(t1, f1, -2.31), text_width(strip_marks(t2), f2, -2.31))
    w = max(560, min(960, int(tw) + 60 + 54))
    h = 36 + int(f1.size * 1.16) + 6 + int(f2.size * 1.16) + 42
    _glass_card(img, (60, 104, 60 + w, 104 + h), 32, GLASS["mint"], channel)
    y = 140
    if t1:
        draw_text(img, (120, y), t1, f1, GLASS["ink"], tracking=-2.31)
        y += int(f1.size * 1.16) + 6
    if t2:
        before, mid, after = (strip_marks(t2), "", "")
        if hl and hl in strip_marks(t2):
            s = strip_marks(t2)
            i = s.index(hl)
            before, mid, after = s[:i], hl, s[i + len(hl):]
        cx = 120.0
        if before:
            cx += draw_text(img, (cx, y), before, f2, GLASS["t2"], tracking=-2.31)
        if mid:
            fb = font(800, f2.size, channel)
            draw_text(img, (cx, y), mid, fb, GLASS["b"], tracking=-2.31)
            cx += text_width(mid, fb, -2.31)
        if after:
            draw_text(img, (cx, y), after, f2, GLASS["t2"], tracking=-2.31)


def _glass_stat(img: Image.Image, spec: dict, channel: str) -> None:
    """배지부(글래스) — 흰 KPI 카드(라벨 + 숫자 + 그라데이션 헤어라인)."""
    num, unit = parse_stat(spec)
    if num:
        label = str(spec.get("stat_label") or "")[:14]
        fn = font(900, 128, channel)
        fu = font(800, 54, channel)
        nw = text_width(num, fn, -5.76)
        uw = (text_width(unit, fu) + 10) if unit else 0
        bw = 44 + max(nw + uw, 200) + 40
        bh = 26 + (25 if label else 0) + 12 + 128 + 18 + 3 + 32
        _glass_card(img, (60, 1128, 60 + bw, 1128 + bh), 28, GLASS["sky"], channel)
        y = 1128 + 26
        if label:
            rounded_fill(img, (104, y + 8, 115, y + 19), 3, GLASS["mint"], [(0, 0, 12, (*GLASS["mint"], 255))])
            fl = font(700, 25, channel)
            draw_text(img, (127, y), label, fl, GLASS["label"], tracking=0.5)
            y += 25 + 12
        draw_text(img, (104, y), num, fn, GLASS["ink"], tracking=-5.76)
        if unit:
            draw_text(img, (104 + nw + 10, y + 128 - 60), unit, fu, GLASS["sky"],
                      shadows=[(0, 0, 22, (*GLASS["sky"], 140))])
        hy = y + 128 + 18
        hair = linear_gradient((186, 3), [(0.0, (*GLASS["mint"], 255)), (0.55, (*GLASS["sky"], 255)),
                                          (1.0, (*GLASS["blue"], 0))], 90)
        rounded_fill(img, (104, hy, 104 + 186, hy + 3), 2, hair, [])


def _pill_overlay(img: Image.Image, theme: str, spec: dict, channel: str) -> None:
    """중앙 알약 배지 — coral·mint 공통(회전 -3도, 오프셋 고스트)."""
    num, unit = parse_stat(spec)
    if not num:
        return
    pal = MINT if theme == "mint" else CORAL
    fn = font(900, 96, channel)
    fu = font(800, 50, channel)
    pad_l, pad_r, pad_t, pad_b = 42, 46, 16, 24
    nw = text_width(num, fn, -4.8)
    uw = (text_width(unit, fu) + 10) if unit else 0
    pw = int(pad_l + nw + uw + pad_r)
    ph = int(pad_t + 96 + pad_b)
    # 회전 여유 캔버스
    pad = 40
    card = Image.new("RGBA", (pw + pad * 2, ph + pad * 2 + 40), (0, 0, 0, 0))
    if theme == "mint":
        fill = linear_gradient((pw, ph), [(0.0, (15, 191, 154, 255)), (1.0, (14, 165, 233, 255))], 115)
        ghost = (228, 255, 246, 140)
        shadows = [(10, 10, 0, ghost), (0, 18, 42, (2, 40, 48, 115))]
    else:
        fill = CORAL["coral"]
        shadows = [(10, 10, 0, (242, 232, 210, 140)), (0, 18, 40, (110, 26, 0, 115))]
    rounded_fill(card, (pad, pad, pad + pw, pad + ph), 999, fill, shadows)
    draw_text(card, (pad + pad_l, pad + pad_t + 2), num, fn, (255, 255, 255), tracking=-4.8,
              shadows=[(0, 2, 6, (0, 40, 48, 89))])
    if unit:
        draw_text(card, (pad + pad_l + nw + 10, pad + pad_t + 96 - 54), unit, fu, (255, 255, 255),
                  shadows=[(0, 2, 6, (0, 40, 48, 89))])
    card = card.rotate(-3.0, resample=Image.BICUBIC, expand=False)   # CSS rotate(-3deg)
    x = int(60 - pad)
    y = int(1148 - pad)
    img.alpha_composite(card, (x, y))


def render_main_overlay(theme, spec: dict, channel: str = "kr") -> tuple[Image.Image, int]:
    """정적 오버레이(제목부·배지부·베일) — RGBA 1080x1920, y0=0.

    theme 은 세트 이름("mint") 또는 부위별 조합(Parts / dict / 3-튜플) 이다.
      · 제목부: news 종이 스트랩 · glass 유리 카드 · mint/coral 마크+제목
      · 배지부: news 통계 블록 · glass KPI 카드 · mint/coral 회전 알약
      · 베일(가독성 그라디언트)은 제목부/자막부가 mint 일 때 그 쪽만 깐다.
    """
    parts = normalize_parts(theme)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if parts.title == "mint":
        _veil(img, parts.title, "top")
    if parts.caption == "mint":
        _veil(img, parts.caption, "bottom")
    # ── 제목부 ──
    t = parts.title
    if t == "news":
        _news_title(img, spec, channel)
    elif t == "glass":
        _glass_title(img, spec, channel)
    elif t in ("coral", "mint"):
        _mark(img, t, str(spec.get("tag") or "현장")[:8], channel)
        _title_block(img, t, spec, 156, 96, channel)
    # ── 배지부 ──
    s = parts.stat
    if s == "news":
        _news_stat(img, spec, channel)
    elif s == "glass":
        _glass_stat(img, spec, channel)
    elif s in ("coral", "mint"):
        _pill_overlay(img, s, spec, channel)
    return img, 0


def render_caption(theme, text: str, hl: str = "", channel: str = "kr") -> tuple[Image.Image, int]:
    """컷별 자막 밴드. text 안에 강조어가 있으면 형광펜/색으로 강조한다.

    theme 은 세트 이름 또는 부위별 조합 — 조합일 때는 자막(caption) 부위만 쓴다.
    """
    parts = normalize_parts(theme)
    cap = parts.caption
    if cap in NO_DRAW:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), 0
    if not hl:
        hl = pickup_highlight("", text)
    return _caption_band(cap, text, hl, channel)


def render_preview(theme: str, spec: dict, bg_path: str | Path, out_png: str | Path,
                   channel: str = "kr") -> Path:
    """배경 프레임 위에 오버레이+자막을 합성한 미리보기 PNG(검수용)."""
    bg = Image.open(bg_path).convert("RGBA").resize((W, H), Image.LANCZOS)
    ov, _ = render_main_overlay(theme, spec, channel)
    bg.alpha_composite(ov)
    cap, cy = render_caption(theme, spec.get("caption") or "", spec.get("cap_hl") or "", channel)
    if cap.width > 1:
        bg.alpha_composite(cap, (0, cy))
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    bg.convert("RGB").save(out, quality=95)
    return out


if __name__ == "__main__":   # 빠른 검수: python3 shorts_theme.py out_dir
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    demo = {
        "title1": "해변에 떠밀려온 상어", "title2": "남자가 꺼낸 건 펜치였다", "hl": "펜치",
        "tag": "현장", "channel_label": "별별해외이슈", "stat_label": "경과 일수",
        "caption": "435일 만에 밀어냈다, 줄만 잘라라", "cap_hl": "줄만 잘라라",
    }
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "theme_out")
    bgp = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    combos: list[tuple[str, object]] = [(t, t) for t in THEME_ORDER] + [
        ("mix", "mix"),
        ("mix_news_mint_glass", Parts("news", "mint", "glass")),
        ("mix_mint_news_coral", Parts("mint", "news", "coral")),
    ]
    for name, theme in combos:
        if bgp and bgp.exists():
            p = render_preview(theme, demo, bgp, out_dir / f"preview_{name}.png")
        else:
            ov, _ = render_main_overlay(theme, demo)
            cap, cy = render_caption(theme, demo["caption"], demo["cap_hl"])
            ov.alpha_composite(cap, (0, cy))
            p = out_dir / f"preview_{name}.png"
            p.parent.mkdir(parents=True, exist_ok=True)
            ov.save(p)
        print(name, "·", normalize_parts(theme), p)
