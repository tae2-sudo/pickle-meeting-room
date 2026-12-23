#!/usr/bin/env python3
"""Seed-VC(BLEND_VC_URL) 변환 안전장치 단위 검사 (2026-12-23 3차 마감 패치).

실행: python3 tests/seedvc_guard_check.py   (네트워크 없음 — 가짜 urlopen 으로 검증)
  · 생존 확인 실패 시 빠른 실패 · 일시 5xx 는 재시도 · 4xx 는 무재시도 ·
    전부 실패하면 시도 내역이 담긴 BlendConvertError(렌더 중단) — Puck 원본으로 조용히 대체하지 않는다.
"""
from __future__ import annotations

import io
import json
import sys
import time
import urllib.error
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = None
for _cand in (HERE.parent / "render", HERE.parent, HERE):
    if (_cand / "render_longform.py").exists():
        ROOT = _cand
        break
if ROOT is None:
    raise SystemExit("render_longform.py 를 찾지 못했습니다")
sys.path.insert(0, str(ROOT))

import render_longform as RL  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


def _wav(path: Path, seconds: float = 0.3) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x01" * int(24000 * seconds))
    return path


class _Resp:
    def __init__(self, data: bytes, ctype: str = "audio/wav", status: int = 200):
        self._d = data
        self.headers = {"Content-Type": ctype}
        self.status = status

    def read(self):
        return self._d

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _HTTPErr(urllib.error.HTTPError):
    def __init__(self, code: int):
        super().__init__("http://x", code, "err", {}, io.BytesIO(b"err-body"))


def main() -> int:
    print("── ① 생존 확인 _seedvc_probe ──")
    ok, why = RL._seedvc_probe("http://127.0.0.1:9/convert", timeout=0.6)
    check("닫힌 포트 → 연결 불가(빠른 실패)", ok is False, why)

    orig_open = RL.urllib.request.urlopen
    try:
        def _open_gateway(req, timeout=0):
            raise _HTTPErr(530)
        RL.urllib.request.urlopen = _open_gateway
        ok2, why2 = RL._seedvc_probe("https://dead-tunnel.example/convert", timeout=1.0)
        check("터널 다운(Cloudflare 530) → 연결 불가로 판정", ok2 is False and "530" in why2, why2)

        def _open_404(req, timeout=0):
            raise _HTTPErr(404)
        RL.urllib.request.urlopen = _open_404
        ok3, why3 = RL._seedvc_probe("http://pc.local:7861/convert", timeout=1.0)
        check("서버 생존(404 도 응답) → 통과", ok3 is True and "404" in why3, why3)

        print("── ② 일시 5xx 재시도 → 성공 ──")
        import tempfile
        tmpd = Path(tempfile.mkdtemp(prefix="seedvc_test_"))
        wav_in = _wav(tmpd / "in.wav")
        wav_out = tmpd / "out.wav"
        wav_out.write_bytes(wav_in.read_bytes())
        state = {"posts": 0}

        def _flaky(req, timeout=0):
            if req.get_method() == "GET":
                return _Resp(b"ok", "text/plain", 200)
            state["posts"] += 1
            if state["posts"] == 1:
                raise _HTTPErr(503)          # 첫 POST 503 → 1초 뒤 재시도
            return _Resp(wav_in.read_bytes(), "audio/wav", 200)

        RL.urllib.request.urlopen = _flaky
        t0 = time.time()
        preset = {"convert_url": "http://pc.local:7861/convert", "convert_port": 7861,
                  "convert_retries": 2, "convert_probe_timeout_s": 1.0,
                  "convert_timeout_s": 30}
        # LAN 자동 탐색이 끼어들지 않도록 discover 를 비워 둔다
        orig_disc = RL._seedvc_discover
        RL._seedvc_discover = lambda port: []
        try:
            out = RL.convert_seedvc_wav(wav_out, preset, tag="t")
            el = time.time() - t0
            check("503 1회 → 재시도 후 변환 성공", out == wav_out and state["posts"] == 2,
                  f"posts={state['posts']} elapsed={el:.1f}s")
            check("재시도 전 대기(≈1s) 동작", el >= 0.9, f"{el:.2f}s")
        finally:
            RL._seedvc_discover = orig_disc

        print("── ③ 4xx 는 재시도 없이 실패 · 전부 실패면 BlendConvertError ──")
        state2 = {"posts": 0}

        def _bad_request(req, timeout=0):
            if req.get_method() == "GET":
                return _Resp(b"ok", "text/plain", 200)
            state2["posts"] += 1
            raise _HTTPErr(422)

        RL.urllib.request.urlopen = _bad_request
        orig_disc = RL._seedvc_discover
        RL._seedvc_discover = lambda port: []
        try:
            err = ""
            try:
                RL.convert_seedvc_wav(wav_out, {**preset, "convert_url": "http://pc.local:7861/convert"})
            except RL.BlendConvertError as e:
                err = str(e)
            check("HTTP 422 → 재시도 없음(1회 POST) · BlendConvertError",
                  state2["posts"] == 1 and "PC Seed-VC 변환 실패" in err, f"posts={state2['posts']} err={err[:80]}")
            check("오류 메시지에 시도 내역·포기 안내(Puck 원본 대체 안 함)",
                  "HTTP 422" in err and "Puck 원본" in err and "대체 사용하지 않고" in err)
        finally:
            RL._seedvc_discover = orig_disc

        print("── ④ 생존 확인 실패(터널 다운) → 업로드 없이 실패 + 명확한 오류 ──")
        state3 = {"posts": 0}

        def _dead(req, timeout=0):
            if req.get_method() == "GET":
                raise _HTTPErr(530)
            state3["posts"] += 1
            return _Resp(b"", "text/plain", 200)

        RL.urllib.request.urlopen = _dead
        orig_disc = RL._seedvc_discover
        RL._seedvc_discover = lambda port: []
        try:
            t0 = time.time()
            err = ""
            try:
                RL.convert_seedvc_wav(wav_out, {**preset, "convert_url": "https://dead-tunnel.example/convert"})
            except RL.BlendConvertError as e:
                err = str(e)
            el = time.time() - t0
            check("터널 다운 → POST 0회(큰 업로드 시도 없음) · 빠른 실패",
                  state3["posts"] == 0 and el < 5.0 and "연결 불가" in err,
                  f"posts={state3['posts']} elapsed={el:.1f}s err={err[:100]}")
        finally:
            RL._seedvc_discover = orig_disc
    finally:
        RL.urllib.request.urlopen = orig_open

    print()
    if FAILED:
        print(f"❌ FAIL — {len(FAILED)}건: {FAILED}")
        return 1
    print("✅ ALL PASS — Seed-VC(BLEND_VC_URL) 안전장치 단위 검사")
    return 0


if __name__ == "__main__":
    sys.exit(main())
