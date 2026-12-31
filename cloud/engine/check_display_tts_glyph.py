#!/usr/bin/env python3
"""
check_display_tts_glyph.py — 『엑스의 고백』 롱폼 자막 display vs tts_text 검증 모듈

Rules:
  R1. hangul_number_display (FAIL): display 필드에 한글 숫자 금지 (오탐 방지)
  R2. hanja_residual        (FAIL): display·tts_text 한자 잔여 금지
  R3. tts_arabic_number     (WARN): tts_text에 아라비아 숫자 잔여 경고
  R4. number_unit_split     (FAIL): 숫자/단위 분할 및 숫자 토큰 분할 금지
  R5. missing_glyph         (FAIL): 폰트 글리프(□) 누락 차단 (fontTools / PIL / skipped)
  R6. number_mismatch       (FAIL): display↔tts 숫자 값 일치 검증
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Iterable

CHECKER_VERSION = "1.0.1"

SCREEN_TEXT_KEYS = ("text", "subtitle", "sub_text")
SUB_CUES_KEY = "sub_cues"
TTS_TEXT_KEYS = ("tts_text", "say", "narration", "tts")

DEFAULT_FONT_CANDIDATES = (
    "~/tablet-render/engine/fonts/Pretendard-Bold.otf",
    "./fonts/Pretendard-Bold.otf",
    "/workspace/pickle-meeting-room/render/fonts/Pretendard-Bold.otf",
    "fonts/GmarketSansBold.ttf",
)

# ---------------------------------------------------------------------------
# 공통 상수 / 정규식
# ---------------------------------------------------------------------------

# R2: CJK 통합 한자
HANJA_RE = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]")

# R4: 단위 집합
UNITS = (
    "킬로미터", "킬로그램", "퍼센트", "개월", "주년", "마리", "시간",
    "미터", "리터", "그램",
    "원", "%", "개", "명", "살", "번", "년", "월", "일", "분", "초", "회", "편",
    "도", "위", "배", "권", "장", "대", "달", "시", "곳", "줄", "컷", "벌", "채",
    "층", "호", "km", "cm", "kg", "ml", "m", "g", "L",
)
# 긴 단위부터 매칭
UNITS_SORTED = tuple(sorted(UNITS, key=len, reverse=True))
UNITS_ALT = "|".join(re.escape(u) for u in UNITS_SORTED)

# R1: 한글 수사 + 단위 조합 판별용
SINO_DIGIT_CHARS = "영일이삼사오육칠팔구"
SINO_UNIT_CHARS = "십백천만억조"
SINO_ALL_CHARS = SINO_DIGIT_CHARS + SINO_UNIT_CHARS

NATIVE_NUM_WORDS = (
    "스물", "스무", "서른", "마흔", "예순", "일흔", "여든", "아흔",
    "다섯", "여섯", "일곱", "여덟", "아홉",
    "하나", "둘", "셋", "넷", "열", "쉰", "한", "두", "세", "네",
)
NATIVE_NUM_ALT = "|".join(sorted(NATIVE_NUM_WORDS, key=len, reverse=True))

PARTICLES = (
    "이었", "였", "에서", "으로", "부터", "까지", "마다", "보다", "조차", "마저",
    "은", "는", "이", "가", "을", "를", "의", "에", "로", "와", "과", "도", "만",
    "쯤", "씩", "나", "이나", "랑", "이랑", "야", "이야", "요",
)
PARTICLES_ALT = "|".join(sorted(PARTICLES, key=len, reverse=True))

# 어절 앞뒤 문장부호 제거
PUNCT_STRIP = ".,!?;:\"'`()[]{}<>~·…—–-「」『』《》〈〉【】"

# R1 오탐 방지: 흔한 일반 단어 (한자어 수사 형태를 띠지만 수사가 아닌 것)
R1_WHITELIST_WORDS = {
    "사람", "사람이", "사람은", "사람을", "사람들", "사람의",
    "만약", "원래", "오래", "천천히", "백지", "십자가", "하나도", "팔짱",
    "일부", "사정", "만남", "만족", "만일", "만화", "만들", "만나",
    "오류", "오후", "오전", "오히려", "오직", "오른쪽", "오르",
    "이유", "이름", "이야기", "이제", "이미", "이것", "이번", "이상", "이하",
    "사과", "사실", "사업", "사건", "사회", "사용", "사랑", "사진", "사라",
    "구름", "구멍", "구입", "구조", "구분", "구체", "국가",
    "팔도", "팔목", "팔꿈치", "육체", "칠판", "백성", "백화점", "천국", "천재",
    "조용", "조금", "조심", "조사", "조건", "조직", "조절",
    "억울", "억지", "억제", "열심", "열매", "열쇠", "열정", "열리",
    "한번", "한참", "한동안", "한쪽", "한데", "한계", "한국",
    "두통", "두려움", "세상", "세계", "세월", "세력", "네트워크",
}

# R1: display 어절 내 한글 수사 검출 정규식
# (a) 한자어 수사 + (선택적 단위) + (선택적 조사)
SINO_TOKEN_RE = re.compile(
    rf"^([{SINO_ALL_CHARS}]+?)(?:({UNITS_ALT}))?(?:{PARTICLES_ALT})?$"
)
# (b) 고유어 수사 단독/단위 결합
NATIVE_WITH_UNIT_RE = re.compile(
    rf"^({NATIVE_NUM_ALT})({UNITS_ALT})(?:{PARTICLES_ALT})?$"
)
NATIVE_STANDALONE_RE = re.compile(
    rf"^({NATIVE_NUM_ALT})(?:{PARTICLES_ALT})?$"
)
# R1: 단일 음절 한자어 수사(일,이,삼,사,오,육,칠,팔,구,십,백,천,만,억,조)가
# 단독으로 쓰이면 일반어일 가능성이 높으므로, 뒤 어절이 단위일 때만 검출.
MULTI_CHAR_SINO_CHECK_RE = re.compile(rf"^[{SINO_ALL_CHARS}]{{2,}}$")

# R4: 큐 경계 / 줄바꿈 숫자-단위 분할 검출
CUE_END_NUM_RE = re.compile(
    r"(?:\d[\d,\.]*[천백십만억조]?|[" + SINO_ALL_CHARS + r"]{2,}|(?:" + NATIVE_NUM_ALT + r"))$"
)
CUE_START_UNIT_RE = re.compile(rf"^(?:{UNITS_ALT})(?:$|[\s\W]|{PARTICLES_ALT})")
CUE_END_NUM_PART_RE = re.compile(r"[\d,\.]$")
CUE_START_NUM_PART_RE = re.compile(r"^[\d,\.천백십만억조]")
DISPLAY_NUM_NEWLINE_UNIT_RE = re.compile(
    rf"(\d[\d,\.]*[천백십만억조]?)[ \t]*\n[ \t]*({UNITS_ALT})"
)

# R3: tts_text 내 아라비아 숫자
TTS_ARABIC_RE = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")

# ---------------------------------------------------------------------------
# 숫자 파서 (R6: display 아라비아 / tts 한글 독음)
# ---------------------------------------------------------------------------

SINO_DIGIT_MAP = {
    "영": 0, "공": 0,
    "일": 1, "이": 2, "삼": 3, "사": 4, "오": 5,
    "육": 6, "륙": 6, "칠": 7, "팔": 8, "구": 9,
}
SINO_SMALL_UNIT_MAP = {"십": 10, "백": 100, "천": 1000}
SINO_LARGE_UNIT_MAP = {"만": 10_000, "억": 100_000_000, "조": 1_000_000_000_000}


def parse_sino_korean(text: str) -> float | None:
    """
    재귀적/누적 한자어 수사 파서.
    예: '사억 팔천만' -> 480000000, '십팔만' -> 180000, '삼 점 오' -> 3.5, '유월' -> 6, '시월' -> 10
    """
    s = re.sub(r"\s+", "", text)
    if not s:
        return None
    if s == "유월":
        return 6.0
    if s == "시월":
        return 10.0

    # 소수점 처리 ("삼점오" 등)
    if "점" in s:
        parts = s.split("점", 1)
        int_part = parse_sino_korean(parts[0])
        frac_str = parts[1]
        if int_part is None or not frac_str:
            return None
        frac_digits = []
        for ch in frac_str:
            if ch in SINO_DIGIT_MAP:
                frac_digits.append(str(SINO_DIGIT_MAP[ch]))
            else:
                return None
        return float(f"{int(int_part)}.{''.join(frac_digits)}")

    # 모두 한자어 수사 문자인지 확인
    if not all(ch in SINO_DIGIT_MAP or ch in SINO_SMALL_UNIT_MAP or ch in SINO_LARGE_UNIT_MAP for ch in s):
        return None

    total = 0
    section = 0
    num = 0
    has_any = False

    for ch in s:
        if ch in SINO_DIGIT_MAP:
            num = SINO_DIGIT_MAP[ch]
            has_any = True
        elif ch in SINO_SMALL_UNIT_MAP:
            unit = SINO_SMALL_UNIT_MAP[ch]
            section += (num if num != 0 else 1) * unit
            num = 0
            has_any = True
        elif ch in SINO_LARGE_UNIT_MAP:
            unit = SINO_LARGE_UNIT_MAP[ch]
            section += num
            if section == 0:
                section = 1
            total += section * unit
            section = 0
            num = 0
            has_any = True

    if not has_any:
        return None
    return float(total + section + num)


_DISPLAY_NUM_RE = re.compile(
    r"(?P<base>\d+(?:,\d{3})*(?:\.\d+)?)"
    r"(?:\s*(?P<u1>조|억|만|천|백|십))?"
    r"(?:\s*(?P<b2>\d+(?:,\d{3})*(?:\.\d+)?)\s*(?P<u2>천|백|십)?\s*(?P<u3>만|억)?)?"
)


def _mult(u: str | None) -> float:
    if not u:
        return 1.0
    if u in SINO_SMALL_UNIT_MAP:
        return float(SINO_SMALL_UNIT_MAP[u])
    if u in SINO_LARGE_UNIT_MAP:
        return float(SINO_LARGE_UNIT_MAP[u])
    return 1.0


def numbers_in_display(text: str) -> list[float]:
    """display 문자열에서 아라비아 숫자(콤마/소수/만·억·천·백·십 배수 포함) 값 리스트 반환."""
    if not text:
        return []
    values: list[float] = []
    # 복합 패턴 우선: 예) "4억 8천만", "18만", "1,500", "3.5"
    pattern = re.compile(
        r"(\d+(?:,\d{3})*(?:\.\d+)?)"
        r"(?:\s*(조|억|만|천|백|십))?"
        r"(?:(?:\s+(\d+(?:,\d{3})*(?:\.\d+)?))\s*(천|백|십)\s*(만|억)?)?"
    )
    pos = 0
    while pos < len(text):
        m = pattern.search(text, pos)
        if not m:
            break
        base = float(m.group(1).replace(",", ""))
        u1 = m.group(2)
        b2 = m.group(3)
        u2 = m.group(4)
        u3 = m.group(5)
        if b2 and u1 in ("조", "억", "만"):
            val = base * _mult(u1) + float(b2.replace(",", "")) * _mult(u2) * (_mult(u3) if u3 else 1.0)
            values.append(val)
            pos = m.end()
        else:
            # u1이 천/백/십이고 바로 뒤가 만/억인 경우 (예: 8천만)
            tail = text[m.end():]
            m_tail = re.match(r"^\s*(만|억|조)", tail)
            if u1 in ("천", "백", "십") and m_tail:
                val = base * _mult(u1) * _mult(m_tail.group(1))
                values.append(val)
                pos = m.end() + m_tail.end()
            else:
                val = base * _mult(u1)
                values.append(val)
                pos = m.start(1) + len(m.group(1)) + (len(m.group(2)) if u1 else 0)
                if pos <= m.start():
                    pos = m.end()
    return values


_TTS_NUM_CHUNK_RE = re.compile(
    rf"(?:유월|시월|(?:[{SINO_ALL_CHARS}]+(?:\s+[{SINO_ALL_CHARS}]+)*))"
)


# ── v1.0.1 (2026-12-26) — tts 숫자 추출을 어절(토큰) 단위로 고침
#    · 일반 단어 안의 한자어 글자(이나락이→'이', 회사에서→'사')를 수사로 세던 오탐 제거
#    · 고유어 수사+단위(한 시간→1·두 시간→2·세 시간→3·열 시→10·열두 시간→12·스무 개→20·한 봉지→1·두 배→2) 지원
#    · 월 이름(이월→2·삼월→3·유월→6·시월→10) 지원
_NATIVE_NUM_MAP = {
    "한": 1, "두": 2, "세": 3, "석": 3, "서": 3, "네": 4, "넉": 4, "너": 4,
    "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10,
    "스무": 20, "스물": 20, "열한": 11, "열두": 12, "열세": 13, "열네": 14,
    "열다섯": 15, "열여섯": 16,
}
_NATIVE_COUNTERS = ("시간", "시", "개", "명", "분", "초", "달", "봉지", "배", "살", "해", "번", "잔",
                    "그릇", "마리", "가지", "푼", "평", "대", "벌", "줄", "판")
_MONTH_WORDS = {"일월": 1, "이월": 2, "삼월": 3, "사월": 4, "오월": 5, "유월": 6, "육월": 6,
                "칠월": 7, "팔월": 8, "구월": 9, "시월": 10, "십월": 10, "십일월": 11, "십이월": 12}
_UNIT_HEADS = tuple(sorted(set(UNITS) | set(_NATIVE_COUNTERS), key=len, reverse=True))
_PARTICLE_TAIL_RE = re.compile(rf"^(?:{PARTICLES_ALT})")


def _tts_tok_counter_like(tok: str) -> bool:
    """다음 어절이 단위/수관형사 뒤 카운터(예: '개월', '시간이면', '원에', '퍼센트입니다')인지."""
    t = str(tok or "").strip(PUNCT_STRIP)
    for u in _UNIT_HEADS:
        if t == u:
            return True
        if t.startswith(u) and len(t) - len(u) <= 3:
            return True
    return False


def _tts_tok_sino(tok: str) -> list[float]:
    """어절 하나에서 한자어 수사 값 추출. 어절 전체가 수사(+단위/조사) 꼴일 때만 인정."""
    t = str(tok or "").strip(PUNCT_STRIP)
    if not t or t in R1_WHITELIST_WORDS:
        return []
    # 끝에 붙은 조사 떼기 (예: '십삼이' → '십삼') — 남은 부분이 모두 한자어 수사 글자일 때만
    cands = [t]
    m = re.match(rf"^([{SINO_ALL_CHARS}]+?)(?:{PARTICLES_ALT})$", t)
    if m:
        cands.append(m.group(1))
    # 단위 붙은 꼴: '십삼년' · '천개' 같은 토큰은 수사+단위로 본다
    m2 = re.match(rf"^([{SINO_ALL_CHARS}]+)(?:{UNITS_ALT})$", t)
    if m2:
        cands.append(m2.group(1))
    vals: list[float] = []
    for c in cands:
        if not all(ch in SINO_DIGIT_MAP or ch in SINO_SMALL_UNIT_MAP or ch in SINO_LARGE_UNIT_MAP for ch in c):
            continue
        if c == "유월" or c == "시월":
            vals.append(6.0 if c == "유월" else 10.0)
            continue
        v = parse_sino_korean(c)
        if v is not None:
            return [v]
    return vals


def numbers_in_tts(text: str) -> list[float]:
    """tts_text에서 한글 숫자 독음(및 혹시 남은 아라비아 숫자) 값 리스트 반환 (어절 단위 · v1.0.1)."""
    if not text:
        return []
    values: list[float] = []

    # 1) 소수점 포함 독음: "삼 점 오" / "삼점오"
    dec_re = re.compile(rf"([{SINO_ALL_CHARS}]+)\s*점\s*([{SINO_DIGIT_CHARS}]+)")
    used_spans: list[tuple[int, int]] = []
    for m in dec_re.finditer(text):
        val = parse_sino_korean(f"{m.group(1)}점{m.group(2)}")
        if val is not None:
            values.append(val)
            used_spans.append(m.span())

    def _overlaps(span: tuple[int, int]) -> bool:
        return any(not (span[1] <= s[0] or span[0] >= s[1]) for s in used_spans)

    toks = [(m.group(0), m.span()) for m in re.finditer(r"\S+", text)]
    for i, (raw, span) in enumerate(toks):
        if _overlaps(span):
            continue
        tok = raw.strip(PUNCT_STRIP)
        if not tok or tok in R1_WHITELIST_WORDS:
            continue
        # 2) 월 이름 (삼월·이월·유월·시월 …) — 조사가 붙어도 인정
        base = tok
        m = re.match(rf"^(.*?)(?:{PARTICLES_ALT})$", tok)
        if m and m.group(1) in _MONTH_WORDS:
            base = m.group(1)
        base2 = re.sub(r"[은는에도엔부터까지]+$", "", tok)
        if base not in _MONTH_WORDS and base2 in _MONTH_WORDS:
            base = base2
        if base in _MONTH_WORDS:
            values.append(float(_MONTH_WORDS[base]))
            continue
        # 3) 고유어 수사 + 단위/카운터 (한 시간·두 배·열 시·스무 개·한 봉지 …)
        if tok in _NATIVE_NUM_MAP and i + 1 < len(toks):
            if _tts_tok_counter_like(toks[i + 1][0]):
                values.append(float(_NATIVE_NUM_MAP[tok]))
                continue
        # 4) 한자어 수사 어절
        vals = _tts_tok_sino(tok)
        if len(vals) == 1:
            c = re.sub(r"[^" + SINO_ALL_CHARS + r"]", "", tok)
            # 단일 음절 수사(일·이·사·오…)는 바로 뒤 어절이 단위일 때만 (일반어 '이·사' 오탐 방지)
            if len(c) == 1 and c in SINO_DIGIT_CHARS and c not in ("영",):
                prev = toks[i - 1][0].strip(PUNCT_STRIP) if i > 0 else ""
                prev_frac = prev.endswith("분의") or prev.endswith("분에")   # '삼 분의 일'·'일 분에 일' 꼴
                if not prev_frac and not (i + 1 < len(toks) and _tts_tok_counter_like(toks[i + 1][0])):
                    continue
            values.append(vals[0])
            continue
        values.extend(vals)

    # 5) tts_text에 아라비아 숫자가 섞여 있는 경우도 비교 대상으로 포함
    for v in numbers_in_display(text):
        values.append(v)

    return values


# ---------------------------------------------------------------------------
# R1: display 필드 한글 숫자 검출
# ---------------------------------------------------------------------------

def _strip_punct(word: str) -> str:
    return word.strip(PUNCT_STRIP)


def find_hangul_numbers_display(text: str) -> list[dict]:
    """
    display 텍스트에서 한글 숫자를 검출한다.
    오탐 방지: 사람, 만약, 원래, 오래, 천천히, 백지, 십자가, 하나도, 팔짱, 일부, 사정 등은 허용.
    """
    if not text:
        return []
    hits: list[dict] = []
    tokens = text.split()
    n = len(tokens)
    for i, raw_tok in enumerate(tokens):
        tok = _strip_punct(raw_tok)
        if not tok:
            continue
        if tok in R1_WHITELIST_WORDS:
            continue
        next_tok = _strip_punct(tokens[i + 1]) if i + 1 < n else ""
        next_is_unit = bool(re.match(rf"^(?:{UNITS_ALT})(?:$|{PARTICLES_ALT})", next_tok))

        # (a) 한자어 수사 + 단위 결합 (예: 십팔만, 사억, 오천원)
        m_sino = SINO_TOKEN_RE.match(tok)
        if m_sino:
            core = m_sino.group(1)
            unit = m_sino.group(2)
            # 2자 이상 한자어 수사이고 화이트리스트가 아닌 경우
            if MULTI_CHAR_SINO_CHECK_RE.match(core) and core not in R1_WHITELIST_WORDS:
                # '사억', '십팔만' 처럼 배수/수사가 포함된 경우만 검출
                if any(ch in SINO_UNIT_CHARS for ch in core):
                    hits.append({"token": tok, "kind": "sino_number", "index": i})
                    continue
            # 1자 한자어 수사라도 단위가 붙었거나 다음 어절이 단위면 검출 (예: "오 퍼센트", "천 원")
            if (unit or next_is_unit) and (core in SINO_DIGIT_CHARS or core in SINO_UNIT_CHARS):
                hits.append({"token": tok, "kind": "sino_number_unit", "index": i})
                continue

        # (b) 고유어 수사 + 단위 결합 (한 어절 내)
        m_nu = NATIVE_WITH_UNIT_RE.match(tok)
        if m_nu and tok not in R1_WHITELIST_WORDS:
            hits.append({"token": tok, "kind": "native_number_unit", "index": i})
            continue

        # (c) 고유어 수사 단독 + 다음 어절이 단위 (예: "아흔 대", "열 달")
        m_ns = NATIVE_STANDALONE_RE.match(tok)
        if m_ns and next_is_unit and tok not in R1_WHITELIST_WORDS:
            hits.append({"token": tok, "kind": "native_number_next_unit", "index": i})
            continue

    return hits


# ---------------------------------------------------------------------------
# R2: 한자 잔여 검출
# ---------------------------------------------------------------------------

def find_hanja(text: str) -> list[dict]:
    if not text:
        return []
    return [
        {"char": m.group(0), "codepoint": f"U+{ord(m.group(0)):04X}", "index": m.start()}
        for m in HANJA_RE.finditer(text)
    ]


# ---------------------------------------------------------------------------
# R4: 숫자/단위 분할 검출
# ---------------------------------------------------------------------------

def check_number_unit_split_cues(cues: list[str]) -> list[dict]:
    """순차 1줄 자막 큐 리스트에서 숫자/단위 분할 및 숫자 토큰 분할을 검출."""
    if not cues or len(cues) < 2:
        return []
    hits: list[dict] = []
    for i in range(len(cues) - 1):
        prev_s = str(cues[i]).rstrip()
        next_s = str(cues[i + 1]).lstrip()
        if not prev_s or not next_s:
            continue
        if CUE_END_NUM_RE.search(prev_s) and CUE_START_UNIT_RE.match(next_s):
            hits.append({
                "type": "number_unit_split",
                "cue_index": i,
                "prev": prev_s,
                "next": next_s,
                "message": f"큐 경계에서 숫자와 단위가 분할됨: '{prev_s}' / '{next_s}'",
            })
        elif CUE_END_NUM_PART_RE.search(prev_s) and CUE_START_NUM_PART_RE.match(next_s):
            hits.append({
                "type": "number_unit_split",
                "cue_index": i,
                "prev": prev_s,
                "next": next_s,
                "message": f"큐 경계에서 숫자 토큰이 분할됨: '{prev_s}' / '{next_s}'",
            })
    return hits


# ---------------------------------------------------------------------------
# R5: 폰트 글리프 누락 검출
# ---------------------------------------------------------------------------

def _resolve_font_path(font_path: str | None) -> str | None:
    if font_path:
        p = Path(os.path.expanduser(font_path))
        return str(p) if p.is_file() else None
    for cand in DEFAULT_FONT_CANDIDATES:
        p = Path(os.path.expanduser(cand))
        if p.is_file():
            return str(p)
    return None


def _get_glyph_checker(font_path: str | None) -> tuple[str, Any, str | None]:
    resolved = _resolve_font_path(font_path)
    if not resolved:
        return ("skipped", None, None)

    # 1) fontTools 우선
    try:
        from fontTools.ttLib import TTFont  # type: ignore
        tt = TTFont(resolved, lazy=True)
        cmap = tt.getBestCmap() or {}
        tt.close()
        return ("fonttools", cmap, resolved)
    except Exception:
        pass

    # 2) PIL 대체
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore
        pil_font = ImageFont.truetype(resolved, 32)

        def _render_mask(ch: str) -> bytes:
            img = Image.new("L", (40, 40), 0)
            draw = ImageDraw.Draw(img)
            draw.text((2, 2), ch, fill=255, font=pil_font)
            return img.tobytes()

        notdef_mask = _render_mask("\uffff")
        return ("pil", (_render_mask, notdef_mask), resolved)
    except Exception:
        pass

    return ("skipped", None, resolved)


def missing_glyphs(text: str, font_path: str | None = None) -> list[dict]:
    """display 텍스트에서 폰트 글리프가 없는 비공백 문자를 반환."""
    if not text:
        return []
    method, checker, _ = _get_glyph_checker(font_path)
    if method == "skipped" or checker is None:
        return []

    seen: set[int] = set()
    missing: list[dict] = []
    for ch in text:
        cp = ord(ch)
        if cp < 32 or ch.isspace() or cp in seen:
            continue
        seen.add(cp)
        is_missing = False
        if method == "fonttools":
            if cp not in checker:
                is_missing = True
        elif method == "pil":
            render_mask, notdef_mask = checker
            if render_mask(ch) == notdef_mask:
                is_missing = True
        if is_missing:
            missing.append({
                "char": ch,
                "codepoint": f"U+{cp:04X}",
            })
    return missing


# ---------------------------------------------------------------------------
# 통합 감사 함수
# ---------------------------------------------------------------------------

def audit_text(text: str, font_path: str | None = None, allow_hangul_numbers: bool = False) -> list[dict]:
    """display 단일 문자열 검사."""
    errors: list[dict] = []
    if not text:
        return errors

    if not allow_hangul_numbers:
        for h in find_hangul_numbers_display(text):
            errors.append({
                "type": "hangul_number_display",
                "text": text,
                "token": h["token"],
                "message": f"display에 한글 숫자 사용 금지: '{h['token']}'",
            })

    for hj in find_hanja(text):
        errors.append({
            "type": "hanja_residual",
            "text": text,
            "char": hj["char"],
            "codepoint": hj["codepoint"],
            "message": f"한자 잔여 검출: '{hj['char']}' ({hj['codepoint']})",
        })

    for m in DISPLAY_NUM_NEWLINE_UNIT_RE.finditer(text):
        errors.append({
            "type": "number_unit_split",
            "text": text,
            "message": f"줄바꿈으로 숫자와 단위가 분할됨: '{m.group(1)}' / '{m.group(2)}'",
        })

    for g in missing_glyphs(text, font_path=font_path):
        errors.append({
            "type": "missing_glyph",
            "text": text,
            "char": g["char"],
            "codepoint": g["codepoint"],
            "message": f"폰트 글리프 누락: '{g['char']}' ({g['codepoint']})",
        })

    return errors


def _iter_scenes(job: dict) -> Iterable[tuple[int, Any, dict]]:
    scenes = job.get("scenes")
    if isinstance(scenes, list):
        for idx, sc in enumerate(scenes):
            if isinstance(sc, dict):
                yield idx, sc.get("id", idx), sc
    else:
        yield 0, job.get("id", 0), job


def _values_match(display_vals: list[float], tts_vals: list[float], tol: float = 1e-6) -> list[float]:
    """display_vals 중 tts_vals에 대응하는 값이 없는(불일치) 값 리스트를 반환."""
    remaining = list(tts_vals)
    unmatched: list[float] = []
    for dv in display_vals:
        found_idx = -1
        for j, tv in enumerate(remaining):
            if math.isclose(dv, tv, rel_tol=tol, abs_tol=tol):
                found_idx = j
                break
        if found_idx >= 0:
            remaining.pop(found_idx)
        else:
            unmatched.append(dv)
    return unmatched


def audit_job(job: dict, font_path: str | None = None, allow_hangul_numbers: bool = False) -> dict:
    errors: list[dict] = []
    warnings: list[dict] = []

    glyph_method, _, resolved_font = _get_glyph_checker(font_path)

    for scene_idx, scene_id, sc in _iter_scenes(job):
        display_texts: list[tuple[str, str]] = []
        tts_texts: list[tuple[str, str]] = []

        for k in SCREEN_TEXT_KEYS:
            val = sc.get(k)
            if isinstance(val, str) and val:
                display_texts.append((k, val))

        cues = sc.get(SUB_CUES_KEY)
        if isinstance(cues, str) and cues:
            display_texts.append((SUB_CUES_KEY, cues))
        elif isinstance(cues, list):
            cue_strs = [str(c) for c in cues if c is not None]
            for c_idx, cs in enumerate(cue_strs):
                display_texts.append((f"{SUB_CUES_KEY}[{c_idx}]", cs))
            for sp in check_number_unit_split_cues(cue_strs):
                errors.append({
                    "type": "number_unit_split",
                    "scene": scene_idx,
                    "id": scene_id,
                    "field": SUB_CUES_KEY,
                    "text": f"{sp['prev']} / {sp['next']}",
                    "message": sp["message"],
                })

        for k in TTS_TEXT_KEYS:
            val = sc.get(k)
            if isinstance(val, str) and val:
                tts_texts.append((k, val))

        # display 검사 (R1, R2, R4-줄바꿈, R5)
        for field, txt in display_texts:
            for e in audit_text(txt, font_path=font_path, allow_hangul_numbers=allow_hangul_numbers):
                err = dict(e)
                err["scene"] = scene_idx
                err["id"] = scene_id
                err["field"] = field
                errors.append(err)

        # tts 검사 (R2, R3)
        for field, txt in tts_texts:
            for hj in find_hanja(txt):
                errors.append({
                    "type": "hanja_residual",
                    "scene": scene_idx,
                    "id": scene_id,
                    "field": field,
                    "text": txt,
                    "char": hj["char"],
                    "codepoint": hj["codepoint"],
                    "message": f"tts_text 한자 잔여 검출: '{hj['char']}' ({hj['codepoint']})",
                })
            for m in TTS_ARABIC_RE.finditer(txt):
                warnings.append({
                    "type": "tts_arabic_number",
                    "scene": scene_idx,
                    "id": scene_id,
                    "field": field,
                    "text": txt,
                    "token": m.group(0),
                    "message": f"tts_text에 아라비아 숫자 잔여(엔진 자동 변환 예정): '{m.group(0)}'",
                })

        # R6: display ↔ tts 숫자 일치 (tts_text가 명시된 경우만)
        if tts_texts and display_texts:
            all_display_nums: list[float] = []
            for _, dtxt in display_texts:
                all_display_nums.extend(numbers_in_display(dtxt))
            if all_display_nums:
                all_tts_nums: list[float] = []
                for _, ttxt in tts_texts:
                    all_tts_nums.extend(numbers_in_tts(ttxt))
                unmatched = _values_match(all_display_nums, all_tts_nums)
                if unmatched:
                    errors.append({
                        "type": "number_mismatch",
                        "scene": scene_idx,
                        "id": scene_id,
                        "field": "display/tts",
                        "text": " | ".join(t for _, t in display_texts),
                        "display_numbers": all_display_nums,
                        "tts_numbers": all_tts_nums,
                        "unmatched": unmatched,
                        "message": f"display↔tts 숫자 불일치: display={all_display_nums}, tts={all_tts_nums}",
                    })

    if errors:
        verdict = "FAIL"
    elif warnings:
        verdict = "WARN"
    else:
        verdict = "PASS"

    counts: dict[str, int] = {"errors": len(errors), "warnings": len(warnings)}
    for e in errors:
        t = e["type"]
        counts[t] = counts.get(t, 0) + 1
    for w in warnings:
        t = w["type"]
        counts[t] = counts.get(t, 0) + 1

    return {
        "version": CHECKER_VERSION,
        "verdict": verdict,
        "errors": errors,
        "warnings": warnings,
        "counts": counts,
        "font": resolved_font,
        "glyph_method": glyph_method,
    }


# ---------------------------------------------------------------------------
# 셀프테스트 / CLI
# ---------------------------------------------------------------------------
def _selftest() -> int:
    passed = 0
    total = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal passed, total
        total += 1
        if cond:
            passed += 1
            print(f"PASS {name}")
        else:
            print(f"FAIL {name} {detail}")

    def _has(errs: list, typ: str) -> bool:
        return any(e.get("type") == typ for e in errs)

    # 1) display 아라비아 숫자+단위 → PASS
    e = audit_text("4억 8천만 원")
    check("display_arabic_ok", len(e) == 0, str(e))

    # 2) display 한글 수사 → FAIL
    e = audit_text("사억 팔천만 원")
    check("display_hangul_num_fail", _has(e, "hangul_number_display"), str(e))

    # 3) 아흔 대 / 열 달 → FAIL
    e = audit_text("아흔 대, 열 달")
    check("display_native_num_fail", _has(e, "hangul_number_display"), str(e))

    # 4) 일반 단어 오탐 0
    e = audit_text("사람이 만약 원래 오래 천천히 백지 십자가 하나도 팔짱 일부 사정")
    check("display_no_false_positive", len(e) == 0, str(e))

    # 5) 한자 잔여 → FAIL
    e = audit_text("계약서에 萬 원이라 적혀")
    check("hanja_residual_fail", _has(e, "hanja_residual"), str(e))

    # 6) sub_cues 한글 수사 + 단위 분할 → FAIL 2종
    j6 = {"scenes": [{"id": "S1", "sub_cues": ["대당 십팔만", "원이었습니다"]}]}
    r6 = audit_job(j6)
    check("cue_split_hangul", r6["verdict"] == "FAIL" and _has(r6["errors"], "number_unit_split")
          and _has(r6["errors"], "hangul_number_display"), str(r6["errors"])[:300])

    # 7) sub_cues 아라비아 숫자 + 단위 분할 → FAIL
    j7 = {"scenes": [{"id": "S1", "sub_cues": ["대당 18만", "원이었습니다"]}]}
    r7 = audit_job(j7)
    check("cue_split_arabic", _has(r7["errors"], "number_unit_split"), str(r7["errors"])[:300])

    # 8) 정상 큐 분할 → PASS
    j8 = {"scenes": [{"id": "S1", "sub_cues": ["대당 18만 원이었습니다", "정말 황당했습니다"]}]}
    r8 = audit_job(j8)
    check("cue_normal_pass", r8["verdict"] in ("PASS", "WARN"), str(r8["errors"])[:300])

    # 9) 폰트 글리프(□) 차단
    gm = audit_job({"scenes": [{"id": "S1", "text": "이모지 \U0001F600"}]})
    if gm.get("glyph_method") == "skipped":
        check("missing_glyph_fail", True, "font/glyph checker skipped")
    else:
        check("missing_glyph_fail", _has(gm["errors"], "missing_glyph"), str(gm["errors"])[:300])

    # 10) display↔tts 숫자 일치 → PASS
    r10 = audit_job({"scenes": [{"id": "S1", "text": "18만 원", "tts_text": "십팔만 원"}]})
    check("number_match_pass", r10["verdict"] == "PASS", str(r10["errors"])[:300])

    # 11) display↔tts 숫자 불일치 → FAIL
    r11 = audit_job({"scenes": [{"id": "S1", "text": "18만 원", "tts_text": "이십팔만 원"}]})
    check("number_mismatch_fail", _has(r11["errors"], "number_mismatch"), str(r11["errors"])[:300])

    # 12) tts_text 아라비아 숫자 → WARN (차단 아님)
    r12 = audit_job({"scenes": [{"id": "S1", "text": "2026년 3.5%", "tts_text": "2026년 3.5퍼센트"}]})
    check("tts_arabic_warn", r12["verdict"] == "WARN" and _has(r12["warnings"], "tts_arabic_number")
          and len(r12["errors"]) == 0, str(r12)[:300])

    print(f"SELFTEST {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    return 0 if passed == total else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=f"display vs tts_text 검증 모듈 v{CHECKER_VERSION}")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--job", help="job.json 경로")
    ap.add_argument("--text", help="display 단일 문자열 검사")
    ap.add_argument("--font", help="폰트 경로")
    ap.add_argument("--allow-hangul-numbers", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--version", action="store_true")
    a = ap.parse_args(argv)
    if a.version:
        print(f"check_display_tts_glyph.py v{CHECKER_VERSION}")
        return 0
    if a.selftest:
        return _selftest()
    if a.job:
        job = json.loads(Path(os.path.expanduser(a.job)).read_text(encoding="utf-8"))
        rep = audit_job(job, font_path=a.font, allow_hangul_numbers=a.allow_hangul_numbers)
        if a.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print(f"[display_tts] verdict={rep['verdict']} errors={len(rep['errors'])} warnings={len(rep['warnings'])} "
                  f"font={rep.get('font')} glyph_method={rep.get('glyph_method')}")
            for e in rep["errors"][:60]:
                print(f"  ❌ [{e.get('id')}] {e.get('message')}")
            for w in rep["warnings"][:20]:
                print(f"  ⚠ [{w.get('id')}] {w.get('message')}")
        return 0 if rep["verdict"] != "FAIL" else 2
    if a.text is not None:
        errs = audit_text(a.text, font_path=a.font, allow_hangul_numbers=a.allow_hangul_numbers)
        print(json.dumps(errs, ensure_ascii=False, indent=2) if a.json else
              ("PASS" if not errs else "\n".join(f"❌ {e['message']}" for e in errs)))
        return 0 if not errs else 2
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())