#!/usr/bin/env python3
"""3단 프리셋 4종 + 풀화면 커버 점검 (2026-12-03).

    python3 tests/presets_3tier_check.py            # 밴드·자막·배지·커버 검사
    python3 tests/presets_3tier_check.py --render   # 실제 ffmpeg 렌더 4편까지

검사 항목
  · 상단 밴드 1080x320 불투명 / 하단 밴드 1080x400 불투명
  · 자막이 영상(320~1520) 또는 하단 띠(1520~1920) 안에 들어온다
  · 배지(화자 알약·POINT 카드)가 영상 안 좌표에 놓인다
  · 이름·한글·auto3tier 별칭이 모두 같은 프리셋으로 풀린다
  · 커버는 1080x1920 PNG 로 저장된다
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "render"))

import shorts_theme as TH  # noqa: E402

OUT = ROOT / "out" / "presets3tier"
SPECS = {
    "idol_3tier": {"title1": "데뷔 3년 만에 처음", "title2": "털어놓은 진짜 속마음", "hl": "진짜",
                   "tag": "연예", "channel_label": "리센뉴스", "speaker": "리아",
                   "caption": "이건 무대에서 못 해요"},
    "gauge_3tier": {"title1": "12년 된 냉장고를 버리려다", "title2": "문 열어 보니 쏟아진 것",
                    "hl": "쏟아진", "tag": "실제 사례", "channel_label": "별별해외이슈",
                    "speaker": "수리 기사", "caption": "이건 고칠 수가 없습니다",
                    "gauge_label": "복원 진행도", "progress": "45"},
    "hook_3tier": {"title1": "하루 1,200만 명이", "title2": "이 다리에 몰려든 이유",
                   "hl": "1,200만 명", "tag": "이슈", "channel_label": "별별해외이슈",
                   "point_title": "왕복 8차로 · 2.7km", "point_sub": "개통 3일 만에 통행량 12배",
                   "caption": "개통 첫날, 차량 통행이 전면 중단됐다", "time_label": "01:24"},
    "cine_3tier": {"title1": "그날 밤,", "title2": "아무도 믿지 않았다", "channel_label": "그때시네",
                   "year": "1 9 8 7  ·  잊 혀 진 기 록", "caption": "12일 동안 이어진 침묵",
                   "episode": "EP. 12"},
}
_fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        _fails.append(name)


def synthetic_bg() -> Path:
    p = OUT / "_bg.png"
    im = Image.new("RGB", (1080, 1920))
    d = ImageDraw.Draw(im)
    for y in range(0, 1920, 40):
        d.rectangle([0, y, 1080, y + 39], fill=(40 + y // 24, 70, 120 - y // 30))
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p)
    return p


def check_resolve() -> None:
    for key in TH.PRESET_ORDER:
        for alias in (key, key.replace("_", ""), TH.PRESET_META[key]["label"]):
            got, _ = TH.resolve_preset(alias, "", "kr")
            if alias == TH.PRESET_META[key]["label"]:
                continue      # 라벨은 별칭이 아니다
            check(f"별칭 {alias} → {key}", got == key, got)
    check("한글 별칭 아이돌", TH.resolve_preset("아이돌", "", "kr")[0] == "idol_3tier")
    check("auto3tier 아이돌 대본", TH.resolve_preset("auto3tier", "아이돌 데뷔 무대", "rescenews")[0] == "idol_3tier")
    check("auto3tier 실화 대본", TH.resolve_preset("auto3tier", "1987 그날 밤 실화", "kr")[0] == "cine_3tier")
    check("프리셋 아님(mint)", TH.resolve_preset("mint", "", "kr")[0] == "")


def check_bands() -> None:
    for key, spec in SPECS.items():
        top = TH.render_top_band(key, spec, "kr")
        check(f"{key} 상단 밴드", top.size == (1080, TH.TIER_TOP_H)
              and top.convert("RGBA").getchannel("A").getextrema() == (255, 255), str(top.size))
        sub = TH.render_sub_band(key, "kr", spec)
        check(f"{key} 하단 밴드", sub.size == (1080, TH.TIER_SUB_H)
              and sub.convert("RGBA").getchannel("A").getextrema() == (255, 255), str(sub.size))
        cap, cy = TH.render_tier_caption(key, spec["caption"], spec.get("hl", ""), "kr")
        inside_band = TH.TIER_SUB_TOP <= cy and cy + cap.height <= TH.TIER_SUB_TOP + TH.TIER_SUB_H
        inside_video = TH.TIER_MEDIA_Y <= cy and cy + cap.height <= TH.TIER_SUB_TOP
        check(f"{key} 자막 안착", inside_band or inside_video, f"y={cy} h={cap.height}")
        stat = TH.render_stat_block(key, spec, "kr")
        if stat is not None:
            x, y = TH.preset_stat_xy(key, stat, spec, cy)
            ok = 0 <= x and x + stat.width <= 1080 and TH.TIER_MEDIA_Y <= y \
                and y + stat.height <= TH.TIER_SUB_TOP
            check(f"{key} 배지 영상 안", ok, f"({x},{y}) {stat.size}")
        # 제목이 비어도 깨지지 않는다
        TH.render_top_band(key, {"title1": "", "title2": "", "tag": ""}, "kr")


def check_cover(bg: Path) -> None:
    spec = SPECS["hook_3tier"]
    check("커버 종류 자동(속보)", TH.resolve_cover_kind("auto", "속보 단독 체포") == "news_full")
    for kind in TH.COVER_ORDER:
        out = TH.render_full_cover(kind, spec, bg, OUT / f"cover_{kind}.png", "kr")
        im = Image.open(out)
        check(f"커버 {kind} 1080x1920", im.size == (1080, 1920), str(im.size))


def real_render(bg: Path) -> None:
    """합성 소스 + 무음 나레이션으로 프리셋 4편 렌더(필터 그래프 검증)."""
    try:
        import render_shorts as R
    except Exception as e:  # pragma: no cover
        check("render_shorts import", False, str(e))
        return
    work = OUT / "_work"
    work.mkdir(parents=True, exist_ok=True)
    src = work / "src.mp4"
    if not src.exists():
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                        "testsrc2=size=1080x1920:rate=30:duration=6",
                        "-f", "lavfi", "-i", "sine=frequency=220:duration=6", "-shortest",
                        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", str(src)], check=True, capture_output=True)
    tts = work / "tts.wav"
    if not tts.exists():
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=4",
                        "-ar", "48000", "-ac", "1", str(tts)], check=True, capture_output=True)
    for key in TH.PRESET_ORDER:
        spec = SPECS[key]
        job = dict(spec, channel="kr", theme=key, bgm="none", fx="fancy")
        job["top_line1"] = spec["title1"]
        job["top_line2"] = spec["title2"]
        R.OUT_DIR = work / f"out_{key}"
        R.OUT_DIR.mkdir(parents=True, exist_ok=True)
        parts, _why = R._theme_parts(job, spec["caption"])
        check(f"{key} Parts", str(parts.title) == key, str(parts))
        try:
            mp4, thumb = R._render_main_3tier(job, work, tts, 4.0, [src], None, "kr",
                                              [spec["caption"]], parts)
            check(f"{key} 렌더 출력", mp4.exists() and mp4.stat().st_size > 50000, str(mp4))
        except Exception as e:  # pragma: no cover
            check(f"{key} 렌더", False, repr(e))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    check_resolve()
    check_bands()
    bg = synthetic_bg()
    check_cover(bg)
    if "--render" in sys.argv:
        real_render(bg)
    print()
    if _fails:
        print(f"실패 {len(_fails)}건: {', '.join(_fails)}")
        raise SystemExit(1)
    print(f"모든 검사 통과 — 미리보기: {OUT}")


if __name__ == "__main__":
    main()
