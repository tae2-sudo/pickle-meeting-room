#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""롱폼 엔진 점검 — 무음 컷 오토트림 예외 + 입 패치 카메라 추종 (v1.9.1 · 2026-12-18)

    python3 tests/longform_silent_patch_check.py

검사 항목
1. 무음 컷(2.5초)은 오토트림에서 빠져 길이가 그대로 남는다(명시 플래그·대사 없음·실측 무음)
2. 일반 발화 컷은 예전대로 말끝 0.18초만 남기고 잘린다
3. longform_qc 는 무음 컷을 empty·audio_padded_tail/padded_cut 으로 막지 않는다
4. 입 패치(parts_follow_camera)가 팬 카메라에서 배경과 같이 움직인다
5. 화면 밖 패치는 건너뛰고, 걸친 패치는 프레임 안쪽만 남긴다
6. 카메라 `zoom_from`/`zoom_to` 별칭을 인정한다
7. longform_qc.check_patch_camera 가 박스 어긋남·크기 불일치·겹침·미추종을 오류로 잡는다
"""
from __future__ import annotations

import copy
import math
import struct
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for sub in ("render", "work-qc"):
    p = ROOT / sub
    if p.exists():
        sys.path.insert(0, str(p))

import render_longform as R      # noqa: E402
import longform_qc as Q          # noqa: E402

RATE = 24000
FAILS: list[str] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    print(f"  {'✓' if ok else '✗'} {label}" + (f" — {detail}" if detail else ""))
    if not ok:
        FAILS.append(label)


def make_wav(path: Path, tone_s: float, silence_s: float) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        frames = b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 240 * i / RATE)))
                          for i in range(int(tone_s * RATE)))
        frames += b"\x00\x00" * int(silence_s * RATE)
        wf.writeframes(frames)


def make_silent(path: Path, seconds: float) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(b"\x00\x00" * int(seconds * RATE))


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate() or RATE)


def norm(**kw) -> dict:
    base = {"title": "이나락의 고백", "resolution": "720p", "fps": 20,
            "sub_style": "underline", "highlight_numbers": True,
            "speaker_color": "#8A3E4A", "end_tail_s": 2.0,
            "scenes": [{"id": "S01", "text": "첫 장면 대사입니다.", "seconds": 2.5},
                       {"id": "S02", "seconds": 2.5, "silent": True},
                       {"id": "S03", "text": "셋째 장면 대사입니다.", "seconds": 2.5}]}
    base.update(kw)
    return Q.normalize_job(base)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="lf_silent_"))

    print("── 1·2. 무음 컷 오토트림 예외 / 일반 컷 트림 ──")
    silent = tmp / "silent25.wav"
    make_silent(silent, 2.5)
    speech = tmp / "speech.wav"
    make_wav(speech, 1.4, 1.1)              # 2.5초 = 발화 1.4 + 끝무음 1.1
    scenes = [{"id": "S01", "seconds": 2.5, "silent": True},              # 명시 무음 컷
              {"id": "S02", "seconds": 2.5},                              # 대사·tts 없음 + seconds
              {"id": "S03", "text": "말이 있는 장면입니다.", "seconds": 2.5},   # 일반 발화 컷
              {"id": "S04", "text": "대사는 있지만 wav 가 무음", "seconds": 2.5}]
    out = R.trim_scene_wavs([silent, silent, speech, silent], tmp, scenes)
    check(abs(wav_seconds(out[0]) - 2.5) < 0.02, "명시 무음 컷(silent:true) 2.5초 보존",
          f"{wav_seconds(out[0]):.2f}s")
    check(abs(wav_seconds(out[1]) - 2.5) < 0.02, "대사 없는 무음 컷 2.5초 보존",
          f"{wav_seconds(out[1]):.2f}s")
    check(scenes[0]["seconds"] == 2.5 and scenes[1]["seconds"] == 2.5,
          "무음 컷 seconds 를 0.18초로 덮지 않음", f"S01={scenes[0]['seconds']} S02={scenes[1]['seconds']}")
    check(abs(wav_seconds(out[3]) - 2.5) < 0.02, "wav 전구간 무음이면 길이 유지",
          f"{wav_seconds(out[3]):.2f}s")
    trimmed = wav_seconds(out[2])
    check(abs(trimmed - 1.58) < 0.06, "일반 발화 컷은 말끝 0.18초만 남기고 트림",
          f"{trimmed:.2f}s (원본 2.5s)")
    check(abs(scenes[2]["seconds"] - trimmed) < 0.03, "일반 컷 seconds 는 실측 트림값으로 갱신",
          f"{scenes[2]['seconds']}")

    print("── 3. QC 무음 컷 예외 ──")
    j = norm(audio=["", str(silent), ""])
    rep = Q.check_audio_trim(j)
    bad = {e["field"] for e in rep["errors"] if e["type"] in ("audio_padded_tail", "audio_padded_cut")}
    check("S02" not in bad, "QC — 무음 컷은 끝무음·패딩 오류 아님", f"FAIL={sorted(bad)}")
    check(Q.scene_is_silent({"seconds": 2.5}), "QC — 대사 없음+seconds → 무음 컷")
    check(not Q.scene_is_silent({"text": "대사", "seconds": 2.5}), "QC — 대사 있으면 무음 컷 아님")
    pre = Q.precheck(norm(), images=False, audio=False)
    check(not [e for e in pre["errors"] if e["type"] == "empty" and e["field"] == "S02"],
          "QC precheck — 무음 컷 empty 오류 없음", f"오류 {pre['counts']['errors']}")
    empty_j = norm()
    empty_j["scenes"][1].pop("silent", None)
    empty_j["scenes"][1].pop("seconds", None)
    pre2 = Q.precheck(empty_j, images=False, audio=False)
    check(any(e["type"] == "empty" and e["field"] == "S02" for e in pre2["errors"]),
          "QC — 길이도 없는 빈 장면은 empty 오류 유지")

    print("── 4·5·6. 입 패치 카메라 추종 ──")
    from PIL import Image
    if R.WFX is None or not hasattr(R.WFX, "camera_view"):
        check(False, "wattasi_fx 로드(camera_view)", "모듈 없음/구버전")
        return 1
    WFX = R.WFX
    part = {"variants": [{"img": Image.new("RGBA", (200, 156), (200, 0, 0, 255)),
                          "x": 470, "y": 260, "from": 0.0, "to": None}],
            "start": 0.0, "end": None, "fade": 0.0, "blend": 0.0, "opacity": 1.0,
            "pop": 0.0, "pop_dur": 0.22, "tag": "mouth"}
    xs = []
    for frac in (0.1, 0.5, 0.9):
        v = WFX.camera_view(3.0 * frac, 3.0, "left", {"mode": "left", "zoom": 1.16}, 1280, 720, 1280, 720)
        fr = WFX.part_frames_at_cam(part, 3.0 * frac, v["kw"], v["kh"], v["cx"], v["cy"],
                                    sx=1.0, sy=1.0, W=1280, H=720)
        xs.append(fr[0][1] if fr else None)
    check(all(x is not None for x in xs) and abs(xs[0] - xs[-1]) > 50,
          "팬(left) 컷 — 패치 x 가 시간에 따라 이동", f"x={xs}")
    v0 = WFX.camera_view(0.0, 3.0, "hold", {"mode": "hold", "zoom": 1.0}, 1280, 720, 1280, 720)
    fr0 = WFX.part_frames_at_cam(part, 0.0, v0["kw"], v0["kh"], v0["cx"], v0["cy"],
                                 sx=1.0, sy=1.0, W=1280, H=720)
    check(fr0 and fr0[0][1] == 470 and fr0[0][2] == 260, "정지 컷 — 패치 원좌표 그대로",
          f"{(fr0[0][1], fr0[0][2]) if fr0 else None}")
    v1 = WFX.camera_view(0.0, 3.0, "hold", {"mode": "hold", "zoom": 1.0}, 1280, 960, 1280, 720)
    fr1 = WFX.part_frames_at_cam(part, 0.0, v1["kw"], v1["kh"], v1["cx"], v1["cy"],
                                 sx=1.0, sy=960 / 720.0, W=1280, H=720)
    check(fr1 and abs(fr1[0][2] - 260) <= 1, "4:3 기준판에서도 y 위치 보존(좌표계 변환)",
          f"y={fr1[0][2] if fr1 else None} (기대 260)")
    fr2 = WFX.part_frames_at_cam(part, 0.0, 1.0, 1.0, 900, 0, sx=1.0, sy=1.0, W=1280, H=720)
    check(not fr2, "화면 완전히 밖인 패치는 그리지 않음", f"{len(fr2)}개")
    fr3 = WFX.part_frames_at_cam(part, 0.0, 1.0, 1.0, 520, 0, sx=1.0, sy=1.0, W=1280, H=720)
    check(bool(fr3) and fr3[0][1] == 0 and fr3[0][0].width == 150,
          "화면에 걸친 패치는 프레임 안쪽만 남김", f"{(fr3[0][1], fr3[0][0].width) if fr3 else None}")
    va = WFX.camera_view(0.0, 3.0, "push", {"mode": "push", "zoom_from": 1.0, "zoom_to": 1.5}, 1280, 720, 1280, 720)
    vb = WFX.camera_view(3.0, 3.0, "push", {"mode": "push", "zoom_from": 1.0, "zoom_to": 1.5}, 1280, 720, 1280, 720)
    check(abs(vb["z"] - 1.5) < 1e-6, "zoom_from/zoom_to 별칭 인정", f"z {va['z']:.2f}→{vb['z']:.2f}")

    print("── 7. check_patch_camera ──")
    try:
        from PIL import ImageDraw, ImageFilter
        import random
        bg = Image.new("RGB", (1280, 720), (30, 40, 60))
        d = ImageDraw.Draw(bg)
        d.ellipse((520, 120, 760, 420), fill=(255, 255, 255))
        for yy in range(0, 720, 24):
            d.line((0, yy, 1280, yy), fill=(60 + yy % 90, 50, 90))
        random.seed(7)
        for _ in range(6000):
            d.point((random.randrange(1280), random.randrange(720)),
                    fill=(random.randrange(256), random.randrange(256), random.randrange(256)))
        bg.save(tmp / "bg.png")
        box = (384, 252, 584, 408)
        crop = Image.open(tmp / "bg.png").crop(box).convert("RGBA")
        mask = Image.new("L", crop.size, 0)
        ImageDraw.Draw(mask).ellipse((30, 26, 170, 130), fill=255)
        crop.putalpha(mask.filter(ImageFilter.GaussianBlur(14)))
        crop.save(tmp / "patch.png")

        def scene(xr: float, cam: dict, wr: float = 200 / 1280.0, follow: bool = True) -> dict:
            return {"id": "S01", "text": "입이 움직이는 장면입니다.", "seconds": 3.0,
                    "image": str(tmp / "bg.png"),
                    "parts": [{"id": "mouth", "x_ratio": xr, "y_ratio": 0.35, "w_ratio": wr,
                               "variants": [{"src": str(tmp / "patch.png"), "from": 0.0}]}],
                    "parts_follow_camera": follow, "camera": cam}

        def run(scs: list[dict]) -> dict:
            return Q.check_patch_camera(Q.normalize_job(
                {"title": "패치 검사", "resolution": "720p", "fps": 20, "sub_style": "underline",
                 "highlight_numbers": True, "speaker_color": "#8A3E4A", "scenes": scs}))

        r_ok = run([scene(384 / 1280.0, {"mode": "hold", "zoom": 1.0})])
        check(not r_ok["errors"], "정상 패치 → 통과", f"{r_ok['status']}")
        r_seam = run([scene(396 / 1280.0, {"mode": "hold", "zoom": 1.0})])
        check(any(e["type"] == "patch_seam" for e in r_seam["errors"]), "박스 12px 어긋남 → 오류")
        r_size = run([scene(384 / 1280.0, {"mode": "hold", "zoom": 1.0}, wr=0.10)])
        check(any(e["type"] == "patch_size" for e in r_size["errors"]), "PNG 200px vs 선언 128px → 오류")
        r_follow = run([scene(384 / 1280.0, {"mode": "punch", "zoom": 1.34,
                                             "focus_x": 0.48, "focus_y": 0.33}, follow=False)])
        check(any(e["type"] == "patch_follow" for e in r_follow["errors"]), "줌 컷인데 추종 꺼짐 → 오류")
        sc1 = scene(384 / 1280.0, {"mode": "hold", "zoom": 1.0})
        sc1["parts"].append({"id": "mouth2", "x_ratio": 396 / 1280.0, "y_ratio": 0.36,
                             "w_ratio": 200 / 1280.0,
                             "variants": [{"src": str(tmp / "patch.png"), "from": 0.0}]})
        r_ov = run([sc1])
        check(any(e["type"] == "patch_overlap" for e in r_ov["errors"]), "같은 자리 두 패치 → 겹침 오류")
    except Exception as e:  # noqa: BLE001
        check(False, "check_patch_camera 테스트 실행", f"{type(e).__name__}: {e}")

    print()
    if FAILS:
        print(f"❌ FAIL {len(FAILS)}건: " + " · ".join(FAILS))
        return 1
    print("✅ 모든 점검 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
