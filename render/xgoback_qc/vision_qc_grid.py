#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🔍 『엑스의 고백』 QC 그리드 Gemini Vision 자동 검수 (xgoback_qc).

생성된 QC 그리드 이미지(JPG/PNG)를 무료 Gemini Vision API 로 점검해 5항목 판정을
JSON + Markdown 리포트로 남긴다.

  1. bg_tone_match         업종·이야기 대비 배경 톤 적합성 (PC방인데 파스텔 베이지인지)
  2. location_consistency  동일 장소 배경·레이아웃·색감·조명 일관성
  3. era_modern_props      시대감·핵심 소품 현대 한국 고증 (80년대 구멍가게·구형 PC 여부)
  4. expression_diversity  주인공 표정 다양성 (같은 무표정 복붙 여부, 4컷 이상 반복)
  5. stamp_visual_points   핵심 스탬프/시각 포인트 존재 여부

키 풀: `downloads/api-backup/keys.json`(또는 keys-*.json 최신) 의 gemini_pool.order 순서로
로테이션한다. 키 값은 화면·리포트·로그 어디에도 출력하지 않는다(슬롯 이름만 표시).

CLI:
  python3 render/xgoback_qc/vision_qc_grid.py grid.jpg \\
      --episode EP15 --business-type "PC방" --expected-tone dark_slate \\
      --era "2026 대한민국 현대" --out report.json --md report.md
  ... --tiles 2        # 세로로 2장 잘라 나눠 보고 합친다(칸이 작아 안 보일 때)
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent

DEFAULT_MODELS = ["gemini-3.5-flash-lite", "gemini-4-hydrogen"]
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"

CHECK_KEYS = [
    "bg_tone_match",
    "location_consistency",
    "era_modern_props",
    "expression_diversity",
    "stamp_visual_points",
]

TONE_LABEL = {
    "bright_pastel": "bright_pastel (밝은 파스텔 — 밝고 가벼운 업종/이야기 전용)",
    "warm_daylight": "warm_daylight (따뜻한 낮 빛)",
    "dark_slate": "dark_slate (차분한 회청색·슬레이트 다크 — 밤/추락/현실)",
    "night_neon": "night_neon (밤 네온·모니터 빛)",
    "muted_real": "muted_real (저채도 현실 톤)",
    "sepia_retro": "sepia_retro (세피아 회상)",
}


# ── 키 풀 ───────────────────────────────────────────────────────────────────
def _keys_candidates(keys_path: str | None = None) -> list[Path]:
    cands: list[Path] = []
    if keys_path:
        p = Path(keys_path).expanduser()
        if p.is_dir():
            cands += sorted(p.glob("keys*.json"), reverse=True)
            cands.append(p / "keys.json")
        else:
            cands.append(p)
        return cands
    env = os.environ.get("XGOBACK_KEYS_JSON")
    if env:
        cands.append(Path(env).expanduser())
    dirs = [
        Path.cwd() / "downloads" / "api-backup",
        REPO / "downloads" / "api-backup",
        REPO.parent / "downloads" / "api-backup",
        Path("/workspace/downloads/api-backup"),
        Path.home() / "downloads" / "api-backup",
    ]
    for d in dirs:
        if d.is_dir():
            latest = sorted(d.glob("keys-*.json"))
            if latest:
                cands.append(latest[-1])
            cands.append(d / "keys.json")
    return cands


def load_gemini_keys(keys_path: str | None = None) -> list[dict]:
    """[{name, key, models}] — gemini_pool.order 순. 키 값은 밖으로 내보내지 않는다."""
    out: list[dict] = []
    seen: set[str] = set()

    def _push(name: str, key: str, models=None):
        k = (key or "").strip()
        if not k or k in seen:
            return
        seen.add(k)
        out.append({"name": name, "key": k, "models": list(models or [])})

    # 환경변수 단독 키 (keys.json 이 없는 환경)
    for envn in ("GEMINI_API_KEY", "GEMINI_TTS_KEY"):
        v = os.environ.get(envn)
        if v:
            _push(envn, v, DEFAULT_MODELS)

    for f in _keys_candidates(keys_path):
        if not f.exists():
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(data, dict):
            continue
        order = []
        gp = data.get("gemini_pool")
        if isinstance(gp, dict) and isinstance(gp.get("order"), list):
            order = [str(x) for x in gp["order"]]
        names = order + [n for n in data.keys() if "gemini" in n.lower() and n not in order]
        for name in names:
            v = data.get(name)
            if isinstance(v, dict) and isinstance(v.get("api_key"), str):
                _push(name, v["api_key"], v.get("models") or [])
        if out:
            break
    return out


def exchange_keys(keys: list[dict]) -> list[dict]:
    """TTS 전용 키라도 먼저 시도하지 않도록 vision 후보 모델이 있는 키를 앞으로."""
    def _has_vision(k):
        ms = k.get("models") or []
        return any(m in DEFAULT_MODELS for m in ms) or not ms
    return sorted(keys, key=lambda k: (0 if _has_vision(k) else 1))


# ── 이미지 준비 ─────────────────────────────────────────────────────────────
def _prepare_tiles(img_path: Path, tiles: int = 1) -> list[tuple[bytes, str, str]]:
    """[(bytes, mime, 구간설명)] — tiles>1 이면 세로 밴드로 나눈다."""
    raw = img_path.read_bytes()
    mime = "image/png" if img_path.suffix.lower() == ".png" else "image/jpeg"
    if tiles <= 1:
        return [(raw, mime, "전체 그리드(한 장)")]
    from PIL import Image
    im = Image.open(img_path).convert("RGB")
    w, h = im.size
    out = []
    band = h / tiles
    for i in range(tiles):
        top = max(0, int(i * band - h * 0.015))
        bot = min(h, int((i + 1) * band + h * 0.015))
        crop = im.crop((0, top, w, bot))
        buf = io.BytesIO()
        crop.save(buf, format="JPEG", quality=92)
        out.append((buf.getvalue(), "image/jpeg", f"세로 {i + 1}/{tiles} 구간 (y {top}~{bot}px, 같은 열·행 순서 유지)"))
    return out


# ── 프롬프트 ────────────────────────────────────────────────────────────────
def build_prompt(args, tile_desc: str = "") -> str:
    tone = TONE_LABEL.get(args.expected_tone, args.expected_tone)
    checklist = ", ".join(args.props) if args.props else "(지정 없음 — 2026 한국 현대 실제 사양 기준으로 판단)"
    forbidden = ", ".join(args.forbidden) if args.forbidden else "(지정 없음 — 구형 PC·브라운관·80년대 외관·베이지 사무실 데스크톱 등)"
    beats = args.stamp_beats or "(지정 없음 — 큰 숫자 스탬프·충격 강조가 보이는지 여부)"
    grid_desc = args.grid_layout or "4열 그리드, 왼쪽→오른쪽, 위→아래 순으로 컷 번호(S01, S02 …)가 각 칸 왼쪽 위에 적혀 있음"
    return f"""너는 『엑스의 고백』 롱폼 시리즈(한국 실화형 워잭 그림체, 40대 한국인 주인공 '이나락')의 영상 품질 검수(QC) 담당이다.
아래 이미지는 편 {args.episode or '(미지정)'} 의 최종본 프레임을 모은 QC 그리드다. {grid_desc}. 이번에 본 구간: {tile_desc or '전체'}.
편 정보:
- 제목: {args.title or '(미지정)'}
- 업종: {args.business_type or '(미지정)'}
- 시대: {args.era}
- 의도한 배경 톤: {tone}
- 현대 소품 체크리스트: {checklist}
- 금지 묘사(구형/고물): {forbidden}
- 핵심 스탬프 비트: {beats}
- 태희님이 이전에 지적한 흔한 실패 예: PC방인데 파스텔 베이지 배경, PC방 아닌 사무실/식당처럼 보이는 홀, 2000년대 회색·베이지 구형 PC, 80년대 구멍가게 같은 외관, 주인공이 모든 컷에서 같은 무표정 얼굴, 핵심 숫자 스탬프 없음.

아래 5항목을 냉정하게 채점하라. 각 항목마다 verdict(PASS/WARN/FAIL), score(0~100), evidence(어느 컷인지 번호를 구체적으로), issues(짧은 목록)를 적는다.
1. bg_tone_match — 업종·이야기 분위기에 배경 톤이 맞는가? 의도한 톤({args.expected_tone})과 크게 어긋나면(예: 다크·추락물에 파스텔 베이지 일색) FAIL. 배경색이 모든 컷에서 파스텔/베이지로 똑같이 반복되는지도 본다.
2. location_consistency — 같은 장소(예: 주인공 가게/PC방 홀·카운터·외관)가 컷마다 같은 구조·레이아웃·색감·조명으로 그려졌는가? 컷마다 다른 가게처럼 보이면 FAIL/WARN.
3. era_modern_props — 시대감과 핵심 소품이 {args.era} 한국 현대 사양에 맞는가? 모니터·PC·의자·키보드·간판·외관을 확인하고, 구형 PC/브라운관/베이지 사무실/80년대 외관이 보이면 FAIL.
4. expression_diversity — 주인공 표정이 감정선에 따라 다양한가? 같은 무표정(neutral) 얼굴이 4컷 이상 반복되거나 표정 변화가 거의 없으면 FAIL.
5. stamp_visual_points — 본편 핵심 충격 지점에 큰 숫자 스탬프/강한 시각 포인트가 실제로 보이는가? (지정된 핵심 스탬프 비트가 그림 안의 간판·종이 글씨뿐이고 큰 스탬프가 없으면 WARN/FAIL)

반드시 아래 JSON 스키마 하나만 출력하라(설명 금지):
{{
  "overall_verdict": "PASS|WARN|FAIL",
  "summary": "2~3문장 요약",
  "checks": {{
    "bg_tone_match": {{"verdict": "PASS|WARN|FAIL", "score": 0, "evidence": ["..."], "issues": ["..."]}},
    "location_consistency": {{"verdict": "PASS|WARN|FAIL", "score": 0, "evidence": ["..."], "issues": ["..."]}},
    "era_modern_props": {{"verdict": "PASS|WARN|FAIL", "score": 0, "evidence": ["..."], "issues": ["..."]}},
    "expression_diversity": {{"verdict": "PASS|WARN|FAIL", "score": 0, "evidence": ["..."], "issues": ["..."]}},
    "stamp_visual_points": {{"verdict": "PASS|WARN|FAIL", "score": 0, "evidence": ["..."], "issues": ["..."]}}
  }},
  "detected_issues": [
    {{"type": "pastel_background|pc_bang_mismatch|old_pc|old_exterior|flat_face|no_stamp|location_inconsistent|other", "severity": "high|medium|low", "cuts": ["S01"], "desc": "..."}}
  ]
}}"""


# ── Gemini 호출 ─────────────────────────────────────────────────────────────
def _http_error_text(e: urllib.error.HTTPError) -> str:
    try:
        body = e.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        body = ""
    # 키가 URL 에는 있지만 본문에는 없음 — 그래도 혹시 모를 key= 패턴 제거
    body = re.sub(r"key=[A-Za-z0-9_\-]+", "key=***", body)
    return f"HTTP {e.code}: {body[:300]}"


def _extract_text(resp: dict) -> str:
    text = ""
    for c in resp.get("candidates") or []:
        for p in (c.get("content") or {}).get("parts") or []:
            text += p.get("text") or ""
    return text.strip()


def _parse_json(text: str) -> dict | None:
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:  # noqa: BLE001
        pass
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(t[i:j + 1])
        except Exception:  # noqa: BLE001
            return None
    return None


def call_gemini_vision(img_bytes: bytes, mime: str, prompt: str, keys: list[dict],
                       models: list[str] | None = None, timeout: int = 180) -> dict:
    """키 풀 로테이션으로 Gemini Vision 호출 → {result, model, key_slot, elapsed, attempts}."""
    models = models or DEFAULT_MODELS
    attempts: list[dict] = []
    t0 = time.time()
    ordered = exchange_keys(keys)
    for ki, k in enumerate(ordered):
        k_models = [m for m in models if (not k.get("models") or m in k["models"])] or models
        # 키가 명시한 모델이 우선
        pref = [m for m in models if m in (k.get("models") or [])]
        use_models = pref + [m for m in k_models if m not in pref] if pref else k_models
        b64 = base64.b64encode(img_bytes).decode()
        payload = {
            "contents": [{"parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime, "data": b64}},
            ]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 8192,
                                 "responseMimeType": "application/json"},
        }
        body = json.dumps(payload).encode("utf-8")
        for model in use_models:
            url = GEMINI_URL.format(model=model, key=k["key"])
            req = urllib.request.Request(url, data=body, headers={
                "Content-Type": "application/json", "User-Agent": "xgoback-qc/1.0"})
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    resp = json.loads(r.read().decode("utf-8", "replace"))
            except urllib.error.HTTPError as e:
                msg = _http_error_text(e)
                attempts.append({"key_slot": k["name"], "model": model, "error": msg})
                # 400(모델 문제)은 다음 모델, 429/403 은 다음 키로 넘기되 같은 키의 다른 모델도 시도
                continue
            except Exception as e:  # noqa: BLE001
                attempts.append({"key_slot": k["name"], "model": model, "error": f"{type(e).__name__}: {str(e)[:200]}"})
                continue
            text = _extract_text(resp)
            parsed = _parse_json(text)
            if parsed is None:
                attempts.append({"key_slot": k["name"], "model": model,
                                 "error": f"JSON 파싱 실패: {text[:200]}"})
                continue
            return {"result": parsed, "model": model, "key_slot": k["name"],
                    "elapsed_s": round(time.time() - t0, 2), "attempts": attempts}
    raise RuntimeError("Gemini Vision 호출 실패 — 모든 키/모델 시도 실패: "
                       + json.dumps(attempts[-4:], ensure_ascii=False))


# ── 결과 정리 ───────────────────────────────────────────────────────────────
_RANK = {"PASS": 0, "WARN": 1, "FAIL": 2}


def _norm_verdict(v) -> str:
    s = str(v or "").strip().upper()
    return s if s in _RANK else "WARN"


def merge_results(results: list[dict]) -> dict:
    """타일 여러 장 결과를 합친다 — 항목별로 가장 나쁜 판정·최저 점수, 근거·이슈 합침."""
    if len(results) == 1:
        return results[0]
    merged = {"summary": " / ".join(str(r.get("summary") or "") for r in results if r.get("summary")),
              "checks": {}, "detected_issues": []}
    for ck in CHECK_KEYS:
        items = [((r.get("checks") or {}).get(ck) or {}) for r in results]
        worst = max((_norm_verdict(i.get("verdict")) for i in items), key=lambda x: _RANK[x])
        scores = [float(i.get("score")) for i in items if isinstance(i.get("score"), (int, float))]
        merged["checks"][ck] = {
            "verdict": worst,
            "score": min(scores) if scores else None,
            "evidence": [e for i in items for e in (i.get("evidence") or [])][:16],
            "issues": [e for i in items for e in (i.get("issues") or [])][:12],
        }
    seen = set()
    for r in results:
        for it in r.get("detected_issues") or []:
            key = (it.get("type"), tuple(it.get("cuts") or []), it.get("desc"))
            if key in seen:
                continue
            seen.add(key)
            merged["detected_issues"].append(it)
    merged["overall_verdict"] = max((_norm_verdict(r.get("overall_verdict")) for r in results), key=lambda x: _RANK[x])
    return merged


def finalize(result: dict) -> dict:
    """모델이 overall_verdict 를 빠뜨렸거나 항목과 어긋나면 항목 기준으로 보정."""
    checks = result.get("checks") or {}
    worst = "PASS"
    for ck in CHECK_KEYS:
        v = _norm_verdict((checks.get(ck) or {}).get("verdict"))
        if _RANK[v] > _RANK[worst]:
            worst = v
    result["checks"] = {ck: (checks.get(ck) if isinstance(checks.get(ck), dict) else
                             {"verdict": "WARN", "score": None, "evidence": ["(응답 누락)"], "issues": []})
                        for ck in CHECK_KEYS}
    for ck in CHECK_KEYS:
        result["checks"][ck]["verdict"] = _norm_verdict(result["checks"][ck].get("verdict"))
    mv = _norm_verdict(result.get("overall_verdict"))
    result["overall_verdict"] = max([worst, mv], key=lambda x: _RANK[x])
    if not isinstance(result.get("detected_issues"), list):
        result["detected_issues"] = []
    for it in result["detected_issues"]:
        if not isinstance(it, dict):
            continue
        if not it.get("desc"):
            d = it.get("description") or it.get("message") or ""
            if not d and isinstance(it.get("issues"), list):
                d = "; ".join(str(x) for x in it["issues"] if x)
            it["desc"] = str(d)
        if not isinstance(it.get("cuts"), list):
            it["cuts"] = [it["cuts"]] if it.get("cuts") else []
    return result


def render_markdown(report: dict) -> str:
    meta = report.get("meta") or {}
    res = report.get("result") or {}
    lines = [
        f"# 🔍 『엑스의 고백』 QC 그리드 Vision 검수 — {meta.get('episode') or '(편 미지정)'}",
        "",
        f"- 이미지: `{meta.get('image')}` ({meta.get('image_size') and '×'.join(map(str, meta['image_size'])) or '?'})",
        f"- 업종 / 시대 / 기대 톤: **{meta.get('business_type')}** / {meta.get('era')} / `{meta.get('expected_tone')}`",
        f"- 모델: `{meta.get('model')}` · 키 슬롯 `{meta.get('key_slot')}` (값 비공개) · {meta.get('elapsed_s')}s"
        + (f" · 타일 {meta.get('tiles')}장" if (meta.get("tiles") or 1) > 1 else ""),
        f"- 종합 판정: **{(res.get('overall_verdict') or '?').upper()}**",
        f"- 요약: {res.get('summary') or ''}",
        "",
        "## 5항목 판정",
        "",
        "| 항목 | 판정 | 점수 | 근거 | 문제 |",
        "|---|---|---|---|---|",
    ]
    names = {
        "bg_tone_match": "① 배경 톤 적합성",
        "location_consistency": "② 동일 장소 일관성",
        "era_modern_props": "③ 시대감·현대 소품 고증",
        "expression_diversity": "④ 주인공 표정 다양성",
        "stamp_visual_points": "⑤ 핵심 스탬프·시각 포인트",
    }
    for ck in CHECK_KEYS:
        c = (res.get("checks") or {}).get(ck) or {}
        ev = "; ".join(str(x) for x in (c.get("evidence") or [])[:4]).replace("|", "/").replace("\n", " ")
        iss = "; ".join(str(x) for x in (c.get("issues") or [])[:4]).replace("|", "/").replace("\n", " ")
        sc = c.get("score")
        lines.append(f"| {names[ck]} (`{ck}`) | **{c.get('verdict')}** | {sc if sc is not None else '-'} | {ev} | {iss} |")
    lines += ["", "## 자동 감지 이슈", ""]
    issues = res.get("detected_issues") or []
    if not issues:
        lines.append("- (없음)")
    for it in issues:
        cuts = ", ".join(str(x) for x in (it.get("cuts") or [])[:12])
        lines.append(f"- **[{it.get('severity') or '?'}] {it.get('type') or 'issue'}**"
                     + (f" — 컷 {cuts}" if cuts else "") + f": {it.get('desc') or ''}")
    lines += ["", "_키 값은 어떤 파일·로그에도 남기지 않았습니다._", ""]
    return "\n".join(lines)


# ── 메인 ────────────────────────────────────────────────────────────────────
def run_vision_qc(img_path: Path, args, keys: list[dict] | None = None) -> dict:
    t0 = time.time()
    keys = keys if keys is not None else load_gemini_keys(args.keys)
    if not keys:
        raise RuntimeError("Gemini 키를 찾지 못했습니다 — --keys PATH 또는 downloads/api-backup/keys*.json 확인")
    tiles = _prepare_tiles(img_path, max(1, int(args.tiles or 1)))
    results, used, attempts = [], None, []
    for data, mime, desc in tiles:
        prompt = build_prompt(args, desc)
        r = call_gemini_vision(data, mime, prompt, keys, models=[args.model] if args.model else None)
        results.append(r["result"])
        used = (r["model"], r["key_slot"])
        attempts += r["attempts"]
        # 같은 요청은 다음 타일에도 같은 키/모델을 우선 쓰게 순서를 바꿔 둔다
        keys = [k for k in keys if k["name"] == r["key_slot"]] + [k for k in keys if k["name"] != r["key_slot"]]
    merged = finalize(merge_results(results)) if len(results) > 1 else finalize(results[0])
    try:
        from PIL import Image
        size = list(Image.open(img_path).size)
    except Exception:  # noqa: BLE001
        size = []
    return {
        "meta": {
            "image": str(img_path), "episode": args.episode, "title": args.title,
            "business_type": args.business_type, "expected_tone": args.expected_tone,
            "era": args.era, "props": args.props, "forbidden": args.forbidden,
            "stamp_beats": args.stamp_beats, "model": used[0] if used else None,
            "key_slot": used[1] if used else None, "tiles": len(tiles),
            "image_size": size, "elapsed_s": round(time.time() - t0, 1),
            "attempts_n": len(attempts),
        },
        "result": merged,
        "attempts": attempts,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="『엑스의 고백』 QC 그리드 Gemini Vision 자동 검수")
    ap.add_argument("image", help="QC 그리드 이미지 경로")
    ap.add_argument("--episode", default="")
    ap.add_argument("--title", default="")
    ap.add_argument("--business-type", default="")
    ap.add_argument("--expected-tone", default="dark_slate",
                    choices=list(TONE_LABEL.keys()))
    ap.add_argument("--era", default="2026 대한민국 현대")
    ap.add_argument("--props", action="append", default=[], help="현대 소품 체크리스트 항목(여러 번 가능)")
    ap.add_argument("--forbidden", action="append", default=[], help="금지 묘사 키워드(여러 번 가능)")
    ap.add_argument("--stamp-beats", default="", help="핵심 스탬프 비트 요약 예: 'S19 4억 8,000만 원, S53 통장 잔고 30만 원'")
    ap.add_argument("--grid-layout", default="", help="그리드 배치 설명(기본: 4열, S01… 순)")
    ap.add_argument("--tiles", type=int, default=1, help="세로 분할 타일 수(기본 1=전체 한 장)")
    ap.add_argument("--model", default=None, help=f"모델 강제 지정 (기본 자동: {', '.join(DEFAULT_MODELS)})")
    ap.add_argument("--keys", default=None, help="keys.json 경로(기본 자동 탐색)")
    ap.add_argument("--out", default=None, help="JSON 리포트 경로(기본 이미지 옆 *_vision_qc.json)")
    ap.add_argument("--md", default=None, help="Markdown 리포트 경로(기본 이미지 옆 *_vision_qc.md)")
    ap.add_argument("--json", action="store_true", help="stdout 에 JSON 전체 출력")
    a = ap.parse_args(argv)

    img = Path(a.image)
    if not img.exists():
        print(f"FAIL  이미지가 없습니다: {img}", file=sys.stderr)
        return 2
    try:
        report = run_vision_qc(img, a)
    except Exception as e:  # noqa: BLE001
        print(f"ERROR {e}", file=sys.stderr)
        return 2
    out = Path(a.out) if a.out else img.with_name(img.stem + "_vision_qc.json")
    md = Path(a.md) if a.md else img.with_name(img.stem + "_vision_qc.md")
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md.write_text(render_markdown(report), encoding="utf-8")

    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        meta, res = report["meta"], report["result"]
        print(f"[Vision QC] {img.name} · {meta['episode']} · {meta['business_type']} · 기대 톤 {meta['expected_tone']}")
        print(f"  모델 {meta['model']} · 키 슬롯 {meta['key_slot']} · {meta['elapsed_s']}s · {meta['tiles']}장")
        for ck in CHECK_KEYS:
            c = res["checks"][ck]
            print(f"  {ck:22} {c['verdict']:4} ({c.get('score')}) — {'; '.join(str(x) for x in (c.get('issues') or c.get('evidence') or [])[:2])[:140]}")
        print(f"  감지 이슈 {len(res.get('detected_issues') or [])}건")
        for it in (res.get("detected_issues") or [])[:8]:
            print(f"    - [{it.get('severity')}] {it.get('type')} {it.get('cuts') or ''}: {str(it.get('desc') or '')[:140]}")
        print(f"  종합 판정: {res.get('overall_verdict')}")
        print(f"  리포트: {out} · {md}")
    return 0 if res_ok(report) else 1


def res_ok(report: dict) -> bool:
    """PASS/WARN 이면 0, 종합 FAIL 이면 1."""
    return _norm_verdict((report.get("result") or {}).get("overall_verdict")) != "FAIL"


if __name__ == "__main__":
    sys.exit(main())
