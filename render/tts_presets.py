#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""『엑스의 고백』·『케이스 404』 확정 TTS 프리셋 (2026-12-12 태쁘님 확정).

확정 사양
  케이스 404 메인      : gemini-2.5-flash-preview-tts · Rasalgethi · tts_styles/case404_rasalgethi.txt
                        · tighten 0.55초 · atempo 1.15 (2026-12-24 확정 · 2026-12-21 추가 · EP01 v4 와 같은 STYLE 지침 · 연기 지시 tts_styles/longform_emotion_chunks.md)

  2026-12-23 3차 마감 — gemini-3.8-flash-tts 는 part별 speech_metadata.style 로 지시문을 보낸다(render_shorts 자동).
  blend_baeksutal 은 톤 변화 확인 전까지 2.5 유지(model_keep_reason 참고).
  2026-12-24 — blend_baeksutal_38(별칭 blend38) 추가: 기존 blend_baeksutal(2.5 · 그대로 유지)과 별개로
  모델만 gemini-3.8-flash-tts 로 올린 Puck 음색 시험 프리셋. 연기 지시는 speech_metadata.style 분리
  전송(text 는 한국어 대본만) · Puck 단독 Seed-VC 변환 동일 · BGM 기본 꺼짐(bgm_default=none).
  메인(기본 내레이션) : gemini-3.8-flash-tts · Algenib · tts_styles/xgoback_algenib_haera.txt
                        (= work-tts/gaksital/style_C3.txt) · 무음 0.55초 상한(tighten) · atempo 1.25
  세이브(보조/백업)   : gemini-3.8-flash-tts · Fenrir · tts_styles/fenrir_haera_save.txt
                        (같은 style_C3) · tighten 0.55초 · atempo 1.25

쓰는 법
  render_longform.py job 에 `"tts_preset": "xgoback_main"`(기본) 또는 `"xgoback_save"` 를 넣는다.
  - `"save"`/`"main"`/`"Algenib"`/`"Fenrir"` 같은 짧은 이름도 받는다.
  - job 에 tts_preset 이 없어도 preset 이 xgoback 이거나 채널이 jp/xgoback 이면 메인 프리셋을 쓴다.

  python3 tts_presets.py list          # 프리셋 목록
  python3 tts_presets.py show xgoback_main
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
PRESET_FILE = HERE / "tts_presets.json"
DEFAULT_PRESET = "xgoback_main"
STYLE_DIR = HERE / "tts_styles"

# 짧은 이름·오타 별칭 — 사용자·다른 비서가 부르기 쉽게
ALIASES = {
    "main": "xgoback_main",
    "기본": "xgoback_main",
    "메인": "xgoback_main",
    "algenib": "xgoback_main",
    "haera": "xgoback_main",
    "save": "xgoback_save",
    "세이브": "xgoback_save",
    "백업": "xgoback_save",
    "fenrir": "xgoback_save",
    "펜리르": "xgoback_save",
    "펜리어": "xgoback_save",
    # 2026-12-21 태희님 최종 확정: 목소리 Puck · 백수탈식 연기 톤 · Puck 단독 Seed-VC 변환 (기존 백수탈 2 : Puck 1 블렌드 폐기)
    "blend": "blend_baeksutal",
    "블렌드": "blend_baeksutal",
    "블렌드음색": "blend_baeksutal",
    "백수탈": "blend_baeksutal",
    "baeksutal": "blend_baeksutal",
    # 2026-12-24 — blend_baeksutal_38(별칭 blend38): 3.8-flash-tts Puck 변형. 기존 blend_baeksutal(2.5)은 그대로.
    "blend38": "blend_baeksutal_38",
    "블렌드38": "blend_baeksutal_38",
    "백수탈38": "blend_baeksutal_38",
    "baeksutal38": "blend_baeksutal_38",
    # 2026-12-21 케이스 404(@case404kr) — 미스터리·미제사건 실화 다큐 롱폼 대표 목소리 Rasalgethi
    "case404": "case404_main",
    "c404": "case404_main",
    "케이스404": "case404_main",
    "케이스 404": "case404_main",
    "케이스사공사": "case404_main",
    "rasalgethi": "case404_main",
}

# 프리셋 파일이 없어도 엔진이 도는 기본값(파일 값과 같다)
FALLBACK = {
    "xgoback_main": {
        "label": "엑스의 고백 메인",
        "engine": "gemini",
        "model": "gemini-3.8-flash-tts",
        "voice": "Algenib",
        "style_file": "tts_styles/xgoback_algenib_haera.txt",
        "atempo": 1.25,
        "tighten_max_s": 0.55,
        "tighten_db": -42,
        "batch": True,
        "batch_max_chars": 1200,
    },
    "xgoback_save": {
        "label": "엑스의 고백 세이브",
        "engine": "gemini",
        "model": "gemini-3.8-flash-tts",
        "voice": "Fenrir",
        "style_file": "tts_styles/fenrir_haera_save.txt",
        "atempo": 1.25,
        "tighten_max_s": 0.55,
        "tighten_db": -42,
        "batch": True,
        "batch_max_chars": 1200,
    },
    "blend_baeksutal": {
        "label": "블렌드 음색 (목소리 Puck · 백수탈식 연기 톤 · Puck 단독 Seed-VC 변환)",
        "engine": "gemini",
        "model": "gemini-2.5-flash-preview-tts",
        "voice": "Puck",
        "temperature": 1.0,
        "style_file": "tts_styles/puck_baeksutal_act.txt",
        "atempo": 1.0,
        "tighten_max_s": 0.55,
        "tighten_db": -42,
        "batch": True,
        "batch_max_chars": 200000,
        "postprocess": "seedvc",
        "convert_url": "",
        "convert_port": 7861,
        "convert_timeout_s": 900,
        "convert_retries": 2,          # 2026-12-23 v1.9.8 — 일시 오류 재시도 횟수(후보당)
        "convert_probe_timeout_s": 10,  # 2026-12-23 v1.9.8 — 업로드 전 생존 확인 타임아웃(초)
        "reference_voice": "Puck 단독 참고 음성 (PC web_server.py 기본값 · /convert 는 audio·token 만 받고 target 파라미터 없음)",
        "seedvc": {"diffusion_steps": 50, "f0_condition": True, "auto_f0_adjust": False},
    },
    "blend_baeksutal_38": {
        "label": "블렌드 음색 3.8 (목소리 Puck · gemini-3.8-flash-tts speech_metadata · 백수탈 연기 톤 · Puck 단독 Seed-VC 변환 · BGM 기본 꺼짐)",
        "engine": "gemini",
        "model": "gemini-3.8-flash-tts",
        "voice": "Puck",
        "temperature": 1.0,
        "style_file": "tts_styles/puck_baeksutal_act.txt",
        "style_delivery": "speech_metadata.style",
        "atempo": 1.0,
        "tighten_max_s": 0.55,
        "tighten_db": -42,
        "batch": True,
        "batch_max_chars": 200000,
        "postprocess": "seedvc",
        "convert_url": "",
        "convert_port": 7861,
        "convert_timeout_s": 900,
        "convert_retries": 2,
        "convert_probe_timeout_s": 10,
        "reference_voice": "Puck 단독 참고 음성 (PC web_server.py 기본값 · /convert 는 audio·token 만 받고 target 파라미터 없음)",
        "seedvc": {"diffusion_steps": 50, "f0_condition": True, "auto_f0_adjust": False},
        "bgm_default": "none",
        "base_preset": "blend_baeksutal",
    },
    "case404_main": {
        "label": "케이스 404 메인",
        "engine": "gemini",
        "model": "gemini-2.5-flash-preview-tts",
        "voice": "Rasalgethi",
        "style_file": "tts_styles/case404_rasalgethi.txt",
        "atempo": 1.15,
        "tighten_max_s": 0.55,
        "tighten_db": -42,
        "batch": True,
        "batch_max_chars": 1200,
    },
}

_CACHE: dict = {}


def _load_file(path: Optional[Path] = None) -> dict:
    p = Path(path) if path else PRESET_FILE
    if p in _CACHE:
        return _CACHE[p]
    data: dict = {}
    try:
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = dict(raw.get("presets") or {})
                if raw.get("default"):
                    data["__default__"] = {"name": str(raw["default"])}
    except Exception as e:  # noqa: BLE001 — 프리셋 파일이 깨져도 렌더는 계속
        print(f"[tts] tts_presets.json 해석 실패({type(e).__name__}) — 내장 기본값을 씁니다", file=sys.stderr)
    _CACHE[p] = data
    return data


def preset_names() -> list:
    names = list(_load_file().keys())
    names = [n for n in names if n != "__default__"]
    return names or list(FALLBACK)


def default_name() -> str:
    got = _load_file().get("__default__") or {}
    return str(got.get("name") or DEFAULT_PRESET)


def _style_text(rel_or_text: str) -> str:
    """style_file(엔진 기준 상대/절대경로) → 지시문 본문. 경로가 아니면 그대로 지시문으로 본다."""
    s = (rel_or_text or "").strip()
    if not s:
        return ""
    if "\n" in s or len(s) > 400:
        return s
    cands = [Path(s).expanduser()]
    if not Path(s).is_absolute():
        cands.append(HERE / s)
        cands.append(STYLE_DIR / Path(s).name)
    for c in cands:
        try:
            if c.exists() and c.is_file():
                return c.read_text(encoding="utf-8").strip()
        except Exception:  # noqa: BLE001
            continue
    return ""


def resolve(name: str) -> Optional[dict]:
    """이름 → 실제 합성 파라미터. 모르는 이름이면 None."""
    key = (name or "").strip()
    if not key:
        return None
    low = key.lower()
    if low not in {n.lower() for n in preset_names()} | set(FALLBACK) | set(ALIASES):
        return None
    name = ALIASES.get(low, key)
    data = _load_file().get(name) or FALLBACK.get(name)
    if not data:
        return None
    out = dict(FALLBACK.get(name, {}))
    out.update({k: v for k, v in data.items() if v is not None})
    out["name"] = name
    style_file = str(out.get("style_file") or "")
    out["style"] = _style_text(style_file)
    if style_file and not out["style"]:
        print(f"[tts] 경고: 스타일 파일이 없습니다 — {style_file} (지시문 없이 합성)", file=sys.stderr)
    try:
        out["atempo"] = float(out.get("atempo") or 1.0)
    except (TypeError, ValueError):
        out["atempo"] = 1.0
    for k, dflt in (("tighten_max_s", 0.55), ("tighten_db", -42), ("batch_max_chars", 1200)):
        try:
            out[k] = float(out.get(k) if out.get(k) is not None else dflt)
        except (TypeError, ValueError):
            out[k] = float(dflt)
    out["batch"] = bool(out.get("batch", True))
    out["engine"] = str(out.get("engine") or "gemini")
    out["voice"] = str(out.get("voice") or "Algenib")
    out["model"] = str(out.get("model") or "")
    if out.get("temperature") is not None:
        try:
            out["temperature"] = float(out["temperature"])
        except (TypeError, ValueError):
            out.pop("temperature", None)
    return out


def describe(name: str) -> str:
    p = resolve(name)
    if not p:
        return f"{name}: 없는 프리셋"
    style_len = len(p.get("style") or "")
    temp = f" temperature={p['temperature']:g}" if p.get("temperature") is not None else ""
    post = f" post={p['postprocess']}" if p.get("postprocess") else ""
    bgm = f" bgm_default={p['bgm_default']}" if p.get("bgm_default") else ""
    return (f"{p['name']:18s} {p.get('label', ''):16s} engine={p['engine']} model={p['model'] or 'default'} "
            f"voice={p['voice']}{temp} atempo={p['atempo']:.2f} tighten<={p['tighten_max_s']:.2f}s "
            f"style={p.get('style_file') or '-'}({style_len}자) batch={'on' if p['batch'] else 'off'}{post}{bgm}")


def main(argv: list) -> int:
    cmd = (argv[1] if len(argv) > 1 else "list").strip().lower()
    if cmd in ("list", "ls"):
        print(f"기본: {default_name()}")
        for n in preset_names():
            print(describe(n))
        return 0
    if cmd in ("show", "get"):
        if len(argv) < 3:
            print("usage: tts_presets.py show <name>")
            return 2
        p = resolve(argv[2])
        if not p:
            print(f"없는 프리셋: {argv[2]}")
            return 2
        print(json.dumps(p, ensure_ascii=False, indent=1))
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
