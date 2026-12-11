#!/usr/bin/env python3
"""클래식 3단 밴드 고정 + 가운데 액션 분리 점검 (2026-12-03 사용자 확정).

"위아래는 디자인 안 통하게 원래 우리 하는 것처럼, 가운데만 편집 기능 예쁘게"

    python3 tests/classic_bands_check.py            # 분기·배지 단위 검사
    python3 tests/classic_bands_check.py --render   # + 실제 ffmpeg 렌더 1편 픽셀 검사

검사 항목:
1. `_layout_mode` 는 layout 값과 무관하게 항상 "classic"
2. `_center_stat_part` — theme 는 '가운데 배지 룩'으로만. auto/빈값/classic = 배지 없음
3. 엔진 진입점(`main`·`run_sk_render`·`run_timeline_render`) 소스에 풀블리드·테마 밴드
   호출이 남아 있지 않다(회귀 가드)
4. `_fancy_overlay_graph` — 테마 배지는 영상 안 좌표 + 아웃트로 전까지만 enable
5. --render: theme="news"·layout="3tier" job 으로 실제 렌더해도
   상단 0~320·하단 1560~1920 은 어두운 클래식 띠, 가운데 320~1560 만 영상·배지
"""
from __future__ import annotations

import argparse
import inspect
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "render"))

import render_shorts as R  # noqa: E402

OUT = ROOT / "out" / "classicbands"
_fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        _fails.append(name)


def check_layout() -> None:
    for job in ({}, {"layout": "3tier"}, {"layout": "full"}, {"layout": "3단"}, {"layout": "classic"}):
        got = R._layout_mode(dict(job))
        check(f"layout {job or '기본'} → classic", got == "classic", got)


def check_stat_theme() -> None:
    cases = [
        ({}, None), ({"theme": "auto"}, None), ({"theme": ""}, None),
        ({"theme": "classic"}, None), ({"stat_theme": "none"}, None),
        ({"theme": "news"}, "news"), ({"stat_theme": "glass"}, "glass"),
        ({"theme": "news", "stat_theme": "none"}, None),
        ({"theme": "news", "stat_theme": "coral"}, "coral"),
    ]
    for job, want in cases:
        got = R._center_stat_part(dict(job))
        check(f"배지 테마 {job or '기본'} → {want}", got == want, str(got))


def check_entry_points() -> None:
    """엔진 진입점 점검 — 3단 디자인 경로는 **프리셋을 골랐을 때만** 들어간다.

    2026-12-03: 프리셋(idol/gauge/hook/cine_3tier)을 이름으로 고른 경우에만 3단 밴드
    디자인으로 렌더한다. 그 밖(layout=3tier·theme=auto·classic)은 클래식 3단 고정.
    """
    main_src = inspect.getsource(R.main)
    check("main() 에 풀블리드 테마 경로 없음", "_render_main_themed(" not in main_src)
    check("main() 3단 경로는 preset 조건 안", "if preset:" in main_src
          and main_src.index("if preset:") < main_src.index("_render_main_3tier("))
    sk_src = inspect.getsource(R.run_sk_render)
    check("run_sk_render() 3단 경로는 layout=3tier 조건 안",
          'if layout == "3tier"' in sk_src
          and sk_src.index('if layout == "3tier"') < sk_src.index("_render_sk_3tier("))
    tl_src = inspect.getsource(R.run_timeline_render)
    check("run_timeline_render() 에 렌더 경로 없음(_render_main_overlay)",
          "render_main_overlay(" not in tl_src)
    # 2026-12-03 저녁 — 프리셋 이름을 고른 타임라인만 프리셋 룩(그 밖은 클래식 고정)
    check("run_timeline_render() 프리셋 분기는 preset 조건 안",
          "if preset:" in tl_src and tl_src.index("if preset:") < tl_src.index("render_top_band("))
    check("run_timeline_render() 프리셋 없으면 클래식 밴드",
          "make_top_band(top1, top2, channel, top_png)" in tl_src)
    # 프리셋 이름을 안 주면 예전과 똑같이 클래식
    check("layout=3tier 만으로는 클래식", R._layout_mode({"layout": "3tier"}) == "classic")
    check("theme=news 도 클래식", R._layout_mode({"theme": "news"}) == "classic")
    check("theme=idol_3tier 는 3단", R._layout_mode({"theme": "idol_3tier"}) == "3tier")


def check_overlay_graph() -> None:
    fc, vout = R._fancy_overlay_graph(320, 1560, 1, 2, 3, 4, 5, 1300, 10.0, 1240,
                                      stat_i=9, stat_xy=(44, 364), stat_until=8.5)
    joined = ";".join(fc)
    check("배지 overlay 좌표", "overlay=44:364" in joined, joined[-200:])
    check("배지 아웃트로 전 enable", "enable='lt(t,8.500)'" in joined)
    check("아웃트로가 배지 뒤", joined.index("[vst]") < joined.index("overlay=0:1300"))
    check("최종 출력", vout == "v5", vout)


def region_mean(im: Image.Image, box: tuple[int, int, int, int]) -> float:
    return sum(ImageStat.Stat(im.crop(box)).mean) / 3


def real_render() -> None:
    if not shutil.which("ffmpeg"):
        print("SKIP  ffmpeg 없음 — --render 검사는 건너뜁니다")
        return
    work = OUT / "_work"
    work.mkdir(parents=True, exist_ok=True)
    src = work / "src.mp4"
    if not src.exists():
        subprocess.run([
            "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=8",
            "-f", "lavfi", "-i", "sine=frequency=220:duration=8", "-shortest",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", str(src),
        ], check=True, capture_output=True)
    tts = work / "tts.wav"
    if not tts.exists():
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=3",
                        "-ar", "48000", "-ac", "1", str(tts)], check=True, capture_output=True)

    def bands(mp4: Path, tag: str, bot_top: int = 1560, badge_box=None) -> None:
        """렌더 결과 프레임의 상·중·하 밝기로 '클래식 띠 + 가운데 영상'을 검증."""
        frame = work / f"frame_{tag}.png"
        subprocess.run(["ffmpeg", "-y", "-ss", "0.7", "-i", str(mp4), "-vframes", "1", str(frame)],
                       check=True, capture_output=True)
        im = Image.open(frame).convert("RGB")
        check(f"{tag} 프레임 크기", im.size == (1080, 1920), str(im.size))
        top = region_mean(im, (0, 0, 1080, 320))
        mid = region_mean(im, (0, 360, 1080, bot_top - 60))
        bot = region_mean(im, (0, bot_top + 20, 1080, 1900))
        check(f"{tag} 상단 띠 클래식(어두움)", top < 90, f"mean={top:.1f}")
        check(f"{tag} 하단 띠 클래식(어두움)", bot < 60, f"mean={bot:.1f}")
        check(f"{tag} 가운데만 영상(밝음)", mid > 60, f"mean={mid:.1f}")
        gold = 0
        data = (im.crop((0, 0, 1080, 320)).get_flattened_data()
                if hasattr(im, "get_flattened_data") else im.crop((0, 0, 1080, 320)).getdata())
        for r, g, b in data:
            if r > 200 and g > 170 and b < 130:
                gold += 1
        check(f"{tag} 상단 제목 노랑 픽셀", gold > 300, f"{gold}px")
        if badge_box is not None:
            bm = region_mean(im, badge_box)
            check(f"{tag} 가운데 배지 렌더", bm > 120, f"mean={bm:.1f}")

    # ① 일반 채널 fancy — 일부러 예전에 풀블리드·테마 밴드를 부르던 조합
    job = {
        "channel": "rescenews", "layout": "3tier", "theme": "news", "fx": "fancy",
        "top_line1": "두 시간 기록의 진실", "top_line2": "리센느, 뉴진스 이겼나",
        "stat": "2", "stat_unit": "시간", "stat_label": "발매 후 1위", "stat_pos": "tl",
        "bgm": "none", "source_url": str(src),
    }
    subs = ["리센느가 뉴진스를 이겼다고?", "발매 두 시간 만에 멜론 1위!"]
    R.OUT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        mp4, thumb = R._render_main_fancy(job, work, tts, 3.0, [src], None, "rescenews", subs,
                                          R.find_sub_font("rescenews"))
        check("클래식 3단 렌더 출력", mp4.exists() and mp4.stat().st_size > 50000, str(mp4))
        badge = Image.open(work / "center_stat.png")
        bands(mp4, "일반", 1560, (44, 364, 44 + badge.width, 364 + badge.height))
    except Exception as e:  # pragma: no cover
        check("클래식 3단 렌더", False, repr(e))

    # ② 숏까뜨 fancy — 320/1200/400 클래식 + 가운데 배지
    try:
        import shorts_fx as FX
        FX.make_top_band("헬스장서 매일 울었다", "18kg 뺀 대세 아이돌", "shortkkatte",
                         R.find_top_font("shortkkatte"), work / "top.png")
        FX.make_bottom_band(1520, work / "bot.png")
        sk_job = {"channel": "shortkkatte", "theme": "glass", "stat": "18", "stat_unit": "kg",
                  "stat_label": "감량", "stat_pos": "bl", "fx": "fancy"}
        spans = [("헬스장에서 본 적 있죠?", 0.0, 1.5), ("줄넘기 만 개", 1.5, 3.0)]
        mp4, _ = R._render_sk_fancy(sk_job, work, "shortkkatte", src, 3.0, 320, 1200, 1520,
                                    work / "none.wav", 0.0, work / "none2.wav", 0.0, False,
                                    spans, R.find_sub_font("shortkkatte"), None, 3.0)
        bands(mp4, "숏까뜨", 1520, (44, 1112, 464, 1476))
    except Exception as e:  # pragma: no cover
        check("숏까뜨 클래식 3단 렌더", False, repr(e))

    # ③ 타임라인 — theme=news·layout=3tier 를 줘도 클래식 3단 고정
    try:
        tl_job = {
            "channel": "rescenews", "theme": "news", "layout": "3tier", "bgm": "none",
            "source_url": str(src),
            "top_line1": "두 시간 기록의 진실", "top_line2": "리센느, 뉴진스 이겼나",
            "script": "리센느가 뉴진스를 이겼다고? 발매 두 시간 만에 멜론 1위!",
            "timeline": [
                {"src": 0, "start": 0.0, "dur": 1.5, "sub": "리센느가 뉴진스를 이겼다고?",
                 "audio": "mute", "color": "gold"},
                {"src": 0, "start": 3.0, "dur": 1.5, "sub": "발매 두 시간 만에 멜론 1위",
                 "audio": "mute", "color": "gold"},
            ],
        }
        mp4, _ = R.run_timeline_render(tl_job, work)
        bands(mp4, "타임라인", 1560)
        timeline_motion_and_sfx(mp4, work)
    except Exception as e:  # pragma: no cover
        check("타임라인 클래식 3단 렌더", False, repr(e))


def timeline_motion_and_sfx(mp4: Path, work: Path) -> None:
    """타임라인 클래식 경로 — 말풍선 자막 팝인 모션 + (폐기된) 합성 효과음이 사라졌는지.

    아래 timeline job 은 audio=mute 라서 최종 오디오는 무음이어야 한다.
    """
    def grab(t: float, tag: str) -> Image.Image:
        p = work / f"tlchk_{tag}.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(mp4),
                        "-frames:v", "1", str(p)], check=True, capture_output=True)
        return Image.open(p).convert("RGB")

    band = (0, 1560, 1080, 1920)
    a, b = grab(1.46, "a"), grab(1.58, "b")
    c, d = grab(2.10, "c"), grab(2.70, "d")
    pop_in = sum(ImageStat.Stat(ImageChops.difference(a.crop(band), b.crop(band))).mean) / 3
    hold = sum(ImageStat.Stat(ImageChops.difference(c.crop(band), d.crop(band))).mean) / 3
    check("타임라인 자막 말풍선 팝인 모션", pop_in > 1.0, f"diff={pop_in:.2f}")
    check("타임라인 자막 정지 구간(과도한 깜빡임 없음)", hold < 1.0, f"diff={hold:.2f}")
    # 클래식 검은 띠 유지 — 자막이 없는 띠 상단 6px 에 악센트 라인이 없다
    top_strip = sum(ImageStat.Stat(c.crop((0, 1560, 1080, 1566))).mean) / 3
    check("타임라인 하단 띠 장식 없음(클래식)", top_strip < 40, f"mean={top_strip:.1f}")

    def mean_db(t: float) -> float:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-ss", f"{t:.2f}", "-t", "0.20",
                            "-i", str(mp4), "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True)
        for line in r.stderr.splitlines():
            if "mean_volume" in line:
                return float(line.split("mean_volume:")[1].replace("dB", "").strip())
        return 0.0

    quiet, cut = mean_db(0.70), mean_db(1.45)
    # 2026-12-04 태희님 지시 — 합성 효과음(whoosh 등) 전면 폐기. 컷 전환에도 소리가 없어야 한다.
    check("타임라인 합성 효과음 없음(폐기 확인)", cut < quiet + 6,
          f"컷={cut:.1f}dB · 무음={quiet:.1f}dB")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--render", action="store_true", help="실제 ffmpeg 렌더까지")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    check_layout()
    check_stat_theme()
    check_entry_points()
    check_overlay_graph()
    if args.render:
        real_render()

    print()
    if _fails:
        print(f"실패 {len(_fails)}건: {', '.join(_fails)}")
        raise SystemExit(1)
    print("모든 검사 통과 — 엔진은 클래식 3단 + 가운데 액션 고정")


if __name__ == "__main__":
    main()
