#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""korean_unit_aliases.py — 한글 TTS·자막 대조용 공용 단위/문자 별칭 (2026-12-30 · 트랙2 C1)

`tts_korean_gate.py` · `check_display_tts_glyph.py` · `render_longform.py` 3곳이
같은 별칭 표를 쓰기 위한 단일 소스다.

  · `%`      → `퍼센트`   (기존 tts_korean_gate.ALIASES)
  · `cctv`   → `씨씨티비` (기존)
  · `도어록` → `도어락`   (기존)
  · `m`      → `미터`     (2026-12-30 수지 제보: 태블릿·공용 미반영분 보강)
  · `km`/`cm`/`mm`/`kg`/`ml`/`g`/`L` → 한글 단위 (영문 단위 뒤 한글이 붙어도 안전)

영문 단위는 **숫자에 붙은 경우만** 치환한다 — `300m` → `300미터`, `2.5km` → `2.5킬로미터.
단어 속 `m`(예: `memo`)이나 `km` 없는 일반 영단어는 건드리지 않는다.

사용법
    from korean_unit_aliases import apply_unit_aliases, UNIT_TEXT_ALIASES
    apply_unit_aliases("직영점이 300m 앞에")  # → "직영점이 300미터 앞에"

render_longform.py 연동(트랙1):
    · `_UNIT_READ` 에 `"m": "미터"` 를 추가하거나 `text_to_tts` 입력에 `apply_unit_aliases()` 적용.
"""
from __future__ import annotations

import re

VERSION = "1.0.0"

# 표기 치환 별칭 (공용 상수 — 3곳 공유)
UNIT_TEXT_ALIASES = {
    "%": "퍼센트",
    "cctv": "씨씨티비",
    "도어록": "도어락",
    "m": "미터",
    "km": "킬로미터",
    "cm": "센티미터",
    "mm": "밀리미터",
    "kg": "킬로그램",
    "ml": "밀리리터",
    "g": "그램",
    "L": "리터",
}

# 영문 단위 — 숫자에 직접 붙은 경우만 (긴 것부터)
_LETTER_UNITS = ("km", "cm", "mm", "kg", "ml", "m", "g", "L")
_LETTER_PATTERNS = [
    (k, re.compile(rf"(?<=\d)\s*{re.escape(k)}(?![A-Za-z])")) for k in _LETTER_UNITS
]

_WORD_ALIASES = (("cctv", "씨씨티비"), ("도어록", "도어락"), ("%", "퍼센트"))


def apply_unit_aliases(text: str) -> str:
    """공용 단위/문자 별칭을 적용한다(원문 순서·공백 유지)."""
    t = str(text or "")
    if not t:
        return t
    # 1) 영문 단위(숫자에 붙은 것만) — '300m' → '300미터'
    for k, pat in _LETTER_PATTERNS:
        t = pat.sub(UNIT_TEXT_ALIASES[k], t)
    # 2) 단어/기호 별칭
    t = t.replace("%", "퍼센트")
    t = t.replace("CCTV", "씨씨티비")
    t = re.sub(r"(?i)cctv", "씨씨티비", t)
    t = t.replace("도어록", "도어락")
    return t


def alias_table_copy() -> dict:
    """테스트·문서용 사본."""
    return dict(UNIT_TEXT_ALIASES)


if __name__ == "__main__":
    import sys
    for s in (sys.argv[1:] or ["직영점이 300m 앞에", "수수료 12%"]):
        print(f"{s}\n  → {apply_unit_aliases(s)}")
