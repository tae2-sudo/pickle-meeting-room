#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""태블릿(샤오신 패드 13 프로 · Termux) 쇼츠 렌더 워커 서버 v1.0.0

GitHub Actions 대신 **태블릿이 직접** FFmpeg 로 쇼츠를 렌더한다.
기존 다운로드 서버(기본 8787)는 건드리지 않고, 이 서버는 별도 포트(기본 8788)로 뜬다.

    GET  /health                상태(토큰 불필요) — features 에 "render" 를 보고한다
    POST /render                렌더 요청(토큰 필요) → {ok, job_id, key, status}
    GET  /status/{job_id}       진행 상태·진행률·로그 요약(토큰 필요)
    GET  /output/{job_id}.mp4   완성 MP4 (Range 지원 · 토큰 또는 작업별 key)
    GET  /thumb/{job_id}.png    썸네일 (Range 지원 · 토큰 또는 작업별 key)
    GET  /jobs                  최근 작업 목록(토큰 필요)
    POST /admin/cleanup         오래된 작업 폴더 정리(토큰 필요)
    POST /admin/cancel          실행 중 작업 취소(토큰 필요)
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
    TABLET_DL_LOCAL_URL      로컬 다운로드 서버 (기본 http://127.0.0.1:8787)
    TABLET_BRIDGE_URL        예) https://<ref>.supabase.co/functions/v1/tablet-bridge
    TABLET_RENDER_PUBLIC_URL 새 터널 주소(있으면 시작할 때 자동 보고)
    GEMINI_TTS_KEY(_2.._4)   Gemini TTS 키 (렌더 엔진이 읽는다)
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
VERSION = "1.3.0"
KIND_SHORTS = "shorts"
KIND_LONGFORM = "longform"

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
        self.started = time.time()
        jobs.mkdir(parents=True, exist_ok=True)
        self._load_existing()
        for i in range(self.workers):
            t = threading.Thread(target=self._worker, name=f"render-{i}", daemon=True)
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
        engine_name = "render_longform.py" if kind == KIND_LONGFORM else "render_shorts.py"
        cmd = [sys.executable, str(self.engine / engine_name), str(job_json)]
        try:
            with open(log_path, "wb") as lf:
                lf.write(f"[worker] {now_iso()} start {job_id}\n".encode())
                lf.flush()
                proc = subprocess.Popen(
                    cmd, cwd=str(self.engine), stdout=lf, stderr=subprocess.STDOUT,
                    env=env, start_new_session=True,
                )
                with self.lock:
                    self.procs[job_id] = proc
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

        out_mp4 = d / "out" / ("longform_final.mp4" if kind == KIND_LONGFORM else "shorts_final.mp4")
        if kind == KIND_LONGFORM and not out_mp4.exists():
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
            self.update(
                job_id, status="done", progress=100, stage="완료", rc=rc,
                size=out_mp4.stat().st_size, has_output=True,
                has_thumb=out_thumb.exists(), finished_at=now_iso(), error="", **extra,
            )
            self.cleanup(keep_this=job_id)
        else:
            tail = self.log_tail(d, 12)
            self.update(job_id, status="error", rc=rc, progress=self.meta.get(job_id, {}).get("progress", 0),
                        error=self._guess_error(tail) or f"렌더 실패 (exit {rc})")

    def _kill(self, proc: subprocess.Popen) -> None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            proc.wait(timeout=8)
        except Exception:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass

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
        sys.stderr.write("[http] %s %s\n" % (self.address_string(), fmt % args))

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
            "Access-Control-Allow-Methods": "GET, POST, HEAD, OPTIONS",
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

            m = re.match(r"^/output/([A-Za-z0-9_-]{6,64})\.mp4$", p)
            if m:
                jid = m.group(1)
                rel = "out/shorts_final.mp4"
                if (self.store.meta.get(jid) or {}).get("kind") == KIND_LONGFORM:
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
                    {k: m.get(k) for k in ("job_id", "status", "channel", "title", "created_at", "size", "progress")}
                    for m in items
                ]})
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
            "sfx": len(list((eng / "sfx").glob("*"))) if (eng / "sfx").is_dir() else 0,
            "shorts_fx.py": (eng / "shorts_fx.py").exists(),
            "fonts": any((eng / "fonts").glob("*")) if (eng / "fonts").is_dir() else False,
            "bgm": len(list((eng / "bgm").glob("*"))) if (eng / "bgm").is_dir() else 0,
            "wojak": len(list((eng.parent / "assets" / "wojak").glob("*.png")))
            if (eng.parent / "assets" / "wojak").is_dir() else 0,
        }
        feats = ["render", "range", "status", "thumb"]
        if files["shorts_fx.py"]:
            feats.append("fancy")
        if files["render_longform.py"]:
            feats.extend(["longform", "longform_preview", "longform_cache"])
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
        keys = sum(1 for k in ("GEMINI_TTS_KEY", "GEMINI_TTS_KEY_2", "GEMINI_TTS_KEY_3",
                               "GEMINI_TTS_KEY_4", "GEMINI_TTS_KEY_5")
                   if (os.environ.get(k) or "").strip())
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
            "tts_keys": keys,
            "cache": cache,
            "token_set": bool(self.token),
            "disk_free": human_mb(free),
            "uptime_s": int(time.time() - self.store.started),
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
        engine_file = "render_longform.py" if kind == KIND_LONGFORM else "render_shorts.py"
        if not (self.store.engine / engine_file).exists():
            return self.json(409, {
                "ok": False, "error": "engine_missing",
                "message": f"렌더 엔진({engine_file})이 없습니다. start-render.sh sync 를 먼저 실행해 주세요.",
            })
        if self.store.q.qsize() >= MAX_QUEUE:
            return self.json(429, {"ok": False, "error": "queue_full", "message": "대기 작업이 너무 많습니다."})

        try:
            job = build_longform_job(body) if kind == KIND_LONGFORM else build_job(body)
        except ValueError as e:
            return self.json(400, {"ok": False, "error": "bad_job", "message": str(e)})

        meta = self.store.create(job, origin=str(body.get("origin") or "app")[:40], kind=kind)
        print(f"[render] new {kind} job {meta['job_id']}"
              + (f" scenes={len(job.get('scenes') or [])}" if kind == KIND_LONGFORM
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
              "highlight_numbers", "auto_tts_numbers", "retry_missing_images", "end_tail_s"):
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
            "text": _cap(sc.get("text") or "", 900),
            "image": image,
            "seconds": max(1.0, min(60.0, float(sc.get("seconds") or 0) or 4.5)),
            "expression": _cap(sc.get("expression") or "base", 12) or "base",
            "kenburns": _cap(sc.get("kenburns") or "in", 8) or "in",
            "speaker": _cap(sc.get("speaker") or "", 16),
            # 장면별 캐릭터 · 정보카드 · 좌우반전 지정 (2026-12-04)
            "char": _cap(sc.get("char") or "", 32),
            "card": sc.get("card") if isinstance(sc.get("card"), dict) else {},
            # 장면별 목소리 분리 — 빌런(본사 담당자) 대사는 장면마다 다른 음성·속도·지시문을 쓴다
            # (2026-12-04 v3: v2 는 13장면 전부 기본 음성이라 빌런이 주인공 목소리였음)
            "voice": _cap(sc.get("voice") or "", 60),
            "tts_style": _cap(sc.get("tts_style") or "", 600),
            "speed": (_num_or(sc.get("speed"), 0.0, 0.75, 1.6) or None) if sc.get("speed") not in (None, "") else None,
            "flip": sc.get("flip") if isinstance(sc.get("flip"), bool) else None,
            # 장면 현장 효과음 — "crowd" 또는 {name, volume, start, duration}
            "sfx": _clean_sfx(sc.get("sfx")),
        })
    if not clean:
        raise ValueError("장면(scenes)이 비어 있습니다.")

    res = str(cfg.get("resolution") or "720p").lower()
    try:
        fps = int(cfg.get("fps") or 20)
    except (TypeError, ValueError):
        fps = 20
    if fps not in (15, 20, 24, 25, 30):
        fps = 20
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
        "bgm": cfg.get("bgm") if isinstance(cfg.get("bgm"), dict) else {"track": "the_last_message"},
        "subtitle": cfg.get("subtitle", True) is not False,
        "tts": cfg.get("tts"),
        "font": _cap(cfg.get("font") or "Pretendard-Bold.otf", 60),
        "speaker_color": _cap(cfg.get("speaker_color") or "", 10),
        "sub_scale": _num_or(cfg.get("sub_scale"), 1.0, 0.6, 2.0),
        # 자막 숫자 노란 강조 · 숫자 한글 발음 자동 변환 — 둘 다 기본 켜짐(2026-12-05)
        "highlight_numbers": cfg.get("highlight_numbers", True) is not False,
        "auto_tts_numbers": cfg.get("auto_tts_numbers", True) is not False,
        "end_tail_s": _num_or(cfg.get("end_tail_s"), 2.0, 0.0, 8.0),
        "origin": _cap(merged.get("origin") or "app", 40),
    }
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
    job.pop("tts") if job["tts"] is None else None
    return job


def build_job(body: dict) -> dict:
    """웹앱(render_start) 페이로드 → render_shorts.py 가 읽는 job dict."""
    merged = dict(body)
    raw_job = body.get("job")
    if isinstance(raw_job, dict):
        merged = {**raw_job, **{k: v for k, v in body.items() if k != "job"}}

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
        "fx": "fancy" if str(merged.get("fx") or "fancy").lower() != "normal" else "normal",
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
