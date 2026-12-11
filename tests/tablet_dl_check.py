#!/usr/bin/env python3
"""태블릿(샤오신 패드) 다운로드 서버 연동 점검 — 렌더 파이프라인의 '원본 1순위' 경로.

로컬 가짜 서버로 성공/거절 케이스를 확인하고, TABLET_DL_URL·TABLET_DL_TOKEN 이 있으면
실제 태블릿 서버까지 한 번 두드려 본다.

    python3 tests/tablet_dl_check.py                      # 로컬 가짜 서버만
    TABLET_DL_URL=... TABLET_DL_TOKEN=... python3 tests/tablet_dl_check.py --live "https://x.com/…/status/…"

검사 항목
1. 200 + video/mp4 + mp4 박스 → 성공(True), dst 파일 생성, .part 파일 없음
2. 200 이지만 text/html(에러 페이지) → 실패(False), dst 없음
3. 401 JSON(토큰 오류) → 예외 없이 실패(False)
4. 연결 불가 호스트 → 예외 없이 실패(False)
5. 환경변수가 없으면 시도조차 하지 않음(False)
6. (선택) --live: 실제 태블릿 서버에서 200 + video/mp4 + 실제 mp4 를 받아 오는지
"""
from __future__ import annotations

import http.server
import importlib.util
import os
import pathlib
import socket
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("render_shorts", ROOT / "render" / "render_shorts.py")
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)

FAKE_MP4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 40000
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(("✅" if ok else "❌"), name, ("— " + detail) if detail else "")


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):  # 조용히
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/dl":
            qs = self.path.split("?", 1)[1] if "?" in self.path else ""
            token = "token=" + os.environ.get("FAKE_TOKEN", "good")
            if token not in qs:
                body = b'{"ok": false, "error": "unauthorized"}'
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
            else:
                body = FAKE_MP4
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/html":
            body = b"<html>error</html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main() -> int:
    live = "--live" in sys.argv
    live_url = ""
    if live:
        i = sys.argv.index("--live")
        live_url = sys.argv[i + 1] if len(sys.argv) > i + 1 else ""

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="tablet-dl-check-"))
    orig_url = os.environ.get("TABLET_DL_URL", "").strip()
    orig_token = os.environ.get("TABLET_DL_TOKEN", "").strip()

    # 5) 환경변수 없음 → 시도하지 않음
    for k in ("TABLET_DL_URL", "TABLET_DL_TOKEN"):
        os.environ.pop(k, None)
    check("환경변수 없으면 건너뜀", rs.download_from_tablet("https://example.com/a.mp4", tmp / "none.mp4") is False)
    check("tablet_server_ready()", rs.tablet_server_ready() is False)

    port = free_port()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    # 1) 정상 mp4
    os.environ["TABLET_DL_URL"] = base
    os.environ["TABLET_DL_TOKEN"] = "good"
    dst = tmp / "ok.mp4"
    ok = rs.download_from_tablet("https://www.youtube.com/watch?v=x", dst)
    check("200 video/mp4 → 성공", ok and dst.exists() and dst.stat().st_size == len(FAKE_MP4),
          f"{dst.stat().st_size if dst.exists() else 0} bytes")
    check(".part 파일 없음", not list(tmp.glob("*.part.mp4")))

    # 2) 200 이지만 HTML → 실패
    os.environ["TABLET_DL_URL"] = base + "/html"
    dst2 = tmp / "html.mp4"
    check("HTML 응답 → 실패", rs.download_from_tablet("https://x.com/a/status/1", dst2) is False, "dst 없음" if not dst2.exists() else "dst 남음")

    # 3) 401
    os.environ["TABLET_DL_URL"] = base
    os.environ["TABLET_DL_TOKEN"] = "wrong"
    check("401(토큰 오류) → 실패", rs.download_from_tablet("https://x.com/a/status/1", tmp / "auth.mp4") is False)

    # 4) 연결 불가
    os.environ["TABLET_DL_URL"] = f"http://127.0.0.1:{free_port()}"  # 닫힌 포트
    os.environ["TABLET_DL_TOKEN"] = "good"
    os.environ["TABLET_DL_TIMEOUT"] = "3"
    t = time.time()
    check("서버 다운 → 실패(예외 없음)", rs.download_from_tablet("https://x.com/a/status/1", tmp / "down.mp4") is False,
          f"{time.time() - t:.1f}s")

    # 폴백 연결 확인: 태블릿이 죽어도 직접 URL 다운로드는 그대로 동작해야 한다
    # (네트워크가 없으면 건너뛴다)
    try:
        ok_direct = rs.download_one_source("https://download.samplelib.com/mp4/sample-5s.mp4", tmp / "direct.mp4")
        check("태블릿 죽어도 직접 URL 폴백", ok_direct and (tmp / "direct.mp4").stat().st_size > 10000)
    except Exception as e:  # noqa: BLE001
        check("태블릿 죽어도 직접 URL 폴백", False, f"{type(e).__name__}: {str(e)[:80]}")

    srv.shutdown()

    if live:
        url = orig_url
        token = orig_token
        if not (url and token):
            check("실제 태블릿 서버(--live)", False, "TABLET_DL_URL / TABLET_DL_TOKEN 없음")
        else:
            os.environ["TABLET_DL_URL"] = url
            os.environ["TABLET_DL_TOKEN"] = token
            os.environ["TABLET_DL_TIMEOUT"] = "240"
            dst3 = tmp / "live.mp4"
            t = time.time()
            ok = rs.download_from_tablet(live_url or "https://www.youtube.com/watch?v=aqz-KE-bpKQ", dst3)
            check("실제 태블릿 서버", ok and dst3.exists() and dst3.stat().st_size > 10000,
                  f"{dst3.stat().st_size if dst3.exists() else 0} bytes, {time.time() - t:.1f}s")

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} 통과")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
