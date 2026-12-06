# 유튜브 API 쿼터 풀 (자동 전환) — 배포 상태 v1.2.1

2026-12-04 배포. 대상 함수: `youtube-team-api`(v22), `get-youtube-dashboard`(v29).

## 왜 필요한가

YouTube Data API 일일 쿼터(10,000)는 **OAuth 클라이언트가 속한 Google Cloud 프로젝트**에 부과된다.
주력 클라이언트(`YT_CLIENT_ID`, Default Gemini Project)가 99.9% 소진되면 업로드·조회·댓글이
`quotaExceeded`로 막혔다. 이제 쿼터가 차면 여분 프로젝트의 클라이언트로 **같은 요청을 즉시 다시 보낸다**.

## 순서

`주력 → pool-B → pool-C → pool-D → pool-E`

- `quotaExceeded`(403)를 받은 세트는 그날 리셋(17:00 KST)까지 건너뛴다.
- 세 시크릿(클라이언트 ID·보안 비밀번호·채널 리프레시 토큰)이 모두 있는 풀만 후보가 된다.
- 풀이 하나도 없으면 기존과 동일하게 주력만 쓴다(안전한 기본값).

## 시크릿 이름

새 이름(우선):

```
YT_POOL_<B|C|D|E>_CLIENT_ID
YT_POOL_<B|C|D|E>_CLIENT_SECRET
YT_POOL_<B|C|D|E>_REFRESH_TOKEN_<KR|JP|SHORTKKATTE|RESCENEWS>
```

레거시 이름(폴백, v1.2.1): 2026-12-03에 이미 발급돼 있던 아래 이름을 새 이름이 비었을 때 읽는다.

| 풀 | 클라이언트 | 채널 토큰 |
| --- | --- | --- |
| pool-B | `YT_CLIENT_ID_P2` / `YT_CLIENT_SECRET_P2` | `YT_REFRESH_TOKEN_<KR\|JP\|SHORTKKATTE\|RESCENEWS>_P2` |
| pool-C | `..._P3` | `..._P3` |
| pool-D | `..._P4` | `..._P4` |
| pool-E | `..._P5` | `..._P5` |

Supabase는 저장된 시크릿 값을 digest로만 보여줘 값을 읽어 새 이름으로 옮길 수 없다.
그래서 코드가 두 이름을 모두 읽는다.

## 확인한 사실 (2026-12-04 10:44 UTC)

- P2~P5 4개 클라이언트 모두 실제 OAuth 클라이언트이고, KR·JP·숏까뜨·리센뉴스 토큰이 전부
  refresh 200으로 교환되며 **채널 소유자도 일치**한다(별별해외이슈/엑스의 고백/숏까뜨/리센뉴스).
- GT(방구석테레비, 구 그때시네)는 풀 토큰이 아직 없다. 2026-12-05에 전용 토큰
  `YT_REFRESH_TOKEN_GT`를 발급해 주력(main) 세트만 돌고, 주력 쿼터가 차면 그날 17:00 KST까지
  `YT_REFRESH_TOKEN_KR` 공개 폴백으로 내려간다(공개 통계·영상만). 풀을 붙이려면 P2~P5 각 클라이언트로
  방구석테레비 브랜드 채널을 다시 승인해 `YT_POOL_<B~E>_REFRESH_TOKEN_GT`(또는 옛 이름 `YT_REFRESH_TOKEN_GT_P2~P5`)를 넣는다.

## 확인 방법

```bash
# 1) 풀 인식 상태
curl -s -X POST https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/youtube-team-api \
  -H "Content-Type: application/json" -d '{"action":"diag"}'
# → pools[].client = true, tokens: [KR, JP, SHORTKKATTE, RESCENEWS], source: "YT_*_P2" ...

# 2) 실제 전환 (주력 쿼터가 찬 날)
curl -s https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/get-youtube-dashboard
# → channels[].quotaPool = "pool-B" 등
```

## 남은 일

- 오늘처럼 **모든 풀까지 소진된 날**은 여전히 리셋(17:00 KST)까지 스튜디오 수동 업로드다.
- pool-B(513 남음)는 하루면 닳는다. 실전 여분은 C/D/E 3개다.
