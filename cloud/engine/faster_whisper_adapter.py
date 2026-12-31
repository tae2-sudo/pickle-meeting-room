#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""faster_whisper_adapter.py — 클라우드 백업용 faster-whisper 전사 어댑터 (2026-12-30 · 트랙2 D4 / P18)

통합 마스터 대패치 D4: Groq 429·장애 시 **클라우드 러너**에서 `faster-whisper`(CTranslate2 · CPU int8)
로 전사 대체 → `POSTCHECK_BACKEND=faster-whisper` 옵션.

  · **태블릿에는 설치하지 않는다**(용량 · Termux). 설치된 환경(클라우드 러너)에서만 동작.
  · 선택적 import — 패키지가 없으면 `available() == False`, `transcribe()` 는 설치 안내가 담긴
    RuntimeError 를 낸다.
  · longform_qc.transcribe_chunk(backend="faster-whisper") 가 이 모듈의 `transcribe()` 를 부른다.

설치(클라우드 러너 전용 · 공개 저장소에서는 캐시 워크플로 사용):
    pip install faster-whisper==1.0.3

환경변수
    FASTER_WHISPER_MODEL   모델 크기/경로 (기본 "small") — "medium" 은 CPU 에서 2배 느림
    FASTER_WHISPER_DEVICE  기본 "cpu"
    FASTER_WHISPER_COMPUTE 기본 "int8"
    FASTER_WHISPER_MODEL_DIR 모델 다운로드 캐시 폴더 (러너 캐시에 넣으면 재사용)

연동 가이드(POSTCHECK_BACKEND=faster-whisper):
  1) 클라우드 워크플로에서 `POSTCHECK_BACKEND: faster-whisper` 환경변수 설정(또는 job JSON
     `"postcheck_backend": "faster-whisper"`).
  2) longform_qc.py(2.9.0) 의 `transcribe_chunk()` 가 같은 폴더의 `faster_whisper_adapter` 를
     import 해 16k WAV 청크를 전사한다 → segm ents 그대로 돌려주므로 문장·숫자 대조 로직 동일.
  3) 태블릿에서는 이 백엔드를 쓰지 않는다 — 미설치면 RuntimeError → auto 로 돌리면 다음 백엔드.

검증
  ① 60컷 샘플 전사 vs Groq 결과 대조 ② 클라우드 1회 실행 시간 < 60s ③ 숫자 오탐률
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

VERSION = "1.0.0"

DEFAULT_MODEL = "small"
DEFAULT_DEVICE = "cpu"
DEFAULT_COMPUTE = "int8"

_MODELS: dict = {}


def _env(name: str, default: str) -> str:
    return str(os.environ.get(name, "") or default).strip()


def available() -> bool:
    """faster_whisper 패키지가 이 환경에 설치돼 있는가."""
    try:
        import faster_whisper  # type: ignore  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def postcheck_backend_guide() -> str:
    return (
        "POSTCHECK_BACKEND=faster-whisper 연동 가이드\n"
        "  1) (클라우드 러너에서만) pip install faster-whisper==1.0.3\n"
        "  2) 환경변수 POSTCHECK_BACKEND=faster-whisper 또는 job JSON postcheck_backend=\"faster-whisper\"\n"
        "  3) longform_qc.py 2.9.0+ → transcribe_chunk(backend='faster-whisper') 가 이 어댑터를 호출\n"
        "  4) 태블릿에는 설치 금지 — 없으면 auto 는 Groq/Gemini 로 계속, 명시 시 RuntimeError\n"
        "  선택 환경변수: FASTER_WHISPER_MODEL=small|medium · FASTER_WHISPER_COMPUTE=int8 · FASTER_WHISPER_MODEL_DIR"
    )


def _get_model(model_size: str, device: str, compute_type: str, model_dir: str | None):
    key = (model_size, device, compute_type, model_dir or "")
    if key in _MODELS:
        return _MODELS[key]
    from faster_whisper import WhisperModel  # type: ignore
    kw = {"device": device, "compute_type": compute_type}
    if model_dir:
        kw["download_root"] = model_dir
    model = WhisperModel(model_size, **kw)
    _MODELS[key] = model
    return model


def transcribe(audio_path: str, lang: str = "ko", model_size: str | None = None,
               device: str | None = None, compute_type: str | None = None,
               model_dir: str | None = None, beam_size: int = 1,
               vad_filter: bool = False, word_timestamps: bool = False) -> dict:
    """16k WAV(청크) → {"text","segments":[{start,end,text}], "_backend"} (Groq/Gemini 와 같은 모양)."""
    if not available():
        raise RuntimeError(
            "faster-whisper 미설치 — 클라우드 러너에서 `pip install faster-whisper` 후 사용하세요. "
            "(태블릿 설치 금지 · POSTCHECK_BACKEND=auto 이면 Groq/Gemini 로 폴백)")
    p = Path(audio_path).expanduser()
    if not p.exists():
        raise FileNotFoundError(str(p))
    ms = model_size or _env("FASTER_WHISPER_MODEL", DEFAULT_MODEL)
    dev = device or _env("FASTER_WHISPER_DEVICE", DEFAULT_DEVICE)
    ct = compute_type or _env("FASTER_WHISPER_COMPUTE", DEFAULT_COMPUTE)
    md = model_dir if model_dir is not None else (_env("FASTER_WHISPER_MODEL_DIR", "") or None)
    t0 = time.time()
    model = _get_model(ms, dev, ct, md)
    lang_arg = lang if lang in ("ko", "ja", "en") else None
    segs_iter, info = model.transcribe(str(p), language=lang_arg, beam_size=int(beam_size),
                                       vad_filter=bool(vad_filter), word_timestamps=bool(word_timestamps))
    segments = []
    texts = []
    for s in segs_iter:
        txt = str(getattr(s, "text", "") or "").strip()
        st = float(getattr(s, "start", 0.0) or 0.0)
        en = float(getattr(s, "end", 0.0) or 0.0)
        if txt:
            segments.append({"start": st, "end": en, "text": txt})
            texts.append(txt)
    text = " ".join(texts).strip()
    if not text:
        try:
            text = str(getattr(info, "text", "") or "").strip()
        except Exception:  # noqa: BLE001
            text = ""
    return {"text": text, "segments": segments, "_backend": f"faster-whisper:{ms}",
            "_elapsed_s": round(time.time() - t0, 2),
            "_language": getattr(info, "language", lang_arg)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=f"faster_whisper_adapter v{VERSION} — 클라우드 백업 ASR")
    ap.add_argument("--audio", help="16k WAV(청크) 경로")
    ap.add_argument("--lang", default="ko")
    ap.add_argument("--model", default=None, help="small|medium|경로 (기본 small)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true", help="설치 여부만 확인")
    ap.add_argument("--guide", action="store_true", help="연동 가이드 출력")
    a = ap.parse_args(argv)
    if a.guide:
        print(postcheck_backend_guide())
        return 0
    if a.check or not a.audio:
        info = {"available": available(), "version": VERSION,
                "model": _env("FASTER_WHISPER_MODEL", DEFAULT_MODEL),
                "backend_hint": "POSTCHECK_BACKEND=faster-whisper"}
        print(json.dumps(info, ensure_ascii=False, indent=2) if a.json else
              f"faster_whisper_adapter v{VERSION} · available={info['available']} · model={info['model']}")
        return 0 if info["available"] or a.check else 2
    try:
        res = transcribe(a.audio, lang=a.lang, model_size=a.model)
    except Exception as e:  # noqa: BLE001
        print(f"faster-whisper 전사 실패: {type(e).__name__}: {e}", file=sys.stderr)
        return 3
    print(json.dumps(res, ensure_ascii=False, indent=2) if a.json else res["text"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
