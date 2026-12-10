# 엑스의 고백 공용 고정 자산 (engine-assets/xgoback)

태블릿 `~/tablet-render/engine/assets/`와 같은 내용입니다. job.json에서 아래 경로로 바로 씁니다.
전부 **글자 없는 빈 틀**이라 자막·카드 텍스트만 얹으면 됩니다.

## overlay/ (투명 PNG, 글자 자리 비움)
| 파일 | 용도 | 권장 사용 |
| --- | --- | --- |
| `ui_kakao_window.png` | 카톡 대화창 틀(노란 헤더·말풍선 3개·입력줄) | `overlay` + `pos:"left"`, `w_ratio:0.52` |
| `ui_balance_card.png` | 잔액·계좌 팝업 카드(버건디 헤더, 값 3줄, 노란 금액 밑줄) | `pos:"center"`, `w_ratio:0.52` |
| `ui_notice_card.png` | 대출·연체 통지서(빨간 띠, 표 4행, 도장 자리) | `pos:"center"`, `w_ratio:0.54` |

## fx/ (투명 PNG 효과)
| 파일 | 용도 | 권장 사용 |
| --- | --- | --- |
| `fx_flash_white.png` | 순간 섬광 | `fade:0.05`, `0.10~0.15초` 노출 |
| `fx_impact_lines.png` | 충격 집중선(흰) | `fade:0.12`, `0.5~0.7초` |
| `fx_impact_lines_dark.png` | 충격 집중선(검) | 밝은 배경용 |
| `fx_vignette.png` | 긴장 비네트 | `opacity:0.55~0.7` |

## JSON
- `xgoback_cut_effects.json` — 장면 감정별 컷 프리셋(kenburns·sfx·fx 조합). `support` 필드에 엔진 네이티브 항목과 오버레이 우회 항목을 구분해 적어 둠.
- `xgoback_sfx_bank.json` — 5편 기준 SFX 23종 프리셋. 볼륨 0.08~0.12, `loop:false`. 전용 소리가 없어 근사 대체한 항목은 `fallback:true`.
- `xgoback_asset_bank_additions.json` (태블릿에만 있음) — 이 폴더 인덱스. `xgoback_asset_bank.json`(🧰 담당)과 병합 대상.

## 엔진 제약 (v1.7.0)
- 네이티브: `kenburns(in/out/left/right)`, `sfx`, `overlay(PNG·MP4+fade)`, `card`, `sub_style`
- **무시됨**: `transitions`, `fx_hits`, `whoosh`(장면 전환음) — 롱폼에서 처리하지 않음
- **미지원**: 배경 흔들림(셰이크). 진짜 셰이크는 엔진 패치 필요. 현재는 `fx_impact_lines`로 대체.

## 남은 구멍 (다음 작업)
- `sweat`(식은땀) 표정: 17개 프리셋 전부 없음
- `bogle_hair_dark`: base·despair만 / `bogle_hair_shirt`: base·nervous만 → cry·shock·teary·numb 보강 필요
- 신규 단골 배경(회사 사무실·은행 창구·카페·병원 복도·비 오는 밤길·법원/경찰서 앞): 미제작. 현재 뱅크에는 2편 원본 12장만 등록.
