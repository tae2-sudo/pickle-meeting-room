#!/usr/bin/env python3
"""『엑스의 고백』 롱폼 렌더 엔진 공용 모듈 render_common.py (Python 3.10+, 표준 라이브러리 전용)."""

from __future__ import annotations

import argparse
import array
import base64
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import wave
import fcntl
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 상수 (2026-12-26 태쁘님 확정)
# ---------------------------------------------------------------------------
COMMON_VERSION = "1.6.0-track1"   # v1.6.0-track1 (2026-12-30) — Track1 코어 패치: speed 분리 atempo 파생 · concat probe 안전 폴백 · 8765 청크 전송 · 오디오 타이밍 해시 · TTS 키 풀 · 피부색 판정 · B1 최소 속도 상수
                           # v1.4.0 (2026-12-29) — manifest_lock(fcntl.flock 재진입 락) · manifest 읽기-수정-쓰기 락 내 실행 · 동시성 selftest 추가
                           # v1.3.0 (2026-12-28) — gemini-3.8-* 전용 style_mode=speech_metadata 정식 허용(짧은 한글 스타일 ≤80자 · style_in_metadata · 전송 part 해시 · 2.5 모델 차단)
                           # v1.2.0 (2026-12-27) — TTS 연기 프로브 선행 영수증(probe_ok) · 컷별 ASR 누수 검사 규칙 추가
                           # v1.1.0 (2026-12-27) — TTS 연기(acting) 게이트 공용 규칙 추가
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


def parse_fps(fps: Any) -> float:
    """fps 를 안전하게 float 로 — '24/1' 같은 분수형(r_frame_rate)도 처리한다.

    2026-12-29 v1.5.0 — 아웃트로 캐시 키에서 float('24/1') ValueError 가 났다(EP18 v5).
    해석 불가능한 값은 0.0 을 돌려준다.
    """
    if isinstance(fps, bool):
        return 0.0
    if isinstance(fps, (int, float)):
        try:
            return float(fps)
        except (TypeError, ValueError):
            return 0.0
    s = str(fps if fps is not None else "").strip()
    if not s:
        return 0.0
    try:
        if "/" in s:
            return float(Fraction(s))
        return float(s)
    except (ValueError, ZeroDivisionError, TypeError):
        return 0.0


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
        "fps": round(parse_fps(fps), 4),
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
        "fps": round(parse_fps(fps), 4),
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


# ---------------------------------------------------------------------------
# v1.4.0 (2026-12-29) — manifest 락 (프로세스·스레드 동시 읽기-수정-쓰기 직렬화)
#   cache 루트의 `.manifest.lock` 파일을 열어 fcntl.flock(LOCK_EX) 으로 직렬화한다.
#   같은 스레드 안 중첩 호출(register → save 등)은 스레드 로컬 깊이 카운터로 통과(재진입).
#   * 이미 열린 락 파일 핸들(fh)은 호출 사이에 공유하지 않고 호출 단위로 열고 닫는다
#     (flock 은 open file description 단위 — 별도 open 끼리는 같은 프로세스 안에서도 서로 막는다).
# ---------------------------------------------------------------------------
_MANIFEST_LOCK_STATE = threading.local()


@contextmanager
def manifest_lock(root: str | Path | None = None):
    """manifest 읽기-수정-쓰기를 직렬화하는 재진입 락 (fcntl.flock LOCK_EX)."""
    base = Path(root) if root is not None else cache_root()
    depth = int(getattr(_MANIFEST_LOCK_STATE, "depth", 0) or 0)
    if depth > 0:
        _MANIFEST_LOCK_STATE.depth = depth + 1
        try:
            yield base
        finally:
            _MANIFEST_LOCK_STATE.depth -= 1
        return
    base.mkdir(parents=True, exist_ok=True)
    fh = None
    try:
        fh = open(base / ".manifest.lock", "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        _MANIFEST_LOCK_STATE.depth = 1
        yield base
    finally:
        _MANIFEST_LOCK_STATE.depth = 0
        if fh is not None:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                fh.close()
            except OSError:
                pass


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
        with manifest_lock(root):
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
    with manifest_lock(root):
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
    with manifest_lock(root):
        man = manifest_load(root)
        eid = _entry_id(kind, key)
        entry = man["entries"].get(eid)
        if not isinstance(entry, dict):
            return False
        entry["last_used"] = time.time()
        return manifest_save(root, man)


def manifest_pin(root: str | Path | None, keys: list[str] | set[str] | tuple[str, ...], job_id: str) -> int:
    with manifest_lock(root):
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
    with manifest_lock(root):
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
    with manifest_lock(base):
        return _manifest_prune_locked(base, max_gb, free_min_gb, keep_keys)


def _manifest_prune_locked(
    base: Path,
    max_gb: float = CACHE_LRU_MAX_GB,
    free_min_gb: float = CACHE_FREE_MIN_GB,
    keep_keys: list[str] | set[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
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
def build_aac_args(bitrate: str = "192k", aac_coder: str = "fast") -> list[str]:
    coder = str(aac_coder or "fast").strip().lower()
    if coder not in ("fast", "slow", "twoloop", "anmr"):
        coder = "fast"
    return ["-c:a", "aac", "-aac_coder", coder, "-b:a", str(bitrate), "-ar", str(AUDIO_SR), "-ac", "2"]


def amix_grouped(labels: list[str], out: str, duration: str = "longest",
                 normalize: bool | None = None, dropout: int = 0,
                 group: int = 8, prefix: str = "amxg") -> list[str]:
    """다중 트랙 amix 자동 그룹핑 — 8입력 이하 소규모 그룹으로 나눠 섞는다.

    2026-12-29 v1.5.0 — 태블릿 ffmpeg 에서 57입력 단일 amix 가 CPU 100% 로 멈췄다(여름 실측).
    labels 가 group 개 이하면 기존처럼 단일 amix 1줄을 돌려준다(기존 출력과 동일).
    """
    labs = [str(x) for x in labels]
    if not labs:
        return []
    norm = "" if normalize is None else f":normalize={1 if normalize else 0}"
    if len(labs) <= group:
        return [f"{''.join(labs)}amix=inputs={len(labs)}:duration={duration}:dropout_transition={dropout}{norm}{out}"]
    fc: list[str] = []
    cur: list[str] = []
    parents: list[str] = []
    n_grp = 0
    for i, lb in enumerate(labs + [None]):  # type: ignore[list-item]
        if lb is not None:
            cur.append(lb)
        if len(cur) == group or (lb is None and cur):
            lab = f"[{prefix}{n_grp}]"
            fc.append(f"{''.join(cur)}amix=inputs={len(cur)}:duration={duration}:dropout_transition={dropout}"
                      + (f":normalize={1 if normalize else 0}" if normalize is not None else "") + lab)
            parents.append(lab)
            cur = []
            n_grp += 1
    while len(parents) > group:
        nxt: list[str] = []
        for k in range(0, len(parents), group):
            grp = parents[k:k + group]
            if len(grp) == 1:
                nxt.append(grp[0])
                continue
            lab = f"[{prefix}{n_grp}]"
            fc.append(f"{''.join(grp)}amix=inputs={len(grp)}:duration={duration}:dropout_transition={dropout}"
                      + (f":normalize={1 if normalize else 0}" if normalize is not None else "") + lab)
            nxt.append(lab)
            n_grp += 1
        parents = nxt
    if len(parents) == 1:
        # 마지막 단일 입력을 원하는 출력 라벨로 바꾼다
        fc.append(f"{parents[0]}anull{out}" if not norm else f"{parents[0]}anull{out}")
    else:
        fc.append(f"{''.join(parents)}amix=inputs={len(parents)}:duration={duration}:dropout_transition={dropout}{norm}{out}")
    return fc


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
    _fps_num = parse_fps(fps)
    _fps_txt = f"{_fps_num:g}" if _fps_num > 0 else str(fps)
    vf = f"scale={int(w)}:{int(h)}:force_original_aspect_ratio=decrease,pad={int(w)}:{int(h)}:(ow-iw)/2:(oh-ih)/2,fps={_fps_txt}"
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
# v1.1.0 (2026-12-27) — TTS 연기(acting) 게이트 공용 규칙
#   태쁘님 지시(2026-12-27): "렌더에서 tts 연기 지시 안먹히면 반려해. 그리고 우회할 수 없도록 막아."
#   · EP18 v2 사고: 컷별 tts_style 을 Gemini `speech_metadata.style` 필드에만 넣자 모델이 무시 →
#     75컷 전부 높낮이·감정 없는 납작한 낭독. 프롬프트 본문 인라인(`[지시] 대사`)만 실제로 먹고,
#     긴 지시문은 대본으로 읽히는 누수(leak)가 있어 형식도 짧은 인라인만 통과시킨다.
#   · 이 게이트는 job 옵션 · 환경변수 · CLI 플래그 어느 것으로도 끌 수 없다(하드 락).
#     기존 tts_hash_lock=false / TTS_HASH_LOCK=0 같은 우회 흔적이 보이면 그 자체로 반려(FAIL)한다.
# ---------------------------------------------------------------------------
ACTING_GATE_VERSION = "1.0.0"          # v1.3.0 에서도 기준값·하한 불변(F0 2.4/3.35) — 모드만 추가
ACTING_SIDECAR_LOCK = "tts_acting_gate"
ACTING_STYLE_MODE_INLINE = "prompt_inline"
ACTING_STYLE_MODE_METADATA = "speech_metadata"    # v1.3.0 — gemini-3.8-* 전용 정식 모드(text=대사만 + speech_metadata.style=짧은 한글)
ACTING_STYLE_MODE_PASS = ACTING_STYLE_MODE_INLINE  # 기존 이름 호환 — 기본 통과값은 prompt_inline
ACTING_STYLE_MODES_ALLOWED = (ACTING_STYLE_MODE_INLINE, ACTING_STYLE_MODE_METADATA)
ACTING_METADATA_MODEL_PREFIX = "gemini-3.8-"      # speech_metadata 는 3.8 모델만! 2.5 모델은 prompt_inline 필수
ACTING_METADATA_STYLE_MAX_CHARS = 80              # 짧은 한글 스타일 길이 상한(공백 정규화 후 · 900자 영문 페르소나 문단 차단)
ACTING_METADATA_STYLE_MIN_HANGUL = 1              # 한글 스타일만 허용(영문 지시문 차단)
ACTING_PROMPT_INLINE_TEMPLATE = "[{style}] {script}"
ACTING_REQUIRED_FIELDS = ("tts_style", "style_mode", "tts_prompt_sha256", "style_in_prompt")          # prompt_inline 계약(기존)
ACTING_METADATA_REQUIRED_FIELDS = ("tts_style", "style_mode", "tts_prompt_sha256", "style_in_metadata")  # speech_metadata 계약(v1.3.0)

# ── F0(피치) 억양 변동 객관 지표 — YIN(누적평균정규화 차분) 추정 ────────────────
#   · 16kHz 모노 · 프레임 40ms · 홉 10ms · 탐색 65~350Hz · 유성 프레임만(에너지 > -42dB,
#     YIN 임계 0.20). 옥타브 점프는 5프레임 중앙값 필터 + ±8반음 클립으로 제거.
#   · 지표(반음 semitone): f0_std_semi = 억양 표준편차, f0_range_semi = p95-p5,
#     f0_d_p90 = 프레임 간 피치 변화 |Δ|의 90퍼센트값.
#   · 실측 캘리브레이션(2026-12-27 · 이 추정기 · ACTING_F0_STD_MIN_SEMI = 2.4, ACTING_F0_MEDIAN_MIN_SEMI = 3.35):
#       [FAIL 기준] EP18 v2 납작한 낭독 75컷 (speech_metadata.style 무시 · work/ep18_v2_prod/tts):
#           f0_std_semi  min 1.41 · p10 2.02 · p25 2.43 · 중앙값 2.95 · 평균 3.08 · p75 3.73 · max 6.01
#           → 컷별 하한 2.4 미만 17/75(23%) → FAIL · 작품 중앙값 2.95 < 3.35 → FAIL
#       [PASS 기준] EP18 v3 연기를 살린 prompt-inline 프로브 5컷 (3.8-flash · `[연기지시] 대사` ·
#                   work/ep18_v3_prod/probe/S03_E·S19_E·S20_E·S60_E·S75_E):
#           f0_std_semi  3.25 · 3.89 · 4.33 · 3.02 · 4.10 → min 3.02 · 중앙값 3.89
#           → 전부 컷별 하한 2.4 이상 PASS · 중앙값 3.89 ≥ 3.35 PASS
#       ※ 참고: work/ep18_v3_prod/tts 최종 세트는 3.8 일일 쿼터 소진으로 2.5-flash-preview-tts 대체
#         합성이었고 f0_std 중앙값 3.24(2.4 미만 17/75)로 이 하한을 못 넘었다(v2 2.95 대비 +10%).
#         F0 억양 변동만으로는 v2 와의 차이가 작아, 연기 지시가 실제로 먹었는지의 1차 증명은
#         아래 sidecar(prompt_inline + 프롬프트 해시)이고 F0·누수 검사는 2·3차 객관 검증이다.
#   · 짧은 컷(2~3음절)은 유성 프레임이 적어 지표 신뢰도가 낮을 때만 '최소 길이 예외'로 F0 하한에서
#     면제한다(EXEMPT). 사이드카·누수·프롬프트 해시 검사는 그대로 받는다 — 우회 통로가 아니다.
ACTING_F0_SR = 16000
ACTING_F0_FRAME_S = 0.04
ACTING_F0_HOP_S = 0.01
ACTING_F0_MIN_HZ = 65.0
ACTING_F0_MAX_HZ = 350.0
ACTING_F0_YIN_THRESHOLD = 0.20
ACTING_F0_MIN_ENERGY_DB = -42.0
ACTING_F0_CLIP_SEMI = 8.0
ACTING_F0_MIN_VOICED_FRAMES = 12
ACTING_F0_STD_MIN_SEMI = 2.4
ACTING_F0_MEDIAN_MIN_SEMI = 3.35
ACTING_SHORT_CUT_MAX_CHARS = 8          # 공백 제거 8자 이하 + 1.6초 미만만 최소 길이 예외
ACTING_SHORT_CUT_MAX_SECONDS = 1.6

# ── 우회 차단 목록 (job · env · CLI) ─────────────────────────────────────────
ACTING_BYPASS_JOB_KEYS = ("tts_acting_gate", "acting_gate", "tts_acting_lock", "acting_lock",
                          "tts_style_gate", "style_gate", "skip_acting_gate", "no_acting_gate",
                          "skip_style_gate", "no_style_gate",
                          # v1.2.0 — 프로브 선행 강제 우회 시도도 흔적 자체로 반려
                          "tts_probe_gate", "probe_gate", "tts_probe_required", "skip_probe_gate",
                          "no_probe_gate", "tts_probe_off", "probe_off", "skip_probe", "no_probe")
ACTING_BYPASS_ENV_KEYS = ("TTS_ACTING_GATE", "ACTING_GATE", "TTS_ACTING_LOCK", "ACTING_LOCK",
                          "SKIP_ACTING_GATE", "TTS_STYLE_GATE", "STYLE_GATE",
                          "TTS_PROBE_GATE", "PROBE_GATE", "TTS_PROBE_REQUIRED", "SKIP_PROBE_GATE",
                          "TTS_PROBE_OFF", "PROBE_OFF")
TTS_HASH_BYPASS_JOB_KEYS = ("tts_hash_lock", "tts_text_hash_lock")
TTS_HASH_BYPASS_ENV_KEYS = ("TTS_HASH_LOCK",)
ACTING_BYPASS_CLI_PREFIXES = ("--skip-acting", "--no-acting", "--acting-gate", "--acting-lock",
                              "--skip-tts-gate", "--no-tts-gate", "--skip-style-gate",
                              "--no-style-gate", "--acting=off", "--no-acting-gate",
                              "--skip-probe", "--no-probe", "--probe-gate", "--skip-tts-probe",
                              "--no-tts-probe", "--probe-required", "--probe=off")
_BYPASS_FALSEY = ("0", "off", "false", "no", "skip", "none", "disable", "disabled", "")

# ── v1.2.0 (2026-12-27) 프로브 선행 강제 — 전량 TTS 합성 전에 소수 컷(2~3컷 · 서로 다른 감정) 프로브를
#    먼저 돌려 (a) ASR 지시문 누수 0 · (b) F0 연기 기준 통과 를 만족한 영수증(`probe_ok.json`)이 있어야
#    한다. 영수증에는 모델 · 프롬프트 형식(prompt_inline) · 컷별 프롬프트 해시 · 컷 id · 통과 시각이 들어간다.
#    · `speech_metadata.style` 전용 형식은 프롬프트 형식 검사에서 반려(스타일 미반영).
#    · 영수증은 프로브 뒤 대사·지시문이 바뀌면 프롬프트 해시 불일치로 반려된다.
#    · 유효기간 ACTING_PROBE_MAX_AGE_H 시간, 우회 스위치·환경변수로 끌 수 없다.
ACTING_PROBE_VERSION = "1.0.0"
ACTING_PROBE_GATE_NAME = "tts_probe"
ACTING_PROBE_RECEIPT_NAME = "probe_ok.json"
ACTING_PROBE_MIN_CUTS = 2
ACTING_PROBE_MAX_CUTS = 3
ACTING_PROBE_MAX_AGE_H = 24.0
ACTING_PROBE_STYLE_MODE = ACTING_STYLE_MODE_PASS      # 유일하게 통과하는 프롬프트 형식(prompt_inline)
ACTING_LEAK_CUT_LCS_MIN = 5             # 지시문 부분 일치(누수) 최소 길이(정규화 글자)
ACTING_LEAK_CUT_LCS_FRAC = 0.5           # 지시문 길이의 50% 이상 겹치면 누수

# 지시문 낭독(누수) 검출 — ASR 전사에 섞이면 즉시 반려
ACTING_LEAK_PHRASES = (
    "acting direction", "speech_metadata", "style prompt", "style instruction",
    "read the following", "say the following", "speak the following", "do not read",
    "don't read", "you are a korean", "korean narrator", "korean male narrator",
    "voice actor", "in a low voice", "speak like", "act the emotion", "follow the acting",
    "연기 지시", "지시문", "지시대로", "읽지 마", "읽지마", "이 감정을", "감정을 살려",
    "목소리로 말하세요", "말하세요.", "프롬프트", "스타일 지시", "대사:", "톤으로 읽",
)
ACTING_LEAK_WORDS = ("tone", "instruction", "narrator", "acting")
ACTING_LEAK_MIN_PRECISION = 0.75
ACTING_LEAK_MAX_LEN_RATIO = 1.35


def acting_prompt_inline(style: str, script: str) -> str:
    """프롬프트 인라인 정본 — `[연기지시] 대사` (EP18 v3 프로브에서 누수 적고 억양 변화 가장 큼)."""
    s = " ".join(str(style or "").split())
    t = " ".join(str(script or "").split())
    if not s:
        return ""
    return ACTING_PROMPT_INLINE_TEMPLATE.format(style=s, script=t)


def acting_prompt_sha256(prompt: str) -> str:
    """실제로 API 에 보낸 프롬프트 전문의 SHA256(UTF-8)."""
    return hashlib.sha256(str(prompt or "").encode("utf-8")).hexdigest()


def acting_metadata_model_allowed(model) -> bool:
    """style_mode=speech_metadata 는 gemini-3.8-* 모델만 정식 허용(v1.3.0) — 2.5 모델은 prompt_inline 필수."""
    return str(model or "").strip().lower().startswith(ACTING_METADATA_MODEL_PREFIX)


def acting_speech_metadata_part(style: str, script: str) -> dict:
    """3.8 speech_metadata 전송 part 정본 — text=대사만 · speech_metadata.style=짧은 한글 지시문."""
    s = " ".join(str(style or "").split())
    t = " ".join(str(script or "").split())
    return {"text": t, "speech_metadata": {"style": s}}


def acting_metadata_prompt_text(style: str, script: str) -> str:
    """speech_metadata part 의 정본 JSON 문자열(키 정렬·공백 없음) — 해시 대상."""
    part = acting_speech_metadata_part(style, script)
    return json.dumps(part, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def acting_metadata_payload_sha256(style: str, script: str) -> str:
    """실제로 API 에 보낸 speech_metadata part(전송 페이로드)의 SHA256(UTF-8)."""
    return hashlib.sha256(acting_metadata_prompt_text(style, script).encode("utf-8")).hexdigest()


def acting_style_short_korean_problems(style: str) -> list[str]:
    """speech_metadata.style 상한 — 짧은 한글 지시문만(긴 영문 페르소나 문단 같은 과다 지시 차단)."""
    raw = str(style or "")
    s = " ".join(raw.split())
    if not s:
        return ["tts_style_missing"]
    probs: list[str] = []
    if any(c in raw for c in "\r\n\t"):
        probs.append("style_multiline")
    if len(s) > ACTING_METADATA_STYLE_MAX_CHARS:
        probs.append(f"style_too_long:{len(s)}>{ACTING_METADATA_STYLE_MAX_CHARS}")
    if len(re.findall(r"[가-힣]", s)) < ACTING_METADATA_STYLE_MIN_HANGUL:
        probs.append("style_not_korean")
    return probs


# v1.5.0 (2026-12-29) — gemini-3.8-flash-tts speech_metadata.style 용 짧은 한글 스타일 기본값.
#   긴 페르소나 문단(80자 초과)이나 빈 스타일이면 첫 구절로 줄이거나 기본값으로 대체한다.
ACTING_METADATA_DEFAULT_STYLE = "담담하고 차분한 톤으로 이어서 말해요"


def acting_metadata_style_or_default(style: str) -> str:
    """speech_metadata.style 정규화 — 짧은 한글(≤80자)이면 그대로, 아니면 첫 구절/기본값."""
    s = " ".join(str(style or "").split())
    if s and not acting_style_short_korean_problems(s):
        return s
    for part in re.split(r"[,.;]|\s+(?=그리고|하지만|그러나|대신)", s):
        c = " ".join(part.split())
        if c and not acting_style_short_korean_problems(c):
            return c
    return ACTING_METADATA_DEFAULT_STYLE


def acting_metadata_script_problems(script: str, style: str = "") -> list[str]:
    """speech_metadata 에서는 text=대사만 — 지시문·괄호 태그 혼입 차단."""
    t = str(script or "").strip()
    if not t:
        return ["script_missing"]
    probs: list[str] = []
    ns = _acting_norm_text(style)
    nt = _acting_norm_text(t)
    if ns and len(ns) >= 4 and ns in nt:
        probs.append("script_contains_style")
    if re.search(r"[\[\]{}]", t):
        probs.append("script_has_bracket_tag")
    low = t.lower()
    for ph in ("speech_metadata", "acting direction", "style prompt", "do not read",
               "연기 지시", "지시문", "스타일 지시"):
        if ph in low:
            probs.append("script_instruction_phrase:" + ph)
    return probs


def acting_sidecar_fields(style: str, script: str, prompt: Optional[str] = None) -> dict:
    """sidecar(`<wav>.sha256`)에 반드시 기록할 연기 증명 필드 — prompt_inline(기본)."""
    s = " ".join(str(style or "").split())
    p = str(prompt) if prompt else acting_prompt_inline(s, script)
    return {
        "lock": ACTING_SIDECAR_LOCK,
        "acting_gate_version": ACTING_GATE_VERSION,
        "tts_style": s,
        "style_mode": ACTING_STYLE_MODE_PASS,
        "style_in_prompt": True,
        "style_in_metadata": False,
        "tts_prompt_sha256": acting_prompt_sha256(p),
        "tts_prompt": p,
        "style_prompt": p,
    }


def acting_sidecar_fields_metadata(style: str, script: str, model: str) -> dict:
    """v1.3.0 — 3.8 speech_metadata 전용 sidecar 필드.

    text=대사만 · style 은 speech_metadata.style 로만 전송 · tts_prompt_sha256=전송 part 정본 JSON 해시.
    """
    s = " ".join(str(style or "").split())
    p = acting_metadata_prompt_text(s, script)
    return {
        "lock": ACTING_SIDECAR_LOCK,
        "acting_gate_version": ACTING_GATE_VERSION,
        "tts_style": s,
        "style_mode": ACTING_STYLE_MODE_METADATA,
        "style_in_metadata": True,
        "style_in_prompt": False,
        "style_sent_via": ACTING_STYLE_MODE_METADATA,
        "speech_metadata": {"style": s},
        "tts_prompt_sha256": acting_metadata_payload_sha256(s, script),
        "tts_prompt": p,
        "style_prompt": p,
        "model": str(model or "").strip(),
    }


def _acting_norm_text(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "")).lower()


def acting_sidecar_problems(side: Optional[dict], scene: Optional[dict] = None) -> list[str]:
    """연기 증명 sidecar 검사 — 문제 목록(빈 목록이면 합격).

    v1.3.0 — style_mode 두 가지:
      · prompt_inline  : `[연기지시] 대사` 프롬프트 인라인(기본 · 모든 모델)
      · speech_metadata: gemini-3.8-* 전용. text=대사만 + speech_metadata.style=짧은 한글(≤80자).
                         style_in_metadata=true · tts_prompt_sha256=전송 part 정본 JSON 해시.
    """
    if side is None:
        return ["sidecar_missing"]
    if not isinstance(side, dict) or side.get("_bad"):
        return ["sidecar_unreadable"]
    probs: list[str] = []
    # ① tts_style — 컷별 연기 지시문이 비어 있으면 반려
    style = str(side.get("tts_style") or "").strip()
    if not style:
        probs.append("tts_style_missing")
    sc_style = str((scene or {}).get("tts_style") or "").strip()
    if style and sc_style and " ".join(style.split()) != " ".join(sc_style.split()):
        probs.append("tts_style_mismatch")
    # ② style_mode — prompt_inline(기본) 또는 3.8 전용 speech_metadata
    mode = str(side.get("style_mode") or "").strip().lower()
    if not mode:
        probs.append("style_mode_missing")
        mode = ACTING_STYLE_MODE_INLINE
    if mode not in ACTING_STYLE_MODES_ALLOWED:
        probs.append("style_mode_invalid:" + mode)
        if "metadata" in mode:
            probs.append("speech_metadata_only_style")
        mode = ""
    if mode == ACTING_STYLE_MODE_INLINE:
        for k in ("speech_metadata", "speech_metadata_style"):
            if side.get(k):
                probs.append("speech_metadata_only_style")
        sv = str(side.get("style_sent_via") or "").strip().lower()
        if sv and sv != ACTING_STYLE_MODE_INLINE:
            probs.append("style_sent_via_not_prompt_inline:" + sv)
        if side.get("style_in_metadata") is True:
            probs.append("style_in_metadata_in_prompt_inline")
        # ③ style_in_prompt — 프롬프트 본문에 들어갔다는 증명 불리언
        if side.get("style_in_prompt") is not True:
            probs.append("style_in_prompt_not_true")
        # ④ tts_prompt_sha256 — 실제로 보낸 프롬프트 전문 해시
        ph = str(side.get("tts_prompt_sha256") or "").strip().lower()
        if not ph:
            probs.append("tts_prompt_sha256_missing")
        elif not re.fullmatch(r"[0-9a-f]{64}", ph):
            probs.append("tts_prompt_sha256_invalid")
        # 프롬프트 전문이 sidecar 에 있으면 해시·지시문·대사 포함 여부까지 대조
        prompt = str(side.get("tts_prompt") or side.get("style_prompt") or "")
        if prompt:
            if ph and re.fullmatch(r"[0-9a-f]{64}", ph) and acting_prompt_sha256(prompt) != ph:
                probs.append("tts_prompt_sha256_mismatch")
            np_ = _acting_norm_text(prompt)
            if style and _acting_norm_text(style) not in np_:
                probs.append("prompt_missing_style")
            script = str(side.get("tts_text") or (scene or {}).get("tts_text") or (scene or {}).get("text") or "")
            ns = _acting_norm_text(script)
            if ns and ns not in np_:
                probs.append("prompt_missing_script")
        elif side.get("style_in_prompt") is True and not ph:
            probs.append("tts_prompt_sha256_missing")
    elif mode == ACTING_STYLE_MODE_METADATA:
        # ⑤ v1.3.0 — 3.8 전용 speech_metadata: 모델 제한 · 짧은 한글 스타일 상한 · 대사만 · style_in_metadata
        model = str(side.get("model") or side.get("tts_model") or (scene or {}).get("tts_model") or "").strip()
        if not model:
            probs.append("model_missing")
        elif not acting_metadata_model_allowed(model):
            probs.append("speech_metadata_model_not_allowed:" + model)
        probs.extend(acting_style_short_korean_problems(style or sc_style))
        if side.get("style_in_metadata") is not True:
            probs.append("style_in_metadata_not_true")
        if side.get("style_in_prompt") is True:
            probs.append("speech_metadata_style_in_prompt_conflict")
        sv = str(side.get("style_sent_via") or "").strip().lower()
        if sv and sv not in (ACTING_STYLE_MODE_METADATA, "speech_metadata.style"):
            probs.append("style_sent_via_not_speech_metadata:" + sv)
        sm = side.get("speech_metadata")
        if not isinstance(sm, dict) or not str(sm.get("style") or "").strip():
            probs.append("speech_metadata_missing")
        elif " ".join(str(sm.get("style")).split()) != " ".join((style or sc_style).split()):
            probs.append("speech_metadata_style_mismatch")
        script = str(side.get("tts_text") or (scene or {}).get("tts_text") or (scene or {}).get("text") or "")
        sc_text = str((scene or {}).get("tts_text") or (scene or {}).get("text") or "").strip()
        if side.get("tts_text") and sc_text and " ".join(str(side.get("tts_text")).split()) != " ".join(sc_text.split()):
            probs.append("sidecar_tts_text_mismatch")
        probs.extend(acting_metadata_script_problems(script, style or sc_style))
        ph = str(side.get("tts_prompt_sha256") or "").strip().lower()
        if not ph:
            probs.append("tts_prompt_sha256_missing")
        elif not re.fullmatch(r"[0-9a-f]{64}", ph):
            probs.append("tts_prompt_sha256_invalid")
        elif style and script and acting_metadata_payload_sha256(style, script) != ph:
            probs.append("tts_prompt_sha256_mismatch")
        prompt = str(side.get("tts_prompt") or side.get("style_prompt") or "")
        if prompt and style and script and prompt != acting_metadata_prompt_text(style, script):
            probs.append("tts_prompt_mismatch")
    return probs


def _acting_read_pcm(path) -> "tuple[int, list[float], int]":
    """WAV → (원래 sr, 모노 float 리스트, 채널수). 16bit PCM 만 지원."""
    p = Path(str(path))
    with wave.open(str(p), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if sw != 2 or not raw:
        raise ValueError("wav_16bit_pcm_required")
    a = array.array("h")
    a.frombytes(raw)
    if sys.byteorder != "little":
        a.byteswap()
    if ch <= 1:
        mono = [v / 32768.0 for v in a]
    else:
        n = len(a) // ch
        mono = [sum(a[i * ch:(i + 1) * ch]) / (ch * 32768.0) for i in range(n)]
    return rate, mono, ch


def _acting_yin_frames_numpy(a, sr: int):
    """numpy 경로 — FFT 자기상관 기반 YIN. a: 1D float32(mid). 반환: [(f0 or None, rms_db)]"""
    import numpy as np  # type: ignore
    win = int(ACTING_F0_FRAME_S * sr)
    hop = int(ACTING_F0_HOP_S * sr)
    tlo = int(sr / ACTING_F0_MAX_HZ)
    thi = int(sr / ACTING_F0_MIN_HZ)
    W = win - thi
    nfft = 1 << (win - 1).bit_length()
    out = []
    for i in range(0, len(a) - win, hop):
        seg = a[i:i + win].astype(np.float64)
        r = float(np.sqrt(np.mean(seg * seg)) + 1e-12)
        db = 20.0 * np.log10(r)
        if db < ACTING_F0_MIN_ENERGY_DB:
            out.append((None, db))
            continue
        xa = seg[:W]
        fb = np.fft.rfft(seg, nfft)
        fa = np.fft.rfft(xa, nfft)
        cross = np.fft.irfft(fb * np.conj(fa), nfft)[:thi + 1]
        cs = np.concatenate(([0.0], np.cumsum(seg * seg)))
        taus = np.arange(1, thi + 1)
        ea = float(np.sum(xa * xa))
        eb = cs[taus + W] - cs[taus]
        d = np.maximum(ea + eb - 2.0 * cross[1:thi + 1], 0.0)
        csum = np.cumsum(d)
        cm = np.ones(thi + 1)
        cm[1:] = d * taus / np.maximum(csum, 1e-12)
        tau = None
        for k in range(tlo, thi):
            if cm[k] < ACTING_F0_YIN_THRESHOLD:
                while k + 1 < thi and cm[k + 1] < cm[k]:
                    k += 1
                tau = k
                break
        if tau is None:
            k = tlo + int(np.argmin(cm[tlo:thi]))
            if cm[k] > 0.35:
                out.append((None, db))
                continue
            tau = k
        if 1 <= tau < thi:
            y0, y1, y2 = cm[tau - 1], cm[tau], cm[tau + 1]
            den = (y0 - 2.0 * y1 + y2)
            delta = 0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0
            tau = tau + float(min(1.0, max(-1.0, delta)))
        out.append((sr / tau, db))
    return out


def _acting_yin_frames_py(a, sr: int):
    """numpy 가 없을 때의 순수 파이썬 YIN(8kHz 로 낮춰 계산)."""
    ds = 2 if sr >= 16000 else 1
    if ds == 2:
        a = [(a[i] + a[i + 1]) * 0.5 for i in range(0, len(a) - 1, 2)]
        sr = sr // 2
    win = int(ACTING_F0_FRAME_S * sr)
    hop = int(ACTING_F0_HOP_S * sr)
    tlo = int(sr / ACTING_F0_MAX_HZ)
    thi = int(sr / ACTING_F0_MIN_HZ)
    W = win - thi
    out = []
    for i in range(0, len(a) - win, hop):
        seg = a[i:i + win]
        r = math.sqrt(sum(v * v for v in seg) / max(1, len(seg))) + 1e-12
        db = 20.0 * math.log10(r)
        if db < ACTING_F0_MIN_ENERGY_DB:
            out.append((None, db))
            continue
        d = [0.0] * (thi + 1)
        for tau in range(1, thi + 1):
            s = 0.0
            for j in range(W):
                diff = seg[j] - seg[j + tau]
                s += diff * diff
            d[tau] = s
        cm = [1.0] * (thi + 1)
        run = 0.0
        for tau in range(1, thi + 1):
            run += d[tau]
            cm[tau] = d[tau] * tau / run if run > 1e-12 else 1.0
        tau = None
        for k in range(tlo, thi):
            if cm[k] < ACTING_F0_YIN_THRESHOLD:
                while k + 1 < thi and cm[k + 1] < cm[k]:
                    k += 1
                tau = k
                break
        if tau is None:
            k = tlo + min(range(thi - tlo), key=lambda j: cm[tlo + j])
            if cm[k] > 0.35:
                out.append((None, db))
                continue
            tau = k
        if 1 <= tau < thi:
            y0, y1, y2 = cm[tau - 1], cm[tau], cm[tau + 1]
            den = (y0 - 2.0 * y1 + y2)
            delta = 0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0
            tau = tau + min(1.0, max(-1.0, delta))
        out.append((sr / tau, db))
    return out


def acting_f0_metrics(wav_path) -> dict:
    """컷 WAV 의 억양 변동 지표 — f0_std_semi(반음) · f0_range_semi · f0_d_p90 · voiced_frames."""
    p = Path(str(wav_path))
    res: dict = {"wav": str(p), "ok": False}
    if not p.is_file():
        res["reason"] = "wav_missing"
        return res
    try:
        rate, mono, ch = _acting_read_pcm(p)
    except Exception as e:  # noqa: BLE001
        res["reason"] = f"wav_unreadable:{type(e).__name__}:{e}"
        return res
    dur = len(mono) / float(rate or 1)
    res["dur_s"] = round(dur, 3)
    if dur < 0.12:
        res["reason"] = "too_short"
        return res
    try:
        import numpy as np  # type: ignore
        a = np.asarray(mono, dtype=np.float32)
        if rate != ACTING_F0_SR:
            n = max(1, int(len(a) * ACTING_F0_SR / float(rate)))
            a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)
        frames = _acting_yin_frames_numpy(a, ACTING_F0_SR)
        method = "yin-fft-numpy"
    except Exception:  # numpy 없음 — 순수 파이썬 경로
        frames = _acting_yin_frames_py(mono, rate)
        method = "yin-py"
    f0 = [f for f, _ in frames if f]
    res["voiced_frames"] = len(f0)
    res["method"] = method
    if len(f0) < 3:
        res["reason"] = "insufficient_voiced"
        return res
    f0s = sorted(f0)
    med = f0s[len(f0s) // 2]
    res["f0_median_hz"] = round(med, 1)
    if len(f0) < ACTING_F0_MIN_VOICED_FRAMES:
        res["reason"] = "insufficient_voiced"
        return res
    st = [12.0 * math.log2(max(1e-6, f / med)) for f in f0]
    n = len(st)
    if n >= 5:
        stm = [sorted(st[max(0, i - 2):min(n, i + 3)])[len(st[max(0, i - 2):min(n, i + 3)]) // 2]
               for i in range(n)]
    else:
        stm = list(st)
    c = ACTING_F0_CLIP_SEMI
    stc = [max(-c, min(c, v)) for v in stm]
    mean = sum(stc) / n
    std = math.sqrt(sum((v - mean) ** 2 for v in stc) / n)
    st_sorted = sorted(stc)
    p5 = st_sorted[max(0, int(round(0.05 * (n - 1))))]
    p95 = st_sorted[min(n - 1, int(round(0.95 * (n - 1))))]
    diffs = sorted(abs(stc[i + 1] - stc[i]) for i in range(n - 1)) if n > 1 else [0.0]
    res.update({
        "ok": True, "reason": "ok",
        "f0_std_semi": round(std, 3),
        "f0_range_semi": round(p95 - p5, 3),
        "f0_d_p90": round(diffs[min(len(diffs) - 1, int(0.9 * (len(diffs) - 1)))], 3),
    })
    return res


# ── v1.5.0 (2026-12-29) 화자 일관성 게이트 — 인접 컷 f0med(Hz)·음량(dB) 점프 경고 ──
#   EP18 v4→v5 에서 지시문을 세게 넣었더니 컷마다 피치가 +14~75Hz, 음량이 +3.5~6.8dB 튀었다.
#   기본은 WARN(기존 통과 잡 회귀 없음). job voice_consistency_gate=strict/fail 이면 FAIL.
VOICE_CONSISTENCY_VERSION = "1.0.0"
VOICE_CONSISTENCY_MAX_F0MED_JUMP_HZ = 18.0
VOICE_CONSISTENCY_MAX_LOUDNESS_JUMP_DB = 3.5


def voice_consistency_gate(items, max_f0med_jump_hz=None, max_loudness_jump_db=None,
                           mode: str = "warn") -> dict:
    """items: [(id, wav_path), ...] — 인접 컷의 f0_median_hz / RMS dBFS 차이를 보고 경고한다."""
    try:
        thr_f0 = float(max_f0med_jump_hz) if max_f0med_jump_hz not in (None, "") else VOICE_CONSISTENCY_MAX_F0MED_JUMP_HZ
    except (TypeError, ValueError):
        thr_f0 = VOICE_CONSISTENCY_MAX_F0MED_JUMP_HZ
    try:
        thr_db = float(max_loudness_jump_db) if max_loudness_jump_db not in (None, "") else VOICE_CONSISTENCY_MAX_LOUDNESS_JUMP_DB
    except (TypeError, ValueError):
        thr_db = VOICE_CONSISTENCY_MAX_LOUDNESS_JUMP_DB
    rows: list[dict] = []
    jumps_f0: list[dict] = []
    jumps_db: list[dict] = []
    prev: Optional[dict] = None
    for it in (items or []):
        try:
            sid, path = it[0], it[1]
        except Exception:  # noqa: BLE001
            continue
        p = Path(str(path))
        row: dict = {"id": str(sid), "file": p.name}
        try:
            m = acting_f0_metrics(p)
            row["f0_median_hz"] = m.get("f0_median_hz")
            row["f0_std_semi"] = m.get("f0_std_semi")
            _sr, mono, _ch = _acting_read_pcm(p)
            rms = math.sqrt(sum(v * v for v in mono) / max(1, len(mono)))
            row["rms_db"] = round(20.0 * math.log10(max(rms, 1e-9)), 2)
        except Exception as e:  # noqa: BLE001
            row["error"] = f"{type(e).__name__}: {e}"[:120]
        rows.append(row)
        if prev is not None:
            f0a, f0b = prev.get("f0_median_hz"), row.get("f0_median_hz")
            if f0a and f0b:
                d = abs(float(f0b) - float(f0a))
                if d > thr_f0:
                    jumps_f0.append({"from": prev["id"], "to": row["id"], "delta_hz": round(d, 1),
                                     "from_hz": f0a, "to_hz": f0b})
            ra, rb = prev.get("rms_db"), row.get("rms_db")
            if ra is not None and rb is not None:
                d = abs(float(rb) - float(ra))
                if d > thr_db:
                    jumps_db.append({"from": prev["id"], "to": row["id"], "delta_db": round(d, 2),
                                     "from_db": ra, "to_db": rb})
        prev = row
    warn = bool(jumps_f0 or jumps_db)
    strict = mode is True or str(mode or "").strip().lower() in ("fail", "strict", "hard", "on", "true", "1")
    verdict = "FAIL" if (warn and strict) else ("WARN" if warn else "PASS")
    return {
        "gate": "voice_consistency", "version": VOICE_CONSISTENCY_VERSION, "verdict": verdict,
        "mode": "strict" if strict else "warn",
        "thresholds": {"max_f0med_jump_hz": thr_f0, "max_loudness_jump_db": thr_db},
        "counts": {"checked": len(rows), "f0_jumps": len(jumps_f0), "loudness_jumps": len(jumps_db)},
        "f0_jumps": jumps_f0[:30], "loudness_jumps": jumps_db[:30], "rows": rows,
    }


def acting_is_short_cut(side: Optional[dict], scene: Optional[dict], dur_s: float) -> bool:
    """최소 길이 예외 대상 — 공백 뺀 대사 8자 이하(2~3음절)이고 1.6초 미만인 짧은 컷만."""
    script = str((scene or {}).get("tts_text") or (side or {}).get("tts_text")
                 or (scene or {}).get("text") or "")
    core = re.sub(r"[^0-9A-Za-z가-힣ぁ-んァ-ヶ一-龯]", "", script)
    return bool(core) and len(core) <= ACTING_SHORT_CUT_MAX_CHARS and float(dur_s or 0.0) < ACTING_SHORT_CUT_MAX_SECONDS


def acting_cut_check(wav_path, side: Optional[dict], scene: Optional[dict] = None,
                     metrics: Optional[dict] = None) -> dict:
    """컷 1개 연기 게이트 판정 — sidecar 증명 + F0 억양 하한.

    verdict: PASS | FAIL | EXEMPT(짧은 컷 최소 길이 예외 — 사이드카는 합격)
    metrics 를 넘기면 F0 재계산을 건너뛴다(엔진 캐시용).
    """
    sid = str((scene or {}).get("id") or Path(str(wav_path)).stem)
    out: dict = {"id": sid, "wav": str(wav_path), "verdict": "FAIL", "reasons": []}
    probs = acting_sidecar_problems(side, scene)
    if probs:
        out["reasons"].extend("sidecar:" + x for x in probs)
    m = dict(metrics) if isinstance(metrics, dict) else acting_f0_metrics(wav_path)
    out["f0"] = {k: m.get(k) for k in ("dur_s", "voiced_frames", "f0_median_hz", "f0_std_semi",
                                         "f0_range_semi", "f0_d_p90", "method", "reason", "ok")}
    f0_problem: Optional[str] = None
    if not m.get("ok"):
        f0_problem = "f0:" + str(m.get("reason") or "unreadable")
    elif float(m.get("f0_std_semi") or 0.0) < ACTING_F0_STD_MIN_SEMI:
        f0_problem = f"f0_flat:{m.get('f0_std_semi')}<{ACTING_F0_STD_MIN_SEMI}"
    if f0_problem:
        # 최소 길이 예외 — 공백 제외 8자 이하(2~3음절) + 1.6초 미만인 짧은 컷만 F0 하한에서 면제.
        #   사이드카(연기 증명) 검사는 그대로 받는다. 뒤에서 작품 전체 예외 비율 상한으로 우회를 막는다.
        if acting_is_short_cut(side, scene, float(m.get("dur_s") or 0.0)):
            out["short_exempt"] = True
            out["reasons"].append(f0_problem)
        else:
            out["reasons"].append(f0_problem)
    side_problems = [r for r in out["reasons"] if r.startswith("sidecar:")]
    if side_problems:
        out["verdict"] = "FAIL"
    elif out.get("short_exempt"):
        out["verdict"] = "EXEMPT"
    elif out["reasons"]:
        out["verdict"] = "FAIL"
    else:
        out["verdict"] = "PASS"
    return out


def acting_summarize(cut_rows: list[dict], job: Optional[dict] = None,
                     stage: str = "precheck", extras: Optional[dict] = None) -> dict:
    """컷별 판정 → 게이트 리포트. verdict: PASS | FAIL (FAIL 컷 목록·작품 중앙값 포함)."""
    rows = [r for r in (cut_rows or []) if isinstance(r, dict)]
    passed = [r for r in rows if r.get("verdict") == "PASS"]
    exempt = [r for r in rows if r.get("verdict") == "EXEMPT"]
    failed = [r for r in rows if r.get("verdict") == "FAIL"]
    st_vals = sorted(float((r.get("f0") or {}).get("f0_std_semi"))
                     for r in passed + failed
                     if (r.get("f0") or {}).get("f0_std_semi") is not None)
    median = st_vals[len(st_vals) // 2] if st_vals else None
    errors: list[dict] = []
    for r in failed:
        errors.append({"id": r.get("id"), "wav": r.get("wav"), "reasons": r.get("reasons") or [],
                       "f0_std_semi": (r.get("f0") or {}).get("f0_std_semi"),
                       "f0_range_semi": (r.get("f0") or {}).get("f0_range_semi")})
    agg_fail = None
    if len(st_vals) >= 3 and median is not None and median < ACTING_F0_MEDIAN_MIN_SEMI:
        agg_fail = f"job_median_flat:{median}<{ACTING_F0_MEDIAN_MIN_SEMI}"
        errors.append({"id": "__all__", "reasons": [agg_fail], "median_f0_std_semi": median})
    # 짧은 컷 최소 길이 예외가 우회 통로가 되지 않도록 비율 상한(전체의 25% · 최소 2컷까지 허용)
    _exempt_cap = max(2, int(0.25 * max(1, len(rows))))
    if len(exempt) > _exempt_cap:
        agg_fail = agg_fail or f"too_many_short_exempt:{len(exempt)}>{_exempt_cap}"
        errors.append({"id": "__all__", "reasons": [f"too_many_short_exempt:{len(exempt)}>{_exempt_cap}"]})
    verdict = "FAIL" if (failed or agg_fail) else "PASS"
    rep = {
        "gate": "acting_gate", "version": ACTING_GATE_VERSION, "stage": stage,
        "verdict": verdict,
        "thresholds": {"f0_std_min_semi": ACTING_F0_STD_MIN_SEMI,
                       "f0_median_min_semi": ACTING_F0_MEDIAN_MIN_SEMI,
                       "short_cut_max_chars": ACTING_SHORT_CUT_MAX_CHARS,
                       "short_cut_max_seconds": ACTING_SHORT_CUT_MAX_SECONDS,
                       "style_mode_pass": ACTING_STYLE_MODE_PASS},
        "counts": {"checked": len(rows), "pass": len(passed), "fail": len(failed),
                   "exempt": len(exempt)},
        "median_f0_std_semi": median,
        "fail_cuts": [r.get("id") for r in failed],
        "exempt_cuts": [r.get("id") for r in exempt],
        "errors": errors,
        "rows": rows,
    }
    if extras:
        rep.update(extras)
    return rep


# ── 지시문 낭독(누수) 검사 — ASR 전사용 ───────────────────────────────────────
def _acting_digits_norm(s: str) -> str:
    return re.sub(r"[^0-9a-z가-힣ぁ-んァ-ヶ一-龯]", "", str(s or "").lower())


def acting_leak_scan_text(transcript: str, style: str = "", script: str = "") -> dict:
    """ASR 전사에 연기 지시문 낭독이 섞였는지 검사한다.

    · 지시문 문구(tts_style)가 전사에 그대로 나오면 누수(단, 대사 원문에 이미 있는 말이면 제외).
    · 영어/한국어 지시문 낱말(acting direction · tone · 연기 지시 · 지시문 …)이 나오면 누수.
    · 대사 대비 전사 길이비 > 1.35 또는 문자 정밀도 < 0.75 면 지시문이 덧읽힌 것으로 본다.
    """
    tr = str(transcript or "")
    hits: list[str] = []
    low = tr.lower()
    nt = _acting_digits_norm(tr)
    ns = _acting_digits_norm(script)
    nsty = _acting_digits_norm(style)
    if nsty and len(nsty) >= 4 and nsty not in ns and nsty in nt:
        hits.append("style_phrase_in_transcript")
    for ph in ACTING_LEAK_PHRASES:
        if ph in low:
            # 대사 원문에 있는 말이면 누수 아님
            if _acting_digits_norm(ph) and _acting_digits_norm(ph) in ns:
                continue
            hits.append("leak_phrase:" + ph)
    for w in ACTING_LEAK_WORDS:
        if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low):
            if _acting_digits_norm(w) in ns:
                continue
            hits.append("leak_word:" + w)
    metrics = {}
    if ns and nt:
        import difflib
        sm = difflib.SequenceMatcher(None, nt, ns)
        matched = sum(b.size for b in sm.get_matching_blocks())
        precision = matched / max(1, len(nt))
        ratio = len(nt) / max(1, len(ns))
        metrics = {"char_precision": round(precision, 3), "len_ratio": round(ratio, 3)}
        if precision < ACTING_LEAK_MIN_PRECISION and len(nt) > len(ns):
            hits.append(f"transcript_mismatch:precision={precision:.2f}")
        if ratio > ACTING_LEAK_MAX_LEN_RATIO:
            hits.append(f"transcript_len_ratio:{ratio:.2f}")
    return {"leak": bool(hits), "hits": hits, "style": style, **metrics}


# ── 우회 차단 — job · 환경변수 · CLI 어느 것으로도 게이트를 끌 수 없다 ──────────
def acting_bypass_violations(job: Optional[dict] = None, env=None, argv=None) -> list[dict]:
    """연기 게이트·해시 잠금을 끄려는 옵션 흔적을 찾는다. 흔적이 있으면 그 자체로 반려 사유."""
    v: list[dict] = []
    job = job if isinstance(job, dict) else {}
    env = os.environ if env is None else env
    for k in ACTING_BYPASS_JOB_KEYS:
        if k in job:
            val = job.get(k)
            if not (val is True or str(val).strip().lower() in ("1", "on", "true")):
                v.append({"kind": "job", "key": k, "value": val})
    for k in TTS_HASH_BYPASS_JOB_KEYS:
        if k in job:
            val = job.get(k)
            if val is False or str(val).strip().lower() in _BYPASS_FALSEY:
                v.append({"kind": "job", "key": k, "value": val})
    for k in list(ACTING_BYPASS_ENV_KEYS) + list(TTS_HASH_BYPASS_ENV_KEYS):
        try:
            raw = env.get(k, None) if hasattr(env, "get") else None
        except Exception:  # noqa: BLE001
            raw = None
        if raw is not None and str(raw).strip().lower() in _BYPASS_FALSEY:
            v.append({"kind": "env", "key": k, "value": str(raw)})
    args = list(sys.argv[1:] if argv is None else argv)
    for a in args:
        s = str(a).strip().lower()
        if any(s == p or s.startswith(p + "=") or s.startswith(p) for p in ACTING_BYPASS_CLI_PREFIXES):
            v.append({"kind": "cli", "key": str(a), "value": True})
    return v


# ---------------------------------------------------------------------------
# 셀프테스트
# ---------------------------------------------------------------------------
# ── v1.2.0 프로브 영수증(probe_ok) 검증 · 컷별 ASR 누수 검사 ─────────────────
def _acting_parse_ts(v) -> Optional[float]:
    """시각 값(ISO 문자열 · epoch 초) → epoch 초. 해석 불가면 None."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        try:
            return float(v)
        except Exception:  # noqa: BLE001
            return None
    s = str(v).strip()
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.timestamp()
    except Exception:  # noqa: BLE001
        return None


def acting_probe_prompt_sha(style: str, script: str) -> str:
    """프로브·합성 공통 프롬프트 인라인(`[지시문] 대사`)의 SHA256."""
    return acting_prompt_sha256(acting_prompt_inline(style, script))


def acting_probe_sha_for(style: str, script: str, fmt: str = ACTING_STYLE_MODE_INLINE) -> str:
    """v1.3.0 — 프롬프트 형식별 정본 프롬프트 해시(prompt_inline=[지시] 대사 · speech_metadata=전송 part JSON)."""
    if str(fmt or "").strip().lower() == ACTING_STYLE_MODE_METADATA:
        return acting_metadata_payload_sha256(style, script)
    return acting_probe_prompt_sha(style, script)


def acting_probe_receipt_problems(receipt: Optional[dict], scenes: Optional[list], model: Optional[str] = None,
                                  now: Optional[float] = None, script_for=None, style_for=None,
                                  expected_style_mode: Optional[str] = None) -> list[str]:
    """프로브 영수증(`probe_ok.json`) 검사 — 문제 목록(빈 목록이면 합격).

    · 없음/읽기불가 · verdict != PASS · gate 이름 · prompt_format 이상 · model 불일치
    · 컷 수 < ACTING_PROBE_MIN_CUTS(2) · 컷별 통과 시각 누락 · 유효기간(24h) 만료
    · 컷별: job 에 없는 컷 · 프롬프트 해시(지시문·대사가 그대로인지) 불일치 · ASR 누수 0 아님 ·
            F0 표준편차 < 하한(2.4) · 컷 verdict != PASS
    · 서로 다른 감정(지시문) 수 — job 에 여러 지시문이 있으면 프로브도 서로 달라야 한다.
    · v1.3.0 — prompt_format: prompt_inline(모든 모델) 또는 speech_metadata(gemini-3.8-* 만!).
      speech_metadata 영수증은 컷별 style_in_metadata=true · 짧은 한글 스타일(≤80자) · 전송 part 해시를 요구한다.
    script_for(scene)->str / style_for(scene)->str 을 넘기면 엔진의 숫자 독음 변환·기본 지시문까지
    같은 프롬프트를 재계산한다.
    """
    probs: list[str] = []
    if receipt is None:
        return ["receipt_missing"]
    if not isinstance(receipt, dict) or receipt.get("_bad"):
        return ["receipt_unreadable"]
    if str(receipt.get("gate") or "") != ACTING_PROBE_GATE_NAME:
        probs.append("gate_name_invalid:" + str(receipt.get("gate") or "")[:40])
    if str(receipt.get("verdict") or "").upper() != "PASS":
        probs.append("receipt_verdict_not_pass:" + str(receipt.get("verdict") or "")[:40])
    rmodel = str(receipt.get("model") or "").strip()
    fmt = str(receipt.get("prompt_format") or "").strip().lower()
    if fmt not in ACTING_STYLE_MODES_ALLOWED:
        probs.append("prompt_format_invalid:" + (fmt or "missing"))
    if not rmodel:
        probs.append("model_missing")
    elif model and rmodel != str(model).strip():
        probs.append("model_mismatch:" + rmodel + "!=" + str(model).strip())
    if fmt == ACTING_STYLE_MODE_METADATA and rmodel and not acting_metadata_model_allowed(rmodel):
        probs.append("prompt_format_speech_metadata_model_not_allowed:" + rmodel)
    if expected_style_mode:
        exp_fmt = str(expected_style_mode).strip().lower()
        if exp_fmt and fmt in ACTING_STYLE_MODES_ALLOWED and fmt != exp_fmt:
            probs.append(f"prompt_format_mismatch:{fmt}!={exp_fmt}")
    cuts = receipt.get("cuts")
    if not isinstance(cuts, list):
        cuts = []
    if len(cuts) < ACTING_PROBE_MIN_CUTS:
        probs.append(f"probe_cuts_too_few:{len(cuts)}<{ACTING_PROBE_MIN_CUTS}")
    # 시각 — created_ts/created_at/컷 passed_at 중 가장 최근 값 기준으로 유효기간 확인
    tss: list[float] = []
    for v in [receipt.get("created_ts"), receipt.get("created_at")] + [
            c.get("passed_at") for c in cuts if isinstance(c, dict)]:
        t = _acting_parse_ts(v)
        if t is not None:
            tss.append(t)
    if not tss:
        probs.append("created_at_missing")
    else:
        now_ts = float(now) if now is not None else time.time()
        age_h = (now_ts - max(tss)) / 3600.0
        if age_h < -0.25:
            probs.append(f"probe_time_in_future:{-age_h:.1f}h")
        elif age_h > ACTING_PROBE_MAX_AGE_H:
            probs.append(f"probe_expired:{age_h:.1f}h>{ACTING_PROBE_MAX_AGE_H:g}h")
    by_id: dict[str, dict] = {}
    for sc in (scenes or []):
        if isinstance(sc, dict) and sc.get("id") is not None:
            by_id[str(sc.get("id"))] = sc
    # job 이 가진 서로 다른 지시문 수 — 프로브는 가능한 한 서로 다른 감정으로 받아야 한다
    job_styles: set[str] = set()
    for sc in (scenes or []):
        if not isinstance(sc, dict):
            continue
        if sc.get("silent") is True or not str(sc.get("tts_text") or sc.get("text") or "").strip():
            continue
        sj = str(style_for(sc) if style_for else (sc.get("tts_style") or "")).strip()
        if sj:
            job_styles.add(_acting_norm_text(sj))
    distinct_need = min(ACTING_PROBE_MIN_CUTS, len(job_styles)) if job_styles else ACTING_PROBE_MIN_CUTS
    probe_styles: set[str] = set()
    good_cuts = 0
    for k, c in enumerate(cuts):
        if not isinstance(c, dict):
            probs.append(f"cut[{k}]_unreadable")
            continue
        cid = str(c.get("cut_id") or c.get("id") or "").strip()
        tag = cid or f"cut[{k}]"
        if not cid:
            probs.append(f"cut_id_missing:cut[{k}]")
            continue
        if by_id and cid not in by_id:
            probs.append(f"cut_not_in_job:{cid}")
            continue
        sc = by_id.get(cid) or {}
        cprobs: list[str] = []
        if _acting_parse_ts(c.get("passed_at")) is None:
            cprobs.append("passed_at_missing")
        style = str(style_for(sc) if style_for else (sc.get("tts_style") or "")).strip()
        script = str(script_for(sc) if script_for else (sc.get("tts_text") or sc.get("text") or "")).strip()
        if not style:
            cprobs.append("scene_style_missing")
        if not script:
            cprobs.append("scene_text_missing")
        rec_style = str(c.get("tts_style") or "").strip()
        if rec_style:
            probe_styles.add(_acting_norm_text(rec_style))
            if style and _acting_norm_text(rec_style) != _acting_norm_text(style):
                cprobs.append("tts_style_mismatch")
        elif style:
            probe_styles.add(_acting_norm_text(style))
        if fmt == ACTING_STYLE_MODE_METADATA:
            # v1.3.0 — speech_metadata 영수증: 짧은 한글 스타일 상한 · style_in_metadata=true · 전송 part 해시
            cprobs.extend(acting_style_short_korean_problems(style))
            if c.get("style_in_metadata") is not True:
                cprobs.append("style_in_metadata_not_true")
            if c.get("style_in_prompt") is True:
                cprobs.append("speech_metadata_style_in_prompt_conflict")
        fmt_cut = str(c.get("style_mode") or c.get("prompt_format") or fmt).strip().lower()
        if fmt_cut and fmt in ACTING_STYLE_MODES_ALLOWED and fmt_cut != fmt:
            cprobs.append("cut_style_mode_mismatch:" + fmt_cut)
        exp_sha = acting_probe_sha_for(style, script, fmt if fmt in ACTING_STYLE_MODES_ALLOWED else "") \
            if (style and script) else ""
        got_sha = str(c.get("prompt_sha256") or "").strip().lower()
        if not got_sha:
            cprobs.append("prompt_sha256_missing")
        elif not re.fullmatch(r"[0-9a-f]{64}", got_sha):
            cprobs.append("prompt_sha256_invalid")
        elif exp_sha and got_sha != exp_sha:
            cprobs.append("prompt_sha256_mismatch")
        rmodel_cut = str(c.get("model") or "").strip()
        if rmodel_cut and model and rmodel_cut != str(model).strip():
            cprobs.append("cut_model_mismatch:" + rmodel_cut)
        # (a) ASR 지시문 누수 0
        asr = str(c.get("asr_text") or c.get("asr") or "").strip()
        if not asr:
            cprobs.append("asr_empty")
        lh = c.get("leak_hits")
        if lh is None:
            if c.get("leak") is True:
                cprobs.append("leak_hits_missing")
        elif not isinstance(lh, list):
            cprobs.append("leak_hits_invalid")
        elif lh:
            cprobs.append("leak:" + str(lh[0])[:60])
        # (b) F0 연기 기준 통과
        f0 = c.get("f0_std_semi")
        try:
            f0v = float(f0) if f0 is not None else None
        except (TypeError, ValueError):
            f0v = None
        if f0v is None:
            cprobs.append("f0_std_missing")
        elif f0v < ACTING_F0_STD_MIN_SEMI:
            cprobs.append(f"f0_flat:{f0v}<{ACTING_F0_STD_MIN_SEMI}")
        if "f0_ok" in c and c.get("f0_ok") is not True:
            cprobs.append("f0_not_ok")
        if str(c.get("verdict") or "").upper() != "PASS":
            cprobs.append("cut_verdict_not_pass:" + str(c.get("verdict") or ""))
        if cprobs:
            probs.extend(f"{tag}:{p}" for p in cprobs)
        else:
            good_cuts += 1
    if len(probe_styles) < distinct_need:
        probs.append(f"probe_styles_not_distinct:{len(probe_styles)}<{distinct_need}")
    if len(cuts) >= ACTING_PROBE_MIN_CUTS and good_cuts < ACTING_PROBE_MIN_CUTS:
        probs.append(f"probe_good_cuts_too_few:{good_cuts}<{ACTING_PROBE_MIN_CUTS}")
    return probs


def acting_leak_scan_cut(transcript: str, style: str = "", script: str = "") -> dict:
    """컷 1개 ASR 전사 누수 검사 (v1.2.0 — 전수 검사용).

    · acting_leak_scan_text 의 지시문 어구·낱말·길이비 검사에서, ASR 이 '천 원'↔'1000원'처럼
      숫자 표기를 달리해 쓰면 오탐하는 문자 정밀도(precision) 규칙만 뺀다.
    · 지시문 앞부분이 전사에 그대로/부분 일치(LCS ≥ max(5, 지시문 길이의 50%))하면 누수 —
      ASR 이 지시문을 조금 오인식해도 잡는다(2026-12-27 EP18 v4 43/75 누수 탐지 방식).
      단, 그 부분 문자열이 대사 원문 안에 이미 있는 말이면 누수로 보지 않는다.
    """
    base = acting_leak_scan_text(transcript, style=style, script=script)
    hits = [h for h in (base.get("hits") or []) if not str(h).startswith("transcript_mismatch:")]
    nt = _acting_digits_norm(transcript)
    ns = _acting_digits_norm(style)
    nscript = _acting_digits_norm(script)
    if ns and len(ns) >= 4 and ns not in nscript and nt:
        import difflib
        head = nt[: len(ns) + 6]
        sm = difflib.SequenceMatcher(None, head, ns)
        m = sm.find_longest_match(0, len(head), 0, len(ns))
        thr = max(ACTING_LEAK_CUT_LCS_MIN, int(len(ns) * ACTING_LEAK_CUT_LCS_FRAC))
        if m.size >= thr:
            seg = head[m.a:m.a + m.size]
            if seg and seg not in nscript:
                hits.append(f"style_lcs_in_transcript:{m.size}/{len(ns)}")
    seen: set[str] = set()
    uniq: list[str] = []
    for h in hits:
        if h not in seen:
            seen.add(h)
            uniq.append(h)
    out = dict(base)
    out["hits"] = uniq
    out["leak"] = bool(uniq)
    return out


# ════════════════════════════════════════════════════════════════════════════
# Track1 (2026-12-30) — v1.17.0-track1 공용 헬퍼
#   · A1 speed 분리 TTS 캐시: base WAV(atempo 전) → 파생 WAV(atempo 적용) 비파괴 생성
#   · A2/D1 concat 전 probe 호환 검사: 코덱·해상도·fps·픽셀포맷·오디오 파라미터 일치 시만 -c copy
#   · A5 8765(dl_server) 청크 분할 전송/재개 헬퍼
#   · B1 최소 TTS 속도 1.10 · 저속 말투 문구 상수
#   · E1 오디오 타이밍 해시(입 열림 RMS 엔벨로프)
#   · A3 TTS 키 풀(라운드로빈 · 429/무효 키 쿨다운 스킵 · 지수 백오프)
#   · E5 피부색/따뜻한 순백 픽셀 판정 (stdlib 전용)
# ════════════════════════════════════════════════════════════════════════════
TRACK1_VERSION = "1.0.0"
MIN_TTS_SPEED = 1.10                   # B1 — 일괄 하한(Algenib 1.10 포함 허용 · 미만 precheck ERROR)
SLOW_STYLE_PHRASES = ("느리고", "길게 늘여서", "문장 끝을 고르게 늘이며", "끊어서")
MAX_TTS_TAKES_PER_CUT = 2              # A3 — 사용자 확정: 컷당 최대 2테이크
MAX_TTS_EPISODE_CALLS = 110            # A3 — 사용자 확정: 편당 총 110회 하드 캡
CHUNK_BYTES_DEFAULT = 131072           # A5 — dl_server /admin/file 범위 읽기 기본 청크(128KB)
UPLOAD_MAX_BYTES = 8 * 1024 * 1024     # A5 — dl_server v7.1.0 /admin/update_file 상한(8MB)


def tts_speed_tag(speed) -> str:
    """A1 — speed 파생 파일 이름 꼬리표(예: s1.100)."""
    try:
        return f"s{float(speed):.3f}"
    except (TypeError, ValueError):
        return "s1.000"


def atempo_wav_copy(src: str | Path, dst: str | Path, speed: float) -> bool:
    """A1 — 원본(src)은 그대로 두고 speed(atempo)만 적용한 사본을 dst 로 만든다.

    TTS 캐시 base WAV 를 보존한 채 속도별 파생 WAV 를 로컬 ffmpeg atempo 로 만든다(1초 내).
    반환: 실제로 atempo 를 적용했으면 True(1.0 이면 단순 복사 → False).
    """
    s = float(speed or 1.0)
    p = Path(src)
    if not p.exists():
        raise FileNotFoundError(f"wav not found: {p}")
    out = Path(dst)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp.wav")
    if abs(s - 1.0) < 0.0005:
        shutil.copyfile(p, tmp)
        os.replace(tmp, out)
        return False
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-i", str(p), "-filter:a", f"atempo={s:.4f}", "-ar", str(AUDIO_SR), "-ac", "2", str(tmp)]
    assert_no_soxr(cmd)
    try:
        subprocess.run(cmd, check=True)
        os.replace(tmp, out)
        return True
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def derive_atempo_file(base_wav: str | Path, derived_wav: str | Path, speed: float,
                       stale_if_newer: bool = True) -> dict:
    """A1 — 캐시 base WAV → speed 파생 WAV. 이미 있으면 그대로 재사용(atempo 재실행 0)."""
    bp, dp = Path(base_wav), Path(derived_wav)
    s = float(speed or 1.0)
    if abs(s - 1.0) < 0.0005:
        return {"path": str(bp), "applied": False, "cached": True, "speed": s}
    if (dp.exists() and dp.stat().st_size > 1000
            and (not stale_if_newer or not bp.exists() or dp.stat().st_mtime >= bp.stat().st_mtime)):
        return {"path": str(dp), "applied": False, "cached": True, "speed": s}
    _t0 = time.time()
    applied = atempo_wav_copy(bp, dp, s)
    return {"path": str(dp), "applied": bool(applied), "cached": False, "speed": s,
            "seconds": round(time.time() - _t0, 3)}


# ── D1 / A2 — concat 전 probe 호환 검사 ─────────────────────────────────────
def probe_segment(path: str | Path, timeout: int = 60) -> dict:
    """ffprobe 로 세그먼트 영상·오디오 파라미터를 읽는다(concat -c copy 호환 검사용)."""
    p = Path(path)
    out: dict = {"path": str(p), "exists": p.exists()}
    if not p.exists():
        return out
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams",
                            "-show_format", str(p)], capture_output=True, text=True, timeout=timeout)
        data = json.loads(r.stdout or "{}")
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v:
        try:
            fps = round(parse_fps(v.get("avg_frame_rate") or v.get("r_frame_rate") or 0), 4)
        except Exception:  # noqa: BLE001
            fps = 0.0
        out.update({"v_codec": v.get("codec_name"), "width": int(v.get("width") or 0),
                    "height": int(v.get("height") or 0), "pix_fmt": v.get("pix_fmt"),
                    "fps": fps, "profile": v.get("profile") or "",
                    "sar": v.get("sample_aspect_ratio") or "1:1",
                    "v_time_base": v.get("time_base") or "",
                    "nb_frames": int(v.get("nb_frames") or 0)})
    if a:
        out.update({"a_codec": a.get("codec_name"), "a_rate": int(a.get("sample_rate") or 0),
                    "a_channels": int(a.get("channels") or 0),
                    "a_layout": a.get("channel_layout") or ""})
    try:
        out["format_duration"] = round(float((data.get("format") or {}).get("duration") or 0), 4)
    except (TypeError, ValueError):
        out["format_duration"] = 0.0
    return out


PROBE_COMPARE_KEYS = ("v_codec", "width", "height", "pix_fmt", "fps", "profile", "sar")
PROBE_AUDIO_KEYS = ("a_codec", "a_rate", "a_channels", "a_layout")


def segment_params_diffs(ref: dict, cand: dict, check_audio: bool = True) -> list[str]:
    """D1 — probe 결과 두 개 비교. 다르면 diff 문자열 목록(빈 목록 = -c copy 호환)."""
    diffs: list[str] = []
    for k in PROBE_COMPARE_KEYS:
        a, b = ref.get(k), cand.get(k)
        if k == "fps":
            try:
                if abs(float(a or 0) - float(b or 0)) > 0.01:
                    diffs.append(f"fps:{a}!={b}")
            except (TypeError, ValueError):
                if a != b:
                    diffs.append(f"fps:{a}!={b}")
            continue
        if k == "sar":
            # '0:1'·빈 값은 ffprobe 기본 표기 차이 — 1:1 로 본다
            if str(a or "1:1") in ("0:1", ""):
                a = "1:1"
            if str(b or "1:1") in ("0:1", ""):
                b = "1:1"
        if str(a or "").strip().lower() != str(b or "").strip().lower():
            diffs.append(f"{k}:{a}!={b}")
    if check_audio:
        if bool(ref.get("a_codec")) and bool(cand.get("a_codec")):
            for k in PROBE_AUDIO_KEYS:
                if str(ref.get(k) or "").lower() != str(cand.get(k) or "").lower():
                    diffs.append(f"{k}:{ref.get(k)}!={cand.get(k)}")
        elif bool(ref.get("a_codec")) != bool(cand.get("a_codec")):
            diffs.append("audio_presence:" + ("ref_has_only" if ref.get("a_codec") else "cand_has_only"))
    return diffs


def check_concat_segments(parts, expect: dict | None = None, probe_fn=None,
                          check_audio: bool = True) -> dict:
    """D1/A2 — concat 직전 모든 세그먼트를 ffprobe 로 대조한다.

    첫 세그먼트(또는 expect)를 기준으로 코덱·해상도·fps·픽셀포맷·오디오 파라미터가 모두 같아야 ok=True.
    ok=False 면 호출부는 -c copy 대신 자동 재인코딩으로 폴백한다(qc_report["concat_fallback"]).
    """
    plist = [Path(p) for p in (parts or [])]
    probe = probe_fn or probe_segment
    infos: list[dict] = []
    for p in plist:
        try:
            infos.append(probe(str(p)))
        except Exception as exc:  # noqa: BLE001
            infos.append({"path": str(p), "exists": p.exists(), "error": f"{type(exc).__name__}: {exc}"})
    rep: dict = {"ok": False, "checked": len(plist), "mismatch": [], "ref": None, "parts": []}
    if not infos:
        rep["reason"] = "no_parts"
        return rep
    ref = dict(infos[0])
    for k, v in (expect or {}).items():
        if v not in (None, ""):
            ref[k] = round(float(v), 4) if k == "fps" else v
    rep["ref"] = {k: ref.get(k) for k in ("v_codec", "width", "height", "pix_fmt", "fps", "profile",
                                          "sar", "a_codec", "a_rate", "a_channels", "a_layout")}
    for info in infos:
        if info.get("error") or not info.get("exists", True) or not info.get("v_codec"):
            rep["mismatch"].append({"part": info.get("path"),
                                     "diffs": ["unreadable:" + str(info.get("error") or "no_video")]})
            rep["parts"].append({"path": info.get("path"), "ok": False})
            continue
        diffs = segment_params_diffs(ref, info, check_audio=check_audio)
        rep["parts"].append({"path": info.get("path"), "ok": not diffs, "diffs": diffs})
        if diffs:
            rep["mismatch"].append({"part": info.get("path"), "diffs": diffs})
    rep["ok"] = not rep["mismatch"]
    return rep


# ── A5 — 8765(dl_server) 청크 전송 헬퍼 ─────────────────────────────────────
def chunk_ranges(total_size: int, chunk_bytes: int = CHUNK_BYTES_DEFAULT) -> list[tuple[int, int]]:
    """(offset, length) 목록 — 파일을 chunk_bytes 단위로 나눈다."""
    total = max(0, int(total_size))
    cb = max(1, int(chunk_bytes))
    out: list[tuple[int, int]] = []
    off = 0
    while off < total:
        ln = min(cb, total - off)
        out.append((off, ln))
        off += ln
    return out


def _http_json(url: str, token: str | None = None, body: dict | None = None, timeout: int = 60) -> dict:
    data = None
    headers = {"Accept": "application/json"}
    if token:
        headers["X-Tablet-Token"] = token
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method=("POST" if body is not None else "GET"))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def tablet_chunked_download(base_url: str, token: str, remote_path: str, dst: str | Path,
                            chunk_bytes: int = CHUNK_BYTES_DEFAULT, retries: int = 4,
                            backoff: float = 0.5, timeout: int = 60, resume: bool = True,
                            fetch_json=None) -> dict:
    """A5 — 8765 dl_server `/admin/file?offset=&limit=` 범위 읽기로 대용량 파일을 청크·재개 다운로드.

    · chunk_bytes 마다 offset 을 올려 요청(기본 128KB = dl_server 파일 범위 읽기 단위)
    · `<dst>.part` 에 이어 쓰기 — 중단 후 다시 부르면 이어서 받는다(resume=True)
    · 실패(HTTP 오류·타임아웃·JSON 깨짐)는 backoff*2^n 지수 백오프로 retries 회 재시도
    · 받은 바이트 수가 서버 size 와 다르면 예외
    """
    t0 = time.time()
    out = Path(dst)
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    base = str(base_url).rstrip("/")
    fetcher = fetch_json or (lambda u: _http_json(u, token=token, timeout=timeout))
    resumed_from = 0
    if resume and part.exists() and part.stat().st_size > 0:
        resumed_from = part.stat().st_size
    elif part.exists():
        try:
            part.unlink()
        except OSError:
            pass
    off = resumed_from
    size: int | None = None
    chunks = 0
    wrote_any = False
    fh = part.open("ab" if (resume and resumed_from > 0) else "wb")
    try:
        while True:
            if size is not None and off >= size:
                break
            url = (f"{base}/admin/file?path={urllib.parse.quote(str(remote_path))}"
                   f"&offset={off}&limit={int(chunk_bytes)}")
            last_err: object = None
            j = None
            for attempt in range(max(1, int(retries))):
                try:
                    j = fetcher(url)
                    if not isinstance(j, dict) or not j.get("ok"):
                        raise RuntimeError(f"bad_response:{str(j)[:160]}")
                    break
                except Exception as exc:  # noqa: BLE001
                    last_err = exc
                    j = None
                    if attempt < int(retries) - 1:
                        time.sleep(float(backoff) * (2 ** attempt))
            if j is None:
                raise RuntimeError(f"chunked_download failed at offset={off}: {last_err}")
            if j.get("offset") not in (None, "") and int(j.get("offset")) != off:
                raise RuntimeError(f"chunked_download offset mismatch: asked {off}, got {j.get('offset')}")
            size = int(j.get("size") or 0)
            raw = base64.b64decode(j.get("b64") or "")
            if not raw:
                break
            fh.write(raw)
            wrote_any = True
            off += len(raw)
            chunks += 1
            if off >= size:
                break
            if len(raw) < int(chunk_bytes) and size <= off:
                break
    finally:
        fh.close()
    got = part.stat().st_size if part.exists() else 0
    if size is not None and got != size:
        raise RuntimeError(f"chunked_download size mismatch: got {got} != {size}")
    if not wrote_any and resumed_from > 0:
        pass
    os.replace(part, out)
    return {"ok": True, "path": str(out), "bytes": got, "chunks": chunks,
            "resumed_from": resumed_from, "seconds": round(time.time() - t0, 3)}


def tablet_upload_file(base_url: str, token: str, remote_path: str, src: str | Path,
                       retries: int = 3, backoff: float = 0.5, timeout: int = 180,
                       max_bytes: int = UPLOAD_MAX_BYTES, post_json=None) -> dict:
    """A5 — 8765 `/admin/update_file` 로 파일 갱신(76자 줄바꿈 base64 인코딩 + 재시도).

    dl_server v7.1.0 의 update_file 상한은 8MB(MAX_UPDATE_BYTES)라 그보다 크면 청크 분할 업로드 API 가
    없다 → 명시 오류로 거부한다(임의 분할 쓰기 금지).
    """
    p = Path(src)
    if not p.is_file():
        raise FileNotFoundError(f"file not found: {p}")
    raw = p.read_bytes()
    if len(raw) > int(max_bytes):
        raise ValueError(f"content_too_large: {len(raw)} > {max_bytes} "
                         "(dl_server v7.1.0 /admin/update_file 상한)")
    b64 = base64.encodebytes(raw).decode("ascii")   # 76자 줄바꿈 청크
    url = str(base_url).rstrip("/") + "/admin/update_file"
    poster = post_json or (lambda u, body: _http_json(u, token=token, body=body, timeout=timeout))
    last_err: object = None
    for attempt in range(max(1, int(retries))):
        try:
            j = poster(url, {"path": str(remote_path), "content_b64": b64, "token": token})
            if not isinstance(j, dict) or not j.get("ok"):
                raise RuntimeError(f"bad_response:{str(j)[:160]}")
            return {"ok": True, "bytes": len(raw), "response": j}
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < int(retries) - 1:
                time.sleep(float(backoff) * (2 ** attempt))
    raise RuntimeError(f"tablet_upload_file failed: {last_err}")


# ── E1 — 오디오 타이밍 해시(입 열림 RMS 엔벨로프) ───────────────────────────
def audio_timing_envelope(wav_path: str | Path, fps: int = 24, quant: int = 3) -> list[float]:
    """16bit PCM WAV → 프레임별 RMS 엔벨로프(0..1 정규화 · quant 자리 반올림)."""
    try:
        with wave.open(str(wav_path), "rb") as wf:
            nch, width, rate, n = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
            raw = wf.readframes(n)
    except Exception:  # noqa: BLE001
        return []
    if width != 2 or rate <= 0:
        return []
    samples = array.array("h")
    samples.frombytes(raw[: (len(raw) // 2) * 2])
    if sys.byteorder != "little":
        samples.byteswap()
    if nch > 1:
        samples = array.array("h", samples[::nch])
    per = max(1, int(round(rate / float(max(1, int(fps))))))
    vals: list[float] = []
    for i in range(0, max(0, len(samples) - per + 1), per):
        block = samples[i:i + per]
        s = sum(v * v for v in block)
        vals.append(math.sqrt(s / max(1, len(block))) / 32768.0)
    peak = max(vals) if vals else 0.0
    if peak <= 0:
        return []
    return [round(min(1.0, v / peak), int(quant)) for v in vals]


def audio_timing_hash(wav_path: str | Path, fps: int = 24, quant: int = 3) -> str:
    """E1 — 오디오 속도/타이밍이 바뀌면 달라지는 해시(RMS 엔벨로프 + 프레임 수).

    scene 캐시 키에 넣어, 속도만 바뀐 재렌더에서 입 열림 시각(mouth_open)이 자동 재계산되게 한다.
    """
    env = audio_timing_envelope(wav_path, fps, quant)
    if not env:
        return ""
    payload = {"fps": int(fps), "n": len(env), "q": int(quant), "env": env}
    return hashlib.sha1(_stable_json(payload).encode("utf-8")).hexdigest()[:20]


# ── A3 — TTS 키 풀 ──────────────────────────────────────────────────────────
class TtsKeyPool:
    """A3 — TTS 키 풀: 워커별 라운드로빈 + 429(65s)/무효(3600s) 쿨다운 스킵 + 지수 백오프."""

    def __init__(self, keys, cooldown_429: float = 65.0, cooldown_invalid: float = 3600.0,
                 backoff_base: float = 2.0, backoff_max: float = 16.0,
                 sleep_fn=time.sleep, clock_fn=time.time):
        self.keys = [str(k) for k in (keys or []) if str(k or "").strip()]
        self.cooldown_429 = float(cooldown_429)
        self.cooldown_invalid = float(cooldown_invalid)
        self.backoff_base = float(backoff_base)
        self.backoff_max = float(backoff_max)
        self._sleep = sleep_fn
        self._clock = clock_fn
        self._lock = threading.Lock()
        self._next = 0
        self.cooldown_until: dict[int, float] = {}
        self.stats = {"picks": 0, "cooldown_429": 0, "invalid": 0, "waits": 0, "exhausted": 0}

    def __len__(self) -> int:
        return len(self.keys)

    def available(self) -> list[int]:
        now = self._clock()
        return [i for i in range(len(self.keys)) if self.cooldown_until.get(i, 0.0) <= now]

    def pick(self, max_wait: float = 70.0):
        """사용 가능한 키 인덱스(0-based). 없으면 가장 빨리 풀리는 키를 max_wait 안에서 기다린다.
        max_wait 초과면 None."""
        if not self.keys:
            return None
        deadline = self._clock() + max(0.0, float(max_wait))
        while True:
            with self._lock:
                now = self._clock()
                n = len(self.keys)
                for off in range(n):
                    idx = (self._next + off) % n
                    if self.cooldown_until.get(idx, 0.0) <= now:
                        self._next = (idx + 1) % n
                        self.stats["picks"] += 1
                        return idx
                soonest = min(self.cooldown_until.get(i, 0.0) for i in range(n))
            wait = max(0.0, soonest - self._clock())
            if wait <= 0 or self._clock() + wait > deadline:
                with self._lock:
                    self.stats["exhausted"] += 1
                return None
            with self._lock:
                self.stats["waits"] += 1
            self._sleep(min(wait, max(0.0, deadline - self._clock())) + 0.01)

    def mark_429(self, idx: int, retry_after: float | None = None) -> float:
        cd = float(retry_after) if retry_after else self.cooldown_429
        with self._lock:
            self.cooldown_until[int(idx)] = self._clock() + cd
            self.stats["cooldown_429"] += 1
        return cd

    def mark_invalid(self, idx: int, retry_after: float | None = None) -> float:
        cd = float(retry_after) if retry_after else self.cooldown_invalid
        with self._lock:
            self.cooldown_until[int(idx)] = self._clock() + cd
            self.stats["invalid"] += 1
        return cd

    def backoff_delay(self, attempt: int) -> float:
        """지수 백오프 2 → 4 → 8 → 16s."""
        return float(min(self.backoff_max, self.backoff_base * (2 ** max(0, int(attempt)))))

    def sleep_backoff(self, attempt: int) -> float:
        d = self.backoff_delay(attempt)
        self._sleep(d)
        return d


# ── E5 — 피부색 / 따뜻한 순백 픽셀 판정 (stdlib 전용) ──────────────────────
def skin_pixel_kind(r: int, g: int, b: int) -> str:
    """E5 — 픽셀 분류: 'skin'(살색) · 'warm_white'(따뜻한 순백 · R−B>20) · 'other'.

    · skin       : YCbCr 피부 마스크(Cb 77..127 · Cr 133..173) + Kovac RGB 가드
                   (R>95 · G>40 · B>20 · max-min>15 · |R−G|>15 · R>G · R>B) — 어두운 빨강(입 안)은 피부가 아니다
    · warm_white : 순백에 가까운 따뜻한 색(min(R,G,B)>=200 · R-B>20) — 얼굴 ROI 순백 누출
    """
    r, g, b = int(r), int(g), int(b)
    if min(r, g, b) >= 200 and (r - b) > 20:
        return "warm_white"
    if r <= 95 or g <= 40 or b <= 20 or r <= g or r <= b:
        return "other"
    if (max(r, g, b) - min(r, g, b)) <= 15 or abs(r - g) <= 15:
        return "other"
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = 128 + (b - y) * 0.564
    cr = 128 + (r - y) * 0.713
    if 77 <= cb <= 127 and 133 <= cr <= 173:
        return "skin"
    return "other"


def rgb_buffer_stats(rgb_bytes: bytes, w: int, h: int, step: int = 2) -> dict:
    """RGB24 버퍼에서 skin / warm_white 비율을 센다(step 픽셀 격자 표본)."""
    total = skin = warm = 0
    st = max(1, int(step))
    n = min(len(rgb_bytes) // 3, int(w) * int(h))
    for y in range(0, int(h), st):
        row = y * int(w)
        for x in range(0, int(w), st):
            i = row + x
            if i >= n:
                continue
            o = i * 3
            r, g, b = rgb_bytes[o], rgb_bytes[o + 1], rgb_bytes[o + 2]
            total += 1
            kind = skin_pixel_kind(r, g, b)
            if kind == "skin":
                skin += 1
            elif kind == "warm_white":
                warm += 1
    if total == 0:
        return {"total": 0, "skin": 0, "warm_white": 0, "skin_ratio": 0.0, "warm_white_ratio": 0.0}
    return {"total": total, "skin": skin, "warm_white": warm,
            "skin_ratio": round(skin / total, 4), "warm_white_ratio": round(warm / total, 4)}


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

        # 5-b. v1.4.0 — manifest_lock 재진입 + 4스레드 동시 register/touch 80항목 보존
        lroot = tmp / "cache_lock"
        lroot.mkdir()
        _l_errs: list[str] = []
        with manifest_lock(lroot):
            with manifest_lock(lroot):          # 재진입(중첩) 통과
                manifest_register(lroot, "scene", "nested", "scene/nested", size_bytes=8)

        def _lock_worker(ti: int) -> None:
            try:
                for k in range(20):
                    key = f"t{ti}_{k}"
                    manifest_register(lroot, "scene", key, f"scene/{key}", size_bytes=16)
                    manifest_touch(lroot, "scene", key)
            except Exception as e:  # noqa: BLE001
                _l_errs.append(f"{type(e).__name__}: {e}")

        _ths = [threading.Thread(target=_lock_worker, args=(t,)) for t in range(4)]
        for _t in _ths:
            _t.start()
        for _t in _ths:
            _t.join()
        _lman = manifest_load(lroot)
        check("manifest_lock 동시 register/touch 4스레드 81항목 보존",
              not _l_errs and len(_lman.get("entries", {})) == 81,
              f"entries={len(_lman.get('entries', {}))} errs={_l_errs[:2]}")
        check("manifest_lock 파일(.manifest.lock)", (lroot / ".manifest.lock").exists())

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

        # 12. v1.1.0 연기(acting) 게이트 공용 규칙 — 프롬프트 인라인 · sidecar 증명 · 우회 차단
        pr = acting_prompt_inline("낮고 담담하게", "천 원 빵을 팔았습니다.")
        check("acting_prompt_inline", pr == "[낮고 담담하게] 천 원 빵을 팔았습니다.")
        fld = acting_sidecar_fields("낮고 담담하게", "천 원 빵을 팔았습니다.", pr)
        check("acting_sidecar_fields", fld["style_mode"] == "prompt_inline" and fld["style_in_prompt"] is True
              and fld["tts_prompt_sha256"] == acting_prompt_sha256(pr) and len(fld["tts_prompt_sha256"]) == 64)
        sc_t = {"id": "S01", "tts_text": "천 원 빵을 팔았습니다.", "tts_style": "낮고 담담하게"}
        bad = dict(fld, tts_text="천 원 빵을 팔았습니다.")
        bad["style_mode"] = "speech_metadata"
        p_bad = acting_sidecar_problems(bad, sc_t)
        check("acting_sidecar_problems metadata 필드 없는 sidecar FAIL",
              "model_missing" in p_bad and "style_in_metadata_not_true" in p_bad, str(p_bad))
        fld2 = dict(fld, tts_text="천 원 빵을 팔았습니다.")
        check("acting_sidecar_problems 정상 PASS", acting_sidecar_problems(fld2, sc_t) == [])
        # v1.3.0 — 3.8 전용 speech_metadata 정식 허용 / 차단
        meta_script = "천 원 빵을 팔았습니다."
        mf = acting_sidecar_fields_metadata("낮고 담담하게", meta_script, "gemini-3.8-flash-tts")
        mf_s = dict(mf, tts_text=meta_script)
        check("speech_metadata 3.8 정상 sidecar PASS", acting_sidecar_problems(mf_s, sc_t) == [],
              str(acting_sidecar_problems(mf_s, sc_t)))
        mf25 = dict(mf, tts_text=meta_script, model="gemini-2.5-flash-preview-tts")
        check("speech_metadata 2.5 모델 차단",
              any(p.startswith("speech_metadata_model_not_allowed") for p in acting_sidecar_problems(mf25, sc_t)))
        long_style = "아주 " * 40 + "길게"
        mfl = dict(mf, tts_text=meta_script, tts_style=long_style)
        mfl["speech_metadata"] = {"style": long_style}
        mfl["tts_prompt_sha256"] = acting_metadata_payload_sha256(long_style, meta_script)
        mfl["tts_prompt"] = acting_metadata_prompt_text(long_style, meta_script)
        check("speech_metadata 긴 스타일(>80자) 차단",
              any("style_too_long" in p for p in acting_sidecar_problems(mfl, dict(sc_t, tts_style=long_style))))
        mf_en = acting_sidecar_fields_metadata("Speak like a low narrator", meta_script, "gemini-3.8-flash-tts")
        check("speech_metadata 영문 스타일 차단",
              "style_not_korean" in acting_sidecar_problems(dict(mf_en, tts_text=meta_script),
                                                           dict(sc_t, tts_style="Speak like a low narrator")))
        mf_sh = dict(mf, tts_text=meta_script, tts_prompt_sha256="0" * 64)
        check("speech_metadata 전송 part 해시 불일치 차단",
              "tts_prompt_sha256_mismatch" in acting_sidecar_problems(mf_sh, sc_t))
        sc_inj = dict(sc_t, tts_text="[낮고 담담하게] 천 원 빵을 팔았습니다.")
        mf_inj = dict(mf, tts_text=sc_inj["tts_text"], tts_prompt_sha256=acting_metadata_payload_sha256("낮고 담담하게", sc_inj["tts_text"]),
                      tts_prompt=acting_metadata_prompt_text("낮고 담담하게", sc_inj["tts_text"]))
        p_inj = acting_sidecar_problems(mf_inj, sc_inj)
        check("speech_metadata 지시문·괄호 혼입 tts_text 차단",
              "script_contains_style" in p_inj and "script_has_bracket_tag" in p_inj, str(p_inj))
        check("acting_bypass_violations",
              bool(acting_bypass_violations(job={"tts_hash_lock": False}, env={}, argv=[]))
              and bool(acting_bypass_violations(job={}, env={"TTS_HASH_LOCK": "0"}, argv=[]))
              and bool(acting_bypass_violations(job={}, env={}, argv=["--skip-acting-gate"]))
              and acting_bypass_violations(job={}, env={}, argv=[]) == [])
        check("acting_leak_scan_text",
              acting_leak_scan_text("Acting direction: low tone. 안녕하세요.", style="낮게", script="안녕하세요.")["leak"]
              and not acting_leak_scan_text("안녕하세요 반갑습니다.", style="낮게", script="안녕하세요 반갑습니다.")["leak"])

        # 13. v1.2.0 프로브 영수증(probe_ok) · 컷별 누수 검사
        scs = [
            {"id": "S01", "tts_text": "천 원 빵을 천이백 원으로 올린 날 손님이 삼 분의 일로 줄었습니다.", "tts_style": "낮고 담담하게 충격을 전하며"},
            {"id": "S02", "tts_text": "십 개월 만에 가게를 접고, 빚 천백만 원이 남았습니다.", "tts_style": "지치고 체념한 한숨을 섞어"},
            {"id": "S03", "tts_text": "천 원 빵이라면서 천이백 원 받는 건 사기입니다.", "tts_style": "배신감에 목소리를 높여 따지며"},
        ]
        now_ts = 1800000000.0
        rcuts = []
        for sc_i in scs[:2]:
            rcuts.append({"cut_id": sc_i["id"], "model": TTS_MODEL_DEFAULT,
                          "prompt_sha256": acting_probe_prompt_sha(sc_i["tts_style"], sc_i["tts_text"]),
                          "asr_text": sc_i["tts_text"], "leak_hits": [], "f0_std_semi": 3.6, "f0_ok": True,
                          "verdict": "PASS", "passed_at": datetime.datetime.fromtimestamp(now_ts - 60, datetime.timezone.utc).isoformat()})
        rc_good = {"gate": ACTING_PROBE_GATE_NAME, "version": ACTING_PROBE_VERSION, "verdict": "PASS",
                   "model": TTS_MODEL_DEFAULT, "prompt_format": "prompt_inline",
                   "created_at": datetime.datetime.fromtimestamp(now_ts - 60, datetime.timezone.utc).isoformat(),
                   "created_ts": now_ts - 60, "cuts": rcuts}
        check("acting_probe_receipt_problems 정상 PASS",
              acting_probe_receipt_problems(rc_good, scs, model=TTS_MODEL_DEFAULT, now=now_ts) == [],
              str(acting_probe_receipt_problems(rc_good, scs, model=TTS_MODEL_DEFAULT, now=now_ts)))
        check("acting_probe_receipt_problems 없음 FAIL",
              acting_probe_receipt_problems(None, scs, model=TTS_MODEL_DEFAULT, now=now_ts) == ["receipt_missing"])
        rc_leak = json.loads(json.dumps(rc_good))
        rc_leak["cuts"][0]["leak_hits"] = ["style_lcs_in_transcript:9/13"]
        check("acting_probe_receipt_problems 누수 1컷 FAIL",
              any("leak:" in p for p in acting_probe_receipt_problems(rc_leak, scs, model=TTS_MODEL_DEFAULT, now=now_ts)))
        rc_flat = json.loads(json.dumps(rc_good))
        rc_flat["cuts"][1]["f0_std_semi"] = 1.8
        check("acting_probe_receipt_problems F0 미달 FAIL",
              any("f0_flat" in p for p in acting_probe_receipt_problems(rc_flat, scs, model=TTS_MODEL_DEFAULT, now=now_ts)))
        rc_meta = json.loads(json.dumps(rc_good))
        rc_meta["prompt_format"] = "speech_metadata.style"
        check("acting_probe_receipt_problems 이상한 prompt_format FAIL",
              any("prompt_format_invalid" in p
                  for p in acting_probe_receipt_problems(rc_meta, scs, model=TTS_MODEL_DEFAULT, now=now_ts)))
        # v1.3.0 — speech_metadata 영수증: 3.8 허용 · 2.5 차단 · style_in_metadata/스타일 상한/전송 part 해시
        rc_m38 = {"gate": ACTING_PROBE_GATE_NAME, "version": ACTING_PROBE_VERSION, "verdict": "PASS",
                  "model": "gemini-3.8-flash-tts", "prompt_format": "speech_metadata",
                  "created_at": datetime.datetime.fromtimestamp(now_ts - 60, datetime.timezone.utc).isoformat(),
                  "created_ts": now_ts - 60, "cuts": []}
        for sc_i in scs[:2]:
            rc_m38["cuts"].append({"cut_id": sc_i["id"], "model": "gemini-3.8-flash-tts",
                                   "prompt_sha256": acting_metadata_payload_sha256(sc_i["tts_style"], sc_i["tts_text"]),
                                   "style_in_metadata": True, "asr_text": sc_i["tts_text"], "leak_hits": [],
                                   "f0_std_semi": 3.6, "f0_ok": True, "verdict": "PASS",
                                   "passed_at": datetime.datetime.fromtimestamp(now_ts - 60, datetime.timezone.utc).isoformat()})
        p_m38 = acting_probe_receipt_problems(rc_m38, scs, model="gemini-3.8-flash-tts", now=now_ts,
                                              expected_style_mode="speech_metadata")
        check("speech_metadata 영수증 3.8 PASS", p_m38 == [], str(p_m38))
        rc_m25 = json.loads(json.dumps(rc_m38)); rc_m25["model"] = "gemini-2.5-flash-preview-tts"
        for cc in rc_m25["cuts"]: cc["model"] = "gemini-2.5-flash-preview-tts"
        p_m25 = acting_probe_receipt_problems(rc_m25, scs, model="gemini-2.5-flash-preview-tts", now=now_ts)
        check("speech_metadata 영수증 2.5 모델 차단",
              any("prompt_format_speech_metadata_model_not_allowed" in p for p in p_m25), str(p_m25))
        rc_m38_nm = json.loads(json.dumps(rc_m38)); rc_m38_nm["cuts"][0].pop("style_in_metadata")
        check("speech_metadata 영수증 style_in_metadata 누락 차단",
              any("style_in_metadata_not_true" in p for p in acting_probe_receipt_problems(
                  rc_m38_nm, scs, model="gemini-3.8-flash-tts", now=now_ts)), str(rc_m38_nm["cuts"][0]))
        check("prompt_format 기대값 불일치 차단",
              any("prompt_format_mismatch" in p for p in acting_probe_receipt_problems(
                  rc_good, scs, model=TTS_MODEL_DEFAULT, now=now_ts, expected_style_mode="speech_metadata")))
        rc_exp = json.loads(json.dumps(rc_good))
        check("acting_probe_receipt_problems 만료 FAIL",
              any("probe_expired" in p for p in acting_probe_receipt_problems(rc_exp, scs, model=TTS_MODEL_DEFAULT,
                                                                           now=now_ts + 25 * 3600)))
        rc_sha = json.loads(json.dumps(rc_good))
        rc_sha["cuts"][0]["prompt_sha256"] = "0" * 64
        check("acting_probe_receipt_problems 프롬프트 해시 불일치 FAIL",
              any("prompt_sha256_mismatch" in p for p in acting_probe_receipt_problems(rc_sha, scs, model=TTS_MODEL_DEFAULT, now=now_ts)))
        check("acting_leak_scan_cut 정상 전사 → 누수 아님",
              not acting_leak_scan_cut("천 원 빵을 1000원 빵으로 바꾼 날 손님이 줄었습니다.", style="낮고 담담하게 충격을 전하며",
                                       script="천 원 빵을 천이백 원으로 올린 날, 손님이 삼 분의 일로 줄었습니다.")["leak"])
        check("acting_leak_scan_cut 지시문 부분 일치 → 누수",
              acting_leak_scan_cut("배신감에 목소리를 높여 따지며 천원빵이라면서 1200원 받는 건 사기입니다",
                                   style="배신감에 목소리를 높여 따지며", script="천 원 빵이라면서 천이백 원 받는 건 사기입니다.")["leak"])
        check("acting_bypass_violations 프로브 우회 env",
              bool(acting_bypass_violations(job={}, env={"TTS_PROBE_GATE": "off"}, argv=[])))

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