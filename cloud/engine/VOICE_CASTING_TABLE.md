# 🎙️ VOICE_CASTING_TABLE — 캐릭터 나이·직업·성별별 보이스 캐스팅 표 (B6 / P11)

> 기준: 2026-12-30 · 태블릿 라이브 `longform_qc.py v2.8.0` (`VOICE_GENDER_AGE` 30종) · `tts_presets.json v1.5.0` · `tts_presets.py v1.5.0`
> 트랙2 반영분: `longform_qc.py v2.9.0-track2` — `algieba` 를 `mature` 로 재분류(B6 사용자 확정: **Algieba = 70대 노년 남성**) · 문서 `VOICE_CASTING_TABLE.md` 신설.
> 원칙: **표시(자막) = 아라비아 숫자 / 발음(TTS) = 한글 수사** · 음색·톤은 확정 프리셋 고정 · 채널 규칙은 하단 §5.

---

## 1. 채널별 확정 프리셋 (tts_presets.json v1.5.0 — 변경 금지)

| 프리셋 | 채널/용도 | 보이스 | 모델 | atempo | stop_silence | 스타일 파일 | 비고 |
|---|---|---|---|---:|---:|---|---|
| `xgoback_main` (기본) | 『엑스의 고백』 메인 내레이션·이나락 | **Algenib** (남성·40대 중후) | `gemini-3.8-flash-tts` | **1.10** | 0.35 | `tts_styles/xgoback_algenib_haera.txt` | 2026-12-26 확정 · `atempo 1.10` 은 하한(그 미만 금지) |
| `xgoback_save` | 『엑스의 고백』 세이브/백업 | **Fenrir** (남성·성인) | `gemini-3.8-flash-tts` | 1.25 | 0.55 | `tts_styles/fenrir_haera_save.txt` | 백업용 |
| `blend_baeksutal` | 주인공 전용 음색(백수탈 톤) | **Puck** (남성·젊음) | `gemini-2.5-flash-preview-tts` | 1.00 | 0.55 | `tts_styles/puck_baeksutal_act.txt` | `temperature 1.0` · `check_voice_age_match` 검사 제외(확정값) |
| `blend_baeksutal_38` | 같은 Puck, 3.8 시험 | **Puck** | `gemini-3.8-flash-tts` | 1.00 | 0.55 | `tts_styles/puck_baeksutal_act.txt` | `speech_metadata.style` 분리 · BGM 기본 끔 · 검사 제외 |
| `case404_main` | **『케이스 404』 고정** | **Rasalgethi** (남성·중후) | `gemini-2.5-flash-preview-tts` | **1.15** | 0.55 | `tts_styles/case404_rasalgethi.txt` | 케이스 404 는 Rasalgethi 고정 유지 (교체 금지) |

- `tts_presets.py` 별칭: `main`/`메인`/`algenib`→`xgoback_main` · `save`/`fenrir`→`xgoback_save` · `blend`/`백수탈`→`blend_baeksutal` · `blend38`→`blend_baeksutal_38` · `case404`/`rasalgethi`→`case404_main`
- `tts_presets.json` 의 `voice` 허용값(프리셋 화이트리스트): `Algenib` · `Fenrir` · `Puck` · `Rasalgethi` (그 외 보이스는 씬 단위 `voice` 직접 지정 — §2·§3 표 참조)

---

## 2. 나이·직업·성별 캐스팅 표 (사용자 확정 우선)

| 나이대 | 성별 | 직업·역할 예시 | 1순위 보이스 | 대안 | 프리셋/atempo | 근거·메모 |
|---|---|---|---|---|---|---|
| **70대+** | 남 | 노년 건물주·은퇴자·원로·증인 | **Algieba** | Charon · Orus · Rasalgethi | 씬 `voice` 직접 · atempo 1.10~1.15 | **2026-12-30 사용자 확정: Algieba = 70대** (엔진 분류도 `mature` 로 수정) |
| 70대+ | 여 | 노년 할머니·원로 | Kore · Gacrux | Sulafat · Achernar | 씬 `voice` 직접 | 차분한 여성(mature) |
| **50~60대** | 남 | 중년 사장·부장·권력자·스님 | **Charon** · **Orus** | Rasalgethi · Algenib | 씬 `voice` 직접 | `mature` 남성 |
| 50~60대 | 여 | 중년 여성·사모님·원장 | **Kore** · **Gacrux** | Sulafat · Achernar | 씬 `voice` 직접 | `mature` 여성 |
| **40대** | 남 | 주인공·자영업자·내레이터 (『엑스의 고백』) | **Algenib** | Charon · Orus | `xgoback_main` · **atempo 1.10** | 사용자 확정: **Algenib = 40대** · 주인공 고정 톤 |
| 40대 | 남 | 『케이스 404』 다큐 내레이터 | **Rasalgethi** | — | `case404_main` · **atempo 1.15** | 케이스 404 고정(교체 금지) |
| 40대 | 여 | 중년 여성·워킹맘·사장 | Sulafat · Achernar | Kore · Gacrux | 씬 `voice` 직접 | `mature` 여성 |
| **30대** | 남 | 회사원·기자·형사·동료 | Fenrir · Enceladus | Iapetus · Umbriel · Alnilam | 씬 `voice` 직접 | `adult` 남성 |
| 30대 | 여 | 직장인·기자·간호사 | Callirrhoe · Autonoe | Despina · Erinome · Laomedeia | 씬 `voice` 직접 | `adult` 여성 |
| **20대** | 남 | 공시생·알바생·청년 조연·동생 | **Puck** | Fenrir | 씬 `voice` 직접 (주인공이면 `blend_baeksutal`) | `young` 남성 — 40대+ 배역에 쓰면 FAIL |
| 20대 | 여 | 대학생·스태프·친구 | **Aoede** · **Leda** | Zephyr | 씬 `voice` 직접 | `young` 여성 — 40대+ 배역에 쓰면 FAIL |
| 10대 후반~20대 | 남/여 | 아르바이트·단역·학생 | Puck / Aoede · Leda | Zephyr | 씬 `voice` 직접 | `young` |

> **직업별 기본값 요약**: 내레이션·다큐 = Rasalgethi(케이스404) / Algenib(엑스의 고백) · 40대 주인공 = Algenib · 70대 어른 = Algieba · 50~60대 권력자 = Charon·Orus · 중년 여성 = Kore·Gacrux · 20대 조연 = Puck(남)/Aoede·Leda(여) · 30대 조연 = Fenrir·Enceladus(남)/Callirrhoe·Autonoe(여).

---

## 3. Gemini TTS 보이스 30종 분류표 (`longform_qc.VOICE_GENDER_AGE`)

| 성별 | 톤 밴드 | 보이스 (30종) | 나이대 매핑 |
|---|---|---|---|
| 남성 `male` | `young` (젊음) | `Puck` | ~20대 |
| 남성 | `adult` (성인) | `Fenrir` · `Enceladus` · `Iapetus` · `Umbriel` · `Alnilam` · `Schedar` · `Achird` · `Zubenelgenubi` · `Sadachbia` · `Sadaltager` | 20대 후반~30대, 40대 경계 |
| 남성 | `mature` (중후) | `Charon` · `Orus` · `Algenib` · `Rasalgethi` · **`Algieba`**(70대 · 2026-12-30 재분류) | 40대~70대 |
| 여성 `female` | `young` (젊음) | `Leda` · `Aoede` · `Zephyr` | ~20대 |
| 여성 | `adult` (성인) | `Callirrhoe` · `Autonoe` · `Despina` · `Erinome` · `Laomedeia` · `Pulcherrima` · `Vindemiatrix` | 20대 후반~30대 |
| 여성 | `mature` (차분) | `Kore` · `Sulafat` · `Gacrux` · `Achernar` | 40대~60대+ |

- `voice` 표기는 `Algenib` · `gemini:gemini-3.8-flash-tts:Aoede` · `ko-KR-Chirp3-HD-Algenib` 모두 마지막 이름으로 판별(`_voice_name`).
- 분류표에 없는 보이스는 `check_voice_age_match` 가 '검사 생략' INFO 로 남긴다(오탐 없음).

---

## 4. `check_voice_age_match` 규칙 (precheck 기본 실행)

| 조건 | 판정 | 메시지 |
|---|---|---|
| 성별 역전(남성 배역 ← 여성 보이스 / 반대) | **FAIL** | `voice_gender_mismatch` |
| **40대 이상** 배역 ← 젊은 보이스(`Puck`·`Aoede`·`Leda`·`Zephyr`) | **FAIL** | `voice_age_mismatch` |
| 35세 이하 배역 ← 중후한 보이스(`mature`) | WARN | 의도한 배역인지 확인 |
| **60대 이상** 배역 ← 성인 톤(`adult`) | WARN | 중후한 보이스 권장 |
| `tts_preset` 이 `blend_baeksutal` / `blend_baeksutal_38` (주인공 확정값) | 검사 제외 | 오탐 금지 |
| `job.allow_voice_age_mismatch: true` | SKIP | 전체 예외 |

- 배역 메타는 `job.character` · `job.characters` · `cast` · `speakers` · `speaker_meta` · `voice_cast` · `roles` 에서 읽는다(`age`/`나이`, `gender`/`성별`, `voice`, `tts_preset`).
- 70대 배역에는 **Algieba → `mature`** 이므로 WARN 없이 통과한다. 60대+에 `adult`(예: Fenrir) 를 쓰면 WARN → `Algieba`/`Charon`/`Orus` 로 교체.
- 예외/오탐: 『엑스의 고백』 주인공은 `xgoback_main`(Algenib) 또는 `blend_baeksutal`(Puck) 확정값 → `blend_*` preset 은 검사 제외.

---

## 5. 검증·사용

```bash
# 프리셋 dry-run
python3 tts_presets.py list
python3 tts_presets.py show xgoback_main      # voice=Algenib · atempo 1.10
# 잡 JSON 의 voice/나이 검증 (precheck)
python3 longform_qc.py precheck --job job.json
```

```json
// job 예시 — 70대 건물주 배역에 Algieba 지정
"characters": {
  "김 사장": {"age": 72, "gender": "male", "role": "건물주", "voice": "Algieba"}
}
```

---

## 6. 기계 검증용 요약 JSON (테스트 `test_track2.py` 가 파싱)

```json
{
  "version": "1.0.0",
  "date": "2026-12-30",
  "presets": {
    "xgoback_main": {"voice": "Algenib", "age_band": "40s", "atempo": 1.10},
    "xgoback_save": {"voice": "Fenrir", "age_band": "30s", "atempo": 1.25},
    "blend_baeksutal": {"voice": "Puck", "age_band": "20s", "atempo": 1.00},
    "blend_baeksutal_38": {"voice": "Puck", "age_band": "20s", "atempo": 1.00},
    "case404_main": {"voice": "Rasalgethi", "age_band": "40s", "atempo": 1.15, "fixed_channel": "case404"}
  },
  "casting_rules": [
    {"age_min": 70, "gender": "male", "primary": "Algieba", "alternatives": ["Charon", "Orus", "Rasalgethi"]},
    {"age_min": 40, "age_max": 49, "gender": "male", "primary": "Algenib", "alternatives": ["Charon", "Orus"]},
    {"age_min": 50, "age_max": 69, "gender": "male", "primary": "Charon", "alternatives": ["Orus", "Rasalgethi"]},
    {"age_min": 40, "gender": "female", "primary": "Kore", "alternatives": ["Gacrux", "Sulafat", "Achernar"]},
    {"age_min": 20, "age_max": 39, "gender": "male", "primary": "Fenrir", "alternatives": ["Enceladus", "Iapetus"]},
    {"age_min": 20, "age_max": 39, "gender": "female", "primary": "Callirrhoe", "alternatives": ["Autonoe", "Despina"]},
    {"age_max": 29, "gender": "male", "primary": "Puck", "alternatives": ["Fenrir"]},
    {"age_max": 29, "gender": "female", "primary": "Aoede", "alternatives": ["Leda", "Zephyr"]}
  ],
  "channel_fixed": {"case404": "Rasalgethi", "xgoback": "Algenib"},
  "special_voices": {"Algieba": "70s_male", "Algenib": "40s_male", "Rasalgethi": "case404_narrator"}
}
```

---

## 7. 변경 이력

- **2026-12-30 (트랙2 · B6/P11)**: 문서 신설 · `longform_qc.VOICE_GENDER_AGE["algieba"]` 를 `adult`→`mature` 로 재분류(70대 확정 반영).
- 참고: `tts_presets.json` 은 이번 트랙에서 수정하지 않았다(보존 대상: `xgoback_main` Algenib·1.10 / `case404_main` Rasalgethi·1.15 고정). 허용 보이스 화이트리스트 검증은 `longform_qc.VOICE_GENDER_AGE`(30종) 를 단일 기준으로 쓴다.
