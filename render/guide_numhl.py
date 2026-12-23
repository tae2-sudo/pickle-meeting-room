#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""guide_numhl — 자막 숫자 강조 토큰 (아라비아 + 한글 수 표현) · #FFD400

노션 `02` 『엑스의 고백』 절대 규칙 ④ (2026-12-07 태쁘님 확정):
  「도입부(0초~)부터 엔딩까지 아라비아 숫자·한글 숫자(마흔둘 등)·금액·단위 전부
    빠짐없이 노란색(#FFD400)으로 통일한다.」
2026-12-14 — 이 규칙을 엔진에 코드로 박으면서, 자막을 그리는 두 경로와 검사기가
**같은 토큰 규칙**을 쓰도록 이 모듈 하나로 모았다.

  · render_longform.py      → sub_segments()   (box / band 자막)
  · underline_subtitles.py  → num_segments()   (underline 자막 — 엑스의 고백 정본)
  · longform_qc.py          → number_spans()   (렌더 전 검사 · 누락 검출)

2026-12-18 — 오인식 수정 (EP11 v3 검수 S02 "퇴직금 3,200, 대출 3,000"에서 '대출'의 '대'만 노랑):
  · 단위 뒤에 다른 한글이 이어지면 단위로 보지 않는다(경계 검사).
      '3,200, 대출'의 '대'(←대출), '사장님'의 '사장', '오세요'의 '오세'
  · 한 글자 수사 + 단위가 붙어 숫자가 아닌 낱말이 되는 것은 예외 목록으로 막는다.
      사원·사명·사회·오차·세일·세대·이번·천장 …
  · 아라비아 숫자 뒤 단위는 한글로 끝나는 단위에만 경계 검사를 건다('30%요'·'3kg'는 그대로).

이 모듈을 못 불러오면 각 파일은 예전의 아라비아 숫자 전용 동작으로 되돌아간다(안전).
"""
from __future__ import annotations

import re
from typing import List, Tuple

# ── 채널 규격 노랑 (절대 규칙 ④) ─────────────────────────────────────────────
SUB_NUM_YELLOW = (255, 212, 0, 255)          # #FFD400
SUB_NUM_YELLOW_HEX = "#FFD400"

# ── 아라비아 숫자 + 단위 ─────────────────────────────────────────────────────
#   '8,200만 원'처럼 억/만/천에 붙은 단위와, 띄어 쓴 단위(원·명·개…)까지 한 토큰.
_ARABIC_UNITS = [
    "개월", "시간", "주일", "주년", "퍼센트", "달러", "리터", "미터", "그램", "킬로그램",
    "억", "만", "천", "원", "년", "월", "일", "분", "초", "명", "개", "대",
    "마리", "권", "장", "잔", "병", "곳", "가지", "벌", "채", "층", "호", "점",
    "배", "세", "살", "번", "번째", "회", "차", "석", "등", "위", "접시", "끼", "판",
    "통", "상자", "알", "송이", "봉지", "군데", "켤레", "인분", "문제",
    # 2026-12-23 추가 — '180도'·'2시'·'2주'·'3할'·'46달' 단위 토큰 누락 보강
    "도", "시", "주", "할", "달",
    "kg", "cm", "mm", "ml", "km", "g", "L", "%",
]
# 한글로 끝나는 단위 / 라틴·기호 단위를 나눈다 — 경계 검사는 한글 단위에만 건다.
_UNITS_HANGUL = [u for u in _ARABIC_UNITS if re.match(r"[가-힣]", u[-1])]
_UNITS_ALPHA = [u for u in _ARABIC_UNITS if u not in _UNITS_HANGUL]
_ARABIC_UNIT_ALT = "|".join(sorted((re.escape(u) for u in _ARABIC_UNITS), key=len, reverse=True))
_UNIT_H_ALT = "|".join(sorted((re.escape(u) for u in _UNITS_HANGUL), key=len, reverse=True))
_UNIT_A_ALT = "|".join(sorted((re.escape(u) for u in _UNITS_ALPHA), key=len, reverse=True))
# 띄어 쓴 단위(‘3명’은 붙여도, ‘8,200만 원’은 띄어 쓴다) + 조사 일부
_TAIL_UNIT_ALT = ("원|명|개|대|마리|권|장|잔|병|곳|가지|벌|채|층|호|점|배|세|살|번|회|차|"
                  "석|등|위|접시|끼|판|시간|분|초|년|월|일|개월|주일|주년|퍼센트|"
                  "도|시|주|할|달")
_TAIL_PARTICLE = "짜리|어치|까지|부터|이나|정도|만큼|씩|가량|째|번째"

# ── 단위 뒤 경계 ─────────────────────────────────────────────────────────────
# 단위 글자는 뒤에 조사·접미사가 오거나 말이 끝날/비한글로 끊길 때만 단위로 인정한다.
#   '3,200, 대출'의 '대' ← '대출'의 앞글자 (2026-12-18 오인식)
#   '사장님'의 '사장' ← 사(4)+장(단위), '오세요'의 '오세' ← 오(5)+세(단위)
_BOUNDARY_SUFFIXES = [
    # 조사
    "으로", "부터", "까지", "이나", "정도", "만큼", "이다", "였다", "입니다", "이었다",
    "은", "는", "이", "가", "을", "를", "도", "만", "에", "의", "과", "와", "로",
    "씩", "나", "쯤", "째", "번째",
    # 서술격 조사 활용형 ('5,000원인데'·'3명일 때'·'5,000원인 사람')
    "인데", "이고", "이며", "이면", "이니까", "인지", "인가", "이지만", "이란", "이게",
    "일까", "이야", "인", "일",
    # 단위에 붙는 접미사 ('3년치', '3일간', '3,000원짜리', '3,000원대')
    "짜리", "어치", "가량", "대로", "대", "치", "간",
]
_BOUNDARY_OK_ALT = "|".join(sorted(set(_BOUNDARY_SUFFIXES), key=len, reverse=True))
# lookahead 안에 넣는 본문 ($ 는 정규식 끝)
_BOUNDARY_BODY = r"(?:$|[^가-힣]|(?:" + _BOUNDARY_OK_ALT + r")+)"

_ARABIC_CORE = (r"\d[\d,]*(?:\.\d+)?"
                r"(?:\s*[~∼-]\s*\d[\d,]*(?:\.\d+)?)?")                 # 3,000~6,000
# 붙은 단위 — 한글 단위 덩어리는 끝에 경계 검사, 라틴·기호 단위는 그대로
_ARABIC_ATTACHED = (r"(?:(?:" + _UNIT_H_ALT + r")+(?=" + _BOUNDARY_BODY + r")"
                    r"|(?:" + _UNIT_A_ALT + r")+)")
_ARABIC_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(?:"
    r"(?:" + _ARABIC_CORE + r")" + _ARABIC_ATTACHED +
    r"|" + _ARABIC_CORE +
    r")"
    # 띄어 쓴 단위 — 단위 뒤 경계까지 통과해야 한다
    r"(?:\s(?:" + _TAIL_UNIT_ALT + r")(?:" + _TAIL_PARTICLE + r")?(?=" + _BOUNDARY_BODY + r"))?"
    r"(?![A-Za-z0-9_])"
)

# ── 한글 수 표현 ─────────────────────────────────────────────────────────────
_SINO_CHARS = "영일이삼사오육칠팔구십백천만억조"
_NAT_TENS = "스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔|열"
_NAT_ONES = "다섯|여섯|일곱|여덟|아홉|한|두|세|네"
# 열한 · 스물셋 · 마흔둘 — 열/스물 뒤에 붙는 꼴(하나·둘·셋·넷도 온다)
_NAT_ONES_AFTER = "다섯|여섯|일곱|여덟|아홉|한|두|세|네|하나|둘|셋|넷"
_NAT_ALONE = "하나|둘|셋|넷"

# 수관형사 뒤에 오면 '숫자'로 확실한 단위 — 여기 없으면 색칠하지 않는다(오탐 방지).
_COUNTERS = [
    "개월", "시간", "주일", "퍼센트", "달", "년", "월", "일", "분", "초", "시",
    "살", "명", "사람", "개", "가지", "마리", "대", "권", "장", "잔", "병", "곳",
    "군데", "벌", "켤레", "채", "알", "송이", "조각", "봉지", "통", "상자",
    "접시", "끼", "판", "문제", "번", "번째", "달째", "회", "차", "석", "인분",
    "등", "위", "층", "호", "점", "배", "세", "원", "만 원",
]
_COUNTER_ALT = "|".join(sorted((re.escape(c) for c in _COUNTERS), key=len, reverse=True))

# 조사 — 수사 뒤에 붙어도 숫자로 본다('마흔둘도', '하나가', '열이')
_PARTICLE = ("은|는|이|가|을|를|도|만|에|의|과|와|로|으로|부터|까지|씩|이나|나|"
             "정도|만큼|쯤|째|번째|이다|였다|입니다|이었다")

# 한자어 수사 덩어리 — '이억 사천만'처럼 만/억/조로 끝나면 띄어 쓴 다음 덩어리를 잇는다.
_SINO_GROUP = (r"[영일이삼사오육칠팔구십백천만억조]+"
               r"(?:(?<=[만억조])\s+[영일이삼사오육칠팔구십백천만억조]+)*")
_NATIVE_STEM = (r"(?:" + _NAT_TENS + r")(?:" + _NAT_ONES_AFTER + r")?|"
                + _NAT_ALONE + r"|" + _NAT_ONES)

# ① 수관형사/한자어 수사 + 단위  ('네 대' · '한 달' · '삼십 분' · '이억 사천만 원' · '마흔둘 살')
#    단위 뒤에 다른 한글이 오면 단위가 아니다('사장님'·'오세요'·'천장' 방지)
_KR_WITH_COUNTER = re.compile(
    r"(?<![가-힣])"
    r"(?P<stem>" + _NATIVE_STEM + r"|" + _SINO_GROUP + r")"
    r"(?P<gap>\s?)"
    r"(?P<ctr>" + _COUNTER_ALT + r")"
    r"(?=" + _BOUNDARY_BODY + r")"
)
# ② 단위 없이 홀로 쓰인 수사 — 고유어는 두 글자 이상(마흔·열한·스물), 한자어도 두 글자 이상
_KR_ALONE = re.compile(
    r"(?<![가-힣])"
    r"(?P<stem>(?:" + _NAT_TENS + r")(?:" + _NAT_ONES_AFTER + r")?|" + _NAT_ALONE +
    r"|[영일이삼사오육칠팔구십백천만억조]{2,})"
    r"(?=$|[^가-힣]|" + _PARTICLE + r")"
)
# ③ 수사가 아니라 굳은 관용어(기간·날짜)
_KR_SPECIAL = "일주일|이틀|사흘|나흘|닷새|엿새|이레|여드레|아흐레|열흘|초하루|보름|하루|"\
              "정월|시월|동짓달|섣달"
_KR_SPECIAL_RE = re.compile(r"(?<![가-힣])(?:" + _KR_SPECIAL + r")")
# ④ 한글 소수 — '이 점 육 퍼센트'
_KR_DECIMAL = re.compile(
    r"(?<![가-힣])[영일이삼사오육칠팔구십백천만억조]+\s*점\s*"
    r"(?:[영일이삼사오육칠팔구]\s*)+(?:퍼센트|%)?"
)


# 지시대명사·접속어와 겹치는 한 글자 한자어 수사 — 띄어 쓴 단위 앞에서는 색칠하지 않는다('이 사람')
_AMBIG_SINGLE = set("이그저일사오구영")

# ── 한 글자 수사 + 단위가 붙어 '숫자가 아닌 낱말'이 되는 것 (2026-12-18) ────────
#   붙여 쓴 경우(gap == "")에만 적용한다 — '세 대'처럼 띄면 숫자다.
_KR_ATTACHED_EXCEPT = {
    # 한자어 수사 + 단위
    "사장", "천장", "구장", "십장", "만장",          # 사장(社長)·천장·구장(球場)·십장·만장(萬丈)
    "사원", "사명", "오명", "일명", "사병", "일병",   # 사원(社員)·사명·오명·일명·사병·일병
    "사회", "오차", "오점", "만점",                    # 사회·오차·오점·만점
    "오일", "일시", "오시", "이분", "이번", "이달",   # 오일(油)·일시·오시(오시다)·이분·이번·이달
    "만일", "만세", "오세", "십대", "일대",            # 만일(萬一)·만세·십대·일대
    # 고유어 수사 + 단위
    "세일", "네일", "한일", "세대", "세차", "두통",   # 세일(sale)·네일·한일·세대·세차·두통
}

# 단위 없이 홀로 쓰인 두 글자 한자어 수사가 낱말이 되는 것
_KR_ALONE_EXCEPT = {
    "오이", "이사", "일이", "이오", "오일", "만일", "일시", "이만",
}


def _kr_spans(text: str) -> List[Tuple[int, int]]:
    """한글 수 표현 (start, end) 목록 — 오탐을 걸러낸다."""
    t = text or ""
    if not t:
        return []
    out: List[Tuple[int, int]] = []
    for rx in (_KR_DECIMAL, _KR_SPECIAL_RE):
        out.extend(m.span() for m in rx.finditer(t) if m.end() > m.start())
    for m in _KR_WITH_COUNTER.finditer(t):
        stem = (m.group("stem") or "").replace(" ", "")
        gap = m.group("gap") or ""
        ctr = (m.group("ctr") or "").replace(" ", "")
        if gap == "" and (stem + ctr) in _KR_ATTACHED_EXCEPT:
            # '사장'·'천장'·'이번'·'세일' — 숫자가 아닌 낱말
            continue
        if len(stem) == 1 and stem in _AMBIG_SINGLE and gap:
            # '이 사람'·'이 시간'은 숫자가 아니다 — 붙여 쓴 '일년'류만 인정
            continue
        out.append(m.span())
    for m in _KR_ALONE.finditer(t):
        if (m.group("stem") or "") in _KR_ALONE_EXCEPT:
            continue
        out.append(m.span())
    out.sort()
    merged: List[Tuple[int, int]] = []
    for s, e in out:
        if merged and s <= merged[-1][1]:          # 겹치거나 붙어 있으면 합친다
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def number_spans(text: str) -> List[Tuple[int, int]]:
    """색칠해야 하는 숫자 토큰의 (start, end) 목록 — 아라비아 + 한글 수 표현."""
    t = text or ""
    if not t:
        return []
    spans: List[Tuple[int, int]] = []
    for m in _ARABIC_RE.finditer(t):
        s, e = m.span()
        while e > s and t[e - 1] == ",":           # '620,' 끝 쉼표는 숫자가 아니다
            e -= 1
        if e > s:
            spans.append((s, e))
    spans.extend(_kr_spans(t))
    spans.sort()
    merged: List[Tuple[int, int]] = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def korean_number_spans(text: str) -> List[Tuple[int, int]]:
    """한글 수 표현만 — 엔진이 어떤 한글 숫자를 노랗게 칠했는지 검사할 때 쓴다."""
    return _kr_spans(text)


def segments(text: str) -> List[Tuple[str, bool]]:
    """자막 한 줄 → (조각, 숫자인가) 목록. 숫자·금액·수치 단위가 True."""
    t = text or ""
    if not t:
        return []
    out: List[Tuple[str, bool]] = []
    pos = 0
    for s, e in number_spans(t):
        if s > pos:
            out.append((t[pos:s], False))
        out.append((t[s:e], True))
        pos = e
    if pos < len(t):
        out.append((t[pos:], False))
    return [(p, n) for p, n in out if p]


def highlighted(text: str) -> List[Tuple[str, bool]]:
    """별칭 — segments() 와 같은 것."""
    return segments(text)


if __name__ == "__main__":   # 간단 확인용: python3 guide_numhl.py "네 대가 한 달 만에 3,420원"
    import sys
    sample = " ".join(sys.argv[1:]) or "네 대가 3,420원, 마흔둘 살에 이억 사천만 원을 잃고 한 달 만에 삼십 분을 울었다."
    for piece, is_num in segments(sample):
        print(("🟡 " if is_num else "   ") + piece)
