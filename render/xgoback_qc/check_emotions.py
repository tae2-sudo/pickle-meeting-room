#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🎭 『엑스의 고백』 표정·스탬프 비트 검사기 (xgoback_qc).

job JSON 의 각 컷(장면)에 `emotion` 태그가 있는지, 같은 표정(특히 neutral)이 4컷 이상
연달아 반복되지 않는지, 핵심 스탬프 비트(`stamps`)가 실제로 들어갔는지 검사한다.

CLI:
  python3 render/xgoback_qc/check_emotions.py work/ep15/job_ep15_60.json
  python3 render/xgoback_qc/check_emotions.py job.json --style-bible style_bible.json --json
  python3 render/xgoback_qc/check_emotions.py job.json --emit-template emotion_plan.json

판정:
  FAIL — emotion 태그 누락 · neutral 연속 4컷 이상 · 스탬프 비트 누락 · 스탬프 0개
  WARN — 다른 표정 연속 4컷 이상 · 표정 종류가 너무 적음 · 스탬프 1~2개
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ALLOWED_EMOTIONS = [
    "hope", "relief", "neutral", "sweat", "shock", "anger", "tired", "despair", "cry",
    "smirk", "proud", "panic", "awe", "sad", "determined", "confused", "nervous",
    "happy", "surprised", "resentful",
]
STAMP_KEYS = ("stamp", "stamps", "stamp_pop", "stamps_pop")


class Report:
    def __init__(self, path: str):
        self.path = path
        self.findings: list[dict] = []

    def add(self, level: str, code: str, field: str, message: str, detail=None):
        self.findings.append({"level": level, "code": code, "field": field,
                              "message": message, **({"detail": detail} if detail is not None else {})})

    def pass_(self, code: str, field: str, message: str):
        self.findings.append({"level": "PASS", "code": code, "field": field, "message": message})

    @property
    def counts(self) -> dict:
        c = {"PASS": 0, "WARN": 0, "FAIL": 0}
        for f in self.findings:
            c[f["level"]] = c.get(f["level"], 0) + 1
        return c

    @property
    def verdict(self) -> str:
        c = self.counts
        return "FAIL" if c["FAIL"] else ("WARN" if c["WARN"] else "PASS")

    def as_dict(self) -> dict:
        return {"file": self.path, "verdict": self.verdict, "counts": self.counts, "findings": self.findings}


def _scene_emotion(sc: dict) -> str:
    for k in ("emotion", "expression", "face", "mood"):
        v = sc.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip().lower()
    return ""


def _stamp_list(sc: dict) -> list[dict]:
    out: list[dict] = []
    for key in STAMP_KEYS:
        raw = sc.get(key)
        if isinstance(raw, dict):
            out.append(raw)
        elif isinstance(raw, list):
            out.extend(x for x in raw if isinstance(x, dict))
    return [x for x in out if str(x.get("text") or "").strip()]


def check_job(job: dict, style_bible: dict | None = None, max_run: int = 4, path: str = "") -> Report:
    rep = Report(path)
    scenes = job.get("scenes") or []
    active = [sc for sc in scenes if not sc.get("silent") and str(sc.get("text") or "").strip()]
    if not active:
        rep.add("FAIL", "NO_SCENES", "scenes", "검사할 장면(대사 있는 컷)이 없습니다.")
        return rep

    # ── 1) emotion 태그 존재 ────────────────────────────────────────────────
    missing, unknown = [], []
    emos: list[tuple[str, str]] = []      # (scene_id, emotion)
    for sc in active:
        sid = str(sc.get("id") or "?")
        e = _scene_emotion(sc)
        if not e:
            missing.append(sid)
            continue
        emos.append((sid, e))
        if e not in ALLOWED_EMOTIONS:
            unknown.append((sid, e))
    if missing:
        rep.add("FAIL", "EMOTION_MISSING", "scenes[].emotion",
                f"emotion 태그가 없는 컷 {len(missing)}개: {', '.join(missing[:10])}"
                + (" …" if len(missing) > 10 else "") + " — 각 컷에 표정 태그를 넣으세요(--emit-template 로 초안 생성).",
                {"missing": missing})
    else:
        rep.pass_("EMOTION_PRESENT", "scenes[].emotion", f"{len(active)}컷 모두 emotion 태그 있음")
    if unknown:
        rep.add("WARN", "EMOTION_UNKNOWN", "scenes[].emotion",
                f"허용 목록 밖 emotion: {unknown[:8]} (허용: {', '.join(ALLOWED_EMOTIONS)})")

    # ── 2) 연속 동일 표정 ───────────────────────────────────────────────────
    if emos:
        runs = []
        cur_e, cur_ids = emos[0][1], [emos[0][0]]
        for sid, e in emos[1:] + [("", None)]:
            if e == cur_e:
                cur_ids.append(sid)
            else:
                if len(cur_ids) >= max_run:
                    runs.append((cur_e, cur_ids))
                cur_e, cur_ids = e, [sid] if sid else []
        if runs:
            for emo, ids in runs:
                lvl = "FAIL" if emo == "neutral" else "WARN"
                rep.add(lvl, f"EMOTION_RUN_{emo.upper()}", "scenes[].emotion",
                        f"'{emo}' 표정이 {len(ids)}컷 연속입니다: {ids[0]}~{ids[-1]} — 표정을 바꿔 주세요.",
                        {"emotion": emo, "cuts": ids})
        else:
            rep.pass_("EMOTION_RUNS", "scenes[].emotion", f"같은 표정 {max_run}컷 연속 반복 없음")

        # ── 표정 다양성 ────────────────────────────────────────────────────
        from collections import Counter
        cnt = Counter(e for _, e in emos)
        ratio = len(cnt) / max(1, len(emos))
        dist = ", ".join(f"{k}:{v}" for k, v in cnt.most_common())
        if ratio < 0.25 or len(cnt) < 3:
            rep.add("WARN", "EMOTION_DIVERSITY", "scenes[].emotion",
                    f"표정 종류가 {len(cnt)}가지({dist})로 너무 단조롭습니다 — 컷마다 감정 곡선을 나누세요.")
        else:
            rep.pass_("EMOTION_DIVERSITY", "scenes[].emotion",
                      f"표정 {len(cnt)}종 / {len(emos)}컷")

    # ── 3) 스탬프 비트 ──────────────────────────────────────────────────────
    stamped = [(str(sc.get("id") or "?"), _stamp_list(sc)) for sc in scenes if _stamp_list(sc)]
    if len(stamped) >= 3:
        rep.pass_("STAMPS_PRESENT", "scenes[].stamps", f"스탬프 장면 {len(stamped)}개")
    elif len(stamped) == 0:
        rep.add("FAIL", "STAMPS_EMPTY", "scenes[].stamps",
                "스탬프(stamps)가 들어간 컷이 0개입니다 — 본편 핵심 충격 지점에 큰 숫자 스탬프가 필요합니다.")
    else:
        rep.add("WARN", "STAMPS_FEW", "scenes[].stamps",
                f"스탬프 장면이 {len(stamped)}개뿐입니다 — 최소 3개 권장.")

    by_id = {str(sc.get("id") or "?"): sc for sc in scenes}
    bible_beats = (style_bible or {}).get("stamp_beats") if isinstance(style_bible, dict) else None
    if isinstance(bible_beats, list) and bible_beats:
        miss_beats, text_diffs = [], []
        for b in bible_beats:
            if not isinstance(b, dict):
                continue
            cut = str(b.get("cut") or "")
            txt = str(b.get("text") or "").strip()
            sc = by_id.get(cut)
            if sc is None:
                rep.add("WARN", "STAMP_BEAT_CUT_MISSING", "stamp_beats", f"스타일 바이블 stamp_beats 의 컷 '{cut}' 이 job 에 없습니다.")
                continue
            stamps = _stamp_list(sc)
            if not stamps:
                miss_beats.append(cut)
            elif txt:
                texts = [str(x.get("text") or "") for x in stamps]
                if not any(txt in t or t in txt for t in texts if t):
                    text_diffs.append((cut, txt, texts))
        if miss_beats:
            rep.add("FAIL", "STAMP_BEAT_MISSING", "scenes[].stamps",
                    f"핵심 스탬프 비트 컷에 stamps 가 없습니다: {', '.join(miss_beats)}", {"cuts": miss_beats})
        else:
            rep.pass_("STAMP_BEATS_OK", "scenes[].stamps", f"스타일 바이블 스탬프 비트 {len(bible_beats)}개 모두 존재")
        if text_diffs:
            rep.add("WARN", "STAMP_BEAT_TEXT", "scenes[].stamps",
                    f"스탬프 문구가 스타일 바이블과 다릅니다: {text_diffs[:3]}")

    # ── 4) 스타일 바이블 emotion_plan 대조 (있으면) ─────────────────────────
    plan = (style_bible or {}).get("emotion_plan") if isinstance(style_bible, dict) else None
    if isinstance(plan, dict) and plan:
        if not emos:
            rep.add("WARN", "EMOTION_PLAN_NO_JOB", "emotion_plan",
                    "job 에 emotion 태그가 하나도 없어 스타일 바이블 emotion_plan 과 대조할 수 없습니다.")
            return rep
        diffs = []
        for sid, e in emos:
            pe = plan.get(sid)
            if pe and pe != e:
                diffs.append((sid, pe, e))
        if diffs:
            rep.add("WARN", "EMOTION_PLAN_DIFF", "emotion_plan",
                    f"스타일 바이블 emotion_plan 과 job emotion 이 다른 컷 {len(diffs)}개: {diffs[:6]}")
        else:
            rep.pass_("EMOTION_PLAN_MATCH", "emotion_plan", "emotion_plan 과 job emotion 일치")

    return rep


def emit_template(job: dict) -> dict:
    out = {}
    for sc in job.get("scenes") or []:
        if sc.get("silent") or not str(sc.get("text") or "").strip():
            continue
        out[str(sc.get("id") or "?")] = _scene_emotion(sc) or ""
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="『엑스의 고백』 표정·스탬프 비트 검사기")
    ap.add_argument("job", help="longform job JSON 경로")
    ap.add_argument("--style-bible", default=None, help="style_bible.json (stamp_beats·emotion_plan 대조)")
    ap.add_argument("--max-run", type=int, default=4, help="같은 표정 연속 경고 기준(기본 4컷)")
    ap.add_argument("--emit-template", default=None, help="컷별 emotion 입력 템플릿 JSON 저장")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    p = Path(a.job)
    if not p.exists():
        print(f"FAIL  파일이 없습니다: {p}", file=sys.stderr)
        return 2
    job = json.loads(p.read_text(encoding="utf-8"))
    if a.emit_template:
        Path(a.emit_template).write_text(json.dumps(emit_template(job), ensure_ascii=False, indent=2), encoding="utf-8")
    bible = None
    if a.style_bible:
        bp = Path(a.style_bible)
        if bp.exists():
            bible = json.loads(bp.read_text(encoding="utf-8"))
        else:
            print(f"WARN  스타일 바이블이 없습니다: {bp}", file=sys.stderr)
    rep = check_job(job, bible, max_run=a.max_run, path=str(p))
    if a.json:
        print(json.dumps(rep.as_dict(), ensure_ascii=False, indent=2))
    else:
        for f in rep.findings:
            print(f"[{f['level']:4}] {f['code']}: {f['message']}")
        c = rep.counts
        print(f"\nverdict={rep.verdict}  (PASS {c['PASS']} · WARN {c['WARN']} · FAIL {c['FAIL']})")
    return 1 if rep.verdict == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
