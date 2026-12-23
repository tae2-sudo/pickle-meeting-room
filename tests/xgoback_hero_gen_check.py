#!/usr/bin/env python3
"""xgoback_hero_gen 단위 검사 — 주인공 프로필·프롬프트·컷아웃·게이트 적용 (2026-12-23 2차 패치).

실행: python3 tests/xgoback_hero_gen_check.py   (외부 의존 없음 · 네트워크 호출 없음)
  · Gemini 비전 화풍 검수(실호출)는 태블릿에서 `xgoback_hero_gen.py check --candidate …` 로 확인한다.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "render"
sys.path.insert(0, str(ROOT))

import xgoback_hero_gen as H  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


def main() -> int:
    # ① 프로필 정규화 — 캐릭터 스펙의 age/gender/hair/outfit/job
    job = {"title": "t", "character": {"preset": "p", "age": 32, "gender": "male",
                                        "hair": "two-block undercut", "outfit": "navy varsity jacket",
                                        "job": "delivery rider"}}
    prof = H.hero_profile(job)
    check("프로필 age/gender/hair/outfit/job 추출",
          prof["age"] == 32 and prof["gender"] == "male" and prof["hair"].startswith("two-block")
          and prof["outfit"].startswith("navy") and prof["job"] == "delivery rider", str(prof))
    check("hero_gen_enabled — 캐릭터 메타 있음 → True", H.hero_gen_enabled(job) is True)
    j_none = {"title": "t", "character": {"preset": "nr_store", "scale": 0.62}}
    check("hero_gen_enabled — 메타 없음 → False(기존 렌더 그대로)", H.hero_gen_enabled(j_none) is False)
    check("hero_gen:false 명시 → False", H.hero_gen_enabled({**job, "hero_gen": False}) is False)

    # ② 나이 표기 — '52' / '50s' / '50대'
    p2 = H.hero_profile({"hero_profile": {"age": "50s", "gender": "남", "hair": "grey crew cut",
                                          "outfit": "navy vest", "job": "security guard"}})
    check("'50s'·'남' 정규화", p2["age"] == 50 and p2["gender"] == "male", str(p2))
    p3 = H.hero_profile({"hero_profile": {"age": "40대", "gender": "여"}})
    check("'40대'·'여' 정규화", p3["age"] == 40 and p3["gender"] == "female", str(p3))

    # ③ 프롬프트 — 20~30대 이마 주름 0줄 / 40~60대 연령별 주름 / 피드백 보강
    pr32 = H.build_hero_prompt({**prof, "age": 32})
    check("32세 프롬프트 — ZERO forehead wrinkle", "ZERO forehead wrinkle" in pr32 and "32-year-old" in pr32)
    check("32세 프롬프트 — 워잭 문법(굵은 선·귀 안쪽 0·순백)",
          "BLANK WHITE EAR" in pr32 and "#FFFFFF" in pr32 and "MS-Paint" in pr32)
    pr52 = H.build_hero_prompt({"age": 52, "gender": "male", "hair": "grey crew cut", "outfit": "vest"})
    check("52세 프롬프트 — 깊은 이마 주름·새치", "deep chunky" in pr52 and "grey" in pr52)
    check("52세 프롬프트 — ZERO forehead 문구 없음", "ZERO forehead wrinkle" not in pr52)
    prf = H.build_hero_prompt({"age": 32, "gender": "male"}, feedback=["EYES_ANIME", "fix the eyes"])
    check("피드백 보강 — 위반 사유가 프롬프트에 들어감", "REJECTED for: EYES_ANIME" in prf)

    # ④ 컷아웃 — 연회색 배경 → RGBA 투명 (PIL 전용)
    try:
        from PIL import Image, ImageDraw
        tmp = Path(tempfile.mkdtemp(prefix="hero_cut_"))
        im = Image.new("RGB", (432, 576), (229, 233, 236))
        d = ImageDraw.Draw(im)
        d.ellipse((90, 60, 340, 400), fill=(255, 255, 255), outline=(0, 0, 0), width=8)
        src = tmp / "raw.png"
        im.save(src)
        dst = tmp / "cut.png"
        ok = H.cutout_hero_rgba(src, dst)
        check("컷아웃 성공 + RGBA 864×1152", ok and Image.open(dst).mode == "RGBA"
              and Image.open(dst).size == (864, 1152), str(Image.open(dst).size))
        cim = Image.open(dst)
        a = cim.getchannel("A")
        check("배경 투명 · 가운데(피부) 불투명", a.getpixel((432, 400)) > 200 and a.getpixel((6, 6)) == 0,
              f"center={a.getpixel((432, 400))} corner={a.getpixel((6, 6))}")
    except Exception as e:  # noqa: BLE001
        check("컷아웃 테스트 실행", False, f"{type(e).__name__}: {e}")

    # ⑤ job 반영 — 표정 프레임 없이 base 1장만, 배치값 유지
    rep = {"hero_image": "/tmp/hero_gen/hero.png", "hero_char_id": "default"}
    jj = {"character": {"preset": "old_preset", "scale": 0.62, "side": "right", "bottom_ratio": 1.02},
          "characters": {"other": {"preset": "x"}}}
    out = H.apply_hero_to_job(jj, rep)
    ch = out["character"]
    check("apply_hero_to_job — frames={'base': hero} · 프리셋 제거",
          ch.get("frames") == {"base": "/tmp/hero_gen/hero.png"} and "preset" not in ch
          and ch.get("scale") == 0.62 and ch.get("side") == "right", json.dumps(ch, ensure_ascii=False))
    check("다른 캐릭터(characters)는 건드리지 않음", out["characters"]["other"] == {"preset": "x"})

    print()
    if FAILED:
        print(f"FAILED {len(FAILED)}건: {FAILED}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
