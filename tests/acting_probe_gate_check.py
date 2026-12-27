#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2026-12-28 TTS 연기 프로브 선행 강제 · 지시문 누수 전수 검사 (render_longform v1.13.4 · render_common v1.3.0) 단위 검사.

    python3 tests/acting_probe_gate_check.py

  요구사항(태쁘님 지시 "통째로 테스트 하면 안 된다고" · "그거 렌더에서 강제해"):
    · 정상 프로브 통과 세트 → PASS (영수증 probe_ok.json 발급 · 게이트 통과)
    · 프로브 없음 → FAIL (전량 합성 exit 2)
    · 누수 1컷 → FAIL
    · F0 미달 → FAIL
    · 우회 env/job/CLI 시도 → FAIL
    · 프로브 뒤 대사·지시문 변경 · 만료 · 모델 불일치 · speech_metadata 형식 · 컷 부족 → FAIL
    · 컷별 ASR 누수 전수 검사(전 컷) · ASR 실패도 FAIL
"""
from __future__ import annotations

import array
import datetime
import json
import math
import os
import sys
import tempfile
import time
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


SCENES = [
    {"id": "S01", "tts_text": "천 원 빵을 천이백 원으로 올린 날, 손님이 삼 분의 일로 줄었습니다.",
     "tts_style": "낮고 담담하게 충격을 전하며"},
    {"id": "S02", "tts_text": "십 개월 만에 가게를 접고, 빚 천백만 원이 남았습니다.",
     "tts_style": "지치고 체념한 한숨을 섞어"},
    {"id": "S03", "tts_text": "천 원 빵이라면서 천이백 원 받는 건 사기입니다.",
     "tts_style": "배신감에 목소리를 높여 따지며"},
    {"id": "S04", "tts_text": "내일 아침에도 문을 열어야 한다는 게 두려웠습니다.",
     "tts_style": "겁이 나서 목소리가 한 톤 낮아지며"},
]


def make_job() -> dict:
    return {"title": "프로브 테스트", "tts_preset": "xgoback_main", "channel": "jp",
            "scenes": [dict(s) for s in SCENES]}


def good_side(wav: Path, script: str, style: str, scene_id: str) -> None:
    extra = RC.acting_sidecar_fields(style, script, RC.acting_prompt_inline(style, script))
    extra.update({"tts_text": script, "scene_id": scene_id})
    RL.write_tts_sidecar(wav, script, extra)


print("── 1. 버전·상수")
check("render_longform VERSION 1.13.4", RL.VERSION == "1.13.4", RL.VERSION)
check("render_common COMMON_VERSION 1.3.0", RC.COMMON_VERSION == "1.3.0", RC.COMMON_VERSION)
check("ACTING_PROBE_VERSION 1.0.0", RL.ACTING_PROBE_VERSION == "1.0.0" and RC.ACTING_PROBE_VERSION == "1.0.0")
check("프로브 최소 2컷", RC.ACTING_PROBE_MIN_CUTS == 2)
check("프로브 최대 3컷", RC.ACTING_PROBE_MAX_CUTS == 3)
check("프로브 유효기간 24h", abs(RC.ACTING_PROBE_MAX_AGE_H - 24.0) < 1e-9)
check("프로브 프롬프트 형식 prompt_inline", RC.ACTING_PROBE_STYLE_MODE == "prompt_inline")
check("영수증 파일명 probe_ok.json", RC.ACTING_PROBE_RECEIPT_NAME == "probe_ok.json")
check("영수증 경로 기본값 <OUT_DIR>/probe_ok.json", str(RL.acting_probe_receipt_path({}, "/tmp/o")) == "/tmp/o/probe_ok.json")
_cands = [str(c) for c in RL.acting_probe_receipt_candidates({}, "/tmp/o")]
check("영수증 탐색 후보(OUT_DIR → 상위 → 엔진폴더)", _cands[0] == "/tmp/o/probe_ok.json" and _cands[1] == "/tmp/probe_ok.json"
      and any(c.endswith("/out/probe_ok.json") for c in _cands), str(_cands))
check("job probe_receipt 명시 경로 우선", str(RL.acting_probe_receipt_path({"probe_receipt": "/tmp/x.json"}, "/tmp/o")) == "/tmp/x.json"
      and [str(c) for c in RL.acting_probe_receipt_candidates({"probe_receipt": "/tmp/x.json"}, "/tmp/o")] == ["/tmp/x.json"])


def build_receipt(scenes, cut_ids=None, now_ts=None, model=None, fmt="prompt_inline", **over) -> dict:
    now_ts = now_ts if now_ts is not None else time.time()
    model = model or "gemini-3.8-flash-tts"
    cut_ids = cut_ids or [s["id"] for s in scenes[:2]]
    by = {s["id"]: s for s in scenes}
    cuts = []
    for cid in cut_ids:
        sc = by[cid]
        row = {
            "cut_id": cid, "model": model, "tts_style": sc["tts_style"],
            "prompt_sha256": RC.acting_probe_sha_for(sc["tts_style"], sc["tts_text"], fmt),
            "asr_text": sc["tts_text"], "leak_hits": [], "f0_std_semi": 3.8, "f0_range_semi": 6.0,
            "f0_ok": True, "verdict": "PASS",
            "passed_at": datetime.datetime.fromtimestamp(now_ts - 60, datetime.timezone.utc).isoformat()}
        if fmt == "speech_metadata":
            row["style_mode"] = "speech_metadata"
            row["style_in_metadata"] = True
        cuts.append(row)
    rc = {"gate": "tts_probe", "version": "1.0.0", "verdict": "PASS", "model": model,
          "prompt_format": fmt, "created_at": datetime.datetime.fromtimestamp(
              now_ts - 60, datetime.timezone.utc).isoformat(), "created_ts": now_ts - 60, "cuts": cuts}
    rc.update(over)
    return rc


print("── 2. 영수증 검증 (render_common.acting_probe_receipt_problems)")
now = time.time()
good = build_receipt(SCENES, now_ts=now)
check("정상 프로브 통과 세트 → PASS", RC.acting_probe_receipt_problems(good, SCENES, model="gemini-3.8-flash-tts", now=now) == [],
      str(RC.acting_probe_receipt_problems(good, SCENES, model="gemini-3.8-flash-tts", now=now)))
check("프로브 없음(None) → receipt_missing",
      RC.acting_probe_receipt_problems(None, SCENES, model="gemini-3.8-flash-tts", now=now) == ["receipt_missing"])
r_leak = build_receipt(SCENES, now_ts=now)
r_leak["cuts"][1]["leak_hits"] = ["style_lcs_in_transcript:10/11"]
p_leak = RC.acting_probe_receipt_problems(r_leak, SCENES, model="gemini-3.8-flash-tts", now=now)
check("누수 1컷 → FAIL", any(p.startswith("S02:leak:") for p in p_leak), str(p_leak))
r_f0 = build_receipt(SCENES, now_ts=now)
r_f0["cuts"][0]["f0_std_semi"] = 1.7
p_f0 = RC.acting_probe_receipt_problems(r_f0, SCENES, model="gemini-3.8-flash-tts", now=now)
check("F0 미달 → FAIL(f0_flat)", any("f0_flat" in p for p in p_f0), str(p_f0))
r_f0b = build_receipt(SCENES, now_ts=now)
r_f0b["cuts"][0]["f0_ok"] = False
check("F0 ok=false → FAIL", any("f0_not_ok" in p for p in RC.acting_probe_receipt_problems(r_f0b, SCENES, now=now)))
r_v = build_receipt(SCENES, now_ts=now, verdict="FAIL")
check("verdict FAIL 영수증 → FAIL", any("receipt_verdict_not_pass" in p for p in RC.acting_probe_receipt_problems(r_v, SCENES, now=now)))
r_1 = build_receipt(SCENES, cut_ids=["S01"], now_ts=now)
check("프로브 컷 1개 → FAIL(too_few)", any("probe_cuts_too_few" in p for p in RC.acting_probe_receipt_problems(r_1, SCENES, now=now)))
r_same = build_receipt(SCENES, now_ts=now)
r_same["cuts"][1] = dict(r_same["cuts"][0], cut_id="S02")
check("같은 감정 2컷(서로 다른 지시문 아님) → FAIL", any("probe_styles_not_distinct" in p
      for p in RC.acting_probe_receipt_problems(r_same, SCENES, now=now)))
r_sha = build_receipt(SCENES, now_ts=now)
r_sha["cuts"][0]["prompt_sha256"] = "0" * 64
check("프롬프트 해시 불일치(프로브 뒤 대사·지시문 변경) → FAIL",
      any("prompt_sha256_mismatch" in p for p in RC.acting_probe_receipt_problems(r_sha, SCENES, now=now)))
sc_changed = [dict(s) for s in SCENES]
sc_changed[0]["tts_style"] = "다르게 바뀐 지시문"
check("job 지시문이 바뀌면 영수증 FAIL",
      any("prompt_sha256_mismatch" in p
          for p in RC.acting_probe_receipt_problems(build_receipt(SCENES, now_ts=now), sc_changed, now=now)))
check("만료(25h) → FAIL", any("probe_expired" in p
      for p in RC.acting_probe_receipt_problems(good, SCENES, now=now + 25 * 3600)))
check("모델 불일치 → FAIL", any("model_mismatch" in p
      for p in RC.acting_probe_receipt_problems(good, SCENES, model="gemini-2.5-flash-preview-tts", now=now)))
r_meta = build_receipt(SCENES, now_ts=now, prompt_format="speech_metadata.style")
check("speech_metadata.style 형식(정식 모드명 아님) → FAIL",
      any("prompt_format_invalid" in p for p in RC.acting_probe_receipt_problems(r_meta, SCENES, now=now)))
# v1.3.0 — speech_metadata 영수증: 3.8 허용 / 2.5 차단 / 긴 스타일 차단 / style_in_metadata 누락 차단
r_sm38 = build_receipt(SCENES, now_ts=now, fmt="speech_metadata", model="gemini-3.8-flash-tts")
check("speech_metadata 영수증 3.8 → PASS",
      RC.acting_probe_receipt_problems(r_sm38, SCENES, model="gemini-3.8-flash-tts", now=now,
                                       expected_style_mode="speech_metadata") == [],
      str(RC.acting_probe_receipt_problems(r_sm38, SCENES, model="gemini-3.8-flash-tts", now=now,
                                            expected_style_mode="speech_metadata")))
r_sm25 = build_receipt(SCENES, now_ts=now, fmt="speech_metadata", model="gemini-2.5-flash-preview-tts")
check("speech_metadata 영수증 2.5 → FAIL(모델 제한)",
      any("prompt_format_speech_metadata_model_not_allowed" in p
          for p in RC.acting_probe_receipt_problems(r_sm25, SCENES, model="gemini-2.5-flash-preview-tts", now=now)))
r_sm_nm = build_receipt(SCENES, now_ts=now, fmt="speech_metadata")
r_sm_nm["cuts"][0].pop("style_in_metadata")
check("speech_metadata 영수증 style_in_metadata 누락 → FAIL",
      any("style_in_metadata_not_true" in p for p in RC.acting_probe_receipt_problems(r_sm_nm, SCENES, now=now)))
sc_long2 = [dict(s) for s in SCENES]
sc_long2[0]["tts_style"] = "아주 차분하게 " * 15
r_sm_long = build_receipt(sc_long2, now_ts=now, fmt="speech_metadata")
check("speech_metadata 영수증 긴 스타일(>80자) → FAIL",
      any("style_too_long" in p for p in RC.acting_probe_receipt_problems(r_sm_long, sc_long2, now=now)),
      str(RC.acting_probe_receipt_problems(r_sm_long, sc_long2, now=now)))
check("prompt_inline 영수증을 speech_metadata 잡 기대값 → FAIL(prompt_format_mismatch)",
      any("prompt_format_mismatch" in p for p in RC.acting_probe_receipt_problems(
          build_receipt(SCENES, now_ts=now), SCENES, now=now, expected_style_mode="speech_metadata")))
r_np = build_receipt(SCENES, now_ts=now)
r_np["cuts"][0].pop("passed_at")
check("통과 시각(passed_at) 누락 → FAIL", any("passed_at_missing" in p for p in RC.acting_probe_receipt_problems(r_np, SCENES, now=now)))
r_na = build_receipt(SCENES, now_ts=now)
r_na["cuts"][0]["asr_text"] = ""
check("ASR 전사 빈 값 → FAIL", any("asr_empty" in p for p in RC.acting_probe_receipt_problems(r_na, SCENES, now=now)))
r_unt = build_receipt(SCENES, now_ts=now)
r_unt["cuts"][0]["cut_id"] = "S99"
check("job 에 없는 컷 → FAIL", any("cut_not_in_job:S99" in p for p in RC.acting_probe_receipt_problems(r_unt, SCENES, now=now)))

print("── 3. 컷별 ASR 누수 검사 (render_common.acting_leak_scan_cut)")
check("정상 전사 → 누수 아님", not RC.acting_leak_scan_cut(
    "1000원 빵을 1200원으로 올린 날 손님이 3분의 1로 줄었습니다",
    style="낮고 담담하게 충격을 전하며", script=SCENES[0]["tts_text"])["leak"])
check("숫자 표기 차이(천 원↔1000원)만으로는 오탐 없음", not RC.acting_leak_scan_cut(
    "2월에 버린 빵이 4,000개, 사입가로 320만원입니다.", style="차갑고 건조하게 사실을 짚으며",
    script="이월에 버린 빵이 사천 개, 사입가로 삼백이십만 원입니다.")["leak"])
r_lk = RC.acting_leak_scan_cut("배신감의 목소리를 높여 따지며 천원빵이라면서 1200원 받는 건 사기입니다",
                               style="배신감에 목소리를 높여 따지며", script=SCENES[2]["tts_text"])
check("지시문 부분 일치(LCS) → 누수", r_lk["leak"] and any("style_lcs_in_transcript" in h for h in r_lk["hits"]), str(r_lk))
r_lk2 = RC.acting_leak_scan_cut("겁이 나서 목소리가 한 톤 낮아지면 창업비 2500만원에 하루 한 시간",
                                style="겁이 나서 목소리가 한 톤 낮아지며", script="창업비 이천오백만 원에 하루 한 시간 무인 관리라는 광고가 떴습니다.")
check("ASR 이 지시문을 조금 오인식해도 누수", r_lk2["leak"], str(r_lk2["hits"]))
r_lk3 = RC.acting_leak_scan_cut("Acting direction: low tone. 천 원 빵을 팔았습니다.", style="낮게", script="천 원 빵을 팔았습니다.")
check("영어 지시문 낱말 → 누수", r_lk3["leak"], str(r_lk3["hits"]))
check("대사 원문에 이미 있는 말은 누수 아님(지시문=대사 일부)", not RC.acting_leak_scan_cut(
    "천 원 빵이라면서 천이백 원 받는 건 사기입니다.", style="천 원 빵", script="천 원 빵이라면서 천이백 원 받는 건 사기입니다.")["leak"])
# 실제 EP18 v4/v3 정상(2.5) 컷별 ASR 150컷 → 누수 0 (실측 캘리브레이션)
base = HERE.parent.parent  # .../work
scr_file = base / "ep18_v2" / "ep18_v2_script.json"
if scr_file.is_file():
    CUT = {c["id"]: c for c in json.loads(scr_file.read_text(encoding="utf-8"))["cuts"]}
    for nm, f in (("EP18 v4 정상 75컷", base / "ep18_v4_prod" / "qc" / "asr_v4_final.json"),
                  ("EP18 v3 정상 75컷", base / "ep18_v4_prod" / "qc" / "asr_v3_full.json")):
        if f.is_file():
            dd = json.loads(f.read_text(encoding="utf-8"))["cuts"]
            if isinstance(dd, list):
                dd = {x["id"]: x for x in dd}
            bad = [k for k, v in dd.items() if k in CUT and RC.acting_leak_scan_cut(
                v.get("asr", ""), style=CUT[k]["tts_style"], script=CUT[k]["tts_text"])["leak"]]
            check(f"{nm} → 누수 0 (오탐 없음)", not bad, str(bad[:5]))
    leak_samples = [("S03", "배신감의 목소리를 높여 따지며 천원빵이라면서 1200원 받는 건 사기입니다"),
                    ("S14", "겁이 나서 목소리가 한 톤 낮아지면 창업비 2500만원에 하루 한 시간"),
                    ("S31", "체력이 빠진 듯 거칠고 지친 숨소리로 이틀마다 박스 20개 정리하니"),
                    ("S74", "정적 속의 단단히 못 박듯 짧고 깊게 10개월 만에")]
    caught = [sid for sid, txt in leak_samples if sid in CUT and RC.acting_leak_scan_cut(
        txt, style=CUT[sid]["tts_style"], script=CUT[sid]["tts_text"])["leak"]]
    check("EP18 v4 3.8 누수 사례 4건 → 전부 누수 탐지", len(caught) == len(leak_samples), str(caught))
else:
    print("SKIP  EP18 스크립트/ASR 샘플 없음")

print("── 4. 우회 시도 (env · job · CLI) → FAIL")
v_env = RC.acting_bypass_violations(job={}, env={"TTS_PROBE_GATE": "off"}, argv=[])
check("env TTS_PROBE_GATE=off → 위반", any(v["kind"] == "env" for v in v_env), str(v_env))
v_env2 = RC.acting_bypass_violations(job={}, env={"PROBE_GATE": "0"}, argv=[])
check("env PROBE_GATE=0 → 위반", any(v["kind"] == "env" for v in v_env2), str(v_env2))
v_env3 = RC.acting_bypass_violations(job={}, env={"TTS_PROBE_REQUIRED": "false"}, argv=[])
check("env TTS_PROBE_REQUIRED=false → 위반", any(v["kind"] == "env" for v in v_env3), str(v_env3))
v_job = RC.acting_bypass_violations(job={"tts_probe_gate": False}, env={}, argv=[])
check("job tts_probe_gate=false → 위반", any(v["kind"] == "job" for v in v_job), str(v_job))
v_cli = RC.acting_bypass_violations(job={}, env={}, argv=["job.json", "--skip-probe-gate"])
check("CLI --skip-probe-gate → 위반", any(v["kind"] == "cli" for v in v_cli), str(v_cli))
v_ok_cli = RC.acting_bypass_violations(job={}, env={}, argv=["job.json", "--tts-probe", "S01,S02"])
check("CLI --tts-probe 는 우회 아님", v_ok_cli == [], str(v_ok_cli))
check("우회 env TTS_HASH_LOCK/V1.13.0 기존 규칙 유지",
      bool(RC.acting_bypass_violations(job={}, env={"TTS_HASH_LOCK": "0"}, argv=[]))
      and bool(RC.acting_bypass_violations(job={}, env={"TTS_ACTING_GATE": "off"}, argv=[])))

# ── 가짜 합성·가짜 ASR 주입 (실제 TTS API 호출 없음)
_orig_synth = RL.synthesize_tts_acting
_orig_asr = RL._ACTING_ASR_FN
FAKE = {"acted": True, "asr_by_id": {}, "asr_override": None, "synth_calls": []}


def fake_synth(script, style, voice, out_wav, model=None, temperature=None, style_mode="prompt_inline"):
    FAKE["synth_calls"].append({"style": style, "model": model, "style_mode": style_mode})
    synth_wav(Path(out_wav), 2.6, 4.5 if FAKE["acted"] else 0.0)
    used_model = model or os.environ.get("TTS_MODEL") or "gemini-3.8-flash-tts"
    if style_mode == "speech_metadata":
        prompt = RC.acting_metadata_prompt_text(style, script)
        sha = RC.acting_metadata_payload_sha256(style, script)
    else:
        prompt = RC.acting_prompt_inline(style, script)
        sha = RC.acting_prompt_sha256(prompt)
    return {"prompt": prompt, "prompt_sha256": sha, "model": used_model, "key_idx": 1,
            "style_mode": style_mode, "style_in_metadata": style_mode == "speech_metadata"}


def fake_asr(p: Path) -> str:
    if FAKE["asr_override"] is not None:
        r = FAKE["asr_override"](p)
        if isinstance(r, Exception):
            raise r
        return r
    sid = p.stem.split(".")[0]
    if sid in FAKE["asr_by_id"]:
        return FAKE["asr_by_id"][sid]
    return FAKE["asr_by_id"].get("__default__", "")


RL.synthesize_tts_acting = fake_synth
RL._ACTING_ASR_FN = fake_asr

with tempfile.TemporaryDirectory() as td:
    d = Path(td)

    print("── 5. 프로브 정상 통과 세트 → PASS (영수증 probe_ok.json)")
    FAKE["acted"] = True
    FAKE["asr_override"] = None
    FAKE["synth_calls"] = []
    FAKE["asr_by_id"] = {"__default__": SCENES[0]["tts_text"]}
    FAKE["asr_by_id"].update({s["id"]: s["tts_text"] for s in SCENES})
    out1 = d / "out_ok"
    RL.QCCTX.clear()
    rc = RL.run_acting_probe(make_job(), out1)
    rcpt_path = out1 / "probe_ok.json"
    check("정상 프로브 → exit 0", rc == 0, str(rc))
    check("영수증 probe_ok.json 생성", rcpt_path.is_file())
    rcpt = json.loads(rcpt_path.read_text(encoding="utf-8")) if rcpt_path.is_file() else {}
    check("영수증 필수 필드(모델·프롬프트형식·컷id·프롬프트해시·통과시각)",
          rcpt.get("model") == "gemini-3.8-flash-tts" and rcpt.get("prompt_format") == "prompt_inline"
          and len(rcpt.get("cuts") or []) >= 2 and all(
              c.get("cut_id") and len(str(c.get("prompt_sha256") or "")) == 64 and c.get("passed_at")
              for c in rcpt.get("cuts") or []), str(list(rcpt.keys())))
    check("프로브 컷 2~3개 · 서로 다른 지시문",
          2 <= len(rcpt.get("cuts") or []) <= 3
          and len({c.get("tts_style") for c in rcpt.get("cuts") or []}) == len(rcpt.get("cuts") or []),
          str([c.get("cut_id") for c in rcpt.get("cuts") or []]))
    check("프로브 합성 호출 수 = 컷 수(2~3회 · 전량 아님)", 2 <= len(FAKE["synth_calls"]) <= 3, str(len(FAKE["synth_calls"])))
    check("영수증 컷별 F0 통과 · 누수 0", all(
        (c.get("f0_std_semi") or 0) >= RC.ACTING_F0_STD_MIN_SEMI and c.get("leak_hits") == []
        and c.get("verdict") == "PASS" for c in rcpt.get("cuts") or []), str([(c.get("cut_id"), c.get("f0_std_semi")) for c in rcpt.get("cuts") or []]))
    g1 = RL.acting_probe_gate(make_job(), SCENES, out1, "gemini-3.8-flash-tts")
    check("acting_probe_gate → PASS", g1["verdict"] == "PASS" and not g1["problems"], str(g1["problems"]))
    RL._ACTING_PROBE_STATE["checked"] = False
    RL._ACTING_PROBE_STATE["models"] = {}
    check("_acting_probe_require → 통과(None 반환)", RL._acting_probe_require(
        make_job(), SCENES, out1, "gemini-3.8-flash-tts", default_style=RL.DEFAULT_TTS_STYLE) is None)
    # 프로브 뒤 대사·지시문이 바뀌면 → FAIL
    sc_changed2 = [dict(s) for s in SCENES]
    sc_changed2[1]["tts_style"] = "완전히 다른 감정 지시문"
    g_ch = RL.acting_probe_gate(make_job(), sc_changed2, out1, "gemini-3.8-flash-tts")
    check("프로브 뒤 지시문 변경 → gate FAIL(prompt_sha256_mismatch)",
          g_ch["verdict"] == "FAIL" and any("prompt_sha256_mismatch" in p for p in g_ch["problems"]), str(g_ch["problems"]))

    print("── 6. 프로브 없음 → FAIL (전량 합성 차단)")
    out2 = d / "out_none"
    out2.mkdir(parents=True, exist_ok=True)
    g2 = RL.acting_probe_gate(make_job(), SCENES, out2, "gemini-3.8-flash-tts")
    check("receipt 없음 → gate FAIL(receipt_missing)", g2["verdict"] == "FAIL" and g2["problems"] == ["receipt_missing"], str(g2["problems"]))
    RL._ACTING_PROBE_STATE["checked"] = False
    RL._ACTING_PROBE_STATE["models"] = {}
    blk = RL._acting_probe_require(make_job(), SCENES, out2, "gemini-3.8-flash-tts", default_style=RL.DEFAULT_TTS_STYLE)
    check("_acting_probe_require → 차단 리포트(exit 2 유도)", isinstance(blk, dict) and blk.get("verdict") == "FAIL")
    # 깨진 영수증 파일
    (out2 / "probe_ok.json").write_text("{broken", encoding="utf-8")
    g2b = RL.acting_probe_gate(make_job(), SCENES, out2, "gemini-3.8-flash-tts")
    check("깨진 영수증 → FAIL(receipt_unreadable)", g2b["verdict"] == "FAIL" and "receipt_unreadable" in g2b["problems"], str(g2b["problems"]))

    print("── 7. 누수 1컷 프로브 → FAIL (exit 2 · 영수증 미발급 · 옛 영수증 삭제)")
    out3 = d / "out_leak"
    out3.mkdir(parents=True, exist_ok=True)
    (out3 / "probe_ok.json").write_text(json.dumps(rcpt), encoding="utf-8")   # 옛 영수증이 있어도
    FAKE["asr_by_id"] = {s["id"]: s["tts_text"] for s in SCENES}
    FAKE["asr_by_id"]["S02"] = "지치고 체념한 한숨을 섞어 십 개월 만에 가게를 접고 빚 천백만 원이 남았습니다."
    rc3 = RL.run_acting_probe(make_job(), out3)
    check("누수 1컷 프로브 → exit 2", rc3 == 2, str(rc3))
    check("불합격이면 영수증 없음(옛 영수증도 삭제)", not (out3 / "probe_ok.json").exists())
    check("probe_fail.json 기록", (out3 / "probe_fail.json").is_file())
    g3 = RL.acting_probe_gate(make_job(), SCENES, out3, "gemini-3.8-flash-tts")
    check("active gate 도 FAIL", g3["verdict"] == "FAIL")
    # 한 컷 불합격이면 남은 프로브 컷을 더 뽑지 않는다(쿼터 보호)
    FAKE["synth_calls"] = []
    RL._ACTING_ASR_CACHE.clear()
    RL.run_acting_probe(make_job(), out3)
    check("불합격 컷에서 프로브 중단(S01 통과→S02 불합격, S03 은 뽑지 않음 · 합성 2회)", len(FAKE["synth_calls"]) == 2, str(len(FAKE["synth_calls"])))

    print("── 8. F0 미달 프로브 → FAIL")
    out4 = d / "out_flat"
    FAKE["acted"] = False
    FAKE["asr_by_id"] = {s["id"]: s["tts_text"] for s in SCENES}
    RL._ACTING_ASR_CACHE.clear()
    FAKE["synth_calls"] = []
    rc4 = RL.run_acting_probe(make_job(), out4)
    check("F0 미달(납작) 프로브 → exit 2", rc4 == 2, str(rc4))
    check("F0 미달 → 영수증 없음", not (out4 / "probe_ok.json").exists())
    pf = json.loads((out4 / "probe_fail.json").read_text(encoding="utf-8")) if (out4 / "probe_fail.json").is_file() else {}
    check("F0 미달 사유 기록(f0_flat)", any("f0_flat" in str(r) for r in (pf.get("cuts") or [])), str(pf)[:200])
    FAKE["acted"] = True

    print("── 9. 우회 env 시도 → FAIL (프로브도 거부)")
    out5 = d / "out_env"
    out5.mkdir(parents=True, exist_ok=True)
    RL._ACTING_ASR_CACHE.clear()
    os.environ["TTS_PROBE_GATE"] = "off"
    try:
        rc5 = RL.run_acting_probe(make_job(), out5)
        check("env TTS_PROBE_GATE=off → 프로브 exit 2", rc5 == 2, str(rc5))
        check("우회 env → 영수증 없음", not (out5 / "probe_ok.json").exists())
        rep_b = RL.acting_bypass_report(make_job())
        check("acting_bypass_report → FAIL(env 위반)", rep_b["verdict"] == "FAIL"
              and any(v.get("kind") == "env" and v.get("key") == "TTS_PROBE_GATE" for v in rep_b["violations"]),
              str(rep_b["violations"]))
    finally:
        os.environ.pop("TTS_PROBE_GATE", None)
    rc5b = RL.run_acting_probe(dict(make_job(), tts_probe_gate=False), out5)
    check("job tts_probe_gate=false → 프로브 exit 2", rc5b == 2 and not (out5 / "probe_ok.json").exists())

    print("── 10. 컷별 ASR 누수 전수 검사 (acting_cut_asr_gate)")
    d10 = d / "asr_gate"
    d10.mkdir()
    wavs = {}
    for i, sc in enumerate(SCENES):
        w = d10 / f"{sc['id']}.wav"
        synth_wav(w, 2.6, 4.5)
        good_side(w, sc["tts_text"], sc["tts_style"], sc["id"])
        wavs[i] = w
    FAKE["asr_by_id"] = {s["id"]: s["tts_text"] for s in SCENES}
    RL._ACTING_ASR_CACHE.clear()
    RL.QCCTX.clear()
    rep_ok = RL.acting_cut_asr_gate(make_job(), SCENES, wavs, stage="post_synth")
    check("전 컷 정상 전사 → PASS 4/4", rep_ok["verdict"] == "PASS" and rep_ok["counts"]["checked"] == 4
          and rep_ok["counts"]["pass"] == 4, str(rep_ok["counts"]))
    FAKE["asr_by_id"]["S03"] = "배신감의 목소리를 높여 따지며 천원빵이라면서 천이백 원 받는 건 사기입니다."
    RL._ACTING_ASR_CACHE.clear()
    rep_leak = RL.acting_cut_asr_gate(make_job(), SCENES, wavs, stage="post_synth")
    check("누수 1컷 → FAIL · fail_cuts=[S03]", rep_leak["verdict"] == "FAIL" and rep_leak["fail_cuts"] == ["S03"],
          str((rep_leak["fail_cuts"], rep_leak["errors"])))
    FAKE["asr_by_id"] = {s["id"]: s["tts_text"] for s in SCENES}
    FAKE["asr_override"] = lambda p: RuntimeError("groq 429 all keys")
    RL._ACTING_ASR_CACHE.clear()
    rep_err = RL.acting_cut_asr_gate(make_job(), SCENES, wavs, stage="post_synth")
    check("ASR 실패 → FAIL(asr_failed)", rep_err["verdict"] == "FAIL"
          and any("asr_failed" in str(e.get("reasons")) for e in rep_err["errors"]), str(rep_err["errors"][:1]))
    FAKE["asr_override"] = lambda p: ""
    RL._ACTING_ASR_CACHE.clear()
    rep_empty = RL.acting_cut_asr_gate(make_job(), SCENES, wavs, stage="post_synth")
    check("ASR 빈 전사 → FAIL(asr_empty_transcript)", rep_empty["verdict"] == "FAIL"
          and any("asr_empty_transcript" in str(e.get("reasons")) for e in rep_empty["errors"]), str(rep_empty["errors"][:1]))
    FAKE["asr_override"] = None
    RL._ACTING_ASR_CACHE.clear()
    rep_missing = RL.acting_cut_asr_gate(make_job(), SCENES, {0: wavs[0]}, stage="post_synth")
    check("WAV 누락 → FAIL(wav_missing)", rep_missing["verdict"] == "FAIL" and "S02" in rep_missing["fail_cuts"])

    print("── 11. 프로브 컷 자동 선택")
    pick = RL.acting_probe_select_cuts(SCENES, make_job(), default_style=RL.DEFAULT_TTS_STYLE)
    check("자동 선택 3컷 · 서로 다른 지시문", len(pick) == 3 and len({p["tts_style"] for p in pick}) == 3,
          str([p["id"] for p in pick]))
    short = [{"id": "X1", "tts_text": "응.", "tts_style": "짧게"}, {"id": "X2", "tts_text": "네.", "tts_style": "짧게2"}]
    check("짧은 컷만 있으면 프로브 선택 0 → FAIL 유도", len(RL.acting_probe_select_cuts(short, {"auto_tts_numbers": False})) == 0)
    out6 = d / "out_short"
    rc6 = RL.run_acting_probe({"scenes": short}, out6)
    check("프로브 컷 2개 미만 → exit 2", rc6 == 2 and not (out6 / "probe_ok.json").exists())

RL.synthesize_tts_acting = _orig_synth
RL._ACTING_ASR_FN = _orig_asr

print("── 11-b. v1.13.4 speech_metadata 프로브 — 3.8 허용 / 2.5 차단 / 누수·F0·긴 스타일 차단")
RL.synthesize_tts_acting = fake_synth
RL._ACTING_ASR_FN = fake_asr
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    FAKE["acted"] = True
    FAKE["asr_override"] = None
    FAKE["asr_by_id"] = {s["id"]: s["tts_text"] for s in SCENES}
    FAKE["synth_calls"] = []
    job38 = dict(make_job(), tts_style_mode="speech_metadata")
    out_m = d / "out_meta38"
    RL.QCCTX.clear()
    RL._ACTING_ASR_CACHE.clear()
    rc_m = RL.run_acting_probe(job38, out_m, cut_ids=["S01", "S02", "S03"])
    rcpt_m = json.loads((out_m / "probe_ok.json").read_text(encoding="utf-8")) if (out_m / "probe_ok.json").is_file() else {}
    check("3.8 speech_metadata 프로브 → exit 0 · 영수증 prompt_format=speech_metadata",
          rc_m == 0 and rcpt_m.get("prompt_format") == "speech_metadata"
          and rcpt_m.get("model") == "gemini-3.8-flash-tts", str((rc_m, rcpt_m.get("prompt_format"))))
    check("speech_metadata 프로브 컷별 style_in_metadata=true · 전송 part 해시",
          all(c.get("style_in_metadata") is True and c.get("style_mode") == "speech_metadata"
              and c.get("prompt_sha256") == RC.acting_metadata_payload_sha256(c["tts_style"], SCENES[int(c["cut_id"][1:]) - 1]["tts_text"])
              for c in rcpt_m.get("cuts") or []), str([(c.get("cut_id"), c.get("style_in_metadata")) for c in rcpt_m.get("cuts") or []]))
    check("프로브 합성 호출이 speech_metadata 모드로 전달", all(c.get("style_mode") == "speech_metadata" for c in FAKE["synth_calls"]),
          str(FAKE["synth_calls"][:1]))
    g_m = RL.acting_probe_gate(job38, SCENES, out_m, "gemini-3.8-flash-tts")
    check("acting_probe_gate(speech_metadata 잡) → PASS", g_m["verdict"] == "PASS", str(g_m["problems"]))
    # 2.5 모델 + speech_metadata → 프로브 자체 거부(exit 2) · 영수증 없음
    out_m25 = d / "out_meta25"
    job25 = dict(make_job(), tts_style_mode="speech_metadata", tts_preset={"name": "inline", "model": "gemini-2.5-flash-preview-tts",
                "voice": "Algenib", "style": "낮게", "atempo": 1.0})
    rc_m25 = RL.run_acting_probe(job25, out_m25, cut_ids=["S01", "S02"])
    check("2.5 모델 + speech_metadata 프로브 → exit 2 · 영수증 없음", rc_m25 == 2 and not (out_m25 / "probe_ok.json").exists(), str(rc_m25))
    try:
        RL.acting_style_mode_for_model(job25, "gemini-2.5-flash-preview-tts")
        blocked25 = False
    except RuntimeError:
        blocked25 = True
    check("2.5 모델은 acting_style_mode_for_model 이 거부", blocked25)
    check("3.8 모델은 acting_style_mode_for_model 통과",
          RL.acting_style_mode_for_model(job38, "gemini-3.8-flash-tts") == "speech_metadata")
    # speech_metadata 모드 누수 1컷 → exit 2
    out_ml = d / "out_meta_leak"
    FAKE["asr_by_id"]["S02"] = "지치고 체념한 한숨을 섞어 십 개월 만에 가게를 접고 빚 천백만 원이 남았습니다."
    RL._ACTING_ASR_CACHE.clear()
    rc_ml = RL.run_acting_probe(job38, out_ml, cut_ids=["S01", "S02"])
    check("speech_metadata 모드 누수 1컷 → exit 2 · 영수증 없음", rc_ml == 2 and not (out_ml / "probe_ok.json").exists(), str(rc_ml))
    # 프롬프트 인라인 프로브를 speech_metadata 잡이 돌려도 → 영수증 형식 불일치로 FAIL
    out_il = d / "out_inline_for_meta"
    FAKE["asr_by_id"] = {s["id"]: s["tts_text"] for s in SCENES}
    RL._ACTING_ASR_CACHE.clear()
    job_inl = make_job()  # prompt_inline
    RL.run_acting_probe(job_inl, out_il, cut_ids=["S01", "S02"])
    g_mism = RL.acting_probe_gate(job38, SCENES, out_il, "gemini-3.8-flash-tts")
    check("prompt_inline 영수증은 speech_metadata 잡에서 FAIL(prompt_format_mismatch)",
          g_mism["verdict"] == "FAIL" and any("prompt_format_mismatch" in p for p in g_mism["problems"]), str(g_mism["problems"]))
RL.synthesize_tts_acting = _orig_synth
RL._ACTING_ASR_FN = _orig_asr

print("── 12. 소스 결선 확인")
src = (ROOT / "render_longform.py").read_text(encoding="utf-8")
check("CLI --tts-probe / run_acting_probe", '"--tts-probe"' in src and "def run_acting_probe" in src
      and "return run_acting_probe(job, out, cut_ids=_ids or None)" in src)
check("합성 직전 프로브 영수증 강제 호출", "_probe_block = _acting_probe_require(" in src
      and "TTS 프로브 영수증(probe_ok) 없음/불합격 — 전량 합성을 시작하지 않습니다(exit 2)" in src)
check("프로브 강제가 합성 호출보다 앞", src.index("_probe_block = _acting_probe_require(")
      < src.index("_act_info = synthesize_tts_acting("))
check("프로브 게이트 실패 → return 2", '"acting_probe": _probe_block}' in src and "write_qc_reports(out_dir, job, None, {})\n                        return 2" in src)
check("precheck 받은 오디오(given) 누수 전수 검사", 'acting_cut_asr_gate(job, scenes, _ACTING_GIVEN_WAVS, stage="precheck")' in src)
check("합성 후 전 컷 누수 전수 검사", 'acting_cut_asr_gate(job, scenes, _act_all_wavs, stage="post_synth"' in src)
check("배치 도중 누수·F0 미달이면 그 자리에서 중단", "합성한 컷 [{sc.get('id')}] 연기/누수 불합격" in src
      and "남은 컷을 뽑지 않고 합성을 중단합니다(exit 2)" in src
      and "_cl = acting_cut_asr_check(wav, sc, auto_num=auto_num, default_style=tts_style)" in src)
check("프로브 receipt 기본 파일명 probe_ok.json", 'ACTING_PROBE_RECEIPT_NAME' in src and "probe_ok.json" in src)
_rcsrc = (ROOT / "render_common.py").read_text(encoding="utf-8")
check("prompt_inline 기본 유지 · speech_metadata 는 3.8 전용 게이트", 'ACTING_STYLE_MODE_PASS = ACTING_STYLE_MODE_INLINE' in _rcsrc
      and 'ACTING_METADATA_MODEL_PREFIX = "gemini-3.8-"' in _rcsrc and "speech_metadata_model_not_allowed" in _rcsrc
      and "style_in_metadata_not_true" in _rcsrc and "speech_metadata_only_style" in _rcsrc)
check("prompt_inline 잡에는 speech_metadata 형식 영수증 불일치 차단", "prompt_format_mismatch" in _rcsrc
      and "expected_style_mode" in _rcsrc)
check("프로브 우회 env 목록(render_common)", '"TTS_PROBE_GATE"' in (ROOT / "render_common.py").read_text(encoding="utf-8"))
check("qc_report 에 acting_probe·acting_cut_asr 기록", '"acting_probe": QCCTX.get("acting_probe") or {},' in src
      and '"acting_cut_asr": QCCTX.get("acting_cut_asr") or {},' in src)
check("render() 시작 시 프로브·ASR 상태 초기화", '_ACTING_PROBE_STATE["checked"] = False' in src and '_ACTING_ASR_CACHE.clear()' in src)

print()
if FAILED:
    print(f"❌ FAILED {len(FAILED)}: {FAILED}")
    sys.exit(1)
print("✅ ALL PASS — TTS 연기 프로브 선행 강제 · 지시문 누수 전수 검사")
