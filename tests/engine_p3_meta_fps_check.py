#!/usr/bin/env python3
"""3차 마감 패치 (메타 파이프·fps 24 통일) 단위 검사 — 2026-12-23.

실행: python3 tests/engine_p3_meta_fps_check.py   (네트워크 없음)
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_cands = [HERE.parent / "render", HERE.parent, HERE.parent.parent, HERE]
_eng = next((c for c in _cands if (c / "render_longform.py").exists()), None)
_srv = next((c for c in _cands if (c / "tablet_render_server.py").exists()), None)
if _eng is None or _srv is None:
    raise SystemExit(f"엔진 파일을 찾지 못했습니다(eng={_eng}, srv={_srv})")
for _r in (_eng, _srv):
    if str(_r) not in sys.path:
        sys.path.insert(0, str(_r))

import tablet_render_server as S  # noqa: E402
import render_longform as RL  # noqa: E402
import longform_qc as QC  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


def main() -> int:
    base_scene = {"text": "가나다라마바사아자차카타파하.", "seconds": 3.0}
    body = {
        "channel": "jp", "tts_preset": "xgoback_main", "title": "메타 시험",
        "scenes": [
            {"id": "S01", **base_scene, "location": "pc_bang", "location_id": "pc_bang",
             "bg_group": "pc_bang", "bg_original": "bg_a.png", "bg_source": "bg_a.png",
             "age": 52, "gender": "male", "role": "주인공", "voice": "Algenib",
             "tts_preset": "xgoback_main"},
            {"id": "S02", **base_scene}, {"id": "S03", **base_scene}, {"id": "S04", **base_scene},
        ],
        "cast": {"boss": {"age": 52, "gender": "male", "voice": "Algenib"}},
        "speakers": {"hero": {"age": 44, "gender": "male"}},
        "hero_profile": {"age": 44, "gender": "male"},
        "hero_image": "hero.png",
    }
    j = S.build_longform_job(body)
    s0 = (j.get("scenes") or [{}])[0]
    check("서버 → job 장면 location/location_id/bg_group 보존",
          s0.get("location") == "pc_bang" and s0.get("location_id") == "pc_bang"
          and s0.get("bg_group") == "pc_bang", str({k: s0.get(k) for k in ("location", "location_id", "bg_group")}))
    check("서버 → job 장면 bg_original/bg_source 보존",
          s0.get("bg_original") == "bg_a.png" and s0.get("bg_source") == "bg_a.png")
    check("서버 → job 장면 age/gender/role/voice/tts_preset 보존",
          s0.get("age") == 52 and s0.get("gender") == "male" and s0.get("role") == "주인공"
          and s0.get("voice") == "Algenib" and s0.get("tts_preset") == "xgoback_main",
          str({k: s0.get(k) for k in ("age", "gender", "role", "voice", "tts_preset")}))
    check("서버 → job 최상위 cast/speakers/hero_profile/hero_image 보존",
          (j.get("cast") or {}).get("boss", {}).get("age") == 52
          and (j.get("speakers") or {}).get("hero", {}).get("age") == 44
          and (j.get("hero_profile") or {}).get("age") == 44
          and j.get("hero_image") == "hero.png")

    check("롱폼 기본 fps=24 (서버 build_longform_job · fps 미지정)", j.get("fps") == 24, str(j.get("fps")))
    j20 = S.build_longform_job({**body, "fps": 20})
    check("명시 fps 20 은 그대로 존중(기존 잡 호환)", j20.get("fps") == 20, str(j20.get("fps")))
    check("render_longform DEFAULT_FPS=24 · XGOBACK_PRESET fps=24",
          RL.DEFAULT_FPS == 24 and RL.XGOBACK_PRESET.get("fps") == 24,
          f"DEFAULT_FPS={RL.DEFAULT_FPS} preset={RL.XGOBACK_PRESET.get('fps')}")

    # QC: check_background_reuse / check_voice_age_match 가 서버 경로 job 으로도 동작하는지
    bg = QC.check_background_reuse(j)
    va = QC.check_voice_age_match(j)
    check("서버 경로 job → 배경 재사용 검사가 location 라벨을 인식",
          bg.get("locations", 0) >= 1, f"locations={bg.get('locations')}")
    check("서버 경로 job → 나이↔목소리 검사가 cast/speaker 메타를 인식",
          va.get("checked", 0) >= 1, f"checked={va.get('checked')} status={va.get('status')}")

    # 메타 커버리지 INFO: 비어 있는 잡에서만 남는다
    j_empty = S.build_longform_job({"channel": "jp", "title": "班上", "scenes": [
        {"id": f"S{i:02d}", **base_scene} for i in range(1, 5)]})
    mc = QC.check_meta_coverage(j_empty)
    check("메타 빈 다장면 잡 → check_meta_coverage INFO 2건(차단 아님)",
          mc["status"] == "INFO" and {x["field"] for x in mc["items"]} == {"location", "age/gender"},
          str([x["field"] for x in mc["items"]]))
    check("메타 채운 잡 → check_meta_coverage PASS(items 없음)",
          QC.check_meta_coverage(j)["status"] == "PASS")

    print()
    if FAILED:
        print(f"❌ FAIL — {len(FAILED)}건: {FAILED}")
        return 1
    print("✅ ALL PASS — 메타 파이프·fps 24 통일 단위 검사")
    return 0


if __name__ == "__main__":
    sys.exit(main())
