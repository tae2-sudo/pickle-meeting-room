#!/usr/bin/env python3
"""테마 밴드 **함수 단위** 점검 (shorts_theme.render_top_band · render_sub_band · render_stat_block).

⚠️ 2026-12-03 사용자 확정 이후 엔진은 위아래 띠를 **항상 클래식**으로 쓴다.
   이 파일은 테마 밴드 함수 자체의 회귀를 막는 실험/미리보기용 검사이고,
   엔진 분기는 `tests/classic_bands_check.py` 가 검증한다.

    python3 tests/theme_3tier_check.py            # 밴드·좌표·자막 검사 + 미리보기 PNG
    python3 tests/theme_3tier_check.py --render   # 위 검사 + 실제 ffmpeg 렌더 1편

결과: out/theme3tier/ 에 테마별 미리보기 PNG(합성 배경) — 실제 소스 프레임을
`--frame 리센뉴스.jpg 숏까뜨.jpg` 로 주면 그 프레임으로 미리보기를 만든다.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "render"))

import shorts_theme as TH  # noqa: E402

OUT = ROOT / "out" / "theme3tier"
SPEC = {
    "title1": "두 시간 기록의 진실", "title2": "리센느, 뉴진스 이겼나", "hl": "뉴진스",
    "tag": "속보", "channel_label": "리센뉴스",
    "stat_num": "2", "stat_unit": "시간", "stat_label": "발매 후 1위",
    "caption": "발매 두 시간 만에 멜론 1위, 네 개 차트 동시 1위", "cap_hl": "멜론 1위",
}
LONG = {
    "title1": "이천이십육 년 십일월 삼일 발매 두 시간 만에",
    "title2": "멜론 네 개 차트 동시 1위부터 5위까지 기록", "hl": "멜론", "tag": "단독",
    "channel_label": "리센뉴스", "stat_num": "435", "stat_unit": "일",
    "caption": "발매 두 시간 만에 멜론 1위를 찍고도 깬 게 아니라 나란히 선 것, 사 년 만에 같은 자리",
    "cap_hl": "나란히",
}

_fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        _fails.append(name)


def synthetic_bg() -> Path:
    """검사용 배경 — 위/아래가 구분되도록 가로 줄무늬를 넣는다."""
    p = OUT / "_bg.png"
    im = Image.new("RGB", (1080, 1920))
    d = ImageDraw.Draw(im)
    for y in range(0, 1920, 40):
        d.rectangle([0, y, 1080, y + 39], fill=(40 + y // 24, 70, 120 - y // 30))
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p)
    return p


def check_bands() -> None:
    for th in TH.THEME_ORDER:
        top = TH.render_top_band(th, SPEC)
        check(f"{th} 상단 밴드 크기", top.size == (1080, TH.TIER_TOP_H), str(top.size))
        check(f"{th} 상단 밴드 불투명", top.convert("RGBA").getchannel("A").getextrema() == (255, 255))
        sub = TH.render_sub_band(th)
        check(f"{th} 하단 밴드 크기", sub.size == (1080, TH.TIER_SUB_H), str(sub.size))
        check(f"{th} 하단 밴드 불투명", sub.convert("RGBA").getchannel("A").getextrema() == (255, 255))
        # 하단 밴드는 영상이 끝나는 1520 부터 400px — 자막은 그 안에만
        for spec, label in ((SPEC, "보통"), (LONG, "긴 문장")):
            cap, cy = TH.render_tier_caption(th, spec["caption"], spec["cap_hl"])
            ok = cy >= TH.TIER_SUB_TOP and cy + cap.height <= TH.TIER_SUB_TOP + TH.TIER_SUB_H
            check(f"{th} 자막 밴드 안착({label})", ok, f"y={cy} h={cap.height}")


def check_titles() -> None:
    for th in TH.THEME_ORDER:
        for spec, label in ((SPEC, "보통"), (LONG, "긴 제목")):
            img = TH.render_top_band(th, spec)
            # 밴드는 320px 고정 캔버스 — 영상(320~)을 침범할 수 없다.
            check(f"{th} 제목 밴드 고정({label})", img.size == (1080, TH.TIER_TOP_H))
            # 밴드 맨 아래 6px 는 테마 액센트 라인이라 비어 있으면 렌더 누락
            bottom = img.convert("RGB").crop((0, TH.TIER_TOP_H - 6, 1080, TH.TIER_TOP_H))
            check(f"{th} 밴드 하단 액센트 그려짐({label})", bottom.getcolors(1 << 16) is not None)
        # 제목이 없어도 (tag/채널만) 렌더가 깨지지 않는다
        empty = dict(SPEC, title1="", title2="")
        TH.render_top_band(th, empty)
    # 긴 제목은 밴드 폭 안으로 축소된다
    f, _ = TH._fit_tier_title([LONG["title1"], LONG["title2"]], 1080 - 44 - 76, 180, "kr", 74)
    widest = max(TH.text_width(t, fo, -fo.size * 0.04) for t, fo in zip([LONG["title1"], LONG["title2"]], f))
    check("긴 제목 폭 축소", widest <= 1080 - 44 - 70, f"widest={widest:.1f}")


def check_stat() -> None:
    for th in TH.THEME_ORDER:
        block = TH.render_stat_block(th, SPEC)
        check(f"{th} 배지 생성", block is not None and block.width > 1 and block.height > 1,
              str(block.size if block else None))
        for pos in ("tl", "bl", "tr", "br", "bc"):
            x, y = TH.tier_stat_xy(block, pos)
            inside = (0 <= x and x + block.width <= 1080
                      and TH.TIER_MEDIA_Y <= y and y + block.height <= TH.TIER_SUB_TOP)
            check(f"{th} 배지 위치 {pos} 영상 안", inside, f"({x},{y}) {block.size}")
    check("배지 none", TH.render_stat_block("none", SPEC) is None)
    check("배지 숫자 없음", TH.render_stat_block("news", dict(SPEC, stat_num="", caption="")) is None)


def make_previews(frames: list[Path]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for i, th in enumerate(TH.THEME_ORDER):
        bg = frames[i % len(frames)] if frames else synthetic_bg()
        for spec, tag in ((SPEC, "news_3tier"), (LONG, "long_3tier")):
            out = OUT / f"{tag}_{th}.png"
            TH.render_tier3_preview(th, spec, bg, out)
            check(f"미리보기 {out.name}", out.exists() and out.stat().st_size > 10000)


def real_render() -> None:
    """합성 소스 + 무음 TTS 로 실제 3단 렌더 1편(필터 그래프 검증)."""
    try:
        import render_shorts as R
    except Exception as e:  # pragma: no cover
        check("render_shorts import", False, str(e))
        return
    work = OUT / "_work"
    work.mkdir(parents=True, exist_ok=True)
    src = work / "src.mp4"
    if not src.exists():
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=8",
                        "-f", "lavfi", "-i", "sine=frequency=220:duration=8", "-shortest",
                        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", str(src)], check=True, capture_output=True)
    tts = work / "tts.wav"
    if not tts.exists():
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=3",
                        "-ar", "48000", "-ac", "1", str(tts)], check=True, capture_output=True)
    job = dict(SPEC, channel="rescenews", theme="news", layout="3tier", bgm="none")
    subs = ["리센느가 뉴진스를 이겼다고?", "발매 두 시간 만에 멜론 1위!"]
    parts, why = R._theme_parts(job, subs[0])
    check("3단 렌더 Parts", parts.title == "news" and parts.caption == "news", str(parts))
    try:
        mp4, thumb = R._render_main_3tier(job, work, tts, 3.0, [src], None, "rescenews", subs, parts)
        check("3단 렌더 출력", mp4.exists() and mp4.stat().st_size > 50000, str(mp4))
        check("썸네일", thumb.exists() and Image.open(thumb).size == (1080, 1920))
    except Exception as e:  # pragma: no cover
        check("3단 렌더", False, repr(e))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--render", action="store_true", help="실제 ffmpeg 렌더까지")
    ap.add_argument("--frame", nargs="*", default=[], help="미리보기 배경 프레임 경로들")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    # 엔진은 2026-12-03 부터 layout 값과 무관하게 클래식 3단 고정 (밴드 테마는 엔진에서 미사용)
    try:
        import render_shorts as R  # noqa: F401
        check("layout=3tier → classic(밴드 고정)", R._layout_mode({"layout": "3tier"}) == "classic")
        check("layout 기본값 → classic", R._layout_mode({}) == "classic")
        check("layout=classic 해석", R._layout_mode({"layout": "classic"}) == "classic")
    except Exception as e:
        check("layout 해석", False, str(e))

    check_bands()
    check_titles()
    check_stat()
    make_previews([Path(p) for p in args.frame if Path(p).exists()])
    if args.render:
        real_render()

    print()
    if _fails:
        print(f"실패 {len(_fails)}건: {', '.join(_fails)}")
        raise SystemExit(1)
    print(f"모든 검사 통과 — 미리보기: {OUT}")


if __name__ == "__main__":
    main()
