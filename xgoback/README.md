# 「엑스의 고백」 표준 제작 도구 (xgoback)

2026-12-11 추가. 누가 만들어도 같은 결과가 나오게 하는 3종 세트.

## 1. 원클릭 빌더 — `make_xgoback.py`
태블릿 `~/tablet-render/engine/make_xgoback.py` (이 폴더는 백업본)

```bash
cd ~/tablet-render/engine
python3 make_xgoback.py build --spec ~/ep06/spec.json --out ~/ep06/job.json   # 스펙→job(고정 템플릿·preset xgoback)
python3 make_xgoback.py run   --spec ~/ep06/spec.json --outdir ~/ep06         # 트림→precheck→렌더→postcheck→썸네일
python3 make_xgoback.py trim  --job ~/ep06/job.json --keep 0.18               # 컷 끝 무음 0.18초만 남김
python3 make_xgoback.py thumbs --outdir ~/ep06 --bg 배경.jpg \
  --line-a "적금·마통 7,800만 원|코인 10배 롱 쳤다가|잔고 1,420원" \
  --line-b "7,800만 원 → 1,420원|남은 건 빚 5,800만 원" --badge "실화 재구성"
python3 make_xgoback.py selftest
```
- 숫자는 자동으로 노란색(`#FFD400`)으로 강조되고, `[[7,800만 원]]`처럼 감싸면 강제 지정.
- `image` 값은 뱅크 id(`ep02_bg/BG07`)를 그대로 쓰면 실제 경로로 바꿔 준다.

## 2. 고정 오열 썸네일
1280×720 · 좌상단 붉은 배지 · 좌하단 2~3줄 초대형 고딕(숫자 노랑) · 우측 고정 오열 캐릭터(순백 피부·눈물·입 벌림).
캐릭터는 `assets/thumb_cry_hero.png`(= 2편·3편 썸네일에 쓰인 `apron_v4_cry.png`) 고정. `--line-a`, `--line-b`만 바꾸면 2편·3편과 같은 톤으로 나온다. `--hero`로 다른 오열 파츠로 교체 가능.

## 3. 고정 프롬프트 — `prompts/xgoback_raon_prompt.md`
라온-1-mini 1순위. 시스템 프롬프트 + 대본(55~62컷) + 장면 매핑 + 패키징(제목 4안·썸네일 문구·고정댓글·설명·태그 500자) + 검수 10항목.

## 4. 확정 자산 뱅크 — `assets/xgoback_asset_bank.json` · `assets/ASSET_BANK.md`
2편+5편 합본. 배경 12 · 주인공 파츠 15 · 표정 96 · 조연 6 · 2인 대화 컷 14 · 2편 최종컷 57 · 5편 최종컷 59 · 치킨집 배경 14 · 엔진 프리셋 20.
대용량 원본 전체(배경·파츠 원본 PNG, 완성 MP4)는 구글 드라이브 `엑스의고백_자료실`에 함께 올라가 있다.

## 규격 (2편 기준, 바꾸지 않음)
720p · 20fps · `sub_style underline` · Pretendard-Bold · `sub_scale 1.19` · 숫자 `#FFD400` · 화자 `#8A3E4A` · `scene_gap 0.45` · `end_tail_s 2.0` · 피부 순백 `#FFFFFF` · 오열은 `v4_cry` 계열 · 통째 컷은 `char:"none"`, 최상위 `characters`는 `{}`.

## 5. 자산 파일 위치 (2026-12-11 업로드)
| 위치 | 내용 |
|---|---|
| GitHub `xgoback/assets/` | `ep02/bg`(12) · `ep02/twoshot`(14) · `ep02/char`(28) · `ep05/frames`(59) · `hero/*_v4_cry.png`(5) · `chicken_bg`(14) · `thumb_cry_hero.png` · 인덱스 json/md |
| 드라이브 `엑스의고백_자료실` | `xgoback_공용확정자산.zip`(81.8MB, 위 이미지 전체 원본) · 인덱스·프롬프트·빌더·오열 PNG |
| 드라이브 `엑스의고백_EP05` | `EP05_적금마통7800_sfx수정_720p.mp4`(36.7MB) · `EP05_적금마통7800_제작자료.zip`(56.2MB, 완성본 720p·검수용 540p·frames 59·job json) · 오열 썸네일 2종 |

용량이 큰 원본(2편 v3 표정 파츠 96장 103MB, 치킨집 parts 87MB)은 GitHub에 올리지 않고 드라이브 zip에만 담았다.
