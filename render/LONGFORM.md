# 🎥 롱폼(16:9) 렌더 — 태블릿 8788 `render_longform.py`

쇼츠 엔진(`render_shorts.py`)은 그대로 두고, 16:9 롱폼만 따로 그리는 모듈이다.
실행: `OUT_DIR=<작업>/out python3 render_longform.py job.json` — 워커(`tablet_render_server.py`)가 `kind=longform` 작업에서 불러 준다.

## 라우트

| 라우트 | 설명 |
|---|---|
| `POST /render-longform` | 롱폼 작업 등록(권장) |
| `POST /render` (`mode:"longform"`) | 같은 처리 — `tablet-bridge` 의 `render_start` 를 그대로 쓰기 위한 호환 경로 |
| `GET /status/{id}` · `/output/{id}.mp4` · `/thumb/{id}.png` | 쇼츠와 동일 |

`tablet-bridge` 는 화이트리스트로 필드를 잘라 내므로, 웹앱은 `script` 에 설정 JSON, `timeline` 에 장면 배열을 실어 보낸다.
서버의 `build_longform_job()` 이 둘을 합쳐 job 을 만든다.

## job

```json
{
  "resolution": "1080p",            // 1920x1080 | 720p(1280x720)
  "fps": 30,
  "title": "1,500원 커피 창업한 점주의 삶",
  "voice": "ko-KR-Chirp3-HD-Enceladus",
  "subtitle": true,
  "bgm": {"track": "the_last_message", "volume": 0.11, "duck": false},
  "character": {
    "side": "right", "scale": 0.62,
    "frames": {"base": "https://…/base.png"}
  },
  "scenes": [
    {"text": "하루 평균 420잔, 일 매출 75만 원.", "image": "ai:<영문 프롬프트>",
     "kenburns": "in", "seconds": 4.5, "speaker": ""}
  ]
}
```

- `image`: `https://…` · `data:image/png;base64,…` · `ai:<프롬프트>`(Cloudflare flux) · 로컬 경로. 비우면 어두운 그라디언트.
  `ai:` 프롬프트에는 아래 **웹툰 배경 스타일**이 자동으로 붙는다(이미 "webtoon" 이 들어 있으면 중복 안 함).

## 기본값 (2026-12-04 사용자 확정)

| 항목 | 기본값 | 메모 |
|---|---|---|
| 화자 | `ko-KR-Chirp3-HD-Algenib` | 슬픔이 묻은 중저음. Cloud TTS 실패·429면 Gemini `Algenib` 로 자동 대체 |
| 속도 | `1.10` | Cloud TTS `speakingRate`, Gemini 대체 시 `atempo=1.10`(피치 유지) |
| 감정 지시문 | `tts_style` 기본값 | Gemini TTS 전용 — "30대 후반 한국인 남성 … 참았던 슬픔과 허탈함 … 독백하듯" |
| BGM | `the_last_message` | 어두운 썰 톤만. 코믹·트렌디·신나는 곡은 목록에서 뺌 |
| 전환 효과 | 없음 | 효과음(sfx)·플래시·흔들림·슬라이드 금지, 차분한 컷 전환만 |

## 배경 — 한국 웹툰 스타일

`ai:` 장면은 모두 이 스타일로 그린다(상수 `WEBTOON_STYLE`).

```
Korean webtoon background illustration, clean crisp line art, cel shaded,
detailed anime/webtoon interior or street scene, atmospheric lighting, 16:9 wide angle,
empty and uncluttered, no characters, no people, all signboards and posters are blank empty rectangles,
plain unlabeled packaging, absolutely no text, no letters, no hangul, no watermark
```

웹앱은 '장면 나누기' 때 대사·스토리 문맥에서 장소를 골라(편의점·고시원·원룸·은행·법원·사무실·창고·국밥집·지하철·병원·PC방·주차장·골목·한강 등 25종)
`ai:<장소 프롬프트>` 를 자동으로 채운다. 장면 카드의 프롬프트 칸에서 직접 고쳐도 된다.

### 배경 AI 한도 (2026-12-04 확인)

- 생성은 Cloudflare Workers AI `flux-1-schnell` 무료 티어. **하루 10,000 neurons**를 다 쓰면
  `4006 you have used up your daily free allocation`(HTTP 429)이 오고 **매일 00:00 UTC(09:00 KST) 리셋**된다.
- 한도가 없으면 그 장면은 어두운 그라디언트로 그린다(렌더는 계속됨). 로그에
  `⚠ AI 배경 n장을 만들지 못해 그라디언트로 그렸습니다` 가 남는다.
- Pollinations 는 402(유료화), Gemini 이미지 모델은 무료 키에서 429(쿼터 0)라 대체 경로가 안 된다.
  한도가 없을 때는 배경을 업로드해 쓰는 것이 가장 확실하다.

## 캐릭터 좌우

- 기본 에셋은 왼쪽을 보고 있다. `side:"left"` 로 놓으면 **자동 좌우 반전**(`ImageOps.mirror`)해서 오른쪽(주인공)을 본다. `flip:false` 로 끈다.
- 장면별 캐릭터는 `characters{id:{frames,side,…}}` + `scenes[].char` 로 고른다.
- `seconds`: 음성(TTS)이 있으면 음성 길이 + 0.45초를 쓰고, 없을 때만 이 값을 쓴다.
- `frames` 가 없으면 `~/tablet-render/assets/wojak/*.png`(기본 백수탈 캐릭터)를 쓴다.

## 오디오

1. 장면별 TTS: `Google Cloud TTS`(Chirp3-HD) → 실패하면 `Gemini TTS` 로 자동 대체.
   태블릿에 `GOOGLE_TTS_SA_FILE=~/tablet-render/tts-sa.json` 과 `PyJWT`·`cryptography` 가 있어야 Cloud TTS 가 돈다.
2. 장면 오디오를 그대로 받으려면 `audio: [url|path, …]`.
3. BGM: `bgm.track`(render_shorts 의 `BGM_TRACKS`) + `bgm.volume` 로 일정 볼륨을 깔고 `amix` 로 섞는다.
   `duck` 기본값은 **false**(2026-12-04) — 장면 전환 엔에 BGM 이 다시 올라오는 펌핑('띠익')을 막는다.
   `duck: true` 를 명시할 때만 `sidechaincompress` 로 말소리에 맞춰 줄인다(그래프는 `asplit` 으로
   내레이션을 두 갈래로 나눈다 — 라벨 재사용 금지). 기기가 그래프를 못 받으면 렌더 전 0.3초
   무음 점검(`graph_supported`) 후 `amix` 단순 믹스로 자동 대체한다.

## 화면

- 배경: cover-fit 후 1.0~1.085 배율 Ken Burns(줌인/줌아웃/좌팬/우팬), `smoothstep` 이징.
- 캐릭터: 컷별 장면 이미지에 맞게 배치.
- 장면 이미지(2026-12-11 확정): **확정된 주인공 기본 이미지 1장을 기준으로 컷마다 `images --edit` 로 표정·행동을 새로 생성**한다.
  기본 포즈 1장을 배경에 복붙하지 않는다. **오열 컷·썸네일만 고정 오열 기준**을 쓰고, 표정 파츠를 붙여 이식하지 않는다.
- 자막: 하단 중앙 검은 라운드 박스 + 흰 굵은 글씨, 장면 대사를 문장 단위로 나눠 시간 비례로 표시. 화자 라벨 지원.
  밑줄 자막(`sub_style: underline`)도 `highlight_numbers` 를 지원한다 — 자막의 모든 아라비아 숫자+단위가 노란색. `sub_scale` 1.45 권장(2026-12-11 시인성 상향).
- 효과음(2026-12-11 확정): 삥삥·뿅뿅·빵빵 같은 튀는 소리 금지. 에어브레이크·시동·빗소리·종이·문 닫힘 등 **화면 상황에 맞는 현실 효과음만** `scenes[].sfx` 로 깐다(EP06 뱅크 `render/sfx/ep06_*.mp3`).
- 인코딩: rawvideo 파이프 → libx264 `veryfast` crf20, AAC 192k, `+faststart`.

## 운영 메모

- 태블릿 터널 주소는 재시작 때마다 바뀐다 → `tablet-bridge?action=render_status` 의 `url` 을 쓴다.
- 배포: 파일을 base64로 `POST {다운로드서버}/admin/update_file` 에 `{path, content_b64}` 로 보낸다(받은 쪽이 `.bak` 자동 백업). 올릴 것 — `render/render_longform.py`·`wattasi_fx.py`·`underline_subtitles.py`·`guide_numhl.py` → `~/tablet-render/engine/`, `render/tablet_render_server.py` → `~/tablet-render/`. 엔진 코드 교체 뒤에는 `sh ~/tablet-render/start-render.sh restart`, 그러면 `/health` 의 `version` 이 바뀌고 새 터널 주소가 bridge(`?action=render_status`)에 자동 보고된다.
- 태블릿에도 `guide_numhl.py` 가 있어야 숫자 강조(한글 수사 포함)가 산다 — 엔진만 올리고 이 모듈을 빼면 조용히 아라비아 숫자 전용으로 되돌아간다.
- 롱폼 job 은 `out/longform_final.mp4`, 썸네일은 `out/thumb.png`.

## 와따씨식 확장 — v1.8.0 (2026-12-16 · 보리)

와따씨 분석(2026-12-16 수지)의 2번 파트. 자막은 기존 `underline` 그대로 두고 글자·밑줄 색만 분기한다.

- 프리셋 `xgoback_wattasi` (= `xgoback` + `sub_theme: "wattasi"`)
- 자막 역할: `sub_role`: `narration`(하늘색 `#A1DEF9`) · `dialogue`(흰 글자 + 화자 칩·밑줄, 아내 `#F198A7`·나 `#FEE348`) · `ending`(노랑 `#F8E762`). `speaker` 있으면 자동 대화, 없으면 내레이션. 숫자만 `#FFD400`.
- 장면 `stamps`(큰 숫자 스탬프 팝인 · 빨강 `#E4342E`+흰 외곽선) · `parts`(고정좌표 표정 파츠 `variants[{src,from,to}]`) · `ui_mocks`(phone·receipt·kakao·chart bars/flow/timeline) · `camera`(push/punch/out/left/right/hold + focus_x/y) · overlay `anim`(pop/slide_up…).
- 전환은 원래대로 전부 하드컷. 새 옵션이 없는 기존 잡은 결과 비트 동일.
- 전체 스펙·Rumi 1컷 샘플 v1 대응 JSON: `render/README_WATTASI.md` · 점검 `tests/wattasi_fx_check.py`.

## 카메라 워킹 — v1.9.0 (2026-12-17 · 보리)

'계속 줌인'을 깨는 다이나믹 카메라 5종. 장면 `camera` 에 모드를 적는다(기존 push/punch/in/out/left/right/hold 는 그대로).

- `snap` 스냅줌 — `zoom`(기본 1.42) · `snap_dur` 0.2초 · `overshoot` 3.5% · `settle_dur` 0.1초(1~2프레임 안착). 펀치라인 직전.
- `shake` 실제 프레임 진동 — `shake_amp`(px, 720p 기준 8~14) · `shake_freq` · `shake_decay` · `shake_at` · `shake_axis` · `shake_rot`. 다른 모드에 얹기(`{"mode":"punch","shake_amp":12}`) 가능. 배경·캐릭터·카드가 합쳐진 프레임이 흔들리고 **자막은 안 흔들린다**.
- `whip_left` / `whip_right`(= `whip` + `direction`) — 줌만큼 이동폭을 확보해 0.2초에 400px 안팎 이동 + 그 속도에 비례한 수평 모션블러. `at`(컷 중간) · `whip_out`(밖으로 빠지기).
- `insert` 디테일 인서트 — 0.12초 확대(기본 `zoom` 1.72) 후 0.6% 미세 크립. 규격 0.6~1.2초는 job `min_scene_s`(기본 2.0)를 낮춰야 쓸 수 있다.
- `split` 좌우 2분할 — 장면 `split: {left, right, gap, gap_color, direction, labels}` 또는 `{src, crop:"halves"}`.
- 운용 규칙 점검: 렌더 로그 `[camera-audit]` — 같은 모드 3컷 연속·인서트 길이 이탈 경고.
- 점검 `tests/camera_walk_check.py`(42건) · 전체 스펙 `render/README_WATTASI.md` §4-B.

## 자동 검수 — `longform_qc.py` (2026-12-07 · 담당: 보리)

렌더 엔진을 건드리지 않는 독립 모듈. PC `scripts/longform_qc.py` = 태블릿 `~/tablet-render/engine/longform_qc.py` (같은 파일).

```
# 렌더 전 — 숫자 미변환 · 자막↔나레이션 자릿수 · 자막 2줄/폭 · 장면 이상
python3 longform_qc.py precheck --job longform_job.json [--fix job.qc.json] [--json]
# 렌더 후 — 5~10분+ 오디오를 청크로 나눠 Groq Whisper 역전사 → 장면별 대본·숫자 대조
python3 longform_qc.py postcheck --mp4 out.mp4 --job longform_job.json [--chunk-seconds 480]
python3 longform_qc.py selftest
```

- 판정: `0 PASS · 1 WARN · 2 FAIL · 3 실행 오류`. 리포트는 `../reports/qc/longform-<mp4>-<job>-<kind>.json`.
- precheck 는 32자 자막 조각·80% 폭·`H×0.046×sub_scale` 폰트를 엔진과 같은 규칙으로 미리 그려 본다(Pretendard 실측 폭).
- postcheck 숫자는 **장면별로** 대조한다. 장면 경계에서 조각이 밀린 숫자는 실패가 아니라 경고, 한 글자 차이(6,100만 ↔ 6,200만)는 ASR 오독 후보로 경고 처리.
- 주의: 8788 서버 `build_longform_job()` 이 `scenes[].tts_text` 를 걸러 낸다 → 서버 경로 렌더는 엔진이 `text` 를 스스로 변환한다. `--fix` 가 만든 `tts_text` 는 `render_longform.py` 를 직접 부를 때만 반영된다.
