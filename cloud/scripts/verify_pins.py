#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""디코드·색공간·폰트·의존성 버전 고정 검증 (E6/P24 · P42)

  pins.json 과 실제 러너 환경(ffmpeg 버전, Pillow/numpy, 폰트 sha256, 엔진 sha256)을 대조.
  불일치 → exit 1 (워크플로 하드 FAIL → 클라이언트가 태블릿 8788 로 자동 폴백).

사용:
  python3 verify_pins.py --pins cloud/pins.json --repo-root .
  python3 verify_pins.py --pins cloud/pins.json --repo-root . --no-ffmpeg   # 로컬 단위 테스트용
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# cloud_deps.sh 가 캐시/프리빌드하는 기본 위치 (같은 스텝에서 env export 없이도 찾도록 자동 탐색)
DEPS_HOME = Path.home() / ".cloud_render"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def verify(pins: dict, repo_root: Path, check_ffmpeg: bool = True,
           check_python: bool = True) -> dict:
    problems: list[str] = []
    checks: dict = {}

    if check_ffmpeg:
        want = str(pins.get("ffmpeg_version") or "")
        if want:
            exe = shutil.which("ffmpeg")
            env = None
            if not exe:
                cand = DEPS_HOME / "ffmpeg-prefix" / "bin" / "ffmpeg"
                if cand.exists():
                    exe = str(cand)
                    env = dict(os.environ)
                    libdir = str(cand.parent.parent / "lib")
                    env["LD_LIBRARY_PATH"] = libdir + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
            if not exe:
                problems.append("ffmpeg 없음")
            else:
                r = subprocess.run([exe, "-version"], capture_output=True, text=True, env=env)
                line = (r.stdout or "").splitlines()[0] if r.stdout else ""
                ok = want in line
                checks["ffmpeg"] = {"want": want, "got": line[:120], "ok": ok}
                if not ok:
                    problems.append(f"ffmpeg 버전 불일치: want {want} / got {line[:80]}")

    if check_python:
        try:
            import PIL  # noqa: F401
            import numpy  # noqa: F401
        except Exception:  # noqa: BLE001 — 캐시 프리빌드(pylib) 자동 탐색 1회
            lib = DEPS_HOME / "pylib"
            if lib.is_dir() and str(lib) not in sys.path:
                sys.path.insert(0, str(lib))
        try:
            import PIL  # noqa: F401
            import numpy  # noqa: F401
            pil_v, np_v = PIL.__version__, numpy.__version__
        except Exception as e:  # noqa: BLE001
            pil_v = np_v = None
            problems.append(f"Pillow/numpy import 실패: {e}")
        for key, got in (("pillow", pil_v), ("numpy", np_v)):
            want = str(pins.get(key) or "")
            ok = (got == want)
            checks[key] = {"want": want, "got": got, "ok": ok}
            if want and not ok:
                problems.append(f"{key} 버전 불일치: want {want} / got {got}")

    for rel, want in (pins.get("fonts") or {}).items():
        fp = repo_root / rel
        ok = fp.exists() and sha256_file(fp) == want
        checks[f"font:{rel}"] = {"ok": ok}
        if not ok:
            problems.append(f"폰트 sha256 불일치/없음: {rel}")

    for rel, want in (pins.get("engine_sha256") or {}).items():
        if not isinstance(want, str) or want.startswith("SET_AT_DEPLOY") or len(want) != 64:
            checks[f"engine:{rel}"] = {"ok": None, "note": "SET_AT_DEPLOY (미고정 — 배포 시 기록)"}
            continue
        fp = repo_root / rel
        ok = fp.exists() and sha256_file(fp) == want
        checks[f"engine:{rel}"] = {"ok": ok}
        if not ok:
            problems.append(f"엔진 sha256 불일치/없음: {rel}")

    return {"ok": not problems, "problems": problems, "checks": checks}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="클라우드 러너 핀(ffmpeg/Pillow/numpy/폰트/엔진) 검증")
    ap.add_argument("--pins", required=True)
    ap.add_argument("--repo-root", default=".")
    ap.add_argument("--no-ffmpeg", action="store_true")
    ap.add_argument("--no-python", action="store_true")
    a = ap.parse_args(argv)
    pins = json.loads(Path(a.pins).read_text(encoding="utf-8"))
    rep = verify(pins, Path(a.repo_root), check_ffmpeg=not a.no_ffmpeg, check_python=not a.no_python)
    if rep["ok"]:
        print(f"[verify_pins] PASS — {sum(1 for c in rep['checks'].values() if c.get('ok'))} pins ok")
    else:
        print("[verify_pins] FAIL", file=sys.stderr)
        for p in rep["problems"]:
            print("  - " + p, file=sys.stderr)
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
