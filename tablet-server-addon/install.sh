#!/usr/bin/env bash
# 태블릿 서버 애드온 설치 — Termux(안드로이드) 기준.
#   TABLET_DL_TOKEN='기존토큰' bash install.sh
#   (토큰을 안 주면 새로 만들어 config.env 에 넣고, GitHub Secret 갱신 명령을 출력합니다)
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="${TABLET_ADDON_DIR:-$HOME/bin/tablet-server-addon}"
CONFIG="$DEST/config.env"

say() { printf '%s\n' "$*"; }

say "📱 태블릿 서버 애드온 설치"
say "   소스: $SRC_DIR"
say "   설치: $DEST"

# 1) Go 확인
if ! command -v go >/dev/null 2>&1; then
  say ""
  say "❌ Go 가 없습니다. 먼저 실행하세요:"
  say "   pkg install -y golang"
  exit 1
fi
say "   Go: $(go version)"

# 2) 빌드
mkdir -p "$DEST"
say "   빌드 중…"
(cd "$SRC_DIR" && CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o "$DEST/tablet-server" .)
say "   ✅ $DEST/tablet-server ($(du -h "$DEST/tablet-server" | cut -f1))"

# 3) 토큰
gen_token() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 24
  else
    od -An -N32 -tx1 /dev/urandom | tr -d ' \n'
  fi
}
TOKEN="${TABLET_DL_TOKEN:-}"
NEW_TOKEN=0
if [ -z "$TOKEN" ] && [ -f "$CONFIG" ]; then
  TOKEN="$(sed -n 's/^TABLET_DL_TOKEN=//p' "$CONFIG" | head -1)"
fi
if [ -z "$TOKEN" ]; then
  TOKEN="$(gen_token)"
  NEW_TOKEN=1
fi

# 4) config.env (있으면 보존)
if [ ! -f "$CONFIG" ]; then
  cat >"$CONFIG" <<EOF
# 태블릿 서버 애드온 설정 — 수정 후 run.sh 재시작
TABLET_DL_TOKEN=$TOKEN
LISTEN=:8081

# /dl 은 애드온이 yt-dlp 로 직접 받습니다(기존 규격 그대로).
DL_ENGINE=builtin

# 기존 서버가 8080 에 있으면: /radar 같은 애드온에 없는 경로를 그대로 넘겨 기존 기능 유지.
# (LEGACY_DL_URL 만 적어도 주소를 자동으로 인식합니다)
# LEGACY_URL=http://127.0.0.1:8080

# 완전 무위험 모드: 기존 서버가 /dl 까지 계속 처리하게 하려면
# LEGACY_URL=http://127.0.0.1:8080
# DL_ENGINE=legacy

# 갤러리 폴더 (콜론 구분)
GALLERY_DIRS=\$HOME/storage/shared/Movies:\$HOME/storage/shared/Download

# 프록시 도메인 제한(선택). 비우면 공개 도메인 전체 허용(사설망은 항상 차단)
# PROXY_ALLOW=coupang.com,youtube.com,googlevideo.com

# 쿠팡 파트너스 Open API (선택 — 있으면 차단 없이 골드박스/검색 사용)
# COUPANG_ACCESS_KEY=
# COUPANG_SECRET_KEY=
# COUPANG_PARTNER_ID=

# 알림(선택)
# ALERT_TELEGRAM_BOT_TOKEN=
# ALERT_TELEGRAM_CHAT_ID=
EOF
  chmod 600 "$CONFIG"
  say "   ✅ 설정 생성: $CONFIG"
else
  chmod 600 "$CONFIG"
  say "   • 기존 설정 유지: $CONFIG"
fi

# 5) 실행 스크립트
for f in run.sh tunnel.sh smoke.sh; do
  if [ -f "$SRC_DIR/$f" ]; then
    cp "$SRC_DIR/$f" "$DEST/$f"
    chmod 700 "$DEST/$f"
  fi
done

say ""
say "다음 단계"
say "   1) 설정 확인:  nano $CONFIG"
say "   2) 실행:       $DEST/run.sh"
say "   3) 터널(별도 터미널):  PORT=8081 $DEST/tunnel.sh"
say ""
if [ "$NEW_TOKEN" = "1" ]; then
  say "⚠️  새 토큰을 만들었습니다. GitHub Actions 와 같은 값이어야 /dl 연동이 됩니다:"
  say "   gh secret set TABLET_DL_TOKEN -R tae2-sudo/pickle-meeting-room --body '$TOKEN'"
  say "   (기존 토큰을 알고 있다면 $CONFIG 의 TABLET_DL_TOKEN 을 그 값으로 바꾸고 다시 실행)"
  say ""
fi
say "   접속: http://127.0.0.1:8081/?token=<토큰>"
say "   절전 방지: termux-wake-lock  (run.sh 가 자동 실행)"
say "   부팅 자동 시작: ~/.termux/boot/tablet-server.sh 에 '$DEST/run.sh' 추가 (Termux:Boot)"
