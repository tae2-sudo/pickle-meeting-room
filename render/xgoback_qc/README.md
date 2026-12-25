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
python3 render/xgoback_qc/pick_bgm.py --tone dark_slate --prev-opening ai_music_xgb_13_empty_store --cuts 60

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
- **분위기 불일치 → FAIL**: 다크·현실 추락 톤(`dark_slate`/`night_neon`/`muted_real` 또는 `mood` dark·tense)에 `comedy`/`quirky` 계열 곡(예: `ai_music_xgs_03_quirky_twist`, `ai_music_xgs_02_bright_hook`)을 오프닝·엔딩으로 넣으면 **FAIL (`BGM_MOOD_MISMATCH`)**. 삭제된 외부 곡(`the_last_message`·`24-comedy-quirky.mp3` 등)은 **FAIL (`BGM_BANNED_TRACK`)**.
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
python3 render/xgoback_qc/pick_bgm.py --tone dark_slate --prev-opening ai_music_xgb_13_empty_store --cuts 60
python3 render/xgoback_qc/pick_bgm.py --tone night_neon --mood tense --cuts 55 --seed 42   # 재현용 시드(선택)
python3 render/xgoback_qc/pick_bgm.py --list                                               # 트랙 풀·분위기 풀 보기
```

출력 JSON 의 `opening_track` · `ending_track` · `switch_cut` · `prev_episode_opening_track` · `mood_match_reason` 을 `style_bible.json` 의 `bgm` 에 붙여 넣는다.

### 분위기(`mood`) → BGM 후보 매핑표

**원칙**: 한 곡을 고정하지 않는다. 아래 풀에서 `pick_bgm.py` 가 랜덤하게 고른다(후보가 겹치는 곡은 mood 를 넘나들 수 있음).
**2026-12-24**: 외부 저작권 BGM 90곡(브금대통령·YouTube Audio Library·CC0) 전면 삭제 → 추천 풀은 **AI 생성 오리지널 36곡**(『엑스의 고백』 전용 29곡 + 케이스 404 7곡)만 쓴다. 삭제된 옛 곡 키가 style_bible 에 남아 있으면 `BGM_BANNED_TRACK` FAIL.
`switch_cut` 은 마무리·반전 구간이 시작되는 컷(기본: 전체 컷의 약 82%, 예: 60컷→`S49`, EP15 실제 `S53`)이고,
`optional_switch_track` 은 반전 직전에 짧게 얹을 수 있는 큐(`plot_twist` 34초 등)다.

| 분위기 (`mood`) | 어울리는 편 | 오프닝 후보 (random) | 엔딩 후보 (random) | 전환 큐 후보 | 피할 곡 |
|---|---|---|---|---|---|
| **dark** (`dark_slate`·`muted_real`) | 폐업·빚·현실 추락 썰 | `ai_music_case404_calm_underscore` · `ai_music_xgb_02_decline_fade` · `ai_music_xgb_08_dark_betrayal` · `ai_music_xgb_13_empty_store` · `ai_music_xgb_17_rainy_window` · `ai_music_xgb_09_hollow_ruin` · `ai_music_xgb_04_calm_recall` · `ai_music_case404_dark_eerie` · `ai_music_xgb_18_court_verdict` · `ai_music_xgb_20_silent_burnout` · `ai_music_xgb_26_ironic_reality_check` | `ai_music_case404_ending_piano` · `ai_music_xgb_04_calm_recall` · `ai_music_xgb_10_dawn_home` · `ai_music_xgb_07_aftermath_dawn` · `ai_music_xgb_09_hollow_ruin` · `ai_music_xgb_13_empty_store` · `ai_music_xgb_24_hollow_aftermath` · `ai_music_xgb_20_silent_burnout` | `ai_music_xgb_05_reveal_pulse` · `ai_music_xgb_03_tension_crack` · `ai_music_case404_tension_riser` · `ai_music_case404_plot_twist` · `ai_music_xgb_19_sudden_twist` · `ai_music_xgb_23_tone_flip` | comedy/quirky 계열 |
| **tense** (`night_neon`) | 미스터리·긴장·반전 | `ai_music_case404_dark_eerie` · `ai_music_case404_epic_suspense` · `ai_music_case404_trailer_choir` · `ai_music_xgb_03_tension_crack` · `ai_music_xgb_11_contract_trap` · `ai_music_xgb_14_rumor_whisper` · `ai_music_xgb_15_debt_call` · `ai_music_case404_calm_underscore` · `ai_music_xgb_08_dark_betrayal` · `ai_music_xgb_18_court_verdict` · `ai_music_xgb_21_scheme_exposed` · `ai_music_xgb_23_tone_flip` | `ai_music_case404_ending_piano` · `ai_music_xgb_02_decline_fade` · `ai_music_xgb_10_dawn_home` · `ai_music_xgb_07_aftermath_dawn` · `ai_music_xgb_24_hollow_aftermath` · `ai_music_xgb_20_silent_burnout` | `ai_music_case404_tension_riser` · `ai_music_case404_plot_twist` · `ai_music_xgb_05_reveal_pulse` · `ai_music_xgb_03_tension_crack` · `ai_music_xgb_19_sudden_twist` · `ai_music_xgb_23_tone_flip` · `ai_music_xgb_21_scheme_exposed` · `ai_music_xgb_22_ironic_reveal` | comedy/quirky 계열 |
| **emotional** (`warm_daylight`·`sepia_retro`) | 상실·그리움·따뜻한 여운 | `ai_music_case404_calm_underscore` · `ai_music_xgb_04_calm_recall` · `ai_music_xgb_16_fake_friend` · `ai_music_xgb_02_decline_fade` · `ai_music_xgb_10_dawn_home` · `ai_music_xgb_07_aftermath_dawn` · `ai_music_xgb_20_silent_burnout` · `ai_music_xgb_22_ironic_reveal` · `ai_music_xgb_26_ironic_reality_check` | `ai_music_case404_ending_piano` · `ai_music_xgb_07_aftermath_dawn` · `ai_music_xgb_10_dawn_home` · `ai_music_xgb_04_calm_recall` · `ai_music_xgb_24_hollow_aftermath` · `ai_music_xgb_20_silent_burnout` | `ai_music_case404_tension_riser` · `ai_music_case404_plot_twist` · `ai_music_xgb_05_reveal_pulse` · `ai_music_xgb_19_sudden_twist` · `ai_music_xgb_22_ironic_reveal` | — |
| **comic** (`bright_pastel` + 웃긴 사연) | 어이없는 실수·웃긴 에피소드 | `ai_music_xgs_03_quirky_twist` · `ai_music_xgs_02_bright_hook` | `ai_music_xgs_02_bright_hook` · `ai_music_xgb_07_aftermath_dawn` · `ai_music_xgb_10_dawn_home` · `ai_music_case404_ending_piano` | `ai_music_case404_plot_twist` · `ai_music_xgs_03_quirky_twist` | — |
| **bright** (`bright_pastel`) | 밝고 트렌디한 사연 | `ai_music_xgb_01_bright_open` · `ai_music_xgb_06_modern_daily` · `ai_music_xgs_02_bright_hook` · `ai_music_xgb_25_upbeat_montage` | `ai_music_xgb_07_aftermath_dawn` · `ai_music_xgb_10_dawn_home` · `ai_music_xgb_01_bright_open` · `ai_music_case404_ending_piano` | `ai_music_xgb_05_reveal_pulse` · `ai_music_case404_tension_riser` | — |
| **calm** (`muted_real` 잔잔한 일상) | 담담한 일상·회고 | `ai_music_case404_calm_underscore` · `ai_music_xgb_04_calm_recall` · `ai_music_xgb_06_modern_daily` · `ai_music_xgb_12_night_office` · `ai_music_xgb_17_rainy_window` · `ai_music_xgb_13_empty_store` · `ai_music_xgb_20_silent_burnout` | `ai_music_case404_ending_piano` · `ai_music_xgb_02_decline_fade` · `ai_music_xgb_10_dawn_home` · `ai_music_xgb_07_aftermath_dawn` · `ai_music_xgb_24_hollow_aftermath` · `ai_music_xgb_20_silent_burnout` | `ai_music_case404_plot_twist` · `ai_music_xgb_05_reveal_pulse` | — |

### AI 생성 BGM 36곡 (`render/bgm/ai_music/manifest.json`)

#### 『엑스의 고백』 전용 29곡 (2026-12-24 등록 · 12-26 xgb_25~26 추가 · xgb_01~17·xgs_01~03 -14.2 LUFS / xgb_18~26 -14.3~-14.4 LUFS · TP -1.3 dBTP)

| 트랙 id | 파일 | 분위기 | 추천 구간 | 길이 | 기본 볼륨 |
|---|---|---|---|---|---|
| `ai_music_xgb_01_bright_open` | `ai_music/xgb_01_bright_open.mp3` | 희망찬 오프닝 팝 · 103 BPM | 1막 창업 기대·설렘 — 인트로 | 2:59 | 0.13 |
| `ai_music_xgb_02_decline_fade` | `ai_music/xgb_02_decline_fade.mp3` | 단조 로우파이 앰비언트 피아노 · 80 BPM | 3막 균열·적자·불안 — 매출 하락, 의심의 시작 | 3:00 | 0.13 |
| `ai_music_xgb_03_tension_crack` | `ai_music/xgb_03_tension_crack.mp3` | 미니멀 서스펜스 · 95 BPM | 의심·계약 사기·계산 — 속고 있다는 낌새 | 2:56 | 0.13 |
| `ai_music_xgb_04_calm_recall` | `ai_music/xgb_04_calm_recall.mp3` | 따뜻한 소프트 펠트 피아노 · 75 BPM | 5막 쓸쓸한 회고·자책 — 담담한 내레이션 | 3:30 | 0.14 |
| `ai_music_xgb_05_reveal_pulse` | `ai_music/xgb_05_reveal_pulse.mp3` | 일렉트로닉 펄스 · 108 BPM | 현실 계산·냉정한 숫자 공개 — 매출·빚·손익 나열 | 3:28 | 0.12 |
| `ai_music_xgb_06_modern_daily` | `ai_music/xgb_06_modern_daily.mp3` | 모던 어쿠스틱/일렉 · 98 BPM | 2막 분주한 매장·초기 호황 — 일상·직장 장면 | 3:30 | 0.13 |
| `ai_music_xgb_07_aftermath_dawn` | `ai_music/xgb_07_aftermath_dawn.mp3` | 어쿠스틱 기타 + 스트링 패드 · 84 BPM | 6막 덤덤한 엔딩·여운 — 정리 후의 새 출발 | 3:29 | 0.14 |
| `ai_music_xgb_08_dark_betrayal` | `ai_music/xgb_08_dark_betrayal.mp3` | 다크 앰비언트 · 74 BPM | 4막 배신·계약 사기·압류 — 등 돌려지는 순간 | 3:27 | 0.13 |
| `ai_music_xgb_09_hollow_ruin` | `ai_music/xgb_09_hollow_ruin.mp3` | 차가운 앰비언트 · 72 BPM | 최악의 나락·폐업·텅 빈 통장 — 간판 내리는 날 | 3:21 | 0.13 |
| `ai_music_xgb_10_dawn_home` | `ai_music/xgb_10_dawn_home.mp3` | 피아노+기타 야간 발라드 · 84 BPM | 새벽 귀가·가족 생각 — 잠든 아이 얼굴 | 3:28 | 0.14 |
| `ai_music_xgb_11_contract_trap` | `ai_music/xgb_11_contract_trap.mp3` | 미니멀 다크 앤더스코어 · 92 BPM | 계약서 독소조항·함정 — 은근한 긴장 | 3:19 | 0.13 |
| `ai_music_xgb_12_night_office` | `ai_music/xgb_12_night_office.mp3` | 로우파이 일렉 피아노 · 82 BPM | 야근·장부 정리·계산기 — 고단한 일상 | 3:17 | 0.13 |
| `ai_music_xgb_13_empty_store` | `ai_music/xgb_13_empty_store.mp3` | 펠트 피아노 + 먹먹한 방 공기 | 텅 빈 가게·파리 날리는 오후 — 손님 없는 정적 | 3:19 | 0.14 |
| `ai_music_xgb_14_rumor_whisper` | `ai_music/xgb_14_rumor_whisper.mp3` | 미니멀 피치카토+서스펜스 패드 · 86 BPM | 동네 소문·뒷담화·불편한 시선 | 3:20 | 0.13 |
| `ai_music_xgb_15_debt_call` | `ai_music/xgb_15_debt_call.mp3` | 다크 신스 펄스 · 100 BPM | 독촉 전화·이자 압박 | 3:15 | 0.13 |
| `ai_music_xgb_16_fake_friend` | `ai_music/xgb_16_fake_friend.mp3` | 단조 일렉 피아노 · 88 BPM | 가식적 친절·동업자 갈등 | 3:20 | 0.13 |
| `ai_music_xgb_17_rainy_window` | `ai_music/xgb_17_rainy_window.mp3` | 앰비언트 펠트 피아노+빗소리 · 70 BPM | 장사 안 되는 비 오는 날 | 3:17 | 0.14 |
| `ai_music_xgb_18_court_verdict` | `ai_music/xgb_18_court_verdict.mp3` | 엄숙한 로우 스트링+절제된 단조 피아노 · 76 BPM | 내용증명·법정·최종 통보 — 차갑고 현실적인 법적 압박감 | 3:18 | 0.13 |
| `ai_music_xgb_19_sudden_twist` | `ai_music/xgb_19_sudden_twist.mp3` | 저음 펄스+차가운 스타카토 피아노 · 84 BPM | 진실 발각·서늘한 반전·폭로 — 과장 없는 반전 | 3:17 | 0.13 |
| `ai_music_xgb_20_silent_burnout` | `ai_music/xgb_20_silent_burnout.mp3` | 느린 앰비언트 피아노+얇은 패드 · 70 BPM | 조용한 번아웃·식은 열정·막막한 현타 — 힘 빠지는 허무함 | 3:22 | 0.14 |
| `ai_music_xgb_21_scheme_exposed` | `ai_music/xgb_21_scheme_exposed.mp3` | 절제된 베이스 펄스+낮은 피치카토 · 88 BPM | 계획적 사기·함정이 서서히 드러나는 폭로 심리전 | 3:20 | 0.13 |
| `ai_music_xgb_22_ironic_reveal` | `ai_music/xgb_22_ironic_reveal.mp3` | 건조·씁쓸한 단조 피치카토+일렉 피아노 · 90 BPM | 어이없는 진실·아이러니한 반전 — 코믹 아닌 냉소 | 3:15 | 0.13 |
| `ai_music_xgb_23_tone_flip` | `ai_music/xgb_23_tone_flip.mp3` | 로우파이 피아노→서늘한 저음 패드 전환 · 80 BPM | 일상→서늘한 뒤집힘 전환형 심리전 — 과격한 드롭 없음 | 3:28 | 0.13 |
| `ai_music_xgb_24_hollow_aftermath` | `ai_music/xgb_24_hollow_aftermath.mp3` | 담담·쓸쓸한 어쿠스틱/펠트 피아노 · 72 BPM | 모든 게 끝난 뒤의 텅 빈 허탈·조용한 여운 — 희망 억지 없음 | 3:22 | 0.14 |
| `ai_music_xgb_25_upbeat_montage` | `ai_music/xgb_25_upbeat_montage.mp3` | 신나는 업비트 팝 펑크 · 신스 브라스·펑키 베이스·일렉 기타 | 장사·대박·활기찬 몽타주 — 매출 상승·손님 붐비는 활기찬 구간 | 1:31 | 0.12 |
| `ai_music_xgb_26_ironic_reality_check` | `ai_music/xgb_26_ironic_reality_check.mp3` | 자조·현실 자각·씁쓸한 헛웃음 몽타주 · 피치카토 현악·로즈 피아노·업라이트 베이스 | 자조·현실 자각·씁쓸한 헛웃음 몽타주 — 사기·실패를 깨닫고 헛웃음 나는 구간 | 1:38 | 0.10 |
| `ai_music_xgs_01_news_pulse` | `ai_music/xgs_01_news_pulse.mp3` | 뉴스·이슈 펄스 일렉트로닉 · 122 BPM | 이슈·뉴스 전개, 숫자·사실 폭로 구간 | 1:57 | 0.12 |
| `ai_music_xgs_02_bright_hook` | `ai_music/xgs_02_bright_hook.mp3` | 경쾌 오프닝 팝 · 118 BPM | 도입 훅, 밝고 통통 튀는 오프닝 | 1:58 | 0.12 |
| `ai_music_xgs_03_quirky_twist` | `ai_music/xgs_03_quirky_twist.mp3` | 코믹 피치카토 · 112 BPM | 황당 전개·반전 포인트·웃음 포인트 | 1:58 | 0.12 |

#### 케이스 404 7곡 (2026-12-22 등록 · 기존 유지)

| 트랙 id | 파일 | 성격 (manifest) | 길이 | 기본 볼륨 |
|---|---|---|---|---|
| `ai_music_case404_epic_suspense` | `ai_music/case404_epic_suspense_bgm.mp3` | Epic Suspense (웅장한 다크 시네마틱 서스펜스) | 1:59 | 0.13 |
| `ai_music_case404_trailer_choir` | `ai_music/case404_trailer_choir_bgm.mp3` | Trailer Choir & BRAAAM (다크 트레일러 · 합창 · 저음 브라스) | 1:28 | 0.11 |
| `ai_music_case404_calm_underscore` | `ai_music/case404_calm_underscore_bgm.mp3` | Calm Investigation Underscore (잔잔한 수사 언더스코어 · 펠트 피아노 · 첼로) | 2:30 | 0.14 |
| `ai_music_case404_tension_riser` | `ai_music/case404_tension_riser_bgm.mp3` | Tension Riser Build (하이라이트 빌드업 · 심박 펄스 · 16분음표 현악) | 1:43 | 0.12 |
| `ai_music_case404_dark_eerie` | `ai_music/case404_dark_eerie_bgm.mp3` | Dark Eerie Cold Case (다크 · 으스스 · 현장/냉기 앰비언스) | 1:55 | 0.13 |
| `ai_music_case404_plot_twist` | `ai_music/case404_plot_twist_cut.mp3` | Plot Twist Reveal (극단적 반전·쇼크 리빌 · 정적 후 폭발) | 0:34 | 0.12 |
| `ai_music_case404_ending_piano` | `ai_music/case404_ending_piano_bgm.mp3` | Ending Memorial Piano (엔딩 여운 · 추모 피아노 · 사건 마무리/아웃트로용) | 1:47 | 0.14 |

**삭제된 외부 곡(2026-12-24)**: 브금대통령 11곡(14~33·134·135) · lucky7(13) · YouTube Audio Library 39곡(40~62·118~133) · CC0 1.0 40곡(78~117) · 옛 Pixabay 10곡 — 태블릿 `~/tablet-render/engine/bgm` 활성 폴더·저장소 `render/bgm/` 에서 제거(백업 `~/tablet-render/backups/20261224_remove_external_bgm/`).
태블릿 휴면 AI 21곡(`34~39·63~77`, `xg-*`)은 외부 저작권이 아니라 파일만 유지(추천 풀 미참조).
옛 편 기록(`prev_episode_opening_track: "24-comedy-quirky.mp3"` 등)은 `classify_track` 이 이름으로 계속 알아보지만 추천 풀에는 없다.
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
