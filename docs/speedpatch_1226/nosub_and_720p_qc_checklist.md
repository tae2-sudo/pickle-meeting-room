# 『엑스의 고백』 롱폼 렌더 최종 검수 체크리스트
**파일:** `nosub_and_720p_qc_checklist.md`  
**대상:** `longform_nosub.mp4` 보존 · 540p 검수본 통합 · 720p 최종 승인  
**원칙:** 무자막 원본 `longform_nosub.mp4` 전 편 무조건 보존(태쁘님 최종 결정). 모든 렌더에서 완성본 `longform_final.mp4`와 함께 저장.

---

## 1. 흐름 요약 (540p 검수 → 720p 최종 승인 → 업로드)

- [ ] 렌더 → precheck → 장면 렌더 → 오디오/BGM 믹스 → 본편 합성
- [ ] -14.5 LUFS 정규화 (TP -2.0 dBTP, `TP ≤ -1.0 dBTP` 유지)
- [ ] postcheck: 핵심 숫자 검증 · Gemini 2차 청취 · 시각 결함 스크리닝 · tail_noise 게이트
- [ ] 아웃트로 병합 (8초 고정 세그먼트 동일 병합·정규화)
- [ ] **540p 검수본 단일 통합** → `longform_final_preview540.mp4` (960x540 lanczos, 48kHz 스테레오, AAC 96k, 별칭 `longform_qc_540p.mp4`)
- [ ] `longform_nosub.mp4` 저장 (완성본과 동일 오디오, `-c:v copy` 결합, 저장 실패 시 경고, 파일 삭제 금지)
- [ ] 썸네일/눈검수 시트 작성
- [ ] 720p 최종 승인 → 업로드
- [ ] `early visual gate`(대표 6~8씬)는 540p 앞단에서 한 번만 실행(중복 인코딩 제거). 480p 신설 안 함.
- [ ] 540p 검수본으로 확인 → 수정 있으면 `--only-scenes S76` 증분 재렌더 → PASS 후 720p 최종본 승인·업로드
- [ ] 태쁘님 전달 시 540p 검수본은 "검수용 저용량(업로드는 원본 화질)"으로 안내

---

## 2. `longform_nosub.mp4` 보존 체크리스트

- [ ] 저장 위치: 모든 렌더 산출물 폴더 내 완성본 `longform_final.mp4`와 동일 경로에 저장
- [ ] 무자막 원본 전 편 무조건 보존 (자막 번인만 제외한 영상)
- [ ] 프레임 수·길이·컷·립싱크·UI·오디오가 완성본과 동일함을 확인
- [ ] `-c:v copy`로 완성본과 동일한 최종 오디오를 동시 결합 (오디오·BGM·음량 후처리 분리 유지)
- [ ] 아웃트로(8초 고정 세그먼트)도 동일하게 병합·정규화 적용
- [ ] 저장 실패 시 경고 발생 및 재저장 절차 진행
- [ ] 파일 삭제 금지 (어떤 단계에서도 `longform_nosub.mp4` 삭제 금지)
- [ ] 검증 명령 예시(`ffprobe`)로 존재·크기·길이·오디오 트랙 확인
  ```bash
  ffprobe -v error -show_entries format=duration,size,bit_rate \
          -show_entries stream=codec_type,codec_name,sample_rate,channels \
          -of default=noprint_wrappers=1 longform_nosub.mp4
  ```
- [ ] 완성본 대비 길이 오차 ±0.1초 이내 확인

---

## 3. 540p 검수본 체크리스트

- [ ] 단일 통합본 생성: `longform_final_preview540.mp4` (별칭 `longform_qc_540p.mp4`)
- [ ] 해상도/스케일: 960x540 lanczos
- [ ] 오디오: 48kHz 스테레오, AAC 96k
- [ ] 저용량 검수본임을 확인 (태쁘님 전달 시 "검수용 저용량, 업로드는 원본 화질" 안내)
- [ ] `early visual gate`(대표 6~8씬)를 540p 앞단에서 한 번만 실행 (중복 인코딩 없음)
- [ ] 480p 신설 안 함
- [ ] postcheck 핵심 숫자 검증 통과
- [ ] Gemini 2차 청취 통과
- [ ] 시각 결함 스크리닝 통과
- [ ] tail_noise 게이트 이상 없음
- [ ] 540p 검수본으로 확인 후 수정 필요 시 `--only-scenes S76` 증분 재렌더 진행
- [ ] 증분 재렌더 PASS 후 720p 최종본 승인·업로드 진행

---

## 4. 720p 최종 검수 체크리스트 (사람이 보는 항목)

### 4.1 눈/입 패치 (전편 1초 그리드 기준)
- [ ] 대표 프레임 시트가 아니라 전편 1초 그리드(`qc_grid_1s.jpg`)로 확인
- [ ] 같은 손·팔 결함 없음
- [ ] 입 패치 결함 없음 (얼굴 이탈·사각형 테두리·반창고)
- [ ] 눈 깜빡임 상태 확인 (base|half|closed)
- [ ] `blink_qc.jpg` 확인
- [ ] `mouth_qc.jpg` 확인
- [ ] `lipsync_qc.jpg` 확인

### 4.2 썸네일
- [ ] 썸네일 모자 상단 여백 **≥ 30px** (썸네일 이미지 상단 기준)

### 4.3 구독 배지
- [ ] 구독 배지 손끝 정렬 확인

### 4.4 음량
- [ ] -14.5 LUFS 실측 확인
- [ ] TP -2.0 dBTP 실측 확인 (허용: -1.0 dBTP 이하)
- [ ] tail_noise 이상 없음

### 4.5 CC(자막)
- [ ] 화면 자막 표기 규칙 확인 (`check_display_tts_glyph.py` PASS)
- [ ] display vs tts_text 규칙 준수 확인
- [ ] 1줄 순차 자막 유지 (2줄 스택 금지)
- [ ] 숫자 강조 색상 `#FFD400` 적용 확인

### 4.6 무자막 원본 파일
- [ ] `longform_nosub.mp4` 존재 확인
- [ ] 크기·길이 확인 (완성본과 ±0.1초 이내)
- [ ] 오디오 트랙 존재 확인

### 4.7 씬 변경 비교
- [ ] 씬 변경 시 `changed_scenes_diff.py` 전/후 비교 시트 확인

---

## 5. 변경 씬(`changed_scenes`) 증분 재렌더 후 확인

- [ ] 수정 대상 씬에 대해 `--only-scenes S76` 증분 재렌더 실행
- [ ] 증분 재렌더 결과 반영 후 540p 검수본 재확인
- [ ] postcheck 재수행: 핵심 숫자 검증 · Gemini 2차 청취 · 시각 결함 스크리닝 · tail_noise 게이트
- [ ] 음량 정규화(-14.5 LUFS / TP -2.0 dBTP, `TP ≤ -1.0 dBTP`) 재검증
- [ ] `longform_nosub.mp4` 재저장 및 보존 상태 확인 (삭제 금지, 저장 실패 시 경고)
- [ ] 720p 최종본 재생성 및 최종 검수 항목 재통과 확인
- [ ] PASS 후 720p 최종본 승인·업로드 진행

---

## 6. 실패 시 조치 (postcheck FAIL · tail_noise · 글리프)

- [ ] postcheck FAIL 시 해당 실패 항목 분류 (핵심 숫자 검증 / Gemini 2차 청취 / 시각 결함 스크리닝 / tail_noise)
- [ ] tail_noise 이상 시 게이트 기준 재확인 및 오디오/BGM 믹스·정규화 재점검
- [ ] 글리프/자막 표기 문제 시 `check_display_tts_glyph.py` 재실행 및 display vs tts_text 규칙 재검토
- [ ] 1줄 순차 자막(2줄 스택 금지) 및 숫자 강조 `#FFD400` 규칙 위반 여부 재확인
- [ ] 시각 결함(눈/입 패치, 손·팔 결함, 얼굴 이탈, 사각형 테두리, 반창고, 눈 깜빡임) 발견 시 `--only-scenes` 증분 재렌더로 대상 씬 수정
- [ ] 음량/TP 기준 위반 시 -14.5 LUFS / TP -2.0 dBTP, `TP ≤ -1.0 dBTP` 재정규화
- [ ] `longform_nosub.mp4` 저장 실패 시 경고 확인 및 재저장 (파일 삭제 금지)
- [ ] 540p 검수본으로 재확인 후 PASS 시 720p 최종 승인·업로드 진행
- [ ] 오류 안전장치 5종(핵심 숫자 검증 · Gemini 2차 청취 · 시각 결함 스크리닝 · tail_noise · 최종 눈검수 시트) 모두 재점검
- [ ] `resampler=soxr` 금지, `-aac_coder fast` 고정 준수 재확인

---

**검수 완료 서명:** __________________  **일자:** __________  
**태쁘님 최종 확인:** □ 승인  □ 보류  □ 재작업
