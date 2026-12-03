#!/usr/bin/env python3
"""컷 전환·모션 카탈로그 — MoneyPrinterTurbo(⭐147k) 스타일 효과의 ffmpeg 이식.

MPT 는 MoviePy 로 ① 페이드 인/아웃 ② 4방향 슬라이드 인/아웃 ③ 줌 인/아웃(Ken Burns,
1.0↔1.2, 서브픽셀 크롭) ④ 컷마다 무작위로 섞는 shuffle ⑤ 정지컷 smooth zoom 을 쓴다.
우리 파이프라인은 ffmpeg subprocess 라 MoviePy 코드를 그대로 쓸 수 없으므로, 같은
'효과 어휘'를 xfade 전환 + zoompan 모션으로 옮기고 job JSON 으로 고를 수 있게 한다.

★★ 총 길이 보존 규칙 (자막·오디오가 컷 누적 시간에 묶여 있음) ★★
   컷 i 의 시작은 C(i-1)=Σ dur, 끝은 C(i)=C(i-1)+dur 다. 전환은 그 경계 **앞**에서
   시작해 경계에서 끝난다(offset = C(i-1) - x, duration = x). 들어오는 컷은 앞쪽에
   x 초를 덧대므로 결과 길이는
        (C(i-1) - x) + (dur + x) = C(i)   ← 정확히 누적 합
   이 되어 영상·자막·오디오가 1프레임도 밀리지 않는다.
   (AI 초안은 겹친 만큼 총 길이가 줄어드는 방식을 제안했는데, 그러면 자막·오디오가
    전환마다 0.28초씩 앞당겨져 6컷이면 1.4초 어긋난다 — 채택하지 않았다.)

사용:
    import shorts_tx as TX
    plan = TX.plan(entries, "auto", "auto", seed=job_title)   # 컷별 전환·모션 결정
    TX.build_xfade_video(parts, plan, out_mp4, 1080, 1240)
"""
from __future__ import annotations

import hashlib
import subprocess
import sys

FPS = 30

# ── 전환 카탈로그 ────────────────────────────────────────────────────────────
#   ffmpeg xfade 이름과 1:1. "mpt" 열은 MoneyPrinterTurbo 의 같은 효과.
#   flash(흰/검 번쩍임)는 2026-11-30 피드백("화이트 플래시·거친 슬라이드는 어색하다")으로
#   auto 에서는 절대 쓰지 않고, 이름을 직접 지정했을 때만 쓴다.
TRANSITIONS: dict[str, dict] = {
    # 부드러운 기본 계열
    "fade":       {"dur": 0.28, "auto": True,  "mpt": "fade",      "desc": "크로스 디졸브"},
    "dissolve":   {"dur": 0.30, "auto": True,  "mpt": None,        "desc": "노이즈 섞인 디졸브"},
    "smoothleft": {"dur": 0.30, "auto": True,  "mpt": "slide_in",  "desc": "부드러운 좌측 슬라이드"},
    "smoothright":{"dur": 0.30, "auto": True,  "mpt": "slide_in",  "desc": "부드러운 우측 슬라이드"},
    "smoothup":   {"dur": 0.30, "auto": True,  "mpt": "slide_in",  "desc": "부드러운 위쪽 슬라이드"},
    "smoothdown": {"dur": 0.30, "auto": True,  "mpt": "slide_in",  "desc": "부드러운 아래쪽 슬라이드"},
    "circleopen": {"dur": 0.32, "auto": True,  "mpt": None,        "desc": "원형으로 열림"},
    "circleclose":{"dur": 0.32, "auto": True,  "mpt": None,        "desc": "원형으로 닫힘"},
    # 명시 선택용 (auto 제외)
    "slideleft":  {"dur": 0.26, "auto": False, "mpt": "slide_out", "desc": "좌로 밀림"},
    "slideright": {"dur": 0.26, "auto": False, "mpt": "slide_out", "desc": "우로 밀림"},
    "slideup":    {"dur": 0.26, "auto": False, "mpt": "slide_out", "desc": "위로 밀림"},
    "slidedown":  {"dur": 0.26, "auto": False, "mpt": "slide_out", "desc": "아래로 밀림"},
    "coverleft":  {"dur": 0.30, "auto": False, "mpt": None,        "desc": "좌에서 덮음"},
    "coverright": {"dur": 0.30, "auto": False, "mpt": None,        "desc": "우에서 덮음"},
    "revealleft": {"dur": 0.30, "auto": False, "mpt": None,        "desc": "좌로 걷힘"},
    "revealright":{"dur": 0.30, "auto": False, "mpt": None,        "desc": "우로 걷힘"},
    "wipeleft":   {"dur": 0.24, "auto": False, "mpt": None,        "desc": "딱딱한 와이프"},
    "wiperight":  {"dur": 0.24, "auto": False, "mpt": None,        "desc": "딱딱한 와이프"},
    "zoomin":     {"dur": 0.34, "auto": False, "mpt": "zoom_in",   "desc": "줌 전환"},
    "fadeblack":  {"dur": 0.30, "auto": False, "mpt": None,        "desc": "검정 경유(플래시)"},
    "fadewhite":  {"dur": 0.30, "auto": False, "mpt": None,        "desc": "흰색 경유(플래시)"},
}
AUTO_TRANSITIONS = [k for k, v in TRANSITIONS.items() if v["auto"]]

# ── 모션 카탈로그 ────────────────────────────────────────────────────────────
#   zoom_in/zoom_out = MPT 의 zoomin_transition/zoomout_transition(1.0↔1+amount)
#   pan_left/pan_right = MPT 에는 없지만 같은 어휘(정지·저모션 컷에 자연스러움)
MOTIONS = {
    "none":     {"auto": True,  "desc": "움직이지 않음"},
    "zoom_in":  {"auto": True,  "mpt": "zoomin_transition",  "desc": "천천히 확대"},
    "zoom_out": {"auto": True,  "mpt": "zoomout_transition", "desc": "천천히 축소"},
    "pan_left": {"auto": True,  "mpt": None,                 "desc": "천천히 좌로 이동"},
    "pan_right":{"auto": True,  "mpt": None,                 "desc": "천천히 우로 이동"},
}
AUTO_MOTIONS = ["zoom_in", "zoom_out", "pan_left", "pan_right"]

MAX_XFADE = 0.40          # 전환 최대 길이
MIN_XFADE = 0.14          # 이보다 짧으면 그 컷은 전환 없이 붙인다
MIN_CUT_FOR_XFADE = 0.90  # 이보다 짧은 컷은 전환이 먹을 자리가 없어 무전환


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _seed(*parts) -> int:
    h = hashlib.md5("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(h[:8], 16)


def normalize_transition(raw) -> str:
    """job 값 → 카탈로그 이름. auto/빈값은 'auto', 모르는 이름은 auto 로."""
    s = str(raw or "").strip().lower()
    if s in ("", "auto", "1", "on", "true", "fancy"):
        return "auto"
    if s in ("none", "off", "0", "false", "cut", "hard"):
        return "none"
    return s if s in TRANSITIONS else "auto"


def normalize_motion(raw) -> str:
    s = str(raw or "").strip().lower()
    if s in ("", "auto", "1", "on", "true", "fancy"):
        return "auto"
    if s in ("none", "off", "0", "false", "still", "static"):
        return "none"
    return s if s in MOTIONS else "auto"


def motion_amount(dur: float, punch: float = 0.0) -> float:
    """컷 길이에 맞춘 확대/이동 폭 — 짧은 컷은 조금 크게, 긴 컷은 은은하게."""
    if dur <= 2.5:
        a = 0.10
    elif dur <= 4.5:
        a = 0.075
    elif dur <= 8.0:
        a = 0.055
    else:
        a = 0.04
    if punch > 0.001:      # 이미 punch 로 확대하는 컷은 모션을 줄인다
        a = max(0.02, a * 0.5)
    return round(a, 3)


def plan(entries: list[dict], transition="auto", motion="auto",
         seed: str = "", xfade_dur: float | None = None) -> list[dict]:
    """컷 목록 → 컷별 {'into': 전환명|None, 'x': 초, 'motion': 이름, 'amount': 폭, 'why': 근거}.

    entries 는 [{'dur': float, 'punch': float, 'audio': str, 'badges': list, 'freeze': bool,
                'transition': str|None, 'motion': str|None}] 를 담는다(전부 선택).
    """
    t_mode, m_mode = normalize_transition(transition), normalize_motion(motion)
    n = len(entries)
    off = _seed(seed, n)
    # 같은 전환이 연달아 나오면 눈에 띈다 — 컷마다 '다음 것'으로 돌려 쓴다
    t_seq = AUTO_TRANSITIONS
    m_seq = AUTO_MOTIONS
    out: list[dict] = []

    for i, e in enumerate(entries):
        dur = float(e.get("dur") or 0)
        punch = float(e.get("punch") or 0)
        # ── 모션 ──────────────────────────────────────────────
        own_m = normalize_motion(e.get("motion")) if e.get("motion") not in (None, "") else m_mode
        if own_m == "auto":
            if punch > 0.001 or e.get("freeze"):
                m_name, why = "none", "punch/정지컷"
            elif dur < 0.9:
                m_name, why = "none", "0.9초 미만"
            elif i == 0:
                m_name, why = "zoom_in", "첫 컷"
            elif e.get("badges"):
                m_name, why = "zoom_in", "배지 컷"
            elif str(e.get("audio") or "").lower() == "orig":
                m_name = ["zoom_out", "pan_left", "pan_right"][(i + off) % 3]
                why = "현장음 컷"
            else:
                prev_m = out[-1]["motion"] if out else ""
                m_name = m_seq[(i + off) % len(m_seq)]
                if m_name == prev_m:                       # 앞 컷과 같은 모션 금지
                    m_name = m_seq[(i + off + 1) % len(m_seq)]
                why = "자동"
        elif own_m == "none":
            m_name, why = "none", "지정 없음"
        else:
            m_name, why = own_m, "지정"
        amount = 0.0 if m_name == "none" else motion_amount(dur, punch)

        # ── 전환 (이 컷으로 '들어올' 때) ────────────────────────
        own_t = normalize_transition(e.get("transition")) if e.get("transition") not in (None, "") else t_mode
        into, x, t_why = None, 0.0, ""
        if i == 0:
            t_why = "첫 컷"
        elif own_t == "none":
            t_why = "지정 없음"
        else:
            prev_dur = float(entries[i - 1].get("dur") or 0)
            base = xfade_dur if xfade_dur else None
            if own_t != "auto":
                name = own_t
                base = base or TRANSITIONS[name]["dur"]
            else:
                name = t_seq[(i - 1 + off) % len(t_seq)]
                if out and out[-1].get("into") == name:    # 앞 전환과 겹치면 다음 것으로
                    name = t_seq[(i - 1 + off + 1) % len(t_seq)]
                base = base or TRANSITIONS[name]["dur"]
            x = _clamp(base, MIN_XFADE, MAX_XFADE) if base else 0.0
            x = min(x, 0.45 * prev_dur, 0.45 * dur)          # 컷 앞뒤를 45% 넘게 먹지 않게
            if min(prev_dur, dur) < MIN_CUT_FOR_XFADE or x < MIN_XFADE:
                into, x, t_why = None, 0.0, f"짧은 컷({min(prev_dur, dur):.2f}s)"
            else:
                into, t_why = name, ("지정" if own_t != "auto" else "자동")
        out.append({"into": into, "x": round(x, 3), "motion": m_name,
                    "amount": amount, "why": f"{t_why}/{why}"})
    return out


# ── 모션 필터 문자열 ─────────────────────────────────────────────────────────
def _smoothstep(p: str) -> str:
    """0~1 진행값 p 를 부드럽게(3p²-2p³) — 시작·끝이 튀지 않는다."""
    return f"({p}*{p}*(3-2*{p}))"


def motion_filter(media_h: int, motion: str, amount: float, dur: float,
                  fps: int = FPS, w: int = 1080, oversample: float = 2.0) -> str:
    """zoompan 한 줄. oversample>1 이면 먼저 키워서 크롭 양자화(정수 반올림)를 줄인다.

    MPT 는 Pillow EXTENT 로 서브픽셀 샘플링을 하지만 ffmpeg zoompan 은 크롭 위치를
    정수로 반올림한다. 2배로 키운 뒤 zoompan 하면 오차가 0.5px 로 줄어 느린 줌에서도
    떨림이 보이지 않는다(실측: 1배 zoompan 은 4초 줌에서 0.5~1px 흔들림).
    """
    if motion not in MOTIONS or motion == "none" or amount <= 0.001:
        return ""
    frames = max(2, int(round(dur * fps)))
    p = f"on/{frames}"
    ease = _smoothstep(p)
    w2 = int(round(w * oversample / 2) * 2)
    h2 = int(round(media_h * oversample / 2) * 2)
    head = f"scale={w2}:{h2}:flags=lanczos," if oversample and oversample > 1.001 else ""
    if motion == "zoom_in":
        z = f"1+{amount:.4f}*{ease}"
    elif motion == "zoom_out":
        z = f"1+{amount:.4f}*(1-{ease})"
    else:  # pan_left / pan_right — 확대 상태에서 창을 옮긴다
        z = f"1+{amount + 0.05:.4f}"
    zexpr = (f"{z}" if motion in ("zoom_in", "zoom_out")
             else f"{z}")
    if motion == "pan_left":
        xe = f"(iw-iw/zoom)*(1-{ease})"
    elif motion == "pan_right":
        xe = f"(iw-iw/zoom)*{ease}"
    else:
        xe = "iw/2-(iw/zoom/2)"
    return (f"{head}zoompan=z='{zexpr}':x='{xe}':y='ih/2-(ih/zoom/2)'"
            f":d=1:s={w}x{media_h}:fps={fps},setsar=1")


# ── xfade 조립 ───────────────────────────────────────────────────────────────
def build_xfade_video(parts: list, durs: list[float], plan_: list[dict], out_path,
                      w: int, h: int, fps: int = FPS, crf: int = 18,
                      preset: str = "veryfast", ffmpeg: str = "ffmpeg",
                      total: float | None = None, pre_padded: bool = False) -> bool:
    """컷 mp4 들을 xfade 로 이어 붙인다. 실패하면 False (호출부가 concat 으로 폴백).

    parts  : 컷별 조용한 mp4 경로
    durs   : 컷별 '계획' 길이(초) — 렌더된 실제 길이가 아니라 자막·오디오가 쓰는 값
    plan_  : plan() 결과 (into/x 사용). plan_[0] 은 첫 컷이라 전환이 없다.
    """
    n = len(parts)
    if n < 2 or n != len(durs) or n != len(plan_):
        return False
    if any(not plan_[i].get("into") or plan_[i]["x"] <= 0 for i in range(1, n)):
        # 전환할 컷이 하나도 없으면 concat 이 더 싸다
        if all(not plan_[i].get("into") for i in range(1, n)):
            return False
    total = round(total if total is not None else sum(durs), 3)
    inputs: list[str] = []
    for p in parts:
        inputs += ["-i", str(p)]

    fc: list[str] = []
    for i in range(n):
        x = float(plan_[i]["x"]) if i else 0.0
        # pre_padded=True 면 컷 mp4 가 이미 앞쪽에 x 초(실제 프리롤)를 갖고 있다
        pad = f",tpad=start_mode=clone:start_duration={x:.3f}" if (x > 0 and not pre_padded) else ""
        fc.append(f"[{i}:v]settb=AVTB,fps={fps},format=yuv420p{pad}[s{i}]")

    prev = "s0"
    cum = float(durs[0])
    for i in range(1, n):
        x = float(plan_[i]["x"])
        name = plan_[i]["into"] or "fade"
        if not plan_[i].get("into") or x <= 0:
            # 전환 없이 붙이기 — 길이를 계획값에 맞춰 자르고 이어 붙인다
            fc.append(f"[{prev}]trim=duration={cum:.3f},setpts=PTS-STARTPTS[j{i}]")
            fc.append(f"[s{i}]trim=duration={max(0.04, float(durs[i])):.3f},setpts=PTS-STARTPTS[t{i}]")
            fc.append(f"[j{i}][t{i}]concat=n=2:v=1:a=0,settb=AVTB,fps={fps},format=yuv420p[c{i}]")
            prev = f"c{i}"
            cum += float(durs[i])
            continue
        off = max(0.0, cum - x)
        fc.append(f"[{prev}][s{i}]xfade=transition={name}:duration={x:.3f}:offset={off:.3f}[x{i}]")
        prev = f"x{i}"
        cum = off + float(durs[i]) + x          # = 이전 누적 + dur
    fc.append(f"[{prev}]tpad=stop_mode=clone:stop_duration=0.5,"
              f"trim=duration={total:.3f},setpts=PTS-STARTPTS[v]")

    cmd = [ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", ";".join(fc),
           "-map", "[v]", "-an", "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
           "-pix_fmt", "yuv420p", "-r", str(fps), "-t", f"{total:.3f}",
           "-movflags", "+faststart", str(out_path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("[tx] xfade 실패 — 무전환 concat 으로 폴백: "
              + (r.stderr or "")[-400:], file=sys.stderr)
        return fallback_concat(parts, durs, plan_, out_path, w, h, fps, crf, preset, ffmpeg,
                               total, pre_padded)
    used = " ".join(f"{plan_[i]['into']}({plan_[i]['x']}s)" for i in range(1, n) if plan_[i].get("into"))
    n_tr = sum(1 for i in range(1, n) if plan_[i].get("into"))
    print(f"[tx] xfade {n_tr}개 / 컷 {n}개 · {total:.2f}s · {used or '없음'}")
    return True


def fallback_concat(parts: list, durs: list[float], plan_: list[dict], out_path,
                    w: int, h: int, fps: int = FPS, crf: int = 18,
                    preset: str = "veryfast", ffmpeg: str = "ffmpeg",
                    total: float | None = None, pre_padded: bool = False) -> bool:
    """xfade 가 실패했을 때의 안전망 — 프리롤 x 를 잘라내고 무전환으로 정확히 잇는다.

    (컷 mp4 가 프리롤을 갖고 있어도 길이·경계가 계획값과 같아진다)
    """
    n = len(parts)
    total = round(total if total is not None else sum(durs), 3)
    inputs: list[str] = []
    for p in parts:
        inputs += ["-i", str(p)]
    fc = []
    for i in range(n):
        x = float(plan_[i].get("x") or 0) if pre_padded else 0.0
        fc.append(f"[{i}:v]settb=AVTB,fps={fps},format=yuv420p,"
                  f"trim=start={x:.3f}:duration={float(durs[i]):.3f},setpts=PTS-STARTPTS[s{i}]")
    fc.append("".join(f"[s{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]")
    cmd = [ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", ";".join(fc),
           "-map", "[v]", "-an", "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
           "-pix_fmt", "yuv420p", "-r", str(fps), "-t", f"{total:.3f}", str(out_path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("[tx] concat 폴백도 실패: " + (r.stderr or "")[-300:], file=sys.stderr)
        return False
    print("[tx] 무전환 concat 폴백으로 이어 붙였습니다")
    return True


def describe(plan_: list[dict]) -> str:
    """로그용 한 줄 요약."""
    bits = []
    for i, p in enumerate(plan_):
        t = f"{p['into']} {p['x']:.2f}s" if p.get("into") else "cut"
        m = p["motion"] if p["motion"] != "none" else "-"
        bits.append(f"#{i + 1}:{t}/{m}")
    return " · ".join(bits)
