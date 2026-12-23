#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""✅ 『엑스의 고백』 스타일 바이블 검증기 (xgoback_qc).

컷 이미지를 만들기 전에 `style_bible.json` 이 형식과 실물(기준 이미지)을 갖췄는지 검사한다.
외부 패키지 없이 표준 라이브러리만으로 돈다.

CLI:
  python3 render/xgoback_qc/validate_style_bible.py path/to/style_bible.json
  python3 render/xgoback_qc/validate_style_bible.py bible.json --base-dir work-ep15 --json
  python3 render/xgoback_qc/validate_style_bible.py bible.json --strict   # WARN 도 exit 1

판정:
  FAIL — 필수 항목 누락 · 기준 이미지 파일 없음 · 스탬프 0개 · 다크 톤에 comedy/quirky 곡 등
  WARN — 스탬프 3개 미만 · 직전 편과 같은 오프닝 곡(권고) · 알 수 없는 트랙 등
  PASS — 통과 (exit 0)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pick_bgm as PB  # noqa: E402

ALLOWED_TONES = ["bright_pastel", "warm_daylight", "dark_slate", "night_neon", "muted_real", "sepia_retro"]
ALLOWED_EMOTIONS = ["hope", "relief", "neutral", "sweat", "shock", "anger", "tired", "despair", "cry",
                    "smirk", "proud", "panic", "awe", "sad", "determined", "confused", "nervous",
                    "happy", "surprised", "resentful"]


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
        if c["FAIL"]:
            return "FAIL"
        if c["WARN"]:
            return "WARN"
        return "PASS"

    def as_dict(self) -> dict:
        return {"file": self.path, "verdict": self.verdict, "counts": self.counts, "findings": self.findings}


def _s(v) -> str:
    return str(v).strip() if v is not None else ""


def _ref_path(entry) -> str:
    if isinstance(entry, dict):
        return _s(entry.get("path"))
    return _s(entry)


def _resolve(p: str, base_dirs: list[Path]) -> Path | None:
    if not p:
        return None
    up = Path(p).expanduser()
    if up.is_absolute():
        return up if up.exists() else None
    for b in base_dirs:
        c = (b / p).expanduser()
        if c.exists():
            return c
    return None


def validate(data: dict, path: str = "", base_dir: str | Path | None = None,
             track_pool: dict | None = None, strict_prev: bool = False) -> Report:
    rep = Report(path)
    pool = track_pool if track_pool is not None else PB.load_track_pool()
    if not isinstance(data, dict):
        rep.add("FAIL", "ROOT_TYPE", "$", "스타일 바이블은 JSON 객체여야 합니다.")
        return rep

    bible_dir = Path(path).resolve().parent if path and Path(path).exists() else Path.cwd()
    base_dirs = [Path(base_dir).expanduser()] if base_dir else []
    base_dirs.append(bible_dir)
    base_dirs.append(Path.cwd())

    # ── episode / title / business_type / era ────────────────────────────────
    ep = _s(data.get("episode"))
    if ep:
        rep.pass_("EPISODE", "episode", f"episode = {ep}")
    else:
        rep.add("FAIL", "MISSING_FIELD", "episode", "episode(예: EP15)가 비어 있습니다.")

    bt = _s(data.get("business_type"))
    if bt:
        rep.pass_("BUSINESS_TYPE", "business_type", f"business_type = {bt}")
    else:
        rep.add("FAIL", "MISSING_FIELD", "business_type", "business_type(업종)이 비어 있습니다.")

    era = _s(data.get("era"))
    if era:
        rep.pass_("ERA", "era", f"era = {era}")
    else:
        rep.add("FAIL", "MISSING_FIELD", "era", "era 가 비어 있습니다. 기본값 '2026 대한민국 현대'.")
    if "현대" not in era and "202" not in era and "199" not in era:
        rep.add("WARN", "ERA_VAGUE", "era", f"era '{era}' 가 현대/연도를 알 수 없게 적혀 있습니다 — 예: '2026 대한민국 현대'.")

    # ── bg_tone ──────────────────────────────────────────────────────────────
    tone = _s(data.get("bg_tone"))
    reason = _s(data.get("bg_tone_reason"))
    if tone in ALLOWED_TONES:
        rep.pass_("BG_TONE", "bg_tone", f"bg_tone = {tone}")
    elif tone:
        rep.add("FAIL", "BG_TONE_ENUM", "bg_tone", f"bg_tone '{tone}' 은(는) 허용 목록이 아닙니다: {', '.join(ALLOWED_TONES)}")
    else:
        rep.add("FAIL", "MISSING_FIELD", "bg_tone", "bg_tone 이 비어 있습니다 (고정 베이지 금지 — 업종·감정선에 맞게 선택).")

    if len(reason) >= 5:
        rep.pass_("BG_TONE_REASON", "bg_tone_reason", "bg_tone 업종·이야기 근거 있음")
    else:
        rep.add("FAIL", "BG_TONE_REASON", "bg_tone_reason", "bg_tone_reason 이 없거나 너무 짧습니다 — 업종 특성·시간대·감정선 근거를 적으세요.")

    if tone == "bright_pastel" and bt and any(k in bt.lower() for k in ("pc방", "pc_bang", "pcbang", "폐업", "추락", "빚")):
        rep.add("WARN", "BG_TONE_SUSPECT", "bg_tone",
                f"'{bt}' 업종/이야기에 bright_pastel(파스텔 베이지)은 부적합해 보입니다 — 다크 슬레이트 등으로 근거를 다시 확인하세요.")

    # ── location_refs ────────────────────────────────────────────────────────
    refs = data.get("location_refs")
    if not isinstance(refs, dict) or not refs:
        rep.add("FAIL", "LOCATION_REFS", "location_refs", "location_refs 가 비어 있습니다 — 주요 공간(예: hall, counter, exterior) 기준 이미지가 필요합니다.")
    else:
        ok_n = 0
        for name, entry in refs.items():
            p = _ref_path(entry)
            if not p:
                rep.add("FAIL", "LOCATION_REF_PATH", f"location_refs.{name}", f"'{name}' 공간의 path 가 비어 있습니다.")
                continue
            found = _resolve(p, base_dirs)
            if found is None:
                rep.add("FAIL", "LOCATION_REF_MISSING", f"location_refs.{name}",
                        f"'{name}' 기준 이미지 파일이 없습니다: {p}", {"searched": [str(b) for b in base_dirs]})
            else:
                ok_n += 1
                rep.pass_("LOCATION_REF_OK", f"location_refs.{name}", f"'{name}' 기준 이미지 확인: {found}")
        if refs and ok_n == 0:
            rep.add("FAIL", "LOCATION_REFS_ALL_MISSING", "location_refs", "기준 이미지가 하나도 실제로 존재하지 않습니다.")

    # ── modern_props ─────────────────────────────────────────────────────────
    mp = data.get("modern_props")
    if not isinstance(mp, dict):
        rep.add("FAIL", "MODERN_PROPS", "modern_props", "modern_props 객체(checklist·forbidden_keywords)가 없습니다.")
    else:
        chk = mp.get("checklist")
        forb = mp.get("forbidden_keywords")
        if not isinstance(chk, list) or len(chk) == 0:
            rep.add("FAIL", "MODERN_PROPS_CHECKLIST", "modern_props.checklist", "현대 사양 체크리스트가 비어 있습니다 (최소 3개 권장).")
        elif len(chk) < 3:
            rep.add("WARN", "MODERN_PROPS_CHECKLIST_SHORT", "modern_props.checklist",
                    f"현대 사양 체크리스트가 {len(chk)}개뿐입니다 — 최소 3개 권장.")
        else:
            rep.pass_("MODERN_PROPS_CHECKLIST", "modern_props.checklist", f"현대 사양 체크리스트 {len(chk)}개")
        if not isinstance(forb, list) or len(forb) == 0:
            rep.add("FAIL", "MODERN_PROPS_FORBIDDEN", "modern_props.forbidden_keywords",
                    "구형/고물 묘사 금지 키워드가 비어 있습니다 (예: 구형 PC, 브라운관, 베이지 모니터, 80년대).")
        else:
            rep.pass_("MODERN_PROPS_FORBIDDEN", "modern_props.forbidden_keywords", f"금지 키워드 {len(forb)}개")
            # 체크리스트 자체에 금지 키워드가 그대로 들어가 있으면 오타·혼동
            low_chk = " ".join(str(x).lower() for x in chk if isinstance(x, str))
            for kw in forb:
                k = _s(kw).lower()
                if k and k in low_chk:
                    rep.add("WARN", "MODERN_PROPS_CONFLICT", "modern_props",
                            f"금지 키워드 '{kw}' 가 체크리스트에도 들어 있습니다 — 긍정 사양만 적으세요.")

    # ── stamp_beats ──────────────────────────────────────────────────────────
    beats = data.get("stamp_beats")
    if not isinstance(beats, list):
        rep.add("FAIL", "STAMP_BEATS", "stamp_beats", "stamp_beats 배열이 없습니다 — 핵심 충격 지점 스탬프 최소 3개 필요.")
    else:
        valid_beats = 0
        bad = []
        for i, b in enumerate(beats):
            if not isinstance(b, dict) or not _s(b.get("cut")) or not _s(b.get("text")):
                bad.append(i)
            else:
                valid_beats += 1
        if bad:
            rep.add("FAIL", "STAMP_BEAT_ITEM", "stamp_beats", f"stamp_beats[{bad}] 항목에 cut·text 가 비어 있습니다.")
        if len(beats) == 0:
            rep.add("FAIL", "STAMP_BEATS_EMPTY", "stamp_beats", "핵심 스탬프가 0개입니다 — 최소 3개 지정하세요.")
        elif len(beats) < 3:
            rep.add("WARN", "STAMP_BEATS_FEW", "stamp_beats", f"핵심 스탬프가 {len(beats)}개뿐입니다 — 최소 3개 권장.")
        else:
            rep.pass_("STAMP_BEATS", "stamp_beats", f"핵심 스탬프 {valid_beats}개")

    # ── emotion_plan (선택) ──────────────────────────────────────────────────
    eplan = data.get("emotion_plan")
    if eplan is not None:
        if not isinstance(eplan, dict):
            rep.add("WARN", "EMOTION_PLAN_TYPE", "emotion_plan", "emotion_plan 은 {컷: emotion} 객체여야 합니다.")
        else:
            bad_e = {k: v for k, v in eplan.items() if v not in ALLOWED_EMOTIONS}
            if bad_e:
                rep.add("WARN", "EMOTION_UNKNOWN", "emotion_plan", f"허용되지 않은 emotion 태그: {bad_e}")
            else:
                rep.pass_("EMOTION_PLAN", "emotion_plan", f"emotion_plan {len(eplan)}컷")

    # ── subtitle (선택) ──────────────────────────────────────────────────────
    sub = data.get("subtitle")
    if isinstance(sub, dict):
        ml = sub.get("max_lines")
        if ml is not None and ml != 1:
            rep.add("FAIL", "SUBTITLE_MAX_LINES", "subtitle.max_lines", "자막은 동시 2줄이 아닌 순차 1줄 큐여야 합니다(max_lines=1).")
        else:
            rep.pass_("SUBTITLE", "subtitle", "자막 1줄 큐 설정")

    # ── bgm ──────────────────────────────────────────────────────────────────
    _validate_bgm(data, rep, pool, strict_prev)

    return rep


def _is_dark_tone(tone: str, mood: str) -> bool:
    return tone in PB.DARK_TONES or mood in ("dark", "tense")


def _validate_bgm(data: dict, rep: Report, pool: dict, strict_prev: bool):
    bgm = data.get("bgm")
    if not isinstance(bgm, dict):
        rep.add("FAIL", "BGM_MISSING", "bgm", "bgm 섹션(opening_track·ending_track·switch_cut·prev_episode_opening_track·mood_match_reason)이 없습니다.")
        return
    tone = _s(data.get("bg_tone"))
    mood = _s(bgm.get("mood")) or PB.suggest_mood(tone)
    opening = _s(bgm.get("opening_track"))
    ending = _s(bgm.get("ending_track"))
    switch_cut = bgm.get("switch_cut")
    prev = _s(bgm.get("prev_episode_opening_track"))
    reason = _s(bgm.get("mood_match_reason"))

    for key, val in (("opening_track", opening), ("ending_track", ending), ("mood_match_reason", reason)):
        if not val:
            rep.add("FAIL", "BGM_FIELD_MISSING", f"bgm.{key}", f"bgm.{key} 가 비어 있습니다.")
        elif key == "mood_match_reason" and len(val) < 5:
            rep.add("FAIL", "BGM_REASON_SHORT", "bgm.mood_match_reason", "mood_match_reason 이 너무 짧습니다 — 분위기에 맞춘 이유를 적으세요.")
        elif key != "mood_match_reason":
            rep.pass_(f"BGM_{key.upper()}", f"bgm.{key}", f"bgm.{key} = {val}")

    # switch_cut
    if switch_cut in (None, "", [], {}):
        rep.add("FAIL", "BGM_SWITCH_CUT", "bgm.switch_cut", "bgm.switch_cut 이 비어 있습니다 (예: \"S53\").")
    else:
        sc_ok = True
        if isinstance(switch_cut, str):
            sc_ok = bool(switch_cut.strip())
        elif isinstance(switch_cut, int):
            sc_ok = switch_cut >= 1
        elif isinstance(switch_cut, dict):
            sc_ok = bool(_s(switch_cut.get("cut")))
        if sc_ok:
            rep.pass_("BGM_SWITCH_CUT", "bgm.switch_cut", f"bgm.switch_cut = {switch_cut}")
        else:
            rep.add("FAIL", "BGM_SWITCH_CUT", "bgm.switch_cut", "bgm.switch_cut 형식이 올바르지 않습니다 (예: \"S53\").")

    # prev_episode_opening_track — 첫 편이면 빈 문자열 허용
    ep = _s(data.get("episode")).upper()
    if not prev:
        if ep in ("EP01", "EP1", ""):
            rep.pass_("BGM_PREV", "bgm.prev_episode_opening_track", "첫 편 — 직전 편 트랙 없음")
        else:
            rep.add("WARN", "BGM_PREV_EMPTY", "bgm.prev_episode_opening_track",
                    "prev_episode_opening_track 이 비어 있습니다 — 직전 편 오프닝 곡을 적어야 같은 곡 반복을 피합니다.")
    else:
        rep.pass_("BGM_PREV", "bgm.prev_episode_opening_track", f"직전 편 오프닝 = {prev}")

    # 트랙 분류
    for key, tr in (("opening_track", opening), ("ending_track", ending)):
        if not tr:
            continue
        if PB.is_banned_track(tr):
            rep.add("FAIL", "BGM_BANNED_TRACK", f"bgm.{key}",
                    f"'{tr}' 은(는) Content ID 저작권 주장으로 사용 중지된 곡입니다 — pick_bgm.py 로 다른 곡을 골라 교체하세요.")
            continue
        cls = PB.classify_track(tr, pool)
        if not cls["known"]:
            rep.add("WARN", "BGM_TRACK_UNKNOWN", f"bgm.{key}",
                    f"'{tr}' 를 트랙 풀에서 찾지 못했습니다 — 파일명/ id 를 확인하세요. (pick_bgm.py --list)")
            continue
        fam = cls["family"]
        comic = PB.is_comic_track(tr, pool)
        # 다크/현실 추락 톤 + comedy/quirky → FAIL
        if _is_dark_tone(tone, mood) and comic:
            rep.add("FAIL", "BGM_MOOD_MISMATCH", f"bgm.{key}",
                    f"다크/현실 추락 톤({tone}·mood={mood})에 comedy/quirky 계열 '{tr}' 은(는) 분위기 불일치입니다. "
                    f"pick_bgm.py 로 '{mood if mood in PB.POOLS else 'dark'}' 풀에서 골라 다시 넣으세요.")
        elif mood in ("comic", "bright") and fam == "tense" and cls["source"] != "legacy":
            rep.add("WARN", "BGM_MOOD_SOFT", f"bgm.{key}",
                    f"밝은/코믹 분위기(mood={mood})에 긴장·다크 곡 '{tr}' 은(는) 어울리지 않을 수 있습니다.")
        else:
            rep.pass_(f"BGM_{key.upper()}_MOOD", f"bgm.{key}", f"'{tr}' → {fam} / mood {mood}")

    # 직전 편과 동일 오프닝 → 가볍게 권고(WARN)
    if opening and prev and PB.same_track(opening, prev, pool):
        lvl = "FAIL" if strict_prev else "WARN"
        rep.add(lvl, "BGM_PREV_REPEAT", "bgm.opening_track",
                f"직전 편과 같은 오프닝 곡입니다: '{opening}' — pick_bgm.py 로 같은 분위기 풀의 다른 곡을 골라 보세요.")
    elif opening and prev:
        rep.pass_("BGM_PREV_DIFF", "bgm.opening_track", "직전 편과 다른 오프닝 곡")

    # 오프닝·엔딩 같은 곡 → 가벼운 권고
    if opening and ending and PB.same_track(opening, ending, pool):
        rep.add("WARN", "BGM_OPEN_CLOSE_SAME", "bgm.ending_track",
                f"오프닝과 엔딩이 같은 곡입니다: '{opening}' — 엔딩용 여운 곡을 따로 고르는 걸 권장합니다.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="『엑스의 고백』 스타일 바이블 검증기")
    ap.add_argument("bible", help="style_bible.json 경로")
    ap.add_argument("--base-dir", default=None, help="location_refs 상대경로 기준 폴더(기본: 바이블 파일 폴더)")
    ap.add_argument("--strict", action="store_true", help="WARN 도 exit 1로 처리")
    ap.add_argument("--strict-prev", action="store_true", help="직전 편과 같은 오프닝 곡을 FAIL 로 승격")
    ap.add_argument("--json", action="store_true", help="JSON 으로 결과 출력")
    a = ap.parse_args(argv)

    p = Path(a.bible)
    if not p.exists():
        print(f"FAIL  파일이 없습니다: {p}", file=sys.stderr)
        return 2
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"FAIL  JSON 파싱 실패: {e}", file=sys.stderr)
        return 2

    rep = validate(data, str(p), base_dir=a.base_dir, strict_prev=a.strict_prev)
    if a.json:
        print(json.dumps(rep.as_dict(), ensure_ascii=False, indent=2))
    else:
        for f in rep.findings:
            extra = ""
            if f["code"] == "LOCATION_REF_MISSING" and f.get("detail"):
                extra = f"  (찾은 곳: {f['detail'].get('searched')})"
            print(f"[{f['level']:4}] {f['field']}: {f['message']}{extra}")
        c = rep.counts
        print(f"\nverdict={rep.verdict}  (PASS {c['PASS']} · WARN {c['WARN']} · FAIL {c['FAIL']})")
    if rep.verdict == "FAIL":
        return 1
    if rep.verdict == "WARN" and (a.strict or a.strict_prev):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
