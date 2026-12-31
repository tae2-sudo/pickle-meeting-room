#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vad_check.py — 무음 갭 · 끝단 RMS 잘림 정밀 검출 (2026-12-30 · 트랙2 D2 / P16)

통합 마스터 대패치 D2: `silero-vad` 를 **선택적**으로 연동하되, 설치돼 있지 않은 환경
(태블릿 Termux 등 · torch 금지)에서는 순수 numpy/표준 라이브러리 **RMS/에너지 VAD 폴백**으로
같은 목적(① 컷 간 무음 갭 실측 ② 끝단 30ms RMS 급감/하드컷 ③ 스피치 시작·끝 검출)을 수행한다.

규격
  · 입력: 16-bit PCM WAV (모노/스테레오 모두 · 16k 권장, 임의 rate 허용)
  · 출력(analyze_wav): {"status", "engine", "duration_s", "speech_s", "silence_s",
      "segments": [[start_s, end_s], ...], "gaps": [{"start","end","ms","kind"}...],
      "short_gaps": [...], "tail": {"tail_db","prev_db","drop_db","hard_cut","abrupt_drop","status"},
      "voice": {"head_db","tail_db"}}
  · status: PASS / WARN / FAIL (이상 없음 / 잘림·갭 의심 / 하드컷·치직)
  · `silero_vad` 가 import 안 되면 engine="energy" — 자동 스킵이 아니라 **폴백**으로 계속한다.
  · `vad_enabled: false` (job) · `VAD_ENGINE=energy` (env) 로 끌 수 있다.

사용법
  python3 vad_check.py --wav S01.wav [--json]
  python3 vad_check.py --job job.json [--json] [--out report.json]
  python3 vad_check.py --dir /path/to/wavs

precheck/postcheck 연동(트랙1·트랙2 배포 시):
  import vad_check
  r = vad_check.analyze_job(job)
  if r["status"] == "FAIL": ...  # 또는 WARN 로그
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import wave
from pathlib import Path

VERSION = "1.0.0"

# ── 기본 임계값 ─────────────────────────────────────────────────────────────
FRAME_MS = 20.0
SPEECH_THRESH_DB = -38.0        # 이 이상이면 발화 후보
MIN_SPEECH_MS = 80.0            # 이보다 짧은 발화 조각은 무시
MIN_SILENCE_MS = 120.0          # 이보다 짧은 무음은 같은 발화로 합침
SHORT_GAP_MS = 120.0            # 컷 사이 무음 갭 하한(이보다 짧으면 '붙음' 의심)
LONG_GAP_MS = 450.0             # 이보다 긴 무음 갭은 WARN(과도한 패딩)
TAIL_WINDOW_MS = 30.0           # 끝단 측정 창
TAIL_HARD_CUT_DB = -32.0        # 끝 30ms RMS 가 이보다 높으면 하드컷(페이드 없음)
TAIL_ABRUPT_DROP_DB = 18.0      # 직전 창 대비 이 이상 급감 + 끝에 에너지 남으면 잘림 의심

try:  # numpy 있으면 빠른 경로
    import numpy as _np  # type: ignore
except Exception:  # noqa: BLE001
    _np = None


def _silero_available() -> bool:
    try:
        import silero_vad  # type: ignore  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def read_wav(path) -> tuple[list[float], int]:
    """16-bit PCM WAV → (mono float samples [-1..1], rate). 스테레오는 평균."""
    with wave.open(str(path), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        rate = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    if sw != 2:
        # 8-bit/24-bit 등은 numpy 로 최소 해석이 어려우므로 16-bit 로 변환된 파일 권장
        raise ValueError(f"16-bit PCM WAV 만 지원합니다(현재 {sw * 8}-bit): {path}")
    if _np is not None:
        arr = _np.frombuffer(raw, dtype="<i2").astype(_np.float32) / 32768.0
        if ch > 1:
            arr = arr[: (len(arr) // ch) * ch].reshape(-1, ch).mean(axis=1)
        return arr, rate
    vals = []
    import array as _array
    a = _array.array("h")
    a.frombytes(raw)
    if ch > 1:
        for i in range(0, len(a) - ch + 1, ch):
            vals.append(sum(a[i:i + ch]) / (32768.0 * ch))
    else:
        vals = [v / 32768.0 for v in a]
    return vals, rate


def _rms_db(x, start: int, end: int) -> float:
    start = max(0, int(start))
    end = min(len(x), int(end))
    if end <= start:
        return -120.0
    if _np is not None:
        seg = x[start:end]
        v = float(_np.sqrt(_np.mean(seg * seg)))
    else:
        v = math.sqrt(sum(s * s for s in x[start:end]) / (end - start))
    return 20.0 * math.log10(v + 1e-9)


def frame_db(x, rate: int, frame_ms: float = FRAME_MS) -> list[float]:
    """프레임별 RMS dBFS 목록."""
    n = max(1, int(rate * frame_ms / 1000.0))
    out = []
    for i in range(0, len(x), n):
        out.append(_rms_db(x, i, i + n))
    return out


def energy_vad_segments(x, rate: int, thresh_db: float = SPEECH_THRESH_DB,
                        min_speech_ms: float = MIN_SPEECH_MS,
                        min_silence_ms: float = MIN_SILENCE_MS) -> list[tuple[float, float]]:
    """순수 에너지(RMS) VAD — 프레임 dB 문턱 + 최소 발화/무음 길이 후처리."""
    fdb = frame_db(x, rate)
    if not fdb:
        return []
    step_ms = frame_ms(frame_ms_val=FRAME_MS)
    speech = [v >= thresh_db for v in fdb]
    # 짧은 무음(<= min_silence_ms)은 발화로 메운다
    gap_frames = max(1, int(round(min_silence_ms / step_ms)))
    i = 0
    n = len(speech)
    while i < n:
        if not speech[i]:
            j = i
            while j < n and not speech[j]:
                j += 1
            if i > 0 and j < n and (j - i) <= gap_frames:
                for k in range(i, j):
                    speech[k] = True
            i = j
        else:
            i += 1
    segs = []
    i = 0
    while i < n:
        if speech[i]:
            j = i
            while j < n and speech[j]:
                j += 1
            dur_ms = (j - i) * step_ms
            if dur_ms >= min_speech_ms:
                segs.append((i * step_ms / 1000.0, j * step_ms / 1000.0))
            i = j
        else:
            i += 1
    return segs


def frame_ms(frame_ms_val: float = FRAME_MS) -> float:
    return float(frame_ms_val)


def silero_vad_segments(path, rate: int = 16000) -> list[tuple[float, float]] | None:
    """silero-vad(ONNX/torch) 가 있으면 그 구간을 쓴다. 없거나 실패하면 None."""
    try:
        import silero_vad  # type: ignore
        read_audio = getattr(silero_vad, "read_audio", None)
        get_ts = getattr(silero_vad, "get_speech_timestamps", None)
        load_model = getattr(silero_vad, "load_silero_vad", None)
        if not (read_audio and get_ts and load_model):
            return None
        model = load_model()
        wav = read_audio(str(path), sampling_rate=rate)
        ts = get_ts(wav, model, sampling_rate=rate)
        return [(float(s.get("start", 0)) / rate, float(s.get("end", 0)) / rate) for s in (ts or [])]
    except Exception:  # noqa: BLE001 — 미설치·torch 부재 등 → 폴백
        return None


def gaps_between(segments: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = []
    for (a0, a1), (b0, b1) in zip(segments, segments[1:]):
        if b0 > a1:
            out.append((a1, b0))
    return out


def tail_analysis(x, rate: int, tail_ms: float = TAIL_WINDOW_MS) -> dict:
    """끝단 RMS 잘림 — 마지막 tail_ms RMS · 직전 tail_ms RMS · 낙폭(drop_db) · 하드컷."""
    win = max(1, int(rate * tail_ms / 1000.0))
    n = len(x)
    tail_db = _rms_db(x, n - win, n)
    prev_db = _rms_db(x, n - 2 * win, n - win)
    drop_db = prev_db - tail_db
    hard_cut = tail_db > TAIL_HARD_CUT_DB
    abrupt_drop = (drop_db >= TAIL_ABRUPT_DROP_DB and tail_db > -45.0)
    status = "FAIL" if hard_cut else ("WARN" if abrupt_drop else "PASS")
    return {"tail_db": round(tail_db, 1), "prev_db": round(prev_db, 1),
            "drop_db": round(drop_db, 1), "hard_cut": bool(hard_cut),
            "abrupt_drop": bool(abrupt_drop), "status": status,
            "window_ms": tail_ms}


def analyze_wav(path, engine: str | None = None, min_gap_ms: float = SHORT_GAP_MS,
                long_gap_ms: float = LONG_GAP_MS, tail_ms: float = TAIL_WINDOW_MS) -> dict:
    """WAV 한 개 정밀 분석 — VAD 구간 · 무음 갭 · 끝단 RMS."""
    eng_req = str(engine or os.environ.get("VAD_ENGINE") or "auto").strip().lower()
    used = "energy"
    x, rate = read_wav(path)
    dur = len(x) / float(rate or 1)
    segs: list[tuple[float, float]] | None = None
    if eng_req in ("auto", "silero"):
        if _silero_available():
            segs = silero_vad_segments(path, rate if rate in (8000, 16000) else 16000)
            if segs:
                used = "silero"
        elif eng_req == "silero":
            used = "energy(fallback: silero_vad 없음)"
    if segs is None:
        segs = energy_vad_segments(x, rate)
    gaps = gaps_between(segs)
    gap_rows = []
    for a, b in gaps:
        ms = round((b - a) * 1000.0, 1)
        kind = "ok"
        if ms < min_gap_ms:
            kind = "short"
        elif ms > long_gap_ms:
            kind = "long"
        gap_rows.append({"start": round(a, 3), "end": round(b, 3), "ms": ms, "kind": kind})
    short_gaps = [g for g in gap_rows if g["kind"] == "short"]
    long_gaps = [g for g in gap_rows if g["kind"] == "long"]
    tail = tail_analysis(x, rate, tail_ms=tail_ms)
    speech_s = round(sum(b - a for a, b in segs), 3)
    head_win = max(1, int(rate * tail_ms / 1000.0))
    head_db = _rms_db(x, 0, head_win)
    status = "PASS"
    notes = []
    if tail["hard_cut"]:
        status = "FAIL"
        notes.append(f"끝단 하드컷 — 끝 {tail_ms:.0f}ms RMS {tail['tail_db']}dBFS > {TAIL_HARD_CUT_DB}")
    elif tail["abrupt_drop"]:
        status = "WARN"
        notes.append(f"끝단 급감 — 직전 대비 {tail['drop_db']}dB 하락")
    if short_gaps:
        status = "FAIL" if status == "FAIL" else "WARN"
        notes.append(f"무음 갭 {len(short_gaps)}개 < {min_gap_ms:.0f}ms")
    if long_gaps:
        status = "WARN" if status == "PASS" else status
        notes.append(f"긴 무음 갭 {len(long_gaps)}개 > {long_gap_ms:.0f}ms")
    if not segs:
        status = "WARN" if status == "PASS" else status
        notes.append("발화 구간 없음(무음 파일?)")
    return {"tool": "vad_check", "version": VERSION, "file": str(path),
            "engine": used, "silero_available": _silero_available(),
            "duration_s": round(dur, 3), "speech_s": speech_s,
            "silence_s": round(max(0.0, dur - speech_s), 3),
            "segments": [[round(a, 3), round(b, 3)] for a, b in segs],
            "gaps": gap_rows, "short_gaps": short_gaps, "long_gaps": long_gaps,
            "tail": tail, "head_db": round(head_db, 1),
            "status": status, "notes": notes}


def _scene_audio_pairs(job: dict) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    scenes = job.get("scenes") or []
    auds = job.get("audio") or []
    if isinstance(auds, list) and auds:
        for i, a in enumerate(auds):
            if isinstance(a, str) and a.strip():
                sid = str((scenes[i] if i < len(scenes) and isinstance(scenes[i], dict) else {}).get("id") or i + 1)
                pairs.append((sid, a))
    if not pairs:
        for i, sc in enumerate(scenes):
            if isinstance(sc, dict):
                for k in ("audio", "wav", "tts_wav"):
                    a = sc.get(k)
                    if isinstance(a, str) and a.strip():
                        pairs.append((str(sc.get("id") or i + 1), a))
                        break
    return pairs


def analyze_job(job: dict, engine: str | None = None) -> dict:
    """job.json 의 컷별 WAV 전체를 검사하고 무음 갭·끝단 잘림을 요약한다.

    컷 간 무음 갭(타임라인) = (컷 i 길이 - 발화 끝) + scene_gap + (다음 컷 발화 시작).
    기본 기대 범위 0.12~0.25s (render_longform scene_gap 0.12 + 끝 여유).
    """
    if isinstance(job, dict) and job.get("vad_enabled") is False:
        return {"tool": "vad_check", "version": VERSION, "status": "SKIP",
                "note": "vad_enabled=false — 건너뜀", "cuts": []}
    pairs = _scene_audio_pairs(job)
    try:
        scene_gap = float(job.get("scene_gap") if job.get("scene_gap") not in (None, "") else 0.12)
    except (TypeError, ValueError):
        scene_gap = 0.12
    rows = []
    for sid, p in pairs:
        pp = Path(os.path.expanduser(p))
        if not pp.exists():
            rows.append({"id": sid, "file": str(pp), "status": "SKIP", "note": "파일 없음"})
            continue
        try:
            r = analyze_wav(pp, engine=engine)
            r["id"] = sid
            rows.append(r)
        except Exception as e:  # noqa: BLE001
            rows.append({"id": sid, "file": str(pp), "status": "SKIP", "note": f"{type(e).__name__}: {e}"})
    # 컷 간 무음 갭 실측
    cut_gaps = []
    good = [r for r in rows if r.get("status") != "SKIP" and r.get("segments")]
    for a, b in zip(good, good[1:]):
        tail_sil = max(0.0, float(a["duration_s"]) - float(a["segments"][-1][1]))
        head_sil = float(b["segments"][0][0])
        gap = round(tail_sil + scene_gap + head_sil, 3)
        kind = "ok"
        if gap < 0.12 - 1e-6:
            kind = "short"
        elif gap > 0.25 + 1e-6:
            kind = "long"
        cut_gaps.append({"from": a.get("id"), "to": b.get("id"), "gap_s": gap, "kind": kind})
    short_cut_gaps = [g for g in cut_gaps if g["kind"] == "short"]
    long_cut_gaps = [g for g in cut_gaps if g["kind"] == "long"]
    fails = [r for r in rows if r.get("status") == "FAIL"]
    warns = [r for r in rows if r.get("status") == "WARN"]
    if short_cut_gaps:
        warns = warns + [{"id": "cut_gap", "status": "WARN"}]
    status = "FAIL" if fails else ("WARN" if (warns or long_cut_gaps) else ("PASS" if rows else "SKIP"))
    return {"tool": "vad_check", "version": VERSION, "status": status,
            "checked": len(rows), "fail": len(fails), "warn": len([r for r in rows if r.get('status') == 'WARN']),
            "silero_available": _silero_available(),
            "engine": rows[0].get("engine") if rows else "energy",
            "scene_gap_s": scene_gap, "cut_gaps": cut_gaps,
            "short_cut_gaps": short_cut_gaps, "long_cut_gaps": long_cut_gaps,
            "cuts": rows}


def print_report(rep: dict) -> None:
    icon = {"PASS": "✅ PASS", "WARN": "⚠️ WARN", "FAIL": "❌ FAIL", "SKIP": "– SKIP"}.get(rep.get("status"), rep.get("status"))
    if "cuts" in rep:
        print(f"[vad_check] {icon} — {rep.get('checked', 0)}컷 · FAIL {rep.get('fail', 0)} · WARN {rep.get('warn', 0)} "
              f"(engine={rep.get('engine')})")
        for r in rep["cuts"]:
            if r.get("status") in ("FAIL", "WARN"):
                print(f"  {r.get('status')} [{r.get('id')}] " + "; ".join(r.get("notes") or [r.get("note", "")]))
    else:
        print(f"[vad_check] {icon} — {Path(rep['file']).name} · {rep['duration_s']}s "
              f"(발화 {rep['speech_s']}s · {rep['engine']})")
        for g in rep.get("gaps", [])[:12]:
            print(f"  갭 {g['start']:.2f}–{g['end']:.2f}s · {g['ms']}ms ({g['kind']})")
        t = rep.get("tail") or {}
        print(f"  끝단 {t.get('tail_db')}dBFS (직전 {t.get('prev_db')} · 낙폭 {t.get('drop_db')}dB) → {t.get('status')}")
        for n in rep.get("notes") or []:
            print("  ·", n)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=f"vad_check v{VERSION} — 무음 갭·끝단 RMS 잘림 검출 (silero-vad 선택 · 에너지 폴백)")
    ap.add_argument("--wav", help="WAV 파일 1개")
    ap.add_argument("--dir", help="폴더의 *.wav 전체")
    ap.add_argument("--job", help="longform job.json (audio 목록 검사)")
    ap.add_argument("--engine", choices=["auto", "silero", "energy"], default=None)
    ap.add_argument("--min-gap-ms", type=float, default=SHORT_GAP_MS)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", help="리포트 JSON 저장")
    a = ap.parse_args(argv)
    if a.job:
        job = json.loads(Path(os.path.expanduser(a.job)).read_text(encoding="utf-8"))
        rep = analyze_job(job, engine=a.engine)
    elif a.dir:
        d = Path(os.path.expanduser(a.dir))
        rows = [analyze_wav(p, engine=a.engine, min_gap_ms=a.min_gap_ms) for p in sorted(d.glob("*.wav"))]
        status = "FAIL" if any(r["status"] == "FAIL" for r in rows) else ("WARN" if any(r["status"] == "WARN" for r in rows) else ("PASS" if rows else "SKIP"))
        rep = {"tool": "vad_check", "version": VERSION, "status": status, "cuts": rows,
               "checked": len(rows), "fail": sum(1 for r in rows if r["status"] == "FAIL"),
               "warn": sum(1 for r in rows if r["status"] == "WARN"),
               "engine": rows[0]["engine"] if rows else "energy"}
    elif a.wav:
        rep = analyze_wav(a.wav, engine=a.engine, min_gap_ms=a.min_gap_ms)
    else:
        ap.error("--wav · --dir · --job 중 하나가 필요합니다")
        return 2
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print_report(rep)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        print("  → 리포트:", a.out)
    return {"PASS": 0, "WARN": 1, "FAIL": 2, "SKIP": 0}.get(rep.get("status"), 3)


if __name__ == "__main__":
    sys.exit(main())
