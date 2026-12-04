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
  "bgm": {"track": "calm_soft_piano", "volume": 0.14, "duck": true},
  "character": {
    "side": "right", "scale": 0.62,
    "frames": {"base": "https://…/base.png", "smile": "…", "surprise": "…", "sad": "…",
               "mouth_half": "…", "mouth_open": "…", "eyes_closed": "…"}
  },
  "scenes": [
    {"text": "하루 평균 420잔, 일 매출 75만 원.", "image": "ai:<영문 프롬프트>",
     "expression": "base", "kenburns": "in", "seconds": 4.5, "speaker": ""}
  ]
}
```

- `image`: `https://…` · `data:image/png;base64,…` · `ai:<프롬프트>`(Cloudflare flux) · 로컬 경로. 비우면 어두운 그라디언트.
- `expression`: `base|smile|surprise|sad` — 입/눈 파츠는 프레임별로 자동 교체(립싱크·깜빡임).
- `seconds`: 음성(TTS)이 있으면 음성 길이 + 0.45초를 쓰고, 없을 때만 이 값을 쓴다.
- `frames` 가 없으면 `~/tablet-render/assets/wojak/*.png`(기본 백수탈 캐릭터)를 쓴다.

## 오디오

1. 장면별 TTS: `Google Cloud TTS`(Chirp3-HD) → 실패하면 `Gemini TTS` 로 자동 대체.
   태블릿에 `GOOGLE_TTS_SA_FILE=~/tablet-render/tts-sa.json` 과 `PyJWT`·`cryptography` 가 있어야 Cloud TTS 가 돈다.
2. 장면 오디오를 그대로 받으려면 `audio: [url|path, …]`.
3. BGM: `bgm.track`(render_shorts 의 `BGM_TRACKS`) + `duck=true` 면 `sidechaincompress` 로 말소리에 맞춰 줄인다.

## 화면

- 배경: cover-fit 후 1.0~1.085 배율 Ken Burns(줌인/줌아웃/좌팬/우팬), `smoothstep` 이징.
- 캐릭터: 바닥 중앙 고정, 말할 때 바운스·기울기. RMS(1/fps 창) → 입 닫힘/반열림/열림(히스테리시스 2프레임).
- 자막: 하단 중앙 검은 라운드 박스 + 흰 굵은 글씨, 장면 대사를 문장 단위로 나눠 시간 비례로 표시. 화자 라벨 지원.
- 인코딩: rawvideo 파이프 → libx264 `veryfast` crf20, AAC 192k, `+faststart`.

## 운영 메모

- 태블릿 터널 주소는 재시작 때마다 바뀐다 → `tablet-bridge?action=render_status` 의 `url` 을 쓴다.
- 배포: `python3 tools/deploy_tablet.py`(다운로드 서버 `/admin/update_file`). 서버 코드 교체 뒤에는 `sh ~/tablet-render/start-render.sh restart`.
- 롱폼 job 은 `out/longform_final.mp4`, 썸네일은 `out/thumb.png`.
