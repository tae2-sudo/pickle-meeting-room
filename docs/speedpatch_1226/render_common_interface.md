# 『엑스의 고백』 롱폼 렌더 엔진 공통 인터페이스 명세서 (`render_common_interface.md`)

- **문서 버전**: v1.0.0 (2026-12-26 확정)
- **대상 모듈**: `render_common.py` v1.0.0

---

## 1. 개요 · 모듈 배치 위치

`render_common.py`는 롱폼 렌더 엔진(`render_longform.py`, `render_duo_anime.py` 등)이 공유하는 캐시 키 생성, 매니페스트 관리, 오디오 전처리/인코딩 인자, 무자막본 보존 규격을 제공하는 공용 모듈이다. Python 표준 라이브러리만 사용한다.

| 항목 | 경로 / 값 |
| :--- | :--- |
| 로컬 엔진 폴더 | `~/tablet-render/engine/render_common.py` |
| GitHub 경로 | `render/render_common.py` |
| 의존성 | Python 표준 라이브러리 전용 |
| 자가 점검 CLI | `python3 render_common.py --selftest` |

### CLI 호출 예시

```bash
python3 render_common.py --selftest
python3 render_duo_anime.py job.json --out ./out
python3 render_duo_anime.py job.json --qc-only
python3 render_duo_anime.py --version
```

---

## 2. 상수

| 상수명 | 기본값 | 비고 |
| :--- | :--- | :--- |
| `COMMON_VERSION` | `"1.0.0"` | 공용 모듈 버전 |
| `TTS_MODEL_DEFAULT` | `"gemini-3.8-flash-tts"` | 기본 TTS 모델 |
| `TTS_VOICE_DEFAULT` | `"Algenib"` | 기본 보이스 프리셋 |
| `TTS_ATEMPO_DEFAULT` | `1.10` | 기본 배속 |
| `TTS_STOP_SILENCE_DEFAULT` | `0.35` | 무음 최대 허용 길이(초) |
| `STOP_SILENCE_DB_DEFAULT` | `-42.0` | 무음 판정 임계값(dB) |
| `AUDIO_SR` | `48000` | 오디오 샘플레이트(Hz) |
| `LOUDNORM_I` | `-14.5` | 목표 통합 라우드니스(LUFS) |
| `LOUDNORM_TP` | `-2.0` | 목표 트루 피크(dBTP, 규격: `≤ -1.0 dBTP`) |
| `LOUDNORM_LRA` | `11.0` | 목표 라우드니스 범위(LU) |
| `PREVIEW540_VF` | `"scale=960:540:flags=lanczos"` | 540p 프리뷰 비디오 필터 |
| `SCENE_CACHE_DIRNAME` | `"scene"` | 씬 캐시 하위 디렉터리명 |
| `TTS_CACHE_DIRNAME` | `"tts"` | TTS 캐시 하위 디렉터리명 |
| `MANIFEST_NAME` | `"manifest.json"` | 단일 캐시 인덱스 파일명 |
| `CACHE_LRU_MAX_GB` | `18.0` | 캐시 LRU 상한(운용 범위 15~20GB) |
| `CACHE_FREE_MIN_GB` | `12.0` | 최소 여유 디스크 하한(운용 범위 10~15GB) |
| `NOSUB_ALWAYS_KEEP` | `True` | 무자막본 무조건 보존 플래그 |

---

## 3. 공개 API

| 함수 | 시그니처 | 용도 |
| :--- | :--- | :--- |
| `sha1_short` | `sha1_short(obj_or_str, n=20) -> str` | 객체/문자열의 짧은 SHA-1 해시 반환 |
| `file_sha256` | `file_sha256(path, limit=None) -> str` | 파일 SHA-256 해시 계산 |
| `cache_root` | `cache_root(job=None) -> Path` | 캐시 루트 경로 반환(기본 `~/longform_cache`) |
| `scene_cache_dir` | `scene_cache_dir(root=None) -> Path` | `root / "scene"` 경로 반환 |
| `tts_cache_key` | `tts_cache_key(text, voice, model=None, atempo=1.10, stop_silence=0.35, style="", engine="gemini", clean=False, channel="", temperature=None, batch=1) -> str` | 원문 sha256 + 보이스 프리셋 + 배속 복합 키 생성 |
| `scene_cache_key` | `scene_cache_key(engine_version, w, h, fps, preset="", encoder="", scene_gap=0.0, sub_style="", font="", asset_sha="", extra=None) -> str` | 엔진버전+해상도+프리셋+인코더+fps+scene_gap+sub_style+폰트+자산 sha256 기반 씬 캐시 키 |
| `atomic_write_json` | `atomic_write_json(path, obj)` | `.tmp → os.replace` 원자적 JSON 저장 |
| `atomic_put_file` | `atomic_put_file(src, dst)` | 원자적 파일 배치 |
| `manifest_path` | `manifest_path(root)` | `manifest.json` 경로 반환 |
| `manifest_load` | `manifest_load(root)` | 매니페스트 로드 |
| `manifest_save` | `manifest_save(root, man)` | 매니페스트 원자적 저장 |
| `manifest_register` | `manifest_register(root, kind, key, rel_dir, size_bytes=0, pinned_by=None, notes=None)` | 캐시 엔트리 등록 |
| `manifest_touch` | `manifest_touch(root, kind, key)` | 엔트리 `last_used` 갱신 |
| `manifest_pin` | `manifest_pin(root, keys, job_id)` | 실행 중 잡 기준 엔트리 pin 설정 |
| `manifest_unpin` | `manifest_unpin(root, job_id)` | 잡 종료 시 pin 해제 |
| `manifest_prune` | `manifest_prune(root, max_gb=18.0, free_min_gb=12.0, keep_keys=None) -> dict` | LRU/여유 공간 기준 정리(pinned·`keep_keys` 제외) |
| `build_aac_args` | `build_aac_args(bitrate="192k") -> list` | `-c:a aac -aac_coder fast -b:a ... -ar 48000 -ac 2` 인자 생성 |
| `assert_no_soxr` | `assert_no_soxr(cmd_or_str)` | `resampler=soxr` 포함 여부 검증 및 차단 |
| `apply_atempo` | `apply_atempo(wav_path, speed) -> bool` | WAV 파일 배속 변환 적용 |
| `stop_silence_trim` | `stop_silence_trim(wav_path, max_silence=0.35, threshold_db=-42.0) -> dict` | 장시간 무음 구간 트림 |
| `tts_cut_gate` | `tts_cut_gate(wav_path, min_s=0.25, peak_floor_db=-55.0) -> dict` | 컷별 최소 길이 및 피크 플로어 품질 게이트 |
| `write_changed_scenes_manifest` | `write_changed_scenes_manifest(out_dir, changed) -> Path` | `<out_dir>/changed_scenes.json` 기록 |
| `outro_cache_key` | `outro_cache_key(outro_sha, w, h, fps, vargs, aargs) -> str` | 아웃트로 고정 세그먼트 캐시 키 생성 |
| `cached_outro_segment` | `cached_outro_segment(outro_path, w, h, fps, work, root=None, vargs=None, aargs=None) -> Path` | 캐시된 아웃트로 세그먼트 반환/생성 |
| `ensure_nosub` | `ensure_nosub(out_dir) -> Path` | 무자막본 출력 경로 규격 반환 |
| `nosub_guard` | `nosub_guard(out_dir, min_bytes=10000) -> dict` | 무자막본 파일 존재 및 최소 크기 검증 |

---

## 4. 캐시 디렉터리 · `manifest.json` 스키마 · LRU/pin 규칙

- **기본 캐시 루트**: `~/longform_cache`
- **하위 디렉터리**: `scene/`(`SCENE_CACHE_DIRNAME`), `tts/`(`TTS_CACHE_DIRNAME`)
- **단일 인덱스**: `~/longform_cache/manifest.json`

```json
{
  "version": 1,
  "updated_at": "...",
  "entries": {
    "scene:<key>": {
      "kind": "scene",
      "key": "<key>",
      "dir": "...",
      "created_at": "...",
      "last_used": "...",
      "size_bytes": 0,
      "pinned_by": null,
      "notes": null
    },
    "tts:<key>": {},
    "outro:<key>": {}
  }
}
```

### LRU / pin 및 저장 규칙

- 실행 중 잡은 `pinned_by=job_id`로 `manifest_pin` 처리하며, 종료 시 `manifest_unpin`으로 해제한다.
- `manifest_prune(root, max_gb=18.0, free_min_gb=12.0, keep_keys=None)`은 `pinned_by`가 설정된 항목과 `keep_keys` 항목을 **절대 삭제하지 않는다**.
- 모든 매니페스트 저장은 `.tmp → os.replace` 원자적 교체 방식을 사용한다.

---

## 5. 오디오 파이프라인 순서

1. **TTS 합성** (`gemini-3.8-flash-tts`, `Algenib`)
2. **컷 게이트** (`tts_cut_gate(wav_path, min_s=0.25, peak_floor_db=-55.0)`)
3. **무음 트림** (`stop_silence_trim(wav_path, max_silence=0.35, threshold_db=-42.0)`)
4. **배속 적용** (`apply_atempo(wav_path, speed=1.10)`)
5. **tail_noise** 처리
6. **믹스** (대사 / BGM 덕킹)
7. **loudnorm** (`I=-14.5`, `TP=-2.0`, `LRA=11.0`, `TP ≤ -1.0 dBTP` 준수)

- 인코딩 인자는 `build_aac_args`를 사용하며 `-aac_coder fast`를 강제하고 `resampler=soxr` 사용을 금지한다.

---

## 6. `render_longform.py` v1.12.0 변경 요약 (v1.11.0 → v1.12.0)

| 항목 | v1.11.0 | v1.12.0 |
| :--- | :--- | :--- |
| 기본 상수 소스 | 내부 정의 | `render_common` 참조(미존재 시 자체 기본값 폴백) |
| 기본 보이스/속도/무음 | 내부 기본값 | `ko-KR-Chirp3-HD-Algenib`, `speed=1.10`, `stop_silence=0.35` |
| TTS 후처리/재합성 | 단순 처리 | 컷별 `tts_cut_gate` → `stop_silence_trim(0.35)` → `apply_atempo(1.10)` → 실패 시 최대 2회 재합성 |
| 씬 캐시 키 | 자체 키 | `scene_cache_key` 사용 (`threading` 없음, 동시 워커 2 상한 유지) |
| 매니페스트/원자성 | 개별 처리 | `manifest_register`/`pin`/`unpin`/`prune`, `.tmp → mv` 원자 저장, `ffmpeg concat -c copy` 유지 |
| 무자막본 보존 | 선택적 | `longform_nosub.mp4` 무조건 보존(비활성화 옵션 없음, postcheck FAIL이어도 저장 시도) |
| 8초 아웃트로 | 매회 인코딩 | `cached_outro_segment` 고정 세그먼트 캐시 후 concat |
| Precheck 게이트 | 없음 | `check_display_tts_glyph.audit_job(job, font_path=...)` 추가, FAIL 시 exit 2 |
| 오디오/안전장치 | 기존 유지 | 오류 안전장치 5종 유지, `resampler=soxr` 금지, `-aac_coder fast`, `TP ≤ -1.0 dBTP` |

---

## 7. `render_duo_anime.py` v1.1.0 연동 계약

이번 배포에서는 코드 무수정이며 아래 연동 계약만 확정한다.

| 항목 | 규격 |
| :--- | :--- |
| 식별자 / 로그 | `SERVICE="duo-anime"`, `VERSION="1.1.0"`, 진행 로그 `[longform] pct=N` |
| CLI / 환경변수 | `python3 render_duo_anime.py job.json [--out DIR] [--qc-only] [--selftest] [--version]`, `OUT_DIR` |
| 출력 파일 | `OUT_DIR/longform_final.mp4` (1280x720@24 H.264+AAC 48k, -14.0 LUFS / TP -1.1), `duo_manifest.json`, `qc_report.json`, `frame_sheet.jpg`, `thumb.png` |
| 자막/오디오 규칙 | 화면 자막 = scene `text`(1줄 자동 분할 `split_cues`, `sub_cues` 병합 금지), 음성 = scene `audio` 파일 경로(`speech_sync` 기본 `true`, RMS 발화 시작·끝만 배치), `bgm_segments`(track/start/end/volume_db/fade_in/fade_out, 덕킹) |
| (1) TTS 생성/기록 | `render_common`의 `tts_cache_key`·`tts_cut_gate`·`stop_silence_trim`·`apply_atempo`로 오디오 생성, `Algenib`·`atempo=1.10`·`stop_silence=0.35` 스펙을 `duo_manifest.json["tts_spec"]`에 기록 |
| (2) 캐시 공유 | `~/longform_cache` 공유, `manifest_register(kind="tts")` 호출 |
| (3) 버전 기록 | `duo_manifest.json`에 `common_version` 필드 기록 |
| (4) Display 규칙 | `text` display는 `check_display_tts_glyph` 규칙(R1·R2·R4·R5) 준수 |
| (5) 오디오 인코딩 | `build_aac_args`·`-aac_coder fast`, `soxr` 금지, loudness `TP ≤ -1.0 dBTP` |
| (6) 무자막본 경로 | v1.2.0에서 `longform_nosub.mp4` 추가 예정, 경로 규격은 `render_common.ensure_nosub(out_dir)` |

---

## 8. 폐지 안내

**목소리 변환 단계 없음** — `Algenib` · `atempo=1.10` · `stop_silence=0.35` 직접 사용.
