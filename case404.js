/* ──────────────────────────────────────────────────────────────
   case404.js — 🕵️ 『케이스 404』 전용 롱폼 제작소 (?view=case404) · v3.12.52 (2026-12-26)
   · v3.12.59 (2026-12-27) 렌더 결과 영역 추가 — 완료된 job id 로 render_job 조회 → MP4·무자막본(nosub)·540p 검수본 다운로드 버튼(URL 있을 때만 표시) · 마지막 job id localStorage 기억
   · v3.12.58 (2026-12-26) 상단 채널 전환 탭에 [🎬 2인 애니 ?view=duoanime](duoanime.js/css) 추가 — 기존 화면·데이터 변경 없음
   확정 시안(downloads/case404_studio_mockup.png · 태희님 "합격 이렇게 하자")을 그대로 구현.
   ① 상단 고정 규칙 바 — 노션 마스터 1~10절 링크 + 핵심 규칙 칩 4 · 금지 칩 4
   ② 사건 에피소드 보드 — 실제 노션 업로드 캘린더 · YouTube 실측 기준(EP01~EP05 공개 완료 · EP06 자막 재합성 · EP07 기획 대기)
   ③ 무누락 4단계 게이트 표 — 컷별 ① 분해 ② 프롬프트 ③ 크롭 O/X ④ 잠금해제 · localStorage 저장
   ④ 전용 보이스 · AI BGM — ai_bgm_pool.js(manifest.json 단일 정본 · 36곡) 에서 전체 곡을 로드
      필터 칩(전체 36 · 케이스 404 7 · 엑스의 고백·쇼츠 29) · <audio> 미리듣기 · 자동 트림(auto_trim·loop·fade)
      (Lucky 7 은 절대 포함하지 않는다) · 철제 사물함 엔딩 스탬프 프리뷰
   ⑤ 태블릿 8788 렌더 · 업로드 게이트 — tablet-bridge render_status 실시간 배지 · 체크리스트 4종(localStorage) ·
      '4단계 QC만 실행' / '렌더 실행 (nosub 포함)' 은 안전한 확인 모달만 연다(자동 렌더 발사 없음)
   · 기존 ?view=longform (엑스의 고백 워잭 제작실) 은 건드리지 않는다. 상단 채널 탭으로만 서로 오간다.
   ────────────────────────────────────────────────────────────── */
(function () {
  'use strict';

  var CFG = window.PICKLE_ROOM_CONFIG || {};
  var LS_GATE = 'pickle_case404_gate_v1';
  var LS_CHECK = 'pickle_case404_rendercheck_v1';
  var LS_BGM = 'pickle_case404_bgm_pick_v1';
  var LS_BGM_TRIM = 'pickle_case404_bgm_trim_v1';
  var POOL = window.AiBgmPool || null;     /* 🎼 ai_bgm_pool.js — manifest.json 단일 정본 공용 헬퍼 */
  var MASTER_URL = 'https://app.notion.com/p/404-44084f0c8f19812f955df30640a567c4';
  var MANIFEST_PATH = 'render/bgm/ai_music/manifest.json';
  var BGM_DIR = 'render/bgm/ai_music/';

  /* ── ② 사건 에피소드 보드 — 2026-12-26 실측(업로드 캘린더 · YouTube 대시보드 · 회의실) ── */
  var EPISODES = [
    { ep: 'EP01', name: '후쿠야마 주부 살해 사건', full: '일본 미제사건 20년, DNA가 밝힌 후쿠야마 주부 살해 사건',
      len: '9:01', stage: 'pub', stageLabel: '공개 완료', nosub: '보관', owner: '마지',
      date: '2026-12-21', url: 'https://www.youtube.com/watch?v=bAfdaoCxr9c' },
    { ep: 'EP02', name: '나고야 주부 사건', full: '26년 만에 풀린 나고야 주부 사건 — 남편이 월세 내며 지킨 현관의 피',
      len: '10:37', stage: 'pub', stageLabel: '공개 완료', nosub: '보관', owner: '마지',
      date: '2026-12-23', url: 'https://www.youtube.com/watch?v=KapuRoavNqo' },
    { ep: 'EP03', name: '일란성 쌍둥이 38년 미제', full: '38년 만에 풀린 일란성 쌍둥이 미제사건 — DNA가 100% 같았던 형제를 가른 단 하나의 차이',
      len: '10:32', stage: 'pub', stageLabel: '공개 완료', nosub: '보관', owner: '마지',
      date: '2026-12-24', url: 'https://www.youtube.com/watch?v=Svgxu0dX5ug' },
    { ep: 'EP04', name: '2000 도쿄 세타가야 일가족', full: '일가족을 살해하고 아이스크림까지 먹었다 — 경찰 30만 명이 25년째 놓친 범인',
      len: '9:36', stage: 'pub', stageLabel: '공개 완료', nosub: '보관', owner: '마지',
      date: '2026-12-25', url: 'https://www.youtube.com/watch?v=MhBk6LrnZGc' },
    { ep: 'EP05', name: '1945 소더 5남매 (81년 미제)', full: '유해가 한 구도 없었다 — 크리스마스에 사라진 5남매 (81년 미제)',
      len: '9:11', stage: 'pub', stageLabel: '공개 완료', nosub: '보관', owner: '마지',
      date: '2026-12-25', url: 'https://www.youtube.com/watch?v=_MI3k_nzXJ8' },
    { ep: 'EP06', name: '1968 일본 3억 엔 사건', full: '1968 일본 3억 엔 사건',
      len: '8:51', stage: 'pub', stageLabel: '공개 완료', nosub: '보관', owner: '나라',
      date: '2026-12-26', url: 'https://www.youtube.com/watch?v=A8oC2x5z6Cc' },
    { ep: 'EP07', name: '(다음 해외 블루오션 사건)', full: '다음 해외 블루오션 사건 (기획 대기)',
      len: '목표 9분', stage: 'plan', stageLabel: '기획 대기', nosub: '자동 저장', owner: '미정',
      date: '', url: '' }
  ];

  /* ── ③ 무누락 4단계 게이트 표 — 시안 예시 4컷 ── */
  var STEP_DEFS = [
    { key: 's1', label: '① 분해', title: '① 컷별 내레이션 요소 분해 — 내레이션 문장을 요소 단위로 쪼개 표로 만든다' },
    { key: 's2', label: '② 프롬프트', title: '② 프롬프트 100% 반영 — 분해한 요소를 하나도 빠뜨리지 않고 프롬프트에 넣는다' },
    { key: 's3', label: '③ 크롭', title: '③ 확대 크롭 O/X — 확대 크롭으로 항목별 O/X 를 매긴다 (그리드만 보고 통과 금지)' },
    { key: 'lock', label: '④ 잠금해제', title: '④ 전 항목 O 확인 후 완료·업로드 잠금 해제' }
  ];
  var DEFAULT_CUTS = [
    { id: 'S01', factor: '어두운 현장 딤 + 모순 키워드 (민무늬 검정 X)', crop: '확대 크롭 눈검수 · 분홍 번짐 0',
      steps: { s1: true, s2: true, s3: true, lock: true } },
    { id: 'S14', factor: '여성 캐릭터 긴 머리 · 여성 실루엣 명시', crop: '남성 혼동 여부 크롭 대조',
      steps: { s1: true, s2: true, s3: true, lock: true } },
    { id: 'S38', factor: "전화 벨 현실 SFX('따르르르릉') + 핵심 컷 I2V", crop: '대사 ↔ SFX 누락 체크',
      steps: { s1: true, s2: true, s3: true, lock: true } },
    { id: 'S60', factor: '자막: TTS 독음 한글 숫자 → 아라비아 숫자', crop: '<code>오십팔 년</code> 1건 검출됨',
      steps: { s1: true, s2: true, s3: false, lock: false } }
  ];

  /* ── ⑤ 렌더 체크리스트 4종 ── */
  var CHECK_DEFS = [
    { key: 'nosub', label: '무자막 원본(nosub) 동시 출력' },
    { key: 'srt', label: 'CC/SRT 아라비아 숫자 별도 생성' },
    { key: 'hook', label: '0~3초 결론형 훅 + 썸네일 A/B' },
    { key: 'lufs', label: '-14.5 LUFS · 분홍 번짐 체크' }
  ];
  var DEFAULT_CHECKS = { nosub: true, srt: true, hook: true, lufs: true };

  /* manifest 를 못 불러왔을 때만 쓰는 안전 목록 (실제 manifest 2026-12-26 case404 7곡과 같은 내용) */
  var FALLBACK_BGM = [
    { id: 'ai_music_case404_epic_suspense', file: 'case404_epic_suspense_bgm.mp3', title: 'Epic Suspense', mood: '미스터리 · 긴장', seconds: 119 },
    { id: 'ai_music_case404_trailer_choir', file: 'case404_trailer_choir_bgm.mp3', title: 'Trailer Choir & BRAAAM', mood: '오프닝/반전 클라이맥스용', seconds: 88 },
    { id: 'ai_music_case404_calm_underscore', file: 'case404_calm_underscore_bgm.mp3', title: 'Calm Investigation Underscore', mood: '내레이션 본편용', seconds: 150 },
    { id: 'ai_music_case404_tension_riser', file: 'case404_tension_riser_bgm.mp3', title: 'Tension Riser Build', mood: '하이라이트/반전 직전 빌드업용', seconds: 103 },
    { id: 'ai_music_case404_dark_eerie', file: 'case404_dark_eerie_bgm.mp3', title: 'Dark Eerie Cold Case', mood: '사건 현장/미제 으스스 구간용', seconds: 115 },
    { id: 'ai_music_case404_plot_twist', file: 'case404_plot_twist_cut.mp3', title: 'Plot Twist Reveal', mood: '반전·쇼크 리빌 포인트용', seconds: 34 },
    { id: 'ai_music_case404_ending_piano', file: 'case404_ending_piano_bgm.mp3', title: 'Ending Memorial Piano', mood: '엔딩 여운/추모 마무리용', seconds: 107 }
  ];

  var root = null;
  var gateState = {};       /* { S01: {s1:true,...}, ... } */
  var checks = {};          /* { nosub:true, ... } */
  var bgmTracks = [];       /* manifest 단일 정본 전체 곡 (36 · Lucky 7 제외) */
  var bgmTotalCount = null; /* manifest 전체 곡 수(36) */
  var bgmSource = '';       /* manifest | fallback */
  var bgmFilter = 'all';    /* all | case404 | xgoback — 기본 전체 */
  var bgmTrimPref = { mode: 'auto', sec: '' };   /* ✂️ 자동 트림 시작 지점 — auto | recommended | custom */
  var bgmPlayingId = null;
  var bgmPickId = '';
  var tabletInfo = null;

  /* ── 유틸 ─────────────────────────────────────────────────── */
  function el(id) { return root ? root.querySelector('#' + id) : null; }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function fmtDur(sec) {
    var s = Math.max(0, Math.round(Number(sec) || 0));
    return Math.floor(s / 60) + ':' + ('0' + (s % 60)).slice(-2);
  }
  function toast(msg) {
    var t = root && root.querySelector('.c404-toast');
    if (!t) return;
    t.textContent = msg;
    t.dataset.on = '1';
    clearTimeout(t._t);
    t._t = setTimeout(function () { t.dataset.on = '0'; }, 2800);
  }
  function tryGet(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function trySet(key, val) { try { localStorage.setItem(key, val); } catch (e) { /* ignore */ } }

  /* ── ③ 게이트 상태 — localStorage ─────────────────────────── */
  function loadGate() {
    gateState = {};
    var saved = null;
    try { saved = JSON.parse(tryGet(LS_GATE) || 'null'); } catch (e) { saved = null; }
    DEFAULT_CUTS.forEach(function (c) {
      var base = { s1: !!c.steps.s1, s2: !!c.steps.s2, s3: !!c.steps.s3, lock: !!c.steps.lock };
      var s = saved && saved[c.id];
      if (s && typeof s === 'object') {
        base = { s1: !!s.s1, s2: !!s.s2, s3: !!s.s3, lock: !!s.lock };
        if (!(base.s1 && base.s2 && base.s3)) base.lock = false;
      }
      gateState[c.id] = base;
    });
  }
  function saveGate() {
    var out = {};
    DEFAULT_CUTS.forEach(function (c) { out[c.id] = gateState[c.id]; });
    trySet(LS_GATE, JSON.stringify(out));
  }
  function cutPass(cutId) {
    var s = gateState[cutId] || {};
    return !!(s.s1 && s.s2 && s.s3 && s.lock);
  }
  function gateSummary() {
    var passed = 0;
    DEFAULT_CUTS.forEach(function (c) { if (cutPass(c.id)) passed++; });
    return { passed: passed, total: DEFAULT_CUTS.length, allPass: passed === DEFAULT_CUTS.length };
  }

  /* ── ⑤ 체크리스트 — localStorage ──────────────────────────── */
  function loadChecks() {
    checks = {};
    var saved = null;
    try { saved = JSON.parse(tryGet(LS_CHECK) || 'null'); } catch (e) { saved = null; }
    CHECK_DEFS.forEach(function (c) {
      checks[c.key] = (saved && typeof saved[c.key] === 'boolean') ? saved[c.key] : !!DEFAULT_CHECKS[c.key];
    });
  }
  function saveChecks() { trySet(LS_CHECK, JSON.stringify(checks)); }

  function loadBgmPick() {
    bgmPickId = tryGet(LS_BGM) || '';
  }
  function saveBgmPick() { trySet(LS_BGM, bgmPickId || ''); }
  function loadBgmTrim() {
    if (POOL && POOL.loadTrimPref) { bgmTrimPref = POOL.loadTrimPref('case404'); return; }
    try {
      var raw = JSON.parse(tryGet(LS_BGM_TRIM) || 'null');
      if (raw && typeof raw === 'object') bgmTrimPref = { mode: raw.mode || 'auto', sec: raw.sec == null ? '' : String(raw.sec) };
    } catch (e) { /* ignore */ }
  }
  function saveBgmTrim() {
    if (POOL && POOL.saveTrimPref) { POOL.saveTrimPref('case404', bgmTrimPref); return; }
    trySet(LS_BGM_TRIM, JSON.stringify(bgmTrimPref));
  }

  /* ── 화면 마크업 ──────────────────────────────────────────── */
  function chipsHtml() {
    var core = ['테가미풍 로우폴리 3D + 실사', 'Rasalgethi · 1.15x 통배치', '목표 9~15분', 'EP05+ 10절 적용'];
    var ban = ['빨간 HUD 금지', 'AI생성 라벨 금지', 'EP.XX 표기 금지', 'N 해 읽기 금지'];
    return core.map(function (t) { return '<span class="c404-rchip">' + esc(t) + '</span>'; }).join('') +
      ban.map(function (t) { return '<span class="c404-rchip ban">' + esc(t) + '</span>'; }).join('');
  }

  function build() {
    root = document.createElement('div');
    root.className = 'c404-shell';
    root.id = 'case404View';
    root.hidden = true;
    root.innerHTML =
      '<header class="c404-top">' +
        '<button type="button" class="c404-back" data-c404="close">← 나가기</button>' +
        '<span class="c404-branddot" aria-hidden="true"></span>' +
        '<h2>🕵️ 롱폼 제작소 · 케이스 404</h2>' +
        '<span class="c404-sub">테가미풍 로우폴리 3D + 실사 · 전용 제작소</span>' +
        '<span class="c404-spacer"></span>' +
        '<div class="c404-badges">' +
          '<span class="c404-pill" id="c404Tablet" data-state="none">● 태블릿 확인 중…</span>' +
          '<span class="c404-pill" id="c404BgmBadge">🎼 AI BGM 36곡 · 전체 사용 가능</span>' +
          '<span class="c404-pill amber">v' + esc(CFG.appVersion || '3.12.52') + '</span>' +
        '</div>' +
      '</header>' +
      '<div class="c404-scroll">' +
        '<div class="c404-wrap">' +
          /* 채널 전환 탭 */
          '<div class="c404-chtabs" role="tablist" aria-label="롱폼 제작소 채널 전환">' +
            '<button type="button" class="c404-chtab" role="tab" aria-selected="false" data-c404="tabLongform">🗣️ 엑스의 고백 <span class="sub">?view=longform</span></button>' +
            '<button type="button" class="c404-chtab active" role="tab" aria-selected="true" aria-current="page" data-c404="tabCase404">🕵️ 케이스 404 <span class="sub">?view=case404</span></button>' +
            '<button type="button" class="c404-chtab" role="tab" aria-selected="false" data-c404="tabDuoAnime">🎬 2인 애니 <span class="sub">?view=duoanime</span></button>' +
            '<span class="c404-chtab-note">← 상단 탭으로 채널 전환 (주소 ?view=case404 직행 가능)</span>' +
          '</div>' +
          /* 상단 고정 규칙 바 */
          '<div class="c404-rulebar">' +
            '<div class="c404-rulechips">' + chipsHtml() + '</div>' +
            '<a class="c404-rulelink" href="' + MASTER_URL + '" target="_blank" rel="noopener">↗ 노션 마스터 1~10절</a>' +
          '</div>' +
          '<div class="c404-grid">' +
            /* 왼쪽 열 */
            '<div class="c404-col">' +
              '<section class="c404-card" aria-label="사건 에피소드 보드">' +
                '<h2>📂 사건 에피소드 보드 <span class="c404-meta" id="c404EpMeta">전체 7편 · EP05+ 10절 기준 자동 체크</span></h2>' +
                '<div class="c404-tablewrap"><table class="c404-table">' +
                  '<thead><tr><th>편</th><th>사건명</th><th>길이</th><th>단계</th><th>무자막 원본</th><th>담당</th></tr></thead>' +
                  '<tbody id="c404EpBody"></tbody>' +
                '</table></div>' +
              '</section>' +
              '<section class="c404-card" aria-label="무누락 4단계 게이트 표">' +
                '<h2>✅ 무누락 4단계 게이트 표 <span class="c404-meta">전 항목 O 전까지 완료/업로드 잠금</span></h2>' +
                '<div id="c404GateRows"></div>' +
                '<div class="c404-gate-foot">' +
                  '<span class="c404-lock" id="c404GateLock" data-locked="1">🔒 확인 중…</span>' +
                  '<button type="button" class="c404-mini" data-c404="resetGate">예시 상태로 되돌리기</button>' +
                '</div>' +
              '</section>' +
            '</div>' +
            /* 오른쪽 열 */
            '<div class="c404-col">' +
              '<section class="c404-card" aria-label="전용 보이스 · AI BGM 전체 36곡">' +
                '<h2>🎙️ 전용 보이스 · AI BGM (전체 36곡) <span class="c404-meta">단일 정본 manifest · Lucky 7 영구 제외</span></h2>' +
                '<div class="c404-kvbox">' +
                  '<div class="c404-kv"><div class="k">메인 내레이터</div><div class="v">Rasalgethi · 1.15x</div></div>' +
                  '<div class="c404-kv"><div class="k">호출 방식</div><div class="v">1회 통배치 (최대 2분할)</div></div>' +
                '</div>' +
                '<div class="abp-chips" id="c404BgmChips" role="group" aria-label="AI BGM 필터"></div>' +
                '<div class="c404-bgm-list" id="c404BgmList"><div class="c404-bgm-loading">🎼 AI BGM manifest 불러오는 중…</div></div>' +
                '<div class="abp-trimbox" id="c404BgmTrim"></div>' +
                '<div class="c404-bgm-foot" id="c404BgmFoot">render/bgm/ai_music/manifest.json 단일 정본에서 전체 곡을 자동 로드</div>' +
                '<div class="c404-stampbox">' +
                  '<div class="c404-stamp">CASE 404</div>' +
                  '<div class="c404-stampnote">철제 사물함 엔딩 스탬프 프리뷰<br><span>(구독·좋아요 추가 여부 대기)</span></div>' +
                '</div>' +
              '</section>' +
              '<section class="c404-card" aria-label="태블릿 8788 렌더 · 업로드 게이트">' +
                '<h2>🚀 태블릿 8788 렌더 · 업로드 게이트 <span class="c404-meta">longform-nosub 지원</span></h2>' +
                '<div class="c404-tabletline">' +
                  '<span class="c404-pill" id="c404Tablet2" data-state="none">● 태블릿 확인 중…</span>' +
                  '<span class="c404-tabletdetail" id="c404TabletDetail"></span>' +
                  '<button type="button" class="c404-mini" data-c404="refreshTablet">↻ 다시 확인</button>' +
                '</div>' +
                '<div class="c404-checks" id="c404Checks"></div>' +
                '<div class="c404-btnrow">' +
                  '<button type="button" class="c404-btn sub" data-c404="qcModal">🔍 4단계 QC만 실행</button>' +
                  '<button type="button" class="c404-btn primary" id="c404RenderBtn" data-c404="renderModal">🎬 렌더 실행 (nosub 포함)</button>' +
                '</div>' +
                '<div class="c404-renderhint" id="c404RenderHint"></div>' +
                /* v3.12.59 — 렌더 결과 영역: 완료된 job id 로 render_job 조회 → MP4·무자막본·540p 다운로드(URL 있을 때만 버튼 표시) */
                '<div class="c404-jobline">' +
                  '<input type="text" class="c404-jobid" id="c404JobId" placeholder="완료된 렌더 job id" autocomplete="off" spellcheck="false" aria-label="렌더 작업 ID" />' +
                  '<button type="button" class="c404-mini" data-c404="loadJob">↻ 결과 불러오기</button>' +
                '</div>' +
                '<div class="c404-result" id="c404Result" hidden>' +
                  '<video id="c404Video" controls playsinline></video>' +
                  '<div class="c404-resultbar">' +
                    '<a class="c404-btn sub" id="c404Dl" download="case404.mp4" hidden>⬇ MP4</a>' +
                    '<a class="c404-btn sub" id="c404DlNosub" download="case404_nosub.mp4" hidden>⬇ 무자막본 (nosub)</a>' +
                    '<a class="c404-btn sub" id="c404Dl540" download="case404_540p.mp4" hidden>⬇ 540p 검수본</a>' +
                  '</div>' +
                  '<div class="c404-jobmeta" id="c404JobMeta"></div>' +
                '</div>' +
              '</section>' +
            '</div>' +
          '</div>' +
        '</div>' +
      '</div>' +
      '<audio id="c404BgmAudio" preload="none"></audio>' +
      '<div class="c404-modal" id="c404Modal" hidden role="dialog" aria-modal="true" aria-labelledby="c404ModalTitle">' +
        '<div class="c404-modal-box" id="c404ModalBox"></div>' +
      '</div>' +
      '<div class="c404-toast" id="c404Toast" role="status" aria-live="polite"></div>';
    document.body.appendChild(root);
    bind();
    renderEpisodes();
    loadChecks();
    renderGate();
    renderChecks();
    loadBgmPick();
    loadBgmTrim();
    var au = el('c404BgmAudio');
    if (au) {
      au.addEventListener('ended', function () { bgmPlayingId = null; renderBgmList(); });
      au.addEventListener('error', function () {
        if (bgmPlayingId) { bgmPlayingId = null; renderBgmList(); toast('미리듣기를 재생하지 못했습니다.'); }
      });
    }
  }

  /* ── ② 에피소드 보드 렌더 ─────────────────────────────────── */
  function renderEpisodes() {
    var body = el('c404EpBody');
    if (!body) return;
    body.innerHTML = EPISODES.map(function (e) {
      var evt = e.url
        ? '<a href="' + esc(e.url) + '" target="_blank" rel="noopener" title="' + esc(e.full) + '">' + esc(e.name) + '</a><span class="yt">↗</span>'
        : esc(e.name);
      return '<tr>' +
        '<td class="ep">' + esc(e.ep) + '</td>' +
        '<td class="evt" title="' + esc(e.full) + '">' + evt + '</td>' +
        '<td class="len">' + esc(e.len) + '</td>' +
        '<td><span class="c404-st ' + esc(e.stage) + '">' + esc(e.stageLabel) + '</span></td>' +
        '<td class="nosub' + (e.nosubWait ? ' wait' : '') + '">' + esc(e.nosub) + '</td>' +
        '<td class="owner">' + esc(e.owner) + '</td>' +
        '</tr>';
    }).join('');
    var meta = el('c404EpMeta');
    if (meta) {
      var pub = EPISODES.filter(function (e) { return e.stage === 'pub'; }).length;
      meta.textContent = '전체 ' + EPISODES.length + '편 · 공개 ' + pub + '편 · EP05+ 10절 기준 자동 체크';
    }
  }

  /* ── ③ 게이트 표 렌더 ─────────────────────────────────────── */
  function stepBtn(cutId, def, st) {
    var on = !!st[def.key];
    var extra = '';
    var txt = def.label;
    if (def.key === 's3') txt = '③ 크롭 <b>' + (on ? 'O' : 'X') + '</b>';
    else if (def.key === 'lock') txt = '④ 잠금해제' + (on ? ' <b>✓</b>' : '');
    else txt = def.label + ' <b>' + (on ? '✓' : '–') + '</b>';
    if (def.key === 's3') extra = ' ox' + (on ? ' on' : '');
    else if (def.key === 'lock') extra = ' lock' + (on ? ' on' : '');
    else extra = on ? ' on' : '';
    return '<button type="button" class="c404-step' + extra + '" data-cut="' + esc(cutId) + '" data-step="' + def.key +
      '" aria-pressed="' + (on ? 'true' : 'false') + '" title="' + esc(def.title) + '">' + txt + '</button>';
  }
  function renderGate() {
    var box = el('c404GateRows');
    if (!box) return;
    box.innerHTML = DEFAULT_CUTS.map(function (c) {
      var st = gateState[c.id] || {};
      var pass = cutPass(c.id);
      var steps12 = stepBtn(c.id, STEP_DEFS[0], st) + stepBtn(c.id, STEP_DEFS[1], st);
      var steps34 = stepBtn(c.id, STEP_DEFS[2], st) + stepBtn(c.id, STEP_DEFS[3], st);
      return '<div class="c404-gate-row" data-cutrow="' + esc(c.id) + '">' +
        '<div class="c404-cut-id">' + esc(c.id) + '</div>' +
        '<div class="c404-gate-cell"><div class="c404-gate-text">' + c.factor + '</div><div class="c404-steps">' + steps12 + '</div></div>' +
        '<div class="c404-gate-cell"><div class="c404-gate-text">' + c.crop + '</div><div class="c404-steps">' + steps34 + '</div></div>' +
        '<span class="c404-ox ' + (pass ? 'o' : 'x') + '" data-ox="' + esc(c.id) + '">' + (pass ? 'O 통과' : 'X 보류') + '</span>' +
        '</div>';
    }).join('');
    updateGateSummary();
  }
  function updateGateSummary() {
    var sum = gateSummary();
    var lock = el('c404GateLock');
    if (lock) {
      lock.dataset.locked = sum.allPass ? '0' : '1';
      lock.textContent = sum.allPass
        ? '🔓 전 항목 O (' + sum.passed + '/' + sum.total + '컷) — 완료·업로드 가능'
        : '🔒 통과 ' + sum.passed + '/' + sum.total + '컷 — 전 항목 O 전까지 완료·업로드 잠금';
    }
    var hint = el('c404RenderHint');
    if (hint) {
      var missChk = CHECK_DEFS.filter(function (c) { return !checks[c.key]; });
      if (sum.allPass && !missChk.length) {
        hint.className = 'c404-renderhint ok';
        hint.innerHTML = '<b>🔓 게이트 통과</b> — 4단계 게이트 전 항목 O · 체크리스트 4종 완료. 렌더 버튼을 누르면 요청 JSON 미리보기(확인 모달)가 열립니다. (자동 발사 없음)';
      } else {
        hint.className = 'c404-renderhint';
        var msg = [];
        if (!sum.allPass) msg.push('4단계 게이트 미통과 ' + sum.passed + '/' + sum.total + '컷');
        if (missChk.length) msg.push('체크리스트 ' + missChk.length + '개 미완료');
        hint.innerHTML = '<b>🔒 잠금</b> — ' + esc(msg.join(' · ')) + '. 전 항목 O 전까지 완료·업로드하지 않습니다.';
      }
    }
    var rb = el('c404RenderBtn');
    if (rb) {
      /* 버튼은 잠금이어도 눌러서 왜 못 하는지 모달로 보여 준다 (자동 렌더는 하지 않음) */
      rb.setAttribute('data-locked', sum.allPass ? '0' : '1');
    }
  }

  /* ── ⑤ 체크리스트 렌더 ────────────────────────────────────── */
  function renderChecks() {
    var box = el('c404Checks');
    if (!box) return;
    box.innerHTML = CHECK_DEFS.map(function (c) {
      return '<label class="c404-chk"><input type="checkbox" data-chk="' + esc(c.key) + '"' + (checks[c.key] ? ' checked' : '') + ' />' +
        '<span class="box" aria-hidden="true"></span><span>' + esc(c.label) + '</span></label>';
    }).join('');
  }

  /* ── ④ AI BGM manifest 로드 · 렌더 ────────────────────────── */
  function isCase404Track(t) {
    var id = String(t && t.id || '');
    var file = String(t && t.file || '');
    return id.indexOf('case404') >= 0 || file.indexOf('case404') === 0;
  }
  function isLucky7(t) {
    return /lucky\s*7/i.test(String(t && t.id || '') + ' ' + String(t && t.title || '') + ' ' + String(t && t.file || ''));
  }
  function bgmCounts() {
    if (POOL && POOL.counts) return POOL.counts(bgmTracks);
    var c = { all: bgmTracks.length, case404: 0, xgoback: 0 };
    bgmTracks.forEach(function (t) { if ((t.group || '') === 'case404') c.case404++; else c.xgoback++; });
    return c;
  }
  function bgmVisible() {
    if (POOL && POOL.filter) return POOL.filter(bgmTracks, bgmFilter);
    if (bgmFilter === 'all') return bgmTracks.slice();
    return bgmTracks.filter(function (t) { return (t.group || '') === bgmFilter; });
  }
  function bgmPickTrack() {
    return bgmTracks.filter(function (b) { return b.id === bgmPickId; })[0] || bgmTracks[0] || FALLBACK_BGM[0] || null;
  }
  function bgmTrimOpts() {
    return { shorts: false, mode: bgmTrimPref.mode || 'auto', startSec: Number(bgmTrimPref.sec) || 0 };
  }
  function bgmTrimObj() {
    var tr = bgmPickTrack();
    if (POOL && POOL.computeTrim) return POOL.computeTrim(tr, bgmTrimOpts());
    return { auto_trim: true, start_sec: Number(bgmTrimPref.sec) || 0, duration_sec: 'auto', loop_if_short: true, fade_in: 0.3, fade_out: 1.5 };
  }
  function bgmTrimText() {
    var tr = bgmPickTrack();
    if (POOL && POOL.trimText) return POOL.trimText(tr, bgmTrimOpts());
    return '';
  }
  function loadBgm() {
    var box = el('c404BgmList');
    if (box) box.innerHTML = '<div class="c404-bgm-loading">🎼 AI BGM manifest 불러오는 중…</div>';
    if (!POOL) { bgmUseFallback(); return; }
    POOL.load({ fallback: FALLBACK_BGM }).then(function (list) {
      if (!list || !list.length) { bgmUseFallback(); return; }
      bgmTracks = list;
      bgmTotalCount = list.length;
      bgmSource = POOL.source();
      if (!bgmPickId || !bgmTracks.some(function (b) { return b.id === bgmPickId; })) {
        bgmPickId = (bgmTracks.filter(function (b) { return b.group === 'case404'; })[0] || bgmTracks[0]).id;
        saveBgmPick();
      }
      renderBgmChips(); renderBgmList(); renderBgmBadge(); renderBgmTrim();
    });
  }
  function bgmUseFallback() {
    bgmTracks = (POOL && POOL.normalize) ? FALLBACK_BGM.map(POOL.normalize) : FALLBACK_BGM.slice();
    bgmTracks.forEach(function (t) { if (!t.group) t.group = 'case404'; });
    bgmSource = 'fallback';
    bgmTotalCount = bgmTracks.length;
    if (!bgmPickId || !bgmTracks.some(function (b) { return b.id === bgmPickId; })) bgmPickId = bgmTracks[0].id;
    renderBgmChips(); renderBgmList(); renderBgmBadge(); renderBgmTrim();
  }
  function renderBgmChips() {
    var host = el('c404BgmChips');
    if (!host) return;
    if (POOL && POOL.chipHtml) { host.innerHTML = POOL.chipHtml(bgmCounts(), bgmFilter, 'data-c404-bgm-chip'); return; }
    host.innerHTML = '';
  }
  function renderBgmBadge() {
    var badge = el('c404BgmBadge');
    if (badge) {
      badge.textContent = '🎼 AI BGM ' + (bgmTotalCount || bgmTracks.length || 36) + '곡 · 전체 사용 가능';
    }
    var foot = el('c404BgmFoot');
    if (foot) {
      var c = bgmCounts();
      foot.textContent = bgmSource === 'manifest'
        ? 'manifest.json 단일 정본 · 전체 ' + c.all + '곡 (케이스 404 ' + c.case404 + ' · 엑스의 고백·쇼츠 ' + c.xgoback + ' · Lucky 7 제외) · ▶ 미리듣기 · 행을 누르면 렌더 BGM 선택 · 모든 곡에 자동 트림 적용'
        : '⚠ manifest 를 불러오지 못해 기본 목록으로 표시합니다 (' + c.all + '곡 · Lucky 7 제외)';
    }
  }
  function bgmFileUrl(t) {
    if (t && t.url) return t.url;
    var f = String(t && (t.file || t.path) || '');
    var path = f.indexOf('/') >= 0 ? f : (BGM_DIR + f);
    try { return new URL(path, location.href).href; } catch (e) { return path; }
  }
  function renderBgmTrim() {
    var host = el('c404BgmTrim');
    if (!host) return;
    var tr = bgmPickTrack();
    if (!tr) { host.innerHTML = ''; return; }
    var rec = (POOL && POOL.recommendedStart) ? POOL.recommendedStart(tr) : 0;
    var mode = bgmTrimPref.mode || 'auto';
    var sec = bgmTrimPref.sec === '' ? '' : String(bgmTrimPref.sec);
    host.innerHTML =
      '<div class="abp-trimline">✂️ <b>자동 트림</b> — ' + esc(bgmTrimText()) + '</div>' +
      '<div class="abp-trimrow">' +
        '<label>시작 지점</label>' +
        '<button type="button" class="abp-trimbtn' + (mode === 'auto' ? ' on' : '') + '" data-c404-trim="auto" aria-pressed="' + (mode === 'auto') + '">자동 (0초)</button>' +
        '<button type="button" class="abp-trimbtn' + (mode === 'recommended' ? ' on' : '') + '" data-c404-trim="recommended" aria-pressed="' + (mode === 'recommended') + '">추천 구간 (' + fmtDur(rec) + ')</button>' +
        '<button type="button" class="abp-trimbtn' + (mode === 'custom' ? ' on' : '') + '" data-c404-trim="custom" aria-pressed="' + (mode === 'custom') + '">직접 입력</button>' +
        '<input type="number" class="abp-trimsec" id="c404BgmTrimSec" min="0" step="1" placeholder="초" value="' + esc(sec) + '"' + (mode === 'custom' ? '' : ' disabled') + ' aria-label="BGM 시작 지점(초)" />' +
        '<span style="font-size:10.5px;opacity:.7">초</span>' +
      '</div>';
  }
  function renderBgmList() {
    var box = el('c404BgmList');
    if (!box) return;
    var list = bgmVisible();
    if (!list.length) { box.innerHTML = '<div class="c404-bgm-loading">이 필터에 곡이 없습니다.</div>'; return; }
    box.innerHTML = list.map(function (t) {
      var playing = bgmPlayingId === t.id;
      var pick = bgmPickId === t.id;
      var sub = String(t.label || t.title || '').replace(/^AI 생성 BGM · /, '');
      var tag = (t.group === 'case404') ? '🕵️ 케이스 404' : '🎬 엑스의 고백·쇼츠';
      return '<div class="c404-bgm-item' + (pick ? ' on' : '') + '" data-bgm-pick="' + esc(t.id) + '" role="button" tabindex="0" aria-pressed="' + (pick ? 'true' : 'false') + '" title="' + esc(t.note || t.title) + '">' +
        '<div class="c404-bgm-info">' +
          '<div class="c404-bgm-name">🎵 ' + esc(t.title || t.id) + ' <span class="abp-tag">' + esc(tag) + '</span>' + (pick ? ' <span style="color:#8da9ff;font-size:10px">· 선택</span>' : '') + '</div>' +
          '<div class="c404-bgm-sub">' + esc(sub) + (t.mood ? ' · ' + esc(t.mood) : '') + '</div>' +
        '</div>' +
        '<div class="c404-bgm-right">' +
          '<span class="c404-bgm-dur">' + fmtDur(t.seconds) + '</span>' +
          '<button type="button" class="c404-play" data-bgm-play="' + esc(t.id) + '" aria-label="' + esc(t.title) + ' 미리듣기" title="미리듣기">' + (playing ? '⏸' : '▶') + '</button>' +
        '</div>' +
      '</div>';
    }).join('');
  }
  function stopBgmPreview() {
    var au = el('c404BgmAudio');
    if (au) { try { au.pause(); } catch (e) { /* ignore */ } }
    bgmPlayingId = null;
  }
  function toggleBgmPlay(id) {
    var au = el('c404BgmAudio');
    var t = bgmTracks.filter(function (b) { return b.id === id; })[0];
    if (!au || !t) return;
    if (bgmPlayingId === id) { stopBgmPreview(); renderBgmList(); return; }
    stopBgmPreview();
    bgmPlayingId = id;
    try { au.src = bgmFileUrl(t); au.currentTime = 0; } catch (e) { /* ignore */ }
    var pr = au.play();
    if (pr && pr.catch) pr.catch(function () { bgmPlayingId = null; renderBgmList(); toast('미리듣기를 재생하지 못했습니다.'); });
    renderBgmList();
  }

  /* ── 태블릿 8788 상태 — 기존 longform.js 와 같은 tablet-bridge 경유 ── */
  function bridgeUrl() {
    return CFG.tabletFunctionUrl || ((CFG.supabaseUrl || '') + '/functions/v1/tablet-bridge');
  }
  function bridgeHeaders() {
    var h = { 'Content-Type': 'application/json' };
    if (CFG.supabaseAnonKey) { h.apikey = CFG.supabaseAnonKey; h.Authorization = 'Bearer ' + CFG.supabaseAnonKey; }
    var key = tryGet('pickle_app_key');
    if (key) h['x-app-key'] = key;
    return h;
  }
  function setTabletPills(state, text) {
    ['c404Tablet', 'c404Tablet2'].forEach(function (id) {
      var p = el(id);
      if (!p) return;
      p.dataset.state = state;
      p.textContent = text;
    });
  }
  function tabletStatus() {
    setTabletPills('none', '● 태블릿 확인 중…');
    var detail = el('c404TabletDetail');
    if (detail) detail.textContent = '';
    fetch(bridgeUrl() + '?action=render_status', { headers: bridgeHeaders(), cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        j = j || {};
        tabletInfo = j;
        var hasNosub = Array.isArray(j.features) && j.features.indexOf('longform-nosub') >= 0;
        if (j.available) {
          var busy = !!j.busy;
          var ver = j.version ? String(j.version).replace(/^v/i, '') : '';
          setTabletPills(busy ? 'busy' : 'ok', '● 태블릿 8788 ' + (busy ? '렌더 중' : '온라인') + (ver ? ' · v' + ver : '') + (j.queue ? ' · 대기 ' + j.queue : ''));
          if (detail) detail.textContent = 'longform-nosub ' + (hasNosub ? '✓' : '—') + ' · 대기 ' + (j.queue || 0) + ' · 누적 완료 ' + ((j.jobs && j.jobs.done) || 0);
        } else {
          setTabletPills('off', '● 태블릿 8788 오프라인');
          if (detail) detail.textContent = j.reason || 'render_status: available=false';
        }
      })
      .catch(function () {
        tabletInfo = null;
        setTabletPills('off', '● 태블릿 8788 연결 실패');
        if (detail) detail.textContent = 'tablet-bridge render_status 호출 실패';
      });
  }

  /* ── 렌더 결과 영역 (v3.12.59) — job id → render_job → MP4·무자막본·540p 다운로드 ── */
  var LS_JOB = 'pickle_c404_last_job';
  var jobPolling = null;
  function setJobDl(id, url, fname) {
    var a = el(id);
    if (!a) return;
    if (url) { a.href = url; a.setAttribute('download', fname); a.hidden = false; }
    else { a.hidden = true; a.removeAttribute('href'); }
  }
  function showJobResult(j) {
    var box = el('c404Result');
    var meta = el('c404JobMeta');
    if (!box) return;
    if (!j || j.ok === false) {
      box.hidden = true;
      if (meta) meta.textContent = '';
      toast('작업 결과를 불러오지 못했습니다: ' + ((j && (j.message || j.error)) || 'unknown'));
      return;
    }
    var video = j.bridgeVideoUrl || j.videoUrl || '';
    var nosub = j.bridgeNosubUrl || '';
    var p540 = j.bridgePreview540Url || '';
    box.hidden = false;
    var v = el('c404Video');
    if (v) {
      if (video) { v.src = video; v.load(); } else { v.removeAttribute('src'); }
    }
    setJobDl('c404Dl', video, 'case404.mp4');
    setJobDl('c404DlNosub', nosub, 'case404_nosub.mp4');
    setJobDl('c404Dl540', p540, 'case404_540p.mp4');
    if (meta) {
      var bits = ['상태 ' + (j.status || 'unknown')];
      if (j.progress != null) bits.push(j.progress + '%');
      bits.push('무자막본 ' + (nosub ? '✓' : '—'));
      bits.push('540p ' + (p540 ? '✓' : '—'));
      meta.textContent = bits.join(' · ');
    }
  }
  function loadJob(id) {
    var input = el('c404JobId');
    var jid = String(id || (input && input.value) || tryGet(LS_JOB) || '').trim();
    if (input && jid) input.value = jid;
    if (!jid) { toast('완료된 렌더 job id 를 입력하세요.'); return; }
    trySet(LS_JOB, jid);
    clearTimeout(jobPolling);
    fetch(bridgeUrl() + '?action=render_job&id=' + encodeURIComponent(jid), { headers: bridgeHeaders(), cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        j = j || {};
        if (!j.ok) { showJobResult({ ok: false, error: j.error || 'job_not_found' }); return; }
        showJobResult(j);
        if (j.status !== 'done' && j.status !== 'error') {
          jobPolling = setTimeout(function () { loadJob(jid); }, 5000);
        }
      })
      .catch(function () { toast('태블릿 중계 호출 실패 — 잠시 뒤 다시 시도하세요.'); });
  }

  /* ── 모달 ─────────────────────────────────────────────────── */
  function openModal(html) {
    var m = el('c404Modal');
    var box = el('c404ModalBox');
    if (!m || !box) return;
    box.innerHTML = html;
    m.hidden = false;
  }
  function closeModal() {
    var m = el('c404Modal');
    if (m) m.hidden = true;
  }
  function gateRowsMiniHtml() {
    return '<table class="c404-modal-table"><tbody>' + DEFAULT_CUTS.map(function (c) {
      var st = gateState[c.id] || {};
      var pass = cutPass(c.id);
      var flags = (st.s1 ? '①✓' : '①–') + ' ' + (st.s2 ? '②✓' : '②–') + ' ' + (st.s3 ? '③O' : '③X') + ' ' + (st.lock ? '④✓' : '④–');
      return '<tr><td><b style="color:#8da9ff">' + esc(c.id) + '</b> · ' + c.factor + '</td><td>' + esc(flags) + '</td><td style="color:' + (pass ? '#5ce4ad' : '#ff7b7b') + '">' + (pass ? 'O 통과' : 'X 보류') + '</td></tr>';
    }).join('') + '</tbody></table>';
  }
  function openQcModal() {
    var sum = gateSummary();
    var banner = sum.allPass
      ? '<div class="c404-modal-banner ok">🔓 4단계 게이트 전 항목 O — ' + sum.passed + '/' + sum.total + '컷 통과. 완료·업로드 잠금이 풀려 있습니다.</div>'
      : '<div class="c404-modal-banner locked">🔒 4단계 게이트 미통과 — 통과 ' + sum.passed + '/' + sum.total + '컷. X 보류 컷이 있는 동안 완료·업로드는 잠깁니다.</div>';
    openModal(
      '<h3 id="c404ModalTitle">🔍 4단계 QC만 실행 — 무누락 검수 게이트 <button type="button" class="c404-mini" data-c404="modalClose">닫기 ✕</button></h3>' +
      banner +
      '<ol>' +
        '<li><b>① 컷별 내레이션 요소 분해</b> — 컷마다 내레이션 문장을 요소 단위로 쪼개 표로 만든다. (예: 인물 · 장소 · 소품 · 행동 · 대사)</li>' +
        '<li><b>② 프롬프트 100% 반영</b> — 분해한 요소를 프롬프트에 하나도 빠뜨리지 않고 넣는다.</li>' +
        '<li><b>③ 확대 크롭 O/X 눈검수</b> — 그리드만 보고 통과하지 말고, 확대 크롭으로 항목별 O/X 를 매긴다. 분홍(마젠타) 번짐 0 확인.</li>' +
        '<li><b>④ 전 항목 O 전까지 완료·업로드 잠금</b> — 하나라도 X 면 보류. 전 항목 O 일 때만 "④ 잠금해제"를 누른다.</li>' +
      '</ol>' +
      gateRowsMiniHtml() +
      '<p class="c404-modal-note">이 버튼은 현재 게이트 상태를 확인하는 창만 엽니다 — 실제 렌더·업로드를 자동으로 실행하지 않습니다. 게이트 표의 단계 칩을 눌러 O/X 를 바꾸면 localStorage 에 저장됩니다.</p>' +
      '<div class="c404-modal-foot"><button type="button" class="c404-btn sub" style="flex:none" data-c404="modalClose">닫기</button></div>'
    );
  }

  function renderJobPreview() {
    var sum = gateSummary();
    var tr = bgmPickTrack();
    var trim = bgmTrimObj();
    var job = {
      mode: 'longform',
      action: 'render_start',
      channel: 'c404',
      tts_preset: 'case404_main',
      voice: 'Rasalgethi',
      speed: 1.15,
      subtitle: true,
      bgm: { track: tr ? tr.id : 'none', file: tr && tr.file ? tr.file : '', volume: (tr && tr.volume) ? tr.volume : 0.14, duck: false, trim: trim },
      bgm_trim: trim,
      options: {
        nosub: !!checks.nosub,
        cc_srt_separate: !!checks.srt,
        hook_0_3s_conclusion_ab_thumb: !!checks.hook,
        loudness_lufs: -14.5,
        magenta_bleed_check: !!checks.lufs
      },
      gate: { passed: sum.passed, total: sum.total, upload_locked: !sum.allPass }
    };
    return JSON.stringify(job, null, 2);
  }
  function openRenderModal() {
    var sum = gateSummary();
    var missChk = CHECK_DEFS.filter(function (c) { return !checks[c.key]; });
    var banner;
    if (!sum.allPass || missChk.length) {
      var why = [];
      if (!sum.allPass) why.push('4단계 게이트 미통과 ' + sum.passed + '/' + sum.total + '컷');
      if (missChk.length) why.push('체크리스트 미완료: ' + missChk.map(function (c) { return c.label; }).join(', '));
      banner = '<div class="c404-modal-banner locked">🔒 잠금 상태 — ' + esc(why.join(' · ')) + '. 아래 JSON 은 미리보기이며, 잠금을 풀기 전에는 렌더·업로드하지 않습니다.</div>';
    } else {
      banner = '<div class="c404-modal-banner ok">🔓 게이트 통과 — 아래 요청 JSON 을 확인한 뒤 태블릿 8788 에서 실행하세요. (이 화면에서는 자동 발사하지 않습니다)</div>';
    }
    openModal(
      '<h3 id="c404ModalTitle">🎬 케이스 404 렌더 요청 미리보기 (nosub 포함) <button type="button" class="c404-mini" data-c404="modalClose">닫기 ✕</button></h3>' +
      banner +
      '<pre id="c404JobJson">' + esc(renderJobPreview()) + '</pre>' +
      '<p class="c404-modal-note">· 채널 <code>c404</code> · <code>tts_preset: case404_main</code>(Rasalgethi · 1.15x 통배치) · 무자막 원본(nosub) 동시 출력 · CC/SRT 아라비아 숫자 별도 · -14.5 LUFS · 분홍 번짐 체크.<br>' +
      '· ✂️ 자동 트림(<code>bgm_trim</code>): 영상 길이에 맞춰 자동 컷 · 짧으면 루프 · 페이드 in 0.3s / out 1.5s — 시작 지점은 위 목록의 「자동 / 추천 구간 / 직접 입력」에서 고릅니다.<br>' +
      '· 실제 렌더는 태블릿 8788 <code>/render-longform</code> 에서 실행됩니다 — 이 버튼은 JSON 확인용 미리보기만 엽니다.</p>' +
      '<div class="c404-modal-foot">' +
        '<button type="button" class="c404-btn ghost" style="flex:none" data-c404="copyJson">📋 JSON 복사</button>' +
        '<button type="button" class="c404-btn sub" style="flex:none" data-c404="modalClose">닫기</button>' +
      '</div>'
    );
  }
  function copyJobJson() {
    var pre = el('c404JobJson');
    var text = pre ? pre.textContent : renderJobPreview();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { toast('렌더 요청 JSON 을 복사했습니다.'); },
        function () { toast('복사 권한이 없습니다. JSON 을 직접 선택해 복사하세요.'); });
    } else {
      toast('이 브라우저에서는 자동 복사를 지원하지 않습니다.');
    }
  }

  /* ── 이벤트 ───────────────────────────────────────────────── */
  function bind() {
    root.addEventListener('click', function (ev) {
      var actBtn = ev.target.closest('[data-c404]');
      if (actBtn) {
        var act = actBtn.getAttribute('data-c404');
        if (act === 'close') { close(); return; }
        if (act === 'tabLongform') { goLongform(); return; }
        if (act === 'tabCase404') { return; }
        if (act === 'tabDuoAnime') { goDuoAnime(); return; }
        if (act === 'refreshTablet') { tabletStatus(); return; }
        if (act === 'resetGate') {
          DEFAULT_CUTS.forEach(function (c) { gateState[c.id] = { s1: !!c.steps.s1, s2: !!c.steps.s2, s3: !!c.steps.s3, lock: !!c.steps.lock }; });
          saveGate(); renderGate(); toast('게이트 표를 시안 예시 상태로 되돌렸습니다.');
          return;
        }
        if (act === 'qcModal') { openQcModal(); return; }
        if (act === 'renderModal') { openRenderModal(); return; }
        if (act === 'modalClose') { closeModal(); return; }
        if (act === 'copyJson') { copyJobJson(); return; }
        if (act === 'loadJob') { loadJob(); return; }
      }
      /* 모달 바깥(어두운 배경)을 누르면 닫기 */
      if (ev.target && ev.target.id === 'c404Modal') { closeModal(); return; }

      var stepBtnEl = ev.target.closest('[data-step]');
      if (stepBtnEl) {
        var cutId = stepBtnEl.getAttribute('data-cut');
        var key = stepBtnEl.getAttribute('data-step');
        var st = gateState[cutId];
        if (!st) return;
        if (key === 'lock') {
          if (st.lock) { st.lock = false; }
          else if (st.s1 && st.s2 && st.s3) { st.lock = true; }
          else { toast('① 분해 · ② 프롬프트 · ③ 크롭 O 를 모두 통과하기 전에는 잠금을 풀 수 없습니다.'); return; }
        } else {
          st[key] = !st[key];
          if (!(st.s1 && st.s2 && st.s3)) st.lock = false;   /* 하나라도 풀리면 잠금 자동 해제 */
        }
        saveGate(); renderGate();
        return;
      }

      var chipBtn = ev.target.closest('[data-c404-bgm-chip]');
      if (chipBtn) {
        bgmFilter = chipBtn.getAttribute('data-c404-bgm-chip') || 'all';
        renderBgmChips(); renderBgmList();
        return;
      }
      var trimBtn = ev.target.closest('[data-c404-trim]');
      if (trimBtn) {
        bgmTrimPref.mode = trimBtn.getAttribute('data-c404-trim') || 'auto';
        if (bgmTrimPref.mode !== 'custom') bgmTrimPref.sec = '';
        saveBgmTrim(); renderBgmTrim();
        if (bgmTrimPref.mode === 'custom') { var siEl = el('c404BgmTrimSec'); if (siEl) { try { siEl.focus(); } catch (e2) { /* ignore */ } } }
        return;
      }
      var playBtn = ev.target.closest('[data-bgm-play]');
      if (playBtn) {
        ev.stopPropagation();
        toggleBgmPlay(playBtn.getAttribute('data-bgm-play'));
        return;
      }
      var pickEl = ev.target.closest('[data-bgm-pick]');
      if (pickEl) {
        bgmPickId = pickEl.getAttribute('data-bgm-pick');
        saveBgmPick(); renderBgmList(); renderBgmTrim();
        toast('렌더 BGM 을 「' + ((bgmTracks.filter(function (b) { return b.id === bgmPickId; })[0] || {}).title || bgmPickId) + '」 로 골랐습니다.');
        return;
      }
    });

    root.addEventListener('input', function (ev) {
      var t = ev.target;
      if (!t || t.id !== 'c404BgmTrimSec') return;
      bgmTrimPref.mode = 'custom';
      bgmTrimPref.sec = String(t.value || '').replace(/[^0-9.]/g, '');
      saveBgmTrim();
      var line = root.querySelector('#c404BgmTrim .abp-trimline');
      if (line) line.innerHTML = '✂️ <b>자동 트림</b> — ' + esc(bgmTrimText());
    });

    root.addEventListener('keydown', function (ev) {
      if (ev.key !== 'Enter' && ev.key !== ' ') return;
      var pickEl = ev.target.closest && ev.target.closest('[data-bgm-pick]');
      if (pickEl && ev.target === pickEl) {
        ev.preventDefault();
        bgmPickId = pickEl.getAttribute('data-bgm-pick');
        saveBgmPick(); renderBgmList(); renderBgmTrim();
      }
    });

    root.addEventListener('change', function (ev) {
      var t = ev.target;
      var k = t.getAttribute && t.getAttribute('data-chk');
      if (k) {
        checks[k] = !!t.checked;
        saveChecks(); updateGateSummary();
      }
    });

    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') {
        var m = el('c404Modal');
        if (m && !m.hidden) closeModal();
      }
    });
  }

  /* ── 열기 / 닫기 / 숨김 ───────────────────────────────────── */
  function hideLongformView() {
    var lf = document.getElementById('longformView');
    if (lf && !lf.hidden) lf.hidden = true;
  }
  function open() {
    if (!root) build();
    hideLongformView();
    if (window.DuoAnimeStudio && window.DuoAnimeStudio.hide) window.DuoAnimeStudio.hide();
    loadGate();
    loadChecks();
    renderGate();
    renderChecks();
    root.hidden = false;
    document.body.style.overflow = 'hidden';
    try { history.replaceState(null, '', location.pathname + '?view=case404'); } catch (e) { /* ignore */ }
    tabletStatus();
    loadBgm();
    var jid = tryGet(LS_JOB) || '';
    var ji = el('c404JobId');
    if (ji && jid) { ji.value = jid; loadJob(jid); }
  }
  function hide() {
    if (!root) return;
    stopBgmPreview();
    closeModal();
    root.hidden = true;
  }
  function close() {
    if (!root) return;
    stopBgmPreview();
    closeModal();
    root.hidden = true;
    document.body.style.overflow = '';
    try { history.replaceState(null, '', location.pathname); } catch (e) { /* ignore */ }
    if (window.PickleShell && window.PickleShell.go) window.PickleShell.go('shorts');
  }
  function goLongform() {
    hide();
    document.body.style.overflow = '';
    if (window.LongformStudio && window.LongformStudio.open) {
      window.LongformStudio.open();
    } else {
      try { location.href = location.pathname + '?view=longform'; } catch (e) { /* ignore */ }
    }
  }
  function goDuoAnime() {
    hide();
    document.body.style.overflow = '';
    if (window.DuoAnimeStudio && window.DuoAnimeStudio.open) {
      window.DuoAnimeStudio.open();
    } else {
      try { location.href = location.pathname + '?view=duoanime'; } catch (e) { /* ignore */ }
    }
  }

  loadGate();
  loadChecks();
  window.Case404Studio = {
    open: open,
    close: close,
    hide: hide,
    isOpen: function () { return !!root && !root.hidden; }
  };

  document.addEventListener('DOMContentLoaded', function () {
    var p = null;
    try { p = new URLSearchParams(location.search); } catch (e) { p = null; }
    if (p && p.get('view') === 'case404') setTimeout(open, 150);
  });
  try {
    var p2 = new URLSearchParams(location.search);
    if (p2.get('view') === 'case404') setTimeout(function () { if (!root || root.hidden) open(); }, 450);
  } catch (e) { /* ignore */ }
})();
