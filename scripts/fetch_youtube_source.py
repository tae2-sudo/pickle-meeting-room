#!/usr/bin/env python3
"""유튜브 원본 MP4 → 구글 드라이브 `쇼츠 업로드함` 저장 (GitHub Actions 러너용).

쇼츠 제작실의 「유튜브 주소 → 드라이브로 바로 저장」 버튼이 workflow_dispatch 로
`.github/workflows/fetch-youtube-source.yml` 을 돌리면, 이 스크립트가 러너에서
1) yt-dlp 로 mp4(기본 1080p 이하)를 내려받고
2) 같은 OAuth 리프레시 토큰으로 드라이브 폴더에 resumable 업로드한다.

- 표준 라이브러리만 사용(런너에는 yt-dlp 만 pip 로 설치).
- 성공/실패 모두 stdout 마지막 줄에 `RESULT_JSON {...}` 한 줄을 남긴다.
  (Edge Function 은 run 상태와 드라이브 목록으로 확인하므로 이 줄은 로그·요약용)
- 시크릿 값은 절대 출력하지 않는다.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_FOLDER = "1hrK0h2ZKoFS2iBwsjnesNY4oP519mI08"
UA = "pickle-meeting-room-source-fetcher/1.0"
CHUNK = 8 * 1024 * 1024

# 유튜브가 데이터센터 IP 를 봇으로 볼 때를 대비해, 클라이언트 조합을 바꿔 가며 시도한다.
ATTEMPTS = [
    ["--extractor-args", "youtube:player_client=default,web_safari"],
    ["--extractor-args", "youtube:player_client=tv,web_embedded"],
    ["--extractor-args", "youtube:player_client=android_vr,ios"],
    ["--impersonate", "chrome"],
]


def log(msg: str) -> None:
    print(msg, flush=True)


def mask(text: str) -> str:
    """에러 메시지에서 토큰처럼 보이는 값을 지운다."""
    text = re.sub(r"ya29\.[A-Za-z0-9_\-\.]+", "ya29.***", text)
    text = re.sub(r"1//[A-Za-z0-9_\-]{10,}", "1//***", text)
    for k in ("GOOGLE_DRIVE_CLIENT_SECRET", "GOOGLE_DRIVE_REFRESH_TOKEN"):
        v = (os.environ.get(k) or "").strip()
        if v and len(v) > 6:
            text = text.replace(v, "***")
    return text


def finish(payload: dict, code: int = 0) -> None:
    log("RESULT_JSON " + json.dumps(payload, ensure_ascii=False))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as f:
                if payload.get("ok"):
                    f.write("### ✅ 유튜브 원본 → 드라이브 저장 완료\n\n")
                    f.write(f"- 파일: `{payload.get('name')}`\n")
                    f.write(f"- 용량: {payload.get('size', 0) / 1048576:.1f} MB\n")
                    f.write(f"- 영상: {payload.get('title') or '-'}\n")
                    f.write(f"- 길이: {payload.get('duration') or '-'}\n")
                    f.write(f"- 드라이브: {payload.get('webViewLink')}\n")
                else:
                    f.write("### ❌ 유튜브 원본 저장 실패\n\n")
                    f.write(f"- 이유: {payload.get('error')}\n")
        except OSError:
            pass
    sys.exit(code)


# ────────────────────────────── Drive ──────────────────────────────
def drive_token() -> tuple[str | None, str | None]:
    cid = (os.environ.get("GOOGLE_DRIVE_CLIENT_ID") or "").strip()
    csec = (os.environ.get("GOOGLE_DRIVE_CLIENT_SECRET") or "").strip()
    ref = (os.environ.get("GOOGLE_DRIVE_REFRESH_TOKEN") or "").strip()
    if not (cid and csec and ref):
        return None, "드라이브 인증 정보(GOOGLE_DRIVE_*)가 러너에 없습니다."
    data = urllib.parse.urlencode({
        "client_id": cid, "client_secret": csec,
        "refresh_token": ref, "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            tok = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return None, "드라이브 토큰 갱신 실패: " + mask(e.read().decode()[:200])
    except Exception as e:  # noqa: BLE001
        return None, "드라이브 토큰 갱신 오류: " + mask(str(e))
    token = tok.get("access_token")
    if not token:
        return None, "드라이브 토큰이 비어 있습니다."
    return token, None


def drive_find(token: str, folder: str, name: str) -> dict | None:
    q = f"name = '{name.replace(chr(39), chr(92) + chr(39))}' and '{folder}' in parents and trashed = false"
    url = ("https://www.googleapis.com/drive/v3/files?"
           + urllib.parse.urlencode({"q": q, "fields": "files(id,name,size,webViewLink)", "pageSize": "3"}))
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            files = (json.loads(r.read().decode()).get("files") or [])
    except Exception:  # noqa: BLE001 - 중복 확인은 실패해도 업로드를 계속한다
        return None
    return files[0] if files else None


def drive_upload(token: str, folder: str, path: str, name: str, timeout: int) -> tuple[dict | None, str | None]:
    size = os.path.getsize(path)
    init = urllib.request.Request(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,name,size,webViewLink",
        data=json.dumps({"name": name, "parents": [folder]}).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "video/mp4",
            "X-Upload-Content-Length": str(size),
            "User-Agent": UA,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(init, timeout=60) as r:
            session = r.headers.get("location")
    except urllib.error.HTTPError as e:
        return None, "업로드 세션 생성 실패: " + mask(e.read().decode()[:300])
    if not session:
        return None, "업로드 세션 주소를 받지 못했습니다."

    deadline = time.time() + timeout
    offset = 0
    with open(path, "rb") as f:
        while offset < size:
            if time.time() > deadline:
                return None, "드라이브 업로드 시간 초과"
            f.seek(offset)
            chunk = f.read(CHUNK)
            end = offset + len(chunk) - 1
            req = urllib.request.Request(
                session, data=chunk, method="PUT",
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end}/{size}",
                    "User-Agent": UA,
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=180) as r:
                    body = r.read().decode()
                    return json.loads(body), None
            except urllib.error.HTTPError as e:
                if e.code == 308:          # Resume Incomplete
                    rng = e.headers.get("range") or ""
                    m = re.search(r"bytes=0-(\d+)", rng)
                    offset = (int(m.group(1)) + 1) if m else end + 1
                    log(f"  … {offset}/{size} bytes")
                    continue
                if e.code == 404:          # 세션 만료
                    return None, "업로드 세션이 만료되었습니다."
                return None, f"드라이브 업로드 실패 ({e.code}): " + mask(e.read().decode()[:300])
    return None, "드라이브 업로드가 끝나지 않았습니다."


# ────────────────────────────── yt-dlp ──────────────────────────────
def guess_video_id(url: str) -> str:
    m = (re.search(r"(?:v=|/shorts/|/live/|youtu\.be/|/embed/)([A-Za-z0-9_-]{11})", url)
         or re.search(r"^([A-Za-z0-9_-]{11})$", url))
    return m.group(1) if m else ""


def safe_name(text: str, limit: int = 90) -> str:
    text = re.sub(r"[\\/:*?\"<>|\n\r\t]+", " ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].strip() or "youtube-source"


def ytdlp(args: list[str], timeout: int) -> tuple[int, str]:
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--no-playlist",
           "--retries", "5", "--fragment-retries", "5"] + args
    log("  $ yt-dlp " + " ".join(args))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "yt-dlp 시간 초과"
    out = (p.stdout or "") + (p.stderr or "")
    return p.returncode, out.strip()


def download(url: str, out_dir: str, max_height: str, cookie_file: str | None) -> tuple[str | None, dict, str]:
    fmt = (f"bv*[ext=mp4][height<={max_height}]+ba[ext=m4a]/"
           f"b[ext=mp4][height<={max_height}]/bv*[height<={max_height}]+ba/b")
    errors = []
    for i, extra in enumerate(ATTEMPTS, 1):
        for f in glob.glob(os.path.join(out_dir, "source*")):
            try:
                os.remove(f)
            except OSError:
                pass
        args = [
            "-f", fmt, "--merge-output-format", "mp4",
            "--write-info-json", "--no-mtime",
            "-o", os.path.join(out_dir, "source.%(ext)s"),
        ] + extra
        if cookie_file:
            args += ["--cookies", cookie_file]
        args.append(url)
        code, out = ytdlp(args, timeout=1500)
        files = [p for p in glob.glob(os.path.join(out_dir, "source.*"))
                 if not p.endswith(".info.json") and not p.endswith(".part")]
        if code == 0 and files:
            info = {}
            info_path = os.path.join(out_dir, "source.info.json")
            if os.path.exists(info_path):
                try:
                    with open(info_path, encoding="utf-8") as f:
                        info = json.load(f)
                except (OSError, ValueError):
                    info = {}
            log(f"  ✓ 시도 {i} 성공: {os.path.basename(files[0])}")
            return files[0], info, ""
        tail = " ".join(out.splitlines()[-4:])[-500:]
        log(f"  ✗ 시도 {i} 실패({code}): {tail}")
        errors.append(f"[시도 {i}] {tail}")
    return None, {}, " / ".join(errors)[-900:]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--filename", default="")
    ap.add_argument("--max-height", default="1080")
    ap.add_argument("--folder", default=DEFAULT_FOLDER)
    ap.add_argument("--out-dir", default="out")
    a = ap.parse_args()

    url = a.url.strip()
    max_height = (a.max_height or "1080").strip()
    if not re.fullmatch(r"\d{3,4}", max_height):
        max_height = "1080"
    os.makedirs(a.out_dir, exist_ok=True)

    cookie_file = None
    cookies_txt = (os.environ.get("YT_COOKIES") or "").strip()
    if cookies_txt:
        cookie_file = os.path.join(a.out_dir, "cookies.txt")
        with open(cookie_file, "w", encoding="utf-8") as f:
            f.write(cookies_txt if cookies_txt.endswith("\n") else cookies_txt + "\n")
        log("쿠키 파일 준비 완료(값은 출력하지 않음)")

    log(f"1) 다운로드: {url}")
    path, info, err = download(url, a.out_dir, max_height, cookie_file)
    if not path:
        finish({"ok": False, "error": "유튜브에서 내려받지 못했습니다. " + err}, 1)

    vid = str(info.get("id") or guess_video_id(url))
    title = str(info.get("title") or "")
    duration = info.get("duration")
    if a.filename.strip():
        name = a.filename.strip()
        if not name.lower().endswith(".mp4"):
            name += ".mp4"
    else:
        base = safe_name(title) or "youtube-source"
        name = f"{base}{(' [' + vid + ']') if vid else ''}.mp4"
    name = safe_name(name, 120)
    if not name.lower().endswith(".mp4"):
        name += ".mp4"
    size = os.path.getsize(path)
    log(f"  · {name} · {size / 1048576:.1f} MB" + (f" · {duration}초" if duration else ""))

    log("2) 드라이브 업로드")
    token, terr = drive_token()
    if not token:
        finish({"ok": False, "error": terr or "드라이브 인증 실패"}, 1)
    existing = drive_find(token, a.folder, name)
    if existing:
        log(f"  ↺ 이미 같은 이름의 파일이 있습니다: {existing.get('id')}")
        finish({"ok": True, "reused": True, "id": existing.get("id"), "name": existing.get("name"),
                "size": int(existing.get("size") or size), "webViewLink": existing.get("webViewLink"),
                "title": title, "duration": duration})
    up, uerr = drive_upload(token, a.folder, path, name, timeout=1500)
    if not up:
        finish({"ok": False, "error": uerr or "드라이브 업로드 실패", "name": name, "size": size}, 1)
    log(f"  ✓ 업로드 완료: {up.get('webViewLink')}")
    finish({"ok": True, "reused": False, "id": up.get("id"), "name": up.get("name") or name,
            "size": size, "webViewLink": up.get("webViewLink"), "title": title, "duration": duration})


if __name__ == "__main__":
    main()
