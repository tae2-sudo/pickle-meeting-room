#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2026-12-26 스피드 통합 패치(v1.12.0) 회귀·단위 검사.

    python3 tests/speedpatch_1226_check.py

검사 항목
  1. render_common.py / check_display_tts_glyph.py / changed_scenes_diff.py 셀프테스트
  2. render_longform.py v1.12.0 연동 상수 (stop_silence 0.35 · atempo 1.10 · Algenib · gemini-3.8-flash-tts)
  3. display vs tts_text · 폰트 글리프 게이트 동작 (PASS/FAIL)
  4. destop 원자 저장(.tmp→os.replace) · nosub 무조건 보존 · soxr 금지 · -aac_coder fast · TP 기준
  5. 증분 재렌더 changed_scenes.json 기록
"""
from __future__ import annotations

import json
import subprocess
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

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


print("── 1. 모듈 셀프테스트")
for mod in ("render_common.py", "check_display_tts_glyph.py", "changed_scenes_diff.py"):
    r = subprocess.run([sys.executable, str(ROOT / mod), "--selftest"], capture_output=True, text=True,
                       timeout=300)
    last = (r.stdout or "").strip().splitlines()[-1] if (r.stdout or "").strip() else ""
    check(f"{mod} --selftest", r.returncode == 0, (last + " " + (r.stderr or "")[-200:]).strip())

print("── 2. render_longform.py v1.12.0 연동")
import render_longform as RL  # noqa: E402

src = (ROOT / "render_longform.py").read_text(encoding="utf-8")
check("VERSION 1.13.3 (>=1.12.0)", RL.VERSION in ("1.12.0", "1.12.1", "1.13.0", "1.13.1", "1.13.2", "1.13.3", "1.13.4", "1.13.5"), RL.VERSION)
check("render_common 연동", RL.RC is not None and RL.RC.COMMON_VERSION in ("1.0.0", "1.1.0", "1.2.0", "1.3.0"), str(getattr(RL.RC, "COMMON_VERSION", None)))
check("check_display_tts_glyph 연동", RL.DISPLAY_CHECK is not None)
check("DEFAULT_STOP_SILENCE 0.35", abs(float(RL.DEFAULT_STOP_SILENCE) - 0.35) < 1e-6)
check("DEFAULT_SPEED 1.10", abs(float(RL.DEFAULT_SPEED) - 1.10) < 1e-6)
pre = RL._resolve_tts_preset("xgoback_main") or {}
check("xgoback_main voice Algenib", pre.get("voice") == "Algenib", str(pre.get("voice")))
check("xgoback_main model gemini-3.8-flash-tts", pre.get("model") == "gemini-3.8-flash-tts")
check("xgoback_main atempo 1.10", abs(float(pre.get("atempo") or 0) - 1.10) < 1e-6, str(pre.get("atempo")))
check("xgoback_main stop_silence 0.35", abs(float(pre.get("stop_silence") or 0) - 0.35) < 1e-6)
check("_preset_stop_silence → 0.35", abs(RL._preset_stop_silence(pre) - 0.35) < 1e-6)
check("tts_cut_gate 래퍼 존재", callable(getattr(RL, "_tts_cut_gate", None)))

print("── 3. display/tts·글리프 게이트")
good = {"scenes": [{"id": "S1", "text": "18만 원", "tts_text": "십팔만 원"}]}
bad = {"scenes": [{"id": "S1", "text": "사억 팔천만 원"}]}
bad2 = {"scenes": [{"id": "S1", "sub_cues": ["대당 18만", "원이었습니다"]}]}
rg = RL.display_tts_gate(good)
rb = RL.display_tts_gate(bad)
rb2 = RL.display_tts_gate(bad2)
check("정상 job PASS", rg and rg.get("verdict") == "PASS", str(rg)[:200])
check("한글 수사 FAIL", rb and rb.get("verdict") == "FAIL")
check("숫자/단위 분할 FAIL", rb2 and rb2.get("verdict") == "FAIL")
check("render() 안에 display_tts_gate 게이트 존재", "display_tts_gate(job)" in src)

print("── 4. 안전장치·규격")
check("원자 저장 os.replace(scene)", 'os.replace(str(tmp_mp4), str(sdir / "scene.mp4"))' in src)
check("nosub 경로 고정", 'longform_nosub.mp4' in src)
check("postcheck FAIL 뒤 nosub 보존 경로", "_post_fail" in src)
check("manifest_prune 연동", "manifest_prune" in src and "manifest_unpin" in src)
check("아웃트로 고정 세그먼트 캐시 연동", "cached_outro_segment" in src)
check("-aac_coder fast", "-aac_coder" in src and "fast" in src)
check("soxr 인자 미사용(주석·문서 문구 제외)",
      not any("soxr" in ln.lower() and not ln.lstrip().startswith(("·", "#", '"""'))
              for ln in src.splitlines())
      and "resampler=soxr" not in "\n".join(ln for ln in src.splitlines() if "-af" in ln or "filter" in ln))
check("assert_no_soxr 가드 연동", hasattr(RL.RC, "assert_no_soxr"))
check("LOUDNORM_TP <= -1.0", RL.LOUDNORM_TP <= -1.0, str(RL.LOUDNORM_TP))
check("seedvc 제거", "seedvc" not in src.lower() and "seed-vc" not in src.lower())
check("taper tail_noise 유지", "tail_noise_gate" in src)

print("── 5. changed_scenes 기록")
with tempfile.TemporaryDirectory() as td:
    p = RL.RC.write_changed_scenes_manifest(td, [{"id": "S55", "t0": 12.3, "dur": 2.4}])
    d = json.loads(Path(p).read_text(encoding="utf-8"))
    check("changed_scenes.json", p.name == "changed_scenes.json" and d["changed"][0]["id"] == "S55")

print()
if FAILED:
    print(f"❌ FAIL {len(FAILED)}건: {FAILED}")
    raise SystemExit(1)
print(f"✅ ALL PASS — v1.12.0 스피드 통합 패치 검사")
