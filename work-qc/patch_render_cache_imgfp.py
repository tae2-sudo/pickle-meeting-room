#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render_longform.py 캐시 무효화 패치 (longform_qc v2.0.0 규칙 5).

장면 캐시 키가 `_spec_hash(str(sc["image"]))` — 이미지 '경로 문자열' 해시라서,
같은 경로의 이미지 파일만 바꾸면 옛 클립이 그대로 재사용된다.
이 패치: 이미지 지문(크기·mtime·앞 64KB sha1)을 meta 에 저장하고,
지문이 달라진 장면은 캐시를 버려 다시 그린다. (CACHE_VERSION 은 올리지 않아 기존 캐시는 유지)
"""
import hashlib
import shutil
import sys
import time
from pathlib import Path

ENGINE = Path.home() / "tablet-render/engine/render_longform.py"
MARK = "IMG_FP_PATCH"

HELPERS = '''

# ── IMG_FP_PATCH (2026-12-10, longform_qc v2.0.0 규칙 5) ──────────────────
#   캐시 키가 이미지 '경로' 기준이라 이미지 내용만 바꾸면 옛 클립이 재사용됐다.
#   이미지 지문(크기·mtime·앞 64KB sha1)으로 그 장면 캐시를 자동 무효화한다.
def _img_path(spec):
    s = str(spec or "").strip()
    if not s or s.startswith(("ai:", "data:", "http://", "https://")):
        return None
    try:
        return Path(s).expanduser()
    except Exception:  # noqa: BLE001
        return None


def _img_fp(spec) -> str:
    """이미지 지문 — 없거나 원격·인라인 이미지면 빈 문자열."""
    p = _img_path(spec)
    if not p or not p.is_file():
        return ""
    try:
        st = p.stat()
        h = hashlib.sha1()
        with open(p, "rb") as f:
            h.update(f.read(65536))
        return f"{st.st_size}:{int(st.st_mtime)}:{h.hexdigest()[:16]}"
    except Exception:  # noqa: BLE001
        return ""
'''

CACHE_CHECK = '''        # IMG_FP_PATCH — 이미지가 바뀐 장면은 캐시를 버린다(옛 클립 재사용 금지)
        if hit:
            _fp_now = _img_fp(sc.get("image"))
            _fp_old = str(hit.get("imgfp") or "")
            _stale = False
            if _fp_now and _fp_old and _fp_now != _fp_old:
                _stale = True
            elif _fp_now and not _fp_old:      # 이 패치 이전에 저장된 캐시
                try:
                    _clip = Path(hit.get("dir") or "") / "scene.mp4"
                    _ip = _img_path(sc.get("image"))
                    if _clip.exists() and _ip and _ip.exists() and \\
                            _ip.stat().st_mtime > _clip.stat().st_mtime + 1.0:
                        _stale = True
                except Exception:  # noqa: BLE001
                    pass
            if _stale:
                log(f"[cache] scene {i+1} 이미지 변경 감지 → 캐시 무효화(다시 그립니다)")
                hit = None
'''


def main() -> int:
    src = ENGINE.read_text(encoding="utf-8")
    if MARK in src:
        print("already patched")
        return 0
    n = 0

    # 1) 헬퍼 추가 — _spec_hash 바로 뒤
    anchor = 'def _spec_hash(spec: str) -> str:\n' \
             '    return hashlib.sha1(str(spec).encode("utf-8")).hexdigest()[:20] if spec else ""\n'
    if anchor not in src:
        print("FAIL: _spec_hash 앵커 없음")
        return 2
    src = src.replace(anchor, anchor + HELPERS, 1)
    n += 1

    # 2) 캐시 조회 직후 이미지 지문 확인
    anchor2 = '        hit = cache_get(croot, "scene", vkey)\n'
    if anchor2 not in src:
        print("FAIL: cache_get 앵커 없음")
        return 2
    src = src.replace(anchor2, anchor2 + CACHE_CHECK, 1)
    n += 1

    # 3) 캐시 저장 meta 에 지문 기록
    anchor3 = '            "img_missing": bool(str(sc.get("image") or "").startswith("ai:")) and img_fail["n"] > 0,\n'
    if anchor3 not in src:
        print("FAIL: cache_put meta 앵커 없음")
        return 2
    src = src.replace(anchor3, anchor3 + '            "imgfp": _img_fp(sc.get("image")),\n', 1)
    n += 1

    compile(src, str(ENGINE), "exec")          # 문법 검사 먼저 — 깨진 파일을 쓰지 않는다
    bak = ENGINE.with_name(f"render_longform.py.bak-imgfp-{time.strftime('%Y%m%d-%H%M')}")
    shutil.copyfile(ENGINE, bak)
    ENGINE.write_text(src, encoding="utf-8")
    print(f"patched {n}곳 · backup={bak.name} · bytes={ENGINE.stat().st_size}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
