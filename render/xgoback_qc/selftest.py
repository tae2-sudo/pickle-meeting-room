#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🧪 render/xgoback_qc 자체 점검 (오프라인 · 표준 라이브러리 + Pillow만).

실행:
  python3 render/xgoback_qc/selftest.py
  python3 render/xgoback_qc/selftest.py --live-vision /path/qc_grid.jpg   # 실제 Gemini Vision 호출까지
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))

import check_emotions as CE       # noqa: E402
import pick_bgm as PB             # noqa: E402
import subtitle_splitter as SS    # noqa: E402
import validate_style_bible as VB  # noqa: E402
import vision_qc_grid as VQ       # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


def codes(rep) -> set[str]:
    return {f["code"] for f in rep.findings if f["level"] in ("WARN", "FAIL")}


def levels(rep) -> dict[str, str]:
    return {f["code"]: f["level"] for f in rep.findings}


def sample_job(emotions=None, stamps=True) -> dict:
    scenes = []
    emos = emotions or ["tired", "despair", "hope", "shock", "panic", "cry", "sweat", "relief"]
    for i in range(8):
        sc = {"id": f"S{i + 1:02d}", "text": f"{i + 1}번째 컷 대사입니다.", "tts_text": f"{i + 1}번째 컷 대사입니다.",
              "speaker": "이나락", "seconds": 3.0}
        if emos[i] is not None:
            sc["emotion"] = emos[i]
        if stamps and i in (1, 3, 5):
            sc["stamps"] = [{"text": f"{i + 1}억 원", "at": 0.15}]
        scenes.append(sc)
    return {"resolution": "720p", "sub_scale": 1.19, "scenes": scenes}


def test_style_bible():
    ex_path = HERE / "style_bible.example.json"
    ex = json.loads(ex_path.read_text(encoding="utf-8"))
    rep = VB.validate(ex, str(ex_path))
    check("style_bible 예시 PASS", rep.verdict == "PASS", f"{rep.verdict} {codes(rep)}")

    # 다크 톤에 comedy/quirky 오프닝 → FAIL
    bad = copy.deepcopy(ex)
    bad["bgm"]["opening_track"] = "ai_music_xgs_03_quirky_twist"
    rep = VB.validate(bad, str(ex_path))
    check("다크 톤 + comedy-quirky → FAIL BGM_MOOD_MISMATCH",
          rep.verdict == "FAIL" and levels(rep).get("BGM_MOOD_MISMATCH") == "FAIL", str(codes(rep)))

    # 삭제된 외부 저작권 곡(브금대통령) → FAIL BGM_BANNED_TRACK
    banned = copy.deepcopy(ex)
    banned["bgm"]["opening_track"] = "the_last_message"
    rep = VB.validate(banned, str(ex_path))
    check("삭제된 외부 곡(브금대통령) → FAIL BGM_BANNED_TRACK",
          rep.verdict == "FAIL" and levels(rep).get("BGM_BANNED_TRACK") == "FAIL", str(codes(rep)))

    # 직전 편과 같은 오프닝 → 가벼운 권고 WARN (FAIL 아님)
    same = copy.deepcopy(ex)
    same["bgm"]["opening_track"] = "ai_music_xgs_03_quirky_twist"
    same["bgm"]["prev_episode_opening_track"] = "ai_music_xgs_03_quirky_twist"
    same["bg_tone"] = "bright_pastel"
    same["bgm"]["mood"] = "comic"
    rep = VB.validate(same, str(ex_path))
    check("직전 편과 같은 오프닝 → WARN BGM_PREV_REPEAT (FAIL 아님)",
          levels(rep).get("BGM_PREV_REPEAT") == "WARN" and rep.verdict != "FAIL", f"{rep.verdict} {levels(rep)}")

    # 기준 이미지 없음 → FAIL
    missing = copy.deepcopy(ex)
    missing["location_refs"]["hall"]["path"] = "no/such/file.png"
    rep = VB.validate(missing, str(ex_path))
    check("기준 이미지 파일 없음 → FAIL LOCATION_REF_MISSING",
          levels(rep).get("LOCATION_REF_MISSING") == "FAIL", str(codes(rep)))

    # 스탬프 0개 → FAIL / 2개 → WARN
    zero = copy.deepcopy(ex)
    zero["stamp_beats"] = []
    rep = VB.validate(zero, str(ex_path))
    check("stamp_beats 0개 → FAIL", levels(rep).get("STAMP_BEATS_EMPTY") == "FAIL", str(codes(rep)))
    two = copy.deepcopy(ex)
    two["stamp_beats"] = ex["stamp_beats"][:2]
    rep = VB.validate(two, str(ex_path))
    check("stamp_beats 2개 → WARN", levels(rep).get("STAMP_BEATS_FEW") == "WARN" and rep.verdict == "WARN", str(levels(rep)))

    # 금지 키워드 없음 → FAIL
    noforb = copy.deepcopy(ex)
    noforb["modern_props"]["forbidden_keywords"] = []
    rep = VB.validate(noforb, str(ex_path))
    check("forbidden_keywords 없음 → FAIL", levels(rep).get("MODERN_PROPS_FORBIDDEN") == "FAIL", str(codes(rep)))

    # bgm 필수 필드 누락 → FAIL
    nobgm = copy.deepcopy(ex)
    del nobgm["bgm"]["mood_match_reason"]
    rep = VB.validate(nobgm, str(ex_path))
    check("bgm.mood_match_reason 누락 → FAIL", levels(rep).get("BGM_FIELD_MISSING") == "FAIL", str(codes(rep)))

    # --strict-prev: 직전 편 반복을 FAIL 로 승격
    rep = VB.validate(same, str(ex_path), strict_prev=True)
    check("--strict-prev 옵션 → BGM_PREV_REPEAT FAIL", levels(rep).get("BGM_PREV_REPEAT") == "FAIL", str(levels(rep)))


def test_pick_bgm():
    pool = PB.load_track_pool()
    check("트랙 풀 AI 27곡 포함 (엑스의 고백 20 + 케이스 404 7)", sum(1 for m in pool.values() if m["source"] == "ai_music") == 27,
          str([m["source"] for m in pool.values()]))
    check("트랙 파일 존재", all(m["exists"] for m in pool.values()),
          str([tid for tid, m in pool.items() if not m["exists"]]))
    # 다크 풀에는 comic 곡이 없어야 한다
    for mood in ("dark", "tense"):
        comic = [i for i in PB.POOLS[mood]["opening"] + PB.POOLS[mood]["ending"] if PB.is_comic_track(i, pool)]
        check(f"{mood} 풀에 comedy/quirky 없음", not comic, str(comic))
    # 직전 편 오프닝 제외
    r1 = PB.pick_bgm("dark_slate", prev_opening="ai_music_case404_calm_underscore", cuts=60, seed=1, pool=pool)
    check("직전 편 오프닝은 랜덤 선택에서 제외", r1["opening_track"] != "ai_music_case404_calm_underscore",
          r1["opening_track"])
    check("pick 결과에 필수 bgm 필드 5개",
          all(k in r1 for k in ("opening_track", "ending_track", "switch_cut",
                                "prev_episode_opening_track", "mood_match_reason")), str(list(r1)))
    check("오프닝 != 엔딩", not PB.same_track(r1["opening_track"], r1["ending_track"], pool),
          f'{r1["opening_track"]} / {r1["ending_track"]}')
    # 랜덤성: 여러 시드에서 오프닝이 한 곡으로 고정되지 않는다
    picks = {PB.pick_bgm("dark_slate", cuts=60, seed=s, pool=pool)["opening_track"] for s in range(12)}
    check("랜덤 추천 다양성(시드 12개 → 오프닝 2곡 이상)", len(picks) >= 2, str(picks))
    # 같은 시드 재현
    a = PB.pick_bgm("night_neon", cuts=55, seed=42, pool=pool)
    b = PB.pick_bgm("night_neon", cuts=55, seed=42, pool=pool)
    check("같은 시드 재현", a == b)


def test_subtitle():
    m = SS.subtitle_metrics("720p", 1.19)
    check("720p sub_scale 1.19 → px 53 · max_w 998", m["px"] == 53 and m["max_w"] == 998, str(m))
    cases_ok = [
        ("견적서엔 대당 십팔만 원이었습니다.", "견적서엔 대당 18만 원이었습니다."),
        ("PC 아흔 대가 일억 팔천이고 주방이 삼천오백만 원입니다.", "PC 90대가 1억 8천이고 주방이 3,500만 원입니다."),
        ("로열티는 매출의 오 퍼센트입니다.", "로열티는 매출의 5%입니다."),
        ("시중보다 삼 할 비쌌습니다.", "시중보다 3할 비쌌습니다."),
        ("마흔여섯에 스물두 해 다닌 회사였습니다.", "46살에 22년 다닌 회사였습니다."),
        ("아홉 달째 통장 잔고는 삼십만 원이었습니다.", "9달째 통장 잔고는 30만 원이었습니다."),
        ("권리금 오천만 원은 영 원이 됐습니다.", "권리금 5,000만 원은 0원이 됐습니다."),
        ("오십 미터 앞에 대형 피시방이 생겼습니다.", "50m 앞에 대형 피시방이 생겼습니다."),
    ]
    for t, s in cases_ok:
        r = SS.compare_tts_sub(t, s)
        check(f"대조 OK: {s[:18]}", r["ok"], str(r["issues"]))
    r = SS.compare_tts_sub("견적서엔 대당 십팔만 원이었습니다.", "견적서엔 대당 28만 원이었습니다.")
    check("숫자 불일치 → NUMBER_MISMATCH", not r["ok"] and r["issues"][0]["code"] == "NUMBER_MISMATCH", str(r["issues"]))
    r = SS.compare_tts_sub("견적서엔 대당 십팔만 원이었습니다.", "견적서엔 대당 십팔만 원이었습니다.")
    check("자막에 한글 숫자 → HANGUL_NUMERAL_IN_SUBTITLE",
          any(i["code"] == "HANGUL_NUMERAL_IN_SUBTITLE" for i in r["issues"]), str(r["issues"]))

    # 1줄 순차 큐 분할
    long_text = "여름엔 전기요금이 사백이십만 원으로 뛰었습니다. 사장님 여기 신작 게임이 안 돌아가는데요?"
    plan = SS.plan_cues(long_text, 5.0, resolution="720p", sub_scale=1.19)
    check("폭 초과 문장 → 순차 1줄 큐 2개 이상", plan["split"] and len(plan["cues"]) >= 2, str(plan["lines"]))
    check("모든 큐 폭 <= max_w", all(c["width"] <= m["max_w"] for c in plan["cues"]),
          str([c["width"] for c in plan["cues"]]))
    check("시간 배분 합 = duration", abs(sum(c["seconds"] for c in plan["cues"]) - 5.0) < 0.01,
          str([c["seconds"] for c in plan["cues"]]))
    check("큐가 순차(겹침 없음)", all(abs(plan["cues"][i]["end"] - plan["cues"][i + 1]["start"]) < 1e-6
                                for i in range(len(plan["cues"]) - 1)))
    # 숫자 + 단위 사이에서 끊지 않는다
    plan2 = SS.plan_cues("여름엔 전기요금이 사백이십만 원으로 뛰었습니다.", 3.0)
    check("숫자 '사백이십만' 과 단위 '원으로' 사이에서 안 끊김",
          not any(l.endswith("사백이십만") for l in plan2["lines"]), str(plan2["lines"]))
    short = SS.plan_cues("짧은 한 줄 자막입니다.", 2.0)
    check("짧은 문장은 분할 안 함", not short["split"] and len(short["cues"]) == 1)

    # job 검사 — 19컷 폭초과(엔진 2줄 19컷)와 같은 기준으로 세는지
    job = {"resolution": "720p", "sub_scale": 1.19, "scenes": [
        {"id": "S01", "text": "견적서엔 대당 18만 원이었습니다.", "tts_text": "견적서엔 대당 십팔만 원이었습니다.", "seconds": 3.5},
        {"id": "S02", "text": "여름엔 전기요금이 420만 원으로 뛰었습니다. 사장님 여기 신작 게임이 안 돌아가는데요?", "tts_text": "여름엔 전기요금이 사백이십만 원으로 뛰었습니다. 사장님 여기 신작 게임이 안 돌아가는데요?", "seconds": 5.0},
    ]}
    rep = SS.check_job(job)
    check("job 검사: 한글숫자·불일치 0, 폭초과 1 → WARN", rep["counts"]["hangul_sub"] == 0
          and rep["counts"]["mismatch"] == 0 and rep["counts"]["overflow"] == 1 and rep["verdict"] == "WARN",
          str(rep["counts"]) + rep["verdict"])


def test_emotions():
    job = sample_job()
    rep = CE.check_job(job)
    check("정상 job(표정 다양·스탬프 3컷) → PASS", rep.verdict == "PASS", f"{rep.verdict} {codes(rep)}")

    # emotion 태그 누락
    no_emo = sample_job(emotions=[None] * 8)
    rep = CE.check_job(no_emo)
    check("emotion 태그 전부 누락 → FAIL EMOTION_MISSING", levels(rep).get("EMOTION_MISSING") == "FAIL", str(codes(rep)))

    # neutral 연속 4컷 → FAIL
    neu = sample_job(emotions=["tired", "neutral", "neutral", "neutral", "neutral", "shock", "panic", "cry"])
    rep = CE.check_job(neu)
    check("neutral 연속 4컷 → FAIL EMOTION_RUN_NEUTRAL", levels(rep).get("EMOTION_RUN_NEUTRAL") == "FAIL", str(levels(rep)))

    # 다른 표정 연속 4컷 → WARN
    rep4 = sample_job(emotions=["tired", "tired", "tired", "tired", "shock", "panic", "cry", "hope"])
    rep = CE.check_job(rep4)
    check("tired 연속 4컷 → WARN EMOTION_RUN_TIRED", levels(rep).get("EMOTION_RUN_TIRED") == "WARN", str(levels(rep)))

    # 스탬프 0개 → FAIL
    nostamp = sample_job(stamps=False)
    rep = CE.check_job(nostamp)
    check("스탬프 0개 → FAIL STAMPS_EMPTY", levels(rep).get("STAMPS_EMPTY") == "FAIL", str(codes(rep)))

    # 스타일 바이블 stamp_beats 컷에 stamps 없음 → FAIL
    bible = {"stamp_beats": [{"cut": "S01", "text": "1억 원"}, {"cut": "S02", "text": "2억 원"}, {"cut": "S03", "text": "3억 원"}]}
    rep = CE.check_job(job, bible)
    check("stamp_beats 컷에 stamps 없음 → FAIL STAMP_BEAT_MISSING",
          levels(rep).get("STAMP_BEAT_MISSING") == "FAIL", str(codes(rep)))


def test_vision_offline():
    # 키 풀 로드 — 키 값은 출력하지 않는다
    try:
        keys = VQ.load_gemini_keys()
        check("키 풀 로드(개수 > 0)", len(keys) > 0 and all(k.get("key") for k in keys), f"{len(keys)}개")
    except Exception as e:  # noqa: BLE001
        check("키 풀 로드", False, str(e))
    # finalize: 누락 항목 보정·overall 보정·desc 보정
    raw = {"summary": "s", "checks": {"bg_tone_match": {"verdict": "FAIL", "score": 10, "evidence": [], "issues": []}},
           "detected_issues": [{"type": "pastel_background", "severity": "high", "cuts": "S03", "issues": ["파스텔 배경"]}]}
    fin = VQ.finalize(raw)
    check("finalize: 5항목 모두 채움", set(fin["checks"]) == set(VQ.CHECK_KEYS))
    check("finalize: overall FAIL 보정", fin["overall_verdict"] == "FAIL")
    check("finalize: detected_issues.desc 보정", fin["detected_issues"][0]["desc"] == "파스텔 배경"
          and fin["detected_issues"][0]["cuts"] == ["S03"])
    # merge: 가장 나쁜 판정
    a = VQ.finalize({"checks": {"bg_tone_match": {"verdict": "PASS", "score": 90},
                                "location_consistency": {"verdict": "WARN", "score": 70},
                                "era_modern_props": {"verdict": "PASS", "score": 90},
                                "expression_diversity": {"verdict": "PASS", "score": 90},
                                "stamp_visual_points": {"verdict": "PASS", "score": 90}},
                      "detected_issues": []})
    b = VQ.finalize({"checks": {"bg_tone_match": {"verdict": "FAIL", "score": 30},
                                "location_consistency": {"verdict": "PASS", "score": 90},
                                "era_modern_props": {"verdict": "FAIL", "score": 40},
                                "expression_diversity": {"verdict": "WARN", "score": 60},
                                "stamp_visual_points": {"verdict": "PASS", "score": 80}},
                      "detected_issues": [{"type": "old_pc", "severity": "high", "cuts": ["S01"], "desc": "x"}]})
    mg = VQ.finalize(VQ.merge_results([a, b]))
    check("merge_results: 항목별 최악 판정·최저 점수",
          mg["checks"]["bg_tone_match"]["verdict"] == "FAIL" and mg["checks"]["bg_tone_match"]["score"] == 30
          and mg["checks"]["location_consistency"]["verdict"] == "WARN" and mg["overall_verdict"] == "FAIL")
    md = VQ.render_markdown({"meta": {"image": "x.jpg", "episode": "EP15", "business_type": "PC방",
                                      "era": "2026 대한민국 현대", "expected_tone": "dark_slate",
                                      "model": "m", "key_slot": "slot", "elapsed_s": 1.0, "image_size": [1, 1]},
                             "result": mg})
    check("Markdown 리포트에 5항목·종합판정 포함", "bg_tone_match" in md and "종합 판정" in md and "FAIL" in md)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live-vision", default=None, help="실제 QC 그리드 이미지로 Gemini Vision 호출까지")
    a = ap.parse_args()
    test_style_bible()
    test_pick_bgm()
    test_subtitle()
    test_emotions()
    test_vision_offline()
    if a.live_vision:
        print("\n[LIVE VISION]", a.live_vision)
        class A:
            pass
        args = A()
        args.episode, args.title, args.business_type = "EP15", "나락PC방", "PC방"
        args.expected_tone, args.era = "dark_slate", "2026 대한민국 현대"
        args.props = ["얇은 블랙 베젤 커브드 게이밍 모니터", "기계식 키보드", "게이밍 의자", "강화유리 LED 본체"]
        args.forbidden = ["구형 PC", "브라운관", "베이지 모니터", "80년대 구멍가게 외관"]
        args.stamp_beats = "S19 4억 8,000만 원, S53 통장 잔고 30만 원, S60 빚 4억 2,400만 원"
        args.grid_layout = ""
        args.tiles, args.model, args.keys = 1, None, None
        rep = VQ.run_vision_qc(Path(a.live_vision), args)
        res = rep["result"]
        meta = rep["meta"]
        print(f"  → model={meta.get('model')} key_slot={meta.get('key_slot')} elapsed={meta.get('elapsed_s')}s "
              f"attempts={meta.get('attempts_n')} overall={res.get('overall_verdict')}")
        print("  → checks: " + ", ".join(f"{k}={v['verdict']}({v.get('score')})" for k, v in res["checks"].items()))
        print("  → issues: " + str(sorted({it.get("type") for it in res["detected_issues"]})))
        check("실제 Vision 호출 5항목 반환", set(res["checks"]) == set(VQ.CHECK_KEYS))
        check("EP15 QC 그리드 → 종합 판정 WARN/FAIL (PASS 아님)",
              res.get("overall_verdict") in ("WARN", "FAIL"), str(res.get("overall_verdict")))
        bad_checks = [k for k in VQ.CHECK_KEYS if res["checks"][k]["verdict"] in ("WARN", "FAIL")]
        check("EP15 QC 그리드 → 5항목 중 2개 이상 문제 검출", len(bad_checks) >= 2, str(bad_checks))
        types = {it.get("type") for it in res["detected_issues"]}
        check("EP15 QC 그리드 → 감지 이슈 2종 이상(파스텔·구형PC·무표정·스탬프 중)",
              len(types & {"pastel_background", "old_pc", "old_exterior", "flat_face", "no_stamp"}) >= 2, str(types))
    print("\n" + ("ALL PASS" if not FAILED else f"FAILED {len(FAILED)}: {FAILED}"))
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
