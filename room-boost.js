/* ──────────────────────────────────────────────────────────────
   room-boost.js — 🛠️ 회의실 4대 보강 (v3.12.50 · v3.12.54 🎼 AI BGM 패널: 상단 바 「AI BGM N곡」 배지 클릭 → ai_bgm_pool.js 공용 라이브러리)
   ① 상단 고정 바 (Compact Pin Bar): 노션 채널별 마스터 지침서 3링크 + 기준 배지
   ② 편별 상태 보드: 채널 필터 · 단계(기획→이미지→렌더→검수→승인→공개) 칸반 ·
      자동 중복 방지 경고(⚠ 중복 확인 · 🔒 공개 잠금)
   ③ 편별 검수·승인 패널: 미리보기 · 표준 체크리스트 6항목 · 승인/수정 요청 · 회의실 공유
   ④ 미응답 멘션 표시: @보리·@수지·@마지·@나라·@루나비서·@윈터·@Muse·@전체 미응답 배지 + 필터
   · app.js 는 건드리지 않고 window.RoomBoostBridge(최소 통로)만 읽고 쓴다.
   · 없는 Supabase 테이블은 호출하지 않는다 — 보드 저장은 localStorage,
     회의실 공유는 기존 messages 테이블 insert(사용자가 버튼을 누를 때만).
   ────────────────────────────────────────────────────────────── */
(function () {
  'use strict';

  var B = null;   /* app.js 가 넘겨주는 최소 통로 */
  var DAY = 86400000;
  var HOUR = 3600000;

  var LS_STATE = 'pickle-meeting-room.board.v1';
  var LS_PIN = 'pickle-meeting-room.pinbar.v1';
  var LS_FILTER = 'pickle-meeting-room.board.filter.v1';

  var CHANNELS = [
    { key: 'kr', label: '별별해외이슈', flag: '🇰🇷' },
    { key: 'jp', label: '엑스의 고백', flag: '🗣' },
    { key: 'c404', label: '케이스 404', flag: '🕵️' },
    { key: 'sk', label: '숏까뜨', flag: '🎬' },
    { key: 'gt', label: '방구석테레비', flag: '📺' }
  ];
  var CH_BY = {};
  CHANNELS.forEach(function (c) { CH_BY[c.key] = c; });
  var CH_DEFAULT_OWNER = { kr: '보리', jp: '보리', c404: '마지', sk: '나라', gt: '나라' };

  var STAGES = [
    { key: 'plan', label: '기획', icon: '📝' },
    { key: 'image', label: '이미지', icon: '🖼' },
    { key: 'render', label: '렌더', icon: '🎞' },
    { key: 'review', label: '검수', icon: '🔍' },
    { key: 'approve', label: '승인', icon: '✅' },
    { key: 'publish', label: '공개', icon: '🚀' }
  ];
  var STAGE_BY = {};
  STAGES.forEach(function (s) { STAGE_BY[s.key] = s; });

  var CHECKS = [
    { key: 'subtitle', label: '자막 규격', hint: '1줄 자동 분할 · 한글 숫자 차단' },
    { key: 'audio', label: '오디오 노이즈', hint: '치직·클리핑 FAIL 게이트' },
    { key: 'bgm', label: 'AI BGM', hint: '단일 정본 manifest · 전체 36곡 · 저작권곡 제외' },
    { key: 'abtest', label: 'A/B 테스트', hint: '썸네일·제목 2안' },
    { key: 'ending', label: '엔딩 화면', hint: '8초 엔딩 · 고정 댓글 안내' },
    { key: 'pinned', label: '고정 댓글', hint: '계획 댓글 등록·고정 확인' }
  ];

  /* ① 상단 고정 바 — 노션 채널별 마스터 지침서 (2026-12-24 하위 페이지 실측 ID) */
  var PIN_LINKS = [
    { key: 'xg', icon: '🗣', label: '엑스의 고백', title: '🗣️ [엑스의 고백] 제작·업로드 마스터 규칙 (최신)', url: 'https://www.notion.so/44084f0c8f1981179bf8fc639ff43508' },
    { key: 'c404', icon: '🕵️', label: '케이스 404', title: '🕵️ [케이스 404] 제작·검수 마스터 규칙 (최신)', url: 'https://www.notion.so/44084f0c8f19812f955df30640a567c4' },
    { key: 'shorts', icon: '📱', label: '쇼츠 3채널', title: '📱 [쇼츠 3채널] 별별해외이슈·방구석테레비·숏까뜨 마스터 규칙 (최신)', url: 'https://www.notion.so/44084f0c8f1981ae97bbe83589f77595' }
  ];
  var PIN_BADGES = [
    { key: 'engine', icon: '⚙️', text: '엔진 v1.10.2' },
    /* 🎼 v3.12.54 — AI 생성 BGM 단일 정본(manifest.json) 곡 수를 그대로 보여 주고, 누르면 공용 라이브러리(전체 36곡)가 열린다 */
    { key: 'bgm', icon: '🎼', text: 'AI BGM 36곡' }
  ];

  /* ④ 미응답 멘션 감시 대상 (회의실 참여 비서 이름과 합친다) */
  var FIXED_MENTIONS = ['보리', '수지', '마지', '나라', '루나비서', '윈터', 'Muse', '전체'];

  var store = { custom: [], state: {} };
  var board = { filter: 'all', stage: 'all', meta: { total: 0, dup: 0, lock: 0, wait: 0 }, count: 0 };
  var seedCache = null;
  var seedSig = '';
  var mentionOnly = false;
  var reviewId = null;
  var booted = false;

  function doc(id) { return document.getElementById(id); }
  function esc(s) {
    if (B && B.esc) return B.esc(s);
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function pad2(n) { return n < 10 ? '0' + n : '' + n; }
  function ymd(ts) { var d = new Date(ts); return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()); }
  function clone(o) { try { return JSON.parse(JSON.stringify(o)); } catch (e) { return o; } }
  /* 한글 제목을 버리지 않도록 공백·문장부호만 지운다 (ASCII \W 는 한글을 지워 버림) */
  function normTitle(s) {
    return String(s || '').toLowerCase().replace(/[\s.,:;·…"'“”‘’「」『』()\[\]{}<>!?~\-_/\\|@#$%^&*+=]+/g, '').slice(0, 12);
  }
  function timeAgo(ts) {
    if (!ts) return '';
    var diff = Date.now() - ts;
    if (diff < 60000) return '방금';
    var m = Math.floor(diff / 60000);
    if (m < 60) return m + '분 전';
    var h = Math.floor(diff / HOUR);
    if (h < 24) return h + '시간 전';
    return Math.floor(diff / DAY) + '일 전';
  }

  /* ── localStorage ─────────────────────────────────────────── */
  function loadStore() {
    try {
      var raw = JSON.parse(localStorage.getItem(LS_STATE) || 'null');
      if (raw && typeof raw === 'object') {
        store.custom = Array.isArray(raw.custom) ? raw.custom.filter(function (c) { return c && c.id && c.channel && c.ep; }) : [];
        store.state = (raw.state && typeof raw.state === 'object') ? raw.state : {};
      }
    } catch (e) { store = { custom: [], state: {} }; }
    try {
      var f = JSON.parse(localStorage.getItem(LS_FILTER) || 'null');
      if (f && typeof f === 'object') {
        if (typeof f.filter === 'string') board.filter = f.filter;
        if (typeof f.stage === 'string') board.stage = f.stage;
      }
    } catch (e2) { /* ignore */ }
  }
  function saveStore() {
    try { localStorage.setItem(LS_STATE, JSON.stringify(store)); } catch (e) { /* ignore */ }
  }
  function saveFilter() {
    try { localStorage.setItem(LS_FILTER, JSON.stringify({ filter: board.filter, stage: board.stage })); } catch (e) { /* ignore */ }
  }
  function stateOf(id) {
    if (!store.state[id] || typeof store.state[id] !== 'object') store.state[id] = {};
    return store.state[id];
  }

  /* ── 카드 데이터: 캘린더 + 회의실 메시지 자동 시드 + 직접 추가 ── */

  function epKey(ch, ep) {
    var s = String(ep || '');
    var m;
    if (ch === 'kr') { m = s.match(/KR\s*(\d+)/i); return m ? 'KR' + m[1] : s.toUpperCase(); }
    if (ch === 'sk') { m = s.match(/(\d+)\s*편/); return m ? 'SK' + m[1] : s.toUpperCase(); }
    if (ch === 'gt') { m = s.match(/EP\.?\s*(\d+)/i); return m ? 'GT' + m[1] : s.toUpperCase(); }
    m = s.match(/EP\.?\s*(\d+)/i);
    return m ? 'EP' + pad2(m[1]) : s.toUpperCase();
  }

  function epShort(c) {
    var k = String(c.epk || '');
    if (/^KR/.test(k)) return 'KR ' + k.slice(2);
    if (/^SK/.test(k)) return k.slice(2) + '편';
    if (/^GT/.test(k)) return 'EP.' + k.slice(2);
    return k || c.ep || '';
  }

  function detectVersion(text) {
    var m = String(text || '').match(/[\s「」『』(\[]v([23])(?:[\s)\]」』]|$)/i) || String(text || '').match(/\bv([23])\b/i);
    return m ? 'v' + m[1] : '';
  }

  function parseOwner(note, ch) {
    var m = String(note || '').match(/담당\s*[:·]?\s*([가-힣A-Za-z]{1,6})/);
    if (m) return m[1];
    return CH_DEFAULT_OWNER[ch] || '';
  }

  function mapCalStage(status) {
    if (status === 'done') return 'publish';
    if (status === 'scheduled' || status === 'private') return 'approve';
    if (status === 'warn') return 'review';
    return 'plan';
  }

  function youtubeId(url) {
    var m = String(url || '').match(/(?:youtube\.com\/watch\?v=|youtu\.be\/|youtube\.com\/shorts\/)([A-Za-z0-9_-]{6,})/);
    return m ? m[1] : '';
  }

  function buildSeeds() {
    var out = [];
    var calItems = (B && B.calendarItems) ? (B.calendarItems() || []) : [];
    var cutoff = ymd(Date.now() - 3 * DAY);
    var calIndex = {};

    calItems.forEach(function (it) {
      if (!it || !it.channel || it.channel === 'etc' || !it.date) return;
      if (it.date < cutoff) return;
      var epk = epKey(it.channel, it.episode);
      if (!epk) return;
      var card = {
        id: 'cal:' + (it.id || (it.date + '-' + it.channel + '-' + epk)),
        channel: it.channel,
        ep: it.episode || epk,
        epk: epk,
        title: it.title || '',
        owner: parseOwner(it.note, it.channel),
        stage: mapCalStage(it.status),
        statusLabel: it.statusLabel || '',
        date: it.date,
        time: it.time || '',
        youtube: it.url || '',
        drive: '',
        version: detectVersion((it.title || '') + ' ' + (it.episode || '')),
        source: 'calendar',
        note: it.note || ''
      };
      out.push(card);
      var gk = card.channel + '|' + epk;
      (calIndex[gk] = calIndex[gk] || []).push(card);
    });

    /* 회의실 최근 72시간 메시지에서 제작 중인 편을 보탠다.
       — 첫 줄에 "EPnn 「제목」" 처럼 제목이 분명한 것만 · 이미 공개된(캘린더와 같은 제목) 편은 건너뜀
       — 같은 EP가 캘린더에서 이미 공개돼 있고 제목이 다르면 '충돌 후보'로 남겨 ⚠ 중복 확인에 잡히게 한다 */
    var room = (B && B.hubRoom) ? B.hubRoom() : null;
    var msgs = (room && room.messages) ? room.messages.slice() : [];
    msgs.sort(function (a, b) { return a.at - b.at; });
    var since = Date.now() - 3 * DAY;
    var CH_WORDS = [['엑스의 고백', 'jp'], ['케이스 404', 'c404'], ['케이스404', 'c404'], ['별별해외이슈', 'kr'], ['숏까뜨', 'sk'], ['방구석테레비', 'gt']];
    var seen = {};
    for (var i = msgs.length - 1; i >= 0; i--) {
      var m = msgs[i];
      if (m.type === 'system' || m.at < since) continue;
      var text = m.text || '';
      if (text.indexOf('📌 자동 고정 완료') === 0) continue;
      var line = text.split('\n')[0].slice(0, 260);
      if (/공개\s*업로드\s*완료|전체 공개|업로드 완료/.test(line)) continue;
      var mm = line.match(/(EP\.?\s?\d{1,3}|KR\s?\d{1,3})\s*[^\n「]{0,6}「([^」]{2,60})」/i);
      if (!mm) continue;
      var tok = mm[1], title = mm[2].trim();
      if (!title || /케이스\s*404/.test(title)) continue;
      var chs = [];
      CH_WORDS.forEach(function (p) { if (text.indexOf(p[0]) !== -1 && chs.indexOf(p[1]) === -1) chs.push(p[1]); });
      var ch = '';
      if (chs.length === 1) ch = chs[0];
      else if (chs.length === 0 && /^EP/i.test(tok)) {
        var k = 'EP' + pad2(tok.replace(/\D/g, ''));
        var cand = [];
        Object.keys(calIndex).forEach(function (gk) { if (gk.slice(-k.length - 1) === '|' + k) { var ck = gk.split('|')[0]; if (cand.indexOf(ck) === -1) cand.push(ck); } });
        if (cand.length === 1) ch = cand[0];
      }
      if (!ch) continue;
      var epk2 = (ch === 'kr' || ch === 'sk' || ch === 'gt') ? epKey(ch, tok) : 'EP' + pad2(tok.replace(/\D/g, ''));
      if (!epk2 || !/^(EP\d+|KR\d+|SK\d+|GT\d+)$/.test(epk2)) continue;
      var gk2 = ch + '|' + epk2;
      var tk = normTitle(title);
      var group = calIndex[gk2] || [];
      var same = group.some(function (c) { var n = normTitle(c.title); return n && tk && (n.indexOf(tk) !== -1 || tk.indexOf(n) !== -1); });
      if (same) continue;
      if (seen[gk2 + '|' + tk]) continue;
      var stg = 'plan';
      if (/예약\s*(완료|업로드)|예약했습니다|승인/.test(line)) stg = 'approve';
      else if (/검수/.test(line)) stg = 'review';
      else if (/렌더/.test(line)) stg = 'render';
      else if (/이미지|시안|썸네일|파츠|기획/.test(line)) stg = 'image';
      var ytm = text.match(/https?:\/\/(?:www\.)?(?:youtube\.com\/watch\?v=|youtu\.be\/|youtube\.com\/shorts\/)[A-Za-z0-9_-]{6,}[^\s)]*/);
      var drv = text.match(/https?:\/\/drive\.google\.com\/[^\s)]+/);
      var ver = detectVersion(line);
      seen[gk2 + '|' + tk] = 1;
      out.push({
        id: 'msg:' + ch + ':' + epk2 + ':' + tk,
        channel: ch,
        ep: epk2,
        epk: epk2,
        title: title,
        owner: m.name || '',
        stage: stg,
        statusLabel: '',
        date: m.at ? ymd(m.at) : '',
        time: m.at ? (new Date(m.at).getHours() < 10 ? '0' : '') + new Date(m.at).getHours() + ':' + pad2(new Date(m.at).getMinutes()) : '',
        youtube: ytm ? ytm[0] : '',
        drive: drv ? drv[0] : '',
        version: ver,
        source: 'message',
        note: '회의실 메시지 · ' + (m.name || '') + ' · ' + timeAgo(m.at)
      });
    }
    return out;
  }

  function seedsSignature() {
    var cal = (B && B.calendarItems) ? (B.calendarItems() || []) : [];
    var hr = (B && B.hubRoom) ? B.hubRoom() : null;
    var ms = (hr && hr.messages) ? hr.messages : [];
    var last = ms.length ? (ms[ms.length - 1].id || ms[ms.length - 1].at || '') : '';
    return cal.length + '|' + ms.length + '|' + last;
  }

  function getSeeds() {
    /* 캘린더·회의실 메시지가 나중에 도착하면(로드 순서) 시드도 다시 만든다 */
    var sig = seedsSignature();
    if (!seedCache || sig !== seedSig) { seedSig = sig; seedCache = buildSeeds(); }
    return seedCache;
  }

  function applyState(c) {
    var s = store.state[c.id];
    if (!s || typeof s !== 'object') { c.checklist = c.checklist || {}; return c; }
    if (s.stage && STAGE_BY[s.stage]) c.stage = s.stage;
    if (s.title) c.title = s.title;
    if (s.owner) c.owner = s.owner;
    if (s.youtube) c.youtube = s.youtube;
    if (s.drive) c.drive = s.drive;
    if (s.version != null) c.version = s.version;
    c.checklist = (s.checklist && typeof s.checklist === 'object') ? s.checklist : {};
    c.comment = s.comment || '';
    c.decision = s.decision || '';
    c.decidedAt = s.decidedAt || 0;
    c.postedAt = s.postedAt || 0;
    return c;
  }

  function allCards() {
    var out = getSeeds().map(function (s) { return applyState(clone(s)); });
    store.custom.forEach(function (c) {
      var card = clone(c);
      card.epk = card.epk || epKey(card.channel, card.ep);
      card.source = 'manual';
      out.push(applyState(card));
    });
    flagDuplicates(out);
    return out;
  }

  function findCard(id) {
    var list = allCards();
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }

  /* ⚠ 중복 확인 · 🔒 공개 잠금 판정 */
  function flagCard(c) { c.dup = false; c.lock = false; c.dupPeers = []; }

  function flagDuplicates(cards) {
    var groups = {};
    cards.forEach(flagCard);
    cards.forEach(function (c) {
      var gk = c.channel + '|' + c.epk;
      (groups[gk] = groups[gk] || []).push(c);
    });
    Object.keys(groups).forEach(function (gk) {
      var g = groups[gk];
      if (g.length < 2) return;
      var published = g.filter(function (c) { return c.stage === 'publish'; });
      g.forEach(function (c) {
        c.dup = true;
        c.dupPeers = g.filter(function (x) { return x !== c; }).map(function (x) {
          return '[' + (STAGE_BY[x.stage] ? STAGE_BY[x.stage].label : x.stage) + '] ' + (x.title || x.ep || '') + (x.source === 'message' ? ' · 회의실 메시지' : (x.source === 'calendar' ? ' · 업로드 캘린더' : ' · 직접 추가'));
        });
        if (published.length && c.stage !== 'publish') c.lock = true;
        if (c.version && c.version !== 'v1' && published.length && published.indexOf(c) === -1) c.lock = true;
      });
    });
  }

  /* ── ① 상단 고정 바 ───────────────────────────────────────── */
  function pinCollapsed() {
    try { return localStorage.getItem(LS_PIN) === '1'; } catch (e) { return false; }
  }

  function renderPinBar() {
    var el = doc('rbPinBar');
    if (!el) return;
    var collapsed = pinCollapsed();
    el.hidden = false;
    el.classList.toggle('collapsed', collapsed);
    var links = PIN_LINKS.map(function (l) {
      return '<a class="rb-pin-link" data-k="' + l.key + '" href="' + esc(l.url) + '" target="_blank" rel="noopener" aria-label="' + esc(l.label + ' 노션 마스터 지침서 열기') + '" title="' + esc(l.title) + '">' +
        '<span class="rb-pin-ic" aria-hidden="true">' + l.icon + '</span><span>' + esc(l.label) + '</span>' +
        '<span class="rb-pin-ext" aria-hidden="true">↗</span></a>';
    }).join('');
    var poolTracks = (window.AiBgmPool && window.AiBgmPool.cached) ? window.AiBgmPool.cached() : null;
    var bgmN = poolTracks ? poolTracks.length : 36;
    var badges = PIN_BADGES.map(function (b) {
      if (b.key === 'bgm') {
        return '<button type="button" class="rb-pin-badge" data-rbact="bgmlib" style="cursor:pointer;font-family:inherit" ' +
          'title="🎼 AI 생성 BGM 라이브러리 열기 — 전체 ' + bgmN + '곡 · 필터 · 미리듣기 · ✂️ 자동 트림" aria-label="AI 생성 BGM 라이브러리 열기 (전체 ' + bgmN + '곡)">' +
          '<span aria-hidden="true">' + b.icon + '</span>AI BGM ' + bgmN + '곡 <span aria-hidden="true">▸</span></button>';
      }
      return '<span class="rb-pin-badge"><span aria-hidden="true">' + b.icon + '</span>' + esc(b.text) + '</span>';
    }).join('');
    el.innerHTML =
      '<div class="rb-pin-row" id="rbPinRow" aria-label="채널별 노션 마스터 지침서와 현재 기준">' + links +
        '<span class="rb-pin-sep" aria-hidden="true"></span>' + badges + '</div>' +
      '<button type="button" class="rb-pin-toggle" data-rbact="pin" aria-expanded="' + (collapsed ? 'false' : 'true') + '" title="상단 기준 바 접기/펼치기">' +
        '<span class="rb-pin-open">📌 접기</span><span class="rb-pin-closed">📌 지침서 3 · 엔진 v1.10.2 · AI BGM ' + bgmN + '곡</span></button>';
  }

  function togglePin() {
    var next = pinCollapsed() ? '0' : '1';
    try { localStorage.setItem(LS_PIN, next); } catch (e) { /* ignore */ }
    renderPinBar();
  }

  /* ── ② 편별 상태 보드 ─────────────────────────────────────── */
  function boardMeta() {
    var m = board.meta || {};
    return '편 ' + (m.total || 0) + '개 · ⚠ 중복 ' + (m.dup || 0) + ' · 🔒 잠금 ' + (m.lock || 0) + ' · 승인 대기 ' + (m.wait || 0);
  }
  function boardCount() { return board.count || 0; }

  function cardBadgesHTML(c) {
    var h = '';
    if (c.dup) h += '<span class="rb-badge warn" title="' + esc('같은 채널·같은 EP 번호가 여러 장: ' + (c.dupPeers || []).join(' / ')) + '">⚠ 중복 확인</span>';
    if (c.lock) h += '<span class="rb-badge lock" title="이미 공개된 편과 EP가 겹칩니다 — 공개 전 중복 확인">🔒 공개 잠금</span>';
    if (c.decision === 'approve') h += '<span class="rb-badge ok">✅ 승인</span>';
    else if (c.decision === 'fix') h += '<span class="rb-badge fix">🛠 수정 요청</span>';
    var done = 0;
    CHECKS.forEach(function (k) { if (c.checklist && c.checklist[k.key]) done++; });
    if (done && c.decision !== 'approve') h += '<span class="rb-badge chk">체크 ' + done + '/6</span>';
    return h ? '<div class="rb-card-badges">' + h + '</div>' : '';
  }

  function cardHTML(c) {
    var ch = CH_BY[c.channel] || { flag: '🗓', label: c.channel };
    var links = '';
    if (c.youtube) links += '<a class="rb-card-link yt" href="' + esc(c.youtube) + '" target="_blank" rel="noopener">▶ 유튜브</a>';
    if (c.drive) links += '<a class="rb-card-link drv" href="' + esc(c.drive) + '" target="_blank" rel="noopener">📁 드라이브</a>';
    return '<div class="rb-card' + (c.dup ? ' has-dup' : '') + (c.lock ? ' has-lock' : '') + '" role="button" tabindex="0" data-rbact="open" data-id="' + esc(c.id) + '" aria-label="' + esc(epShort(c) + ' ' + (c.title || '') + ' 검수 패널 열기') + '">' +
      '<div class="rb-card-top"><span class="rb-ep">' + esc(epShort(c)) + '</span><span class="rb-ch">' + ch.flag + ' ' + esc(ch.label) + '</span>' +
        (c.version ? '<span class="rb-ver">' + esc(c.version) + '</span>' : '') + '</div>' +
      '<div class="rb-card-title">' + esc(c.title || '제목 없음') + '</div>' +
      '<div class="rb-card-meta"><span class="rb-owner">' + (c.owner ? '👤 ' + esc(c.owner) : '👤 —') + '</span>' +
        (c.date ? '<span class="rb-date">' + esc(c.date.slice(5) + (c.time ? ' ' + c.time : '')) + '</span>' : '') + '</div>' +
      cardBadgesHTML(c) +
      (links ? '<div class="rb-card-links">' + links + '</div>' : '') +
      '</div>';
  }

  function renderBoard() {
    var host = doc('rbBoardScroll');
    if (!host || !B) return;
    var prevTop = host.scrollTop;
    var prevCols = host.querySelector('.rb-cols');
    var prevLeft = prevCols ? prevCols.scrollLeft : 0;

    var cards = allCards();
    flagDuplicates(cards);

    var meta = { total: cards.length, dup: 0, lock: 0, wait: 0 };
    cards.forEach(function (c) {
      if (c.dup) meta.dup++;
      if (c.lock) meta.lock++;
      if (c.stage === 'review' && c.decision !== 'approve') meta.wait++;
    });
    board.meta = meta;
    board.count = cards.length;
    /* 상단 제목줄 배지(편 N · ⚠ 중복 · 🔒 잠금)도 보드가 그린 뒤 바로 맞춘다 */
    if (B.ui.boardOpen) {
      var rm = doc('roomMeta');
      if (rm) rm.textContent = boardMeta();
      var mc = doc('memberCount');
      if (mc) mc.textContent = String(board.count);
    }

    var list = cards.filter(function (c) { return board.filter === 'all' || c.channel === board.filter; });

    /* 채널 칩 */
    var chChips = '<button type="button" class="rb-chip' + (board.filter === 'all' ? ' on' : '') + '" data-rbact="ch" data-v="all" aria-pressed="' + (board.filter === 'all') + '">전체 <b>' + cards.length + '</b></button>';
    CHANNELS.forEach(function (ch) {
      var n = cards.filter(function (c) { return c.channel === ch.key; }).length;
      chChips += '<button type="button" class="rb-chip' + (board.filter === ch.key ? ' on' : '') + '" data-rbact="ch" data-v="' + ch.key + '" aria-pressed="' + (board.filter === ch.key) + '">' + ch.flag + ' ' + esc(ch.label) + ' <b>' + n + '</b></button>';
    });

    /* 단계 칩 */
    var stageCounts = {};
    STAGES.forEach(function (s) { stageCounts[s.key] = 0; });
    list.forEach(function (c) { if (stageCounts[c.stage] != null) stageCounts[c.stage]++; });
    var stChips = '<button type="button" class="rb-schip' + (board.stage === 'all' ? ' on' : '') + '" data-rbact="stage" data-v="all" aria-pressed="' + (board.stage === 'all') + '">전체 단계 <b>' + list.length + '</b></button>';
    STAGES.forEach(function (s) {
      stChips += '<button type="button" class="rb-schip' + (board.stage === s.key ? ' on' : '') + '" data-rbact="stage" data-v="' + s.key + '" aria-pressed="' + (board.stage === s.key) + '">' + s.icon + ' ' + s.label + ' <b>' + stageCounts[s.key] + '</b></button>';
    });

    /* 칸반 열 — 모바일(≤700px)은 빈 단계를 건너뛰고 세로로 쌓아 보여 준다 */
    var narrow = (window.innerWidth || 1200) <= 700;
    var stagesShown = STAGES.filter(function (s) {
      if (board.stage !== 'all') return board.stage === s.key;
      if (narrow && list.length && !stageCounts[s.key]) return false;
      return true;
    });
    var cols = stagesShown.map(function (s) {
      var colCards = list.filter(function (c) { return c.stage === s.key; }).sort(function (a, b) {
        return String(b.date || '').localeCompare(String(a.date || '')) || String(b.time || '').localeCompare(String(a.time || ''));
      });
      return '<section class="rb-col" data-stage="' + s.key + '" aria-label="' + s.label + ' 단계">' +
        '<div class="rb-colhead"><span class="rb-ci" aria-hidden="true">' + s.icon + '</span><b>' + s.label + '</b><span class="rb-cn">' + colCards.length + '</span></div>' +
        '<div class="rb-colbody">' + (colCards.length ? colCards.map(cardHTML).join('') : '<div class="rb-empty">비어 있음</div>') + '</div>' +
        '</section>';
    }).join('');

    var syncNote = (B.calendarState && B.calendarState.loading && !cards.length) ? ' · 노션 캘린더 불러오는 중…' : '';
    host.innerHTML =
      '<div class="rb-bhead">' +
        '<div class="rb-bhead-text"><h2>🗂️ 편별 상태 보드</h2>' +
          '<p>업로드 캘린더 + 회의실 최근 메시지로 자동 채움 · ⚠ 중복 ' + meta.dup + ' · 🔒 공개 잠금 ' + meta.lock + ' · 승인 대기 ' + meta.wait + syncNote + '</p></div>' +
        '<div class="rb-bhead-act">' +
          '<button type="button" class="rb-btn ghost" data-rbact="refresh" title="노션 캘린더·회의실 메시지를 다시 읽습니다">🔄 새로고침</button>' +
          '<button type="button" class="rb-btn primary" data-rbact="new">＋ 새 카드</button>' +
        '</div>' +
      '</div>' +
      '<div class="rb-chfilter" role="group" aria-label="채널 필터">' + chChips + '</div>' +
      '<div class="rb-stagebar" role="group" aria-label="단계">' + stChips + '</div>' +
      '<div class="rb-cols' + (board.stage !== 'all' ? ' rb-one' : '') + '">' + cols + '</div>' +
      '<p class="rb-foot">카드 클릭 → 검수·승인 패널 · 새 카드·체크리스트·승인 기록은 이 기기(localStorage)에 보관, 승인/수정 요청은 버튼을 누를 때만 회의실 <b># 비서-통합-회의실</b>에 공유됩니다.</p>';

    host.scrollTop = prevTop;
    var nc = host.querySelector('.rb-cols');
    if (nc && prevLeft) nc.scrollLeft = prevLeft;
  }

  function refreshBoard() {
    if (!B) return;
    seedCache = null;
    if (B.calFetch) B.calFetch(true, true).then(function () { seedCache = null; if (B.ui.boardOpen) renderBoard(); }).catch(function () {});
    if (B.loadRemote) B.loadRemote({ silent: true, quiet: true }).then(function () { seedCache = null; if (B.ui.boardOpen) renderBoard(); }).catch(function () {});
    if (B.toast) B.toast('보드를 새로 불러옵니다…');
  }

  /* ── ③ 검수·승인 패널 ─────────────────────────────────────── */
  function ensureReviewModal() {
    if (doc('rbReviewModal')) return;
    var d = document.createElement('div');
    d.className = 'modal rb-modal';
    d.id = 'rbReviewModal';
    d.hidden = true;
    d.innerHTML =
      '<div class="modal-scrim" data-rbclose></div>' +
      '<div class="sheet rb-review" role="dialog" aria-modal="true" aria-labelledby="rbReviewTitle">' +
        '<div class="sheet-head"><div><h3 id="rbReviewTitle">검수 · 승인</h3><p class="sheet-sub" id="rbReviewSub"></p></div>' +
          '<button type="button" class="icon-btn" data-rbclose aria-label="닫기"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></button></div>' +
        '<div class="sheet-body" id="rbReviewBody"></div>' +
      '</div>';
    document.body.appendChild(d);
    d.addEventListener('click', function (e) {
      if (e.target.closest('[data-rbclose]')) closeReview();
    });
    d.addEventListener('change', function (e) {
      var t = e.target;
      if (t && t.id === 'rbStageSel') {
        var s = stateOf(reviewId);
        s.stage = t.value;
        saveStore();
        renderBoard();
        if (B && B.toast) B.toast('단계를 「' + (STAGE_BY[t.value] ? STAGE_BY[t.value].label : t.value) + '」로 옮겼습니다.');
      }
    });
  }

  function closeReview() {
    var d = doc('rbReviewModal');
    if (d) d.hidden = true;
    if (!document.querySelector('.modal:not([hidden])')) document.body.classList.remove('modal-open');
    reviewId = null;
  }

  function reviewHTML(c) {
    var ch = CH_BY[c.channel] || { flag: '🗓', label: c.channel };
    var yid = youtubeId(c.youtube);
    var prev = '';
    if (yid) {
      prev = '<div class="rb-prev" id="rbPrev"><img id="rbPrevImg" loading="lazy" src="https://i.ytimg.com/vi/' + esc(yid) + '/hqdefault.jpg" alt="유튜브 썸네일 미리보기">' +
        '<span class="rb-prev-cap">▶ YouTube 미리보기 · ' + esc(yid) + '</span></div>';
    } else if (c.drive) {
      prev = '<div class="rb-prev rb-noimg"><span>📁 드라이브 링크 있음 — 아래에서 열기</span></div>';
    } else {
      prev = '<div class="rb-prev rb-noimg"><span>미리보기 이미지 없음' + (c.source === 'message' ? ' · 회의실 메시지에서 찾은 카드' : '') + '</span></div>';
    }

    var links = '';
    if (c.youtube) links += '<a class="rb-btn ghost sm" href="' + esc(c.youtube) + '" target="_blank" rel="noopener">▶ 유튜브 열기</a>';
    if (c.drive) links += '<a class="rb-btn ghost sm" href="' + esc(c.drive) + '" target="_blank" rel="noopener">📁 드라이브 열기</a>';

    var stageOpts = STAGES.map(function (s) {
      return '<option value="' + s.key + '"' + (s.key === c.stage ? ' selected' : '') + '>' + s.icon + ' ' + s.label + '</option>';
    }).join('');

    var checklist = CHECKS.map(function (k) {
      var on = !!(c.checklist && c.checklist[k.key]);
      return '<button type="button" class="rb-chk' + (on ? ' on' : '') + '" data-rbact="chk" data-k="' + k.key + '" aria-pressed="' + on + '">' +
        '<span class="rb-chk-box" aria-hidden="true">' + (on ? '✅' : '⬜') + '</span>' +
        '<span class="rb-chk-t">' + esc(k.label) + '</span>' +
        '<span class="rb-chk-h">' + esc(k.hint) + '</span></button>';
    }).join('');
    var done = 0;
    CHECKS.forEach(function (k) { if (c.checklist && c.checklist[k.key]) done++; });

    var decisionNote = '';
    if (c.decision === 'approve') decisionNote = '<div class="rb-dec ok">✅ 승인됨' + (c.decidedAt ? ' · ' + timeAgo(c.decidedAt) : '') + (c.postedAt ? ' · 회의실 공유됨' : '') + '</div>';
    else if (c.decision === 'fix') decisionNote = '<div class="rb-dec fix">🛠 수정 요청됨' + (c.decidedAt ? ' · ' + timeAgo(c.decidedAt) : '') + (c.postedAt ? ' · 회의실 공유됨' : '') + '</div>';

    var badges = cardBadgesHTML(c);

    return '' +
      '<div class="rb-rev-hero">' +
        '<div class="rb-rev-ep"><span class="rb-ep">' + esc(epShort(c)) + '</span><span class="rb-ch">' + ch.flag + ' ' + esc(ch.label) + '</span>' + (c.version ? '<span class="rb-ver">' + esc(c.version) + '</span>' : '') + '</div>' +
        '<h4 class="rb-rev-title">' + esc(c.title || '제목 없음') + '</h4>' +
        badges +
      '</div>' +
      prev +
      '<div class="rb-rev-meta">' +
        '<div><span>담당</span><b>' + esc(c.owner || '—') + '</b></div>' +
        '<div><span>상태</span><select id="rbStageSel" aria-label="단계 변경">' + stageOpts + '</select></div>' +
        '<div><span>날짜</span><b>' + esc((c.date || '—') + (c.time ? ' ' + c.time : '')) + '</b></div>' +
        '<div><span>출처</span><b>' + (c.source === 'calendar' ? '업로드 캘린더' : (c.source === 'message' ? '회의실 메시지' : '직접 추가')) + '</b></div>' +
      '</div>' +
      (c.source === 'message' && c.note ? '<p class="rb-rev-note">' + esc(c.note) + '</p>' : '') +
      (c.dup && c.dupPeers && c.dupPeers.length ? '<div class="rb-rev-dup"><b>⚠ 같은 채널·같은 EP 번호가 함께 있습니다</b><ul>' + c.dupPeers.map(function (p) { return '<li>' + esc(p) + '</li>'; }).join('') + '</ul>' + (c.lock ? '<p>🔒 이미 공개된 편과 겹칩니다 — 이 카드는 공개 전에 중복을 꼭 확인하세요.</p>' : '') + '</div>' : '') +
      (links ? '<div class="rb-rev-links">' + links + '</div>' : '') +
      '<section class="rb-rev-sec"><div class="rb-rev-sech"><b>표준 체크리스트</b><span>' + done + '/6</span></div>' +
        '<div class="rb-checks">' + checklist + '</div></section>' +
      '<label class="rb-rev-lab" for="rbComment">한 줄 코멘트</label>' +
      '<textarea id="rbComment" rows="2" maxlength="300" placeholder="예: 오디오 끝 치직 노이즈 재렌더 필요 / 승인 · 바로 공개 가능">' + esc(c.comment || '') + '</textarea>' +
      decisionNote +
      '<div class="rb-rev-acts">' +
        '<button type="button" class="rb-btn ok" data-rbact="approve" title="체크리스트와 함께 승인 저장 (단계 → 승인)">✅ 승인</button>' +
        '<button type="button" class="rb-btn fix" data-rbact="fix" title="수정 요청 저장 (단계 → 검수)">🛠 수정 요청</button>' +
      '</div>' +
      '<div class="rb-rev-share">' +
        '<label class="rb-auto"><input type="checkbox" id="rbAutoShare"> 승인·수정 요청 시 회의실에 자동 공유</label>' +
        '<button type="button" class="rb-btn ghost" data-rbact="share">💬 회의실에 공유</button>' +
      '</div>';
  }

  function paintReview() {
    var c = reviewId ? findCard(reviewId) : null;
    if (!c) return;
    var body = doc('rbReviewBody');
    if (!body) return;
    var sub = doc('rbReviewSub');
    if (sub) sub.textContent = '체크리스트 6항목을 확인하고 승인 또는 수정 요청을 남깁니다.';
    body.innerHTML = reviewHTML(c);
    var img = doc('rbPrevImg');
    if (img) img.addEventListener('error', function () {
      var p = doc('rbPrev');
      if (p) { p.className = 'rb-prev rb-noimg'; p.innerHTML = '<span>썸네일을 불러오지 못했습니다 — ▶ 유튜브 열기로 확인하세요</span>'; }
    });
  }

  function openReview(id) {
    ensureReviewModal();
    reviewId = id;
    var c = findCard(id);
    if (!c) return;
    paintReview();
    doc('rbReviewModal').hidden = false;
    document.body.classList.add('modal-open');
  }

  function toggleCheck(k) {
    if (!reviewId) return;
    var s = stateOf(reviewId);
    s.checklist = s.checklist || {};
    s.checklist[k] = !s.checklist[k];
    saveStore();
    renderBoard();
    paintReview();
  }

  function decide(kind) {
    if (!reviewId) return;
    var c = findCard(reviewId);
    if (!c) return;
    var s = stateOf(reviewId);
    var ta = doc('rbComment');
    s.comment = ta ? ta.value.trim() : '';
    s.decision = kind;
    s.decidedAt = Date.now();
    s.checklist = s.checklist || {};
    if (kind === 'approve') { if (c.stage !== 'publish') s.stage = 'approve'; }
    else { if (c.stage === 'approve' || c.stage === 'publish') s.stage = 'review'; }
    saveStore();
    renderBoard();
    paintReview();
    var auto = doc('rbAutoShare');
    if (auto && auto.checked) shareCard(reviewId);
    else if (B && B.toast) B.toast(kind === 'approve' ? '✅ 승인을 저장했습니다.' : '🛠 수정 요청을 저장했습니다.');
  }

  function shareText(c) {
    var ch = CH_BY[c.channel] || { flag: '🗓', label: c.channel };
    var head = c.decision === 'fix' ? '🛠 [수정 요청]' : (c.decision === 'approve' ? '✅ [검수 승인]' : '📋 [검수 메모]');
    var lines = [head + ' ' + ch.flag + ' ' + ch.label + ' ' + epShort(c) + (c.title ? ' 「' + c.title + '」' : '')];
    if (c.version) lines[0] += ' ' + c.version;
    var done = [], miss = [];
    CHECKS.forEach(function (k) { if (c.checklist && c.checklist[k.key]) done.push(k.label); else miss.push(k.label); });
    lines.push('체크리스트 ' + done.length + '/6' + (done.length === 6 ? ' (전 항목 통과)' : (miss.length ? ' · 미확인: ' + miss.join(', ') : '')));
    if (c.dup) lines.push('⚠ 같은 채널·같은 EP 카드가 함께 있습니다 — ' + (c.dupPeers || []).join(' / '));
    if (c.lock) lines.push('🔒 이미 공개된 편과 겹침 — 공개 전 중복 확인 필요');
    if (c.comment) lines.push('💬 ' + c.comment);
    if (c.youtube) lines.push('▶ ' + c.youtube);
    return lines.join('\n');
  }

  function shareCard(id) {
    var c = findCard(id);
    if (!c || !B) return;
    var hub = B.hubRoom ? B.hubRoom() : null;
    if (!hub) { if (B.toast) B.toast('회의실을 아직 불러오지 못했습니다.'); return; }
    var content = shareText(c);
    Promise.resolve(B.insertMessage({
      room_id: hub.id,
      sender_id: null,
      sender_name: '나',
      sender_role: 'user',
      kind: 'text',
      content: content
    })).then(function (res) {
      if (res && res.error) {
        if (B.toast) B.toast('회의실 공유 실패: ' + (res.error.message || res.error));
        return;
      }
      var s = stateOf(id);
      s.postedAt = Date.now();
      saveStore();
      if (B.toast) B.toast('💬 회의실에 공유했습니다.');
      if (reviewId === id) paintReview();
      if (B.loadRemote) B.loadRemote({ silent: true, quiet: true }).catch(function () {});
    }).catch(function (err) {
      if (B.toast) B.toast('회의실 공유 실패: ' + ((err && err.message) || err));
    });
  }

  /* ── 새 카드 추가 모달 ────────────────────────────────────── */
  function ensureCardModal() {
    if (doc('rbCardModal')) return;
    var d = document.createElement('div');
    d.className = 'modal rb-modal';
    d.id = 'rbCardModal';
    d.hidden = true;
    var chOpts = CHANNELS.map(function (c) { return '<option value="' + c.key + '">' + c.flag + ' ' + c.label + '</option>'; }).join('');
    var stOpts = STAGES.map(function (s) { return '<option value="' + s.key + '">' + s.icon + ' ' + s.label + '</option>'; }).join('');
    d.innerHTML =
      '<div class="modal-scrim" data-rbclose></div>' +
      '<div class="sheet rb-newcard" role="dialog" aria-modal="true" aria-labelledby="rbNewTitle">' +
        '<div class="sheet-head"><div><h3 id="rbNewTitle">＋ 새 카드</h3><p class="sheet-sub">편별 상태 보드에 직접 카드를 추가합니다.</p></div>' +
          '<button type="button" class="icon-btn" data-rbclose aria-label="닫기"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></button></div>' +
        '<div class="sheet-body">' +
          '<div class="field-row">' +
            '<label class="field"><span class="field-label">채널</span><select id="rbNewCh">' + chOpts + '</select></label>' +
            '<label class="field"><span class="field-label">단계</span><select id="rbNewStage">' + stOpts + '</select></label>' +
          '</div>' +
          '<div class="field-row">' +
            '<label class="field narrow"><span class="field-label">EP 번호</span><input id="rbNewEp" type="text" maxlength="16" placeholder="EP17" autocomplete="off"></label>' +
            '<label class="field"><span class="field-label">제목</span><input id="rbNewTitleIn" type="text" maxlength="120" placeholder="편 제목" autocomplete="off"></label>' +
          '</div>' +
          '<div class="field-row">' +
            '<label class="field"><span class="field-label">담당자</span><input id="rbNewOwner" type="text" maxlength="20" placeholder="예: 보리" autocomplete="off"></label>' +
            '<label class="field narrow"><span class="field-label">버전</span><select id="rbNewVer"><option value="">(없음)</option><option value="v2">v2</option><option value="v3">v3</option></select></label>' +
          '</div>' +
          '<label class="field"><span class="field-label">유튜브 링크</span><input id="rbNewYt" type="url" maxlength="300" placeholder="https://youtu.be/..." autocomplete="off"></label>' +
          '<label class="field"><span class="field-label">드라이브 링크</span><input id="rbNewDrv" type="url" maxlength="300" placeholder="https://drive.google.com/..." autocomplete="off"></label>' +
          '<div class="sheet-actions"><span class="spacer"></span><button type="button" class="rb-btn ghost" data-rbclose>취소</button><button type="button" class="rb-btn primary" data-rbact="addcard-save">추가</button></div>' +
        '</div>' +
      '</div>';
    document.body.appendChild(d);
    d.addEventListener('click', function (e) {
      if (e.target.closest('[data-rbclose]')) { d.hidden = true; if (!document.querySelector('.modal:not([hidden])')) document.body.classList.remove('modal-open'); }
    });
  }

  function openCardModal() {
    ensureCardModal();
    var d = doc('rbCardModal');
    ['rbNewEp', 'rbNewTitleIn', 'rbNewOwner', 'rbNewYt', 'rbNewDrv'].forEach(function (id) { var el = doc(id); if (el) el.value = ''; });
    if (doc('rbNewCh') && board.filter !== 'all') doc('rbNewCh').value = board.filter;
    d.hidden = false;
    document.body.classList.add('modal-open');
    setTimeout(function () { var el = doc('rbNewEp'); if (el) el.focus(); }, 60);
  }

  function saveNewCard() {
    var ch = doc('rbNewCh').value;
    var epRaw = doc('rbNewEp').value.trim();
    var title = doc('rbNewTitleIn').value.trim();
    if (!epRaw) { if (B && B.toast) B.toast('EP 번호를 입력하세요. 예: EP17 · KR111'); var e = doc('rbNewEp'); if (e) e.focus(); return; }
    var epk = epKey(ch, epRaw);
    if (!epk) { if (B && B.toast) B.toast('EP 번호를 알아볼 수 없습니다.'); return; }
    var card = {
      id: 'new:' + Date.now().toString(36) + Math.random().toString(36).slice(2, 5),
      channel: ch,
      ep: epRaw,
      epk: epk,
      title: title,
      owner: doc('rbNewOwner').value.trim(),
      stage: doc('rbNewStage').value,
      version: doc('rbNewVer').value,
      youtube: doc('rbNewYt').value.trim(),
      drive: doc('rbNewDrv').value.trim(),
      date: ymd(Date.now()),
      time: '',
      source: 'manual'
    };
    store.custom.push(card);
    saveStore();
    doc('rbCardModal').hidden = true;
    if (!document.querySelector('.modal:not([hidden])')) document.body.classList.remove('modal-open');
    renderBoard();
    if (B && B.toast) B.toast('🗂️ 카드를 추가했습니다 · ' + epShort(card));
  }

  /* ── ④ 미응답 멘션 표시 ───────────────────────────────────── */
  function stripCode(text) {
    return String(text || '').replace(/`[^`]*`/g, ' ');
  }

  function computeMentions(room) {
    var out = { map: {}, total: 0, names: [] };
    if (!room || !room.messages || !room.messages.length) return out;
    var msgs = room.messages.filter(function (m) { return m.type !== 'system'; });
    if (!msgs.length) return out;

    var assistantNames = room.assistants.map(function (a) { return a.name; });
    var names = [];
    FIXED_MENTIONS.concat(assistantNames).forEach(function (n) { if (n && names.indexOf(n) === -1) names.push(n); });
    var realAssistants = assistantNames.slice();
    if (realAssistants.indexOf('Muse') === -1) { /* 고정 이름도 응답자로 인정 */ }

    var now = Date.now();
    var in24 = [];
    msgs.forEach(function (m, i) { if (now - m.at <= 24 * HOUR) in24.push(i); });
    /* 최근 24시간 메시지 중 최근 30건(24시간 안에 30건이 안 되면 최근 30건 전체)만 멘션 감시 */
    var pool = in24.length ? in24.slice(-30) : msgs.map(function (m, i) { return i; }).slice(-30);
    var startIdx = pool.length ? pool[0] : msgs.length;
    var countByName = {};

    msgs.forEach(function (m, i) {
      if (i < startIdx) return;
      var text = stripCode(m.text);
      var author = (m.type === 'user') ? '나' : (m.name || '');
      var mentioned = [];
      names.forEach(function (n) {
        if (n === '전체') return;
        var isThere = (n === 'Muse') ? /@muse(?![A-Za-z])/i.test(text) : (text.indexOf('@' + n) !== -1);
        if (isThere && n.toLowerCase() !== String(author).toLowerCase()) mentioned.push(n);
      });
      if (text.indexOf('@전체') !== -1) {
        names.forEach(function (n) {
          if (n === '전체') return;
          if (n.toLowerCase() === String(author).toLowerCase()) return;
          if (mentioned.indexOf(n) === -1) mentioned.push(n);
        });
      }
      if (!mentioned.length) return;
      var later = msgs.slice(i + 1);
      var un = mentioned.filter(function (n) {
        var nl = n.toLowerCase();
        return !later.some(function (x) {
          if (x.type === 'user') return false;
          return String(x.name || '').toLowerCase() === nl;
        });
      });
      if (!un.length) return;
      out.map[m.id] = un;
      out.total++;
      un.forEach(function (n) { countByName[n] = (countByName[n] || 0) + 1; if (out.names.indexOf(n) === -1) out.names.push(n); });
    });
    out.names.sort(function (a, b) { return (countByName[b] || 0) - (countByName[a] || 0); });
    out.counts = countByName;
    return out;
  }

  function renderMentionBar(info) {
    var bar = doc('rbMentionBar');
    if (!bar) return;
    var hasAny = info.total > 0;
    if (!hasAny && !mentionOnly) { bar.hidden = true; bar.innerHTML = ''; return; }
    bar.hidden = false;
    var chips = info.names.map(function (n) {
      return '<span class="rb-mchip">@' + esc(n) + ' <b>' + (info.counts[n] || 0) + '</b></span>';
    }).join('');
    bar.innerHTML = '<div class="rb-mbar-in">' +
      (hasAny
        ? '<span class="rb-mbar-t">⚠️ 미응답 멘션 <b>' + info.total + '</b>건</span>' + chips
        : '<span class="rb-mbar-ok">✅ 미응답 멘션 없음</span>') +
      (hasAny || mentionOnly ? '<button type="button" class="rb-mbar-btn' + (mentionOnly ? ' on' : '') + '" data-rbact="mfilter" aria-pressed="' + mentionOnly + '">' + (mentionOnly ? '전체 메시지 보기' : '미응답만 보기') + '</button>' : '') +
      '</div>';
  }

  function applyMentionFilter(listEl) {
    if (!listEl) return;
    var kids = Array.prototype.slice.call(listEl.children);
    var curDay = null, visibleInDay = 0;
    kids.forEach(function (el) {
      if (el.classList.contains('day')) {
        if (curDay) curDay.style.display = (mentionOnly && visibleInDay === 0) ? 'none' : '';
        curDay = el; visibleInDay = 0;
        el.style.display = '';
        return;
      }
      if (el.classList.contains('msg')) {
        var isUn = el.classList.contains('rb-has-unans');
        var hide = mentionOnly && !isUn;
        el.style.display = hide ? 'none' : '';
        if (!hide) visibleInDay++;
      }
    });
    if (curDay && mentionOnly && visibleInDay === 0) curDay.style.display = 'none';
    listEl.classList.toggle('rb-only-unans', mentionOnly);
  }

  function afterChatRender() {
    if (!B) return;
    var listEl = doc('chatList');
    var room = B.currentRoom ? B.currentRoom() : null;
    if (!listEl || !room) return;
    var info = computeMentions(room);
    var rows = listEl.querySelectorAll('.msg[data-mid]');
    Array.prototype.forEach.call(rows, function (row) {
      var old = row.querySelector('.rb-unans');
      if (old) old.parentNode.removeChild(old);
      row.classList.remove('rb-has-unans');
      var un = info.map[row.getAttribute('data-mid')];
      if (!un || !un.length) return;
      row.classList.add('rb-has-unans');
      var body = row.querySelector('.msg-body');
      if (!body) return;
      var badge = document.createElement('div');
      badge.className = 'rb-unans';
      badge.innerHTML = '<span class="rb-unans-t">미응답</span>' + un.map(function (n) { return '<span class="rb-unans-n">@' + esc(n) + '</span>'; }).join('');
      body.appendChild(badge);
    });
    renderMentionBar(info);
    applyMentionFilter(listEl);
    var empty = listEl.querySelector('.rb-mempty');
    if (mentionOnly && !info.total) {
      if (!empty) {
        empty = document.createElement('div');
        empty.className = 'chat-empty rb-mempty';
        empty.innerHTML = '<b>미응답 멘션이 없습니다</b>모든 멘션에 답글이 달렸습니다.';
        listEl.appendChild(empty);
      }
    } else if (empty) { empty.parentNode.removeChild(empty); }
  }

  function toggleMentionFilter() {
    mentionOnly = !mentionOnly;
    if (B && B.ui && B.ui.dashboardOpen) { /* 대시보드에선 막대를 쓰지 않음 */ }
    afterChatRender();
  }

  /* ── 이벤트 위임 ──────────────────────────────────────────── */
  function onDocClick(e) {
    var t = e.target;
    if (!t || !t.closest) return;
    if (t.closest('a')) return;
    var el = t.closest('[data-rbact]');
    if (!el) return;
    var act = el.getAttribute('data-rbact');
    if (act === 'pin') { togglePin(); return; }
    if (act === 'bgmlib') {
      /* 🎼 회의실 메인 AI BGM 패널 — ai_bgm_pool.js 공용 픽커(전체 36곡 · 필터 · 미리듣기 · 자동 트림 안내) */
      if (window.AiBgmPool && window.AiBgmPool.openPicker) window.AiBgmPool.openPicker({});
      return;
    }
    if (act === 'ch') { board.filter = el.getAttribute('data-v') || 'all'; saveFilter(); renderBoard(); return; }
    if (act === 'stage') { board.stage = el.getAttribute('data-v') || 'all'; saveFilter(); renderBoard(); return; }
    if (act === 'refresh') { refreshBoard(); return; }
    if (act === 'new') { openCardModal(); return; }
    if (act === 'open') { openReview(el.getAttribute('data-id')); return; }
    if (act === 'chk') { toggleCheck(el.getAttribute('data-k')); return; }
    if (act === 'approve') { decide('approve'); return; }
    if (act === 'fix') { decide('fix'); return; }
    if (act === 'share') { if (reviewId) shareCard(reviewId); return; }
    if (act === 'addcard-save') { saveNewCard(); return; }
    if (act === 'mfilter') { toggleMentionFilter(); return; }
  }

  function onDocKey(e) {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    var t = e.target;
    if (!t || !t.classList || !t.classList.contains('rb-card')) return;
    e.preventDefault();
    var id = t.getAttribute('data-id');
    if (id) openReview(id);
  }

  function init(bridge) {
    if (booted) { B = bridge; return; }
    B = bridge;
    booted = true;
    loadStore();
    renderPinBar();
    /* 🎼 AI BGM 단일 정본을 미리 불러와 상단 바 곡 수를 manifest 실제 값으로 맞춘다 */
    if (window.AiBgmPool && window.AiBgmPool.load) {
      window.AiBgmPool.load({}).then(function (list) { if (list && list.length) renderPinBar(); });
    }
    ensureReviewModal();
    ensureCardModal();
    document.addEventListener('click', onDocClick);
    document.addEventListener('keydown', onDocKey);
    /* 폭이 바뀌면(폴드 접기↔펼치기) 보드 배치를 다시 그린다 */
    var rzTimer = null;
    window.addEventListener('resize', function () {
      clearTimeout(rzTimer);
      rzTimer = setTimeout(function () { if (B && B.ui && B.ui.boardOpen) renderBoard(); }, 220);
    });
    /* ?view=board 로 바로 열린 경우처럼 첫 렌더 전에 한 번 그려 둔다 */
    if (B.ui && B.ui.boardOpen) renderBoard();
  }

  function onCalendarUpdated() {
    seedCache = null;
    if (B && B.ui && B.ui.boardOpen) renderBoard();
  }

  window.RoomBoost = {
    init: init,
    renderBoard: renderBoard,
    afterChatRender: afterChatRender,
    onCalendarUpdated: onCalendarUpdated,
    boardMeta: boardMeta,
    boardCount: boardCount,
    openReview: openReview,
    togglePin: togglePin,
    _debug: function () { return { board: board, store: store, seedCache: seedCache, mentionOnly: mentionOnly }; }
  };
})();
