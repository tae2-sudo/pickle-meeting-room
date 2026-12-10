# 『엑스의 고백』 롱폼 표준 제작 가이드 v2.0.0

> 2026-12-10 태쁘님 지시("누구나 이렇게 만들 수 있게 가이드 정리해서 배포")로 정리한 정본.
> 이 문서 하나만 따라가면 누가 만들어도 2편(EP02)과 같은 결과가 나온다.

## 0. 한 장 요약

- **환경**: 태블릿(Termux) `~/tablet-render/engine/`에서만 렌더한다. PC·서버에서 `ffmpeg` 직접 인코딩 금지.
- **규격**: 16:9 · 720p · 20fps · 6분대 · 한 줄 밑줄(`underline`) 자막 · 주인공 이름 `이나락`.
- **정본은 파일이다**: 템플릿 `templates/xgoback_job_template.json`과 검사기 `longform_qc.py` v2.0.0. 기억·구두 지침보다 파일이 우선한다.
- **통과 조건**: `precheck` + `postcheck` 둘 다 PASS. FAIL이면 렌더도, 업로드도 없다.
- **공개 전**: 검수용 저용량 MP4(960×540·48kHz)로 태쁘님 확인 → 썸네일 2종 A/B → 업로드.

### 새 편 시작 → 공개까지 8단계

1. 템플릿 복사 → `title`·`scenes`·`audio`만 채운다 (최상위 `characters`는 `{}` 그대로)
2. 장면 이미지·컷 오디오 준비 (피부 순백 `#FFFFFF`, 오디오는 말끝 0.18초 트림)
3. `longform_qc.py precheck --job <job.json>` → FAIL 0 확인
4. 렌더 (태블릿 렌더 서버 `POST /render-longform` 또는 엔진 직접 실행)
5. `longform_qc.py postcheck --mp4 <mp4> --job <job.json>` → PASS 확인
6. 검수용 저용량 MP4(960×540) 제작 → 태쁘님 확인 ("검수용 저용량(업로드는 원본 화질)")
7. 오열 썸네일 2종(1280×720) → 스튜디오 "테스트 및 비교" 등록, 업로드 시 AI 사용 고지 '예'·태그 500자
8. 공개 후 고정 댓글 → 노션 `🎬 쇼츠 에피소드` 등록 → 회의실 공지

---

## 1. 고정 템플릿

- 경로: `~/tablet-render/engine/templates/xgoback_job_template.json` (2,390 B · md5 `c6ae6c006b3fe2e2e54a23c5d9a692a9`)
- 기준: 2편 `~/ep02/job_ep02e.json` (59컷, 359.76초)
- 쓰는 법: 복사한 뒤 **`title` · `scenes` · `audio`만** 채운다. 나머지 키는 손대지 않는다.

| 키 | 고정값 | 의미 |
|---|---|---|
| `resolution` | `720p` | 1280×720 |
| `fps` | `20` | 20fps |
| `channel` | `"kr"` | 채널 구분 |
| `voice` | `"ko-KR-Chirp3-HD-Algenib"` | 나레이터 음성(슬픔 묻은 중저음) |
| `speed` | `1.1` | TTS 속도 |
| `sub_style` | `"underline"` | 한 줄 밑줄 자막 — **없거나 다르면 precheck FAIL** |
| `subtitle` | `true` | 자막 켜기 |
| `font` | `"Pretendard-Bold.otf"` | 자막 폰트 |
| `sub_scale` | `1.19` | 자막 크기 |
| `highlight_numbers` | `true` | 숫자 자동 강조 |
| `speaker_color` | `"#8A3E4A"` | 화자 칩 색(버건디) |
| `number_color` | `"#FFD400"` | 숫자 색(노랑) |
| `bgm` | `{ "volume": 0.1, "duck": false }` | BGM 낮게, 덕킹 끔(전환 펌핑 '띠익' 방지) |
| `end_tail_s` | `2.0` | 엔딩 여운 2초 |
| `scene_gap` | `0.45` | 장면 간격 — 엔진 상수 `SCENE_TAIL`과 같아야 검산식이 맞는다 |
| `notice` | `"실제 사례와 통계를 바탕으로 재구성한 창작물"` | 고지 문구 |
| `tts` | `true` | 새 편(대본→TTS) 기준. `audio` 배열을 주면 엔진이 TTS를 건너뛴다 |
| `auto_tts_numbers` | `true` | 숫자 자동 한글 변환 |
| `characters` | `{}` | **반드시 객체** (아래 ⚠️) |
| `scenes[].char` | `"none"` | 통째 컷 |

### ⚠️ `characters`에 리스트를 넣으면 렌더가 죽는다

- 증상: `render_longform.py` 2048줄 `job.get("characters").items()`에서 `AttributeError`.
- 원인: 최상위 `characters`는 `{id: {spec}}` **딕셔너리**를 전제로 `.items()`를 호출한다. 3편 때 "리스트 `[{"id":"none"}]`를 명시하라"던 지침이 이 오류의 원인이었다.
- 처방: 템플릿의 `"characters": {}`를 그대로 둔다. 통째 컷은 `scenes[].char: "none"` 하나로 충분하다.
- 이 항목은 v2.0.0에서 **기존 지침을 뒤집은 정정 사항**이다. 노션 `02`의 ③번 항목도 같이 고쳤다.

---

## 2. 강제 검사기 `longform_qc.py` v2.0.0

- 위치: `~/tablet-render/engine/longform_qc.py` (130,850 B · 2,785줄 · md5 `0a21b6e8b03acd720a565fc7925776be`)
- v1.0.0 백업: `longform_qc.py.bak-v100-20261210` (md5 `e71a7e9f6369fd58cc7cc0fa0a0ed0a0`)
- 2026-12-10 태블릿 반영 완료. 반영은 `start-render.sh sync` 없이 파일별 수동 교체(`.new` 업로드 → md5·문법 검사 → `mv`).

### 명령어

```bash
cd ~/tablet-render/engine

# 렌더 전 (이미지·오디오 모두 검사) — 필수
python3 longform_qc.py precheck --job ~/ep05/job_ep05.json

# 대본만 빠르게
python3 longform_qc.py precheck --job job.json --no-images --no-audio

# 총 길이 검산까지 (렌더 후 job과 MP4를 함께)
python3 longform_qc.py precheck --job job.json --mp4 out/longform_final.mp4

# 렌더 후 (역전사 검수 + 규칙 재확인) — 필수
python3 longform_qc.py postcheck --mp4 out/longform_final.mp4 --job job.json

# 회귀 테스트(40여 항목)
python3 longform_qc.py selftest
```

- 종료 코드: `0` PASS · `1` WARN · `2` FAIL · `3` 실행 오류
- 리포트 JSON에 `rules_v2: {sub_style, name_fixed, audio_trim, color_skin, cache_freshness}`가 기록된다.

### 5대 강제 규칙

| # | 규칙 | 검사 함수 | FAIL 조건 | 왜 |
|---|---|---|---|---|
| 1 | 자막양식 `underline` 고정 | `check_sub_style` | 최상위 `sub_style`이 없거나 `"underline"`이 아님 | 2편 확정 양식(한 줄 밑줄)이 아닌 편이 섞임. `highlight_numbers`≠true·`speaker_color`≠`#8A3E4A`는 WARN |
| 2 | 주인공 이름 `이나락` 고정 | `check_name_fixed` | `title·notice·text·tts_text·say·narration·speaker·voice·tts_style·prompt` 문자열에 `김민우`·`민우`(앞뒤가 한글이 아닐 때)·`민우 씨` | 옛 이름이 대본·TTS에 남아 화면과 음성이 어긋남. `이나락`이 하나도 없으면 info만 |
| 3 | 컷 간 억지 무음 패딩 금지 | `check_audio_trim` | ① 오디오 끝 무음 > **0.32초**(목표 0.18초, `silencedetect -40dB:0.05`) ② 오디오 길이 = 컷 `seconds` ±0.03초(패딩본) ③ `Σ오디오 + 0.45×장면수 + end_tail`과 MP4 실측이 ±0.6초 이상 어긋남 | 무음 패딩으로 길이를 맞추면 호흡이 늘어지고 검산이 깨짐 |
| 4 | 풀컬러 배경 + 순백(`#FFFFFF`) 피부 | `check_color_skin` | ① 프롬프트·스타일 문자열에 `grayscale`·`black and white`·`monochrome`·`muted accent color`·`흑백` 등 ② 장면 이미지 평균 채도(HSV S) < 0.06(흑백 컷) ③ 편 전체 순백 비율 중간값 < 0.05%(순백 피부 컷이 아예 없음) | 3편이 컬러 피부·흑백 배경으로 나와 질책받은 뒤 절대 준수 가이드가 됨 |
| 5 | 이미지 교체 시 캐시 무효화 | `check_cache_freshness` | `cache_dir`의 장면 클립 mtime보다 장면 이미지 mtime이 1초 이상 최신 | 같은 경로 이미지를 바꿔도 옛 클립이 재사용돼 수정이 반영되지 않음 |

- 규칙 4의 임계값은 실제 편으로 보정했다: 2편 57컷 순백 비율 중간값 1.03%(최소 0.08%) · 3편 배경 21장 최대 0.02% · 5편 59컷 7.5%.
- 규칙 4의 픽셀 판정은 얼굴 검출이 아니라 채도·순백 통계다. 그래서 편 단위로 판정하고 컷 단위는 WARN(`white_low`)만 남긴다. 순백 벽·종이가 많은 편은 순백 피부가 없어도 통과할 수 있다.

---

## 3. 이미지 캐시 무효화 (규칙 5의 엔진 쪽 조치)

- 원인: 장면 캐시 키가 `"image": _spec_hash(str(sc["image"]))` — 이미지 **경로 문자열** 해시. 같은 경로의 파일 내용만 바꾸면 옛 클립이 그대로 재사용된다.
- 조치: `_img_fp()`(크기·mtime·앞 64KB sha1)를 추가하고, 캐시 조회 직후 지문이 다르면 그 장면 캐시를 버린다. `cache_put` meta에 `imgfp`를 기록한다. 패치 이전 캐시에는 `imgfp`가 없어서 **이미지 mtime > 클립 mtime + 1초**일 때만 무효화한다. `CACHE_VERSION`은 올리지 않아 기존 캐시는 그대로 쓴다.
- 패치된 엔진: `render_longform.py` 128,419 B · md5 `558cfc3c9b7d7e4aad46686176ea4cbf` · 백업 `render_longform.py.bak-imgfp-20261210-2242`(md5 `5e21d69861856704631c618ef619fb18`)
- 실증(1장면 시험 job `~/qc_v2_test`):
  1. 1차 렌더 → `[cache] scene 1/1 저장`
  2. 이미지 교체 후 → `[cache] scene 1 이미지 변경 감지 → 캐시 무효화(다시 그립니다)` + 다시 렌더
  3. 같은 이미지로 재렌더 → `[cache] scene 1/1 영상 재사용`
- ⚠️ `render_longform.py`는 GitHub 배포로 덮어써질 수 있다. 덮어써졌으면 `patch_render_cache_imgfp.py`를 다시 실행한다(이미 패치돼 있으면 `already patched`).

```bash
cd ~/tablet-render/engine
python3 patch_render_cache_imgfp.py      # 덮어써진 뒤 한 번
```

- 되돌리기: `cp longform_qc.py.bak-v100-20261210 longform_qc.py` · `cp render_longform.py.bak-imgfp-20261210-2242 render_longform.py`

---

## 4. 효과음·오디오

| 항목 | 기준 |
|---|---|
| 효과음 종류 | 과한 사이렌·알림음 배제. 핵심 긴장 효과음(심장박동 등)만 |
| 효과음 볼륨·횟수 | 0.08~0.10 · 1회 (`loop: false`) |
| 믹스 | 48kHz 스테레오 |
| 라우드니스 | −14.5 LUFS (`aresample=48000:resampler=soxr` + `aformat=channel_layouts=stereo` + `loudnorm=I=-14.5:TP=-1.5:LRA=11` + `alimiter`) |
| 컷 오디오 | 말끝 0.18초만 남긴 트림본. 무음 패딩 WAV 금지 |
| BGM | `bgm {volume 0.1, duck false}` |

### 금지 목록 (5편에서 13건 → 5건으로 줄인 실례)

- 삐뽀삐뽀: `alarm_3am` · `liquidation_alert`
- 알림음: `bank_notify`(S03·S29·S34·S57) · `kakao_msg`(S07·S36)
- 유지: `heartbeat_tense` 5건 — S24·S32·S41 0.08 볼륨

---

## 5. 썸네일 · 검수 · 업로드

1. **썸네일 2종**: 오열 썸네일 2안(1280×720)을 만든다. 2편(치킨집) 레이아웃·폰트·색감을 그대로 따르고 새 스타일을 만들지 않는다.
2. **A/B 등록**: 유튜브 스튜디오의 **"테스트 및 비교"**에 2개를 동시에 등록한다. 맞춤 썸네일은 API가 지원하지 않아 스튜디오에서 직접 한다.
3. **검수본**: 완성본 전체를 960×540 · 48kHz 스테레오 저용량 MP4로 만들어 태쁘님께 먼저 보여준다(예: 5편 202.4초·8.4MB). 알릴 때는 "검수용 저용량(업로드는 원본 화질)" 한 줄만. **확인 전 업로드 금지.**
4. **업로드**: AI 사용 고지 '예'. 태그는 500자 한도를 꽉 채운다 — `init-upload`의 태그는 스튜디오 폼에 반영되지 않으니 스튜디오에서 직접 입력하고 확인한다.
5. **공개 후**: 고정 댓글을 달고, 노션 단일 DB `🎬 쇼츠 에피소드`에 한 행 등록, 회의실에 공지.

---

## 6. 자주 나는 실패 5가지

| 증상 | 원인 | 처방 |
|---|---|---|
| 렌더가 `AttributeError`로 즉사 | 최상위 `characters`를 리스트로 씀 | `"characters": {}`로 되돌리고 `scenes[].char: "none"`만 쓴다 |
| postcheck 길이 검산 불일치 | 무음 패딩본 또는 컷 길이 불일치 | 오디오를 말끝 0.18초 트림으로 다시 뽑고 `Σ오디오 + 0.45×장면수 + 2.0`을 맞춘다 |
| precheck 규칙 2 FAIL | 대본·TTS에 `김민우`·`민우` 잔존 | job 전체 검색 후 `이나락`으로 교체, TTS 재합성 |
| 흑백 컷·살색 피부 FAIL | 프롬프트에 `grayscale`·`muted accent` 또는 살색 워잭 | 프롬프트에서 흑백 문구 삭제, 피부는 순백 `#FFFFFF` |
| 이미지를 바꿨는데 화면이 그대로 | 패치 안 된 엔진이 덮어써짐 | `python3 patch_render_cache_imgfp.py` 실행 후 재렌더 |

---

## 7. 파일·경로 색인

| 파일 | 크기 | md5 | 역할 |
|---|---|---|---|
| `~/tablet-render/engine/templates/xgoback_job_template.json` | 2,390 B | `c6ae6c006b3fe2e2e54a23c5d9a692a9` | 2편 기준 고정 템플릿 |
| `~/tablet-render/engine/longform_qc.py` | 130,850 B | `0a21b6e8b03acd720a565fc7925776be` | 강제 검사기 v2.0.0 |
| `~/tablet-render/engine/longform_qc.py.bak-v100-20261210` | — | `e71a7e9f6369fd58cc7cc0fa0a0ed0a0` | v1.0.0 백업(되돌리기용) |
| `~/tablet-render/engine/render_longform.py` | 128,419 B | `558cfc3c9b7d7e4aad46686176ea4cbf` | 렌더 엔진(이미지 지문 패치 적용) |
| `~/tablet-render/engine/render_longform.py.bak-imgfp-20261210-2242` | — | `5e21d69861856704631c618ef619fb18` | 패치 전 엔진 백업 |
| `~/tablet-render/engine/patch_render_cache_imgfp.py` | 4,318 B | `8e2679f6921ee9cadf876a878c086cd8` | 캐시 무효화 패치 스크립트(재적용용) |
| `work-qc/QC_V2_SUMMARY.md` | — | — | v2.0.0 제작·검증 기록(상세) |

---

## 8. 검증 기록 (2026-12-10 · 배포 시 재확인)

- `selftest` (태블릿) — **✅ PASS**. 기존 40여 항목 + v2 회귀 11항목(규칙별 결함 주입) 전부 통과.
- `precheck ~/ep05/job_ep05.json` — **✅ PASS**. 장면 62개 · 오류 0 · 경고 0 · `rules_v2` 5규칙 전부 PASS · 오디오 62개 170.01초 → 검산 199.91초 · 순백 비율 중간값 8.94% · 캐시 클립 62개 최신.
- `precheck ~/ep02/job_ep02e.json` — FAIL 1건(`sub_style` 없음 — 2편은 박스 자막 시절). 그 외 오디오 트림 PASS(331.21 + 26.55 + 2.0 = 359.76초), 흑백 0컷, 순백 중간값 1.09%.
- 템플릿 `precheck --no-images --no-audio` — WARN 2건(빈 `title`·장면 1개 = 템플릿이라 정상), 규칙 위반 0.

---

## 9. 회의실 공지문 (복붙용)

@전체 [태쁘님 확정 · 『엑스의 고백』 롱폼 v2.0.0 표준]

이제 누가 만들어도 2편과 똑같이 나옵니다. 아래 6줄만 지키면 됩니다.

1. 시작은 템플릿 복사 — `templates/xgoback_job_template.json`에서 `title`·`scenes`·`audio`만 채웁니다. 최상위 `characters`는 `{}` 그대로(리스트 넣으면 렌더 즉사).
2. 렌더 전 `python3 longform_qc.py precheck --job <job.json>` — FAIL 0이어야 렌더.
3. 렌더 후 `python3 longform_qc.py postcheck --mp4 <mp4> --job <job.json>` — PASS여야 완성본.
4. 5대 규칙: underline 자막 · 주인공 `이나락` · 무음 패딩 금지(말끝 0.18초) · 흑백/살색 금지(피부 순백 #FFFFFF) · 이미지 바꾸면 캐시 무효화.
5. `render_longform.py`가 GitHub 배포로 덮어써지면 `python3 patch_render_cache_imgfp.py` 한 번 실행.
6. 업로드 전 960×540 저용량 MP4로 태쁘님 확인 → 썸네일 2종 "테스트 및 비교" → AI 고지 '예' → 태그 500자 → 공개 후 고정댓글·노션 등록.

정본 문서: 노션 `02` 마스터 지침서 「엑스의 고백 롱폼 표준 가이드 v2.0.0」 / 상세 기록 `work-qc/QC_V2_SUMMARY.md`
