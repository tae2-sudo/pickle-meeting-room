#!/usr/bin/env python3
"""숏츠 렌더 엔진 v3 — 화려한 모션·그래픽(fancy FX) 레이어.

render_shorts.py 가 기본(fx=fancy)으로 쓰는 장식 레이어 모음.
 - make_top_band      : 다층 그라데이션 · 글로우 · 글래스 카드 · 그리드/파티클 (채널 배지·SHORTS 마크 없음)
 - make_bottom_band   : 하단 검은 띠 그라데이션 · 상단 소프트 심(seam)
 - render_subtitle_overlay : 자막 팝인/슬라이드 모션 + 핵심어 하이라이트 (진행률 바 없음)
                        (하단 띠 크기 1080x360/400 의 RGBA 영상으로 미리 렌더 — qtrle)

규격은 절대 바꾸지 않는다(render_shorts.py 와 동일):
 - 상단 0~320 / 중앙 영상 320~1560 / 하단 검은 띠 1560~1920
 - 자막 중심 y=1730 · 1줄 68px · 2줄 54px · 폭 920px · 반투명 검정 박스
"""
from __future__ import annotations

import math
import random
import re
import struct
import subprocess
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
GOLD = (244, 206, 9)
WHITE = (255, 255, 255)
NEON = (255, 241, 92)
CYAN = (104, 231, 255)
PINK = (255, 104, 165)
INK = (8, 8, 12)

CHANNEL_LABEL = {
    "kr": "별별해외이슈",
    "jp": "ショッと見て",
    "sk": "숏까뜨",
    "shortkkatte": "숏까뜨",
    "rescenews": "리쎈뉴스",
}

# 강조 키워드 — 숫자/기록/number 는 네온옐로, 사건/충격은 핑크, 최초/1위는 시안
HOT_WORDS = ("충격", "논란", "최악", "실화", "폭로", "경악", "위험", "사고", "실패", "몰락", "역대급", "분노", "황당")
COOL_WORDS = ("최초", "1위", "우승", "올킬", "완판", "신기록", "돌파", "대박", "압도", "사상", "기적", "급등", "성공", "압수")
NUM_UNITS = ("%", "퍼센트", "억", "만", "조", "배", "위", "명", "개", "곳", "년", "개월", "초", "분", "시간", "원", "달러", "엔", "유로", "kg", "km", "cm", "평", "관왕", "등")
_NUM_RE = re.compile(r"^\d[\d,.]*\s*(?:%|퍼센트|억|만|조|배|위|명|개|곳|년|개월|초|분|시간|원|달러|엔|유로|kg|km|cm|평|관왕|번째|주년|등)?\s*(?:에|이|가|을|를|은|는|의|도|와|과|로|으로)?$")


# ── 공통 텍스트 헬퍼 (render_shorts.py 와 같은 규칙) ─────────────────
def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _space_px(px: int) -> int:
    return max(6, int(px * 0.26))


def text_width(text: str, f: ImageFont.FreeTypeFont, px: int) -> float:
    words = [w for w in (text or "").split() if w]
    if not words:
        return 0.0
    return sum(f.getlength(w) for w in words) + _space_px(px) * (len(words) - 1)


def wrap_two(text: str, f: ImageFont.FreeTypeFont, max_w: int, px: int) -> list[str]:
    text = (text or "").strip()
    if not text:
        return [""]
    if text_width(text, f, px) <= max_w:
        return [text]
    words = text.split()
    if len(words) < 2:
        return [text]
    best = None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        w = max(text_width(a, f, px), text_width(b, f, px))
        if best is None or w < best[0]:
            best = (w, a, b)
    return [best[1], best[2]]


def _clean(text: str) -> str:
    return (text or "").replace("**", "").strip()


# ── 강조어 판정 ──────────────────────────────────────────────────
def word_color(raw: str) -> tuple[tuple[int, int, int], bool]:
    """낱말 하나의 (색, 강조 여부). **마크업** 은 네온 강조."""
    star = "**" in (raw or "")
    w = _clean(raw).strip(",.!?~…·\"'()[]{}")
    if not w:
        return GOLD, False
    if star:
        return NEON, True
    if _NUM_RE.match(w):
        return NEON, True
    if any(k in w for k in COOL_WORDS):
        return CYAN, True
    if any(k in w for k in HOT_WORDS):
        return PINK, True
    return GOLD, False


def _gradient_v(size: tuple[int, int], top, bottom, alpha_top=255, alpha_bottom=255) -> Image.Image:
    """세로 그라데이션 RGBA."""
    w, h = size
    im = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        p = y / max(1, h - 1)
        r = int(top[0] + (bottom[0] - top[0]) * p)
        g = int(top[1] + (bottom[1] - top[1]) * p)
        b = int(top[2] + (bottom[2] - top[2]) * p)
        a = int(alpha_top + (alpha_bottom - alpha_top) * p)
        d.line([(0, y), (w, y)], fill=(r, g, b, a))
    return im


def _radial(size: int, color: tuple[int, int, int], alpha: int) -> Image.Image:
    """부드러운 원형 발광(radial glow) 레이어."""
    base = Image.radial_gradient("L").resize((size, size), Image.BICUBIC)
    a = base.point(lambda v: int(v * alpha / 255))
    layer = Image.new("RGBA", (size, size), color + (0,))
    layer.putalpha(a)
    return layer


def _draw_word_row(d: ImageDraw.ImageDraw, cx: float, cy: float, words: list[str],
                   f: ImageFont.FreeTypeFont, px: int, fill, glow=None,
                   stroke_width: int = 0, stroke_fill=None, per_word_color=False,
                   shadow=None, base_color=None) -> None:
    """낱말 단위 렌더 — 폰트에 공백 글리프가 없어도 네모(tofu)가 안 생긴다."""
    words = [w for w in words if w]
    if not words:
        return
    gap = _space_px(px)
    widths = [f.getlength(w) for w in words]
    total = sum(widths) + gap * (len(words) - 1)
    x = cx - total / 2
    for w, ww in zip(words, widths):
        wcx = x + ww / 2
        if per_word_color:
            color, emph = word_color(w)
            if not emph and base_color is not None:
                color = base_color
        else:
            color, emph = fill, False
        if shadow:
            sx, sy, scol = shadow
            d.text((wcx + sx, cy + sy), _clean(w), font=f, fill=scol, anchor="mm",
                   stroke_width=max(2, stroke_width), stroke_fill=scol)
        col = color if len(color) == 4 else tuple(color) + (255,)
        d.text((wcx, cy), _clean(w), font=f, fill=col, anchor="mm",
               stroke_width=stroke_width, stroke_fill=stroke_fill)
        x += ww + gap


def draw_text_layer(text: str, font_path: str, px: int, lines: list[str], box_w: int,
                    per_word_color: bool = True, color=GOLD, glow_alpha: int = 78,
                    stroke_width: int = 0, stroke_fill=None,
                    base_color=None) -> Image.Image:
    """자막 텍스트 한 덩이를 RGBA 레이어로 그린다 — 다층 그림자 + 강조어 글로우."""
    gap = 8
    heights = [int(px * 1.24)] * len(lines)
    block_h = sum(heights) + gap * (len(lines) - 1)
    pad = 28
    layer = Image.new("RGBA", (box_w + pad * 2, block_h + pad * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    # 1) 강조어 글로우 (블러 레이어를 먼저 깔고 위에 선명한 글자를 얹는다)
    glow = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    yy = pad
    for line, h in zip(lines, heights):
        words = [w for w in line.split() if w]
        if words:
            wpx = _space_px(px)
            widths = [ImageFont.truetype(font_path, px).getlength(_clean(w)) for w in words]
            total = sum(widths) + wpx * (len(words) - 1)
            f = ImageFont.truetype(font_path, px)
            x = layer.width / 2 - total / 2
            for w, ww in zip(words, widths):
                c, emph = word_color(w) if per_word_color else (color, False)
                if emph:
                    gd.text((x + ww / 2, yy + h / 2), _clean(w), font=f, fill=c + (255,), anchor="mm",
                            stroke_width=2, stroke_fill=c + (255,))
                x += ww + wpx
        yy += h + gap
    glow = glow.filter(ImageFilter.GaussianBlur(max(4, px // 8)))
    if glow_alpha < 255:
        glow.putalpha(glow.getchannel("A").point(lambda v: int(v * glow_alpha / 255)))
    layer.alpha_composite(glow)

    # 2) 그림자 — 아래로 살짝 번진 검정
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    yy = pad + 4
    for line, h in zip(lines, heights):
        _draw_word_row(sd, layer.width / 2, yy + h / 2, line.split(), ImageFont.truetype(font_path, px),
                       px, (0, 0, 0, 210), stroke_width=max(2, stroke_width), stroke_fill=(0, 0, 0, 210))
        yy += h + gap
    sh = sh.filter(ImageFilter.GaussianBlur(3))
    layer.alpha_composite(sh)

    # 3) 선명한 글자 (낱말별 색·검은 테두리)
    yy = pad
    f = ImageFont.truetype(font_path, px)
    for line, h in zip(lines, heights):
        _draw_word_row(d, layer.width / 2, yy + h / 2, line.split(), f, px, color,
                       per_word_color=per_word_color, base_color=base_color,
                       stroke_width=stroke_width, stroke_fill=stroke_fill)
        yy += h + gap
    return layer


# ── 상단 타이틀 띠 (0~320) ─────────────────────────────────────────
def make_top_band(line1: str, line2: str, channel: str, font_path: str, out_png: Path) -> None:
    line1, line2 = (line1 or "").strip(), (line2 or "").strip()
    im = Image.new("RGBA", (W, 320), (10, 10, 14, 255))

    # 1) 베이스: 위는 짙은 남보라, 아래는 검정에 가까운 세로 그라데이션
    im.alpha_composite(_gradient_v((W, 320), (20, 18, 30), (7, 7, 10)))

    # 2) 은은한 발광 — 골드(중앙) + 시안(오른쪽 아래)
    im.alpha_composite(_radial(680, (244, 206, 9), 26), (200, -120))
    im.alpha_composite(_radial(520, (64, 196, 255), 18), (760, 140))

    # 3) 미세 그리드 + 파티클 텍스처
    grid = Image.new("RGBA", (W, 320), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    for x in range(0, W, 54):
        gd.line([(x, 0), (x, 320)], fill=(255, 255, 255, 8))
    for y in range(0, 320, 62):
        gd.line([(0, y), (W, y)], fill=(255, 255, 255, 6))
    for x in range(0, W, 216):
        gd.line([(x, 0), (x, 320)], fill=(255, 255, 255, 13))
    im.alpha_composite(grid)

    # 4) 대각선 광(빛줄기)
    streak = Image.new("RGBA", (W, 320), (0, 0, 0, 0))
    sd = ImageDraw.Draw(streak)
    sd.polygon([(0, 250), (1080, 108), (1080, 150), (0, 292)], fill=(255, 255, 255, 9))
    sd.polygon([(0, 232), (1080, 90), (1080, 96), (0, 238)], fill=(244, 206, 9, 22))
    im.alpha_composite(streak.filter(ImageFilter.GaussianBlur(2)))

    # 5) 파티클
    rng = random.Random(11)
    dots = Image.new("RGBA", (W, 320), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dots)
    palette = [(255, 255, 255), (244, 206, 9), (104, 231, 255), (255, 104, 165)]
    for _ in range(54):
        x, y = rng.uniform(0, W), rng.uniform(6, 314)
        r = rng.choice([0.8, 1.0, 1.4, 1.8, 2.4])
        c = rng.choice(palette)
        a = rng.randint(24, 96)
        dd.ellipse([x - r, y - r, x + r, y + r], fill=c + (a,))
    im.alpha_composite(dots)
    im.alpha_composite(dots.filter(ImageFilter.GaussianBlur(2.2)))

    # 6) 글래스 카드 — 그림자 + 반투명 유리 + 1px 테두리 + 상단 하이라이트
    box = (40, 40, W - 40, 288)
    radius = 30
    shadow = Image.new("RGBA", (W, 320), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        [box[0], box[1] + 9, box[2], box[3] + 9], radius=radius, fill=(0, 0, 0, 135))
    im.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(16)))

    mask = Image.new("L", (W, 320), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius, fill=255)
    glass = _gradient_v((W, 320), (255, 255, 255), (176, 186, 226), 30, 7)
    im.alpha_composite(Image.composite(glass, Image.new("RGBA", (W, 320), (0, 0, 0, 0)), mask))

    border = Image.new("RGBA", (W, 320), (0, 0, 0, 0))
    bd = ImageDraw.Draw(border)
    bd.rounded_rectangle(box, radius=radius, outline=(255, 255, 255, 58), width=2)
    bd.line([(box[0] + 34, box[1] + 2), (box[2] - 34, box[1] + 2)], fill=(255, 255, 255, 92), width=2)
    im.alpha_composite(border)

    # 7) 타이틀 — 그라데이션 글자 + 글로우 + 스큐(기존 캐릭터 유지)
    #    채널명 배지·SHORTS 마크는 넣지 않는다(여러 채널을 같이 돌려도 티가 나지 않게).
    #    카드 안 전체 높이를 제목에 내주고 가운데 정렬한다.
    area_top, area_bot = box[1] + 20, 282
    area_h = area_bot - area_top
    items = []
    if line1:
        items.append(_title_image(line1, font_path, 900, area_h, "white"))
    if line2:
        items.append(_title_image(line2, font_path, 900, area_h - 8 if items else area_h, "gold"))

    if items:
        gap = 10
        total_h = sum(i.height for i in items) + gap * (len(items) - 1)
        if total_h > area_h:
            scale = area_h / total_h
            items = [i.resize((max(1, int(i.width * scale)), max(1, int(i.height * scale))), Image.LANCZOS)
                     for i in items]
            total_h = sum(i.height for i in items) + gap * (len(items) - 1)
        y = area_top + (area_h - total_h) // 2
        for it in items:
            im.alpha_composite(it, ((W - it.width) // 2, y))
            y += it.height + gap

    # 9) 하단 네온 악센트 라인 (영상과의 경계를 밝게 잇는다)
    line = Image.new("RGBA", (W, 320), (0, 0, 0, 0))
    ld = ImageDraw.Draw(line)
    for x in range(W):
        p = x / (W - 1)
        if p < 0.5:
            a = p * 2
            col = (int(244 - (244 - 255) * a), int(206 + (104 - 206) * a), int(9 + (165 - 9) * a))
        else:
            a = (p - 0.5) * 2
            col = (int(255 - (255 - 104) * a), int(104 + (231 - 104) * a), int(165 + (255 - 165) * a))
        ld.line([(x, 314), (x, 316)], fill=col + (170,))
    im.alpha_composite(line)
    im.alpha_composite(line.filter(ImageFilter.GaussianBlur(6)))
    im.save(out_png)


def _title_image(text: str, font_path: str, max_w: int, max_h: int, style: str) -> Image.Image:
    """한 줄 타이틀을 그라데이션 + 글로우 + 그림자로 그려 스큐한 이미지."""
    size = 92
    tmp = Image.new("L", (8, 8))
    td = ImageDraw.Draw(tmp)
    while size > 34:
        f = _font(font_path, size)
        w = text_width(text, f, size)
        if w <= max_w and size * 1.14 <= max_h:
            break
        size -= 2
    f = _font(font_path, size)
    words = [w for w in text.split() if w]
    gap = _space_px(size)
    widths = [f.getlength(_clean(w)) for w in words]
    total_w = sum(widths) + gap * (len(words) - 1)
    max_asc = max((td.textbbox((0, 0), _clean(w), font=f)[3] for w in words), default=size)
    th = int(max_h * 0.96) if len(words) else size
    th = min(th, max_asc + 26) if max_asc + 26 < th else th
    tw = int(total_w) + 90
    th = max(th, size + 18)

    if style == "gold":
        top, bottom = (255, 232, 118), (243, 158, 18)
        glow_c, glow_a = (250, 186, 12), 96
    else:
        top, bottom = (255, 255, 255), (196, 206, 240)
        glow_c, glow_a = (120, 176, 255), 62

    mask = Image.new("L", (tw, th), 0)
    md = ImageDraw.Draw(mask)
    x = 45.0
    for w2, ww in zip(words, widths):
        md.text((x + ww / 2, th * 0.52), _clean(w2), font=f, fill=255, anchor="mm")
        x += ww + gap

    grad = _gradient_v((tw, th), top, bottom, 255, 255)
    body = Image.composite(grad, Image.new("RGBA", (tw, th), (0, 0, 0, 0)), mask)

    glow = Image.new("RGBA", (tw, th), glow_c + (0,))
    ga = mask.filter(ImageFilter.GaussianBlur(max(4, size // 9)))
    glow.putalpha(ga.point(lambda v: int(v * glow_a / 255)))

    shadow = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    sm = Image.new("L", (tw, th), 0)
    ImageDraw.Draw(sm).bitmap((0, 4), mask) if False else None
    sm.paste(mask, (0, 4))
    shadow.putalpha(sm.point(lambda v: int(v * 150 / 255)))

    canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    canvas.alpha_composite(shadow)
    canvas.alpha_composite(glow)
    canvas.alpha_composite(body)
    # 스큐(약간 기울인 캐릭터) 유지
    skewed = canvas.transform((tw + 40, th), Image.AFFINE, (1, 0.20, -14, 0, 1, 0), resample=Image.BICUBIC)
    return skewed


# ── 하단 검은 띠 (1560~1920) ───────────────────────────────────────
def make_bottom_band(bot_y: int, out_png: Path) -> None:
    h = H - bot_y
    im = _gradient_v((W, h), (11, 11, 15), (4, 4, 6))
    # 맨 위 소프트 섀도 — 영상과 띠가 칼같이 끊기지 않게
    top_shadow = _gradient_v((W, min(64, h // 3)), (0, 0, 0), (0, 0, 0), 150, 0)
    im.alpha_composite(top_shadow, (0, 0))
    # 아주 옅은 사선 텍스처
    tex = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    td = ImageDraw.Draw(tex)
    for x in range(-h, W, 24):
        td.line([(x, h), (x + h, 0)], fill=(255, 255, 255, 4))
    im.alpha_composite(tex)
    im.save(out_png)


# ── 자막 오버레이 영상 (모션 + 하이라이트) ────────────────────────
def _ease_out_cubic(p: float) -> float:
    p = max(0.0, min(1.0, p))
    return 1 - (1 - p) ** 3


def _ease_out_back(p: float) -> float:
    p = max(0.0, min(1.0, p))
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (p - 1) ** 3 + c1 * (p - 1) ** 2


def _safe_layout(text: str, font_path: str, band_top: int, sub_center: int,
                 px1: int, px2: int, max_w: int) -> tuple[list[str], int, int, int, int]:
    """자막 1장 레이아웃 — (줄들, px, 박스폭, 박스높이, 절대 y) — 규격 동일."""
    text = _clean(text)
    f1 = _font(font_path, px1)
    if text_width(text, f1, px1) <= max_w:
        px, f, lines = px1, f1, [text]
    else:
        px = px2
        f = _font(font_path, px)
        lines = wrap_two(text, f, max_w, px)
    while px > 34 and max(text_width(l, f, px) for l in lines) + 84 > W - 24:
        px -= 2
        f = _font(font_path, px)
        if len(lines) > 1:
            lines = wrap_two(text, f, max_w, px)
    gap = 8
    heights = [int(px * 1.24)] * len(lines)
    block_h = sum(heights) + gap * (len(lines) - 1)
    box_h = block_h + 38
    box_w = int(max(text_width(l, f, px) for l in lines)) + 84
    # 하단 검은 띠 안 중앙(sub_center) — 띠 밖으로는 절대 올라가지 않게 클램프
    y = (sub_center - 60 + sub_center + 60 - box_h) // 2
    y = max(band_top + 10, min(y, H - 12 - box_h))
    return lines, px, box_w, box_h, y


def _pill_layer(box_w: int, box_h: int, radius: int = 28) -> Image.Image:
    """반투명 유리 필(pill) — 다층 그림자 + 그라데이션 + 테두리."""
    pad = 28
    w, h = box_w + pad * 2, box_h + pad * 2
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([pad, pad + 7, pad + box_w, pad + box_h + 7],
                                         radius=radius, fill=(0, 0, 0, 165))
    layer.alpha_composite(sh.filter(ImageFilter.GaussianBlur(13)))

    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([pad, pad, pad + box_w, pad + box_h], radius=radius, fill=255)
    fill = _gradient_v((w, h), (18, 18, 26), (6, 6, 10), 196, 176)
    layer.alpha_composite(Image.composite(fill, Image.new("RGBA", (w, h), (0, 0, 0, 0)), mask))

    bd = ImageDraw.Draw(layer)
    bd.rounded_rectangle([pad, pad, pad + box_w, pad + box_h], radius=radius,
                         outline=(255, 255, 255, 62), width=2)
    bd.line([(pad + 26, pad + 2), (pad + box_w - 26, pad + 2)], fill=(255, 255, 255, 84), width=2)
    return layer


def _sub_layer(text: str, font_path: str, style: str, band_top: int, sub_center: int,
               px1: int, px2: int, max_w: int, sk_pos: tuple[int, int, int],
               sk_px: tuple[int, int, int], base_color=None) -> tuple[Image.Image, int, int]:
    """자막 한 장(필 + 텍스트)을 RGBA 레이어로 — (레이어, 중심x, 중심y(띠 기준))."""
    if style == "sk":
        lines = wrap_two(_clean(text), _font(font_path, sk_px[2]), W - 80, sk_px[2])[:2]
        longest = max(len(l) for l in lines)
        px = sk_px[0] if longest <= 11 else (sk_px[1] if longest <= 14 else sk_px[2])
        f = _font(font_path, px)
        ys = [sk_pos[1], sk_pos[2]] if len(lines) > 1 else [sk_pos[0]]
        line_h = int(px * 1.24)
        rel = [y - ys[0] for y in ys]
        height = 60 + rel[-1] + line_h
        txt = Image.new("RGBA", (W, height), (0, 0, 0, 0))
        td = ImageDraw.Draw(txt)
        for line, off in zip(lines, rel):
            _draw_word_row(td, W / 2, 30 + off + px * 0.62, line.split(), f, px, WHITE,
                           per_word_color=True, base_color=base_color or WHITE, stroke_width=5,
                           stroke_fill=(0, 0, 0, 225), shadow=(0, 3, (0, 0, 0, 180)))
        cy = (ys[0] + ys[-1]) / 2 + px * 0.62 - band_top
        return txt, 0, cy

    lines, px, box_w, box_h, y_abs = _safe_layout(text, font_path, band_top, sub_center, px1, px2, max_w)
    if style in ("plain", "text", "nobox", "글자"):
        # 박스 없는 원래 자막 — 흰 글자 + 검은 테두리·그림자만 (2026-12-11 사용자 지시)
        txt = draw_text_layer(text, font_path, px, lines, box_w, per_word_color=False,
                              color=WHITE, glow_alpha=0, stroke_width=6,
                              stroke_fill=(0, 0, 0, 235))
        return txt, 0, y_abs + box_h / 2 - band_top
    pill = _pill_layer(box_w, box_h)
    txt = draw_text_layer(text, font_path, px, lines, box_w, per_word_color=True,
                          glow_alpha=86, stroke_width=3, stroke_fill=(0, 0, 0, 190),
                          base_color=base_color)
    pill.alpha_composite(txt, ((pill.width - txt.width) // 2, (pill.height - txt.height) // 2))
    return pill, 0, y_abs + box_h / 2 - band_top


def _encode_frames(frames, size: tuple[int, int], fps: int, out_path: Path) -> Path:
    """RGBA 프레임 반복자를 qtrle(알파 지원) mov 로 인코딩."""
    w, h = size
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
        "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-an",
        "-c:v", "qtrle", "-pix_fmt", "argb", str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for frame in frames:
            proc.stdin.write(frame.tobytes())
    finally:
        if proc.stdin:
            proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", "ignore") if proc.stderr else ""
        rc = proc.wait()
    if rc != 0 or not out_path.exists() or out_path.stat().st_size < 2000:
        raise RuntimeError(f"overlay encode failed (rc={rc}) {err[:400]}")
    return out_path


def render_subtitle_overlay(spans: list[tuple[str, float, float]], font_path: str,
                            total_dur: float, out_path: Path, style: str = "safe",
                            band_top: int = 1560, band_h: int = 360, fps: int = 30,
                            sub_center: int = 1730, px1: int = 68, px2: int = 54,
                            max_w: int = 920, sk_pos: tuple[int, int, int] = (1592, 1560, 1668),
                            sk_px: tuple[int, int, int] = (74, 68, 60),
                            channel: str = "kr", deco: bool = True,
                            colors: list | None = None) -> Path:
    """자막 전체를 하단 띠 크기의 RGBA 영상으로 미리 렌더링한다(팝인·하이라이트).

    하단 띠 맨 아래 진행률 게이지 바는 넣지 않는다 — 라운드 자막 필과 상단 악센트만 남긴다.
    deco=False 면 띠 장식(상단 그라데이션·악센트 라인) 없이 자막만 얹는다 — 클래식 검은 띠 유지용.
    colors: spans 와 같은 순서의 기본 글자색(예: GOLD/WHITE) — 없거나 None 이면 흰색 바탕 + 강조어 색.
    """
    deco = _band_deco(band_h, style) if deco else Image.new("RGBA", (W, band_h), (0, 0, 0, 0))
    layers = []
    for j, (text, st, en) in enumerate(spans):
        col = colors[j] if (colors and j < len(colors)) else None
        layer, _, cy = _sub_layer(text, font_path, style, band_top, sub_center, px1, px2, max_w, sk_pos, sk_px,
                                  base_color=col)
        layers.append((layer, cy))

    total = max(0.2, float(total_dur))
    n = int(round(total * fps)) + 1

    def frames():
        for i in range(n):
            t = i / fps
            frame = deco.copy()
            active = None
            for j, (text, st, en) in enumerate(spans):
                if st - 0.02 <= t < en:
                    active = j
                    break
            if active is not None:
                layer, cy = layers[active]
                st, en = spans[active][1], spans[active][2]
                dt = t - st
                p = min(1.0, dt / 0.30)
                scale = 0.74 + 0.26 * _ease_out_back(p)
                alpha = min(1.0, dt / 0.14)
                if en - t < 0.10:
                    alpha *= max(0.0, (en - t) / 0.10)
                dy = 20 * (1 - _ease_out_cubic(p))
                w = max(2, int(layer.width * scale))
                h = max(2, int(layer.height * scale))
                im2 = layer.resize((w, h), Image.BILINEAR)
                if alpha < 0.999:
                    im2.putalpha(im2.getchannel("A").point(lambda v: int(v * alpha)))
                frame.alpha_composite(im2, ((W - w) // 2, int(cy + dy - h / 2)))
            yield frame

    return _encode_frames(frames(), (W, band_h), fps, out_path)


def _ensure_ease(p: float) -> float:
    return _ease_out_cubic(p)


def _band_deco(band_h: int, style: str) -> Image.Image:
    """띠 위 고정 장식 — 상단 네온 심 + 소프트 섀도 + 좌우 마커."""
    im = Image.new("RGBA", (W, band_h), (0, 0, 0, 0))
    # 상단 심(shadow) — 영상과의 경계를 부드럽게
    im.alpha_composite(_gradient_v((W, 44), (0, 0, 0), (0, 0, 0), 130, 0), (0, 0))
    # 상단 악센트 라인 (골드→핑크 그라데이션, 양끝 페이드)
    line = Image.new("RGBA", (W, 4), (0, 0, 0, 0))
    ld = ImageDraw.Draw(line)
    for x in range(W):
        p = x / (W - 1)
        fade = min(1.0, min(p, 1 - p) * 7)
        a = int(150 * fade)
        if p < 0.55:
            q = p / 0.55
            col = (int(244 + (255 - 244) * q), int(206 + (104 - 206) * q), int(9 + (165 - 9) * q))
        else:
            q = (p - 0.55) / 0.45
            col = (int(255 + (104 - 255) * q), int(104 + (231 - 104) * q), int(165 + (255 - 165) * q))
        ld.line([(x, 1), (x, 3)], fill=col + (a,))
    im.alpha_composite(line)
    im.alpha_composite(line.filter(ImageFilter.GaussianBlur(6)))
    return im


# ── (폐기 2026-12-04) 합성 효과음 트랙 ──────────────────────────────
#   태희님 지시: whoosh/boom/pop/ding 합성 효과음은 소리만 지저분해져 **전면 폐기**.
#   `build_sfx` 는 삭제했고, 영상 그래픽 기능(상단 띠·자막·배지·아웃트로)만 남긴다.
#
#   ↳ 2026-12-04 다시 추가: **자동으로 깔리는 트랙이 아니라, job 에 시각을 지정했을 때만**
#     그 지점에 1~2개 울리는 예능 리액션 효과음(`build_sfx_points`). 지정이 없으면
#     무음 트랙도 만들지 않는다(기존 렌더 결과는 1비트도 바뀌지 않는다).
SFX_KINDS = ("pop", "boing", "impact", "sparkle", "whoosh", "ding", "boom")

SFX_ALIASES = {
    "뾱": "pop", "팝": "pop", "pop!": "pop", "click": "pop",
    "띠용": "boing", "보잉": "boing", "spring": "boing",
    "둥": "impact", "쿵": "impact", "thud": "impact", "hit": "impact",
    "반짝": "sparkle", "반작": "sparkle", "twinkle": "sparkle", "shine": "sparkle",
    "휘익": "whoosh", "휙": "whoosh", "swoosh": "whoosh",
    "딩": "ding", "띵": "ding", "ding!": "ding",
    "붐": "boom", "boom!": "boom",
}


def _sfx_kind(raw) -> str:
    k = str(raw or "").strip().lower()
    k = SFX_ALIASES.get(k, k)
    return k if k in SFX_KINDS else "pop"


def _sfx_one(kind: str, sr: int) -> list[float]:
    """한 종류의 짧은 효과음을 모노 float 리스트로 합성한다(numpy 없이)."""
    import random as _rnd

    kind = _sfx_kind(kind)
    rng = _rnd.Random(20261204 + sum(ord(c) for c in kind))   # 늘 같은 소리(렌더 재현성)

    if kind == "impact":
        n = int(0.50 * sr)
        out = []
        for i in range(n):
            t = i / sr
            env = math.exp(-7.0 * t)
            v = math.sin(2 * math.pi * 65 * t) * env
            v += math.sin(2 * math.pi * 131 * t) * env * 0.35
            if i < int(0.006 * sr):                       # 어택 클릭
                v += (rng.random() * 2 - 1) * 0.45 * (1 - i / (0.006 * sr))
            out.append(math.tanh(v * 1.6) * 0.9)
        return out

    if kind == "boom":
        n = int(0.60 * sr)
        out = []
        for i in range(n):
            t = i / sr
            env = math.exp(-5.0 * t)
            v = math.sin(2 * math.pi * 52 * t) * env
            v += (rng.random() * 2 - 1) * 0.12 * math.exp(-18.0 * t)
            out.append(math.tanh(v * 1.3) * 0.85)
        return out

    if kind == "pop":
        n = int(0.10 * sr)
        out, prev = [], 0.0
        for i in range(n):
            t = i / sr
            env = math.exp(-32.0 * t)
            f = 900.0 - 560.0 * min(1.0, t / 0.08)        # 900→340Hz 로 떨어지는 '뾱'
            v = math.sin(2 * math.pi * f * t) * env
            nz = rng.random() * 2 - 1
            v += (nz - prev) * 0.35 * math.exp(-60.0 * t)  # 1차 차분 = 고역 강조
            prev = nz
            out.append(v * 0.8)
        return out

    if kind == "boing":
        n = int(0.38 * sr)
        out, phase = [], 0.0
        for i in range(n):
            t = i / sr
            p = i / n
            env = math.exp(-4.5 * p * 3.0) * (1.0 - 0.15 * p)
            if p < 0.35:
                f = 190.0 + 300.0 * (p / 0.35)
            else:
                f = 490.0 - 240.0 * ((p - 0.35) / 0.65)
            f += math.sin(2 * math.pi * 14 * t) * 38.0     # 비브라토
            phase += 2 * math.pi * f / sr
            v = math.sin(phase) * env + math.sin(phase * 2) * env * 0.22
            out.append(v * 0.75)
        return out

    if kind == "sparkle":
        n = int(0.55 * sr)
        out = [0.0] * n
        for j, base in enumerate((2093.0, 2637.0, 3136.0, 3520.0, 4186.0)):
            start = int(j * 0.045 * sr)
            f = base * (0.97 + rng.random() * 0.06)
            ln = min(n - start, int(0.16 * sr))
            for i in range(max(0, ln)):
                t = i / sr
                out[start + i] += math.sin(2 * math.pi * f * t) * math.exp(-18.0 * t) * 0.30
        return out

    if kind == "whoosh":
        n = int(0.32 * sr)
        out, prev = [], 0.0
        for i in range(n):
            t = i / sr
            p = i / n
            env = math.sin(math.pi * p) ** 1.6
            nz = rng.random() * 2 - 1
            lp = prev * 0.6 + nz * 0.4                # 살짝 부드러운 노이즈
            prev = lp
            v = lp * env * (0.35 + 0.35 * math.sin(2 * math.pi * 6 * t))
            out.append(v * 0.7)
        return out

    # ding
    n = int(0.35 * sr)
    out = []
    for i in range(n):
        t = i / sr
        env = math.exp(-9.0 * t)
        v = math.sin(2 * math.pi * 1046.5 * t) * env
        v += math.sin(2 * math.pi * 1568.0 * t) * math.exp(-13.0 * t) * 0.45
        out.append(v * 0.55)
    return out


def build_sfx_points(events, total_dur: float, out_wav: Path,
                     sample_rate: int = 48000, master: float = 0.35) -> Path:
    """지정한 시각에만 울리는 효과음 트랙 WAV(48kHz 스테레오 16bit).

    events: [(t_sec, kind, gain)] — kind 는 pop/boing/impact/sparkle/whoosh/ding/boom.
    gain 은 이벤트별 배율(기본 1.0), master 는 트랙 전체 볼륨(기본 0.35 = 낮게).
    나머지 구간은 완전 무음이므로 원음·나레이션·BGM 을 전혀 가리지 않는다.
    """
    total_n = max(1, int(round(float(total_dur) * sample_rate)))
    buf = [0.0] * total_n
    cache: dict[str, list[float]] = {}
    placed = 0
    for ev in events or []:
        try:
            t, kind, gain = float(ev[0]), _sfx_kind(ev[1]), float(ev[2] if len(ev) > 2 else 1.0)
        except (TypeError, ValueError, IndexError):
            continue
        if t < 0 or t >= total_dur:
            continue
        if kind not in cache:
            cache[kind] = _sfx_one(kind, sample_rate)
        clip = cache[kind]
        start = int(t * sample_rate)
        g = max(0.0, min(3.0, gain))
        for i, s in enumerate(clip):
            j = start + i
            if j >= total_n:
                break
            buf[j] += s * g
        placed += 1

    peak = max((abs(v) for v in buf), default=0.0)
    scale = master
    if peak * scale > 0.9:                     # 소프트 리미트 — 여러 개가 겹쳐도 찢어지지 않게
        scale = 0.9 / peak
    frames = bytearray()
    for v in buf:
        x = max(-1.0, min(1.0, v * scale))
        iv = int(x * 32767)
        frames += struct.pack("<hh", iv, iv)
    out_wav = Path(out_wav)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))
    print(f"[sfx] 지정 효과음 {placed}개 · {out_wav.name} ({total_dur:.2f}s · master {master:.2f})")
    return out_wav


# ── 핵심 숫자·순위 팝업 배지 ────────────────────────────────────────
BADGE_RANK = ("1위", "2위", "3위", "4위", "5위", "1등", "올킬", "완판", "신기록", "최초", "역대급",
              "1관왕", "2관왕", "3관왕", "4관왕", "5관왕")
_BADGE_NUM = re.compile(r"^\d[\d,.]*\s*(?:%|퍼센트|억|만|조|배|위|원|명|개|곳|관왕|번째|주년|년|개월|초|분|시간)?")


def badge_token(text: str) -> str | None:
    """자막 한 줄에서 팝업 배지로 띄울 핵심 숫자·순위 토큰을 고른다(조사는 떼어낸다)."""
    words = [w.strip(",.!?~…·\"'()[]{}") for w in _clean(text).split() if w.strip()]
    for w in words:
        m = _BADGE_NUM.match(w)
        if m:
            tok = m.group(0).strip()
            if any(ch.isdigit() for ch in tok) and len(tok) >= 2:
                return tok
    for w in words:
        for k in BADGE_RANK:
            if k in w:
                return k
    return None


def _star(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill) -> None:
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.44
        pts.append((cx + math.cos(ang) * rr, cy + math.sin(ang) * rr))
    d.polygon(pts, fill=fill)


def _badge_image(token: str, font_path: str, channel: str) -> Image.Image:
    kr = (channel or "kr").lower() not in ("jp",)
    label = "핵심 포인트" if kr else "注目ポイント"
    f_tok = _font(font_path, 46)
    f_lab = _font(font_path, 14)
    tw = text_width(token, f_tok, 46)
    lw = text_width(label, f_lab, 14)
    bw = int(max(tw, lw) + 132)
    bh = 98
    pad = 26
    im = Image.new("RGBA", (bw + pad * 2, bh + pad * 2), (0, 0, 0, 0))

    # 그림자 + 유리 필
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([pad, pad + 6, pad + bw, pad + bh + 6], radius=22, fill=(0, 0, 0, 165))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(12)))

    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([pad, pad, pad + bw, pad + bh], radius=22, fill=255)
    fill = _gradient_v(im.size, (26, 22, 16), (12, 10, 10), 232, 210)
    im.alpha_composite(Image.composite(fill, Image.new("RGBA", im.size, (0, 0, 0, 0)), mask))

    d = ImageDraw.Draw(im)
    d.rounded_rectangle([pad, pad, pad + bw, pad + bh], radius=22, outline=(244, 206, 9, 120), width=2)
    d.line([(pad + 22, pad + 2), (pad + bw - 22, pad + 2)], fill=(255, 236, 150, 110), width=2)

    # 왼쪽 골드 악센트 + 별 아이콘
    accent = _gradient_v((6, 60), (255, 226, 96), (255, 104, 165), 235, 235)
    im.alpha_composite(accent, (pad + 16, pad + 19))
    _star(d, pad + 44, pad + 49, 12, (255, 236, 150, 240))

    # 라벨(작게, 자간) + 토큰(그라데이션)
    lx = pad + 64
    cx = lx
    for ch in label:
        if ch.strip():
            d.text((cx, pad + 22), ch, font=f_lab, fill=(255, 255, 255, 150), anchor="lm")
        cx += (f_lab.getlength("가") * 0.38 if not ch.strip() else f_lab.getlength(ch) + 1.5)
    tmask = Image.new("L", im.size, 0)
    ImageDraw.Draw(tmask).text((lx, pad + 66), token, font=f_tok, fill=255, anchor="lm")
    grad = _gradient_v(im.size, (255, 244, 160), (243, 158, 18), 255, 255)
    im.alpha_composite(Image.composite(grad, Image.new("RGBA", im.size, (0, 0, 0, 0)), tmask))
    return im


def render_badge_overlay(spans: list[tuple[str, float, float]], font_path: str,
                         total_dur: float, out_path: Path, y0: int = 320, band_h: int = 300,
                         fps: int = 30, channel: str = "kr", hold: float = 1.35) -> Path:
    """핵심 숫자·순위가 나오는 구간에만 우상단 팝업 배지를 띄운다(메인 피사체 회피)."""
    events = []
    seen = set()
    for text, st, en in spans:
        tok = badge_token(text)
        if not tok:
            continue
        key = (tok, round(st, 1))
        if key in seen:
            continue
        seen.add(key)
        events.append((max(0.0, st + 0.04), min(en, st + 0.04 + hold), tok))
    cache: dict[str, Image.Image] = {}
    n = int(round(max(0.2, total_dur) * fps)) + 1
    margin_r = 26
    top_local = 20

    def frames():
        for i in range(n):
            t = i / fps
            frame = Image.new("RGBA", (W, band_h), (0, 0, 0, 0))
            ev = None
            for e in events:
                if e[0] - 0.02 <= t < e[1]:
                    ev = e
                    break
            if ev is not None:
                st, en, tok = ev
                img = cache.get(tok)
                if img is None:
                    img = _badge_image(tok, font_path, channel)
                    cache[tok] = img
                dt = t - st
                p = min(1.0, dt / 0.28)
                scale = 0.66 + 0.34 * _ease_out_back(p)
                alpha = min(1.0, dt / 0.14)
                out_t = en - t
                if out_t < 0.22:
                    alpha *= max(0.0, out_t / 0.22)
                    scale *= 0.94 + 0.06 * max(0.0, out_t / 0.22)
                slide = int(26 * (1 - _ease_out_cubic(p)))
                w = max(2, int(img.width * scale))
                h = max(2, int(img.height * scale))
                im2 = img.resize((w, h), Image.BILINEAR)
                if alpha < 0.999:
                    im2.putalpha(im2.getchannel("A").point(lambda v: int(v * alpha)))
                x = W - margin_r - img.width + (img.width - w) // 2 + slide
                frame.alpha_composite(im2, (x, top_local + (img.height - h) // 2))
            yield frame

    return _encode_frames(frames(), (W, band_h), fps, out_path)


# ── 마지막 1.5초 구독·좋아요 유도 아웃트로(왼쪽 아래 프로필·구독 버튼 지목) ────
#   2026-12-02 태희님 지시: 모든 쇼츠 마지막에 '구독'과 '좋아요'를 함께 박는다.
OUTRO_TEXT = {
    "jp": ("チャンネル登録・高評価！", "次の動画もお楽しみに"),
    "default": ("구독 · 좋아요 꾹!", "다음 편도 놓치지 마세요"),
}


def _heart(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill) -> None:
    d.ellipse([cx - r, cy - r * 0.85, cx, cy + r * 0.15], fill=fill)
    d.ellipse([cx, cy - r * 0.85, cx + r, cy + r * 0.15], fill=fill)
    d.polygon([(cx - r * 1.02, cy - r * 0.2), (cx + r * 1.02, cy - r * 0.2), (cx, cy + r * 1.05)], fill=fill)


def _arrow_down_sprite(h: int = 62, pad: int = 16) -> Image.Image:
    """아래(↓)를 가리키는 금색 화살표 — 검은 외곽선 + 부드러운 그림자로 어떤 배경에서도 선명."""
    w = int(round(h * 1.34))
    sp = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    cx = sp.width / 2.0
    top = float(pad)
    tip = top + h
    half = w / 2.0
    stem = w * 0.36
    shoulder = top + h * 0.50
    pts = [
        (cx - stem / 2, top), (cx + stem / 2, top),
        (cx + stem / 2, shoulder), (cx + half, shoulder),
        (cx, tip), (cx - half, shoulder), (cx - stem / 2, shoulder),
    ]
    glow = Image.new("RGBA", sp.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).polygon(pts, fill=(0, 0, 0, 180))
    sp.alpha_composite(glow.filter(ImageFilter.GaussianBlur(pad * 0.72)))
    d = ImageDraw.Draw(sp)
    d.polygon(pts, fill=GOLD + (255,))
    d.line(pts + [pts[0]], fill=(14, 14, 20, 240), width=max(3, int(round(h * 0.075))), joint="curve")
    return sp


def render_outro_overlay(total_dur: float, font_path: str, channel: str, out_path: Path,
                         y0: int = 1300, band_h: int = 260, fps: int = 30,
                         card_x: int = 36, arrow_x: int = 300) -> Path:
    """영상 끝 1.5초 구독 유도 아웃트로.

    쇼츠 모바일 UI의 왼쪽 아래 [프로필][@채널명][구독] 자리 바로 위에 배지를 붙이고,
    배지 가운데~오른쪽(실제 '구독' 버튼 자리)에서 아래로 통통 튀는 화살표가 내려간다.
    하단 자막 띠(1560~1920)는 침범하지 않는다.
    """
    txt, sub = OUTRO_TEXT.get((channel or "kr").lower(), OUTRO_TEXT["default"])
    f1 = _font(font_path, 36)
    f2 = _font(font_path, 18)
    tw = max(text_width(txt, f1, 36), text_width(sub, f2, 18))
    bw = int(tw + 132)
    bh = 106
    PAD = 26
    img = Image.new("RGBA", (bw + PAD * 2, bh + PAD * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([PAD, PAD + 6, PAD + bw, PAD + 6 + bh], radius=26, fill=(0, 0, 0, 180))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14)))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([PAD, PAD, PAD + bw, PAD + bh], radius=26, fill=255)
    fill = _gradient_v(img.size, (30, 26, 40), (12, 12, 18), 240, 220)
    img.alpha_composite(Image.composite(fill, Image.new("RGBA", img.size, (0, 0, 0, 0)), mask))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([PAD, PAD, PAD + bw, PAD + bh], radius=26, outline=(255, 255, 255, 96), width=2)
    d.line([(PAD + 28, PAD + 2), (PAD + bw - 28, PAD + 2)], fill=(244, 206, 9, 150), width=3)
    _heart(d, PAD + 56, PAD + bh / 2 - 6, 15, (255, 104, 165, 245))
    # 텍스트 (낱말 단위 — 폰트 공백 글리프 회피)
    x = PAD + 92
    for p in [p for p in txt.split() if p]:
        d.text((x, PAD + 45), p, font=f1, fill=(255, 255, 255, 245), anchor="lm")
        x += f1.getlength(p) + _space_px(36)
    x2 = PAD + 92
    for p in [p for p in sub.split() if p]:
        d.text((x2, PAD + 79), p, font=f2, fill=(225, 230, 255, 180), anchor="lm")
        x2 += f2.getlength(p) + _space_px(18)

    t0 = max(0.0, total_dur - 1.5)
    n = int(round(max(0.2, total_dur) * fps)) + 1
    card_bottom = band_h - 122          # 배지 카드 하단 (밴드 좌표, 전역 1438)
    card_bottom_in_img = PAD + bh       # 이미지 안에서 카드가 끝나는 y
    arrow = _arrow_down_sprite(62)
    arrow_pos = (int(round(arrow_x - arrow.width / 2)), card_bottom + 10)

    def frames():
        for i in range(n):
            t = i / fps
            frame = Image.new("RGBA", (W, band_h), (0, 0, 0, 0))
            if t >= t0 - 0.03:
                p = min(1.0, max(0.0, (t - t0) / 0.55))
                alpha = min(1.0, max(0.0, (t - t0) / 0.32))
                dy = int(26 * (1 - _ease_out_cubic(p)))       # 살짝 떠오르며 등장
                slide = int(-24 * (1 - _ease_out_cubic(p)))   # 왼쪽에서 미끄러져 들어옴
                # 마지막 순간 아주 살짝 숨쉬는 펄스
                pulse = 1.0 + 0.006 * math.sin(max(0.0, t - t0) * 6.0)
                w = max(2, int(img.width * pulse))
                h = max(2, int(img.height * pulse))
                im2 = img.resize((w, h), Image.BILINEAR)
                if alpha < 0.999:
                    im2.putalpha(im2.getchannel("A").point(lambda v: int(v * alpha)))
                px = card_x + slide - int(PAD * w / img.width)
                py = card_bottom + dy - int(card_bottom_in_img * h / img.height)
                frame.alpha_composite(im2, (px, py))
                # 배지 아래 화살표 — 반 박자 늦게 나타나 위아래로 통통 튄다
                dt = t - (t0 + 0.12)
                if dt > 0:
                    a2 = min(1.0, dt / 0.22)
                    hop = int(round(9 * math.sin(dt * 7.5)))
                    ar = arrow
                    if a2 < 0.999:
                        ar = arrow.copy()
                        ar.putalpha(ar.getchannel("A").point(lambda v: int(v * a2)))
                    frame.alpha_composite(ar, (arrow_pos[0], arrow_pos[1] + hop))
            yield frame

    return _encode_frames(frames(), (W, band_h), fps, out_path)
