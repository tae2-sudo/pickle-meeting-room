#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2인 리미티드 애니메이션 롱폼 전용 렌더러 v1.2.0 — render_duo_anime.py

『엑스의 고백』용 render_longform.py(v1.11.0)와 완전히 분리된 신규 전용 엔진.
초경량 0원 코드 2D 조립(AI 24fps 풀애니 금지) — 레퍼런스 「준호 말로는」 실측 기법 반영.

    python3 render_duo_anime.py job.json            # 렌더 (OUT_DIR=... 또는 --out DIR)
    python3 render_duo_anime.py job.json --qc-only  # 기존 산출물로 QC만 재실행
    python3 render_duo_anime.py --selftest          # 7기능 + v1.1.x/v1.2.0 개선 단위·통합 셀프테스트

v1.2.0 변경 (레퍼런스 「준호 말로는」 분석 기반 9종 · v1.1.0 작업 100% 호환 · render_longform.py 무수정)
  1. hud mode "async_balance" — 대사·자막과 독립적인 미니 잔고/증감 바(실시간 잔고 카운트다운 + "-92,500원" 델타 배지)
  2. montage_burst — 2~3초 급속 컷 몽타주 + 수직 숫자 낙하 프리셋 헬퍼(preset: number_drop/rapid_cut/vertical_drop)
  3. split_screen — 2인 세로 분할 화면 합성(좌/우 플레이트·크롭·포커스 + 구분선 색/굵기)
  4. thought_cloud — 흰 테두리 둥근 생각/기억 구름 버블(팝 ease-in/out 애니메이션 + 내부 이미지 + 라벨)
  5. color_mood — 장면별 색온도/무드 틴트(warm / neon / cold_blue / desaturate, 기본 none)
  6. outro_cutout — 블랙아웃 페이드(0.6~1.9s 설정) 뒤 순수 검정 배경 + 중앙 얼굴 컷아웃
  7. dramatic_hold / silence_drop — 장면 opt-in 플래그: 정지 구간 ≥3~5s QC 실패 및 의도적 0.6~2.8s 무음 허용
  8. speech_sync protect_breath(약한 웃음·한숨·탄식 보호: 완화 임계값 + 여유 패드) / overlap_offset(음수 초: 2인 대사 자연 중첩)
  9. sub_style "cinema_bar" — 얇은 전폭 반투명 검정 바 + 또렷한 1줄 흰 고딕 자막(미지정 시 기존 gradient 기본)

v1.1.0 변경 (EP01 S0~S1 v2 피드백 반영 · render_longform.py 는 무수정)
  A. speech_sync — 대사 오디오의 실제 발화(RMS) 시작·끝만 잘라 배치하고 자막·립싱크를 발화에 1:1 정렬
     (앞뒤 무음 제거 → 자막이 발화보다 먼저/늦게 뜨지 않음)
  B. lip_sync — 패치 외곽 알파 페더(lip_feather px) + 주변 피부색 매칭(lip_skin_match) + 카메라 추적
     (floating rectangle / band-aid 테두리 구조적으로 제거, zoom/pan 중에도 입 위치 고정)
  C. 자막 레이아웃 — sub_bottom_margin(모바일 여백) · 화자 라벨을 자막 줄 바로 위 가운데 정렬
  D. HUD 임팩트 — hud_scale(기본 1.18)·굵은 HUD 폰트(Pretendard ExtraBold 우선)·외곽선 7px·배지 대비 강화
  E. receipt 팝업 빈 값('-') 자동 경고·보정(총 결제 금액 기준)

필수 7기능
  1. 캐릭터·소품 2D 트윈 슬라이드 (layers: from→to, dur, easing, bounce, bob)
  2. 핵심 동작 2~3장 키프레임 스왑 (pose_frames: imgs[], frame_dur 0.2~0.3s, seq)
  3. 실시간 코드 UI / 숫자 HUD (hud: counter/slot/text) · 카톡/문자/영수증 popups(avoid_boxes)
  4. 빠른 컷 전환 리듬 (camera keys + punch_at + 자동 push, 3~5초 정지 구간 0건 자동 검사)
  5. 실제 발화 타임스탬프 자막·립싱크 (대사별 개별 오디오 1:1, sub_cues 병합 금지,
     흰 글씨 + 검정 외곽선 + 미세 그림자 + 하단 14% 암부 그라데이션)
  6. 멀티 BGM 구간 전환 (bgm_segments: track/start/end/volume_db/fade_in/fade_out, 덕킹)
  7. 고정 마스터 일관성 (char 기본 "none" — builtin 캐릭터 자동 합성 없음)

출력: OUT_DIR/longform_final.mp4 (1280x720@24 H.264 + AAC 48k, -14.0 LUFS)
      OUT_DIR/duo_manifest.json · qc_report.json · frame_sheet.jpg · thumb.png
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

VERSION = "1.2.0"
SERVICE = "duo-anime"

# ────────────────────────────── 로깅·유틸 ──────────────────────────────

def log(msg: str) -> None:
    print(msg, flush=True)


def pct(n: int) -> None:
    # 서버(_progress)가 "[longform]" 줄의 pct= 를 읽는다 — 같은 형식으로 진행률을 보낸다.
    log(f"[longform] pct={max(0, min(99, int(n)))}")


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def run(cmd, **kw):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)


def ffprobe_duration(path: str) -> float:
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)])
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe 실패: {path}: {r.stderr.decode('utf-8', 'replace')[:300]}")
    return float(r.stdout.decode().strip())


def decode_audio(path: str, sr: int = 48000, start: float | None = None, dur: float | None = None,
                 loop: bool = False) -> np.ndarray:
    """ffmpeg 로 48k stereo float32 배열(n,2)로 디코드."""
    cmd = ["ffmpeg", "-v", "error"]
    if loop:
        cmd += ["-stream_loop", "-1"]
    if start is not None:
        cmd += ["-ss", f"{max(0.0, float(start)):.4f}"]
    cmd += ["-i", str(path)]
    if dur is not None:
        cmd += ["-t", f"{float(dur):.4f}"]
    cmd += ["-vn", "-ac", "2", "-ar", str(sr), "-f", "f32le", "pipe:1"]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        raise RuntimeError(f"오디오 디코드 실패: {path}: {r.stderr.decode('utf-8', 'replace')[:300]}")
    a = np.frombuffer(r.stdout, dtype=np.float32)
    if a.size == 0:
        return np.zeros((0, 2), np.float32)
    a = a[: (a.size // 2) * 2].reshape(-1, 2).copy()
    return a


def write_wav(path: str, data: np.ndarray, sr: int = 48000) -> None:
    """float32 (n,2) [-1..1] → 16bit PCM wav."""
    d = np.clip(data, -1.0, 1.0)
    pcm = (d * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def resolve_path(p: str | None, assets_root: Path | None) -> str | None:
    if not p:
        return None
    p = str(p).strip()
    if p.startswith("~"):
        p = os.path.expanduser(p)
    pp = Path(p)
    if pp.is_absolute():
        return str(pp)
    if assets_root is not None:
        cand = (Path(assets_root) / p)
        if cand.exists():
            return str(cand)
        return str(cand)
    return str(pp)


# ────────────────────────────── 이징 ──────────────────────────────

def _ease_out_bounce(u: float) -> float:
    n1, d1 = 7.5625, 2.75
    if u < 1 / d1:
        return n1 * u * u
    if u < 2 / d1:
        u -= 1.5 / d1
        return n1 * u * u + 0.75
    if u < 2.5 / d1:
        u -= 2.25 / d1
        return n1 * u * u + 0.9375
    u -= 2.625 / d1
    return n1 * u * u + 0.984375


def ease(name: str | None, u: float) -> float:
    u = clamp(float(u), 0.0, 1.0)
    n = (name or "linear").strip().lower()
    if n in ("linear", "none", ""):
        return u
    if n in ("ease_in", "ease-in", "in", "quad_in"):
        return u * u
    if n in ("ease_out", "ease-out", "out", "quad_out"):
        return 1.0 - (1.0 - u) ** 2
    if n in ("ease_in_out", "ease-in-out", "inout"):
        return 2 * u * u if u < 0.5 else 1 - ((-2 * u + 2) ** 2) / 2
    if n in ("ease_out_cubic", "ease-out-cubic"):
        return 1.0 - (1.0 - u) ** 3
    if n in ("ease_in_cubic",):
        return u ** 3
    if n in ("back_out", "ease_out_back", "overshoot"):
        c1 = 1.70158
        c3 = c1 + 1
        return 1 + c3 * (u - 1) ** 3 + c1 * (u - 1) ** 2
    if n in ("bounce", "ease_out_bounce"):
        return _ease_out_bounce(u)
    return u


# ────────────────────────────── 폰트 ──────────────────────────────

_FONT_CACHE: dict = {}


def _font_candidates(job: dict) -> list[str]:
    cands = []
    if job.get("sub_font"):
        cands.append(str(job["sub_font"]))
    if job.get("font"):
        cands.append(str(job["font"]))
    home = os.path.expanduser("~")
    cands += [
        "/system/fonts/NotoSansCJK-Regular.ttc",
        "/system/fonts/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
        "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf",
        f"{home}/tablet-render/engine/fonts/Pretendard-Bold.otf",
        f"{home}/tablet-render/engine/fonts/Pretendard-SemiBold.otf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf",
    ]
    return cands


def resolve_font(job: dict) -> tuple[str, int]:
    """Noto Sans CJK KR(또는 시스템 한글 폰트) 경로와 ttc 인덱스를 찾는다."""
    if _FONT_CACHE.get("resolved"):
        return _FONT_CACHE["resolved"]
    for c in _font_candidates(job):
        c = os.path.expanduser(str(c))
        if not c or not os.path.exists(c):
            continue
        idx = 0
        try:
            if c.lower().endswith(".ttc"):
                best = 0
                for i in range(0, 12):
                    try:
                        f = ImageFont.truetype(c, 32, index=i)
                        fam = " ".join(f.getname())
                        if "KR" in fam or "Korean" in fam:
                            best = i
                            break
                    except Exception:
                        break
                idx = best
            f = ImageFont.truetype(c, 32, index=idx)
            _ = f.getmask("한")  # 한글 글리프 확인
            _FONT_CACHE["resolved"] = (c, idx)
            return c, idx
        except Exception:
            continue
    raise RuntimeError("한글 폰트를 찾지 못했습니다 (Noto Sans CJK KR / Pretendard 없음)")


def get_font(job: dict, size: int, kind: str = "sub") -> ImageFont.FreeTypeFont:
    if kind == "hud":
        path, idx = resolve_hud_font(job)
    else:
        path, idx = resolve_font(job)
    key = ("font", kind, path, idx, int(size))
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(path, int(size), index=idx)
    return _FONT_CACHE[key]


def _hud_font_candidates(job: dict) -> list[str]:
    cands = []
    if job.get("hud_font"):
        cands.append(str(job["hud_font"]))
    home = os.path.expanduser("~")
    cands += [
        f"{home}/tablet-render/engine/fonts/Pretendard-ExtraBold.otf",
        f"{home}/tablet-render/engine/fonts/Pretendard-Black.otf",
        f"{home}/tablet-render/engine/fonts/Pretendard-Bold.otf",
        "/workspace/.cache/tb/render/fonts/Pretendard-Bold.otf",
        "/system/fonts/NotoSansCJK-Bold.ttc",
    ]
    return cands


def resolve_hud_font(job: dict) -> tuple[str, int]:
    """HUD 전용 굵은 폰트(있으면 Pretendard ExtraBold/Bold) — 없으면 자막 폰트로 폴백."""
    if _FONT_CACHE.get("hud_resolved"):
        return _FONT_CACHE["hud_resolved"]
    for c in _hud_font_candidates(job):
        c = os.path.expanduser(str(c))
        if not c or not os.path.exists(c):
            continue
        try:
            f = ImageFont.truetype(c, 32)
            _ = f.getmask("한")
            _FONT_CACHE["hud_resolved"] = (c, 0)
            return c, 0
        except Exception:  # noqa: BLE001
            continue
    _FONT_CACHE["hud_resolved"] = resolve_font(job)
    return _FONT_CACHE["hud_resolved"]


# ────────────────────────────── v1.2.0: 색무드·몽타주·생각구름·분할화면·아웃트로·QC 허용 ──────────

COLOR_MOODS = ("none", "warm", "neon", "cold_blue", "desaturate")
SILENCE_MIN_S = 0.6
SILENCE_MAX_S = 2.8

# montage_burst 프리셋 — 2~3초 급속 컷 + 수직 숫자 낙하
MONTAGE_PRESETS = {
    "number_drop": {
        "cuts": 8, "cut_dur": 0.3,
        "counter_from": 1250000, "counter_to": 0, "counter_suffix": "원",
        "counter_label": "잔고", "counter_color": "#FFD400", "counter_font_size": 58,
        "counter_follow_cuts": False, "easing": "linear",
        "flash": 0.05, "shake": 8,
    },
    "rapid_cut": {"cuts": 8, "cut_dur": 0.3, "flash": 0.04, "shake": 6},
    "vertical_drop": {
        "cuts": 6, "cut_dur": 0.35,
        "counter_from": 100, "counter_to": 1, "counter_suffix": "%",
        "counter_label": "잔존", "counter_color": "#FF5252", "counter_font_size": 60,
        "counter_follow_cuts": True, "flash": 0.06, "shake": 10,
    },
}


def resolve_montage_burst(spec) -> dict:
    """montage_burst 스펙(프리셋 이름/딕셔너리)을 기본값이 채워진 딕셔너리로 정규화한다."""
    if isinstance(spec, str):
        spec = {"preset": spec}
    if not isinstance(spec, dict):
        raise ValueError("montage_burst 스펙은 문자열 또는 객체여야 합니다")
    sp = dict(spec)
    out: dict = {"at": 0.0, "flash": 0.05, "shake": 0.0, "plates": [], "counter_follow_cuts": False}
    preset = str(sp.get("preset") or "").strip().lower()
    if preset:
        if preset not in MONTAGE_PRESETS:
            raise ValueError(f"알 수 없는 montage_burst preset '{preset}' (허용: {', '.join(MONTAGE_PRESETS)})")
        out.update(MONTAGE_PRESETS[preset])
        out["preset"] = preset
    out.update(sp)
    out["at"] = float(out.get("at", 0.0) or 0.0)
    # 길이/컷 수 정합: dur 미지정 → cuts*cut_dur, dur 지정 → cut_dur = dur/cuts
    if sp.get("dur") is None and out.get("dur") is None:
        cuts = max(1, int(out.get("cuts", 8)))
        cd = max(0.02, float(out.get("cut_dur", 0.3)))
        out["dur"] = round(cuts * cd, 4)
    else:
        dur = max(0.05, float(out.get("dur")))
        if sp.get("cuts") is not None:
            cuts = max(1, int(out["cuts"]))
        else:
            cuts = max(1, int(round(dur / max(0.02, float(out.get("cut_dur", 0.3))))))
        out["dur"] = round(dur, 4)
        out["cuts"] = cuts
    out["cuts"] = max(1, int(out.get("cuts", 8)))
    out["cut_dur"] = round(float(out["dur"]) / out["cuts"], 4)
    pl = out.get("plates") or out.get("images") or []
    if isinstance(pl, str):
        pl = [pl]
    out["plates"] = list(pl)
    return out


def montage_burst_state(spec: dict, tl: float) -> dict | None:
    """장면 로컬 시간 tl 에서 montage_burst 상태(활성 아니면 None).
    급속 컷 인덱스·컷 진행도·컷 플레이트·낙하 카운터·플래시·셰이크·줌 펀치를 돌려준다."""
    at = float(spec.get("at", 0.0))
    dur = float(spec.get("dur", 2.4))
    if tl < at - 1e-9 or tl >= at + dur - 1e-9:
        return None
    dt = max(0.0, tl - at)
    cuts = max(1, int(spec.get("cuts", 8)))
    cut_dur = max(1e-3, dur / cuts)
    idx = min(cuts - 1, int(dt / cut_dur))
    local = dt - idx * cut_dur
    cp = clamp(local / cut_dur, 0.0, 1.0)
    plates = spec.get("plates") or []
    plate = plates[idx % len(plates)] if plates else None
    st: dict = {"active": True, "idx": idx, "local": round(local, 4), "cut_progress": round(cp, 4),
                "plate": plate, "cuts": cuts}
    if spec.get("counter_from") is not None and spec.get("counter_to") is not None:
        fr = float(spec["counter_from"]); to = float(spec["counter_to"])
        if spec.get("counter_follow_cuts"):
            u = (idx + 1) / float(cuts)   # 컷마다 한 단계씩, 마지막 컷에서 to 도달
        else:
            u = ease(spec.get("easing", "linear"), dt / max(dur, 1e-3))
        val = fr + (to - fr) * u
        step = abs(float(spec.get("counter_step", 1) or 1))
        if step >= 1:
            val = round(val / step) * step
        fmt = spec.get("counter_fmt") or "{:,}"
        txt = f"{spec.get('counter_prefix', '')}{fmt.format(int(round(val)))}{spec.get('counter_suffix', '')}"
        st.update({"counter": int(round(val)), "counter_text": txt})
    fl = float(spec.get("flash", 0.0) or 0.0)
    fla = 0.0
    if fl > 0 and local < fl:
        fla = (1.0 - local / fl) * min(1.0, fl * 20.0) if fl < 0.05 else (1.0 - local / fl)
    sh = float(spec.get("shake", 0.0) or 0.0)
    dx = dy = 0.0
    if sh > 0:
        amp = sh * (1.0 - cp) ** 1.5
        dx = math.sin(idx * 12.9898 + 4.1) * amp
        dy = math.cos(idx * 78.233 + 1.7) * amp * 0.7
    st.update({"flash": round(clamp(fla, 0.0, 1.0), 4), "shake": (round(dx, 2), round(dy, 2)),
               "zoom": round(1.0 + 0.05 * (1.0 - cp), 4)})
    return st


def _fit_cover(im: Image.Image, tw: int, th: int, focus=(0.5, 0.5), zoom: float = 1.0,
               crop=None) -> Image.Image:
    """이미지를 (tw,th) 영역에 비율 유지 '커버'로 채운다 — crop [x,y,w,h] 우선, focus(0~1) 기준 크롭."""
    im = im.convert("RGB")
    if crop:
        try:
            cx, cy, cw, ch = [float(v) for v in crop[:4]]
            cx, cy = max(0.0, cx), max(0.0, cy)
            cw = max(1.0, min(float(im.width) - cx, cw)); ch = max(1.0, min(float(im.height) - cy, ch))
            im = im.crop((int(round(cx)), int(round(cy)), int(round(cx + cw)), int(round(cy + ch))))
        except Exception:  # noqa: BLE001
            pass
    sc = max(tw / float(max(1, im.width)), th / float(max(1, im.height))) * max(0.01, float(zoom))
    sw, sh = max(1, int(round(im.width * sc))), max(1, int(round(im.height * sc)))
    if (sw, sh) != im.size:
        im = im.resize((sw, sh), Image.LANCZOS)
    fx = clamp(float(focus[0]) if focus else 0.5, 0.0, 1.0) * sw
    fy = clamp(float(focus[1]) if focus else 0.5, 0.0, 1.0) * sh
    left = int(round(clamp(fx - tw / 2.0, 0, max(0, sw - tw))))
    top = int(round(clamp(fy - th / 2.0, 0, max(0, sh - th))))
    return im.crop((left, top, left + tw, top + th))


def compose_split_screen(left: Image.Image, right: Image.Image, W: int, H: int, spec: dict) -> Image.Image:
    """2인 세로 분할 화면 합성 — 좌/우 플레이트(비율 유지 커버·crop·focus·zoom) + 구분선(색/굵기)."""
    ratio = clamp(float(spec.get("ratio", 0.5)), 0.15, 0.85)
    dw = max(0, int(spec.get("divider_width", 6)))
    dc = _hex(spec.get("divider_color", "#FFFFFF"))
    da = int(clamp(float(spec.get("divider_alpha", 255)), 0, 255))
    ls = spec.get("left") if isinstance(spec.get("left"), dict) else {"plate": spec.get("left")}
    rs = spec.get("right") if isinstance(spec.get("right"), dict) else {"plate": spec.get("right")}
    boundary = int(round(W * ratio))
    x0 = boundary - dw // 2
    x1 = x0 + dw
    lw = max(1, x0)
    rw = max(1, W - x1)
    limg = _fit_cover(left, lw, H, focus=ls.get("focus", (0.5, 0.5)), zoom=float(ls.get("zoom", 1.0)),
                      crop=ls.get("crop"))
    rimg = _fit_cover(right, rw, H, focus=rs.get("focus", (0.5, 0.5)), zoom=float(rs.get("zoom", 1.0)),
                      crop=rs.get("crop"))
    canvas = Image.new("RGB", (W, H), (0, 0, 0))
    canvas.paste(limg, (0, 0))
    canvas.paste(rimg, (x1, 0))
    if dw > 0:
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        d.rectangle([x0, 0, x1 - 1, H], fill=dc + (da,))
        canvas = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")
    return canvas


def thought_cloud_state(spec: dict, tl: float) -> dict | None:
    """thought_cloud 팝 애니메이션 상태 — ease-in/out(등장 back_out 오버슈트, 퇴장 ease_in)."""
    at = float(spec.get("at", 0.0)); d = float(spec.get("dur", 1.8))
    if tl < at - 1e-9 or tl >= at + d - 1e-9:
        return None
    pin = max(1e-3, float(spec.get("pop_in", 0.28)))
    pout = max(1e-3, float(spec.get("pop_out", 0.20)))
    u_in = clamp((tl - at) / pin, 0.0, 1.0)
    e_in = ease(spec.get("easing", "back_out"), u_in)
    scale = 0.55 + 0.45 * e_in
    alpha = ease("ease_out", u_in)
    u_out = clamp((tl - (at + d - pout)) / pout, 0.0, 1.0)
    if u_out > 0:
        eo = ease("ease_in", u_out)
        scale *= 1.0 - 0.15 * eo
        alpha *= (1.0 - eo)
    return {"scale": round(float(scale), 4), "alpha": round(float(clamp(alpha, 0.0, 1.0)), 4),
            "u_in": round(u_in, 4), "u_out": round(u_out, 4)}


def apply_color_mood(img: Image.Image, mood, intensity: float | None = None) -> Image.Image:
    """장면 색온도/무드 틴트 패스: warm | neon | cold_blue | desaturate | none."""
    if mood is None:
        return img
    if isinstance(mood, (list, tuple)):
        out = img
        for m in mood:
            out = apply_color_mood(out, m, intensity)
        return out
    inten = float(intensity) if intensity is not None else None
    if isinstance(mood, dict):
        mm = str(mood.get("mood") or "none").strip().lower()
        if inten is None:
            inten = float(mood.get("intensity", 1.0))
    else:
        mm = str(mood).strip().lower() or "none"
    if mm in ("none", "") or inten == 0.0:
        return img
    if mm not in COLOR_MOODS:
        raise ValueError(f"color_mood: 알 수 없는 무드 '{mm}' (허용: {', '.join(COLOR_MOODS)})")
    k = 1.0 if inten is None else max(0.0, float(inten))
    arr = np.asarray(img.convert("RGB")).astype(np.float32)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    if mm == "warm":
        r2 = r * (1.0 + 0.12 * k) + 12.0 * k
        g2 = g * (1.0 + 0.03 * k) + 4.0 * k
        b2 = b * (1.0 - 0.14 * k)
    elif mm == "cold_blue":
        r2 = r * (1.0 - 0.14 * k)
        g2 = g * (1.0 + 0.02 * k) + 2.0 * k
        b2 = b * (1.0 + 0.14 * k) + 14.0 * k
    elif mm == "neon":
        gray = 0.299 * r + 0.587 * g + 0.114 * b
        sat = 1.0 + 0.75 * k
        r2 = gray + (r - gray) * sat
        g2 = gray + (g - gray) * sat
        b2 = gray + (b - gray) * sat
        r2 = (r2 * (1.0 + 0.06 * k)) * 1.0
        g2 = g2 * (1.0 - 0.04 * k)
        b2 = (b2 * (1.0 + 0.14 * k)) + 6.0 * k
        # 128 중심 대비 강화
        c = 1.0 + 0.14 * k
        r2 = (r2 - 128.0) * c + 128.0
        g2 = (g2 - 128.0) * c + 128.0
        b2 = (b2 - 128.0) * c + 128.0
    else:  # desaturate
        gray = 0.299 * r + 0.587 * g + 0.114 * b
        r2 = r + (gray - r) * min(1.0, k)
        g2 = g + (gray - g) * min(1.0, k)
        b2 = b + (gray - b) * min(1.0, k)
    out = np.stack([np.clip(r2, 0, 255), np.clip(g2, 0, 255), np.clip(b2, 0, 255)], axis=2).astype(np.uint8)
    return Image.fromarray(out, "RGB")


def resolve_outro(job: dict, total: float, assets_root: Path | None = None) -> dict | None:
    """아웃트로 컷아웃 스펙 정규화 — 블랙아웃 0.6~1.9s 클램프, 시작 시각 산출, 이미지 경로 확인."""
    spec = job.get("outro_cutout")
    if not spec:
        return None
    if not isinstance(spec, dict):
        raise ValueError("outro_cutout 은 객체여야 합니다")
    path = spec.get("cutout") or spec.get("img") or spec.get("image") or spec.get("path")
    if not path:
        raise ValueError("outro_cutout.cutout 이미지 경로가 필요합니다")
    p = resolve_path(str(path), assets_root)
    if not p or not os.path.exists(p):
        raise ValueError(f"outro_cutout 이미지 없음: {p}")
    bo_req = float(spec.get("blackout", 1.2))
    bo = clamp(bo_req, 0.6, 1.9)
    if abs(bo - bo_req) > 1e-9:
        log(f"[duo] outro_cutout.blackout={bo_req} → {bo} 로 보정 (허용 0.6~1.9s)")
    hold = float(spec.get("hold", 1.6))
    if hold <= 0:
        hold = 0.6
    if spec.get("at") is not None:
        start = float(spec["at"])
    else:
        start = total - (bo + hold)
    if start + bo + 0.30 > total:
        start = total - bo - 0.30
    start = max(0.0, start)
    return {"path": p, "blackout": round(bo, 3), "blackout_requested": bo_req,
            "clamped": bool(abs(bo - bo_req) > 1e-9), "hold": round(hold, 3),
            "start": round(start, 3), "end": round(total, 3),
            "fade_in": float(spec.get("fade_in", 0.35)),
            "size": float(spec.get("size", 0.44)), "x": float(spec.get("x", 0.5)), "y": float(spec.get("y", 0.52)),
            "scale_from": float(spec.get("scale_from", 1.08)), "scale_to": float(spec.get("scale_to", 1.0)),
            "pulse": float(spec.get("pulse", 0.0)), "label": str(spec.get("label") or ""),
            "label_color": spec.get("label_color", "#FFFFFF"), "label_size": int(spec.get("label_size", 30)),
            "bg": spec.get("bg", "#000000")}


def outro_state(oc: dict | None, t: float) -> dict | None:
    """아웃트로 진행 상태 — blackout 페이드(0→1) 후 pure-black + 컷아웃."""
    if not oc or t < oc["start"] - 1e-9:
        return None
    dt = max(0.0, t - oc["start"])
    if dt < oc["blackout"] - 1e-9:
        u = clamp(dt / max(oc["blackout"], 1e-3), 0.0, 1.0)
        return {"phase": "blackout", "fade": round(ease("ease_in_out", u), 4),
                "cutout_alpha": 0.0, "scale": 1.0}
    dt2 = dt - oc["blackout"]
    fi = max(1e-3, float(oc.get("fade_in", 0.35)))
    ca = clamp(dt2 / fi, 0.0, 1.0)
    hold = max(1e-3, float(oc["end"]) - oc["start"] - oc["blackout"])
    prog = clamp(dt2 / hold, 0.0, 1.0)
    sc = oc["scale_from"] + (oc["scale_to"] - oc["scale_from"]) * ease("ease_out", prog)
    if oc.get("pulse"):
        sc *= 1.0 + float(oc["pulse"]) * math.sin(2 * math.pi * 0.7 * dt2)
    return {"phase": "cutout", "fade": 1.0, "cutout_alpha": round(ease("ease_out", ca), 4),
            "scale": round(float(sc), 4), "progress": round(prog, 4)}


def scene_waiver_windows(sc: dict, local: bool = True) -> tuple[list[dict], list[dict]]:
    """장면의 dramatic_hold / silence_drop 로 '의도된' 정지·무음 허용 구간.
    반환 (valid, invalid). 항목: {a, b, kind, allow} — local=True 면 장면 로컬 초, 아니면 절대 초."""
    t0 = 0.0 if local else float(sc.get("t0", 0.0))
    dur = float(sc.get("dur", 0.0))
    valid: list[dict] = []
    invalid: list[dict] = []
    dh = sc.get("dramatic_hold")
    if dh:
        allow = None
        if isinstance(dh, dict):
            a = float(dh.get("at", 0.0))
            b = float(dh.get("at", 0.0)) + float(dh.get("dur", max(0.0, dur - a)))
            if dh.get("allow_static_s") is not None:
                allow = float(dh["allow_static_s"])
        else:
            a, b = 0.0, dur
        a = clamp(a, 0.0, dur); b = clamp(b, 0.0, dur)
        if b - a > 1e-6:
            valid.append({"a": round(t0 + a, 4), "b": round(t0 + b, 4), "kind": "dramatic_hold", "allow": allow})
    sd = sc.get("silence_drop")
    if sd is not None and sd is not False:
        items = sd if isinstance(sd, list) else [sd]
        for it in items:
            if it is True:
                a, b = 0.0, dur
            elif isinstance(it, dict):
                a = float(it.get("at", 0.0))
                b = a + float(it.get("dur", max(0.0, dur - a)))
            else:
                continue
            a = clamp(a, 0.0, dur); b = clamp(b, 0.0, dur)
            d = b - a
            if SILENCE_MIN_S - 1e-6 <= d <= SILENCE_MAX_S + 1e-6:
                valid.append({"a": round(t0 + a, 4), "b": round(t0 + b, 4), "kind": "silence_drop", "allow": None})
            else:
                invalid.append({"a": round(t0 + a, 4), "b": round(t0 + b, 4), "kind": "silence_drop",
                                "dur": round(d, 3), "reason": f"의도적 무음 허용 범위 {SILENCE_MIN_S}~{SILENCE_MAX_S}s 밖"})
    return valid, invalid


def waiver_windows_abs(scenes: list[dict]) -> tuple[list[dict], list[dict]]:
    """전 장면의 QC 허용 구간(절대 초). 각 항목에 scene id 를 붙인다."""
    valid: list[dict] = []
    invalid: list[dict] = []
    for sc in scenes:
        v, inv = scene_waiver_windows(sc, local=False)
        for w in v:
            w["scene"] = sc.get("id"); valid.append(w)
        for w in inv:
            w["scene"] = sc.get("id"); invalid.append(w)
    return valid, invalid


def apply_waivers_to_gaps(gaps: list[dict], ww: list[dict]) -> tuple[list[tuple[float, float]], list[dict]]:
    """정지 gap 목록에서 허용 구간(waiver windows)을 뺀 나머지 조각과 허용 기록을 돌려준다."""
    remaining: list[tuple[float, float]] = []
    waived: list[dict] = []
    for g in gaps:
        a, b = float(g["start"]), float(g["end"])
        segs = [(a, b)]
        for w in ww:
            ws, we = float(w["a"]), float(w["b"])
            allow = w.get("allow")
            new: list[tuple[float, float]] = []
            for s, e in segs:
                if we <= s + 1e-9 or ws >= e - 1e-9:
                    new.append((s, e)); continue
                if s >= ws - 1e-9 and e <= we + 1e-9 and allow is not None and (e - s) > allow + 1e-9:
                    new.append((s, e)); continue   # 허용 상한 초과 → 이 창은 무시
                isn, ien = max(s, ws), min(e, we)
                waived.append({"start": round(isn, 2), "end": round(ien, 2), "dur": round(ien - isn, 2),
                               "kind": w["kind"], "scene": w.get("scene")})
                if isn > s + 1e-9:
                    new.append((s, isn))
                if ien < e - 1e-9:
                    new.append((ien, e))
            segs = new
        remaining.extend([(s, e) for s, e in segs if e - s > 1e-6])
    return remaining, waived


def static_stats(pieces: list[tuple[float, float]]) -> dict:
    durs = [e - s for s, e in pieces]
    longest = max(durs) if durs else 0.0
    return {"longest_static_s": round(float(longest), 2),
            "static_windows_ge3s": sum(1 for d in durs if d >= 3.0 - 1e-6),
            "static_windows_ge4s": sum(1 for d in durs if d >= 4.0 - 1e-6),
            "static_windows_ge5s": sum(1 for d in durs if d >= 5.0 - 1e-6)}


def render_thought_cloud(spec: dict, job: dict) -> Image.Image:
    """생각/기억 구름 버블 이미지(RGBA) — 흰 테두리 둥근 몸통 + 구름 돌기 + 꼬리 + 내부 이미지 + 라벨."""
    w = int(spec.get("w", 380)); h = int(spec.get("h", 240))
    bw = max(0, int(spec.get("border_width", 6)))
    bcol = _hex(spec.get("border_color", "#FFFFFF"))
    fcol = _hex(spec.get("fill", "#FFFFFF"))
    fa = int(clamp(float(spec.get("fill_alpha", 244)), 0, 255))
    shadow = int(spec.get("shadow", 8))
    pad = bw + 16 + shadow
    Wc, Hc = w + pad * 2, h + pad * 2
    mask = Image.new("L", (Wc, Hc), 0)
    md = ImageDraw.Draw(mask)
    top_b = int(h * 0.22)
    body = [pad, pad + top_b, pad + w, pad + h]
    rad = min(int(h * 0.42), int(w * 0.28), 64)
    md.rounded_rectangle(body, radius=rad, fill=255)
    bumps = spec.get("bumps") or [(0.22, 0.24, 0.26), (0.45, 0.14, 0.24), (0.68, 0.19, 0.26), (0.86, 0.30, 0.19)]
    for fx, fy, fr in bumps:
        cx = pad + w * float(fx); cy = pad + h * float(fy); rr = h * float(fr)
        md.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=255)
    tail = spec.get("tail", "bottom_left")
    if tail:
        left = "left" in str(tail)
        up = "top" in str(tail)
        bx = pad + w * (0.26 if left else 0.74)
        by = pad + h * (0.94 if not up else top_b * 0.55)
        dx = (-1.0 if left else 1.0); dy = (-1.0 if up else 1.0)
        for i, rr in enumerate((h * 0.12, h * 0.075, h * 0.045)):
            t = 0.65 + i * 0.85
            cx = bx + dx * h * 0.30 * t
            cy = by + dy * h * 0.30 * t
            md.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=255)
    # 테두리(실루엣 팽창) + 그림자
    dil = mask.filter(ImageFilter.MaxFilter(bw * 2 + 1)) if bw > 0 else mask
    out = Image.new("RGBA", (Wc, Hc), (0, 0, 0, 0))
    if shadow > 0:
        sh = Image.new("RGBA", (Wc, Hc), (0, 0, 0, 0))
        sh_a = dil.filter(ImageFilter.GaussianBlur(radius=max(1.0, shadow * 0.55)))
        sh_a = sh_a.point(lambda v: int(v * 0.45))
        sh.paste(Image.new("RGBA", (Wc, Hc), (0, 0, 0, 255)), (0, 0), sh_a)
        out.paste(sh, (0, int(shadow * 0.5)), sh)
    out.paste(Image.new("RGBA", (Wc, Hc), bcol + (255,)), (0, 0), dil)
    out.paste(Image.new("RGBA", (Wc, Hc), fcol + (fa,)), (0, 0), mask)
    # 내부 이미지(선택) — 둥근/원형 클립 + 흰 테두리
    img_path = spec.get("img") or spec.get("image")
    label = str(spec.get("label") or spec.get("text") or "")
    inner_bottom = pad + h - int(h * 0.08)
    if img_path and os.path.exists(str(img_path)):
        try:
            src = Image.open(str(img_path)).convert("RGB")
            ix0 = pad + int(w * 0.10); ix1 = pad + w - int(w * 0.10)
            iy0 = pad + top_b + int(h * 0.07)
            iy1 = iy0 + int(h * (0.44 if label else 0.60))
            iw, ih = max(8, ix1 - ix0), max(8, iy1 - iy0)
            shape = str(spec.get("img_shape") or "rounded").lower()
            fitted = _fit_cover(src, iw, ih, focus=spec.get("img_focus", (0.5, 0.5)))
            imask = Image.new("L", (iw, ih), 0)
            mdd = ImageDraw.Draw(imask)
            if shape == "circle":
                side = min(iw, ih)
                fitted = _fit_cover(src, side, side, focus=spec.get("img_focus", (0.5, 0.5)))
                iw = ih = side
                imask = Image.new("L", (iw, ih), 0)
                mdd = ImageDraw.Draw(imask)
                mdd.ellipse([0, 0, iw - 1, ih - 1], fill=255)
            elif shape == "rect":
                mdd.rectangle([0, 0, iw - 1, ih - 1], fill=255)
            else:
                mdd.rounded_rectangle([0, 0, iw - 1, ih - 1], radius=max(8, int(min(iw, ih) * 0.14)), fill=255)
            ix = pad + (w - iw) // 2
            # 안쪽 이미지 뒤 흰 테두리
            rim = imask.filter(ImageFilter.MaxFilter(9))
            out.paste(Image.new("RGBA", (iw, ih), (255, 255, 255, 255)), (ix, iy0), rim)
            out.paste(fitted.convert("RGBA"), (ix, iy0), imask)
            inner_bottom = iy0 + ih
        except Exception as e:  # noqa: BLE001
            log(f"[duo] thought_cloud 내부 이미지 경고: {e}")
    # 라벨
    if label:
        lsize = int(spec.get("label_size") or max(16, int(h * 0.15)))
        lfont = get_font(job, lsize)
        max_lw = int(w * 0.86)
        while lfont.getlength(label) > max_lw and lsize > 12:
            lsize -= 2
            lfont = get_font(job, lsize)
        tw = lfont.getlength(label)
        tcol = _hex(spec.get("text_color", "#141418"))
        if img_path and os.path.exists(str(img_path)):
            ty = inner_bottom + max(6, int(h * 0.05))
        else:
            ty = pad + top_b + int((h - top_b - lsize * 1.2) / 2)
        d = ImageDraw.Draw(out)
        d.text((pad + (w - tw) / 2, ty), label, font=lfont, fill=tcol + (255,))
    return out


# ────────────────────────────── job 정규화·검증 ──────────────────────────────

DEFAULTS = {
    "width": 1280, "height": 720, "fps": 24,
    "char": "none",
    "gap_after_audio": 0.08,          # 대사별 개별 오디오 뒤 0.05~0.1s 텀
    "max_static_s": 4.0, "hard_static_s": 5.0,
    "max_blank_s": 10.0, "max_same_comp_s": 14.0,
    "sub_scale": 1.0, "sub_size": 54, "sub_stroke": 5,
    "sub_color": "#FFFFFF", "sub_outline_color": "#000000",
    "speaker_label": True,
    "speaker_label_pos": "above_center",   # 화자 라벨: 자막 줄 바로 위 가운데 정렬
    "sub_bottom_margin": 0.055,            # 자막 블록 아래 여백(H 비율) — 모바일 가독성
    "bottom_grad_ratio": 0.14, "bottom_grad_alpha": 0.80,
    # v1.1.0: 발화 정렬(앞뒤 무음 트림) — 자막 시작/끝 = 실제 발화 시작/끝
    "speech_sync": True,
    "speech_rel_db": 30.0, "speech_floor_db": -42.0,
    "speech_pad_head": 0.0, "speech_pad_tail": 0.04,
    # v1.1.0: 입 패치 페더링 + 피부색 매칭
    "lip_feather": 5.0, "lip_skin_match": True,
    # v1.1.0: HUD 임팩트 기본값
    "hud_scale": 1.18, "hud_stroke": 7, "hud_badge_alpha": 210,
    "loudness": {"i": -14.0, "tp": -1.1, "lra": 9.0},
    "bgm_duck": {"duck_db": -3.5, "thresh_db": -38.0, "attack": 0.08, "release": 0.35},
    # ── v1.2.0 기본값 (미지정 시 v1.1.0 과 동일 동작) ──
    "sub_style": "gradient",              # gradient(기본) | cinema_bar
    "color_mood": "none",                  # none | warm | neon | cold_blue | desaturate
    "protect_breath": False,               # 발화 양끝 약한 웃음·한숨·탄식 보호
    "breath_rel_extra": 12.0, "breath_floor_extra": 10.0,
    "breath_pad_head": 0.06, "breath_pad_tail": 0.10,
    "breath_sync_tol": 0.5,                # protect_breath 장면 c3 싱크 허용 오차(초)
    "overlap_offset": 0.0,                 # 음수 초: 이 장면 오디오/자막을 앞 장면 꼬리 위로 겹쳐 시작
    "outro_cutout": None,                  # {cutout, blackout 0.6~1.9s, hold, ...}
    "dramatic_hold": False, "silence_drop": False,   # 장면 opt-in QC 허용 플래그 기본값
}


def normalize_color_mood(v):
    """color_mood 값 정규화: none|warm|neon|cold_blue|desaturate (문자열/딕셔너리/리스트 허용)."""
    if v is None:
        return "none"
    if isinstance(v, (list, tuple)):
        vals = [normalize_color_mood(x) for x in v]
        vals = [x for x in vals if x != "none"]
        return vals or "none"
    if isinstance(v, dict):
        mood = str(v.get("mood") or v.get("name") or "none").strip().lower()
        if mood not in COLOR_MOODS:
            raise ValueError(f"color_mood: 알 수 없는 무드 '{mood}' (허용: {', '.join(COLOR_MOODS)})")
        out = dict(v); out["mood"] = mood
        if mood != "none":
            out["intensity"] = float(out.get("intensity", 1.0))
        return out
    mood = str(v).strip().lower() or "none"
    if mood not in COLOR_MOODS:
        raise ValueError(f"color_mood: 알 수 없는 무드 '{mood}' (허용: {', '.join(COLOR_MOODS)})")
    return mood


def normalize_job(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("job.json 은 객체여야 합니다")
    job = dict(raw)
    for k, v in DEFAULTS.items():
        job.setdefault(k, v)
    job["char"] = str(job.get("char") or "none").strip().lower() or "none"
    # F7: 이 렌더러는 builtin 캐릭터 합성 기능이 아예 없다. char 는 항상 none 으로 고정 기록.
    if job["char"] != "none":
        log(f"[duo] char='{job['char']}' 무시 — duo 렌더러는 char 기본값 'none'(builtin 캐릭터 자동 합성 금지)")
        job["char"] = "none"
    job["width"] = int(job.get("width") or 1280)
    job["height"] = int(job.get("height") or 720)
    job["fps"] = int(job.get("fps") or 24)
    # v1.2.0: 자막 스타일 · 무드 · 호흡/중첩 · 아웃트로
    sub_style = str(job.get("sub_style") or "gradient").strip().lower()
    if sub_style not in ("gradient", "cinema_bar"):
        raise ValueError(f"sub_style: 알 수 없는 스타일 '{sub_style}' (허용: gradient, cinema_bar)")
    job["sub_style"] = sub_style
    job["color_mood"] = normalize_color_mood(job.get("color_mood"))
    job["protect_breath"] = bool(job.get("protect_breath", False))
    try:
        ov_job = float(job.get("overlap_offset", 0.0) or 0.0)
    except Exception:  # noqa: BLE001
        ov_job = 0.0
    if ov_job > 0:
        log(f"[duo] overlap_offset={ov_job} 양수는 허용되지 않음 → 0.0 (음수만 허용)")
        ov_job = 0.0
    job["overlap_offset"] = ov_job
    oc = job.get("outro_cutout")
    if oc is not None and not isinstance(oc, dict):
        raise ValueError("outro_cutout 은 객체여야 합니다")
    # 폰트
    try:
        fp, fi = resolve_font(job)
        job["sub_font"] = fp
        job["sub_font_index"] = fi
    except Exception as e:  # noqa: BLE001
        log(f"[duo] 경고: 폰트 해석 실패({e}) — 이후 렌더에서 재시도")
    # 금지: sub_cues 3줄 묶기
    for i, sc in enumerate(job.get("scenes") or []):
        if not isinstance(sc, dict):
            raise ValueError(f"scenes[{i}] 가 객체가 아닙니다")
        if sc.get("sub_cues"):
            raise ValueError(
                f"scenes[{i}]({sc.get('id')}): 'sub_cues' 병합은 금지입니다 — duo 렌더러는 대사별 1:1 자막만 허용합니다")
        for k in ("layers", "pose_frames", "hud", "popups"):
            if k in sc and sc[k] is not None and not isinstance(sc[k], list):
                raise ValueError(f"scenes[{i}].{k} 는 배열이어야 합니다")
        sid = sc.get("id") or f"#{i}"
        # v1.2.0: 장면별 신규 필드 정규화·검증
        if sc.get("color_mood") is not None:
            sc["color_mood"] = normalize_color_mood(sc["color_mood"])
        ss = sc.get("split_screen")
        if ss is not None:
            if isinstance(ss, (list, tuple)) and len(ss) == 2:
                ss = {"left": ss[0], "right": ss[1]}
            if not isinstance(ss, dict):
                raise ValueError(f"scenes[{i}]({sid}): split_screen 은 객체(또는 [left, right])여야 합니다")
            ss = dict(ss)
            for side in ("left", "right"):
                sd = ss.get(side)
                if sd is None:
                    raise ValueError(f"scenes[{i}]({sid}): split_screen.{side} 가 필요합니다")
                if isinstance(sd, str):
                    sd = {"plate": sd}
                if not isinstance(sd, dict) or not sd.get("plate"):
                    raise ValueError(f"scenes[{i}]({sid}): split_screen.{side}.plate 경로가 필요합니다")
                ss[side] = sd
            sc["split_screen"] = ss
        tc = sc.get("thought_cloud")
        if tc is not None:
            if isinstance(tc, dict):
                tc = [tc]
            if not isinstance(tc, list) or any(not isinstance(x, dict) for x in tc):
                raise ValueError(f"scenes[{i}]({sid}): thought_cloud 는 객체 또는 객체 배열이어야 합니다")
            sc["thought_cloud"] = tc
        mb = sc.get("montage_burst")
        if mb is not None:
            if isinstance(mb, (str, dict)):
                mb = [mb]
            if not isinstance(mb, list):
                raise ValueError(f"scenes[{i}]({sid}): montage_burst 는 문자열/객체/배열이어야 합니다")
            try:
                sc["montage_burst"] = [resolve_montage_burst(x) for x in mb]
            except ValueError as e:
                raise ValueError(f"scenes[{i}]({sid}): montage_burst — {e}") from None
        if sc.get("silence_drop") is not None:
            sdv = sc["silence_drop"]
            if not (isinstance(sdv, (bool, dict, list)) or sdv is None):
                raise ValueError(f"scenes[{i}]({sid}): silence_drop 은 true/false/객체/배열이어야 합니다")
        for h in (sc.get("hud") or []):
            if isinstance(h, dict):
                mode = str(h.get("mode") or h.get("type") or "").strip().lower()
                if mode == "async_balance":
                    h["mode"] = "async_balance"
    if not job.get("scenes"):
        raise ValueError("scenes 가 비어 있습니다")
    return job


# ────────────────────────────── 타임라인 ──────────────────────────────

def _hex(c: str):
    c = (c or "#FFFFFF").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:  # noqa: BLE001
        return (255, 255, 255)


def split_cues(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    """화면 폭 기준 1줄 자동 분할(순차 표시) — 2줄 스택 금지."""
    text = " ".join((text or "").split())
    if not text:
        return []
    if font.getlength(text) <= max_w:
        return [text]
    words = text.split(" ")
    chunks, cur = [], ""
    for w in words:
        cand = (cur + " " + w).strip()
        if font.getlength(cand) <= max_w or not cur:
            cur = cand
        else:
            chunks.append(cur)
            cur = w
        # 한 단어가 너무 길면 글자 단위 분할
        while font.getlength(cur) > max_w and len(cur) > 1:
            k = len(cur)
            while k > 1 and font.getlength(cur[:k]) > max_w:
                k -= 1
            chunks.append(cur[:k])
            cur = cur[k:]
    if cur:
        chunks.append(cur)
    return chunks


def speech_bounds(audio_path: str, sr: int = 48000, rel_db: float = 30.0, floor_db: float = -42.0) -> tuple[float, float]:
    """오디오의 실제 발화(RMS) 시작·끝(초) — 앞뒤 무음/호흡을 발화로 오인하지 않는다."""
    a = decode_audio(audio_path, sr).mean(axis=1)
    total = len(a) / float(sr)
    if a.size == 0:
        return 0.0, 0.0
    hop = sr // 100  # 10ms
    n = len(a) // hop
    if n <= 0:
        return 0.0, total
    rms = np.sqrt(np.mean(a[: n * hop].reshape(n, hop).astype(np.float64) ** 2, axis=1) + 1e-12)
    db = 20.0 * np.log10(np.maximum(rms, 1e-9))
    thr = max(float(floor_db), float(np.percentile(db, 95)) - float(rel_db))
    act = db > thr
    idx = np.where(act)[0]
    if not len(idx):
        return 0.0, total
    onset = float(idx[0]) * 0.01
    offset = min(total, float(idx[-1] + 1) * 0.01)
    return onset, offset


def build_timeline(job: dict, assets_root: Path | None = None) -> tuple[list[dict], float]:
    W, H, fps = job["width"], job["height"], job["fps"]
    sub_size = int(round(job["sub_size"] * job.get("sub_scale", 1.0)))
    font = get_font(job, sub_size)
    max_w = W - 150
    scenes = []
    t = 0.0
    prev_dur = None
    for raw in job["scenes"]:
        sc = dict(raw)
        sid = str(sc.get("id") or f"S{len(scenes):03d}")
        audio = resolve_path(sc.get("audio"), assets_root)
        if audio and not os.path.exists(audio):
            raise ValueError(f"장면 {sid}: 오디오 파일 없음: {audio}")
        ad_file = ffprobe_duration(audio) if audio else None
        trim = None
        speech_dur = None
        ad = ad_file
        core_trim = None
        pb = bool(sc.get("protect_breath", job.get("protect_breath", False)))
        if audio and job.get("speech_sync", True):
            rel = float(job.get("speech_rel_db", 30.0))
            floor = float(job.get("speech_floor_db", -42.0))
            on, off = speech_bounds(audio, rel_db=rel, floor_db=floor)
            core_trim = (round(on, 4), round(off, 4))
            head = float(sc.get("speech_pad_head", job.get("speech_pad_head", 0.0)))
            tail = float(sc.get("speech_pad_tail", job.get("speech_pad_tail", 0.04)))
            if pb:
                # v1.2.0 protect_breath: 약한 웃음·한숨·탄식 보호 — 완화된 임계값 + 여유 패드
                on_b, off_b = speech_bounds(audio, rel_db=rel + float(job.get("breath_rel_extra", 12.0)),
                                            floor_db=floor - float(job.get("breath_floor_extra", 10.0)))
                on = min(on, on_b)
                off = max(off, off_b)
                head = max(head, float(job.get("breath_pad_head", 0.06)))
                tail = max(tail, float(job.get("breath_pad_tail", 0.10)))
            on = max(0.0, on - head)
            off = min(float(ad_file), max(on + 0.05, off))
            tail_eff = min(tail, max(0.0, float(ad_file) - off))
            trim = (round(on, 4), round(off, 4))
            speech_dur = round(off - on, 4)
            ad = round(speech_dur + tail_eff, 4)   # 배치되는 오디오 길이(발화 + 꼬리 여유)
        if sc.get("seconds") is not None:
            dur = float(sc["seconds"])
        elif ad is not None:
            dur = ad + float(sc.get("gap_after", job["gap_after_audio"]))
        else:
            dur = float(sc.get("dur", 3.0))
        if dur <= 0:
            raise ValueError(f"장면 {sid}: 길이가 0 이하")
        # v1.2.0 overlap_offset (음수 초) — 앞 장면 꼬리 위로 겹쳐 시작(자연스러운 2인 중첩 대사)
        try:
            ov = float(sc.get("overlap_offset", job.get("overlap_offset", 0.0)) or 0.0)
        except Exception:  # noqa: BLE001
            ov = 0.0
        if ov > 0:
            log(f"[duo] 장면 {sid}: overlap_offset={ov} 양수는 허용되지 않음 → 0.0")
            ov = 0.0
        if prev_dur is None or ov >= 0:
            ov = 0.0
        else:
            ov = -min(abs(ov), max(0.0, prev_dur - 0.05))
        t0 = max(0.0, t + ov) if prev_dur is not None else 0.0
        text = (sc.get("text") or "").strip()
        speaker = (sc.get("speaker") or "").strip()
        cues = []
        if text:
            chunks = split_cues(text, font, max_w)
            span_start = t0
            span = speech_dur if speech_dur is not None else (ad if ad is not None else dur)
            total_chars = sum(max(1, len(c)) for c in chunks)
            cur = span_start
            for i, c in enumerate(chunks):
                cd = span * (max(1, len(c)) / total_chars)
                c_end = span_start + span if i == len(chunks) - 1 else cur + cd
                cues.append({"text": c, "start": cur, "end": c_end, "speaker": speaker})
                cur = c_end
        plate = resolve_path(sc.get("plate"), assets_root)
        if plate and not os.path.exists(plate):
            raise ValueError(f"장면 {sid}: 플레이트 없음: {plate}")
        # v1.2.0: split_screen 좌/우 플레이트 경로 해석
        ss = sc.get("split_screen")
        if isinstance(ss, dict):
            ss = dict(ss)
            for side in ("left", "right"):
                sd = ss.get(side)
                if isinstance(sd, dict):
                    sd = dict(sd)
                    sp = resolve_path(sd.get("plate"), assets_root)
                    if not sp or not os.path.exists(sp):
                        raise ValueError(f"장면 {sid}: split_screen.{side} 플레이트 없음: {sp}")
                    sd["plate"] = sp
                    ss[side] = sd
            sc["split_screen"] = ss
        # v1.2.0: thought_cloud 내부 이미지 경로 해석
        if sc.get("thought_cloud"):
            tcs = []
            for tc in sc["thought_cloud"]:
                tc = dict(tc)
                if tc.get("img") or tc.get("image"):
                    ip = resolve_path(tc.get("img") or tc.get("image"), assets_root)
                    if not ip or not os.path.exists(ip):
                        raise ValueError(f"장면 {sid}: thought_cloud 이미지 없음: {ip}")
                    tc["img"] = ip
                tcs.append(tc)
            sc["thought_cloud"] = tcs
        # v1.2.0: montage_burst 컷 플레이트 경로 해석
        if sc.get("montage_burst"):
            mbs = []
            for b in sc["montage_burst"]:
                b = dict(b)
                pls = []
                for pp in (b.get("plates") or []):
                    ip = resolve_path(pp, assets_root)
                    if not ip or not os.path.exists(ip):
                        raise ValueError(f"장면 {sid}: montage_burst 플레이트 없음: {ip}")
                    pls.append(ip)
                b["plates"] = pls
                mbs.append(b)
            sc["montage_burst"] = mbs
        # 레이어·포즈·립싱크 패치 경로도 assets_root 기준으로 해석
        ls = sc.get("lip_sync")
        if isinstance(ls, dict) and ls.get("patch"):
            lp = resolve_path(ls["patch"], assets_root)
            if not os.path.exists(lp):
                raise ValueError(f"장면 {sid}: 립싱크 패치 없음: {lp}")
            ls = dict(ls); ls["patch"] = lp; sc["lip_sync"] = ls
        for L in (sc.get("layers") or []):
            if L.get("img"):
                ip = resolve_path(L["img"], assets_root)
                if not os.path.exists(ip):
                    raise ValueError(f"장면 {sid}: 레이어 이미지 없음: {ip}")
                L["img"] = ip
        for P in (sc.get("pose_frames") or []):
            imgs = []
            for im in (P.get("imgs") or []):
                ip = resolve_path(im, assets_root)
                if not os.path.exists(ip):
                    raise ValueError(f"장면 {sid}: 포즈 프레임 없음: {ip}")
                imgs.append(ip)
            P["imgs"] = imgs
        sc.update({"id": sid, "t0": t0, "dur": dur, "audio_path": audio, "audio_dur": ad,
                   "audio_file_dur": ad_file, "speech_trim": trim, "speech_dur": speech_dur,
                   "speech_core_trim": core_trim, "protect_breath": pb,
                   "plate_path": plate, "cues": cues, "text": text, "speaker": speaker})
        if ov < 0:
            sc["overlap_offset"] = round(ov, 4)
            if scenes:
                scenes[-1]["overlapped_by_next"] = True
                scenes[-1]["next_t0"] = round(t0, 4)
        scenes.append(sc)
        t = t0 + dur
        prev_dur = dur
    # v1.2.0: 아웃트로 컷아웃 스펙(총 길이 기준 시작 시각 산출)
    job["_outro_cutout"] = resolve_outro(job, t, assets_root)
    return scenes, t


# ────────────────────────────── HUD / popup 수치 ──────────────────────────────

def async_balance_state(spec: dict, tl: float) -> dict | None:
    """hud mode async_balance — 대사·자막과 독립적인 미니 잔고/증감 바 상태.
    from→to 잔고 카운트다운 + (from 대비) 증감 델타 배지(예: -92,500원). 비활성 → None."""
    t0 = float(spec.get("at", 0.0))
    d = float(spec.get("dur", 1.0))
    if tl < t0 - 1e-9 or tl >= t0 + d - 1e-9:
        return None
    fr = float(spec.get("from", 0.0))
    to = float(spec.get("to", fr))
    cd = float(spec.get("count_dur", d) or d)
    u = clamp((tl - t0) / max(cd, 1e-3), 0.0, 1.0)
    e = ease(spec.get("easing", "ease_out"), u)
    bal = fr + (to - fr) * e
    step = abs(float(spec.get("step", 1) or 1))
    if step >= 1:
        bal = round(bal / step) * step
    fmt = spec.get("fmt") or "{:,}"
    unit = spec.get("unit", spec.get("suffix", "원"))
    prefix = spec.get("prefix", "")
    bal_txt = f"{prefix}{fmt.format(int(round(bal)))}{unit}"
    if spec.get("delta") is not None:
        dv = float(spec["delta"])
    elif bool(spec.get("delta_live", True)):
        dv = bal - fr                      # 시작 잔고 대비 실시간 증감
    else:
        dv = to - fr
    sign = "-" if dv < -0.5 else ("+" if dv > 0.5 else "")
    dtxt = f"{sign}{fmt.format(int(round(abs(dv))))}{unit}"
    base = max(abs(fr), abs(to), 1.0)
    ratio = clamp(abs(bal) / base, 0.0, 1.0)
    return {"active": True, "balance": int(round(bal)), "balance_text": bal_txt,
            "delta": int(round(dv)), "delta_text": dtxt, "ratio": round(float(ratio), 4),
            "progress": round(float(u), 4)}


def hud_value(spec: dict, tl: float) -> str | None:
    """장면 로컬 시간 tl 에서 HUD 표시 문자열을 돌려준다(비활성 → None)."""
    t0 = float(spec.get("at", 0.0))
    d = float(spec.get("dur", 1.0))
    if tl < t0 or tl >= t0 + d:
        return None
    typ = (spec.get("type") or ("async_balance" if (spec.get("mode") or "").strip().lower() == "async_balance" else "counter")).strip().lower()
    if (spec.get("mode") or "").strip().lower() == "async_balance" or typ == "async_balance":
        st = async_balance_state(spec, tl)
        return None if st is None else st["balance_text"]
    fmt = spec.get("fmt") or "{:,}"
    if typ in ("counter", "countup", "countdown"):
        cd = float(spec.get("count_dur", d))
        e = ease(spec.get("easing", "ease_out"), (tl - t0) / max(cd, 1e-3))
        fr = float(spec.get("from", 0))
        to = float(spec.get("to", 0))
        v = fr + (to - fr) * e
        step = abs(float(spec.get("step", 1) or 1))
        v = round(v / step) * step
        num = fmt.format(int(round(v))) if (step >= 1 and float(step).is_integer()) else fmt.format(v)
        return f"{spec.get('prefix', '')}{num}{spec.get('suffix', '')}"
    if typ == "slot":
        iv = max(0.01, float(spec.get("interval", 0.3)))
        fr = int(spec.get("from", 1))
        to = int(spec.get("to", fr))
        n = min(to, fr + int((tl - t0) / iv))
        return f"{spec.get('prefix', '')}{n}{spec.get('suffix', '')}"
    if typ == "text":
        return str(spec.get("value") or spec.get("text") or "")
    return str(spec.get("text") or "")


def _grad_energy(gray: np.ndarray, rect, gw: int, gh: int) -> float:
    """플레이트의 rect 영역 에지(디테일) 에너지 — 자동 팝업 배치용."""
    x, y, w, h = rect
    sx, sy = gray.shape[1] / gw, gray.shape[0] / gh
    x0, y0 = int(clamp(x * sx, 0, gray.shape[1] - 1)), int(clamp(y * sy, 0, gray.shape[0] - 1))
    x1, y1 = int(clamp((x + w) * sx, 1, gray.shape[1])), int(clamp((y + h) * sy, 1, gray.shape[0]))
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return float(gray[y0:y1, x0:x1].mean())


def _plate_gray(gray_src: np.ndarray) -> np.ndarray:
    g = gray_src.astype(np.float32)
    gx = np.abs(np.diff(g, axis=1, prepend=g[:, :1]))
    gy = np.abs(np.diff(g, axis=0, prepend=g[:1, :]))
    return gx + gy


def _overlap(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ox = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    oy = max(0, min(ay + ah, by + bh) - max(ay, by))
    return ox * oy


def place_popup(pop: dict, pw: int, ph: int, W: int, H: int,
                avoid_boxes: list | None = None, energy: np.ndarray | None = None,
                gray_dim: tuple[int, int] = (1280, 720)) -> dict:
    """팝업 위치 결정 — 수동 x/y 가 avoid_boxes 와 겹치면 자동으로 비켜 놓는다."""
    margin = int(pop.get("margin", 26))
    boxes = [tuple(float(v) for v in b) for b in (avoid_boxes or pop.get("avoid_boxes") or []) if len(b) == 4]
    top_safe = int(pop.get("top_safe", 20))
    cands = {
        "right_top": (W - pw - margin, max(top_safe, margin)),
        "left_top": (margin, max(top_safe, margin)),
        "right_bottom": (W - pw - margin, H - ph - margin - int(H * 0.14)),
        "left_bottom": (margin, H - ph - margin - int(H * 0.14)),
        "center_top": ((W - pw) // 2, max(top_safe, margin)),
        "right_mid": (W - pw - margin, int(H * 0.28)),
        "left_mid": (margin, int(H * 0.28)),
    }

    def score(x, y):
        rect = (x, y, pw, ph)
        ov = sum(_overlap(rect, b) for b in boxes) / float(max(1, pw * ph))
        e = _grad_energy(energy, rect, gray_dim[0], gray_dim[1]) if energy is not None else 0.0
        edge_pen = 0.0
        if x < 8 or y < 8 or x + pw > W - 8 or y + ph > H - 8:
            edge_pen = 5.0
        return ov * 1000.0 + e * 6.0 + edge_pen

    manual = pop.get("x") is not None and pop.get("y") is not None
    if manual:
        mx, my = int(float(pop["x"])), int(float(pop["y"]))
        rect = (mx, my, pw, ph)
        ov = sum(_overlap(rect, b) for b in boxes)
        if ov <= 0 or (pop.get("avoid_mode") == "manual_strict"):
            return {"x": mx, "y": my, "nudged": False, "overlap": ov, "auto": False}
        # 겹치면 가장 가까운 비겹침 후보로 비켜 놓기
        best = min(cands.items(), key=lambda kv: score(*kv[1]) + 0.0005 * (abs(kv[1][0] - mx) + abs(kv[1][1] - my)))
        return {"x": int(best[1][0]), "y": int(best[1][1]), "nudged": True, "overlap": ov,
                "auto": True, "from": (mx, my), "avoid_box": best[0]}
    best = min(cands.items(), key=lambda kv: score(*kv[1]))
    return {"x": int(best[1][0]), "y": int(best[1][1]), "nudged": False, "overlap": 0.0,
            "auto": True, "avoid_box": best[0]}


# ────────────────────────────── 팝업 이미지 렌더 ──────────────────────────────

_AMOUNT_RE = re.compile(r"([0-9][0-9,]*)\s*원")
_EMPTY_VALS = ("", "-", "—", "–", "--", "N/A", "n/a", "null", "None")


def guard_receipt_lines(lines: list[str]) -> tuple[list[str], list[dict]]:
    """receipt '항목|값' 줄에서 빈 값('-', 공백)을 자동 경고·보정한다(v1.1.0).
    '총 결제' 등 금액이 있으면 그것을 기준으로 계산: '1회 이용' → 총액, 'N회 이용' → '총액÷N원 × N회'."""
    parsed = []
    for ln in lines:
        if "|" in ln:
            a, b = ln.split("|", 1)
            parsed.append([a.strip(), b.strip()])
        else:
            parsed.append([ln.strip(), None])
    total = None
    for a, b in parsed:
        if b and any(k in a for k in ("총", "합계", "결제", "금액")):
            m = _AMOUNT_RE.search(b)
            if m:
                total = int(m.group(1).replace(",", ""))
    warns: list[dict] = []
    out: list[str] = []
    for a, b in parsed:
        if b is not None and b in _EMPTY_VALS:
            fill = None
            m = re.search(r"(\d+)\s*회", a)
            if total is not None and m:
                n = max(1, int(m.group(1)))
                fill = f"{total:,}원" if n == 1 else f"{total // n:,}원 × {n}회"
            elif total is not None:
                fill = f"{total:,}원"
            else:
                fill = "0원"
            warns.append({"item": a, "was": b, "filled": fill})
            log(f"[duo] ⚠ receipt 빈 값 보정: '{a}' 값 '{b}' → '{fill}'")
            out.append(f"{a}|{fill}")
        else:
            out.append(f"{a}|{b}" if b is not None else a)
    return out, warns


def render_popup_image(pop: dict, job: dict, warnings: list | None = None) -> Image.Image:
    style = (pop.get("style") or "kakao").strip().lower()
    w = int(pop.get("w", 400))
    title = str(pop.get("title") or "")
    lines = [str(x) for x in (pop.get("lines") or [])]
    if style == "receipt":
        lines, warns = guard_receipt_lines(lines)
        if warnings is not None:
            warnings.extend(warns)
    footer = str(pop.get("footer") or "")
    fs = int(pop.get("font_size", 28))
    f_title = get_font(job, int(fs * 0.96))
    f_body = get_font(job, fs)
    f_small = get_font(job, int(fs * 0.68))

    pad = 22
    if style == "kakao":
        bg, fg, sub, head_bg, head_fg = (254, 229, 0), (25, 25, 25), (110, 96, 0), (254, 229, 0), (25, 25, 25)
    elif style == "sms":
        bg, fg, sub, head_bg, head_fg = (255, 255, 255), (20, 24, 34), (110, 118, 130), (47, 107, 255), (255, 255, 255)
    elif style == "receipt":
        bg, fg, sub, head_bg, head_fg = (251, 250, 244), (28, 28, 28), (110, 110, 110), (251, 250, 244), (28, 28, 28)
    else:
        bg, fg, sub, head_bg, head_fg = (20, 20, 24), (255, 255, 255), (190, 190, 196), (20, 20, 24), (255, 255, 255)

    line_h = int(fs * 1.42)
    head_h = int(fs * 1.7) if title else 0
    foot_h = int(fs * 1.35) if footer else 0
    h = pad + head_h + (10 if title else 0) + line_h * max(1, len(lines)) + foot_h + pad
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rad = 26 if style in ("kakao", "sms", "plain") else 8
    d.rounded_rectangle([0, 0, w - 1, h - 1], radius=rad, fill=bg + (242 if style != "receipt" else 250,),
                        outline=(0, 0, 0, 230) if style in ("kakao", "sms", "receipt") else None, width=2)
    y = pad
    if title:
        if style == "sms":
            d.rounded_rectangle([0, 0, w - 1, head_h + pad - 8], radius=rad, fill=head_bg + (255,))
            d.text((pad + 4, pad + 2), title, font=f_title, fill=head_fg)
        else:
            d.text((pad + 4, pad + 2), title, font=f_title, fill=head_fg)
        y += head_h
        if style != "sms":
            d.line([pad, y + 2, w - pad, y + 2], fill=(0, 0, 0, 60), width=2)
        y += 10
    for i, ln in enumerate(lines):
        if style == "receipt" and ln.strip().startswith("-"):
            for xx in range(pad, w - pad, 14):
                d.line([xx, y + line_h // 2, min(xx + 7, w - pad), y + line_h // 2], fill=sub, width=2)
        else:
            # 우측 정렬 표기: "항목|값"
            if style == "receipt" and "|" in ln:
                a, b = ln.split("|", 1)
                d.text((pad + 4, y), a.strip(), font=f_body, fill=fg)
                tw = f_body.getlength(b.strip())
                d.text((w - pad - 4 - tw, y), b.strip(), font=f_body, fill=fg)
            else:
                d.text((pad + 4, y), ln, font=f_body, fill=fg)
        y += line_h
    if footer:
        d.text((pad + 4, h - pad - foot_h + 4), footer, font=f_small, fill=sub)
    return img


# ────────────────────────────── BGM / 오디오 ──────────────────────────────

def compute_voice_activity(mix_len: int, voice: np.ndarray, sr: int = 48000, hop: int = 480):
    """보이스 RMS(10ms hop) → 활동 마스크."""
    mono = voice.mean(axis=1)
    n = min(len(mono), mix_len)
    nhop = (n + hop - 1) // hop
    rms = np.zeros(nhop, np.float32)
    for i in range(nhop):
        seg = mono[i * hop:(i + 1) * hop]
        if seg.size:
            rms[i] = float(np.sqrt(np.mean(seg * seg) + 1e-12))
    db = 20 * np.log10(np.maximum(rms, 1e-9))
    return db  # shape (nhop,)


def build_audio(job: dict, scenes: list[dict], total: float, outdir: Path, sr: int = 48000) -> dict:
    n = int(round(total * sr)) + sr // 10
    voice = np.zeros((n, 2), np.float32)
    per_scene = []
    for sc in scenes:
        if not sc.get("audio_path"):
            continue
        tr = sc.get("speech_trim")
        if tr:
            # v1.1.0: 실제 발화 구간만 잘라 배치(앞 무음 0) — 자막·립싱크가 발화와 1:1
            a = decode_audio(sc["audio_path"], sr, start=float(tr[0]),
                             dur=max(0.05, float(sc.get("audio_dur") or (float(tr[1]) - float(tr[0])))))
            fade_in = 0.004
        else:
            a = decode_audio(sc["audio_path"], sr)
            fade_in = 0.008
        g = 10 ** (float(sc.get("audio_gain_db", 0.0)) / 20.0)
        a = a * g
        # 앞뒤 클릭 방지 페이드
        k = min(len(a) // 4, int(fade_in * sr))
        if k > 0:
            a[:k] *= np.linspace(0, 1, k, dtype=np.float32)[:, None]
            a[-k:] *= np.linspace(1, 0, k, dtype=np.float32)[:, None]
        off = int(round(sc["t0"] * sr))
        end = min(n, off + len(a))
        voice[off:end] += a[: end - off]
        sc["_voice_off"] = off
        sc["_voice_len"] = len(a)
        per_scene.append({"id": sc["id"], "t0": round(sc["t0"], 3), "voice_dur": round(len(a) / sr, 3)})

    # 방금 합성한 보이스로 덕킹·립싱크용 활동 계산
    hop = sr // 100  # 10ms
    vad_db = compute_voice_activity(n, voice, sr, hop)
    duck = dict(DEFAULTS["bgm_duck"])
    duck.update(job.get("bgm_duck") or {})
    thresh = float(duck["thresh_db"])
    active = (vad_db > thresh).astype(np.float32)
    # attack / release 스무딩 (10ms hop)
    att = math.exp(-hop / max(1, int(float(duck["attack"]) * sr)))
    rel = math.exp(-hop / max(1, int(float(duck["release"]) * sr)))
    env = np.zeros_like(active)
    e = 0.0
    for i in range(len(active)):
        coef = att if active[i] > e else rel
        e = active[i] + (e - active[i]) * coef
        env[i] = e
    # 샘플 단위 확장
    env_s = np.repeat(env, hop)[:n]
    if len(env_s) < n:
        env_s = np.pad(env_s, (0, n - len(env_s)))

    # BGM 구간
    bed = np.zeros((n, 2), np.float32)
    seg_meta = []
    for seg in (job.get("bgm_segments") or []):
        tr = resolve_path(seg.get("track"), Path(os.path.expanduser("~")) / "tablet-render" / "engine" / "bgm")
        if not tr or not os.path.exists(tr):
            # 상대 경로를 엔진 bgm 폴더 기준으로도 찾는다
            alt = Path(os.path.expanduser("~")) / "tablet-render" / "engine" / "bgm" / str(seg.get("track") or "")
            tr = str(alt) if alt.exists() else str(tr)
        if not os.path.exists(tr):
            raise ValueError(f"BGM 없음: {seg.get('track')} → {tr}")
        st, en = float(seg.get("start", 0.0)), float(seg.get("end", total))
        st, en = max(0.0, st), min(total, en)
        if en <= st:
            continue
        dur = en - st
        tr_dur = ffprobe_duration(tr)
        tstart = float(seg.get("track_start", 0.0))
        loop = bool(seg.get("loop", True))
        a = decode_audio(tr, sr, start=None if loop and tstart <= 0 else tstart, dur=dur + 0.05, loop=loop and (tstart <= 0))
        if len(a) < int(dur * sr):
            a = np.pad(a, ((0, int(dur * sr) - len(a)), (0, 0)))
        a = a[: int(round(dur * sr))].copy()
        vdb = float(seg.get("volume_db", -19.0))
        a *= 10 ** (vdb / 20.0)
        fin, fout = float(seg.get("fade_in", 0.0)), float(seg.get("fade_out", 0.0))
        if fin > 0:
            k = min(len(a), int(fin * sr))
            if k > 0:
                a[:k] *= np.sin(0.5 * math.pi * np.linspace(0, 1, k, dtype=np.float32))[:, None] ** 2
        if fout > 0:
            k = min(len(a), int(fout * sr))
            if k > 0:
                a[-k:] *= np.cos(0.5 * math.pi * np.linspace(0, 1, k, dtype=np.float32))[:, None] ** 2
        off = int(round(st * sr))
        end = min(n, off + len(a))
        bed[off:end] += a[: end - off]
        seg_meta.append({"track": os.path.basename(tr), "track_path": tr, "start": st, "end": en,
                         "dur": round(dur, 3), "volume_db": vdb, "fade_in": fin, "fade_out": fout,
                         "track_duration": round(tr_dur, 2)})

    # 덕킹 적용
    duck_db = float(duck["duck_db"])
    bed *= (10 ** (duck_db * env_s / 20.0))[:, None]

    # 레벨 실측: 대사 구간에서 BGM 이 보이스보다 몇 dB 아래인지
    def _rms_db(x):
        if x.size == 0:
            return -99.0
        return float(20.0 * np.log10(np.sqrt(np.mean(np.square(x), dtype=np.float64)) + 1e-9))
    am = env_s > 0.5
    if not am.any():
        am = np.ones(n, bool)
    voice_active_db = _rms_db(voice[am])
    bed_ducked_db = _rms_db(bed[am])
    bed_gap_db = _rms_db(bed[~am]) if (~am).any() else -99.0
    bgm_vs_voice_db = bed_ducked_db - voice_active_db

    mix = voice + bed
    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > 0.98:
        mix = mix / peak * 0.98

    mix_wav = outdir / "audio_mix_raw.wav"
    final_wav = outdir / "audio_final.wav"
    voice_wav = outdir / "voice_only.wav"
    write_wav(voice_wav, voice, sr)
    write_wav(mix_wav, mix, sr)

    # loudnorm 2패스 → 목표 -14.0 LUFS / TP -1.1 / LRA 9
    loud = dict(DEFAULTS["loudness"])
    loud.update(job.get("loudness") or {})
    I, TP, LRA = float(loud["i"]), float(loud["tp"]), float(loud["lra"])
    r1 = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(mix_wav), "-af",
              f"loudnorm=I={I}:TP={TP}:LRA={LRA}:print_format=json", "-f", "null", "-"])
    err = r1.stderr.decode("utf-8", "replace")
    mj = re.search(r"\{\s*\"input_i\".*?\}", err, re.S)
    meas = json.loads(mj.group(0)) if mj else {}
    af2 = f"loudnorm=I={I}:TP={TP}:LRA={LRA}"
    if meas:
        af2 += (f":measured_I={meas.get('input_i')}:measured_TP={meas.get('input_tp')}"
                f":measured_LRA={meas.get('input_lra')}:measured_thresh={meas.get('input_thresh')}"
                f":offset={meas.get('target_offset')}:linear=true")
    r2 = run(["ffmpeg", "-y", "-hide_banner", "-nostats", "-i", str(mix_wav), "-af", af2,
              "-ar", str(sr), "-ac", "2", "-c:a", "pcm_s16le", str(final_wav)])
    if r2.returncode != 0 or not final_wav.exists():
        raise RuntimeError("loudnorm 2패스 실패: " + r2.stderr.decode("utf-8", "replace")[:400])

    # 보이스 프레임 엔벨로프(립싱크용) — 립싱크는 장면별 별도 계산
    try:
        gain_db = float(I) - float(meas.get("input_i", I))
    except Exception:  # noqa: BLE001
        gain_db = 0.0
    levels = {"voice_active_rms_dbfs": round(voice_active_db, 2),
              "bgm_ducked_rms_dbfs": round(bed_ducked_db, 2),
              "bgm_gap_rms_dbfs": round(bed_gap_db, 2),
              "bgm_vs_voice_db": round(bgm_vs_voice_db, 2),
              "loudnorm_gain_db": round(gain_db, 2),
              "voice_final_est_dbfs": round(voice_active_db + gain_db, 2),
              "bgm_final_est_dbfs": round(bed_ducked_db + gain_db, 2)}
    log(f"[bgm] 대사 구간 BGM {bgm_vs_voice_db:+.1f} dB vs 보이스 (목표 -18~-20) · "
        f"voice {voice_active_db:.1f} → final≈{voice_active_db + gain_db:.1f} dBFS · "
        f"bgm {bed_ducked_db:.1f} → final≈{bed_ducked_db + gain_db:.1f} dBFS")
    return {"mix_wav": str(mix_wav), "final_wav": str(final_wav), "voice_wav": str(voice_wav),
            "voice_rms_db": vad_db.tolist(), "vad_hop": hop, "vad_sr": sr,
            "duck_env": env.tolist(), "segments": seg_meta, "loudness_measure": meas,
            "levels": levels,
            "target": {"i": I, "tp": TP, "lra": LRA}}


def scene_lip_envelope(sc: dict, sr: int = 48000, fps: int = 24) -> np.ndarray:
    """장면 오디오의 프레임별(1/fps) RMS dB 배열."""
    if not sc.get("audio_path"):
        return np.zeros(0, np.float32)
    tr = sc.get("speech_trim")
    if tr:
        a = decode_audio(sc["audio_path"], sr, start=float(tr[0]),
                         dur=max(0.05, float(sc.get("audio_dur") or (float(tr[1]) - float(tr[0]))))).mean(axis=1)
    else:
        a = decode_audio(sc["audio_path"], sr).mean(axis=1)
    hop = int(round(sr / fps))
    nf = max(1, int(math.ceil(len(a) / hop)))
    out = np.zeros(nf, np.float32)
    for i in range(nf):
        seg = a[i * hop:(i + 1) * hop]
        out[i] = float(np.sqrt(np.mean(seg * seg) + 1e-12)) if seg.size else 0.0
    return 20 * np.log10(np.maximum(out, 1e-9))


def lip_visible(env_db: np.ndarray, i: int, thresh: float = -34.0) -> bool:
    if i < 0 or i >= len(env_db):
        return False
    return float(env_db[i]) > thresh


# ────────────────────────────── 레이어·카메라 수학 ──────────────────────────────

def layer_state(L: dict, tl: float):
    """레이어 로컬 시간 tl 에서 (x, y, alpha) 또는 None(비표시)."""
    t_in = float(L.get("at", 0.0))
    dur = float(L.get("dur", 0.5))
    if tl < t_in:
        return None
    hold = L.get("hold", True)
    exit_at = L.get("exit_at")
    exit_dur = float(L.get("exit_dur", 0.35))
    if exit_at is not None and tl >= exit_at + exit_dur and not L.get("hold_after_exit", False):
        return None
    if (exit_at is None) and (not hold) and tl > t_in + dur + float(L.get("hold_for", 0.0)):
        return None
    u = clamp((tl - t_in) / max(dur, 1e-3), 0.0, 1.0)
    e = ease(L.get("easing", "ease_out"), u)
    fr = L.get("from", L.get("to", [0, 0]))
    to = L.get("to", fr)
    x = float(fr[0]) + (float(to[0]) - float(fr[0])) * e
    y = float(fr[1]) + (float(to[1]) - float(fr[1])) * e
    bounce = float(L.get("bounce", 0.0) or 0.0)
    if bounce and tl > t_in + dur:
        tb = tl - t_in - dur
        bd = max(1e-3, float(L.get("bounce_dur", 0.55)))
        if tb < bd:
            y -= bounce * abs(math.sin(math.pi * tb / bd * 2)) * (1 - tb / bd)
    bob = float(L.get("bob", 0.0) or 0.0)
    if bob and (tl <= t_in + dur + float(L.get("bob_tail", 0.0))):
        y += bob * math.sin(2 * math.pi * float(L.get("bob_freq", 1.8)) * (tl - t_in))
        x += bob * 0.35 * math.cos(2 * math.pi * float(L.get("bob_freq", 1.8)) * (tl - t_in))
    alpha = 1.0
    fi = float(L.get("fade_in", 0.12) or 0.0)
    fo = float(L.get("fade_out", 0.12) or 0.0)
    if fi > 0 and tl - t_in < fi:
        alpha *= (tl - t_in) / fi
    if exit_at is not None and tl >= exit_at:
        ux = clamp((tl - exit_at) / max(1e-3, exit_dur), 0.0, 1.0)
        alpha *= (1 - ux) ** 1.2
        ex = L.get("exit_to")
        if ex:
            x += (float(ex[0]) - x) * ease("ease_in", ux)
            y += (float(ex[1]) - y) * ease("ease_in", ux)
    elif not hold and exit_at is None and tl > t_in + dur - fo:
        alpha *= clamp((t_in + dur - tl) / max(1e-3, fo), 0.0, 1.0)
    return x, y, alpha


def pose_frame_at(P: dict, tl: float) -> int | None:
    """포즈 스왑 — 활성 구간이 아니면 None, 아니면 imgs 인덱스."""
    at = float(P.get("at", 0.0))
    dur = float(P.get("dur", 1.0))
    if tl < at or tl >= at + dur:
        return None
    imgs = P.get("imgs") or []
    if not imgs:
        return None
    seq = P.get("seq") or list(range(len(imgs)))
    dt = tl - at
    fds = P.get("frame_durs")
    if fds:
        acc = 0.0
        k = len(seq) - 1
        for i, fd in enumerate(fds):
            if dt < acc + fd:
                k = i
                break
            acc += fd
    else:
        k = int(dt / max(0.02, float(P.get("frame_dur", 0.25))))
    if P.get("loop", False):
        k = k % len(seq)
    else:
        k = min(k, len(seq) - 1)
    return int(seq[k])


def camera_at(sc: dict, tl: float) -> tuple[float, float, float]:
    """장면 로컬 시간 tl 의 (z, x, y)."""
    dur = max(1e-3, float(sc["dur"]))
    cam = sc.get("camera")
    keys = None
    if isinstance(cam, dict):
        if cam.get("keys"):
            keys = [dict(k) for k in cam["keys"]]
        elif cam.get("from") is not None or cam.get("to") is not None:
            a = dict(cam.get("from") or {}); a["t"] = 0.0
            b = dict(cam.get("to") or {}); b["t"] = float(cam.get("t1", dur))
            keys = [a, b]
        elif cam.get("z") is not None or cam.get("x") is not None:
            keys = [{"t": 0.0, "z": cam.get("z", 1.0), "x": cam.get("x", 0), "y": cam.get("y", 0)}]
    if not keys:
        # 자동 카메라: 미세 push-in (정지 구도 방지 · 자동 검사에서 교체 가능)
        keys = [{"t": 0.0, "z": 1.0, "x": 0.0, "y": 0.0, "easing": "linear"},
                {"t": dur, "z": float(sc.get("auto_push", 1.045)), "x": float(sc.get("auto_pan_x", 0.0)), "y": 0.0}]
    keys.sort(key=lambda k: float(k.get("t", 0.0)))
    z = float(keys[0].get("z", 1.0)); x = float(keys[0].get("x", 0.0)); y = float(keys[0].get("y", 0.0))
    if tl <= float(keys[0].get("t", 0.0)):
        pass
    elif tl >= float(keys[-1].get("t", dur)):
        z = float(keys[-1].get("z", 1.0)); x = float(keys[-1].get("x", 0.0)); y = float(keys[-1].get("y", 0.0))
    else:
        for i in range(len(keys) - 1):
            k0, k1 = keys[i], keys[i + 1]
            t0, t1 = float(k0.get("t", 0.0)), float(k1.get("t", dur))
            if t0 <= tl <= t1 and t1 > t0:
                u = (tl - t0) / (t1 - t0)
                e = ease(k1.get("easing") or k0.get("easing") or "ease_in_out", u)
                z = float(k0.get("z", 1.0)) + (float(k1.get("z", 1.0)) - float(k0.get("z", 1.0))) * e
                x = float(k0.get("x", 0.0)) + (float(k1.get("x", 0.0)) - float(k0.get("x", 0.0))) * e
                y = float(k0.get("y", 0.0)) + (float(k1.get("y", 0.0)) - float(k0.get("y", 0.0))) * e
                break
    # 컷 펀치(0.28초 스케일 범프) — 정지 구도 비트용
    for p in (sc.get("punch_at") or []):
        dt = tl - float(p)
        if 0 <= dt < 0.28:
            z += 0.035 * (1 - dt / 0.28)
    return max(1.0, z), x, y


# ────────────────────────────── 자동 연출(리듬 보장) ──────────────────────────────

def scene_visual_events(sc: dict) -> list[tuple[float, float]]:
    """장면 로컬 시간 기준 '시각 변화가 있는 구간' 목록."""
    dur = float(sc["dur"])
    ev: list[tuple[float, float]] = []
    # 카메라: 정지 키가 아니면 '계속 변화'로 본다
    cam = sc.get("camera")
    moving = False
    if isinstance(cam, dict):
        if cam.get("keys"):
            ks = cam["keys"]
            zs = {(round(float(k.get("z", 1.0)), 4), round(float(k.get("x", 0)), 2), round(float(k.get("y", 0)), 2)) for k in ks}
            moving = len(zs) > 1
        elif cam.get("from") is not None or cam.get("to") is not None:
            fr = cam.get("from") or {}; to = cam.get("to") or {}
            moving = any(abs(float(fr.get(k, d)) - float(to.get(k, d))) > 1e-4
                         for k, d in (("z", 1.0), ("x", 0.0), ("y", 0.0)))
        elif cam.get("z") is not None or cam.get("x") is not None:
            moving = False
    else:
        moving = True  # 자동 push-in
    if moving:
        ev.append((0.0, dur))
    for p in (sc.get("punch_at") or []):
        ev.append((float(p), float(p) + 0.28))
    for L in (sc.get("layers") or []):
        a = float(L.get("at", 0.0)); d = float(L.get("dur", 0.5))
        ev.append((a, min(dur, a + d)))
        if L.get("hold", True):
            ev.append((min(dur, a + d), dur))
        if L.get("exit_at") is not None:
            ev.append((float(L["exit_at"]), min(dur, float(L["exit_at"]) + float(L.get("exit_dur", 0.35)))))
    for P in (sc.get("pose_frames") or []):
        a = float(P.get("at", 0.0)); d = float(P.get("dur", 1.0))
        ev.append((a, min(dur, a + d)))
    for h in (sc.get("hud") or []):
        a = float(h.get("at", 0.0)); d = float(h.get("dur", 1.0))
        ev.append((a, min(dur, a + d)))
    for p in (sc.get("popups") or []):
        a = float(p.get("at", 0.0)); d = float(p.get("dur", 1.5))
        ev.append((a, min(dur, a + d)))
    # v1.2.0: 생각 구름 · 몽타주 버스트 · 분할 화면도 시각 요소
    for tc in (sc.get("thought_cloud") or []):
        a = float(tc.get("at", 0.0)); d = float(tc.get("dur", 1.8))
        ev.append((a, min(dur, a + d)))
    for b in (sc.get("montage_burst") or []):
        a = float(b.get("at", 0.0)); d = float(b.get("dur", 2.4))
        ev.append((a, min(dur, a + d)))
    if sc.get("split_screen"):
        ev.append((0.0, dur))
    if sc.get("audio_path") or sc.get("text"):
        # 대사·자막 구간은 텍스트/입 움직임이 있는 구간
        ev.append((0.0, min(dur, (sc.get("audio_dur") or dur))))
    return ev


def apply_auto_director(scenes: list[dict], job: dict) -> list[dict]:
    """정지 구도가 max_static_s 를 넘지 않도록 자동 비트를 보강하고 기록한다."""
    max_static = float(job.get("max_static_s", 4.0))
    notes = []
    for sc in scenes:
        dur = float(sc["dur"])
        ev = scene_visual_events(sc)
        # 커버되지 않는 구간 찾기 (0.05s 격자)
        step = 0.05
        n = int(math.ceil(dur / step))
        cov = np.zeros(n, bool)
        for a, b in ev:
            i0 = int(max(0, math.floor(a / step))); i1 = int(min(n, math.ceil(b / step)))
            cov[i0:i1] = True
        # v1.2.0: dramatic_hold / silence_drop(의도된 정지·무음) 구간은 자동 펀치 비트를 넣지 않는다
        wv, _wv_inv = scene_waiver_windows(sc, local=True)
        for w in wv:
            i0 = int(max(0, math.floor(w["a"] / step))); i1 = int(min(n, math.ceil(w["b"] / step)))
            cov[i0:i1] = True
        if wv:
            notes.append({"scene": sc["id"], "waiver_windows": [[round(w["a"], 2), round(w["b"], 2)] for w in wv],
                          "kinds": sorted({w["kind"] for w in wv})})
        punch_at = list(sc.get("punch_at") or [])
        t = max_static - 0.6
        while t < dur - 0.3:
            i = int(t / step)
            if i < n and not cov[i]:
                # 펀치 비트 삽입
                punch_at.append(round(t, 2))
                i0 = int(t / step); i1 = min(n, int((t + 0.28) / step) + 1)
                cov[i0:i1] = True
                notes.append({"scene": sc["id"], "auto_punch_at": round(t, 2)})
                t += max_static - 0.6
            else:
                t += 0.25
        if punch_at:
            sc["punch_at"] = sorted(set(float(p) for p in punch_at))
        # 전부 빈 배경(무대사·무요소) 장면 장기 정지 차단
        if dur > float(job.get("max_blank_s", 10.0)) and not (
                sc.get("text") or sc.get("layers") or sc.get("hud") or sc.get("popups")
                or sc.get("pose_frames") or sc.get("speaker")):
            notes.append({"scene": sc["id"], "warn": "blank_long", "dur": dur})
    return notes


def manifest_rhythm_check(scenes: list[dict], job: dict) -> dict:
    max_static = float(job.get("max_static_s", 4.0))
    hard = float(job.get("hard_static_s", 5.0))
    # 전역 시간축에서 시각 변화 구간 합집합 → 최장 공백
    total = scenes[-1]["t0"] + scenes[-1]["dur"]
    step = 0.05
    n = int(math.ceil(total / step))
    cov = np.zeros(n, bool)
    gaps = []
    waived: list[dict] = []
    invalid: list[dict] = []
    for s_i, sc in enumerate(scenes):
        for a, b in scene_visual_events(sc):
            cov[int(max(0, math.floor((sc["t0"] + a) / step))):int(min(n, math.ceil((sc["t0"] + b) / step)))] = True
        # 컷 전환 자체는 시각 변화(하드컷)
        i = int(sc["t0"] / step)
        if i < n:
            cov[i] = True
        # v1.2.0: dramatic_hold / silence_drop(의도된 정지·무음) 허용
        wv, inv = scene_waiver_windows(sc, local=False)
        for w in wv:
            i0 = int(max(0, math.floor(w["a"] / step))); i1 = int(min(n, math.ceil(w["b"] / step)))
            cov[i0:i1] = True
            ww = dict(w); ww["scene"] = sc.get("id"); waived.append(ww)
        for w in inv:
            ww = dict(w); ww["scene"] = sc.get("id"); invalid.append(ww)
    # 최장 미커버 구간
    longest = 0.0; cur = 0; run_start = 0
    for i in range(n):
        if not cov[i]:
            if cur == 0:
                run_start = i
            cur += 1
            if cur * step > longest:
                longest = cur * step
                gaps = [(round(run_start * step, 2), round(i * step, 2))]
        else:
            cur = 0
    return {"longest_static_no_event_s": round(longest, 2), "max_static_s": max_static,
            "hard_static_s": hard, "pass": longest <= hard, "longest_gap": gaps,
            "waived": waived, "invalid_waivers": invalid}


# ────────────────────────────── 프레임 합성기 ──────────────────────────────

class DuoRenderer:
    def __init__(self, job: dict, scenes: list[dict], outdir: Path, lip_envs: dict):
        self.job = job
        self.scenes = scenes
        self.outdir = outdir
        self.W, self.H, self.fps = job["width"], job["height"], job["fps"]
        self.t_starts = [s["t0"] for s in scenes]
        self.total = scenes[-1]["t0"] + scenes[-1]["dur"]
        self.nframes = int(round(self.total * self.fps))
        self.lip_envs = lip_envs
        # 립싱크 문턱: 오디오별 상대 문턱(최대치 - rel_db) — 클립마다 녹음 레벨이 달라 절대값은 안 맞는다
        self.lip_thr: dict[str, float] = {}
        for sc in scenes:
            ls = sc.get("lip_sync")
            env = lip_envs.get(sc["id"])
            if isinstance(ls, dict) and env is not None and len(env) > 0:
                if ls.get("thresh") is not None:
                    self.lip_thr[sc["id"]] = float(ls["thresh"])
                else:
                    self.lip_thr[sc["id"]] = float(max(float(np.max(env)) - float(ls.get("rel_db", 25.0)), -60.0))
        self._plates: dict[str, tuple[Image.Image, Image.Image, np.ndarray | None]] = {}
        self._sprites: dict[str, Image.Image] = {}
        self._sub_cache: dict = {}
        self._popup_cache: dict = {}
        self._hud_layers: dict = {}
        self.receipt_warnings: list[dict] = []
        self._lip_cache: dict = {}
        self._skin_cache: dict = {}
        # v1.2.0 캐시·상태
        self._cloud_cache: dict = {}
        self._burst_cache: dict = {}
        self._cutout_cache: dict = {}
        self.outro = job.get("_outro_cutout")
        self.job_mood = job.get("color_mood", "none")
        # 하단 14% 암부 그라데이션 마스크(행별 알파)
        r = float(job.get("bottom_grad_ratio", 0.14))
        y0 = int(round(self.H * (1 - r)))
        rows = np.arange(self.H, dtype=np.float32)
        t = np.clip((rows - y0) / max(1.0, (self.H - 1 - y0)), 0, 1)
        alpha = (float(job.get("bottom_grad_alpha", 0.80)) * (t ** 1.15) * 255).astype(np.uint8)
        self.grad_alpha = np.where(np.arange(self.H) >= y0, alpha, 0).astype(np.uint8)[:, None]

    # ── 자산 로드 ──
    def plate(self, sc: dict):
        ss = sc.get("split_screen")
        if isinstance(ss, dict):
            ls = ss.get("left") or {}; rs = ss.get("right") or {}
            key = "split|" + repr((ls.get("plate"), rs.get("plate"), ss.get("ratio"), ss.get("divider_width"),
                                    ss.get("divider_color"), ss.get("divider_alpha"),
                                    repr(ls.get("crop")), repr(rs.get("crop")), ls.get("zoom"), rs.get("zoom"),
                                    repr(ls.get("focus")), repr(rs.get("focus"))))
            if key not in self._plates:
                lim = Image.open(ls["plate"]) if ls.get("plate") else Image.new("RGB", (self.W, self.H), (0, 0, 0))
                rim = Image.open(rs["plate"]) if rs.get("plate") else Image.new("RGB", (self.W, self.H), (0, 0, 0))
                try:
                    base = compose_split_screen(lim, rim, self.W, self.H, ss)
                finally:
                    lim.close(); rim.close()
                gray = np.asarray(base.convert("L").resize((160, 90)), dtype=np.float32)
                energy = _plate_gray(gray)
                self._plates[key] = (base, base, energy)
            return self._plates[key]
        key = sc.get("plate_path") or "__color__"
        if key not in self._plates:
            if sc.get("plate_path"):
                im = Image.open(sc["plate_path"]).convert("RGB")
                if im.size != (self.W, self.H):
                    im = im.resize((self.W, self.H), Image.LANCZOS)
                base = im
                gray = np.asarray(im.convert("L").resize((160, 90)), dtype=np.float32)
                energy = _plate_gray(gray)
            else:
                c = tuple(_hex(sc.get("color") or "#101014"))
                base = Image.new("RGB", (self.W, self.H), c)
                energy = None
            self._plates[key] = (base, base, energy)
        return self._plates[key]

    # ── v1.2.0: 몽타주 버스트 플레이트 · 생각 구름 · 아웃트로 컷아웃 ──
    def burst_plate(self, path: str, zoom: float = 1.0, shake=(0.0, 0.0)) -> Image.Image:
        key = f"burst|{path}"
        if key not in self._burst_cache:
            im = Image.open(path).convert("RGB")
            self._burst_cache[key] = _fit_cover(im, self.W, self.H)
            im.close()
        base = self._burst_cache[key]
        return self._zoom_shift(base, zoom, shake[0], shake[1])

    def _zoom_shift(self, base: Image.Image, zoom: float = 1.0, dx: float = 0.0, dy: float = 0.0) -> Image.Image:
        z = max(1.0, float(zoom))
        if abs(z - 1.0) < 1e-4 and abs(dx) < 0.5 and abs(dy) < 0.5:
            return base
        zw = max(self.W, int(round(self.W * z)))
        zh = max(self.H, int(round(self.H * z)))
        big = base if (zw, zh) == base.size else base.resize((zw, zh), Image.BILINEAR)
        left = int(round(clamp((zw - self.W) / 2.0 + dx, 0, max(0, zw - self.W))))
        top = int(round(clamp((zh - self.H) / 2.0 + dy, 0, max(0, zh - self.H))))
        return big.crop((left, top, left + self.W, top + self.H))

    def cloud_image(self, key: str, spec: dict) -> Image.Image:
        if key not in self._cloud_cache:
            self._cloud_cache[key] = render_thought_cloud(spec, self.job)
        return self._cloud_cache[key]

    def cutout_image(self, path: str) -> Image.Image:
        if path not in self._cutout_cache:
            self._cutout_cache[path] = Image.open(path).convert("RGBA")
        return self._cutout_cache[path]

    def flavor_mood(self, sc: dict):
        """장면 무드(장면 지정 우선, 없으면 job.color_mood)."""
        v = sc.get("color_mood")
        return self.job_mood if v is None else v

    def sprite(self, path: str, scale: float = 1.0, w: int | None = None, h: int | None = None) -> Image.Image:
        key = f"{path}|{scale}|{w}|{h}"
        if key not in self._sprites:
            im = Image.open(path).convert("RGBA")
            if w or h:
                nw = int(w) if w else int(round(im.width * h / im.height))
                nh = int(h) if h else int(round(im.height * nw / im.width))
                im = im.resize((max(1, nw), max(1, nh)), Image.LANCZOS)
            elif scale and abs(scale - 1.0) > 1e-3:
                im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS)
            self._sprites[key] = im
        return self._sprites[key]

    # ── 카메라 플레이트 ──
    def cam_geom(self, sc: dict, tl: float) -> tuple[float, int, int]:
        """(z, left, top) — 프레임 = 플레이트*z - (left, top)."""
        z, x, y = camera_at(sc, tl)
        zw, zh = int(round(self.W * z)), int(round(self.H * z))
        cx = zw / 2.0 + x
        cy = zh / 2.0 + y
        left = int(round(clamp(cx - self.W / 2.0, 0, max(0, zw - self.W))))
        top = int(round(clamp(cy - self.H / 2.0, 0, max(0, zh - self.H))))
        return z, left, top

    def map_plate_to_frame(self, cx: float, cy: float, geom) -> tuple[float, float]:
        """플레이트(1280x720 기준) 좌표 → 현재 카메라 프레임 좌표."""
        z, left, top = geom
        return cx * z - left, cy * z - top

    def plate_frame(self, sc: dict, tl: float, geom=None) -> Image.Image:
        base, _, _ = self.plate(sc)
        if geom is None:
            z, x, y = camera_at(sc, tl)
            zw, zh = int(round(self.W * z)), int(round(self.H * z))
            cx = zw / 2.0 + x
            cy = zh / 2.0 + y
            left = int(round(clamp(cx - self.W / 2.0, 0, max(0, zw - self.W))))
            top = int(round(clamp(cy - self.H / 2.0, 0, max(0, zh - self.H))))
        else:
            z, left, top = geom
        if abs(z - 1.0) < 1e-4 and left == 0 and top == 0:
            return base.copy()
        zw, zh = int(round(self.W * z)), int(round(self.H * z))
        big = base.resize((zw, zh), Image.BILINEAR if z > 1.25 else Image.BICUBIC)
        return big.crop((left, top, left + self.W, top + self.H))

    # ── 입 패치 (v1.1.0: 페더링 + 주변 피부색 매칭) ──
    def _plate_skin(self, plate_path: str | None):
        if not plate_path:
            return None
        if plate_path in self._skin_cache:
            return self._skin_cache[plate_path]
        im = Image.open(plate_path).convert("RGB")
        if im.size != (self.W, self.H):
            im = im.resize((self.W, self.H), Image.LANCZOS)
        arr = np.asarray(im).astype(np.float32)
        m = arr.min(axis=2) > 235
        skin = np.median(arr[m], axis=0) if int(m.sum()) > 200 else None
        self._skin_cache[plate_path] = skin
        return skin

    def lip_sprite(self, patch_path: str, feather: float = 5.0, skin_match: bool = True,
                   plate_path: str | None = None) -> Image.Image:
        key = f"lip|{patch_path}|{feather:.1f}|{int(bool(skin_match))}|{plate_path}"
        if key in self._lip_cache:
            return self._lip_cache[key]
        im = Image.open(patch_path).convert("RGBA")
        arr = np.asarray(im).astype(np.float32)
        rgb = arr[:, :, :3].copy()
        al = arr[:, :, 3].copy()
        if skin_match:
            plate_skin = self._plate_skin(plate_path)
            skinlike = (al > 128) & (rgb.min(axis=2) > 215)
            if plate_skin is not None and int(skinlike.sum()) > 50:
                patch_skin = np.median(rgb[skinlike], axis=0)
                d = plate_skin - patch_skin
                if float(np.abs(d).max()) > 1.0:
                    w = np.clip((rgb.min(axis=2) - 195.0) / 40.0, 0.0, 1.0)[:, :, None]
                    rgb = np.clip(rgb + d[None, None, :] * w, 0, 255)
        if feather and feather > 0:
            a_im = Image.fromarray(al.astype(np.uint8), "L").filter(
                ImageFilter.GaussianBlur(radius=max(0.5, float(feather) * 0.55)))
            al = np.asarray(a_im).astype(np.float32)
            if al.shape[0] > 2 and al.shape[1] > 2:
                al[0, :] = 0; al[-1, :] = 0; al[:, 0] = 0; al[:, -1] = 0
        out = Image.fromarray(np.dstack([rgb, al]).astype(np.uint8), "RGBA")
        self._lip_cache[key] = out
        return out

    # ── 자막 이미지 캐시 ──
    def sub_image(self, cue: dict) -> tuple[Image.Image, tuple[int, int]]:
        style = str(self.job.get("sub_style") or "gradient").strip().lower()
        key = (cue["text"], cue.get("speaker") or "", style)
        if key in self._sub_cache:
            return self._sub_cache[key]
        if style == "cinema_bar":
            return self._sub_image_cinema_bar(cue, key)
        job = self.job
        W, H = self.W, self.H
        size = int(round(job["sub_size"] * job.get("sub_scale", 1.0)))
        font = get_font(job, size)
        fill = _hex(job.get("sub_color", "#FFFFFF"))
        oc = _hex(job.get("sub_outline_color", "#000000"))
        sw = int(job.get("sub_stroke", 5))
        pad = sw * 2 + 10
        text = cue["text"]
        bb = font.getbbox(text)
        tw, th = int(bb[2] - bb[0]), int(bb[3] - bb[1])
        img = Image.new("RGBA", (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        tx, ty = pad - int(bb[0]), pad - int(bb[1])
        # 미세 그림자
        d.text((tx + 3, ty + 4), text, font=font, fill=(0, 0, 0, 150))
        # 깔끔한 검정 외곽선 + 흰 글씨
        d.text((tx, ty), text, font=font, fill=fill + (255,), stroke_width=sw, stroke_fill=oc + (255,))
        if job.get("speaker_label", True) and cue.get("speaker"):
            fs = get_font(job, max(12, int(round(size * 0.46))))
            lab = f"— {cue['speaker']} —"
            lbb = fs.getbbox(lab)
            lw, lh = int(lbb[2] - lbb[0]), int(lbb[3] - lbb[1])
            lpad = 12
            limg = Image.new("RGBA", (lw + lpad * 2, lh + lpad * 2), (0, 0, 0, 0))
            ld = ImageDraw.Draw(limg)
            lx, ly = lpad - int(lbb[0]), lpad - int(lbb[1])
            ld.text((lx + 2, ly + 2), lab, font=fs, fill=(0, 0, 0, 150))
            ld.text((lx, ly), lab, font=fs, fill=(255, 255, 255, 240), stroke_width=3, stroke_fill=(0, 0, 0, 255))
            cw = max(img.width, limg.width)
            gap = 2
            ch = limg.height + img.height - 12 + gap
            canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            # v1.1.0: 화자 라벨을 자막 줄 바로 위 "가운데 정렬"
            canvas.paste(limg, ((cw - limg.width) // 2, 0), limg)
            canvas.paste(img, ((cw - img.width) // 2, limg.height - 12 + gap), img)
            img = canvas
        x = int((W - img.width) // 2)
        bm = job.get("sub_bottom_margin", 0.055)
        bm_px = round(H * float(bm)) if float(bm) <= 1.0 else round(float(bm))
        y = max(0, int(H - bm_px - img.height))
        self._sub_cache[key] = (img, (x, y))
        return img, (x, y)

    def _sub_image_cinema_bar(self, cue: dict, key) -> tuple[Image.Image, tuple[int, int]]:
        """v1.2.0 sub_style cinema_bar — 얇은 전폭 반투명 검정 바 + 또렷한 1줄 흰 고딕 자막."""
        job = self.job
        W, H = self.W, self.H
        size = int(round(job["sub_size"] * job.get("sub_scale", 1.0)))
        font = get_font(job, size)
        text = cue["text"]
        fill = _hex(job.get("sub_color", "#FFFFFF"))
        oc = _hex(job.get("sub_outline_color", "#000000"))
        sw = int(cue.get("stroke") or job.get("bar_text_stroke", 2))
        bar_alpha = int(clamp(float(job.get("bar_alpha", 150)), 0, 255))
        pad_y = max(6, int(round(size * float(job.get("bar_pad_y", 0.34)))))
        bb = font.getbbox(text)
        tw, th = int(bb[2] - bb[0]), int(bb[3] - bb[1])
        bar_h = th + pad_y * 2
        label = None
        lfont = None
        lab_h = 0
        if job.get("speaker_label", True) and cue.get("speaker"):
            label = f"— {cue['speaker']} —"
            lfont = get_font(job, max(12, int(round(size * 0.46))))
            lbb = lfont.getbbox(label)
            lab_h = int(lbb[3] - lbb[1]) + 16
        img = Image.new("RGBA", (W, bar_h + lab_h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        # 얇은 전폭 반투명 검정 바
        d.rectangle([0, lab_h, W, lab_h + bar_h - 1], fill=(0, 0, 0, bar_alpha))
        if job.get("bar_hairline", True):
            d.line([0, lab_h, W - 1, lab_h], fill=(255, 255, 255, 40), width=1)
        # 또렷한 1줄 흰 고딕 자막(가운데 정렬)
        tx = int(round((W - tw) / 2.0)) - int(bb[0])
        ty = lab_h + pad_y - int(bb[1])
        if sw > 0:
            d.text((tx + 1, ty + 2), text, font=font, fill=(0, 0, 0, 110))
            d.text((tx, ty), text, font=font, fill=fill + (255,), stroke_width=sw, stroke_fill=oc + (255,))
        else:
            d.text((tx, ty), text, font=font, fill=fill + (255,))
        if label and lfont is not None:
            lbb = lfont.getbbox(label)
            lw = int(lbb[2] - lbb[0]); lh = int(lbb[3] - lbb[1])
            lx = int(round((W - lw) / 2.0)) - int(lbb[0])
            ly = max(0, (lab_h - lh) // 2 - int(lbb[1]) - 2)
            d.text((lx + 2, ly + 2), label, font=lfont, fill=(0, 0, 0, 150))
            d.text((lx, ly), label, font=lfont, fill=(255, 255, 255, 235), stroke_width=2, stroke_fill=(0, 0, 0, 255))
        bm = job.get("sub_bottom_margin", 0.055)
        bm_px = round(H * float(bm)) if float(bm) <= 1.0 else round(float(bm))
        y = max(0, int(H - bm_px - img.height))
        self._sub_cache[key] = (img, (0, y))
        return img, (0, y)

    # ── 팝업 ──
    def popup_image(self, key: str, pop: dict) -> Image.Image:
        if key not in self._popup_cache:
            self._popup_cache[key] = render_popup_image(pop, self.job, warnings=self.receipt_warnings)
        return self._popup_cache[key]

    # ── 프레임 ──
    def frame(self, n: int) -> Image.Image:
        t = n / self.fps
        si = bisect.bisect_right(self.t_starts, t + 1e-9) - 1
        si = max(0, min(len(self.scenes) - 1, si))
        sc = self.scenes[si]
        tl = t - sc["t0"]
        job, W, H = self.job, self.W, self.H
        geom = self.cam_geom(sc, tl)

        img = self.plate_frame(sc, tl, geom)

        # v1.2.0: montage_burst 상태(활성 버스트) — 플레이트 스왑·줌 펀치·셰이크·플래시·낙하 카운터
        burst_states = []
        for b in (sc.get("montage_burst") or []):
            bs = montage_burst_state(b, tl)
            if bs is not None:
                burst_states.append((b, bs))
        if burst_states:
            b0, bs0 = burst_states[0]
            if bs0.get("plate"):
                img = self.burst_plate(bs0["plate"], zoom=float(bs0.get("zoom", 1.0)),
                                       shake=bs0.get("shake", (0.0, 0.0)))
            else:
                sh = bs0.get("shake", (0.0, 0.0))
                img = self._zoom_shift(img, float(bs0.get("zoom", 1.0)), float(sh[0]), float(sh[1]))

        # v1.2.0: 장면 색온도/무드 틴트 패스 (기본 none → 변화 없음)
        mood = self.flavor_mood(sc)
        if mood not in (None, "none"):
            img = apply_color_mood(img, mood)

        # 립싱크 입 패치 (v1.1.0: 페더링·피부색 매칭·카메라 추적)
        ls = sc.get("lip_sync")
        if isinstance(ls, dict) and ls.get("patch"):
            env = self.lip_envs.get(sc["id"])
            if env is not None and len(env) > 0:
                fi = int(round(tl * self.fps))
                if 0 <= fi < len(env):
                    thr = self.lip_thr.get(sc["id"], -32.0)
                    if float(env[fi]) > thr:
                        feather = float(ls.get("feather", job.get("lip_feather", 5.0)))
                        smatch = bool(ls.get("skin_match", job.get("lip_skin_match", True)))
                        patch = self.lip_sprite(ls["patch"], feather=feather, skin_match=smatch,
                                                plate_path=sc.get("plate_path"))
                        sc_scale = float(ls.get("scale", 1.0))
                        if ls.get("follow_camera", True):
                            fz = geom[0]
                            pw = max(1, int(round(patch.width * sc_scale * fz)))
                            ph = max(1, int(round(patch.height * sc_scale * fz)))
                            if (pw, ph) != patch.size:
                                patch = patch.resize((pw, ph), Image.BILINEAR)
                            fx, fy = self.map_plate_to_frame(float(ls["cx"]), float(ls["cy"]), geom)
                            px = int(round(fx - pw / 2.0))
                            py = int(round(fy - ph / 2.0))
                        else:
                            if abs(sc_scale - 1.0) > 1e-3:
                                patch = patch.resize((max(1, int(round(patch.width * sc_scale))),
                                                      max(1, int(round(patch.height * sc_scale)))), Image.BILINEAR)
                            px = int(round(float(ls["cx"]) - patch.width / 2.0))
                            py = int(round(float(ls["cy"]) - patch.height / 2.0))
                        img.paste(patch, (px, py), patch)

        # 레이어 (2D 트윈 슬라이드)
        for L in (sc.get("layers") or []):
            st = layer_state(L, tl)
            if st is None or not L.get("img"):
                continue
            x, y, a = st
            spr = self.sprite(L["img"], scale=float(L.get("scale", 1.0)), w=L.get("w"), h=L.get("h"))
            px = int(round(x - (spr.width / 2 if L.get("anchor", "center") == "center" else 0)))
            py = int(round(y - (spr.height / 2 if L.get("anchor", "center") == "center" else 0)))
            if a < 0.999:
                aa = spr.split()[3].point(lambda v, f=max(0.0, a): int(v * f))
                img.paste(spr, (px, py), aa)
            else:
                img.paste(spr, (px, py), spr)

        # 포즈 스왑 (2~3장 키프레임)
        for P in (sc.get("pose_frames") or []):
            idx = pose_frame_at(P, tl)
            if idx is None:
                continue
            imgs = P.get("imgs") or []
            if idx < 0 or idx >= len(imgs):
                continue
            spr = self.sprite(imgs[idx], scale=float(P.get("scale", 1.0)), w=P.get("w"), h=P.get("h"))
            # 팝 등장(0.14s) 스케일 범프
            dt = tl - float(P.get("at", 0.0))
            if dt < 0.14:
                k = 0.86 + 0.14 * ease("back_out", dt / 0.14)
                spr2 = spr.resize((max(1, int(spr.width * k)), max(1, int(spr.height * k))), Image.BILINEAR)
                spr = spr2
            cx, cy = float(P.get("x", W / 2)), float(P.get("y", H / 2))
            img.paste(spr, (int(round(cx - spr.width / 2)), int(round(cy - spr.height / 2))), spr)

        # v1.2.0: 생각/기억 구름 버블 (팝 ease-in/out 애니메이션)
        for ci, tc in enumerate(sc.get("thought_cloud") or []):
            cst = thought_cloud_state(tc, tl)
            if cst is None:
                continue
            cim = self.cloud_image(f"{sc['id']}#cloud{ci}", tc)
            k_sc = max(0.05, float(cst["scale"]))
            if abs(k_sc - 1.0) > 0.002:
                cim2 = cim.resize((max(1, int(round(cim.width * k_sc))), max(1, int(round(cim.height * k_sc)))),
                                  Image.BILINEAR)
            else:
                cim2 = cim
            cxp = float(tc.get("x", W / 2)); cyp = float(tc.get("y", H * 0.40))
            alpha = float(cst["alpha"])
            px = int(round(cxp - cim2.width / 2.0)); py = int(round(cyp - cim2.height / 2.0))
            if alpha < 0.999:
                aa = cim2.split()[3].point(lambda v, f=max(0.0, alpha): int(v * f))
                img.paste(cim2, (px, py), aa)
            else:
                img.paste(cim2, (px, py), cim2)

        # 팝업 (얼굴 회피)
        for pi, pop in enumerate(sc.get("popups") or []):
            a0 = float(pop.get("at", 0.0)); d = float(pop.get("dur", 1.5))
            if tl < a0 or tl >= a0 + d:
                continue
            key = f"{sc['id']}#{pi}"
            pim = self.popup_image(key, pop)
            pos = self._popup_pos(sc, pi, pop, pim)
            ent = float(pop.get("enter_dur", 0.28)); ex = float(pop.get("exit_dur", 0.22))
            dx = dy = 0.0
            alpha = 1.0
            if tl - a0 < ent:
                u = (tl - a0) / ent; e = ease("ease_out", u)
                alpha = e
                sdir = pop.get("slide_from", "bottom")
                k = (1 - e) * 34
                if sdir == "bottom":
                    dy = k
                elif sdir == "top":
                    dy = -k
                elif sdir == "left":
                    dx = -k
                else:
                    dx = k
            elif tl > a0 + d - ex:
                u = (tl - (a0 + d - ex)) / ex
                alpha = 1 - ease("ease_in", u)
            px = int(pos["x"] + dx); py = int(pos["y"] + dy)
            if alpha < 0.999:
                aa = pim.split()[3].point(lambda v, f=max(0.0, alpha): int(v * f))
                img.paste(pim, (px, py), aa)
            else:
                img.paste(pim, (px, py), pim)

        # v1.2.0: 몽타주 버스트 컷 플래시
        flash = max([float(bs.get("flash", 0.0)) for _, bs in burst_states] or [0.0])
        if flash > 0.001 and burst_states:
            gain = float(burst_states[0][0].get("flash_gain", 0.85))
            fc = _hex(burst_states[0][0].get("flash_color") or "#FFFFFF")
            img = Image.blend(img, Image.new("RGB", (W, H), fc), min(0.95, flash * gain))

        # 하단 14% 암부 그라데이션
        arr = np.asarray(img).astype(np.float32)
        ga = self.grad_alpha.astype(np.float32) / 255.0
        if ga.max() > 0:
            arr *= (1.0 - ga[:, :, None] * np.ones((1, 3), np.float32))
            img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")

        # 자막
        for cue in (sc.get("cues") or []):
            if cue["start"] <= t < cue["end"]:
                simg, (sx, sy) = self.sub_image(cue)
                img.paste(simg, (sx, sy), simg)

        # HUD
        active_hud = []
        for h in (sc.get("hud") or []):
            s = hud_value(h, tl)
            if s is not None:
                active_hud.append((h, s))
        # v1.2.0: 몽타주 버스트 낙하 카운터도 HUD 레이어로 그린다
        burst_huds = []
        for b, bs in burst_states:
            if bs.get("counter_text") is not None:
                hs = {"type": "text", "mode": "burst_counter", "at": float(b.get("at", 0.0)),
                      "value": bs["counter_text"], "label": b.get("counter_label"),
                      "x": b.get("counter_x", 56), "y": b.get("counter_y", 44),
                      "font_size": b.get("counter_font_size", 58), "color": b.get("counter_color", "#FFD400"),
                      "style": b.get("counter_style", "badge")}
                burst_huds.append((hs, bs["counter_text"]))
        if active_hud or burst_huds:
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            for h, s in active_hud + burst_huds:
                self._draw_hud(d, h, s, tl)
            img.paste(ov, (0, 0), ov)

        # v1.2.0: 아웃트로 컷아웃 — 블랙아웃 페이드 → 순수 검정 + 중앙 얼굴 컷아웃
        oc = self.outro
        if oc:
            ost = outro_state(oc, t)
            if ost is not None:
                bgc = _hex(oc.get("bg", "#000000"))
                if ost["phase"] == "blackout":
                    img = Image.blend(img, Image.new("RGB", (W, H), bgc), float(ost["fade"]))
                else:
                    img = Image.new("RGB", (W, H), bgc)
                    cut = self.cutout_image(oc["path"])
                    th = max(1, int(round(H * oc["size"] * float(ost["scale"]))))
                    tw = max(1, int(round(cut.width * th / max(1, cut.height))))
                    cim = cut.resize((tw, th), Image.BILINEAR)
                    ca = float(ost["cutout_alpha"])
                    if ca < 0.999:
                        cim = cim.copy()
                        cim.putalpha(cim.split()[3].point(lambda v, f=max(0.0, ca): int(v * f)))
                    cxp = int(round(W * oc["x"] - tw / 2.0))
                    cyp = int(round(H * oc["y"] - th / 2.0))
                    img.paste(cim, (cxp, cyp), cim)
                    if oc.get("label"):
                        lf = get_font(self.job, int(oc.get("label_size", 30)))
                        ld = ImageDraw.Draw(img)
                        lab = oc["label"]
                        lw = lf.getlength(lab)
                        ly = min(H - 10, cyp + th + int(H * 0.03))
                        ld.text((int(W / 2 - lw / 2), ly), lab, font=lf, fill=_hex(oc.get("label_color", "#FFFFFF")))
        return img

    def _popup_pos(self, sc: dict, idx: int, pop: dict, pim: Image.Image) -> dict:
        ck = f"{sc['id']}#{idx}@pos"
        if ck in self._popup_cache:
            return self._popup_cache[ck]
        _, _, energy = self.plate(sc)
        boxes = list(sc.get("avoid_boxes") or self.job.get("avoid_boxes") or [])
        # 같은 장면의 HUD 자리도 피한다(대략 박스)
        for h in (sc.get("hud") or []):
            fs = int(h.get("font_size", 58))
            hx, hy = float(h.get("x", 60)), float(h.get("y", 48))
            htxt = str(h.get("value") or h.get("text") or "")
            if (h.get("type") or "counter") in ("counter", "countup", "countdown"):
                htxt = f"{h.get('prefix', '')}{int(h.get('to', 0)):,}{h.get('suffix', '')}"
            w_est = fs * (0.66 * len(htxt)) + 56
            lw_est = fs * 0.46 * 0.66 * len(str(h.get("label") or "")) + 40
            h_est = fs * 1.95 + 26
            boxes.append([hx - 12, hy - 12, max(w_est, lw_est, 120), h_est])
        res = place_popup(pop, pim.width, pim.height, self.W, self.H,
                          avoid_boxes=boxes, energy=energy)
        res["w"], res["h"] = pim.width, pim.height
        self._popup_cache[ck] = res
        return res

    def hud_layout(self, h: dict) -> dict:
        """HUD 임팩트 기본값(v1.1.0) — 크기 스케일·굵은 폰트·외곽선."""
        job = self.job
        base = int(h.get("font_size", 60))
        scale = float(h.get("size_scale", job.get("hud_scale", 1.18)))
        size = int(round(base * scale))
        stroke = int(h.get("stroke", job.get("hud_stroke", 7)))
        stroke = max(stroke, 6 if size >= 40 else 4)
        label = h.get("label")
        lsize = int(h.get("label_size", int(round(size * 0.50))))
        return {"size": size, "stroke": stroke, "lsize": lsize}

    def _draw_hud(self, d: ImageDraw.ImageDraw, h: dict, s: str, tl: float) -> None:
        mode = str(h.get("mode") or "").strip().lower()
        typ0 = str(h.get("type") or "").strip().lower()
        if mode == "async_balance" or typ0 == "async_balance":
            self._draw_async_balance(d, h, tl)
            return
        job = self.job
        lay = self.hud_layout(h)
        size, stroke, lsize = lay["size"], lay["stroke"], lay["lsize"]
        font = get_font(job, size, kind="hud")
        color = _hex(h.get("color", "#FFD400"))
        x = float(h.get("x", 54)); y = float(h.get("y", 40))
        anchor = h.get("anchor", "lt")  # lt | mt | rt | mm
        a0 = float(h.get("at", 0.0))
        ent = float(h.get("enter_dur", 0.22))
        off = 0.0
        if tl - a0 < ent:
            off = (1 - ease("ease_out", (tl - a0) / max(1e-3, ent))) * 18.0
        label = h.get("label")
        lfont = get_font(job, lsize, kind="hud")
        pad_x, pad_y = 22, 13
        # 자동 핏: 화면 밖으로 넘치면 글자 크기 축소
        while True:
            tw = font.getlength(s)
            lw = lfont.getlength(str(label)) if label else 0
            bw = int(max(tw, lw) + pad_x * 2 + 10)
            if bw <= self.W - x - 16 or size <= 24:
                break
            size -= 2
            lsize = max(12, int(round(lsize * 0.96)))
            font = get_font(job, size, kind="hud")
            lfont = get_font(job, lsize, kind="hud")
            stroke = max(4, stroke - 1)
        bh = int(size * 1.14 + (lsize * 1.30 if label else 0) + pad_y * 2)
        bx = x
        if anchor[0] == "m":
            bx = x - bw / 2
        elif anchor[0] == "r":
            bx = x - bw
        by = y - off
        style = h.get("style", "badge")
        if style == "badge":
            alpha = int(h.get("badge_alpha", job.get("hud_badge_alpha", 210)))
            d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=18, fill=(8, 8, 11, alpha),
                                outline=(255, 255, 255, 70), width=2)
            d.rounded_rectangle([bx, by, bx + 10, by + bh], radius=5, fill=color + (255,))
            tx = bx + pad_x + 10
        else:
            tx = bx + pad_x
        cy = by + pad_y
        if label:
            d.text((tx + 2, cy + 3), str(label), font=lfont, fill=(0, 0, 0, 200))
            d.text((tx, cy), str(label), font=lfont, fill=(255, 255, 255, 245),
                   stroke_width=3, stroke_fill=(0, 0, 0, 255))
            cy += int(lsize * 1.32)
        d.text((tx + 4, cy + 5), s, font=font, fill=(0, 0, 0, 200))
        d.text((tx, cy), s, font=font, fill=color + (255,), stroke_width=stroke, stroke_fill=(0, 0, 0, 255))

    def _draw_async_balance(self, d: ImageDraw.ImageDraw, h: dict, tl: float) -> None:
        """v1.2.0 hud mode async_balance — 미니 잔고/증감 바(대사·자막과 독립, 실시간 카운트다운 + 델타 배지)."""
        st = async_balance_state(h, tl)
        if st is None:
            return
        job = self.job
        x = float(h.get("x", 48)); y = float(h.get("y", 36))
        anchor = str(h.get("anchor", "lt"))
        base = int(h.get("font_size", 38))
        scale = float(h.get("size_scale", job.get("hud_scale", 1.30)))
        size = max(16, int(round(base * scale)))
        bw = int(h.get("w", 340))
        pad = int(h.get("pad", 16))
        color = _hex(h.get("color", "#FFFFFF"))
        neg_c = _hex(h.get("delta_color_neg", "#FF4D4F"))
        pos_c = _hex(h.get("delta_color_pos", "#22C55E"))
        dcol = neg_c if st["delta"] < 0 else (pos_c if st["delta"] > 0 else (150, 156, 166))
        dscale = float(h.get("delta_scale", 0.52))
        lscale = float(h.get("label_scale", 0.40))
        text = st["balance_text"]; dtxt = st["delta_text"]
        label = str(h.get("label") or "")
        bfont = get_font(job, size, kind="hud")
        dfont = get_font(job, max(12, int(round(size * dscale))), kind="hud")
        lfont = get_font(job, max(10, int(round(size * lscale))), kind="hud")
        # 자동 핏: 패널 폭 안에 들어오게 글자 크기 축소
        while bfont.getlength(text) + pad * 2 + 8 > bw and size > 18:
            size -= 2
            bfont = get_font(job, size, kind="hud")
            dfont = get_font(job, max(12, int(round(size * dscale))), kind="hud")
            lfont = get_font(job, max(10, int(round(size * lscale))), kind="hud")
        dsz = max(12, int(round(size * dscale)))
        while dfont.getlength(dtxt) + 18 > bw * 0.52 and dsz > 12:
            dsz -= 1
            dfont = get_font(job, dsz, kind="hud")
            dscale = dsz / float(max(1, size))
        dtw = dfont.getlength(dtxt)
        chip_w = int(dtw + 18)
        chip_h = int(dsz * 1.5)
        lsz = max(10, int(round(size * lscale)))
        row1_h = max(chip_h, int(lsz * 1.35))
        bal_h = int(size * 1.12)
        bar_h = max(8, int(h.get("bar_height", 10)))
        bh = pad + row1_h + 6 + bal_h + 10 + bar_h + pad
        bx = x
        if anchor[0] == "m":
            bx = x - bw / 2.0
        elif anchor[0] == "r":
            bx = x - bw
        bx = clamp(bx, 6, max(6, self.W - bw - 6))
        a0 = float(h.get("at", 0.0)); ent = float(h.get("enter_dur", 0.22))
        off = 0.0
        if tl - a0 < ent:
            off = (1 - ease("ease_out", (tl - a0) / max(1e-3, ent))) * 16.0
        by = clamp(y - off, 4, max(4, self.H - bh - 4))
        alpha = int(h.get("badge_alpha", job.get("hud_badge_alpha", 215)))
        d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=16, fill=(8, 8, 11, alpha),
                            outline=(255, 255, 255, 70), width=2)
        d.rounded_rectangle([bx, by, bx + 8, by + bh], radius=4, fill=dcol + (255,))
        cy = by + pad
        # 1행: 라벨(좌) + 델타 배지(우)
        if label:
            d.text((bx + pad + 2, cy + 2), label, font=lfont, fill=(0, 0, 0, 190))
            d.text((bx + pad, cy), label, font=lfont, fill=(235, 238, 245, 240))
        chip_x1 = int(bx + bw - pad + 2)
        chip_x0 = chip_x1 - chip_w
        chip_y0 = int(cy)
        d.rounded_rectangle([chip_x0, chip_y0, chip_x1, chip_y0 + chip_h], radius=chip_h // 2, fill=dcol + (235,))
        dtb = dfont.getbbox(dtxt)
        dth = int(dtb[3] - dtb[1]); dtw2 = int(dtb[2] - dtb[0])
        dtx = chip_x0 + (chip_w - dtw2) // 2 - int(dtb[0])
        dty = chip_y0 + (chip_h - dth) // 2 - int(dtb[1])
        d.text((dtx, dty), dtxt, font=dfont, fill=(255, 255, 255, 255))
        cy += row1_h + 6
        # 2행: 큰 잔고 숫자
        d.text((bx + pad + 2, cy + 3), text, font=bfont, fill=(0, 0, 0, 200))
        d.text((bx + pad, cy), text, font=bfont, fill=color + (255,), stroke_width=3, stroke_fill=(0, 0, 0, 255))
        cy += bal_h + 10
        # 3행: 미니 잔고 바
        tx0 = int(bx + pad); tx1 = int(bx + bw - pad)
        d.rounded_rectangle([tx0, cy, tx1, cy + bar_h], radius=max(2, bar_h // 2), fill=(255, 255, 255, 46))
        fill_w = int(round((tx1 - tx0) * clamp(float(st["ratio"]), 0.0, 1.0)))
        barc = dcol if st["delta"] != 0 else color
        if fill_w > 2:
            d.rounded_rectangle([tx0, cy, tx0 + max(bar_h, fill_w), cy + bar_h], radius=max(2, bar_h // 2),
                                fill=barc + (255,))


# ────────────────────────────── 비디오 인코딩 ──────────────────────────────

def render_video(job: dict, scenes: list[dict], outdir: Path, lip_envs: dict, audio_wav: str,
                 final_mp4: Path) -> dict:
    t_start = time.time()
    R = DuoRenderer(job, scenes, outdir, lip_envs)
    W, H, fps, nf = R.W, R.H, R.fps, R.nframes
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "pipe:0",
           "-i", str(audio_wav),
           "-map", "0:v:0", "-map", "1:a:0",
           "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
           "-r", str(fps), "-g", str(fps * 2),
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", "-shortest", str(final_mp4)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    log(f"[duo] layout {nf} frames · {W}x{H}@{fps}fps · {len(scenes)} scenes")
    saved_frames = {}
    checkpoints = set()
    for sc in scenes:
        if sc.get("text"):
            checkpoints.add(int(round((sc["t0"] + 0.4) * fps)))
    last_pct = -1
    try:
        for n in range(nf):
            im = R.frame(n)
            proc.stdin.write(im.tobytes())
            if n in checkpoints and len(saved_frames) < 6:
                saved_frames[n] = im.copy()
            p = int(100 * n / max(1, nf))
            if p != last_pct and p % 5 == 0:
                pct(p); last_pct = p
            if n % 24 == 0:
                log(f"[duo] pct={min(99, int(100 * n / max(1, nf)))}")
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", "replace")
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg 비디오 인코딩 실패 rc={rc}: {err[:500]}")
    finally:
        try:
            if proc.poll() is None:
                proc.kill()
        except Exception:  # noqa: BLE001
            pass
    log(f"[duo] encode done in {time.time() - t_start:.1f}s → {final_mp4}")
    placements = []
    for k, v in R._popup_cache.items():
        if k.endswith("@pos"):
            sid, idx = k[:-4].split("#")
            pp = {kk: vv for kk, vv in v.items()}
            pp.update({"scene": sid, "idx": int(idx)})
            placements.append(pp)
    return {"frames": nf, "frames_saved": len(saved_frames), "popup_placements": placements,
            "receipt_warnings": R.receipt_warnings}


# ────────────────────────────── QC ──────────────────────────────

def analyze_frames(mp4: str, fps_sample: int = 4) -> dict:
    """MP4 에서 4fps 로 회색 160x90 프레임을 뽑아 시각 변화 통계를 낸다."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(mp4), "-vf", f"fps={fps_sample},scale=160:90",
           "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    raw = r.stdout
    fsz = 160 * 90
    n = len(raw) // fsz
    arr = np.frombuffer(raw[: n * fsz], dtype=np.uint8).reshape(n, fsz).astype(np.float32)
    diffs = np.zeros(n, np.float32)
    frac = np.zeros(n, np.float32)
    peaks = []
    if n > 1:
        d = np.abs(np.diff(arr, axis=0))
        diffs[1:] = d.mean(axis=1)
        frac[1:] = (d > 10).mean(axis=1)
    changed = (diffs >= 0.8) | (frac >= 0.004)
    changed[0] = True
    times = [i / fps_sample for i in range(n)]
    # 변화 간격
    idx = np.where(changed)[0]
    gaps = []
    for a, b in zip(idx[:-1], idx[1:]):
        gaps.append((times[b] - times[a], times[a], times[b]))
    first_gap = times[idx[0]] if len(idx) else 0.0
    last_gap = (times[-1] - times[idx[-1]]) if len(idx) else 0.0
    all_gaps = ([first_gap] if first_gap > 0 else []) + [g[0] for g in gaps] + ([last_gap] if last_gap > 0 else [])
    longest = max(all_gaps) if all_gaps else 0.0
    n_ge_3 = sum(1 for g in all_gaps if g >= 3.0 - 1e-6)
    n_ge_4 = sum(1 for g in all_gaps if g >= 4.0 - 1e-6)
    n_ge_5 = sum(1 for g in all_gaps if g >= 5.0 - 1e-6)
    big = sorted([(float(diffs[i]), float(times[i])) for i in range(1, n) if diffs[i] >= 2.0], reverse=True)
    changed_times = [round(float(times[i]), 2) for i in idx]
    # v1.2.0: 정지 구간 인터벌 목록(허용 구간 차감용)
    gap_intervals = []
    if len(idx) and first_gap > 0:
        gap_intervals.append({"start": 0.0, "end": round(float(times[idx[0]]), 2)})
    for gdur, ga, gb in gaps:
        gap_intervals.append({"start": round(float(ga), 2), "end": round(float(gb), 2)})
    if len(idx) and last_gap > 0:
        gap_intervals.append({"start": round(float(times[idx[-1]]), 2), "end": round(float(times[-1]), 2)})
    return {"sampled_frames": int(n), "fps_sample": fps_sample,
            "mean_diff": round(float(diffs[1:].mean()) if n > 1 else 0.0, 3),
            "max_diff": round(float(diffs.max()) if n else 0.0, 2),
            "longest_static_s": round(float(longest), 2),
            "static_windows_ge3s": int(n_ge_3), "static_windows_ge4s": int(n_ge_4),
            "static_windows_ge5s": int(n_ge_5),
            "changed_times": changed_times,
            "gap_intervals": gap_intervals,
            "big_motion_frames": [[round(d, 2), round(t, 2)] for d, t in big[:40]],
            "big_motion_count": len(big)}


def extract_rgb_frame(mp4: str, t: float, W: int, H: int) -> np.ndarray | None:
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(mp4), "-frames:v", "1",
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    raw = r.stdout
    if len(raw) < W * H * 3:
        return None
    return np.frombuffer(raw[: W * H * 3], dtype=np.uint8).reshape(H, W, 3).astype(np.int16)


def qc_subtitle_style(mp4: str, manifest: dict, W: int, H: int) -> dict:
    """자막 밴드 실측: 흰 글씨·검정 외곽선·하단 14% 암부 그라데이션."""
    style = str(manifest["job"].get("sub_style") or "gradient").strip().lower()
    if style == "cinema_bar":
        return _qc_subtitle_style_cinema_bar(mp4, manifest, W, H)
    ratio = float(manifest["job"].get("bottom_grad_ratio", 0.14))
    # 자막 블록이 하단 여백만큼 올라간 만큼 밴드는 최소 하단 28%를 본다
    y0 = int(round(H * (1 - max(ratio, 0.28))))
    samples = []
    dialogue = [s for s in manifest["scenes"] if s.get("cues")]
    pick = dialogue[:: max(1, len(dialogue) // 3)][:3] if dialogue else []
    size = int(round(float(manifest["job"].get("sub_size", 54)) * float(manifest["job"].get("sub_scale", 1.0))))
    for sc in pick:
        cue = sc["cues"][0]
        t = (cue["start"] + cue["end"]) / 2.0
        arr = extract_rgb_frame(mp4, t, W, H)
        if arr is None:
            continue
        # 글자 수·글자 크기 비례 최소 흰 픽셀 (짧은 대사도 통과하되 자막 미표시는 탈락)
        white_min = int(0.03 * (size ** 2) * max(4, min(len(cue["text"]), 12)))
        band = arr[y0:H]
        white = (band.min(axis=2) >= 230)
        dark = (band.max(axis=2) <= 60)
        # 흰 픽셀 3px 이내에 검정 외곽선이 있는지
        near = np.zeros_like(white)
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                if dx == 0 and dy == 0:
                    continue
                near |= np.roll(np.roll(white, dy, axis=0), dx, axis=1)
        outline = dark & near
        lum = band.mean(axis=2)
        top20 = float(lum[:22].mean()) if lum.shape[0] > 44 else float(lum.mean())
        bot20 = float(lum[-22:].mean())
        samples.append({"scene": sc["id"], "t": round(t, 2), "text": cue["text"],
                        "white_px": int(white.sum()), "white_min": white_min,
                        "outline_px": int(outline.sum()),
                        "outline_ratio": round(float(outline.sum()) / max(1, int(white.sum())), 3),
                        "band_top_lum": round(top20, 1), "band_bottom_lum": round(bot20, 1),
                        "bottom_darker_pct": round((top20 - bot20) / max(1.0, top20) * 100, 1)})
    ok = bool(samples) and all(s["white_px"] > s["white_min"] and s["outline_ratio"] > 0.15
                               and s["bottom_darker_pct"] > 3.0 for s in samples)
    return {"samples": samples, "pass": ok,
            "style": "white_fill + black_outline + shadow + bottom_14pct_gradient (underline 해제)"}


def _qc_subtitle_style_cinema_bar(mp4: str, manifest: dict, W: int, H: int) -> dict:
    """v1.2.0 sub_style cinema_bar 실측: 전폭 반투명 검정 바 + 1줄 흰 고딕 자막(가운데 정렬)."""
    job = manifest["job"]
    iy0 = int(round(H * 0.58))
    samples = []
    dialogue = [s for s in manifest["scenes"] if s.get("cues")]
    pick = dialogue[:: max(1, len(dialogue) // 3)][:3] if dialogue else []
    size = int(round(float(job.get("sub_size", 54)) * float(job.get("sub_scale", 1.0))))
    for sc in pick:
        cue = sc["cues"][0]
        t = (cue["start"] + cue["end"]) / 2.0
        arr = extract_rgb_frame(mp4, t, W, H)
        if arr is None:
            continue
        white_min = int(0.03 * (size ** 2) * max(4, min(len(cue["text"]), 12)))
        band = arr[iy0:H]
        white = band.min(axis=2) >= 230
        # v1.2.0: 분할화면 구분선처럼 밴드 대부분 높이에 걸친 흰 세로줄은 글씨가 아니다 → 제외
        col_full = white.sum(axis=0) > 0.4 * band.shape[0]
        if col_full.any():
            white = white & ~col_full[None, :]
        ys, xs = np.where(white)
        if len(ys) == 0:
            samples.append({"scene": sc["id"], "t": round(t, 2), "text": cue["text"], "white_px": 0,
                            "white_min": white_min, "ok": False, "reason": "흰 글씨 없음"})
            continue
        # 흰 글씨 행 밴드 분리(라벨 + 자막 1줄)
        row_has = white.any(axis=1)
        bands = []
        in_b = False; bst = 0
        for r_i, has in enumerate(row_has):
            if has and not in_b:
                bst = r_i; in_b = True
            elif not has and in_b:
                bands.append((bst, r_i - 1)); in_b = False
        if in_b:
            bands.append((bst, len(row_has) - 1))
        main_band = max(bands, key=lambda bb: bb[1] - bb[0]) if bands else (0, 0)
        main_h = int(main_band[1] - main_band[0] + 1)
        ty0 = iy0 + int(ys.min()); ty1 = iy0 + int(ys.max())
        rows = arr[ty0:ty1 + 1]
        wmask = rows.min(axis=2) >= 230
        strip_lum = rows.mean(axis=2)
        bar_lum = float(strip_lum[~wmask].mean()) if (~wmask).any() else 0.0
        ec = max(2, W // 24)
        edge_cols = np.r_[0:ec, W - ec:W]
        edge_lum_v = strip_lum[:, edge_cols][~wmask[:, edge_cols]]
        edge_lum = float(edge_lum_v.mean()) if edge_lum_v.size else bar_lum
        above_y1 = max(1, ty0 - max(4, int(H * 0.02)))
        above_y0 = max(0, above_y1 - max(6, int(H * 0.09)))
        above_lum = float(arr[above_y0:above_y1].mean())
        bar_darker = (above_lum - bar_lum) / max(1.0, above_lum) * 100.0
        edge_darker = (above_lum - edge_lum) / max(1.0, above_lum) * 100.0
        m_cols = np.where(white[main_band[0]:main_band[1] + 1].any(axis=0))[0]
        center_ok = bool(len(m_cols)) and abs((float(m_cols.min()) + float(m_cols.max())) / 2.0 - W / 2.0) <= W * 0.08
        single_line = main_h <= int(size * 1.75)
        row_ok = (int(white.sum()) > white_min and single_line and bar_darker >= 20.0
                  and edge_darker >= 12.0 and center_ok)
        samples.append({"scene": sc["id"], "t": round(t, 2), "text": cue["text"],
                        "white_px": int(white.sum()), "white_min": white_min,
                        "n_text_bands": len(bands), "main_line_h": main_h, "single_line": bool(single_line),
                        "bar_darker_pct": round(bar_darker, 1), "edge_darker_pct": round(edge_darker, 1),
                        "full_width_bar": bool(edge_darker >= 12.0), "centered": center_ok,
                        "ok": bool(row_ok)})
    ok = bool(samples) and all(s.get("ok") for s in samples)
    return {"samples": samples, "pass": ok,
            "style": "cinema_bar — thin full-width translucent black bar + crisp single-line white Gothic subtitle"}


def qc_loudness(mp4: str) -> dict:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(mp4), "-af",
                        "loudnorm=I=-14:TP=-1.2:LRA=9:print_format=json", "-f", "null", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    err = r.stderr.decode("utf-8", "replace")
    mj = re.search(r"\{\s*\"input_i\".*?\}", err, re.S)
    if not mj:
        return {"error": "loudnorm json 없음", "pass": False}
    j = json.loads(mj.group(0))
    I, TP, LRA = float(j.get("input_i", 0)), float(j.get("input_tp", 0)), float(j.get("input_lra", 0))
    ok = abs(I + 14.0) <= 0.5 and TP <= -0.45 and 0.0 <= LRA <= 13.0
    return {"i_lufs": I, "tp_dbfs": TP, "lra_lu": LRA, "thresh": float(j.get("input_thresh", 0)),
            "tp_in_spec": bool(-1.8 <= TP <= -0.45), "pass": ok,
            "target": "I=-14.0 / TP -0.6~-1.5 / LRA ~9"}


def qc_frame_sheet(mp4: str, total: float, out_jpg: Path, W: int = 1280, H: int = 720,
                   step: float = 2.0, cols: int = 6) -> int:
    """step 초 간격 프레임 시트(타임스탬프 표기)."""
    n = int(math.ceil(total / step))
    tw, th = 320, 180
    rows = int(math.ceil(n / cols))
    sheet = Image.new("RGB", (cols * tw, rows * (th + 22)), (16, 16, 18))
    d = ImageDraw.Draw(sheet)
    try:
        font = get_font({"sub_font": manifest_font_hint}, 16)
    except Exception:  # noqa: BLE001
        font = ImageFont.load_default()
    for i in range(n):
        t = i * step
        arr = extract_rgb_frame(mp4, t, W, H)
        if arr is None:
            continue
        im = Image.fromarray(arr.astype(np.uint8), "RGB").resize((tw, th), Image.LANCZOS)
        x = (i % cols) * tw
        y = (i // cols) * (th + 22)
        sheet.paste(im, (x, y + 22))
        d.text((x + 4, y + 2), f"{t:.1f}s", font=font, fill=(255, 220, 60))
    sheet.save(out_jpg, quality=85)
    return n


manifest_font_hint = None


def qc_report(job: dict, scenes: list[dict], audio_info: dict, mp4: Path, outdir: Path,
              popup_placements: list | None = None) -> dict:
    W, H, fps = job["width"], job["height"], job["fps"]
    total = scenes[-1]["t0"] + scenes[-1]["dur"]
    rep: dict = {"version": VERSION, "time": now_iso(), "file": str(mp4),
                 "duration_s": round(total, 2), "resolution": f"{W}x{H}", "fps": fps}

    # ① 리듬 — 실제 프레임 차분 (+ v1.2.0 dramatic_hold / silence_drop 허용 구간 차감)
    fa = analyze_frames(str(mp4), fps_sample=4)
    same_comp = 0.0; cur = 0.0; prev_plate = None
    for sc in scenes:
        if sc.get("plate_path") == prev_plate:
            cur += float(sc["dur"])
        else:
            cur = float(sc["dur"]); prev_plate = sc.get("plate_path")
        same_comp = max(same_comp, cur)
    hard_s = float(job["hard_static_s"])
    ww_valid, ww_invalid = waiver_windows_abs(scenes)
    if ww_valid:
        gaps = fa.get("gap_intervals") or []
        pieces, waived = apply_waivers_to_gaps(gaps, ww_valid)
        st = static_stats(pieces)
        c1_pass = (st["static_windows_ge5s"] == 0 and st["longest_static_s"] <= hard_s)
        c1_raw = {"longest_static_s": fa["longest_static_s"],
                  "static_windows_ge3s": fa["static_windows_ge3s"],
                  "static_windows_ge4s": fa["static_windows_ge4s"],
                  "static_windows_ge5s": fa["static_windows_ge5s"], "gap_intervals": gaps}
    else:
        st = {"longest_static_s": fa["longest_static_s"],
              "static_windows_ge3s": fa["static_windows_ge3s"],
              "static_windows_ge4s": fa["static_windows_ge4s"],
              "static_windows_ge5s": fa["static_windows_ge5s"]}
        waived = []
        c1_raw = None
        c1_pass = (st["static_windows_ge5s"] == 0 and st["longest_static_s"] <= hard_s)
    rep["c1_rhythm"] = {"pass": c1_pass, **st,
                        "mean_frame_diff": fa["mean_diff"], "max_frame_diff": fa["max_diff"],
                        "max_same_plate_run_s": round(same_comp, 2),
                        "big_motion_count": fa["big_motion_count"],
                        "waived": waived, "waiver_windows": ww_valid, "invalid_waivers": ww_invalid,
                        "raw": c1_raw,
                        "threshold": f"hard {job['hard_static_s']}s · diff>=0.8 or changed-px>=0.4% @4fps"}

    # ② 액션 — 매니페스트 이벤트 집계 + 큰 움직임 프레임
    ev_counts = {"slide_layers": 0, "pose_frames": 0, "hud": 0, "popups": 0, "camera_moves": 0,
                 "punch_beats": 0, "lip_sync_windows": 0,
                 "async_balance": 0, "split_screen": 0, "thought_cloud": 0, "montage_burst": 0,
                 "color_mood": 0, "outro_cutout": 0, "protect_breath": 0, "overlap_cues": 0}
    timeline_events = []
    for sc in scenes:
        t0 = sc["t0"]
        for L in (sc.get("layers") or []):
            ev_counts["slide_layers"] += 1
            timeline_events.append({"t": round(t0 + float(L.get("at", 0)), 2), "type": "slide",
                                    "img": os.path.basename(str(L.get("img", ""))),
                                    "from": L.get("from"), "to": L.get("to"),
                                    "easing": L.get("easing", "ease_out"), "bounce": L.get("bounce", 0)})
        for P in (sc.get("pose_frames") or []):
            ev_counts["pose_frames"] += 1
            timeline_events.append({"t": round(t0 + float(P.get("at", 0)), 2), "type": "pose_swap",
                                    "n": len(P.get("imgs") or []), "frame_dur": P.get("frame_dur", 0.25)})
        for h in (sc.get("hud") or []):
            ev_counts["hud"] += 1
            h_is_ab = (str(h.get("mode") or "").strip().lower() == "async_balance"
                       or str(h.get("type") or "").strip().lower() == "async_balance")
            if h_is_ab:
                ev_counts["async_balance"] += 1
            timeline_events.append({"t": round(t0 + float(h.get("at", 0)), 2), "type": "hud",
                                    "kind": h.get("type"), "mode": h.get("mode"), "from": h.get("from"), "to": h.get("to"),
                                    "text": h.get("value") or h.get("text")})
        for pop in (sc.get("popups") or []):
            ev_counts["popups"] += 1
            timeline_events.append({"t": round(t0 + float(pop.get("at", 0)), 2), "type": "popup",
                                    "style": pop.get("style")})
        cam = sc.get("camera")
        if cam:
            ev_counts["camera_moves"] += 1
            timeline_events.append({"t": round(t0, 2), "type": "camera", "camera": cam})
        for p in (sc.get("punch_at") or []):
            ev_counts["punch_beats"] += 1
        if sc.get("lip_sync") and sc.get("audio_path"):
            ev_counts["lip_sync_windows"] += 1
        # v1.2.0 이벤트 집계
        if sc.get("split_screen"):
            ev_counts["split_screen"] += 1
            timeline_events.append({"t": round(t0, 2), "type": "split_screen",
                                    "ratio": sc["split_screen"].get("ratio", 0.5),
                                    "divider_width": sc["split_screen"].get("divider_width", 6)})
        for tc in (sc.get("thought_cloud") or []):
            ev_counts["thought_cloud"] += 1
            timeline_events.append({"t": round(t0 + float(tc.get("at", 0.0)), 2), "type": "thought_cloud",
                                    "dur": tc.get("dur", 1.8), "label": tc.get("label"),
                                    "has_img": bool(tc.get("img"))})
        for b in (sc.get("montage_burst") or []):
            ev_counts["montage_burst"] += 1
            timeline_events.append({"t": round(t0 + float(b.get("at", 0.0)), 2), "type": "montage_burst",
                                    "preset": b.get("preset"), "cuts": b.get("cuts"), "dur": b.get("dur"),
                                    "counter_from": b.get("counter_from"), "counter_to": b.get("counter_to")})
        if sc.get("color_mood") not in (None, "none"):
            ev_counts["color_mood"] += 1
            timeline_events.append({"t": round(t0, 2), "type": "color_mood", "mood": sc.get("color_mood")})
        if sc.get("protect_breath"):
            ev_counts["protect_breath"] += 1
        if float(sc.get("overlap_offset", 0.0) or 0.0) < -1e-9:
            ev_counts["overlap_cues"] += 1
            timeline_events.append({"t": round(sc["t0"], 2), "type": "overlap_cue",
                                    "overlap_offset": sc.get("overlap_offset")})
    _oc = job.get("_outro_cutout")
    if _oc:
        ev_counts["outro_cutout"] = 1
        timeline_events.append({"t": round(_oc["start"], 2), "type": "outro_cutout",
                                "blackout": _oc["blackout"], "cutout": os.path.basename(_oc["path"])})
    placements = popup_placements or []
    popup_ok = (ev_counts["popups"] >= 1) and (
        not placements or all(float(p.get("overlap", 0.0)) == 0.0 for p in placements))
    # v1.1.0: receipt 빈 값 자동 보정 기록
    receipt_checks = []
    for sc in scenes:
        for pop in (sc.get("popups") or []):
            if (pop.get("style") or "").lower() == "receipt":
                fixed_lines, w = guard_receipt_lines([str(x) for x in (pop.get("lines") or [])])
                receipt_checks.append({"scene": sc["id"], "fixed_lines": fixed_lines, "warnings": w})
    c2_pass = (ev_counts["slide_layers"] >= 1 and ev_counts["pose_frames"] >= 1 and ev_counts["hud"] >= 1
               and ev_counts["popups"] >= 1 and ev_counts["camera_moves"] >= 1 and fa["big_motion_count"] >= 1
               and popup_ok)
    rep["c2_action"] = {"pass": c2_pass, "counts": ev_counts, "big_motion_count": fa["big_motion_count"],
                        "top_motion_frames": fa["big_motion_frames"][:12],
                        "popup_placements": placements, "popup_face_avoid_ok": bool(popup_ok),
                        "receipt_guard": receipt_checks,
                        "timeline_events": sorted(timeline_events, key=lambda x: x["t"])}

    # v1.2.0 기능 사용 요약(증빙용)
    _oc_sum = job.get("_outro_cutout")
    rep["v120_features"] = {
        "version": VERSION,
        "sub_style": job.get("sub_style", "gradient"),
        "color_mood_job": job.get("color_mood", "none"),
        "counts": {k: ev_counts.get(k, 0) for k in ("async_balance", "split_screen", "thought_cloud",
                                                     "montage_burst", "color_mood", "outro_cutout",
                                                     "protect_breath", "overlap_cues")},
        "dramatic_hold_scenes": [sc["id"] for sc in scenes if sc.get("dramatic_hold")],
        "silence_drop_scenes": [sc["id"] for sc in scenes if sc.get("silence_drop")],
        "rhythm_waived": rep["c1_rhythm"].get("waived") or [],
        "outro_cutout": ({k: _oc_sum.get(k) for k in ("start", "blackout", "hold", "size")} if _oc_sum else None),
    }

    # ③ 자막·화자 1:1 (타임스탬프 기준)
    def _frame_db(audio_path: str):
        if not audio_path or not os.path.exists(audio_path):
            return None
        env = scene_lip_envelope({"audio_path": audio_path}, fps=fps)
        return env if len(env) else None

    voice_path = audio_info.get("voice_wav") or str(outdir / "voice_only.wav")
    voice_env = _frame_db(voice_path)
    sub_rows = []
    ok3 = True
    for sc in scenes:
        if not sc.get("cues"):
            continue
        ad = sc.get("audio_dur")
        speech_dur = sc.get("speech_dur") if sc.get("speech_dur") is not None else ad
        cue = sc["cues"]
        span_ok = abs(cue[0]["start"] - sc["t0"]) < 0.02
        if speech_dur:
            span_ok = span_ok and abs(cue[-1]["end"] - (sc["t0"] + speech_dur)) < 0.03
        spk_ok = all(c["speaker"] == sc.get("speaker") for c in cue) and bool(sc.get("speaker"))
        audio_ok = bool(sc.get("audio_path")) or sc.get("silent_ok", False)
        off_ok = True
        off = None
        meas_end = None
        onset_err = None
        end_err = None
        exp_off = 0.0 if sc.get("speech_trim") else None
        fenv = _frame_db(sc.get("audio_path")) if sc.get("audio_path") else None
        if exp_off is None and fenv is not None:
            thr_f = max(float(np.max(fenv)) - 25.0, -60.0)
            w = np.where(fenv > thr_f)[0]
            exp_off = float(w[0]) / fps if len(w) else 0.0  # 오디오 파일 자체의 첫 발화(앞 무음 포함)
        pb = bool(sc.get("protect_breath"))
        ov_prev = float(sc.get("overlap_offset", 0.0) or 0.0) < -1e-9
        ov_next = bool(sc.get("overlapped_by_next"))
        tol_on = 0.10 if not pb else float(job.get("breath_sync_tol", 0.5))
        tol_end = 0.12 if not pb else float(job.get("breath_sync_tol", 0.5))
        measure = "voice_track"
        breath_ok = True
        if pb and sc.get("speech_trim") and sc.get("speech_core_trim"):
            trm = sc["speech_trim"]; cor = sc["speech_core_trim"]
            # protect_breath: 트림 구간이 핵심 발화 구간을 양쪽으로 감싸야 한다(약한 호흡 보호 실증)
            breath_ok = (trm[0] <= cor[0] + 0.011 and trm[1] >= cor[1] - 0.011)
        if (ov_prev or ov_next) and sc.get("audio_path"):
            # v1.2.0: 중첩 대사 장면은 전역 보이스 트랙에 이웃 장면 목소리가 겹쳐 있다 →
            #          장면 자신의 트림된 오디오 엔벨로프로 발화 시작/끝을 실측한다
            measure = "scene_trimmed_audio"
            senv = scene_lip_envelope(sc, fps=fps)
            if len(senv):
                thr_s = max(float(np.max(senv)) - 22.0, -60.0)
                w = np.where(senv > thr_s)[0]
                if len(w):
                    off = float(w[0]) / fps
                    meas_end = (float(w[-1]) + 1) / fps
                    onset_err = cue[0]["start"] - (sc["t0"] + off)
                    end_err = cue[-1]["end"] - (sc["t0"] + meas_end)
                    off_ok = (abs(off - (exp_off or 0.0)) <= tol_on
                              and abs(onset_err) <= tol_on and abs(end_err) <= tol_end)
        elif voice_env is not None and fenv is not None:
            f0 = max(0, int(round((sc["t0"] - 0.05) * fps)))
            f1 = min(len(voice_env), int(round((sc["t0"] + (ad or sc["dur"])) * fps)) + 1)
            seg = voice_env[f0:f1]
            if len(seg):
                thr_v = max(float(np.max(seg)) - 22.0, -60.0)
                w = np.where(seg > thr_v)[0]
                if len(w):
                    off = (f0 + int(w[0])) / fps - sc["t0"]
                    meas_end = (f0 + int(w[-1]) + 1) / fps - sc["t0"]
                    onset_err = cue[0]["start"] - (sc["t0"] + off)
                    end_err = cue[-1]["end"] - (sc["t0"] + meas_end)
                    off_ok = (abs(off - (exp_off or 0.0)) <= tol_on
                              and abs(onset_err) <= tol_on and abs(end_err) <= tol_end)
        row_ok = span_ok and spk_ok and audio_ok and off_ok and breath_ok
        ok3 = ok3 and row_ok
        sub_rows.append({"id": sc["id"], "speaker": sc.get("speaker"), "text": sc["text"],
                         "audio": os.path.basename(sc.get("audio_path") or ""),
                         "audio_dur": round(ad, 3) if ad else None,
                         "speech_dur": round(speech_dur, 3) if speech_dur else None,
                         "speech_trim": sc.get("speech_trim"),
                         "speech_core_trim": sc.get("speech_core_trim"),
                         "protect_breath": pb, "breath_covered": bool(breath_ok),
                         "overlap_prev": ov_prev, "overlap_next": ov_next, "measure": measure,
                         "tolerance_on_s": tol_on, "tolerance_end_s": tol_end,
                         "scene_t0": round(sc["t0"], 3), "scene_dur": round(sc["dur"], 3),
                         "sub_start": round(cue[0]["start"], 3), "sub_end": round(cue[-1]["end"], 3),
                         "n_cues": len(cue), "speech_dur_vs_scene": round(speech_dur - sc["dur"], 3) if speech_dur else None,
                         "expected_voice_onset_s": round(exp_off, 3) if exp_off is not None else None,
                         "measured_voice_onset_s": round(off, 3) if off is not None else None,
                         "measured_voice_end_s": round(meas_end, 3) if meas_end is not None else None,
                         "sub_onset_err_s": round(onset_err, 3) if onset_err is not None else None,
                         "sub_end_err_s": round(end_err, 3) if end_err is not None else None,
                         "ok": row_ok})
    rep["c3_subtitle_speaker_1to1"] = {"pass": ok3, "dialogue_scenes": len(sub_rows), "rows": sub_rows,
                                       "rule": "대사별 개별 오디오 · sub_cues 병합 금지 · 자막 시작/끝 = 실제 발화(RMS) 시작/끝 "
                                               "(트림 후 씬 t0 = 발화 시작, 씬 t0+speech_dur = 발화 끝, 오차 ≤0.10/0.12s; "
                                               "protect_breath·overlap 장면은 별도 허용 오차/자체 오디오 실측)"}

    # ④ 자막 스타일 실측
    rep["c4_subtitle_style"] = qc_subtitle_style(str(mp4), {"job": job, "scenes": scenes}, W, H)

    # ⑤ BGM 2곡 이상·페이드 전환 + 음량
    segs = audio_info.get("segments") or []
    xf = 0
    for a, b in zip(segs[:-1], segs[1:]):
        if b["start"] < a["end"] - 1e-6:
            xf += 1
    c5_pass = (len(segs) >= 2 and all(s["fade_in"] > 0.2 and s["fade_out"] > 0.2 for s in segs) and xf >= 1)
    loud = qc_loudness(str(mp4))
    rep["c5_bgm"] = {"pass": bool(c5_pass and loud.get("pass")), "segments": segs,
                     "crossfades": xf, "loudness": loud, "levels": audio_info.get("levels"),
                     "duck": job.get("bgm_duck"),
                     "rule": "2곡 이상 · 크로스페이드 페이드 · 대사 아래 -18~-20dB 덕킹 · -14.0 LUFS"}

    rep["pass_all"] = bool(c1_pass and c2_pass and ok3 and rep["c4_subtitle_style"]["pass"] and rep["c5_bgm"]["pass"])
    rep["summary"] = {k: rep[k]["pass"] for k in ("c1_rhythm", "c2_action", "c3_subtitle_speaker_1to1",
                                                  "c4_subtitle_style", "c5_bgm")}
    return rep


# ────────────────────────────── 메인 렌더 ──────────────────────────────

def build_manifest(job: dict, scenes: list[dict], audio_info: dict, outdir: Path, extra: dict) -> dict:
    ms = []
    for sc in scenes:
        d = {k: sc.get(k) for k in ("id", "t0", "dur", "audio_path", "audio_dur", "plate_path",
                                     "speaker", "text", "cues", "char")}
        d["char"] = job.get("char", "none")
        d["speech_dur"] = sc.get("speech_dur")
        d["speech_trim"] = sc.get("speech_trim")
        d["camera"] = sc.get("camera")
        d["punch_at"] = sc.get("punch_at") or []
        d["layers"] = sc.get("layers") or []
        d["pose_frames"] = sc.get("pose_frames") or []
        d["hud"] = sc.get("hud") or []
        d["popups"] = []
        for pi, pop in enumerate(sc.get("popups") or []):
            p = dict(pop)
            ms_pending = True
            p["_idx"] = pi
            d["popups"].append(p)
        d["lip_sync"] = sc.get("lip_sync")
        # v1.2.0 장면 필드(사용된 경우만 기록)
        for k in ("color_mood", "split_screen", "thought_cloud", "montage_burst", "dramatic_hold",
                  "silence_drop", "protect_breath", "speech_core_trim", "overlap_offset",
                  "overlapped_by_next", "next_t0"):
            if k in sc and sc.get(k) not in (None, False, []):
                d[k] = sc.get(k)
        d["t0"] = round(float(sc["t0"]), 4); d["dur"] = round(float(sc["dur"]), 4)
        if sc.get("audio_dur"):
            d["audio_dur"] = round(float(sc["audio_dur"]), 4)
        for c in d["cues"]:
            c["start"] = round(float(c["start"]), 4); c["end"] = round(float(c["end"]), 4)
        ms.append(d)
    job_pub = {k: v for k, v in job.items() if k != "scenes" and not str(k).startswith("_")}
    if job.get("_outro_cutout"):
        ocp = job["_outro_cutout"]
        job_pub["outro_cutout_resolved"] = {k: v for k, v in ocp.items()}
    man = {"version": VERSION, "service": SERVICE, "generated_at": now_iso(),
           "job": job_pub, "total_s": round(scenes[-1]["t0"] + scenes[-1]["dur"], 3),
           "frame_count": int(round((scenes[-1]["t0"] + scenes[-1]["dur"]) * job["fps"])),
           "bgm_segments": audio_info.get("segments"),
           "audio": {k: audio_info.get(k) for k in ("final_wav", "mix_wav", "loudness_measure", "levels", "target")},
           "scenes": ms, **extra}
    return man


def main_render(job_path: str, outdir: Path | None = None, qc_only: bool = False) -> int:
    raw = json.loads(Path(job_path).read_text(encoding="utf-8"))
    job = normalize_job(raw)
    assets_root = Path(job["assets_root"]).expanduser() if job.get("assets_root") else Path(job_path).resolve().parent
    out_dir = outdir or Path(os.environ.get("OUT_DIR") or (Path(job_path).resolve().parent / "out"))
    out_dir.mkdir(parents=True, exist_ok=True)
    log(f"[duo] render_duo_anime.py v{VERSION} · job={job_path} · out={out_dir}")

    scenes, total = build_timeline(job, assets_root)
    log(f"[duo] timeline {len(scenes)} scenes · {total:.2f}s · char='{job['char']}' (builtin 캐릭터 합성 없음)")
    auto_notes = apply_auto_director(scenes, job)
    if auto_notes:
        log(f"[duo] auto director: {auto_notes}")
    pre = manifest_rhythm_check(scenes, job)
    log(f"[duo] manifest rhythm precheck: longest_static_no_event={pre['longest_static_no_event_s']}s pass={pre['pass']}")

    mp4 = out_dir / "longform_final.mp4"
    man_path = out_dir / "duo_manifest.json"
    qc_path = out_dir / "qc_report.json"

    if qc_only:
        if not man_path.exists():
            log("[duo] qc-only: 이전 매니페스트가 없습니다 — 전체 렌더를 실행하세요")
            return 1
        prev = json.loads(man_path.read_text(encoding="utf-8"))
        audio_info = {"segments": prev.get("bgm_segments"), "voice_rms_db": None}
        rep = qc_report(job, scenes, audio_info, mp4, out_dir, prev.get("popup_placements"))
        qc_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"[duo] qc-only pass_all={rep['pass_all']} {rep['summary']}")
        return 0 if rep["pass_all"] else 2

    pct(3)
    # ── 오디오
    log("[duo] audio: 보이스 배치 + BGM 구간 크로스페이드 + 덕킹 + loudnorm 2패스")
    audio_info = build_audio(job, scenes, total, out_dir)
    log(f"[audio] duration={total:.2f} · bgm_segments={len(audio_info['segments'])} · "
        f"mix_loudness={audio_info['loudness_measure'].get('input_i')} LUFS")

    # ── 립싱크 엔벨로프
    lip_envs = {}
    for sc in scenes:
        if sc.get("lip_sync") and sc.get("audio_path"):
            lip_envs[sc["id"]] = scene_lip_envelope(sc, fps=job["fps"])

    # ── 렌더 전 프리체크: 리듬 하드 게이트
    if not pre["pass"]:
        log(f"[duo] ❌ 프리체크 실패 — 최장 정지 {pre['longest_static_no_event_s']}s > {pre['hard_static_s']}s")
    extra = {"auto_director_notes": auto_notes, "precheck_rhythm": pre}
    man = build_manifest(job, scenes, audio_info, out_dir, extra)
    man_path.write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")

    # ── 비디오
    pct(10)
    rv = render_video(job, scenes, out_dir, lip_envs, audio_info["final_wav"], mp4)
    man["popup_placements"] = rv.get("popup_placements") or []
    man["receipt_warnings"] = rv.get("receipt_warnings") or []
    man_path.write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")

    # ── 썸네일 (타이틀/첫 대사 중간 프레임)
    try:
        tt = min(max(1.0, scenes[0]["t0"] + 1.0), max(0.0, total - 1.0))
        arr = extract_rgb_frame(str(mp4), tt, job["width"], job["height"])
        if arr is not None:
            Image.fromarray(arr.astype(np.uint8), "RGB").save(out_dir / "thumb.png")
    except Exception as e:  # noqa: BLE001
        log(f"[duo] thumb 경고: {e}")

    # ── 프레임 시트
    global manifest_font_hint
    manifest_font_hint = job.get("sub_font")
    try:
        n = qc_frame_sheet(str(mp4), total, out_dir / "frame_sheet.jpg", job["width"], job["height"],
                           step=float(job.get("sheet_step", 2.0)))
        log(f"[duo] frame_sheet: {n} tiles → frame_sheet.jpg")
    except Exception as e:  # noqa: BLE001
        log(f"[duo] frame_sheet 경고: {e}")

    pct(96)
    rep = qc_report(job, scenes, audio_info, mp4, out_dir, rv.get("popup_placements"))
    rep["render"] = {"frames": rv["frames"], "frames_saved": rv["frames_saved"]}
    qc_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"[duo] QC {rep['summary']} · pass_all={rep['pass_all']}")
    log(f"[duo] rhythm longest_static={rep['c1_rhythm']['longest_static_s']}s "
        f"(ge3={rep['c1_rhythm']['static_windows_ge3s']} ge4={rep['c1_rhythm']['static_windows_ge4s']} "
        f"ge5={rep['c1_rhythm']['static_windows_ge5s']}) · loudness={rep['c5_bgm']['loudness']}")
    log(f"[done] {mp4} · {mp4.stat().st_size / 1048576:.1f}MB")
    return 0 if rep["pass_all"] else 2


# ────────────────────────────── 셀프테스트 ──────────────────────────────

def _mk_wav(path: Path, dur: float, freq: float, amp: float = 0.25, pulses: bool = False, sr: int = 48000):
    n = int(dur * sr)
    t = np.arange(n) / sr
    if pulses:
        # 말하듯 끊기는 펄스(립싱크·VAD용)
        env = (0.5 + 0.5 * np.sin(2 * np.pi * 4.0 * t)) ** 2
        sig = np.sin(2 * np.pi * freq * t) * amp * env
    else:
        sig = np.sin(2 * np.pi * freq * t) * amp
    sig = sig.astype(np.float32)
    write_wav(str(path), np.stack([sig, sig], axis=1), sr)


def _mk_plate(path: Path, w: int, h: int, color: tuple, circles: list):
    im = Image.new("RGB", (w, h), color)
    d = ImageDraw.Draw(im)
    for cx, cy, r, c in circles:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=c)
    im.save(path)


def _mk_sprite(path: Path, w: int, h: int, color: tuple, kind: str = "circle"):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if kind == "circle":
        d.ellipse([2, 2, w - 3, h - 3], fill=color, outline=(10, 10, 12, 255), width=4)
    else:
        d.rounded_rectangle([2, 2, w - 3, h - 3], radius=12, fill=color, outline=(10, 10, 12, 255), width=4)
    im.save(path)


def selftest() -> int:
    results = []

    def check(name, cond, detail=""):
        results.append((name, bool(cond), detail))
        log(f"[selftest] {'PASS' if cond else 'FAIL'} · {name}" + (f" — {detail}" if detail else ""))

    if os.environ.get("DUO_SELFTEST_DIR"):
        tmp = Path(os.environ["DUO_SELFTEST_DIR"])
        tmp.mkdir(parents=True, exist_ok=True)
    else:
        tmp = Path(tempfile.mkdtemp(prefix="duo_selftest_"))
    try:
        # 자산 만들기
        W, H = 640, 360  # 셀프테스트는 작은 해상도로 빠르게
        _mk_plate(tmp / "bg1.png", W, H, (40, 60, 90), [(W // 2, H // 2, 90, (200, 220, 240))])
        _mk_plate(tmp / "bg2.png", W, H, (70, 40, 50), [(W // 4, H // 2, 70, (240, 200, 200))])
        for i in range(3):
            _mk_sprite(tmp / f"pose{i}.png", 80, 80, (250, 200 - i * 50, 60, 255), "rect")
        _mk_sprite(tmp / "coin.png", 90, 90, (255, 210, 60, 255), "circle")
        _mk_sprite(tmp / "patch.png", 60, 44, (255, 255, 255, 255), "rect")
        _mk_wav(tmp / "d1.wav", 1.2, 220.0, 0.3, pulses=True)
        _mk_wav(tmp / "d2.wav", 0.8, 180.0, 0.3, pulses=True)
        _mk_wav(tmp / "bgm1.wav", 8.0, 330.0, 0.12)
        _mk_wav(tmp / "bgm2.wav", 8.0, 440.0, 0.12)

        # T1: 이징·슬라이드(바운스·밥)
        check("T1 easing endpoints", abs(ease("linear", 0) - 0) < 1e-6 and abs(ease("ease_out", 1) - 1) < 1e-6
              and abs(ease("bounce", 1) - 1) < 1e-3 and ease("ease_in", 0.5) < 0.5 < ease("ease_out", 0.5))
        L = {"at": 0.0, "dur": 0.5, "from": [0, 100], "to": [200, 100], "easing": "ease_out",
             "bounce": 20, "bob": 4}
        s0 = layer_state(L, 0.0); sh = layer_state(L, 0.25); s1 = layer_state(L, 0.5)
        sb = layer_state(L, 0.62)  # 도착 후 바운스(위로 튀었다가)
        camp = layer_state(L, 0.62 + 0.55)
        check("T1 2D 트윈 슬라이드 x/y", abs(s0[0] - 0) < 5 and abs(s1[0] - 200) < 6 and 0 < sh[0] < 200,
              f"x@0={s0[0]:.1f} x@.25={sh[0]:.1f} x@.5={s1[0]:.1f}")
        check("T1 bounce/bob", sb[1] != 100.0 and camp is not None,
              f"y@bounce={sb[1]:.2f} (bob+bounce 적용)")
        L2 = {"at": 0.0, "dur": 0.4, "from": [0, 0], "to": [10, 0], "hold": False}
        check("T1 hold=False 종료", layer_state(L2, 0.39) is not None and layer_state(L2, 1.2) is None)

        # T2: 포즈 스왑
        P = {"at": 1.0, "dur": 1.0, "imgs": ["a", "b", "c"], "frame_dur": 0.25}
        check("T2 pose_frames 0.25s 스왑",
              pose_frame_at(P, 0.9) is None and pose_frame_at(P, 1.0) == 0 and pose_frame_at(P, 1.26) == 1
              and pose_frame_at(P, 1.51) == 2 and pose_frame_at(P, 1.9) == 2 and pose_frame_at(P, 2.01) is None)
        P2 = {"at": 0.0, "dur": 2.0, "imgs": ["a", "b", "c"], "frame_dur": 0.2, "seq": [0, 1, 2, 1], "loop": True}
        check("T2 pose_frames seq+loop", pose_frame_at(P2, 0.55) == 2 and pose_frame_at(P2, 0.75) == 1
              and pose_frame_at(P2, 1.85) == 1)

        # T3: HUD
        h = {"type": "counter", "at": 1.0, "dur": 2.0, "count_dur": 1.0, "from": 3000, "to": 53000, "suffix": "원",
             "easing": "linear"}
        v0 = hud_value(h, 1.0); vm = hud_value(h, 1.5); v1 = hud_value(h, 2.0); vx = hud_value(h, 3.1)
        check("T3 HUD counter 카운트업", v0 == "3,000원" and v1 == "53,000원" and vm is not None and vx is None,
              f"t=1.0:{v0} t=1.5:{vm} t=2.0:{v1}")
        hs = {"type": "slot", "at": 0.0, "dur": 2.0, "from": 1, "to": 3, "interval": 0.4, "prefix": "뽑기 ", "suffix": "회"}
        check("T3 HUD slot 카운터", hud_value(hs, 0.1) == "뽑기 1회" and hud_value(hs, 0.5) == "뽑기 2회"
              and hud_value(hs, 0.9) == "뽑기 3회" and hud_value(hs, 1.5) == "뽑기 3회")

        # T4: 팝업 얼굴 회피
        avoid = [[W - 260, 40, 240, 240]]  # 오른쪽 위 얼굴
        r_auto = place_popup({"style": "kakao", "lines": ["hi"]}, 220, 120, W, H, avoid_boxes=avoid)
        ov = _overlap((r_auto["x"], r_auto["y"], 220, 120), avoid[0])
        check("T4 popup 자동 얼굴 회피", ov == 0, f"auto=({r_auto['x']},{r_auto['y']}) overlap={ov}")
        r_man = place_popup({"style": "kakao", "lines": ["hi"], "x": W - 220, "y": 60}, 220, 120, W, H, avoid_boxes=avoid)
        ov2 = _overlap((r_man["x"], r_man["y"], 220, 120), avoid[0])
        check("T4 popup 수동좌표 겹침 시 자동 비켜놓기", r_man["nudged"] and ov2 == 0,
              f"nudged={r_man['nudged']} → ({r_man['x']},{r_man['y']})")

        # T5: 리듬 게이트 — 정지 20초 매니페스트 차단
        static_scenes = [{"id": "A", "t0": 0.0, "dur": 20.0, "text": "", "speaker": "",
                          "camera": {"keys": [{"t": 0, "z": 1.0, "x": 0, "y": 0}]}}]
        r_static = manifest_rhythm_check(static_scenes, {"max_static_s": 4.0, "hard_static_s": 5.0})
        notes = apply_auto_director(static_scenes, {"max_static_s": 4.0, "hard_static_s": 5.0, "max_blank_s": 10.0})
        r_fixed = manifest_rhythm_check(static_scenes, {"max_static_s": 4.0, "hard_static_s": 5.0})
        check("T5 정지 20초 차단", (not r_static["pass"]) and r_static["longest_static_no_event_s"] >= 5.0,
              f"static pass={r_static['pass']} longest={r_static['longest_static_no_event_s']}s")
        check("T5 자동 펀치 비트 보강 후 통과", r_fixed["pass"] and len(notes) >= 3,
              f"auto_beats={len(notes)} longest_after={r_fixed['longest_static_no_event_s']}s")

        # T6: 타임라인·자막 1:1 (sub_cues 금지 포함)
        job_t = {"scenes": [{"id": "S1", "text": "야 이거 뭐야", "speaker": "지훈", "audio": str(tmp / "d1.wav"),
                             "plate": str(tmp / "bg1.png")},
                            {"id": "S2", "text": "몰라", "speaker": "태우", "audio": str(tmp / "d2.wav"),
                             "plate": str(tmp / "bg2.png")}],
                 "gap_after_audio": 0.08}
        jn = normalize_job(job_t)
        scs, tt = build_timeline(jn, tmp)
        ok6 = (abs(scs[0]["dur"] - (scs[0]["speech_dur"] + 0.04 + 0.08)) < 0.02
               and abs(scs[1]["t0"] - scs[0]["dur"]) < 1e-6
               and scs[0]["cues"][0]["start"] == 0
               and abs(scs[0]["cues"][0]["end"] - scs[0]["speech_dur"]) < 0.02
               and abs(scs[0]["speech_dur"] - 1.2) < 0.08
               and scs[0]["cues"][0]["speaker"] == "지훈")
        check("T6 대사별 개별 오디오 1:1 타임라인(발화 정렬)", ok6,
              f"dur0={scs[0]['dur']:.2f} speech_dur={scs[0]['speech_dur']:.3f} sub=[{scs[0]['cues'][0]['start']:.2f},{scs[0]['cues'][0]['end']:.2f}]")
        try:
            normalize_job({"scenes": [{"id": "X", "text": "a", "sub_cues": ["a", "b", "c"]}]})
            blocked = False
        except ValueError:
            blocked = True
        check("T6 sub_cues 병합 금지(하드 차단)", blocked)

        # T7: BGM 2구간 크로스페이드 + 덕킹 + loudnorm
        job_a = normalize_job({
            "scenes": [{"id": "S1", "text": "야 이거 뭐야", "speaker": "지훈", "audio": str(tmp / "d1.wav"),
                        "plate": str(tmp / "bg1.png")},
                       {"id": "S2", "text": "몰라", "speaker": "태우", "audio": str(tmp / "d2.wav"),
                        "plate": str(tmp / "bg2.png")}],
            "bgm_segments": [
                {"track": str(tmp / "bgm1.wav"), "start": 0.0, "end": 1.8, "volume_db": -18, "fade_in": 0.4, "fade_out": 0.4},
                {"track": str(tmp / "bgm2.wav"), "start": 1.4, "end": 2.9, "volume_db": -18, "fade_in": 0.4, "fade_out": 0.4}],
            })
        scs2, total2 = build_timeline(job_a, tmp)
        ainfo = build_audio(job_a, scs2, total2, tmp)
        check("T7 BGM 2구간·크로스페이드", len(ainfo["segments"]) == 2 and
              ainfo["segments"][1]["start"] < ainfo["segments"][0]["end"], f"segs={len(ainfo['segments'])}")
        mix = decode_audio(ainfo["final_wav"], 48000)
        check("T7 loudnorm 결과 생성", os.path.exists(ainfo["final_wav"]) and len(mix) > 48000 * 2.0,
              f"final_wav {len(mix) / 48000:.2f}s")

        # T8: char none 기본값
        jn2 = normalize_job({"scenes": [{"id": "A", "seconds": 1.0}]})
        jn3 = normalize_job({"char": "builtin_hero", "scenes": [{"id": "A", "seconds": 1.0}]})
        check("T8(F7) char 기본값 none", jn2["char"] == "none" and jn3["char"] == "none")

        # T9: 전체 미니 렌더 (2장면, 슬라이드·포즈·HUD·팝업·자막·BGM·립싱크)
        mini_job = {
            "title": "selftest mini", "width": W, "height": H, "fps": 24,
            "sub_size": 34, "sub_stroke": 4,
            "bgm_segments": [
                {"track": str(tmp / "bgm1.wav"), "start": 0.0, "end": 1.8, "volume_db": -18, "fade_in": 0.4, "fade_out": 0.4},
                {"track": str(tmp / "bgm2.wav"), "start": 1.4, "end": 2.9, "volume_db": -18, "fade_in": 0.4, "fade_out": 0.4}],
            "scenes": [
                {"id": "S1", "speaker": "지훈", "text": "야, 이거 뭐야?", "audio": str(tmp / "d1.wav"),
                 "plate": str(tmp / "bg1.png"),
                 "camera": {"keys": [{"t": 0, "z": 1.0}, {"t": 1.28, "z": 1.08, "easing": "ease_out"}]},
                 "lip_sync": {"patch": str(tmp / "patch.png"), "cx": W // 2, "cy": H // 2 - 30},
                 "layers": [{"img": str(tmp / "coin.png"), "at": 0.3, "dur": 0.5, "from": [40, 420], "to": [120, 200],
                             "easing": "ease_out", "bounce": 14}],
                 "pose_frames": [{"imgs": [str(tmp / f"pose{i}.png") for i in range(3)], "at": 0.4, "dur": 0.8,
                                  "frame_dur": 0.25, "x": W - 100, "y": 120}],
                 "hud": [{"type": "counter", "at": 0.2, "dur": 1.1, "from": 3000, "to": 53000, "suffix": "원",
                          "x": 30, "y": 24, "font_size": 34}],
                 "popups": [{"style": "kakao", "at": 0.5, "dur": 0.8, "title": "엄마", "lines": ["밥 먹었니?"],
                             "w": 200, "font_size": 20, "avoid_boxes": [[W - 200, 60, 200, 160]]}]},
                {"id": "S2", "speaker": "태우", "text": "몰라.", "audio": str(tmp / "d2.wav"),
                 "plate": str(tmp / "bg2.png"),
                 "camera": {"keys": [{"t": 0, "z": 1.06}, {"t": 1.0, "z": 1.0, "x": -20, "easing": "ease_in_out"}]},
                 "hud": [{"type": "text", "at": 0.1, "dur": 0.8, "value": "리셀가 150,000원", "x": 30, "y": 24, "font_size": 30}]},
            ],
        }
        jp = tmp / "mini_job.json"
        jp.write_text(json.dumps(mini_job, ensure_ascii=False), encoding="utf-8")
        o_dir = tmp / "mini_out"
        o_dir.mkdir()
        rc = main_render(str(jp), o_dir)
        mp4 = o_dir / "longform_final.mp4"
        rep = json.loads((o_dir / "qc_report.json").read_text(encoding="utf-8")) if (o_dir / "qc_report.json").exists() else {}
        probe = run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,r_frame_rate",
                     "-of", "json", str(mp4)])
        streams = json.loads(probe.stdout.decode() or "{}").get("streams", []) if mp4.exists() else []
        v = next((s for s in streams if s.get("codec_name") == "h264"), None)
        a = next((s for s in streams if s.get("codec_name") == "aac"), None)
        check("T9 미니 렌더 MP4 산출", mp4.exists() and mp4.stat().st_size > 20000 and v is not None and a is not None,
              f"rc={rc} size={mp4.stat().st_size if mp4.exists() else 0} streams={[s.get('codec_name') for s in streams]}")
        check("T9 미니 렌더 QC 5기준 통과", bool(rep.get("pass_all")), f"summary={rep.get('summary')}")
        check("T9 프레임 시트 생성", (o_dir / "frame_sheet.jpg").exists())

        # ══════════ v1.1.0 추가 검증 ══════════
        # T10: speech_sync — 앞 무음 0.45s + 발화 0.8s + 뒤 무음 0.35s → 자막 시작/끝 = 발화 시작/끝
        _mk_wav(tmp / "p_body.wav", 0.8, 240.0, 0.3, pulses=True)
        body = decode_audio(str(tmp / "p_body.wav"), 48000)
        pad = np.zeros((int(0.45 * 48000), 2), np.float32)
        tailz = np.zeros((int(0.35 * 48000), 2), np.float32)
        lead_wav = tmp / "lead.wav"
        write_wav(str(lead_wav), np.concatenate([pad, body, tailz], axis=0), 48000)
        job_s = normalize_job({"scenes": [{"id": "A", "text": "야 이거 뭐야", "speaker": "지훈",
                                           "audio": str(lead_wav), "plate": str(tmp / "bg1.png")}],
                               "width": W, "height": H})
        scs_s, _ = build_timeline(job_s, tmp)
        s0s = scs_s[0]
        check("T10 speech_sync 앞뒤 무음 트림", abs(s0s["speech_dur"] - 0.8) < 0.05 and abs(s0s["speech_trim"][0] - 0.45) < 0.03,
              f"trim={s0s['speech_trim']} speech_dur={s0s['speech_dur']:.3f}")
        check("T10 자막 시작/끝 = 발화 시작/끝", abs(s0s["cues"][0]["start"] - s0s["t0"]) < 1e-6
              and abs(s0s["cues"][0]["end"] - 0.8) < 0.05,
              f"cue=[{s0s['cues'][0]['start']:.3f},{s0s['cues'][0]['end']:.3f}]")

        # T11: lip 패치 페더링 + 카메라 추적 변환
        job_tiny = normalize_job({"scenes": [{"id": "A", "seconds": 1.0, "plate": str(tmp / "bg1.png")}],
                                  "width": W, "height": H})
        R = DuoRenderer(job_tiny, [{"id": "A", "t0": 0.0, "dur": 1.0}], tmp, {})
        spr = R.lip_sprite(str(tmp / "patch.png"), feather=5.0, skin_match=True, plate_path=str(tmp / "bg1.png"))
        aa = np.asarray(spr.split()[3])
        edge_soft = bool(aa[0, :].max() == 0 and aa[-1, :].max() == 0 and aa[:, 0].max() == 0 and aa[:, -1].max() == 0)
        mid_soft = int(((aa > 10) & (aa < 245)).sum())
        check("T11 lip 패치 페더링(가장자리 alpha 0·부드러운 경계)", edge_soft and mid_soft > 20,
              f"edge0={edge_soft} soft_px={mid_soft}")
        gm = (1.4, 100, 20)
        mx, my = R.map_plate_to_frame(400.0, 300.0, gm)
        check("T11 lip 카메라 추적 좌표 변환", abs(mx - (400 * 1.4 - 100)) < 1e-6 and abs(my - (300 * 1.4 - 20)) < 1e-6,
              f"map=({mx:.1f},{my:.1f})")

        # T12: 자막 레이아웃 — 하단 여백 + 중앙 정렬
        job_tiny2 = normalize_job({"scenes": [{"id": "A", "seconds": 1.0, "plate": str(tmp / "bg1.png")}],
                                   "width": W, "height": H, "sub_size": 34})
        R2 = DuoRenderer(job_tiny2, [{"id": "A", "t0": 0.0, "dur": 1.0}], tmp, {})
        simg, (sx, sy) = R2.sub_image({"text": "야, 이거 뭐야?", "speaker": "지훈"})
        bm_px = H - (sy + simg.height)
        check("T12 자막 하단 여백 확보 + 중앙 정렬", bm_px >= int(H * 0.05) - 1 and abs(sx + simg.width / 2 - W / 2) <= 1,
              f"bottom_margin={bm_px}px x={sx} w={simg.width}")

        # T13: HUD 임팩트 기본값
        lay = R2.hud_layout({"font_size": 48})
        check("T13 HUD 임팩트 기본값(스케일·외곽선)", lay["size"] == int(round(48 * 1.18)) and lay["stroke"] >= 6,
              f"size={lay['size']} stroke={lay['stroke']}")

        # T14: receipt 빈 값 자동 보정
        fixed, warns = guard_receipt_lines(["1회 이용|-", "총 결제|3,000원"])
        fixed2, warns2 = guard_receipt_lines(["2회 이용|", "총 결제|4,000원"])
        fixed3, warns3 = guard_receipt_lines(["1회 이용|1,000원 × 3회", "총 결제|3,000원"])
        check("T14 receipt 빈 값 자동 보정", fixed == ["1회 이용|3,000원", "총 결제|3,000원"] and len(warns) == 1
              and fixed2[0] == "2회 이용|2,000원 × 2회" and len(warns2) == 1
              and fixed3 == ["1회 이용|1,000원 × 3회", "총 결제|3,000원"] and not warns3,
              f"{fixed} / {fixed2} / warns={len(warns)}")

        # ══════════ v1.2.0 추가 검증 (T15~T24) ══════════
        # T15: hud mode async_balance — 잔고 카운트다운 + 델타 배지(-92,500원)
        ab = {"mode": "async_balance", "at": 0.2, "dur": 2.0, "count_dur": 1.0, "from": 500000, "to": 407500,
              "easing": "linear", "label": "잔고", "x": 24, "y": 20, "font_size": 26, "w": 240}
        st_before = async_balance_state(ab, 0.1)
        st_start = async_balance_state(ab, 0.2)
        st_mid = async_balance_state(ab, 0.7)
        st_end = async_balance_state(ab, 1.5)
        st_after = async_balance_state(ab, 2.25)
        ok15a = (st_before is None and st_after is None and st_start["balance_text"] == "500,000원"
                 and st_start["delta"] == 0
                 and st_mid["balance_text"] == "453,750원" and st_mid["delta_text"] == "-46,250원"
                 and st_end["balance_text"] == "407,500원" and st_end["delta_text"] == "-92,500원"
                 and hud_value(ab, 0.7) == "453,750원")
        check("T15 hud async_balance 잔고 카운트다운+손실 델타", ok15a,
              f"mid={st_mid['balance_text']} {st_mid['delta_text']} · end={st_end['balance_text']} {st_end['delta_text']} ratio={st_end['ratio']}")
        abp = {"mode": "async_balance", "at": 0.0, "dur": 1.0, "from": 0, "to": 100000, "easing": "linear"}
        stp = async_balance_state(abp, 0.5)
        check("T15 async_balance 상승(+) 델타·바 비율", stp["delta_text"] == "+50,000원" and abs(stp["ratio"] - 0.5) < 1e-3,
              f"{stp['delta_text']} ratio={stp['ratio']}")
        job_ab = normalize_job({"width": W, "height": H, "scenes": [{"id": "A", "seconds": 2.2,
                                 "plate": str(tmp / "bg1.png"), "hud": [ab]}]})
        job_ab0 = normalize_job({"width": W, "height": H, "scenes": [{"id": "A", "seconds": 2.2,
                                  "plate": str(tmp / "bg1.png")}]})
        scs_ab, _ = build_timeline(job_ab, tmp)
        scs_ab0, _ = build_timeline(job_ab0, tmp)
        R_ab = DuoRenderer(job_ab, scs_ab, tmp, {})
        R_ab0 = DuoRenderer(job_ab0, scs_ab0, tmp, {})
        f_ab = np.asarray(R_ab.frame(18)).astype(np.int16)
        f_ab0 = np.asarray(R_ab0.frame(18)).astype(np.int16)
        diff_ab = int(np.abs(f_ab - f_ab0).max())
        red_ab = int(((f_ab[:, :, 0] > 180) & (f_ab[:, :, 1] < 110) & (f_ab[:, :, 2] < 110)).sum())
        check("T15 async_balance 프레임 렌더(패널·적색 손실 배지)", diff_ab > 60 and red_ab > 100,
              f"maxdiff={diff_ab} red_px={red_ab}")

        # T16: montage_burst — 프리셋·급속 컷·낙하 카운터
        mb = resolve_montage_burst("number_drop")
        ok16a = (mb.get("preset") == "number_drop" and mb["cuts"] == 8 and abs(mb["dur"] - 2.4) < 1e-6
                 and mb["counter_from"] == 1250000 and mb["counter_to"] == 0 and mb["counter_suffix"] == "원")
        b0 = montage_burst_state(mb, -0.01); b1 = montage_burst_state(mb, 0.0)
        b2 = montage_burst_state(mb, 0.31); b3 = montage_burst_state(mb, 2.39); b4 = montage_burst_state(mb, 2.4)
        ok16b = (b0 is None and b4 is None and b1["idx"] == 0 and b2["idx"] == 1
                 and b1["counter_text"] == "1,250,000원" and b3["counter"] < 30000 and b3["counter"] < b1["counter"])
        check("T16 montage_burst number_drop 프리셋·급속컷·숫자 낙하", ok16a and ok16b,
              f"dur={mb['dur']} cuts={mb['cuts']} cut@0.31={b2['idx']} cnt@0={b1['counter_text']} cnt@2.39={b3['counter_text']}")
        mbp = resolve_montage_burst({"preset": "rapid_cut", "dur": 3.0, "cuts": 10,
                                     "plates": [str(tmp / "bg1.png"), str(tmp / "bg2.png")]})
        bp1 = montage_burst_state(mbp, 0.31); bp2 = montage_burst_state(mbp, 0.61)
        vd = resolve_montage_burst("vertical_drop")
        v0 = montage_burst_state(vd, 0.01); vlast = montage_burst_state(vd, vd["dur"] - 0.01)
        try:
            resolve_montage_burst("nope_preset"); bad16 = False
        except ValueError:
            bad16 = True
        ok16c = (abs(mbp["cut_dur"] - 0.3) < 1e-6 and bp1["plate"].endswith("bg2.png") and bp2["plate"].endswith("bg1.png")
                 and bool(vd["counter_follow_cuts"]) and v0["counter"] < vd["counter_from"]
                 and vlast["counter"] == vd["counter_to"] and bad16)
        check("T16 montage_burst 컷 플레이트 순환·단계 낙하·잘못된 preset 차단", ok16c,
              f"plates={os.path.basename(bp1['plate'])}/{os.path.basename(bp2['plate'])} vd={v0['counter']}→{vlast['counter']}")

        # T17: split_screen — 좌/우 분할 + 구분선 색/굵기 + 커버 크롭
        Image.new("RGB", (200, 100), (220, 30, 30)).save(tmp / "ss_left.png")
        Image.new("RGB", (100, 200), (30, 60, 220)).save(tmp / "ss_right.png")
        mk = Image.new("RGB", (200, 100), (220, 30, 30))
        ImageDraw.Draw(mk).rectangle([100, 0, 199, 99], fill=(30, 200, 60))
        mk.save(tmp / "ss_marker.png")
        Lss = Image.open(tmp / "ss_left.png"); Rss = Image.open(tmp / "ss_right.png")
        comp17 = compose_split_screen(Lss, Rss, W, H, {
            "left": {"plate": "l", "zoom": 1.0}, "right": {"plate": "r", "zoom": 1.0},
            "ratio": 0.625, "divider_color": "#FFFFFF", "divider_width": 8, "divider_alpha": 255})
        a17 = np.asarray(comp17)
        bd17 = int(round(W * 0.625))
        ok17a = (tuple(a17[180, 100]) == (220, 30, 30) and tuple(a17[180, 560]) == (30, 60, 220)
                 and tuple(a17[180, bd17]) == (255, 255, 255) and tuple(a17[10, bd17 - 6]) == (220, 30, 30)
                 and tuple(a17[10, bd17 + 5]) == (30, 60, 220))
        compm = compose_split_screen(mk, Rss, W, H, {"left": {"plate": "m", "focus": [0.25, 0.5]},
                                                             "right": {"plate": "r"},
                                                             "ratio": 0.625, "divider_width": 8})
        am = np.asarray(compm)
        ok17b = (tuple(am[180, 300]) == (220, 30, 30) and tuple(am[180, 380]) == (30, 200, 60))
        job_ss = normalize_job({"width": W, "height": H, "scenes": [{
            "id": "A", "seconds": 1.0,
            "split_screen": {"left": str(tmp / "ss_left.png"), "right": str(tmp / "ss_right.png"),
                             "ratio": 0.5, "divider_color": "#FFD400", "divider_width": 10, "divider_alpha": 255},
            "camera": {"keys": [{"t": 0, "z": 1.0}, {"t": 1.0, "z": 1.0}]}}]})
        scs_ss, _ = build_timeline(job_ss, tmp)
        R_ss = DuoRenderer(job_ss, scs_ss, tmp, {})
        fr17 = np.asarray(R_ss.frame(0))
        ok17c = (tuple(fr17[180, 40]) == (220, 30, 30) and tuple(fr17[180, W - 40]) == (30, 60, 220)
                 and tuple(fr17[180, W // 2]) == (255, 212, 0))
        check("T17 split_screen 좌/우 합성·구분선 색/굵기·커버 크롭·렌더러 프레임", ok17a and ok17b and ok17c,
              f"div@{bd17} {tuple(a17[180, bd17])} · marker boundary ok={ok17b} · frame {tuple(fr17[180, W // 2])}")

        # T18: thought_cloud — ease-in/out 팝 + 흰 테두리 버블 이미지 + 내부 이미지/라벨
        tc18 = {"at": 0.5, "dur": 1.8, "pop_in": 0.28, "pop_out": 0.2, "easing": "back_out",
                "x": W // 2, "y": H // 2, "w": 220, "h": 130, "label": "그때 그 말...",
                "img": str(tmp / "coin.png"), "img_shape": "rounded", "tail": "bottom_left"}
        c_none = thought_cloud_state(tc18, 0.49)
        c_in0 = thought_cloud_state(tc18, 0.5)
        c_in = thought_cloud_state(tc18, 0.5 + 0.29)
        c_end = thought_cloud_state(tc18, 0.5 + 1.8 - 0.005)
        c_after = thought_cloud_state(tc18, 2.31)
        ok18a = (c_none is None and c_after is None and c_in0["alpha"] < 0.05 and c_in0["scale"] < 0.7
                 and abs(c_in["scale"] - 1.0) < 0.03 and c_in["alpha"] > 0.99
                 and c_end["alpha"] < 0.1)
        job_tc = normalize_job({"width": W, "height": H, "scenes": [{"id": "A", "seconds": 2.0,
                                 "plate": str(tmp / "bg1.png"), "thought_cloud": [tc18]}]})
        scs_tc, _ = build_timeline(job_tc, tmp)
        cimg = render_thought_cloud(scs_tc[0]["thought_cloud"][0], job_tc)
        ca18 = np.asarray(cimg)
        al18 = ca18[:, :, 3]
        white_border = int(((ca18[:, :, 0] > 250) & (ca18[:, :, 1] > 250) & (ca18[:, :, 2] > 250) & (al18 > 250)).sum())
        coin_px = int(((ca18[:, :, 0] > 230) & (ca18[:, :, 1] > 180) & (ca18[:, :, 1] < 235)
                       & (ca18[:, :, 2] < 100) & (al18 > 200)).sum())
        dark_px = int(((ca18[:, :, 0] < 60) & (ca18[:, :, 1] < 60) & (ca18[:, :, 2] < 60) & (al18 > 200)).sum())
        ok18b = white_border > 400 and coin_px > 300 and dark_px > 80
        check("T18 thought_cloud 팝 애니메이션(등장 오버슈트·퇴장 ease_in)", ok18a,
              f"in0 scale={c_in0['scale']} alpha={c_in0['alpha']} · peak scale={c_in['scale']} alpha={c_in['alpha']} · end alpha={c_end['alpha']}")
        check("T18 thought_cloud 흰 테두리 버블+내부 이미지+라벨", ok18b,
              f"white_border={white_border} coin_px={coin_px} dark_text_px={dark_px}")

        # T19: color_mood — warm / neon / cold_blue / desaturate / none
        g128 = Image.new("RGB", (64, 64), (128, 128, 128))
        im_warm = np.asarray(apply_color_mood(g128, "warm")).astype(np.float32).mean(axis=(0, 1))
        im_cold = np.asarray(apply_color_mood(g128, "cold_blue")).astype(np.float32).mean(axis=(0, 1))
        im_des = np.asarray(apply_color_mood(Image.new("RGB", (64, 64), (200, 60, 60)), "desaturate")).astype(np.float32).mean(axis=(0, 1))
        col_img = Image.new("RGB", (64, 64), (180, 120, 80))
        im_neon = np.asarray(apply_color_mood(col_img, "neon")).astype(np.float32)
        im_none = np.asarray(apply_color_mood(col_img, "none"))
        im_zero = np.asarray(apply_color_mood(col_img, "warm", intensity=0.0))
        ca_f = np.asarray(col_img).astype(np.float32)
        sat_before = float((ca_f.max(axis=2) - ca_f.min(axis=2)).mean())
        sat_after = float((im_neon.max(axis=2) - im_neon.min(axis=2)).mean())
        try:
            normalize_job({"scenes": [{"id": "A", "seconds": 1.0, "color_mood": "sparkle"}]}); bad19 = False
        except ValueError:
            bad19 = True
        ok19 = (im_warm[0] > im_warm[2] + 20 and im_cold[2] > im_cold[0] + 20
                and abs(im_des[0] - im_des[1]) < 3 and abs(im_des[1] - im_des[2]) < 3
                and sat_after > sat_before * 1.3 and np.array_equal(im_none, np.asarray(col_img))
                and np.array_equal(im_zero, np.asarray(col_img)) and bad19)
        check("T19 color_mood warm/neon/cold_blue/desaturate/none", ok19,
              f"warm rgb={im_warm.round(1).tolist()} cold rgb={im_cold.round(1).tolist()} sat {sat_before:.0f}→{sat_after:.0f} des={im_des.round(1).tolist()}")

        # T20: outro_cutout — 블랙아웃 0.6~1.9s 클램프 → 순수 검정 + 중앙 얼굴 컷아웃
        _mk_sprite(tmp / "face.png", 120, 120, (250, 220, 200, 255), "circle")
        _mk_plate(tmp / "bright.png", W, H, (40, 200, 90), [])
        oc_req = {"cutout": str(tmp / "face.png"), "blackout": 0.9, "hold": 1.0, "size": 0.5, "x": 0.5, "y": 0.5}
        oc20 = resolve_outro({"outro_cutout": oc_req}, 3.0, tmp)
        oc_hi = resolve_outro({"outro_cutout": {"cutout": str(tmp / "face.png"), "blackout": 5.0}}, 3.0, tmp)
        oc_lo = resolve_outro({"outro_cutout": {"cutout": str(tmp / "face.png"), "blackout": 0.1}}, 3.0, tmp)
        ok20a = (abs(oc20["blackout"] - 0.9) < 1e-6 and abs(oc20["start"] - 1.1) < 1e-6
                 and abs(oc_hi["blackout"] - 1.9) < 1e-6 and abs(oc_lo["blackout"] - 0.6) < 1e-6
                 and oc_hi["clamped"] and oc_lo["clamped"])
        o_before = outro_state(oc20, 1.0)
        o_b = outro_state(oc20, 1.1 + 0.45)
        o_c0 = outro_state(oc20, 1.1 + 0.9)
        o_c = outro_state(oc20, 1.1 + 0.9 + 0.4)
        ok20b = (o_before is None and o_b["phase"] == "blackout" and 0.4 < o_b["fade"] < 0.6
                 and o_c0["phase"] == "cutout" and o_c0["cutout_alpha"] == 0.0
                 and o_c["phase"] == "cutout" and o_c["cutout_alpha"] > 0.99)
        job_oc = normalize_job({"width": W, "height": H, "outro_cutout": oc_req, "scenes": [{
            "id": "A", "seconds": 3.0, "plate": str(tmp / "bright.png"),
            "camera": {"keys": [{"t": 0, "z": 1.0}, {"t": 3.0, "z": 1.0}]}}]})
        scs_oc, _ = build_timeline(job_oc, tmp)
        R_oc = DuoRenderer(job_oc, scs_oc, tmp, {})
        f_pre = np.asarray(R_oc.frame(12))
        f_blk = np.asarray(R_oc.frame(int(round((1.1 + 0.45) * 24))))
        f_cut = np.asarray(R_oc.frame(int(round((1.1 + 0.9 + 0.5) * 24))))
        ok20c = (int(f_pre[180, 320][1]) > 150 and int(f_blk.mean()) < 120
                 and int(f_blk[180, 320][1]) < int(f_pre[180, 320][1]) * 0.7
                 and int(f_cut[0, 0].max()) <= 2 and int(f_cut[H - 1, 0].max()) <= 2
                 and int(f_cut[180, 320].min()) > 120)
        check("T20 outro_cutout blackout 0.6~1.9s 클램프·페이드·컷아웃 상태", ok20a and ok20b,
              f"start={oc20['start']} bo={oc20['blackout']} hi={oc_hi['blackout']} lo={oc_lo['blackout']} fade@.45={o_b['fade']}")
        check("T20 outro_cutout 프레임 렌더(검정 배경+중앙 컷아웃)", ok20c,
              f"pre G={int(f_pre[180, 320][1])} black G={int(f_blk[180, 320][1])} cut center={f_cut[180, 320].tolist()} corner={f_cut[0, 0].tolist()}")

        # T21: dramatic_hold / silence_drop — QC 허용
        dh_scene = {"id": "H1", "t0": 0.0, "dur": 8.0, "text": "", "speaker": "",
                    "camera": {"keys": [{"t": 0, "z": 1.0, "x": 0, "y": 0}]}, "dramatic_hold": True}
        r_dh_raw = manifest_rhythm_check([{k: v for k, v in dh_scene.items() if k != "dramatic_hold"}],
                                         {"max_static_s": 4.0, "hard_static_s": 5.0})
        r_dh = manifest_rhythm_check([dict(dh_scene)], {"max_static_s": 4.0, "hard_static_s": 5.0})
        notes_dh = apply_auto_director([dict(dh_scene)], {"max_static_s": 4.0, "hard_static_s": 5.0, "max_blank_s": 10.0})
        ok21a = ((not r_dh_raw["pass"]) and r_dh["pass"]
                 and any(w["kind"] == "dramatic_hold" for w in r_dh["waived"])
                 and not any("auto_punch_at" in n for n in notes_dh))
        sd_scene = {"id": "Q1", "t0": 0.0, "dur": 2.4, "silence_drop": True}
        v_sd, inv_sd = scene_waiver_windows(sd_scene)
        v_sd_hi, inv_hi = scene_waiver_windows({"id": "Q2", "t0": 0.0, "dur": 3.4, "silence_drop": True})
        v_sd_lo, inv_lo = scene_waiver_windows({"id": "Q3", "t0": 0.0, "dur": 0.4, "silence_drop": {"at": 0.0, "dur": 0.4}})
        ok21b = (len(v_sd) == 1 and v_sd[0]["kind"] == "silence_drop" and abs(v_sd[0]["b"] - 2.4) < 1e-6
                 and not inv_sd and len(v_sd_hi) == 0 and len(inv_hi) == 1
                 and len(v_sd_lo) == 0 and len(inv_lo) == 1)
        gaps21 = [{"start": 0.0, "end": 1.0}, {"start": 2.0, "end": 9.0}, {"start": 9.5, "end": 10.0}]
        rem21, waived21 = apply_waivers_to_gaps(gaps21, [{"a": 3.0, "b": 8.0, "kind": "dramatic_hold",
                                                          "allow": None, "scene": "H1"}])
        st21 = static_stats(rem21)
        rem21b, waived21b = apply_waivers_to_gaps([{"start": 0.0, "end": 8.0}],
                                                  [{"a": 0.0, "b": 8.0, "kind": "dramatic_hold",
                                                    "allow": 6.0, "scene": "H2"}])
        ok21c = (abs(st21["longest_static_s"] - 1.0) < 1e-6 and st21["static_windows_ge3s"] == 0
                 and len(waived21) == 1 and abs(waived21[0]["dur"] - 5.0) < 1e-6
                 and len(rem21b) == 1 and abs((rem21b[0][1] - rem21b[0][0]) - 8.0) < 1e-6 and not waived21b)
        check("T21 dramatic_hold 정지 구간 QC 허용·자동 펀치 비활성", ok21a,
              f"raw pass={r_dh_raw['pass']} ({r_dh_raw['longest_static_no_event_s']}s) → flagged pass={r_dh['pass']} waived={len(r_dh['waived'])}")
        check("T21 silence_drop 0.6~2.8s 만 허용", ok21b,
              f"valid={len(v_sd)} invalid_hi={len(inv_hi)} invalid_lo={len(inv_lo)}")
        check("T21 QC 정지 gap 허용 구간 차감·상한 초과 불허", ok21c,
              f"longest_after={st21['longest_static_s']} waived_dur={waived21[0]['dur'] if waived21 else 0} cap6s_waived={len(waived21b)}")

        # T22: speech_sync protect_breath / overlap_offset
        body22 = decode_audio(str(tmp / "p_body.wav"), 48000)
        nbr22 = int(0.25 * 48000)
        br22 = (np.sin(2 * np.pi * 500 * np.arange(nbr22) / 48000) * 0.006).astype(np.float32)
        br22 = np.stack([br22, br22], axis=1)
        breath_wav = tmp / "breath.wav"
        write_wav(str(breath_wav), np.concatenate([br22, body22, br22], axis=0), 48000)
        j_nb = normalize_job({"width": W, "height": H, "scenes": [{"id": "A", "text": "야 이거 뭐야", "speaker": "지훈",
                                                                 "audio": str(breath_wav), "plate": str(tmp / "bg1.png")}]})
        j_pb = normalize_job({"width": W, "height": H, "protect_breath": True,
                              "scenes": [{"id": "A", "text": "야 이거 뭐야", "speaker": "지훈",
                                          "audio": str(breath_wav), "plate": str(tmp / "bg1.png")}]})
        scs_nb, _ = build_timeline(j_nb, tmp)
        scs_pb, _ = build_timeline(j_pb, tmp)
        snb, spb = scs_nb[0], scs_pb[0]
        ok22a = (snb["protect_breath"] is False and spb["protect_breath"] is True
                 and spb["speech_dur"] > snb["speech_dur"] + 0.35
                 and abs(spb["speech_core_trim"][0] - snb["speech_trim"][0]) < 0.06
                 and spb["speech_trim"][0] <= spb["speech_core_trim"][0] + 1e-9
                 and spb["speech_trim"][1] >= spb["speech_core_trim"][1] - 1e-9
                 and spb["speech_trim"][0] < 0.1 and spb["speech_trim"][1] > 1.2)
        check("T22 protect_breath 약한 호흡(웃음·한숨) 앞뒤 보호", ok22a,
              f"trim normal={snb['speech_trim']} dur={snb['speech_dur']:.2f} → breath trim={spb['speech_trim']} dur={spb['speech_dur']:.2f} core={spb['speech_core_trim']}")
        job_ov = normalize_job({"width": W, "height": H, "gap_after_audio": 0.08, "scenes": [
            {"id": "A", "text": "야 이거 뭐야", "speaker": "지훈", "audio": str(tmp / "d1.wav"), "plate": str(tmp / "bg1.png")},
            {"id": "B", "text": "몰라", "speaker": "태우", "audio": str(tmp / "d2.wav"), "plate": str(tmp / "bg2.png"),
             "overlap_offset": -0.30}]})
        scs_ov, tot_ov = build_timeline(job_ov, tmp)
        A22, B22 = scs_ov[0], scs_ov[1]
        ok22b = (abs(B22["t0"] - (A22["t0"] + A22["dur"] - 0.30)) < 1e-6
                 and abs(tot_ov - (B22["t0"] + B22["dur"])) < 1e-6
                 and A22.get("overlapped_by_next") is True and abs(B22["overlap_offset"] + 0.30) < 1e-6
                 and abs(B22["cues"][0]["start"] - B22["t0"]) < 1e-6)
        job_ov2 = normalize_job({"width": W, "height": H, "scenes": [{"id": "A", "seconds": 1.0},
                                                                        {"id": "B", "seconds": 1.0, "overlap_offset": -5.0}]})
        scs_ov2, _ = build_timeline(job_ov2, tmp)
        job_ov3 = normalize_job({"width": W, "height": H, "scenes": [{"id": "A", "seconds": 1.0},
                                                                        {"id": "B", "seconds": 1.0, "overlap_offset": 0.4}]})
        scs_ov3, _ = build_timeline(job_ov3, tmp)
        ok22c = abs(scs_ov2[1]["t0"] - 0.05) < 1e-6 and abs(scs_ov3[1]["t0"] - 1.0) < 1e-6
        ainfo_ov = build_audio(job_ov, scs_ov, tot_ov, tmp)
        vv = decode_audio(ainfo_ov["voice_wav"], 48000)

        def _rms_at(vv_arr, tt, dd=0.05):
            i0 = int(tt * 48000)
            seg = vv_arr[i0:i0 + int(dd * 48000)]
            return float(np.sqrt(np.mean(seg.astype(np.float64) ** 2))) if len(seg) else 0.0

        ok22d = (_rms_at(vv, B22["t0"] - 0.20, 0.15) > 0.01 and _rms_at(vv, B22["t0"], 0.15) > 0.05
                 and _rms_at(vv, B22["t0"] + 0.15, 0.15) > 0.01)
        check("T22 overlap_offset 음수 초 중첩 시작·타임라인 단축·클램프", ok22b and ok22c and ok22d,
              f"B.t0={B22['t0']:.3f} (A end {A22['t0'] + A22['dur']:.3f}) total={tot_ov:.3f} clamp5→t0={scs_ov2[1]['t0']:.2f} pos→t0={scs_ov3[1]['t0']:.2f}")

        # T23: sub_style cinema_bar — 전폭 반투명 검정 바 + 1줄 흰 고딕(기본 gradient 유지)
        job_grad = normalize_job({"width": W, "height": H, "sub_size": 34, "scenes": [{"id": "A", "seconds": 1.0, "plate": str(tmp / "bg1.png")}]})
        job_bar = normalize_job({"sub_style": "cinema_bar", "width": W, "height": H, "sub_size": 34,
                                 "scenes": [{"id": "A", "seconds": 1.0, "plate": str(tmp / "bg1.png")}]})
        try:
            normalize_job({"sub_style": "fancy", "scenes": [{"id": "A", "seconds": 1.0}]}); bad23 = False
        except ValueError:
            bad23 = True
        ok23a = job_grad["sub_style"] == "gradient" and job_bar["sub_style"] == "cinema_bar" and bad23
        scs_bar, _ = build_timeline(job_bar, tmp)
        R_bar = DuoRenderer(job_bar, scs_bar, tmp, {})
        R_grad = DuoRenderer(job_grad, scs_bar, tmp, {})
        simg_bar, (sbx, sby) = R_bar.sub_image({"text": "몰라.", "speaker": "태우"})
        simg_grad, _ = R_grad.sub_image({"text": "몰라.", "speaker": "태우"})
        ba23 = np.asarray(simg_bar)
        bar_rows = np.where((ba23[:, 2, 3] == 150) & (ba23[:, 2, 0] == 0))[0]
        white23 = ba23[:, :, :3].min(axis=2) >= 230
        white23 = white23 & (ba23[:, :, 3] > 250)
        wr23 = white23.any(axis=1)
        nb23 = 0; inb = False
        for hh in wr23:
            if hh and not inb:
                nb23 += 1; inb = True
            elif not hh:
                inb = False
        ok23b = (simg_bar.width == W and len(bar_rows) > 12 and int(white23.sum()) > 200 and nb23 == 1
                 and int(np.asarray(simg_grad)[:, 2, 3].max()) == 0 and simg_grad.width < W)
        ok23c = abs((sby + simg_bar.height) - (H - round(H * 0.055))) <= 1 and sbx == 0
        check("T23 sub_style cinema_bar 전폭 반투명 바+1줄 흰 글씨·기본 gradient 유지", ok23a and ok23b and ok23c,
              f"bar_w={simg_bar.width} bar_rows={len(bar_rows)} white_px={int(white23.sum())} bands={nb23} grad_w={simg_grad.width} bottom={sby + simg_bar.height}")

        # T24: v1.2.0 통합 미니 렌더 — 신기능 9종을 한 작품에 모두 넣고 QC 5기준 통과 + 기본값 호환
        j_def = normalize_job({"scenes": [{"id": "A", "seconds": 1.0}]})
        check("T24 v1.1.0 기본값 호환(미지정 시 기존 동작)",
              j_def["sub_style"] == "gradient" and j_def["color_mood"] == "none" and j_def["protect_breath"] is False
              and j_def["overlap_offset"] == 0.0 and j_def["outro_cutout"] is None
              and j_def["dramatic_hold"] is False and j_def["silence_drop"] is False)
        t24_job = {
            "title": "v1.2.0 all-features selftest", "width": W, "height": H, "fps": 24, "sub_size": 34,
            "sub_style": "cinema_bar", "bar_alpha": 150, "gap_after_audio": 0.08,
            "outro_cutout": {"cutout": str(tmp / "face.png"), "blackout": 0.6, "hold": 0.9,
                             "fade_in": 0.25, "size": 0.5, "x": 0.5, "y": 0.5, "label": "끝"},
            "bgm_segments": [
                {"track": str(tmp / "bgm1.wav"), "start": 0.0, "end": 2.4, "volume_db": -14, "fade_in": 0.4, "fade_out": 0.4},
                {"track": str(tmp / "bgm2.wav"), "start": 2.0, "end": 99.0, "volume_db": -14, "fade_in": 0.4, "fade_out": 0.4}],
            "scenes": [
                {"id": "S1", "speaker": "지훈", "text": "야, 이거 뭐야?", "audio": str(tmp / "d1.wav"),
                 "plate": str(tmp / "bg1.png"),
                 "split_screen": {"left": {"plate": str(tmp / "bg1.png"), "zoom": 1.05},
                                  "right": {"plate": str(tmp / "bg2.png"), "focus": [0.5, 0.5]},
                                  "ratio": 0.56, "divider_color": "#FFFFFF", "divider_width": 6, "divider_alpha": 255},
                 "color_mood": "neon",
                 "camera": {"keys": [{"t": 0, "z": 1.0}, {"t": 1.3, "z": 1.06, "easing": "ease_out"}]},
                 "lip_sync": {"patch": str(tmp / "patch.png"), "cx": W // 2, "cy": H // 2 - 20},
                 "layers": [{"img": str(tmp / "coin.png"), "at": 0.25, "dur": 0.5, "from": [40, 300], "to": [120, 150],
                             "easing": "ease_out", "bounce": 10}],
                 "pose_frames": [{"imgs": [str(tmp / f"pose{i}.png") for i in range(3)], "at": 0.4, "dur": 0.8,
                                  "frame_dur": 0.25, "x": W - 100, "y": 95}],
                 "hud": [{"mode": "async_balance", "at": 0.1, "dur": 1.05, "count_dur": 0.9,
                          "from": 500000, "to": 407500, "label": "잔고", "x": 16, "y": 14,
                          "font_size": 24, "w": 220}],
                 "thought_cloud": [{"at": 0.3, "dur": 0.85, "x": 350, "y": 92, "w": 200, "h": 110,
                                    "img": str(tmp / "coin.png"), "label": "그때 그 말...", "tail": "bottom_right"}],
                 "popups": [{"style": "kakao", "at": 0.55, "dur": 0.5, "title": "엄마", "lines": ["밥 먹었니?"],
                             "w": 150, "font_size": 18, "x": 478, "y": 24}]},
                {"id": "S2", "speaker": "태우", "text": "몰라.", "audio": str(tmp / "d2.wav"),
                 "plate": str(tmp / "bg2.png"), "overlap_offset": -0.25, "protect_breath": True,
                 "color_mood": "warm",
                 "camera": {"keys": [{"t": 0, "z": 1.05}, {"t": 0.9, "z": 1.0, "x": -14, "easing": "ease_in_out"}]},
                 "hud": [{"type": "counter", "at": 0.05, "dur": 0.55, "from": 0, "to": 3000, "suffix": "원",
                          "x": 16, "y": 14, "font_size": 24}]},
                {"id": "S3", "seconds": 2.5, "plate": str(tmp / "bg1.png"), "color_mood": "cold_blue",
                 "speaker": "태우", "text": "몰라.", "audio": str(tmp / "d2.wav"),
                 "montage_burst": [{"preset": "number_drop", "at": 0.0, "dur": 2.5, "cuts": 8,
                                    "plates": [str(tmp / "bg1.png"), str(tmp / "bg2.png")],
                                    "counter_from": 1250000, "counter_to": 0, "counter_label": "잔고",
                                    "counter_x": 26, "counter_y": 20, "counter_font_size": 34, "shake": 6}],
                 "dramatic_hold": {"at": 0.92, "dur": 1.5}, "silence_drop": {"at": 0.92, "dur": 1.5}},
            ],
        }
        jp24 = tmp / "v120_job.json"
        jp24.write_text(json.dumps(t24_job, ensure_ascii=False), encoding="utf-8")
        o_dir24 = tmp / "v120_out"
        o_dir24.mkdir()
        rc24 = main_render(str(jp24), o_dir24)
        rep24 = json.loads((o_dir24 / "qc_report.json").read_text(encoding="utf-8")) if (o_dir24 / "qc_report.json").exists() else {}
        man24 = json.loads((o_dir24 / "duo_manifest.json").read_text(encoding="utf-8")) if (o_dir24 / "duo_manifest.json").exists() else {}
        check("T24 v1.2.0 통합 미니렌더 QC 5기준 PASS", rc24 == 0 and bool(rep24.get("pass_all")),
              f"rc={rc24} summary={rep24.get('summary')} rhythm={ {k: rep24.get('c1_rhythm', {}).get(k) for k in ('longest_static_s', 'static_windows_ge5s')} }")
        vf24 = rep24.get("v120_features", {})
        c24 = vf24.get("counts", {})
        ok24b = (c24.get("async_balance") == 1 and c24.get("split_screen") == 1 and c24.get("thought_cloud") == 1
                 and c24.get("montage_burst") == 1 and c24.get("color_mood") == 3 and c24.get("outro_cutout") == 1
                 and c24.get("protect_breath") == 1 and c24.get("overlap_cues") == 1
                 and vf24.get("sub_style") == "cinema_bar"
                 and "S3" in (vf24.get("dramatic_hold_scenes") or [])
                 and "S3" in (vf24.get("silence_drop_scenes") or []))
        ms24 = man24.get("scenes") or []
        ok24c = (len(ms24) == 3 and bool(ms24[0].get("split_screen")) and bool(ms24[0].get("thought_cloud"))
                 and bool(ms24[2].get("montage_burst")) and ms24[2].get("color_mood") == "cold_blue"
                 and (man24.get("job") or {}).get("sub_style") == "cinema_bar"
                 and bool((man24.get("job") or {}).get("outro_cutout_resolved")))
        check("T24 v1.2.0 신기능 9종 반영 확인(QC·매니페스트)", ok24b and ok24c, f"counts={c24} man_scenes={len(ms24)}")
        c4_24 = (rep24.get("c4_subtitle_style") or {})
        check("T24 cinema_bar 자막 QC 실측 통과", bool(c4_24.get("pass")),
              f"samples={[{'ok': s.get('ok'), 'bar%': s.get('bar_darker_pct'), 'edge%': s.get('edge_darker_pct'), 'line_h': s.get('main_line_h')} for s in (c4_24.get('samples') or [])]}")
    finally:
        if os.environ.get("DUO_SELFTEST_KEEP"):
            log(f"[selftest] tmp 유지(DUO_SELFTEST_KEEP): {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for _, ok, _ in results if ok)
    log(f"[selftest] {passed}/{len(results)} PASS")
    return 0 if passed == len(results) else 1


# ────────────────────────────── CLI ──────────────────────────────

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="2인 리미티드 애니메이션 전용 렌더러 render_duo_anime.py")
    ap.add_argument("job", nargs="?", help="job.json 경로")
    ap.add_argument("--out", help="출력 폴더 (기본: OUT_DIR 환경변수)")
    ap.add_argument("--qc-only", action="store_true", help="기존 산출물로 QC만 재실행")
    ap.add_argument("--selftest", action="store_true", help="셀프테스트(7기능 + v1.1.0 개선 + v1.2.0 신기능 9종)")
    ap.add_argument("--version", action="store_true")
    args = ap.parse_args(argv)
    if args.version:
        print(f"render_duo_anime.py v{VERSION}")
        return 0
    if args.selftest:
        return selftest()
    if not args.job:
        ap.print_help()
        return 1
    return main_render(args.job, Path(args.out) if args.out else None, qc_only=args.qc_only)


if __name__ == "__main__":
    sys.exit(main())
