#!/usr/bin/env python3
"""changed_scenes_diff.py - Extract before/after comparison sheet for modified scenes."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat
except ImportError:
    sys.stderr.write(
        "ERROR: Pillow(PIL)가 설치되어 있지 않습니다. `pip install Pillow` 후 다시 실행하세요.\n"
    )
    sys.exit(1)

FONT_CANDIDATES = [
    "/workspace/pickle-meeting-room/render/fonts/Pretendard-Bold.otf",
    "./fonts/Pretendard-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def _run_ffmpeg(args: list[str]) -> subprocess.CompletedProcess[str]:
    for a in args:
        if "soxr" in str(a).lower():
            raise ValueError(f"Forbidden resampler 'soxr' detected in ffmpeg args: {args}")
    cmd = ["ffmpeg", *args]
    return subprocess.run(cmd, capture_output=True, text=True)


def _load_font(size: int = 20) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def extract_frame(mp4: str, t: float, png_path: str) -> bool:
    """Extract a single video frame at timestamp `t` (no audio decoding)."""
    t_clamped = max(0.0, float(t))
    out_p = Path(png_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    args = [
        "-y",
        "-loglevel",
        "error",
        "-ss",
        f"{t_clamped:.3f}",
        "-i",
        str(mp4),
        "-an",
        "-frames:v",
        "1",
        str(out_p),
    ]
    proc = _run_ffmpeg(args)
    return proc.returncode == 0 and out_p.is_file() and out_p.stat().st_size > 0


def scenes_from_job(
    job_path: str,
    only_ids: list[str] | set[str] | None = None,
    durations: dict[str, float] | None = None,
    default_dur: float = 3.0,
) -> list[dict[str, Any]]:
    """Compute scene timestamps from a job.json file."""
    with open(job_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    raw_scenes = data.get("scenes", [])
    if not isinstance(raw_scenes, list):
        raise ValueError("job.json의 'scenes' 필드가 리스트가 아닙니다.")

    dur_map = durations or {}
    filter_set = {s.strip() for s in only_ids if s.strip()} if only_ids else None

    result: list[dict[str, Any]] = []
    cur_t = 0.0
    for idx, sc in enumerate(raw_scenes):
        if not isinstance(sc, dict):
            continue
        sc_id = str(sc.get("id") or f"S{idx + 1:02d}")
        if "seconds" in sc and sc["seconds"] is not None:
            dur = float(sc["seconds"])
        elif "duration" in sc and sc["duration"] is not None:
            dur = float(sc["duration"])
        elif sc_id in dur_map:
            dur = float(dur_map[sc_id])
        else:
            dur = float(default_dur)

        if filter_set is None or sc_id in filter_set:
            result.append({"id": sc_id, "t0": round(cur_t, 4), "dur": round(dur, 4)})
        cur_t += dur

    return result


def scenes_from_changed_json(path: str) -> list[dict[str, Any]]:
    """Load scenes directly from a changed_scenes.json file."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    items = data.get("changed", []) if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("changed_scenes.json의 'changed' 필드가 리스트가 아닙니다.")

    result: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        sc_id = str(item.get("id") or f"S{idx + 1:02d}")
        t0 = float(item.get("t0", 0.0))
        dur = float(item.get("dur", 3.0))
        result.append({"id": sc_id, "t0": round(t0, 4), "dur": round(dur, 4)})
    return result


def _resize_keep_aspect(img: Image.Image, target_w: int) -> Image.Image:
    w, h = img.size
    if w <= 0 or h <= 0:
        return img
    target_h = max(1, int(round(h * (target_w / float(w)))))
    return img.resize((target_w, target_h), Image.Resampling.LANCZOS)


def _calc_diff_ratio(img_a: Image.Image, img_b: Image.Image) -> float:
    ga = img_a.convert("L")
    gb = img_b.convert("L")
    if ga.size != gb.size:
        gb = gb.resize(ga.size, Image.Resampling.BILINEAR)
    diff = ImageChops.difference(ga, gb)
    stat = ImageStat.Stat(diff)
    return float(stat.mean[0]) / 255.0


def _make_placeholder(width: int, height: int, text: str) -> Image.Image:
    img = Image.new("RGB", (width, height), (40, 40, 40))
    draw = ImageDraw.Draw(img)
    font = _load_font(18)
    draw.text((16, max(8, height // 2 - 10)), text, fill=(220, 80, 80), font=font)
    return img


def build_sheet(
    old_mp4: str,
    new_mp4: str,
    scenes: list[dict[str, Any]],
    out_dir: str,
    width: int = 640,
    tag: str = "",
) -> dict[str, Any]:
    """Extract old/new frames per scene and build comparison sheet + JSON report."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    frames_dir = out_path / "_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    font = _load_font(20)
    label_h = 38
    divider_w = 6
    row_pad = 12
    default_h = int(round(width * 9 / 16))

    report: list[dict[str, Any]] = []
    rows: list[tuple[str, float, Image.Image, Image.Image]] = []

    for sc in scenes:
        sc_id = str(sc.get("id", "UNKNOWN"))
        t0 = float(sc.get("t0", 0.0))
        dur = float(sc.get("dur", 3.0))
        mid_t = t0 + (dur * 0.5)

        safe_id = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in sc_id)
        old_png = frames_dir / f"{safe_id}_old.png"
        new_png = frames_dir / f"{safe_id}_new.png"

        ok_old = extract_frame(old_mp4, mid_t, str(old_png))
        ok_new = extract_frame(new_mp4, mid_t, str(new_png))

        if ok_old:
            with Image.open(old_png) as im_old:
                old_img = _resize_keep_aspect(im_old.convert("RGB"), width)
        else:
            old_img = _make_placeholder(width, default_h, f"OLD MISSING ({sc_id})")

        if ok_new:
            with Image.open(new_png) as im_new:
                new_img = _resize_keep_aspect(im_new.convert("RGB"), width)
        else:
            new_img = _make_placeholder(width, default_h, f"NEW MISSING ({sc_id})")

        if ok_old and ok_new:
            diff_ratio = _calc_diff_ratio(old_img, new_img)
        else:
            diff_ratio = 1.0 if ok_old != ok_new else 0.0

        changed = diff_ratio >= 0.02

        report.append(
            {
                "id": sc_id,
                "t0": round(t0, 4),
                "dur": round(dur, 4),
                "old_t": round(mid_t, 4),
                "new_t": round(mid_t, 4),
                "old_frame": str(old_png) if ok_old else None,
                "new_frame": str(new_png) if ok_new else None,
                "diff_ratio": round(diff_ratio, 6),
                "changed": changed,
            }
        )
        rows.append((sc_id, mid_t, old_img, new_img))

    sheet_w = width * 2 + divider_w
    row_heights = [max(o.size[1], n.size[1]) + label_h + row_pad for _, _, o, n in rows]
    sheet_h = max(1, sum(row_heights)) if row_heights else 120

    sheet = Image.new("RGB", (sheet_w, sheet_h), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)

    y = 0
    for sc_id, mid_t, old_img, new_img in rows:
        prefix = f"[{tag}] " if tag else ""
        label = f"{prefix}{sc_id} (t={mid_t:.1f}s) — OLD(좌) / NEW(우)"
        draw.rectangle([0, y, sheet_w, y + label_h], fill=(38, 38, 42))
        draw.text((12, y + 8), label, fill=(245, 245, 245), font=font)

        img_y = y + label_h
        frame_h = max(old_img.size[1], new_img.size[1])
        sheet.paste(old_img, (0, img_y))
        sheet.paste(new_img, (width + divider_w, img_y))
        draw.rectangle(
            [width, img_y, width + divider_w - 1, img_y + frame_h],
            fill=(255, 200, 0),
        )
        y += label_h + frame_h + row_pad

    if not rows:
        draw.text((20, 48), "No scenes to compare.", fill=(220, 220, 220), font=font)

    sheet_path = out_path / "changed_scenes_diff.jpg"
    json_path = out_path / "changed_scenes_diff.json"

    sheet.save(sheet_path, format="JPEG", quality=92)
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    return {
        "sheet": str(sheet_path),
        "json": str(json_path),
        "count": len(report),
        "changed_count": sum(1 for r in report if r["changed"]),
        "report": report,
    }


def _make_solid_mp4(path: str, color: str, duration: float = 2.0) -> None:
    args = [
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s=320x180:d={duration}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-an",
        path,
    ]
    proc = _run_ffmpeg(args)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed creating {path}: {proc.stderr}")


def _run_selftest() -> int:
    passed = 0
    total = 4
    tmp = tempfile.mkdtemp(prefix="changed_scenes_diff_test_")
    try:
        old_mp4 = os.path.join(tmp, "old.mp4")
        new_mp4 = os.path.join(tmp, "new.mp4")
        out_dir = os.path.join(tmp, "out")

        _make_solid_mp4(old_mp4, "red", 2.0)
        _make_solid_mp4(new_mp4, "blue", 2.0)
        passed += 1

        scenes = [{"id": "S01", "t0": 0.0, "dur": 2.0}]
        res = build_sheet(old_mp4, new_mp4, scenes, out_dir, width=320, tag="TEST")

        if os.path.isfile(res["sheet"]):
            passed += 1
        if os.path.isfile(res["json"]):
            passed += 1
        if res["report"] and res["report"][0]["diff_ratio"] > 0.02:
            passed += 1

        if passed == total:
            print(f"SELFTEST PASS {passed}/{total}")
            return 0
        print(f"SELFTEST FAIL {passed}/{total}")
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Build before/after comparison sheet for changed scenes."
    )
    p.add_argument("--old", help="Previous rendered MP4 path")
    p.add_argument("--new", help="New rendered MP4 path")
    p.add_argument("--job", help="Path to job.json")
    p.add_argument("--changed-json", help="Path to changed_scenes.json")
    p.add_argument("--only", help="Comma-separated scene IDs (e.g. S55,S58)")
    p.add_argument("--durations-json", help="Optional JSON map {scene_id: seconds}")
    p.add_argument("--default-dur", type=float, default=3.0, help="Default scene duration")
    p.add_argument("--out", default="./diff_out", help="Output directory")
    p.add_argument("--width", type=int, default=640, help="Thumbnail width per side")
    p.add_argument("--tag", default="", help="Optional label tag")
    p.add_argument("--selftest", action="store_true", help="Run self-test")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.selftest:
        return _run_selftest()

    if not args.old or not args.new:
        sys.stderr.write("ERROR: --old 와 --new MP4 경로가 필요합니다.\n")
        return 2

    if args.changed_json:
        scenes = scenes_from_changed_json(args.changed_json)
    elif args.job:
        durations = None
        if args.durations_json:
            with open(args.durations_json, "r", encoding="utf-8") as f:
                durations = json.load(f)
        only_ids = args.only.split(",") if args.only else None
        scenes = scenes_from_job(
            args.job,
            only_ids=only_ids,
            durations=durations,
            default_dur=args.default_dur,
        )
    else:
        sys.stderr.write("ERROR: --job 또는 --changed-json 중 하나를 지정하세요.\n")
        return 2

    res = build_sheet(
        args.old,
        args.new,
        scenes,
        args.out,
        width=args.width,
        tag=args.tag,
    )
    print(
        f"OK: sheet={res['sheet']} json={res['json']} "
        f"scenes={res['count']} changed={res['changed_count']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
