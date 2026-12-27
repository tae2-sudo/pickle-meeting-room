#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""태블릿(샤오신 패드 13 프로 · Termux) 쇼츠 렌더 워커 서버 v1.0.0

GitHub Actions 대신 **태블릿이 직접** FFmpeg 로 쇼츠를 렌더한다.
기존 다운로드 서버(기본 8787)는 건드리지 않고, 이 서버는 별도 포트(기본 8788)로 뜬다.

    GET  /health                상태(토큰 불필요) — features 에 "render" 를 보고한다
    POST /render                렌더 요청(토큰 필요) → {ok, job_id, key, status}
    GET  /status/{job_id}       진행 상태·진행률·로그 요약(토큰 필요)
    GET  /output/{job_id}.mp4   완성 MP4 (Range 지원 · 토큰 또는 작업별 key)
    GET  /output/{job_id}_nosub.mp4       무자막 마스터 out/longform_nosub.mp4 (v1.11.0)
    GET  /output/{job_id}_preview540.mp4  검수용 540p out/longform_final_preview540.mp4 (v1.11.0)
    GET  /thumb/{job_id}.png    썸네일 (Range 지원 · 토큰 또는 작업별 key)
    GET  /jobs                  최근 작업 목록(토큰 필요)
    ⚡ POST /render 의 speed=normal|hw|fast|qc · base_cache · reuse_base (2026-12-07)
       base_cache=true 로 한 번 렌더하면 클린 베이스(컷편집+오디오)를 캐시에 남기고,
       자막·제목만 바꾼 재요청은 reuse_base=true(또는 mode=recut)로 컷편집·TTS를 건너뛴다.
    ⚡ POST /render-longform 의 encode_speed=normal|hw|fast|qc · base_cache · reuse_base (2026-12-07)
       롱폼은 speed 가 TTS 말하기 속도라 인코딩 프리셋은 encode_speed 로 따로 받는다.
    POST /admin/cleanup         오래된 작업 폴더 정리(토큰 필요)
    POST /admin/cancel          실행 중 작업 취소(토큰 필요)
    DELETE /presets/<name>      캐릭터 프리셋 삭제 — presets/.trash/characters/ 로 이동(토큰 필요)
    POST /presets/delete        캐릭터 프리셋 일괄 삭제 {names:[…]} (토큰 필요)
    POST /report                새 터널 주소를 우리 서버(tablet-bridge)에 자동 보고(토큰 필요)

환경변수 (start-render.sh 가 env.sh 를 읽어 넘긴다)
    TABLET_DL_TOKEN          필수. 기존 다운로드 서버와 같은 토큰
    TABLET_RENDER_PORT       8788
    TABLET_RENDER_HOST       0.0.0.0
    TABLET_RENDER_DIR        이 파일이 있는 폴더
    TABLET_ENGINE_DIR        렌더 엔진(render_shorts.py·shorts_fx.py·fonts·bgm) 폴더
    TABLET_JOBS_DIR          작업 폴더
    TABLET_RENDER_TIMEOUT    작업 1건 제한 시간(초, 기본 3600)
    TABLET_RENDER_KEEP       완료 작업 보관 개수(기본 10)
    TABLET_ORPHAN_MIN_AGE    고아 ffmpeg 로 판정할 최소 나이(초, 기본 3600 · 0 이면 가드 끔)
    TABLET_ORPHAN_SWEEP_SEC  고아 ffmpeg 점검 주기(초, 기본 300)
    TABLET_DL_LOCAL_URL      로컬 다운로드 서버 (기본 http://127.0.0.1:8787)
    TABLET_BRIDGE_URL        예) https://<ref>.supabase.co/functions/v1/tablet-bridge
    TABLET_RENDER_PUBLIC_URL 새 터널 주소(있으면 시작할 때 자동 보고)
    GEMINI_TTS_KEY(_2.._30)  Gemini TTS 키 30개 풀 (렌더 엔진이 읽는다)
"""

from __future__ import annotations

import argparse
import base64
import hmac
import json
import os
import queue
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SERVICE = "tablet-render"
# 2026-12-17 v1.9.0 — 롱폼 와따씨 확장(v1.8.0)·카메라 워킹(v1.9.0) 필드 통과 + build_job cfg NameError 수정
# 2026-12-23 v1.10.0 — 롱폼 2단 QC 강제(qc/auto_trim/outro/sub_cues/id 화이트리스트),
#   kr/rescenews tts_preset 기본값 오발동 축소, qc_verdict·요약 노출, /health 200 로그 노이즈 제거,
#   server.log 로테이션, list_presets base 프레임 폴백.
# 2026-12-24 v1.10.3 — /render-longform top-level audio 배열 화이트리스트 누락 수정(무음 렌더 방지)
# 2026-12-26 v1.11.0 — out/longform_nosub.mp4 노출(/output/<id>_nosub.mp4 · has_nosub 필드),
#   검수용 540p 노출(/output/<id>_preview540.mp4), 코드 입·눈·화풍·BGM 정책 옵션 화이트리스트 통과
VERSION = "1.11.0"
# 2026-12-23 v1.10.2 — 롱폼 기본 fps 20 → 24 (실전 EP15/EP17·가이드 1280×720@24 와 통일 · 명시 fps 는 그대로 존중)
DEFAULT_LONGFORM_FPS = 24

# ⚡ 인코딩 속도 프리셋 (2026-12-07) — /render 페이로드의 speed 로 고른다
ENCODE_SPEEDS = {
    "normal": "libx264 medium crf22 5.6M · 1080x1920 (기본·현행)",
    "hw": "h264_mediacodec main 8M · 1080x1920 (하드웨어 · 20초 클립 8.3s→2.9s)",
    "fast": "libx264 veryfast crf18 · 1080x1920 (8.3s→4.4s · 화질 medium 이상)",
    "qc": "libx264 ultrafast crf26 · 540x960 (검수용 · 8.3s→1.3s)",
}
# ⚡ 롱폼 인코딩 속도 프리셋 (2026-12-07) — 필드명은 encode_speed
#   롱폼의 speed 는 TTS 말하기 속도(기본 1.10)라 절대 덮지 않는다.
LONGFORM_ENCODE_SPEEDS = {
    "normal": "libx264 veryfast crf20 · 원래 해상도 (기본·현행)",
    "hw": "h264_mediacodec main g30 8M · 원래 해상도 (하드웨어)",
    "fast": "libx264 veryfast crf18 · 원래 해상도 (화질 현행 이상)",
    "qc": "libx264 ultrafast crf26 · 720p→640x360 · 1080p→960x540 (검수용)",
}
_LF_SPEED_ALIAS = {"": "normal", "default": "normal", "medium": "normal", "orig": "normal",
                   "preview": "qc", "draft": "qc", "quick": "qc",
                   "gpu": "hw", "hardware": "hw", "fast-hw": "hw",
                   "ultra": "fast", "veryfast": "fast"}
KIND_SHORTS = "shorts"
KIND_LONGFORM = "longform"
KIND_DUO = "duo_anime"   # 2026-12-26 — 2인 리미티드 애니 전용(render_duo_anime.py), 기존 롱폼과 완전 분리
# 확정 TTS (2026-12-12 태쁘님 확정) — 롱폼 엔진은 엑스의 고백 엔진이라 기본 프리셋을 박아 둔다.
#   요청이 tts_preset 을 주면 그걸 쓰고, 없으면 메인(Algenib·style_C3·1.25배속·무음 0.55초 상한).
DEFAULT_LONGFORM_TTS_PRESET = "xgoback_main"

HERE = Path(__file__).resolve().parent
DEFAULT_ENGINE = HERE / "engine"
DEFAULT_JOBS = HERE / "jobs"
MAX_BODY = 8 * 1024 * 1024     # 롱폼: 장면 이미지(data URL)까지 넉넉히
MAX_QUEUE = 6
CHUNK = 256 * 1024


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime())


def human_mb(n: int | float | None) -> str:
    try:
        v = float(n or 0)
    except (TypeError, ValueError):
        return "?"
    if v >= 1024 * 1024 * 1024:
        return f"{v / 1073741824:.1f}GB"
    return f"{v / 1048576:.0f}MB"


def _read_qc_meta(job_dir: Path) -> dict:
    """out/qc_report.json → 서버 응답에 노출할 QC 요약(2026-12-23 v1.10.0)."""
    p = job_dir / "out" / "qc_report.json"
    if not p.exists():
        return {}
    try:
        r = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    gqa = ((r.get("postcheck") or {}).get("gemini_audio_qa") or {})
    lo = r.get("loudness") or {}
    return {
        "qc_verdict": r.get("qc_verdict"),
        "qc_failed_scenes": [{"id": f.get("id"), "reason": f.get("reason")}
                             for f in (r.get("failed_scenes") or [])[:10]],
        "qc_summary": {
            "precheck": (r.get("precheck") or {}).get("verdict"),
            "postcheck": (r.get("postcheck") or {}).get("verdict"),
            "auto_heal": len([h for h in (r.get("auto_heal") or []) if h.get("attempts")]),
            "loudness_i": lo.get("input_i"), "loudness_tp": lo.get("input_tp"),
            "expression_map": len(r.get("expression_map") or []),
            "subtitle_split": len(r.get("subtitle_split") or []),
            "tts_numerals": (r.get("tts_numerals") or {}).get("count", 0),
            "gemini_audio_qa": gqa.get("status") or "SKIP",
            # 2026-12-23 v1.10.1 — 2차 패치: 시각 QA · 주인공 화풍 게이트 · lipsync 시트
            "visual_qa": (r.get("visual_qa") or {}).get("status") or "SKIP",
            "hero_style": (r.get("hero_style") or {}).get("verdict") or "SKIP",
            "lipsync_qc": bool((r.get("lipsync_qc") or {}).get("path")),
            # v1.11.0 (2026-12-26) — 코드 입·눈 · 실제 프레임 눈검수 시트 · 신규 게이트 요약
            "frame_qc": bool((r.get("frame_qc_sheets") or {}).get("blink_qc")
                             or (r.get("frame_qc_sheets") or {}).get("mouth_qc")
                             or (r.get("frame_qc_sheets") or {}).get("qc_grid_1s")),
            "mouth_code": len(r.get("mouth_code") or []),
            "blink_code": len(r.get("blink_code") or []),
            "bg_dup": (r.get("bg_dup") or {}).get("status") or "SKIP",
            "style_gate": (r.get("style_gate") or {}).get("status") or "SKIP",
            "tts_korean": (r.get("tts_korean_gate") or {}).get("status") or "SKIP",
            "bgm_policy": (r.get("bgm_policy") or {}).get("status") or "SKIP",
            "report": f"/jobs/{job_dir.name}/qc_report.json",
            "summary": f"/jobs/{job_dir.name}/qc_summary.html",
        },
    }


def _rotate_log_if_big(max_bytes: int = 2 * 1024 * 1024, keep_bytes: int = 256 * 1024) -> bool:
    """logs/server.log 가 2MB 를 넘으면 최근 256KB 만 server.log.1 로 남기고 비운다(copytruncate).

    start-render.sh 가 server.log 를 O_APPEND(>>) 로 열어 두므로 truncate 뒤에도 이어서 쓰인다.
    """
    try:
        lg = HERE / "logs" / "server.log"
        if not lg.exists() or lg.stat().st_size <= max_bytes:
            return False
        with open(lg, "rb") as f:
            f.seek(-keep_bytes, os.SEEK_END)
            tail = f.read()
        (lg.parent / "server.log.1").write_bytes(tail)
        with open(lg, "r+b") as f:
            f.truncate(0)
        print(f"[log] server.log 로테이션 — 최근 {len(tail) // 1024}KB → server.log.1", flush=True)
        return True
    except Exception:  # noqa: BLE001
        return False


def _log_rotate_loop() -> None:
    while True:
        time.sleep(1800)
        _rotate_log_if_big()


# ─────────────── 프로세스 그룹 · 고아 ffmpeg 가드 (2026-12-07) ───────────────
#  렌더 잡이 타임아웃·예외·서버 재시작으로 끊겨도 자식 ffmpeg 가 남아 CPU 를
#  붙잡지 않도록 ① 잡을 새 세션(프로세스 그룹)으로 띄우고 끝나는 모든 경로에서
#  그룹을 통째로 거두며 ② 그래도 남은 고아 ffmpeg 만 골라 정리한다.
ORPHAN_MIN_AGE = int(os.environ.get("TABLET_ORPHAN_MIN_AGE") or 3600)   # 0 = 가드 끔
ORPHAN_SWEEP_SEC = max(30, int(os.environ.get("TABLET_ORPHAN_SWEEP_SEC") or 300))
FFMPEG_NAMES = ("ffmpeg",)


def _signal_group(pgid: int, sig: int) -> bool:
    if not pgid or pgid <= 1:
        return False
    try:
        os.killpg(pgid, sig)
        return True
    except Exception:  # noqa: BLE001 — 이미 사라진 그룹이면 그만
        return False


def _group_pids(pgid: int) -> list[int]:
    """해당 프로세스 그룹에 남아 있는 살아있는 PID (좀비는 제외)."""
    out: list[int] = []
    if not pgid or pgid <= 1:
        return out
    try:
        entries = os.listdir("/proc")
    except Exception:  # noqa: BLE001
        return out
    for name in entries:
        if not name.isdigit():
            continue
        pid = int(name)
        st = _proc_stat(pid)
        if st and st[1] == pgid and _proc_state(pid) not in ("Z", "X"):
            out.append(pid)
    return out


def _group_alive(pgid: int) -> bool:
    if not pgid or pgid <= 1:
        return False
    return bool(_group_pids(pgid))


def _pid_alive(pid: int) -> bool:
    """살아있는가 — 좀비(Z)/이미 사라진 프로세스는 False."""
    if not pid or pid <= 1:
        return False
    if _proc_state(pid) in ("Z", "X"):
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:  # noqa: BLE001
        return False


def _proc_state(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return ""
    r = raw.rfind(")")
    if r < 0:
        return ""
    return raw[r + 2:r + 3].strip()


def _uptime_sec() -> float:
    """부팅 후 경과 초. 안드로이드 Termux 는 /proc/uptime 이 막혀(권한) monotonic 으로 대신한다."""
    try:
        return float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0])
    except Exception:  # noqa: BLE001
        return time.monotonic()


def _proc_stat(pid: int) -> tuple[int, int, float] | None:
    """(ppid, pgid, 살아온 초). /proc 을 막는 커널이면 None."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return None
    r = raw.rfind(")")
    if r < 0:
        return None
    try:
        f = raw[r + 2:].split()
        ppid = int(f[1])
        pgid = int(f[2])
        start_ticks = int(f[19])
        hz = os.sysconf("SC_CLK_TCK") or 100
        return ppid, pgid, max(0.0, _uptime_sec() - start_ticks / float(hz))
    except Exception:  # noqa: BLE001
        return None


def _proc_cmdline(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except Exception:  # noqa: BLE001
        return ""
    return raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()


def _proc_cwd(pid: int) -> str | None:
    try:
        return os.readlink(f"/proc/{pid}/cwd")
    except Exception:  # noqa: BLE001
        return None


def _ffmpeg_pids() -> list[int]:
    """지금 살아있는 ffmpeg 프로세스 PID 목록(자기 자신 제외)."""
    out: list[int] = []
    try:
        entries = os.listdir("/proc")
    except Exception:  # noqa: BLE001
        return out
    me = os.getpid()
    for name in entries:
        if not name.isdigit():
            continue
        pid = int(name)
        if pid == me:
            continue
        cmd = _proc_cmdline(pid)
        if not cmd:
            continue
        exe = os.path.basename(cmd.split(" ", 1)[0])
        if any(exe.startswith(n) for n in FFMPEG_NAMES):
            out.append(pid)
    return out


# ─────────────────────────── 작업 저장소 ───────────────────────────
class Store:
    """작업 큐 + 실행 + 상태 보관. 한 번에 TABLET_RENDER_WORKERS 건만 실제로 돈다."""

    def __init__(self, engine: Path, jobs: Path, token: str, timeout: int, keep: int, workers: int = 1):
        self.engine = engine
        self.jobs = jobs
        self.token = token
        self.timeout = timeout
        self.keep = keep
        self.workers = max(1, workers)
        self.q: "queue.Queue[str]" = queue.Queue()
        self.lock = threading.Lock()
        self.meta: dict[str, dict] = {}
        self.procs: dict[str, subprocess.Popen] = {}
        self.pgids: dict[str, int] = {}          # 잡별 프로세스 그룹 ID (고아 가드가 참고)
        self.orphan_kills = 0
        self.orphan_checks = 0
        self.orphan_last: dict = {}
        self.started = time.time()
        jobs.mkdir(parents=True, exist_ok=True)
        self._load_existing()
        for i in range(self.workers):
            t = threading.Thread(target=self._worker, name=f"render-{i}", daemon=True)
            t.start()
        if ORPHAN_MIN_AGE > 0:
            t = threading.Thread(target=self._orphan_loop, name="orphan-guard", daemon=True)
            t.start()

    # ── 디스크에 남은 작업 되살리기(서버 재시작 뒤에도 상태 유지) ──
    def _load_existing(self) -> None:
        for p in sorted(self.jobs.iterdir()):
            mp = p / "meta.json"
            if not (p.is_dir() and mp.exists()):
                continue
            try:
                m = json.loads(mp.read_text(encoding="utf-8"))
            except Exception:
                continue
            if m.get("status") in ("queued", "running"):
                # 서버가 꺼지는 바람에 끝난 작업 — 결과물이 있으면 done, 없으면 error
                out = p / "out" / ("longform_final.mp4" if m.get("kind") in (KIND_LONGFORM, KIND_DUO) else "shorts_final.mp4")
                if not out.exists():
                    out = p / "out" / "shorts_final.mp4"
                m["status"] = "done" if out.exists() else "error"
                if m["status"] == "error":
                    m["error"] = m.get("error") or "서버가 재시작되어 작업이 중단되었습니다."
                self._save_meta(p.name, m)
            self.meta[p.name] = m

    def _save_meta(self, job_id: str, m: dict) -> None:
        d = self.jobs / job_id
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "meta.json.tmp"
        tmp.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(d / "meta.json")

    def update(self, job_id: str, **kw) -> dict:
        with self.lock:
            m = self.meta.setdefault(job_id, {"job_id": job_id})
            m.update(kw)
            m["updated_at"] = now_iso()
            if m.get("status") in ("done", "error"):
                m["finished_at"] = m.get("finished_at") or now_iso()
            self._save_meta(job_id, m)
            return dict(m)

    def queue_size(self) -> int:
        return self.q.qsize() + sum(1 for m in self.meta.values() if m.get("status") == "running")

    def create(self, job: dict, origin: str = "", kind: str = KIND_SHORTS) -> dict:
        job_id = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
        key = secrets.token_hex(12)
        d = self.jobs / job_id
        (d / "out").mkdir(parents=True, exist_ok=True)
        (d / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
        meta = {
            "job_id": job_id,
            "status": "queued",
            "key": key,
            "kind": kind,
            "channel": job.get("channel"),
            "title": (job.get("top_line1") or job.get("title") or "")[:80],
            "created_at": now_iso(),
            "progress": 0,
            "stage": "대기 중",
            "origin": origin,
            "error": "",
        }
        with self.lock:
            self.meta[job_id] = meta
            self._save_meta(job_id, meta)
        self.q.put(job_id)
        return meta

    def _worker(self) -> None:
        while True:
            job_id = self.q.get()
            try:
                self._run(job_id)
            except Exception as e:  # noqa: BLE001 — 워커는 절대 죽으면 안 된다
                self.update(job_id, status="error", error=f"{type(e).__name__}: {e}")
            finally:
                self.q.task_done()
                try:
                    self.sweep_orphans()   # 잡이 끝날 때마다 남은 자식 ffmpeg 점검
                except Exception:  # noqa: BLE001 — 가드가 워커를 죽이면 안 된다
                    pass

    def _run(self, job_id: str) -> None:
        d = self.jobs / job_id
        job_json = d / "job.json"
        log_path = d / "log.txt"
        self.update(job_id, status="running", stage="시작", progress=1,
                    started_at=now_iso(), pid=None, error="")

        env = dict(os.environ)
        env["OUT_DIR"] = str(d / "out")
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        # 태블릿 자신의 다운로드 서버(8787)를 로컬로 쓴다 — 터널을 돌지 않아 빠르다.
        local_dl = (env.get("TABLET_DL_LOCAL_URL") or "http://127.0.0.1:8787").strip().rstrip("/")
        if local_dl:
            env["TABLET_DL_URL"] = local_dl
        # 태블릿에서는 yt-dlp 자동 업그레이드를 하지 않는다(렌더가 느려짐) — start-render.sh update-ytdlp
        env.setdefault("YTDLP_UPGRADE", "0")

        kind = (self.meta.get(job_id) or {}).get("kind") or KIND_SHORTS
        if kind == KIND_LONGFORM:
            engine_name = "render_longform.py"
        elif kind == KIND_DUO:
            engine_name = "render_duo_anime.py"
        else:
            engine_name = "render_shorts.py"
        cmd = [sys.executable, str(self.engine / engine_name), str(job_json)]
        proc: subprocess.Popen | None = None
        pgid = 0
        try:
            with open(log_path, "wb") as lf:
                lf.write(f"[worker] {now_iso()} start {job_id}\n".encode())
                lf.flush()
                # start_new_session=True → 이 잡이 새 세션/프로세스 그룹의 리더가 되고,
                # 그 아래 ffmpeg·timeout·sh 자식이 모두 같은 그룹에 묶인다.
                proc = subprocess.Popen(
                    cmd, cwd=str(self.engine), stdout=lf, stderr=subprocess.STDOUT,
                    env=env, start_new_session=True,
                )
                pgid = proc.pid          # 세션 리더라서 pgid == pid
                with self.lock:
                    self.procs[job_id] = proc
                    self.pgids[job_id] = pgid
                self.update(job_id, pid=proc.pid)
                deadline = time.time() + self.timeout
                while True:
                    rc = proc.poll()
                    if rc is not None:
                        break
                    if time.time() > deadline:
                        self._kill(proc)
                        self.update(job_id, status="error",
                                    error=f"제한 시간({self.timeout}초)을 넘겨 중단했습니다.")
                        return
                    if self.meta.get(job_id, {}).get("cancel"):
                        self._kill(proc)
                        self.update(job_id, status="error", error="사용자가 취소했습니다.")
                        return
                    prog, stage = self._progress(job_id, d)
                    self.update(job_id, progress=prog, stage=stage)
                    time.sleep(2)
        finally:
            with self.lock:
                self.procs.pop(job_id, None)
                self.pgids.pop(job_id, None)
            # 정상 완료·예외·타임아웃·취소 어느 경로로 끝나도 잡의 그룹을 통째로 거둔다.
            if proc is not None:
                self._reap_group(pgid, proc)

        out_mp4 = d / "out" / ("longform_final.mp4" if kind in (KIND_LONGFORM, KIND_DUO) else "shorts_final.mp4")
        if kind in (KIND_LONGFORM, KIND_DUO) and not out_mp4.exists():
            out_mp4 = d / "out" / "shorts_final.mp4"
        out_thumb = d / "out" / "thumb.png"
        if rc == 0 and out_mp4.exists() and out_mp4.stat().st_size > 10000:
            extra = {}
            prev_json = d / "out" / "preview.json"
            if kind == KIND_LONGFORM and prev_json.exists():
                try:
                    extra["preview"] = bool(json.loads(prev_json.read_text(encoding="utf-8")).get("preview"))
                except Exception:  # noqa: BLE001
                    extra["preview"] = True
            extra.update(_read_qc_meta(d))
            # v1.11.0 (2026-12-26) — 이미 자동 저장되는 무자막 마스터(out/longform_nosub.mp4) 노출
            if kind == KIND_LONGFORM:
                _nosub = d / "out" / "longform_nosub.mp4"
                if _nosub.exists() and _nosub.stat().st_size > 10000:
                    extra["has_nosub"] = True
                    extra["nosub_size"] = _nosub.stat().st_size
                    extra["nosub_path"] = "out/longform_nosub.mp4"
                    extra["nosub_url"] = f"/output/{job_id}_nosub.mp4"
                _p540 = d / "out" / "longform_final_preview540.mp4"
                if _p540.exists() and _p540.stat().st_size > 10000:
                    extra["has_preview540"] = True
                    extra["preview540_size"] = _p540.stat().st_size
                    extra["preview540_path"] = "out/longform_final_preview540.mp4"
                    extra["preview540_url"] = f"/output/{job_id}_preview540.mp4"
            self.update(
                job_id, status="done", progress=100, stage="완료", rc=rc,
                size=out_mp4.stat().st_size, has_output=True,
                has_thumb=out_thumb.exists(), finished_at=now_iso(), error="", **extra,
            )
            self.cleanup(keep_this=job_id)
        else:
            tail = self.log_tail(d, 12)
            _qcm = _read_qc_meta(d)
            self.update(job_id, status="error", rc=rc, progress=self.meta.get(job_id, {}).get("progress", 0),
                        error=self._guess_error(tail) or f"렌더 실패 (exit {rc})", **_qcm)

    def _kill(self, proc: subprocess.Popen) -> None:
        """잡 하나(프로세스 그룹 전체)를 SIGTERM → SIGKILL 로 확실히 끝낸다."""
        pgid = proc.pid          # start_new_session=True → 그룹 ID 는 리더 pid
        try:
            pgid = os.getpgid(proc.pid) or pgid
        except Exception:  # noqa: BLE001 — 이미 회수됐으면 기억한 값으로
            pass
        _signal_group(pgid, signal.SIGTERM)
        try:
            proc.wait(timeout=8)
        except Exception:  # noqa: BLE001
            pass
        # 리더가 죽어도 그룹에 남은 ffmpeg(자식·손자)까지 확실히 끝낸다.
        for _ in range(20):
            if not _group_alive(pgid):
                break
            time.sleep(0.1)
        if _group_alive(pgid):
            _signal_group(pgid, signal.SIGKILL)
        try:
            proc.wait(timeout=3)
        except Exception:  # noqa: BLE001
            pass

    def _reap_group(self, pgid: int, proc: subprocess.Popen | None = None) -> None:
        """잡이 끝난 뒤 같은 프로세스 그룹에 남은 자식(ffmpeg 등)을 조용히 정리한다."""
        if proc is not None and proc.poll() is None:
            self._kill(proc)
            return
        if not _group_alive(pgid):
            return
        _signal_group(pgid, signal.SIGTERM)
        for _ in range(20):          # 최대 2초
            if not _group_alive(pgid):
                return
            time.sleep(0.1)
        _signal_group(pgid, signal.SIGKILL)
        self._orphan_log(f"[group] 잡 종료 후 남은 프로세스 그룹 정리 pgid={pgid}")

    # ── 고아 ffmpeg 가드 ──
    def _orphan_log(self, line: str) -> None:
        msg = f"{now_iso()} {line}"
        print(msg, flush=True)
        try:
            d = self.jobs.parent / "logs"
            d.mkdir(parents=True, exist_ok=True)
            with open(d / "orphan_guard.log", "a", encoding="utf-8") as f:
                f.write(msg + "\n")
        except Exception:  # noqa: BLE001
            pass

    def _orphan_loop(self) -> None:
        time.sleep(20)               # 기동 직후 넘어온 고아(서버 재시작)부터 한 번
        while True:
            try:
                self.sweep_orphans()
            except Exception as e:  # noqa: BLE001
                self._orphan_log(f"[orphan] 점검 실패(무시): {type(e).__name__}: {e}")
            time.sleep(ORPHAN_SWEEP_SEC)

    def sweep_orphans(self) -> dict:
        """작업 폴더가 사라졌거나 부모가 없는, 오래 남은 ffmpeg 만 골라 정리한다.

        지금 돌고 있는 잡(running/queued)의 프로세스 그룹과 jobs 폴더 밖에서
        사용자가 직접 돌리는 ffmpeg 는 절대 건드리지 않는다.
        """
        if ORPHAN_MIN_AGE <= 0:
            return {"enabled": False}
        with self.lock:
            active_pgid = {v for v in self.pgids.values() if v > 1}
            active_jobs = {j for j, m in self.meta.items() if m.get("status") in ("running", "queued")}
        for j in active_jobs:
            pid = (self.meta.get(j) or {}).get("pid")
            if isinstance(pid, int) and pid > 1:
                active_pgid.add(pid)
        jobs_root = str(self.jobs).rstrip("/")
        killed: list[int] = []
        for pid in _ffmpeg_pids():
            st = _proc_stat(pid)
            if st is None:
                continue
            ppid, pgid, age = st
            if pgid in active_pgid or pid in active_pgid:
                continue                     # 지금 돌고 있는 잡
            if age < ORPHAN_MIN_AGE:
                continue                     # 아직 정상일 수 있다 — 나이 기준으로만
            cwd = _proc_cwd(pid)
            job_id = ""
            if cwd:
                plain = cwd[:-len(" (deleted)")] if cwd.endswith(" (deleted)") else cwd
                if plain == jobs_root or plain.startswith(jobs_root + "/"):
                    parts = plain[len(jobs_root):].strip("/").split("/")
                    job_id = parts[0] if parts and parts[0] else ""
            why = ""
            if cwd is None:
                why = "cwd 없음(이미 사라진 작업 폴더)"
            elif cwd.endswith(" (deleted)"):
                why = "작업 폴더가 삭제됨"
            elif job_id:
                if job_id in active_jobs:
                    continue
                m = self.meta.get(job_id) or {}
                if m.get("status") in ("running", "queued"):
                    continue
                why = f"잡 {job_id} 가 없거나 끝남(status={m.get('status')})"
            elif ppid <= 1:
                why = "부모가 없는 고아"
            if not why:
                continue                     # jobs 밖 사용자 ffmpeg 등 — 손대지 않는다
            self._terminate_orphan(pid, why, age)
            killed.append(pid)
        with self.lock:
            self.orphan_checks += 1
        return {"enabled": True, "killed": killed}

    def _terminate_orphan(self, pid: int, why: str, age: float) -> None:
        cmd = _proc_cmdline(pid)
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:  # noqa: BLE001
            pass
        for _ in range(50):              # 최대 5초
            if not _pid_alive(pid):
                break
            time.sleep(0.1)
        if _pid_alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:  # noqa: BLE001
                pass
        with self.lock:
            self.orphan_kills += 1
            self.orphan_last = {"pid": pid, "age_s": int(age), "why": why,
                                "at": now_iso(), "cmd": cmd[:200]}
        self._orphan_log(f"[orphan] 정리 pid={pid} age={int(age)}s why={why} cmd={cmd[:160]}")

    def _guess_error(self, tail: list[str]) -> str:
        for line in reversed(tail):
            s = line.strip()
            if not s:
                continue
            if s.startswith("[source]") or "Error" in s or "error" in s or "❌" in s:
                return s[:300]
        return ""

    def _progress(self, job_id: str, d: Path) -> tuple[int, str]:
        tail = self.log_tail(d, 80)
        stage = "준비"
        prog = 3
        dur = 0.0
        frames = 0
        for line in tail:
            m_pct = re.search(r"\[longform\]\s*pct=(\d+)", line)
            if "[longform]" in line:
                stage = "롱폼 렌더"
                if m_pct:
                    prog = max(prog, min(99, int(m_pct.group(1))))
                continue
            if "[layout]" in line:
                prog, stage = max(prog, 6), "화면 배치"
            elif "[tts]" in line or "TTS" in line:
                prog, stage = max(prog, 12), "AI 음성 생성"
            elif "[audio] duration" in line:
                m = re.search(r"duration=([\d.]+)", line)
                if m:
                    dur = float(m.group(1))
                prog, stage = max(prog, 20), "음성 길이 측정"
            elif "[source]" in line:
                prog, stage = max(prog, 26), "원본 영상 받는 중"
                if "OK" in line or "downloaded" in line:
                    prog = max(prog, 40)
            elif "[bgm]" in line:
                prog, stage = max(prog, 45), "BGM 준비"
            elif "[job]" in line:
                prog, stage = max(prog, 8), "작업 해석"
            elif re.search(r"frame=\s*\d+", line):
                m = re.search(r"frame=\s*(\d+)", line)
                if m:
                    frames = int(m.group(1))
                prog, stage = max(prog, 55), "FFmpeg 렌더"
            elif "[done]" in line:
                prog, stage = 100, "완료"
        if frames and dur > 0:
            pct = 55 + int(40 * min(1.0, frames / max(1.0, dur * 30)))
            prog = max(prog, min(98, pct))
        return min(99 if prog < 100 else 100, prog), stage

    def log_tail(self, d: Path, n: int = 25) -> list[str]:
        p = d / "log.txt"
        if not p.exists():
            return []
        try:
            size = p.stat().st_size
            with open(p, "rb") as f:
                if size > 96 * 1024:
                    f.seek(-96 * 1024, os.SEEK_END)
                raw = f.read().decode("utf-8", "replace")
        except Exception:
            return []
        lines = [ln.rstrip("\r") for ln in raw.splitlines() if ln.strip()]
        return lines[-n:]

    def status(self, job_id: str) -> dict | None:
        m = self.meta.get(job_id)
        if not m:
            return None
        d = self.jobs / job_id
        out = dict(m)
        out["log_tail"] = self.log_tail(d, 20)
        if m.get("status") == "queued":
            out["queue_position"] = max(1, self.q.qsize()) if not self.q.empty() else 1
        out["output_url"] = f"/output/{job_id}.mp4"
        out["thumb_url"] = f"/thumb/{job_id}.png"
        if "qc_verdict" not in out:
            out.update(_read_qc_meta(d))
        return out

    def cleanup(self, keep_this: str | None = None) -> int:
        done = [m for m in self.meta.values() if m.get("status") in ("done", "error")]
        done.sort(key=lambda m: m.get("created_at") or "")
        removed = 0
        while len(done) > self.keep:
            m = done.pop(0)
            jid = m["job_id"]
            if jid == keep_this:
                continue
            d = self.jobs / jid
            try:
                shutil.rmtree(d, ignore_errors=True)
                self.meta.pop(jid, None)
                removed += 1
            except Exception:
                pass
        return removed


# ─────────────────────────── 요청 처리 ───────────────────────────
class Handler(BaseHTTPRequestHandler):
    server_version = f"{SERVICE}/{VERSION}"
    protocol_version = "HTTP/1.1"

    # ── 공통 ──
    def log_message(self, fmt, *args):  # noqa: A003 — 기본 로그는 한 줄로 짧게
        try:
            line = fmt % args
        except Exception:  # noqa: BLE001
            line = str(fmt)
        # 2026-12-23 v1.10.0 — /health 200 폴링은 server.log 를 도배하므로 남기지 않는다
        if "/health" in line and " 200 " in line:
            return
        sys.stderr.write("[http] %s %s\n" % (self.address_string(), line))

    @property
    def store(self) -> Store:
        return self.server.store  # type: ignore[attr-defined]

    @property
    def token(self) -> str:
        return self.server.token  # type: ignore[attr-defined]

    def _cors(self) -> dict:
        origin = self.headers.get("Origin") or "*"
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, POST, DELETE, HEAD, OPTIONS",
            "Access-Control-Allow-Headers": "content-type, x-tablet-token, authorization, range",
            "Access-Control-Expose-Headers": "content-length, content-range, accept-ranges",
            "Access-Control-Max-Age": "86400",
            "Vary": "Origin",
        }

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
              extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in self._cors().items():
            self.send_header(k, v)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def json(self, code: int, obj: dict, extra: dict | None = None) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), extra=extra)

    def _auth(self, job_key: str | None = None) -> bool:
        if self.token:
            got = (self.headers.get("x-tablet-token") or "").strip()
            if not got:
                a = self.headers.get("authorization") or ""
                if a.lower().startswith("bearer "):
                    got = a[7:].strip()
            if not got:
                got = (self.qs.get("token") or [""])[0].strip()
            if got and hmac.compare_digest(got, self.token):
                return True
        if job_key:
            k = (self.qs.get("k") or [""])[0].strip()
            if k and hmac.compare_digest(k, job_key):
                return True
        return False

    def _parse(self) -> None:
        u = urllib.parse.urlsplit(self.path)
        self.path_only = urllib.parse.unquote(u.path.rstrip("/") or "/")
        self.qs = urllib.parse.parse_qs(u.query)

    # ── GET/HEAD ──
    def do_OPTIONS(self):  # noqa: N802
        self._parse()
        self._send(204, b"")

    def do_HEAD(self):  # noqa: N802
        self.do_GET()

    def do_DELETE(self):  # noqa: N802
        self._parse()
        p = self.path_only
        try:
            m = re.match(r"^/presets/([^/]{1,64})$", p)
            if m:
                if not self._auth():
                    return self.json(401, {"ok": False, "error": "unauthorized"})
                try:
                    r = delete_preset(m.group(1))
                except ValueError as e:
                    return self.json(400, {"ok": False, "error": "bad_preset", "message": str(e)})
                if not r.get("deleted"):
                    return self.json(404, {"ok": False, "error": "preset_not_found", "name": r.get("name")})
                return self.json(200, {"ok": True, **r})
            return self.json(404, {"ok": False, "error": "not_found", "path": p})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self.json(500, {"ok": False, "error": "internal", "detail": f"{type(e).__name__}: {e}"[:300]})

    def do_GET(self):  # noqa: N802
        self._parse()
        p = self.path_only
        try:
            if p in ("/", ""):
                return self.json(200, {
                    "ok": True, "service": SERVICE, "version": VERSION,
                    "features": ["render", "range", "status", "thumb", "longform", "longform_preview", "longform_cache"],
                    "hint": "POST /render (쇼츠) · POST /render-longform (16:9 롱폼) · GET /status/{job_id}",
                })
            if p == "/health":
                return self.json(200, self._health(), extra={"Cache-Control": "no-store"})

            m = re.match(r"^/status/([A-Za-z0-9_-]{6,64})$", p)
            if m:
                jid = m.group(1)
                if not self._auth(self._job_key(jid)):
                    return self.json(401, {"ok": False, "error": "unauthorized"})
                st = self.store.status(jid)
                if not st:
                    return self.json(404, {"ok": False, "error": "job_not_found", "job_id": jid})
                return self.json(200, {"ok": True, **st})

            # v1.11.0 (2026-12-26) — 무자막 마스터(out/longform_nosub.mp4) · 검수용 540p 다운로드 노출
            m = re.match(r"^/output/([A-Za-z0-9_-]{6,64})_nosub\.mp4$", p)
            if m:
                return self._serve_job_file(m.group(1), "out/longform_nosub.mp4", "video/mp4")
            m = re.match(r"^/output/([A-Za-z0-9_-]{6,64})_preview540\.mp4$", p)
            if m:
                return self._serve_job_file(m.group(1), "out/longform_final_preview540.mp4", "video/mp4")
            m = re.match(r"^/output/([A-Za-z0-9_-]{6,64})\.mp4$", p)
            if m:
                jid = m.group(1)
                rel = "out/shorts_final.mp4"
                if (self.store.meta.get(jid) or {}).get("kind") in (KIND_LONGFORM, KIND_DUO):
                    rel = "out/longform_final.mp4"
                    if not (self.store.jobs / jid / rel).exists():
                        rel = "out/shorts_final.mp4"
                return self._serve_job_file(jid, rel, "video/mp4")
            m = re.match(r"^/thumb/([A-Za-z0-9_-]{6,64})\.png$", p)
            if m:
                return self._serve_job_file(m.group(1), "out/thumb.png", "image/png")

            if p == "/jobs":
                if not self._auth():
                    return self.json(401, {"ok": False, "error": "unauthorized"})
                items = sorted(self.store.meta.values(), key=lambda m: m.get("created_at") or "", reverse=True)[:20]
                return self.json(200, {"ok": True, "jobs": [
                    {k: m.get(k) for k in ("job_id", "status", "channel", "title", "created_at", "size",
                                           "progress", "qc_verdict", "qc_failed_scenes", "qc_summary")}
                    for m in items
                ]})
            if p == "/presets":
                if not self._auth():
                    return self.json(401, {"ok": False, "error": "unauthorized"})
                return self.json(200, {"ok": True, "root": str(preset_root()),
                                       "presets": list_presets()}, extra={"Cache-Control": "no-store"})
            m = re.match(r"^/preset-thumb/([^/]{1,64})\.png$", p)
            if m:
                if not self._auth():
                    return self.json(401, {"ok": False, "error": "unauthorized"})
                d = _preset_dir(m.group(1))
                if not d:
                    return self.json(404, {"ok": False, "error": "preset_not_found"})
                _, frames = _preset_frames(d.name, d)
                base = frames.get("base") or next(iter(frames.values()), None)   # v1.10.0 — base 누락 프리셋 폴백
                if not base:
                    return self.json(404, {"ok": False, "error": "no_base_frame"})
                bp = Path(base)
                if not bp.is_absolute():
                    bp = d / bp
                if not bp.exists():
                    return self.json(404, {"ok": False, "error": "thumb_missing"})
                return self._serve_range(bp, "image/png")
            return self.json(404, {"ok": False, "error": "not_found", "path": p})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self.json(500, {"ok": False, "error": "internal", "detail": f"{type(e).__name__}: {e}"[:300]})

    def _job_key(self, job_id: str) -> str | None:
        m = self.store.meta.get(job_id)
        return m.get("key") if m else None

    def _serve_job_file(self, job_id: str, rel: str, ctype: str) -> None:
        if not self._auth(self._job_key(job_id)):
            return self.json(401, {"ok": False, "error": "unauthorized"})
        path = self.store.jobs / job_id / rel
        if not path.exists() or path.stat().st_size <= 0:
            return self.json(404, {"ok": False, "error": "not_ready", "job_id": job_id})
        self._serve_range(path, ctype)

    def _serve_range(self, path: Path, ctype: str) -> None:
        size = path.stat().st_size
        start, end = 0, size - 1
        status = 200
        rng = (self.headers.get("Range") or "").strip()
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)$", rng)
            if not m:
                return self._send(416, b"", extra={"Content-Range": f"bytes */{size}"})
            s, e = m.group(1), m.group(2)
            if s:
                start = int(s)
                end = int(e) if e else size - 1
            elif e:
                start = max(0, size - int(e))
                end = size - 1
            if start >= size or start > end:
                return self._send(416, b"", extra={"Content-Range": f"bytes */{size}"})
            end = min(end, size - 1)
            status = 206

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "public, max-age=3600")
        for k, v in self._cors().items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    buf = f.read(min(CHUNK, left))
                    if not buf:
                        break
                    self.wfile.write(buf)
                    left -= len(buf)
        except (BrokenPipeError, ConnectionResetError):
            pass  # <video> 가 앞부분만 받고 끊는 건 정상

    def _health(self) -> dict:
        eng = self.store.engine
        files = {
            "render_shorts.py": (eng / "render_shorts.py").exists(),
            "render_longform.py": (eng / "render_longform.py").exists(),
            "render_duo_anime.py": (eng / "render_duo_anime.py").exists(),
            "sfx": len(list((eng / "sfx").glob("*"))) if (eng / "sfx").is_dir() else 0,
            "shorts_fx.py": (eng / "shorts_fx.py").exists(),
            "fonts": any((eng / "fonts").glob("*")) if (eng / "fonts").is_dir() else False,
            "bgm": len(list((eng / "bgm").glob("*"))) if (eng / "bgm").is_dir() else 0,
            "wojak": len(list((eng.parent / "assets" / "wojak").glob("*.png")))
            if (eng.parent / "assets" / "wojak").is_dir() else 0,
        }
        feats = ["render", "range", "status", "thumb", "speed-presets", "subs-recut",
                 "process-group-kill", "orphan-guard", "preset-delete",
                 "longform-qc-gate", "longform-subcues", "qc-report",
                 "hero-style-gate", "visual-qa", "bg-reuse", "voice-age",
                 # v1.10.2 — 3차 마감: 3.8 TTS speech_metadata·누수 가드·메타 커버리지 INFO·fps 24 기본·Seed-VC 재시도
                 "tts-leak-guard", "speech-metadata-tts", "meta-coverage", "fps24-default", "seedvc-retry",
                 # v1.10.3 — /render-longform top-level audio 배열 통과(화이트리스트 누락 수정 · 무음 렌더 방지)
                 "longform-audio-array",
                 # v1.11.0 — 무자막 마스터·540p 노출 · 코드 입 3단/코드 눈 깜빡임 · 눈검수 시트 · 정책 게이트
                 "longform-nosub", "longform-preview540-url", "code-mouth-half", "code-blink",
                 "frame-qc-sheets", "bg-dup-guard", "style-gate-hook", "tts-korean-gate", "bgm-whitelist"]
        if files.get("render_duo_anime.py"):
            feats.append("duo-anime")   # 2026-12-26 — POST /render-duo-anime (2인 리미티드 애니 전용)
        if files["shorts_fx.py"]:
            feats.append("fancy")
        if files["render_longform.py"]:
            feats.extend(["longform", "longform_preview", "longform_cache",
                          "longform-encode-presets", "longform-base-cache",
                          "longform-overlay", "longform-multichar", "longform-expressions",
                          "longform-subtitle-styles", "longform-presets"])
        presets = list_presets()
        files["character_presets"] = len(presets)
        # 장면 캐시 현황 — 웹앱이 "캐시 준비됨"을 보여 줄 수 있게 크기·개수를 같이 돌려준다
        cache = {"dir": os.path.expanduser("~/longform_cache"), "scenes": 0, "mb": 0}
        try:
            cdir = Path(cache["dir"]) / "scene"
            if cdir.is_dir():
                n, tot = 0, 0
                for e in cdir.iterdir():
                    if e.is_dir():
                        n += 1
                        for f in e.glob("*"):
                            try:
                                tot += f.stat().st_size
                            except Exception:  # noqa: BLE001
                                pass
                cache["scenes"] = n
                cache["mb"] = round(tot / 1048576.0, 1)
        except Exception:  # noqa: BLE001
            pass
        try:
            free = shutil.disk_usage(str(self.store.jobs)).free
        except Exception:
            free = 0
        _pool = [k.strip() for k in (os.environ.get("GEMINI_TTS_KEYS", "") or "").split(",") if k.strip()]
        for _i in range(1, 31):
            _k = (os.environ.get("GEMINI_TTS_KEY" if _i == 1 else "GEMINI_TTS_KEY_%d" % _i, "") or "").strip()
            if _k:
                _pool.append(_k)
        keys = len(set(_pool))   # 2026-12-28 — Gemini TTS 키 풀 1~30(중복 제거)
        m = self.store.meta
        return {
            "ok": bool(files["render_shorts.py"]),
            "service": SERVICE,
            "version": VERSION,
            "features": feats,
            "busy": any(x.get("status") == "running" for x in m.values()),
            "queue": self.store.q.qsize(),
            "jobs": {
                "queued": sum(a for a in [self.store.q.qsize()]),
                "running": sum(1 for x in m.values() if x.get("status") == "running"),
                "done": sum(1 for x in m.values() if x.get("status") == "done"),
                "error": sum(1 for x in m.values() if x.get("status") == "error"),
            },
            "engine": {"dir": str(eng), "files": files,
                       "render_shorts_mb": round((eng / "render_shorts.py").stat().st_size / 1048576, 2)
                       if (eng / "render_shorts.py").exists() else 0},
            "character_presets": [p["name"] for p in presets],
            "tts_keys": keys,
            "encode_speeds": ENCODE_SPEEDS,
            "longform_encode_speeds": LONGFORM_ENCODE_SPEEDS,
            "cache": cache,
            "token_set": bool(self.token),
            "disk_free": human_mb(free),
            "uptime_s": int(time.time() - self.store.started),
            "orphan_guard": {"min_age_s": ORPHAN_MIN_AGE, "sweep_sec": ORPHAN_SWEEP_SEC,
                             "checks": self.store.orphan_checks, "killed": self.store.orphan_kills,
                             "last": self.store.orphan_last},
            "time": now_iso(),
        }

    # ── POST ──
    def do_POST(self):  # noqa: N802
        self._parse()
        p = self.path_only
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self.json(413, {"ok": False, "error": "payload_too_large"})
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(body, dict):
                body = {}
        except Exception:
            return self.json(400, {"ok": False, "error": "bad_json"})
        try:
            if p == "/render-longform":
                return self._handle_render(body, kind=KIND_LONGFORM)
            if p == "/render-duo-anime":
                # 2026-12-26 — 2인 리미티드 애니 전용 엔진(render_duo_anime.py)으로 분리 실행
                return self._handle_render(body, kind=KIND_DUO)
            if p in ("/presets", "/preset"):
                if not self._auth():
                    return self.json(401, {"ok": False, "error": "unauthorized"})
                try:
                    saved = save_preset(body)
                except ValueError as e:
                    return self.json(400, {"ok": False, "error": "bad_preset", "message": str(e)})
                return self.json(200, {"ok": True, **saved})
            if p == "/presets/delete":
                if not self._auth():
                    return self.json(401, {"ok": False, "error": "unauthorized"})
                names = body.get("names")
                if names is None and body.get("name") is not None:
                    names = [body.get("name")]
                if not isinstance(names, list) or not any(str(x or "").strip() for x in names):
                    return self.json(400, {"ok": False, "error": "bad_request", "message": "names 배열이 필요합니다."})
                return self.json(200, {"ok": True, **delete_presets(names)})
            if p == "/render":
                formed = str(body.get("mode") or "").strip().lower() == "longform"
                return self._handle_render(body, kind=KIND_LONGFORM if formed else KIND_SHORTS)
            if p == "/report":
                if not self._auth():
                    return self.json(401, {"ok": False, "error": "unauthorized"})
                return self._handle_report(body)
            if p == "/admin/cleanup":
                if not self._auth():
                    return self.json(401, {"ok": False, "error": "unauthorized"})
                n = self.store.cleanup()
                return self.json(200, {"ok": True, "removed": n})
            if p == "/admin/cancel":
                if not self._auth():
                    return self.json(401, {"ok": False, "error": "unauthorized"})
                jid = str(body.get("job_id") or (self.qs.get("id") or [""])[0]).strip()
                if jid not in self.store.meta:
                    return self.json(404, {"ok": False, "error": "job_not_found"})
                self.store.update(jid, cancel=True)
                proc = self.store.procs.get(jid)
                if proc:
                    self.store._kill(proc)
                return self.json(200, {"ok": True, "job_id": jid, "cancelled": True})
            return self.json(404, {"ok": False, "error": "not_found", "path": p})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self.json(500, {"ok": False, "error": "internal", "detail": f"{type(e).__name__}: {e}"[:300]})

    def _handle_render(self, body: dict, kind: str = KIND_SHORTS) -> None:
        if not self.token:
            return self.json(403, {
                "ok": False, "error": "token_not_configured",
                "message": "TABLET_DL_TOKEN 이 설정되지 않았습니다. env.sh 를 채우고 다시 시작해 주세요.",
            })
        if not self._auth():
            return self.json(401, {"ok": False, "error": "unauthorized"})
        if kind == KIND_LONGFORM:
            engine_file = "render_longform.py"
        elif kind == KIND_DUO:
            engine_file = "render_duo_anime.py"
        else:
            engine_file = "render_shorts.py"
        if not (self.store.engine / engine_file).exists():
            return self.json(409, {
                "ok": False, "error": "engine_missing",
                "message": f"렌더 엔진({engine_file})이 없습니다. start-render.sh sync 를 먼저 실행해 주세요.",
            })
        if self.store.q.qsize() >= MAX_QUEUE:
            return self.json(429, {"ok": False, "error": "queue_full", "message": "대기 작업이 너무 많습니다."})

        try:
            if kind == KIND_LONGFORM:
                job = build_longform_job(body)
            elif kind == KIND_DUO:
                job = build_duo_job(body)
            else:
                job = build_job(body)
        except ValueError as e:
            return self.json(400, {"ok": False, "error": "bad_job", "message": str(e)})

        meta = self.store.create(job, origin=str(body.get("origin") or "app")[:40], kind=kind)
        print(f"[render] new {kind} job {meta['job_id']}"
              + (f" scenes={len(job.get('scenes') or [])}" if kind in (KIND_LONGFORM, KIND_DUO)
                 else f" channel={job.get('channel')} script={len(job.get('script') or '')}자"), flush=True)
        return self.json(200, {
            "ok": True,
            "service": SERVICE,
            "version": VERSION,
            "job_id": meta["job_id"],
            "key": meta["key"],
            "kind": kind,
            "status": meta["status"],
            "queue": self.store.q.qsize(),
            "output_url": f"/output/{meta['job_id']}.mp4?k={meta['key']}",
            "thumb_url": f"/thumb/{meta['job_id']}.png?k={meta['key']}",
            "status_url": f"/status/{meta['job_id']}",
        })

    def _handle_report(self, body: dict) -> None:
        url = str(body.get("tunnel_url") or "").strip().rstrip("/")
        if not url:
            return self.json(400, {"ok": False, "error": "tunnel_url_required"})
        base = (os.environ.get("TABLET_BRIDGE_URL") or "").strip().rstrip("/")
        if not base:
            return self.json(409, {"ok": False, "error": "bridge_not_configured",
                                   "message": "env.sh 의 TABLET_BRIDGE_URL 을 채워 주세요."})
        try:
            payload = json.dumps({"service": "render", "tunnel_url": url, "token": self.token},
                                 ensure_ascii=False).encode()
            req = urllib.request.Request(base, data=payload, method="POST",
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode("utf-8", "replace") or "{}")
            return self.json(200, {"ok": bool(d.get("ok")), "bridge": d, "reported": url})
        except Exception as e:  # noqa: BLE001
            return self.json(502, {"ok": False, "error": "report_failed",
                                   "detail": f"{type(e).__name__}: {e}"[:300]})


def build_duo_job(body: dict) -> dict:
    """2인 리미티드 애니 전용 job(render_duo_anime.py) — 페이로드를 그대로 넘기되 최소 검증만 한다."""
    if not isinstance(body, dict):
        raise ValueError("payload 가 객체가 아닙니다")
    job = dict(body)
    job["kind"] = KIND_DUO
    scenes = job.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("scenes 배열이 필요합니다")
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            raise ValueError(f"scenes[{i}] 가 객체가 아닙니다")
        if sc.get("sub_cues"):
            raise ValueError(f"scenes[{i}] 'sub_cues' 병합 금지 — 대사별 1:1 자막만 허용합니다")
    job.setdefault("char", "none")
    job.setdefault("fps", DEFAULT_LONGFORM_FPS)
    job.setdefault("width", 1280)
    job.setdefault("height", 720)
    return job


# ─────────────────────────── job 빌드 ───────────────────────────
ALLOWED_CHANNELS = {"kr", "jp", "sk", "shortkkatte", "rescenews"}


def _num_or(v, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def _cap(v, n: int) -> str:
    return str(v if v is not None else "").strip()[:n]


def _decode_edit_fragment(src: str) -> tuple[str, dict]:
    """화면이 source_url 끝(#edit=base64)에 실어 보낸 편집값을 푼다(워크플로와 같은 규칙)."""
    if "#edit=" not in src:
        return src, {}
    base, frag = src.split("#edit=", 1)
    try:
        pad = "=" * (-len(frag) % 4)
        packed = json.loads(base64.urlsafe_b64decode(frag + pad).decode("utf-8"))
        if isinstance(packed, dict):
            return base, {
                "cuts": packed.get("c"),
                "crop": packed.get("k"),
                "zoom": packed.get("z"),
                "orig": packed.get("o"),
                "theme": packed.get("t"),
                # 🧩 부위별 조합 — tt(제목) · st(배지) · ct(자막)
                "title_theme": packed.get("tt"),
                "stat_theme": packed.get("st"),
                "caption_theme": packed.get("ct"),
            }
    except Exception:
        pass
    return base, {}


def _clean_sfx(v) -> dict:
    """장면 현장 효과음 설정 정리 — 문자열은 이름만, dict 는 이름·볼륨·시작·길이만 남긴다."""
    if isinstance(v, str):
        n = re.sub(r"[^A-Za-z0-9_-]", "", v).strip()[:24]
        return {"name": n} if n else {}
    if isinstance(v, dict):
        n = re.sub(r"[^A-Za-z0-9_-]", "", str(v.get("name") or v.get("sfx") or "")).strip()[:24]
        if not n:
            return {}
        out = {"name": n}
        for k in ("volume", "start", "duration"):
            if v.get(k) not in (None, ""):
                try:
                    out[k] = float(v[k])
                except (TypeError, ValueError):
                    pass
        if v.get("loop") is False:
            out["loop"] = False
        return out
    return {}


def _truthy(v) -> bool:
    """'1','true','yes','on' 만 참 — 페이로드가 문자열로 와도 받는다."""
    return str(v if v is not None else "").strip().lower() in ("1", "true", "yes", "on")


def _encode_speed_of(*vals) -> str:
    """롱폼 인코딩 프리셋 — encode_speed 를 먼저 보고, 없으면 encode. (speed 는 TTS 라 쓰지 않는다)"""
    raw = ""
    for v in vals:
        if isinstance(v, str) and v.strip():
            raw = v.strip().lower()
            break
    raw = _LF_SPEED_ALIAS.get(raw, raw)
    return raw if raw in ("normal", "hw", "fast", "qc") else "normal"


# ── 공용 캐릭터 프리셋 (2026-12-07 v1.6.0) ─────────────────────────
#   ~/tablet-render/presets/characters/<name>/preset.json + PNG들
#   preset.json: {"label":"남편 · 정장","scale":0.6,"side":"right",
#                 "frames":{"base":"base.png","rage":"rage.png",...}}
PRESET_MANIFEST = "preset.json"
_IMG_EXT = (".png", ".webp", ".jpg", ".jpeg")
_RIG = ("mouth_open", "mouth_half", "eyes_closed")


def preset_root() -> Path:
    here = Path(__file__).resolve().parent
    return here / "presets" / "characters"


def _preset_dir(name: str) -> Path | None:
    n = str(name or "").strip()
    if not n or "/" in n or "\\" in n or n.startswith(".") or len(n) > 64:
        return None
    d = preset_root() / n
    return d if d.is_dir() else None


def _preset_frames(name: str, folder: Path) -> tuple[dict, dict]:
    data: dict = {}
    man = folder / PRESET_MANIFEST
    if man.exists():
        try:
            data = json.loads(man.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    frames = data.get("frames") if isinstance(data.get("frames"), dict) else None
    if not frames:
        frames = {}
        for p in sorted(folder.iterdir()):
            if not p.is_file() or p.suffix.lower() not in _IMG_EXT:
                continue
            low = p.stem.lower()
            key = ""
            for rig in _RIG:
                if low == rig or low.endswith("_" + rig):
                    key = rig
                    break
            if not key:
                if low.endswith("_base_smile") or low.endswith("_base_neutral") or low in ("base", "neutral"):
                    key = "base"
                elif low in ("smile", "sad", "surprise"):
                    key = low
                else:
                    parts = low.split("_")
                    key = parts[-1] if parts[-1] not in ("v4", "v3", "transparent") else parts[-2]
            if key and key not in frames:
                frames[key] = p.name
    return data, {str(k): str(v) for k, v in frames.items() if str(v or "").strip()}


def list_presets() -> list:
    root = preset_root()
    out: list = []
    try:
        if not root.is_dir():
            return out
        for d in sorted(root.iterdir()):
            if not d.is_dir() or d.name.startswith("."):
                continue
            data, frames = _preset_frames(d.name, d)
            if not frames:
                continue
            exprs = sorted(k for k in frames if k not in ("base",) + _RIG)
            thumb = None
            base = frames.get("base") or next(iter(frames.values()), None)   # v1.10.0 — base 누락 폴백
            if base:
                p = Path(base)
                if not p.is_absolute():
                    p = d / p
                if p.exists():
                    thumb = f"/preset-thumb/{d.name}.png"
            out.append({
                "name": d.name,
                "label": str(data.get("label") or data.get("name") or d.name),
                "scale": data.get("scale"), "side": data.get("side"),
                "bottom_ratio": data.get("bottom_ratio"),
                "frames": len(frames),
                "expressions": exprs,
                "thumb": thumb,
                "dir": str(d),
            })
    except Exception:
        pass
    return out


def save_preset(body: dict) -> dict:
    """프리셋 저장 — frames 값은 data:image/... base64 또는 태블릿에 이미 있는 경로."""
    name = str(body.get("name") or "").strip()
    if not re.match(r"^[A-Za-z0-9가-힣][A-Za-z0-9_.가-힣-]{0,40}$", name):
        raise ValueError("프리셋 이름은 영문·숫자·한글·_·- 40자까지입니다.")
    frames_in = body.get("frames")
    if not isinstance(frames_in, dict) or not frames_in:
        raise ValueError("frames 가 비었습니다 ({\"base\": \"data:image/png;base64,...\"}).")
    root = preset_root()
    d = root / name
    (d / "parts").mkdir(parents=True, exist_ok=True)
    saved: dict = {}
    total = 0
    for key, val in frames_in.items():
        k = str(key or "").strip()
        if not k or not re.match(r"^[A-Za-z0-9_-]{1,32}$", k):
            continue
        s = str(val or "").strip()
        if not s:
            continue
        if s.startswith("data:image/"):
            try:
                head, b64 = s.split(",", 1)
                raw = base64.b64decode(b64)
            except Exception as e:
                raise ValueError(f"{k} 이미지 디코드 실패: {e}")
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError(f"{k} 이미지가 8MB 를 넘습니다.")
            ext = ".png" if "png" in head else (".webp" if "webp" in head else ".jpg")
            safe = re.sub(r"[^A-Za-z0-9_-]", "_", k)
            fn = safe + ext
            (d / "parts" / fn).write_bytes(raw)
            saved[k] = f"parts/{fn}"
            total += len(raw)
        elif s.startswith(("http://", "https://")):
            saved[k] = s
        else:
            p = Path(s).expanduser()
            if not p.is_absolute():
                p = d / p
            if not p.exists():
                raise ValueError(f"{k} 파일이 없습니다: {s[:80]}")
            saved[k] = str(p)
    if "base" not in saved:
        raise ValueError("base 프레임은 꼭 필요합니다.")
    man = {
        "name": name,
        "label": str(body.get("label") or name)[:60],
        "scale": body.get("scale"), "side": body.get("side"),
        "bottom_ratio": body.get("bottom_ratio"), "x_ratio": body.get("x_ratio"),
        "frames": saved,
        "updated_at": now_iso(),
    }
    (d / PRESET_MANIFEST).write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"name": name, "frames": len(saved), "expressions": sorted(k for k in saved if k not in ("base",) + _RIG),
            "bytes": total, "dir": str(d)}


def preset_trash_root() -> Path:
    here = Path(__file__).resolve().parent
    return here / "presets" / ".trash" / "characters"


def _preset_safe_name(name: str) -> str | None:
    """삭제 대상 이름 검증 — 경로 탈출(/, \\, 선행 점, ..)을 막는다."""
    n = str(name or "").strip()
    if not n or n in (".", "..") or len(n) > 64:
        return None
    if not re.match(r"^[A-Za-z0-9가-힣][A-Za-z0-9_.가-힣-]{0,63}$", n):
        return None
    return n


def delete_preset(name: str) -> dict:
    """캐릭터 프리셋 삭제 — 되돌릴 수 있게 presets/.trash/characters/<name>__<시각> 로 옮긴다."""
    n = _preset_safe_name(name)
    if not n:
        raise ValueError("프리셋 이름이 잘못되었습니다.")
    root = preset_root().resolve()
    d = _preset_dir(n)
    if not d:
        return {"name": n, "deleted": False, "not_found": True}
    d = d.resolve()
    if d == root or d.parent != root:
        return {"name": n, "deleted": False, "not_found": True}
    trash = preset_trash_root()
    trash.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = trash / f"{n}__{stamp}"
    i = 2
    while dest.exists():
        dest = trash / f"{n}__{stamp}-{i}"
        i += 1
    shutil.move(str(d), str(dest))
    return {"name": n, "deleted": True, "trash": str(dest)}


def delete_presets(names) -> dict:
    """여러 캐릭터 프리셋 일괄 삭제 — 없는 이름은 not_found, 잘못된 이름은 failed 로 돌려준다."""
    deleted: list = []
    not_found: list = []
    failed: list = []
    seen = set()
    todo: list = []
    if isinstance(names, list):
        for raw in names[:200]:
            nm = str(raw or "").strip()
            if not nm or nm in seen:
                continue
            seen.add(nm)
            todo.append(nm)
    for nm in todo:
        try:
            r = delete_preset(nm)
        except ValueError as e:
            failed.append({"name": nm, "error": str(e)})
            continue
        except Exception as e:  # noqa: BLE001
            failed.append({"name": nm, "error": f"{type(e).__name__}: {e}"[:120]})
            continue
        if r.get("deleted"):
            deleted.append(nm)
        else:
            not_found.append(nm)
    return {"deleted": deleted, "not_found": not_found, "failed": failed, "count": len(deleted)}


def _clean_scene_characters(raw) -> list:
    """장면 투샷 목록 — 문자열/객체 모두 받아 필요한 필드만 남긴다."""
    if not isinstance(raw, list):
        return []
    out: list = []
    for it in raw[:6]:
        if isinstance(it, str):
            out.append({"id": _cap(it, 64)})
            continue
        if not isinstance(it, dict):
            continue
        o = {
            "id": _cap(it.get("id") or it.get("char") or "", 64),
            "preset": _cap(it.get("preset") or "", 64),
            "side": _cap(it.get("side") or "", 8),
            "expression": _cap(it.get("expression") or "", 64),
            "x_ratio": _num_or(it.get("x_ratio"), 0.0, 0.0, 1.0) or None,
            "bottom_ratio": _num_or(it.get("bottom_ratio"), 0.0, 0.0, 1.6) or None,
            "scale": _num_or(it.get("scale"), 0.0, 0.2, 2.5) or None,
        }
        if not o["id"] and o["preset"]:
            o["id"] = o["preset"]
        if o["id"] or o["preset"]:
            out.append(o)
    return out


def _clean_overlay(raw):
    """장면 오버레이 한 개 — 위치·크기·장식·시간 설정만 남긴다."""
    if not isinstance(raw, dict):
        return None
    src = str(raw.get("src") or raw.get("image") or raw.get("video") or raw.get("path") or "").strip()
    if not src or len(src) > 6_000_000:
        return None
    end = raw.get("end")
    return {
        "src": src,
        "pos": _cap(raw.get("pos") or raw.get("position") or "top_right", 20),
        "x_ratio": _num_or(raw.get("x_ratio"), None, 0.0, 1.0),
        "y_ratio": _num_or(raw.get("y_ratio"), None, 0.0, 1.0),
        "w_ratio": _num_or(raw.get("w_ratio"), 0.32, 0.02, 1.0),
        "h_ratio": _num_or(raw.get("h_ratio"), None, 0.02, 1.0),
        "margin": _num_or(raw.get("margin"), 0.03, 0.0, 0.25),
        "fit": _cap(raw.get("fit") or "contain", 10),
        "radius": int(_num_or(raw.get("radius"), 14, 0, 80)),
        "border": int(_num_or(raw.get("border"), 2, 0, 20)),
        "border_color": _cap(raw.get("border_color") or "#ffffff", 10),
        "shadow": raw.get("shadow", True) is not False,
        "start": _num_or(raw.get("start"), 0.0, 0.0, 60.0),
        "end": _num_or(end, None, 0.0, 60.0) if end not in (None, "") else None,
        "fade": _num_or(raw.get("fade"), 0.0, 0.0, 5.0),
        "opacity": _num_or(raw.get("opacity"), 1.0, 0.0, 1.0),
        "muted": raw.get("muted", True) is not False,
    }


def _json_small(v, limit: int = 20000) -> bool:
    """넘어온 dict/list 가 너무 크지 않은지 — job 이 터무니없이 커지는 것만 막는다."""
    try:
        return len(json.dumps(v, ensure_ascii=False)) <= limit
    except (TypeError, ValueError):
        return False


def _clean_wfx_scene(sc: dict) -> dict:
    """장면의 와따씨 확장·카메라 워킹 필드 통과 (v1.8.0 stamps/parts/ui_mocks/sub_role,
    v1.9.0 camera 워킹·split). 모르는 필드는 여전히 버리고, 크기만 제한한다."""
    out: dict = {}
    cam = sc.get("camera")
    if isinstance(cam, dict) and cam and _json_small(cam, 4000):
        out["camera"] = cam
    elif isinstance(cam, str) and cam.strip():
        out["camera"] = _cap(cam, 20)
    role = sc.get("sub_role") or sc.get("caption_role") or sc.get("role")
    if role not in (None, ""):
        out["sub_role"] = _cap(role, 20)
    # v1.10.2 — 장면 role 도 원형 보존(자막 역할 sub_role 과 별개로 배역 메타에서 쓰일 수 있게)
    if str(sc.get("role") or "").strip():
        out["role"] = _cap(sc.get("role"), 30)
    for key, cap_n, limit in (("stamps", 6, 8000), ("parts", 8, 12000), ("ui_mocks", 6, 16000)):
        v = sc.get(key)
        if isinstance(v, dict):
            v = [v]
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v) and _json_small(v, limit):
            out[key] = v[:cap_n]
    sp = sc.get("split")
    if isinstance(sp, dict) and sp and _json_small(sp, 8000):
        out["split"] = sp
    elif isinstance(sp, list) and len(sp) == 2 and _json_small(sp, 8000):
        out["split"] = sp
    if sc.get("parts_follow_camera") is True:
        out["parts_follow_camera"] = True
    # v1.11.0 (2026-12-26) — 코드 입 3단(wail·half_scale) · 코드 눈 깜빡임 상자 · 개월 예외 통과
    for _ck in ("wail", "mouth_wail", "mouth_half"):
        if isinstance(sc.get(_ck), bool):
            out[_ck] = sc.get(_ck)
    for _ck in ("mouth_mode",):
        if str(sc.get(_ck) or "").strip():
            out[_ck] = _cap(sc.get(_ck), 20)
    if sc.get("half_scale") not in (None, ""):
        _hs = _num_or(sc.get("half_scale"), None, 0.3, 0.9)
        if _hs is not None:
            out["half_scale"] = _hs
    for _bk in ("blink", "blink_box"):
        _bv = sc.get(_bk)
        if isinstance(_bv, dict) and _bv and _json_small(_bv, 2000):
            out[_bk] = _bv
        elif isinstance(_bv, list) and len(_bv) == 4 and _json_small(_bv, 200):
            out[_bk] = _bv
    if sc.get("allow_dal") is True:
        out["allow_dal"] = True
    # 2026-12-23 v1.10.0 — 장면 id · 순차 1줄 자막 큐 sub_cues 통과(예전엔 웹 경로에서 소실)
    if str(sc.get("id") or "").strip():
        out["id"] = _cap(sc.get("id"), 40)
    # 2026-12-23 v1.10.1 — 같은 장소 배경 재사용 검사(check_background_reuse)용 라벨 통과
    for _lk in ("location", "location_id", "bg_group", "place", "location_label"):
        if str(sc.get(_lk) or "").strip():
            out[_lk] = _cap(sc.get(_lk), 60)
    for _bk in ("bg_original", "bg_source", "bg_original_file", "source_image"):
        if str(sc.get(_bk) or "").strip():
            out[_bk] = _cap(sc.get(_bk), 200)
    # 2026-12-23 v1.10.1 — 장면/배역 나이·성별·역할 메타(check_voice_age_match) 통과
    for _mk in ("age", "gender", "sex", "tts_preset"):
        if sc.get(_mk) not in (None, "") and _json_small(sc.get(_mk), 200):
            out[_mk] = _cap(sc.get(_mk), 30) if isinstance(sc.get(_mk), str) else sc.get(_mk)
    sc_cues = sc.get("sub_cues")
    if isinstance(sc_cues, str):
        sc_cues = [c for c in sc_cues.splitlines() if c.strip()]
    if isinstance(sc_cues, list):
        _cues = [_cap(c, 300) for c in sc_cues if str(c or "").strip()][:12]
        if _cues:
            out["sub_cues"] = _cues
    return out


def build_longform_job(body: dict) -> dict:
    """롱폼 job 정리 — 직접(/render-longform)과 브리지 경유(mode=longform) 둘 다 받는다.

    브리지는 `timeline` 배열과 `script` 문자열을 그대로 넘길 수 있어서,
    설정 JSON 을 script 에, 장면 배열을 timeline 에 실어 보낸다.
    """
    merged = dict(body)
    raw = body.get("job")
    if isinstance(raw, dict):
        merged = {**raw, **{k: v for k, v in body.items() if k != "job"}}

    cfg: dict = {}
    script = merged.get("script")
    if isinstance(script, str) and script.strip().startswith("{"):
        try:
            cfg = json.loads(script)
        except Exception:
            cfg = {}
    elif isinstance(merged.get("config"), dict):
        cfg = dict(merged["config"])
    for k in ("resolution", "character", "characters", "voice", "channel", "bgm", "subtitle",
              "font", "title", "speed", "tts_style", "fps", "tts", "speaker_color", "sub_scale",
              "highlight_numbers", "auto_tts_numbers", "retry_missing_images", "end_tail_s",
              "sub_style", "subtitle_style", "tts_preset", "tts_engine", "tts_batch",
              # 2026-12-28 v1.13.4 — 3.8 전용 연기 전달 모드(prompt_inline | speech_metadata) 통과
              "tts_style_mode",
              # v1.8.0~v1.9.0 와따씨 확장·카메라 워킹 (2026-12-17) — 설정 JSON 그대로 통과
              "preset", "sub_theme", "speaker_colors", "caption_roles", "min_scene_s",
              # 2026-12-23 v1.10.0 — QC 2단 게이트·아웃트로·트림·예외 옵션 통과
              "qc", "auto_trim", "outro", "ending_outro", "skip_qc", "allow_hangul_numbers",
              "preview540", "normalize", "scene_gap",
              # 2026-12-23 v1.10.1 — 주인공 자동 생성·화풍 게이트 · 배경/나이/시각 QA 옵션 통과
              "hero_gen", "hero_profile", "hero_meta", "hero_image", "hero_candidate", "hero",
              "strict_bg_reuse", "strict_visual_qa", "visual_qa", "allow_voice_age_mismatch",
              # 2026-12-23 v1.10.2 — 배역 메타(age·gender·role·voice·tts_preset) 자동 파이프 경로 보완
              "cast", "speakers", "speaker_meta", "voice_cast", "roles", "characters_meta",
              # 2026-12-24 v1.10.3 — 컷별 오디오 파일 배열(top-level audio) 통과 — 이 키가 빠져 무음 렌더가 났다
              "audio",
              # 2026-12-26 v1.11.0 — 코드 입 3단·코드 눈 깜빡임·눈검수 시트·정책 게이트 옵션 통과
              "mouth_code", "mouth_half_scale", "mouth_half_auto_wail", "mouth_wail", "mouth_mode",
              "blink_mode", "frame_qc", "allow_tts_korean", "tts_korean_gate", "allow_dal",
              "bg_dup", "bg_dup_fail_ratio", "bg_dup_warn_ratio", "bg_dup_allow",
              "style_gate", "strict_style_gate", "strict_tail_cut", "only_scenes"):
        if k in merged and merged[k] not in (None, ""):
            cfg[k] = merged[k]

    scenes = merged.get("scenes") or merged.get("timeline") or cfg.get("scenes") or []
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("장면(scenes)이 비어 있습니다.")
    if len(scenes) > 120:
        raise ValueError("장면은 120개까지입니다.")

    clean = []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        image = str(sc.get("image") or "").strip()
        if len(image) > 6_000_000:
            raise ValueError(f"{i+1}번 장면 이미지가 너무 큽니다.")
        clean.append({
            "id": _cap(sc.get("id") or "", 40),
            "text": _cap(sc.get("text") or "", 900),
            # 나레이션 전용 문구(숫자 한글 수사 교정본 등) — 없으면 text 로 합성한다.
            "tts_text": _cap(sc.get("tts_text") or "", 900),
            "image": image,
            "seconds": max(1.0, min(60.0, float(sc.get("seconds") or 0) or 4.5)),
            "expression": _cap(sc.get("expression") or "base", 64) or "base",
            "kenburns": _cap(sc.get("kenburns") or "in", 8) or "in",
            "speaker": _cap(sc.get("speaker") or "", 16),
            # 장면별 캐릭터 · 정보카드 · 좌우반전 지정 (2026-12-04)
            "char": _cap(sc.get("char") or "", 64),
            # 투샷 — 두 번째 캐릭터와 그 배치(2026-12-07 v1.6.0)
            "char2": _cap(sc.get("char2") or sc.get("char_2") or "", 64),
            "side2": _cap(sc.get("side2") or "", 8),
            "characters": _clean_scene_characters(sc.get("characters")),
            "expressions": ({str(k)[:64]: _cap(v, 64)
                            for k, v in sc.get("expressions").items() if str(k).strip()}
                           if isinstance(sc.get("expressions"), dict) else {}),
            "overlay": _clean_overlay(sc.get("overlay")),
            "overlays": [x for x in (_clean_overlay(o) for o in sc.get("overlays") or [])
                         if x] if isinstance(sc.get("overlays"), list) else [],
            "sub_style": _cap(sc.get("sub_style") or "", 20),
            "card": sc.get("card") if isinstance(sc.get("card"), dict) else {},
            # 장면별 목소리 분리 — 빌런(본사 담당자) 대사는 장면마다 다른 음성·속도·지시문을 쓴다
            # (2026-12-04 v3: v2 는 13장면 전부 기본 음성이라 빌런이 주인공 목소리였음)
            "voice": _cap(sc.get("voice") or "", 60),
            "tts_style": _cap(sc.get("tts_style") or "", 600),
            "speed": (_num_or(sc.get("speed"), 0.0, 0.75, 1.6) or None) if sc.get("speed") not in (None, "") else None,
            "flip": sc.get("flip") if isinstance(sc.get("flip"), bool) else None,
            # 장면 현장 효과음 — "crowd" 또는 {name, volume, start, duration}
            "sfx": _clean_sfx(sc.get("sfx")),
            # ── 와따씨 확장 · 카메라 워킹 통과 (2026-12-17 v1.9.0) — 이 화이트리스트에 없으면
            #    엔진이 옵션을 못 받아 효과가 통째로 사라진다.
            **_clean_wfx_scene(sc),
        })
    if not clean:
        raise ValueError("장면(scenes)이 비어 있습니다.")

    res = str(cfg.get("resolution") or "720p").lower()
    # 2026-12-23 v1.10.0 — 기본 tts_preset 은 『엑스의 고백』(channel jp/xgoback · preset xgoback*)일 때만.
    #   kr/rescenews 등 다른 롱폼에 xgoback_main 이 기본으로 박혀 엔딩 아웃트로가 오발동하던 문제 수정.
    _ch0 = str(cfg.get("channel") or "rescenews").strip().lower()
    _pre0 = str(cfg.get("preset") or "").strip().lower()
    _tp0 = str(cfg.get("tts_preset") or "").strip()
    if _tp0:
        _tts_preset = _cap(_tp0, 40)
    elif _ch0 in ("jp", "xgoback") or _pre0 in ("xgoback", "xgoback_wattasi"):
        _tts_preset = DEFAULT_LONGFORM_TTS_PRESET
    else:
        _tts_preset = ""
    try:
        fps = int(cfg.get("fps") or DEFAULT_LONGFORM_FPS)
    except (TypeError, ValueError):
        fps = DEFAULT_LONGFORM_FPS
    if fps not in (15, 20, 24, 25, 30):
        fps = DEFAULT_LONGFORM_FPS
    job = {
        "kind": KIND_LONGFORM,
        "mode": "longform",
        "title": _cap(cfg.get("title") or merged.get("top_line1") or "롱폼", 120),
        "resolution": "1080p" if res.startswith("1080") else "720p",
        "fps": fps,
        "channel": _cap(cfg.get("channel") or "rescenews", 20),
        "voice": _cap(cfg.get("voice") or "ko-KR-Chirp3-HD-Algenib", 60),
        "speed": max(0.75, min(1.6, float(cfg.get("speed") or 1.10))),
        "tts_style": _cap(cfg.get("tts_style") or "", 600),
        "scenes": clean,
        "character": cfg.get("character") if isinstance(cfg.get("character"), dict) else {},
        "characters": cfg.get("characters") if isinstance(cfg.get("characters"), dict) else {},
        "bgm": cfg.get("bgm") if isinstance(cfg.get("bgm"), dict) else {"track": "ai_music_xgb_02_decline_fade"},
        "subtitle": cfg.get("subtitle", True) is not False,
        "tts": cfg.get("tts"),
        "font": _cap(cfg.get("font") or "Pretendard-Bold.otf", 60),
        "speaker_color": _cap(cfg.get("speaker_color") or "", 10),
        "sub_scale": _num_or(cfg.get("sub_scale"), 1.0, 0.6, 2.0),
        # 자막 숫자 노란 강조 · 숫자 한글 발음 자동 변환 — 둘 다 기본 켜짐(2026-12-05)
        "highlight_numbers": cfg.get("highlight_numbers", True) is not False,
        "auto_tts_numbers": cfg.get("auto_tts_numbers", True) is not False,
        "end_tail_s": _num_or(cfg.get("end_tail_s"), 2.0, 0.0, 8.0),
        "sub_style": _cap(cfg.get("sub_style") or cfg.get("subtitle_style") or "", 20),
        # ── 와따씨 확장·카메라 워킹 (v1.8.0~v1.9.0, 2026-12-17) ──
        "preset": _cap(cfg.get("preset") or "", 24),
        "sub_theme": _cap(cfg.get("sub_theme") or "", 24),
        "tts_preset": _tts_preset,
        "tts_engine": _cap(str(cfg.get("tts_engine") or ""), 20),
        "origin": _cap(merged.get("origin") or "app", 40),
    }
    # 2026-12-28 v1.13.4 — 3.8 전용 연기 전달 모드(prompt_inline | speech_metadata). 빈 값은 뺀다(엔진 기본 prompt_inline).
    _tsm = _cap(str(cfg.get("tts_style_mode") or "").strip().lower(), 24)
    if _tsm:
        job["tts_style_mode"] = _tsm
    # ── 2026-12-24 v1.10.3 — 컷별 오디오 파일 배열(top-level audio) 통과 ──
    #    render_longform.py 는 job["audio"][i] 가 있으면 i번 장면의 TTS 대신 그 wav 를 쓴다.
    #    화이트리스트에 "audio" 가 없어 웹/브리지가 보낸 배열이 통째로 빠지고 무음 렌더가 났다.
    #    (scenes 와 같은 순서의 경로·URL·data URI 문자열 배열. 빈칸("")은 그 장면만 기본 TTS 동작)
    _audio_in = cfg.get("audio")
    if isinstance(_audio_in, list) and _audio_in:
        _audio_out: list[str] = []
        for _a in _audio_in[:120]:
            if isinstance(_a, str) and _a.strip():
                _s = _a.strip()
                _audio_out.append(_s if _s.startswith("data:") else _cap(_s, 2000))
            else:
                _audio_out.append("")
        if any(_audio_out):
            job["audio"] = _audio_out
    # ── 2026-12-23 v1.10.0 — 2단 QC 강제 게이트 (『엑스의 고백』은 qc 미지정이어도 켠다) ──
    _ch_l = str(job.get("channel") or "").strip().lower()
    _pre_l = str(job.get("preset") or "").strip().lower()
    _tp_l = str(job.get("tts_preset") or "").strip().lower()
    _is_xgb = (_ch_l in ("jp", "xgoback") or _pre_l in ("xgoback", "xgoback_wattasi")
               or _tp_l in ("xgoback_main", "xgoback_save", "blend_baeksutal"))
    if cfg.get("qc") is not None:
        job["qc"] = _truthy(cfg.get("qc"))
    elif _is_xgb:
        job["qc"] = True
    if cfg.get("auto_trim") is not None:
        job["auto_trim"] = _truthy(cfg.get("auto_trim"))
    elif _is_xgb:
        job["auto_trim"] = True
    if cfg.get("skip_qc") is not None:
        job["skip_qc"] = _truthy(cfg.get("skip_qc"))
    if cfg.get("allow_hangul_numbers") is not None:
        job["allow_hangul_numbers"] = _truthy(cfg.get("allow_hangul_numbers"))
    if cfg.get("preview540") is not None:
        job["preview540"] = _truthy(cfg.get("preview540"))
    if cfg.get("normalize") is not None:
        job["normalize"] = _truthy(cfg.get("normalize"))
    if cfg.get("scene_gap") not in (None, ""):
        job["scene_gap"] = _num_or(cfg.get("scene_gap"), 0.45, 0.0, 1.5)
    # ── 2026-12-23 v1.10.1 — 주인공 자동 생성·화풍 게이트 · 배경/나이/시각 QA 옵션 ──
    for _hk in ("hero_gen", "hero_profile", "hero_meta", "hero", "hero_image", "hero_candidate"):
        if cfg.get(_hk) not in (None, "", {}):
            job[_hk] = cfg[_hk]
    for _bk in ("strict_bg_reuse", "strict_visual_qa", "visual_qa", "allow_voice_age_mismatch"):
        if cfg.get(_bk) is not None:
            job[_bk] = _truthy(cfg.get(_bk))
    # v1.11.0 (2026-12-26) — 코드 입 3단·코드 눈 깜빡임·눈검수 시트·정책 게이트 옵션 보존
    for _fk in ("mouth_code", "mouth_half_auto_wail", "mouth_wail", "frame_qc", "allow_tts_korean",
                "tts_korean_gate", "bg_dup", "style_gate", "strict_style_gate", "strict_tail_cut"):
        if cfg.get(_fk) is not None:
            job[_fk] = _truthy(cfg.get(_fk)) if not isinstance(cfg.get(_fk), bool) else cfg.get(_fk)
    for _nk in ("mouth_half_scale", "bg_dup_fail_ratio", "bg_dup_warn_ratio"):
        if cfg.get(_nk) not in (None, ""):
            _nv = _num_or(cfg.get(_nk), None, 0.0, 2.0)
            if _nv is not None:
                job[_nk] = _nv
    if cfg.get("bg_dup_allow") not in (None, ""):
        job["bg_dup_allow"] = int(_num_or(cfg.get("bg_dup_allow"), 4, 0, 120))
    for _sk in ("mouth_mode", "blink_mode"):
        if str(cfg.get(_sk) or "").strip():
            job[_sk] = _cap(cfg.get(_sk), 20)
    if isinstance(cfg.get("allow_dal"), list):
        job["allow_dal"] = [_cap(x, 40) for x in cfg["allow_dal"][:120]]
    if cfg.get("only_scenes") not in (None, "", []):
        job["only_scenes"] = cfg["only_scenes"] if isinstance(cfg["only_scenes"], list) \
            else _cap(cfg["only_scenes"], 400)
    # v1.10.2 — 배역 메타(나이·성별·역할·목소리) 딕셔너리/목록도 통째로 보존 (check_voice_age_match 입력)
    for _mk in ("cast", "speakers", "speaker_meta", "voice_cast", "roles", "characters_meta"):
        if cfg.get(_mk) not in (None, "", {}, []):
            job[_mk] = cfg[_mk]
    _outro = cfg.get("outro", cfg.get("ending_outro"))
    if _outro not in (None, ""):
        if isinstance(_outro, bool):
            job["outro"] = _outro
        else:
            _ol = str(_outro).strip().lower()
            if _ol in ("true", "1", "on", "yes", "auto"):
                job["outro"] = True
            elif _ol in ("false", "0", "off", "none", "no"):
                job["outro"] = False
            else:
                job["outro"] = _cap(_outro, 200)
    if not _is_xgb:
        # 『엑스의 고백』이 아니면 tts_preset 미지정 시 빈 값 — kr/rescenews 롱폼에 xgoback 아웃트로 오발동 방지
        pass
    # 자막 역할 색·인서트 규격 — 빈 값은 뺀다(엔진 기본값 유지)
    if not job["preset"] or job["preset"].lower() not in ("xgoback", "xgoback_wattasi"):
        job.pop("preset", None)
    if not job["sub_theme"]:
        job.pop("sub_theme", None)
    sc_map = cfg.get("speaker_colors")
    if isinstance(sc_map, dict) and sc_map and _json_small(sc_map, 4000):
        job["speaker_colors"] = {str(k)[:24]: _cap(v, 10) for k, v in list(sc_map.items())[:40]}
    cr = cfg.get("caption_roles")
    if isinstance(cr, dict) and cr and _json_small(cr, 6000):
        job["caption_roles"] = cr
    if cfg.get("min_scene_s") not in (None, ""):
        job["min_scene_s"] = _num_or(cfg.get("min_scene_s"), 2.0, 0.4, 10.0)
    # 확정 TTS 프리셋 — 빈 tts_engine/tts_preset 은 뺀다(엔진이 auto 로 판단).
    if not job["tts_engine"]:
        job.pop("tts_engine", None)
    if not job.get("tts_preset"):
        job.pop("tts_preset", None)
    if cfg.get("tts_batch") is not None:
        job["tts_batch"] = cfg.get("tts_batch") is not False and str(cfg.get("tts_batch")).lower() not in ("0", "false", "off", "no")
    # 샘플 4장면 프리뷰 — 본편 전에 20~30초로 결을 확인한다 (본문·설정 JSON 둘 다 인정)
    if merged.get("preview_sample") or merged.get("preview") or cfg.get("preview_sample") or cfg.get("preview"):
        job["preview_sample"] = True
    sel = merged.get("preview_scenes") or cfg.get("preview_scenes")
    if isinstance(sel, list) and sel:
        idxs = []
        for v in sel[:8]:
            try:
                i = int(v)
            except (TypeError, ValueError):
                continue
            if i >= 0:
                idxs.append(i)
        if idxs:
            job["preview_sample"] = True
            job["preview_scenes"] = idxs
    if merged.get("retry_missing_images") is True:
        job["retry_missing_images"] = True
    # ⚡ 인코딩 속도 프리셋 (2026-12-07) — 필드명 encode_speed (speed 는 TTS 말하기 속도)
    job["encode_speed"] = _encode_speed_of(merged.get("encode_speed"), cfg.get("encode_speed"),
                                           merged.get("encode"), cfg.get("encode"))
    # ⚡ 자막만 빠르게 교체 — base_cache=자막 뺀 장면 클립 저장 / reuse_base=재사용(자막만 재합성)
    #    mode=recut|subs|subonly 로 보내도 reuse_base 가 켜진다(쇼츠와 동일한 규칙).
    job["base_cache"] = _truthy(merged.get("base_cache")) or _truthy(cfg.get("base_cache"))
    job["reuse_base"] = (_truthy(merged.get("reuse_base")) or _truthy(cfg.get("reuse_base"))
                         or str(merged.get("mode") or "").strip().lower() in ("recut", "subs", "subonly"))
    job.pop("tts") if job["tts"] is None else None
    return job


def build_job(body: dict) -> dict:
    """웹앱(render_start) 페이로드 → render_shorts.py 가 읽는 job dict."""
    merged = dict(body)
    raw_job = body.get("job")
    if isinstance(raw_job, dict):
        merged = {**raw_job, **{k: v for k, v in body.items() if k != "job"}}
    # 2026-12-17 수정 — 아래 sub_style·media_fill 이 cfg 를 읽는데 정의가 없어
    # sub_style 을 안 보낸 쇼츠 요청이 NameError 로 죽었다(기본값 읽기용으로 둔다).
    cfg = merged.get("config") if isinstance(merged.get("config"), dict) else {}

    channel = _cap(merged.get("channel") or "kr", 20).lower() or "kr"
    if channel not in ALLOWED_CHANNELS:
        raise ValueError(f"지원하지 않는 채널입니다: {channel}")

    script = str(merged.get("script") or "")
    if not script.strip():
        raise ValueError("대본(script)이 비어 있습니다.")
    limit = 200_000 if script.lstrip().startswith("TLJOB:") else 4_000
    if len(script) > limit:
        raise ValueError(f"대본이 너무 깁니다({len(script)}자, 최대 {limit}자).")

    src = _cap(merged.get("source_url") or "", 2000)
    src, frag = _decode_edit_fragment(src)

    cuts = merged.get("cuts")
    if not cuts and frag.get("cuts"):
        cuts = frag["cuts"]
    crop = merged.get("crop")
    if not crop and frag.get("crop"):
        crop = frag["crop"]
    zoom = merged.get("zoom")
    if zoom in (None, "", 0) and frag.get("zoom"):
        zoom = frag["zoom"]
    orig = merged.get("orig_volume")
    if orig in (None, "") and frag.get("orig") is not None:
        orig = frag["orig"]

    def num(v, lo, hi, default=0.0):
        try:
            return max(lo, min(hi, float(v)))
        except (TypeError, ValueError):
            return default

    crop_obj = crop if isinstance(crop, dict) else {}
    job = {
        "channel": channel,
        "top_line1": _cap(merged.get("top_line1") or merged.get("title") or "", 80) or "쇼츠 자동 제작",
        "top_line2": _cap(merged.get("top_line2") or "", 80),
        "script": script,
        "subs": _cap(merged.get("subs") or "", 4000),
        "source_url": src,
        "bgm": _cap(merged.get("bgm") or "auto", 40) or "auto",
        "start_time": _cap(merged.get("start_time") or "", 12),
        "cuts": cuts if isinstance(cuts, list) else (cuts or {}),
        "crop": {
            "top": num(crop_obj.get("top"), 0, 40), "bottom": num(crop_obj.get("bottom"), 0, 40),
            "left": num(crop_obj.get("left"), 0, 40), "right": num(crop_obj.get("right"), 0, 40),
        },
        "zoom": num(zoom, 1.0, 1.6, 1.0),
        "orig_volume": num(orig, 0, 100, 0.0),
        "bottom_credit": _cap(merged.get("bottom_credit") or "", 100),
        "allow_placeholder": str(merged.get("allow_placeholder") or "false").lower() == "true",
        # 🅰️ render_shorts 최신 옵션 통과 (2026-12-13) — 박스 없는 글자 자막 · 중앙 밴드 꽉 채움
        "sub_style": _cap(merged.get("sub_style") or cfg.get("sub_style") or "", 20),
        "media_fill": str(merged.get("media_fill") if merged.get("media_fill") is not None
                          else cfg.get("media_fill") or "").strip().lower() in ("1", "true", "yes", "on", "fill", "cover"),
        "fx": "fancy" if str(merged.get("fx") or "fancy").lower() != "normal" else "normal",
        # ⚡ 인코딩 속도 프리셋 (2026-12-07) — normal | hw | fast | qc
        "speed": _cap(merged.get("speed") or merged.get("preset_mode")
                      or merged.get("encode") or "", 20).strip().lower(),
        # ⚡ 자막만 빠르게 교체 (2026-12-07) — base_cache=저장 / reuse_base=재사용
        #    mode=recut|subs|subonly 로 보내면 자동으로 reuse_base 가 켜진다
        "base_cache": str(merged.get("base_cache") or "").strip().lower() in ("1", "true", "yes", "on"),
        "reuse_base": (str(merged.get("reuse_base") or "").strip().lower() in ("1", "true", "yes", "on")
                       or str(merged.get("mode") or "").strip().lower() in ("recut", "subs", "subonly")),
        # 🎬 컷 전환·모션은 2026-12-04 폐기 — 받지도 넘기지도 않는다
        "mode": _cap(merged.get("mode") or "", 30),
        "topic": _cap(merged.get("topic") or "", 200),
        "voice": _cap(merged.get("voice") or "", 40),
        # 🎨 디자인 테마 — auto | auto3tier | idol_3tier | gauge_3tier | hook_3tier | cine_3tier | mix | mint | coral | glass | news | classic
        "theme": _cap(merged.get("theme") or (frag.get("theme") or ""), 20),
        # 🖼️ 풀화면 썸네일/커버 — auto | off | hook_full | news_full | cine_full (+ 앞 0.18초 붙이기)
        "cover": _cap(merged.get("cover") or "auto", 16),
        "cover_prepend": _cap(merged.get("cover_prepend") or "no", 8),
        # 🎞️ 3단 프리셋 추가 정보 (없으면 프리셋 기본값)
        "speaker": _cap(merged.get("speaker") or "", 20),
        "point_title": _cap(merged.get("point_title") or "", 40),
        "point_sub": _cap(merged.get("point_sub") or "", 60),
        "gauge_label": _cap(merged.get("gauge_label") or "", 20),
        "progress": _cap(merged.get("progress") or "", 8),
        "year": _cap(merged.get("year") or "", 24),
        "episode": _cap(merged.get("episode") or "", 16),
        # 🧩 부위별 자유 조합 — 지정 안 한 부위는 theme 을 따른다
        "title_theme": _cap(merged.get("title_theme") or (frag.get("title_theme") or ""), 20),
        "stat_theme": _cap(merged.get("stat_theme") or (frag.get("stat_theme") or ""), 20),
        "caption_theme": _cap(merged.get("caption_theme") or (frag.get("caption_theme") or ""), 20),
        "stat": _cap(merged.get("stat") or "", 24),
        "stat_label": _cap(merged.get("stat_label") or "", 24),
        "tag": _cap(merged.get("tag") or "", 12),
        "hl": _cap(merged.get("hl") or "", 24),
        "engine": "tablet",
    }
    if isinstance(merged.get("timeline"), list):
        job["timeline"] = merged["timeline"]
    # 타임라인 job 은 script 칸에 TLJOB:... 로 오므로 그대로 둔다(render_shorts 가 풀어 쓴다).
    return {k: v for k, v in job.items() if v not in ("", None) or k in ("top_line2", "subs")}


# ─────────────────────────── 서버 기동 ───────────────────────────
class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler, store: Store, token: str):
        super().__init__(addr, handler)
        self.store = store
        self.token = token


def report_once(bridge: str, public_url: str, token: str) -> None:
    try:
        payload = json.dumps({"service": "render", "tunnel_url": public_url, "token": token}).encode()
        req = urllib.request.Request(bridge, data=payload, method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            print(f"[report] {r.status} {r.read()[:160].decode('utf-8', 'replace')}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[report] 실패(무시): {type(e).__name__}: {e}", flush=True)


def reporter_loop(bridge: str, public_url: str, token: str) -> None:
    time.sleep(5)
    report_once(bridge, public_url, token)
    while True:
        time.sleep(900)   # 15분마다 한 번 더(터널 주소가 바뀌었을 때 대비)
        if public_url:
            report_once(bridge, public_url, token)


def main() -> None:
    ap = argparse.ArgumentParser(description="태블릿 쇼츠 렌더 워커 서버")
    ap.add_argument("--port", type=int, default=int(os.environ.get("TABLET_RENDER_PORT") or 8788))
    ap.add_argument("--host", default=os.environ.get("TABLET_RENDER_HOST") or "0.0.0.0")
    ap.add_argument("--engine", default=os.environ.get("TABLET_ENGINE_DIR") or str(DEFAULT_ENGINE))
    ap.add_argument("--jobs", default=os.environ.get("TABLET_JOBS_DIR") or str(DEFAULT_JOBS))
    ap.add_argument("--token", default=os.environ.get("TABLET_DL_TOKEN") or "")
    ap.add_argument("--timeout", type=int, default=int(os.environ.get("TABLET_RENDER_TIMEOUT") or 3600))
    ap.add_argument("--keep", type=int, default=int(os.environ.get("TABLET_RENDER_KEEP") or 10))
    ap.add_argument("--workers", type=int, default=int(os.environ.get("TABLET_RENDER_WORKERS") or 1))
    args = ap.parse_args()

    engine = Path(args.engine).expanduser().resolve()
    jobs = Path(args.jobs).expanduser().resolve()
    token = (args.token or "").strip()

    if not token:
        print("[warn] TABLET_DL_TOKEN 이 없습니다 — /render 가 403 으로 거절됩니다.", flush=True)
    if not (engine / "render_shorts.py").exists():
        print(f"[warn] 렌더 엔진이 없습니다: {engine} (start-render.sh sync 로 받으세요)", flush=True)

    store = Store(engine=engine, jobs=jobs, token=token, timeout=args.timeout,
                  keep=args.keep, workers=args.workers)
    srv = Server((args.host, args.port), Handler, store, token)

    public_url = (os.environ.get("TABLET_RENDER_PUBLIC_URL") or "").strip().rstrip("/")
    bridge = (os.environ.get("TABLET_BRIDGE_URL") or "").strip().rstrip("/")
    if public_url and bridge and token:
        threading.Thread(target=reporter_loop, args=(bridge, public_url, token), daemon=True).start()

    _rotate_log_if_big()
    threading.Thread(target=_log_rotate_loop, name="log-rotate", daemon=True).start()
    print(f"[{SERVICE}] v{VERSION} listening on http://{args.host}:{args.port} "
          f"(engine={engine}, jobs={jobs}, token={'yes' if token else 'NO'})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[stop] bye", flush=True)
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
