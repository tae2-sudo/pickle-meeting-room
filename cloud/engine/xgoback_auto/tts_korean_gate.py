#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tts_korean_gate.py — 『엑스의 고백』 TTS 한국어 숫자·맞춤법 자동 검수 게이트 (로컬 · 0토큰)

EP17 「나락파티룸」 사용자 지적에서 출발(2026-12-25):
  · "개월도 왜 자꾸 이상하게 읽어?"  →  고유어 수사 + 한자어 단위어(`열한 개월`, `다섯 달`) 혼용
  · Whisper 검수가 계속 걸리는 진짜 원인 →  TTS 역전사가 아라비아 숫자(`11개월`, `520만 원`)로
    돌아오는데 대본은 한글 수사(`십일 개월`, `오백이십만 원`)라 문자 일치율이 거짓으로 낮았다.

두 단계 게이트:
  [PRE-TTS] `pre_tts_lint()` — 합성 전 대본(tts_text) 린트
     1. native_plus_sino_unit : 고유어 수사 + 한자어 단위어(개월·년·일·분·초·원·층·호·회·번지)
        → FAIL + 추천 표기(열한 개월 → 십일 개월, 한 → 일, 두 → 이 …)
     2. sub_tts_month_mismatch : sub_text 는 `개월` 인데 tts_text 가 `달`(달째) 로 바뀐 불일치
        → FAIL (예외 허용: --allow-dal S26,S34 또는 cut['allow_dal']=True)
  [POST-TTS] `post_check()` — Whisper(whisper-large-v3) 역전사 비교
     1. 양쪽 텍스트를 같은 정규형으로 통일(아라비아 숫자 ↔ 한글 수사 → 숫자, 공백·구두점 제거)
     2. 문자 일치율 precision/recall (difflib) ≥ 0.92
     3. 핵심 숫자+단위(개월·만원·셔터 등) 및 핵심 어절(조사 떼고 2자 이상) 누락/왜곡 0건
     → 셋 중 하나라도 어기면 진짜 발음 뭉개짐으로 FAIL
        (예: 별한개월, 조달제, 저타를, 안 받습니다, 혁신은←벽지는)

사용법
  python3 scripts/xgoback_auto/tts_korean_gate.py lint  <script.json> [--ids S07,S10] [--allow-dal S26] [--json-out PATH]
  python3 scripts/xgoback_auto/tts_korean_gate.py check <script.json> <whisper.json> [--ids ...] [--json-out PATH]
  python3 scripts/xgoback_auto/tts_korean_gate.py check-one --ref "..." --hyp "..."
  python3 scripts/xgoback_auto/tts_korean_gate.py normalize "..."        # 정규형 미리보기
  python3 scripts/xgoback_auto/tts_korean_gate.py selftest               # 내장 유닛 테스트

whisper.json 형식: {"S07": {"hyp": "...", "ref": "..."}, ...}  (ref 없으면 script.json 의 tts_text 사용)
종료코드: 0 = 전부 PASS, 1 = 하나 이상 FAIL, 2 = 사용 오류
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

VERSION = "1.0.1-track2"

# v1.0.1 (2026-12-30 · 트랙2 C1) — 공용 단위/문자 별칭(korean_unit_aliases) 공유
#   '%'→퍼센트 · cctv→씨씨티비 · 도어록→도어락 · 'm'→미터 (태블릿·공용 미반영분 보강)
try:
    from korean_unit_aliases import apply_unit_aliases as _apply_unit_aliases, UNIT_TEXT_ALIASES
    ALIASES = dict(UNIT_TEXT_ALIASES)
except Exception:  # noqa: BLE001 — 별칭 모듈 없이 단독 실행해도 동작
    ALIASES = {"%": "퍼센트", "cctv": "씨씨티비", "도어록": "도어락", "m": "미터"}

    def _apply_unit_aliases(text: str) -> str:
        t = str(text or "")
        t = t.replace("%", "퍼센트").replace("cctv", "씨씨티비").replace("도어록", "도어락")
        return re.sub(r"(?<=\d)\s*m(?![a-z])", "미터", t)

# ──────────────────────────── 한국어 수사 표 ────────────────────────────
SINO_D = {"영": 0, "일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}
SINO_S = {"십": 10, "백": 100, "천": 1000}
SINO_B = {"만": 10 ** 4, "억": 10 ** 8, "조": 10 ** 12}
NATIVE_TENS_M = {"스물": 20, "스무": 20, "서른": 30, "마흔": 40, "예순": 60, "일흔": 70, "여든": 80, "아흔": 90, "열": 10}
NATIVE_ONES_M = {"다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "한": 1, "두": 2, "세": 3, "석": 3, "네": 4, "넉": 4}
NATIVE_TENS = sorted(NATIVE_TENS_M, key=len, reverse=True)
NATIVE_ONES = sorted(NATIVE_ONES_M, key=len, reverse=True)

# 숫자 뒤에 와도 '수 표현'으로 인정하는 단위/접미 (이 밖의 글자가 붙으면 일반 단어로 본다)
NUM_UNITS = [
    "개월", "번째", "시간", "퍼센트", "만원", "년", "월", "일", "층", "호", "분", "초", "시", "번",
    "개", "팀", "곳", "건", "명", "대", "미터", "잔", "회", "번지", "달", "째", "세", "살", "병",
    "캔", "인분", "평", "가지", "군데", "정도", "원", "프로", "표",
    "급", "가닥",                                   # v1.0.1 (C1) — '구급'→9급 · '한 가닥'→1가닥
]
NUM_UNIT_RE = re.compile(r"\d+(?:" + "|".join(sorted(NUM_UNITS, key=len, reverse=True)) + ")")

# 조사(어절 끝) — 핵심 어절 비교 전에 떼어 낸다
PARTICLES = sorted(
    ["에서는", "에서도", "으로는", "으로", "에서", "에게", "한테", "까지", "부터", "처럼", "보다",
     "이나", "만큼", "밖에", "하고", "이랑", "랑은", "까지는", "부터는", "보다는", "에만", "은", "는",
     "이", "가", "을", "를", "에", "의", "도", "로", "만", "과", "와", "나", "야", "아", "께"],
    key=len, reverse=True,
)

# PRE-TTS: 고유어 수사 + 한자어 단위어
NATIVE_NUM_WORDS = sorted(
    list(NATIVE_TENS_M) + list(NATIVE_ONES_M) + [
        "열한", "열두", "열세", "열네", "열다섯", "열여섯", "열일곱", "열여덟", "열아홉",
        "스물한", "스물두", "스물세", "스물네", "스물다섯", "서른한", "마흔한", "쉰한",
    ],
    key=len, reverse=True,
)
SINO_UNIT_WORDS = ["개월", "년", "일", "분", "초", "원", "층", "호", "회", "번지"]
_NATIVE_UNIT_RE = re.compile(
    r"(?P<num>" + "|".join(NATIVE_NUM_WORDS) + r")\s*(?P<unit>" + "|".join(SINO_UNIT_WORDS) + r")"
)

PRECISION_MIN = 0.92
RECALL_MIN = 0.92
FUZZY_WORD_MIN = 0.80   # 어절 길이 4자에서 1글자 차이(봤습니다↔받습니다 0.75)까지도 탈락시킨다

PUNCT_RE = re.compile(r"[.,!?\"'“”‘’·…~—–\-()\[\]{}:;]")
# ALIASES — v1.0.1 (C1)는 공용 korean_unit_aliases.UNIT_TEXT_ALIASES 를 그대로 쓴다(위 정의).


# ──────────────────────────── 수사 파싱 → 숫자 정규형 ────────────────────────────
def _match_native(s: str, i: int) -> Optional[Tuple[int, int]]:
    """고유어 수사(한·두·세…열한·스물다섯…)를 s[i:]에서 읽는다 → (값, 끝위치)."""
    for t in NATIVE_TENS:
        if s.startswith(t, i):
            j = i + len(t)
            v = NATIVE_TENS_M[t]
            for o in NATIVE_ONES:
                if s.startswith(o, j):
                    return v + NATIVE_ONES_M[o], j + len(o)
            return v, j
    for o in NATIVE_ONES:
        if s.startswith(o, i):
            return NATIVE_ONES_M[o], i + len(o)
    return None


def _parse_sino(s: str, i: int) -> Optional[Tuple[int, int, bool]]:
    """한자어/아랍 숫자 혼합 수식을 s[i:]에서 읽는다 → (값, 끝위치, day_unit).
    day_unit=True 이면 끝위치의 '일'은 수사가 아니라 날짜 단위(25일)라서 수식에서 뺐다는 뜻."""
    n = len(s)
    j = i
    total = section = 0
    num: Optional[int] = None
    last_small = False
    saw = False
    day_unit = False
    while j < n:
        c = s[j]
        if c.isdigit():
            k = j
            while k < n and s[k].isdigit():
                k += 1
            num = int(s[j:k])
            j = k
            saw = True
            last_small = False
            continue
        if c in SINO_D:
            if c == "일" and num is not None and not last_small:
                # '이십오' + '일'(날짜 단위) → 25일. '십'+'일'은 last_small=True 라서 11로 합쳐진다.
                day_unit = True
                break
            d = SINO_D[c]
            num = d if num is None else num * 10 + d
            j += 1
            saw = True
            last_small = False
            continue
        if c in SINO_S:
            u = SINO_S[c]
            if num is None:
                num = 1
            section += num * u
            num = None
            j += 1
            saw = True
            last_small = True
            continue
        if c in SINO_B:
            if num is None and section == 0:
                break
            section += num or 0
            total += section * SINO_B[c]
            section = 0
            num = None
            j += 1
            saw = True
            last_small = False
            continue
        break
    if not saw:
        return None
    return total + section + (num or 0), j, day_unit


def _accept_rest(rest: str) -> bool:
    return rest == "" or any(rest.startswith(u) for u in NUM_UNITS)


def norm_token(tok: str) -> str:
    """어절 하나를 숫자 정규형으로. 수 표현으로 볼 수 없으면 원문 그대로."""
    if not tok:
        return tok
    c = tok[0]
    if not c.isdigit():
        nr = _match_native(tok, 0)
        if nr is not None:
            rest = tok[nr[1]:]
            return str(nr[0]) + rest if _accept_rest(rest) else tok
    if c.isdigit() or c in SINO_D or c in SINO_S or c in SINO_B:
        r = _parse_sino(tok, 0)
        if r is not None:
            v, e, day = r
            rest = tok[e:]
            if day and rest.startswith("일"):
                return str(v) + "일" + rest[1:]
            if _accept_rest(rest):
                return str(v) + rest
    return tok


def clean_text(text: str) -> str:
    t = str(text or "").lower()
    t = _apply_unit_aliases(t)                 # v1.0.1 (C1) — 공용 별칭 표 사용('300m'→'300미터')
    t = re.sub(r"(?<=\d),(?=\d)", "", t)     # 1,500 → 1500
    t = PUNCT_RE.sub("", t)
    t = t.replace("유월", "6월").replace("시월", "10월")   # 6월·10월 관용 표기
    return t


def normalize_ko(text: str) -> str:
    """아라비아 숫자·한글 수사·공백·구두점을 한 정규형으로 통일 (비교 전용)."""
    return "".join(norm_token(x) for x in clean_text(text).split())


def char_metrics(ref: str, hyp: str) -> Dict[str, Any]:
    a, b = normalize_ko(ref), normalize_ko(hyp)
    sm = difflib.SequenceMatcher(None, a, b)
    matched = sum(bl.size for bl in sm.get_matching_blocks())
    precision = matched / max(1, len(b))
    recall = matched / max(1, len(a))
    return {"precision": round(precision, 4), "recall": round(recall, 4), "matched": matched,
            "len_ref": len(a), "len_hyp": len(b), "norm_ref": a, "norm_hyp": b}


def _strip_particle(tok: str) -> str:
    for p in PARTICLES:
        if len(tok) > len(p) and tok.endswith(p):
            return tok[: -len(p)]
    return tok


def key_word_checks(ref: str, hyp: str) -> Dict[str, List[str]]:
    """핵심 숫자+단위, 핵심 어절(조사 뗀 2자 이상)이 정규형 hyp 에 남아 있는지."""
    a, b = normalize_ko(ref), normalize_ko(hyp)
    num_missing = [u for u in NUM_UNIT_RE.findall(a) if u not in b]
    words: List[str] = []
    seen = set()
    for raw in clean_text(ref).split():
        t = norm_token(raw)
        if not t:
            continue
        s = _strip_particle(t)
        if len(s) < 2 or s in seen:
            continue
        seen.add(s)
        if s in b:
            continue
        lcs = difflib.SequenceMatcher(None, s, b).find_longest_match(0, len(s), 0, len(b)).size
        ratio = 2.0 * lcs / (2 * len(s))
        if ratio < FUZZY_WORD_MIN:
            words.append(s)
    return {"number_units_missing": num_missing, "key_words_missing": words}


def post_check(ref: str, hyp: str) -> Dict[str, Any]:
    """Whisper 역전사 비교 — 정규화 후 precision/recall + 핵심 숫자·어절."""
    m = char_metrics(ref, hyp)
    k = key_word_checks(ref, hyp)
    reasons: List[str] = []
    if m["precision"] < PRECISION_MIN:
        reasons.append(f"precision {m['precision']:.3f} < {PRECISION_MIN}")
    if m["recall"] < RECALL_MIN:
        reasons.append(f"recall {m['recall']:.3f} < {RECALL_MIN}")
    if k["number_units_missing"]:
        reasons.append("핵심 숫자+단위 누락·왜곡: " + ", ".join(k["number_units_missing"]))
    if k["key_words_missing"]:
        reasons.append("핵심 어절 누락·왜곡: " + ", ".join(k["key_words_missing"]))
    return {"ok": not reasons, "verdict": "PASS" if not reasons else "FAIL", **m, **k, "reasons": reasons}


# ──────────────────────────── PRE-TTS 린터 ────────────────────────────
def int_to_sino(n: int) -> str:
    """0~9999 정도를 한자어 수사 표기로 (십일·이십일·오백이십·영)."""
    if n == 0:
        return "영"
    digits = "영일이삼사오육칠팔구"
    out = []
    units = [(1000, "천"), (100, "백"), (10, "십"), (1, "")]
    for val, unit in units:
        d = n // val
        n %= val
        if d:
            out.append(("" if (d == 1 and unit in ("천", "백", "십")) else digits[d]) + unit)
    return "".join(out)


def native_to_sino(word: str) -> Optional[str]:
    r = _match_native(word, 0)
    if r is None or r[1] != len(word):
        return None
    return int_to_sino(r[0])


def pre_tts_lint(cut: Dict[str, Any], allow_dal: bool = False) -> List[Dict[str, str]]:
    """대본 한 컷의 PRE-TTS 린트 → 이슈 리스트(빈 리스트면 PASS)."""
    issues: List[Dict[str, str]] = []
    tts = str(cut.get("tts_text") or "")
    sub = str(cut.get("sub_text") or "")
    for mm in _NATIVE_UNIT_RE.finditer(tts):
        native, unit = mm.group("num"), mm.group("unit")
        sino = native_to_sino(native) or ""
        issues.append({
            "code": "native_plus_sino_unit", "level": "FAIL",
            "found": mm.group(0), "suggest": f"{sino} {unit}",
            "message": f"고유어 수사 '{native}' + 한자어 단위 '{unit}' → 추천 표기 '{sino} {unit}'",
        })
    if "개월" in sub and "달" in tts and "개월" not in tts and not allow_dal:
        issues.append({
            "code": "sub_tts_month_mismatch", "level": "FAIL", "found": "달",
            "suggest": "개월",
            "message": "sub_text 는 '개월' 인데 tts_text 가 '달' 로 바뀜 → '개월' 로 통일",
        })
    return issues


# ──────────────────────────── 부트 스크립트 ────────────────────────────
def _load_script(path: Path) -> List[Dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    cuts = doc.get("cuts") if isinstance(doc, dict) else doc
    if not isinstance(cuts, list):
        raise SystemExit(f"script 형식 오류: {path}")
    return cuts


def _filter(cuts: List[Dict[str, Any]], ids: Optional[str]) -> List[Dict[str, Any]]:
    if not ids:
        return cuts
    want = {x.strip() for x in ids.split(",") if x.strip()}
    return [c for c in cuts if c.get("id") in want]


def cmd_lint(args: argparse.Namespace) -> int:
    cuts = _filter(_load_script(Path(args.script)), args.ids)
    allow = {x.strip() for x in (args.allow_dal or "").split(",") if x.strip()}
    rows = []
    n_fail = 0
    for c in cuts:
        sid = c.get("id", "?")
        allow_this = (sid in allow) or ("ALL" in allow) or bool(c.get("allow_dal"))
        issues = pre_tts_lint(c, allow_dal=allow_this)
        ok = not any(i["level"] == "FAIL" for i in issues)
        if not ok:
            n_fail += 1
        rows.append({"id": sid, "speaker": c.get("speaker"), "sub_text": c.get("sub_text"),
                     "tts_text": c.get("tts_text"), "verdict": "PASS" if ok else "FAIL", "issues": issues})
        if not args.quiet:
            if ok:
                print(f"[PASS] {sid} {c.get('speaker', '')}  {c.get('tts_text', '')}")
            else:
                print(f"[FAIL] {sid} {c.get('speaker', '')}  {c.get('tts_text', '')}")
                for i in issues:
                    print(f"        · {i['code']}: {i['message']}")
    rep = {"gate": "tts_korean_gate.pre_tts_lint", "version": VERSION, "total": len(rows),
           "passed": len(rows) - n_fail, "failed": n_fail, "results": rows}
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"PRE-TTS LINT: {rep['passed']}/{rep['total']} PASS · FAIL {n_fail}")
    return 0 if n_fail == 0 else 1


def cmd_check(args: argparse.Namespace) -> int:
    cuts = _filter(_load_script(Path(args.script)), args.ids)
    wpath = Path(args.whisper)
    wj = json.loads(wpath.read_text(encoding="utf-8")) if wpath.exists() else {}
    rows = []
    n_fail = 0
    for c in cuts:
        sid = c.get("id", "?")
        ref = str(c.get("tts_text") or "")
        ent = wj.get(sid) or {}
        hyp = ent.get("hyp", ent.get("text")) if isinstance(ent, dict) else None
        if not hyp:
            res = {"ok": False, "verdict": "FAIL", "reasons": ["Whisper 역전사 없음"]}
            rows.append({"id": sid, "ref": ref, "hyp": None, "verdict": "FAIL", **res})
            n_fail += 1
            if not args.quiet:
                print(f"[FAIL] {sid}  Whisper 역전사 없음")
            continue
        res = post_check(ref, hyp)
        if not res["ok"]:
            n_fail += 1
        rows.append({"id": sid, "ref": ref, "hyp": hyp, "verdict": res["verdict"], **res})
        if not args.quiet:
            if res["ok"]:
                print(f"[PASS] {sid}  p={res['precision']:.3f} r={res['recall']:.3f}  {hyp}")
            else:
                print(f"[FAIL] {sid}  p={res['precision']:.3f} r={res['recall']:.3f}  {hyp}")
                for r in res["reasons"]:
                    print(f"        · {r}")
    rep = {"gate": "tts_korean_gate.post_check", "version": VERSION, "precision_min": PRECISION_MIN,
           "recall_min": RECALL_MIN, "total": len(rows), "passed": len(rows) - n_fail, "failed": n_fail,
           "results": rows}
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"POST-TTS CHECK: {rep['passed']}/{rep['total']} PASS · FAIL {n_fail}")
    return 0 if n_fail == 0 else 1


def cmd_check_one(args: argparse.Namespace) -> int:
    res = post_check(args.ref, args.hyp)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if res["ok"] else 1


def cmd_normalize(args: argparse.Namespace) -> int:
    for t in args.texts:
        print(f"{t}\n  → {normalize_ko(t)}")
    return 0


# ──────────────────────────── 유닛 테스트 ────────────────────────────
SELFTEST_POST_FAIL = [
    # EP17 2026-12-25 실제 오인식 4건 (전부 FAIL 이어야 한다)
    ("S37-조달제", "두 달째 매출은 육백사십만 원. 잘 풀리는 줄 알았습니다.",
     "조달제 매출은 640만 원, 잘 풀리는 줄 알았습니다."),
    ("S38-별한개월", "열한 개월 동안 매출이 오백만 원을 넘긴 달은 두 달뿐이었습니다.",
     "별한개월 동안 매출이 500만 원을 넘긴 달은 두 달뿐이었습니다."),
    ("S76-저타를", "팔월. 열한 개월 만에 셔터를 내렸습니다. 매물은 아무도 안 봤습니다.",
     "8월 11개월 만에 저타를 내렸습니다. 매물은 아무도 안 받습니다."),
    ("S55-혁신은", "벽지는 찢겨 있었고 방음 패널은 뜯겨 있었습니다.",
     "혁신은 찢겨있었고 방음 패널은 뜯겨있었습니다."),
    # 숫자만 맞고 핵심 어절이 뭉개진 경우들
    ("S76-안받습니다", "팔월. 십일 개월 만에 셔터를 내렸습니다. 매물은 아무도 안 봤습니다.",
     "8월 11개월 만에 셔터를 내렸습니다. 매물은 아무도 안 받습니다."),
    ("S38-새문구-별한", "십일 개월 동안 매출이 오백만 원을 넘긴 달은 두 달뿐이었습니다.",
     "별한개월 동안 매출이 500만 원을 넘긴 달은 두 달뿐이었습니다."),
    ("S40-20월", "십이월 이십오일 예약은 두 팀뿐이었습니다.",
     "12월 20월 예약은 두 팀뿐이었습니다."),
    ("S21-방매만", "인테리어와 방음 공사 사천오백만 원. 방음에만 천이백만 원.",
     "인테리어와 방공사 4,500만 원. 방매만 1,200만 원."),
    ("S69-운전", "토요일 예약이 끝나면 새벽 한 시까지 혼자 치웠습니다.",
     "토요일 예약이 끝나면 새벽 1시까지 운전 치웠습니다."),
    ("S62-그팀", "두 팀에게 받은 예약금은 오만 원씩. 다 해서 십만 원이었습니다.",
     "그 팀에게 받은 예약금은 5만원씩 다해서 10만원이었습니다."),
    ("S80-철고", "철거와 원상복구 구백만 원. 삼백만 원을 보태고 육백만 원이 남았습니다.",
     "철고와 원상복구 900만원, 300만원을 보태고 600만원이 남았습니다."),
    ("S42-남은누락", "남은 십이월에 기대를 걸었습니다.", "12월에 기대를 걸었습니다"),
]
SELFTEST_POST_PASS = [
    ("S07-새문구", "십일 개월 전으로 돌아가 처음부터 말씀드리겠습니다.",
     "11개월 전으로 돌아가 처음부터 말씀드리겠습니다."),
    ("S10-새문구", "재취업은 오 개월째 되지 않았습니다.", "재취업은 5개월째 되지 않았습니다."),
    ("S31-새문구", "일 개월째 매출은 오백이십만 원이었습니다.", "1개월째 매출은 520만원이었습니다."),
    ("S37-새문구", "이 개월째 매출은 육백사십만 원. 잘 풀리는 줄 알았습니다.",
     "2개월째 매출은 640만 원, 잘 풀리는 줄 알았습니다."),
    ("S38-새문구", "십일 개월 동안 매출이 오백만 원을 넘긴 달은 두 달뿐이었습니다.",
     "11개월 동안 매출이 500만 원을 넘긴 달은 두 달뿐이었습니다."),
    ("S75-새문구", "십일 개월째 통장 잔고는 영 원이었습니다.", "11개월째 통장 잔고는 0원이었습니다."),
    ("S76-새문구", "팔월. 십일 개월 만에 셔터를 내렸습니다. 매물은 아무도 안 봤습니다.",
     "8월 11개월 만에 셔터를 내렸습니다. 매물은 아무도 안 봤습니다."),
    ("S01", "작년 십이월 이십오일 풀부킹이라던 나락파티룸에 온 손님은 두 팀뿐이었습니다.",
     "작년 12월 25일 풀부킹이라던 나락파티룸에 온 손님은 두 팀뿐이었습니다."),
    ("S27-시월", "시월 삼 층 상가에 나락파티룸이 문을 열었습니다.",
     "10월 3층 상가에 나락 파티룸이 문을 열었습니다."),
    ("S67-유월", "오월 사백이십만 원. 유월 삼백팔십만 원. 칠월 삼백육십만 원. 팔월 이백칠십만 원이었습니다.",
     "5월 420만원, 6월 380만원, 7월 360만원, 8월 270만원이었습니다."),
    ("S71", "반경 오백 미터 안에 파티룸이 열네 곳이나 있었습니다.",
     "반경 500미터 안에 파티룸이 14곳이나 있었습니다."),
    ("S36", "플랫폼 수수료 십이 퍼센트를 떼면 매출 사백육십만 원은 넘어야 본전입니다.",
     "플랫폼 수수료 12%를 떼면 매출 460만원은 넘어야 본전입니다."),
    ("S23-도어록표기", "키오스크와 도어락 초도 물품 천만 원. 다 해서 일억 천만 원.",
     "키오스크와 도어록, 초도물품 천만원, 다해서 1억 천만원."),
    ("S30-CCTV", "천장엔 씨씨티비 여덟 대. 손님은 앱 결제 후 도어락으로 들어왔습니다.",
     "천장엔 CCTV 여덟 대, 손님은 앱 결제 후 도어락으로 들어왔습니다."),
    ("S49", "밤 열한 시 위층에서 층간소음 신고가 들어왔습니다.",
     "밤 11시에 위층에서 층간소음 신고가 들어왔습니다."),
]
SELFTEST_PRE_FAIL = [
    ({"id": "T01", "sub_text": "11개월 전으로 돌아가", "tts_text": "열한 개월 전으로 돌아가 처음부터 말씀드리겠습니다."}, "십일 개월"),
    ({"id": "T02", "sub_text": "1개월째 매출은", "tts_text": "한 개월째 매출은 오백이십만 원이었습니다."}, "일 개월"),
    ({"id": "T03", "sub_text": "2개월째 매출은", "tts_text": "두 개월째 매출은 육백사십만 원."}, "이 개월"),
    ({"id": "T04", "sub_text": "5개월째", "tts_text": "다섯 개월째 되지 않았습니다."}, "오 개월"),
    ({"id": "T05", "sub_text": "8개월", "tts_text": "여덟 개월 만에 셔터를 내렸습니다."}, "팔 개월"),
    ({"id": "T06", "sub_text": "20개월", "tts_text": "스무 개월 동안."}, "이십 개월"),
    ({"id": "T07", "sub_text": "5개월째 되지 않았습니다.", "tts_text": "재취업은 다섯 달째 되지 않았습니다."}, None),
    ({"id": "T08", "sub_text": "재취업은 5개월째 되지 않았습니다.", "tts_text": "재취업은 다섯 달째 되지 않았습니다."}, None),
]
SELFTEST_PRE_PASS = [
    {"id": "T11", "sub_text": "11개월 전으로 돌아가", "tts_text": "십일 개월 전으로 돌아가 처음부터 말씀드리겠습니다."},
    {"id": "T12", "sub_text": "1개월째 매출은 520만 원이었습니다.", "tts_text": "일 개월째 매출은 오백이십만 원이었습니다."},
    {"id": "T13", "sub_text": "2개월째 매출은 640만 원.", "tts_text": "이 개월째 매출은 육백사십만 원."},
    {"id": "T14", "sub_text": "평일 낮 예약은 달마다 2건도 안 됐습니다.", "tts_text": "평일 낮 예약은 달마다 두 건도 안 됐습니다."},
    {"id": "T15", "sub_text": "주말엔 방 5개가 하루에 3번씩 돌아가요.", "tts_text": "주말엔 방 다섯 개가 하루에 세 번씩 돌아가요."},
]


def selftest() -> int:
    n_fail = 0
    n = 0
    for name, ref, hyp in SELFTEST_POST_FAIL:
        n += 1
        r = post_check(ref, hyp)
        ok = (not r["ok"])
        n_fail += 0 if ok else 1
        print(f"[{'OK ' if ok else 'BAD'}] post FAIL 기대 {name}: verdict={r['verdict']} p={r['precision']:.3f} r={r['recall']:.3f} "
              f"reasons={r['reasons']}")
    for name, ref, hyp in SELFTEST_POST_PASS:
        n += 1
        r = post_check(ref, hyp)
        ok = r["ok"]
        n_fail += 0 if ok else 1
        print(f"[{'OK ' if ok else 'BAD'}] post PASS 기대 {name}: verdict={r['verdict']} p={r['precision']:.3f} r={r['recall']:.3f} "
              + ("" if ok else f"reasons={r['reasons']}"))
    for cut, suggest in SELFTEST_PRE_FAIL:
        n += 1
        iss = pre_tts_lint(cut)
        ok = bool(iss)
        if ok and suggest:
            ok = any(suggest in (i.get("suggest") or "") for i in iss)
        n_fail += 0 if ok else 1
        print(f"[{'OK ' if ok else 'BAD'}] pre FAIL 기대 {cut['id']}: {[i['message'] for i in iss]}")
    n += 1
    ok = pre_tts_lint(SELFTEST_PRE_FAIL[6][0], allow_dal=True) == []
    n_fail += 0 if ok else 1
    print(f"[{'OK ' if ok else 'BAD'}] pre allow_dal 예외: {'통과' if ok else '예외 미동작'}")
    for cut in SELFTEST_PRE_PASS:
        n += 1
        iss = pre_tts_lint(cut)
        ok = not iss
        n_fail += 0 if ok else 1
        print(f"[{'OK ' if ok else 'BAD'}] pre PASS 기대 {cut['id']}: {[i['message'] for i in iss]}")
    print(f"SELFTEST: {n - n_fail}/{n} OK")
    return 0 if n_fail == 0 else 1


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="『엑스의 고백』 TTS 한국어 숫자·맞춤법 자동 검수 게이트")
    ap.add_argument("--version", action="version", version=f"tts_korean_gate {VERSION}")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("lint", help="PRE-TTS 대본 린트")
    p.add_argument("script")
    p.add_argument("--ids", default=None)
    p.add_argument("--allow-dal", default=None, help="'개월'→'달' 예외 컷 ID (콤마) 또는 ALL")
    p.add_argument("--json-out", default=None)
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_lint)

    p = sub.add_parser("check", help="POST-TTS Whisper 비교")
    p.add_argument("script")
    p.add_argument("whisper")
    p.add_argument("--ids", default=None)
    p.add_argument("--json-out", default=None)
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("check-one", help="ref/hyp 한 쌍 비교")
    p.add_argument("--ref", required=True)
    p.add_argument("--hyp", required=True)
    p.set_defaults(func=cmd_check_one)

    p = sub.add_parser("normalize", help="정규형 미리보기")
    p.add_argument("texts", nargs="+")
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser("selftest", help="내장 유닛 테스트")
    p.set_defaults(func=lambda a: selftest())

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
