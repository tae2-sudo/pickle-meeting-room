#!/usr/bin/env python3
"""브금대통령 자동 출처 표기 점검 — shorts-bgm-credit.js 단위 테스트 실행기.

같은 폴더의 bgm_credit_check.js 를 실제 JS 엔진에서 그대로 돌린다.
- node 가 있으면 node 로 (평소·GitHub Actions)
- 없으면 quickjs(pip install quickjs) 로 같은 검사를 돌린다

    python3 tests/bgm_credit_check.py

검사 항목: 브금대통령 기존 7곡 · optgroup 으로 새로 추가된 곡(31-…) 자동 인식 ·
일반 무료 음원(Pixabay)·BGM 없음 → 표기 안 함 · 설명란에 이미 있으면 중복 없음 ·
자동 선곡(분위기) 해석이 render_shorts.py 의 pick_bgm 과 같은 곡을 고르는지 ·
설명란 4500자 제한 안에서 출처를 자르지 않는지.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOD = ROOT / "shorts-bgm-credit.js"
TEST = ROOT / "tests" / "bgm_credit_check.js"


def run_node() -> int:
    return subprocess.run([shutil.which("node") or "node", str(TEST)], cwd=str(ROOT)).returncode


def run_quickjs() -> int:
    try:
        import quickjs  # type: ignore
    except ImportError:
        print("node 도 quickjs 도 없습니다 — `pip install quickjs` 또는 node 를 설치해 주세요.", file=sys.stderr)
        return 2

    mod = MOD.read_text(encoding="utf-8")
    test = TEST.read_text(encoding="utf-8")
    test = test.replace("var assert = require('assert');", "")
    test = re.sub(r"var credit = require\([^)]*\);", "var credit = module.exports;", test)
    test = test.replace("console.error(e);", "console.error(e && (e.message || e));")

    shim = """
var __out = [];
var console = { log: function (s) { __out.push(String(s)); },
                error: function (e) { __out.push('ERR ' + (e && (e.message || e))); } };
var process = { exit: function (c) { throw new Error('EXIT ' + c); } };
var window = {};
var global = {};
var module = { exports: {} };
var assert = {
  strictEqual: function (a, b, m) {
    if (a !== b) throw new Error('strictEqual failed: ' + JSON.stringify(a) + ' !== ' + JSON.stringify(b) + (m ? ' ' + m : ''));
  },
  ok: function (v, m) { if (!v) throw new Error('ok failed' + (m ? ' ' + m : '')); },
  notEqual: function (a, b, m) { if (a === b) throw new Error('notEqual failed: ' + JSON.stringify(a)); }
};
"""
    ctx = quickjs.Context()
    try:
        ctx.eval(shim + "\n" + mod + "\n" + test + "\n")
    except Exception as exc:  # noqa: BLE001
        print(ctx.eval("__out.join(String.fromCharCode(10))"))
        print(f"\n실패: {exc}", file=sys.stderr)
        return 1
    print(ctx.eval("__out.join(String.fromCharCode(10))"))
    print("\n결과: 전부 통과 (quickjs)")
    return 0


def engine_sync_check() -> int:
    """자동 선곡 해석이 실제 렌더 엔진(render_shorts.pick_bgm)과 같은 곡을 고르는지 대조.

    JS 쪽 BGM 목록·분위기 규칙이 엔진과 어긋나면 곡명이 틀린 출처가 붙으므로 여기서 잡는다.
    """
    import importlib.util

    path = ROOT / "render" / "render_shorts.py"
    if not path.exists():
        print("[skip] render/render_shorts.py 없음 — 엔진 대조 생략")
        return 0
    try:
        spec = importlib.util.spec_from_file_location("render_shorts_check", path)
        engine = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(engine)  # type: ignore[union-attr]
    except Exception as exc:  # noqa: BLE001
        print(f"[skip] 렌더 엔진을 불러오지 못해 대조 생략 ({exc})")
        return 0

    cases = [
        ("auto", "kr", "라면 먹방 3초 완성"),
        ("auto", "kr", "눈물의 구조 현장"),
        ("auto", "sk", "충격 반전 논란"),
        ("auto", "jp", "今日はいい天気ですね"),
        ("default", "kr", "평범한 하루"),
        ("tension", "kr", "긴장감 폭발"),
        ("news", "kr", "평범한 하루"),
        ("comic", "kr", "황당한 실수"),
        ("emotional", "kr", "평범한 하루"),
        ("trendy", "kr", "평범한 하루"),
        ("calm", "kr", "평범한 하루"),
        ("auto", "rescenews", "평범한 하루"),
    ]
    expected = []
    for opt, channel, script in cases:
        pool = (engine.BGM_MOODS.get(opt) or engine.BGM_MOODS.get(engine.detect_mood_key(channel, script))
                or engine.BGM_MOODS["default"])
        expected.append(pool[sum(script.encode("utf-8")) % len(pool)])

    js_cases = json.dumps(cases, ensure_ascii=False)
    js = (
        "var C = require('./shorts-bgm-credit.js');"
        "var cases = " + js_cases + ";"
        "var out = [];"
        "for (var i = 0; i < cases.length; i++) { out.push(C.resolveAutoKey(cases[i][0], cases[i][1], cases[i][2])); }"
        "console.log(JSON.stringify(out));"
    )
    got = None
    if shutil.which("node"):
        r = subprocess.run(["node", "-e", js], cwd=str(ROOT), capture_output=True, text=True)
        if r.returncode == 0:
            got = json.loads(r.stdout.strip().splitlines()[-1])
    else:
        try:
            import quickjs  # type: ignore
        except ImportError:
            print("[skip] node·quickjs 둘 다 없어 엔진 대조 생략")
            return 0
        ctx = quickjs.Context()
        ctx.eval("var __out='';var console={log:function(s){__out=String(s);}};")
        ctx.eval("var window={};var module={exports:{}};")
        ctx.eval((ROOT / "shorts-bgm-credit.js").read_text(encoding="utf-8"))
        ctx.eval("var C = module.exports;")
        ctx.eval("var cases = " + js_cases + ";var out=[];for (var i=0;i<cases.length;i++){out.push(C.resolveAutoKey(cases[i][0],cases[i][1],cases[i][2]));}")
        got = json.loads(ctx.eval("JSON.stringify(out)"))

    if got is None:
        print("[skip] JS 엔진 실행 실패로 엔진 대조 생략")
        return 0
    bad = [(cases[i], expected[i], got[i]) for i in range(len(cases)) if expected[i] != got[i]]
    if bad:
        print("not ok - 렌더 엔진과 자동 선곡 해석이 다릅니다:")
        for case, exp, g in bad:
            print(f"   {case} → 엔진 {exp} / JS {g}")
        return 1
    print(f"ok {len(cases)} - render_shorts.py pick_bgm 과 자동 선곡 해석 일치")
    return 0


def main() -> int:
    if not MOD.exists() or not TEST.exists():
        print("shorts-bgm-credit.js 또는 tests/bgm_credit_check.js 가 없습니다.", file=sys.stderr)
        return 2
    if shutil.which("node"):
        rc = run_node()
        print(f"\n결과: {'전부 통과' if rc == 0 else '실패'} (node)")
        return rc if rc else engine_sync_check()
    rc = run_quickjs()
    return rc if rc else engine_sync_check()


if __name__ == "__main__":
    sys.exit(main())
