#!/usr/bin/env python3
"""와따씨식 롱폼 엔진 확장(v1.8.0) 점검 — 색 분기·스탬프·표정 파츠·카메라·UI 목업.

실행: python3 tests/wattasi_fx_check.py   (ffmpeg·TTS 불필요 · 순수 파이썬 검사)
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent / "render"
sys.path.insert(0, str(ROOT))

import render_longform as RL     # noqa: E402
import underline_subtitles as UL  # noqa: E402
import wattasi_fx as WFX         # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


def main() -> int:
    # 1) 자막 역할 테마 색값
    theme = WFX.build_caption_theme({"sub_theme": "wattasi"})
    check("sub_theme wattasi → 테마 3역할", sorted(theme or {}) == ["dialogue", "ending", "narration"])
    check("내레이션 하늘색 #A1DEF9", WFX.hex_rgb(theme["narration"]["text"]) == (161, 222, 249))
    check("엔딩 노랑 #F8E762", WFX.hex_rgb(theme["ending"]["text"]) == (248, 231, 98))
    check("역할 별칭", WFX.norm_role("내레이션") == "narration" and WFX.norm_role("대화") == "dialogue"
          and WFX.norm_role("엔딩 카피") == "ending")
    ov = WFX.speaker_overrides({"speaker_colors": {"나": "#00FF00"}}, True)
    check("기본 화자색 아내 분홍·나 노랑 + 덮어쓰기",
          ov.get("아내") == "#F198A7" and ov.get("나") == "#00FF00" and ov.get("남편") == "#FEE348")

    # 2) 밑줄 자막 역할 색 — 내레이션·대화·엔딩
    st_n = RL._role_caption_style("narration", theme, "", None, ov)
    check("내레이션 글자·밑줄 하늘색", st_n and st_n["text"] == (161, 222, 249) and st_n["band"] == (161, 222, 249))
    check("내레이션 칩 없음", st_n and st_n["chip"] is False)
    st_d = RL._role_caption_style("dialogue", theme, "아내", None, ov)
    check("대화 흰 글자 + 아내 분홍 밑줄·칩",
          st_d and st_d["text"] == (255, 255, 255) and st_d["band"] == (241, 152, 167) and st_d["chip"] is True)
    st_e = RL._role_caption_style("ending", theme, "", None, ov)
    check("엔딩 글자·밑줄 노랑", st_e and st_e["text"] == (248, 231, 98) and st_e["band"] == (248, 231, 98))
    # 숫자만 노란색 강조 — 부분 토큰 (2026-12-14 guide_numhl 규칙: 아라비아 + 한글 수사)
    segs = UL.num_segments("이번 달 카드값, 695만 원이래.")
    yellow = "".join(s for s, isn in segs if isn)
    check("부분 숫자 강조 '695만 원'", "695만 원" in yellow, repr(segs))
    check("나머지 글자는 숫자 아님", "카드값" in "".join(s for s, isn in segs if not isn))
    # 실제 블록 그리기 — 예전 기본값과 새 역할 색 모두 그려져야 한다
    b_old = UL.build_block("이번 달 카드값, 695만 원이래.", "아내", UL.assign_colors(["아내"]).get("아내"), 900, 56)
    b_new = UL.build_block("이번 달 카드값, 695만 원이래.", "아내", st_d["accent"], 900, 56,
                           text_color=st_d["text"], num_color=st_d["num"], band_color=st_d["band"])
    check("밑줄 블록 렌더(기본·역할색)", b_old.width > 40 and b_new.width > 40 and b_old.size == b_new.size)
    b_nar = UL.build_block("결제일이 지났습니다.", None, st_n["accent"], 900, 56,
                           text_color=st_n["text"], num_color=st_n["num"], band_color=st_n["band"])
    check("내레이션 밑줄 블록 렌더", b_nar.width > 40)

    # 3) 카메라 — 푸시인 100→112% · 펀치인 크롭
    z0, fx, fy = WFX.camera_zoom_focus(0.0, 3.5, "push", {"mode": "push", "from": 1.0, "to": 1.12})
    z1, _, _ = WFX.camera_zoom_focus(3.5, 3.5, "push", {"mode": "push", "from": 1.0, "to": 1.12})
    check("푸시인 시작 1.00 → 끝 1.12", abs(z0 - 1.0) < 1e-6 and abs(z1 - 1.12) < 1e-4)
    zp, fx2, fy2 = WFX.camera_zoom_focus(1.0, 4.5, "punch",
                                         {"mode": "punch", "zoom": 1.45, "focus_x": 0.42, "focus_y": 0.38})
    check("펀치인 크롭 배율·중심", abs(zp - 1.45) < 1e-6 and fx2 == 0.42 and fy2 == 0.38)

    # 4) 스탬프 팝인
    stamp = WFX.prepare_stamp({"text": "695만 원", "at": 0.3, "dur": 1.5, "size": 0.16}, 1280, 720,
                              RL.FONT_DIR / "Pretendard-Bold.otf", RL.FONT_DIR / "Pretendard-Black.otf")
    check("스탬프 준비", stamp is not None and stamp["img"].width > 100)
    check("스탬프 시작 전엔 없음", WFX.stamp_frame(stamp, 0.1, 3.5) is None)
    fr_mid = WFX.stamp_frame(stamp, 0.33, 3.5)   # 팝 시작 직후 — 아직 1.0배보다 작다
    fr_over = WFX.stamp_frame(stamp, 0.45, 3.5)  # ease-out-back 오버슈트 — 1.0배보다 살짝 크다
    fr_full = WFX.stamp_frame(stamp, 1.0, 3.5)   # 안착
    check("스탬프 팝인 시작 피크", fr_mid is not None and fr_mid[0].width < fr_full[0].width)
    check("스탬프 팝인 오버슈트", fr_over is not None and fr_over[0].width >= fr_full[0].width)
    check("스탬프 안착 프레임", fr_full is not None and fr_full[0].width == stamp["img"].width)

    # 5) 고정좌표 표정 파츠 — variants 가 같은 좌표·크기인지, 시각에 따라 교체되는지
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        a = Image.new("RGBA", (120, 70), (255, 0, 0, 255))
        b = Image.new("RGBA", (120, 70), (0, 0, 255, 255))
        pa, pb = td / "a.png", td / "b.png"
        a.save(pa)
        b.save(pb)

        def resolve(src, work, idx, w, h):
            return Path(src)

        part = WFX.prepare_part({
            "id": "eyes", "x_ratio": 0.5, "y_ratio": 0.4, "w_ratio": 0.2,
            "variants": [{"src": str(pa), "from": 0.0, "to": 1.0},
                         {"src": str(pb), "from": 1.0}],
        }, td, resolve, 0, 1280, 720)
        check("파츠 준비", part is not None and len(part["variants"]) == 2)
        v0, v1 = part["variants"]
        check("파츠 두 변형 좌표·크기 완전 동일(편차 0px)",
              (v0["x"], v0["y"], v0["img"].size) == (v1["x"], v1["y"], v1["img"].size))
        f_before = WFX.part_frames_at(part, 0.5)
        f_after = WFX.part_frames_at(part, 1.2)
        check("0.5초엔 첫 변형(빨강)", len(f_before) == 1 and f_before[0][0].getpixel((10, 10))[0] == 255)
        check("1.2초엔 둘째 변형(파랑)", len(f_after) == 1 and f_after[0][0].getpixel((10, 10))[2] == 255)
        check("교체 전후 좌표 동일", (f_before[0][1], f_before[0][2]) == (f_after[0][1], f_after[0][2]))

        # 6) UI 목업 — 모든 타입이 프레임을 돌려준다
        bg = Image.new("RGB", (1280, 720), (40, 44, 52))
        ctx = {"work": td, "resolve": resolve, "W": 1280, "H": 720, "fps": 20,
               "font_bold": RL.FONT_DIR / "Pretendard-Bold.otf",
               "font_black": RL.FONT_DIR / "Pretendard-Black.otf", "idx": 0, "bg_src": bg}
        content = td / "content.png"
        Image.new("RGB", (640, 360), (200, 120, 60)).save(content)
        specs = [
            {"type": "receipt", "title": "카드 이용 내역", "rows": [["카드값", "6,950,000원"]],
             "total": ["합계", "-8,400,000원"], "start": 0.1},
            {"type": "kakao", "title": "여보",
             "messages": [{"who": "me", "text": "정산 됐어?"}, {"who": "them", "name": "아내", "text": "또 다음 주래."}],
             "start": 0.1, "stagger": 0.3},
            {"type": "chart", "kind": "bars", "title": "월별 적자",
             "items": [{"label": "1개월", "value": -90, "display": "-90만 원"}], "start": 0.1},
            {"type": "chart", "kind": "flow", "items": [{"label": "내 카드"}, {"label": "쿠팡 정산"}], "start": 0.1},
            {"type": "chart", "kind": "timeline", "title": "타임라인",
             "items": [["0개월", "시작"], ["8개월", "-8,400만 원"]], "start": 0.1},
            {"type": "phone", "src": str(content), "start": 0.1, "tag": "광고", "skip": "광고 건너뛰기"},
        ]
        uis = WFX.prepare_uis(specs, ctx)
        check("UI 목업 6종 준비", len(uis) == 6, f"{len(uis)}개")
        for u, sp in zip(uis, specs):
            fr = u["frame"](1.2, 4.0)
            check(f"UI {sp['type']}/{sp.get('kind', '')} 프레임", fr is not None and fr[0].width > 10)
        phone = uis[-1]
        check("폰 목업 블러 배경", phone.get("full_bg") is not None and phone["full_bg"].size == (1280, 720))

        # 7) 오버레이 등장 모션
        dummy = Image.new("RGBA", (200, 100), (255, 255, 255, 255))
        im2, x2, y2 = WFX.overlay_anim({"x": 100, "y": 100, "start": 1.0, "anim": "pop", "anim_dur": 0.28},
                                       dummy, 1.05, 1280, 720)
        check("오버레이 pop 모션(초반 축소)", im2.width < dummy.width and x2 > 100)
        im3, x3, y3 = WFX.overlay_anim({"x": 100, "y": 100, "start": 1.0, "anim": "pop"}, dummy, 1.5, 1280, 720)
        check("오버레이 모션 종료 후 원상", im3.width == dummy.width and (x3, y3) == (100, 100))

    print("전부 통과" if not FAILED else f"실패 {len(FAILED)}건: {FAILED}")
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
