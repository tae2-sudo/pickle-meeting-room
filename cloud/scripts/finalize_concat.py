#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""클라우드 10샤드 정식 — 샤드 MP4 concat(-c copy) + finalize_loudness 1패스 + 검산 (E6 / P24, 2026-12-30)

  1) 샤드 0..N-1 존재 확인 → 각 샤드 ffprobe (해상도·fps·픽셀포맷·profile·timebase·SAR·색공간·오디오 파라미터·패킷 수)
  2) 모든 샤드 시그니처가 일치하면 **`concat -c copy`** (무손실·고속)
     불일치하면(P15 probe 안전 폴백) 자동으로 동일 파라미터 재인코딩 concat + `concat_fallback` 기록
  3) **loudnorm 은 최종 1회만**: 엔진 `render_longform.finalize_loudness(out, job, tag="본편")` 1패스
     (엔진 import 불가 시 ffmpeg loudnorm 1패스 폴백 + 기록)
  4) 검산 불변식: 최종 패킷 수 == Σ 샤드 패킷 수 (copy 경로), 최종 길이 ≈ Σ 샤드 길이,
     해상도/fps/pix_fmt/오디오 스펙 일치, I=-14.5±0.4 LUFS · TP ≤ -2.0 (엔진 기본)
  5) `final_report.json` 저장: 샤드별 probe·합계·최종·finalize 요약·fallback 여부

사용:
  python3 finalize_concat.py --n 10 --parts parts --out out/longform_final.mp4 \
      --job cloud/inputs/EP09_60/job.json --engine-dir cloud/engine
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

TARGET_I = -14.5
TARGET_TP = -2.0
TOL_I = 0.4


def _run(cmd: list[str], **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def probe_json(args: list[str]) -> dict:
    r = _run(["ffprobe", "-v", "error"] + args + ["-of", "json"])
    try:
        return json.loads(r.stdout or "{}")
    except Exception:  # noqa: BLE001
        return {"raw": r.stdout, "err": r.stderr[-300:]}


def probe_media(path: Path) -> dict:
    fmt = probe_json(["-show_entries", "format=duration,size,bit_rate", str(path)]).get("format", {})
    v = (probe_json(["-select_streams", "v:0", "-show_entries",
                     "stream=codec_name,profile,width,height,pix_fmt,r_frame_rate,avg_frame_rate,"
                     "time_base,sample_aspect_ratio,color_range,color_space,color_transfer,color_primaries",
                     str(path)]).get("streams") or [{}])[0]
    a = (probe_json(["-select_streams", "a:0", "-show_entries",
                     "stream=codec_name,sample_rate,channels,channel_layout,bit_rate",
                     str(path)]).get("streams") or [{}])[0]
    pk = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
               "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(path)])
    try:
        packets = int((pk.stdout or "").strip().split(",")[0])
    except Exception:  # noqa: BLE001
        packets = None
    try:
        duration = float(fmt.get("duration"))
    except (TypeError, ValueError):
        duration = None
    return {"path": str(path), "duration": duration, "size": int(fmt.get("size") or 0),
            "video": v, "audio": a, "packets": packets}


def signature(p: dict) -> tuple:
    v, a = p.get("video") or {}, p.get("audio") or {}
    return (
        v.get("codec_name"), v.get("profile"), v.get("width"), v.get("height"), v.get("pix_fmt"),
        v.get("r_frame_rate"), v.get("time_base"), v.get("sample_aspect_ratio"),
        v.get("color_range"), v.get("color_space"), v.get("color_transfer"), v.get("color_primaries"),
        a.get("codec_name"), a.get("sample_rate"), a.get("channels"), a.get("channel_layout"),
    )


SIG_FIELDS = ["video.codec_name", "video.profile", "video.width", "video.height", "video.pix_fmt",
              "video.r_frame_rate", "video.time_base", "video.sample_aspect_ratio",
              "video.color_range", "video.color_space", "video.color_transfer", "video.color_primaries",
              "audio.codec_name", "audio.sample_rate", "audio.channels", "audio.channel_layout"]


def compare_signatures(parts: list[dict]) -> list[str]:
    """샤드 간 스펙 차이 목록 반환 (빈 리스트 = 전부 일치 → -c copy 가능)."""
    diffs = []
    base = parts[0]
    for i, p in enumerate(parts[1:], 1):
        sb, sp = signature(base), signature(p)
        for fname, x, y in zip(SIG_FIELDS, sb, sp):
            if x != y:
                diffs.append(f"shard0 vs shard{i} {fname}: {x!r} != {y!r}")
    return diffs


def _load_engine(engine_dir: Path):
    """엔진 render_longform.py 를 경로에서 직접 로드 (sys.path 오염 최소화)."""
    rl = engine_dir / "render_longform.py"
    if not rl.exists():
        return None
    try:
        if str(engine_dir) not in sys.path:
            sys.path.insert(0, str(engine_dir))
        spec = importlib.util.spec_from_file_location("cloud_render_longform", str(rl))
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        sys.modules["cloud_render_longform"] = mod
        spec.loader.exec_module(mod)
        return mod
    except Exception as e:  # noqa: BLE001
        print(f"[warn] 엔진 로드 실패 ({engine_dir}/render_longform.py): {type(e).__name__}: {e}")
        return None


def _ffmpeg_loudnorm_1pass(mp4: Path, target_i: float, target_tp: float) -> dict:
    tmp = mp4.with_name(mp4.stem + ".ln_tmp" + mp4.suffix)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp4),
           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
           "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA=11",
           "-movflags", "+faststart", str(tmp)]
    r = _run(cmd)
    if r.returncode != 0 or not tmp.exists():
        return {"ok": False, "mode": "ffmpeg-loudnorm-1pass", "error": (r.stderr or "")[-300:]}
    tmp.replace(mp4)
    return {"ok": True, "mode": "ffmpeg-loudnorm-1pass", "attempts": 1}


def concat_copy(parts: list[Path], list_file: Path, out: Path) -> subprocess.CompletedProcess:
    list_file.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    return _run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                 "-i", str(list_file), "-c", "copy", "-movflags", "+faststart", str(out)])


def concat_reencode(parts: list[Path], list_file: Path, out: Path, fps: str = "24/1") -> subprocess.CompletedProcess:
    list_file.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    return _run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                 "-i", str(list_file), "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                 "-pix_fmt", "yuv420p", "-r", fps, "-c:a", "aac", "-b:a", "192k",
                 "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)])


def finalize(n: int, parts_dir: Path, out: Path, job_path: Path | None = None,
             engine_dir: Path | None = None, loudnorm: bool = True,
             allow_reencode_fallback: bool = True, report_path: Path | None = None,
             target_i: float = TARGET_I, target_tp: float = TARGET_TP) -> dict:
    out.parent.mkdir(parents=True, exist_ok=True)
    parts = [parts_dir / f"shard_{i}.mp4" for i in range(n)]
    missing = [str(p) for p in parts if not p.exists()]
    if missing:
        return {"ok": False, "error": "missing shards", "missing": missing}

    t0 = time.time()
    probes = [probe_media(p) for p in parts]
    diffs = compare_signatures(probes)
    sum_packets = sum((p["packets"] or 0) for p in probes)
    sum_dur = sum((p["duration"] or 0.0) for p in probes)
    list_file = out.parent / "concat_list.txt"

    fallback = {"used": False, "reasons": []}
    mode = "copy"
    r = concat_copy(parts, list_file, out)
    if r.returncode != 0 or not out.exists() or diffs:
        if diffs:
            fallback["reasons"] = diffs
        elif r.returncode != 0:
            fallback["reasons"] = [f"concat -c copy rc={r.returncode}: {(r.stderr or '')[-200:]}"]
        if not allow_reencode_fallback:
            return {"ok": False, "error": "concat-copy failed/mismatch", "diffs": diffs,
                    "stderr": (r.stderr or "")[-400:]}
        fps = str((probes[0].get("video") or {}).get("r_frame_rate") or "24/1")
        r2 = concat_reencode(parts, list_file, out, fps=fps)
        if r2.returncode != 0 or not out.exists():
            return {"ok": False, "error": "reencode fallback failed", "diffs": diffs,
                    "stderr": (r2.stderr or "")[-400:]}
        fallback["used"] = True
        mode = "reencode"
    concat_s = round(time.time() - t0, 2)

    # ── loudnorm 1패스 ──
    fin = None
    loud_s = 0.0
    if loudnorm:
        t1 = time.time()
        job = {"normalize": True}
        if job_path and job_path.exists():
            try:
                job = json.loads(job_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                pass
        job["normalize"] = True
        mod = _load_engine(engine_dir) if engine_dir else None
        if mod is not None and hasattr(mod, "finalize_loudness"):
            try:
                raw = mod.finalize_loudness(out, job, tag="본편")
                fin = {k: raw.get(k) for k in ("ok", "attempts", "gain", "lim", "before", "after",
                                                "target_i", "target_tp", "mode")}
                fin["engine"] = "render_longform.finalize_loudness"
            except Exception as e:  # noqa: BLE001
                fin = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        if fin is None or fin.get("ok") is False:
            fb = _ffmpeg_loudnorm_1pass(out, target_i, target_tp)
            fb["engine_fallback"] = True
            fin = fb
        loud_s = round(time.time() - t1, 2)

    # ── 최종 검산 ──
    final = probe_media(out)
    checks = {"spec_diff_count": len(diffs), "mode": mode, "fallback": fallback}
    ok = True
    if final["packets"] is not None and mode == "copy":
        checks["packets_expected"] = sum_packets
        checks["packets_final"] = final["packets"]
        checks["packets_match"] = (final["packets"] == sum_packets)
        ok = ok and checks["packets_match"]
    if final["duration"] is not None and sum_dur > 0:
        diff_s = abs(final["duration"] - sum_dur)
        checks["duration_sum_shards"] = round(sum_dur, 3)
        checks["duration_final"] = round(final["duration"], 3)
        checks["duration_diff_s"] = round(diff_s, 3)
        checks["duration_match"] = diff_s <= (0.25 if mode == "copy" else 0.75)
        ok = ok and checks["duration_match"]
    if fin and fin.get("after"):
        try:
            iv = float(fin["after"].get("input_i"))
            tv = float(fin["after"].get("input_tp"))
            checks["i_after"] = iv
            checks["tp_after"] = tv
            checks["i_ok"] = abs(iv - target_i) <= TOL_I
            checks["tp_ok"] = tv <= target_tp + 0.05
            ok = ok and checks["i_ok"] and checks["tp_ok"]
        except (TypeError, ValueError):
            pass

    rep = {
        "ok": bool(ok),
        "n_shards": n,
        "concat_s": concat_s,
        "loudnorm_s": loud_s,
        "mode": mode,
        "concat_fallback": fallback,
        "checks": checks,
        "finalize": fin,
        "shards": [{"duration": p["duration"], "packets": p["packets"], "size": p["size"]} for p in probes],
        "ffprobe": {"format": {"duration": final["duration"], "size": final["size"]},
                    "video": final["video"], "audio": final["audio"], "packets": final["packets"]},
    }
    rp = report_path or (out.parent / "final_report.json")
    rp.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    rep["report_path"] = str(rp)
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="클라우드 샤드 concat + finalize_loudness 1패스 + 검산")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--parts", default="parts")
    ap.add_argument("--out", default="out/longform_final.mp4")
    ap.add_argument("--job", default="", help="원본 job JSON (finalize_loudness tp_target 등)")
    ap.add_argument("--engine-dir", default="", help="render_longform.py 가 있는 엔진 폴더")
    ap.add_argument("--no-loudnorm", action="store_true")
    ap.add_argument("--no-reencode-fallback", action="store_true")
    ap.add_argument("--report", default="")
    a = ap.parse_args(argv)
    eng = Path(a.engine_dir) if a.engine_dir else None
    if eng is None:
        for cand in (Path("cloud/engine"), Path("bench10/engine")):
            if (cand / "render_longform.py").exists():
                eng = cand
                break
    rep = finalize(a.n, Path(a.parts), Path(a.out), Path(a.job) if a.job else None, eng,
                   loudnorm=not a.no_loudnorm, allow_reencode_fallback=not a.no_reencode_fallback,
                   report_path=Path(a.report) if a.report else None)
    print(json.dumps({k: rep.get(k) for k in ("ok", "error", "mode", "concat_s", "loudnorm_s",
                                               "checks", "finalize") if k in rep}, ensure_ascii=False))
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
