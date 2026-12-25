#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wojak_style_gate.py — 『엑스의 고백』 하우스 스타일 자동 검수 게이트 (로컬 픽셀 기반 · 0토큰)

하우스 스타일 진실 (2026-12-24 사용자 확정 · #1 골드 스탠다드 = house_refs/ep14_user_gold_standard.png)
  GOOD (PASS)
    · 인물 얼굴·손 = 순백 #FFFFFF 무명암 플랫 (웜/복숭아 피부톤·피부 그라데이션·블러시 0)
    · 귀 있음 (간단한 손그림/MS-Paint 귀 — 감점·거부 금지)
    · 한국 실사풍 머리 + 어두운 플랫 옷 + 고전 워잭 주름·눈밑·검은 점 동공·과장 밈 표정
    · 프레임 전체가 «거칠고 삐뚤빼뚤한 얇은 MS-Paint 흑선 + 미니멀 플랫 셀 채색»
    · 배경도 «납작한 저채도 라이트 톤» — 무드 조명·발광·그라데이션·웜 램프 콘/물웅덩이 금지
      (EP15 골드 프레임은 어두운 실내지만 플랫 셀이라 허용 — 로컬 지표로 EP15 27/27 PASS 확인)
  BAD (FAIL)
    · 웜/복숭아/에어브러시 피부 명암 (구 v2 샘플 S06/S55)
    · 웜 무드 조명·발광(주황 물웅덩이·노란 램프 콘·불빛 번짐) 색면 (v2_wojak S06/S55)
    · 순백 피부/흰 영역 없음, 전체 에어브러시 소프트 그라데이션
    · 투명 PNG 누끼(컷아웃), 16:9·1280×720 미달

판정 항목 (모두 로컬 PIL/numpy/cv2 — 임계값은 config.json gate 섹션)
  1. resolution_aspect : scene/plate — 16:9(±2%) & ≥1280×720
  2. alpha_cutout      : scene — 투명 픽셀 > 1% 면 «누끼 PNG» FAIL
  3. webtoon_warm_skin : warm_skin_blob ≥ 3.0% AND warm_skin_flat < 0.20  (에어브러시 웜 피부)
  4. warm_moody_light  : warm_skin_blob ≥ 3.0% AND warm_skin_flat ≥ 0.20 AND warm_vivid_share ≥ 0.35
                         (플랫한데도 채도 높은 웜 조명·발광 색면 — v2_wojak S06/S55 계열)
  5. pure_white_skin   : pure_white_blob < 0.15%  (순백 #FFFFFF 플랫 피부/흰 영역 없음)
  6. flat_cel_soft     : bright_ratio ≥ 5% AND flat_cel < 0.15  (전체 에어브러시 그라데이션)
  * ink_outline_density, warm_bright_share, bright_sat_median, line_coherence 등은 참고 지표로만 보고.

사용
  python3 scripts/xgoback_auto/wojak_style_gate.py <IMAGE> [<IMAGE> ...]
      [--mode scene|plate|ref] [--config PATH] [--json] [--json-out PATH] [--quiet]
종료코드: 0 = 전부 PASS, 1 = 하나 이상 FAIL, 2 = 사용/설정 오류
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None

VERSION = "1.1.0"
HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE / "config.json"

DEFAULT_GATE: Dict[str, Any] = {
    "mode_default": "scene",
    "resolution": {
        "min_width": 1280,
        "min_height": 720,
        "aspect_w": 16,
        "aspect_h": 9,
        "aspect_tolerance": 0.02,
    },
    "alpha_cutout_max": 0.01,
    "warm_skin_blob_max_pct": 3.0,
    "warm_skin_flat_min": 0.20,
    "warm_vivid_sat_min": 0.32,
    "warm_vivid_share_max": 0.35,
    "pure_white_blob_min_pct": 0.15,
    "flat_cel_min": 0.15,
    "flat_cel_min_bright_ratio": 0.05,
    "warm_hue": [8.0, 42.0],
    "warm_sat": [0.09, 0.55],
    "warm_val_min": 0.45,
    "white_val_min": 0.90,
    "white_sat_max": 0.07,
    "bright_val_min": 0.78,
    "opening_kernel": 7,
    "flat_std_max": 0.008,
    "ink_val_max": 0.16,
    "ink_min_pct": 0.5,
    "warn_warm_raw_pct": 1.5,
    "warn_plate_bg_share": 0.40,
}


def load_config(path: Optional[os.PathLike] = None) -> Dict[str, Any]:
    p = Path(path) if path else DEFAULT_CONFIG
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"config.json 파싱 실패: {p}: {e}")
    return {}


def gate_thresholds(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    th = json.loads(json.dumps(DEFAULT_GATE))
    if cfg and isinstance(cfg.get("gate"), dict):
        for k, v in cfg["gate"].items():
            if isinstance(v, dict) and isinstance(th.get(k), dict):
                th[k].update(v)
            else:
                th[k] = v
    return th


# ── 로딩/계산 유틸 ──────────────────────────────────────────────────────────
def _load_image(path: os.PathLike) -> Tuple[np.ndarray, Optional[np.ndarray], Tuple[int, int], str]:
    """반환: (RGB float32 0..1, opaque_mask|None, (W,H), 원본 mode).

    RGBA 입력이면 alpha>=0.5 를 불투명으로 보고, 투명 픽셀은 지표 계산에서 제외한다.
    """
    im = Image.open(path)
    orig_mode = im.mode
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = np.asarray(im.convert("RGBA")).astype(np.float32) / 255.0
        opaque = rgba[..., 3] >= 0.5
        rgb = rgba[..., :3]
        if (~opaque).any():
            rgb = np.where(opaque[..., None], rgb, 1.0)
        return rgb.astype(np.float32), opaque, im.size, orig_mode
    rgb = np.asarray(im.convert("RGB")).astype(np.float32) / 255.0
    return rgb, None, im.size, orig_mode


def _hsv(rgb: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    mx = rgb.max(-1)
    mn = rgb.min(-1)
    d = mx - mn
    v = mx
    s = np.where(mx > 0, d / np.maximum(mx, 1e-6), 0.0)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    dd = np.maximum(d, 1e-6)
    h = np.where(
        mx == r,
        ((g - b) / dd) % 6,
        np.where(mx == g, (b - r) / dd + 2, (r - g) / dd + 4),
    ) * 60.0
    return h, s, v


def _open_mask(mask: np.ndarray, k: int) -> np.ndarray:
    m = mask.astype(np.uint8)
    if k <= 1:
        return m.astype(bool)
    ker = np.ones((k, k), np.uint8)
    if cv2 is not None:
        return cv2.morphologyEx(m, cv2.MORPH_OPEN, ker).astype(bool)
    from numpy.lib.stride_tricks import sliding_window_view
    pad = k // 2
    p = np.pad(m, pad, mode="constant", constant_values=0)
    win = sliding_window_view(p, (k, k))
    return win.min(axis=(2, 3)) > 0


def _blur(x: np.ndarray, k: int = 5) -> np.ndarray:
    if cv2 is not None:
        return cv2.blur(x.astype(np.float32), (k, k))
    from numpy.lib.stride_tricks import sliding_window_view
    pad = k // 2
    p = np.pad(x.astype(np.float32), pad, mode="edge")
    return sliding_window_view(p, (k, k)).mean(axis=(2, 3))


def compute_metrics(rgb: np.ndarray, opaque: Optional[np.ndarray], th: Dict[str, Any]) -> Dict[str, float]:
    h, s, v = _hsv(rgb)
    sel = np.ones(v.shape, dtype=bool) if opaque is None else opaque
    n = int(sel.sum())
    if n == 0:
        raise RuntimeError("평가할 불투명 픽셀이 없습니다 (전체 투명 이미지)")

    bright = (v >= th["bright_val_min"]) & sel
    h_lo, h_hi = th["warm_hue"]
    s_lo, s_hi = th["warm_sat"]
    warm = (h >= h_lo) & (h <= h_hi) & (s >= s_lo) & (s <= s_hi) & (v >= th["warm_val_min"]) & sel
    white = (v >= th["white_val_min"]) & (s <= th["white_sat_max"]) & sel
    ink = (v < th["ink_val_max"]) & sel

    k = int(th["opening_kernel"])
    warm_open = _open_mask(warm, k) & sel
    white_open = _open_mask(white, k) & sel

    mu = _blur(v, 5)
    mu2 = _blur(v * v, 5)
    std = np.sqrt(np.maximum(mu2 - mu * mu, 0.0))
    flat = std < th["flat_std_max"]

    n_bright = int(bright.sum())
    flat_bright = float((flat & bright).sum()) / max(n_bright, 1)
    warm_bright_share = float((warm & bright).sum()) / max(n_bright, 1)

    # 웜 덩어리 내부 특성
    n_warm = int(warm_open.sum())
    if n_warm > 0:
        warm_flat = float((flat & warm_open).sum()) / n_warm
        warm_vivid = float((warm_open & (s > th["warm_vivid_sat_min"])).sum()) / n_warm
        warm_sat_med = float(np.median(s[warm_open]))
    else:
        warm_flat = 1.0
        warm_vivid = 0.0
        warm_sat_med = 0.0

    # 단색 배경 비율(플레이트 판별 참고)
    q = (rgb * 15.999).astype(np.uint8)
    bins = (q[..., 0].astype(np.int32) << 8) | (q[..., 1].astype(np.int32) << 4) | q[..., 2]
    cnt = np.bincount(bins[sel], minlength=4096)
    top_bg_share = float(cnt.max()) / max(n, 1)

    bright_sat_med = float(np.median(s[bright])) if n_bright > 0 else 0.0

    # 선 거칠기 참고 지표: 잉크 경계 방향 응집도(작을수록 삐뚤빼뚤) + 얇은 선 비율
    line_coh = 0.0
    thin_ink_share = 0.0
    if cv2 is not None:
        ink_f = ((v < 0.35) & sel).astype(np.float32)
        gx = cv2.Sobel(ink_f, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(ink_f, cv2.CV_32F, 0, 1, ksize=3)
        mag = np.sqrt(gx * gx + gy * gy)
        edge = mag > 0.5
        if edge.any():
            Jxx = cv2.GaussianBlur(gx * gx, (0, 0), 1.5)
            Jyy = cv2.GaussianBlur(gy * gy, (0, 0), 1.5)
            Jxy = cv2.GaussianBlur(gx * gy, (0, 0), 1.5)
            coh = np.sqrt((Jxx - Jyy) ** 2 + 4 * Jxy * Jxy) / np.maximum(Jxx + Jyy, 1e-6)
            line_coh = float(coh[edge].mean())
        ink_u8 = ink_f.astype(np.uint8)
        if ink_u8.any():
            dist = cv2.distanceTransform(ink_u8, cv2.DIST_L2, 5)
            thin_ink_share = float((dist[ink_u8 > 0] <= 1.5).mean())

    return {
        "evaluated_pixels": float(n),
        "bright_ratio": float(n_bright) / n,
        "warm_skin_raw_ratio": float(warm.sum()) / n,
        "warm_skin_blob_ratio": float(n_warm) / n,
        "warm_skin_flat_ratio": warm_flat,
        "warm_skin_vivid_share": warm_vivid,
        "warm_skin_sat_median": warm_sat_med,
        "pure_white_ratio": float(white.sum()) / n,
        "pure_white_blob_ratio": float(white_open.sum()) / n,
        "warm_bright_share": warm_bright_share,
        "flat_cel_ratio": flat_bright,
        "ink_outline_density": float(ink.sum()) / n,
        "bright_sat_median": bright_sat_med,
        "top_color_share": top_bg_share,
        "line_coherence": line_coh,
        "thin_ink_share": thin_ink_share,
    }


# ── 판정 ────────────────────────────────────────────────────────────────────
def evaluate(image_path: os.PathLike, mode: str = "scene",
             config: Optional[Dict[str, Any]] = None,
             thresholds: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = config if config is not None else load_config()
    th = thresholds if thresholds is not None else gate_thresholds(cfg)
    p = Path(image_path)
    result: Dict[str, Any] = {
        "image": str(image_path),
        "mode": mode,
        "verdict": "FAIL",
        "ok": False,
        "reasons": [],
        "failed_checks": [],
        "warnings": [],
        "metrics": {},
        "thresholds": {
            "warm_skin_blob_max_pct": th["warm_skin_blob_max_pct"],
            "warm_skin_flat_min": th["warm_skin_flat_min"],
            "warm_vivid_share_max": th["warm_vivid_share_max"],
            "pure_white_blob_min_pct": th["pure_white_blob_min_pct"],
            "flat_cel_min": th["flat_cel_min"],
            "alpha_cutout_max": th["alpha_cutout_max"],
            "resolution": th["resolution"],
        },
    }

    if not p.exists():
        result["reasons"].append(f"FAIL: 파일 없음 — {p}")
        result["failed_checks"].append("file_missing")
        return result

    try:
        rgb, opaque, (w, h), orig_mode = _load_image(p)
    except Exception as e:  # noqa: BLE001
        result["reasons"].append(f"FAIL: 이미지 로드 실패 — {e}")
        result["failed_checks"].append("load")
        return result

    result["dimensions"] = [w, h]
    result["aspect_ratio"] = round(w / h, 5) if h else 0.0
    result["source_mode"] = orig_mode
    result["has_alpha"] = opaque is not None
    transparent_frac = float(1.0 - opaque.mean()) if opaque is not None else 0.0
    result["transparent_ratio"] = round(transparent_frac, 5)

    fails: List[str] = []
    failed_checks: List[str] = []

    def fail(check: str, msg: str) -> None:
        fails.append(msg)
        failed_checks.append(check)

    # 1) 해상도 / 비율 (scene, plate)
    if mode in ("scene", "plate"):
        res = th["resolution"]
        target_aspect = res["aspect_w"] / res["aspect_h"]
        aspect_ok = abs((w / h) - target_aspect) / target_aspect <= res["aspect_tolerance"] if h else False
        size_ok = w >= res["min_width"] and h >= res["min_height"]
        if not (aspect_ok and size_ok):
            fail(
                "resolution_aspect",
                f"FAIL: 해상도·비율 불일치 ({w}×{h}, aspect={w/h:.3f}) — "
                f"{res['min_width']}×{res['min_height']} 이상 {res['aspect_w']}:{res['aspect_h']} 필요",
            )

    # 2) 투명 PNG 누끼 (scene 만)
    if mode == "scene" and opaque is not None and transparent_frac > th["alpha_cutout_max"]:
        fail(
            "alpha_cutout",
            f"FAIL: 투명 PNG 누끼(컷아웃) 감지 — 투명 픽셀 {transparent_frac:.1%} "
            f"(> {th['alpha_cutout_max']:.0%}); 최종 장면은 배경과 통합된 불투명 1장이어야 함",
        )

    # 3~6) 화풍 지표
    try:
        m = compute_metrics(rgb, opaque, th)
    except Exception as e:  # noqa: BLE001
        fail("metrics", f"FAIL: 지표 계산 실패 — {e}")
        result["metrics"] = {}
        result["reasons"] = fails
        result["failed_checks"] = failed_checks
        return result
    result["metrics"] = {k: round(v, 6) for k, v in m.items()}

    warm_pct = m["warm_skin_blob_ratio"] * 100.0
    warm_flat = m["warm_skin_flat_ratio"]
    warm_vivid = m["warm_skin_vivid_share"]
    white_pct = m["pure_white_blob_ratio"] * 100.0
    flat_cel = m["flat_cel_ratio"]
    bright_ratio = m["bright_ratio"]

    # 3) 웹툰풍 웜 피부(에어브러시) — 웜 덩어리가 크고 내부가 부드럽게 그라데이션
    if warm_pct >= th["warm_skin_blob_max_pct"] and warm_flat < th["warm_skin_flat_min"]:
        fail(
            "webtoon_warm_skin",
            f"FAIL: 웹툰풍 웜 피부 톤·그라데이션 과다 — warm_skin_blob={warm_pct:.2f}% "
            f"(≥{th['warm_skin_blob_max_pct']:.1f}%), warm_flat={warm_flat:.2f} (<{th['warm_skin_flat_min']:.2f}), "
            f"raw={m['warm_skin_raw_ratio']*100:.2f}%",
        )

    # 4) 웜 무드 조명·발광 색면 — 플랫하지만 채도 높은 웜 색면(램프 콘·물웅덩이·글로우)
    if (warm_pct >= th["warm_skin_blob_max_pct"] and warm_flat >= th["warm_skin_flat_min"]
            and warm_vivid >= th["warm_vivid_share_max"]):
        fail(
            "warm_moody_light",
            f"FAIL: 웜 무드 조명·발광 색면 과다 — warm_skin_blob={warm_pct:.2f}%, "
            f"vivid(S>{th['warm_vivid_sat_min']:.2f})={warm_vivid:.2f} (≥{th['warm_vivid_share_max']:.2f}), "
            f"S_med={m['warm_skin_sat_median']:.2f} — EP14 골드 스탠다드 같은 플랫 저채도 회색 톤이 아님",
        )

    # 5) 순백(#FFFFFF) 플랫 피부/흰 영역 부재
    if white_pct < th["pure_white_blob_min_pct"]:
        fail(
            "pure_white_skin",
            f"FAIL: 순백(#FFFFFF) 플랫 피부·흰 영역 없음 — pure_white_blob={white_pct:.2f}% "
            f"< {th['pure_white_blob_min_pct']:.2f}% (순백 이탈: 워잭 화풍 아님)",
        )

    # 6) 전체 에어브러시 소프트 그라데이션
    if bright_ratio >= th["flat_cel_min_bright_ratio"] and flat_cel < th["flat_cel_min"]:
        fail(
            "flat_cel_soft",
            f"FAIL: 에어브러시식 부드러운 그라데이션 과다 — flat_cel={flat_cel:.2f} "
            f"< {th['flat_cel_min']:.2f} (bright={bright_ratio*100:.1f}%)",
        )

    # 참고 경고(비차단)
    if m["ink_outline_density"] * 100.0 < th["ink_min_pct"]:
        result["warnings"].append(
            f"WARN: 흑선 밀도 {m['ink_outline_density']*100:.2f}% (<{th['ink_min_pct']}%) — 손그림 선이 거의 없음"
        )
    if (m["warm_skin_raw_ratio"] * 100.0 > th["warn_warm_raw_pct"]
            and warm_pct < th["warm_skin_blob_max_pct"]):
        result["warnings"].append(
            f"WARN: 웜톤 픽셀 {m['warm_skin_raw_ratio']*100:.2f}% 감지 — 피부/발광 덩어리(열림 후 {warm_pct:.2f}%)는 "
            f"기준 미만(얇은 글자·소품 추정). 최종 육안 확인 권장"
        )
    if mode == "scene" and m["top_color_share"] > th["warn_plate_bg_share"]:
        result["warnings"].append(
            f"WARN: 단색 배경 비율 {m['top_color_share']*100:.0f}% — 플레이트/미완성 합성 의심(육안 확인)"
        )

    result["reasons"] = fails if fails else [
        f"PASS: EP14 하우스 스타일 기준 충족 — pure_white_blob={white_pct:.2f}%, "
        f"warm_skin_blob={warm_pct:.2f}% (flat={warm_flat:.2f}, vivid={warm_vivid:.2f}), "
        f"flat_cel={flat_cel:.2f}, ink={m['ink_outline_density']*100:.1f}%, {w}×{h}"
    ]
    result["failed_checks"] = failed_checks
    result["ok"] = len(fails) == 0
    result["verdict"] = "PASS" if result["ok"] else "FAIL"
    return result


# ── 출력 ────────────────────────────────────────────────────────────────────
def format_human(r: Dict[str, Any]) -> str:
    m = r.get("metrics", {})
    dims = r.get("dimensions", ["?", "?"])
    lines = [f"[{r['verdict']}] {r['image']}  (mode={r['mode']}, {dims[0]}×{dims[1]})"]
    for reason in r["reasons"]:
        lines.append("  " + reason)
    for wmsg in r.get("warnings", []):
        lines.append("  " + wmsg)
    if m:
        lines.append(
            "  · 지표: "
            f"pure_white_blob={m['pure_white_blob_ratio']*100:.2f}% | "
            f"warm_skin_blob={m['warm_skin_blob_ratio']*100:.2f}% (flat {m['warm_skin_flat_ratio']:.2f}, "
            f"vivid {m['warm_skin_vivid_share']:.2f}, raw {m['warm_skin_raw_ratio']*100:.2f}%) | "
            f"flat_cel={m['flat_cel_ratio']:.2f} | ink={m['ink_outline_density']*100:.1f}% | "
            f"bright={m['bright_ratio']*100:.1f}% | line_coh={m['line_coherence']:.3f}"
        )
    if r.get("failed_checks"):
        lines.append("  · 실패 항목: " + ", ".join(r["failed_checks"]))
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="『엑스의 고백』 하우스 워잭 화풍 자동 검수 게이트")
    ap.add_argument("images", nargs="+", help="검수할 이미지 경로(1개 이상)")
    ap.add_argument("--mode", choices=["scene", "plate", "ref"], default=None,
                    help="scene=최종 16:9 장면(기본), plate=중간 플레이트, ref=레퍼런스/누끼 PNG")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG), help="config.json 경로")
    ap.add_argument("--json", action="store_true", help="JSON 리포트를 stdout 으로 출력")
    ap.add_argument("--json-out", default=None, help="JSON 리포트를 파일로 저장")
    ap.add_argument("--quiet", action="store_true", help="사람용 요약 출력 생략(--json/--json-out 만)")
    args = ap.parse_args(argv)

    try:
        cfg = load_config(args.config)
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    th = gate_thresholds(cfg)
    mode = args.mode or th.get("mode_default", "scene")

    results = [evaluate(p, mode=mode, config=cfg, thresholds=th) for p in args.images]
    report: Dict[str, Any] = {
        "tool": "wojak_style_gate",
        "version": VERSION,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "config": str(args.config),
        "mode": mode,
        "summary": {
            "total": len(results),
            "passed": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"]),
            "all_ok": all(r["ok"] for r in results),
        },
        "results": results,
    }
    if len(results) == 1:
        report["ok"] = results[0]["ok"]
        report["verdict"] = results[0]["verdict"]
        report["reasons"] = results[0]["reasons"]
        report["metrics"] = results[0]["metrics"]

    if not args.quiet:
        for r in results:
            print(format_human(r))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.json_out:
        outp = Path(args.json_out)
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        if not args.quiet:
            print(f"JSON 리포트 저장: {outp}")

    return 0 if report["summary"]["all_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
