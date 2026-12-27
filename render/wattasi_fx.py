#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""와따씨식 연출 확장 모듈 — 롱폼 렌더 엔진 v1.9.0 (2026-12-17 · 담당: 보리).

`render_longform.py` 가 불러 쓰는 순수 PIL 보조 모듈. 태블릿 Termux 호환을 위해
numpy 없이 Pillow + 표준 라이브러리만 쓴다.

들어 있는 것
  1) 자막 역할 색 기본값 — 내레이션 하늘색 #A1DEF9 / 대화 흰색 + 화자 칩 / 엔딩 노랑 #F8E762
     (자막 자체는 기존 밑줄 자막 underline_subtitles.build_block 을 그대로 쓰고 색만 바꾼다)
  2) 큰 숫자 스탬프 팝인 — `stamps`: 빨강 #E4342E + 흰 외곽선, ease-out-back 팝
  3) 고정좌표 표정 파츠 레이어 — `parts`: variants[{src, from, to}] 를 같은 좌표에서 교체
  4) UI 목업 — `ui_mocks`: phone(폰 프레임+블러 배경·광고 패러디) · receipt(영수증) ·
     kakao(카톡방) · chart(bars/flow/timeline 도표)
  5) 카메라 푸시인/펀치인 크롭 계산 — camera_zoom_focus()
  6) 오버레이 등장 애니메이션 — overlay_anim() (pop/slide_up/slide_left/…)
  7) 카메라 워킹 v1.9.0 — snap(스냅줌)·shake(실제 프레임 진동)·whip(휘프 패닝+모션블러)·
     insert(디테일 인서트 프리셋)·split(좌우 2분할) · 운용 규칙 점검 camera_audit()
  8) 레거시 kenburns("in"/"out"/"left"/"right") 카메라 창 v1.2.0 — is_legacy_kenburns() ·
     legacy_camera_view(). parts_follow_camera 가 예전 kenburns 컷에서도 배경과 같은 창을 쓴다.

자세한 job.json 스펙은 같은 폴더의 README_WATTASI.md 참고.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

VERSION = "1.4.0"      # 2026-12-27 — 코드 눈 깜빡임 v2 (2단 하드 스냅 · 실측 꺼풀 곡선·굵기·잉크색 · 4x 초해상 AA)
# 캐시 서명 — 엔진 장면 캐시 키에 들어간다. 기존 모드(push/punch/in/out/left/right/hold)의
# 출력이 한 픽셀도 바뀌지 않은 업그레이드라 일부러 1.0.0 을 유지한다 → 기존 와따씨 장면 캐시 재사용.
# (새 모드는 camera 스펙 자체가 달라 새 키가 되고, split 은 엔진이 따로 해시한다)
CACHE_SIG = "1.0.0"

# ── 자막 역할 색 기본값 (와따씨 분석 노트 2026-12-16 실측) ──────────────────
WATTASI_CAPTION_THEME: Dict[str, dict] = {
    "narration": {"text": "#A1DEF9", "band": "#A1DEF9", "band_alpha": 205, "chip": False},
    "dialogue": {"text": "#FFFFFF", "band": "speaker", "chip": True},
    "ending": {"text": "#F8E762", "band": "#F8E762", "band_alpha": 205, "chip": False},
}
WATTASI_SPEAKER_COLORS: Dict[str, str] = {
    "아내": "#F198A7",     # 참고 프레임 실측 분홍 (241,152,167)
    "나": "#FEE348",       # 참고 프레임 실측 노랑 (254,227,72)
    "남편": "#FEE348",
    "이나락": "#FEE348",
    "나락": "#FEE348",
}

_ROLE_ALIAS = {
    "narration": "narration", "narr": "narration", "narrator": "narration", "내레이션": "narration",
    "나레이션": "narration", "해설": "narration", "nar": "narration",
    "dialogue": "dialogue", "dialog": "dialogue", "conversation": "dialogue", "대화": "dialogue",
    "대사": "dialogue",
    "ending": "ending", "end": "ending", "outro": "ending", "엔딩": "ending",
    "엔딩카피": "ending", "copy": "ending",
}


def norm_role(raw) -> Optional[str]:
    """'내레이션'·'대화'·'엔딩' 등을 narration/dialogue/ending 으로 정리."""
    if raw is None:
        return None
    s = str(raw).strip()
    key = s.lower().replace(" ", "").replace("-", "").replace("_", "")
    if not key:
        return None
    return _ROLE_ALIAS.get(key) or _ROLE_ALIAS.get(s.lower())


def _named_color(v: str) -> str:
    key = str(v).strip().lower()
    table = {"speaker": "speaker", "화자": "speaker",
             "sky": "#A1DEF9", "하늘": "#A1DEF9", "하늘색": "#A1DEF9",
             "white": "#FFFFFF", "흰색": "#FFFFFF",
             "yellow": "#F8E762", "노랑": "#F8E762", "노란색": "#F8E762",
             "red": "#E4342E", "빨강": "#E4342E"}
    return table.get(key, v)


def _merge_role_conf(base: dict, extra: dict) -> dict:
    out = {k: dict(v) for k, v in base.items()}
    for k, v in (extra or {}).items():
        role = norm_role(k) or str(k)
        if isinstance(v, dict):
            cur = out.setdefault(role, {})
            for kk, vv in v.items():
                if kk in ("text", "band", "num") and isinstance(vv, str) and not vv.startswith("#"):
                    vv = _named_color(vv)
                cur[kk] = vv
        elif isinstance(v, str):
            out[role] = {"text": _named_color(v), "band": _named_color(v)}
    return out


def build_caption_theme(job: dict) -> Optional[dict]:
    """job 에서 자막 역할 테마를 만든다. 역할 색을 안 쓰는 잡이면 None.

    켜는 법: `"sub_theme": "wattasi"` 또는 `"caption_roles": {...}`.
    """
    job = job or {}
    raw_theme = str(job.get("sub_theme") or job.get("caption_theme") or "").strip().lower()
    on = raw_theme in ("wattasi", "와따씨", "와타씨", "watasi")
    custom = job.get("caption_roles") if isinstance(job.get("caption_roles"), dict) else None
    if not on and not custom:
        return None
    theme = {k: dict(v) for k, v in WATTASI_CAPTION_THEME.items()}
    if custom:
        theme = _merge_role_conf(theme, custom)
    return theme


def default_caption_theme() -> dict:
    return {k: dict(v) for k, v in WATTASI_CAPTION_THEME.items()}


def speaker_overrides(job: dict, theme_on: bool) -> Optional[dict]:
    """화자 색 덮어쓰기 — 와따씨 테마면 아내/나 기본색 위에 job.speaker_colors 를 덮는다."""
    job = job or {}
    out: Dict[str, str] = {}
    if theme_on:
        out.update(WATTASI_SPEAKER_COLORS)
    jc = job.get("speaker_colors")
    if isinstance(jc, dict):
        for k, v in jc.items():
            if str(k or "").strip():
                out[str(k).strip()] = v
    return out or None


# ── 색·이징 유틸 ────────────────────────────────────────────────────────────
def hex_rgb(v, default=(255, 255, 255)) -> Tuple[int, int, int]:
    s = str(v or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) == 6:
        try:
            return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
        except ValueError:
            pass
    return default


def clamp(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return a if x < a else (b if x > b else x)


def smoothstep(p: float) -> float:
    p = clamp(p)
    return p * p * (3 - 2 * p)


def ease_out_cubic(p: float) -> float:
    p = clamp(p)
    return 1.0 - (1.0 - p) ** 3


def ease_out_back(p: float, c1: float = 1.70158) -> float:
    p = clamp(p)
    c3 = c1 + 1.0
    return 1.0 + c3 * (p - 1.0) ** 3 + c1 * (p - 1.0) ** 2


_FONT_CACHE: Dict[Tuple[str, int], ImageFont.FreeTypeFont] = {}


def load_font(path, size: int):
    key = (str(path), int(size))
    f = _FONT_CACHE.get(key)
    if f is None:
        try:
            f = ImageFont.truetype(str(path), int(size))
        except Exception:  # noqa: BLE001 — 폰트가 없으면 PIL 기본 폰트
            f = ImageFont.load_default()
        _FONT_CACHE[key] = f
    return f


def _textlen(d: ImageDraw.ImageDraw, text: str, font) -> float:
    try:
        return float(d.textlength(text, font=font))
    except Exception:  # noqa: BLE001
        return float(font.getlength(text))


def _wrap_text(text: str, font, max_w: float, max_lines: int = 4) -> List[str]:
    """글자 단위 줄바꿈(한글은 공백이 없어도 넘치면 자른다)."""
    lines: List[str] = []
    cur = ""
    for ch in str(text):
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        if cur and font.getlength(cur + ch) > max_w:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines[:max(1, max_lines)] or [""]


# ── 카메라 모드 이름 정리 (v1.9.0) ────────────────────────────────
_CAM_ALIAS: Dict[str, str] = {
    "snap": "snap", "snapzoom": "snap", "snapin": "snap", "스냅": "snap", "스냅줌": "snap",
    "스냅인": "snap",
    "shake": "shake", "shakecam": "shake", "쉐이크": "shake", "셰이크": "shake",
    "흔들": "shake", "진동": "shake", "카메라쉐이크": "shake",
    "whip": "whip", "whippan": "whip", "휘프": "whip", "휘프팬": "whip", "패닝": "whip",
    "whipleft": "whip_left", "whip_leftward": "whip_left", "whip좌": "whip_left",
    "whipright": "whip_right", "whip_rightward": "whip_right", "whip우": "whip_right",
    "insert": "insert", "detail": "insert", "인서트": "insert", "디테일": "insert",
    "디테일인서트": "insert", "detailinsert": "insert",
    "split": "split", "2분할": "split", "이분할": "split", "좌우분할": "split",
}
WHIP_MODES = ("whip", "whip_left", "whip_right")


def cam_mode(mode) -> str:
    """카메라 모드 문자열 정리 — 대소문자·공백·밑줄·한글 별칭을 한 가지로. 모르는 값은 그대로."""
    s = str(mode or "").strip().lower()
    key = s.replace(" ", "").replace("-", "").replace("_", "")
    return _CAM_ALIAS.get(key, s)


def cam_kind(mode) -> str:
    """snap | shake | whip | insert | split | legacy(푸시·펀치·팬·정지 등 예전 모드)."""
    m = cam_mode(mode)
    if m in ("snap", "shake", "insert", "split"):
        return m
    if m in WHIP_MODES:
        return "whip"
    return "legacy"


def cam_spec(sc: dict) -> Optional[dict]:
    """장면 → 정규화된 camera dict. `"camera": "snap"` 문자열도 받는다. 없으면 None."""
    raw = (sc or {}).get("camera")
    if isinstance(raw, dict) and raw:
        return raw
    if isinstance(raw, str) and raw.strip():
        return {"mode": raw.strip()}
    kb = str((sc or {}).get("kenburns") or "")
    if kb and cam_kind(kb) != "legacy":
        return {"mode": kb}
    return None


# ── 레거시 켄번즈 모드 (v1.2.0 · 2026-12-25) ─────────────────────────────────
# render_longform.kenburns() 는 cam dict 도 없고 아래 WFX 모드도 아니면 예전(legacy) 계산
# 경로로 배경을 자른다(줌 1.085 또는 팬 1.05 · 중앙/좌우 이동). 그 컷에 parts_follow_camera:true 가
# 붙으면 배경과 **같은 창**을 파츠에도 써야 얼굴이 이탈하지 않는다.
#   → 이 목록은 render_longform.kenburns() 의 `_wattasi_modes` 와 같은 값이어야 한다.
WATTA_KENBURNS_MODES = (
    "push", "push_in", "pushin", "푸시", "푸시인", "punch", "punch_in", "punchin",
    "펀치", "펀치인", "hold", "none", "static", "정지",
    "snap", "snapzoom", "스냅", "스냅줌", "shake", "쉐이크", "셰이크", "진동",
    "whip", "휘프", "whip_left", "whipleft", "whip_right", "whipright",
    "insert", "인서트", "디테일",
)
LEGACY_KENBURNS_MODES = ("in", "out", "left", "right")
LEGACY_KENBURNS_ZMAX = 1.085
LEGACY_KENBURNS_PAN_ZOOM = 1.05


def is_legacy_kenburns(mode, cam: Optional[dict] = None) -> bool:
    """이 컷을 render_longform.kenburns() 가 예전(legacy) 계산 경로로 그리는지.

    cam dict 가 있으면 항상 WFX 경로다. 없을 때 mode 가 WFX 모드 목록에 없으면 legacy
    (대소문자·공백·언더스코어를 정리한 `_m` 으로 판정 — kenburns() 와 같은 규칙).
    """
    if isinstance(cam, dict) and cam:
        return False
    m = str(mode or "in").strip().lower()
    return m not in WATTA_KENBURNS_MODES


# ── 카메라: 완만한 푸시인 · 펀치인 크롭 ─────────────────────────────────────
def camera_zoom_focus(t: float, dur: float, mode: str, cam: Optional[dict]) -> Tuple[float, float, float]:
    """(zoom, focus_x, focus_y) — cam dict 가 있으면 그 값을, 없으면 예전 켄번즈 규칙.

    v1.9.0 추가: snap(스냅줌) · insert(디테일 인서트) · whip_left/right(휘프 패닝).
    기존 모드(push/punch/in/out/left/right/hold) 계산은 한 줄도 바꾸지 않았다.
    """
    cam = cam if isinstance(cam, dict) else {}
    # 2026-12-18 — job 이 `zoom_from`/`zoom_to` 로 적은 경우도 인정한다(원래 키 from/to 가 있으면 그쪽이 이긴다).
    #   예전에는 EP11 S05·S60 처럼 zoom_from/zoom_to 만 적은 컷이 조용히 기본값(1.14)로 렌더됐다.
    if cam.get("from") is None and cam.get("zoom_from") is not None:
        cam = dict(cam)
        cam["from"] = cam.get("zoom_from")
    if cam.get("to") is None and cam.get("zoom_to") is not None:
        cam = dict(cam)
        cam["to"] = cam.get("zoom_to")
    p = 0.0 if dur <= 0 else clamp(t / dur)
    ease = smoothstep(p)
    m = cam_mode(cam.get("mode") or mode or "in")
    fx = float(cam.get("focus_x") if cam.get("focus_x") is not None else 0.5)
    fy = float(cam.get("focus_y") if cam.get("focus_y") is not None else 0.5)
    z0 = float(cam.get("from") if cam.get("from") is not None else 1.0)
    if m in ("in", "push", "push_in", "pushin", "푸시", "푸시인"):
        z1 = float(cam.get("to") if cam.get("to") is not None else 1.14)
        z = z0 + (z1 - z0) * ease
    elif m in ("out", "push_out", "pull"):
        z1 = float(cam.get("to") if cam.get("to") is not None else 1.14)
        z = z1 - (z1 - z0) * ease
    elif m in ("punch", "punch_in", "punchin", "펀치", "펀치인"):
        z = float(cam.get("zoom") if cam.get("zoom") is not None else (cam.get("to") or 1.30))
        settle = float(cam.get("settle") or 0.0)
        if settle:
            s = clamp(t / max(0.05, float(cam.get("settle_dur") or 0.22)))
            z *= 1.0 + settle * (1.0 - ease_out_cubic(s))
    elif m in ("hold", "none", "static", "정지"):
        z = float(cam.get("zoom") if cam.get("zoom") is not None else 1.0)
    elif m in ("left", "right", "pan"):
        z = float(cam.get("zoom") if cam.get("zoom") is not None else 1.05)
    elif m == "snap":
        # 스냅줌 — 0.18~0.25초 급격한 줌인 → 1~2프레임 오버슈트 → 안착. 펀치라인·충격 대사용.
        z1 = float(cam.get("zoom") if cam.get("zoom") is not None else (cam.get("to") or 1.42))
        sd = clamp(float(cam.get("snap_dur") or 0.2), 0.10, 0.5)
        settle = max(0.04, float(cam.get("settle_dur") or 0.10))
        over = clamp(float(cam.get("overshoot") if cam.get("overshoot") is not None else 0.035), 0.0, 0.2)
        peak = z1 * (1.0 + over)
        if t <= sd:
            z = z0 + (peak - z0) * ease_out_cubic(t / sd)
        elif t <= sd + settle:
            z = peak + (z1 - peak) * ease_out_cubic((t - sd) / settle)
        else:
            z = z1
    elif m == "insert":
        # 디테일 인서트 — 0.12초 안에 확대를 끝내고, 그 뒤엔 0.6% 미세 크립만(정지가 아니라 '멈춘 듯한' 움직임).
        z1 = float(cam.get("zoom") if cam.get("zoom") is not None else 1.72)
        ramp = clamp(float(cam.get("ramp") if cam.get("ramp") is not None else 0.12), 0.04, 0.4)
        drift = float(cam.get("drift") if cam.get("drift") is not None else 0.006)
        if t < ramp:
            z = z0 + (z1 - z0) * ease_out_cubic(t / ramp)
        else:
            z = z1 * (1.0 + drift * clamp((t - ramp) / max(0.1, dur - ramp)))
    elif m in WHIP_MODES:
        # 휘프 패닝 — 배경 카메라가 짧은 시간에 크게 이동(줌만큼 이동폭이 생긴다) + 엔진이 수평 모션블러를 입힘.
        z = max(1.18, float(cam.get("zoom") if cam.get("zoom") is not None else 1.42))
        d = str(cam.get("direction") or "").strip().lower()
        if d in ("left", "l", "leftward", "왼쪽", "좌"):
            left = True
        elif d in ("right", "r", "rightward", "오른쪽", "우"):
            left = False
        else:
            left = m == "whip_left"
        at = max(0.0, float(cam.get("at") or 0.0))
        wd = clamp(float(cam.get("whip_dur") or 0.2), 0.06, 0.6)
        off = float(cam.get("from_offset") if cam.get("from_offset") is not None else 0.34)
        off = clamp(off, 0.04, 0.6)
        # 방향: whip_right = 화면이 오른쪽으로 지나간다 → 왼쪽에서 시작해 최종 구도로 들어온다.
        # 줌이 낮아 이동 여유(fx 범위)가 모자라면 이동폭이 나올 때까지 줌을 올린다(최대 2.0배).
        dirsign = 1.0 if left else -1.0
        _need = min(off, 0.16)
        lo, hi, tgt, room = 0.0, 1.0, clamp(fx), 0.0
        for _ in range(10):
            lo, hi = 1.0 / (2.0 * z), 1.0 - 1.0 / (2.0 * z)
            tgt = clamp(fx, lo, hi)
            room = (hi - tgt) if left else (tgt - lo)
            if room >= _need - 1e-6 or z >= 2.0:
                break
            z = min(2.0, z * 1.12)
        off_eff = min(off, max(0.0, room))
        fx = tgt
        if t < at:
            pass                                  # 시작 전에는 최종 구도 유지
        elif cam.get("whip_out") is True:         # 나가는 휘프 — 최종 구도에서 밖으로 빠진다
            q = clamp((t - at) / wd)
            fx = clamp(tgt + dirsign * off_eff * (q * q), lo, hi)
        else:                                     # 들어오는 휘프 — 밖에서 최종 구도로 안착
            q = clamp((t - at) / wd)
            fx = clamp(tgt + dirsign * off_eff * (1.0 - ease_out_cubic(q)), lo, hi)
    else:
        z = float(cam.get("zoom") if cam.get("zoom") is not None else 1.0)
    z = max(1.0, min(4.0, z))
    fx = clamp(fx)
    fy = clamp(fy)
    return z, fx, fy


def _fnum(v, default: float) -> float:
    try:
        f = float(v)
        return f
    except (TypeError, ValueError):
        return default


# ── 카메라 워킹 v1.9.0 — 실제 프레임 진동(shake) · 휘프 모션블러 ─────────
def shake_amp_px(cam: Optional[dict], H: int) -> float:
    """쉐이크 진폭(px). `shake_amp` 가 없고 mode 가 shake 면 10px(720p 기준) — 화면 높이에 비례."""
    if not isinstance(cam, dict):
        return 0.0
    raw = cam.get("shake_amp")
    if raw is None:
        raw = 10.0 if cam_mode(cam.get("mode")) == "shake" else 0.0
    return max(0.0, min(80.0, _fnum(raw, 0.0))) * (H / 720.0)


def shake_state(t: float, cam: Optional[dict], H: int) -> Tuple[float, float, float]:
    """(dx, dy, rot) — 감쇠 진동. 정지 PNG 가 아니라 매 프레임 좌표를 미는 실제 진동이다.

    shake_amp   진폭(px, 720p 기준 — 기본 10~14 권장)
    shake_freq  초당 진동(Hz, 기본 17)
    shake_decay 감쇠 시상수(초, 기본 0.28 — 0 이하면 감쇠 없음)
    shake_dur   진동 창 길이(초, 기본 0.55 — 지나면 완전히 멈춤)
    shake_at    진동 시작 시각(초, 기본 cam.at 또는 0 — 컷 시작과 동시에 충격)
    shake_axis  "xy"(기본) | "x" | "y"
    shake_rot   회전 진동 진폭(도, 기본 0 — 0.6~1.2 추천)
    """
    amp = shake_amp_px(cam, H)
    if amp < 0.3 or not isinstance(cam, dict):
        return 0.0, 0.0, 0.0
    at = max(0.0, _fnum(cam.get("shake_at") if cam.get("shake_at") is not None else cam.get("at"), 0.0))
    if t < at:
        return 0.0, 0.0, 0.0
    dt = t - at
    win = _fnum(cam.get("shake_dur") if cam.get("shake_dur") is not None else 0.55, 0.55)
    if win > 0 and dt > win:
        return 0.0, 0.0, 0.0
    dec = _fnum(cam.get("shake_decay") if cam.get("shake_decay") is not None else 0.28, 0.28)
    freq = max(1.0, _fnum(cam.get("shake_freq") or 17.0, 17.0))
    env = 1.0 if dec <= 0 else math.exp(-dt / max(0.05, dec))
    ph = _fnum(cam.get("shake_phase") or 0.0, 0.0)
    axis = str(cam.get("shake_axis") or "xy").strip().lower()
    w = 2.0 * math.pi * freq
    dx = amp * env * math.sin(w * dt + ph)
    dy = amp * 0.62 * env * math.sin(w * 1.37 * dt + ph + 1.7)
    if axis == "x":
        dy = 0.0
    elif axis == "y":
        dx = 0.0
    rot = _fnum(cam.get("shake_rot") or 0.0, 0.0) * env * math.sin(w * 0.83 * dt + ph + 0.6)
    return dx, dy, rot


def shake_pad(cam: Optional[dict], H: int) -> float:
    """쉐이크용 고정 여유 비율 — 진폭에서 한 번만 계산해 쓴다(프레임마다 확대가 변해 '숨쉬는' 현상 방지)."""
    amp = shake_amp_px(cam, H)
    if amp < 0.3:
        return 0.0
    return (amp * 1.15) / max(1.0, H)


def zoom_shift(frame: Image.Image, dx: float = 0.0, dy: float = 0.0, rot: float = 0.0,
               pad: Optional[float] = None) -> Image.Image:
    """프레임을 조금 확대해 여유를 두고 그만큼 밀어낸다 — 가장자리 검은 여백 없이 화면 전체가 흔들린다."""
    W, H = frame.size
    if abs(dx) < 0.3 and abs(dy) < 0.3 and abs(rot) < 0.03:
        return frame
    if pad is None:
        pad = max(abs(dx) / W, abs(dy) / H) * 1.08
    if abs(rot) >= 0.03:   # 회전 모서리가 빈 곳을 만지지 않도록 여유를 더 준다
        pad += (0.5 * max(W, H) * abs(math.radians(rot))) / max(1.0, min(W, H))
    pad = max(pad, 0.004)
    bw, bh = max(W + 2, int(round(W * (1.0 + 2.0 * pad)))), max(H + 2, int(round(H * (1.0 + 2.0 * pad))))
    big = frame.resize((bw, bh), Image.Resampling.BILINEAR)
    if abs(rot) >= 0.03:
        big = big.rotate(rot, resample=Image.Resampling.BILINEAR, center=(bw / 2.0, bh / 2.0))
    x0 = int(round((bw - W) / 2.0 - dx))
    y0 = int(round((bh - H) / 2.0 - dy))
    x0 = max(0, min(bw - W, x0))
    y0 = max(0, min(bh - H, y0))
    return big.crop((x0, y0, x0 + W, y0 + H))


def _shift_replicate(img: Image.Image, dx: float, dy: float = 0.0) -> Image.Image:
    """프레임을 밀고 생긴 빈 곳을 ‘거울 반사’로 채운다 — 모션블러 표본에서 이음새가 덜 보인다."""
    W, H = img.size
    dxi, dyi = int(round(dx)), int(round(dy))
    if dxi == 0 and dyi == 0:
        return img
    out = Image.new(img.mode, (W, H))
    out.paste(img, (dxi, dyi))
    if dxi > 0:
        strip = img.crop((0, 0, dxi, H)).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        out.paste(strip, (0, dyi))
    elif dxi < 0:
        strip = img.crop((W + dxi, 0, W, H)).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        out.paste(strip, (W + dxi, dyi))
    if dyi > 0:
        strip = img.crop((0, 0, W, dyi)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        out.paste(strip, (dxi, 0))
    elif dyi < 0:
        strip = img.crop((0, H + dyi, W, H)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        out.paste(strip, (dxi, H + dyi))
    return out


def motion_blur_h(img: Image.Image, px: float, samples: Optional[int] = None) -> Image.Image:
    """수평 모션블러 — px 길이만큼 좌우로 민 표본을 평균(순수 PIL). 표본 사이 계단은 마지막에 1px 가우시안으로 문다."""
    if px < 0.8:
        return img
    n = samples or max(6, min(16, int(px / 2.5) + 5))
    acc: Optional[Image.Image] = None
    for k in range(n):
        s = px * (k / (n - 1) - 0.5)
        sh = _shift_replicate(img, s, 0.0)
        acc = sh if acc is None else Image.blend(acc, sh, 1.0 / (k + 1))
    if acc is None:
        return img
    return acc.filter(ImageFilter.GaussianBlur(0.7))


def whip_blur_px(t: float, cam: Optional[dict], W: int, H: int, fps: int = 20) -> float:
    """그 프레임의 휘프 속도(px/초) → 모션블러 길이(px). 카메라 팬 이동폭은 W×(z-1)×Δfx."""
    if not isinstance(cam, dict):
        return 0.0
    m = cam_mode(cam.get("mode"))
    if m not in WHIP_MODES:
        return 0.0
    at = max(0.0, _fnum(cam.get("at"), 0.0))
    wd = clamp(_fnum(cam.get("whip_dur") or 0.2, 0.2), 0.06, 0.6)
    dt = 1.0 / max(1, fps)
    if t < at - 1e-6 or t > at + wd + dt:
        return 0.0
    z, fx1, _ = camera_zoom_focus(t, 10.0, m, cam)
    _, fx2, _ = camera_zoom_focus(t + dt, 10.0, m, cam)
    speed = abs(fx2 - fx1) * W * z * max(1, fps)          # 화면 px/초
    shutter = max(0.0, _fnum(cam.get("shutter") or 0.014, 0.014))
    cap = max(0.0, _fnum(cam.get("max_blur") or 30.0, 30.0)) * (W / 1280.0)
    return clamp(speed * shutter, 0.0, cap)


def camera_post(frame: Image.Image, t: float, dur: float, cam: Optional[dict],
                W: int, H: int, fps: int = 20) -> Image.Image:
    """카메라 워킹 후처리 — 휘프 수평 모션블러 → 쉐이크 프레임 이동.

    배경·캐릭터·카드까지 한 장으로 합쳐진 프레임에 적용하고, 자막은 이 뒤에 얹는다(자막은 안 흔들린다).
    """
    if not isinstance(cam, dict) or not cam:
        return frame
    px = whip_blur_px(t, cam, W, H, fps)
    if px >= 0.8:
        frame = motion_blur_h(frame, px)
    dx, dy, rot = shake_state(t, cam, H)
    if abs(dx) >= 0.3 or abs(dy) >= 0.3 or abs(rot) >= 0.03:
        frame = zoom_shift(frame, dx, dy, rot, pad=shake_pad(cam, H) or None)
    return frame


# ── split: 좌우(또는 상하) 2분할 ───────────────────────────────
def build_split(left: Image.Image, right: Image.Image, W: int, H: int, gap: int = 6,
                gap_color: str = "#FFFFFF", direction: str = "h",
                label_left: Optional[str] = None, label_right: Optional[str] = None,
                font_path=None, label_color: str = "#FFFFFF",
                chip_color=(12, 16, 24), chip_alpha: int = 185,
                label_scale: float = 0.038) -> Image.Image:
    """두 이미지를 한 화면에 반씩 — 대비 연출(본사 광고 vs 통장 잔고).

    gap(px)은 흰 구분선, direction "h"(좌우·기본) / "v"(상하), labels 는 각 패널 좌상단 칩.
    """
    W, H = max(16, int(W)), max(16, int(H))
    vert = str(direction or "h").strip().lower() in ("v", "vertical", "세로", "상하", "top_bottom")
    gap = int(max(0, min(W // 6 if not vert else H // 6, _fnum(gap, 6))))
    canvas = Image.new("RGB", (W, H), hex_rgb(gap_color, (255, 255, 255)))
    boxes: List[Tuple[int, int, int, int]] = []
    if vert:
        ph = (H - gap) // 2
        ph2 = H - gap - ph
        p1 = ImageOps.fit(left.convert("RGB"), (W, ph), method=Image.Resampling.BILINEAR)
        p2 = ImageOps.fit(right.convert("RGB"), (W, ph2), method=Image.Resampling.BILINEAR)
        canvas.paste(p1, (0, 0))
        canvas.paste(p2, (0, ph + gap))
        boxes = [(0, 0, W, ph), (0, ph + gap, W, ph2)]
    else:
        pw = (W - gap) // 2
        pw2 = W - gap - pw
        p1 = ImageOps.fit(left.convert("RGB"), (pw, H), method=Image.Resampling.BILINEAR)
        p2 = ImageOps.fit(right.convert("RGB"), (pw2, H), method=Image.Resampling.BILINEAR)
        canvas.paste(p1, (0, 0))
        canvas.paste(p2, (pw + gap, 0))
        boxes = [(0, 0, pw, H), (pw + gap, 0, pw2, H)]
    labels = (label_left, label_right)
    if any(labels):
        size = max(10, int(H * clamp(_fnum(label_scale, 0.038), 0.015, 0.12)))
        font = load_font(font_path, size) if font_path else ImageFont.load_default()
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        for txt, (x0, y0, pw, ph) in zip(labels, boxes):
            if not txt:
                continue
            pad = max(4, int(H * 0.012))
            tw = _textlen(d, str(txt), font)
            bx, by = x0 + int(H * 0.03), y0 + int(H * 0.035)
            bh = size + int(pad * 1.5)
            d.rounded_rectangle([bx, by, bx + tw + pad * 2, by + bh], radius=max(4, int(H * 0.012)),
                                fill=(chip_color[0], chip_color[1], chip_color[2], chip_alpha))
            d.text((bx + pad, by + pad * 0.55), str(txt), font=font, fill=hex_rgb(label_color, (255, 255, 255)))
        canvas = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")
    return canvas


def camera_audit(scenes: List[dict], durations: Optional[List[float]] = None,
                 insert_min: float = 0.6, insert_max: float = 1.2) -> List[str]:
    """운용 규칙 점검(경고만, 렌더는 계속) — 같은 카메라 모드 3컷 연속 금지 · 인서트 길이 규격."""
    warns: List[str] = []
    prev, run = None, 0
    for i, sc in enumerate(scenes or []):
        if not isinstance(sc, dict):
            continue
        cam = cam_spec(sc) or {}
        m = cam_mode(cam.get("mode") or sc.get("kenburns") or "in")
        k = cam_kind(m)
        if k in ("snap", "shake", "whip", "insert"):
            run = run + 1 if m == prev else 1
            prev = m
            if run == 3:
                warns.append(f"{i + 1}번 컷: '{m}' 3컷 연속 — 같은 카메라 모드 반복 금지(6~8컷마다 인서트 1개)")
        else:
            prev, run = None, 0
        if k == "insert" and durations and i < len(durations):
            d = float(durations[i])
            if d < insert_min - 0.05 or d > insert_max + 0.1:
                warns.append(f"{i + 1}번 인서트 {d:.2f}초 — 규격 {insert_min:g}~{insert_max:g}초"
                             f"(job \"min_scene_s\" 로 장면 하한을 낮춰야 짧아진다)")
    return warns


def overlay_anim(ov: dict, img: Image.Image, t: float, W: int, H: int):
    """오버레이 등장 애니메이션 — (img, x, y) 반환. anim 없으면 그대로."""
    anim = str(ov.get("anim") or "").strip().lower()
    if not anim or img is None:
        return img, ov.get("x", 0), ov.get("y", 0)
    start = float(ov.get("start") or 0.0)
    ad = max(0.05, float(ov.get("anim_dur") or 0.28))
    p = clamp((t - start) / ad)
    x, y = int(ov.get("x", 0)), int(ov.get("y", 0))
    if p >= 1.0:
        return img, x, y
    if anim in ("pop", "bounce", "zoom"):
        sc = 0.42 + 0.58 * ease_out_back(p)
        nw, nh = max(2, int(img.width * sc)), max(2, int(img.height * sc))
        img2 = img.resize((nw, nh), Image.Resampling.BILINEAR)
        return img2, x + (img.width - nw) // 2, y + (img.height - nh) // 2
    e = ease_out_cubic(p)
    if anim in ("slide_up", "slide"):
        y += int((1 - e) * H * 0.10)
    elif anim == "slide_down":
        y -= int((1 - e) * H * 0.10)
    elif anim == "slide_left":
        x += int((1 - e) * W * 0.10)
    elif anim == "slide_right":
        x -= int((1 - e) * W * 0.10)
    return img, x, y


# ── 큰 숫자 스탬프 팝인 ─────────────────────────────────────────────────────
_STAMP_IMG_CACHE: Dict[tuple, Image.Image] = {}


def stamp_specs(sc: dict) -> List[dict]:
    out: List[dict] = []
    for key in ("stamp", "stamps", "stamp_pop", "stamps_pop"):
        raw = sc.get(key)
        if isinstance(raw, dict):
            out.append(raw)
        elif isinstance(raw, list):
            out.extend(x for x in raw if isinstance(x, dict))
    return out


def prepare_stamp(spec: dict, W: int, H: int, font_path=None, font_black_path=None) -> Optional[dict]:
    """스탬프 글자 판을 한 번만 그려 둔다 (2배 슈퍼샘플링 → 축소, 회전 포함)."""
    text = str(spec.get("text") or "").strip()
    if not text:
        return None
    size = max(10.0, float(spec.get("size") if spec.get("size") is not None else 0.145) * H)
    fill = hex_rgb(spec.get("color") or spec.get("fill") or "#E4342E")
    outline = hex_rgb(spec.get("outline") or spec.get("outline_color") or "#FFFFFF")
    outline_w = max(2, int(round(size * float(spec.get("outline_w") or 0.13))))
    fp = font_black_path or font_path
    if not fp:
        return None
    key = (text, fill, outline, outline_w, int(size), str(fp))
    img = _STAMP_IMG_CACHE.get(key)
    if img is None:
        SS = 2
        f = load_font(fp, int(size * SS))
        tmp = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
        td = ImageDraw.Draw(tmp)
        bb = td.textbbox((0, 0), text, font=f, stroke_width=outline_w * SS)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        pad = int(size * SS * 0.28)
        im = Image.new("RGBA", (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
        ox, oy = pad - bb[0], pad - bb[1]
        # 부드러운 그림자
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((ox + int(size * SS * 0.03), oy + int(size * SS * 0.055)), text, font=f,
                                fill=(0, 0, 0, 150), stroke_width=outline_w * SS, stroke_fill=(0, 0, 0, 150))
        im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(max(1, int(size * SS * 0.035)))))
        ImageDraw.Draw(im).text((ox, oy), text, font=f, fill=fill + (255,),
                                stroke_width=outline_w * SS, stroke_fill=outline + (255,))
        im = im.resize((max(2, im.width // SS), max(2, im.height // SS)), Image.Resampling.LANCZOS)
        rot = float(spec.get("rotation") if spec.get("rotation") is not None else -4.0)
        if abs(rot) > 0.01:
            im = im.rotate(rot, resample=Image.Resampling.BICUBIC, expand=True)
        img = im
        if len(_STAMP_IMG_CACHE) > 200:
            _STAMP_IMG_CACHE.clear()
        _STAMP_IMG_CACHE[key] = img
    at_raw = spec.get("at") if spec.get("at") is not None else (
        spec.get("start") if spec.get("start") is not None else spec.get("t"))
    at = float(at_raw) if at_raw is not None else 0.15
    end_raw = spec.get("end")
    dur_raw = spec.get("dur")
    if end_raw in (None, "") and dur_raw not in (None, ""):
        end_raw = at + float(dur_raw)
    return {
        "img": img, "at": at,
        "end": float(end_raw) if end_raw not in (None, "") else None,
        "x_ratio": float(spec.get("x_ratio") if spec.get("x_ratio") is not None else 0.5),
        "y_ratio": float(spec.get("y_ratio") if spec.get("y_ratio") is not None else 0.34),
        "pop": spec.get("pop", True) is not False,
        "pop_dur": float(spec.get("pop_dur") or 0.28),
        "fade_out": float(spec.get("fade_out") if spec.get("fade_out") is not None else 0.16),
        "opacity": float(spec.get("opacity") if spec.get("opacity") is not None else 1.0),
        "W": W, "H": H, "_cache": {},
    }


def prepare_stamps(specs: List[dict], W: int, H: int, font_path=None, font_black_path=None) -> List[dict]:
    out = []
    for s in specs or []:
        st = prepare_stamp(s, W, H, font_path, font_black_path)
        if st:
            out.append(st)
    return out


def stamp_frame(st: dict, t: float, scene_dur: float):
    at = st["at"]
    if t < at:
        return None
    end = st["end"] if st["end"] is not None else scene_dur
    if t >= end:
        return None
    if st["pop"]:
        p = clamp((t - at) / max(0.05, st["pop_dur"]))
        scale = 0.35 + 0.65 * ease_out_back(p)
    else:
        scale = 1.0
    alpha = clamp((t - at) / 0.07) * st["opacity"]
    fo = st["fade_out"]
    if fo > 0 and (end - t) < fo:
        alpha *= clamp((end - t) / fo)
    if alpha <= 0.004:
        return None
    img = st["img"]
    key = (round(scale, 3), round(alpha, 2))
    cache = st["_cache"]
    out = cache.get(key)
    if out is None:
        if abs(scale - 1.0) <= 0.002:
            out = img
        else:
            w = max(2, int(img.width * scale))
            h = max(2, int(img.height * scale))
            out = img.resize((w, h), Image.Resampling.BILINEAR)
        if alpha < 0.999:
            out = out.copy()
            out.putalpha(out.getchannel("A").point(lambda v: int(v * alpha)))
        if len(cache) > 160:
            cache.clear()
        cache[key] = out
    x = int(st["W"] * st["x_ratio"] - out.width / 2)
    y = int(st["H"] * st["y_ratio"] - out.height / 2)
    return out, x, y


# ── 고정좌표 표정 파츠 레이어 ───────────────────────────────────────────────
def part_specs(sc: dict) -> List[dict]:
    out: List[dict] = []
    for key in ("parts", "face_parts", "expression_parts"):
        raw = sc.get(key)
        if isinstance(raw, dict):
            out.append(raw)
        elif isinstance(raw, list):
            out.extend(x for x in raw if isinstance(x, dict))
    return out


def prepare_part(spec: dict, work: Path, resolve, idx: int, W: int, H: int) -> Optional[dict]:
    """파츠 하나 준비 — variants[{src, from, to}] 들을 같은 좌표 기준으로 미리 리사이즈."""
    vraw = spec.get("variants") or spec.get("frames")
    if not isinstance(vraw, list) or not vraw:
        vraw = [{"src": spec.get("src") or spec.get("image")}]
    xr = float(spec.get("x_ratio") if spec.get("x_ratio") is not None else 0.0)
    yr = float(spec.get("y_ratio") if spec.get("y_ratio") is not None else 0.0)
    wr, hr = spec.get("w_ratio"), spec.get("h_ratio")
    anchor = str(spec.get("anchor") or "top_left").strip().lower()
    rot = float(spec.get("rotation") or 0.0)
    out_vars = []
    for k, v in enumerate(vraw):
        if isinstance(v, str):
            v = {"src": v}
        if not isinstance(v, dict):
            continue
        src = str(v.get("src") or v.get("image") or "").strip()
        if not src:
            continue
        path = resolve(src, work, 500 + idx * 10 + k, W, H)
        if not path:
            continue
        try:
            im = Image.open(path).convert("RGBA")
        except Exception:  # noqa: BLE001
            continue
        if wr not in (None, "") and hr not in (None, ""):
            tw, th = max(2, int(W * float(wr))), max(2, int(H * float(hr)))
        elif wr not in (None, ""):
            tw = max(2, int(W * float(wr)))
            th = max(2, int(im.height * tw / max(1, im.width)))
        elif hr not in (None, ""):
            th = max(2, int(H * float(hr)))
            tw = max(2, int(im.width * th / max(1, im.height)))
        else:
            tw, th = im.width, im.height
        im = im.resize((tw, th), Image.Resampling.LANCZOS)
        cx, cy = W * xr, H * yr
        if anchor == "center":
            px, py = int(round(cx - im.width / 2)), int(round(cy - im.height / 2))
        elif anchor == "bottom_center":
            px, py = int(round(cx - im.width / 2)), int(round(cy - im.height))
        else:
            px, py = int(round(cx)), int(round(cy))
        if abs(rot) > 0.01:
            ccx, ccy = px + im.width / 2, py + im.height / 2
            im = im.rotate(rot, resample=Image.Resampling.BICUBIC, expand=True)
            px, py = int(round(ccx - im.width / 2)), int(round(ccy - im.height / 2))
        out_vars.append({
            "img": im, "x": px, "y": py,
            "from": float(v.get("from") if v.get("from") is not None else 0.0),
            "to": float(v["to"]) if v.get("to") not in (None, "") else None,
        })
    if not out_vars:
        return None
    out_vars.sort(key=lambda d: d["from"])
    return {
        "variants": out_vars,
        "start": float(spec.get("start") or 0.0),
        "end": float(spec["end"]) if spec.get("end") not in (None, "") else None,
        "fade": float(spec.get("fade") if spec.get("fade") is not None else 0.0),
        "blend": float(spec.get("blend") or 0.0),
        "opacity": float(spec.get("opacity") if spec.get("opacity") is not None else 1.0),
        "pop": float(spec.get("pop") or 0.0),
        "pop_dur": float(spec.get("pop_dur") or 0.22),
        "tag": str(spec.get("id") or spec.get("name") or "part"),
    }


def prepare_parts(specs: List[dict], work: Path, resolve, scene_idx: int, W: int, H: int) -> List[dict]:
    out = []
    for k, s in enumerate(specs or []):
        p = prepare_part(s, work, resolve, scene_idx * 20 + k, W, H)
        if p:
            out.append(p)
    return out


def camera_base_window(base_w: float, base_h: float, zoom: float, focus_x: float, focus_y: float):
    """kenburns(cam) 가 자르는 기준판 창 (cx, cy, cw, ch) — 파츠 카메라 추종과 같은 좌표계."""
    z = max(1.0, float(zoom))
    cw, ch = base_w / z, base_h / z
    cx = clamp(float(focus_x) * base_w - cw / 2, 0.0, max(0.0, base_w - cw))
    cy = clamp(float(focus_y) * base_h - ch / 2, 0.0, max(0.0, base_h - ch))
    return cx, cy, cw, ch


def legacy_camera_view(t: float, dur: float, mode: str,
                       base_w: float, base_h: float, W: int, H: int) -> dict:
    """레거시 kenburns 컷이 자르는 창 — render_longform.kenburns() 구 공식 그대로 (v1.2.0 · 2026-12-25).

    kenburns() 의 legacy 분기와 같은 식·같은 비교(원문 mode 그대로)를 쓴다.
      · out          : zmax(1.085) → 1.0 (중앙)
      · left / right : z=1.05, 가로 여백을 진행도에 따라 이동
      · in (및 그 밖) : 1.0 → zmax(1.085) (중앙)
    mode 가 알 수 없는 값이어도 kenburns() 가 기본(중앙 줌인)으로 그리므로 여기서도 똑같이 맞춘다
    → 배경과 파츠가 어긋나지 않는다. (비표준 값 경고는 render_longform.parts_follow_audit)

    반환: {z, fx, fy, cx, cy, cw, ch, kw, kh} — camera_view() 와 같은 모양.
    """
    p = 0.0 if dur <= 0 else min(1.0, max(0.0, t / dur))
    ease = p * p * (3 - 2 * p)              # smoothstep — kenburns() 와 같은 식
    if mode == "out":
        z = LEGACY_KENBURNS_ZMAX - (LEGACY_KENBURNS_ZMAX - 1.0) * ease
    elif mode == "left" or mode == "right":
        z = LEGACY_KENBURNS_PAN_ZOOM
    else:
        z = 1.0 + (LEGACY_KENBURNS_ZMAX - 1.0) * ease
    cw, ch = base_w / z, base_h / z
    span_x, span_y = base_w - cw, base_h - ch
    if mode == "left":
        cx = span_x * (1.0 - ease)
    elif mode == "right":
        cx = span_x * ease
    else:
        cx = span_x / 2
    cy = span_y / 2
    # PIL Image.crop 은 box 를 `map(int, map(round, box))` 로 정수 반올림해 자른다(Pillow 13 실측).
    #   → 배경은 실제로 (round(cx), round(cy), round(cx+cw), round(cy+ch)) 만큼 잘라 (W,H) 로 리사이즈.
    #   여기서도 같은 정수 창을 써야 파츠가 배경 픽셀에 0.0px 로 붙는다(반올림 무시 시 최대 0.5px 어긋남).
    _x0, _y0, _x1, _y1 = int(round(cx)), int(round(cy)), int(round(cx + cw)), int(round(cy + ch))
    if _x1 - _x0 >= 2 and _y1 - _y0 >= 2:
        cx, cy, cw, ch = float(_x0), float(_y0), float(_x1 - _x0), float(_y1 - _y0)
    fx = ((cx + cw / 2) / base_w) if base_w else 0.5
    fy = ((cy + ch / 2) / base_h) if base_h else 0.5
    return {"z": z, "fx": fx, "fy": fy, "cx": cx, "cy": cy, "cw": cw, "ch": ch,
            "kw": (W / cw) if cw > 0 else 1.0, "kh": (H / ch) if ch > 0 else 1.0}


def camera_view(t: float, dur: float, mode: str, cam: Optional[dict],
                base_w: float, base_h: float, W: int, H: int) -> dict:
    """한 프레임의 **확정** 카메라 창 — 배경(kenburns)과 입 패치(parts_follow_camera)가 이 함수 하나를 같이 쓴다.

    2026-12-18: 예전에는 배경은 `left/right/pan` 일 때 focus 를 진행도로 덮어쓰는데
    파츠 경로는 그 덮어쓰기를 빼먹어, 팬 컷에서 입 패치만 제자리에 남고 얼굴이 흘러갔다.
    창 계산을 한곳에 모아 두 경로가 다시는 어긋나지 않게 한다.
    2026-12-25: cam 이 없고 mode 가 레거시 kenburns(in/out/left/right 등)면 legacy_camera_view() 로
    넘긴다 — 배경이 legacy 경로로 그려지는 컷과 파츠 추종이 같은 창을 쓰게.

    반환: {z, fx, fy, cx, cy, cw, ch, kw, kh}  (kw=출력폭/창폭, kh=출력높이/창높이)
    """
    if is_legacy_kenburns(mode, cam):
        return legacy_camera_view(t, dur, mode, base_w, base_h, W, H)
    cam_d = cam if isinstance(cam, dict) else {}
    z, fx, fy = camera_zoom_focus(t, dur, mode, cam_d)
    cm = str(cam_d.get("mode") or mode or "in").strip().lower()
    if cm in ("left", "right", "pan"):
        # 팬은 focus_x 를 무시하고 진행도로 좌우 이동한다(kenburns 와 같은 규칙).
        p = 0.0 if dur <= 0 else clamp(t / dur)
        e = smoothstep(p)
        fx = e if cm == "right" else (1.0 - e)
    cx, cy, cw, ch = camera_base_window(base_w, base_h, z, fx, fy)
    return {"z": z, "fx": fx, "fy": fy, "cx": cx, "cy": cy, "cw": cw, "ch": ch,
            "kw": (W / cw) if cw > 0 else 1.0, "kh": (H / ch) if ch > 0 else 1.0}


def part_frames_at_cam(part: dict, t: float, kw: float, kh: float, cx: float, cy: float,
                       sx: float = 1.0, sy: float = 1.0,
                       W: Optional[int] = None, H: Optional[int] = None,
                       edge_round: bool = False):
    """카메라 추종 파츠 (parts_follow_camera, 2026-12-16) — 기준판 좌표의 파츠를
    kenburns(cam) 창 변환(out = (base - c) * k)으로 잘라 확대해 돌려준다.

    2026-12-18 보정
      · sx, sy = 기준판 폭/프레임 폭 — 파츠 좌표(x_ratio)는 **프레임** 기준이라
        기준판 좌표로 옮긴 뒤 변환해야 한다(배경 화면비가 16:9 가 아닐 때의 위치 이탈 수정).
      · W, H 를 주면 화면 밖으로 완전히 나간 파츠는 건너뛰고, 걸친 파츠는 프레임 안쪽만
        남긴다(PIL 음수 좌표 붙이기에 맡기지 않고 명시적으로 클립).
      · 기본값(sx=sy=1·W,H 없음)은 예전과 같은 출력이다.
    2026-12-25 v1.2.0 — edge_round=True: 파츠 양쪽 끝(좌/우·위/아래)을 각각 반올림해
      크기를 끝-끝 차이로 정한다(기본값 False 는 예전 그대로 — 기존 camera dict 출력 불변).
      칼중심 오차가 반올림 두 번으로 커지지 않게 해 중심 이탈을 0.5px 이내로 줄인다.
    """
    out = []
    for img, x, y in part_frames_at(part, t):
        bw_, bh_ = img.width * sx, img.height * sy
        if edge_round:
            _x0 = int(round((x * sx - cx) * kw))
            _x1 = int(round((x * sx + bw_ - cx) * kw))
            _y0 = int(round((y * sy - cy) * kh))
            _y1 = int(round((y * sy + bh_ - cy) * kh))
            px, py = _x0, _y0
            nw, nh = max(2, _x1 - _x0), max(2, _y1 - _y0)
        else:
            px = int(round((x * sx - cx) * kw))
            py = int(round((y * sy - cy) * kh))
            nw = max(2, int(round(bw_ * kw)))
            nh = max(2, int(round(bh_ * kh)))
        im2 = img if (nw == img.width and nh == img.height) else img.resize((nw, nh), Image.Resampling.BILINEAR)
        if W is not None and H is not None:
            x0, y0 = max(0, px), max(0, py)
            x1, y1 = min(int(W), px + nw), min(int(H), py + nh)
            if x1 <= x0 or y1 <= y0:
                continue                      # 화면 밖 — 그리지 않는다(이음새 조각 방지)
            if (x0, y0, x1, y1) != (px, py, px + nw, py + nh):
                im2 = im2.crop((x0 - px, y0 - py, x1 - px, y1 - py))
                px, py = x0, y0
        out.append((im2, px, py))
    return out


def part_frames_at(part: dict, t: float):
    """그 시각에 그려야 할 (img, x, y) 목록. 보통 1개, blend 구간이면 2개."""
    if t < part["start"]:
        return []
    if part["end"] is not None and t >= part["end"]:
        return []
    vs = part["variants"]
    idx = None
    for i, v in enumerate(vs):
        if t >= v["from"] and (v["to"] is None or t < v["to"]):
            idx = i
    if idx is None:
        return []
    v = vs[idx]
    out = []
    alpha_out = 1.0
    blend = part["blend"]
    if blend > 0 and idx > 0:
        prev = vs[idx - 1]
        dt = t - v["from"]
        if 0 <= dt < blend and prev["to"] is not None and abs(prev["to"] - v["from"]) < 0.002:
            k = clamp(dt / blend)
            pim = prev["img"].copy()
            pim.putalpha(pim.getchannel("A").point(lambda a: int(a * (1 - k))))
            out.append((pim, prev["x"], prev["y"]))
            alpha_out = k
    a = part["opacity"] * alpha_out
    if part["fade"] > 0:
        a *= clamp((t - part["start"]) / part["fade"])
        if part["end"] is not None:
            a *= clamp((part["end"] - t) / part["fade"])
    if a <= 0.004:
        return out
    img, x, y = v["img"], v["x"], v["y"]
    if part["pop"] > 0:
        p = clamp((t - max(part["start"], v["from"])) / max(0.05, part["pop_dur"]))
        sc = 1.0 - part["pop"] * (1.0 - ease_out_back(p))
        if p < 1.0 and abs(sc - 1.0) > 0.002:
            nw, nh = max(2, int(img.width * sc)), max(2, int(img.height * sc))
            img2 = img.resize((nw, nh), Image.Resampling.BILINEAR)
            x = x + (img.width - nw) // 2
            y = y + (img.height - nh) // 2
            img = img2
    if a < 0.999:
        img = img.copy()
        img.putalpha(img.getchannel("A").point(lambda v2: int(v2 * a)))
    out.append((img, x, y))
    return out


# ── UI 목업 ────────────────────────────────────────────────────────────────
def ui_specs(sc: dict) -> List[dict]:
    out: List[dict] = []
    for key in ("ui_mocks", "ui_mock", "ui"):
        raw = sc.get(key)
        if isinstance(raw, dict):
            if raw.get("type") or raw.get("kind"):
                out.append(raw)
        elif isinstance(raw, list):
            out.extend(x for x in raw if isinstance(x, dict) and (x.get("type") or x.get("kind")))
    return out


def _ui_type(spec: dict) -> str:
    return str(spec.get("type") or spec.get("kind") or "").strip().lower()


def _ui_finish(img: Image.Image, W: int, H: int, spec: dict, x_default: float = 0.5,
               y_default: float = 0.5, slide: float = 0.05, pop: bool = False):
    """공통 등장 — 페이드 + 살짝 슬라이드 업(+선택 팝)."""
    start = float(spec.get("start") or 0.0)
    end = float(spec["end"]) if spec.get("end") not in (None, "") else None
    xr = float(spec.get("x_ratio") if spec.get("x_ratio") is not None else x_default)
    yr = float(spec.get("y_ratio") if spec.get("y_ratio") is not None else y_default)
    px = int(W * xr - img.width / 2)
    py = int(H * yr - img.height / 2)

    def frame(t: float, dur: float):
        if t < start:
            return None
        if end is not None and t > end:
            return None
        p = clamp((t - start) / 0.32)
        alpha = clamp((t - start) / 0.10)
        if end is not None:
            alpha *= clamp((end - t) / 0.15)
        if alpha <= 0.004:
            return None
        im, xx, yy = img, px, py
        if pop:
            sc = 0.90 + 0.10 * ease_out_back(p)
            if abs(sc - 1.0) > 0.002:
                nw, nh = max(2, int(im.width * sc)), max(2, int(im.height * sc))
                im2 = im.resize((nw, nh), Image.Resampling.BILINEAR)
                xx = xx + (im.width - nw) // 2
                yy = yy + (im.height - nh) // 2
                im = im2
        else:
            yy += int((1.0 - ease_out_cubic(p)) * H * slide)
        if alpha < 0.999:
            im = im.copy()
            im.putalpha(im.getchannel("A").point(lambda v: int(v * alpha)))
        return im, xx, yy

    return {"type": _ui_type(spec), "kind": "ui", "full_bg": None, "frame": frame,
            "proc": None, "w": img.width, "h": img.height, "x": px, "y": py}


def _blurred_backdrop(bg_src: Optional[Image.Image], W: int, H: int, blur: float, dim: float):
    if bg_src is None:
        return None
    sc = max(W / max(1, bg_src.width), H / max(1, bg_src.height))
    b = bg_src.resize((max(1, int(bg_src.width * sc + 0.5)), max(1, int(bg_src.height * sc + 0.5))),
                      Image.Resampling.BILINEAR)
    bx, by = (b.width - W) // 2, (b.height - H) // 2
    b = b.crop((bx, by, bx + W, by + H))
    if blur > 0:
        b = b.filter(ImageFilter.GaussianBlur(max(1, int(blur * H / 720))))
    if dim > 0:
        b = Image.blend(b.convert("RGB"), Image.new("RGB", (W, H), (0, 0, 0)), clamp(dim, 0, 0.92))
    return b.convert("RGB")


def _prep_phone(spec: dict, ctx: dict):
    """폰 프레임 목업 — 블러 배경 위 9:16 폰, 화면 안에 이미지(가로 16:9)와 광고 태그·건너뛰기."""
    W, H = ctx["W"], ctx["H"]
    src = str(spec.get("src") or spec.get("image") or "").strip()
    content = None
    if src:
        path = ctx["resolve"](src, ctx["work"], 700 + int(ctx.get("idx") or 0), W, H)
        if path:
            try:
                content = Image.open(path).convert("RGB")
            except Exception:  # noqa: BLE001
                content = None
    full_bg = _blurred_backdrop(
        ctx.get("bg_src"), W, H,
        float(spec.get("backdrop_blur") if spec.get("backdrop_blur") is not None else 20),
        float(spec.get("backdrop_dim") if spec.get("backdrop_dim") is not None else 0.38))
    pw = max(60, int(W * float(spec.get("w_ratio") or 0.30)))
    ph = int(min(H * 0.97, pw * 2.02))
    pad = max(16, pw // 14)
    radius = int(pw * 0.115)
    canvas = Image.new("RGBA", (pw + pad * 2, ph + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([pad, pad + pad // 4, pad + pw, pad + ph + pad // 4],
                                         radius=radius, fill=(0, 0, 0, 130))
    canvas = Image.alpha_composite(canvas, sh.filter(ImageFilter.GaussianBlur(max(4, pad // 2))))
    pd = ImageDraw.Draw(canvas)
    pd.rounded_rectangle([pad, pad, pad + pw, pad + ph], radius=radius, fill=(12, 12, 16, 255),
                         outline=(70, 72, 80, 255), width=max(2, int(pw * 0.008)))
    nw, nh = int(pw * 0.26), max(4, int(pw * 0.035))
    pd.rounded_rectangle([pad + (pw - nw) // 2, pad + int(ph * 0.012),
                          pad + (pw + nw) // 2, pad + int(ph * 0.012) + nh],
                         radius=nh // 2, fill=(35, 35, 42, 255))
    if content is not None:
        inner_x = pad + int(pw * 0.045)
        inner_w = pw - int(pw * 0.09)
        cy = pad + int(ph * float(spec.get("content_y_ratio") or 0.45))
        fit = str(spec.get("fit") or "cover").strip().lower()
        if fit == "cover":
            cw = inner_w
            ch = min(int(ph * 0.55), max(2, int(cw * content.height / max(1, content.width))))
            c = ImageOps.fit(content, (cw, ch), method=Image.Resampling.LANCZOS, centering=(0.5, 0.42))
        else:
            cw = inner_w
            ch = max(2, int(cw * content.height / max(1, content.width)))
            c = content.resize((cw, ch), Image.Resampling.LANCZOS)
        tx, ty = inner_x, cy - c.height // 2
        canvas.paste(c, (tx, ty))
        pd = ImageDraw.Draw(canvas)
        fb = ctx.get("font_bold")
        fk = ctx.get("font_black") or fb
        tag = str(spec.get("tag") if spec.get("tag") is not None else "광고")
        skip = str(spec.get("skip") if spec.get("skip") is not None else "광고 건너뛰기")
        if tag and fb:
            tsz = max(10, int(pw * 0.060))
            ft = load_font(fk, tsz)
            tw = int(_textlen(pd, tag, ft))
            bh = tsz + int(tsz * 0.5)
            x0 = tx + int(cw * 0.02)
            y0 = ty + c.height - bh - int(cw * 0.02)
            pd.rounded_rectangle([x0, y0, x0 + tw + int(tsz * 0.8), y0 + bh], radius=int(tsz * 0.25),
                                 fill=hex_rgb(spec.get("tag_bg") or "#FFD400") + (255,))
            pd.text((x0 + int(tsz * 0.4), y0 + bh // 2), tag, font=ft, fill=(20, 20, 20, 255), anchor="lm")
        if skip and fb:
            ssz = max(10, int(pw * 0.058))
            fs = load_font(fb, ssz)
            sw = int(_textlen(pd, skip, fs))
            bw, bh = sw + int(ssz * 1.3), ssz + int(ssz * 0.6)
            x0 = tx + cw - bw - int(cw * 0.02)
            y0 = ty + c.height - bh - int(cw * 0.02)
            pd.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=int(ssz * 0.2), fill=(10, 10, 12, 215))
            pd.text((x0 + int(ssz * 0.55), y0 + bh // 2), skip, font=fs, fill=(255, 255, 255, 255), anchor="lm")
    ui = _ui_finish(canvas, W, H, spec, x_default=0.5, y_default=0.5, pop=True)
    ui["full_bg"] = full_bg
    return ui


def _prep_receipt(spec: dict, ctx: dict):
    """영수증/고지서 — 흰 종이에 항목·합계, 살짝 기울여 슬라이드 업."""
    W, H = ctx["W"], ctx["H"]
    w = max(80, int(W * float(spec.get("w_ratio") or 0.30)))
    padx = int(w * 0.075)
    fk = ctx.get("font_black") or ctx.get("font_bold")
    fb = ctx.get("font_bold") or fk
    title = str(spec.get("title") or "영수증")
    sub = str(spec.get("sub") or "")
    foot = str(spec.get("foot") or "")
    rows_raw = spec.get("rows") or []
    total_raw = spec.get("total")
    fs_title = max(12, int(w * 0.062))
    fs_sub = max(10, int(w * 0.040))
    fs_row = max(11, int(w * 0.048))
    fs_total = max(12, int(w * 0.064))
    rows = []
    for r in rows_raw:
        if isinstance(r, (list, tuple)) and len(r) >= 2:
            rows.append({"label": str(r[0]), "value": str(r[1])})
        elif isinstance(r, dict):
            rows.append(r)
    pad_top = int(w * 0.085)
    lh = int(fs_row * 2.05)
    lh_t = int(fs_total * 1.9)
    body_h = int(fs_title * 1.5) + (int(fs_sub * 1.6) if sub else 0) + int(w * 0.05)
    body_h += len(rows) * lh
    if total_raw:
        body_h += int(w * 0.045) + lh_t
    if foot:
        body_h += int(fs_sub * 1.9)
    h = pad_top * 2 + body_h
    P = max(14, w // 18)
    paper = Image.new("RGBA", (w + P * 2, h + P * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", paper.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([P, P + P // 4, P + w, P + h + P // 4],
                                         radius=int(w * 0.035), fill=(0, 0, 0, 120))
    paper = Image.alpha_composite(paper, sh.filter(ImageFilter.GaussianBlur(max(4, P // 2))))
    pd = ImageDraw.Draw(paper)
    pd.rounded_rectangle([P, P, P + w, P + h], radius=int(w * 0.035), fill=(250, 249, 244, 255),
                         outline=(220, 218, 208, 255), width=2)
    # 상단 띠
    pd.rounded_rectangle([P, P, P + w, P + int(w * 0.050)], radius=int(w * 0.035), fill=(32, 36, 48, 255))
    pd.rectangle([P, P + int(w * 0.030), P + w, P + int(w * 0.050)], fill=(32, 36, 48, 255))
    y = P + pad_top
    pd.text((P + padx, y), title, font=load_font(fk, fs_title), fill=(20, 20, 24, 255))
    y += int(fs_title * 1.5)
    if sub:
        pd.text((P + padx, y), sub, font=load_font(fb, fs_sub), fill=(120, 120, 128, 255))
        y += int(fs_sub * 1.6)
    pd.line([P + padx, y + int(w * 0.02), P + w - padx, y + int(w * 0.02)], fill=(210, 208, 200, 255), width=2)
    y += int(w * 0.05)
    for r in rows:
        lab, val = str(r.get("label") or ""), str(r.get("value") or "")
        is_bold = bool(r.get("bold"))
        f_row = load_font(fk if is_bold else fb, fs_row)
        col_val = (228, 52, 46, 255) if r.get("red") else hex_rgb(r.get("color") or "#1A1A1E") + (255,)
        pd.text((P + padx, y), lab, font=f_row, fill=(60, 60, 66, 255))
        pd.text((P + w - padx, y), val, font=f_row, fill=col_val, anchor="ra")
        y += lh
    if total_raw:
        if isinstance(total_raw, (list, tuple)) and len(total_raw) >= 2:
            tl, tv = str(total_raw[0]), str(total_raw[1])
        elif isinstance(total_raw, dict):
            tl, tv = str(total_raw.get("label") or ""), str(total_raw.get("value") or "")
        else:
            tl, tv = "", str(total_raw)
        pd.line([P + padx, y + int(w * 0.02), P + w - padx, y + int(w * 0.02)], fill=(32, 36, 48, 255), width=3)
        y += int(w * 0.045)
        ft = load_font(fk, fs_total)
        pd.text((P + padx, y), tl, font=ft, fill=(20, 20, 24, 255))
        pd.text((P + w - padx, y), tv, font=ft, fill=hex_rgb(spec.get("total_color") or "#E4342E") + (255,), anchor="ra")
        y += lh_t
    if foot:
        pd.text((P + w // 2, y), foot, font=load_font(fb, fs_sub), fill=(120, 120, 128, 255), anchor="ma")
    rot = float(spec.get("rotation") if spec.get("rotation") is not None else -2.0)
    if abs(rot) > 0.01:
        paper = paper.rotate(rot, resample=Image.Resampling.BICUBIC, expand=True)
    return _ui_finish(paper, W, H, spec, x_default=0.68, y_default=0.44, slide=0.06)


def _bubble_avatar_color(name: str):
    palette = [(244, 165, 155), (200, 182, 242), (155, 224, 204), (154, 208, 245),
               (245, 223, 144), (242, 182, 208), (246, 195, 154)]
    idx = sum(ord(ch) for ch in str(name)) % len(palette)
    return palette[idx]


def _prep_kakao(spec: dict, ctx: dict):
    """카톡방 목업 — 메시지가 시간 순서대로 하나씩 팝인한다."""
    W, H = ctx["W"], ctx["H"]
    w = max(90, int(W * float(spec.get("w_ratio") or 0.34)))
    padx = int(w * 0.055)
    fb = ctx.get("font_bold") or ctx.get("font_black")
    fk = ctx.get("font_black") or fb
    title = str(spec.get("title") or "카카오톡")
    msgs_raw = spec.get("messages") or spec.get("chats") or []
    fs_title = max(12, int(w * 0.062))
    fs_name = max(9, int(w * 0.036))
    fs_msg = max(11, int(w * 0.046))
    header_h = int(fs_title * 2.6)
    avatar = int(fs_msg * 1.6)
    lh = int(fs_msg * 1.42)
    bpad_x, bpad_y = int(fs_msg * 0.62), int(fs_msg * 0.42)
    max_bubble_w = int(w * 0.66)
    f_name = load_font(fb, fs_name)
    f_msg = load_font(fb, fs_msg)
    f_title = load_font(fk, fs_title)
    gap = int(fs_msg * 0.85)
    name_h = int(fs_name * 1.45)
    # 메시지별 버블 준비 — 헤더 아래부터 쌓는다(첫 버블이 헤더를 덮지 않게)
    items = []
    y = header_h + int(fs_msg * 0.9)
    for i, m in enumerate(msgs_raw):
        if not isinstance(m, dict):
            m = {"text": str(m)}
        who = str(m.get("who") or m.get("side") or "them").strip().lower()
        is_me = who in ("me", "나", "self", "right")
        mname = str(m.get("name") or ("나" if is_me else "상대"))
        text = str(m.get("text") or "")
        lines = _wrap_text(text, f_msg, max_bubble_w - bpad_x * 2, 5)
        tw = max((f_msg.getlength(ln) for ln in lines), default=0)
        bw = max(int(fs_msg * 2.2), int(tw) + bpad_x * 2)
        bh = lh * len(lines) + bpad_y * 2
        bub = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bub)
        fill = (254, 227, 72, 255) if is_me else (255, 255, 255, 255)
        bd.rounded_rectangle([0, 0, bw - 1, bh - 1], radius=int(fs_msg * 0.55), fill=fill)
        for li, ln in enumerate(lines):
            bd.text((bpad_x, bpad_y + li * lh), ln, font=f_msg, fill=(25, 25, 28, 255))
        row_h = bh + (name_h if not is_me else 0)
        at = float(m.get("at") if m.get("at") is not None else (
            float(spec.get("start") or 0.0) + 0.15 + i * float(spec.get("stagger") or 0.55)))
        if is_me:
            bx = w - padx - bw
            by = y
        else:
            bx = padx + avatar + int(fs_msg * 0.45)
            by = y + name_h
        items.append({"is_me": is_me, "name": mname, "bub": bub, "bx": bx, "by": by,
                      "at": at, "row_h": row_h, "row_y": y})
        y += row_h + gap
    total_h = y + int(fs_msg * 0.4)
    start = float(spec.get("start") or 0.0)
    end = float(spec["end"]) if spec.get("end") not in (None, "") else None
    stagger = float(spec.get("stagger") or 0.55)
    xr = float(spec.get("x_ratio") if spec.get("x_ratio") is not None else 0.68)
    yr = float(spec.get("y_ratio") if spec.get("y_ratio") is not None else 0.42)

    def frame(t: float, dur: float):
        if t < start:
            return None
        if end is not None and t > end:
            return None
        vis_n = sum(1 for it in items if t >= it["at"])
        if vis_n <= 0:
            return None
        last = items[vis_n - 1]
        # 마지막으로 보인 항목까지의 높이로 패널이 자란다
        cur_h = header_h + last["row_y"] + last["row_h"] + int(fs_msg * 0.8)
        cur_h = max(header_h + int(fs_msg * 2), min(total_h, cur_h))
        P = max(10, w // 20)
        panel = Image.new("RGBA", (w, cur_h + P * 2), (0, 0, 0, 0))
        sh = Image.new("RGBA", panel.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle([0, P // 3, w, cur_h + P // 3], radius=int(w * 0.045), fill=(0, 0, 0, 110))
        panel = Image.alpha_composite(panel, sh.filter(ImageFilter.GaussianBlur(max(3, P // 2))))
        pd = ImageDraw.Draw(panel)
        pd.rounded_rectangle([0, 0, w - 1, P + cur_h], radius=int(w * 0.045), fill=(178, 199, 217, 255))
        # 헤더
        pd.rounded_rectangle([0, 0, w - 1, P + header_h], radius=int(w * 0.045), fill=(160, 180, 198, 255))
        pd.rectangle([0, P + header_h - int(w * 0.03), w - 1, P + header_h], fill=(160, 180, 198, 255))
        pd.text((w // 2, P + header_h // 2), title, font=f_title, fill=(28, 28, 34, 255), anchor="mm")
        # 뒤로가기 화살표
        ax, ay = padx, P + header_h // 2
        pd.line([(ax + int(fs_title * 0.35), ay - int(fs_title * 0.32)),
                 (ax, ay), (ax + int(fs_title * 0.35), ay + int(fs_title * 0.32))],
                fill=(40, 40, 48, 255), width=max(2, int(fs_title * 0.13)))
        alpha_in = clamp((t - start) / 0.10)
        if end is not None:
            alpha_in *= clamp((end - t) / 0.15)
        for i, it in enumerate(items[:vis_n]):
            dt = t - it["at"]
            p = clamp(dt / 0.24)
            off = int((1.0 - ease_out_cubic(p)) * fs_msg * 0.9)
            a = clamp(dt / 0.10) * alpha_in
            if a <= 0.004:
                continue
            if not it["is_me"]:
                # 아바타 + 이름
                an = it["name"]
                col = _bubble_avatar_color(an)
                ax0, ay0 = padx, P + it["row_y"] + name_h
                pd.ellipse([ax0, ay0, ax0 + avatar, ay0 + avatar], fill=col + (255,))
                pd.text((ax0 + avatar // 2, ay0 + avatar // 2), an[:1], font=f_name,
                        fill=(60, 60, 70, 255), anchor="mm")
                pd.text((it["bx"], P + it["row_y"]), an, font=f_name, fill=(50, 60, 72, 255))
            bub = it["bub"]
            if a < 0.999:
                bub = bub.copy()
                bub.putalpha(bub.getchannel("A").point(lambda v: int(v * a)))
            panel.alpha_composite(bub, (int(it["bx"]), int(P + it["by"] + off)))
        # 등장: 슬라이드 업 + 페이드
        pp = clamp((t - start) / 0.30)
        yy = int(H * yr - panel.height / 2 + (1.0 - ease_out_cubic(pp)) * H * 0.05)
        xx = int(W * xr - panel.width / 2)
        if alpha_in < 0.999:
            panel.putalpha(panel.getchannel("A").point(lambda v: int(v * alpha_in)))
        return panel, xx, yy

    return {"type": "kakao", "kind": "ui", "full_bg": None, "frame": frame, "proc": None,
            "w": w, "h": total_h, "x": int(W * xr - w / 2), "y": int(H * yr - total_h / 2)}


def _prep_chart(spec: dict, ctx: dict):
    """도표 목업 — bars(막대) · flow(흐름 박스) · timeline(타임라인)."""
    W, H = ctx["W"], ctx["H"]
    kind = str(spec.get("kind") or "bars").strip().lower()
    fk = ctx.get("font_black") or ctx.get("font_bold")
    fb = ctx.get("font_bold") or fk
    title = str(spec.get("title") or "")
    sub = str(spec.get("sub") or "")
    items = [it for it in (spec.get("items") or []) if isinstance(it, (dict, list, tuple, str))]
    start = float(spec.get("start") or 0.0)
    end = float(spec["end"]) if spec.get("end") not in (None, "") else None
    stagger = float(spec.get("stagger") or 0.14)
    xr = float(spec.get("x_ratio") if spec.get("x_ratio") is not None else 0.5)
    yr = float(spec.get("y_ratio") if spec.get("y_ratio") is not None else 0.46)
    accent = hex_rgb(spec.get("accent") or "#5B8DEF")
    neg_rgb = hex_rgb(spec.get("neg") or "#E4342E")
    if kind == "flow":
        return _chart_flow(spec, ctx, items, title, sub, start, end, stagger, xr, yr, fk, fb)
    if kind == "timeline":
        return _chart_timeline(spec, ctx, items, title, sub, start, end, stagger, xr, yr, fk, fb, accent)
    # ── bars
    w = max(120, int(W * float(spec.get("w_ratio") or 0.48)))
    padx = int(w * 0.055)
    fs_title = max(12, int(w * 0.040))
    fs_item = max(10, int(w * 0.028))
    fs_val = max(11, int(w * 0.030))
    f_title = load_font(fk, fs_title)
    f_item = load_font(fb, fs_item)
    f_val = load_font(fk, fs_val)
    rows = []
    for it in items:
        if isinstance(it, dict):
            rows.append({"label": str(it.get("label") or ""), "value": float(it.get("value") or 0),
                         "display": str(it.get("display") or it.get("value") or ""),
                         "color": it.get("color")})
        elif isinstance(it, (list, tuple)) and len(it) >= 2:
            v = it[1]
            try:
                fv = float(str(v).replace(",", "").replace("%", ""))
            except ValueError:
                fv = 0.0
            rows.append({"label": str(it[0]), "value": fv, "display": str(v), "color": None})
    vmax = max([abs(r["value"]) for r in rows] + [1.0])
    title_h = int(fs_title * 2.0) if title else 0
    sub_h = int(fs_title * 0.9) if sub else 0
    row_h = int(fs_item * 3.0)
    h = padx * 2 + title_h + sub_h + len(rows) * row_h
    P = int(w * 0.03)
    panel = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle([0, 0, w - 1, h - 1], radius=int(w * 0.025),
                         fill=hex_rgb(spec.get("bg") or "#101B2E") + (235,),
                         outline=hex_rgb(spec.get("border") or "#2E4A7A") + (255,), width=max(2, int(w * 0.004)))
    y = padx
    if title:
        pd.text((padx, y), title, font=f_title, fill=(255, 255, 255, 245))
        y += title_h
    if sub:
        pd.text((padx, y), sub, font=f_item, fill=(160, 180, 210, 230))
        y += sub_h
    bar_x = padx + int(w * 0.27)
    bar_max = w - bar_x - padx - int(w * 0.15)
    bar_h = int(fs_item * 1.25)
    base_key = {"rows": rows, "w": w, "padx": padx, "y0": y, "row_h": row_h, "bar_x": bar_x,
                "bar_max": bar_max, "bar_h": bar_h, "vmax": vmax, "panel": panel, "start": start,
                "stagger": stagger, "accent": accent, "neg_rgb": neg_rgb, "title": title,
                "fs_item": fs_item, "fs_val": fs_val, "font_item": fb, "font_val": fk}

    def frame(t: float, dur: float):
        if t < start:
            return None
        if end is not None and t > end:
            return None
        pp = clamp((t - start) / 0.30)
        alpha_in = clamp((t - start) / 0.10)
        if end is not None:
            alpha_in *= clamp((end - t) / 0.15)
        if alpha_in <= 0.004:
            return None
        img = base_key["panel"].copy()
        pd2 = ImageDraw.Draw(img)
        for i, r in enumerate(rows):
            p = clamp((t - start - 0.10 - i * stagger) / 0.45)
            e = ease_out_cubic(p)
            ry = y + i * row_h
            pd2.text((padx, ry + int(bar_h * 0.55)), r["label"], font=f_item, fill=(225, 232, 245, 235), anchor="la")
            frac = abs(r["value"]) / vmax
            bw = max(2, int(bar_max * frac * e))
            col = hex_rgb(r["color"]) if r.get("color") else (neg_rgb if r["value"] < 0 else accent)
            pd2.rounded_rectangle([bar_x, ry, bar_x + bw, ry + bar_h], radius=max(2, bar_h // 4), fill=col + (245,))
            if e > 0.15:
                a2 = clamp((e - 0.15) / 0.3)
                txt = r["display"]
                coltxt = (255, 255, 255, int(240 * a2)) if r["value"] >= 0 else (255, 120, 110, int(240 * a2))
                pd2.text((bar_x + bw + int(w * 0.012), ry + bar_h // 2), txt, font=f_val, fill=coltxt, anchor="lm")
        img = img.resize(img.size, Image.Resampling.LANCZOS)
        if alpha_in < 0.999:
            img.putalpha(img.getchannel("A").point(lambda v: int(v * alpha_in)))
        xx = int(W * xr - w / 2)
        yy = int(H * yr - h / 2 + (1.0 - ease_out_cubic(pp)) * H * 0.04)
        return img, xx, yy

    return {"type": "chart", "kind": "ui", "full_bg": None, "frame": frame, "proc": None,
            "w": w, "h": h, "x": int(W * xr - w / 2), "y": int(H * yr - h / 2)}


def _chart_flow(spec, ctx, items, title, sub, start, end, stagger, xr, yr, fk, fb):
    """흐름도 — 색 박스 → 화살표 → 색 박스 (참고 프레임 ref04 '내 카드 → 쿠팡 정산')."""
    W, H = ctx["W"], ctx["H"]
    w = max(160, int(W * float(spec.get("w_ratio") or 0.62)))
    padx = int(w * 0.03)
    fs_box = max(12, int(w * 0.036))
    f_box = load_font(fk, fs_box)
    boxes = []
    for it in items:
        if isinstance(it, dict):
            boxes.append({"label": str(it.get("label") or ""), "color": it.get("color") or "#2B6BE8",
                          "text_color": it.get("text_color") or "#FFFFFF",
                          "note": str(it.get("note") or "")})
        else:
            boxes.append({"label": str(it), "color": "#2B6BE8", "text_color": "#FFFFFF", "note": ""})
    n = max(1, len(boxes))
    gap = int(w * 0.055)
    bw = int((w - padx * 2 - gap * (n - 1)) / n)
    bh = int(fs_box * 2.6)
    note_h = int(fs_box * 1.9) if any(b["note"] for b in boxes) else 0
    title_h = int(fs_box * 2.0) if title else 0
    h = title_h + bh + note_h + padx * 2

    def frame(t: float, dur: float):
        if t < start:
            return None
        if end is not None and t > end:
            return None
        alpha_in = clamp((t - start) / 0.10)
        if end is not None:
            alpha_in *= clamp((end - t) / 0.15)
        if alpha_in <= 0.004:
            return None
        P = int(bw * 0.12)
        img = Image.new("RGBA", (w + P * 2, h + P * 2), (0, 0, 0, 0))
        pd = ImageDraw.Draw(img)
        y0 = P + padx
        if title:
            pd.text((P + padx, y0), title, font=f_box, fill=(255, 255, 255, 235))
        y_box = y0 + title_h
        for i, b in enumerate(boxes):
            p = clamp((t - start - 0.08 - i * stagger) / 0.26)
            e = ease_out_back(p)
            x0 = P + padx + i * (bw + gap)
            if p <= 0:
                continue
            a = clamp(p / 0.4)
            # 박스
            bx_draw = x0
            by_draw = y_box
            box_layer = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
            bd = ImageDraw.Draw(box_layer)
            col = hex_rgb(b["color"])
            bd.rounded_rectangle([0, 0, bw - 1, bh - 1], radius=int(bh * 0.22), fill=col + (245,),
                                 outline=(255, 255, 255, 70), width=max(1, bh // 40))
            if b["note"]:
                bd.rounded_rectangle([0, 0, bw - 1, bh - 1], radius=int(bh * 0.22), outline=col + (255,), width=max(2, bh // 26))
                # 아래쪽 작은 라운드 강조
                bd.rounded_rectangle([int(bw * 0.06), int(bh * 0.80), bw - 1 - int(bw * 0.06), bh - 1],
                                     radius=int(bh * 0.2), outline=col + (255,), width=max(2, bh // 26))
            tcol = hex_rgb(b["text_color"])
            pd0 = ImageDraw.Draw(box_layer)
            pd0.text((bw // 2, bh // 2), b["label"], font=f_box, fill=tcol + (255,), anchor="mm")
            if e != 1.0:
                sc = clamp(e, 0.2, 1.25)
                nw2, nh2 = max(2, int(bw * sc)), max(2, int(bh * sc))
                box_layer = box_layer.resize((nw2, nh2), Image.Resampling.BILINEAR)
                bx_draw = x0 + (bw - nw2) // 2
                by_draw = y_box + (bh - nh2) // 2
            if a < 0.999:
                box_layer.putalpha(box_layer.getchannel("A").point(lambda v: int(v * a)))
            img.alpha_composite(box_layer, (bx_draw, by_draw))
            # 화살표
            if i < len(boxes) - 1:
                p2 = clamp((t - start - 0.08 - i * stagger - 0.16) / 0.20)
                if p2 > 0:
                    acol = (220, 230, 245, int(230 * clamp(p2 / 0.5)))
                    ax0 = x0 + bw + int(gap * 0.15)
                    ax1 = x0 + bw + int(gap * 0.85)
                    ay = y_box + bh // 2
                    pd2 = ImageDraw.Draw(img)
                    pd2.line([(ax0, ay), (ax1, ay)], fill=acol, width=max(2, bh // 22))
                    aw = max(4, bh // 9)
                    pd2.polygon([(ax1, ay), (ax1 - aw, ay - aw // 2), (ax1 - aw, ay + aw // 2)], fill=acol)
            if b["note"]:
                pn = clamp((t - start - 0.08 - i * stagger - 0.12) / 0.22)
                if pn > 0:
                    f_note = load_font(fb, max(10, int(fs_box * 0.70)))
                    pd2 = ImageDraw.Draw(img)
                    nt = b["note"]
                    nw_t = int(_textlen(pd2, nt, f_note))
                    n_pad_x, n_pad_y = int(fs_box * 0.42), int(fs_box * 0.18)
                    nx0 = x0 + (bw - nw_t) // 2 - n_pad_x
                    nx1 = x0 + (bw + nw_t) // 2 + n_pad_x
                    ny0 = y_box + bh + int(note_h * 0.16)
                    ny1 = ny0 + fs_box + n_pad_y * 2
                    na = int(240 * clamp(pn / 0.5))
                    pd2.rounded_rectangle([nx0, ny0, nx1, ny1], radius=max(4, int(fs_box * 0.28)),
                                          fill=(12, 20, 36, na), outline=hex_rgb(b["color"]) + (na,),
                                          width=max(2, int(fs_box * 0.08)))
                    pd2.text((x0 + bw // 2, (ny0 + ny1) // 2), nt, font=f_note,
                             fill=(255, 255, 255, na), anchor="mm")
        if alpha_in < 0.999:
            img.putalpha(img.getchannel("A").point(lambda v: int(v * alpha_in)))
        pp = clamp((t - start) / 0.30)
        xx = int(W * xr - img.width / 2)
        yy = int(H * yr - img.height / 2 + (1.0 - ease_out_cubic(pp)) * H * 0.04)
        return img, xx, yy

    return {"type": "chart", "kind": "ui", "full_bg": None, "frame": frame, "proc": None,
            "w": w, "h": h, "x": int(W * xr - w / 2), "y": int(H * yr - h / 2)}


def _chart_timeline(spec, ctx, items, title, sub, start, end, stagger, xr, yr, fk, fb, accent):
    W, H = ctx["W"], ctx["H"]
    w = max(160, int(W * float(spec.get("w_ratio") or 0.60)))
    padx = int(w * 0.06)
    fs_title = max(12, int(w * 0.036))
    fs_item = max(10, int(w * 0.026))
    f_title = load_font(fk, fs_title)
    f_item = load_font(fk, fs_item)
    items2 = []
    for it in items:
        if isinstance(it, dict):
            items2.append({"label": str(it.get("label") or ""), "sub": str(it.get("sub") or it.get("value") or ""),
                           "color": it.get("color") or "#FEE348"})
        elif isinstance(it, (list, tuple)) and len(it) >= 2:
            items2.append({"label": str(it[0]), "sub": str(it[1]), "color": "#FEE348"})
        else:
            items2.append({"label": str(it), "sub": "", "color": "#FEE348"})
    n = max(1, len(items2))
    title_h = int(fs_title * 2.0) if title else 0
    h = padx * 2 + title_h + int(fs_item * 5.0)
    P = int(w * 0.025)
    panel = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle([0, 0, w - 1, h - 1], radius=int(w * 0.025),
                         fill=hex_rgb(spec.get("bg") or "#101B2E") + (235,),
                         outline=hex_rgb(spec.get("border") or "#2E4A7A") + (255,), width=max(2, int(w * 0.004)))
    y = padx
    if title:
        pd.text((padx, y), title, font=f_title, fill=(255, 255, 255, 245))
        y += title_h
    line_y = y + int(fs_item * 1.4)
    x0, x1 = padx + int(w * 0.05), w - padx - int(w * 0.05)

    def frame(t: float, dur: float):
        if t < start:
            return None
        if end is not None and t > end:
            return None
        alpha_in = clamp((t - start) / 0.10)
        if end is not None:
            alpha_in *= clamp((end - t) / 0.15)
        if alpha_in <= 0.004:
            return None
        pp = clamp((t - start) / 0.30)
        img = panel.copy()
        pd2 = ImageDraw.Draw(img)
        # 선이 왼쪽부터 자란다
        prog = ease_out_cubic(clamp((t - start - 0.05) / 0.45))
        pd2.line([(x0, line_y), (x0 + int((x1 - x0) * prog), line_y)], fill=accent + (230,), width=max(2, int(h * 0.012)))
        for i, it in enumerate(items2):
            cx = x0 + int((x1 - x0) * (i / max(1, n - 1))) if n > 1 else (x0 + x1) // 2
            p = clamp((t - start - 0.12 - i * stagger) / 0.24)
            if p <= 0:
                continue
            e = ease_out_back(p)
            r = max(4, int(h * 0.038 * clamp(e, 0.3, 1.2)))
            col = hex_rgb(it["color"])
            pd2.ellipse([cx - r, line_y - r, cx + r, line_y + r], fill=col + (255,),
                        outline=(16, 27, 46, 255), width=max(2, r // 4))
            a = clamp(p / 0.5)
            pd2.text((cx, line_y - r - int(fs_item * 0.4)), it["label"], font=f_item,
                     fill=(230, 238, 250, int(240 * a)), anchor="md")
            if it["sub"]:
                pd2.text((cx, line_y + r + int(fs_item * 0.35)), it["sub"], font=f_item,
                         fill=(254, 227, 72, int(240 * a)), anchor="ma")
        if alpha_in < 0.999:
            img.putalpha(img.getchannel("A").point(lambda v: int(v * alpha_in)))
        xx = int(W * xr - w / 2)
        yy = int(H * yr - h / 2 + (1.0 - ease_out_cubic(pp)) * H * 0.04)
        return img, xx, yy

    return {"type": "chart", "kind": "ui", "full_bg": None, "frame": frame, "proc": None,
            "w": w, "h": h, "x": int(W * xr - w / 2), "y": int(H * yr - h / 2)}


def prepare_ui(spec: dict, ctx: dict) -> Optional[dict]:
    typ = _ui_type(spec)
    if typ in ("phone", "폰", "mobile"):
        return _prep_phone(spec, ctx)
    if typ in ("receipt", "영수증", "bill", "청구서", "고지서"):
        return _prep_receipt(spec, ctx)
    if typ in ("kakao", "kakaotalk", "카톡", "chat"):
        return _prep_kakao(spec, ctx)
    if typ in ("chart", "infographic", "graph", "도표", "인포그래픽"):
        return _prep_chart(spec, ctx)
    return None


def prepare_uis(specs: List[dict], ctx: dict) -> List[dict]:
    out = []
    for k, s in enumerate(specs or []):
        c = dict(ctx)
        c["idx"] = int(ctx.get("idx") or 0) * 10 + k
        u = prepare_ui(s, c)
        if u:
            out.append(u)
    return out


# ════════════════════════════════════════════════════════════════════════════
# v1.3.0 (2026-12-26) — 0원 코드 입 3단(mouth_half) · 코드 눈 깜빡임 (2026-12-25 확정 표준)
#   · mouth_half : mouth_open 패치에서 가장 진한 입 구멍(어두운 연결요소·채움률 최대) bbox +
#                  여백 4px 구간만 premultiplied alpha 로 세로 52% 수직 리샘플(옵션 55%).
#                  턱선·수염·팔자주름·볼 외곽선은 base 픽셀 그대로(전체 패치 압축 금지).
#   · 눈 깜빡임  : 선 두께 max(2.0, round(h*0.10, 1)) · 가로 w*0.36~0.40 · 곡선 진폭 h*0.08~0.10.
#                  눈꺼풀 안쪽(흰자·동공)만 타이트하게 스킨색으로 덮고(fill-holes 눈 연결요소)
#                  아래로 볼록한 곡선 먹선을 그린다 — 눈 주름·안경테·눈썹은 건드리지 않는다.
#   · numpy 없이 Pillow + 표준 라이브러리만 쓴다(태블릿 Termux 호환).
# ════════════════════════════════════════════════════════════════════════════
MOUTH_HALF_SCALE = 0.52            # 입 구멍 세로 52% 수직 리샘플 (기본)
MOUTH_HALF_SCALE_ALT = 0.55        # 필요 시 해당 컷만 55% 옵션
MOUTH_HALF_MARGIN = 4              # 입 구멍 bbox + 여백 4px 구간만 리샘플
MOUTH_HOLE_DARK_MAX = 60           # 입 구멍 = 어두운 연결요소 (lum < 60, alpha >= 128)
MOUTH_HOLE_MIN_PCT = 0.003         # 패치 면적의 0.3% 미만 연결요소는 점·선으로 보고 제외
MOUTH_WAIL_DARK_RATIO = 0.35       # base 입 자리에 이미 이만큼 어둡게 차 있으면 울부짖음(2단)
BLINK_DARK_MAX = 150               # 눈 연결요소 판정 (안티에일리어싱 포함)
BLINK_THICK_RATIO = 0.10           # 선 두께 max(2.0, round(h*0.10, 1)) — 4.0px 하한·h*0.17 금지
BLINK_THICK_MIN = 2.0
BLINK_LEN_RATIO_MIN = 0.36         # 가로 w*0.36 ~ 0.40 (박스 끝 w/2-1.5 금지)
BLINK_LEN_RATIO_MAX = 0.40
BLINK_AMP_RATIO = 0.09             # 곡선 진폭 h*0.08 ~ 0.10 (중앙값 0.09 · 완만하게)
BLINK_AMP_RATIO_MIN = 0.08
BLINK_AMP_RATIO_MAX = 0.10


def _luma_alpha(im: Image.Image) -> Tuple[int, int, bytes, bytes]:
    """RGBA 이미지 → (w, h, lum bytes, alpha bytes)."""
    rgba = im.convert("RGBA")
    return rgba.width, rgba.height, rgba.convert("L").tobytes(), rgba.getchannel("A").tobytes()


def _grid_cc(mask, w: int, h: int, conn: int = 8, min_area: int = 1) -> List[dict]:
    """바이트 마스크(w*h, 1=전경)의 연결요소 → [{area, bbox, fill, pixels}].

    fill = area / bbox 면적(채움률). pixels 는 인덱스(y*w+x) 목록. 순수 파이썬(BFS).
    """
    seen = bytearray(w * h)
    nbr = ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)) if conn == 8 \
        else ((-1, 0), (1, 0), (0, -1), (0, 1))
    out: List[dict] = []
    for i in range(w * h):
        if not mask[i] or seen[i]:
            continue
        stack = [i]
        seen[i] = 1
        px: List[int] = []
        while stack:
            j = stack.pop()
            px.append(j)
            x, y = j % w, j // w
            for dx, dy in nbr:
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h:
                    k = ny * w + nx
                    if mask[k] and not seen[k]:
                        seen[k] = 1
                        stack.append(k)
        if len(px) < min_area:
            continue
        xs = [p % w for p in px]
        ys = [p // w for p in px]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs) + 1, max(ys) + 1
        fill = len(px) / float(max(1, (x1 - x0) * (y1 - y0)))
        out.append({"area": len(px), "bbox": (x0, y0, x1, y1), "fill": round(fill, 4), "pixels": px})
    return out


def _fill_holes(pixels, w: int, h: int) -> bytearray:
    """연결요소(어두운 선) 픽셀 + 그 선이 둘러싼 빈 구멍 = 채운 마스크(fill-holes)."""
    mask = bytearray(w * h)
    for p in pixels:
        mask[p] = 1
    reach = bytearray(w * h)
    dq: List[int] = []
    for i in range(w * h):
        if mask[i]:
            continue
        X, Y = i % w, i // w
        if X == 0 or Y == 0 or X == w - 1 or Y == h - 1:
            reach[i] = 1
            dq.append(i)
    head = 0
    while head < len(dq):
        j = dq[head]
        head += 1
        X, Y = j % w, j // w
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = X + dx, Y + dy
            if 0 <= nx < w and 0 <= ny < h:
                k = ny * w + nx
                if not mask[k] and not reach[k]:
                    reach[k] = 1
                    dq.append(k)
    filled = bytearray(w * h)
    for i in range(w * h):
        if mask[i] or not reach[i]:
            filled[i] = 1
    return filled


def _dilate(mask: bytearray, w: int, h: int, r: int = 1) -> bytearray:
    """마스크를 r px 팽창(안티에일리어싱 테두리까지 타이트하게 덮기)."""
    if r <= 0:
        return mask
    out = bytearray(mask)
    for y in range(h):
        for x in range(w):
            if mask[y * w + x]:
                for dy in range(-r, r + 1):
                    for dx in range(-r, r + 1):
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < w and 0 <= ny < h:
                            out[ny * w + nx] = 1
    return out


def _premul_resize_rows(crop: Image.Image, new_h: int) -> Image.Image:
    """premultiplied alpha 로 세로만 new_h 로 리샘플(가로 유지) — 가장자리 색 번짐 방지."""
    w, h = crop.size
    r, g, b, a = crop.convert("RGBA").split()
    pr = ImageChops.multiply(r, a)
    pg = ImageChops.multiply(g, a)
    pb = ImageChops.multiply(b, a)
    pm = Image.merge("RGBA", (pr, pg, pb, a)).resize((w, max(1, int(new_h))), Image.Resampling.LANCZOS)
    src = pm.load()
    out = Image.new("RGBA", (w, pm.height))
    dst = out.load()
    for y in range(pm.height):
        for x in range(w):
            R, G, B, A = src[x, y]
            if A > 0:
                dst[x, y] = (min(255, int(round(R * 255.0 / A))), min(255, int(round(G * 255.0 / A))),
                             min(255, int(round(B * 255.0 / A))), A)
    return out


def find_mouth_hole(patch: Image.Image) -> Optional[dict]:
    """mouth_open 패치에서 '가장 진한 입 구멍' 연결요소를 찾는다.

    ① lum < 60 & alpha >= 128 (어두운 연결요소) · 면적 >= 패치의 0.3%(점·선 제외)
    ② 가장 큰 연결요소의 25% 이상인 덩어리만 후보(입술·턱선 조각 같은 작은 선 제외)
    ③ 후보 중 채움률(fill = area/bbox) 최대 → 같으면 면적 최대
    """
    w, h, lum, al = _luma_alpha(patch)
    dark = bytearray(1 if (lum[i] < MOUTH_HOLE_DARK_MAX and al[i] >= 128) else 0 for i in range(w * h))
    cs = _grid_cc(dark, w, h, 8, 4)
    min_area = max(8, int(round(w * h * MOUTH_HOLE_MIN_PCT)))
    cs = [c for c in cs if c["area"] >= min_area]
    if not cs:
        return None
    big = max(c["area"] for c in cs)
    cs = [c for c in cs if c["area"] >= max(min_area, int(0.25 * big))]
    cs.sort(key=lambda c: (-c["fill"], -c["area"]))
    return cs[0]


def make_mouth_half(patch: Image.Image, scale: float = MOUTH_HALF_SCALE,
                    margin: int = MOUTH_HALF_MARGIN) -> Optional[dict]:
    """mouth_open 패치 → mouth_half 패치(0원 코드 3단 입).

    입 구멍 bbox + 여백 margin(4px) 구간만 잘라 premultiplied alpha 로 세로 scale(0.52)
    수직 리샘플한다. 전체 패치를 누르지 않는다 — 턱선·수염·팔자주름·볼 외곽선은 base 보존.
    반환: {img, dx, dy, hole_bbox, src_bbox, hole_area, hole_fill, scale, src_h, half_h, margin}
      img 는 (원 구간 폭) × (round(구간 높이 × scale)) RGBA.
      프레임에는 (패치 x + dx, 패치 y + dy) 에 합성한다 — 입 구멍 중심이 그대로 유지된다.
    """
    if patch is None:
        return None
    c = find_mouth_hole(patch)
    if c is None:
        return None
    w, h = patch.size
    x0, y0, x1, y1 = c["bbox"]
    bx0, by0 = max(0, x0 - margin), max(0, y0 - margin)
    bx1, by1 = min(w, x1 + margin), min(h, y1 + margin)
    crop = patch.crop((bx0, by0, bx1, by1)).convert("RGBA")
    ch = crop.height
    nh = max(2, int(round(ch * float(scale))))
    half = _premul_resize_rows(crop, nh)
    dy = by0 + (ch - nh) // 2
    return {"img": half, "dx": int(bx0), "dy": int(dy),
            "hole_bbox": (int(x0), int(y0), int(x1), int(y1)),
            "src_bbox": (int(bx0), int(by0), int(bx1), int(by1)),
            "hole_area": int(c["area"]), "hole_fill": float(c["fill"]),
            "scale": round(float(scale), 3), "src_h": int(ch), "half_h": int(nh), "margin": int(margin)}


def looks_like_wail(base_crop: Image.Image, hole_bbox, hole_area: int,
                    ratio: float = MOUTH_WAIL_DARK_RATIO) -> bool:
    """base 가 이미 입을 크게 벌린 울부짖음 컷인가(opt-in 자동 판정 · mouth_half_auto_wail).

    입 구멍 bbox 안에서 hole_area 의 ratio(0.35) 이상을 차지하면서 **높이도 입 구멍의 60% 이상**인
    어두운 연결요소가 있으면 True(2단 · half=base). 다문 입선처럼 얇은 선은 False.
    base_crop 은 mouth 패치와 같은 좌표계(패치 크기)의 base 이미지 조각.
    """
    try:
        w, h, lum, al = _luma_alpha(base_crop)
        dark = bytearray(1 if (lum[i] < MOUTH_HOLE_DARK_MAX and al[i] >= 128) else 0 for i in range(w * h))
        cs = _grid_cc(dark, w, h, 8, 4)
        x0, y0, x1, y1 = [int(v) for v in hole_bbox]
        hh = max(1, y1 - y0)
        for c in cs:
            bx0, by0, bx1, by1 = c["bbox"]
            ix0, iy0 = max(x0, bx0), max(y0, by0)
            ix1, iy1 = min(x1, bx1), min(y1, by1)
            if ix1 <= ix0 or iy1 <= iy0:
                continue
            overlap = (ix1 - ix0) * (iy1 - iy0)
            if overlap < 0.6 * (bx1 - bx0) * (by1 - by0):
                continue
            if c["area"] >= ratio * hole_area and (by1 - by0) >= 0.6 * hh:
                return True
        return False
    except Exception:  # noqa: BLE001
        return False


def blink_line_thickness(h_box: float) -> float:
    """눈 깜빡임 선 두께 — max(2.0, round(h*0.10, 1)) (4.0px 하한·h*0.17 금지)."""
    return max(BLINK_THICK_MIN, round(float(h_box) * BLINK_THICK_RATIO, 1))


def blink_line_length(w_box: float, eye_w: Optional[float] = None,
                      ratio: Optional[float] = None) -> float:
    """눈 깜빡임 가로 길이 — w*0.36~0.40 (박스 끝 w/2-1.5 금지). 눈 폭이 있으면 그 안에서 맞춘다."""
    w = float(w_box)
    lo, hi = w * BLINK_LEN_RATIO_MIN, w * BLINK_LEN_RATIO_MAX
    if ratio is not None:
        return max(lo, min(hi, w * float(ratio)))
    if eye_w is None:
        return round(w * 0.38, 2)
    return round(max(lo, min(hi, float(eye_w))), 2)


def blink_curve_amplitude(h_box: float) -> float:
    """눈 깜빡임 곡선 진폭 — h*0.08~0.10 사이(0.09) 완만하게."""
    return round(float(h_box) * BLINK_AMP_RATIO, 1)


def detect_eyes_in_box(crop: Image.Image, dark_max: int = BLINK_DARK_MAX) -> List[dict]:
    """눈 상자 안에서 '눈' 연결요소(어두운 눈 테두리+동공 덩어리)를 찾는다 — 최대 2개.

    조건: lum < dark_max (150) · 상자 가장자리에 닿지 않음(안경테·머리칼 제외) ·
          채움률 >= 0.40 (주름·눈썹 선 제외) · 폭 0.08~0.60 w · 높이 0.12~0.95 h.
    """
    w, h, lum, al = _luma_alpha(crop)
    dark = bytearray(1 if (lum[i] < dark_max and al[i] >= 128) else 0 for i in range(w * h))
    cs = _grid_cc(dark, w, h, 8, 4)
    eyes: List[dict] = []
    for c in cs:
        x0, y0, x1, y1 = c["bbox"]
        bw, bh = x1 - x0, y1 - y0
        if x0 == 0 or y0 == 0 or x1 == w or y1 == h:
            continue
        if c["fill"] < 0.40:
            continue
        if bw < 0.08 * w or bw > 0.60 * w:
            continue
        if bh < 0.12 * h or bh > 0.95 * h:
            continue
        eyes.append(c)
    eyes.sort(key=lambda c: -c["area"])
    return eyes[:2]


# ── 코드 눈 깜빡임 v2 (2026-12-27 · 사용자 승인 샘플 이식) ──────────────────────
# 반감음(half) 상태 없음 — 열림(원본) ↔ 감음 2단 하드 스냅만 만든다.
BLINK_V2_SS = 4                    # 4x 초해상 스탬핑 → LANCZOS 다운샘플 AA
BLINK_V2_AA_STEPS = 3              # 눈 테두리 안티에일리어싱 회색 테두리 흡수 단계
BLINK_V2_AA_THRESH = 248           # AA 흡수 정지 기준(lum>=248 = 맑은 피부)
BLINK_V2_FEATHER_THRESH = 200      # 1px 페더 여백 — 먹선(lum<200)은 절대 넘지 않는다
BLINK_V2_CORE_LUM = 60             # 잉크색 표본 — 눈 테두리 가장 진한 코어
BLINK_V2_LID_DARK = 100            # 꺼풀 선 굵기 실측 기준
BLINK_V2_SKIN_LUM = 235            # 피부색 표본
BLINK_V2_LIFT_RATIO = 0.08         # 아래 꺼풀 곡선 위로 띄우는 높이(eh*0.08 · 0.6~1.6px)
BLINK_V2_ARCH_DEFAULT = 0.55       # 뚜껑 중앙 아치 보강(px)
BLINK_V2_STATE_MODEL = "hard_snap_2state"


def _blink_grow_over_aa(mask: bytearray, lum: bytes, w: int, h: int,
                        steps: int = BLINK_V2_AA_STEPS,
                        thresh: int = BLINK_V2_AA_THRESH) -> bytearray:
    """눈 테두리(fill-holes)에 붙어 있는 안티에일리어싱 회색 테두리만 흡수한다.

    흰 피부(lum>=thresh)에서 멈추므로 눈 밑 주름선까지 번지지 않는다.
    """
    cur = bytearray(mask)
    for _ in range(steps):
        nxt = bytearray(cur)
        changed = False
        for i in range(w * h):
            if cur[i] or lum[i] >= thresh:
                continue
            x, y = i % w, i // w
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h and cur[ny * w + nx]:
                    nxt[i] = 1
                    changed = True
                    break
        cur = nxt
        if not changed:
            break
    return cur


def _blink_fit_quadratic(pts: List[Tuple[float, float]]) -> Tuple[float, float, float]:
    """(x, y) 점들에 y = a*u^2 + b*u + c (u = x - cx, cx = 적합 점들의 중심) 최소제곱 적합."""
    n = len(pts)
    xs = [p[0] for p in pts]
    cx = (min(xs) + max(xs)) / 2.0
    Suu = Suuu = Suuuu = Su = Sy = Suy = Suuy = 0.0
    for x, y in pts:
        u = x - cx
        u2 = u * u
        Su += u
        Suu += u2
        Suuu += u2 * u
        Suuuu += u2 * u2
        Sy += y
        Suy += u * y
        Suuy += u2 * y
    # 3x3 정규방정식
    A = [[Suuuu, Suuu, Suu], [Suuu, Suu, Su], [Suu, Su, float(n)]]
    B = [Suuy, Suy, Sy]
    M = [A[i][:] + [B[i]] for i in range(3)]
    for c in range(3):
        p = max(range(c, 3), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        if abs(M[c][c]) < 1e-12:
            continue
        for r in range(3):
            if r != c:
                f = M[r][c] / M[c][c]
                for k in range(c, 4):
                    M[r][k] -= f * M[c][k]
    sol = [M[i][3] / M[i][i] if abs(M[i][i]) > 1e-12 else 0.0 for i in range(3)]
    a, b, c0 = sol
    return a, b, c0


def _blink_ink_and_skin(crop: Image.Image, eye: dict, eye_mask: bytearray, w: int, h: int,
                        skin_override: Optional[Tuple[int, int, int]] = None,
                        thick_override: Optional[float] = None
                        ) -> Tuple[Tuple[int, int, int], Tuple[int, int, int], float]:
    """눈 하나의 잉크색·피부색·꺼풀 선 굵기를 원본 픽셀에서 실측한다.

    · 잉크색 — 눈 연결요소 안 가장 진한 코어(lum<60)의 중앙값(순검정 고정 아님)
    · 피부색 — 눈 주변 10px 띠의 밝은 픽셀(lum>=235) 중앙값
    · 선 굵기 — 각 열의 위·아래 가장자리 런 길이(lum<100)의 중앙값
    """
    rgba = crop.convert("RGBA")
    px = rgba.load()
    lum = rgba.convert("L").tobytes()
    x0, y0, x1, y1 = eye["bbox"]
    core = []
    for p in eye["pixels"]:
        if lum[p] < BLINK_V2_CORE_LUM:
            core.append(px[p % w, p // w][:3])
    if not core:
        core = [px[p % w, p // w][:3] for p in eye["pixels"]]
    core.sort(key=lambda c: c[0] + c[1] + c[2])
    ink = tuple(core[len(core) // 2][:3])
    if skin_override is not None:
        skin = (int(skin_override[0]), int(skin_override[1]), int(skin_override[2]))
    else:
        skin_px = []
        for yy in range(max(0, y0 - 10), min(h, y1 + 10)):
            for xx in range(max(0, x0 - 10), min(w, x1 + 10)):
                i = yy * w + xx
                if eye_mask[i]:
                    continue
                if lum[i] >= BLINK_V2_SKIN_LUM:
                    skin_px.append(px[xx, yy][:3])
        if skin_px:
            skin_px.sort(key=lambda c: c[0] + c[1] + c[2])
            skin = tuple(skin_px[len(skin_px) // 2][:3])
        else:
            skin = (255, 255, 255)
    if thick_override is not None:
        thick = float(thick_override)
    else:
        eh = y1 - y0
        hi = max(3.0, eh * 0.40)
        runs: List[int] = []
        for xx in range(x0, x1):
            ys = [yy for yy in range(y0, y1) if lum[yy * w + xx] < BLINK_V2_LID_DARK]
            if not ys:
                continue
            for yy in (min(ys), max(ys)):
                a = yy
                while a - 1 >= y0 and lum[(a - 1) * w + xx] < BLINK_V2_LID_DARK:
                    a -= 1
                b = yy
                while b + 1 < y1 and lum[(b + 1) * w + xx] < BLINK_V2_LID_DARK:
                    b += 1
                rlen = b - a + 1
                if 2 <= rlen <= hi:
                    runs.append(rlen)
        if runs:
            runs.sort()
            thick = float(runs[len(runs) // 2])
        else:
            thick = 2.5
        thick = max(1.8, min(max(2.2, eh * 0.28), thick))
    return ink, skin, thick


def make_code_blink(crop: Image.Image, w_box: Optional[int] = None, h_box: Optional[int] = None,
                    skin: Optional[Tuple[int, int, int]] = None,
                    thickness: Optional[float] = None, amplitude: Optional[float] = None,
                    length_ratio: Optional[float] = None,
                    supersample: Optional[int] = None) -> Optional[dict]:
    """눈 상자(base 이미지 조각) → 코드 눈 깜빡임 v2 '감은 눈' 패치 RGBA (2단 하드 스냅).

    v2 (2026-12-27 · 사용자 승인 샘플 이식) — 반감음(half) 상태는 만들지 않는다.
      열림(원본) ↔ 감음 2단 하드 스냅만.
    · 덮개 — 눈 연결요소(fill-holes)+AA 테두리만 타이트하게 피부색으로 덮는다(눈밑 주름·눈썹 보존).
    · 감은 선 — 그 눈의 실제 아래 눈꺼풀 윤곽에 2차 곡선을 적합하고, 실측 눈 폭(ew) 그대로
      실측 꺼풀 굵기로 그린다(눈 밖 피부로 삐져나오지 않음 · 박스 비율 고정값 아님).
    · 잉크색은 원본 눈 테두리 코어 픽셀 중앙값(순검정 고정 아님) · 굵기는 원본 아래 꺼풀 런 실측.
    · 4x 초해상 스탬핑(가운데 굵고 끝은 가는 필압 + 미세 흔들림) → LANCZOS 다운샘플 AA.
    하위 호환: 반환의 "half" 는 "closed" 와 같은 패치(별칭)이고 metrics["half"] 는 False.
      옵션 skin · thickness · amplitude · length_ratio 는 선택 덮어쓰기로 계속 받는다
      (skin=덮개·선 색 고정, thickness=선 굵기 px 고정, amplitude=중앙 아치 px,
       length_ratio=눈 폭 대비 선 길이 배율 0.3~1.0).
    반환: {"closed": Image, "half": Image(=closed), "metrics": {...}, "per_eye": [...]} · 눈을 못 찾으면 None.
    """
    if crop is None:
        return None
    crop = crop.convert("RGBA")
    w, h = crop.size
    wb = int(w_box or w)
    hb = int(h_box or h)
    eyes = detect_eyes_in_box(crop)
    if not eyes:
        return None
    SS = int(supersample) if supersample else BLINK_V2_SS
    SS = max(1, min(8, SS))
    arch_h = float(amplitude) if amplitude is not None else BLINK_V2_ARCH_DEFAULT
    lum = crop.convert("L").tobytes()
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    per_eye: List[dict] = []
    for ei, eye in enumerate(eyes):
        x0, y0, x1, y1 = eye["bbox"]
        ew, eh = x1 - x0, y1 - y0
        cx = (x0 + x1) / 2.0
        # ---- 덮개 마스크: 눈 연결요소(fill-holes) + AA 테두리만 ----
        fh = _dilate(_fill_holes(eye["pixels"], w, h), w, h, 1)
        mask = _blink_grow_over_aa(fh, lum, w, h, steps=BLINK_V2_AA_STEPS, thresh=BLINK_V2_AA_THRESH)
        # 페더 여백 1px — 단, 주변의 다른 먹선(눈밑 주름·눈썹)은 절대 먹지 않는다(lum>=200 인 픽셀만)
        grown = bytearray(mask)
        for i in range(w * h):
            if not mask[i]:
                continue
            x, y = i % w, i // w
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h:
                    j = ny * w + nx
                    if not grown[j] and lum[j] >= BLINK_V2_FEATHER_THRESH:
                        grown[j] = 1
        mask = grown
        ink, sk, thick = _blink_ink_and_skin(crop, eye, mask, w, h,
                                             skin_override=skin, thick_override=thickness)
        # ---- 아래 눈꺼풀 윤곽(각 열의 가장 아래 eye 픽셀)에 2차 곡선 적합 ----
        bottom: Dict[int, float] = {}
        for p in eye["pixels"]:
            X, Y = p % w, p // w
            if Y > bottom.get(X, -1):
                bottom[X] = Y
        pts = [(x + 0.5, bottom[x] + 0.5) for x in range(x0 + 1, x1 - 1) if x in bottom]
        # 중앙 80% 열만 곡선 적합에 사용(꼭짓점 근처 제외 → 안정적)
        if len(pts) >= 5:
            k = max(1, len(pts) // 10)
            fit_pts = pts[k:-k]
        else:
            fit_pts = pts
        a, b, c0 = _blink_fit_quadratic(fit_pts) if len(fit_pts) >= 3 else (0.0, 0.0, y1 - 1.0)
        # ---- 감은 눈 선: 실제 눈 폭 그대로, 아래 눈꺼풀 곡선을 살짝 들어올림 ----
        lift = max(0.6, min(1.6, eh * BLINK_V2_LIFT_RATIO))
        T = float(thick)
        if length_ratio is not None:
            L = float(ew) * max(0.3, min(1.0, float(length_ratio)))
            xa, xb = cx - L / 2.0, cx + L / 2.0
            L = xb - xa
        else:
            L = float(ew)
            xa, xb = x0 + 0.1, x1 - 0.1

        # 초해상도 레이어(알파 = 잉크 커버리지)
        big = Image.new("L", (w * SS, h * SS), 0)
        dr = ImageDraw.Draw(big)
        N = max(240, int(SS * L * 3))
        # 미세한 손그림 흔들림(저주파, 위상은 눈마다 다름)
        ph1 = 0.9 + ei * 2.17
        ph2 = 2.3 + ei * 1.31
        for k in range(N + 1):
            t = k / N
            x = xa + (xb - xa) * t
            u = x - cx
            y_lid = a * u * u + b * u + c0
            arch = arch_h * (math.sin(math.pi * t) ** 1.2)
            wob = 0.30 * math.sin(math.pi * t) * math.sin(4.1 * math.pi * t + ph1) \
                  + 0.14 * math.sin(math.pi * t) * math.sin(9.7 * math.pi * t + ph2)
            y = y_lid - lift + arch + wob
            # 필압 프로파일: 가운데 최대, 끝은 ~48%로 가늘게
            pressure = 0.48 + 0.52 * (math.sin(math.pi * t) ** 0.5)
            pressure *= 1.0 + 0.07 * math.sin(6.3 * math.pi * t + ph2 + 0.7)
            r = max(0.55, (T / 2.0) * pressure)
            dr.ellipse((x * SS - r * SS, y * SS - r * SS, x * SS + r * SS, y * SS + r * SS),
                       fill=255)
        alpha_small = big.resize((w, h), Image.Resampling.LANCZOS)
        # 원본 컷의 부드러운 AA 느낌에 맞춘 아주 약한 블러
        alpha_small = alpha_small.filter(ImageFilter.GaussianBlur(0.35))
        # ---- 합성: 피부 덮개(가장자리 페더) → 그 위에 잉크 선 ----
        m_img = Image.frombytes("L", (w, h), bytes(255 if v else 0 for v in mask))
        m_img = m_img.filter(ImageFilter.GaussianBlur(0.55))
        skin_layer = Image.new("RGBA", (w, h), (int(sk[0]), int(sk[1]), int(sk[2]), 0))
        skin_layer.putalpha(m_img)
        ink_layer = Image.new("RGBA", (w, h), (int(ink[0]), int(ink[1]), int(ink[2]), 0))
        ink_layer.putalpha(alpha_small)
        layer = Image.alpha_composite(layer, skin_layer)
        layer = Image.alpha_composite(layer, ink_layer)
        per_eye.append({
            "eye_bbox": [x0, y0, x1, y1], "eye_w": ew, "eye_h": eh,
            "ink": list(ink), "skin": list(sk), "thickness": round(T, 2),
            "lift": round(lift, 2), "line_len": round(xb - xa, 1),
            "bottom_y0": round(c0, 2), "bottom_a": round(a, 5), "bottom_b": round(b, 4),
        })
    thicks = sorted(pe["thickness"] for pe in per_eye)
    thick_med = thicks[len(thicks) // 2] if thicks else 0.0
    metrics = {
        "version": "v2", "state_model": BLINK_V2_STATE_MODEL,
        "two_state": True, "half": False, "half_frames": 0,
        "supersample": SS,
        "eyes": [list(e["bbox"]) for e in eyes],
        "thickness": round(float(thick_med), 2),
        "thicknesses": [pe["thickness"] for pe in per_eye],
        "lengths": [pe["line_len"] for pe in per_eye],
        "amplitude": round(arch_h, 2),
        "ink": [pe["ink"] for pe in per_eye],
        "skin": [pe["skin"] for pe in per_eye],
        "lift": [pe["lift"] for pe in per_eye],
        "per_eye": per_eye,
        "box": [wb, hb], "box_ratio": [round(wb / max(1, w), 4), round(hb / max(1, h), 4)],
    }
    return {"closed": layer, "half": layer, "metrics": metrics, "per_eye": per_eye}
