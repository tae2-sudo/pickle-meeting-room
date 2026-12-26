#!/usr/bin/env python3
"""『엑스의 고백』 롱폼 렌더 엔진 공용 모듈 render_common.py (Python 3.10+, 표준 라이브러리 전용)."""

from __future__ import annotations

import argparse
import array
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 상수 (2026-12-26 태쁘님 확정)
# ---------------------------------------------------------------------------
COMMON_VERSION = "1.0.0"
TTS_MODEL_DEFAULT = "gemini-3.8-flash-tts"
TTS_VOICE_DEFAULT = "Algenib"
TTS_ATEMPO_DEFAULT = 1.10
TTS_STOP_SILENCE_DEFAULT = 0.35   # 초
STOP_SILENCE_DB_DEFAULT = -42.0
AUDIO_SR = 48000
LOUDNORM_I = -14.5
LOUDNORM_TP = -2.0          # 반드시 <= -1.0 dBTP
LOUDNORM_LRA = 11.0
PREVIEW540_VF = "scale=960:540:flags=lanczos"
SCENE_CACHE_DIRNAME = "scene"
TTS_CACHE_DIRNAME = "tts"
OUTRO_CACHE_DIRNAME = "outro"
MANIFEST_NAME = "manifest.json"
CACHE_LRU_MAX_GB = 18.0       # 15~20GB 사이
CACHE_FREE_MIN_GB = 12.0      # 여유공간 하한 10~15GB
NOSUB_ALWAYS_KEEP = True

_SOXR_RE = re.compile(r"soxr", re.IGNORECASE)


# ---------------------------------------------------------------------------
# 해시 / 경로 유틸
# ---------------------------------------------------------------------------
def _stable_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha1_short(obj_or_str: Any, n: int = 20) -> str:
    if isinstance(obj_or_str, (dict, list, tuple)):
        data = _stable_json(obj_or_str).encode("utf-8")
    elif isinstance(obj_or_str, bytes):
        data = obj_or_str
    else:
        data = str(obj_or_str).encode("utf-8")
    return hashlib.sha1(data).hexdigest()[:n]


def file_sha256(path: str | Path, limit: int | None = None) -> str:
    p = Path(path)
    h = hashlib.sha256()
    remaining = limit
    with p.open("rb") as f:
        while True:
            chunk_size = 1024 * 1024
            if remaining is not None:
                if remaining <= 0:
                    break
                chunk_size = min(chunk_size, remaining)
            buf = f.read(chunk_size)
            if not buf:
                break
            h.update(buf)
            if remaining is not None:
                remaining -= len(buf)
    return h.hexdigest()


def safe_relpath(path: str | Path, base: str | Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(base).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def cache_root(job: dict[str, Any] | None = None) -> Path:
    if job and job.get("cache_dir"):
        p = Path(str(job["cache_dir"])).expanduser()
    elif os.environ.get("LONGFORM_CACHE_DIR"):
        p = Path(os.environ["LONGFORM_CACHE_DIR"]).expanduser()
    else:
        p = Path("~/longform_cache").expanduser()
    return p


def scene_cache_dir(root: str | Path | None = None) -> Path:
    base = Path(root) if root is not None else cache_root()
    d = base / SCENE_CACHE_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def tts_cache_dir(root: str | Path | None = None) -> Path:
    base = Path(root) if root is not None else cache_root()
    d = base / TTS_CACHE_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------------------
# 캐시 키
# ---------------------------------------------------------------------------
def tts_cache_key(
    text: str,
    voice: str,
    model: str | None = None,
    atempo: float = TTS_ATEMPO_DEFAULT,
    stop_silence: float = TTS_STOP_SILENCE_DEFAULT,
    style: str = "",
    engine: str = "gemini",
    clean: bool = False,
    channel: str = "",
    temperature: float | None = None,
    batch: int = 1,
) -> str:
    text_sha = hashlib.sha256((text or "").encode("utf-8")).hexdigest()
    payload = {
        "text_sha256": text_sha,
        "voice": str(voice),
        "model": str(model if model is not None else TTS_MODEL_DEFAULT),
        "atempo": round(float(atempo), 4),
        "stop_silence": round(float(stop_silence), 4),
        "style": str(style or ""),
        "engine": str(engine or "gemini"),
        "clean": bool(clean),
        "channel": str(channel or ""),
        "temperature": None if temperature is None else round(float(temperature), 4),
        "batch": int(batch),
    }
    return sha1_short(payload, n=20)


def scene_cache_key(
    engine_version: str,
    w: int,
    h: int,
    fps: float | int,
    preset: str = "",
    encoder: str = "",
    scene_gap: float = 0.0,
    sub_style: str = "",
    font: str = "",
    asset_sha: str = "",
    extra: dict[str, Any] | None = None,
) -> str:
    payload: dict[str, Any] = {
        "engine_version": str(engine_version),
        "w": int(w),
        "h": int(h),
        "fps": round(float(fps), 4),
        "preset": str(preset or ""),
        "encoder": str(encoder or ""),
        "scene_gap": round(float(scene_gap), 4),
        "sub_style": str(sub_style or ""),
        "font": str(font or ""),
        "asset_sha": str(asset_sha or ""),
    }
    if extra is not None:
        payload["extra"] = extra
    return sha1_short(payload, n=20)


def outro_cache_key(
    outro_sha: str,
    w: int,
    h: int,
    fps: float | int,
    vargs: list[str] | tuple[str, ...] | None = None,
    aargs: list[str] | tuple[str, ...] | None = None,
) -> str:
    payload = {
        "outro_sha": str(outro_sha),
        "w": int(w),
        "h": int(h),
        "fps": round(float(fps), 4),
        "vargs": list(vargs) if vargs else [],
        "aargs": list(aargs) if aargs else [],
    }
    return sha1_short(payload, n=20)


# ---------------------------------------------------------------------------
# 원자적 쓰기 / 파일 교체
# ---------------------------------------------------------------------------
def atomic_write_json(path: str | Path, obj: Any) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.parent / f".{p.name}.tmp"
    data = json.dumps(obj, ensure_ascii=False, indent=2)
    try:
        with tmp.open("w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    return p


def atomic_put_file(src: str | Path, dst: str | Path) -> Path:
    s = Path(src)
    d = Path(dst)
    d.parent.mkdir(parents=True, exist_ok=True)
    tmp = d.parent / f".{d.name}.tmp"
    try:
        if s.resolve().parent == d.resolve().parent:
            os.replace(s, d)
        else:
            shutil.copy2(s, tmp)
            with tmp.open("rb+") as f:
                os.fsync(f.fileno())
            os.replace(tmp, d)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    return d


def atomic_replace_dir_files(tmp_dir: str | Path, dst_dir: str | Path) -> Path:
    tdir = Path(tmp_dir)
    ddir = Path(dst_dir)
    ddir.mkdir(parents=True, exist_ok=True)
    for item in tdir.iterdir():
        target = ddir / item.name
        if item.is_file() or item.is_symlink():
            os.replace(item, target)
        elif item.is_dir():
            if target.exists():
                shutil.rmtree(target)
            os.replace(item, target)
    shutil.rmtree(tdir, ignore_errors=True)
    return ddir


# ---------------------------------------------------------------------------
# Manifest (단일 인덱스)
# ---------------------------------------------------------------------------
def _empty_manifest() -> dict[str, Any]:
    return {"version": 1, "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "entries": {}}


def manifest_path(root: str | Path | None = None) -> Path:
    base = Path(root) if root is not None else cache_root()
    return base / MANIFEST_NAME


def manifest_load(root: str | Path | None = None) -> dict[str, Any]:
    mp = manifest_path(root)
    if not mp.exists():
        return _empty_manifest()
    try:
        with mp.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or "entries" not in data or not isinstance(data["entries"], dict):
            return _empty_manifest()
        return data
    except Exception:
        return _empty_manifest()


def manifest_save(root: str | Path | None, man: dict[str, Any]) -> bool:
    try:
        man["version"] = 1
        man["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        atomic_write_json(manifest_path(root), man)
        return True
    except Exception:
        return False


def _entry_id(kind: str, key: str) -> str:
    return f"{kind}:{key}"


def manifest_register(
    root: str | Path | None,
    kind: str,
    key: str,
    rel_dir: str,
    size_bytes: int = 0,
    pinned_by: str | None = None,
    notes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = time.time()
    man = manifest_load(root)
    eid = _entry_id(kind, key)
    existing = man["entries"].get(eid)
    created_at = existing.get("created_at", now) if isinstance(existing, dict) else now
    entry = {
        "kind": str(kind),
        "key": str(key),
        "dir": str(rel_dir),
        "created_at": created_at,
        "last_used": now,
        "size_bytes": int(size_bytes),
        "pinned_by": pinned_by,
        "notes": notes if isinstance(notes, dict) else {},
    }
    man["entries"][eid] = entry
    manifest_save(root, man)
    return entry


def manifest_touch(root: str | Path | None, kind: str, key: str) -> bool:
    man = manifest_load(root)
    eid = _entry_id(kind, key)
    entry = man["entries"].get(eid)
    if not isinstance(entry, dict):
        return False
    entry["last_used"] = time.time()
    return manifest_save(root, man)


def manifest_pin(root: str | Path | None, keys: list[str] | set[str] | tuple[str, ...], job_id: str) -> int:
    man = manifest_load(root)
    count = 0
    kset = set(keys)
    for eid, entry in man["entries"].items():
        if eid in kset or entry.get("key") in kset:
            entry["pinned_by"] = str(job_id)
            count += 1
    if count:
        manifest_save(root, man)
    return count


def manifest_unpin(root: str | Path | None, job_id: str) -> int:
    man = manifest_load(root)
    count = 0
    for entry in man["entries"].values():
        if entry.get("pinned_by") == str(job_id):
            entry["pinned_by"] = None
            count += 1
    if count:
        manifest_save(root, man)
    return count


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def manifest_prune(
    root: str | Path | None,
    max_gb: float = CACHE_LRU_MAX_GB,
    free_min_gb: float = CACHE_FREE_MIN_GB,
    keep_keys: list[str] | set[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    base = Path(root) if root is not None else cache_root()
    base.mkdir(parents=True, exist_ok=True)
    man = manifest_load(base)
    entries = man["entries"]
    keep_set = set(keep_keys) if keep_keys else set()

    max_bytes = int(float(max_gb) * (1024 ** 3))
    free_min_bytes = int(float(free_min_gb) * (1024 ** 3))

    total_bytes = sum(int(e.get("size_bytes", 0)) for e in entries.values())

    candidates: list[tuple[float, str, dict[str, Any]]] = []
    for eid, entry in entries.items():
        if entry.get("pinned_by"):
            continue
        if eid in keep_set or entry.get("key") in keep_set:
            continue
        candidates.append((float(entry.get("last_used", 0.0)), eid, entry))

    candidates.sort(key=lambda x: x[0])

    removed = 0
    freed_bytes = 0

    def _free_bytes() -> int:
        try:
            return shutil.disk_usage(base).free
        except OSError:
            return free_min_bytes

    for _, eid, entry in candidates:
        need_size = total_bytes > max_bytes
        need_free = _free_bytes() < free_min_bytes
        if not need_size and not need_free:
            break
        rel_dir = entry.get("dir", "")
        target = base / rel_dir if rel_dir else None
        actual_size = int(entry.get("size_bytes", 0))
        if target is not None and target.exists():
            actual_size = max(actual_size, _dir_size_bytes(target))
            try:
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            except OSError:
                continue
        entries.pop(eid, None)
        removed += 1
        freed_bytes += actual_size
        total_bytes = max(0, total_bytes - int(entry.get("size_bytes", 0)))

    manifest_save(base, man)
    return {"removed": removed, "freed_bytes": freed_bytes, "kept": len(entries)}


# ---------------------------------------------------------------------------
# 오디오 / FFmpeg 가드 & 처리
# ---------------------------------------------------------------------------
def build_aac_args(bitrate: str = "192k") -> list[str]:
    return ["-c:a", "aac", "-aac_coder", "fast", "-b:a", str(bitrate), "-ar", str(AUDIO_SR), "-ac", "2"]


def assert_no_soxr(cmd_or_str: Any) -> None:
    if isinstance(cmd_or_str, (list, tuple)):
        text = " ".join(str(x) for x in cmd_or_str)
    else:
        text = str(cmd_or_str)
    if _SOXR_RE.search(text):
        raise RuntimeError(f"resampler=soxr is forbidden in ffmpeg args: {text}")


def apply_atempo(wav_path: str | Path, speed: float) -> bool:
    if abs(float(speed) - 1.0) < 0.01:
        return False
    p = Path(wav_path)
    if not p.exists():
        raise FileNotFoundError(f"wav not found: {p}")
    tmp = p.with_suffix(".tmp.wav")
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(p),
        "-filter:a", f"atempo={float(speed):.4f}",
        "-ar", str(AUDIO_SR),
        "-ac", "2",
        str(tmp),
    ]
    assert_no_soxr(cmd)
    try:
        subprocess.run(cmd, check=True)
        os.replace(tmp, p)
        return True
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def _read_wav_pcm16(path: Path) -> tuple[wave._wave_params, array.array]:
    with wave.open(str(path), "rb") as wf:
        params = wf.getparams()
        raw = wf.readframes(params.nframes)
    if params.sampwidth != 2:
        raise ValueError(f"Only 16-bit PCM WAV supported, got sampwidth={params.sampwidth}")
    samples = array.array("h")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    return params, samples


def _write_wav_pcm16(path: Path, params: wave._wave_params, samples: array.array) -> None:
    out_samples = array.array("h", samples)
    if sys.byteorder != "little":
        out_samples.byteswap()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(params.nchannels)
        wf.setsampwidth(params.sampwidth)
        wf.setframerate(params.framerate)
        wf.writeframes(out_samples.tobytes())


def stop_silence_trim(
    wav_path: str | Path,
    max_silence: float = TTS_STOP_SILENCE_DEFAULT,
    threshold_db: float = STOP_SILENCE_DB_DEFAULT,
    keep_tail_s: float | None = None,
) -> dict[str, Any]:
    p = Path(wav_path)
    params, samples = _read_wav_pcm16(p)
    sr = params.framerate
    nch = params.nchannels
    nframes = params.nframes
    before_s = nframes / float(sr) if sr > 0 else 0.0
    if nframes == 0 or sr <= 0:
        return {"before": before_s, "after": before_s, "trimmed": False}

    thresh = int(32767.0 * (10.0 ** (float(threshold_db) / 20.0)))
    last_active_frame = -1
    for i in range(nframes - 1, -1, -1):
        base = i * nch
        peak = 0
        for c in range(nch):
            v = abs(samples[base + c])
            if v > peak:
                peak = v
        if peak > thresh:
            last_active_frame = i
            break

    if last_active_frame < 0:
        return {"before": before_s, "after": before_s, "trimmed": False}

    tail_s = float(max_silence if keep_tail_s is None else keep_tail_s)
    keep_frames = last_active_frame + 1 + int(round(tail_s * sr))
    if keep_frames >= nframes:
        return {"before": before_s, "after": before_s, "trimmed": False}

    trimmed_samples = samples[: keep_frames * nch]
    tmp = p.with_suffix(".sil.wav")
    try:
        _write_wav_pcm16(tmp, params, trimmed_samples)
        os.replace(tmp, p)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise

    after_s = keep_frames / float(sr)
    return {"before": round(before_s, 4), "after": round(after_s, 4), "trimmed": True}


def tts_cut_gate(
    wav_path: str | Path,
    min_s: float = 0.25,
    peak_floor_db: float = -55.0,
) -> dict[str, Any]:
    p = Path(wav_path)
    if not p.exists():
        return {"ok": False, "reason": "file_missing", "seconds": 0.0}
    size = p.stat().st_size
    if size <= 1000:
        return {"ok": False, "reason": f"file_too_small:{size}", "seconds": 0.0}
    try:
        params, samples = _read_wav_pcm16(p)
    except Exception as exc:
        return {"ok": False, "reason": f"wav_read_error:{exc}", "seconds": 0.0}

    sr = params.framerate
    sec = params.nframes / float(sr) if sr > 0 else 0.0
    if sec < float(min_s):
        return {"ok": False, "reason": f"too_short:{sec:.3f}<{min_s}", "seconds": round(sec, 4)}

    peak = 0
    for s in samples:
        a = abs(s)
        if a > peak:
            peak = a
    peak_db = -120.0 if peak == 0 else 20.0 * math.log10(peak / 32767.0)
    if peak_db <= float(peak_floor_db):
        return {"ok": False, "reason": f"silent:{peak_db:.2f}dB<={peak_floor_db}dB", "seconds": round(sec, 4)}

    return {"ok": True, "reason": "ok", "seconds": round(sec, 4)}


# ---------------------------------------------------------------------------
# 씬 변경 매니페스트 / 아웃트로 캐시 / 무자막 원본 가드
# ---------------------------------------------------------------------------
def write_changed_scenes_manifest(out_dir: str | Path, changed: list[dict[str, Any]]) -> Path:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    target = d / "changed_scenes.json"
    payload = {
        "version": 1,
        "changed": [
            {
                "id": item.get("id"),
                "t0": item.get("t0"),
                "dur": item.get("dur"),
            }
            for item in changed
        ],
    }
    return atomic_write_json(target, payload)


def cached_outro_segment(
    outro_path: str | Path,
    w: int,
    h: int,
    fps: float | int,
    work: str | Path,
    root: str | Path | None = None,
    vargs: list[str] | None = None,
    aargs: list[str] | None = None,
) -> Path:
    src = Path(outro_path)
    if not src.exists():
        raise FileNotFoundError(f"outro not found: {src}")
    base = Path(root) if root is not None else cache_root()
    outro_sha = file_sha256(src)
    va = list(vargs) if vargs else ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p"]
    aa = list(aargs) if aargs else build_aac_args()
    key = outro_cache_key(outro_sha, w, h, fps, va, aa)
    rel_dir = f"{OUTRO_CACHE_DIRNAME}/{key}"
    dst_dir = base / rel_dir
    dst = dst_dir / "outro.mp4"
    if dst.exists() and dst.stat().st_size > 0:
        manifest_touch(base, "outro", key)
        return dst

    dst_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(work)
    work_dir.mkdir(parents=True, exist_ok=True)
    tmp_out = work_dir / f".outro_{key}.tmp.mp4"
    vf = f"scale={int(w)}:{int(h)}:force_original_aspect_ratio=decrease,pad={int(w)}:{int(h)}:(ow-iw)/2:(oh-ih)/2,fps={fps}"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-t", "8",
        "-vf", vf,
        *va,
        *aa,
        "-movflags", "+faststart",
        str(tmp_out),
    ]
    assert_no_soxr(cmd)
    try:
        subprocess.run(cmd, check=True)
        atomic_put_file(tmp_out, dst)
        manifest_register(base, "outro", key, rel_dir, size_bytes=dst.stat().st_size)
    finally:
        if tmp_out.exists():
            try:
                tmp_out.unlink()
            except OSError:
                pass
    return dst


def ensure_nosub(out_dir: str | Path) -> Path:
    return Path(out_dir) / "longform_nosub.mp4"


def nosub_guard(out_dir: str | Path, min_bytes: int = 10000) -> dict[str, Any]:
    p = ensure_nosub(out_dir)
    if not p.exists():
        return {"ok": False, "reason": "missing", "path": str(p), "size_bytes": 0, "has_video": False}
    size = p.stat().st_size
    if size < int(min_bytes):
        return {"ok": False, "reason": f"too_small:{size}<{min_bytes}", "path": str(p), "size_bytes": size, "has_video": False}
    has_video = False
    try:
        res = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=codec_type",
                "-of", "csv=p=0",
                str(p),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        has_video = "video" in (res.stdout or "")
    except Exception:
        has_video = False
    if not has_video:
        return {"ok": False, "reason": "no_video_stream", "path": str(p), "size_bytes": size, "has_video": False}
    return {"ok": True, "reason": "ok", "path": str(p), "size_bytes": size, "has_video": True}


# ---------------------------------------------------------------------------
# 셀프테스트
# ---------------------------------------------------------------------------
def _make_tone_plus_silence_wav(path: Path, sr: int = AUDIO_SR, tone_s: float = 0.5, sil_s: float = 1.0) -> None:
    samples = array.array("h")
    n_tone = int(sr * tone_s)
    n_sil = int(sr * sil_s)
    for i in range(n_tone):
        v = int(16000.0 * math.sin(2.0 * math.pi * 440.0 * i / sr))
        samples.append(v)
    for _ in range(n_sil):
        samples.append(0)
    if sys.byteorder != "little":
        samples.byteswap()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())


def _selftest() -> int:
    passed = 0
    total = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal passed, total
        total += 1
        if cond:
            passed += 1
            print(f"PASS {name}")
        else:
            print(f"FAIL {name} {detail}")

    with tempfile.TemporaryDirectory(prefix="render_common_test_") as td:
        tmp = Path(td)

        # 1. sha1_short 안정성
        h1 = sha1_short({"a": 1, "b": 2})
        h2 = sha1_short({"b": 2, "a": 1})
        check("sha1_short_stable", h1 == h2 and len(h1) == 20, f"{h1} vs {h2}")

        # 2. tts_cache_key
        tk1 = tts_cache_key("안녕하세요", voice="Algenib", atempo=1.10)
        tk2 = tts_cache_key("안녕하세요", voice="Algenib", atempo=1.10)
        tk3 = tts_cache_key("안녕하세요", voice="Other", atempo=1.10)
        tk4 = tts_cache_key("안녕하세요", voice="Algenib", atempo=1.20)
        check("tts_cache_key", tk1 == tk2 and tk1 != tk3 and tk1 != tk4 and len(tk1) == 20)

        # 3. scene_cache_key
        sk1 = scene_cache_key("1.0", 1920, 1080, 30, preset="fast", encoder="x264")
        sk2 = scene_cache_key("1.0", 1920, 1080, 30, preset="fast", encoder="x264")
        sk3 = scene_cache_key("1.0", 1280, 720, 30, preset="fast", encoder="x264")
        check("scene_cache_key", sk1 == sk2 and sk1 != sk3 and len(sk1) == 20)

        # 4. atomic_write_json
        jp = tmp / "sub" / "x.json"
        atomic_write_json(jp, {"a": 1})
        atomic_write_json(jp, {"a": 2})
        check("atomic_write_json", json.loads(jp.read_text(encoding="utf-8")) == {"a": 2}
              and not (jp.parent / ".x.json.tmp").exists())

        # 5. manifest register/pin/prune
        root = tmp / "cache"
        root.mkdir()
        for i, key in enumerate(("old", "mid", "new", "pinned")):
            d = root / "scene" / key
            d.mkdir(parents=True)
            (d / "scene.mp4").write_bytes(b"x" * 2048)
            manifest_register(root, "scene", key, f"scene/{key}", size_bytes=2048)
            man = manifest_load(root)
            man["entries"][f"scene:{key}"]["last_used"] = 1000.0 + i * 10
            manifest_save(root, man)
        manifest_pin(root, ["scene:pinned"], "job1")
        res = manifest_prune(root, max_gb=4096 / (1024 ** 3), free_min_gb=0.0)
        left = set(manifest_load(root)["entries"].keys())
        check("manifest_prune_lru_pin", res["removed"] == 2 and "scene:new" in left
              and "scene:pinned" in left and "scene:old" not in left, str((res, left)))

        # 6. assert_no_soxr
        soxr_raised = False
        try:
            assert_no_soxr(["ffmpeg", "-af", "aresample=resampler=soxr"])
        except RuntimeError:
            soxr_raised = True
        assert_no_soxr(["ffmpeg", "-af", "aresample=48000"])
        check("assert_no_soxr", soxr_raised)

        # 7. build_aac_args
        aa = build_aac_args()
        check("build_aac_args", "-aac_coder" in aa and "fast" in aa)

        # 8. stop_silence_trim
        w = tmp / "tone.wav"
        _make_tone_plus_silence_wav(w)
        r = stop_silence_trim(w, max_silence=0.35)
        check("stop_silence_trim", r["trimmed"] and abs(r["after"] - 0.85) <= 0.08, str(r))

        # 9. tts_cut_gate
        g1 = tts_cut_gate(w)
        empty = tmp / "empty.wav"
        empty.write_bytes(b"")
        g2 = tts_cut_gate(empty)
        check("tts_cut_gate", g1["ok"] and not g2["ok"], str((g1, g2)))

        # 10. write_changed_scenes_manifest
        cm = write_changed_scenes_manifest(tmp / "out", [{"id": "S76", "t0": 1.0, "dur": 2.0}])
        check("write_changed_scenes_manifest", cm.exists()
              and json.loads(cm.read_text(encoding="utf-8"))["changed"][0]["id"] == "S76")

        # 11. ensure_nosub
        check("ensure_nosub", str(ensure_nosub(tmp / "out")).endswith("longform_nosub.mp4"))

    print(f"SELFTEST {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    return 0 if passed == total else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=f"render_common.py v{COMMON_VERSION}")
    ap.add_argument("--selftest", action="store_true", help="셀프테스트 실행")
    ap.add_argument("--version", action="store_true", help="버전 출력")
    a = ap.parse_args(argv)
    if a.version:
        print(f"render_common.py v{COMMON_VERSION}")
        return 0
    if a.selftest:
        return _selftest()
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())