# longform_qc v2.0.0 · 「엑스의 고백」 2편 기준 고정 템플릿 (2026-12-10)

이레이님 지시·태쁘님 승인으로 롱폼 강제 검사기 `longform_qc.py` 를 v1.0.0 → **v2.0.0** 으로 올리고,
2편(`~/ep02/job_ep02e.json`) 기준 고정 템플릿을 만들었다. 5개 규칙은 `precheck` 에서 **FAIL** 로 막고,
`postcheck`(완성 MP4 검수)에서도 같은 규칙을 다시 확인한다.

## 1. 반영 파일 (태블릿 `~/tablet-render/engine/`)

| 파일 | 크기 | md5 | 비고 |
|---|---|---|---|
| `longform_qc.py` | 129,749 B · 2,785줄 | `0a21b6e8b03acd720a565fc7925776be` | v2.0.0 (v1.0.0 은 `longform_qc.py.bak-v100-20261210`, md5 `e71a7e9f6369fd58cc7cc0fa0a0ed0a0`) |
| `templates/xgoback_job_template.json` | 2,390 B | `c6ae6c006b3fe2e2e54a23c5d9a692a9` | 2편 기준 고정 템플릿 |
| `render_longform.py` | 128,419 B | `558cfc3c9b7d7e4aad46686176ea4cbf` | 규칙 5 캐시 무효화 패치 3곳 (백업 `render_longform.py.bak-imgfp-20261210-2242`, md5 `5e21d69861856704631c618ef619fb18`) |

배포는 `start-render.sh sync` 없이 **파일별 수동 교체**(`.new` 로 올려 md5·문법 검사 후 `mv`)로 했다.

## 2. 강제 규칙 5개 (코드 위치 · 판정 기준)

| # | 규칙 | 검사 함수 | FAIL 조건 |
|---|---|---|---|
| 1 | 자막양식 `underline` 고정 | `check_sub_style` | job 최상위 `sub_style` 이 없거나 `"underline"` 이 아님. (`highlight_numbers`≠true, `speaker_color`≠`#8A3E4A` 는 WARN) |
| 2 | 주인공 이름 `이나락` 고정 | `check_name_fixed` | `title·notice·text·tts_text·say·narration·speaker·voice·tts_style·prompt` 등 문자열에 `김민우`·`민우`(앞뒤 한글 아닐 때)·`민우 씨` 발견. `이나락` 이 없으면 info 만 |
| 3 | 컷 간 억지 무음 패딩 금지 | `check_audio_trim` | ① 오디오 끝 무음 > **0.32초**(목표 0.18초, `silencedetect -40dB:0.05`) ② 오디오 길이 = 컷(`seconds`) 길이 ±0.03초(패딩본) ③ 총 길이 검산 `Σ오디오 + 0.45×장면수 + end_tail` 과 MP4 실측이 ±0.6초 이상 어긋남 |
| 4 | 풀컬러 배경 + 순백(`#FFFFFF`) 피부 | `check_color_skin` | ① 프롬프트·스타일 문자열에 `grayscale`·`black and white`·`monochrome`·`muted accent color`·`흑백` 등 ② 장면 이미지 평균 채도(HSV S) < 0.06 → 흑백 컷 ③ 편 전체 순백 비율 중간값 < 0.05%(순백 피부 컷이 아예 없음) |
| 5 | 이미지 교체 시 캐시 무효화 | `check_cache_freshness` | `cache_dir` 의 장면 클립 mtime 보다 장면 이미지 mtime 이 1초 이상 최신 (대응 클립이 없으면 캐시 전체 최신 mtime 과 비교) |

규칙 4·5의 임계값은 실제 편으로 보정했다(작게 줄인 표본 192×108, RGB 근사):
2편 57컷 순백 비율 중간값 1.03%(최소 0.08%) · 3편 배경 21장 최대 0.02% · 5편 59컷 7.5%. 그래서 "편 전체에 순백이 사실상 없다"를 FAIL 로 두었다.

## 3. 사용법

```bash
cd ~/tablet-render/engine
python3 longform_qc.py precheck --job ~/ep05/job_ep05.json                 # 기본: 이미지·오디오 모두 검사
python3 longform_qc.py precheck --job job.json --no-images --no-audio      # 대본만 빠르게
python3 longform_qc.py precheck --job job.json --mp4 out/longform_final.mp4  # 총 길이 검산까지
python3 longform_qc.py postcheck --mp4 out/longform_final.mp4 --job job.json # 역전사 검수 + 규칙 재확인
python3 longform_qc.py selftest                                            # 회귀 40여 항목
```
종료 코드: 0 PASS · 1 WARN · 2 FAIL · 3 실행 오류. 리포트 JSON 에 `rules_v2: {sub_style, name_fixed, audio_trim, color_skin, cache_freshness}` 가 들어간다.

## 4. 2편 기준 고정 템플릿

`templates/xgoback_job_template.json` 을 복사해 `title`·`scenes`·`audio` 만 채운다.
고정값: `resolution 720p`, `fps 20`, `sub_style underline`, `font Pretendard-Bold.otf`, `sub_scale 1.19`,
`highlight_numbers true`, `speaker_color #8A3E4A`, `number_color #FFD400`, `bgm {volume 0.1, duck false}`,
`end_tail_s 2.0`, `scene_gap 0.45`, `notice "실제 사례와 통계를 바탕으로 재구성한 창작물"`, 모든 컷 `char:"none"`.

- `characters` 는 **반드시 객체(`{}`)**. 리스트 `[{"id":"none"}]` 를 넣으면 `render_longform.py` 2048줄 `job.get("characters").items()` 에서 `AttributeError` 로 렌더가 죽는다(시험 중 확인). 통째 컷은 `scenes[].char:"none"` 만으로 충분하다.
- `scene_gap` 0.45 는 엔진 `SCENE_TAIL` 과 같아야 검산식이 맞는다.
- `tts:true` 는 새 편(대본→TTS) 기준. `audio` 배열을 주면 엔진이 TTS 를 건너뛴다.

## 5. 규칙 5 렌더 엔진 패치 (원인과 조치)

- 원인: 장면 캐시 키가 `"image": _spec_hash(str(sc["image"]))` — 이미지 **경로 문자열** 해시라, 같은 경로의 이미지 파일만 바꾸면 옛 클립이 그대로 재사용됐다.
- 조치: `_img_fp()`(크기·mtime·앞 64KB sha1)를 추가하고, 캐시 조회 직후 지문이 다르면 그 장면 캐시를 버린다. `cache_put` meta 에 `imgfp` 를 기록한다. 패치 이전 캐시는 `imgfp` 가 없으므로 **이미지 mtime > 클립 mtime + 1초** 일 때만 무효화한다. `CACHE_VERSION` 은 올리지 않아 기존 캐시는 그대로 쓰인다.
- 실증(1장면 시험 job, `~/qc_v2_test`):
  1차 렌더 → `[cache] scene 1/1 저장`
  이미지 교체 후 → `[cache] scene 1 이미지 변경 감지 → 캐시 무효화(다시 그립니다)` + 다시 렌더
  같은 이미지로 재렌더 → `[cache] scene 1/1 영상 재사용` (1/1)

## 6. 검증 결과

- `selftest` (태블릿): **✅ PASS** — 기존 40여 항목 + v2 회귀 11항목(규칙별 결함 주입: sub_style 없음/box, 김민우, 화자 민우, 흑백 문구, 회색·살색·순백 이미지, 0.18초 트림 vs 1.2초 패딩 WAV, 캐시 최신/오래됨) 전부 통과.
- `precheck ~/ep02/job_ep02e.json` (읽기 전용): **FAIL 1건** — `sub_style` 없음(2편은 박스 자막 시절이라 신규 규칙에 걸림). 오디오 트림 PASS(오디오 59개 331.21초 + 0.45×59 + 2.0 = 359.76초), 이미지 59컷 흑백 0, 순백 비율 중간값 1.09%, 순백 미확인 3컷(S40·S55·S56)은 WARN.
- `precheck ~/ep05/job_ep05.json` (읽기 전용, 5편 재렌더 작업 보호): **✅ PASS** — 5규칙 전부 PASS(오디오 62개 170.01초 → 검산 199.91초, 캐시 클립 62개 최신, 순백 중간값 8.94%). 같은 편 `job_ep05_sfx.json`(22:30 개정본)도 **✅ PASS**.
- `postcheck` 규칙 재확인(ASR 은 mock 으로 대체): sub_style 삭제 + `김민우` 주입 → `verdict FAIL`, `rules_v2 {sub_style:FAIL, name_fixed:FAIL, audio_trim:PASS, color_skin:SKIP, cache_freshness:PASS}`, failures 에 `[규칙] …` 2건. 통합 정상 동작.
- 템플릿: JSON 파싱 OK, `precheck --no-images --no-audio` → WARN 2건(빈 title·장면 1개 = 템플릿이라 정상), 규칙 위반 0.

## 7. 주의

- 규칙 4의 픽셀 판정은 얼굴 검출이 아니라 채도·순백 비율 통계다. 그래서 편 단위로 판정하고, 컷 단위는 WARN(`white_low`)으로만 남긴다. 순백 벽·종이가 많은 편은 순백 피부가 없어도 통과할 수 있다.
- `render_longform.py` 는 GitHub 배포로 덮어써질 수 있다. 덮어써지면 `patch_render_cache_imgfp.py` 를 다시 실행하면 된다(이미 패치돼 있으면 `already patched`).
- 되돌리기: `cp longform_qc.py.bak-v100-20261210 longform_qc.py`, `cp render_longform.py.bak-imgfp-20261210-2242 render_longform.py`.
