#!/usr/bin/env bash
# 태블릿 서버 애드온 실행 — config.env 를 읽어 바이너리를 띄운다.
set -euo pipefail

DEST="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG="${TABLET_CONFIG:-$DEST/config.env}"

if [ -f "$CONFIG" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$CONFIG"
  set +a
fi

: "${TABLET_DL_TOKEN:?$CONFIG 의 TABLET_DL_TOKEN 을 채워 주세요}"

if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
fi

cd "$DEST"

# /admin/restart 는 exit code 42 로 끝난다 → 여기서 다시 띄운다.
while true; do
  set +e
  "$DEST/tablet-server"
  code=$?
  set -e
  if [ "$code" -eq 42 ]; then
    echo "🔁 재시작 요청 — 1초 후 다시 시작"
    sleep 1
    continue
  fi
  exit "$code"
done
