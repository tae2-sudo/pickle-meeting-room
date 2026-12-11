#!/usr/bin/env python3
"""태블릿 렌더 엔진 옵션 점검 — 예능 효과음 · 순간 효과 · 밑줄 자막 화자 색.

실행: python3 tests/fx_options_check.py   (ffmpeg 불필요 · 순수 파이썬 검사)
렌더 없이 옵션 해석·필터 문자열·색 배정·효과음 WAV 만 확인한다.
"""
from __future__ import annotations

import io
import struct
import sys
import wave
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "render"
sys.path.insert(0, str(ROOT))

import render_shorts as RS      # noqa: E402
import shorts_fx as FX          # noqa: E402
import underline_subtitles as UL  # noqa: E402

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))
    if not cond:
        FAILED.append(name)


def main() -> int:
    quiet = io.StringIO()

    # 1) 순간 효과 — 없으면 빈 문자열(기존 렌더와 완전히 동일한 그래프)
    check("hits 없음 → 빈 필터", RS.hits_vf(1240, []) == "")

    with redirect_stdout(quiet):
        vf = RS.hits_vf(1240, [{"t": 2.0, "type": "punch", "strength": 0.12},
                               {"t": 4.5, "type": "shake"},
                               {"t": 1.0, "type": "flash", "strength": 0.5}])
    check("punch → zoompan", "zoompan=z='min(1+" in vf and "s=1080x1240" in vf)
    check("punch 시각이 프레임식에 들어감", "abs(on/30.000-2.000)" in vf)
    check("shake → 1.06배 크롭 흔들림", "scale=1144:1314" in vf and "crop=1080:1240" in vf)
    check("flash → eq 프레임 평가", "eq=brightness=" in vf and "eval=frame" in vf)

    # 2) 효과음 지정 해석
    pts = RS._sfx_points({"sfx": [{"t": "0:03.2", "kind": "뾱"}, {"t": 9, "kind": "sparkle", "gain": 0.8}]})
    check("sfx 시각 파싱('0:03.2')", pts[0][0] == 3.2 and pts[0][1] == "뾱")
    check("sfx 순서 정렬", [p[0] for p in pts] == [3.2, 9.0])
    check("sfx 문자열 표기도 허용", RS._sfx_points({"sfx": "5.0:pop, 8.5:ding"})[1][1] == "ding")
    check("sfx 없음 → 빈 목록", RS._sfx_points({}) == [])

    hits = RS._fx_hits({"fx_hits": [{"t": 5.1, "type": "punch", "strength": 0.12, "dur": 0.28},
                                    {"t": "9.0", "type": "shake"}]})
    check("fx_hits 해석", hits[0]["strength"] == 0.12 and hits[1]["t"] == 9.0)

    # 3) 효과음 합성 — 이벤트가 없는 구간은 완전 무음이어야 한다
    tmp = Path("/tmp/_fx_check.wav")
    with redirect_stdout(quiet):
        FX.build_sfx_points([(1.0, "pop", 1.0), (3.0, "impact", 0.9)], 4.0, tmp, master=0.35)
    with wave.open(str(tmp)) as w:
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    vals = struct.unpack("<%dh" % (len(raw) // 2), raw)[::2]
    peak_hit = max(abs(v) for v in vals[int(1.0 * sr):int(1.3 * sr)]) / 32767
    peak_gap = max(abs(v) for v in vals[int(2.0 * sr):int(2.8 * sr)]) / 32767
    check("효과음이 지정 시각에 울림", peak_hit > 0.05, f"peak={peak_hit:.3f}")
    check("지정 밖 구간은 무음", peak_gap == 0.0, f"peak={peak_gap:.3f}")
    tmp.unlink(missing_ok=True)

    # 4) 밑줄 자막 — 멤버별 고정 색
    members = ["원이", "리브", "샤나", "미나미", "제나"]
    cols = UL.assign_colors(members)
    check("리센느 5인 색이 모두 다름", len({cols[m] for m in members}) == 5)
    check("원이=파스텔 피치", cols["원이"] == UL.CORAL)
    check("제나=파스텔 버터옐로우", cols["제나"] == UL.LEMON)
    check("등장 순서가 바뀌어도 같은 색", UL.assign_colors(list(reversed(members)))["샤나"] == cols["샤나"])
    check("모르는 이름도 결정적", UL.assign_colors(["낯선이"]) == UL.assign_colors(["낯선이"]))
    mixed = UL.assign_colors(members + ["김가수"])
    check("같은 화면의 모르는 이름도 색이 안 겹침",
          len(set(mixed.values())) == len(mixed), str(mixed))
    check("speaker_colors 로 덮어쓰기", UL.assign_colors(["원이"], {"원이": "#00FF00"})["원이"] == (0, 255, 0))
    try:
        check("화자 없음 → 밝은 기본색으로 그려짐", UL.build_block("안녕", None).size[0] > 0)
    except RuntimeError:
        print("SKIP  화자 없음 → 기본색 블록(이 환경에 굵은 폰트 없음)")

    # 5) 밝은 파스텔 배지 → 검은 글씨(가독성), 어두운 배지만 흰 글씨
    check("파스텔 옐로우 배지 글씨는 검정", UL.tag_text_color(UL.LEMON) == UL.INK)
    check("파스텔 피치 배지 글씨는 검정", UL.tag_text_color(UL.CORAL) == UL.INK)
    check("파스텔 민트 배지 글씨는 검정", UL.tag_text_color(UL.MINT) == UL.INK)
    check("어두운 배지 글씨는 흰색", UL.tag_text_color((40, 60, 90)) == UL.WHITE)
    check("리센느 5인 파스텔이 모두 밝음(luma>0.66)",
          all(UL._luma(c) > 0.66 for c in (UL.CORAL, UL.LAVENDER, UL.MINT, UL.SKY, UL.LEMON, UL.PINK)))

    print()
    if FAILED:
        print(f"{len(FAILED)}건 실패: {', '.join(FAILED)}")
        return 1
    print("전부 통과")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
