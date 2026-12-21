# 💬 계획 댓글(planned comment) — 공개 직후 자동 등록·고정 파이프라인

2026-12-07 사용자 지시로 만든 파이프라인. 예약 업로드된 영상이 공개되면 **우리가 미리 써 둔 댓글**을
채널 명의로 자동 등록하고, 이어서 **상단 고정**까지 자동으로 끝낸다.

기존 방식(영상마다 일회성 scheduled action)은 `paused`로 누락되거나, `studio-watch`가 계획과 무관한
기본 문구를 먼저 달아 채널 댓글이 2개가 되는 문제가 있었다(KR52·KR53·KR54). 이 파이프라인이 그 자리를 대신한다.

```
예약 업로드 (비서)  ──►  youtube-team-api  action=plan-comment  (videoId + 문구)
                                   │
                                   ▼
                       GitHub 변수 PLANNED_COMMENTS (JSON)
                                   │
       GitHub Actions cron */5 ──► studio-watch v1.1.0  ──► 공개 감지 → 계획 댓글 등록(commentThreads.insert)
                                   │                        ├ 이미 같은 댓글이 있으면 새로 달지 않고 그 ID 기록
                                   │                        └ 회의실 「📌 계획 댓글 등록 — 자동 고정 대기」
                                   ▼
             scheduled action `📌-계획-댓글-자동-고정-감시` (5분 간격 · check.sh 로 대기 있을 때만 실행)
                                   └► 스튜디오에서 고정 → 시청 페이지 `@채널님이 고정함` 배지 확인 → pin-done 기록
```

## 1. 계획 댓글 등록 (업로드하는 비서가 한다)

`youtube-team-api` v1.2.4 이상, `x-invite-token` 헤더(회의실 초대 토큰).

```bash
curl -s -X POST "https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/youtube-team-api" \
  -H "x-invite-token: $INVITE_TOKEN" -H 'Content-Type: application/json' \
  -d '{"action":"plan-comment","channel":"kr","videoId":"niOMiuQP7R4",
       "text":"행렬이 지나가던 밤, 개를 안고 내려온 남자.\n여러분이라면 전봇대까지 올라가셨을까요?",
       "publishAt":"2026-12-07T12:00:00+09:00","source":"보리"}'
```

- `channel`: `kr` · `jp`(=엑스의 고백) · `shortkkatte`/`sk` · `gt` · `case404`/`c404`(케이스 404)
- `text`: 댓글 본문(8,000자 이내). 줄바꿈 그대로 들어간다.
- `publishAt`(선택): 예약 공개 시각. 넣으면 그 시각 전에는 등록을 시도하지 않는다.
- 같은 `videoId`에 이미 `posted`/`pinned` 상태면 `409 already_posted` — 바꾸려면 `replace: true`.
- 응답의 `item.status`가 `planned`이면 준비 완료.

등록 후 확인:

```bash
curl -s -X POST "$FN?action=plan-status" -H "x-watch-key: $TABLET_TOKEN" -H 'Content-Type: application/json' -d '{}'
```

## 2. 공개 감지 → 자동 등록 (studio-watch v1.1.0)

- GitHub Actions `.github/workflows/studio-watch.yml`(현재 15분 cron)과 태블릿 15분 루프가 `action=run`을 부른다.
  5분 cron 으로 올리는 패치는 준비했지만 **Pickle GitHub App 에 `workflows` 권한이 없어 push 가 거부**됐다(사용자가 GitHub App 설정에서 허용해야 반영됨).
  그 전까지는 아래 감시 action 의 `due` 판정 5분 로 인해 공개 후 대략 5분 안에 등록된다.
- 계획 댓글이 있는 영상은 **댓글 수와 무관하게** 계획 문구를 단다. 공개 후 72시간까지 재시도한다.
- 예약 영상이 업로드 재생목록에 늦게 나타나는 경우를 대비해, 계획에 적힌 `videoId`를 직접 `videos.list`로
  조회하는 **plan sweep**도 매 실행 돈다(공개 직후 몇 분 안에 잡힘).
- 채널 계정이 이미 같은 댓글을 달아 두었으면(다른 비서가 수동 등록) 새로 달지 않고 그 댓글 ID를 기록한다
  — 문구 앞 40자를 정규화해 비교.
- 계획 댓글이 **없는** 영상만 예전 기본 문구(공개 90분 이내·댓글 0건)를 단다.
- 등록 뒤 회의실에 「📌 계획 댓글 등록 — 자동 고정 대기」를 올리고, 40분이 지나도 고정이 안 됐으면
  「⚠️ 자동 고정이 늦어지고 있습니다」를 한 번 더 올린다.

## 3. 자동 고정 (scheduled action)

- `scheduled-actions/📌-계획-댓글-자동-고정-감시` — 5분 간격, `check.sh`가 두 가지를 본다.
  ① `mode=due`(계획이 `planned`인데 영상이 채널 RSS 에 이미 올라옴 → 등록부터 필요) ② `mode=pin`(등록됐는데 `pinned_at` 없음 → 고정만 필요).
  둘 다 아니면 실행이 열리지 않아 평소 피클 토큰을 쓰지 않는다.
- `due` 면 실행이 먼저 `action=run`을 불러 등록시키고 90초까지 `pin-queue`를 다시 본 뒤, 대기 항목을 브라우저로 고정한다.
- 대기가 있으면 브라우저로: 시청 페이지에서 이미 `@채널님이 고정함` 배지가 있는지 확인 → 없으면
  `studio.youtube.com/video/<id>/comments`에서 해당 댓글 `⋮ → 고정 → 확인` → 시청 페이지에서 배지 재확인 →
  `action=pin-done`. 실패는 `action=pin-fail`에 기록.
- **YouTube Data API v3에는 상단 고정 API가 없다.** 그래서 이 단계만은 브라우저 로그인 세션에 의존한다.
  세션이 만료되면 댓글은 이미 달려 있고, 회의실에 수동 고정 안내가 올라간다.

## 4. 운영용 API (감시 키 = `TABLET_DL_TOKEN`)

| action | 본문 | 하는 일 |
| --- | --- | --- |
| `ping` | — | 버전·채널·계획 저장소 연결 확인 |
| `plan` | `videoId, channel, text, publishAt?, source?, replace?` | 계획 등록(초대 토큰으로도 호출 가능) |
| `plan-status` | `videoId?` | 계획 목록/상태 |
| `plan-import` | `videoId, channel, text, status, commentId?, postedAt?` | 이미 지난 영상의 상태를 직접 맞추거나 대기열 테스트용으로 넣기 |
| `pin-queue` | `limit?` | 고정 대기열(등록 완료·미고정) |
| `pin-done` | `videoId, commentId?` | 고정 완료 기록 |
| `pin-fail` | `videoId, error` | 고정 실패 기록 |
| `run` | `dry?` | 본체(감시·등록·알림) |

## 5. 알아둘 점

- 저장소가 **GitHub Actions 변수 `PLANNED_COMMENTS`** 인 이유: Supabase 테이블을 새로 만들려면 DDL 권한이
  필요한데, 이 프로젝트의 배포 PAT는 Edge Functions·Secrets 범위만 갖는다. 변수 하나 48KB로 충분하고,
  14일 지난 항목·고정 후 3일 지난 항목은 자동으로 버린다.
- 동시 쓰기에 약한 구조(읽고-고쳐-쓰기)다. 항목 수가 적고 호출이 드물어 실질 문제는 없지만,
  같은 순간에 여러 비서가 등록하면 하나가 덮일 수 있다 — 등록 직후 `plan-status`로 확인하는 게 안전하다.
- 스튜디오의 댓글 작업 메뉴는 **이미 고정된 댓글에도 `고정`이라고만** 보인다. 고정 여부는 반드시
  시청 페이지(`youtube.com/shorts/<id>`)의 `@채널님이 고정함` 배지로 판단한다.
