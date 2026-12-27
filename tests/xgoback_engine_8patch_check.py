#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.11.0 / longform_qc v2.6.0 — 『엑스의 고백』 엔진 8대 통합 패치 단위 검사 (2026-12-26).

    python3 tests/xgoback_engine_8patch_check.py

검사 항목
  1. mouth_half 0원 코드 3단 — 입 구멍 bbox+4px 만, 세로 52%(옵션 55%) 수직 리샘플
     · 열림만 1프레임 선행(half) · 닫힘 0f 유지 · 울부짖음 컷(플래그)은 half=base(2단)
  2. 코드 눈 깜빡임 v2 (2026-12-27) — 반감음(half) 0프레임 · 열림↔감음 2단 하드 스냅
     · 눈 실측 폭·아래 꺼풀 곡선 2차 적합·실측 꺼풀 굵기·잉크색 표본·4x 초해상 AA
     · 정적 *_blink_*.png 는 명시적 레거시 플래그만 구방식(기본 코드 모드)
  3. tts_korean_gate precheck 통합 — 고유어 수사+한자어 단위어 · 개월↔달 불일치 FAIL
  4. _overlay_box() w_ratio·h_ratio 동시 지정(UnboundLocalError 수정)
  5. --preset xgoback 이 job 의 scene_gap 명시값을 존중(0.45 덮어쓰기 금지)
  6. 외부 BGM · Lucky 7 precheck 차단 · AI BGM(ai_music_*) 화이트리스트
  7. 배경 돌려막기 차단(로컬 썸네일 MSE) — 같은 배경 2~4컷 허용 · 50%+ FAIL
  8. -aac_coder fast 기본 적용 · upload_checklist 3종 보강 · 서버 nosub 노출
"""
from __future__ import annotations

import copy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
for sub in ("render", "work-qc"):
    p = ROOT / sub
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

import render_longform as RL   # noqa: E402
import wattasi_fx as WFX       # noqa: E402
import longform_qc as Q        # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


def _synth_mouth_patch(w: int = 150, h: int = 93) -> Image.Image:
    """S02 실측과 같은 구조의 합성 mouth_open 패치 — 입 구멍 bbox (57,30)-(104,49)."""
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([5, 8, w - 6, h - 4], fill=(250, 250, 250, 255))      # 흰 피부
    d.ellipse([57, 30, 103, 48], fill=(8, 8, 10, 255))             # 입 구멍 → 검출 bbox (57,30,104,49)
    d.rectangle([70, 33, 92, 38], fill=(245, 245, 245, 255))        # 이(밝은 부분)
    d.ellipse([72, 41, 90, 47], fill=(190, 110, 110, 255))         # 혀
    d.line([(20, 70), (120, 82)], fill=(10, 10, 10, 255), width=3)  # 턱선
    return im


def _synth_eye_box(w: int = 128, h: int = 44) -> Image.Image:
    """S02 실측과 같은 두 눈 상자 — 어두운 눈 연결요소 2개 (11,10)-(48,27) · (87,18)-(117,34)."""
    im = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    d = ImageDraw.Draw(im)
    d.ellipse([11, 10, 48, 27], fill=(12, 12, 12, 255))
    d.ellipse([87, 18, 117, 34], fill=(12, 12, 12, 255))
    d.rectangle([18, 16, 24, 22], fill=(250, 250, 250, 255))
    d.rectangle([92, 23, 97, 28], fill=(250, 250, 250, 255))
    return im



def _closed_base(w: int = 150, h: int = 93) -> Image.Image:
    """다문 base 조각 — 흰 피부 + 얇은 입선(area 작고 높이 얇음)."""
    im = Image.new("RGBA", (w, h), (250, 250, 250, 255))
    d = ImageDraw.Draw(im)
    d.ellipse([57, 30, 103, 48], fill=(250, 250, 250, 255))
    d.line([(62, 38), (98, 40)], fill=(10, 10, 10, 255), width=6)
    return im


def _open_bg(patch: Image.Image, x: int, y: int) -> Image.Image:
    bg = Image.new("RGBA", (1280, 720), (250, 250, 250, 255))
    bg.alpha_composite(patch, (x, y))
    return bg


def _closed_bg(patch: Image.Image, x: int, y: int) -> Image.Image:
    bg = Image.new("RGBA", (1280, 720), (250, 250, 250, 255))
    bg.alpha_composite(_closed_base(patch.width, patch.height), (x, y))
    return bg


def _prep_part(tag: str, variants: list, x: int = 0, y: int = 0) -> dict:
    return {"variants": variants, "start": 0.0, "end": None, "fade": 0.0, "blend": 0.0,
            "opacity": 1.0, "pop": 0.0, "pop_dur": 0.22, "tag": tag}


def test_mouth_half() -> None:
    print("── 1. mouth_half 0원 코드 3단")
    patch = _synth_mouth_patch()
    r = WFX.make_mouth_half(patch, scale=0.52)
    check("make_mouth_half 성공", r is not None)
    if r is None:
        return
    check("입 구멍 bbox 검출 (57,30,104,49)", tuple(r["hole_bbox"]) == (57, 30, 104, 49), str(r["hole_bbox"]))
    check("여백 4px 구간만 — src_bbox = bbox±4", tuple(r["src_bbox"]) == (53, 26, 108, 53), str(r["src_bbox"]))
    check("src 높이 27px", r["src_h"] == 27, str(r["src_h"]))
    check("세로 52% 수직 리샘플 → 14px", r["half_h"] == round(27 * 0.52) == 14 and r["img"].height == 14,
          f"{r['half_h']} / {r['img'].height}")
    check("가로 폭 유지(55px) — 전체 패치 압축 금지", r["img"].width == 55 and r["img"].width == r["src_bbox"][2] - r["src_bbox"][0])
    check("중심 유지 dy = by0 + (27-14)//2 = 32", r["dy"] == 26 + (27 - 14) // 2, str(r["dy"]))
    r55 = WFX.make_mouth_half(patch, scale=0.55)
    check("55% 옵션 → 15px", r55 is not None and r55["half_h"] == round(27 * 0.55) == 15, str(r55 and r55["half_h"]))
    check("전체 패치(150×93)를 그대로 압축하지 않는다", r["img"].width < 150 and r["img"].height < 93)

    # --- 타이밍: 열림만 1프레임 선행 · 닫힘 0f 유지 (fps 24 · 48프레임)
    fps, nframes = 24, 48
    v0 = {"img": patch, "x": 538, "y": 256, "from": 5 / fps, "to": 9 / fps}   # 프레임 5~8 열림
    part = _prep_part("mouth", [v0])
    spec = {"id": "mouth", "x_ratio": 538 / 1280, "y_ratio": 256 / 720,
            "w_ratio": 150 / 1280, "h_ratio": 93 / 720}
    job = {"mouth_half_auto_wail": False}
    out, rep = RL._codify_scene_parts([part], [spec], {"id": "S01"}, 0, nframes / fps, nframes, 0,
                                      fps, None, [], 1280, 720, job)
    row = rep["mouth"][0]
    check("half 프레임 = [4] (열림 5프레임의 1프레임 앞)", row["half_frames"] == [4], str(row["half_frames"]))
    check("open 프레임 = [5,6,7,8]", row["open_frames"] == [5, 6, 7, 8], str(row["open_frames"]))
    check("닫힘 0f 유지 — 9프레임은 다문 상태", 9 not in row["open_frames"] and 9 not in row["half_frames"])
    mv = out[0]["variants"]
    check("variant 2개(half → open)", len(mv) == 2, str(len(mv)))
    if len(mv) == 2:
        check("half variant = 프레임 4 (from 4/24 → to 5/24)",
              abs(mv[0]["from"] - 4 / fps) < 1e-9 and abs(mv[0]["to"] - 5 / fps) < 1e-9)
        check("half variant 높이 14px · 위치 dx/dy 보정",
              mv[0]["img"].height == 14 and mv[0]["x"] == 538 + r["dx"] and mv[0]["y"] == 256 + r["dy"])
        check("open variant = 프레임 5~8 (from 5/24 → to 9/24)",
              abs(mv[1]["from"] - 5 / fps) < 1e-9 and abs(mv[1]["to"] - 9 / fps) < 1e-9
              and mv[1]["img"].height == 93)
    fr_half = WFX.part_frames_at(out[0], 4 / fps)
    fr_open = WFX.part_frames_at(out[0], 5 / fps)
    fr_closed = WFX.part_frames_at(out[0], 9 / fps)
    check("part_frames_at: f4 → half 패치(14px)", len(fr_half) == 1 and fr_half[0][0].height == 14)
    check("part_frames_at: f5 → open 패치(93px)", len(fr_open) == 1 and fr_open[0][0].height == 93)
    check("part_frames_at: f9 → 다문(base) []", fr_closed == [])

    # --- 울부짖음 컷 플래그 → half=base(2단)
    part_w = _prep_part("mouth", [copy.deepcopy(v0)])
    sc_w = {"id": "S02", "mouth_wail": True}
    out_w, rep_w = RL._codify_scene_parts([part_w], [spec], sc_w, 0, nframes / fps, nframes, 0,
                                          fps, None, [], 1280, 720, job)
    rw = rep_w["mouth"][0]
    check("울부짖음 플래그 → 2단(wail=True)", rw["wail"] is True and rw["two_state"] is True)
    check("울부짖음 → half 프레임 없음", rw["half_frames"] == [] and rw["open_frames"] == [5, 6, 7, 8])
    check("울부짖음 → f4 는 base([]) · f5 는 open", WFX.part_frames_at(out_w[0], 4 / fps) == []
          and WFX.part_frames_at(out_w[0], 5 / fps)[0][0].height == 93)
    # part 스펙의 wail 플래그도 같은 동작
    spec_w = dict(spec, wail=True)
    out_w2, rep_w2 = RL._codify_scene_parts([_prep_part("mouth", [copy.deepcopy(v0)])], [spec_w],
                                           {"id": "S03"}, 0, nframes / fps, nframes, 0,
                                           fps, None, [], 1280, 720, job)
    check("part wail:true 도 2단", rep_w2["mouth"][0]["wail"] is True and rep_w2["mouth"][0]["half_frames"] == [])
    # 자동 울부짖음 판정(opt-in) — 다문 base 는 False · 이미 크게 벌린 base(open 패치 자체)는 True
    check("looks_like_wail: 다문 base → False", WFX.looks_like_wail(Image.new("RGBA", (150, 93), (250, 250, 250, 255)).convert("RGBA").copy() if False else _closed_base(150, 93), r["hole_bbox"], r["hole_area"]) is False)
    check("looks_like_wail: 크게 벌린 base → True", WFX.looks_like_wail(_synth_mouth_patch(), r["hole_bbox"], r["hole_area"]) is True)
    out_aw, rep_aw = RL._codify_scene_parts([_prep_part("mouth", [copy.deepcopy(v0)])], [spec],
                                             {"id": "S06"}, 0, nframes / fps, nframes, 0,
                                             fps, _open_bg(patch, 538, 256), [], 1280, 720,
                                             {"mouth_half_auto_wail": True})
    check("mouth_half_auto_wail=true → 크게 벌린 base 는 2단", rep_aw["mouth"][0]["wail"] is True
          and rep_aw["mouth"][0]["half_frames"] == [], str(rep_aw["mouth"][0]))
    out_aw2, rep_aw2 = RL._codify_scene_parts([_prep_part("mouth", [copy.deepcopy(v0)])], [spec],
                                               {"id": "S07"}, 0, nframes / fps, nframes, 0,
                                               fps, _closed_bg(patch, 538, 256), [], 1280, 720,
                                               {"mouth_half_auto_wail": True})
    check("mouth_half_auto_wail=true → 다문 base 는 3단 유지", rep_aw2["mouth"][0]["wail"] is False
          and rep_aw2["mouth"][0]["half_frames"] == [4])
    # 코드 모드 끄기
    off = RL._codify_scene_parts([_prep_part("mouth", [copy.deepcopy(v0)])], [dict(spec, code=False)],
                                 {"id": "S04"}, 0, nframes / fps, nframes, 0,
                                 fps, None, [], 1280, 720, job)
    check("part code:false → 기존(2단 PNG) 그대로", off[1]["mouth"] == [] and len(off[0][0]["variants"]) == 1)


def test_code_blink() -> None:
    print("── 2. 코드 눈 깜빡임 v2 — 2단 하드 스냅(반감음 0)")
    check("두께 h=44 → max(2.0, round(4.4,1)) = 4.4", WFX.blink_line_thickness(44) == 4.4)
    check("두께 하한 2.0 (h=10 → 1.0 → 2.0)", WFX.blink_line_thickness(10) == 2.0)
    check("두께 h=95 → 9.5", WFX.blink_line_thickness(95) == 9.5)
    check("두께 h*0.17 금지 — 7.48 아님", WFX.blink_line_thickness(44) != round(44 * 0.17, 1))
    L = WFX.blink_line_length(128)
    check("가로 w*0.36~0.40 (128 → 46.08~51.2)", 0.36 * 128 <= L <= 0.40 * 128, str(L))
    L_big = WFX.blink_line_length(128, eye_w=60)
    check("눈이 크면 0.40w 상한으로 자름", L_big <= 0.40 * 128 + 1e-6 and L_big >= 0.36 * 128)
    L_small = WFX.blink_line_length(128, eye_w=10)
    check("눈이 작아도 0.36w 하한 유지", L_small >= 0.36 * 128)
    A = WFX.blink_curve_amplitude(44)
    check("곡선 진폭 h*0.08~0.10 (44 → 3.5~4.4)", 0.08 * 44 - 1e-6 <= A <= 0.10 * 44 + 1e-6, str(A))

    box = _synth_eye_box()
    res = WFX.make_code_blink(box, 128, 44)
    check("make_code_blink 성공", res is not None)
    if res is None:
        return
    m = res["metrics"]
    check("눈 연결요소 2개 검출", len(m["eyes"]) == 2, str(m["eyes"]))
    check("v2 지표 — version v2 · two_state · half=False", m.get("version") == "v2"
          and m.get("two_state") is True and m.get("half") is False, str({k: m.get(k) for k in ('version', 'two_state', 'half')}))
    check("실측 꺼풀 굵기 양수(2개 눈)", len(m.get("thicknesses") or []) == 2
          and all(t > 0 for t in m["thicknesses"]), str(m.get("thicknesses")))
    eye_ws = [e[2] - e[0] for e in m["eyes"]]
    check("선 길이 = 실측 눈 폭 그대로(박스 비율 아님)",
          all(abs(x - (ew - 0.2)) <= 0.15 for x, ew in zip(m["lengths"], eye_ws)),
          f"{m['lengths']} vs {eye_ws}")
    check("half/closed 패치 둘 다 RGBA 128×44", res["half"].size == (128, 44) and res["closed"].size == (128, 44))
    check("v2 — 반감음 없음: half 는 closed 와 같은 패치(별칭)", res["half"] is res["closed"])
    # 닫힘: 눈 안쪽이 스킨색으로 덮여야 한다(동공 자리)
    px = res["closed"].load()
    check("closed — 눈 영역이 스킨색(255,255,255)로 덮임", px[30, 18][:3] == (255, 255, 255) and px[30, 18][3] == 255)
    # 눈 주름·눈썹(상자 위쪽)은 건드리지 않는다 — 투명
    check("closed — 상단 여백(0,0)은 투명 그대로", px[0, 0][3] == 0)
    # 옵션 하위 호환 — skin·thickness 덮어쓰기
    res_opt = WFX.make_code_blink(box, 128, 44, skin=(250, 240, 230), thickness=3.0)
    check("옵션 하위 호환 — skin/thickness 덮어쓰기", res_opt is not None
          and res_opt["metrics"]["per_eye"][0]["skin"] == [250, 240, 230]
          and res_opt["metrics"]["per_eye"][0]["thickness"] == 3.0,
          str(res_opt["metrics"]["per_eye"][0] if res_opt else None))

    fps, nframes = 24, 48
    bg = Image.new("RGBA", (1280, 720), (245, 245, 245, 255))
    bg.paste(box, (560, 190))
    spec = {"id": "blink", "x_ratio": 560 / 1280, "y_ratio": 190 / 720, "w_ratio": 128 / 1280, "h_ratio": 44 / 720}
    blinks = [(0.5, 0.62), (1.2, 1.32)]
    out, rep = RL._codify_scene_parts([], [spec], {"id": "S02"}, 0, nframes / fps, nframes, 0,
                                      fps, bg, blinks, 1280, 720, {})
    row = rep["blink"][0]
    check("closed 프레임 = 12,13,14,29,30,31 (0.5~0.62s · 1.2~1.32s)",
          row["closed_frames"] == [12, 13, 14, 29, 30, 31], str(row["closed_frames"]))
    check("v2 — half 프레임 0개(창 앞뒤 반감음 없음)", row["half_frames"] == [], str(row["half_frames"]))
    check("v2 — two_state · hard_snap", row.get("two_state") is True and row.get("state_model") == "hard_snap_2state")
    bpart = out[-1]
    check("variant 2개(감음 창 2개 — half 없음)", len(bpart["variants"]) == 2, str(len(bpart["variants"])))
    if len(bpart["variants"]) == 2:
        check("variant 1 = 12~15f (from 12/24 → to 15/24) · 2 = 29~32f",
              abs(bpart["variants"][0]["from"] - 12 / fps) < 1e-9
              and abs(bpart["variants"][0]["to"] - 15 / fps) < 1e-9
              and abs(bpart["variants"][1]["from"] - 29 / fps) < 1e-9
              and abs(bpart["variants"][1]["to"] - 32 / fps) < 1e-9, str([(v["from"], v["to"]) for v in bpart["variants"]]))
    f11 = WFX.part_frames_at(bpart, 11 / fps)
    f12 = WFX.part_frames_at(bpart, 12 / fps)
    f15 = WFX.part_frames_at(bpart, 15 / fps)
    f16 = WFX.part_frames_at(bpart, 16 / fps)
    check("f11(창 바로 앞) → 없음(열림) · f12 → closed 패치 · f15(창 다음) → 없음 · f16 → 없음",
          f11 == [] and len(f12) == 1 and f12[0][0].tobytes() == res["closed"].tobytes()
          and f15 == [] and f16 == [])
    check("코드 blink 는 box 좌표에 놓인다", f12[0][1] == 560 and f12[0][2] == 190)

    # 레거시: 명시적 플래그만 구방식(정적 PNG)
    png_v = {"img": res["closed"], "x": 560, "y": 190, "from": 0.5, "to": 0.62}
    legacy_part = _prep_part("blink", [png_v])
    spec_l = dict(spec, legacy=True)
    out_l, rep_l = RL._codify_scene_parts([legacy_part], [spec_l], {"id": "S02"}, 0, nframes / fps, nframes, 0,
                                          fps, bg, blinks, 1280, 720, {})
    check("legacy:true → 구방식 PNG variant 그대로 1개", len(out_l) == 1 and len(out_l[0]["variants"]) == 1
          and out_l[0]["variants"][0]["img"] is res["closed"])
    check("legacy → 코드 blink 생성 없음", rep_l["blink"] == [] and len(rep_l.get("blink_legacy") or []) == 1)
    # job 레벨 blink_mode legacy
    out_l2, rep_l2 = RL._codify_scene_parts([_prep_part("blink", [png_v])], [spec], {"id": "S02"},
                                            0, nframes / fps, nframes, 0, fps, bg, blinks,
                                            1280, 720, {"blink_mode": "legacy_png"})
    check("job blink_mode=legacy_png → 구방식", rep_l2["blink"] == [] and len(rep_l2.get("blink_legacy") or []) == 1)

    # scene blink_box 만 있어도 코드 blink 자동 생성
    sc = {"id": "S05", "blink_box": [560 / 1280, 190 / 720, 128 / 1280, 44 / 720]}
    out_b, rep_b = RL._codify_scene_parts([], [], sc, 0, nframes / fps, nframes, 0, fps, bg, blinks,
                                          1280, 720, {})
    check("scene.blink_box 만으로 코드 blink 생성", len(rep_b["blink"]) == 1 and len(out_b) == 1)


def _mk_job(scenes: list, **kw) -> dict:
    j = {"title": "테스트", "resolution": "720p", "fps": 24, "channel": "test",
         "voice": "ko-KR-Chirp3-HD-Algenib", "tts_preset": "off", "subtitle": True,
         "scenes": scenes}
    j.update(kw)
    return j


def test_tts_korean_gate() -> None:
    print("── 3. tts_korean_gate precheck 통합")
    bad = _mk_job([{"id": "S07", "text": "11개월 전으로 돌아가", "tts_text": "열한 개월 전으로 돌아가"}])
    r = Q.check_tts_korean_gate(bad)
    check("'열한 개월' → FAIL", r["status"] == "FAIL" and r["failed"] == 1, str(r["status"]))
    check("오류 type = tts_korean_native_plus_sino_unit",
          any(e.get("type") == "tts_korean_native_plus_sino_unit" for e in r["errors"]),
          str([e.get("type") for e in r["errors"]]))
    check("추천 표기 안내 포함", any("십일" in str(e.get("suggest") or e.get("message")) for e in r["errors"]))
    good = _mk_job([{"id": "S07", "text": "11개월 전으로 돌아가", "tts_text": "십일 개월 전으로 돌아가"}])
    rg = Q.check_tts_korean_gate(good)
    check("'십일 개월' → PASS", rg["status"] == "PASS" and rg["failed"] == 0, str(rg["status"]))
    mm = _mk_job([{"id": "S26", "text": "11개월 만에 셔터를 내렸습니다",
                   "tts_text": "십일 달 만에 셔터를 내렸습니다"}])
    rm = Q.check_tts_korean_gate(mm)
    check("sub 개월 ↔ tts 달 불일치 → FAIL",
          rm["status"] == "FAIL" and any(e.get("type") == "tts_korean_sub_tts_month_mismatch" for e in rm["errors"]),
          str([e.get("type") for e in rm["errors"]]))
    rm2 = Q.check_tts_korean_gate(_mk_job([{"id": "S26", "allow_dal": True, "text": "11개월 만에",
                                            "tts_text": "십일 달 만에"}]))
    check("allow_dal 예외 → PASS", rm2["status"] == "PASS", str(rm2["status"]))
    # precheck 전체에 합쳐진다
    rep = Q.precheck(bad, images=False, audio=False)
    check("precheck verdict FAIL (tts_korean_gate)", rep["verdict"] == "FAIL"
          and any(e["type"].startswith("tts_korean_") for e in rep["errors"]))
    check("precheck results 에 tts_korean 기록", rep["tts_korean"]["status"] == "FAIL")
    check("tts_korean_gate 모듈 연동(repo xgoback_auto)", Q._gate_module("tts_korean_gate") is not None)


def test_overlay_box() -> None:
    print("── 4. _overlay_box() w_ratio · h_ratio 동시 지정")
    x, y, w, h = RL._overlay_box({"w_ratio": 0.25, "h_ratio": 0.5}, 100, 50, 1280, 720)
    check("둘 다 지정 → W*w_ratio=320 · H*h_ratio=360", (w, h) == (320, 360), f"{(w, h)}")
    check("좌표 프레임 안", 0 <= x <= 1280 - w and 0 <= y <= 720 - h)
    x, y, w, h = RL._overlay_box({"w_ratio": 0.25}, 100, 50, 1280, 720)
    check("w_ratio 만 → h = w*ih/iw = 160", (w, h) == (320, 160), f"{(w, h)}")
    x, y, w, h = RL._overlay_box({"h_ratio": 0.5}, 100, 50, 1280, 720)
    check("h_ratio 만 → w = h*iw/ih = 720", (w, h) == (720, 360), f"{(w, h)}")
    x, y, w, h = RL._overlay_box({}, 100, 50, 1280, 720)
    check("아무 값 없음 → 기본 0.32W", (w, h) == (int(1280 * 0.32), int(1280 * 0.32 * 50 / 100)), f"{(w, h)}")
    # 서버가 w_ratio 기본 0.32 를 채워 h_ratio 와 함께 보내는 실제 경로
    x, y, w, h = RL._overlay_box({"src": "x.png", "pos": "top_left", "w_ratio": 0.32, "h_ratio": 0.30,
                                  "shadow": False, "border": 0}, 1080, 811, 1280, 720)
    check("서버 경로(w_ratio 0.32 + h_ratio 0.30) 예외 없음", (w, h) == (409, 216), f"{(w, h)}")


def test_scene_gap() -> None:
    print("── 5. --preset xgoback scene_gap 명시값 존중")
    j = {"preset": "xgoback", "scene_gap": 0.38}
    j2 = RL.apply_preset(j)
    check("job scene_gap=0.38 보존", j2.get("scene_gap") == 0.38, str(j2.get("scene_gap")))
    check("전역 SCENE_TAIL = 0.38", abs(RL.SCENE_TAIL - 0.38) < 1e-9, str(RL.SCENE_TAIL))
    j3 = RL.apply_preset({"preset": "xgoback"})
    check("명시 없으면 프리셋 0.12 (2026-12-27 기본값)", j3.get("scene_gap") == 0.12 and abs(RL.SCENE_TAIL - 0.12) < 1e-9,
          str(j3.get("scene_gap")))
    j4 = RL.apply_preset({"preset": "xgoback", "scene_gap": ""})
    check("빈 문자열은 명시 아님 → 0.12", j4.get("scene_gap") == 0.12, str(j4.get("scene_gap")))
    RL.SCENE_TAIL = 0.45


def test_bgm_policy() -> None:
    print("── 6. 외부 BGM · Lucky 7 precheck 차단")
    for tr in ("13-lucky7", "lucky7", "Lucky 7", "14-modern-times", "18-the-last-message"):
        r = Q.check_bgm_policy({"bgm": {"track": tr}})
        check(f"'{tr}' → FAIL", r["status"] == "FAIL" and len(r["errors"]) == 1, str(r["status"]))
    r1 = Q.check_bgm_policy({"bgm": {"track": "13-lucky7"}})
    check("Lucky 7 메시지 명확", "Lucky 7" in r1["errors"][0]["message"] and "ai_music_" in r1["errors"][0]["message"])
    for tr in ("ai_music_xgb_02_decline_fade", "ai_music_xgb_25_upbeat_montage", "ai_music_xgb_01_bright_open"):
        r = Q.check_bgm_policy({"bgm": {"track": tr}})
        check(f"'{tr}' → PASS (ai_music_* 패턴)", r["status"] == "PASS", str(r))
    check("none → PASS", Q.check_bgm_policy({"bgm": {"track": "none"}})["status"] == "PASS")
    check("auto → PASS", Q.check_bgm_policy({"bgm": {"track": "auto"}})["status"] == "PASS")
    check("bgm 없음 → PASS", Q.check_bgm_policy({})["status"] == "PASS")
    rep = Q.precheck(_mk_job([{"id": "S01", "text": "가", "tts_text": "가"}], bgm={"track": "Lucky 7"}),
                     images=False, audio=False)
    check("precheck 에서 Lucky 7 → FAIL", rep["verdict"] == "FAIL"
          and any(e["type"] == "bgm_policy" for e in rep["errors"]))
    check("precheck 결과에 bgm_policy 기록", rep["bgm_policy"]["status"] == "FAIL")


def test_bg_dup() -> None:
    print("── 7. 배경 돌려막기 차단")
    tmp = Path(tempfile.mkdtemp(prefix="bgdup_"))
    try:
        def mk(name: str, kind: int) -> str:
            """kind 0 = '같은 배경' 그룹용 고정 그림 · kind>=1 은 서로 확실히 다른 그림."""
            if kind == 0:
                im = Image.new("RGB", (640, 360), (240, 240, 240))
                d = ImageDraw.Draw(im)
                d.rectangle([40, 40, 600, 320], fill=(30, 60, 90))
                d.ellipse([100, 80, 400, 300], fill=(200, 120, 60))
            else:
                bg = (30 + (kind * 67) % 190, 40 + (kind * 53) % 190, 50 + (kind * 41) % 190)
                fg = (250 - (kind * 29) % 200, 250 - (kind * 61) % 200, 250 - (kind * 47) % 200)
                im = Image.new("RGB", (640, 360), bg)
                d = ImageDraw.Draw(im)
                x0, y0 = (kind * 97) % 380, (kind * 71) % 200
                d.rectangle([x0, y0, x0 + 200, y0 + 150], fill=fg)
                d.ellipse([(kind * 43) % 400, (kind * 31) % 180,
                           (kind * 43) % 400 + 120, (kind * 31) % 180 + 100], fill=(20, 20, 20))
                d.text((20 + (kind * 13) % 300, 20), f"cut {kind}", fill=(255, 255, 255))
            p = tmp / f"{name}.png"
            im.save(p)
            return str(p)

        # (a) 같은 배경 8/10컷 → FAIL
        scenes = []
        for i in range(8):
            scenes.append({"id": f"A{i + 1}", "image": mk(f"a{i}", 0)})
        scenes.append({"id": "B1", "image": mk("b1", 1)})
        scenes.append({"id": "C1", "image": mk("c1", 2)})
        r = Q.check_bg_similarity({"scenes": scenes})
        check("8/10컷 같은 배경 → FAIL", r["status"] == "FAIL" and len(r["errors"]) == 1, str(r["status"]))
        check("최대 그룹 8컷 · 초과 4컷", r["counts"].get("biggest_group") == 8 and r["counts"].get("excess_scenes") == 4,
              str(r["counts"]))

        # (b) 같은 장소 2~4컷 재사용은 정상 허용
        scenes = []
        for g in range(4):
            for i in range(4 if g == 0 else 2):
                scenes.append({"id": f"G{g}_{i}", "image": mk(f"g{g}_{i}", g)})
        # g=0 은 4컷 같은 배경(0번 kind 4장이 조금씩 다름 → 동일하게 다시 만들기)
        base0 = mk("same0", 0)
        scenes = [{"id": f"X{i + 1}", "image": base0} for i in range(4)] + \
                 [{"id": f"Y{i + 1}", "image": mk(f"y{i}", 100 + i * 2 + 1)} for i in range(3)] + \
                 [{"id": f"Z{i + 1}", "image": mk(f"z{i}", 100 + i * 2 + 2)} for i in range(3)]
        r = Q.check_bg_similarity({"scenes": scenes})
        check("같은 배경 4컷 재사용 → 허용(PASS)", r["status"] == "PASS", f"{r['status']} {r['counts']}")
        check("재사용 4컷으로 집계", r["counts"].get("reused_scenes") == 4 and r["counts"].get("excess_scenes") == 0)

        # (c) 서로 다른 짝 5쌍(10컷 전부 중복) → 정상재사용 2컷×5 아님: 그룹 2컷씩 5개 → 재사용 10/10 → WARN (excess 0)
        scenes = []
        for g in range(4):
            b = mk(f"pair{g}", 200 + g * 2 + 1)
            scenes += [{"id": f"P{g}a", "image": b}, {"id": f"P{g}b", "image": b}]
        scenes += [{"id": "U1", "image": mk("u1", 2)}, {"id": "U2", "image": mk("u2", 1)}]
        r = Q.check_bg_similarity({"scenes": scenes})
        check("2컷씩 재사용(각 그룹 ≤4)은 FAIL 아님", r["status"] in ("PASS", "WARN"), str(r["status"]))

        # (d) precheck 통합 — bg_dup 오류
        rep = Q.precheck(_mk_job([{"id": f"A{i}", "text": "가", "tts_text": "가",
                                   "image": str(tmp / f"a{min(i, 7)}.png")} for i in range(8)]),
                         images=False, audio=False)
        check("precheck 에서 배경 돌려막기 → FAIL(bg_dup)",
              any(e["type"] == "bg_dup" for e in rep["errors"]), str([e["type"] for e in rep["errors"]][:5]))
        # (e) 끄기
        r = Q.check_bg_similarity({"scenes": scenes, "bg_dup": False})
        check("bg_dup:false → SKIP", r["status"] == "SKIP")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_misc() -> None:
    print("── 8. -aac_coder fast · upload_checklist · 서버 nosub 노출")
    RL.ENCODE_SPEED = "normal"
    check("_enc_aargs() 에 -aac_coder fast", "-aac_coder" in RL._enc_aargs()
          and RL._enc_aargs()[RL._enc_aargs().index("-aac_coder") + 1] == "fast")
    RL.ENCODE_SPEED = "qc"
    check("qc 모드도 -aac_coder fast", "-aac_coder" in RL._enc_aargs())
    RL.ENCODE_SPEED = "normal"
    src = (ROOT / "render" / "render_longform.py").read_text(encoding="utf-8")
    n_aac = src.count('"-c:a", "aac"')
    n_fast = src.count('"-aac_coder", "fast"')
    check("모든 AAC 호출에 -aac_coder fast (누락 0)", n_aac == n_fast and n_aac >= 7, f"aac={n_aac} fast={n_fast}")
    qsrc = (ROOT / "work-qc" / "longform_qc.py").read_text(encoding="utf-8")
    check("longform_qc 540p 도 -aac_coder fast", qsrc.count('"-c:a", "aac"') == qsrc.count('"-aac_coder", "fast"'))

    chk = RL.build_upload_checklist({"channel": "xgoback", "tts_preset": "xgoback_main"})
    check("upload_checklist 존재", isinstance(chk, dict))
    if isinstance(chk, dict):
        ef = chk.get("endscreen_fingertip") or {}
        check("endscreen_fingertip: y≈340.5 · ~35px · 5~8초 전 · 재로딩",
              "340.5" in str(ef.get("align", "")) and "35px" in str(ef.get("align", ""))
              and "5~8" in str(ef.get("placed_in", "")) and ef.get("reload_eyeball_required") is True
              and "아웃트로" in str(ef.get("start_time_check", "")), str(ef))
        check("thumb_crop_check: 모자·머리·턱 잘림 0건", "모자" in str(chk.get("thumb_crop_check"))
              and "잘림 0건" in str(chk.get("thumb_crop_check")))
        check("private_first_review: 최종 확인 전 public 금지",
              "public" in str(chk.get("private_first_review")) and "비공개" in str(chk.get("private_first_review")))
        check("기존 필드 유지", all(k in chk for k in ("title_rule", "thumbnail_ab", "end_screen_elements",
                                                   "pinned_comment", "bgm_credit")))
    check("타 채널은 None", RL.build_upload_checklist({"channel": "c404"}) is None)

    ssrc = (ROOT / "render" / "tablet_render_server.py").read_text(encoding="utf-8")
    check("서버: /output/<id>_nosub.mp4 라우트", "_nosub\\.mp4" in ssrc and "out/longform_nosub.mp4" in ssrc)
    check("서버: 응답에 has_nosub·nosub_url", "has_nosub" in ssrc and "nosub_url" in ssrc)
    check("서버: _preview540 라우트", "_preview540\\.mp4" in ssrc)
    check("서버 VERSION 1.11.0", 'VERSION = "1.11.0"' in ssrc)

    # render_longform.py CLI 옵션
    check("CLI --only-scenes / --rebuild-scenes", "--only-scenes" in src and "--rebuild-scenes" in src
          and "--no-frame-qc" in src)
    check("render_longform VERSION 1.13.3 (>= 1.11.0)", any(f'VERSION = "{v}"' in src for v in ("1.13.5", "1.13.4", "1.13.3", "1.13.2", "1.13.1", "1.13.0", "1.12.1", "1.12.0", "1.11.0")))
    check("longform_qc VERSION 2.6.0", 'VERSION = "2.6.0"' in qsrc)
    check("wattasi_fx VERSION 1.4.0", 'VERSION = "1.4.0"' in (ROOT / "render" / "wattasi_fx.py").read_text(encoding="utf-8"))


def test_frame_qc_sheets() -> None:
    print("── 9. 실제 프레임 눈검수 시트 자동 추출")
    if not shutil.which("ffmpeg"):
        print("SKIP  ffmpeg 없음")
        return
    tmp = Path(tempfile.mkdtemp(prefix="fqc_"))
    try:
        mp4 = tmp / "longform_final.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=1280x720:r=24:d=3", "-c:v", "libx264", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p", str(mp4)], capture_output=True)
        if not mp4.exists():
            print("SKIP  ffmpeg 테스트 영상 생성 실패")
            return
        mouth_rows = [{"scene": "S02", "open_box": [538, 256, 150, 93],
                       "open_frames": [12, 13, 14, 15], "half_frames": [11], "wail": False},
                      {"scene": "S03", "open_box": [500, 240, 150, 93],
                       "open_frames": [8, 9], "half_frames": [7], "wail": True}]
        blink_rows = [{"scene": "S05", "box": [560, 190, 128, 44],
                       "closed_frames": [20, 21, 22], "half_frames": [19, 23]}]
        out = RL.build_frame_qc_sheets({}, tmp, mp4, 24, mouth_rows, blink_rows)
        check("blink_qc.jpg 생성", Path(str(out.get("blink_qc"))).exists())
        check("mouth_qc.jpg 생성", Path(str(out.get("mouth_qc"))).exists())
        check("qc_grid_1s.jpg 생성(1초 그리드 3칸)", Path(str(out.get("qc_grid_1s"))).exists()
              and out["tiles"].get("qc_grid_1s") == 3, str(out["tiles"]))
        check("blink 타일 1컷 · mouth 타일 2컷", out["tiles"].get("blink_qc") == 1 and out["tiles"].get("mouth_qc") == 2)
        im = Image.open(out["blink_qc"])
        check("blink_qc 3열(base|half|closed) 폭 = 3×330", im.width == 3 * 330, str(im.size))
        # v2 — 반감음(half) 0인 blink 행만 있으면 시트는 base|closed 2열
        v2_rows = [{"scene": "S57", "box": [560, 190, 128, 44],
                    "closed_frames": [20, 21, 22], "half_frames": []}]
        out2 = RL.build_frame_qc_sheets({}, tmp, mp4, 24, mouth_rows, v2_rows)
        im2 = Image.open(out2["blink_qc"])
        check("v2 blink_qc(half 0) 2열(base|closed) 폭 = 2×330", im2.width == 2 * 330, str(im2.size))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    test_mouth_half()
    test_code_blink()
    test_tts_korean_gate()
    test_overlay_box()
    test_scene_gap()
    test_bgm_policy()
    test_bg_dup()
    test_misc()
    test_frame_qc_sheets()
    print()
    if FAILED:
        print(f"❌ FAIL {len(FAILED)}건: {FAILED}")
        return 1
    print("✅ ALL PASS — v1.11.0 / longform_qc v2.6.0 8대 통합 패치")
    return 0


if __name__ == "__main__":
    sys.exit(main())
