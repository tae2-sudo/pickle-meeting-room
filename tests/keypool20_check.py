#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2026-12-27 Gemini TTS 키 풀 10 → 20 확장(render_longform v1.13.1) 단위 검사.

    python3 tests/keypool20_check.py

  · render_longform._acting_tts_keys(): GEMINI_TTS_KEY · _2.._20 → 20키 순서 유지
  · GEMINI_TTS_KEYS(쉼표) 우선 + 중복 키 제거 (vars 와 겹쳐도 1회만)
  · render_shorts.gemini_tts_keys() · longform_qc.find_gemini_keys() · xgoback_hero_gen.gemini_keys()
  · (있으면) shorts_qc.find_gemini_keys()
  · 키가 없을 때 오류 문구가 1~20 · 소스 결선(range(1, 21) · /health tts_keys 20)
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = None
for _cand in (HERE.parent / "render", HERE.parent, HERE):
    if (_cand / "render_longform.py").exists():
        ROOT = _cand
        break
if ROOT is None:
    raise SystemExit("render_longform.py 를 찾지 못했습니다")
sys.path.insert(0, str(ROOT))
for _sub in (HERE.parent / "work-qc", HERE.parent, HERE):
    if (_sub / "longform_qc.py").exists() and str(_sub) not in sys.path:
        sys.path.insert(0, str(_sub))

import longform_qc as LQ  # noqa: E402
import render_longform as RL  # noqa: E402
import render_shorts as RS  # noqa: E402
import xgoback_hero_gen as HG  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


def _save_env() -> dict:
    return {k: v for k, v in os.environ.items() if k.startswith("GEMINI_TTS_KEY")}


def _restore_env(saved: dict) -> None:
    for k in [k for k in os.environ if k.startswith("GEMINI_TTS_KEY")]:
        os.environ.pop(k, None)
    os.environ.update(saved)


def _set_20() -> list[str]:
    for k in [k for k in os.environ if k.startswith("GEMINI_TTS_KEY")]:
        os.environ.pop(k, None)
    want = [f"test-key-{i:02d}" for i in range(1, 21)]
    os.environ["GEMINI_TTS_KEY"] = want[0]
    for i in range(2, 21):
        os.environ[f"GEMINI_TTS_KEY_{i}"] = want[i - 1]
    return want


saved = _save_env()
try:
    print("── 1. render_longform._acting_tts_keys() — 20키")
    want = _set_20()
    got = RL._acting_tts_keys()
    check("20개 환경변수 → 20키 (순서 유지)", got == want, f"{len(got)}개 {got[:2]}…")
    check("GEMINI_TTS_KEY_11..20 포함", got[10:20] == want[10:20], str(got[10:20]))
    check("VERSION 1.13.2", RL.VERSION in ("1.13.1", "1.13.2"), RL.VERSION)

    print("── 2. GEMINI_TTS_KEYS(쉼표) 우선 + 중복 제거")
    os.environ["GEMINI_TTS_KEYS"] = f"{want[1]}, {want[2]}, {want[0]}, {want[2]}"
    got2 = RL._acting_tts_keys()
    check("중복 제거 → 20키", len(got2) == 20 and len(set(got2)) == 20, f"{len(got2)}개")
    check("GEMINI_TTS_KEYS 가 앞에 온다", got2[:3] == [want[1], want[2], want[0]], str(got2[:3]))
    check("쉼표 목록과 겹친 변수 키는 중복 제거", got2.count(want[0]) == 1 and got2.count(want[2]) == 1)

    for k in [k for k in os.environ if k.startswith("GEMINI_TTS_KEY")]:
        os.environ.pop(k, None)
    os.environ["GEMINI_TTS_KEYS"] = ",".join(f"comma-{i}" for i in range(1, 21))
    got3 = RL._acting_tts_keys()
    check("GEMINI_TTS_KEYS 만 20개 → 그대로 20키", got3 == [f"comma-{i}" for i in range(1, 21)], str(len(got3)))

    for k in [k for k in os.environ if k.startswith("GEMINI_TTS_KEY")]:
        os.environ.pop(k, None)
    check("키 없음 → 빈 목록", RL._acting_tts_keys() == [])
    try:
        with tempfile.TemporaryDirectory() as td:
            RL.synthesize_tts_acting("테스트 대사", "차분하게", "Algenib", Path(td) / "x.wav")
        msg = ""
    except RuntimeError as e:
        msg = str(e)
    check("키 없음 오류 문구 1~20", "1~20" in msg and "GEMINI_TTS_KEYS" in msg, msg)

    print("── 3. render_shorts.gemini_tts_keys()")
    want = _set_20()
    check("render_shorts 20키 순서", RS.gemini_tts_keys() == want, f"{len(RS.gemini_tts_keys())}개")
    os.environ["GEMINI_TTS_KEYS"] = f"{want[19]},{want[0]}"
    g = RS.gemini_tts_keys()
    check("render_shorts 중복 제거 20키", len(g) == 20 and g[0] == want[19] and g.count(want[0]) == 1, f"{len(g)}개")
    check("render_shorts SHORTS_VERSION 2.2.1", RS.SHORTS_VERSION == "2.2.1", RS.SHORTS_VERSION)

    print("── 4. longform_qc.find_gemini_keys()")
    want = _set_20()
    check("longform_qc 20키 순서", LQ.find_gemini_keys() == want, f"{len(LQ.find_gemini_keys())}개")
    os.environ["GEMINI_TTS_KEYS"] = f"{want[5]},{want[5]},{want[19]}"
    g = LQ.find_gemini_keys()
    check("longform_qc 중복 제거 20키", len(g) == 20 and g[0] == want[5] and g.count(want[19]) == 1, f"{len(g)}개")

    print("── 5. xgoback_hero_gen.gemini_keys()")
    want = _set_20()
    check("hero_gen 20키 순서", HG.gemini_keys() == want, f"{len(HG.gemini_keys())}개")
    os.environ["GEMINI_TTS_KEYS"] = f"{want[0]},{want[0]},{want[1]}"
    g = HG.gemini_keys()
    check("hero_gen 중복 제거 20키", len(g) == 20, f"{len(g)}개")

    print("── 6. shorts_qc.find_gemini_keys() (있으면)")
    try:
        import shorts_qc as SQ  # noqa: E402
        want = _set_20()
        check("shorts_qc 20키 순서", SQ.find_gemini_keys() == want, f"{len(SQ.find_gemini_keys())}개")
        os.environ["GEMINI_TTS_KEYS"] = f"{want[3]},{want[3]}"
        g = SQ.find_gemini_keys()
        check("shorts_qc 중복 제거 20키", len(g) == 20 and g[0] == want[3], f"{len(g)}개")
    except ImportError as e:
        print(f"SKIP  shorts_qc 없음/import 불가: {e}")

    print("── 7. 소스 결선 (키 풀 20)")
    rl_src = (ROOT / "render_longform.py").read_text(encoding="utf-8")
    rs_src = (ROOT / "render_shorts.py").read_text(encoding="utf-8")
    check("render_longform range(1, 21) · 1~20 문구", "for i in range(1, 21):" in rl_src and "1~20" in rl_src)
    check("render_shorts range(1, 21) · 1~20 문구", "for i in range(1, 21):" in rs_src and "1~20" in rs_src)
    srv = ROOT / "tablet_render_server.py"
    if not srv.exists():
        srv = ROOT.parent / "render" / "tablet_render_server.py"
    if srv.exists():
        ss = srv.read_text(encoding="utf-8")
        check("server /health tts_keys range(1, 21) · 중복 제거", "for _i in range(1, 21):" in ss and "len(set(_pool))" in ss)
finally:
    _restore_env(saved)

print()
if FAILED:
    print(f"❌ FAIL {len(FAILED)}건: {FAILED}")
    raise SystemExit(1)
print("✅ ALL PASS — Gemini TTS 키 풀 20 확장 검사")
