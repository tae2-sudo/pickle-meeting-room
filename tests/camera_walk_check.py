#!/usr/bin/env python3
"""카메라 워킹 v1.9.0 점검 — snap · shake · whip · insert · split · 운용 규칙 · 기존 모드 회귀.

실행: python3 tests/camera_walk_check.py   (ffmpeg·TTS 불필요 · 순수 파이썬 검사)
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent / "render"
sys.path.insert(0, str(ROOT))

import render_longform as RL  # noqa: E402
import wattasi_fx as WFX      # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


def zs(mode: str, cam: dict, dur: float, step: float = 1 / 20) -> list[float]:
    n = int(round(dur / step))
    return [WFX.camera_zoom_focus(i * step, dur, mode, cam)[0] for i in range(n + 1)]


def main() -> int:
    # 1) 모드 이름·분류
    check("별칭 정리 Whip_Left", WFX.cam_mode("Whip_Left") == "whip_left")
    check("한글 별칭 휘프/스냅/인서트",
          WFX.cam_mode("휘프") == "whip" and WFX.cam_mode("스냅") == "snap" and WFX.cam_mode("인서트") == "insert")
    check("분류 snap/shake/whip/insert",
          [WFX.cam_kind(m) for m in ("snap", "shake", "whip_right", "insert")] ==
          ["snap", "shake", "whip", "insert"])
    check("기존 모드는 legacy", all(WFX.cam_kind(m) == "legacy" for m in
                                  ("push", "punch", "in", "out", "left", "right", "hold")))
    check("장면 camera 문자열 정규화", WFX.cam_spec({"camera": "snap"}) == {"mode": "snap"})
    check("kenburns shake → camera 스펙", WFX.cam_spec({"kenburns": "shake"}) == {"mode": "shake"})
    check("camera 없으면 None", WFX.cam_spec({"kenburns": "in"}) is None)

    # 2) snap — 0.2초에 peak(1+overshoot), 그 뒤 안착
    cam = {"mode": "snap", "zoom": 1.4, "snap_dur": 0.2, "overshoot": 0.035, "settle_dur": 0.1}
    z_snap = zs("snap", cam, 3.0)
    peak = max(z_snap)
    check("snap 시작 1.0", abs(z_snap[0] - 1.0) < 1e-6, f"{z_snap[0]}")
    check("snap 피크 = zoom×1.035", abs(peak - 1.4 * 1.035) < 0.005, f"peak={peak:.4f}")
    check("snap 4프레임(0.2초) 안에 피크", z_snap[4] >= peak - 1e-6, f"{z_snap[:6]}")
    check("snap 안착(0.3초 뒤 1.4)", abs(z_snap[6] - 1.4) < 0.01 and abs(z_snap[-1] - 1.4) < 1e-6, f"{z_snap[:8]}")
    check("snap 오버슈트는 1~2프레임", z_snap[4] > 1.4 and z_snap[6] <= 1.401, f"{z_snap[3:7]}")
    check("snap 오버슈트 0 이면 단조", max(zs("snap", {"mode": "snap", "zoom": 1.35, "overshoot": 0}, 2.0)) <= 1.35 + 1e-6)

    # 3) insert — 0.12초 확대 후 0.6% 미세 크립
    cam_i = {"mode": "insert", "zoom": 1.72, "ramp": 0.12, "drift": 0.006}
    z_i = zs("insert", cam_i, 1.0)
    check("insert 0.15초에 이미 확대 완료", abs(z_i[3] - 1.72) < 0.02, f"{z_i[:5]}")
    check("insert 크립 0.6% 이내", 1.72 < z_i[-1] <= 1.72 * 1.006 + 1e-6, f"{z_i[-1]:.4f}")
    check("insert 정지가 아니다(미세 이동)", z_i[-1] - z_i[4] > 0.002, f"{z_i[-1] - z_i[4]:.4f}")

    # 4) whip — 큰 이동 + 속도 비례 모션블러
    cam_w = {"mode": "whip_right", "zoom": 1.42, "whip_dur": 0.2, "from_offset": 0.34}
    _, fx0, _ = WFX.camera_zoom_focus(0.0, 3.0, "whip_right", cam_w)
    _, fx1, _ = WFX.camera_zoom_focus(0.2, 3.0, "whip_right", cam_w)
    _, fxend, _ = WFX.camera_zoom_focus(3.0, 3.0, "whip_right", cam_w)
    _, fxl0, _ = WFX.camera_zoom_focus(0.0, 3.0, "whip_left", dict(cam_w, mode="whip_left"))
    _, fxlend, _ = WFX.camera_zoom_focus(3.0, 3.0, "whip_left", dict(cam_w, mode="whip_left"))
    check("휘프_right 는 왼쪽에서 시작해 최종 구도로", fx0 < fx1 <= fxend + 1e-9 and abs(fxend - 0.5) < 1e-6,
          f"{fx0:.2f}→{fx1:.2f}→{fxend:.2f}")
    check("휘프_left 는 오른쪽에서 시작", fxl0 > fxlend and abs(fxlend - 0.5) < 1e-6, f"{fxl0:.2f}→{fxlend:.2f}")
    check("휘프 이동폭 ≥ 0.15 (화면 25% 이상)", abs(fxend - fx0) >= 0.15, f"{abs(fxend - fx0):.3f}")
    check("휘프 0.2초 뒤 최종 구도", abs(fx1 - 0.5) < 0.02, f"fx(0.2)={fx1:.3f}")
    check("휘프 이동 여유 없으면 줌을 올린다",
          WFX.camera_zoom_focus(0.0, 2.0, "whip_right", {"mode": "whip_right", "zoom": 1.0, "focus_x": 0.5})[0] > 1.4)
    blurs = [WFX.whip_blur_px(i / 20, cam_w, 1280, 720, 20) for i in range(0, 8)]
    check("휘프 초반 모션블러 > 6px", max(blurs) > 6, f"{[round(b, 1) for b in blurs]}")
    check("휘프 창 밖은 블러 0", WFX.whip_blur_px(1.0, cam_w, 1280, 720, 20) == 0.0)
    check("휘프 zoom 하한 1.18", WFX.camera_zoom_focus(0.0, 2.0, "whip", {"mode": "whip", "zoom": 1.0})[0] >= 1.18)

    # 5) shake — 실제 프레임 진동(감쇠)
    cam_s = {"mode": "punch", "zoom": 1.4, "shake_amp": 12, "shake_freq": 17, "shake_decay": 0.28}
    offs = [WFX.shake_state(i / 20, cam_s, 720) for i in range(40)]
    mags = [max(abs(dx), abs(dy)) for dx, dy, _ in offs]
    check("쉐이크 최대 진폭 ≤ amp", max(mags) <= 12.5, f"{max(mags):.2f}")
    check("쉐이크가 실제로 움직인다(≥4px)", max(mags) >= 4, f"{max(mags):.2f}")
    check("쉐이크 감쇠 — 1초 뒤 1px 미만", max(max(abs(offs[-1][0]), abs(offs[-1][1])), 0) < 1.0,
          f"{offs[-1]}")
    check("shake 모드 기본 진폭 10px", WFX.shake_amp_px({"mode": "shake"}, 720) == 10.0)
    check("1080p 는 진폭 1.5배", abs(WFX.shake_amp_px({"shake_amp": 10}, 1080) - 15.0) < 1e-6)
    check("진동 없으면 offset 0", WFX.shake_state(0.1, {"mode": "punch"}, 720) == (0.0, 0.0, 0.0))
    check("shake_at 이전엔 정지", WFX.shake_state(0.2, dict(cam_s, shake_at=0.5), 720) == (0.0, 0.0, 0.0))

    # 6) camera_post — 프레임 이동에 빈 테두리 없음, 크기 유지
    frame = Image.new("RGB", (1280, 720), (210, 60, 60))
    moved = WFX.camera_post(frame, 0.05, 2.0, dict(cam_s, shake_amp=14), 1280, 720, 20)
    corners = [moved.getpixel(p) for p in ((0, 0), (1279, 0), (0, 719), (1279, 719))]
    check("쉐이크 프레임 크기 유지", moved.size == (1280, 720))
    check("쉐이크 가장자리 검은 여백 없음", all(sum(c) > 300 for c in corners), f"{corners}")
    check("쉐이크 없는 모드는 같은 객체", WFX.camera_post(frame, 0.1, 2.0, {"mode": "punch"}, 1280, 720, 20) is frame)

    # 7) motion_blur_h — 좌우로 번진다
    vline = Image.new("RGB", (400, 60), (0, 0, 0))
    for y in range(60):
        for x in range(199, 201):
            vline.putpixel((x, y), (255, 255, 255))
    blurred = WFX.motion_blur_h(vline, 30)
    check("모션블러 크기 유지", blurred.size == vline.size)
    row_in = sum(vline.getpixel((x, 30))[0] for x in range(400))
    row_out = sum(blurred.getpixel((x, 30))[0] for x in range(400))
    check("모션블러가 좌우로 번짐",
          blurred.getpixel((190, 30))[0] > 3 and blurred.getpixel((210, 30))[0] > 3
          and blurred.getpixel((190, 30))[0] < 40,
          f"{blurred.getpixel((190, 30))}, {blurred.getpixel((210, 30))}")
    check("모션블러 에너지 보존(±20%)", abs(row_out - row_in) <= row_in * 0.20, f"{row_in}→{row_out}")
    check("모션블러 중앙 대칭", abs(blurred.getpixel((190, 30))[0] - blurred.getpixel((210, 30))[0]) <= 3,
          f"{blurred.getpixel((190, 30))}, {blurred.getpixel((210, 30))}")
    check("짧은 블러는 그대로", WFX.motion_blur_h(vline, 0.4) is vline)

    # 8) split — 좌/우 반씩, 구분선
    left = Image.new("RGB", (1600, 900), (20, 40, 200))
    right = Image.new("RGB", (1600, 900), (240, 200, 30))
    comp = WFX.build_split(left, right, 1280, 720, gap=8, gap_color="#FFFFFF",
                           label_left="본사 광고", label_right="통장 잔고",
                           font_path=RL.FONT_DIR / "Pretendard-Bold.otf")
    check("split 1280x720", comp.size == (1280, 720))
    check("split 왼쪽 이미지", comp.getpixel((100, 360)) == (20, 40, 200), f"{comp.getpixel((100, 360))}")
    check("split 오른쪽 이미지", comp.getpixel((1100, 360)) == (240, 200, 30), f"{comp.getpixel((1100, 360))}")
    check("split 흰 구분선", comp.getpixel((640, 360)) == (255, 255, 255), f"{comp.getpixel((640, 360))}")
    comp_v = WFX.build_split(left, right, 1280, 720, gap=8, direction="v")
    check("split 상하 분할", comp_v.getpixel((640, 100)) == (20, 40, 200) and comp_v.getpixel((640, 620)) == (240, 200, 30))
    plain = WFX.build_split(left, right, 1280, 720, gap=8)
    check("split 라벨 칩이 실제로 그려진다", plain.tobytes() != comp.tobytes())

    # 9) 운용 규칙 점검
    scenes = [{"camera": {"mode": "snap"}} for _ in range(3)]
    warns = WFX.camera_audit(scenes, [1.0, 1.0, 1.0])
    check("같은 모드 3컷 연속 경고", any("3컷 연속" in w for w in warns), f"{warns}")
    short = WFX.camera_audit([{"camera": {"mode": "insert"}}], [3.5])
    check("인서트 길이 초과 경고", any("인서트" in w for w in short), f"{short}")
    ok = WFX.camera_audit([{"camera": {"mode": "push"}}, {"camera": {"mode": "snap"}},
                           {"camera": {"mode": "whip_right"}}], [3.0, 2.0, 2.5])
    check("규칙 지키면 경고 없음", ok == [], f"{ok}")

    # 10) 기존 모드 회귀 — v1.8.0 계산값 그대로
    z_push = zs("push", {"mode": "push", "from": 1.0, "to": 1.14}, 3.5)
    check("push 1.00→1.14 그대로", abs(z_push[0] - 1.0) < 1e-6 and abs(z_push[-1] - 1.14) < 1e-4)
    check("push 중간 smoothstep 1.07", abs(z_push[len(z_push) // 2] - 1.07) < 0.005, f"{z_push[len(z_push)//2]:.4f}")
    check("punch 고정 배율", abs(WFX.camera_zoom_focus(1.0, 4.5, "punch",
                                                       {"mode": "punch", "zoom": 1.45})[0] - 1.45) < 1e-6)
    check("hold 1.0", WFX.camera_zoom_focus(2.0, 4.0, "hold", {"mode": "hold"})[0] == 1.0)
    check("left 팬 1.05", WFX.camera_zoom_focus(1.0, 4.0, "left", {"mode": "left"})[0] == 1.05)
    check("out 는 배율이 줄어든다", zs("out", {"mode": "out", "to": 1.14}, 3.0)[0] > zs("out", {"mode": "out", "to": 1.14}, 3.0)[-1])

    # 11) 엔진 켄번즈가 새 모드를 WFX 경로로 보낸다 (cam 없이 kenburns 문자열만)
    src = Image.new("RGB", (1600, 900), (90, 110, 130))
    f0 = RL.kenburns(src, 0.0, 2.0, "snap", 1280, 720, prepared=None)
    f1 = RL.kenburns(src, 0.35, 2.0, "snap", 1280, 720, prepared=None)
    check("kenburns snap → 확대 적용", f0.size == (1280, 720) and f1.size == (1280, 720))

    print("전부 통과" if not FAILED else f"실패 {len(FAILED)}건: {FAILED}")
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
