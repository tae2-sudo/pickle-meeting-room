#!/usr/bin/env python3
"""tablet-bridge(Edge Function) 렌더 중계 점검 — 실제 Deno 로 함수를 띄워 확인한다.

    python3 tests/tablet_bridge_check.py

준비되는 것
  · 태블릿 렌더 워커(render/tablet_render_server.py)를 가짜 엔진으로 127.0.0.1 에 띄운다
  · tablet-bridge 함수를 deno 로 띄운다 (TABLET_RENDER_URL=로컬 렌더 서버, TABLET_DL_TOKEN=시험 토큰)
  · 브라우저가 부르는 순서 그대로 확인한다

검사 항목
1.  GET  ?action=render_status → available=true · features=render
2.  POST { action:"render_start" } → jobId · videoUrl · bridgeVideoUrl
3.  GET  ?action=render_job&id= → 진행률·로그 → done
4.  GET  ?action=render_video&id=&k= → 200 video/mp4
5.  같은 주소 Range: bytes=0-99 → 206 + Content-Range
6.  썸네일 · 없는 job → 404
7.  대본 없는 render_start → 400
8.  deno 없으면 SKIP(종료코드 0)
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
SERVER = ROOT / "render" / "tablet_render_server.py"
BRIDGE = ROOT / "supabase" / "functions" / "tablet-bridge" / "index.ts"
DENO_CANDIDATES = ["deno", str(pathlib.Path.home() / "toolchain" / "deno"), "/workspace/toolchain/deno"]
RESULTS: list[tuple[str, bool, str]] = []

FAKE_ENGINE = r'''
import json, os, sys, time
job = json.load(open(sys.argv[1], encoding="utf-8"))
print("[layout] top=0~320"); print("[audio] duration=8.00s")
print("[source] tablet server OK"); print("[bgm] selected")
for f in (60, 120, 180):
    print("frame=%4d fps=30 q=24.0" % f); sys.stdout.flush(); time.sleep(0.2)
out = os.environ["OUT_DIR"]; os.makedirs(out, exist_ok=True)
open(os.path.join(out, "shorts_final.mp4"), "wb").write(b"\x00\x00\x00\x18ftypisom" + bytes(range(256)) * 600)
open(os.path.join(out, "thumb.png"), "wb").write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
print("[done] ok")
'''


def hget(headers: dict, name: str) -> str:
    """헤더 이름 대소문자 무시 검색 — Deno 는 소문자로 내려보낸다."""
    low = name.lower()
    for k, v in (headers or {}).items():
        if str(k).lower() == low:
            return str(v)
    return ""


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(("✅" if ok else "❌"), name, ("— " + detail) if detail else "")


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def req(url: str, method: str = "GET", body: dict | None = None, headers: dict | None = None,
        timeout: float = 40):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if data else {}
    h.update(headers or {})
    r = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def find_deno() -> str:
    for c in DENO_CANDIDATES:
        p = shutil.which(c) or (c if os.path.exists(c) else None)
        if p:
            return p
    return ""


def wait_http(url: str, limit: int = 40) -> bool:
    for _ in range(limit):
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status < 500:
                    return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def main() -> int:
    deno = find_deno()
    if not deno:
        print("⚠️ deno 가 없어 건너뜁니다(SKIP) — 이 점검은 개발 환경에서만 돕니다.")
        return 0

    spec = importlib.util.spec_from_file_location("tablet_render_server", SERVER)
    srv_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(srv_mod)

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="tablet-bridge-test-"))
    engine = tmp / "engine"
    engine.mkdir()
    (engine / "render_shorts.py").write_text(FAKE_ENGINE, encoding="utf-8")

    tablet_port = free_port()
    token = "bridge-test-token"
    store = srv_mod.Store(engine=engine, jobs=tmp / "jobs", token=token, timeout=90, keep=5)
    httpd = srv_mod.Server(("127.0.0.1", tablet_port), srv_mod.Handler, store, token)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    tablet_url = f"http://127.0.0.1:{tablet_port}"

    bridge_port = free_port()
    env = dict(os.environ)
    env.update({
        "TABLET_RENDER_URL": tablet_url,
        "TABLET_DL_TOKEN": token,
        "TABLET_ADMIN_KEY": "",
        "GH_PAT_PICKLE": "",
        "PORT": str(bridge_port),
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_ANON_KEY": "test",
    })
    proc = subprocess.Popen(
        [deno, "run", "--allow-net", "--allow-env", "--quiet", str(BRIDGE)],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{bridge_port}"
    try:
        if not wait_http(base + "/?action=render_status"):
            # Deno.serve 기본 포트(8000)로 떴을 수 있다
            base = "http://127.0.0.1:8000"
            if not wait_http(base + "/?action=render_status"):
                out = b""
                try:
                    proc.terminate()
                    out = proc.stdout.read()[:2000] if proc.stdout else b""
                except Exception:
                    pass
                print("❌ tablet-bridge 가 뜨지 않았습니다:", out.decode("utf-8", "replace"))
                return 1

        # 1) render_status
        code, _, raw = req(base + "/?action=render_status")
        d = json.loads(raw)
        check("render_status 200 · available", code == 200 and d.get("available") is True,
              json.dumps({k: d.get(k) for k in ("available", "reason", "features")}, ensure_ascii=False))
        check("render_status features 에 render", "render" in (d.get("features") or []))
        check("render_status engine·tts_keys", isinstance(d.get("engine"), dict) and "tts_keys" in d)

        # 2) render_start
        code, _, raw = req(base + "/?action=render_start", "POST", {
            "channel": "kr", "top_line1": "브리지 시험", "script": "브리지를 거쳐 태블릿에서 렌더하는 시험 대본입니다.",
            "source_url": "https://youtu.be/abcdefghijk", "bgm": "auto", "zoom": 1.1, "orig_volume": 30,
        })
        d = json.loads(raw)
        check("render_start 200 · jobId", code == 200 and d.get("ok") and d.get("jobId"), raw[:120].decode("utf-8", "replace"))
        jid = d.get("jobId", "")
        check("render_start videoUrl(태블릿 직결)", str(d.get("videoUrl", "")).startswith(tablet_url + "/output/") and "?k=" in str(d.get("videoUrl")),
              str(d.get("videoUrl", ""))[:80])
        check("render_start bridgeVideoUrl", "action=render_video" in str(d.get("bridgeVideoUrl", "")))

        # 3) render_job
        st = {}
        for _ in range(40):
            code, _, raw = req(base + f"/?action=render_job&id={jid}")
            st = json.loads(raw)
            if st.get("status") in ("done", "error"):
                break
            time.sleep(0.4)
        check("render_job done", st.get("status") == "done", json.dumps({k: st.get(k) for k in ("status", "progress", "stage")}, ensure_ascii=False))
        check("render_job 에 videoUrl·log_tail", bool(st.get("videoUrl")) and bool(st.get("log_tail")))

        # 4·5) render_video · Range
        code, hd, raw = req(str(d.get("bridgeVideoUrl")))
        size = len(raw)
        check("render_video 200 video/mp4", code == 200 and hget(hd, "content-type").startswith("video/mp4") and size > 10000,
              f"{code} {size}B {hget(hd, 'content-type')}")
        check("render_video Accept-Ranges", hget(hd, "accept-ranges") == "bytes", hget(hd, "accept-ranges"))
        code, hd, raw = req(str(d.get("bridgeVideoUrl")), headers={"Range": "bytes=0-99"})
        check("render_video Range → 206 100B", code == 206 and len(raw) == 100 and hget(hd, "content-range").startswith("bytes 0-99/"),
              f"{code} {hget(hd, 'content-range')}")

        # 4-1) v1.3.3 — 무자막본(nosub) · 검수용 540p 중계 (롱폼 완료 잡에 nosub_url/preview540_url 이 있을 때)
        lf_id = "20261227-113000-nosub1"
        lf_key = "lfkey123"
        lf_out = tmp / "jobs" / lf_id / "out"
        lf_out.mkdir(parents=True)
        main_bytes = b"\x00\x00\x00\x18ftypisom" + bytes(range(256)) * 500
        nosub_bytes = b"\x00\x00\x00\x18ftypisom" + bytes(range(255, -1, -1)) * 480
        p540_bytes = b"\x00\x00\x00\x18ftypisom" + bytes(range(256)) * 400
        (lf_out / "longform_final.mp4").write_bytes(main_bytes)
        (lf_out / "longform_nosub.mp4").write_bytes(nosub_bytes)
        (lf_out / "longform_final_preview540.mp4").write_bytes(p540_bytes)
        (lf_out / "thumb.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
        store.meta[lf_id] = {
            "job_id": lf_id, "status": "done", "progress": 100, "stage": "완료", "rc": 0,
            "kind": srv_mod.KIND_LONGFORM, "key": lf_key, "channel": "jp", "title": "nosub test",
            "size": len(main_bytes), "has_output": True, "has_thumb": True,
            "has_nosub": True, "nosub_size": len(nosub_bytes), "nosub_path": "out/longform_nosub.mp4",
            "nosub_url": f"/output/{lf_id}_nosub.mp4",
            "has_preview540": True, "preview540_size": len(p540_bytes),
            "preview540_path": "out/longform_final_preview540.mp4",
            "preview540_url": f"/output/{lf_id}_preview540.mp4",
            "created_at": "2026-12-27T02:30:00", "finished_at": "2026-12-27T02:31:00", "error": "",
        }
        code, _, raw = req(base + f"/?action=render_job&id={lf_id}")
        lfst = json.loads(raw)
        check("render_job 에 bridgeNosubUrl", code == 200 and f"action=render_video&id={lf_id}_nosub&k={lf_key}" in str(lfst.get("bridgeNosubUrl", "")),
              str(lfst.get("bridgeNosubUrl", ""))[:120])
        check("render_job 에 bridgePreview540Url", f"action=render_video&id={lf_id}_preview540&k={lf_key}" in str(lfst.get("bridgePreview540Url", "")),
              str(lfst.get("bridgePreview540Url", ""))[:120])
        code, hd, raw = req(str(lfst.get("bridgeNosubUrl")))
        check("bridgeNosubUrl → 200 video/mp4 (무자막본 일치)", code == 200 and raw == nosub_bytes and hget(hd, "content-type").startswith("video/mp4"),
              f"{code} {len(raw)}B")
        code, hd, raw = req(str(lfst.get("bridgeNosubUrl")), headers={"Range": "bytes=0-99"})
        check("bridgeNosubUrl Range → 206 100B", code == 206 and len(raw) == 100 and hget(hd, "content-range").startswith(f"bytes 0-99/{len(nosub_bytes)}"),
              f"{code} {hget(hd, 'content-range')}")
        code, hd, raw = req(str(lfst.get("bridgePreview540Url")))
        check("bridgePreview540Url → 200 video/mp4 (540p 일치)", code == 200 and raw == p540_bytes, f"{code} {len(raw)}B")
        code, _, raw = req(base + f"/?action=render_job&id={jid}")
        sh = json.loads(raw)
        check("nosub 없는 잡은 bridgeNosubUrl·bridgePreview540Url 빈 문자열",
              ("bridgeNosubUrl" in sh and sh.get("bridgeNosubUrl") == "" and sh.get("bridgePreview540Url") == ""),
              str(sh.get("bridgeNosubUrl"))[:60])

        # 6) 썸네일 · 없는 job
        code, hd, raw = req(str(d.get("bridgeThumbUrl")))
        check("render_thumb 200 image/png", code == 200 and hget(hd, "content-type").startswith("image/png"),
              hget(hd, "content-type"))
        code, _, _ = req(base + "/?action=render_video&id=20990101-000000-abcdef&k=nope")
        check("없는 job → 404", code == 404, f"code={code}")

        # 6-1) 기존 기능(상태·없는 동작)이 그대로인지 — 회귀 방지
        code, _, raw = req(base + "/?action=status")
        d1 = json.loads(raw)
        check("기존 status 동작 유지", code == 200 and d1.get("ok") is True and "online" in d1,
              json.dumps({k: d1.get(k) for k in ("ok", "online", "message")}, ensure_ascii=False)[:120])
        code, _, raw = req(base + "/?action=nope")
        check("모르는 action → 400 목록", code == 400 and "render_start" in raw.decode("utf-8", "replace"))

        # 7) 대본 없음
        code, _, raw = req(base + "/?action=render_start", "POST", {"channel": "kr", "script": " "})
        check("대본 없음 render_start → 400", code == 400, raw[:80].decode("utf-8", "replace"))
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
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
