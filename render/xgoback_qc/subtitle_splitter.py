#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""✂️ 『엑스의 고백』 자막 — TTS 독음↔자막 숫자 대조 + 1줄 순차 큐 분할기 (xgoback_qc).

엔진 공식(render/render_longform.py `underline_subtitle_layer`):
    px    = max(24, int(화면높이 * 0.062 * sub_scale))
    max_w = int(화면너비 * 0.78)
  720p(sub_scale 1.19) → px 53 · max_w 998px · 글꼴 render/fonts/Pretendard-Bold.otf

하는 일
  1) `verify_tts_sub(tts_text, sub_text)` — TTS 한글 독음(예: 십팔만 원)과 자막 아라비아 숫자(18만 원)가
     같은 숫자를 말하는지 대조하고, 자막에 아직 한글 숫자가 남았으면 FAIL 로 잡는다.
  2) `split_single_line(text)` — 폭을 넘는 문장을 **동시 2줄이 아닌 순차 1줄 큐 2개 이상**으로
     어절/호흡(문장부호) 단위로 분할하고, 줄 폭 비율로 시간을 배분한다.
  3) CLI — job JSON 전체 검사(`--check`), 한 문장 분할 테스트(`--text`), 분할 계획 저장(`--plan-out`).

CLI:
  python3 render/xgoback_qc/subtitle_splitter.py --check work/ep15/job_ep15_60.json
  python3 render/xgoback_qc/subtitle_splitter.py --check job.json --json --plan-out split_plan.json
  python3 render/xgoback_qc/subtitle_splitter.py --text "견적서엔 대당 십팔만 원이었습니다." --duration 3.58
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
FONT_CANDIDATES = [
    REPO / "render" / "fonts" / "Pretendard-Bold.otf",
    REPO / "render" / "fonts" / "Pretendard-Black.otf",
]

RES_SPECS = {"720p": (1280, 720), "1080p": (1920, 1080)}

# ── 폭 측정 ─────────────────────────────────────────────────────────────────
_font_cache: dict = {}


def find_font(font_path: str | Path | None = None) -> Path | None:
    cands = []
    if font_path:
        cands.append(Path(font_path).expanduser())
    env = Path("/workspace/pickle-meeting-room/render/fonts")
    for c in FONT_CANDIDATES + [env / "Pretendard-Bold.otf"]:
        cands.append(c)
    for c in cands:
        try:
            if c.exists():
                return c
        except OSError:
            continue
    return None


def _pil_font(px: int, font_path: str | Path | None = None):
    fp = find_font(font_path)
    if fp is None:
        return None
    key = (str(fp), int(px))
    if key not in _font_cache:
        try:
            from PIL import ImageFont  # noqa: WPS433
            _font_cache[key] = ImageFont.truetype(str(fp), int(px))
        except Exception:  # noqa: BLE001
            _font_cache[key] = None
    return _font_cache[key]


def _approx_width(text: str, px: int) -> float:
    w = 0.0
    for ch in text:
        if ch == " ":
            w += px * 0.30
        elif ord(ch) < 128:
            w += px * (0.62 if ch.isdigit() else 0.56)
        else:
            w += px * 1.00
    return w


def text_width(text: str, px: int, font_path: str | Path | None = None) -> float:
    f = _pil_font(px, font_path)
    if f is not None:
        try:
            return float(f.getlength(text))
        except Exception:  # noqa: BLE001
            pass
    return _approx_width(text, px)


def subtitle_metrics(resolution: str = "720p", sub_scale: float = 1.19) -> dict:
    w, h = RES_SPECS.get(resolution, RES_SPECS["720p"])
    px = max(24, int(h * 0.062 * (sub_scale or 1.0)))
    max_w = int(w * 0.78)
    return {"resolution": resolution, "w": w, "h": h, "sub_scale": sub_scale, "px": px, "max_w": max_w}


# ── 1줄 순차 큐 분할 ─────────────────────────────────────────────────────────
def _greedy_lines(words: list[str], max_w: float, px: int, font_path=None) -> int:
    lines, cur = 1, ""
    for w in words:
        test = (cur + " " + w).strip()
        if not cur or text_width(test, px, font_path) <= max_w:
            cur = test
        else:
            lines += 1
            cur = w
    return lines


def _split_oversized_words(words: list[str], max_w: float, px: int, font_path=None) -> list[str]:
    out = []
    for w in words:
        if text_width(w, px, font_path) <= max_w:
            out.append(w)
            continue
        buf = ""
        for ch in w:
            if not buf or text_width(buf + ch, px, font_path) <= max_w:
                buf += ch
            else:
                out.append(buf)
                buf = ch
        if buf:
            out.append(buf)
    return out


def _looks_number_word(w: str) -> bool:
    w = re.sub(r"[.,!?\"'()\[\]]", "", w or "")
    if not w:
        return False
    if re.fullmatch(r"\d[\d,]*(?:\.\d+)?[십백천만억조]*", w):
        return True
    if any(ch in SINO_SMALL or ch in SINO_BIG for ch in w) and all(ch in SINO_ALL for ch in w):
        return True
    return w in NATIVE_TENS or w in NATIVE_ONES or w.startswith(tuple(NATIVE_TENS))


def _bad_break(prev_w: str, next_w: str) -> bool:
    """숫자와 단위(원·명·대…) 또는 숫자와 숫자를 줄바꿈으로 떼면 안 된다."""
    if not prev_w or not next_w:
        return False
    nxt = next_w.lstrip("(['\"")
    if any(nxt.startswith(u) for u, _ in STANDALONE_UNITS) and _looks_number_word(prev_w):
        return True
    if _looks_number_word(prev_w) and _looks_number_word(next_w):
        return True
    return False


def split_single_line(text: str, max_w: float | None = None, px: int = 53,
                      font_path: str | Path | None = None) -> list[str]:
    """폭을 넘는 문장을 어절/호흡 단위의 순차 1줄 큐 여러 개로 나눈다.

    반환: 각 줄 문자열 목록(길이 1이면 분할 불필요). 모든 줄 폭 <= max_w.
    """
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    max_w = float(max_w if max_w is not None else 998)
    if text_width(text, px, font_path) <= max_w:
        return [text]

    words = _split_oversized_words(text.split(" "), max_w, px, font_path)
    n = len(words)
    if n == 1:
        return words

    # 인접 구간 폭 캐시: W[i][j] = words[i:j] 를 공백으로 이은 폭
    W = [[0.0] * (n + 1) for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n + 1):
            W[i][j] = text_width(" ".join(words[i:j]), px, font_path)

    k = max(1, _greedy_lines(words, max_w, px, font_path))
    # k 줄이 안 되면 한 줄씩 늘린다
    while k <= n:
        INF = float("inf")
        dp = [[INF] * (k + 1) for _ in range(n + 1)]
        back = [[-1] * (k + 1) for _ in range(n + 1)]
        dp[0][0] = 0.0
        for j in range(1, n + 1):
            for l in range(1, min(k, j) + 1):
                for i in range(l - 1, j):
                    if dp[i][l - 1] == INF:
                        continue
                    wd = W[i][j]
                    # 한 단어가 줄 폭을 넘는 경우(이미 글자 분할됨)는 허용
                    overflow = 0.0 if (j - i == 1 and wd > max_w) else (0.0 if wd <= max_w else 1e12 + wd)
                    slack = max(0.0, max_w - wd)
                    cost = slack * slack + overflow
                    # 문장부호 뒤가 아니면 호흡이 끊긴다 — 약한 벌점
                    if j < n and not words[j - 1].endswith((".", "!", "?", "…", ",", "요")):
                        cost += (0.18 * max_w) ** 2
                    # 숫자+단위(예: 사백이십만 | 원으로) 사이는 끊지 않는다 — 강한 벌점
                    if j < n and _bad_break(words[j - 1], words[j]):
                        cost += (0.65 * max_w) ** 2
                    total = dp[i][l - 1] + cost
                    if total < dp[j][l]:
                        dp[j][l] = total
                        back[j][l] = i
        if dp[n][k] < INF:
            cuts = []
            j, l = n, k
            while l > 0:
                i = back[j][l]
                cuts.append((i, j))
                j, l = i, l - 1
            cuts.reverse()
            return [" ".join(words[i:j]) for i, j in cuts]
        k += 1
    return words


def allocate_time(lines: list[str], duration: float | None = None, px: int = 53,
                  font_path: str | Path | None = None, min_cue_s: float = 0.55) -> list[dict]:
    """줄 폭 비율로 시간을 배분한다. duration 이 있으면 start/end(초)까지 채운다."""
    widths = [max(1.0, text_width(l, px, font_path)) for l in lines] if lines else []
    total = sum(widths) or 1.0
    ratios = [w / total for w in widths]
    if duration and duration > 0 and len(lines) > 0:
        # 최소 길이 보장 (전체가 충분히 길 때만) → 다시 비율 정규화
        if duration >= min_cue_s * len(lines):
            secs = [max(min_cue_s, duration * r) for r in ratios]
            s = sum(secs)
            secs = [x * duration / s for x in secs]
        else:
            secs = [duration * r for r in ratios]
        out, t = [], 0.0
        for line, w, r, sec in zip(lines, widths, ratios, secs):
            out.append({"text": line, "width": round(w, 1), "ratio": round(r, 4),
                        "start": round(t, 3), "end": round(t + sec, 3), "seconds": round(sec, 3)})
            t += sec
        return out
    out, acc = [], 0.0
    for idx, (line, w, r) in enumerate(zip(lines, widths, ratios), 1):
        out.append({"index": idx, "text": line, "width": round(w, 1), "ratio": round(r, 4),
                    "start_frac": round(acc, 4), "end_frac": round(acc + r, 4)})
        acc += r
    return out


def plan_cues(text: str, duration: float | None = None, *, resolution: str = "720p",
              sub_scale: float = 1.19, font_path=None) -> dict:
    m = subtitle_metrics(resolution, sub_scale)
    lines = split_single_line(text, m["max_w"], m["px"], font_path)
    cues = allocate_time(lines, duration, m["px"], font_path)
    return {
        "text": str(text or "").strip(),
        "split": len(lines) > 1,
        "metrics": m,
        "lines": lines,
        "cues": cues,
        "full_width": round(text_width(re.sub(r"\s+", " ", str(text or "").strip()), m["px"], font_path), 1),
    }


# ── 한글 숫자 ↔ 아라비아 숫자 대조 ───────────────────────────────────────────
SINO_DIG = {"영": 0, "공": 0, "일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}
SINO_SMALL = {"십": 10, "백": 100, "천": 1000}
SINO_BIG = {"만": 10 ** 4, "억": 10 ** 8, "조": 10 ** 12}
SINO_ALL = set(SINO_DIG) | set(SINO_SMALL) | set(SINO_BIG)

NATIVE_TENS = {"스무": 20, "스물": 20, "서른": 30, "마흔": 40, "쉰": 50, "예순": 60, "일흔": 70, "여든": 80, "아흔": 90, "열": 10}
NATIVE_ONES = {"하나": 1, "한": 1, "둘": 2, "두": 2, "셋": 3, "세": 3, "넷": 4, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9}
NATIVE_SMALL_MULTI = ("스무", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔", "다섯", "여섯", "일곱", "여덟", "아홉", "하나", "열")
NATIVE_SINGLE = ("한", "두", "세", "네", "둘", "셋", "넷")

# 토큰 끝에 붙은 단위(긴 것부터)
ATTACHED_UNITS = [
    ("퍼센트", "percent"), ("개월", "month"), ("미터", "distance"), ("짜리", ""),
    ("원", "won"), ("할", "hal"), ("대", "count"), ("석", "count"), ("명", "count"),
    ("살", "age"), ("해", "year"), ("달", "month"), ("년", "year"), ("개", "count"),
    ("번", "count"), ("초", "time"), ("분", "time"), ("배", "multiple"), ("층", "count"),
    ("곳", "count"), ("마리", "count"), ("잔", "count"), ("권", "count"), ("%", "percent"),
    ("m", "distance"), ("M", "distance"),
]
# 독립 단위 토큰(앞머리)
STANDALONE_UNITS = [
    ("퍼센트", "percent"), ("프로", "percent"), ("%", "percent"), ("할", "hal"), ("원", "won"),
    ("대", "count"), ("석", "count"), ("명", "count"), ("살", "age"), ("세", "age"), ("해", "year"),
    ("달", "month"), ("년", "year"), ("개월", "month"), ("개", "count"), ("번", "count"),
    ("초", "time"), ("분", "time"), ("미터", "distance"), ("m", "distance"), ("배", "multiple"),
    ("층", "count"), ("곳", "count"), ("마리", "count"), ("잔", "count"), ("권", "count"),
]
PARTICLES = ["이었습니다", "입니다", "이었고", "이고", "이면", "이며", "이나", "까지", "부터",
             "짜리", "이란", "으로", "에서", "에게", "은", "는", "이", "가", "을", "를", "에", "도",
             "만", "과", "와", "의", "로", "면", "고", "요", "다", "째", "씩", "쯤", "엔"]
UNIT_SUFFIXES = set(PARTICLES) | {"", "로", "이", "가", "은", "는", "을", "를", "에"}
# 한글 수사처럼 보이지만 실제로는 일반 단어인 토큰 — 숫자로 세지 않는다
AMBIGUOUS_WORDS = {"이번", "이해", "오해", "사해", "일해", "한해", "천해", "백해",
                   "이날", "그날", "요즘", "오늘", "내일", "어제"}


def _parse_sino(s: str) -> int | None:
    if not s or any(ch not in SINO_ALL for ch in s):
        return None
    total = section = 0
    num = None
    for ch in s:
        if ch in SINO_DIG:
            num = SINO_DIG[ch]
        elif ch in SINO_SMALL:
            if num is None:
                num = 1
            section += num * SINO_SMALL[ch]
            num = None
        elif ch in SINO_BIG:
            if num is not None:
                section += num
                num = None
            if section == 0:
                section = 1
            total += section * SINO_BIG[ch]
            section = 0
    if num is not None:
        section += num
    return total + section


def _parse_native(s: str) -> int | None:
    if not s:
        return None
    # 열 + 두/세 … 또는 마흔 + 여섯
    for tens, tv in NATIVE_TENS.items():
        if s.startswith(tens):
            rest = s[len(tens):]
            if not rest:
                return tv
            one = NATIVE_ONES.get(rest)
            if one is not None and one < 10:
                return tv + one
            if len(rest) == 1 and rest in SINO_DIG:
                return tv + SINO_DIG[rest]
            return None
    return NATIVE_ONES.get(s)


def _parse_arabic_with_scale(s: str) -> int | float | None:
    m = re.fullmatch(r"(\d[\d,]*(?:\.\d+)?)([십백천만억조]*)", s)
    if not m:
        return None
    num_s, scale = m.group(1), m.group(2)
    try:
        v = float(num_s.replace(",", ""))
    except ValueError:
        return None
    if v.is_integer():
        v = int(v)
    for ch in scale:
        if ch in SINO_SMALL:
            v = v * SINO_SMALL[ch]
        elif ch in SINO_BIG:
            v = v * SINO_BIG[ch]
    return v


def _strip_attached_unit(tok: str) -> tuple[str, str, str]:
    """토큰 끝의 단위를 떼어 (숫자부분, 단위카테고리, 단위원문) 반환."""
    for unit, cat in ATTACHED_UNITS:
        if tok.endswith(unit) and len(tok) > len(unit):
            return tok[: -len(unit)], cat, unit
    return tok, "", ""


def _strip_particle(s: str) -> str:
    for p in PARTICLES:
        if s.endswith(p) and len(s) > len(p):
            return s[: -len(p)]
    return s


def _next_unit(tokens: list[str], i: int) -> tuple[str, str]:
    """다음 토큰이 단위로 시작하고 그 뒤가 조사/꼬리(째·씩·짜리…)이면 (단위카테고리, 단위원문).

    '오천 권리금' 의 '권리금' 처럼 일반 단어를 단위로 오인하지 않도록 꼬리를 검사한다.
    """
    if i + 1 >= len(tokens):
        return "", ""
    nxt = tokens[i + 1]
    for unit, cat in STANDALONE_UNITS:
        if not nxt.startswith(unit):
            continue
        rest = nxt[len(unit):]
        if rest == "" or rest in UNIT_SUFFIXES or any(rest.startswith(x) for x in ("째", "씩", "쯤", "짜리", "입니다", "이었", "이면", "이고")):
            return cat, unit
    return "", ""


def _num_from_core(core: str) -> tuple[int | float | None, str]:
    """숫자 부분 문자열 → (값, 출처 arabic|hangul)."""
    if not core:
        return None, ""
    if re.fullmatch(r"\d[\d,]*(?:\.\d+)?[십백천만억조]*", core):
        return _parse_arabic_with_scale(core), "arabic"
    if all(ch in SINO_ALL for ch in core):
        v = _parse_sino(core)
        return v, "hangul"
    v = _parse_native(core)
    if v is not None:
        return v, "hangul"
    return None, ""


def _format_arabic(v) -> str:
    if v is None:
        return ""
    try:
        v = int(v) if float(v).is_integer() else v
    except Exception:  # noqa: BLE001
        return str(v)
    if isinstance(v, int):
        if v >= 10 ** 8 and v % 10 ** 8 == 0:
            return f"{v // 10 ** 8}억"
        if v >= 10 ** 4 and v % 10 ** 4 == 0:
            return f"{v // 10 ** 4}만"
        return f"{v:,}"
    return str(v)


def extract_numbers(text: str) -> list[dict]:
    """문장에서 숫자 표현(아라비아·한글 수사·혼용)을 뽑는다.

    반환 항목: {raw, core, unit, unit_raw, value, source('arabic'|'hangul'), index}
    """
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    # 토큰: 한글/숫자/퍼센트가 붙은 덩어리 (마침표·쉼표는 숫자 안에서만 허용)
    raw_tokens = re.findall(r"\d[\d,]*(?:\.\d+)?[가-힣%]*|[가-힣A-Za-z%]+|\S", text)
    # 위 토큰화로 '50m' 같은 숫자+영문 단위는 잘리므로 보정: 숫자 뒤 한글/영문/%
    out: list[dict] = []
    for i, tok in enumerate(raw_tokens):
        if not tok or tok in ".?!,;:~…()[]{}'\"·/":
            continue
        if not (tok[0].isdigit() or tok[0] in SINO_ALL or any(tok.startswith(t) for t in NATIVE_SMALL_MULTI + NATIVE_SINGLE)):
            continue
        if tok in AMBIGUOUS_WORDS:
            continue
        # 숫자+영문 m 처리: '50','m' 로 갈라졌으면 합친다
        if tok[0].isdigit() and i + 1 < len(raw_tokens) and raw_tokens[i + 1].lower() == "m" and re.fullmatch(r"\d[\d,]*(?:\.\d+)?", tok):
            core_val = _parse_arabic_with_scale(tok)
            if core_val is not None:
                out.append({"raw": tok + raw_tokens[i + 1], "core": tok, "unit": "distance",
                            "unit_raw": raw_tokens[i + 1], "value": core_val, "source": "arabic", "index": i})
            continue
        # 단위가 토큰 끝에 붙어 있을 때 (예: 18만원, 3할, 90대, 5%, 46살에, 0원이)
        # 꼬리 조사·단위를 최대 두 겹까지 떼어 보며 숫자로 읽히는 후보를 찾는다.
        seen: set[str] = set()
        stack = [tok]
        cands: list[str] = []
        while stack:
            t = stack.pop()
            if not t or t in seen:
                continue
            seen.add(t)
            cands.append(t)
            for p in PARTICLES:
                if t.endswith(p) and len(t) > len(p):
                    stack.append(t[: -len(p)])
        parsed = None
        for cand in cands:
            core, unit_cat, unit_raw = _strip_attached_unit(cand)
            v, src = _num_from_core(core)
            if v is None and unit_cat == "":
                c2 = _strip_particle(core)
                if c2 != core:
                    core = c2
                    v, src = _num_from_core(core)
            if v is not None:
                parsed = (cand, core, unit_cat, unit_raw, v, src)
                break
        if parsed is None:
            continue
        _cand, core, unit_cat, unit_raw, v, src = parsed
        # 단위가 없으면 다음 토큰이 단위(원/대/명/달/해/년/개월/퍼센트/할/미터/m …)인지 본다
        if not unit_cat:
            uc, ur = _next_unit(raw_tokens, i)
            if uc:
                unit_cat, unit_raw = uc, ur
        # 짧은 한글 수사('한','두','세','네','천','오','영' …)는 단위가 있어야만 숫자로 인정
        is_short = len(core) == 1 or core in NATIVE_SINGLE or core in ("하나", "열")
        if is_short and not unit_cat:
            # 다음 토큰이 '년/달/명…' 도 아니면 숫자 아님 (예: '한' in '한 달' 은 위에서 unit 잡힘)
            continue
        out.append({"raw": _cand + ((" " + unit_raw) if unit_raw and unit_raw not in _cand else ""),
                    "core": core, "unit": unit_cat, "unit_raw": unit_raw,
                    "value": v, "source": src, "index": i})
    return out


def compare_tts_sub(tts_text: str, sub_text: str) -> dict:
    """TTS 독음 ↔ 자막 숫자 대조.

    반환: {ok, issues:[{code,level,message,...}], pairs:[{tts,sub}]}
      NUMBER_MISMATCH — 숫자 개수/값/단위가 다름 (FAIL)
      HANGUL_NUMERAL_IN_SUBTITLE — 자막에 한글 수사가 남음 → 아라비아 숫자로 (FAIL)
    """
    tts_nums = extract_numbers(tts_text)
    sub_nums = extract_numbers(sub_text)
    issues: list[dict] = []

    hangul_in_sub = [n for n in sub_nums if n["source"] == "hangul"]
    if hangul_in_sub:
        samples = [f"'{n['raw']}'→'{_format_arabic(n['value'])}{n.get('unit_raw') or ''}'" for n in hangul_in_sub[:5]]
        issues.append({
            "code": "HANGUL_NUMERAL_IN_SUBTITLE", "level": "FAIL",
            "message": f"자막에 한글 숫자 {len(hangul_in_sub)}개 — 아라비아 숫자로 바꾸세요: {', '.join(samples)}",
            "tokens": hangul_in_sub,
        })

    # 숫자 대조 — 값은 같고 한쪽 단위가 비어 있으면(입자 등) 통과
    pairs = []
    mismatch = []
    if len(tts_nums) != len(sub_nums):
        mismatch.append(f"숫자 개수 다름: TTS {len(tts_nums)}개 vs 자막 {len(sub_nums)}개")
    for i in range(min(len(tts_nums), len(sub_nums))):
        a, b = tts_nums[i], sub_nums[i]
        pairs.append({"tts": a["raw"], "sub": b["raw"], "value": a["value"], "unit": a["unit"]})
        same_val = (abs(float(a["value"]) - float(b["value"])) < 1e-6)
        same_unit = (a["unit"] == b["unit"]) or (not a["unit"]) or (not b["unit"])
        if not same_val or not same_unit:
            mismatch.append(f"#{i + 1}: TTS '{a['raw']}'({a['value']},{a['unit'] or '-'}) ≠ 자막 '{b['raw']}'({b['value']},{b['unit'] or '-'})")
    if mismatch:
        issues.append({"code": "NUMBER_MISMATCH", "level": "FAIL",
                       "message": "TTS 독음과 자막 숫자가 다릅니다 — " + " / ".join(mismatch[:6]),
                       "details": mismatch})
    return {"ok": not issues, "issues": issues, "pairs": pairs,
            "tts_numbers": [n["raw"] for n in tts_nums], "sub_numbers": [n["raw"] for n in sub_nums]}


# ── job 검사 ─────────────────────────────────────────────────────────────────
def check_job(job: dict, resolution: str | None = None, sub_scale: float | None = None,
              font_path=None, allow_hangul_sub: bool = False) -> dict:
    res = resolution or job.get("resolution") or "720p"
    scale = float(sub_scale if sub_scale is not None else (job.get("sub_scale") or 1.19))
    m = subtitle_metrics(res, scale)
    scenes = job.get("scenes") or []
    results = []
    cnt = {"scenes": 0, "hangul_sub": 0, "mismatch": 0, "overflow": 0}
    for sc in scenes:
        sid = sc.get("id") or ""
        if sc.get("silent"):
            continue
        sub_text = re.sub(r"\s+", " ", str(sc.get("text") or "")).strip()
        if not sub_text:
            continue
        tts_text = re.sub(r"\s+", " ", str(sc.get("tts_text") or sub_text)).strip()
        cnt["scenes"] += 1
        cmp_ = compare_tts_sub(tts_text, sub_text)
        hangul = [i for i in cmp_["issues"] if i["code"] == "HANGUL_NUMERAL_IN_SUBTITLE"]
        mism = [i for i in cmp_["issues"] if i["code"] == "NUMBER_MISMATCH"]
        if hangul:
            cnt["hangul_sub"] += 1
        if mism:
            cnt["mismatch"] += 1
        plan = None
        if text_width(sub_text, m["px"], font_path) > m["max_w"]:
            cnt["overflow"] += 1
            dur = sc.get("seconds")
            plan = plan_cues(sub_text, float(dur) if dur else None, resolution=res,
                             sub_scale=scale, font_path=font_path)
        results.append({
            "id": sid,
            "text": sub_text,
            "tts_text": tts_text if tts_text != sub_text else "",
            "width": round(text_width(sub_text, m["px"], font_path), 1),
            "max_w": m["max_w"],
            "hangul_sub": [i["message"] for i in hangul],
            "mismatch": [i["message"] for i in mism],
            "overflow": bool(plan),
            "split_plan": plan["cues"] if plan else None,
            "pairs": cmp_["pairs"],
        })
    fail = cnt["mismatch"] > 0 or (cnt["hangul_sub"] > 0 and not allow_hangul_sub)
    verdict = "FAIL" if fail else ("WARN" if cnt["overflow"] > 0 else "PASS")
    return {"verdict": verdict, "metrics": m, "counts": cnt, "scenes": results}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="『엑스의 고백』 자막 숫자 대조 + 1줄 순차 큐 분할기")
    ap.add_argument("--check", metavar="JOB.json", help="longform job JSON 검사")
    ap.add_argument("--text", help="한 문장 분할 테스트")
    ap.add_argument("--duration", type=float, default=None, help="--text 의 장면 길이(초)")
    ap.add_argument("--res", default="720p", choices=["720p", "1080p"])
    ap.add_argument("--sub-scale", type=float, default=1.19)
    ap.add_argument("--font", default=None, help="Pretendard 폰트 경로(기본: render/fonts)")
    ap.add_argument("--plan-out", default=None, help="--check 결과의 분할 계획을 JSON 으로 저장")
    ap.add_argument("--allow-hangul-sub", action="store_true", help="자막 한글 숫자를 WARN 으로 낮춤")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.text is not None:
        plan = plan_cues(a.text, a.duration, resolution=a.res, sub_scale=a.sub_scale, font_path=a.font)
        if a.json:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            m = plan["metrics"]
            print(f"px {m['px']} · max_w {m['max_w']}px · 전체폭 {plan['full_width']}px → "
                  f"{'분할 ' + str(len(plan['lines'])) + '줄' if plan['split'] else '1줄 OK'}")
            for i, c in enumerate(plan["cues"], 1):
                t = f"  [{c['start']:.2f}–{c['end']:.2f}s]" if "start" in c else f"  (비율 {c['start_frac']:.2f}–{c['end_frac']:.2f})"
                print(f"  큐{i}: {c['text']}  ({c['width']}px, {c['ratio'] * 100:.0f}%){t}")
        return 0

    if not a.check:
        ap.print_help()
        return 2
    p = Path(a.check)
    if not p.exists():
        print(f"FAIL  파일이 없습니다: {p}", file=sys.stderr)
        return 2
    job = json.loads(p.read_text(encoding="utf-8"))
    rep = check_job(job, resolution=a.res if a.res != "720p" else None,
                    sub_scale=a.sub_scale if a.sub_scale != 1.19 else None,
                    font_path=a.font, allow_hangul_sub=a.allow_hangul_sub)
    if a.plan_out:
        plan = {r["id"]: {"text": r["text"], "cues": r["split_plan"]}
                for r in rep["scenes"] if r["split_plan"]}
        Path(a.plan_out).write_text(json.dumps({
            "metrics": rep["metrics"], "plans": plan}, ensure_ascii=False, indent=2), encoding="utf-8")
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        m = rep["metrics"]
        print(f"[자막 검사] {p.name} · {rep['counts']['scenes']}컷 · {m['resolution']} sub_scale {m['sub_scale']} "
              f"(px {m['px']} · max_w {m['max_w']}px)")
        for r in rep["scenes"]:
            tags = []
            if r["hangul_sub"]:
                tags.append(f"[FAIL 한글숫자] {r['hangul_sub'][0]}")
            if r["mismatch"]:
                tags.append(f"[FAIL 불일치] {r['mismatch'][0]}")
            if r["overflow"]:
                cues = " / ".join(c["text"] for c in r["split_plan"])
                tags.append(f"[WARN 폭 {r['width']}px>{m['max_w']} → 순차 1줄 {len(r['split_plan'])}큐] {cues}")
            if tags:
                print(f"  {r['id']}: " + " | ".join(tags))
        c = rep["counts"]
        print(f"\nverdict={rep['verdict']}  (한글숫자 {c['hangul_sub']} · 불일치 {c['mismatch']} · 폭초과 {c['overflow']} / {c['scenes']}컷)")
    return 1 if rep["verdict"] == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
