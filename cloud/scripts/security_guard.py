#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Public 저장소 보안 가드 — 키·토큰·미공개 원본 커밋 0% (E6/P24, 2026-12-30)

`tae2-sudo/pickle-meeting-room` 은 **public** 저장소다. 클라우드 10샤드 워크플로가
입력을 읽기 전에 이 가드가 **하드 FAIL** 로 다음을 막는다:

  1) 미공개 에피소드: job 의 episode_id 가 allowlist.published 에 없으면 FAIL
  2) 시크릿: `cloud/` 아래 모든 텍스트 파일에서 API키/토큰/프라이빗키 패턴 + 시크릿 파일명 FAIL
  3) 입력 화이트리스트: manifest(sha256) 에 없는 파일 / 해시 불일치 / 목록에 있는데 없는 파일 FAIL
  4) job 참조 경로: 절대경로·`..`·허용 루트(cloud/inputs, cloud/engine) 밖 참조 FAIL
  5) (옵션) pins.json 의 폰트·엔진 sha 불일치 FAIL

사용:
  python3 security_guard.py --repo-root . --job cloud/inputs/case404_ep09/job.json \
      --allowlist cloud/security/allowlist.json --manifest cloud/security/input_manifest.sha256 \
      --pins cloud/pins.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

SCHEMA = "security_guard/v1"

# 값은 절대 출력하지 않는다 — 위반 리포트에는 패턴 이름만.
SECRET_PATTERNS = [
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_\-]{30,}")),
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github_fine_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("bearer_token", re.compile(r"Authorization\s*:\s*Bearer\s+[A-Za-z0-9._\-]{16,}")),
    ("groq_key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
]
SECRET_WORDS = [
    "GEMINI_TTS_KEY", "GROQ_API_KEY", "CF_API_TOKEN", "TABLET_DL_TOKEN",
    "TABLET_BRIDGE_URL", "GOOGLE_TTS_SA_FILE", "DL_TOKEN",
]


def _env_assign_re(word: str) -> re.Pattern:
    """시크릿 '환경변수 이름' + 값 대입(`NAME=value` / `NAME: value`)만 위반으로 본다.
    엔진 소스의 `os.environ.get("GEMINI_TTS_KEY")` 같은 단순 참조는 값이 아니므로 통과."""
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(word) + r"(?![A-Za-z0-9_])\s*(?:=|:)\s*[\"']?[^\s\"'#]+")
SECRET_FILENAMES = re.compile(
    r"(^|/)(env\.sh|\.env|\.token|\.groq_key|\.groq_keys\.json|dl_token\.txt|cookies\.txt|tts-sa\.json|"
    r"credentials(\.json)?|[^/]+\.pem|[^/]+\.key|id_rsa|id_ed25519)$"
)
BINARY_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".wav", ".mp3", ".mp4", ".m4a", ".otf", ".ttf", ".zip", ".gz")
PATH_LIKE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".wav", ".mp3", ".m4a", ".mp4", ".otf", ".ttf", ".json")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _rel(p: Path, root: Path) -> str:
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except Exception:  # noqa: BLE001
        return p.as_posix()


def parse_manifest(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        h, p = parts
        out[p.strip().lstrip("*")] = h.lower()
    return out


def _is_binary(path: Path) -> bool:
    if path.suffix.lower() in BINARY_SUFFIXES:
        return True
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
        return b"\x00" in head
    except Exception:  # noqa: BLE001
        return True


def scan_secrets(repo_root: Path, scan_dir: Path, exclude_dirs=()) -> tuple[list[dict], int, int]:
    """cloud/ 트리 시크릿 스캔 → (violations, files_scanned, bytes_scanned)."""
    violations: list[dict] = []
    n_files = 0
    n_bytes = 0
    if not scan_dir.exists():
        return violations, 0, 0
    for p in sorted(scan_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = _rel(p, repo_root)
        if "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        if any(rel == ex or rel.startswith(ex.rstrip("/") + "/") for ex in exclude_dirs):
            continue
        n_files += 1
        try:
            n_bytes += p.stat().st_size
        except OSError:
            pass
        if SECRET_FILENAMES.search(rel):
            violations.append({"code": "secret_file", "file": rel,
                               "detail": "시크릿 파일명은 public 저장소 커밋 금지"})
            continue
        if _is_binary(p) or p.stat().st_size > 8 * 1024 * 1024:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        for name, rx in SECRET_PATTERNS:
            m = rx.search(text)
            if m:
                line_no = text.count("\n", 0, m.start()) + 1
                violations.append({"code": "secret_value", "file": rel, "line": line_no,
                                   "pattern": name, "detail": f"시크릿 패턴 {name} (값 미출력)"})
                break
        for w in SECRET_WORDS:
            m = _env_assign_re(w).search(text)
            if m:
                line_no = text.count("\n", 0, m.start()) + 1
                violations.append({"code": "secret_env_name", "file": rel, "line": line_no,
                                   "pattern": w, "detail": f"시크릿 환경변수 이름 {w} 값 대입 노출"})
                break
    return violations, n_files, n_bytes


def iter_job_paths(job: dict) -> list[tuple[str, str]]:
    """job 에서 파일 경로로 보이는 문자열 추출 → [(field, value)]."""
    out: list[tuple[str, str]] = []

    def is_path(v) -> bool:
        if not isinstance(v, str) or not v.strip():
            return False
        s = v.strip()
        if "://" in s or s.startswith("data:") or len(s) > 300:
            return False
        return ("/" in s) or s.lower().endswith(PATH_LIKE_SUFFIXES)

    for i, sc in enumerate(job.get("scenes") or []):
        if not isinstance(sc, dict):
            continue
        for key in ("image", "audio", "image_path", "photo"):
            if is_path(sc.get(key)):
                out.append((f"scenes[{i}].{key}", sc[key].strip()))
    for i, a in enumerate(job.get("audio") or []):
        if is_path(a):
            out.append((f"audio[{i}]", a.strip()))
    for key in ("font", "font_path", "bgm_track_path"):
        if is_path(job.get(key)):
            val = job[key].strip()
            # 글꼴은 엔진이 FONT_DIR(=cloud/engine/fonts) 기준 파일명으로 찾는다 → 맨파일명은 그 경로로 검사
            if key in ("font", "font_path") and "/" not in val:
                val = "cloud/engine/fonts/" + val
            out.append((key, val))
    return out


def verify_manifest(repo_root: Path, manifest: dict[str, str], roots: list[str],
                    manifest_self: str = "") -> list[dict]:
    violations: list[dict] = []
    listed = dict(manifest)
    if manifest_self:
        listed.pop(manifest_self, None)
    seen = set()
    for root in roots:
        base = repo_root / root
        if not base.exists():
            violations.append({"code": "missing_root", "file": root, "detail": "허용 루트 없음"})
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            if "__pycache__" in p.parts or p.suffix == ".pyc":
                continue
            rel = _rel(p, repo_root)
            seen.add(rel)
            if manifest_self and rel == manifest_self:
                continue
            if rel not in listed:
                violations.append({"code": "unlisted_file", "file": rel,
                                   "detail": "manifest 에 없는 파일 — public 커밋 금지"})
                continue
            actual = sha256_file(p)
            if actual != listed[rel]:
                violations.append({"code": "hash_mismatch", "file": rel,
                                   "detail": f"sha256 불일치 (manifest {listed[rel][:12]}… != 실제 {actual[:12]}…)"})
    for rel in listed:
        if rel.startswith("cloud/inputs/") and rel not in seen:
            violations.append({"code": "missing_file", "file": rel, "detail": "manifest 에 있으나 파일 없음"})
    return violations


def validate(repo_root: Path, job_path: Path, allowlist_path: Path, manifest_path: Path | None = None,
             pins_path: Path | None = None, scan_dir: Path | None = None) -> dict:
    repo_root = repo_root.resolve()
    violations: list[dict] = []
    stats: dict = {}

    # ── 1) allowlist / episode ──
    allow = json.loads(allowlist_path.read_text(encoding="utf-8"))
    published = set(allow.get("published") or [])
    aliases = {k.lower(): v for k, v in (allow.get("aliases") or {}).items()}
    allowed_roots = list(allow.get("allowed_roots") or ["cloud/inputs/", "cloud/engine/"])

    try:
        job = json.loads(job_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {"schema": SCHEMA, "ok": False, "violations": [
            {"code": "bad_job", "detail": f"job JSON 파싱 실패: {e}"}], "stats": {}}
    raw_ep = job.get("episode_id") or job.get("episode") or ""
    ep = aliases.get(str(raw_ep).lower(), str(raw_ep))
    stats["episode_id"] = ep
    if not ep:
        violations.append({"code": "missing_episode_id", "detail": "job 에 episode_id 가 없음"})
    elif ep not in published:
        violations.append({"code": "unpublished_episode", "detail":
                           f"episode_id '{ep}' 가 allowlist.published 에 없음 — 미공개 원본은 public 저장소 금지"})

    # job 경로가 cloud/inputs/<ep>/ 안인지
    jrel = _rel(job_path, repo_root)
    stats["job_path"] = jrel
    if not jrel.startswith("cloud/inputs/"):
        violations.append({"code": "job_outside_inputs", "detail": f"job 경로가 cloud/inputs/ 밖: {jrel}"})
    elif ep and jrel.split("/")[2] != ep:
        violations.append({"code": "episode_dir_mismatch",
                           "detail": f"job 경로 폴더 '{jrel.split('/')[2]}' != episode_id '{ep}'"})

    # job JSON 자체 시크릿 스캔
    jtext = job_path.read_text(encoding="utf-8", errors="replace")
    for name, rx in SECRET_PATTERNS:
        if rx.search(jtext):
            violations.append({"code": "secret_value", "file": jrel, "pattern": name,
                               "detail": f"job JSON 안 시크릿 패턴 {name}"})
    for w in SECRET_WORDS:
        m = _env_assign_re(w).search(jtext)
        if m:
            violations.append({"code": "secret_env_name", "file": jrel, "line": jtext.count("\n", 0, m.start()) + 1,
                               "pattern": w, "detail": f"job JSON 안 시크릿 환경변수 이름 {w} 값 대입"})

    # ── 2) manifest ──
    manifest: dict[str, str] = {}
    if manifest_path:
        manifest = parse_manifest(manifest_path.read_text(encoding="utf-8"))
        stats["manifest_files"] = len(manifest)
        v = verify_manifest(repo_root, manifest, allowed_roots, manifest_self=_rel(manifest_path, repo_root))
        violations += v

    # ── 3) job 참조 경로 ──
    refs = iter_job_paths(job)
    stats["job_path_refs"] = len(refs)
    for field, val in refs:
        if val.startswith("/") or "\\" in val or ".." in Path(val).parts or val.startswith("~"):
            violations.append({"code": "bad_job_path", "field": field,
                               "detail": f"절대/상위 경로 참조 금지: {val[:80]}"})
            continue
        if not any(val.startswith(r) for r in allowed_roots):
            violations.append({"code": "path_outside_allowed_root", "field": field,
                               "detail": f"허용 루트 밖 참조: {val[:80]}"})
            continue
        fp = repo_root / val
        if not fp.exists():
            violations.append({"code": "missing_job_asset", "field": field, "detail": f"파일 없음: {val}"})
            continue
        if manifest:
            if val not in manifest:
                violations.append({"code": "asset_not_in_manifest", "field": field, "detail": val})
            elif sha256_file(fp) != manifest[val]:
                violations.append({"code": "asset_hash_mismatch", "field": field, "detail": val})

    # ── 4) cloud/ 트리 시크릿 스캔 ──
    sdir = scan_dir or (repo_root / "cloud")
    sv, n_files, n_bytes = scan_secrets(repo_root, sdir)
    stats["files_scanned"] = n_files
    stats["bytes_scanned"] = n_bytes
    violations += sv

    # ── 5) pins (옵션) ──
    if pins_path and pins_path.exists():
        pins = json.loads(pins_path.read_text(encoding="utf-8"))
        for rel, want in (pins.get("fonts") or {}).items():
            fp = repo_root / rel
            if not fp.exists():
                violations.append({"code": "pin_missing", "file": rel, "detail": "핀 파일 없음"})
            else:
                got = sha256_file(fp)
                if got != want:
                    violations.append({"code": "pin_font_mismatch", "file": rel,
                                       "detail": f"폰트 sha 불일치 {got[:12]}… != {want[:12]}…"})
        if pins.get("engine_sha256"):
            for rel, want in pins["engine_sha256"].items():
                if str(want).startswith("SET_AT_DEPLOY"):
                    continue
                fp = repo_root / rel
                if not fp.exists():
                    violations.append({"code": "pin_missing", "file": rel, "detail": "엔진 핀 파일 없음"})
                elif sha256_file(fp) != want:
                    violations.append({"code": "pin_engine_mismatch", "file": rel,
                                       "detail": f"엔진 sha 불일치"})

    return {"schema": SCHEMA, "ok": not violations, "violations": violations, "stats": stats,
            "published": sorted(published), "episode_id": ep}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Public 저장소 보안 가드 (시크릿·미공개 원본 0%)")
    ap.add_argument("--repo-root", default=".")
    ap.add_argument("--job", required=True)
    ap.add_argument("--allowlist", required=True)
    ap.add_argument("--manifest", default="")
    ap.add_argument("--pins", default="")
    ap.add_argument("--scan-dir", default="", help="시크릿 스캔 폴더 (기본 <repo-root>/cloud)")
    ap.add_argument("--json-out", default="")
    a = ap.parse_args(argv)
    root = Path(a.repo_root)
    rep = validate(root, Path(a.job), Path(a.allowlist),
                   Path(a.manifest) if a.manifest else None,
                   Path(a.pins) if a.pins else None,
                   Path(a.scan_dir) if a.scan_dir else None)
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    if rep["ok"]:
        print(f"[security_guard] PASS — episode={rep.get('episode_id')} files={rep['stats'].get('files_scanned')} "
              f"refs={rep['stats'].get('job_path_refs')} manifest={rep['stats'].get('manifest_files')}")
        print(json.dumps(rep, ensure_ascii=False))
        return 0
    print(f"[security_guard] FAIL — violations={len(rep['violations'])}", file=sys.stderr)
    for v in rep["violations"][:50]:
        print("  - " + json.dumps(v, ensure_ascii=False), file=sys.stderr)
    print(json.dumps(rep, ensure_ascii=False))
    return 1


if __name__ == "__main__":
    sys.exit(main())
