#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2026-12-26 tts_text SHA256 잠금(render_longform v1.12.1) 단위 검사.

    python3 tests/tts_hash_lock_check.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import wave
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
import render_longform as RL  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


def mk_wav(p: Path, n: int = 2400):
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"\x01\x00" * n)


print("── 1. 버전·상수")
check("VERSION 1.13.3 (>=1.12.1)", RL.VERSION in ("1.12.1", "1.13.0", "1.13.1", "1.13.2", "1.13.3", "1.13.4", "1.13.5"), RL.VERSION)
check("TTS_HASH_LOCK_VERSION 1.0.0", RL.TTS_HASH_LOCK_VERSION == "1.0.0")
check("sidecar 접미사 .sha256", RL.TTS_HASH_SIDECAR_SUFFIX == ".sha256")

print("── 2. 해시·sidecar 기록/대조")
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    w = d / "S01.wav"
    mk_wav(w)
    text = "천 원 빵을 천이백 원으로 올린 날, 손님이 삼 분의 일로 줄었습니다."
    check("sha256 64hex", len(RL.tts_text_sha256(text)) == 64 and RL.tts_text_sha256(text) != RL.tts_text_sha256(text + " "))
    check("sidecar 없음 → fail(sidecar_missing)", RL.tts_sidecar_check(w, text)["reason"] == "sidecar_missing")
    rec = RL.write_tts_sidecar(w, text, {"scene_id": "S01"})
    check("sidecar 기록", rec is not None and (d / "S01.wav.sha256").exists())
    chk = RL.tts_sidecar_check(w, text)
    check("일치 → ok", chk["ok"] and chk["reason"] == "ok", str(chk))
    chk2 = RL.tts_sidecar_check(w, "다른 문장.")
    check("불일치 → hash_mismatch", (not chk2["ok"]) and chk2["reason"] == "hash_mismatch", str(chk2))
    # 평문 hex sidecar 도 허용
    (d / "S01.wav.sha256").write_text(RL.tts_text_sha256(text), encoding="utf-8")
    check("평문 hex sidecar 허용", RL.tts_sidecar_check(w, text)["ok"])
    (d / "S01.wav.sha256").write_text("not-a-hash", encoding="utf-8")
    check("깨진 sidecar → unreadable", RL.tts_sidecar_check(w, text)["reason"] == "sidecar_unreadable")

print("── 3. 렌더 전 게이트(tts_hash_lock_gate)")
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    w1 = d / "S01.wav"; mk_wav(w1)
    w2 = d / "S02.wav"; mk_wav(w2)
    w3 = d / "SIL.wav"; mk_wav(w3)
    RL.write_tts_sidecar(w1, "첫 번째 문장입니다.")
    RL.write_tts_sidecar(w2, "두 번째 문장입니다.")
    scenes = [
        {"id": "S01", "tts_text": "첫 번째 문장입니다."},
        {"id": "S02", "tts_text": "두 번째 문장입니다."},
        {"id": "SIL", "tts_text": "", "silent": True},
    ]
    rep = RL.tts_hash_lock_gate({"tts_hash_lock": True}, scenes, [str(w1), str(w2), str(w3)])
    check("전부 일치 → PASS (silent 건너뜀)", rep["verdict"] == "PASS" and rep["counts"] == {"checked": 2, "errors": 0, "skipped": 1}, str(rep["counts"]))
    scenes_bad = [{"id": "S01", "tts_text": "바뀐 문장입니다."}, {"id": "S02", "tts_text": "두 번째 문장입니다."}, {"id": "SIL", "silent": True}]
    rep2 = RL.tts_hash_lock_gate({}, scenes_bad, [str(w1), str(w2), str(w3)])
    check("tts_text 바뀜 → FAIL(hash_mismatch)", rep2["verdict"] == "FAIL" and rep2["errors"][0]["reason"] == "hash_mismatch", str(rep2["errors"]))
    w4 = d / "S03.wav"; mk_wav(w4)   # sidecar 없음
    rep3 = RL.tts_hash_lock_gate({}, [{"id": "S03", "tts_text": "세 번째."}], [str(w4)])
    check("sidecar 누락 → FAIL(sidecar_missing)", rep3["verdict"] == "FAIL" and rep3["errors"][0]["reason"] == "sidecar_missing")
    # v1.13.0 하드 락 — tts_hash_lock=false 여도 잠금은 상시 켜짐(불일치는 그대로 FAIL),
    #                  우회 흔적 자체는 acting_bypass_report 가 exit 2 로 차단한다.
    rep4 = RL.tts_hash_lock_gate({"tts_hash_lock": False}, scenes_bad, [str(w1), str(w2), str(w3)])
    check("job tts_hash_lock=false → 상시 잠금 유지(불일치 FAIL)", rep4["verdict"] == "FAIL")
    _byp4 = RL.acting_bypass_report({"tts_hash_lock": False})
    check("job tts_hash_lock=false → 우회 시도 FAIL(exit 2)", _byp4["verdict"] == "FAIL" and _byp4["violations"])
    _old_env = os.environ.get("TTS_HASH_LOCK")
    os.environ["TTS_HASH_LOCK"] = "0"
    try:
        check("env TTS_HASH_LOCK=0 → 상시 잠금(True) · 우회 시도 FAIL",
              RL.tts_hash_lock_enabled({}) is True and RL.acting_bypass_report({})["verdict"] == "FAIL")
    finally:
        if _old_env is None:
            os.environ.pop("TTS_HASH_LOCK", None)
        else:
            os.environ["TTS_HASH_LOCK"] = _old_env
    rep5 = RL.tts_hash_lock_gate({}, [{"id": "S09", "text": "합성할 장면"}], [None])
    check("넘겨받은 WAV 없음 → 엔진 합성 경로(PASS·checked 0)", rep5["verdict"] == "PASS" and rep5["counts"]["checked"] == 0)

print("── 4. 소스 결선 확인")
src = (ROOT / "render_longform.py").read_text(encoding="utf-8")
check("render() precheck 게이트 호출", "tts_hash_lock_gate(job, scenes, job.get(\"audio\") or [])" in src)
check("게이트 FAIL → return 2", "precheck tts_text SHA256 잠금 FAIL" in src)
check("합성 직후 sidecar 기록", "write_tts_sidecar(wav, tts_src" in src)
check("캐시 재사용 시 sidecar 대조", "캐시 WAV sidecar" in src)
check("합성 후 후검증", "post_synth" in src)
check("qc_report 에 tts_hash_lock 기록", "\"tts_hash_lock\": QCCTX.get(\"tts_hash_lock\")" in src)

print()
if FAILED:
    print(f"❌ FAILED {len(FAILED)}: {FAILED}")
    sys.exit(1)
print("✅ ALL PASS — tts_text SHA256 잠금 검사")
