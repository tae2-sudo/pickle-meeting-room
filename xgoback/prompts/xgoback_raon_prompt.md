# 「엑스의 고백」 고정 프롬프트 세트 (무료 AI 팀장용)

버전 1.0.0 · 2026-12-11 · 채널 `@xgoback` · 롱폼 720p
대상: `라온-1-mini`(한국어 대본 1순위) → Gemini → OpenRouter → Groq
함께 두는 파일: `../assets/xgoback_asset_bank.json` (확정 자산 인덱스), `../make_xgoback.py` (원클릭 빌더)

> 이 파일은 매번 같은 결과를 내기 위한 **고정 지시서**다. 규격은 태쁘님이 확정한 값이며, 임의로 바꾸지 않는다.
> 초안을 뽑는 것은 AI 팀장, 검수·반영은 사람(비서)이 한다. AI 출력은 그대로 쓰지 않고 아래 체크리스트로 검수한다.

---

## 0. 실측 기준값 (2026-12-11 태블릿 실측)

| 항목 | 2편 「영끌」 | 5편 「적금마통7800」 | 새 편 목표 |
|---|---|---|---|
| 컷 수 | 59 | 62 | **55~62** |
| 컷 오디오 합 | 331.2초 | 170.0초 | 6분대면 348~352초 |
| 컷당 평균 | 5.6초 | 2.7초 | 짧은 컷 2~4초 + 긴 나레이션 컷 5~8초 혼합 |
| 장면 간격 | 0.45초 | 0.45초 | 0.12초 고정 (`scene_gap`, 2026-12-27 통일) |
| 엔딩 여운 | 2.0초 | 2.0초 | 2.0초 고정 (`end_tail_s`) |
| 총 길이 | 약 6:00 | 약 3:20 | 6분대 |

계산식: `Σ컷오디오 + 0.12×컷수 + 2.0 = 총 길이`. 6분(360초)을 맞추려면 59컷에서 **Σ오디오 351초**가 필요하다.
컷당 2~4초만으로는 360초가 나오지 않으므로(59×3=177초), **짧은 컷과 긴 컷을 섞어** 호흡을 만든다.

---

## 1. 시스템 프롬프트 (매 호출 앞에 붙임)

```text
당신은 유튜브 채널 「엑스의 고백」(@xgoback) 롱폼 전용 대본 작가다. 시청자는 30~50대, 실제 사연을 1인칭 고백으로 듣는다.
규칙:
1. 주인공 이름은 반드시 '이나락'. '김민우', '민우' 같은 옛 이름은 어떤 형태로도 쓰지 않는다.
2. 화법은 1인칭 고백체('저는', '제가'). 구조는 ① 평범한 일상 → ② 작은 균열 → ③ 숫자로 드러나는 파국 → ④ 현재 시점 반전 → ⑤ 한 줄 여운. 마지막에 반말로 바꾸지 않는다.
3. 화면 자막에는 숫자를 그대로 노출한다(1,420원, 7,800만 원, 2021년 4월). 자막의 모든 숫자는 노란색(#FFD400)으로 강조된다.
4. 음성용 문장(tts_text)에서는 숫자를 한글 읽기로 풀어 쓴다. 예: "1,420원" → "천사백이십 원", "7,800만 원" → "칠천팔백만 원", "2021년 4월" → "이천이십일 년 사월".
5. 컷은 55~62개. 컷 길이 seconds는 2.0~4.0초를 기본으로 하되, 감정이 쌓이는 나레이션 컷은 5.0~8.0초까지 허용한다. Σseconds + 0.12×컷수 + 2.0 = 360초(±15초)를 목표로 맞춘다.
6. 장면은 새로 그리지 않는다. 아래 자산 뱅크의 id 중에서 고른다. 우는 컷은 반드시 ep02_char/v4_cry 또는 ep02_char/v4_cry_waterfall.
7. 인물이 화면에 없는 컷(자막·화면 캡처·전화·문자)은 char를 "none"으로 둔다.
8. 두 사람 대화는 정면 나란히 세우지 않는다. twoshot 컷을 쓰거나 서로 마주 보게 배치한다.
9. 사실을 단정하지 않는다. 실제 사례·통계를 바탕으로 재구성한 창작물이며, 실존 인물 실명 비방·미확인 폭로는 금지.
10. 출력은 JSON 배열 하나만. 설명·머리말·주석을 붙이지 않는다.
```

---

## 2. 유저 프롬프트 ① — 대본 (55~62컷)

```text
[소재] (한 줄)
[핵심 숫자 3개] (예: 1,420원 / 7,800만 원 / 5,800만 원)
[주인공] 이나락, (나이·직업)
[결말 톤] (예: 후회 / 체념 / 경고)

위 소재로 「엑스의 고백」 대본을 써라. 출력은 아래 필드의 JSON 배열 하나.

필드:
- id: "S01", "S02" … (3자리 연번, 필요하면 S01-A처럼 분할)
- text: 화면 자막. 한 줄 20~28자, 두 줄을 넘기지 않는다. 숫자는 원문 그대로.
- tts_text: 음성용. 숫자는 한글 읽기. text와 뜻이 같아야 한다.
- speaker: 나레이션이면 "", 아내·동료 등 다른 화자가 말하면 이름
- seconds: 2.0~8.0
- image: 자산 뱅크 id (예: "ep02_bg/BG07", "ep02_twoshot/S04", "ep05_frame/S52")
- char: "none" (인물 없는 컷) 또는 빈 문자열
- kenburns: "in" | "out" | "left" | "right"

분량 규칙: 컷 55~62개, Σ(seconds) 320~340초. 1~3컷은 도입, 마지막 2컷은 여운. 같은 배경이 2컷 이상 이어지면 두 번째부터 다른 각도(BG04→BG04_angle2, BG07→BG07_angle2)나 다른 뱅크 컷을 쓴다.

출력 예:
[
 {"id":"S01","text":"29살, 제 통장에 남은 건 1,420원이었습니다.","tts_text":"스물아홉 살, 제 통장에 남은 건 천사백이십 원이었습니다.","speaker":"","seconds":4.5,"image":"ep02_bg/BG07","char":"none","kenburns":"in"},
 {"id":"S02","text":"청년적금 1,500만 원에 잔고 500만 원. 딱 2,000만 원이었습니다.","tts_text":"청년적금 천오백만 원에 잔고 오백만 원, 딱 이천만 원이었습니다.","speaker":"","seconds":5.0,"image":"ep02_bg/BG05","char":"none","kenburns":"right"}
]
```

---

## 3. 유저 프롬프트 ② — 장면 매핑 (대본 → 확정 자산)

```text
아래는 확정 자산 뱅크다. 위 대본의 각 컷 image 값을 이 목록의 id로만 채워라. 목록에 없는 배경은 만들지 말고 가장 가까운 것을 고른 뒤 "[새 배경 필요]"라고 표시만 하라.

배경(2편 풀컬러):
ep02_bg/BG01 회사 사무실(낮) · BG02 상담 카운터(낮) · BG03 이사 온 빈 아파트 거실(낮) · BG04 집 거실(밤) · BG04_angle2 · BG05 사무실 칸막이 자리(낮) · BG06 회의실(낮) · BG07 방 책상(밤) · BG07_angle2 · BG08 베란다 창가(밤) · BG09 지하철 칸(밤) · BG10 아파트 단지 입구(밤·비)
치킨집 자료실(2편 원본): chicken_bg/bg_room_desk · bg_kitchen_night · bg_counter_night · bg_home_night · bg_alley_night · bg_logistics · bg_office_meeting · bg_store_front_day · bg_store_front_day_crowd · bg_store_empty · bg_store_construction · bg_hq_consult · bg_laundry_alley · bg_street_atm

인물 파츠(순백 워크잭 상반신): ep02_char/hoodie · hoodie_calc · hoodie_call · hoodie_desk_paper · hoodie_laptop · hoodie_phone · coat · coat_subway · coat_window · shirt · pajama · young_shirt · young_suit · young_carry_young
조연: ep02_char/side_banker · side_coworker · side_debt · side_hr · side_realtor · side_wife
오열·표정(기준): ep02_char/v4_cry(오열 기준) · v4_cry_waterfall · v4_tear · v4_despair · v4_shock · v4_rage · v4_numb
대화 통째 컷: ep02_twoshot/S01-C · S02 · S04 · S07 · S10 · S19 · S21 · S23 · S29 · S32 · S35 · S42 · S43 · S48
이미 완성된 컷 재사용: ep02_final/S01-A…S54, ep05_frame/S01…S62 (같은 상황이면 새로 합성하지 말고 이 컷을 쓴다)

매핑 규칙:
1. 같은 배경 2컷 연속 → 두 번째는 _angle2 또는 kenburns 방향 전환.
2. 우는 컷은 v4_cry 계열만. 일반 슬픔은 v4_tear.
3. 인물 없는 컷은 char "none".
4. 대화 컷은 twoshot 우선.
5. 결과는 [{id, image, char, bind:""|"hero"|"side_wife", reason}] 표로. reason은 1줄.
```

---

## 4. 유저 프롬프트 ③ — 패키징 (제목·썸네일·고정댓글·설명·태그)

```text
완성된 대본을 보고 아래를 뽑아라. 한국어.

1) 유튜브 제목 4안
- 각 40자 이내. 핵심 숫자 1개 이상 포함. 반전을 암시하되 결말은 숨긴다. 과장·낚시 금지, 실존 인물 실명 금지.
- 형식 예: "적금·마통 7,800만 원, 코인 10배 롱 친 20대의 결말"
- 4안의 성격을 다르게: ① 숫자형 ② 감정형 ③ 반전형 ④ 질문형

2) 썸네일 문구 2종 (각 2줄, 한 줄 12자 이내)
- A안: 숫자 대비형 (예: "7,800만 원 →", "1,420원")
- B안: 감정형 (예: "남은 건 빚", "5,800만 원")
- 숫자는 노란색(#FFD400)으로 렌더된다. 문구에 숫자를 넣으면 그대로 노랑 처리된다.

3) 고정댓글 1개
- 2~3문장, 시청자에게 질문으로 끝낸다. 채널 말투는 담담하게. 해시태그 3개.

4) 영상 설명
- 3~5줄: 이번 편 요약(스포일러 최소) → 핵심 숫자 안내 → 시청 포인트
- 마지막에 고정 문구: "실제 사례와 통계를 바탕으로 재구성한 창작물"
- 태그는 설명에 넣지 말고 5)로 분리

5) 태그 (500자 꽉 채우기)
- 쉼표로 구분, 480~500자(공백 포함). 주제어 → 상황어 → 감정어 → 직업·소재 연관 검색어 순으로 쌓는다.
- 같은 단어 반복 금지. '이나락', '엑스의 고백', '실화 재구성'은 앞쪽에 둔다.
- 예: 엑스의고백,이나락,실화재구성,청년적금,마이너스통장,코인투자,...
- 마지막에 글자 수를 함께 적어라: "태그 497자".
```

---

## 5. 검수 체크리스트 (사람이 마지막에 직접)

| # | 확인 | 방법 |
|---|---|---|
| 1 | `김민우`·`민우` 0건, `이나락` 사용 | `grep -c 민우 job.json` 이 0 |
| 2 | `sub_style` = `underline`, `font` = `Pretendard-Bold.otf`, `sub_scale` 1.19 | job.json 상단 |
| 3 | `characters` 가 `{}` (리스트 아님) | job.json |
| 4 | 모든 컷 `image` 파일 존재, `char` 값 확인 | `python3 make_xgoback.py build` 로그 |
| 5 | 오열 컷이 `v4_cry` 계열인지 | 뱅크 대조 |
| 6 | 끝 무음 0.32초 초과 컷 0개 | `longform_qc.py precheck` |
| 7 | 흑백·저채도 컷 0개, 순백 피부 확인 | `precheck` 규칙 4 + 눈검수 |
| 8 | Σ오디오 + 0.12×컷수 + 2.0 ≈ MP4 길이 | `postcheck` |
| 9 | 태그 480~500자 | 스튜디오 직접 입력 후 글자 수 확인 |
| 10 | 검수용 540p MP4를 소리까지 재생해 확인 후 태쁘님께 보고 | 직접 재생 |

---

## 6. 실행 순서 (원클릭)

```bash
cd ~/tablet-render/engine

# 1) 대본 스펙(JSON) → job.json (템플릿·프리셋 자동 적용)
python3 make_xgoback.py build --spec ~/ep06/spec.json --out ~/ep06/job.json

# 2) 전체: 트림 → precheck → 렌더 → 정규화 → preview → postcheck → 썸네일 2종
python3 make_xgoback.py run --spec ~/ep06/spec.json --outdir ~/ep06

# 따로 할 때
python3 make_xgoback.py trim   --job ~/ep06/job.json --keep 0.18
python3 longform_qc.py precheck --job ~/ep06/job.json
python3 render_longform.py ~/ep06/job.json --preset xgoback
python3 longform_qc.py postcheck --mp4 ~/ep06/out/longform_final.mp4 --job ~/ep06/job.json
python3 make_xgoback.py thumbs --job ~/ep06/job.json --outdir ~/ep06 \
  --bg ~/ep02/assets/v3/final/S52.jpg --hero ~/ep02/assets/char/v4_cry.png \
  --line-a "적금·마통 7,800만 원|코인 10배 롱 쳤다가|잔고 1,420원"
```

---

## 7. 자주 나는 실수 (AI 팀장 출력에서 반드시 걸러낼 것)

- 뱅크에 없는 배경을 지어냄(카페·병원 복도 등) → 뱅크 id 로 교체.
- `characters: [{"id":"none"}]` 같은 리스트를 최상위에 넣음 → 엔진이 죽는다. `{}` 로.
- 컷 수만 맞추고 Σseconds 가 200초 안팎 → 6분대가 안 된다. 긴 컷으로 채운다.
- tts_text 에 숫자를 그대로 씀 → 자막·음성이 어긋난다. 한글 읽기로.
- 마지막 컷에서 반말 전환 → 금지.
- 태그를 100~200자만 씀 → 480~500자로 꽉 채운다(태쁘님 지시).
