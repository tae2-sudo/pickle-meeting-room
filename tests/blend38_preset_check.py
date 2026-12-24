#!/usr/bin/env python3
"""blend_baeksutal_38 (별칭 blend38) 프리셋 단위 검사 (2026-12-24).

실행: python3 tests/blend38_preset_check.py   (외부 의존 없음 · 네트워크 호출 없음)
  · 별칭 blend38 → blend_baeksutal_38 · Puck + gemini-3.8-flash-tts · 백수탈 연기 스타일
  · 3.8 speech_metadata.style 분리(text 는 한국어 대본만) · 지시문 낭독 금지 경로
  · 기존 blend_baeksutal 은 2.5 그대로(불변) · 다른 프리셋 기본값 불변
  · BGM 기본 꺼짐(bgm_default=none) — 명시 트랙이 있을 때만 BGM 사용
  · tablet-bridge 롱폼 경로가 bgm 객체·tts_preset 을 넘기는지 정적 확인
"""
from __future__ import annotations

import json
import sys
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

import tts_presets as TP  # noqa: E402
import render_shorts as RS  # noqa: E402
import render_longform as RL  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


SCRIPT = ("무인 창업은 편하게 돈 버는 줄 알았습니다. 40대 중반에 퇴직금을 털어 창업했습니다. "
          "제가 선택한 아이템은 셀프빨래방이었습니다. 하지만 결과는 처참한 폐업이었습니다.")


def main() -> int:
    print("── ① 프리셋 해석 · 별칭 ──")
    p38 = TP.resolve("blend_baeksutal_38")
    pa = TP.resolve("blend38")
    check("blend_baeksutal_38 해석", bool(p38), str(p38 and p38.get("name")))
    check("별칭 blend38 → blend_baeksutal_38",
          bool(pa) and pa.get("name") == "blend_baeksutal_38", str(pa and pa.get("name")))
    check("한글 별칭 블렌드38 → blend_baeksutal_38",
          (TP.resolve("블렌드38") or {}).get("name") == "blend_baeksutal_38")
    check("모델 gemini-3.8-flash-tts · voice Puck",
          (p38 or {}).get("model") == "gemini-3.8-flash-tts" and (p38 or {}).get("voice") == "Puck",
          f"model={(p38 or {}).get('model')} voice={(p38 or {}).get('voice')}")
    check("백수탈 연기 스타일 파일 로드(비어 있지 않음)",
          "tired, resigned" in str((p38 or {}).get("style") or "")
          and (p38 or {}).get("style_file") == "tts_styles/puck_baeksutal_act.txt",
          f"{len(str((p38 or {}).get('style') or ''))}자")
    check("Seed-VC 변환(postprocess=seedvc · 50스텝 · f0_condition · auto_f0_adjust False)",
          (p38 or {}).get("postprocess") == "seedvc"
          and RL._seedvc_needed(p38) is True
          and (p38 or {}).get("seedvc") == {"diffusion_steps": 50, "f0_condition": True, "auto_f0_adjust": False})
    check("temperature 1.0 · atempo 1.0 · batch_max_chars 200000",
          (p38 or {}).get("temperature") == 1.0 and (p38 or {}).get("atempo") == 1.0
          and (p38 or {}).get("batch_max_chars") == 200000.0)
    check("bgm_default=none 선언", (p38 or {}).get("bgm_default") == "none")

    print("── ② 기존 blend_baeksutal(2.5) 불변 ──")
    pold = TP.resolve("blend_baeksutal")
    check("blend_baeksutal 모델은 gemini-2.5-flash-preview-tts 그대로",
          (pold or {}).get("model") == "gemini-2.5-flash-preview-tts", str((pold or {}).get("model")))
    check("blend_baeksutal voice Puck · temperature 1.0 · temp 유지",
          (pold or {}).get("voice") == "Puck" and (pold or {}).get("temperature") == 1.0)
    check("기존 별칭 blend · 백수탈 → blend_baeksutal 그대로",
          (TP.resolve("blend") or {}).get("name") == "blend_baeksutal"
          and (TP.resolve("백수탈") or {}).get("name") == "blend_baeksutal")
    check("blend_baeksutal 에 bgm_default 없음(기본 BGM 동작 불변)",
          not (pold or {}).get("bgm_default"))
    raw = json.loads((ROOT / "tts_presets.json").read_text(encoding="utf-8"))
    check("tts_presets.json 버전 1.4.0 · 다섯 프리셋",
          raw.get("version") == "1.4.0"
          and list(raw.get("presets", {}).keys()) ==
          ["xgoback_main", "xgoback_save", "blend_baeksutal", "blend_baeksutal_38", "case404_main"],
          f"{raw.get('version')} · {list(raw.get('presets', {}).keys())}")

    print("── ③ 3.8 speech_metadata.style 분리 (지시문 낭독 금지) ──")
    check("tts_api_tag(gemini-3.8-flash-tts) = speech_metadata_v1",
          RS.tts_api_tag("gemini-3.8-flash-tts") == "speech_metadata_v1")
    payload = RS.tts_build_payload(SCRIPT, p38.get("style") or "", p38.get("voice") or "", p38.get("model") or "",
                                   p38.get("temperature"))
    part = payload["contents"][0]["parts"][0]
    check("본문(text)은 한국어 대본만 — 스타일 지시문 미포함",
          part.get("text") == SCRIPT.strip() and "tired, resigned" not in part.get("text", ""))
    check("speech_metadata.style 에 연기 지시 분리",
          part.get("speech_metadata", {}).get("style") == p38.get("style"))
    check("systemInstruction 없음(3.8 400 방지) · voiceConfig.voice=Puck · temperature=1.0",
          "systemInstruction" not in payload
          and payload["generationConfig"]["speechConfig"]["voiceConfig"]["voice"] == "Puck"
          and payload["generationConfig"].get("temperature") == 1.0)
    p25 = RS.tts_build_payload(SCRIPT, pold.get("style") or "", "Puck", pold.get("model") or "",
                               pold.get("temperature"))
    check("2.5 기존 prompt 방식(스타일+대본 한 덩어리) 유지",
          "speech_metadata" not in p25["contents"][0]["parts"][0]
          and (p25["contents"][0]["parts"][0]["text"] or "").startswith((pold.get("style") or "").strip()[:40]))
    src = (ROOT / "render_longform.py").read_text(encoding="utf-8")
    check("render_longform 이 모델·스타일을 합성에 그대로 전달(model=sc_model/temperature=preset)",
          "model=sc_model or None" in src and "temperature=preset.get(\"temperature\")" in src)

    print("── ④ BGM 기본 꺼짐 (blend38 한정) ──")
    dflt = RL.DEFAULT_BGM
    check("blend38 · bgm 없음 → none", RL.resolve_bgm_track({}, p38) == "none",
          RL.resolve_bgm_track({}, p38))
    check("blend38 · 태블릿/웹 기본 트랙(decline_fade) → none",
          RL.resolve_bgm_track({"bgm": {"track": dflt, "volume": 0.11}}, p38) == "none")
    check("blend38 · bgm='auto' → none", RL.resolve_bgm_track({"bgm": "auto"}, p38) == "none")
    check("blend38 · bgm.track='' → none", RL.resolve_bgm_track({"bgm": {"track": ""}}, p38) == "none")
    check("blend38 · 명시한 다른 트랙은 존중",
          RL.resolve_bgm_track({"bgm": {"track": "ai_music_xgb_03_tension_crack"}}, p38)
          == "ai_music_xgb_03_tension_crack")
    check("blend38 · bgm 문자열 'none' → none", RL.resolve_bgm_track({"bgm": "none"}, p38) == "none")
    check("기존 blend_baeksutal 기본 BGM 불변 → DEFAULT_BGM",
          RL.resolve_bgm_track({}, pold) == dflt)
    check("xgoback_main 기본 BGM 불변 → DEFAULT_BGM",
          RL.resolve_bgm_track({}, TP.resolve("xgoback_main")) == dflt)
    check("프리셋 없음 기본 BGM 불변 → DEFAULT_BGM", RL.resolve_bgm_track({}, None) == dflt)

    print("── ⑤ 『엑스의 고백』 호환(아웃트로·QC 강제 인식) ──")
    check("is_xgoback_job(tts_preset=blend38) True",
          RL.is_xgoback_job({"tts_preset": "blend38"}) is True)
    check("XGOBACK_STYLE_TTS · XGOBACK_TTS_PRESETS 에 blend_baeksutal_38 포함",
          "blend_baeksutal_38" in RL.XGOBACK_STYLE_TTS and "blend_baeksutal_38" in RL.XGOBACK_TTS_PRESETS)
    check("blend_baeksutal_38 별칭 해석 후 resolve_outro 자동 대상(파일 있을 때)",
          RL.resolve_outro({"tts_preset": "blend_baeksutal_38", "channel": ""})[1].find("blend_baeksutal_38") >= 0)
    check("다른 채널(c404)에는 아웃트로 없음",
          RL.resolve_outro({"tts_preset": "blend_baeksutal_38", "channel": "c404"})[0] is None)

    print("── ⑥ tablet-bridge 롱폼 경로 정적 확인 ──")
    ts = (ROOT.parent / "supabase" / "functions" / "tablet-bridge" / "index.ts").read_text(encoding="utf-8")
    check("VERSION 1.3.1", 'const VERSION = "1.3.1";' in ts)
    check("롱폼 bgm 객체 통과 (isLongform)",
          "isLongform" in ts and "typeof body.bgm === \"object\"" in ts)
    check("롱폼 tts_preset 최상위 전달(≤40자)", "payload.tts_preset = String(body.tts_preset).slice(0, 40)" in ts)

    print()
    if FAILED:
        print(f"❌ {len(FAILED)}건 실패: {', '.join(FAILED)}")
        return 1
    print("✅ blend38_preset_check ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
