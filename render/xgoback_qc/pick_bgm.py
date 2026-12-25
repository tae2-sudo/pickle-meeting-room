#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🎵 『엑스의 고백』 BGM 분위기 풀 — 랜덤 추천 헬퍼 (xgoback_qc).

태희님 지시(2026-12-22): "BGM은 니들이 선택하는 거야. 분위기에 맞게."
  · 특정 1곡을 고정/강제하지 않는다.
  · 이야기 분위기(tone/mood)에 맞는 후보 풀에서 **랜덤하게** 오프닝·엔딩·전환 곡을 고른다.
  · 직전 편과 같은 오프닝 곡은 후보에서 먼저 제외한다(풀이 1곡뿐일 때만 허용).
  · 곡 목록의 원본은 `render/bgm/ai_music/manifest.json` — 2026-12-24 외부 저작권 BGM 전면 삭제 후
    AI 생성 오리지널 36곡(『엑스의 고백』 전용 29곡 + 케이스 404 7곡)만 추천한다.

CLI:
  python3 render/xgoback_qc/pick_bgm.py --tone dark_slate --prev-opening 24-comedy-quirky.mp3
  python3 render/xgoback_qc/pick_bgm.py --tone night_neon --mood tense --cuts 60 --json
  python3 render/xgoback_qc/pick_bgm.py --list

stdout 은 JSON 한 덩어리 — style_bible.json 의 `bgm` 섹션에 그대로 붙여 넣게 나온다.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
BGM_DIR = REPO / "render" / "bgm"
AI_MANIFEST = BGM_DIR / "ai_music" / "manifest.json"

# bg_tone → 기본 mood
TONE_TO_MOOD = {
    "dark_slate": "dark",
    "night_neon": "tense",
    "muted_real": "dark",
    "warm_daylight": "emotional",
    "bright_pastel": "bright",
    "sepia_retro": "emotional",
}

# 다크·현실 추락 톤 — comedy/quirky 계열 곡은 여기서 쓰면 FAIL (validate_style_bible.py)
DARK_TONES = ("dark_slate", "night_neon", "muted_real")
COMIC_FAMILIES = ("comic", "quirk")

# 2026-12-24: 외부 저작권 BGM 90곡(브금대통령 11 · YouTube Audio Library 39 · CC0 40)을 태블릿·저장소에서
#   전부 삭제했다(태쁘님 승인 · Content ID 0% AI BGM 29곡으로 전면 교체). 아래 옛 키·파일명은 style_bible 에
#   남아 있으면 FAIL 로 막는다 — pick_bgm.py 로 AI 곡을 골라 교체할 것.
#   (lucky7 은 2026-12-23 Content ID 저작권 주장 EP11·EP12 로 먼저 제외됐던 곡)
BANNED_TRACKS = (
    # lucky7
    "lucky7", "13-lucky7", "lucky 7",
    # 브금대통령 11곡
    "modern_times", "14-modern-times", "sunrise", "16-sunrise", "ready_to_eat", "17-ready-to-eat",
    "the_last_message", "18-the-last-message", "beautiful_chaos", "19-beautiful-chaos",
    "singularity", "20-singularity", "nice_try", "31-nice-try",
    "starry_winter_night_3", "32-starry-winter-night-3", "little_steps", "33-little-steps",
    "cutie_trombone", "134-cutie-trombone", "bum_bum", "135-bum-bum",
    # 옛 Pixabay 10곡
    "tension_suspense", "21-tension-suspense", "suspense_tense", "22-suspense-tense",
    "comedy_cartoon", "23-comedy-cartoon", "comedy_quirky", "24-comedy-quirky",
    "emotional_piano", "25-emotional-piano", "emotional_epic", "26-emotional-epic",
    "trendy_upbeat_pop", "27-trendy-upbeat-pop", "trendy_fashion_house", "28-trendy-fashion-house",
    "calm_white_clouds", "29-calm-white-clouds", "calm_soft_piano", "30-calm-soft-piano",
)
# BANNED_TRACKS 는 짧은 키라 부분 일치(`b in k`)로도 잡지만, 새 AI 곡 이름에 우연히 겹치지 않도록
# 아래 AI 곡 id 와는 겹침이 없는지 selftest 에서 확인한다.

# 2026-12-24 — 외부 저작권(브금대통령) 트랙 9곡을 저장소에서 삭제했다. 추천 풀은 AI 생성 곡(manifest)만 쓴다.
LEGACY_TRACKS = {}

# 태블릿 옛 폴더에만 남아 있는 트랙(2026-12-01 저장소에서 제거됨) — 인식/분류용.
# 랜덤 추천 풀에는 넣지 않는다(저장소에 파일이 없어 재현이 안 됨).
TABLET_ONLY_TRACKS = {
    "21-tension-suspense.mp3": {"family": "tense", "tags": ["tense", "suspense"]},
    "22-suspense-tense.mp3": {"family": "tense", "tags": ["tense", "suspense"]},
    "23-comedy-cartoon.mp3": {"family": "comic", "tags": ["comic", "cartoon"]},
    "24-comedy-quirky.mp3": {"family": "comic", "tags": ["comic", "quirk"]},
    "25-emotional-piano.mp3": {"family": "emotional", "tags": ["emotional"]},
    "26-emotional-epic.mp3": {"family": "emotional", "tags": ["emotional", "tense"]},
    "27-trendy-upbeat-pop.mp3": {"family": "bright", "tags": ["bright", "upbeat"]},
    "28-trendy-fashion-house.mp3": {"family": "bright", "tags": ["bright", "upbeat"]},
    "29-calm-white-clouds.mp3": {"family": "calm", "tags": ["calm"]},
    "30-calm-soft-piano.mp3": {"family": "calm", "tags": ["calm"]},
}

# AI 생성 BGM(7곡)의 성격 — manifest.json 의 note/mood 를 요약한 태그
AI_TRACK_TAGS = {
    # 『엑스의 고백』 전용 29곡 (2026-12-24 · 12-26 xgb_25~26 추가) — manifest 의 family/slot 이 있으면 그 값을 우선한다
    "ai_music_xgb_01_bright_open": {"family": "bright", "tags": ["bright", "hope", "opening"]},
    "ai_music_xgb_02_decline_fade": {"family": "calm", "tags": ["calm", "dark", "piano", "opening", "ending"]},
    "ai_music_xgb_03_tension_crack": {"family": "tense", "tags": ["tense", "suspense", "opening", "switch"]},
    "ai_music_xgb_04_calm_recall": {"family": "emotional", "tags": ["emotional", "calm", "piano", "ending"]},
    "ai_music_xgb_05_reveal_pulse": {"family": "tense", "tags": ["tense", "pulse", "switch"]},
    "ai_music_xgb_06_modern_daily": {"family": "calm", "tags": ["calm", "bright", "daily", "opening"]},
    "ai_music_xgb_07_aftermath_dawn": {"family": "emotional", "tags": ["emotional", "hope", "ending"]},
    "ai_music_xgb_08_dark_betrayal": {"family": "tense", "tags": ["tense", "dark", "betrayal", "opening"]},
    "ai_music_xgb_09_hollow_ruin": {"family": "calm", "tags": ["calm", "dark", "empty", "ending"]},
    "ai_music_xgb_10_dawn_home": {"family": "emotional", "tags": ["emotional", "calm", "dawn", "ending"]},
    "ai_music_xgb_11_contract_trap": {"family": "tense", "tags": ["tense", "dark", "opening"]},
    "ai_music_xgb_12_night_office": {"family": "calm", "tags": ["calm", "night", "opening"]},
    "ai_music_xgb_13_empty_store": {"family": "calm", "tags": ["calm", "empty", "ending"]},
    "ai_music_xgb_14_rumor_whisper": {"family": "tense", "tags": ["tense", "suspense", "opening"]},
    "ai_music_xgb_15_debt_call": {"family": "tense", "tags": ["tense", "dark", "switch"]},
    "ai_music_xgb_16_fake_friend": {"family": "emotional", "tags": ["emotional", "bitter", "opening"]},
    "ai_music_xgb_17_rainy_window": {"family": "calm", "tags": ["calm", "rain", "ending"]},
    "ai_music_xgb_18_court_verdict": {"family": "tense", "tags": ["tense", "court", "verdict", "switch"]},
    "ai_music_xgb_19_sudden_twist": {"family": "tense", "tags": ["tense", "twist", "reveal", "switch"]},
    "ai_music_xgb_20_silent_burnout": {"family": "calm", "tags": ["calm", "burnout", "empty", "ending"]},
    "ai_music_xgb_21_scheme_exposed": {"family": "tense", "tags": ["tense", "scheme", "expose", "opening"]},
    "ai_music_xgb_22_ironic_reveal": {"family": "emotional", "tags": ["emotional", "ironic", "bitter", "switch"]},
    "ai_music_xgb_23_tone_flip": {"family": "tense", "tags": ["tense", "tone", "switch"]},
    "ai_music_xgb_24_hollow_aftermath": {"family": "emotional", "tags": ["emotional", "hollow", "ending"]},
    "ai_music_xgb_25_upbeat_montage": {"family": "bright", "tags": ["bright", "upbeat", "montage", "opening"]},
    "ai_music_xgb_26_ironic_reality_check": {"family": "dry_ironic", "tags": ["dry_ironic", "ironic", "bitter", "mid"]},
    "ai_music_xgs_01_news_pulse": {"family": "tense", "tags": ["tense", "news", "shorts"]},
    "ai_music_xgs_02_bright_hook": {"family": "bright", "tags": ["bright", "upbeat", "shorts"]},
    "ai_music_xgs_03_quirky_twist": {"family": "comic", "tags": ["comic", "quirk", "shorts"]},
    "ai_music_case404_epic_suspense": {"family": "tense", "tags": ["tense", "mystery", "dark"]},
    "ai_music_case404_trailer_choir": {"family": "tense", "tags": ["tense", "dark", "opening"]},
    "ai_music_case404_calm_underscore": {"family": "calm", "tags": ["calm", "dark", "underscore", "narration"]},
    "ai_music_case404_tension_riser": {"family": "tense", "tags": ["tense", "build", "switch"]},
    "ai_music_case404_dark_eerie": {"family": "tense", "tags": ["tense", "dark", "eerie"]},
    "ai_music_case404_plot_twist": {"family": "tense", "tags": ["tense", "twist", "switch"]},
    "ai_music_case404_ending_piano": {"family": "emotional", "tags": ["emotional", "ending", "calm"]},
}

# 분위기(mood) → 후보 풀. 모든 id 는 `load_track_pool()` 의 id 로 맞춘다.
#   2026-12-24: 외부 저작권 BGM 삭제 → AI 생성 오리지널 곡(『엑스의 고백』 29곡 + 케이스 404 7곡)만.
#   opening: 본편 오프닝~전반부 지속 곡
#   ending : 후반 반전·마무리~엔딩 곡 (switch_cut 이후)
#   switch : switch_cut 직전 빌드업/반전에 얹을 수 있는 짧은 큐(선택)
POOLS = {
    "dark": {
        "opening": [
            "ai_music_case404_calm_underscore", "ai_music_xgb_02_decline_fade",
            "ai_music_xgb_08_dark_betrayal", "ai_music_xgb_13_empty_store",
            "ai_music_xgb_17_rainy_window", "ai_music_xgb_09_hollow_ruin",
            "ai_music_xgb_04_calm_recall", "ai_music_case404_dark_eerie",
            "ai_music_xgb_18_court_verdict", "ai_music_xgb_20_silent_burnout",
            "ai_music_xgb_26_ironic_reality_check",
        ],
        "ending": [
            "ai_music_case404_ending_piano", "ai_music_xgb_04_calm_recall",
            "ai_music_xgb_10_dawn_home", "ai_music_xgb_07_aftermath_dawn",
            "ai_music_xgb_09_hollow_ruin", "ai_music_xgb_13_empty_store",
            "ai_music_xgb_24_hollow_aftermath", "ai_music_xgb_20_silent_burnout",
        ],
        "switch": [
            "ai_music_xgb_05_reveal_pulse", "ai_music_xgb_03_tension_crack",
            "ai_music_case404_tension_riser", "ai_music_case404_plot_twist",
            "ai_music_xgb_19_sudden_twist", "ai_music_xgb_23_tone_flip",
        ],
    },
    "tense": {
        "opening": [
            "ai_music_case404_dark_eerie", "ai_music_case404_epic_suspense",
            "ai_music_case404_trailer_choir", "ai_music_xgb_03_tension_crack",
            "ai_music_xgb_11_contract_trap", "ai_music_xgb_14_rumor_whisper",
            "ai_music_xgb_15_debt_call", "ai_music_case404_calm_underscore",
            "ai_music_xgb_08_dark_betrayal", "ai_music_xgb_18_court_verdict",
            "ai_music_xgb_21_scheme_exposed", "ai_music_xgb_23_tone_flip",
        ],
        "ending": [
            "ai_music_case404_ending_piano", "ai_music_xgb_02_decline_fade",
            "ai_music_xgb_10_dawn_home", "ai_music_xgb_07_aftermath_dawn",
            "ai_music_xgb_24_hollow_aftermath", "ai_music_xgb_20_silent_burnout",
        ],
        "switch": [
            "ai_music_case404_tension_riser", "ai_music_case404_plot_twist",
            "ai_music_xgb_05_reveal_pulse", "ai_music_xgb_03_tension_crack",
            "ai_music_xgb_19_sudden_twist", "ai_music_xgb_23_tone_flip",
            "ai_music_xgb_21_scheme_exposed", "ai_music_xgb_22_ironic_reveal",
        ],
    },
    "emotional": {
        "opening": [
            "ai_music_case404_calm_underscore", "ai_music_xgb_04_calm_recall",
            "ai_music_xgb_16_fake_friend", "ai_music_xgb_02_decline_fade",
            "ai_music_xgb_10_dawn_home", "ai_music_xgb_07_aftermath_dawn",
            "ai_music_xgb_20_silent_burnout", "ai_music_xgb_22_ironic_reveal",
            "ai_music_xgb_26_ironic_reality_check",
        ],
        "ending": [
            "ai_music_case404_ending_piano", "ai_music_xgb_07_aftermath_dawn",
            "ai_music_xgb_10_dawn_home", "ai_music_xgb_04_calm_recall",
            "ai_music_xgb_24_hollow_aftermath", "ai_music_xgb_20_silent_burnout",
        ],
        "switch": [
            "ai_music_case404_tension_riser", "ai_music_case404_plot_twist",
            "ai_music_xgb_05_reveal_pulse",
            "ai_music_xgb_19_sudden_twist", "ai_music_xgb_22_ironic_reveal",
        ],
    },
    "comic": {
        "opening": ["ai_music_xgs_03_quirky_twist", "ai_music_xgs_02_bright_hook"],
        "ending": [
            "ai_music_xgs_02_bright_hook", "ai_music_xgb_07_aftermath_dawn",
            "ai_music_xgb_10_dawn_home", "ai_music_case404_ending_piano",
        ],
        "switch": ["ai_music_case404_plot_twist", "ai_music_xgs_03_quirky_twist"],
    },
    "bright": {
        "opening": [
            "ai_music_xgb_01_bright_open", "ai_music_xgb_06_modern_daily",
            "ai_music_xgs_02_bright_hook", "ai_music_xgb_25_upbeat_montage",
        ],
        "ending": [
            "ai_music_xgb_07_aftermath_dawn", "ai_music_xgb_10_dawn_home",
            "ai_music_xgb_01_bright_open", "ai_music_case404_ending_piano",
        ],
        "switch": ["ai_music_xgb_05_reveal_pulse", "ai_music_case404_tension_riser"],
    },
    "calm": {
        "opening": [
            "ai_music_case404_calm_underscore", "ai_music_xgb_04_calm_recall",
            "ai_music_xgb_06_modern_daily", "ai_music_xgb_12_night_office",
            "ai_music_xgb_17_rainy_window", "ai_music_xgb_13_empty_store",
            "ai_music_xgb_20_silent_burnout",
        ],
        "ending": [
            "ai_music_case404_ending_piano", "ai_music_xgb_02_decline_fade",
            "ai_music_xgb_10_dawn_home", "ai_music_xgb_07_aftermath_dawn",
            "ai_music_xgb_24_hollow_aftermath", "ai_music_xgb_20_silent_burnout",
        ],
        "switch": ["ai_music_case404_plot_twist", "ai_music_xgb_05_reveal_pulse"],
    },
}

MOOD_REASONS = {
    "dark": "현실 추락·폐업·빚처럼 무거운 결말의 썰 — AI 생성 잔잔한 피아노·앰비언스로 시작해 엔딩 피아노로 여운을 남깁니다.",
    "tense": "미스터리·긴장·반전 중심의 사연 — AI 생성 서스펜스·펄스로 시작해 반전 큐와 엔딩 피아노로 닫습니다.",
    "emotional": "상실·그리움·따뜻한 여운이 중심인 사연 — AI 생성 잔잔한 피아노·야간 발라드 곡으로 감정선을 따라갑니다.",
    "comic": "어이없는 실수·웃긴 에피소드가 중심 — AI 생성 코믹·경쾌한 곡으로 시작해 밝은 마무리 곡으로 닫습니다.",
    "bright": "트렌디·경쾌한 분위기의 사연 — AI 생성 밝고 리듬감 있는 곡으로 시작해 산뜻하게 마무리합니다.",
    "calm": "담담한 일상·잔잔한 회고 — AI 생성 차분한 언더스코어로 시작해 포근한 마무리 곡으로 닫습니다.",
}


# ── 트랙 정규화·분류 ────────────────────────────────────────────────────────
def is_banned_track(track: str) -> bool:
    """Content ID 저작권 주장으로 사용 중지된 트랙인가(파일명·id·부분 표기 모두)."""
    k = _norm_track(track)
    return bool(k) and any(k == b or b in k for b in BANNED_TRACKS)


def _norm_track(track: str) -> str:
    """'24-comedy-quirky.mp3' · 'ai_music/case404_dark_eerie_bgm.mp3' → 비교용 소문자 토큰."""
    t = str(track or "").strip().lower()
    t = t.replace("\\", "/").split("/")[-1]
    t = re.sub(r"\.(mp3|wav|m4a|ogg)$", "", t)
    return t


def _canonical_id(track: str, pool: dict) -> str | None:
    """주어진 트랙 표기(파일명·id·부분 이름)를 트랙 풀의 id 로 맞춘다."""
    raw = str(track or "").strip()
    if not raw:
        return None
    if raw in pool:
        return raw
    low = raw.lower()
    if low in pool:
        return low
    key = _norm_track(raw)
    # 직접 매칭: id / file stem / 파일명
    for tid, meta in pool.items():
        cands = {tid.lower(), _norm_track(meta.get("file", "")), _norm_track(tid)}
        stem = _norm_track(tid)
        for pre in ("ai_music_", "case404_", "gemini_"):
            if stem.startswith(pre):
                cands.add(stem[len(pre):])
        if key in cands or key == _norm_track(meta.get("file", "")):
            return tid
    # 부분 키워드 매칭 (예: 'comedy-quirky' → '24-comedy-quirky.mp3' / 'dark_eerie' → ai_music_case404_dark_eerie)
    for tid, meta in pool.items():
        hay = _norm_track(tid) + " " + _norm_track(meta.get("file", ""))
        needle = key.replace("-", "_")
        if needle and needle in hay.replace("-", "_"):
            return tid
    return None


def load_track_pool(bgm_dir: Path | None = None) -> dict:
    """저장소에 실제 파일이 있는 추천 가능 트랙 풀 (AI 생성 오리지널 36곡 — 2026-12-24 외부 곡 전면 삭제)."""
    base = Path(bgm_dir) if bgm_dir else BGM_DIR
    pool: dict[str, dict] = {}
    for tid, meta in LEGACY_TRACKS.items():
        if is_banned_track(tid) or is_banned_track(meta["file"]):
            continue
        f = base / meta["file"]
        pool[tid] = {
            "id": tid,
            "file": meta["file"],
            "title": meta["title"],
            "family": meta["family"],
            "tags": list(meta["tags"]),
            "source": "legacy",
            "path": str(f),
            "exists": f.exists(),
        }
    man_path = base / "ai_music" / "manifest.json"
    if man_path.exists():
        try:
            man = json.loads(man_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            man = {}
        for t in man.get("tracks") or []:
            tid = t.get("id") or ""
            if not tid:
                continue
            ai = AI_TRACK_TAGS.get(tid)
            if not ai:
                _fam = t.get("family") or _family_from_name(tid + " " + t.get("file", ""))
                _tags = [_fam] + ([t.get("slot")] if t.get("slot") else [])
                ai = {"family": _fam, "tags": _tags}
            f = base / "ai_music" / t.get("file", "")
            pool[tid] = {
                "id": tid,
                "file": "ai_music/" + str(t.get("file") or ""),
                "title": t.get("label") or t.get("title") or tid,
                "family": ai["family"],
                "tags": list(ai["tags"]),
                "source": "ai_music",
                "mood_text": t.get("mood") or "",
                "note": t.get("note") or "",
                "volume": t.get("volume"),
                "seconds": t.get("seconds"),
                "path": str(f),
                "exists": f.exists(),
            }
    return pool


def _family_from_name(name: str) -> str:
    n = _norm_track(name).replace("-", "_")
    if any(k in n for k in ("comedy", "quirky", "cartoon", "comic", "nice_try", "beautiful_chaos", "little_steps", "ready_to_eat", "quirky_twist")):
        return "comic"
    if any(k in n for k in ("suspense", "tense", "tension", "eerie", "plot_twist", "trailer_choir", "singularity", "riser",
                            "tension_crack", "reveal_pulse", "dark_betrayal", "contract_trap", "rumor_whisper",
                            "debt_call", "news_pulse")):
        return "tense"
    if any(k in n for k in ("ending_piano", "emotional", "last_message", "sunrise", "starry_winter",
                            "calm_recall", "aftermath_dawn", "dawn_home", "fake_friend")):
        return "emotional"
    if any(k in n for k in ("calm", "underscore", "modern_times", "decline_fade", "modern_daily", "hollow_ruin",
                            "night_office", "empty_store", "rainy_window")):
        return "calm"
    if any(k in n for k in ("lucky7", "trendy", "upbeat", "bright_open", "bright_hook", "xgb_01", "xgs_02")):
        return "bright"
    return "neutral"


def classify_track(track: str, pool: dict | None = None) -> dict:
    """트랙 표기 → {id, key, family, tags, known} — 분위기 일치 검사용.

    pool 에 있으면 그 메타를, 없으면 이름 패턴과 태블릿 옛 목록(TABLET_ONLY_TRACKS)으로 분류한다.
    """
    pool = pool if pool is not None else load_track_pool()
    tid = _canonical_id(track, pool)
    if tid:
        m = pool[tid]
        return {"id": tid, "key": _norm_track(track), "family": m["family"],
                "tags": list(m["tags"]), "known": True, "source": m["source"]}
    raw = str(track or "").strip()
    k = _norm_track(raw)
    # 태블릿 옛 파일명 매칭 (확장자 유무 모두)
    for old, meta in TABLET_ONLY_TRACKS.items():
        if _norm_track(old) == k or k in _norm_track(old) or _norm_track(old) in k:
            return {"id": None, "key": _norm_track(old), "family": meta["family"],
                    "tags": list(meta["tags"]), "known": True, "source": "tablet_legacy"}
    fam = _family_from_name(raw)
    return {"id": None, "key": k, "family": fam, "tags": [fam] if fam != "neutral" else [],
            "known": fam != "neutral", "source": "name_heuristic"}


def is_comic_track(track: str, pool: dict | None = None) -> bool:
    c = classify_track(track, pool)
    tags = set(c.get("tags") or []) | {c.get("family")}
    return bool(tags & set(COMIC_FAMILIES)) or "comedy" in c.get("key", "") or "quirky" in c.get("key", "")


def same_track(a: str, b: str, pool: dict | None = None) -> bool:
    """'24-comedy-quirky.mp3' 와 '24-comedy-quirky' · id 와 파일명을 같은 곡으로 본다."""
    ca = classify_track(a, pool)
    cb = classify_track(b, pool)
    if ca.get("id") and cb.get("id") and ca["id"] == cb["id"]:
        return True
    ka, kb = _norm_track(a), _norm_track(b)
    if not ka or not kb:
        return False
    return ka == kb or ka in kb or kb in ka


# ── 추천 ────────────────────────────────────────────────────────────────────
def suggest_mood(bg_tone: str, business_type: str = "", mood: str | None = None) -> str:
    if mood:
        return mood
    return TONE_TO_MOOD.get((bg_tone or "").strip(), "calm")


def _valid(pool: dict, ids: list[str]) -> list[str]:
    return [i for i in ids if i in pool and pool[i].get("exists", True) and not is_banned_track(i)]


def pick_bgm(bg_tone: str = "dark_slate", *,
             mood: str | None = None,
             prev_opening: str = "",
             cuts: int = 60,
             switch_cut: str | None = None,
             seed: int | None = None,
             pool: dict | None = None,
             exclude: list[str] | None = None) -> dict:
    """분위기 풀에서 오프닝·엔딩·전환 곡을 랜덤 선택한다(직전 편 오프닝은 제외)."""
    pool = pool if pool is not None else load_track_pool()
    m = suggest_mood(bg_tone, mood=mood)
    if m not in POOLS:
        m = "calm"
    rng = random.Random(seed) if seed is not None else random.Random()
    p = POOLS[m]
    excluded = list(exclude or [])
    if prev_opening:
        excluded.append(prev_opening)

    def _choose(ids: list[str], n: int = 1) -> list[str]:
        cands = [i for i in _valid(pool, ids) if not any(same_track(i, x, pool) for x in excluded if x)]
        if not cands:
            cands = _valid(pool, ids)          # 풀이 하나뿐이면 그 곡이라도
        out: list[str] = []
        for _ in range(min(n, len(cands))):
            c = rng.choice(cands)
            cands.remove(c)
            out.append(c)
        return out

    opening = _choose(p["opening"], 1)[0] if _valid(pool, p["opening"]) else ""
    # 엔딩은 오프닝과 다른 곡 우선
    end_ids = list(p["ending"])
    end_excl = excluded + ([opening] if opening else [])
    end_cands = [i for i in _valid(pool, end_ids) if not any(same_track(i, x, pool) for x in end_excl if x)]
    if not end_cands:
        end_cands = [i for i in _valid(pool, end_ids) if not (opening and same_track(i, opening, pool))] or _valid(pool, end_ids)
    ending = rng.choice(end_cands) if end_cands else ""

    if switch_cut is None:
        idx = max(1, min(int(cuts), int(round(max(cuts, 1) * 0.82)))) if cuts else 0
        switch_cut = f"S{idx:02d}" if idx else ""

    switch_pool = _valid(pool, p.get("switch") or [])
    switch_track = rng.choice(switch_pool) if switch_pool else ""

    reason = MOOD_REASONS.get(m, MOOD_REASONS["calm"])
    return {
        "mood": m,
        "opening_track": opening,
        "ending_track": ending,
        "switch_cut": switch_cut,
        "prev_episode_opening_track": prev_opening or "",
        "mood_match_reason": reason,
        "optional_switch_track": switch_track,
        "tone": bg_tone,
        "candidates": {
            "opening": _valid(pool, p["opening"]),
            "ending": _valid(pool, p["ending"]),
        },
        "picked_with_seed": seed,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="『엑스의 고백』 BGM 분위기 풀 랜덤 추천")
    ap.add_argument("--tone", default="dark_slate", help="bg_tone (dark_slate/night_neon/bright_pastel/warm_daylight/muted_real/sepia_retro)")
    ap.add_argument("--mood", default=None, choices=sorted(POOLS.keys()), help="분위기 직접 지정(없으면 tone 에서 유추)")
    ap.add_argument("--prev-opening", default="", help="직전 편 오프닝 트랙(파일명·id 아무거나) — 후보에서 제외")
    ap.add_argument("--cuts", type=int, default=60, help="본편 컷 수(switch_cut 기본값 계산용)")
    ap.add_argument("--switch-cut", default=None, help="전환 컷 예: S53")
    ap.add_argument("--seed", type=int, default=None, help="같은 결과 재현용 시드")
    ap.add_argument("--exclude", action="append", default=[], help="추가 제외 트랙(여러 번 가능)")
    ap.add_argument("--list", action="store_true", help="트랙 풀·분위기 풀 출력")
    ap.add_argument("--json", action="store_true", help="(기본) JSON 출력")
    a = ap.parse_args(argv)
    pool = load_track_pool()
    if a.list:
        out = {
            "tracks": [
                {"id": tid, "file": m["file"], "family": m["family"], "source": m["source"],
                 "exists": m["exists"], "tags": m["tags"]}
                for tid, m in pool.items()
            ],
            "pools": {k: {kk: _valid(pool, vv) for kk, vv in v.items()} for k, v in POOLS.items()},
            "tone_to_mood": TONE_TO_MOOD,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    res = pick_bgm(a.tone, mood=a.mood, prev_opening=a.prev_opening, cuts=a.cuts,
                   switch_cut=a.switch_cut, seed=a.seed, pool=pool, exclude=a.exclude)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
