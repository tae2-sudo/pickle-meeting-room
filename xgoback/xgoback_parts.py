#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""xgoback_parts.py — 주인공 파츠 합성 코어 (순백 대머리 + 헤어스타일) v2

「엑스의 고백」 확정 파츠(ep03_hanwoo/hero/*_v4_*.png, presets/characters/*)에서
머리카락 덩어리만 지워 **깨끗한 순백 대머리 머리**를 만들고, 고른 머리 파츠
(assets/wojak/hair/hair_*.png)를 엔진 hair 스펙(비율)대로 얹는다.

v2 (2026-12-12) — 태쁘님 지적 "베이스 선이 지저분하다" 반영
  · 기존 baldify 는 굵은 검은 덩어리를 지운 뒤 타원을 흰색으로 칠하고 타원 밖 알파를
    잘라내서 ① 관자놀이 흰 홈 ② 귀 주변 검은 잔점 ③ 들쭉날쭉한 두피 경계
    ④ 이마 회색 잔상이 남았다.
  · 이제는 (1) 굵은 머리 덩어리만 정확히 지우고(눈썹·이목구비·귀 보존),
    (2) 원본 실루엣에서 잰 두개골 타원으로 실루엣을 다듬고,
    (3) 두개골 윤곽을 폴리라인 한 붓으로 그린 뒤, (4) 작은 검은 잔점을 지운다.
  · 태블릿에는 numpy 가 없으므로 **PIL 만** 쓴다(ImageChops/ImageDraw/ImageFilter).
  · 초안: 무료 AI 팀장(gemini) → 태블릿 실프레임 육안 검수로 파라미터 확정.

설계 원칙
  · 얼굴·눈·눈썹·입·주름·옷·얼굴 윤곽선은 절대 건드리지 않는다.
  · 머리카락 덩어리(굵은 검은 영역)만 지우고, 두개골 윤곽으로 실루엣을 다듬는다.
  · 위치·배율은 프레임마다 다시 재지 않고 첫 프레임에서 계산해 재사용한다.
  · 결과 hair 스펙은 render_longform.py 의 hair{src,w,ax,ay,rot} 와 같은 뜻이다.
      엔진: s = (sprite_w * w) / hair_canvas_w,  canvas 점 p → (ax*sw, ay*sw) + s·p
    따라서 w = 출력 머리캔버스폭 / sprite 폭, ax = 캔버스 원점x / sprite 폭.
"""
from __future__ import annotations

import hashlib
import math
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter

DARK = 100          # 이 밝기 미만 = 선·머리카락 후보
ALPHA_MIN = 40
GRAY_MIN = 110      # 이 밝기 초과 ~ 흰색 미만 = 회색 안티앨리어스 잔상
OPEN_K = 9          # 열림 연산 커널 (얇은 선 제거)
WIDE_K = 13         # 잔가닥까지 포함하는 팽창 커널
BLOB_K = 3          # 알파 컷 기준 덩어리 팽창
GRAY_K = 7          # 회색 잔상 컷 팽창
SKULL_RX = 0.80     # 두개골 반경 = 실루엣 반폭 × 이 값 (헤어가 덮는 크기)
SPECK_AREA = 70     # 이 면적 미만 검은 성분은 잔점으로 제거


# ── 기본 마스크 ──────────────────────────────────────────────────────────────
def _flat(im: Image.Image) -> Image.Image:
    """투명 픽셀을 흰색으로 눌러 RGB 를 안정화한 사본."""
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    return Image.alpha_composite(bg, im)


def _dark(im: Image.Image) -> Image.Image:
    """굵기와 무관한 '어두운 선' 마스크 (L)."""
    g = _flat(im).convert("L").point(lambda v: 255 if v < DARK else 0)
    a = im.split()[-1].point(lambda v: 255 if v > ALPHA_MIN * 3 else 0)
    return ImageChops.multiply(g, a)


def _dark_like(im: Image.Image) -> Image.Image:
    g = _flat(im).convert("L")
    return g


def _alpha_mask(im: Image.Image) -> Image.Image:
    return im.split()[-1].point(lambda v: 255 if v > ALPHA_MIN else 0)


def _components(mask: Image.Image, scale: int = 1) -> List[list]:
    """4-연결 성분 목록. scale>1 이면 축소 격자에서 (속도)."""
    w, h = mask.size
    if scale > 1:
        m = mask.resize((max(1, w // scale), max(1, h // scale)), Image.BILINEAR)
    else:
        m = mask
    px = m.load()
    W, H = m.size
    seen = bytearray(W * H)
    comps = []
    for y in range(H):
        for x in range(W):
            i = y * W + x
            if px[x, y] and not seen[i]:
                q = deque([(x, y)])
                seen[i] = 1
                comp = []
                while q:
                    cx, cy = q.popleft()
                    comp.append((cx, cy))
                    for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                        if 0 <= nx < W and 0 <= ny < H:
                            j = ny * W + nx
                            if px[nx, ny] and not seen[j]:
                                seen[j] = 1
                                q.append((nx, ny))
                comps.append(comp)
    return comps


def _mask_from(comps: list, size: Tuple[int, int], keep, scale: int = 1) -> Image.Image:
    w, h = size
    m = Image.new("L", (max(1, w // scale), max(1, h // scale)), 0)
    px = m.load()
    for comp in comps:
        if keep(comp):
            for x, y in comp:
                px[x, y] = 255
    if scale > 1:
        m = m.resize((w, h), Image.NEAREST)
    return m


# ── 실루엣 측정 ──────────────────────────────────────────────────────────────
def _row_spans(im: Image.Image) -> Dict[int, Tuple[int, int]]:
    a = _alpha_mask(im)
    px = a.load()
    w, h = a.size
    sp: Dict[int, Tuple[int, int]] = {}
    for y in range(h):
        lo = hi = -1
        for x in range(w):
            if px[x, y]:
                if lo < 0:
                    lo = x
                hi = x
        if lo >= 0:
            sp[y] = (lo, hi)
    return sp


def skull_geo(im: Image.Image) -> dict:
    """원본 실루엣에서 두개골 배치(중심·반경·눈높이·턱)를 잰다."""
    sp = _row_spans(im)
    ys = sorted(sp)
    h = im.height
    widths = {y: sp[y][1] - sp[y][0] + 1 for y in ys}
    reg = [widths[y] for y in ys if int(h * 0.22) <= y < int(h * 0.30)]
    face_w = min(reg) if reg else im.width
    chin = int(h * 0.33)
    for y in ys:
        if y > int(h * 0.26) and widths[y] < face_w * 0.86:
            chin = y
            break
    top = ys[0] if ys else 0
    eye_y = int(top + (chin - top) * 0.55)
    x0, x1 = sp.get(eye_y, (0, im.width))
    return {"top": top, "chin": chin, "face_w": face_w, "eye_y": eye_y,
            "cx": (x0 + x1) / 2.0, "rx": (x1 - x0) / 2.0 * SKULL_RX,
            "ry": eye_y - (chin - 1.42 * face_w), "span": (x0, x1)}


# ── 머리카락 영역 ────────────────────────────────────────────────────────────
def hair_zone(im: Image.Image) -> Tuple[Image.Image, Image.Image]:
    """(지울 머리카락 마스크, 알파 컷 기준 덩어리 마스크) — 상단에서 시작하는 굵은 검은 성분."""
    d = _dark(im)
    opened = d.filter(ImageFilter.MinFilter(OPEN_K)).filter(ImageFilter.MaxFilter(OPEN_K))
    comps = _components(opened, scale=2)
    limit = max(2, int(im.height * 0.12) // 2)
    seed = _mask_from(comps, im.size, lambda c: any(y <= limit for x, y in c), scale=2)
    wide = ImageChops.multiply(seed.filter(ImageFilter.MaxFilter(WIDE_K)), d)
    blob = seed.filter(ImageFilter.MaxFilter(BLOB_K))
    return wide, blob


# ── 대머리 생성 ──────────────────────────────────────────────────────────────
def baldify(im: Image.Image, mask: Optional[Image.Image] = None,
            metrics: Optional[dict] = None) -> Tuple[Image.Image, Image.Image]:
    """머리카락을 지우고 두개골 윤곽을 그려 깨끗한 순백 대머리(정면 상반신)를 만든다.

    반환: (대머리 RGBA, 머리카락 마스크 L). 여러 프레임을 구울 때는 첫 프레임의
    mask·metrics 를 넘겨 재계산을 생략한다(같은 파츠는 머리 위치가 같다).
    """
    im = im.convert("RGBA")
    try:
        geo = (metrics or {}).get("_skull_geo") or skull_geo(im)
        if metrics is not None:
            metrics.setdefault("_skull_geo", geo)
        cx, rx, ry, eye_y = geo["cx"], geo["rx"], geo["ry"], geo["eye_y"]
        W = geo["face_w"]
        if mask is None or mask.size != im.size:
            wide, blob = hair_zone(im)
            mask = wide
        else:
            wide = mask
            blob = wide.filter(ImageFilter.MaxFilter(BLOB_K))
        # 두개골 타원
        ell = Image.new("L", im.size, 0)
        ImageDraw.Draw(ell).ellipse([cx - rx, eye_y - ry, cx + rx, eye_y + ry], fill=255)
        outside = ImageChops.subtract(Image.new("L", im.size, 255), ell)
        skull_band = Image.new("L", im.size, 0)
        ImageDraw.Draw(skull_band).rectangle(
            [0, 0, im.width, max(0, int(eye_y - 0.45 * ry))], fill=255)
        # 회색 잔상(안티앨리어스)
        g = _flat(im).convert("L").point(lambda v: 255 if v > GRAY_MIN else 0)
        a80 = im.split()[-1].point(lambda v: 255 if v > 80 else 0)
        gray = ImageChops.multiply(g, a80)
        forehead_band = Image.new("L", im.size, 0)
        ImageDraw.Draw(forehead_band).rectangle([0, 0, im.width, max(0, int(eye_y))], fill=255)
        forehead = Image.new("L", im.size, 0)
        ImageDraw.Draw(forehead).rectangle(
            [0, 0, im.width, max(0, int(eye_y - 0.10 * ry))], fill=255)
        blob_d = blob.filter(ImageFilter.MaxFilter(GRAY_K))
        # 1) 머리카락 → 흰색
        white = Image.new("RGBA", im.size, (255, 255, 255, 255))
        out = Image.composite(white, im, wide)
        # 2) 알파 컷 — 타원 밖 덩어리 + 위쪽 두개골 영역 밖
        cut = ImageChops.lighter(
            ImageChops.multiply(blob_d, outside),
            ImageChops.multiply(skull_band, outside))
        cut = ImageChops.lighter(
            cut, ImageChops.multiply(gray, ImageChops.multiply(blob_d, outside)))
        # 타원 밖 + 눈높이 위의 옅은 회색(머리 실루엣 잔상)도 제거 — 귀(눈높이 아래)는 보존
        gray_out = ImageChops.multiply(gray, ImageChops.multiply(outside, forehead_band))
        cut = ImageChops.lighter(cut, gray_out)
        clear = Image.new("RGBA", im.size, (255, 255, 255, 0))
        out = Image.composite(clear, out, cut)
        # 3) 이마 회색 잔상 → 흰색(검은 선은 보존)
        out = Image.composite(white, out, ImageChops.multiply(gray, ImageChops.multiply(ell, forehead)))
        # 4) 두개골 윤곽 — 왼쪽 → 정상 → 오른쪽 한 붓
        d = ImageDraw.Draw(out)
        stroke = max(3, int(round(W * 0.012)))
        pts = [(cx + rx * math.cos(math.pi + math.pi * i / 360.0),
                eye_y + ry * math.sin(math.pi + math.pi * i / 360.0)) for i in range(361)]
        pts = [p for p in pts if p[1] <= eye_y]
        if len(pts) > 1:
            d.line(pts, fill=(0, 0, 0, 255), width=stroke, joint="curve")
        # 5) 잔점 제거 — 머리 주변만 검사
        box = (max(0, int(cx - rx * 1.25)), max(0, int(eye_y - ry * 1.25)),
               min(im.width, int(cx + rx * 1.25)), min(im.height, int(eye_y + ry * 1.6)))
        head = out.crop(box)
        dots = _dark(head).point(lambda v: 255 if v else 0)
        comps = _components(dots, scale=1)
        kill = _mask_from(comps, head.size, lambda c: len(c) < SPECK_AREA, scale=1)
        head = Image.composite(Image.new("RGBA", head.size, (255, 255, 255, 0)), head, kill)
        out.paste(head, (box[0], box[1]))
        return out, mask
    except Exception:  # noqa: BLE001
        return im, Image.new("L", im.size, 0)


def _mode_color(im: Image.Image, box: Tuple[int, int, int, int], step: int = 3) -> Tuple[int, int, int]:
    """영역 안에서 가장 많은 색(옷 대표색). 너무 어둡거나 밝은 색은 제외."""
    crop = im.crop(box).convert("RGBA")
    px = crop.load()
    w, h = crop.size
    cnt: Dict[tuple, int] = {}
    for y in range(0, h, step):
        for x in range(0, w, step):
            r, g, b, a = px[x, y]
            if a < 200:
                continue
            lum = (r * 299 + g * 587 + b * 114) / 1000.0
            if lum < 40 or lum > 245:
                continue
            if b > r + 10 and 45 < b < 170:   # 안쪽 옷(네이비)은 대표색 후보에서 제외
                continue
            key = (r // 4 * 4, g // 4 * 4, b // 4 * 4)
            cnt[key] = cnt.get(key, 0) + 1
    if not cnt:
        return (255, 255, 255)
    return max(cnt.items(), key=lambda kv: kv[1])[0]


def strip_inner_ghost(im: Image.Image, chin_y: Optional[int] = None) -> Image.Image:
    """의상 합성 잔상 제거 — 스웨터/셔츠 안쪽에 비치는 네이비 속옷 띠를 옷 대표색으로 덮는다.

    ep03 casual 파츠처럼 옷 단면이 반투명하게 그려져 안쪽 옷(네이비 띠)이 비치는 경우,
    턱 아래 영역의 '푸른 기가 있는 어두운 색'만 옷 대표색으로 바꾼다. 검은 선(외곽선)과
    다른 색(피부·눈물)은 건드리지 않는다. 네이비 띠가 없으면 원본 그대로 돌려준다.
    """
    im = im.convert("RGBA")
    try:
        chin = chin_y if chin_y is not None else skull_geo(im)["chin"]
        w, h = im.size
        a = im.split()[-1]
        al = a.load()
        px = im.load()
        navy = []
        for y in range(max(0, chin), h):
            for x in range(w):
                if al[x, y] < 200:
                    continue
                r, g, b, _ = px[x, y]
                if b > r + 10 and 45 < b < 170:
                    navy.append((x, y))
        if len(navy) < 800:
            return im
        color = _mode_color(im, (int(w * 0.12), min(h, chin + int(h * 0.16)),
                                 int(w * 0.88), min(h, chin + int(h * 0.50))))
        out = im.copy()
        op = out.load()
        for x, y in navy:
            op[x, y] = (color[0], color[1], color[2], 255)
        return out
    except Exception:  # noqa: BLE001
        return im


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
    if metrics is not None and "face_w" in metrics and "skull_top" in metrics:
        m = metrics
    else:
        m = head_metrics(bald)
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


def head_metrics(im: Image.Image) -> dict:
    """불투명 실루엣에서 얼굴 폭·턱·정수리 추정값을 잰다(헤어 위치 계산용).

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
        lo = hi = -1
        for x in range(w):
            if px[x, y] > ALPHA_MIN:
                if lo < 0:
                    lo = x
                hi = x
        return (lo, hi, hi - lo + 1) if lo >= 0 else (0, 0, 0)

    widths = {}
    for y in range(top, bottom):
        widths[y] = row_span(y)
    region = [widths[y][2] for y in range(int(h * 0.24), int(h * 0.33)) if widths.get(y, (0, 0, 0))[2] > 0]
    face_w = min(region) if region else max(1, right - left)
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
