#!/usr/bin/env python3
"""TTS 스타일 누수 가드·3.8 speech_metadata 단위 검사 (2026-12-23 3차 마감 패치).

실행: python3 tests/tts_leak_guard_check.py   (외부 의존 없음 · 네트워크 호출 없음)
  · 실제 API/Whisper 동작은 태블릿 실환경에서 확인한다(3.8 speech_metadata 39.90s·누수 0 / 구방식 95.24s 누수).
"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = None
for _cand in (HERE.parent / "render", HERE.parent, HERE):
    if (_cand / "render_shorts.py").exists():
        ROOT = _cand
        break
if ROOT is None:
    raise SystemExit("render_shorts.py 를 찾지 못했습니다")
sys.path.insert(0, str(ROOT))

import render_shorts as RS  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


def _wav_bytes(seconds: float = 0.2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * int(24000 * seconds))
    return buf.getvalue()


class _FakeResp:
    status = 200
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload: dict):
        self._b = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _audio_payload(wav_bytes: bytes) -> dict:
    return {"candidates": [{"content": {"parts": [
        {"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav_bytes).decode()}}]}}]}


SCRIPT = ("무인 창업은 편하게 돈 버는 줄 알았습니다. 40대 중반에 퇴직금을 털어 창업했습니다. "
          "제가 선택한 아이템은 셀프빨래방이었습니다. 사람 스트레스 안 받고 싶었기 때문입니다. "
          "하지만 결과는 처참한 폐업이었습니다. 저를 무너뜨린 건 세탁기 수리비 폭탄입니다.")
STYLE = "Low male voice, tired and self-mocking, slow and heavy, Seoul Korean. Never excited."


def main() -> int:
    print("── ① 모델 세대별 스타일 전달 방식 (3.8 speech_metadata / 2.5 prompt) ──")
    check("gemini-3.8-flash-tts → speech_metadata 스키마",
          RS.tts_model_uses_speech_metadata("gemini-3.8-flash-tts") is True)
    check("gemini-2.5-flash-preview-tts → 기존 prompt 스키마",
          RS.tts_model_uses_speech_metadata("gemini-2.5-flash-preview-tts") is False)
    check("캐시 API 태그 분리(3.8=speech_metadata_v1 · 2.5=prompt_v1)",
          RS.tts_api_tag("gemini-3.8-flash-tts") == "speech_metadata_v1"
          and RS.tts_api_tag("gemini-2.5-flash-preview-tts") == "prompt_v1"
          and RS.tts_api_tag(None) == RS.tts_api_tag(RS.TTS_MODEL))
    check("기본 TTS_MODEL = gemini-3.8-flash-tts (2026-12-23 전환)",
          RS.TTS_MODEL == "gemini-3.8-flash-tts", RS.TTS_MODEL)

    p38 = RS.tts_build_payload(SCRIPT, STYLE, "Algenib", "gemini-3.8-flash-tts")
    part = p38["contents"][0]["parts"][0]
    gc = p38["generationConfig"]
    check("3.8 payload — text 는 대본만(스타일 미포함)",
          part["text"] == SCRIPT.strip() and STYLE not in part["text"])
    check("3.8 payload — speech_metadata.style 에 지시문 분리",
          part.get("speech_metadata", {}).get("style") == STYLE)
    check("3.8 payload — voiceConfig.voice · temperature/systemInstruction 없음",
          gc["speechConfig"]["voiceConfig"]["voice"] == "Algenib"
          and "temperature" not in gc and "systemInstruction" not in p38)

    p25 = RS.tts_build_payload(SCRIPT, STYLE, "Algenib", "gemini-2.5-flash-preview-tts")
    part25 = p25["contents"][0]["parts"][0]
    check("2.5 payload — 기존 prompt 방식(style + 대본 한 덩어리) 유지",
          part25["text"] == f"{STYLE}\n\n{SCRIPT.strip()}"
          and p25["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Algenib")

    check("역전사 언어는 채널이 아니라 대본 문자로 — channel=jp 한국어 대본 → ko",
          RS.tts_guard_lang(SCRIPT, "jp") == "ko"
          and RS.tts_guard_lang("元カノの正体は、実は大手企業でした。", "jp") == "ja"
          and RS.tts_guard_lang(SCRIPT, "kr") == "ko")

    print("── ② 대본↔전사 누수 지표 (char_precision · len_ratio) ──")
    clean = SCRIPT
    leaked = (STYLE + " " + STYLE + " " + SCRIPT)   # 지시문을 낭독한 전사(스타일 문장이 대본보다 길게 앞에 붙음)
    mc = RS.tts_leak_metrics(clean, SCRIPT)
    ml = RS.tts_leak_metrics(leaked, SCRIPT)
    check("정상 전사 → char_precision 1.0 · len_ratio 1.0",
          mc["char_precision"] >= 0.99 and abs(mc["len_ratio"] - 1.0) < 0.01, str(mc))
    check("지시문 누수 전사 → char_precision < 0.75 · len_ratio > 1.35",
          ml["char_precision"] < 0.75 and ml["len_ratio"] > 1.35, str(ml))

    print("── ③ tts_leak_guard 판정 (길이 이상치 → Whisper 확인) ──")
    tmpd = Path(tempfile.mkdtemp(prefix="tts_guard_"))
    wav = tmpd / "a.wav"
    wav.write_bytes(_wav_bytes(0.2))
    exp = RS.tts_expected_seconds(SCRIPT, "jp")
    g_norm = RS.tts_leak_guard(wav, SCRIPT, "jp", dur=exp, model="gemini-3.8-flash-tts", style=STYLE)
    check("길이 정상 → ok (Whisper 호출 안 함)", g_norm["status"] == "ok" and not g_norm["checked"], str(g_norm["reason"]))
    g_short = RS.tts_leak_guard(wav, "짧다.", "kr", dur=5.0)
    check("12자 미만 대본 → skipped", g_short["status"] == "skipped")

    orig_asr = RS._tts_guard_asr
    try:
        RS._tts_guard_asr = lambda p, lang="ko": {"text": (STYLE + " " + SCRIPT), "backend": "fake:leak"}
        g_leak = RS.tts_leak_guard(wav, SCRIPT, "jp", dur=exp * 3, model="gemini-3.8-flash-tts", style=STYLE)
        check("길이 이상치 + 지시문 전사 → leak",
              g_leak["status"] == "leak" and g_leak["checked"] and g_leak["backend"] == "fake:leak",
              g_leak["reason"])
        RS._tts_guard_asr = lambda p, lang="ko": {"text": SCRIPT, "backend": "fake:ok"}
        g_slow_ok = RS.tts_leak_guard(wav, SCRIPT, "jp", dur=exp * 3, model="gemini-3.8-flash-tts", style=STYLE)
        check("길이 이상치지만 전사가 대본만 → ok",
              g_slow_ok["status"] == "ok" and g_slow_ok["checked"], g_slow_ok["reason"])
        RS._tts_guard_asr = lambda p, lang="ko": {"text": "", "backend": "unavailable:test"}
        g_unv = RS.tts_leak_guard(wav, SCRIPT, "jp", dur=exp * 3, model="gemini-3.8-flash-tts", style=STYLE)
        check("길이 이상치 + 역전사 불가 → unverified(조용히 통과 아님)",
              g_unv["status"] == "unverified", g_unv["reason"])

        print("── ④ synthesize_tts 재시도 시퀀스 (누수 → 스타일 제거 재시도 → 채택) ──")
        calls = []

        def _fake_urlopen(req, timeout=0):
            calls.append({"url": req.full_url, "body": json.loads(req.data.decode("utf-8"))})
            return _FakeResp(_audio_payload(_wav_bytes(0.2)))

        orig_open = RS.urllib.request.urlopen
        orig_wavsec = RS._tts_wav_seconds
        orig_key = os.environ.get("GEMINI_TTS_KEY")
        try:
            os.environ["GEMINI_TTS_KEY"] = "test-key"
            RS.urllib.request.urlopen = _fake_urlopen
            durs = iter([exp * 4, exp])            # 1회차는 길이 이상치, 재시도 결과는 정상 길이

            def _fake_wavsec(_p):
                try:
                    return next(durs)
                except StopIteration:
                    return exp

            RS._tts_wav_seconds = _fake_wavsec
            RS._tts_guard_asr = lambda p, lang="ko": {"text": (STYLE + " " + SCRIPT), "backend": "fake:leak"}
            RS.TTS_GUARD_EVENTS.clear()
            out = tmpd / "retry.wav"
            used = RS.synthesize_tts(SCRIPT, "Algenib", "jp", out, trim=False, style=STYLE,
                                     model="gemini-3.8-flash-tts")
            check("누수 감지 → 스타일 제거로 자동 재시도 후 성공(used=gemini)",
                  used == "gemini" and len(calls) == 2, f"calls={len(calls)}")
            if len(calls) >= 2:
                b0 = calls[0]["body"]["contents"][0]["parts"][0]
                b1 = calls[1]["body"]["contents"][0]["parts"][0]
                check("1회차 요청은 3.8 speech_metadata 방식",
                      "gemini-3.8-flash-tts" in calls[0]["url"]
                      and b0.get("speech_metadata", {}).get("style") == STYLE)
                check("재시도 요청은 스타일 제거(speech_metadata 없음 · text 는 대본만)",
                      "speech_metadata" not in b1 and STYLE not in b1["text"]
                      and b1["text"].startswith("무인 창업은") and len(b1["text"]) <= len(SCRIPT) + 5,
                      b1["text"][:40])
            check("가드 기록에 primary=leak · style_removed=ok",
                  [e.get("status") for e in RS.TTS_GUARD_EVENTS][:2] == ["leak", "ok"],
                  str([e.get("status") for e in RS.TTS_GUARD_EVENTS]))

            print("── ⑤ 계속 누수면 재시도(2.5 폴백) 후 HARD FAIL ──")
            calls.clear()
            RS._tts_wav_seconds = lambda _p: exp * 4          # 항상 길이 이상치
            RS._tts_guard_asr = lambda p, lang="ko": {"text": (STYLE + " " + SCRIPT), "backend": "fake:leak"}
            RS.TTS_GUARD_EVENTS.clear()
            hard_failed = ""
            try:
                RS.synthesize_tts(SCRIPT, "Algenib", "jp", tmpd / "hf.wav", trim=False, style=STYLE,
                                  model="gemini-3.8-flash-tts")
            except RuntimeError as e:
                hard_failed = str(e)
            check("모든 재시도 실패 → TTS_STYLE_LEAK RuntimeError(HARD FAIL)",
                  RS.TTS_LEAK_HARD_FAIL in hard_failed, hard_failed[:120])
            check("재시도 순서: 3.8 기본 → 3.8 스타일 제거 → 2.5 폴백(3회 요청)",
                  len(calls) == 3 and "gemini-3.8-flash-tts" in calls[0]["url"]
                  and "gemini-2.5-flash-preview-tts" in calls[2]["url"]
                  and STYLE in calls[2]["body"]["contents"][0]["parts"][0]["text"],
                  f"calls={len(calls)}")
        finally:
            RS.urllib.request.urlopen = orig_open
            RS._tts_wav_seconds = orig_wavsec
            RS._tts_guard_asr = orig_asr
            if orig_key is None:
                os.environ.pop("GEMINI_TTS_KEY", None)
            else:
                os.environ["GEMINI_TTS_KEY"] = orig_key
    finally:
        RS._tts_guard_asr = orig_asr

    print()
    if FAILED:
        print(f"❌ FAIL — {len(FAILED)}건: {FAILED}")
        return 1
    print("✅ ALL PASS — TTS 누수 가드·3.8 speech_metadata 단위 검사")
    return 0


if __name__ == "__main__":
    sys.exit(main())
