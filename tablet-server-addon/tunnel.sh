#!/usr/bin/env bash
# Cloudflare 빠른 터널을 애드온 포트로 열고, 주소가 나오면 알려 준다.
#   PORT=8081 ./tunnel.sh
#   AUTO_UPDATE_SECRET=1 PORT=8081 ./tunnel.sh   # gh 로 GitHub Secret 까지 갱신
set -euo pipefail

PORT="${PORT:-8081}"
DATA="${TABLET_DATA_DIR:-$HOME/.tablet-server}"
LOG="$DATA/tunnel.log"
REPO="${TABLET_REPO:-tae2-sudo/pickle-meeting-room}"

command -v cloudflared >/dev/null 2>&1 || {
  echo "❌ cloudflared 가 없습니다. Termux: pkg install cloudflared (또는 기존에 쓰던 설치 경로)"
  exit 1
}
mkdir -p "$DATA"
: >"$LOG"

echo "🌐 터널 시작: http://127.0.0.1:$PORT"
# shellcheck disable=SC2086
cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:$PORT" >"$LOG" 2>&1 &
PID=$!
echo "$PID" >"$DATA/tunnel.pid"

URL=""
for _ in $(seq 1 45); do
  URL="$(grep -Eo 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOG" | head -1 || true)"
  [ -n "$URL" ] && break
  sleep 1
done

if [ -z "$URL" ]; then
  echo "❌ 주소를 못 얻었습니다. 로그: $LOG"
  tail -20 "$LOG"
  exit 1
fi

printf '%s\n' "$URL" >"$DATA/tunnel_url.txt"

echo ""
echo "✅ 공개 주소: $URL"
echo "   (/health 의 tunnel_url 필드와 회의실 카드에 이 주소가 보입니다)"
echo "   테스트: curl \"$URL/health\""
echo ""

if [ "${AUTO_UPDATE_SECRET:-0}" = "1" ]; then
  if command -v gh >/dev/null 2>&1; then
    echo "🔐 GitHub Secret 갱신 중… ($REPO)"
    # 2026-12-02 부터 워크플로가 저장소 변수(vars)를 먼저 본다 — 변수 실패 시 Secret 으로 폴백
    gh variable set TABLET_DL_URL -R "$REPO" --body "$URL" \
      || gh secret set TABLET_DL_URL -R "$REPO" --body "$URL"
    if [ -n "${TABLET_DL_TOKEN:-}" ]; then
      gh secret set TABLET_DL_TOKEN -R "$REPO" --body "$TABLET_DL_TOKEN"
    fi
    echo "   ✅ 완료 — 다음 렌더부터 새 주소를 씁니다."
  else
    echo "⚠️  gh 가 없어 Secret 을 자동 갱신하지 못했습니다. 직접 실행하세요:"
    echo "   gh variable set TABLET_DL_URL -R $REPO --body '$URL'"
  fi
else
  echo "GitHub Actions 에 반영하려면:"
  echo "   gh variable set TABLET_DL_URL -R $REPO --body '$URL'"
  echo "   (또는 AUTO_UPDATE_SECRET=1 로 다시 실행)"
fi

echo ""
trap 'rm -f "$DATA/tunnel_url.txt"' EXIT INT TERM
echo "종료: kill \$(cat \"$DATA/tunnel.pid\")"
wait "$PID"
