/* 🎬 롱폼 제작실 (?view=longform) — 16:9 백수탈 스타일 롱폼 스튜디오
   · 주제·대본 → 장면 나누기 → 장면별 배경(AI 생성/업로드) · 표정 선택
   · 캐릭터(주인공 흰피부 5벌 + 포즈 4종 · 조연 6종 / 직접 업로드) · 확정 TTS 프리셋 · TTS 화자 · 해상도 · BGM
   · 태블릿 8788 /render-longform 호출(tablet-bridge 경유) → <video> 미리보기 → 다운로드
   · v3.12.32 (2026-12-21) 🕵️ 케이스 404(@case404kr) 채널 프리셋 추가 — 확정 TTS 프리셋 case404_main(Rasalgethi 1.0x · 미스터리·미제사건 실화 다큐 톤) · 선택 시 job channel c404
   · v3.12.31 (2026-12-21) 🔑 태블릿 토큰 자동 연결 — 토큰을 비워 두면 tablet-bridge(presets_list·presets_delete·preset_thumb·presets_save·admin_file)가 서버의 태블릿 토큰으로 8788 프리셋 목록·삭제·썸네일·저장을 중계한다(브라우저에 토큰 비노출) · 토큰을 넣으면 기존처럼 직접 호출
   · v3.12.30 (2026-12-21) 🗑️ 캐릭터 프리셋 삭제 핫픽스 — 태블릿 토큰이 없거나 태블릿 호출이 실패해도 웹 목록(lf.hiddenChars + PU.presets)에서 무조건 즉시 삭제 · 토큰이 있으면 태블릿 8788 /presets/delete 도 함께 호출
   · v3.12.29 (2026-12-21) Pixabay BGM 10곡·매핑·선택지 전부 삭제 — 롱폼 BGM 선택지에서 Soft Piano·Emotional Piano·Tension Suspense 제거
   · v3.12.28 (2026-12-21) 🗑️ 캐릭터 프리셋 삭제(주인공·조연 전체) — 카드마다 체크박스·삭제 버튼, 전체 선택, '선택 삭제 (N개)' 일괄 삭제(confirm) · 태블릿 8788 POST /presets/delete · 웹 내장은 목록 숨김(localStorage)
   · v3.12.27 (2026-12-21) 오픈(hidden 해제) 뒤 머리 합성 미리보기 크기 재계산 · 표시 후 renderHairPreview + rAF sizeHairOverlay
   · v3.12.26 (2026-12-21) 롱폼 제작실 캐릭터 77종 전체 노출 + 주인공/조연 탭 + 오른쪽 큰 미리보기 패널 — 태블릿 8788 /presets 77종과 1:1(`assets/wojak/presets77/*.webp` 경량 썸네일 · 렌더는 `character.preset` 전달) · 타일·미리보기 확대
   · v3.12.25 (2026-12-21) blend_baeksutal 확정 변경 — 목소리 Puck · 백수탈식 연기 톤(지치고 체념한 듯 빠르게) · Puck 단독 Seed-VC 변환 (기존 백수탈 2 : Puck 1 블렌드 폐기)
   · v3.12.24 (2026-12-21) 블렌드 음색 프리셋 blend_baeksutal 추가 — 백수탈 2 : Puck 1 · Seed-VC 변환 (Puck 낭독 후 태희님 PC 변환 서버 7861 필요)
   · v3.12.22 (2026-12-20) 정통 밈 워잭 22종 캐릭터 프리셋(CHAR_PRESETS +16 · assets/wojak/wojak22/) — 태블릿 8788 프리셋 wojak_* 와 1:1 · 장면 표정 선택지에 그 캐릭터가 가진 표정 키(오열·절망·가면·분노·충격·희망) 노출
   · v3.12.17 (2026-12-13) UI·소품 15종 5차(PROP_PRESETS 106종·manifest 1.6.0) · 실사운드 20종(SFX_OPTIONS 208개)
   · v3.12.16 (2026-12-13) UI·소품 15종 4차(PROP_PRESETS 91종·manifest 1.5.0) · 실사운드 20종(SFX_OPTIONS 188개)
   · v3.12.15 (2026-12-12) UI·소품 15종 3차(PROP_PRESETS 76종) · 실사운드 20종(SFX_OPTIONS 168개)
   · v3.12.14 (2026-12-12) UI·소품 15종 2차(PROP_PRESETS 61종) · 실사운드 20종(SFX_OPTIONS 148개)
   · v3.12.13 (2026-12-12) UI·소품 15종(PROP_PRESETS 46종) · 실사운드 20종(SFX_OPTIONS 20종 추가)
   · v3.12.12 (2026-12-12) 확정 TTS 프리셋 선택 — 메인 xgoback_main(Algenib 1.25x) · 세이브 xgoback_save(Fenrir 1.25x) · off(기존 Cloud 화자)
     고른 값은 job 설정 JSON의 tts_preset 으로 실려 나가 태블릿 롱폼 엔진이 모델·보이스·연기 지침·배속을 한 번에 적용한다.
*/
(function () {
  'use strict';

  var CFG = window.PICKLE_ROOM_CONFIG || {};
  var APP_VERSION = (CFG.appVersion || '3.3.0');

  /* ── 기본 자산 ─────────────────────────────────────────── */
  function asset(name) {
    return new URL('assets/wojak/' + name + '.png', location.href).href;
  }
  /* 태블릿 8788 프리셋 77종의 경량 썸네일(높이 560px WebP, assets/wojak/presets77/) —
     토큰 없이 열어도 77종 얼굴이 다 뜨도록 저장소에 함께 커밋한다. */
  function charThumb(name) {
    return new URL('assets/wojak/presets77/' + name + '.webp', location.href).href;
  }
  /* ── 캐릭터 프리셋 (assets/wojak/*.png) — PNG 업로드 없이 클릭 한 번
     파트가 없는 캐릭터는 렌더가 그 캐릭터의 base 로 대신 채운다.
     scale·bottom 은 상반신 확대용 기본 배치값. */
  function bust(name) {
    return { base: asset(name + '_base'), mouth_half: asset(name + '_mouth_half'),
      mouth_open: asset(name + '_mouth_open'), eyes_closed: asset(name + '_eyes_closed') };
  }
  /* 주인공 — 흰 피부 · 굵은 검은 선 (2026-12 '엑스의 고백' 2편 아트)
     base/mouth_half/mouth_open/eyes_closed 4프레임 + 오열(sad)은 후드 오열 컷 하나를 공유. */
  function hero(name) {
    return Object.assign(bust(name), { sad: asset('hero_cry') });
  }
  var HERO_BOTTOM = 1.043;   // 상반신 컷이 프레임 아래 끝에 닿도록 (기본 scale 0.62 기준)
  var BUST_SCALE = 1.28, BUST_BOTTOM = 1.31;
  var CHAR_PRESETS = [
    { id: 'default', label: '주인공 · 후드', group: 'lead', bottom: HERO_BOTTOM, frames: hero('hero_hood') },
    { id: 'hero_suit', label: '주인공 · 정장', group: 'lead', bottom: HERO_BOTTOM, frames: hero('hero_suit') },
    { id: 'hero_shirt', label: '주인공 · 셔츠', group: 'lead', bottom: HERO_BOTTOM, frames: hero('hero_shirt') },
    { id: 'hero_coat', label: '주인공 · 코트', group: 'lead', bottom: HERO_BOTTOM, frames: hero('hero_coat') },
    { id: 'hero_tee', label: '주인공 · 반팔티', group: 'lead', bottom: HERO_BOTTOM, frames: hero('hero_tee') },
    { id: 'hero_bare', label: '주인공 · 맨몸', group: 'lead', bottom: HERO_BOTTOM, frames: hero('hero_bare') },
    /* 차콜 라운드넥 반팔티 — 대머리 베이스라 머리 파츠(바가지 등)를 그대로 얹을 수 있다. */
    { id: 'hero_roundtee', label: '주인공 · 라운드티(차콜)', group: 'lead', bottom: HERO_BOTTOM, frames: hero('hero_roundtee') },
    { id: 'pose_laptop', label: '주인공 · 노트북', group: 'lead', frames: { base: asset('hero_laptop') } },
    { id: 'pose_subway', label: '주인공 · 지하철', group: 'lead', frames: { base: asset('hero_subway') } },
    { id: 'pose_carry', label: '주인공 · 이삿짐', group: 'lead', frames: { base: asset('hero_carry') } },
    { id: 'pose_sign', label: '주인공 · 서명', group: 'lead', frames: { base: asset('hero_sign') } },
    { id: 'char_wife', label: '아내 · 평상복', group: 'support', scale: BUST_SCALE, bottom: BUST_BOTTOM, frames: {
      base: asset('char_wife_base'), mouth_open: asset('char_wife_mouth_open') } },
    { id: 'char_park', label: '박 팀장 · 정장', group: 'support', scale: BUST_SCALE, bottom: BUST_BOTTOM, frames: {
      base: asset('char_park_base'), mouth_open: asset('char_park_mouth_open') } },
    { id: 'boss', label: '본사 아저씨', group: 'support', frames: {
      base: asset('boss_base'), mouth_half: asset('boss_mouth_half'), mouth_open: asset('boss_mouth_open') } },
    { id: 'villain1', label: '빌런 가죽자켓', group: 'support', frames: {
      base: asset('villain1_base'), mouth_half: asset('villain1_mouth_half'), mouth_open: asset('villain1_mouth_open') } },
    { id: 'villain2', label: '빌런 체크조끼', group: 'support', frames: {
      base: asset('villain2_base'), mouth_half: asset('villain2_mouth_half'), mouth_open: asset('villain2_mouth_open') } },
    { id: 'villain3', label: '빌런 점퍼', group: 'support', frames: {
      base: asset('villain3_base'), mouth_half: asset('villain3_mouth_half'), mouth_open: asset('villain3_mouth_open') } },
    /* ── 정통 밈 워잭 22종 (2026-12-20 사용자 승인) — assets/wojak/wojak22/ · 864×1152 RGBA 컷아웃
       태블릿 8788 프리셋 `wojak_*`(GET /presets)와 1:1. scale 0.62 · bottom 1.02 는 기존 ep08/ep09 상반신 규격.
       세트 A 반곱슬 주연(표정 6 + 복장 3) · 세트 B 주연·조연 헤어 12종. */
    { id: 'wojak_perm02', label: '정통 워잭 · 반곱슬 주연', group: 'lead', preset: 'wojak_perm02', scale: 0.62, bottom: 1.02, frames: {
      base: asset('wojak22/perm02_base'), cry: asset('wojak22/perm02_cry'),
      withered: asset('wojak22/perm02_withered'), mask: asset('wojak22/perm02_mask'),
      angry: asset('wojak22/perm02_angry'), shock: asset('wojak22/perm02_shock'),
      hope: asset('wojak22/perm02_hope') } },
    { id: 'wojak_perm02_suit', label: '정통 워잭 · 반곱슬 정장', group: 'lead', preset: 'wojak_perm02_suit', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/perm02_suit') } },
    { id: 'wojak_perm02_apron', label: '정통 워잭 · 반곱슬 앞치마', group: 'lead', preset: 'wojak_perm02_apron', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/perm02_apron') } },
    { id: 'wojak_perm02_jumper', label: '정통 워잭 · 반곱슬 점퍼', group: 'lead', preset: 'wojak_perm02_jumper', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/perm02_jumper') } },
    { id: 'wojak_hero_01_parted', label: '정통 워잭 주연 · 가르마 정장', group: 'lead', preset: 'wojak_hero_01_parted', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/hero_01_parted') } },
    { id: 'wojak_hero_02_pomade', label: '정통 워잭 주연 · 올백 포마드', group: 'lead', preset: 'wojak_hero_02_pomade', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/hero_02_pomade') } },
    { id: 'wojak_hero_03_downcut', label: '정통 워잭 주연 · 내림머리 후드', group: 'lead', preset: 'wojak_hero_03_downcut', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/hero_03_downcut') } },
    { id: 'wojak_hero_04_messy_cap', label: '정통 워잭 주연 · 캡 헝클', group: 'lead', preset: 'wojak_hero_04_messy_cap', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/hero_04_messy_cap') } },
    { id: 'wojak_male_boss_middle', label: '정통 워잭 조연 · 50~60대 사장', group: 'support', preset: 'wojak_male_boss_middle', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/male_boss_middle') } },
    { id: 'wojak_male_villain_slick', label: '정통 워잭 조연 · 사기꾼 팀장', group: 'support', preset: 'wojak_male_villain_slick', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/male_villain_slick') } },
    { id: 'wojak_male_worker_beanie', label: '정통 워잭 조연 · 비니 알바', group: 'support', preset: 'wojak_male_worker_beanie', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/male_worker_beanie') } },
    { id: 'wojak_male_elder_father', label: '정통 워잭 조연 · 60~70대 아버지', group: 'support', preset: 'wojak_male_elder_father', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/male_elder_father') } },
    { id: 'wojak_female_bob_wife', label: '정통 워잭 조연 · 아내 단발', group: 'support', preset: 'wojak_female_bob_wife', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/female_bob_wife') } },
    { id: 'wojak_female_long_young', label: '정통 워잭 조연 · 손님 생머리', group: 'support', preset: 'wojak_female_long_young', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/female_long_young') } },
    { id: 'wojak_female_tied_owner', label: '정통 워잭 조연 · 사장 묶은머리', group: 'support', preset: 'wojak_female_tied_owner', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/female_tied_owner') } },
    { id: 'wojak_female_middle_landlady', label: '정통 워잭 조연 · 사모님 곱슬', group: 'support', preset: 'wojak_female_middle_landlady', scale: 0.62, bottom: 1.02, frames: { base: asset('wojak22/female_middle_landlady') } },
    /* ── 태블릿 8788 프리셋 61종 추가 (2026-12-21) — GET /presets 77종 전부를 웹에 1:1 노출.
       group: 'lead'(주인공) / 'support'(조연) 탭 분류 · thumb 은 assets/wojak/presets77/*.webp 경량 썸네일.
       렌더 요청에는 `preset: '<태블릿 프리셋 id>'`를 그대로 실어 보내 8788 render_longform.py 의
       load_preset() 이 태블릿 안 프리셋 원본으로 렌더한다(웹은 썸네일만 가짐). */
    { id: 'bogle_apron', label: '뽀글이 · 앞치마', group: 'lead', preset: 'bogle_apron', scale: 1.19, bottom: 1.24, thumb: charThumb('bogle_apron'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "teary"] },
    { id: 'bogle_casual', label: '뽀글이 · 평상복', group: 'lead', preset: 'bogle_casual', scale: 1.19, bottom: 1.24, thumb: charThumb('bogle_casual'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "teary"] },
    { id: 'bogle_dark', label: '뽀글이 · 검은티', group: 'lead', preset: 'bogle_dark', scale: 1.19, bottom: 1.24, thumb: charThumb('bogle_dark'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "teary"] },
    { id: 'bogle_hair_dark', label: '뽀글이 검은티 · 올빽', group: 'lead', preset: 'bogle_hair_dark', scale: 1.19, bottom: 1.24, thumb: charThumb('bogle_hair_dark'), exprs: ["despair"] },
    { id: 'bogle_hair_shirt', label: '뽀글이 셔츠 · 올빽', group: 'lead', preset: 'bogle_hair_shirt', scale: 1.19, bottom: 1.24, thumb: charThumb('bogle_hair_shirt'), exprs: ["nervous"] },
    { id: 'bogle_jumper', label: '뽀글이 · 점퍼', group: 'lead', preset: 'bogle_jumper', scale: 1.19, bottom: 1.24, thumb: charThumb('bogle_jumper'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "teary"] },
    { id: 'bogle_shirt', label: '뽀글이 · 셔츠', group: 'lead', preset: 'bogle_shirt', scale: 1.19, bottom: 1.24, thumb: charThumb('bogle_shirt'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "teary"] },
    { id: 'char_ep06_office__office', label: '30대 사무직 · 사무직', group: 'lead', preset: 'char_ep06_office__office', scale: 1.19, bottom: 1.24, thumb: charThumb('char_ep06_office__office'), exprs: ["shock"] },
    { id: 'char_ep09__casual', label: '32세 중견기업 대리 · casual', group: 'lead', preset: 'char_ep09__casual', scale: 1.19, bottom: 1.24, thumb: charThumb('char_ep09__casual'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "smile", "teary"] },
    { id: 'char_ep09__jumper', label: '32세 중견기업 대리 · jumper', group: 'lead', preset: 'char_ep09__jumper', scale: 1.19, bottom: 1.24, thumb: charThumb('char_ep09__jumper'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "smile", "teary"] },
    { id: 'char_ep09__shirt', label: '32세 중견기업 대리 · shirt', group: 'lead', preset: 'char_ep09__shirt', scale: 1.19, bottom: 1.24, thumb: charThumb('char_ep09__shirt'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "smile", "teary"] },
    { id: 'char_ep09__suit', label: '32세 중견기업 대리 · suit', group: 'lead', preset: 'char_ep09__suit', scale: 1.19, bottom: 1.24, thumb: charThumb('char_ep09__suit'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "smile", "teary"] },
    { id: 'char_ep12_construction__construction', label: '40대 공사 · 공사', group: 'lead', preset: 'char_ep12_construction__construction', scale: 1.19, bottom: 1.24, thumb: charThumb('char_ep12_construction__construction'), exprs: ["exhausted"] },
    { id: 'char_smoke_cafe__apron', label: '카페 홀 알바 20대 · apron', group: 'lead', preset: 'char_smoke_cafe__apron', scale: 1.19, bottom: 1.24, thumb: charThumb('char_smoke_cafe__apron'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "smile", "teary"] },
    { id: 'char_smoke_cafe__casual', label: '카페 홀 알바 20대 · casual', group: 'lead', preset: 'char_smoke_cafe__casual', scale: 1.19, bottom: 1.24, thumb: charThumb('char_smoke_cafe__casual'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "smile", "teary"] },
    { id: 'char_test01__casual', label: '테스트 대리 · casual', group: 'lead', preset: 'char_test01__casual', scale: 1.19, bottom: 1.24, thumb: charThumb('char_test01__casual'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "smile", "teary"] },
    { id: 'char_test01__shirt', label: '테스트 대리 · shirt', group: 'lead', preset: 'char_test01__shirt', scale: 1.19, bottom: 1.24, thumb: charThumb('char_test01__shirt'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "smile", "teary"] },
    { id: 'ep08_bailiff', label: '나락 · 법원 집행관', group: 'support', preset: 'ep08_bailiff', scale: 0.62, bottom: 1.02, thumb: charThumb('ep08_bailiff'), exprs: [] },
    { id: 'ep08_bride', label: '나락 · 예비신부', group: 'support', preset: 'ep08_bride', scale: 0.62, bottom: 1.02, thumb: charThumb('ep08_bride'), exprs: [] },
    { id: 'ep08_broker', label: '나락 · 브로커', group: 'support', preset: 'ep08_broker', scale: 0.62, bottom: 1.02, thumb: charThumb('ep08_broker'), exprs: [] },
    { id: 'ep08_clerk', label: '나락 · 은행원', group: 'support', preset: 'ep08_clerk', scale: 0.62, bottom: 1.02, thumb: charThumb('ep08_clerk'), exprs: [] },
    { id: 'ep08_cop', label: '나락 · 경찰관', group: 'support', preset: 'ep08_cop', scale: 0.62, bottom: 1.02, thumb: charThumb('ep08_cop'), exprs: [] },
    { id: 'ep08_lawyer', label: '나락 · 변호사', group: 'support', preset: 'ep08_lawyer', scale: 0.62, bottom: 1.02, thumb: charThumb('ep08_lawyer'), exprs: [] },
    { id: 'ep08_oldman', label: '나락 · 지하도 노인', group: 'support', preset: 'ep08_oldman', scale: 0.62, bottom: 1.02, thumb: charThumb('ep08_oldman'), exprs: [] },
    { id: 'ep08_realtor', label: '나락 · 공인중개사', group: 'support', preset: 'ep08_realtor', scale: 0.62, bottom: 1.02, thumb: charThumb('ep08_realtor'), exprs: [] },
    { id: 'ep09_colleague_b', label: '동기 B · 20대 후반(흰 티+가디건)', group: 'support', preset: 'ep09_colleague_b', scale: 0.62, bottom: 1.02, thumb: charThumb('ep09_colleague_b'), exprs: [] },
    { id: 'ep09_court_staff', label: '법원 담당 · 40대 여성(묶은머리+검은 조끼)', group: 'support', preset: 'ep09_court_staff', scale: 0.62, bottom: 1.02, thumb: charThumb('ep09_court_staff'), exprs: [] },
    { id: 'ep09_new_rep', label: '새 대리 · 20대 후반(흰 셔츠+네이비 타이)', group: 'support', preset: 'ep09_new_rep', scale: 0.62, bottom: 1.02, thumb: charThumb('ep09_new_rep'), exprs: [] },
    { id: 'ep09_park_lead', label: '박 팀장 · 40대 팀장(흰 셔츠+회색 니트 조끼)', group: 'support', preset: 'ep09_park_lead', scale: 0.62, bottom: 1.02, thumb: charThumb('ep09_park_lead'), exprs: [] },
    { id: 'ep09_sales_rep', label: '영업사원 · 30대(회색 정장+사원증)', group: 'support', preset: 'ep09_sales_rep', scale: 0.62, bottom: 1.02, thumb: charThumb('ep09_sales_rep'), exprs: [] },
    { id: 'hero_1', label: '주인공 1', group: 'lead', preset: 'hero_1', scale: 0.62, bottom: 1.02, thumb: charThumb('hero_1'), exprs: [] },
    { id: 'hero_2', label: '주인공 2', group: 'lead', preset: 'hero_2', scale: 0.62, bottom: 1.02, thumb: charThumb('hero_2'), exprs: [] },
    { id: 'hero_3', label: '주인공 3', group: 'lead', preset: 'hero_3', scale: 0.62, bottom: 1.02, thumb: charThumb('hero_3'), exprs: [] },
    { id: 'hero_4', label: '주인공 4', group: 'lead', preset: 'hero_4', scale: 0.62, bottom: 1.02, thumb: charThumb('hero_4'), exprs: [] },
    { id: 'hero_5', label: '주인공 5', group: 'lead', preset: 'hero_5', scale: 0.62, bottom: 1.02, thumb: charThumb('hero_5'), exprs: [] },
    { id: 'hero_6', label: '주인공 6', group: 'lead', preset: 'hero_6', scale: 0.62, bottom: 1.02, thumb: charThumb('hero_6'), exprs: [] },
    { id: 'hero_7', label: '주인공 7', group: 'lead', preset: 'hero_7', scale: 0.62, bottom: 1.02, thumb: charThumb('hero_7'), exprs: [] },
    { id: 'husband_suit', label: '뽀글이 · 정장', group: 'lead', preset: 'husband_suit', scale: 1.19, bottom: 1.24, thumb: charThumb('husband_suit'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "teary"] },
    { id: 'kim_dae', label: '김 대리 · 30대 후배', group: 'support', preset: 'kim_dae', scale: 0.62, bottom: 1.02, thumb: charThumb('kim_dae'), exprs: ["numb", "smile"] },
    { id: 'narak_30s_tie', label: '나락 · 30대 직장인 넥타이', group: 'lead', preset: 'narak_30s_tie', scale: 0.62, bottom: 1.02, thumb: charThumb('narak_30s_tie'), exprs: [] },
    { id: 'narak_allback_apron', label: '이나락 올백 카페 앞치마(전신)', group: 'lead', preset: 'narak_allback_apron', scale: 0.9529, bottom: 1.281, thumb: charThumb('narak_allback_apron'), exprs: ["base_smile", "bitter", "cry", "despair", "exhausted", "fluster", "nervous", "numb", "shock", "teary"] },
    { id: 'narak_allback_coat', label: '이나락 올백 코트(전신)', group: 'lead', preset: 'narak_allback_coat', scale: 0.9529, bottom: 1.281, thumb: charThumb('narak_allback_coat'), exprs: ["base_smile", "bitter", "cry", "despair", "exhausted", "fluster", "nervous", "numb", "shock", "teary"] },
    { id: 'narak_allback_dark', label: '이나락 올백 검은 반팔티(전신)', group: 'lead', preset: 'narak_allback_dark', scale: 0.9529, bottom: 1.281, thumb: charThumb('narak_allback_dark'), exprs: ["base_smile", "bitter", "cry", "despair", "exhausted", "fluster", "nervous", "numb", "shock", "teary"] },
    { id: 'narak_allback_dirty', label: '이나락 올백 땀젖은 앞치마(전신)', group: 'lead', preset: 'narak_allback_dirty', scale: 0.9529, bottom: 1.281, thumb: charThumb('narak_allback_dirty'), exprs: ["base_smile", "bitter", "cry", "despair", "exhausted", "fluster", "nervous", "numb", "shock", "teary"] },
    { id: 'narak_allback_hood', label: '이나락 올백 후드(전신)', group: 'lead', preset: 'narak_allback_hood', scale: 0.9529, bottom: 1.281, thumb: charThumb('narak_allback_hood'), exprs: ["base_smile", "bitter", "cry", "despair", "exhausted", "fluster", "nervous", "numb", "shock", "teary"] },
    { id: 'narak_allback_shirt', label: '이나락 올백 셔츠(전신)', group: 'lead', preset: 'narak_allback_shirt', scale: 0.9529, bottom: 1.281, thumb: charThumb('narak_allback_shirt'), exprs: ["base_smile", "bitter", "cry", "despair", "exhausted", "fluster", "nervous", "numb", "shock", "teary"] },
    { id: 'narak_allback_suit', label: '이나락 올백 정장(전신)', group: 'lead', preset: 'narak_allback_suit', scale: 0.9529, bottom: 1.281, thumb: charThumb('narak_allback_suit'), exprs: ["base_smile", "bitter", "cry", "despair", "exhausted", "fluster", "nervous", "numb", "shock", "teary"] },
    { id: 'narak_allback_tee', label: '이나락 올백 반팔티(전신)', group: 'lead', preset: 'narak_allback_tee', scale: 0.9529, bottom: 1.281, thumb: charThumb('narak_allback_tee'), exprs: ["base_smile", "bitter", "cry", "despair", "exhausted", "fluster", "nervous", "numb", "shock", "teary"] },
    { id: 'narak_apron', label: '나락 · 앞치마', group: 'lead', preset: 'narak_apron', scale: 0.62, bottom: 1.043, thumb: charThumb('narak_apron'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "teary"] },
    { id: 'narak_casual', label: '나락 · 평상복', group: 'lead', preset: 'narak_casual', scale: 0.62, bottom: 1.043, thumb: charThumb('narak_casual'), exprs: ["bitter", "cry", "despair", "exhausted", "fluster", "insomnia", "nervous", "numb", "rage", "shock", "teary"] },
    { id: 'narak_trucker', label: '나락 · 지입차 작업조끼', group: 'lead', preset: 'narak_trucker', scale: 0.62, bottom: 1.02, thumb: charThumb('narak_trucker'), exprs: ["cry"] },
    { id: 'narak_unmanned', label: '나락 · 무인매장', group: 'lead', preset: 'narak_unmanned', scale: 0.62, bottom: 1.02, thumb: charThumb('narak_unmanned'), exprs: ["cry"] },
    { id: 'nr_dark', label: '이나락 · 무인매장 어두운 겉옷', group: 'lead', preset: 'nr_dark', scale: 0.62, bottom: 1.02, thumb: charThumb('nr_dark'), exprs: ["despair", "dread", "exhausted", "expect", "forced_smile", "hollow", "numb", "panic", "rage", "wail"] },
    { id: 'nr_night', label: '이나락 · 무인매장 야간 작업복', group: 'lead', preset: 'nr_night', scale: 0.62, bottom: 1.02, thumb: charThumb('nr_night'), exprs: ["dread", "exhausted", "expect", "forced_smile", "hollow", "panic", "rage", "wail"] },
    { id: 'nr_shirt', label: '이나락 · 회사 셔츠(본업)', group: 'lead', preset: 'nr_shirt', scale: 0.62, bottom: 1.02, thumb: charThumb('nr_shirt'), exprs: ["bitter", "dread", "expect", "fluster", "forced_smile", "hollow", "nervous", "numb", "panic", "rage", "wail"] },
    { id: 'nr_store', label: '이나락 · 무인매장 매장 조끼(사장)', group: 'lead', preset: 'nr_store', scale: 0.62, bottom: 1.02, thumb: charThumb('nr_store'), exprs: ["base_neutral", "base_smile", "bitter", "despair", "dread", "exhausted", "expect", "forced_smile", "hollow", "numb", "panic", "rage", "shock", "wail"] },
    { id: 'nr_tee', label: '이나락 · 무인매장 반팔티(집)', group: 'lead', preset: 'nr_tee', scale: 0.62, bottom: 1.02, thumb: charThumb('nr_tee'), exprs: ["base_smile", "bitter", "despair", "dread", "exhausted", "expect", "fluster", "forced_smile", "hollow", "numb", "panic", "rage", "teary", "wail"] },
    { id: 'police', label: '경관 · 경찰 조끼+모자', group: 'support', preset: 'police', scale: 0.62, bottom: 1.02, thumb: charThumb('police'), exprs: ["numb", "smile"] },
    { id: 'wife_v2', label: '아내 · 무인매장(새)', group: 'support', preset: 'wife_v2', scale: 0.78, bottom: 1.02, thumb: charThumb('wife_v2'), exprs: ["still"] },
    { id: 'wj_20s_delivery__delivery', label: '20대 배달 · 배달', group: 'support', preset: 'wj_20s_delivery__delivery', scale: 1.19, bottom: 1.24, thumb: charThumb('wj_20s_delivery__delivery'), exprs: [] },
    { id: 'wj_50s_taxi__taxi', label: '50대 택시 · 택시', group: 'support', preset: 'wj_50s_taxi__taxi', scale: 1.19, bottom: 1.24, thumb: charThumb('wj_50s_taxi__taxi'), exprs: ["exhausted"] },
  ];
  function presetById(id) {
    for (var k = 0; k < CHAR_PRESETS.length; k++) {
      if (CHAR_PRESETS[k].id === id) return CHAR_PRESETS[k];
    }
    return CHAR_PRESETS[0];
  }
  function presetFrames(id) {
    return Object.assign({}, presetById(id).frames || {});
  }
  function presetLabel(id) {
    return id === 'none' ? '캐릭터 없음' : presetById(id).label;
  }
  /* 카드·오른쪽 미리보기에 쓰는 그림 — 태블릿 77종 프리셋(preset)은 경량 WebP 썸네일, 웹 전용 기존 프리셋은 frames.base */
  function presetThumbOf(p) {
    if (!p) return '';
    if (p.preset) return p.thumb || charThumb(p.preset);
    return p.thumb || (p.frames && p.frames.base) || '';
  }
  function presetGroup(p) { return p && p.group === 'support' ? 'support' : 'lead'; }
  var CHAR_TAB_LABELS = { lead: '주인공', support: '조연' };
  var charTab = 'lead';   // 현재 캐릭터 탭 — 주인공(lead) / 조연(support) 두 개만
  var charTabLast = { lead: '', support: '' };   // 탭별로 마지막에 고른 캐릭터 기억
  /* ── 🗑️ 캐릭터 프리셋 삭제 (2026-12-21 v3.12.28) ─────────────────────
     · 태블릿 프리셋(p.preset) : 8788 POST /presets/delete 로 실제 삭제(되돌릴 수 있게 .trash 로 이동)
     · 웹 내장 프리셋(preset 없음) : 이 브라우저 목록에서만 숨김(localStorage 'lf.hiddenChars')
     · 숨긴 id 는 localStorage 에 남아 새로고침 후에도 목록에 안 나온다. */
  var CHAR_HIDE_KEY = 'lf.hiddenChars';
  var charHidden = [];
  var charSel = {};   // 체크박스로 고른 캐릭터 프리셋 id → true
  function charHiddenLoad() {
    try {
      var a = JSON.parse(localStorage.getItem(CHAR_HIDE_KEY) || '[]');
      charHidden = (Array.isArray(a) ? a.map(String) : []).filter(function (id) {
        return CHAR_PRESETS.some(function (p) { return p.id === id; });
      });
    } catch (e) { charHidden = []; }
  }
  function charHiddenSave() {
    try { localStorage.setItem(CHAR_HIDE_KEY, JSON.stringify(charHidden)); } catch (e) { /* ignore */ }
  }
  function charHiddenHas(id) { return charHidden.indexOf(id) !== -1; }
  function charHide(id) {
    if (!charHiddenHas(id)) { charHidden.push(id); charHiddenSave(); }
  }
  function charUnhide(id) {
    var i = charHidden.indexOf(id);
    if (i >= 0) { charHidden.splice(i, 1); charHiddenSave(); }
  }
  function charPresetOf(id) {
    for (var i = 0; i < CHAR_PRESETS.length; i++) if (CHAR_PRESETS[i].id === id) return CHAR_PRESETS[i];
    return null;
  }
  /* 목록에 보일 캐릭터인가 — 숨김 목록에 있으면 false, 8788 프리셋 목록에 연결돼 있으면 태블릿에 실재하는 것만 */
  function charVisible(p) {
    if (!p || charHiddenHas(p.id)) return false;
    if (p.preset && PU.connected) {
      for (var i = 0; i < PU.presets.length; i++) if (PU.presets[i].name === p.preset) return true;
      return false;
    }
    return true;
  }
  function charTabCounts() {
    var n = { lead: 0, support: 0 };
    CHAR_PRESETS.forEach(function (p) { if (charVisible(p)) n[presetGroup(p)]++; });
    return n;
  }
  /* 삭제·숨김 뒤 현재 선택 캐릭터가 목록에 없으면 남은 캐릭터(같은 탭 우선)로 바꾼다 */
  function ensureCharSelection() {
    var vis = CHAR_PRESETS.filter(charVisible);
    if (!vis.length || S.charMode === 'custom') return;
    if (vis.some(function (p) { return p.id === (S.charId || 'default'); })) return;
    var sameTab = vis.filter(function (p) { return presetGroup(p) === charTab; })[0];
    var pick = sameTab || vis[0];
    S.charId = pick.id;
    charTab = presetGroup(pick);
    charTabLast[charTab] = pick.id;
  }
  function updateCharBulkUi() {
    var list = CHAR_PRESETS.filter(function (p) { return presetGroup(p) === charTab && charVisible(p); });
    var selN = 0, tabSelN = 0;
    Object.keys(charSel).forEach(function (k) { if (charSel[k] && charVisible(charPresetOf(k))) selN++; });
    list.forEach(function (p) { if (charSel[p.id]) tabSelN++; });
    var all = el('lfCharAll');
    if (all) {
      all.checked = list.length > 0 && tabSelN === list.length;
      all.indeterminate = tabSelN > 0 && tabSelN < list.length;
      all.disabled = list.length === 0;
    }
    var cnt = el('lfCharSelCount'); if (cnt) cnt.textContent = selN + '개 선택';
    var btn = el('lfCharBulkDel');
    if (btn) { btn.disabled = selN === 0; btn.textContent = '🗑️ 선택 삭제 (' + selN + '개)'; }
  }
  /* 장면 표정 선택지 — 그 장면 캐릭터가 실제로 가진 표정 키까지 펼친다.
     (정통 워잭 반곱슬의 cry·withered·mask·angry·shock·hope / 기존 프리셋은 smile·surprise·sad 그대로)
     태블릿 77종 프리셋(exprs 배열)은 실제 표정 키만 [기본]+표정들 로 보여 준다. */
  var EXPR_LABELS = { base: '표정: 기본', base_neutral: '표정: 기본(무표정)', base_smile: '표정: 기본(웃음)',
    smile: '표정: 웃음', surprise: '표정: 놀람', sad: '표정: 억울',
    cry: '표정: 오열', withered: '표정: 절망', mask: '표정: 웃는 가면', angry: '표정: 분노',
    shock: '표정: 충격', hope: '표정: 희망', bitter: '표정: 씁쓸', despair: '표정: 절망', exhausted: '표정: 지침',
    fluster: '표정: 당황', insomnia: '표정: 불면', nervous: '표정: 불안', numb: '표정: 무감각', rage: '표정: 분노',
    teary: '표정: 눈물', dread: '표정: 두려움', expect: '표정: 기대', forced_smile: '표정: 억지 웃음',
    hollow: '표정: 공허', panic: '표정: 패닉', wail: '표정: 통곡', still: '표정: 정지' };
  var EXPR_BASE = ['base', 'smile', 'surprise', 'sad'];
  function exprOptions(pid, cur) {
    var pr = pid && pid !== 'none' ? presetById(pid) : null;
    var opts;
    if (pr && pr.exprs) {
      opts = ['base'];
      pr.exprs.forEach(function (k) {
        if (k !== 'mouth_half' && k !== 'mouth_open' && k !== 'eyes_closed' && opts.indexOf(k) === -1) opts.push(k);
      });
    } else {
      opts = EXPR_BASE.slice();
      if (pr && pr.frames) {
        Object.keys(pr.frames).forEach(function (k) {
          if (EXPR_BASE.indexOf(k) === -1 && k !== 'mouth_half' && k !== 'mouth_open' && k !== 'eyes_closed'
              && opts.indexOf(k) === -1) opts.push(k);
        });
      }
    }
    if (cur && opts.indexOf(cur) === -1) opts.push(cur);
    return opts;
  }

  /* ── 머리 파츠 (assets/wojak/hair/*.png · 720×760 RGBA) ─────────────────
     파츠 캔버스는 기준 프레임(base_hero_ref.png)의 원점 (118,0)에서 1:1로 잘린
     머리 영역이다. 새 주인공 PNG(905×1200)는 그 기준 그림을 축소·회전해 옮긴
     그림이라, 눈 좌표 2점 대응(캔버스 눈 중심 ↔ 주인공 눈 중심)으로 아래
     아핀값(s·rot·tx·ty, 스프라이트 픽셀 기준)을 실측했다 → 렌더 엔진이
     같은 값으로 머리를 얹으면 5벌 모두 눈·이마 위치가 맞는다.
     rot 은 이미지 좌표(y 아래) 기준이라 양수가 시계방향이다.
     렌더 엔진에는 그림 크기가 달라져도 통하도록 **폭 비율**로 환산해 보낸다
     (w = 720×s/905, ax = tx/905, ay = ty/905). */
  /* 2026-12-10: 제작실 머리 선택은 6종 — 기본(원래 머리) · 8:2 가르마 · 아프로 · 리프 펌 · 바가지 · 내림머리.
     댄디·리젠트·(옛)바가지·뽀글·대머리 PNG는 assets/wojak/hair/ 에 그대로 두되 목록에서만 뺐다. */
  var HAIR_STYLES = [
    { id: 'none', label: '기본', file: '' },
    { id: 'orig82', label: '8:2 가르마', file: 'hair_7_orig.png' },
    { id: 'afro', label: '아프로', file: 'hair_8_afro.png' },
    { id: 'leafperm', label: '리프 펌', file: 'hair_9_leafperm.png' },
    { id: 'bowlcut', label: '바가지', file: 'hair_10_bowlcut.png' },
    { id: 'normal', label: '내림머리', file: 'hair_11_normal.png' }
  ];
  var HAIR_XF = {
    default:    { s: 0.818663, rot: -1.0998, tx: 30.359, ty: -8.515 },
    hero_suit:  { s: 0.822681, rot: -1.1480, tx: 28.206, ty: -11.118 },
    hero_shirt: { s: 0.823688, rot: -1.1800, tx: 27.752, ty: -9.951 },
    hero_coat:  { s: 0.820623, rot: -1.1684, tx: 29.398, ty: -8.290 },
    hero_tee:   { s: 0.821018, rot: -1.0180, tx: 29.161, ty: -8.181 },
    hero_bare:  { s: 0.818663, rot: -1.0998, tx: 30.359, ty: -8.515 },
    /* 라운드티는 hero_bare와 같은 대머리 베이스·좌표라 아핀값을 공유한다. */
    hero_roundtee: { s: 0.818663, rot: -1.0998, tx: 30.359, ty: -8.515 }
  };
  var HAIR_REF_W = 905;   // 위 아핀값을 실측한 주인공 PNG 폭(905×1200)
  var HAIR_CANVAS_W = 720;
  function hairUrl(file) {
    return new URL('assets/wojak/hair/' + file, location.href).href;
  }
  function hairStyle(id) {
    for (var k = 0; k < HAIR_STYLES.length; k++) {
      if (HAIR_STYLES[k].id === id) return HAIR_STYLES[k];
    }
    return HAIR_STYLES[0];
  }
  /* 이 캐릭터에 머리 파츠를 얹을 수 있는지 — 주인공 상반신 7벌만 좌표를 실측했다.
     (포즈 4종·오열·조연은 그림이 달라 머리 좌표가 맞지 않으므로 원래 머리 유지) */
  function hairSpec(pid) {
    var hid = S.hairId || 'none';
    if (hid === 'none') return null;
    var st = hairStyle(hid);
    var xf = HAIR_XF[pid];
    if (!st || !st.file || !xf) return null;
    var out = { id: hid, src: hairUrl(st.file), rot: xf.rot,
      w: (HAIR_CANVAS_W * xf.s) / HAIR_REF_W, ax: xf.tx / HAIR_REF_W, ay: xf.ty / HAIR_REF_W };
    if (st.eraseFile) out.erase_src = hairUrl(st.eraseFile);
    return out;
  }

  /* ── 배경 프롬프트 — 한국 웹툰 배경 일러스트 ─────────────── */
  var WEBTOON_STYLE = 'Korean webtoon background illustration, clean crisp line art, cel shaded, ' +
    'detailed anime/webtoon interior or street scene, atmospheric lighting, 16:9 wide angle, empty and uncluttered, ' +
    'no characters, no people, all signboards and posters are blank empty rectangles, plain unlabeled packaging, ' +
    'absolutely no text, no letters, no hangul, no watermark';
  function wt(p) {
    p = String(p || '').trim().replace(/,\s*$/, '');
    if (!p) return WEBTOON_STYLE;
    return /webtoon/i.test(p) ? p : p + ', ' + WEBTOON_STYLE;
  }

  var BG_PRESETS = [
    /* file — 태블릿 ~/tablet-render/presets/backgrounds/ 에 올려 둔 공용 배경(2026-12-12). */
    { id: 'cafe', label: '저가 커피 가게', en: 'small cheap Korean takeout coffee shop interior, espresso machine, paper cups, handwritten menu board', bg: 'cafe', file: 'cafe.jpg'},
    { id: 'convenience', label: '편의점', en: 'empty Korean convenience store interior at night, checkout counter, drink fridges, snack shelves, fluorescent light', bg: 'convenience', file: 'convenience.jpg'},
    { id: 'room', label: '원룸', en: 'tiny Korean one-room studio apartment at night, unmade bed, small desk, cluttered boxes, single window', bg: 'room', file: 'room.jpg'},
    { id: 'gosiwon', label: '고시원 복도', en: 'narrow Korean gosiwon hallway with many doors, dim fluorescent light, worn carpet', bg: 'gosiwon', file: 'gosiwon.jpg'},
    { id: 'office', label: '사무실', en: 'Korean office meeting room, desks and chairs, fluorescent lights, closed blinds', bg: 'office', file: 'office.jpg'},
    { id: 'bank', label: '은행 창구', en: 'Korean bank counter interior, glass teller windows, queue rope, atm machine', bg: 'bank', file: 'bank.jpg'},
    { id: 'court', label: '법원', en: 'Korean courtroom interior, wooden benches, judge bench, empty gallery seats', bg: 'court', file: 'court.jpg'},
    { id: 'street', label: '밤거리', en: 'narrow Korean back alley at night, brick walls, power lines, wet asphalt, distant sign lights', bg: 'street', file: 'street.jpg'},
    { id: 'warehouse', label: '물류창고', en: 'cold logistics warehouse interior, tall shelves, stacked boxes, pallet truck', bg: 'warehouse', file: 'warehouse.jpg'},
    { id: 'restaurant', label: '식당', en: 'small Korean soup restaurant interior, plastic tables, kettle, worn posters on the wall', bg: 'restaurant', file: 'restaurant.jpg'},
    { id: 'subway', label: '지하철', en: 'Korean subway platform, tiled walls, empty bench, dark tunnel mouth', bg: 'subway', file: 'subway.jpg'},
    { id: 'hospital', label: '병원 복도', en: 'Korean hospital hallway at night, empty chairs, pale green light, closed doors', bg: 'hospital', file: 'hospital.jpg'},
    /* 직업별 배경 8종 — 2026-12-12 태블릿 presets/backgrounds/ 에 추가(manifest 1.1.0) */
    { id: 'taxi_night', label: '택시 운전석(야간)', en: 'inside a Korean taxi at night in heavy rain, dashboard, steering wheel and meter lit, wet windshield, city lights ahead, no people', bg: 'street', file: 'taxi_night.jpg'},
    { id: 'construction_site', label: '건설 공사 현장', en: 'Korean construction site at dusk, exposed steel frame, blue safety fence, tower crane, rebar bundles, no people', bg: 'warehouse', file: 'construction_site.jpg'},
    { id: 'restaurant_kitchen', label: '식당 주방', en: 'Korean restaurant kitchen, stainless steel counter, gas burner range with pots, exhaust hood, hanging ladles, no people', bg: 'restaurant', file: 'restaurant_kitchen.jpg'},
    { id: 'hair_salon', label: '동네 미용실', en: 'small Korean neighborhood hair salon, row of mirrors with ring lights, black salon chairs, shampoo basin, no people', bg: 'cafe', file: 'hair_salon.jpg'},
    { id: 'factory_line', label: '공장·물류 작업장', en: 'Korean factory and logistics warehouse floor at night, pallets of boxes, tall shelving racks, work lamps, forklift, no people', bg: 'warehouse', file: 'factory_line.jpg'},
    { id: 'pcbang_counter', label: 'PC방 카운터(야간)', en: 'Korean PC bang internet cafe at night, front counter, rows of glowing monitors, black gaming chairs, dim lights, no people', bg: 'convenience', file: 'pcbang_counter.jpg'},
    { id: 'chicken_hof', label: '치킨·호프집 홀(야간)', en: 'small Korean chicken and beer hof hall at night, wooden tables, warm pendant lamps, beer tap counter, no people', bg: 'restaurant', file: 'chicken_hof.jpg'},
    { id: 'delivery_alley', label: '배달 골목(비 오는 밤)', en: 'first person view from a delivery motorcycle in a rainy Korean alley at night, wet asphalt reflecting neon signs, handlebars and phone mount, no people', bg: 'street', file: 'delivery_alley.jpg'},
    { id: 'none', label: '단색 배경', en: '' }
  ];

  /* 공용 소품·UI 61종 — 태블릿 ~/tablet-render/presets/props/ 의 manifest 1.3.0 과 1:1 대응.
     file 은 그 폴더의 PNG 이름이다. (렌더 job 의 scene 화이트리스트에 overlay 가 아직 없어
     선택 UI 대신 목록만 둔다 — 엔진이 overlay 를 받게 되면 장면별 소품 선택을 붙인다.) */
  var PROP_PRESETS = [
    { file: 'prop_envelope_docs.png', label: '봉투·서류 묶음', use: '서류 제출·고지서·계약' },
    { file: 'prop_calculator.png', label: '계산기', use: '원가·손익 계산' },
    { file: 'prop_receipt.png', label: '영수증·카드전표', use: '결제·매출 확인' },
    { file: 'prop_phone.png', label: '휴대폰(기기)', use: '전화·문자·앱 화면' },
    { file: 'prop_cash_coins.png', label: '지폐·동전 묶음', use: '현금·자본금·매출' },
    { file: 'prop_paper_cup.png', label: '종이컵', use: '카페·커피 판매' },
    { file: 'prop_coffee_beans.png', label: '원두 봉지', use: '원두·재료·매입' },
    { file: 'prop_syrup_bottle.png', label: '시럽병', use: '시럽·부재료' },
    { file: 'prop_box.png', label: '박스(초도물량)', use: '초도물량·재고·택배' },
    { file: 'prop_ledger.png', label: '가계부·장부', use: '장부·정산·기록' },
    { file: 'prop_stamp.png', label: '도장', use: '도장·날인·서류 마감' },
    { file: 'prop_tape_scissors.png', label: '테이프·가위', use: '포장·개봉' },
    { file: 'prop_trash_bag.png', label: '쓰레기봉투', use: '폐업·정리' },
    { file: 'prop_bank_ui.png', label: '은행 앱 계좌 화면', use: '잔액·지출·대출' },
    { file: 'prop_kakao_ui.png', label: '카톡 대화창 UI', use: '카드값·독촉·연락' },
    { file: 'prop_chart_ui.png', label: '코인 하락 차트 UI', use: '코인·주식 손실' },
    { file: 'prop_credit_card.png', label: '신용카드', use: '결제·카드값' },
    { file: 'prop_contract.png', label: '계약서·도장', use: '계약·서명·날인' },
    { file: 'prop_laptop.png', label: '노트북', use: '검색·재택·업무' },
    { file: 'prop_car_key.png', label: '스마트 차키', use: '차량·이사·이동' },
    { file: 'prop_soju_glass.png', label: '소주병·소주잔', use: '술자리·야식' },
    { file: 'prop_cup_ramen.png', label: '컵라면', use: '야식·생활고' },
    { file: 'prop_gimbap.png', label: '삼각김밥', use: '편의점 식사' },
    /* 직업별 소품·UI 8종 — 2026-12-12 추가 */
    { file: 'prop_delivery_helmet_bag.png', label: '배달 헬멧+배달가방', use: '배달 라이더', added: '2026-12-12' },
    { file: 'prop_delivery_call_ui.png', label: '배달콜 수락 카드 UI', use: '배달 주문·콜 수락', added: '2026-12-12' },
    { file: 'prop_safety_helmet_tools.png', label: '안전모+공구 벨트', use: '건설·현장 작업', added: '2026-12-12' },
    { file: 'prop_chef_knife_board.png', label: '식칼+도마', use: '주방·조리', added: '2026-12-12' },
    { file: 'prop_hairdryer_scissors.png', label: '드라이기+미용 가위', use: '미용실·시술', added: '2026-12-12' },
    { file: 'prop_barcode_scanner.png', label: '바코드 스캐너', use: '편의점·마트 계산', added: '2026-12-12' },
    { file: 'prop_stethoscope_chart.png', label: '청진기+진료 차트', use: '병원·진료', added: '2026-12-12' },
    { file: 'prop_taxi_call_ui.png', label: '택시 요금·호출 카드 UI', use: '택시 호출·요금', added: '2026-12-12' },
    /* UI·소품 15종 — 2026-12-12 1차 배치 */
    { file: 'prop_kakaopay_send.png', label: '카카오페이 송금 완료', use: '송금·용돈·생활비 장면', added: '2026-12-12' },
    { file: 'prop_naver_map_route.png', label: '네이버 지도 길찾기', use: '이사·출퇴근·거리 장면', added: '2026-12-12' },
    { file: 'prop_delivery_review_1star.png', label: '배달앱 리뷰 별점 1점', use: '불만·환불·분노 장면', added: '2026-12-12' },
    { file: 'prop_danggeun_chat.png', label: '당근 채팅·선입금 사기 경고', use: '중고거래 사기 장면', added: '2026-12-12' },
    { file: 'prop_loan_result_sms.png', label: '대출 승인/거절 문자', use: '빚·한도·거절 장면', added: '2026-12-12' },
    { file: 'prop_emergency_call.png', label: '112·119 통화 화면', use: '신고·사고·위기 장면', added: '2026-12-12' },
    { file: 'prop_credit_score.png', label: '신용점수 하락', use: '신용 불량·연체 장면', added: '2026-12-12' },
    { file: 'prop_yt_revenue_zero.png', label: '유튜브 스튜디오 수익 0원', use: '수익 0·폐업 장면', added: '2026-12-12' },
    { file: 'prop_job_reject_email.png', label: '이력서 불합격 메일', use: '취업 실패·고지서 장면', added: '2026-12-12' },
    { file: 'prop_tax_arrears_notice.png', label: '건강보험료 체납 고지서', use: '체납·독촉·압류 장면', added: '2026-12-12' },
    { file: 'prop_court_registry.png', label: '법원 등기사항증명서', use: '근저당·가압류 장면', added: '2026-12-12' },
    { file: 'prop_medical_docs.png', label: '진단서·처방전', use: '병원·진단·치료 장면', added: '2026-12-12' },
    { file: 'prop_blackbox_frame.png', label: '블랙박스 정지 화면', use: '사고·목격 장면', added: '2026-12-12' },
    { file: 'prop_cctv_hud.png', label: 'CCTV 녹화 HUD', use: 'CCTV·감시 장면', added: '2026-12-12' },
    { file: 'prop_news_breaking.png', label: '뉴스 속보 자막 바', use: '속보·사건 보도 장면', added: '2026-12-12' }
    , { file: 'prop_coupang_cart.png', label: '쇼핑몰 주문취소·환불 완료', use: '환불·취소·결제 장면', added: '2026-12-12' }
    , { file: 'prop_kakaotalk_blocked.png', label: '메신저 차단·읽지 않음', use: '연락 두절·차단 장면', added: '2026-12-12' }
    , { file: 'prop_stock_crash.png', label: '증시 -68.4% 급락 MTS', use: '주식·투자 손실 장면', added: '2026-12-12' }
    , { file: 'prop_insurance_reject.png', label: '보험금 지급 거절 통보', use: '보험·거절·분쟁 장면', added: '2026-12-12' }
    , { file: 'prop_taxi_receipt.png', label: '심야 택시 영수증·결제 실패', use: '택시·결제 실패 장면', added: '2026-12-12' }
    , { file: 'prop_parttime_pay.png', label: '알바 급여명세서·미지급', use: '임금 체불·알바 장면', added: '2026-12-12' }
    , { file: 'prop_card_limit_over.png', label: '카드 한도초과 승인 거절', use: '한도·결제 거절 장면', added: '2026-12-12' }
    , { file: 'prop_portal_news_comment.png', label: '포털 뉴스 기사+베스트 댓글', use: '보도·여론 장면', added: '2026-12-12' }
    , { file: 'prop_community_post.png', label: '커뮤니티 인기글(조회·추천)', use: '여론·입소문 장면', added: '2026-12-12' }
    , { file: 'prop_police_receipt.png', label: '경찰서 사건사고 사실확인원', use: '신고·수사 장면', added: '2026-12-12' }
    , { file: 'prop_eviction_notice.png', label: '명도·계약해지 내용증명', use: '퇴거·내용증명 장면', added: '2026-12-12' }
    , { file: 'prop_bank_freeze.png', label: '예금 지급정지·압류 통지서', use: '압류·계좌 정지 장면', added: '2026-12-12' }
    , { file: 'prop_voice_record_ui.png', label: '통화녹음 재생 HUD', use: '녹음·증거 장면', added: '2026-12-12' }
    , { file: 'prop_push_alert_stack.png', label: '긴급 푸시 3연속 스택', use: '속보·알림 폭주 장면', added: '2026-12-12' }
    , { file: 'prop_timeline_stamp.png', label: '다큐 사건 날짜 스탬프', use: '사건 시점 표시', added: '2026-12-12' }
    /* UI·소품 15종 — 2026-12-12 3차 배치 */
    , { file: 'prop_toss_account.png', label: '토스 잔고 1,420원 경고', use: '생활고·잔액부족·자동이체 실패', added: '2026-12-12' }
    , { file: 'prop_delivery_delay.png', label: '배달앱 조리 지연·배차 대기 75분', use: '배달 지연·취소·환불', added: '2026-12-12' }
    , { file: 'prop_real_estate_app.png', label: '부동산 매물(보증금 500·월세 65·반지하)', use: '월세·반지하·전세 장면', added: '2026-12-12' }
    , { file: 'prop_kakao_group_chat.png', label: '카톡 단톡방 갈등·퇴장', use: '집단 갈등·회비·손절', added: '2026-12-12' }
    , { file: 'prop_call_missed_12.png', label: '부재중 전화 12통 기록', use: '연락 두절·독촉·미행', added: '2026-12-12' }
    , { file: 'prop_electricity_bill.png', label: '전기요금 미납·단전 예고', use: '체납·단전·공과금', added: '2026-12-12' }
    , { file: 'prop_hospital_bill_receipt.png', label: '병원 진료비 영수증(비급여 고액)', use: '병원비·미납·수술비', added: '2026-12-12' }
    , { file: 'prop_car_repair_quote.png', label: '자동차 정비 견적서 480만 원', use: '수리비·차량 사고·청구', added: '2026-12-12' }
    , { file: 'prop_resignation_letter.png', label: '사직서(서명·날짜·결재란)', use: '퇴사·사직·이직', added: '2026-12-12' }
    , { file: 'prop_iou_contract.png', label: '차용증·지불각서(인감)', use: '빚·차용·변제기일', added: '2026-12-12' }
    , { file: 'prop_court_summons.png', label: '법원 지급명령 정본·소환장', use: '소송·강제집행·법정', added: '2026-12-12' }
    , { file: 'prop_cctv_unavailable.png', label: '관리사무소 CCTV 열람 불가 공고', use: 'CCTV·증거 삭제·열람 거부', added: '2026-12-12' }
    , { file: 'prop_live_chat_window.png', label: '라이브 도배 채팅창(시청자 1.2만)', use: '방송·여론 폭주·도배', added: '2026-12-12' }
    , { file: 'prop_excel_ledger.png', label: '적자 매출 장부 엑셀 시트', use: '매출·적자·폐업 정산', added: '2026-12-12' }
    , { file: 'prop_evidence_stamp.png', label: '증거자료 제1호 봉인 카드', use: '증거·봉인·사건 오버레이', added: '2026-12-12' }
    , { file: 'prop_sms_phishing.png', label: '스미싱 문자(택배 주소지·검찰청 출석요구)', use: '보이스피싱·문자 사기', added: '2026-12-13' }
    , { file: 'prop_alba_chat_fired.png', label: '알바 해고·대타 강요 카톡', use: '무단결근 처리·알바비 미지급', added: '2026-12-13' }
    , { file: 'prop_dating_app_scam.png', label: '데이팅앱 로맨스 스캠 대화', use: '수익 인증·계좌 이체 요구', added: '2026-12-13' }
    , { file: 'prop_bank_transfer_limit.png', label: '이체 한도 초과·보안계좌 정지 팝업', use: '계좌 정지·보이스피싱', added: '2026-12-13' }
    , { file: 'prop_naver_cafe_blacklist.png', label: '동네카페 저격글·댓글 폭주', use: '얼굴 공개·신고 폭주', added: '2026-12-13' }
    , { file: 'prop_flight_canceled.png', label: '항공권 결항·대체편 안내', use: '결항·환불·여행 차질', added: '2026-12-13' }
    , { file: 'prop_tax_refund_zero.png', label: '소득세 추가납부(추징) 고지', use: '추징·환급 0원·납부기한', added: '2026-12-13' }
    , { file: 'prop_labor_complaint.png', label: '노동부 임금체불 진정 접수증', use: '진정서·체불 임금', added: '2026-12-13' }
    , { file: 'prop_lease_contract.png', label: '주택 임대차 계약서', use: '보증금·불리한 특약', added: '2026-12-13' }
    , { file: 'prop_credit_card_bill.png', label: '카드 이용대금 명세서(리볼빙)', use: '리볼빙·연체이자', added: '2026-12-13' }
    , { file: 'prop_notice_closure.png', label: '가게 폐업·임대 안내문', use: '폐업 공지·임대 문의', added: '2026-12-13' }
    , { file: 'prop_police_notice_poster.png', label: '아파트 도난·주의 안내문', use: '현관 절도·CCTV 공고', added: '2026-12-13' }
    , { file: 'prop_doorcam_ui.png', label: '현관 도어캠 녹화 UI', use: '방문자 감지·타임라인', added: '2026-12-13' }
    , { file: 'prop_search_autocomplete.png', label: '포털 검색 자동완성·연관검색어', use: '사기 조회·검색 장면', added: '2026-12-13' }
    , { file: 'prop_quote_caption_card.png', label: '다큐 증언 인용 카드', use: '진술·증언 오버레이', added: '2026-12-13' }
    , { file: 'prop_mobile_banking_loan.png', label: '모바일 대출 한도·고금리 실행', use: '연 19.9% 법정 최고금리·320만원', added: '2026-12-13' }
    , { file: 'prop_delivery_review_reply.png', label: '배달앱 리뷰 테러 vs 사장님 답글', use: '평점 1.0·1점 112건 공방', added: '2026-12-13' }
    , { file: 'prop_naver_band_notice.png', label: '밴드 공지·회비 미납자 저격', use: '6개월 미납 명단·자동 강퇴', added: '2026-12-13' }
    , { file: 'prop_kakao_gift_cancel.png', label: '메신저 선물 취소·환불 요구 읽씹', use: '선물 취소 불가·3만원 환불 요구', added: '2026-12-13' }
    , { file: 'prop_coupang_rocket_late.png', label: '택배 분실·오배송 고객센터 채팅', use: '배송완료 허위·재배송 거부', added: '2026-12-13' }
    , { file: 'prop_spam_block_list.png', label: '스팸·독촉 전화 차단 기록', use: '이번 달 47건·자동 차단 토글', added: '2026-12-13' }
    , { file: 'prop_gas_bill_arrears.png', label: '도시가스 미납·공급중단 예고', use: '누적 148,640원·12.18 중단', added: '2026-12-13' }
    , { file: 'prop_divorce_agreement.png', label: '협의이혼·재산분할 합의서', use: '순재산 2.58억 50:50·양육비', added: '2026-12-13' }
    , { file: 'prop_pawn_shop_receipt.png', label: '전당포 물품 보관증·대출 약정서', use: '금반지 3돈·월 3.5%·만기', added: '2026-12-13' }
    , { file: 'prop_traffic_fine_notice.png', label: '교통법규 위반 과태료 통지서', use: '신호위반 6만원·사전감경', added: '2026-12-13' }
    , { file: 'prop_incident_report_form.png', label: '직장 내 고충 사실확인 요청서', use: '괴롭힘 신고·자료 보존 요청', added: '2026-12-13' }
    , { file: 'prop_store_sale_sign.png', label: '상가 급매·권리금 없음 전단', use: '1층 24평·건물주 직거래', added: '2026-12-13' }
    , { file: 'prop_youtube_strike_alert.png', label: '유튜브 저작권 경고·수익중지', use: 'Content ID 클레임·경고 1회', added: '2026-12-13' }
    , { file: 'prop_bank_transaction_log.png', label: '은행 거래내역서 의심 이체', use: '3분내 830만원·지급정지 안내', added: '2026-12-13' }
    , { file: 'prop_interview_lower_third.png', label: '제보자 인터뷰 하단 자막 바', use: '음성 변조 배지·오버레이', added: '2026-12-13' }
  ];

  /* 장면 대사·스토리 문맥 → 그 장소의 웹툰 배경 프롬프트 (앞에서부터 먼저 맞는 규칙) */
  var STORY_SCENES = [
    { re: /(편의점|야간 ?알바|진열|도시락|삼각김밥|컵라면|유통기한)/, en: 'empty Korean convenience store interior at night, checkout counter, drink fridges, snack shelves, fluorescent light' , bg: 'convenience' },
    { re: /(커피|카페|매장|손님|창업|사장|에스프레소)/, en: 'small cheap Korean takeout coffee shop interior, espresso machine, paper cups, handwritten menu board' , bg: 'cafe' },
    { re: /(고시원|복도|원룸텔|월세방)/, en: 'narrow Korean gosiwon hallway with many doors, dim fluorescent light, worn carpet' , bg: 'gosiwon' },
    { re: /(원룸|자취|월세|전세|집주인|보증금|방세)/, en: 'tiny Korean one-room studio apartment at night, unmade bed, small desk, cluttered boxes, single window' , bg: 'room' },
    { re: /(은행|대출|계좌|이자|연체|신용|통장|atm)/, en: 'Korean bank counter interior, glass teller windows, queue rope, atm machine' , bg: 'bank' },
    { re: /(법원|판결|소송|변호사|고소|재판|구치소|교도소)/, en: 'Korean courtroom interior, wooden benches, judge bench, empty gallery seats' , bg: 'court' },
    { re: /(회사|사무실|부서|과장|팀장|퇴사|구조조정|회의|본사)/, en: 'Korean office meeting room, long table, documents, fluorescent lights, closed blinds' , bg: 'office' },
    { re: /(창고|물류|상하차|센터|택배|지게차|박스)/, en: 'cold logistics warehouse interior, tall shelves, stacked boxes, pallet truck' , bg: 'warehouse' },
    { re: /(배달|라이더|오토바이|퀵서비스|대리운전)/, en: 'first person view from a delivery motorcycle in a rainy Korean alley at night, wet asphalt reflecting neon signs, handlebars and phone mount, no people', bg: 'delivery_alley' },
    { re: /(식당|국밥|포차|술집|음식|배달|라면|혼밥)/, en: 'small Korean soup restaurant interior, plastic tables, kettle, worn posters on the wall' , bg: 'restaurant' },
    { re: /(지하철|버스|환승|출근|퇴근|막차)/, en: 'Korean subway platform, tiled walls, empty bench, dark tunnel mouth' , bg: 'subway' },
    { re: /(병원|응급|진료|수술|약|입원)/, en: 'Korean hospital hallway at night, empty chairs, pale green light, closed doors' , bg: 'hospital' },
    { re: /(피시방|pc방|게임|오락실)/, en: 'Korean PC bang internet cafe at night, front counter, rows of glowing monitors, black gaming chairs, dim lights, no people', bg: 'pcbang_counter'},
    { re: /(노래방|코인노래|가라오케)/, en: 'Korean karaoke room, worn sofa, microphone on the table, neon light', bg: 'cafe'},
    { re: /(주차장|주차|차안|운전|택시|대리)/, en: 'inside a Korean taxi at night in heavy rain, dashboard, steering wheel and meter lit, wet windshield, city lights ahead, no people', bg: 'taxi_night'},
    { re: /(추탑|옥탑|빌라|아파트|이사|이삿짐)/, en: 'old Korean apartment living room with moving boxes, worn sofa, single window', bg: 'room'},
    { re: /(골목|거리|가로등|편의점 앞|밤거리)/, en: 'narrow Korean back alley at night, brick walls, power lines, wet asphalt, distant sign lights', bg: 'room'},
    { re: /(한강|다리|교량|강변)/, en: 'Han river bridge at night, metal railing, distant city lights, dark water', bg: 'street'},
    { re: /(경찰|파출소|신고|조사|경찰서)/, en: 'Korean police station lobby, counter, plastic chairs, fluorescent light', bg: 'court'},
    { re: /(장례|장례식장|상주|떠났|저세상)/, en: 'Korean funeral hall interior, white chrysanthemum flowers, wooden floor, empty chairs', bg: 'hospital'},
    { re: /(시장|마트|전통시장|상인)/, en: 'Korean traditional market alley at dawn, closed shutters, awnings, crates', bg: 'street'},
    { re: /(학교|교실|학원|고등학교|대학)/, en: 'Korean high school classroom, rows of desks, blackboard, afternoon light', bg: 'office'},
    { re: /(공장|건설|공사|야근|현장)/, en: 'Korean construction site at dusk, exposed steel frame, blue safety fence, tower crane, rebar bundles, no people', bg: 'construction_site'},
    { re: /(주방|조리|칼질|설거지|가스레인지)/, en: 'Korean restaurant kitchen, stainless steel counter, gas burner range with pots, exhaust hood, hanging ladles, no people', bg: 'restaurant_kitchen'},
    { re: /(미용실|이발|헤어|파마|염색)/, en: 'small Korean neighborhood hair salon, row of mirrors with ring lights, black salon chairs, shampoo basin, no people', bg: 'hair_salon'},
    { re: /(치킨|호프|생맥|맥주|야식)/, en: 'small Korean chicken and beer hof hall at night, wooden tables, warm pendant lamps, beer tap counter, no people', bg: 'chicken_hof'},
    { re: /(독촉|전화|문자|사채|빚|연락)/, en: 'cramped Korean office desk with scattered papers and an old phone, dim lamp', bg: 'office'},
    { re: /(집|거실|부엌|엄마|아내|가족)/, en: 'old Korean apartment living room, worn sofa, small television, warm lamp' , bg: 'room' },
    { re: /(부동산|중개|계약서|등기)/, en: 'small Korean real estate office, desk, papers, wall covered with listings', bg: 'office'}
  ];
  function storyMatch(text) {
    var t = String(text || '');
    for (var k = 0; k < STORY_SCENES.length; k++) {
      if (STORY_SCENES[k].re.test(t)) return STORY_SCENES[k];
    }
    return null;
  }
  function storyPrompt(text) {
    var hit = storyMatch(text);
    return hit ? wt(hit.en) : '';
  }

  var VOICES = [
    { id: 'ko-KR-Chirp3-HD-Algenib', label: 'Algenib · 슬픔 묻은 중저음 (롱폼 기본 · 1.1배속)', short: '화자: Algenib 주인공' },
    { id: 'ko-KR-Chirp3-HD-Charon', label: 'Charon · 더 낮은 남성', short: '화자: Charon 낮은 남성' },
    { id: 'ko-KR-Chirp3-HD-Enceladus', label: 'Enceladus · 차분한 남성', short: '화자: Enceladus 차분' },
    { id: 'ko-KR-Chirp3-HD-Puck', label: 'Puck · 밝은 남성', short: '화자: Puck 빌런' },
    { id: 'ko-KR-Chirp3-HD-Aoede', label: 'Aoede · 여성', short: '화자: Aoede 여성' },
    { id: 'ko-KR-Chirp3-HD-Kore', label: 'Kore · 여성', short: '화자: Kore 여성' }
  ];

  /* 🔊 확정 TTS 프리셋 (2026-12-12 확정) — 태블릿 롱폼 엔진 ~/tablet-render/engine/tts_presets.json 과 1:1.
     엔진이 이 이름 하나로 모델(gemini-3.8-flash-tts)·보이스·연기 지침·1.25배속·무음 0.55초 상한을 한 번에 적용한다.
     off 면 예전처럼 아래 Google Cloud 화자로 1.1배속 낭독한다. */
  var TTS_PRESETS = [
    { id: 'xgoback_main', label: 'Algenib 1.25x · 메인 (썰 톤 · 기본)', short: 'TTS 메인 Algenib 1.25x' },
    { id: 'xgoback_save', label: 'Fenrir 1.25x · 세이브 (백업)', short: 'TTS 세이브 Fenrir 1.25x' },
    { id: 'blend_baeksutal', label: '블렌드 음색 (목소리 Puck · 백수탈식 연기 톤 · Puck 단독 Seed-VC 변환)', short: 'TTS Puck · 백수탈 연기 톤' },
    { id: 'case404_main', label: 'Rasalgethi 1.0x · 케이스 404 (미스터리·미제사건 실화 다큐)', short: 'TTS 케이스 404 Rasalgethi' },
    { id: 'off', label: '기존 기본 음성 (Cloud Chirp3-HD 화자 · 1.1배속)', short: 'TTS 기존 화자 1.1배속' }
  ];
  var DEFAULT_TTS_PRESET = 'xgoback_main';

  function ttsPresetById(id) {
    for (var i = 0; i < TTS_PRESETS.length; i++) if (TTS_PRESETS[i].id === id) return TTS_PRESETS[i];
    return TTS_PRESETS[0];
  }
  function ttsPresetHint(id) {
    if (id === 'off') return '예전 방식 — 아래에서 고른 Google Cloud 화자로 1.1배속 낭독합니다.';
    if (id === 'blend_baeksutal') return 'Puck이 백수탈식 연기 톤(지치고 체념한 듯 빠르게)으로 낭독 → Puck 참고 음성 단독 Seed-VC 변환. 태희님 PC 서버(7861)가 켜져 있어야 함.';
    if (id === 'case404_main') return '케이스 404 확정 톤 — Rasalgethi(gemini-2.5-flash-preview-tts)가 진실을 추적하는 다큐 앵커 톤으로 읽고 → 긴 무음 0.55초 상한 · 배속 1.0(원속도). 아래 화자 선택은 이 프리셋이 대신합니다(장면별 조연 목소리는 그대로).';
    return '확정 톤 — 자연 속도로 읽고 → 긴 무음 0.55초 상한 → 1.25배속. 아래 화자 선택은 이 프리셋이 대신합니다(장면별 조연 목소리는 그대로).';
  }
  /* 채널 프리셋 — TTS 프리셋이 채널 규격을 정한다: 케이스 404 는 channel c404, 나머지는 엑스의 고백(jp) */
  function lfJobChannel() {
    return (S.ttsPreset || DEFAULT_TTS_PRESET) === 'case404_main' ? 'c404' : 'jp';
  }
  function syncTtsPresetUi() {
    if (!root) return;
    var sel = el('lfTtsPreset');
    if (!sel) return;
    if (!S.ttsPreset) S.ttsPreset = DEFAULT_TTS_PRESET;
    sel.value = ttsPresetById(S.ttsPreset).id;
    var hint = el('lfTtsPresetHint');
    if (hint) hint.textContent = ttsPresetHint(sel.value);
    var v = el('lfVoice');
    if (v) {
      var on = sel.value !== 'off';
      v.disabled = on;
      v.style.opacity = on ? '0.45' : '';
      v.title = on ? '확정 TTS 프리셋이 켜져 있어 이 화자는 쓰이지 않습니다.' : '';
    }
  }

  /* 기본 BGM 은 어두운 썰 톤만 — 신나는·코믹·트렌디 곡은 목록에서 뺐다. */
  var BGM_OPTIONS = [
    { id: 'the_last_message', label: '어두운 피아노 · The Last Message (기본)' },
    { id: 'starry_winter_night_3', label: '고요 · Starry Winter Night 3' },
    { id: 'singularity', label: '무거운 긴장 · Singularity' },
    { id: 'none', label: 'BGM 없음' }
  ];

  var DEFAULT_TTS_STYLE = '30대 후반 한국인 남성이 인생의 큰 실패를 겪고 난 뒤, 깊은 중저음 목소리에 참았던 슬픔과 허탈함, 씁쓸함이 짙게 묻어나는 톤으로 담담하게 독백하듯 말하세요';

  var SFX_OPTIONS = [
    { id: '', label: '현장음: 없음' },
    { id: 'crowd', label: '현장음: 손님 웅성웅성' },
    { id: 'fry', label: '현장음: 튀김 지글지글' },
    { id: 'phone_ring', label: '현장음: 전화 연결음' },
    { id: 'msg', label: '현장음: 톡 알림음' },
    { id: 'sizzle', label: '현장음: 고기 굽는 소리(실사)' },
    { id: 'sizzle_alt_pan', label: '현장음: 프라이팬 지글(대체)' },
    { id: 'charcoal', label: '현장음: 참숯 타는 소리' },
    { id: 'charcoal_alt_crackle', label: '현장음: 숯 타닥(대체)' },
    { id: 'crowd_ep03', label: '현장음: 홀 웅성거림(실사 10초)' },
    { id: 'pos', label: '현장음: 포스기·영수증 출력' },
    { id: 'pos_key', label: '현장음: 바코드 스캔 삐' },
    { id: 'calculator', label: '현장음: 계산기 키 연타' },
    { id: 'knife', label: '현장음: 도마 칼질' },
    { id: 'dishes', label: '현장음: 접시·커트러리' },
    { id: 'door_bell', label: '현장음: 가게 문 종' },
    { id: 'shutter', label: '현장음: 철제 셔터 내리기' },
    { id: 'kakao', label: '현장음: 카톡 알림' },
    { id: 'paper', label: '현장음: 서류·영수증 넘김' },
    { id: 'pen', label: '현장음: 펜 필기' },
    { id: 'vinyl', label: '현장음: 비닐 포장' },
    { id: 'espresso_pour', label: '4편: 에스프레소 추출·머신' },
    { id: 'steam_milk', label: '4편: 스팀 우유 데우기' },
    { id: 'ice_scoop', label: '4편: 얼음 퍼담기' },
    { id: 'cup_stack', label: '4편: 종이컵 쌓기' },
    { id: 'lid_click', label: '4편: 컵 뚜껑 딸깍' },
    { id: 'grinder', label: '4편: 원두 그라인더' },
    { id: 'card_reader', label: '4편: 카드단말 승인음' },
    { id: 'box_drop', label: '4편: 박스 내려놓기' },
    { id: 'tape_rip', label: '4편: 포장 테이프 뜯기' },
    { id: 'delivery_alert', label: '4편: 배달앱 주문 알림' },
    { id: 'fridge_hum', label: '4편: 냉장·제빙기 저음' },
    { id: 'street_commercial', label: '4편: 상가 골목 ambience' },
    { id: 'espresso_alt_machine', label: '4편: 에스프레소 대체(다른 머신)' },
    { id: 'ice_scoop_alt_bar', label: '4편: 얼음 퍼담기 대체(바)' },
    { id: 'steam_milk_alt_wand', label: '4편: 스팀 대체(실제 스티밍)' },
    { id: 'box_drop_alt_single', label: '4편: 박스 단발 대체' },
    { id: 'tape_rip_alt_strip', label: '4편: 테이프 길게 대체' },
    /* 실사운드(CC0 실제 녹음) — 2026-12-12 태블릿 engine/sfx/ 에 추가 */
    { id: 'door_open_close', label: '실사운드: 문 열고 닫기' },
    { id: 'phone_vibrate', label: '실사운드: 휴대폰 진동(테이블)' },
    { id: 'keyboard_typing', label: '실사운드: 키보드 타자' },
    { id: 'paper_flip', label: '실사운드: 서류 장 넘김' },
    { id: 'glass_clink', label: '실사운드: 유리잔 부딪힘(건배)' },
    { id: 'footsteps_hallway', label: '실사운드: 복도 발소리' },
    { id: 'rain_night', label: '실사운드: 밤 비' },
    { id: 'traffic_city', label: '실사운드: 도심 차소리' },
    { id: 'subway_train', label: '실사운드: 지하철 진입' },
    { id: 'cafe_ambience', label: '실사운드: 카페 소음' },
    { id: 'office_ambience', label: '실사운드: 사무실 소음' },
    { id: 'hospital_monitor', label: '실사운드: 병원 모니터' },
    /* 실사운드 2차(CC0 실제 녹음) — 2026-12-12 태블릿 engine/sfx/ 에 추가 */
    { id: 'door_knock', label: '실사운드: 문 노크' },
    { id: 'alarm_clock', label: '실사운드: 아침 알람 시계' },
    { id: 'clock_tick', label: '실사운드: 시계 초침 똑딱' },
    { id: 'coin_drop', label: '실사운드: 동전 떨어지는 소리' },
    { id: 'card_swipe', label: '실사운드: 카드 결제 태그' },
    { id: 'mouse_click', label: '실사운드: 마우스 클릭' },
    { id: 'water_pour', label: '실사운드: 물 따르기' },
    { id: 'key_jingle', label: '실사운드: 열쇠 쨍그랑' },
    { id: 'zipper', label: '실사운드: 지퍼' },
    { id: 'camera_shutter', label: '실사운드: 카메라 셔터' },
    { id: 'car_start', label: '실사운드: 자동차 시동' },
    { id: 'thunder', label: '실사운드: 천둥' },
    { id: 'wind_night', label: '실사운드: 밤바람' },
    { id: 'crowd_murmur', label: '실사운드: 사람들 웅성거림' },
    { id: 'restaurant_ambience', label: '실사운드: 식당 소음' },
    { id: 'police_siren', label: '실사운드: 먼 사이렌' },
    { id: 'heartbeat_real', label: '실사운드: 심장 박동(실제)' },
    { id: 'sigh', label: '실사운드: 한숨' },
    /* 실사운드 3차(CC0 실제 녹음) — 2026-12-12 태블릿 engine/sfx/ 에 추가 · 직업별 현장음 */
    { id: 'motorcycle_delivery', label: '실사운드: 배달 오토바이 주행' },
    { id: 'car_turn_signal', label: '실사운드: 자동차 깜빡이(운전석)' },
    { id: 'taxi_meter_beep', label: '실사운드: 택시 미터기·영수증' },
    { id: 'kitchen_chopping', label: '실사운드: 도마 칼질' },
    { id: 'frying_pan_sizzle', label: '실사운드: 기름 튀김 지글' },
    { id: 'espresso_machine', label: '실사운드: 카페 에스프레소 머신' },
    { id: 'construction_drill', label: '실사운드: 전동 드릴' },
    { id: 'hammer_nail', label: '실사운드: 망치 못질' },
    { id: 'factory_machinery', label: '실사운드: 공장 기계음' },
    { id: 'pallet_jack', label: '실사운드: 물류 대차 끄는 소리' },
    { id: 'hair_dryer', label: '실사운드: 미용실 드라이기' },
    { id: 'scissors_snip', label: '실사운드: 가위질' },
    { id: 'cash_register', label: '실사운드: 계산대·포스기' },
    { id: 'office_printer', label: '실사운드: 사무실 프린터' },
    { id: 'gavel_court', label: '실사운드: 법정 판사봉' },
    { id: 'paper_tear', label: '실사운드: 종이·계약서 찢기' },
    { id: 'stamp_hit', label: '실사운드: 도장 찍기' },
    { id: 'pen_scribble', label: '실사운드: 볼펜 사인' },
    { id: 'phone_dialing', label: '실사운드: 전화 발신음' },
    { id: 'phone_hangup', label: '실사운드: 통화 끊김음' },
    { id: 'doorbell_home', label: '실사운드: 현관 초인종' },
    { id: 'door_lock', label: '실사운드: 도어락 잠금' },
    { id: 'elevator_ding', label: '실사운드: 엘리베이터 도착' },
    { id: 'car_door_slam', label: '실사운드: 자동차 문 닫기' },
    { id: 'applause_crowd', label: '실사운드: 박수·환호' },
    { id: 'crickets_night', label: '실사운드: 밤 풀벌레' },
    { id: 'sniffle_cry', label: '실사운드: 흐느끼는 울음' },
    { id: 'gasp_shock', label: '실사운드: 놀라 숨 들이켜기' },
    /* 실사운드 4차(CC0 실제 녹음) — 2026-12-12 태블릿 engine/sfx/ 에 추가 · 직업별·생활음 12종 */
    { id: 'atm_beep', label: '실사운드: ATM 키패드 비프' },
    { id: 'receipt_print', label: '실사운드: 영수증 프린터' },
    { id: 'barcode_scan', label: '실사운드: 바코드 스캔' },
    { id: 'light_switch', label: '실사운드: 전등 스위치' },
    { id: 'drawer_open', label: '실사운드: 서랍 열기' },
    { id: 'cup_place', label: '실사운드: 컵 내려놓기' },
    { id: 'boiling_water', label: '실사운드: 물 끓는 소리' },
    { id: 'dishes_sink', label: '실사운드: 싱크대 설거지' },
    { id: 'tv_static', label: '실사운드: TV 지직거림' },
    { id: 'bus_stop', label: '실사운드: 버스 정류장·버스 진입' },
    { id: 'dog_bark', label: '실사운드: 개 짖는 소리' },
    { id: 'coffee_pour', label: '실사운드: 커피 따르기' },
    /* 실사운드 20종 — 2026-12-12 5차 배치(생활·사건 현장음) */
    { id: 'doorlock_beep_open', label: '실사운드: 현관 도어락 비프·열림' },
    { id: 'msg_burst', label: '실사운드: 메시지 연속 알림(3연속)' },
    { id: 'phone_unlock', label: '실사운드: 휴대폰 잠금 해제음' },
    { id: 'paper_crumple', label: '실사운드: 종이 구겨 버리기' },
    { id: 'pen_click', label: '실사운드: 볼펜 클릭·노크' },
    { id: 'glass_break', label: '실사운드: 유리 깨짐' },
    { id: 'car_horn', label: '실사운드: 자동차 경적' },
    { id: 'tire_screech', label: '실사운드: 급제동 타이어' },
    { id: 'car_alarm', label: '실사운드: 자동차 경보음' },
    { id: 'fire_alarm', label: '실사운드: 화재경보 벨' },
    { id: 'ambulance_siren', label: '실사운드: 구급차 사이렌' },
    { id: 'police_radio', label: '실사운드: 무전기 지직' },
    { id: 'elevator_door', label: '실사운드: 엘리베이터 문 열림' },
    { id: 'door_slam', label: '실사운드: 문 쾅 닫기' },
    { id: 'fluorescent_buzz', label: '실사운드: 형광등 지직' },
    { id: 'water_drip', label: '실사운드: 물방울 떨어짐' },
    { id: 'fridge_door', label: '실사운드: 냉장고 문 여닫기' },
    { id: 'washing_machine', label: '실사운드: 세탁기 작동' },
    { id: 'can_open', label: '실사운드: 캔 따기(맥주)' },
    { id: 'heart_flatline', label: '실사운드: 심전도 평탄선' },
    { id: 'subway_brake', label: '실사운드: 지하철 제동 브레이크' },
    { id: 'bus_door_air', label: '실사운드: 버스·열차 공압문 열림' },
    { id: 'crosswalk_signal', label: '실사운드: 횡단보도 신호음' },
    { id: 'printer_jam_print', label: '실사운드: 프린터 출력·걸림' },
    { id: 'microwave_ding', label: '실사운드: 전자레인지 완료음' },
    { id: 'kettle_whistle', label: '실사운드: 주전자 끓는 휘파람' },
    { id: 'footsteps_gravel', label: '실사운드: 자갈길 발소리' },
    { id: 'lock_chain', label: '실사운드: 자물쇠·체인 잠금' },
    { id: 'notification_pop', label: '실사운드: 알림 팝(단발)' },
    { id: 'vinyl_static', label: '실사운드: LP 바이닐 잡음' },
    { id: 'wood_creak', label: '실사운드: 나무 바닥 삐걱' },
    { id: 'baby_cry', label: '실사운드: 아기 울음' },
    { id: 'toilet_flush', label: '실사운드: 화장실 변기 물내림' },
    { id: 'bicycle_bell', label: '실사운드: 자전거 벨' },
    { id: 'vending_drop', label: '실사운드: 자판기 동전·캔' },
    { id: 'seatbelt_click', label: '실사운드: 안전벨트 체결' },
    { id: 'windshield_wipers', label: '실사운드: 자동차 와이퍼' },
    { id: 'paper_shredder', label: '실사운드: 문서 파쇄기' },
    { id: 'vacuum_cleaner', label: '실사운드: 청소기' },
    { id: 'plastic_bag_rustle', label: '실사운드: 비닐봉지 바스락' },
    /* 실사운드 20종 — 2026-12-12 3차 배치(교통·가전·사무·거리·생활 현장음) */
    { id: 'elevator_button', label: '실사운드: 엘리베이터 버튼' },
    { id: 'escalator_hum', label: '실사운드: 에스컬레이터 운행음' },
    { id: 'car_engine_fail', label: '실사운드: 시동 실패(차가 안 걸림)' },
    { id: 'motorcycle_pass', label: '실사운드: 오토바이 지나감' },
    { id: 'ice_cubes_glass', label: '실사운드: 얼음 넣은 유리잔' },
    { id: 'suitcase_roll', label: '실사운드: 캐리어 바퀴 끄는 소리' },
    { id: 'stapler_click', label: '실사운드: 스테이플러 찍기' },
    { id: 'tape_rip_box', label: '실사운드: 박스 테이프 뜯기(포장)' },
    { id: 'thunder_distant', label: '실사운드: 먼 천둥' },
    { id: 'pigeon_wings', label: '실사운드: 비둘기 날갯짓' },
    { id: 'cough_throat', label: '실사운드: 기침' },
    { id: 'metal_clank', label: '실사운드: 금속 부딪히는 소리' },
    { id: 'buzzer_wrong', label: '실사운드: 오답·경고 버저' },
    { id: 'store_bell', label: '실사운드: 가게 출입문 종' },
    { id: 'shutter_close', label: '실사운드: 철제 셔터 내리기' },
    { id: 'umbrella_open', label: '실사운드: 우산 펴기' },
    { id: 'rice_cooker_done', label: '실사운드: 밥솥 김이 오르는 소리' },
    { id: 'office_chair_roll', label: '실사운드: 사무실 의자 바퀴' },
    { id: 'sneeze', label: '실사운드: 재채기' },
    { id: 'car_window_down', label: '실사운드: 자동차 창문 내리기' },
    { id: 'atm_cash_dispense', label: '실사운드: ATM 지폐 배출' },
    { id: 'blender_kitchen', label: '실사운드: 주방 블렌더' },
    { id: 'bottle_clink', label: '실사운드: 병 부딪히는 소리(건배)' },
    { id: 'bus_stop_chime', label: '실사운드: 버스 정류장 안내 차임' },
    { id: 'cat_meow', label: '실사운드: 고양이 울음' },
    { id: 'ceiling_fan', label: '실사운드: 천장 선풍기 회전' },
    { id: 'shopping_cart_wheels', label: '실사운드: 마트 카트 바퀴' },
    { id: 'drawer_slam', label: '실사운드: 서랍 닫는 소리' },
    { id: 'door_knock_urgent', label: '실사운드: 급하게 두드리는 노크' },
    { id: 'faucet_running', label: '실사운드: 수돗물 틀어놓기' },
    { id: 'gate_buzz', label: '실사운드: 아파트 인터폰 초인종' },
    { id: 'wine_cork_pop', label: '실사운드: 와인 코르크 따기' },
    { id: 'lighter_flick', label: '실사운드: 라이터 점화' },
    { id: 'matches_strike', label: '실사운드: 성냥 긋기' },
    { id: 'subway_announce_bell', label: '실사운드: 지하철역 안내 차임' },
    { id: 'tire_air_leak', label: '실사운드: 타이어 공기 빠지는 소리' },
    { id: 'toilet_door_lock', label: '실사운드: 화장실 칸 잠금쇠' },
    { id: 'whistle_referee', label: '실사운드: 심판 호루라기' },
    { id: 'toaster_pop', label: '실사운드: 토스터 빵 튀어나옴' },
    { id: 'fan_heater_hum', label: '실사운드: 난방기 팬 소음' },
    { id: 'alarm_clock_digital', label: '실사운드: 디지털 알람시계 울림' },
    { id: 'bell_hotel_desk', label: '실사운드: 호텔 프런트 초인종' },
    { id: 'bicycle_chain', label: '실사운드: 자전거 체인·페달 돌리기' },
    { id: 'car_trunk_slam', label: '실사운드: 자동차 트렁크 닫기' },
    { id: 'coins_clatter', label: '실사운드: 동전 쏟아지는 소리' },
    { id: 'door_hinge_squeak', label: '실사운드: 삐걱거리는 문 경첩' },
    { id: 'dog_whine', label: '실사운드: 강아지 낑낑거림' },
    { id: 'fire_crackle', label: '실사운드: 장작불 타는 소리' },
    { id: 'key_turn_lock', label: '실사운드: 열쇠로 문 잠금 해제' },
    { id: 'rain_heavy_roof', label: '실사운드: 지붕에 쏟아지는 폭우' },
    { id: 'saw_wood', label: '실사운드: 톱으로 나무 켜기' },
    { id: 'spoon_stir_cup', label: '실사운드: 컵에 숟가락 젓기' },
    { id: 'train_horn_distant', label: '실사운드: 기차 기적 소리' },
    { id: 'church_bell', label: '실사운드: 교회 종소리' },
    { id: 'plastic_bottle_crush', label: '실사운드: 페트병 찌그러뜨리기' },
    { id: 'market_ambience', label: '실사운드: 시장·골목 사람들 소음' },
    { id: 'piano_key', label: '실사운드: 피아노 건반 한 음' },
    { id: 'phone_drop_floor', label: '실사운드: 휴대폰 바닥에 떨어뜨리기' },
    { id: 'book_slam', label: '실사운드: 책 탁 덮어 내려놓기' },
    { id: 'wooden_chair_scrape', label: '실사운드: 나무 의자 끄는 소리' }
  ];

  var LS_KEY = 'pickle_longform_v1';

  var S = {
    title: '', topic: '', script: '',
    resolution: '720p', fps: 20, voice: 'ko-KR-Chirp3-HD-Algenib', speed: 1.10,
    /* ⚡ 인코딩 프리셋 · 🧩 중단 캐시/자막만 교체 (태블릿 렌더 · 롱폼은 speed 가 TTS 속도라 encode_speed 로 따로 넘긴다) */
    encodeSpeed: 'hw', baseCache: true, reuseBase: false,
    ttsStyle: DEFAULT_TTS_STYLE, ttsPreset: DEFAULT_TTS_PRESET, bgm: 'the_last_message',
    subtitle: true, charSide: 'right', charScale: 0.62,
    charMode: 'builtin', charId: 'default', hairId: 'none', customFrames: {},
    highlightNumbers: true, autoTtsNumbers: true,
    scenes: [], job: null, polling: null, version: 3
  };

  var root = null;

  /* ── 통신 ──────────────────────────────────────────────── */
  function bridge() {
    return CFG.tabletFunctionUrl || ((CFG.supabaseUrl || '') + '/functions/v1/tablet-bridge');
  }
  function headers() {
    var h = { 'Content-Type': 'application/json' };
    if (CFG.supabaseAnonKey) {
      h.apikey = CFG.supabaseAnonKey;
      h.Authorization = 'Bearer ' + CFG.supabaseAnonKey;
    }
    try {
      var key = localStorage.getItem('pickle_app_key');
      if (key) h['x-app-key'] = key;
    } catch (e) { /* ignore */ }
    return h;
  }
  function jget(url) {
    return fetch(url, { headers: headers(), cache: 'no-store' })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); });
  }
  function jpost(url, body) {
    return fetch(url, { method: 'POST', headers: headers(), body: JSON.stringify(body) })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); });
  }

  /* ── 저장/복원 ─────────────────────────────────────────── */
  function save() {
    try {
      var copy = {
        version: 3,
        title: S.title, topic: S.topic, script: S.script, resolution: S.resolution, fps: S.fps,
        voice: S.voice, speed: S.speed, ttsStyle: S.ttsStyle, ttsPreset: S.ttsPreset || DEFAULT_TTS_PRESET,
        encodeSpeed: S.encodeSpeed || 'hw', baseCache: S.baseCache !== false, reuseBase: !!S.reuseBase,
        bgm: S.bgm, subtitle: S.subtitle, charSide: S.charSide,
        charScale: S.charScale, charMode: S.charMode, charId: S.charId || 'default',
        hairId: S.hairId || 'none',
        highlightNumbers: S.highlightNumbers !== false, autoTtsNumbers: S.autoTtsNumbers !== false,
        customFrames: S.customFrames,
        scenes: S.scenes.map(function (x) {
          return { text: x.text, expression: x.expression, kenburns: x.kenburns, bg: x.bg, prompt: x.prompt, image: x.image, bgsrc: x.bgsrc || '',
            char: x.char || '', side: x.side || '', voice: x.voice || '', sfx: x.sfx || '' };
        })
      };
      localStorage.setItem(LS_KEY, JSON.stringify(copy));
    } catch (e) { /* 용량 초과 등 */ }
  }
  function load() {
    try {
      var raw = localStorage.getItem(LS_KEY);
      if (!raw) return;
      var d = JSON.parse(raw);
      // v1 저장값 마이그레이션 — 예전 기본값(Enceladus · 밝은 BGM)은 새 기본값으로 올린다
      if (!d.version) {
        if (d.voice === 'ko-KR-Chirp3-HD-Enceladus') d.voice = 'ko-KR-Chirp3-HD-Algenib';
        if (['calm_soft_piano', 'lucky7', 'comedy_quirky', 'modern_times'].indexOf(d.bgm) >= 0) d.bgm = 'the_last_message';
        d.version = 2;
      }
      Object.keys(d).forEach(function (k) { if (d[k] != null) S[k] = d[k]; });
      if (!S.charId) S.charId = 'default';
      if (!S.hairId) S.hairId = 'none';
      if (!S.ttsPreset) S.ttsPreset = DEFAULT_TTS_PRESET;
      if (!d.fps) S.fps = 20;
      if (!d.resolution) S.resolution = '720p';
    } catch (e) { /* ignore */ }
  }

  /* ── 유틸 ──────────────────────────────────────────────── */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function toast(msg) {
    var el = root && root.querySelector('.lf-toast');
    if (!el) return;
    el.textContent = msg;
    el.dataset.on = '1';
    clearTimeout(el._t);
    el._t = setTimeout(function () { el.dataset.on = '0'; }, 2600);
  }
  function estMinutes(scenes) {
    var chars = scenes.reduce(function (n, s) { return n + (s.text || '').length; }, 0);
    return Math.max(0.2, chars / 300);
  }
  function fmtDur(m) {
    var sec = Math.round(m * 60);
    return Math.floor(sec / 60) + '분 ' + String(sec % 60).padStart(2, '0') + '초';
  }

  /* ── 장면 나누기 (대본 → 장면) ──────────────────────────── */
  var EXPR_RULES = [
    { re: /(놀라|충격|소름|갑자기|어이|헉|경악|믿을 수 없|날벼락|청천벽력)/, ex: 'surprise' },
    { re: /(억울|울컥|눈물|서럽|절망|막막|한숨|무력|포기|빚|사기|당했|피해)/, ex: 'sad' },
    { re: /(다행|웃|즐겁|좋았|감사|기뻐|희망|해냈|성공)/, ex: 'smile' }
  ];
  function pickExpr(text, i) {
    for (var k = 0; k < EXPR_RULES.length; k++) {
      if (EXPR_RULES[k].re.test(text)) return EXPR_RULES[k].ex;
    }
    return i % 3 === 1 ? 'sad' : 'base';
  }
  function defaultBg(text, i) {
    if (/(커피|카페|매장|가게|손님|창업|사장)/.test(text)) return 'cafe';
    if (/(원룸|자취|월세|전세|집주인|집)/.test(text)) return 'room';
    if (/(은행|대출|계좌|이자|송금|통장)/.test(text)) return 'bank';
    if (/(법원|판결|소송|변호사|고소)/.test(text)) return 'court';
    if (/(회사|사무실|부서|과장|퇴사|구조조정)/.test(text)) return 'office';
    if (/(창고|물류|상하차|센터|택배)/.test(text)) return 'warehouse';
    if (/(식당|밥|음식|배달|라면)/.test(text)) return 'restaurant';
    if (/(지하철|버스|출근|퇴근|거리|골목)/.test(text)) return 'subway';
    if (/(병원|응급|진료|수술)/.test(text)) return 'hospital';
    if (/(고시원|복도|방)/.test(text)) return 'gosiwon';
    return BG_PRESETS[i % 6].id;
  }

  function planScenes(script, count) {
    var text = String(script || '').trim();
    if (!text) return [];
    var parts = text.split(/\n+/).filter(Boolean);
    var sents = [];
    parts.forEach(function (p) {
      p.split(/(?<=[.!?。？！])\s+/).forEach(function (s) {
        s = s.trim();
        if (s) sents.push(s);
      });
    });
    if (!sents.length) return [];
    count = Math.max(1, Math.min(12, count || 6));
    var total = sents.join(' ').length;
    var target = total / count;
    var groups = [], cur = '';
    sents.forEach(function (s) {
      if (cur && (cur.length + s.length) > target * 1.35 && groups.length < count - 1) {
        groups.push(cur.trim());
        cur = s;
      } else {
        cur = cur ? cur + ' ' + s : s;
      }
    });
    if (cur) groups.push(cur.trim());
    return groups.map(function (g, i) {
      var hit = storyMatch(g);
      return {
        text: g, expression: pickExpr(g, i),
        kenburns: ['in', 'right', 'out', 'left'][i % 4],
        bg: (hit && hit.bg) || defaultBg(g, i),
        prompt: hit ? wt(hit.en) : '', image: ''
      };
    });
  }

  /* ── 화면 ──────────────────────────────────────────────── */
  function build() {
    root = document.createElement('div');
    root.className = 'lf-shell';
    root.id = 'longformView';
    root.hidden = true;
    root.innerHTML =
      '<header class="lf-top">' +
        '<button type="button" class="lf-back" data-lf="close">← 나가기</button>' +
        '<h2>🎬 롱폼 제작실</h2>' +
        '<span class="lf-sub">16:9 · 백수탈 스타일</span>' +
        '<span class="lf-spacer"></span>' +
        '<span class="lf-pill" id="lfTablet" data-state="none">태블릿 확인 중…</span>' +
      '</header>' +
      '<div class="lf-body">' +
        '<aside class="lf-left">' +
          '<div class="lf-field"><label>영상 제목</label>' +
            '<input class="lf-in" id="lfTitle" placeholder="예: 1,500원 커피 창업한 점주의 삶" /></div>' +
          '<div class="lf-field"><label>대본</label>' +
            '<textarea class="lf-text" id="lfScript" placeholder="4~6분 분량 대본을 붙여넣으세요. 문장 단위로 장면이 나뉩니다."></textarea>' +
            '<div class="lf-hint">장면 나누기를 누르면 문장을 묶어 장면별 자막·표정·배경을 자동으로 잡습니다.</div></div>' +
          '<div class="lf-field"><label>장면 수</label>' +
            '<div class="lf-row"><select class="lf-select" id="lfCount">' +
              [4, 5, 6, 7, 8, 9, 10, 12].map(function (n) { return '<option value="' + n + '"' + (n === 6 ? ' selected' : '') + '>' + n + '장면</option>'; }).join('') +
            '</select><button type="button" class="lf-btn" data-lf="plan">장면 나누기</button></div></div>' +
          '<div class="lf-field lf-charfield"><label>캐릭터</label>' +
            '<div class="lf-char-tabs" id="lfCharTabs" role="tablist" aria-label="캐릭터 분류">' +
              '<button type="button" class="lf-char-tab on" data-chartab="lead" role="tab" aria-selected="true">주인공 <b id="lfTabLeadN"></b></button>' +
              '<button type="button" class="lf-char-tab" data-chartab="support" role="tab" aria-selected="false">조연 <b id="lfTabSupN"></b></button>' +
            '</div>' +
            '<div class="lf-char-bulk" id="lfCharBulk">' +
              '<label class="lf-char-allwrap" title="이 탭의 캐릭터 전체 선택/해제"><input type="checkbox" id="lfCharAll" /> <span>전체 선택</span></label>' +
              '<span class="lf-char-selcount" id="lfCharSelCount">0개 선택</span>' +
              '<button type="button" class="lf-btn lf-char-bulkdel" id="lfCharBulkDel" data-lf="bulkDelChar" disabled>🗑️ 선택 삭제 (0개)</button>' +
            '</div>' +
            '<div class="lf-char-picker">' +
              '<div class="lf-char-listwrap"><div class="lf-chars" id="lfChars"></div></div>' +
              '<aside class="lf-char-side" id="lfCharSide">' +
                '<div class="lf-char-bigimg" id="lfCharBig"><div class="lf-char-stage" id="lfHairPrev">' +
                  '<img id="lfPrevBase" alt="선택한 캐릭터 미리보기" />' +
                  '<img id="lfPrevHair" alt="" />' +
                '</div></div>' +
                '<div class="lf-char-bigname" id="lfCharBigName"></div>' +
                '<div class="lf-char-bigmeta" id="lfCharBigMeta"></div>' +
                '<div class="lf-hairbox">' +
                  '<div class="lf-hair-head"><span>머리 스타일</span>' +
                    '<span class="lf-hair-note" id="lfHairNote"></span></div>' +
                  '<div class="lf-hair-list" id="lfHairList"></div>' +
                '</div>' +
              '</aside>' +
            '</div>' +
            '<div class="lf-row" style="margin-top:8px">' +
              '<button type="button" class="lf-btn" data-lf="uploadChar">캐릭터 PNG 올리기</button>' +
              '<button type="button" class="lf-btn" data-lf="resetChar">기본으로</button>' +
            '</div>' +
            '<div class="lf-hint">캐릭터를 누르면 그 캐릭터로 렌더합니다. 장면 카드마다 다른 캐릭터·배치·화자를 따로 고를 수 있습니다.</div>' +
            '<details style="margin-top:6px"><summary style="cursor:pointer;font-size:12px;color:#8b98ab">내 PNG · 파츠별 올리기(눈·입·표정)</summary>' +
              '<div id="lfParts" style="margin-top:6px;display:grid;gap:6px"></div></details>' +
            '<details id="lfPU" style="margin-top:6px">' +
              '<summary style="cursor:pointer;font-size:12px;color:#8b98ab">🧩 8788 프리셋 업로더 — 파츠 PNG를 태블릿에 저장</summary>' +
              '<div style="margin-top:8px;display:grid;gap:8px">' +
                '<div class="lf-row" style="gap:6px;align-items:center">' +
                  '<span class="lf-pill" id="lfPUPill" data-state="none">연결 전</span>' +
                  '<button type="button" class="lf-btn" data-lf="puConnect">연결</button>' +
                  '<span style="font-size:11px;color:#5b6779">렌더 서버 주소·태블릿 토큰은 브리지에서 자동</span>' +
                '</div>' +
                '<input class="lf-in" id="lfPUToken" type="password" autocomplete="off" placeholder="태블릿 토큰 (비워 두면 자동 연결 · 넣으면 이 브라우저가 기억)" />' +
                '<div id="lfPUList" style="display:flex;gap:6px;overflow-x:auto;padding:2px 0 4px;min-height:36px"></div>' +
                '<div class="lf-row" style="gap:6px">' +
                  '<input class="lf-in" id="lfPUName" placeholder="프리셋 ID (예: trucker)" style="flex:1" />' +
                  '<input class="lf-in" id="lfPULabel" placeholder="표시 이름" style="flex:1" />' +
                '</div>' +
                '<div class="lf-row" style="gap:6px">' +
                  '<input class="lf-in" id="lfPUScale" type="number" step="0.0001" placeholder="scale 0.62" style="flex:1 1 0;min-width:0" />' +
                  '<input class="lf-in" id="lfPUBottom" type="number" step="0.0001" placeholder="bottom 1.02" style="flex:1 1 0;min-width:0" />' +
                  '<select class="lf-select" id="lfPUSide" style="flex:0 0 78px"><option value="right">오른쪽</option><option value="left">왼쪽</option></select>' +
                '</div>' +
                '<label id="lfPUDrop" style="display:block;border:1.5px dashed #2b3442;border-radius:10px;padding:12px;text-align:center;font-size:12px;color:#8b98ab;cursor:pointer">' +
                  'PNG · WEBP · JPG — 끌어다 놓거나 눌러서 고르기 (여러 개 가능, 투명 PNG 권장)' +
                  '<input type="file" id="lfPUFile" accept="image/png,image/webp,image/jpeg" multiple hidden />' +
                '</label>' +
                '<div id="lfPUFiles" style="display:grid;gap:6px"></div>' +
                '<div class="lf-row" style="gap:6px">' +
                  '<button type="button" class="lf-btn primary" data-lf="puUpload" id="lfPUGo">8788에 저장</button>' +
                  '<button type="button" class="lf-btn" data-lf="puClear">목록 비우기</button>' +
                '</div>' +
                '<div class="lf-hint" id="lfPUMsg">프리셋을 고르면 그 프리셋에 파츠만 더하고, 안 고르면 새 프리셋으로 저장합니다.</div>' +
              '</div>' +
            '</details>' +
          '</div>' +
          '<div class="lf-field"><label>캐릭터 위치·크기</label>' +
            '<div class="lf-row"><select class="lf-select" id="lfSide">' +
              '<option value="right">오른쪽</option><option value="left">왼쪽</option></select>' +
              '<select class="lf-select" id="lfScale">' +
              [['0.50', '작게(50%)'], ['0.62', '보통(62%)'], ['0.72', '크게(72%)']].map(function (x) {
                return '<option value="' + x[0] + '"' + (x[0] === '0.62' ? ' selected' : '') + '>' + x[1] + '</option>';
              }).join('') + '</select></div></div>' +
          '<div class="lf-field"><label>🔊 확정 TTS 프리셋</label>' +
            '<select class="lf-select" id="lfTtsPreset">' + TTS_PRESETS.map(function (p) {
              return '<option value="' + p.id + '">' + p.label + '</option>';
            }).join('') + '</select>' +
            '<div class="lf-hint" id="lfTtsPresetHint">' + ttsPresetHint(DEFAULT_TTS_PRESET) + '</div></div>' +
          '<div class="lf-field"><label>TTS 화자 (Google Cloud Chirp3-HD)</label>' +
            '<select class="lf-select" id="lfVoice">' + VOICES.map(function (v) {
              return '<option value="' + v.id + '">' + v.label + '</option>';
            }).join('') + '</select>' +
            '<div class="lf-hint">확정 TTS 프리셋이 off 일 때만 쓰입니다 — 기본 Algenib · 1.1배속. 프리셋을 고르면 그 목소리·연기 지침이 이 화자를 대신합니다.</div></div>' +
          '<div class="lf-field"><label>해상도 · 프레임 · BGM</label>' +
            '<div class="lf-row"><select class="lf-select" id="lfRes"><option value="720p">1280×720 (기본)</option><option value="1080p">1920×1080</option></select>' +
            '<select class="lf-select" id="lfFps"><option value="20">20fps (기본)</option><option value="30">30fps</option></select>' +
            '<select class="lf-select" id="lfBgm">' + BGM_OPTIONS.map(function (b) {
              return '<option value="' + b.id + '">' + b.label + '</option>';
            }).join('') + '</select></div>' +
            '<div class="lf-hint">720p·20fps면 태블릿 렌더가 가장 빠릅니다. 장면 캐시가 있어 BGM만 바꾼 재렌더는 수 초에 끝납니다.</div></div>' +
          '<div class="lf-field"><label>⚡ 인코딩 속도 (태블릿)</label>' +
            '<div class="lf-row"><select class="lf-select" id="lfEncode">' +
              '<option value="hw">⚡ hw 고속 — 하드웨어 1080p (기본)</option>' +
              '<option value="fast">🏆 fast 고화질 — crf18</option>' +
              '<option value="qc">🔍 qc 검수 — 540p 초고속</option>' +
              '<option value="normal">🛡 normal 기존</option>' +
            '</select></div>' +
            '<label style="display:block;margin-top:6px"><input type="checkbox" id="lfBaseCache" checked /> 🧩 중단 캐시 남기기 (수정 재렌더용)</label>' +
            '<label style="display:block;margin-top:4px"><input type="checkbox" id="lfReuseBase" /> 🔄 자막·제목만 교체 (장면·음성이 같을 때)</label>' +
            '<div class="lf-hint">TTS 말하기 속도(1.1배)는 그대로 — 여기는 영상 인코딩 모드만 고릅니다. 자막만 교체는 캐시가 있을 때만 동작합니다.</div></div>' +
          '<div class="lf-field"><label><input type="checkbox" id="lfSub" checked /> 자막 표시</label>' +
            '<label style="display:block;margin-top:4px"><input type="checkbox" id="lfNum" checked /> 자막 숫자·금액 노란색 강조 · 숫자 한글 발음 자동</label></div>' +
        '</aside>' +
        '<main class="lf-main">' +
          '<div class="lf-toolbar">' +
            '<span class="lf-sum" id="lfSum">장면 없음</span>' +
            '<button type="button" class="lf-btn" data-lf="bgAll">🎨 배경 AI 일괄 생성</button>' +
            '<button type="button" class="lf-btn" data-lf="bgShared" title="미리 만들어 둔 공용 배경(12종)으로 모든 장면을 채웁니다 — 생성 한도 없이 바로 렌더">🖼 공용 배경 일괄</button>' +
            '<button type="button" class="lf-btn" data-lf="addScene">＋ 장면 추가</button>' +
          '</div>' +
          '<div class="lf-scenes" id="lfScenes"></div>' +
          '<div class="lf-result" id="lfResult" hidden>' +
            '<video id="lfVideo" controls playsinline></video>' +
            '<div class="lf-result-bar">' +
              '<a class="lf-btn green" id="lfDownload" download="longform.mp4">⬇ MP4 다운로드</a>' +
              '<a class="lf-btn" id="lfYT" target="_blank" rel="noopener">📤 유튜브 스튜디오 열기</a>' +
              '<button type="button" class="lf-btn" data-lf="copyTitle">제목 복사</button>' +
            '</div>' +
          '</div>' +
          '<footer class="lf-foot">' +
            '<div class="lf-progress"><div class="lf-bar"><i id="lfBar"></i></div>' +
              '<div class="lf-stage" id="lfStage">대본을 넣고 장면을 나눈 뒤 렌더를 누르세요.</div></div>' +
            '<button type="button" class="lf-btn preview" data-lf="preview" id="lfPreview">⚡ 샘플 4장면</button>' +
            '<button type="button" class="lf-btn primary" data-lf="render" id="lfRender">🎬 태블릿으로 렌더</button>' +
          '</footer>' +
        '</main>' +
      '</div>' +
      '<div class="lf-toast" id="lfToast"></div>';
    document.body.appendChild(root);
    bind();
    hydrate();
  }

  function el(id) { return root.querySelector('#' + id); }

  function hydrate() {
    el('lfTitle').value = S.title || '';
    el('lfScript').value = S.script || '';
    el('lfRes').value = S.resolution;
    if (el('lfFps')) el('lfFps').value = String(S.fps || 20);
    if (el('lfEncode')) el('lfEncode').value = S.encodeSpeed || 'hw';
    if (el('lfBaseCache')) el('lfBaseCache').checked = S.baseCache !== false;
    if (el('lfReuseBase')) el('lfReuseBase').checked = !!S.reuseBase;
    el('lfVoice').value = S.voice;
    if (el('lfTtsPreset')) el('lfTtsPreset').value = S.ttsPreset || DEFAULT_TTS_PRESET;
    syncTtsPresetUi();
    el('lfBgm').value = S.bgm;
    el('lfSub').checked = !!S.subtitle;
    if (el('lfNum')) el('lfNum').checked = S.highlightNumbers !== false;
    el('lfSide').value = S.charSide;
    el('lfScale').value = String(S.charScale);
    el('lfCount').value = String(Math.max(4, Math.min(12, S.scenes.length || 6)));
    /* 저장된 캐릭터가 새 77종 목록에 있는지 확인하고 그 캐릭터의 탭을 연다 */
    var savedId = S.charId || 'default';
    var exists = CHAR_PRESETS.some(function (p) { return p.id === savedId && charVisible(p); });
    if (!exists) {
      var visAll = CHAR_PRESETS.filter(charVisible);
      S.charId = savedId = visAll.length ? visAll[0].id : 'default';
    }
    charTab = S.charMode === 'custom' ? 'lead' : presetGroup(presetById(savedId));
    if (S.charMode !== 'custom') charTabLast[charTab] = savedId;
    renderChars();
    renderHair();
    renderParts();
    puInit();
    renderScenes();
  }

  /* 머리 스타일 선택기 — 썸네일 + 캐릭터 위 실제 합성 미리보기 */
  function renderHair() {
    var box = el('lfHairList');
    if (!box) return;
    var cur = S.hairId || 'none';
    box.innerHTML = HAIR_STYLES.map(function (h) {
      var on = h.id === cur;
      var thumb = h.file
        ? '<img src="' + hairUrl(h.file) + '" alt="" loading="lazy" />'
        : '<span class="lf-hair-none">머리</span>';
      return '<button type="button" class="lf-hair' + (on ? ' on' : '') + '" data-hair="' + h.id + '"' +
        ' aria-pressed="' + (on ? 'true' : 'false') + '" title="' + esc(h.label) + '">' +
        thumb + '<span>' + esc(h.label) + '</span></button>';
    }).join('');
    renderHairPreview();
  }

  var _hairPrevSeq = 0;
  var _hairFit = null;
  /* 머리 파츠 합성 오버레이 위치 — 오른쪽 큰 미리보기(#lfPrevBase) 크기에 맞춰 픽셀 스케일 */
  function sizeHairOverlay() {
    if (!_hairFit) return;
    var base = el('lfPrevBase'), hair = el('lfPrevHair');
    if (!base || !hair) return;
    var xf = _hairFit.xf;
    var W = base.clientWidth || 0;
    if (!W) return;
    var k = W / (base.naturalWidth || 905);
    hair.style.width = (720 * k) + 'px';
    hair.style.height = (760 * k) + 'px';
    hair.style.transform = 'translate(' + (xf.tx * k) + 'px,' + (xf.ty * k) + 'px) rotate(' +
      xf.rot + 'deg) scale(' + xf.s + ')';
  }
  function renderHairPreview() {
    var base = el('lfPrevBase');
    var hair = el('lfPrevHair');
    var note = el('lfHairNote');
    if (!base || !hair) return;
    var seq = ++_hairPrevSeq;
    var pr = presetById(S.charId || 'default');
    var custom = S.charMode === 'custom' && S.customFrames && S.customFrames.base;
    var pid = custom ? 'custom' : pr.id;
    var xf = HAIR_XF[pid];
    var st = hairStyle(S.hairId || 'none');
    var img = custom ? S.customFrames.base : presetThumbOf(pr);
    if (note) {
      note.textContent = xf ? '주인공 7벌 전용' : '주인공 상반신 전용';
    }
    _hairFit = null;
    if (!xf || !st.file || custom) {
      base.src = img;
      hair.style.display = 'none';
      return;
    }
    if (st.eraseFile) {
      hair.style.display = 'none';
      base.src = img;
      var loadImg = function (u) {
        return new Promise(function (res, rej) {
          var img2 = new Image();
          img2.crossOrigin = 'anonymous';
          img2.onload = function () { res(img2); };
          img2.onerror = rej;
          img2.src = u;
        });
      };
      Promise.all([loadImg(img), loadImg(hairUrl(st.eraseFile)), loadImg(hairUrl(st.file))])
        .then(function (imgs) {
          if (seq !== _hairPrevSeq) return;
          var bImg = imgs[0], mImg = imgs[1], hImg = imgs[2];
          var cv = document.createElement('canvas');
          cv.width = bImg.naturalWidth || 905;
          cv.height = bImg.naturalHeight || 1200;
          var ctx = cv.getContext('2d');
          ctx.drawImage(bImg, 0, 0);
          ctx.save();
          ctx.translate(xf.tx, xf.ty);
          ctx.rotate((xf.rot * Math.PI) / 180);
          ctx.scale(xf.s, xf.s);
          ctx.globalCompositeOperation = 'destination-out';
          ctx.drawImage(mImg, 0, 0);
          ctx.globalCompositeOperation = 'source-over';
          ctx.drawImage(hImg, 0, 0);
          ctx.restore();
          base.src = cv.toDataURL();
        }).catch(function () {});
      return;
    }
    base.src = img;
    hair.style.display = '';
    hair.src = hairUrl(st.file);
    _hairFit = { xf: xf };
    sizeHairOverlay();
  }

  function renderCharTabs() {
    var counts = charTabCounts();
    var ln = el('lfTabLeadN'), sn = el('lfTabSupN');
    if (ln) ln.textContent = counts.lead;
    if (sn) sn.textContent = counts.support;
    var tabs = root.querySelectorAll('[data-chartab]');
    Array.prototype.forEach.call(tabs, function (t) {
      var on = t.getAttribute('data-chartab') === charTab;
      if (on) t.classList.add('on'); else t.classList.remove('on');
      t.setAttribute('aria-selected', on ? 'true' : 'false');
    });
  }

  /* 오른쪽 상세 패널 — 선택한 캐릭터 이름·분류·표정 수 + 큰 미리보기(머리 합성 포함) */
  function renderCharSide() {
    var nameEl = el('lfCharBigName'), metaEl = el('lfCharBigMeta');
    var custom = S.charMode === 'custom' && S.customFrames && S.customFrames.base;
    if (custom) {
      if (nameEl) nameEl.textContent = '내 PNG';
      if (metaEl) metaEl.textContent = '직접 올린 캐릭터';
      renderHairPreview();
      return;
    }
    var pr = presetById(S.charId || 'default');
    var ex = 0;
    if (pr.exprs) ex = pr.exprs.length;
    else if (pr.frames) {
      ex = Object.keys(pr.frames).filter(function (k) {
        return ['base', 'mouth_half', 'mouth_open', 'eyes_closed'].indexOf(k) === -1;
      }).length;
    }
    if (nameEl) nameEl.textContent = pr.label;
    if (metaEl) {
      var bits = [CHAR_TAB_LABELS[presetGroup(pr)] || '주인공'];
      if (ex) bits.push('표정 ' + ex + '종');
      if (pr.preset) bits.push('태블릿 프리셋');
      metaEl.textContent = bits.join(' · ');
    }
    renderHairPreview();
  }

  function renderChars() {
    var box = el('lfChars');
    if (!box) return;
    var customOn = S.charMode === 'custom';
    ensureCharSelection();
    var cur = S.charId || 'default';
    var list = CHAR_PRESETS.filter(function (p) { return presetGroup(p) === charTab && charVisible(p); });
    renderCharTabs();
    box.innerHTML = list.map(function (p) {
      var on = !customOn && cur === p.id;
      var th = presetThumbOf(p);
      var sel = !!charSel[p.id];
      return '<div class="lf-char-cell' + (sel ? ' is-sel' : '') + '" data-charcell="' + esc(p.id) + '">' +
        '<label class="lf-char-check" data-charlabel="' + esc(p.id) + '" title="선택">' +
          '<input type="checkbox" data-charcheck="' + esc(p.id) + '" aria-label="' + esc(p.label) + ' 선택"' + (sel ? ' checked' : '') + ' /></label>' +
        '<button type="button" class="lf-char lf-char-tile" data-char="' + esc(p.id) + '" aria-pressed="' + (on ? 'true' : 'false') + '"' +
          ' title="' + esc(p.label) + ' 출연">' +
          '<img src="' + th + '" alt="' + esc(p.label) + '" loading="lazy" decoding="async" />' +
          '<span>' + esc(p.label) + '</span></button>' +
        '<button type="button" class="lf-char-del" data-chardel="' + esc(p.id) + '" title="' + esc(p.label) + ' 삭제" aria-label="' + esc(p.label) + ' 프리셋 삭제">🗑️</button>' +
        '</div>';
    }).join('') +
      (customOn && S.customFrames.base
        ? '<div class="lf-char-cell"><button type="button" class="lf-char lf-char-tile" data-char="custom" aria-pressed="true" title="내가 올린 캐릭터">' +
          '<img src="' + S.customFrames.base + '" alt="내 캐릭터" /><span>내 PNG</span></button></div>'
        : '');
    renderCharSide();
    updateCharBulkUi();
  }

  var PART_LABELS = {
    base: '기본(눈 뜸·입 닫힘)', smile: '웃음', surprise: '놀람', sad: '억울',
    mouth_half: '입 반열림', mouth_open: '입 열림', eyes_closed: '눈 감음'
  };
  function renderParts() {
    var box = el('lfParts');
    box.innerHTML = Object.keys(PART_LABELS).map(function (k) {
      var has = S.customFrames[k] ? '✅ ' : '';
      return '<label style="font-size:12px;color:#9aa7ba;display:flex;gap:6px;align-items:center">' +
        '<span style="flex:1">' + has + PART_LABELS[k] + '</span>' +
        '<input type="file" accept="image/png" data-part="' + k + '" style="font-size:11px;max-width:150px" /></label>';
    }).join('');
  }

  /* ── 🧩 8788 프리셋 업로더 ───────────────────────────────────────
     파츠 PNG를 태블릿 렌더 엔진(~/tablet-render/presets/characters/<id>/)에 저장한다.
       GET  <render>/presets                     등록된 프리셋 목록
       POST <render>/presets  {name,frames,…}    저장·등록 (헤더 X-Tablet-Token)
       GET  <admin>/admin/file?path=…&token=…    기존 preset.json 읽기(다른 프레임 유지)
     토큰은 이 브라우저 localStorage('parts.token')에만 둔다(공개 페이지에 넣지 않는다).
     토큰을 비워 두면 tablet-bridge 가 서버의 태블릿 토큰으로 같은 일을 중계한다(자동 연결). */
  var PU = { token: '', render: '', admin: '', presets: [], target: '', manifest: null,
    files: [], busy: false, uid: 0, connected: false, wired: false };
  var PU_KEYS = [
    ['base', 'base · 기본'], ['base_smile', 'base_smile'], ['mouth_half', 'mouth_half'],
    ['mouth_open', 'mouth_open'], ['eyes_closed', 'eyes_closed'], ['smile', 'smile'],
    ['cry', 'cry'], ['teary', 'teary'], ['sad', 'sad'], ['despair', 'despair'],
    ['bitter', 'bitter'], ['rage', 'rage'], ['angry', 'angry'], ['shock', 'shock'],
    ['surprised', 'surprised'], ['nervous', 'nervous'], ['fluster', 'fluster'],
    ['exhausted', 'exhausted'], ['numb', 'numb'], ['insomnia', 'insomnia']
  ];
  var PU_RIG = ['mouth_half', 'mouth_open', 'eyes_closed'];

  function puEl(id) { return root ? root.querySelector('#' + id) : null; }

  function puMsg(text, kind) {
    var m = puEl('lfPUMsg'); if (!m) return;
    m.textContent = text || '';
    m.style.color = kind === 'bad' ? '#ff8b8b' : (kind === 'ok' ? '#5ad48a' : '#8b98ab');
  }
  function puPill(state, text) {
    var p = puEl('lfPUPill'); if (!p) return;
    p.setAttribute('data-state', state);
    p.textContent = text;
  }
  function puInit() {
    try { PU.token = (localStorage.getItem('parts.token') || '').trim(); } catch (e) { PU.token = ''; }
    var t = puEl('lfPUToken'); if (t) t.value = PU.token;
    puWire();
    puRenderList();
    puRenderFiles();
  }
  function puWire() {
    if (PU.wired) return;
    PU.wired = true;
    var box = puEl('lfPU');
    if (box) box.addEventListener('toggle', function () { if (box.open && !PU.connected) puConnect(); });
    var drop = puEl('lfPUDrop');
    var file = puEl('lfPUFile');
    if (drop && file) {
      ['dragenter', 'dragover'].forEach(function (t) {
        drop.addEventListener(t, function (e) { e.preventDefault(); drop.style.borderColor = '#5b8cff'; });
      });
      ['dragleave', 'drop'].forEach(function (t) {
        drop.addEventListener(t, function (e) { e.preventDefault(); drop.style.borderColor = '#2b3442'; });
      });
      drop.addEventListener('drop', function (e) {
        if (e.dataTransfer && e.dataTransfer.files) puAddFiles(e.dataTransfer.files);
      });
      file.addEventListener('change', function () { puAddFiles(file.files); file.value = ''; });
    }
    var list = puEl('lfPUFiles');
    if (list) {
      list.addEventListener('change', function (ev) {
        var sel = ev.target.closest('[data-pukey]'); if (!sel) return;
        var id = Number(sel.getAttribute('data-pukey'));
        PU.files.forEach(function (f) { if (f.id === id) f.key = sel.value; });
        puRenderFiles();
      });
      list.addEventListener('click', function (ev) {
        var x = ev.target.closest('[data-pux]'); if (!x) return;
        var id = Number(x.getAttribute('data-pux'));
        PU.files = PU.files.filter(function (f) { return f.id !== id; });
        puRenderFiles();
      });
    }
  }

  function puConnect() {
    var t = puEl('lfPUToken');
    if (t) PU.token = (t.value || '').trim();
    try { localStorage.setItem('parts.token', PU.token); } catch (e) { /* ignore */ }
    /* 토큰을 비워 두면 브리지(tablet-bridge)가 서버에 있는 태블릿 토큰으로 중계한다 — 자동 연결 */
    puPill('busy', '연결 중…');
    var chain = jget(bridge() + '?action=render_status').then(function (r) {
      var j = (r && r.j) || {};
      if (j.url) PU.render = j.url;
      if (!PU.token) return null;
      return jget(bridge() + '?action=status');
    }).then(function (r2) {
      var j2 = (r2 && r2.j) || {};
      if (j2.url) PU.admin = j2.url;
      return puList();
    }).catch(function () { puPill('bad', '브리지 응답 없음'); });
    return chain;
  }

  function puList() {
    if (!puToken()) return puListBridge();
    if (!PU.render) { puPill('bad', '서버 주소 없음'); return; }
    return fetch(PU.render + '/presets', { headers: { 'X-Tablet-Token': PU.token }, cache: 'no-store' })
      .then(function (r) { return r.json().then(function (j) { return { status: r.status, j: j }; }); })
      .then(function (x) {
        if (x.status === 401) { puPill('bad', '토큰 거부(401)'); puMsg('토큰이 맞지 않습니다.', 'bad'); return; }
        var j = x.j || {};
        if (!j.ok) { puPill('bad', '목록 실패'); puMsg('프리셋 목록을 못 읽었습니다: ' + (j.error || x.status), 'bad'); return; }
        PU.presets = j.presets || [];
        PU.connected = true;
        /* 숨김(lf.hiddenChars)은 유지한다 — 토큰 없이 지운 프리셋이 태블릿에 남아 있어도 다시 나타나지 않게.
           이 화면에서 새로 올린 프리셋은 puUpload 성공 시 charUnhide 로 되살린다.
           태블릿에 없는 프리셋 카드는 charVisible 이 숨긴다. */
        puPill('ok', '연결됨 · ' + PU.presets.length + '종');
        puRenderList();
        renderChars();
        puMsg('');
      })
      .catch(function () { puPill('bad', '연결 실패'); puMsg('태블릿 서버에 못 붙었습니다 — 연결을 한 번 더 눌러 주세요.', 'bad'); });
  }

  /* 토큰 없이 자동 연결 — tablet-bridge 의 presets_list 가 서버의 태블릿 토큰으로 8788 /presets 를 읽는다 */
  function puListBridge() {
    return jget(bridge() + '?action=presets_list').then(function (r) {
      var j = (r && r.j) || {};
      if (!j.ok) { puPill('bad', '목록 실패'); puMsg('프리셋 목록을 못 읽었습니다: ' + (j.error || 'bridge'), 'bad'); return; }
      PU.presets = j.presets || [];
      PU.connected = true;
      puPill('ok', '자동 연결 · ' + PU.presets.length + '종');
      puRenderList();
      renderChars();
      puMsg('');
    }).catch(function () { puPill('bad', '연결 실패'); puMsg('태블릿 브리지에 못 붙었습니다 — 연결을 한 번 더 눌러 주세요.', 'bad'); });
  }

  function puRenderList() {
    var box = puEl('lfPUList'); if (!box) return;
    if (!PU.presets.length) {
      box.innerHTML = '<span style="font-size:12px;color:#5b6779">연결하면 등록된 프리셋이 여기 나옵니다.</span>';
      return;
    }
    box.innerHTML = '<button type="button" data-pu="" title="새 프리셋으로 저장"' +
      ' style="flex:none;display:flex;align-items:center;gap:4px;padding:4px 9px;border-radius:8px;cursor:pointer;' +
      'border:1px dashed ' + (PU.target ? '#2b3442' : '#5b8cff') + ';background:transparent;color:' +
      (PU.target ? '#9aa7ba' : '#9fb8ff') + ';font-size:12px;white-space:nowrap">＋ 새 프리셋</button>' +
      PU.presets.map(function (p) {
      var on = PU.target === p.name;
      var thumbSrc = p.thumb ? (puToken()
        ? PU.render + p.thumb + '?token=' + encodeURIComponent(PU.token)
        : bridge() + '?action=preset_thumb&name=' + encodeURIComponent(p.name)) : '';
      var thumb = thumbSrc
        ? '<img src="' + esc(thumbSrc) + '" alt="" loading="lazy" ' +
          'style="width:22px;height:28px;object-fit:contain;border-radius:4px;background:#0e131a;flex:none" />'
        : '';
      return '<span style="flex:none;display:inline-flex;align-items:stretch;gap:2px">' +
        '<button type="button" data-pu="' + esc(p.name) + '" title="' + esc(p.label || p.name) + ' · 프레임 ' + (p.frames || 0) + '개"' +
        ' style="flex:none;display:flex;align-items:center;gap:6px;padding:3px 8px 3px 3px;border-radius:8px;cursor:pointer;' +
        'border:1px solid ' + (on ? '#5b8cff' : '#2b3442') + ';background:' + (on ? 'rgba(91,140,255,.16)' : '#151b24') + ';color:#cdd7e5;font-size:12px;white-space:nowrap">' +
        thumb + '<span>' + esc(p.name) + '</span><span style="color:#5b6779">' + (p.frames || 0) + '</span></button>' +
        '<button type="button" data-pudel="' + esc(p.name) + '" title="' + esc(p.name) + ' 프리셋 삭제" aria-label="' + esc(p.name) + ' 프리셋 삭제"' +
        ' style="flex:none;padding:3px 6px;border-radius:8px;border:1px solid #3a2630;background:#1c1218;color:#ff9a9a;font-size:12px;cursor:pointer">🗑️</button></span>';
    }).join('');
  }

  function puSelect(name) {
    PU.target = name || '';
    PU.manifest = null;
    if (!name) {
      puEl('lfPUName').value = '';
      puEl('lfPULabel').value = '';
      puEl('lfPUScale').value = '';
      puEl('lfPUBottom').value = '';
      puRenderList(); puRenderFiles();
      puMsg('새 프리셋으로 저장합니다 (base 파츠가 필요합니다).');
      return;
    }
    var p = null;
    for (var i = 0; i < PU.presets.length; i++) if (PU.presets[i].name === name) p = PU.presets[i];
    if (!p) p = { name: name };
    puEl('lfPUName').value = p.name;
    puEl('lfPULabel').value = p.label || p.name;
    puEl('lfPUScale').value = p.scale != null ? p.scale : '';
    puEl('lfPUBottom').value = p.bottom_ratio != null ? p.bottom_ratio : '';
    if (p.side) puEl('lfPUSide').value = p.side;
    puRenderList();
    puRenderFiles();
    puReadManifest(p);
  }

  function puReadManifest(p) {
    PU.manifest = null;
    puMsg('기존 프리셋 서랍(preset.json) 읽는 중…');
    var mpath = (p.dir || '') + '/preset.json';
    var req;
    if (puToken()) {
      if (!S_ADMIN_READY()) { puMsg('관리 서버 주소가 없어 기존 프레임을 못 읽습니다 — 새 프리셋으로만 저장할 수 있습니다.', 'bad'); return; }
      var url = PU.admin + '/admin/file?path=' + encodeURIComponent(mpath) +
        '&token=' + encodeURIComponent(PU.token);
      req = fetch(url, { cache: 'no-store' })
        .then(function (r) { return r.ok ? r.json() : null; });
    } else {
      req = jget(bridge() + '?action=admin_file&path=' + encodeURIComponent(mpath))
        .then(function (x) { return (x && x.j) || null; });
    }
    req.then(function (j) {
        if (!j || !j.ok || !j.b64) throw new Error('read');
        var bin = atob(j.b64), bytes = new Uint8Array(bin.length);
        for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        PU.manifest = JSON.parse(new TextDecoder('utf-8').decode(bytes));
        var keys = Object.keys(PU.manifest.frames || {});
        puMsg('기존 프레임 ' + keys.length + '개 유지: ' + keys.join(', '));
        puRenderFiles();
      })
      .catch(function () { puMsg('preset.json 을 못 읽었습니다 — 이 프리셋엔 덮어쓰기를 막습니다. 새 프리셋으로 저장하세요.', 'bad'); });
  }
  function S_ADMIN_READY() { return !!PU.admin; }

  function puGuessKey(name) {
    var n = String(name || '').toLowerCase().replace(/\.[a-z0-9]+$/, '');
    var order = PU_KEYS.map(function (k) { return k[0]; }).sort(function (a, b) { return b.length - a.length; });
    for (var i = 0; i < order.length; i++) {
      var k = order[i];
      if (n === k || n.indexOf('_' + k) >= 0 || n.indexOf(k + '_') === 0 || n.indexOf(' ' + k) >= 0) return k;
    }
    return '';
  }

  function puAddFiles(list) {
    var arr = Array.prototype.slice.call(list || []);
    if (!arr.length) return;
    if (!PU.connected) { puMsg('먼저 연결을 눌러 주세요.', 'bad'); return; }
    var first = !PU.files.some(function (f) { return f.key === 'base'; });
    arr.forEach(function (f) {
      if (!/^image\//.test(f.type || '') && !/\.(png|webp|jpe?g)$/i.test(f.name || '')) return;
      var key = puGuessKey(f.name) || (first ? 'base' : '');
      PU.files.push({ id: ++PU.uid, file: f, key: key, size: f.size || 0, name: f.name || 'image',
        url: URL.createObjectURL(f) });
    });
    puRenderFiles();
  }

  function puRenderFiles() {
    var box = puEl('lfPUFiles'); if (!box) return;
    if (!PU.files.length) { box.innerHTML = ''; return; }
    box.innerHTML = PU.files.map(function (f) {
      var exist = PU.manifest && PU.manifest.frames && PU.manifest.frames[f.key];
      var dup = f.key && PU.files.filter(function (x) { return x.key === f.key; }).length > 1;
      return '<div style="display:flex;gap:6px;align-items:center;font-size:12px">' +
        '<img src="' + f.url + '" alt="" style="width:26px;height:34px;object-fit:contain;background:#0e131a;border-radius:4px;flex:none" />' +
        '<span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#9aa7ba">' +
          esc(f.name) + ' · ' + Math.round(f.size / 1024) + 'KB' +
          (exist ? ' <b style="color:#ffb86b">덮어쓰기</b>' : '') +
          (dup ? ' <b style="color:#ff8b8b">키 중복</b>' : '') + '</span>' +
        '<select class="lf-select" data-pukey="' + f.id + '" style="width:118px">' +
          PU_KEYS.map(function (k) {
            return '<option value="' + k[0] + '"' + (f.key === k[0] ? ' selected' : '') + '>' + esc(k[1]) + '</option>';
          }).join('') + '</select>' +
        '<button type="button" class="lf-mini" data-pux="' + f.id + '">✕</button></div>';
    }).join('');
  }

  function puUpload() {
    if (PU.busy) return;
    if (!PU.connected) { puMsg('먼저 연결을 눌러 주세요.', 'bad'); return; }
    var name = (puEl('lfPUName').value || '').trim();
    var label = (puEl('lfPULabel').value || '').trim() || name;
    if (!name) { puMsg('프리셋 ID를 넣으세요.', 'bad'); return; }
    if (!/^[A-Za-z0-9가-힣][A-Za-z0-9_.가-힣-]{0,40}$/.test(name)) { puMsg('프리셋 ID는 영문·숫자·한글·_·- 40자까지입니다.', 'bad'); return; }
    if (!PU.files.length) { puMsg('올릴 파츠 파일을 고르세요.', 'bad'); return; }
    var merge = !!(PU.target && PU.manifest && name === PU.target);
    var keys = PU.files.map(function (f) { return f.key; });
    if (keys.indexOf('base') < 0 && !(merge && PU.manifest.frames && PU.manifest.frames.base)) {
      puMsg('base 파츠가 필요합니다.', 'bad'); return;
    }
    if (keys.filter(function (k, i) { return k && keys.indexOf(k) !== i; }).length) { puMsg('같은 키가 두 번 있습니다.', 'bad'); return; }
    if (keys.some(function (k) { return !k; })) { puMsg('파츠 키를 고르지 않은 파일이 있습니다.', 'bad'); return; }
    if (PU.target && name === PU.target && !PU.manifest) {
      puMsg('기존 preset.json 을 못 읽어 덮어쓰기를 막았습니다 — 다른 이름을 쓰면 새 프리셋으로 저장합니다.', 'bad'); return;
    }

    var btn = puEl('lfPUGo');
    PU.busy = true;
    if (btn) { btn.disabled = true; btn.textContent = '올리는 중…'; }
    puMsg('파츠를 읽는 중…');

    var frames = {};
    if (merge && PU.manifest && PU.manifest.frames) {
      Object.keys(PU.manifest.frames).forEach(function (k) { frames[k] = PU.manifest.frames[k]; });
    }
    var chain = Promise.resolve();
    PU.files.forEach(function (f) {
      chain = chain.then(function () {
        return new Promise(function (res, rej) {
          var fr = new FileReader();
          fr.onload = function () { frames[f.key] = fr.result; res(); };
          fr.onerror = function () { rej(fr.error || new Error('read')); };
          fr.readAsDataURL(f.file);
        });
      });
    });
    chain.then(function () {
      var body = {
        name: name, label: label,
        scale: puEl('lfPUScale').value ? Number(puEl('lfPUScale').value) : null,
        side: puEl('lfPUSide').value,
        bottom_ratio: puEl('lfPUBottom').value ? Number(puEl('lfPUBottom').value) : null,
        frames: frames
      };
      var payload = JSON.stringify(body);
      if (payload.length > 7.4 * 1024 * 1024) throw new Error('큰 파일입니다 — 8MB를 넘습니다. 나눠 올리세요.');
      if (!puToken()) {
        /* 토큰 없이 자동 연결 — 브리지가 서버의 태블릿 토큰으로 8788 /presets 에 저장한다 */
        return jpost(bridge() + '?action=presets_save', body).then(function (x) {
          var j = (x && x.j) || {};
          return { status: j.ok ? 200 : 0, j: j };
        });
      }
      return fetch(PU.render + '/presets', {
        method: 'POST',
        headers: { 'X-Tablet-Token': PU.token, 'Content-Type': 'application/json' },
        body: payload
      }).then(function (r) { return r.json().then(function (j) { return { status: r.status, j: j }; }); });
    }).then(function (x) {
      PU.busy = false;
      if (btn) { btn.disabled = false; btn.textContent = '8788에 저장'; }
      if (x.status === 401) { puMsg('토큰이 맞지 않습니다 (401).', 'bad'); return; }
      if (!x.j || !x.j.ok) { puMsg('저장 실패: ' + ((x.j && (x.j.message || x.j.error)) || x.status), 'bad'); return; }
      var j = x.j;
      PU.files = [];
      puRenderFiles();
      PU.target = j.name;
      puMsg('✅ ' + j.name + ' 저장 완료 — 프레임 ' + j.frames + '개 · ' + Math.round((j.bytes || 0) / 1024) + 'KB' +
        ((j.expressions && j.expressions.length) ? ' · 표정 ' + j.expressions.join(', ') : ''), 'ok');
      toast(j.name + ' 프리셋을 태블릿에 저장했습니다.');
      CHAR_PRESETS.forEach(function (cp) { if (cp.preset === j.name || cp.id === j.name) charUnhide(cp.id); });
      return puList().then(function () {
        for (var i = 0; i < PU.presets.length; i++) {
          if (PU.presets[i].name === j.name) { PU.target = j.name; puSelect(j.name); break; }
        }
      });
    }).catch(function (e) {
      PU.busy = false;
      if (btn) { btn.disabled = false; btn.textContent = '8788에 저장'; }
      puMsg('저장 실패: ' + (e && e.message ? e.message : String(e)), 'bad');
    });
  }

  /* ── 🗑️ 캐릭터 프리셋 삭제 (개별 버튼 · 체크박스 일괄) ─────────────────
     웹 목록(lf.hiddenChars + PU.presets + 화면)에서는 태블릿 토큰·태블릿 응답과 관계없이
     무조건 즉시 삭제(숨김)한다. 토큰이 연결돼 있으면 태블릿 8788 POST /presets/delete 도
     함께 호출하고, 토큰이 없거나 호출이 실패하면 웹 목록만 지우고 그 사실을 알린다. */
  function puToken() {
    if (!PU.token) { try { PU.token = (localStorage.getItem('parts.token') || '').trim(); } catch (e) { /* ignore */ } }
    return PU.token;
  }
  function puEnsureRender() {
    if (PU.render) return Promise.resolve(PU.render);
    return jget(bridge() + '?action=render_status').then(function (r) {
      var j = (r && r.j) || {};
      if (!j.url) throw new Error('렌더 서버 주소를 못 받았습니다.');
      PU.render = j.url;
      return j.url;
    });
  }
  /* 8788 일괄 삭제 — POST /presets/delete {names:[…]}
     로컬 토큰이 없으면 tablet-bridge 의 presets_delete 가 서버의 태블릿 토큰으로 중계한다. */
  function charDeleteApi(names) {
    if (!names || !names.length) return Promise.resolve({ ok: true, deleted: [], not_found: [], failed: [] });
    if (!puToken()) {
      return jpost(bridge() + '?action=presets_delete', { names: names }).then(function (x) {
        var j = (x && x.j) || {};
        if (!j.ok) {
          var err = String(j.error || 'bridge_error');
          if (err === 'unknown_action' || err === 'no_tablet_token') throw new Error('BRIDGE');
          throw new Error(String(j.message || err));
        }
        return j;
      });
    }
    return puEnsureRender().then(function (base) {
      var token = puToken();
      if (!token) throw new Error('TOKEN');
      return fetch(base + '/presets/delete', {
        method: 'POST',
        headers: { 'X-Tablet-Token': token, 'Content-Type': 'application/json' },
        body: JSON.stringify({ names: names })
      }).then(function (r) {
        return r.json().then(function (j) { return { status: r.status, j: j }; });
      });
    }).then(function (x) {
      if (x.status === 401 || x.status === 403) throw new Error('TOKEN');
      if (!x.j || !x.j.ok) throw new Error((x.j && (x.j.message || x.j.error)) || ('HTTP ' + x.status));
      return x.j;
    });
  }
  function charApplyDeleted(ids) {
    ids.forEach(function (id) {
      var p = charPresetOf(id);
      charHide(id);
      delete charSel[id];
      if (p) {
        for (var i = PU.presets.length - 1; i >= 0; i--) {
          if (PU.presets[i].name === p.preset || PU.presets[i].name === p.id) PU.presets.splice(i, 1);
        }
      }
    });
    renderChars(); renderScenes(); save();
    puRenderList();
  }
  function charDeleteError(e) {
    if (e && e.message === 'TOKEN') {
      puMsg('삭제하려면 태블릿 토큰이 필요합니다 — 🧩 8788 프리셋 업로더에 토큰을 넣어 주세요.', 'bad');
      toast('태블릿 토큰이 필요합니다 — 🧩 8788 프리셋 업로더에서 연결해 주세요.');
      return;
    }
    toast('삭제 실패: ' + (e && e.message ? e.message : e));
  }
  function charDeleteErrText(e) {
    if (e && e.message === 'TOKEN') return '토큰 거부';
    if (e && e.message === 'BRIDGE') return '브리지 중계 실패';
    return (e && e.message ? e.message : String(e));
  }
  function deleteCharPreset(id) {
    var p = charPresetOf(id);
    if (!p) return;
    var msg = p.preset
      ? '‘' + p.label + '’ 캐릭터 프리셋을 삭제할까요?\n(목록에서 바로 사라집니다. 태블릿 토큰이 연결돼 있으면 태블릿에서도 삭제합니다.)'
      : '‘' + p.label + '’ 내장 캐릭터를 이 화면 목록에서 숨길까요?\n(웹 내장 자산이라 태블릿 프리셋은 아닙니다.)';
    if (!window.confirm(msg)) return;
    /* 웹 목록에서는 무조건 즉시 삭제(숨김) — 토큰·태블릿 응답을 기다리지 않는다 */
    charApplyDeleted([id]);
    if (!p.preset) {
      toast('‘' + p.label + '’ 캐릭터를 목록에서 숨겼습니다.');
      return;
    }
    /* 토큰이 있으면 8788 직접 호출, 없으면 브리지 중계로 태블릿에서도 삭제한다 */
    toast('삭제 중…');
    charDeleteApi([p.preset]).then(function (j) {
      var gone = (j.deleted || []).concat(j.not_found || []);
      if (gone.indexOf(p.preset) < 0) {
        var f = (j.failed || [])[0];
        toast('목록에서 삭제했습니다 · 태블릿 삭제 실패: ' + (f ? f.error : '알 수 없음'));
        return;
      }
      toast('‘' + p.label + '’ 캐릭터 프리셋을 삭제했습니다.');
    }).catch(function (e) {
      toast('목록에서 삭제했습니다 · 태블릿 삭제 실패: ' + charDeleteErrText(e));
    });
  }
  function bulkDeleteSelectedChars() {
    var items = CHAR_PRESETS.filter(function (p) { return charSel[p.id] && charVisible(p); });
    if (!items.length) { toast('삭제할 캐릭터를 먼저 체크해 주세요.'); return; }
    var labels = items.slice(0, 6).map(function (p) { return p.label; }).join(', ') +
      (items.length > 6 ? ' 외 ' + (items.length - 6) + '개' : '');
    if (!window.confirm('선택한 캐릭터 프리셋 ' + items.length + '개를 삭제할까요?\n' + labels)) return;
    var names = items.filter(function (p) { return !!p.preset; }).map(function (p) { return p.preset; });
    /* 웹 목록에서는 무조건 즉시 삭제(숨김) — 토큰·태블릿 응답을 기다리지 않는다 */
    charApplyDeleted(items.map(function (p) { return p.id; }));
    if (!names.length) {
      toast('✅ ' + items.length + '개 삭제 완료');
      return;
    }
    toast('선택한 ' + items.length + '개 삭제 중…');
    charDeleteApi(names).then(function (j) {
      var gone = {};
      (j.deleted || []).concat(j.not_found || []).forEach(function (n) { gone[n] = true; });
      var okN = 0, failN = 0;
      names.forEach(function (n) { if (gone[n]) okN++; else failN++; });
      toast('✅ 목록 ' + items.length + '개 삭제 · 태블릿 ' + (failN ? okN + '개 삭제, ' + failN + '개 실패' : okN + '개 삭제'));
    }).catch(function (e) {
      toast('✅ 목록 ' + items.length + '개 삭제 · 태블릿 삭제 실패: ' + charDeleteErrText(e));
    });
  }

  function renderScenes() {
    var box = el('lfScenes');
    if (!S.scenes.length) {
      box.innerHTML = '<div style="color:#5b6779;font-size:13px;padding:24px;text-align:center">' +
        '대본을 붙여넣고 “장면 나누기”를 누르면 장면 카드가 생깁니다.</div>';
      updateSum();
      return;
    }
    box.innerHTML = S.scenes.map(function (sc, i) {
      var bg = BG_PRESETS.filter(function (b) { return b.id === sc.bg; })[0] || BG_PRESETS[0];
      var img = sc.image ? '<img src="' + sc.image + '" alt="" />' : esc(bg.label) + (sc.bgsrc === 'shared' ? '<i style="font-style:normal;font-size:11px;opacity:.75;margin-left:4px">공용</i>' : '');
      var charTag = sc.char ? '<span class="lf-char-badge">' + esc(presetLabel(sc.char)) +
        (sc.side === 'left' ? ' · 좌' : (sc.side === 'right' ? ' · 우' : '')) + '</span>' : '';
      var curChar = sc.char || '';
      var curSide = sc.side || '';
      var curVoice = sc.voice || '';
      return '<div class="lf-scene" data-i="' + i + '">' +
        '<div class="lf-thumb" data-thumb="' + i + '">' + img + charTag + '</div>' +
        '<div>' +
          '<div class="lf-scene-head"><span class="lf-idx">' + (i + 1) + '</span>' +
            '<select class="lf-select" data-f="bg" data-i="' + i + '" style="max-width:180px">' +
              BG_PRESETS.map(function (b) {
                return '<option value="' + b.id + '"' + (b.id === sc.bg ? ' selected' : '') + '>' + b.label + '</option>';
              }).join('') + '</select>' +
            '<select class="lf-select" data-f="bgsrc" data-i="' + i + '" style="max-width:132px" title="이 장면 배경을 AI로 그릴지, 만들어 둔 공용 배경 파일을 쓸지">' +
              [['', '배경: AI 생성'], ['shared', '배경: 공용 파일']].map(function (o) {
                return '<option value="' + o[0] + '"' + ((sc.bgsrc || '') === o[0] ? ' selected' : '') + '>' + o[1] + '</option>';
              }).join('') + '</select>' +
            '<button type="button" class="lf-mini" data-lf="genBg" data-i="' + i + '">🎨 AI 생성</button>' +
            '<button type="button" class="lf-mini" data-lf="upBg" data-i="' + i + '">🖼 업로드</button>' +
            '<button type="button" class="lf-mini" data-lf="delScene" data-i="' + i + '">✕</button>' +
          '</div>' +
          '<textarea class="lf-text" data-f="text" data-i="' + i + '" placeholder="이 장면의 자막·대사">' + esc(sc.text) + '</textarea>' +
          '<div class="lf-scene-foot">' +
            '<select data-f="expression" data-i="' + i + '" class="lf-select">' +
              exprOptions(sc.char || (S.charMode === 'custom' ? '' : (S.charId || 'default')), sc.expression).map(function (k) {
                return '<option value="' + k + '"' + (k === sc.expression ? ' selected' : '') + '>' + esc(EXPR_LABELS[k] || ('표정: ' + k)) + '</option>';
              }).join('') + '</select>' +
            '<select data-f="kenburns" data-i="' + i + '" class="lf-select">' +
              [['in', '카메라: 줌인'], ['out', '줌아웃'], ['left', '좌로 팬'], ['right', '우로 팬']].map(function (k) {
                return '<option value="' + k[0] + '"' + (k[0] === sc.kenburns ? ' selected' : '') + '>' + k[1] + '</option>';
              }).join('') + '</select>' +
            '<input class="lf-in" data-f="prompt" data-i="' + i + '" placeholder="배경 프롬프트(영문 권장)" value="' + esc(sc.prompt || '') + '" />' +
          '</div>' +
          '<div class="lf-scene-foot lf-scene-cast">' +
            '<select data-f="char" data-i="' + i + '" class="lf-select" title="이 장면에 나오는 캐릭터">' +
              '<option value=""' + (curChar ? '' : ' selected') + '>캐릭터: 기본 따라가기</option>' +
              ['lead', 'support'].map(function (g) {
                return '<optgroup label="' + CHAR_TAB_LABELS[g] + '">' + CHAR_PRESETS.filter(function (p) { return presetGroup(p) === g; }).map(function (p) {
                  return '<option value="' + p.id + '"' + (curChar === p.id ? ' selected' : '') + '>캐릭터: ' + esc(p.label) + '</option>';
                }).join('') + '</optgroup>';
              }).join('') +
              '<option value="none"' + (curChar === 'none' ? ' selected' : '') + '>캐릭터: 없음</option>' +
            '</select>' +
            '<select data-f="side" data-i="' + i + '" class="lf-select" title="이 장면의 캐릭터 배치(왼쪽은 자동 좌우 반전)">' +
              [['', '배치: 기본 따라가기'], ['right', '배치: 오른쪽'], ['left', '배치: 왼쪽(반전)']].map(function (o) {
                return '<option value="' + o[0] + '"' + (curSide === o[0] ? ' selected' : '') + '>' + o[1] + '</option>';
              }).join('') +
            '</select>' +
            '<select data-f="voice" data-i="' + i + '" class="lf-select" title="이 장면을 읽는 목소리">' +
              '<option value=""' + (curVoice ? '' : ' selected') + '>화자: 기본 따라가기</option>' +
              VOICES.map(function (v) {
                return '<option value="' + v.id + '"' + (curVoice === v.id ? ' selected' : '') + '>' + esc(v.short) + '</option>';
              }).join('') +
            '</select>' +
            '<select data-f="sfx" data-i="' + i + '" class="lf-select" title="이 장면에 깔 현장 효과음(전환음 아님)">' +
              SFX_OPTIONS.map(function (o) {
                return '<option value="' + o.id + '"' + ((sc.sfx || '') === o.id ? ' selected' : '') + '>' + esc(o.label) + '</option>';
              }).join('') +
            '</select>' +
          '</div>' +
        '</div></div>';
    }).join('');
    updateSum();
  }

  function updateSum() {
    var s = el('lfSum');
    if (!s) return;
    var chars = S.scenes.reduce(function (n, x) { return n + (x.text || '').length; }, 0);
    s.textContent = S.scenes.length
      ? S.scenes.length + '장면 · 약 ' + fmtDur(estMinutes(S.scenes)) + ' · 자막 ' + chars + '자'
      : '장면 없음';
  }

  /* ── 이미지/파일 ───────────────────────────────────────── */
  function fileToDataURL(file, maxW, maxH) {
    return new Promise(function (resolve, reject) {
      var img = new Image();
      var url = URL.createObjectURL(file);
      img.onload = function () {
        var scale = Math.min(1, maxW / img.width, maxH / img.height);
        var c = document.createElement('canvas');
        c.width = Math.round(img.width * scale);
        c.height = Math.round(img.height * scale);
        var ctx = c.getContext('2d');
        ctx.drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(url);
        resolve(c.toDataURL('image/png'));
      };
      img.onerror = reject;
      img.src = url;
    });
  }

  function pickFile(accept) {
    return new Promise(function (resolve) {
      var inp = document.createElement('input');
      inp.type = 'file';
      inp.accept = accept || 'image/*';
      inp.onchange = function () { resolve(inp.files && inp.files[0] || null); };
      inp.click();
    });
  }

  function bgPrompt(sc) {
    if (sc.prompt && sc.prompt.trim()) return wt(sc.prompt);
    var preset = BG_PRESETS.filter(function (b) { return b.id === sc.bg; })[0];
    return preset && preset.en ? wt(preset.en) : '';
  }

  /* 공용 배경 파일 경로 — 태블릿 렌더 엔진이 expanduser 로 그대로 연다. */
  var SHARED_BG_DIR = '~/tablet-render/presets/backgrounds/';
  function sharedBgPath(sc) {
    var preset = BG_PRESETS.filter(function (b) { return b.id === sc.bg; })[0];
    return preset && preset.file ? SHARED_BG_DIR + preset.file : '';
  }
  function sceneImageSpec(sc) {
    if (sc.image) return sc.image;
    if (sc.bgsrc === 'shared') {
      var f = sharedBgPath(sc);
      if (f) return f;
    }
    var p = bgPrompt(sc);
    return p ? 'ai:' + p : '';
  }

  /* ── 태블릿 상태 ───────────────────────────────────────── */
  function tabletStatus() {
    var pill = el('lfTablet');
    jget(bridge() + '?action=render_status').then(function (r) {
      var j = r.j || {};
      if (j.available) {
        pill.dataset.state = j.busy ? 'busy' : 'ok';
        pill.textContent = '태블릿 ' + (j.version || '') + (j.busy ? ' · 렌더 중' : ' · 대기') +
          (j.queue ? ' · 대기 ' + j.queue : '');
      } else {
        pill.dataset.state = 'off';
        pill.textContent = '태블릿 렌더 서버 꺼짐';
      }
    }).catch(function () {
      pill.dataset.state = 'off';
      pill.textContent = '태블릿 연결 실패';
    });
  }

  /* ── 렌더 ──────────────────────────────────────────────── */
  function buildPayload(opts) {
    /* 캐릭터 한 벌 — 태블릿 8788 프리셋은 `preset: <id>`만 실어 보내 엔진의 load_preset()이
       태블릿 안 원본 파츠(모든 표정)로 렌더하게 한다. 웹 전용 기존 프리셋·직접 올린 PNG만 frames 를 싣는다. */
    function buildCharSpec(pid, side) {
      var pr = presetById(pid);
      var c = { side: side, scale: Number(pr.scale || S.charScale),
        bottom_ratio: Number(pr.bottom || 1.02) };
      if (pid === 'custom') c.frames = Object.assign({}, S.customFrames);
      else if (pr.preset) c.preset = pr.preset;
      else c.frames = presetFrames(pid);
      var hs = pid === 'custom' ? null : hairSpec(pid);
      if (hs) c.hair = hs;
      return c;
    }
    var mainPid = S.charMode === 'custom' ? 'custom' : (S.charId || 'default');
    var cfg = {
      resolution: S.resolution,
      fps: Number(S.fps || 20),
      voice: S.voice,
      speed: Number(S.speed || 1.10),
      tts_style: S.ttsStyle || DEFAULT_TTS_STYLE,
      /* 🔊 확정 TTS 프리셋 — 태블릿 롱폼 엔진이 모델·보이스·연기 지침·배속을 이 이름으로 고른다 */
      tts_preset: S.ttsPreset || DEFAULT_TTS_PRESET,
      title: S.title || '롱폼',
      channel: lfJobChannel(),
      subtitle: !!S.subtitle,
      highlight_numbers: S.highlightNumbers !== false,
      auto_tts_numbers: S.autoTtsNumbers !== false,
      end_tail_s: 2.0,   // 엔딩 여운 — 마지막 화면을 2초 유지하며 BGM 만 페이드아웃
      /* ⚡ 인코딩 프리셋 — speed(1.1배 TTS)와 섞이지 않게 encode_speed 로 넘긴다 */
      encode_speed: S.encodeSpeed || 'hw',
      base_cache: S.baseCache !== false,
      reuse_base: !!S.reuseBase,
      bgm: { track: S.bgm === 'none' ? 'none' : S.bgm, volume: 0.11, duck: false },  // 덕킹 펌핑('띠익') 방지: 일정 볼륨
      character: buildCharSpec(mainPid, S.charSide)
    };
    /* 장면별 캐릭터 — 렌더 서버는 characters{id:{preset|frames,scale,side}} 를 받고,
       side 가 left 면 그 세트를 좌우 반전한다. 그래서 (캐릭터×배치) 조합마다 세트를 만든다. */
    var extra = {};
    function charSetId(pid, side) {
      var key = pid + '__' + side;
      if (!extra[key]) extra[key] = buildCharSpec(pid, side);
      return key;
    }
    var timeline = S.scenes.map(function (sc, i) {
      var pid = sc.char || (S.charMode === 'custom' ? 'custom' : (S.charId || 'default'));
      var side = sc.side || S.charSide;
      var charId = 'default';
      if (pid === 'none') charId = 'none';
      else if (pid !== (S.charMode === 'custom' ? 'custom' : (S.charId || 'default')) || side !== S.charSide) {
        charId = charSetId(pid, side);
      }
      var row = {
        text: sc.text || '',
        image: sceneImageSpec(sc),
        expression: sc.expression || 'base',
        kenburns: sc.kenburns || 'in',
        char: charId,
        seconds: Math.max(2, Math.min(30, Math.round((sc.text || '').length / 4.6) + 1))
      };
      if (sc.voice) row.voice = sc.voice;
      if (sc.sfx) row.sfx = sc.sfx;
      return row;
    });
    if (Object.keys(extra).length) cfg.characters = extra;
    /* 프리뷰는 설정 JSON(script) 안에도 실어 보낸다 — 태블릿 중계(Edge Function)가
       본문의 임의 필드는 걸러내지만 script·timeline 은 그대로 넘기기 때문이다. */
    if (opts && opts.preview) cfg.preview_sample = true;
    return {
      mode: 'longform',
      action: 'render_start',
      script: JSON.stringify(cfg),
      timeline: timeline,
      top_line1: S.title || '롱폼',
      channel: lfJobChannel(),
      tts_preset: S.ttsPreset || DEFAULT_TTS_PRESET,
      voice: S.voice,
      bgm: S.bgm,
      origin: 'pickle-meeting-room'
    };
  }

  function setProgress(p, stage) {
    el('lfBar').style.width = Math.max(0, Math.min(100, p || 0)) + '%';
    if (stage) el('lfStage').textContent = stage;
  }

  function startRender(opts) {
    var isPreview = !!(opts && opts.preview);
    if (!S.scenes.length) { toast('먼저 대본을 넣고 장면을 나누세요.'); return; }
    S.title = el('lfTitle').value.trim();
    S.script = el('lfScript').value;
    S.resolution = el('lfRes').value;
    if (el('lfFps')) S.fps = Number(el('lfFps').value) || 20;
    if (el('lfEncode')) S.encodeSpeed = el('lfEncode').value || 'hw';
    if (el('lfBaseCache')) S.baseCache = !!el('lfBaseCache').checked;
    if (el('lfReuseBase')) S.reuseBase = !!el('lfReuseBase').checked;
    S.voice = el('lfVoice').value;
    if (el('lfTtsPreset')) S.ttsPreset = el('lfTtsPreset').value || DEFAULT_TTS_PRESET;
    S.bgm = el('lfBgm').value;
    S.subtitle = el('lfSub').checked;
    if (el('lfNum')) {
      S.highlightNumbers = el('lfNum').checked;
      S.autoTtsNumbers = el('lfNum').checked;
    }
    S.charSide = el('lfSide').value;
    S.charScale = Number(el('lfScale').value);
    save();

    var btn = el('lfRender');
    var pbtn = el('lfPreview');
    btn.disabled = true;
    if (pbtn) pbtn.disabled = true;
    setProgress(2, isPreview ? '샘플 4장면을 뽑을 준비 중…' : '태블릿에 작업을 걸고 있습니다…');
    var payload = buildPayload({ preview: isPreview });
    if (isPreview) payload.preview_sample = true;
    jpost(bridge() + '?action=render_start', payload).then(function (r) {
      var j = r.j || {};
      if (!j.ok || !j.jobId) {
        btn.disabled = false;
        if (pbtn) pbtn.disabled = false;
        setProgress(0, '렌더를 걸지 못했습니다: ' + (j.message || j.error || '알 수 없는 오류'));
        toast('태블릿 렌더 실패 — 상태를 확인하세요.');
        return;
      }
      S.job = { id: j.jobId, key: j.key, video: j.videoUrl || j.bridgeVideoUrl,
        startedAt: Date.now(), preview: isPreview };
      setProgress(5, isPreview ? '샘플 4장면 렌더 시작 — 발음·자막·배치를 확인하세요…'
        : '렌더 시작 — 장면 배경을 만들고 음성을 합성합니다…');
      poll();
    }).catch(function (e) {
      btn.disabled = false;
      if (pbtn) pbtn.disabled = false;
      setProgress(0, '렌더 요청 실패: ' + e.message);
    });
  }

  function poll() {
    if (!S.job) return;
    clearTimeout(S.polling);
    jget(bridge() + '?action=render_job&id=' + encodeURIComponent(S.job.id)).then(function (r) {
      var j = r.j || {};
      var st = j.status || 'unknown';
      setProgress(j.progress || 3, j.stage || '렌더 중…');
      if (st === 'done') {
        el('lfRender').disabled = false;
        if (el('lfPreview')) el('lfPreview').disabled = false;
        setProgress(100, (S.job && S.job.preview) || j.preview
          ? '샘플 프리뷰 완료 — 확인했으면 🎬 본편 렌더를 누르세요(같은 장면은 캐시로 바로).'
          : '완료 — 아래에서 미리보기·다운로드하세요.');
        showResult();
        tabletStatus();
        return;
      }
      if (st === 'error') {
        el('lfRender').disabled = false;
        if (el('lfPreview')) el('lfPreview').disabled = false;
        setProgress(j.progress || 0, '오류: ' + (j.error || '렌더 실패'));
        return;
      }
      S.polling = setTimeout(poll, 3000);
    }).catch(function () {
      S.polling = setTimeout(poll, 5000);
    });
  }

  function showResult() {
    if (!S.job) return;
    var box = el('lfResult');
    var v = el('lfVideo');
    v.src = S.job.video;
    box.hidden = false;
    el('lfDownload').href = S.job.video;
    el('lfDownload').setAttribute('download', (S.title || 'longform') + '.mp4');
    el('lfYT').href = 'https://studio.youtube.com/channel/UC/videos/upload';
    v.load();
  }

  /* ── 이벤트 ────────────────────────────────────────────── */
  function bind() {
    var prevBase = el('lfPrevBase');
    if (prevBase) prevBase.addEventListener('load', sizeHairOverlay);
    window.addEventListener('resize', sizeHairOverlay);
    root.addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-lf]');
      if (b) {
        var act = b.getAttribute('data-lf');
        var i = Number(b.getAttribute('data-i'));
        if (act === 'close') { close(); return; }
        if (act === 'plan') {
          S.script = el('lfScript').value;
          S.scenes = planScenes(S.script, Number(el('lfCount').value));
          renderScenes(); save();
          toast(S.scenes.length + '장면으로 나눴습니다. 배경은 스토리에 맞는 웹툰 장소로 자동 지정됩니다.');
          return;
        }
        if (act === 'addScene') {
          S.scenes.push({ text: '', expression: 'base', kenburns: 'in', bg: 'cafe', prompt: '', image: '', bgsrc: '' });
          renderScenes(); save(); return;
        }
        if (act === 'delScene') {
          S.scenes.splice(i, 1); renderScenes(); save(); return;
        }
        if (act === 'genBg') {
          var sc = S.scenes[i];
          var p = bgPrompt(sc);
          if (!p) { toast('배경 프리셋을 고르거나 프롬프트를 넣으세요.'); return; }
          sc.image = 'ai:' + p;
          sc.bgsrc = '';
          renderScenes(); save();
          toast('이 장면은 렌더할 때 AI가 배경을 그립니다.');
          return;
        }
        if (act === 'upBg') {
          pickFile('image/*').then(function (f) {
            if (!f) return;
            fileToDataURL(f, 960, 540).then(function (url) {
              S.scenes[i].image = url;
              S.scenes[i].bgsrc = '';
              renderScenes(); save();
            });
          });
          return;
        }
        if (act === 'bgAll') {
          S.scenes.forEach(function (sc) {
            var p = bgPrompt(sc);
            if (p) sc.image = 'ai:' + p;
          });
          renderScenes(); save();
          toast('모든 장면 배경을 AI 생성으로 바꿨습니다.');
          return;
        }
        if (act === 'bgShared') {
          var n = 0;
          S.scenes.forEach(function (sc) {
            if (sc.image) return;
            if (!sharedBgPath(sc)) return;
            sc.bgsrc = 'shared'; n++;
          });
          renderScenes(); save();
          toast(n + '개 장면을 공용 배경으로 바꿨습니다. (AI 생성 한도 없이 바로 렌더)' + (n ? '' : ' — 이미 그림이 있는 장면은 그대로 둡니다.'));
          return;
        }
        if (act === 'render') { startRender(); return; }
        if (act === 'preview') { startRender({ preview: true }); return; }
        if (act === 'copyTitle') {
          var t = S.title || '';
          if (navigator.clipboard) navigator.clipboard.writeText(t).then(function () { toast('제목을 복사했습니다.'); });
          return;
        }
        if (act === 'uploadChar') {
          pickFile('image/png').then(function (f) {
            if (!f) return;
            fileToDataURL(f, 900, 1400).then(function (url) {
              S.charMode = 'custom';
              S.customFrames = { base: url };
              renderChars(); save();
              toast('내 캐릭터로 바꿨습니다(표정은 기본 이미지로 유지).');
            });
          });
          return;
        }
        if (act === 'resetChar') {
          S.charMode = 'builtin'; S.customFrames = {};
          renderChars(); save(); toast('기본 백수탈 캐릭터로 돌렸습니다.');
          return;
        }
        if (act === 'puConnect') { puConnect(); return; }
        if (act === 'puUpload') { puUpload(); return; }
        if (act === 'puClear') { PU.files = []; puRenderFiles(); puMsg(''); return; }
        if (act === 'bulkDelChar') { bulkDeleteSelectedChars(); return; }
      }
      var cdel = ev.target.closest('[data-chardel]');
      if (cdel) { deleteCharPreset(cdel.getAttribute('data-chardel')); return; }
      var pud = ev.target.closest('[data-pudel]');
      if (pud) {
        var pn = pud.getAttribute('data-pudel');
        var cp = null;
        for (var ci = 0; ci < CHAR_PRESETS.length; ci++) if (CHAR_PRESETS[ci].preset === pn) { cp = CHAR_PRESETS[ci]; break; }
        if (cp) { deleteCharPreset(cp.id); return; }
        if (!window.confirm('‘' + pn + '’ 프리셋을 태블릿에서 삭제할까요?')) return;
        charDeleteApi([pn]).then(function (j) {
          if ((j.deleted || []).indexOf(pn) >= 0 || (j.not_found || []).indexOf(pn) >= 0) {
            puList(); renderChars();
            toast('‘' + pn + '’ 프리셋을 삭제했습니다.');
          } else {
            var f0 = (j.failed || [])[0];
            toast('삭제 실패: ' + (f0 ? f0.error : '알 수 없음'));
          }
        }).catch(charDeleteError);
        return;
      }
      if (ev.target.closest('[data-charcheck],[data-charlabel]')) return;
      var tb = ev.target.closest('[data-chartab]');
      if (tb) {
        var tg = tb.getAttribute('data-chartab');
        if (tg === charTab || (tg !== 'lead' && tg !== 'support')) return;
        charTab = tg;
        /* 탭을 바꿔 그 탭에 현재 선택 캐릭터가 없으면 그 탭에서 마지막에 골랐던(없으면 첫) 캐릭터로 바꾼다 */
        if (S.charMode !== 'custom' && presetGroup(presetById(S.charId || 'default')) !== tg) {
          var visTab = CHAR_PRESETS.filter(function (p) { return presetGroup(p) === tg && charVisible(p); });
          var first = visTab[0];
          var lastId = charTabLast[tg];
          var hit = lastId && visTab.filter(function (p) { return p.id === lastId; })[0];
          if (hit || first) {
            S.charId = (hit || first).id;
            charTabLast[tg] = S.charId;
            renderChars(); renderScenes(); save();
            return;
          }
        }
        renderChars();
        return;
      }
      var hr = ev.target.closest('[data-hair]');
      if (hr) {
        var hid = hr.getAttribute('data-hair');
        S.hairId = hid;
        renderHair(); save();
        var hst = hairStyle(hid);
        toast(hid === 'none' ? '원래 머리로 돌렸습니다.' : hst.label + ' 머리로 바꿨습니다.');
        return;
      }
      var puc = ev.target.closest('[data-pu]');
      if (puc) { puSelect(puc.getAttribute('data-pu')); return; }
      var ch = ev.target.closest('[data-char]');
      if (ch) {
        var c = ch.getAttribute('data-char');
        if (c === 'custom') { S.charMode = 'custom'; }
        else { S.charMode = 'builtin'; S.charId = c; charTabLast[charTab] = c; }
        renderChars(); renderScenes(); save();
        toast(S.charMode === 'custom' ? '내 캐릭터로 바꿨습니다.' : presetById(c).label + ' 캐릭터를 고릅니다.');
      }
    });

    root.addEventListener('input', function (ev) {
      var t = ev.target;
      if (t.id === 'lfTitle') S.title = t.value;
      if (t.id === 'lfScript') S.script = t.value;
      var i = t.getAttribute && t.getAttribute('data-i');
      var f = t.getAttribute && t.getAttribute('data-f');
      if (i != null && f) {
        var sc = S.scenes[Number(i)];
        if (!sc) return;
        sc[f] = t.value;
        if (f === 'bg') { sc.image = ''; sc.prompt = ''; renderScenes(); }
        updateSum(); save();
      }
    });

    root.addEventListener('change', function (ev) {
      var t = ev.target;
      if (t.id === 'lfCharAll') {
        var visAllTab = CHAR_PRESETS.filter(function (p) { return presetGroup(p) === charTab && charVisible(p); });
        visAllTab.forEach(function (p) { if (t.checked) charSel[p.id] = true; else delete charSel[p.id]; });
        renderChars();
        return;
      }
      if (t.getAttribute && t.getAttribute('data-charcheck') != null) {
        var cid = t.getAttribute('data-charcheck');
        if (t.checked) charSel[cid] = true; else delete charSel[cid];
        var cell = t.closest('[data-charcell]');
        if (cell) cell.classList.toggle('is-sel', !!t.checked);
        updateCharBulkUi();
        return;
      }
      if (t.id === 'lfRes') { S.resolution = t.value; save(); }
      if (t.id === 'lfFps') { S.fps = Number(t.value) || 20; save(); }
      if (t.id === 'lfEncode') { S.encodeSpeed = t.value; save(); }
      if (t.id === 'lfBaseCache') { S.baseCache = t.checked; save(); }
      if (t.id === 'lfReuseBase') { S.reuseBase = t.checked; save(); }
      if (t.id === 'lfNum') {
        S.highlightNumbers = t.checked; S.autoTtsNumbers = t.checked; save();
      }
      if (t.id === 'lfTtsPreset') { S.ttsPreset = t.value || DEFAULT_TTS_PRESET; syncTtsPresetUi(); save(); }
      if (t.id === 'lfVoice') { S.voice = t.value; save(); }
      if (t.id === 'lfBgm') { S.bgm = t.value; save(); }
      if (t.id === 'lfSub') { S.subtitle = t.checked; save(); }
      if (t.id === 'lfSide') { S.charSide = t.value; save(); }
      if (t.id === 'lfScale') { S.charScale = Number(t.value); save(); }
      var si = t.getAttribute && t.getAttribute('data-i');
      var sf = t.getAttribute && t.getAttribute('data-f');
      if (si != null && sf) {
        var ssc = S.scenes[Number(si)];
        if (ssc) {
          ssc[sf] = t.value;
          if (sf === 'char' || sf === 'side' || sf === 'bgsrc') renderScenes();
          save();
        }
      }
      if (t.getAttribute && t.getAttribute('data-part')) {
        var key = t.getAttribute('data-part');
        var file = t.files && t.files[0];
        if (!file) return;
        fileToDataURL(file, 900, 1400).then(function (url) {
          S.charMode = 'custom';
          S.customFrames[key] = url;
          renderParts(); renderChars(); save();
          toast(PART_LABELS[key] + ' 파츠를 넣었습니다.');
        });
      }
    });
  }

  /* ── 열기/닫기 ─────────────────────────────────────────── */
  function open() {
    if (!root) build();
    load();
    hydrate();
    root.hidden = false;
    document.body.style.overflow = 'hidden';
    /* hidden 상태에서 hydrate 되면 미리보기 img 크기(clientWidth)가 0이라 머리 합성 위치가 잡히지 않는다 — 표시 후 다시 계산 */
    renderHairPreview();
    if (window.requestAnimationFrame) window.requestAnimationFrame(function () { sizeHairOverlay(); });
    try { history.replaceState(null, '', location.pathname + '?view=longform'); } catch (e) { /* ignore */ }
    tabletStatus();
  }

  function close() {
    if (!root) return;
    root.hidden = true;
    document.body.style.overflow = '';
    clearTimeout(S.polling);
    try { history.replaceState(null, '', location.pathname); } catch (e) { /* ignore */ }
    if (window.PickleShell && window.PickleShell.go) window.PickleShell.go('shorts');
  }

  charHiddenLoad();
  load();
  window.LongformStudio = {
    open: open,
    close: close,
    isOpen: function () { return !!root && !root.hidden; }
  };

  document.addEventListener('DOMContentLoaded', function () {
    var p = null;
    try { p = new URLSearchParams(location.search); } catch (e) { p = null; }
    if (p && p.get('view') === 'longform') setTimeout(open, 120);
  });
  try {
    var p2 = new URLSearchParams(location.search);
    if (p2.get('view') === 'longform') setTimeout(open, 400);
  } catch (e) { /* ignore */ }
})();
