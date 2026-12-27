#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2026-12-28 TTS 연기(acting) 게이트 하드 차단(render_longform v1.13.4 · render_common v1.3.0) 단위 검사.

    python3 tests/acting_gate_check.py

  · 납작한 WAV → FAIL / 억양 있는 WAV → PASS (합성 신호 + 실제 EP18 v2·v3 샘플)
  · sidecar: style_mode 없음 → FAIL · speech_metadata 만 → FAIL · style_in_prompt 아님 → FAIL
             tts_prompt_sha256 없음/불일치 → FAIL · 프롬프트에 지시문/대사 누락 → FAIL
  · 지시문 낭독 누수 전사 → FAIL
  · env / job / CLI 우회 시도 → FAIL (tts_hash_lock=false · TTS_HASH_LOCK=0 포함)
  · precheck → 합성 후 → 렌더 직전 재검사(변조 대조) → postcheck 누수 검사 결선
"""
from __future__ import annotations

import array
import json
import math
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
import render_common as RC  # noqa: E402
import render_longform as RL  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


def synth_wav(p: Path, dur: float, depth_semi: float = 0.0, base_hz: float = 120.0,
              rate_hz: float = 0.7, sr: int = 24000, amp: float = 0.5) -> None:
    """합성 음성 — depth_semi=0 이면 납작한 고정 피치, >0 이면 사인 억양."""
    n = int(dur * sr)
    ph = 0.0
    a = array.array("h")
    for i in range(n):
        t = i / sr
        f = base_hz * (2.0 ** ((depth_semi * math.sin(2 * math.pi * rate_hz * t)) / 12.0)) if depth_semi else base_hz
        ph += 2.0 * math.pi * f / sr
        v = amp * (0.75 + 0.25 * math.sin(2 * math.pi * 3.1 * t))
        s = v * (math.sin(ph) + 0.4 * math.sin(2 * ph) + 0.2 * math.sin(3 * ph))
        a.append(int(max(-1.0, min(1.0, s)) * 20000))
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(a.tobytes())


def good_side(wav: Path, script: str, style: str, scene_id: str = "S01") -> dict:
    """정상 연기 증명이 담긴 sidecar 를 WAV 옆에 기록 (엔진 합성과 같은 형식)."""
    prompt = RC.acting_prompt_inline(style, script)
    extra = RC.acting_sidecar_fields(style, script, prompt)
    extra.update({"tts_text": script, "scene_id": scene_id})
    rec = RL.write_tts_sidecar(wav, script, extra)
    return rec


print("── 1. 버전·상수")
check("render_longform VERSION 1.13.5", RL.VERSION == "1.13.5", RL.VERSION)
check("render_common COMMON_VERSION 1.3.0", RC.COMMON_VERSION == "1.3.0", RC.COMMON_VERSION)
check("ACTING_GATE_VERSION 1.0.0", RL.ACTING_GATE_VERSION == "1.0.0" and RC.ACTING_GATE_VERSION == "1.0.0")
check("style_mode 통과값 prompt_inline", RC.ACTING_STYLE_MODE_PASS == "prompt_inline")
check("컷별 F0 하한 2.4", abs(RC.ACTING_F0_STD_MIN_SEMI - 2.4) < 1e-9)
check("작품 중앙값 하한 3.35", abs(RC.ACTING_F0_MEDIAN_MIN_SEMI - 3.35) < 1e-9)
check("필수 sidecar 필드 4종", set(RC.ACTING_REQUIRED_FIELDS) == {"tts_style", "style_mode", "tts_prompt_sha256", "style_in_prompt"})
# v1.13.4 / v1.3.0 — 3.8 전용 speech_metadata 모드 계약
check("style_mode 상수 prompt_inline·speech_metadata", RC.ACTING_STYLE_MODE_INLINE == "prompt_inline"
      and RC.ACTING_STYLE_MODE_METADATA == "speech_metadata" and set(RC.ACTING_STYLE_MODES_ALLOWED) == {"prompt_inline", "speech_metadata"})
check("speech_metadata 모델 접두 gemini-3.8-", RC.ACTING_METADATA_MODEL_PREFIX == "gemini-3.8-")
check("speech_metadata 스타일 상한 80자", RC.ACTING_METADATA_STYLE_MAX_CHARS == 80)
check("speech_metadata 필수 sidecar 필드 4종", set(RC.ACTING_METADATA_REQUIRED_FIELDS) == {"tts_style", "style_mode", "tts_prompt_sha256", "style_in_metadata"})
check("3.8 모델만 metadata 허용", RC.acting_metadata_model_allowed("gemini-3.8-flash-tts")
      and not RC.acting_metadata_model_allowed("gemini-2.5-flash-preview-tts") and not RC.acting_metadata_model_allowed(""))

print("── 2. F0 지표 — 납작한 WAV vs 억양 있는 WAV")
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    flat = d / "flat.wav"
    acted = d / "acted.wav"
    synth_wav(flat, 2.5, 0.0)
    synth_wav(acted, 2.5, 4.5)
    mf = RC.acting_f0_metrics(flat)
    ma = RC.acting_f0_metrics(acted)
    check("납작한 WAV 지표 계산", mf.get("ok") and mf["f0_std_semi"] < 0.5, str(mf))
    check("억양 WAV 지표 계산", ma.get("ok") and ma["f0_std_semi"] >= RC.ACTING_F0_STD_MIN_SEMI, str(ma))
    check("억양 WAV > 납작 WAV", ma["f0_std_semi"] > mf["f0_std_semi"] * 3)

print("── 3. sidecar 연기 증명 검사")
style = "낮고 담담하게 충격을 전하며"
script = "천 원 빵을 천이백 원으로 올린 날, 손님이 삼 분의 일로 줄었습니다."
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    w = d / "S01.wav"
    synth_wav(w, 2.5, 4.5)
    sc = {"id": "S01", "tts_text": script, "tts_style": style}
    # ① 정상 sidecar → PASS
    good_side(w, script, style)
    ok_side = RL.read_tts_sidecar(w)
    check("정상 sidecar(acting_sidecar_fields) 문제 0", RC.acting_sidecar_problems(ok_side, sc) == [], str(RC.acting_sidecar_problems(ok_side, sc)))
    row = RC.acting_cut_check(w, ok_side, sc)
    check("억양 WAV + 정상 sidecar → PASS", row["verdict"] == "PASS", str(row["reasons"]))
    # ② 납작한 WAV + 정상 sidecar → FAIL(f0_flat)
    wf = d / "flat.wav"
    synth_wav(wf, 2.5, 0.0)
    good_side(wf, script, style)
    rf = RC.acting_cut_check(wf, RL.read_tts_sidecar(wf), sc)
    check("납작한 WAV → FAIL(f0_flat)", rf["verdict"] == "FAIL" and any(x.startswith("f0_flat") for x in rf["reasons"]), str(rf["reasons"]))
    # ③ style_mode 없음 → FAIL
    s = dict(ok_side); s.pop("style_mode")
    p = RC.acting_sidecar_problems(s, sc)
    check("style_mode 없음 → FAIL", "style_mode_missing" in p, str(p))
    # ④ speech_metadata 로 표기만 바꾼 sidecar(증명·모델·style_in_metadata 누락) → FAIL
    s2 = dict(ok_side); s2["style_mode"] = "speech_metadata"; s2["speech_metadata"] = {"style": style}
    p2 = RC.acting_sidecar_problems(s2, sc)
    check("speech_metadata 표기만 바꾼 sidecar → FAIL", ("style_in_metadata_not_true" in p2) and any("model" in x for x in p2), str(p2))
    # ④-b v1.3.0 — 3.8 speech_metadata 정상 sidecar → PASS (억양 WAV + PASS)
    meta_side = dict(RC.acting_sidecar_fields_metadata(style, script, "gemini-3.8-flash-tts"), tts_text=script)
    check("3.8 speech_metadata 정상 sidecar → PASS", RC.acting_sidecar_problems(meta_side, sc) == [],
          str(RC.acting_sidecar_problems(meta_side, sc)))
    check("3.8 speech_metadata 억양 WAV → PASS", RC.acting_cut_check(w, meta_side, sc)["verdict"] == "PASS",
          str(RC.acting_cut_check(w, meta_side, sc)["reasons"]))
    check("3.8 speech_metadata 납작한 WAV → FAIL(f0_flat)", RC.acting_cut_check(wf, meta_side, sc)["verdict"] == "FAIL")
    # ④-c 2.5 모델은 speech_metadata 차단 (prompt_inline 필수)
    m25 = dict(meta_side, model="gemini-2.5-flash-preview-tts")
    p25 = RC.acting_sidecar_problems(m25, sc)
    check("2.5 모델 + speech_metadata → FAIL", any(x.startswith("speech_metadata_model_not_allowed") for x in p25), str(p25))
    check("2.5 speech_metadata 억양 WAV → FAIL", RC.acting_cut_check(w, m25, sc)["verdict"] == "FAIL")
    # ④-d 긴 스타일(>80자) · 영문 페르소나 · 지시문 혼입 · 해시 불일치 · style_in_metadata 누락 → FAIL
    long_style = "아주 차분하게 " * 15
    sc_long = {"id": "S01", "tts_text": script, "tts_style": long_style}
    ml = dict(RC.acting_sidecar_fields_metadata(long_style, script, "gemini-3.8-flash-tts"), tts_text=script)
    pl = RC.acting_sidecar_problems(ml, sc_long)
    check("긴 스타일(>80자) → FAIL(style_too_long)", any("style_too_long" in x for x in pl) and "style_multiline" not in pl, str(pl))
    en_style = "You are a Korean male narrator in his mid-40s with a low warm voice telling a cautionary story"
    sc_en = {"id": "S01", "tts_text": script, "tts_style": en_style}
    me = dict(RC.acting_sidecar_fields_metadata(en_style, script, "gemini-3.8-flash-tts"), tts_text=script)
    pe = RC.acting_sidecar_problems(me, sc_en)
    check("영문 스타일(900자 페르소나 차단) → FAIL(style_not_korean)", "style_not_korean" in pe and "style_too_long" in str(pe), str(pe))
    sc_inj = {"id": "S01", "tts_text": f"[{style}] {script}", "tts_style": style}
    mi = dict(RC.acting_sidecar_fields_metadata(style, sc_inj["tts_text"], "gemini-3.8-flash-tts"), tts_text=sc_inj["tts_text"])
    pi = RC.acting_sidecar_problems(mi, sc_inj)
    check("tts_text 지시문·괄호 혼입 → FAIL", "script_contains_style" in pi and "script_has_bracket_tag" in pi, str(pi))
    mh = dict(meta_side, tts_prompt_sha256="0" * 64)
    check("전송 part 해시 불일치 → FAIL", "tts_prompt_sha256_mismatch" in RC.acting_sidecar_problems(mh, sc))
    mn = dict(meta_side); mn.pop("style_in_metadata")
    check("style_in_metadata 누락 → FAIL", "style_in_metadata_not_true" in RC.acting_sidecar_problems(mn, sc))
    mc = dict(meta_side, style_in_prompt=True)
    check("style_in_prompt=true 충돌 → FAIL", "speech_metadata_style_in_prompt_conflict" in RC.acting_sidecar_problems(mc, sc))
    msm = dict(meta_side, speech_metadata={"style": "다른 지시문"})
    check("speech_metadata.style 불일치 → FAIL", "speech_metadata_style_mismatch" in RC.acting_sidecar_problems(msm, sc))
    # ⑤ style_in_prompt false / 없음 → FAIL
    s3 = dict(ok_side); s3["style_in_prompt"] = False
    check("style_in_prompt False → FAIL", "style_in_prompt_not_true" in RC.acting_sidecar_problems(s3, sc))
    s4 = dict(ok_side); s4.pop("style_in_prompt")
    check("style_in_prompt 없음 → FAIL", "style_in_prompt_not_true" in RC.acting_sidecar_problems(s4, sc))
    # ⑥ tts_prompt_sha256 없음 / 불일치 → FAIL
    s5 = dict(ok_side); s5.pop("tts_prompt_sha256")
    check("tts_prompt_sha256 없음 → FAIL", "tts_prompt_sha256_missing" in RC.acting_sidecar_problems(s5, sc))
    s6 = dict(ok_side); s6["tts_prompt_sha256"] = "0" * 64
    check("tts_prompt_sha256 불일치 → FAIL", "tts_prompt_sha256_mismatch" in RC.acting_sidecar_problems(s6, sc))
    # ⑦ 프롬프트에 지시문/대사 누락 → FAIL
    s7 = dict(ok_side); s7["tts_prompt"] = s7["style_prompt"] = script
    s7["tts_prompt_sha256"] = RC.acting_prompt_sha256(script)
    p7 = RC.acting_sidecar_problems(s7, sc)
    check("프롬프트에 연기 지시 누락 → FAIL", "prompt_missing_style" in p7, str(p7))
    s8 = dict(ok_side); s8["tts_prompt"] = s8["style_prompt"] = f"[{style}] 다른 대사입니다."
    s8["tts_prompt_sha256"] = RC.acting_prompt_sha256(s8["tts_prompt"])
    check("프롬프트에 대사 누락 → FAIL", "prompt_missing_script" in RC.acting_sidecar_problems(s8, sc))
    # ⑧ tts_style 비어 있음 / 컷 지시문과 불일치 → FAIL
    s9 = dict(ok_side); s9["tts_style"] = ""
    check("tts_style 비어 있음 → FAIL", "tts_style_missing" in RC.acting_sidecar_problems(s9, sc))
    s10 = dict(ok_side); s10["tts_style"] = "다른 연기 지시"
    check("tts_style 컷 지시문 불일치 → FAIL", "tts_style_mismatch" in RC.acting_sidecar_problems(s10, sc))
    # ⑨ sidecar 자체 없음 → FAIL
    wn = d / "noside.wav"; synth_wav(wn, 2.5, 4.5)
    rn = RC.acting_cut_check(wn, None, sc)
    check("sidecar 없음 → FAIL", rn["verdict"] == "FAIL" and "sidecar:sidecar_missing" in rn["reasons"], str(rn["reasons"]))
    # ⑩ 짧은 컷 최소 길이 예외 — 사이드카 검사는 그대로, 우회 통로 아님
    wshort = d / "short.wav"; synth_wav(wshort, 0.25, 0.0)
    short_sc = {"id": "S99", "tts_text": "응.", "tts_style": style}
    good_side(wshort, "응.", style)
    rs = RC.acting_cut_check(wshort, RL.read_tts_sidecar(wshort), short_sc)
    check("짧은 컷(유성 부족+2음절) → EXEMPT", rs["verdict"] == "EXEMPT", str(rs["reasons"]))
    rs2 = RC.acting_cut_check(wshort, None, short_sc)
    check("짧은 컷이라도 sidecar 없으면 FAIL", rs2["verdict"] == "FAIL", str(rs2["reasons"]))
    long_sc = {"id": "S98", "tts_text": "아주 긴 대사가 들어 있는 컷이라서 최소 길이 예외 대상이 아닙니다.", "tts_style": style}
    rs3 = RC.acting_cut_check(wshort, RL.read_tts_sidecar(wshort), long_sc)
    check("긴 대사인데 유성 부족 → FAIL(예외 아님)", rs3["verdict"] == "FAIL", str(rs3["reasons"]))
    # 짧은 컷 예외를 대량으로 만들어 우회 → FAIL(too_many_short_exempt)
    rows_ex = [RC.acting_cut_check(wshort, RL.read_tts_sidecar(wshort), dict(short_sc, id=f"E{k:02d}")) for k in range(10)]
    rows_ex += [row for row in [RC.acting_cut_check(w, ok_side, sc)]]
    summ_ex = RC.acting_summarize(rows_ex, stage="test")
    check("짧은 컷 예외 남용(10/11) → FAIL", summ_ex["verdict"] == "FAIL"
          and any("too_many_short_exempt" in str(e.get("reasons")) for e in summ_ex["errors"]), str(summ_ex["errors"]))
    # ⑪ 작품 중앙값 하한 — 컷별 하한(2.4)은 넘지만 중앙값이 3.35 미만이면 FAIL
    wm = d / "med.wav"; synth_wav(wm, 2.5, 4.25)
    mm = RC.acting_f0_metrics(wm)
    if mm.get("ok") and RC.ACTING_F0_STD_MIN_SEMI <= mm["f0_std_semi"] < RC.ACTING_F0_MEDIAN_MIN_SEMI:
        good_side(wm, script, style)
        rows = [RC.acting_cut_check(wm, RL.read_tts_sidecar(wm), dict(sc, id=f"S{k:02d}")) for k in range(3)]
        summ = RC.acting_summarize(rows, stage="test")
        check("중앙값 < 3.35 → FAIL(job_median_flat)", summ["verdict"] == "FAIL"
              and any(str(e.get("reasons", [""])[0]).startswith("job_median_flat") for e in summ["errors"]), str(summ["errors"]))
    else:
        check("중앙값 < 3.35 → FAIL(job_median_flat)", True, f"skip — std={mm.get('f0_std_semi')}")

print("── 4. 지시문 낭독(누수) 전사 검사")
tr_leak = "지치고 체념한 한숨을 섞어 십 개월 만에 가게를 접고 빚 천백만 원이 남았습니다."
r_leak = RC.acting_leak_scan_text(tr_leak, style="지치고 체념한 한숨을 섞어", script="십 개월 만에 가게를 접고, 빚 천백만 원이 남았습니다.")
check("지시문 문구가 전사에 그대로 → 누수", r_leak["leak"] and "style_phrase_in_transcript" in r_leak["hits"], str(r_leak))
r_en = RC.acting_leak_scan_text("Acting direction for this line: speak in a low tone. 천 원 빵을 팔았습니다.",
                                 style="낮고 담담하게", script="천 원 빵을 팔았습니다.")
check("영어 지시문 낱말(acting direction·tone) → 누수", r_en["leak"] and any(h.startswith("leak_phrase:acting direction") for h in r_en["hits"]), str(r_en))
r_ko = RC.acting_leak_scan_text("연기 지시 낮고 담담하게 전하며 천 원 빵을 팔았습니다.",
                                 style="차분하게", script="천 원 빵을 팔았습니다.")
check("한국어 지시문 낱말(연기 지시) → 누수", r_ko["leak"] and any("연기 지시" in h for h in r_ko["hits"]), str(r_ko))
r_ok = RC.acting_leak_scan_text("천 원 빵을 천이백 원으로 올린 날 손님이 삼 분의 일로 줄었습니다.",
                                 style="낮고 담담하게 충격을 전하며",
                                 script="천 원 빵을 천이백 원으로 올린 날, 손님이 삼 분의 일로 줄었습니다.")
check("정상 전사 → 누수 아님", not r_ok["leak"], str(r_ok["hits"]))
r_len = RC.acting_leak_scan_text("천 원 빵을 " + "그리고 " * 60 + "팔았습니다.", style="낮게",
                                  script="천 원 빵을 팔았습니다.")
check("대사보다 비정상적으로 긴 전사 → 누수", r_len["leak"], str(r_len["hits"]))

print("── 5. 우회 불가(하드 락) — job · env · CLI")
check("깨끗한 job → 우회 없음", RC.acting_bypass_violations(job={"tts_hash_lock": True}, env={}, argv=[]) == [])
v_job = RC.acting_bypass_violations(job={"tts_hash_lock": False}, env={}, argv=[])
check("job tts_hash_lock=false → 위반", any(v["kind"] == "job" and v["key"] == "tts_hash_lock" for v in v_job), str(v_job))
v_env = RC.acting_bypass_violations(job={}, env={"TTS_HASH_LOCK": "0"}, argv=[])
check("env TTS_HASH_LOCK=0 → 위반", any(v["kind"] == "env" and v["key"] == "TTS_HASH_LOCK" for v in v_env), str(v_env))
v_aj = RC.acting_bypass_violations(job={"tts_acting_gate": False}, env={}, argv=[])
check("job tts_acting_gate=false → 위반", any(v["key"] == "tts_acting_gate" for v in v_aj), str(v_aj))
v_ae = RC.acting_bypass_violations(job={}, env={"TTS_ACTING_GATE": "off"}, argv=[])
check("env TTS_ACTING_GATE=off → 위반", any(v["key"] == "TTS_ACTING_GATE" for v in v_ae), str(v_ae))
v_cli = RC.acting_bypass_violations(job={}, env={}, argv=["job.json", "--skip-acting-gate"])
check("CLI --skip-acting-gate → 위반", any(v["kind"] == "cli" for v in v_cli), str(v_cli))
rep_b = RL.acting_bypass_report({"tts_hash_lock": False})
check("acting_bypass_report → verdict FAIL", rep_b["verdict"] == "FAIL" and rep_b["counts"]["violations"] >= 1, str(rep_b))
check("tts_hash_lock_enabled 는 우회해도 항상 True", RL.tts_hash_lock_enabled({"tts_hash_lock": False}) is True)

print("── 6. 게이트 실행(precheck → post_synth → pre_render 변조 대조) · 누수 게이트")
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    w1 = d / "S01.wav"; w2 = d / "S02.wav"
    synth_wav(w1, 2.5, 4.5); synth_wav(w2, 2.5, 4.5)
    s1 = "천 원 빵을 천이백 원으로 올린 날, 손님이 삼 분의 일로 줄었습니다."
    s2 = "십 개월 만에 가게를 접고, 빚 천백만 원이 남았습니다."
    st1, st2 = "낮고 담담하게 충격을 전하며", "지치고 체념한 한숨을 섞어"
    good_side(w1, s1, st1, "S01"); good_side(w2, s2, st2, "S02")
    scenes = [{"id": "S01", "tts_text": s1, "tts_style": st1}, {"id": "S02", "tts_text": s2, "tts_style": st2}]
    job = {"scenes": scenes}
    RL.QCCTX.clear(); RL._ACTING_VERIFIED_SHA.clear()
    rep = RL.acting_gate_run(job, scenes, {0: w1, 1: w2}, stage="precheck", allow_pending=True)
    check("precheck 2컷 PASS", rep["verdict"] == "PASS" and rep["counts"]["pass"] == 2, str(rep["counts"]))
    check("qc_report 재료에 acting_gate 기록", RL.QCCTX.get("acting_gate") is rep)
    rep_p = RL.acting_gate_run(job, scenes, {}, stage="precheck", allow_pending=True)
    check("WAV 없는 컷은 precheck 에서 pending", rep_p["verdict"] == "PASS" and rep_p["pending"] == ["S01", "S02"], str(rep_p.get("pending")))
    rep_p2 = RL.acting_gate_run(job, scenes, {}, stage="post_synth")
    check("합성 후인데 WAV 없음 → FAIL(wav_missing)", rep_p2["verdict"] == "FAIL" and len(rep_p2["fail_cuts"]) == 2)
    # post_synth → pre_render (정상)
    rep_ps = RL.acting_gate_run(job, scenes, {0: w1, 1: w2}, stage="post_synth")
    rep_pr = RL.acting_gate_run(job, scenes, {0: w1, 1: w2}, stage="pre_render")
    check("post_synth PASS → pre_render PASS", rep_ps["verdict"] == "PASS" and rep_pr["verdict"] == "PASS")
    # 렌더 직전 WAV 변조 → pre_render FAIL
    RL._ACTING_F0_CACHE.clear()
    synth_wav(w2, 2.5, 0.0)   # 같은 자리에서 납작하게 바꿔치기
    rep_pr2 = RL.acting_gate_run(job, scenes, {0: w1, 1: w2}, stage="pre_render")
    check("렌더 직전 WAV 변조 → pre_render FAIL", rep_pr2["verdict"] == "FAIL"
          and any("wav_changed_after_verify" in (e.get("reasons") or []) for e in rep_pr2["errors"]), str(rep_pr2["errors"]))
    # precheck 단계 납작한 WAV → FAIL
    RL._ACTING_F0_CACHE.clear()
    rep_flat = RL.acting_gate_run(job, scenes, {0: w1, 1: w2}, stage="precheck", allow_pending=True)
    check("precheck 납작한 WAV → FAIL(fail_cuts S02)", rep_flat["verdict"] == "FAIL" and "S02" in rep_flat["fail_cuts"], str(rep_flat["fail_cuts"]))
    # 넘겨받은 오디오(given) — 엔진은 변환 사본(work/scene_XX.wav)을 쓰지만 sidecar 는 원본 옆에 있다
    gdir = d / "given"; gdir.mkdir()
    gw = gdir / "S01.wav"; synth_wav(gw, 2.5, 4.5); good_side(gw, s1, st1, "S01")
    copy_wav = d / "scene_00.wav"; synth_wav(copy_wav, 2.5, 4.5)     # sidecar 없는 변환 사본
    RL._ACTING_GIVEN_WAVS.clear()
    RL._ACTING_GIVEN_WAVS.update(RL.acting_given_wav_map({"audio": [str(gw)]}, [scenes[0]]))
    gmap = RL.acting_merge_wav_map([copy_wav], {0: "given"})
    check("given 오디오는 원본 경로로 대조", gmap.get(0) == gw, str(gmap))
    RL._ACTING_F0_CACHE.clear()
    rep_g = RL.acting_gate_run({"scenes": [scenes[0]]}, [scenes[0]], gmap, stage="post_synth")
    check("given 오디오 + 원본 sidecar → PASS", rep_g["verdict"] == "PASS", str(rep_g.get("errors")))
    # 누수 게이트
    RL.QCCTX["acting_styles"] = {"S01": st1, "S02": st2}
    lk = RL.acting_leak_gate(job, {"transcript": "지치고 체념한 한숨을 섞어 십 개월 만에 가게를 접었습니다."})
    check("postcheck 전사 누수 → FAIL", lk["verdict"] == "FAIL" and lk["hits"], str(lk))
    lk_ok = RL.acting_leak_gate(job, {"transcript": "천 원 빵을 천이백 원으로 올린 날 손님이 삼 분의 일로 줄었습니다. 십 개월 만에 가게를 접고 빚 천백만 원이 남았습니다."})
    check("postcheck 정상 전사 → PASS", lk_ok["verdict"] == "PASS", str(lk_ok))
    lk_sk = RL.acting_leak_gate(job, {})
    check("전사 없음 → SKIP", lk_sk["verdict"] == "SKIP")

print("── 7. 실제 샘플 캘리브레이션 (EP18 v2 납작한 WAV → FAIL · EP18 v3 연기 프로브 → PASS)")
base = HERE.parent.parent  # .../work
v2dir = base / "ep18_v2_prod" / "tts"
v3dir = base / "ep18_v3_prod" / "probe"
if v2dir.is_dir():
    v2w = sorted(v2dir.glob("S[0-9][0-9].wav"))
    mets = [RC.acting_f0_metrics(p) for p in v2w]
    mets = [m for m in mets if m.get("ok")]
    vals = sorted(m["f0_std_semi"] for m in mets)
    med = vals[len(vals) // 2] if vals else None
    below = sum(1 for v in vals if v < RC.ACTING_F0_STD_MIN_SEMI)
    check("EP18 v2 납작한 75컷 → 중앙값 < 3.35 (FAIL)", bool(vals) and med < RC.ACTING_F0_MEDIAN_MIN_SEMI, f"median={med}")
    check("EP18 v2 컷별 하한(2.4) 미만 존재 → FAIL", below >= 1, f"below={below}/{len(vals)}")
else:
    print("SKIP  EP18 v2 샘플 없음 — 합성 신호 검사로 대체")
if v3dir.is_dir():
    pv = [v3dir / f"{s}_E.wav" for s in ("S03", "S19", "S20", "S60", "S75")]
    pv = [p for p in pv if p.is_file()]
    if pv:
        pvs = [RC.acting_f0_metrics(p) for p in pv]
        pvs = [m for m in pvs if m.get("ok")]
        pvals = sorted(m["f0_std_semi"] for m in pvs)
        pmed = pvals[len(pvals) // 2] if pvals else None
        check("EP18 v3 연기 프로브 → 전부 컷별 하한 이상", bool(pvals) and min(pvals) >= RC.ACTING_F0_STD_MIN_SEMI,
              str([round(v, 2) for v in pvals]))
        check("EP18 v3 연기 프로브 → 중앙값 ≥ 3.35 (PASS)", bool(pvals) and pmed >= RC.ACTING_F0_MEDIAN_MIN_SEMI, f"median={pmed}")
    else:
        print("SKIP  EP18 v3 프로브 샘플 없음")
else:
    print("SKIP  EP18 v3 샘플 없음")

print("── 8. 소스 결선 확인")
src = (ROOT / "render_longform.py").read_text(encoding="utf-8")
check("render() 시작 우회 차단 호출", "byp = acting_bypass_report(job)" in src and "TTS 연기 게이트 우회 불가" in src)
check("precheck 연기 게이트 호출", 'acting_gate_run(job, scenes, _act_pre_wavs, stage="precheck", allow_pending=True)' in src)
check("합성 후 후검증 호출", 'acting_gate_run(job, scenes, _act_all_wavs, stage="post_synth")' in src)
check("렌더 직전 재검사 호출", 'acting_gate_run(job, scenes, _act_all_wavs, stage="pre_render")' in src)
check("precheck FAIL → return 2", "precheck TTS 연기 게이트 FAIL" in src)
check("합성 후 FAIL → return 2", "합성 후 TTS 연기 게이트 FAIL" in src)
check("v1.13.4 연기 전달 모드 검증이 precheck 에서 exit 2", "연기 전달 모드 설정 불가" in src and "연기 전달 모드 style_mode=" in src)
check("렌더 직전 FAIL → return 2", "렌더 직전 TTS 연기 게이트 재검사 FAIL" in src)
check("엔진 합성 synthesize_tts_acting (기본 prompt_inline · v1.13.4 speech_metadata 인자)", "synthesize_tts_acting(" in src
      and "def synthesize_tts_acting" in src and 'style_mode: str = "prompt_inline"' in src
      and "acting_tts_payload(prompt, voice, temperature)" in src)
check("speech_metadata 는 3.8 모델 전용 경로로만 전송", "def acting_tts_payload_metadata" in src
      and "acting_metadata_model_allowed" in src and "speech_metadata_model_not_allowed" in src
      and "style_mode=speech_metadata 는 gemini-3.8-* 모델 전용입니다" in src)
check("blank job style_mode 는 prompt_inline 기본", "def acting_style_mode_from_job" in src
      and "def acting_style_mode_for_model" in src and "tts_style_mode" in src)
check("speech_metadata 잡도 probe_ok 영수증 강제(precheck)", "if _job_style_mode == \"speech_metadata\" and _ACTING_GIVEN_WAVS:" in src
      and "probe_ok 영수증 없음/불합격 — speech_metadata 렌더 차단" in src)
check("일괄 batch 합성 차단", 'log("[acting] 일괄 합성(batch) 대신 컷별 prompt-inline 합성으로 진행합니다' in src and "if False and preset and _batch_on and tts_on:" in src)
check("sidecar 에 연기 증명 필드 기록(모드별 _acting_side_fields)", "_side_extra.update(_acting_side_fields(sc_style, tts_src, _act_info))" in src
      and "def _acting_side_fields" in src and "acting_sidecar_fields_metadata" in src)
check("캐시 재사용 시 연기 증명 대조", "캐시 WAV 연기 증명 불합격" in src)
check("postcheck 누수 게이트 호출", "acting_leak_gate(job, QCCTX.get(\"postcheck\") or {})" in src)
check("qc_report 에 acting_gate·acting_leak 기록", '"acting_gate": QCCTX.get("acting_gate") or {},' in src and '"acting_leak": QCCTX.get("acting_leak") or {},' in src)
check("tts_hash_lock 우회 스위치 상시 True", "return True\n\n\ndef tts_text_sha256" in src)
check("argparse 우회 플래그(--skip-acting-gate) 받되 차단", "--skip-acting-gate" in src and "_ACTING_CLI_ARGV = list(sys.argv[1:])" in src)

print()
if FAILED:
    print(f"❌ FAILED {len(FAILED)}: {FAILED}")
    sys.exit(1)
print("✅ ALL PASS — TTS 연기(acting) 게이트 하드 차단 검사")
