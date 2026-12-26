#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""목소리 변환(Seed-VC) 폐지 확인 검사 — 2026-12-26 v1.12.0.

구 `seedvc_guard_check.py`(Seed-VC 7861 변환 안전장치)는 변환 단계 자체가 폐지되어
아래를 검사하는 '폐지 확인' 검사로 대체한다.
  · render_longform.py 에 변환 함수·상수·예외가 없다
  · tts_presets.json/py 에 변환 관련 키(postprocess·convert_*·seedvc)가 없다
  · 주인공 목소리 확정값: Algenib · gemini-3.8-flash-tts · atempo 1.10 · stop_silence 0.35
실행: python3 tests/seedvc_guard_check.py
"""
from __future__ import annotations

import json
import sys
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

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


src = (ROOT / "render_longform.py").read_text(encoding="utf-8")
low = src.lower()
for name in ("_seedvc_probe", "convert_seedvc_wav", "BlendConvertError", "_SEEDVC_URL_CACHE",
             "_seedvc_discover", "_seedvc_needed", "7861", "seedvc", "seed-vc", "seed_vc"):
    check(f"render_longform.py 에 '{name}' 없음", name.lower() not in low)

import render_longform as RL  # noqa: E402

for name in ("_seedvc_probe", "convert_seedvc_wav", "BlendConvertError", "_seedvc_needed"):
    check(f"render_longform.{name} 속성 없음", not hasattr(RL, name))

pj = json.loads((ROOT / "tts_presets.json").read_text(encoding="utf-8"))
bad_keys = ("postprocess", "convert_url", "convert_port", "seedvc", "reference_voice")
for pname, pr in (pj.get("presets") or {}).items():
    hit = [k for k in bad_keys if k in pr]
    check(f"tts_presets.json [{pname}] 변환 키 없음", not hit, str(hit))

main = (pj.get("presets") or {}).get("xgoback_main") or {}
check("xgoback_main voice=Algenib", main.get("voice") == "Algenib", str(main.get("voice")))
check("xgoback_main model=gemini-3.8-flash-tts", main.get("model") == "gemini-3.8-flash-tts", str(main.get("model")))
check("xgoback_main atempo=1.10", abs(float(main.get("atempo") or 0) - 1.10) < 1e-6, str(main.get("atempo")))
check("xgoback_main stop_silence=0.35", abs(float(main.get("stop_silence") or 0) - 0.35) < 1e-6,
      str(main.get("stop_silence")))

print()
if FAILED:
    print(f"❌ FAIL {len(FAILED)}건: {FAILED}")
    raise SystemExit(1)
print("✅ Seed-VC 폐지 확인 검사 전부 PASS")
