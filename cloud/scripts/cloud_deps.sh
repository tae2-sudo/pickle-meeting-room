#!/usr/bin/env bash
# 클라우드 러너 의존성 프리빌드/캐시 + apt 타임아웃 100s×3 재시도 (E6/P24, 2026-12-30)
#
#  목표: 벤치 실측 고정비 `apt 13~43초` 제거 → N=10 135초 → ~90초대.
#   · 1회차(cache miss): 핀 버전 ffmpeg 설치(apt, timeout 100s×3 재시도) → 바이너리+공유라이브러리를
#     ~/.cloud_render/ffmpeg-prefix 로 프리빌드, Pillow/numpy 휠을 ~/.cloud_render/wheels 로 다운로드.
#   · 이후(cache hit): apt 호출 0 — 프리빌드 검증만(~1초) 후 PATH/LD_LIBRARY_PATH/PYTHONPATH 노출.
#
# 사용: bash cloud_deps.sh setup   |   bash cloud_deps.sh verify
set -uo pipefail

MODE="${1:-setup}"
PREFIX="${CLOUD_DEPS_PREFIX:-$HOME/.cloud_render}"
FF_PREFIX="$PREFIX/ffmpeg-prefix"
WHEELS="$PREFIX/wheels"
PYLIB="$PREFIX/pylib"
FFMPEG_PIN="${FFMPEG_PIN:-8.0.1-3ubuntu2}"
PILLOW_PIN="${PILLOW_PIN:-13.0.0}"
NUMPY_PIN="${NUMPY_PIN:-2.5.5}"
APT_TIMEOUT="${APT_TIMEOUT:-100}"
APT_RETRIES="${APT_RETRIES:-3}"

log() { echo "[cloud_deps] $*"; }
export_env() { if [ -n "${GITHUB_ENV:-}" ]; then echo "$1" >> "$GITHUB_ENV"; fi; }
export_path() { if [ -n "${GITHUB_PATH:-}" ]; then echo "$1" >> "$GITHUB_PATH"; fi; }

# timeout 100s × 3회 재시도 (실패 시 3초 대기)
retry() {
  local label="$1"; shift
  local i rc
  for i in $(seq 1 "$APT_RETRIES"); do
    log "$label 시도 $i/$APT_RETRIES (timeout ${APT_TIMEOUT}s)"
    if timeout "${APT_TIMEOUT}s" "$@"; then
      return 0
    else
      rc=$?
    fi
    log "$label 실패 rc=$rc — 3초 후 재시도"
    sleep 3
  done
  log "$label 최종 실패"
  return 1
}

ffmpeg_line() { ffmpeg -version 2>/dev/null | head -n1; }

use_ffmpeg_prefix() {
  export PATH="$FF_PREFIX/bin:$PATH"
  export LD_LIBRARY_PATH="$FF_PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  export_path "$FF_PREFIX/bin"
  export_env "CLOUD_FFMPEG_PREFIX=$FF_PREFIX"
  export_env "LD_LIBRARY_PATH=$FF_PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
}

build_ffmpeg_prefix() {
  mkdir -p "$FF_PREFIX/bin" "$FF_PREFIX/lib"
  local b src lib
  for b in ffmpeg ffprobe; do
    src="$(command -v "$b" 2>/dev/null)" || continue
    [ -n "$src" ] || continue
    cp -L "$src" "$FF_PREFIX/bin/$b"
    while read -r lib; do
      [ -n "$lib" ] || continue
      cp -Ln "$lib" "$FF_PREFIX/lib/" 2>/dev/null || true
    done < <(ldd "$src" 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i ~ /^\//) print $i}' | sort -u)
  done
}

ensure_ffmpeg() {
  # 1) 프리빌드 캐시 히트?
  if [ -x "$FF_PREFIX/bin/ffmpeg" ]; then
    export LD_LIBRARY_PATH="$FF_PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    export PATH="$FF_PREFIX/bin:$PATH"
    local line; line="$(ffmpeg_line)"
    if echo "$line" | grep -q "$FFMPEG_PIN"; then
      log "ffmpeg 프리빌드 캐시 히트 — apt 생략: $line"
      use_ffmpeg_prefix
      return 0
    fi
    log "프리빌드 ffmpeg 버전 불일치($line) — 재빌드"
    rm -rf "$FF_PREFIX"
  fi

  # 2) cache miss: 핀 버전이 이미 있으면 그대로 프리빌드, 없으면 apt (timeout 100s×3)
  local line; line="$(ffmpeg_line || true)"
  if ! echo "$line" | grep -q "$FFMPEG_PIN"; then
    retry "apt-get update" sudo apt-get update -qq || return 1
    retry "apt-get install ffmpeg" sudo apt-get install -y -qq ffmpeg || return 1
  fi
  line="$(ffmpeg_line || true)"
  if ! echo "$line" | grep -q "$FFMPEG_PIN"; then
    log "ffmpeg 버전이 핀($FFMPEG_PIN)과 다름: $line"
    return 1
  fi
  build_ffmpeg_prefix
  use_ffmpeg_prefix
  line="$(ffmpeg_line)"
  log "ffmpeg 프리빌드 완료: $line"
}

ensure_python() {
  if PYTHONPATH="$PYLIB" python3 -c "import PIL, numpy; assert PIL.__version__=='$PILLOW_PIN' and numpy.__version__=='$NUMPY_PIN'" >/dev/null 2>&1; then
    export PYTHONPATH="$PYLIB"
    export_env "PYTHONPATH=$PYLIB"
    log "Pillow/numpy 프리빌드 캐시 히트: $(PYTHONPATH="$PYLIB" python3 -c 'import PIL,numpy;print(PIL.__version__, numpy.__version__)')"
    return 0
  fi
  mkdir -p "$WHEELS" "$PYLIB"
  if ! ls "$WHEELS"/pillow-"${PILLOW_PIN}"*.whl >/dev/null 2>&1 || ! ls "$WHEELS"/numpy-"${NUMPY_PIN}"*.whl >/dev/null 2>&1; then
    retry "pip download wheels" python3 -m pip download --only-binary=:all: --dest "$WHEELS" \
      "pillow==$PILLOW_PIN" "numpy==$NUMPY_PIN" || \
      retry "pip download wheels (break-system-packages)" python3 -m pip download --break-system-packages --only-binary=:all: \
        --dest "$WHEELS" "pillow==$PILLOW_PIN" "numpy==$NUMPY_PIN" || return 1
  fi
  python3 -m pip install --quiet --no-index --find-links "$WHEELS" --target "$PYLIB" \
      "pillow==$PILLOW_PIN" "numpy==$NUMPY_PIN" || \
  python3 -m pip install --quiet --break-system-packages --no-index --find-links "$WHEELS" --target "$PYLIB" \
      "pillow==$PILLOW_PIN" "numpy==$NUMPY_PIN" || return 1
  export PYTHONPATH="$PYLIB"
  export_env "PYTHONPATH=$PYLIB"
  PYTHONPATH="$PYLIB" python3 -c "import PIL, numpy; print('[cloud_deps] PIL', PIL.__version__, 'numpy', numpy.__version__)" || return 1
}

verify_all() {
  local line; line="$(ffmpeg_line || true)"
  if ! echo "$line" | grep -q "$FFMPEG_PIN"; then
    log "verify FAIL — ffmpeg: '$line' (want $FFMPEG_PIN)"; return 1
  fi
  if ! PYTHONPATH="$PYLIB" python3 -c "import PIL, numpy; assert PIL.__version__=='$PILLOW_PIN' and numpy.__version__=='$NUMPY_PIN'" >/dev/null 2>&1; then
    log "verify FAIL — Pillow/numpy 핀 불일치"; return 1
  fi
  log "verify OK — ffmpeg: $line / PIL $PILLOW_PIN / numpy $NUMPY_PIN"
}

if [ "${BASH_SOURCE[0]:-$0}" = "$0" ]; then
  case "$MODE" in
    setup)
      ensure_ffmpeg || { log "ffmpeg 준비 실패"; exit 1; }
      ensure_python || { log "python 의존성 준비 실패"; exit 1; }
      verify_all || exit 1
      ;;
    verify)
      verify_all || exit 1
      ;;
    *)
      echo "usage: cloud_deps.sh [setup|verify]" >&2
      exit 2
      ;;
  esac
  exit 0
fi
