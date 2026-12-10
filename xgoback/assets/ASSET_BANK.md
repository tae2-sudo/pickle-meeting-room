# 「엑스의 고백」 확정 자산 뱅크 (2편 + 5편)

- 버전 1.0.0 · 2026-12-11 · 채널 @xgoback
- 새 그림을 그리지 말고 **여기 있는 자산을 먼저 고른다.** 표의 `id` 를 대본의 `image` 에 그대로 쓴다.
- 기계가 읽는 인덱스: `xgoback_asset_bank.json` (같은 폴더)

## 지켜야 할 것

- 피부는 순백(#FFFFFF) 워크잭 — 살색·명암 넣지 않는다.
- 배경은 풀컬러 — 흑백·저채도 금지.
- 오열은 v4_cry 계열 파츠 기준.
- 대화는 정면 나란히가 아니라 마주 보는 통째 컷(twoshot).
- 통째 컷은 scenes[].char="none" (최상위 characters 는 {} 객체).
- 같은 배경 연속 사용 시 angle2 각도를 쓴다.

## 1. 배경 (2편 풀컬러, 1920×1080)

| id | 이름 | 설명 | 경로 |
|---|---|---|---|
| `ep02_bg/BG01` | 회사 사무실 (낮) | 큰 창·책상·책장, 아침 햇빛. 출근·일상 컷 | `~/ep02/assets/bg/BG01.jpg` |
| `ep02_bg/BG02` | 상담 카운터 (낮) | 카운터·계약서·서류. 부동산·매장 계약 상담 | `~/ep02/assets/bg/BG02.jpg` |
| `ep02_bg/BG03` | 이사 온 빈 아파트 거실 (낮) | 창밖 아파트 단지, 박스·소파. 새집 첫 장면 | `~/ep02/assets/bg/BG03.jpg` |
| `ep02_bg/BG04` | 집 거실 (밤) | 식탁·주방·소파, 따뜻한 조명. 부부 대화·식사 | `~/ep02/assets/bg/BG04.jpg` |
| `ep02_bg/BG04_angle2` | 집 거실 (밤, 반대 각도) | 소파·TV 쪽에서 본 각도. BG04 연속 컷용 | `~/ep02/assets/bg/BG04_angle2.jpg` |
| `ep02_bg/BG05` | 사무실 칸막이 자리 (낮) | 모니터·서류·전화. 야근·업무 컷 | `~/ep02/assets/bg/BG05.jpg` |
| `ep02_bg/BG06` | 회의실 (낮) | 회의 테이블·빔프로젝터. 보고·면담 | `~/ep02/assets/bg/BG06.jpg` |
| `ep02_bg/BG07` | 방 책상 (밤) | 노트북·서류·스탠드. 야근·계산·절망 컷 | `~/ep02/assets/bg/BG07.jpg` |
| `ep02_bg/BG07_angle2` | 방 책상 (밤, 반대 각도) | BG07 연속 컷용 각도 변형 | `~/ep02/assets/bg/BG07_angle2.jpg` |
| `ep02_bg/BG08` | 베란다 창가 (밤) | 도시 야경·건조대·화분. 혼자 서 있는 컷 | `~/ep02/assets/bg/BG08.jpg` |
| `ep02_bg/BG09` | 지하철 칸 (밤) | 주황 좌석·손잡이. 퇴근·이동 | `~/ep02/assets/bg/BG09.jpg` |
| `ep02_bg/BG10` | 아파트 단지 입구 (밤·비) | 가로등·벤치·젖은 바닥. 귀가·좌절 | `~/ep02/assets/bg/BG10.jpg` |

## 2. 캐릭터 파츠 — 주인공(이나락)

| id | 이름 | 설명 | 경로 |
|---|---|---|---|
| `ep02_char/coat` | 코트 (기본) | 겨울 코트 | `~/ep02/assets/char/coat.png` |
| `ep02_char/coat_subway` | 코트+지하철 | 지하철 손잡이 잡은 자세 | `~/ep02/assets/char/coat_subway.png` |
| `ep02_char/coat_window` | 코트+창가 | 창밖 보는 자세 | `~/ep02/assets/char/coat_window.png` |
| `ep02_char/hoodie` | 기본 후드 | 평상복 기본 상반신(무표정에 가까운 기본) | `~/ep02/assets/char/hoodie.png` |
| `ep02_char/hoodie_calc` | 후드+계산기 | 계산기 든 손. 돈 계산 | `~/ep02/assets/char/hoodie_calc.png` |
| `ep02_char/hoodie_call` | 후드+통화 | 전화 받는 자세 | `~/ep02/assets/char/hoodie_call.png` |
| `ep02_char/hoodie_desk_paper` | 후드+책상 서류 | 서류 보는 자세 | `~/ep02/assets/char/hoodie_desk_paper.png` |
| `ep02_char/hoodie_laptop` | 후드+노트북 | 노트북 앞 자세 | `~/ep02/assets/char/hoodie_laptop.png` |
| `ep02_char/hoodie_phone` | 후드+휴대폰 | 휴대폰 보는 자세 | `~/ep02/assets/char/hoodie_phone.png` |
| `ep02_char/pajama` | 파자마 | 집·밤 | `~/ep02/assets/char/pajama.png` |
| `ep02_char/shirt` | 셔츠 | 직장 셔츠 | `~/ep02/assets/char/shirt.png` |
| `ep02_char/young_carry_young` | 아이를 업은 모습 | 가족·과거 회상 | `~/ep02/assets/char/young_carry_young.png` |
| `ep02_char/young_desk_paper_shirt` | 젊은 시절 셔츠+서류 | 회상 속 서류 작업 | `~/ep02/assets/char/young_desk_paper_shirt.png` |
| `ep02_char/young_shirt` | 젊은 시절 셔츠 | 회상 속 젊은 모습 | `~/ep02/assets/char/young_shirt.png` |
| `ep02_char/young_suit` | 젊은 시절 정장 | 회상 속 정장 | `~/ep02/assets/char/young_suit.png` |

## 3. 오열·표정 기준 파츠

우는 컷은 **`v4_cry` 계열만** 쓴다. 다른 표정으로 대체 금지.

| id | 이름 | 설명 | 경로 |
|---|---|---|---|
| `ep02_char/v4_cry` | 오열 (기준) | 우는 장면 필수 기준 파츠. 다른 표정으로 대체 금지 | `~/ep02/assets/char/v4_cry.png` |
| `ep02_char/v4_cry_waterfall` | 오열 (눈물 폭포) | 더 센 오열 | `~/ep02/assets/char/v4_cry_waterfall.png` |
| `hero/apron_v4_cry` | 앞치마 오열 (썸네일 기준) | 2편·3편 썸네일에 쓰인 고정 오열 컷아웃. assets/thumb_cry_hero.png 의 원본 | `~/ep03_hanwoo/hero/apron_v4_cry.png` |
| `hero/casual_v4_cry` | 캐주얼 오열 | 회색 맨투맨 차림 | `~/ep03_hanwoo/hero/casual_v4_cry.png` |
| `hero/jumper_v4_cry` | 점퍼 오열 | 검정 패딩 점퍼 차림 | `~/ep03_hanwoo/hero/jumper_v4_cry.png` |
| `hero/shirt_v4_cry` | 셔츠 오열 | 흰 셔츠 차림 | `~/ep03_hanwoo/hero/shirt_v4_cry.png` |
| `hero/suit_v4_cry` | 정장 오열 | 네이비 정장 차림 | `~/ep03_hanwoo/hero/suit_v4_cry.png` |
| `thumb_cry_hero` | 고정 오열 썸네일 캐릭터 | make_xgoback.py thumbs 가 기본으로 쓰는 오열 캐릭터(apron_v4_cry 복사본) | `~/tablet-render/engine/assets/thumb_cry_hero.png` |

## 4. 조연 파츠

| id | 이름 | 설명 | 경로 |
|---|---|---|---|
| `ep02_char/side_banker` | 은행원 | 대출 상담 | `~/ep02/assets/char/side_banker.png` |
| `ep02_char/side_coworker` | 직장 동료 | 사무실 대화 | `~/ep02/assets/char/side_coworker.png` |
| `ep02_char/side_debt` | 채권자·독촉 | 독촉·압박 | `~/ep02/assets/char/side_debt.png` |
| `ep02_char/side_hr` | 인사 담당 | 회사 인사 | `~/ep02/assets/char/side_hr.png` |
| `ep02_char/side_realtor` | 부동산 중개인 | 계약·집 | `~/ep02/assets/char/side_realtor.png` |
| `ep02_char/side_wife` | 아내 (측면) | 대화 상대 역 | `~/ep02/assets/char/side_wife.png` |

## 5. 표정 이식 파츠 (96개)

눈·입만 분리된 파츠다. 확정 base 에 픽셀 이식(눈 중심 편차 1px 이내)할 때 쓴다. 전체 목록은 JSON 참고.

예: `ep02_char/v4_despair`, `ep02_char/v4_numb`, `ep02_char/v4_rage`, `ep02_char/v4_shock`, `ep02_char/v4_tear`, `ep02_v3/H_coat`, `ep02_v3/H_coat_bitter`, `ep02_v3/H_coat_bitter_mouth` …

## 6. 2인 대화 통째 컷 (twoshot)

| id | 설명(2편 대본) | 경로 |
|---|---|---|
| `ep02_twoshot/S01-C` | 집주인이 보증금 1억 원이나 올리라는데, 우리 2억 4,000만 원 다 빼서 내 집 사는 거… | `~/ep02/assets/twoshot/S01-C.jpg` |
| `ep02_twoshot/S02` | 6억 2,000만 원입니다. 다음 주까지 5,000만 원이 더 오른다고 합니다. 지금 계약하… | `~/ep02/assets/twoshot/S02.jpg` |
| `ep02_twoshot/S04` | 4억 원까지 가능합니다. 금리는 2.1% 변동이고, 요즘은 다들 변동으로 하십니다. | `~/ep02/assets/twoshot/S04.jpg` |
| `ep02_twoshot/S07` | 우리 이거 감당할 수 있어? 너무 무리하는 건 아니잖아. | `~/ep02/assets/twoshot/S07.jpg` |
| `ep02_twoshot/S10` | 집 샀다며, 요즘 어떻게 사냐. 우리는 엄두도 못 낸다. | `~/ep02/assets/twoshot/S10.jpg` |
| `ep02_twoshot/S19` | 회사 점심시간에 동료들이 금리 이야기를 했습니다. 나는 숫자를 말하지 않고 웃기만 했습니다. | `~/ep02/assets/twoshot/S19.jpg` |
| `ep02_twoshot/S21` | 아내의 겨울 외투는 3년째 같은 것이었습니다. 신혼여행은 제주도 대신 근교 1박이었습니다. | `~/ep02/assets/twoshot/S21.jpg` |
| `ep02_twoshot/S23` | 여보, 이번 달 카드값 밀렸어. 다음 달에 꼭 갚자. | `~/ep02/assets/twoshot/S23.jpg` |
| `ep02_twoshot/S29` | 희망퇴직을 신청하시면 8개월치를 지급해 드립니다. 다음 주 금요일까지 결정해 주십시오. | `~/ep02/assets/twoshot/S29.jpg` |
| `ep02_twoshot/S32` | 오늘까지 입금되지 않으면 신용정보에 등록될 예정이니, 확인 즉시 입금 기한을 지켜 주시기 바… | `~/ep02/assets/twoshot/S32.jpg` |
| `ep02_twoshot/S35` | 30년 중에 5년이 지났는데, 갚은 원금이 1,050만 원이야? | `~/ep02/assets/twoshot/S35.jpg` |
| `ep02_twoshot/S42` | 아내가 이번엔 계산부터 하자고 말했고 나는 그것을 메모장에 옮겨 적었습니다. | `~/ep02/assets/twoshot/S42.jpg` |
| `ep02_twoshot/S43` | 금리가 다시 오르면 우리가 뭘 할지부터 정하자. 그게 없어서 5년을 버렸잖아. | `~/ep02/assets/twoshot/S43.jpg` |
| `ep02_twoshot/S48` | 고정금리만 쓰기로 했습니다. 이자는 월 소득의 25%를 넘기지 않기로 했습니다. | `~/ep02/assets/twoshot/S48.jpg` |

## 7. 엔진 캐릭터 프리셋 (15표정 고정)

| preset | 경로 |
|---|---|
| `bogle_apron` | `~/tablet-render/presets/characters/bogle_apron` |
| `bogle_casual` | `~/tablet-render/presets/characters/bogle_casual` |
| `bogle_dark` | `~/tablet-render/presets/characters/bogle_dark` |
| `bogle_hair_dark` | `~/tablet-render/presets/characters/bogle_hair_dark` |
| `bogle_hair_shirt` | `~/tablet-render/presets/characters/bogle_hair_shirt` |
| `bogle_jumper` | `~/tablet-render/presets/characters/bogle_jumper` |
| `bogle_shirt` | `~/tablet-render/presets/characters/bogle_shirt` |
| `husband_suit` | `~/tablet-render/presets/characters/husband_suit` |
| `narak_allback_apron` | `~/tablet-render/presets/characters/narak_allback_apron` |
| `narak_allback_coat` | `~/tablet-render/presets/characters/narak_allback_coat` |
| `narak_allback_dark` | `~/tablet-render/presets/characters/narak_allback_dark` |
| `narak_allback_dirty` | `~/tablet-render/presets/characters/narak_allback_dirty` |
| `narak_allback_hood` | `~/tablet-render/presets/characters/narak_allback_hood` |
| `narak_allback_shirt` | `~/tablet-render/presets/characters/narak_allback_shirt` |
| `narak_allback_suit` | `~/tablet-render/presets/characters/narak_allback_suit` |
| `narak_allback_tee` | `~/tablet-render/presets/characters/narak_allback_tee` |
| `narak_apron` | `~/tablet-render/presets/characters/narak_apron` |
| `narak_casual` | `~/tablet-render/presets/characters/narak_casual` |
| `wife` | `~/tablet-render/presets/characters/wife` |
| `wife_side` | `~/tablet-render/presets/characters/wife_side` |

## 8. 2편 최종 컷 (57장)

2편에서 이미 합성까지 끝난 컷. 같은 상황의 새 편에서 그대로 재사용할 수 있다.

| id | 자막(앞부분) | 경로 |
|---|---|---|
| `ep02_final/S01-A` | 2021년 봄 전세 만기가 다가와 38세의 제게 남은 전 재산은 2억 4,000만 원뿐이었습… | `~/ep02/assets/v3/final/S01-A.jpg` |
| `ep02_final/S01-B` | 주변 동료들이 다 집을 샀다는 소식과 매주 아파트값이 오른다는 뉴스가 겹쳐, 저는 조급함이 … | `~/ep02/assets/v3/final/S01-B.jpg` |
| `ep02_final/S01-C` | 집주인이 보증금 1억 원이나 올리라는데, 우리 2억 4,000만 원 다 빼서 내 집 사는 거… | `~/ep02/assets/v3/final/S01-C.jpg` |
| `ep02_final/S01-D` | 결국 저희는 2021년 4월, 신축 아파트 1층 부동산 문 앞에서 6억 2,000만 원을 마… | `~/ep02/assets/v3/final/S01-D.jpg` |
| `ep02_final/S02` | 6억 2,000만 원입니다. 다음 주까지 5,000만 원이 더 오른다고 합니다. 지금 계약하… | `~/ep02/assets/v3/final/S02.jpg` |
| `ep02_final/S03` | 24평 전세보증금 2억 4,000만 원이 내 전부였습니다. 6억 2,000만 원과의 차이는 … | `~/ep02/assets/v3/final/S03.jpg` |
| `ep02_final/S04` | 4억 원까지 가능합니다. 금리는 2.1% 변동이고, 요즘은 다들 변동으로 하십니다. | `~/ep02/assets/v3/final/S04.jpg` |
| `ep02_final/S05` | 30년 원리금균등이면 월 원리금은 149만 원이었습니다. 그중 이자는 70만 원이고 월 실수… | `~/ep02/assets/v3/final/S05.jpg` |
| `ep02_final/S06` | 취득세 680만 원, 중개보수 250만 원, 이사와 가전 1,000만 원이었습니다. 신용대출… | `~/ep02/assets/v3/final/S06.jpg` |
| `ep02_final/S07` | 우리 이거 감당할 수 있어? 너무 무리하는 건 아니잖아. | `~/ep02/assets/v3/final/S07.jpg` |
| `ep02_final/S08` | 이자 70만 원이면 월세 95만 원보다 싸다고 말했습니다. 그 말은 2021년까지만 맞았습니… | `~/ep02/assets/v3/final/S08.jpg` |
| `ep02_final/S09` | 2021년 6월에 입주했습니다. 24평에서 24평으로 옮겼을 뿐인데 이번엔 내 집이었습니다. | `~/ep02/assets/v3/final/S09.jpg` |
| `ep02_final/S10` | 집 샀다며, 요즘 어떻게 사냐. 우리는 엄두도 못 낸다. | `~/ep02/assets/v3/final/S10.jpg` |
| `ep02_final/S11` | 단톡방에 축하가 쌓였습니다. 나는 집주인이 됐다고 생각했습니다. | `~/ep02/assets/v3/final/S11.jpg` |
| `ep02_final/S12` | 2021년 8월 금리가 2.1%에서 2.6%로 바뀌어 이자는 87만 원이 되었습니다. | `~/ep02/assets/v3/final/S12.jpg` |
| `ep02_final/S13` | 2022년 4월 금리가 4.2%가 되어 이자는 140만 원, 월 원리금은 196만 원이 되었… | `~/ep02/assets/v3/final/S13.jpg` |
| `ep02_final/S14` | 2022년 10월 금리는 6.2%였고 이자는 207만 원이 되었습니다. 1년 반 만에 이자가… | `~/ep02/assets/v3/final/S14.jpg` |
| `ep02_final/S15` | 은행 앱에서 변동금리 적용 안내를 받았습니다. 다음 달부터 월 상환액이 바뀐다는 문장만 있었… | `~/ep02/assets/v3/final/S15.jpg` |
| `ep02_final/S16` | 2023년 1월 기준금리는 3.5%였습니다. 내 변동금리 대출은 6.6%가 됐고 이자는 22… | `~/ep02/assets/v3/final/S16.jpg` |
| `ep02_final/S17` | 2년 전 이자 70만 원의 3.1배였습니다. 맞벌이 월 실수령 610만 원 중 220만 원이… | `~/ep02/assets/v3/final/S17.jpg` |
| `ep02_final/S18` | 2022년 10월에 은행에 원금 상환 유예를 신청했습니다. 그때부터 이자만 내는 달이 시작됐… | `~/ep02/assets/v3/final/S18.jpg` |
| `ep02_final/S19` | 회사 점심시간에 동료들이 금리 이야기를 했습니다. 나는 숫자를 말하지 않고 웃기만 했습니다. | `~/ep02/assets/v3/final/S19.jpg` |
| `ep02_final/S20` | 점심값 9,000원을 6,500원 김밥으로 바꿨습니다. 커피는 사무실 원두로 대신했습니다. | `~/ep02/assets/v3/final/S20.jpg` |
| `ep02_final/S21` | 아내의 겨울 외투는 3년째 같은 것이었습니다. 신혼여행은 제주도 대신 근교 1박이었습니다. | `~/ep02/assets/v3/final/S21.jpg` |
| `ep02_final/S22` | 경조사 비용을 3만 원으로 낮췄습니다. 친구 결혼식 두 번은 가지 못했습니다. | `~/ep02/assets/v3/final/S22.jpg` |
| `ep02_final/S23` | 여보, 이번 달 카드값 밀렸어. 다음 달에 꼭 갚자. | `~/ep02/assets/v3/final/S23.jpg` |
| `ep02_final/S24` | 마이너스통장에서 200만 원을 당겼습니다. 잔액은 그날로 0원이 됐습니다. | `~/ep02/assets/v3/final/S24.jpg` |
| `ep02_final/S25` | 2024년 봄에 집값을 조회했습니다. 6억 2,000만 원이 5억 1,000만 원이 되어 있… | `~/ep02/assets/v3/final/S25.jpg` |
| `ep02_final/S26` | 1년 만에 1억 1,000만 원이 사라졌습니다. 문제는 그 돈이 내 돈이 아니라 은행 돈이라… | `~/ep02/assets/v3/final/S26.jpg` |
| `ep02_final/S27` | 전세 시세는 1억 8,000만 원까지 내려왔습니다. 역전세라는 말을 그때 처음 알았습니다. | `~/ep02/assets/v3/final/S27.jpg` |
| `ep02_final/S28` | 2024년 4월, 회사가 구매팀 네 명을 정리했습니다. | `~/ep02/assets/v3/final/S28.jpg` |
| `ep02_final/S29` | 희망퇴직을 신청하시면 8개월치를 지급해 드립니다. 다음 주 금요일까지 결정해 주십시오. | `~/ep02/assets/v3/final/S29.jpg` |
| `ep02_final/S30` | 나는 남기로 했고 월급의 5%를 반납했습니다. 실수령은 380만 원에서 361만 원이 되었습… | `~/ep02/assets/v3/final/S30.jpg` |
| `ep02_final/S31` | 2025년 3월에 이자 220만 원이 사흘 연체되었습니다. 그날 계좌에는 40만 원만 남아 … | `~/ep02/assets/v3/final/S31.jpg` |
| `ep02_final/S32` | 오늘까지 입금되지 않으면 신용정보에 등록될 예정이니, 확인 즉시 입금 기한을 지켜 주시기 바… | `~/ep02/assets/v3/final/S32.jpg` |
| `ep02_final/S33` | 마이너스통장 한도를 모두 당겨 썼고 1,500만 원이 소진되는 데 9개월이 걸렸습니다. | `~/ep02/assets/v3/final/S33.jpg` |
| `ep02_final/S34` | 신용점수는 892에서 743으로 떨어졌습니다. 그 숫자 하나가 5년치 기록을 지웠습니다. | `~/ep02/assets/v3/final/S34.jpg` |
| `ep02_final/S35` | 30년 중에 5년이 지났는데, 갚은 원금이 1,050만 원이야? | `~/ep02/assets/v3/final/S35.jpg` |
| `ep02_final/S36` | 그날 밤 엑셀을 켰습니다. 5년 8개월치 통장 내역과 대출 상환 내역을 한 줄씩 붙였습니다. | `~/ep02/assets/v3/final/S36.jpg` |
| `ep02_final/S37` | 68개월 동안 낸 이자는 1억 1,820만 원이었습니다. 갚은 원금은 1,050만 원에 불과… | `~/ep02/assets/v3/final/S37.jpg` |
| `ep02_final/S38` | 집값 하락 8,000만 원, 취득세와 이사비 1,930만 원, 이자 1억 1,820만 원이 … | `~/ep02/assets/v3/final/S38.jpg` |
| `ep02_final/S39` | 표 맨 아래 칸에 숫자 하나가 남았습니다. 지금 팔면 1억 5,050만 원. | `~/ep02/assets/v3/final/S39.jpg` |
| `ep02_final/S40` | 5년 8개월 전 통장에 있던 2억 4,000만 원 대신 남는 돈은 1억 5,050만 원이었습… | `~/ep02/assets/v3/final/S40.jpg` |
| `ep02_final/S41` | 잃은 것을 세는 대신 남은 것을 계산하기로 했습니다. 남은 대출금은 3억 8,950만 원이었… | `~/ep02/assets/v3/final/S41.jpg` |
| `ep02_final/S42` | 아내가 이번엔 계산부터 하자고 말했고 나는 그것을 메모장에 옮겨 적었습니다. | `~/ep02/assets/v3/final/S42.jpg` |
| `ep02_final/S43` | 금리가 다시 오르면 우리가 뭘 할지부터 정하자. 그게 없어서 5년을 버렸잖아. | `~/ep02/assets/v3/final/S43.jpg` |
| `ep02_final/S44` | 2026년 1월, 금리가 4.1%로 내렸습니다. 3년 만에 처음으로 이자 220만 원이 깨졌… | `~/ep02/assets/v3/final/S44.jpg` |
| `ep02_final/S45` | 이자는 133만 원이 됐습니다. 87만 원이 줄었고, 우리 생활이 그만큼 돌아왔습니다. | `~/ep02/assets/v3/final/S45.jpg` |
| `ep02_final/S46` | 원금이 이자보다 많이 갚이는 달이 왔습니다. 5년 만에 처음 보는 명세서였습니다. | `~/ep02/assets/v3/final/S46.jpg` |
| `ep02_final/S47` | 우리는 그날 밤 규칙 세 개를 종이에 적어 냉장고 문 안쪽 구석에 붙였습니다. | `~/ep02/assets/v3/final/S47.jpg` |
| `ep02_final/S48` | 고정금리만 쓰기로 했습니다. 이자는 월 소득의 25%를 넘기지 않기로 했습니다. | `~/ep02/assets/v3/final/S48.jpg` |
| `ep02_final/S49` | 집은 아직 5억 4,000만 원이었고, 대출은 3억 8,950만 원이었습니다. 끝난 이야기가… | `~/ep02/assets/v3/final/S49.jpg` |
| `ep02_final/S50` | 5년 8개월, 즉 68개월 동안 이자로 1억 1,820만 원을 냈습니다. 이 숫자는 내가 낸… | `~/ep02/assets/v3/final/S50.jpg` |
| `ep02_final/S51` | 금리 2%는 영원하지 않았습니다. 나는 그 말을 4억 원으로 배웠습니다. | `~/ep02/assets/v3/final/S51.jpg` |
| `ep02_final/S52` | 2%일 때의 이자만 계산했습니다. 6.6%일 때의 내 통장은 계산하지 않았습니다. | `~/ep02/assets/v3/final/S52.jpg` |
| `ep02_final/S53` | 은행은 금리를 알려줬습니다. 그 금리가 내 밥값과 외투와 결혼식을 바꾼다는 것은 알려주지 않… | `~/ep02/assets/v3/final/S53.jpg` |
| `ep02_final/S54` | 오늘도 나는 이자 133만 원을 냈습니다. 이번에는 그 숫자를 정확히 알고 냈습니다. | `~/ep02/assets/v3/final/S54.jpg` |

## 9. 5편 최종 컷 (59장)

| id | 자막(앞부분) | 경로 |
|---|---|---|
| `ep05_frame/S01` | 29살, 제 통장에 남은 건 1,420원이었습니다. | `~/ep05/frames/S01.jpg` |
| `ep05_frame/S02` | 청년적금 1,500만 원에 잔고 500만 원, 딱 2,000만 원으로 시작했습니다. | `~/ep05/frames/S02.jpg` |
| `ep05_frame/S03` | 거기에 대출 5,800만 원이 붙어, 총 7,800만 원이 됐습니다. | `~/ep05/frames/S03.jpg` |
| `ep05_frame/S04` | 그 7,800만 원이 사라진 건, 8.2% 한 번이었습니다. | `~/ep05/frames/S04.jpg` |
| `ep05_frame/S05` | 3개월 전, 저는 그 돈을 잃을 생각을 못 했습니다. | `~/ep05/frames/S05.jpg` |
| `ep05_frame/S06` | 점심시간, 동기 정현우가 제 어깨를 쳤습니다. | `~/ep05/frames/S06.jpg` |
| `ep05_frame/S07` | 그 말이 하루 종일 머리에 남았습니다. | `~/ep05/frames/S07.jpg` |
| `ep05_frame/S08` | 제 3년은 1,500만 원이었습니다. | `~/ep05/frames/S08.jpg` |
| `ep05_frame/S09` | 서울 집 1채는, 제 적금의 10배였습니다. | `~/ep05/frames/S09.jpg` |
| `ep05_frame/S10` | 그날 저는 처음으로 코인을 샀습니다. | `~/ep05/frames/S10.jpg` |
| `ep05_frame/S11` | 현물 2,000만 원, 그게 시작이었습니다. | `~/ep05/frames/S11.jpg` |
| `ep05_frame/S12` | 1개월 만에 480만 원이 붙었습니다. | `~/ep05/frames/S12.jpg` |
| `ep05_frame/S13` | 월급 275만 원이 우스워졌습니다. | `~/ep05/frames/S13.jpg` |
| `ep05_frame/S14` | 3개월 뒤, 현물 수익은 1,200만 원이 됐습니다. | `~/ep05/frames/S14.jpg` |
| `ep05_frame/S15` | 회의 중에도 손은 책상 밑에 있었습니다. | `~/ep05/frames/S15.jpg` |
| `ep05_frame/S16` | 그때 정현우가 말했습니다. | `~/ep05/frames/S16.jpg` |
| `ep05_frame/S17` | 저는 선물 계좌를 열고, 5배를 걸었습니다. | `~/ep05/frames/S17.jpg` |
| `ep05_frame/S18` | 첫 거래에서 400만 원을 벌었습니다. | `~/ep05/frames/S18.jpg` |
| `ep05_frame/S19` | 새벽 2시의 차트는, 제 것이었습니다. | `~/ep05/frames/S19.jpg` |
| `ep05_frame/S20` | 1주일 뒤, 10배로 올렸습니다. | `~/ep05/frames/S20.jpg` |
| `ep05_frame/S21` | 계좌는 3,600만 원이 됐습니다. | `~/ep05/frames/S21.jpg` |
| `ep05_frame/S22` | 12월 퇴사 날짜까지 계산했습니다. | `~/ep05/frames/S22.jpg` |
| `ep05_frame/S23` | 부장님이 요즘 얼굴이 좋다고 했습니다. | `~/ep05/frames/S23.jpg` |
| `ep05_frame/S24` | 11월 초, 차트가 처음으로 꺾였습니다. | `~/ep05/frames/S24.jpg` |
| `ep05_frame/S25` | 평가손익은 -1,800만 원이었습니다. | `~/ep05/frames/S25.jpg` |
| `ep05_frame/S26` | 그런데 저는 팔지 않았습니다. | `~/ep05/frames/S26.jpg` |
| `ep05_frame/S27` | 유튜브는 이게 개미 털기라고 했습니다. | `~/ep05/frames/S27.jpg` |
| `ep05_frame/S28` | 저는 그 말을 믿었습니다. | `~/ep05/frames/S28.jpg` |
| `ep05_frame/S29` | 점심시간에 마이너스 통장 3,000만 원을 당겼습니다. | `~/ep05/frames/S29.jpg` |
| `ep05_frame/S30` | 그 돈을 그대로 넣었습니다. | `~/ep05/frames/S30.jpg` |
| `ep05_frame/S31` | 2일 만에 반등이 왔습니다. | `~/ep05/frames/S31.jpg` |
| `ep05_frame/S32` | 하루 만에 다시 내려갔습니다. | `~/ep05/frames/S32.jpg` |
| `ep05_frame/S33` | 남은 건 퇴직연금뿐이었습니다. | `~/ep05/frames/S33.jpg` |
| `ep05_frame/S34` | 퇴직연금을 담보로 2,800만 원을 당겼습니다. | `~/ep05/frames/S34.jpg` |
| `ep05_frame/S35` | 격리에서 교차로 바꿨습니다. 계좌 전체가 증거금이 됐습니다. | `~/ep05/frames/S35.jpg` |
| `ep05_frame/S36` | 정현우가 먼저 청산당했습니다. | `~/ep05/frames/S36.jpg` |
| `ep05_frame/S37` | 저는 다를 거라고 생각했습니다. | `~/ep05/frames/S37.jpg` |
| `ep05_frame/S38` | 11월 13일 밤, 차트가 잠깐 올랐습니다. | `~/ep05/frames/S38.jpg` |
| `ep05_frame/S39` | 저는 버틸 수 있다고 믿었습니다. | `~/ep05/frames/S39.jpg` |
| `ep05_frame/S40` | 낮에는 회의에서 졸았습니다. | `~/ep05/frames/S40.jpg` |
| `ep05_frame/S41` | 계좌에는 9,400만 원이 찍혀 있었습니다. | `~/ep05/frames/S41.jpg` |
| `ep05_frame/S42` | 알람을 새벽 3시로 맞췄습니다. | `~/ep05/frames/S42.jpg` |
| `ep05_frame/S43` | 새벽 3시 16분, 폰이 울렸습니다. | `~/ep05/frames/S43.jpg` |
| `ep05_frame/S44` | 8.2% 급락. 호가창에 사는 사람이 없었습니다. | `~/ep05/frames/S44.jpg` |
| `ep05_frame/S45` | 강제 청산. 03시 17분이었습니다. | `~/ep05/frames/S45.jpg` |
| `ep05_frame/S46` | 남은 잔고는 1,420원이었습니다. | `~/ep05/frames/S46.jpg` |
| `ep05_frame/S47` | 폰을 쥔 손이 떨렸습니다. | `~/ep05/frames/S47.jpg` |
| `ep05_frame/S48` | 방은 조용했고, 냉장고만 울렸습니다. | `~/ep05/frames/S48.jpg` |
| `ep05_frame/S49` | 9,400만 원이 1,420원이 됐습니다. | `~/ep05/frames/S49.jpg` |
| `ep05_frame/S50` | 빚은 5,800만 원 그대로였습니다. | `~/ep05/frames/S50.jpg` |
| `ep05_frame/S51` | 저는 방바닥에 주저앉았습니다. | `~/ep05/frames/S51.jpg` |
| `ep05_frame/S52` | 바가지 머리를 쥐어뜯었습니다. | `~/ep05/frames/S52.jpg` |
| `ep05_frame/S53` | 창밖은 벌써 밝아지고 있었습니다. | `~/ep05/frames/S53.jpg` |
| `ep05_frame/S54` | 다음 날, 저는 지하철에 탔습니다. | `~/ep05/frames/S54.jpg` |
| `ep05_frame/S55` | 삼각김밥 하나로 아침을 때웠습니다. | `~/ep05/frames/S55.jpg` |
| `ep05_frame/S56` | 회사에서는 아무 일도 없던 척했습니다. | `~/ep05/frames/S56.jpg` |
| `ep05_frame/S57` | 25일, 원리금 118만 원이 빠져나갔습니다. | `~/ep05/frames/S57.jpg` |
| `ep05_frame/S58` | 월급 275만 원의 43%였습니다. | `~/ep05/frames/S58.jpg` |
| `ep05_frame/S59` | 인생을 한 방에 바꾸려다, 제 평생을 저당 잡혔습니다. | `~/ep05/frames/S59.jpg` |

## 10. 치킨집 자료실 배경 (2편 원본, 재사용 우선)

| id | 이름 | 설명 | 경로 |
|---|---|---|---|
| `chicken_bg/bg_alley_night` | 골목 (밤) | 가로등·담장. 이동·배회 | `~/chicken_longform/bg/bg_alley_night.png` |
| `chicken_bg/bg_counter_night` | 가게 카운터 (밤) | 카운터·메뉴판. 장사·손님 응대 | `~/chicken_longform/bg/bg_counter_night.png` |
| `chicken_bg/bg_home_night` | 집 (밤) | 거실·식탁. 가족 대화 | `~/chicken_longform/bg/bg_home_night.png` |
| `chicken_bg/bg_hq_consult` | 본사 상담실 | 본사 계약·상담 | `~/chicken_longform/bg/bg_hq_consult.png` |
| `chicken_bg/bg_kitchen_night` | 가게 주방 (밤) | 튀김기·조리대. 치킨집 주방 | `~/chicken_longform/bg/bg_kitchen_night.png` |
| `chicken_bg/bg_laundry_alley` | 세탁소 골목 | 세탁소 앞 골목 | `~/chicken_longform/bg/bg_laundry_alley.png` |
| `chicken_bg/bg_logistics` | 물류센터 | 상하차·박스. 배송·알바 | `~/chicken_longform/bg/bg_logistics.png` |
| `chicken_bg/bg_office_meeting` | 사무실 회의 | 회의·보고 | `~/chicken_longform/bg/bg_office_meeting.png` |
| `chicken_bg/bg_room_desk` | 방 책상 | 노트북·서류. 밤 작업 | `~/chicken_longform/bg/bg_room_desk.png` |
| `chicken_bg/bg_store_construction` | 가게 공사 현장 | 인테리어 공사 | `~/chicken_longform/bg/bg_store_construction.png` |
| `chicken_bg/bg_store_empty` | 빈 가게 | 오픈 전 빈 매장 | `~/chicken_longform/bg/bg_store_empty.png` |
| `chicken_bg/bg_store_front_day` | 가게 앞 (낮) | 간판·셔터. 장사 시작 | `~/chicken_longform/bg/bg_store_front_day.png` |
| `chicken_bg/bg_store_front_day_crowd` | 가게 앞 붐비는 낮 | 손님 많은 오픈 초 | `~/chicken_longform/bg/bg_store_front_day_crowd.png` |
| `chicken_bg/bg_street_atm` | 길거리 ATM | 현금 인출·잔고 확인 | `~/chicken_longform/bg/bg_street_atm.png` |

## 11. 장면 매핑 규칙

- 1) 대본 컷의 image_hint 는 이 뱅크의 id(path) 만 쓴다.
- 2) 같은 배경이 2컷 이상 이어지면 두 번째 컷은 *_angle2 를 쓴다(없으면 kenburns 방향을 바꾼다).
- 3) 인물이 화면에 없거나 화면 캡처·자막만 있는 컷은 char:"none".
- 4) 2인 대화는 twoshot 컷을 우선 쓰고, 없으면 side_* 파츠를 마주 보게 배치한다.
- 5) 우는 컷은 v4_cry / v4_cry_waterfall 만 쓴다.
- 6) 새 배경이 꼭 필요하면 태쁘님 확인 후 생성하고, 확정되면 이 뱅크에 등록한다.

## 12. 보관 위치

| 위치 | 내용 |
|---|---|
| 태블릿 | `~/ep02/assets/`(2편 배경·파츠·twoshot·최종컷), `~/ep05/frames/`(5편 최종컷), `~/chicken_longform/`(치킨집 원본), `~/tablet-render/presets/characters/`(프리셋) |
| 구글 드라이브 | 엑스의고백_자료실 (https://drive.google.com/drive/folders/18-wO3LGUjLrPCd2FdE02U6h8EUG1DR-a) · EP05 엑스의고백_자료실/엑스의고백_EP05 (https://drive.google.com/drive/folders/1ZQnHuRKDqo6eGgBpBQ16xxDv4se-R-rI) |
| GitHub | tae2-sudo/pickle-meeting-room → xgoback/assets/ (용량 큰 원본 제외) |

