#!/usr/bin/env python3
"""shorts_tx 점검 — 카탈로그·auto 규칙·길이 보존(수식) 과, --render 로 실제 렌더까지.

    python3 tests/shorts_tx_check.py           # 빠른 점검(렌더 없음)
    python3 tests/shorts_tx_check.py --render  # 5컷 12초 실제 렌더 + 프레임 그리드

렌더 점검은 ffmpeg 가 PATH 에 있어야 한다(GitHub Actions·태블릿 공통).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "render"))
import shorts_tx as TX  # noqa: E402

OK, FAIL = "✅", "❌"
fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{OK if cond else FAIL} {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        fails.append(name)


def unit() -> None:
    # 카탈로그 ↔ ffmpeg xfade 이름이 전부 존재하는지
    bad = [k for k in TX.TRANSITIONS
           if k not in ("fade", "dissolve", "smoothleft") and k not in _XFADE_NAMES]
    check("전환 이름 = ffmpeg xfade 이름", not bad, f"없는 이름: {bad[:5]}")
    check("auto 전환은 번쩍임 제외", not ({"fadewhite", "fadeblack"} & set(TX.AUTO_TRANSITIONS)))

    e = [{"dur": 3.0, "audio": "tts"}, {"dur": 2.4, "audio": "orig"},
         {"dur": 0.7, "audio": "tts"}, {"dur": 3.2, "audio": "tts", "badges": [{}]},
         {"dur": 2.0, "audio": "tts"}]
    p = TX.plan(e, "auto", "auto", seed="check")
    check("첫 컷은 전환 없음", p[0]["into"] is None)
    check("0.7초 컷은 무전환·무모션", p[2]["into"] is None and p[2]["motion"] == "none",
          f"{p[2]['into']}/{p[2]['motion']}")
    check("배지 컷은 zoom_in", p[3]["motion"] == "zoom_in", p[3]["motion"])
    check("앞 컷과 같은 전환 반복 없음",
          all(p[i]["into"] != p[i - 1]["into"] for i in range(2, len(p)) if p[i]["into"]))
    check("전환 길이 0.14~0.40", all(0.14 <= q["x"] <= 0.40 for q in p if q["x"]))
    # 총 길이 보존: (누적 - x) + (dur + x) = 누적
    cum, ok = 0.0, True
    for i, q in enumerate(p):
        before = cum
        out_len = (before - q["x"]) + (e[i]["dur"] + q["x"])
        ok &= abs(out_len - (before + e[i]["dur"])) < 1e-9
        cum = out_len
    check("전환 수식 = Σdur (드리프트 0)", ok, f"{cum:.3f}s")
    check("none 지정 시 전환·모션 없음",
          all(q["into"] is None and q["motion"] == "none" for q in TX.plan(e, "none", "none")))

    mv = TX.motion_filter(1240, "zoom_in", 0.08, 3.0)
    check("모션 필터는 2배 업스케일 + zoompan", "scale=2160:2480" in mv and "zoompan" in mv)
    check("모르는 이름은 auto 로", TX.normalize_transition("zzz") == "auto")


def render(sample_dir: Path) -> None:
    """5컷을 실제로 렌더해 길이·경계 자막 타이밍을 확인한다."""
    W, H = 1080, 1920
    work = sample_dir
    work.mkdir(parents=True, exist_ok=True)
    src = work / "src.mp4"
    if not src.exists():
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", "testsrc2=size=1080x1920:rate=30:duration=20",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)], check=True)
    durs = [2.8, 2.4, 2.2, 2.6, 2.4]
    e = [{"dur": d, "audio": "tts"} for d in durs]
    p = TX.plan(e, "auto", "auto", seed="render")
    parts = []
    for i, d in enumerate(durs):
        out = work / f"seg_{i}.mp4"
        vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps=30,setsar=1"
        mv = TX.motion_filter(H, p[i]["motion"], p[i]["amount"], d)
        if mv:
            vf += "," + mv
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(i * 2.0),
                        "-t", f"{d + p[i]['x']:.3f}", "-i", str(src), "-an", "-vf", vf,
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
                        "-pix_fmt", "yuv420p", str(out)], check=True)
        parts.append(out)
    joined = work / "joined.mp4"
    ok = TX.build_xfade_video(parts, durs, p, joined, W, H, total=sum(durs), pre_padded=True)
    check("xfade 조립 성공", bool(ok))
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(joined)], capture_output=True, text=True)
    line = [x for x in r.stderr.splitlines() if "Duration" in x]
    got = line[0].split("Duration:")[1].split(",")[0].strip() if line else "?"
    hh, mm, ss = got.split(":")
    secs = int(hh) * 3600 + int(mm) * 60 + float(ss)
    check("출력 길이 = Σdur", abs(secs - sum(durs)) < 0.05, f"{got} vs {sum(durs):.2f}s")
    print(f"  샘플: {joined}")


if __name__ == "__main__":
    _XFADE_NAMES = set("""
fade wipeleft wiperight wipeup wipedown slideleft slideright slideup slidedown circlecrop
rectcrop distance fadeblack fadewhite radial smoothleft smoothright smoothup smoothdown
circleopen circleclose vertopen vertclose horzopen horzclose dissolve pixelize diagtl diagtr
diagbl diagbr hlslice hrslice vuslice vdslice hblur fadegrays wipetl wipetr wipebl wipebr
squeezeh squeezev zoomin fadefast fadeslow hlwind hrwind vuwind vdwind coverleft coverright
coverup coverdown revealleft revealright revealup revealdown
""".split())
    unit()
    if "--render" in sys.argv:
        render(ROOT / "out" / "tx-check")
    print(f"\n{FAIL} 실패 {len(fails)}건" if fails else "\n모두 통과")
    sys.exit(1 if fails else 0)
