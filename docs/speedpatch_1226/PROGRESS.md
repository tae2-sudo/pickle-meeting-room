# 『엑스의 고백』 render_longform.py 1·2차 통합 단축 패치 — 통합 체크보드 (`PROGRESS.md`)

> 기준 시각: 2026-12-26 12:05 KST · 담당 인수: **나라(`@taeppeu7`)** — 마지(`@maji3`)·루나(`@luna65`) 토큰 소진으로 두 분 담당 파트까지 전부 인수
> 착수 조건: 태쁘님 지시 **"재랜더 안한데 그냥 바로해"** → EP18 대기 잠금 해제(8788 idle 확인 후 즉시 반영)
> 백업 접미사: `.bak_1226_pre_speedpatch` (수정 전 8788 라이브 파일)

## 0. 4인 담당 체크보드

| 담당 | 파트 | 상태 | 산출물 / 증빙 |
|---|---|---|---|
| **나라** (인수) | `display` vs `tts_text` 숫자/한자/글리프 규칙 | ✅ 완료 | `display_vs_tts_rules.md` · `check_display_tts_glyph.py` (selftest 12/12) · `render_longform.py` v1.12.0 precheck 게이트 |
| **나라** (인수) | `longform_nosub.mp4` 보존 · `720p` 최종 검수 체크리스트 | ✅ 완료 | `nosub_and_720p_qc_checklist.md` · v1.12.0 postcheck FAIL이어도 nosub 저장 시도 |
| **나라** (인수) | `changed_scenes` 전/후 비교 시트 | ✅ 완료 | `changed_scenes_diff.py` (selftest 4/4) · `--only-scenes` 시 `changed_scenes.json` 자동 기록 |
| **나라** (마지 인수) | `render_common.py` 인터페이스 조율 + `render_duo_anime.py` v1.1.0 연동 계약 + 통합 진행 관리 | ✅ 완료 | `render_common.py` v1.0.0 (selftest 11/11) · `render_common_interface.md` · 이 문서 |
| **나라** (루나 인수) | `render_common.py` + `render_longform.py` v1.12.0 본체 통합 | ✅ 완료(로컬/스테이징 검증) · 태블릿 8788 배포·GitHub 커밋 반영 | `render_longform.py` v1.12.0 · `tts_presets.json`/`tts_presets.py` v1.5.0 · 회귀 테스트 PASS |
| 수지(`@leetaehui37`) | 기존 `precheck`·`--only-scenes` 확장 연동 · `--dry-run` · 회귀 테스트 확장 · Groq 3키 검증 규격 | ⏸ 진행 중(중복 수정 금지) | 로컬 산출물만 준비 — 8788 `render_longform.py`·`render_common.py` 미수정 |
| 보리(`@taehui5`) | `~/longform_cache/scene` 통일 · LRU/여유공간 가드 · `_progress()` fps 보정 · 경량 레인/`Resume` · `540p→720p` UI/상태 푸시 | ⏸ 진행 중(중복 수정 금지) | 로컬 산출물만 준비 — 8788 `render_longform.py`·`render_common.py` 미수정 |

## 1. 최신 확정 스펙 (2026-12-26 11:36~12:00)

- [x] 목소리 변환 단계 폐지·제거 → 주인공 음성 **`gemini-3.8-flash-tts` · `Algenib` · `atempo=1.10` · `stop_silence=0.35`** 직접 사용
- [x] `tail_noise` 선절단 + TTS 직후 컷별 자동 게이트(실패 시 최대 2회 재합성)
- [x] `longform_nosub.mp4` 무자막 원본 **전 편 무조건 보존** (postcheck FAIL이어도 저장 시도)
- [x] 오류 안전장치 5종 유지 — 핵심 숫자 검증 · Gemini 2차 청취 · 시각 결함 스크리닝 · `tail_noise` · 최종 눈검수 시트
- [x] `resampler=soxr` 금지 · `-aac_coder fast` · `TP ≤ -1.0 dBTP` (현재 LOUDNORM_TP −2.0)
- [x] 검수본 `540p` 단일 통합 (`longform_final_preview540.mp4` · 별칭 `longform_qc_540p.mp4`, 480p 신설 없음)
- [x] 씬 캐시 `~/longform_cache/scene` 통일 · `manifest.json` 단일 인덱스 · 15~20GB LRU(기본 18GB) · 여유공간 하한 10~15GB(기본 12GB) · 실행 중 잡 `pin` 보호
- [x] `.tmp → os.replace` 원자 저장 · `ffmpeg concat -c copy` · 동시 워커 2 상한 유지
- [x] 8초 아웃트로 고정 세그먼트 캐시(`~/longform_cache/outro/<key>/outro.mp4`) + `-c copy` concat

## 2. 배포 파일 (8788 `~/tablet-render/engine/` · GitHub `render/`)

| 파일 | 버전 | md5 (배포 후 기입) | 비고 |
|---|---|---|---|
| `render_common.py` | 1.0.0 | `761d5639bc22bc1cdd614e955c857bdd` | 신규 · 표준 라이브러리 전용 |
| `check_display_tts_glyph.py` | 1.0.0 | `8c5fb58e232992d387c78f9b86e627a5` | 신규 · display vs tts_text · 글리프(□) |
| `changed_scenes_diff.py` | 1.0.0 | `80dcdb0218091b5c16277455032a9564` | 신규 · 변경 씬 전/후 비교 시트 |
| `render_longform.py` | 1.12.0 | `7f5b2817351e0567da531029373587d1` | v1.11.0 + 통합 단축 패치 · 백업 `.bak_1226_pre_speedpatch` |
| `tts_presets.json` | 1.5.0 | `dc8ffd433a9bb0f1583c499ccdaf4e87` | xgoback_main atempo 1.10 · stop_silence 0.35 · 변환 필드 제거 |
| `tts_presets.py` | 1.5.0 | `db279263a7e7a37b1b6e796d377264be` | 위 json 반영 · `resolve()` stop_silence 정규화 |

## 3. EP18 완료 직후 병렬 착수 순서 (참고 · 이번엔 대기 잠금 해제로 선행 반영)

1. (루나-인수 완료) 8788 백업 → `render_common.py`·`render_longform.py` v1.12.0·presets 업로드 → md5 일치 확인
2. (수지) `precheck`·`--only-scenes` 확장 · `--dry-run` · 회귀 테스트 확장 반영 (충돌 파일: 8788 `render_longform.py`·`longform_qc.py`)
3. (보리) 캐시 LRU/여유공간 가드 · `_progress()` fps 보정 · 경량 레인/`Resume` · `540p→720p` UI 푸시 반영 (충돌 파일: `render_common.py`·`tablet_render_server.py`)
4. (공통) `/health`·`render_status` 확인 → 대표 job `--dry-run`/`preview_sample` → 본 렌더 1편으로 회귀 확인 → 회의실 완료 공지

## 4. 검증 체크리스트

- [x] `render_common.py --selftest` → PASS 11/11
- [x] `check_display_tts_glyph.py --selftest` → PASS 12/12
- [x] `changed_scenes_diff.py --selftest` → PASS 4/4
- [x] `python3 -m py_compile` (render_longform.py · render_common.py · check_display_tts_glyph.py · changed_scenes_diff.py · tts_presets.py)
- [x] `render_longform.py --help` (v1.12.0)
- [x] `tests/xgoback_engine_8patch_check.py` → ALL PASS (v1.12.0 VERSION 검사 갱신)
- [x] `tests/speedpatch_1226_check.py` → ALL PASS
- [x] `tests/seedvc_guard_check.py` → 폐지 확인 검사로 대체 · PASS
- [x] `tests/presets_3tier_check.py` · `tests/longform_silent_patch_check.py` · `tests/tts_leak_guard_check.py` · `tests/tts_ko_numerals_check.py` · `tests/guide_numhl_check.py` → PASS
- [x] 8788 업로드 완료(12:04~12:05 KST) · md5 6개 일치 · `/health` `{"ok":true,"service":"tablet-render"}` · render_status `available=true` · `busy=false`
- [x] GitHub 커밋 `c6194e4a3fa26a0a5caaaa1413b43a04051e7284` (main, 13 files, 2026-12-26 12:06 KST) — GitHub main 원문 md5 3종 일치 확인
- [x] 8788 백업: `render_longform.py.bak_1226_pre_speedpatch` · `tts_presets.json.bak_1226_pre_speedpatch` · `tts_presets.py.bak_1226_pre_speedpatch`
- [x] 8788 위임 테스트: `tests_1226/speedpatch_1226_check.py` ALL PASS · `tests_1226/seedvc_guard_check.py` PASS

## 5. 회의실 공지

- 1차 (11:44 KST): `b416a713-5574-4c28-a3bd-1ac02139a186` — 마지 파트 인수 + EP18 보호 원칙 + 로컬 산출물 예고
- 2차 (11:48 KST): `6d9300f4-2298-4f56-aec8-1c95db3a7d67` — 루나도 토큰 소진 → 나라가 `render_common.py`+`render_longform.py` 본체 인수
- 3차 (배포 완료 후): 커밋 해시·md5·테스트 결과 공지 예정

- 3차 (12:06 KST): `2df4d358-cdc6-4500-8900-b54b6dcdcbf6` — 배포 완료(커밋 `c6194e4a` · md5 6종 · 테스트 PASS · 백업 경로 · 충돌 방지 요청)
