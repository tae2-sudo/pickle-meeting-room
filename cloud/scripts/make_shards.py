#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""클라우드 10샤드 정식 — 롱폼 job을 N=10 연속 샤드로 DP 균등 분할 (E6 / P24, 2026-12-30)

  · 공식 워크플로 고정값 N = 10 (오늘 실측 N=10 135초 🏆 / N=15 181초 / N=20 162초)
  · 컷별 WAV 길이(렌더 부하 ≈ 프레임 수) 기준 **순서 보존 DP**: 가장 무거운 샤드의 부하 최소화
  · 샤드 job JSON = 원본 job 과 같은 필드, scenes/audio 만 구간 슬라이스
      - 경계 샤드 end_tail_s = 0, **마지막 샤드만 원본 end_tail_s 유지** (단일 렌더와 동일한 엔딩 여운)
        ※ 벤치 임시본은 전 샤드 end_tail_s=0 이라 2.0초 엔딩 여운이 빠졌음 → 정식본은 보정.
      - normalize = False (라우드니스는 concat job 이 finalize_loudness 1패스로만)
      - qc / visual_qa / frame_qc / preview540 / base_cache / reuse_base = False (샤드별 불필요)
      - per-scene 데이터(순서·id·camera·오디오 경로)는 일절 변형하지 않음 → blink seed/파츠 결정성 유지
  · 경계 규칙: 각 장면 앞 SCENE_LEAD(0.04s)·뒤 SCENE_TAIL 은 엔진이 장면마다 넣으므로 샤드 경계에서도
    손실 없음(추가 0 패드). 샤드 경계에 페이드/크로스페이드 없음.

사용:
  python3 make_shards.py --job EP09_job_60.json --n 10 --shard 0 --out shard_0.json --assets-root .
  python3 make_shards.py --job EP09_job_60.json --n 10 --list
"""
from __future__ import annotations

import argparse
import json
import sys
import wave
from pathlib import Path

OFFICIAL_N = 10


def wav_dur(p: Path) -> float:
    with wave.open(str(p), "rb") as f:
        return f.getnframes() / float(f.getframerate())


def _resolve_audio(a: str, assets_root: Path, job_dir: Path) -> Path | None:
    if not a:
        return None
    p = Path(a)
    cands = [p] if p.is_absolute() else [assets_root / p, Path.cwd() / p, job_dir / p]
    for c in cands:
        if c.exists():
            return c
    return None


def loads_of(job: dict, assets_root: Path | None = None, job_dir: Path | None = None) -> list[float]:
    assets_root = Path(assets_root or ".")
    job_dir = Path(job_dir or ".")
    scenes = job.get("scenes") or []
    audio = job.get("audio") or []
    out: list[float] = []
    for i, sc in enumerate(scenes):
        a = sc.get("audio") or (audio[i] if i < len(audio) else "")
        w = _resolve_audio(str(a or ""), assets_root, job_dir)
        if w is not None:
            try:
                out.append(wav_dur(w))
                continue
            except Exception:  # noqa: BLE001
                pass
        try:
            out.append(float(sc.get("seconds") or 4.5))
        except (TypeError, ValueError):
            out.append(4.5)
    return out


def partition(loads: list[float], n: int) -> list[tuple[int, int]]:
    """연속 구간 n개로 자르되 최대 구간 합을 최소화 (DP, 구간 순서 유지)."""
    m = len(loads)
    if n < 1:
        raise ValueError("n must be >= 1")
    if n > m:
        raise ValueError(f"shards {n} > cuts {m}")
    pref = [0.0]
    for x in loads:
        pref.append(pref[-1] + x)
    INF = float("inf")
    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    cut = [[0] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for k in range(1, n + 1):
        for i in range(k, m + 1):
            best, bi = INF, k - 1
            for j in range(k - 1, i):
                v = max(dp[k - 1][j], pref[i] - pref[j])
                if v < best:
                    best, bi = v, j
            dp[k][i] = best
            cut[k][i] = bi
    segs: list[tuple[int, int]] = []
    i = m
    for k in range(n, 0, -1):
        j = cut[k][i]
        segs.append((j, i))
        i = j
    segs.reverse()
    return segs


def build_shard_job(job: dict, segs: list[tuple[int, int]], k: int,
                    loads: list[float], n: int) -> dict:
    s, e = segs[k]
    scenes = job.get("scenes") or []
    sj = dict(job)
    sj["scenes"] = [dict(sc) for sc in scenes[s:e]]
    audio = job.get("audio")
    if isinstance(audio, list) and len(audio) == len(scenes):
        sj["audio"] = audio[s:e]
    # 엔딩 여운: 경계 샤드는 0, 마지막 샤드만 원본값 유지
    orig_tail = job.get("end_tail_s", 2.0)
    sj["end_tail_s"] = (orig_tail if k == n - 1 else 0)
    # 샤드 단위로는 라우드니스/QC 미수행 — concat 후 1회
    for key in ("qc", "visual_qa", "frame_qc", "preview540", "base_cache", "reuse_base"):
        if key in sj:
            sj[key] = False
    sj["normalize"] = False
    for key in ("only_scenes", "only_cuts", "patch_cuts", "rebuild_scenes"):
        sj.pop(key, None)
    sj["cloud_shard"] = {
        "schema": "cloud_shard/v1",
        "n": n, "shard": k, "from": s, "to": e, "cuts": e - s,
        "ids": [scenes[x].get("id") for x in range(s, e)],
        "load_s": round(sum(loads[s:e]), 2),
        "end_tail_s": sj["end_tail_s"],
        "boundary_pad_s": 0,
        "concat_rule": "concat -c copy + finalize_loudness 1pass (after all shards)",
        "blink_seed": "per-scene deterministic (unchanged)",
    }
    return sj


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="클라우드 10샤드 DP 분할 (공식 N=10 고정)")
    ap.add_argument("--job", required=True, help="원본 롱폼 job JSON")
    ap.add_argument("--n", type=int, default=OFFICIAL_N, help=f"샤드 수 (공식 기본/고정 {OFFICIAL_N})")
    ap.add_argument("--shard", type=int, default=-1, help="이 샤드 인덱스 (0..n-1)")
    ap.add_argument("--out", default="", help="샤드 job JSON 출력 경로")
    ap.add_argument("--assets-root", default="", help="상대 오디오 경로 기준 루트 (기본 cwd)")
    ap.add_argument("--list", action="store_true", help="분할표만 JSON 출력")
    a = ap.parse_args(argv)

    job_path = Path(a.job)
    job = json.loads(job_path.read_text(encoding="utf-8"))
    assets_root = Path(a.assets_root) if a.assets_root else Path.cwd()
    loads = loads_of(job, assets_root, job_path.parent)
    if a.n != OFFICIAL_N:
        print(f"[WARN] 공식 클라우드 워크플로는 N={OFFICIAL_N} 고정입니다 (요청 n={a.n}).", file=sys.stderr)
    segs = partition(loads, a.n)
    scenes = job.get("scenes") or []
    table = [{
        "shard": k, "from": s, "to": e, "cuts": e - s,
        "ids": [scenes[x].get("id") for x in range(s, e)],
        "load_s": round(sum(loads[s:e]), 2),
    } for k, (s, e) in enumerate(segs)]
    if a.list:
        print(json.dumps({"n": a.n, "cuts": len(scenes), "total_load_s": round(sum(loads), 2),
                          "shards": table}, ensure_ascii=False, indent=1))
        return 0
    if not (0 <= a.shard < a.n):
        ap.error(f"--shard must be in 0..{a.n - 1}")
    sj = build_shard_job(job, segs, a.shard, loads, a.n)
    if a.out:
        outp = Path(a.out)
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(json.dumps(sj, ensure_ascii=False, indent=1), encoding="utf-8")
    t = table[a.shard]
    print(f"shard {a.shard}/{a.n}: cuts {t['cuts']} ({t['ids'][0] if t['ids'] else '-'}.."
          f"{t['ids'][-1] if t['ids'] else '-'}) load {t['load_s']:.1f}s"
          + (f" -> {a.out}" if a.out else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
