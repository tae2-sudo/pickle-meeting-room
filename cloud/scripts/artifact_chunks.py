#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HTTP 413(100MB 아티팩트 회수 한도) 우회 — ≤25MiB 분할 아티팩트 + 로컬 병합 헬퍼 (E6/P24, 2026-12-30)

  · split  : 결과 파일을 `--max-bytes`(기본 25 MiB) 이하 청크로 분할 + chunks_manifest.json
             (각 청크 bytes/sha256 + 원본 전체 sha256). `--github-matrix` 로 publish 잡 matrix JSON 출력.
  · merge  : 청크들을 순서대로 병합 → 각 청크 sha256·크기 검증 → 전체 sha256 검증.
  · verify : 파일 하나가 manifest 의 전체 sha256 과 일치하는지 확인.
  · check  : GitHub 아티팩트(zip) 크기 게이트 (기본 25 MiB 초과 시 실패; `--warn-only`).

사용:
  python3 artifact_chunks.py split out/longform_final.mp4 stage --prefix final.part- --manifest stage/chunks_manifest.json
  python3 artifact_chunks.py split out/longform_final.mp4 stage --github-matrix >> "$GITHUB_OUTPUT"
  python3 artifact_chunks.py merge stage --manifest stage/chunks_manifest.json --out longform_final.mp4
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

DEFAULT_MAX_BYTES = 25 * 1024 * 1024  # 25 MiB (~26.2 MB) — 100MB 프록시 한도에 여유 4배


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def split_file(src: Path, out_dir: Path, max_bytes: int = DEFAULT_MAX_BYTES,
               prefix: str = "final.part-", suffix: str = ".mp4",
               manifest_name: str = "chunks_manifest.json") -> dict:
    if max_bytes <= 0:
        raise ValueError("max_bytes must be > 0")
    if not src.exists():
        raise FileNotFoundError(src)
    out_dir.mkdir(parents=True, exist_ok=True)
    total = src.stat().st_size
    whole_sha = sha256_file(src)
    chunks = []
    idx = 0
    with open(src, "rb") as f:
        while True:
            data = f.read(max_bytes)
            if not data:
                break
            name = f"{prefix}{idx:03d}{suffix}"
            p = out_dir / name
            p.write_bytes(data)
            chunks.append({"index": idx, "name": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
            idx += 1
    if idx == 0:  # 빈 파일도 청크 1개로 표현
        name = f"{prefix}000{suffix}"
        (out_dir / name).write_bytes(b"")
        chunks.append({"index": 0, "name": name, "bytes": 0, "sha256": hashlib.sha256(b"").hexdigest()})
    manifest = {
        "schema": "artifact_chunks/v1",
        "source_name": src.name,
        "total_bytes": total,
        "sha256": whole_sha,
        "chunk_max_bytes": max_bytes,
        "n_chunks": len(chunks),
        "chunks": chunks,
    }
    (out_dir / manifest_name).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest


def merge_chunks(parts_dir: Path, manifest_path: Path, out_path: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    chunks = sorted(manifest["chunks"], key=lambda c: c["index"])
    # 인덱스 연속성 확인
    if [c["index"] for c in chunks] != list(range(len(chunks))):
        raise ValueError("chunk index gap")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".merging")
    h = hashlib.sha256()
    total = 0
    with open(tmp, "wb") as fo:
        for c in chunks:
            p = parts_dir / c["name"]
            if not p.exists():
                tmp.unlink(missing_ok=True)
                raise FileNotFoundError(f"missing chunk {c['name']}")
            data = p.read_bytes()
            if len(data) != int(c["bytes"]):
                tmp.unlink(missing_ok=True)
                raise ValueError(f"chunk size mismatch {c['name']}: {len(data)} != {c['bytes']}")
            cs = hashlib.sha256(data).hexdigest()
            if cs != c["sha256"]:
                tmp.unlink(missing_ok=True)
                raise ValueError(f"chunk sha256 mismatch {c['name']}")
            fo.write(data)
            h.update(data)
            total += len(data)
    whole = h.hexdigest()
    if total != int(manifest["total_bytes"]) or whole != manifest["sha256"]:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"merged sha256/size mismatch: {whole} ({total}) != {manifest['sha256']} ({manifest['total_bytes']})")
    tmp.replace(out_path)
    return {"ok": True, "out": str(out_path), "total_bytes": total, "sha256": whole,
            "n_chunks": len(chunks), "source_name": manifest.get("source_name")}


def verify_file(path: Path, manifest_path: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    size = path.stat().st_size
    sha = sha256_file(path)
    ok = (size == int(manifest["total_bytes"]) and sha == manifest["sha256"])
    return {"ok": ok, "path": str(path), "bytes": size, "sha256": sha,
            "expected_bytes": manifest["total_bytes"], "expected_sha256": manifest["sha256"]}


def check_artifact_size(path: Path, max_bytes: int = DEFAULT_MAX_BYTES, warn_only: bool = False) -> dict:
    size = path.stat().st_size if path.exists() else 0
    ok = size <= max_bytes
    return {"ok": ok, "path": str(path), "bytes": size, "max_bytes": max_bytes,
            "warn_only": warn_only, "over": max(0, size - max_bytes)}


def github_matrix(manifest: dict) -> dict:
    return {"part": [{"idx": c["index"], "file": c["name"], "bytes": c["bytes"]} for c in manifest["chunks"]]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="≤25MiB 아티팩트 분할/병합 (HTTP 413 우회)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("split")
    sp.add_argument("src")
    sp.add_argument("out_dir")
    sp.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    sp.add_argument("--max-mb", type=float, default=None, help="MiB 단위로 지정 (기본 25)")
    sp.add_argument("--prefix", default="final.part-")
    sp.add_argument("--suffix", default="")
    sp.add_argument("--manifest", default="")
    sp.add_argument("--github-matrix", action="store_true", help='`matrix={"part":[...]}` 한 줄 출력')

    mp = sub.add_parser("merge")
    mp.add_argument("parts_dir")
    mp.add_argument("--manifest", required=True)
    mp.add_argument("--out", required=True)

    vp = sub.add_parser("verify")
    vp.add_argument("file")
    vp.add_argument("--manifest", required=True)

    cp = sub.add_parser("check")
    cp.add_argument("file")
    cp.add_argument("--max-mb", type=float, default=25.0)
    cp.add_argument("--warn-only", action="store_true")

    a = ap.parse_args(argv)
    if a.cmd == "split":
        src = Path(a.src)
        max_bytes = a.max_bytes
        if a.max_mb is not None:
            max_bytes = int(a.max_mb * 1024 * 1024)
        suffix = a.suffix or src.suffix
        man = split_file(src, Path(a.out_dir), max_bytes=max_bytes, prefix=a.prefix, suffix=suffix)
        if a.manifest:
            Path(a.manifest).parent.mkdir(parents=True, exist_ok=True)
            Path(a.manifest).write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
        if a.github_matrix:
            print("matrix=" + json.dumps(github_matrix(man), separators=(",", ":")))
        else:
            print(json.dumps({"n_chunks": man["n_chunks"], "total_bytes": man["total_bytes"],
                              "sha256": man["sha256"], "chunk_max_bytes": man["chunk_max_bytes"]}, ensure_ascii=False))
        return 0
    if a.cmd == "merge":
        try:
            res = merge_chunks(Path(a.parts_dir), Path(a.manifest), Path(a.out))
        except Exception as e:  # noqa: BLE001
            print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
            return 1
        print(json.dumps(res, ensure_ascii=False))
        return 0
    if a.cmd == "verify":
        res = verify_file(Path(a.file), Path(a.manifest))
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res["ok"] else 1
    if a.cmd == "check":
        res = check_artifact_size(Path(a.file), int(a.max_mb * 1024 * 1024), a.warn_only)
        print(json.dumps(res, ensure_ascii=False))
        return 0 if (res["ok"] or res["warn_only"]) else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
