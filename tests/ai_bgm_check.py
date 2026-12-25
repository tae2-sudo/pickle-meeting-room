#!/usr/bin/env python3
"""🎵 롱폼 제작실 「AI 생성 BGM」 탭·곡 등록 점검 (v3.12.47).

실행: python3 tests/ai_bgm_check.py   (ffmpeg 불필요 · 순수 파이썬 검사)
  · render/bgm/ai_music/manifest.json — category/source=ai_music · label='AI 생성 BGM' · 파일 존재 (36곡 = 엑스의 고백·쇼츠 29 + 케이스 404 7)
  · render/render_shorts.py BGM_TRACKS — 같은 id·파일·'AI 생성 BGM' 라벨로 등록, 외부 저작권 곡 0 · 레거시 키 자동 치환
  · longform.js AI_BGM_OPTIONS — 웹 탭 목록·파일 경로가 manifest 와 1:1, 기본 BGM_OPTIONS 는 AI 곡
  · render/render_longform.py DEFAULT_BGM — AI 곡 + 파일 존재
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RENDER = ROOT / "render"
sys.path.insert(0, str(RENDER))

import render_shorts as RS  # noqa: E402

FAILED: list[str] = []

# 2026-12-24 삭제한 외부 저작권 BGM 키 (브금대통령 11 · lucky7 · 옛 Pixabay 10 · 휴면 외부 파일명)
OLD_EXTERNAL_KEYS = [
    "lucky7", "modern_times", "sunrise", "ready_to_eat", "the_last_message", "beautiful_chaos",
    "singularity", "nice_try", "starry_winter_night_3", "little_steps", "cutie_trombone", "bum_bum",
    "tension_suspense", "suspense_tense", "comedy_cartoon", "comedy_quirky", "emotional_piano",
    "emotional_epic", "trendy_upbeat_pop", "trendy_fashion_house", "calm_white_clouds", "calm_soft_piano",
]
OLD_EXTERNAL_FILES = [
    "14-modern-times.mp3", "16-sunrise.mp3", "17-ready-to-eat.mp3", "18-the-last-message.mp3",
    "19-beautiful-chaos.mp3", "20-singularity.mp3", "31-nice-try.mp3", "32-starry-winter-night-3.mp3",
    "33-little-steps.mp3", "13-lucky7.mp3", "134-cutie-trombone.mp3", "135-bum-bum.mp3",
]
EXPECTED_NEW = 29   # xgb_01~26 + xgs_01~03
EXPECTED_CASE404 = 7


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


def main() -> int:
    aq_dir = RENDER / "bgm" / "ai_music"
    manifest_path = aq_dir / "manifest.json"
    check("manifest.json 존재", manifest_path.exists())
    if not manifest_path.exists():
        print("FAILED:", FAILED)
        return 1
    man = json.loads(manifest_path.read_text(encoding="utf-8"))
    check("manifest category=ai_music", man.get("category") == "ai_music")
    check("manifest source=ai_music", man.get("source") == "ai_music")
    check("manifest label='AI 생성 BGM'", man.get("label") == "AI 생성 BGM")
    tracks = man.get("tracks") or []
    check("manifest 트랙 36곡 (엑스의 고백·쇼츠 29 + 케이스 404 7)", len(tracks) == EXPECTED_NEW + EXPECTED_CASE404, str(len(tracks)))
    new_tracks = [t for t in tracks if t["id"].startswith(("ai_music_xgb_", "ai_music_xgs_"))]
    check("manifest 신규 29곡 존재", len(new_tracks) == EXPECTED_NEW, str(len(new_tracks)))
    for extra in ("ai_music_xgb_18_court_verdict", "ai_music_xgb_19_sudden_twist", "ai_music_xgb_20_silent_burnout",
                  "ai_music_xgb_21_scheme_exposed", "ai_music_xgb_22_ironic_reveal", "ai_music_xgb_23_tone_flip",
                  "ai_music_xgb_24_hollow_aftermath"):
        check(f"manifest 3차 7곡 포함: {extra}", any(t["id"] == extra for t in tracks))
    for extra in ("ai_music_xgb_25_upbeat_montage", "ai_music_xgb_26_ironic_reality_check"):
        check(f"manifest 4차 2곡 포함: {extra}", any(t["id"] == extra for t in tracks))

    js = (ROOT / "longform.js").read_text(encoding="utf-8")
    # 기본 BGM 목록 — AI 생성 곡(Decline Fade 기본 · Dawn Home · Reveal Pulse · 없음)
    for legacy in ("ai_music_xgb_02_decline_fade", "ai_music_xgb_10_dawn_home", "ai_music_xgb_05_reveal_pulse", "none"):
        check(f"기본 BGM_OPTIONS 유지: {legacy}",
              bool(re.search(r"var BGM_OPTIONS = \[[\s\S]*?'" + re.escape(legacy) + r"'[\s\S]*?\];", js)))
    check("BGM 분류 탭 마크업 존재", 'data-bgm-tab="default"' in js and 'data-bgm-tab="ai_music"' in js)
    check("AI 탭 미리듣기·선택 핸들러 존재", "data-bgm-play" in js and "data-bgm-pick" in js and "renderBgmUi" in js)

    ai_block = re.search(r"var AI_BGM_OPTIONS = \[([\s\S]*?)\n  \];", js)
    check("longform.js AI_BGM_OPTIONS 배열", bool(ai_block))
    block = ai_block.group(1) if ai_block else ""
    check("longform.js AI_BGM_OPTIONS 곡 수 = manifest 트랙 수",
          len(re.findall(r"id: 'ai_music_", block)) == len(tracks),
          f"js={len(re.findall(r'id: \'ai_music_', block))} manifest={len(tracks)}")
    check("AI 탭 카운트는 AI_BGM_OPTIONS.length 로 표시", "AI_BGM_OPTIONS.length" in js)

    for t in tracks:
        tid = t["id"]
        fn = t["file"]
        rel = f"ai_music/{fn}"
        check(f"[{tid}] 파일 존재 render/bgm/{rel}", (RENDER / "bgm" / rel).exists())
        check(f"[{tid}] BGM_TRACKS 등록(render/render_shorts.py)", tid in RS.BGM_TRACKS)
        if tid in RS.BGM_TRACKS:
            rfn, rlabel, rstart, rvol = RS.BGM_TRACKS[tid]
            check(f"[{tid}] BGM_TRACKS 파일명 일치", rfn == rel, rfn)
            check(f"[{tid}] BGM_TRACKS 라벨 'AI 생성 BGM'", str(rlabel).startswith("AI 생성 BGM "))
            check(f"[{tid}] BGM_TRACKS 파일 실제 존재", (RS.BGM_DIR / rfn).exists())
            check(f"[{tid}] 시작 오프셋 0초(처음부터 재생)", float(rstart) == 0.0)
        check(f"[{tid}] longform.js AI_BGM_OPTIONS 에 id", f"id: '{tid}'" in block)
        check(f"[{tid}] longform.js file 경로 일치", f"render/bgm/{rel}" in block)
        check(f"[{tid}] longform.js source=ai_music", "source: 'ai_music'" in block)
        if tid in [t2["id"] for t2 in new_tracks]:
            check(f"[{tid}] longform.js 한글 라벨·분위기·추천 구간", "mood:" in block and "use:" in block)

    # 외부 저작권 곡 완전 제거 확인
    for old in OLD_EXTERNAL_KEYS:
        check(f"BGM_TRACKS 에 외부 곡 없음: {old}", old not in RS.BGM_TRACKS)
    for oldf in OLD_EXTERNAL_FILES:
        check(f"render/bgm 에 외부 파일 없음: {oldf}", not (RENDER / "bgm" / oldf).exists())
    check("render/bgm/ 에 external mp3 0개 (ai_music 폴더만)",
          all(p.is_dir() or p.name == "ai_music" for p in (RENDER / "bgm").iterdir()),
          str([p.name for p in (RENDER / "bgm").iterdir() if not p.is_dir()]))
    check("render_shorts BGM_TRACKS 36곡 (신규 29 + 케이스404 7)",
          len(RS.BGM_TRACKS) == EXPECTED_NEW + EXPECTED_CASE404
          and len([k for k in RS.BGM_TRACKS if k.startswith("ai_music_x")]) == EXPECTED_NEW
          and len([k for k in RS.BGM_TRACKS if k.startswith("ai_music_case404_")]) == EXPECTED_CASE404,
          str(len(RS.BGM_TRACKS)))

    # 픽 로직 — BGM_MOODS 는 전부 AI 곡 · 레거시 키는 자동 치환
    pooled = [k for keys in RS.BGM_MOODS.values() for k in keys]
    check("BGM_MOODS 자동 선곡에 AI 곡만", all(k.startswith("ai_music_") and k in RS.BGM_TRACKS for k in pooled),
          str([k for k in pooled if not k.startswith("ai_music_")]))
    check("BGM_MOODS·BGM_TRACKS 에 lucky7 없음", "lucky7" not in pooled and "lucky7" not in RS.BGM_TRACKS)
    picked_lucky = RS.pick_bgm("lucky7", "kr", "긴장감 폭발")
    check("pick_bgm('lucky7') → ai_music_xgs_02_bright_hook.mp3 자동 치환",
          bool(picked_lucky) and picked_lucky[0].name == "xgs_02_bright_hook.mp3",
          str(picked_lucky[0].name if picked_lucky else None))
    expect_alias = {
        "modern_times": "xgb_06_modern_daily.mp3", "sunrise": "xgb_07_aftermath_dawn.mp3",
        "the_last_message": "xgb_02_decline_fade.mp3", "starry_winter_night_3": "xgb_10_dawn_home.mp3",
        "singularity": "xgs_01_news_pulse.mp3", "tension_suspense": "xgb_03_tension_crack.mp3",
        "calm_soft_piano": "xgb_04_calm_recall.mp3", "beautiful_chaos": "xgs_03_quirky_twist.mp3",
        "nice_try": "xgs_03_quirky_twist.mp3", "ready_to_eat": "xgs_02_bright_hook.mp3",
        "little_steps": "xgs_03_quirky_twist.mp3", "cutie_trombone": "xgs_03_quirky_twist.mp3",
        "bum_bum": "xgs_03_quirky_twist.mp3", "trendy_upbeat_pop": "xgs_02_bright_hook.mp3",
        "14-modern-times.mp3": "xgb_06_modern_daily.mp3", "24-comedy-quirky.mp3": "xgs_03_quirky_twist.mp3",
    }
    for old, want_file in expect_alias.items():
        p = RS.pick_bgm(old, "kr", "아무 대본")
        check(f"pick_bgm('{old}') → {want_file}", bool(p) and p[0].name == want_file,
              str(p[0].name if p else None))
    check("pick_bgm('none') → None", RS.pick_bgm("none", "kr", "아무 대본") is None)
    for t in tracks:
        picked = RS.pick_bgm(t["id"], "jp", "테스트")
        check(f"pick_bgm('{t['id']}') → AI 파일", bool(picked) and picked[0].name == t["file"])
    p_bare = RS.pick_bgm("xgb_06_modern_daily", "kr", "x")
    check("pick_bgm('xgb_06_modern_daily') 접두어 없는 키 허용", bool(p_bare) and p_bare[0].name == "xgb_06_modern_daily.mp3")

    # 롱폼 기본 BGM
    lf = (RENDER / "render_longform.py").read_text(encoding="utf-8")
    check("render_longform DEFAULT_BGM = ai_music_xgb_02_decline_fade",
          'DEFAULT_BGM = "ai_music_xgb_02_decline_fade"' in lf)
    check("render_longform DEFAULT_BGM 파일 존재", (RENDER / "bgm" / "ai_music" / "xgb_02_decline_fade.mp3").exists())
    check("render_longform 에 the_last_message 기본값 없음", 'DEFAULT_BGM = "the_last_message"' not in lf)

    print()
    if FAILED:
        print(f"FAILED {len(FAILED)}: {FAILED}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
