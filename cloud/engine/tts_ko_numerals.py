#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tts_ko_numerals — TTS 전용 아라비아 숫자 → 한글 독음 자동 변환 (2026-12-23 태쁘님 지시).

배경: TTS 가 "22년" 같은 아라비아 숫자를 "이십이, 이십이, 이십이년" 으로 더듬거나
      "스물두년" 으로 오독하는 문제를 엔진 차원에서 막는다.

원칙
  · 화면 자막(text/subtitle/sub_cues)은 절대 건드리지 않는다(아라비아 숫자 + 노란 강조 유지,
    한글 숫자 혼입은 hangul_number_issues 게이트가 FAIL 로 차단).
  · **TTS 입력 문자열에만** 이 변환기를 통과시킨다(render_shorts.synthesize_tts 직전,
    render_longform 의 자동 숫자 변환 경로).
  · 이미 한글로 적힌 tts_text 오버라이드는 이중 변환하지 않고, 남아 있는 아라비아 숫자만 바꾼다.
  · 날짜 하이픈(2026-12-05) · 전화(010-1234-5678) · 버전(1.2.0) · 영문 붙은 숫자(K5·1080p)는 그대로 둔다.

규칙 요약
  한자어 수사(년·월·일·원·만·억·조·%·퍼센트·호·층·분·초·회·편·도·위·배·km·cm·m·kg·g·L·ml):
      22년→이십이 년 · 2026년→이천이십육 년 · 6월→유월 · 10월→시월 · 18만 원→십팔만 원
      4억 8천만 원→사억 팔천만 원 · 15%→십오 퍼센트 · 180도→백팔십 도 · 3.5%→삼 점 오 퍼센트
      1,500원→천오백 원
  고유어 수사 1~99(개·명·번·살·잔·병·마리·권·장·대·달·시·시간·곳·줄·컷·벌·채):
      1개→한 개 · 2명→두 명 · 3번→세 번 · 4살→네 살 · 20살→스무 살 · 1시→한 시
      2달→두 달 · 3시간→세 시간 · 100개→백 개(100 이상은 한자어 폴백)

CLI:  python3 tts_ko_numerals.py "22년 만에 1,500원으로 15% 올랐다."
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_DIG = ["영", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"]

# 한자어 수사 단위 — 숫자를 한자어(이십이·백팔십)로 읽는다
SINO_UNITS = {
    "년": "년", "월": "월", "일": "일", "원": "원", "호": "호", "층": "층", "분": "분",
    "초": "초", "회": "회", "편": "편", "도": "도", "위": "위", "배": "배", "개월": "개월",
    "주년": "주년", "%": "퍼센트", "퍼센트": "퍼센트",
    "km": "킬로미터", "cm": "센티미터", "m": "미터", "kg": "킬로그램", "g": "그램",
    "ml": "밀리리터", "L": "리터", "미터": "미터", "킬로미터": "킬로미터",
    "킬로그램": "킬로그램", "리터": "리터", "그램": "그램",
}
# 고유어 수사 단위 — 1~99 는 고유어(한 개·두 명·세 번·스무 살), 100 이상은 한자어 폴백
NATIVE_UNITS = {
    "개": "개", "명": "명", "번": "번", "살": "살", "잔": "잔", "병": "병", "마리": "마리",
    "권": "권", "장": "장", "대": "대", "달": "달", "시": "시", "시간": "시간",
    "곳": "곳", "줄": "줄", "컷": "컷", "벌": "벌", "채": "채",
}
_ALL_UNITS = set(SINO_UNITS) | set(NATIVE_UNITS)
_UNIT_ALT = "|".join(sorted((re.escape(u) for u in _ALL_UNITS), key=len, reverse=True))
# 숫자에 바로 붙는 배수(천·백·십·만·억·조) — '18만', '8천만', '4억'
_MULT_CH = "천백십만억조"
_MULT_VAL = {"천": Decimal(1000), "백": Decimal(100), "십": Decimal(10),
             "만": Decimal(10000), "억": Decimal(100000000), "조": Decimal(1000000000000)}
_NUM = r"\d[\d,]*(?:\.\d+)?"
_PART = rf"{_NUM}[{_MULT_CH}]*"
_PHRASE_RE = re.compile(
    rf"(?<![A-Za-z0-9_])(?P<num>{_PART}(?:\s+{_PART}){{0,3}})"
    rf"(?:\s*(?P<unit>{_UNIT_ALT}))?"
    rf"(?![A-Za-z0-9_])"
)
_ONES = {1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯", 6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉"}
_TENS = {1: "열", 2: "스무", 3: "서른", 4: "마흔", 5: "쉰", 6: "예순", 7: "일흔", 8: "여든", 9: "아흔"}
_TENS_L = {1: "열", 2: "스물", 3: "서른", 4: "마흔", 5: "쉰", 6: "예순", 7: "일흔", 8: "여든", 9: "아흔"}


def _sino_under_10000(n: int) -> str:
    out = ""
    for base, name in ((1000, "천"), (100, "백"), (10, "십")):
        d, n = divmod(n, base)
        if d:
            out += ("" if d == 1 else _DIG[d]) + name
    if n:
        out += _DIG[n]
    return out


def _sino_int(n: int) -> str:
    if n == 0:
        return "영"
    parts = []
    for base, name in ((10 ** 12, "조"), (10 ** 8, "억"), (10 ** 4, "만")):
        if n >= base:
            d, n = divmod(n, base)
            part = _sino_under_10000(d)
            if name == "만" and d == 1:
                part = ""            # 10,000 → '만'
            parts.append(part + name)
    if n:
        parts.append(_sino_under_10000(n))
    return " ".join(parts)


def _sino_decimal(s: str) -> str:
    ip, _, dp = s.partition(".")
    out = _sino_int(int(ip)) if ip else "영"
    if dp:
        out += " 점 " + " ".join(_DIG[int(c)] if c.isdigit() else c for c in dp if c.isdigit())
    return out


def _native_int(n: int) -> str:
    if n == 0:
        return "영"
    if n < 10:
        return _ONES[n]
    t, o = divmod(n, 10)
    return (_TENS_L[t] if o else _TENS[t]) + (_ONES[o] if o else "")


def _part_value(part: str) -> Decimal | None:
    """'4억'·'8천만'·'1,500' → 값(Decimal). 실패하면 None."""
    m = re.fullmatch(r"(\d[\d,]*(?:\.\d+)?)([천백십만억조]*)", part.strip())
    if not m:
        return None
    try:
        v = Decimal(m.group(1).replace(",", ""))
    except InvalidOperation:
        return None
    for ch in m.group(2):
        v *= _MULT_VAL[ch]
    return v


def _convert_phrase(num_part: str, unit: str | None) -> tuple[str, bool] | None:
    """숫자 덩어리 + 단위 → (읽을 말, 변환됨). 규칙에 없으면 None."""
    parts = [p for p in re.split(r"\s+", num_part.strip()) if p]
    if not parts:
        return None
    vals = []
    for p in parts:
        v = _part_value(p)
        if v is None:
            return None
        vals.append(v)
    total = sum(vals, Decimal(0))
    has_mult = len(parts) > 1 or any(p[-1:] in _MULT_CH for p in parts)
    is_int = total == total.to_integral_value()
    ival = int(total) if is_int else None

    if unit:
        if unit in NATIVE_UNITS and not has_mult and is_int and 1 <= ival <= 99:
            reading = _native_int(ival)
        elif unit == "월" and is_int and not has_mult and ival == 6:
            return "유월", True
        elif unit == "월" and is_int and not has_mult and ival == 10:
            return "시월", True
        else:
            reading = _sino_int(ival) if is_int else _sino_decimal(str(total))
        u_read = SINO_UNITS.get(unit) or NATIVE_UNITS.get(unit) or unit
        return f"{reading} {u_read}", True
    reading = _sino_int(ival) if is_int else _sino_decimal(str(total))
    return reading, True


def numerals_to_tts_stats(text: str) -> tuple[str, int]:
    """TTS 입력 문자열의 아라비아 숫자를 한글 독음으로 바꾼다 → (문자열, 변환 건수)."""
    if not text:
        return text, 0
    s = str(text)
    try:
        saved: list[str] = []

        def _keep(m):
            saved.append(m.group(0))
            return "\x00" + chr(65 + (len(saved) - 1) % 26) + "\x00"

        # 1) 날짜·전화(하이픈으로 이어진 숫자), 버전(1.2.0)은 건드리지 않는다
        s = re.sub(r"(?<![\d.])\d{1,8}(?:-\d{1,8})+", _keep, s)
        s = re.sub(r"\d+\.\d+\.\d+(?:\.\d+)*", _keep, s)

        count = 0

        def _repl(m: "re.Match") -> str:
            nonlocal count
            num_part = m.group("num")
            unit = m.group("unit")
            # 영문에 붙은 숫자(K5·1080p·5G)는 그대로 — 정규식 경계에서 걸러지지만 한 번 더 확인
            end = m.end()
            if end < len(s) and (s[end].isascii() and s[end].isalpha()):
                return m.group(0)
            got = _convert_phrase(num_part, unit)
            if not got:
                return m.group(0)
            reading, changed = got
            if changed:
                count += 1
            return reading

        s = _PHRASE_RE.sub(_repl, s)
        # 2) 보호해 둔 하이픈·버전 숫자 복원
        for i, raw in enumerate(saved):
            s = s.replace("\x00" + chr(65 + i % 26) + "\x00", raw)
        return s, count
    except Exception:  # noqa: BLE001 — 숫자 변환 실패로 렌더를 죽이지 않는다
        return text, 0


def numerals_to_tts(text: str) -> str:
    """TTS 입력 문자열 전용 변환(간단 형태)."""
    return numerals_to_tts_stats(text)[0]


if __name__ == "__main__":
    import sys
    sample = " ".join(sys.argv[1:]) or (
        "22년 만에 2026년 6월 10월, 18만 원이 4억 8천만 원으로 15% 올라 180도 달라졌다. "
        "3.5% 1,500원 1개 2명 3번 4살 20살 1시 2달 3시간 100개")
    out, n = numerals_to_tts_stats(sample)
    print(out)
    print(f"(변환 {n}건)")
