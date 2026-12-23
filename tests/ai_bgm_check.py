#!/usr/bin/env python3
"""🎵 롱폼 제작실 「AI 생성 BGM」 탭·곡 등록 점검 (v3.12.43).

실행: python3 tests/ai_bgm_check.py   (ffmpeg 불필요 · 순수 파이썬 검사)
  · render/bgm/ai_music/manifest.json — category/source=ai_music · label='AI 생성 BGM' · 파일 존재
  · render/render_shorts.py BGM_TRACKS — 같은 id·파일·'AI 생성 BGM' 라벨로 등록(기본 곡 목록은 그대로)
  · longform.js AI_BGM_OPTIONS — 웹 탭 목록·파일 경로가 manifest 와 1:1, 기본 BGM_OPTIONS 는 그대로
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
    check("manifest 트랙 1곡 이상", len(tracks) >= 1)

    js = (ROOT / "longform.js").read_text(encoding="utf-8")
    # 기본 BGM 목록은 그대로 (브금대통령 3곡 + BGM 없음)
    for legacy in ("the_last_message", "starry_winter_night_3", "singularity", "none"):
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

    # 기존 기본 곡은 그대로 (lucky7 만 2026-12-23 저작권 주장으로 제거)
    for legacy in ("modern_times", "sunrise", "ready_to_eat", "the_last_message",
                   "beautiful_chaos", "singularity", "nice_try", "starry_winter_night_3", "little_steps",
                   "cutie_trombone", "bum_bum"):
        check(f"render_shorts BGM_TRACKS 기본 곡 유지: {legacy}", legacy in RS.BGM_TRACKS)
    check("lucky7 은 BGM_TRACKS 에서 제거됨", "lucky7" not in RS.BGM_TRACKS)
    check("기본 BGM_TRACKS 11곡 수 유지", len([k for k in RS.BGM_TRACKS if not k.startswith("ai_music_")]) == 11)

    # 픽 로직 — 자동 선곡(BGM_MOODS)에 AI 곡이 섞이지 않는다 · 명시 선택은 찾아진다
    pooled = {k for keys in RS.BGM_MOODS.values() for k in keys}
    check("BGM_MOODS 자동 선곡에 AI 곡 없음", not any(k.startswith("ai_music_") for k in pooled))
    check("BGM_MOODS·BGM_TRACKS 에 lucky7 없음", "lucky7" not in pooled and "lucky7" not in RS.BGM_TRACKS)
    picked_lucky = RS.pick_bgm("lucky7", "kr", "긴장감 폭발")
    check("pick_bgm('lucky7') 은 안전한 대체 곡(modern_times)으로 치환",
          bool(picked_lucky) and picked_lucky[0].name == "14-modern-times.mp3",
          str(picked_lucky[0].name if picked_lucky else None))
    for t in tracks:
        picked = RS.pick_bgm(t["id"], "jp", "테스트")
        check(f"pick_bgm('{t['id']}') → AI 파일", bool(picked) and picked[0].name == t["file"])

    print()
    if FAILED:
        print(f"FAILED {len(FAILED)}: {FAILED}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
