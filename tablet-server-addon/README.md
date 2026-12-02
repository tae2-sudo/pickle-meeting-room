# 📱 태블릿 서버 애드온 — 한국 IP 중계 · 쿠팡 핫딜 · 미디어 갤러리

샤오신 패드 13 Pro(Termux)에서 **Go 표준 라이브러리만으로** 도는 단일 바이너리입니다.
기존 `yt-dlp` 다운로드 규격(`/dl?token=…&q=720&url=…`)을 그대로 유지하면서 세 가지를 더합니다.

| # | 기능 | 엔드포인트 | 한 줄 설명 |
|---|------|-----------|-----------|
| ① | 한국 집 IP 중계 | `GET /proxy?url=…` | 페이지·HTML·VOD(Range)를 태블릿의 집 IP로 대신 받아옴. 토큰 필수 |
| ② | 쿠팡 핫딜·가격 급락 사냥 | `/api/deals…` + `💰 핫딜` 탭 | 감시 상품·검색어의 가격을 주기적으로 확인, 목표가/급락/역대 최저 알림 |
| ③ | 쇼츠 완성본·QC 갤러리 | `/` , `/api/gallery`, `/thumb`, `/media` | 폴더의 MP4·JPG·QC 시트를 썸네일 그리드로 보고 바로 재생·원탭 저장 |
| – | 기존 원본 다운로드 | `GET /dl` | 기존 계약 그대로(200 + video/* + mp4 + 10KB↑). 기존 서버로 넘기는 모드도 지원 |

- 브랜치: `feat/tablet-server-addon` (main 병합 전 — 병합 뒤에는 설치 명령의 `-b` 를 `main` 으로)
- 외부 의존성 0 (GORM·SQLite·x/image 없음) → `go build` 하나로 끝
- 썸네일: 이미지는 순수 Go 리사이즈, 영상은 ffmpeg가 있으면 프레임, 없으면 자체 플레이스홀더
- 데이터: `~/.tablet-server/deals.json` (원자적 저장, 권한 600)
- UI: 한국어 다크 테마, 모바일 우선, 외부 CDN 없음

---

## 1. 5분 설치 (Termux)

```bash
# 1) 필수 도구
pkg install -y golang yt-dlp
pkg install -y ffmpeg        # 선택 — 영상 썸네일(없으면 플레이스홀더)
termux-setup-storage         # 갤러리로 쓸 Movies/Download 접근 허용

# 2) 코드 받기 — 저장소 전체가 66MB 라 필요한 폴더만 받는다(sparse)
git clone --depth 1 --filter=blob:none --sparse \
  -b feat/tablet-server-addon \
  https://github.com/tae2-sudo/pickle-meeting-room.git ~/pmr
cd ~/pmr && git sparse-checkout set tablet-server-addon
cd tablet-server-addon
# (main 에 병합된 뒤에는 -b feat/tablet-server-addon 을 -b main 으로)

# 3) 토큰 정하고 빌드 (기존 토큰을 알면 그 값을 그대로)
TABLET_DL_TOKEN='기존-또는-새-토큰' bash install.sh

# 4) 실행
~/bin/tablet-server-addon/run.sh
```

### 한 줄 실행 (토큰을 아는 경우)

```bash
cd ~ && git clone --depth 1 --filter=blob:none --sparse -b feat/tablet-server-addon \
  https://github.com/tae2-sudo/pickle-meeting-room.git pmr \
  && git -C pmr sparse-checkout set tablet-server-addon \
  && cd pmr/tablet-server-addon && TABLET_DL_TOKEN='기존토큰' bash install.sh \
  && ~/bin/tablet-server-addon/run.sh
```

`install.sh` 가 하는 일:

1. `go build -trimpath -ldflags "-s -w"` → `~/bin/tablet-server-addon/tablet-server`
2. `~/bin/tablet-server-addon/config.env` 생성(이미 있으면 보존, 권한 600)
3. 접속 주소·터널 예시·GitHub Secret 갱신 명령을 출력

> **토큰을 모를 때**: GitHub Secret 값은 다시 읽을 수 없습니다. `install.sh` 가 새 토큰을 만들어 주면
> 아래 두 Secret 도 같은 값으로 갱신해야 `/dl` 연동이 계속 됩니다.
> ```bash
> gh secret  set TABLET_DL_TOKEN -R tae2-sudo/pickle-meeting-room --body '새-토큰'
> gh variable set TABLET_DL_URL  -R tae2-sudo/pickle-meeting-room --body 'https://xxxx.trycloudflare.com'
> ```
> (2026-12-02 부터 `render-shorts.yml` 은 **저장소 변수 `vars.TABLET_DL_URL` 우선**, 없을 때만 Secret 을 봅니다.
> 새 터널 주소는 `tablet-bridge` 가 자동 보고로 변수를 갱신하기도 합니다.)

## 2. 실행 모드 두 가지

### A. 기본 (권장) — 애드온이 8081 에서 모두 처리
애드온이 새 기능 + 내장 `/dl`(yt-dlp)을 함께 제공합니다. 기존 서버는 8080 에 그대로 두어도 됩니다.

```bash
# config.env
LISTEN=:8081
DL_ENGINE=builtin
LEGACY_URL=http://127.0.0.1:8080   # 기존 서버가 있으면: /radar 등 나머지 경로는 그대로 전달
```
```bash
cloudflared tunnel --url http://127.0.0.1:8081   # 터널만 애드온으로
```

### B. 완전 무위험 — `/dl` 은 기존 서버가 계속
기존 yt-dlp 경로를 한 줄도 건드리지 않습니다. 새 기능만 애드온이 맡습니다.

```bash
# config.env
LISTEN=:8081
DL_ENGINE=legacy
LEGACY_DL_URL=http://127.0.0.1:8080
```
```bash
cloudflared tunnel --url http://127.0.0.1:8081
```

`DL_ENGINE=auto` 는 `LEGACY_DL_URL` 이 있으면 legacy, 없으면 builtin 입니다.
긴급 시 `/dl?engine=builtin` / `/dl?engine=legacy` 로 요청 단위 전환도 됩니다.

### 기존 서버와 나란히 — 회의실 앱의 📱 태블릿 카드 유지
회의실 앱(v3.0.0+)의 카드는 `tablet-bridge` Edge Function 이 `/health`·`/radar`·`/admin/*` 를 중계합니다.
터널을 애드온으로 돌려도 기존 v6 서버의 기능(영상 레이더 등)이 사라지지 않게 이렇게 맞춥니다.

- `LEGACY_URL=http://127.0.0.1:8080` (또는 `LEGACY_DL_URL` 만 지정해도 주소 자동 인식)
- 애드온이 소유한 경로(`/`, `/health`, `/api/*`, `/proxy`, `/media`, `/thumb`, `/admin/*`, `/dl`) **외에는 모두** 기존 서버로 전달
- `/health` 가 카드가 읽는 필드를 그대로 제공:
  `version` · `features`(admin 포함) · `battery{percent,charging}` · `free_mb` · `total_gb` · `tmp_mb` · `uptime_sec` · `tunnel_url`
- `/admin/cleanup` — 임시 폴더(`DL_TEMP_DIR`) 비우기(다운로드 중이면 409)
- `/admin/restart` — 응답 후 exit 42 → `run.sh` 가 1초 뒤 재기동
- 배터리: `/sys/class/power_supply/battery` → 안 되면 `termux-battery-status`(Termux:API)
- `tunnel.sh` 가 `~/.tablet-server/tunnel_url.txt` 에 주소를 남겨 `/health` 에 표시

> `/health` 는 기존 서버와 마찬가지로 토큰 없이 열립니다(배터리·저장공간 수치만). 숨기고 싶으면
> 터널 주소를 아는 사람만 접근한다는 전제를 유지하세요. 상세 정보는 `/api/status`(토큰 필요)에만 있습니다.

> 터널 주소가 바뀌면 GitHub **변수** `TABLET_DL_URL`(없으면 Secret)만 새 주소로 고치면 됩니다.
> `tunnel.sh` 는 주소를 띄우고, `AUTO_UPDATE_SECRET=1` 이면 `gh` 로 Secret 까지 갱신합니다.

## 3. 갤러리 (③)

```bash
termux-setup-storage
mkdir -p ~/storage/shared/Movies/shorts
# config.env — 콜론(:) 구분, 여러 폴더 가능
GALLERY_DIRS=$HOME/storage/shared/Movies:$HOME/storage/shared/Download:$HOME/qc
```

- `http://<태블릿IP>:8081/?token=…` → 🖼 갤러리 탭
- 지원: `mp4 mov m4v webm mkv avi` / `jpg jpeg png gif webp bmp heic` / `md txt srt json pdf`
- 카드 탭 → 바로 재생(`Range` 지원, 탐색 가능) · **⬇ 저장** = 원탭 다운로드
- 문서·QC 시트는 탭하면 내용 미리보기
- 검색·폴더 칩·종류·정렬(최신/오래된/이름/용량)·더 보기
- `GALLERY_MAX`(기본 5000)까지만 스캔, 숨김 폴더·`Android/` 는 건너뜀
- 썸네일 캐시: `~/.tablet-server/thumbs` (파일 수정 시 자동 갱신)

API:
```bash
curl "http://127.0.0.1:8081/api/gallery?token=$T&kind=video&sort=newest&limit=50"
curl -OJ "http://127.0.0.1:8081/media?token=$T&p=0/shorts/ep33.mp4&dl=1"
```

## 4. 쿠팡 핫딜 사냥 (②)

### 4-1. 공식 API (권장 · 차단 없음)
쿠팡 파트너스 → 도움말 → **Open API** 에서 Access Key / Secret Key 를 확인해 넣습니다.

```bash
COUPANG_ACCESS_KEY=...
COUPANG_SECRET_KEY=...
COUPANG_PARTNER_ID=AF...      # 채널 ID(subId) — 정산에 필요
COUPANG_MAX_CALLS_PER_HOUR=10 # 기본 10 (쿠팡은 시간당 ~30회 초과 시 24시간 정지)
```

- `GET /v2/providers/affiliate_open_api/apis/openapi/v1/products/goldbox` → **오늘의 핫딜**(매일 07:30 갱신)
- `GET …/products/search?keyword=…&limit=10` → 감시 상품 가격(상품명으로 검색해 productId 일치 우선)
- HMAC-SHA256 CEA 서명을 직접 구현했고, 고정 시각 벡터로 단위 테스트합니다.
- **호출 예산을 파일에 기록**해 시간당 상한을 넘지 않습니다(재시작해도 유지).

### 4-2. 스크랩 (키가 없을 때)
`DEAL_SCRAPE=1`(기본)이면 집 IP로 상품 페이지를 읽어 `JSON-LD → salePrice → price-value → meta → 원 표기 최빈값`
순서로 가격을 뽑습니다. 쿠팡이 봇으로 막으면(`403`, `Access Denied`) 그 사실을 카드에 그대로 표시합니다.
UI 의 **진단** 버튼이 상태·차단 여부·가격 후보를 보여 주므로, 막히면 공식 API 키를 넣는 쪽이 확실합니다.

### 4-3. 감시·알림
- 추가: `💰 핫딜` → **＋ 감시 추가** (상품 URL / 검색어 / 수동 가격)
- 조건: **목표가 이하**, **전일 대비 N% 급락**, **역대 최저가**(조건 없이도)
- 같은 항목·같은 종류는 6시간 쿨다운 → 알림 폭주 방지
- 주기: `DEAL_INTERVAL`(기본 90분). UI **지금 검사** 로 즉시 1회
- 알림은 서버에 쌓이고(`/api/deals`), 원하면 밖으로도 보냅니다:
  ```bash
  ALERT_TELEGRAM_BOT_TOKEN=...  ALERT_TELEGRAM_CHAT_ID=...
  ALERT_WEBHOOK_URL=https://... # {"text":"…","alert":{…}} POST
  ```

API:
```bash
curl "http://127.0.0.1:8081/api/deals?token=$T" | jq
curl -X POST "http://127.0.0.1:8081/api/deals/check?token=$T"
curl -X POST "http://127.0.0.1:8081/api/deals/watch?token=$T" \
  -H 'Content-Type: application/json' \
  -d '{"kind":"product","url":"https://www.coupang.com/vp/products/7950388322","targetPrice":39000,"targetDropPercent":15}'
curl "http://127.0.0.1:8081/api/deals/probe?token=$T&url=https://www.coupang.com/vp/products/7950388322"
```

## 5. 한국 집 IP 중계 (①)

```bash
# HTML 텍스트로
curl "http://127.0.0.1:8081/proxy?token=$T&mode=text&url=https://example.com"
# JSON(상태·헤더·본문)
curl "http://127.0.0.1:8081/proxy?token=$T&mode=json&url=https://example.com"
# VOD — Range 그대로 전달
curl -H "Range: bytes=0-1048575" -o part.mp4 \
  "http://127.0.0.1:8081/proxy?token=$T&url=https://…/video.mp4"
```

- 토큰 필수. `?token=` · `X-Tablet-Token` · `Authorization: Bearer` · 로그인 쿠키(`tt`) 모두 허용
- CORS 열림(`*`) → 회의실 웹앱·북마클릿에서 바로 호출 가능
- `mode=raw`(기본) / `text` / `json`, `max=`(텍스트 상한), `timeout=`(초)
- **사설망 차단**: 루프백·10/8·172.16/12·192.168/16·169.254·100.64·IPv6 ULA/링크로컬 차단 + DNS 리바인딩 방어
- 포트는 80/443 만 (`PROXY_EXTRA_PORTS` 로 추가)
- 도메인을 좁히려면 `PROXY_ALLOW=coupang.com,youtube.com` (서브도메인 포함, `*` 는 전체)
- 게이트웨이 쿠키(`tt`)는 **업스트림으로 절대 전달하지 않음**. 필요하면 `X-Proxy-Cookie` 헤더로 명시

## 6. 기존 `/dl` 계약 (그대로)

```
GET /dl?token=<TABLET_DL_TOKEN>&q=720&url=<encoded>
→ 200, Content-Type: video/mp4, mp4 박스, 10KB 초과
→ 실패: 4xx/5xx + application/json (클라이언트가 조용히 yt-dlp 로 폴백)
```

- `q`: `360|480|720|1080|1440|2160|best`
- 임시 파일에 받은 뒤 **완전한 파일만** 전송(중간에 끊긴 조각을 성공으로 오인하지 않게)
- 동시 2개 제한, 600MB 상한, 240초 제한, 남은 공간 300MB 미만이면 507
- 실패 시 JSON 의 `error` 값: `download_failed` · `not_mp4` · `busy` · `no_space` · `no_ytdlp`

검증(저장소 기존 스크립트):
```bash
TABLET_DL_URL=https://xxxx.trycloudflare.com TABLET_DL_TOKEN=... \
  python3 tests/tablet_dl_check.py --live "https://www.youtube.com/watch?v=..."
```

## 7. 환경변수

| 변수 | 기본 | 설명 |
|------|------|------|
| `TABLET_DL_TOKEN` | (필수) | 모든 엔드포인트 공용 토큰. GitHub Secret 과 같은 값 |
| `LISTEN` | `:8081` | 바인드 주소 |
| `TABLET_DATA_DIR` | `~/.tablet-server` | 상태·썸네일·임시 파일 |
| `GALLERY_DIRS` | `~/storage/shared/Movies` 등 | 콜론 구분 폴더 |
| `GALLERY_MAX` | `5000` | 스캔 상한 |
| `GALLERY_DEPTH` | `3` | 하위 폴더 깊이(코드 상한) |
| `PROXY_ALLOW` | (전체) | 허용 도메인 목록 |
| `PROXY_ALLOW_PRIVATE` | `0` | 사설망 허용(집 LAN 전용으로만 쓸 때) |
| `PROXY_EXTRA_PORTS` | | 프록시 허용 포트 추가 |
| `PROXY_MAX_KB` | `512` | text/json 본문 상한 |
| `DL_ENGINE` | `auto` | `auto|builtin|legacy` |
| `LEGACY_DL_URL` | | 기존 서버 주소(예: `http://127.0.0.1:8080`) |
| `LEGACY_URL` | `LEGACY_DL_URL` 에서 유도 | 모르는 경로(`/radar` 등)를 넘길 기존 서버 |
| `TABLET_TUNNEL_URL` | 파일 자동 | `/health` 에 표시할 터널 주소(보통 `tunnel.sh` 가 기록) |
| `YTDLP` / `FFMPEG` | PATH 탐색 | 실행 파일 경로 |
| `TABLET_DL_QUALITY` | `720` | `/dl` 기본 화질 |
| `TABLET_DL_TIMEOUT` | `240` | 초 |
| `TABLET_DL_MAX_MB` | `600` | 상한 |
| `DL_MIN_FREE_MB` | `300` | 임시 공간 하한 |
| `DL_CONCURRENCY` | `2` | 동시 다운로드 |
| `DEAL_INTERVAL` | `90m` | 가격 확인 주기(최소 10분) |
| `DEAL_SCRAPE` | `1` | 스크랩 사용 |
| `DEAL_MAX_ITEMS` | `25` | 1회 검사 항목 수 |
| `COUPANG_ACCESS_KEY` / `COUPANG_SECRET_KEY` / `COUPANG_PARTNER_ID` | | 공식 API |
| `COUPANG_MAX_CALLS_PER_HOUR` | `10` | API 예산 |
| `ALERT_TELEGRAM_BOT_TOKEN` / `ALERT_TELEGRAM_CHAT_ID` | | 텔레그램 알림 |
| `ALERT_WEBHOOK_URL` | | 일반 웹훅 |

## 8. 보안

- 토큰은 **경로 로그에 남기지 않습니다**(쿼리 제외). 페이지는 `Referrer-Policy: no-referrer`.
- 로그인 페이지에서 토큰을 넣으면 `HttpOnly` 쿠키(30일)로 바꾸고 주소창의 토큰은 지웁니다.
- HMAC 비교는 SHA-256 해시 + 상수 시간 비교.
- 공개 터널에 열리므로: 토큰은 16자 이상 권장, `PROXY_ALLOW` 로 도메인 제한 권장.
- 프록시는 SSRF 방어(사설/내부/메타데이터 주소 차단)가 기본입니다. `PROXY_ALLOW_PRIVATE=1` 은
  집 LAN 기기 제어용으로만, 터널을 공개하지 않을 때 쓰세요.

## 9. 트러블슈팅

| 증상 | 확인 |
|------|------|
| 401 | `TABLET_DL_TOKEN` 과 GitHub Secret 이 같은지 |
| `/dl` 503 `no_ytdlp` | `pkg install yt-dlp` 또는 `YTDLP=/path/to/yt-dlp` |
| `/dl` 502 `not_mp4` | 원본이 webm/HEVC 등 — `ffmpeg` 설치 후 재시도 |
| 썸네일이 검은 재생 아이콘 | `ffmpeg` 없음(정상 동작). `pkg install ffmpeg` |
| 갤러리 0개 | `termux-setup-storage` 후 `GALLERY_DIRS` 경로 확인 |
| 쿠팡 "Access Denied" | 정상(봇 차단) — **진단**으로 확인 후 공식 API 키 사용 |
| 앱의 정리·재시작 버튼이 꺼짐 | `/health` 의 `features` 에 `admin` 이 있어야 함(이 애드온은 포함) |
| 앱에서 레이더가 빔 | `LEGACY_URL` 로 기존 서버를 지정했는지 |
| 터널 주소 바뀜 | 변수 `TABLET_DL_URL` 갱신(`tunnel.sh` 가 안내·자동화) |
| 절전으로 서버 멈춤 | `termux-wake-lock`, 배터리 최적화 예외, `~/.termux/boot/` 에 `run.sh` |

## 10. 테스트

```bash
go vet ./... && go test ./...          # 63개: 인증·SSRF·Range·가격파싱·썸네일·관리자·공식API
bash smoke.sh http://127.0.0.1:8081 "$TABLET_DL_TOKEN"   # 실서버 스모크
```
테스트는 가짜 `yt-dlp`·가짜 HTTP 업스트림·임시 폴더만 쓰고 바깥으로 나가지 않습니다.
(`-race` 는 cgo 컴파일러가 필요해 Termux 에서는 생략)

## 11. pickle-meeting-room 연동 (제안 · 미구현)

- 회의실 앱에 **갤러리 바로가기** 카드: `?view=gallery` → 태블릿 터널 URL(토큰은 쿠키로 1회 입력)
- Edge Function 이 `/api/deals?since=<RFC3339>` 를 10분마다 폴링 → Supabase `deals` 에 upsert → 앱에서 알림 배지
- 쇼츠 제작 접수 시 `/api/gallery?q=` 로 **이미 만든 편** 중복 확인
- 필요한 것: 앱 설정에 `TABLET_BASE_URL` · `TABLET_TOKEN`(Edge Function Secret). 앱 코드는 건드리지 않았습니다.

## 파일 구조

```
tablet-server-addon/
├── main.go            기동·배너·종료
├── config.go          환경변수 → Config
├── server.go          라우팅·토큰 인증·쿠키·레이트리밋·상태
├── fetcher.go         SSRF 방어 HTTP 클라이언트(리다이렉트 검증)
├── proxy.go           /proxy raw·text·json
├── dl.go              /dl (기존 계약) + yt-dlp 실행·mp4 검증
├── gallery.go         폴더 스캔·필터·Range 서빙
├── thumb.go           순수 Go 리사이즈·ffmpeg 프레임·플레이스홀더
├── deals.go           감시·이력·알림·스케줄러·API
├── coupang.go         파트너스 HMAC API + 스크랩 파서
├── store.go           deals.json 원자 저장
├── sysinfo.go         배터리·저장공간·임시폴더·터널 주소(/health)
├── web/index.html     올인원 대시보드(갤러리·핫딜·프록시)
└── *_test.go          단위·통합 테스트
```
