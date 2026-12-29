#!/usr/bin/env python3
"""Roll-form cloud parallel-render benchmark (temp, 2026-12-30).

Reproduces the ffmpeg encoding path of render/render_longform.py:
  - 1280x720 @ 24fps, 7.0s per scene (168 frames) — EP20 v4 tablet render was 62 scenes / ~13.5 min (810 s)
  - per-scene video: raw frames -> libx264 -preset veryfast -crf 20 -pix_fmt yuv420p
  - per-scene mux:   aac -aac_coder fast -b:a 192k -ar 48000 -ac 2 -movflags +faststart
  - shard assembly:   ffmpeg concat demuxer -c copy (same as render_longform)
Camera: EP20 uses a push 1.00 -> 1.06 Ken Burns per scene; here zoompan does the same push.

Usage:
  python3 bench_longform.py --start-index 0 --count 15 --out out --label shard-0
  python3 bench_longform.py --start-index 0 --count 60 --out out --label single60
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ASSETS = HERE.parent / "bench_assets"


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"cmd failed rc={p.returncode}: {' '.join(cmd)}\n{p.stderr[-800:]}")
    return p


def ffprobe_json(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        return {}
    return json.loads(p.stdout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start-index", type=int, default=0)
    ap.add_argument("--count", type=int, default=15)
    ap.add_argument("--total-scenes", type=int, default=60)
    ap.add_argument("--seconds", type=float, default=7.0)
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--assets-dir", default=str(DEFAULT_ASSETS))
    ap.add_argument("--out", default="out")
    ap.add_argument("--label", default="shard")
    ap.add_argument("--no-concat", action="store_true")
    args = ap.parse_args()

    t_script_start = time.perf_counter()
    assets = Path(args.assets_dir)
    imgs = sorted(assets.glob("S*.png"))
    audio = assets / "voice_7s.m4a"
    if not imgs or not audio.exists():
        print(f"missing assets in {assets}", file=sys.stderr)
        sys.exit(2)

    out = Path(args.out)
    scenes_dir = out / "scenes"
    scenes_dir.mkdir(parents=True, exist_ok=True)
    nframes = int(round(args.seconds * args.fps))
    W, H, fps = args.width, args.height, args.fps

    report = {
        "label": args.label,
        "started_at": now_iso(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
        "ffmpeg": subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.splitlines()[0],
        "params": {"start_index": args.start_index, "count": args.count, "seconds": args.seconds,
                   "fps": fps, "size": f"{W}x{H}", "vcodec": "libx264 veryfast crf20",
                   "acodec": "aac fast 192k 48k stereo"},
        "scenes": [],
        "phases": {},
    }

    t_loop0 = time.perf_counter()
    scene_files = []
    for n in range(args.count):
        gidx = args.start_index + n
        sid = f"S{gidx + 1:02d}"
        img = imgs[gidx % len(imgs)]
        tmp_v = scenes_dir / f"{sid}.v.mp4"
        scene_mp4 = scenes_dir / f"{sid}.mp4"

        # --- 1) video encode (same encoder args as render_longform._enc_vargs normal) ---
        vf = (f"zoompan=z='1.0+0.06*(on/{nframes - 1})'"
              f":x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.42'"
              f":d={nframes}:s={W}x{H}:fps={fps},format=yuv420p")
        t0 = time.perf_counter()
        run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(img),
             "-vf", vf, "-frames:v", str(nframes), "-an",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", str(tmp_v)])
        t1 = time.perf_counter()
        # --- 2) audio mux per scene (aac fast 192k, faststart) ---
        run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
             "-i", str(tmp_v), "-i", str(audio),
             "-map", "0:v:0", "-map", "1:a:0", "-t", f"{args.seconds}",
             "-c:v", "copy", "-c:a", "aac", "-aac_coder", "fast", "-b:a", "192k",
             "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(scene_mp4)])
        t2 = time.perf_counter()
        tmp_v.unlink(missing_ok=True)
        scene_files.append(scene_mp4)
        report["scenes"].append({
            "id": sid, "image": img.name, "encode_s": round(t1 - t0, 3),
            "mux_s": round(t2 - t1, 3), "total_s": round(t2 - t0, 3),
            "size_bytes": scene_mp4.stat().st_size,
        })
        if (n + 1) % 5 == 0 or n == args.count - 1:
            print(f"[{args.label}] scene {n + 1}/{args.count} {sid} "
                  f"enc={t1 - t0:.2f}s mux={t2 - t1:.2f}s", flush=True)
    t_loop1 = time.perf_counter()
    report["phases"]["scenes_total_s"] = round(t_loop1 - t_loop0, 3)
    report["phases"]["python_loop_startup_s"] = round(t_loop0 - t_script_start, 3)

    shard_out = out / f"{args.label}.mp4"
    if not args.no_concat and len(scene_files) > 1:
        lst = scenes_dir / "concat.txt"
        with open(lst, "w") as f:
            for p in scene_files:
                f.write("file '%s'\n" % p.resolve())
        t0 = time.perf_counter()
        run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(shard_out)])
        t1 = time.perf_counter()
        report["phases"]["concat_s"] = round(t1 - t0, 3)
    elif len(scene_files) == 1:
        shard_out = scene_files[0]

    report["output"] = {"path": str(shard_out), "size_bytes": shard_out.stat().st_size}
    probe = ffprobe_json(shard_out)
    fmt = probe.get("format", {})
    vid = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), {})
    aud = next((s for s in probe.get("streams", []) if s.get("codec_type") == "audio"), {})
    report["output"].update({
        "duration_s": float(fmt.get("duration", 0) or 0),
        "bit_rate": fmt.get("bit_rate"),
        "vcodec": f"{vid.get('codec_name')} {vid.get('width')}x{vid.get('height')} {vid.get('r_frame_rate')} {vid.get('pix_fmt')}",
        "acodec": f"{aud.get('codec_name')} {aud.get('sample_rate')} {aud.get('channels')}ch",
    })
    report["finished_at"] = now_iso()
    report["phases"]["script_total_s"] = round(time.perf_counter() - t_script_start, 3)
    enc_durs = [s["encode_s"] for s in report["scenes"]]
    report["phases"]["encode_sum_s"] = round(sum(enc_durs), 3)
    report["phases"]["encode_mean_s"] = round(sum(enc_durs) / max(1, len(enc_durs)), 3)

    rep_path = out / f"report_{args.label}.json"
    rep_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print("BENCH_REPORT " + json.dumps({k: report[k] for k in ("label", "phases", "output")}, ensure_ascii=False))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"\n### {args.label}\n```json\n{json.dumps({k: report[k] for k in ('phases', 'output')}, ensure_ascii=False, indent=1)}\n```\n")


if __name__ == "__main__":
    main()
