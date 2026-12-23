#!/usr/bin/env python3
"""tts_ko_numerals 단위 검사 — TTS 전용 아라비아 숫자 → 한글 독음 (2026-12-23).

실행: python3 tests/tts_ko_numerals_check.py   (외부 의존 없음 · 순수 파이썬)
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "render"
sys.path.insert(0, str(ROOT))

from tts_ko_numerals import numerals_to_tts, numerals_to_tts_stats  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


def main() -> int:
    cases = {
        "22년": "이십이 년",
        "2026년": "이천이십육 년",
        "6월": "유월",
        "10월": "시월",
        "18만 원": "십팔만 원",
        "4억 8천만 원": "사억 팔천만 원",
        "15%": "십오 퍼센트",
        "180도": "백팔십 도",
        "1개": "한 개",
        "2명": "두 명",
        "3번": "세 번",
        "4살": "네 살",
        "20살": "스무 살",
        "1시": "한 시",
        "2달": "두 달",
        "3시간": "세 시간",
        "3.5%": "삼 점 오 퍼센트",
        "1,500원": "천오백 원",
        "100개": "백 개",
        "32살": "서른두 살",
    }
    for src, want in cases.items():
        got = numerals_to_tts(src)
        check(f"{src!r} → {got!r}", got == want, "" if got == want else f"기대 {want!r}")

    # 이미 한글로 적힌 오버라이드는 이중 변환하지 않고 남은 아라비아 숫자만 바꾼다
    got = numerals_to_tts("이십이 년 만에 15%가 올랐다.")
    check("한글 독음 이중 변환 없음", got == "이십이 년 만에 십오 퍼센트가 올랐다.", got)

    # 보호 대상 — 날짜 하이픈·전화·버전·영문 붙은 숫자
    for keep in ("2026-12-05", "010-1234-5678", "1.2.0", "K5", "1080p", "5G"):
        got, n = numerals_to_tts_stats(keep)
        check(f"보호 {keep!r} 그대로", got == keep and n == 0, f"{got!r} n={n}")

    # 변환 건수
    _, n = numerals_to_tts_stats("22년 만에 18만 원")
    check("변환 건수 2건", n == 2, str(n))

    print()
    if FAILED:
        print(f"FAILED {len(FAILED)}건: {FAILED}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
