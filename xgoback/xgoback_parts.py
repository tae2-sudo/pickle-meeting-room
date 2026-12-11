#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""xgoback_parts.py — 주인공 파츠 합성 코어 (순백 대머리 + 헤어스타일)

「엑스의 고백」 확정 파츠(ep03_hanwoo/hero/*_v4_*.png, presets/characters/*)에서
이미 그려진 머리카락만 지워 순백 대머리 베이스를 만들고, 고른 머리 파츠
(assets/wojak/hair/hair_*.png)를 엔진 hair 스펙(비율)대로 얹는다.

설계 원칙
  · 얼굴·눈·눈썹·입·주름·옷·얼굴 윤곽선은 절대 건드리지 않는다.
  · 머리카락 덩어리(굵은 검은 영역)만 지우고, 남은 실루엣은 두개골 타원으로 다듬는다.
  · 위치·배율은 프레임마다 다시 재지 않고 첫 프레임에서 계산해 재사용한다.
  · 결과 hair 스펙은 render_longform.py 의 hair{src,w,ax,ay,rot} 와 같은 뜻이다.
      엔진: s = (sprite_w * w) / hair_canvas_w,  canvas 점 p → (ax*sw, ay*sw) + s·p
    따라서 w = 출력 머리캔버스폭 / sprite 폭, ax = 캔버스 원점x / sprite 폭.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Dict, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter

DARK = 90          # 이 밝기 미만 = 선·머리카락 후보
ALPHA_MIN = 40


def _dark_mask(im: Image.Image) -> Image.Image:
    g = im.convert("L")
    a = im.split()[-1]
    dark = g.point(lambda v: 255 if v < DARK else 0)
    opaque = a.point(lambda v: 255 if v > ALPHA_MIN else 0)
    return ImageChops.multiply(dark, opaque)


def _hair_blob(im: Image.Image, scale: int = 4) -> Image.Image:
    """굵은 검은 덩어리 중 '정수리(top 10%)에 닿는 가장 큰 덩어리'만 L 마스크로."""
    w, h = im.size
    sw, sh = max(1, w // scale), max(1, h // scale)
    dark = _dark_mask(im).resize((sw, sh), Image.BILINEAR).point(lambda v: 255 if v > 110 else 0)
    opened = dark.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(5))
    px = opened.load()
    seen = set()
    best: list = []
    seed_rows = max(2, int(sh * 0.10))
    for y in range(seed_rows):
        for x in range(sw):
            if px[x, y] and (x, y) not in seen:
                stack = [(x, y)]
                seen.add((x, y))
                comp = []
                touches = False
                while stack:
                    cx, cy = stack.pop()
                    comp.append((cx, cy))
                    if cy < seed_rows:
                        touches = True
                    for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                        if 0 <= nx < sw and 0 <= ny < sh and (nx, ny) not in seen and px[nx, ny]:
                            seen.add((nx, ny))
                            stack.append((nx, ny))
                if touches and len(comp) > len(best):
                    best = comp
    mask = Image.new("L", (sw, sh), 0)
    mp = mask.load()
    for x, y in best:
        mp[x, y] = 255
    if not best:
        return Image.new("L", (w, h), 0)
    return mask.resize((w, h), Image.NEAREST).filter(ImageFilter.MaxFilter(3))


def head_metrics(im: Image.Image) -> dict:
    """불투명 실루엣에서 얼굴 폭·턱·정수리 추정값을 잰다.

    · face_w : 0.24~0.33 구간(턱·관자놀이) 최소 폭 — 헤어스타일에 휘둘리지 않는 얼굴 폭
    · chin   : 그 아래에서 폭이 급격히 줄어드는 첫 행(목 시작)
    · head_h : 얼굴 폭 × 1.45 (사람 머리 비율)
    """
    a = im.split()[-1]
    bbox = a.getbbox() or (0, 0, im.width, im.height)
    left, top, right, bottom = bbox
    w, h = im.size
    px = a.load()

    def row_span(y: int):
        xs = [x for x in range(w) if px[x, y] > ALPHA_MIN]
        return (min(xs), max(xs), max(xs) - min(xs) + 1) if xs else (0, 0, 0)

    widths = {}
    for y in range(top, bottom):
        widths[y] = row_span(y)
    region = [widths[y][2] for y in range(int(h * 0.24), int(h * 0.33)) if widths.get(y, (0, 0, 0))[2] > 0]
    face_w = min(region) if region else max(1, right - left)
    # 턱: 얼굴 폭의 0.85배 아래로 처음 좁아지는 행
    chin = int(h * 0.33)
    for y in range(int(h * 0.26), int(h * 0.40)):
        if widths.get(y, (0, 0, 0))[2] < face_w * 0.85:
            chin = y
            break
    head_h = face_w * 1.45
    sx, ex, fw = widths.get(int(h * 0.28), (left, right, face_w))
    cx = (sx + ex) // 2
    return {"bbox": bbox, "face_w": face_w, "chin": chin, "head_h": head_h,
            "center_x": cx, "skull_top": int(chin - head_h), "top": top}


def baldify(im: Image.Image, mask: Optional[Image.Image] = None,
            metrics: Optional[dict] = None) -> Tuple[Image.Image, Image.Image]:
    """머리카락 덩어리를 지우고 두개골 타원으로 다듬은 (대머리, 마스크) 반환."""
    im = im.convert("RGBA")
    try:
        m = metrics or head_metrics(im)
        if mask is None or mask.size != im.size:
            mask = _hair_blob(im)
        # 두개골 타원 — 정수리부터 턱까지, 얼굴 폭 기준
        rx = m["face_w"] * 0.51
        ry = m["head_h"] * 0.49
        cx = m["center_x"]
        cy = m["skull_top"] + ry
        ellipse = Image.new("L", im.size, 0)
        ImageDraw.Draw(ellipse).ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=255)
        # 머리카락 마스크 ∩ 타원 → 흰색, 마스크 − 타원 → 투명
        keep = ImageChops.multiply(mask, ellipse)
        drop = ImageChops.subtract(mask, ellipse)
        out = im.copy()
        white = Image.new("RGBA", im.size, (255, 255, 255, 255))
        out = Image.composite(white, out, keep)
        # 밖으로 삐져나온 머리카락은 알파 0
        out_a = out.getchannel("A")
        out.putalpha(ImageChops.subtract(out_a, drop))
        # 윗선은 그리지 않는다 — 머리 파츠가 덮고, 그리면 머리 밖에 검은 테가 떠 보인다.
        return out, mask
    except Exception:  # noqa: BLE001
        return im, Image.new("L", im.size, 0)


def _opaque_bbox_center(im: Image.Image):
    a = im.split()[-1]
    bb = a.getbbox()
    if not bb:
        return (0, 0, im.width, im.height), 0, 0
    return bb, (bb[0] + bb[2]) // 2, bb[1]


def hair_spec(bald: Image.Image, hair: Image.Image, width_ratio: float = 1.06,
              hairline: float = 0.34, metrics: Optional[dict] = None,
              dy_ratio: float = -0.015) -> dict:
    """대머리 두개골 + 머리 파츠 → 엔진 hair 스펙(비율).

    머리 파츠의 **불투명 bbox** 를 기준으로 붙인다(캔버스 여백에 휘둘리지 않게).
      · 머리 폭 = 얼굴 폭 × width_ratio
      · 머리 아래끝(헤어라인) = skull_top + head_h × hairline
    """
    m = metrics or head_metrics(bald)
    hb = hair.split()[-1].getbbox() or (0, 0, hair.width, hair.height)
    bw, bh = max(1, hb[2] - hb[0]), max(1, hb[3] - hb[1])
    target_w = m["face_w"] * float(width_ratio)
    s = target_w / bw
    placed_left = m["center_x"] - target_w / 2.0
    placed_bottom = m["skull_top"] + m["head_h"] * float(hairline)
    canvas_left = placed_left - hb[0] * s
    canvas_top = placed_bottom - hb[3] * s - m["head_h"] * float(dy_ratio)
    canvas_w = hair.width * s
    sw = float(bald.width or 1)
    return {"w": round(canvas_w / sw, 6), "ax": round(canvas_left / sw, 6),
            "ay": round(canvas_top / sw, 6), "rot": 0,
            "_px": {"left": round(canvas_left), "top": round(canvas_top),
                    "w": round(canvas_w), "h": round(hair.height * s)},
            "_hair_box": {"w": round(target_w), "bottom": round(placed_bottom)}}


def apply_hair(bald: Image.Image, hair: Image.Image, spec: dict) -> Image.Image:
    """엔진과 같은 비율 규칙으로 머리 캔버스를 얹는다(미리보기·굽기 공용)."""
    sw = float(bald.width or 1)
    cw = max(1, int(round(spec["w"] * sw)))
    ch = max(1, int(round(cw * hair.height / hair.width)))
    x = int(round(spec["ax"] * sw))
    y = int(round(spec["ay"] * sw))
    layer = hair.resize((cw, ch), Image.LANCZOS)
    out = bald.copy()
    out.alpha_composite(layer, (x, y))
    return out


def preview_pair(im: Image.Image, hair: Image.Image, out_path: Path, pad: int = 8) -> dict:
    """[원본 | 대머리 | 머리 합성] 3단 미리보기 JPG 저장(검수용)."""
    bald, mask = baldify(im)
    spec = hair_spec(bald, hair)
    done = apply_hair(bald, hair, spec)
    H = 340
    thumbs = []
    for i in (im, bald, done):
        t = i.copy()
        t.thumbnail((H * 3, H))
        thumbs.append(t)
    W = sum(t.width for t in thumbs) + pad * (len(thumbs) + 1)
    sheet = Image.new("RGB", (W, H + pad * 2), (170, 170, 170))
    x = pad
    for t in thumbs:
        sheet.paste(t, (x, pad), t)
        x += t.width + pad
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, quality=88)
    return {"spec": spec, "preview": str(out_path)}


def md5_of(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


if __name__ == "__main__":
    import sys
    src = Path(sys.argv[1]).expanduser()
    hair = Path(sys.argv[2]).expanduser()
    out = Path(sys.argv[3]).expanduser() if len(sys.argv) > 3 else Path("~/parts_preview.jpg").expanduser()
    info = preview_pair(Image.open(src).convert("RGBA"), Image.open(hair).convert("RGBA"), out)
    print(info["preview"], info["spec"])
