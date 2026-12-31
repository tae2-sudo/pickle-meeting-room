#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""클라우드 10샤드 ↔ 태블릿 8788 하이브리드 제출 클라이언트 + 자동 폴백 (E6/P24, 2026-12-30)

라우팅:
  auto   : ① 클라우드 후보(공개 검증 통과 job · cloud_shards=10)면 GitHub Actions 워크플로를
              `gh workflow run cloud_render_10shard.yml -f job_path=...` 로 제출 → 완료 폴링
           ② 성공(≤ --cloud-timeout) → `final-part-*` 청크 아티팩트(각 ≤25MiB)만 받아
              `artifact_chunks.merge` 로 로컬 병합 + sha256/ffprobe 검증
           ③ 실패·지연(타임아웃) 시 런을 취소(best-effort)하고 **태블릿 8788 자동 폴백**
              (`POST /render-longform` → `GET /status/<job_id>` 폴링)
  cloud  : 클라우드만 (폴백 없음)
  tablet : 태블릿만

서브커맨드:
  submit  job 을 라우팅대로 제출
  fetch   이미 끝난 클라우드 run 의 최종 청크 아티팩트만 받아 병합 (로컬 병합 헬퍼)
  merge   이미 내려받은 청크 폴더 + chunks_manifest.json 병합

보안:
  · 토큰은 `--token-file` 또는 env `TABLET_DL_TOKEN` 에서만 읽고 절대 출력하지 않는다.
  · `--dry-run` 은 네트워크 쓰기(gh workflow run / POST) 없이 결정·명령만 출력.

사용:
  python3 cloud_or_tablet_render.py submit --job cloud/inputs/case404_ep09/job.json --out final.mp4
  python3 cloud_or_tablet_render.py submit --job my_job.json --mode tablet --tablet-url https://x.trycloudflare.com \
      --token-file ~/dl_token.txt --out final.mp4
  python3 cloud_or_tablet_render.py fetch --run-id 52661774983 --out final.mp4
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_REPO = "tae2-sudo/pickle-meeting-room"
DEFAULT_WORKFLOW = "cloud_render_10shard.yml"
DEFAULT_CLOUD_TIMEOUT = 300.0
DEFAULT_TABLET_TIMEOUT = 3600.0
DEFAULT_POLL = 5.0
CHUNK_PREFIX = "final-part-"

# ── 테스트에서 monkeypatch 할 수 있는 HTTP 헬퍼 ─────────────────────────────
def http_json(method: str, url: str, body: dict | None = None, headers: dict | None = None,
              timeout: float = 20.0) -> dict:
    data = None
    h = dict(headers or {})
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    return json.loads(raw or "{}")


def http_download(url: str, out_path: Path, headers: dict | None = None, timeout: float = 120.0) -> int:
    req = urllib.request.Request(url, headers=headers or {})
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with urllib.request.urlopen(req, timeout=timeout) as r, open(out_path, "wb") as f:
        while True:
            blk = r.read(1 << 20)
            if not blk:
                break
            f.write(blk)
            n += len(blk)
    return n


class Runner:
    """subprocess 래퍼 (테스트 주입용)."""

    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run
        self.log: list[list[str]] = []

    def __call__(self, cmd: list[str], timeout: float = 120.0) -> tuple[int, str, str]:
        self.log.append(list(cmd))
        if self.dry_run:
            return 0, "", ""
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            return r.returncode, r.stdout or "", r.stderr or ""
        except subprocess.TimeoutExpired:
            return 124, "", "timeout"
        except FileNotFoundError as e:
            return 127, "", str(e)


# ─────────────────────────── 클라우드 경로 ───────────────────────────

def cloud_eligible(job: dict, mode: str) -> tuple[bool, str]:
    if mode == "tablet":
        return False, "mode=tablet"
    if job.get("cloud") is False or job.get("cloud_shards") == 0:
        return False, "job.cloud_shards=0"
    shards = job.get("cloud_shards")
    if shards is not None and int(shards) != 10:
        return False, f"job.cloud_shards={shards} (공식은 10 고정)"
    return True, "ok"


def run_public_guard(job_path: Path, allowlist: Path | None, manifest: Path | None,
                     pins: Path | None, repo_root: Path) -> tuple[bool, str]:
    """security_guard 가 있으면 호출해 공개 검증 통과 여부 확인."""
    if allowlist is None:
        return True, "allowlist 미지정 (워크플로 plan 단계 security_guard 가 최종 차단)"
    guard = Path(__file__).with_name("security_guard.py")
    if not guard.exists():
        return True, "security_guard.py 없음 — 워크플로 plan 단계에서 차단"
    sys.path.insert(0, str(Path(__file__).parent))
    try:
        import security_guard as SG  # noqa: PLC0415
        rep = SG.validate(repo_root, job_path, allowlist, manifest, pins)
        if rep["ok"]:
            return True, f"security_guard PASS episode={rep.get('episode_id')}"
        codes = sorted({v["code"] for v in rep["violations"]})
        return False, f"security_guard FAIL: {','.join(codes)}"
    except Exception as e:  # noqa: BLE001
        return False, f"security_guard 오류: {type(e).__name__}: {e}"


def submit_cloud(repo: str, workflow: str, ref: str, job_path_in_repo: str, chunks_mb: int,
                 timeout_s: float, poll_s: float, runner: Runner,
                 start_wait_s: float = 60.0) -> dict:
    t0 = time.time()
    cmd = ["gh", "workflow", "run", workflow, "-R", repo, "--ref", ref,
           "-f", f"job_path={job_path_in_repo}", "-f", f"publish_chunks_mb={chunks_mb}"]
    if runner.dry_run:
        return {"ok": False, "dry_run": True, "step": "workflow_run", "cmd": cmd,
                "eligible": True}

    rc, out, err = runner(cmd, timeout=60)
    if rc != 0:
        return {"ok": False, "reason": f"gh workflow run rc={rc}", "stderr": err[-300:]}

    # run id 찾기 (제출 시각 이후 workflow_dispatch 런)
    run_id = None
    deadline = time.time() + start_wait_s
    while time.time() < deadline:
        rc, out, err = runner(["gh", "run", "list", "-R", repo, "--workflow", workflow,
                               "--branch", ref, "--event", "workflow_dispatch", "--limit", "5",
                               "--json", "databaseId,createdAt,status,conclusion,event"], timeout=30)
        if rc == 0 and out.strip():
            try:
                runs = json.loads(out)
            except Exception:  # noqa: BLE001
                runs = []
            for r in runs:
                if r.get("event") in (None, "workflow_dispatch") and r.get("databaseId"):
                    run_id = int(r["databaseId"])
                    break
        if run_id:
            break
        time.sleep(min(poll_s, 2.0))
    if not run_id:
        return {"ok": False, "reason": "run_id not found after submit"}

    # 완료 폴링
    status = ""
    conclusion = None
    while time.time() - t0 < timeout_s:
        rc, out, err = runner(["gh", "run", "view", str(run_id), "-R", repo,
                               "--json", "status,conclusion"], timeout=30)
        if rc == 0 and out.strip():
            try:
                d = json.loads(out)
                status = d.get("status") or ""
                conclusion = d.get("conclusion")
            except Exception:  # noqa: BLE001
                pass
        if status == "completed":
            break
        time.sleep(poll_s)
    elapsed = round(time.time() - t0, 1)
    if status != "completed":
        # 타임아웃 → 런 취소(best-effort) 후 폴백 신호
        runner(["gh", "run", "cancel", str(run_id), "-R", repo], timeout=30)
        return {"ok": False, "reason": "timeout", "run_id": run_id, "elapsed_s": elapsed,
                "timeout_s": timeout_s}
    if conclusion != "success":
        return {"ok": False, "reason": f"conclusion={conclusion}", "run_id": run_id, "elapsed_s": elapsed}
    return {"ok": True, "run_id": run_id, "elapsed_s": elapsed, "conclusion": conclusion}


def list_run_artifacts(repo: str, run_id: int, runner: Runner) -> list[dict]:
    rc, out, err = runner(["gh", "api", f"repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100"], timeout=60)
    if rc != 0:
        raise RuntimeError(f"gh api artifacts rc={rc}: {err[-200:]}")
    d = json.loads(out or "{}")
    return d.get("artifacts") or []


def fetch_final(repo: str, run_id: int, out_path: Path, work_dir: Path, runner: Runner,
                chunk_prefix: str = CHUNK_PREFIX) -> dict:
    """final-part-* 청크 아티팩트만 받아 로컬 병합 + sha256 검증 (100MB 413 우회)."""
    artifacts = list_run_artifacts(repo, run_id, runner)
    parts = sorted([a for a in artifacts if str(a.get("name", "")).startswith(chunk_prefix)],
                   key=lambda a: str(a.get("name")))
    if not parts:
        return {"ok": False, "reason": "no final-part-* chunk artifacts", "artifacts":
                [a.get("name") for a in artifacts]}
    work_dir.mkdir(parents=True, exist_ok=True)
    merged_dir = work_dir / "chunks"
    merged_dir.mkdir(parents=True, exist_ok=True)
    manifest = None
    sizes = {}
    for a in parts:
        name = a["name"]
        dest = work_dir / name
        dest.mkdir(parents=True, exist_ok=True)
        rc, out, err = runner(["gh", "run", "download", str(run_id), "-R", repo, "-n", name, "-D", str(dest)],
                              timeout=180)
        if rc != 0:
            return {"ok": False, "reason": f"download {name} rc={rc}", "stderr": err[-300:]}
        sizes[name] = int(a.get("size_in_bytes") or 0)
        for f in dest.rglob("*"):
            if not f.is_file():
                continue
            if f.name == "chunks_manifest.json" and manifest is None:
                manifest = json.loads(f.read_text(encoding="utf-8"))
            # 청크 파일은 한 폴더로 모은다 (이름 unique)
            if f.name != "chunks_manifest.json":
                tgt = merged_dir / f.name
                if not tgt.exists():
                    _move(f, tgt)
    if manifest is None:
        return {"ok": False, "reason": "chunks_manifest.json not found in artifacts"}
    manifest_path = merged_dir / "chunks_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    sys.path.insert(0, str(Path(__file__).parent))
    import artifact_chunks as AC  # noqa: PLC0415
    try:
        res = AC.merge_chunks(merged_dir, manifest_path, out_path)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"merge failed: {type(e).__name__}: {e}"}
    res.update({"ok": True, "run_id": run_id, "artifacts": [a["name"] for a in parts],
                "artifact_sizes": sizes})
    return res


def _move(src: Path, dst: Path) -> None:
    import shutil
    shutil.move(str(src), str(dst))


# ─────────────────────────── 태블릿 8788 경로 ───────────────────────────

def tablet_submit(tablet_url: str, token: str, job: dict, timeout_s: float = DEFAULT_TABLET_TIMEOUT,
                  poll_s: float = DEFAULT_POLL, out_path: Path | None = None,
                  dry_run: bool = False) -> dict:
    base = tablet_url.rstrip("/")
    t0 = time.time()
    if dry_run:
        return {"ok": False, "dry_run": True, "step": "tablet_submit",
                "health_url": base + "/health", "post_url": base + "/render-longform",
                "token_present": bool(token)}
    try:
        health = http_json("GET", base + "/health", timeout=15)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"tablet /health unreachable: {type(e).__name__}: {e}"}
    hdr = {"X-Tablet-Token": token}
    try:
        resp = http_json("POST", base + "/render-longform", body=job, headers=hdr, timeout=30)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "reason": f"tablet POST /render-longform HTTP {e.code}", "detail": detail}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"tablet POST failed: {type(e).__name__}: {e}"}
    if not resp.get("ok"):
        return {"ok": False, "reason": "tablet rejected job", "response": resp}
    jid = resp.get("job_id")
    key = resp.get("key") or ""
    status_url = base + str(resp.get("status_url") or f"/status/{jid}")
    last = None
    while time.time() - t0 < timeout_s:
        try:
            st = http_json("GET", status_url, headers={"X-Tablet-Token": token}, timeout=20)
        except Exception as e:  # noqa: BLE001
            time.sleep(poll_s)
            continue
        last = st
        s = str(st.get("status") or "").lower()
        if s in ("done", "error", "cancel", "cancelled", "failed"):
            break
        time.sleep(poll_s)
    elapsed = round(time.time() - t0, 1)
    s = str((last or {}).get("status") or "").lower()
    if s != "done":
        return {"ok": False, "reason": f"tablet job status={s or 'timeout'}", "job_id": jid,
                "elapsed_s": elapsed, "health_busy": bool(health.get("busy"))}
    out_url = base + f"/output/{jid}.mp4?k={key}"
    result = {"ok": True, "job_id": jid, "status": "done", "elapsed_s": elapsed,
              "output_url": out_url, "health_busy": bool(health.get("busy"))}
    if out_path is not None:
        try:
            n = http_download(out_url, out_path, timeout=300)
            result.update({"out": str(out_path), "bytes": n})
        except Exception as e:  # noqa: BLE001
            result.update({"ok": False, "reason": f"output download failed: {type(e).__name__}: {e}"})
    return result


# ─────────────────────────── 오케스트레이션 ───────────────────────────

def submit(job_path: Path, mode: str, out_path: Path, repo: str, workflow: str, ref: str,
           job_path_in_repo: str | None, chunks_mb: int, cloud_timeout: float,
           tablet_timeout: float, poll_s: float, tablet_url: str, token: str,
           allowlist: Path | None, manifest: Path | None, pins: Path | None, repo_root: Path,
           fallback: bool = True, dry_run: bool = False, work_dir: Path | None = None,
           runner: Runner | None = None) -> dict:
    runner = runner or Runner(dry_run=dry_run)
    job = json.loads(job_path.read_text(encoding="utf-8"))
    res: dict = {"mode": mode, "job": str(job_path),
                 "cloud_eligible": False, "fallback_used": False}

    # 1) 라우팅 결정
    eligible, why = cloud_eligible(job, mode)
    res["cloud_eligible"] = eligible
    res["route_reason"] = why
    if eligible:
        g_ok, g_why = run_public_guard(job_path, allowlist, manifest, pins, repo_root)
        res["guard"] = g_why
        if not g_ok:
            eligible = False
            res["cloud_eligible"] = False
            res["route_reason"] = g_why

    cloud_res = None
    if mode == "cloud" and not eligible:
        res.update({"ok": False, "source": "cloud", "reason": why})
        return res
    if eligible or mode == "cloud":
        if not job_path_in_repo:
            if job_path.as_posix().startswith("cloud/"):
                job_path_in_repo = job_path.as_posix()
            elif dry_run:
                job_path_in_repo = "<cloud/inputs/<episode>/job.json>"
        if not job_path_in_repo:
            cloud_res = {"ok": False, "reason": "job_path_in_repo 미지정 (cloud/inputs/... 경로 필요)"}
        else:
            cloud_res = submit_cloud(repo, workflow, ref, job_path_in_repo, chunks_mb,
                                     cloud_timeout, poll_s, runner)
            res["cloud"] = cloud_res
            if cloud_res.get("dry_run"):
                return res
            if cloud_res.get("ok"):
                wd = work_dir or (out_path.parent / ".cloud_fetch")
                fetch = fetch_final(repo, int(cloud_res["run_id"]), out_path, wd, runner)
                res["fetch"] = fetch
                if fetch.get("ok"):
                    res.update({"ok": True, "source": "cloud", "out": str(out_path),
                                "elapsed_s": cloud_res.get("elapsed_s")})
                    return res
                cloud_res = {"ok": False, "reason": "fetch/merge failed", "fetch": fetch}
                res["cloud"] = cloud_res

    # 2) 태블릿 8788 폴백 (or tablet-first)
    if mode == "cloud" or (eligible and not fallback):
        res.update({"ok": False, "source": "cloud", "reason": (cloud_res or {}).get("reason", "cloud failed")})
        return res

    if eligible:
        res["fallback_used"] = True
    if not tablet_url:
        res.update({"ok": False, "reason": "tablet_url 미지정 — 폴백 불가"})
        return res
    if dry_run:
        res["tablet_dry_run"] = {
            "health_url": tablet_url.rstrip("/") + "/health",
            "post_url": tablet_url.rstrip("/") + "/render-longform",
            "token_present": bool(token),
        }
        res["ok"] = None
        return res
    tre = tablet_submit(tablet_url, token, job, timeout_s=tablet_timeout, poll_s=poll_s,
                        out_path=out_path)
    res["tablet"] = tre
    if tre.get("ok"):
        res.update({"ok": True, "source": "tablet", "out": str(out_path),
                    "elapsed_s": tre.get("elapsed_s")})
    else:
        res.update({"ok": False, "source": "tablet", "reason": tre.get("reason")})
    return res


# ─────────────────────────── CLI ───────────────────────────

def _read_token(token_file: str) -> str:
    if token_file:
        p = Path(token_file).expanduser()
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
    return os.environ.get("TABLET_DL_TOKEN", "").strip()


def _read_tablet_url(url: str, url_file: str) -> str:
    if url:
        return url.strip().rstrip("/")
    if url_file:
        p = Path(url_file).expanduser()
        if p.exists():
            return p.read_text(encoding="utf-8").strip().splitlines()[0].strip().rstrip("/")
    return os.environ.get("TABLET_RENDER_URL", "").strip().rstrip("/")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="클라우드 10샤드 ↔ 태블릿 8788 하이브리드 제출/폴백")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("submit")
    sp.add_argument("--job", required=True)
    sp.add_argument("--mode", choices=["auto", "cloud", "tablet"], default="auto")
    sp.add_argument("--out", default="")
    sp.add_argument("--repo", default=DEFAULT_REPO)
    sp.add_argument("--workflow", default=DEFAULT_WORKFLOW)
    sp.add_argument("--ref", default="main")
    sp.add_argument("--job-path-in-repo", default="")
    sp.add_argument("--chunks-mb", type=int, default=25)
    sp.add_argument("--cloud-timeout", type=float, default=DEFAULT_CLOUD_TIMEOUT)
    sp.add_argument("--tablet-timeout", type=float, default=DEFAULT_TABLET_TIMEOUT)
    sp.add_argument("--poll", type=float, default=DEFAULT_POLL)
    sp.add_argument("--tablet-url", default="")
    sp.add_argument("--tablet-url-file", default="")
    sp.add_argument("--token-file", default="")
    sp.add_argument("--allowlist", default="")
    sp.add_argument("--manifest", default="")
    sp.add_argument("--pins", default="")
    sp.add_argument("--repo-root", default=".")
    sp.add_argument("--no-fallback", action="store_true")
    sp.add_argument("--work-dir", default="")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--json-out", default="")

    fp = sub.add_parser("fetch")
    fp.add_argument("--run-id", type=int, required=True)
    fp.add_argument("--repo", default=DEFAULT_REPO)
    fp.add_argument("--out", required=True)
    fp.add_argument("--work-dir", default="")
    fp.add_argument("--dry-run", action="store_true")

    mp = sub.add_parser("merge")
    mp.add_argument("--parts", required=True, help="청크 파일들이 있는 폴더")
    mp.add_argument("--manifest", required=True, help="chunks_manifest.json")
    mp.add_argument("--out", required=True)

    a = ap.parse_args(argv)

    if a.cmd == "merge":
        sys.path.insert(0, str(Path(__file__).parent))
        import artifact_chunks as AC  # noqa: PLC0415
        try:
            r = AC.merge_chunks(Path(a.parts), Path(a.manifest), Path(a.out))
        except Exception as e:  # noqa: BLE001
            print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
            return 1
        print(json.dumps(r, ensure_ascii=False))
        return 0

    if a.cmd == "fetch":
        runner = Runner(dry_run=a.dry_run)
        wd = Path(a.work_dir) if a.work_dir else (Path(a.out).parent / f".cloud_fetch_{a.run_id}")
        if a.dry_run:
            print(json.dumps({"ok": None, "dry_run": True, "run_id": a.run_id,
                              "would_fetch": f"final-part-* ≤25MiB → merge → {a.out}"}, ensure_ascii=False))
            return 0
        r = fetch_final(a.repo, a.run_id, Path(a.out), wd, runner)
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r.get("ok") else 1

    # submit
    out_path = Path(a.out) if a.out else Path(Path(a.job).stem + "_final.mp4")
    token = _read_token(a.token_file)
    tablet_url = _read_tablet_url(a.tablet_url, a.tablet_url_file)
    runner = Runner(dry_run=a.dry_run)
    res = submit(
        Path(a.job), a.mode, out_path, a.repo, a.workflow, a.ref,
        a.job_path_in_repo or None, a.chunks_mb, a.cloud_timeout, a.tablet_timeout, a.poll,
        tablet_url, token,
        Path(a.allowlist) if a.allowlist else None,
        Path(a.manifest) if a.manifest else None,
        Path(a.pins) if a.pins else None,
        Path(a.repo_root), fallback=not a.no_fallback, dry_run=a.dry_run,
        work_dir=Path(a.work_dir) if a.work_dir else None, runner=runner,
    )
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False))
    if a.dry_run:
        return 0
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
