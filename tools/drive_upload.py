#!/usr/bin/env python3
"""구글 드라이브 업로드 (리프레시 토큰 → 액세스 토큰 → multipart 업로드).

워크플로(drive-upload.yml)에서 GOOGLE_DRIVE_* 시크릿으로 실행한다.
사용: python3 tools/drive_upload.py <로컬파일> [폴더ID] [표시이름]
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

CID = os.environ["GOOGLE_DRIVE_CLIENT_ID"].strip()
CSEC = os.environ["GOOGLE_DRIVE_CLIENT_SECRET"].strip()
RTOK = os.environ["GOOGLE_DRIVE_REFRESH_TOKEN"].strip()
FOLDER = (sys.argv[2] if len(sys.argv) > 2 else "").strip() or None
NAME = (sys.argv[3] if len(sys.argv) > 3 else "").strip() or None
SRC = Path(sys.argv[1])


def access_token() -> str:
    body = urllib.parse.urlencode({"client_id": CID, "client_secret": CSEC,
                                   "refresh_token": RTOK,
                                   "grant_type": "refresh_token"}).encode()
    req = urllib.request.Request("https://oauth2.googleapis.com/token", data=body,
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["access_token"]


def upload(path: Path) -> dict:
    token = access_token()
    meta = {"name": NAME or path.name}
    if FOLDER:
        meta["parents"] = [FOLDER]
    boundary = "pickleupload"
    data = path.read_bytes()
    head = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps(meta)}\r\n--{boundary}\r\nContent-Type: video/mp4\r\n\r\n").encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    body = head + data + tail
    url = ("https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart"
           "&fields=id,name,size,webViewLink")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": f"multipart/related; boundary={boundary}",
        "Content-Length": str(len(body))})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)


if __name__ == "__main__":
    print(json.dumps(upload(SRC), ensure_ascii=False))
