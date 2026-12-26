# 『엑스의 고백』 롱폼 렌더 엔진 규칙 명세서 (`display_vs_tts_rules.md`)

## 1. 목적과 한 줄 요약
**자막(`display`)은 눈으로 읽는 숫자, TTS(`tts_text`)는 읽는 소리.**

화면에 그려지는 자막은 가독성을 위해 아라비아 숫자와 단위(예: `18만 원`, `15%`)를 사용하고, 음성 합성 입력은 정확한 발음을 위해 한글 독음(예: `십팔만 원`)을 사용한다. 두 필드의 역할과 규칙을 분리·검증하여 자막 표기 오류, 오독, 줄바꿈 파손, 폰트 깨짐(□)을 렌더 전에 차단한다.

---

## 2. 필드 역할표 (`job.json` 장면 단위)

| 필드 | 역할 | 검사 여부 | 비고 |
| --- | --- | --- | --- |
| `text`, `subtitle`, `sub_text` | 화면 표시 자막 (`display`) | **필수** (R1, R2, R5, R6) | 1줄 자동 분할(2줄 스택 금지), 숫자·금액·단위 `#FFD400` 강조 |
| `sub_cues[]` | 순차 1줄 자막 큐 (`display`) | **필수** (R1, R2, R4, R5) | 실제 화면 폭 기준 분할 (720p `sub_scale` 1.19 → 53px, `max_w` 998px) |
| `tts_text` (`say`, `narration`, `tts`) | TTS 음성 합성 입력 | **필수** (R2, R3, R6) | 한글 독음 정상. 미지정 시 `text`의 아라비아 숫자를 자동 변환(`tts_ko_numerals.py`, `auto_tts_numbers` 기본 `true`) |

---

## 3. 규칙 R1~R6

| 규칙 ID | 판정 | 검출 예시 (FAIL / WARN) | 허용 예시 (PASS) | 구현 함수 |
| --- | --- | --- | --- | --- |
| **R1** display 한글 수사/단위 금지 | **FAIL** (`hangul_number`) | `사억`, `십팔만 원`, `오 퍼센트`, `아흔 대`, `열 달`, `천 원` | `4억 8천만 원`, `18만 원`, `15%`, `90대`, `46살`, `1,500원`, `3.5%` | `check_display_tts_glyph.py` |
| **R2** 한자 잔여 금지 | **FAIL** | `display`·`tts_text` 내 한자(`U+4E00~U+9FFF` 등) 포함 | 한글·아라비아 숫자·허용 기호만 사용 | `check_display_tts_glyph.py` |
| **R3** `tts_text` 아라비아 숫자 | **WARN** | `tts_text` 내 `18만 원`, `15%` 등 | `십팔만 원`, `십오 퍼센트` (엔진 자동 변환 대상이므로 차단 안 함) | `check_display_tts_glyph.py` |
| **R4** 숫자/단위 분할 금지 | **FAIL** | 큐 경계에서 숫자+배수와 단위가 분리됨, 숫자 토큰 쪼개짐 | 숫자와 단위가 동일 큐에 묶임 | `check_display_tts_glyph.py` |
| **R5** 폰트 글리프(□) 차단 | **FAIL** | 렌더 폰트 `cmap`에 없는 문자 포함 | `Pretendard-Bold.otf` 등 렌더 폰트로 정상 출력되는 문자 | `check_display_tts_glyph.py` |
| **R6** `display`↔`tts_text` 숫자 값 일치 | **FAIL** | `18만 원` ↔ `이십팔만 원` | `18만 원` ↔ `십팔만 원` | `check_display_tts_glyph.py` |

> **R1 오탐 방지**: 일반 단어(`사람`, `만약`, `원래`, `오래`, `천천히`, `백지`, `십자가`, `하나도`, `팔짱`, `일부`, `사정`)는 검출하지 않는다(오탐 0).

---

## 4. 숫자 표기·단위 규칙과 분할 규칙 상세

순차 큐(`sub_cues[]`)에서 앞 큐가 숫자(또는 `18만` 같은 숫자+배수)로 끝나고 다음 큐가 단위(`원`, `%`, `퍼센트`, `개`, `명`, `살`, `번`, `년`, `월`, `일`, `시간`, `분`, `초`, `회`, `편`, `도`, `위`, `배`, `개월`, `층`, `호` 등)로 시작하거나, 숫자 토큰 자체가 경계에서 쪼개지면 **FAIL** 처리한다.

| 구분 | 나쁜 예 (FAIL) | 좋은 예 (PASS) |
| --- | --- | --- |
| 금액 표기 (R1) | `display`: `십팔만 원을 건넸다` | `display`: `18만 원을 건넸다` / `tts_text`: `십팔만 원을 건넸다` |
| 비율 표기 (R1) | `display`: `오 퍼센트만 남았다` | `display`: `5%만 남았다` (또는 `3.5%`) |
| 나이·세대 (R1) | `display`: `아흔 대의 어르신` | `display`: `90대의 어르신`, `46살` |
| 큐 경계 단위 분리 (R4) | `[ "총 18만" / "원을 모았다" ]` | `[ "총 18만 원을" / "모았다" ]` |
| 큐 경계 숫자 분리 (R4) | `[ "가격은 1," / "500원입니다" ]` | `[ "가격은 1,500원" / "입니다" ]` |
| 값 불일치 (R6) | `display`: `18만 원` ↔ `tts_text`: `이십팔만 원` | `display`: `18만 원` ↔ `tts_text`: `십팔만 원` |

---

## 5. 폰트 글리프 점검 방법 (R5)
- **대상 폰트**: 렌더 폰트 경로(`font_path`, 기본 `Pretendard-Bold.otf` 등).
- **검사 우선순위**:
  1. `fontTools` 우선: 폰트 `cmap` 테이블에 `display` 모든 문자가 존재하는지 확인. 없으면 **FAIL**.
  2. `fontTools` 미설치 시: `PIL` 마스크 비교로 누락 글리프(□) 검출.
  3. 둘 다 없으면 `skipped` 처리.

---

## 6. 엔진 반영 위치

- **`render_longform.py` (v1.11.0 → v1.12.0)**: 렌더 시작 시 기존 한글 숫자 precheck 게이트와 함께 `check_display_tts_glyph.audit_job(job, font_path=...)`를 실행한다. **FAIL 발생 시 `exit 2`로 렌더를 중단**한다.
- **`check_display_tts_glyph.py` CLI 사용법**:
```bash
python3 check_display_tts_glyph.py job.json
python3 check_display_tts_glyph.py job.json --font Pretendard-Bold.otf
```

---

## 7. 예외·운영 규칙
- **한글 숫자 예외**: `--allow-hangul-numbers` 플래그 또는 `job.json`의 `allow_hangul_numbers: true`는 불가피한 경우에만 사용한다.
- **예외 없음**: R2(한자 잔여), R4(숫자/단위 분할), R5(폰트 글리프 누락)는 예외를 두지 않는다.
- **오류 안전장치 5종**: 핵심 숫자 검증 · Gemini 2차 청취 · 시각 결함 스크리닝 · `tail_noise` · 최종 눈검수 시트.

---

## 8. 참고: 목소리 확정 스펙
2026-12-26 확정: 주인공 음성 `gemini-3.8-flash-tts` · `Algenib` · `atempo=1.10` · `stop_silence=0.35` 직접 사용 (변환 단계 없음, `tail_noise` 선절단·컷별 자동 게이트 유지, 엔진 기본값 `ko-KR-Chirp3-HD-Algenib` / `speed` 1.10).