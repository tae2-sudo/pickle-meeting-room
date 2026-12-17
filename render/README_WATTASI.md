# 와따씨식 롱폼 연출 확장 — `render_longform.py` v1.9.0 (2026-12-17 · 보리)

v1.9.0 (2026-12-17) 에 **카메라 워킹 5종**(`snap` · `shake` · `whip` · `insert` · `split`)이 추가됐습니다 — §4-B.
기존 v1.8.0 옵션(자막 색 분기·스탬프·파츠·UI 목업·push/punch 카메라)은 그대로입니다.

『엑스의 고백』 다음 편부터 와따씨식 **움직임·표정·리듬**을 적용하기 위한 롱폼 엔진 확장입니다.
자막은 **기존 밑줄 자막(`underline`)을 그대로** 쓰고 글자·밑줄 색만 역할별로 분기합니다.
(검정 박스 자막으로 바꾸지 않습니다.) TTS·믹싱·검수 규격은 v1.7.0 그대로입니다.

| 파일 | 역할 |
|---|---|
| `render_longform.py` | v1.9.0 — 아래 옵션을 장면 단위로 지원 |
| `wattasi_fx.py` | VERSION 1.1.0 — 스탬프·표정 파츠·UI 목업·카메라·카메라 워킹·split·자막 테마 순수 PIL 모듈 |
| `underline_subtitles.py` | `build_block(..., text_color, num_color, band_color, band_alpha)` 선택 인자 추가(기본값 동일) |
| `tests/wattasi_fx_check.py` | v1.8.0 점검 34건(ffmpeg 불필요) |
| `tests/camera_walk_check.py` | v1.9.0 카메라 워킹 점검 42건 |

**하위 호환**: 새 옵션을 하나도 안 쓰는 기존 job(프리셋 `xgoback` 포함)은 장면 캐시 키까지
그대로라 결과가 비트 동일합니다(2026-12-16 구엔진 vs 신엔진 프레임·오디오·장면 MP4 md5 일치 확인).

---

## 1. 켜기 — 프리셋과 자막 테마

```json
{
  "preset": "xgoback_wattasi",
  "sub_theme": "wattasi"
}
```

- `preset: "xgoback_wattasi"` = 기존 `xgoback` 고정 규격(1280×720@20 · underline · sub_scale 1.19 ·
  BGM 0.1/덕킹 없음 · end_tail 2.0 · scene_gap 0.45) **+ `sub_theme: "wattasi"`**.
- `preset: "xgoback"` 는 예전 그대로(자막 전부 흰 글자) — 와따씨 색 분기를 쓸 때만 `sub_theme` 을 켠다.
- 장면에 `sub_role` 이 있으면 `sub_theme` 없이도 해당 장면은 역할 색으로 그려진다.

### 자막 역할 색 (`sub_role`)

장면 필드 `"sub_role": "narration" | "dialogue" | "ending"` (한글 `"내레이션"`·`"대화"`·`"엔딩"` 도 인식).
`sub_theme: "wattasi"` 면 생략해도 **자동 분기**한다 — `speaker` 가 있으면 `dialogue`, 없으면 `narration`.
(엔딩 카피만 `sub_role: "ending"` 을 명시한다.)

| 역할 | 글자색 | 밑줄 띠 | 화자 칩 | 숫자 |
|---|---|---|---|---|
| `narration` 내레이션 | 하늘색 `#A1DEF9` | `#A1DEF9` | 없음 | `#FFD400` 노랑(기존 규칙) |
| `dialogue` 대화 | 흰색 `#FFFFFF` | 화자 색 | 있음(화자 색) | `#FFD400` 노랑 — **숫자 부분만** |
| `ending` 엔딩 카피 | 노랑 `#F8E762` | `#F8E762` | 없음 | 글자색과 같은 노랑 |

- 기본 화자 색(와따씨 테마): **아내 `#F198A7`(분홍)**, **나 `#FEE348`(노랑)**, 남편/이나락/나락 = 나와 같은 노랑.
  다른 이름은 기존 `underline_subtitles.assign_colors` 해시 고정 배정을 그대로 따른다.
- 덮어쓰기:
  ```json
  "speaker_colors": {"아내": "#F198A7", "나": "#FEE348", "김 본부장": "#9AD0F5"},
  "caption_roles": {
    "narration": {"text": "#A1DEF9", "band": "#A1DEF9", "band_alpha": 205, "chip": false},
    "dialogue":  {"text": "#FFFFFF", "band": "speaker", "chip": true},
    "ending":    {"text": "#F8E762", "band": "#F8E762", "chip": false}
  }
  ```
- **숫자 부분 강조**는 기존 `underline_subtitles.num_segments` 가 그대로 합니다 — 아라비아 숫자+단위
  (`695만 원`, `280만 원`, `8개월`, `1,000만 원`, `12%` …)만 `#FFD400`. 나머지 글자는 역할 색.
  (예: 대화 `"이번 달 카드값, 695만 원이래."` → `695만 원` 만 노란색, 나머지 흰색.)
- 밑줄 자막 한 장 = 한 줄(2줄이면 쌓음). 기존 `sub_chunks` 문장 쪼개기 안 함.

---

## 2. 표정 파츠 — 같은 좌표에서 교체 (`parts`)

장면에 `parts`: 배열(또는 한 개 dict). 장면 배경·캐릭터 위에 합성된다.

```json
{
  "parts": [
    {
      "id": "eyes",
      "variants": [
        {"src": "/assets/cutA_eyes_01_blank.png",   "from": 0.0, "to": 1.2},
        {"src": "/assets/cutA_eyes_02_shock.png",   "from": 1.2}
      ],
      "x_ratio": 0.512, "y_ratio": 0.342, "w_ratio": 0.148,
      "anchor": "top_left", "blend": 0.0, "fade": 0.0, "pop": 0.0, "rotation": 0.0,
      "start": 0.0, "end": null, "opacity": 1.0
    }
  ]
}
```

| 필드 | 뜻 |
|---|---|
| `variants` | `[{src, from, to?}]` — 같은 좌표에서 `from`초에 교체. `to` 생략 = 다음 변형이 올 때까지 |
| `src` (단일) | 변형 하나만 있을 때 `variants` 대신 `{"src": "..."}` 로도 됨 |
| `x_ratio` / `y_ratio` | 기준점 위치 = 출력 프레임(1280×720 기준) 비율. `anchor:"top_left"`(기본)는 좌상단, `"center"`는 중심 |
| `w_ratio` | 파츠 폭 / 출력 프레임 폭 (높이는 이미지 비율대로 — 또는 `h_ratio`) |
| `blend` | 변형 교체를 부드럽게 섞을 시간(초). 0(기본)=하드 교체. 같은 좌표에서 교차 페이드 |
| `pop` | `0.1` 같은 비율이면 교체 순간 살짝 튀어오름(0=없음) |
| `start` / `end` | 이 구간에만 표시 |
| `rotation` | 도(양수=시계방향), 회전 중심은 파츠 중심 |

**좌표 고정 규칙 (루나비서 파츠 제작용)**
- 변형 PNG 들은 **모두 똑같은 캔버스 크기**로 내보낸다(예: 320×240 전부, 눈 중심이 캔버스의 같은
  픽셀 좌표). 엔진은 변형마다 같은 `w_ratio` 로 같은 픽셀 크기로 리사이즈하므로 **교체 전후
  좌표·중심 편차 0px** 이다(`tests/wattasi_fx_check.py` 에서 확인).
- 캔버스 크기는 같은데 그림만 다르면 `x_ratio·y_ratio·w_ratio` 한 벌만 주면 된다.
- 원본 일러스트(예: 1672×941) 기준 좌표는 `x_ratio = px / 1672`, `y_ratio = py / 941`,
  `w_ratio = 파츠폭 / 1672` 를 그대로 쓰면 1280×720 cover-fit 에서 같은 자리에 앉는다.
- 배경을 `camera` 로 확대(펀치인)한 장면은 파츠도 화면 좌표 기준으로 같이 확대되므로, 펀치인 컷은
  **확대된 최종 프레임 기준 비율**로 파츠 좌표를 잡는다(또는 그 컷의 베이스 일러스트 자체에 파츠를 얹지
  말고 확대 크롭 프레임을 따로 준비).
- **카메라 추종 파츠 — 장면 `"parts_follow_camera": true` (2026-12-16, 기본 OFF)**: 켜면 `parts` 좌표를
  카메라 전 기준판(장면 이미지, 1280×720) 기준으로 주면 된다. 렌더할 때 `kenburns(cam)` 의 창 변환
  (`camera_zoom_focus` → `camera_base_window`, `wattasi_fx.part_frames_at_cam`)으로 파츠까지 함께 확대·이동하므로
  **push(움직이는 푸시인)·punch(펀치인) 어디서든 표정 파츠가 얼굴에 붙어 따라간다**. 기본 OFF에서는 예전처럼
  파츠가 화면 좌표에 고정된다(push 중에 쓰면 확대만큼 얼굴에서 미끄러지니 push/punch 장면은 이 옵션을 쓴다).

---

## 3. 큰 숫자 스탬프 팝인 (`stamps`)

```json
{"stamps": [
  {"text": "695만 원", "at": 0.35, "dur": 1.6,
   "x_ratio": 0.63, "y_ratio": 0.30, "size": 0.16,
   "color": "#E4342E", "outline": "#FFFFFF", "outline_w": 0.13, "rotation": -4,
   "pop": true, "pop_dur": 0.28, "fade_out": 0.16}
]}
```

| 필드 | 기본 | 뜻 |
|---|---|---|
| `text` | — | 스탬프 글자(예: `"695만 원"`) |
| `at` | `0.15` | 장면 시작 기준 등장 시각(초). **대사와 맞추려면 대사 시작초를 `at` 에 넣는다** |
| `dur` / `end` | 장면 끝까지 | 보여주는 길이(초) 또는 끝 시각 |
| `x_ratio` / `y_ratio` | `0.5` / `0.34` | 스탬프 중심 위치(화면 비율) |
| `size` | `0.145` | 글자 높이 / 화면 높이 (720p→약 104px) |
| `color` / `outline` | `#E4342E` / `#FFFFFF` | 채움 / 외곽선 (참고 프레임 실측 빨강) |
| `outline_w` | `0.13` | 외곽선 두께 / 글자 높이 |
| `rotation` | `-4` | 기울기(도) |
| `pop` / `pop_dur` | `true` / `0.28` | ease-out-back 팝인(0.35배→1.0배, 약 1.09배 오버슈트 후 안착) |
| `fade_out` | `0.16` | 끝나기 직전 페이드아웃 |

여러 개면 `stamps: [...]` 배열. 한 장면에 동시에 여러 스탬프도 됩니다(등장 시각이 다르면 순차).

---

## 4. 카메라 — 완만한 푸시인 · 펀치인 크롭 (모든 전환 하드컷)

장면 전환은 엔진이 원래 **하드컷**(페이드·디졸브 없음)입니다. 1~2초 장면을 섞으면 스타카토 리듬.

```json
// 컷 A: 완만한 푸시인 100→112%
"camera": {"mode": "push", "from": 1.0, "to": 1.12, "focus_x": 0.45, "focus_y": 0.45}

// 컷 B: 주인공 펀치인 크롭 (하드컷 직후 확대된 프레임 정지/미세 안착)
"camera": {"mode": "punch", "zoom": 1.45, "focus_x": 0.42, "focus_y": 0.38, "settle": 0.04}
```

| mode | 동작 |
|---|---|
| `push` | `from`→`to` 배율로 smoothstep 푸시인 (기본 1.0→1.14) |
| `out` | 푸시아웃 |
| `punch` | `zoom` 배율 고정 크롭. `settle`>0 이면 컷 직후 0.22초 미세 안착 |
| `left` / `right` | 좌우 팬 |
| `hold` | 고정(`zoom` 만 적용, 기본 1.0) |

- `focus_x` / `focus_y` (0~1): 확대 중심점(예: 얼굴). 크롭이 화면 밖으로 나가지 않게 자동 clamp.
- 간단 표기: `"kenburns": "push"` · `"punch"` · `"hold"` 도 인식(기본값 사용). 기존 `"in"/"out"/"left"/"right"` 그대로.
- 장면 `seconds` 는 TTS 있으면 무시되고 음성 길이 +0.45초. 스타카토 컷은 그 길이가 1~2초인 컷을 말한다.

---

## 4-B. 카메라 워킹 — snap · shake · whip · insert (v1.9.0)

'계속 줌인'을 끊는 다이나믹 카메라. 모두 장면 `camera` dict 에 쓰고, 기존 모드와 섞어 쓸 수 있다.
전환은 그대로 **하드컷**, 효과는 컷 안에서만 일어난다.

```json
// 스냅줌 — 펀치라인 직전(0.2초에 142%까지 갔다가 3.5% 오버슈트 후 안착)
"camera": {"mode": "snap", "zoom": 1.42, "snap_dur": 0.2, "overshoot": 0.035,
           "focus_x": 0.73, "focus_y": 0.40}

// 충격 — 펀치인 상태에서 12px 진동(감쇠 0.26초). 다른 모드에 얹는 방식
"camera": {"mode": "punch", "zoom": 1.34, "focus_x": 0.45, "focus_y": 0.24,
           "shake_amp": 13, "shake_freq": 17, "shake_decay": 0.26, "shake_dur": 0.55}

// 휘프 패닝 — 0.2초에 400px 안팎 이동 + 속도 비례 모션블러
"camera": {"mode": "whip_right", "zoom": 1.38, "whip_dur": 0.2, "focus_x": 0.69, "max_blur": 30}

// 디테일 인서트 — 0.12초 확대 후 0.6% 미세 크립(0.6~1.2초 컷, job "min_scene_s": 0.6 필요)
"camera": {"mode": "insert", "zoom": 1.95, "focus_x": 0.47, "focus_y": 0.62, "ramp": 0.12}
```

| mode | 동작 | 필드(기본값) |
|---|---|---|
| `snap` | 0.2초 급격한 줌인 → 1~2프레임 오버슈트 → 안착 | `zoom` 1.42 · `snap_dur` 0.2 · `overshoot` 0.035 · `settle_dur` 0.1 |
| `shake` | **실제 프레임 진동**(배경·캐릭터·카드가 한 장으로 합쳐진 뒤 흔든다) | `shake_amp` 10px(720p) · `shake_freq` 17 · `shake_decay` 0.28 · `shake_dur` 0.55 · `shake_at` 0 · `shake_axis` "xy" · `shake_rot` 0 |
| `whip_left` / `whip_right` | 줌으로 이동폭을 만들고 `whip_dur` 동안 이동 + 수평 모션블러 | `zoom` 1.42 · `whip_dur` 0.2 · `from_offset` 0.34 · `at` 0 · `whip_out` false · `shutter` 0.014 · `max_blur` 30 |
| `insert` | 0.12초 확대 후 미세 크립(정지는 아님) | `zoom` 1.72 · `ramp` 0.12 · `drift` 0.006 |

**동작 규칙**
- `shake_amp`·`shake_*` 는 어느 모드에나 붙는다 — `{"mode":"punch","shake_amp":12}` 가 가장 흔한 충격 연출.
  진동은 **자막 앞에서** 일어나 자막은 안 흔들리고, 가장자리 검은 여백은 프레임을 조금 확대해 막는다.
- `whip_right` = 화면이 오른쪽으로 지나간다 → 왼쪽(또는 밖)에서 시작해 최종 구도로 들어온다.
  `whip_left` 는 반대. 진짜 이동폭을 내려면 줌이 필요하므로, 공간이 모자라면 엔진이 줌을 **최대 2.0배까지 자동으로 올린다**.
  `at` 을 주면 컷 중간에서 휙 넘어가고, `whip_out: true` 면 반대로 빠져나간다.
- 모션블러 길이는 그 프레임의 실제 이동 속도 × `shutter` 로 정해지고 `max_blur`(px)에서 멈춘다 — 20fps 기준 보통 20~30px.
- `insert` 의 0.6~1.2초 규격은 엔진의 장면 최소 길이(기본 2.0초)를 넘어야 성립한다. job 에 `"min_scene_s": 0.6` 을 넣으면 짧은 컷을 쓸 수 있다(다른 컷도 0.6초까지 허용된다).
- 간단 표기: `"camera": "snap"` · `"kenburns": "whip_right"` 처럼 문자열만 줘도 된다.
- **운용 규칙 자동 점검**: 렌더 시작 때 `[camera-audit]` 로그로 같은 모드 3컷 연속 금지·6~8컷마다 인서트 1개 권장·
  인서트 길이 이탈을 경고한다(렌더를 막지 않는다).

---

## 4-C. split — 좌우(상하) 2분할 (v1.9.0)

두 이미지를 한 화면에 반씩 놓고 대비시키는 연출(본사 광고 vs 통장 잔고).

```json
// 서로 다른 두 이미지
"split": {"left": "/assets/hq_ad.png", "right": "/assets/my_bank.png",
          "gap": 8, "gap_color": "#FFFFFF",
          "labels": {"left": "본사는 옆 골목 2호점", "right": "내 통장 -840만 원"}}

// 한 장만 주면 그 이미지의 좌우 절반을 나눠 쓴다
"split": {"src": "/assets/contract.png", "crop": "halves", "direction": "h"}

```

좌우 두 장을 배열로 줄 수도 있다 — 장면에 `"split": ["a.png", "b.png"]`.

| 필드 | 기본 | 뜻 |
|---|---|---|
| `left` / `right` | — | 두 패널 이미지(경로·URL·`ai:` 공통) |
| `src` + `crop:"halves"` | — | 한 장을 반으로 갈라 왼/오에 넣는다(`direction:"v"` 면 상/하) |
| `gap` / `gap_color` | 8 / `#FFFFFF` | 구분선 두께(px)·색 |
| `direction` | `"h"` | `"h"` 좌우 / `"v"` 상하 |
| `labels.left` / `labels.right` | — | 각 패널 좌상단 어두운 칩 글자(8~16자) |
| `label_color` / `label_scale` | `#FFFFFF` / 0.038 | 칩 글자색·글자 높이/화면 높이 |

- 분할판을 만든 뒤에 카메라가 도는 기준이 된다 — `push`/`snap` 을 그대로 얹으면 두 패널이 같이 확대된다.
- 패널은 각각 `cover` 로 채우므로(비율 유지) 원본이 반쪽 비율(8:9)과 달라도 왜곡되지 않는다.
- 자막은 화면 전폭 기준으로 얹린다 — 분할 중앙을 지나도 그대로 읽힌다.

---

## 5. UI 목업 (`ui_mocks`) — 폰 · 영수증 · 카톡 · 도표

장면에 `ui_mocks: [{...}]` 배열(또는 한 개 dict). 배경·캐릭터 위, 스탬프·자막 아래에 그려집니다.

### phone — 폰 프레임 + 블러 배경 (엔딩 광고 패러디)
```json
{"type": "phone", "src": "/assets/ad_shot.png", "w_ratio": 0.30,
 "x_ratio": 0.5, "y_ratio": 0.5, "backdrop_blur": 22, "backdrop_dim": 0.38,
 "content_y_ratio": 0.45, "tag": "광고", "skip": "광고 건너뛰기", "pop": true}
```
장면 배경을 블러+어둡게 깔고(전체 화면 대체) 그 위에 세로 폰 프레임을 띄웁니다. 화면 안에 `src`
(가로 이미지) 가 들어가고 아래에 노란 `광고` 태그·검은 `광고 건너뛰기` 버튼이 붙습니다.

### receipt — 영수증/고지서
```json
{"type": "receipt", "title": "카드 이용 내역", "sub": "12월 결제 예정",
 "rows": [["생활비 통장", "-1,000,000원"],
          {"label": "카드값", "value": "6,950,000원", "red": true, "bold": true}],
 "total": ["합계", "-8,400,000원"], "foot": "카드값 695만 원 · 정산은 두 달 뒤",
 "w_ratio": 0.29, "x_ratio": 0.70, "y_ratio": 0.46, "rotation": -2, "start": 0.25}
```

### kakao — 카톡방 (메시지 순차 팝인)
```json
{"type": "kakao", "title": "여보",
 "messages": [{"who": "me", "name": "나", "text": "이번 달 정산 들어왔어?"},
              {"who": "them", "name": "아내", "text": "또 다음 주래."}],
 "w_ratio": 0.31, "x_ratio": 0.71, "y_ratio": 0.42, "start": 0.1, "stagger": 0.5}
```
`stagger` 간격으로 말풍선이 하나씩 등장(패널 높이도 자람). `who:"me"` 노랑 말풍선 오른쪽, 그 외 흰 말풍선 왼쪽+아바타.

### chart — 도표 (`kind: "bars" | "flow" | "timeline"`)
```json
// bars: 가로 막대가 왼쪽부터 자람 (음수=빨강, 양수=파랑)
{"type": "chart", "kind": "bars", "title": "월별 적자", "sub": "광고비를 켤수록 불어났다",
 "items": [{"label": "1개월", "value": -90, "display": "-90만 원"},
           {"label": "8개월", "value": -840, "display": "-840만 원"}],
 "w_ratio": 0.46, "x_ratio": 0.5, "y_ratio": 0.44, "start": 0.3, "stagger": 0.22}

// flow: 색 박스 → 화살표 → 박스 (note 는 박스 아래 어두운 칩)
{"type": "chart", "kind": "flow",
 "items": [{"label": "내 카드", "color": "#2B6BE8", "note": "먼저 결제"},
           {"label": "쿠팡 정산", "color": "#F3F4F6", "text_color": "#1B2433", "note": "두 달 뒤"}],
 "w_ratio": 0.62, "x_ratio": 0.5, "y_ratio": 0.32, "start": 0.15, "stagger": 0.35}

// timeline: 가로 선 위 점이 순서대로 팝
{"type": "chart", "kind": "timeline", "title": "8개월",
 "items": [["0개월", "시작"], ["8개월", "-8,400만 원"]], "w_ratio": 0.6}
```

---

## 6. 오버레이 등장 모션 (`overlay.anim`)

기존 `overlay`/`overlays` 에 `anim`·`anim_dur` 추가:
```json
{"overlay": {"src": "/assets/receipt.png", "pos": "top_right", "w_ratio": 0.3,
             "start": 0.3, "anim": "pop", "anim_dur": 0.28}}
```
`anim`: `pop` · `zoom` · `bounce` · `slide_up` · `slide_down` · `slide_left` · `slide_right`.
(이미지·MP4 오버레이 모두. `anim` 없으면 예전과 동일.)

---

## 7. Rumi 「1컷 샘플 대본 스펙 v1」 (총 8초 2컷) 대응 JSON

스펙 그대로면 아래 두 장면으로 동작합니다. `image`·파츠 PNG·오디오 길이는 루나비서/수지 자산에 맞춰
경로만 바꾸면 됩니다. (컷 경계 3.5초 = 컷 A 실제 길이; 컷 B 4.5초.)

```json
{
  "preset": "xgoback_wattasi", "sub_theme": "wattasi", "subtitle": true,
  "scenes": [
    {
      "image": "/assets/cutA_livingroom_twoshot.png",
      "audio": "/assets/cutA_dialogue.wav",
      "text": "이번 달 카드값, 695만 원이래.",
      "speaker": "아내", "sub_role": "dialogue",
      "camera": {"mode": "push", "from": 1.0, "to": 1.12, "focus_x": 0.5, "focus_y": 0.45},
      "stamps": [{"text": "695만 원", "at": 0.35, "dur": 1.8,
                  "x_ratio": 0.5, "y_ratio": 0.28, "size": 0.16,
                  "color": "#E4342E", "outline": "#FFFFFF", "rotation": -4}],
      "parts": [
        {"id": "eyes", "x_ratio": 0.0, "y_ratio": 0.0, "w_ratio": 0.0,
         "variants": [{"src": "/assets/cutA_eyes_a.png", "from": 0.0, "to": 1.4},
                      {"src": "/assets/cutA_eyes_b.png", "from": 1.4}]}
      ]
    },
    {
      "image": "/assets/cutB_hero_punchin.png",
      "audio": "/assets/cutB_narration.wav",
      "text": "월급 280만 원짜리 가장이, 부업으로 인생을 바꿔 보겠다고 덤빈 지 8개월째였습니다.",
      "sub_role": "narration",
      "camera": {"mode": "punch", "zoom": 1.45, "focus_x": 0.5, "focus_y": 0.38},
      "parts": [
        {"id": "eyes", "x_ratio": 0.0, "y_ratio": 0.0, "w_ratio": 0.0,
         "variants": [{"src": "/assets/cutB_eyes_blank.png", "from": 0.0, "to": 1.6},
                      {"src": "/assets/cutB_eyes_fluster.png", "from": 1.6}]}
      ]
    }
  ]
}
```

- 컷 A: `speaker:"아내"` → 흰 글자 + 분홍 `아내` 칩·밑줄, 숫자 `695만 원` 만 노란색. 중앙 스탬프 팝인.
  `at` 은 대사에서 `695만 원` 이 나오는 시점(대사가 0.35초쯤에 걸리면 그 값)으로 맞춘다.
- 컷 B: 화자 없음 → 자동 `narration` 하늘색 `#A1DEF9` 밑줄 자막. 스탬프 없음. 펀치인 크롭.
- 두 컷 사이는 페이드 없는 하드컷(엔진 기본). 컷 B `text` 의 `280만 원`·`8개월` 은 숫자 강조 규칙으로
  노란색이 되니, 내레이션 전체를 한 색으로 원하면 장면에 `"sub_role":"narration"` 대신
  `"caption_roles": {"narration": {"num": "#A1DEF9"}}` 로 숫자색을 덮어쓴다.
- `x_ratio·y_ratio·w_ratio` 실제 값은 파츠 PNG 좌표를 보고 채운다(§2 좌표 규칙).

---

## 8. 점검

```bash
python3 tests/camera_walk_check.py     # v1.9.0 카메라 워킹 42건 (snap·shake·whip·insert·split·회귀)
python3 tests/wattasi_fx_check.py      # 34건 — 색 분기·부분 숫자 강조·스탬프·파츠 좌표·카메라·UI·오버레이
python3 tests/fx_options_check.py      # 기존 쇼츠 옵션 22건 회귀
```

v1.9.0 데모(EP09 자산 5장면 · 6.3초 · 720p@20 · 1.0MB):
`/workspace/work/camera-walk-v190/sample/out/longform_final.mp4` ·
프레임 캡처 `sample/frames/` · QC 그리드 `sample/camera_walk_v190_qc_grid.jpg` ·
job `sample/sample_job.json`.

v1.8.0 샘플(EP09 자산 9장면 · 28.1초):
`/workspace/work/wattasi-upgrade/sample/out/longform_final.mp4` ·
QC 그리드 `sample/wattasi_sample_qc_grid.jpg`.
