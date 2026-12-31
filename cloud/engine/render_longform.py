#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""롱폼(16:9) 렌더 엔진 v1.17.0-track1 — 태블릿 8788 워커용.

v1.17.0-track1 (2026-12-30) — 통합 마스터 패치 트랙1 (render_longform + render_common 코어 12건)
    · A1  TTS 캐시 키에서 speed 분리 — base WAV(atempo 전)를 캐시에 보존하고 speed 만 바뀌면
          로컬 ffmpeg atempo 파생 WAV(tts_sXX.XXX.wav)만 1초 내 재생성(재합성 0회).
          키 버전(v3) bump 로 구 캐시는 구 키(legacy) 조회로 무손실 재사용.
    · A2+D1 --only-cuts/--only-scenes 부분 재렌더 + concat 전 probe 호환 검사 — 코덱·해상도·fps·
          픽셀포맷·오디오 파라미터가 모두 일치할 때만 -c:v copy, 불일치 시 자동 재인코딩 폴백
          (qc_report["concat_fallback"]).
    · A3  40키 병렬 사전 합성(동시 4~6워커 · 라운드로빈 키 풀 · 65s RPM 쿨다운 · 지수 백오프)
          + 하드 캡: 컷당 최대 2테이크 · 편당 총 110회(치명 FAIL 컷만 --allow-extra-take 예외).
    · A4  --remux-only — 오디오·메타만 바뀔 때 -c:v copy 재먹싱(번인 자막·UI·필터 변경은 exit 2 거부).
    · A5  8765 전송 청크 최적화 헬퍼(render_common.tablet_chunked_download/tablet_upload_file) +
          -aac_coder fast 기본 자가점검.
    · B1  일괄 speed < 1.10 precheck ERROR(Algenib 1.10 허용) + 저속 말투 지시문 어휘 차단.
    · B2  scene 캐시 meta 에 blink_closed_frames/mouth_open_frames 저장 — 캐시 히트 시 qc_report 실적 복원.
    · B4  half 3단 잔재 완전 제거 — 2단(닫힘↔열림) 고정 · 레거시 *_mouth_half 파일 무시+WARN · codeopts v=3.
    · B5  눈 검출 실패 자동 FAIL(precheck) + closed_patch 수동 옵션 정식 지원(경로/좌표).
    · E1  오디오 속도 변경 시 mouth_open RMS 자동 재계산 — scene 캐시 키에 timing_hash 포함.
    · E2  입 타이밍만 바뀐 재렌더 + 동일 오디오(pcm md5 일치) 시 컷별 ASR 누수 게이트 자동 스킵.
    · E5  입 패치·얼굴 ROI 피부색 누출 자동 검출·차단 게이트(S08·S35 살색/간판 글씨 오추출 차단).

v1.16.0 (2026-12-30) — 3대 재발방지 패치 (EP21 「무인 스터디카페」 실측 기반)
    · ① 오디오 경계 클릭 방지 강제 — fade_pcm16 이 DC(평균)를 빼고 코사인 페이드 인 20ms /
      아웃 40ms 로 양끝을 0 에 닿게 하고, concat_wavs 가 컷마다 순수 0 무음 패드(앞 15ms·뒤 30ms)를
      더 붙인다. auto_trim(끝무음 트림)이 활성 파형을 깎아도 경계가 계단처럼 튀지 않는다.
      조립 직후 narration PCM 경계를 실측해 LAST_CONCAT_EDGE_REPORT · QCCTX["audio_edge"] 에 남기고
      postcheck 가 `_audio_edge_engine` 으로 받아 남은 클릭을 FAIL 처리한다. 화자별 활성 RMS 편차도
      QCCTX["cast_loudness"] 로 실측해 postcheck 에 넘긴다.
    · ② Gate 3 립싱크·눈 깜빡임 누락 — longform_qc v2.8.0 precheck/postcheck 가 char:"none"
      대사 컷에 mouth_open/eyes_closed 패치·엔진 코드 입·눈이 0건이면 FAIL 로 차단한다
      (job "allow_static_mouth": true 만 WARN). postcheck 에 엔진 mouth_code·blink_code 실적을 넘긴다.
    · ③ 다인(투샷 이상) 컷 캐릭터 비율 메타(cast_scale · cast_ratio_ref) 검증도 longform_qc v2.8.0.
    · 서버 화이트리스트(tablet_render_server.py)에 allow_static_mouth · cast_scale · cast_ratio_ref 등 통과 추가.

v1.14.0 (2026-12-29) — 무손실 고속화 패치 (inline 자막 기본 · zoompan 직통 · 3워커 병렬 · 라우드니스 통합)
    · subtitle_pass 기본 "inline" — 2세대 인코딩 열화 0. 직통 컷(char none · push/out/pull/hold)은 한 ffmpeg 그래프에서
      zoompan 1회 → split=2 → [ns] 무자막(1세대) / [sb] cue PNG overlay 자막(1세대) 동시 출력.
      Pillow 컷(parts/폴백)은 프레임 1회 작성 → composite_region 으로 자막/무자막 1세대 동시 출력 + P3 리사이즈 캐시.
      선택 옵션 subtitle_pass="overlay"(또는 base_cache/reuse_base): base 클립만 굽고 마지막에 burn_subtitles_overlay() 1패스.
    · 장면 병렬 워커 — ProcessPoolExecutor 기본 3워커(1..4 · /proc/meminfo 메모리 가드 · 인코드 -threads 2 · enc_tag 키 포함).
      워커는 fork 로 render() 지역 상태를 물려받고, 로그·QCCTX 는 반환값으로 받아 메인이 장면 순서대로 병합한다.
      원자 저장 scene.tmp.<pid>.mp4 → os.replace, meta.json 원자 쓰기(tmp → os.replace), manifest 는 메인에서만 등록.
    · 패리티 게이트 — 직통 컷은 hold 비트 동일(MAE<0.01) · 이동 컷 median PSNR≥36 dB · median MAE≤2.0 · max MAE≤4.0.
      미달·오류 시 자동 Pillow 폴백(meta.json·qc_report.json["ff_direct"] 에 기록) · ff_direct="off"|"strict" 옵션 유지.
    · encode_speed — normal(libx264 veryfast crf20) 기본 고정. hw/fast 요청은 WARN 후 normal 강제(allow_hw_encoder is True 만 예외).
    · finalize_loudness(mp4, job, tag) — LUFS/TP 통합 보정: 측정 1회 → 필요 시 1회 인코드(volume + alimiter attack=1) →
      보정 최대 1회 · 동일 명령 반복 금지 · 단조 개선 가드. normalize_loudness/autoheal_loudness 는 호환 래퍼.
    · render_common.py v1.4.0 연동 — manifest_lock(fcntl.flock 재진입 락) · manifest 읽기-수정-쓰기 락 내 실행.

v1.13.5 (2026-12-28) — Gemini TTS 키 풀 20 → 30 확장 (4forleaf 1~10 = GEMINI_TTS_KEY_21..30)
    · `_acting_tts_keys()`: GEMINI_TTS_KEY · GEMINI_TTS_KEY_2..30 순으로 읽고 중복 키 1회 · 키 없음 오류 문구 1~30.
    · 태블릿 env.sh 30키 반영(12-28 05:26 회의실 공지 be358f07) — 연기 게이트 로직·기준값은 v1.13.4 그대로.

v1.13.4 (2026-12-28) — gemini-3.8-* 전용 `tts_style_mode=speech_metadata` 정식 허용 (render_common v1.3.0)
    · 근거: EP18 v6 프로브(`work/ep18_v6_probe/PROBE_REPORT.md`) — 3.8-flash-tts 는 `prompt_inline`
      5/5 전부 지시문 낭독(LEAK), `speech_metadata.style`(짧은 한글) + `text`=대사만은 3/3 CLEAN.
    · `style_mode=speech_metadata` 는 모델이 `gemini-3.8-*` 인 경우에만 정식 허용 — 2.5 모델은
      여전히 `prompt_inline` 필수(2.5 + speech_metadata 는 exit 2).
    · speech_metadata 허용 조건(render_common.acting_sidecar_problems): tts_style 비어있지 않음 +
      짧은 한글 스타일 길이 상한(공백 정규화 후 ≤80자 · 한글 포함 · 줄바꿈 금지) +
      `tts_prompt_sha256`=실제 전송 part(`{"speech_metadata":{"style":...},"text":...}`) 정본 JSON 해시 +
      `style_in_metadata: true` · `speech_metadata.style`=tts_style · `tts_text`=대사만(지시문·괄호 태그 혼입 차단).
    · `--tts-probe` 영수증(prompt_format=speech_metadata · 컷별 style_in_metadata · 전송 part 해시) ·
      배치 중 컷별 누수/F0 exit 2 · 전수 ASR 누수 검사 · F0 하한(컷 2.4 / 중앙값 3.35) · 우회 차단
      모두 v1.13.3 그대로 강제한다. speech_metadata 잡은 받은 오디오(given) 렌더로 제출돼도
      precheck 에서 probe_ok 영수증을 검증한다(영수증 없음/불합격 → exit 2).
    · v1.13.3(프로브 선행 강제 · 누수 전수 검사) · v1.13.2(코드 눈 깜빡임 v2) · v1.13.1(키 풀 20) ·
      v1.13.0(acting gate) 그대로.

v1.13.3 (2026-12-27) — TTS 연기 프로브 선행 강제 · 지시문 누수 전수 검사 (하드 차단 · 태쁘님 지시
    "통째로 테스트 하면 안 된다고" · "그거 렌더에서 강제해")
    · ① 프로브 선행 강제 — 엔진이 TTS 를 처음 합성하기 전에 같은 모델·같은 프롬프트 형식(prompt_inline)으로
      소수 컷(2~3컷 · 서로 다른 감정) 프로브를 돌려 (a) ASR 누수 0 · (b) F0 연기 기준 통과를 만족한
      영수증 `<OUT_DIR>/probe_ok.json`(모델·프롬프트 형식·컷별 프롬프트 해시·컷 id·통과 시각)이 없으면
      전량 합성을 시작하지 않고 즉시 exit 2. 프로브 실행: `render_longform.py job.json --tts-probe`
    · ② 배치 도중 중단 — 프로브 통과 뒤에도 합성한 컷이 F0 미달·지시문 누수면 그 자리에서 중단(exit 2).
    · ③ ASR 지시문 누수 전수 검사 — 받은 오디오·캐시·합성 전 컷을 컷별 ASR 전사로 검사한다.
      지시문 문구·낱말·부분 일치(LCS ≥ max(5, 지시문 길이 50%))면 FAIL. ASR 실패·빈 전사도 FAIL.
    · ④ speech_metadata.style 전용 형식은 프롬프트 형식 검사에서 반려(스타일 미반영). 우회 불가(하드 락).
      (v1.13.4 — 단 gemini-3.8-* 모델의 speech_metadata 는 정식 모드로 허용)
    · v1.13.2(코드 눈 깜빡임 v2) · v1.13.1(키 풀 20) · v1.13.0(acting gate) 그대로.

v1.13.2 (2026-12-27) — 코드 눈 깜빡임 v2 이식(사용자 승인 샘플) — 반감음(half) 0프레임 · 2단 하드 스냅
    · `_build_code_blink`: 열림(원본) ↔ 감음(closed) 2단 하드 스냅만 만든다 — 창 앞뒤 half 프레임 제거.
    · 감은 눈은 wattasi_fx.make_code_blink v2 — 실제 눈 폭·아래 꺼풀 윤곽 2차 곡선 적합·실측 꺼풀 굵기(끝 필압
      테이퍼)·원본 눈 테두리 잉크색 표본 · 4x 초해상 LANCZOS 다운샘플 AA · 눈 연결요소+AA 테두리만 피부색으로
      덮어 눈밑 주름·눈썹 보존.
    · blink_qc.jpg 는 half 칸 없이 base | closed 2칸(v2). scene 캐시 키 codeopts v=2 — 낡은 half 클립 재사용 금지.
    · v1.13.1(Gemini TTS 키 풀 20) · v1.13.0(acting gate) 그대로.

v1.13.1 (2026-12-27) — Gemini TTS 키 풀 10 → 20 확장 (fforleaf 1~10 = GEMINI_TTS_KEY_11..20)
    · `_acting_tts_keys()`: GEMINI_TTS_KEYS(쉼표) → GEMINI_TTS_KEY · GEMINI_TTS_KEY_2..20 순으로 읽고
      중복 키는 한 번만 호출(같은 키가 쉼표 목록·변수에 겹쳐도 1회). 키 없음 오류 문구도 1~20.
    · 태블릿 env.sh 20키(GEMINI_TTS_KEY · _2.._20) 반영 — 12-20 회의실 공지 키 풀 20개 누락분 ·
      EP18 v3 3.8-flash-tts 429 막힘 대응.
    · TTS 연기(acting) 게이트 로직·기준값(F0 컷 2.4 / 작품 3.35 · sidecar 4필드)은 v1.13.0 그대로.

v1.13.0 (2026-12-27) — TTS 연기(acting) 게이트 하드 차단 (태쁘님 지시: "연기 지시 안먹히면 반려 · 우회 불가")
    · 렌더에서 TTS 연기 지시가 실제로 먹었는지 4단으로 검증한다 — precheck(렌더 전) →
      합성 후 후검증 → 렌더 직전 재검사 → postcheck 누수(지시문 낭독) 검사. 하나라도 어긋나면 exit 2.
    · ① sidecar(`<wav>.sha256`) 연기 증명 필수 — tts_style · style_mode="prompt_inline" ·
      tts_prompt_sha256(실제로 보낸 프롬프트 전문 해시) · style_in_prompt=true.
      speech_metadata.style 에만 넣은 방식(EP18 v2 납작한 낭독 사고)은 반려.
    · ② 컷 WAV F0(피치) 억양 변동 하한 — YIN 추정 · 반음 기준. 컷별 f0_std_semi < 2.4 또는
      작품 중앙값 < 3.35 면 반려. (v2 납작한 WAV FAIL · v3 연기 샘플 PASS 실측 캘리브레이션)
      짧은 컷(공백 제외 8자 이하 + 1.6초 미만)만 최소 길이 예외(EXEMPT) — 우회 통로 아님.
    · ③ 지시문 낭독 누수 — postcheck ASR 전사에 지시문 문구·단어(acting direction · tone ·
      연기 지시 · 지시문 …)가 섞이면 반려.
    · 우회 불가(하드 락): job 옵션 · 환경변수 · CLI 로 끌 수 없다. tts_hash_lock=false /
      TTS_HASH_LOCK=0 같은 우회 흔적이 보이면 그 자체로 exit 2. tts_hash_lock 은 상시 켜짐.
    · 엔진이 직접 합성할 때는 프롬프트 인라인(`[연기지시] 대사`) Gemini 합성만 사용한다
      (speech_metadata.style 전용 전송 금지 · 일괄 batch 합성 차단). 결과·FAIL 컷은 qc_report.json
      `acting_gate` 에 기록.

v1.12.0 (2026-12-26) — 1·2차 통합 단축 패치 (render_common.py 연동 · 태쁘님 확정)
    · 목소리 변환 단계 폐지 — 주인공 음성 gemini-3.8-flash-tts · Algenib · atempo=1.10 ·
      stop_silence=0.35 직접 사용. (tail_noise 선절단·컷별 자동 게이트는 유지)
    · TTS 직후 컷별 자동 게이트(render_common.tts_cut_gate) + 실패 시 최대 2회 재합성
    · 씬 해시 캐시 ~/longform_cache/scene 통일 · manifest.json 단일 인덱스 · pin 보호 ·
      .tmp → os.replace 원자 저장 · ffmpeg concat -c copy 유지
    · 오디오·BGM·음량 후처리 분리 — 완성본과 longform_nosub.mp4 에 같은 최종 오디오를 -c:v copy 로 결합
    · longform_nosub.mp4 무자막 원본 전 편 무조건 보존 (postcheck FAIL 이어도 저장 시도)
    · 8초 아웃트로 고정 세그먼트 캐시(render_common.cached_outro_segment) + concat -c copy
    · display vs tts_text · 폰트 글리프(□) 게이트 추가(check_display_tts_glyph.audit_job · FAIL→exit 2)
    · --only-scenes 증분 재렌더 시 changed_scenes.json + 전/후 비교 시트(changed_scenes_diff.py)
    · 오류 안전장치 5종 유지 · resampler=soxr 금지 · -aac_coder fast · TP ≤ -1.0 dBTP


쇼츠 렌더(`render_shorts.py`)는 건드리지 않고, 16:9 롱폼만 따로 그린다.
  · 1920×1080 / 1280×720 가로 캔버스 (검은 띠 없음)
  · 장면별 배경 이미지 + Ken Burns(줌·팬)
  · 투명 워잭 캐릭터 레이어: 음량(RMS) 립싱크 · 눈 깜빡임 · 바운스/기울기
  · TTS(Cloud Chirp3-HD 또는 Gemini TTS) + 하단 자막 + BGM(일정 볼륨 믹싱)

사용 (워커가 부른다):
    OUT_DIR=<작업>/out python3 render_longform.py job.json

v1.7.0 (2026-12-11) — 「엑스의 고백」 고정 규격·자동 검수·자동 후처리
    python3 render_longform.py job.json --preset xgoback
    · --preset xgoback 또는 job "preset":"xgoback" → 2편 고정 규격 강제
      (1280x720@20 · sub_style underline · Pretendard-Bold · sub_scale 1.19 ·
       highlight_numbers · speaker #8A3E4A · BGM vol 0.1/duck 없음 ·
       end_tail 2.0 · scene_gap 0.12 · notice 고정)
    · 장면 오디오 끝 무음을 -40dBFS 기준 0.18초만 남기고 자동 트림(--auto-trim)
      → 임시 사본 <OUT_DIR>/_src/trim_XX.wav 사용, TTS 캐시 원본은 그대로
    · 렌더 전 longform_qc.precheck 자동(FAIL 이면 중단) — --skip-qc 는 차단(2026-12-13)
      렌더 뒤 longform_qc.postcheck 자동 → <OUT_DIR>/qc_post.json
      2026-12-14 — postcheck FAIL 이면 **exit 2 로 중단**(완성본·540p·썸네일 없음).
    · 최종 MP4 를 -14.5 LUFS / TP -2.0 dBTP 로 정규화(영상 copy, --no-normalize 로 생략)
    · <OUT_DIR>/longform_final_preview540.mp4 (960x540·48kHz 스테레오·저용량 검수본)
      postcheck PASS/WARN 직후 자동 생성(--no-preview 로 생략) · longform_qc_540p.mp4 링크 동시
    · 자막 숫자 강조는 guide_numhl.py 공용 토큰(아라비아 + 한글 수사) · #FFD400
    · job 최상위 characters 는 리스트/누락/빈 값이어도 안전하게 dict 로 정규화한다

v1.11.0 (2026-12-26) — 8대 통합 패치 (0원 코드 입 3단 · 코드 눈 깜빡임 · 증분 재렌더 · 버그 수정)
    ※ v1.17.0-track1 (2026-12-30) B4 — 입 half(3단) 완전 폐지: 2단(닫힘↔열림) 고정.
      mouth_half 생성/참조 경로 삭제 · 레거시 *_mouth_half 프레임은 무시+WARN · mouth_qc 는 base | open.
    · ① 0원 코드 입 3단(mouth_half) — [B4 폐지: 지금은 2단 고정, half 생성 없음]
    · ② 코드 눈 깜빡임 — `blink` part 가 정적 `*_blink_*.png` 를 가리키면 기본은 코드 모드로:
      그 박스(x/y/w/h_ratio) 안의 base 이미지에서 눈 연결요소(fill-holes)를 찾아 v2 감은 눈 패치를 그린다
      (wattasi_fx.make_code_blink v2 — 반감음 0 · 열림↔감음 2단 하드 스냅 · 아래 꺼풀 곡선 2차 적합 ·
      실측 꺼풀 굵기·잉크색 · 4x 초해상 LANCZOS AA). v1.11.0 의 half/closed 2장 방식은 폐지.
      명시적 레거시 플래그(part `legacy:true` / `blink_mode:"legacy"` / job `blink_mode:"legacy_png"`)만 구방식 PNG.
      scene 에 `blink_box`/`blink`(x/y/w/h_ratio)만 있어도 코드 깜빡임 part 를 자동 생성한다.
    · ③ 렌더 완료 뒤 실제 프레임 번호로 눈검수 시트 자동 추출 — blink_qc.jpg(최대 3컷 base|closed),
      mouth_qc.jpg(mouth_half/mouth_open 대표 4~6컷), qc_grid_1s.jpg(전편 1초 그리드),
      lipsync_qc.jpg(기존) · 검수용 540p MP4(기존 make_preview540 · --no-preview 로 생략).
    · ④ 원클릭 증분 재렌더 `--only-scenes S76` / `--only-scenes S55,S58` (=`--rebuild-scenes`):
      고른 컷만 장면 캐시를 무시하고 다시 굽고 나머지는 캐시 재사용 → 아웃트로 병합 · AI BGM 믹스까지 한 번에.
    · ⑤ 버그 수정 — `_overlay_box()` w_ratio·h_ratio 동시 지정 · `--preset xgoback` 이 job 의
      `scene_gap` 을 0.45 로 덮어쓰던 문제(명시값 존중) · 모든 AAC 인코딩에 `-aac_coder fast` 기본 적용.
    · ⑥ precheck 연동(별도 모듈 longform_qc v2.6.0) — tts_korean_gate · Groq 3키 로테이션 ·
      배경 돌려막기 차단 · 화풍 게이트(wojak_style_gate) · 외부 BGM/Lucky 7 차단 · upload_checklist 보강.

v1.10.3 (2026-12-25) — parts_follow_camera 레거시 kenburns(in/out/left/right) 추종 패치
    · 지금까지 `kenburns: "in"/"out"/"left"/"right"`(레거시) 컷에 `parts_follow_camera: true` 를
      붙이면 cam_spec() 이 None 을 돌려줘 추종이 조용히 꺼졌다 — 배경만 줌/팬되고 입·눈 패치는
      고정 좌표에 남아 말할 때마다 얼굴이 이탈했다.
    · wattasi_fx.legacy_camera_view() 추가 — kenburns() 의 legacy 공식(줌 1.085·팬 1.05·중앙/좌우)을
      그대로 재현해 배경과 파츠가 같은 프레임별 창을 쓴다. cam dict·camera:push/punch·kenburns:none 등
      기존 경로는 한 줄도 바꾸지 않았다(출력 동일).
    · parts_follow_camera 점검(parts_follow_audit) 추가 — 추종을 켤 수 없는 컷이나
      비표준 레거시 kenburns 값은 WARN 로그 + precheck 경고로 남긴다(조용히 무시하지 않는다).
    · 캐시 키: 레거시 추종 컷은 partscam=3(예전 고정좌표 클립 재사용 금지).
    · 레거시 추종은 파츠 양 끝을 각각 반올림(part_frames_at_cam edge_round=True)해 중심 이탈 ≤0.5px.
      (기존 camera dict 추종은 edge_round=False — 출력 100% 그대로)

v1.10.2 (2026-12-24) — blend_baeksutal_38(별칭 blend38) 3.8 Puck 프리셋 · BGM 기본 꺼짐
    · render/tts_presets.json 의 blend_baeksutal_38 — 모델만 gemini-3.8-flash-tts 로 올린
      Puck · 백수탈 연기 톤. 연기 지시는 part 별 speech_metadata.style 로
      분리 전송되고 text 는 한국어 대본만 나간다(render_shorts.tts_build_payload · 지시문 낭독 0).
      기존 blend_baeksutal(2.5)은 그대로 둔다(한 줄도 바뀌지 않음).
    · 이 프리셋(bgm_default=none)은 job 에 명시 BGM 트랙이 없거나 기본 트랙
      (ai_music_xgb_02_decline_fade · auto · 빈 값)이면 BGM 을 넣지 않는다.
      다른 프리셋의 기본 BGM 은 예전 그대로다.

v1.10.1 (2026-12-24) — 『엑스의 고백』 업로드 체크리스트 보강 (태희님 지시 · 회의실 공지 없음)
    · upload_checklist 객체에 `title_rule`(제목 공식: 모바일 30~35자 압축 · '고백' 제외 ·
      앞 20자 가격/손실 숫자+결론) · `end_screen_automation_hint`(최종 화면 자동 정렬법:
      .ytp-ce-element .focus() 후 Arrow 키 1회≈21.4px · 구독 시작 시간을 마지막 8초로) 두 필드 추가.
    · 로그 배너(XGOBACK_UPLOAD_CHECKLIST_BANNER)를 6항목(9줄)으로 교체 — 2번 제목 공식 추가,
      4번 최종 화면에 ※ 자동화 팁 한 줄 추가. qc_summary.html 요약 행도 6항목으로 맞춘다.
    · 동작 변경 없음: 치직 노이즈 게이트·AI BGM·아웃트로 병합·타 채널(c404 등)은 v1.10.0 그대로.

v1.10.0 (2026-12-24) — 『엑스의 고백』(xgoback) 업로드 필수 체크리스트 자동 출력 (태희님 지시)
    · xgoback 채널 렌더가 완료되면(qc_report.json 저장 시) 결과 JSON 에 `upload_checklist` 객체를
      넣고, out/upload_checklist.json 도 함께 남긴다(공개 범위 public · 썸네일 A/B · 최종 화면
      마지막 8초 구독+위아래 2칸 좌표 · 고정 댓글 · AI BGM 출처).
    · 로그(표준 출력) 맨 밑에 `[XGOBACK UPLOAD CHECKLIST — MANDATORY]` 배너를 찍는다.
    · c404·mystery 등 다른 채널과 preview_sample 렌더에는 아무것도 추가하지 않는다(영향 0).

v1.9.9 (2026-12-24) — 오디오 끝부분 치직/클리핑 노이즈 자동 FAIL 게이트 (태희님 지시)
    · 각 컷 오디오(scene_wavs)를 조립·트림 직전에 longform_qc.check_audio_tail_noise(v2.5.0)로
      원본 그대로 실측한다. 마지막 200ms max|diff| >= 0.80 · 마지막 15ms peak >= 0.85 ·
      마지막 50ms RMS >= 0.25 이면 치직/클리핑 노이즈로 **무조건 FAIL(exit 2)** — 페이드로
      숨기지 않고 렌더·Auto-Heal·아웃트로·540p 를 만들지 않는다(qc_report.json 에 원본 수치 기록).
    · 노이즈가 아닌 일반 하드컷(끝 2ms 평균|a| >= 0.08 또는 |a[-1]| >= 0.08)만
      work/tailfade_XX.wav 에 18ms 코사인 페이드아웃 사본을 만들어 쓴다(TTS 캐시 원본 불변).
      페이드 사본도 재실측해 여전히 FAIL 이면 렌더를 중단한다.
    · 트림 뒤 조립 직전에 한 번 더 실측(post) · postcheck 는 엔진 실측 리포트(_tail_noise_engine)
      를 받아 qc_post.json · verdict 에 반영한다.
    · EP16 실측: gemini-3.8-flash-tts 조연 9컷(S02·S09·S10·S13·S33·S35·S41·S50·S56)
      last10ms_pk 0.909~1.000 · rms50 0.342~0.392 · max_jump 1.805~1.834.

v1.9.6 (2026-12-23) — 엔진 버그 일괄 수정 + 자동 검수·자동 교정 루프
    · 무음 컷 wav 누락 시 concat_wavs 가 장면 길이(seconds)만큼 무음을 넣어 오디오 밀림 제거.
    · 『엑스의 고백』(channel jp/xgoback · preset/tts_preset xgoback*/blend_baeksutal)은
      auto_trim·qc 미지정이어도 precheck·postcheck 2단 QC 강제(skip_qc 무시·경고).
    · 2026-12-23 자막 규칙: 밑줄 자막은 2줄 스택 대신 실제 폰트 폭 기준 1줄 cue 자동 분할·순차 표시.
    · 아웃트로 엣지: 아웃트로 무오디오 시에도 본편 오디오 보존(anullsrc), kr/rescenews 오발동 축소,
      병합 후 TP ≤ -2.0 dBFS 자동 교정(고정 게인 + alimiter, 최대 2회).
    · 표정 자동 매핑 + 불가 표정 precheck FAIL(보유 표정 목록 출력).
    · postcheck FAIL 시 아웃트로·540p 차단 + 구조화된 qc_report.json + 1장 요약 qc_summary.html.
    · h264_mediacodec 런타임 실패 시 libx264 1회 자동 재시도.
    · TTS 전용 한글 숫자 독음 자동 변환(tts_ko_numerals.py) — 화면 자막은 그대로.
    · postcheck 뒤 Gemini 2차 청취 판정(audio_qa_gemini) — 의심 컷·숫자 컷만 선별 검사.

v1.9.5 (2026-12-23) — 표정 컷 립싱크·눈깜빡임 정지 버그 수정 (표정별 리깅 파츠)
    · 표정 이름(`despair`·`panic`·`bitter`·`shock` … RIG_KEYS 밖)이 지정된 컷이 정적 PNG만
      반환해 입(립싱크)과 눈(깜빡임)이 완전히 멈추던 문제를 고쳤다(EP17 셀프빨래방 재검수에서 발견).
    · 프리셋에 표정 전용 리깅 파일 `{표정}_mouth_open` · `{표정}_mouth_half` · `{표정}_eyes_closed` 가
      있으면 그 표정을 유지한 채 입·눈만 바꿔 그린다(`nr_store`·`nr_tee`·`nr_shirt`·`nr_dark`·`nr_night`
      의 14/14/11/10/8개 표정). 예: `despair` 컷에서 입이 열릴 때 `despair_mouth_open`.
    · 정합성 가드: 표정 전용 리깅 파일이 표정 그림과 다른 영역(차분 bbox)이 base 리깅의 차분 영역
      (마진 3% of 캐릭터 높이, 최소 12px) 안에 있을 때만 쓴다. 다른 포즈/구도 파일이거나 얼굴 좌표가
      어긋나면 강제 합성하지 않고 경고를 찍은 뒤 예전처럼 정적인 표정 PNG를 그린다(그림 깨짐 방지).
    · 표정 전용 리깅 파일이 없는 프리셋(`narak_*`·`husband_suit`·`police`·`wojak_perm02` …)은
      정적인 표정을 그대로 유지한다 — base 입 패치를 표정 위에 합성하는 방식은 실측에서 표정마다
      그려진 입과 어긋나 잔상·이중 입이 남아(despair·shock·cry 등) 채택하지 않았다.
    · 하위 호환: `e` 없는 컷(base) · `e in RIG_KEYS` 컷 · `scene["parts"]` 컷(EP15 v2 방식) · 내장
      wojak 캐릭터는 기존과 한 글자도 다르지 않게 그린다. 표정별 리깅을 쓰는 캐릭터는 장면 캐시
      서명(`sig.expr_rig`)이 달라져 v1.9.4 때 캐시된 정지 컷은 재사용하지 않는다.

v1.9.4 (2026-12-22) — 화면 자막 한글 숫자 precheck 자동 차단 (FAIL · 기본 차단)
    · 화면 자막 텍스트(scenes[].text / subtitle / sub_text)에 한글로 풀어 쓴 숫자
      (`사억`·`십팔만 원`·`오 퍼센트`·`아흔 대`·`열 달`·`천 원` …)가 남아 있으면
      precheck 가 오류(`hangul_number`)로 판정해 렌더를 중단한다(exit 2).
      tts_text·say·narration = TTS 입력문(한글 독음)은 정상이므로 검사하지 않는다.
      아라비아 숫자(4억 8천만 원·18만 원·420만 원·90대·5%·3할·46달·46살 등)와
      일반 단어(사람·만약·원래·오래·천천히·백지·십자가·하나도·팔짱·일부·사정 등)는 오탐하지 않는다.
    · 이 검사는 precheck 실행 조건(프리셋·auto_trim·qc)과 무관하게 render()에서 항상 먼저 게이트한다.
      longform_qc.precheck(v2.2.1)에도 같은 검사가 들어가 리포트·CLI(precheck)에서도 FAIL 로 나온다.
    · 불가피한 예외만 `--allow-hangul-numbers` (또는 job "allow_hangul_numbers": true).

v1.9.3 (2026-12-22) — 『엑스의 고백』 전용 엔딩 아웃트로 자동 병합 (위아래 2칸 · 8초)
    · 『엑스의 고백』 채널 롱폼이면 본편 뒤에 xgoback_ending_2slot.mp4 를 자동으로 붙인다.
      자동 대상: channel jp/xgoback 또는 preset xgoback/xgoback_wattasi 일 때만.
      다른 채널(c404·mystery·kr·sk·gt·shortkkatte·rescenews 등)에는 절대 붙이지 않는다.
      job "outro" 로 명시 지정: true/on/auto=붙임 · false/off/none=안 붙임 · 파일 경로=그 파일.
      preview_sample(샘플 4장면) 렌더에는 붙이지 않는다.
    · postcheck 는 아웃트로를 붙이기 전 본편만으로 판정한다(아웃트로 음성이 '대본에 없는
      음성'으로 잡히지 않게). 판정 뒤 본편·longform_nosub.mp4 에 붙이고, 그 다음 540p 검수본을 만든다.
    · 본편은 재인코딩하지 않는다 — 아웃트로 8초만 본편 규격(해상도·fps·yuv420p·H.264 프로파일·
      AAC 48k 스테레오)에 맞춰 다시 인코딩한 뒤 concat demuxer(-c copy)로 잇는다.
      결과 길이가 기대치(본편+아웃트로)와 어긋나면 filter_complex concat 전체 재인코딩으로 대체한다.
    · 아웃트로 파일: engine/assets/outro/xgoback_ending_2slot.mp4 (또는 ../assets/outro/ ·
      engine/templates/ 같은 이름). 없으면 아웃트로 없이 기존대로 렌더한다.

v1.9.2 (2026-12-21) — 무자막 마스터 longform_nosub.mp4 자동 저장 (기본 ON · 옵션 없음)
    · 모든 렌더에서 자막 번인만 뺀 <OUT_DIR>/longform_nosub.mp4 를 완성본과 함께 저장한다.
      장면 클립은 자막 없는 조각(subburn:false)을 항상 함께 캐시·재사용하고(처음 만드는 장면은
      자막본과 한 프레임 루프에서 동시 인코딩), 완성본과 같은 오디오 그래프·-shortest·라우드니스
      정규화로 합성한다 → 해상도·프레임 수·길이·컷·립싱크·UI·오디오가 완성본과 같고 자막만 없다.
      base_cache/reuse_base 경로에서도 같은 무자막 클립으로 무자막본을 만든다.

v1.9.1 (2026-12-18) — 무음 컷 오토트림 예외 + 입 패치 카메라 추종 보정
    · 무음 컷(대사 없는 연출용 무음 비트)은 끝무음 트림(−40dBFS·말끝 0.18초)에서 제외한다.
      전 구간 무음 wav·`silent:true`/`no_tts`/`mute`/`audio:false`·대사·tts_text 빈 컷은
      `scenes[].seconds`(또는 wav 원래 길이)를 그대로 쓴다(0.18~0.65초로 붕괴하 않는다).
    · 입 패치(parts_follow_camera) 좌표 보정 — 배경과 파츠가 **같은 카메라 창**(wattasi_fx.camera_view)을
      쓰게 해 팬(left/right/pan) 컷에서 패치만 제자리에 남던 이탈을 고쳤다.
    · 파츠 좌표는 프레임 기준(x_ratio)이라 기준판 좌표로 옮겨 변환하고, 화면 밖으로 나간 패치는
      건너뛰거나 프레임 안쪽만 남긴다(이음새 조각 방지).
    · 장면 `camera` 의 `zoom_from`/`zoom_to` 별칭 인정(예전엔 조용히 기본값으로 렌더).

v1.9.0 (2026-12-17) — 카메라 워킹 5종 (wattasi_fx.py · 장면 `camera`)
    · `snap` 스냅줌 — `zoom`(기본 1.42) · `snap_dur` 0.18~0.25 · `overshoot` 3.5% · `settle_dur` 0.10
      (≈2프레임) → 펀치라인 직전에 쓰면 대사 없이 웃음이 남는다.
    · `shake` 실제 프레임 진동 — `shake_amp`(px,720p) · `shake_freq` · `shake_decay` · `shake_at` ·
      `shake_axis` · `shake_rot`. 다른 모드(punch 등)에 얹어도 된다: `{"mode":"punch","shake_amp":12}`.
      배경·캐릭터·카드가 한 장으로 합쳐진 프레임을 움직이고 자막은 안 흔들린다.
    · `whip_left` / `whip_right`(=`whip`+`direction`) 휘프 패닝 — `zoom`(기본 1.42) 만큼 이동폭을
      만들어 짧은 시간(`whip_dur` 0.2)에 크게 이동 + 그 속도에 비례한 수평 모션블러(`shutter`·`max_blur`).
      `at` 으로 컷 중간에서, `whip_out:true` 면 밖으로 빠지는 휘프.
    · `insert` 디테일 인서트 — `zoom`(기본 1.72) 로 0.12초 안에 확대하고 그 뒤 0.6% 미세 크립만.
      규격 0.6~1.2초는 job `min_scene_s`(기본 2.0)를 낮추면 쓸 수 있고, 벗어나면 경고를 찍는다.
    · `split` 좌우 2분할 — 장면 `split:{left,right,gap,gap_color,direction,labels}` 또는 `{src,crop:"halves"}`.
      두 이미지를 반씩 붙인 기준판을 만들고 그 뒤 카메라는 평소대로 돈다.
    · 운용 규칙 점검 `camera_audit` — 같은 모드 3컷 연속·인서트 길이 이탈을 렌더 시작 때 로그로 알린다.
    · 하위 호환: 기존 모드(push/punch/in/out/left/right/hold)·스탬프·파츠·UI 목업·자막 색의
      출력과 장면 캐시 키는 그대로다(wattasi_fx CACHE_SIG 1.0.0 유지).

v1.8.0 (2026-12-16) — 와따씨식 '움직임·표정·리듬' 확장 (wattasi_fx.py)
    · 자막 역할 색 분기 — `"sub_theme":"wattasi"` 면 장면 `sub_role`(narration|dialogue|ending)
      또는 화자 유무로 자동 분기. 자막은 기존 밑줄 자막(underline) 그대로:
        내레이션 = 하늘색 #A1DEF9 · 대화 = 흰색 + 화자 칩(아내 분홍/나 노랑 등)
        엔딩 카피 = 노랑 #F8E762. `"caption_roles"`·`"speaker_colors"` 로 덮어쓴다.
    · 큰 숫자 스탬프 팝인 — 장면 `stamps:[{text,at,dur,x_ratio,y_ratio,size,color,...}]`
    · 고정좌표 표정 파츠 — 장면 `parts:[{variants:[{src,from,to}],x_ratio,y_ratio,w_ratio}]`
    · UI 목업 — 장면 `ui_mocks:[{type:"phone"|"receipt"|"kakao"|"chart", ...}]`
    · 카메라 — 장면 `camera:{mode:"push"|"punch"|"in"|"out"|"left"|"right"|"hold"
      |"snap"|"shake"|"whip_left"|"whip_right"|"insert", from,to,zoom,focus_x,focus_y,…}`
      · kenburns "push"/"punch"/"hold" 문자열도 인식
      (모든 장면 전환은 하드컷. 1~2초 장면을 섞으면 스타카토 리듬)
    · 오버레이 등장 모션 — overlay `anim:"pop"|"slide_up"|"slide_left"|...` + `anim_dur`
    · 프리셋 `xgoback_wattasi` = xgoback 고정 규격 + sub_theme wattasi

job.json 주요 필드
    resolution  "720p"(기본) | "1080p"       fps 24(기본 · 2026-12-23 통일) | 20 | 30
    scenes[]    {text, image, seconds, expression, kenburns, tts_text, sfx}
                sfx: "crowd" | {name:"crowd", volume:0.15, start:0.0, duration:4} — 장면 현장 효과음
                image: https://… | data:image/png;base64,… | pollinations:<프롬프트> | 로컬경로
                `ai:<장소 프롬프트>` 는 한국 웹툰 배경 스타일(WEBTOON_STYLE)이 자동으로 붙는다
                char: 캐릭터 id("none" 이면 캐릭터 없음)
                char2 + side2: 두 번째 캐릭터 투샷(왼쪽/오른쪽)
                characters: ["c0", {"id":"c1","side":"left","expression":"angry"}] — 장면 투샷 목록
                expressions: {c0:"smile", c1:"rage"} — 캐릭터별 표정
                overlay / overlays: 장면 위 작은 화면(PNG·JPG·MP4) — 아래 overlay 설명
    character   {frames:{...}, preset:"husband_suit", side, scale, x_ratio, bottom_ratio, flip}
                frames 키는 무제한 — base/mouth_half/mouth_open/eyes_closed 는 립싱크·눈깜빡임,
                smile·rage·cry·despair 같은 이름은 그 표정을 장면 내내 유지한다.
                frames 값이 없으면 builtin(assets/wojak/*.png) 사용
                hair:{id,src,w,ax,ay,rot} 가 있으면 그 머리 파츠(assets/wojak/hair/*.png)를
                원본 해상도에서 얹고 평소대로 축소한다 — w·ax·ay 는 스프라이트 폭 대비 비율,
                rot 은 도(이미지 좌표라 양수가 시계방향). 2026-12-07
    characters  {id: {frames|preset, side, scale, x_ratio, bottom_ratio, flip}} — 장면이 골라 쓴다
    overlay     {src, pos:"top_right"|"top_left"|"center"|"bottom_right"|"bottom_left"|"top_center"|"bottom_center",
                 w_ratio:0.32, h_ratio:null, x_ratio/y_ratio(직접 지정), margin:0.03,
                 fit:"contain"|"cover", radius:14, border:4, border_color:"#ffffff", shadow:true,
                 start:0.0, end:null, fade:0.25, opacity:1.0, muted:true}
                MP4 오버레이는 장면 fps 로 디코드해 배경 위에 합성한다(무한 반복).
    sub_style   "box"(기본 검은 라운드 박스) | "band"(버건디 띠) | "underline"(밑줄 자막 —
                underline_subtitles.py 의 각진 파스텔 형광펜 띠 + 화자 태그). 장면별 sub_style 우선.
    tts         true 면 scenes[].text 로 음성 합성, audio[] 가 있으면 그 파일 사용
    voice       "ko-KR-Chirp3-HD-Algenib"(기본) — 실패 시 Gemini Algenib 으로 자동 대체
    speed       1.10(기본) — Cloud TTS speakingRate, Gemini 대체 시 atempo(피치 유지)
    tts_style   Gemini TTS 감정 지시문(기본: 슬픔·허탈·쓰라린 중저음 독백)
    tts_engine  "gemini" 면 Cloud TTS 를 건너뛰고 Gemini TTS 로만 합성한다(감정 지시문 반영)
    bgm         {track:"ai_music_xgb_02_decline_fade"(기본)|"none", volume:0.11, duck:false}
                duck=false(기본) 면 BGM 을 일정 볼륨으로 amix 한다 — 장면 전환 덕킹 펌핑('띠익') 없음
    subtitle    true, font:"Pretendard-Bold.otf"
    highlight_numbers  true(기본) — 자막 속 숫자·금액·단위를 노란색으로
    auto_tts_numbers   true(기본) — tts_text 가 없으면 대사 속 숫자를 한글 발음으로 바꿔 읽는다
    preview_sample / preview_scenes:[0,3,7,10] — 고른 4장면만 먼저 렌더(본편 전 확인용)
    end_tail_s  2.0(기본) — 마지막 장면 뒤 여운. 마지막 화면을 유지하며 BGM 만 흐르고 0.8초 페이드아웃
    min_scene_s 2.0(기본) — 장면 최소 길이(초). v1.9.0 부터 job 으로 낮출 수 있다(인서트 0.6~1.2초 컷용)
    cache_dir   "~/longform_cache" — 장면별 TTS·무음 영상 조각 캐시(LRU 300장면/2GB)
출력: <OUT_DIR>/longform_final.mp4, <OUT_DIR>/thumb.png, <OUT_DIR>/longform_nosub.mp4 (자막 번인만 뺀 무자막 마스터)

장면 캐시 (2026-12-05 v2)
    장면마다 ① TTS wav ② 오디오 없는 장면 mp4 조각 ③ 썸네일을 해시 디렉터리에 남긴다.
    마지막 조립은 `조각 이어 붙이기(-c copy) → 내레이션·BGM 믹스`라서,
    **BGM 트랙·볼륨·덕킹만 바뀐 재렌더는 영상을 다시 그리지 않고 수 초 만에 끝난다.**
"""
from __future__ import annotations

import array
import base64
import concurrent.futures
import hashlib
import json
import math
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

try:  # v1.12.0 공용 모듈 — 캐시 키·manifest·오디오 가드·아웃트로 캐시
    import render_common as RC  # type: ignore
except Exception as _e_rc:  # noqa: BLE001
    RC = None  # type: ignore
    print(f"[warn] render_common import 실패: {_e_rc}", flush=True)

try:  # v1.12.0 display vs tts_text · 폰트 글리프 precheck
    import check_display_tts_glyph as DISPLAY_CHECK  # type: ignore
except Exception as _e_dc:  # noqa: BLE001
    DISPLAY_CHECK = None  # type: ignore
    print(f"[warn] check_display_tts_glyph import 실패: {_e_dc}", flush=True)

VERSION = "1.17.0-track1"   # 2026-12-30 — 통합 마스터 패치 트랙1 (기준선 v1.16.0 · render_common 1.6.0-track1)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# ── 자막 숫자 강조 토큰 (2026-12-14 지침서 ④) ────────────────────────────────
#   아라비아 숫자 + 한글 수 표현(마흔둘·한 달·네 대·삼십 분)을 같은 규칙으로 잡는다.
#   longform_qc(검사) · underline_subtitles(밑줄 자막)와 이 모듈 하나를 같이 쓴다.
#   (v1.8.0 병합 시 보리 원본에서 빠져 있어 태블릿 v1.7.0 규칙을 되살렸다 — 2026-12-17)
try:
    import guide_numhl as _NUMHL  # type: ignore
except Exception as _e2:  # noqa: BLE001
    _NUMHL = None
    print(f"[warn] guide_numhl import 실패 — 아라비아 숫자만 강조: {_e2}", flush=True)

try:  # 와따씨식 연출 확장 (2026-12-16 v1.8.0) — 없어도 기존 기능은 그대로 돈다
    import wattasi_fx as WFX  # type: ignore
    if not hasattr(WFX, "prepare_stamp"):
        WFX = None  # type: ignore
        print("[warn] wattasi_fx 구버전 — 확장 기능을 끕니다", flush=True)
except Exception as _wfx_e:  # noqa: BLE001
    WFX = None  # type: ignore
    print(f"[warn] wattasi_fx import 실패: {_wfx_e}", flush=True)

try:  # 쇼츠 엔진의 Cloud TTS·BGM 목록을 그대로 쓴다(중복 구현 금지)
    from render_shorts import (  # type: ignore
        BGM_DIR, BGM_TRACKS, FONT_DIR, probe_duration, split_by_silence, synthesize_tts, tts_api_tag,
        resolve_bgm_key,
    )
except Exception as e:  # noqa: BLE001 — 단독 실행(테스트)에서도 죽지 않게
    print(f"[warn] render_shorts import 실패: {e}", flush=True)
    FONT_DIR = HERE / "fonts"
    BGM_DIR = HERE / "bgm"
    BGM_TRACKS = {}

    def resolve_bgm_key(name) -> None:  # type: ignore
        return None

    def probe_duration(p) -> float:  # type: ignore
        return 0.0

    def synthesize_tts(*a, **k) -> None:  # type: ignore
        raise RuntimeError("TTS 엔진을 불러오지 못했습니다")

    def tts_api_tag(model=None) -> str:  # type: ignore
        return "prompt_v1"

    def split_by_silence(wav_path, count, total=None, **k):  # type: ignore
        dur = probe_duration(wav_path)
        return [(dur * i / max(1, count), dur * (i + 1) / max(1, count)) for i in range(max(1, count))]

try:  # 확정 TTS 프리셋 (2026-12-12 태쁘님 확정) — tts_presets.json + tts_styles/*.txt
    from tts_presets import resolve as _resolve_tts_preset  # type: ignore
    from tts_presets import default_name as _tts_preset_default  # type: ignore
except Exception as _e:  # noqa: BLE001 — 프리셋 모듈이 없어도 기존 동작으로 돈다
    print(f"[warn] tts_presets import 실패: {_e}", flush=True)

    def _resolve_tts_preset(name):  # type: ignore
        return None

    def _tts_preset_default() -> str:  # type: ignore
        return "xgoback_main"

try:  # TTS 전용 한글 숫자 독음 변환 (2026-12-23 v1.9.6) — 화면 자막은 건드리지 않는다
    from tts_ko_numerals import numerals_to_tts_stats as _ko_numerals_stats  # type: ignore
except Exception as _e_kn:  # noqa: BLE001
    print(f"[warn] tts_ko_numerals import 실패: {_e_kn}", flush=True)
    _ko_numerals_stats = None

try:  # 주인공 자동 생성 + 화풍 자동 검수 게이트 (2026-12-23 v1.9.7) — xgoback_hero_gen.py
    import xgoback_hero_gen as _HERO_MOD  # type: ignore
    HERO_GEN = _HERO_MOD
except Exception as _e_hg:  # noqa: BLE001 — 모듈이 없어도 나머지 렌더는 그대로 돈다
    print(f"[warn] xgoback_hero_gen import 실패: {_e_hg}", flush=True)
    HERO_GEN = None  # type: ignore

UA = "Mozilla/5.0 (Linux; Android 13; tablet-render)"

# ── 기본값 (2026-12-04 사용자 확정) ───────────────────────────
#   내레이션: Algenib · 슬픔이 묻어나는 중저음 · 1.1배속(피치 유지)
DEFAULT_VOICE = "ko-KR-Chirp3-HD-Algenib"
DEFAULT_SPEED = 1.10
DEFAULT_STOP_SILENCE = 0.35     # v1.12.0 — stop_silence 상한(초) · 태쁘님 확정
# 2026-12-12 태쁘님 확정 TTS — job["tts_preset"] 이 없어도 preset=xgoback / 채널 jp 면 이 프리셋을 쓴다.
#   메인 xgoback_main = gemini-3.8-flash-tts · Algenib · style_C3 · 무음 0.55s 상한 · atempo 1.25
#   세이브 xgoback_save = 같은 조건 · Fenrir
DEFAULT_TTS_PRESET = _tts_preset_default()
DEFAULT_TTS_STYLE = (
    "30대 후반 한국인 남성이 인생의 큰 실패를 겪고 난 뒤, 깊은 중저음 목소리에 "
    "참았던 슬픔과 허탈함, 씁쓸함이 짙게 묻어나는 톤으로 담담하게 독백하듯 말하세요"
)
# BGM 기본은 어두운 썰 톤 — 신나는/코믹/트렌디 곡은 절대 기본으로 쓰지 않는다.
# 2026-12-24: 외부 저작권 BGM(브금대통령 The Last Message 등) 삭제 → AI 생성 BGM 20곡으로 교체.
#   롱폼 기본 = Decline Fade (단조 로우파이 앰비언트 피아노 · the_last_message 대체).
DEFAULT_BGM = "ai_music_xgb_02_decline_fade"

# 롱폼 전용 레거시 키 자동 치환 — 쇼츠 엔진(render_shorts.BGM_LEGACY_ALIASES)과 다른 두 갈래만 여기서 덮어쓴다.
#   lucky7·trendy_* → Bright Open (롱폼용 희망찬 오프닝), singularity → Reveal Pulse (롱폼용 일렉트로닉 펄스).
LONGFORM_BGM_LEGACY = {
    "lucky7": "ai_music_xgb_01_bright_open",
    "13-lucky7": "ai_music_xgb_01_bright_open",
    "13-lucky7.mp3": "ai_music_xgb_01_bright_open",
    "lucky 7": "ai_music_xgb_01_bright_open",
    "trendy_upbeat_pop": "ai_music_xgb_01_bright_open",
    "27-trendy-upbeat-pop": "ai_music_xgb_01_bright_open",
    "trendy_fashion_house": "ai_music_xgb_01_bright_open",
    "28-trendy-fashion-house": "ai_music_xgb_01_bright_open",
    "singularity": "ai_music_xgb_05_reveal_pulse",
    "20-singularity": "ai_music_xgb_05_reveal_pulse",
}
# 2026-12-05 — 기본 사양을 720p 로 낮췄다(태블릿 렌더 시간 절반 이하).
# 2026-12-23 v1.9.8 (3차 마감) — 기본 fps 를 20 → 24 로 통일.
#   실전 EP15·EP17 job 과 『엑스의 고백』 가이드(1280×720 · 24fps)가 24fps 인데
#   엔진 기본값만 20fps 여서 fps 를 안 적은 잡이 20fps 로 떨어졌다.
#   기존 잡 호환: job 에 fps 가 적혀 있으면 그 값(15/20/24/25/30)을 그대로 쓴다.
DEFAULT_RESOLUTION = "720p"
DEFAULT_FPS = 24
# 장면 캐시 — 해시 디렉터리에 TTS wav·무음 장면 mp4·썸네일을 남기고 LRU 로 정리한다.
CACHE_VERSION = 2          # 캐시 규칙이 바뀌면 올린다(예전 조각은 자동으로 안 쓰임)
CACHE_MAX_ENTRIES = 300    # 최근 300장면
CACHE_MAX_MB = 2048        # 또는 2GB 상한
# 장면 끝에 붙는 여유(초) — 내레이션 wav 장면 사이 침묵도 같은 값으로 맞춰야
# 영상 장면 경계와 목소리·자막이 끝까지 어긋나지 않는다(2026-12-04).
SCENE_TAIL = 0.45
# 장면 WAV 앞/뒤 페이드(초) — 경계 클릭('띡') 제거. 시작은 0에서, 끝은 0으로.
# 12ms 선형 램프는 모서리가 각져 TTS 어택과 만나면 '띡'이 남아 45ms 코사인 램프로 늘렸다(2026-12-04 v6).
# 2026-12-30 v1.16.0 — 3대 재발방지 ① 오디오 경계 클릭: 페이드 인 20ms(15~20ms) · 아웃 40ms(35~45ms).
#   페이드 밖에 순수 0 무음 여유(앞 15ms · 뒤 30ms)를 이중으로 둔다 — auto_trim 이 활성 파형을 깎아도
#   경계가 계단처럼 튀지 않는다. DC(평균)는 fade_pcm16 이 먼저 뺀다.
FADE_IN_S = 0.020
FADE_OUT_S = 0.040
EDGE_PAD_PRE_S = 0.015
EDGE_PAD_POST_S = 0.030
DC_REMOVE_MIN_LSB = 1.0      # 채널 평균 |DC| 가 1 LSB(1/32768) 이상이면 평균 제거
# 장면이 바뀐 직후 목소리가 열리기 전 무음 여유(초) — 전환 지점 파형을 완전히 평평하게 둔다.
SCENE_LEAD = 0.04
# v1.16.0 — concat_wavs 가 조립 직후 narration PCM 경계를 실측한 리포트(longform_qc.audio_edge_report_from_pcm)
LAST_CONCAT_EDGE_REPORT: Dict[str, object] = {}
# 배경 AI 프롬프트에 항상 붙는 한국 웹툰 배경 일러스트 스타일
WEBTOON_STYLE = (
    "Korean webtoon background illustration, clean crisp line art, cel shaded, "
    "detailed anime/webtoon interior or street scene, atmospheric lighting, "
    "16:9 wide angle, empty and uncluttered, no characters, no people, "
    "all signboards and posters are blank empty rectangles, product packaging is plain and unlabeled, "
    "absolutely no text, no letters, no hangul, no chinese characters, no watermark"
)


def webtoon_prompt(prompt: str) -> str:
    """장면 장소 프롬프트에 웹툰 배경 스타일을 붙인다(이미 웹툰 문구가 있으면 중복 안 함)."""
    p = (prompt or "").strip().rstrip(",")
    if not p:
        return WEBTOON_STYLE
    if "webtoon" in p.lower():
        return p
    return f"{p}, {WEBTOON_STYLE}"


BUILTIN_DIRS = [HERE.parent / "assets" / "wojak", HERE / "assets" / "wojak"]
# 현장 효과음 — 장면에 맞는 환경음만 쓴다. 전환 '슉' 소리 같은 효과음은 넣지 않는다.
SFX_DIRS = [HERE / "sfx", HERE.parent / "render" / "sfx"]
SFX_DEFAULT_VOL = 0.15
# 엔딩 여운 — 마지막 장면 뒤에 마지막 프레임을 유지하며 BGM 만 흐르고 부드럽게 사라진다(2026-12-05).
END_TAIL_S = 2.0
END_FADE_S = 0.8
FRAME_KEYS = ("base", "smile", "surprise", "sad", "mouth_open", "eyes_closed")
# 2026-12-07 v1.6.0 — 표정 슬롯 제한 해제
#   v1.17.0-track1 (2026-12-30) B4 — half(3단 입) 완전 폐지: 립싱크는 2단(닫힘↔열림) 고정.
#   base/mouth_open/eyes_closed 만 '리깅 파츠'(입·눈).
#   나머지 이름(smile·rage·cry·despair…)은 모두 '표정 키'로 동적 로드해 장면 내내 유지한다.
RIG_KEYS = ("base", "mouth_open", "eyes_closed")
# v1.9.5 (2026-12-23) — 표정별 리깅 파츠 접미사 (B4: *_mouth_half 는 레거시로 무시).
#   `despair_mouth_open` · `despair_eyes_closed` 처럼 표정 이름 뒤에 붙는다.
#   표정 컷에서도 입·눈을 움직이려면 이 파일이 있어야 한다(없으면 정적 표정 유지 · 합성 안 함).
EXPR_RIG_SUFFIXES = ("eyes_closed", "mouth_open")
# 공용 캐릭터 프리셋 — ~/tablet-render/presets/characters/<name>/preset.json
#   {label, scale, side, bottom_ratio, frames:{base:"base.png", rage:"rage.png", ...}}
#   frames 값은 프리셋 폴더 기준 상대경로 · 절대경로 · ~/경로 · https/data URL 모두 가능.
PRESET_DIR = HERE.parent / "presets" / "characters"
PRESET_MANIFEST = "preset.json"

# ══ 인코딩 속도 프리셋 (2026-12-07 추가) ════════════════════════════════════
#   job["encode_speed"] 또는 환경변수 TABLET_LONGFORM_SPEED 로 고른다. 모르는 값이면 normal.
#   ⚠ job["speed"] 는 TTS 말하기 속도다 — 인코딩 속도와 절대 섞지 않는다(필드 이름이 다르다).
#   normal : 기본·권장(libx264 veryfast crf20). 2026-12-28 태블릿 실측 10s 720p24에서 0.90s/4.06MB —
#            hw(2.16s/5.49MB)보다 2.4배 빠르고 더 작다. hw 는 이 기기에서 쓰지 않는다.
#   hw     : 실험용·이 태블릿 금지 (h264_mediacodec) — job allow_hw_encoder:true 일 때만 허용(v1.14.0)
#   fast   : 실험용 — v1.14.0 부터 요청해도 WARN 후 normal 강제
#   qc     : libx264 ultrafast crf26 + 캔버스 절반(720p→640x360 · 1080p→960x540) 검수용
ENCODE_SPEED = "normal"
AAC_CODER = "fast"          # v1.15.0 — job aac_coder (fast|slow|twoloop|anmr) 명시 옵션 · 기본 fast
_HW_OK = None            # None=아직 확인 전, True/False=확인 결과
_HW_RUNTIME_FAIL = False  # v1.9.6 — h264_mediacodec 런타임 실패 시 True → libx264 로 1회 재시도
_ENC_ALIAS = {"": "normal", "default": "normal", "medium": "normal", "orig": "normal",
              "preview": "qc", "draft": "qc", "quick": "qc",
              "fast-hw": "hw", "gpu": "hw", "hardware": "hw",
              "ultra": "fast", "veryfast": "fast"}
_ENC_SPEEDS = ("normal", "hw", "fast", "qc")


def encode_speed_from_job(job: dict) -> str:
    """job/환경변수에서 인코딩 속도 프리셋 이름을 정한다(롱폼은 encode_speed 키만 본다).

    v1.14.0 — normal / qc 만 인정한다. hw·fast 는 이 태블릿 실측에서 normal 보다 느리거나(2.4배)
    동등하고 화질만 손해라 WARN 후 normal 로 강제한다. 실험 예외는 job["allow_hw_encoder"] is True 뿐.
    """
    raw = str(job.get("encode_speed") or job.get("encode")
              or os.environ.get("TABLET_LONGFORM_SPEED") or "").strip().lower()
    if not raw:
        return "normal"
    raw = _ENC_ALIAS.get(raw, raw)
    if raw == "qc":
        return "qc"
    if raw in ("hw", "fast"):
        if job.get("allow_hw_encoder") is True:
            log(f"[enc] ⚠ encode_speed={raw} 실험 플래그(allow_hw_encoder=true)로 허용 — 이 태블릿에서는 normal 이 더 빠릅니다")
            return raw
        log(f"[enc] ⚠ encode_speed={raw} 요청은 이 태블릿에서 쓰지 않습니다"
            "(실측 normal 0.90s/4.06MB vs hw 2.16s/5.49MB) → normal 강제")
        return "normal"
    return raw if raw in _ENC_SPEEDS else "normal"


def hw_encoder_ok() -> bool:
    """MediaCodec 인코더가 이 기기에서 실제로 도는지 프로세스당 한 번만 확인한다."""
    global _HW_OK
    if _HW_OK is None:
        try:
            r = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=0.4",
                 "-pix_fmt", "nv12", "-c:v", "h264_mediacodec", "-profile:v", "main",
                 "-g", "30", "-b:v", "2M", "-f", "null", "-"],
                capture_output=True, text=True, timeout=180)
            _HW_OK = r.returncode == 0
            if not _HW_OK:
                log(f"[enc] MediaCodec 불가 → 소프트웨어 인코딩 대체 ({r.stderr.strip()[:120]})")
        except Exception as e:  # noqa: BLE001
            _HW_OK = False
            log(f"[enc] MediaCodec 확인 실패({type(e).__name__}) → 소프트웨어 인코딩 대체")
    return bool(_HW_OK)


def _enc_vargs(threads: Optional[int] = None) -> List[str]:
    """영상 인코딩 인자 — 장면 조각·자막 합성·최종 재인코딩이 모두 같은 값을 쓴다.

    normal 은 예전 그대로(libx264 veryfast crf20)라 기존 렌더 결과와 같다.
    threads — v1.14.0 장면 워커는 2스레드 고정(3~4워커 × 2 = 6~8코어 과점유 방지 · enc_tag 에 포함).
    """
    th = (["-threads", str(int(threads))] if threads else [])
    if ENCODE_SPEED == "qc":
        return th + ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p"]
    if ENCODE_SPEED == "hw" and not _HW_RUNTIME_FAIL and hw_encoder_ok():
        return th + ["-c:v", "h264_mediacodec", "-profile:v", "main", "-g", "30",
                     "-b:v", "8M", "-maxrate", "8M", "-bufsize", "8M", "-pix_fmt", "nv12"]
    if ENCODE_SPEED in ("hw", "fast"):
        # allow_hw_encoder 실험 모드에서만 도달 — 안전한 고속 경로
        return th + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
    return th + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]


def _enc_aargs() -> List[str]:
    """오디오 인자 — 검수(qc)는 용량·속도를 위해 96k."""
    if ENCODE_SPEED == "qc":
        return ["-c:a", "aac", "-aac_coder", AAC_CODER, "-b:a", "96k"]
    return ["-c:a", "aac", "-aac_coder", AAC_CODER, "-b:a", "192k"]


def aac_coder_from_job(job: Optional[dict]) -> str:
    """job `aac_coder` 정규화 — ffmpeg AAC 코더(fast|slow|twoloop|anmr). 모르는 값은 fast."""
    raw = str((job or {}).get("aac_coder") or "").strip().lower()
    return raw if raw in ("fast", "slow", "twoloop", "anmr") else "fast"


def aac_coder_selfcheck(coder: Optional[str] = None) -> dict:
    """A5 (v1.17.0-track1) — -aac_coder fast 기본값·이 ffmpeg 지원 여부 자가점검(0.3초 무음 인코드)."""
    c = str(coder or AAC_CODER or "fast")
    out = {"coder": c, "ok": False, "rc": None, "err": ""}
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=0.3",
           "-c:a", "aac", "-aac_coder", c, "-b:a", "96k", "-t", "0.3", "-f", "null", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        out["rc"] = r.returncode
        out["ok"] = r.returncode == 0
        out["err"] = (r.stderr or "").strip()[-200:]
    except Exception as e:  # noqa: BLE001
        out["err"] = f"{type(e).__name__}: {e}"
    return out


# ════════════════════════════════════════════════════════════════════════════
# v1.7.0 (2026-12-11) — ① xgoback 프리셋 ② 자동 끝무음 트림 + QC 게이트
#                      ③ -14.5 LUFS 정규화 + 검수용 540p 저용량 MP4
# ════════════════════════════════════════════════════════════════════════════
# 「엑스의 고백」 2편(EP02) 고정 규격 — --preset xgoback 또는 job "preset":"xgoback"
XGOBACK_PRESET: Dict[str, object] = {
    "resolution": "720p", "width": 1280, "height": 720, "fps": 24,
    "sub_style": "underline", "sub_font": "Pretendard-Bold.otf", "sub_scale": 1.19,
    "highlight_numbers": True, "speaker_color": "#8A3E4A",
    "bgm": {"volume": 0.1, "duck": False},
    # 2026-12-27 사용자 지시 — --preset xgoback 기본 scene_gap 0.45 → 0.12 (job 에 명시하면 그 값 존중)
    "end_tail_s": 2.0, "scene_gap": 0.12,
    "notice": "실제 사례와 통계를 바탕으로 재구성한 창작물",
}
PRESETS: Dict[str, dict] = {"xgoback": XGOBACK_PRESET, "xgoback_wattasi": dict(XGOBACK_PRESET, sub_theme="wattasi")}
# 끝 무음 자동 트림 — 말끝 0.18초만 남긴다(longform_qc 강제 규칙 3과 같은 값)
AUTO_TRIM_KEEP_S = 0.18
AUTO_TRIM_DB = -40.0
# 무음 컷(대사가 없는 연출용 무음 비트) 표시 키 — 오토트림 예외(2026-12-18)
SILENT_FLAG_KEYS = ("silent", "is_silent", "silent_cut", "no_tts", "no_voice", "mute")
# 대사·자막·음성 원문으로 보는 키
SCENE_TEXT_KEYS = ("text", "subtitle", "tts_text", "say", "narration", "tts")
# 자동 후처리 기본값
LOUDNORM_I = -14.5
LOUDNORM_TP = -2.0
LOUDNORM_LRA = 11.0

# ════════════════════════════════════════════════════════════════════════════
# v1.9.6 (2026-12-23) — 자동 검수·교정 루프 · 표정 매핑 · 자막 1줄 분할 공용
# ════════════════════════════════════════════════════════════════════════════
QCCTX: Dict[str, object] = {}      # 이번 렌더의 QC 리포트 재료(qc_report.json · qc_summary.html)
_ACTIVE_PIN_JOB: Optional[str] = None   # v1.12.0 — 실행 중 잡 pin(manifest_prune 보호)

# 표정 의미 기반 안전 매핑 — 요청한 표정이 프리셋에 없으면 가장 가까운 보유 표정으로
# 자동 매핑한다(2026-12-23). 매핑 후보조차 없으면 precheck FAIL 로 차단한다.
EXPRESSION_SAFE_MAP: Dict[str, List[str]] = {
    "cry": ["wail", "despair", "sad"],
    "crying": ["wail", "despair", "sad"],
    "nervous": ["dread", "panic", "exhausted"],
    "anxious": ["dread", "panic", "nervous"],
    "worried": ["dread", "exhausted", "nervous"],
    "insomnia": ["exhausted", "hollow", "numb"],
    "sad": ["despair", "bitter", "hollow", "numb"],
    "depressed": ["despair", "hollow", "numb"],
    "angry": ["rage", "bitter"],
    "mad": ["rage"],
    "smile": ["base_smile", "smile"],
    "happy": ["base_smile", "smile"],
    "shocked": ["shock", "panic"],
    "surprised": ["shock", "panic"],
    "tired": ["exhausted", "numb"],
    "blank": ["numb", "hollow"],
    "confused": ["dread", "numb"],
    "scared": ["dread", "panic"],
    "fear": ["dread", "panic"],
    "hopeless": ["despair", "hollow", "numb"],
    "shame": ["despair", "bitter", "numb"],
    "ashamed": ["despair", "bitter", "numb"],
    "calm": ["base_neutral", "numb"],
    "neutral": ["base_neutral"],
    "serious": ["bitter", "base_neutral"],
    "confident": ["base_smile", "base_neutral"],
    "resentful": ["bitter", "rage"],
    "gloomy": ["despair", "hollow", "numb"],
    "helpless": ["despair", "hollow", "numb"],
}
XGOBACK_STYLE_CHANNELS = ("jp", "xgoback")
XGOBACK_STYLE_PRESETS = ("xgoback", "xgoback_wattasi")
XGOBACK_STYLE_TTS = ("xgoback_main", "xgoback_save", "blend_baeksutal", "blend_baeksutal_38")


def canonical_tts_preset(name) -> str:
    """TTS 프리셋 이름·별칭(예: blend38) → 실제 프리셋 이름(소문자). 모르면 입력값 소문자 그대로."""
    s = str(name or "").strip()
    if not s:
        return ""
    try:
        p = _resolve_tts_preset(s)
        if p and p.get("name"):
            return str(p["name"]).strip().lower()
    except Exception:  # noqa: BLE001
        pass
    return s.lower()


def is_xgoback_job(job: dict) -> bool:
    """『엑스의 고백』 편인가 — 채널 jp/xgoback · preset xgoback* · 확정 TTS xgoback*/blend_baeksutal*(별칭 해석)."""
    ch = str(job.get("channel") or "").strip().lower()
    pre = str(job.get("preset") or "").strip().lower()
    tp = canonical_tts_preset(job.get("tts_preset"))
    return ch in XGOBACK_STYLE_CHANNELS or pre in XGOBACK_STYLE_PRESETS or tp in XGOBACK_STYLE_TTS


# ── v1.15.0 (2026-12-29) 프리셋 하드 락 — job strict_preset / preset_lock · CLI --strict-preset ──
#   공식 TTS 프리셋(case404_main 등)의 모델·음성·스타일 파일·atempo 등이 바뀌면 실행을 차단(exit 2).
OFFICIAL_TTS_PRESET_LOCKS: Dict[str, Dict[str, object]] = {
    "xgoback_main": {"engine": "gemini", "model": "gemini-3.8-flash-tts", "voice": "Algenib",
                    "style_file": "tts_styles/xgoback_algenib_haera.txt", "atempo": 1.10,
                    "stop_silence": 0.35, "tighten_max_s": 0.35, "temperature": None,
                    "style_sha256": "90e715ff18015d809308106a25fb2f8fc114bcc58d4d40bc33093410ca426277"},
    "xgoback_save": {"engine": "gemini", "model": "gemini-3.8-flash-tts", "voice": "Fenrir",
                    "style_file": "tts_styles/fenrir_haera_save.txt", "atempo": 1.25,
                    "stop_silence": 0.55, "tighten_max_s": 0.55, "temperature": None,
                    "style_sha256": "90e715ff18015d809308106a25fb2f8fc114bcc58d4d40bc33093410ca426277"},
    "blend_baeksutal": {"engine": "gemini", "model": "gemini-2.5-flash-preview-tts", "voice": "Puck",
                        "style_file": "tts_styles/puck_baeksutal_act.txt", "atempo": 1.0,
                        "stop_silence": 0.55, "tighten_max_s": 0.55, "temperature": 1.0,
                        "style_sha256": "a14c389e43dac7e30dc749cdd08cf9f4df66a6537e9c1e8f18d38355561e4a30"},
    "blend_baeksutal_38": {"engine": "gemini", "model": "gemini-3.8-flash-tts", "voice": "Puck",
                           "style_file": "tts_styles/puck_baeksutal_act.txt", "atempo": 1.0,
                           "stop_silence": 0.55, "tighten_max_s": 0.55, "temperature": 1.0,
                           "style_sha256": "a14c389e43dac7e30dc749cdd08cf9f4df66a6537e9c1e8f18d38355561e4a30"},
    "case404_main": {"engine": "gemini", "model": "gemini-2.5-flash-preview-tts", "voice": "Rasalgethi",
                    "style_file": "tts_styles/case404_rasalgethi.txt", "atempo": 1.15,
                    "stop_silence": 0.55, "tighten_max_s": 0.55, "temperature": None,
                    "style_sha256": "031ccf7a19df30f1672e8b9c99e8a37ccef3d60eafdf0843ff80ca137a420e99"},
}


def _norm_voice_name(v) -> str:
    s = str(v or "").strip()
    if s.lower().startswith("gemini:"):
        s = s.split(":", 1)[1].strip()
    if "-" in s:
        s = s.rsplit("-", 1)[-1]
    return s.lower()


def strict_preset_violations(job: dict) -> List[str]:
    """공식 TTS 프리셋 무결성 검사 — 위반 목록(빈 목록이면 통과). strict_preset/preset_lock 일 때만 호출."""
    viol: List[str] = []
    pn = job.get("tts_preset")
    inline = pn if isinstance(pn, dict) else None
    name = canonical_tts_preset(pn.get("name") if inline else pn)
    if name not in OFFICIAL_TTS_PRESET_LOCKS:
        # 공식 프리셋이 아닌 인라인·커스텀 프리셋은 잠금 대상 아님
        return viol
    lock = OFFICIAL_TTS_PRESET_LOCKS[name]
    resolved: Optional[dict] = None
    if inline is not None:
        resolved = dict(inline)
    else:
        try:
            resolved = _resolve_tts_preset(name)
        except Exception:  # noqa: BLE001
            resolved = None
    if not isinstance(resolved, dict):
        viol.append(f"preset_missing:{name}")
        return viol

    def _eq(k: str, a, b) -> bool:
        if a is None or b is None:
            return a is None and b is None
        try:
            return abs(float(a) - float(b)) <= 1e-4
        except (TypeError, ValueError):
            return str(a).strip().lower() == str(b).strip().lower()

    for k in ("engine", "model", "voice", "style_file", "atempo", "stop_silence",
              "tighten_max_s", "temperature"):
        if k not in lock:
            continue
        if inline is not None and k not in inline:
            continue          # 인라인 프리셋은 적은 필드만 봐도 잠금 기준 위반이면 잡는다
        if not _eq(k, resolved.get(k), lock.get(k)):
            viol.append(f"preset_tampered:{name}.{k}={resolved.get(k)!r}!=lock {lock.get(k)!r}")
    sf = str(lock.get("style_file") or "")
    sp = HERE / sf
    if not sp.exists():
        viol.append(f"preset_style_missing:{name}:{sf}")
    else:
        try:
            got = hashlib.sha256(sp.read_bytes()).hexdigest()
            if str(lock.get("style_sha256") or "") and got != lock["style_sha256"]:
                viol.append(f"preset_style_tampered:{name}:{sf}")
        except Exception:  # noqa: BLE001
            viol.append(f"preset_style_unreadable:{name}:{sf}")
    # job 최상위 오버라이드도 잠근다(모델·음성·atempo·스타일·엔진)
    if job.get("voice") not in (None, ""):
        if _norm_voice_name(job.get("voice")) != _norm_voice_name(lock.get("voice")):
            viol.append(f"job_voice_override:{job.get('voice')!r}!={lock.get('voice')!r}")
    if job.get("speed") not in (None, ""):
        if not _eq("atempo", job.get("speed"), lock.get("atempo")):
            viol.append(f"job_speed_override:{job.get('speed')!r}!={lock.get('atempo')!r}")
    if job.get("tts_engine") not in (None, ""):
        if str(job.get("tts_engine")).strip().lower() != str(lock.get("engine") or "").lower():
            viol.append(f"job_engine_override:{job.get('tts_engine')!r}!={lock.get('engine')!r}")
    if job.get("tts_style") not in (None, ""):
        try:
            st_txt = sp.read_text(encoding="utf-8").strip() if sp.exists() else ""
        except Exception:  # noqa: BLE001
            st_txt = ""
        if st_txt and " ".join(str(job.get("tts_style")).split()) != " ".join(st_txt.split()):
            viol.append("job_style_override:tts_style differs from preset style file")
    return viol


def strict_preset_enabled(job: dict) -> bool:
    """job strict_preset / preset_lock 또는 env TABLET_STRICT_PRESET 이 켜져 있는가."""
    for k in ("strict_preset", "preset_lock"):
        v = job.get(k)
        if v is True or str(v).strip().lower() in ("1", "true", "on", "yes", "strict", "lock"):
            return True
    ev = str(os.environ.get("TABLET_STRICT_PRESET") or "").strip().lower()
    return ev in ("1", "true", "on", "yes", "strict", "lock")


# ════════════════════════════════════════════════════════════════════════════
# v1.17.0-track1 (2026-12-30) B1 — 저속·늘임 말투 precheck ERROR (사용자 확정)
#   · 일괄 speed < 1.10 ERROR — Algenib 1.10 포함 speed >= 1.10 은 전부 허용, 미만은 채널 무관 차단.
#   · 지시문 어휘("느리고", "길게 늘여서", "문장 끝을 고르게 늘이며", "끊어서") 포함 시에도 동일 ERROR.
#   · job["allow_slow_speed"]=true 만 수동 예외(WARN 후 진행).
# ════════════════════════════════════════════════════════════════════════════
MIN_TTS_SPEED = float(getattr(RC, "MIN_TTS_SPEED", 1.10)) if RC is not None else 1.10
SLOW_STYLE_PHRASES = tuple(getattr(RC, "SLOW_STYLE_PHRASES",
                                   ("느리고", "길게 늘여서", "문장 끝을 고르게 늘이며", "끊어서")))


def _slow_speed_allowed(job: dict) -> bool:
    v = (job or {}).get("allow_slow_speed")
    return v is True or str(v).strip().lower() in ("1", "true", "on", "yes")


def slow_speed_violations(job: dict) -> dict:
    """B1 — 저속(speed < 1.10)·저속 말투 지시문 검사. errors 가 비면 통과.

    job 기본 속도(프리셋 atempo 반영) + 장면별 sc.speed · job/장면 지시문을 모두 본다.
    """
    job = job or {}
    errors: List[dict] = []
    warnings: List[dict] = []
    checked = {"speeds": 0, "styles": 0, "scenes": 0}
    # 잡 기본 속도·지시문 — 프리셋이 있으면 프리셋 atempo/style 이 이긴다(render() 와 같은 규칙)
    try:
        _ctx = _acting_tts_context(job)
        base_speed = float(_ctx.get("tts_speed") or DEFAULT_SPEED)
        base_style = str(_ctx.get("tts_style") or job.get("tts_style") or "")
    except Exception:  # noqa: BLE001
        try:
            base_speed = float(job.get("speed") or DEFAULT_SPEED)
        except (TypeError, ValueError):
            base_speed = DEFAULT_SPEED
        base_style = str(job.get("tts_style") or "")
    min_s = MIN_TTS_SPEED

    def _chk_speed(scope: str, sid: str, sp):
        checked["speeds"] += 1
        try:
            v = float(sp)
        except (TypeError, ValueError):
            return
        if v < min_s - 1e-9:
            msg = (f"{sid} speed={v:.3f} < 하한 {min_s:.2f} — 저속 TTS 금지(B1). "
                   f"해결: speed 를 {min_s:.2f} 이상으로 올리거나 프리셋 atempo 를 {min_s:.2f} 이상으로 바꾸세요 "
                   f"(수동 예외는 job allow_slow_speed=true)")
            errors.append({"id": sid, "type": "slow_speed", "scope": scope, "speed": v,
                           "min_speed": min_s, "message": msg})

    def _chk_style(scope: str, sid: str, st):
        checked["styles"] += 1
        text = " ".join(str(st or "").split())
        if not text:
            return
        for ph in SLOW_STYLE_PHRASES:
            if ph and ph in text:
                msg = (f"{sid} 지시문에 저속·늘임 말투 어휘 '{ph}' — B1 금지. "
                       f"해결: '빠르고 또렷하게'처럼 속도↑·늘임 없는 지시문으로 바꾸세요")
                errors.append({"id": sid, "type": "slow_style_phrase", "scope": scope,
                               "phrase": ph, "message": msg})
                break

    _chk_speed("job", "job", base_speed)
    if job.get("speed") not in (None, ""):
        try:
            if abs(float(job.get("speed")) - base_speed) > 1e-9:
                _chk_speed("job", "job.speed", job.get("speed"))
        except (TypeError, ValueError):
            pass
    _chk_style("job", "job", base_style)
    for i, sc in enumerate(job.get("scenes") or []):
        if not isinstance(sc, dict):
            continue
        checked["scenes"] += 1
        sid = str(sc.get("id") or f"scene {i + 1}")
        if sc.get("speed") not in (None, ""):
            _chk_speed("scene", sid, sc.get("speed"))
        if str(sc.get("tts_style") or "").strip():
            _chk_style("scene", sid, sc.get("tts_style"))
    allow = _slow_speed_allowed(job)
    if allow and errors:
        warnings = [dict(e, message=str(e.get("message")) + " [allow_slow_speed=true 예외로 WARN 통과]") for e in errors]
        errors = []
    rep = {"gate": "slow_speed_b1", "verdict": "FAIL" if errors else ("WARN" if warnings else "PASS"),
           "min_speed": min_s, "phrases": list(SLOW_STYLE_PHRASES), "allow_slow_speed": allow,
           "counts": {"speeds": checked["speeds"], "styles": checked["styles"], "scenes": checked["scenes"],
                      "errors": len(errors), "warnings": len(warnings)},
           "errors": errors, "warnings": warnings}
    return rep


def slow_speed_precheck(job: dict) -> bool:
    """B1 — precheck 실행(로그 + QCCTX 기록). False 면 render() 가 exit 2 로 중단한다."""
    rep = slow_speed_violations(job)
    QCCTX["slow_speed_gate"] = rep
    _c = rep.get("counts") or {}
    if rep["verdict"] == "FAIL":
        for e in rep.get("errors") or []:
            log(f"[slow-speed] ❌ [{e.get('id')}] {e.get('message')}")
        log(f"[longform] ❌ precheck 저속 말투/속도 {len(rep.get('errors') or [])}건(B1) — 하한 speed {MIN_TTS_SPEED:.2f} · "
            "렌더를 중단합니다(exit 2). 수동 예외만 job allow_slow_speed=true")
        return False
    for w in rep.get("warnings") or []:
        log(f"[slow-speed] ⚠ [{w.get('id')}] {w.get('message')}")
    log(f"[slow-speed] ✅ B1 PASS — speed 하한 {MIN_TTS_SPEED:.2f} · 검사 {_c.get('speeds', 0)}종 · "
        f"지시문 {_c.get('styles', 0)}종 · 장면 {_c.get('scenes', 0)}컷")
    return True


# ════════════════════════════════════════════════════════════════════════════
# v1.10.0 (2026-12-24) — 『엑스의 고백』 업로드 필수 체크리스트 자동 출력
#   · xgoback 렌더가 완료되면 qc_report.json 에 upload_checklist 객체를 넣고,
#     out/upload_checklist.json 저장 + 로그 맨 밑에 [XGOBACK UPLOAD CHECKLIST — MANDATORY] 배너.
#   · 다른 채널(c404 등)과 preview_sample 렌더는 build_upload_checklist() 가 None → 영향 0.
# ════════════════════════════════════════════════════════════════════════════
def build_upload_checklist(job: dict) -> Optional[dict]:
    """『엑스의 고백』(xgoback) 업로드 필수 체크리스트 객체 (v1.11.0). 타 채널이면 None."""
    if not is_xgoback_job(job):
        return None
    if job.get("preview_sample") or job.get("preview"):
        return None      # 샘플 프리뷰 렌더는 실제 업로드 대상이 아니다
    return {
        "channel": "xgoback",
        "visibility": "public",
        "title_rule": ("모바일 30~35자 압축 · '고백' 단어 제외(썸네일 배지에 이미 있음) · "
                       "앞 20자 가격/손실 숫자+결론"),
        "thumbnail_ab": ("A: 완전 오열 단독 / B: / 대각선 분할(좌상 해피 vs 우하 오열) · "
                         "10~12° 기울임+줄 기울기 · 숫자만 #FFD400 · 좌상단 빨간 '엑스의 고백' 배지"),
        "end_screen_required": True,
        "end_screen_window": "last_8s (outro)",
        "end_screen_elements": [
            {"type": "subscribe", "placement": "left character pointing hand"},
            {"type": "video", "slot": "top", "rect_1280x720": [704, 91, 448, 252]},
            {"type": "video", "slot": "bottom", "rect_1280x720": [704, 365, 448, 252]},
        ],
        "end_screen_automation_hint": ("편집기 요소 클릭만 하면 포커스가 다이얼로그에 남음. 반드시 내부 "
                                       ".ytp-ce-element에 .focus() 후 키보드 Arrow 키(1회=8 CSS px ≈ 21.4px @1280x720)로 이동. "
                                       "구독 요소는 추가 직후 기본 20초이므로 시작 시간을 반드시 아웃트로 마지막 8초(박스 등장 프레임)로 수정!"),
        # ── v1.11.0 (2026-12-26) — 2026-12-26 확정 규칙 3종(나라 노션 §9 · 회의실 공지) ──
        "endscreen_fingertip": {
            "placed_in": "아웃트로 프레임(영상 끝 5~8초 전) — 박스 등장 프레임에 배치",
            "align": "구독 배지 중심을 검지 손끝 높이(y≈340.5 @1280×720)에 정렬 — 간격 ~35px",
            "reload_eyeball_required": True,
            "start_time_check": "구독 시작 시각이 본편을 덮지 않도록 아웃트로 시작 시각(영상 끝 8초)을 확인",
        },
        "thumb_crop_check": ("A/B 원본(1280×720)을 직접 열어 모자·머리·턱 잘림 0건 확인 — "
                             "1건이라도 잘렸으면 반려·재제작"),
        "private_first_review": ("최종 확인 전 public 전환·삭제·완료 공지 금지 — "
                                 "비공개(뜨는 예약 비공개) 검수 후 승인 뒤에만 공개"),
        "pinned_comment": "현실 질문 + 맨 끝 구독 유도 1줄 필수",
        "bgm_credit": "AI 생성 BGM 사용 시 외부 출처 표기 금지",
    }


XGOBACK_UPLOAD_CHECKLIST_BANNER = "\n".join([
    "================ [XGOBACK UPLOAD CHECKLIST — MANDATORY] ================",
    "1. 공개 범위: 전체 공개 (public) — 일부 공개 금지 · 단 최종 확인 전 public 전환·삭제 금지(비공개 검수 후 승인 뒤 공개)",
    "2. 제목 공식: '고백' 제외(썸네일 배지로 대체) · 30~35자 압축 · 앞 20자 숫자+결론",
    "3. 썸네일 A/B: A(완전 오열) / B('/' 대각선 해피 vs 오열 · 기울기 · 숫자만 #FFD400 · 좌상단 빨간 '엑스의 고백' 배지) · A/B 원본 1280×720 모자·머리·턱 잘림 0건 확인",
    "4. 최종 화면(End Screen, 마지막 8초): 왼쪽 손 가리키는 곳 구독 원형 프로필 + 오른쪽 위아래 추천 영상 2칸 (위 x704-1151 y91-342 / 아래 x704-1151 y365-616)",
    "   ※ 손끝 정렬: 구독 배지 중심을 검지 손끝 높이(y≈340.5, 간격 ~35px @1280×720)에 — 재로딩 눈검수 필수 · 시작 시각이 본편을 덮지 않게 아웃트로 시작(영상 끝 8초) 확인",
    "   ※ 자동화 팁: .ytp-ce-element 에 .focus() 후 Arrow 키 이동(1회≈21.4px). 구독 기본 20초→마지막 8초로 반드시 수정!",
    "5. 고정 댓글: 질문 + 맨 끝 구독 유도 1줄 필수",
    "6. BGM 출처: AI 생성 BGM이므로 설명란 외부 출처 표기 금지",
    "7. 비공개 검수 우선: 최종 확인 전 public 전환·삭제·완료 공지 금지 — 비공개 검수 후 승인 시에만 공개",
    "========================================================================",
])


def format_upload_checklist_banner(chk: Optional[dict]) -> str:
    """업로드 체크리스트 배너 문자열 — chk 가 None(타 채널)이면 빈 문자열."""
    return XGOBACK_UPLOAD_CHECKLIST_BANNER if chk else ""


def emit_upload_checklist(job: dict, out_dir: Optional[Path] = None) -> Optional[dict]:
    """xgoback 렌더 완료 시 호출 — upload_checklist.json 저장 + 로그 맨 밑 배너 출력 (v1.10.1).

    반환: 체크리스트 dict (타 채널·프리뷰면 None → 아무것도 출력하지 않는다).
    """
    chk = build_upload_checklist(job)
    if chk is None:
        return None
    if out_dir is not None:
        try:
            (Path(out_dir) / "upload_checklist.json").write_text(
                json.dumps(chk, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:  # noqa: BLE001 — 저장 실패해도 렌더 결과는 그대로
            log(f"[upload] ⚠ upload_checklist.json 저장 실패: {type(e).__name__}: {e}")
    log(XGOBACK_UPLOAD_CHECKLIST_BANNER)
    return chk


def tts_numerals(text: str) -> Tuple[str, int]:
    """TTS 입력 전용 아라비아 숫자 → 한글 독음(tts_ko_numerals.py). 화면 자막은 건드리지 않는다."""
    if _ko_numerals_stats is not None:
        return _ko_numerals_stats(text)
    conv = ko_num_to_tts(text)
    return conv, (1 if conv != text else 0)


def _note_tts_num(count: int, raw: str = "", converted: str = "") -> None:
    """TTS 독음 변환 건수를 QCCTX 에 누적한다(qc_report.json·qc_summary.html 참고 정보)."""
    if count <= 0:
        return
    try:
        cur = int(QCCTX.get("tts_numerals_count") or 0) + int(count)
        QCCTX["tts_numerals_count"] = cur
        samples = QCCTX.setdefault("tts_numerals_samples", [])
        if isinstance(samples, list) and len(samples) < 12:
            samples.append({"before": str(raw)[:80], "after": str(converted)[:80]})
    except Exception:  # noqa: BLE001
        pass


# ── 밑줄 자막 1줄 cue 자동 분할 (2026-12-23 자막 규칙) — 실제 폰트 폭 기준 ──
_NUMBER_WORD_RE = re.compile(r"^(?:\d[\d,]*(?:\.\d+)?[십백천만억조]*|[영일이삼사오육칠팔구십백천만억조]+)$")
_CUE_UNIT_STARTS = ("퍼센트", "개월", "시간", "마리", "프로", "%", "할", "원", "대", "석", "명", "살",
                    "세", "해", "달", "년", "개", "번", "초", "분", "미터", "배", "층", "곳", "잔", "권")


def _looks_number_word(w: str) -> bool:
    w = re.sub(r"[.,!?\"'()\[\]]", "", w or "")
    return bool(w and _NUMBER_WORD_RE.match(w))


def _bad_cue_break(prev_w: str, next_w: str) -> bool:
    """숫자와 단위(원·명·대…) 또는 숫자와 숫자를 줄바꿈으로 떼면 안 된다."""
    if not prev_w or not next_w:
        return False
    nxt = next_w.lstrip("(['\"")
    if _looks_number_word(prev_w) and any(nxt.startswith(u) for u in _CUE_UNIT_STARTS):
        return True
    if _looks_number_word(prev_w) and _looks_number_word(next_w):
        return True
    return False


def _split_oversized_words(words: List[str], font, max_w: float) -> List[str]:
    out: List[str] = []
    for w in words:
        if font.getlength(w) <= max_w:
            out.append(w)
            continue
        buf = ""
        for ch in w:
            if not buf or font.getlength(buf + ch) <= max_w:
                buf += ch
            else:
                out.append(buf)
                buf = ch
        if buf:
            out.append(buf)
    return out


def _split_single_line_cues(text: str, font, max_w: float) -> List[str]:
    """폭을 넘는 문장을 실제 폰트 폭 기준 1줄 cue 여러 개로 나눈다(2줄 스택 금지 · 2026-12-23).

    subtitle_splitter.split_single_line 과 같은 DP 방식 — 문장부호 뒤 호흡을 살리고
    숫자+단위 사이는 끊지 않는다. 모든 cue 폭 ≤ max_w(한 단어가 더 길면 글자 단위로 자른다).
    """
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    max_w = float(max_w)
    if font.getlength(text) <= max_w:
        return [text]
    words = _split_oversized_words(text.split(" "), font, max_w)
    n = len(words)
    if n <= 1:
        return words
    W = [[0.0] * (n + 1) for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n + 1):
            W[i][j] = float(font.getlength(" ".join(words[i:j])))
    # 단순 탐욕 줄 수부터 시작
    k, cur = 1, ""
    for w in words:
        test = (cur + " " + w).strip()
        if not cur or font.getlength(test) <= max_w:
            cur = test
        else:
            k += 1
            cur = w
    while k <= n:
        INF = float("inf")
        dp = [[INF] * (k + 1) for _ in range(n + 1)]
        back = [[-1] * (k + 1) for _ in range(n + 1)]
        dp[0][0] = 0.0
        for j in range(1, n + 1):
            for l in range(1, min(k, j) + 1):
                for i in range(l - 1, j):
                    if dp[i][l - 1] == INF:
                        continue
                    wd = W[i][j]
                    overflow = 0.0 if (j - i == 1 and wd > max_w) else (0.0 if wd <= max_w else 1e12 + wd)
                    slack = max(0.0, max_w - wd)
                    cost = slack * slack + overflow
                    if j < n and not words[j - 1].endswith((".", "!", "?", "…", ",", "요")):
                        cost += (0.18 * max_w) ** 2
                    if j < n and _bad_cue_break(words[j - 1], words[j]):
                        cost += (0.65 * max_w) ** 2
                    total_c = dp[i][l - 1] + cost
                    if total_c < dp[j][l]:
                        dp[j][l] = total_c
                        back[j][l] = i
        if dp[n][k] < INF:
            cuts = []
            j, l = n, k
            while l > 0:
                i = back[j][l]
                cuts.append((i, j))
                j, l = i, l - 1
            cuts.reverse()
            return [" ".join(words[i:j]) for i, j in cuts]
        k += 1
    return words


def _underline_metrics(w: int, h: int, sub_scale: float, font_path: Path):
    """밑줄 자막 글자 크기·안전폭·폰트 — underline_subtitle_layer 와 같은 규칙."""
    UL = _underline_mod()
    px = max(24, int(h * 0.062 * (sub_scale or 1.0)))
    max_w = int(w * 0.78)
    if UL is None:
        return _font(font_path, px), px, max_w
    _ul_set_font(UL, font_path)
    return UL.font(px), px, max_w


def _auto_cues_for(text: str, font_path: Path, w: int, h: int, sub_scale: float) -> List[str]:
    """밑줄 자막용 1줄 cue 목록 — 폭을 넘으면 자동 분할한다(2026-12-23)."""
    txt = re.sub(r"\s+", " ", text or "").strip()
    if not txt:
        return []
    font, _px, max_w = _underline_metrics(w, h, sub_scale, font_path)
    return _split_single_line_cues(txt, font, max_w)


def _auto_cue_weights(chunks: List[str], font_path: Path, w: int, h: int, sub_scale: float) -> List[float]:
    """자동 분할 cue 의 표시 시간 가중치 — 실제 폰트 폭 비례."""
    font, _px, _mw = _underline_metrics(w, h, sub_scale, font_path)
    return [max(1.0, float(font.getlength(c))) for c in chunks]


# ── 표정 매핑 헬퍼 (precheck·렌더 공용) ────────────────────────────────────
def _expr_is_valid_key(key: str) -> bool:
    if key in RIG_KEYS:
        return False
    if any(key.endswith("_" + rk) for rk in EXPR_RIG_SUFFIXES):
        return False
    return True


def expr_keys_of_preset(preset_name: str) -> Optional[List[str]]:
    """프리셋이 실제로 가진 표정 키 목록(리깅·표정별 리깅 접미사 제외). 없으면 None."""
    p = load_preset(preset_name) if preset_name else None
    if not p:
        return None
    return sorted(k for k in (p.get("frames") or {}) if _expr_is_valid_key(k))


def map_expression(expr: str, expr_keys) -> Tuple[str, str]:
    """요청 표정 → (실제로 쓸 표정, 'exact'|'mapped'|'missing')."""
    expr = str(expr or "base").strip() or "base"
    if expr == "base" or expr in (expr_keys or ()):
        return expr, "exact"
    for cand in EXPRESSION_SAFE_MAP.get(expr.lower(), []):
        if cand in (expr_keys or ()):
            return cand, "mapped"
    return "base", "missing"


def _job_char_preset_names(job: dict) -> Dict[str, str]:
    """캐릭터 id → 프리셋 이름 (job.characters / job.character)."""
    out: Dict[str, str] = {}
    chars = job.get("characters") if isinstance(job.get("characters"), dict) else {}
    for cid, spec in chars.items():
        if isinstance(spec, dict):
            out[str(cid)] = str(spec.get("preset") or "")
        elif isinstance(spec, str):
            out[str(cid)] = spec
    ch0 = job.get("character") if isinstance(job.get("character"), dict) else {}
    if ch0.get("preset"):
        out["default"] = str(ch0.get("preset"))
    return out


def expression_issues(job: dict) -> dict:
    """장면 표정 요청 ↔ 프리셋 보유 표정 — 자동 매핑 내역과 매핑 불가(차단) 목록.

    반환 {"mappings":[{scene,id,char,requested,mapped}], "missing":[{scene,id,char,requested,available}]}
    """
    mappings: List[dict] = []
    missing: List[dict] = []
    presets = _job_char_preset_names(job)
    keys_cache: Dict[str, Optional[List[str]]] = {}

    def _keys_for(cid: str, item: dict) -> Optional[List[str]]:
        pname = str(item.get("preset") or presets.get(cid) or "")
        if cid == "default" and not pname and "default" not in presets:
            pname = presets.get("default") or ""
        if pname not in keys_cache:
            keys_cache[pname] = expr_keys_of_preset(pname) if pname else None
        return keys_cache[pname]

    scenes = job.get("scenes") or []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        raw_list = sc.get("characters")
        items: List[dict] = []
        if isinstance(raw_list, list) and raw_list:
            for it in raw_list:
                if isinstance(it, str):
                    items.append({"id": it})
                elif isinstance(it, dict):
                    items.append(dict(it))
        elif sc.get("char") == "none":
            items = []
        elif sc.get("char") or sc.get("char2"):
            items.append({"id": str(sc.get("char") or "default")})
            if sc.get("char2"):
                items.append({"id": str(sc.get("char2"))})
        else:
            items.append({"id": "default"})
        exprs_map = sc.get("expressions") if isinstance(sc.get("expressions"), dict) else {}
        for it in items:
            cid = str(it.get("id") or it.get("char") or it.get("preset") or "default")
            expr = str(it.get("expression") or exprs_map.get(cid) or "")
            if not expr and len(items) == 1:
                expr = str(sc.get("expression") or "base")
            expr = expr or "base"
            keys = _keys_for(cid, it)
            if keys is None:
                continue          # 프리셋을 못 찾으면 판단 보류(렌더 때 경고)
            use, how = map_expression(expr, keys)
            if how == "mapped":
                mappings.append({"scene": i + 1, "id": sid, "char": cid,
                                 "requested": expr, "mapped": use})
            elif how == "missing":
                avail = sorted(k for k in keys if k != "base")
                missing.append({"scene": i + 1, "id": sid, "char": cid,
                                "requested": expr, "available": avail})
    return {"mappings": mappings, "missing": missing}


# ── 라우드니스/TP 자동 교정 (Auto-Heal) ────────────────────────────────────
def autoheal_loudness(mp4: Path, tag: str = "", max_tries: int = 2) -> dict:
    """v1.14.0 — finalize_loudness 위임 래퍼(기존 시그니처·반환 키 호환: ok/attempts/before/after/steps).

    v1.13.5 의 '같은 gain·같은 리미터 명령 반복(max_tries=2)' 은 폐지 — 동일 명령 반복 금지.
    """
    res = dict(finalize_loudness(mp4, None, tag=tag))
    res["tag"] = tag
    res.setdefault("steps", [])
    return res


def normalize_characters(job: dict) -> dict:
    """job 최상위 `characters` 를 항상 dict 로 만든다 — 리스트·누락·빈 값에도 죽지 않는다.

    - 리스트  [{"id":"c0",...}, "c1"] → {"c0": {...}, "c1": {"id":"c1"}}
    - dict    {"c0": {...}}           → 그대로(값이 문자열이면 {"preset": 값})
    - 그 외/빈 값/누락                → {}
    씬별 `scenes[].characters` 는 _scene_placements 가 이미 안전하게 처리하므로 건드리지 않는다.
    (2026-12-11: 리스트가 오면 `(job.get("characters") or {}).items()` 에서 AttributeError 로 죽던 문제)
    """
    raw = job.get("characters")
    out: Dict[str, dict] = {}
    skipped_none = 0
    if isinstance(raw, dict):
        for k, v in raw.items():
            cid = str(k)
            if isinstance(v, dict):
                item = dict(v)
            elif isinstance(v, str) and v.strip():
                item = {"preset": v.strip()}
            else:
                item = {}
            item.setdefault("id", cid)
            if cid.lower() == "none":       # {"id":"none"} 은 '캐릭터 없음' 표시 — 실제 캐릭터로 만들지 않는다
                skipped_none += 1
                continue
            out[cid] = item
    elif isinstance(raw, list):
        for n, it in enumerate(raw):
            if isinstance(it, str) and it.strip():
                out[it.strip()] = {"id": it.strip()}
            elif isinstance(it, dict):
                cid = str(it.get("id") or it.get("char") or it.get("preset") or f"c{n}")
                item = dict(it)
                item.setdefault("id", cid)
                if cid.lower() == "none":   # '캐릭터 없음' 표시 — 기본 캐릭터가 겹치지 않게 여기서 걸러 낸다
                    skipped_none += 1
                    continue
                out[cid] = item
            elif it is not None:
                log(f"[characters] {n + 1}번 항목({type(it).__name__})은 무시합니다")
    elif raw not in (None, "", 0):
        log(f"[warn] job.characters 형식({type(raw).__name__})이 잘못돼 빈 객체로 처리합니다")
    job["characters"] = out
    log(f"[characters] 최상위 characters={len(out)}명"
        + (f" ({', '.join(out)})" if out else " — 기본 캐릭터를 씁니다")
        + (f" · 'none' 표시 {skipped_none}개 제외" if skipped_none else ""))
    return out


def apply_preset(job: dict) -> dict:
    """job["preset"] 이 있으면 그 프리셋의 고정 규격을 **강제로 덮어쓴다**.

    프리셋 값이 job 이 준 값보다 항상 이긴다(규격이 흔들리면 편마다 달라진다).
    단 2026-12-26 v1.11.0 — job JSON 이 `scene_gap` 을 **명시**했으면 그 값을 존중한다
    (예전엔 --preset xgoback 이 0.45 로 덮어썼다 — 고질 버그).
    `scene_gap` 은 concat_wavs 가 쓰는 전역 SCENE_TAIL 에도 반영한다.
    """
    global SCENE_TAIL
    name = str(job.get("preset") or "").strip().lower()
    _own_gap = job.get("scene_gap")
    _own_gap_ok = _own_gap not in (None, "") and str(_own_gap).strip() != ""
    if name in PRESETS:
        p = PRESETS[name]
        for k, v in p.items():
            if k == "bgm" and isinstance(v, dict):
                # BGM 은 통째로 갈아치우지 않고 볼륨·덕킹만 강제한다(작업이 고른 track 은 유지)
                cur = job.get("bgm") if isinstance(job.get("bgm"), dict) else {}
                merged = dict(cur)
                merged.update(v)
                job["bgm"] = merged
            elif k == "scene_gap" and _own_gap_ok:
                # v1.11.0 — job 이 명시한 scene_gap 은 0.45 로 덮어쓰지 않는다(사용자 지정값 존중)
                continue
            else:
                job[k] = dict(v) if isinstance(v, dict) else v
        job["font"] = str(p.get("sub_font") or job.get("font") or "Pretendard-Bold.otf")
        job["preset"] = name
        try:
            _eff_gap = float(job.get("scene_gap", p.get("scene_gap", 0.45)))
        except (TypeError, ValueError):
            _eff_gap = float(p.get("scene_gap", 0.45))
        if _own_gap_ok:
            log(f"[preset] scene_gap={_own_gap} — job 명시값 존중(프리셋 기본값으로 덮어쓰지 않음)")
        log(f"[preset] {name} — 고정 규격 강제 적용 " + ("+ 와따씨 확장 " if p.get("sub_theme") else "") +
            f"(1280x720@{p.get('fps', DEFAULT_FPS)} · underline · sub_scale 1.19 · speaker #8A3E4A · "
            f"BGM 0.1/덕킹없음 · end_tail 2.0 · scene_gap {_eff_gap:g})")
    elif name and name not in ("none", "off", "default"):
        log(f"[warn] 알 수 없는 preset '{name}' — 무시합니다(사용 가능: {', '.join(PRESETS)})")
    normalize_characters(job)
    # scene_gap → 전역 SCENE_TAIL (프리셋 없이 템플릿만 넣은 job 도 반영)
    if job.get("scene_gap") not in (None, ""):
        try:
            SCENE_TAIL = max(0.0, min(1.5, float(job["scene_gap"])))
        except (TypeError, ValueError):
            log(f"[warn] scene_gap '{job.get('scene_gap')}' 무시 — {SCENE_TAIL:.2f}초 유지")
    return job


def auto_trim_on(job: dict) -> bool:
    """끝무음 자동 트림 여부 — xgoback 프리셋이거나 --auto-trim/job auto_trim."""
    return bool(job.get("auto_trim")) or str(job.get("preset") or "").lower() in ("xgoback", "xgoback_wattasi")


def scene_is_silent(sc: dict, wav: Optional[Path] = None) -> bool:
    """대사가 없는 **연출용 무음 컷**인가 — 오토트림 예외 대상(2026-12-18).

    ① 명시 플래그: `silent`/`is_silent`/`silent_cut`/`no_tts`/`no_voice`/`mute` = true, `audio: false`
    ② 대사·자막·tts_text 가 모두 비어 있고 `seconds` 로 길이만 지정된 컷
       (wav 가 있으면 실측 무음일 때만 — 발화가 들어 있는 wav 는 무음 컷이 아니다)
    긴 무음 비트를 오토트림이 0.18초로 붕괴시키지 않게 하는 것이 목적이다.
    """
    sc = sc if isinstance(sc, dict) else {}
    for k in SILENT_FLAG_KEYS:
        if sc.get(k) is True:
            return True
    if sc.get("audio") is False:
        return True
    if any(str(sc.get(k) or "").strip() for k in SCENE_TEXT_KEYS):
        return False
    if sc.get("seconds") in (None, ""):
        return False
    if wav is not None and Path(wav).exists():
        return wav_is_silent(Path(wav))
    return True


def wav_is_silent(path: Path, threshold_db: float = AUTO_TRIM_DB) -> bool:
    """wav 전체가 무음인가(임계 이하) — 16bit PCM 만 판단하고, 못 읽으면 False(무음 아님)."""
    try:
        with wave.open(str(path), "rb") as wf:
            ch, sw, rate = wf.getnchannels(), wf.getsampwidth(), wf.getframerate()
            data = wf.readframes(wf.getnframes())
    except Exception:  # noqa: BLE001
        return False
    if sw != 2 or not data:
        return False
    a = array.array("h")
    a.frombytes(data)
    if sys.byteorder != "little":
        a.byteswap()
    thr = int(32768 * (10 ** (threshold_db / 20.0)))
    for v in a:
        if v > thr or v < -thr:
            return False
    return True


def trim_trailing_silence(src: Path, dst: Path, keep_s: float = AUTO_TRIM_KEEP_S,
                          threshold_db: float = AUTO_TRIM_DB,
                          keep_whole_if_silent: bool = True) -> Tuple[float, float]:
    """WAV 끝의 무음(-40dBFS 미만)을 `keep_s` 만 남기고 잘라 **임시 사본**을 만든다.

    TTS 캐시 원본은 절대 덮어쓰지 않는다. 반환: (원래 길이, 잘린 뒤 길이).
    `keep_whole_if_silent` — 파일 **전체가 무음**이면 자르지 않고 그대로 둔다(2026-12-18).
      예전에는 임계를 넘는 샘플이 하나도 없으면 `last=0` → 0.18초로 통째로 잘려,
      연출용 무음 컷이 0.18~0.65초로 붕괴했다.
    """
    try:
        with wave.open(str(src), "rb") as wf:
            ch, sw, rate = wf.getnchannels(), wf.getsampwidth(), wf.getframerate()
            n = wf.getnframes()
            data = wf.readframes(n)
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 트림: WAV 읽기 실패 {src.name} — {type(e).__name__}: {e}")
        return 0.0, 0.0
    rate = rate or 24000
    orig = n / float(rate)
    if sw != 2 or not data:
        try:
            shutil.copyfile(src, dst)
        except Exception:  # noqa: BLE001
            pass
        return orig, orig
    a = array.array("h")
    a.frombytes(data)
    if sys.byteorder != "little":
        a.byteswap()
    thr = int(32768 * (10 ** (threshold_db / 20.0)))       # -40dBFS ≈ 328
    frames = len(a) // max(1, ch)
    last = 0
    for i in range(frames - 1, -1, -1):
        base = i * ch
        for c in range(ch):
            v = a[base + c]
            if v > thr or v < -thr:
                last = i + 1
                break
        if last:
            break
    if last == 0 and keep_whole_if_silent:
        # 전 구간 무음 — 무음 컷일 수 있으므로 원본 길이를 그대로 살린다.
        try:
            shutil.copyfile(src, dst)
        except Exception:  # noqa: BLE001
            pass
        log(f"[trim] {src.name} 전 구간 무음({orig:.2f}s) — 무음 컷으로 보고 트림하지 않습니다")
        return orig, orig
    cut = min(frames, last + int(round(rate * keep_s)))
    if cut >= frames or cut <= 0:                          # 자를 게 없으면 그대로
        try:
            shutil.copyfile(src, dst)
        except Exception:  # noqa: BLE001
            pass
        return orig, orig
    b = a[:cut * ch]
    if sys.byteorder != "little":
        b.byteswap()
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(dst), "wb") as wf:
            wf.setnchannels(ch)
            wf.setsampwidth(sw)
            wf.setframerate(rate)
            wf.writeframes(b.tobytes())
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 트림 사본 쓰기 실패 {dst.name} — 원본 사용: {e}")
        return orig, orig
    return orig, cut / float(rate)


def trim_scene_wavs(scene_wavs: List[Optional[Path]], work: Path,
                    scenes: List[dict]) -> List[Optional[Path]]:
    """모든 장면 오디오의 끝 무음을 잘라 임시 사본 목록을 돌려준다.

    트림이 실제로 일어난 장면만 `scenes[i]["seconds"]` 를 실측값으로 갱신한다
    (자를 게 없던 장면은 원래 값을 그대로 둔다 — job.audio 검사와 어긋나지 않게).
    무음 컷(`scene_is_silent`)은 **트림하지 않는다** — 0.18초로 붕괴하면 연출 의도가 사라진다(2026-12-18).
    """
    out: List[Optional[Path]] = []
    cut_n = removed = 0.0
    kept_silent: List[int] = []
    for i, w in enumerate(scene_wavs):
        sc = scenes[i] if i < len(scenes) and isinstance(scenes[i], dict) else {}
        if not w or not Path(w).exists():
            out.append(w)
            continue
        if scene_is_silent(sc, Path(w)):
            out.append(w)
            kept_silent.append(i + 1)
            continue
        dst = work / f"trim_{i:02d}.wav"
        orig, new = trim_trailing_silence(Path(w), dst)
        if new > 0 and new < orig - 0.02:
            out.append(dst)
            cut_n += 1
            removed += (orig - new)
            if i < len(scenes):
                scenes[i]["seconds"] = round(new, 2)
            log(f"[trim] scene {i + 1} {orig:.2f}s → {new:.2f}s (끝무음 {orig - new:.2f}s 제거)")
        else:
            out.append(w)
    if kept_silent:
        log(f"[trim] 무음 컷 {len(kept_silent)}장면은 트림 예외 — 길이 그대로 유지 "
            f"(scene {', '.join(str(x) for x in kept_silent[:12])}"
            f"{'…' if len(kept_silent) > 12 else ''})")
    if cut_n:
        log(f"[trim] 끝무음 트림 {cut_n}/{len(scene_wavs)}장면 · 총 {removed:.2f}s 제거 "
            f"(말끝 {AUTO_TRIM_KEEP_S:.2f}초 유지, -40dBFS 기준)")
    else:
        log("[trim] 끝무음 트림 없음(자를 무음이 없거나 오디오 없음)")
    return out


# ── v1.9.9 (2026-12-24) 오디오 끝부분 치직/클리핑 노이즈 자동 FAIL 게이트 ─────────────
TAIL_GATE_VERSION = "1.0"
TAIL_FADE_MS = 18.0          # 브리프 15~20ms — 코사인(raised-cosine) 페이드아웃


def tail_noise_gate(scene_wavs: List[Optional[Path]], scenes: List[dict], work: Path,
                    job: Optional[dict] = None, allow_fade: bool = True) -> Dict[str, object]:
    """각 컷 오디오 끝부분을 실측해 치직/클리핑이면 무조건 차단하고 일반 하드컷만 페이드한다.

    ① longform_qc.check_audio_tail_noise 로 원본 그대로 실측한다(전처리 전).
    ② CRITICAL(치직·클리핑) → blocked=True · 무조건 FAIL — 페이드로 숨기지 않는다.
    ③ 노이즈가 아닌 일반 하드컷만 work/tailfade_XX.wav 에 18ms 코사인 페이드아웃 **사본**을
       만들어 바꿔 끼운다(원본·TTS 캐시 불변). 사본도 다시 실측해 FAIL 이면 blocked.
    반환: {"blocked": bool, "paths": [...], "report": qc_report.json 용 tail_noise 요약}.
    """
    pairs: List[Tuple[int, str, Path]] = []
    for i, w in enumerate(scene_wavs):
        if not w:
            continue
        p = Path(w)
        if not p.exists():
            continue
        sc = scenes[i] if i < len(scenes) and isinstance(scenes[i], dict) else {}
        pairs.append((i, str(sc.get("id") or f"scene {i + 1}"), p))
    base: Dict[str, object] = {"version": TAIL_GATE_VERSION, "fade_ms": TAIL_FADE_MS,
                               "stage": "pre_trim"}
    try:
        import longform_qc as _lqc
    except Exception as e:  # noqa: BLE001
        log(f"[tail-noise] ⚠ longform_qc 없음 — 끝부분 노이즈 게이트를 돌리지 못했습니다({type(e).__name__}: {e})")
        return {"blocked": False, "paths": scene_wavs,
                "report": {**base, "status": "SKIP", "errors": [], "warnings": [], "rows": [],
                           "detected": [], "hard_cuts": [], "counts": {}, "note": "longform_qc 없음"}}
    if not hasattr(_lqc, "check_audio_tail_noise"):
        log("[tail-noise] ⚠ longform_qc 에 check_audio_tail_noise 없음(v2.5.0 미만) — 게이트를 건너뜁니다")
        return {"blocked": False, "paths": scene_wavs,
                "report": {**base, "status": "SKIP", "errors": [], "warnings": [], "rows": [],
                           "detected": [], "hard_cuts": [], "counts": {}, "note": "구버전 longform_qc"}}
    rep = _lqc.check_audio_tail_noise(None, paths=pairs)
    paths_out = list(scene_wavs)
    auto_fade: list = []
    hard_ids = {str(d.get("field")): d for d in (rep.get("hard_cuts") or []) if d.get("field")}
    if rep.get("status") == "FAIL":
        for d in rep.get("detected") or []:
            log(f"[qc] ❌ [{d['field']}] 오디오 끝부분 치직/클리핑 노이즈 — last10ms_pk {d['last10ms_pk']:.3f}"
                f" · rms50 {d['rms50']:.3f} · max_jump {d['max_jump']:.3f} — " + "; ".join(d.get("reasons") or []))
    elif hard_ids and allow_fade:
        for i, sid, p in pairs:
            if sid not in hard_ids:
                continue
            dst = work / f"tailfade_{i:02d}.wav"
            fd = _lqc.tail_noise_fade_wav(p, dst, fade_ms=TAIL_FADE_MS)
            if not fd or not fd.get("after"):
                log(f"[tail-noise] ⚠ [{sid}] 페이드 사본 실패 — 원본 유지")
                continue
            after = fd["after"]
            _keys = ("status", "last10ms_pk", "rms50", "max_jump", "end_abs", "mean_abs_2ms")
            rec = {"id": sid, "src": str(p), "dst": str(dst), "fade_ms": fd.get("fade_ms"),
                   "before": {k: (fd.get("before") or {}).get(k) for k in _keys},
                   "after": {k: after.get(k) for k in _keys}}
            auto_fade.append(rec)
            if after.get("status") == "FAIL":
                rep["errors"].append({"type": "audio_tail_noise", "field": sid, "file": str(p),
                                      "message": f"{sid} 페이드 사본 재검사도 FAIL — "
                                                 + "; ".join(after.get("critical") or [])})
                rep["status"] = "FAIL"
                log(f"[qc] ❌ [{sid}] {TAIL_FADE_MS:.0f}ms 페이드 후 재검사도 FAIL — "
                    + "; ".join(after.get("critical") or []))
                continue
            paths_out[i] = dst
            log(f"[tail-noise] [{sid}] 하드컷 → {TAIL_FADE_MS:.0f}ms 코사인 페이드아웃 사본 적용 "
                f"(end_abs {rec['before']['end_abs']:.3f} → {after['end_abs']:.3f})")
    # ── 페이드 사본 반영 뒤 재실측(post) — 사본도 끝부분이 깨끗해야 통과한다.
    post: Optional[dict] = None
    if rep.get("status") != "FAIL" and pairs:
        _pairs_out = [(i, sid, Path(paths_out[i])) for i, sid, p in pairs if paths_out[i]]
        post = _lqc.check_audio_tail_noise(None, paths=_pairs_out)
        if post.get("status") == "FAIL":
            for d in post.get("detected") or []:
                log(f"[qc] ❌ [{d['field']}] 페이드 사본 재실측 FAIL — last10ms_pk {d['last10ms_pk']:.3f}"
                    f" · rms50 {d['rms50']:.3f} · max_jump {d['max_jump']:.3f} — "
                    + "; ".join(d.get("reasons") or []))
            rep.setdefault("errors", []).extend(post.get("errors") or [])
            rep["status"] = "FAIL"
    report: Dict[str, object] = {**base, "pre_status": rep.get("status"),
                                 "status": rep.get("status"),
                                 "rule_version": rep.get("rule_version"),
                                 "thresholds": rep.get("thresholds"), "note": rep.get("note"),
                                 "counts": rep.get("counts"),
                                 "detected": rep.get("detected") or [],
                                 "hard_cuts": rep.get("hard_cuts") or [],
                                 "rows": rep.get("rows") or [],
                                 "auto_fade": auto_fade,
                                 "errors": rep.get("errors") or [],
                                 "warnings": rep.get("warnings") or []}
    if post is not None:
        report["post"] = {"status": post.get("status"), "stage": "post_fade",
                          "counts": post.get("counts"),
                          "detected": post.get("detected") or [],
                          "hard_cuts": post.get("hard_cuts") or [],
                          "rows": post.get("rows") or []}
        if post.get("status") != "FAIL":
            report["status"] = post.get("status")
    blocked = report["status"] == "FAIL"
    if blocked:
        _ids = [str(d.get("field")) for d in report["detected"]] or [
            str(d.get("field")) for d in ((report.get("post") or {}).get("detected") or [])]
        log(f"[qc] ❌ 오디오 끝부분 치직/클리핑 노이즈 {len(_ids)}컷 "
            f"({', '.join(_ids[:12])}{'…' if len(_ids) > 12 else ''}) — 무조건 FAIL · 페이드로 숨기지 않음")
    else:
        log(f"[tail-noise] 검사 {(report['counts'] or {}).get('checked', 0)}컷 — 치직/클리핑 0컷"
            + (f" · 하드컷 {len(auto_fade)}컷 {TAIL_FADE_MS:.0f}ms 페이드 적용" if auto_fade else "")
            + f" → {report['status']}")
    return {"blocked": blocked, "paths": paths_out, "report": report}


# ── QC 게이트 (longform_qc.py) ──────────────────────────────────────────────
def _log_guide_banner() -> None:
    """노션 `02` 지침서 스냅샷 버전과 검사 항목을 렌더 로그 맨 앞에 찍는다(2026-12-14)."""
    try:
        import longform_qc  # 같은 engine 폴더
        log(f"[guide] {longform_qc.guide_banner()}")
        return
    except Exception as e:  # noqa: BLE001
        log(f"[guide] 스냅샷 모듈 없음({type(e).__name__}) — NOTION_GUIDE_RULES.md 로 계속")
    p = HERE / "NOTION_GUIDE_RULES.md"
    if p.exists():
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines()[:40]:
            m = re.match(r"\s*가이드 버전\s*[:：]\s*(.+)", line)
            if m:
                log(f"[guide] 지침서 스냅샷 {m.group(1).strip()} · {p}")
                return
    log(f"[guide] 지침서 스냅샷 파일 없음({p})")


# ════════════════════════════════════════════════════════════════════════
# 3-2. 화면 자막 한글 숫자 검출 (v2.2.1 · 2026-12-22)
#   · 화면에 그려지는 자막 문자열(scenes[].text / subtitle / sub_text)만 검사한다.
#   · tts_text·say·narration 은 TTS 입력문(한글 독음)이라 정상이므로 검사하지 않는다.
#   · 아라비아 숫자(4억 8천만 원 · 18만 원 · 420만 원 · 90대 · 5% · 3할 · 10달 등)와
#     일반 한국어 단어(사람·만약·원래·오래·천천히·백지·십자가·하나도·팔짱·일부·사정 등)는
#     오탐하지 않는다.
#   ⚠ 이 검사기는 render_longform.py 에도 같은 코드가 들어간다 — 한쪽을 고치면 다른 쪽도 같이 고칠 것.
# ════════════════════════════════════════════════════════════════════════
SCREEN_TEXT_KEYS = ("text", "subtitle", "sub_text")

_HD = "영일이삼사오육칠팔구"
_H_SMALL = rf"(?:[{_HD}]?천)?(?:[{_HD}]?백)?(?:[{_HD}]?십)?[{_HD}]?"
# 한자어 수사 문법(천·백·십·만·억·조 순서를 지키는 정규형)만 인정한다.
_SINO_FULL = re.compile(
    rf"^(?:(?:{_H_SMALL})?조)?(?:(?:{_H_SMALL})?억)?(?:(?:{_H_SMALL})?만)?(?:{_H_SMALL})?$"
)
_NTT = r"(?:스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔|열)"
_NTO = r"(?:하나|다섯|여섯|일곱|여덟|아홉|둘|셋|넷|한|두|세|네)"
_NATIVE_FULL = re.compile(rf"^(?:{_NTT}{_NTO}?|{_NTO})$")
# 2음절 이상이지만 일반 단어와 동형인 수사 — 단위가 붙을 때만 숫자로 본다.
#   이만(이만 가자) · 오만(오만하다) · 천만(천만에요) · 만일(if) · 천사(angel) · 구천(underworld) ·
#   천이(transition) · 구조/백조/사조/일조/이조/육조/십조 (X조 = 조 단위 수사와 충돌)
_WEAK_SINO = {
    "이만", "오만", "천만", "만일", "천사", "구천", "천이",
    "구조", "백조", "사조", "일조", "이조", "육조", "삼조", "오조", "칠조", "팔조", "십조",
    "조사", "조이", "만사",
}
# 수사 문법으로는 걸리지만 실제로는 일반 단어인 토큰 — 통째로 건너뛴다
_HANGUL_NUM_SKIP_PREFIX = ("구조대", "조사대", "백사장")

# 수사 뒤에 붙는 조사·어미 (한글 수사 뒤에서만 허용)
_PARTICLES = [
    "에게서", "에서", "에게", "께서", "까지", "부터", "처럼", "보다", "마다", "조차",
    "마저", "밖에", "만큼", "이나", "이라도", "이나마", "대로", "으로", "이요",
    "이", "가", "은", "는", "을", "를", "에", "께", "로", "과", "와", "도", "만",
    "의", "쯤", "씩", "뿐", "이란", "이야", "야", "아",
]
_ENDINGS = [
    "입니다만", "이었습니다", "이었어요", "이었는데", "이었으면", "이었지만", "이었지요",
    "이었고", "이었다", "이었지", "이에요", "입니다", "입니까", "입니까만", "이지만",
    "이면서", "이겠지만", "이겠지", "이겠지요", "이겠다고", "이겠는걸", "이라고",
    "이라는", "이라도", "이라서", "이라니요", "이라니", "이라면", "이라며", "이라던데",
    "이라니까", "이라는걸", "이라서요", "이랬다", "이래요", "이라요", "이래", "이던",
    "이든지", "이든", "일까요", "일까", "일텐데", "일거다", "일거예요", "일지도", "일지",
    "이네요", "이네", "이군요", "이군", "이죠", "이지요", "이지", "이면", "이고요",
    "이고", "인데요", "인데", "인걸요", "인걸", "인가요", "인가", "인지요", "인지",
    "이요", "이야", "이다", "이란다", "이란걸", "이란", "일세", "일세요", "이었소",
]
# 고유어 수사 뒤에는 짧은 어미도 온다 (하나면·스물이면 등)
_ENDINGS_ONLY_NATIVE = [
    "면", "고", "지", "서", "니", "다", "요", "네", "군", "까", "죠", "야", "거든",
    "거든요", "잖아", "잖아요", "는데", "니까", "더니", "면서", "길래", "다면",
    "다가는", "라도", "라서", "라니", "라면", "라고", "라는", "래요", "래", "거예요",
    "거다", "걸", "텐데",
]
_SUFFIXES_SINO = sorted(set(_PARTICLES + _ENDINGS), key=len, reverse=True)
_SUFFIXES_NATIVE = sorted(set(_PARTICLES + _ENDINGS + _ENDINGS_ONLY_NATIVE), key=len, reverse=True)
_SUFFIX_RE_SINO = re.compile("^(?:" + "|".join(map(re.escape, _SUFFIXES_SINO)) + ")?$")
_SUFFIX_RE_NATIVE = re.compile("^(?:" + "|".join(map(re.escape, _SUFFIXES_NATIVE)) + ")?$")

# 단위 사전 — 긴 것부터
_UNITS = sorted(set([
    "제곱미터", "킬로미터", "킬로그램", "밀리미터", "센티미터", "밀리리터", "평방미터",
    "퍼센트", "개월", "개비", "마리", "사람", "시간", "주년", "켤레", "봉지", "상자",
    "송이", "조각", "그루", "걸음", "발짝", "마디", "방울", "모금", "그릇", "접시",
    "차례", "바퀴", "세트", "박스", "줄기", "군데", "킬로", "리터", "그램", "헥타르",
    "마력", "달러", "유로", "위안", "년째", "달째", "년간", "달간", "개월간", "년도",
    "학년", "년", "달", "월", "일", "주", "시", "분", "초", "명", "개", "대", "석",
    "살", "세", "권", "장", "잔", "병", "번", "번째", "컷", "편", "배", "층", "곳", "가지", "벌", "채",
    "알", "통", "쪽", "줄", "끼", "판", "캔", "팩", "해", "원", "엔", "푼", "평", "할",
    "미터", "톤", "도", "등", "위", "호", "회", "점", "차", "간", "째", "프로",
]), key=len, reverse=True)

_DERIV = ["", "짜리", "뿐", "씩", "쯤", "째", "간", "치", "어치", "가량", "당", "내",
          "씩이나", "이나마", "대로", "이나", "만큼", "밖에"]


def _mk_unit_suffixes(base):
    out = set()
    for d in _DERIV:
        out.add(d)
        for b in base:
            out.add(d + b)
    out.discard("")
    return sorted(out, key=len, reverse=True)


_UNIT_SUFFIX_SINO = _mk_unit_suffixes(_PARTICLES + _ENDINGS)
_UNIT_SUFFIX_NATIVE = _mk_unit_suffixes(_PARTICLES + _ENDINGS + _ENDINGS_ONLY_NATIVE)
_UNIT_SUFFIX_RE_SINO = re.compile("^(?:" + "|".join(map(re.escape, _UNIT_SUFFIX_SINO)) + ")?$")
_UNIT_SUFFIX_RE_NATIVE = re.compile("^(?:" + "|".join(map(re.escape, _UNIT_SUFFIX_NATIVE)) + ")?$")

# 한 음절 수사 뒤에 띄어 쓴 단위가 와야 숫자로 인정하는 단위들
#   (사는·오는·이번·이 분·이 일·세월·세대·사원·구원 같은 단어 오탐 방지)
_SINO_UNITS = {
    "원", "년", "개월", "월", "일", "주", "주년", "분", "초", "시간", "명", "개", "마리",
    "대", "석", "살", "달", "해", "시", "퍼센트", "할", "미터", "킬로", "킬로미터",
    "킬로그램", "리터", "그램", "톤", "평", "도", "배", "등", "위", "호", "층", "회",
    "푼", "제곱미터", "헥타르", "마력", "달러", "엔", "유로", "위안", "프로", "점",
    "번", "번째", "편", "컷",   # 2026-12-23 v1.9.6 — '세 번' 미탐 보강
}
# '이'는 지시관형사(이 분·이 일·이 시간·이 층·이 해)와 겹쳐 단위를 더 좁힌다
_SINO_I_UNITS = {
    "년", "개월", "원", "달러", "엔", "유로", "퍼센트", "할", "미터", "킬로미터",
    "킬로그램", "리터", "그램", "톤", "초", "평", "제곱미터", "헥타르", "마력",
}
_NATIVE_UNITS = {
    "명", "사람", "분", "개", "마리", "대", "석", "살", "달", "해", "시간", "시", "원",
    "푼", "평", "끼", "잔", "병", "권", "장", "바퀴", "켤레", "벌", "봉지", "상자",
    "조각", "알", "송이", "그루", "포기", "채", "척", "걸음", "발짝", "마디", "층",
    "곳", "군데", "세트", "박스", "팩", "통", "캔", "방울", "모금", "차례", "판",
    "접시", "그릇", "줄기", "점",
    "번", "번째", "편", "컷",   # 2026-12-23 v1.9.6 — '세 번' 미탐 보강
}
# 십/백/천/억/조 에 바로 붙는 단위(천원·백년 등). '만원'(만원=full)은 제외.
_SINGLE_MULT_ATTACH_UNITS = {"원", "년", "달러", "엔", "유로", "퍼센트", "할"}
_ALL_UNITS_SET = set(_UNITS)


def _unit_at_start(word: str, unit_set: set, suffix_re) -> str | None:
    for u in _UNITS:
        if u in unit_set and word.startswith(u):
            rest = word[len(u):]
            if suffix_re.fullmatch(rest):
                return u
            return None
    return None


def _next_word_unit(word: str, unit_set: set) -> str | None:
    if unit_set is _NATIVE_UNITS:
        suf = _UNIT_SUFFIX_RE_NATIVE
    else:
        suf = _UNIT_SUFFIX_RE_SINO
    return _unit_at_start(word, unit_set, suf)


def _sino_tail_ok(tail: str) -> bool:
    if not tail:
        return True
    if _SUFFIX_RE_SINO.fullmatch(tail):
        return True
    return bool(_unit_at_start(tail, _ALL_UNITS_SET, _UNIT_SUFFIX_RE_SINO))


def _native_tail_ok(tail: str) -> bool:
    if not tail:
        return True
    if _SUFFIX_RE_NATIVE.fullmatch(tail):
        return True
    return bool(_unit_at_start(tail, _ALL_UNITS_SET, _UNIT_SUFFIX_RE_NATIVE))


def _classify_hangul_num(core: str):
    if not core:
        return None
    if _SINO_FULL.fullmatch(core):
        if len(core) == 1:
            return "sino", "single"
        if core in _WEAK_SINO:
            return "sino", "weak"
        return "sino", "strong"
    if _NATIVE_FULL.fullmatch(core):
        if len(core) == 1:
            return "native", "single"
        return "native", "strong"
    return None


_HANGUL_RUN = re.compile(r"[가-힣]+")


def find_hangul_numbers(text: str) -> list[dict]:
    """화면 자막 텍스트에서 한글로 풀어 쓴 숫자 표현을 찾는다.

    반환: [{"raw","core","tail","kind","unit","start","end","context"}]
      · raw     — 걸린 낱말(예: '십팔만', '마흔여섯에')
      · core    — 수사 부분(예: '십팔만', '마흔여섯')
      · unit    — 이어지는 단위(예: '원', '대', '달', '퍼센트')
    """
    if not text:
        return []
    hits: list[dict] = []
    runs = list(_HANGUL_RUN.finditer(text))
    for idx, rm in enumerate(runs):
        s, e = rm.span()
        word = rm.group(0)
        if word.startswith(_HANGUL_NUM_SKIP_PREFIX):
            continue
        # 아라비아 숫자에 붙은 한글은 숫자 표기의 일부(예: 4억·8천만·18만·90대·46살·22년·5%)
        if s > 0 and text[s - 1].isdigit():
            continue
        before = text[:s].rstrip()
        if before and before[-1].isdigit() and word[0] in "만억천백십조원":
            continue        # '1,000 만 원'처럼 띄어 쓴 아라비아 숫자 + 단위
        prev_word = ""
        if idx > 0 and text[runs[idx - 1].end():s].strip() == "":
            prev_word = runs[idx - 1].group(0)
        next_word = ""
        if idx + 1 < len(runs) and text[e:runs[idx + 1].start()].strip() == "":
            next_word = runs[idx + 1].group(0)

        chosen = None
        # 긴 수사부터 후보로 보고, 꼬리가 조사·어미·단위로 설명되는 첫 후보를 고른다.
        for k in range(len(word), 0, -1):
            core, tail = word[:k], word[k:]
            cls = _classify_hangul_num(core)
            if not cls:
                continue
            kind, strength = cls
            if strength == "single":
                # 한 음절 수사는 뒤에 단위 토큰이 따로 와야 숫자로 본다
                #   (사는·오는·이번·일이·세월·세대·사원·구원·천사·만원 등 오탐 방지)
                if tail:
                    if kind == "sino" and core in ("십", "백", "천", "억", "조"):
                        unit = _unit_at_start(tail, _SINGLE_MULT_ATTACH_UNITS,
                                              _UNIT_SUFFIX_RE_SINO) or ""
                        if unit:
                            chosen = dict(core=core, tail=tail, kind=kind,
                                          strength=strength, unit=unit, raw=word)
                            break
                    continue
                if not next_word:
                    continue
                if kind == "sino":
                    uset = _SINO_I_UNITS if core == "이" else _SINO_UNITS
                    unit = _next_word_unit(next_word, uset)
                else:
                    unit = _next_word_unit(next_word, _NATIVE_UNITS)
                if not unit:
                    continue
                chosen = dict(core=core, tail=tail, kind=kind, strength=strength,
                              unit=unit, raw=word)
                break
            if strength == "weak":
                # 동형어(이만·오만·천만·만일·천사·구천·구조 등) — 단위가 붙을 때만 숫자
                if tail:
                    unit = _unit_at_start(tail, _ALL_UNITS_SET, _UNIT_SUFFIX_RE_SINO) or ""
                    if not unit:
                        continue
                else:
                    unit = (_next_word_unit(next_word, _SINO_UNITS) or "") if next_word else ""
                    if not unit:
                        continue
                chosen = dict(core=core, tail=tail, kind=kind, strength=strength,
                              unit=unit, raw=word)
                break
            # 2음절 이상 수사
            if kind == "sino":
                if not _sino_tail_ok(tail):
                    continue
                unit = ""
                if tail:
                    unit = _unit_at_start(tail, _ALL_UNITS_SET, _UNIT_SUFFIX_RE_SINO) or ""
                elif next_word:
                    unit = _next_word_unit(next_word, _SINO_UNITS) or ""
                chosen = dict(core=core, tail=tail, kind=kind, strength=strength,
                              unit=unit, raw=word)
                break
            else:
                if core == "하나":
                    # 하나도·하나로·하나의·하나씩·하나뿐·하나같이 같은 관용 표현은 오탐 제외
                    if tail not in ("", "면", "이면", "가", "이는", "는", "를", "을", "에",
                                    "이에요", "예요", "입니다", "이었습니다", "이고",
                                    "이지만", "이라고", "이라서", "이라도"):
                        continue
                if not _native_tail_ok(tail):
                    continue
                unit = ""
                if tail:
                    unit = _unit_at_start(tail, _ALL_UNITS_SET, _UNIT_SUFFIX_RE_NATIVE) or ""
                elif next_word:
                    unit = _next_word_unit(next_word, _NATIVE_UNITS) or ""
                chosen = dict(core=core, tail=tail, kind=kind, strength=strength,
                              unit=unit, raw=word)
                break
        if chosen:
            a, b = max(0, s - 12), min(len(text), e + 12)
            hits.append({
                "raw": chosen["raw"], "core": chosen["core"], "tail": chosen["tail"],
                "kind": chosen["kind"], "unit": chosen["unit"],
                "start": s, "end": e, "context": text[a:b],
            })
    return hits


def screen_texts_of(scene: dict) -> list[tuple[str, str]]:
    """장면에서 화면에 그려지는 자막 문자열만 (필드명, 문자열) 목록으로 — tts_text 등 음성은 제외."""
    out: list[tuple[str, str]] = []
    seen = set()
    if not isinstance(scene, dict):
        return out
    for k in SCREEN_TEXT_KEYS:
        v = scene.get(k)
        if isinstance(v, str) and v.strip():
            t = v.strip()
            if t not in seen:
                seen.add(t)
                out.append((k, t))
    # v1.9.6 (2026-12-23) — 순차 1줄 자막 큐 sub_cues 도 화면 자막이다(검사 대상에 포함)
    sc_cues = scene.get("sub_cues")
    if isinstance(sc_cues, str):
        sc_cues = [sc_cues]
    if isinstance(sc_cues, (list, tuple)):
        for ci, c in enumerate(sc_cues, 1):
            t = str(c or "").strip()
            if t and t not in seen:
                seen.add(t)
                out.append((f"sub_cues[{ci}]", t))
    return out


def hangul_number_issues(job: dict) -> list[dict]:
    """job 장면들의 화면 자막(text·subtitle·sub_text)에서 한글 숫자를 찾아 오류 항목 목록으로 돌려준다."""
    out: list[dict] = []
    scenes = job.get("scenes") or []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        for fld, txt in screen_texts_of(sc):
            for h in find_hangul_numbers(txt):
                out.append({
                    "type": "hangul_number", "field": sid, "text_field": fld,
                    "phrase": h["core"], "raw": h["raw"], "unit": h.get("unit", ""),
                    "context": h.get("context", ""), "subtitle": txt,
                    "message": (f"{i + 1}번 장면 화면 자막({fld})에 한글 숫자 "
                                f"'{h['core']}' — 아라비아 숫자로 표기하세요 "
                                "(tts_text 한글 독음은 그대로 가능)"),
                })
    return out


def qc_precheck(job: dict) -> bool:
    """렌더 전 대본·자막·이미지 검수. FAIL·검사 불가면 False(렌더 중단).

    2026-12-13 사용자 지시 — 검사기를 건너뛰는 경로를 없앴다.
    모듈이 없거나 검사가 터지면 조용히 통과시키지 않고 렌더를 멈춘다.
    job 의 `qc_images:false` 로도 이미지 검사를 끌 수 없다.
    (v1.8.0 병합 시 보리 원본에서 약화돼 있어 태블릿 v1.7.0 강제 규칙을 되살렸다 — 2026-12-17)
    """
    try:
        import longform_qc  # 같은 engine 폴더
    except Exception as e:  # noqa: BLE001
        log(f"[qc] ❌ longform_qc 불러오기 실패 — 검수 없이 렌더할 수 없습니다 "
            f"({type(e).__name__}: {e})")
        return False
    audio_on = not auto_trim_on(job)
    if not audio_on:
        log("[qc] 자동 끝무음 트림이 켜져 있어 precheck 오디오 길이 검사는 생략합니다"
            "(엔진이 말끝 0.18초로 맞춰 렌더)")
    if job.get("qc_images") is False:
        log("[qc] ⚠ qc_images=false 무시 — 이미지 검수도 강제 실행합니다")
    allow_h = job.get("allow_hangul_numbers") is True
    pre_kw: Dict[str, object] = {}
    try:
        import inspect
        if "allow_hangul_numbers" in inspect.signature(longform_qc.precheck).parameters:
            pre_kw["allow_hangul_numbers"] = allow_h
    except Exception:  # noqa: BLE001
        pass
    try:
        rep = longform_qc.precheck(job, images=True, audio=audio_on, **pre_kw)
    except Exception as e:  # noqa: BLE001
        log(f"[qc] ❌ precheck 실행 오류 — 검증할 수 없어 렌더를 중단합니다 "
            f"({type(e).__name__}: {e})")
        return False
    # 구버전 longform_qc(v2.2.0 이하)라도 화면 자막 한글 숫자 검사는 render_longform 자체 검사로 합친다
    if (isinstance(rep, dict) and not allow_h and job.get("subtitle", True) is not False
            and "hangul_numbers" not in (rep.get("counts") or {})):
        _own = hangul_number_issues(job)
        if _own:
            rep.setdefault("errors", []).extend(_own)
            rep.setdefault("counts", {})["errors"] = len(rep["errors"])
            rep["counts"]["hangul_numbers"] = len(_own)
            rep["counts"]["hangul_scenes"] = sorted({int(e.get("field")) for e in _own
                                                       if str(e.get("field")).isdigit()})
            rep["verdict"] = "FAIL"
            for _h in _own[:60]:
                log(f"[qc] ❌ [{_h['field']}] {_h['message']}")
                if _h.get("context"):
                    log(f"     구절: …{_h['context']}…")
    try:
        longform_qc.print_precheck(rep)
    except Exception:  # noqa: BLE001
        pass
    verdict = str((rep or {}).get("verdict") or "")
    log(f"[qc] precheck verdict={verdict or '?'}")
    try:
        QCCTX["precheck"] = rep
        QCCTX["precheck_verdict"] = verdict or "?"
    except Exception:  # noqa: BLE001
        pass
    return verdict != "FAIL"


def _postcheck_opts(job: dict) -> Tuple[str, float]:
    """v1.15.0 — postcheck_mode(fast|full|skip-llm) · llm_timeout_s 해석."""
    mode = str((job or {}).get("postcheck_mode") or "fast").strip().lower()
    if mode not in ("fast", "full", "skip-llm"):
        log(f"[qc] 알 수 없는 postcheck_mode {mode!r} — fast 사용")
        mode = "fast"
    raw = (job or {}).get("llm_timeout_s")
    try:
        t = float(raw) if raw not in (None, "") else (25.0 if mode == "fast" else 120.0)
    except (TypeError, ValueError):
        t = 25.0 if mode == "fast" else 120.0
    return mode, max(5.0, min(600.0, t))


def qc_postcheck(mp4: Path, job: dict, out_dir: Path) -> Optional[str]:
    """완성 MP4 역전사 검사 — 판정(PASS/WARN/FAIL)을 돌려준다. 결과는 qc_post.json + 로그.

    2026-12-14 — 판정이 FAIL 이면 render() 가 exit 2 로 멈춘다(예전의 '비치명적' 아님).
    검수용 540p 는 엔진(make_preview540)이 postcheck 직전에 미리 만든다(중복 생성 방지 · v1.15.0 선저장).
    v1.15.0 — postcheck_mode(fast|full|skip-llm) · llm_timeout_s 전달 · 단계별 상태 로그.
    """
    try:
        import longform_qc
    except Exception as e:  # noqa: BLE001
        log(f"[qc] ⚠ longform_qc 없음 — postcheck 건너뜀 ({type(e).__name__})")
        return None
    qc_job = job
    if auto_trim_on(job):
        # 엔진이 오디오를 트림해 만들었으므로 원본 파일 길이로 총 길이를 검산하면 어긋난다.
        #   → 오디오 길이 규칙은 SKIP 되도록 job 사본에서 audio 참조만 뺀다(렌더 결과는 그대로).
        qc_job = dict(job)
        qc_job.pop("audio", None)
        qc_job["scenes"] = [{k: v for k, v in (sc or {}).items() if k != "audio"}
                            for sc in (job.get("scenes") or [])]
        log("[qc] 자동 트림 모드 — postcheck 오디오 길이 검사는 SKIP(트림은 엔진이 보장)")
    qc_job = dict(qc_job)
    # v1.9.9 (2026-12-24) — 오디오 끝부분 노이즈 게이트: precheck·엔진 실측을 postcheck 에도 넘긴다
    try:
        _tn_eng = QCCTX.get("tail_noise")
        if _tn_eng:
            qc_job["_tail_noise_engine"] = _tn_eng
    except Exception:  # noqa: BLE001
        pass
    # v1.15.0 — 피크(TP)·해시 잠금 판정 재료도 넘긴다(치명 결함만 FAIL 분류용)
    try:
        _fin_eng = QCCTX.get("finalize_loudness") or {}
        if isinstance(_fin_eng, dict) and _fin_eng.get("after"):
            qc_job["_engine_loudness"] = _fin_eng.get("after")
        _hl_eng = QCCTX.get("tts_hash_lock")
        if _hl_eng:
            qc_job["_engine_hash_lock"] = _hl_eng
    except Exception:  # noqa: BLE001
        pass
    # v1.16.0 (2026-12-30) — 3대 재발방지: 경계 클릭·화자 볼륨 실측 + 엔진 코드 입·눈 실적을 postcheck 에 넘긴다
    try:
        for _ek, _qk in (("audio_edge", "_audio_edge_engine"), ("cast_loudness", "_cast_loudness_engine")):
            _ev = QCCTX.get(_ek)
            if isinstance(_ev, dict) and _ev:
                qc_job[_qk] = _ev
        _ls_ev = {"mouth_code": QCCTX.get("mouth_code") or [], "blink_code": QCCTX.get("blink_code") or [],
                  "blink_legacy": QCCTX.get("blink_legacy") or [], "blink_failed": QCCTX.get("blink_failed") or []}
        if any(_ls_ev.values()):
            qc_job["_engine_lipsync"] = _ls_ev
    except Exception:  # noqa: BLE001
        pass
    mode, llm_t = _postcheck_opts(job)
    # v1.15.6 (2026-12-30) — POSTCHECK_REUSE_JSON: **같은 오디오**에 대해 이미 받아 둔 postcheck 판정 재사용.
    #   파일 형식 { "audio_pcm_md5": "<md5 of decoded s16le 48k stereo PCM, 본편 오디오>", "report": {...} }
    #   현재 MP4 오디오 PCM md5 가 저장값과 같을 때만 재사용한다(다르면 그대로 새 검사).
    #   전사(ASR) 쿼터가 소진돼 같은 오디오를 다시 전사할 수 없을 때, 이미 검증된 판정을 그대로 쓰기 위한 것.
    _reuse = str(os.environ.get("POSTCHECK_REUSE_JSON", "") or "").strip()
    if _reuse:
        try:
            _rp = Path(_reuse).expanduser()
            _data = json.loads(_rp.read_text(encoding="utf-8"))
            _exp = str(_data.get("audio_pcm_md5") or "").strip().lower()
            _r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-map", "0:a", "-t", "366.17",
                                 "-f", "s16le", "-ar", "48000", "-ac", "2", "-"], capture_output=True)
            import hashlib
            _got = hashlib.md5(_r.stdout).hexdigest()
            if _exp and _got == _exp:
                _rep = dict(_data.get("report") or {})
                _rep["reuse"] = {"from": str(_rp), "audio_pcm_md5": _got, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
                log(f"[postcheck] ♻ 판정 재사용 — 동일 오디오 PCM md5 {_got[:12]}… · 저장 판정 {_rep.get('verdict')}")
                try:
                    (out_dir / "qc_post.json").write_text(json.dumps(_rep, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:  # noqa: BLE001
                    pass
                QCCTX["postcheck"] = _rep
                QCCTX["postcheck_verdict"] = str(_rep.get("verdict") or "?")
                QCCTX["postcheck_mode"] = mode
                return str(_rep.get("verdict") or "?")
            log(f"[postcheck] 재사용 불가 — 오디오 PCM md5 불일치(저장 {_exp[:12]}… / 현재 {_got[:12]}…) → 새 검사")
        except Exception as _e_r:  # noqa: BLE001
            log(f"[postcheck] 재사용 실패({type(_e_r).__name__}: {_e_r}) → 새 검사")
    # 540p 검수본은 엔진이 postcheck 직전에 만든다 — 구버전 QC 모듈은 인자를 모르니 확인해서 넘긴다.
    kw_extra: Dict[str, object] = {}
    # v1.15.4 (2026-12-30 EP20 v4.1) — postcheck ASR 백엔드 선택(POSTCHECK_BACKEND=gemini 등 · 기본 auto)
    #   Groq whisper-large-v3-turbo 가 숫자를 '4500만 원'(쉼표 없음)으로 전사해 숫자 대조가 어긋나는
    #   경우, v4 에서 통과했던 Gemini 전사를 명시적으로 고를 수 있게 한다.
    _pcb = str(os.environ.get("POSTCHECK_BACKEND", "") or "").strip()
    if _pcb:
        try:
            import inspect as _insp
            if "backend" in _insp.signature(longform_qc.postcheck).parameters:
                kw_extra["backend"] = _pcb
                log(f"[postcheck] ASR backend={_pcb} (POSTCHECK_BACKEND env)")
        except Exception as _e_pcb:  # noqa: BLE001
            log(f"[postcheck] POSTCHECK_BACKEND 적용 실패: {_e_pcb}")
    try:
        import inspect
        _params = inspect.signature(longform_qc.postcheck).parameters
        if "make_540p" in _params:
            kw_extra["make_540p"] = False
        if "postcheck_mode" in _params:
            kw_extra["postcheck_mode"] = mode
        if "llm_timeout_s" in _params:
            kw_extra["llm_timeout_s"] = llm_t
    except Exception:  # noqa: BLE001
        pass
    log(f"[postcheck] 단계: 시작 — mode={mode} llm_timeout_s={llm_t:g}")
    _t_qc = time.time()
    try:
        rep = longform_qc.postcheck(str(mp4), qc_job, **kw_extra)
    except Exception as e:  # noqa: BLE001
        log(f"[qc] ⚠ postcheck 실행 오류 — 렌더 결과는 그대로 둡니다 ({type(e).__name__}: {e})")
        return None
    try:
        (out_dir / "qc_post.json").write_text(
            json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    try:
        longform_qc.print_postcheck(rep)
    except Exception:  # noqa: BLE001
        pass
    verdict = str((rep or {}).get("verdict") or "?")
    try:
        QCCTX["postcheck"] = rep
        QCCTX["postcheck_verdict"] = verdict
        QCCTX["postcheck_mode"] = mode
        QCCTX["llm_timeout_s"] = llm_t
    except Exception:  # noqa: BLE001
        pass
    log(f"[postcheck] 단계: 완료 — verdict={verdict} · {time.time() - _t_qc:.1f}s")
    log(f"[qc] postcheck verdict={verdict} → {out_dir / 'qc_post.json'}")
    return verdict


# ── 오디오 정규화 · 검수용 540p ─────────────────────────────────────────────
def _has_audio(mp4: Path) -> bool:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a",
                            "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(mp4)],
                           capture_output=True, text=True, timeout=60)
        return "audio" in (r.stdout or "")
    except Exception:  # noqa: BLE001
        return True


def measure_loudness(mp4: Path) -> dict:
    """ffmpeg loudnorm 1패스로 input_i/input_tp 등을 읽는다(실패하면 빈 dict)."""
    try:
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-i", str(mp4), "-map", "0:a:0",
             "-af", f"loudnorm=I={LOUDNORM_I}:TP={LOUDNORM_TP}:LRA={LOUDNORM_LRA}:print_format=json",
             "-f", "null", "-"], capture_output=True, text=True, timeout=900)
        txt = r.stderr or ""
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 라우드니스 측정 실패: {type(e).__name__}: {e}")
        return {}
    out: Dict[str, str] = {}
    for key in ("input_i", "input_lra", "input_tp", "input_thresh"):
        m = re.search(rf'"{key}"\s*:\s*"?(-?\d+(?:\.\d+)?)"?', txt)
        if m:
            out[key] = m.group(1)
    return out


def normalize_loudness(mp4: Path) -> Optional[dict]:
    """v1.14.0 — finalize_loudness 위임 래퍼(-14.5 LUFS ±0.4 · TP ≤ -2.0 dBTP).

    v1.13.5 의 loudnorm 2패스 × 최대 2회 반복을 없애고 통합 보정 1알고리즘으로 간다.
    반환은 보정 후 측정 dict(input_i/input_tp …) — 기존 호출부 호환.
    """
    if not _has_audio(mp4):
        log("[audio] 오디오 스트림이 없어 라우드니스 정규화를 건너뜁니다")
        return None
    res = finalize_loudness(mp4, None, tag="본편")
    return res.get("after") or None


def make_preview540(mp4: Path, out_dir: Path, tp_max: float = -1.5, tp_guard: bool = True) -> Optional[Path]:
    """검수용 540p 저용량 MP4(960x540 · 48kHz 스테레오 · aac 96k) 생성.

    v1.15.0 — 48kHz 스테레오 유지 + TP ≤ tp_max(기본 -1.5 dBTP) 가드 옵션 포함.
    TP 가 넘으면 오디오만 재인코드(-c:v copy · volume 감소)로 낮춰 1~2회 재시도한다.
    지침서 문구의 정식 이름 `longform_qc_540p.mp4` 로도 링크를 걸어 둔다(같은 파일).
    """
    p = out_dir / f"{mp4.stem}_preview540.mp4"

    def _enc(src: Path, dst: Path, vol_db: float = 0.0, copy_v: bool = False) -> subprocess.CompletedProcess:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src)]
        if copy_v:
            cmd += ["-c:v", "copy"]
        else:
            cmd += ["-vf", "scale=960:540:flags=lanczos", "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "26", "-pix_fmt", "yuv420p"]
        if abs(vol_db) > 0.001:
            cmd += ["-af", f"volume={vol_db:+.2f}dB"]
        cmd += ["-c:a", "aac", "-aac_coder", AAC_CODER, "-b:a", "96k", "-ar", "48000", "-ac", "2",
                "-movflags", "+faststart", str(dst)]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=900)

    try:
        r = _enc(mp4, p)
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 540p 검수본 생성 오류: {type(e).__name__}: {e}")
        return None
    if not (r.returncode == 0 and p.exists() and p.stat().st_size > 10000):
        log(f"[warn] 540p 검수본 생성 실패(rc={r.returncode}): {(r.stderr or '').strip()[-200:]}")
        return None
    tp_meas = None
    if tp_guard:
        for _try in range(2):
            _lo = measure_loudness(p)
            try:
                tp_meas = float(_lo.get("input_tp")) if _lo.get("input_tp") not in (None, "") else None
            except (TypeError, ValueError):
                tp_meas = None
            if tp_meas is None or tp_meas <= float(tp_max) + 0.001:
                break
            _reduce = (tp_meas - float(tp_max)) + 0.25
            _tmp = p.with_name(p.stem + ".tpfix.mp4")
            try:
                _r2 = _enc(p, _tmp, vol_db=-_reduce, copy_v=True)
            except Exception:  # noqa: BLE001
                break
            if _r2.returncode == 0 and _tmp.exists() and _tmp.stat().st_size > 10000:
                _tmp.replace(p)
                log(f"[preview] TP 가드 — {tp_meas:.2f} dBTP > {tp_max:g} → 오디오 {_reduce:.2f}dB 낮춤")
            else:
                try:
                    if _tmp.exists():
                        _tmp.unlink()
                except OSError:
                    pass
                break
        QCCTX["preview540_tp"] = tp_meas
        log(f"[preview] TP 실측 {tp_meas if tp_meas is not None else '?'} dBTP (기준 ≤ {float(tp_max):g} · "
            f"{'가드 on' if tp_guard else '가드 off'})")
    log(f"[preview] 검수용 540p 저용량 MP4 생성 — {p.name} "
        f"({p.stat().st_size / 1048576:.1f}MB · 48kHz 스테레오)")
    alias = out_dir / "longform_qc_540p.mp4"
    # Termux 파이썬에는 os.link 가 없다(하드링크 불가) → 심볼릭 링크로 같은 파일을 가리킨다
    try:
        if alias.exists() or alias.is_symlink():
            alias.unlink()
        try:
            os.link(p, alias)
        except (AttributeError, OSError):
            os.symlink(p.name, alias)
        log(f"[preview] 정식 이름 링크 — {alias.name}")
    except Exception:  # noqa: BLE001 — 링크는 편의 기능, 실패해도 렌더는 계속
        pass
    return p


# ════════════════════════════════════════════════════════════════════════════
# v1.9.3 (2026-12-22) — 『엑스의 고백』 전용 엔딩 아웃트로 자동 병합
# ════════════════════════════════════════════════════════════════════════════
OUTRO_FILE = "xgoback_ending_2slot.mp4"
OUTRO_DIRS = [HERE / "assets" / "outro", HERE.parent / "assets" / "outro", HERE / "templates"]
# 자동 병합 대상 — 『엑스의 고백』(channel jp/xgoback · preset xgoback*)
XGOBACK_OUTRO_CHANNELS = ("jp", "xgoback")
XGOBACK_TTS_PRESETS = ("xgoback_main", "xgoback_save", "blend_baeksutal", "blend_baeksutal_38")
# 다른 채널 키 — 자동 병합하지 않는다(케이스 404·미제사건·숏까뜨·방구석테레비·shortkkatte).
# 2026-12-23 v1.9.6 — kr/rescenews 를 명시한 롱폼에도 『엑스의 고백』 엔딩이 붙지 않도록 좁힘.
OTHER_OUTRO_CHANNELS = ("c404", "case404", "case_404", "mystery", "sk", "gt",
                        "shortkkatte", "shortkatte", "kr", "rescenews")


def _fps_float(fps: str) -> float:
    try:
        if "/" in str(fps):
            a, b = str(fps).split("/", 1)
            return float(a) / float(b) if float(b) else 0.0
        return float(fps)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def resolve_outro(job: dict) -> Tuple[Optional[Path], str]:
    """붙일 엔딩 아웃트로 파일과 그 사유 (v1.9.3).

    우선순위
      1) job["outro"] 명시 — true/on/auto=붙임 · false/off/none=안 붙임 · 파일경로=그 파일
      2) 자동 — 『엑스의 고백』 편일 때만 붙인다.
         · channel 이 jp/xgoback (웹 제작실의 『엑스의 고백』 채널 키)
         · preset 이 xgoback/xgoback_wattasi (엔진 고정 프리셋)
         · channel 이 비어 있거나 기본값(kr·rescenews)이면서 tts_preset 이
           xgoback_main/xgoback_save/blend_baeksutal/blend_baeksutal_38 (직접 실행 job — 엔진 기본값이
           channel=kr 로 들어오는 경우가 있어 확정 TTS 프리셋으로 판별)
         다른 채널(c404·mystery·sk·gt·shortkkatte·case404)은 절대 붙이지 않는다.
    """
    raw = job.get("outro", job.get("ending_outro"))
    ch = str(job.get("channel") or "").strip().lower()
    preset = str(job.get("preset") or "").strip().lower()
    tts_preset = canonical_tts_preset(job.get("tts_preset"))

    def _asset(name_or_path: str) -> Optional[Path]:
        s = str(name_or_path or "").strip()
        if not s:
            return None
        for c in [Path(s).expanduser()] + [d / s for d in OUTRO_DIRS]:
            try:
                if c.exists() and c.stat().st_size > 10000:
                    return c
            except OSError:
                pass
        return None

    if isinstance(raw, bool):
        if not raw:
            return None, "job.outro=false (명시 해제)"
        p = _asset(OUTRO_FILE)
        return (p, "job.outro=true") if p else (None, f"아웃트로 파일 없음({OUTRO_FILE})")
    if raw is not None and not isinstance(raw, (dict, list)):
        s = str(raw).strip()
        sl = s.lower()
        if sl in ("false", "0", "off", "none", "no", "n", "skip", "안붙임"):
            return None, f"job.outro={s} (명시 해제)"
        if sl in ("true", "1", "on", "yes", "y", "auto", "xgoback"):
            p = _asset(OUTRO_FILE)
            return (p, f"job.outro={s}") if p else (None, f"아웃트로 파일 없음({OUTRO_FILE})")
        p = _asset(s)
        if p:
            return p, f"job.outro 경로={p}"
        return None, f"job.outro='{s}' 파일을 찾지 못해 붙이지 않음"

    # ── 자동 판정 — 『엑스의 고백』 편일 때만 ──
    if ch in OTHER_OUTRO_CHANNELS:
        return None, f"channel={ch} (『엑스의 고백』 아님 → 아웃트로 없음)"
    if ch in XGOBACK_OUTRO_CHANNELS:
        why = f"channel={ch} (『엑스의 고백』)"
    elif preset in ("xgoback", "xgoback_wattasi"):
        why = f"preset={preset} (『엑스의 고백』)"
    elif tts_preset in XGOBACK_TTS_PRESETS and ch == "":
        why = f"tts_preset={tts_preset} (『엑스의 고백』 확정 TTS · channel 미지정)"
    else:
        return None, f"channel={ch or '-'} preset={preset or '-'} (『엑스의 고백』 아님 → 아웃트로 없음)"
    p = _asset(OUTRO_FILE)
    if not p:
        return None, f"{why} 이지만 아웃트로 파일이 없습니다({OUTRO_FILE})"
    return p, why


def _probe_json(path: Path, args: List[str]) -> dict:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", *args, "-of", "json", str(path)],
                           capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return json.loads(r.stdout or "{}")
    except Exception:  # noqa: BLE001
        pass
    return {}


def _media_info(path: Path) -> dict:
    """아웃트로 병합에 필요한 규격 — 해상도·fps·프로파일·길이·오디오 유무/샘플레이트/채널."""
    v = ((_probe_json(path, ["-select_streams", "v:0", "-show_entries",
                             "stream=width,height,r_frame_rate,avg_frame_rate,pix_fmt,profile"])
          .get("streams") or [{}])[0]) or {}
    a = ((_probe_json(path, ["-select_streams", "a:0", "-show_entries",
                             "stream=sample_rate,channels"])
          .get("streams") or [{}])[0]) or {}
    fm = _probe_json(path, ["-show_entries", "format=duration"]).get("format") or {}
    try:
        dur = float(fm.get("duration") or 0.0)
    except (TypeError, ValueError):
        dur = 0.0
    try:
        a_rate = int(a.get("sample_rate") or 48000)
    except (TypeError, ValueError):
        a_rate = 48000
    try:
        a_ch = int(a.get("channels") or 2)
    except (TypeError, ValueError):
        a_ch = 2
    return {"w": int(v.get("width") or 0), "h": int(v.get("height") or 0),
            "fps": str(v.get("r_frame_rate") or v.get("avg_frame_rate") or "0/1"),
            "pix_fmt": str(v.get("pix_fmt") or "yuv420p"),
            "profile": str(v.get("profile") or ""), "dur": dur,
            "has_audio": bool(a.get("channels")), "a_rate": a_rate, "a_ch": a_ch}


def append_outro(mp4: Path, outro: Path, work: Path, croot: Optional[Path] = None) -> bool:
    """본편 mp4 뒤에 엔딩 아웃트로를 이어 붙인다 (v1.9.3 · 2026-12-22).

    본편은 재인코딩하지 않는다 — 아웃트로 8초만 본편 규격(해상도·fps·yuv420p·H.264
    프로파일·오디오 샘플레이트/채널)에 맞춰 다시 인코딩한 뒤 concat demuxer(-c copy)로 잇는다.
    이어붙인 길이가 기대치(본편+아웃트로)와 어긋나면 filter_complex concat 전체 재인코딩으로
    대체한다. 어느 쪽도 실패하면 본편을 건드리지 않고 False 를 돌려준다.
    """
    try:
        if not mp4.exists() or not outro.exists() or mp4.stat().st_size < 10000:
            return False
        mi = _media_info(mp4)
        oi = _media_info(outro)
        W, H = (mi["w"] or 1280), (mi["h"] or 720)
        fps_s = mi["fps"] if _fps_float(mi["fps"]) > 0 else "20/1"
        base_dur, outro_dur = float(mi["dur"]), float(oi["dur"])
        if base_dur <= 0 or outro_dur <= 0:
            log(f"[outro] ⚠ 길이 확인 실패 (본편 {base_dur:.2f}s · 아웃트로 {outro_dur:.2f}s) — 붙이지 않음")
            return False
        # v1.9.6 (2026-12-23) — 오디오 유무는 본편/아웃트로를 따로 본다.
        #   본편에 오디오가 있는데 아웃트로에 없다고 본편 오디오까지 버리지 않는다.
        #   아웃트로에만 오디오가 없으면 anullsrc 로 무음 트랙을 채워 concat 한다.
        main_has_audio = bool(mi["has_audio"])
        outro_has_audio = bool(oi["has_audio"])
        has_audio = bool(main_has_audio or outro_has_audio)
        outro_silent = has_audio and not outro_has_audio
        main_silent = has_audio and not main_has_audio
        a_rate, a_ch = mi["a_rate"], (1 if mi["a_ch"] == 1 else 2)
        layout = "mono" if a_ch == 1 else "stereo"
        work.mkdir(parents=True, exist_ok=True)

        # ① 아웃트로를 본편 규격에 맞춰 짧게 재인코딩(8초) — v1.12.0 고정 세그먼트 캐시 우선
        matched = work / "outro_matched.mp4"
        vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
              f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,fps={fps_s},setsar=1,format=yuv420p")
        prof = mi["profile"].strip().lower()
        venc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
        if prof in ("main", "baseline", "constrained baseline"):
            venc = ["-c:v", "libx264", "-profile:v", "baseline" if prof.startswith("base") else "main",
                    "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
        _aenc = ["-c:a", "aac", "-aac_coder", AAC_CODER, "-b:a", "192k", "-ar", str(a_rate), "-ac", str(a_ch)]
        _cache_hit = False
        if RC is not None and has_audio and not outro_silent:
            try:
                _cm = RC.cached_outro_segment(outro, W, H, fps_s, work, root=croot,
                                              vargs=venc, aargs=_aenc)
                if _cm.exists() and _cm.stat().st_size >= 10000:
                    matched = _cm
                    _cache_hit = True
                    log(f"[outro] 고정 세그먼트 캐시 재사용 — {_cm.name} ({_cm.parent.name[:12]})")
            except Exception as _eo:  # noqa: BLE001
                log(f"[outro] ⚠ 고정 세그먼트 캐시 오류({type(_eo).__name__}: {_eo}) — 직접 재인코딩")
        if not _cache_hit:
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(outro)]
            if outro_silent:
                # 아웃트로에 오디오가 없다 — 길이만 같은 무음 트랙을 붙여 준다(본편 오디오 보존)
                cmd += ["-f", "lavfi", "-i", f"anullsrc=r={a_rate}:cl={'mono' if a_ch == 1 else 'stereo'}"]
            cmd += ["-vf", vf, *venc]
            if has_audio and not outro_silent:
                cmd += _aenc
            elif outro_silent:
                cmd += ["-map", "0:v:0", "-map", "1:a:0", "-shortest"] + _aenc
            else:
                cmd += ["-an"]
            cmd += ["-movflags", "+faststart", str(matched)]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            if r.returncode != 0 or not matched.exists() or matched.stat().st_size < 10000:
                log(f"[outro] ⚠ 아웃트로 규격 맞춤 실패(rc={r.returncode}) — {(r.stderr or '').strip()[-200:]}")
                return False

        # ② concat demuxer + -c copy — 본편은 그대로 복사하고 아웃트로만 새로 붙는다
        expect = base_dur + outro_dur
        lst = work / "outro_concat.txt"
        lst.write_text("".join(f"file '{Path(p).resolve()}'\n" for p in (mp4, matched)), encoding="utf-8")
        out = mp4.with_name(mp4.stem + ".with_outro.mp4")
        if out.exists():
            try:
                out.unlink()
            except OSError:
                pass
        rc = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
             "-c", "copy", "-movflags", "+faststart", str(out)],
            capture_output=True, text=True, timeout=900)
        ok_copy = False
        if rc.returncode == 0 and out.exists() and out.stat().st_size > mp4.stat().st_size:
            new_dur = float(_media_info(out)["dur"])
            if abs(new_dur - expect) <= 0.6:
                ok_copy = True
            else:
                log(f"[outro] concat copy 길이 불일치 ({new_dur:.2f}s ≠ {expect:.2f}s) — 전체 재인코딩으로 대체")
        else:
            log(f"[outro] concat copy 실패(rc={rc.returncode}): {(rc.stderr or '').strip()[-200:]}")

        ok = ok_copy
        # ③ 최후 수단 — filter_complex concat 전체 재인코딩(본편까지 다시 인코딩)
        if not ok:
            fc = (f"[0:v]fps={fps_s},scale={W}:{H},setsar=1,format=yuv420p[v0];"
                  f"[1:v]{vf}[v1];[v0][v1]concat=n=2:v=1:a=0[v]")
            if has_audio:
                if main_silent:
                    fc += (f";anullsrc=r=48000:cl={layout},atrim=0:{base_dur:.3f},asetpts=N/SR/TB[a0];")
                else:
                    fc += (";[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=" + layout + "[a0];")
                if outro_silent:
                    fc += (f";anullsrc=r=48000:cl={layout},atrim=0:{outro_dur:.3f},asetpts=N/SR/TB[a1];")
                else:
                    fc += ("[1:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=" + layout + "[a1];")
                fc += "[a0][a1]concat=n=2:v=0:a=1[a]"
            cmd2 = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-i", str(outro),
                    "-filter_complex", fc, "-map", "[v]"]
            if has_audio:
                cmd2 += ["-map", "[a]", "-c:a", "aac", "-aac_coder", AAC_CODER, "-b:a", "192k", "-ar", str(a_rate), "-ac", str(a_ch)]
            else:
                cmd2 += ["-an"]
            cmd2 += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                     "-movflags", "+faststart", str(out)]
            r2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=3600)
            if r2.returncode == 0 and out.exists() and out.stat().st_size > 10000:
                new_dur = float(_media_info(out)["dur"])
                if abs(new_dur - expect) <= 0.8:
                    ok = True
                else:
                    log(f"[outro] 재인코딩 concat 길이 불일치 ({new_dur:.2f}s ≠ {expect:.2f}s)")
            if not ok:
                log(f"[outro] ⚠ 아웃트로 병합 실패 — 본편을 그대로 둡니다 ({(r2.stderr or '').strip()[-200:]})")
        if not ok:
            try:
                if out.exists():
                    out.unlink()
            except OSError:
                pass
            return False

        out.replace(mp4)
        final_dur = float(_media_info(mp4)["dur"])
        log(f"[outro] ✅ 엔딩 아웃트로 병합 완료 — {base_dur:.2f}s + {outro_dur:.2f}s = {final_dur:.2f}s "
            f"({outro.name} · {'전체 재인코딩' if not ok_copy else 'concat copy'})")
        return True
    except Exception as e:  # noqa: BLE001 — 아웃트로 실패 때문에 본편 렌더를 잃지 않는다
        log(f"[outro] ⚠ 아웃트로 병합 오류: {type(e).__name__}: {e} — 본편 유지")
        return False


# ════════════════════════════════════════════════════════════════════════
# v1.9.7 (2026-12-23) 시각 QA 시트 — lipsync_qc.jpg · visual_qa_grid.jpg
# ════════════════════════════════════════════════════════════════════════
def _qc_font(size: int):
    for p in (FONT_DIR / "Pretendard-Bold.otf", FONT_DIR / "Pretendard-Black.otf"):
        try:
            if p.exists():
                return ImageFont.truetype(str(p), size)
        except Exception:  # noqa: BLE001
            pass
    try:
        return ImageFont.load_default()
    except Exception:  # noqa: BLE001
        return None


def _clip_frame(clip: Path, t: float, out_png: Path) -> bool:
    """장면 클립에서 한 프레임을 뽑는다(ffmpeg)."""
    try:
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{max(0.0, t):.2f}",
                            "-i", str(clip), "-frames:v", "1", str(out_png)],
                           capture_output=True, timeout=60)
        return r.returncode == 0 and out_png.exists() and out_png.stat().st_size > 1000
    except Exception as e:  # noqa: BLE001
        log(f"[vis] 프레임 추출 실패 {Path(clip).name}: {type(e).__name__}: {e}")
        return False


def _part_specs_of(sc: dict) -> List[dict]:
    """장면의 입 패치(parts) 목록 — wattasi_fx 와 같은 키(parts/face_parts/expression_parts)."""
    out: List[dict] = []
    for key in ("parts", "face_parts", "expression_parts"):
        raw = sc.get(key)
        if isinstance(raw, dict):
            out.append(raw)
        elif isinstance(raw, list):
            out.extend(x for x in raw if isinstance(x, dict))
    return out


_LEGACY_KB_KNOWN = ("in", "out", "left", "right")
# render_longform.kenburns() 의 `_wattasi_modes` 와 같은 값 — 구 wattasi_fx 점검용(레거시 여부 판별)
WATTA_WFX_KB_MODES = (
    "push", "push_in", "pushin", "푸시", "푸시인", "punch", "punch_in", "punchin",
    "펀치", "펀치인", "hold", "none", "static", "정지",
    "snap", "snapzoom", "스냅", "스냅줌", "shake", "쉐이크", "셰이크", "진동",
    "whip", "휘프", "whip_left", "whipleft", "whip_right", "whipright",
    "insert", "인서트", "디테일",
)


def parts_follow_audit(scenes: List[dict]) -> List[dict]:
    """parts_follow_camera 점검 (v1.10.3 · 2026-12-25) — 렌더 전 경고만 남긴다(렌더를 막지 않는다).

    조용히 무시되는 경우를 없앤다:
      · parts_follow_camera:true 인데 추종 함수가 없어 고정 좌표로 그리는 컷
      · kenburns 가 비표준 레거시 값이라 배경의 기본(중앙 줌인) 창으로 추종하는 컷
    반환: [{"type", "field", "message"}, …] — longform_qc precheck 경고와 같은 모양.
    """
    warns: List[dict] = []
    for i, sc in enumerate(scenes or []):
        if not isinstance(sc, dict) or not sc.get("parts_follow_camera"):
            continue
        if not _part_specs_of(sc):
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        if WFX is None or not hasattr(WFX, "part_frames_at_cam"):
            warns.append({"type": "parts_follow_camera", "field": sid,
                          "message": f"{i + 1}번 컷: parts_follow_camera=true 이지만 wattasi_fx 추종 함수가 없어 "
                                     "고정 좌표로 그립니다"})
            continue
        cam = (WFX.cam_spec(sc) if hasattr(WFX, "cam_spec")
               else (sc.get("camera") if isinstance(sc.get("camera"), dict) else None))
        kb = str(sc.get("kenburns") or "in")
        if cam is None and hasattr(WFX, "is_legacy_kenburns") and WFX.is_legacy_kenburns(kb, None):
            if not hasattr(WFX, "legacy_camera_view"):
                warns.append({"type": "parts_follow_camera", "field": sid,
                              "message": f"{i + 1}번 컷: kenburns '{kb}' 레거시 추종 함수(legacy_camera_view)가 "
                                         "없어 고정 좌표로 그립니다 — wattasi_fx v1.2.0+ 필요"})
            elif kb not in _LEGACY_KB_KNOWN:
                warns.append({"type": "parts_follow_camera", "field": sid,
                              "message": f"{i + 1}번 컷: kenburns '{kb}' 는 비표준 레거시 모드 — 배경과 같은 "
                                         "기본(중앙 줌인) 창으로 파츠를 추종합니다"})
        elif cam is None and not hasattr(WFX, "is_legacy_kenburns") \
                and str(kb).strip().lower() not in WATTA_WFX_KB_MODES:
            # 구 wattasi_fx(v1.1.0 이하) — cam_spec 이 레거시 kenburns 에 None 을 돌려주고 추종 함수도 없다
            warns.append({"type": "parts_follow_camera", "field": sid,
                          "message": f"{i + 1}번 컷: kenburns '{kb}' 레거시 추종을 켤 수 없어 고정 좌표로 그립니다 "
                                     "— wattasi_fx v1.2.0+ 필요"})
    return warns


def _part_frame_box(spec: dict, W: int, H: int) -> Optional[tuple]:
    """패치 하나의 선언 박스(프레임 px, 카메라 전) — longform_qc.check_patch_camera 와 같은 규칙."""
    try:
        xr = float(spec.get("x_ratio") if spec.get("x_ratio") is not None else 0.0)
        yr = float(spec.get("y_ratio") if spec.get("y_ratio") is not None else 0.0)
    except (TypeError, ValueError):
        return None
    wr, hr = spec.get("w_ratio"), spec.get("h_ratio")
    pw = ph = None
    vraw = spec.get("variants") or spec.get("frames")
    if not isinstance(vraw, list) or not vraw:
        vraw = [{"src": spec.get("src") or spec.get("image")}]
    for v in vraw:
        if isinstance(v, str):
            v = {"src": v}
        if not isinstance(v, dict):
            continue
        src = str(v.get("src") or v.get("image") or "").strip()
        if not src or src.startswith(("http://", "https://", "data:", "ai:")):
            continue
        p = Path(src).expanduser()
        if p.exists():
            try:
                with Image.open(p) as im:
                    pw, ph = im.size
            except Exception:  # noqa: BLE001
                pass
            if pw:
                break
    try:
        if wr not in (None, "") and hr not in (None, ""):
            w_px, h_px = float(wr) * W, float(hr) * H
        elif wr not in (None, ""):
            w_px = float(wr) * W
            h_px = (float(ph) * w_px / max(1.0, float(pw))) if (pw and ph) else w_px
        elif hr not in (None, ""):
            h_px = float(hr) * H
            w_px = (float(pw) * h_px / max(1.0, float(ph))) if (pw and ph) else h_px
        elif pw and ph:
            w_px, h_px = float(pw), float(ph)
        else:
            return None
    except (TypeError, ValueError):
        return None
    anchor = str(spec.get("anchor") or "top_left").strip().lower()
    if anchor == "center":
        px0, py0 = xr * W - w_px / 2, yr * H - h_px / 2
    elif anchor == "bottom_center":
        px0, py0 = xr * W - w_px / 2, yr * H - h_px
    else:
        px0, py0 = xr * W, yr * H
    return (px0, py0, px0 + w_px, py0 + h_px)


def _scene_base_wh(sc: dict, W: int, H: int) -> Tuple[float, float]:
    """장면 배경의 기준판(cover-fit) 크기 — 카메라 창(parts_follow_camera) 계산용."""
    spec = str(sc.get("image") or "").strip()
    if spec and not spec.startswith(("data:", "http://", "https://", "ai:", "pollinations:")):
        p = Path(spec[7:] if spec.startswith("file://") else spec).expanduser()
        if p.exists():
            try:
                with Image.open(p) as im:
                    iw, ih = im.size
                scl = max(W / iw, H / ih)
                if scl > 0.999:
                    return float(max(1, int(iw * scl + 0.5))), float(max(1, int(ih * scl + 0.5)))
                return float(iw), float(ih)
            except Exception:  # noqa: BLE001
                pass
    return float(W), float(H)


def _fit_tile(im: Image.Image, tw: int, th: int) -> Image.Image:
    """비율을 유지한 최대 fit 타일(남는 부분은 검정) — 늘어나거나 잘리지 않게."""
    w, h = im.size
    if w < 1 or h < 1:
        return Image.new("RGB", (tw, th), (0, 0, 0))
    scl = min(tw / float(w), th / float(h))
    nw, nh = max(1, int(w * scl)), max(1, int(h * scl))
    out = Image.new("RGB", (tw, th), (0, 0, 0))
    out.paste(im.resize((nw, nh), Image.Resampling.LANCZOS), ((tw - nw) // 2, (th - nh) // 2))
    return out


def build_lipsync_qc_sheet(scenes: List[dict], clips: List[Path], durations: List[float],
                           out_path: Path, W: int, H: int, max_tiles: int = 12) -> dict:
    """입 패치(parts/립싱크) 적용 컷만 뽑아 확대 크롭 시트 lipsync_qc.jpg 를 만든다 (v1.9.7).

    · 렌더된 장면 클립의 중간 시점 프레임에서 패치 박스 주변만 잘라 확대한다.
    · 타일 캡션에 장면 id·시각·패치 수. 최대 max_tiles 컷(초과하면 등간격 표본).
    """
    info: Dict[str, object] = {"path": "", "tiles": [], "skipped": 0, "total_parts_scenes": 0}
    targets = []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        specs = _part_specs_of(sc)
        if specs and i < len(clips):
            targets.append((i, sc, specs))
    info["total_parts_scenes"] = len(targets)
    if not targets:
        return info
    if len(targets) > max_tiles:
        step = len(targets) / float(max_tiles)
        targets = [targets[int(k * step)] for k in range(max_tiles)]
    tmpd = out_path.parent / "_vis_tmp"
    tmpd.mkdir(parents=True, exist_ok=True)
    tiles = []
    for i, sc, specs in targets:
        dur = float(durations[i] if i < len(durations) else (sc.get("seconds") or 4.5))
        t = max(0.05, min(dur * 0.5, dur - 0.1))
        fr = tmpd / f"lip_{i:02d}.png"
        if not _clip_frame(Path(clips[i]), t, fr):
            info["skipped"] = int(info["skipped"]) + 1
            continue
        try:
            with Image.open(fr) as im0:
                im = im0.convert("RGB")
        except Exception:  # noqa: BLE001
            info["skipped"] = int(info["skipped"]) + 1
            continue
        box = None
        cam = (WFX.cam_spec(sc) if (WFX is not None and hasattr(WFX, "cam_spec"))
               else (sc.get("camera") if isinstance(sc.get("camera"), dict) else None))
        kb = str(sc.get("kenburns") or "in")
        # v1.10.3 — 레거시 kenburns 컷도 추종 창을 쓴다(배경과 같은 창).
        _legacy_view = (cam is None and WFX is not None and hasattr(WFX, "is_legacy_kenburns")
                        and WFX.is_legacy_kenburns(kb, None))
        follow = bool(sc.get("parts_follow_camera")) and WFX is not None and (cam is not None or _legacy_view)
        bw, bh = _scene_base_wh(sc, W, H)
        sx, sy = bw / float(W), bh / float(H)
        view = None
        if WFX is not None and hasattr(WFX, "camera_view"):
            try:
                view = WFX.camera_view(t, dur, kb, cam, bw, bh, W, H)
            except Exception:  # noqa: BLE001
                view = None
        for sp in specs:
            b = _part_frame_box(sp, W, H)
            if b is None:
                continue
            x0, y0, x1, y1 = b
            if follow and view is not None:
                x0 = (x0 * sx - view["cx"]) * view["kw"]
                x1 = (x1 * sx - view["cx"]) * view["kw"]
                y0 = (y0 * sy - view["cy"]) * view["kh"]
                y1 = (y1 * sy - view["cy"]) * view["kh"]
            b2 = (x0, y0, x1, y1)
            box = b2 if box is None else (min(box[0], b2[0]), min(box[1], b2[1]),
                                          max(box[2], b2[2]), max(box[3], b2[3]))
        if box is None:
            box = (W * 0.3, H * 0.2, W * 0.7, H * 0.7)
        bw_px, bh_px = max(1.0, box[2] - box[0]), max(1.0, box[3] - box[1])
        padx = max(64.0, bw_px * 0.7)
        pady = max(56.0, bh_px * 0.95)
        cx0, cy0 = max(0, int(box[0] - padx)), max(0, int(box[1] - pady))
        cx1, cy1 = min(W, int(box[2] + padx)), min(H, int(box[3] + pady))
        if cx1 - cx0 < 40 or cy1 - cy0 < 40:
            cx0, cy0, cx1, cy1 = 0, 0, W, H
        tiles.append({"scene": i + 1, "id": str(sc.get("id") or f"S{i + 1:02d}"),
                      "t": round(t, 2), "crop": im.crop((cx0, cy0, cx1, cy1)),
                      "n_parts": len(specs), "crop_box": [cx0, cy0, cx1, cy1]})
    if not tiles:
        return info
    cols = 4 if len(tiles) > 4 else max(1, len(tiles))
    tw, th, cap = 360, 240, 26
    rows = (len(tiles) + cols - 1) // cols
    sh = Image.new("RGB", (cols * tw, rows * (th + cap)), (24, 24, 24))
    d = ImageDraw.Draw(sh)
    f = _qc_font(18)
    for k, tl in enumerate(tiles):
        r, c = divmod(k, cols)
        x, y = c * tw, r * (th + cap)
        sh.paste(_fit_tile(tl["crop"], tw, th), (x, y))
        d.rectangle((x, y + th, x + tw, y + th + cap), fill=(12, 12, 12))
        if f is not None:
            d.text((x + 8, y + th + 3), f"{tl['id']} t={tl['t']}s parts {tl['n_parts']}",
                   fill=(255, 220, 90), font=f)
        info["tiles"].append({"scene": tl["scene"], "id": tl["id"], "t": tl["t"],
                              "n_parts": tl["n_parts"], "crop_box": tl["crop_box"]})
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sh.save(out_path, "JPEG", quality=88)
    info["path"] = str(out_path)
    info["cols"] = cols
    return info


def build_visual_qa_grid(scenes: List[dict], clips: List[Path], durations: List[float],
                         out_path: Path, W: int, H: int, max_tiles: int = 10) -> dict:
    """대표 컷 샘플 그리드(최대 10컷) — 손·팔·얼굴 이상 1차 스크리닝용 visual_qa_grid.jpg (v1.9.7)."""
    info: Dict[str, object] = {"path": "", "tiles": []}
    n = len(scenes)
    if not n:
        return info
    if n <= max_tiles:
        idxs = list(range(n))
    else:
        idxs = sorted(set(int(round(k * (n - 1) / float(max_tiles - 1))) for k in range(max_tiles)))
    tmpd = out_path.parent / "_vis_tmp"
    tmpd.mkdir(parents=True, exist_ok=True)
    shots = []
    for i in idxs:
        if i >= len(clips):
            continue
        dur = float(durations[i] if i < len(durations) else (scenes[i].get("seconds") or 4.5))
        t = max(0.05, min(dur * 0.5, dur - 0.1))
        fr = tmpd / f"grid_{i:02d}.png"
        if not _clip_frame(Path(clips[i]), t, fr):
            continue
        try:
            with Image.open(fr) as im0:
                im = im0.convert("RGB")
        except Exception:  # noqa: BLE001
            continue
        shots.append((i, str(scenes[i].get("id") or f"S{i + 1:02d}"), im))
    if not shots:
        return info
    cols = 5 if len(shots) > 4 else max(1, len(shots))
    tw, th, cap = 384, 216, 24
    rows = (len(shots) + cols - 1) // cols
    grid = Image.new("RGB", (cols * tw, rows * (th + cap)), (16, 16, 16))
    d = ImageDraw.Draw(grid)
    f = _qc_font(17)
    for k, (i, sid, im) in enumerate(shots):
        r, c = divmod(k, cols)
        x, y = c * tw, r * (th + cap)
        grid.paste(_fit_tile(im, tw, th), (x, y))
        d.rectangle((x, y + th, x + tw, y + th + cap), fill=(10, 10, 10))
        if f is not None:
            d.text((x + 6, y + th + 2), f"{sid} (scene {i + 1})", fill=(255, 220, 90), font=f)
        info["tiles"].append({"scene": i + 1, "id": sid})
    grid.save(out_path, "JPEG", quality=86)
    info["path"] = str(out_path)
    return info


def _failed_scene_rows(post_rep: dict) -> list:
    """postcheck 리포트에서 실패한 장면 ID·원인을 구조화한다(qc_report.json 용)."""
    out: list = []
    srep = post_rep.get("sentences") or {}
    for m in srep.get("missing") or []:
        out.append({"scene": m.get("scene"), "id": str(m.get("id") or ""),
                    "reason": "문장 미확인(Whisper)", "text": m.get("text") or "",
                    "heard": m.get("heard") or "", "ratio": m.get("ratio")})
    nrep = post_rep.get("numbers") or {}
    for m in nrep.get("missing") or []:
        out.append({"scene": m.get("scene"), "id": str(m.get("id") or ""),
                    "reason": "숫자 누락/오독", "expected": m.get("raw") or "",
                    "heard": m.get("heard") or ""})
    for x in nrep.get("extra") or []:
        if x.get("expected_guess"):
            out.append({"scene": x.get("scene"), "id": str(x.get("id") or ""),
                        "reason": "숫자 불일치 의심", "expected": x.get("expected_guess"),
                        "heard": x.get("heard") or ""})
    for r in post_rep.get("scenes") or []:
        if r.get("sentences") and r.get("matched") == 0:
            out.append({"scene": r.get("index"), "id": str(r.get("id") or ""),
                        "reason": "음성이 확인되지 않은 장면(무음/누락)"})
    gqa = post_rep.get("gemini_audio_qa") or {}
    for it in gqa.get("issues") or []:
        out.append({"scene": it.get("scene"), "id": str(it.get("id") or ""),
                    "reason": f"Gemini 2차 청취: {it.get('reason') or it.get('type') or '문제'}",
                    "expected": it.get("expected") or "", "heard": it.get("heard") or ""})
    # 같은 (scene, id, reason) 중복 정리
    seen, uniq = set(), []
    for r in out:
        k = (r.get("scene"), r.get("id"), r.get("reason"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    return uniq


def build_qc_report(job: dict, out_dir: Path, post_rep: Optional[dict] = None,
                    extra: Optional[dict] = None) -> dict:
    """이번 렌더의 qc_report.json 재료 — pre/postcheck·표정 매핑·자막 분할·숫자·라우드니스·립싱크."""
    pre = QCCTX.get("precheck") or {}
    post = post_rep if post_rep is not None else (QCCTX.get("postcheck") or {})
    pre_verdict = str(QCCTX.get("precheck_verdict") or (pre or {}).get("verdict") or "SKIP")
    post_verdict = str(QCCTX.get("postcheck_verdict") or (post or {}).get("verdict") or "SKIP")
    failed = _failed_scene_rows(post) if post else []
    vqa = (extra or {}).get("visual_qa") or QCCTX.get("visual_qa") or {}
    tn = QCCTX.get("tail_noise") or (pre or {}).get("tail_noise") or {}
    # 종합 판정 — FAIL 이 하나라도 있으면 FAIL, 아니면 WARN 이 있으면 WARN
    verdicts = [pre_verdict, post_verdict, str(vqa.get("status") or ""),
                str((tn or {}).get("status") or ""),
                # v1.13.0 — TTS 연기(acting) 게이트 · 지시문 누수 검사
                str((QCCTX.get("acting_gate") or {}).get("verdict") or ""),
                str((QCCTX.get("acting_leak") or {}).get("verdict") or ""),
                # v1.13.3 — 프로브 선행 영수증 · 컷별 ASR 누수 전수 검사 · 합성 중단
                str((QCCTX.get("acting_probe") or {}).get("verdict") or ""),
                str((QCCTX.get("acting_cut_asr") or {}).get("verdict") or ""),
                str((QCCTX.get("acting_cut_inline_fail") or {}).get("verdict") or "")]
    if "FAIL" in verdicts:
        qc_verdict = "FAIL"
    elif "WARN" in verdicts or failed:
        qc_verdict = "WARN"
    elif all(v in ("PASS", "SKIP", "") for v in verdicts) and (pre or post):
        qc_verdict = "PASS"
    else:
        qc_verdict = "SKIP"
    report = {
        "tool": "render_longform",
        "version": VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime()),
        "title": job.get("title", ""),
        "channel": job.get("channel", ""),
        "preset": job.get("preset", ""),
        "scenes": len(job.get("scenes") or []),
        "qc_verdict": qc_verdict,
        "precheck": {"verdict": pre_verdict,
                     "counts": (pre or {}).get("counts", {}),
                     "errors": (pre or {}).get("errors", []),
                     "warnings": (pre or {}).get("warnings", [])},
        "postcheck": {"verdict": post_verdict,
                      "failures": (post or {}).get("failures", []),
                      "warnings": (post or {}).get("warnings", []),
                      "sentences": {k: v for k, v in ((post or {}).get("sentences") or {}).items()
                                    if k != "missing"},
                      "numbers": {k: v for k, v in ((post or {}).get("numbers") or {}).items()
                                  if k not in ("missing", "extra")},
                      "gemini_audio_qa": (post or {}).get("gemini_audio_qa") or {}},
        "failed_scenes": failed,
        "expression_map": QCCTX.get("expression_map") or [],
        "expr_rig": QCCTX.get("expr_rig") or {},
        "subtitle_split": QCCTX.get("subtitle_split") or [],
        "hangul_number": {"count": ((pre or {}).get("counts") or {}).get("hangul_numbers", 0),
                          "scenes": ((pre or {}).get("counts") or {}).get("hangul_scenes", [])},
        "number_highlight_warnings": [w for w in ((pre or {}).get("warnings") or [])
                                      if w.get("type") in ("number_not_yellow", "number_hl")],
        "font_px": QCCTX.get("font_px") or {},
        "tts_numerals": {"count": int(QCCTX.get("tts_numerals_count") or 0),
                         "samples": QCCTX.get("tts_numerals_samples") or []},
        "loudness": extra.get("loudness") if extra else None,
        "auto_heal": extra.get("auto_heal") if extra else [],
        "outro": extra.get("outro") if extra else None,
        "preview540": extra.get("preview540") if extra else None,
        # v1.9.7 (2026-12-23) — 주인공 화풍 게이트 · 시각 결함 비전 스크리닝 · lipsync_qc 시트
        "hero_style": QCCTX.get("hero_style") or {},
        "visual_qa": vqa,
        "lipsync_qc": QCCTX.get("lipsync_qc") or {},
        # v1.9.8 (2026-12-23) — 다장면(>=4컷) 메타(location·age·gender) 커버리지 권장 안내(INFO · 비차단)
        "meta_coverage": (pre or {}).get("meta_coverage") or {},
        "tts_leak_guard": QCCTX.get("tts_leak_guard") or [],
        # v1.9.9 (2026-12-24) — 오디오 끝부분 치직/클리핑·하드컷 게이트 결과(전 컷 수치)
        "tail_noise": tn,
        "tts_hash_lock": QCCTX.get("tts_hash_lock") or {},
        # v1.13.0 (2026-12-27) — TTS 연기(acting) 게이트: sidecar 증명 · F0 억양 변동(컷별 결과·FAIL 컷) · 누수 · 우회 차단
        "acting_gate": QCCTX.get("acting_gate") or {},
        "acting_gate_history": QCCTX.get("acting_gate_hist") or [],
        "acting_leak": QCCTX.get("acting_leak") or {},
        # v1.13.3 (2026-12-27) — 프로브 선행 강제(probe_ok 영수증) · 컷별 ASR 누수 전수 검사 · 합성 중단 기록
        "acting_probe": QCCTX.get("acting_probe") or {},
        "acting_cut_asr": QCCTX.get("acting_cut_asr") or {},
        "acting_cut_inline_fail": QCCTX.get("acting_cut_inline_fail") or {},
        # v1.11.0 (2026-12-26) — 0원 코드 입 3단 · 코드 눈 깜빡임 · 실제 프레임 눈검수 시트 · precheck 게이트
        "mouth_code": QCCTX.get("mouth_code") or [],
        "blink_code": QCCTX.get("blink_code") or [],
        "blink_legacy": QCCTX.get("blink_legacy") or [],
        "blink_failed": QCCTX.get("blink_failed") or [],
        "frame_qc_sheets": QCCTX.get("frame_qc_sheets") or {},
        "tts_korean_gate": (pre or {}).get("tts_korean") or {},
        "bg_dup": (pre or {}).get("bg_dup") or {},
        "style_gate": (pre or {}).get("style_gate") or {},
        "bgm_policy": (pre or {}).get("bgm_policy") or {},
        # v1.16.0 (2026-12-30) — 3대 재발방지 게이트: 경계 클릭·화자별 활성 RMS·Gate 3 립싱크·다인 비율
        "audio_edge": QCCTX.get("audio_edge") or (pre or {}).get("audio_edge") or {},
        "cast_loudness": QCCTX.get("cast_loudness") or (pre or {}).get("cast_loudness") or {},
        "lipsync_gate": (post or {}).get("lipsync_gate") or (pre or {}).get("lipsync_gate") or {},
        "cast_ratio": (pre or {}).get("cast_ratio") or {},
        # v1.14.0 — 장면 경로(ffmpeg zoompan 직통/ Pillow) · 패리티 게이트 · 폴백 · finalize_loudness
        "ff_direct": QCCTX.get("ff_direct") or {},
        "finalize_loudness": QCCTX.get("finalize_loudness") or {},
        # v1.15.0 (2026-12-29) — 시간 상수 명시 노출 · 화자 일관성 · postcheck 요약/모드 · 크롭 QC
        "time_constants": {"scene_lead_s": float(SCENE_LEAD),
                           "scene_tail_s": float(job.get("scene_gap") if job.get("scene_gap") not in (None, "") else SCENE_TAIL),
                           "end_tail_s": float(job.get("end_tail_s", END_TAIL_S) if str(job.get("end_tail_s", END_TAIL_S)).replace('.', '', 1).isdigit() else END_TAIL_S),
                           "first_cut_pad_s": round(float(job.get("first_cut_pad_ms") or 0) / 1000.0, 3),
                           "min_gap_s": round(float(job.get("min_gap_ms") or 100) / 1000.0, 3),
                           "aac_coder": AAC_CODER,
                           "fade_in_s": float(FADE_IN_S), "fade_out_s": float(FADE_OUT_S),
                           "edge_pad_pre_s": float(EDGE_PAD_PRE_S), "edge_pad_post_s": float(EDGE_PAD_POST_S),
                           "scene_count": len(job.get("scenes") or [])},
        "voice_consistency": QCCTX.get("voice_consistency") or {},
        "postcheck_summary": (post or {}).get("summary") or {},
        "postcheck_mode": (post or {}).get("postcheck_mode") or QCCTX.get("postcheck_mode") or "",
        "llm_timeout_s": (post or {}).get("llm_timeout_s") or QCCTX.get("llm_timeout_s") or "",
        "preview540_tp": QCCTX.get("preview540_tp"),
        "qc_crops": QCCTX.get("qc_crops") or {},
        # v1.17.0-track1 (2026-12-30) — 트랙1 코어 패치 12건 실적
        "slow_speed_gate": QCCTX.get("slow_speed_gate") or {},
        "blink_eye_gate": QCCTX.get("blink_eye_gate") or {},
        "blink_eye_runtime": QCCTX.get("blink_eye_runtime") or {},
        "skin_leak": QCCTX.get("skin_leak") or [],
        "skin_leak_verdict": QCCTX.get("skin_leak_verdict") or "",
        "concat_probe": QCCTX.get("concat_probe") or {},
        "concat_fallback": QCCTX.get("concat_fallback") or {},
        "tts_budget": QCCTX.get("tts_budget") or {},
        "aac_coder_check": QCCTX.get("aac_coder_check") or {},
        "remux_only": QCCTX.get("remux_only") or {},
        "lipsync_restored": QCCTX.get("lipsync_restored") or [],
    }
    # v1.10.0 (2026-12-24) — 『엑스의 고백』 렌더 결과 JSON 에 업로드 필수 체크리스트 포함(FAIL 제외)
    _upl = build_upload_checklist(job)
    if _upl is not None and qc_verdict != "FAIL":
        report["upload_checklist"] = _upl
    return report


def _html_escape(x) -> str:
    return (str(x if x is not None else "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def render_qc_summary_html(report: dict) -> str:
    """사람이 한눈에 보는 1장 QC 요약(HTML) — pre/postcheck·표정 매핑·자막 분할·숫자·LUFS/TP·리깅."""
    r = report
    vd = r.get("qc_verdict") or "?"
    color = {"PASS": "#1b7f3b", "WARN": "#a66a00", "FAIL": "#b22222"}.get(vd, "#444")
    lo = r.get("loudness") or {}
    heals = r.get("auto_heal") or []
    heal_last = (heals[-1] or {}) if heals else {}
    after = heal_last.get("after") or heal_last.get("before") or lo or {}
    i_val = after.get("input_i", "?")
    tp_val = after.get("input_tp", "?")
    rows = []
    def row(k, v):
        rows.append(f"<tr><th>{_html_escape(k)}</th><td>{v}</td></tr>")
    pre = r.get("precheck") or {}
    post = r.get("postcheck") or {}
    gqa = post.get("gemini_audio_qa") or {}
    row("종합 판정", f"<b style='color:{color};font-size:20px'>{_html_escape(vd)}</b> "
                    f"<small>{_html_escape(r.get('title'))} · {r.get('scenes')}컷 · {_html_escape(r.get('generated_at'))}</small>")
    _upl = r.get("upload_checklist")
    if _upl:
        row("업로드 필수 체크리스트", "① 전체 공개(일부 공개 금지) · ② 제목 공식('고백' 제외 · 30~35자 · 앞 20자 숫자+결론) · "
            "③ 썸네일 A/B(오열 단독 / '/' 대각선) · ④ 최종 화면(마지막 8초) 구독 프로필 + 위아래 추천 2칸 · "
            "⑤ 고정 댓글 질문+구독 유도 1줄 · ⑥ BGM 외부 출처 표기 금지 · "
            "⑦ 최종 화면 손끝 정렬(구독 배지 중심 y≈340.5 · 간격 ~35px @1280×720 · 재로딩 눈검수 · 본편 안 덮게 아웃트로 시작 시각 확인) · "
            "⑧ 썸네일 A/B 원본 모자·머리·턱 잘림 0건 · ⑨ 비공개 검수 우선(최종 확인 전 public 전환·삭제 금지)")
    row("precheck", f"{_html_escape(pre.get('verdict'))} · 오류 {len(pre.get('errors') or [])} · 경고 {len(pre.get('warnings') or [])}")
    row("postcheck", f"{_html_escape(post.get('verdict'))} · 실패 {len(post.get('failures') or [])} · 경고 {len(post.get('warnings') or [])}")
    _ag = r.get("acting_gate") or {}
    if _ag:
        row("TTS 연기 게이트(v1.13.0)", f"<b>{_html_escape(_ag.get('verdict'))}</b> · {_html_escape(_ag.get('stage'))} · "
            f"중앙값 f0_std {_html_escape(_ag.get('median_f0_std_semi'))}반음 · "
            f"FAIL 컷 {len(_ag.get('fail_cuts') or [])}"
            + (f" · 우회 흔적 {len(_ag.get('violations') or [])}" if _ag.get("violations") else "")
            + f" · 누수 {_html_escape((r.get('acting_leak') or {}).get('verdict') or 'SKIP')}")
    _ap = r.get("acting_probe") or {}
    _aca = r.get("acting_cut_asr") or {}
    if _ap or _aca:
        row("TTS 프로브·누수 전수(v1.13.3)",
            f"프로브 <b>{_html_escape(_ap.get('verdict') or '-')}</b>"
            + (f" (모델 {_html_escape(_ap.get('model'))} · 컷 {len(_ap.get('cuts') or [])})" if _ap else "")
            + f" · 컷별 ASR 누수 {_html_escape(_aca.get('verdict') or '-')}"
            + (f" ({( _aca.get('counts') or {}).get('pass', 0)}/{( _aca.get('counts') or {}).get('checked', 0)}컷)" if _aca else ""))
    row("라우드니스/TP", f"I={_html_escape(i_val)} LUFS · TP={_html_escape(tp_val)} dBFS "
                         f"(Auto-Heal {sum(1 for h in heals if h.get('attempts'))}회 보정)")
    row("표정 자동 매핑", ", ".join(f"{m.get('id')}: {m.get('requested')}→{m.get('mapped')}"
                                 for m in (r.get("expression_map") or [])) or "없음")
    expr_rig = r.get("expr_rig") or {}
    row("표정 리깅(expr_rig)", ", ".join(f"{k}:{v}" for k, v in expr_rig.items()) or "없음")
    splits = r.get("subtitle_split") or []
    row("자막 1줄 자동 분할", "; ".join(f"{s.get('id')}: {len(s.get('cues') or [])}큐" for s in splits[:20]) or "없음")
    row("한글 숫자 게이트", f"위반 {r.get('hangul_number', {}).get('count', 0)}건")
    row("노란 단위 경고", f"{len(r.get('number_highlight_warnings') or [])}건")
    row("TTS 숫자 독음 변환", f"{r.get('tts_numerals', {}).get('count', 0)}건")
    _tnr = r.get("tail_noise") or {}
    _tnr_d = _tnr.get("detected") or []
    _tnr_c = _tnr.get("counts") or {}
    row("오디오 끝부분 노이즈(치직/클리핑)", (
        f"{_html_escape(_tnr.get('status') or '?')} · 검사 {_tnr_c.get('checked', 0)}컷 · 치직/클리핑 {len(_tnr_d)}컷"
        + (f" ({_html_escape(', '.join(str(d.get('field')) for d in _tnr_d[:12]))})" if _tnr_d else "")
        + f" · 하드컷 {_tnr_c.get('hard_cut', 0)}컷(18ms 페이드 {len(_tnr.get('auto_fade') or [])})"))
    row("Gemini 2차 청취", (f"{_html_escape(gqa.get('status') or ('검사 ' + str(gqa.get('checked', 0)) + '컷'))}"
                          f" · 문제 {len(gqa.get('issues') or [])}건 · {_html_escape(gqa.get('note') or '')}"))
    # ── v1.9.7 (2026-12-23) 2차 패치 요약 — 배경 재사용 · 배역 나이↔음성 · 주인공 화풍 · 시각 QA ──
    _bgw = [w for w in (pre.get("warnings") or []) if w.get("type") == "bg_reuse"]
    _bge = [e for e in (pre.get("errors") or []) if e.get("type") == "bg_reuse"]
    row("배경 재사용 검사", (("<br>".join(_html_escape(x.get("message")) for x in (_bge + _bgw)[:10]))
                            if (_bge or _bgw) else "불일치 없음"))
    _vw = [x for x in ((pre.get("errors") or []) + (pre.get("warnings") or []))
           if str(x.get("type") or "").startswith("voice_")]
    row("배역 나이↔음성", (("<br>".join(_html_escape(x.get("message")) for x in _vw[:10]))
                          if _vw else "불일치 없음"))
    _mc = r.get("meta_coverage") or {}
    _mci = _mc.get("items") or []
    row("메타 커버리지(권장 INFO)", (("<br>".join(_html_escape(x.get("message")) for x in _mci[:6]))
                                   + f"<br><small>장소 라벨 {_mc.get('location_scenes', 0)}/{_mc.get('scenes', 0)}컷 · "
                                     f"배역 age/gender {int(_mc.get('role_meta', 0)) + int(_mc.get('scene_meta', 0))}건</small>")
                                  if _mci else
                                  (f"OK · 장소 라벨 {_mc.get('location_scenes', 0)}/{_mc.get('scenes', 0)}컷 · "
                                   f"배역 age/gender {int(_mc.get('role_meta', 0)) + int(_mc.get('scene_meta', 0))}건"
                                   if _mc else "-"))
    _hs = r.get("hero_style") or {}
    if _hs:
        _hsv = _hs.get("verdict") or "?"
        _hsl = " · ".join(f"{a.get('attempt')}회차 {a.get('verdict')} "
                           f"{','.join(a.get('violations') or [])}".strip()
                           for a in (_hs.get("attempts") or []))
        row("주인공 화풍 게이트", f"<b>{_html_escape(_hsv)}</b> · " + _html_escape(_hsl or _hs.get("note") or "")
                                + (f"<br>시트: {_html_escape(_hs.get('sheet'))}" if _hs.get("sheet") else ""))
    _vq = r.get("visual_qa") or {}
    row("시각 결함 1차 스크리닝", (f"<b>{_html_escape(_vq.get('status') or 'SKIP')}</b>"
                                 f" · 이미지 {_vq.get('checked', 0)}장 · 모델 {_html_escape(_vq.get('model') or '-')}"
                                 f" · {_html_escape(_vq.get('note') or '')}"
                                 + ("<br>" + "<br>".join(
                                     f"[{_html_escape(i.get('type'))}/{_html_escape(i.get('severity'))}] "
                                     f"{_html_escape(i.get('detail'))}" for i in (_vq.get('issues') or [])[:10])
                                    if _vq.get("issues") else "")))
    _tlg = r.get("tts_leak_guard") or []
    if _tlg:
        row("TTS 누수 가드", "<br>".join(
            _html_escape(f"[{x.get('phase')}] {x.get('status')} · {x.get('model')} · "
                         f"{x.get('dur')}s/{x.get('expected_s')}s · {x.get('reason')}")
            for x in _tlg[-6:]))
    _lq = r.get("lipsync_qc") or {}
    if _lq.get("path"):
        row("입 패치(lipsync) QC 시트", f"{_html_escape(_lq.get('path'))} · 타일 {len(_lq.get('tiles') or [])}개"
                                    f" / 입 패치 컷 {_lq.get('total_parts_scenes', 0)}개")
    failed = r.get("failed_scenes") or []
    if failed:
        fl = "".join(f"<li><b>{_html_escape(f.get('id'))}</b> ({_html_escape(f.get('reason'))}) "
                     f"{_html_escape(f.get('expected') or f.get('text') or '')} "
                     f"{'↔ ' + _html_escape(f.get('heard')) if f.get('heard') else ''}</li>" for f in failed[:30])
        row("실패 장면", f"<ul style='margin:0;padding-left:18px'>{fl}</ul>")
    gqa_items = gqa.get("issues") or []
    if gqa_items:
        row("Gemini가 들은 내용", "<br>".join(
            f"{_html_escape(g.get('id'))}: {_html_escape(g.get('heard'))}" for g in gqa_items[:20]))
    return ("<!doctype html><html lang='ko'><head><meta charset='utf-8'>"
            "<title>QC 요약</title><style>"
            "body{font-family:-apple-system,'Noto Sans KR',sans-serif;max-width:900px;margin:24px auto;padding:0 16px}"
            "h1{font-size:22px}table{border-collapse:collapse;width:100%}"
            "th,td{border:1px solid #ddd;padding:8px 10px;text-align:left;vertical-align:top}"
            "th{background:#f5f5f5;width:170px;white-space:nowrap}"
            "</style></head><body><h1>🎬 QC 요약 — " + _html_escape(r.get("title")) + "</h1>"
            "<table>" + "".join(rows) + "</table></body></html>")


def write_qc_reports(out_dir: Path, job: dict, post_rep: Optional[dict] = None,
                     extra: Optional[dict] = None) -> dict:
    """out_dir/qc_report.json + qc_summary.html 를 저장한다(실패해도 렌더는 계속)."""
    try:
        report = build_qc_report(job, out_dir, post_rep, extra)
        (out_dir / "qc_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "qc_summary.html").write_text(
            render_qc_summary_html(report), encoding="utf-8")
        log(f"[qc] 리포트 저장 — qc_report.json · qc_summary.html (verdict={report.get('qc_verdict')})")
        return report
    except Exception as e:  # noqa: BLE001
        log(f"[warn] QC 리포트 저장 실패: {type(e).__name__}: {e}")
        return {}


def postprocess_output(mp4: Path, out_dir: Path, job: dict,
                       outro: Optional[Path] = None, pre_save=None) -> dict:
    """최종 MP4 후처리 — ① 라우드니스 정규화(+Auto-Heal) ①-b 산출물 선저장(pre_save) ② postcheck
    ②-b 아웃트로 ②-c TP 재교정 ③ 검수용 540p(선저장 후 필요 시 갱신) ④ qc_report.json · qc_summary.html.

    2026-12-14 지침서 강제 — postcheck 가 FAIL 이면 완성본으로 내보내지 않고(exit 2).
    v1.15.0 (2026-12-29) — postcheck(LLM/ASR) **이전**에 longform_final·longform_nosub·preview540·
    qc_report 를 먼저 저장한다(마지 피드백: postcheck 정지로 3600초 종료 시 산출물 소실).
    """
    rep: Dict[str, object] = {}
    xgb = is_xgoback_job(job)
    pc_mode, pc_to = _postcheck_opts(job)
    rep["postcheck_mode"] = pc_mode
    rep["llm_timeout_s"] = pc_to
    if job.get("normalize", True) is not False:
        # v1.14.0 — finalize_loudness 통합(측정 1회 → 필요 시 1회 인코드 + 보정 최대 1회 · 동일 명령 반복 없음)
        _fin = finalize_loudness(mp4, job, tag="본편")
        rep["loudness"] = _fin.get("after")
        rep["auto_heal"] = [_fin]
        rep["finalize_loudness"] = _fin
        QCCTX["finalize_loudness"] = _fin
    else:
        log("[audio] 정규화 건너뜀(normalize=false)")

    # ①-b v1.15.0 — postcheck **이전**에 기본 산출물 저장: longform_nosub · preview540 · 예비 qc_report.
    if pre_save is not None:
        try:
            pre_save(rep)
        except Exception as e:  # noqa: BLE001 — 선저장 실패해도 렌더·postcheck 는 계속
            log(f"[pre-save] ⚠ 산출물 선저장 오류: {type(e).__name__}: {e}")

    # ② postcheck — 이 판정이 완성본을 내보낼지 정한다(2026-12-14 · 2026-12-23 강제 확대)
    verdict: Optional[str] = None
    if auto_trim_on(job) or job.get("qc") is True or job.get("skip_qc") is True or xgb:
        verdict = qc_postcheck(mp4, job, out_dir)
        if verdict is None:
            # 검사 도구가 없거나 실행이 터졌다 — 조용히 통과시키지 않는다(2026-12-23)
            verdict = "FAIL"
            log("[qc] ❌ postcheck 판정 불가(longform_qc 없음/오류) — FAIL 로 처리합니다")
        rep["qc_post"] = verdict
    else:
        log("[qc] ⚠ postcheck 미실행(auto_trim/qc 미지정 · 『엑스의 고백』 아님) — 판정 없음")

    # ②-2 v1.13.0 (2026-12-27) TTS 연기 게이트 — 지시문 낭독(누수) 전사 검사 (postcheck ASR 재사용)
    #      전사에 연기 지시문 문구·단어(acting direction · tone · 연기 지시 · 지시문 …)가 섞이면 FAIL(exit 2).
    _act_leak = acting_leak_gate(job, QCCTX.get("postcheck") or {}) if verdict is not None else {
        "gate": "acting_leak", "version": ACTING_GATE_VERSION, "stage": "postcheck",
        "verdict": "SKIP", "hits": [], "styles_checked": 0, "counts": {},
        "note": "postcheck 미실행 — ASR 전사 없음"}
    QCCTX["acting_leak"] = _act_leak
    if _act_leak.get("verdict") == "FAIL":
        for _h in (_act_leak.get("hits") or [])[:30]:
            log(f"[acting-leak] ❌ [{_h.get('id')}] {_h.get('hit')}" + (f" · 지시문 {_h.get('style')!r}" if _h.get("style") else ""))
        log("[longform] ❌ 지시문 낭독(누수) 검사 FAIL — 이 오디오는 최종본으로 내보내지 않습니다(exit 2)")
        verdict = "FAIL"
        rep["qc_post"] = "FAIL"
    elif _act_leak.get("verdict") == "PASS":
        log(f"[acting-leak] ✅ 지시문 낭독 누수 0건 — 지시문 {_act_leak.get('styles_checked', 0)}종 · "
            f"전사 {(_act_leak.get('counts') or {}).get('transcript_chars', 0)}자 대조")
    else:
        log(f"[acting-leak] ⚠ 누수 검사 SKIP — {_act_leak.get('note', '')}")

    # ②-a v1.9.7 시각 결함 Gemini 비전 1차 스크리닝 — lipsync_qc.jpg + 대표 컷 그리드(최대 10컷)
    #      API 장애는 WARN(visual_qa_unavailable) — 조용한 PASS 금지. 명백한 결함도 기본 WARN,
    #      job "strict_visual_qa": true 면 FAIL(완성본 차단).
    if job.get("visual_qa", True) is not False and pc_mode == "skip-llm":
        _vq_skip = {"available": False, "status": "SKIP", "issues": [], "checked": 0, "model": "",
                    "note": "postcheck_mode=skip-llm — 시각 QA LLM 생략"}
        rep["visual_qa"] = _vq_skip
        QCCTX["visual_qa"] = _vq_skip
        log("[vis] postcheck_mode=skip-llm — 시각 결함 Gemini 스크리닝 생략")
    elif job.get("visual_qa", True) is not False:
        _vq_imgs = []
        if (QCCTX.get("lipsync_qc") or {}).get("path"):
            _vq_imgs.append({"path": QCCTX["lipsync_qc"]["path"],
                             "label": "lipsync_qc (mouth patch crops)"})
        if (QCCTX.get("visual_qa_grid") or {}).get("path"):
            _vq_imgs.append({"path": QCCTX["visual_qa_grid"]["path"],
                             "label": "visual_qa_grid (representative cuts)"})
        if _vq_imgs:
            try:
                import longform_qc as _lqc_mod
                if hasattr(_lqc_mod, "visual_qa_gemini"):
                    try:
                        _vq = _lqc_mod.visual_qa_gemini(_vq_imgs, job=job,
                                                        llm_timeout_s=pc_to,
                                                        max_attempts=(2 if pc_mode == "fast" else 6))
                    except TypeError:
                        _vq = _lqc_mod.visual_qa_gemini(_vq_imgs, job=job)
                else:
                    _vq = {"available": False, "status": "WARN", "issues": [], "checked": 0,
                           "model": "", "note": "visual_qa_unavailable: longform_qc 에 visual_qa_gemini 없음"}
            except Exception as _e_vq:  # noqa: BLE001
                _vq = {"available": False, "status": "WARN", "issues": [], "checked": 0, "model": "",
                       "note": f"visual_qa_unavailable: {type(_e_vq).__name__}: {_e_vq}"}
            rep["visual_qa"] = _vq
            QCCTX["visual_qa"] = _vq
            if _vq.get("status") == "FAIL":
                log("[vis] ❌ 시각 결함 Gemini 스크리닝 FAIL — " + str(_vq.get("note", ""))[:240])
                verdict = "FAIL"
                rep["qc_post"] = "FAIL"
            else:
                log(f"[vis] 시각 결함 Gemini 스크리닝 {_vq.get('status')} — {str(_vq.get('note', ''))[:240]}")
        else:
            rep["visual_qa"] = {"available": False, "status": "WARN", "issues": [], "checked": 0,
                                "model": "", "note": "visual_qa_unavailable: 시각 QA 시트 없음"}
            QCCTX["visual_qa"] = rep["visual_qa"]
            log("[vis] ⚠ 시각 QA 시트 없음 — WARN(visual_qa_unavailable)")

    rep["qc_verdict"] = verdict or "SKIP"

    # ②-b 엔딩 아웃트로 (v1.9.3) — postcheck 판정 뒤·540p 검수본 전에 붙인다.
    if verdict == "FAIL":
        if outro is not None:
            log("[outro] postcheck FAIL — 아웃트로를 붙이지 않습니다")
    elif outro is not None:
        appended = bool(append_outro(mp4, Path(outro), out_dir / "_src",
                                     croot=(RC.cache_root(job) if RC is not None else None)))
        rep["outro"] = appended
        if appended and job.get("normalize", True) is not False:
            # ②-c 아웃트로 병합 후 TP/라우드니스가 기준을 벗어나면 고정 게인+alimiter 로 교정
            heal2 = finalize_loudness(mp4, job, tag="아웃트로 병합 후")
            rep.setdefault("auto_heal", []).append(heal2)
            if heal2.get("after"):
                rep["loudness"] = heal2.get("after")

    # ③ 검수용 540p — pre_save 에서 이미 저장했다. 아웃트로가 붙었거나 선저장이 없을 때만 다시 뽑는다.
    _pv_tp = -1.5
    try:
        if job.get("preview540_tp_max") not in (None, ""):
            _pv_tp = float(job.get("preview540_tp_max"))
    except (TypeError, ValueError):
        _pv_tp = -1.5
    _pv_guard = job.get("preview540_tp_guard", True) is not False
    if job.get("preview540", True) is not False:
        if verdict == "FAIL":
            log("[preview] postcheck FAIL — 완성본으로 내보내지 않습니다(선저장 540p 는 남아 있음)")
        elif rep.get("_pre_preview540") and not rep.get("outro"):
            log("[preview] 선저장 540p 유지(아웃트로 없음 — 재인코드 생략)")
        else:
            rep["preview540"] = str(make_preview540(mp4, out_dir, tp_max=_pv_tp, tp_guard=_pv_guard) or "")
    else:
        log("[preview] 540p 검수본 생략(--no-preview)")

    # ④ qc_report.json + 1장 요약 qc_summary.html — FAIL 이어도 반드시 남긴다
    rep["report"] = write_qc_reports(out_dir, job, None, rep)
    return rep


# ──────────────────────────── 유틸 ────────────────────────────
def log(msg: str) -> None:
    # v1.14.0 — 워커 프로세스에서는 stdout 대신 _LOG_SINK 리스트에 모아 반환한다(메인이 장면 순서대로 출력)
    _sink = _LOG_SINK
    if _sink is not None:
        _sink.append(str(msg))
        return
    print(msg, flush=True)


def fetch(url: str, dst: Path, timeout: int = 60) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
        if len(data) < 200:
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        return True
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 받기 실패 {url[:90]} — {type(e).__name__}: {e}")
        return False


def pollinations_url(prompt: str, w: int, h: int, seed: int = 0) -> str:
    """무료·키없음 이미지 생성(Pollinations) — 워터마크가 붙어 폴백으로만 쓴다."""
    q = urllib.parse.quote(prompt.strip()[:600])
    return (f"https://image.pollinations.ai/prompt/{q}"
            f"?width={w}&height={h}&nologo=true&seed={seed}")


def cf_image(prompt: str, dst: Path, timeout: int = 180) -> bool:
    """Cloudflare Workers AI(flux-1-schnell) — 백수탈 잉크 화풍 배경 생성. 키는 태블릿 env 에만 있다.

    무료 한도(하루 10,000 neurons)를 다 쓰면 4006/429 가 오고 다음 날 00:00 UTC 에 풀린다.
    한도 소진이면 재시도하지 않고 바로 실패로 돌려 준다(장면마다 180초씩 기다리지 않게).
    """
    acc = (os.environ.get("CF_ACCOUNT_ID") or "").strip()
    tok = (os.environ.get("CF_API_TOKEN") or "").strip()
    if not acc or not tok:
        return False
    url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    body = json.dumps({"prompt": prompt.strip()[:1800], "steps": 4}).encode()
    try:
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Authorization": f"Bearer {tok}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        b64 = (d.get("result") or {}).get("image") or ""
        if not b64:
            log(f"[warn] CF 이미지 응답에 image 없음: {str(d.get('errors'))[:160]}")
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(base64.b64decode(b64))
        return dst.stat().st_size > 5000
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "ignore")[:400]
        except Exception:
            pass
        if "daily free allocation" in body or "4006" in body:
            log("[image] ⚠ Cloudflare Workers AI 무료 한도(하루 10,000 neurons) 소진 — "
                "내일 09:00(KST) 리셋. 이 장면은 업로드 배경/그라디언트로 대체합니다.")
        else:
            log(f"[warn] CF 이미지 실패: HTTP {e.code} {body[:160]}")
        return False
    except Exception as e:  # noqa: BLE001
        log(f"[warn] CF 이미지 실패: {type(e).__name__}: {e}")
        return False


def resolve_image(spec: str, work: Path, idx: int, w: int, h: int) -> Optional[Path]:
    spec = (spec or "").strip()
    if not spec:
        return None
    if spec.startswith("data:image/"):
        try:
            head, b64 = spec.split(",", 1)
            raw = base64.b64decode(b64)
            ext = "png" if "png" in head else "jpg"
            out = work / f"scene_{idx:02d}.{ext}"
            out.write_bytes(raw)
            return out
        except Exception as e:  # noqa: BLE001
            log(f"[warn] data URL 해석 실패: {e}")
            return None
    if spec.startswith(("ai:", "pollinations:")):
        prompt = webtoon_prompt(spec.split(":", 1)[1])
        out = work / f"scene_{idx:02d}_ai.png"
        if out.exists() and out.stat().st_size > 5000:
            return out
        if cf_image(prompt, out):
            log(f"[image] scene {idx+1} Cloudflare flux")
            return out
        log(f"[image] scene {idx+1} AI 배경 실패 → 어두운 그라디언트로 대체(프롬프트·업로드 배경은 그대로 보존)")
        return None
    if spec.startswith(("http://", "https://")):
        name = re.sub(r"[^A-Za-z0-9._-]", "_", urllib.parse.urlparse(spec).path.split("/")[-1]) or f"img{idx}"
        out = work / f"s{idx:02d}_{name[:60]}"
        if out.exists() and out.stat().st_size > 500:
            return out
        return out if fetch(spec, out) else None
    p = Path(spec).expanduser()
    return p if p.exists() else None


def builtin_frame(name: str) -> Optional[Path]:
    for d in BUILTIN_DIRS:
        p = d / f"{name}.png"
        if p.exists():
            return p
    return None


def hair_overlay(sprite: Image.Image, hair: Image.Image, spec: dict, erase: Optional[Image.Image] = None) -> Image.Image:
    """머리 파츠 PNG(720×760 캔버스)를 캐릭터 스프라이트 위에 정확한 좌표로 얹는다.

    spec 은 **스프라이트 폭 기준 비율**이다(웹 제작실이 실측해 보낸다).
      w   머리 캔버스 폭 / 스프라이트 폭   (720px 캔버스가 905px 그림에서 0.653)
      ax  머리 캔버스 원점 x / 스프라이트 폭
      ay  머리 캔버스 원점 y / 스프라이트 폭  (y 도 폭 기준 — 회전·등방 배율 유지)
      rot 회전(도, 이미지 좌표라 양수가 시계방향)
    캔버스의 점 p 는 스프라이트에서 T + s·R(rot)·p 에 놓인다. 여기서는 그 역변환으로
    스프라이트 크기의 레이어를 만들어 alpha 합성한다 — 회전·축소를 한 번에 하므로
    이중 보간이 없고, 원본 해상도에서 합성한 뒤 엔진이 평소대로 축소한다.
    비율값이라 주인공 그림을 다른 크기로 다시 내보내도 좌표가 따라간다.
    파츠가 없거나 값이 비면 원본 스프라이트를 그대로 돌려준다.
    """
    try:
        wf = float(spec.get("w") or 0)
    except (TypeError, ValueError):
        wf = 0.0
    if wf <= 0 or hair.width <= 0:
        return sprite
    sw = float(sprite.width or 1)
    s = (sw * wf) / float(hair.width)
    try:
        rot = math.radians(float(spec.get("rot") or 0.0))
        tx = sw * float(spec.get("ax") or 0.0)
        ty = sw * float(spec.get("ay") or 0.0)
    except (TypeError, ValueError):
        rot, tx, ty = 0.0, 0.0, 0.0
    ca, sa = math.cos(rot), math.sin(rot)
    inv = (
        ca / s, sa / s, -(ca * tx + sa * ty) / s,
        -sa / s, ca / s, (sa * tx - ca * ty) / s,
    )
    try:
        layer = hair.transform(sprite.size, Image.AFFINE, inv, resample=Image.Resampling.BICUBIC)
        e_layer = erase.transform(sprite.size, Image.AFFINE, inv, resample=Image.Resampling.BICUBIC) if erase is not None else None
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 머리 합성 실패: {e}")
        return sprite
    out = sprite.copy()
    if e_layer is not None:
        out_a = out.getchannel("A")
        e_a = e_layer.getchannel("A")
        out.putalpha(ImageChops.multiply(out_a, ImageChops.invert(e_a)))
    out.alpha_composite(layer)
    return out


def load_hair(spec: dict, work: Path, W: int, H: int) -> Optional[Image.Image]:
    """캐릭터 세트의 hair{src,…} → 머리 파츠 이미지. 없으면 None.

    src 는 https URL · data: · 로컬경로 · `builtin:hair/hair_3_regent` 모두 받는다.
    """
    if not isinstance(spec, dict):
        return None
    src = str(spec.get("src") or "").strip()
    if not src:
        return None
    path: Optional[Path] = None
    if src.startswith("builtin:"):
        path = builtin_frame(src[len("builtin:"):].strip())
    elif src.startswith("data:") or src.startswith(("http://", "https://")):
        path = resolve_image(src, work, 97, W, H)
    else:
        p = Path(src).expanduser()
        path = p if p.exists() else None
    if not path:
        log(f"[warn] 머리 파츠를 찾지 못했습니다: {src[:80]}")
        return None
    try:
        return Image.open(path).convert("RGBA")
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 머리 파츠 열기 실패: {e}")
        return None


# ─────────────────── 공용 캐릭터 프리셋 (2026-12-07 v1.6.0) ───────────────────
def _preset_folder(name: str) -> Optional[Path]:
    """프리셋 이름 → 폴더. 이름에 경로 구분자가 있으면 거부한다(상위 폴더 탈출 방지)."""
    n = str(name or "").strip()
    if not n or "/" in n or "\\" in n or n.startswith("."):
        return None
    for base in (PRESET_DIR, HERE / "presets", HERE.parent / "presets"):
        d = base / n
        if d.is_dir():
            return d
    return None


def preset_names() -> List[str]:
    """사용 가능한 프리셋 이름 목록(정렬)."""
    names: List[str] = []
    seen = set()
    for base in (PRESET_DIR, HERE / "presets", HERE.parent / "presets"):
        try:
            if not base.is_dir():
                continue
            for d in sorted(base.iterdir()):
                if not d.is_dir() or d.name in seen:
                    continue
                has_png = any(d.glob("*.png")) or (d / PRESET_MANIFEST).exists()
                if has_png:
                    seen.add(d.name)
                    names.append(d.name)
        except OSError:
            continue
    return names


def _is_legacy_half_key(key: str) -> bool:
    """B4 — 폐지된 3단 입(half) 프레임 키인가(mouth_half · {표정}_mouth_half)."""
    k = str(key or "").strip().lower()
    return k == "mouth_half" or k.endswith("_mouth_half")


def _cs_has_mouth(cs: dict) -> bool:
    """E1 — 캐릭터 스프라이트셋이 입 리깅(mouth_open)을 갖고 있는가(립싱크=오디오 타이밍 의존)."""
    if not isinstance(cs, dict):
        return False
    if "mouth_open" in (cs.get("rig") or set()):
        return True
    for _er in (cs.get("expr_rig") or {}).values():
        if isinstance(_er, dict) and "mouth_open" in _er:
            return True
    return False


def _restore_scene_lipsync_qc(sdir: Path, scene_index: int, sc: dict) -> dict:
    """B2 — 캐시 히트 장면의 meta.json 에서 blink/mouth QC 행을 복원해 QCCTX 에 되살린다."""
    out = {"restored_blink": 0, "restored_mouth": 0, "blink_closed_frames": [], "mouth_open_frames": []}
    try:
        mp = Path(sdir) / "meta.json"
        if not mp.is_file():
            return out
        mm = json.loads(mp.read_text(encoding="utf-8"))
        if not isinstance(mm, dict):
            return out
        out["blink_closed_frames"] = list(mm.get("blink_closed_frames") or [])
        out["mouth_open_frames"] = list(mm.get("mouth_open_frames") or [])
        lr = mm.get("lipsync_rows") if isinstance(mm.get("lipsync_rows"), dict) else {}
        for k in ("blink_code", "mouth_code"):
            rows = [r for r in (lr.get(k) or []) if isinstance(r, dict)]
            if rows:
                QCCTX.setdefault(k, []).extend(rows)
                out["restored_" + ("blink" if k == "blink_code" else "mouth")] = len(rows)
        if out["restored_blink"] or out["restored_mouth"]:
            QCCTX.setdefault("lipsync_restored", []).append(
                {"scene": str((sc or {}).get("id") or scene_index + 1), "scene_index": scene_index + 1, **out})
    except Exception:  # noqa: BLE001
        pass
    return out


def _auto_frames(folder: Path) -> Dict[str, str]:
    """preset.json 이 없을 때 PNG 이름으로 파츠를 추측한다.

    base.png / rage.png / suit_v4_base_smile.png / suit_v4_rage_mouth_open.png 처럼
    마지막 토큰(_mouth_open·_eyes_closed)은 리깅, 그 앞 이름은 표정 키로 본다.
    B4 — *_mouth_half 파일은 폐지된 3단 잔재라 무시한다.
    """
    files = sorted([p for p in folder.iterdir()
                    if p.is_file() and p.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg")])
    frames: Dict[str, str] = {}
    for p in files:
        stem = p.stem
        low = stem.lower()
        if low == "mouth_half" or low.endswith("_mouth_half"):
            continue
        key = ""
        for rig in ("mouth_open", "eyes_closed"):
            if low == rig or low.endswith("_" + rig):
                key = rig
                break
        if not key:
            if low.endswith("_base_smile") or low.endswith("_base_neutral") or low in ("base", "neutral"):
                key = "base"
            elif low in ("smile", "sad", "surprise"):
                key = low
            else:
                # 마지막 _토막을 표정 이름으로 쓴다 (suit_v4_rage → rage)
                parts = low.split("_")
                key = parts[-1] if parts[-1] not in ("v4", "v3", "transparent") else parts[-2]
        if key and key not in frames:
            frames[key] = p.name
    return frames


def load_preset(name: str) -> Optional[dict]:
    """프리셋 이름 → {label, scale, side, bottom_ratio, frames:{키: 절대경로}}."""
    folder = _preset_folder(name)
    if not folder:
        return None
    data: dict = {}
    man = folder / PRESET_MANIFEST
    if man.exists():
        try:
            data = json.loads(man.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            log(f"[warn] 프리셋 {name} preset.json 읽기 실패: {e}")
            data = {}
    raw_frames = data.get("frames") if isinstance(data.get("frames"), dict) else None
    if not raw_frames:
        raw_frames = _auto_frames(folder)
    frames: Dict[str, str] = {}
    for k, v in raw_frames.items():
        if _is_legacy_half_key(k):
            log(f"[legacy] 프리셋 {name} 의 '{k}' 프레임은 폐지된 3단 입(half) 파일 — 무시합니다(2단 닫힘↔열림 고정 · B4)")
            continue
        s = str(v or "").strip()
        if not s:
            continue
        if s.startswith(("http://", "https://", "data:")):
            frames[str(k)] = s
            continue
        p = Path(s).expanduser()
        if not p.is_absolute():
            p = folder / p
        if p.exists():
            frames[str(k)] = str(p)
    if "base" not in frames and frames:
        # base 가 없으면 첫 이미지를 base 로 — 그래도 그릴 수 있게
        frames["base"] = next(iter(frames.values()))
    if not frames:
        return None
    return {
        "name": str(data.get("name") or folder.name),
        "label": str(data.get("label") or data.get("name") or folder.name),
        "scale": data.get("scale"),
        "side": data.get("side"),
        "bottom_ratio": data.get("bottom_ratio"),
        "x_ratio": data.get("x_ratio"),
        "flip": data.get("flip"),
        "frames": frames,
        "expressions": sorted(k for k in frames if k not in RIG_KEYS),
        "dir": str(folder),
    }


def sfx_path(name: str) -> Optional[Path]:
    """현장 효과음 이름 → 파일(crowd · fry · phone_ring · msg …). 없는 이름이면 None."""
    n = re.sub(r"[^A-Za-z0-9_-]", "", str(name or "")).strip()
    if not n:
        return None
    for d in SFX_DIRS:
        for ext in (".mp3", ".wav", ".m4a", ".ogg"):
            p = d / f"{n}{ext}"
            if p.exists() and p.stat().st_size > 500:
                return p
    return None


def fit_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    iw, ih = img.size
    scale = max(w / iw, h / ih)
    return img.resize((max(1, int(iw * scale + 0.5)), max(1, int(ih * scale + 0.5))), Image.Resampling.BILINEAR)


def kenburns(src: Image.Image, t: float, dur: float, mode: str, w: int, h: int,
             prepared: Optional[Image.Image] = None, cam: Optional[dict] = None) -> Image.Image:
    """cover-fit 후 천천히 줌/팬. 매 프레임 크롭→리사이즈.

    prepared — cover-fit 을 끝낸 기준판. 장면당 한 번만 만들어 넘긴다
    (예전엔 프레임마다 fit_cover 로 배경 전체를 다시 리사이즈해 큰 병목이었다).
    cam — 2026-12-16 v1.8.0 와따씨식 카메라: {mode, from, to, zoom, focus_x, focus_y}.
          없고 mode 도 기존 값이면 예전 계산 경로를 한 글자도 바꾸지 않는다(기존 렌더 동일).
    """
    iw, ih = src.size
    if prepared is not None:
        base = prepared
    else:
        base = fit_cover(src, w, h) if max(w / iw, h / ih) > 0.999 else src
    bw, bh = base.size
    _m = str(mode or "in").strip().lower()
    _wattasi_modes = ("push", "push_in", "pushin", "푸시", "푸시인", "punch", "punch_in", "punchin",
                      "펀치", "펀치인", "hold", "none", "static", "정지",
                      # v1.9.0 카메라 워킹 — cam dict 없이 kenburns 문자열만 줘도 WFX 경로를 탄다
                      "snap", "snapzoom", "스냅", "스냅줌", "shake", "쉐이크", "셰이크", "진동",
                      "whip", "휘프", "whip_left", "whipleft", "whip_right", "whipright",
                      "insert", "인서트", "디테일")
    if WFX is not None and (isinstance(cam, dict) or _m in _wattasi_modes):
        cam_d = cam if isinstance(cam, dict) else {"mode": mode}
        if hasattr(WFX, "camera_view"):
            # 2026-12-18 — 배경과 파츠가 같은 카메라 창을 쓰도록 엔진·파츠 경로 공통 함수로 뺐다.
            _v = WFX.camera_view(t, dur, mode, cam_d, bw, bh, w, h)
            cw, ch, cx, cy = _v["cw"], _v["ch"], _v["cx"], _v["cy"]
        else:
            z, fx, fy = WFX.camera_zoom_focus(t, dur, mode, cam_d if isinstance(cam, dict) else {"mode": mode})
            _cm = str(cam_d.get("mode") or mode or "in").strip().lower()
            if _cm in ("left", "right", "pan"):
                p = 0.0 if dur <= 0 else WFX.clamp(t / dur)
                e = WFX.smoothstep(p)
                fx = e if _cm == "right" else (1.0 - e)
            cw, ch = bw / z, bh / z
            cx = WFX.clamp(fx * bw - cw / 2, 0.0, max(0.0, bw - cw))
            cy = WFX.clamp(fy * bh - ch / 2, 0.0, max(0.0, bh - ch))
        frame = base.crop((cx, cy, cx + cw, cy + ch))
        if frame.size != (w, h):
            frame = frame.resize((w, h), Image.Resampling.BILINEAR)
        return frame

    p = 0.0 if dur <= 0 else min(1.0, max(0.0, t / dur))
    ease = p * p * (3 - 2 * p)  # smoothstep — 시작/끝이 부드럽다

    zmax = 1.085
    if mode == "out":
        z = zmax - (zmax - 1.0) * ease
    elif mode == "left" or mode == "right":
        z = 1.05
    else:
        z = 1.0 + (zmax - 1.0) * ease
    cw, ch = bw / z, bh / z

    # 팬: 가로로 남는 여백을 이동
    span_x, span_y = bw - cw, bh - ch
    if mode == "left":
        cx = span_x * (1.0 - ease)
    elif mode == "right":
        cx = span_x * ease
    else:
        cx = span_x / 2
    cy = span_y / 2
    frame = base.crop((cx, cy, cx + cw, cy + ch))
    if frame.size != (w, h):
        frame = frame.resize((w, h), Image.Resampling.BILINEAR)
    return frame


def fit_cover_prepared(src: Image.Image, w: int, h: int) -> Optional[Image.Image]:
    """kenburns 가 쓸 기준판 — 원본이 충분히 클 때만 미리 cover-fit 해 둔다(아니면 None).

    kenburns 안의 조건(max(w/iw, h/ih) > 0.999)과 동일하게 맞춰 출력 픽셀이 바뀌지 않는다.
    """
    iw, ih = src.size
    if max(w / iw, h / ih) > 0.999:
        return fit_cover(src, w, h)
    return None


def _part_frames_at_cam(part: dict, t: float, kw: float, kh: float, cx: float, cy: float,
                        sx: float = 1.0, sy: float = 1.0,
                        W: Optional[int] = None, H: Optional[int] = None,
                        edge_round: bool = False):
    """파츠 카메라 추종 호출 — 새 wattasi_fx(sx·sy·W·H·edge_round)와 옛 모듈을 모두 받는다."""
    try:
        return WFX.part_frames_at_cam(part, t, kw, kh, cx, cy, sx=sx, sy=sy, W=W, H=H,
                                       edge_round=edge_round)
    except TypeError:
        try:
            return WFX.part_frames_at_cam(part, t, kw, kh, cx, cy, sx=sx, sy=sy, W=W, H=H)
        except TypeError:
            return WFX.part_frames_at_cam(part, t, kw, kh, cx, cy)


def rms_curve(wav_path: Path, fps: int) -> List[float]:
    """16bit PCM WAV → 프레임별 0..1 음량(말소리 게이트 포함)."""
    try:
        with wave.open(str(wav_path), "rb") as wf:
            nch, width, rate, n = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
            raw = wf.readframes(n)
    except Exception as e:  # noqa: BLE001
        log(f"[warn] RMS 실패 {wav_path.name}: {e}")
        return []
    if width != 2:
        return []
    samples = array.array("h")
    samples.frombytes(raw[: (len(raw) // 2) * 2])
    if nch > 1:
        samples = array.array("h", samples[::nch])
    per = max(1, int(rate / fps))
    out: List[float] = []
    peak = 1.0
    for i in range(0, len(samples) - per, per):
        block = samples[i:i + per]
        s = 0
        for v in block:
            s += v * v
        rms = math.sqrt(s / len(block)) / 32768.0
        out.append(rms)
    if out:
        peak = max(peak, max(out))
        out = [min(1.0, (v / peak) ** 0.75) for v in out]
    return out


def mouth_state(rms: float, prev: str, hold: int) -> Tuple[str, int]:
    """2026-12-30 태희님 확정 — 2단(닫힘<->열림)만. half 상태 없음."""
    if hold > 0:
        return prev, hold - 1
    if rms > 0.30:
        return "open", 2
    return "closed", 0


def blink_times(dur: float, rng: random.Random) -> List[Tuple[float, float]]:
    out, t = [], rng.uniform(1.2, 2.8)
    while t < dur:
        out.append((t, t + 0.12))
        if rng.random() < 0.22 and t + 0.34 < dur:
            out.append((t + 0.20, t + 0.32))
            t += 0.36
        t += rng.uniform(2.6, 5.2)
    return out


def split_lines(text: str, font: ImageFont.FreeTypeFont, max_w: int, max_lines: int = 2) -> List[str]:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    words, lines, cur = text.split(" "), [], ""
    for word in words:
        test = (cur + " " + word).strip()
        if font.getlength(test) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:  # 넘치면 글자 단위로 다시 나눈다
        lines, cur = [], ""
        for ch in text:
            if font.getlength(cur + ch) <= max_w:
                cur += ch
            else:
                lines.append(cur)
                cur = ch
        if cur:
            lines.append(cur)
    return lines[:max_lines] if len(lines) <= max_lines else lines


UNIT_WORDS = ("원", "만", "억", "천", "년", "월", "일", "개", "명", "시", "분", "초", "번", "%", "개월", "시간")
_UNIT_RE = re.compile(r"^(원|만|억|천|년|월|일|개|명|시|분|초|번|개월|시간)(만|도|씩|째|짜리)?$|^%$")


def _balanced_cut(p: str, max_chars: int) -> int:
    """긴 한 줄을 띄어쓰기에서 자른다 — 두 줄이면 가운데, 아니면 32자 근처.

    "2,200만 | 원만" 처럼 숫자와 단위 사이가 갈라지지 않게 그런 띄어쓰기는 피한다.
    (2026-12-04: 예전엔 32자에서 그대로 잘라 "않았다." 같은 꼬리 조각이 남았다)
    """
    target = len(p) // 2 if len(p) <= max_chars * 2 else max_chars
    cands = [i for i, ch in enumerate(p) if ch == " " and 6 <= i <= max_chars]
    if not cands:
        return max_chars
    good = []
    for i in cands:
        nxt = p[i + 1:].split(" ", 1)[0]
        if _UNIT_RE.match(nxt):
            continue
        good.append(i)
    pool = good or cands
    return min(pool, key=lambda i: abs(i - target))


def _sub_cues_of(sc: dict) -> List[str]:
    """장면의 순차 1줄 자막 큐 — `sub_cues: ["앞부분", "뒷부분"]` (2026-12-22 · EP15 v2).

    있으면 밑줄 자막도 장면 안에서 큐들을 순차 표시한다(동시 2줄로 쌓지 않음).
    항목 수가 2개 미만이면 빈 목록을 돌려 text 1덩어리 기본 동작을 그대로 쓴다.
    """
    raw = sc.get("sub_cues") if isinstance(sc, dict) else None
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    out = [re.sub(r"\s+", " ", str(c)).strip() for c in raw if str(c).strip()]
    return out if len(out) >= 2 else []


def sub_chunks(text: str, max_chars: int = 32) -> List[str]:
    """장면 대사를 자막 조각으로 — 문장/쉼표 우선, 너무 길면 띄어쓰기에서 균등하게."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    parts = re.split(r"(?<=[.!?。？！])\s+|(?<=,)\s+", text)
    out: List[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        while len(p) > max_chars:
            cut = _balanced_cut(p, max_chars)
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            out.append(p)
    return out or [text]


# 자막 안 숫자 강조색 — 지침서 ④ 확정 노랑 #FFD400 (2026-12-14 이전 (255,224,51) → #FFD400 로 교정)
SUB_NUM_COLOR = (tuple(_NUMHL.SUB_NUM_YELLOW[:3]) + (255,)) if _NUMHL else (255, 212, 0, 255)
# 자막 스타일 — box(기본·검은 라운드 박스) | band(3편 『엑스의 고백』 버건디 띠)
SUB_STYLE = "box"
SUB_BAND_RGB = (130, 62, 74)   # 톤 다운 버건디 RGB(130,62,74)
SUB_UL_DIALOG = (74, 62, 88)     # 대사 컷 밑줄 띠(톤 다운 먹보라)
_SUB_UNIT_CHARS = ("억", "만", "천", "원", "년", "개월", "월", "일", "시간", "분", "초", "마리",
                   "평", "미터", "킬로그램", "퍼센트", "대", "곳", "개", "명", "페이지", "조",
                   "째", "짜리", "%")
# 숫자 + 바로 붙은 쉼표·소수점·물결·단위까지 한 토큰으로
_SUB_NUM_RE = re.compile(
    r"\d[\d,.]*(?:\s*~\s*\d[\d,.]*)?"
    r"(?:" + "|".join(sorted(_SUB_UNIT_CHARS, key=len, reverse=True)) + r")*"
)
# '8,200만 원' 처럼 억/만/천 뒤에 띄어 쓴 단위도 같은 토큰으로 묶는다
_SUB_UNIT_WORD_RE = re.compile(
    r"^\s(원|명|마리|개|곳|평|미터|킬로그램|퍼센트|시간|분|초|년|개월|가지)"
    r"(짜리|어치|까지|부터|이나|정도|만큼)?")


def sub_segments(line: str) -> List[Tuple[str, bool]]:
    """자막 한 줄 → (글자, 숫자인가) 조각 목록. 숫자·금액·수치 단위·한글 수사만 True.

    2026-12-14 — guide_numhl 이 있으면 그 규칙(한글 수 표현 포함)을 그대로 쓴다.
    """
    if _NUMHL is not None:
        try:
            return _NUMHL.segments(line)
        except Exception as e:  # noqa: BLE001
            log(f"[warn] 숫자 토큰 계산 실패 — 기존 규칙으로: {e}")
    out: List[Tuple[str, bool]] = []
    pos = 0
    for m in _SUB_NUM_RE.finditer(line):
        if m.start() > pos:
            out.append((line[pos:m.start()], False))
        tok, end = m.group(0), m.end()
        if tok[-1] in "억만천":                      # 8,200만 + " 원"
            mw = _SUB_UNIT_WORD_RE.match(line[end:])
            if mw:
                tok = tok + line[end:end + mw.end()]
                end += mw.end()
        out.append((tok, True))
        pos = end
    if pos < len(line):
        out.append((line[pos:], False))
    return [(t, n) for t, n in out if t]


_FONT_CACHE: Dict[Tuple[str, int], ImageFont.FreeTypeFont] = {}


def _font(path: Path, size: int):
    """폰트 객체 캐시 — 프레임마다 ImageFont.truetype 로 폰트를 새로 여는 비용을 없앤다."""
    key = (str(path), int(size))
    f = _FONT_CACHE.get(key)
    if f is None:
        try:
            f = ImageFont.truetype(str(path), int(size))
        except Exception:  # noqa: BLE001
            f = ImageFont.load_default()
        _FONT_CACHE[key] = f
    return f


def composite_region(canvas: Image.Image, layer: Image.Image, pos: Tuple[int, int]) -> Image.Image:
    """RGBA 판을 캔버스의 그 영역에만 합성한다.

    예전엔 프레임마다 `canvas.convert("RGBA")` 로 화면 전체(1080p = 8MB)를 복사·합성했다.
    합성 결과는 같고 비용만 바뀐 영역 크기로 줄인다.
    """
    x0, y0 = int(pos[0]), int(pos[1])
    lw, lh = layer.size
    cx0, cy0 = max(0, x0), max(0, y0)
    cx1, cy1 = min(canvas.width, x0 + lw), min(canvas.height, y0 + lh)
    if cx1 <= cx0 or cy1 <= cy0:
        return canvas
    if (cx0, cy0, cx1, cy1) != (x0, y0, x0 + lw, y0 + lh):
        layer = layer.crop((cx0 - x0, cy0 - y0, cx1 - x0, cy1 - y0))
    region = canvas.crop((cx0, cy0, cx1, cy1)).convert("RGBA")
    region.alpha_composite(layer)
    canvas.paste(region.convert("RGB"), (cx0, cy0))
    return canvas


_SUB_STYLE_ALIAS = {
    "": "box", "box": "box", "band": "band", "underline": "underline",
    "밑줄": "underline", "밑줄자막": "underline", "밑줄_자막": "underline",
    "underlinesubtitle": "underline", "underline자막": "underline",
}


def norm_sub_style(raw) -> str:
    """자막 스타일 이름을 box/band/underline 으로 정리한다(한글·별칭 허용)."""
    key = str(raw or "").strip().lower().replace(" ", "").replace("-", "")
    return _SUB_STYLE_ALIAS.get(key, "box")


_UL_FONT_SET: Optional[str] = None


def _underline_mod():
    """밑줄 자막 모듈(underline_subtitles.py)을 늦게 불러온다 — 없으면 None."""
    try:
        import underline_subtitles as UL  # type: ignore
        return UL
    except Exception as e:  # noqa: BLE001
        log(f"[warn] underline_subtitles 모듈을 불러오지 못했습니다: {e}")
        return None


def _ul_set_font(UL, font_path: Path) -> None:
    """밑줄 모듈이 쓸 굵은 폰트를 정한다 — Pretendard-Black 이 있으면 그것, 없으면 현재 폰트."""
    global _UL_FONT_SET
    black = FONT_DIR / "Pretendard-Black.otf"
    pick = black if black.exists() else Path(font_path)
    key = str(pick)
    if _UL_FONT_SET != key:
        UL._font_path = key          # noqa: SLF001 — 모듈에 setter 가 없다
        UL._fonts.clear()            # noqa: SLF001
        _UL_FONT_SET = key


def _role_caption_style(role, theme, speaker, speaker_color, overrides):
    """역할별 밑줄 자막 색 (2026-12-16 v1.8.0) — None 이면 예전 그대로(흰 글자 + 화자/기본 띠).

    narration → 글자·밑줄 하늘색 #A1DEF9 / dialogue → 흰 글자 + 화자 색 밑줄·칩 /
    ending → 노랑 #F8E762. 색 값은 job["caption_roles"] 로 덮어쓴다.
    """
    if not role or not theme or WFX is None:
        return None
    conf = theme.get(role) or {}
    text_rgb = WFX.hex_rgb(conf.get("text") or "#FFFFFF")
    chip = bool(conf.get("chip", role == "dialogue"))
    band_raw = conf.get("band")
    accent = None
    if role == "dialogue" and band_raw in (None, "", "speaker"):
        if speaker:
            UL = _underline_mod()
            if UL is not None:
                try:
                    accent = UL.assign_colors([speaker], overrides).get(speaker)
                except Exception:  # noqa: BLE001
                    accent = None
        if accent is None and speaker_color:
            accent = tuple(speaker_color)
        if accent is None:
            accent = text_rgb
        band_rgb = accent
    else:
        band_rgb = WFX.hex_rgb(band_raw) if band_raw not in (None, "", "speaker") else text_rgb
        accent = band_rgb
    num_raw = conf.get("num")
    if num_raw:
        num_rgb = WFX.hex_rgb(num_raw)
    elif role == "ending":
        num_rgb = text_rgb
    else:
        num_rgb = (255, 212, 0)     # 기본 숫자 강조 #FFD400
    return {"text": text_rgb, "band": band_rgb, "num": num_rgb, "accent": accent,
            "chip": chip, "band_alpha": conf.get("band_alpha")}


def underline_subtitle_layer(text: str, font_path: Path, w: int, h: int,
                             speaker: str = "", speaker_color=None, sub_scale: float = 1.0,
                             role=None, theme=None, spk_overrides=None):
    """밑줄 자막 — underline_subtitles.build_block(각진 파스텔 형광펜 띠 + 화자 태그).

    롱폼은 16:9 라 글자 크기만 화면 높이에 맞추고, 두 줄이 되면 줄마다 블록을 쌓는다.
    화자 태그는 첫 줄 위에만 붙는다. 모듈이 없으면 반투명 박스로 안전하게 대체한다.
    role(2026-12-16) 이 있으면 글자·밑줄 색만 역할별로 분기한다(모양은 그대로 밑줄 자막).
    """
    UL = _underline_mod()
    if UL is None:
        return None
    _ul_set_font(UL, font_path)
    px = max(24, int(h * 0.062 * (sub_scale or 1.0)))
    max_w = int(w * 0.78)
    rstyle = _role_caption_style(role, theme, speaker, speaker_color, spk_overrides)
    try:
        fnt = UL.font(px)
        # 2026-12-23 v1.9.6 자막 규칙 — 동시 2줄 스택 금지.
        #   폭을 넘는 문장은 상위(장면 루프·base_mode)에서 실제 폰트 폭 기준 1줄 cue 로
        #   자동 분할해 순차 표시한다. 여기서는 한 번에 한 줄만 그린다
        #   (한 단어가 아주 길면 build_block 이 글자를 줄여 max_w 안에 맞춘다).
        _one = re.sub(r"\s+", " ", (text or "").strip())
        lines = [_one] if _one else []
        if not lines:
            return None
        accent = None
        if rstyle:
            accent = rstyle["accent"]
        elif speaker_color:
            accent = tuple(speaker_color)
        elif speaker:
            accent = UL.assign_colors([speaker]).get(speaker)
        blocks = []
        for i, line in enumerate(lines):
            if rstyle:
                blk = UL.build_block(line, speaker if (i == 0 and rstyle["chip"]) else None, accent,
                                     max_w, px, max(18, int(px * 0.62)),
                                     text_color=rstyle["text"], num_color=rstyle["num"],
                                     band_color=rstyle["band"], band_alpha=rstyle.get("band_alpha"))
            else:
                blk = UL.build_block(line, speaker if i == 0 else None, accent,
                                     max_w, px, max(18, int(px * 0.62)))
            blocks.append(blk)
        gap = max(2, int(px * 0.10))
        bw = max(b.width for b in blocks)
        bh = sum(b.height for b in blocks) + gap * (len(blocks) - 1)
        layer = Image.new("RGBA", (max(1, bw), max(1, bh)), (0, 0, 0, 0))
        y = 0
        for b in blocks:
            layer.alpha_composite(b, ((bw - b.width) // 2, y))
            y += b.height + gap
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 밑줄 자막 그리기 실패 → 박스 자막으로 대체: {e}")
        return None
    x0 = (w - layer.width) // 2
    y0 = h - layer.height - int(h * 0.050)
    return layer, x0, y0


def subtitle_layer(text: str, font_path: Path, w: int, h: int,
                   speaker: str = "", speaker_color=None, sub_scale: float = 1.0,
                   hl_numbers: bool = False, style: Optional[str] = None,
                   role=None, theme=None, spk_overrides=None):
    """자막 한 덩어리를 작은 RGBA 판으로 그린다 → (layer, x0, y0).

    덩어리(자막 문구)는 장면 안에서 몇 초씩 그대로이므로, 프레임마다 글자를 다시 그리지 않고
    **문구가 바뀔 때 한 번만** 그려 두고 프레임에서는 합성만 한다(상태 변화 시점만 그리기).
    """
    if not text.strip():
        return None
    style_key = norm_sub_style(style if style is not None else SUB_STYLE)
    if style_key == "underline":
        return underline_subtitle_layer(text, font_path, w, h, speaker, speaker_color, sub_scale,
                                        role=role, theme=theme, spk_overrides=spk_overrides)
    fs = max(10, int(h * 0.046 * (sub_scale or 1.0)))
    band = style_key == "band"
    label_rgb = tuple(speaker_color) if speaker_color else (58, 96, 170)
    font = _font(font_path, fs)
    sfont = _font(font_path, int(fs * 0.62))
    max_w = int(w * 0.80)
    lines = split_lines(text, font, max_w)
    if not lines:
        return None
    lh = int(fs * 1.28)
    if band:
        pad_x, pad_y = int(fs * 0.30), int(fs * 0.34)
    else:
        pad_x, pad_y = int(fs * 0.85), int(fs * 0.48)
    label_w = 0
    if speaker:
        label_w = int(sfont.getlength(speaker) + fs * 0.8)
    box_w = max(int(max(font.getlength(l) for l in lines)) + pad_x * 2 + label_w, int(w * 0.22))
    box_h = lh * len(lines) + pad_y * 2
    x0 = (w - box_w) // 2
    y0 = h - box_h - int(h * 0.055)

    layer = Image.new("RGBA", (max(1, box_w), max(1, box_h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    if not band:
        d.rounded_rectangle([0, 0, box_w, box_h], radius=int(fs * 0.34),
                            fill=(12, 12, 14, 214))
    tx = pad_x + label_w
    ty = pad_y
    if speaker:
        d.rounded_rectangle([int(fs * 0.28), ty + int(fs * 0.16),
                             int(fs * 0.28) + label_w - int(fs * 0.3), ty + lh - int(fs * 0.28)],
                            radius=int(fs * 0.18), fill=label_rgb + (235,))
        d.text((int(fs * 0.42), ty + int(fs * 0.20)), speaker, font=sfont, fill=(255, 255, 255, 240))
    if band:
        bar_rgb = label_rgb if speaker else SUB_BAND_RGB
        for i, line in enumerate(lines):
            lw = font.getlength(line)
            d.rectangle([tx - int(fs * 0.24), ty + i * lh + int(lh * 0.62),
                         tx + lw + int(fs * 0.24), ty + i * lh + int(lh * 0.96)],
                        fill=tuple(bar_rgb) + (230,))
    for i, line in enumerate(lines):
        if not hl_numbers:
            d.text((tx, ty + i * lh), line, font=font, fill=(255, 255, 255, 250),
                   stroke_width=int(fs * 0.10) if band else 0,
                   stroke_fill=(6, 6, 8, 250) if band else None)
            continue
        # 숫자 토큰만 노란색 — 조각 폭을 계산해 이어 붙여 그린다(간격 어긋남 방지)
        cx = tx
        for seg, is_num in sub_segments(line):
            d.text((cx, ty + i * lh), seg, font=font,
                   fill=SUB_NUM_COLOR if is_num else (255, 255, 255, 250),
                   stroke_width=int(fs * 0.10) if band else 0,
                   stroke_fill=(6, 6, 8, 250) if band else None)
            cx += font.getlength(seg)
    return layer, x0, y0


def draw_subtitle(canvas: Image.Image, text: str, font_path: Path, w: int, h: int,
                  speaker: str = "", speaker_color=None, sub_scale: float = 1.0,
                  hl_numbers: bool = False, style: Optional[str] = None) -> Image.Image:
    """자막 한 장을 캔버스에 올린다(내부는 subtree 레이어 → 영역 합성)."""
    lay = subtitle_layer(text, font_path, w, h, speaker, speaker_color, sub_scale, hl_numbers, style)
    if not lay:
        return canvas
    return composite_region(canvas, lay[0], (lay[1], lay[2]))


CARD_TONES = {
    "green": ((96, 226, 143), (128, 246, 164)),
    "red": ((226, 62, 62), (242, 96, 92)),
    "orange": ((232, 138, 52), (246, 168, 72)),
    "blue": ((86, 150, 232), (128, 186, 246)),
}
CARD_YELLOW = (250, 214, 92)
CARD_RED_HL = (244, 108, 104)


def _card_tokens(line: str):
    """카드 한 줄을 (글자, 색) 조각으로 나눈다. **노랑** / __빨강__ 표기 지원."""
    out, buf, i = [], "", 0
    mode = None
    while i < len(line):
        if line.startswith("**", i) or line.startswith("__", i):
            if buf:
                out.append((buf, {"y": CARD_YELLOW, "r": CARD_RED_HL}.get(mode)))
                buf = ""
            mode = None if mode else ("y" if line[i] == "*" else "r")
            i += 2
            continue
        buf += line[i]
        i += 1
    if buf:
        out.append((buf, {"y": CARD_YELLOW, "r": CARD_RED_HL}.get(mode)))
    return out


def draw_card(canvas: Image.Image, card: dict, font_path: Path, w: int, h: int, t: float) -> Image.Image:
    """좌/우 상단 정보 카드 — 백수탈 롱폼 스타일.

    card = {pos:"left"|"right", tone:"green"|"red"|"orange", title:"...", big:"...",
            big_cycle:["44%","47%",...], lines:["...", "**노랑강조**"], t:"0.8"(등장시각)}
    """
    lay = card_layer(card, font_path, w, h, t)
    if not lay:
        return canvas
    return composite_region(canvas, lay[0], (lay[1], lay[2]))


_CARD_CACHE: Dict[tuple, tuple] = {}


def card_layer(card: dict, font_path: Path, w: int, h: int, t: float):
    """정보 카드를 작은 RGBA 판으로 → (layer, x0, y0).

    카드는 등장 0.35초 페이드와 숫자 순환(0.45초)만 프레임마다 달라지므로,
    같은 상태(내용·순환값·불투명도)의 판은 한 번만 그려 재사용한다.
    """
    if not card:
        return None
    tone = CARD_TONES.get(str(card.get("tone") or "green").lower())
    border, accent = tone if tone else CARD_TONES["green"]
    start = float(card.get("t") or 0.0)
    if t < start:
        return None
    alpha = max(0.0, min(1.0, (t - start) / 0.35))

    title = str(card.get("title") or "")
    big = str(card.get("big") or "")
    cycle = card.get("big_cycle") or []
    cidx = int(t / 0.45) % len(cycle) if cycle else -1
    if cycle:
        big = str(cycle[cidx])
    lines = [str(x) for x in (card.get("lines") or []) if str(x).strip()]

    ckey = (_hash_obj(card), cidx, int(alpha * 100))
    hit = _CARD_CACHE.get(ckey)
    if hit is not None:
        return hit
    if len(_CARD_CACHE) > 400:
        _CARD_CACHE.clear()

    f_title = _font(font_path, max(8, int(h * 0.0315)))
    f_big = _font(font_path, max(8, int(h * 0.045)))
    f_line = _font(font_path, max(8, int(h * 0.0215)))

    def line_w(s: str, f) -> int:
        return int(sum(f.getlength(seg) for seg, _ in _card_tokens(s)))

    pad_x, pad_y = int(w * 0.019), int(h * 0.024)
    gap = int(h * 0.008)
    widths = [line_w(x, f_line) for x in lines]
    inner_w = max([line_w(title, f_title), line_w(big, f_big)] + widths) if (title or big) else 0
    box_w = min(int(inner_w + pad_x * 2), int(w * 0.50))
    row_h = int(h * 0.0205 * 1.5)
    box_h = pad_y * 2 + (int(h * 0.0295 * 1.25) if title else 0) + (int(h * 0.040 * 1.3) if big else 0) \
        + row_h * len(lines) + gap * (1 if (title and big) else 0)
    y0 = int(h * 0.036)
    x0 = int(w * 0.035) if str(card.get("pos") or "left") != "right" else int(w - box_w - w * 0.035)

    layer = Image.new("RGBA", (max(1, box_w), max(1, box_h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    a = int(235 * alpha)
    d.rounded_rectangle([0, 0, box_w, box_h], radius=int(h * 0.011),
                        fill=(10, 11, 13, a), outline=border + (a,), width=max(2, int(h * 0.0028)))
    cy = pad_y
    if title:
        d.text((pad_x, cy), title, font=f_title, fill=accent + (a,))
        cy += int(h * 0.0295 * 1.25)
        if big:
            cy += gap
    if big:
        d.text((pad_x, cy), big, font=f_big, fill=accent + (a,))
        cy += int(h * 0.040 * 1.3)
    for s in lines:
        cx = pad_x
        for seg, col in _card_tokens(s):
            fill = (col or (238, 240, 244)) + (a,)
            d.text((cx, cy + int(h * 0.004)), seg, font=f_line, fill=fill)
            cx += int(f_line.getlength(seg))
        cy += row_h
    out = (layer, x0, y0)
    _CARD_CACHE[ckey] = out
    return out


def paste_char(bg: Image.Image, sprite: Image.Image, anchor: Tuple[int, int],
               bounce: float, tilt: float) -> Image.Image:
    """바닥 중앙을 고정한 채 살짝 회전·바운스시켜 얹는다."""
    ang = round(tilt * 2) / 2.0
    if abs(ang) > 0.01:
        rot = sprite_cache_rotate(sprite, ang)
    else:
        rot = sprite
    rw, rh = rot.size
    rad = math.radians(ang)
    dx = -(sprite.height / 2.0) * math.sin(rad)
    dy = (sprite.height / 2.0) * math.cos(rad)
    left = int(round(anchor[0] - (rw / 2.0 + dx)))
    top = int(round(anchor[1] + bounce - (rh / 2.0 + dy)))
    # 프레임은 매번 새로 만들어지므로(kenburns 결과) 전체 복사 없이 제자리에 붙인다.
    bg.paste(rot, (left, top), rot)
    return bg


# ──────────────────── 장면 위 오버레이 (2026-12-07 v1.6.0) ────────────────────
#   배경은 그대로 두고 위에 유튜브 화면·TV 광고·메모장 계산표 같은 작은 화면을 얹는다.
#   PNG/JPG 는 한 번만 준비해 매 프레임 붙이고, MP4 는 장면 fps 로 디코드해 무한 반복한다.
OVERLAY_POS = {
    "top_left": ("left", "top"), "top_right": ("right", "top"), "top_center": ("center", "top"),
    "center": ("center", "middle"),
    "bottom_left": ("left", "bottom"), "bottom_right": ("right", "bottom"),
    "bottom_center": ("center", "bottom"),
}
VIDEO_EXT = (".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi")


def overlay_specs(sc: dict) -> List[dict]:
    """장면의 overlay/overlays 를 항상 리스트로 — 한 개든 여러 개든 같은 길로 다린다."""
    out: List[dict] = []
    raw = sc.get("overlay")
    if isinstance(raw, dict):
        out.append(raw)
    elif isinstance(raw, list):
        out.extend(x for x in raw if isinstance(x, dict))
    extra = sc.get("overlays")
    if isinstance(extra, dict):
        out.append(extra)
    elif isinstance(extra, list):
        out.extend(x for x in extra if isinstance(x, dict))
    return out


def _hex_rgb(v, default=(255, 255, 255)) -> Tuple[int, int, int]:
    s = str(v or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) == 6:
        try:
            return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
        except ValueError:
            pass
    return default


def _overlay_box(spec: dict, iw: int, ih: int, W: int, H: int) -> Tuple[int, int, int, int]:
    """오버레이 목표 사각형 (x, y, w, h) — pos 프리셋 또는 x_ratio/y_ratio 직접 지정.

    v1.11.0 (2026-12-26) — `w_ratio`·`h_ratio` 를 **동시에** 지정해도 죽지 않도록 분기를
    명시적으로 나눴다(예전엔 h_ratio 만 있는 경로에서 w, w_ratio 만 있는 경로에서 h 가
    할당되지 않아 UnboundLocalError — 서버가 w_ratio 기본 0.32 를 채워 함께 오면 바로 터졌다).
      · 둘 다 있음 → w = W*w_ratio, h = H*h_ratio (지정한 그대로 — 비율 무시)
      · w_ratio 만 → w = W*w_ratio, h = w * ih/iw (이미지 비율 유지)
      · h_ratio 만 → h = H*h_ratio, w = h * iw/ih (이미지 비율 유지)
      · 둘 다 없음 → w = W*0.32, h = w * ih/iw (기본)
    """
    margin = max(0.0, min(0.25, float(spec.get("margin") if spec.get("margin") is not None else 0.03)))
    mx, my = int(W * margin), int(H * margin)
    has_w = spec.get("w_ratio") not in (None, "")
    has_h = spec.get("h_ratio") not in (None, "")
    if has_w and has_h:
        w = max(16, int(W * float(spec["w_ratio"])))
        h = max(16, int(H * float(spec["h_ratio"])))
    elif has_w:
        w = max(16, int(W * float(spec["w_ratio"])))
        h = max(16, int(w * ih / max(1, iw)))
    elif has_h:
        h = max(16, int(H * float(spec["h_ratio"])))
        w = max(16, int(h * iw / max(1, ih)))
    else:
        w = max(16, int(W * 0.32))
        h = max(16, int(w * ih / max(1, iw)))
    w, h = min(w, W), min(h, H)
    pos = str(spec.get("pos") or spec.get("position") or "top_right").strip().lower()
    hx, hy = OVERLAY_POS.get(pos, ("right", "top"))
    if spec.get("x_ratio") not in (None, ""):
        x = int(W * float(spec.get("x_ratio")))
    elif hx == "left":
        x = mx
    elif hx == "center":
        x = (W - w) // 2
    else:
        x = W - w - mx
    if spec.get("y_ratio") not in (None, ""):
        y = int(H * float(spec.get("y_ratio")))
    elif hy == "top":
        y = my
    elif hy == "middle":
        y = (H - h) // 2
    else:
        y = H - h - my
    x = max(0, min(x, W - w))
    y = max(0, min(y, H - h))
    return x, y, w, h


def _rounded_mask(w: int, h: int, radius: int) -> Image.Image:
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    if radius > 0:
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=255)
    else:
        d.rectangle([0, 0, w - 1, h - 1], fill=255)
    return m


def _fit_overlay(img: Image.Image, w: int, h: int, fit: str) -> Image.Image:
    if fit == "cover":
        return fit_cover(img, w, h)
    k = min(w / max(1, img.width), h / max(1, img.height))
    nw, nh = max(1, int(img.width * k)), max(1, int(img.height * k))
    r = img.resize((nw, nh), Image.Resampling.LANCZOS)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(r.convert("RGBA"), ((w - nw) // 2, (h - nh) // 2))
    return out


def prepare_overlay(spec: dict, work: Path, idx: int, W: int, H: int, fps: int):
    """오버레이 한 개를 준비한다 — 이미지면 완성판, 영상이면 프레임 리더를 돌려준다."""
    src = str(spec.get("src") or spec.get("image") or spec.get("video") or spec.get("path") or "").strip()
    if not src:
        return None
    path = resolve_image(src, work, 300 + idx, W, H)
    if not path or not Path(path).exists():
        log(f"[warn] 오버레이 파일을 찾지 못했습니다: {src[:80]}")
        return None
    is_video = Path(path).suffix.lower() in VIDEO_EXT or str(spec.get("type") or "").lower() == "video"
    fit = str(spec.get("fit") or "contain").lower()
    radius = max(0, int(spec.get("radius") if spec.get("radius") is not None else int(H * 0.012)))
    border = max(0, int(spec.get("border") if spec.get("border") is not None else 2))
    border_rgb = _hex_rgb(spec.get("border_color"), (255, 255, 255))
    shadow = spec.get("shadow", True) is not False
    pad = max(6, int(H * 0.012)) if shadow else 0
    if is_video:
        iw, ih = W, H
        try:
            r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                "-show_entries", "stream=width,height", "-of", "csv:p=0",
                                str(path)], capture_output=True, text=True, timeout=30)
            vals = r.stdout.strip().split(",")
            if len(vals) >= 2 and vals[0].isdigit() and vals[1].isdigit():
                iw, ih = int(vals[0]), int(vals[1])
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            with Image.open(path) as im:
                iw, ih = im.size
                if spec.get("trim", True) is not False and im.mode in ("RGBA", "LA"):
                    _bb = im.convert("RGBA").getchannel("A").getbbox()
                    if _bb:
                        iw, ih = max(1, _bb[2] - _bb[0]), max(1, _bb[3] - _bb[1])
        except Exception as e:  # noqa: BLE001
            log(f"[warn] 오버레이 이미지 열기 실패: {e}")
            return None
    x, y, w, h = _overlay_box(spec, iw, ih, W, H)
    cw = max(16, w - pad * 2)
    ch = max(16, h - pad * 2)
    mask = _rounded_mask(cw, ch, radius)
    plate = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle([pad, pad + max(2, pad // 2), w - 1, h - 1],
                                             radius=radius + pad, fill=(0, 0, 0, 150))
        plate.alpha_composite(sh.filter(ImageFilter.GaussianBlur(max(2, pad))))
    if border:
        ImageDraw.Draw(plate).rounded_rectangle([pad, pad, pad + cw - 1, pad + ch - 1],
                                                radius=radius, outline=border_rgb + (255,), width=border)
    start = float(spec.get("start") or 0.0)
    end = spec.get("end")
    end = float(end) if end not in (None, "") else None
    fade = max(0.0, float(spec.get("fade") if spec.get("fade") is not None else 0.0))
    opacity = max(0.0, min(1.0, float(spec.get("opacity") if spec.get("opacity") is not None else 1.0)))
    base = {"x": x, "y": y, "w": w, "h": h, "pad": pad, "cw": cw, "ch": ch,
            "start": start, "end": end, "fade": fade, "opacity": opacity, "kind": "video" if is_video else "image",
            "anim": str(spec.get("anim") or "").strip().lower(),
            "anim_dur": float(spec.get("anim_dur") or 0.28)}

    if not is_video:
        try:
            with Image.open(path) as im:
                content = im.convert("RGBA")
                if spec.get("trim", True) is not False:  # 투명 여백 제거(카드가 박스를 꽉 채운다)
                    _bb = content.getchannel("A").getbbox()
                    if _bb:
                        content = content.crop(_bb)
                content = _fit_overlay(content, cw, ch, fit)
        except Exception as e:  # noqa: BLE001
            log(f"[warn] 오버레이 이미지 변환 실패: {e}")
            return None
        if content.size != (cw, ch):  # 2026-12-12: cover 경로는 w,h 크기라 마스크(cw,ch)와 어긋난다
            content = ImageOps.fit(content, (cw, ch), method=Image.Resampling.LANCZOS,
                                   centering=(0.5, 0.5))
        content.putalpha(Image.composite(content.getchannel("A"), Image.new("L", (cw, ch), 0), mask))
        full = plate.copy()
        full.alpha_composite(content, (pad, pad))
        base["img"] = full
        base["frame"] = lambda fi, t: _overlay_view(base["img"], base, t)
        return base

    # 영상 — 투명 패딩으로 목표 비율에 맞추고 fps 로 디코드한다.
    vf = f"fps={fps},scale={cw}:{ch}:force_original_aspect_ratio=decrease,"
    vf += f"pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:color=black@0,format=rgba"
    cmd = ["ffmpeg", "-loglevel", "error", "-stream_loop", "-1", "-i", str(path),
           "-an", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgba", "-"]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 오버레이 영상 디코드 실패: {e}")
        return None
    size = cw * ch * 4
    skip = int(max(0.0, start) * fps)
    for _ in range(skip):
        if not proc.stdout or len(proc.stdout.read(size)) < size:
            break
    state = {"n": skip}

    def _video_frame(fi, t):
        if proc.stdout is None:
            return None
        buf = proc.stdout.read(size)
        if len(buf) < size:
            return None
        im4 = Image.frombytes("RGBA", (cw, ch), buf)
        im4.putalpha(Image.composite(im4.getchannel("A"), Image.new("L", (cw, ch), 0), mask))
        full = plate.copy()
        full.alpha_composite(im4, (pad, pad))
        state["n"] += 1
        return _overlay_view(full, base, t)

    base["proc"] = proc
    base["frame"] = _video_frame
    return base


def _overlay_view(img: Image.Image, meta: dict, t: float):
    """시작·종료·페이드·불투명도를 적용해 이 프레임에 붙일 판을 만든다(없으면 None)."""
    if t < meta["start"]:
        return None
    if meta["end"] is not None and t > meta["end"]:
        return None
    k = meta["opacity"]
    if meta["fade"] > 0:
        k *= max(0.0, min(1.0, (t - meta["start"]) / meta["fade"]))
        if meta["end"] is not None:
            k *= max(0.0, min(1.0, (meta["end"] - t) / meta["fade"]))
    if k >= 0.999:
        return img
    if k <= 0.004:
        return None
    out = img.copy()
    out.putalpha(out.getchannel("A").point(lambda a: int(a * k)))
    return out




_ROT_CACHE: Dict[Tuple[int, float], Image.Image] = {}


def sprite_cache_rotate(sprite: Image.Image, ang: float) -> Image.Image:
    key = (id(sprite), ang)
    hit = _ROT_CACHE.get(key)
    if hit is not None:
        return hit
    rot = sprite.rotate(ang, resample=Image.Resampling.BICUBIC, expand=True)
    _ROT_CACHE[key] = rot
    return rot


# ──────────────────────────── 오디오 ────────────────────────────
def clean_tts_wav(wav_path: Path) -> None:
    """Gemini TTS 출력 정리 — 저역 럼블(60Hz 이하)과 초고역 히스(11kHz 이상)를 걷어낸다.

    24kHz PCM 출력에서 측정된 잔여 히스는 -72dBFS 수준이라 과한 afftdn 은 쓰지 않는다
    (목소리가 몰리는 부작용만 생긴다). 필터가 실패하면 원본을 그대로 둔다.
    """
    tmp = wav_path.with_suffix(".clean.wav")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_path),
                        "-af", "highpass=f=70,lowpass=f=11000", "-ar", "24000", "-ac", "1",
                        str(tmp)], capture_output=True, text=True)
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
        tmp.replace(wav_path)
    elif tmp.exists():
        tmp.unlink()


# ── 확정 TTS (2026-12-12) — 무음 상한 · atempo · 일괄 톤 고정 ────────────────
def _preset_stop_silence(preset: Optional[dict]) -> float:
    """v1.12.0 — 프리셋의 stop_silence 상한(초). 없으면 tighten_max_s → 기본 0.35."""
    if not preset:
        return float(DEFAULT_STOP_SILENCE)
    for k in ("stop_silence", "tighten_max_s"):
        v = preset.get(k)
        if v not in (None, ""):
            try:
                return float(v)
            except (TypeError, ValueError):
                continue
    return float(DEFAULT_STOP_SILENCE)


def _tts_cut_gate(wav_path: Path) -> Dict[str, object]:
    """v1.12.0 — TTS 직후 컷별 자동 게이트(render_common.tts_cut_gate 래퍼)."""
    try:
        if RC is not None:
            return RC.tts_cut_gate(wav_path)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"gate_error:{type(e).__name__}:{e}", "seconds": 0.0}
    try:
        ok = wav_path.exists() and wav_path.stat().st_size > 1000
    except OSError:
        ok = False
    return {"ok": ok, "reason": "ok" if ok else "file_missing", "seconds": 0.0}


# ── v1.12.1 (2026-12-26) tts_text SHA256 잠금 — 태쁘님 직접 지시("이제 금방이라 걸어도 되는거지")
#    TTS 텍스트(tts_text)와 WAV 를 SHA256 으로 묶는다. WAV 옆 sidecar `<wav>.sha256`(JSON)에
#    tts_text_sha256 을 기록하고, 렌더 전(precheck) · 합성 직후 · 캐시 재사용 시 대조해
#    불일치·누락이면 exit 2 로 하드 차단한다. 긴급 해제는 job tts_hash_lock=false 또는 env TTS_HASH_LOCK=0.
TTS_HASH_LOCK_VERSION = "1.0.0"
TTS_HASH_SIDECAR_SUFFIX = ".sha256"
TTS_HASH_LOCK_ALIASES = ("tts_hash_lock", "tts_text_hash_lock")


def tts_hash_lock_enabled(job: dict) -> bool:
    """v1.13.0 — 하드 락. job tts_hash_lock=false / env TTS_HASH_LOCK=0 같은 우회 스위치는 더 이상
    잠금을 끄지 못한다(상시 True). 우회 흔적 자체는 acting_bypass_report() 가 exit 2 로 차단한다."""
    try:
        env = str(os.environ.get("TTS_HASH_LOCK", "") or "").strip().lower()
        bad_env = env in ("0", "off", "false", "no", "skip")
        bad_job = any(job.get(k) is False for k in TTS_HASH_LOCK_ALIASES)
        if (bad_env or bad_job) and not job.get("_tts_hash_bypass_noted"):
            log("[tts-hash] ⚠ 우회 스위치(tts_hash_lock=false/TTS_HASH_LOCK=0)는 v1.13.0 부터 무시됩니다 — 잠금은 상시 켜짐")
    except Exception:  # noqa: BLE001
        pass
    return True


def tts_text_sha256(text) -> str:
    """tts_text 정본 SHA256 — UTF-8 원문 그대로(공백·쉼표 유지)."""
    return hashlib.sha256(str(text if text is not None else "").encode("utf-8")).hexdigest()


def tts_sidecar_path(wav_path) -> Path:
    p = Path(str(wav_path))
    return p.with_name(p.name + TTS_HASH_SIDECAR_SUFFIX)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def write_tts_sidecar(wav_path, tts_text, extra: Optional[dict] = None) -> Optional[dict]:
    """WAV 옆에 `<wav>.sha256` sidecar(JSON)를 원자적으로 기록한다."""
    try:
        wp = Path(str(wav_path))
        rec = {"v": 1, "lock": "tts_text_sha256", "lock_version": TTS_HASH_LOCK_VERSION,
               "tts_text_sha256": tts_text_sha256(tts_text), "tts_text": str(tts_text),
               "wav_file": wp.name, "wav_bytes": wp.stat().st_size if wp.exists() else 0,
               "wav_sha256": file_sha256(wp) if wp.exists() else "",
               "written_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        if extra:
            rec.update(extra)
        sp = tts_sidecar_path(wp)
        tmp = sp.with_name(sp.name + ".tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, sp)
        return rec
    except Exception as e:  # noqa: BLE001
        log(f"[tts-hash] ⚠ sidecar 기록 실패 {wav_path}: {type(e).__name__}: {e}")
        return None


def read_tts_sidecar(wav_path) -> Optional[dict]:
    sp = tts_sidecar_path(wav_path)
    try:
        if not sp.is_file():
            return None
        raw = sp.read_text(encoding="utf-8").strip()
        if not raw:
            return None
        try:
            d = json.loads(raw)
            if isinstance(d, dict):
                return d
        except Exception:  # noqa: BLE001
            pass
        if re.fullmatch(r"[0-9a-fA-F]{64}", raw):
            return {"tts_text_sha256": raw.lower(), "v": 0}
        return {"_bad": True}
    except Exception:  # noqa: BLE001
        return {"_bad": True}


def tts_sidecar_check(wav_path, tts_text) -> dict:
    """WAV sidecar ↔ tts_text 해시 대조. ok=True 일 때만 그 WAV 를 쓸 수 있다."""
    exp = tts_text_sha256(tts_text)
    side = read_tts_sidecar(wav_path)
    out = {"wav": str(wav_path), "expected": exp, "sidecar": tts_sidecar_path(wav_path).name}
    if side is None:
        out.update(ok=False, reason="sidecar_missing", detail="WAV 옆 .sha256 sidecar 가 없습니다")
        return out
    if side.get("_bad"):
        out.update(ok=False, reason="sidecar_unreadable", detail=".sha256 sidecar 를 읽을 수 없습니다")
        return out
    got = str(side.get("tts_text_sha256") or "").strip().lower()
    out["got"] = got
    if not got:
        out.update(ok=False, reason="sidecar_no_hash", detail="sidecar 에 tts_text_sha256 가 없습니다")
        return out
    if got != exp:
        out.update(ok=False, reason="hash_mismatch",
                   detail=(f"tts_text 해시 불일치: 기대 {exp[:12]}… · sidecar {got[:12]}…"
                           + (f" (sidecar text: {str(side.get('tts_text'))[:60]!r})"
                              if side.get("tts_text") is not None else "")))
        return out
    out.update(ok=True, reason="ok")
    return out


def _scene_tts_hash_text(sc: dict) -> str:
    """장면의 TTS 정본 텍스트 — 엔진이 TTS 에 넘기는 tts_text(없으면 text) + 숫자 독음 변환."""
    if sc.get("tts_text"):
        t = str(sc.get("tts_text"))
        try:
            conv, nc = tts_numerals(t)
            if nc:
                t = conv
        except Exception:  # noqa: BLE001
            pass
        return t
    return str(sc.get("text") or "")


def tts_hash_lock_gate(job: dict, scenes: List[dict], audio_specs: List) -> Optional[dict]:
    """렌더 전 대조 — 넘겨받은 WAV(audio[])의 sidecar 해시 ↔ 장면 tts_text 해시.

    · sidecar 불일치·누락 → FAIL(렌더 중단 exit 2)
    · WAV 가 아직 없는 장면(엔진이 직접 합성)은 합성 직후 기록·검증한다.
    """
    # v1.13.0 — 해시 잠금은 우회할 수 없다(비활성 분기 제거). 우회 흔적은 acting_bypass_report 가 차단.
    errors: List[dict] = []
    checked = skipped = 0
    for i, sc in enumerate(scenes):
        sid = str(sc.get("id") or f"{i + 1}")
        if sc.get("silent") is True:
            skipped += 1
            continue
        tts_text = str(sc.get("tts_text") or sc.get("text") or "")
        if not tts_text.strip():
            skipped += 1
            continue
        wav = None
        if i < len(audio_specs) and audio_specs[i]:
            s = str(audio_specs[i])
            if not s.startswith(("http://", "https://", "data:")):
                cand = Path(s).expanduser()
                if cand.is_file():
                    wav = cand
        if wav is None and sc.get("audio"):
            cand = Path(str(sc.get("audio"))).expanduser()
            if cand.is_file():
                wav = cand
        if wav is None:
            skipped += 1
            continue
        checked += 1
        r = tts_sidecar_check(wav, _scene_tts_hash_text(sc))
        if not r["ok"]:
            errors.append({"id": sid, "scene_index": i, "wav": str(wav), "reason": r["reason"],
                           "detail": r["detail"], "expected": r["expected"], "got": r.get("got", "")})
    verdict = "FAIL" if errors else "PASS"
    rep = {"verdict": verdict, "counts": {"checked": checked, "errors": len(errors), "skipped": skipped},
           "errors": errors, "warnings": [], "lock_version": TTS_HASH_LOCK_VERSION}
    if errors:
        log(f"[tts-hash] ❌ tts_text SHA256 잠금 FAIL — {len(errors)}/{checked}컷 불일치/누락")
        for e in errors[:40]:
            log(f"[tts-hash] ❌ [{e['id']}] {e['reason']} — {e['detail']} · wav={e['wav']}")
    elif checked:
        log(f"[tts-hash] ✅ tts_text SHA256 잠금 PASS — {checked}컷 sidecar 일치(건너뜀 {skipped})")
    else:
        log(f"[tts-hash] tts_hash_lock — 사전 WAV 없음(엔진 합성 {skipped}컷은 합성 직후 기록·검증)")
    return rep

# ════════════════════════════════════════════════════════════════════════════
# v1.13.0 (2026-12-27) — TTS 연기(acting) 게이트 하드 차단 (태쁘님 지시)
#   "그리고 렌더에서 tts 연기 지시 안먹히면 반려해. 그리고 우회할 수 없도록 막아."
#   · 공용 규칙 render_common v1.1.0(ACTING_GATE_VERSION 1.0.0)을 그대로 쓴다.
#   · ① sidecar 연기 증명 — `<wav>.sha256` 에 tts_style · style_mode=prompt_inline ·
#        tts_prompt_sha256(실제로 보낸 프롬프트 전문 해시) · style_in_prompt=true 가 없거나
#        speech_metadata.style 에만 넣은 방식이면 반려(exit 2).
#   · ② 컷 WAV F0(피치) 억양 변동 하한 — 납작한 낭독이면 반려(exit 2).
#        컷별 f0_std_semi < 2.4 또는 작품 중앙값 < 3.35 (v2 납작한 WAV FAIL · v3 연기 샘플 PASS 캘리브레이션)
#   · ③ 지시문 낭독(누수) 검사 — postcheck ASR 전사에 지시문 단어가 섞이면 반려(exit 2).
#   · 하드 락: job 옵션 · 환경변수 · CLI 플래그로 끌 수 없다. tts_hash_lock=false ·
#     TTS_HASH_LOCK=0 같은 우회 흔적이 보이면 그 자체로 exit 2.
#   · precheck(렌더 전) → 합성 후 후검증 → 렌더 직전 재검사 → postcheck 누수 검사 4단.
# ════════════════════════════════════════════════════════════════════════════
ACTING_GATE_VERSION = getattr(RC, "ACTING_GATE_VERSION", "1.0.0") if RC is not None else "1.0.0"
_ACTING_CLI_ARGV: Optional[List[str]] = None      # main() 이 채운다 — CLI 우회 플래그 검사용
_ACTING_F0_CACHE: Dict[str, dict] = {}             # (wav|size|mtime) → F0 지표 캐시
_ACTING_VERIFIED_SHA: Dict[str, str] = {}          # post_synth 시점 WAV sha256(렌더 직전 변조 대조)
_ACTING_GIVEN_WAVS: Dict[int, Path] = {}           # 넘겨받은 오디오(job audio[] / scenes[].audio) 로컬 경로


def acting_given_wav_map(job: dict, scenes: List[dict]) -> Dict[int, Path]:
    """job `audio[]` / `scenes[].audio` 로 넘겨받은 로컬 WAV 경로 — sidecar 는 이 원본 옆에 있다."""
    out: Dict[int, Path] = {}
    specs = job.get("audio") or []
    for i, sc in enumerate(scenes):
        w: Optional[Path] = None
        if i < len(specs) and specs[i]:
            cand_s = str(specs[i])
            if not cand_s.startswith(("http://", "https://", "data:")):
                cand = Path(cand_s).expanduser()
                if cand.is_file():
                    w = cand
        if w is None and isinstance(sc, dict) and sc.get("audio"):
            cand = Path(str(sc.get("audio"))).expanduser()
            if cand.is_file():
                w = cand
        if w is not None:
            out[i] = w
    return out


def acting_merge_wav_map(scene_wavs: List[Optional[Path]], tts_origin: Dict[int, str]) -> Dict[int, Path]:
    """연기 게이트용 WAV 맵 — 넘겨받은 오디오(given)는 변환 사본이 아니라 원본 경로로 대조한다.

    엔진은 given 오디오를 work/scene_XX.wav 로 변환해 쓰지만 sidecar(`<원본>.sha256`)는 원본 옆에 있다.
    합성·캐시 WAV 는 그 파일 옆에 sidecar 가 있으므로 그대로 쓴다.
    """
    m: Dict[int, Path] = {}
    for i, w in enumerate(scene_wavs):
        if tts_origin.get(i) == "given" and i in _ACTING_GIVEN_WAVS:
            m[i] = _ACTING_GIVEN_WAVS[i]
        elif w:
            m[i] = Path(str(w))
    return m


def acting_bypass_violations(job: dict) -> List[dict]:
    """연기 게이트를 끄려는 우회 흔적 — job · 환경변수 · CLI. 흔적이 있으면 그 자체로 반려 사유."""
    if RC is None or not hasattr(RC, "acting_bypass_violations"):
        return [{"kind": "module", "key": "render_common", "value": "missing"}]
    argv = _ACTING_CLI_ARGV if _ACTING_CLI_ARGV is not None else []
    return RC.acting_bypass_violations(job=job, argv=argv)


def acting_bypass_report(job: dict) -> dict:
    """우회 흔적 리포트 — 하나라도 있으면 verdict FAIL."""
    v = acting_bypass_violations(job)
    return {"gate": "acting_gate", "version": ACTING_GATE_VERSION, "stage": "bypass",
            "verdict": "FAIL" if v else "PASS", "violations": v,
            "counts": {"violations": len(v)},
            "thresholds": {"f0_std_min_semi": getattr(RC, "ACTING_F0_STD_MIN_SEMI", 2.4) if RC else 2.4,
                           "f0_median_min_semi": getattr(RC, "ACTING_F0_MEDIAN_MIN_SEMI", 3.35) if RC else 3.35},
            "errors": [{"id": "__bypass__", "reasons": [f"{x.get('kind')}:{x.get('key')}={x.get('value')}"]}
                       for x in v],
            "fail_cuts": [], "rows": []}


def _acting_checked_scene(sc: dict) -> bool:
    """연기 게이트 대상 컷 — 무음 컷 · 대사 없는 컷 · tts 끈 컷은 제외."""
    if not isinstance(sc, dict):
        return False
    if sc.get("silent") is True:
        return False
    if sc.get("no_tts") is True or sc.get("tts") is False:
        return False
    return bool(str(sc.get("tts_text") or sc.get("text") or "").strip())


def _acting_f0_cached(wav: Path) -> dict:
    """F0 지표 캐시 — 같은 WAV 를 precheck/post_synth/pre_render 에서 세 번 재도 계산은 1번만."""
    try:
        st = wav.stat()
        key = f"{wav}|{st.st_size}|{st.st_mtime_ns}"
    except OSError:
        key = str(wav)
    hit = _ACTING_F0_CACHE.get(key)
    if hit is not None:
        return dict(hit)
    m = RC.acting_f0_metrics(wav) if RC is not None else {"ok": False, "reason": "render_common_missing"}
    _ACTING_F0_CACHE[key] = dict(m)
    return dict(m)


def acting_cut_check(wav, side: Optional[dict], sc: dict) -> dict:
    """컷 1개 연기 게이트 판정 — 공용 규칙 + F0 캐시."""
    if RC is None or not hasattr(RC, "acting_cut_check"):
        return {"id": str((sc or {}).get("id") or ""), "wav": str(wav), "verdict": "FAIL",
                "reasons": ["render_common_acting_api_missing"], "f0": {}}
    return RC.acting_cut_check(wav, side, sc, metrics=_acting_f0_cached(Path(str(wav))))


def acting_gate_run(job: dict, scenes: List[dict], wav_map: Dict[int, object], stage: str = "precheck",
                    allow_pending: bool = False) -> dict:
    """연기 게이트 1회 실행 — 컷별 sidecar 증명 + F0 억양 변동. 반환: 리포트(dict)."""
    if RC is None or not hasattr(RC, "acting_cut_check"):
        return {"gate": "acting_gate", "version": ACTING_GATE_VERSION, "stage": stage, "verdict": "FAIL",
                "counts": {}, "fail_cuts": [], "rows": [],
                "errors": [{"id": "__module__", "reasons": ["render_common_acting_api_missing"]}]}
    rows: List[dict] = []
    pending: List[str] = []
    skipped = 0
    for i, sc in enumerate(scenes):
        if not _acting_checked_scene(sc):
            skipped += 1
            continue
        sid = str(sc.get("id") or f"{i + 1}")
        wav = wav_map.get(i) if isinstance(wav_map, dict) else None
        wp = Path(str(wav)) if wav else None
        if wp is None or not wp.is_file():
            if allow_pending:
                pending.append(sid)
                continue
            rows.append({"id": sid, "wav": str(wp or ""), "verdict": "FAIL", "reasons": ["wav_missing"], "f0": {}})
            continue
        side = read_tts_sidecar(wp)
        row = acting_cut_check(wp, side, sc)
        if isinstance(side, dict):
            row["tts_style"] = str(side.get("tts_style") or "")
            row["style_mode"] = str(side.get("style_mode") or "")
            row["style_in_prompt"] = side.get("style_in_prompt") is True
            row["tts_prompt_sha256"] = str(side.get("tts_prompt_sha256") or "")
        if stage == "pre_render":
            try:
                cur_sha = file_sha256(wp)
            except Exception:  # noqa: BLE001
                cur_sha = ""
            prev_sha = _ACTING_VERIFIED_SHA.get(sid)
            if prev_sha and cur_sha and prev_sha != cur_sha:
                row["verdict"] = "FAIL"
                row.setdefault("reasons", []).append("wav_changed_after_verify")
        rows.append(row)
    rep = RC.acting_summarize(rows, job=job, stage=stage)
    QCCTX["acting_gate"] = rep
    rep["pending"] = pending
    rep["skipped"] = skipped
    rep["styles"] = {str(r.get("id")): str(r.get("tts_style") or "") for r in rows if r.get("tts_style")}
    if pending:
        rep["counts"]["pending"] = len(pending)
    # 다음 단계(렌더 직전 재검사)에서 변조 대조할 WAV sha256 기록
    if stage == "post_synth" and rep.get("verdict") == "PASS":
        _ACTING_VERIFIED_SHA.clear()
        for r in rows:
            if r.get("verdict") in ("PASS", "EXEMPT") and r.get("wav"):
                try:
                    _ACTING_VERIFIED_SHA[str(r.get("id"))] = file_sha256(Path(str(r.get("wav"))))
                except Exception:  # noqa: BLE001
                    pass
    # 스테이지 기록
    try:
        hist = QCCTX.setdefault("acting_gate_hist", [])
        hist.append({"stage": stage, "verdict": rep.get("verdict"), "counts": rep.get("counts"),
                     "median_f0_std_semi": rep.get("median_f0_std_semi"),
                     "fail_cuts": rep.get("fail_cuts"), "pending": pending})
        QCCTX["acting_styles"] = rep.get("styles") or {}
    except Exception:  # noqa: BLE001
        pass
    if rep.get("verdict") == "FAIL":
        log(f"[acting] ❌ 연기 게이트 FAIL({stage}) — FAIL {len(rep.get('fail_cuts') or [])}컷"
            f" · 중앙값 f0_std {rep.get('median_f0_std_semi')}반음(하한 {getattr(RC, 'ACTING_F0_MEDIAN_MIN_SEMI', 3.35)})")
        for e in (rep.get("errors") or [])[:40]:
            log(f"[acting] ❌ [{e.get('id')}] " + "; ".join(str(x) for x in (e.get("reasons") or []))
                + (f" · f0_std={e.get('f0_std_semi')}반음" if e.get("f0_std_semi") is not None else ""))
    else:
        log(f"[acting] ✅ 연기 게이트 PASS({stage}) — {rep.get('counts', {}).get('pass', 0)}컷"
            f" · 짧은 컷 예외 {rep.get('counts', {}).get('exempt', 0)}"
            + (f" · 합성 예정 {len(pending)}컷" if pending else "")
            + f" · 중앙값 f0_std {rep.get('median_f0_std_semi')}반음")
    return rep


def acting_leak_gate(job: dict, post_rep: Optional[dict]) -> dict:
    """postcheck ASR 전사에서 연기 지시문 낭독(누수)을 찾는다 — 있으면 FAIL(exit 2)."""
    rep: dict = {"gate": "acting_leak", "version": ACTING_GATE_VERSION, "stage": "postcheck",
                 "verdict": "SKIP", "hits": [], "styles_checked": 0, "counts": {}}
    if RC is None or not hasattr(RC, "acting_leak_scan_text"):
        rep.update(verdict="FAIL", hits=[{"id": "__module__", "hit": "render_common_acting_api_missing"}])
        return rep
    post = post_rep or {}
    transcript = str(post.get("transcript") or "")
    if not transcript.strip():
        rep["note"] = "전사 없음 — postcheck ASR 미가동(누수 검사 생략)"
        return rep
    styles = dict(QCCTX.get("acting_styles") or {})
    full_script = " ".join(str(sc.get("tts_text") or sc.get("text") or "")
                           for sc in (job.get("scenes") or []) if isinstance(sc, dict))
    hits: List[dict] = []
    r0 = RC.acting_leak_scan_text(transcript, style="", script=full_script)
    for h in r0.get("hits") or []:
        hits.append({"id": "__all__", "hit": h})
    for sid, sty in styles.items():
        if not sty:
            continue
        r1 = RC.acting_leak_scan_text(transcript, style=sty, script=full_script)
        for h in r1.get("hits") or []:
            if h.startswith("style_phrase_in_transcript"):
                hits.append({"id": sid, "hit": h, "style": sty})
    seen, uniq = set(), []
    for h in hits:
        k = (h.get("id"), h.get("hit"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(h)
    rep.update(verdict="FAIL" if uniq else "PASS", hits=uniq[:60], styles_checked=len(styles),
               counts={"hits": len(uniq), "transcript_chars": len(transcript),
                       **{k: r0.get(k) for k in ("char_precision", "len_ratio") if r0.get(k) is not None}})
    return rep


def _acting_tts_keys() -> List[str]:
    """Gemini TTS 키 풀 — GEMINI_TTS_KEYS(쉼표) → 환경변수 GEMINI_TTS_KEY / _N 전체를 동적 스캔 · 중복 제거.

    v1.15.0 (2026-12-29) — 1..30 하드코딩 폐기. 실제 os.environ 에 로드된 GEMINI_TTS_KEY* 를
    인덱스 순서로 모두 읽는다(키 풀이 30개를 넘어도 자동 인식 · export 누락은 로드 수로 드러난다).
    """
    keys: List[str] = []
    for k in (os.environ.get("GEMINI_TTS_KEYS", "") or "").split(","):
        k = (k or "").strip()
        if k and k not in keys:
            keys.append(k)
    env_keys: Dict[int, str] = {}
    for name, val in os.environ.items():
        m = re.match(r"^GEMINI_TTS_KEY(?:_(\d+))?$", str(name or ""))
        if not m:
            continue
        idx = int(m.group(1)) if m.group(1) else 1
        v = (val or "").strip()
        if v:
            env_keys.setdefault(idx, v)
    for idx in sorted(env_keys):
        k = env_keys[idx]
        if k not in keys:
            keys.append(k)
    return keys


def acting_tts_payload(prompt: str, voice: str, temperature=None) -> dict:
    """프롬프트 인라인 Gemini TTS 요청 본문 — 연기 지시가 프롬프트 본문에 들어간다."""
    gen_cfg: dict = {"responseModalities": ["AUDIO"],
                     "speechConfig": {"voiceConfig": {"voice": voice}}}
    if temperature is not None:
        try:
            gen_cfg["temperature"] = float(temperature)
        except (TypeError, ValueError):
            pass
    return {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen_cfg}


def acting_tts_payload_metadata(style: str, script: str, voice: str, temperature=None) -> dict:
    """v1.13.4 — 3.8 speech_metadata 요청 본문: text=대사만 · speech_metadata.style=짧은 한글 지시문."""
    part = (RC.acting_speech_metadata_part(style, script)
            if RC is not None and hasattr(RC, "acting_speech_metadata_part")
            else {"text": " ".join(str(script or "").split()),
                  "speech_metadata": {"style": " ".join(str(style or "").split())}})
    gen_cfg: dict = {"responseModalities": ["AUDIO"],
                     "speechConfig": {"voiceConfig": {"voice": voice}}}
    if temperature is not None:
        try:
            gen_cfg["temperature"] = float(temperature)
        except (TypeError, ValueError):
            pass
    return {"contents": [{"role": "user", "parts": [part]}], "generationConfig": gen_cfg}


ACTING_STYLE_MODE_JOB_KEYS = ("tts_style_mode", "style_mode")   # v1.13.4 — job 에서 speech_metadata 모드 선택


def acting_style_mode_from_job(job: Optional[dict]) -> str:
    """job 의 연기 전달 모드 — 'prompt_inline'(기본) 또는 'speech_metadata'(3.8 전용)."""
    raw = ""
    if isinstance(job, dict):
        for k in ACTING_STYLE_MODE_JOB_KEYS:
            v = job.get(k)
            if v not in (None, ""):
                raw = str(v).strip().lower()
                break
    if raw in ("", "prompt_inline", "inline", "prompt-inline"):
        return "prompt_inline"
    if raw in ("speech_metadata", "metadata", "speech_metadata.style", "speech-metadata"):
        return "speech_metadata"
    raise RuntimeError(f"알 수 없는 tts_style_mode: {raw!r} (prompt_inline | speech_metadata)")


def acting_style_mode_for_model(job: Optional[dict], model: Optional[str]) -> str:
    """v1.13.4 — 모드 + 모델 검증. speech_metadata 는 gemini-3.8-* 전용(2.5 는 prompt_inline 필수)."""
    mode = acting_style_mode_from_job(job)
    if mode == "speech_metadata" and not (RC is not None and hasattr(RC, "acting_metadata_model_allowed")
                                           and RC.acting_metadata_model_allowed(model)):
        raise RuntimeError("style_mode=speech_metadata 는 gemini-3.8-* 모델 전용입니다 "
                           f"(model={model!r} · 2.5 는 prompt_inline 필수)")
    return mode


def _speech_style_for_mode(style: str, mode: str) -> str:
    """v1.15.0 — gemini-3.8-flash-tts speech_metadata.style 는 짧은 한글(≤80자)로 기본화.

    비었거나 너무 긴 지시문이면 첫 구절 또는 기본 짧은 한글 스타일을 쓴다(스타일 조건 위반 예방).
    """
    if str(mode or "").strip().lower() != "speech_metadata":
        return style
    if RC is None or not hasattr(RC, "acting_metadata_style_or_default"):
        return style
    fixed = RC.acting_metadata_style_or_default(style)
    if " ".join(str(style or "").split()) != fixed:
        log(f"[acting] speech_metadata 짧은 한글 스타일 기본화 — {str(style or '')[:50]!r} → {fixed!r}")
    return fixed


def _acting_side_fields(style: str, script: str, info: Optional[dict]) -> dict:
    """sidecar 연기 증명 필드 — 모드에 따라 prompt_inline / speech_metadata 계약을 기록한다."""
    info = info or {}
    if str(info.get("style_mode") or "").strip().lower() == "speech_metadata":
        if RC is None or not hasattr(RC, "acting_sidecar_fields_metadata"):
            raise RuntimeError("render_common 에 speech_metadata sidecar API 가 없습니다")
        return RC.acting_sidecar_fields_metadata(style, script, str(info.get("model") or ""))
    if RC is None or not hasattr(RC, "acting_sidecar_fields"):
        return {}
    return RC.acting_sidecar_fields(style, script, info.get("prompt"))


def _acting_pcm_to_wav(raw: bytes, rate: int, out: Path) -> None:
    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(rate or 24000))
        wf.writeframes(raw)


def synthesize_tts_acting(script: str, style: str, voice: str, out_wav: Path,
                          model: Optional[str] = None, temperature=None,
                          style_mode: str = "prompt_inline", key_pool=None) -> dict:
    """v1.13.0 — 프롬프트 인라인(`[연기지시] 대사`)으로 Gemini TTS 합성.

    v1.13.4 — style_mode="speech_metadata" 는 gemini-3.8-* 모델 전용: text=대사만 +
    speech_metadata.style=짧은 한글 지시문(전송 part 정본 JSON 해시를 sidecar 에 기록).
    speech_metadata 전송은 2.5 모델 · 긴 스타일 · 지시문 혼입 대사에서는 거부한다.
    반환: {"prompt": 실제로 보낸 프롬프트 전문(또는 전송 part JSON), "prompt_sha256": ..., "model": ..., "key_idx": n, "style_mode": ...}
    """
    st = " ".join(str(style or "").split())
    if not st:
        raise RuntimeError("연기 지시(tts_style)가 비어 있습니다 — 연기 게이트 통과 불가")
    model_used = str(model or os.environ.get("TTS_MODEL") or "gemini-3.8-flash-tts").strip()
    mode = str(style_mode or "prompt_inline").strip().lower()
    if mode == "speech_metadata":
        if RC is None or not hasattr(RC, "acting_speech_metadata_part"):
            raise RuntimeError("speech_metadata 모드에 render_common v1.3.0+ 가 필요합니다")
        if not RC.acting_metadata_model_allowed(model_used):
            raise RuntimeError(f"style_mode=speech_metadata 는 gemini-3.8-* 모델 전용입니다 (model={model_used})")
        st_probs = RC.acting_style_short_korean_problems(st)
        if st_probs:
            raise RuntimeError("speech_metadata 스타일 조건 위반: " + ",".join(st_probs))
        sc_probs = RC.acting_metadata_script_problems(script, st)
        if sc_probs:
            raise RuntimeError("speech_metadata 대사 조건 위반: " + ",".join(sc_probs))
        prompt = RC.acting_metadata_prompt_text(st, script)
        sha = RC.acting_metadata_payload_sha256(st, script)
        body = acting_tts_payload_metadata(st, script, voice, temperature)
    elif mode == "prompt_inline":
        prompt = RC.acting_prompt_inline(st, script) if RC is not None else f"[{st}] {script}"
        sha = RC.acting_prompt_sha256(prompt) if RC is not None else hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        body = acting_tts_payload(prompt, voice, temperature)
    else:
        raise RuntimeError(f"알 수 없는 style_mode: {mode!r}")
    keys = _acting_tts_keys()
    if key_pool is not None and len(key_pool):
        keys = list(key_pool.keys)
    if not keys:
        raise RuntimeError("GEMINI_TTS_KEY / GEMINI_TTS_KEYS 가 설정되지 않았습니다")
    payload = json.dumps(body).encode("utf-8")
    last_err: object = None
    timeout = max(90, min(900, 90 + int(len(script) * 0.15)))

    def _call_key(idx0: int, key: str):
        """키 1개로 호출 — (결과dict|None, kind, err_text). kind: ok|429|auth|other."""
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/{model_used}"
               f":generateContent?key={key}")
        req = urllib.request.Request(url, data=payload, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("error"):
                em = str(data["error"])
                kind = ("429" if ("429" in em or "RESOURCE_EXHAUSTED" in em)
                        else ("auth" if ("403" in em or "401" in em or "API_KEY" in em) else "other"))
                return None, kind, f"HTTP body {em[:160]}"
            parts = data["candidates"][0]["content"]["parts"]
            for part in parts:
                inline = part.get("inlineData") or {}
                b64 = inline.get("data")
                if b64:
                    raw = base64.b64decode(b64)
                    mime = inline.get("mimeType", "")
                    if "wav" in mime:
                        out_wav.write_bytes(raw)
                    else:
                        m = re.search(r"rate=(\d+)", mime)
                        _acting_pcm_to_wav(raw, int(m.group(1)) if m else 24000, out_wav)
                    return {"prompt": prompt, "prompt_sha256": sha, "model": model_used,
                            "key_idx": idx0 + 1, "style_mode": mode,
                            "style_in_metadata": mode == "speech_metadata"}, "ok", ""
            return None, "other", "Gemini TTS 응답에 오디오가 없습니다"
        except urllib.error.HTTPError as e:
            body_txt = ""
            try:
                body_txt = e.read().decode("utf-8", "ignore")[:160]
            except Exception:  # noqa: BLE001
                pass
            kind = "429" if e.code == 429 else ("auth" if e.code in (401, 403) else "other")
            return None, kind, f"HTTP {e.code} {body_txt}"
        except Exception as e:  # noqa: BLE001
            return None, "other", f"{type(e).__name__}: {e}"

    if key_pool is not None and len(key_pool):
        # A3 (v1.17.0-track1) — 공유 키 풀: 라운드로빈 + 429 65s 쿨다운 스킵 + 지수 백오프(2→4→8→16s)
        max_attempts = max(1, min(len(keys) * 3, 24))
        bo = 0
        for _attempt in range(max_attempts):
            idx0 = key_pool.pick(max_wait=65.0)
            if idx0 is None:
                break
            res, kind, err = _call_key(idx0, keys[idx0])
            if res is not None:
                return res
            last_err = RuntimeError(err)
            if kind == "429":
                cd = key_pool.mark_429(idx0)
                log(f"[tts-pool] key[{idx0 + 1}] 429 — {cd:.0f}s RPM 쿨다운 · 백오프 {key_pool.backoff_delay(bo):.0f}s")
                key_pool.sleep_backoff(bo)
                bo += 1
            elif kind == "auth":
                cd = key_pool.mark_invalid(idx0)
                log(f"[tts-pool] key[{idx0 + 1}] 인증/권한 오류 — {cd:.0f}s 스킵")
            else:
                key_pool.sleep_backoff(min(bo, 2))
                bo += 1
        raise RuntimeError(f"모든 Gemini TTS 키({len(keys)}개) 실패/쿨다운: {last_err}")
    for idx, key in enumerate(keys, 1):
        res, _kind, err = _call_key(idx - 1, key)
        if res is not None:
            return res
        last_err = RuntimeError(err)
    raise RuntimeError(f"모든 Gemini TTS 키({len(keys)}개) 실패: {last_err}")


# ════════════════════════════════════════════════════════════════════════════
# v1.17.0-track1 (2026-12-30) A3 — TTS 합성 하드 캡 (사용자 확정 2026-12-30)
#   · 컷당 최대 2테이크 · 편당 총 110회 하드 캡
#   · 치명 FAIL 컷 수동 예외는 --allow-extra-take(job allow_extra_take=true) 만 허용
# ════════════════════════════════════════════════════════════════════════════
TTS_MAX_TAKES_PER_CUT = int(getattr(RC, "MAX_TTS_TAKES_PER_CUT", 2)) if RC is not None else 2
TTS_EPISODE_CALL_CAP = int(getattr(RC, "MAX_TTS_EPISODE_CALLS", 110)) if RC is not None else 110


class TtsTakeBudget:
    """A3 — 컷별·편당 TTS 호출 예산(스레드 세이프)."""

    def __init__(self, job: Optional[dict] = None, cli_argv: Optional[List[str]] = None):
        job = job or {}
        self.hard_cap = TTS_EPISODE_CALL_CAP
        try:
            job_cap = int(job.get("tts_episode_cap") or self.hard_cap)
        except (TypeError, ValueError):
            job_cap = self.hard_cap
        self.episode_cap = max(1, min(self.hard_cap, job_cap))
        self.allow_extra = bool(job.get("allow_extra_take") is True
                                or "--allow-extra-take" in (cli_argv or []))
        if self.allow_extra:
            try:
                extra = int(job.get("tts_extra_takes") or 4)
            except (TypeError, ValueError):
                extra = 4
            self.max_takes_per_cut = max(3, min(6, extra))
        else:
            self.max_takes_per_cut = TTS_MAX_TAKES_PER_CUT
        self.calls = 0
        self.per_cut: Dict[str, int] = {}
        self.capped = False
        self._lock = threading.Lock()

    def takes_of(self, cut_id) -> int:
        with self._lock:
            return int(self.per_cut.get(str(cut_id), 0))

    def can_take(self, cut_id) -> bool:
        """이 컷이 아직 테이크 상한 안인가."""
        with self._lock:
            return int(self.per_cut.get(str(cut_id), 0)) < self.max_takes_per_cut

    def record_call(self, cut_id) -> bool:
        """합성 호출 1회 기록. 편당 하드 캡을 넘기면 False(즉시 중단)."""
        with self._lock:
            if self.calls >= self.episode_cap:
                self.capped = True
                return False
            self.calls += 1
            self.per_cut[str(cut_id)] = int(self.per_cut.get(str(cut_id), 0)) + 1
            return True

    def remaining(self) -> int:
        with self._lock:
            return max(0, self.episode_cap - self.calls)

    def summary(self) -> dict:
        with self._lock:
            return {"calls": self.calls, "episode_cap": self.episode_cap,
                    "max_takes_per_cut": self.max_takes_per_cut, "allow_extra_take": self.allow_extra,
                    "capped": self.capped, "per_cut": dict(self.per_cut)}


# ════════════════════════════════════════════════════════════════════════════
# v1.13.3 (2026-12-27) — TTS 연기 프로브 선행 강제 · 지시문 누수 전수 검사 (하드 차단)
#   태쁘님 지시: "통째로 테스트 하면 안 된다고" · "그거 렌더에서 강제해"
#   · ① 프로브 선행 강제 — 엔진이 TTS 를 처음 합성하기 전에, 같은 모델·같은 프롬프트 형식
#        (`[연기지시] 대사` prompt_inline)으로 소수 컷(2~3컷 · 서로 다른 감정) 프로브를 돌려
#        (a) ASR 지시문 누수 0 · (b) F0 연기 기준 통과 를 만족한 영수증 `<OUT_DIR>/probe_ok.json`
#        (모델 · 프롬프트 형식 · 컷별 프롬프트 해시 · 컷 id · 통과 시각)이 없으면
#        전량 합성을 시작하지 않고 즉시 exit 2.
#        프로브 실행: `render_longform.py job.json --tts-probe [S03,S19,S20]`
#   · ② 배치 도중 중단 — 프로브 통과 뒤에도 합성한 컷이 그 자리에서 F0 미달·지시문 누수면
#        남은 컷을 뽑지 않고 그 시점에 exit 2 (쿼터 소진 방지).
#   · ③ ASR 지시문 누수 전수 검사 — 컷별 ASR 전사를 전 컷(받은 오디오 · 캐시 · 합성)에 대해
#        검사한다. 지시문 문구·낱말·부분 일치(LCS ≥ max(5, 지시문 길이 50%))면 FAIL(exit 2).
#        표본 검사 없음 — ASR 실패·빈 전사도 통과시키지 않는다.
#   · ④ speech_metadata.style 전용 형식은 프롬프트 형식 검사에서 반려(스타일 미반영 · v1.13.0 그대로).
#   · 하드 락: job 옵션 · 환경변수 · CLI 로 프로브 게이트를 끌 수 없다(우회 흔적 자체가 exit 2).
# ════════════════════════════════════════════════════════════════════════════
ACTING_PROBE_VERSION = getattr(RC, "ACTING_PROBE_VERSION", "1.0.0") if RC is not None else "1.0.0"
_ACTING_ASR_FN = None              # 테스트 주입용 — callable(Path) -> str ; None 이면 longform_qc ASR
_ACTING_ASR_CACHE: Dict[str, dict] = {}      # "wav|size|mtime" → {"asr": str, "error": str}
_ACTING_PROBE_STATE: Dict[str, object] = {"checked": False, "models": {}}


def _acting_now_iso(ts: Optional[float] = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts if ts is not None else time.time()))


def _acting_cut_script(sc: dict, auto_num: bool = True) -> str:
    """엔진이 TTS 에 넘기는 대사 — render 합성 경로와 같은 숫자 독음 변환."""
    if sc.get("tts_text"):
        t = str(sc.get("tts_text"))
        try:
            conv, nc = tts_numerals(t)
            if nc:
                t = conv
        except Exception:  # noqa: BLE001
            pass
        return t
    raw = str(sc.get("text") or "")
    if auto_num:
        try:
            conv, nc = tts_numerals(raw)
            if nc:
                return conv
        except Exception:  # noqa: BLE001
            pass
    return raw


def acting_probe_receipt_path(job: dict, out_dir) -> Path:
    """프로브 영수증 경로 — job `probe_receipt` · env TTS_PROBE_RECEIPT · 기본 `<OUT_DIR>/probe_ok.json`."""
    p = str((job or {}).get("probe_receipt") or "").strip() or str(os.environ.get("TTS_PROBE_RECEIPT") or "").strip()
    if p:
        return Path(p).expanduser()
    name = getattr(RC, "ACTING_PROBE_RECEIPT_NAME", "probe_ok.json") if RC else "probe_ok.json"
    return Path(out_dir) / name


def acting_probe_receipt_candidates(job: dict, out_dir) -> List[Path]:
    """영수증 탐색 순서 — 명시 경로가 없을 때만 보조 위치까지 본다(스크린 서버 잡은 OUT_DIR 가
    제출 뒤에 생기므로, 엔진 폴더(`~/tablet-render/engine/out/probe_ok.json`)에 미리 받은 영수증도 찾는다).
    """
    explicit = str((job or {}).get("probe_receipt") or "").strip() or str(os.environ.get("TTS_PROBE_RECEIPT") or "").strip()
    prim = acting_probe_receipt_path(job, out_dir)
    if explicit:
        return [prim]
    od = Path(out_dir)
    cands = [prim, od.parent / prim.name, HERE / prim.name, HERE / "out" / prim.name]
    out: List[Path] = []
    for c in cands:
        if c not in out:
            out.append(c)
    return out


def read_acting_probe_receipt(path) -> Optional[dict]:
    p = Path(str(path))
    try:
        if not p.is_file():
            return None
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {"_bad": True}
    except Exception as e:  # noqa: BLE001
        return {"_bad": True, "error": f"{type(e).__name__}: {e}"}


def _acting_tts_context(job: dict) -> dict:
    """프로브 모드용 TTS 설정 해석 — render() 의 TTS 설정과 같은 규칙(tts_preset → 보이스·모델·스타일·배속)."""
    voice = str(job.get("voice") or DEFAULT_VOICE)
    try:
        tts_speed = float(job.get("speed") or DEFAULT_SPEED)
    except (TypeError, ValueError):
        tts_speed = DEFAULT_SPEED
    tts_speed = max(0.75, min(1.6, tts_speed))
    tts_style = str(job.get("tts_style") or DEFAULT_TTS_STYLE)
    auto_num = job.get("auto_tts_numbers", True) is not False
    tts_clean = job.get("tts_clean", True) is not False
    tts_engine = str(job.get("tts_engine") or "").strip().lower()
    preset_name = job.get("tts_preset")
    preset: Optional[dict] = None
    if isinstance(preset_name, dict):
        preset = dict(preset_name)
        preset_name = str(preset.get("name") or "inline")
    else:
        preset_name = str(preset_name or "").strip()
    if not preset_name and (str(job.get("preset") or "").strip().lower() in ("xgoback", "xgoback_wattasi")
                            or str(job.get("channel") or "").strip().lower() in ("jp", "xgoback")):
        preset_name = DEFAULT_TTS_PRESET
    if str(preset_name).strip().lower() in ("off", "none", "legacy", "original", "예전"):
        preset_name = ""
    elif not preset_name:
        preset_name = DEFAULT_TTS_PRESET
    if preset is None and preset_name:
        preset = _resolve_tts_preset(preset_name)
        if preset is None:
            preset = _resolve_tts_preset(DEFAULT_TTS_PRESET)
    tts_model = ""
    if preset:
        voice = str(preset.get("voice") or voice)
        tts_engine = str(preset.get("engine") or "gemini").lower()
        try:
            tts_speed = float(preset.get("atempo") or tts_speed)
        except (TypeError, ValueError):
            pass
        tts_style = str(preset.get("style") or tts_style)
        tts_model = str(preset.get("model") or "")
    model = (tts_model or os.environ.get("TTS_MODEL") or "gemini-3.8-flash-tts").strip()
    # v1.13.4 — 연기 전달 모드(prompt_inline | speech_metadata) · 모델 검증(2.5 는 prompt_inline 필수)
    style_mode = acting_style_mode_for_model(job, model)
    tts_style = _speech_style_for_mode(tts_style, style_mode)
    return {"preset": preset, "preset_name": preset_name, "voice": voice, "tts_speed": tts_speed,
            "tts_style": tts_style, "tts_model": tts_model, "tts_engine": tts_engine,
            "auto_num": auto_num, "tts_clean": tts_clean, "model": model, "style_mode": style_mode}


def _acting_transcribe_wav(wav) -> str:
    """컷 WAV → ASR 전사. longform_qc.transcribe_chunk(Groq whisper → Gemini 폴백) 사용."""
    if _ACTING_ASR_FN is not None:
        return str(_ACTING_ASR_FN(Path(str(wav))))
    import longform_qc as _lq  # 같은 engine 폴더
    tmpd = Path(tempfile.mkdtemp(prefix="acting_asr_"))
    try:
        mp3 = tmpd / "cut.mp3"
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-vn", "-ac", "1",
                            "-ar", "16000", "-b:a", "48k", str(mp3)], capture_output=True, text=True)
        if r.returncode != 0 or not mp3.exists() or mp3.stat().st_size <= 0:
            raise RuntimeError("ffmpeg_wav_to_mp3_failed:" + (r.stderr or "")[-160:])
        # Groq 무료 한도(분당 요청 수)에 걸리면 429 — 잠깐 쉬었다 다시 시도한다(최대 4회 · 2/4/8초).
        d = None
        last_err: Optional[Exception] = None
        for attempt in range(4):
            try:
                d = _lq.transcribe_chunk(str(mp3), backend="auto", lang="ko")
                last_err = None
                break
            except Exception as e:  # noqa: BLE001
                last_err = e
                if attempt < 3:
                    time.sleep(2.0 * (2 ** attempt))
        if last_err is not None:
            raise last_err
        txt = str((d or {}).get("text") or "").strip()
        if not txt:
            segs = (d or {}).get("segments") or []
            txt = " ".join(str(s.get("text") or "").strip() for s in segs if isinstance(s, dict)).strip()
        return txt
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


def _acting_asr_cache_key(wav: Path) -> str:
    try:
        st = wav.stat()
        return f"{wav}|{st.st_size}|{st.st_mtime_ns}"
    except OSError:
        return str(wav)


# v1.15.5 (2026-12-30 EP20 v4.1) — 컷별 ASR 전사 **디스크 캐시**.
#   같은 WAV(경로|크기|mtime 동일)에 대해 이미 받아 둔 전사문을 재사용한다.
#   Gemini/Groq 전사 쿼터가 소진되면 게이트가 '누수 아님·전사 실패'로 멈추는데,
#   오디오가 그대로인 재렌더(예: 입 열림 시각만 바꾼 재렌더)에서는 전사를 다시 살 필요가 없다.
#   누수 판정(스캔)은 캐시된 전사문으로 매번 새로 수행하므로 검사 자체는 생략되지 않는다.
ACTING_ASR_DISK_CACHE = Path(os.environ.get(
    "ACTING_ASR_DISK_CACHE", str(Path.home() / "xgoback_ep20/asr_cache_acting.json")))


def _acting_asr_disk_load() -> dict:
    try:
        if ACTING_ASR_DISK_CACHE.is_file():
            d = json.loads(ACTING_ASR_DISK_CACHE.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        pass
    return {}


def _acting_asr_disk_save(store: dict) -> None:
    try:
        ACTING_ASR_DISK_CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = ACTING_ASR_DISK_CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, ACTING_ASR_DISK_CACHE)
    except Exception:  # noqa: BLE001
        pass


def acting_cut_asr_check(wav, sc: dict, auto_num: bool = True, default_style: str = "") -> dict:
    """컷 1개 ASR 지시문 누수 검사 — (a) ASR 전사 (b) 누수 스캔. ASR 실패·빈 전사도 FAIL."""
    sid = str((sc or {}).get("id") or "")
    wp = Path(str(wav))
    out: dict = {"id": sid, "wav": str(wp), "verdict": "FAIL", "asr": "", "hits": [],
                 "reasons": []}
    if not wp.is_file():
        out["reasons"] = ["wav_missing"]
        return out
    key = _acting_asr_cache_key(wp)
    hit = _ACTING_ASR_CACHE.get(key)
    if hit is None:
        _dc = _acting_asr_disk_load()
        if _dc.get(key):
            hit = {"asr": str(_dc[key]), "error": "", "disk": True}
            out["asr_source"] = "disk_cache"
        else:
            try:
                txt = _acting_transcribe_wav(wp)
                hit = {"asr": txt, "error": ""}
                if txt.strip():
                    _dc[key] = txt
                    _acting_asr_disk_save(_dc)
            except Exception as e:  # noqa: BLE001
                hit = {"asr": "", "error": f"{type(e).__name__}: {e}"[:200]}
        _ACTING_ASR_CACHE[key] = hit
    asr = str(hit.get("asr") or "").strip()
    out["asr"] = asr[:400]
    if hit.get("error"):
        out["reasons"] = [f"asr_failed:{hit.get('error')}"]
        return out
    if not asr:
        out["reasons"] = ["asr_empty_transcript"]
        return out
    style = str((sc or {}).get("tts_style") or "").strip()
    if not style:
        side = read_tts_sidecar(wp)
        style = str((side or {}).get("tts_style") or "").strip()
    if not style:
        style = str(default_style or "").strip()
    script = _acting_cut_script(sc or {}, auto_num)
    r = (RC.acting_leak_scan_cut(asr, style=style, script=script) if RC is not None
         else {"leak": True, "hits": ["render_common_missing"]})
    out["hits"] = list(r.get("hits") or [])
    out["char_precision"] = r.get("char_precision")
    out["len_ratio"] = r.get("len_ratio")
    out["verdict"] = "FAIL" if out["hits"] else "PASS"
    if out["hits"]:
        out["reasons"] = ["leak:" + str(out["hits"][0])[:80]]
    return out


def _wav_pcm_md5(wav) -> str:
    """E2 — WAV 를 s16le 48k 스테레오 PCM 으로 디코드한 MD5(동일 오디오 판별)."""
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), "-f", "s16le",
                            "-ar", "48000", "-ac", "2", "-"], capture_output=True, timeout=120)
        if r.returncode != 0 or not r.stdout:
            return ""
        return hashlib.md5(r.stdout).hexdigest()
    except Exception:  # noqa: BLE001
        return ""


def _asr_gate_state_load(path: Optional[Path]) -> dict:
    try:
        if path and Path(path).is_file():
            d = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("cuts"), dict):
                return d
    except Exception:  # noqa: BLE001
        pass
    return {"version": 1, "cuts": {}}


def _asr_gate_state_save(path: Optional[Path], state: dict) -> None:
    try:
        if not path:
            return
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:  # noqa: BLE001
        pass


def asr_cut_skippable(job: dict, sc: dict, wav, state: dict) -> dict:
    """E2 — 컷별 ASR 누수 게이트 스킵 판정.

    조건: ① --force-asr / job force_asr 아님 ② tts_text SHA256 잠금(sidecar) 통과(tts_text 동일)
          ③ 이전 통과 기록과 오디오 PCM md5 일치(입 타이밍만 바뀐 재렌더).
    """
    out = {"skip": False, "pcm_md5": "", "reason": ""}
    if (job or {}).get("force_asr") is True or "--force-asr" in (_ACTING_CLI_ARGV or []):
        out["reason"] = "force_asr"
        return out
    sid = str((sc or {}).get("id") or "")
    if not sid or not wav or not Path(str(wav)).is_file():
        return out
    if tts_hash_lock_enabled(job or {}):
        chk = tts_sidecar_check(Path(str(wav)), _scene_tts_hash_text(sc or {}))
        if not chk.get("ok"):
            out["reason"] = "tts_hash_lock_not_ok"
            return out
    md5 = _wav_pcm_md5(wav)
    out["pcm_md5"] = md5
    if not md5:
        out["reason"] = "pcm_md5_unavailable"
        return out
    rec = ((state or {}).get("cuts") or {}).get(sid) or {}
    if rec.get("pcm_md5") == md5 and rec.get("passed") is True and rec.get("tts_text_sha256") == tts_text_sha256(_scene_tts_hash_text(sc or {})):
        out["skip"] = True
        out["reason"] = "same_pcm_md5"
    else:
        out["reason"] = "pcm_changed_or_unverified"
    return out


def acting_cut_asr_gate(job: dict, scenes: List[dict], wav_map: Dict[int, object], stage: str = "post_synth",
                        allow_pending: bool = False, default_style: str = "",
                        state_path: Optional[Path] = None) -> dict:
    """v1.13.3 — 전 컷 ASR 지시문 누수 전수 검사 게이트. 한 컷이라도 누수/ASR 실패면 FAIL.

    v1.17.0-track1 E2 — 입 타이밍만 바뀐 재렌더 + 동일 오디오(pcm md5 일치 · tts_hash_lock 통과) 컷은
    자동으로 ASR 을 건너뛴다([asr-skip] 로그). --force-asr / job force_asr=true 면 스킵 없음.
    """
    auto_num = (job or {}).get("auto_tts_numbers", True) is not False
    rows: List[dict] = []
    pending: List[str] = []
    skipped = 0
    asr_skipped = 0
    state = _asr_gate_state_load(state_path) if state_path else {"version": 1, "cuts": {}}
    state_dirty = False
    for i, sc in enumerate(scenes or []):
        if not _acting_checked_scene(sc):
            skipped += 1
            continue
        sid = str(sc.get("id") or f"{i + 1}")
        wav = wav_map.get(i) if isinstance(wav_map, dict) else None
        if not wav or not Path(str(wav)).is_file():
            if allow_pending:
                pending.append(sid)
                continue
            rows.append({"id": sid, "wav": str(wav or ""), "verdict": "FAIL", "asr": "", "hits": [],
                         "reasons": ["wav_missing"]})
            continue
        if state_path:
            _sk = asr_cut_skippable(job, sc, wav, state)
            if _sk.get("skip"):
                rows.append({"id": sid, "wav": str(wav), "verdict": "SKIP", "asr": "", "hits": [],
                             "reasons": [], "skip": True, "skip_reason": _sk.get("reason"),
                             "pcm_md5": _sk.get("pcm_md5")})
                asr_skipped += 1
                log(f"[asr-skip] scene {i+1} [{sid}] 동일 오디오(pcm md5 {_sk.get('pcm_md5', '')[:12]}…) · "
                    "tts_hash_lock PASS — 컷별 ASR 누수 게이트 스킵")
                continue
        row = acting_cut_asr_check(wav, sc, auto_num=auto_num, default_style=default_style)
        rows.append(row)
        if state_path and row.get("verdict") == "PASS":
            _md5 = _wav_pcm_md5(wav)
            if _md5:
                state.setdefault("cuts", {})[sid] = {
                    "pcm_md5": _md5, "passed": True,
                    "tts_text_sha256": tts_text_sha256(_scene_tts_hash_text(sc or {})),
                    "asr": str(row.get("asr") or "")[:160],
                    "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
                state_dirty = True
    if state_dirty:
        _asr_gate_state_save(state_path, state)
    failed = [r for r in rows if r.get("verdict") == "FAIL"]
    counted = [r for r in rows if r.get("verdict") != "SKIP"]
    rep = {
        "gate": "acting_cut_asr", "version": ACTING_PROBE_VERSION, "stage": stage,
        "verdict": "FAIL" if failed else "PASS",
        "thresholds": {"style_lcs_min": getattr(RC, "ACTING_LEAK_CUT_LCS_MIN", 5) if RC else 5,
                       "style_lcs_frac": getattr(RC, "ACTING_LEAK_CUT_LCS_FRAC", 0.5) if RC else 0.5,
                       "max_len_ratio": getattr(RC, "ACTING_LEAK_MAX_LEN_RATIO", 1.35) if RC else 1.35},
        "counts": {"checked": len(counted), "pass": len(counted) - len(failed), "fail": len(failed),
                   "skipped": skipped, "asr_skipped": asr_skipped},
        "fail_cuts": [r.get("id") for r in failed],
        "errors": [{"id": r.get("id"), "reasons": r.get("reasons") or r.get("hits") or []} for r in failed],
        "rows": rows, "pending": pending,
    }
    QCCTX["acting_cut_asr"] = rep
    if rep["verdict"] == "FAIL":
        log(f"[acting-leak] ❌ 컷별 ASR 지시문 누수 전수 검사 FAIL({stage}) — {len(failed)}/{len(counted)}컷")
        for e in rep["errors"][:40]:
            log(f"[acting-leak] ❌ [{e.get('id')}] " + "; ".join(str(x) for x in (e.get("reasons") or [])))
    else:
        log(f"[acting-leak] ✅ 컷별 ASR 지시문 누수 전수 검사 PASS({stage}) — {len(counted)}컷 누수 0"
            + (f" · asr-skip {asr_skipped}컷(동일 오디오)" if asr_skipped else "")
            + (f" · 합성 예정 {len(pending)}컷" if pending else ""))
    return rep


def acting_probe_gate(job: dict, scenes: List[dict], out_dir, model: str,
                      default_style: str = "", now: Optional[float] = None) -> dict:
    """probe_ok 영수증 검증 — PASS 가 아니면 전량 합성 시작 금지(호출부가 exit 2)."""
    cands = acting_probe_receipt_candidates(job, out_dir)
    path = next((c for c in cands if c.is_file()), cands[0])
    rcv = read_acting_probe_receipt(path)
    auto_num = (job or {}).get("auto_tts_numbers", True) is not False
    # v1.13.4 — job 의 연기 전달 모드(prompt_inline | speech_metadata)와 영수증 prompt_format 일치 강제
    exp_mode: Optional[str] = None
    mode_probs: List[str] = []
    try:
        exp_mode = acting_style_mode_from_job(job)
        if exp_mode == "speech_metadata" and not (RC is not None and hasattr(RC, "acting_metadata_model_allowed")
                                                   and RC.acting_metadata_model_allowed(model)):
            mode_probs.append("speech_metadata_model_not_allowed:" + str(model))
    except Exception as e:  # noqa: BLE001
        mode_probs.append(str(e)[:160])
    if RC is None or not hasattr(RC, "acting_probe_receipt_problems"):
        probs = ["render_common_probe_api_missing"]
    else:
        try:
            probs = RC.acting_probe_receipt_problems(
                rcv, scenes, model=model, now=now,
                script_for=lambda sc: _acting_cut_script(sc, auto_num),
                style_for=lambda sc: str((sc or {}).get("tts_style") or "").strip() or default_style,
                expected_style_mode=exp_mode)
        except TypeError:
            probs = RC.acting_probe_receipt_problems(
                rcv, scenes, model=model, now=now,
                script_for=lambda sc: _acting_cut_script(sc, auto_num),
                style_for=lambda sc: str((sc or {}).get("tts_style") or "").strip() or default_style)
    probs = mode_probs + list(probs or [])
    cuts: List[dict] = []
    if isinstance(rcv, dict) and isinstance(rcv.get("cuts"), list):
        cuts = [{"cut_id": c.get("cut_id") or c.get("id"), "prompt_sha256": c.get("prompt_sha256"),
                 "f0_std_semi": c.get("f0_std_semi"), "leak_hits": c.get("leak_hits")}
                for c in rcv["cuts"] if isinstance(c, dict)]
    return {"gate": "tts_probe", "version": ACTING_PROBE_VERSION, "stage": "pre_synth",
            "verdict": "PASS" if not probs else "FAIL", "receipt": str(path), "model": model,
            "prompt_format": (rcv or {}).get("prompt_format") if isinstance(rcv, dict) else None,
            "created_at": (rcv or {}).get("created_at") if isinstance(rcv, dict) else None,
            "cuts": cuts, "problems": probs,
            "prompt_sha256s": [(c.get("prompt_sha256") or "")[:12] for c in cuts],
            "min_cuts": getattr(RC, "ACTING_PROBE_MIN_CUTS", 2) if RC else 2,
            "max_age_h": getattr(RC, "ACTING_PROBE_MAX_AGE_H", 24.0) if RC else 24.0}


def _acting_probe_require(job: dict, scenes: List[dict], out_dir, model: str,
                          default_style: str = "") -> Optional[dict]:
    """첫 TTS 합성 직전 호출 — 영수증 없음/불합격이면 리포트를 돌려준다(호출부가 exit 2)."""
    try:
        _mode_key = acting_style_mode_from_job(job)
    except Exception:  # noqa: BLE001
        _mode_key = "invalid"
    key = f"{model or ''}|{_mode_key}"
    st = _ACTING_PROBE_STATE
    models = st.get("models") if isinstance(st.get("models"), dict) else {}
    if st.get("checked") and key in models:
        rep = models[key]
        return None if rep.get("verdict") == "PASS" else rep
    rep = acting_probe_gate(job, scenes, out_dir, model, default_style=default_style)
    models[key] = rep
    st["checked"] = True
    st["models"] = models
    QCCTX["acting_probe"] = rep
    if rep.get("verdict") == "FAIL":
        for p in rep.get("problems") or []:
            log(f"[acting-probe] ❌ {p}")
        log("[longform] ❌ TTS 프로브 영수증(probe_ok) 없음/불합격 — 전량 합성을 시작하지 않습니다(exit 2). "
            "같은 모델·프롬프트 형식(2~3컷 · 서로 다른 감정)으로 먼저 프로브하세요: "
            f"`render_longform.py job.json --tts-probe` → 영수증 {rep.get('receipt')}")
        return rep
    log(f"[acting-probe] ✅ 프로브 영수증 PASS — model={rep.get('model')} · 컷 "
        f"{','.join(str(c.get('cut_id')) for c in (rep.get('cuts') or []))} · 형식 {rep.get('prompt_format')}"
        f" · 프롬프트 해시 {','.join(str(x) for x in (rep.get('prompt_sha256s') or []))} — 전량 합성 진행")
    return None


def acting_probe_select_cuts(scenes: List[dict], job: Optional[dict] = None, default_style: str = "",
                             max_n: Optional[int] = None) -> List[dict]:
    """프로브 컷 자동 선택 — 서로 다른 감정(tts_style) 2~3컷 · ASR 가능한 길이(공백 제외 12자 이상)."""
    max_n = int(max_n or (getattr(RC, "ACTING_PROBE_MAX_CUTS", 3) if RC else 3))
    auto_num = (job or {}).get("auto_tts_numbers", True) is not False
    picked: List[dict] = []
    seen_styles: set = set()
    rest: List[dict] = []
    for sc in scenes or []:
        if not isinstance(sc, dict) or not _acting_checked_scene(sc):
            continue
        style = str(sc.get("tts_style") or "").strip() or str(default_style or "").strip()
        if not style:
            continue
        script = _acting_cut_script(sc, auto_num)
        core = re.sub(r"[^0-9A-Za-z가-힣ぁ-んァ-ヶ一-龯]", "", script)
        if len(core) < 12:
            continue
        skey = " ".join(style.split())
        if skey in seen_styles:
            rest.append(sc)
            continue
        seen_styles.add(skey)
        picked.append(sc)
        if len(picked) >= max_n:
            break
    if len(picked) < max_n:
        for sc in rest:
            if len(picked) >= max_n:
                break
            if any(str(x.get("id")) == str(sc.get("id")) for x in picked):
                continue
            picked.append(sc)
    return picked[:max_n]


def _acting_probe_write_fail(fail_path: Path, problems: List[str], ctx: dict, rows) -> None:
    try:
        fail_path.write_text(json.dumps({
            "gate": "tts_probe", "version": ACTING_PROBE_VERSION, "verdict": "FAIL",
            "model": ctx.get("model"), "problems": problems, "cuts": rows,
            "created_at": _acting_now_iso(), "created_ts": time.time()},
            ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    log("[acting-probe] ❌ 프로브 불합격: " + "; ".join(problems[:8]))


def _acting_probe_synth_cut(sc: dict, ctx: dict, probe_dir: Path, auto_num: bool) -> dict:
    """프로브 컷 1개 합성 + 후처리 + sidecar + F0/sidecar 검사 + ASR 누수 검사 → 영수증 컷 row."""
    sid = str(sc.get("id") or "cut")
    preset = ctx.get("preset") or None
    sc_voice = str(sc.get("voice") or "").strip() or ctx["voice"]
    sc_style = str(sc.get("tts_style") or "").strip() or ctx["tts_style"]
    try:
        sc_speed = float(sc.get("speed")) if sc.get("speed") not in (None, "") else ctx["tts_speed"]
    except (TypeError, ValueError):
        sc_speed = ctx["tts_speed"]
    sc_speed = max(0.75, min(1.6, sc_speed))
    sc_preset_mode = bool(preset) and not sc.get("voice")
    sc_engine = str(sc.get("tts_engine") or ctx["tts_engine"]).strip().lower()
    if sc_voice.lower().startswith("gemini:"):
        sc_voice = sc_voice.split(":", 1)[1].strip()
        sc_engine = "gemini"
    if sc_engine == "gemini" and "-" in sc_voice:
        sc_voice = sc_voice.rsplit("-", 1)[-1]
    sc_model = ctx["tts_model"] if sc_preset_mode else ""
    tts_src = _acting_cut_script(sc, auto_num)
    out_wav = probe_dir / f"{sid}.wav"
    tmp = probe_dir / f"{sid}.tmp.wav"
    row: dict = {"cut_id": sid, "verdict": "FAIL", "reasons": []}
    style_mode = str(ctx.get("style_mode") or "prompt_inline")
    sc_style = _speech_style_for_mode(sc_style, style_mode)
    try:
        info = synthesize_tts_acting(tts_src, sc_style, sc_voice, tmp, model=sc_model or None,
                                     temperature=preset.get("temperature") if (sc_preset_mode and preset) else None,
                                     style_mode=style_mode)
        if sc_preset_mode and preset:
            tighten_silence(tmp, _preset_stop_silence(preset), int(float(preset.get("tighten_db") or -42)))
        _apply_atempo(tmp, sc_speed)
        if ctx.get("tts_clean", True):
            clean_tts_wav(tmp)
        if not tmp.exists() or tmp.stat().st_size <= 1000:
            raise RuntimeError("probe_wav_empty")
        os.replace(tmp, out_wav)
    except Exception as e:  # noqa: BLE001
        row["reasons"] = [f"synth_failed:{type(e).__name__}:{str(e)[:160]}"]
        row["passed_at"] = _acting_now_iso()
        return row
    side_extra = {"source": "engine_probe", "scene_id": sid, "voice": sc_voice,
                  "model": info.get("model") or sc_model,
                  "tts_style_source": ("scene" if str(sc.get("tts_style") or "").strip() else "job_or_preset")}
    side_extra.update(_acting_side_fields(sc_style, tts_src, info))
    write_tts_sidecar(out_wav, tts_src, side_extra)
    side = read_tts_sidecar(out_wav)
    g = acting_cut_check(out_wav, side, sc)
    f0m = g.get("f0") or {}
    a = acting_cut_asr_check(out_wav, sc, auto_num=auto_num, default_style=ctx["tts_style"])
    if RC is not None and hasattr(RC, "acting_probe_sha_for"):
        psha = info.get("prompt_sha256") or RC.acting_probe_sha_for(sc_style, tts_src, style_mode)
    else:
        psha = info.get("prompt_sha256") or (RC.acting_probe_prompt_sha(sc_style, tts_src) if RC is not None else "")
    ok = (g.get("verdict") == "PASS" and a.get("verdict") == "PASS")
    row.update({
        "cut_id": sid, "model": info.get("model") or ctx["model"],
        "tts_style": " ".join(sc_style.split()),
        "style_mode": style_mode, "style_in_metadata": style_mode == "speech_metadata",
        "prompt_sha256": psha, "asr_text": a.get("asr") or "",
        "leak_hits": list(a.get("hits") or []),
        "f0_std_semi": f0m.get("f0_std_semi"), "f0_range_semi": f0m.get("f0_range_semi"),
        "f0_ok": bool(g.get("verdict") == "PASS"),
        "verdict": "PASS" if ok else "FAIL",
        "reasons": list(g.get("reasons") or []) + list(a.get("reasons") or []),
        "passed_at": _acting_now_iso(), "wav": str(out_wav),
    })
    return row


def run_acting_probe(job: dict, out_dir, cut_ids: Optional[List[str]] = None) -> int:
    """v1.13.3 — TTS 연기 프로브 실행(2~3컷 · 서로 다른 감정) → `<OUT_DIR>/probe_ok.json` 영수증.

    (a) ASR 지시문 누수 0 · (b) F0 연기 기준 통과 를 모든 프로브 컷이 만족해야 PASS.
    불합격이면 영수증을 남기지 않고 기존 영수증도 지운다(exit 2).
    v1.15.0 — 실제 불합격(누수·F0·컷 부족·우회)만 옛 영수증을 지우고, 429·타임아웃 같은
    일시 장애로 실패하면 기존 유효 영수증을 보존한다(새 PASS 뒤에만 원자적 교체).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    receipt_path = acting_probe_receipt_path(job, out_dir)
    fail_path = receipt_path.with_name("probe_fail.json")

    def _drop_old_receipt() -> None:
        try:
            if receipt_path.exists():
                receipt_path.unlink()
        except OSError:
            pass

    # 우회 흔적(env/job/CLI)이 있으면 프로브도 거부한다
    _byp = acting_bypass_report(job)
    QCCTX["acting_gate"] = _byp
    if _byp.get("verdict") == "FAIL":
        for _v in _byp.get("violations") or []:
            log(f"[acting] ❌ 우회 시도 감지 — {_v.get('kind')}:{_v.get('key')}={_v.get('value')}")
        _drop_old_receipt()
        log("[acting-probe] ❌ 우회 옵션 흔적이 있어 프로브를 중단합니다(exit 2)")
        return 2
    # v1.15.0 (2026-12-29) — 새 프로브를 돌리기 전에 옛 영수증을 미리 지우지 않는다.
    #   새 프로브가 PASS 한 뒤에만 원자적으로 교체한다. 429·타임아웃 같은 일시 장애로 실패하면
    #   기존 유효 영수증을 그대로 보존한다(마지 피드백 — 429 뒤 유효 영수증 소실).
    scenes = [s for s in (job.get("scenes") or []) if isinstance(s, dict)]
    try:
        ctx = _acting_tts_context(job)
    except Exception as e:  # noqa: BLE001 — 예: 2.5 모델 + speech_metadata 모드(허용 불가)
        ctx = {"model": str(os.environ.get("TTS_MODEL") or "gemini-3.8-flash-tts").strip(),
               "style_mode": "prompt_inline"}
        _drop_old_receipt()
        _acting_probe_write_fail(fail_path, [f"style_mode_invalid:{type(e).__name__}:{str(e)[:140]}"], ctx, [])
        log(f"[acting-probe] ❌ 프로브 설정 불가 — {type(e).__name__}: {e} (exit 2)")
        return 2
    auto_num = bool(ctx["auto_num"])
    picked: List[dict] = []
    unknown: List[str] = []
    if cut_ids:
        by_id = {str(s.get("id")): s for s in scenes}
        for cid in cut_ids:
            sc = by_id.get(str(cid))
            if sc is None:
                unknown.append(str(cid))
            elif sc not in picked:
                picked.append(sc)
    else:
        picked = acting_probe_select_cuts(scenes, job, default_style=ctx["tts_style"])
    min_cuts = getattr(RC, "ACTING_PROBE_MIN_CUTS", 2) if RC else 2
    max_cuts = getattr(RC, "ACTING_PROBE_MAX_CUTS", 3) if RC else 3
    if unknown:
        picked = []
    if len(picked) < min_cuts:
        probs = (["unknown_probe_cut:" + ",".join(unknown)] if unknown
                 else [f"probe_cuts_too_few:{len(picked)}<{min_cuts}"])
        _drop_old_receipt()
        _acting_probe_write_fail(fail_path, probs, ctx, picked)
        return 2
    probe_dir = out_dir / "probe"
    probe_dir.mkdir(parents=True, exist_ok=True)
    rows: List[dict] = []
    picked = picked[:max_cuts]
    for sc in picked:
        _st = str(sc.get("tts_style") or "").strip() or ctx["tts_style"]
        log(f"[acting-probe] 프로브 합성 {sc.get('id')} — style={_st[:40]!r} model={ctx['model']}")
        row = _acting_probe_synth_cut(sc, ctx, probe_dir, auto_num)
        rows.append(row)
        if row.get("verdict") != "PASS":
            log(f"[acting-probe] ❌ 프로브 컷 {row.get('cut_id')} 불합격 — "
                + "; ".join(str(x) for x in (row.get("reasons") or row.get("leak_hits") or [])[:4]))
            break            # 한 컷이라도 불합격이면 남은 프로브 컷을 뽑지 않고 중단(쿼터 보호)
    failed = [r for r in rows if r.get("verdict") != "PASS"]
    passed = (not failed) and len(rows) >= min_cuts
    now_ts = time.time()
    style_mode = str(ctx.get("style_mode") or "prompt_inline")
    if style_mode == "speech_metadata":
        prompt_template = '{"speech_metadata":{"style":"{style}"},"text":"{script}"}'
    else:
        prompt_template = (getattr(RC, "ACTING_PROMPT_INLINE_TEMPLATE", "[{style}] {script}") if RC else "[{style}] {script}")
    receipt = {
        "gate": "tts_probe", "version": ACTING_PROBE_VERSION,
        "verdict": "PASS" if passed else "FAIL",
        "model": ctx["model"], "prompt_format": style_mode,
        "prompt_template": prompt_template,
        "created_at": _acting_now_iso(now_ts), "created_ts": now_ts,
        "job_title": str(job.get("title") or "")[:120],
        "cut_count": len(rows), "cuts": rows,
        "thresholds": {"f0_std_min_semi": getattr(RC, "ACTING_F0_STD_MIN_SEMI", 2.4) if RC else 2.4,
                       "leak_max": 0, "min_cuts": min_cuts,
                       "style_max_chars": getattr(RC, "ACTING_METADATA_STYLE_MAX_CHARS", 80) if RC else 80},
    }
    if not passed:
        probs = ["probe_cut_failed:" + str(r.get("cut_id")) for r in failed] or ["probe_not_enough_cuts"]
        _reason_txt = " ".join(str(x) for r in failed for x in (r.get("reasons") or []))
        _transient = any(_tok in _reason_txt for _tok in ("synth_failed", "HTTP 429", "429", "Timeout", "timed out",
                                                          "asr_failed", "Connection", "Temporary"))
        _old_valid = False
        if _transient and receipt_path.exists():
            try:
                _old = json.loads(receipt_path.read_text(encoding="utf-8"))
                _old_valid = isinstance(_old, dict) and str(_old.get("verdict") or "").upper() == "PASS"
            except Exception:  # noqa: BLE001
                _old_valid = False
        if _old_valid:
            log(f"[acting-probe] ⚠ 일시 장애(429/타임아웃)로 실패 — 기존 유효 영수증 보존: {receipt_path}")
        else:
            try:
                if receipt_path.exists():
                    receipt_path.unlink()      # 실제 불합격(누수·F0 미달 등)이면 옛 영수증도 삭제
            except OSError:
                pass
        _acting_probe_write_fail(fail_path, probs, ctx, rows)
        if _old_valid:
            try:
                _pf = json.loads(fail_path.read_text(encoding="utf-8"))
                _pf["kept_previous_receipt"] = True
                _pf["transient"] = True
                fail_path.write_text(json.dumps(_pf, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass
        log(f"[acting-probe] ❌ 프로브 FAIL — 통과 컷 {len(rows) - len(failed)}/{len(picked)} · 영수증 미발급 (exit 2)")
        return 2
    try:
        if fail_path.exists():
            fail_path.unlink()
    except OSError:
        pass
    tmp = receipt_path.with_name(receipt_path.name + ".tmp")
    tmp.write_text(json.dumps(receipt, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, receipt_path)
    log(f"[acting-probe] ✅ 프로브 PASS — {len(rows)}컷 · model={ctx['model']} · 영수증 {receipt_path}")
    for r in rows:
        log(f"[acting-probe]   - {r.get('cut_id')} f0_std={r.get('f0_std_semi')}반음 · 누수 0 · "
            f"prompt_sha={str(r.get('prompt_sha256'))[:12]}… · {str(r.get('asr_text'))[:50]}")
    return 0


def display_tts_gate(job: dict) -> Optional[dict]:
    """v1.12.0 — display 자막 vs tts_text 규칙 + 폰트 글리프(□) 검사."""
    if DISPLAY_CHECK is None:
        log("[qc] ⚠ check_display_tts_glyph 모듈 없음 — display/tts·글리프 검사를 건너뜁니다")
        return None
    font_path = None
    try:
        fn = str(job.get("sub_font") or "").strip()
        if fn:
            fp = Path(fn).expanduser()
            if not fp.is_absolute():
                fp = FONT_DIR / fn
            if fp.is_file():
                font_path = str(fp)
    except Exception:  # noqa: BLE001
        font_path = None
    try:
        rep = DISPLAY_CHECK.audit_job(job, font_path=font_path,
                                      allow_hangul_numbers=job.get("allow_hangul_numbers") is True)
    except Exception as e:  # noqa: BLE001
        log(f"[qc] ❌ display/tts·글리프 검사 오류 — {type(e).__name__}: {e}")
        return {"verdict": "FAIL", "errors": [{"id": "-", "message": f"display_tts 검사 오류: {e}"}],
                "warnings": [], "counts": {"errors": 1}}
    if rep.get("errors"):
        log(f"[qc] display/tts 검사 verdict=FAIL errors={len(rep.get('errors') or [])} "
            f"glyph_method={rep.get('glyph_method')}")
    elif rep.get("warnings"):
        log(f"[qc] display/tts 검사 verdict=WARN warnings={len(rep.get('warnings') or [])} "
            f"glyph_method={rep.get('glyph_method')}")
    return rep


def _apply_atempo(wav_path: Path, speed: float) -> bool:
    """피치를 유지한 채 속도만 바꾼다(atempo). 실패하면 원본을 그대로 둔다."""
    try:
        speed = float(speed or 1.0)
    except (TypeError, ValueError):
        return False
    if abs(speed - 1.0) < 0.01:
        return True
    tmp = wav_path.with_suffix(".tempo.wav")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_path),
                        "-filter:a", f"atempo={speed:.3f}",
                        "-ar", "24000", "-ac", "1", str(tmp)], capture_output=True, text=True)
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
        tmp.replace(wav_path)
        return True
    if tmp.exists():
        tmp.unlink()
    return False


def _silence_gaps(src: Path, threshold_db: int = -42, min_gap: float = 0.22) -> List[Tuple[float, float]]:
    """무음 구간 목록 — silencedetect 로 찾는다(확정 tighten.py 와 같은 방식)."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(src), "-af",
                        f"silencedetect=noise={threshold_db}dB:d={min_gap}", "-f", "null", "-"],
                       capture_output=True, text=True)
    gaps: List[Tuple[float, float]] = []
    start = None
    for line in (r.stderr or "").splitlines():
        m = re.search(r"silence_start: ([\d.]+)", line)
        if m:
            start = float(m.group(1))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and start is not None:
            gaps.append((start, float(m.group(1))))
            start = None
    return gaps


def tighten_silence(wav_path: Path, max_silence: float = 0.55, threshold_db: int = -42) -> bool:
    """긴 무음만 상한(max_silence)까지 남기고 조인다 — 확정 샘플의 tighten 과 같은 결과.

    앞뒤 무음은 먼저 바짝 자르고, 문장 사이 쉼은 max_silence 보다 긴 것만 max_silence 만큼 남긴다
    (짧은 숨 고르기는 건드리지 않는다). 실패하면 원본을 그대로 둔다.
    """
    try:
        max_silence = max(0.15, float(max_silence or 0.55))
    except (TypeError, ValueError):
        max_silence = 0.55
    dur0 = wav_seconds(wav_path)
    edge = wav_path.with_suffix(".edge.wav")
    # 앞뒤 무음만 바짝 자른다 — 문장 사이 쉼은 아래에서 상한까지만 남긴다.
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_path), "-af",
                        "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB,"
                        "areverse,"
                        "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB,"
                        "areverse",
                        "-ar", "24000", "-ac", "1", str(edge)], capture_output=True, text=True)
    src = wav_path
    if r.returncode == 0 and edge.exists() and edge.stat().st_size > 4000:
        src = edge
    dur = wav_seconds(src)
    if dur <= 0.3:
        if edge.exists():
            edge.unlink()
        return False
    gaps = _silence_gaps(src, threshold_db=threshold_db)
    if not gaps:
        if src is edge:
            edge.replace(wav_path)
        return True
    keep: List[Tuple[float, float]] = []
    cur = 0.0
    for a, b in gaps:
        if a > cur:
            keep.append((cur, min(a, dur)))
        gap = b - a
        keep.append((a, min(b, a + max_silence)) if gap > max_silence else (a, min(b, dur)))
        cur = b
    if cur < dur:
        keep.append((cur, dur))
    parts: List[str] = []
    labels: List[str] = []
    for i, (a, b) in enumerate(keep):
        if b - a <= 0.02:
            continue
        parts.append(f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[a{i}]")
    if not labels:
        if src is edge and edge.exists():
            edge.unlink()
        return False
    fc = ";".join(parts) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=0:a=1[out]"
    tmp = wav_path.with_suffix(".tight.wav")
    r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                        "-filter_complex", fc, "-map", "[out]", "-ar", "24000", "-ac", "1",
                        str(tmp)], capture_output=True, text=True)
    if edge.exists():
        edge.unlink()
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 1000:
        tmp.replace(wav_path)
        log(f"[tts] 무음 상한 {max_silence:.2f}s 적용 ({dur0:.2f}s → {wav_seconds(wav_path):.2f}s)")
        return True
    if tmp.exists():
        tmp.unlink()
    return False


def _wav_slice(src: Path, dst: Path, start: float, end: float) -> bool:
    """WAV 한 토막을 24kHz 모노 PCM 으로 잘라 낸다(일괄 합성 → 컷 분리)."""
    if end <= start + 0.05:
        return False
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src),
                        "-af", f"atrim={start:.3f}:{end:.3f},asetpts=PTS-STARTPTS",
                        "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(dst)],
                       capture_output=True, text=True)
    return r.returncode == 0 and dst.exists() and dst.stat().st_size > 1000


def _batch_text(sc: dict, auto_num: bool) -> str:
    """일괄 합성에 넣을 한 컷의 읽을 말 — 자막(text)은 그대로 두고 음성만 한글 발음으로 바꾼다.

    v1.9.6 — TTS 전용 tts_ko_numerals 로 고유어 수사(한 개·두 명·세 번·스무 살)·유월/시월·소수까지 읽는다.
    """
    raw = str(sc.get("text") or "")
    if sc.get("tts_text"):
        conv, n = tts_numerals(str(sc.get("tts_text")))
        _note_tts_num(n, str(sc.get("tts_text")), conv)
        return conv
    conv, n = tts_numerals(raw)
    if auto_num:
        _note_tts_num(n, raw, conv)
        return conv
    return raw


def batch_groups(scenes: List[dict], audio_specs: List, max_chars: float = 1200) -> List[List[int]]:
    """같은 화자·같은 톤으로 한 번에 읽을 컷 묶음 — 문단 묶음 단위(글자 수 상한).

    넘겨받은 오디오가 있거나, 컷마다 voice/tts_style/speed 를 따로 준 컷은 묶음에서 뺀다
    (그 컷은 기존처럼 그 컷만 따로 합성한다).
    """
    groups: List[List[int]] = []
    cur: List[int] = []
    chars = 0.0

    def flush() -> None:
        nonlocal cur, chars
        if cur:
            groups.append(cur)
        cur, chars = [], 0.0

    for i, sc in enumerate(scenes):
        if i < len(audio_specs) and audio_specs[i]:
            flush()
            continue
        if not (sc.get("text") or "").strip():
            flush()
            continue
        if sc.get("voice") or sc.get("tts_style") or sc.get("speed") not in (None, ""):
            flush()
            continue
        n = float(len(re.sub(r"\s+", "", str(sc.get("text") or ""))))
        if cur and chars + n > max_chars:
            flush()
        cur.append(i)
        chars += n
    flush()
    return groups


def _preset_bgm_default_off(preset: Optional[dict]) -> bool:
    """프리셋이 '기본 BGM 꺼짐'을 선언했는가 — blend_baeksutal_38(bgm_default=none)."""
    if not preset:
        return False
    v = str(preset.get("bgm_default") or "").strip().lower()
    return v in ("none", "off", "silent", "mute") or preset.get("bgm_default_off") is True


def resolve_bgm_track(job: dict, preset: Optional[dict], default_track: str = DEFAULT_BGM) -> str:
    """job['bgm'] 에서 최종 트랙 이름을 고른다 (v1.10.2).

    · 기본값은 예전처럼 default_track(DEFAULT_BGM).
    · bgm_default=none 프리셋(blend_baeksutal_38)은 job 에 명시 트랙이 없거나 기본 트랙·auto 일 때
      BGM 을 끈다("none") — 웹 제작실·태블릿 서버가 기본 트랙을 채워 보내도 꺼진다.
    · 다른 트랙을 명시하면(bgm.track 또는 bgm 문자열) 그대로 존중한다.
    """
    bgm = job.get("bgm")
    if isinstance(bgm, dict):
        raw = str(bgm.get("track") or "").strip()
    elif isinstance(bgm, str):
        raw = bgm.strip()
    else:
        raw = ""
    low = raw.lower()
    if _preset_bgm_default_off(preset) and low in ("", "auto", "default", str(default_track or "").strip().lower()):
        return "none"
    return raw or default_track


def synthesize_batch(scenes: List[dict], audio_specs: List, work: Path, croot: Path,
                     preset: dict, voice: str, style: str, atempo: float, model: str,
                     channel: str, auto_num: bool, tts_clean: bool,
                     min_gap_s: float = 0.10, first_cut_pad_s: float = 0.0) -> Dict[int, Path]:
    """일괄 톤 고정 — 문단 묶음을 1회 합성하고 무음 경계로 컷을 나눈다.

    실패한 묶음은 조용히 넘겨 컷별 합성(기존 경로)으로 되돌린다.
    """
    out: Dict[int, Path] = {}
    try:
        max_sil = _preset_stop_silence(preset)
        thr = int(float(preset.get("tighten_db") or -42))
        max_chars = float(preset.get("batch_max_chars") or 1200)
    except (TypeError, ValueError):
        max_sil, thr, max_chars = float(DEFAULT_STOP_SILENCE), -42, 1200.0
    groups = batch_groups(scenes, audio_specs, max_chars)
    if not groups:
        return out
    log(f"[tts] 일괄 톤 고정 — 컷 {len(scenes)}개를 묶음 {len(groups)}회로 합성합니다"
        f" · stop_silence={max_sil:.2f}s · atempo={float(atempo):.2f} · voice={voice}")
    for gi, idxs in enumerate(groups, 1):
        lines = []
        for i in idxs:
            t = _batch_text(scenes[i], auto_num).strip()
            if not t:
                continue
            if t[-1] not in ".!?。！？…":
                t += "."
            lines.append(t)
        joined = " ".join(lines)
        if not joined.strip():
            continue
        akey = _hash_obj({"v": CACHE_VERSION, "kind": "tts", "batch": len(idxs), "text": joined,
                          "voice": voice, "speed": round(atempo, 3), "engine": "gemini",
                          "model": model, "style": style, "channel": channel, "clean": tts_clean,
                          # v2.2 — API 방식(3.8 speech_metadata / 구 prompt) 태그로 구 3.8 누수 캐시와 분리
                          "tts_api": tts_api_tag(model or None),
                          "temperature": preset.get("temperature"),
                          "stop_silence": round(max_sil, 3), "tighten": round(max_sil, 3), "thr": thr})
        chunk: Optional[Path] = None
        hit = cache_get(croot, "tts", akey)
        if hit:
            chunk = hit["dir"] / "tts.wav"
            log(f"[tts] 묶음 {gi}/{len(groups)} 캐시 재사용 ({hit.get('seconds', 0):.2f}s)")
        else:
            tmp = work / f"tts_batch_{gi:02d}.wav"
            try:
                log(f"[tts] 묶음 {gi}/{len(groups)} 일괄 호출 — 컷 {len(idxs)}개 · {len(joined)}자 · "
                    f"voice={voice} model={model or 'default'}"
                    + (f" temperature={preset.get('temperature'):g}" if preset.get("temperature") is not None else "")
                    + (f" · 연기 지시 {len(style)}자" if style else ""))
                used = synthesize_tts(joined, voice, channel, tmp, trim=False, style=style or None,
                                      speaking_rate=None, gemini_speed=None, model=model or None,
                                      temperature=preset.get("temperature"))
                if used == "gemini":
                    tighten_silence(tmp, max_sil, thr)
                    _apply_atempo(tmp, atempo)
                    if tts_clean:
                        clean_tts_wav(tmp)
                if not (tmp.exists() and tmp.stat().st_size > 1000):
                    raise RuntimeError("빈 오디오")
                cache_put(croot, "tts", akey, {"tts.wav": tmp},
                          {"seconds": round(wav_seconds(tmp), 3), "voice": voice,
                           "speed": round(atempo, 3), "model": model, "batch": len(idxs),
                           "stop_silence": round(max_sil, 3),
                           "text": joined[:400]})
                chunk = croot / "tts" / akey / "tts.wav"
            except Exception as e:  # noqa: BLE001
                log(f"[warn] 일괄 TTS 실패 묶음 {gi}: {type(e).__name__}: {e} → 컷별 합성으로 되돌립니다")
                continue
        if not chunk or not chunk.exists():
            continue
        try:
            # v1.15.0 — 최소 무음 갭(min_gap_s · 기본 0.10s) 이상만 컷 경계로 쓴다(단어 안 진폭 골에 잘림 방지)
            segs = split_by_silence(chunk, len(idxs), min_gap=max(0.02, float(min_gap_s or 0.10)))
        except Exception as e:  # noqa: BLE001
            log(f"[warn] 묶음 {gi} 무음 분리 실패({type(e).__name__}) → 컷별 합성으로 되돌립니다")
            continue
        if not segs or len(segs) != len(idxs) or any((b - a) < 0.15 for a, b in segs):
            log(f"[warn] 묶음 {gi} 분리 구간이 컷 수와 맞지 않아 컷별 합성으로 되돌립니다")
            continue
        ok = 0
        for i, (a, b) in zip(idxs, segs):
            dst = work / f"scene_{i:02d}.wav"
            if _wav_slice(chunk, dst, a, b):
                out[i] = dst
                ok += 1
        log(f"[tts] 묶음 {gi}/{len(groups)} → 컷 {ok}/{len(idxs)}개 분리 "
            + " · ".join(f"{b - a:.2f}s" for a, b in segs[:8]))
    return out


def _audio_graphs(bgm_vol: float) -> Tuple[List[str], List[str]]:
    """(덕킹 그래프, 단순 amix 그래프) — 둘 다 라벨을 정상 분기한다.

    예전 오류: `[nar]` 라벨을 sidechaincompress 입력과 amix 입력에 두 번 썼다 →
    태블릿 ffmpeg 가 `Stream specifier 'nar' matches no streams` 로 죽었다.
    `asplit` 으로 내레이션을 두 갈래로 나눠 준다.
    """
    duck = [
        "[1:a]aresample=48000,volume=1.0,asplit=2[nar][nar_side]",
        f"[2:a]aresample=48000,volume={bgm_vol:.3f}[bg]",
        "[bg][nar_side]sidechaincompress=threshold=0.06:ratio=3:attack=20:release=350[duck]",
        "[nar][duck]amix=inputs=2:duration=first:dropout_transition=0,apad[aout]",
    ]
    plain = [
        "[1:a]aresample=48000,volume=1.0[nar]",
        f"[2:a]aresample=48000,volume={bgm_vol:.3f}[bg]",
        "[nar][bg]amix=inputs=2:duration=first:dropout_transition=0,apad[aout]",
    ]
    return duck, plain


def graph_supported(fc: List[str]) -> bool:
    """이 기기의 ffmpeg 에서 필터그래프가 실제로 돌아가는지 0.3초 무음으로 먼저 검증한다."""
    if not fc:
        return False
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono:d=0.5",
           "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono:d=0.5",
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=0.5",
           "-filter_complex", ";".join(fc), "-map", "[aout]", "-t", "0.3", "-f", "null", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except Exception as e:  # noqa: BLE001
        log(f"[warn] ffmpeg 그래프 점검 실패: {e}")
        return False
    if r.returncode != 0:
        log(f"[warn] ffmpeg 그래프 미지원 → 단순 믹스로 대체: {r.stderr.strip()[-300:]}")
        return False
    return True


def to_wav_24k(src: Path, dst: Path) -> bool:
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ar", "24000", "-ac", "1",
           "-c:a", "pcm_s16le", str(dst)]
    try:
        subprocess.run(cmd, check=True, timeout=300)
        return dst.exists() and dst.stat().st_size > 1000
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 오디오 변환 실패 {src.name}: {e}")
        return False


def dc_remove_pcm16(a: array.array, ch: int, min_lsb: float = DC_REMOVE_MIN_LSB) -> bool:
    """채널별 평균(DC 오프셋)을 빼서 경계 클릭·저역 팝을 없앤다(네이티브 int16 배열 제자리).

    2026-12-30 v1.16.0 — EP21 실측: 컷 경계의 계단 점프(시작 5ms 최대 0.2484 · 끝 5ms 최대 0.1519).
    평균이 1 LSB(1/32768) 이상일 때만 전체를 돌린다 — 깨끗한 컷은 비용 0.
    """
    ch = max(1, int(ch))
    frames = len(a) // ch
    if frames <= 0:
        return False
    changed = False
    for c in range(ch):
        total = sum(a[c::ch])
        mean = total / float(frames)
        if abs(mean) >= float(min_lsb):
            m = int(round(mean))
            for i in range(c, len(a), ch):
                v = a[i] - m
                a[i] = -32768 if v < -32768 else (32767 if v > 32767 else v)
            changed = True
    return changed


def fade_pcm16(data: bytes, params: Tuple[int, int, int],
               fade_in_s: float = FADE_IN_S, fade_out_s: float = FADE_OUT_S) -> bytes:
    """16-bit PCM 앞/뒤를 0부터/0까지 코사인(raised-cosine)으로 열고 닫는다 — 경계 클릭 제거.

    TTS 는 앞뒤 무음을 깎아 쓰기 때문에 첫·마지막 샘플이 0 이 아니다. 그 상태로
    장면을 이어 붙이면 파형이 계단처럼 튀어 '띡' 소리가 난다(2026-12-04 v2 결함).
    선형 램프는 시작점 기울기가 0이 아니라 여전히 꺾여 들리므로, 양끝 기울기가 0인
    `0.5*(1-cos(pi*t))` 곡선을 쓴다(2026-12-04 v6).
    2026-12-30 v1.16.0 — DC(채널 평균) 제거를 먼저 하고, 페이드 인 20ms · 아웃 40ms 기본값.
    페이드 인 램프는 컷의 첫 **유의미한 소리(onset, |v|≥0.02)** 에서 시작한다 —
    TTS 컷이 앞 5ms 무음 뒤 풀어택 계단으로 시작하면(EP21 50/80컷) 램프를 파일 첫 샘플에 건 경우
    5ms 지점 계단이 gain 0.14 로 남아 '치직'이 샜다. 앞 무음을 건너뛰고 onset 에서 gain 0 으로 열면
    계단이 사라지고 첫 샘플·마지막 샘플은 정확히 0 이 된다.
    """
    ch, sw, rate = params
    if sw != 2 or not data:
        return data
    a = array.array("h")
    a.frombytes(data)
    if sys.byteorder != "little":
        a.byteswap()
    dc_remove_pcm16(a, ch)
    n = len(a) // max(1, ch)
    fi = min(n, max(1, int(round(rate * fade_in_s))))
    fo = min(n, max(1, int(round(rate * fade_out_s))))
    onset = 0
    _thr = int(round(0.02 * 32768))
    _found = False
    for _i in range(n):
        _b = _i * ch
        for c in range(ch):
            v = a[_b + c]
            if v >= _thr or v <= -_thr:
                _found = True
                break
        if _found:
            onset = _i
            break
    if not _found:
        onset = 0                      # 통째로 조용한 컷 — 그대로 0 에서 시작
    fi = min(fi, n - onset)
    for j in range(fi):  # 0 → 1 (onset 에서 gain 0)
        i = onset + j
        g = 0.5 * (1.0 - math.cos(math.pi * j / float(fi)))
        for c in range(ch):
            jj = i * ch + c
            a[jj] = int(a[jj] * g)
    for k in range(fo):  # 마지막 샘플이 정확히 0
        i = n - 1 - k
        g = 0.5 * (1.0 - math.cos(math.pi * k / float(fo)))
        for c in range(ch):
            j = i * ch + c
            a[j] = int(a[j] * g)
    if sys.byteorder != "little":
        a.byteswap()
    return a.tobytes()


def append_silence(wav_path: Path, seconds: float) -> bool:
    """wav 뒤에 무음을 초 단위로 붙인다(엔딩 여운). 형식은 그대로 유지한다."""
    if seconds <= 0 or not wav_path.exists():
        return False
    try:
        with wave.open(str(wav_path), "rb") as wf:
            params = (wf.getnchannels(), wf.getsampwidth(), wf.getframerate())
            data = wf.readframes(wf.getnframes())
        ch, sw, rate = params
        silence = b"\x00" * int(round(rate * seconds)) * max(1, ch) * max(1, sw)
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(ch)
            wf.setsampwidth(sw)
            wf.setframerate(rate)
            wf.writeframes(data + silence)
        return True
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 엔딩 무음 붙이기 실패: {e}")
        return False


def concat_wavs(paths: List[Optional[Path]], out: Path,
                scenes: Optional[List[dict]] = None, min_scene: float = 2.0,
                first_pad_s: float = 0.0) -> List[float]:
    """장면별 WAV 를 순서대로 이어 붙이고 장면별 길이(초)를 돌려준다.

    각 장면 앞에는 SCENE_LEAD 만큼의 무음을 먼저 넣는다 — 장면이 바뀐 지점에서
    파형이 정확히 0으로 평평하게 있다가 목소리가 코사인 램프로 열린다.
    돌려주는 길이는 **앞 무음까지 포함한 실제 장면 길이**라서, 렌더 쪽
    `d = aud_len + SCENE_TAIL` 이 오디오 타임라인과 1샘플도 어긋나지 않는다.

    v1.9.6 (2026-12-23) — wav 가 없는 무음 컷(연출용 무음 비트)도 영상과 같은 길이
    (max(min_scene, round(scene.seconds,2))) 만큼의 무음을 narration 에 넣는다.
    예전에는 lens 0.0 으로 건너뛰어 그 장면 초만큼 이후 음성이 통째로 밀렸다(EP14 S16 재발 경로).

    v1.16.0 (2026-12-30) — 3대 재발방지 ①: 유효 WAV 컷마다 fade_pcm16(DC 제거 + 코사인 페이드
    20/40ms) 위에 **순수 0 무음 패드(앞 EDGE_PAD_PRE_S 15ms · 뒤 EDGE_PAD_POST_S 30ms)** 를
    더 붙여 경계 계단 클릭을 이중으로 막는다. 조립 뒤 narration PCM 의 컷 경계를 실측해
    LAST_CONCAT_EDGE_REPORT(경계 클릭 리포트)에 남긴다.
    """
    global LAST_CONCAT_EDGE_REPORT
    lens: List[float] = []
    frames_all = b""
    params = None
    spans: List[tuple] = []              # (index, id, start_frame, end_frame) — 경계 클릭 실측용
    cursor = 0                           # frames_all 에 지금까지 들어간 프레임 수

    def _sid(i: int) -> str:
        if scenes is not None and i < len(scenes) and isinstance(scenes[i], dict):
            return str(scenes[i].get("id") or f"scene {i + 1}")
        return f"scene {i + 1}"

    # 기준 WAV 파라미터를 먼저 찾는다 — 무음 컷 패딩은 wav 가 하나도 없을 때도 필요하다
    for p in paths:
        if p:
            try:
                with wave.open(str(p), "rb") as wf:
                    params = (wf.getnchannels(), wf.getsampwidth(), wf.getframerate())
                    break
            except Exception:  # noqa: BLE001
                continue
    if params is None:
        params = (1, 2, 24000)          # TTS 기본 규격(모노 16bit 24kHz)

    def _silent_dur(i: int) -> float:
        base = 4.5
        if scenes is not None and i < len(scenes) and isinstance(scenes[i], dict):
            try:
                base = float(scenes[i].get("seconds") or 0) or 4.5
            except (TypeError, ValueError):
                base = 4.5
        return max(min_scene, round(base, 2)) if min_scene else round(base, 2)

    def _pad_silence(i: int, why: str) -> None:
        nonlocal frames_all, cursor
        ch0, sw0, rate0 = params
        bpf0 = max(1, ch0) * max(1, sw0)
        dur = _silent_dur(i)
        n_sil = int(round(rate0 * dur))
        frames_all += b"\x00" * (n_sil * bpf0)
        cursor += n_sil
        lens.append(max(0.0, dur - SCENE_TAIL))     # 렌더 d = a + SCENE_TAIL = dur (비디오와 일치)
        log(f"[audio] scene {i + 1} 무음 패딩 {dur:.2f}s — {why}")

    for i, p in enumerate(paths):
        if not p:
            _pad_silence(i, "wav 없음(무음 컷)")
            continue
        try:
            with wave.open(str(p), "rb") as wf:
                params = wf_params = (wf.getnchannels(), wf.getsampwidth(), wf.getframerate())
                ch, sw, rate = wf_params
                n = wf.getnframes()
                data = fade_pcm16(wf.readframes(n), wf_params)
                bpf = max(1, ch) * max(1, sw)  # 한 프레임 바이트 수
                lead_s = SCENE_LEAD + (max(0.0, float(first_pad_s or 0.0)) if i == 0 else 0.0)
                lead_n = int(round(rate * lead_s))
                pre_n = int(round(rate * EDGE_PAD_PRE_S))
                post_n = int(round(rate * EDGE_PAD_POST_S))
                tail_n = int(round(rate * SCENE_TAIL))
                lead = b"\x00" * lead_n * bpf
                pre_pad = b"\x00" * pre_n * bpf
                post_pad = b"\x00" * post_n * bpf
                tail = b"\x00" * tail_n * bpf
                data_start = cursor + lead_n + pre_n
                spans.append((i, _sid(i), data_start, data_start + n))
                cursor += lead_n + pre_n + n + post_n + tail_n
                lens.append(lead_s + EDGE_PAD_PRE_S + n / float(rate) + EDGE_PAD_POST_S)
                # 장면 앞 무음(SCENE_LEAD) + 순수 0 패드 + 본문 + 순수 0 패드 + 장면 사이 여유(SCENE_TAIL)
                frames_all += lead + pre_pad + data + post_pad + tail
        except Exception as e:  # noqa: BLE001
            log(f"[warn] WAV 읽기 실패 {p.name}: {e}")
            _pad_silence(i, "wav 읽기 실패 → 무음 패딩")
    if frames_all:
        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(params[0])
            wf.setsampwidth(params[1])
            wf.setframerate(params[2])
            wf.writeframes(frames_all)
    # ── v1.16.0 — 조립 직후 경계 클릭 실측(보정이 실제로 먹었는지 검증) ──
    LAST_CONCAT_EDGE_REPORT = {}
    if spans and frames_all:
        try:
            import longform_qc as _lqc_e
            if hasattr(_lqc_e, "audio_edge_report_from_pcm"):
                a_rep = array.array("h")
                a_rep.frombytes(frames_all)
                if sys.byteorder != "little":
                    a_rep.byteswap()
                LAST_CONCAT_EDGE_REPORT = _lqc_e.audio_edge_report_from_pcm(
                    a_rep, params[0], params[2], spans, stage="post_concat",
                    meta={"fade_in_ms": round(FADE_IN_S * 1000.0, 1), "fade_out_ms": round(FADE_OUT_S * 1000.0, 1),
                          "pad_pre_ms": round(EDGE_PAD_PRE_S * 1000.0, 1),
                          "pad_post_ms": round(EDGE_PAD_POST_S * 1000.0, 1), "dc_remove": True})
                _erc = LAST_CONCAT_EDGE_REPORT.get("counts") or {}
                log(f"[audio-edge] 보정 후 경계 실측 {_erc.get('checked', 0)}컷 → {LAST_CONCAT_EDGE_REPORT.get('status')} "
                    f"(클릭 {_erc.get('click', 0)} · max first_jump {_erc.get('max_first_jump', 0)} · "
                    f"max last_jump {_erc.get('max_last_jump', 0)} · max end_abs {_erc.get('max_last_abs', 0)} · "
                    f"fade {FADE_IN_S * 1000:.0f}/{FADE_OUT_S * 1000:.0f}ms · pad {EDGE_PAD_PRE_S * 1000:.0f}/{EDGE_PAD_POST_S * 1000:.0f}ms)")
                for r in (LAST_CONCAT_EDGE_REPORT.get("detected") or [])[:12]:
                    log(f"[audio-edge] ❌ [{r.get('id')}] 경계 클릭 — first_jump {r.get('first_jump')} · "
                        f"last_jump {r.get('last_jump')} · end_abs {r.get('last_abs')}")
        except Exception as e:  # noqa: BLE001
            log(f"[audio-edge] ⚠ 경계 실측 생략: {type(e).__name__}: {e}")
    return lens


# ──────────────────────── 숫자 → 한글 발음 (TTS용) ────────────────────────
#   자막은 원문 숫자를 그대로 두고, **음성만** 읽기 좋은 한글로 바꾼다.
#   예: 8,200만 원 → 팔천이백만 원 / 23,000원 → 이만 삼천 원 / 8.4% → 팔 점 사 퍼센트
#       1,000~1,200원 → 천에서 천이백 원 / 17년 → 십칠 년 / 4대 → 사 대
_SINO_DIGIT = ("", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구")
_SINO_SMALL = ("", "십", "백", "천")
_SINO_BIG = ("", "만", "억", "조", "경")
# 숫자 뒤에 붙어 읽히는 단위(긴 것부터 정규식에 넣는다) → 실제로 읽을 말
_UNIT_READ = {
    "킬로그램": "킬로그램", "킬로미터": "킬로미터", "센티미터": "센티미터", "페이지": "페이지",
    "퍼센트": "퍼센트", "개월": "개월", "마리": "마리", "프로": "프로",
    "원": "원", "년": "년", "월": "월", "일": "일", "시": "시", "분": "분", "초": "초",
    "개": "개", "명": "명", "대": "대", "곳": "곳", "평": "평", "층": "층", "호": "호",
    "번": "번", "도": "도", "배": "배", "%": "퍼센트", "℃": "도",
    "kg": "킬로그램", "km": "킬로미터", "cm": "센티미터",
}
_UNIT_ALT = "|".join(sorted((re.escape(k) for k in _UNIT_READ), key=len, reverse=True))
_NUM = r"\d[\d,]*(?:\.\d+)?"
_BIG_ALT = "만|억|조"


def _read_group4(g: str) -> str:
    """4자리 이하 한 묶음 → 천/백/십 읽기(앞의 '일'은 생략)."""
    out: List[str] = []
    n = len(g)
    for idx, ch in enumerate(g):
        d = ord(ch) - 48
        if d <= 0 or d > 9:
            continue
        pos = n - 1 - idx
        if d == 1:
            out.append(_SINO_SMALL[pos] if pos > 0 else "일")
        else:
            out.append(_SINO_DIGIT[d] + _SINO_SMALL[pos])
    return "".join(out)


def _sino_int(digits: str) -> str:
    """정수 문자열 → 한자어 읽기(만·억 묶음 사이만 띄어 쓴다)."""
    digits = (digits or "").lstrip("0")
    if not digits:
        return "영"
    groups: List[str] = []
    while digits:
        groups.append(digits[-4:])
        digits = digits[:-4]
    parts: List[str] = []
    for i in range(len(groups) - 1, -1, -1):
        g = groups[i]
        try:
            if int(g) == 0:
                continue
        except ValueError:
            continue
        read = _read_group4(g)
        if not read:
            continue
        big = _SINO_BIG[i] if i < len(_SINO_BIG) else ""
        if big and read == "일":      # 10000 → 만, 100000000 → 억
            read = ""
        parts.append(read + big)
    return " ".join(parts) if parts else "영"


def _sino_number(num: str) -> str:
    """콤마·소수 포함 숫자 하나 → 한글 읽기."""
    num = (num or "").replace(",", "")
    if "." in num:
        ip, _, dp = num.partition(".")
        dec = " ".join(_SINO_DIGIT[int(c)] if c.isdigit() else c for c in dp if c)
        return f"{_sino_int(ip)} 점 {dec}" if dec else _sino_int(ip)
    return _sino_int(num)


def ko_num_to_tts(text: str) -> str:
    """문장 속 아라비아 숫자를 TTS가 읽기 좋은 한글 발음으로 바꿔 돌려준다.

    · 자막용 원문은 건드리지 않는다(호출하는 쪽이 자막은 sc["text"] 를 쓴다).
    · 날짜·전화번호처럼 하이픈으로 이어진 숫자, 영문에 붙은 숫자(K5·1080p), 버전(1.2.0)은 그대로 둔다.
    · 어떤 경우에도 예외를 밖으로 던지지 않는다(실패하면 원문 반환).
    """
    if not text:
        return text
    try:
        s = str(text)
        saved: List[str] = []

        def _keep(m) -> str:
            saved.append(m.group(0))
            return "\x00" + chr(65 + (len(saved) - 1) % 26) + "\x00"

        # 1) 하이픈 숫자(날짜 2026-12-05 · 전화 010-1234-5678)는 보호
        s = re.sub(r"(?<![\d.])\d{1,6}(?:-\d{1,6})+", _keep, s)

        # 2) 범위: 1,000~1,200원 / 1,200원~1,500원 → 천에서 천이백 원
        def _range(m) -> str:
            a, b = m.group(1), m.group(3)
            ua, ub = m.group(2) or "", m.group(4) or ""
            ua = _UNIT_READ.get(ua, ua)
            u = _UNIT_READ.get(ub or ua, ub or ua)
            head = _sino_number(a) + (f" {ua}" if ua else "")
            return f"{head}에서 {_sino_number(b)}" + (f" {u}" if u else "")

        s = re.sub(rf"(?<![\w.])({_NUM})(?:\s*({_UNIT_ALT}))?\s*[~∼〜]\s*"
                   rf"({_NUM})(?:\s*({_UNIT_ALT}))?", _range, s)

        # 3) 숫자 (+만/억/조) (+단위)
        def _num_unit(m) -> str:
            n, big, u = m.group(1), m.group(2) or "", m.group(3) or ""
            read = _sino_number(n)
            if big:
                read += big                      # 8,200만 → 팔천이백만
            if u:
                read += " " + _UNIT_READ.get(u, u)
            return read

        s = re.sub(rf"(?<![A-Za-z0-9_.])({_NUM})(?:\s*({_BIG_ALT}))?(?:\s*({_UNIT_ALT}))?"
                   rf"(?![A-Za-z0-9_])(?!\.\d)", _num_unit, s)

        # 4) 보호해 둔 하이픈 숫자 복원
        for i, raw in enumerate(saved):
            s = s.replace("\x00" + chr(65 + i % 26) + "\x00", raw)
        return s
    except Exception as e:  # noqa: BLE001 — 숫자 변환 실패로 렌더를 죽이지 않는다
        log(f"[warn] 숫자 변환 생략: {type(e).__name__}: {e}")
        return text


# ──────────────────────────── 장면 캐시 (LRU) ────────────────────────────
def cache_root(job: dict) -> Path:
    raw = str(job.get("cache_dir") or os.environ.get("LONGFORM_CACHE_DIR") or "~/longform_cache")
    return Path(raw).expanduser()


def _hash_obj(obj) -> str:
    return hashlib.sha1(json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)
                        .encode("utf-8")).hexdigest()[:20]


# ════════════════════════════════════════════════════════════════════════════
# v1.17.0-track1 (2026-12-30) A1 — TTS 캐시 키(speed 분리 · v3) + legacy 키(v1.16 이하)
# ════════════════════════════════════════════════════════════════════════════
TTS_KEY_VERSION_SPLIT = 3


def tts_cache_keys_a1(tts_src, sc_voice, sc_style, sc_engine, sc_model, sc_preset_mode, preset,
                      style_mode, channel, tts_clean, sc_speed):
    """A1 — (새 키, legacy 키). 새 키에는 speed 가 들어가지 않는다(atempo 는 캐시 히트 후 파생 WAV).

    legacy 키는 v1.16 이하의 페이로드(speed 포함 · v=CACHE_VERSION)와 동일해야 기존 캐시를 그대로 쓴다.
    """
    base = {"v": TTS_KEY_VERSION_SPLIT, "kind": "tts", "text": tts_src, "voice": sc_voice,
            "engine": sc_engine or "auto", "style": sc_style, "channel": channel,
            "clean": tts_clean, "model": sc_model,
            "tts_api": tts_api_tag(sc_model or None),
            "style_mode": style_mode,
            "temperature": preset.get("temperature") if sc_preset_mode and preset else None,
            "stop_silence": round(_preset_stop_silence(preset) if sc_preset_mode else 0.0, 3),
            "tighten": round(float(preset.get("tighten_max_s") or 0) if sc_preset_mode else 0, 3),
            "speed_split": 1}
    akey = _hash_obj(base)
    leg = {k: v for k, v in base.items() if k != "speed_split"}
    leg["v"] = CACHE_VERSION
    leg["speed"] = round(float(sc_speed), 3)
    return akey, _hash_obj(leg)


def _spec_hash(spec: str) -> str:
    return hashlib.sha1(str(spec).encode("utf-8")).hexdigest()[:20] if spec else ""


# ── IMG_FP_PATCH (2026-12-10, longform_qc v2.0.0 규칙 5) ──────────────────
#   캐시 키가 이미지 '경로' 기준이라 이미지 내용만 바꾸면 옛 클립이 재사용됐다.
#   이미지 지문(크기·mtime·앞 64KB sha1)으로 그 장면 캐시를 자동 무효화한다.
def _img_path(spec):
    s = str(spec or "").strip()
    if not s or s.startswith(("ai:", "data:", "http://", "https://")):
        return None
    try:
        return Path(s).expanduser()
    except Exception:  # noqa: BLE001
        return None


def _img_fp(spec) -> str:
    """이미지 지문 — 없거나 원격·인라인 이미지면 빈 문자열."""
    p = _img_path(spec)
    if not p or not p.is_file():
        return ""
    try:
        st = p.stat()
        h = hashlib.sha1()
        with open(p, "rb") as f:
            h.update(f.read(65536))
        return f"{st.st_size}:{int(st.st_mtime)}:{h.hexdigest()[:16]}"
    except Exception:  # noqa: BLE001
        return ""


def wav_seconds(p: Path) -> float:
    try:
        with wave.open(str(p), "rb") as wf:
            return wf.getnframes() / float(wf.getframerate() or 1)
    except Exception:  # noqa: BLE001
        return 0.0


def cache_get(root: Path, kind: str, key: str) -> Optional[dict]:
    """캐시 항목을 찾는다(없거나 파일이 깨졌으면 None). 쓰인 항목은 mtime 을 갱신해 LRU 로 남긴다."""
    d = root / kind / key
    meta = d / "meta.json"
    if not meta.exists():
        return None
    try:
        m = json.loads(meta.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    need = ["tts.wav"] if kind == "tts" else ["scene.mp4"]
    for f in need:
        p = d / f
        if not (p.exists() and p.stat().st_size > 100):
            return None
    try:
        os.utime(meta, None)
    except Exception:  # noqa: BLE001
        pass
    if RC is not None:
        try:
            RC.manifest_touch(root, kind, key)
        except Exception:  # noqa: BLE001
            pass
    if kind == "scene":
        _rel_thumb = d / "thumb.png"
        if _rel_thumb.exists():
            m.setdefault("thumb", str(_rel_thumb))
    m["dir"] = d
    return m


def cache_put(root: Path, kind: str, key: str, files: dict, meta: dict) -> dict:
    """캐시 항목 저장 — files{이름: 원본경로}는 디렉터리로 복사하고 meta.json 을 쓴다."""
    d = root / kind / key
    try:
        d.mkdir(parents=True, exist_ok=True)
        for name, src in (files or {}).items():
            dst = d / name
            try:
                if Path(src).resolve() != dst.resolve():
                    shutil.copyfile(src, dst)
            except Exception as e:  # noqa: BLE001
                log(f"[warn] 캐시 저장 실패 {name}: {e}")
        m = dict(meta or {})
        m["files"] = list((files or {}).keys()) or ["scene.mp4"]
        m["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        # v1.14.0 — meta.json 원자 쓰기(tmp → os.replace). 동시 워커·재시작에도 반쯤 쓴 JSON 이 남지 않는다.
        _mp = d / "meta.json"
        _mtmp = d / f".meta.{os.getpid()}.tmp.json"
        _mtmp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        os.replace(str(_mtmp), str(_mp))
        if RC is not None:
            try:
                _sz = sum(f.stat().st_size for f in d.glob("*") if f.is_file())
                RC.manifest_register(root, kind, key, f"{kind}/{key}", size_bytes=_sz,
                                     pinned_by=_ACTIVE_PIN_JOB, notes={"files": m.get("files")})
            except Exception:  # noqa: BLE001
                pass
        m["dir"] = d
        return m
    except Exception as e:  # noqa: BLE001
        log(f"[warn] 캐시 기록 실패: {e}")
        return dict(meta or {})


def prune_cache(root: Path, max_entries: int, max_bytes: int, keep: Optional[set] = None) -> None:
    """최근 max_entries 개·max_bytes 이하만 남기고 오래된 항목을 지운다(디스크 보호).

    keep 에 든 키(지금 렌더 중인 장면·TTS)는 절대 지우지 않는다 — 조각을 지운 뒤
    이어 붙이면 합성이 실패하기 때문이다.
    """
    keep = keep or set()
    removed = 0
    for kind in ("tts", "scene"):
        base = root / kind
        if not base.is_dir():
            continue
        entries = []
        try:
            for d in base.iterdir():
                if not d.is_dir():
                    continue
                try:
                    size = sum(f.stat().st_size for f in d.glob("*") if f.is_file())
                    meta = d / "meta.json"
                    mt = meta.stat().st_mtime if meta.exists() else d.stat().st_mtime
                except Exception:  # noqa: BLE001
                    continue
                entries.append((mt, size, d))
        except Exception:  # noqa: BLE001
            continue
        entries.sort(key=lambda x: x[0], reverse=True)      # 최근 사용이 앞
        total = 0
        for idx, (mt, size, d) in enumerate(entries):
            if d.name in keep:
                total += size
                continue
            if idx < max_entries and total + size <= max_bytes:
                total += size
                continue
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    if removed:
        log(f"[cache] 오래된 항목 {removed}개 정리(상한 {max_entries}장면 / {max_bytes // 1048576}MB)")


def _sprite_diff_box(im_a: Image.Image, im_b: Image.Image, thr: int = 16) -> Optional[tuple]:
    """v1.9.5 — 두 RGBA 스프라이트가 다른 영역의 bbox (PIL만 사용 · 표정별 리깅 정합성 검사용).

    크기가 다르면 None. 똑같은 그림이면 bbox 가 None 이다.
    """
    try:
        if im_a.size != im_b.size:
            return None
        mask = None
        for ch in ImageChops.difference(im_a, im_b).split():
            c = ch.point(lambda v, t=thr: 255 if v > t else 0)
            mask = c if mask is None else ImageChops.lighter(mask, c)
        return mask.getbbox() if mask is not None else None
    except Exception:  # noqa: BLE001
        return None


def _box_within(box: Optional[tuple], outer: Optional[tuple], margin: int) -> bool:
    """box 가 outer 를 margin 만큼 넓힌 범위 안에 들어오는지."""
    if not box or not outer:
        return False
    x0, y0, x1, y1 = box
    ox0, oy0, ox1, oy1 = outer
    return (x0 >= ox0 - margin and y0 >= oy0 - margin
            and x1 <= ox1 + margin and y1 <= oy1 + margin)


def _char_signature(cs: dict, cid: str, hide: bool) -> dict:
    """장면 캐시 키에 넣을 캐릭터 지문 — 쓰인 파츠·크기·배치가 같아야 같은 조각이다."""
    if hide:
        return {"none": True, "id": cid}
    return dict((cs or {}).get("sig") or {})



def burn_subtitles(video_parts: List[Path], metas: List[dict], out_path: Path,
                   w: int, h: int, fps: int, font_path: Path, speaker_color,
                   sub_scale: float, hl_numbers: bool, theme=None, spk_overrides=None) -> Optional[Path]:
    """자막이 없는 장면 클립들에 **지금 대사로 자막만** 입혀 하나의 영상으로 만든다.

    자막 문구는 장면 안에서 몇 초씩 그대로이므로 덩어리(문구)가 바뀕 때만 판을 새로 그리고,
    프레임마다는 합성만 한다(상태 변화 시점만 그리기). 디코드 → 합성 → 인코딩을 한 번에 흘린다.
    base_cache/reuse_base 의 '자막만 교체'가 바로 이 함수다 — TTS·배경·캐릭터를 다시 그리지 않는다.
    """
    if not video_parts:
        return None
    list_txt = out_path.with_suffix(".concat.txt")
    list_txt.write_text("".join(f"file '{p}'\n" for p in video_parts), encoding="utf-8")
    tmp = out_path.with_suffix(".tmp.mp4")
    frame_size = w * h * 3
    dec = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                            "-i", str(list_txt), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-an"] + _enc_vargs() +
                           ["-movflags", "+faststart", str(tmp)], stdin=subprocess.PIPE)
    t0 = time.time()
    done = 0
    log(f"[base] 자막만 다시 입힙니다 ({len(metas)}장면 · {w}x{h}@{fps} · encode_speed={ENCODE_SPEED})")
    try:
        for meta in metas:
            chunks = meta.get("chunks") or []
            nf = int(meta.get("frames") or 0)
            tail = int(meta.get("tail") or 0)
            dur = float(meta.get("dur") or 0) or 1.0
            speaker = str(meta.get("speaker") or "")
            _w = meta.get("weights") or [float(max(1, len(c))) for c in chunks]
            cw_tot = sum(_w) or 1.0
            layers: Dict[int, tuple] = {}
            for f in range(nf + tail):
                buf = dec.stdout.read(frame_size) if dec.stdout else b""
                if len(buf) < frame_size:
                    break
                frame = Image.frombytes("RGB", (w, h), buf)
                if chunks and meta.get("sub", True) and dur > 0:
                    t = (nf - 1) / fps if f >= nf else f / fps
                    idx, acc = 0, 0.0
                    pos = t / dur * cw_tot
                    for _wc in _w:
                        acc += _wc
                        if pos <= acc:
                            break
                        idx += 1
                    idx = min(idx, len(chunks) - 1)
                    lay = layers.get(idx)
                    if lay is None:
                        lay = subtitle_layer(chunks[idx], font_path, w, h, speaker,
                                             speaker_color, sub_scale, hl_numbers,
                                             meta.get("style"), role=meta.get("role"),
                                             theme=theme, spk_overrides=spk_overrides)
                        layers[idx] = lay or (None, 0, 0)
                    if lay and lay[0] is not None:
                        frame = composite_region(frame, lay[0], (lay[1], lay[2]))
                if enc.stdin:
                    enc.stdin.write(frame.tobytes())
                done += 1
                if done % 100 == 0:
                    log(f"[base] 자막 합성 {done}프레임 ({time.time() - t0:.0f}s)")
    finally:
        if dec.stdout:
            try:
                dec.stdout.close()
            except Exception:  # noqa: BLE001
                pass
        dec.wait()
        if enc.stdin:
            try:
                enc.stdin.close()
            except Exception:  # noqa: BLE001
                pass
        rc = enc.wait()
    if rc != 0 or not tmp.exists() or tmp.stat().st_size < 1000:
        log(f"[base] ❌ 자막 합성 실패 rc={rc}")
        return None
    shutil.move(str(tmp), str(out_path))
    log(f"[base] 자막 합성 완료 {done}프레임 · {time.time() - t0:.1f}초")
    return out_path


# ──────────────────────────── 본체 ────────────────────────────
# ════════════════════════════════════════════════════════════════════════════
# v1.11.0 (2026-12-26) — 0원 코드 입(2단 고정) · 코드 눈 깜빡임
#   v1.17.0-track1 (2026-12-30) B4 — half(3단 입) 잔재 완전 제거. 입은 닫힘↔열림 2단 고정.
#     · mouth_half 생성/참조 경로 없음 · 레거시 *_mouth_half 파일은 무시+WARN
#     · 코드 눈 깜빡임 — 정적 *_blink_*.png 대신 기본 코드 모드(명시적 레거시 플래그만 구방식)
# ════════════════════════════════════════════════════════════════════════════
_MOUTH_OFF_VALS = ("0", "false", "off", "none", "no", "아니오")
_BLINK_LEGACY_VALS = ("legacy", "png", "legacy_png", "image", "static", "레거시")


def _norm_closed_patch(raw) -> Optional[dict]:
    """B5 — 수동 감은눈 패치 옵션 정식화: 경로(str) 또는 dict(경로+좌표/박스 보정).

    · "path.png"                              — 상자 크기(bw x bh)로 리사이즈해 그대로 사용
    · {"path"|"src": ..., "dx":p, "dy":p}       — 패치 위치 미세 보정(px)
    · {"path": ..., "x_ratio", "y_ratio", "w_ratio", "h_ratio"} — 좌표 직접 지정(상자 대체)
    반환: {"path": str, "dx": float, "dy": float, "box": (x_ratio,y_ratio,w_ratio,h_ratio)|None} 또는 None.
    """
    if not raw:
        return None
    if isinstance(raw, str):
        p = raw.strip()
        return {"path": p, "dx": 0.0, "dy": 0.0, "box": None} if p else None
    if isinstance(raw, dict):
        p = str(raw.get("path") or raw.get("src") or raw.get("image") or "").strip()
        if not p:
            return None
        box = None
        if all(raw.get(k) not in (None, "") for k in ("x_ratio", "y_ratio", "w_ratio", "h_ratio")):
            try:
                box = (float(raw["x_ratio"]), float(raw["y_ratio"]),
                       float(raw["w_ratio"]), float(raw["h_ratio"]))
            except (TypeError, ValueError):
                box = None
        try:
            dx = float(raw.get("dx") or raw.get("offset_x") or 0.0)
            dy = float(raw.get("dy") or raw.get("offset_y") or 0.0)
        except (TypeError, ValueError):
            dx = dy = 0.0
        return {"path": p, "dx": dx, "dy": dy, "box": box}
    return None


def _blink_is_legacy(job: dict, spec: dict) -> bool:
    """명시적 레거시 플래그만 구방식(정적 *_blink_*.png) 허용 — 그 외에는 코드 모드."""
    for k in ("legacy", "legacy_png", "legacy_blink_png"):
        if spec.get(k) is True:
            return True
        if job.get(k) is True:
            return True
    for k in ("blink_mode", "mode"):
        if str(spec.get(k) or "").strip().lower() in _BLINK_LEGACY_VALS:
            return True
    if str(job.get("blink_mode") or "").strip().lower() in _BLINK_LEGACY_VALS:
        return True
    return False


def _blink_box_px(spec: dict, W: int, H: int) -> Optional[Tuple[int, int, int, int]]:
    """눈 상자 스펙(x_ratio·y_ratio·w_ratio·h_ratio) → 프레임 px (x, y, w, h)."""
    try:
        wr, hr = spec.get("w_ratio"), spec.get("h_ratio")
        if wr in (None, "") or hr in (None, ""):
            return None
        xr = float(spec.get("x_ratio") if spec.get("x_ratio") is not None else 0.0)
        yr = float(spec.get("y_ratio") if spec.get("y_ratio") is not None else 0.0)
        bw = max(8, int(round(W * float(wr))))
        bh = max(8, int(round(H * float(hr))))
    except (TypeError, ValueError):
        return None
    bx = int(round(W * xr))
    by = int(round(H * yr))
    bx = max(0, min(max(0, W - bw), bx))
    by = max(0, min(max(0, H - bh), by))
    return bx, by, bw, bh


def _norm_blink_spec(raw) -> Optional[dict]:
    """scene 의 `blink`/`blink_box` → 상자 dict ({x_ratio,y_ratio,w_ratio,h_ratio,...})."""
    if isinstance(raw, dict):
        return raw if (raw.get("w_ratio") not in (None, "") and raw.get("h_ratio") not in (None, "")) else None
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        try:
            return {"x_ratio": float(raw[0]), "y_ratio": float(raw[1]),
                    "w_ratio": float(raw[2]), "h_ratio": float(raw[3])}
        except (TypeError, ValueError):
            return None
    return None


def _codify_scene_parts(parts_prep: List[dict], part_specs: List[dict], sc: dict, idx: int,
                        dur: float, nframes: int, tailf: int, fps: int,
                        bg_img, blinks: List[Tuple[float, float]], W: int, H: int,
                        job: dict) -> Tuple[List[dict], dict]:
    """장면 parts 에 2단(닫힘↔열림) 입·코드 눈 깜빡임을 반영한다 (v1.17.0-track1 B4 · half 폐지).

    · mouth : 3단(half) 생성 없음 — 파츠가 가진 열림 variant 를 그대로 쓰는 2단 고정.
      QC 행(two_state=True · half_frames=[])만 남긴다.
    · blink : 기본 코드 모드 — part 상자 안의 base 이미지에서 눈을 찾아 v2 감은 눈 패치(2단 하드 스냅 ·
      반감음 0프레임)를 만들고 blink_times(dur) 시간표(또는 spec["times"])로 variant 를 만든다.
      명시적 레거시 플래그(_blink_is_legacy)일 때만 준비된 PNG variant 를 그대로 쓴다.
      closed_patch(경로/좌표) 수동 옵션은 B5 — 눈 검출 실패 시 감은눈 패치를 대체한다.
    반환: (parts_prep, report) — report = {"mouth": [...], "blink": [...], ...}
    """
    rep: Dict[str, list] = {"mouth": [], "blink": []}
    if WFX is None or not hasattr(WFX, "make_code_blink"):
        return parts_prep, rep
    sid = str(sc.get("id") or f"scene {idx + 1}")
    total_frames = max(1, nframes + tailf)
    specs = [sp for sp in (part_specs or []) if isinstance(sp, dict)]
    specs_by_tag: Dict[str, dict] = {}
    for sp in specs:
        specs_by_tag.setdefault(str(sp.get("id") or sp.get("name") or "part"), sp)
    blink_spec = specs_by_tag.get("blink")
    if blink_spec is None:
        blink_spec = _norm_blink_spec(sc.get("blink")) or _norm_blink_spec(sc.get("blink_box"))
    out_parts: List[dict] = []

    def _t_of_frame(f: int) -> float:
        return (f if f < nframes else max(0, nframes - 1)) / float(fps)

    def _build_code_blink(spec: dict) -> Optional[Tuple[dict, dict]]:
        # B5 — closed_patch 수동 옵션(경로/좌표) 정식 지원: 상자 대체 좌표 또는 패치 이미지
        _cp = _norm_closed_patch(spec.get("closed_patch") or sc.get("closed_patch"))
        _cp_box = None
        if _cp and _cp.get("box"):
            _cp_box = _blink_box_px({"x_ratio": _cp["box"][0], "y_ratio": _cp["box"][1],
                                     "w_ratio": _cp["box"][2], "h_ratio": _cp["box"][3]}, W, H)
        _spec_box = _blink_box_px(spec, W, H)
        box = _cp_box or _spec_box      # B5 — closed_patch 좌표(x/y/w/h_ratio)가 상자 대체(수동 우선)
        if box is None or bg_img is None:
            return None
        bx, by, bw, bh = box
        crop = bg_img.crop((bx, by, bx + bw, by + bh)).convert("RGBA")
        res = None
        if _cp_box is None and (_spec_box is not None or _cp is None):
            _bo = {}
            for _k in ("length_ratio", "amplitude", "thickness", "supersample"):
                if spec.get(_k) is not None:
                    _bo[_k] = spec.get(_k)
            try:
                res = WFX.make_code_blink(crop, bw, bh, **_bo) if _bo else WFX.make_code_blink(crop, bw, bh)
            except TypeError:
                res = WFX.make_code_blink(crop, bw, bh)
        # v1.15.3 → v1.17.0-track1 B5 — closed_patch 수동 패치(경로/좌표): 눈 미검출이여도 WARN 후 진행
        _closed_img = None
        if _cp:
            try:
                _cpim = Image.open(os.path.expanduser(str(_cp["path"]))).convert("RGBA")
                if _cpim.size != (bw, bh):
                    _cpim = _cpim.resize((bw, bh), Image.Resampling.LANCZOS)
                _closed_img = _cpim
            except Exception as _e_cp2:  # noqa: BLE001
                log(f"[code-blink] ⚠ closed_patch 로드 실패 {_cp.get('path')}: {type(_e_cp2).__name__}: {_e_cp2}")
        if not res and _closed_img is None:
            return None
        if not res:
            res = {"metrics": {"eyes": [], "manual_closed_patch": True}}
        if _closed_img is not None:
            res["closed"] = _closed_img
            res.setdefault("metrics", {})["closed_patch"] = str(_cp.get("path"))
            log(f"[code-blink] ⚠ scene {idx + 1} {sid} — closed_patch 수동 사용 {_cp.get('path')} "
                f"({bw}x{bh} · dx={_cp.get('dx', 0):g} dy={_cp.get('dy', 0):g}) — B5 WARN 통과")
        _dx, _dy = (float(_cp.get("dx") or 0.0), float(_cp.get("dy") or 0.0)) if _cp else (0.0, 0.0)
        # 시간표 — spec["times"] 가 있으면 그 창(초), 없으면 엔진 blink_times(dur) 창을 쓴다.
        times: List[Tuple[float, float]] = []
        raw_times = spec.get("times")
        if isinstance(raw_times, list):
            for it in raw_times:
                if isinstance(it, (list, tuple)) and len(it) >= 2:
                    try:
                        times.append((float(it[0]), float(it[1])))
                    except (TypeError, ValueError):
                        continue
        if not times:
            times = list(blinks or [])
        if not times and dur >= 0.8:
            # 짧은 컷 — blink_times 첫 창(1.2~2.8s)이 컷 밖이면 컷 앞쪽(≈1.0s)에 1회 보장
            t0 = min(1.2, max(0.3, dur * 0.45))
            times = [(t0, min(dur, t0 + 0.12))]
        if not times:
            return None
        state: List[Optional[str]] = [None] * max(1, nframes)
        for (a, b) in times:
            fa = max(0, min(nframes - 1, int(round(a * fps))))
            fb = max(fa + 1, min(nframes, int(round(b * fps))))
            for f in range(fa, fb):
                state[f] = "closed"
        # v2 (2026-12-27) — 반감음(half) 0프레임 · 열림(원본) ↔ 감음 2단 하드 스냅만.
        closed_img = res["closed"]
        new_vars: List[dict] = []
        cur = None
        for f in range(nframes):
            st = state[f]
            if st is None:
                if cur is not None:
                    new_vars.append(cur)
                    cur = None
                continue
            if cur is not None and cur.get("_st") == st:
                cur["to"] = (f + 1) / float(fps)
                continue
            if cur is not None:
                new_vars.append(cur)
            cur = {"img": closed_img, "x": bx + _dx, "y": by + _dy,
                   "from": f / float(fps), "to": (f + 1) / float(fps), "_st": st}
        if cur is not None:
            new_vars.append(cur)
        closed_frames = [f for f in range(nframes) if state[f] == "closed"]
        half_frames: List[int] = []          # B4 — 반감음 없음(하위 호환 키만 유지 · 항상 빈 목록)
        if not closed_frames:
            return None
        for v in new_vars:
            v.pop("_st", None)
        part = {"variants": new_vars, "start": 0.0, "end": None, "fade": 0.0, "blend": 0.0,
                "opacity": 1.0, "pop": 0.0, "pop_dur": 0.22, "tag": "blink"}
        row = {"scene": sid, "scene_index": idx + 1, "box": [bx, by, bw, bh],
               "metrics": res["metrics"], "times": [[round(a, 3), round(b, 3)] for a, b in times],
               "closed_frames": closed_frames, "half_frames": half_frames,
               "closed_patch": (str(_cp.get("path")) if _cp else None),
               "two_state": True, "state_model": "hard_snap_2state",
               "variant_count": len(new_vars)}
        return part, row

    for part in parts_prep:
        tag = str(part.get("tag") or "")
        if tag == "blink":
            if _blink_is_legacy(job, specs_by_tag.get("blink") or blink_spec or {}):
                out_parts.append(part)          # 명시적 레거시 플래그 — 구방식 PNG 그대로
                rep.setdefault("blink_legacy", []).append({"scene": sid})
            # 코드 모드면 아래에서 spec 기준으로 다시 만든다(이 PNG part 는 버린다)
            continue
        if tag == "mouth":
            # v1.17.0-track1 B4 — 3단(half) 폐지. 파츠의 열림 variant 를 그대로 쓰는 2단(닫힘↔열림) 고정.
            out_parts.append(part)
            if part.get("variants"):
                state: List[int] = [-1] * total_frames
                for f in range(total_frames):
                    t = _t_of_frame(f)
                    for k, v in enumerate(part["variants"]):
                        if t >= v["from"] and (v["to"] is None or t < v["to"]):
                            state[f] = k      # part_frames_at 과 같은 규칙 — 마지막 매치가 이긴다
                open_frames = [f for f in range(total_frames) if state[f] >= 0]
                ov0 = part["variants"][0]
                row = {"scene": sid, "scene_index": idx + 1, "two_state": True,
                       "state_model": "hard_snap_2state", "half_frames": [], "open_frames": open_frames,
                       "half_count": 0, "open_count": len(open_frames),
                       "open_box": [int(round(ov0["x"])), int(round(ov0["y"])),
                                    ov0["img"].width, ov0["img"].height],
                       "variant_count": len(part["variants"])}
                rep["mouth"].append(row)
                log(f"[code-mouth] scene {idx + 1} {sid} — 2단(닫힘↔열림) 고정 · half 0f · "
                    f"open {len(open_frames)}f")
            continue
        out_parts.append(part)

    # blink — 코드 모드(기본) · 명시적 레거시가 아니면 spec(상자) 기준으로 만든다
    if blink_spec is not None and not _blink_is_legacy(job, blink_spec):
        built = _build_code_blink(blink_spec)
        if built is not None:
            bpart, brow = built
            out_parts.append(bpart)
            rep["blink"].append(brow)
            m = brow.get("metrics") or {}
            log(f"[code-blink] scene {idx + 1} {sid} — box {brow['box']} · 눈 {len(m.get('eyes') or [])}개 · "
                f"v2 하드 스냅(2단) · 꺼풀 굵기 {m.get('thicknesses') or m.get('thickness')}px · "
                f"선 길이 {m.get('lengths')}px · 잉크 {m.get('ink')} · "
                f"closed {len(brow['closed_frames'])}f"
                + (f" · closed_patch={brow.get('closed_patch')}" if brow.get("closed_patch") else ""))
        else:
            rep.setdefault("blink_failed", []).append({"scene": sid,
                                                       "reason": "no_eyes_or_no_box"})
            log(f"[code-blink] ⚠ scene {idx + 1} {sid} — 코드 깜빡임 생략(눈 미검출·상자 없음 또는 "
                f"너무 짧은 컷) (box={blink_spec.get('x_ratio')},{blink_spec.get('y_ratio')},"
                f"{blink_spec.get('w_ratio')}x{blink_spec.get('h_ratio')})")
    return out_parts, rep


# ════════════════════════════════════════════════════════════════════════════
# v1.17.0-track1 (2026-12-30) B5 — 눈 검출 실패 자동 FAIL + closed_patch 정식화
# ════════════════════════════════════════════════════════════════════════════
BLINK_EYE_GATE_VERSION = "1.0.0"


def blink_eyes_precheck(job: dict, scenes: List[dict], W: int, H: int) -> dict:
    """B5 — 렌더 전 코드 눈 깜빡임 검출 precheck.

    코드 모드 blink(상자) 장면마다 배경 상자 안에서 변(strip) 눈“(detect_eyes_in_box)이 잡히는지 본다.
    · 눈 미검출 · 상자 없음 → FAIL(exit 2) · 단 closed_patch(경로/좌표) 수동 지정 컷은 WARN 후 통과
    · 명시적 레거시(_blink_is_legacy) 컷 · allow_static_mouth=true → WARN 통과
    · 로컬 배경 파일이 없는 컷은 검사 불가 → WARN(precheck_skipped · 실행 시 재검출)
    """
    rep: Dict[str, object] = {"gate": "blink_eye", "version": BLINK_EYE_GATE_VERSION,
                              "verdict": "PASS", "checked": 0, "errors": [], "warnings": [],
                              "manual": [], "rows": []}
    if WFX is None or not hasattr(WFX, "detect_eyes_in_box"):
        rep["verdict"] = "SKIP"
        rep["note"] = "wattasi_fx.detect_eyes_in_box 없음"
        return rep
    allow_static = job.get("allow_static_mouth") is True
    for i, sc in enumerate(scenes or []):
        if not isinstance(sc, dict):
            continue
        specs = WFX.part_specs(sc) if hasattr(WFX, "part_specs") else []
        spec: Optional[dict] = None
        for sp in specs:
            if str(sp.get("id") or sp.get("name") or "") == "blink":
                spec = sp
                break
        if spec is None:
            spec = _norm_blink_spec(sc.get("blink")) or _norm_blink_spec(sc.get("blink_box"))
        if not spec:
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        if _blink_is_legacy(job, spec):
            continue
        cp = _norm_closed_patch(spec.get("closed_patch") or sc.get("closed_patch"))
        cp_box = None
        if cp and cp.get("box"):
            cp_box = _blink_box_px({"x_ratio": cp["box"][0], "y_ratio": cp["box"][1],
                                    "w_ratio": cp["box"][2], "h_ratio": cp["box"][3]}, W, H)
        box = _blink_box_px(spec, W, H) or cp_box
        rep["checked"] = int(rep["checked"]) + 1
        if cp:
            rep["manual"].append({"scene": sid, "scene_index": i + 1, "closed_patch": cp.get("path")})
            if not Path(os.path.expanduser(str(cp.get("path")))).is_file():
                rep["warnings"].append({"id": sid, "reason": "closed_patch_file_missing",
                                        "message": f"{sid} closed_patch 파일 없음: {cp.get('path')}"})
                log(f"[blink-eye] ⚠ [{sid}] closed_patch 파일 없음 — 코드 검출로 폴백: {cp.get('path')}")
            else:
                log(f"[blink-eye] ⚠ [{sid}] closed_patch 수동 지정({cp.get('path')}) — B5 WARN 통과")
                rep["warnings"].append({"id": sid, "reason": "closed_patch_manual",
                                        "message": f"{sid} closed_patch 수동 지정 — B5 WARN 통과({cp.get('path')})"})
            rep["rows"].append({"id": sid, "scene_index": i + 1, "ok": True, "manual": True})
            continue
        if allow_static:
            rep["warnings"].append({"id": sid, "reason": "allow_static_mouth",
                                    "message": f"{sid} allow_static_mouth=true — 눈 검출 FAIL 예외(WARN)"})
            continue
        if box is None:
            rep["errors"].append({"id": sid, "reason": "blink_box_missing",
                                  "message": f"{sid} blink 상자(x/y/w/h_ratio) 없음 — 코드 눈 패치 검출 불가"})
            rep["rows"].append({"id": sid, "scene_index": i + 1, "ok": False, "reason": "blink_box_missing"})
            continue
        if sc.get("split"):
            rep["warnings"].append({"id": sid, "reason": "split_precheck_skipped",
                                    "message": f"{sid} split 장면 — precheck 건너닐(실행 시 재검출)"})
            continue
        img_p = _img_path(sc.get("image"))
        if not img_p or not img_p.is_file():
            rep["warnings"].append({"id": sid, "reason": "image_unavailable_precheck_skipped",
                                    "message": f"{sid} 배경 파일 없음 — precheck 건너닐(실행 시 재검출)"})
            continue
        try:
            _im = Image.open(img_p).convert("RGB")
            iw, ih = _im.size
            sx, sy = iw / float(W), ih / float(H)
            bx, by, bw, bh = box
            crop = _im.crop((int(round(bx * sx)), int(round(by * sy)),
                             int(round((bx + bw) * sx)), int(round((by + bh) * sy)))).convert("RGBA")
            eyes = WFX.detect_eyes_in_box(crop)
        except Exception as e:  # noqa: BLE001
            rep["warnings"].append({"id": sid, "reason": "precheck_error",
                                    "message": f"{sid} 눈 검출 오류: {type(e).__name__}: {e}"})
            continue
        if not eyes:
            rep["errors"].append({"id": sid, "scene_index": i + 1, "reason": "eyes_not_detected",
                                  "box": list(box),
                                  "message": f"{sid} 눈 상자에서 눈 미검출({box}) — closed_patch 경로/좌표를 지정하거나 상자를 고치세요"})
            rep["rows"].append({"id": sid, "scene_index": i + 1, "ok": False, "reason": "eyes_not_detected",
                                "box": list(box)})
        else:
            rep["rows"].append({"id": sid, "scene_index": i + 1, "ok": True, "eyes": len(eyes), "box": list(box)})
    if rep["errors"]:
        rep["verdict"] = "FAIL"
    elif rep["warnings"]:
        rep["verdict"] = "WARN"
    rep["counts"] = {"checked": rep["checked"], "errors": len(rep["errors"]),
                     "warnings": len(rep["warnings"]), "manual": len(rep["manual"])}
    return rep


def blink_eyes_gate_run(job: dict, scenes: List[dict], W: int, H: int) -> bool:
    """B5 precheck 실행(로그 + QCCTX). False 면 exit 2."""
    rep = blink_eyes_precheck(job, scenes, W, H)
    QCCTX["blink_eye_gate"] = rep
    if rep["verdict"] == "FAIL":
        for e in rep.get("errors") or []:
            log(f"[blink-eye] ❌ [{e.get('id')}] {e.get('message')}")
        log(f"[longform] ❌ precheck 눈 검출 실패 {len(rep.get('errors') or [])}건(B5) — "
            "감은눈 패치가 없거나 검출 실패한 컷은 렌더할 수 없습니다(exit 2). "
            "closed_patch(경로/좌표)로 수동 지정하거나 blink 상자를 고치세요")
        return False
    for w in rep.get("warnings") or []:
        log(f"[blink-eye] ⚠ [{w.get('id')}] {w.get('message')}")
    log(f"[blink-eye] ✅ B5 PASS — blink 컷 {rep.get('checked', 0)}개 검사 · 수동 closed_patch {len(rep.get('manual') or [])}컷")
    return True


# ════════════════════════════════════════════════════════════════════════════
# v1.17.0-track1 (2026-12-30) E5 — 입 패치·얼굴 ROI 피부색 누출 검출·차단 게이트
#   S08·S35 사고: 입 패치가 살색/간판 글씨를 잘못 추출해 얼굴이 망가짐
#   ㉠ 파츠(RGBA 패치) 의 불투명 픽셀에서 skin/warm_white/sign_text 비율
#   ㉡ 합성한 얼굴 ROI(배경+패치) 의 R−B>20 순백 비율
# ════════════════════════════════════════════════════════════════════════════
SKIN_LEAK_VERSION = "1.0.0"
SKIN_LEAK_MAX_SKIN_RATIO = 0.55       # 입 패치 불투명 픽셀 중 살색 비율 상한
SKIN_LEAK_MAX_WARM_WHITE = 0.35       # 패치 내 따뜻한 순백(R−B>20, min≥200) 비율 상한
SKIN_LEAK_MAX_SIGN_RATIO = 0.35       # 채도 높은 간판 글씨색(최대≥150 · 채도≥90) 비율 상한
SKIN_LEAK_ROI_WHITE_MAX = 0.45        # 얼굴 ROI 합성 후 따뜻한 순백 비율 상한


def _patch_leak_stats(img_rgba) -> dict:
    """RGBA 패치의 불투명(alpha>=128) 픽셀에서 skin · warm_white · sign_text 비율을 센다."""
    try:
        im = img_rgba.convert("RGBA")
        w, h = im.size
        px = im.load()
    except Exception:  # noqa: BLE001
        return {"total": 0, "skin_ratio": 0.0, "warm_white_ratio": 0.0, "sign_ratio": 0.0}
    total = skin = warm = sign = 0
    step = 1 if (w * h) <= 40000 else 2
    for y in range(0, h, step):
        for x in range(0, w, step):
            r, g, b, a = px[x, y]
            if a < 128:
                continue
            total += 1
            kind = RC.skin_pixel_kind(r, g, b) if RC is not None and hasattr(RC, "skin_pixel_kind") else "other"
            if kind == "skin":
                skin += 1
            elif kind == "warm_white":
                warm += 1
            elif max(r, g, b) >= 150 and (max(r, g, b) - min(r, g, b)) >= 90:
                sign += 1
    if total == 0:
        return {"total": 0, "skin_ratio": 0.0, "warm_white_ratio": 0.0, "sign_ratio": 0.0}
    return {"total": total, "skin_ratio": round(skin / total, 4),
            "warm_white_ratio": round(warm / total, 4), "sign_ratio": round(sign / total, 4)}


def _roi_composite_stats(bg_img, patch_rgba, x: int, y: int) -> dict:
    """배경 위에 패치를 합성한 얼굴 ROI 의 따뜻한 순백(R−B>20 · min≥200) 비율."""
    try:
        x, y = int(round(x)), int(round(y))
        pw, ph = patch_rgba.size
        crop = bg_img.crop((x, y, x + pw, y + ph)).convert("RGB")
        comp = crop.copy()
        comp.paste(patch_rgba, (0, 0), patch_rgba)
        buf = comp.tobytes()
        st = RC.rgb_buffer_stats(buf, pw, ph, step=max(1, (pw * ph // 25000) or 1)) if RC is not None else {}
        return {"warm_white_ratio": float(st.get("warm_white_ratio", 0.0)),
                "skin_ratio": float(st.get("skin_ratio", 0.0)), "total": int(st.get("total", 0))}
    except Exception:  # noqa: BLE001
        return {"warm_white_ratio": 0.0, "skin_ratio": 0.0, "total": 0}


def skin_leak_gate_scene(parts_prep: List[dict], sc: dict, idx: int, bg_img, job: dict) -> List[dict]:
    """E5 — 한 장면의 파츠 패치·얼굴 ROI 피부색 누출 검사. 위반 목록 반환(빈 목록=통과)."""
    if job.get("skin_leak_gate", True) is False:
        return []
    sid = str(sc.get("id") or f"scene {idx + 1}")
    try:
        max_skin = float(job.get("skin_leak_max_skin_ratio") or SKIN_LEAK_MAX_SKIN_RATIO)
        max_ww = float(job.get("skin_leak_max_warm_white") or SKIN_LEAK_MAX_WARM_WHITE)
        max_sign = float(job.get("skin_leak_max_sign_ratio") or SKIN_LEAK_MAX_SIGN_RATIO)
        max_roi = float(job.get("skin_leak_roi_white_max") or SKIN_LEAK_ROI_WHITE_MAX)
    except (TypeError, ValueError):
        max_skin, max_ww, max_sign, max_roi = (SKIN_LEAK_MAX_SKIN_RATIO, SKIN_LEAK_MAX_WARM_WHITE,
                                               SKIN_LEAK_MAX_SIGN_RATIO, SKIN_LEAK_ROI_WHITE_MAX)
    out: List[dict] = []
    for part in (parts_prep or []):
        tag = str(part.get("tag") or "")
        if tag not in ("mouth", "blink"):
            continue
        for vi, v in enumerate(part.get("variants") or []):
            img = v.get("img")
            if img is None:
                continue
            st = _patch_leak_stats(img)
            if st["total"] < 20:
                continue
            bad = []
            if st["skin_ratio"] > max_skin:
                bad.append(f"skin_ratio:{st['skin_ratio']:.2f}>{max_skin:.2f}")
            if st["warm_white_ratio"] > max_ww:
                bad.append(f"warm_white_ratio:{st['warm_white_ratio']:.2f}>{max_ww:.2f}")
            if st["sign_ratio"] > max_sign:
                bad.append(f"sign_text_ratio:{st['sign_ratio']:.2f}>{max_sign:.2f}")
            if bad:
                out.append({"scene": sid, "scene_index": idx + 1, "kind": "part_patch", "tag": tag,
                            "variant": vi, "stats": st, "reasons": bad})
            # ㉡ 얼굴 ROI 합성 후 따뜻한 순백 누출 — 배경이 있는 경우에만
            if bg_img is not None:
                try:
                    _x, _y = int(round(v.get("x") or 0)), int(round(v.get("y") or 0))
                    if _x >= 0 and _y >= 0 and _x + img.width <= bg_img.width and _y + img.height <= bg_img.height:
                        rs = _roi_composite_stats(bg_img, img.convert("RGBA"), _x, _y)
                        if rs.get("total", 0) > 0 and rs["warm_white_ratio"] > max_roi:
                            out.append({"scene": sid, "scene_index": idx + 1, "kind": "face_roi_warm_white",
                                        "tag": tag, "variant": vi, "stats": rs,
                                        "reasons": [f"roi_warm_white_ratio:{rs['warm_white_ratio']:.2f}>{max_roi:.2f}"]})
                except Exception:  # noqa: BLE001
                    pass
    return out


def build_frame_qc_sheets(job: dict, out_dir: Path, mp4: Path, fps: int,
                          mouth_rows: List[dict], blink_rows: List[dict],
                          max_blink: int = 3, max_mouth: int = 6,
                          frame_counts: Optional[List[int]] = None) -> dict:
    """v1.11.0 — 렌더된 최종 MP4 의 **실제 프레임 번호**로 눈검수 시트를 자동 추출한다.

    · blink_qc.jpg — 눈 깜빡임 대표 최대 3컷 (base | closed — B4 2단 고정, half 칸 없음)
    · mouth_qc.jpg — 입 열림 대표 4~6컷 (base | open · B4 2단 고정)
    · qc_grid_1s.jpg — 전편 1초 그리드
    · lipsync_qc.jpg · 540p 검수본은 엔진이 이미 따로 만든다(postprocess_output).
    · v2.9.1 (2026-12-30) — mouth_rows/blink_rows 의 open_frames·closed_frames 는 **장면 로컬** 프레임
      수(0..nframes)라서 그대로 _grab() 에 넣으면 영상 맨 앞(S01 부근) 프레임을 잘라 붙였다
      (mouth_qc.jpg·blink_qc.jpg 크롭 버그). frame_counts(장면별 프레임 수)로 장면 시작 전역
      프레임 오프셋(sum(frame_counts[:scene_index-1]))을 더해 해당 컷의 실제 프레임을 뜬다.
    """
    out: Dict[str, object] = {"blink_qc": "", "mouth_qc": "", "qc_grid_1s": "", "tiles": {}}
    if not mp4 or not Path(mp4).exists():
        return out
    try:
        dur = float(probe_duration(str(mp4)) or 0.0)
    except Exception:  # noqa: BLE001
        dur = 0.0
    if dur <= 0:
        return out
    tmpd = out_dir / "_qc_frames"
    tmpd.mkdir(parents=True, exist_ok=True)

    # v2.9.1 — 장면별 전역 시작 프레임(1-based scene_index → 오프셋) · id → 오프셋
    _scene_off_by_idx: Dict[int, int] = {}
    _scene_off_by_id: Dict[str, int] = {}
    if frame_counts:
        _acc = 0
        for _i, _fc in enumerate(frame_counts):
            _scene_off_by_idx[_i + 1] = _acc
            _acc += int(_fc or 0)
        for _i, _sc in enumerate((job or {}).get("scenes") or []):
            if isinstance(_sc, dict):
                _scene_off_by_id[str(_sc.get("id") or (_i + 1))] = _scene_off_by_idx.get(_i + 1, 0)

    def _scene_offset(row: dict) -> int:
        if not _scene_off_by_idx:
            return 0
        try:
            if row.get("scene_index") not in (None, ""):
                si = int(row.get("scene_index"))
                if si in _scene_off_by_idx:
                    return _scene_off_by_idx[si]
        except (TypeError, ValueError):
            pass
        return _scene_off_by_id.get(str(row.get("scene") or ""), 0)

    def _grab(frame_no: int) -> Optional[Image.Image]:
        t = max(0.0, frame_no / float(fps))
        p = tmpd / f"f_{frame_no:05d}.jpg"
        if not p.exists():
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(mp4),
                            "-frames:v", "1", "-q:v", "2", str(p)], capture_output=True)
        if not p.exists():
            return None
        try:
            return Image.open(p).convert("RGB")
        except Exception:  # noqa: BLE001
            return None

    try:
        _font = ImageFont.truetype(str(FONT_DIR / "Pretendard-Bold.otf"), 18)
    except Exception:  # noqa: BLE001
        _font = ImageFont.load_default()

    def _crop_tile(frame_no: int, box: List[int], tw: int, th: int) -> Optional[Image.Image]:
        im = _grab(frame_no)
        if im is None:
            return None
        x, y, w, h = [int(v) for v in box]
        x = max(0, min(im.width - 2, x)); y = max(0, min(im.height - 2, y))
        c = im.crop((x, y, min(im.width, x + max(2, w)), min(im.height, y + max(2, h))))
        # 비율 유지로 tw×th 안에 맞춘다(확대 OK)
        s = min(tw / max(1, c.width), th / max(1, c.height))
        return c.resize((max(2, int(c.width * s)), max(2, int(c.height * s))), Image.Resampling.LANCZOS)

    def _sheet(rows: List[dict], states: List[str], crop_key: str, title: str, out_path: Path) -> str:
        if not rows:
            return ""
        tw, th, cap = 330, 200, 26
        ncol = len(states)
        sheet = Image.new("RGB", (ncol * tw, len(rows) * (th + cap) + 30), (18, 18, 18))
        d = ImageDraw.Draw(sheet)
        d.text((8, 4), title, fill=(255, 220, 90), font=_font)
        for r_i, row in enumerate(rows):
            box = row.get("box")
            if not box:
                continue
            frames = row.get("frames") or {}
            for c_i, st in enumerate(states):
                fno = frames.get(st)
                y0 = 30 + r_i * (th + cap)
                x0 = c_i * tw
                d.rectangle((x0, y0, x0 + tw, y0 + th), fill=(40, 40, 40))
                if fno is None:
                    continue
                tile = _crop_tile(int(fno), box, tw - 8, th - 8)
                if tile is not None:
                    sheet.paste(tile, (x0 + (tw - tile.width) // 2, y0 + (th - tile.height) // 2))
                d.text((x0 + 6, y0 + th + 2), f"{row.get('id')} {st} f{fno}", fill=(255, 220, 90), font=_font)
        try:
            sheet.save(out_path, quality=88)
            return str(out_path)
        except Exception:  # noqa: BLE001
            return ""

    # ── blink_qc.jpg — 대표 최대 3컷 (base | closed · B4 2단 고정, half 칸 없음)
    b_rows: List[dict] = []
    for row in (blink_rows or []):
        closed = row.get("closed_frames") or []
        if not closed:
            continue
        fc = int(closed[len(closed) // 2])
        busy = set(closed)
        fb = fc - 3
        while fb > 0 and fb in busy:
            fb -= 1
        if fb < 0:
            fb = 0
        off = _scene_offset(row)          # v2.9.1 — 장면 로컬 프레임 → 최종 MP4 전역 프레임
        b_rows.append({"id": row.get("scene"), "box": row.get("box"),
                       "frames": {"base": fb + off, "closed": fc + off}})
    b_rows = b_rows[:max_blink]
    out["tiles"]["blink_qc"] = len(b_rows)
    out["blink_qc"] = _sheet(b_rows, ["base", "closed"], "box",
                             "BLINK QC — base | closed (real frames · v2 hard snap)", out_dir / "blink_qc.jpg")

    # ── mouth_qc.jpg — 대표 4~6컷 (base | open · B4 2단 고정)
    m_rows: List[dict] = []
    cand = [r for r in (mouth_rows or []) if (r.get("open_frames") or [])]
    pick = cand[:max_mouth]
    for row in pick[:max_mouth]:
        of = row.get("open_frames") or []
        fo = int(of[len(of) // 2])
        busy = set(of)
        fb = fo - 3
        while fb > 0 and fb in busy:
            fb -= 1
        if fb < 0:
            fb = 0
        off = _scene_offset(row)          # v2.9.1 — 장면 로컬 프레임 → 최종 MP4 전역 프레임
        m_rows.append({"id": row.get("scene"), "box": row.get("open_box"),
                       "frames": {"base": fb + off, "open": fo + off}})
    out["tiles"]["mouth_qc"] = len(m_rows)
    out["mouth_qc"] = _sheet(m_rows, ["base", "open"], "open_box",
                             "MOUTH QC — base | open(mouth_open) · 2단 고정(B4)", out_dir / "mouth_qc.jpg")

    # ── qc_grid_1s.jpg — 전편 1초 그리드
    try:
        gdir = tmpd / "grid1s"
        gdir.mkdir(exist_ok=True)
        for old in gdir.glob("g_*.jpg"):
            try:
                old.unlink()
            except OSError:
                pass
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4),
                        "-vf", "fps=1,scale=320:180", "-q:v", "6", str(gdir / "g_%04d.jpg")],
                       capture_output=True)
        files = sorted(gdir.glob("g_*.jpg"))
        if files:
            cols = 8
            tw, th, cap = 320, 180, 22
            rows_n = (len(files) + cols - 1) // cols
            grid = Image.new("RGB", (cols * tw, rows_n * (th + cap)), (18, 18, 18))
            dg = ImageDraw.Draw(grid)
            try:
                f_small = ImageFont.truetype(str(FONT_DIR / "Pretendard-Bold.otf"), 15)
            except Exception:  # noqa: BLE001
                f_small = _font
            for k, fp in enumerate(files):
                r_i, c_i = divmod(k, cols)
                x0, y0 = c_i * tw, r_i * (th + cap)
                try:
                    im = Image.open(fp).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
                    grid.paste(im, (x0, y0))
                except Exception:  # noqa: BLE001
                    pass
                dg.text((x0 + 4, y0 + th + 2), f"{k // 60}:{k % 60:02d}", fill=(255, 220, 90), font=f_small)
            grid.save(out_dir / "qc_grid_1s.jpg", quality=82)
            out["qc_grid_1s"] = str(out_dir / "qc_grid_1s.jpg")
            out["tiles"]["qc_grid_1s"] = len(files)
        try:
            shutil.rmtree(gdir, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        log(f"[frame-qc] ⚠ 1초 그리드 생성 오류: {type(e).__name__}: {e}")
    return out


# ════════════════════════════════════════════════════════════════════════════
# v1.14.0 (2026-12-29) — 무손실 고속화 패치 도우미
#   ① inline 자막(직통 컷: zoompan 1회 → split → 무자막/자막 overlay 1세대 동시)
#   ② ffmpeg zoompan 직통 경로 + 패리티 게이트(hold MAE<0.01 · 이동 PSNR≥36/MAE≤2.0/max≤4.0)
#   ③ ProcessPoolExecutor 장면 워커(기본 3 · fork 로 render() 지역 상태 상속 · 원자 저장)
#   ④ finalize_loudness — LUFS/TP 통합 보정(측정 1회 → 필요 시 1회 인코드 · 보정 최대 1회)
# ════════════════════════════════════════════════════════════════════════════
SCENE_ENC_THREADS = 2          # 장면 클립 인코드 스레드(워커 3~4 × 2 = 6~8코어 · enc_tag 에 포함)
_V1140_PROCESS_SCENE = None    # fork 워커가 물려받는 render() 클로저(장면 1개 렌더)
_LOG_SINK = None               # 워커에서는 로그를 stdout 대신 이 리스트에 모은다(메인이 순서대로 출력)
_P3_CACHE: Dict[tuple, tuple] = {}
_P3_CACHE_MAX = 96


def build_qc_crops(job: dict, out_dir: Path, mp4: Path, fps: int, max_cuts: int = 12) -> dict:
    """v1.15.0 (2026-12-29) — 1:1 확대 크롭 QC 시트(qc_crops.jpg).

    도식·카드·타이틀(좌상단)·중앙·하단 자막을 원본 픽셀 그대로 잘라 컷별로 붙인다.
    축소 콘택트시트로는 보이지 않는 지시선 어긋남·텍스트 겹침을 육안검수하기 위한 옵션(qc_crops=true).
    """
    try:
        from PIL import Image, ImageDraw
    except Exception:  # noqa: BLE001
        return {}
    if not mp4.exists():
        return {}
    scenes = job.get("scenes") or []
    if not scenes:
        return {}
    try:
        dur = max(0.5, float(_media_info(mp4).get("dur") or 0.0))
    except Exception:  # noqa: BLE001
        dur = max(1.0, sum(float((s or {}).get("seconds") or 4.5) for s in scenes))
    wanted = job.get("only_scenes") or job.get("patch_cuts") or job.get("only_cuts") or []
    if isinstance(wanted, str):
        wanted = [x.strip() for x in wanted.replace(" ", ",").split(",") if x.strip()]
    ids = {str(x).strip().upper() for x in wanted}
    idxs = [i for i, sc in enumerate(scenes) if str((sc or {}).get("id") or "").strip().upper() in ids]
    if not idxs:
        step = max(1, len(scenes) // max(1, int(max_cuts)))
        idxs = list(range(0, len(scenes), step))[:int(max_cuts)]
    idxs = idxs[:24]
    tmp = out_dir / "_qc_crops_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    rows = []
    for i in idxs:
        sc = scenes[i] if isinstance(scenes[i], dict) else {}
        t = min(max(0.05, dur * (i + 0.5) / max(1, len(scenes))), max(0.05, dur - 0.05))
        fr = tmp / f"c{i:03d}.png"
        try:
            r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(mp4),
                                "-frames:v", "1", str(fr)], capture_output=True, text=True, timeout=120)
            if r.returncode != 0 or not fr.exists():
                continue
            im = Image.open(fr).convert("RGB")
            w, h = im.size
            boxes = [(0, 0, w // 2, h // 4), (w // 4, h // 4, w // 2, h // 2),
                     (w // 8, int(h * 0.66), (w * 3) // 4, int(h * 0.30))]
            tiles = []
            for bx, by, bw, bh in boxes:
                c = im.crop((max(0, bx), max(0, by), min(w, bx + bw), min(h, by + bh)))
                if c.width > 640:
                    c = c.resize((640, max(1, int(c.height * 640 / c.width))), Image.LANCZOS)
                tiles.append(c)
            tw = sum(t.width for t in tiles)
            th = max(t.height for t in tiles)
            row = Image.new("RGB", (tw, th + 26), (15, 15, 15))
            x = 0
            for tl in tiles:
                row.paste(tl, (x, 26))
                x += tl.width
            d = ImageDraw.Draw(row)
            fnt = _qc_font(18)
            d.text((6, 3), f"{sc.get('id') or i + 1} · {t:.2f}s · {w}x{h}", fill=(255, 230, 120), font=fnt)
            rows.append(row)
        except Exception:  # noqa: BLE001
            continue
        finally:
            try:
                if fr.exists():
                    fr.unlink()
            except OSError:
                pass
    try:
        tmp.rmdir()
    except OSError:
        pass
    if not rows:
        return {}
    sw = max(r.width for r in rows)
    sh = sum(r.height for r in rows) + 8 * (len(rows) - 1)
    sheet = Image.new("RGB", (sw, sh), (10, 10, 10))
    y = 0
    for r in rows:
        sheet.paste(r, (0, y))
        y += r.height + 8
    p = out_dir / "qc_crops.jpg"
    try:
        sheet.save(p, quality=88)
        log(f"[qc-crops] 확대 크롭 시트 — {p.name} ({len(rows)}컷 · {sw}x{sh})")
    except Exception as e:  # noqa: BLE001
        log(f"[qc-crops] ⚠ 저장 실패: {type(e).__name__}: {e}")
        return {}
    return {"path": str(p), "cuts": len(rows), "size": [sw, sh]}


def _enc_tag(threads: Optional[int] = None) -> str:
    return f"{ENCODE_SPEED}:th{int(threads or 0)}"


def _mem_avail_gb() -> Optional[float]:
    """`/proc/meminfo` MemAvailable (GB). 리눅스/안드로이드가 아니면 None."""
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for ln in f:
                if ln.startswith("MemAvailable:"):
                    return float(ln.split()[1]) / 1048576.0
    except Exception:  # noqa: BLE001
        return None
    return None


def _pick_scene_workers(job: dict) -> int:
    """장면 병렬 워커 수 — job scene_workers · env TABLET_LONGFORM_WORKERS · 기본 3 (1..4 · 메모리 가드)."""
    raw = job.get("scene_workers")
    if raw in (None, ""):
        raw = os.environ.get("TABLET_LONGFORM_WORKERS")
    try:
        n = int(raw) if raw not in (None, "") else 3
    except (TypeError, ValueError):
        n = 3
    n = max(1, min(4, n))
    avail = _mem_avail_gb()
    if avail is not None:
        if avail < 0.7:
            n = 1
        elif avail < 1.2:
            n = min(n, 2)
    return n


def _part_frames_at_cam_p3(part, t, kw: float, kh: float, cx: float, cy: float,
                           sx: float = 1.0, sy: float = 1.0,
                           W: Optional[int] = None, H: Optional[int] = None,
                           edge_round: bool = False):
    """v1.14.0 P3 — WFX.part_frames_at_cam 과 같은 창 변환 + 파츠 리사이즈 결과 캐시.

    (파츠 이미지, nw, nh) 가 같으면 BILINEAR resize 를 다시 하지 않는다(zoom≈1·hold 구간·같은
    리사이즈가 반복되는 프레임에서 이득). blend/opacity 로 img 가 새로 복사되는 프레임은
    id 가 매번 달라 캐시를 건너뛰고 그대로 리사이즈한다(결과는 WFX 와 100% 동일).
    """
    if WFX is None or not hasattr(WFX, "part_frames_at"):
        return _part_frames_at_cam(part, t, kw, kh, cx, cy, sx=sx, sy=sy, W=W, H=H, edge_round=edge_round)
    out = []
    for img, x, y in WFX.part_frames_at(part, t):
        bw_, bh_ = img.width * sx, img.height * sy
        if edge_round:
            _x0 = int(round((x * sx - cx) * kw))
            _x1 = int(round((x * sx + bw_ - cx) * kw))
            _y0 = int(round((y * sy - cy) * kh))
            _y1 = int(round((y * sy + bh_ - cy) * kh))
            px, py = _x0, _y0
            nw, nh = max(2, _x1 - _x0), max(2, _y1 - _y0)
        else:
            px = int(round((x * sx - cx) * kw))
            py = int(round((y * sy - cy) * kh))
            nw = max(2, int(round(bw_ * kw)))
            nh = max(2, int(round(bh_ * kh)))
        if nw == img.width and nh == img.height:
            im2 = img
        else:
            _key = (id(img), nw, nh)
            _hit = _P3_CACHE.get(_key)
            if _hit is not None and _hit[0] is img and _hit[1].size == (nw, nh):
                im2 = _hit[1]
            else:
                im2 = img.resize((nw, nh), Image.Resampling.BILINEAR)
                if len(_P3_CACHE) >= _P3_CACHE_MAX:
                    _P3_CACHE.clear()
                _P3_CACHE[_key] = (img, im2)
        if W is not None and H is not None:
            x0_, y0_ = max(0, px), max(0, py)
            x1_, y1_ = min(int(W), px + nw), min(int(H), py + nh)
            if x1_ <= x0_ or y1_ <= y0_:
                continue
            if (x0_, y0_, x1_, y1_) != (px, py, px + nw, py + nh):
                im2 = im2.crop((x0_ - px, y0_ - py, x1_ - px, y1_ - py))
                px, py = x0_, y0_
        out.append((im2, px, py))
    return out


def cue_runs_for_scene(nframes: int, tailf: int, dur: float, fps: int,
                       chunks: List[str], weights: Optional[List[float]] = None) -> List[dict]:
    """장면 로컬 프레임 f 에서 보여 줄 자막 cue 인덱스의 연속 구간 [{idx, a, b}] (a·b 포함).

    프레임 루프와 같은 식: t = f/fps · pos = t/dur*cw_tot → 누적 가중치로 첫 idx.
    마지막 장면의 엔딩 여운(tailf) 프레임은 v1.13.5 와 같이 t=(nframes-1)/fps 의 cue 를 유지한다.
    """
    n = len(chunks or [])
    if n == 0 or dur <= 0 or nframes <= 0:
        return []
    w = list(weights) if weights else [float(max(1, len(c))) for c in chunks]
    cw = sum(w) or 1.0

    def _idx_at(f: int) -> int:
        t = f / float(fps)
        pos = t / dur * cw
        idx, acc = 0, 0.0
        for wc in w:
            acc += wc
            if pos <= acc:
                break
            idx += 1
        return min(idx, n - 1)

    runs: List[dict] = []
    cur = None
    for f in range(int(nframes) + int(tailf)):
        ff = (int(nframes) - 1) if f >= int(nframes) else f
        k = _idx_at(ff)
        if cur is None or k != cur:
            runs.append({"idx": k, "a": f, "b": f})
            cur = k
        else:
            runs[-1]["b"] = f
    return runs


def _direct_cam_params(cam, kb: str) -> Optional[dict]:
    """직통 zoompan 자격 카메라 → 파라미터 dict | None(미지원).

    WFX.camera_zoom_focus()/kenburns() 와 같은 식: push/in=z0→z1 · out/push_out/pull=z1→z0 ·
    hold/none/static=zoom 고정. cam dict 가 없으면 kenburns() 레거시 경로(in/out = zmax 1.085).
    """
    if WFX is None:
        return None

    def _cm(m):
        try:
            return WFX.cam_mode(m)
        except Exception:  # noqa: BLE001
            return str(m or "").strip().lower()

    if isinstance(cam, dict) and cam:
        d = dict(cam)
        if d.get("from") is None and d.get("zoom_from") is not None:
            d["from"] = d.get("zoom_from")
        if d.get("to") is None and d.get("zoom_to") is not None:
            d["to"] = d.get("zoom_to")
        m = _cm(d.get("mode") or kb or "in")
        try:
            fx = min(1.0, max(0.0, float(d.get("focus_x") if d.get("focus_x") is not None else 0.5)))
            fy = min(1.0, max(0.0, float(d.get("focus_y") if d.get("focus_y") is not None else 0.5)))
        except (TypeError, ValueError):
            return None
        try:
            z0 = float(d.get("from") if d.get("from") is not None else 1.0)
            z1 = float(d.get("to") if d.get("to") is not None else 1.14)
            zoom = float(d.get("zoom") if d.get("zoom") is not None else 1.0)
        except (TypeError, ValueError):
            return None
        if d.get("shake_amp") is not None and float(d.get("shake_amp") or 0) > 0.3:
            return None
    else:
        m = _cm(kb or "in")
        fx = fy = 0.5
        z0, z1, zoom = 1.0, 1.14, 1.0
        if m in ("in", "out"):
            z1 = 1.085                       # kenburns() 레거시 zmax
        elif m in ("push", "push_in", "pushin"):
            z0, z1 = 1.0, 1.14
        elif m in ("hold", "none", "static", "정지"):
            z0, z1, zoom = 1.0, 1.0, 1.0
        else:
            return None
    if m in ("in", "push", "push_in", "pushin", "푸시", "푸시인"):
        kind = "push"
    elif m in ("out", "push_out", "pull"):
        kind = "out"
    elif m in ("hold", "none", "static", "정지"):
        kind = "hold"
    else:
        return None
    is_hold = (kind == "hold") or (abs(z1 - z0) < 1e-9) or (kind == "push" and abs(z0 - 1.0) < 1e-9 and abs(z1 - 1.0) < 1e-9)
    return {"mode": kind, "z0": z0, "z1": z1, "zoom": zoom, "fx": fx, "fy": fy, "is_hold": bool(is_hold)}


def ff_zoompan_expr(cam, kb: str, nframes: int) -> dict:
    """직통 zoompan 필터 표현식 — 설계 §2.2 (PIL crop 반올림 창 + min(iw/WR,ih/HR) 양자화).

    반환 {"Z", "X0", "Y0", "mode", "is_hold"} — 화면 5샘플 프레임이 kenburns() 와
    hold 는 비트 동일(MAE<0.01), 이동 컷은 median PSNR≥36 dB/MAE≤2.0 이 되도록 고른 식.
    """
    p = _direct_cam_params(cam, kb)
    if p is None:
        raise ValueError("unsupported camera for ff_direct")
    N = max(1, int(nframes))
    # on 은 0..(d-1) — 엔딩 여운 프레임(on ≥ N)은 마지막 프레임(N-1)의 창을 그대로 복제하도록 on 을 N-1 로 자른다
    P = f"min(1,max(0,min(on,{N - 1})/{N}))"
    E = f"({P}*{P}*(3-2*{P}))"
    if p["mode"] == "push":
        Z = f"max(1,min(4,{p['z0']:.6f}+({p['z1']:.6f}-{p['z0']:.6f})*{E}))"
    elif p["mode"] == "out":
        Z = f"max(1,min(4,{p['z1']:.6f}-({p['z1']:.6f}-{p['z0']:.6f})*{E}))"
    else:
        Z = f"max(1,min(4,{p['zoom']:.6f}))"
    CW = f"(iw/({Z}))"
    CH = f"(ih/({Z}))"
    CX = f"max(0,min(iw-{CW},{p['fx']:.6f}*iw-{CW}/2))"
    CY = f"max(0,min(ih-{CH},{p['fy']:.6f}*ih-{CH}/2))"
    X0 = f"round({CX})"
    Y0 = f"round({CY})"
    WR = f"max(1,round({CX}+{CW})-{X0})"
    HR = f"max(1,round({CY}+{CH})-{Y0})"
    ZQ = f"min(iw/({WR}),ih/({HR}))*0.999999999"
    return {"Z": ZQ, "X0": X0, "Y0": Y0, "mode": p["mode"], "is_hold": bool(p["is_hold"]), "cam": p}


def ff_direct_eligible(plan: dict) -> tuple:
    """직통 zoompan 자격 판정 → (bool, reason).

    plan: placements / part_specs / blink_spec / ov_specs / card / stamp_specs / ui_specs /
          split_spec / kb / cam / nframes / ff_direct("auto"|"strict"|"off")
    자격: char none(배치 0) · parts/오버레이/카드/스탬프/UI/split 없음 · 카메라 push/out/pull/hold(또는
          레거시 kenburns in/out) · job ff_direct 가 off 가 아님. "strict" 면 zoom 정지 컷만.
    """
    raw = plan.get("ff_direct")
    mode = str(raw if raw is not None else "auto").strip().lower()
    if mode in ("off", "false", "0", "no", "none"):
        return False, "ff_direct=off"
    if plan.get("placements"):
        return False, "characters"
    if plan.get("part_specs") or plan.get("parts_prep") or plan.get("blink_spec"):
        return False, "parts"
    if plan.get("ov_specs") or plan.get("ovs"):
        return False, "overlay"
    if plan.get("card"):
        return False, "card"
    if plan.get("stamp_specs") or plan.get("stamps"):
        return False, "stamps"
    if plan.get("ui_specs") or plan.get("ui") or plan.get("ui_full_bg"):
        return False, "ui"
    if plan.get("split_spec") or plan.get("split"):
        return False, "split"
    try:
        ex = ff_zoompan_expr(plan.get("cam"), str(plan.get("kb") or "in"), int(plan.get("nframes") or 1))
    except ValueError as e:
        return False, str(e)
    if mode == "strict" and not ex["is_hold"]:
        return False, "ff_direct=strict (moving cut)"
    return True, ex["mode"]


def _cue_layer_png(cache: dict, cue_dir: Path, text: str, font_path: Path, W: int, H: int,
                   speaker: str = "", speaker_color=None, sub_scale: float = 1.0,
                   hl_numbers: bool = True, sc_style: str = "box", sc_role=None,
                   theme=None, spk_overrides=None):
    """자막 cue 레이어를 RGBA PNG 로 한 번만 만들어 캐시(work/cuepng/<hash>.png)."""
    key = _hash_obj({"t": text, "sp": speaker, "sc": str(speaker_color), "ss": round(float(sub_scale), 3),
                     "hl": bool(hl_numbers), "st": sc_style, "ro": sc_role, "th": theme,
                     "ov": spk_overrides, "f": str(font_path), "w": W, "h": H, "v": VERSION})
    if key in cache:
        return cache[key]
    lay = subtitle_layer(text, font_path, W, H, speaker, speaker_color, sub_scale, hl_numbers,
                         sc_style, role=sc_role, theme=theme, spk_overrides=spk_overrides)
    if not lay or lay[0] is None:
        cache[key] = None
        return None
    layer, x0, y0 = lay
    try:
        Path(cue_dir).mkdir(parents=True, exist_ok=True)
        png = Path(cue_dir) / f"{key}.png"
        if not png.exists() or png.stat().st_size < 50:
            tmp = Path(cue_dir) / f".{key}.{os.getpid()}.tmp.png"
            layer.save(tmp, format="PNG")
            os.replace(str(tmp), str(png))
    except Exception as e:  # noqa: BLE001
        log(f"[warn] cue PNG 저장 실패: {type(e).__name__}: {e}")
        cache[key] = None
        return None
    res = (png, int(x0), int(y0))
    cache[key] = res
    return res


def render_scene_zoompan(task: dict) -> dict:
    """v1.14.0 직통 경로 — 한 ffmpeg 그래프에서 zoompan 1회 → format → split →

    [ns] 무자막(1세대 scene_nosub) · [sb] cue PNG overlay 자막(1세대 scene_sub) ·
    [gt] 패리티 게이트 샘플(rawvideo).
    """
    out: Dict[str, object] = {"ok": False, "reason": "", "rc": None, "is_hold": False, "n_cues": 0}
    try:
        W = int(task["W"]); H = int(task["H"]); fps = int(task["fps"])
        nframes = int(task["nframes"]); tailf = int(task.get("tailf") or 0)
        dur = float(task["dur"]); kb = str(task.get("kb") or "in")
        cam = task.get("cam")
        src = Path(task["src"])
        out_ns = Path(task["out_ns"]) if task.get("out_ns") else None
        out_sub = Path(task["out_sub"]) if task.get("out_sub") else None
        gate = task.get("gate") or None
        if not src.exists():
            out["reason"] = "src-missing"
            return out
        ex = ff_zoompan_expr(cam, kb, nframes)
        out["is_hold"] = bool(ex["is_hold"])
        N = max(1, nframes)
        total_f = nframes + tailf
        sub = task.get("subtitle") or {}
        cues: List[dict] = []
        cue_pngs: List[Path] = []
        cache: Dict[str, object] = {}
        if out_sub is not None and sub.get("enabled") and sub.get("chunks"):
            runs = cue_runs_for_scene(nframes, tailf, dur, fps, list(sub.get("chunks") or []),
                                      sub.get("weights"))
            for r in runs:
                ch = str(sub["chunks"][r["idx"]])
                png = _cue_layer_png(cache, Path(sub.get("cue_dir") or src.parent), ch,
                                     Path(sub.get("font_path")), W, H,
                                     str(sub.get("speaker") or ""), sub.get("speaker_color"),
                                     float(sub.get("sub_scale") or 1.0), bool(sub.get("hl_numbers", True)),
                                     str(sub.get("sc_style") or "box"), sub.get("sc_role"),
                                     sub.get("theme"), sub.get("spk_overrides"))
                if not png:
                    continue
                ta = max(0.0, (r["a"] - 0.25) / float(fps))
                tb = (r["b"] + 0.5) / float(fps)
                cues.append({"png": png[0], "x": png[1], "y": png[2], "ta": ta, "tb": tb, "idx": r["idx"]})
                cue_pngs.append(png[0])
        out["n_cues"] = len(cues)
        need_ns = out_ns is not None
        need_sub = out_sub is not None
        if not need_ns and not need_sub:
            out["reason"] = "no-output"
            return out
        fc: List[str] = []
        # 여운 프레임은 식(on→N-1 고정)으로 마지막 창을 그대로 복제한다(tpad 불필요).
        # ⚠ format=rgb24 를 그래프에 넣고 출력 -pix_fmt yuv420p 로 변환을 맡기면 ffmpeg 자동 scale 이
        #   느린 경로(bicubic chroma)로 떨어져 ~20ms/f 가 든다(태블릿 실측 26.7 vs 5.8 ms/f).
        #   → 그래프 안에서 format=yuv420p 로 직접 변환한다(ns: zoompan 직후 / sub: overlay 뒤 / gate: select 뒤).
        zp = (f"[0:v]zoompan=z='{ex['Z']}':x='{ex['X0']}':y='{ex['Y0']}':d={total_f}:s={W}x{H}:fps={fps}"
              + ",format=rgb24")   # split 앞은 RGB 고정(overlay=format=rgb · 패리티 게이트 RGB 샘플 정확)
        branches = []
        if need_ns:
            branches.append("[nsin]")
        if need_sub:
            branches.append("[sbin]")
        if gate:
            branches.append("[gtin]")
        if len(branches) == 1:
            zp += ",null" + branches[0]
        else:
            zp += f",split={len(branches)}" + "".join(branches)
        fc.append(zp)
        if need_ns:
            fc.append("[nsin]format=yuv420p[nsout]")
        if need_sub:
            if cues:
                _cur = "[sbin]"
                for k, c in enumerate(cues):
                    _nxt = f"[ov{k}]"
                    fc.append(f"{_cur}[{k + 1}:v]overlay=x={c['x']}:y={c['y']}:format=rgb:"
                              f"enable='between(t,{c['ta']:.6f},{c['tb']:.6f})'{_nxt}")
                    _cur = _nxt
                fc.append(f"{_cur}format=yuv420p[sbout]")
            else:
                fc.append("[sbin]format=yuv420p[sbout]")
        if gate:
            _idxs = [int(x) for x in (gate.get("idxs") or [])]
            _sel = "+".join(f"eq(n,{x})" for x in _idxs)
            fc.append(f"[gtin]select='{_sel}',format=rgb24[gtout]")
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src)]
        for png in cue_pngs:
            cmd += ["-i", str(png)]
        cmd += ["-filter_threads", "1", "-filter_complex_threads", "1", "-filter_complex", ";".join(fc)]
        if gate:
            cmd += ["-map", "[gtout]", "-frames:v", str(len(gate.get("idxs") or [])),
                    "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-y", str(gate["raw"])]
        enc = list(task.get("enc_args") or _enc_vargs(SCENE_ENC_THREADS))
        if need_ns:
            cmd += ["-map", "[nsout]", "-frames:v", str(total_f), "-an"] + enc + \
                   ["-movflags", "+faststart", str(out_ns)]
        if need_sub:
            cmd += ["-map", "[sbout]", "-frames:v", str(total_f), "-an"] + enc + \
                   ["-movflags", "+faststart", str(out_sub)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        out["rc"] = r.returncode
        if r.returncode != 0:
            out["reason"] = ((r.stderr or "").strip()[-300:] or f"rc={r.returncode}")
            return out
        out["ok"] = True
        return out
    except Exception as e:  # noqa: BLE001
        out["reason"] = f"{type(e).__name__}: {e}"
        return out


def _zoompan_gate_eval(bg_src, bg_prepared, kb: str, cam_spec, dur: float, fps: int,
                       W: int, H: int, idxs: List[int], gate_raw, is_hold: bool) -> dict:
    """패리티 게이트 — zoompan 직통 샘플 프레임 vs Pillow kenburns(기준 프레임) MAE/PSNR.

    hold 컷: 전 샘플 MAE < 0.01(비트 동일) 필수 · 이동 컷: median PSNR ≥ 36 dB ·
    median MAE ≤ 2.0 · max MAE ≤ 4.0 (샘플 프레임 평균 MAE 기준).
    """
    out = {"pass": False, "hold": bool(is_hold), "med_psnr": 0.0, "med_mae": 99.0, "max_mae": 99.0,
           "samples": [], "reason": ""}
    try:
        data = Path(gate_raw).read_bytes()
    except Exception as e:  # noqa: BLE001
        out["reason"] = f"gate raw 없음: {e}"
        return out
    fs = W * H * 3
    rows = []
    n = min(len(idxs), len(data) // fs)
    for k in range(n):
        f = int(idxs[k])
        zf = Image.frombytes("RGB", (W, H), data[k * fs:(k + 1) * fs])
        pf = kenburns(bg_src, f / float(fps), dur, kb, W, H, prepared=bg_prepared, cam=cam_spec).convert("RGB")
        d = ImageChops.difference(zf, pf)
        st = ImageStat.Stat(d)
        mae = sum(st.mean) / 3.0
        rms = math.sqrt(sum(x * x for x in st.rms) / 3.0)
        psnr = 20.0 * math.log10(255.0 / max(rms, 1e-6)) if rms > 0 else 99.0
        rows.append({"f": f, "mae": round(mae, 3), "psnr": round(psnr, 2),
                     "max": int(max(e[1] for e in d.getextrema()))})
    out["samples"] = rows
    if not rows:
        out["reason"] = "샘플 0프레임"
        return out
    maes = sorted(r["mae"] for r in rows)
    psnrs = sorted(r["psnr"] for r in rows)
    mid = len(maes) // 2
    med_mae = maes[mid] if len(maes) % 2 else (maes[mid - 1] + maes[mid]) / 2.0
    med_psnr = psnrs[mid] if len(psnrs) % 2 else (psnrs[mid - 1] + psnrs[mid]) / 2.0
    out["med_mae"] = round(med_mae, 3)
    out["med_psnr"] = round(med_psnr, 2)
    out["max_mae"] = round(max(maes), 3)
    if is_hold:
        out["pass"] = all(r["mae"] < 0.01 for r in rows)
    else:
        out["pass"] = bool(med_psnr >= 36.0 and med_mae <= 2.0 and max(maes) <= 4.0)
    return out


def _probe_nb_frames(path: Path) -> int:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
                            "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=120)
        return int(((r.stdout or "0").strip().split(",")[0]) or 0)
    except Exception:  # noqa: BLE001
        return 0


def burn_subtitles_overlay(video_parts: List[Path], metas: List[dict], out_path: Path,
                           w: int, h: int, fps: int, font_path: Path, speaker_color,
                           sub_scale: float, hl_numbers: bool, theme=None, spk_overrides=None,
                           cue_dir: Optional[Path] = None, groups: Optional[int] = None) -> Optional[Path]:
    """v1.14.0 — 무자막 base 클립들에 지금 대사 자막을 ffmpeg overlay 1패스로 입힌다(2세대 인코드).

    `subtitle_layer()` 가 만든 RGBA PNG 를 그대로 overlay=format=rgb 로 합성(Pillow composite 와
    비트 동일 — MAE 0.0 실측). 자막 문구만 바꾼 재렌더(base_mode / subtitle_pass="overlay") 전용.
    실패(그룹 인코드·프레임 수 불일치)하면 None — 호출 측이 burn_subtitles(Pillow) 로 폴백한다.
    """
    if not video_parts:
        return None
    cue_dir = cue_dir or (out_path.parent / "cuepng")
    runs_all: List[dict] = []
    f0 = 0
    for k, meta in enumerate(metas):
        nf = int(meta.get("frames") or 0)
        tail = int(meta.get("tail") or 0)
        dur = float(meta.get("dur") or 0) or 1.0
        chunks = list(meta.get("chunks") or [])
        if chunks and meta.get("sub", True):
            for r in cue_runs_for_scene(nf, tail, dur, fps, chunks, meta.get("weights")):
                runs_all.append({"part": k, "a": f0 + r["a"], "b": f0 + r["b"],
                                 "idx": r["idx"], "chunk": str(chunks[r["idx"]])})
        f0 += nf + tail
    total_frames = f0
    if not runs_all:
        return None
    K = int(groups) if groups else (1 if total_frames <= 3000 else min(3, int(math.ceil(total_frames / 4000.0))))
    K = max(1, min(K, len(video_parts)))
    per = int(math.ceil(len(video_parts) / float(K)))
    bounds = []
    for gi in range(K):
        s = gi * per
        e = min(len(video_parts), (gi + 1) * per)
        if s < e:
            bounds.append((s, e))
    fstarts = []
    acc = 0
    for meta in metas:
        fstarts.append(acc)
        acc += int(meta.get("frames") or 0) + int(meta.get("tail") or 0)
    cache: Dict[str, object] = {}
    seg_paths: List[Path] = []
    t0 = time.time()
    log(f"[base] 자막 overlay 합성 시작 — {len(runs_all)}구간 · {total_frames}프레임 · {len(bounds)}그룹")
    for gi, (s, e) in enumerate(bounds):
        gf0 = fstarts[s]
        glist = out_path.with_name(f"{out_path.stem}.g{gi}.txt")
        glist.write_text("".join(f"file '{p}'\n" for p in video_parts[s:e]), encoding="utf-8")
        seg = out_path.with_name(f"{out_path.stem}.tmp.g{gi}.mp4")
        cues = []
        for c in runs_all:
            if c["part"] < s or c["part"] >= e:
                continue
            m = metas[c["part"]]
            png = _cue_layer_png(cache, cue_dir, c["chunk"], font_path, w, h,
                                 str(m.get("speaker") or ""), speaker_color, sub_scale, hl_numbers,
                                 str(m.get("style") or "box"), m.get("role"), theme, spk_overrides)
            if not png:
                continue
            ta = max(0.0, (c["a"] - gf0 - 0.25) / float(fps))
            tb = (c["b"] - gf0 + 0.5) / float(fps)
            cues.append({"png": png[0], "x": png[1], "y": png[2], "ta": ta, "tb": tb})
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(glist)]
        for c in cues:
            cmd += ["-i", str(c["png"])]
        fc = ["[0:v]format=rgb24[bin0]"]
        cur = "[bin0]"
        for k, c in enumerate(cues):
            nxt = f"[ov{k}]"
            fc.append(f"{cur}[{k + 1}:v]overlay=x={c['x']}:y={c['y']}:format=rgb:"
                      f"enable='between(t,{c['ta']:.6f},{c['tb']:.6f})'{nxt}")
            cur = nxt
        fc.append(f"{cur}format=yuv420p[vout]")
        cmd += ["-filter_complex", ";".join(fc), "-map", "[vout]", "-an"] + _enc_vargs() + \
               ["-movflags", "+faststart", str(seg)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        if r.returncode != 0 or not seg.exists() or seg.stat().st_size < 1000:
            log(f"[base] ⚠ 자막 overlay 그룹 {gi + 1}/{len(bounds)} 실패 rc={r.returncode}: "
                f"{(r.stderr or '').strip()[-200:]}")
            for p in seg_paths + [seg]:
                try:
                    p.unlink()
                except OSError:
                    pass
            return None
        seg_paths.append(seg)
    if len(seg_paths) == 1:
        try:
            os.replace(str(seg_paths[0]), str(out_path))
        except OSError:
            return None
    else:
        clist = out_path.with_suffix(".concat.txt")
        clist.write_text("".join(f"file '{p}'\n" for p in seg_paths), encoding="utf-8")
        cat = out_path.with_suffix(".cat.mp4")
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                            "-i", str(clist), "-c", "copy", "-movflags", "+faststart", str(cat)],
                           capture_output=True, text=True, timeout=1800)
        for p in seg_paths:
            try:
                p.unlink()
            except OSError:
                pass
        if r.returncode != 0 or not cat.exists() or cat.stat().st_size < 1000:
            return None
        os.replace(str(cat), str(out_path))
    got = _probe_nb_frames(out_path)
    if got and abs(got - total_frames) > 2:
        log(f"[base] ⚠ 자막 overlay 프레임 수 불일치({got} ≠ {total_frames}) — Pillow 폴백")
        try:
            out_path.unlink()
        except OSError:
            pass
        return None
    log(f"[base] 자막 overlay 완료 — {len(bounds)}그룹 · {len(runs_all)}구간 · {total_frames}프레임 · {time.time() - t0:.1f}초")
    return out_path


# 태블릿 ffmpeg 9.1 실측(2026-12-29 · EP09 최종본 복사본): alimiter attack=1 로 PCM 을 limit -2.4 dBFS 로
# 막아도 AAC(-aac_coder fast) 인코드 뒤 true peak 이 -1.1 dBTP 로 되올라왔다(overshoot ≈ +1.3 dB).
# limit -4.4 dBFS 까지 내리면 AAC 뒤 TP -2.1 dBTP · I -14.7 LUFS 로 목표 안에 들어왔다 → 기본 리미터 여유 2.4 dB.
LIMITER_AAC_MARGIN_DB = 2.4


def finalize_loudness(mp4: Path, job: Optional[dict] = None, tag: str = "본편",
                      target_i: Optional[float] = None, target_tp: Optional[float] = None) -> dict:
    """v1.14.0 — 라우드니스/TP 통합 보정(측정 1회 → 필요 시 1회 인코드 → 보정 최대 1회).

    v1.13.5 의 normalize_loudness 2패스 × 최대 2회 + autoheal_loudness 반복(측정 6회·remux 4회
    ≈103초)을 한 알고리즘으로 합친다.
      · 목표: I = LOUDNORM_I(-14.5) ± 0.4 LUFS · TP ≤ TP 목표(기본 LOUDNORM_TP=-2.0 · job tp_target)
      · 인코드: volume={gain}dB,alimiter=limit={lim}:attack=1:release=50:level=false (영상 copy · AAC 192k)
        gain 만 필요하고 TP 여유가 충분하면 alimiter 생략 · TP 만 초과면 gain 0 + limiter
      · 동일 명령 반복 금지 · 직전보다 나빠지면 중단(단조 가드) · 보정은 최대 1회.
    반환 dict: {tag, ok, attempts, before, after, gain, lim, steps, target_i, target_tp, mode}
    """
    t_i = float(target_i if target_i is not None else LOUDNORM_I)
    t_tp = float(target_tp if target_tp is not None else LOUDNORM_TP)
    if job:
        try:
            if job.get("tp_target") is not None:
                t_tp = float(job.get("tp_target"))
        except (TypeError, ValueError):
            pass
    out: Dict[str, object] = {"tag": tag, "ok": False, "attempts": 0, "before": None, "after": None,
                              "gain": 0.0, "lim": None, "steps": [], "target_i": t_i,
                              "target_tp": t_tp, "mode": "finalize_loudness"}
    if not mp4.exists() or not _has_audio(mp4):
        out["note"] = "오디오 없음/파일 없음"
        return out
    cur = measure_loudness(mp4)
    out["before"] = cur
    if not cur.get("input_i"):
        out["note"] = "측정 실패"
        return out

    def _vals(d):
        try:
            return float(d.get("input_i")), float(d.get("input_tp"))
        except (TypeError, ValueError):
            return None, None

    def _score(iv, tv):
        # 작을수록 좋다 — I 오차(±0.4 초과분) + TP 초과분
        return max(0.0, abs(iv - t_i) - 0.4) + max(0.0, tv - t_tp)

    def _ok(iv, tv) -> bool:
        return abs(iv - t_i) <= 0.4 and tv <= t_tp + 0.001

    def _apply(gain_db: float, lim_db: Optional[float], attempt: int) -> bool:
        afs = []
        if abs(gain_db) > 0.001:
            afs.append(f"volume={gain_db:+.2f}dB")
        if lim_db is not None:
            afs.append(f"alimiter=limit={10 ** (lim_db / 20.0):.4f}:attack=1:release=50:level=false")
        af = ",".join(afs) or "anull"
        tmp = mp4.with_name(mp4.stem + ".loud.mp4")
        try:
            r = subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4),
                 "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-af", af,
                 "-c:a", "aac", "-aac_coder", AAC_CODER, "-b:a", "192k", "-ar", "48000", "-ac", "2",
                 "-movflags", "+faststart", str(tmp)],
                capture_output=True, text=True, timeout=1800)
        except Exception as e:  # noqa: BLE001
            out["steps"].append({"attempt": attempt, "error": f"{type(e).__name__}: {e}"})
            return False
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 10000:
            tmp.replace(mp4)
            return True
        out["steps"].append({"attempt": attempt, "rc": r.returncode,
                             "err": (r.stderr or "").strip()[-200:]})
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return False

    iv, tv = _vals(cur)
    if iv is None or tv is None:
        out["note"] = "측정값 해석 실패"
        return out
    out["after"] = cur
    if _ok(iv, tv):
        out["ok"] = True
        log(f"[audio] finalize {tag} — 이미 목표 충족(I={cur.get('input_i')} LUFS · TP={cur.get('input_tp')} dBTP) · 인코드 0회")
        return out
    # ── 1차: gain(±12) + 필요 시 limiter ──
    gain = max(-12.0, min(12.0, t_i - iv)) if abs(t_i - iv) > 0.4 else 0.0
    need_lim = (tv + gain) > (t_tp - 1.2)      # AAC overshoot(~+1.2dB) 여유까지 보고 리미터를 미리 건다
    lim_db = round(t_tp - LIMITER_AAC_MARGIN_DB, 2) if need_lim else None
    prev_score = _score(iv, tv)
    last_params = (round(gain, 2), lim_db)
    if not _apply(gain, lim_db, 1):
        return out
    cur2 = measure_loudness(mp4)
    out["attempts"] = 1
    out["after"] = cur2 or cur
    out["gain"] = round(gain, 2)
    out["lim"] = lim_db
    iv2, tv2 = _vals(cur2 or {})
    if iv2 is None or tv2 is None:
        return out
    out["steps"].append({"attempt": 1, "gain_db": round(gain, 2), "lim_db": lim_db,
                         "i": cur2.get("input_i"), "tp": cur2.get("input_tp")})
    log(f"[audio] finalize {tag} #1 — gain {gain:+.2f}dB"
        + (f" · limiter {lim_db:+.2f}dB(alimiter attack=1)" if lim_db is not None else " · limiter 생략")
        + f" · I={cur2.get('input_i', '?')} LUFS · TP={cur2.get('input_tp', '?')} dBTP"
        + f" (전: I={cur.get('input_i', '?')} LUFS · TP={cur.get('input_tp', '?')} dBTP)")
    if _ok(iv2, tv2):
        out["ok"] = True
        return out
    # ── 단조 가드: 1차가 직전보다 나빠지면 더 하지 않는다 ──
    score2 = _score(iv2, tv2)
    if score2 >= prev_score - 0.05:
        out["note"] = f"단조 가드 중단(score {prev_score:.2f}→{score2:.2f})"
        log(f"[audio] ⚠ finalize {tag} 단조 가드 — 1차 보정 후 개선이 없어 추가 보정을 중단합니다 "
            f"(I={cur2.get('input_i', '?')} · TP={cur2.get('input_tp', '?')})")
        return out
    # ── 보정 최대 1회 ──
    gain2 = gain
    lim2 = lim_db
    if abs(t_i - iv2) > 0.4:
        # 보정 1회 — 1차 보정 뒤 '현재 파일'(I=iv2)에 거는 증분 게인. 1차 클램프(±12dB)에 걸린 경우도 닿게 ±24dB.
        gain2 = max(-24.0, min(24.0, t_i - iv2))
    if lim2 is not None and tv2 > t_tp + 0.001:
        # 아직 TP 초과 → 리미터 한계를 2dB 더 낮춘다(태블릿 9.1 실측 기울기: limit 2dB → TP 약 1dB)
        lim2 = round(lim2 - 2.0, 2)
    elif lim2 is None and (tv2 + gain2) > (t_tp - 1.2):
        lim2 = round(t_tp - LIMITER_AAC_MARGIN_DB, 2)   # 보정 게인이 TP 를 끌어올리는 경우 → 리미터를 새로 건다
    if (round(gain2, 2), lim2) == last_params:
        out["note"] = "보정 파라미터가 1차와 동일 — 동일 명령 반복 금지"
        return out
    if not _apply(gain2, lim2, 2):
        return out
    cur3 = measure_loudness(mp4)
    out["attempts"] = 2
    out["after"] = cur3 or cur2
    out["gain"] = round(gain2, 2)
    out["lim"] = lim2
    iv3, tv3 = _vals(cur3 or {})
    out["steps"].append({"attempt": 2, "gain_db": round(gain2, 2), "lim_db": lim2,
                         "i": (cur3 or {}).get("input_i"), "tp": (cur3 or {}).get("input_tp")})
    log(f"[audio] finalize {tag} #2(보정) — gain {gain2:+.2f}dB"
        + (f" · limiter {lim2:+.2f}dB" if lim2 is not None else "")
        + f" · I={(cur3 or {}).get('input_i', '?')} LUFS · TP={(cur3 or {}).get('input_tp', '?')} dBTP")
    if iv3 is not None and tv3 is not None:
        if _ok(iv3, tv3):
            out["ok"] = True
        elif _score(iv3, tv3) >= score2 - 0.05:
            out["note"] = f"단조 가드 — 보정 2차도 개선 없음(score {score2:.2f}→{_score(iv3, tv3):.2f})"
        elif not out.get("note"):
            out["note"] = "보정 1회 후에도 목표 오차 남음"
    return out


def _v1140_worker_entry(i: int) -> dict:
    """v1.14.0 — 워커(또는 인라인) 진입점: render() 클로저 process_scene(i) 를 실행하고

    로그·QC 델타를 반환값으로 모은다(워커는 stdout 으로 직접 찍지 않는다)."""
    global QCCTX, _LOG_SINK
    _LOG_SINK = []
    _old_qc = QCCTX
    QCCTX = {}
    res: Dict[str, object] = {"i": int(i), "ok": False}
    try:
        fn = _V1140_PROCESS_SCENE
        out = fn(i) if fn is not None else None
        if isinstance(out, dict):
            res.update(out)
        res["ok"] = bool(res.get("ok"))
        res["logs"] = list(_LOG_SINK)
        res["qc"] = dict(QCCTX)
    except Exception as e:  # noqa: BLE001
        import traceback
        res["ok"] = False
        res["error"] = f"{type(e).__name__}: {e}"
        res["trace"] = traceback.format_exc()[-2000:]
        res["logs"] = list(_LOG_SINK) + [f"[v1.14] ❌ scene {int(i)+1} 처리 오류: {type(e).__name__}: {e}"]
        res["qc"] = dict(QCCTX)
    finally:
        _LOG_SINK = None
        QCCTX = _old_qc
    return res



# ════════════════════════════════════════════════════════════════════════════
# v1.17.0-track1 (2026-12-30) A4 — --remux-only: 오디오·SRT·메타만 바뀐 재먹싱(-c:v copy)
#   · 영상은 기존 최종본(base_video 또는 <out>/longform_final.mp4)을 그대로 복사(-c:v copy)
#   · 나레이션은 <out>/_src/narration.wav 재사용 · BGM·SFX 만 다시 믹스 · 라우드니스 재측정
#   · 번인 자막·UI·필터·장면 구성이 바뀐 잡은 exit 2 로 거부(선명한 안내)
#   · 기존 최종본은 <out>/longform_final.pre_remux.mp4 로 백업
# ════════════════════════════════════════════════════════════════════════════
REMUX_ONLY_VERSION = "1.0.0"


def _remux_signatures(job: dict, W: int, H: int, fps: int) -> dict:
    """A4 — remux_only 가드 전자서명.

    · video_sig      : 영상 스트림에 영향을 주는 잡·장면 값(이미지 지문·캐릭터·파츠·카메라·UI·오버레이·카드·스탬프·split·해상도·fps·장면 길이)
    · burned_sub_sig : 번인 자막 문구·스타일 값(자막이 켜져 있을 때만 · 꺼져 있으면 "")
    """
    scenes = job.get("scenes") or []
    vid_job = {k: job.get(k) for k in ("resolution", "fps", "subtitle_pass", "preset", "sub_style", "sub_font",
                                       "sub_scale", "highlight_numbers", "caption_roles", "sub_theme", "scene_gap",
                                       "end_tail_s", "encode_speed")
               if job.get(k) not in (None, "", [], {})}
    vs = {"W": int(W), "H": int(H), "fps": int(fps), "job": vid_job, "scenes": []}
    sub_on = job.get("subtitle", True) is not False
    sub_scenes = []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        bv = {k: sc.get(k) for k in ("id", "image", "kenburns", "camera", "char", "char2", "side2", "characters",
                                     "expressions", "parts", "face_parts", "expression_parts", "blink", "blink_box",
                                     "overlay", "overlays", "card", "stamps", "ui", "split", "seconds",
                                     "parts_follow_camera", "sfx", "sfx_volume", "sub_style")
              if sc.get(k) not in (None, "", [], {})}
        bv["_imgfp"] = _img_fp(sc.get("image"))
        vs["scenes"].append(bv)
        sub_scenes.append({k: sc.get(k) for k in ("id", "text", "tts_text", "sub_cues", "sub_style", "speaker",
                                                   "sub_role", "caption_role", "role", "hl")
                           if sc.get(k) not in (None, "", [], {})})
    return {"version": REMUX_ONLY_VERSION, "video_sig": _hash_obj(vs),
            "burned_sub_sig": (_hash_obj(sub_scenes) if sub_on else ""),
            "subtitle_on": sub_on}


def _remux_bgm_and_sfx(job: dict, preset: Optional[dict], scenes: List[dict], durations: List[float]) -> dict:
    """A4 — remux_only 용 BGM·SFX 해석(render() 와 같은 규칙의 축소판)."""
    bgm = job.get("bgm") if isinstance(job.get("bgm"), dict) else {}
    track = resolve_bgm_track(job, preset)
    bgm_path: Optional[Path] = None
    bgm_vol = float(bgm.get("volume") or 0.11)
    _tlow = track.strip().lower()
    if _tlow not in ("none", "off", "", "auto") and track not in BGM_TRACKS:
        _sub = LONGFORM_BGM_LEGACY.get(_tlow) or resolve_bgm_key(_tlow)
        if _sub and _sub in BGM_TRACKS:
            track = _sub
    if track not in ("none", "off", ""):
        if track in BGM_TRACKS:
            bgm_path = BGM_DIR / BGM_TRACKS[track][0]
            bgm_vol = float(BGM_TRACKS[track][3])
            if bgm.get("volume") not in (None, ""):
                try:
                    bgm_vol = max(0.02, min(1.0, float(bgm["volume"])))
                except (TypeError, ValueError):
                    pass
        elif track == "auto":
            pick = DEFAULT_BGM if DEFAULT_BGM in BGM_TRACKS else "ai_music_xgb_06_modern_daily"
            bgm_path = BGM_DIR / BGM_TRACKS[pick][0] if pick in BGM_TRACKS else None
        if bgm_path and not bgm_path.exists():
            bgm_path = None
    sfx_items: List[dict] = []
    t_cursor = 0.0
    for i, sc in enumerate(scenes):
        spec = sc.get("sfx")
        d = durations[i] if i < len(durations) else 4.5
        if spec:
            try:
                if isinstance(spec, str):
                    name, vol, start, dur, loop = spec, SFX_DEFAULT_VOL, 0.0, d, True
                elif isinstance(spec, dict):
                    name = str(spec.get("name") or spec.get("sfx") or "")
                    vol = float(spec.get("volume") if spec.get("volume") not in (None, "") else SFX_DEFAULT_VOL)
                    start = float(spec.get("start") or 0.0)
                    dur = float(spec.get("duration") or 0.0) or max(0.3, d - start)
                    loop = spec.get("loop", True) is not False
                else:
                    name = ""
                path = sfx_path(name)
                if path:
                    vol = max(0.01, min(1.0, vol))
                    start = max(0.0, min(start, max(0.0, d - 0.2)))
                    dur = max(0.3, min(dur, max(0.3, d - start)))
                    sfx_items.append({"path": path, "start": t_cursor + start, "dur": dur,
                                      "vol": vol, "loop": loop, "scene": i + 1})
            except (TypeError, ValueError):
                pass
        t_cursor += d
    return {"bgm": bgm, "bgm_path": bgm_path, "bgm_vol": bgm_vol, "sfx_items": sfx_items}


def remux_only_render(job: dict, out_dir: Path, W: int, H: int, fps: int) -> int:
    """A4 (v1.17.0-track1) — 오디오·SRT·메타만 바뀔 때 -c:v copy 재먹싱. 반환: exit code(0/2/3)."""
    t0 = time.time()
    out_mp4 = out_dir / "longform_final.mp4"
    work = out_dir / "_src"
    base_v = Path(str(job.get("base_video") or out_mp4)).expanduser()
    if not base_v.is_file():
        log(f"[remux] ❌ 기준 영상이 없습니다: {base_v} — 일반 렌더(장면 인코딩)가 먼저 필요합니다(exit 2)")
        return 2
    state_p = out_dir / "remux_state.json"
    try:
        state = json.loads(state_p.read_text(encoding="utf-8")) if state_p.is_file() else {}
    except Exception:  # noqa: BLE001
        state = {}
    sig = _remux_signatures(job, W, H, fps)
    _spass = str(job.get("subtitle_pass") or "inline").strip().lower()
    burned = bool(sig["subtitle_on"]) and _spass != "overlay"
    # ① 번인 자막 변경 거부
    if burned:
        old_sub = str(state.get("burned_sub_sig") or "")
        if not old_sub:
            log("[remux] ❌ remux_only 거부 — 번인 자막 상태 기록(remux_state.json)이 없어 자막 문구 변경 여부를 확인할 수 없습니다. "
                "일반 렌더로 한 번 완성한 뒤 쓰거나 subtitle_pass=\"overlay\" 를 쓰세요(exit 2)")
            return 2
        if old_sub != str(sig["burned_sub_sig"]):
            log("[remux] ❌ remux_only 거부 — 번인 자막 문구/스타일이 바뀌었습니다. inline 자막은 영상에 구워져 있어 "
                "재먹싱(-c:v copy)으로 반영할 수 없습니다. 자막이 바뀐 컷만 --only-cuts 로 재렌더하거나 "
                "subtitle_pass=\"overlay\" 를 쓰세요(exit 2)")
            return 2
    # ② 영상 구성(UI·필터·이미지·캐릭터 등) 변경 거부
    old_vid = str(state.get("video_sig") or "")
    if old_vid and old_vid != str(sig["video_sig"]):
        log("[remux] ❌ remux_only 거부 — 영상 구성(이미지·캐릭터·파츠·카메라·UI·오버레이·장면 구성)이 바뀌었습니다. "
            "영상 스트림 변경은 remux_only 범위 밖입니다 → 전체/부분 재렌더를 쓰세요(exit 2)")
        return 2
    # ③ 나레이션(기존 _src/narration.wav) 필요
    narration = work / "narration.wav"
    if not (narration.is_file() and narration.stat().st_size > 1000):
        log(f"[remux] ❌ remux_only 거부 — 기존 나레이션({narration}) 이 없습니다. "
            "TTS·타이밍은 일반 렌더 또는 --only-cuts 로 먼저 만든 뒤 실행하세요(exit 2)")
        return 2
    # ④ 기준 영상 프로브 — 길이·영상 파라미터
    _bp: dict = {}
    if RC is not None and hasattr(RC, "probe_segment"):
        try:
            _bp = RC.probe_segment(base_v)
        except Exception:  # noqa: BLE001
            _bp = {}
    video_total = float(_bp.get("format_duration") or 0.0)
    if video_total <= 0.1:
        try:
            video_total = float(probe_duration(str(base_v)) or 0.0)
        except Exception:  # noqa: BLE001
            video_total = 0.0
    if video_total <= 0.1:
        log(f"[remux] ❌ 기준 영상 길이를 읽지 못했습니다: {base_v}(exit 2)")
        return 2
    try:
        _nar_sec = wav_seconds(narration)
    except Exception:  # noqa: BLE001
        _nar_sec = 0.0
    # 장면별 길이 — 상태 기록 우선(없으면 seconds 또는 균등 배분)
    scenes = job.get("scenes") or []
    try:
        durations = [float(x) for x in (state.get("durations") or [])]
    except Exception:  # noqa: BLE001
        durations = []
    if len(durations) != len(scenes):
        _n = max(1, len(scenes))
        durations = [float((sc or {}).get("seconds") or 4.5) for sc in scenes]
        _ds = sum(durations) or 1.0
        durations = [d * max(0.1, video_total) / _ds for d in durations]
    total = float(sum(durations))
    if total <= 0.1:
        total = video_total
    # ⑤ BGM·SFX 재믹스 설정
    preset: Optional[dict] = None
    try:
        _ctx_p = _acting_tts_context(job)
        preset = _ctx_p.get("preset")
    except Exception:  # noqa: BLE001
        preset = None
    _bs = _remux_bgm_and_sfx(job, preset, scenes, durations)
    bgm = _bs["bgm"]; bgm_path = _bs["bgm_path"]; bgm_vol = _bs["bgm_vol"]; sfx_items = _bs["sfx_items"]
    duck_on = bool(bgm.get("duck", False))
    # ⑥ ffmpeg — 영상 copy + 오디오 필터 그래프(나레이션·BGM·SFX)
    tmp_out = out_dir / "longform_final.remux.tmp.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(base_v)]
    idx = 1
    nar_i = idx
    cmd += ["-i", str(narration)]
    idx += 1
    bgm_i = None
    if bgm_path:
        bgm_i = idx
        cmd += ["-stream_loop", "-1", "-i", str(bgm_path)]
        idx += 1
    sfx_idx = []
    for it in sfx_items:
        sfx_idx.append((idx, it))
        cmd += (["-stream_loop", "-1"] if it["loop"] else []) + ["-i", str(it["path"])]
        idx += 1
    fc: List[str] = []
    base: List[str] = []
    sfxs: List[str] = []
    fade = ""
    if video_total > END_FADE_S + 0.2:
        fade = f",afade=t=out:st={max(0.0, video_total - END_FADE_S):.2f}:d={END_FADE_S:.2f}"
    if bgm_i is not None and duck_on:
        fc.append(f"[{nar_i}:a]aresample=48000,volume=1.0,atrim=0:{video_total:.2f},asplit=2[nar][narside]")
        fc.append(f"[{bgm_i}:a]aresample=48000,volume={bgm_vol:.3f},atrim=0:{video_total:.2f}[bg0]")
        fc.append("[bg0][narside]sidechaincompress=threshold=0.06:ratio=3:attack=20:release=350[bg]")
        base = ["[nar]", "[bg]"]
    else:
        fc.append(f"[{nar_i}:a]aresample=48000,volume=1.0,atrim=0:{video_total:.2f}[nar]")
        base.append("[nar]")
        if bgm_i is not None:
            fc.append(f"[{bgm_i}:a]aresample=48000,volume={bgm_vol:.3f},atrim=0:{video_total:.2f}[bg]")
            base.append("[bg]")
    for k, (src_i, it) in enumerate(sfx_idx):
        delay = int(round(it["start"] * 1000))
        fc.append(f"[{src_i}:a]aresample=48000,atrim=0:{it['dur']:.2f},asetpts=N/SR/TB,"
                  f"volume={it['vol']:.3f},adelay={delay}|{delay}[sfx{k}]")
        sfxs.append(f"[sfx{k}]")
    tail_fx = f",atrim=0:{video_total:.2f}{fade}[aout]"
    if base and sfxs:
        if len(base) == 1:
            fc.append(f"{base[0]}anull[nb]")
        else:
            fc.append(f"{''.join(base)}amix=inputs={len(base)}:duration=longest:dropout_transition=0[nb]")
        fc.append(f"[nb]{''.join(sfxs)}amix=inputs={len(sfxs) + 1}:duration=longest:"
                  f"dropout_transition=0:normalize=0{tail_fx}")
    elif base:
        if len(base) == 1:
            fc.append(f"{base[0]}apad{tail_fx}")
        else:
            fc.append(f"{''.join(base)}amix=inputs={len(base)}:duration=longest:dropout_transition=0{tail_fx}")
    elif sfxs:
        fc.append(f"{''.join(sfxs)}amix=inputs={len(sfxs)}:duration=longest:dropout_transition=0:"
                  f"normalize=0,apad{tail_fx}")
    cmd += ["-filter_complex", ";".join(fc), "-map", "0:v", "-map", "[aout]"] + _enc_aargs() + ["-ar", "48000", "-ac", "2"]
    cmd += ["-c:v", "copy", "-shortest", "-movflags", "+faststart", str(tmp_out)]
    log(f"[remux] 시작 — {base_v.name} 영상 -c:v copy · 오디오 재믹스 (nav={'on' if bgm_path else 'off'} · "
        f"bgm={bgm_path.name if bgm_path else 'none'} vol={bgm_vol} · SFX {len(sfx_items)} · {video_total:.1f}s)")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not tmp_out.exists() or tmp_out.stat().st_size < 10000:
        log(f"[remux] ❌ ffmpeg 실패 rc={r.returncode}: {(r.stderr or '').strip()[-300:]}")
        try:
            if tmp_out.exists():
                tmp_out.unlink()
        except OSError:
            pass
        return 3
    # ⑦ 기존 최종본 백업 후 교체 (.pre_remux.mp4)
    try:
        if out_mp4.is_file() and base_v.resolve() == out_mp4.resolve():
            shutil.copyfile(out_mp4, out_dir / "longform_final.pre_remux.mp4")
        os.replace(str(tmp_out), str(out_mp4))
    except Exception as e:  # noqa: BLE001
        log(f"[remux] ❌ 최종본 교체 실패: {type(e).__name__}: {e}")
        return 3
    # ⑧ 라우드니스 재측정·보정(오디오만 재인코드 · 영상 copy)
    rep: Dict[str, object] = {"version": REMUX_ONLY_VERSION, "base_video": str(base_v),
                              "video_total": round(video_total, 3), "remux_only": True,
                              "bgm": (bgm_path.name if bgm_path else "none"), "bgm_vol": bgm_vol,
                              "sfx": len(sfx_items)}
    if job.get("normalize", True) is not False:
        _fin = finalize_loudness(out_mp4, job, tag="remux")
        rep["loudness"] = _fin.get("after")
        rep["finalize_loudness"] = _fin
        QCCTX["finalize_loudness"] = _fin
        log(f"[remux] 라우드니스 {'OK' if _fin.get('ok') else 'WARN'} · "
            f"I={(_fin.get('after') or {}).get('input_i', '?')} LUFS · "
            f"TP={(_fin.get('after') or {}).get('input_tp', '?')} dBTP · attempts={_fin.get('attempts')}")
    # ⑨ 상태·리포트 갱신(자막·영상 서명 유지)
    try:
        state.update({"version": REMUX_ONLY_VERSION, "video_sig": sig["video_sig"],
                      "burned_sub_sig": sig["burned_sub_sig"], "subtitle_on": sig["subtitle_on"],
                      "durations": [round(d, 3) for d in durations], "total": round(total, 3),
                      "engine": VERSION, "last_remux_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        state_p.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        log(f"[remux] ⚠ 상태 기록 실패: {type(e).__name__}: {e}")
    try:
        QCCTX["remux_only"] = rep
        rep["report"] = str(write_qc_reports(out_dir, job, None, rep) or "")
    except Exception:  # noqa: BLE001
        pass
    log(f"[remux] ✅ 완료 — longform_final.mp4 (-c:v copy 재먹싱 · {time.time() - t0:.1f}s)")
    return 0


def render(job: dict, out_dir: Path) -> int:
    t_start = time.time()
    QCCTX.clear()                     # v1.9.6 — 이번 렌더의 QC 리포트 재료 초기화
    # 지침서 스냅샷 버전·검사 항목을 로그 맨 앞에 남긴다(2026-12-14)
    _log_guide_banner()
    # ── 프리셋 적용은 해상도·fps 를 읽기 **전**에 (2026-12-11 v1.7.0)
    job = apply_preset(job)
    global ENCODE_SPEED, AAC_CODER
    ENCODE_SPEED = encode_speed_from_job(job)
    AAC_CODER = aac_coder_from_job(job)
    try:
        _min_gap_ms = float(job.get("min_gap_ms") if job.get("min_gap_ms") not in (None, "") else 100.0)
    except (TypeError, ValueError):
        _min_gap_ms = 100.0
    _min_gap_s = max(0.02, min(0.5, _min_gap_ms / 1000.0))
    try:
        _first_cut_pad_ms = float(job.get("first_cut_pad_ms") or 0.0)
    except (TypeError, ValueError):
        _first_cut_pad_ms = 0.0
    _first_cut_pad_s = max(0.0, min(0.25, _first_cut_pad_ms / 1000.0))
    log(f"[audio-opt] aac_coder={AAC_CODER} min_gap_ms={_min_gap_s * 1000:.0f} "
        f"first_cut_pad_ms={_first_cut_pad_s * 1000:.0f}")
    # ── v1.17.0-track1 A5 — -aac_coder fast 기본값 자가점검(0.3초 무음 인코드)
    _aac_sc = aac_coder_selfcheck(AAC_CODER)
    QCCTX["aac_coder_check"] = _aac_sc
    if _aac_sc.get("ok"):
        log(f"[audio-opt] -aac_coder {AAC_CODER} 기본 적용·자가점검 PASS")
    else:
        log(f"[audio-opt] ⚠ -aac_coder {AAC_CODER} 자가점검 WARN — {_aac_sc.get('err')}")
    if strict_preset_enabled(job):
        _sp_viol = strict_preset_violations(job)
        if _sp_viol:
            for _v in _sp_viol[:20]:
                log(f"[preset-lock] ❌ {_v}")
            log(f"[longform] ❌ strict_preset — 공식 프리셋 변조 {len(_sp_viol)}건(exit 2)")
            QCCTX["precheck"] = {"verdict": "FAIL", "counts": {"errors": len(_sp_viol)},
                                 "errors": [{"id": "preset_lock", "message": v} for v in _sp_viol],
                                 "warnings": []}
            QCCTX["precheck_verdict"] = "FAIL"
            write_qc_reports(out_dir, job, None, {})
            return 2
        log(f"[preset-lock] ✅ 공식 프리셋 무결성 확인 — {canonical_tts_preset(job.get('tts_preset'))}")
    # ── v1.17.0-track1 B1 — 저속·늘임 말투 precheck ERROR (일괄 speed < 1.10 차단)
    if not slow_speed_precheck(job):
        _ssg = QCCTX.get("slow_speed_gate") or {}
        QCCTX["precheck"] = {"verdict": "FAIL", "counts": {"errors": len(_ssg.get("errors") or [])},
                             "errors": _ssg.get("errors") or [], "warnings": _ssg.get("warnings") or [],
                             "slow_speed": _ssg}
        QCCTX["precheck_verdict"] = "FAIL"
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except Exception:  # noqa: BLE001
            pass
        write_qc_reports(out_dir, job, None, {})
        return 2
    res = str(job.get("resolution") or DEFAULT_RESOLUTION)
    W, H = (1920, 1080) if str(res).startswith("1080") else (1280, 720)
    if ENCODE_SPEED == "qc":
        # 검수용 저해상도 — 그리는 픽셀 수부터 줄여 렌더 자체를 빠르게 한다(16:9 유지).
        #   1080p → 960x540 · 720p → 640x360
        W = max(320, (W // 2) // 2 * 2)
        H = max(180, (H // 2) // 2 * 2)
    try:
        fps = int(job.get("fps") or DEFAULT_FPS)
    except (TypeError, ValueError):
        fps = DEFAULT_FPS
    if fps not in (15, 20, 24, 25, 30):
        fps = DEFAULT_FPS
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / "_src"
    work.mkdir(exist_ok=True)

    scenes = job.get("scenes") or []
    if not scenes:
        log("[longform] ❌ scenes 가 비어 있습니다")
        return 2

    # ── v1.13.0 (2026-12-27) TTS 연기(acting) 게이트 — 우회 흔적 즉시 차단(하드 락)
    #    job tts_hash_lock=false · env TTS_HASH_LOCK=0 · CLI --skip-acting-gate 같은 흔적이 보이면
    #    그 자체로 반려(exit 2). 새 게이트는 어떤 옵션으로도 끌 수 없다.
    _ACTING_VERIFIED_SHA.clear()
    _ACTING_PROBE_STATE["checked"] = False
    _ACTING_PROBE_STATE["models"] = {}
    _ACTING_ASR_CACHE.clear()
    _ACTING_GIVEN_WAVS.clear()
    _ACTING_GIVEN_WAVS.update(acting_given_wav_map(job, scenes))
    _byp = acting_bypass_report(job)
    QCCTX["acting_gate"] = _byp
    QCCTX["acting_gate_hist"] = [{"stage": "bypass", "verdict": _byp.get("verdict"),
                                  "counts": _byp.get("counts"), "violations": _byp.get("violations")}]
    if _byp.get("verdict") == "FAIL":
        for _v in _byp.get("violations") or []:
            log(f"[acting] ❌ 우회 시도 감지 — {_v.get('kind')}:{_v.get('key')}={_v.get('value')}")
        log("[longform] ❌ TTS 연기 게이트 우회 불가 — 우회 옵션 흔적이 있어 렌더를 중단합니다(exit 2). "
            "tts_hash_lock=false / TTS_HASH_LOCK=0 / --skip-acting-gate 같은 옵션을 제거하세요")
        QCCTX["precheck"] = {"verdict": "FAIL", "counts": _byp.get("counts"),
                             "errors": _byp.get("errors"), "warnings": [], "acting_gate": _byp}
        QCCTX["precheck_verdict"] = "FAIL"
        write_qc_reports(out_dir, job, None, {})
        return 2

    # ── v1.13.4 연기 전달 모드 검증 — speech_metadata 는 gemini-3.8-* 전용(2.5 는 prompt_inline 필수)
    _job_style_mode = "prompt_inline"
    _job_model_ctx = ""
    try:
        _ctx_pre = _acting_tts_context(job)
        _job_style_mode = str(_ctx_pre.get("style_mode") or "prompt_inline")
        _job_model_ctx = str(_ctx_pre.get("model") or "")
    except Exception as e:  # noqa: BLE001
        log(f"[acting] ❌ 연기 전달 모드 설정 불가 — {type(e).__name__}: {e}")
        QCCTX["precheck"] = {"verdict": "FAIL", "counts": {"errors": 1},
                             "errors": [{"id": "__style_mode__", "message": str(e)[:200]}], "warnings": []}
        QCCTX["precheck_verdict"] = "FAIL"
        write_qc_reports(out_dir, job, None, {})
        return 2
    log(f"[acting] 연기 전달 모드 style_mode={_job_style_mode} · model={_job_model_ctx}")

    # ── v1.17.0-track1 A4 — --remux-only: 오디오·SRT·메타만 바뀐 재먹싱(-c:v copy) 전용 경로
    if job.get("remux_only") is True or str(job.get("remux_only")).strip().lower() in ("1", "true", "on", "yes"):
        return remux_only_render(job, out_dir, W, H, fps)

    # ── v1.11.0 (2026-12-26) 증분 재렌더 — `--only-scenes S76` / `S55,S58` (또는 job only_scenes)
    #    지정한 컷 ID(또는 1-based 장면 번호)만 장면 캐시를 무시하고 다시 굽는다. 나머지는 캐시 재사용.
    _only_raw = (job.get("only_scenes") or job.get("rebuild_scenes") or job.get("patch_cuts")
                 or job.get("only_cuts") or [])
    if job.get("base_video") not in (None, ""):
        log(f"[rebuild] base_video 참조 — {job.get('base_video')} (증분 렌더는 캐시 재사용으로 병합·비교용으로만 기록)")
        if not job.get("changed_scenes_old"):
            job["changed_scenes_old"] = job.get("base_video")
    if isinstance(_only_raw, str):
        _only_raw = [x.strip() for x in _only_raw.replace(" ", ",").split(",") if x.strip()]
    elif isinstance(_only_raw, (int, float)):
        _only_raw = [str(int(_only_raw))]
    _only_ids = {str(x).strip().upper() for x in (_only_raw or []) if str(x).strip()}
    _only_nums = {int(_x) for _x in _only_ids if _x.isdigit()}
    if _only_ids:
        _hit_ids = [str(sc.get("id") or f"{k + 1}") for k, sc in enumerate(scenes)
                    if str(sc.get("id") or "").strip().upper() in _only_ids or (k + 1) in _only_nums]
        log(f"[rebuild] only_scenes={','.join(sorted(_only_ids))} — 매칭된 컷 {len(_hit_ids)}개만 "
            f"장면 캐시를 무시하고 다시 굽습니다({', '.join(_hit_ids[:20]) or '없음'})"
            + (" · 경고: 매칭된 컷 없음 — 컷 ID를 확인하세요" if not _hit_ids else ""))

    # ── 화면 자막 한글 숫자 자동 차단 (v1.9.4 · 2026-12-22) — precheck 실행 조건과 무관하게 항상 게이트
    #    tts_text(한글 독음)는 정상이므로 검사하지 않는다. 예외만 --allow-hangul-numbers.
    if job.get("allow_hangul_numbers") is True:
        log("[qc] 화면 자막 한글 숫자 검사 예외(--allow-hangul-numbers) — 건너뜀")
    elif job.get("subtitle", True) is not False:
        _hangul = hangul_number_issues(job)
        if _hangul:
            for _h in _hangul[:60]:
                log(f"[qc] ❌ [{_h['field']}] {_h['message']}")
                if _h.get("context"):
                    log(f"     구절: …{_h['context']}…")
            _hscenes = list(dict.fromkeys(str(_h["field"]) for _h in _hangul))
            log(f"[qc] ❌ 화면 자막 한글 숫자 {len(_hangul)}건 ({len(_hscenes)}컷: "
                f"{', '.join(_hscenes[:12])}{'…' if len(_hscenes) > 12 else ''}) — "
                "화면 자막은 아라비아 숫자로 표기하세요(tts_text 한글 독음은 그대로 가능). "
                "불가피한 예외만 --allow-hangul-numbers")
            log("[longform] ❌ precheck 화면 자막 한글 숫자 FAIL — 렌더를 중단합니다")
            QCCTX["precheck"] = {"verdict": "FAIL", "counts": {"errors": len(_hangul), "hangul_numbers": len(_hangul)},
                                 "errors": _hangul, "warnings": []}
            QCCTX["precheck_verdict"] = "FAIL"
            write_qc_reports(out_dir, job, None, {})
            return 2

    # ── v1.12.0 display vs tts_text · 폰트 글리프(□) 게이트 — FAIL 이면 렌더 중단
    if job.get("subtitle", True) is not False:
        _disp_rep = display_tts_gate(job)
        if _disp_rep is not None:
            QCCTX["display_tts"] = _disp_rep
            if str(_disp_rep.get("verdict") or "") == "FAIL":
                for _e in (_disp_rep.get("errors") or [])[:60]:
                    log(f"[qc] ❌ [{_e.get('id')}] {_e.get('message')}")
                log(f"[longform] ❌ precheck display/tts·글리프 FAIL "
                    f"{len(_disp_rep.get('errors') or [])}건 — 렌더를 중단합니다")
                QCCTX["precheck"] = {"verdict": "FAIL", "counts": _disp_rep.get("counts"),
                                     "errors": _disp_rep.get("errors"),
                                     "warnings": _disp_rep.get("warnings") or [],
                                     "display_tts": _disp_rep}
                QCCTX["precheck_verdict"] = "FAIL"
                write_qc_reports(out_dir, job, None, {})
                return 2

    # ── v1.12.1 tts_text SHA256 잠금 게이트 — sidecar 불일치·누락이면 렌더 전에 exit 2 하드 차단
    _tts_lock_rep = tts_hash_lock_gate(job, scenes, job.get("audio") or [])
    if _tts_lock_rep is not None:
        QCCTX["tts_hash_lock"] = _tts_lock_rep
        if _tts_lock_rep.get("verdict") == "FAIL":
            log("[longform] ❌ precheck tts_text SHA256 잠금 FAIL — 렌더를 중단합니다(exit 2). "
                "WAV 옆 .sha256 sidecar 의 tts_text_sha256 을 장면 tts_text 와 맞추거나 WAV 를 다시 합성하세요")
            QCCTX["precheck"] = {"verdict": "FAIL", "counts": _tts_lock_rep.get("counts"),
                                 "errors": _tts_lock_rep.get("errors"), "warnings": [],
                                 "tts_hash_lock": _tts_lock_rep}
            QCCTX["precheck_verdict"] = "FAIL"
            write_qc_reports(out_dir, job, None, {})
            return 2

    # ── v1.13.0 TTS 연기(acting) 게이트 — 렌더 전 precheck (하드 차단 · 우회 불가 · 항상 실행)
    #    넘겨받은 WAV(job audio[] / scenes[].audio)의 sidecar 연기 증명 + F0 억양 변동을 본다.
    #    엔진이 직접 합성할 컷(아직 WAV 없음)은 pending → 합성 직후(post_synth)에 반드시 검사한다.
    _act_pre_wavs = dict(_ACTING_GIVEN_WAVS)
    _act_rep = acting_gate_run(job, scenes, _act_pre_wavs, stage="precheck", allow_pending=True)
    QCCTX["acting_gate"] = _act_rep
    if _act_rep.get("verdict") == "FAIL":
        log("[longform] ❌ precheck TTS 연기 게이트 FAIL — 렌더를 중단합니다(exit 2). "
            "sidecar(<wav>.sha256)에 tts_style·style_mode=prompt_inline·tts_prompt_sha256·"
            "style_in_prompt=true 를 기록하고, 연기 지시를 프롬프트 인라인으로 실제 합성하세요")
        QCCTX["precheck"] = {"verdict": "FAIL", "counts": _act_rep.get("counts"),
                             "errors": _act_rep.get("errors"), "warnings": [], "acting_gate": _act_rep}
        QCCTX["precheck_verdict"] = "FAIL"
        write_qc_reports(out_dir, job, None, {})
        return 2

    # ── v1.13.3 TTS 연기 게이트 — 받은 오디오(given) 지시문 누수 전수 검사 (컷별 ASR · 전 컷)
    if _ACTING_GIVEN_WAVS:
        _act_asr_pre = acting_cut_asr_gate(job, scenes, _ACTING_GIVEN_WAVS, stage="precheck",
                                           state_path=(out_dir / "asr_gate_state.json"))
        if _act_asr_pre.get("verdict") == "FAIL":
            log("[longform] ❌ precheck 컷별 ASR 지시문 누수 전수 검사 FAIL — 렌더를 중단합니다(exit 2). "
                "지시문을 낭독한 컷은 그대로 쓰지 말고 다시 합성하세요")
            QCCTX["precheck"] = {"verdict": "FAIL", "counts": _act_asr_pre.get("counts"),
                                 "errors": _act_asr_pre.get("errors"), "warnings": [],
                                 "acting_cut_asr": _act_asr_pre}
            QCCTX["precheck_verdict"] = "FAIL"
            write_qc_reports(out_dir, job, None, {})
            return 2

    # ── v1.13.4 speech_metadata 잡은 받은 오디오(given) 렌더로 제출돼도 probe_ok 영수증을 강제한다
    if _job_style_mode == "speech_metadata" and _ACTING_GIVEN_WAVS:
        _probe_pre = _acting_probe_require(job, scenes, out_dir, _job_model_ctx,
                                           default_style=str(job.get("tts_style") or DEFAULT_TTS_STYLE))
        if _probe_pre is not None:
            QCCTX["precheck"] = {"verdict": "FAIL", "counts": {"errors": 1},
                                 "errors": [{"id": "__probe__",
                                             "message": "probe_ok 영수증 없음/불합격 — speech_metadata 렌더 차단"}],
                                 "warnings": [], "acting_probe": _probe_pre}
            QCCTX["precheck_verdict"] = "FAIL"
            write_qc_reports(out_dir, job, None, {})
            return 2

    # ── v1.9.6 (2026-12-23) 표정 자동 매핑 · 매핑 불가 하드 차단 ──
    #    cry/nervous/insomnia 처럼 프리셋에 없는 표정은 의미 기반 안전 매핑표로 가장 가까운
    #    보유 표정으로 자동 매핑한다. 후보조차 없으면 조용히 base 로 넘기지 않고 렌더를 막는다.
    _expr_plan = expression_issues(job)
    if _expr_plan["mappings"]:
        QCCTX["expression_map"] = _expr_plan["mappings"]
        for _m in _expr_plan["mappings"]:
            log(f"[expr] [{_m['id']}] 캐릭터 '{_m['char']}' 표정 '{_m['requested']}' 없음 → "
                f"'{_m['mapped']}' 자동 매핑")
    if _expr_plan["missing"]:
        for _m in _expr_plan["missing"]:
            log(f"[qc] ❌ [{_m['id']}] 캐릭터 '{_m['char']}' 에 표정 '{_m['requested']}' 이 없고 자동 매핑 후보도 없습니다 "
                f"— 보유 표정: {', '.join(_m['available']) or '없음'}")
        log("[longform] ❌ 표정 매핑 불가(precheck FAIL) — 렌더를 중단합니다. 프리셋이 가진 표정으로 바꾸세요")
        QCCTX["precheck"] = {"verdict": "FAIL", "counts": {"errors": len(_expr_plan["missing"])},
                             "errors": [{"type": "expression_missing", **m, "message":
                                         f"{m['id']} 표정 '{m['requested']}' 없음 — 보유: {', '.join(m['available']) or '없음'}"}
                                        for m in _expr_plan["missing"]], "warnings": []}
        QCCTX["precheck_verdict"] = "FAIL"
        write_qc_reports(out_dir, job, None, {})
        return 2

    # ── 렌더 전 자동 검수(precheck) — FAIL 이면 무거운 작업 전에 즉시 중단 (2026-12-11)
    #    2026-12-13 사용자 지시 — --skip-qc / job skip_qc 로 검사를 건너뛸 수 없다.
    #    2026-12-23 v1.9.6 — 『엑스의 고백』(channel jp/xgoback · preset/tts_preset xgoback*)은
    #      auto_trim·qc 미지정이어도 precheck·postcheck 2단 QC 를 강제한다.
    _xgb_job = is_xgoback_job(job)
    _qc_force = _xgb_job or auto_trim_on(job) or job.get("qc") is True
    if job.get("skip_qc") is True:
        log("[qc] ⚠ skip_qc=true 요청 — 무시하고 2단 QC 를 강제 실행합니다")
        _qc_force = True
    if _qc_force:
        if not qc_precheck(job):
            log("[longform] ❌ longform_qc precheck FAIL — 렌더를 중단합니다 "
                "(검수 우회는 막혀 있습니다. 대본을 고친 뒤 다시 실행하세요)")
            write_qc_reports(out_dir, job, None, {})
            return 2
    else:
        log("[qc] 프리셋/auto_trim 아님 · 『엑스의 고백』 아님 — precheck 생략"
            "(QC 는 --preset xgoback · channel jp/xgoback 또는 job qc:true 일 때)")

    # ── parts_follow_camera 점검 (v1.10.3 · 2026-12-25) — 조용히 꺼지는 컷은 WARN + precheck 경고
    _pf_warns = parts_follow_audit(scenes)
    if _pf_warns:
        for _w in _pf_warns:
            log(f"[qc] ⚠ parts_follow_camera [{_w.get('field')}] {_w.get('message')}")
        try:
            _pre_d = QCCTX.get("precheck")
            if isinstance(_pre_d, dict):
                _pre_d.setdefault("warnings", []).extend(_pf_warns)
                if str(_pre_d.get("verdict") or "").upper() == "PASS":
                    _pre_d["verdict"] = "WARN"
                    QCCTX["precheck_verdict"] = "WARN"
        except Exception:  # noqa: BLE001
            pass

    # ── v1.17.0-track1 B5 — 눈 검출 실패 자동 FAIL(precheck) + closed_patch 수동 옵션 정식 지원
    if not blink_eyes_gate_run(job, scenes, W, H):
        _beg = QCCTX.get("blink_eye_gate") or {}
        QCCTX["precheck"] = {"verdict": "FAIL", "counts": {"errors": len(_beg.get("errors") or [])},
                             "errors": _beg.get("errors") or [], "warnings": _beg.get("warnings") or [],
                             "blink_eye": _beg}
        QCCTX["precheck_verdict"] = "FAIL"
        write_qc_reports(out_dir, job, None, {})
        return 2

    # ── v1.9.7 (2026-12-23) 정통 워잭 주인공 자동 생성 + 화풍 자동 검수/빠꾸(FAIL) 게이트 ──
    #    job/캐릭터 메타에 나이·성별·머리·옷·직업이 있거나 hero_gen/hero_image 가 있으면 돌린다.
    #    FAIL(HERO_STYLE_FAIL) 이면 본편을 진행하지 않고 exit 2 — hero_style_qa.json 저장.
    if HERO_GEN is not None and HERO_GEN.hero_gen_enabled(job):
        _hero_rep = HERO_GEN.run_hero_gate(job, out_dir, log=log)
        QCCTX["hero_style"] = {
            "verdict": _hero_rep.get("verdict"), "reason": _hero_rep.get("reason"),
            "hero_image": _hero_rep.get("hero_image"), "sheet": _hero_rep.get("sheet"),
            "qa_path": _hero_rep.get("qa_path"), "profile": _hero_rep.get("profile"),
            "violations": _hero_rep.get("violations") or [], "feedback": _hero_rep.get("feedback") or "",
            "note": _hero_rep.get("note") or "",
            "attempts": [{"attempt": a.get("attempt"), "source": a.get("source"),
                          "verdict": (a.get("check") or {}).get("verdict"),
                          "model": (a.get("check") or {}).get("model"),
                          "violations": (a.get("check") or {}).get("violations") or [],
                          "feedback": (a.get("check") or {}).get("feedback") or "",
                          "note": (a.get("check") or {}).get("note") or ""}
                         for a in (_hero_rep.get("attempts") or [])],
        }
        if _hero_rep.get("verdict") != "PASS":
            log("[longform] ❌ HERO_STYLE_FAIL — 주인공 화풍 검수 실패로 렌더를 중단합니다 "
                "(사유·비교 시트: hero_style_qa.json)")
            try:
                _pre_now = dict(QCCTX.get("precheck") or {})
                _errs = list(_pre_now.get("errors") or [])
                _errs.append({"type": "hero_style", "field": "hero",
                              "message": ("HERO_STYLE_FAIL — "
                                          + ", ".join(str(x) for x in (_hero_rep.get("violations") or []))
                                          + (" · " + str(_hero_rep.get("note") or ""))[:260])})
                _pre_now.setdefault("warnings", [])
                _counts = dict(_pre_now.get("counts") or {})
                _counts["errors"] = len(_errs)
                _pre_now.update({"verdict": "FAIL", "errors": _errs, "counts": _counts})
                QCCTX["precheck"] = _pre_now
                QCCTX["precheck_verdict"] = "FAIL"
            except Exception:  # noqa: BLE001
                pass
            write_qc_reports(out_dir, job, None, {})
            return 2
        _hid = _hero_rep.get("hero_char_id") or "default"
        job = HERO_GEN.apply_hero_to_job(job, _hero_rep)
        log(f"[hero] ✅ HERO_STYLE PASS — 새 주인공 1장을 '{_hid}' 캐릭터 base 로 적용: "
            f"{_hero_rep.get('hero_image')}")

    # ── 샘플 프리뷰 — 본편 전에 4장면만 20~30초로 뽑아 BGM·발음·배치를 확인한다
    preview = bool(job.get("preview_sample") or job.get("preview"))
    preview_scenes: List[int] = []
    sel = job.get("preview_scenes")
    if isinstance(sel, list) and sel:
        for v in sel:
            try:
                idx = int(v)
            except (TypeError, ValueError):
                continue
            if 0 <= idx < len(scenes) and idx not in preview_scenes:
                preview_scenes.append(idx)
    elif preview:
        n = len(scenes)
        if n <= 4:
            preview_scenes = list(range(n))
        else:
            # 대사 길이 기준 0·1/3·2/3·끝 지점의 장면을 골라 본편 전체 결을 보여 준다
            lens = [max(1, len(str(s.get("text") or ""))) for s in scenes]
            total_len = float(sum(lens))
            acc = 0.0
            picks: List[int] = []
            for k in range(4):
                target = total_len * k / 3.0
                acc = 0.0
                idx = 0
                for j, ln in enumerate(lens):
                    acc += ln
                    if acc >= target:
                        idx = j
                        break
                picks.append(idx)
            preview_scenes = sorted(set(picks))
    if preview_scenes:
        preview = True
        log(f"[preview] 원본 장면 {', '.join(str(i + 1) for i in preview_scenes)}번만 먼저 렌더합니다")

    # ── 자막 폰트
    font_name = str(job.get("font") or "Pretendard-Bold.otf")
    font_path = FONT_DIR / font_name
    if not font_path.exists():
        cands = sorted(FONT_DIR.glob("*.otf")) + sorted(FONT_DIR.glob("*.ttf"))
        font_path = cands[0] if cands else Path("/system/fonts/DroidSans.ttf")

    global SUB_STYLE
    SUB_STYLE = norm_sub_style(job.get("sub_style") or job.get("subtitle_style") or "box")
    speaker_color = None
    _sc = str(job.get("speaker_color") or "").strip().lstrip("#")
    if len(_sc) == 6:
        try:
            speaker_color = tuple(int(_sc[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            speaker_color = None
    sub_scale = float(job.get("sub_scale") or 1.0)
    # 자막 속 숫자·금액·단위는 기본으로 노란색(#FFE033) — 롱폼 기본값(2026-12-05)
    hl_numbers = job.get("highlight_numbers", True) is not False
    QCCTX["font_px"] = {"resolution": f"{W}x{H}", "sub_scale": sub_scale,
                        "underline_px": max(24, int(H * 0.062 * sub_scale)),
                        "underline_max_w": int(W * 0.78)}
    # ── 와따씨식 자막 역할 색 (2026-12-16 v1.8.0) — sub_theme wattasi 또는 caption_roles
    caption_theme = WFX.build_caption_theme(job) if WFX is not None else None
    _wattasi_theme_on = bool(caption_theme)
    spk_overrides = WFX.speaker_overrides(job, _wattasi_theme_on) if WFX is not None else None
    if caption_theme:
        log("[style] 와따씨 자막 역할 색 ON — " + ", ".join(sorted(caption_theme))
            + (" · 화자색 " + ", ".join((spk_overrides or {}).keys()) if spk_overrides else ""))
    _stamp_font = (FONT_DIR / "Pretendard-Black.otf") if (FONT_DIR / "Pretendard-Black.otf").exists() else font_path
    _bold_font = (FONT_DIR / "Pretendard-Bold.otf") if (FONT_DIR / "Pretendard-Bold.otf").exists() else font_path
    log(f"[style] {W}x{H}@{fps} highlight_numbers={'on' if hl_numbers else 'off'} "
        f"encode_speed={ENCODE_SPEED}"
        + (" (mediacodec ok)" if ENCODE_SPEED == "hw" and hw_encoder_ok() else ""))
    # ⚡ 자막만 빠르게 교체 — base_cache: 자막 뺀 장면 클립을 캐시 / reuse_base: 있으면 자막 패스만
    base_mode = bool(job.get("base_cache")) or bool(job.get("reuse_base"))
    _subs_on = bool(job.get("subtitle", True))   # 2026-12-21 무자막 마스터: 자막 번인을 굽는 렌더인지
    if base_mode:
        log("[base] 자막을 뺀 장면 클립을 캐시합니다"
            + (" · reuse_base: 캐시가 있으면 장면·TTS를 건너뛰고 자막만 다시 입힙니다"
               if job.get("reuse_base") else " (다음에 reuse_base 로 자막만 교체)"))

    if preview_scenes:
        scenes = [scenes[i] for i in preview_scenes]

    # ── 캐릭터 프레임 (job.character + job.characters{id:...} — 장면별 선택)
    def load_charset(spec: dict, tag: str) -> Optional[dict]:
        spec = dict(spec or {})
        preset_name = str(spec.get("preset") or "").strip()
        preset: dict = {}
        if preset_name:
            loaded = load_preset(preset_name)
            if loaded:
                preset = loaded
                # 프리셋 기본값 위에 job 이 준 값이 이긴다(부분 오버라이드).
                merged = {k: v for k, v in preset.items() if k in ("scale", "side", "x_ratio", "bottom_ratio", "flip")}
                merged.update({k: v for k, v in spec.items() if v not in (None, "")})
                spec = merged
            else:
                log(f"[warn] 캐릭터 프리셋 '{preset_name}' 을 찾지 못했습니다 ({PRESET_DIR})")
        frames_spec: dict = dict(preset.get("frames") or {})
        frames_spec.update({k: v for k, v in (spec.get("frames") or {}).items() if str(v or "").strip()})
        # B4 — 레거시 *_mouth_half 프레임은 폐지된 3단 입 파일이라 무시한다(2단 고정)
        for _lk in list(frames_spec):
            if _is_legacy_half_key(_lk):
                log(f"[legacy] 캐릭터 {tag} frames '{_lk}' 는 폐지된 3단 입(half) 파일 — 무시합니다(B4)")
                frames_spec.pop(_lk, None)
        # 커스텀 파츠가 하나라도 있으면(프리셋 포함) 기본(builtin) 파츠로 메우지 않는다.
        # (메우면 그 장면만 다른 캐릭터로 튄다 — 2026-12-04 수정)
        has_custom = any(str(v or "").strip() for v in frames_spec.values())
        # 머리 파츠는 프레임 루프 전에 한 번만 읽는다(모든 표정 프레임에 같은 머리).
        hair_spec = spec.get("hair")
        hair_img = load_hair(hair_spec, work, W, H) if isinstance(hair_spec, dict) else None
        erase_src = str(hair_spec.get("erase_src") or "").strip() if isinstance(hair_spec, dict) else ""
        hair_erase = load_hair({"src": erase_src}, work, W, H) if erase_src else None
        # 표정 키 무제한 — 리깅 4종 뒤에 이 캐릭터가 가진 모든 표정 키를 붙인다.
        keys: List[str] = []
        for k in list(RIG_KEYS) + list(FRAME_KEYS) + sorted(frames_spec):
            if k not in keys:
                keys.append(k)
        sprites: Dict[str, Image.Image] = {}
        loaded: set = set()     # v1.9.5 — 실제 파일에서 연 파츠 키(없는 파츠와 기본값 base 를 구분)
        char_h = int(H * float(spec.get("scale") or 0.60))
        for idx, key in enumerate(keys):
            src = frames_spec.get(key)
            if src:
                path = resolve_image(src, work, 90 + idx, W, H)
            else:
                path = None if has_custom else builtin_frame(key)
            if not path:
                continue
            try:
                im = Image.open(path).convert("RGBA")
                # 머리 파츠는 **원본 해상도에서** 얹은 뒤 평소대로 축소한다(보간 1회).
                # 좌우 반전보다 먼저 합성되므로 왼쪽 배치에서도 머리가 같이 뒤집힌다.
                if hair_img is not None:
                    im = hair_overlay(im, hair_img, hair_spec, hair_erase)
                ratio = char_h / im.height
                sprites[key] = im.resize((max(1, int(im.width * ratio)), char_h), Image.Resampling.LANCZOS)
                loaded.add(key)      # v1.9.5 — 파일이 실제로 열린 파츠만 '있음'으로 센다
            except Exception as e:  # noqa: BLE001
                log(f"[warn] 캐릭터 {tag}.{key} 열기 실패: {e}")
        if "base" not in sprites:
            return None
        # 이 캐릭터에 없는 파츠는 오직 **이 캐릭터의 base** 로만 대체한다(default 캐릭터 금지).
        for key in keys:
            sprites.setdefault(key, sprites["base"])
        if hair_img is not None:
            log(f"[hair] char={tag} {hair_spec.get('id') or hair_spec.get('src')} "
                f"w={hair_spec.get('w')} rot={hair_spec.get('rot')} {W}x{H}")
        rig_ok = {k for k in RIG_KEYS if k in sprites and (k in frames_spec or not has_custom)}
        expr_keys = {k for k in frames_spec if k not in RIG_KEYS}
        if not has_custom:      # 내장(wojak) 캐릭터는 기존과 같이 smile/surprise/sad 표정을 쓴다
            expr_keys |= {k for k in FRAME_KEYS if k not in RIG_KEYS}
        # v1.9.5 (2026-12-23) — 표정별 리깅 파츠 인식 + 정합성 가드
        #   `despair_mouth_open` 처럼 표정 이름 뒤에 리깅 접미사가 붙은 파일을 그 표정의 입/눈으로 쓴다.
        #   base 리깅과 같은 자리(마진 허용)에서만 달라지는 파일만 채택한다 — 다른 포즈/구도 파일이나
        #   얼굴 좌표가 어긋난 파일은 강제 합성하지 않고 정적인 표정으로 둔다(그림 깨짐 방지).
        _base_rig_box: Dict[str, Optional[tuple]] = {}
        for _rk in EXPR_RIG_SUFFIXES:
            if _rk in loaded:
                _base_rig_box[_rk] = _sprite_diff_box(sprites["base"], sprites[_rk])
        _rig_margin = max(12, int(round(char_h * 0.03)))
        expr_rig: Dict[str, Dict[str, str]] = {}
        for _e in sorted(loaded):
            if _e in RIG_KEYS or any(_e.endswith("_" + _rk) for _rk in EXPR_RIG_SUFFIXES):
                continue
            _got: Dict[str, str] = {}
            for _rk in EXPR_RIG_SUFFIXES:
                _ek = f"{_e}_{_rk}"
                if _ek not in loaded:
                    continue
                _box = _sprite_diff_box(sprites[_e], sprites[_ek])
                _ref = _base_rig_box.get(_rk)
                if _box is None:
                    _ok = False      # 표정 그림과 똑같은 파일 — 움직임이 없으니 쓸 이유도 없다
                elif _ref is not None:
                    _ok = _box_within(_box, _ref, _rig_margin)
                else:
                    # base 리깅이 없는 프리셋 — 바뀐 영역이 캐릭터 높이의 25% 박스 안일 때만
                    _lim = int(char_h * 0.25)
                    _ok = (_box[2] - _box[0]) <= _lim and (_box[3] - _box[1]) <= _lim
                if _ok:
                    _got[_rk] = _ek
                else:
                    log(f"[warn] 캐릭터 {tag} 표정 '{_e}' 전용 리깅 '{_ek}' 정합성 불일치 — 정적 표정 유지"
                        f"(diff={_box} 기준={_ref})")
            if _got:
                expr_rig[_e] = _got
        side = str(spec.get("side") or "right")
        # 기본 에셋은 왼쪽을 보고 있다. 왼쪽에 놓는 순간 자동 좌우 반전해서
        # 오른쪽(주인공)을 바라보게 한다 — `flip:false` 면 끈다.
        flip = spec.get("flip")
        flip = True if flip is None else bool(flip)
        if side == "left" and flip:
            sprites = {k: ImageOps.mirror(v) for k, v in sprites.items()}
        x = int(W * float(spec.get("x_ratio") or (0.755 if side == "right" else 0.245)))
        bottom = int(H * float(spec.get("bottom_ratio") or 1.02))
        exprs = [k for k in frames_spec if k not in RIG_KEYS]
        log(f"[layout] char={tag} {W}x{H} side={side} flip={side == 'left' and flip} "
            f"scale={char_h/H:.2f} preset={preset_name or '-'} expressions={len(exprs)}"
            f"({','.join(exprs[:14])}{'...' if len(exprs) > 14 else ''})"
            + (f" expr_rig={len(expr_rig)}(" + ",".join(f"{k}:{len(v)}" for k, v in sorted(expr_rig.items())) + ")"
               if expr_rig else ""))
        sig = {
            "id": tag, "h": char_h, "scale": round(float(spec.get("scale") or 0.60), 4),
            "side": side, "flip": bool(side == "left" and flip), "x": x, "bottom": bottom,
            "builtin": not has_custom, "preset": preset_name,
            "hair": ({k: (hair_spec.get(k) if k != "src" else _spec_hash(str(hair_spec.get("src"))))
                      for k in ("id", "src", "w", "rot", "ax", "ay")}
                     if hair_img is not None else None),
            "frames": {k: _spec_hash(str(v)) for k, v in sorted(frames_spec.items()) if str(v or "").strip()},
        }
        if expr_rig:
            # v1.9.5 — 표정별 리깅을 쓰는 캐릭터는 장면 캐시 서명을 바꾼다(v1.9.4 정지 컷 재사용 금지)
            sig["expr_rig"] = {k: sorted(v) for k, v in sorted(expr_rig.items())}
        return {"sprites": sprites, "x": x, "bottom": bottom, "side": side, "sig": sig,
                "preset": preset_name, "rig": rig_ok, "expr_keys": expr_keys, "expr_rig": expr_rig}

    charsets: Dict[str, dict] = {}
    if job.get("character"):
        cs = load_charset(job.get("character") or {}, "default")
        if cs:
            charsets["default"] = cs
    for cid, spec in (job.get("characters")
                      if isinstance(job.get("characters"), dict) else {}).items():
        cs = load_charset(spec or {}, str(cid))
        if cs:
            charsets[str(cid)] = cs
    if not charsets:
        cs = load_charset({}, "builtin")
        if not cs:
            log("[longform] ❌ 기본 캐릭터 이미지가 없습니다")
            return 2
        charsets["default"] = cs
    default_cs = charsets.get("default") or next(iter(charsets.values()))
    try:   # v1.9.6 — 표정 리깅 적용 현황을 QC 리포트에 남긴다
        _rig_rows = {}
        for _cid, _cs in charsets.items():
            _er = _cs.get("expr_rig") or {}
            _rig_rows[str(_cid)] = (f"{len(_er)}표정/" + ",".join(f"{k}:{len(v)}" for k, v in sorted(_er.items()))
                                    if _er else "0(정적)")
        QCCTX["expr_rig"] = _rig_rows
    except Exception:  # noqa: BLE001
        pass

    _SCALED: Dict[str, dict] = {}

    def _scaled_charset(cs: dict, cid: str, scale: float) -> dict:
        """장면에서 캐릭터 크기(scale)만 바꿔 쓸 때 — 같은 (id, scale)은 한 번만 리사이즈."""
        key = f"{cid}@{round(float(scale), 3)}"
        if key in _SCALED:
            return _SCALED[key]
        target_h = max(8, int(H * float(scale)))
        base_h = max(1, int(cs.get("sig", {}).get("h") or target_h))
        if abs(target_h - base_h) <= 1:
            _SCALED[key] = cs
            return cs
        sprites = {}
        for k, im in cs["sprites"].items():
            r = target_h / max(1, im.height)
            sprites[k] = im.resize((max(1, int(im.width * r)), target_h), Image.Resampling.LANCZOS)
        sig = dict(cs.get("sig") or {})
        sig.update({"id": key, "h": target_h, "scale": round(float(scale), 4)})
        out = dict(cs)
        out.update({"sprites": sprites, "sig": sig})
        _SCALED[key] = out
        return out

    def _scene_placements(sc: dict, idx: int = -1) -> List[dict]:
        """장면 하나의 캐릭터 배치 목록 — 한 명/투샷/없음 모두 여기서 정한다.

        받는 형태:
          char:"c0"                       한 명
          char:"c0", char2:"c1"           두 명(기본 좌우로 갈라 배치)
          char:"c0", char2:"c1", side2:"left"
          characters:["c0","c1"] 또는 [{id,side,expression,x_ratio,bottom_ratio}] — 2명 이상
          expressions:{c0:"smile",c1:"rage"} 또는 항목별 expression
        """
        raw_list = sc.get("characters")
        items: List[dict] = []
        if isinstance(raw_list, list) and raw_list:
            for it in raw_list:
                if isinstance(it, str):
                    items.append({"id": it})
                elif isinstance(it, dict):
                    items.append(dict(it))
        elif sc.get("char") == "none":
            items = []
        elif sc.get("char") or sc.get("char2"):
            items.append({"id": str(sc.get("char") or "default")})
            if sc.get("char2"):
                second = {"id": str(sc.get("char2"))}
                if sc.get("side2"):
                    second["side"] = str(sc.get("side2"))
                items.append(second)
        else:
            items.append({"id": "default"})
        # id 별 표정 — 항목 지정 > expressions{} > 한 명이면 장면 expression
        exprs = sc.get("expressions") if isinstance(sc.get("expressions"), dict) else {}
        out: List[dict] = []
        used_sides = set()
        for n, it in enumerate(items):
            cid = str(it.get("id") or it.get("char") or it.get("preset") or "default")
            cs = charsets.get(cid)
            if cs is None and it.get("preset"):
                cs = load_charset({"preset": it.get("preset")}, cid)
                if cs:
                    charsets[cid] = cs
            if cs is None:
                if cid == "none":
                    continue
                log(f"[warn] scene 캐릭터 '{cid}' 가 없어 default 로 그립니다")
                cs = default_cs
                cid = "default"
            expr = str(it.get("expression") or exprs.get(cid) or "")
            if not expr and len(items) == 1:
                expr = str(sc.get("expression") or "base")
            expr = expr or "base"
            if expr not in cs.get("expr_keys", set()) and expr != "base":
                _keys = cs.get("expr_keys") or set()
                _use, _how = map_expression(expr, _keys)
                if _how == "mapped":
                    log(f"[expr] 캐릭터 '{cid}' 표정 '{expr}' 없음 → '{_use}' 자동 매핑 "
                        f"(가진 표정: {','.join(sorted(k for k in _keys if k != 'base')[:14]) or '없음'})")
                    QCCTX.setdefault("expression_map", []).append(
                        {"scene": idx + 1, "id": str(sc.get("id") or f"scene {idx + 1}"),
                         "char": cid, "requested": expr, "mapped": _use})
                    expr = _use
                else:
                    log(f"[expr] ❌ 캐릭터 '{cid}' 에 표정 '{expr}' 이 없고 자동 매핑 후보도 없습니다 "
                        f"— 보유 표정: {', '.join(sorted(k for k in _keys if k != 'base')) or '없음'}")
                    expr = "base"
            # 장면에서 크기만 바꿔 쓰기 ("characters":[{"id":"c2","scale":1.28}])
            if it.get("scale") not in (None, ""):
                try:
                    cs = _scaled_charset(cs, cid, float(it.get("scale")))
                except (TypeError, ValueError):
                    pass
            side = str(it.get("side") or cs.get("side") or "right")
            # 같은 편에 두 명이 겹치면 두 번째를 반대쪽으로 보낸다(투샷 기본).
            if len(items) > 1 and side in used_sides:
                side = "left" if side == "right" else "right"
            used_sides.add(side)
            x = int(W * float(it.get("x_ratio") or (cs["x"] / W)))
            bottom = int(H * float(it.get("bottom_ratio") or (cs["bottom"] / H)))
            out.append({"id": cid, "cs": cs, "expr": expr, "x": x, "bottom": bottom, "side": side})
        return out

    # ── 장면별 오디오 (TTS 또는 넘겨받은 파일)
    #    TTS 결과는 장면 오디오 해시로 캐시에 남긴다 — 대사·목소리·속도가 같으면 다시 합성하지 않는다.
    audio_specs = job.get("audio") or []
    tts_on = job.get("tts")
    if tts_on is None:
        tts_on = not audio_specs
    voice = str(job.get("voice") or DEFAULT_VOICE)
    try:
        tts_speed = float(job.get("speed") or DEFAULT_SPEED)
    except (TypeError, ValueError):
        tts_speed = DEFAULT_SPEED
    tts_speed = max(0.75, min(1.6, tts_speed))
    tts_style = str(job.get("tts_style") or DEFAULT_TTS_STYLE)
    channel = str(job.get("channel") or "rescenews")
    # 숫자 자동 한글 발음 — sc["tts_text"] 가 없으면 대사 속 숫자를 읽기 좋은 한글로 바꿔 TTS 에 넘긴다.
    #   (자막은 원문 숫자 그대로 — 화면에는 "8,200만 원", 음성은 "팔천이백만 원")
    auto_num = job.get("auto_tts_numbers", True) is not False
    tts_clean = job.get("tts_clean", True) is not False
    # TTS 엔진 선택 — "gemini" 면 Cloud TTS(Chirp3-HD) 를 건너뛰고 Gemini TTS 로만 합성한다.
    #   Gemini TTS 만 tts_style 감정·억양 지시문을 연기에 반영한다(2026-12-04 v4 드라마 연기 테스트).
    tts_engine = str(job.get("tts_engine") or "").strip().lower()
    # ── 확정 TTS 프리셋 (2026-12-12 태쁘님 확정) ─────────────────────────────
    #   job["tts_preset"] = "xgoback_main"(기본) | "xgoback_save" — 모델·보이스·스타일·배속·무음 상한을 한 번에 건다.
    preset_name = job.get("tts_preset")
    preset: Optional[dict] = None
    if isinstance(preset_name, dict):
        preset = dict(preset_name)
        preset_name = str(preset.get("name") or "inline")
    else:
        preset_name = str(preset_name or "").strip()
    if not preset_name and (str(job.get("preset") or "").strip().lower() in ("xgoback", "xgoback_wattasi")
                            or str(job.get("channel") or "").strip().lower() in ("jp", "xgoback")):
        preset_name = DEFAULT_TTS_PRESET
    if str(preset_name).strip().lower() in ("off", "none", "legacy", "original", "예전"):
        preset_name = ""
        log("[tts] tts_preset=off — 예전 기본 음성(Cloud Algenib·기본 속도)으로 합성합니다")
    elif not preset_name:
        # 롱폼 엔진은 엑스의 고백 엔진이다 — 프리셋을 안 주면 확정 TTS(메인)로 간다 (2026-12-12)
        preset_name = DEFAULT_TTS_PRESET
    if preset is None and preset_name:
        preset = _resolve_tts_preset(preset_name)
        if preset is None:
            log(f"[tts] 알 수 없는 TTS 프리셋 '{preset_name}' — 확정 메인 프리셋으로 대신 합성합니다")
            preset = _resolve_tts_preset(DEFAULT_TTS_PRESET)
    tts_model = ""
    batch_wavs: Dict[int, Path] = {}
    if preset:
        voice = str(preset.get("voice") or voice)
        tts_engine = str(preset.get("engine") or "gemini").lower()
        try:
            tts_speed = float(preset.get("atempo") or tts_speed)
        except (TypeError, ValueError):
            pass
        tts_style = str(preset.get("style") or tts_style)
        tts_model = str(preset.get("model") or "")
        log(f"[tts] 프리셋 {preset.get('name', preset_name)} — {preset.get('label', '')} "
            f"model={tts_model or 'default'} voice={voice} atempo={tts_speed:.2f} "
            f"stop_silence<={_preset_stop_silence(preset):.2f}s "
            f"batch={'on' if preset.get('batch') else 'off'}"
            + (f" temperature={preset.get('temperature'):g}" if preset.get("temperature") is not None else "")
            + (f" api={tts_api_tag(tts_model or None)}" if tts_model else ""))
    log(f"[tts] voice={voice} speed={tts_speed:.2f} engine={tts_engine or 'auto'} "
        f"style={'preset' if (preset and preset.get('style')) else ('custom' if job.get('tts_style') else 'default')} "
        f"auto_num={'on' if auto_num else 'off'}")
    style_mode = _job_style_mode
    log(f"[acting] TTS 합성 연기 전달 모드 style_mode={style_mode}")
    croot = cache_root(job)
    global _ACTIVE_PIN_JOB
    _pin_id = str(job.get("job_id") or out_dir.name or "job")
    _ACTIVE_PIN_JOB = _pin_id
    if RC is not None:
        try:
            RC.manifest_pin(croot, [], _pin_id)
        except Exception:  # noqa: BLE001
            pass
    scene_wavs: List[Optional[Path]] = []
    _tts_origin: Dict[int, str] = {}
    tts_hits = 0
    num_converted = 0
    # 일괄 톤 고정 — 같은 화자·톤의 컷을 문단 묶음으로 1회 합성한 뒤 무음 경계로 나눈다.
    _want_batch = job.get("tts_batch")
    _batch_on = bool(preset.get("batch")) if (_want_batch is None and preset) else bool(_want_batch)
    if _batch_on:
        # v1.13.0 연기 게이트 — 묶음 합성은 컷별 연기 지시·프롬프트 해시 증명이 불가능해 하드 차단.
        #   컷마다 프롬프트 인라인(`[연기지시] 대사`)으로 따로 합성한다.
        log("[acting] 일괄 합성(batch) 대신 컷별 prompt-inline 합성으로 진행합니다 — 연기 게이트 하드 락")
        _batch_on = False
    if False and preset and _batch_on and tts_on:
        batch_wavs = synthesize_batch(scenes, audio_specs, work, croot, preset, voice, tts_style,
                                      tts_speed, tts_model, channel, auto_num, tts_clean,
                                      min_gap_s=_min_gap_s, first_cut_pad_s=_first_cut_pad_s)
    # ════════════════════════════════════════════════════════════════════════
    # v1.17.0-track1 A1+A3 (2026-12-30) — TTS 캐시 speed 분리 · 병렬 사전 합성 · 하드 캡
    #   A1: 캐시 키에서 speed 분리(v3) — base WAV(atempo 전) 보존 · speed 만 바뀌면 로컬 atempo 파생 WAV.
    #       구 키(v1.16 이하 · speed 포함)는 legacy 조회로 그대로 재사용(재합성 0).
    #   A3: 동시 4~6워커 사전 합성(라운드로빈 키 풀 · 429 65s 쿨다운 · 2→4→8→16s 백오프)
    #       + 하드 캡: 컷당 최대 2테이크 · 편당 총 110회(--allow-extra-take 만 컷당 예외).
    # ════════════════════════════════════════════════════════════════════════
    _tts_budget = TtsTakeBudget(job, _ACTING_CLI_ARGV)
    _tts_key_pool = None
    try:
        _tks = _acting_tts_keys()
    except Exception:  # noqa: BLE001
        _tks = []
    if _tks and RC is not None and hasattr(RC, "TtsKeyPool"):
        _tts_key_pool = RC.TtsKeyPool(_tks)
    _TTS_PROBE_LOCK = threading.Lock()

    def _tts_cache_keys(lplan):
        return tts_cache_keys_a1(lplan["tts_src"], lplan["sc_voice"], lplan["sc_style"],
                                 lplan["sc_engine"], lplan["sc_model"], lplan["sc_preset_mode"],
                                 preset, style_mode, channel, tts_clean, lplan["sc_speed"])

    def _tts_plan_for(i, sc):
        """장면 1개의 TTS 합성 계획(대사·화자·스타일·속도·프리셋 모드·캐시 키)."""
        nonlocal num_converted
        raw_text = str(sc.get("text") or "")
        if sc.get("tts_text"):
            tts_src = str(sc.get("tts_text"))
            _conv, _nc = tts_numerals(tts_src)   # 남은 아라비아 숫자만 안전 변환(이중 변환 없음)
            if _nc:
                tts_src = _conv
                num_converted += 1
                _note_tts_num(_nc, str(sc.get("tts_text")), _conv)
        elif auto_num:
            tts_src, _nc = tts_numerals(raw_text)   # v1.9.6 — TTS 전용 독음 변환기
            if tts_src != raw_text:
                num_converted += 1
                _note_tts_num(_nc, raw_text, tts_src)
        else:
            tts_src = raw_text
        # 장면별 화자 분리 — scenes[].voice / tts_style / speed 가 있으면 그 장면만 바꿔 합성한다.
        sc_voice = str(sc.get("voice") or "").strip() or voice
        sc_style = str(sc.get("tts_style") or "").strip() or tts_style
        sc_style = _speech_style_for_mode(sc_style, _job_style_mode)
        try:
            sc_speed = float(sc.get("speed")) if sc.get("speed") not in (None, "") else tts_speed
        except (TypeError, ValueError):
            sc_speed = tts_speed
        sc_speed = max(0.75, min(1.6, sc_speed))
        # 프리셋 모드 — 컷이 자기 목소리를 지정하지 않았으면 확정 사양으로 간다.
        sc_preset_mode = bool(preset) and not sc.get("voice")
        # 'gemini:ko-KR-Chirp3-HD-Algenib' 처럼 앞에 붙이면 Gemini TTS 로만 합성한다.
        sc_engine = str(sc.get("tts_engine") or tts_engine).strip().lower()
        if sc_voice.lower().startswith("gemini:"):
            sc_voice = sc_voice.split(":", 1)[1].strip()
            sc_engine = "gemini"
        if sc_engine == "gemini" and "-" in sc_voice:
            # ko-KR-Chirp3-HD-Algenib → Algenib : Cloud TTS 로 가지 않고 Gemini 음성으로 합성
            sc_voice = sc_voice.rsplit("-", 1)[-1]
        sc_model = tts_model if sc_preset_mode else ""
        plan = {"sid": str(sc.get("id") or f"scene {i + 1}"), "tts_src": tts_src, "sc_voice": sc_voice,
                "sc_style": sc_style, "sc_speed": sc_speed, "sc_preset_mode": sc_preset_mode,
                "sc_engine": sc_engine, "sc_model": sc_model}
        plan["akey"], plan["akey_legacy"] = _tts_cache_keys(plan)
        return plan

    def _cache_sidecars_ok(i, sc, plan, wp: Path) -> bool:
        if tts_hash_lock_enabled(job):
            _hchk = tts_sidecar_check(wp, plan["tts_src"])
            if not _hchk["ok"]:
                log(f"[tts-hash] ⚠ scene {i+1} 캐시 WAV sidecar {_hchk['reason']} — {_hchk['detail']} → 재합성")
                return False
        if RC is not None and hasattr(RC, "acting_sidecar_problems"):
            _hc_side = read_tts_sidecar(wp)
            _hc_probs = RC.acting_sidecar_problems(_hc_side, sc)
            if not _hc_probs and str((_hc_side or {}).get("tts_style") or "").strip() != " ".join(plan["sc_style"].split()):
                _hc_probs = ["tts_style_mismatch"]
            if _hc_probs:
                log(f"[acting] ⚠ scene {i+1} 캐시 WAV 연기 증명 불합격({','.join(_hc_probs[:3])}) → 재합성")
                return False
        return True

    def _sync_derived_sidecar(base_wav: Path, derived_wav: Path, speed: float, tts_src: str):
        try:
            if derived_wav == base_wav:
                return
            base_side = read_tts_sidecar(base_wav) or {}
            cur = read_tts_sidecar(derived_wav) or {}
            if (cur and cur.get("tts_text_sha256") == base_side.get("tts_text_sha256")
                    and cur.get("tts_prompt_sha256") == base_side.get("tts_prompt_sha256")
                    and cur.get("wav_sha256") == file_sha256(derived_wav)):
                return
            extra = {k: v for k, v in base_side.items()
                     if k not in ("v", "lock", "lock_version", "tts_text_sha256", "tts_text", "wav_file",
                                  "wav_bytes", "wav_sha256", "written_at")}
            extra["source"] = "engine_cache_atempo"
            extra["atempo"] = round(float(speed), 4)
            extra["derived_from"] = base_wav.name
            write_tts_sidecar(derived_wav, tts_src, extra)
        except Exception as e:  # noqa: BLE001
            log(f"[tts-atempo] ⚠ 파생 WAV sidecar 동기화 실패: {type(e).__name__}: {e}")

    def _tts_cache_lookup(i, sc, plan):
        """A1 — 새 키(speed 분리) → 구 키(legacy) 순 캐시 조회 → speed 파생 WAV 경로 반환."""
        hit = cache_get(croot, "tts", plan["akey"])
        if hit and _cache_sidecars_ok(i, sc, plan, hit["dir"] / "tts.wav"):
            base_wav = hit["dir"] / "tts.wav"
            sp = float(plan["sc_speed"])
            if abs(sp - 1.0) < 0.0005:
                log(f"[tts] scene {i+1}/{len(scenes)} 캐시 재사용 ({hit.get('seconds', 0):.2f}s · base)")
                return {"wav": base_wav, "hit": hit, "legacy": False}
            if RC is not None and hasattr(RC, "derive_atempo_file"):
                der = Path(hit["dir"]) / f"tts_{RC.tts_speed_tag(sp)}.wav"
                r = RC.derive_atempo_file(base_wav, der, sp)
                if r.get("applied"):
                    log(f"[tts-atempo] scene {i+1}/{len(scenes)} 속도 {sp:.3f} — 캐시 base → 로컬 atempo "
                        f"{r.get('seconds', 0):.2f}s (재합성 0회)")
                _sync_derived_sidecar(base_wav, Path(r["path"]), sp, plan["tts_src"])
                log(f"[tts] scene {i+1}/{len(scenes)} 캐시 재사용 ({hit.get('seconds', 0):.2f}s · atempo {sp:.3f}"
                    + (" · 파생 재사용)" if r.get("cached") else " · 파생 생성)"))
                return {"wav": Path(r["path"]), "hit": hit, "legacy": False}
            return {"wav": base_wav, "hit": hit, "legacy": False}
        # 구 키(v1.16 이하 · speed 포함) — 기존 캐시는 이미 atempo 적용본이라 그대로 쓴다
        hit_l = cache_get(croot, "tts", plan["akey_legacy"])
        if hit_l and _cache_sidecars_ok(i, sc, plan, hit_l["dir"] / "tts.wav"):
            log(f"[tts] scene {i+1}/{len(scenes)} 구 키(speed 포함) 캐시 재사용 — legacy ({hit_l.get('seconds', 0):.2f}s)")
            return {"wav": hit_l["dir"] / "tts.wav", "hit": hit_l, "legacy": True}
        return None

    def _tts_synth_one(i, sc, plan) -> dict:
        """A3 — 컷 1개 합성(테이크 루프·하드 캡) → 모든 게이트 통과분만 캐시 커밋."""
        sid = plan["sid"]; tts_src = plan["tts_src"]; sc_voice = plan["sc_voice"]
        sc_style = plan["sc_style"]; sc_speed = plan["sc_speed"]; sc_model = plan["sc_model"]
        sc_preset_mode = plan["sc_preset_mode"]
        tmp_base = work / f"tts_{i:02d}.base.wav"
        tmp_der = work / f"tts_{i:02d}.wav"
        with _TTS_PROBE_LOCK:
            _probe_block = _acting_probe_require(
                job, scenes, out_dir,
                (sc_model or os.environ.get("TTS_MODEL") or "gemini-3.8-flash-tts").strip(),
                default_style=tts_style)
        if _probe_block is not None:
            return {"ok": False, "reason": "probe_ok", "probe_block": _probe_block}
        if not _tts_budget.can_take(sid):
            return {"ok": False, "reason": "cut_takes_exhausted",
                    "takes": _tts_budget.takes_of(sid), "max_takes": _tts_budget.max_takes_per_cut,
                    "last_reason": ""}
        _act_info: Optional[dict] = None
        _last_reason = ""
        _takes = 0
        while _tts_budget.can_take(sid):
            if not _tts_budget.record_call(sid):
                return {"ok": False, "reason": "tts_episode_cap_reached", "takes": _takes,
                        "cap": _tts_budget.episode_cap, "last_reason": _last_reason}
            _takes += 1
            try:
                log(f"[tts] scene {i+1}/{len(scenes)} voice={sc_voice} speed={sc_speed:.2f} "
                    f"engine={plan['sc_engine'] or 'auto'} style={'custom' if sc_style else 'default'}"
                    f" style_mode={style_mode}" + (f" model={sc_model}" if sc_model else "")
                    + f" · take {_takes}/{_tts_budget.max_takes_per_cut}")
                if sc_preset_mode:
                    # 확정 사양(v1.12.0): 합성 → stop_silence 선절단 → (A1: base 저장) atempo 파생 → 게이트
                    _stop_sil = _preset_stop_silence(preset)
                    _stop_db = int(float(preset.get("tighten_db") or -42))
                    _act_info = synthesize_tts_acting(tts_src, sc_style, sc_voice, tmp_base,
                                                      model=sc_model or None,
                                                      temperature=preset.get("temperature"),
                                                      style_mode=style_mode, key_pool=_tts_key_pool)
                    tighten_silence(tmp_base, _stop_sil, _stop_db)
                    if tts_clean:
                        clean_tts_wav(tmp_base)
                else:
                    # 비프리셋 잡도 연기 프롬프트 인라인 Gemini 합성만 사용
                    _gv = sc_voice.rsplit("-", 1)[-1] if "-" in sc_voice else sc_voice
                    _act_info = synthesize_tts_acting(tts_src, sc_style, _gv, tmp_base,
                                                      model=sc_model or None,
                                                      style_mode=style_mode, key_pool=_tts_key_pool)
                    if tts_clean:
                        clean_tts_wav(tmp_base)
                # A1 — base(atempo 전) → speed 파생 WAV(로컬 ffmpeg atempo, 비파괴)
                if RC is not None and hasattr(RC, "derive_atempo_file"):
                    _dr = RC.derive_atempo_file(tmp_base, tmp_der, sc_speed)
                    _derived = Path(_dr["path"])
                else:
                    shutil.copyfile(tmp_base, tmp_der)
                    if abs(sc_speed - 1.0) > 0.01:
                        _apply_atempo(tmp_der, sc_speed)
                    _derived = tmp_der
                if not (_derived.exists() and _derived.stat().st_size > 1000 and tmp_base.exists()
                        and tmp_base.stat().st_size > 1000):
                    _last_reason = "empty_audio"
                    continue
                _gate = _tts_cut_gate(_derived)
                if not _gate.get("ok"):
                    _last_reason = f"cut_gate:{_gate.get('reason')}"
                    log(f"[tts] ⚠ scene {i+1}/{len(scenes)} 컷 자동 게이트 불합격({_gate.get('reason')})")
                    continue
                _side_extra = {"source": "engine_synth", "scene_id": str(sc.get("id") or ""),
                               "voice": sc_voice, "model": (_act_info or {}).get("model") or sc_model,
                               "tts_style_source": ("scene" if str(sc.get("tts_style") or "").strip()
                                                    else "job_or_preset"),
                               "atempo": round(float(sc_speed), 4)}
                if _act_info:
                    _side_extra.update(_acting_side_fields(sc_style, tts_src, _act_info))
                write_tts_sidecar(_derived, tts_src, _side_extra)
                # 합성 직후 컷별 연기(F0)·지시문 누수(ASR) 검사 — 불합격이면 테이크 소모 후 재합성
                _cg = acting_cut_check(_derived, read_tts_sidecar(_derived), sc)
                _cl = acting_cut_asr_check(_derived, sc, auto_num=auto_num, default_style=tts_style)
                if _cg.get("verdict") == "FAIL" or _cl.get("verdict") == "FAIL":
                    _last_reason = "acting_gate"
                    log(f"[acting] ⚠ scene {i+1}/{len(scenes)} 합성 컷 [{sc.get('id')}] 연기/누수 불합격"
                        f"(gate={_cg.get('verdict')} asr={_cl.get('verdict')}) — take {_takes}/{_tts_budget.max_takes_per_cut}")
                    QCCTX.setdefault("acting_cut_inline_rows", []).append(
                        {"cut": sid, "gate_row": _cg, "asr_row": _cl, "take": _takes})
                    continue
                # ── 통과분만 커밋 — base WAV(atempo 전)를 캐시에, 파생 WAV 는 캐시 디렉터리에
                cache_put(croot, "tts", plan["akey"], {"tts.wav": tmp_base},
                          {"seconds": round(wav_seconds(tmp_base), 3), "voice": sc_voice,
                           "speed": 1.0, "base_speed": 1.0, "atempo": round(float(sc_speed), 4),
                           "speed_split": 1,
                           "stop_silence": round(_preset_stop_silence(preset) if sc_preset_mode else 0.0, 3),
                           "text": tts_src[:400]})
                _cidir = croot / "tts" / plan["akey"]
                _base_c = _cidir / "tts.wav"
                _side_c = dict(_side_extra)
                write_tts_sidecar(_base_c, tts_src, _side_c)
                if abs(sc_speed - 1.0) < 0.0005:
                    wav_out = _base_c
                else:
                    _tag = (RC.tts_speed_tag(sc_speed) if (RC is not None and hasattr(RC, "tts_speed_tag"))
                            else f"s{sc_speed:.3f}")
                    wav_out = _cidir / f"tts_{_tag}.wav"
                    shutil.copyfile(_derived, wav_out)
                    _side_d = dict(_side_c)
                    _side_d["source"] = "engine_synth_atempo"
                    _side_d["derived_from"] = "tts.wav"
                    write_tts_sidecar(wav_out, tts_src, _side_d)
                return {"ok": True, "wav": str(wav_out), "takes": _takes, "cache": False}
            except Exception as e:  # noqa: BLE001
                _last_reason = f"{type(e).__name__}: {e}"
                log(f"[warn] TTS 실패 scene {i+1}: {type(e).__name__}: {e} — take {_takes}/{_tts_budget.max_takes_per_cut}")
                if _tts_budget.remaining() <= 0:
                    break
        if _tts_budget.capped:
            return {"ok": False, "reason": "tts_episode_cap_reached", "takes": _takes,
                    "cap": _tts_budget.episode_cap, "last_reason": _last_reason}
        return {"ok": False, "reason": "cut_takes_exhausted", "takes": _takes,
                "max_takes": _tts_budget.max_takes_per_cut, "last_reason": _last_reason}

    def _tts_prepare_one(i) -> dict:
        """캐시 조회 → 없으면 합성. 반환 {"ok","wav","cache","legacy","takes","reason",...}"""
        sc = scenes[i]
        plan = _tts_plan_for(i, sc)
        hit_res = _tts_cache_lookup(i, sc, plan)
        if hit_res is not None:
            return {"i": i, "ok": True, "cache": True, "legacy": bool(hit_res.get("legacy")),
                    "wav": str(hit_res["wav"]), "akey": plan["akey"], "takes": 0}
        r = _tts_synth_one(i, sc, plan)
        r.update({"i": i, "cache": False, "akey": plan["akey"]})
        return r

    _presynth: Dict[int, dict] = {}
    # A3 — 병렬 사전 합성: TTS 가 필요한(받은 오디오 없는) 컷을 동시 4~6워커로 미리 뽑는다.
    if tts_on:
        _ps_idx = [i for i, sc in enumerate(scenes)
                   if not (i < len(audio_specs) and audio_specs[i]) and (sc.get("text") or "").strip()]
        try:
            _ps_w = int(job.get("tts_parallel_workers") if job.get("tts_parallel_workers") is not None else 4)
        except (TypeError, ValueError):
            _ps_w = 4
        _ps_w = max(0, min(6, _ps_w))
        if _ps_idx and _ps_w > 1 and len(_ps_idx) > 1:
            log(f"[tts-parallel] 40키 병렬 사전 합성 — 워커 {_ps_w} · 대상 {len(_ps_idx)}컷 · "
                f"하드 캡 컷당 {_tts_budget.max_takes_per_cut}테이크 · 편당 {_tts_budget.episode_cap}회")
            _ps_t0 = time.time()
            with concurrent.futures.ThreadPoolExecutor(max_workers=_ps_w) as _ex:
                _futs = {_ex.submit(_tts_prepare_one, _i): _i for _i in _ps_idx}
                for _fu in concurrent.futures.as_completed(_futs):
                    _ii = _futs[_fu]
                    try:
                        _presynth[_ii] = _fu.result()
                    except Exception as _e_ps:  # noqa: BLE001
                        _presynth[_ii] = {"i": _ii, "ok": False, "reason": f"{type(_e_ps).__name__}: {_e_ps}"}
            _ps_n_cache = sum(1 for v in _presynth.values() if v.get("ok") and v.get("cache"))
            _ps_n_synth = sum(1 for v in _presynth.values() if v.get("ok") and not v.get("cache"))
            log(f"[tts-parallel] 사전 합성 완료 — 캐시 {_ps_n_cache}컷 · 신규 합성 {_ps_n_synth}컷 · "
                f"호출 {_tts_budget.calls}/{_tts_budget.episode_cap}회 · {time.time() - _ps_t0:.1f}s")
    QCCTX["tts_budget"] = _tts_budget.summary()

    for i, sc in enumerate(scenes):
        wav: Optional[Path] = batch_wavs.get(i)
        if wav is not None:
            _tts_origin[i] = "batch"
        if i < len(audio_specs) and audio_specs[i]:
            src = resolve_image(audio_specs[i], work, 60 + i, W, H) if str(audio_specs[i]).startswith("data:") else None
            if src is None:
                s = str(audio_specs[i])
                if s.startswith(("http://", "https://")):
                    src = work / f"a{i:02d}.wav"
                    fetch(s, src)
                else:
                    src = Path(s).expanduser()
            if src and src.exists():
                wav = work / f"scene_{i:02d}.wav"
                if not to_wav_24k(src, wav):
                    wav = None
                else:
                    _tts_origin[i] = "given"
        if _tts_origin.get(i) == "batch" and wav is not None and tts_hash_lock_enabled(job):
            write_tts_sidecar(wav, _scene_tts_hash_text(sc),
                              {"source": "engine_batch", "scene_id": str(sc.get("id") or "")})
        if wav is None and tts_on and (sc.get("text") or "").strip():
            pr = _presynth.get(i)
            if pr is None:
                pr = _tts_prepare_one(i)
                _presynth[i] = pr
                QCCTX["tts_budget"] = _tts_budget.summary()
            if pr.get("ok"):
                wav = Path(str(pr["wav"]))
                if pr.get("cache"):
                    tts_hits += 1
                    _tts_origin[i] = "cache"
                else:
                    _tts_origin[i] = "synth"
            else:
                _reason = str(pr.get("reason") or "")
                if _reason == "probe_ok":
                    QCCTX["precheck"] = {"verdict": "FAIL", "counts": {"errors": 1},
                                         "errors": [{"id": "__probe__",
                                                     "message": "probe_ok 영수증 없음/불합격 — 전량 합성 차단"}],
                                         "warnings": [], "acting_probe": pr.get("probe_block")}
                    QCCTX["precheck_verdict"] = "FAIL"
                    write_qc_reports(out_dir, job, None, {})
                    return 2
                if _reason == "tts_episode_cap_reached":
                    log(f"[tts-cap] ❌ 편당 TTS 호출 하드 캡 {pr.get('cap', _tts_budget.episode_cap)}회 도달 — "
                        "남은 컷 합성을 즉시 중단합니다(exit 2). 사용자 확정 캡: 컷당 2테이크 · 편당 110회")
                else:
                    log(f"[tts] ❌ scene {i+1} [{sc.get('id') or i + 1}] 합성 실패 — {_reason} "
                        f"(takes={pr.get('takes', 0)}/{pr.get('max_takes', _tts_budget.max_takes_per_cut)}) "
                        f"· 마지막 사유: {pr.get('last_reason') or '-'}")
                if _reason == "cut_takes_exhausted":
                    log(f"[tts] ❌ 컷당 최대 {pr.get('max_takes', _tts_budget.max_takes_per_cut)}테이크 소진 — "
                        "치명 FAIL 컷은 수동 예외 플래그 --allow-extra-take 로만 추가 시도를 허용합니다(exit 2)")
                QCCTX["acting_cut_inline_fail"] = {
                    "gate": "acting_cut_inline", "stage": "synth", "verdict": "FAIL",
                    "cut": str(sc.get("id") or i + 1),
                    "reason": _reason, "takes": pr.get("takes", 0), "last_reason": pr.get("last_reason") or ""}
                write_qc_reports(out_dir, job, None, {})
                return 2
        scene_wavs.append(wav)

    # ── v1.12.1 tts_text SHA256 잠금 후검증 — 엔진이 합성/캐시한 WAV 도 sidecar 대조(불일치 exit 2)
    if tts_hash_lock_enabled(job):
        _vl_errors: List[dict] = []
        _vl_checked = 0
        for i, sc in enumerate(scenes):
            if _tts_origin.get(i) not in ("synth", "cache", "batch"):
                continue
            w = scene_wavs[i] if i < len(scene_wavs) else None
            if not w or not Path(w).is_file():
                continue
            _vl_checked += 1
            r = tts_sidecar_check(w, _scene_tts_hash_text(sc))
            if not r["ok"]:
                _vl_errors.append({"id": str(sc.get("id") or i + 1), "reason": r["reason"],
                                   "detail": r["detail"], "wav": str(w)})
        _vl = dict(QCCTX.get("tts_hash_lock") or {})
        _vl["post_synth"] = {"checked": _vl_checked, "errors": _vl_errors}
        QCCTX["tts_hash_lock"] = _vl
        if _vl_errors:
            for e in _vl_errors[:40]:
                log(f"[tts-hash] ❌ [{e['id']}] {e['reason']} — {e['detail']}")
            log(f"[longform] ❌ 합성 후 tts_text SHA256 잠금 FAIL {len(_vl_errors)}컷 — 렌더를 중단합니다(exit 2)")
            write_qc_reports(out_dir, job, None, {})
            return 2
        if _vl_checked:
            log(f"[tts-hash] ✅ 합성 후 tts_text SHA256 잠금 PASS — {_vl_checked}컷 sidecar 일치")

    # ── v1.13.0 TTS 연기(acting) 게이트 — 합성 후 후검증 (하드 차단 · 우회 불가)
    #    this point 의 scene_wavs 는 넘겨받은 WAV · 캐시 · 방금 합성한 WAV 전부 포함한다.
    _act_all_wavs = acting_merge_wav_map(scene_wavs, _tts_origin)
    _act_post = acting_gate_run(job, scenes, _act_all_wavs, stage="post_synth")
    QCCTX["acting_gate"] = _act_post
    if _act_post.get("verdict") == "FAIL":
        log("[longform] ❌ 합성 후 TTS 연기 게이트 FAIL — 렌더를 중단합니다(exit 2). "
            "연기 지시가 프롬프트에 실제로 먹은 컷만 쓸 수 있습니다")
        write_qc_reports(out_dir, job, None, {})
        return 2

    # ── v1.13.3 TTS 연기 게이트 — 지시문 누수 전수 검사 (컷별 ASR · 받은 오디오·캐시·합성 전 컷)
    _act_asr_post = acting_cut_asr_gate(job, scenes, _act_all_wavs, stage="post_synth",
                                        default_style=tts_style,
                                        state_path=(out_dir / "asr_gate_state.json"))
    if _act_asr_post.get("verdict") == "FAIL":
        log("[longform] ❌ 컷별 ASR 지시문 누수 전수 검사 FAIL — 렌더를 중단합니다(exit 2). "
            "지시문을 낭독한 컷은 다시 합성하세요")
        write_qc_reports(out_dir, job, None, {})
        return 2

    # ── v1.13.0 TTS 연기(acting) 게이트 — 렌더 직전 재검사 (하드 차단 · 우회 불가)
    #    post_synth 시점 WAV sha256 과 다시 대조하고 sidecar 연기 증명을 한 번 더 확인한다.
    _act_pre = acting_gate_run(job, scenes, _act_all_wavs, stage="pre_render")
    QCCTX["acting_gate"] = _act_pre
    if _act_pre.get("verdict") == "FAIL":
        log("[longform] ❌ 렌더 직전 TTS 연기 게이트 재검사 FAIL — 렌더를 중단합니다(exit 2)")
        write_qc_reports(out_dir, job, None, {})
        return 2

    # v1.9.8 — TTS 누수 가드 판정 기록(synthesize_tts 가 work/tts_leak_guard.json 에 남긴다)을 QC 리포트로
    try:
        _gl = work / "tts_leak_guard.json"
        if _gl.exists():
            QCCTX["tts_leak_guard"] = json.loads(_gl.read_text(encoding="utf-8"))[-20:]
    except Exception:  # noqa: BLE001
        pass
    if num_converted:
        log(f"[tts] 숫자 자동 발음 변환 {num_converted}장면 (자막은 원문 숫자 유지)")
    if tts_hits:
        log(f"[cache] TTS 캐시 재사용 {tts_hits}/{len(scenes)}장면")

    # ── v1.9.9 (2026-12-24) 오디오 끝부분 치직/클리핑 노이즈 자동 FAIL 게이트 ─
    #    태희님 지시("노이즈 검사 엔진에 박아둬 무조건 하게") — 조립·트림 전 원본 그대로 실측한다.
    #    치직(CRITICAL)은 무조건 FAIL(exit 2) · 일반 하드컷만 18ms 코사인 페이드아웃 사본.
    _tn_gate = tail_noise_gate(scene_wavs, scenes, work, job)
    QCCTX["tail_noise"] = _tn_gate["report"]
    if _tn_gate.get("blocked"):
        log("[longform] ❌ 오디오 끝부분 치직/클리핑 노이즈 FAIL — 렌더를 중단합니다. "
            "TTS 원본 끝의 노이즈를 잘라낸 뒤 다시 실행하세요(페이드로 덮지 않습니다).")
        write_qc_reports(out_dir, job, None, {})
        return 2
    scene_wavs = _tn_gate["paths"]

    # ── 끝 무음 자동 트림 — xgoback 프리셋/--auto-trim 이면 말끝 0.18초만 남긴다 (2026-12-11)
    if auto_trim_on(job):
        scene_wavs = trim_scene_wavs(scene_wavs, work, scenes)

    # ── v1.9.9 후처리(트림·페이드) 뒤 재실측 — 사본도 끝부분이 깨끗한지 확인(post) ─
    if (_tn_gate["report"].get("counts") or {}).get("checked"):
        try:
            import longform_qc as _lqc_post
            _post_pairs = [(i, str((scenes[i] if i < len(scenes) and isinstance(scenes[i], dict)
                                     else {}).get("id") or f"scene {i + 1}"), Path(w))
                           for i, w in enumerate(scene_wavs) if w and Path(w).exists()]
            _tn_post = _lqc_post.check_audio_tail_noise(None, paths=_post_pairs)
            QCCTX["tail_noise"]["post_trim"] = {
                "status": _tn_post.get("status"), "stage": "post_trim",
                "counts": _tn_post.get("counts"), "detected": _tn_post.get("detected") or [],
                "hard_cuts": _tn_post.get("hard_cuts") or [], "rows": _tn_post.get("rows") or []}
            if _tn_post.get("status") == "FAIL":
                for d in _tn_post.get("detected") or []:
                    log(f"[qc] ❌ [{d['field']}] 트림·페이드 뒤 재실측에서도 치직/클리핑 노이즈 — "
                        f"last10ms_pk {d['last10ms_pk']:.3f} · rms50 {d['rms50']:.3f} · max_jump {d['max_jump']:.3f}")
                log("[longform] ❌ 오디오 끝부분 노이즈 FAIL(post) — 렌더를 중단합니다")
                write_qc_reports(out_dir, job, None, {})
                return 2
            log(f"[tail-noise] post 재실측 {(QCCTX['tail_noise']['post_trim'].get('counts') or {}).get('checked', 0)}컷 "
                f"→ {_tn_post.get('status')}")
        except Exception as e:  # noqa: BLE001 — 재실측 오류로 렌더를 망치지 않는다(사전 게이트는 이미 통과)
            log(f"[tail-noise] ⚠ post 재실측 생략: {type(e).__name__}: {e}")
    # ── v1.15.0 (2026-12-29) 화자 일관성 게이트 — 인접 컷 f0med(Hz)·음량(dB) 점프 경고 ──
    #    기본 WARN(기존 통과 잡 회귀 없음) · job voice_consistency_gate="fail"/true 면 FAIL(exit 2).
    try:
        _vc_items = [(str((scenes[i] or {}).get("id") or f"S{i + 1:02d}"), w)
                     for i, w in enumerate(scene_wavs)
                     if w and Path(w).exists() and not scene_is_silent(scenes[i], Path(w))]
        if RC is not None and hasattr(RC, "voice_consistency_gate") and _vc_items:
            _vc = RC.voice_consistency_gate(_vc_items,
                                            max_f0med_jump_hz=job.get("max_f0med_jump_hz"),
                                            max_loudness_jump_db=job.get("max_loudness_jump_db"),
                                            mode=job.get("voice_consistency_gate", "warn"))
            QCCTX["voice_consistency"] = _vc
            _vcj = _vc.get("f0_jumps") or []
            _vcl = _vc.get("loudness_jumps") or []
            if _vc.get("verdict") in ("WARN", "FAIL"):
                for j in _vcj[:12]:
                    log(f"[voice-consistency] ⚠ f0med 점프 {j['from']}→{j['to']} +{j['delta_hz']}Hz "
                        f"({j['from_hz']}→{j['to_hz']})")
                for j in _vcl[:12]:
                    log(f"[voice-consistency] ⚠ 음량 점프 {j['from']}→{j['to']} {j['delta_db']:+.2f}dB "
                        f"({j['from_db']}→{j['to_db']}dBFS)")
                log(f"[voice-consistency] {_vc.get('verdict')} — f0 점프 {len(_vcj)}건 · 음량 점프 {len(_vcl)}건 "
                    f"(임계 f0 {_vc['thresholds']['max_f0med_jump_hz']}Hz · 음량 {_vc['thresholds']['max_loudness_jump_db']}dB)")
                if _vc.get("verdict") == "FAIL":
                    log("[longform] ❌ 화자 일관성 게이트 FAIL — 인접 컷 피치·음량 편차가 임계를 넘습니다(exit 2)")
                    write_qc_reports(out_dir, job, None, {})
                    return 2
            else:
                log(f"[voice-consistency] PASS — {len(_vc_items)}컷 · f0med·음량 점프 0건")
    except Exception as _e_vc:  # noqa: BLE001
        log(f"[voice-consistency] ⚠ 점검 생략: {type(_e_vc).__name__}: {_e_vc}")

    # 장면 최소 길이 — v1.9.0 부터 job `min_scene_s` 로 낮출 수 있다(인서트 0.6~1.2초 컷용 · 기본 2.0 그대로)
    try:
        _min_scene = max(0.4, min(10.0, float(job.get("min_scene_s"))))
    except (TypeError, ValueError):
        _min_scene = 2.0
    narration = work / "narration.wav"
    # ── v1.16.0 (2026-12-30) 3대 재발방지 ①-b — 화자별 활성 RMS(볼륨) 편차를 트림 뒤 WAV 로 실측 ──
    #    precheck 때 원본으로 잰 구성과 같은 기준. postcheck 가 auto_trim 으로 audio 경로를 빼도 이 리포트를 그대로 쓴다.
    try:
        import longform_qc as _lqc_cl
        if hasattr(_lqc_cl, "check_cast_loudness"):
            _cl_items = [(i, str((scenes[i] if isinstance(scenes[i], dict) else {}).get("id") or f"S{i + 1:02d}"), Path(w))
                         for i, w in enumerate(scene_wavs)
                         if w and Path(w).exists() and not scene_is_silent(scenes[i] if i < len(scenes) else {}, Path(w))]
            _cl_rep = _lqc_cl.check_cast_loudness(job, paths=_cl_items)
            QCCTX["cast_loudness"] = _cl_rep
            _clc = _cl_rep.get("counts") or {}
            log(f"[cast-loudness] {_cl_rep.get('status')} — {_clc.get('checked', 0)}컷 · 주인공·내레이션 {_clc.get('main_db', '?')} dBFS · "
                f"편차 {_clc.get('deviations', 0)}그룹")
            for _g in (_cl_rep.get("groups") or []):
                if _g.get("status") in ("WARN", "FAIL"):
                    log(f"[cast-loudness] {'❌' if _g.get('status') == 'FAIL' else '⚠'} {_g.get('speaker')} ({_g.get('cuts')}컷) "
                        f"{_g.get('active_db')} dBFS — 주인공·내레이션 대비 {_g.get('deviation_db'):+.1f} dB")
    except Exception as _e_cl:  # noqa: BLE001 — 실측 실패로 렌더를 망치지 않는다(postcheck 가 다시 시도)
        log(f"[cast-loudness] ⚠ 실측 생략: {type(_e_cl).__name__}: {_e_cl}")
    aud_lens = concat_wavs(scene_wavs, narration, scenes, _min_scene, first_pad_s=_first_cut_pad_s)
    # v1.16.0 — 조립 직후 경계 클릭 실측 리포트를 QC 컨텍스트·postcheck 재료로 남긴다
    if LAST_CONCAT_EDGE_REPORT:
        QCCTX["audio_edge"] = LAST_CONCAT_EDGE_REPORT
    # 엔딩 여운 — 마지막 장면 뒤에 end_tail 초만큼 화면을 더 붙이므로 소리도 같은 길이로 늘려 둔다.
    try:
        end_tail = max(0.0, min(8.0, float(job.get("end_tail_s", END_TAIL_S))))
    except (TypeError, ValueError):
        end_tail = END_TAIL_S
    if end_tail > 0 and narration.exists():
        extra = end_tail
        if extra > 0:
            append_silence(narration, extra)
    has_narr = narration.exists() and narration.stat().st_size > 1000

    durations: List[float] = []
    frame_counts: List[int] = []
    if _min_scene != 2.0:
        log(f"[longform] min_scene_s={_min_scene:g} — 장면 하한 적용(기본 2.0)")
    for i, sc in enumerate(scenes):
        a = aud_lens[i] if i < len(aud_lens) else 0.0
        base = float(sc.get("seconds") or 0) or 4.5
        d = (a + SCENE_TAIL) if a > 0.2 else base
        d = max(_min_scene, round(d, 2))
        durations.append(d)
        frame_counts.append(max(1, int(round(d * fps))))
    total = sum(durations)
    if WFX is not None and hasattr(WFX, "camera_audit"):
        try:
            for _w in WFX.camera_audit(scenes, durations):
                log(f"[camera-audit] {_w}")
        except Exception as e:  # noqa: BLE001 — 점검은 렌더를 막지 않는다
            log(f"[warn] camera_audit 실패: {e}")
    log(f"[audio] duration={total:.2f}s scenes={len(scenes)} narration={'yes' if has_narr else 'no'}"
        + (f" +엔딩 여운 {end_tail:.1f}s" if end_tail > 0 else "")
        + f" · scene_lead={SCENE_LEAD:g}s scene_tail={SCENE_TAIL:g}s first_cut_pad={_first_cut_pad_s:g}s")

    # ── BGM (기본은 어두운 썰 톤 — 신나는·코믹·트렌디 곡 금지)
    #    전환 효과음(sfx)·순간 효과(fx_hits)는 롱폼에서 쓰지 않는다: 넘어와도 무시한다.
    for _k in ("sfx", "sfx_volume", "fx_hits", "hits", "transitions", "whoosh"):
        if _k in job:
            job.pop(_k, None)
            log(f"[longform] '{_k}' 옵션은 롱폼에서 쓰지 않습니다(차분한 컷 전환만)")
    bgm = job.get("bgm") if isinstance(job.get("bgm"), dict) else {}
    _bgm_raw = str(bgm.get("track") or "").strip()
    track = resolve_bgm_track(job, preset)
    if track == "none" and _bgm_raw.lower() not in ("none", "off", "silent", "mute"):
        log(f"[bgm] tts_preset={preset.get('name') if preset else '-'} — BGM 기본 꺼짐(bgm_default=none)"
            + (f" · 기본 트랙 '{_bgm_raw}' 무시" if _bgm_raw else ""))
    bgm_path: Optional[Path] = None
    bgm_vol = float(bgm.get("volume") or 0.11)
    # 2026-12-24: 삭제된 외부 저작권 BGM 레거시 키 → 신규 AI BGM 자동 치환 (렌더가 깨지지 않게)
    _tlow = track.strip().lower()
    if _tlow not in ("none", "off", "", "auto") and track not in BGM_TRACKS:
        _sub = LONGFORM_BGM_LEGACY.get(_tlow) or resolve_bgm_key(_tlow)
        if _sub and _sub in BGM_TRACKS:
            log(f"[bgm] '{track}'은(는) 외부 저작권 BGM 삭제로 옛 키입니다 — '{_sub}'로 자동 치환합니다")
            track = _sub
    if track not in ("none", "off", ""):
        if track in BGM_TRACKS:
            bgm_path = BGM_DIR / BGM_TRACKS[track][0]
            bgm_vol = float(BGM_TRACKS[track][3])
            if bgm.get("volume") not in (None, ""):
                try:
                    bgm_vol = max(0.02, min(1.0, float(bgm["volume"])))
                except (TypeError, ValueError):
                    pass
        elif track == "auto":
            pick = DEFAULT_BGM if DEFAULT_BGM in BGM_TRACKS else "ai_music_xgb_06_modern_daily"
            bgm_path = BGM_DIR / BGM_TRACKS[pick][0] if pick in BGM_TRACKS else None
        if bgm_path and not bgm_path.exists():
            bgm_path = None
    log(f"[bgm] {bgm_path.name if bgm_path else 'none'} vol={bgm_vol}")

    # ── 장면별 현장 효과음 (sc.sfx) — BGM·나레이션과 따로 은은하게 섮는다
    #    sc.sfx = "crowd" | {name:"fry", volume:0.15, start:0.5, duration:4, loop:true}
    sfx_items: List[dict] = []
    t_cursor = 0.0
    for i, sc in enumerate(scenes):
        spec = sc.get("sfx")
        d = durations[i]
        if spec:
            try:
                if isinstance(spec, str):
                    name, vol, start, dur, loop = spec, SFX_DEFAULT_VOL, 0.0, d, True
                elif isinstance(spec, dict):
                    name = str(spec.get("name") or spec.get("sfx") or "")
                    vol = float(spec.get("volume") if spec.get("volume") not in (None, "") else SFX_DEFAULT_VOL)
                    start = float(spec.get("start") or 0.0)
                    dur = float(spec.get("duration") or 0.0) or max(0.3, d - start)
                    loop = spec.get("loop", True) is not False
                else:
                    name = ""
                path = sfx_path(name)
                if path:
                    vol = max(0.01, min(1.0, vol))
                    start = max(0.0, min(start, d - 0.2))
                    dur = max(0.3, min(dur, d - start))
                    sfx_items.append({"path": path, "start": t_cursor + start, "dur": dur,
                                      "vol": vol, "loop": loop, "scene": i + 1})
                elif name:
                    log(f"[warn] scene {i+1} 효과음 '{name}' 파일이 없습니다({SFX_DIRS[0]})")
            except (TypeError, ValueError) as e:
                log(f"[warn] scene {i+1} sfx 설정 무시: {e}")
        t_cursor += d
    if sfx_items:
        log("[sfx] " + " · ".join(f"{it['scene']}번 {it['path'].stem}(+{it['start']-sum(durations[:it['scene']-1]):.1f}s, {it['dur']:.1f}s)"
                                    for it in sfx_items))

    # ── 장면별 무음 영상 조각 (캐시) ────────────────────────
    #   장면 영상은 오디오가 없는 조각으로 만들어 캐시에 남긴다. 그러면 BGM·볼륨·덕킹만 바뀐
    #   재렌더는 조각을 그대로 이어 붙이고(-c copy) 소리만 다시 섞으므로 수 초 만에 끝난다.
    scene_hits = 0
    video_parts: List[Path] = []
    # ── 무자막 마스터(2026-12-21) — 자막 번인 전 장면 클립을 모아 longform_nosub.mp4 로 저장한다
    nosub_parts: List[Path] = []
    nosub_complete = True
    want_retry_img = job.get("retry_missing_images") is True
    rng = random.Random(20261204)
    thumbs: List[Optional[Path]] = []
    frames_total = max(1, sum(frame_counts) + int(round(end_tail * fps)))
    frames_done = 0
    img_fail = {"n": 0}

    def _scene_img(spec_str: str, idx: int) -> Optional[Image.Image]:
        p = resolve_image(spec_str, work, idx, W, H)
        if p:
            try:
                return Image.open(p).convert("RGB")
            except Exception as e:  # noqa: BLE001
                log(f"[warn] 배경 열기 실패 scene {idx+1}: {e}")
        return None

    def _split_of(sc: dict) -> Optional[dict]:
        """장면 `split` 정규화 — {left,right,…} / [좌,우] / {src,crop:"halves"}."""
        sp = sc.get("split")
        if isinstance(sp, (list, tuple)) and len(sp) == 2:
            return {"left": sp[0], "right": sp[1]}
        return sp if isinstance(sp, dict) and sp else None

    def scene_src(sc: dict, i: int) -> Image.Image:
        spec_str = str(sc.get("image") or "")
        # ── v1.9.0 split: 두 이미지를 반씩 붙인 기준판(대비 연출) ──
        sp = _split_of(sc)
        if sp and WFX is not None and hasattr(WFX, "build_split"):
            base = _scene_img(spec_str, i) if spec_str else None
            limg = _scene_img(str(sp.get("left")), i) if sp.get("left") not in (None, "") else None
            rimg = _scene_img(str(sp.get("right")), i) if sp.get("right") not in (None, "") else None
            if limg is None and rimg is None and base is not None:
                # 한 장만 주면 그 이미지의 좌/우(또는 상/하) 절반을 쓴다
                w0, h0 = base.size
                vert = str(sp.get("direction") or "h").strip().lower() in ("v", "vertical", "세로", "상하")
                if vert:
                    limg, rimg = base.crop((0, 0, w0, h0 // 2)), base.crop((0, h0 // 2, w0, h0))
                else:
                    limg, rimg = base.crop((0, 0, w0 // 2, h0)), base.crop((w0 // 2, 0, w0, h0))
            limg = limg or base or rimg
            rimg = rimg or base or limg
            if limg is not None and rimg is not None:
                _lb = sp.get("labels") if isinstance(sp.get("labels"), dict) else {}
                comp = WFX.build_split(
                    limg, rimg, W, H,
                    gap=sp.get("gap") if sp.get("gap") is not None else 6,
                    gap_color=sp.get("gap_color") or sp.get("divider") or "#FFFFFF",
                    direction=sp.get("direction") or "h",
                    label_left=sp.get("label_left") or _lb.get("left"),
                    label_right=sp.get("label_right") or _lb.get("right"),
                    font_path=font_path,
                    label_color=sp.get("label_color") or "#FFFFFF",
                    label_scale=sp.get("label_scale") if sp.get("label_scale") is not None else 0.038,
                )
                log(f"[split] scene {i+1} 2분할 {sp.get('direction') or 'h'} gap={sp.get('gap') or 6}"
                    + (f" labels={_lb.get('left') or sp.get('label_left')}/{_lb.get('right') or sp.get('label_right')}"
                       if (_lb or sp.get('label_left') or sp.get('label_right')) else ""))
                return comp
        p = resolve_image(spec_str, work, i, W, H)
        if p:
            try:
                return Image.open(p).convert("RGB")
            except Exception as e:  # noqa: BLE001
                log(f"[warn] 배경 열기 실패 scene {i+1}: {e}")
        # 배경이 없으면 잉크 화풍 느낌의 어두운 그라디언트
        if spec_str.startswith("ai:"):
            img_fail["n"] += 1
        base = Image.new("RGB", (W, H), (18, 24, 36))
        d = ImageDraw.Draw(base)
        for y in range(H):
            k = y / H
            d.line([(0, y), (W, y)], fill=(int(18 + 16 * k), int(24 + 20 * k), int(36 + 26 * k)))
        return base

    def _valid_scene_hit(m, i: int, sc: dict):
        """IMG_FP_PATCH — 이미지가 바뀐 장면은 캐시를 버린다(옛 클립 재사용 금지). 자막본·무자막본 공용."""
        if not m:
            return None
        _fp_now = _img_fp(sc.get("image"))
        _fp_old = str(m.get("imgfp") or "")
        _stale = False
        if _fp_now and _fp_old and _fp_now != _fp_old:
            _stale = True
        elif _fp_now and not _fp_old:      # 이 패치 이전에 저장된 캐시
            try:
                _clip = Path(m.get("dir") or "") / "scene.mp4"
                _ip = _img_path(sc.get("image"))
                if _clip.exists() and _ip and _ip.exists() and \
                        _ip.stat().st_mtime > _clip.stat().st_mtime + 1.0:
                    _stale = True
            except Exception:  # noqa: BLE001
                pass
        if _stale:
            log(f"[cache] scene {i+1} 이미지 변경 감지 → 캐시 무효화(다시 그립니다)")
            return None
        if m.get("img_missing") and want_retry_img:
            log(f"[cache] scene {i+1} 배경 재생성 요청 → 다시 그립니다")
            return None
        return m

    scene_started = time.time()
    # ════════════════════════════════════════════════════════════════════════
    # v1.14.0 (2026-12-29) — scene loop rewrite
    #   ① 계획·캐시 조회는 메인에서 장면 순서대로(로그·QC 순서 보존 · 결정적).
    #   ② 렌더는 process_scene(i) 하나로 모아 ProcessPoolExecutor(기본 3워커)에 분배.
    #      워커는 fork 로 render() 지역 상태(클로저)를 그대로 물려받는다(작업 인자는 scene 인덱스뿐).
    #      워커 로그·QC 는 반환값으로 받아 메인이 장면 순서대로 병합하고 cache_put/manifest 등록도 메인이 한다.
    #   ③ subtitle_pass 기본 "inline": 직통 컷은 zoompan 1회 → split=2 → 무자막/자막(overlay) 1세대 동시,
    #      Pillow 컷은 프레임 1회 작성 → composite_region 으로 자막/무자막 1세대 동시 출력(2세대 인코딩 0).
    #   ④ 선택 옵션 subtitle_pass="overlay"(또는 base_cache/reuse_base): 장면 클립은 무자막 base 만 굽고
    #      마지막 burn_subtitles_overlay() 1패스로 자막만 입힌다(자막 문구 교체 전용).
    # ════════════════════════════════════════════════════════════════════════
    _subtitle_pass = str(job.get("subtitle_pass") or "inline").strip().lower()
    if _subtitle_pass not in ("inline", "overlay"):
        log(f"[subtitle_pass] 알 수 없는 값 {job.get('subtitle_pass')!r} — 기본 'inline' 사용")
        _subtitle_pass = "inline"
    if _subtitle_pass == "overlay" and not base_mode:
        base_mode = True
        log("[subtitle_pass] overlay — 장면 클립은 무자막 base 만 굽고 마지막에 자막 overlay 1패스로 입힙니다")
    if base_mode:
        log("[subtitle_pass] overlay(base_mode) — 장면 클립은 무자막 base 만 굽고 마지막에 자막 overlay 1패스로 입힙니다")
    else:
        log("[subtitle_pass] inline — 직통 컷은 zoompan→split→자막 overlay, Pillow 컷은 프레임 1회 합성으로 "
            "자막/무자막 1세대 동시 출력(2세대 인코딩 0)")
    _ff_direct_opt = job.get("ff_direct")
    if _ff_direct_opt is None:
        _ff_direct_opt = "auto"
    log(f"[ff-direct] 옵션 ff_direct={_ff_direct_opt} · encode_speed={ENCODE_SPEED} · scene_threads={SCENE_ENC_THREADS}")
    _plans: Dict[int, dict] = {}
    _task_indices: List[int] = []
    _hit_map: Dict[int, tuple] = {}
    for i, sc in enumerate(scenes):
        dur = durations[i]
        nframes = frame_counts[i]
        kb = str(sc.get("kenburns") or "in")
        sc_style = norm_sub_style(sc.get("sub_style") or SUB_STYLE)
        # 밑줄 자막은 한 컷 = 한 줄 — 문장부호로 1초짜리 조각을 만들지 않는다(2026-12-10).
        #   폭이 넘치면 subtitle_layer 가 두 줄로 쌓아 준다.
        _txt = re.sub(r"\s+", " ", str(sc.get("text") or "")).strip()
        # 2026-12-22 (EP15 v2) — 장면별 수동 순차 1줄 자막 큐 `sub_cues` 우선 존중
        # 2026-12-23 v1.9.6 자막 규칙 — 수동 큐가 없으면 밑줄 자막은 실제 폰트 폭 기준
        #   1줄 cue 로 자동 분할해 순차 표시한다(2줄/3줄 스택 금지).
        _cues = _sub_cues_of(sc)
        _cues_auto = False
        if _cues:
            chunks = _cues
        elif sc_style == "underline":
            chunks = _auto_cues_for(_txt, font_path, W, H, sub_scale) if _txt else []
            _cues_auto = len(chunks) > 1
        else:
            chunks = sub_chunks(_txt)
        if _cues_auto:
            log(f"[sub] scene {i+1} 1줄 자동 분할 {len(chunks)}큐 — " + " / ".join(chunks))
            QCCTX.setdefault("subtitle_split", []).append(
                {"scene": i + 1, "id": str(sc.get("id") or f"scene {i + 1}"),
                 "text": _txt, "cues": chunks})
        speaker = str(sc.get("speaker") or "")
        # 자막 역할 — sub_role/caption_role 우선, 와따씨 테마면 화자 유무로 자동 분기
        _raw_role = sc.get("sub_role") or sc.get("caption_role") or sc.get("role")
        sc_role = WFX.norm_role(_raw_role) if WFX is not None else None
        _theme_use = caption_theme
        if not sc_role and caption_theme is not None:
            sc_role = "dialogue" if speaker else "narration"
        if sc_role and _theme_use is None and WFX is not None:
            _theme_use = WFX.default_caption_theme()
        if sc_role and sc_style != "underline":
            sc_role = None
        placements = _scene_placements(sc, i)
        ov_specs = overlay_specs(sc)
        card = sc.get("card") or {}
        # 와따씨 확장 스펙 (2026-12-16 v1.8.0) — 캐시 키에 포함할 해시용
        _stamp_specs = WFX.stamp_specs(sc) if WFX is not None else []
        _part_specs = WFX.part_specs(sc) if WFX is not None else []
        # v1.11.0 — 코드 눈 깜빡임 상자(blink part 상자 또는 scene `blink`/`blink_box`)
        _blink_spec = None
        if WFX is not None:
            _blink_spec = next((sp for sp in _part_specs
                                if str(sp.get("id") or sp.get("name") or "") == "blink"), None) \
                or _norm_blink_spec(sc.get("blink")) or _norm_blink_spec(sc.get("blink_box"))
        _ui_specs = WFX.ui_specs(sc) if WFX is not None else []
        _split_spec = _split_of(sc)
        # 카메라 스펙 — v1.9.0 부터 `"camera":"snap"` 문자열·`"kenburns":"shake"` 도 받는다
        if WFX is not None and hasattr(WFX, "cam_spec"):
            _cam_spec = WFX.cam_spec(sc)
        else:
            _cam_spec = sc.get("camera") if isinstance(sc.get("camera"), dict) else None
        # 파츠 카메라 추종 (2026-12-16) — push/punch 로 배경을 확대해도 표정 파츠가 얼굴에 붙어 따라가게.
        #   기본 OFF(기존 동작 동일). 켜면 parts 좌표는 카메라 전 기준판(장면 이미지) 기준이다.
        # 2026-12-25 v1.10.3 — 레거시 kenburns(in/out/left/right · cam dict 없음) + parts_follow_camera.
        #   예전에는 cam_spec() 이 None 을 돌려줘 추종이 조용히 꺼졌다(배경만 줌·팬, 패치는 고정 좌표).
        #   이제 레거시 창(legacy_camera_view)으로 배경과 같은 변환을 쓴다.
        _pf_req = bool(sc.get("parts_follow_camera"))
        _legacy_follow = (_pf_req and _cam_spec is None and WFX is not None
                          and hasattr(WFX, "legacy_camera_view") and hasattr(WFX, "is_legacy_kenburns")
                          and WFX.is_legacy_kenburns(kb, _cam_spec))
        _parts_follow_cam = _pf_req and WFX is not None and hasattr(WFX, "part_frames_at_cam") \
            and (_cam_spec is not None or _legacy_follow)
        # kenburns none/static/정지/hold = 정지 화면(창 z=1 그대로) — 고정 좌표와 결과가 같아 추종 불필요
        _pf_static = str(kb).strip().lower() in ("none", "static", "정지", "hold")
        if _pf_req and not _parts_follow_cam and _part_specs and not _pf_static:
            log(f"[warn] scene {i+1} parts_follow_camera=true 인데 추종을 켤 수 없어 고정 좌표로 그립니다 "
                f"(kenburns={kb!r} cam={bool(_cam_spec)} wfx={WFX is not None})")
        # 마지막 장면은 엔딩 여운만큼 프레임을 더 그린다(마지막 화면을 그대로 유지).
        tailf = int(round(end_tail * fps)) if (i == len(scenes) - 1 and end_tail > 0) else 0
        # 캐시 키 — 대사·이미지·캐릭터·표정·카메라·자막·카드·오버레이·해상도가 모두 같아야 같은 조각이다.
        #   ⚡ base_mode 에서는 자막 **문구를 키에서 뺐다** — 자막만 바꾼 재렌더가 장면을 다시 그리지 않게.
        #     (자막은 어차피 장면 클립에 안 굽고 마지막 자막 패스에서 입힌다)
        pl_sig = [{"id": p["id"], "expr": p["expr"], "x": p["x"], "bottom": p["bottom"],
                   "sig": _char_signature(p["cs"], p["id"], False)} for p in placements]
        vkey_payload = {
            "v": CACHE_VERSION, "kind": "scene", "w": W, "h": H, "fps": fps, "frames": nframes + tailf,
            "image": _spec_hash(str(sc.get("image") or "")),
            "chars": pl_sig,
            "ov": _spec_hash(json.dumps(ov_specs, ensure_ascii=False, sort_keys=True)) if ov_specs else "",
            "style": sc_style, "kb": kb, "card": card, "speaker": speaker,
        }
        if _cam_spec:
            vkey_payload["cam"] = _cam_spec
        if _split_spec:
            vkey_payload["split"] = _hash_obj(_split_spec)
        if _parts_follow_cam:
            # 2026-12-25: 레거시 kenburns 추종은 partscam=3 — 예전 고정좌표 클립 재사용 금지.
            vkey_payload["partscam"] = 3 if _legacy_follow else 2
        if isinstance(_cam_spec, dict) and (_cam_spec.get("from") is None and _cam_spec.get("to") is None) \
                and (_cam_spec.get("zoom_from") is not None or _cam_spec.get("zoom_to") is not None):
            vkey_payload["camalias"] = 1      # zoom_from/zoom_to 별칭으로 렌더된 클립 구분(2026-12-18)
        if sc_role:
            vkey_payload["role"] = sc_role
            vkey_payload["ctheme"] = _hash_obj({"t": _theme_use, "o": spk_overrides or {}})
        if _stamp_specs:
            vkey_payload["stamps"] = _hash_obj(_stamp_specs)
        if _part_specs:
            vkey_payload["parts"] = _hash_obj(_part_specs)
        if _blink_spec:
            vkey_payload["blinkbox"] = _hash_obj(_blink_spec)
        if _part_specs or _blink_spec:
            # v3 (v1.17.0-track1 B4) — half 3단 폐지·2단 고정. 낡은 half 클립 재사용 금지.
            vkey_payload["codeopts"] = _hash_obj({
                "v": 3, "mouth_code": job.get("mouth_code", True),
                "blink_mode": job.get("blink_mode") or ""})
        if _ui_specs:
            vkey_payload["ui"] = _hash_obj(_ui_specs)
        if sc_role or _cam_spec or _stamp_specs or _part_specs or _ui_specs or _wattasi_theme_on or _split_spec or _blink_spec:
            vkey_payload["wfx"] = (getattr(WFX, "CACHE_SIG", getattr(WFX, "VERSION", ""))
                                   if WFX is not None else "")
        # ── v1.14.0 — 직통 자격 판정(계획 단계에서 확정) · 키에 engine/route/enc_tag 포함(다른 라우트·엔진·스레드 클립 혼용 금지)
        _elig_plan, _elig_why = ff_direct_eligible({
            "placements": placements, "part_specs": _part_specs, "blink_spec": _blink_spec,
            "ov_specs": ov_specs, "card": card, "stamp_specs": _stamp_specs, "ui_specs": _ui_specs,
            "split_spec": _split_spec, "kb": kb, "cam": _cam_spec, "nframes": nframes,
            "ff_direct": _ff_direct_opt})
        _route_plan = "ffzp" if _elig_plan else "pillow"
        vkey_payload["engine"] = VERSION
        vkey_payload["route"] = _route_plan
        vkey_payload["enc_tag"] = _enc_tag(SCENE_ENC_THREADS)
        vkey_payload["subtitle_pass"] = ("overlay" if base_mode else "inline")
        # ── 무자막 마스터(2026-12-21) — 자막 번인 전 장면 클립 키(subburn:false, base_mode 키와 같은 규칙)
        ns_key_payload = dict(vkey_payload) if not base_mode else None
        if base_mode:
            vkey_payload["subburn"] = False
        else:
            vkey_payload.update({"sub": bool(job.get("subtitle", True)), "text": " ".join(chunks),
                                 "nsub": len(chunks),
                                 "hl": hl_numbers, "sub_scale": sub_scale, "font": font_name})
        if RC is not None:
            try:
                vkey_payload["ck"] = RC.scene_cache_key(
                    VERSION, W, H, fps, preset=str(job.get("preset") or ""), encoder=ENCODE_SPEED,
                    scene_gap=float(job.get("scene_gap") or 0.0),
                    sub_style=str(sc.get("sub_style") or SUB_STYLE or ""), font=str(font_name or ""),
                    asset_sha=_img_fp(sc.get("image")))
            except Exception:  # noqa: BLE001
                pass
        vkey = _hash_obj(vkey_payload)
        _will_burn = _subs_on and bool(chunks) and not base_mode
        if base_mode or not _will_burn:
            ns_vkey = vkey                 # 이 장면 클립에는 자막이 없다(자막 끔·빈 대사·base_mode)
        else:
            ns_key_payload["subburn"] = False
            ns_vkey = _hash_obj(ns_key_payload)
        # ── E1 (v1.17.0-track1) — 오디오 속도/타이밍 해시를 scene 캐시 키에 포함.
        #    speed 가 바뀌면 wav RMS 엔벨로프가 달라져 키가 달라진다 → 입 열림(mouth_open) RMS 자동 재계산.
        _has_lipsync = (any(_cs_has_mouth(p.get("cs") or {}) for p in placements)
                        or any(str(sp.get("id") or sp.get("name") or "") == "mouth" for sp in _part_specs))
        _timing_hash = ""
        if _has_lipsync and scene_wavs[i] and RC is not None and hasattr(RC, "audio_timing_hash"):
            try:
                _timing_hash = RC.audio_timing_hash(scene_wavs[i], fps)
            except Exception:  # noqa: BLE001
                _timing_hash = ""
        if _timing_hash:
            vkey_payload["timing"] = _timing_hash
            vkey = _hash_obj(vkey_payload)
            if base_mode or not _will_burn:
                ns_vkey = vkey
            else:
                ns_key_payload["timing"] = _timing_hash
                ns_key_payload["subburn"] = False
                ns_vkey = _hash_obj(ns_key_payload)
        # IMG_FP_PATCH — 이미지가 바뀐 장면은 캐시를 버린다(옛 클립 재사용 금지)
        hit = _valid_scene_hit(cache_get(croot, "scene", vkey), i, sc)
        nhit = hit if ns_vkey == vkey else _valid_scene_hit(cache_get(croot, "scene", ns_vkey), i, sc)
        # E1 — 캐시 meta 의 timing_hash 가 현재 오디오와 다르면 입 열림 시각을 다시 계산해야 한다(빈 값=구 캐시 호환)
        if hit and _timing_hash and str(hit.get("timing_hash") or "") not in ("", _timing_hash):
            log(f"[cache] scene {i+1} 오디오 타이밍 변경(timing_hash {str(hit.get('timing_hash'))[:8]}→{_timing_hash[:8]}) "
                "— 입 열림(mouth_open) RMS 재계산·캐시 무효화")
            hit = None
        if nhit and _timing_hash and str(nhit.get("timing_hash") or "") not in ("", _timing_hash):
            nhit = None
        if _only_ids and (str(sc.get("id") or "").strip().upper() in _only_ids or (i + 1) in _only_nums):
            # v1.11.0 증분 재렌더 — 고른 컷은 캐시 히트를 무시하고 새로 굽는다(자막본·무자막본 모두)
            hit = None
            nhit = None
            log(f"[rebuild] scene {i+1} {sc.get('id') or ''} — 캐시 무시하고 다시 굽습니다")
        sdir = croot / "scene" / vkey
        nsdir = sdir if ns_vkey == vkey else croot / "scene" / ns_vkey
        if hit and nhit:
            # v1.14.0 — 렌더 대상과 섞여도 장면 순서가 깨지지 않게 기록만 해 두고 병합 단계에서 순서대로 붙인다
            _hit_map[i] = (str(sdir), str(nsdir))
            scene_hits += 1
            frames_done += nframes + tailf
            log(f"[cache] scene {i+1}/{len(scenes)} 영상 재사용 ({dur:.2f}s{'+여운' if tailf else ''})")
            continue
        # 자막본·무자막본 중 캐시에 없는 쪽만 인코딩한다(있는 쪽은 캐시 클립을 그대로 쓴다)
        #   ns_vkey == vkey(_shared) 면 자막이 안 굽히는 장면 클립 하나가 자막본·무자막본을 겹쳐 쓴다.
        _shared = (ns_vkey == vkey)
        need_sub = (not hit) and ((not base_mode) or _shared)
        need_nosub = (not nhit) and (not _shared)
        if hit and need_nosub and not base_mode:
            log(f"[nosub] scene {i+1} 자막본은 캐시 재사용 — 무자막 클립만 새로 만듭니다")
        elif nhit and need_sub:
            log(f"[nosub] scene {i+1} 무자막 클립은 캐시 재사용 — 자막본만 새로 만듭니다")
        blinks = blink_times(dur, rng)
        # cue 표시 시간 가중치 — 자동 분할 cue 는 실제 폰트 폭 비례, 수동/박스 cue 는 글자 수 비례
        _cue_w = (_auto_cue_weights(chunks, font_path, W, H, sub_scale) if _cues_auto
                  else [float(max(1, len(c))) for c in chunks])
        cw_tot = sum(_cue_w) or 1.0
        _plans[i] = {
            "i": i, "dur": dur, "nframes": nframes, "tailf": tailf, "kb": kb,
            "sc_style": sc_style, "chunks": chunks, "cues_auto": _cues_auto,
            "speaker": speaker, "sc_role": sc_role, "theme": _theme_use,
            "placements": placements, "ov_specs": ov_specs, "card": card,
            "stamp_specs": _stamp_specs, "part_specs": _part_specs, "blink_spec": _blink_spec,
            "ui_specs": _ui_specs, "split_spec": _split_spec, "cam_spec": _cam_spec,
            "parts_follow_cam": _parts_follow_cam, "legacy_follow": _legacy_follow,
            "vkey": vkey, "ns_vkey": ns_vkey, "shared": _shared,
            "need_sub": need_sub, "need_nosub": need_nosub,
            "hit": bool(hit), "nhit": bool(nhit),
            "sdir": str(sdir), "nsdir": str(nsdir),
            "cue_w": _cue_w, "cw_tot": cw_tot, "blinks": blinks,
            "route_plan": _route_plan, "timing_hash": _timing_hash,
        }
        _task_indices.append(i)

    # ── 워커 수 (기본 3 · 1..4 · /proc/meminfo 메모리 가드) ──────────────────
    _workers = _pick_scene_workers(job)
    _ff_stats: Dict[str, object] = {"route": {"ffzp": 0, "pillow": 0}, "fallbacks": [], "scenes": [],
                                    "workers": _workers,
                                    "subtitle_pass": ("overlay" if base_mode else "inline"),
                                    "engine": VERSION, "enc_tag": _enc_tag(SCENE_ENC_THREADS)}

    def process_scene(i: int) -> dict:
        """v1.14.0 — 장면 1개 렌더(워커 또는 메인 인라인). 캐시 meta.json 쓰기·manifest 등록은 메인이 한다."""
        pl = _plans[i]
        sc = scenes[i]
        _ts = time.time()
        dur = pl["dur"]; nframes = pl["nframes"]; tailf = pl["tailf"]; kb = pl["kb"]
        sc_style = pl["sc_style"]; chunks = pl["chunks"]; speaker = pl["speaker"]
        sc_role = pl["sc_role"]; _theme_use = pl["theme"]
        placements = pl["placements"]; ov_specs = pl["ov_specs"]; card = pl["card"]
        _stamp_specs = pl["stamp_specs"]; _part_specs = pl["part_specs"]; _blink_spec = pl["blink_spec"]
        _ui_specs = pl["ui_specs"]; _split_spec = pl["split_spec"]; _cam_spec = pl["cam_spec"]
        _parts_follow_cam = pl["parts_follow_cam"]; _legacy_follow = pl["legacy_follow"]
        vkey = pl["vkey"]; ns_vkey = pl["ns_vkey"]; _shared = pl["shared"]
        need_sub = pl["need_sub"]; need_nosub = pl["need_nosub"]
        sdir = Path(pl["sdir"]); nsdir = Path(pl["nsdir"])
        _cue_w = pl["cue_w"]; cw_tot = pl["cw_tot"]; blinks = pl["blinks"]
        _if0 = img_fail["n"]
        res: Dict[str, object] = {"i": i, "ok": False, "rc": 0, "route": "pillow", "parity": None,
                                  "img_fail": 0, "frames": nframes + tailf,
                                  "sub_ok": False, "ns_ok": False, "meta": None,
                                  "need_sub": need_sub, "need_nosub": need_nosub, "shared": _shared,
                                  "vkey": vkey, "ns_vkey": ns_vkey, "elapsed": 0.0,
                                  "fallback_reason": ""}
        tmp_mp4 = sdir / f"scene.tmp.{os.getpid()}.mp4"
        tmp_ns_mp4 = nsdir / f"scene.tmp.{os.getpid()}.mp4"
        _route = "pillow"
        _parity = None

        bg_src = scene_src(sc, i)
        rms_data = rms_curve(scene_wavs[i], fps) if scene_wavs[i] else []
        # 켄번즈 기준판 — 장면당 한 번만 cover-fit 한다(예전엔 프레임마다 전체 리사이즈)
        bg_prepared = fit_cover_prepared(bg_src, W, H)
        # kenburns(cam) 가 자르는 기준판 크기 — parts_follow_camera 의 파츠 변환과 같은 기준.
        if bg_prepared is not None:
            _bg_base_size = bg_prepared.size
        else:
            _iw0, _ih0 = bg_src.size
            _sc0 = max(W / _iw0, H / _ih0)
            _bg_base_size = ((int(_iw0 * _sc0 + 0.5), int(_ih0 * _sc0 + 0.5)) if _sc0 > 0.999 else bg_src.size)

        def _try_direct() -> dict:
            """①ffmpeg zoompan 직통 — 자격 컷만 · 패리티 게이트 통과 시에만 채택(미달 시 Pillow 폴백)."""
            _td0 = time.time()
            if bg_prepared is not None:
                _bdir = work / "base"
                _bdir.mkdir(parents=True, exist_ok=True)
                _bkey = _hash_obj({"src": _img_fp(sc.get("image")), "w": W, "h": H, "sz": bg_prepared.size})
                _bpath = _bdir / f"{_bkey}.png"
                if not _bpath.exists() or _bpath.stat().st_size < 100:
                    _tmpb = _bdir / f".{_bkey}.{os.getpid()}.tmp.png"
                    bg_prepared.save(_tmpb, format="PNG")
                    os.replace(str(_tmpb), str(_bpath))
                _src_path = _bpath
            else:
                _sp = resolve_image(str(sc.get("image") or ""), work, i, W, H)
                if not _sp or not Path(_sp).exists():
                    return {"ok": False, "reason": "no-src-path", "elapsed": time.time() - _td0}
                _src_path = Path(_sp)
            sdir.mkdir(parents=True, exist_ok=True)
            if nsdir != sdir:
                nsdir.mkdir(parents=True, exist_ok=True)
            _out_ns = tmp_ns_mp4 if need_nosub else None
            _out_sub = tmp_mp4 if need_sub else None
            _idxs = sorted(set(int(round(k * max(0, nframes - 1) / 4.0)) for k in range(5)))
            _gate_raw = work / f"gate_{os.getpid()}_{i}.raw"
            _sub_enabled = bool((not base_mode) and _subs_on and chunks)
            _task = {
                "i": i, "scene_id": str(sc.get("id") or ""), "W": W, "H": H, "fps": fps,
                "nframes": nframes, "tailf": tailf, "dur": dur, "kb": kb, "cam": _cam_spec,
                "src": str(_src_path), "out_ns": (str(_out_ns) if _out_ns else None),
                "out_sub": (str(_out_sub) if _out_sub else None),
                "enc_args": _enc_vargs(SCENE_ENC_THREADS), "enc_threads": SCENE_ENC_THREADS,
                "subtitle": {
                    "enabled": _sub_enabled, "chunks": chunks, "weights": _cue_w,
                    "speaker": speaker, "speaker_color": (tuple(speaker_color) if speaker_color else None),
                    "sub_scale": sub_scale, "hl_numbers": hl_numbers, "sc_style": sc_style,
                    "sc_role": sc_role, "theme": _theme_use, "spk_overrides": spk_overrides,
                    "font_path": str(font_path), "cue_dir": str(work / "cuepng"),
                },
                "gate": {"idxs": _idxs, "raw": str(_gate_raw)},
            }
            _r = render_scene_zoompan(_task)
            if not _r.get("ok"):
                return {"ok": False, "reason": str(_r.get("reason") or "ffmpeg-fail"),
                        "elapsed": time.time() - _td0, "rc": _r.get("rc")}
            _par = _zoompan_gate_eval(bg_src, bg_prepared, kb, _cam_spec, dur, fps, W, H,
                                      _idxs, _gate_raw, bool(_r.get("is_hold")))
            try:
                _gate_raw.unlink()
            except OSError:
                pass
            if not _par.get("pass"):
                for _p in (tmp_mp4, tmp_ns_mp4):
                    try:
                        if _p.exists():
                            _p.unlink()
                    except OSError:
                        pass
                return {"ok": False,
                        "reason": f"gate PSNR {_par.get('med_psnr')} MAE {_par.get('med_mae')} max {_par.get('max_mae')}",
                        "parity": _par, "elapsed": time.time() - _td0}
            _sub_ok = False
            _ns_ok = False
            if need_sub and tmp_mp4.exists() and tmp_mp4.stat().st_size >= 1000:
                os.replace(str(tmp_mp4), str(sdir / "scene.mp4"))   # v1.12.0 원자 저장(.tmp → mv)
                _sub_ok = True
            if need_nosub and tmp_ns_mp4.exists() and tmp_ns_mp4.stat().st_size >= 1000:
                os.replace(str(tmp_ns_mp4), str(nsdir / "scene.mp4"))
                _ns_ok = True
            if (need_sub and not _sub_ok) or (need_nosub and not _ns_ok):
                return {"ok": False, "reason": "direct-output-missing", "elapsed": time.time() - _td0}
            return {"ok": True, "sub_ok": _sub_ok, "ns_ok": _ns_ok, "parity": _par,
                    "elapsed": time.time() - _td0}

        _direct_done = False
        if pl.get("route_plan") == "ffzp":
            try:
                _dr = _try_direct()
            except Exception as _ed:  # noqa: BLE001 — 직통 경로 오류는 Pillow 폴백으로 흡수
                _dr = {"ok": False, "reason": f"direct-error {type(_ed).__name__}: {_ed}"}
            if _dr.get("ok"):
                _direct_done = True
                _route = "ffzp"
                _parity = _dr.get("parity")
                res["sub_ok"] = bool(_dr.get("sub_ok"))
                res["ns_ok"] = bool(_dr.get("ns_ok"))
            else:
                res["fallback_reason"] = str(_dr.get("reason") or "gate")
                log(f"[ff-direct] scene {i+1} {sc.get('id') or ''} 폴백 → Pillow ({res['fallback_reason']})")

        if not _direct_done:
            # ── 와따씨 확장 준비 (2026-12-16 v1.8.0) — 스탬프·표정 파츠·UI 목업
            stamps = WFX.prepare_stamps(_stamp_specs, W, H, font_path, _stamp_font) if WFX is not None else []
            parts_prep = WFX.prepare_parts(_part_specs, work, resolve_image, i, W, H) if WFX is not None else []
            ui_prep = WFX.prepare_uis(_ui_specs, {"work": work, "resolve": resolve_image, "W": W, "H": H,
                                                  "fps": fps, "font_bold": _bold_font, "font_black": _stamp_font,
                                                  "idx": i, "bg_src": bg_src}) if WFX is not None else []
            ui_full_bg = next((u.get("full_bg") for u in ui_prep if u.get("full_bg") is not None), None)
            if stamps or parts_prep or ui_prep:
                log(f"[wattasi] scene {i+1} stamps={len(stamps)} parts={len(parts_prep)} "
                    f"ui={[u.get('type') for u in ui_prep]}" + (f" cam={_cam_spec.get('mode')}" if _cam_spec else ""))
            # ── v1.11.0 → v1.17.0-track1 B4 2단 입·코드 눈 깜빡임 (다른 parts 는 그대로 통과)
            if WFX is not None and hasattr(WFX, "make_code_blink") and (parts_prep or _blink_spec is not None):
                try:
                    parts_prep, _code_rep = _codify_scene_parts(
                        parts_prep, _part_specs, sc, i, dur, nframes, tailf, fps, bg_prepared, blinks, W, H, job)
                    for _ck in ("mouth_code", "blink_code", "blink_legacy", "blink_failed"):
                        _src_k = {"mouth_code": "mouth", "blink_code": "blink",
                                  "blink_legacy": "blink_legacy", "blink_failed": "blink_failed"}[_ck]
                        if _code_rep.get(_src_k):
                            QCCTX.setdefault(_ck, []).extend(_code_rep[_src_k])
                except Exception as _e_cp:  # noqa: BLE001 — 코드 파츠 오류로 렌더를 망치지 않는다
                    log(f"[code-parts] ⚠ scene {i+1} 코드 입·눈 생성 오류: {type(_e_cp).__name__}: {_e_cp}")
            # ── v1.17.0-track1 E5 — 입 패치·얼굴 ROI 피부색 누출 검출 게이트(S08·S35)
            try:
                _sk_v = skin_leak_gate_scene(parts_prep, sc, i, bg_prepared, job)
                if _sk_v:
                    QCCTX.setdefault("skin_leak", []).extend(_sk_v)
                    for _v in _sk_v[:8]:
                        log(f"[skin-leak] {'❌' if job.get('skin_warn_only') is not True and job.get('skin_leak_gate', True) is not False else '⚠'} "
                            f"scene {i+1} {_v.get('scene')} {_v.get('kind')} tag={_v.get('tag')} — {', '.join(_v.get('reasons') or [])}")
            except Exception as _e_sk:  # noqa: BLE001 — 게이트 오류로 렌더를 망치지 않는다
                log(f"[skin-leak] ⚠ scene {i+1} 검출 오류: {type(_e_sk).__name__}: {_e_sk}")
            # 자막은 문구(덩어리)가 바뀔 때만 새로 그린다 — 프레임마다 글자를 다시 그리지 않는다
            sub_layers: Dict[int, tuple] = {}
            # 오버레이 준비 — 장면 시작 전에 한 번(이미지는 완성판, 영상은 디코더)
            ovs = []
            for k, spec in enumerate(ov_specs):
                prep = prepare_overlay(spec, work, i * 10 + k, W, H, fps)
                if prep:
                    ovs.append(prep)
                    log(f"[overlay] scene {i+1} {prep['kind']} {prep['w']}x{prep['h']} at ({prep['x']},{prep['y']})"
                        f" {spec.get('pos') or spec.get('position') or 'top_right'}")
            sdir.mkdir(parents=True, exist_ok=True)
            if nsdir != sdir:
                nsdir.mkdir(parents=True, exist_ok=True)
            _enc_base = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                         "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-an"] + _enc_vargs(SCENE_ENC_THREADS)
            proc = None
            rc = 0
            if need_sub:
                cmd = _enc_base + ["-movflags", "+faststart", str(tmp_mp4)]
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
            # ── 무자막본(2026-12-21) — 자막 굽기 직전 프레임을 자막 없는 장면 클립으로 따로 인코딩
            nosub_proc = None
            rc_ns = 0
            if need_nosub:
                cmd_ns = _enc_base + ["-movflags", "+faststart", str(tmp_ns_mp4)]
                nosub_proc = subprocess.Popen(cmd_ns, stdin=subprocess.PIPE)
            log(f"[longform] scene {i+1}/{len(scenes)} frames={nframes + tailf}"
                f"{' (여운 포함)' if tailf else ''} (render · pillow"
                + (f" · 부분캐시 sub={'X' if need_sub else 'hit'} ns={'X' if need_nosub else 'hit'}" if (not need_sub or not need_nosub) else "")
                + ")")
            thumb_at = max(1, int(nframes * 0.4))
            held_frame = None
            held_nosub = None
            _ov_dual_cache = None
            prev_mouth, hold = "closed", 0

            def _paint_frame(frame, f, t, blink, mouth):
                """자막을 굽기 전까지의 한 프레임 — 캐릭터·파츠·오버레이·UI·카드·스탬프·카메라 후처리.

                원래 프레임 루프 안에 있던 코드를 그대로 옮겼다(동작 동일). 엔딩 여운 프레임에서
                자막본(자막이 구워진 바탕)과 무자막본(자막 없는 바탕)을 각각 그릴 때 두 번 불린다.
                """
                # 표정 → 입/눈 프레임 — 캐릭터마다 따로 고른다.
                #   리깅 파츠(base/mouth_open/eyes_closed)가 있으면 립싱크·눈깜빡임(2단 고정 · B4),
                #   그 외 이름(rage·cry·despair…)은 그 표정을 장면 내내 유지한다.
                #   v1.9.5 — 표정 컷도 표정 전용 리깅 파츠(`{표정}_mouth_open` 등)가 있으면
                #            그 표정을 유지한 채 입·눈만 바꿔 그린다(없으면 예전처럼 정적 표정).
                def _sprite_for(p: dict) -> Image.Image:
                    cs = p["cs"]
                    spr = cs["sprites"]
                    e = p["expr"]
                    if e and e not in RIG_KEYS:
                        er = (cs.get("expr_rig") or {}).get(e) or {}
                        if blink and "eyes_closed" in er:
                            return spr[er["eyes_closed"]]
                        if mouth == "open" and "mouth_open" in er:
                            return spr[er["mouth_open"]]
                        return spr.get(e) or spr["base"]
                    if blink and "eyes_closed" in cs.get("rig", set()):
                        return spr["eyes_closed"]
                    if mouth == "open" and "mouth_open" in cs.get("rig", set()):
                        return spr["mouth_open"]
                    return spr["base"]

                # 몸통 고정 — 이제 눈 깜빡임·입 립싱크만 움직인다(2026-12-04 v3).
                for p in placements:
                    frame = paste_char(frame, _sprite_for(p), (p["x"], p["bottom"]), 0.0, 0.0)
                # 고정좌표 표정 파츠 레이어 (2026-12-16 v1.8.0) — 같은 좌표에서 변형끼리 교체
                if _parts_follow_cam and parts_prep:
                    # 2026-12-18 — 배경(kenburns)과 **같은 카메라 창**을 쓰고(WFX.camera_view),
                    #   파츠 좌표(x_ratio=프레임 기준)를 기준판 좌표로 옮겨(sx·sy) 변환한다.
                    #   팬(left/right/pan) 컷에서 패치만 제자리에 남던 이탈을 고쳤다.
                    # 2026-12-25 v1.10.3 — 레거시 kenburns(in/out/left/right) 컷은 background 와 같은 legacy 창을 쓴다.
                    _sx = _bg_base_size[0] / float(W)
                    _sy = _bg_base_size[1] / float(H)
                    if _legacy_follow:
                        _v = WFX.legacy_camera_view(t, dur, kb, _bg_base_size[0], _bg_base_size[1], W, H)
                        _ckw, _ckh = _v["kw"], _v["kh"]
                        _ccx, _ccy = _v["cx"], _v["cy"]
                    elif hasattr(WFX, "camera_view"):
                        _v = WFX.camera_view(t, dur, kb, _cam_spec, _bg_base_size[0], _bg_base_size[1], W, H)
                        _ckw, _ckh = _v["kw"], _v["kh"]
                        _ccx, _ccy = _v["cx"], _v["cy"]
                    else:
                        _cz, _cfx, _cfy = WFX.camera_zoom_focus(t, dur, kb, _cam_spec)
                        _ccx, _ccy, _ccw, _cch = WFX.camera_base_window(_bg_base_size[0], _bg_base_size[1],
                                                                       _cz, _cfx, _cfy)
                        _ckw, _ckh = W / _ccw, H / _cch
                        _sx = _sy = 1.0
                    for _pt in parts_prep:
                        for _pim, _px, _py in _part_frames_at_cam(_pt, t, _ckw, _ckh, _ccx, _ccy,
                                                                 _sx, _sy, W, H,
                                                                 edge_round=_legacy_follow):
                            if _pim is not None:
                                frame.paste(_pim, (_px, _py), _pim)
                else:
                    for _pt in parts_prep:
                        for _pim, _px, _py in WFX.part_frames_at(_pt, t):
                            if _pim is not None:
                                frame.paste(_pim, (_px, _py), _pim)
                # 장면 위 오버레이 — 배경·캐릭터 위, 카드·자막 아래
                for ov in ovs:
                    _ock = id(ov)
                    _ocv = _ov_dual_cache.get(_ock) if _ov_dual_cache is not None else None
                    if _ocv is not None and _ocv[0] == f:
                        img_ov = _ocv[1]    # 꼬리 프레임 이중 그리기 — 영상 오버레이 디코더를 두 번 읽지 않는다
                    else:
                        img_ov = ov["frame"](f, t)
                        if _ov_dual_cache is not None:
                            _ov_dual_cache[_ock] = (f, img_ov)
                    if img_ov is not None:
                        if WFX is not None:
                            img_ov, _ox, _oy = WFX.overlay_anim(ov, img_ov, t, W, H)
                        else:
                            _ox, _oy = ov["x"], ov["y"]
                        frame.paste(img_ov, (_ox, _oy), img_ov)
                # UI 목업 (폰·영수증·카톡·도표) — 배경·캐릭터 위, 스탬프·카드·자막 아래
                for _ui in ui_prep:
                    _ur = _ui["frame"](t, dur)
                    if _ur is not None:
                        frame.paste(_ur[0], (_ur[1], _ur[2]), _ur[0])
                if card:
                    frame = draw_card(frame, card, font_path, W, H, t)
                # 큰 숫자 스탬프 팝인 (2026-12-16 v1.8.0)
                for _st in stamps:
                    _sr = WFX.stamp_frame(_st, t, dur)
                    if _sr is not None:
                        frame.paste(_sr[0], (_sr[1], _sr[2]), _sr[0])

                # 카메라 워킹 후처리 (v1.9.0) — 휘프 수평 모션블러·쉐이크 프레임 이동.
                #   배경·캐릭터·카드가 합쳐진 프레임을 움직이고, 자막은 이 뒤에 얹어 안 흔들리게 한다.
                if _cam_spec is not None and WFX is not None and hasattr(WFX, "camera_post"):
                    frame = WFX.camera_post(frame, t, dur, _cam_spec, W, H, fps)
                return frame

            try:
                for f in range(nframes + tailf):
                    _is_tail = f >= nframes
                    if _is_tail:
                        t = (nframes - 1) / fps
                    else:
                        t = f / fps
                        if ui_full_bg is not None:
                            frame = ui_full_bg.copy()
                        else:
                            frame = kenburns(bg_src, t, dur, kb, W, H, prepared=bg_prepared, cam=_cam_spec)
                    rms = rms_data[f] if f < len(rms_data) else 0.0
                    prev_mouth, hold = mouth_state(rms, prev_mouth, hold)
                    blink = any(a <= t <= b for a, b in blinks)
                    if not _is_tail:
                        _ov_dual_cache = None
                        frame = _paint_frame(frame, f, t, blink, prev_mouth)
                        # ── 무자막본 — 자막을 굽기 **직전** 프레임을 자막 없는 클립으로 보낸다.
                        if need_nosub and nosub_proc is not None and nosub_proc.stdin:
                            if f == nframes - 1:
                                held_nosub = frame.copy()
                            nosub_proc.stdin.write(frame.tobytes() if frame.mode == "RGB" else frame.convert("RGB").tobytes())
                        _sf = frame
                    else:
                        # 엔딩 여운 — 마지막 화면을 그대로 유지(v1.13.5 와 같은 방식: 보관한 프레임에 한 번 더 페인트)
                        _dual_tail = bool(need_sub and need_nosub and held_nosub is not None and held_frame is not None)
                        _ov_dual_cache = {} if _dual_tail else None
                        if need_nosub and held_nosub is not None and nosub_proc is not None and nosub_proc.stdin:
                            _nsf = _paint_frame(held_nosub.copy(), f, t, blink, prev_mouth)
                            nosub_proc.stdin.write(_nsf.tobytes() if _nsf.mode == "RGB" else _nsf.convert("RGB").tobytes())
                        _sf = _paint_frame(held_frame.copy(), f, t, blink, prev_mouth) if (need_sub and held_frame is not None) else None
                    if need_sub and _sf is not None:
                        # inline 자막 — 무자막과 같은 프레임에서 composite_region 1회(1세대 인코드 · 2세대 열화 0)
                        if (not base_mode) and job.get("subtitle", True) and chunks:
                            idx, acc = 0, 0.0
                            pos = t / dur * cw_tot
                            for _w_c in _cue_w:
                                acc += _w_c
                                if pos <= acc:
                                    break
                                idx += 1
                            idx = min(idx, len(chunks) - 1)
                            lay = sub_layers.get(idx)
                            if lay is None:      # 문구가 바뀔 때만 글자를 그린다
                                lay = subtitle_layer(chunks[idx], font_path, W, H,
                                                     speaker, speaker_color, sub_scale, hl_numbers, sc_style,
                                                     role=sc_role, theme=_theme_use, spk_overrides=spk_overrides)
                                sub_layers[idx] = lay or (None, 0, 0)
                            if lay and lay[0] is not None:
                                _sf = composite_region(_sf, lay[0], (lay[1], lay[2]))
                        if f == thumb_at and (need_sub or base_mode):
                            _sf.convert("RGB").save(sdir / "thumb.png")
                        if f == nframes - 1:
                            held_frame = _sf.copy()
                        if proc is not None and proc.stdin:
                            proc.stdin.write(_sf.tobytes() if _sf.mode == "RGB" else _sf.convert("RGB").tobytes())
            finally:
                for _pr in (proc, nosub_proc):
                    if _pr is not None and _pr.stdin:
                        try:
                            _pr.stdin.close()
                        except Exception:
                            pass
                rc = proc.wait() if proc is not None else 0
                rc_ns = nosub_proc.wait() if nosub_proc is not None else 0
                for ov in ovs:
                    op = ov.get("proc")
                    if op is not None:
                        try:
                            if op.stdout:
                                op.stdout.close()
                        except Exception:
                            pass
                        try:
                            op.kill()
                        except Exception:
                            pass
                        try:
                            op.wait(timeout=5)
                        except Exception:
                            pass
            if need_sub:
                if rc != 0 or not tmp_mp4.exists() or tmp_mp4.stat().st_size < 1000:
                    log(f"[longform] ❌ scene {i+1} 인코딩 실패 rc={rc}")
                    res["rc"] = int(rc or 3)
                    res["error"] = f"scene {i+1} 인코딩 실패 rc={rc}"
                    res["elapsed"] = round(time.time() - _ts, 2)
                    return res
                os.replace(str(tmp_mp4), str(sdir / "scene.mp4"))   # v1.12.0 원자 저장(.tmp → mv)
                res["sub_ok"] = True
            if need_nosub:
                if rc_ns != 0 or not tmp_ns_mp4.exists() or tmp_ns_mp4.stat().st_size < 1000:
                    log(f"[nosub] ⚠ scene {i+1} 무자막 클립 인코딩 실패 rc={rc_ns} — longform_nosub.mp4 를 만들 수 없습니다")
                    if not res.get("sub_ok"):
                        res["rc"] = int(rc_ns or 3)
                        res["error"] = f"scene {i+1} 무자막 인코딩 실패 rc={rc_ns}"
                        res["elapsed"] = round(time.time() - _ts, 2)
                        return res
                else:
                    os.replace(str(tmp_ns_mp4), str(nsdir / "scene.mp4"))   # v1.12.0 원자 저장
                    res["ns_ok"] = True

        # ── B2 (v1.17.0-track1) — scene 캐시 meta 에 blink_closed_frames/mouth_open_frames 저장.
        #    캐시 재사용(히트) 시에도 qc_report·Gate 3 립싱크 실적이 비지 않도록 QC 행까지 보존한다.
        _sid_i = str(sc.get("id") or f"scene {i + 1}")
        _bl_rows = [r for r in (QCCTX.get("blink_code") or [])
                    if isinstance(r, dict)
                    and (int(r.get("scene_index") or 0) == i + 1 or str(r.get("scene") or "") == _sid_i)]
        _mo_rows = [r for r in (QCCTX.get("mouth_code") or [])
                    if isinstance(r, dict)
                    and (int(r.get("scene_index") or 0) == i + 1 or str(r.get("scene") or "") == _sid_i)]
        _bl_closed = sorted({int(f) for r in _bl_rows for f in (r.get("closed_frames") or [])})
        _mo_open = sorted({int(f) for r in _mo_rows for f in (r.get("open_frames") or [])})
        res["meta"] = {
            "seconds": round(dur, 3), "frames": nframes, "fps": fps, "w": W, "h": H,
            "img_missing": bool(str(sc.get("image") or "").startswith("ai:")) and (img_fail["n"] - _if0) > 0,
            "imgfp": _img_fp(sc.get("image")),
            "text": str(sc.get("text") or "")[:200],
            "route": _route, "parity": _parity, "engine": VERSION,
            "subtitle_pass": ("overlay" if base_mode else "inline"),
            "timing_hash": str(pl.get("timing_hash") or ""),
            "blink_closed_frames": _bl_closed,
            "mouth_open_frames": _mo_open,
            "lipsync_rows": {"blink_code": _bl_rows, "mouth_code": _mo_rows},
        }
        res["route"] = _route
        res["parity"] = _parity
        res["img_fail"] = int(img_fail["n"] - _if0)
        res["elapsed"] = round(time.time() - _ts, 2)
        res["ok"] = bool(res.get("sub_ok") or res.get("ns_ok"))
        return res

    # ── 워커 풀 실행 (fork · 워커는 render() 클로저를 물려받는다) ─────────────
    global _V1140_PROCESS_SCENE
    _V1140_PROCESS_SCENE = process_scene
    if _task_indices:
        _mgb = _mem_avail_gb()
        log(f"[parallel] scene workers={_workers} · 렌더 대상 {len(_task_indices)}/{len(scenes)}컷 · "
            f"캐시 재사용 {len(scenes) - len(_task_indices)}컷"
            + (f" · MemAvailable {_mgb:.2f}GB" if _mgb is not None else ""))
    _results: List[dict] = []
    if _workers > 1 and len(_task_indices) > 1:
        import multiprocessing as _mp
        from concurrent.futures import ProcessPoolExecutor, as_completed
        try:
            _mpctx = _mp.get_context("fork")
        except ValueError:
            _mpctx = None
        if _mpctx is None:
            _workers = 1
            log("[parallel] fork 컨텍스트 불가 — 인라인 실행")
        else:
            _ex = ProcessPoolExecutor(max_workers=_workers, mp_context=_mpctx)
            _futs = {_ex.submit(_v1140_worker_entry, _i): _i for _i in _task_indices}
            _failed = None
            try:
                for _fu in as_completed(_futs):
                    try:
                        _r = _fu.result()
                    except Exception as _ef:  # noqa: BLE001
                        _r = {"i": _futs[_fu], "ok": False, "error": f"{type(_ef).__name__}: {_ef}", "logs": []}
                    _results.append(_r)
                    if not _r.get("ok") and _failed is None:
                        _failed = _r
                        for _f2 in _futs:
                            _f2.cancel()
            finally:
                _procs = list((getattr(_ex, "_processes", None) or {}).values())
                try:
                    _ex.shutdown(wait=(_failed is None), cancel_futures=True)
                except Exception:
                    pass
                if _failed is not None:
                    for _p in _procs:
                        try:
                            _p.terminate()
                        except Exception:
                            pass
    elif _task_indices:
        for _i in _task_indices:
            _r = _v1140_worker_entry(_i)
            _results.append(_r)
            if not _r.get("ok"):
                break
    _V1140_PROCESS_SCENE = None

    # ── 결과 병합 — 장면 순서대로(캐시 히트 + 새로 구운 컷을 원래 순서대로) ─────
    _res_by_i = {int(_r["i"]): _r for _r in _results}
    for _i in range(len(scenes)):
        if _i in _hit_map:
            _hs, _hn = _hit_map[_i]
            video_parts.append(Path(_hs) / "scene.mp4")
            thumbs.append((Path(_hs) / "thumb.png") if (Path(_hs) / "thumb.png").exists() else None)
            nosub_parts.append(Path(_hn) / "scene.mp4")
            # B2 — 캐시 히트 장면도 lipsync 실적(blink_closed_frames/mouth_open_frames)을 qc_report 에 복원
            _restore_scene_lipsync_qc(Path(_hs), _i, scenes[_i] if _i < len(scenes) else {})
            continue
        _r = _res_by_i.get(_i)
        if _r is None:
            log(f"[longform] ❌ scene {_i+1} 렌더 결과가 없어 중단합니다")
            return 3
        _sc_i = scenes[_i]
        for _ln in (_r.get("logs") or []):
            log(_ln)
        # 워커 QC 델타 병합(장면 순서) — subtitle_split·expression_map·mouth_code·blink_code 등
        for _k, _v in (_r.get("qc") or {}).items():
            if isinstance(_v, list):
                QCCTX.setdefault(_k, []).extend(_v)
            elif isinstance(_v, dict) and _v:
                _cur = QCCTX.get(_k)
                if isinstance(_cur, dict):
                    _cur.update(_v)
                elif _cur is None:
                    QCCTX[_k] = _v
        if not _r.get("ok"):
            log(f"[longform] ❌ scene {_i+1} 렌더 실패: {_r.get('error') or ('rc=' + str(_r.get('rc')))}")
            if _r.get("trace"):
                log(str(_r["trace"]))
            log("[longform] ❌ 장면 렌더 실패 — 남은 장면 작업을 중단합니다")
            return int(_r.get("rc") or 0) or 3
        img_fail["n"] += int(_r.get("img_fail") or 0)
        _pl = _plans[_i]
        sdir = Path(_pl["sdir"]); nsdir = Path(_pl["nsdir"])
        _vkey = _pl["vkey"]; _nskey = _pl["ns_vkey"]; _sh = _pl["shared"]
        _meta = _r.get("meta") or {}
        if _r.get("sub_ok"):
            cache_put(croot, "scene", _vkey, {}, _meta)
            video_parts.append(sdir / "scene.mp4")
            if _sh:
                nosub_parts.append(sdir / "scene.mp4")      # 자막 없는 공용 클립(base_mode·overlay 옵션 등)
            thumbs.append((sdir / "thumb.png") if (sdir / "thumb.png").exists() else None)
        elif _pl.get("hit"):
            video_parts.append(sdir / "scene.mp4")
            thumbs.append((sdir / "thumb.png") if (sdir / "thumb.png").exists() else None)
        if _r.get("ns_ok"):
            cache_put(croot, "scene", _nskey, {}, _meta)
            nosub_parts.append(nsdir / "scene.mp4")
        elif _pl.get("nhit"):
            nosub_parts.append(nsdir / "scene.mp4")
        elif _pl.get("need_nosub"):
            nosub_complete = False
            log(f"[nosub] ⚠ scene {_i+1} 무자막 클립이 없어 longform_nosub.mp4 를 만들 수 없습니다")
        frames_done += int(_r.get("frames") or 0)
        log(f"[longform] pct={int(100 * frames_done / frames_total)} frame={frames_done}/{frames_total}")
        _rt = str(_r.get("route") or "pillow")
        _ff_stats["route"][_rt] = int(_ff_stats["route"].get(_rt, 0)) + 1
        if _r.get("fallback_reason"):
            _ff_stats["fallbacks"].append({"scene": _i + 1, "id": _sc_i.get("id"),
                                           "reason": _r.get("fallback_reason")})
        _ff_stats["scenes"].append({"scene": _i + 1, "id": _sc_i.get("id"), "route": _rt,
                                    "parity": _r.get("parity"), "elapsed_s": _r.get("elapsed")})
        log(f"[cache] scene {_i+1}/{len(scenes)} 저장 ({time.time()-scene_started:.0f}s 경과) · route={_rt}")
    QCCTX["ff_direct"] = _ff_stats
    log(f"[ff-direct] 장면 경로 — ffszp {_ff_stats['route'].get('ffzp', 0)}컷 · pillow {_ff_stats['route'].get('pillow', 0)}컷 · "
        f"폴백 {len(_ff_stats['fallbacks'])}컷")
    log(f"[cache] 장면 영상 재사용 {scene_hits}/{len(scenes)}장면 · TTS 재사용 {tts_hits}/{len(scenes)}장면 "
        f"· 디렉터리 {croot}")
    # ── v1.17.0-track1 B5 — 실행 중 눈 검출 실패(blink_failed) 자동 FAIL (precheck 놓친 경우 최종 방어)
    _bf_rows = [b for b in (QCCTX.get("blink_failed") or []) if isinstance(b, dict)]
    if _bf_rows:
        if job.get("allow_static_mouth") is True:
            log(f"[blink-eye] ⚠ 눈 검출 실패 {len(_bf_rows)}컷 — allow_static_mouth=true 예외로 WARN 통과")
            QCCTX["blink_eye_runtime"] = {"verdict": "WARN", "rows": _bf_rows}
        else:
            for _b in _bf_rows[:20]:
                log(f"[blink-eye] ❌ [{_b.get('scene')}] {_b.get('reason')} — 눈 미검출·상자 없음(B5)")
            log("[longform] ❌ 눈 검출 실패 컷은 렌더할 수 없습니다(B5 · exit 2). "
                "closed_patch(경로/좌표)로 수동 지정하거나 blink 상자를 고치세요")
            QCCTX["blink_eye_runtime"] = {"verdict": "FAIL", "rows": _bf_rows}
            write_qc_reports(out_dir, job, None, {})
            return 2
    # ── v1.17.0-track1 E5 — 입 패치·얼굴 ROI 피부색 누출 검출·차단 게이트(S08·S35)
    _sk_viol = [v for v in (QCCTX.get("skin_leak") or []) if isinstance(v, dict)]
    if _sk_viol:
        if job.get("skin_warn_only") is True:
            QCCTX["skin_leak_verdict"] = "WARN"
            log(f"[skin-leak] ⚠ 피부색 누출 의심 {len(_sk_viol)}건 — skin_warn_only=true 예외로 WARN 통과")
        else:
            for _v in _sk_viol[:20]:
                log(f"[skin-leak] ❌ scene {_v.get('scene_index')} {_v.get('scene')} {_v.get('kind')} "
                    f"tag={_v.get('tag')} — {', '.join(_v.get('reasons') or [])}")
            log(f"[longform] ❌ 입 패치·얼굴 ROI 피부색 누출 {len(_sk_viol)}건(E5) — 렌더를 중단합니다(exit 2). "
                "입 패치·눈 상자 좌표를 고치거나 skin_warn_only=true(경고만)로 허용하세요")
            QCCTX["skin_leak_verdict"] = "FAIL"
            write_qc_reports(out_dir, job, None, {})
            return 2
    else:
        QCCTX["skin_leak_verdict"] = "PASS"
    log(f"[skin-leak] ✅ E5 통과 — 피부색·순백 누출 {len(_sk_viol)}건")

    # ── v1.9.7 시각 QA 시트 — 입 패치 확대 크롭(lipsync_qc.jpg) · 대표 컷 그리드(visual_qa_grid.jpg)
    #    자막을 굽기 전 장면 클립에서 뽑으므로 자막에 가려지지 않는다. postprocess_output 이
    #    visual_qa_gemini 로 Gemini 비전 1차 스크리닝한다(API 장애는 WARN visual_qa_unavailable).
    if job.get("visual_qa", True) is not False and not preview:
        try:
            if not (QCCTX.get("lipsync_qc") or {}).get("path"):
                _lqc = build_lipsync_qc_sheet(scenes, video_parts, durations,
                                              out_dir / "lipsync_qc.jpg", W, H)
                if _lqc.get("path"):
                    QCCTX["lipsync_qc"] = _lqc
                    log(f"[vis] lipsync_qc.jpg — 입 패치 컷 {len(_lqc.get('tiles') or [])}개"
                        f" (전체 {_lqc.get('total_parts_scenes', 0)}컷)")
                else:
                    log("[vis] 입 패치(parts) 적용 컷이 없어 lipsync_qc.jpg 생략")
            if not (QCCTX.get("visual_qa_grid") or {}).get("path"):
                _vgrid = build_visual_qa_grid(scenes, video_parts, durations,
                                               out_dir / "visual_qa_grid.jpg", W, H)
                if _vgrid.get("path"):
                    QCCTX["visual_qa_grid"] = _vgrid
                    log(f"[vis] visual_qa_grid.jpg — 대표 컷 {len(_vgrid.get('tiles') or [])}컷")
        except Exception as _e_vis:  # noqa: BLE001
            log(f"[vis] ⚠ 시각 QA 시트 생성 오류: {type(_e_vis).__name__}: {_e_vis}")

    # ── base_mode: 자막을 뺀 장면 클립에 지금 대사로 자막만 입힌다 ──
    #    자막 문구만 바꿈 재렌더는 장면 클립이 캐시에서 그대로 나오므로 이 패스만 돌면 된다.
    if base_mode and job.get("subtitle", True):
        metas: List[dict] = []
        for i, sc in enumerate(scenes):
            tailf_i = int(round(end_tail * fps)) if (i == len(scenes) - 1 and end_tail > 0) else 0
            _sty_i = norm_sub_style(sc.get("sub_style") or SUB_STYLE)
            _txt_i = re.sub(r"\s+", " ", str(sc.get("text") or "")).strip()
            _cues_i = _sub_cues_of(sc)
            _auto_i = False
            if _cues_i:
                _ch_i = _cues_i
            elif _sty_i == "underline":
                _ch_i = _auto_cues_for(_txt_i, font_path, W, H, sub_scale) if _txt_i else []
                _auto_i = len(_ch_i) > 1
                if _auto_i:
                    QCCTX.setdefault("subtitle_split", []).append(
                        {"scene": i + 1, "id": str(sc.get("id") or f"scene {i + 1}"),
                         "text": _txt_i, "cues": _ch_i})
            else:
                _ch_i = sub_chunks(str(sc.get("text") or ""))
            _spk_i = str(sc.get("speaker") or "")
            _role_i = WFX.norm_role(sc.get("sub_role") or sc.get("caption_role") or sc.get("role")) if WFX is not None else None
            if not _role_i and caption_theme is not None:
                _role_i = "dialogue" if _spk_i else "narration"
            if _sty_i != "underline":
                _role_i = None
            metas.append({"frames": frame_counts[i], "tail": tailf_i, "dur": durations[i],
                          "chunks": _ch_i,
                          "weights": (_auto_cue_weights(_ch_i, font_path, W, H, sub_scale) if _auto_i else None),
                          "speaker": _spk_i,
                          "style": _sty_i,
                          "role": _role_i,
                          "sub": bool(job.get("subtitle", True))})
        if any(m["chunks"] for m in metas):
            _burn_theme = caption_theme or (WFX.default_caption_theme() if WFX is not None else None)
            # v1.14.0 — ffmpeg overlay 1패스(2세대 인코드) 우선 · 실패 시 기존 Pillow burn_subtitles 폴백
            burned = burn_subtitles_overlay(video_parts, metas, work / "subs_burned.mp4", W, H, fps,
                                            font_path, speaker_color, sub_scale, hl_numbers,
                                            theme=_burn_theme, spk_overrides=spk_overrides,
                                            cue_dir=work / "cuepng")
            if not (burned and burned.exists()):
                log("[base] 자막 overlay 패스 실패 — 기존 Pillow burn_subtitles 로 폴백")
                burned = burn_subtitles(video_parts, metas, work / "subs_burned.mp4", W, H, fps,
                                        font_path, speaker_color, sub_scale, hl_numbers,
                                        theme=_burn_theme, spk_overrides=spk_overrides)
            if burned and burned.exists():
                video_parts = [burned]
            else:
                log("[base] ⚠ 자막 합성에 실패해 자막 없는 결과로 계속합니다")

    # ── 조각 이어 붙이기 → 소리 섞기 ───────────────────────────
    out_mp4 = out_dir / "longform_final.mp4"
    list_txt = work / "concat.txt"
    list_txt.write_text("".join(f"file '{p}'\n" for p in video_parts), encoding="utf-8")
    video_total = total + end_tail

    def assemble(copy_video: bool, duck_on: bool, parts: Optional[List[Path]] = None,
                 dst: Optional[Path] = None) -> int:
        # parts/dst 를 주면 무자막 마스터(2026-12-21)처럼 다른 조각 목록을 같은 오디오 그래프로 합성한다.
        _dst = dst or out_mp4
        _list = list_txt
        if parts is not None:
            _list = work / "concat_nosub_assemble.txt"
            _list.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
        cmd = ["ffmpeg", "-y", "-loglevel", "error",
               "-f", "concat", "-safe", "0", "-i", str(_list)]
        idx = 1
        nar_i: Optional[int] = None
        bgm_i: Optional[int] = None
        if has_narr:
            nar_i = idx
            cmd += ["-i", str(narration)]
            idx += 1
        if bgm_path:
            bgm_i = idx
            cmd += ["-stream_loop", "-1", "-i", str(bgm_path)]
            idx += 1
        sfx_idx = []
        for it in sfx_items:
            sfx_idx.append((idx, it))
            cmd += (["-stream_loop", "-1"] if it["loop"] else []) + ["-i", str(it["path"])]
            idx += 1

        fc: List[str] = []
        base: List[str] = []      # 나레이션·BGM — 원래 비율 유지
        sfxs: List[str] = []      # 현장 효과음 — normalize=0 으로 위에 얹는다
        fade = ""
        if video_total > END_FADE_S + 0.2:
            fade = f",afade=t=out:st={max(0.0, video_total - END_FADE_S):.2f}:d={END_FADE_S:.2f}"
        if nar_i is not None and bgm_i is not None and duck_on:
            # 나레이션이 있을 때만 BGM 을 눌러 주는 덕킹(sidechaincompress)
            fc.append(f"[{nar_i}:a]aresample=48000,volume=1.0,atrim=0:{video_total:.2f},asplit=2[nar][narside]")
            fc.append(f"[{bgm_i}:a]aresample=48000,volume={bgm_vol:.3f},atrim=0:{video_total:.2f}[bg0]")
            fc.append("[bg0][narside]sidechaincompress=threshold=0.06:ratio=3:attack=20:release=350[bg]")
            base = ["[nar]", "[bg]"]
        else:
            if nar_i is not None:
                fc.append(f"[{nar_i}:a]aresample=48000,volume=1.0,atrim=0:{video_total:.2f}[nar]")
                base.append("[nar]")
            if bgm_i is not None:
                fc.append(f"[{bgm_i}:a]aresample=48000,volume={bgm_vol:.3f},atrim=0:{video_total:.2f}[bg]")
                base.append("[bg]")
        # 현장 효과음 — 장면 시작 지점으로 밀고(adelay) 장면 길이만큼만 쓴다
        for k, (src_i, it) in enumerate(sfx_idx):
            delay = int(round(it["start"] * 1000))
            fc.append(f"[{src_i}:a]aresample=48000,atrim=0:{it['dur']:.2f},asetpts=N/SR/TB,"
                      f"volume={it['vol']:.3f},adelay={delay}|{delay}[sfx{k}]")
            sfxs.append(f"[sfx{k}]")
        tail_fx = f",atrim=0:{video_total:.2f}{fade}[aout]"
        if base and sfxs:
            # 나레이션·BGM 은 지금까지 쓰던 비율 그대로(2입력 amix) 섞고,
            # 현장 효과음은 그 위에 normalize=0 으로 얹는다(목소리·BGM 을 깎지 않게).
            if len(base) == 1:
                fc.append(f"{base[0]}anull[nb]")
            else:
                fc.append(f"{''.join(base)}amix=inputs={len(base)}:duration=longest:dropout_transition=0[nb]")
            fc.append(f"[nb]{''.join(sfxs)}amix=inputs={len(sfxs) + 1}:duration=longest:"
                      f"dropout_transition=0:normalize=0{tail_fx}")
        elif base:
            if len(base) == 1:
                fc.append(f"{base[0]}apad{tail_fx}")
            else:
                fc.append(f"{''.join(base)}amix=inputs={len(base)}:duration=longest:dropout_transition=0{tail_fx}")
        elif sfxs:
            fc.append(f"{''.join(sfxs)}amix=inputs={len(sfxs)}:duration=longest:dropout_transition=0:"
                      f"normalize=0,apad{tail_fx.replace(',atrim', ',atrim', 1)}")
        if base or sfxs:
            cmd += ["-filter_complex", ";".join(fc), "-map", "0:v", "-map", "[aout]"] + _enc_aargs()
        else:
            cmd += ["-an"]
        if copy_video:
            cmd += ["-c:v", "copy"]
        else:
            cmd += _enc_vargs()
        cmd += ["-shortest", "-movflags", "+faststart", str(_dst)]
        log(f"[{'nosub' if dst else 'longform'}] 합성 시작 ({W}x{H}@{fps}, {video_total:.1f}s"
            f"{' +SFX ' + str(len(sfx_items)) if sfx_items else ''}, "
            f"video={'copy' if copy_video else 're-encode'}{' · 덕킹' if duck_on else ''})")
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            log(f"[warn] 합성 실패(rc={r.returncode}): {r.stderr.strip()[-300:]}")
        return r.returncode

    # ── v1.17.0-track1 A2+D1 — concat 전 probe 호환 검사 — 코덱·해상도·fps·픽셀포맷·오디오 파라미터가
    #    모두 일치할 때만 -c:v copy. 불일치 시 자동 재인코딩 폴백 + qc_report["concat_fallback"] 기록.
    _concat_probe: Optional[dict] = None
    _copy_allowed = True
    if RC is not None and hasattr(RC, "check_concat_segments") and video_parts:
        try:
            _concat_probe = RC.check_concat_segments(
                list(video_parts), expect={"width": int(W), "height": int(H), "fps": float(fps)})
        except Exception as _e_cp:  # noqa: BLE001 — probe 오류는 기존 동작으로 폴백
            log(f"[concat-probe] ⚠ probe 실패({type(_e_cp).__name__}: {_e_cp}) — 기존 동작 유지")
            _concat_probe = None
        if _concat_probe is not None:
            if _concat_probe.get("ok"):
                log(f"[concat-probe] ✅ 세그먼트 {_concat_probe.get('checked', 0)}개 호환 — "
                    f"{_concat_probe.get('ref', {}).get('v_codec')} {_concat_probe.get('ref', {}).get('width')}x"
                    f"{_concat_probe.get('ref', {}).get('height')}@{_concat_probe.get('ref', {}).get('fps')} "
                    f"{_concat_probe.get('ref', {}).get('pix_fmt')} → -c:v copy 허용")
            else:
                _copy_allowed = False
                _mm = _concat_probe.get("mismatch") or []
                for _mi in _mm[:12]:
                    log(f"[concat-probe] ⚠ 불일치 {Path(str(_mi.get('part'))).name}: "
                        + ", ".join(str(x) for x in (_mi.get("diffs") or [])[:6]))
                log(f"[concat-probe] ⚠ 세그먼트 불일치 {len(_mm)}개 — -c:v copy 금지 → 자동 재인코딩 폴백")
                QCCTX["concat_fallback"] = _concat_probe
    QCCTX["concat_probe"] = _concat_probe or {}
    rc = 1
    if _copy_allowed:
        variants = [(True, bool(bgm.get("duck", False))), (True, False), (False, False)]
    else:
        variants = [(False, bool(bgm.get("duck", False))), (False, False)]
    for copy_video, duck_on in variants:
        rc = assemble(copy_video, duck_on)
        if rc == 0 and out_mp4.exists() and out_mp4.stat().st_size >= 10000:
            break
        log(f"[longform] 합성 재시도 (video={'copy' if copy_video else 're-encode'}, "
            f"덕킹={'on' if duck_on else 'off'})")
    if rc != 0 or not out_mp4.exists():
        log(f"[longform] ❌ ffmpeg 실패 rc={rc}")
        return rc or 3

    # ── v1.17.0-track1 A2 — only_cuts/only_scenes 부분 재렌더 검산: 최종본 프레임·길이 vs 기대값
    if _only_ids:
        try:
            _op = RC.probe_segment(out_mp4) if (RC is not None and hasattr(RC, "probe_segment")) else {}
            _exp_frames = int(sum(frame_counts) + int(round(end_tail * fps)))
            _got_frames = int(_op.get("nb_frames") or 0)
            _got_dur = float(_op.get("format_duration") or 0.0)
            _ver = {"expected_frames": _exp_frames, "got_frames": _got_frames,
                    "expected_seconds": round(video_total, 3), "got_seconds": round(_got_dur, 3),
                    "rebuilt_cuts": len(_hit_ids),
                    "ok": (not _got_frames) or abs(_got_frames - _exp_frames) <= 1}
            QCCTX["only_cuts_verify"] = _ver
            if _ver["ok"]:
                log(f"[rebuild] 검산 OK — frames {_got_frames}/{_exp_frames} · {_got_dur:.2f}s/{video_total:.2f}s · "
                    f"재렌더 {len(_hit_ids)}컷")
            else:
                log(f"[rebuild] ⚠ 검산 불일치 — frames {_got_frames}/{_exp_frames} · "
                    f"{_got_dur:.2f}s/{video_total:.2f}s (재렌더 {len(_hit_ids)}컷 · 프레임 ±1 허용)")
        except Exception as _e_ov:  # noqa: BLE001
            log(f"[rebuild] ⚠ 검산 생략: {type(_e_ov).__name__}: {_e_ov}")

    # ── 엔딩 아웃트로 판정 (v1.9.3) — 『엑스의 고백』 채널일 때만 자동, 샘플 프리뷰는 제외 ──
    outro_file, outro_reason = resolve_outro(job)
    if preview:
        outro_file, outro_reason = None, "preview_sample — 샘플 렌더에는 붙이지 않음"
    if outro_file is not None:
        log(f"[outro] 자동 병합 예정 — {outro_file.name} ({outro_reason})")
    else:
        log(f"[outro] 없음 — {outro_reason}")

    # ── v1.15.0 (2026-12-29) 자동 후처리 — 정규화 → 선저장(nosub·preview540·qc_report) → postcheck → 아웃트로 → 540p 갱신
    #    무자막 마스터(longform_nosub.mp4)도 postcheck **이전**에 만든다 — postcheck 정지·타임아웃에도 남는다.
    _ns_state = {"built": False, "ok": False, "path": out_dir / "longform_nosub.mp4"}

    def _build_nosub() -> bool:
        if _ns_state["built"]:
            return bool(_ns_state["ok"])
        nosub_mp4 = _ns_state["path"]
        _ns_state["built"] = True
        if not (nosub_complete and len(nosub_parts) == len(scenes)):
            log(f"[nosub] ⚠ 무자막 장면 클립이 일부 빠져 longform_nosub.mp4 를 만들지 못했습니다 "
                f"({len(nosub_parts)}/{len(scenes)}장면)")
            return False
        try:
            rc_ns = 1
            for copy_video, duck_on in variants:
                rc_ns = assemble(copy_video, duck_on, parts=nosub_parts, dst=nosub_mp4)
                if rc_ns == 0 and nosub_mp4.exists() and nosub_mp4.stat().st_size >= 10000:
                    break
                log(f"[nosub] 합성 재시도 (video={'copy' if copy_video else 're-encode'}, "
                    f"덕킹={'on' if duck_on else 'off'})")
            if rc_ns == 0 and nosub_mp4.exists() and nosub_mp4.stat().st_size >= 10000:
                if job.get("normalize", True) is not False:
                    _ns_fin = finalize_loudness(nosub_mp4, job, tag="nosub")
                    log(f"[nosub] 라우드니스 {'OK' if _ns_fin.get('ok') else 'WARN'} · "
                        f"I={(_ns_fin.get('after') or {}).get('input_i', '?')} LUFS · "
                        f"TP={(_ns_fin.get('after') or {}).get('input_tp', '?')} dBTP · attempts={_ns_fin.get('attempts')}")
                else:
                    log("[nosub] 정규화 건너뜀(normalize=false)")
                log(f"[nosub] 무자막 마스터 저장 — longform_nosub.mp4 "
                    f"({nosub_mp4.stat().st_size / 1048576:.1f}MB)")
                _ns_state["ok"] = True
                return True
            log(f"[nosub] ❌ 무자막본 합성 실패 rc={rc_ns}")
        except Exception as e:  # noqa: BLE001
            log(f"[nosub] ⚠ 무자막본 저장 오류: {type(e).__name__}: {e}")
        return False

    _pv_tp = -1.5
    try:
        if job.get("preview540_tp_max") not in (None, ""):
            _pv_tp = float(job.get("preview540_tp_max"))
    except (TypeError, ValueError):
        _pv_tp = -1.5
    _pv_guard = job.get("preview540_tp_guard", True) is not False

    def _pre_save(rep: Dict[str, object]) -> None:
        # ①-b postcheck 이전 저장 — nosub → preview540 → 예비 qc_report (실패해도 각각 독립)
        _build_nosub()
        if job.get("preview540", True) is not False:
            _pp = make_preview540(out_mp4, out_dir, tp_max=_pv_tp, tp_guard=_pv_guard)
            if _pp:
                rep["preview540"] = str(_pp)
                rep["_pre_preview540"] = True
        rep["pre_save"] = True
        try:
            write_qc_reports(out_dir, job, None, dict(rep))
        except Exception as _e_psr:  # noqa: BLE001
            log(f"[pre-save] ⚠ 예비 qc_report 저장 실패: {type(_e_psr).__name__}: {_e_psr}")
        log("[pre-save] ✅ postcheck 이전 산출물 선저장 완료 — longform_final · "
            + ("longform_nosub · " if _ns_state["ok"] else "nosub(없음) · ")
            + ("preview540 · " if rep.get("_pre_preview540") else "preview540(없음) · ")
            + "qc_report.json")

    post_rep = postprocess_output(out_mp4, out_dir, job, outro=outro_file, pre_save=_pre_save)
    _post_fail = str(post_rep.get("qc_verdict") or "") == "FAIL"
    if _post_fail:
        log("[longform] ❌ postcheck FAIL — 완성본으로 내보내지 않습니다(exit 2). "
            "썸네일·검수본·업로드 없음. qc_post.json 의 실패 항목을 고쳐 다시 렌더하세요. "
            "(v1.12.0: longform_nosub.mp4 무자막 원본은 무조건 보존 규칙에 따라 저장합니다)")
    # v1.9.3 — 본편에 아웃트로가 붙었으면 무자막 마스터에도 같은 규칙으로 붙인다
    if not _post_fail and post_rep.get("outro") and _ns_state["ok"] and outro_file is not None:
        try:
            append_outro(_ns_state["path"], Path(outro_file), out_dir / "_src", croot=croot)
            log(f"[nosub] 아웃트로 병합 — longform_nosub.mp4 "
                f"({_ns_state['path'].stat().st_size / 1048576:.1f}MB)")
        except Exception as e:  # noqa: BLE001
            log(f"[nosub] ⚠ 아웃트로 병합 오류: {type(e).__name__}: {e}")
    if _post_fail:
        _nsg = None
        try:
            _nsg = (RC.nosub_guard(out_dir) if RC is not None else None)
        except Exception:  # noqa: BLE001
            pass
        if _nsg is not None:
            log(f"[nosub] 검증 — {'OK' if _nsg.get('ok') else 'MISSING ' + str(_nsg.get('reason'))} "
                f"({_nsg.get('size_bytes', 0) / 1048576:.1f}MB)")
        return 2
    # 썸네일 — 전체 길이의 40% 지점 장면 조각에서 가져온다
    acc, pick = 0.0, 0
    for i, d in enumerate(durations):
        acc += d
        if acc >= total * 0.4:
            pick = i
            break
    thumb_src = thumbs[pick] if pick < len(thumbs) else None
    # base_mode 의 장면 썰네일은 자막이 없는 상태라, 최종 영상(자막 포함)에서 뽑는다.
    if base_mode and job.get("subtitle", True):
        thumb_src = None
    if thumb_src and Path(thumb_src).exists():
        shutil.copyfile(thumb_src, out_dir / "thumb.png")
    else:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{total*0.4:.2f}",
                        "-i", str(out_mp4), "-frames:v", "1", str(out_dir / "thumb.png")],
                       capture_output=True)
    # 캐시 정리 — 이번 작업에서 쓴 조각은 반드시 남긴다(조립이 끝난 뒤 실행)
    used_keys = {p.parent.name for p in list(video_parts) + list(nosub_parts)}
    used_keys |= {w.parent.name for w in scene_wavs if w and str(w).startswith(str(croot))}
    prune_cache(croot, int(job.get("cache_max_entries") or CACHE_MAX_ENTRIES),
                int(job.get("cache_max_mb") or CACHE_MAX_MB) * 1024 * 1024, keep=used_keys)
    if RC is not None:
        try:
            _pr = RC.manifest_prune(croot, max_gb=float(job.get("cache_max_gb") or RC.CACHE_LRU_MAX_GB),
                                    free_min_gb=float(job.get("cache_free_min_gb") or RC.CACHE_FREE_MIN_GB),
                                    keep_keys=used_keys)
            log(f"[cache] manifest LRU 정리 — removed={_pr.get('removed')} "
                f"freed={_pr.get('freed_bytes', 0) / 1048576:.1f}MB kept={_pr.get('kept')}")
            RC.manifest_unpin(croot, _pin_id)
        except Exception as _ep:  # noqa: BLE001
            log(f"[cache] ⚠ manifest 정리 오류: {type(_ep).__name__}: {_ep}")
    _ACTIVE_PIN_JOB = None
    if preview:
        (out_dir / "preview.json").write_text(json.dumps(
            {"preview": True, "count": len(scenes), "scenes": preview_scenes}, ensure_ascii=False),
            encoding="utf-8")
    if img_fail["n"]:
        log(f"[longform] ⚠ AI 배경 {img_fail['n']}장을 만들지 못해 그라디언트로 그렸습니다 "
            "(Cloudflare 무료 한도면 내일 09:00 KST 리셋 · 업로드 배경을 쓰면 바로 됩니다)")
    # ── v1.11.0 (2026-12-26) 실제 프레임 번호로 눈검수 시트 자동 추출 ─────────────
    #    blink_qc.jpg(최대 3컷 base|half|closed) · mouth_qc.jpg(4~6컷 base|half|open) ·
    #    qc_grid_1s.jpg(전편 1초 그리드) — 최종 MP4 에서 뽑는다. lipsync_qc.jpg·540p 는 이미 만든 것.
    if not preview and job.get("frame_qc", True) is not False:
        try:
            _fq = build_frame_qc_sheets(job, out_dir, out_mp4, fps,
                                        QCCTX.get("mouth_code") or [], QCCTX.get("blink_code") or [],
                                        frame_counts=frame_counts)   # v2.9.1 — 장면 로컬→전역 프레임 오프셋
            _fq["lipsync_qc"] = (QCCTX.get("lipsync_qc") or {}).get("path") or ""
            _fq["preview540"] = post_rep.get("preview540") or ""
            QCCTX["frame_qc_sheets"] = _fq
            log("[frame-qc] " + " · ".join(
                f"{k}={Path(str(_fq.get(k))).name}" for k in ("blink_qc", "mouth_qc", "qc_grid_1s") if _fq.get(k))
                + f" · tiles={_fq.get('tiles')}")
            try:
                write_qc_reports(out_dir, job, None, post_rep)   # frame_qc_sheets 를 qc_report.json 에 반영
            except Exception:  # noqa: BLE001
                pass
        except Exception as _e_fq:  # noqa: BLE001
            log(f"[frame-qc] ⚠ 눈검수 시트 생성 오류: {type(_e_fq).__name__}: {_e_fq}")
    # ── v1.15.0 (2026-12-29) 확대 크롭 QC 시트(qc_crops=true / --qc-crops) ──
    if not preview and job.get("qc_crops"):
        try:
            _qcc = build_qc_crops(job, out_dir, out_mp4, fps, int(job.get("qc_crops_max") or 12))
            if _qcc:
                QCCTX["qc_crops"] = _qcc
                write_qc_reports(out_dir, job, None, post_rep)
        except Exception as _e_qcc:  # noqa: BLE001
            log(f"[qc-crops] ⚠ 확대 크롭 시트 생성 오류: {type(_e_qcc).__name__}: {_e_qcc}")
    size_mb = out_mp4.stat().st_size / 1048576
    log(f"[done] longform_final.mp4 ({size_mb:.1f}MB, {video_total:.1f}s"
        f"{' + 아웃트로' if (outro_file is not None and not preview) else ''}"
        f", {time.time()-t_start:.0f}s 걸림"
        f"{f' · SFX {len(sfx_items)}' if sfx_items else ''}{' · PREVIEW' if preview else ''})")
    # v1.10.0 (2026-12-24) — 『엑스의 고백』 렌더 완료: 로그 맨 밑에 업로드 필수 체크리스트 배너
    # ── v1.12.0 증분 재렌더 — 변경 씬 목록(changed_scenes.json) + 전/후 비교 시트
    if _only_ids and _hit_ids and not preview:
        try:
            _changed = []
            _acc = 0.0
            for _k, _sc in enumerate(scenes):
                _d = float(durations[_k]) if _k < len(durations) else 0.0
                _cid = str(_sc.get("id") or f"{_k + 1}")
                if _cid in _hit_ids or (_k + 1) in _only_nums:
                    _changed.append({"id": _cid, "t0": round(_acc, 3), "dur": round(_d, 3)})
                _acc += _d
            if RC is not None:
                RC.write_changed_scenes_manifest(out_dir, _changed)
            _old = str(job.get("changed_scenes_old") or "").strip()
            if _old and Path(_old).expanduser().is_file():
                try:
                    import changed_scenes_diff as _CSD  # type: ignore
                    _cs = _CSD.build_sheet(Path(_old).expanduser(), out_mp4, _changed, out_dir)
                    log(f"[changed] 전/후 비교 시트 — changed_scenes_diff.jpg "
                        f"({len(_changed)}컷 · 변화 {_cs.get('changed', 0)}컷)")
                except Exception as _ec:  # noqa: BLE001
                    log(f"[changed] ⚠ 비교 시트 생성 실패: {type(_ec).__name__}: {_ec}")
        except Exception as _ec2:  # noqa: BLE001
            log(f"[changed] ⚠ changed_scenes 기록 실패: {type(_ec2).__name__}: {_ec2}")
    if not preview:
        # ── v1.17.0-track1 A4 — remux_only 가드용 상태 저장(영상·번인 자막 서명 + 장면 길이)
        try:
            _rsig = _remux_signatures(job, W, H, fps)
            _rsig.update({"durations": [round(float(d), 3) for d in durations],
                          "total": round(float(total), 3), "engine": VERSION,
                          "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
            (out_dir / "remux_state.json").write_text(json.dumps(_rsig, ensure_ascii=False, indent=1),
                                                      encoding="utf-8")
        except Exception as _e_rs:  # noqa: BLE001
            log(f"[remux] ⚠ 상태 저장 실패: {type(_e_rs).__name__}: {_e_rs}")
        emit_upload_checklist(job, out_dir)
    return 0


def main() -> int:
    """사용법: render_longform.py job.json [--preset xgoback] [--auto-trim]
                                        [--skip-qc] [--no-preview] [--allow-hangul-numbers]
                                        [--only-scenes S55,S58] [--no-frame-qc]

    기존처럼 `python3 render_longform.py job.json` 한 줄도 그대로 동작한다.
    """
    import argparse
    global _ACTING_CLI_ARGV
    _ACTING_CLI_ARGV = list(sys.argv[1:])
    ap = argparse.ArgumentParser(description="롱폼(16:9) 렌더 엔진 v1.15.0 (산출물 선저장 · postcheck 제어 · 길이검산 SCENE_LEAD · 프리셋 락 · 음성 경계/화자 일관성 · 키 동적 스캔)")
    ap.add_argument("job", help="job.json 경로")
    ap.add_argument("--preset", help="고정 규격 프리셋 (xgoback | xgoback_wattasi)")
    ap.add_argument("--auto-trim", action="store_true",
                    help="장면 오디오 끝 무음을 0.18초만 남기고 자동 트림")
    ap.add_argument("--skip-qc", action="store_true",
                    help="(차단됨) 검수 생략 요청 — 무시되고 precheck/postcheck 를 강제 실행")
    ap.add_argument("--allow-hangul-numbers", action="store_true",
                    help="예외: 화면 자막 한글 숫자 precheck FAIL 무시 (기본은 차단 · v1.9.4)")
    ap.add_argument("--no-preview", action="store_true", help="검수용 540p MP4 생략")
    ap.add_argument("--no-normalize", action="store_true", help="-14.5 LUFS 정규화 생략")
    ap.add_argument("--no-outro", action="store_true", help="엔딩 아웃트로 자동 병합 생략 (v1.9.3)")
    ap.add_argument("--outro", action="store_true", help="엔딩 아웃트로 강제 병합 — 채널 무관 (v1.9.3)")
    # v1.11.0 (2026-12-26) — 원클릭 증분 재렌더: 수정한 컷 ID만 다시 구워 아웃트로·AI BGM 까지 한 번에
    ap.add_argument("--only-scenes", "--rebuild-scenes", "--only-cuts", "--patch-cuts", dest="only_scenes", default="",
                    help="증분 재렌더: 지정한 컷 ID 목록(예: S76 또는 S55,S58 — 쉼표)만 장면 캐시를 "
                         "무시하고 다시 굽는다 · 나머지는 캐시 재사용");
    ap.add_argument("--no-frame-qc", action="store_true",
                    help="눈검수 시트(blink_qc·mouth_qc·qc_grid_1s) 자동 추출 생략 (v1.11.0)")
    # v1.13.0 — 연기 게이트 우회 시도 플래그. 받아만 두고 즉시 exit 2 (우회 불가).
    ap.add_argument("--skip-acting-gate", action="store_true",
                    help="(차단됨 · v1.13.0) TTS 연기 게이트 끄기 시도 — 우회 흔적으로 exit 2")
    ap.add_argument("--no-acting-gate", action="store_true",
                    help="(차단됨 · v1.13.0) TTS 연기 게이트 끄기 시도 — 우회 흔적으로 exit 2")
    # v1.13.3 — TTS 연기 프로브 실행(전량 합성 전 선행 필수). 이 플래그만 주면 프로브만 돌고 렌더하지 않는다.
    ap.add_argument("--tts-probe", nargs="?", const="", default=None, metavar="IDS",
                    help="TTS 연기 프로브 실행 — 2~3컷(예: S03,S19,S20 · 생략 시 서로 다른 감정으로 자동 선택) "
                         "합성→ASR 누수 0 + F0 기준 통과 확인 후 <OUT_DIR>/probe_ok.json 영수증 발급")
    # v1.15.0 (2026-12-29) — 5인 피드백 전체 패치 CLI 옵션
    ap.add_argument("--postcheck-mode", default="", choices=["", "fast", "full", "skip-llm"],
                    help="postcheck 모드: fast(기본·짧은 LLM 타임아웃) | full(긴 타임아웃·재시도) | skip-llm(LLM 생략)")
    ap.add_argument("--llm-timeout-s", default="", help="postcheck LLM 호출 타임아웃(초)")
    ap.add_argument("--strict-preset", action="store_true", help="공식 TTS 프리셋 변조 시 exit 2 (프리셋 하드 락)")
    ap.add_argument("--qc-crops", action="store_true", help="1:1 확대 크롭 QC 시트(qc_crops.jpg) 생성")
    ap.add_argument("--base-video", default="", help="부분 재렌더 기준 영상 경로(전후 비교 시트용으로 기록)")
    # v1.17.0-track1 (2026-12-30) — A3 / A4
    ap.add_argument("--allow-extra-take", action="store_true",
                    help="A3 예외: 치명 FAIL 컷에 한해 컷당 테이크 상한(기본 2)을 넘어 수동으로 재시도 허용")
    ap.add_argument("--remux-only", action="store_true",
                    help="A4: 오디오·메타만 바꾼 재먹싱(-c:v copy). 번인 자막·UI·필터가 바뀐 잡은 exit 2 거보")
    ap.add_argument("--force-asr", action="store_true",
                    help="E2: 동일 오디오(pcm md5 일치)라도 컷별 ASR 누수 게이트를 강제 재검사")
    a = ap.parse_args()

    job_path = Path(a.job).expanduser()
    if not job_path.exists():
        print(f"job.json 이 없습니다: {job_path}", file=sys.stderr)
        return 2
    def _load_job() -> dict:
        j = json.loads(job_path.read_text(encoding="utf-8"))
        if a.preset:
            j["preset"] = a.preset
        if a.auto_trim:
            j["auto_trim"] = True
        if a.skip_qc:
            # 2026-12-13 사용자 지시 — 우회 차단. 이 값은 이제 '강제 검수' 요청으로만 쓰인다.
            j["skip_qc"] = True
        if a.allow_hangul_numbers:
            # v1.9.4 — 화면 자막 한글 숫자 차단의 명시적 예외(기본은 차단)
            j["allow_hangul_numbers"] = True
        if a.no_preview:
            j["preview540"] = False
        if a.no_normalize:
            j["normalize"] = False
        if a.no_outro:
            j["outro"] = False
        if a.outro:
            j["outro"] = True
        if a.only_scenes:
            # v1.11.0 — 증분 재렌더 컷 목록
            j["only_scenes"] = a.only_scenes
        if a.no_frame_qc:
            j["frame_qc"] = False
        if getattr(a, "postcheck_mode", ""):
            j["postcheck_mode"] = a.postcheck_mode
        if getattr(a, "llm_timeout_s", ""):
            j["llm_timeout_s"] = a.llm_timeout_s
        if getattr(a, "strict_preset", False):
            j["strict_preset"] = True
        if getattr(a, "qc_crops", False):
            j["qc_crops"] = True
        if getattr(a, "base_video", ""):
            j["base_video"] = a.base_video
        if getattr(a, "allow_extra_take", False):
            j["allow_extra_take"] = True
        if getattr(a, "remux_only", False):
            j["remux_only"] = True
        if getattr(a, "force_asr", False):
            j["force_asr"] = True
        return j

    job = _load_job()
    out = Path(os.environ.get("OUT_DIR") or (HERE / "out")).expanduser()
    if a.tts_probe is not None:
        # v1.13.3 — 프로브 모드: 프로브만 돌려 영수증을 남기고 렌더하지 않는다(0=통과, 2=불합격)
        _ids = [x.strip() for x in str(a.tts_probe).replace(" ", ",").split(",") if x.strip()]
        return run_acting_probe(job, out, cut_ids=_ids or None)
    rc = render(job, out)
    # v1.9.6 — h264_mediacodec 런타임 실패면 libx264 로 1회 자동 재시도(장면 캐시는 재사용돼 빠르다)
    global _HW_RUNTIME_FAIL
    if rc not in (0, 2) and ENCODE_SPEED == "hw" and not _HW_RUNTIME_FAIL and hw_encoder_ok():
        _HW_RUNTIME_FAIL = True
        log("[enc] ⚠ h264_mediacodec 런타임 실패 → libx264 로 1회 자동 재시도합니다")
        rc = render(_load_job(), out)
    return rc


if __name__ == "__main__":
    sys.exit(main())
