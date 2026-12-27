#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2인 애니(duo) 라우트 회귀 가드 — render/tablet_render_server.py 백업본 확인 (2026-12-27).

실행: python3 render/check_duo_route.py   (외부 의존 없음 · 네트워크 호출 없음)

왜 있나
  · 12-26 2인 애니 엔진(render_duo_anime.py)과 duo 라우트가 태블릿에만 있고 GitHub 백업이 없었다.
  · GitHub 것을 태블릿에 덮어쓰기 전에 이 가드를 돌려, duo-anime 기능이 빠진 구사본으로
    회귀하지 않게 막는다. (실패 = exit 1 → 덮어쓰지 말 것)

검사 항목
  1. render/tablet_render_server.py 존재
  2. feats 에 "duo-anime" 등록
  3. POST /render-duo-anime 라우트
  4. KIND_DUO · build_duo_job() · _health files.render_duo_anime.py
  5. render/render_duo_anime.py 존재 · VERSION · --selftest
"""
from __future__ import annotations

import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
SRV = HERE / "tablet_render_server.py"
DUO = HERE / "render_duo_anime.py"

FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


def main() -> int:
    srv = SRV.read_text(encoding="utf-8") if SRV.exists() else ""
    check("render/tablet_render_server.py 존재", bool(srv), f"{len(srv):,}B")
    check("duo-anime feature 등록", 'feats.append("duo-anime")' in srv)
    check("/render-duo-anime 라우트", 'p == "/render-duo-anime"' in srv)
    check("KIND_DUO 정의", 'KIND_DUO = "duo_anime"' in srv)
    check("build_duo_job() 정의", "def build_duo_job(" in srv)
    check("_health engine.files.render_duo_anime.py", '"render_duo_anime.py": (eng / "render_duo_anime.py").exists()' in srv)

    duo = DUO.read_text(encoding="utf-8") if DUO.exists() else ""
    check("render/render_duo_anime.py 존재", DUO.exists() and DUO.stat().st_size > 10000,
          f"{DUO.stat().st_size if DUO.exists() else 0:,}B")
    check("render_duo_anime.py VERSION·--selftest", 'VERSION = "' in duo and "--selftest" in duo and "def selftest(" in duo)

    print()
    if FAILED:
        print(f"❌ {len(FAILED)}건 실패 — duo 라우트가 빠진 구사본입니다. 태블릿에 덮어쓰지 마세요.")
        return 1
    print("✅ duo 라우트 회귀 가드 ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
