#!/usr/bin/env bash
# 실서버 스모크 — 배포 후 한 번 돌려 세 기능이 살아 있는지 확인.
#   ./smoke.sh http://127.0.0.1:8081 "$TABLET_DL_TOKEN"
set -uo pipefail

BASE="${1:-http://127.0.0.1:8081}"
TOKEN="${2:-${TABLET_DL_TOKEN:-}}"
[ -n "$TOKEN" ] || { echo "사용법: $0 <base-url> <token>"; exit 2; }
BASE="${BASE%/}"

ok=0
bad=0
body="$(mktemp)"
trap 'rm -f "$body"' EXIT

# expect "$name" "$codes" curl...
expect() {
  local name="$1" codes="$2"
  shift 2
  local code
  code="$(curl -s -m 40 -o "$body" -w '%{http_code}' "$@" || echo 000)"
  if [[ " $codes " == *" $code "* ]]; then
    printf '✅ %-30s %s\n' "$name" "$code"
    ok=$((ok + 1))
  else
    printf '❌ %-30s %s — %s\n' "$name" "$code" "$(head -c 200 "$body" | tr '\n' ' ')"
    bad=$((bad + 1))
  fi
}

expect "health"            "200" "$BASE/health"
expect "status"            "200" "$BASE/api/status?token=$TOKEN"
expect "gallery"           "200" "$BASE/api/gallery?token=$TOKEN&limit=3"
expect "deals"             "200" "$BASE/api/deals?token=$TOKEN"
expect "proxy(text)"       "200" "$BASE/proxy?token=$TOKEN&mode=text&max=200&url=https://example.com"
expect "proxy(json)"       "200" "$BASE/proxy?token=$TOKEN&mode=json&max=200&url=https://example.com"
expect "dashboard"         "200" "$BASE/?token=$TOKEN"
expect "토큰 없음(401)"     "401" "$BASE/api/status"
expect "사설망 차단(400)"   "400" "$BASE/proxy?token=$TOKEN&url=http://127.0.0.1:1/x"
expect "/dl 잘못된 q(400)"  "400" "$BASE/dl?engine=builtin&token=$TOKEN&q=abc&url=https%3A%2F%2Fexample.com%2Fv"

echo ""
echo "통과 $ok · 실패 $bad"
[ "$bad" -eq 0 ]
