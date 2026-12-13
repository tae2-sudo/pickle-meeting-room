# 유튜브 API 쿼터 풀 (자동 전환) — 배포 상태 v2 (2026-12-06)

## 왜 필요한가

YouTube Data API·Analytics API 일일 쿼터(프로젝트당 10,000)는 **OAuth 클라이언트가 속한 Google Cloud 프로젝트**에 부과된다.
주력 클라이언트(`YT_CLIENT_ID`, Default Gemini Project)가 소진되면 조회·업로드·댓글이 `quotaExceeded`(403)로 막힌다.
이제 쿼터가 차면 여분 프로젝트의 클라이언트로 **같은 요청을 즉시 다시 보낸다**.

## 한 곳에서 정한다 — `supabase/functions/_shared/yt-pool.ts`

v2부터 **모든 Edge Function 이 이 파일 하나를 import** 한다(함수마다 복사본을 두지 않는다).

| 함수 | 쓰는 곳 |
| --- | --- |
| `youtube-team-api` | 채널 정보·영상 상태·업로드 세션·자막·지역화·재생목록·댓글·삭제 (`ytPool`/`fetchPoolJson` 위임) |
| `get-youtube-dashboard` | 채널·영상·댓글·Analytics 7일, 답글 등록 |
| `get-studio-formula` | 대박 공식 — Data API + Analytics API (채널별 세트 루프) |
| `get-upload-calendar` | 예약→공개 상태 동기화(`videos.list part=status`) |
| `studio-watch` | 5채널 감시 조회·댓글 등록 |
| `run-ai-meeting` | 쇼츠 제작실 클립 검색(`search.list`)·`videos.list` |

## 순서

`main → pool-B → pool-C → pool-D → pool-E`

### 2026-12-13 — 공용 `main` 은 방구석테레비(gt) 전용 (P1)

`main`(공용 `YT_CLIENT_ID` 프로젝트)의 10,000유닛을 **gt 혼자** 쓰고, 나머지 4채널은 `pool-B~E`만 돈다.

- 시크릿 `YT_MAIN_RESERVED_FOR` (선택, 기본 `"gt"`, 쉼표로 여러 채널, `""`면 예약 없음)
- 채널 전용 클라이언트(숏까뜨 `YT_CLIENT_ID_SK`)의 `main` 은 공용 프로젝트가 아니므로 예약과 무관하게 그대로 쓴다
  — 대시보드의 `mine=true`·Analytics 가 그 클라이언트에 묶여 있다.
- 예약 때문에 어떤 채널의 세트가 0개가 되면(시크릿 누락) 그 채널은 `main` 을 그대로 유지한다(안전장치).
- 왜: 5채널이 모두 `main` 을 첫 순서로 쳐서 main 이 오전~정오에 말라붙었고, `main` 하나뿐이던 gt 가
  그때부터 17:00 KST 리셋까지 조회·댓글 전부 403 이 됐다(2026-12-12 07:38·12:06 gt 계획 댓글 실패).

- `403 quotaExceeded`/`dailyLimitExceeded` 를 받은 세트는 그날 리셋(17:00 KST = 08:00 UTC)까지 건너뛴다.
- 429·`rateLimitExceeded` 는 5분, 토큰 교환 실패(`invalid_grant` 등)는 30분 건너뛴다.
- 세 시크릿(클라이언트 ID·보안 비밀번호·채널 리프레시 토큰)이 모두 있는 세트만 후보가 된다.
- 그 요청에서 성공한 세트를 기억해 다음 호출에서 먼저 쓴다(마지막 성공 우선).
- 소진 기억은 **함수 인스턴스 메모리**에만 있다(다른 함수·다른 인스턴스는 각자 1회씩 확인 — 403 은 쿼터를 쓰지 않는다).

## 시크릿 이름

새 이름(우선):

```
YT_POOL_<B|C|D|E>_CLIENT_ID
YT_POOL_<B|C|D|E>_CLIENT_SECRET
YT_POOL_<B|C|D|E>_REFRESH_TOKEN_<KR|JP|SHORTKKATTE|RESCENEWS|GT>
```

레거시 이름(폴백): 2026-12-03에 이미 발급돼 있던 아래 이름을 새 이름이 비었을 때 읽는다.

| 풀 | 클라이언트 | 채널 토큰 |
| --- | --- | --- |
| pool-B | `YT_CLIENT_ID_P2` / `YT_CLIENT_SECRET_P2` | `YT_REFRESH_TOKEN_<KR\|JP\|SHORTKKATTE\|RESCENEWS\|GT>_P2` |
| pool-C | `..._P3` | `..._P3` |
| pool-D | `..._P4` | `..._P4` |
| pool-E | `..._P5` | `..._P5` |

Supabase는 저장된 시크릿 값을 digest로만 보여줘 값을 읽어 새 이름으로 옮길 수 없다. 그래서 코드가 두 이름을 모두 읽는다.

## 확인 방법

```bash
# 1) 풀 인식 상태 — 채널별로 몇 세트까지 도는지
curl -s -X POST https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/youtube-team-api \
  -H "Content-Type: application/json" -H "x-invite-token: <회의실 초대 토큰>" \
  -d '{"action":"diag"}'
# → diag.pools[] (풀별 클라이언트·토큰 이름) · diag.mainReservedFor[] (공용 main 전용 채널, 기본 gt)
#    · diag.channelSets[] (kr: pool-B~E / gt: main — 숏까뜨는 전용 클라이언트 main 유지)

# 2) 실제 전환 — 응답 채널의 quotaPool 이 어느 세트로 읽었는지
curl -s "https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/get-youtube-dashboard?refresh=1"
# → channels[].quotaPool = "pool-B" 등
```

단위 테스트(실제 시크릿·네트워크 없이 403→다음 세트·소진 기억·Analytics·multipart·빌려 읽기):

```bash
deno test --allow-env supabase/functions/_shared/yt-pool_test.ts
```

## 2026-12-06 확인한 사실

- 배포: youtube-team-api v30 · get-youtube-dashboard v45 · get-studio-formula v15 · get-upload-calendar v36 · studio-watch v13 · run-ai-meeting v75
- 주력 쿼터가 소진된 상태에서 **별별해외이슈·엑스의 고백·숏까뜨·리센뉴스가 pool-B 로 자동 전환**되어
  대시보드·대박 공식·캘린더 상태 동기화·스튜디오 워치가 모두 정상(카드 20/20/16편, 대박 공식 Top3 채워짐).
- **방구석테레비(gt)는 풀 토큰이 없어 주력만 쓴다.** 주력이 차면 대시보드만 **다른 채널의 풀 토큰으로 공개 데이터**를 읽어
  카드를 채운다(`quotaPool: "public-only"`, 분석 지표는 "주력·풀 쿼터가 모두 소진되어 공개 통제만 표시합니다.").
  붙이려면 P2~P5 각 클라이언트로 방구석테레비 브랜드 채널을 다시 승인해
  `YT_POOL_<B~E>_REFRESH_TOKEN_GT`(또는 옛 이름 `YT_REFRESH_TOKEN_GT_P2~P5`)를 넣는다.
  그 전까지 studio-watch·캘린더 상태 동기화는 gt 를 건너뛰고 오류로 표시한다(공개 폴백 없음).
- Analytics API 도 같은 풀을 탄다(쿼터는 프로젝트별로 따로 잡히지만 자격증명은 공유).
  세트 토큰에 Analytics 범위가 없으면 그 세트만 실패하고 다음 세트로 넘어간다.
- 남은 제약: 5개 세트가 **모두** 소진된 날은 여전히 리셋(17:00 KST)까지 기다려야 한다.

## 2026-12-13 확인한 사실 (P1 배포 후)

- 배포: youtube-team-api **v35** · studio-watch **v18** · get-youtube-dashboard **v46** · get-upload-calendar **v37** · get-studio-formula **v16** · run-ai-meeting **v77** (커밋 `eb63eb0`·`74127ef`)
- `action=diag` → `mainReservedFor: ["gt"]`, `channelSets`: kr·jp·resc = `pool-B~E`, **shortkkatte = main + pool-B~E**(전용 클라이언트), **gt = main**
- `get-youtube-dashboard?refresh=1` → `quotaPool`: kr·jp·rs = `pool-B`, sk·gt = `main`. 5채널 모두 카드·분석 정상
- `get-studio-formula` → 4채널 `pool-B`, sk·gt `main`, Top3 채움 · `get-upload-calendar` 203행 · `run-ai-meeting` GET 정상
- studio-watch 회당 비용: 25~35유닛 → **10~12유닛**(업로드 재생목록 24h 캐시 · 댓글 수 동일 시 commentThreads 생략 — 실측 `comments_skipped: 11`)
- `state_saved create_422` 원인 확정: GitHub 변수 **48KB 한도**("Value is too large", 42,125자). state 슬림화 후 16,776자로 저장 정상
- GitHub Actions cron 은 함수 쪽 `skipIfRecent` 기본값(curl 호출 = 20분)으로 중복 실행을 건너뛴다
  — 워크플로 파일은 GitHub 연결에 workflow 권한이 없어 직접 고치지 못했다.

## 남은 선택

- 지금은 4채널이 모두 `pool-B` 부터 시도한다. 채널별 시작 풀을 나누면(kr→B, jp→C, sk→D, rs→E) 403 왕복을 더 줄일 수 있다 — 아직 적용하지 않았다.
- `gt` 에 P2~P5 클라이언트로 다시 승인받아 `YT_POOL_*_REFRESH_TOKEN_GT` 4개를 넣으면 gt 도 5프로젝트를 쓴다(사람 손 필요).
- 숏까뜨 `YT_REFRESH_TOKEN_SK` 에 `youtube.force-ssl` 이 없어 댓글 403(`insufficientPermissions`) — 재승인 필요(별건).
