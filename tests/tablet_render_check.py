#!/usr/bin/env python3
"""태블릿 쇼츠 렌더 워커(render/tablet_render_server.py) 점검.

실제 태블릿 없이 가짜 렌더 엔진으로 서버 전체 흐름을 돌려 본다.

    python3 tests/tablet_render_check.py

검사 항목
1.  /health — features 에 render, token_set
2.  /render 토큰 없음 → 401, 대본 없음 → 400
3.  /render 정상 → job_id · key, 큐 등록
4.  /status 토큰 없음 → 401, 토큰 있음 → queued/running → done(진행률·로그)
5.  /output/{id}.mp4 — 전체 200, Range 206(앞/중간/끝), 416, HEAD
6.  작업별 key(k=) 만으로도 영상 접근 가능(브라우저 <video> 용)
7.  실패 작업 → status error + 로그 요약
8.  /admin/cleanup · 잘못된 토큰 거절
9.  build_job — source_url #edit= 프래그먼트 해석(컷·크롭·줌·원본소리)

종료코드 0 = 전체 통과.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
MOD = ROOT / "render" / "tablet_render_server.py"
RESULTS: list[tuple[str, bool, str]] = []

FAKE_ENGINE = r'''
import json, os, sys, time
job = json.load(open(sys.argv[1], encoding="utf-8"))
print("[layout] top=0~320 video=320~1560 (h=1240)")
print("[job] channel=%s" % job.get("channel"))
print("[tts] dummy")
print("[audio] duration=6.00s")
print("[source] tablet server OK (123456 bytes, q=720)")
print("[bgm] selected AI 생성 BGM - Bright Hook (경쾌·어그로 오프닝 팝 · 쇼츠) (start=0.0s, vol=0.12)")
sys.stdout.flush()
time.sleep(0.6)
for f in (30, 60, 90):
    print("frame=%4d fps=30 q=24.0 size=  512KiB time=00:00:0%d.0" % (f, f // 30))
    sys.stdout.flush()
    time.sleep(0.3)
if job.get("mode") == "fail":
    print("[source] 영상 소스 링크가 없거나 내려받을 수 없습니다.", file=sys.stderr)
    sys.exit(3)
out = os.environ["OUT_DIR"]
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, "shorts_final.mp4"), "wb") as f:
    f.write(b"\x00\x00\x00\x18ftypisom" + bytes(range(256)) * 400)
with open(os.path.join(out, "thumb.png"), "wb") as f:
    f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
print("[done] shorts_final.mp4 (100000 bytes)")
'''


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(("✅" if ok else "❌"), name, ("— " + detail) if detail else "")


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def req(base: str, path: str, method: str = "GET", body: dict | None = None,
        token: str = "", headers: dict | None = None, timeout: float = 30):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if data else {}
    if token:
        h["x-tablet-token"] = token
    h.update(headers or {})
    r = urllib.request.Request(base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def wait_status(base: str, jid: str, token: str, want=("done", "error"), limit=40) -> dict:
    last = {}
    for _ in range(limit):
        code, _, raw = req(base, f"/status/{jid}", token=token)
        if code == 200:
            last = json.loads(raw)
            if last.get("status") in want:
                return last
        time.sleep(0.4)
    return last


def main() -> int:
    spec = importlib.util.spec_from_file_location("tablet_render_server", MOD)
    srv_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(srv_mod)

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="tablet-render-test-"))
    engine = tmp / "engine"
    jobs = tmp / "jobs"
    engine.mkdir()
    (engine / "render_shorts.py").write_text(FAKE_ENGINE, encoding="utf-8")
    port = free_port()
    token = "test-token-123"

    store = srv_mod.Store(engine=engine, jobs=jobs, token=token, timeout=90, keep=2, workers=1)
    httpd = srv_mod.Server(("127.0.0.1", port), srv_mod.Handler, store, token)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        # 1) health
        code, _, raw = req(base, "/health")
        h = json.loads(raw)
        check("GET /health 200", code == 200, raw[:80].decode("utf-8", "replace"))
        check("/health features 에 render", "render" in (h.get("features") or []), str(h.get("features")))
        check("/health token_set", h.get("token_set") is True)
        check("/health engine 파일 인식", (h.get("engine") or {}).get("files", {}).get("render_shorts.py") is True)

        # 2) 인증·검증
        code, _, _ = req(base, "/render", "POST", {"channel": "kr", "script": "가" * 30})
        check("POST /render 토큰 없음 → 401", code == 401, f"code={code}")
        code, _, raw = req(base, "/render", "POST", {"channel": "kr", "script": ""}, token=token)
        check("POST /render 빈 대본 → 400", code == 400, raw[:90].decode("utf-8", "replace"))
        code, _, raw = req(base, "/render", "POST", {"channel": "xxx", "script": "가" * 30}, token=token)
        check("POST /render 미지원 채널 → 400", code == 400)

        # 3) 정상 요청
        payload = {
            "channel": "kr",
            "top_line1": "테스트 상단",
            "top_line2": "두 번째 줄",
            "script": "안녕하세요. 태블릿이 직접 만드는 쇼츠 테스트입니다.",
            "subs": "안녕하세요\n태블릿이 직접 만드는 쇼츠 테스트입니다",
            "source_url": "https://www.youtube.com/watch?v=abcdefghijk",
            "bgm": "auto",
            "start_time": "02:15",
            "bottom_credit": "출처: 테스트",
            "cuts": [{"start": "0:05", "end": "0:10", "volume": 60}],
            "crop": {"top": 4, "bottom": 8},
            "zoom": 1.2,
            "orig_volume": 65,
        }
        code, _, raw = req(base, "/render", "POST", payload, token=token)
        d = json.loads(raw) if code == 200 else {}
        check("POST /render 200 · job_id", code == 200 and bool(d.get("job_id")), raw[:120].decode("utf-8", "replace"))
        jid = d.get("job_id", "")
        key = d.get("key", "")
        check("POST /render key·output_url", bool(key) and f"k={key}" in (d.get("output_url") or ""))

        # job.json 내용이 계약대로 들어갔는지
        jobfile = jobs / jid / "job.json"
        jb = json.loads(jobfile.read_text(encoding="utf-8")) if jobfile.exists() else {}
        check("job.json 생성", jb.get("channel") == "kr" and jb.get("fx") == "fancy")
        check("job.json start_time·cuts·crop·zoom",
              jb.get("start_time") == "02:15" and jb.get("cuts") == [{"start": "0:05", "end": "0:10", "volume": 60}]
              and jb.get("crop", {}).get("bottom") == 8.0 and float(jb.get("zoom")) == 1.2)

        # 4) status
        code, _, _ = req(base, f"/status/{jid}")
        check("GET /status 토큰 없음 → 401", code == 401, f"code={code}")
        st = wait_status(base, jid, token)
        check("status done", st.get("status") == "done", json.dumps({k: st.get(k) for k in ("status", "progress", "stage")}, ensure_ascii=False))
        check("status progress 100", st.get("progress") == 100)
        check("status 로그 요약", any("[done]" in x or "frame=" in x for x in (st.get("log_tail") or [])))
        check("status size·has_output", st.get("has_output") is True and int(st.get("size") or 0) > 10000)

        # 5) output · Range
        code, hd, raw = req(base, f"/output/{jid}.mp4?k={key}")
        size = len(raw)
        check("output k= 로 200", code == 200 and size > 10000, f"{code} {size}B")
        check("output Content-Type video/mp4", (hd.get("Content-Type") or "").startswith("video/mp4"))
        check("output Accept-Ranges: bytes", hd.get("Accept-Ranges") == "bytes")

        code, hd, raw = req(base, f"/output/{jid}.mp4?k={key}", headers={"Range": "bytes=0-99"})
        check("Range 앞 100B → 206", code == 206 and len(raw) == 100, f"{code} {len(raw)}B")
        check("Range Content-Range", (hd.get("Content-Range") or "").startswith(f"bytes 0-99/{size}"), hd.get("Content-Range", ""))

        code, hd, raw = req(base, f"/output/{jid}.mp4?k={key}", headers={"Range": "bytes=200-299"})
        full = req(base, f"/output/{jid}.mp4?k={key}")[2]
        check("Range 중간 200-299 내용 일치", code == 206 and raw == full[200:300])

        code, hd, raw = req(base, f"/output/{jid}.mp4?k={key}", headers={"Range": "bytes=-80"})
        check("Range 끝 80B", code == 206 and raw == full[-80:])

        code, hd, _ = req(base, f"/output/{jid}.mp4?k={key}", headers={"Range": f"bytes={size + 10}-"})
        check("범위 밖 → 416", code == 416 and hd.get("Content-Range") == f"bytes */{size}", f"{code} {hd.get('Content-Range')}")

        code, hd, raw = req(base, f"/output/{jid}.mp4?k={key}", method="HEAD")
        check("HEAD 본문 없음 + 길이", code == 200 and raw == b"" and int(hd.get("Content-Length") or 0) == size)

        code, _, _ = req(base, f"/output/{jid}.mp4")
        check("output 인증 없음 → 401", code == 401, f"code={code}")
        code, _, _ = req(base, f"/output/{jid}.mp4?k=wrong")
        check("output 틀린 key → 401", code == 401, f"code={code}")

        code, hd, raw = req(base, f"/thumb/{jid}.png?k={key}")
        check("thumb 200 image/png", code == 200 and (hd.get("Content-Type") or "").startswith("image/png"))

        # 6) 실패 작업
        code, _, raw = req(base, "/render", "POST",
                           {"channel": "jp", "script": "失敗テストのスクリプトです。", "mode": "fail"}, token=token)
        jid2 = json.loads(raw).get("job_id", "")
        st2 = wait_status(base, jid2, token)
        check("실패 작업 status error", st2.get("status") == "error", str(st2.get("error"))[:80])
        check("실패 로그 요약", any("[source]" in x for x in (st2.get("log_tail") or [])))
        code, _, _ = req(base, f"/output/{jid2}.mp4?k={json.loads(raw).get('key','')}")
        check("실패 작업 output → 404", code == 404, f"code={code}")

        # 7) build_job — #edit= 프래그먼트
        import base64
        packed = json.dumps({"c": [{"start": "0:12", "end": "0:16", "volume": 80}],
                             "k": {"top": 2, "bottom": 18}, "z": 1.3, "o": 40}).encode()
        frag = base64.urlsafe_b64encode(packed).decode().rstrip("=")
        jb2 = srv_mod.build_job({"channel": "jp", "script": "테스트 대본입니다 반갑습니다",
                                 "source_url": "https://youtu.be/xyz#edit=" + frag})
        check("build_job #edit= 해석", jb2.get("crop", {}).get("bottom") == 18.0
              and float(jb2.get("zoom")) == 1.3 and float(jb2.get("orig_volume")) == 40.0
              and jb2.get("cuts") == [{"start": "0:12", "end": "0:16", "volume": 80}]
              and "#edit=" not in jb2.get("source_url", ""))
        jb3 = srv_mod.build_job({"channel": "kr", "script": "TLJOB:" + "A" * 1000})
        check("build_job TLJOB 긴 대본 허용", jb3.get("script", "").startswith("TLJOB:"))
        try:
            srv_mod.build_job({"channel": "kr", "script": " " * 3})
            ok_empty = False
        except ValueError:
            ok_empty = True
        check("build_job 빈 대본 거절", ok_empty)

        # 8) admin
        code, _, raw = req(base, "/admin/cleanup", "POST", {}, token="nope")
        check("/admin 잘못된 토큰 → 401", code == 401, f"code={code}")
        code, _, raw = req(base, "/admin/cleanup", "POST", {}, token=token)
        check("/admin/cleanup 200", code == 200, raw[:80].decode("utf-8", "replace"))

        code, _, raw = req(base, "/jobs", token=token)
        check("/jobs 목록", code == 200 and isinstance(json.loads(raw).get("jobs"), list))

        code, _, _ = req(base, "/nope")
        check("없는 경로 → 404", code == 404)
    finally:
        httpd.shutdown()
        httpd.server_close()
        shutil.rmtree(tmp, ignore_errors=True)

    bad = [n for n, ok, _ in RESULTS if not ok]
    print()
    print(f"결과: {len(RESULTS) - len(bad)}/{len(RESULTS)} 통과")
    if bad:
        print("실패:", ", ".join(bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
