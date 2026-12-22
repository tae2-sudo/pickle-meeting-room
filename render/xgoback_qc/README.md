# ⚙️ 『엑스의 고백』 자동 품질 파이프라인 (`render/xgoback_qc/`)

매 편마다 사람이 하나씩 지적하는 일(파스텔 배경·PC방 아닌 홀·구형 PC·80년대 외관·무표정 반복·스탬프 누락·자막 한글 숫자·같은 BGM 반복)을
**컷을 만들기 전과 렌더 직후에 자동으로 잡아내는 공용 도구 세트**다. 모든 비서가 그대로 돌려 쓸 수 있고,
기존 `render_longform.py` · `wattasi_fx.py` · `underline_subtitles.py` 는 건드리지 않는다.

```
render/xgoback_qc/
├── style_bible.schema.json     # 컷 생성 전 채우는 스타일 바이블 JSON 규격
├── style_bible.example.json    # 작성 예시(EP15 PC방)
├── validate_style_bible.py     # 스타일 바이블 검증기 (기준 이미지 실물 확인·bgm 검증)
├── pick_bgm.py                 # 분위기 풀에서 BGM 랜덤 추천 (고정 1곡 강제 없음)
├── subtitle_splitter.py        # TTS 독음↔자막 숫자 대조 + 1줄 순차 큐 분할
├── check_emotions.py           # emotion 태그·연속 4컷 동일 표정·스탬프 비트 검사
├── vision_qc_grid.py           # QC 그리드 Gemini Vision 5항목 검수 (JSON+MD)
├── selftest.py                 # 자체 점검 (오프라인 + --live-vision)
└── README.md
```

## 빠른 순서 (새 편 작업할 때)

```bash
# 0) 이전 편 오프닝 곡 확인 → 이번 편 BGM 랜덤 추천 (style_bible.bgm 에 그대로 붙여넣기)
python3 render/xgoback_qc/pick_bgm.py --tone dark_slate --prev-opening 24-comedy-quirky.mp3 --cuts 60

# 1) style_bible.json 작성(예시 복사) → 컷 생성 전에 검증
python3 render/xgoback_qc/validate_style_bible.py work/ep15/style_bible.json --base-dir work/ep15

# 2) job JSON 자막 숫자 대조 + 폭 초과 1줄 순차 큐 분할 계획 (시간 비율 배분 포함)
python3 render/xgoback_qc/subtitle_splitter.py --check work/ep15/job.json --plan-out split_plan.json

# 3) 표정·스탬프 비트 검사 (빈 emotion 템플릿도 뽑아줌)
python3 render/xgoback_qc/check_emotions.py work/ep15/job.json --style-bible work/ep15/style_bible.json \
    --emit-template emotion_plan.json

# 4) 렌더 후 QC 그리드 → Gemini Vision 5항목 검수 리포트
python3 render/xgoback_qc/vision_qc_grid.py work/ep15/qc_grid.jpg \
    --episode EP15 --business-type "PC방" --expected-tone dark_slate --era "2026 대한민국 현대" \
    --props "얇은 블랙 베젤 커브드 게이밍 모니터" --forbidden "구형 PC" --forbidden "80년대 구멍가게 외관" \
    --stamp-beats "S19 4억 8,000만 원, S53 통장 잔고 30만 원" \
    --out reports/ep15_vision_qc.json --md reports/ep15_vision_qc.md
```

종료 코드: **0 = PASS/WARN(경고 포함 통과)** · **1 = FAIL(고쳐서 다시)** · **2 = 파일/호출 오류**.

---

## 1. `style_bible.schema.json` + `validate_style_bible.py`

컷 이미지를 만들기 **전에** 편마다 채우는 기준표. `style_bible.example.json` 을 복사해서 값만 바꾼다.

| 항목 | 필수 | 내용 |
|---|---|---|
| `episode` | ✅ | `"EP15"` |
| `business_type` | ✅ | 업종 — `"PC방"`, `"택시"`, `"무인 사진관"`, `"분식집"` 등 |
| `era` | ✅ | 기본 `"2026 대한민국 현대"` |
| `bg_tone` | ✅ | `bright_pastel` / `warm_daylight` / `dark_slate` / `night_neon` / `muted_real` / `sepia_retro` — **무조건 고정 베이지 금지** |
| `bg_tone_reason` | ✅ | 이 업종·이야기에 이 톤을 고른 근거(5자 이상) |
| `location_refs` | ✅ | 주요 공간(예: `hall`, `counter`, `exterior`)별 기준 이미지 경로 — **실제 파일 존재** 확인(상대경로는 `--base-dir` 또는 바이블 파일 폴더 기준) |
| `modern_props.checklist` | ✅ | 업종별 현대 한국 실제 사양(3개 이상): 얇은 블랙 베젤 커브드 모니터, 기계식 키보드, 게이밍 의자, 강화유리 LED 본체, 키오스크 등 |
| `modern_props.forbidden_keywords` | ✅ | 구형/고물 묘사 금지 키워드(1개 이상): 구형 PC, 브라운관, 베이지 모니터, 80년대 구멍가게·간판 등 |
| `stamp_beats` | ✅ | 본편 핵심 충격 지점 스탬프 `[{"cut":"S19","text":"4억 8,000만 원","at":0.15}]` — **3개 이상 권장, 0개면 FAIL, 1~2개 WARN** |
| `emotion_plan` | 선택 | 컷별 표정 계획 `{cut: emotion}` — `check_emotions.py` 가 job 과 대조 |
| `subtitle` | 선택 | `{"resolution":"720p","sub_scale":1.19,"max_lines":1}` (`max_lines != 1` 이면 FAIL) |
| `bgm` | ✅ | 아래 BGM 절 참고 — `opening_track`, `ending_track`, `switch_cut`, `prev_episode_opening_track`, `mood_match_reason` |

### BGM 검증 규칙 (`validate_style_bible.py`)

- `mood` 는 `dark`/`tense`/`emotional`/`comic`/`bright`/`calm` (없으면 `bg_tone` 에서 유추: `dark_slate→dark`, `night_neon→tense`, `muted_real→dark`, `bright_pastel→bright`, `warm_daylight→emotional`, `sepia_retro→emotional`).
- **분위기 불일치 → FAIL**: 다크·현실 추락 톤(`dark_slate`/`night_neon`/`muted_real` 또는 `mood` dark·tense)에 `comedy`/`quirky` 계열 곡(예: `24-comedy-quirky.mp3`, `19-beautiful-chaos`, `31-nice_try`, `33-little_steps`, `17-ready_to_eat`)을 오프닝·엔딩으로 넣으면 **FAIL (`BGM_MOOD_MISMATCH`)**.
- **직전 편과 같은 오프닝 곡 → 가벼운 권고 WARN (`BGM_PREV_REPEAT`)** — 막지 않고 "같은 분위기 풀에서 다른 곡을 골라 보세요"만 알린다. `--strict-prev` 를 주면 FAIL 로 승격.
- 오프닝과 엔딩이 같은 곡 → WARN 권고. 오프닝·엔딩은 서로 다른 곡을 고르는 걸 기본으로 한다.
- 알 수 없는 트랙(파일명 오타 등) → WARN. `pick_bgm.py --list` 로 트랙 id 확인.
- 첫 편이 아니면 `prev_episode_opening_track` 이 비어 있을 때 WARN(직전 편 곡 기록 권장).

```bash
python3 render/xgoback_qc/validate_style_bible.py style_bible.json [--base-dir DIR] [--json] [--strict] [--strict-prev]
```

---

## 2. `pick_bgm.py` — BGM 은 고정이 아니라 **분위기 풀에서 랜덤 선택**

태희님 지시: *"BGM은 니들이 선택하는 거야. 분위기에 맞게." / "랜덤이야."*
→ 특정 1곡을 박아 두지 말고, 편의 분위기(`bg_tone`/`mood`)에 맞는 후보 풀에서 **매번 랜덤하게** 오프닝·엔딩·전환 곡을 고른다.
직전 편 오프닝 곡(`--prev-opening`)은 후보에서 먼저 제외한다. 같은 곡이 반복될 걱정이 없고, 그래도 "왜 이 곡인지"는 `mood_match_reason` 으로 남긴다.

```bash
python3 render/xgoback_qc/pick_bgm.py --tone dark_slate --prev-opening 24-comedy-quirky.mp3 --cuts 60
python3 render/xgoback_qc/pick_bgm.py --tone night_neon --mood tense --cuts 55 --seed 42   # 재현용 시드(선택)
python3 render/xgoback_qc/pick_bgm.py --list                                               # 트랙 풀·분위기 풀 보기
```

출력 JSON 의 `opening_track` · `ending_track` · `switch_cut` · `prev_episode_opening_track` · `mood_match_reason` 을 `style_bible.json` 의 `bgm` 에 붙여 넣는다.

### 분위기(`mood`) → BGM 후보 매핑표

**원칙**: 한 곡을 고정하지 않는다. 아래 풀에서 `pick_bgm.py` 가 랜덤하게 고른다(후보가 겹치는 곡은 mood 를 넘나들 수 있음).
`switch_cut` 은 마무리·반전 구간이 시작되는 컷(기본: 전체 컷의 약 82%, 예: 60컷→`S49`, EP15 실제 `S53`)이고,
`optional_switch_track` 은 반전 직전에 짧게 얹을 수 있는 큐(`plot_twist` 34초 등)다.

| 분위기 (`mood`) | 어울리는 편 | 오프닝 후보 (random) | 엔딩 후보 (random) | 전환 큐 후보 | 피할 곡 |
|---|---|---|---|---|---|
| **dark** (`dark_slate`·`muted_real`) | 폐업·빚·현실 추락 썰 | `ai_music_case404_calm_underscore` · `ai_music_case404_dark_eerie` · `ai_music_case404_epic_suspense` · `the_last_message` · `starry_winter_night_3` | `ai_music_case404_ending_piano` · `the_last_message` · `sunrise` · `starry_winter_night_3` | `ai_music_case404_tension_riser` · `ai_music_case404_plot_twist` | comedy/quirky 계열 |
| **tense** (`night_neon`) | 미스터리·긴장·반전 | `ai_music_case404_dark_eerie` · `ai_music_case404_epic_suspense` · `ai_music_case404_trailer_choir` · `singularity` · `ai_music_case404_calm_underscore` | `ai_music_case404_ending_piano` · `the_last_message` · `starry_winter_night_3` | `ai_music_case404_tension_riser` · `ai_music_case404_plot_twist` | comedy/quirky 계열 |
| **emotional** (`warm_daylight`·`sepia_retro`) | 상실·그리움·따뜻한 여운 | `ai_music_case404_calm_underscore` · `sunrise` · `the_last_message` · `starry_winter_night_3` · `modern_times` | `ai_music_case404_ending_piano` · `sunrise` · `the_last_message` | `ai_music_case404_tension_riser` · `ai_music_case404_plot_twist` | — |
| **comic** (`bright_pastel` + 웃긴 사연) | 어이없는 실수·웃긴 에피소드 | `beautiful_chaos` · `nice_try` · `little_steps` · `ready_to_eat` · `lucky7` | `sunrise` · `starry_winter_night_3` · `ai_music_case404_ending_piano` | `ai_music_case404_plot_twist` | — |
| **bright** (`bright_pastel`) | 밝고 트렌디한 사연 | `lucky7` · `modern_times` · `sunrise` | `sunrise` · `starry_winter_night_3` · `ai_music_case404_ending_piano` | `ai_music_case404_tension_riser` | — |
| **calm** (`muted_real` 잔잔한 일상) | 담담한 일상·회고 | `ai_music_case404_calm_underscore` · `modern_times` · `starry_winter_night_3` · `little_steps` | `ai_music_case404_ending_piano` · `the_last_message` · `starry_winter_night_3` | `ai_music_case404_plot_twist` | — |

### 오늘 추가된 AI 생성 BGM 7곡 (`render/bgm/ai_music/manifest.json`)

| 트랙 id | 파일 | 성격 (manifest) | 길이 | 기본 볼륨 |
|---|---|---|---|---|
| `ai_music_case404_epic_suspense` | `ai_music/case404_epic_suspense_bgm.mp3` | Epic Suspense — 웅장한 다크 시네마틱 서스펜스 · 미스터리·긴장 | 1:59 | 0.13 |
| `ai_music_case404_trailer_choir` | `ai_music/case404_trailer_choir_bgm.mp3` | Trailer Choir & BRAAAM — 다크 트레일러·합창 · 오프닝/반전 클라이맥스 | 1:28 | 0.11 |
| `ai_music_case404_calm_underscore` | `ai_music/case404_calm_underscore_bgm.mp3` | Calm Investigation Underscore — 펠트 피아노·첼로 · 내레이션 본편 | 2:30 | 0.14 |
| `ai_music_case404_tension_riser` | `ai_music/case404_tension_riser_bgm.mp3` | Tension Riser Build — 하이라이트/반전 직전 빌드업 | 1:43 | 0.12 |
| `ai_music_case404_dark_eerie` | `ai_music/case404_dark_eerie_bgm.mp3` | Dark Eerie Cold Case — 사건 현장/미제 으스스 앰비언스 | 1:55 | 0.13 |
| `ai_music_case404_plot_twist` | `ai_music/case404_plot_twist_cut.mp3` | Plot Twist Reveal — 반전·쇼크 리빌 34초 큐 | 0:34 | 0.12 |
| `ai_music_case404_ending_piano` | `ai_music/case404_ending_piano_bgm.mp3` | Ending Memorial Piano — 엔딩 여운·추모 피아노 · 62 BPM | 1:47 | 0.14 |

기존 브금대통령 트랙(저장소 `render/bgm/` 에 실제 존재): `lucky7`(13) · `modern_times`(14) · `sunrise`(16) · `ready_to_eat`(17) ·
`the_last_message`(18) · `beautiful_chaos`(19) · `singularity`(20) · `nice_try`(31) · `starry_winter_night_3`(32) · `little_steps`(33).
태블릿 옛 폴더에만 남은 21~30번 곡(`21-tension-suspense` … `30-calm-soft-piano`, 특히 `24-comedy-quirky.mp3`)은 저장소에서 제거돼
랜덤 추천 풀에는 넣지 않지만, `validate_style_bible.py` 는 예전 편 기록(`prev_episode_opening_track: "24-comedy-quirky.mp3"` 등)을 알아본다.

---

## 3. `subtitle_splitter.py` — TTS 독음 ↔ 자막 숫자 + 1줄 순차 큐

엔진 `render/render_longform.py` `underline_subtitle_layer` 와 같은 폭 공식을 쓴다:
`px = max(24, int(높이*0.062*sub_scale))`, `max_w = int(너비*0.78)` → **720p · sub_scale 1.19 = px 53 · max_w 998px**
(글꼴 `render/fonts/Pretendard-Bold.otf` 로 실측, 없으면 근사치).

1. **`--check JOB.json`**
   - `tts_text`(한글 독음, 예: `십팔만 원`) ↔ `text`(자막 아라비아 숫자, 예: `18만 원`)를 숫자 값·단위·개수로 대조한다.
     - 자막에 아직 한글 숫자 → **FAIL `HANGUL_NUMERAL_IN_SUBTITLE`** (예: `'십팔만 원'→'18만원'` 제안)
     - 숫자 값/단위/개수가 다름 → **FAIL `NUMBER_MISMATCH`**
     - 폭이 `max_w` 초과 → **WARN** + 순차 1줄 큐 분할안(각 큐 폭·비율·시작/끝초)
   - `--plan-out FILE` 로 폭 초과 컷의 분할 계획 JSON 저장.
   - `--allow-hangul-sub` 를 주면 한글 숫자를 WARN 으로 낮춘다(과도기용).
2. **`--text "문장" [--duration 초]`** — 한 문장을 순차 1줄 큐로 나눠 보여준다.
   - **동시 2줄로 쌓지 않는다** — 어절/호흡(문장부호)·균형 폭 기준으로 큐 2개 이상을 만들고, 줄 폭 비율로 시간을 배분한다(최소 큐 0.55초 보장, 필요 시 정규화).
   - `사백이십만 | 원으로` 처럼 **숫자와 단위 사이는 끊지 않는다**(강한 벌점).

```bash
python3 render/xgoback_qc/subtitle_splitter.py --check work/ep15/job_ep15_60.json --plan-out split_plan.json
python3 render/xgoback_qc/subtitle_splitter.py --text "여름엔 전기요금이 사백이십만 원으로 뛰었습니다." --duration 3.2
```

> EP15 원본 job(자막·TTS 둘 다 한글 수사)에 돌린 실제 결과: **한글 숫자 42컷 · 불일치 0 · 폭 초과 19컷**(엔진의 "2줄 19컷"과 일치).

---

## 4. `check_emotions.py` — 표정·스탬프 비트 검사

- 각 컷(대사 있는 장면)의 `emotion` 태그 존재 여부 → 누락 컷이 있으면 **FAIL `EMOTION_MISSING`**
  - 허용: `hope relief neutral sweat shock anger tired despair cry smirk proud panic awe sad determined confused nervous happy surprised resentful` (목록 밖은 WARN)
- 같은 표정 **연속 4컷 이상** → `neutral` 은 **FAIL (`EMOTION_RUN_NEUTRAL`)**, 다른 표정은 **WARN**
- 표정 종류가 너무 적으면(비율 < 0.25 또는 3종 미만) WARN
- `stamps`/`stamp` 가 들어간 컷: 0개 → **FAIL `STAMPS_EMPTY`**, 1~2개 WARN, 3개 이상 PASS
- `--style-bible style_bible.json` 의 `stamp_beats` 컷에 `stamps` 가 없으면 **FAIL `STAMP_BEAT_MISSING`**, 문구가 다르면 WARN
- `--emit-template FILE` — 컷별 빈 `emotion` 템플릿 JSON 생성

```bash
python3 render/xgoback_qc/check_emotions.py work/ep15/job.json --style-bible work/ep15/style_bible.json
python3 render/xgoback_qc/check_emotions.py work/ep15/job.json --emit-template emotion_plan.json --json
```

---

## 5. `vision_qc_grid.py` — QC 그리드 Gemini Vision 자동 검수

QC 그리드 이미지를 **무료 Gemini Vision** 으로 점검해 5항목 판정 + 감지 이슈를 JSON·Markdown 리포트로 남긴다.

| 항목 | 본다 |
|---|---|
| `bg_tone_match` | 업종·이야기 대비 배경 톤 적합성 (PC방 추락물인데 파스텔 베이지 일색인지) |
| `location_consistency` | 같은 장소의 구조·레이아웃·색감·조명 일관성 (컷마다 사무실/식당처럼 바뀌는지) |
| `era_modern_props` | 시대감·핵심 소품 현대 한국 고증 (구형 PC·브라운관·80년대 외관 여부) |
| `expression_diversity` | 주인공 표정 다양성 (무표정 복붙, 4컷 이상 반복 여부) |
| `stamp_visual_points` | 핵심 스탬프/시각 포인트 존재 여부 (큰 숫자 스탬프가 실제로 보이는지) |

- 키 풀: `downloads/api-backup/keys.json`(최신 `keys-*.json`)의 `gemini_pool.order` 순서로 로테이션, 429/403/모델 오류면 다음 키/모델로 넘어간다. 환경변수 `GEMINI_API_KEY`/`GEMINI_TTS_KEY`, `--keys PATH` 도 지원. **키 값은 출력·리포트·로그 어디에도 남기지 않는다**(슬롯 이름만 표시).
- 모델: `gemini-3.5-flash-lite` → `gemini-4-hydrogen` 자동 시도 (`--model` 로 고정 가능).
- `--tiles 2` — 세로 밴드로 잘라 나눠 보고 합친다(큰 그리드에서 칸이 작아 안 보일 때). 결과는 항목별 최악 판정·최저 점수로 병합.
- 종료 코드: PASS/WARN 0 · **FAIL 1** · 호출/파일 오류 2.
- `detected_issues[].type` 예: `pastel_background`, `pc_bang_mismatch`, `old_pc`, `old_exterior`, `flat_face`, `no_stamp`, `location_inconsistent`.

### EP15 실측 (2026-12-22)

`memory/clones/96a125a3-luna65/pickle/2026-12-22-1639/received/1-ep15_pcbang_qc_60.jpg`(1920×4320 · 62칸)에
`--business-type "PC방" --expected-tone dark_slate --era "2026 대한민국 현대"` 로 실제 1회 호출:

- `bg_tone_match` **FAIL (40)** — 파스텔 베이지 일색, 추락 분위기 미반영
- `location_consistency` **WARN (65)** — PC방 홀·카운터가 컷마다 사무실/식당처럼 변형
- `era_modern_props` **FAIL (35)** — 구형 베이지/회색 모니터·본체, 커브드 게이밍 모니터 부재
- `expression_diversity` **WARN (60)** — 주인공 무표정 반복
- `stamp_visual_points` **FAIL (45)** — S19·S33·S53·S60 핵심 스탬프 부재(자막뿐)
- `detected_issues`: `pastel_background`(high, S03·S07·S14·S16) · `old_pc`(high, S01·S03·S28) · `no_stamp`(high, S19·S33·S53·S60) · `flat_face`(medium, S01·S02·S04·S06) *(1차 호출에서는 `old_exterior` medium S22·S30·S57·S59 도 검출; 3.5-flash-lite 가 429 로 밀려 `gemini-4-hydrogen` 으로 넘어간 호출에서는 `pc_bang_mismatch`·`location_inconsistent` 까지 추가 검출)* → **종합 FAIL**. 태희님이 지적한 문제를 AI 가 스스로 잡아냈다.
- 모델 응답은 호출마다 표현이 조금씩 달라진다(같은 문제를 다른 `type` 으로 부를 수 있음). 항목 판정(FAIL/WARN)과 핵심 이슈 유형으로 판단한다.

```bash
python3 render/xgoback_qc/vision_qc_grid.py grid.jpg --episode EP15 --title "..." \
    --business-type "PC방" --expected-tone dark_slate --era "2026 대한민국 현대" \
    [--props "..." ...] [--forbidden "..." ...] [--stamp-beats "..."] [--tiles 2] \
    [--out report.json] [--md report.md]
```

---

## 6. `selftest.py`

```bash
python3 render/xgoback_qc/selftest.py                                   # 오프라인 48항목 (1초 내)
python3 render/xgoback_qc/selftest.py --live-vision path/qc_grid.jpg    # 실제 Gemini Vision 호출 포함
```

---

## 주의

- `style_bible.json` 의 `location_refs` 는 **컷 생성 전에 실물 파일이 있어야** PASS 다. 기준 배경(예: `hall`, `counter`, `exterior`)을 먼저 뽑아 저장한 뒤 경로를 적는다.
- `render_longform.py` v1.9.4(자막 한글 숫자 precheck FAIL)와 함께 쓰면 `subtitle_splitter.py --check` 의 `HANGUL_NUMERAL_IN_SUBTITLE` 과 같은 기준으로 걸린다.
- 키·토큰 값은 어떤 파일에도 적지 않는다.
