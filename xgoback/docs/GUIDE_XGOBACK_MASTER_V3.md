# 『엑스의 고백』 롱폼 마스터 제작 가이드 v3.0.0

> 2026-12-12 태쁘님 확정 지시(01:36~01:41)로 만든 **주인공 파츠 자동 저장 파이프라인** 정본.
> 이 문서 하나면 누가 만들어도 주인공이 같고, 검수·썸네일까지 같은 규격으로 나온다.
> v2.0.0(2026-12-10, 6분 고정·통째 컷)을 대체한다. **6분 강제는 폐지**, 분량은 3~6분.

## 0. 3줄 사용법

1. `python3 xgoback_master.py char new --id char_ep07 --label "20대 대리" --theme "코인 롱" --outfits shirt,casual --hair hair_11_normal`
2. `python3 xgoback_master.py spec new --out ~/ep07/spec.json --char-id char_ep07` → `scenes` 채우기 → `python3 xgoback_master.py run --spec ~/ep07/spec.json --outdir ~/ep07`
3. 게이트 **FAIL 0** 확인 → 540p 검수본 확인 → `thumb_A.jpg`/`thumb_B.jpg` A/B 등록 → 업로드(AI 고지 '예', 태그 500자).

모든 명령은 태블릿 `~/tablet-render/engine/`에서 실행한다. 로컬 PC·서버에서 `ffmpeg` 인코딩 금지.

---

## 1. 이번에 바뀐 것 (v2 → v3)

| 항목 | v2.0.0 (2026-12-10) | v3.0.0 (2026-12-12) |
|---|---|---|
| 분량 | 6분대(330~420초) 권장·경고 | **3~6분(180~360초)**. 벗어나면 FAIL, 200~330초 밖은 WARN |
| 주인공 | 미리 만든 프리셋(이나락 계열) 중 선택 | **주제에서 자동 생성**(순백 대머리 + 헤어) 후 `assets/characters/{char_id}/`에 **무조건 저장** |
| 파츠 재사용 | 폴더를 사람이 찾아 씀 | `index.json` + `backup.json` + GitHub 백업으로 다음 편·재합성에 즉시 |
| 의상 | 통째 컷 이미지에 포함 | **의상 5종을 캐릭터 프리셋으로 분리**, 장면마다 `outfit` 지정 |
| 오열 | 규칙 없음(사람이 확인) | **확정 오열 파츠 8종 화이트리스트** — 밖이면 게이트 FAIL |
| 썸네일 | 사람이 2안 제작 | **확정 오열 파츠만으로 2종(A/B) 자동 생성** — 다른 오열 표정 금지 |
| 게이트 | `longform_qc.py` 5규칙 | 마스터 규칙 8종 + `longform_qc.py v2.0.0` **통합 게이트** |

---

## 2. 파일

| 경로 | 역할 |
|---|---|
| `~/tablet-render/engine/xgoback_master.py` | 마스터 빌더 — `char new/list/show`, `spec new`, `build`, `gate`, `thumbs`, `run`, `selftest` |
| `~/tablet-render/engine/xgoback_parts.py` | 파츠 합성 코어 — `baldify`, `hair_spec`, `apply_hair`, `preview_pair` |
| `~/tablet-render/engine/templates/xgoback_master_template.json` | **마스터 템플릿 v2.0.0** (기존 job 키 전부 유지 + `master` 블록) |
| `~/tablet-render/engine/templates/xgoback_job_template.json` | v1 템플릿(하위 호환용, 그대로 둔다) |
| `~/tablet-render/engine/assets/characters/{char_id}/` | 저장된 주인공 — `preset.json`·`backup.json`·`CHAR.md`·`preview.jpg`·`hair/`·`frames/{outfit}/*.png` |
| `~/tablet-render/engine/assets/characters/index.json` | 주인공 인덱스(모든 char_id·의상·오열 출처·프레임 수) |
| `~/tablet-render/presets/characters/{char_id}__{outfit}/preset.json` | 엔진이 읽는 shim — 프레임 절대경로. **손으로 고치지 않는다**(`char new`가 만든다) |
| `~/tablet-render/engine/longform_qc.py` | 엔진 QC v2.0.0 (그대로 사용) |

---

## 3. 주인공 자동 생성·저장

### 3-1. 무엇을 하나
1. 확정 파츠(`~/ep03_hanwoo/hero/{apron|casual|jumper|shirt|suit}_v4_*.png`)에서 **머리카락 덩어리만 지워** 순백 대머리 워잭 베이스를 만든다(`baldify`). 눈·눈썹·입·주름·얼굴 윤곽·옷은 그대로 둔다.
2. 고른 머리 파츠(`~/tablet-render/assets/wojak/hair/hair_*.png`)를 **비율 스펙**(`w`·`ax`·`ay`, 엔진 `hair` 규칙과 동일)으로 얹는다.
3. 의상마다 표정 **12종**(base_smile·bitter·cry·despair·exhausted·fluster·insomnia·nervous·numb·rage·shock·teary) + 리깅 **3종**(mouth_open·mouth_half·eyes_closed)을 굽는다.
4. `assets/characters/{char_id}/` 에 저장하고 `index.json`·`backup.json` 을 갱신한다. **저장은 선택이 아니라 기본**이다.

### 3-2. 명령

```bash
python3 xgoback_master.py char new --id char_ep07 --label "20대 대리" --theme "코인 롱" \
        --outfits shirt,casual --hair hair_11_normal
python3 xgoback_master.py char list
python3 xgoback_master.py char show --id char_ep07     # preset.json 전체(프레임·md5·오열 출처)
```

| 옵션 | 기본 | 뜻 |
|---|---|---|
| `--outfits` | 주제 규칙표 | `apron,casual,jumper,shirt,suit` 중 고른다 |
| `--hair` | 주제 규칙표 | `hair_2_bangs`·`hair_3_regent`·`hair_4_bowl`·`hair_5_curly`·`hair_7_orig`·`hair_8_afro`·`hair_9_leafperm`·`hair_10_bowlcut`·`hair_11_normal` |
| `--width-ratio` | `1.06` | 머리 폭 = 얼굴 폭 × 이 값 |
| `--hairline` | `0.34` | 머리 아래끝(헤어라인) = 정수리 + 머리높이 × 이 값 |
| `--dx` / `--dy` | `0` | 좌우·상하 미세 이동(스프라이트 폭 비율) |
| `--height` | `1000` | 저장 프레임 높이(px) |
| `--force` | — | 같은 id 덮어쓰기 |

- 결과 확인: `assets/characters/{char_id}/preview.jpg` — `[의상 base | 의상 cry]` 를 한 장에 붙여 보여준다. **반드시 눈으로 확인**하고 어긋나면 `--dx/--dy/--width-ratio/--hairline` 으로 다시 만든다.
- 프레임 1장은 약 0.3MB. 의상 2벌 × 15장 ≈ 11MB.

### 3-3. 조연·소품·배경 파츠 저장 (새로 만든 것도 재사용)

```bash
python3 xgoback_master.py part save --id side_boss --file ~/ep07/parts/boss.png --kind side --name "부장" --desc "압박하는 상사"
python3 xgoback_master.py part save --id prop_calc --file ~/ep07/parts/calc.png --kind prop --name "계산기"
python3 xgoback_master.py part list [--kind side|prop|bg|fx]
```

- 저장 위치: `assets/characters/_parts/{kind}/{id}.png` + 같은 이름 `.json`(설명·md5), 인덱스 `assets/characters/parts_index.json`.
- 화자별 성우: 스펙 `master.voices` 에 `{"아내": "ko-KR-Chirp3-HD-Aoede"}` 처럼 적으면 장면 `speaker` 와 맞을 때 `voice` 가 자동으로 붙는다(장면 `voice` 가 있으면 그 값이 우선).
- 기존 공용 저장소는 그대로 쓴다: 배경·2인 컷·주인공/조연 파츠는 `assets/xgoback_asset_bank.json` 의 id(`ep02_bg/BG07` 등)를 `image` 에 그대로 적으면 실제 경로로 바뀐다.
- 조연을 컷에 세우려면 스펙 `master.side_characters` 에 선언한다: `{"id":"side_boss","preset":"bogle_shirt","side":"left"}` → 빌더가 `job.characters` 에 넣고, 장면에서 `char2: "side_boss"`, `side2: "left"` 로 부른다.
- 소품은 `overlay.src` 에 파일 경로(또는 `part save` 한 경로)를 적어 화면 위에 얹는다.

### 3-4. 한 편 안의 일관성
`build` 는 주인공 컷을 `char = "{char_id}__{outfit}"` 로 묶는다. 선언되지 않은 캐릭터 id 가 섞이면 게이트 **FAIL** — 조연은 `master.side_characters` 에 선언하고 `char2` 로 부른다. 조연에 주인공 얼굴·머리를 재사용하지 않는다.

---

## 4. 스펙 파일 (마스터 템플릿)

`spec new` 가 만드는 파일은 마스터 템플릿과 같은 구조다. 채우는 곳은 `title`, `master.protagonist`, `master.thumbnail.lines`, `scenes` 뿐이다.

```json
{
  "title": "코인 10배 롱 쳤다가 잔고 1,420원이 된 대리의 고백",
  "master": {
    "protagonist": {"char_id": "char_ep07", "auto_save": true},
    "duration": {"min_s": 180, "max_s": 360},
    "thumbnail": {"count": 2, "cry_parts_only": true,
                  "lines": {"a": "코인 10배|잔고는 [[1,420원]]", "b": "7,800만 원이|[[1,420원]]이 됐다", "badge": "실화 재구성"}}
  },
  "scenes": [
    {"id": "S01", "text": "스물아홉 살, 제 통장에 남은 건 1,420원이었습니다.",
     "tts_text": "스물아홉 살, 제 통장에 남은 건 천사백이십 원이었습니다.",
     "seconds": 15.0, "image": "ep02_bg/BG07",
     "outfit": "shirt", "place": "자취방", "time": "밤",
     "expression": "numb", "is_cry": false, "kenburns": "in",
     "overlay": {"src": "~/tablet-render/engine/assets/overlay/ui_balance_card.png", "pos": "top_right", "w_ratio": 0.3}}
  ]
}
```

| 필드 | 필수 | 설명 |
|---|---|---|
| `outfit` | O | 의상. 비우면 주인공의 첫 의상 |
| `place` / `time` | 권장 | 의상 변화 판정에 쓴다 |
| `expression` | O | 표정 12종 중 하나. `cry`/`is_cry` 는 확정 오열 컷 |
| `is_cry` | — | `true` 면 표정을 `cry` 로 고정(확정 오열) |
| `overlay` | 권장 | `assets/overlay/ui_*.png` — 시인성 카드 |
| `fx` | — | 컷 효과: `flash`·`impact`·`impact_dark`·`vignette` → 자동으로 `assets/fx/*.png` 오버레이(0~0.5초, 투명도 0.75). `overlay` 와 함께 쓰면 `overlays` 로 둘 다 들어간다 |
| `speaker` | — | `master.voices` 의 키와 같으면 그 성우 voice 가 자동으로 붙는다 |
| `sfx` | — | `{name, volume}`. 금지목록·1회·0.10 이하 |
| `image` | O | 뱅크 id(`ep02_bg/BG07`) 또는 실제 경로 |

---

## 5. 명령·게이트

```bash
python3 xgoback_master.py build --spec ~/ep07/spec.json --out ~/ep07/job.json
python3 xgoback_master.py gate  --job ~/ep07/job.json --out ~/ep07/gate_pre.json
python3 xgoback_master.py thumbs --job ~/ep07/job.json --outdir ~/ep07/thumb
python3 xgoback_master.py run   --spec ~/ep07/spec.json --outdir ~/ep07
python3 xgoback_master.py selftest
```

`run` = **build → gate → 끝무음 트림(0.18초) → 렌더(`render_longform.py --preset xgoback --skip-qc`) → postcheck → 썸네일 2종**. 종료코드 `0 PASS · 1 WARN · 2 FAIL · 3 실행오류`.

- 렌더에 `--skip-qc` 를 주는 이유: 마스터 게이트가 이미 `precheck` 를 돌렸기 때문(중복 검회 방지). 엔진 자체 검사를 강제로 다시 돌리려면 `render_longform.py` 를 직접 실행한다.
- `postcheck` 가 FAIL 이면 **썸네일을 만들지 않고 멈춘다**(`--force` 로만 통과). 검수본 540p는 렌더 단계에서 이미 만들어져 있다.

### 마스터 규칙 8종

| # | 규칙 | FAIL 조건 | WARN 조건 |
|---|---|---|---|
| 1 | `duration` | 180초 미만 · 360초 초과 | 200~330초 밖 |
| 2 | `protagonist` | `char_id` 없음 · 선언되지 않은 캐릭터가 컷에 섞임 · 주인공 계열 2개 이상 | — |
| 3 | `parts_saved` | `assets/characters/{char_id}/preset.json` 없음 · `index.json` 미등록 | — |
| 4 | `cry_whitelist` | 오열 컷의 출처가 확정 8종 밖 · 확정 원본 md5 변경 · 오열인데 출처 정보 없음 | — |
| 5 | `outfit_change` | 8컷 이상인데 의상 1벌 | 같은 옷 3컷 이상 이어지는데 장소가 바뀜 |
| 6 | `subtitles` | `sub_style≠underline` · `highlight_numbers` 꺼짐 · `number_color≠#FFD400` · `speaker_color≠#8A3E4A` · 자막 빈 컷 | — |
| 7 | `audio_policy` | 금지 효과음(삐뽀삐뽀·알림음) · 장면당 2개 이상 · 볼륨 > 0.10 | — |
| 8 | `skin_white` · `ui` | 주인공 프레임 순백 비율 < 0.05% | 오버레이 0컷 |

### 엔진 QC와의 관계
- `gate` 는 마스터 규칙 뒤에 `longform_qc.py precheck` 를 이어서 돌린다(통합).
- 캐릭터를 **엔진이 합성**하는 job 은 배경 이미지에 캐릭터가 없어 엔진 규칙 4(순백 피부)가 배경을 보게 된다. 그래서 이 경우 `precheck --no-images` 로 돌리고, 순백 피부는 마스터 규칙 `skin_white` 가 **주인공 프레임**에서 검사한다. (배경 흑백 금지는 빌드 단계 이미지 검사에서 그대로 본다.)
- `postcheck` 는 렌더 뒤 그대로 돌린다. FAIL이면 썸네일·업로드 금지.

### 확정 오열 화이트리스트 (8종)

| id | 파일 |
|---|---|
| `hero/apron_v4_cry` | `~/ep03_hanwoo/hero/apron_v4_cry.png` |
| `hero/casual_v4_cry` | `~/ep03_hanwoo/hero/casual_v4_cry.png` |
| `hero/jumper_v4_cry` | `~/ep03_hanwoo/hero/jumper_v4_cry.png` |
| `hero/shirt_v4_cry` | `~/ep03_hanwoo/hero/shirt_v4_cry.png` |
| `hero/suit_v4_cry` | `~/ep03_hanwoo/hero/suit_v4_cry.png` |
| `ep02_char/v4_cry` | `~/ep02/assets/char/v4_cry.png` |
| `ep02_char/v4_cry_waterfall` | `~/ep02/assets/char/v4_cry_waterfall.png` |
| `thumb_cry_hero` | `~/tablet-render/engine/assets/thumb_cry_hero.png` |

새 오열 표정을 그리거나 다른 표정으로 대체하지 않는다. 주인공 머리·의상 맥락은 유지하되, **오열 표정 파츠 자체는 위 확정 파츠만** 쓴다.

---

## 6. 썸네일 2종 (확정 오열 전용)

- `run` 마지막 단계와 `thumbs` 명령이 **자동으로 2장**을 만든다: `thumb_A.jpg`(A안 문구·숫자 노랑) / `thumb_B.jpg`(B안 문구·좌우 반전), 1280×720.
- 히어로 이미지는 **주인공의 확정 오열 프레임**(`frames/{outfit}/cry.png`, 원본은 위 화이트리스트) 또는 `assets/thumb_cry_hero.png` 만 쓴다. 확정 오열이 없으면 썸네일을 만들지 않고 경고한다.
- 2편(치킨집) 레이아웃·폰트·색감을 그대로 따른다. 새 스타일 금지.
- 문구는 `master.thumbnail.lines` 의 `a`/`b`, `|` 로 줄 구분, `[[7,800만 원]]` 처럼 대괄호로 숫자 강조.
- 만든 2장은 유튜브 스튜디오 **"테스트 및 비교"** 에 등록한다(맞춤 썸네일은 API 미지원).

---

## 7. 저장·백업

| 위치 | 내용 |
|---|---|
| 태블릿 `assets/characters/{char_id}/frames/` | 실제 곡은 프레임(원본, 약 11MB/2벌) |
| 태블릿 `assets/characters/{char_id}/preset.json` | 의상·프레임·hair 스펙·md5·오열 출처 |
| 태블릿 `assets/characters/index.json` | 전체 주인공 인덱스 |
| GitHub `tae2-sudo/pickle-meeting-room` → `xgoback/assets/characters/{char_id}/` | `preset.json`·`backup.json`·`CHAR.md`·`preview.jpg`·`hair/`·`index.json` |

- 대용량 프레임은 태블릿이 원본이고, GitHub 에는 **재현에 필요한 매니페스트·미리보기·머리 파츠**를 백업한다. 복구는 `char new --id 같은id --force` 로 같은 소스·같은 스펙을 다시 굽는다.
- `preset.json` 에 소스 파츠 경로와 md5 가 들어 있어, 원본이 바뀌면 게이트가 잡는다.

---

## 8. 자주 나는 실패

| 증상 | 원인 | 처방 |
|---|---|---|
| `[protagonist] … 주인공 아닌 캐릭터` | 씬 `outfit` 없이 다른 `char` 를 넣음 | `outfit` 만 채우고 `char` 는 비운다 |
| `[parts_saved] 주인공 파츠 미저장` | `char new` 를 안 돌렸거나 id 오타 | `char list` 로 id 확인 후 `char new` |
| `[cry_whitelist] 확정 목록에 없음` | 새로 그린 오열이나 옛 파츠 사용 | `is_cry: true` 로 바꾸고 주인공을 다시 만든다 |
| `[outfit_change] 의상 1벌` | 8컷 이상인데 `outfit` 을 하나만 씀 | 장면(장소·시간)에 맞춰 의상 추가 |
| `[duration] 180~360초 밖` | 컷 수·`seconds` 오류 | 컷을 늘리거나 `seconds` 조정 |
| 엔진 precheck 가 순백 피부 FAIL | 캐릭터를 이미지에 굽지 않고 엔진 합성으로 돌림 | `gate` 를 쓴다(자동으로 `--no-images` + `skin_white`) |
| `[protagonist] 선언되지 않은 캐릭터` | 조연을 `master.side_characters` 에 안 넣음 | 조연 선언 후 `char2` 로 호출 |
| 주인공 얼굴이 어색함 | 머리 위치·크기 | `char new --dx/--dy/--width-ratio/--hairline` 로 재생성 |
| 렌더가 `characters` 오류로 즉사 | 최상위 `characters` 를 리스트로 씀 | 빌더가 만든 job 을 그대로 쓴다(절대 손으로 리스트 금지) |

---

## 9. 검증 기록 (2026-12-12 태블릿 실측)

- `selftest` — **PASS**. 템플릿 키·6분 강제 없음·썸네일 2종·확정 오열 8종 존재·결함 주입 8종(분량/주인공/파츠/자막 3/효과음/오열/의상) 전부 검출·합성 크기·검은 픽셀 감소·`make_xgoback` 로드.
- `char new char_test01`(의상 shirt·casual, hair_11_normal) — 32프레임 · 32초 · 11MB. `preview.jpg` 에서 두 의상의 base/cry 가 같은 얼굴·머리로 나오는 것 확인.
- 12컷 스펙 build — 예상 187초(3:07), 의상 2벌, 오열 1컷, WARN 7(권장 분량 밖·의상 반복).
- `gate` — 마스터 FAIL 0 · 엔진 precheck PASS(`--no-images` + `skin_white`).
- 3컷 스모크 렌더 — `longform_final.mp4` 11.0초 · 540p 검수본 0.5MB · -15.86 LUFS(정규화 2패스) · 프레임 확인: base/cry 모두 같은 주인공, 오열은 확정 v4_cry.
- `thumbs` — `thumb_A.jpg`/`thumb_B.jpg` 2장 생성, 히어로는 주인공 cry(확정 오열) 프레임.
- `run` 전체 경로(스모크 3컷, `--force`) — build → gate → 트림 → 렌더(7초) → postcheck(내레이션 없는 시험본이라 FAIL, 정상) → 썸네일 2종 → `longform_final_preview540.mp4` 확인.

---

## 10. 회의실 공지 (복붙용)

@전체 [태쁘님 확정 · 『엑스의 고백』 롱폼 v3.0.0 마스터 파이프라인]

1. 주인공은 이제 사람이 고르지 않습니다. `xgoback_master.py char new` 로 **순백 대머리 워잭 + 헤어**를 조합해 자동 생성하고, `assets/characters/{char_id}/` + `index.json` 에 **무조건 저장**합니다. 다음 편은 그대로 재사용합니다.
2. 한 편의 모든 컷은 그 주인공 1명의 얼굴·머리로만 합성합니다. 의상은 `outfit` 으로 바꾸고, 장소·시간이 바뀌면 의상도 바꿉니다(8컷 이상 1벌이면 FAIL).
3. 분량은 **3~6분(180~360초)**. 6분 강제 없습니다. 180초 미만·360초 초과는 FAIL입니다.
4. 오열은 **2·3·5편 확정 오열 파츠 8종만** 씁니다. 새 오열 표정 생성 금지, 화이트리스트 밖이면 게이트 FAIL입니다.
5. 완료하면 **확정 오열 파츠만으로 썸네일 2종(A/B)** 이 자동 생성됩니다(`thumb_A.jpg`/`thumb_B.jpg`). 다른 오열 표정으로 썸네일을 만들지 않습니다.
6. 게이트는 `xgoback_master.py gate`(마스터 8규칙 + `longform_qc.py v2.0.0`). **FAIL 0** 이어야 렌더·업로드. 자막은 무조건 8788 밑줄 + 숫자 `#FFD400` + 화자 칩 `#8A3E4A` 입니다.

정본: 노션 `02` 「엑스의 고백 롱폼 마스터 가이드 v3.0.0」 · 상세: `work-qc/GUIDE_XGOBACK_MASTER_V3.md`
