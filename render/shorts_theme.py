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


def render_sub_band(part, channel: str = "kr") -> Image.Image:
    """3단 모드 하단 배경(1080x400, 불투명) — 위쪽에 테마 액센트 라인만 얹는다."""
    img = _band_bg((W, TIER_SUB_H), [(0.0, (18, 18, 18)), (1.0, (8, 8, 8))], 180)
    key = str(part or "").strip().lower()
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
    if key in NO_DRAW:
        return None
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
    if key in NO_DRAW or not str(text or "").strip():
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), 0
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
    band = render_sub_band(parts.caption, channel)
    frame.alpha_composite(band, (0, TIER_SUB_TOP))
    stat = render_stat_block(parts.stat, spec, channel)
    if stat is not None:
        frame.alpha_composite(stat, tier_stat_xy(stat, stat_pos))
    frame.alpha_composite(render_top_band(parts.title, spec, channel), (0, 0))
    cap, cy = render_tier_caption(parts.caption, spec.get("caption") or "", spec.get("cap_hl") or "", channel)
    if cap.width > 1:
        frame.alpha_composite(cap, (0, cy))
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    frame.convert("RGB").save(out, quality=95)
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
