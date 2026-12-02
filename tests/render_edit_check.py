#!/usr/bin/env python3
"""쇼츠 편집 엔진 점검 — 다중 컷 구간 · 크롭/확대 · 원본 소리 · 줄별 수정 자막.

실제 render/render_shorts.py 를 그대로 불러(엔진 경로 그대로) 돌린다.
TTS 는 Gemini 키 없이도 돌도록 합성음을 대신 넣는다(테스트 전용 몽키패치).

    python3 tests/render_edit_check.py [--fx fancy|normal] [--no-cuts]

결과: out/editcheck/ 안에 shorts_final.mp4 · thumb.png · frame_XX.png
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "render"))

import render_shorts as R  # noqa: E402

OUT = ROOT / "out" / "editcheck"
SRC = OUT / "_src"


def sh(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"명령 실패: {' '.join(cmd[:6])}…\n{r.stderr[-1200:]}")


def make_source(dst: Path, secs: float = 40.0) -> Path:
    """16:9 원본 — 아래쪽에 '방송사 로고' 띠(빨간 박스)를 박아 크롭이 보이게 한다."""
    if dst.exists() and R.probe_duration(dst) > secs - 1:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    sh([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={secs}",
        "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={secs}",
        "-vf", "drawbox=x=0:y=640:w=1280:h=80:color=red@0.85:t=fill,"
               "drawbox=x=40:y=80:w=300:h=90:color=white@0.8:t=fill",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-shortest", str(dst),
    ])
    return dst


def fake_tts(script: str, voice: str, channel: str, out_wav: Path, trim: bool = True) -> None:
    """테스트용 TTS — 글자 수에 맞춘 길이의 말소리 비슷한 합성음."""
    secs = max(3.0, len(script) / 5.2)
    sh([
        "ffmpeg", "-y", "-f", "lavfi",
        "-i", f"sine=frequency=220:beep_factor=3:sample_rate=24000:duration={secs:.2f}",
        "-af", "volume=0.35", str(out_wav),
    ])
    print(f"[test] fake tts {secs:.2f}s")


def local_sources(source_url: str, work_dir: Path, allow_placeholder: bool, duration: float) -> list[Path]:
    """테스트 — 네트워크 없이 로컬 원본 파일을 그대로 '다운로드'한 것으로 친다."""
    dst = work_dir / "source_00.mp4"
    shutil.copyfile(source_url, dst)
    return [dst]


def run(name: str, job: dict, frames: list[float]) -> Path:
    out_dir = OUT / name
    out_dir.mkdir(parents=True, exist_ok=True)
    R.OUT_DIR = out_dir
    R.synthesize_tts = fake_tts  # type: ignore[assignment]
    R.download_sources = local_sources  # type: ignore[assignment]
    job_path = out_dir / "job.json"
    job_path.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.argv = ["render_shorts.py", str(job_path)]
    R.main()
    mp4 = out_dir / "shorts_final.mp4"
    for i, t in enumerate(frames):
        sh(["ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", str(mp4), "-vframes", "1",
            str(out_dir / f"frame_{i:02d}.png")])
    print(f"[test] {name}: {mp4} ({R.probe_duration(mp4):.2f}s)")
    return mp4


def main() -> None:
    fx = "normal" if "--fx" in sys.argv and sys.argv[sys.argv.index("--fx") + 1] == "normal" else "fancy"
    with_cuts = "--no-cuts" not in sys.argv
    src = make_source(SRC / "source_00.mp4")
    subs = "\n".join([
        "여기가 진짜 시작인데",
        "로고 잘렸나 확인",
        "세 번째 컷 자막",
    ])
    script = "이 장면은 실제로 있었던 일인데요. 방송사 로고를 지우고 자막을 새로 얹었습니다. 마지막 컷까지 확인해 보세요."
    job = {
        "channel": "kr",
        "top_line1": "편집 엔진 점검",
        "top_line2": "컷 · 크롭 · 원본 소리",
        "script": script,
        "subs": subs,
        "source_url": str(src),
        "bgm": "none",
        "fx": fx,
        "crop": {"top": 4, "bottom": 16, "left": 3, "right": 3},
        "zoom": 1.2,
        "orig_volume": 65,
    }
    if with_cuts:
        job["cuts"] = [
            {"start": "0:02", "end": "0:06", "volume": 80},
            {"start": "0:12", "end": "0:16"},
            {"start": "0:25", "end": "0:29", "volume": 40},
        ]
    frames = [1.0, 3.0, 6.0, 9.0, 11.0]
    mp4 = run("fancy" if fx == "fancy" else "normal", job, frames)
    print(f"\n결과: {mp4}")
    print(f"프레임: {mp4.parent}/frame_*.png")


if __name__ == "__main__":
    main()
