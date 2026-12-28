/* ──────────────────────────────────────────────────────────────
   · v3.12.60 (2026-12-28) 📌 채널 현황 고정댓글 배지 = 백엔드가 실제 유튜브 고정 확인한 영상(pinnedComment===true)에만 표시 — 노션 비고 문구 기준 폐지
   · v3.12.59 (2026-12-27) 📊 AI-API 사용량: 만료된 EXAONE 키(HTTP 401)를 사용량 화면 카드·위험/오류 집계에서 숨김(QUOTA_HIDDEN_PROVIDERS · 재발급 시 목록에서 지우면 복구) · Gemini 풀 1~20호(20키 합산 200회 · fforleaf 10키 합류)
   · v3.12.58 (2026-12-26) 📺 우리 채널 현황 인기순=전체 영상 조회수순 — 백엔드 topVideos(전체 스캔) 우선, 없으면 실측 분석 스냅샷 합산
   · v3.12.57 (2026-12-26) 📺 우리 채널 현황 채널별 최신순/인기순 정렬 버튼 추가(예약 숨김 v3.12.55 유지)
   · v3.12.55 (2026-12-26) 🚫 우리 채널 현황에서 예약 영상 숨김 — 유튜브 예약 업로드(privacy scheduled·scheduleAt)와 노션 06 '예약' 일정을 ysRows 에서 제외(공개 영상·'미제작'만)
   · v3.12.54 (2026-12-26) 🎼 쇼츠 제작실 AI BGM 을 ai_bgm_pool.js + render/bgm/ai_music/manifest.json 단일 정본(36곡 · Lucky 7 제외)으로 통일 — 필터 칩(전체/케이스 404/엑스의 고백·쇼츠) · 미리듣기 · ✂️ 자동 트림(auto_trim · loop_if_short · fade in 0.3s/out 0.8s) · payload bgm_trim
   비서 통합 회의실 — app logic (vanilla JS + Supabase Realtime)
   회의실 · 비서 · 메시지는 Supabase Postgres 에 저장되고
   postgres_changes 로 실시간 동기화됩니다.
   ────────────────────────────────────────────────────────────── */
(function () {
  'use strict';

  var CFG = window.PICKLE_ROOM_CONFIG || {};
  var APP_VERSION = CFG.appVersion || '1.1.0';
  var INVITE_BASE = CFG.publicBase || (location.origin + location.pathname);
  var MIN = 60000, HOUR = 3600000, DAY = 86400000;
  var ONLINE_MS = 60 * 60 * 1000;

  var COLORS = ['#6366f1', '#0ea5e9', '#10b981', '#f59e0b', '#ec4899',
    '#8b5cf6', '#14b8a6', '#ef4444', '#3b82f6', '#84cc16'];

  var SETTINGS_KEY = 'pickle-meeting-room.settings.v2';
  /* autoLive: 실시간(Supabase Realtime) 자동 연결 · 기본 OFF(수동 새로고침)
     → 켜면 예전처럼 메시지·사용량이 자동으로 들어오고, 끄면 '새로고침' 버튼으로만 갱신한다. */
  var DEFAULT_SETTINGS = { risk: 10, soon: 30, staleHours: 6, startDash: false, enterSend: true, autoLive: false };
  var APP_KEY_STORE = 'pickle_app_key'; // Edge Function 접근 키(x-app-key) — 이 기기에만 보관

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  /* ── helpers ─────────────────────────────────────────────── */
  function uid(prefix) {
    return (prefix || 'id') + '_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
  }
  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function escapeRegExp(s) { return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }

  /* 국기 이모지(🇰🇷·🇯🇵)는 윈도우 PC 에서 국기가 아니라 KR/JP 글자로 보인다.
     화면에 그릴 때는 이미지로 바꾸고(flagHTML), 글자·프롬프트로 넘길 때는 이모지로 되돌린다(flagText). */
  var FLAG_IMGS = {
    '\uD83C\uDDF0\uD83C\uDDF7': '<img src="https://flagcdn.com/w20/kr.png" alt="KR" class="flag-img">',
    '\uD83C\uDDEF\uD83C\uDDF5': '<img src="https://flagcdn.com/w20/jp.png" alt="JP" class="flag-img">'
  };
  function flagHTML(v) {
    var s = String(v == null ? '' : v);
    var t = s.trim();
    if (FLAG_IMGS[t]) return FLAG_IMGS[t];
    if (t === '\u2B50') return '\uD83C\uDFAC';   /* ⭐ → 🎬 */
    return s;
  }
  function flagText(v) {
    var s = String(v == null ? '' : v);
    if (s.indexOf('<img') === -1) return s;
    if (/kr\.png/.test(s)) return '\uD83C\uDDF0\uD83C\uDDF7';
    if (/jp\.png/.test(s)) return '\uD83C\uDDEF\uD83C\uDDF5';
    return '';
  }
  function clamp(n, lo, hi) { return Math.min(hi, Math.max(lo, n)); }
  function pad2(n) { return (n < 10 ? '0' : '') + n; }

  /* 다시 그려도 읽고 있던 위치(스크롤)를 잃지 않게 한다.
     → 새로고침·자동 갱신으로 화면이 맨 위로 튀어 오르는 문제 방지 */
  var scrollRestoreToken = 0;
  function cancelScrollRestore() { scrollRestoreToken++; }
  function keepScroll(el, render) {
    if (!el) return render();
    var top = el.scrollTop;
    var left = el.scrollLeft;
    var out = render();
    if (el.scrollTop !== top) el.scrollTop = top;
    if (el.scrollLeft !== left) el.scrollLeft = left;
    var token = ++scrollRestoreToken;
    if (top && window.requestAnimationFrame) {
      requestAnimationFrame(function () {
        if (token === scrollRestoreToken && el.scrollTop !== top) el.scrollTop = top;
      });
    }
    return out;
  }

  /* ── Edge Function 접근 키 ─────────────────────────────────
     Supabase Edge Function Secrets 에 APP_ACCESS_KEY 가 설정돼 있으면,
     함수를 부를 때 x-app-key 헤더를 함께 보내야 한다.
     키는 이 기기의 localStorage 에만 두고, 서버·DB 로 보내지 않는다. */
  function appKey() {
    try { return localStorage.getItem(APP_KEY_STORE) || ''; } catch (e) { return ''; }
  }
  function functionHeaders(extra) {
    var h = {
      apikey: CFG.supabaseAnonKey || '',
      Authorization: 'Bearer ' + (CFG.supabaseAnonKey || '')
    };
    var key = appKey();
    if (key) h['x-app-key'] = key;
    if (extra) { for (var k in extra) { if (extra.hasOwnProperty(k)) h[k] = extra[k]; } }
    return h;
  }

  function fmtPct(v) {
    if (v == null || isNaN(v)) return '—';
    var n = Number(v);
    if (Math.abs(n - Math.round(n)) < 0.05) return String(Math.round(n));
    return n.toFixed(1);
  }
  function fmtClock(ts) {
    var d = new Date(ts);
    var h = d.getHours();
    var ampm = h < 12 ? '오전' : '오후';
    var hh = h % 12; if (hh === 0) hh = 12;
    return ampm + ' ' + hh + ':' + pad2(d.getMinutes());
  }
  function dayKey(ts) { var d = new Date(ts); return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()); }
  function dayLabel(ts) {
    var d = new Date(ts), n = new Date();
    if (dayKey(ts) === dayKey(n.getTime())) return '오늘';
    var y = new Date(n.getTime() - DAY);
    if (dayKey(ts) === dayKey(y.getTime())) return '어제';
    return (d.getMonth() + 1) + '월 ' + d.getDate() + '일 (' + '일월화수목금토'[d.getDay()] + ')';
  }
  function relTime(ts) {
    if (!ts) return '기록 없음';
    var diff = Date.now() - ts;
    if (diff < 0) return '방금';
    if (diff < 45 * 1000) return '방금';
    var m = Math.floor(diff / MIN);
    if (m < 60) return m + '분 전';
    var h = Math.floor(diff / HOUR);
    if (h < 24) return h + '시간 전';
    var d = Math.floor(diff / DAY);
    if (d < 8) return d + '일 전';
    var dt = new Date(ts);
    return (dt.getMonth() + 1) + '월 ' + dt.getDate() + '일';
  }
  function relUntil(ts) {
    if (!ts) return '';
    var diff = ts - Date.now();
    if (diff <= 0) return '리셋 지남';
    var m = Math.floor(diff / MIN);
    if (m < 1) return '리셋 곧';
    if (m < 60) return '리셋 ' + m + '분 후';
    var h = Math.floor(diff / HOUR);
    if (h < 24) {
      var rm = Math.floor((diff % HOUR) / MIN);
      return '리셋 ' + h + '시간' + (rm ? ' ' + rm + '분' : '') + ' 후';
    }
    var d = Math.floor(diff / DAY);
    var rh = Math.floor((diff % DAY) / HOUR);
    return '리셋 ' + d + '일' + (rh ? ' ' + rh + '시간' : '') + ' 후';
  }
  function toLocalInput(ts) {
    if (!ts) return '';
    var d = new Date(ts);
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + 'T' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }
  function randomToken() {
    var bytes = new Uint8Array(10);
    (window.crypto || window.msCrypto).getRandomValues(bytes);
    return Array.prototype.map.call(bytes, function (b) { return ('0' + b.toString(16)).slice(-2); }).join('');
  }

  /* ── settings (기기별 환경 설정만 로컬에 저장) ─────────────── */
  function loadSettings() {
    var out = {};
    Object.keys(DEFAULT_SETTINGS).forEach(function (k) { out[k] = DEFAULT_SETTINGS[k]; });
    try {
      var raw = JSON.parse(localStorage.getItem(SETTINGS_KEY) || 'null');
      if (raw && typeof raw === 'object') {
        if (isFinite(raw.risk)) out.risk = clamp(Number(raw.risk), 1, 50);
        if (isFinite(raw.soon)) out.soon = clamp(Number(raw.soon), 2, 80);
        if (isFinite(raw.staleHours)) out.staleHours = clamp(Number(raw.staleHours), 1, 72);
        out.startDash = !!raw.startDash;
        out.enterSend = raw.enterSend !== false;
        out.autoLive = raw.autoLive === true;   // 저장값이 없거나 true 가 아니면 자동 연결하지 않는다(기본 OFF)
      }
    } catch (e) { /* ignore */ }
    return out;
  }
  function saveSettings() {
    try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(state.settings)); } catch (e) { /* ignore */ }
  }

  /* ── state ───────────────────────────────────────────────── */
  var state = { rooms: [], quotas: [], quotaRuns: [], activeRoomId: null, settings: loadSettings(), updatedAt: 0 };
  var ui = {
    dashboardOpen: false,   // 첫 화면은 항상 📺 유튜브-대시보드 — 저장된 startDash 값은 쓰지 않는다(v1.8.4)
    search: '',
    searchOpen: false,
    editingId: null,
    promptHandler: null,
    loaded: false,
    intakeOpen: false,   // 📥 제작 접수 & 레이더 화면
    formulaOpen: false,  // 🔥 대박 공식 분석 & 소재 추천 화면
    guideOpen: false,    // 📋 5채널 지침서 화면
    shortsOpen: false,   // 🎬 쇼츠 제작실 화면
    officeOpen: false,   // 🏢 AI 오피스 화면
    realOpen: false,     // 📊 실측 분석 — 2026-12-04 채널 분석에서 떼어낸 독립 탭
    boardOpen: false     // 🗂️ 편별 상태 보드 (v3.12.50 · room-boost.js)
  };
  var connState = 'connecting';
  var pendingSlug = null;   // ?room=<slug> 딥링크 (예: ?room=upload-calendar)
  var sb = null;
  var channel = null;
  var retryTimer = null;
  var retryScheduled = false;
  var liveOnce = false;

  function scheduleReconnect(delay) {
    if (!state.settings.autoLive) return;
    if (retryScheduled) return;
    retryScheduled = true;
    retryTimer = setTimeout(function () {
      retryScheduled = false;
      if (navigator.onLine === false) { setConn('offline'); return; }
      connectRealtime();
    }, delay);
  }

  function currentRoom() {
    if (!state.rooms.length) return null;
    var r = state.rooms.find(function (x) { return x.id === state.activeRoomId; });
    return r || state.rooms[0];
  }
  function roomById(id) { return state.rooms.find(function (r) { return r.id === id; }) || null; }
  function assistantById(id) {
    var room = currentRoom();
    if (!room) return null;
    return room.assistants.find(function (a) { return a.id === id; }) || null;
  }
  function statusOf(a) {
    if (a.remaining == null || isNaN(a.remaining)) return 'unknown';
    if (a.remaining < state.settings.risk) return 'risk';
    if (a.remaining < state.settings.soon) return 'soon';
    return 'ok';
  }
  var STATUS_LABEL = { ok: '정상', soon: '임박', risk: '위험', unknown: '미확인' };
  function isReported(a) {
    return !!a.lastReportAt && (Date.now() - a.lastReportAt) < state.settings.staleHours * HOUR;
  }
  function counts() {
    var c = { ok: 0, soon: 0, risk: 0, unknown: 0, total: 0, reported: 0, online: 0 };
    var room = currentRoom();
    if (room) {
      room.assistants.forEach(function (a) {
        c[statusOf(a)]++;
        c.total++;
        if (isReported(a)) c.reported++;
        if (a.online) c.online++;
      });
    }
    return c;
  }

  /* ── mapping rows ────────────────────────────────────────── */
  function mapAssistant(row, idx) {
    var seen = row.last_seen_at ? Date.parse(row.last_seen_at) : 0;
    return {
      id: row.id,
      roomId: row.room_id,
      name: row.name || '비서',
      handle: row.handle || '',
      emoji: row.emoji || '🤖',
      role: row.role || '',
      provider: row.provider || '',
      model: row.model || '',
      plan: row.plan || '',
      period: row.period === 'weekly' ? 'weekly' : 'daily',
      mode: row.mode === 'manual' ? 'manual' : 'auto',
      remaining: row.quota_percent == null ? null : Number(row.quota_percent),
      resetAt: row.reset_at ? Date.parse(row.reset_at) : null,
      lastReportAt: row.last_report_at ? Date.parse(row.last_report_at) : null,
      lastSeenAt: seen || null,
      online: row.status === 'online' && !!seen && (Date.now() - seen) < ONLINE_MS,
      extra: row.extra || '',
      note: row.note || '',
      color: row.color || COLORS[(idx || 0) % COLORS.length]
    };
  }
  function mapMessage(row) {
    return {
      id: row.id,
      roomId: row.room_id,
      type: row.sender_role === 'assistant' ? 'assistant' : (row.sender_role === 'system' ? 'system' : 'user'),
      authorId: row.sender_id || (row.sender_role === 'user' ? 'me' : null),
      text: row.content || '',
      at: row.created_at ? Date.parse(row.created_at) : Date.now(),
      name: row.sender_name || '',
      emoji: row.sender_emoji || ''
    };
  }
  function sortMessages(list) {
    list.sort(function (a, b) { return a.at - b.at; });
    return list;
  }

  /* ── 📊 AI-API-사용량 채널방 (비서 회의실과 분리된 방) ──────── */
  var QUOTA_SLUG = 'api-usage';
  var QUOTA_STATUS_LABEL = { ok: '정상', limited: '한도초과', error: '오류', unknown: '미확인' };
  /* 2026-12-27 — 사용량 화면에서 숨길 제공자(만료된 키). 키·실측 정의는 그대로 두고 화면의
     카드·집계(위험/오류 카운트)에서만 뺀다. 재발급 후 이 목록에서 provider 를 지우면 되살아난다.
     (check-api-quotas 의 HIDDEN_PROVIDERS 와 같은 목록) */
  var QUOTA_HIDDEN_PROVIDERS = { exaone: true };

  /* ── AI 팀장 실사용 순위 (2026-12-03 확정) ──────────────────
     📊 AI-API-사용량 카드에 순위 배지·역할을 붙이고, 카드 순서도 이 순위를 따른다.
     Gemini 는 1~20호 키 20개를 한 팀장(풀)으로 묶고, Cloudflare·Requesty / OpenRouter·Z.AI 는 같은 순위다. */
  var AI_RANK = [
    { rank: 1, keys: ['upstage'], name: 'Upstage (Solar)', role: '한국어 대본 · 매운 제목 · 어투 메인' },
    { rank: 2, keys: ['gemini_pool'], name: 'Gemini (1~20호 풀)', role: '트렌드 · 팩트 리서치 · 오디오 청취 검수 · TTS' },
    { rank: 3, keys: ['cohere'], name: 'Cohere', role: '팩트 · 수치 · 유튜브 정책(노란딱지) 교차 검수' },
    { rank: 4, keys: ['exaone'], name: 'EXAONE', role: '한국어 대본 · 발음 보조 감수' },
    { rank: 5, keys: ['cloudflare', 'requesty'], name: 'Cloudflare / Requesty', role: '아이디어 보완 · JSON 구조 검증' },
    { rank: 6, keys: ['groq'], name: 'Groq', role: '창작 메인 제외 · Whisper 발음 검수 · 빠른 보조' },
    { rank: 7, keys: ['openrouter', 'zai'], name: 'OpenRouter / Z.AI', role: '예비 백업' }
  ];
  function aiRankOf(provider) {
    for (var i = 0; i < AI_RANK.length; i++) {
      if (AI_RANK[i].keys.indexOf(provider) >= 0) return AI_RANK[i];
    }
    return null;
  }
  function renderQuotaRankBoard() {
    var board = $('#quotaRankBoard');
    if (!board) return;
    board.innerHTML = '<span class="q-rankboard-label">🏆 AI 팀장 순위 <small>2026-12-03 확정</small></span>' +
      AI_RANK.map(function (r) {
        return '<span class="q-rankrow" data-rank="' + r.rank + '">' +
          '<b class="q-ranknum">' + r.rank + '위</b>' +
          '<span class="q-rankname">' + esc(r.name) + '</span>' +
          '<span class="q-rankrole">' + esc(r.role) + '</span></span>';
      }).join('');
  }

  function quotaRoom() {
    return state.rooms.find(function (r) { return r.slug === QUOTA_SLUG; }) || null;
  }
  function isQuotaRoom() {
    var r = currentRoom();
    return !!(r && r.slug === QUOTA_SLUG);
  }
  function mapQuota(row) {
    return {
      provider: row.provider,
      label: row.label || row.provider,
      emoji: row.emoji || '🔧',
      category: row.category || '기타',
      status: QUOTA_STATUS_LABEL[row.status] ? row.status : 'unknown',
      available: row.available,
      httpStatus: row.http_status,
      remainingPct: row.remaining_pct == null ? null : Number(row.remaining_pct),
      pctSource: (row.detail && row.detail.pct_source) || null,
      usage: (row.detail && row.detail.usage) || null,
      notionSync: (row.detail && row.detail.notion_sync) || null,
      notionUsed: (row.detail && row.detail.usage && row.detail.usage.notion_used != null)
        ? Number(row.detail.usage.notion_used) : 0,
      notionUnit: (row.detail && row.detail.usage && row.detail.usage.unit) || '회',
      remainingText: row.remaining_text || '',
      limitText: row.limit_text || '',
      usedText: row.used_text || '',
      resetAt: row.reset_at ? Date.parse(row.reset_at) : null,
      guide: row.guide || '',
      models: row.models || '',
      notes: row.notes || '',
      latencyMs: row.latency_ms,
      sortOrder: row.sort_order || 100,
      checkedAt: row.checked_at ? Date.parse(row.checked_at) : null
    };
  }
  function mapRun(row) {
    return {
      id: row.id,
      finishedAt: row.finished_at ? Date.parse(row.finished_at) : null,
      ok: row.ok_count || 0,
      limited: row.limited_count || 0,
      error: row.error_count || 0,
      unknown: row.unknown_count || 0,
      total: row.total_count || 0
    };
  }
  function sortQuotas() {
    state.quotas.sort(function (a, b) {
      /* AI 팀장 순위가 있는 제공자를 순위대로 먼저, 그다음 순위 없는 제공자(Pixabay·Cloud TTS 등)를 기존 순서대로 */
      var ra = aiRankOf(a.provider), rb = aiRankOf(b.provider);
      if (ra && rb) {
        if (ra.rank !== rb.rank) return ra.rank - rb.rank;
        return String(a.label).localeCompare(String(b.label), 'ko');
      }
      if (ra) return -1;
      if (rb) return 1;
      if (a.sortOrder !== b.sortOrder) return a.sortOrder - b.sortOrder;
      return String(a.label).localeCompare(String(b.label), 'ko');
    });
  }
  function quotaCounts() {
    var c = { ok: 0, limited: 0, error: 0, unknown: 0, total: state.quotas.length };
    state.quotas.forEach(function (q) { c[q.status] = (c[q.status] || 0) + 1; });
    return c;
  }
  function lastMeasuredAt() {
    if (state.quotaRuns.length && state.quotaRuns[0].finishedAt) return state.quotaRuns[0].finishedAt;
    var latest = 0;
    state.quotas.forEach(function (q) { if (q.checkedAt && q.checkedAt > latest) latest = q.checkedAt; });
    return latest || null;
  }
  function applyQuotas(quotaRows, runRows) {
    state.quotas = (quotaRows || []).map(mapQuota).filter(function (q) { return !QUOTA_HIDDEN_PROVIDERS[q.provider]; });
    sortQuotas();
    state.quotaRuns = (runRows || []).map(mapRun).sort(function (a, b) {
      return (b.finishedAt || 0) - (a.finishedAt || 0);
    }).slice(0, 8);
  }

  function applySnapshot(rooms, assistants, messages) {
    var keepActive = state.activeRoomId;
    var out = rooms.map(function (r) {
      return {
        id: r.id,
        slug: r.slug,
        name: r.name || '회의실',
        description: r.description || '',
        createdAt: r.created_at ? Date.parse(r.created_at) : Date.now(),
        assistants: [],
        messages: []
      };
    });
    var byId = {};
    out.forEach(function (r) { byId[r.id] = r; });
    (assistants || []).forEach(function (row, i) {
      var a = mapAssistant(row, i);
      if (byId[a.roomId]) byId[a.roomId].assistants.push(a);
    });
    (messages || []).forEach(function (row) {
      if (byId[row.room_id]) byId[row.room_id].messages.push(mapMessage(row));
    });
    out.forEach(function (r) {
      sortMessages(r.messages);
      r.assistants.sort(function (a, b) { return (a.name || '').localeCompare(b.name || '', 'ko'); });
    });
    state.rooms = out;
    state.activeRoomId = (keepActive && byId[keepActive]) ? keepActive : (out[0] ? out[0].id : null);
    if (pendingSlug) {
      var target = out.find(function (r) { return r.slug === pendingSlug; });
      if (target) { state.activeRoomId = target.id; pendingSlug = null; }
    }
    state.updatedAt = Date.now();
  }

  /* ── Supabase reads/writes ───────────────────────────────── */
  function setConn(next) {
    connState = next;
    var el = $('#connChip');
    var labels = { connecting: '연결 중…', live: '실시간 연결됨', manual: '수동 새로고침', error: '연결 끊김', offline: '오프라인' };
    if (el) {
      el.dataset.state = next;
      el.title = (next === 'manual' ? '자동 실시간 연결 꺼짐 · 눌러서 새로고침' : '실시간 연결 상태 · ' + (labels[next] || next));
    }
    var txt = $('#connText');
    if (txt) txt.textContent = labels[next] || next;
    var sc = $('#setConn');
    if (sc) sc.textContent = labels[next] || next;
  }

  async function loadRemote(opts) {
    opts = opts || {};
    if (!sb) return false;
    if (!opts.silent && connState !== 'live' && state.settings.autoLive) setConn('connecting');
    var res = await Promise.all([
      sb.from('rooms').select('*').order('created_at', { ascending: true }),
      sb.from('assistants').select('*').order('created_at', { ascending: true }),
      sb.from('messages').select('*').neq('kind', 'analytics').order('created_at', { ascending: false }).limit(400),
      sb.from('api_quotas').select('*').order('sort_order', { ascending: true }),
      sb.from('api_quota_runs').select('*').order('finished_at', { ascending: false }).limit(8)
    ]);
    var err = res[0].error || res[1].error || res[2].error || res[3].error || res[4].error;
    if (err) {
      setConn('error');
      if (!opts.quiet) toast('데이터를 불러오지 못했습니다: ' + err.message);
      renderAll();
      return false;
    }
    applySnapshot(res[0].data || [], res[1].data || [], res[2].data || []);
    applyQuotas(res[3].data || [], res[4].data || []);
    ui.loaded = true;
    renderAll();
    /* quiet(자동 새로고침)은 채팅을 맨 아래로 끌어내리지 않는다 — 보던 스크롤 위치 유지 */
    if (!ui.dashboardOpen && !ui.boardOpen) { renderChat(); if (!opts.quiet) settleAtBottom(); }
    if (!state.settings.autoLive) setConn('manual');
    return true;
  }

  function reload(silent) {
    loadRemote({ silent: silent }).then(function (ok) {
      if (ok) toast(silent ? '최신 상태로 동기화했습니다.' : '데이터를 새로 불러왔습니다.');
    });
  }

  /* 지금 보고 있는 화면을 한 번만 새로 읽는다(자동 갱신 없이 사용자가 누를 때만) */
  function manualRefresh() {
    if (ui.intakeOpen) { radarFetch(true); tabletFetch(true); tabletRadarFetch(true); return; }
    if (ui.guideOpen) { guideFetch(true); return; }
    if (isYoutubeRoom()) { ytFetch(true); return; }
    if (isCalendarRoom()) { calFetch(true); return; }
    if (isQuotaRoom()) {
      var b = $('#quotaRefresh');
      if (b && !b.disabled) b.click();
      return;
    }
    reload(true);
  }

  /* ── 🔄 자동 새로고침 (v3.12.48) ───────────────────────────────
     탭·방·하위 화면을 누를 때와 앱으로 돌아올 때(visibilitychange) 지금 보고 있는 화면의
     최신 데이터만 조용히 다시 읽는다.
     · 연타 방지: 화면 키별 3초 쿨다운 — 같은 화면을 3초 안에 다시 열면 건너뛴다
     · 이미 읽는 중(inFlight/loading)이면 건너뛴다 — 중복 호출 없음
     · 결과 토스트는 띄우지 않는다(수동 새로고침 버튼과 구분) · 채팅 스크롤 위치는 유지
     · AI-API 사용량(실측 POST)은 자동으로 돌리지 않는다 — DB에 저장된 최신 값만 읽는다 */
  var AUTO_REFRESH_COOLDOWN_MS = 3000;
  var autoRefreshAt = {};

  function autoRefreshKey() {
    if (window.DuoAnimeStudio && window.DuoAnimeStudio.isOpen && window.DuoAnimeStudio.isOpen()) return 'longform';
    if (window.LongformStudio && window.LongformStudio.isOpen && window.LongformStudio.isOpen()) return 'longform';
    if (ui.officeOpen) return 'office';
    if (ui.boardOpen) return 'board';
    if (ui.intakeOpen) return 'intake';
    if (ui.formulaOpen) return 'formula';
    if (ui.guideOpen) return 'guide';
    if (ui.realOpen) return 'real';
    if (ui.shortsOpen) return 'shorts';
    var room = currentRoom();
    if (room) {
      if (room.slug === YT_SLUG) return 'yt:' + (ytState.sub || 'status');
      if (room.slug === CAL_SLUG) return 'cal';
      if (room.slug === QUOTA_SLUG) return 'quota';
      return 'chat:' + room.id + (ui.dashboardOpen ? ':dash' : '');
    }
    return 'chat';
  }

  function autoRefreshVisible() {
    var key = autoRefreshKey();
    var now = Date.now();
    if (now - (autoRefreshAt[key] || 0) < AUTO_REFRESH_COOLDOWN_MS) return;
    autoRefreshAt[key] = now;
    if (key === 'longform') return;              /* 롱폼 제작실은 기기 로컬 작업 화면 — 서버 조회 없음 */
    if (key === 'office') {
      if (!calState.inFlight) calFetch(true, true).then(function () { if (ui.officeOpen) renderOfficeRoom(); }).catch(function () {});
      if (!ytState.inFlight) ytFetch(true, true).then(function () { if (ui.officeOpen) renderOfficeRoom(); }).catch(function () {});
      return;
    }
    if (key === 'intake') {
      if (!radarState.inFlight && !radarState.loading) radarFetch(true);
      if (!tabletState.inFlight && !tabletState.loading) tabletFetch(true);
      if (!tabletRadarState.inFlight && !tabletRadarState.loading) tabletRadarFetch(true);
      if (!formulaState.inFlight && !formulaState.loading) formulaFetch(false);
      return;
    }
    if (key === 'board') {
      /* 🗂️ 편별 보드 — 노션 캘린더 + 회의실 메시지만 조용히 다시 읽는다 (v3.12.50) */
      if (!calState.inFlight) calFetch(true, true);
      if (sb) loadRemote({ silent: true, quiet: true });
      return;
    }
    if (key === 'guide') { if (!guideState.inFlight && !guideState.loading) guideFetch(true); return; }
    if (key === 'formula') { if (!formulaState.inFlight && !formulaState.loading) formulaFetch(false); return; }
    if (key === 'real') { if (!ytReal.loading) ytRealFetch(false); return; }
    if (key === 'shorts') {
      /* 추천 주제가 10분 넘게 지났으면 새로 뽑고, 태블릿 렌더 서버 상태도 다시 확인 */
      if (shortsState.open && !shortsState.ideasBusy && shortsState.ideas.length && (Date.now() - shortsState.ideasAt) >= 10 * 60 * 1000) ssLoadIdeas(false);
      if (shortsState.open && ssRenderMode() !== 'github' && !shortsState.render.busy) ssTabletRenderCheck(false);
      return;
    }
    if (key === 'cal') { if (!calState.inFlight) calFetch(true, true); return; }
    if (key.indexOf('yt:') === 0) {
      if (!ytState.inFlight) ytFetch(true, true);
      /* 🆕 우리 채널 현황은 노션 06 일정을 합쳐 그리므로 캘린더도 함께 읽는다 */
      if (key === 'yt:status' && !calState.inFlight) calFetch(true, true);
      return;
    }
    if (key === 'quota') { if (sb) loadRemote({ silent: true, quiet: true }); return; }
    if (sb) loadRemote({ silent: true, quiet: true });
  }

  function dbError(err, what) {
    if (!err) return false;
    toast(what + ' 실패: ' + (err.message || err));
    return true;
  }

  async function insertMessage(row) {
    var res = await sb.from('messages').insert(row).select().single();
    return res;
  }

  /* ── realtime ────────────────────────────────────────────── */
  /* 자동 실시간 연결이 꺼져 있으면(기본) 구독도 재연결 타이머도 두지 않는다.
     → 서버에서 밀려오는 갱신으로 화면이 다시 그려지며 스크롤이 튀는 일이 없다. */
  function stopRealtime() {
    clearTimeout(retryTimer);
    retryScheduled = false;
    if (channel) { try { sb && sb.removeChannel(channel); } catch (e) { /* ignore */ } channel = null; }
    liveOnce = false;
    setConn(navigator.onLine === false ? 'offline' : 'manual');
  }

  function connectRealtime() {
    if (!sb) return;
    if (!state.settings.autoLive) { stopRealtime(); return; }
    clearTimeout(retryTimer);
    retryScheduled = false;
    if (channel) { try { sb.removeChannel(channel); } catch (e) { /* ignore */ } channel = null; }
    setConn(navigator.onLine === false ? 'offline' : 'connecting');

    var ch = sb.channel('meeting-room-live');
    ch.on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'messages' }, function (p) { onMessageInsert(p.new); })
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'assistants' }, function (p) { onAssistantUpsert(p.new); })
      .on('postgres_changes', { event: 'UPDATE', schema: 'public', table: 'assistants' }, function (p) { onAssistantUpsert(p.new); })
      .on('postgres_changes', { event: 'DELETE', schema: 'public', table: 'assistants' }, function (p) { onAssistantDelete(p.old); })
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'rooms' }, function (p) { onRoomUpsert(p.new); })
      .on('postgres_changes', { event: 'UPDATE', schema: 'public', table: 'rooms' }, function (p) { onRoomUpsert(p.new); })
      .on('postgres_changes', { event: '*', schema: 'public', table: 'api_quotas' }, function (p) { onQuotaChange(p); })
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'api_quota_runs' }, function (p) { onQuotaRunInsert(p.new); });

    ch.subscribe(function (status) {
      if (ch !== channel) return;   // 이미 교체된 예전 채널의 콜백은 무시
      if (status === 'SUBSCRIBED') {
        setConn('live');
        if (!ui.loaded) loadRemote();
        else if (liveOnce) loadRemote({ silent: true });  // 끊겼던 동안 놓친 변경 보충
        liveOnce = true;
      } else if (status === 'CHANNEL_ERROR' || status === 'TIMED_OUT') {
        setConn('error');
        scheduleReconnect(12000);
      } else if (status === 'CLOSED') {
        setConn('connecting');
        scheduleReconnect(5000);
      }
    });
    channel = ch;
  }

  function onMessageInsert(row) {
    if (row.kind === 'analytics') return;   // 🧪 실측 분석 스냅샷은 채팅에 그리지 않는다
    var room = roomById(row.room_id);
    if (!room) { loadRemote({ silent: true }); return; }
    var msg = mapMessage(row);
    if (room.messages.some(function (m) { return m.id === msg.id; })) return;
    room.messages.push(msg);
    sortMessages(room.messages);
    state.updatedAt = Date.now();
    renderTop();
    renderSummary();
    if (room.id === state.activeRoomId) {
      if (ui.dashboardOpen) renderDashboard();
      else if (ui.boardOpen) { if (window.RoomBoost) window.RoomBoost.renderBoard(); }
      else { renderChat(); scrollChatIfNearBottom(); }
    }
  }

  function onAssistantUpsert(row) {
    var room = roomById(row.room_id);
    if (!room) { loadRemote({ silent: true }); return; }
    var mapped = mapAssistant(row, room.assistants.length);
    var i = room.assistants.findIndex(function (a) { return a.id === mapped.id; });
    if (i >= 0) room.assistants[i] = mapped;
    else room.assistants.push(mapped);
    state.updatedAt = Date.now();
    renderAll();
    if (!ui.dashboardOpen && !ui.boardOpen) { renderChat(); scrollChatIfNearBottom(); }
  }

  function onAssistantDelete(old) {
    if (!old || !old.id) return;
    var touched = false;
    state.rooms.forEach(function (room) {
      if (old.room_id && room.id !== old.room_id) return;
      var before = room.assistants.length;
      room.assistants = room.assistants.filter(function (a) { return a.id !== old.id; });
      if (room.assistants.length !== before) touched = true;
    });
    if (!touched) return;
    renderAll();
    if (!ui.dashboardOpen) { renderChat(); scrollChatIfNearBottom(); }
  }

  function onQuotaChange(payload) {
    var row = payload.new && payload.new.provider ? payload.new : null;
    if (!row) {
      if (payload.old && payload.old.provider) {
        state.quotas = state.quotas.filter(function (q) { return q.provider !== payload.old.provider; });
      }
    } else if (QUOTA_HIDDEN_PROVIDERS[row.provider]) {
      state.quotas = state.quotas.filter(function (q) { return q.provider !== row.provider; });
    } else {
      var mapped = mapQuota(row);
      var i = state.quotas.findIndex(function (q) { return q.provider === mapped.provider; });
      if (i >= 0) state.quotas[i] = mapped; else state.quotas.push(mapped);
      sortQuotas();
    }
    state.updatedAt = Date.now();
    renderTop();
    renderDrawer();
    if (isQuotaRoom()) renderQuota();
  }

  function onQuotaRunInsert(row) {
    if (!row || !row.id) return;
    var mapped = mapRun(row);
    state.quotaRuns = state.quotaRuns.filter(function (r) { return r.id !== mapped.id; });
    state.quotaRuns.unshift(mapped);
    state.quotaRuns = state.quotaRuns.slice(0, 8);
    if (isQuotaRoom()) renderQuota();
    renderTop();
  }

  function onRoomUpsert(row) {
    var room = roomById(row.id);
    if (room) {
      room.name = row.name || room.name;
      room.description = row.description || room.description;
      renderTop();
      renderDrawer();
    } else {
      loadRemote({ silent: true });
    }
  }

  /* ── toast ───────────────────────────────────────────────── */
  var toastTimer = null;
  function toast(msg) {
    var el = $('#toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove('show'); }, 2400);
  }

  /* ── rendering: top bar & summary ────────────────────────── */
  function renderTop() {
    var room = currentRoom();
    var c = counts();
    $('#roomTitle').textContent = room ? room.name : '회의실';
    document.title = room ? '# ' + room.name : '# 비서-통합-회의실';
    /* 🗂️ 편별 상태 보드 (v3.12.50) — 다른 도구 화면이 열려 있지 않을 때만 */
    if (ui.boardOpen && !ui.formulaOpen && !ui.intakeOpen && !ui.guideOpen && !ui.officeOpen && !ui.shortsOpen && !ui.realOpen) {
      $('#roomTitle').textContent = '🗂️ 편별 보드';
      document.title = '# 🗂️ 편별 보드';
      $('#roomMeta').textContent = (window.RoomBoost && window.RoomBoost.boardMeta) ? window.RoomBoost.boardMeta() : '편별 현황 · 중복 확인';
      $('#memberCount').textContent = String((window.RoomBoost && window.RoomBoost.boardCount) ? window.RoomBoost.boardCount() : 0);
      return;
    }
    if (ui.formulaOpen) {
      $('#roomTitle').textContent = '🔥 대박 공식 분석';
      document.title = '# 🔥 대박 공식 분석';
      var fl = (formulaState.data && formulaState.data.channels) || [];
      $('#roomMeta').textContent = formulaState.data
        ? (fl.length + '채널 · Top3 스튜디오 지표 · ' + (formulaState.loading ? '새로 읽는 중' : relTime(formulaState.fetchedAt)) + ' 기준')
        : (formulaState.loading ? '유튜브 스튜디오에서 읽는 중…' : (formulaState.error ? '읽기 실패' : '대박 공식'));
      $('#memberCount').textContent = String(fl.length || 4);
      return;
    }
    if (ui.intakeOpen) {
      $('#roomTitle').textContent = '📥 소재 & 접수';
      document.title = '# 📥 소재 & 접수';
      $('#roomMeta').textContent = radarState.items.length
        ? radarState.items.length + '건 · ' + (radarState.loading ? '새로 읽는 중' : relTime(radarState.fetchedAt))
        : (radarState.loading ? '불러오는 중…' : (radarState.error ? '읽기 실패' : '레이더'));
      $('#memberCount').textContent = String(radarState.items.length);
      return;
    }
    if (ui.guideOpen) {
      $('#roomTitle').textContent = '📋 5채널 지침서';
      document.title = '# 📋 5채널 지침서';
      $('#roomMeta').textContent = guideState.cards.length
        ? guideState.cards.length + '채널 · ' + (guideState.loading ? '새로 읽는 중' : relTime(guideState.fetchedAt))
        : (guideState.loading ? '노션에서 읽는 중…' : (guideState.error ? '읽기 실패' : '지침서'));
      $('#memberCount').textContent = String(guideState.cards.length || 4);
      return;
    }
    if (ui.officeOpen) {
      $('#roomTitle').textContent = '🏢 AI 오피스';
      document.title = '# 🏢 AI 오피스';
      $('#roomMeta').textContent = (window.PickleOffice && window.PickleOffice.summary)
        ? window.PickleOffice.summary() : '실장 9명 · 업무 관제';
      $('#memberCount').textContent = '8';
      return;
    }
    if (ui.shortsOpen) {
      $('#roomTitle').textContent = '🎬 쇼츠 제작실';
      document.title = '# 🎬 쇼츠 제작실';
      var sres = shortsState.result;
      $('#roomMeta').textContent = shortsState.running
        ? '만드는 중… ' + ssChannelLabel(shortsState.channel)
        : (sres
          ? ssChannelLabel(sres.channel) + ' · 도파민 ' + ((sres.dopamine && sres.dopamine.score) || '—') + '/10'
          : ssChannelLabel(shortsState.channel) + ' · 주제만 넣으면 한 세트');
      $('#memberCount').textContent = '3';
      return;
    }
    if (room && room.slug === CAL_SLUG) {
      $('#roomTitle').textContent = '📅 업로드 캘린더';
      document.title = '# 📅 업로드 캘린더';
      var cs = calMonthStats();
      $('#roomMeta').textContent = (calState.loading && !calState.items.length)
        ? '노션에서 불러오는 중…'
        : ((calState.error && !calState.items.length)
          ? '노션 읽기 실패'
          : cs.total + '건 · 공개 ' + cs.done +
            (cs.scheduled ? ' · 예약 ' + cs.scheduled : ''));
      $('#memberCount').textContent = String(cs.total);
      return;
    }
    if (room && room.slug === YT_SLUG) {
      $('#roomTitle').textContent = '📺 채널 분석';
      document.title = '# 📺 채널 분석';
      var ys = (ytState.data && ytState.data.summary) || null;
      if (ytState.loading && !ys) $('#roomMeta').textContent = '유튜브에서 불러오는 중…';
      else if (ytState.error && !ys) $('#roomMeta').textContent = '유튜브 읽기 실패';
      else if (ys) {
        $('#roomMeta').textContent = '구독 ' + ytNum(ys.subscribers) + ' · 7일 조회 ' + ytNum(ys.views7d) +
          ' · 미응답 댓글 ' + (ys.unanswered || 0) +
          (ytState.fetchedAt ? ' · ' + relTime(ytState.fetchedAt) : '');
      } else $('#roomMeta').textContent = '유튜브 통계를 기다리는 중…';
      $('#memberCount').textContent = ys ? String(ys.unanswered || 0) : '0';
      return;
    }
    if (room && room.slug === QUOTA_SLUG) {
      $('#roomTitle').textContent = '📊 AI-API 사용량';
      document.title = '# 📊 AI-API 사용량';
      var qc = quotaCounts();
      var lastAt = lastMeasuredAt();
      $('#roomMeta').textContent = 'API ' + qc.total + '개 · 정상 ' + qc.ok + ' · 한도초과 ' + qc.limited +
        ' · ' + (lastAt ? '마지막 실측 ' + relTime(lastAt) : '실측 기록 없음');
      $('#memberCount').textContent = String(qc.total);
      return;
    }
    if (!room) {
      $('#roomMeta').textContent = ui.loaded ? '회의실이 없습니다' : '불러오는 중…';
      $('#memberCount').textContent = '0';
      return;
    }
    $('#roomMeta').textContent = room.messages.length + '개 메시지 · 온라인 ' + c.online + '/' + (c.total + 1);
    $('#memberCount').textContent = String(c.total + 1);
  }

  function renderSummary() {
    var c = counts();
    $('#sumRisk').textContent = c.risk;
    $('#sumSoon').textContent = c.soon;
    $('#sumOk').textContent = c.ok;
    $('#sumUnknown').textContent = c.unknown;
    [['#sumRisk', c.risk], ['#sumSoon', c.soon], ['#sumOk', c.ok], ['#sumUnknown', c.unknown]].forEach(function (pair) {
      var el = $(pair[0]);
      if (el) el.closest('.sum-count').classList.toggle('has', pair[1] > 0);
    });
    var diff = Date.now() - (state.updatedAt || Date.now());
    var label = !state.updatedAt ? '—' : (diff < 60 * 1000 ? '방금 갱신' : (Math.floor(diff / MIN) + '분 전 갱신'));
    $('#summaryUpdated').textContent = label;
  }

  /* ── rendering: chat ─────────────────────────────────────── */
  function mentionMatcher() {
    var room = currentRoom();
    if (!room) return null;
    var names = ['전체'].concat(room.assistants.map(function (a) { return a.name; }));
    names = names.filter(Boolean).sort(function (a, b) { return b.length - a.length; });
    if (!names.length) return null;
    return new RegExp('@(' + names.map(escapeRegExp).join('|') + ')', 'g');
  }

  function appendHighlighted(parent, text, query) {
    if (!query) { parent.appendChild(document.createTextNode(text)); return; }
    var q = query.toLowerCase();
    var lower = text.toLowerCase();
    var i = 0, idx;
    while ((idx = lower.indexOf(q, i)) !== -1) {
      if (idx > i) parent.appendChild(document.createTextNode(text.slice(i, idx)));
      var mark = document.createElement('mark');
      mark.textContent = text.slice(idx, idx + q.length);
      parent.appendChild(mark);
      i = idx + q.length;
    }
    if (i < text.length) parent.appendChild(document.createTextNode(text.slice(i)));
  }

  function renderMessageText(target, text, query) {
    var matcher = mentionMatcher();
    if (!matcher) { appendHighlighted(target, text, query); return; }
    matcher.lastIndex = 0;
    var last = 0, m;
    while ((m = matcher.exec(text)) !== null) {
      if (m.index > last) appendHighlighted(target, text.slice(last, m.index), query);
      var span = document.createElement('span');
      span.className = 'mention' + (m[1] === '전체' ? ' all' : '');
      span.textContent = '@' + m[1];
      target.appendChild(span);
      last = m.index + m[0].length;
    }
    if (last < text.length) appendHighlighted(target, text.slice(last), query);
  }

  function avatarEl(name, color, emoji, size) {
    var el = document.createElement('div');
    el.className = 'avatar';
    el.style.background = color || '#94a3b8';
    if (size) { el.style.width = size + 'px'; el.style.height = size + 'px'; }
    if (emoji) {
      el.textContent = emoji;
      el.classList.add('emoji');
    } else {
      el.textContent = (name || '?').trim().charAt(0).toUpperCase();
    }
    return el;
  }

  function authorOf(msg) {
    if (msg.type === 'user') return { name: '나', color: '#111827', emoji: '' };
    var a = assistantById(msg.authorId);
    if (a) return { name: a.name, color: a.color, emoji: a.emoji };
    return { name: msg.name || '알 수 없음', color: '#94a3b8', emoji: msg.emoji || '' };
  }

  function renderChat(opts) {
    opts = opts || {};
    if (isQuotaRoom() || isCalendarRoom() || isYoutubeRoom()) return;   // 채널방은 각자의 화면을 따로 쓴다
    var list = $('#chatList');
    var chatEl = $('#chatView');
    var room = currentRoom();
    var prevTop = chatEl.scrollTop;
    var q = ui.search.trim().toLowerCase();

    var msgs = room ? room.messages.slice() : [];
    if (q) {
      msgs = msgs.filter(function (m) {
        if (m.type === 'system') return m.text.toLowerCase().indexOf(q) !== -1;
        var a = m.authorId === 'me' ? { name: '나' } : assistantById(m.authorId);
        var name = (a && a.name) || m.name || '';
        return m.text.toLowerCase().indexOf(q) !== -1 || name.toLowerCase().indexOf(q) !== -1;
      });
    }

    if (q) $('#searchCount').textContent = msgs.length ? msgs.length + '개 일치' : '결과 없음';
    else $('#searchCount').textContent = '';

    list.innerHTML = '';

    if (!room) {
      var ph = document.createElement('div');
      ph.className = 'chat-empty';
      ph.innerHTML = ui.loaded
        ? '<b>회의실이 없습니다</b>왼쪽 메뉴에서 새 회의실을 만들어 보세요.'
        : '<b>회의실을 불러오는 중…</b>Supabase에 연결하고 있습니다.';
      list.appendChild(ph);
      if (window.RoomBoost) window.RoomBoost.afterChatRender();
      return;
    }

    if (!msgs.length) {
      var empty = document.createElement('div');
      empty.className = 'chat-empty';
      empty.innerHTML = q
        ? '<b>검색 결과가 없습니다</b>다른 단어로 찾아보세요.'
        : '<b>아직 메시지가 없습니다</b>아래에 지시를 입력하거나 @멘션으로 비서를 불러보세요.';
      list.appendChild(empty);
      if (window.RoomBoost) window.RoomBoost.afterChatRender();
      return;
    }

    var lastDay = null;
    msgs.forEach(function (msg) {
      var label = dayLabel(msg.at);
      if (label !== lastDay) {
        var day = document.createElement('div');
        day.className = 'day';
        day.textContent = label;
        list.appendChild(day);
        lastDay = label;
      }

      if (msg.type === 'system') {
        var sys = document.createElement('div');
        sys.className = 'msg system';
        var pill = document.createElement('div');
        pill.className = 'sys-pill';
        appendHighlighted(pill, msg.text, ui.search.trim());
        sys.appendChild(pill);
        list.appendChild(sys);
        return;
      }

      var isMe = msg.type === 'user';
      var author = authorOf(msg);

      var wrap = document.createElement('div');
      wrap.className = 'msg' + (isMe ? ' me' : '');
      /* v3.12.50 · 미응답 멘션 배지(room-boost.js)가 메시지를 찾을 수 있게 식별자를 남긴다 */
      wrap.dataset.mid = msg.id;
      wrap.dataset.mat = String(msg.at || 0);
      wrap.dataset.mauthor = author.name || '';
      wrap.appendChild(avatarEl(author.name, author.color, author.emoji));

      var body = document.createElement('div');
      body.className = 'msg-body';

      var nameRow = document.createElement('div');
      nameRow.className = 'msg-name';
      var nameSpan = document.createElement('span');
      nameSpan.textContent = author.name;
      var time = document.createElement('span');
      time.className = 'msg-time';
      time.textContent = fmtClock(msg.at);
      time.title = dayLabel(msg.at) + ' ' + fmtClock(msg.at);
      nameRow.appendChild(nameSpan);
      nameRow.appendChild(time);

      var bubble = document.createElement('div');
      bubble.className = 'bubble';
      renderMessageText(bubble, msg.text, ui.search.trim());

      body.appendChild(nameRow);
      body.appendChild(bubble);
      wrap.appendChild(body);
      list.appendChild(wrap);
    });

    if (window.RoomBoost) window.RoomBoost.afterChatRender();
    if (opts.bottom) requestAnimationFrame(scrollToBottom);
    else if (prevTop) chatEl.scrollTop = prevTop;
  }

  function scrollToBottom() {
    var chatEl = $('#chatView');
    chatEl.scrollTop = chatEl.scrollHeight;
  }

  function settleAtBottom() {
    scrollToBottom();
    requestAnimationFrame(scrollToBottom);
    setTimeout(scrollToBottom, 240);
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(function () { scrollToBottom(); }).catch(function () {});
    }
  }

  function scrollChatIfNearBottom() {
    var chatEl = $('#chatView');
    if (chatEl.hidden) return;
    var near = chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 200;
    if (near) requestAnimationFrame(scrollToBottom);
  }

  /* ── rendering: dashboard ────────────────────────────────── */
  function cardHTML(a) {
    var st = statusOf(a);
    var pctTxt = fmtPct(a.remaining);
    var w = a.remaining == null ? 0 : clamp(Number(a.remaining), 0, 100);
    var reported = isReported(a);
    var meta = '';

    if (a.resetAt) {
      meta += '<div class="meta-row">' +
        '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.4"/><path d="M12 7.6V12l3 2"/></svg>' +
        '<span>' + esc(relUntil(a.resetAt)) + '</span></div>';
    }
    if (a.lastReportAt) {
      meta += '<div class="meta-row' + (reported ? '' : ' warn') + '">' +
        '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.4"/><path d="M12 8v4.4l2.8 1.8"/></svg>' +
        '<span>보고 ' + esc(relTime(a.lastReportAt)) + (reported ? '' : ' · 갱신 필요') + '</span></div>';
    } else {
      meta += '<div class="meta-row">' +
        '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.4"/><path d="M9 12h6"/></svg>' +
        '<span>보고 기록 없음</span></div>';
    }

    var tags = '';
    if (a.extra) tags += '<span class="tag">추가 ' + esc(a.extra) + '</span>';
    if (a.model) tags += '<span class="tag">' + esc(a.model) + '</span>';
    if (a.note) tags += '<span class="tag" title="' + esc(a.note) + '">' + esc(a.note) + '</span>';

    return '' +
      '<article class="card" data-id="' + esc(a.id) + '">' +
      '<div class="card-top">' +
      '<span class="dot" data-state="' + st + '"></span>' +
      '<span class="card-name">' + esc(a.emoji) + ' ' + esc(a.name) + '</span>' +
      '<span class="badge' + (a.mode === 'manual' ? ' manual' : '') + '">' + (a.mode === 'manual' ? '수동' : '자동') + '</span>' +
      '</div>' +
      '<div class="pct-row">' +
      (st === 'unknown'
        ? '<span class="pct unknown">—</span><span class="pct-label">미보고</span>'
        : '<span class="pct">' + pctTxt + '<small>%</small></span><span class="pct-label">남음</span>') +
      '</div>' +
      '<div class="bar"><i data-state="' + st + '" style="width:' + w + '%"></i></div>' +
      '<span class="status-pill" data-state="' + st + '"><i></i>' + STATUS_LABEL[st] + '</span>' +
      (meta ? '<div class="card-meta">' + meta + '</div>' : '') +
      (tags ? '<div class="tags">' + tags + '</div>' : '') +
      '<button class="card-btn" data-act="edit" data-id="' + esc(a.id) + '">잔여 입력</button>' +
      '</article>';
  }

  function sectionHTML(title, list) {
    if (!list.length) return '';
    return '<section class="dash-section">' +
      '<div class="section-head">' + title + ' <span class="section-count">' + list.length + '명</span></div>' +
      '<div class="card-grid">' + list.map(cardHTML).join('') + '</div>' +
      '</section>';
  }

  function renderDashboard() {
    var room = currentRoom();
    var c = counts();
    $('#dashMeta').textContent = c.total + '명 · ' + c.reported + '명 보고 · 위험 <' +
      state.settings.risk + '% · 임박 <' + state.settings.soon + '% · ' +
      state.settings.staleHours + '시간 지나면 갱신 필요';

    if (!room) {
      $('#dashBody').innerHTML = '<div class="dash-empty">회의실을 불러오는 중입니다.</div>';
      return;
    }
    var daily = room.assistants.filter(function (a) { return a.period === 'daily'; });
    var weekly = room.assistants.filter(function (a) { return a.period === 'weekly'; });

    var html = '';
    if (!room.assistants.length) {
      html = '<div class="dash-empty">아직 등록된 비서가 없습니다.<br>＋ 버튼으로 비서를 초대해 보세요.</div>';
    } else {
      html += sectionHTML('일일', daily);
      html += sectionHTML('주간', weekly);
    }
    keepScroll($('#dashboard'), function () { $('#dashBody').innerHTML = html; });
  }

  function setDashboard(open) {
    ui.dashboardOpen = open;
    if (isQuotaRoom() || isYoutubeRoom()) { applyRoomMode(); return; }
    $('#dashboard').hidden = !open;
    $('#chatView').hidden = open;
    $('#summaryToggle').setAttribute('aria-expanded', String(open));
    $('#summaryRight').classList.toggle('collapsed', !open);
    if (open) {
      renderDashboard();
      $('#dashboard').scrollTop = 0;
    } else {
      renderChat();
      settleAtBottom();
    }
    applyRoomMode();
  }

  /* ── rendering: 📊 AI-API-사용량 채널방 ──────────────────── */
  function quotaDot(status) {
    if (status === 'ok') return 'ok';
    if (status === 'limited' || status === 'error') return 'risk';
    return 'unknown';
  }

  function quotaChipsHTML(c) {
    return [['ok', '정상', c.ok], ['limited', '한도초과', c.limited], ['error', '오류', c.error], ['unknown', '미확인', c.unknown]]
      .map(function (p) {
        return '<span class="q-chip" data-state="' + p[0] + '"><i></i>' + p[1] + ' <b>' + p[2] + '</b></span>';
      }).join('');
  }

  function quotaCardHTML(q) {
    var st = q.status;
    var pct = q.remainingPct;
    var est = q.pctSource === 'estimated';
    var rankInfo = aiRankOf(q.provider);
    var rankTag = rankInfo ? '<span class="q-rank" data-rank="' + rankInfo.rank + '" title="AI 팀장 실사용 순위 (2026-12-03)">' + rankInfo.rank + '위</span>' : '';
    var notionTag = '';
    if (q.notionSync && q.notionSync.ok !== false && q.notionUsed > 0) {
      var unit = q.notionUnit === '자' ? '자' : '회';
      notionTag = '<span class="q-tag notion" title="노션 03 - 제작 기록에 적힌 외부 사용분(하한 추정)을 합산한 값입니다">노션 +' +
        esc(Number(q.notionUsed).toLocaleString('ko-KR')) + unit + '</span>';
    }
    var value;
    if (pct != null) {
      value = '<span class="q-value">' + fmtPct(pct) + '<small>%</small></span><span class="q-value-sub">남음</span>' +
        (est ? '<span class="q-tag" title="API가 숫자를 주지 않아 기준 무료 한도에서 누적 사용량을 뺀 예상치입니다">예상</span>' : '') +
        notionTag;
    } else if (st === 'ok') {
      value = '<span class="q-value word ok">사용 가능</span>';
    } else if (st === 'limited') {
      value = '<span class="q-value word limited">한도 초과</span>';
    } else if (st === 'error') {
      value = '<span class="q-value word error">호출 오류</span>';
    } else {
      value = '<span class="q-value word">미확인</span>';
    }
    var bar = pct == null ? '' :
      '<div class="bar"' + (est ? ' data-src="est"' : '') + '><i data-state="' + st + '" style="width:' + clamp(pct, 0, 100) + '%"></i></div>';
    var meta = '';
    if (q.remainingText) meta += '<span class="q-line">' + esc(q.remainingText) + '</span>';
    if (q.limitText) meta += '<span class="q-line muted">' + (est ? '예상 기준 · ' : '') + esc(q.limitText) + '</span>';
    if (q.resetAt && q.resetAt > Date.now()) meta += '<span class="q-line accent">' + esc(relUntil(q.resetAt)) + '</span>';
    if (q.usedText) meta += '<span class="q-line muted">' + esc(q.usedText) + '</span>';
    if (q.notionSync && q.notionSync.ok !== false && q.notionUsed > 0 && q.notionSync.episodes_list && q.notionSync.episodes_list.length) {
      meta += '<span class="q-line muted">노션 기록 ' + esc(q.notionSync.episodes_list.join('·')) + ' 합산</span>';
    }
    if (q.notionSync && q.notionSync.hints && q.notionSync.hints.length) {
      meta += '<span class="q-line muted">노션: ' + esc(q.notionSync.hints[0]) + '</span>';
    }
    if (q.notes) meta += '<span class="q-line warn">' + esc(q.notes) + '</span>';
    return '<article class="q-card" data-state="' + st + '"' + (est ? ' data-src="est"' : '') + '>' +
      '<div class="q-top">' +
      '<span class="q-emoji">' + esc(q.emoji) + '</span>' +
      '<span class="q-name">' + esc(q.label) + '</span>' +
      '<span class="q-badge" data-state="' + st + '">' + (QUOTA_STATUS_LABEL[st] || st) + '</span>' +
      rankTag +
      '</div>' +
      (rankInfo ? '<p class="q-role">' + esc(rankInfo.role) + '</p>' : '') +
      '<div class="q-value-row">' + value + '</div>' +
      bar +
      '<div class="q-meta">' + meta + '</div>' +
      (q.guide ? '<p class="q-guide">' + esc(q.guide) + '</p>' : '') +
      '<div class="q-foot"><span>확인 ' + (q.checkedAt ? esc(relTime(q.checkedAt)) : '—') + '</span>' +
      '<span>' + (q.httpStatus ? 'HTTP ' + q.httpStatus : '') + '</span></div>' +
      '</article>';
  }

  function notionSummary() {
    var seen = false, ok = false, eps = {}, total = 0, err = null, fresh = null;
    state.quotas.forEach(function (q) {
      if (!q.notionSync) return;
      seen = true;
      if (q.notionSync.ok !== false) ok = true;
      else if (q.notionSync.error && !err) err = String(q.notionSync.error);
      (q.notionSync.episodes_list || []).forEach(function (e) { eps[e] = 1; });
      if (q.notionSync.episodes) total = Math.max(total, Number(q.notionSync.episodes) || 0);
      if (q.notionSync.fetched_at && !fresh) fresh = Date.parse(q.notionSync.fetched_at) || null;
    });
    var list = Object.keys(eps).sort(function (a, b) {
      var ca = a.replace(/\d+/g, ''), cb = b.replace(/\d+/g, '');
      if (ca !== cb) return ca < cb ? -1 : 1;
      return Number(a.replace(/\D+/g, '')) - Number(b.replace(/\D+/g, ''));
    });
    return { seen: seen, ok: ok, episodes: list, total: total, error: err, fetchedAt: fresh };
  }

  function renderQuota() {
    var c = quotaCounts();
    var lastAt = lastMeasuredAt();
    var lastEl = $('#quotaLast');
    if (lastEl) {
      if (lastAt) {
        var fresh = (Date.now() - lastAt) < 6 * HOUR;
        lastEl.innerHTML = '마지막 실측 <b>' + esc(fmtClock(lastAt)) + '</b> · ' + esc(relTime(lastAt)) +
          (fresh ? '' : ' <span class="q-stale">· 갱신 필요</span>');
      } else {
        lastEl.textContent = '실측 기록 없음';
      }
    }
    var chips = $('#quotaChips');
    if (chips) chips.innerHTML = quotaChipsHTML(c);
    renderQuotaRankBoard();
    var notionEl = $('#quotaNotion');
    if (notionEl) {
      var ns = notionSummary();
      if (!ns.seen) {
        notionEl.hidden = true;
        notionEl.innerHTML = '';
      } else if (ns.ok) {
        var shown = ns.episodes.slice(0, 8).join('·');
        var more = ns.episodes.length > 8 ? ' 외 ' + (ns.episodes.length - 8) + '건' : '';
        notionEl.hidden = false;
        notionEl.innerHTML = '<b>노션 03 - 제작 기록 반영됨</b>' +
          (ns.episodes.length ? ' · 외부 기록 ' + ns.episodes.length + '건 합산 (' + esc(shown) + esc(more) + ')' : '') +
          (ns.fetchedAt ? ' · ' + esc(relTime(ns.fetchedAt)) : '');
      } else {
        notionEl.hidden = false;
        notionEl.innerHTML = '<b>노션 기록 조회 실패</b> · 직전에 합산한 값을 그대로 둡니다' +
          (ns.error ? ' (' + esc(ns.error) + ')' : '');
      }
    }
    var grid = $('#quotaGrid');
    if (grid) {
      grid.innerHTML = state.quotas.length
        ? state.quotas.map(quotaCardHTML).join('')
        : '<div class="q-empty">실측 기록이 없습니다.<br>위의 <b>실시간 실측 새로고침</b> 버튼을 누르면 채워집니다.</div>';
    }
    var runsEl = $('#quotaRuns');
    if (runsEl) {
      /* 전체 제공자를 다 돈 실측만 '기록'으로 보여준다 (--only 부분 점검 제외) */
      var runs = state.quotaRuns.filter(function (r) { return !state.quotas.length || r.total >= state.quotas.length; });
      runsEl.innerHTML = runs.length ? runs.map(function (r) {
        return '<div class="q-run">' +
          '<span class="q-run-time">' + esc(dayLabel(r.finishedAt)) + ' ' + esc(fmtClock(r.finishedAt)) + '</span>' +
          '<span class="q-run-nums"><b class="ok">' + r.ok + '</b> 정상 · <b class="lim">' + r.limited +
          '</b> 한도 · <b class="err">' + r.error + '</b> 오류</span>' +
          '</div>';
      }).join('') : '<p class="set-hint">아직 실측 기록이 없습니다.</p>';
    }
    var rc = $('#quotaRunCount');
    if (rc) {
      var nRuns = state.quotaRuns.filter(function (r) { return !state.quotas.length || r.total >= state.quotas.length; }).length;
      rc.textContent = nRuns ? '(' + nRuns + '회)' : '';
    }
  }

  /* ── 📅 업로드-캘린더 채널방 (노션 일정 · Edge Function이 노션을 읽는다) ── */
  var CAL_SLUG = 'upload-calendar';
  var CAL_DOW = ['일', '월', '화', '수', '목', '금', '토'];
  /* 화면에 보이는 이름은 한글 — ショッと見て는 2026-12-05에 '엑스의 고백'(@xgoback)으로 이름을 바꿨고,
     2026-12-06부터는 일본어가 아니라 40대 퇴직·자영업 현실 고백 한국어 채널이다. */
  var CAL_CH = {
    kr: { flag: '<img src="https://flagcdn.com/w20/kr.png" alt="KR" class="flag-img">', name: '별별해외이슈' },
    jp: { flag: '🗣', name: '엑스의 고백' },
    sk: { flag: '🎬', name: '숏까뜨' },
    gt: { flag: '📺', name: '방구석테레비' },
    c404: { flag: '🕵️', name: '케이스 404' },
    etc: { flag: '🗓', name: '기타' }
  };
  var CAL_STATUS = {
    done: { label: '공개 완료', icon: '✅', short: '공개' },
    scheduled: { label: '예약됨', icon: '⏳', short: '예약' },
    warn: { label: '보완 필요', icon: '⚠️', short: '보완' },
    missing: { label: '미제작', icon: '⛔', short: '누락' },
    private: { label: '비공개', icon: '🔒', short: '비공개' },
    unknown: { label: '확인 필요', icon: '•', short: '확인' }
  };
  var CAL_DRAWER_STATE = { done: 'ok', scheduled: 'soon', missing: 'risk', warn: 'risk', private: 'unknown', unknown: 'unknown' };
  var calState = {
    items: [], fetchedAt: 0, lastAttempt: 0, source: null, error: null,
    loading: false, started: false, inFlight: false,
    month: '', selected: '', filter: 'all', retried: false
  };

  function isCalendarRoom() {
    var r = currentRoom();
    return !!(r && r.slug === CAL_SLUG);
  }
  function calPad(n) { return (n < 10 ? '0' : '') + n; }
  function calDateKey(d) { return d.getFullYear() + '-' + calPad(d.getMonth() + 1) + '-' + calPad(d.getDate()); }
  function calTodayKey() { return calDateKey(new Date()); }
  function calMonthOf(key) { return (key || calTodayKey()).slice(0, 7); }
  function calMonthLabel(mk) { return (+mk.slice(0, 4)) + '년 ' + (+mk.slice(5, 7)) + '월'; }
  function calShiftMonth(mk, delta) {
    var y = +mk.slice(0, 4), m = +mk.slice(5, 7) - 1 + delta;
    var d = new Date(y, m, 1);
    return d.getFullYear() + '-' + calPad(d.getMonth() + 1);
  }
  function calFiltered() {
    return calState.items.filter(function (it) {
      return calState.filter === 'all' || it.channel === calState.filter;
    });
  }
  function calItemsOn(key) {
    return calFiltered().filter(function (it) { return it.date === key; });
  }
  function calTally(list) {
    var t = { total: list.length, done: 0, scheduled: 0, missing: 0, warn: 0, unknown: 0 };
    list.forEach(function (it) { if (t[it.status] != null) t[it.status]++; });
    return t;
  }
  function calDotStatus(list) {
    if (!list.length) return '';
    var has = function (s) { return list.some(function (i) { return i.status === s; }); };
    if (has('missing')) return 'missing';
    if (has('warn')) return 'warn';
    if (has('scheduled')) return 'scheduled';
    if (has('done')) return 'done';
    return 'unknown';
  }
  function calMonthStats() {
    var mk = calState.month || calMonthOf(calState.selected || calTodayKey());
    var t = calTally(calState.items.filter(function (it) { return (it.date || '').slice(0, 7) === mk; }));
    t.month = mk;
    return t;
  }

  /* 채널 목록 단일 소스 — 캘린더 함수 응답의 channels 배열(_shared/channels.ts 파생)을
     화면 CAL_CH 에 반영한다. 서버에 새 채널이 생기면 앱을 고치지 않아도 칩·카드가 생긴다.
     (kr 깃발은 기존처럼 국기 이미지를 쓴다) */
  function applyServerChannels(list) {
    if (!Array.isArray(list) || !list.length) return;
    list.forEach(function (c) {
      if (!c || !c.key) return;
      var prev = CAL_CH[c.key] || {};
      var flag = (c.key === 'kr' && prev.flag) ? prev.flag : (c.flag || prev.flag || '🗓');
      CAL_CH[c.key] = { flag: flag, name: c.label || c.notionName || prev.name || c.key };
    });
  }

  async function calFetch(force, quiet) {
    var url = CFG.calendarFunctionUrl || '';
    if (calState.inFlight) return;
    calState.inFlight = true;
    calState.loading = true;
    calState.lastAttempt = Date.now();
    renderCalendar();
    renderTop();
    try {
      var res = await fetch(url + (force ? '?refresh=1' : ''), {
        headers: functionHeaders(),
        cache: 'no-store'
      });
      var data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!res.ok || !data || data.ok === false) {
        throw new Error((data && data.message) || ('HTTP ' + res.status));
      }
      calState.items = Array.isArray(data.items) ? data.items : [];
      calState.source = data.source || null;
      /* 채널 목록은 서버(_shared/channels.ts)가 준다 — 새 채널을 서버에만 추가하면 화면도 따라온다 */
      applyServerChannels(data.channels);
      calState.fetchedAt = data.fetchedAt ? (Date.parse(data.fetchedAt) || Date.now()) : Date.now();
      calState.error = null;
      if (!calState.selected) calState.selected = calTodayKey();
      if (!calState.month) calState.month = calMonthOf(calState.selected);
      if (force && !quiet) toast('노션 일정을 새로 불러왔습니다 · ' + calState.items.length + '건');
    } catch (err) {
      calState.error = (err && err.message) || String(err);
      /* 노션은 동시 요청에 429 를 주기도 한다 — 한 번만 4초 뒤 조용히 다시 읽는다 */
      if (!force && !calState.retried) {
        calState.retried = true;
        setTimeout(function () { if (!calState.items.length) calFetch(false); }, 4000);
      }
      if (force && !quiet) toast('노션 일정을 불러오지 못했습니다: ' + calState.error);
    } finally {
      calState.inFlight = false;
      calState.loading = false;
      calState.started = true;
      renderCalendar();
      /* 유튜브방의 '우리 채널 현황'은 노션 06 을 합쳐 그린다 — 캘린더가 늦게 도착하면 다시 그린다 */
      if (isYoutubeRoom()) renderYoutube();
      renderTop();
      renderDrawer();
      /* 🗂️ 편별 상태 보드는 캘린더를 시드로 쓰므로 도착하면 다시 그린다 (v3.12.50) */
      if (window.RoomBoost) window.RoomBoost.onCalendarUpdated();
    }
  }

  function renderCalendar() {
    var root = $('#calendarView');
    if (!root) return;
    keepScroll($('#calScroll'), renderCalendarBody);
  }

  function renderCalendarBody() {
    var root = $('#calendarView');
    if (!root) return;
    var btn = $('#calRefresh');
    if (btn) {
      btn.classList.toggle('spin', calState.loading);
      btn.disabled = calState.loading;
      btn.setAttribute('aria-busy', calState.loading ? 'true' : 'false');
      var lbl = btn.querySelector('.c-refresh-label');
      if (lbl) lbl.textContent = calState.loading ? '동기화 중…' : '노션 새로고침';
    }
    var syncEl = $('#calSynced');
    if (syncEl) {
      if (calState.loading && !calState.items.length) {
        syncEl.textContent = '노션에서 일정을 불러오는 중…';
        syncEl.removeAttribute('data-state');
      } else if (calState.error) {
        syncEl.textContent = '노션 읽기 실패 · ' + calState.error;
        syncEl.setAttribute('data-state', 'error');
      } else if (calState.fetchedAt) {
        var edited = calState.source && calState.source.lastEditedTime ? Date.parse(calState.source.lastEditedTime) : 0;
        syncEl.innerHTML = '노션 <b>' + esc(fmtClock(calState.fetchedAt)) + '</b> 동기화 · ' + esc(relTime(calState.fetchedAt));
        syncEl.title = edited ? '노션 페이지 수정 ' + relTime(edited) + ' · ' + (calState.items.length + '건') : '';
        syncEl.removeAttribute('data-state');
      } else {
        syncEl.textContent = '아직 동기화하지 않았습니다.';
        syncEl.removeAttribute('data-state');
      }
    }
    if (!calState.month) calState.month = calMonthOf(calState.selected || calTodayKey());
    if (!calState.selected) calState.selected = calTodayKey();
    renderCalMonthbar();
    renderCalGrid();
    renderCalDetail();
  }

  function renderCalMonthbar() {
    var el = $('#calMonthbar');
    if (!el) return;
    var mk = calState.month || calMonthOf(calTodayKey());
    var t = calTally(calFiltered().filter(function (it) { return (it.date || '').slice(0, 7) === mk; }));
    var label = calState.filter === 'all' ? '' : ' · ' + (CAL_CH[calState.filter] ? CAL_CH[calState.filter].name : '');
    if (!t.total) {
      el.innerHTML = '<span class="c-mb-label">' + (+mk.slice(5, 7)) + '월' + esc(label) + '</span><span class="c-mb-empty">등록된 일정 없음</span>';
      return;
    }
    el.innerHTML = '<span class="c-mb-label">' + (+mk.slice(5, 7)) + '월' + esc(label) + '</span>' +
      '<span class="c-mb">총 <b>' + t.total + '</b>건</span>' +
      '<span class="c-mb ok"><i class="c-dot" data-s="done"></i>공개 <b>' + t.done + '</b></span>' +
      '<span class="c-mb wait"><i class="c-dot" data-s="scheduled"></i>예약 <b>' + t.scheduled + '</b></span>' +
      (t.missing ? '<span class="c-mb miss"><i class="c-dot" data-s="missing"></i>미제작 <b>' + t.missing + '</b></span>' : '') +
      (t.warn ? '<span class="c-mb warn"><i class="c-dot" data-s="warn"></i>보완 <b>' + t.warn + '</b></span>' : '');
  }

  function renderCalGrid() {
    var grid = $('#calGrid');
    if (!grid) return;
    var mk = calState.month || calMonthOf(calTodayKey());
    var y = +mk.slice(0, 4), m = +mk.slice(5, 7);
    var monthEl = $('#calMonth');
    if (monthEl) monthEl.textContent = calMonthLabel(mk);
    var startDow = new Date(y, m - 1, 1).getDay();
    var days = new Date(y, m, 0).getDate();
    var cells = Math.ceil((startDow + days) / 7) * 7;
    var today = calTodayKey();
    var html = '';
    for (var i = 0; i < cells; i++) {
      var d = new Date(y, m - 1, 1 - startDow + i);
      var key = calDateKey(d);
      var out = d.getMonth() !== m - 1;
      var list = out ? [] : calItemsOn(key);
      var cls = 'c-day' + (out ? ' out' : '') + (d.getDay() === 0 ? ' sun' : '') + (d.getDay() === 6 ? ' sat' : '') +
        (key === today ? ' today' : '') + (key === calState.selected ? ' sel' : '');
      var label = (d.getMonth() + 1) + '월 ' + d.getDate() + '일';
      var chips = '';
      ['kr', 'jp', 'sk', 'gt', 'c404', 'etc'].forEach(function (ch) {
        if (calState.filter !== 'all' && calState.filter !== ch) return;
        var part = list.filter(function (it) { return it.channel === ch; });
        if (!part.length) return;
        var done = part.filter(function (it) { return it.status === 'done'; }).length;
        var st = calDotStatus(part);
        var meta = CAL_CH[ch] || CAL_CH.etc;
        // 기타(스레드 등)는 공개/전체 비율이 의미가 없어 건수만 보여 준다
        var count = ch === 'etc' ? String(part.length) : ('<b>' + done + '</b>/' + part.length);
        chips += '<span class="c-chip" data-ch="' + ch + '" data-s="' + st + '"><span class="cf" aria-hidden="true">' + flagHTML(meta.flag) + '</span>' +
          count + '<i class="c-dot" data-s="' + st + '"></i></span>';
        label += ', ' + meta.name + ' ' + part.length + '건 중 ' + done + '건 공개';
      });
      if (list.length) label += ' · 업로드 ' + list.length + '건';
      html += '<button type="button" role="gridcell" class="' + cls + '" data-date="' + key + '"' +
        ' aria-selected="' + (key === calState.selected ? 'true' : 'false') + '"' +
        (out ? ' tabindex="-1" aria-disabled="true"' : '') +
        ' aria-label="' + esc(label) + '">' +
        '<span class="c-num">' + d.getDate() + '</span>' +
        (chips ? '<span class="c-chips">' + chips + '</span>' : '') + '</button>';
    }
    grid.innerHTML = html;
  }

  function renderCalDetail() {
    var el = $('#calDetail');
    if (!el) return;
    if (calState.loading && !calState.items.length) {
      el.innerHTML = '<div class="c-empty">노션에서 일정을 불러오는 중…</div>';
      return;
    }
    if (calState.error && !calState.items.length) {
      el.innerHTML = '<div class="c-empty c-err"><b>노션 일정을 불러오지 못했습니다</b><span>' + esc(calState.error) + '</span>' +
        '<button type="button" class="c-btn" data-act="retry">다시 시도</button></div>';
      return;
    }
    var key = calState.selected || calTodayKey();
    var parts = key.split('-');
    var d = new Date(+parts[0], +parts[1] - 1, +parts[2]);
    var list = calItemsOn(key);
    var t = calTally(list);
    var isToday = key === calTodayKey();
    var h = '<div class="c-detail-head">' +
      '<h3>' + (d.getMonth() + 1) + '월 ' + d.getDate() + '일 (' + CAL_DOW[d.getDay()] + ')' +
      (isToday ? '<span class="c-today-badge">오늘</span>' : '') + '</h3>' +
      '<p class="c-sum">' + (t.total
        ? '업로드 <b>' + t.total + '</b>건 · 공개 <b>' + t.done + '</b>' +
          (t.scheduled ? ' · 예약 <b>' + t.scheduled + '</b>' : '') +
          (t.missing ? ' · <b class="miss">미제작 ' + t.missing + '</b>' : '') +
          (t.warn ? ' · <b class="warn">보완 ' + t.warn + '</b>' : '')
        : '등록된 업로드가 없습니다') + '</p></div>';
    if (!list.length) {
      h += '<div class="c-empty">이 날짜에 잡힌 업로드가 없습니다.<br><span>노션 캘린더에 일정을 넣으면 여기에 바로 나타납니다.</span></div>' +
        (isToday ? '' : '<button type="button" class="c-btn block" data-act="today">오늘로 돌아가기</button>');
    } else {
      h += '<ol class="c-tl">' + list.map(function (it) {
        var st = CAL_STATUS[it.status] || CAL_STATUS.unknown;
        var ch = CAL_CH[it.channel] || CAL_CH.etc;
        var url = it.url || '';
        return '<li class="c-tl-item" data-s="' + esc(it.status) + '">' +
          '<div class="c-time">' + esc(it.time || '—') + '</div>' +
          '<article class="c-card" data-s="' + esc(it.status) + '">' +
            '<div class="c-card-top">' +
              '<span class="c-badge ch" data-ch="' + esc(it.channel) + '">' + flagHTML(ch.flag) + ' ' + esc(ch.name) + '</span>' +
              (it.episode ? '<span class="c-badge code">' + esc(it.episode) + '</span>' : '') +
              '<span class="c-badge st" data-s="' + esc(it.status) + '">' + st.icon + ' ' + esc(st.label) + '</span>' +
            '</div>' +
            '<p class="c-title">' + esc(it.title || '—') + '</p>' +
            '<div class="c-card-foot">' +
              (url
                ? '<a class="c-yt" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">YouTube에서 열기 ↗</a>'
                : '<span class="c-yt off">영상 링크 없음</span>') +
              (it.note ? '<span class="c-note">' + esc(it.note) + '</span>' : '') +
            '</div>' +
          '</article></li>';
      }).join('') + '</ol>';
    }
    el.innerHTML = h;
  }

  function bindCalendar() {
    var filter = $('#calFilter');
    if (filter) {
      filter.addEventListener('click', function (e) {
        var b = e.target.closest('button[data-f]');
        if (!b) return;
        calState.filter = b.getAttribute('data-f');
        $$('#calFilter button').forEach(function (x) {
          x.setAttribute('aria-pressed', x === b ? 'true' : 'false');
        });
        renderCalendar();
      });
    }
    var prev = $('#calPrev');
    if (prev) prev.addEventListener('click', function () {
      calState.month = calShiftMonth(calState.month || calMonthOf(calState.selected), -1);
      renderCalendar();
    });
    var next = $('#calNext');
    if (next) next.addEventListener('click', function () {
      calState.month = calShiftMonth(calState.month || calMonthOf(calState.selected), 1);
      renderCalendar();
    });
    var today = $('#calToday');
    if (today) today.addEventListener('click', function () {
      calState.selected = calTodayKey();
      calState.month = calMonthOf(calState.selected);
      renderCalendar();
      renderTop();
    });
    var grid = $('#calGrid');
    if (grid) {
      grid.addEventListener('click', function (e) {
        var cell = e.target.closest('[data-date]');
        if (!cell || cell.classList.contains('out')) return;
        calState.selected = cell.getAttribute('data-date');
        calState.month = calMonthOf(calState.selected);
        renderCalendar();
        renderTop();
      });
    }
    var detail = $('#calDetail');
    if (detail) {
      detail.addEventListener('click', function (e) {
        if (e.target.closest('[data-act="retry"]')) { calFetch(true); return; }
        if (e.target.closest('[data-act="today"]')) {
          calState.selected = calTodayKey();
          calState.month = calMonthOf(calState.selected);
          renderCalendar();
        }
      });
    }
    var refresh = $('#calRefresh');
    if (refresh) refresh.addEventListener('click', function () { calFetch(true); });
  }

  /* ── 📺 유튜브-대시보드 채널방 (YouTube Data·Analytics · Edge Function이 직접 읽는다) ── */
  var YT_SLUG = 'youtube-dashboard';
  /* 채널 이름표 — 2026-12-05 ショッと見て → 엑스의 고백(@xgoback), 12-06부터 한국어 현실 고백 채널 */
  var YT_CH_LABEL = { kr: '별별해외이슈', jp: '엑스의 고백', sk: '숏까뜨', gt: '방구석테레비', c404: '케이스 404' };
  var YT_CH_ORIG = {};   /* 2026-12-05 이름 변경 이후 옛 이름 툴팁은 두지 않는다 */
  var YT_FALLBACK = {
    kr: { flag: '<img src="https://flagcdn.com/w20/kr.png" alt="KR" class="flag-img">', name: '별별해외이슈' },
    jp: { flag: '🗣', name: '엑스의 고백' },
    sk: { flag: '🎬', name: '숏까뜨' },
    gt: { flag: '📺', name: '방구석테레비' },
    c404: { flag: '🕵️', name: '케이스 404' }
  };
  var ytState = {
    data: null, fetchedAt: 0, lastAttempt: 0, error: null, snapAt: 0,
    loading: false, started: false, inFlight: false, filter: 'all', theme: 'light',
    /* v3.2.0 — 채널 분석 탭 안 하위 화면: status(우리 채널 현황) | dash | cmp */
    sub: 'status'
  };
  var YT_THEME_KEY = 'pickle.ytTheme';

  /* 화면 밝기: 기본 밝은 화면, 고른 값은 이 기기에 기억된다 */
  function ytLoadTheme() {
    var t = 'light';
    try { t = localStorage.getItem(YT_THEME_KEY) || 'light'; } catch (e) { /* 사생활 보호 모드 */ }
    ytState.theme = t === 'dark' ? 'dark' : 'light';
  }
  function ytApplyTheme() {
    var dark = ytState.theme === 'dark';
    document.body.classList.toggle('yt-dark', dark);
    var btn = $('#ytTheme');
    if (btn) {
      btn.setAttribute('aria-pressed', dark ? 'true' : 'false');
      btn.setAttribute('aria-label', dark ? '밝은 화면으로 바꾸기' : '어두운 화면으로 바꾸기');
      btn.title = dark ? '밝은 화면으로 바꾸기' : '어두운 화면으로 바꾸기';
    }
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta && isYoutubeRoom()) meta.setAttribute('content', dark ? '#0B1120' : '#F1F5F9');
  }
  function ytToggleTheme() {
    ytState.theme = ytState.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem(YT_THEME_KEY, ytState.theme); } catch (e) { /* ignore */ }
    ytApplyTheme();
  }

  function isYoutubeRoom() {
    var r = currentRoom();
    return !!(r && r.slug === YT_SLUG);
  }
  function ytNum(n) {
    if (n == null || n === '' || isNaN(Number(n))) return '—';
    return Number(n).toLocaleString('ko-KR');
  }
  function ytParse(iso) { return iso ? (Date.parse(iso) || 0) : 0; }
  function ytChannels() {
    var list = ((ytState.data && ytState.data.channels) || []).slice();
    /* 함수가 아직 모르는 채널(새로 만든 채널)도 이름·링크는 보이게 — 숫자는 '연결 전'으로 둔다 */
    var have = {};
    list.forEach(function (c) { have[c.key] = true; });
    Object.keys(YT_FALLBACK).forEach(function (k) {
      if (have[k]) return;
      list.push({
        key: k, label: YT_FALLBACK[k].name, flag: YT_FALLBACK[k].flag, pending: true,
        url: k === 'sk' ? 'https://www.youtube.com/@숏까뜨' : (k === 'jp' ? 'https://www.youtube.com/@xgoback' : (k === 'gt' ? 'https://www.youtube.com/@room_TV21' : (k === 'c404' ? 'https://www.youtube.com/@case404kr' : 'https://www.youtube.com/@별별해외이슈'))),
        stats: null, videos: [], avgViews: 0, hotCount: 0, comments: {}, analytics: {}
      });
    });
    return list.filter(function (c) { return ytState.filter === 'all' || c.key === ytState.filter; });
  }
  function ytMetaOf(key) { return YT_FALLBACK[key] || { flag: '📺', name: key }; }
  /** 채널 이름표 — 함수가 보낸 label(일본어 등)보다 화면용 한글 이름을 먼저 쓴다 */
  function ytName(ch) {
    var k = ch && ch.key;
    return YT_CH_LABEL[k] || (ch && ch.label) || ytMetaOf(k).name;
  }
  /** '11/27 18:30' — 예약 시각처럼 먼 미래도 보이게 */
  function ytWhen(iso) {
    var ts = ytParse(iso);
    if (!ts) return '—';
    var d = new Date(ts);
    return (d.getMonth() + 1) + '/' + d.getDate() + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }
  function ytClock(ts) {
    if (!ts) return '—';
    var d = new Date(ts);
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  async function ytFetch(force, quiet) {
    var url = CFG.youtubeFunctionUrl || '';
    if (!url) { ytState.error = '유튜브 함수 주소가 설정되지 않았습니다.'; renderYoutube(); return; }
    if (ytState.inFlight) return;
    ytState.inFlight = true;
    ytState.loading = true;
    ytState.lastAttempt = Date.now();
    renderYoutube();
    renderTop();
    try {
      var res = await fetch(url + (force ? '?refresh=1' : ''), {
        headers: functionHeaders(),
        cache: 'no-store'
      });
      var data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      data = ytDropLegacyChannels(data);
      if (!res.ok || !data || data.ok === false) {
        var msg = (data && (data.message || (data.warnings && data.warnings[0]))) || ('HTTP ' + res.status);
        if (data && data.channels && data.channels.length) {
          ytMergeSnap(data);
          ytSnapSave(data);
          ytState.data = data;   // 일부 채널만 실패해도 보여줄 수 있는 건 보여준다
          ytState.snapAt = data.snapAt || 0;
          ytState.error = msg;
          ytState.fetchedAt = data.fetchedAt ? (Date.parse(data.fetchedAt) || Date.now()) : Date.now();
          if (force && !quiet) toast('일부 채널을 읽지 못했습니다: ' + msg);
          return;
        }
        throw new Error(msg);
      }
      ytMergeSnap(data);
      ytSnapSave(data);
      ytState.data = data;
      ytState.snapAt = data.snapAt || 0;
      ytState.fetchedAt = data.fetchedAt ? (Date.parse(data.fetchedAt) || Date.now()) : Date.now();
      ytState.error = null;
      if (force && !quiet) {
        var sm = data.summary || {};
        toast('유튜브 통계를 새로 읽었습니다 · 구독 ' + ytNum(sm.subscribers) + ' · 미응답 댓글 ' + (sm.unanswered || 0) + '건');
      }
    } catch (err) {
      var saved = ytSnapLoad();
      if (saved) {
        ytState.data = saved.data;
        ytState.snapAt = saved.at;
        ytState.fetchedAt = saved.at;
      }
      ytState.error = (err && err.message) || String(err);
      if (force && !quiet) toast('유튜브 통계를 불러오지 못했습니다: ' + ytState.error + (saved ? ' · 저장본으로 보여 줍니다' : ''));
    } finally {
      ytState.inFlight = false;
      ytState.loading = false;
      ytState.started = true;
      renderYoutube();
      renderTop();
      renderDrawer();
    }
  }

  function ytPad2(n) { return n < 10 ? '0' + n : '' + n; }
  function ytDayKey(d) { return d.getFullYear() + '-' + ytPad2(d.getMonth() + 1) + '-' + ytPad2(d.getDate()); }
  function ytMMDD(iso) {
    var p = String(iso || '').split('-');
    return p.length === 3 ? Number(p[1]) + '/' + Number(p[2]) : String(iso || '');
  }
  /* 좁은 화면용 짧은 숫자 — 12,752 → 1.3만 · 1,234 → 그대로(콤마) */
  function ytShortNum(v) {
    var n = Number(v) || 0;
    if (n >= 100000000) return (Math.round(n / 1000000) / 100) + '억';
    if (n >= 10000) {
      var man = Math.round(n / 1000) / 10;
      return (man % 1 === 0 ? String(Math.round(man)) : man.toFixed(1)) + '만';
    }
    return n.toLocaleString('ko-KR');
  }

  /* 최근 7일 일별 조회수 — 날짜 막대 7개 모두 위에 숫자(0 포함) + 요일 숫자 */
  function ytChartHTML(days) {
    var list = (days || []).slice(-7);
    if (!list.length) return '';
    var max = 0, peak = null, todayKey = ytDayKey(new Date());
    list.forEach(function (d) {
      var v = Number(d.views) || 0;
      if (!peak || v > max) { max = v; peak = d; }
    });
    if (max <= 0) max = 1;
    var BAR_PX = 76;            /* 막대가 설 수 있는 높이 — 위에 숫자 한 줄 자리를 비워 둔다 */
    var cols = list.map(function (d) {
      var v = Number(d.views) || 0;
      var h = v > 0 ? Math.max(10, Math.round((v / max) * BAR_PX)) : 8;
      var isPeak = !!peak && v > 0 && v === (Number(peak.views) || 0);
      var parts = String(d.date || '').split('-');
      var dayNum = parts.length === 3 ? Number(parts[2]) : '';
      var full = ytNum(v), short = ytShortNum(v);
      return '<div class="y-bar-col' + (isPeak ? ' peak' : '') + '">' +
        '<div class="y-bar-wrap" title="' + esc(d.date) + ' · ' + full + '회">' +
          '<span class="y-val">' +
            '<span class="y-val-full">' + full + '</span>' +
            '<span class="y-val-comp">' + esc(short) + '</span>' +
          '</span>' +
          '<span class="y-bar' + (v > 0 ? '' : ' zero') + '" style="height:' + h + 'px"></span>' +
        '</div>' +
        '<span class="y-day' + (d.date === todayKey ? ' today' : '') + '">' + dayNum + '</span>' +
      '</div>';
    }).join('');
    var first = list[0];
    var month = String(first.date || '').split('-')[1];
    return '<div class="y-chart">' + cols + '</div>' +
      '<div class="y-chart-cap"><span>최근 7일 추이' + (month ? ' (' + Number(month) + '월)' : '') + '</span>' +
        '<span>' + (peak ? '최고 ' + ytMMDD(peak.date) + ' · ' + ytNum(peak.views) + '회' : '데이터 없음') + '</span></div>';
  }

  function ytCardHTML(ch) {
    var st = ch.stats || {};
    var an = ch.analytics || {};
    var cm = ch.comments || {};
    var meta = ytMetaOf(ch.key);
    var chips = '';
    if (ch.error) {
      chips += '<span class="y-chip err">⚠ 읽기 실패</span>';
    } else {
      if (cm.unanswered) chips += '<span class="y-chip wait">💬 미응답 ' + cm.unanswered + '</span>';
      if (ch.hotCount) chips += '<span class="y-chip hot">🔥 급상승 ' + ch.hotCount + '</span>';
      if (cm.error) chips += '<span class="y-chip err">댓글 ' + esc(cm.error.slice(0, 12)) + '</span>';
    }
    var change = '';
    if (an.ok && an.changePct != null) {
      change = ' <em class="' + (an.changePct >= 0 ? 'up' : 'down') + '">' +
        (an.changePct >= 0 ? '▲' : '▼') + Math.abs(an.changePct) + '%</em>';
    }
    var body = ch.pending
      ? '<div class="y-empty"><b>통계 연결 전</b><span>채널은 등록됐고, 통계 연동이 끝나면 숫자가 채워집니다.</span></div>'
      : ch.error
      ? '<div class="y-empty err"><b>채널을 읽지 못했습니다</b><span>' + esc(ytErrText(ch.error)) + '</span></div>'
      : '<div class="y-stats">' +
          '<div class="y-stat"><b>' + ytNum(st.subscribers) + '</b><span>구독자</span></div>' +
          '<div class="y-stat"><b>' + (an.ok ? ytNum(an.views7d) : '—') + '</b><span>최근 7일 조회수' + change + '</span></div>' +
        '</div>' +
        (an.ok ? ytChartHTML(an.days) : '') +
        '<p class="y-totals">총 조회수 <b>' + ytNum(st.views) + '</b> · 영상 <b>' + ytNum(st.videos) + '</b>개' +
          (ch.avgViews != null ? ' · 영상당 평균 <b>' + ytNum(ch.avgViews) + '</b>회' : '') + '</p>';

    /* 카드 안에 AI 버튼을 넣으면 링크(a) 안에 버튼이 들어가므로, 카드와 버튼을 형제로 둔다 */
    var acts = '<div class="y-card-acts">' +
      '<button type="button" class="y-aibtn small" data-ytai="analyze" data-scope="' + esc(ch.key || '') + '"' +
        (ch.pending || ch.error ? ' disabled' : '') + '>🤖 AI 분석</button>' +
    '</div>';

    return '<div class="y-cardwrap">' +
      '<a class="y-card" data-ch="' + esc(ch.key || '') + '" href="' + esc(ch.url || '#') + '" target="_blank" rel="noopener noreferrer">' +
        '<div class="y-card-top"><span class="y-badge" title="' + esc(YT_CH_ORIG[ch.key] || ytName(ch)) + '">' +
          '<span class="y-flag">' + flagHTML(ch.flag || meta.flag) + '</span>' + esc(ytName(ch)) + '</span></div>' +
        body +
        (ch.publicOnly ? '<p class="y-hint">최근 7일 분석은 이 채널의 유튜브 승인이 끝나면 채워집니다.</p>' : '') +
        (chips ? '<div class="y-card-badges">' + chips + '</div>' : '') +
      '</a>' +
      acts +
    '</div>';
  }

  function renderYtChannels() {
    var el = $('#ytChannels');
    if (!el) return;
    if (!ytState.data) {
      el.innerHTML = '<div class="y-skel"><i></i></div><div class="y-skel"><i></i></div>';
      el.classList.remove('single');
      return;
    }
    var list = ytChannels();
    el.classList.toggle('single', list.length === 1);
    if (!list.length) {
      el.classList.remove('single');
      el.innerHTML = '<div class="y-empty"><b>채널 정보가 없습니다</b><span>새로고침을 눌러 다시 읽어 보세요.</span></div>';
      return;
    }
    el.innerHTML = list.map(ytCardHTML).join('');
  }

  /* 유튜브 API 오류 문구를 화면용으로 — quota 는 리셋 시각을 알려 준다 */
  function ytErrText(raw) {
    var t = String(raw || '').replace(/<[^>]*>/g, '').replace(/\s+/g, ' ').trim();
    if (/quotaExceeded|exceeded your/i.test(t)) return '오늘 YouTube API 쿼터가 소진됐습니다 · 17:00(KST) 이후 자동으로 복구됩니다.';
    return t;
  }

  function ytCleanTitle(t) {
    return String(t || '').replace(/\s*[|｜]\s*(별별해외이슈|ショッと見て|엑스의 고백|쇼츠 좀 봐|숏까뜨|방구석테레비|그때시네|케이스 404|CASE 404)\s*$/, '').trim() || String(t || '');
  }

  function ytVideoRowHTML(ch, v) {
    var meta = ytMetaOf(ch.key);
    var key = esc(ch.key || '');
    var isShort = !!v.isShort;
    var tags = '<span class="y-pill" data-ch="' + key + '">' + flagHTML(ch.flag || meta.flag) + ' ' + esc(ytName(ch)) + '</span>';
    if (v.hot) tags += '<span class="y-pill hot">🔥 급상승' + (v.vsAvg ? ' ' + v.vsAvg + '배' : '') + '</span>';
    if (v.privacy && v.privacy !== 'public') {
      var pcls = v.privacy === 'scheduled' ? 'scheduled' : v.privacy;
      tags += '<span class="y-pill ' + esc(pcls) + '">' + esc(v.privacyIcon || '') + ' ' + esc(v.privacyLabel || '') + '</span>';
    }
    var when = v.privacy === 'scheduled' && v.scheduleAt
      ? '게시 ' + ytWhen(v.scheduleAt)
      : relTime(ytParse(v.publishedAt));
    var dur = '';
    if (v.durationSeconds) {
      var s = v.durationSeconds;
      dur = Math.floor(s / 60) + ':' + pad2(s % 60);
    }
    var views = Number(v.views) || 0;
    var stat = '조회 <b>' + ytNum(v.views) + '</b> · 좋아요 <b>' + ytNum(v.likes) + '</b> · 댓글 <b>' + ytNum(v.comments) + '</b>';
    if (views === 0) stat += ' · 집계 대기 중';
    return '<a class="y-vrow' + (v.hot ? ' hot' : '') + '" href="' + esc(v.url) + '" target="_blank" rel="noopener noreferrer">' +
      '<span class="y-thumb' + (isShort ? '' : ' wide') + '">' +
        '<img src="' + esc(v.thumbnail) + '" alt="" loading="lazy" referrerpolicy="no-referrer">' +
        (dur ? '<span class="y-dur">' + dur + '</span>' : '') +
      '</span>' +
      '<span class="y-vbody">' +
        '<span class="y-vrow-line">' +
          '<span class="y-vtitle">' + esc(ytCleanTitle(v.title) || '—') + '</span>' +
          '<span class="y-when">' + esc(when) + '</span>' +
        '</span>' +
        '<span class="y-vtags">' + tags + '</span>' +
        '<span class="y-vstat">' + stat + '</span>' +
      '</span>' +
    '</a>';
  }

  function renderYtVideos() {
    var el = $('#ytVideos');
    var sub = $('#ytVideoSub');
    if (!el) return;
    if (!ytState.data) {
      el.innerHTML = '<div class="y-skel"><i></i><i></i><i></i></div>';
      if (sub) sub.textContent = '';
      return;
    }
    var rows = [];
    ytChannels().forEach(function (ch) {
      (ch.videos || []).forEach(function (v) { rows.push({ ch: ch, v: v }); });
    });
    rows.sort(function (a, b) {
      if (!!a.v.hot !== !!b.v.hot) return a.v.hot ? -1 : 1;   // 🔥 급상승을 먼저
      if (a.v.hot) return (b.v.vsAvg || 0) - (a.v.vsAvg || 0);  // 급상승 안에서는 평균 대비 높은 순
      return ytParse(b.v.publishedAt) - ytParse(a.v.publishedAt);
    });
    var narrow = ytIsNarrow();
    var limit = narrow ? 6 : (ytState.filter === 'all' ? 12 : 20);
    var shown = rows.slice(0, limit);
    if (sub) {
      var hotN = shown.filter(function (r) { return r.v.hot; }).length;
      sub.textContent = (hotN ? '🔥 ' + hotN + ' · ' : '') + shown.length + '개/' + rows.length + '개';
    }
    if (!shown.length) {
      el.innerHTML = '<div class="y-empty"><b>최근 영상이 없습니다</b><span>업로드 목록을 읽지 못했거나 아직 영상이 없습니다.</span></div>';
      return;
    }
    el.innerHTML = shown.map(function (r) { return ytVideoRowHTML(r.ch, r.v); }).join('');
  }

  /* ── 💬 미응답 댓글 → AI 답글 초안 · 원클릭 답글 ──────────────
     · 초안: Edge Function(run-ai-meeting · action:'comment_reply_draft')이 무료 AI로 쓴다.
       아직 배포 전이거나 실패하면 채널 언어에 맞는 기본 문구를 채워 준다.
     · 등록: get-youtube-dashboard(action:'reply')가 그 채널의 OAuth 토큰으로
       comments.insert(parentId)를 대신 호출한다 — 채널 주인 계정 명의의 공개 답글이므로
       사용자가 '✅ 답글 달기'를 누를 때만 나간다. */
  var ytReplyStore = {};
  var YT_REPLY_TIMEOUT_MS = 40000;
  function ytReplyOf(cid) {
    if (!ytReplyStore[cid]) {
      ytReplyStore[cid] = { open: false, loading: false, text: '', error: '', sending: false, sent: false, sentUrl: '', provider: '' };
    }
    return ytReplyStore[cid];
  }
  function ytCommentById(cid) {
    var found = null;
    ((ytState.data && ytState.data.channels) || []).forEach(function (ch) {
      ((ch.comments && ch.comments.items) || []).forEach(function (c) {
        if (!found && c.commentId === cid) found = { ch: ch, c: c };
      });
    });
    return found;
  }
  function ytReplyFallback(chKey, c) {
    var name = String((c && c.author) || '').replace(/\s+/g, ' ').trim().slice(0, 30);
    if (chKey === 'jp') return (name ? name + 'さん、' : '') + 'コメントありがとうございます！次回の動画もお楽しみに🙏';
    return (name ? name + '님, ' : '') + '댓글 남겨 주셔서 감사합니다! 다음 영상도 기대해 주세요 🙏';
  }
  function ytReplyFocus(cid) {
    setTimeout(function () {
      var ta = document.querySelector('[data-ytreply-text="' + cid + '"]');
      if (!ta) return;
      try { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); } catch (e) { /* ignore */ }
    }, 30);
  }
  async function ytReplyDraft(chKey, cid) {
    var rep = ytReplyOf(cid);
    var row = ytCommentById(cid);
    if (!row) { toast('댓글을 찾지 못했습니다. 새로고침 뒤 다시 시도해 주세요.'); return; }
    if (rep.loading) return;
    var url = CFG.aiMeetingFunctionUrl;
    if (!url) { toast('AI 함수 주소가 설정되지 않았습니다.'); return; }
    rep.loading = true;
    rep.error = '';
    renderYoutube();
    try {
      var res = await fetch(url, {
        method: 'POST',
        headers: functionHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          action: 'comment_reply_draft',
          channel: chKey,
          comment: {
            author: row.c.author,
            text: row.c.text,
            videoTitle: row.c.videoTitle || '',
            publishedAt: row.c.publishedAt || '',
            likes: row.c.likes || 0
          }
        }),
        cache: 'no-store'
      });
      var data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!res.ok || !data || data.ok === false) {
        throw new Error((data && (data.message || data.error)) || ('HTTP ' + res.status));
      }
      var draft = String(data.draft || '').trim();
      if (!draft) throw new Error('빈 초안');
      rep.text = draft;
      rep.provider = '✨ ' + (data.providerLabel || data.provider || '무료 AI') +
        (data.elapsedMs ? ' · ' + (Math.round(data.elapsedMs / 100) / 10) + '초' : '');
      rep.open = true;
    } catch (err) {
      rep.text = ytReplyFallback(chKey, row.c);
      rep.open = true;
      rep.error = 'AI 초안을 받지 못해 기본 문구를 채웠습니다 — ' + ((err && err.message) || '오류');
    } finally {
      rep.loading = false;
      renderYoutube();
      ytReplyFocus(cid);
    }
  }
  async function ytReplySend(chKey, cid) {
    var rep = ytReplyOf(cid);
    var text = String(rep.text || '').trim();
    if (!text) { toast('답글 내용을 먼저 써 주세요.'); return; }
    if (rep.sending || rep.sent) return;
    var url = CFG.youtubeFunctionUrl;
    if (!url) { toast('유튜브 함수 주소가 설정되지 않았습니다.'); return; }
    rep.sending = true;
    rep.error = '';
    renderYoutube();
    var target = ytCommentById(cid);
    try {
      var res = await fetch(url, {
        method: 'POST',
        headers: functionHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ action: 'reply', channel: chKey, commentId: cid, text: text, videoId: (target && target.c && target.c.videoId) || '' }),
        cache: 'no-store'
      });
      var data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!res.ok || !data || data.ok === false) {
        throw new Error((data && (data.message || data.error)) || ('HTTP ' + res.status));
      }
      rep.sent = true;
      rep.open = false;
      rep.sentUrl = data.url || '';
      var row = ytCommentById(cid);      if (row && row.c) row.c.replied = true;
      var chData = ytChannelByKey(chKey);
      if (chData && chData.comments) {
        /* 목록에서 지우지 않고 '✅ 답글 등록' 표시만 단다 — 다음 새로고침이 서버 값으로 정리한다 */
        chData.comments.unanswered = Math.max(0, (Number(chData.comments.unanswered) || 0) - 1);
      }
      toast('✅ ' + ytName(chData || { key: chKey }) + ' 채널 계정으로 답글을 달았습니다');
    } catch (err) {
      rep.error = '답글을 등록하지 못했습니다 — ' + ((err && err.message) || '오류') + ' · 초안을 복사해 유튜브에서 붙여넣어 주세요.';
      toast('답글 등록 실패 — 초안 복사 뒤 유튜브에서 붙여넣어 주세요.');
    } finally {
      rep.sending = false;
      renderYoutube();
    }
  }

  function ytCommentRowHTML(ch, c) {
    var meta = ytMetaOf(ch.key);
    var fresh = (Date.now() - ytParse(c.publishedAt)) < 24 * HOUR;
    var rep = ytReplyOf(c.commentId);
    var done = !!rep.sent || !!c.replied;
    var ctl = done
      ? '<p class="y-creply-done">✅ 답글을 등록했습니다' +
          (rep.sentUrl ? ' · <a href="' + esc(rep.sentUrl) + '" target="_blank" rel="noopener">유튜브에서 보기</a>' : '') + '</p>'
      : (rep.open
        ? '<div class="y-creply-edit">' +
            '<textarea class="y-creply-ta" rows="3" data-ytreply-text="' + esc(c.commentId) + '"' +
              ' aria-label="' + esc((c.author || '익명') + ' 님에게 달 답글') + '" placeholder="답글 내용을 다듬어 보세요">' + esc(rep.text) + '</textarea>' +
            '<div class="y-creply-bar">' +
              '<button type="button" class="y-aibtn primary small" data-ytreply="send" data-cid="' + esc(c.commentId) + '" data-ch="' + esc(ch.key || '') + '"' + (rep.sending ? ' disabled' : '') + '>' +
                (rep.sending ? '⏳ 등록 중…' : '✅ 답글 달기') + '</button>' +
              '<button type="button" class="y-aibtn small" data-ytreply="copy" data-cid="' + esc(c.commentId) + '">📋 초안 복사</button>' +
              '<a class="y-aibtn small ghost" href="' + esc(c.url) + '" target="_blank" rel="noopener" title="유튜브에서 직접 답글 달기">↗ 유튜브 댓글</a>' +
              '<button type="button" class="y-aibtn small ghost" data-ytreply="close" data-cid="' + esc(c.commentId) + '">접기</button>' +
            '</div>' +
            (rep.error ? '<p class="y-creply-err">' + esc(rep.error) + '</p>' : '') +
            (rep.provider ? '<p class="y-creply-meta">' + esc(rep.provider) + '</p>' : '') +
          '</div>'
        : '<div class="y-creply-bar">' +
            '<button type="button" class="y-aibtn primary small" data-ytreply="draft" data-cid="' + esc(c.commentId) + '" data-ch="' + esc(ch.key || '') + '"' + (rep.loading ? ' disabled' : '') + '>' +
              (rep.loading ? '✨ 초안 쓰는 중…' : '✨ AI 답글 초안') + '</button>' +
            '<button type="button" class="y-aibtn small ghost" data-ytreply="write" data-cid="' + esc(c.commentId) + '">✍️ 직접 쓰기</button>' +
          '</div>');
    return '<div class="y-crow-wrap' + (done ? ' done' : '') + '">' +
      '<a class="y-crow' + (fresh ? ' fresh' : '') + '" href="' + esc(c.url) + '" target="_blank" rel="noopener noreferrer"' +
        ' aria-label="' + esc((c.author || '익명') + ' 님의 댓글 (유튜브에서 열기 · 새 탭)') + '">' +
        '<span class="y-chead">' +
          '<span class="y-cauthor">' + esc(c.author || '익명') + '</span>' +
          (fresh ? '<span class="y-new">NEW</span>' : '') +
          '<span class="y-ago">' + esc(relTime(ytParse(c.publishedAt))) + '</span>' +
        '</span>' +
        '<span class="y-ctext">' + esc(c.text || '') + '</span>' +
        (c.videoTitle ? '<span class="y-cvid">🎬 ' + esc(ytCleanTitle(c.videoTitle)) + '</span>' : '') +
        '<span class="y-cfoot">' +
          '<span class="y-pill" data-ch="' + esc(ch.key || '') + '">' + flagHTML(ch.flag || meta.flag) + ' ' + esc(ytName(ch)) + '</span>' +
          '<span class="y-cfoot-r">' +
            (c.likes ? '<span class="y-clike">👍 ' + ytNum(c.likes) + '</span>' : '') +
            '<span class="y-reply">유튜브 ↗</span>' +
          '</span>' +
        '</span>' +
      '</a>' +
      '<div class="y-creply">' + ctl + '</div>' +
    '</div>';
  }

  function renderYtComments() {
    var el = $('#ytComments');
    var sub = $('#ytCommentSub');
    if (!el) return;
    if (!ytState.data) {
      el.innerHTML = '<div class="y-skel"><i></i><i></i></div>';
      if (sub) sub.textContent = '';
      return;
    }
    var rows = [];
    ytChannels().forEach(function (ch) {
      (ch.comments && ch.comments.items || []).forEach(function (c) { rows.push({ ch: ch, c: c }); });
    });
    rows.sort(function (a, b) { return ytParse(b.c.publishedAt) - ytParse(a.c.publishedAt); });
    var shown = rows.slice(0, 12);
    var cnt = $('#ytCommentCount');
    if (cnt) cnt.textContent = rows.length ? String(rows.length) : '';
    if (sub) sub.textContent = rows.length ? '최신순' : '';
    if (!shown.length) {
      var anyErr = ytChannels().some(function (c) { return c.comments && c.comments.error; });
      el.innerHTML = '<div class="y-empty">' +
        '<b>답글 없는 새 댓글이 없습니다</b>' +
        '<span>' + (anyErr ? '일부 채널의 댓글을 읽지 못했습니다.' : '최근 댓글 ' + (ytState.data ? ytChannels().reduce(function (n, c) { return n + ((c.comments && c.comments.scanned) || 0); }, 0) : 0) + '건을 확인했고, 모두 답글이 있습니다.') + '</span>' +
      '</div>';
      return;
    }
    el.innerHTML = shown.map(function (r) { return ytCommentRowHTML(r.ch, r.c); }).join('');
  }

  /* '마지막 새로고침 18:11 · 3분 전' — 시간이 흘러도 문구가 맞도록 따로 그린다 */
  function renderYtSyncLine() {
    var sync = $('#ytSynced');
    if (!sync) return;
    if (ytState.loading && !ytState.data) {
      sync.textContent = '유튜브에서 통계를 불러오는 중…';
      sync.removeAttribute('data-state');
    } else if (ytState.error && !ytState.data) {
      sync.textContent = '유튜브 읽기 실패 · ' + ytState.error;
      sync.setAttribute('data-state', 'error');
    } else if (ytState.data) {
      sync.removeAttribute('data-state');
      sync.innerHTML = '마지막 새로고침 <b>' + esc(ytClock(ytState.fetchedAt)) + '</b> · ' + esc(relTime(ytState.fetchedAt)) +
        (ytState.error ? ' · <span class="y-warn-ink">일부 채널 읽기 실패</span>' : '');
    } else {
      sync.textContent = '유튜브에서 통계를 불러오는 중…';
    }
  }

  /* ══════════════════════════════════════════════════════════════
     🆕 우리 채널 현황 (v3.2.0)
     · YS_CHANNELS 에 한 줄만 추가하면 새 채널 카드가 바로 붙는다
       (백엔드 get-youtube-dashboard 의 CHANNELS 에도 같은 키를 한 줄 추가하면 통계까지 채워짐)
     · YouTube 최신 5건(공개 영상만) + 노션 06 업로드 캘린더(미제작·자막/고정 배지)를 합쳐 보여준다.
     · ⏳ 예약 영상(비공개 예약 업로드·노션 06 예약 일정)은 넣지 않는다 (v3.12.55 · 2026-12-26 태희님 지시).
     · 채널마다 최신순/인기순 정렬 버튼을 둔다 (v3.12.57 · 2026-12-26 태희님 지시).
     · 인기순은 최근 20건이 아니라 전체 영상 조회수순이다 (v3.12.58 · 태희님 재확인).
       백엔드 topVideos(업로드 재생목록 전체 스캔 상위)를 쓰고, 아직 없으면
       태블릿 실측 분석 스냅샷(채널당 최대 60편·매일 수집)과 최근 목록을 합쳐 정렬한다.
     · 쿼터 소진·읽기 실패 때는 기기에 저장한 마지막 자료(localStorage)로 그린다.
     ══════════════════════════════════════════════════════════════ */
  var YS_CHANNELS = [
    { key: 'kr', name: '별별해외이슈', flag: '🇰🇷', channelId: 'UCA0fpRtikPT2CsjmiRgJwOQ', keyword: '별별해외이슈', target: 3 },
    { key: 'jp', name: '엑스의 고백', flag: '🗣', channelId: 'UCQTPE4JD2ER8pSS034VWO-Q', keyword: '엑스의 고백', target: 3 },
    { key: 'sk', name: '숏까뜨', flag: '🎬', channelId: 'UCfxVHXwRxYGGInnytvCb2FA', keyword: '숏까뜨', target: 3 },
    /* 4번째 채널 — 그때시네에서 이름을 바꾼 방구석테레비(@room_TV21).
       전용 토큰 YT_REFRESH_TOKEN_GT 를 Secrets 에 넣어 실측 통계가 채워진다(2026-12-05). */
    { key: 'gt', name: '방구석테레비', flag: '📺', channelId: 'UCWcC6Acggc8xgf17RqcVEHQ', keyword: '방구석테레비', target: 1 },
    /* 5번째 채널 — 2026-12-20 개설한 미스터리·미제사건 실화 다큐 롱폼(@case404kr).
       전용 토큰 YT_REFRESH_TOKEN_CASE404 이전에는 공개 데이터만 읽고, EP01 bAfdaoCxr9c 첫 업로드. */
    { key: 'c404', name: '케이스 404', flag: '🕵️', channelId: 'UCIFWbYmOG1zy--elh5_kAcA', keyword: '케이스 404', target: 1 }
  ];
  var YT_SNAP_KEY = 'pickle.ytSnap.v3';
  var ysSortByCh = {}; /* 채널별 정렬: 'latest'(최신순) | 'popular'(인기순=조회수순) */

  function ytSnapSave(data) {
    try { localStorage.setItem(YT_SNAP_KEY, JSON.stringify({ at: Date.now(), data: data })); } catch (e) { /* 사생활 보호 모드 */ }
  }
  /* 2026-12-20 — 삭제된 리센뉴스(rs) 채널이 예전 저장본·응답에 남아 있으면 버린다 */
  function ytDropLegacyChannels(data) {
    if (data && Array.isArray(data.channels)) {
      data.channels = data.channels.filter(function (c) { return c && c.key !== 'rs'; });
    }
    return data;
  }
  function ytSnapLoad() {
    try {
      var s = JSON.parse(localStorage.getItem(YT_SNAP_KEY) || 'null');
      if (s && s.data && s.data.channels && s.data.channels.length) {
        ytDropLegacyChannels(s.data);
        if (s.data.channels.length) return s;
      }
    } catch (e) { /* ignore */ }
    return null;
  }
  /* 이번 응답에서 비어 버린 채널(쿼터·일시 오류)은 기기에 저장한 마지막 영상으로 메운다 */
  function ytMergeSnap(data) {
    var snap = ytSnapLoad();
    if (!snap || !data || !data.channels) return false;
    var used = false;
    data.channels.forEach(function (ch) {
      if (ch.videos && ch.videos.length) return;
      var old = (snap.data.channels || []).filter(function (c) { return c.key === ch.key; })[0];
      if (old && old.videos && old.videos.length) {
        ch.videos = old.videos;
        if (!(ch.topVideos && ch.topVideos.length) && old.topVideos) ch.topVideos = old.topVideos;
        ch.videosFromCache = snap.at;
        used = true;
      }
    });
    if (used) data.snapAt = snap.at;
    return used;
  }

  function ysChData(key) {
    var list = (ytState.data && ytState.data.channels) || [];
    return list.filter(function (c) { return c.key === key; })[0] || null;
  }
  function ysCalItems(key) {
    return (calState.items || []).filter(function (i) { return i.channel === key; });
  }
  function ysVideoIdOf(it) {
    if (!it) return '';
    var u = String(it.url || '');
    var m = u.match(/(?:shorts\/|youtu\.be\/|[?&]v=)([A-Za-z0-9_-]{11})/);
    if (m) return m[1];
    var n = String(it.note || '').match(/videoId\s+([A-Za-z0-9_-]{11})/);
    return n ? n[1] : '';
  }
  function ysNumFrom(s, re) {
    var m = String(s || '').match(re);
    return m ? Number(String(m[1]).replace(/,/g, '')) : null;
  }
  /* 노션 06 비고에 적힌 제작 실제값 — 자막·조회수·좋아요·댓글 (고정댓글은 비고 문구가 아니라 백엔드 실제 확인값 v.pinnedComment 로만 판정) */
  function ysNoteInfo(note) {
    var s = String(note || '');
    var noSub = /자막\s*미부착|자막\s*없음|자막\s*미등록/.test(s);
    return {
      sub: /자막/.test(s) && !noSub,
      noSub: noSub,
      views: ysNumFrom(s, /조회\s*([\d,]+)/) != null ? ysNumFrom(s, /조회\s*([\d,]+)/) : ysNumFrom(s, /([\d,]{2,})\s*회/),
      likes: ysNumFrom(s, /좋아요\s*([\d,]+)/),
      comments: ysNumFrom(s, /댓글\s*([\d,]+)/)
    };
  }
  function ysStamp(it) {
    if (!it) return 0;
    var t = it.time ? (it.date + 'T' + it.time + ':00+09:00') : (it.date + 'T00:00:00+09:00');
    return Date.parse(t) || 0;
  }

  /* 행 하나 — 유튜브 영상 + 그 영상의 노션 비고 */
  function ysRowHTML(ch, v, it) {
    var info = ysNoteInfo(it && it.note);
    var vid = v.videoId || ysVideoIdOf(it);
    var isSched = v.privacy === 'scheduled';
    var whenTs = ytParse(v.scheduleAt || v.publishedAt) || ysStamp(it);
    var whenTxt = isSched ? '예약 ' + ytWhen(v.scheduleAt || whenTs) : relTime(whenTs);
    var pillCls = isSched ? 'scheduled' : (v.privacy === 'public' ? 'public' : (v.privacy || 'private'));
    var views = Number(v.views) || 0;
    if (!views && info.views) views = info.views;
    var likes = Number(v.likes) || 0;
    if (!likes && info.likes) likes = info.likes;
    var cmts = Number(v.comments) || 0;
    if (!cmts && info.comments) cmts = info.comments;
    var url = v.url || (vid ? 'https://www.youtube.com/shorts/' + vid : '');
    var thumb = v.thumbnail || (vid ? 'https://i.ytimg.com/vi/' + vid + '/mqdefault.jpg' : '');
    var badges = '';
    if (info.sub) badges += '<span class="ys-badge on">자막</span>';
    if (info.noSub) badges += '<span class="ys-badge off">자막 없음</span>';
    if (v.pinnedComment === true) badges += '<span class="ys-badge on">📌 고정댓글</span>';
    var studio = vid ? 'https://studio.youtube.com/video/' + vid + '/edit' : '';
    var drive = 'https://drive.google.com/drive/search?q=' + encodeURIComponent((it && (it.episode || v.title)) || ch.keyword || ch.name);
    return '<li class="ys-row" data-priv="' + esc(pillCls) + '">' +
      '<span class="ys-thumb">' + (thumb ? '<img src="' + esc(thumb) + '" alt="" loading="lazy" referrerpolicy="no-referrer">' : '<i aria-hidden="true">🎬</i>') +
        (isSched ? '<span class="ys-thumb-tag">예약</span>' : '') + '</span>' +
      '<span class="ys-body">' +
        '<span class="ys-rl">' +
          (url ? '<a class="ys-rt" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(ytCleanTitle(v.title) || '—') + '</a>'
               : '<span class="ys-rt">' + esc(v.title || '—') + '</span>') +
          '<span class="ys-when">' + esc(whenTxt) + '</span>' +
        '</span>' +
        '<span class="ys-pills">' +
          '<span class="ys-pill ' + esc(pillCls) + '">' + (isSched ? '⏳ 예약' : (v.privacy === 'public' ? '공개' : esc(v.privacyLabel || '비공개'))) + '</span>' +
          badges +
        '</span>' +
        '<span class="ys-stats">조회 <b>' + ytNum(views) + '</b> · 👍 <b>' + ytNum(likes) + '</b> · 💬 <b>' + ytNum(cmts) + '</b></span>' +
      '</span>' +
      '<span class="ys-links">' +
        (studio ? '<a href="' + studio + '" target="_blank" rel="noopener noreferrer">스튜디오</a>' : '') +
        '<a href="' + esc(drive) + '" target="_blank" rel="noopener noreferrer">드라이브</a>' +
      '</span>' +
    '</li>';
  }

  /* 노션 06에는 있는데 유튜브 목록에 아직 없는 행 — 비공개 예약·미제작 */
  function ysCalRowHTML(ch, it) {
    var info = ysNoteInfo(it.note);
    var vid = ysVideoIdOf(it);
    var missing = it.status === 'missing';
    var whenTxt = (it.time ? it.time + ' · ' : '') + (missing ? '미제작' : '예약');
    var url = it.url || (vid ? 'https://www.youtube.com/shorts/' + vid : '');
    return '<li class="ys-row" data-priv="' + (missing ? 'missing' : 'scheduled') + '">' +
      '<span class="ys-thumb">' + (vid ? '<img src="https://i.ytimg.com/vi/' + vid + '/mqdefault.jpg" alt="" loading="lazy" referrerpolicy="no-referrer">' : '<i aria-hidden="true">' + (missing ? '⚠️' : '🎬') + '</i>') +
        '<span class="ys-thumb-tag">' + (missing ? '미제작' : '예약') + '</span></span>' +
      '<span class="ys-body">' +
        '<span class="ys-rl">' +
          (url ? '<a class="ys-rt" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(it.title || '(제목 미정)') + '</a>'
               : '<span class="ys-rt">' + esc(it.title || '(제목 미정)') + '</span>') +
          '<span class="ys-when">' + esc(whenTxt) + '</span>' +
        '</span>' +
        '<span class="ys-pills">' +
          '<span class="ys-pill ' + (missing ? 'missing' : 'scheduled') + '">' + (missing ? '⚠️ 미제작' : '⏳ 예약') + '</span>' +
          (info.sub ? '<span class="ys-badge on">자막</span>' : '') +
          (it.episode ? '<span class="ys-badge">' + esc(it.episode) + '</span>' : '') +
        '</span>' +
        '<span class="ys-stats">' + (info.views != null ? '조회 <b>' + ytNum(info.views) + '</b>' : (missing ? '원본 클립 없음' : '아직 집계 전')) + '</span>' +
      '</span>' +
      '<span class="ys-links">' +
        (vid ? '<a href="https://studio.youtube.com/video/' + vid + '/edit" target="_blank" rel="noopener noreferrer">스튜디오</a>' : '') +
        '<a href="https://drive.google.com/drive/search?q=' + encodeURIComponent(it.episode || it.title || ch.keyword) + '" target="_blank" rel="noopener noreferrer">드라이브</a>' +
      '</span>' +
    '</li>';
  }

  /* 🚫 예약 영상 숨김 (v3.12.55 · 2026-12-26 태희님 지시 "채널 현황에서 예약 영상이 나타나지 않게")
     · 유튜브 업로드 목록의 비공개 예약(privacy 'scheduled'·scheduleAt 있음)·비공개 영상은 뺀다.
     · 노션 06 의 '예약' 일정도 뺀다 — 채널 현황에는 공개(public)된 영상과 '미제작' 일정만 보여 준다. */
  function ysPublicOnly(v) {
    return !!v && (v.privacy || 'public') === 'public' && !v.scheduleAt;
  }
  function ysRows(ch, data) {
    var items = ysCalItems(ch.key);
    var byVid = {};
    items.forEach(function (it) { var id = ysVideoIdOf(it); if (id && !byVid[id]) byVid[id] = it; });
    var rows = [];
    var popular = ysSortByCh[ch.key] === 'popular';
    var vids = (data && data.videos) || [];
    if (popular) {
      /* 인기순 = 전체 영상 조회수순. ① 백엔드 topVideos(전체 스캔) ② 없으면 실측 스냅샷 합산 */
      if (data && data.topVideos && data.topVideos.length) {
        vids = data.topVideos;
      } else {
        var merged = {};
        vids.forEach(function (v) { if (v && v.videoId) merged[v.videoId] = v; });
        var snapVids = (typeof ytReal !== 'undefined' && ytReal && ytReal.data && ytReal.data.videos) || [];
        snapVids.forEach(function (v) {
          if (!v || v.channel !== ch.key || !v.videoId || merged[v.videoId]) return;
          if ((v.privacy || 'public') !== 'public') return;   /* 예약·비공개 제외 유지 */
          var secs = Number(v.durationSec) || 0;
          merged[v.videoId] = {
            videoId: v.videoId, title: v.title || '', publishedAt: v.publishedAt || null,
            privacy: 'public', scheduleAt: null,
            views: Number(v.views) || 0, likes: Number(v.likes) || 0, comments: Number(v.comments) || 0,
            thumbnail: 'https://i.ytimg.com/vi/' + v.videoId + '/mqdefault.jpg',
            url: (secs > 0 && secs <= 62) ? 'https://www.youtube.com/shorts/' + v.videoId
                                          : 'https://www.youtube.com/watch?v=' + v.videoId
          };
        });
        vids = Object.keys(merged).map(function (k) { return merged[k]; });
      }
    }
    var seen = {};
    vids.forEach(function (v) {
      if (!ysPublicOnly(v)) return;   /* ⏳ 예약 영상은 채널 현황에 넣지 않는다 */
      seen[v.videoId] = 1;
      var it = byVid[v.videoId];
      var views = Number(v.views) || 0;
      if (!views && it) views = ysNoteInfo(it.note).views || 0;
      rows.push({ ts: ytParse(v.publishedAt) || 0, views: views, html: ysRowHTML(ch, v, it) });
    });
    if (!popular) items.forEach(function (it) {
      if (it.status !== 'missing') return;   /* 노션 06 '예약' 일정도 넣지 않는다 — '미제작'만 */
      var id = ysVideoIdOf(it);
      if (id && seen[id]) return;
      rows.push({ ts: ysStamp(it), views: ysNoteInfo(it.note).views || 0, html: ysCalRowHTML(ch, it) });
    });
    if (popular) {
      rows.sort(function (a, b) { return (b.views - a.views) || (b.ts - a.ts); });
    } else {
      rows.sort(function (a, b) { return b.ts - a.ts; });
    }
    return rows.slice(0, 5).map(function (r) { return r.html; }).join('');
  }

  /* 오늘 목표 — 노션 06 오늘 일정 + 오늘 공개된 유튜브 영상(중복 제거) */
  function ysToday(key, data) {
    var today = calTodayKey();
    var items = ysCalItems(key).filter(function (i) { return i.date === today; });
    var done = {};
    items.forEach(function (i) {
      if (i.status !== 'done') return;
      done[ysVideoIdOf(i) || ('t:' + (i.title || i.episode || i.id))] = 1;
    });
    ((data && data.videos) || []).forEach(function (v) {
      if (v.privacy !== 'public') return;
      if (ytDayKey(new Date(ytParse(v.publishedAt))) !== today) return;
      done[v.videoId] = 1;
    });
    var n = Object.keys(done).length;
    var target = items.length || 3;
    if (n > target) target = n;
    var noVids = !((data && data.videos) || []).length;
    /* 이 채널·노션 둘 다 못 읽었으면 '비어 있음'이 아니라 '확인 불가' */
    var chErr = !!(data && data.error);
    var unknown = noVids && !items.length && (chErr || !!ytState.error || !!calState.error);
    return { done: n, target: target, planned: items.length, empty: !items.length && !n && !unknown, unknown: unknown };
  }

  function renderYtStatus() {
    var grid = $('#ytStatusGrid');
    if (!grid) return;
    var goals = $('#ytStatusGoals');
    var meta = $('#ytStatusMeta');
    var note = $('#ytStatusNote');
    var data = ytState.data;
    if (meta) {
      if (ytState.loading && !data) meta.textContent = '채널별 최근 업로드를 읽는 중…';
      else if (data) {
        var bits = ['YouTube <b>' + esc(ytClock(ytState.fetchedAt || Date.now())) + '</b> 기준'];
        if (ytState.error) bits.push('일부 채널은 읽기 실패 — 저장본·노션 06으로 보완');
        if (calState.error) bits.push('노션 06 읽기 실패(예약·미제작 누락)');
        if (ytState.snapAt) bits.push('저장본 ' + esc(ytClock(ytState.snapAt)) + ' 보완');
        bits.push('채널당 5건 · 예약 숨김');
        meta.innerHTML = bits.join(' · ');
      } else if (ytState.error) meta.textContent = '읽기 실패 · ' + ytState.error;
      else meta.textContent = '아직 읽은 자료가 없습니다. 새로고침을 눌러 주세요.';
    }
    if (!data && !(calState.items || []).length) {
      grid.innerHTML = '<div class="ys-skel"><i></i><i></i><i></i></div>';
      if (goals) goals.innerHTML = '';
      if (note) note.textContent = '';
      return;
    }
    if (goals) {
      goals.innerHTML = YS_CHANNELS.map(function (c) {
        var t = ysToday(c.key, ysChData(c.key));
        if (c.test && t.unknown) { t.unknown = false; t.empty = true; }
        var cls = t.empty ? 'none' : (t.done >= t.target ? 'done' : (t.done ? 'part' : 'none'));
        var txt = t.unknown ? '확인 불가' : (t.empty ? (c.test ? '테스트 중' : '비어 있음') : ('오늘 ' + t.done + '/' + t.target));
        return '<button type="button" class="ys-goal ' + cls + '" data-goto="' + esc(c.key) + '" title="' + esc(c.name) + ' 카드로 이동">' +
          '<span class="g-flag" aria-hidden="true">' + c.flag + '</span>' +
          '<span class="g-name">' + esc(c.name) + '</span><b>' + esc(txt) + '</b></button>';
      }).join('');
    }
    grid.innerHTML = YS_CHANNELS.map(function (c) {
      var d = ysChData(c.key);
      var t = ysToday(c.key, d);
      if (c.test && t.unknown) { t.unknown = false; t.empty = true; }
      var st = (d && d.stats) || {};
      var bits = [];
      if (c.test && (!d || !((d.videos || []).length) || st.videos === 0)) {
        bits.push('연결 전 · 아직 읽은 자료가 없습니다');
      } else {
        if (st.subscribers != null) bits.push('구독 ' + ytNum(st.subscribers));
        if (st.videos != null) bits.push('영상 ' + ytNum(st.videos));
        if (d && d.videosFromCache) bits.push('저장본');
        if (d && d.error && !c.test) bits.push('일부 읽기 실패');
        if (!bits.length) bits.push(d ? '연결됨' : '연결 전');
        if (c.test && d && d.error) bits.push('공개 정보만');
      }
      var cls = t.empty ? 'none' : (t.done >= t.target ? 'done' : (t.done ? 'part' : 'none'));
      var txt = t.unknown ? '확인 불가' : (t.empty ? (c.test ? '테스트 중' : '오늘 비어 있음') : ('오늘 ' + t.done + '/' + t.target + ' 완료'));
      var rows = ysRows(c, d);
      var emptyHTML = t.unknown
        ? '<li class="ys-empty">지금은 유튜브·노션 모두 읽지 못했습니다 · 새로고침을 눌러 주세요</li>'
        : (c.test
          ? '<li class="ys-empty">📺 아직 읽은 자료가 없습니다 · 새로고침을 누르면 최근 업로드·조회수가 채워집니다.<br>' +
            '<a class="ys-studio" href="https://studio.youtube.com/channel/' + esc(c.channelId) + '/videos" target="_blank" rel="noopener noreferrer">유튜브 스튜디오 열기 ↗</a></li>'
          : '<li class="ys-empty">최근 업로드가 없습니다 · 노션 06 일정도 비어 있습니다</li>');
      var sortMode = ysSortByCh[c.key] === 'popular' ? 'popular' : 'latest';
      return '<article class="ys-card" data-chcard="' + esc(c.key) + '">' +
        '<header class="ys-chead">' +
          '<span class="ys-flag" aria-hidden="true">' + c.flag + '</span>' +
          '<span class="ys-cname"><b>' + esc(c.name) + '</b><small>' + esc(bits.join(' · ')) + '</small></span>' +
          '<span class="ys-sort" role="group" aria-label="' + esc(c.name) + ' 정렬">' +
            '<button type="button" data-ys-sort="latest" data-ch="' + esc(c.key) + '" aria-pressed="' + (sortMode === 'latest') + '" class="' + (sortMode === 'latest' ? 'on' : '') + '">최신순</button>' +
            '<button type="button" data-ys-sort="popular" data-ch="' + esc(c.key) + '" aria-pressed="' + (sortMode === 'popular') + '" class="' + (sortMode === 'popular' ? 'on' : '') + '">인기순</button>' +
          '</span>' +
          '<span class="ys-cgoal ' + cls + '">' + esc(txt) + '</span>' +
        '</header>' +
        '<ol class="ys-rows">' + (rows || emptyHTML) + '</ol>' +
        '<footer class="ys-cfoot">' +
          '<a href=' + JSON.stringify('https://studio.youtube.com/channel/' + c.channelId + '/videos') + ' target="_blank" rel="noopener noreferrer">스튜디오 채널 열기</a>' +
          '<span>' + (sortMode === 'popular' ? '전체 인기 5건' : '최신 5건') + ' · 예약 숨김</span>' +
        '</footer>' +
      '</article>';
    }).join('');
    if (note) note.innerHTML = (calState.error ? '<b class="ys-warn">노션 06을 읽지 못해 미제작 일정이 빠져 있습니다.</b> ' : '') +
      '공개된 영상만 보여 줍니다(예약 영상은 표시하지 않습니다). 채널마다 최신순·인기순(전체 영상 조회수순)으로 정렬할 수 있습니다. 미제작 일정은 노션 <b>06 - 업로드 캘린더</b>에서 합칩니다. 제목을 누르면 영상이, 스튜디오·드라이브는 각각 편집 화면과 원본 파일로 바로 갑니다.';
  }

  function bindYtStatus() {
    var grid = $('#ytStatusGrid');
    if (grid) {
      grid.addEventListener('click', function (e) {
        var b = e.target.closest('[data-ys-sort]');
        if (!b) return;
        ysSortByCh[b.getAttribute('data-ch')] = b.getAttribute('data-ys-sort') === 'popular' ? 'popular' : 'latest';
        renderYtStatus();
        /* 백엔드 topVideos 가 아직 없으면 실측 스냅샷을 읽어 인기순을 전체에 가깝게 채운다 */
        if (ysSortByCh[b.getAttribute('data-ch')] === 'popular') {
          var d0 = ysChData(b.getAttribute('data-ch'));
          if (!(d0 && d0.topVideos && d0.topVideos.length) &&
              typeof ytReal !== 'undefined' && ytReal && !ytReal.data && !ytReal.loading) {
            ytRealFetch(false);
          }
        }
      });
    }
    var goals = $('#ytStatusGoals');
    if (goals) {
      goals.addEventListener('click', function (e) {
        var b = e.target.closest('[data-goto]');
        if (!b) return;
        var card = document.querySelector('[data-chcard="' + b.getAttribute('data-goto') + '"]');
        if (card && card.scrollIntoView) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    }
  }

  /* ── 🧪 실측 분석 (태블릿 자동 수집) ────────────────────────────
     태블릿이 매일 04:10 에 수집한 전 채널 스냅샷을 Supabase messages(kind='analytics')
     한 줄로 올린다. 이 화면은 그 metadata.data 만 읽어서 그린다(피클 토큰 0). */
  var YT_ROOM_ID = '66666666-6666-4666-8666-666666666666';
  var ytReal = { data: null, loading: false, error: null, at: 0, started: false,
                 metric: 'stayedPct', channel: 'all', limit: 30, autoMetric: false };
  /* ① 상·하위 비교의 최소 조회수 — 조회 100회 미만은 비율이 몇 명의 시청으로 정해져
     '끝까지 봤다/버렸다'를 말할 표본이 안 된다(2026-12-13). */
  var YR_MIN_VIEWS = 100;
  /* ④ 채널별 계속 시청% — 5편 미만 채널은 중앙값 대신 '표본 부족'으로 표시 */
  var YR_MIN_STAYED_N = 5;
  var YT_REAL_METRICS = [
    { id: 'stayedPct', label: '계속 시청%' },
    { id: 'viewsPerDay', label: '조회/일' },
    { id: 'avgViewPct', label: '평균 조회율%' },
    { id: 'likeRate', label: '좋아요율%' },
    { id: 'commentRate', label: '댓글율%' }
  ];

  function ytRealPct(v, digits) {
    if (v == null || v === '' || isNaN(Number(v))) return '—';
    return Number(v).toFixed(digits == null ? 1 : digits);
  }
  function ytRealFetch(force) {
    if (!sb) return;
    if (ytReal.loading) return;
    ytReal.loading = true;
    ytReal.error = null;
    ytReal.started = true;
    renderYtReal();
    sb.from('messages')
      .select('content,metadata,created_at')
      .eq('kind', 'analytics')
      .eq('room_id', YT_ROOM_ID)
      .order('created_at', { ascending: false })
      .limit(1)
      .then(function (res) {
        ytReal.loading = false;
        if (res && res.error) {
          ytReal.error = res.error.message || '읽기 실패';
        } else if (!res || !res.data || !res.data.length) {
          ytReal.error = '아직 태블릿이 올린 분석이 없습니다.';
          ytReal.data = null;
        } else {
          var row = res.data[0];
          var payload = (row.metadata && row.metadata.data) || null;
          ytReal.data = payload;
          /* 수집 시각은 payload.generatedAt(수집기가 찍은 시각)을 우선한다.
             messages 행은 한 줄을 계속 UPDATE 만 해서 created_at 은 맨 처음 올린
             12/4 05:48 에 멈춰 있다(2026-12-13 지적). */
          var genAt = payload && payload.generatedAt ? Date.parse(payload.generatedAt) : 0;
          ytReal.at = genAt || (row.created_at ? Date.parse(row.created_at) : 0);
          if (!payload) ytReal.error = '분석 데이터 형식이 아닙니다.';
          else ytRealAutoMetric();
        }
        renderYtReal();
        renderYtStatus();
        if (force) toast(ytReal.error ? ('실측 분석: ' + ytReal.error) : '실측 분석을 새로 읽었습니다');
      }, function (err) {
        ytReal.loading = false;
        ytReal.error = (err && err.message) || '읽기 실패';
        renderYtReal();
      });
  }

  /* 계속 시청%가 아직 0편이면 자동으로 '조회/일' 기준으로 먼저 그린다.
     태블릿이 구글 로그인 후 계속 시청%를 채우면 다시 계속 시청% 기준으로 돌아간다. */
  function ytRealAutoMetric() {
    if (ytReal.autoMetric && yrAvail('stayedPct')) {
      ytReal.metric = 'stayedPct';
      ytReal.autoMetric = false;
      return;
    }
    if (yrAvail(ytReal.metric)) return;
    var fb = ['stayedPct', 'viewsPerDay', 'avgViewPct', 'likeRate', 'commentRate'];
    for (var i = 0; i < fb.length; i++) {
      if (yrAvail(fb[i])) {
        ytReal.metric = fb[i];
        ytReal.autoMetric = fb[i] !== 'stayedPct';
        return;
      }
    }
  }

  function ytRealVideos() {
    var list = (ytReal.data && ytReal.data.videos) || [];
    if (ytReal.channel !== 'all') {
      list = list.filter(function (v) { return v.channel === ytReal.channel; });
    }
    var m = ytReal.metric;
    return list.slice().sort(function (a, b) {
      var av = a[m], bv = b[m];
      if (av == null) av = -1;
      if (bv == null) bv = -1;
      var d = Number(bv) - Number(av);
      /* 동률이면 조회수가 많은 영상을 위로 — 100%·0% 동률이 수십 편씩 겹치는 지표에서
         조회 3회짜리 영상이 1등으로 올라오지 않게 한다(2026-12-13) */
      if (d) return d;
      return Number(b.views || 0) - Number(a.views || 0);
    });
  }

  function ytRealHeadMeta() {
    var d = ytReal.data;
    if (!d) return ytReal.loading ? '태블릿 분석을 읽는 중…' : '아직 자료가 없습니다';
    var when = ytReal.at ? new Date(ytReal.at) : null;
    var stamp = when ? ((when.getMonth() + 1) + '/' + when.getDate() + ' ' + pad2(when.getHours()) + ':' + pad2(when.getMinutes())) : '—';
    var ch = (d.channels || []).length;
    var vids = (d.videos || []).length;
    var stayed = d.videosWithStayed || 0;
    return '수집 ' + stamp + ' · 채널 ' + ch + ' · 영상 ' + vids + '편 · 계속 시청% 확보 ' + stayed + '편';
  }

  function ytRealBanner() {
    var d = ytReal.data;
    var parts = [];
    if (ytReal.loading) {
      return '<div class="yr-banner info">태블릿이 올린 최신 분석을 읽는 중…</div>';
    }
    if (ytReal.error) {
      parts.push('<div class="yr-banner warn">' + esc(ytReal.error) + '</div>');
    }
    if (d) {
      var st = d.studio || {};
      /* available=true 여도 실제로 채워진 영상이 0편이면 이유를 보여준다(2026-12-04) */
      if (!st.available || !(d.videosWithStayed || 0)) {
        parts.push('<div class="yr-banner note">스튜디오 “계속 시청함%”가 아직 비어 있습니다. ' +
          esc(st.note || '태블릿에서 구글 로그인 1회 후 채워집니다.') + '</div>');
      }
      var errs = [];
      (d.channels || []).forEach(function (c) {
        (c.errors || []).forEach(function (e) {
          if (String(e).indexOf('studio_only') === 0) return;
          var t = String(e);
          if (t.length > 70) t = t.slice(0, 68) + '…';
          errs.push(c.name + ': ' + t);
        });
      });
      if (errs.length) {
        parts.push('<div class="yr-banner warn">일부 채널 수집 경고 — ' + esc(errs.join(' · ')) + '</div>');
      }
    }
    return parts.join('');
  }

  /* 채널 카드 대신 한 줄 요약 — 그래프가 첫 화면에 바로 보이게(2026-12-04) */
  function ytRealOverallLine() {
    var d = ytReal.data;
    if (!d) return '';
    var o = (d.analysis && d.analysis.overall) || {};
    function cell(label, val, unit) {
      return '<span class="rv-ov-cell"><i>' + label + '</i><b>' + val + (unit || '') + '</b></span>';
    }
    return '<div class="rv-ov" aria-label="전체 중앙값">' +
      '<span class="rv-ov-lab">전체 중앙값 · ' + (o.videos || 0) + '편</span>' +
      cell('계속 시청', ytRealPct(o.medianStayedPct), '%') +
      cell('조회/일', ytNum(o.medianViewsPerDay == null ? null : Math.round(o.medianViewsPerDay)), '') +
      cell('평균 조회율', ytRealPct(o.medianAvgViewPct), '%') +
      cell('좋아요율', ytRealPct(o.medianLikeRate, 2), '%') +
      '</div>';
  }

  function ytRealPatterns() {
    var d = ytReal.data;
    if (!d || !d.analysis) return '';
    var ps = d.analysis.patterns || [];
    if (!ps.length) return '';
    return '<section class="yr-block"><h4>🔍 상위 vs 하위 패턴</h4><ul class="yr-patterns">' +
      ps.map(function (p) {
        return '<li><b>' + esc(p.title) + '</b><span>' + esc(p.detail) + '</span></li>';
      }).join('') + '</ul></section>';
  }

  function ytRealTags() {
    var d = ytReal.data;
    var tags = (d && d.analysis && d.analysis.tagStats) || [];
    if (!tags.length) return '';
    return '<section class="yr-block"><h4>🏷️ 유형별 성과</h4><div class="yr-tags">' +
      tags.map(function (t) {
        return '<div class="yr-tag"><b>' + esc(t.tag) + '</b>' +
          '<span>' + (t.videos || 0) + '편 · 조회/일 ' + ytNum(t.medianViewsPerDay == null ? null : Math.round(t.medianViewsPerDay)) +
          ' · 계속 ' + ytRealPct(t.medianStayedPct) + '%</span></div>';
      }).join('') + '</div></section>';
  }

  /* ── 📊 실측 그래프 — CSS 막대(글자가 375px·840px 어디서도 안 깨진다) ──────
     reports/kr-shorts-formula-20261204.png 의 스타일을 화면으로 옮겼다:
     초록=살아남은 영상, 빨강=버려진 영상, 노란 점선=채널 평균. */
  function yrMetric(id) {
    for (var i = 0; i < YT_REAL_METRICS.length; i++) {
      if (YT_REAL_METRICS[i].id === id) return YT_REAL_METRICS[i];
    }
    return YT_REAL_METRICS[0];
  }
  function yrMedian(arr) {
    var a = (arr || []).filter(function (v) { return v != null && v !== '' && !isNaN(Number(v)); })
      .map(Number).sort(function (x, y) { return x - y; });
    if (!a.length) return null;
    var m = Math.floor(a.length / 2);
    return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
  }
  function yrAvail(key) {
    var list = (ytReal.data && ytReal.data.videos) || [];
    for (var i = 0; i < list.length; i++) {
      if (list[i][key] != null && list[i][key] !== '') return true;
    }
    return false;
  }
  function yrShort(s, n) {
    s = String(s == null ? '' : s);
    return s.length > n ? s.slice(0, n - 1) + '…' : s;
  }
  /* 지표별 축·표기 설정 — 퍼센트 지표는 0~100 고정(비교가 쉬움), 나머지는 최대값 기준 */
  function yrMetricCfg(id) {
    if (id === 'stayedPct' || id === 'avgViewPct') {
      return { max: 100, fmt: function (v) { return ytRealPct(v) + '%'; },
               tick: function (v) { return String(Math.round(v)); },
               avg: function (v) { return '평균 ' + ytRealPct(v) + '%'; } };
    }
    if (id === 'viewsPerDay') {
      return { max: null, fmt: function (v) { return v < 10 ? (Math.round(v * 10) / 10).toString() : ytNum(Math.round(v)); },
               tick: function (v) { return v >= 1000 ? (Math.round(v / 100) / 10) + '천' : String(Math.round(v)); },
               avg: function (v) { return '평균 ' + ytNum(Math.round(v)) + '/일'; } };
    }
    return { max: null, fmt: function (v) { return ytRealPct(v, 2) + '%'; },
             tick: function (v) { return v >= 10 ? String(Math.round(v)) : (Math.round(v * 100) / 100).toString(); },
             avg: function (v) { return '평균 ' + ytRealPct(v, 2) + '%'; } };
  }

  function yrChart(cfg) {
    var rows = cfg.rows || [];
    if (!rows.length) return '';
    var max = cfg.max || 0;
    if (!max) {
      rows.forEach(function (r) { if (r.value != null && Number(r.value) > max) max = Number(r.value); });
      max = max * 1.06;
    }
    if (!max) max = 1;
    var body = rows.map(function (r) {
      if (r.divider) {
        return '<div class="rv-div"><span>' + esc(r.divider) + '</span></div>';
      }
      var p = 0;
      if (r.value != null && Number(r.value) > 0) {
        p = Math.min(100, Math.max(1.5, (Number(r.value) / max) * 100));
      }
      var inside = p > 72;
      return '<div class="rv-row ' + (r.tone || 'mid') + '">' +
        '<span class="rv-lab" title="' + esc(r.label) + '">' + esc(r.label) + '</span>' +
        '<span class="rv-trk">' +
          '<i style="width:' + p.toFixed(1) + '%"></i>' +
          (r.disp ? '<b class="rv-val' + (inside ? ' in' : '') + '" style="left:' + p.toFixed(1) + '%">' + esc(r.disp) + '</b>' : '') +
        '</span></div>';
    }).join('');
    var ticks = [0, 0.25, 0.5, 0.75, 1];
    var grid = ticks.map(function (t) { return '<i style="left:' + (t * 100) + '%"></i>'; }).join('');
    var axis = ticks.map(function (t) { return '<span>' + esc(cfg.tick ? cfg.tick(max * t) : Math.round(max * t)) + '</span>'; }).join('');
    var avgP = (cfg.avg != null && cfg.avg > 0) ? Math.min(100, (cfg.avg / max) * 100) : null;
    var avgInPlot = avgP != null && avgP >= 9 && avgP <= 88;
    var showAvg = avgP != null && avgP >= 4;
    return '<figure class="rv-chart" role="img" aria-label="' + esc(cfg.aria || cfg.title) + '">' +
      '<figcaption><b class="rv-ch-t">' + cfg.title + '</b>' +
      (cfg.note ? '<span class="rv-ch-n">' + cfg.note + '</span>' : '') + '</figcaption>' +
      '<div class="rv-plot">' +
        '<div class="rv-grid" aria-hidden="true">' + grid + '</div>' +
        (!showAvg ? '' :
          '<div class="rv-avg' + (avgP > 58 ? ' right' : '') + '" style="--p:' + (avgP / 100).toFixed(4) + '">' +
          (avgInPlot ? '<span>' + esc(cfg.avgLabel || '평균') + '</span>' : '') + '</div>') +
        '<div class="rv-rows">' + body + '</div>' +
      '</div>' +
      '<div class="rv-axis" aria-hidden="true">' + axis + '</div>' +
      '</figure>';
  }

  /* 선택 칩 — 채널·지표를 한 줄에서 바꾼다(그래프·표가 같이 따라온다) */
  function ytRealControls() {
    var d = ytReal.data;
    if (!d) return '';
    var chs = '<div class="rv-chips" role="group" aria-label="채널 선택"><span class="rv-chips-lab">채널</span>' +
      '<button type="button" data-yrc="all" aria-pressed="' + (ytReal.channel === 'all' ? 'true' : 'false') + '">전체</button>' +
      (d.channels || []).map(function (c) {
        return '<button type="button" data-yrc="' + esc(c.key) + '" aria-pressed="' + (ytReal.channel === c.key ? 'true' : 'false') + '">' +
          flagHTML(c.flag) + ' ' + esc(c.name) + '</button>';
      }).join('') + '</div>';
    var ms = '<div class="rv-chips" role="group" aria-label="그래프 기준"><span class="rv-chips-lab">기준</span>' +
      YT_REAL_METRICS.map(function (m) {
        var off = !yrAvail(m.id);
        return '<button type="button" data-yrm="' + m.id + '" aria-pressed="' + (ytReal.metric === m.id ? 'true' : 'false') + '"' +
          (off ? ' class="off" title="아직 수집된 값이 없습니다"' : '') + '>' + m.label + '</button>';
      }).join('') + '</div>';
    return '<div class="rv-controls">' + chs + ms + '</div>';
  }

  /* ① 끝까지 본 영상 vs 스와이프로 버린 영상 — 위 초록 / 아래 빨강 + 노란 평균선 */
  function ytRealSplitChart() {
    var d = ytReal.data;
    if (!d) return '';
    var m = yrMetric(ytReal.metric);
    var cfg = yrMetricCfg(m.id);
    var pool = ytRealVideos().filter(function (v) { return v[m.id] != null && v[m.id] !== ''; });
    var zeros = 0;
    var dropped = 0;
    var list = pool;
    /* 조회수 100회 미만은 그래프에서만 뺀다(표 '영상별 실측'에는 그대로 남긴다).
       100%·0% 동률이 많은 계속 시청%에서 조회 3회짜리 영상이 상위 6편을 차지하던 문제(2026-12-13). */
    var enough = pool.filter(function (v) { return Number(v.views || 0) >= YR_MIN_VIEWS; });
    if (enough.length >= 4) {
      list = enough;
      dropped = pool.length - enough.length;
    }
    if (m.id === 'viewsPerDay') {
      /* 조회/일 0은 '바닥'이 아니라 '올린 지 얼마 안 됨'인 경우가 많아 그래프에서만 뺀다(표에는 남는다) */
      var noZero = list.filter(function (v) { return Number(v[m.id]) > 0; });
      zeros = list.length - noZero.length;
      if (noZero.length >= 2) list = noZero;
    }
    var title = m.id === 'stayedPct'
      ? '① 끝까지 본 영상 vs 스와이프로 버린 영상'
      : '① 상위 6편 vs 하위 6편 — ' + m.label;
    if (list.length < 2) {
      return '<figure class="rv-chart rv-empty"><figcaption><b class="rv-ch-t">' + title + '</b></figcaption>' +
        '<p><b>' + esc(m.label) + '</b> 값이 아직 없습니다. 태블릿이 다음 수집에서 채우면 이 자리에 그래프가 그려집니다. ' +
        '지금은 <b>조회/일</b> 기준으로 보고 계세요.</p></figure>';
    }
    var n = Math.min(6, Math.max(1, Math.floor(list.length / 2)));
    var top = list.slice(0, n);
    var bottom = list.slice(list.length - n).reverse();
    var avg = yrMedian(list.map(function (v) { return v[m.id]; }));
    var rows = [];
    top.forEach(function (v) {
      rows.push({ label: v.title, value: v[m.id], disp: cfg.fmt(v[m.id]), tone: 'up' });
    });
    rows.push({ divider: '스와이프로 버린 영상 · 하위 ' + n + '편' });
    bottom.forEach(function (v) {
      rows.push({ label: v.title, value: v[m.id], disp: cfg.fmt(v[m.id]), tone: 'down' });
    });
    /* 평균선이 막대에 비해 너무 작으면(4% 미만) 선은 그리지 않고 숫자로만 알린다 */
    var mxAll = cfg.max || Math.max.apply(null, list.map(function (v) { return Number(v[m.id]); })) * 1.06;
    var lineShown = avg != null && mxAll > 0 && (avg / mxAll) * 100 >= 4;
    var avgTxt = m.id === 'stayedPct' ? '채널 평균 ' + ytRealPct(avg) + '%'
      : '평균 ' + cfg.avg(avg).replace('평균 ', '');
    var noteParts = [];
    noteParts.push('위 ' + n + '편 / 아래 ' + n + '편');
    if (m.id !== 'stayedPct') noteParts.push('<span class="nw">' + esc(m.label) + '</span> 기준으로 비교 중');
    noteParts.push(dropped
      ? '<span class="nw">조회 ' + YR_MIN_VIEWS + '회 미만 ' + dropped + '편 뺌</span>'
      : '<span class="nw">조회 ' + YR_MIN_VIEWS + '회 이상만</span>');
    if (zeros) noteParts.push('<span class="nw">조회/일 0인 ' + zeros + '편 뺌</span>');
    noteParts.push((lineShown ? (m.id === 'stayedPct' ? '노란 점선 = ' : '점선 = ') : '') +
      '<span class="nw">' + esc(avgTxt) + '</span>');
    var noteTxt = noteParts.join(' · ');
    return yrChart({
      title: title,
      note: noteTxt,
      aria: title + ' 상위 ' + n + '편과 하위 ' + n + '편 비교',
      rows: rows, max: cfg.max, tick: cfg.tick,
      avg: avg, avgLabel: m.id === 'stayedPct' ? '채널 평균 ' + ytRealPct(avg) + '%' : cfg.avg(avg)
    });
  }

  /* ② 유형별 — 어떤 유형이 터지나 */
  function ytRealTagChart() {
    var d = ytReal.data;
    var tags = (d && d.analysis && d.analysis.tagStats) || [];
    if (!tags.length) return '';
    var all = tags.filter(function (t) { return t.medianViewsPerDay != null && t.medianViewsPerDay > 0; })
      .sort(function (a, b) { return b.medianViewsPerDay - a.medianViewsPerDay; });
    /* 1편짜리 유형이 1등으로 보이면 오해한다 — 2편 이상만, 그것도 4개 미만이면 전체 */
    var list = all.filter(function (t) { return (t.videos || 0) >= 2; });
    if (list.length < 4) list = all;
    list = list.slice(0, 9);
    if (list.length < 2) return '';
    /* 유형별 평균 조회율%는 영상 목록에서 직접 중앙값을 구한다(스냅샷 tagStats 에는 계속 시청만 있음) */
    var byTag = {};
    ((d && d.videos) || []).forEach(function (v) {
      if (!v.tag) return;
      (byTag[v.tag] = byTag[v.tag] || []).push(v.avgViewPct);
    });
    var max = list[0].medianViewsPerDay;
    var rows = list.map(function (t) {
      var stayed = t.medianStayedPct;
      var avgv = yrMedian(byTag[t.tag]);
      var extra = '';
      if (stayed != null) extra = ' · 시청 ' + ytRealPct(stayed) + '%';
      else if (avgv != null) extra = ' · 조회율 ' + ytRealPct(avgv) + '%';
      var tone = t.medianViewsPerDay >= max * 0.3 ? 'up' : (t.medianViewsPerDay >= max * 0.06 ? 'mid' : 'down');
      return {
        label: t.tag + ' (' + (t.videos || 0) + '편)', tone: tone,
        value: t.medianViewsPerDay,
        disp: ytNum(Math.round(t.medianViewsPerDay)) + '/일' + extra
      };
    });
    return yrChart({
      title: '② 어떤 유형이 터지나 — 등록·국뽕은 초록, 정보형·문화는 바닥',
      note: '유형별 중앙값 · 조회/일',
      aria: '유형별 하루 조회수 중앙값 막대 그래프',
      rows: rows, tick: yrMetricCfg('viewsPerDay').tick
    });
  }

  /* ③ 조회수 배분 — 대박은 소수에 몰린다 */
  function ytRealDistChart() {
    var list = ((ytReal.data && ytReal.data.videos) || [])
      .filter(function (v) { return v.views != null && Number(v.views) > 0; })
      .sort(function (a, b) { return Number(b.views) - Number(a.views); });
    if (list.length < 4) return '';
    var total = list.reduce(function (s, v) { return s + Number(v.views); }, 0);
    if (!total) return '';
    var bands = [
      { label: '1위', from: 0, to: 1, color: '#34d399' },
      { label: '2~3위', from: 1, to: 3, color: '#22d3ee' },
      { label: '4~10위', from: 3, to: 10, color: '#fbbf24' },
      { label: '11~30위', from: 10, to: 30, color: '#fb923c' },
      { label: '31위~', from: 30, to: list.length, color: '#f87171' }
    ].map(function (b) {
      var slice = list.slice(b.from, Math.min(b.to, list.length));
      var views = slice.reduce(function (s, v) { return s + Number(v.views); }, 0);
      return { label: b.label, color: b.color, n: slice.length, views: views, share: total ? (views / total) * 100 : 0 };
    }).filter(function (b) { return b.n > 0; });
    var top10 = list.slice(0, 10).reduce(function (s, v) { return s + Number(v.views); }, 0);
    var top10p = (top10 / total) * 100;
    var bar = bands.map(function (b) {
      return '<i style="width:' + Math.max(1.5, b.share).toFixed(1) + '%;background:' + b.color + '" ' +
        'title="' + esc(b.label + ' ' + Math.round(b.share) + '%') + '"></i>';
    }).join('');
    var legend = bands.map(function (b) {
      return '<div class="rv-leg"><i style="background:' + b.color + '"></i><span>' +
        '<b>' + Math.round(b.share) + '%</b>' + esc(b.label) + ' · ' + b.n + '편<br>' +
        ytNum(b.views) + '회</span></div>';
    }).join('');
    return '<figure class="rv-chart" role="img" aria-label="조회수 배분 막대">' +
      '<figcaption><b class="rv-ch-t">③ 조회수 배분 — 대박은 소수에 몰린다</b>' +
      '<span class="rv-ch-n">최근 ' + list.length + '편 · 합계 ' + ytNum(total) + '회</span></figcaption>' +
      '<p class="rv-lead">상위 <b>10편</b>이 전체 조회의 <b>' + Math.round(top10p) + '%</b> — ' +
      '1위 한 편이 <b>' + Math.round(bands[0].share) + '%</b>를 혼자 가져갑니다.</p>' +
      '<div class="rv-dist">' + bar + '</div>' +
      '<div class="rv-legend">' + legend + '</div>' +
      '</figure>';
  }

  /* ④ 채널별 비교 — 4지표를 채널 5줄에 한눈에(누를 필요 없음) */
  function ytRealChannelChart() {
    var chs = (ytReal.data && ytReal.data.channels) || [];
    if (!chs.length) return '';
    var cols = [
      { id: 'medianStayedPct', short: '계속%', full: '계속 시청%', fmt: function (v) { return ytRealPct(v); } },
      { id: 'medianViewsPerDay', short: '조회/일', full: '조회/일', fmt: function (v) { return ytNum(Math.round(v)); } },
      { id: 'medianAvgViewPct', short: '조회율%', full: '평균 조회율%', fmt: function (v) { return ytRealPct(v); } },
      { id: 'medianLikeRate', short: '좋아요%', full: '좋아요율%', fmt: function (v) { return ytRealPct(v, 2); } }
    ].filter(function (c) {
      /* 값이 하나도 없는 지표 열은 통째로 뺀다(계속 시청% 미수집 때 '-'만 네 칸 차지) */
      if (!yrAvail('stayedPct') && c.id === 'medianStayedPct') return false;
      for (var i = 0; i < chs.length; i++) {
        var v = (chs[i].kpi || {})[c.id];
        if (v != null) return true;
      }
      return false;
    });
    if (!cols.length) return '';
    /* 채널별 계속 시청% 표본 수 — 채널 kpi.videos 는 전체 편수라 표본과 다르다.
       3편짜리 표본의 100.0%가 1등처럼 보이던 문제(2026-12-13). */
    var stayedN = {};
    ((ytReal.data && ytReal.data.videos) || []).forEach(function (v) {
      if (v.stayedPct != null && v.stayedPct !== '') stayedN[v.channel] = (stayedN[v.channel] || 0) + 1;
    });
    function stayedLow(n) { return n < YR_MIN_STAYED_N; }
    var mxStyle = ' style="grid-template-columns:minmax(76px,1.4fr) repeat(' + cols.length + ',minmax(0,1fr))"';
    var maxes = {};
    cols.forEach(function (c) {
      var m = 0;
      chs.forEach(function (ch) {
        /* 표본 부족 채널의 값은 1등 기준에서도 뺀다 — 나머지 채널 막대가 눌리지 않게 */
        if (c.id === 'medianStayedPct' && stayedLow(stayedN[ch.key] || 0)) return;
        var v = (ch.kpi || {})[c.id];
        if (v != null && v > m) m = v;
      });
      maxes[c.id] = m || 1;
    });
    var head = '<div class="rv-mx-row head"' + mxStyle + '><span>채널</span>' +
      cols.map(function (c) { return '<span title="' + esc(c.full) + '">' + c.short + '</span>'; }).join('') + '</div>';
    var body = chs.map(function (ch) {
      var k = ch.kpi || {};
      var cells = cols.map(function (c) {
        var v = k[c.id];
        if (c.id === 'medianStayedPct' && stayedLow(stayedN[ch.key] || 0)) {
          var sn = stayedN[ch.key] || 0;
          /* 0편이면 표본 부족이 아니라 아직 미수집 — 표본 부족 문구는 1~4편에만 */
          if (!sn) return '<span class="rv-cell na" title="' + esc(c.full + ' 미수집') + '">—</span>';
          return '<span class="rv-cell low-n" title="' + esc('계속 시청% 표본 ' + sn + '편 — ' + YR_MIN_STAYED_N + '편 미만이라 중앙값 대신 표본 부족으로 표시') + '">' +
            '<b>표본 부족</b><em>(' + sn + '편)</em></span>';
        }
        if (v == null) return '<span class="rv-cell na" title="' + esc(c.full + ' 미수집') + '">—</span>';
        var p = Math.min(100, (v / maxes[c.id]) * 100);
        var tone = p >= 66 ? 'hi' : (p >= 33 ? 'md' : 'lo');
        return '<span class="rv-cell ' + tone + '" title="' + esc(c.full + ' ' + c.fmt(v)) + '">' +
          '<i style="width:' + p.toFixed(1) + '%"></i><b>' + esc(c.fmt(v)) + '</b></span>';
      }).join('');
      return '<div class="rv-mx-row"' + mxStyle + '><span class="rv-mx-ch">' + flagHTML(ch.flag) + ' ' + esc(ch.name) + '</span>' + cells + '</div>';
    }).join('');
    return '<figure class="rv-chart" role="img" aria-label="채널별 지표 비교">' +
      '<figcaption><b class="rv-ch-t">④ 채널별 비교 — 네 지표를 한 표에</b>' +
      '<span class="rv-ch-n">칸 안 막대는 그 지표 1등 대비 비율 · 계속 시청% 표본 ' + YR_MIN_STAYED_N + '편 미만은 <span class="nw">표본 부족</span></span></figcaption>' +
      '<div class="rv-mx">' + head + body + '</div>' +
      '</figure>';
  }

  function ytRealTable() {
    var d = ytReal.data;
    if (!d) return '';
    var list = ytRealVideos();
    var shown = list.slice(0, ytReal.limit);
    var m = yrMetric(ytReal.metric);
    var rows = shown.map(function (v, i) {
      var pub = v.publishedAt ? new Date(v.publishedAt) : null;
      var stamp = pub ? ((pub.getMonth() + 1) + '/' + pub.getDate()) : '—';
      return '<tr>' +
        '<td class="yr-rank">' + (i + 1) + '</td>' +
        '<td class="yr-title"><a href="https://youtube.com/shorts/' + esc(v.videoId) + '" target="_blank" rel="noopener noreferrer">' + esc(v.title) + '</a>' +
        '<span class="yr-meta">' + flagHTML(v.flag) + ' ' + esc(v.channelName || '') + ' · ' + stamp + ' · ' + (v.durationSec || 0) + '초 · ' + esc(v.tag || '') + '</span></td>' +
        '<td>' + ytRealPct(v.stayedPct) + '</td>' +
        '<td>' + ytNum(v.views) + '</td>' +
        '<td>' + ytNum(v.viewsPerDay == null ? null : Math.round(v.viewsPerDay)) + '</td>' +
        '<td>' + ytRealPct(v.avgViewPct) + '</td>' +
        '<td>' + ytRealPct(v.likeRate, 2) + '</td>' +
        '<td>' + (v.comments == null ? '—' : ytNum(v.comments)) + '</td>' +
        '</tr>';
    }).join('');
    var noStay = !yrAvail('stayedPct');
    var more = list.length > shown.length
      ? '<button type="button" class="yr-more" data-yrmore="1">더 보기 (' + shown.length + '/' + list.length + ')</button>'
      : '';
    return '<section class="yr-block"><h4>📄 영상별 실측 <small>' + esc(m.label) + ' 높은 순 · 계속 시청%는 스튜디오 28일 창 값</small></h4>' +
      '<div class="yr-tablewrap"><table class="yr-table' + (noStay ? ' no-stay' : '') + '"><thead><tr>' +
      '<th>#</th><th>제목</th><th>계속<br>시청%</th><th>조회수</th><th>조회<br>/일</th><th>조회율<br>%</th><th>좋아요<br>%</th><th>댓글</th>' +
      '</tr></thead><tbody>' + (rows || '<tr><td colspan="8" class="yr-empty">표시할 영상이 없습니다.</td></tr>') + '</tbody></table></div>' +
      more + '</section>';
  }

  function renderYtReal() {
    var box = $('#ytReal');
    if (!box) return;
    if (!ytReal.started && !ytReal.loading && !ytReal.data && !ytReal.error) {
      ytRealFetch(false);
    }
    box.innerHTML = '<div class="yr-head"><div><h3>📊 실측 분석 <span class="yr-auto">태블릿 자동</span></h3>' +
      '<p class="yr-sub" id="ytRealMeta">' + esc(ytRealHeadMeta()) + '</p></div>' +
      '<button type="button" class="yr-refresh" id="ytRealRefresh"' + (ytReal.loading ? ' disabled' : '') + '>' +
      (ytReal.loading ? '읽는 중…' : '새로고침') + '</button></div>' +
      ytRealBanner() + ytRealOverallLine() + ytRealControls() +
      ytRealSplitChart() + ytRealTagChart() + ytRealDistChart() + ytRealChannelChart() +
      ytRealPatterns() + ytRealTable() +
      '<p class="yr-foot">이 화면은 태블릿(샤오신 패드 Termux)이 유튜브 API로 모은 실측값입니다 · 피클 토큰 0 · ' +
      '계속 시청%는 로그인된 크로미움 프로필에서만 수집됩니다.</p>';
  }

  function bindYtReal() {
    var box = $('#ytReal');
    if (!box || box.__bound) return;
    box.__bound = true;
    box.addEventListener('click', function (e) {
      var t = e.target;
      if (t.closest('#ytRealRefresh')) { ytRealFetch(true); return; }
      var m = t.closest('[data-yrm]');
      if (m) { ytReal.metric = m.getAttribute('data-yrm'); renderYtReal(); return; }
      var c = t.closest('[data-yrc]');
      if (c) { ytReal.channel = c.getAttribute('data-yrc'); ytReal.limit = 30; renderYtReal(); return; }
      if (t.closest('[data-yrmore]')) { ytReal.limit += 30; renderYtReal(); }
    });
  }

  function renderYoutube() {
    var root = $('#youtubeView');
    if (!root) return;
    ytApplyTheme();
    var btn = $('#ytRefresh');
    if (btn) {
      btn.classList.toggle('spin', ytState.loading);
      btn.disabled = ytState.loading;
      btn.setAttribute('aria-busy', ytState.loading ? 'true' : 'false');
      var lbl = btn.querySelector('.c-refresh-label');
      if (lbl) lbl.textContent = ytState.loading ? '불러오는 중…' : '지금 새로고침';
    }
    var sync = $('#ytSynced');
    if (sync) renderYtSyncLine();
    $$('#ytFilter button').forEach(function (x) {
      x.setAttribute('aria-pressed', x.getAttribute('data-f') === ytState.filter ? 'true' : 'false');
    });
    keepScroll($('#ytScroll'), function () {
      renderYtStatus();
      renderYtChannels();
      renderYtVideos();
      renderYtComments();
      renderYtAi();
      renderYtCompare();
      renderYtReal();
      bindYtReal();
    });
  }

  function bindYoutube() {
    bindYtStatus();
    var filter = $('#ytFilter');
    if (filter) {
      filter.addEventListener('click', function (e) {
        var b = e.target.closest('button[data-f]');
        if (!b) return;
        ytState.filter = b.getAttribute('data-f');
        renderYoutube();
      });
    }
    var refresh = $('#ytRefresh');
    if (refresh) refresh.addEventListener('click', function () { ytFetch(true); calFetch(true); });
    var theme = $('#ytTheme');
    if (theme) theme.addEventListener('click', ytToggleTheme);
    var box = $('#youtubeView');
    if (box) {
      box.addEventListener('click', function (e) {
        var repBtn = e.target.closest('[data-ytreply]');
        if (repBtn) {
          var rAct = repBtn.getAttribute('data-ytreply');
          var rCid = repBtn.getAttribute('data-cid') || '';
          if (rAct === 'draft') ytReplyDraft(repBtn.getAttribute('data-ch'), rCid);
          else if (rAct === 'write') {
            var rw = ytReplyOf(rCid);
            rw.open = true;
            renderYoutube();
            ytReplyFocus(rCid);
          } else if (rAct === 'send') ytReplySend(repBtn.getAttribute('data-ch'), rCid);
          else if (rAct === 'copy') {
            var rc = ytReplyOf(rCid);
            aiCopyText(rc.text || '', rc.text ? '📋 답글 초안을 복사했습니다' : '복사할 초안이 없습니다');
          } else if (rAct === 'close') {
            ytReplyOf(rCid).open = false;
            renderYoutube();
          }
          return;
        }
        var aiBtn = e.target.closest('[data-ytai]');
        if (aiBtn) {
          ytAiAction(aiBtn.getAttribute('data-ytai'), aiBtn.getAttribute('data-scope'));
          return;
        }
        if (e.target.closest('[data-act="retry"]')) ytFetch(true);
      });
      /* 초안 입력 중에는 다시 그리지 않고 값만 담아 둔다(커서가 튀지 않게) */
      box.addEventListener('input', function (e) {
        var cid = e.target && e.target.getAttribute && e.target.getAttribute('data-ytreply-text');
        if (!cid) return;
        ytReplyOf(cid).text = e.target.value;
      });
    }
    // 폴드 접기/펼치기로 폭이 바뀌면 영상 개수 기준(1단/2단)을 다시 계산한다
    var lastNarrow = ytIsNarrow();
    var t = null;
    window.addEventListener('resize', function () {
      clearTimeout(t);
      t = setTimeout(function () {
        var n = ytIsNarrow();
        if (n !== lastNarrow) { lastNarrow = n; if (isYoutubeRoom()) renderYoutube(); }
      }, 180);
    });
  }

  function ytIsNarrow() {
    try { return window.matchMedia('(max-width: 699px)').matches; } catch (e) { return false; }
  }

  /* ── 🤖 AI 채널 분석 + 🏛️ AI 회의실로 넘기기 ────────────────────
     · 대시보드가 방금 읽은 '실제 수치'만 요약해 Edge Function(run-ai-meeting ·
       action:'analyze_youtube')으로 보내고, 무료 AI 가 실패하면 서버가 다음 모델로 폴백한다.
     · 분석문은 화면 안 패널에 그리고, 복사·접기·닫기를 둔다.
     · 회의실 넘기기는 같은 수치를 주제(topic)·참고 자료(notes)로 채워 회의실 화면으로 이동한다
       (회의는 자동으로 시작하지 않는다 — 사용자가 확인·수정한 뒤 '회의 시작'). */
  var ytAi = {
    open: false, loading: false, collapsed: false, scope: 'all',
    text: '', provider: '', elapsedMs: 0, at: 0, error: null, warning: ''
  };
  var YT_AI_TIMEOUT_MS = 45000;

  function ytAiNum(v) {
    if (v == null || v === '' || isNaN(Number(v))) return null;
    return Number(v);
  }
  function ytChannelByKey(key) {
    var list = (ytState.data && ytState.data.channels) || [];
    for (var i = 0; i < list.length; i++) if (list[i].key === key) return list[i];
    return null;
  }
  function ytAiScopeName(scope) {
    if (!scope || scope === 'all') {
      var n = ((ytState.data && ytState.data.channels) || []).length;
      return '전체 ' + (n || 3) + '채널';
    }
    var ch = ytChannelByKey(scope);
    return ch ? ytName(ch) : String(scope);
  }
  function ytAiFlag(scope) {
    var ch = ytChannelByKey(scope);
    return flagText((ch && ch.flag) || (scope === 'all' ? '📺' : ''));
  }
  function ytAiPct(cur, prev) {
    if (cur == null || prev == null || !prev || prev < 100) return null;
    return Math.round(((cur - prev) / prev) * 1000) / 10;
  }
  function ytAiDur(sec) {
    var n = Number(sec);
    if (!n) return null;
    return Math.floor(n / 60) + ':' + pad2(n % 60);
  }

  /* 화면에 있는 값만 골라 요약(없는 값은 null → 서버·모델이 '데이터 없음'으로 쓴다) */
  function ytAiDigest(scope) {
    var data = ytState.data || {};
    var all = (data.channels || []).slice();
    var pick = (!scope || scope === 'all') ? all : all.filter(function (c) { return c.key === scope; });
    var channels = pick.map(function (c) {
      var st = c.stats || {};
      var an = c.analytics || {};
      var cm = c.comments || {};
      var ok = !!an.ok;
      return {
        key: c.key,
        name: ytName(c),
        flag: flagText(c.flag || ''),
        subscribers: ytAiNum(st.subscribers),
        views: ytAiNum(st.views),
        videoCount: ytAiNum(st.videos),
        views7d: ok ? ytAiNum(an.views7d) : null,
        prevViews7d: ok ? ytAiNum(an.prevViews7d) : null,
        changePct: ok ? ytAiNum(an.changePct) : null,
        minutesWatched7d: ok ? ytAiNum(an.minutesWatched7d) : null,
        avgViews: ytAiNum(c.avgViews),
        hotCount: ytAiNum(c.hotCount) || 0,
        unanswered: ytAiNum(cm.unanswered) || 0,
        days: ok ? (an.days || []).slice(-7).map(function (d) { return { date: d.date, views: ytAiNum(d.views) || 0 }; }) : [],
        videos: (c.videos || []).slice(0, 20).map(function (v) {
          return {
            title: ytCleanTitle(v.title), publishedAt: v.publishedAt || null,
            views: ytAiNum(v.views), likes: ytAiNum(v.likes), comments: ytAiNum(v.comments),
            durationSeconds: ytAiNum(v.durationSeconds), isShort: !!v.isShort,
            hot: !!v.hot, vsAvg: ytAiNum(v.vsAvg), privacy: v.privacy || 'public'
          };
        }),
        comments: (cm.items || []).slice(0, 6).map(function (x) {
          return { author: x.author, text: x.text, videoTitle: x.videoTitle || '', publishedAt: x.publishedAt || null, likes: ytAiNum(x.likes) };
        })
      };
    });

    var sum = function (fn) {
      var has = false, n = 0;
      channels.forEach(function (c) { var v = fn(c); if (v != null) { has = true; n += v; } });
      return has ? n : null;
    };
    var views7d = sum(function (c) { return c.views7d; });
    var prev7d = sum(function (c) { return c.prevViews7d; });
    var minutes = sum(function (c) { return c.minutesWatched7d; });
    return {
      fetchedAt: data.fetchedAt || new Date().toISOString(),
      scope: scope || 'all',
      scopeLabel: ytAiScopeName(scope),
      channelsCount: channels.length,
      subscribers: sum(function (c) { return c.subscribers; }),
      views7d: views7d,
      prevViews7d: prev7d,
      changePct: ytAiPct(views7d, prev7d),
      hoursWatched7d: minutes == null ? null : Math.round(minutes / 60 * 10) / 10,
      unanswered: sum(function (c) { return c.unanswered; }),
      hot: sum(function (c) { return c.hotCount; }),
      channels: channels
    };
  }

  /* 분석문 마크다운(제목·목록·굵게·코드)만 가볍게 그린다 */
  function ytAiInline(t) {
    return esc(t)
      .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
      .replace(/`([^`]+)`/g, '<code>$1</code>');
  }
  function ytAiMd(text) {
    var lines = String(text || '').split(/\r?\n/);
    var out = [], list = null;
    var closeList = function () { if (list) { out.push('</' + list + '>'); list = null; } };
    lines.forEach(function (raw) {
      var line = String(raw).replace(/\s+$/, '');
      if (!line.trim()) { closeList(); return; }
      var h = line.match(/^\s*#{1,6}\s+(.*)$/);
      if (h) { closeList(); out.push('<h4 class="y-ai-h">' + ytAiInline(h[1]) + '</h4>'); return; }
      var b = line.match(/^\s*[-*•]\s+(.*)$/);
      if (b) {
        if (list !== 'ul') { closeList(); out.push('<ul class="y-ai-ul">'); list = 'ul'; }
        out.push('<li>' + ytAiInline(b[1]) + '</li>');
        return;
      }
      var n = line.match(/^\s*(\d+)[.)]\s+(.*)$/);
      if (n) {
        if (list !== 'ol') { closeList(); out.push('<ol class="y-ai-ol">'); list = 'ol'; }
        out.push('<li>' + ytAiInline(n[2]) + '</li>');
        return;
      }
      closeList();
      out.push('<p class="y-ai-p">' + ytAiInline(line) + '</p>');
    });
    closeList();
    return out.join('');
  }

  function ytAiMetaText() {
    if (ytAi.loading) return '실제 수치를 읽고 쓰는 중…';
    if (ytAi.error) return '실패';
    var bits = [];
    if (ytAi.provider) bits.push(ytAi.provider);
    if (ytAi.elapsedMs) bits.push((Math.round(ytAi.elapsedMs / 100) / 10) + '초');
    if (ytAi.at) bits.push('데이터 ' + ytClock(ytState.fetchedAt || ytAi.at) + ' 기준');
    return bits.join(' · ');
  }

  function renderYtAi() {
    var panel = $('#ytAiPanel');
    if (!panel) return;
    panel.hidden = !ytAi.open;
    if (!ytAi.open) return;
    var title = $('#ytAiTitle');
    var meta = $('#ytAiMeta');
    var body = $('#ytAiBody');
    var toggle = $('#ytAiToggle');
    if (title) title.textContent = '🤖 AI 채널 분석 · ' + ytAiFlag(ytAi.scope) + ' ' + ytAiScopeName(ytAi.scope);
    if (meta) meta.textContent = ytAiMetaText();
    if (toggle) {
      toggle.textContent = ytAi.collapsed ? '펼치기' : '접기';
      toggle.setAttribute('aria-expanded', ytAi.collapsed ? 'false' : 'true');
    }
    panel.classList.toggle('collapsed', !!ytAi.collapsed);
    if (!body) return;

    if (ytAi.loading) {
      var scopeLabel = ytAiFlag(ytAi.scope) + ' ' + ytAiScopeName(ytAi.scope);
      body.innerHTML = '<div class="y-ai-wait"><span class="y-ai-spin" aria-hidden="true"></span>' +
        '<span><b>' + esc(scopeLabel) + '</b> 데이터를 AI가 읽고 있어요 · 보통 5~10초' +
        '<small>무료 AI 5곳을 순서대로 시도합니다 (Gemini → Groq → Upstage → Cohere → OpenRouter)</small></span></div>';
      return;
    }
    if (ytAi.error) {
      body.innerHTML = '<div class="y-ai-err"><b>분석을 만들지 못했습니다</b>' +
        '<span>' + esc(ytAi.error) + '</span>' +
        '<button type="button" class="y-aibtn small" data-ytai="retry">다시 시도</button></div>';
      return;
    }
    if (!ytAi.text) { body.innerHTML = ''; return; }
    body.innerHTML = '<div class="y-ai-md">' + ytAiMd(ytAi.text) + '</div>' +
      '<p class="y-ai-foot">' + (ytAi.warning ? '⚠️ ' + esc(ytAi.warning) + ' · ' : '') +
      'AI가 위 대시보드 수치만 보고 쓴 분석입니다 · 숫자는 카드와 대조해 주세요 · 피클 토큰 0</p>';
  }

  function ytAiScrollTo() {
    var box = $('#ytScroll');
    var el = $('#ytAiPanel');
    if (!box || !el || !box.scrollTo) return;
    var top = el.offsetTop - box.offsetTop - 8;
    try { box.scrollTo({ top: Math.max(0, top), behavior: 'smooth' }); }
    catch (e) { box.scrollTop = Math.max(0, top); }
  }

  async function ytAiAnalyze(scope) {
    scope = scope || 'all';
    if (ytAi.loading) return;
    if (!ytState.data) {
      toast('유튜브 통계를 먼저 불러와야 합니다.');
      ytFetch(true);
      return;
    }
    var url = CFG.aiMeetingFunctionUrl || ((CFG.supabaseUrl || '') + '/functions/v1/run-ai-meeting');
    if (!url || url.indexOf('http') !== 0) { toast('AI 함수 주소가 설정되지 않았습니다.'); return; }

    ytAi.loading = true;
    ytAi.open = true;
    ytAi.collapsed = false;
    ytAi.scope = scope;
    ytAi.error = null;
    ytAi.text = '';
    ytAi.provider = '';
    ytAi.elapsedMs = 0;
    ytAi.warning = '';
    ytAi.at = 0;
    renderYtAi();
    ytAiScrollTo();

    var ctrl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    var timer = setTimeout(function () { if (ctrl) { try { ctrl.abort(); } catch (e) { /* ignore */ } } }, YT_AI_TIMEOUT_MS);
    try {
      var init = {
        method: 'POST',
        headers: functionHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ action: 'analyze_youtube', scope: scope, data: ytAiDigest(scope) }),
        cache: 'no-store'
      };
      if (ctrl) init.signal = ctrl.signal;
      var res = await fetch(url, init);
      var data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!res.ok || !data || data.ok === false || !data.text) {
        var msg = (data && (data.message || data.error)) || '';
        if (!msg) {
          var fails = (data && Array.isArray(data.attempts)) ? data.attempts.filter(function (a) { return !a.ok; }) : [];
          msg = fails.length
            ? fails.map(function (a) { return a.label + ' ' + (a.error || '실패'); }).join(' / ')
            : ('HTTP ' + res.status);
        }
        throw new Error(msg);
      }
      ytAi.text = String(data.text || '');
      ytAi.provider = data.providerLabel || data.provider || '';
      ytAi.elapsedMs = Number(data.elapsedMs) || 0;
      ytAi.warning = data.warning || '';
      ytAi.at = Date.now();
    } catch (err) {
      var e2 = err || {};
      ytAi.error = (e2.name === 'AbortError')
        ? '응답이 ' + (YT_AI_TIMEOUT_MS / 1000) + '초 안에 오지 않았습니다. 다시 시도해 주세요.'
        : ((e2 && e2.message) || String(err));
    } finally {
      clearTimeout(timer);
      ytAi.loading = false;
      renderYtAi();
      if (ytAi.text) ytAiScrollTo();
    }
  }

  /* 같은 수치를 회의실의 주제·참고 자료로 옮긴다 — 회의는 자동 시작하지 않는다 */
  function ytAiAction(act, scope) {
    scope = scope || 'all';
    if (act === 'analyze') { ytAiAnalyze(scope); return; }
    if (act === 'retry') { ytAiAnalyze(ytAi.scope); return; }
    if (act === 'copy') {
      if (!ytAi.text) return;
      aiCopyText(ytAi.text, '🤖 AI 채널 분석을 복사했습니다 (' + ytAi.text.length.toLocaleString() + '자)');
      return;
    }
    if (act === 'toggle') { ytAi.collapsed = !ytAi.collapsed; renderYtAi(); return; }
    if (act === 'close') { ytAi.open = false; renderYtAi(); return; }
  }

  /* ──────────────────────────────────────────────────────────────
     🎬 쇼츠 제작실 — 채널 규칙(노션 최신 지침서)대로 한 편 세트를 만든다
     · 채널 3개: 🇰🇷 별별해외이슈 / 🇯🇵 엑스의 고백 / 🎬 숏까뜨
     · 주제만 넣으면 썸네일 문구·제목·상단 고정 제목·내레이션 대본·고정 댓글·설명란을
       한 세트로 뽑고, 도파민 검수 점수와 유튜브 클립 후보까지 함께 보여 준다.
     · API 키는 Supabase Secrets 에만 있고 브라우저로 오지 않는다(피클 토큰 0).
     · 결과는 이 기기 localStorage 에만 남는다(서버·DB 로 보내지 않음).
     ─────────────────────────────────────────────────────────────── */
  var SS_STORE = 'pickle-meeting-room.shorts-studio.v2';
  var SS_STORE_OLD = 'pickle-meeting-room.shorts-studio.v1';
  var SS_ROOM_ID = '11111111-1111-4111-8111-111111111111';   /* # 비서-통합-회의실 */
  var SS_DRIVE = 'https://drive.google.com/drive/folders/1hrK0h2ZKoFS2iBwsjnesNY4oP519mI08';
  var SS_CONVERTER = 'https://cnvmp3.com/v55';
  var SS_CONVERTER2 = 'https://9convert.org/youtube-to-mp4/';
  /* 🌐 플랫폼별 무료 다운로드 도우미 — 카드에서 바로 열어 MP4를 받고 📤 폰에서 올리기로 넘긴다 */
  var SS_PF_DL = {
    youtube: { label: 'YouTube', flag: '▶️', a: 'cnvmp3', aUrl: SS_CONVERTER, b: '9convert', bUrl: SS_CONVERTER2 },
    instagram: { label: 'Instagram', flag: '📸', a: 'snapinsta', aUrl: 'https://snapinsta.app/', b: 'cobalt', bUrl: 'https://cobalt.tools/' },
    tiktok: { label: 'TikTok', flag: '🎵', a: 'snaptik', aUrl: 'https://snaptik.app/', b: 'cobalt', bUrl: 'https://cobalt.tools/' },
    x: { label: 'X', flag: '𝕏', a: 'cobalt', aUrl: 'https://cobalt.tools/', b: 'ssstwitter', bUrl: 'https://ssstwitter.com/' },
    facebook: { label: 'Facebook', flag: '📘', a: 'snapsave', aUrl: 'https://snapsave.app/', b: 'cobalt', bUrl: 'https://cobalt.tools/' },
    reddit: { label: 'Reddit', flag: '🟠', a: 'redditsave', aUrl: 'https://redditsave.com/', b: 'cobalt', bUrl: 'https://cobalt.tools/' },
    naver: { label: 'Naver', flag: '🟢', a: 'cobalt', aUrl: 'https://cobalt.tools/', b: 'savefrom', bUrl: 'https://ko.savefrom.net/' }
  };
  function ssPfKey(c) { return String((c && (c.platform || c.platformKey)) || 'youtube'); }
  function ssPfMeta(c) { return SS_PF_DL[ssPfKey(c)] || SS_PF_DL.youtube; }
  function ssPfIsYt(c) { return ssPfKey(c) === 'youtube'; }
  function ssPfBadge(c) {
    var m = ssPfMeta(c);
    return '<span class="ss-pf-badge pf-' + esc(ssPfKey(c)) + '">' + esc(m.flag + ' ' + m.label) + '</span>';
  }
  function ssPfDlHtml(c) {
    var m = ssPfMeta(c);
    var d = (c && c.downloader) || {};
    var aName = d.name || m.a;
    var aUrl = d.url || m.aUrl;
    var bName = d.name2 || m.b;
    var bUrl = d.url2 || m.bUrl;
    return '<a class="ss-mini" href="' + esc(aUrl) + '" target="_blank" rel="noopener">⬇ ' + esc(aName) + '</a>' +
      '<a class="ss-mini" href="' + esc(bUrl) + '" target="_blank" rel="noopener">⬇ ' + esc(bName) + '</a>';
  }
  /* 🧠 영상 직접 분석은 업로드·구간 시청·도파민 재작성까지 있어 길게 기다린다 */
  var SS_ANALYZE_TIMEOUT_MS = 200_000;
  var SS_TIMEOUT_MS = 120_000;  var SS_CLIP_TIMEOUT_MS = 75_000;
  var SS_CHANNELS = [
    { key: 'kr', flag: '🇰🇷', name: '별별해외이슈', hint: '한국어 · 25초 도파민', short: 'KR' },
    { key: 'jp', flag: '🗣', name: '엑스의 고백', hint: '한국어 · 40대 현실 고백', short: 'XG' },
    { key: 'sk', flag: '🎬', name: '숏까뜨', hint: '한국어 · 30~45초', short: 'SK' },
    { key: 'gt', flag: '📺', name: '방구석테레비', hint: '드라마 명장면', short: 'GT' }
  ];
  var shortsState = {
    open: false,
    channel: 'kr',
    skMode: 'rescene',
    topic: '',
    notes: '',
    /* 2단계(대본) 진행 */
    running: false,
    startedAt: 0,
    error: null,
    result: null,
    at: 0,
    missingNotion: false,
    /* 1단계(클립 후보) */
    clipsBusy: false,
    clipsError: null,
    candidates: [],
    clipsTopic: '',
    clipsNote: '',
    clipsAt: 0,
    clipsStartedAt: 0,
    selectedVideoId: '',
    /* 추천 주제 */
    ideas: [],
    ideasAt: 0,
    ideasBusy: false,
    ideasError: null,
    ideasProvider: '',
    ideasTried: 0,
    /* 이 목록이 어느 채널·모드 결과인지 (모드 바꾼 뒤 옛 결과가 섞이지 않게) */
    ideasKey: '',
    ideasReq: '',
    /* 3) 결과 바로 수정 — 항목별 고친 값(복사·회의실 보내기에 그대로 반영) */
    edits: {},
    editOpen: {},
    /* 4) 🔁 제목 다시 뽑기 — 지금까지 낸 제목(다음 요청에서 제외 목록으로 넘긴다) */
    titleHistory: [],
    retitleBusy: false,
    /* 5) 🎬 자동 영상 만들기 — 태블릿(8788) 직접 렌더 또는 GitHub Actions */
    render: { busy: false, mode: '', jobId: '', progress: 0, stage: '', runId: null, status: '', conclusion: '', htmlUrl: '', mp4Url: '', thumbUrl: '', bridgeVideoUrl: '', error: '', sourceUrl: '', startTime: '' },
    /* 5-0) 렌더 엔진 선택 — auto | tablet | github (기기에 남긴다) */
    renderMode: 'auto',
    /* 5-0a) ⚡ 인코딩 속도 프리셋 — hw | fast | qc | normal (태블릿 렌더 v1.4.0 · 기기에 남긴다) */
    renderSpeed: 'hw',
    /* 5-0b) 🧩 중단 캐시(base_cache) · 자막·제목만 교체(reuse_base) (기기에 남긴다) */
    baseCache: true,
    reuseBase: false,
    /* 5-0c) 🎙️ TTS 목소리 — 사용자가 채널별로 직접 고른 성우 { 채널: 음성ID }
       비어 있으면 엔진(render_shorts.py)의 채널 기본값(CHANNEL_VOICE)을 그대로 쓴다. */
    voices: {},
    /* 5-1) ✂️ 편집 패널 — 컷 구간 · 크롭/확대 · 원본 소리 (기기에 남긴다) */
    editPanel: { open: false, cuts: [], crop: { top: 0, bottom: 0, left: 0, right: 0 }, zoom: 1, orig: 0 },
    /* 5-1b) ✍️ 채팅에서 만든 대본 붙여넣기 칸 열림 여부 */
    pasteOpen: false,
    subsPasteOpen: false,
    /* 5-2) 🧠 올린 영상(드라이브)을 AI가 직접 보고 대본 짜기 */
    analyze: { busy: false, fileId: '', fileName: '', error: '', startedAt: 0 },
    /* 지금 대본용으로 고른 영상 파일 이름 (게이트 카드에 표시) */
    videoName: '',
    /* 6) 🚀 유튜브 예약 업로드 + 노션 등록 */
    publish: { open: false, busy: false, confirming: false, error: '', result: null, dry: null },
    titlesAt: 0,
    sending: false
  };
  var ssAbort = null;
  var ssClipAbort = null;
  var ssIdeasAbort = null;
  var ssIdeasSeq = 0;      /* 추천 주제 요청 번호 — 모드·채널을 바꾸면 옛 응답은 버린다 */
  var ssTitleAbort = null;
  var ssTickTimer = null;

  /* ── 🎼 AI 생성 BGM 단일 정본 (v3.12.54 · ai_bgm_pool.js + render/bgm/ai_music/manifest.json) ──
     쇼츠 제작실 <select id="ssRenderBgm"> 도 롱폼·케이스 404 와 같은 manifest 36곡(Lucky 7 제외)을 쓴다.
     필터 칩(전체 36 · 케이스 404 7 · 엑스의 고백·쇼츠 29) · 미리듣기 · ✂️ 자동 트림(auto_trim · loop_if_short · fade)까지 공용 헬퍼가 계산한다. */
  var ssBgmFilter = 'all';                          /* all | case404 | xgoback */
  var ssBgmTrimPref = { mode: 'auto', sec: '' };    /* auto | recommended | custom */
  var ssBgmPoolReady = false;
  function ssBgmPool() { return window.AiBgmPool || null; }
  function ssBgmFallbackList() {
    /* manifest fetch 전·실패 시에도 36곡 이름을 보여 주는 안전 목록 — SSBgmCredit.DEFAULT_TRACKS(36) 에서 만든다 */
    var out = [];
    try {
      var dt = (window.SSBgmCredit && window.SSBgmCredit.DEFAULT_TRACKS) || {};
      Object.keys(dt).forEach(function (id) {
        var name = (dt[id] && dt[id].name) ? dt[id].name : id;
        var group = String(id).indexOf('case404') >= 0 ? 'case404' : 'xgoback';
        out.push({ id: id, title: name, mood: '', seconds: 0, file: '', url: '', volume: 0,
          group: group, groupLabel: group === 'case404' ? '케이스 404' : '엑스의 고백·쇼츠' });
      });
    } catch (e) { /* ignore */ }
    return out;
  }
  function ssBgmLib() {
    var pool = ssBgmPool();
    var cached = (pool && pool.cached) ? pool.cached() : null;
    if (cached && cached.length) return cached;
    return ssBgmFallbackList();
  }
  function ssBgmCounts() {
    var pool = ssBgmPool();
    if (pool && pool.counts && ssBgmPoolReady) return pool.counts(ssBgmLib());
    var c = { all: 0, case404: 0, xgoback: 0 };
    ssBgmLib().forEach(function (t) { c.all++; if (t.group === 'case404') c.case404++; else c.xgoback++; });
    return c;
  }
  function ssBgmFiltered() {
    var list = ssBgmLib();
    if (ssBgmFilter === 'all') return list.slice();
    return list.filter(function (t) { return t.group === ssBgmFilter; });
  }
  function ssBgmById(id) {
    var list = ssBgmLib();
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }
  function ssBgmDuration(sec) {
    var pool = ssBgmPool();
    if (pool && pool.fmtDur) return pool.fmtDur(sec);
    var sv = Math.max(0, Math.round(Number(sec) || 0));
    return Math.floor(sv / 60) + ':' + ('0' + (sv % 60)).slice(-2);
  }
  function ssBgmTrimOpts() {
    return { shorts: true, videoSec: 40, mode: ssBgmTrimPref.mode || 'auto', startSec: Number(ssBgmTrimPref.sec) || 0 };
  }
  function ssBgmTrimObj(track) {
    var pool = ssBgmPool();
    var tr = track || null;
    if (!tr) {
      var selEl = document.getElementById('ssRenderBgm');
      tr = ssBgmById(selEl ? String(selEl.value || '') : '');
    }
    if (pool && pool.computeTrim) return pool.computeTrim(tr, ssBgmTrimOpts());
    return { auto_trim: true, start_sec: Number(ssBgmTrimPref.sec) || 0, duration_sec: 'auto', loop_if_short: true, fade_in: 0.3, fade_out: 0.8 };
  }
  function ssBgmTrimLineHtml(valBgm) {
    var pool = ssBgmPool();
    var tr = ssBgmById(valBgm || '');
    if (!tr) {
      return '✂️ <b>자동 트림</b> — BGM 을 고르면 영상 길이에 맞춰 자동 컷 · 짧으면 루프 · 페이드 in 0.3s / out 0.8s 가 적용됩니다.';
    }
    var txt = (pool && pool.trimText) ? pool.trimText(tr, ssBgmTrimOpts()) : (ssBgmDuration(tr.seconds) + ' → 영상 길이에 맞춰 자동 컷 · 짧으면 루프 · 페이드 in 0.3s / out 0.8s');
    return '✂️ <b>자동 트림</b> — ' + esc(txt);
  }
  function ssBgmChipsHtml() {
    var pool = ssBgmPool();
    if (pool && pool.chipHtml) return pool.chipHtml(ssBgmCounts(), ssBgmFilter, 'data-ss-bgm-chip');
    return '';
  }
  function ssBgmOptionsHtml(defBgm) {
    var list = ssBgmFiltered();
    var found = false;
    var aiHtml = list.map(function (t) {
      if (t.id === defBgm) found = true;
      var nm = t.title + (t.mood ? ' (' + String(t.mood).split(' · ')[0] + ')' : '');
      return '<option value="' + esc(t.id) + '"' + (t.id === defBgm ? ' selected' : '') + '>' +
        (t.group === 'case404' ? '🕵️ ' : '🎬 ') + esc(nm) + (t.seconds ? (' · ' + esc(ssBgmDuration(t.seconds))) : '') + '</option>';
    }).join('');
    /* 지금 고른 곡이 이 필터에 없어도 선택이 풀리지 않게 맨 위에 하나 끼워 둔다 */
    if (defBgm && defBgm.indexOf('ai_music_') === 0 && !found) {
      var cur = ssBgmById(defBgm);
      if (cur) aiHtml = '<option value="' + esc(cur.id) + '" selected>' + (cur.group === 'case404' ? '🕵️ ' : '🎬 ') + esc(cur.title) + ' · ' + esc(ssBgmDuration(cur.seconds)) + '</option>' + aiHtml;
    }
    return '<option value="auto"' + (defBgm === 'auto' ? ' selected' : '') + '>🎵 BGM 자동 선곡 (대본 분위기)</option>' +
      '<optgroup label="분위기로 고르기">' +
        '<option value="tension"' + (defBgm === 'tension' ? ' selected' : '') + '>😱 긴장 (어그로·사건)</option>' +
        '<option value="comic"' + (defBgm === 'comic' ? ' selected' : '') + '>😂 코믹 (황당·실수)</option>' +
        '<option value="emotional"' + (defBgm === 'emotional' ? ' selected' : '') + '>🥹 감동 (사연·눈물)</option>' +
        '<option value="trendy"' + (defBgm === 'trendy' ? ' selected' : '') + '>💃 트렌디 (연예·이슈)</option>' +
        '<option value="calm"' + (defBgm === 'calm' ? ' selected' : '') + '>🌙 잔잔 (정보·설명)</option>' +
      '</optgroup>' +
      '<optgroup label="🎵 AI 생성 BGM · 전체 ' + ssBgmCounts().all + '곡 (저작권 0)">' + aiHtml + '</optgroup>' +
      '<option value="none"' + (defBgm === 'none' ? ' selected' : '') + '>🔇 BGM 없음</option>';
  }
  function ssBgmTrimRowHtml(defBgm) {
    var tr = ssBgmById(defBgm || '');
    var pool = ssBgmPool();
    var rec = (tr && pool && pool.recommendedStart) ? pool.recommendedStart(tr) : 0;
    var mode = ssBgmTrimPref.mode || 'auto';
    var sec = ssBgmTrimPref.sec === '' ? '' : String(ssBgmTrimPref.sec);
    return '<div class="abp-trimrow" style="margin-top:2px">' +
      '<label>✂️ 시작 지점</label>' +
      '<button type="button" class="abp-trimbtn' + (mode === 'auto' ? ' on' : '') + '" data-ss-bgm-trim="auto" aria-pressed="' + (mode === 'auto') + '">자동 (0초)</button>' +
      '<button type="button" class="abp-trimbtn' + (mode === 'recommended' ? ' on' : '') + '" data-ss-bgm-trim="recommended" aria-pressed="' + (mode === 'recommended') + '">추천 구간 (' + ssBgmDuration(rec) + ')</button>' +
      '<button type="button" class="abp-trimbtn' + (mode === 'custom' ? ' on' : '') + '" data-ss-bgm-trim="custom" aria-pressed="' + (mode === 'custom') + '">직접 입력</button>' +
      '<input type="number" class="abp-trimsec" id="ssBgmTrimSec" min="0" step="1" placeholder="초" value="' + esc(sec) + '"' + (mode === 'custom' ? '' : ' disabled') + ' aria-label="BGM 시작 지점(초)" />' +
      '<span style="font-size:10.5px;opacity:.7">초</span>' +
    '</div>';
  }
  function ssBgmPlayLabel(defBgm) {
    var pool = ssBgmPool();
    return (pool && pool.playingId && pool.playingId() === defBgm) ? '⏸ 정지' : '▶ 미리듣기';
  }
  function ssBgmLoad() {
    var pool = ssBgmPool();
    if (!pool) return;
    if (pool.loadTrimPref) ssBgmTrimPref = pool.loadTrimPref('shorts');
    if (!ssBgmLoad._bound && pool.onPreview) {
      ssBgmLoad._bound = true;
      pool.onPreview(function () { ssPaintBgmPlay(); });
    }
    if (!pool.load) return;
    pool.load({}).then(function (list) {
      if (list && list.length) {
        ssBgmPoolReady = true;
        ssBgmRefreshUi();
      }
    });
  }
  /* 다시 그리지 않고 BGM 칸만 갱신 — URL 입력·다른 선택칸이 날아가지 않게 */
  function ssBgmRefreshUi() {
    var sel = document.getElementById('ssRenderBgm');
    if (sel) {
      var cur = String(sel.value || 'auto');
      sel.innerHTML = ssBgmOptionsHtml(cur);
      if (sel.value !== cur) { try { sel.value = cur; } catch (e) { /* ignore */ } }
    }
    var chips = document.getElementById('ssBgmChips');
    if (chips) chips.innerHTML = ssBgmChipsHtml();
    var line = document.getElementById('ssBgmTrimLine');
    if (line) line.innerHTML = ssBgmTrimLineHtml(sel ? sel.value : 'auto');
    var row = document.getElementById('ssBgmTrimRow');
    if (row) row.innerHTML = ssBgmTrimRowHtml(sel ? sel.value : 'auto');
    ssPaintBgmPlay();
  }
  function ssPaintBgmPlay() {
    var btn = document.getElementById('ssBgmPlayBtn');
    if (!btn) return;
    var sel = document.getElementById('ssRenderBgm');
    var val = sel ? String(sel.value || 'auto') : 'auto';
    var tr = ssBgmById(val);
    if (!tr || !tr.url) { btn.disabled = true; btn.textContent = '▶ 미리듣기'; return; }
    btn.disabled = false;
    btn.textContent = ssBgmPlayLabel(val);
  }

  function ssBusy() {
    return !!(shortsState.running || shortsState.clipsBusy || shortsState.retitleBusy || (shortsState.analyze && shortsState.analyze.busy));
  }

  function ssChannel(key) {
    return SS_CHANNELS.filter(function (c) { return c.key === key; })[0] || SS_CHANNELS[0];
  }
  function ssChannelLabel(key) {
    var c = ssChannel(key);
    return c.flag + ' ' + c.name;
  }
  /* 화면용 — 국기 이모지는 윈도우에서 KR/JP 글자로 보여 이미지로 바꾼다(flagHTML) */
  function ssLabelHtml(key) {
    var c = ssChannel(key);
    return flagHTML(c.flag) + ' ' + esc(c.name);
  }
  function ssLoad() {
    var raw = null;
    try { raw = localStorage.getItem(SS_STORE) || localStorage.getItem(SS_STORE_OLD); } catch (e) { raw = null; }
    if (!raw) return;
    try {
      var d = JSON.parse(raw) || {};
      shortsState.channel = ssChannel(d.channel).key;
      shortsState.skMode = d.skMode === 'general' ? 'general' : 'rescene';
      shortsState.topic = String(d.topic || '');
      shortsState.notes = String(d.notes || '');
      shortsState.result = d.result && typeof d.result === 'object' ? d.result : null;
      shortsState.at = Number(d.at) || 0;
      shortsState.candidates = Array.isArray(d.candidates) ? d.candidates : [];
      shortsState.clipsTopic = String(d.clipsTopic || '');
      shortsState.clipsNote = String(d.clipsNote || '');
      shortsState.clipsAt = Number(d.clipsAt) || 0;
      shortsState.selectedVideoId = String(d.selectedVideoId || '');
      shortsState.ideas = Array.isArray(d.ideas) ? d.ideas : [];
      shortsState.ideasAt = Number(d.ideasAt) || 0;
      shortsState.ideasProvider = String(d.ideasProvider || '');
      shortsState.ideasKey = String(d.ideasKey || '');
      shortsState.videoName = String(d.videoName || '');
      shortsState.edits = (d.edits && typeof d.edits === 'object') ? d.edits : {};
      shortsState.editOpen = (d.editOpen && typeof d.editOpen === 'object') ? d.editOpen : {};
      shortsState.titleHistory = Array.isArray(d.titleHistory) ? d.titleHistory.filter(function (x) { return typeof x === 'string' && x; }) : [];
      shortsState.titlesAt = Number(d.titlesAt) || 0;
      if (d.editPanel && typeof d.editPanel === 'object') {
        var epIn = d.editPanel;
        shortsState.editPanel = {
          open: !!epIn.open,
          cuts: Array.isArray(epIn.cuts) ? epIn.cuts.map(function (c) {
            c = c || {};
            return { start: String(c.start || ''), end: String(c.end || ''), volume: (c.volume === 0 || c.volume) ? String(c.volume) : '' };
          }) : [],
          crop: {
            top: Number(epIn.crop && epIn.crop.top) || 0,
            bottom: Number(epIn.crop && epIn.crop.bottom) || 0,
            left: Number(epIn.crop && epIn.crop.left) || 0,
            right: Number(epIn.crop && epIn.crop.right) || 0
          },
          zoom: Number(epIn.zoom) || 1,
          orig: (epIn.orig == null ? 0 : Number(epIn.orig)) || 0
        };
      }
      if (d.render && typeof d.render === 'object') {
        shortsState.render = {
          busy: false,
          mode: String(d.render.mode || ''),
          jobId: String(d.render.jobId || ''),
          progress: Number(d.render.progress) || 0,
          stage: '',
          runId: d.render.runId || null,
          status: String(d.render.status || ''),
          conclusion: String(d.render.conclusion || ''),
          htmlUrl: String(d.render.htmlUrl || ''),
          mp4Url: String(d.render.mp4Url || ''),
          thumbUrl: String(d.render.thumbUrl || ''),
          bridgeVideoUrl: String(d.render.bridgeVideoUrl || ''),
          error: '',
          sourceUrl: String(d.render.sourceUrl || ''),
          startTime: String(d.render.startTime || ''),
          speed: String(d.render.speed || ''),
          baseCache: !!d.render.baseCache,
          reuseBase: !!d.render.reuseBase
        };
        /* 태블릿 렌더가 아직 돌고 있었으면 이어서 진행률을 본다 */
        if (shortsState.render.mode === 'tablet' && shortsState.render.jobId && !shortsState.render.mp4Url) {
          shortsState.render.busy = true;
          shortsState.render.status = shortsState.render.status || 'running';
          setTimeout(function () { ssPollTablet(shortsState.render.jobId); }, 1200);
        }
      }
      if (d.renderMode === 'tablet' || d.renderMode === 'github' || d.renderMode === 'auto') {
        shortsState.renderMode = d.renderMode;
      }
      if (d.renderSpeed === 'hw' || d.renderSpeed === 'fast' || d.renderSpeed === 'qc' || d.renderSpeed === 'normal') {
        shortsState.renderSpeed = d.renderSpeed;
      }
      if (typeof d.baseCache === 'boolean') shortsState.baseCache = d.baseCache;
      if (typeof d.reuseBase === 'boolean') shortsState.reuseBase = d.reuseBase;
      /* 🎙️ 채널별로 직접 고른 목소리만 복원 — 목록에 없는 값(지운 음성·깨진 값)은 버린다 */
      shortsState.voices = {};
      if (d.voices && typeof d.voices === 'object') {
        Object.keys(d.voices).forEach(function (ch) {
          var vid = String(d.voices[ch] || '');
          if (ssVoiceById(vid)) shortsState.voices[String(ch)] = vid;
        });
      }
      /* 저장된 후보가 다른 채널 것이면 버린다 */
      if (shortsState.candidates.length && d.candidatesChannel && d.candidatesChannel !== shortsState.channel) {
        shortsState.candidates = [];
        shortsState.selectedVideoId = '';
      }
    } catch (e) { /* 깨진 저장값은 무시 */ }
  }
  var ssSaveTimer = null;
  function ssSaveSoon() {
    clearTimeout(ssSaveTimer);
    ssSaveTimer = setTimeout(ssSave, 400);
  }
  function ssSave() {
    try {
      localStorage.setItem(SS_STORE, JSON.stringify({
        channel: shortsState.channel,
        skMode: shortsState.skMode,
        topic: shortsState.topic,
        notes: shortsState.notes,
        result: shortsState.result,
        at: shortsState.at,
        candidates: shortsState.candidates,
        candidatesChannel: shortsState.channel,
        clipsTopic: shortsState.clipsTopic,
        clipsNote: shortsState.clipsNote,
        clipsAt: shortsState.clipsAt,
        selectedVideoId: shortsState.selectedVideoId,
        ideas: shortsState.ideas,
        ideasAt: shortsState.ideasAt,
        ideasProvider: shortsState.ideasProvider,
        ideasKey: shortsState.ideasKey,
        videoName: shortsState.videoName,
        edits: shortsState.edits,
        editOpen: shortsState.editOpen,
        titleHistory: shortsState.titleHistory,
        titlesAt: shortsState.titlesAt,
        editPanel: shortsState.editPanel,
        renderMode: shortsState.renderMode || 'auto',
        renderSpeed: shortsState.renderSpeed || 'hw',
        baseCache: shortsState.baseCache !== false,
        reuseBase: !!shortsState.reuseBase,
        voices: shortsState.voices || {},
        render: shortsState.render ? {
          mode: shortsState.render.mode || '',
          jobId: shortsState.render.jobId || '',
          progress: shortsState.render.progress || 0,
          runId: shortsState.render.runId || null,
          status: shortsState.render.status || '',
          conclusion: shortsState.render.conclusion || '',
          htmlUrl: shortsState.render.htmlUrl || '',
          mp4Url: shortsState.render.mp4Url || '',
          thumbUrl: shortsState.render.thumbUrl || '',
          bridgeVideoUrl: shortsState.render.bridgeVideoUrl || '',
          sourceUrl: shortsState.render.sourceUrl || '',
          startTime: shortsState.render.startTime || '',
          speed: shortsState.render.speed || '',
          baseCache: !!shortsState.render.baseCache,
          reuseBase: !!shortsState.render.reuseBase
        } : null
      }));
    } catch (e) { /* 저장 실패는 조용히 */ }
  }

  /* ── 🎤 음성 입력 (Web Speech API · ko-KR) ────────────────────
     주제/소재·참고 메모 칸의 마이크 버튼. 누르면 듣기 시작, 다시 누르면 정지.
     인식 결과는 기존 글 뒤에 자연스럽게 이어 붙이고, 듣는 동안에는 중간 결과를
     입력칸에 미리 보여 준다(interimResults). */
  var ssVoice = { rec: null, field: '', base: '', listening: false };

  function ssVoiceInputId(field) { return field === 'notes' ? 'ssNotes' : 'ssTopic'; }
  function ssVoiceLimit(field) { return field === 'notes' ? 2000 : 500; }
  function ssVoiceSupported() {
    return !!(window.SpeechRecognition || window.webkitSpeechRecognition);
  }
  function ssVoiceJoin(base, add) {
    var a = String(add || '').replace(/^\s+|\s+$/g, '');
    if (!a) return base;
    if (!base) return a;
    return /\s$/.test(base) ? base + a : base + ' ' + a;
  }
  function ssMicBtn(field, label, disabled) {
    var on = ssVoice.listening && ssVoice.field === field;
    return '<button type="button" class="ss-mic' + (on ? ' listening' : '') + '" data-ss="mic:' + field + '"' +
      ' aria-pressed="' + (on ? 'true' : 'false') + '" aria-label="' + esc(label) + '"' +
      ' title="' + esc(on ? '음성 입력 정지' : label) + '"' + (disabled ? ' disabled' : '') + '>' +
      '<span class="ss-mic-ico" aria-hidden="true">🎤</span>' +
      '<span class="ss-mic-dot" aria-hidden="true"></span></button>';
  }
  function ssMicHint(field) {
    return '<span class="ss-mic-hint" id="ssMicHint-' + field + '" hidden>' +
      '<span class="ss-mic-dot" aria-hidden="true"></span> 듣는 중… 말한 내용이 입력칸에 그대로 들어갑니다 · ' +
      '<b>🎤 다시 누르면 정지</b></span>';
  }
  function ssVoiceSetUI() {
    ['topic', 'notes'].forEach(function (f) {
      var on = ssVoice.listening && ssVoice.field === f;
      var input = document.getElementById(ssVoiceInputId(f));
      var row = input && input.parentNode;
      if (row && row.classList) row.classList.toggle('listening', on);
      var hint = document.getElementById('ssMicHint-' + f);
      if (hint) hint.hidden = !on;
    });
    var btns = document.querySelectorAll('.ss-mic');
    for (var i = 0; i < btns.length; i++) {
      var b = btns[i];
      var hit = ssVoice.listening && b.getAttribute('data-ss') === 'mic:' + ssVoice.field;
      b.classList.toggle('listening', hit);
      b.setAttribute('aria-pressed', hit ? 'true' : 'false');
      if (!b.disabled) b.title = hit ? '음성 입력 정지' : '말해서 입력하기';
    }
  }
  function ssVoicePaint(base, interim) {
    var field = ssVoice.field;
    var input = document.getElementById(ssVoiceInputId(field));
    if (!input) return;
    var text = base + (interim ? ((base && !/\s$/.test(base) ? ' ' : '') + interim) : '');
    var lim = ssVoiceLimit(field);
    if (text.length > lim) text = text.slice(0, lim);
    input.value = text;
    try { input.scrollTop = input.scrollHeight; } catch (e) { /* ignore */ }
    if (field === 'notes') shortsState.notes = text;
    else shortsState.topic = text;
  }
  function ssVoiceCommit() {
    var field = ssVoice.field;
    var el = document.getElementById(ssVoiceInputId(field));
    if (!el) return;
    el.value = ssVoice.base.slice(0, ssVoiceLimit(field));
    if (field === 'notes') shortsState.notes = el.value;
    else shortsState.topic = el.value;
  }
  function ssVoiceFail(code) {
    var msg;
    if (code === 'not-allowed' || code === 'service-not-allowed') {
      msg = '마이크 권한이 막혀 있습니다. 주소창 옆 자물쇠(사이트 설정)에서 마이크를 허용한 뒤 다시 눌러 주세요.';
    } else if (code === 'audio-capture') {
      msg = '마이크를 찾지 못했습니다. 마이크가 연결돼 있는지 확인해 주세요.';
    } else if (code === 'no-speech') {
      msg = '아무 소리도 들리지 않았습니다. 🎤 를 다시 누르고 조금 크게 말해 주세요.';
    } else if (code === 'network') {
      msg = '음성 인식 서버에 연결하지 못했습니다. 인터넷 연결을 확인한 뒤 다시 눌러 주세요.';
    } else if (code === 'aborted') {
      msg = '음성 입력을 멈췄습니다.';
    } else {
      msg = '음성 인식을 하지 못했습니다. 잠시 뒤 🎤 를 다시 눌러 주세요.';
    }
    toast(msg);
  }
  function ssVoiceStart(field) {
    var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      toast('이 브라우저는 음성 입력을 지원하지 않습니다. 크롬·엣지에서 열어 주세요.');
      return;
    }
    var input = document.getElementById(ssVoiceInputId(field));
    var rec = new SR();
    ssVoice.rec = rec;
    ssVoice.field = field;
    ssVoice.base = input ? String(input.value || '') : '';
    ssVoice.listening = true;
    rec.lang = 'ko-KR';
    rec.interimResults = true;
    rec.continuous = true;
    rec.maxAlternatives = 1;
    rec.onresult = function (e) {
      var finals = '', interims = '';
      var from = typeof e.resultIndex === 'number' ? e.resultIndex : 0;
      for (var i = from; i < e.results.length; i++) {
        var r = e.results[i];
        var t = (r && r[0] && r[0].transcript) || '';
        if (r && r.isFinal) finals += t;
        else interims += t;
      }
      if (finals) {
        ssVoice.base = ssVoiceJoin(ssVoice.base, finals);
        ssSaveSoon();
      }
      ssVoicePaint(ssVoice.base, interims);
    };
    rec.onerror = function (e) { ssVoiceFail((e && e.error) || ''); };
    rec.onend = function () {
      if (ssVoice.rec !== rec) return;
      ssVoice.rec = null;
      ssVoice.listening = false;
      ssVoiceCommit();
      ssVoiceSetUI();
      ssSaveSoon();
    };
    try {
      rec.start();
    } catch (err) {
      ssVoice.rec = null;
      ssVoice.listening = false;
      ssVoiceSetUI();
      toast('마이크를 시작하지 못했습니다. 잠시 뒤 다시 눌러 주세요.');
      return;
    }
    ssVoiceSetUI();
    toast('듣는 중… 다 말한 뒤 🎤 를 다시 누르면 멈춥니다.');
  }
  function ssVoiceStop(quiet) {
    var rec = ssVoice.rec;
    ssVoice.rec = null;
    ssVoice.listening = false;
    /* 정지할 때는 아직 확정되지 않은 중간 결과를 버리고 확정된 글만 남긴다 */
    ssVoiceCommit();
    if (rec) { try { rec.stop(); } catch (e) { /* ignore */ } }
    ssVoiceSetUI();
    ssSaveSoon();
    if (!quiet) toast('음성 입력을 멈췄습니다. 이어서 입력하려면 🎤 를 다시 누르세요.');
  }
  function ssVoiceToggle(field) {
    if (ssBusy()) { toast('만드는 중에는 음성 입력을 쓸 수 없습니다.'); return; }
    if (!ssVoiceSupported()) {
      toast('이 브라우저는 음성 입력을 지원하지 않습니다. 크롬·엣지(안드로이드는 크롬)에서 열어 주세요.');
      return;
    }
    if (ssVoice.listening) {
      if (ssVoice.field === field) { ssVoiceStop(); return; }
      ssVoiceStop(true);
      /* 앞 인식기를 닫은 뒤 다음 칸을 연다(마이크는 한 번에 하나만) */
      setTimeout(function () { ssVoiceStart(field); }, 260);
      return;
    }
    ssVoiceStart(field);
  }

  function ssClock(ts) {
    if (!ts) return '—';
    var d = new Date(ts);
    return (d.getMonth() + 1) + '/' + d.getDate() + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }
  /* ── 🔥 추천 주제 · 🎞️ 클립 후보 ─────────────────────────── */
  function ssFmtNum(n) {
    var v = Number(n) || 0;
    if (v >= 100000000) return (Math.round(v / 10000000) / 10) + '억';
    if (v >= 10000) return (Math.round(v / 1000) / 10) + '만';
    if (v >= 1000) return (Math.round(v / 100) / 10) + '천';
    return String(v);
  }
  function ssDurText(sec) {
    var s = Number(sec) || 0;
    if (s <= 0) return '';
    var h = Math.floor(s / 3600);
    var m = Math.floor((s % 3600) / 60);
    var r = s % 60;
    return h ? (h + ':' + pad2(m) + ':' + pad2(r)) : (m + ':' + pad2(r));
  }
  function ssAgo(iso) {
    var t = new Date(String(iso || '')).getTime();
    if (!t || isNaN(t)) return '';
    var days = Math.floor((Date.now() - t) / 86400000);
    if (days <= 0) return '오늘';
    if (days === 1) return '어제';
    if (days < 30) return days + '일 전';
    if (days < 365) return Math.floor(days / 30) + '개월 전';
    return Math.floor(days / 365) + '년 전';
  }
  /* 다른 플랫폼(인스타·틱톡·X·페북·레딧·네이버) 영상 — 다운로더를 열고 📤 올리기로 안내 */
  function ssOpenDownload(c) {
    var d = (c && c.downloader) || {};
    var m = ssPfMeta(c);
    var url = d.url || m.aUrl;
    try { window.open(url, '_blank', 'noopener'); } catch (e) { /* 팝업 막히면 아래에서 다시 안내 */ }
    toast('⬇ ' + ((d.name || m.a) + '에서 MP4로 받은 뒤 ') + '📤 폰에서 영상 올리기 를 눌러 주세요 — 파일을 올려야 대본을 짭니다.');
    var up = document.getElementById('ssVideoGate') || document.getElementById('ssScroll');
    if (up && up.scrollIntoView) { try { up.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e2) { /* 무시 */ } }
  }

  function ssPickCard(key) {
    var c = ssClipById(key);
    if (!c) { toast('그 영상 정보를 찾지 못했습니다. 다시 찾기를 눌러 주세요.'); return; }
    shortsState.selectedVideoId = String(c.videoId || c.url || key);
    shortsState.result = null;
    ssSave();
    renderShortsRoom();
    /* 예전엔 여기서 바로 대본을 썼다(영상 파일 없이) — 이제는 영상 올리기 게이트로 보낸다 */
    if (!ssPfIsYt(c)) ssOpenDownload(c);
    ssOpenVideoGate();
  }

  /* 영상 업로드·선택 화면으로 데려간다 — 대본은 영상 파일이 있어야만 쓴다 */
  function ssOpenVideoGate(c) {
    if (c && (c.titleKo || c.title)) shortsState.pickTitle = String(c.titleKo || c.title);
    var dl = shortsState.driveList || {};
    if (!dl.open || !(dl.files && dl.files.length)) ssLoadDriveList();
    else renderShortsRoom();
    setTimeout(function () {
      var gate = document.getElementById('ssVideoGate');
      if (gate && gate.scrollIntoView) { try { gate.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) { /* ignore */ } }
    }, 60);
    toast('📤 영상 파일을 먼저 올려 주세요 — 올리면 AI가 그 영상을 직접 보고 대본을 씁니다');
  }
  function ssClipById(id) {
    if (!id) return null;
    return (shortsState.candidates || []).filter(function (c) { return c && (c.videoId === id || c.url === id || c.watchUrl === id); })[0] || null;
  }

  /* 추천 주제 카드 → 실제 영상 카드(클립 후보 목록과 같은 모양으로 맞춘다) */
  function ssIdeaClipCard(it) {
    var id = String((it && it.videoId) || '');
    var url = (it && (it.videoUrl || it.url)) || ('https://www.youtube.com/watch?v=' + id);
    return {
      videoId: id,
      platform: (it && it.platform) || 'youtube',
      platformLabel: (it && it.platformLabel) || 'YouTube',
      platformFlag: (it && it.platformFlag) || '▶️',
      url: url,
      watchUrl: url,
      title: (it && (it.videoTitle || it.title)) || '',
      titleKo: (it && it.videoTitleKo) || '',
      summaryKo: (it && (it.videoSummary || it.angle)) || '',
      channelTitle: (it && it.channelTitle) || '',
      thumbnail: (it && it.thumbnail) || (id ? 'https://i.ytimg.com/vi/' + id + '/mqdefault.jpg' : ''),
      thumbnailHq: (it && it.thumbnail) || (id ? 'https://i.ytimg.com/vi/' + id + '/hqdefault.jpg' : ''),
      viewCount: Number((it && it.viewCount) || 0),
      durationSec: (it && it.durationSec) || null,
      durationText: (it && it.durationText) || '',
      publishedAt: (it && it.publishedAt) || '',
      downloader: (it && it.downloader) || null,
      source: 'idea'
    };
  }

  function ssIdeasHtml() {
    var out = [];
    var ideas = shortsState.ideas || [];
    out.push('<section class="ss-card ss-ideas" aria-live="polite">');
    out.push('<div class="ss-card-head"><h3>🔥 오늘의 추천 주제 <small>' + ssLabelHtml(shortsState.channel) +
      (shortsState.channel === 'sk' ? ' · ' + ssModeLabel() : '') +
      (ideas.length && shortsState.ideasProvider ? ' · ' + esc(shortsState.ideasProvider) : '') + '</small></h3>' +
      '<button type="button" class="ss-mini strong" data-ss="ideas"' + (shortsState.ideasBusy ? ' disabled' : '') + '>' +
      (shortsState.ideasBusy ? '뽑는 중…' : '🔄 다른 주제 뽑기') + '</button></div>');
    out.push('<p class="ss-note">이미 올린 쇼츠는 빼고, <b>유튜브·인스타·X·틱톡·페북·레딧·네이버에서 실제 영상을 먼저 찾아</b> 그 영상 내용으로 골랐습니다. 카드를 고르면 <b>📤 영상 올리기</b>로 이어지고, <b>영상 파일을 올린 뒤에만</b> AI가 그 영상을 직접 보고 대본을 씁니다(파일 없이는 대본을 짜지 않습니다).</p>');
    if (shortsState.ideasError) {
      out.push('<p class="ss-note warn">' + esc(shortsState.ideasError) + '</p>');
    }
    /* 모드를 바꿨는데 예전 모드 목록이 남아 있으면 섞이지 않게 표시하고 다시 뽑게 한다 */
    if (ideas.length && shortsState.ideasKey && shortsState.ideasKey !== ssIdeasKey()) {
      out.push('<p class="ss-note warn">⚠️ 아래 목록은 <b>' + esc(ssIdeasKeyLabel(shortsState.ideasKey)) +
        '</b> 기준입니다. 지금 모드는 <b>' + esc(ssModeLabel()) + '</b> — <b>🔄 다른 주제 뽑기</b>를 눌러 다시 뽑아 주세요.</p>');
    }
    if (shortsState.ideasBusy && !ideas.length) {
      out.push('<p class="ss-note">유튜브+전 플랫폼에서 실제 영상을 찾고 그 영상 기준으로 주제를 뽑는 중… 보통 10~25초</p>');
    } else if (!ideas.length && !shortsState.ideasError) {
      out.push('<p class="ss-note">추천 주제를 아직 못 뽑았습니다 — <b>🔄 다른 주제 뽑기</b>를 눌러 주세요.</p>');
    }
    if (ideas.length) {
      out.push('<div class="ss-idea-list">' + ideas.map(function (it, i) {
        var linked = !!(it.videoId || it.videoUrl);
        return '<button type="button" class="ss-idea' + (linked ? ' linked' : '') + '" data-ss="idea:' + i + '"' + (ssBusy() ? ' disabled' : '') + '>' +
          (linked && it.thumbnail ? '<img class="ss-idea-thumb" src="' + esc(it.thumbnail) + '" alt="" loading="lazy" referrerpolicy="no-referrer">' : '') +
          '<span class="ss-idea-body">' +
          (linked ? ssPfBadge(it) : '') +
          '<b>' + esc(it.title || '') + '</b>' +
          (it.angle ? '<span>' + esc(it.angle) + '</span>' : '') +
          (linked
            ? '<small>🎞 ' + esc(it.videoTitleKo || it.videoTitle || '') +
              (it.durationText ? ' · ' + esc(it.durationText) : '') +
              (it.viewCount ? ' · 조회 ' + ssFmtNum(it.viewCount) : '') + '</small>'
            : (it.keywords ? '<small>🔎 ' + esc(it.keywords) + '</small>' : '')) +
          '</span></button>';
      }).join('') + '</div>');
    }
    out.push('</section>');
    return out.join('');
  }

  /* 📤 대본 게이트 — 영상 파일이 없으면 대본을 짜지 않는다.
     결과가 없을 때는 항상 이 카드를 띄워 '폰에서 올리기 / 드라이브 최신 영상 고르기'로
     안내하고, 파일이 골라진 뒤에만 🧠 영상 직접 분석(대본) 버튼이 열린다. */
  function ssVideoGateHtml() {
    if (shortsState.result) return '';
    var dl = shortsState.driveList || {};
    var an = shortsState.analyze || {};
    var rnd = shortsState.render || {};
    var vid = ssUploadedVideoId();
    var body = '';
    if (dl.busy) body = '<p class="ss-note">⏳ 구글 드라이브 쇼츠 업로드함 불러오는 중…</p>';
    else if (dl.files && dl.files.length) {
      body = '<p class="ss-note"><b>쇼츠 업로드함</b> 최신 영상 — 누르면 그 영상으로 대본을 씁니다.</p>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap">' + dl.files.slice(0, 10).map(function (f) {
          var mb = f.size ? (' (' + (Number(f.size) / 1048576).toFixed(1) + 'MB)') : '';
          var active = (vid === f.id);
          return '<button type="button" class="ss-mini' + (active ? ' strong' : '') + '" data-ss="drive_pick" data-id="' + esc(f.id) + '" data-name="' + esc(f.name || '') + '">' +
            (active ? '✅ ' : '🎬 ') + esc((f.name || '영상').slice(0, 34)) + esc(mb) + '</button>';
        }).join('') + '</div>';
    } else if (dl.error) {
      body = '<p class="ss-note warn">❌ ' + esc(dl.error) + ' — 📁 드라이브 최신 영상 고르기로 다시 불러와 주세요.</p>';
    } else if (dl.open) {
      body = '<p class="ss-note">쇼츠 업로드함에 올라간 영상 파일이 아직 없어요. 📤 폰에서 영상 올리기로 먼저 올려 주세요.</p>';
    }
    return '<section class="ss-card ss-gate" id="ssVideoGate">' +
      '<div class="ss-card-head"><h3>📤 대본은 영상 파일을 올려야 짜요</h3>' +
        '<button type="button" class="ss-mini primary" data-ss="analyze_video"' + (an.busy || !vid ? ' disabled' : '') + '>' +
          (an.busy ? '🧠 영상 보는 중…' : '🧠 이 영상 보고 대본 짜기') + '</button></div>' +
      '<p class="ss-note">제목·설명만으로는 대본을 짜지 않습니다. <b>영상 파일을 올리면 AI가 화면·소리를 직접 보고</b> 도파민 검수까지 통과한 대본·제목·자막·추천 시작 시간을 만듭니다.</p>' +
      '<div class="ai-actions" style="margin:8px 0">' +
        '<button type="button" class="ai-btn primary" data-ss="drive_upload"' + (rnd.uploading ? ' disabled' : '') + '>' +
          (rnd.uploading ? '⏳ 올리는 중…' : '📤 폰에서 영상 올리기') + '</button>' +
        '<button type="button" class="ai-btn ghost" data-ss="drive_list"' + (dl.busy ? ' disabled' : '') + '>' +
          (dl.busy ? '⏳ 불러오는 중…' : '📁 드라이브 최신 영상 고르기') + '</button>' +
      '</div>' +
      (vid
        ? '<p class="ss-ok">✅ 고른 영상 파일: <b>' + esc(shortsState.videoName || ('드라이브 영상(끝자리 ' + vid.slice(-6) + ')')) + '</b> — 🧠 이 영상 보고 대본 짜기를 누르면 바로 대본을 씁니다.</p>'
        : '<p class="ss-note">아직 고른 영상 파일이 없습니다 — 위 버튼으로 올리거나 골라 주세요.</p>') +
      body +
      (an.busy ? '<p class="ss-note">🧠 AI가 영상 화면과 소리를 직접 보는 중… 보통 40~90초. 끝나면 시작 시간까지 자동으로 넣습니다.</p>' : '') +
      (an.error ? '<p class="ss-note warn">❌ ' + esc(an.error) + '</p>' : '') +
      (rnd.error ? '<p class="ss-note warn">❌ ' + esc(rnd.error) + '</p>' : '') +
      '</section>';
  }

  function ssCandidatesHtml() {
    var list = shortsState.candidates || [];
    if (!list.length && !shortsState.clipsBusy && !shortsState.clipsError) return '';
    var out = [];
    out.push('<section class="ss-card ss-clips" id="ssClips" aria-live="polite">');
    out.push('<div class="ss-card-head"><h3>🎞️ 실제 클립 후보 ' +
      (list.length ? '<small>' + list.length + '개 · ' + esc(shortsState.clipsTopic || '') + '</small>' : '') + '</h3>' +
      '</div>');
    if (shortsState.clipsBusy) {
      out.push('<p class="ss-note">유튜브 + 인스타·X·틱톡·페북·레딧·네이버에서 실제 클립을 찾고 있어요… 보통 5~12초</p>');
    }
    if (shortsState.clipsError) {
      out.push('<p class="ss-note warn">' + esc(shortsState.clipsError) + '</p>');
    }
    if (list.length) {
      out.push('<p class="ss-note">카드를 고르면 <b>영상 올리기</b>로 이어집니다. <b>MP4를 받아 📤 폰에서 올리면</b> AI가 그 영상을 직접 보고(화면+소리) 대본을 씁니다 — 파일 없이 제목만으로는 대본을 짜지 않습니다.</p>');
      out.push('<div class="ss-clip-grid">' + list.map(function (c) {
        var key = String(c.videoId || c.url || c.watchUrl || '');
        var on = !!key && (shortsState.selectedVideoId === key || (!!c.videoId && shortsState.selectedVideoId === c.videoId));
        var title = c.titleKo || c.title || '';
        var sub = c.summaryKo || c.description || '';
        var isYt = ssPfIsYt(c);
        return '<article class="ss-clip-card' + (on ? ' selected' : '') + '" data-ss="pick:' + esc(key) + '" role="button" tabindex="0" aria-pressed="' + (on ? 'true' : 'false') + '">' +
          '<div class="ss-clip-thumb">' +
          (c.thumbnail
            ? '<img src="' + esc(c.thumbnail) + '" alt="" loading="lazy" referrerpolicy="no-referrer">'
            : '<span class="ss-clip-noimg" aria-hidden="true">' + esc(ssPfMeta(c).flag) + '</span>') +
          (c.durationText ? '<span class="ss-clip-dur">' + esc(c.durationText) + '</span>' : '') +
          ssPfBadge(c) +
          (c.source === 'direct' ? '<span class="ss-clip-badge">📌 직접 입력</span>' : '') +
          (c.source === 'idea' ? '<span class="ss-clip-badge">🎞 추천 영상</span>' : '') +
          (on ? '<span class="ss-clip-pick">✅ 선택됨</span>' : '') + '</div>' +
          '<div class="ss-clip-body">' +
          '<b>' + esc(title) + '</b>' +
          (c.titleKo && c.title && c.titleKo !== c.title ? '<small class="ss-clip-orig">' + esc(c.title) + '</small>' : '') +
          (sub ? '<p>' + esc(sub) + '</p>' : '') +
          '<small class="ss-clip-meta">' + esc(c.channelTitle || '') +
          (c.viewCount ? ' · 조회 ' + ssFmtNum(c.viewCount) : '') +
          (c.durationText ? ' · ' + esc(c.durationText) : '') +
          (c.publishedAt ? ' · ' + esc(ssAgo(c.publishedAt)) : '') + '</small><br>' +
          (isYt
            ? '<div class="ss-clip-acts">' +
              '<a class="ss-mini" href="' + esc(c.watchUrl || c.url || '') + '" target="_blank" rel="noopener" data-ss="open">▶ 원본</a>' +
              ssPfDlHtml(c) +
              '<button type="button" class="ss-mini strong" data-ss="pick:' + esc(key) + '"' + (ssBusy() ? ' disabled' : '') + '>' +
              (on ? '📤 영상 올려서 대본 짜기' : '📤 이 영상 올려서 대본') + '</button>' +
              '</div>'
            : '<div class="ss-clip-acts">' +
              '<a class="ss-mini" href="' + esc(c.watchUrl || c.url || '') + '" target="_blank" rel="noopener" data-ss="open">▶ 원본</a>' +
              ssPfDlHtml(c) +
              '<button type="button" class="ss-mini strong" data-ss="pick:' + esc(key) + '"' + (ssBusy() ? ' disabled' : '') + '>' +
              '⬇ 받고 📤 올려서 대본' + '</button>' +
              '</div>') +
          '</div></article>';
      }).join('') + '</div>');
      out.push('<p class="ss-note">영상 받는 순서 — <b>▶ 원본</b> 열기 → 카드의 <b>⬇ 다운로더</b>(유튜브 cnvmp3·9convert / 틱톡 snaptik / 인스타 snapinsta / 페북 snapsave / 레딧 redditsave / X·네이버 cobalt)로 MP4 저장 → <b>📤 폰에서 영상 올리기</b>. 올리면 AI가 <b>그 영상을 직접 보고(화면+소리)</b> 대본까지 이어서 씀니다.</p>');
    }
    out.push('</section>');
    return out.join('');
  }

  function ssSelectedCardHtml() {
    var sel = (shortsState.result && shortsState.result.selectedClip) || ssClipById(shortsState.selectedVideoId);
    if (!sel) return '';
    var caps = sel.captions || {};
    return '<section class="ss-card ss-selected">' +
      '<div class="ss-card-head"><h3>🎯 대본을 쓴 실제 영상</h3>' +
      '<button type="button" class="ss-mini" data-ss="copy:url:' + esc(sel.url || sel.watchUrl || '') + '">🔗 링크 복사</button></div>' +
      '<div class="ss-sel-row">' +
      ((sel.thumbnailHq || sel.thumbnail)
        ? '<img class="ss-sel-thumb" src="' + esc(sel.thumbnailHq || sel.thumbnail) + '" alt="" loading="lazy" referrerpolicy="no-referrer">'
        : '<span class="ss-sel-thumb" aria-hidden="true" style="display:flex;align-items:center;justify-content:center;font-size:26px">🎞</span>') +
      '<div class="ss-sel-body"><b>' + esc(sel.title || '') + '</b>' +
      '<small>' + esc(sel.channelTitle || '') + (sel.viewCount ? ' · 조회 ' + ssFmtNum(sel.viewCount) : '') +
      (sel.durationText ? ' · ' + esc(sel.durationText) : '') + '</small>' +
      '<small>' + (shortsState.result && shortsState.result.videoSeen ? '✅ 영상 직접 시청(화면+소리)' : (caps.ok ? '✅ 자막 읽음(' + esc(caps.lang || '') + ' · ' + ssFmtNum(caps.chars || 0) + '자)' : '📄 제목·설명만으로 씀')) + '</small>' +
      '<div class="ss-sel-acts"><a class="ss-mini" href="' + esc(sel.url || sel.watchUrl || '') + '" target="_blank" rel="noopener" data-ss="open">▶ 원본 보기</a>' +
      '<a class="ss-mini" href="' + esc(SS_CONVERTER) + '" target="_blank" rel="noopener">⬇ cnvmp3</a>' +
      '<a class="ss-mini" href="' + esc(SS_CONVERTER2) + '" target="_blank" rel="noopener">⬇ 9convert</a></div>' +
      '</div></div>' +
      (shortsState.result && shortsState.result.sourceNote ? '<p class="ss-note">' + esc(shortsState.result.sourceNote) + '</p>' : '') +
      '</section>';
  }

  function ssNotionStamp(result) {    var pages = (result && result.notion && result.notion.pages) || [];
    var master = pages.filter(function (p) { return p.name === 'master'; })[0] || pages[0];
    if (!master || !master.lastEdited) return '';
    var d = new Date(master.lastEdited);
    if (isNaN(d.getTime())) return '';
    return (d.getMonth() + 1) + '/' + d.getDate() + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }
  function ssMultiLine(text) {
    return esc(text || '').replace(/\n/g, '<br>');
  }

  /* ── 화면 HTML ─────────────────────────────────────────────── */
  function ssChannelsHtml() {
    var html = '<div class="ss-channels" role="group" aria-label="채널 선택">' +
      SS_CHANNELS.map(function (c) {
        var on = shortsState.channel === c.key;
        return '<button type="button" class="ss-ch" data-ss="ch:' + c.key + '" aria-pressed="' + (on ? 'true' : 'false') + '"' +
          (ssBusy() ? ' disabled' : '') + '>' +
          '<span class="ss-ch-flag" aria-hidden="true">' + flagHTML(c.flag) + '</span>' +
          '<b>' + esc(c.name) + '</b>' +
          '<small>' + esc(c.hint) + '</small></button>';
      }).join('') + '</div>';
    if (shortsState.channel === 'sk') {
      var isGen = shortsState.skMode === 'general';
      html += '<div class="ss-sk-modes" role="group" aria-label="숏까뜨 주제 모드">' +
        '<button type="button" class="ss-sk-mode" data-ss="skmode:rescene" aria-pressed="' + (!isGen ? 'true' : 'false') + '"' + (ssBusy() ? ' disabled' : '') + '>💜 리센느 집중 (지금)</button>' +
        '<button type="button" class="ss-sk-mode" data-ss="skmode:general" aria-pressed="' + (isGen ? 'true' : 'false') + '"' + (ssBusy() ? ' disabled' : '') + '>🔥 연예·이슈 종합 (확장)</button>' +
        '</div>';
    }
    return html;
  }

  function ssCopyBtn(act, label) {
    return '<button type="button" class="ss-mini" data-ss="copy:' + act + '">' + label + '</button>';
  }

  /* ── 결과 바로 수정 ─────────────────────────────────────────
     사용자가 1~2단어를 고치면 그 값이 복사·회의실 보내기에 그대로 들어간다.
     고친 값은 shortsState.edits 에 남고(기기에 저장), 새 세트를 만들면 비운다. */
  function ssIsEdit(key) {
    var e = shortsState.edits || {};
    return e[key] != null;
  }
  function ssVal(p, key) {
    var e = shortsState.edits || {};
    if (e[key] != null) return String(e[key]);
    var v = p ? p[key] : '';
    if (key === 'pinnedTitle') return (v || []).join('\n');
    if (key === 'hashtags') return (v || []).join(' ');
    return v == null ? '' : String(v);
  }
  function ssEditedPackage() {
    var r = shortsState.result;
    var p = (r && r.package) || {};
    var out = {};
    for (var k in p) { if (p.hasOwnProperty(k)) out[k] = p[k]; }
    var e = shortsState.edits || {};
    ['thumbMain', 'thumbSub', 'title', 'titleEn', 'titleJa', 'script', 'pinnedComment', 'description'].forEach(function (key) {
      if (e[key] != null) out[key] = String(e[key]);
    });
    if (e.pinnedTitle != null) {
      out.pinnedTitle = String(e.pinnedTitle).split('\n').map(function (s) { return s.trim(); }).filter(Boolean);
    }
    if (e.hashtags != null) {
      out.hashtags = String(e.hashtags).split(/[\s,]+/).map(function (s) { return s.trim(); }).filter(Boolean);
    }
    if (e.subs != null) {
      /* 줄별로 고친 화면 자막 — 빈 줄은 버리고 그대로 렌더에 보낸다 */
      out.subs = String(e.subs).split('\n').map(function (s) { return s.trim(); }).filter(Boolean);
    }
    return out;
  }

  /* ── 💬 화면 자막 줄별 편집 ────────────────────────────────────
     서버가 준 자막은 문장 단위로 쪼개져 있다. 사용자가 한 줄씩 고치면
     shortsState.edits.subs 에 그대로 담겨 렌더(render_shorts.py)로 넘어간다. */
  function ssSubsRaw(p) {
    var e = shortsState.edits || {};
    if (e.subs != null) return String(e.subs).split('\n');
    return ((p && p.subs) || []).map(function (s) { return String(s || ''); });
  }
  function ssSubsSet(lines) {
    shortsState.edits = shortsState.edits || {};
    shortsState.edits.subs = (lines || []).join('\n');
    ssSaveSoon();
  }
  /* 붙여넣은 대본을 자막 줄로 — 줄바꿈 우선, 긴 줄은 문장·어절 단위로 나눈다 */
  function ssSplitSubs(text) {
    var raw = String(text || '').replace(/\r/g, '').trim();
    if (!raw) return [];
    var out = [];
    raw.split('\n').forEach(function (ln) {
      ln = ln.replace(/^\s*[-•*·>]\s*/, '').replace(/^\s*\d+[.)]\s*/, '').trim();
      if (!ln) return;
      if (ln.length <= 28) { out.push(ln); return; }
      var parts = ln.match(/[^.!?。！？]+[.!?。！？]?/g) || [ln];
      parts.forEach(function (p) {
        p = p.trim();
        if (!p) return;
        if (p.length <= 22) { out.push(p); return; }
        var cur = '';
        p.split(/\s+/).forEach(function (w) {
          if (!cur) { cur = w; return; }
          if ((cur + ' ' + w).length <= 18) cur += ' ' + w;
          else { out.push(cur); cur = w; }
        });
        if (cur) out.push(cur);
      });
    });
    return out;
  }

  /* ── ✂️ 컷 구간 · 크롭/확대 ───────────────────────────────── */
  function ssEp() {
    if (!shortsState.editPanel) {
      shortsState.editPanel = { open: false, cuts: [], crop: { top: 0, bottom: 0, left: 0, right: 0 }, zoom: 1, orig: 0 };
    }
    var ep = shortsState.editPanel;
    if (!ep.crop) ep.crop = { top: 0, bottom: 0, left: 0, right: 0 };
    if (!Array.isArray(ep.cuts)) ep.cuts = [];
    return ep;
  }
  /* '0:12' · '1:02:15' · '12.5' → 초 (서버 parse_cuts_arg 와 같은 규칙) */
  function ssParseSec(raw) {
    var s = String(raw == null ? '' : raw).replace(/：/g, ':').replace(/\s+/g, '');
    if (!s) return null;
    var v;
    if (/^\d+(\.\d+)?$/.test(s)) v = parseFloat(s);
    else {
      var parts = s.split(':');
      if (parts.length === 2) v = Number(parts[0]) * 60 + Number(parts[1]);
      else if (parts.length === 3) v = Number(parts[0]) * 3600 + Number(parts[1]) * 60 + Number(parts[2]);
      else return null;
    }
    if (!isFinite(v) || v < 0) return null;
    return v;
  }
  function ssCutsPayload() {
    var out = [];
    ssEp().cuts.forEach(function (c) {
      var st = ssParseSec(c.start);
      var en = ssParseSec(c.end);
      if (st == null) return;
      var o = { start: st };
      if (en != null && en > st) o.end = en;
      if (c.volume !== '' && c.volume != null && isFinite(Number(c.volume))) {
        o.volume = Math.max(0, Math.min(100, Number(c.volume)));
      }
      out.push(o);
    });
    return out;
  }
  /* 컷 칸에 잘못 쓴 값이 있으면 렌더 전에 잡아 준다 */
  function ssCutsError() {
    var bad = '';
    ssEp().cuts.forEach(function (c, i) {
      if (bad) return;
      var st = ssParseSec(c.start);
      var en = ssParseSec(c.end);
      var hasAny = String(c.start || '').trim() || String(c.end || '').trim();
      if (!hasAny) return;
      if (st == null) { bad = (i + 1) + '번 컷 시작 시간을 02:15 · 135 처럼 넣어 주세요.'; return; }
      if (String(c.end || '').trim() && en == null) { bad = (i + 1) + '번 컷 끝 시간을 02:19 · 139 처럼 넣어 주세요.'; return; }
      if (en != null && en <= st) { bad = (i + 1) + '번 컷 끝 시간이 시작보다 빠릅니다.'; }
    });
    return bad;
  }
  function ssCutTotalSec() {
    var total = 0;
    ssEp().cuts.forEach(function (c) {
      var st = ssParseSec(c.start);
      var en = ssParseSec(c.end);
      if (st != null && en != null && en > st) total += (en - st);
    });
    return total;
  }
  function ssFmtSec(v) {
    v = Math.max(0, Number(v) || 0);
    var m = Math.floor(v / 60);
    var s = v - m * 60;
    return (m ? m + '분 ' : '') + (m ? (s < 10 ? '0' : '') : '') + s.toFixed(1) + '초';
  }
  /* 1080x1240 미디어 칸에 16:9 원본을 크롭·확대해 넣었을 때의 위치(근사 아님 — ffmpeg 와 같은 계산) */
  function ssCropGeom(crop, zoom) {
    crop = crop || {};
    var l = Math.max(0, Math.min(40, Number(crop.left) || 0)) / 100;
    var r = Math.max(0, Math.min(40, Number(crop.right) || 0)) / 100;
    var t = Math.max(0, Math.min(40, Number(crop.top) || 0)) / 100;
    var b = Math.max(0, Math.min(40, Number(crop.bottom) || 0)) / 100;
    if (l + r > 0.8) r = Math.max(0, 0.8 - l);
    if (t + b > 0.8) b = Math.max(0, 0.8 - t);
    var w1 = Math.max(0.05, 1 - l - r), h1 = Math.max(0.05, 1 - t - b);
    var cx = l + w1 / 2, cy = t + h1 / 2;
    var z = Math.max(1, Number(zoom) || 1);
    var w2 = w1 / z, h2 = h1 / z;
    var SRC_A = 16 / 9, BOX_A = 1080 / 1240;
    var ar = (w2 * SRC_A) / h2;
    var w3 = w2, h3 = h2;
    if (ar > BOX_A) w3 = w2 * (BOX_A / ar); else h3 = h2 * (ar / BOX_A);
    return {
      wPct: 100 / w3,
      hPct: 100 / h3,
      leftPct: -((cx - w3 / 2) / w3) * 100,
      topPct: -((cy - h3 / 2) / h3) * 100
    };
  }
  function ssPreviewThumb(p) {
    var rnd = shortsState.render || {};
    var sel = (shortsState.result && shortsState.result.selectedClip) || ssClipById(shortsState.selectedVideoId) || {};
    if (sel.thumbnailHq || sel.thumbnail) return sel.thumbnailHq || sel.thumbnail;
    var card = (shortsState.candidates || []).filter(function (c) {
      return c && (c.videoId === shortsState.selectedVideoId);
    })[0];
    if (card && (card.thumbnailHq || card.thumbnail)) return card.thumbnailHq || card.thumbnail;
    return rnd.thumbUrl || '';
  }
  function ssPrevSubLine(p) {
    var lines = ssSubsRaw(p).filter(function (s) { return String(s || '').trim(); });
    if (!lines.length) return '자막이 여기에 나옵니다';
    var idx = Number(shortsState.previewLine) || 0;
    if (idx < 0 || idx >= lines.length) idx = 0;
    return lines[idx];
  }
  function ssPrevSize() {
    var el = document.getElementById('ssPrev');
    if (!el) return;
    var w = el.clientWidth || 260;
    el.style.setProperty('--pw', w + 'px');
  }
  /* 컷/크롭/확대/자막을 고치는 즉시 미리보기만 다시 그린다(화면 전체를 다시 그리지 않아 커서가 안 튄다) */
  function ssPrevApply() {
    var ep = ssEp();
    var img = document.getElementById('ssPrevImg');
    if (img) {
      var g = ssCropGeom(ep.crop, ep.zoom);
      img.style.width = g.wPct.toFixed(1) + '%';
      img.style.height = g.hPct.toFixed(1) + '%';
      img.style.left = g.leftPct.toFixed(1) + '%';
      img.style.top = g.topPct.toFixed(1) + '%';
    }
    var sum = document.getElementById('ssPrevSum');
    if (sum) sum.innerHTML = ssCutSumHtml();
    var sub = document.getElementById('ssPrevSub');
    if (sub) sub.textContent = ssPrevSubLine(ssEditedPackage());
  }

  /* ✍️ 붙여넣은 대본을 그대로 결과 세트로 — AI 호출 없이 바로 렌더할 수 있게 */
  function ssUseManualScript(text) {
    var script = String(text || '').replace(/\r/g, '').trim();
    if (script.length < 10) { toast('대본을 붙여넣어 주세요 (10자 이상).'); return; }
    var lines = ssSplitSubs(script);
    var topic = String(shortsState.topic || '').trim();
    var flat = script.replace(/\s+/g, ' ').trim();
    shortsState.result = {
      channel: shortsState.channel,
      at: Date.now(),
      manual: true,
      topic: topic,
      package: {
        title: '', thumbMain: '', thumbSub: '',
        pinnedTitle: topic ? [topic.length > 24 ? topic.slice(0, 24) : topic] : [],
        script: script,
        subs: lines,
        pinnedComment: '', description: '', hashtags: [], facts: [], risk: '',
        clips: {}
      },
      script: { charCount: flat.length, estSeconds: Math.max(1, Math.round(flat.length / 5.2)) },
      sourceNote: '채팅에서 만든 대본을 그대로 붙여넣었습니다 — 상단 제목·자막은 ✏️ 수정으로 다듬고, 영상을 고른 뒤 🎬 자동 영상 만들기만 누르면 됩니다.'
    };
    shortsState.edits = { subs: lines.join('\n') };
    shortsState.editOpen = {};
    shortsState.at = Date.now();
    shortsState.pasteOpen = false;
    shortsState.subsPasteOpen = false;
    shortsState.previewLine = 0;
    shortsState.error = null;
    ssSave();
    renderShortsRoom();
    toast('✅ 대본을 ' + lines.length + '줄 자막으로 나눴습니다 — 영상을 고르고 🎬 자동 영상 만들기를 누르세요');
  }
  /* 지금 화면에 살아 있는 대본이 있는가 — 있으면 영상 선택·업로드가 자동으로 덮어쓰지 않는다 */
  function ssHasScript() {
    var p = ssEditedPackage();
    return String(p.script || '').replace(/\s+/g, ' ').trim().length >= 10;
  }

  /* ── 🔁 제목 다시 뽑기 ────────────────────────────────────
     PASS·반려와 상관없이 계속 돌릴 수 있게, 지금까지 나온 제목을 모아
     다음 요청의 제외 목록(avoidTitles)으로 넘긴다 — 매번 새 각도가 나온다. */
  function ssTitleSet(p) {
    var out = [];
    ['title', 'thumbMain', 'thumbSub', 'titleEn', 'titleJa'].forEach(function (k) {
      var v = String((p && p[k]) || '').trim();
      if (v) out.push(v);
    });
    ((p && p.pinnedTitle) || []).forEach(function (l) { if (l) out.push(String(l).trim()); });
    return out;
  }
  function ssTitleSeen() {
    var seen = (shortsState.titleHistory || []).slice();
    if (shortsState.result) seen = seen.concat(ssTitleSet(ssEditedPackage()));
    var out = [];
    seen.forEach(function (t) {
      t = String(t || '').trim();
      if (t && out.indexOf(t) < 0) out.push(t);
    });
    return out.slice(-25);
  }

  /* 고친 대본의 글자수·예상 초 — 서버가 준 초당 글자 비율을 그대로 쓴다 */
  function ssScriptStat(p, serverScript) {
    var txt = ssVal(p, 'script');
    var chars = txt.replace(/\s+/g, ' ').trim().length;
    var sc = serverScript || {};
    var sec = null;
    if (Number(sc.charCount) > 0 && Number(sc.estSeconds) > 0) {
      sec = Math.max(1, Math.round(chars * (Number(sc.estSeconds) / Number(sc.charCount))));
    }
    if (!sec) sec = Math.max(1, Math.round(chars / 5.2));
    return { chars: chars, sec: sec, edited: ssIsEdit('script') };
  }
  function ssEditBtn(key, open) {
    return '<button type="button" class="ss-mini' + (open ? ' strong' : '') + '" data-ss="edit:' + key + '" aria-pressed="' + (open ? 'true' : 'false') + '">' +
      (open ? '✅ 수정 끝' : '✏️ 수정') + '</button>';
  }
  function ssEditBox(key, p, rows, placeholder) {
    return '<textarea class="ss-edit" data-ss-edit="' + key + '" rows="' + (rows || 2) + '"' +
      ' spellcheck="false" aria-label="' + esc(key) + ' 수정"' +
      (placeholder ? ' placeholder="' + esc(placeholder) + '"' : '') + '>' + esc(ssVal(p, key)) + '</textarea>';
  }

  /* 입력하는 동안 대본 글자수 표시만 바로 갱신(다시 그리면 커서가 튄다) */
  function ssLiveEditPreview(key, val) {
    if (key !== 'script') return;
    var el = document.getElementById('ssScriptStat');
    if (!el) return;
    var r = shortsState.result || {};
    var chars = String(val || '').replace(/\s+/g, ' ').trim().length;
    var sc = r.script || {};
    var sec = Math.max(1, Math.round(chars * (Number(sc.charCount) > 0 && Number(sc.estSeconds) > 0 ? (Number(sc.estSeconds) / Number(sc.charCount)) : (1 / 5.2))));
    el.textContent = chars + '자 · 약 ' + sec + '초 · ✏️ 수정본';
  }

  /* 📨 비서 통합 회의실(# 비서-통합-회의실)로 결과를 그대로 보낸다 */
  async function ssSendToRoom() {
    if (shortsState.sending) return;
    if (!shortsState.result) { toast('보낼 결과가 없습니다. 먼저 세트를 만들어 주세요.'); return; }
    if (!sb) { toast('회의실 연결이 아직 준비되지 않았습니다. 잠시 뒤 다시 시도해 주세요.'); return; }
    var text = ssResultText();
    if (!text) { toast('보낼 내용이 없습니다.'); return; }
    shortsState.sending = true;
    renderShortsRoom();
    var res = await insertMessage({
      room_id: SS_ROOM_ID,
      sender_id: null,
      sender_name: '나',
      sender_role: 'user',
      kind: 'text',
      content: text
    });
    shortsState.sending = false;
    if (res && res.error) {
      toast('회의실로 보내지 못했습니다: ' + (res.error.message || res.error));
      renderShortsRoom();
      return;
    }
    var room = roomById(SS_ROOM_ID);
    if (room && res && res.data) {
      var msg = mapMessage(res.data);
      if (!room.messages.some(function (m) { return m.id === msg.id; })) {
        room.messages.push(msg);
        sortMessages(room.messages);
      }
    }
    toast('📨 비서 통합 회의실로 보냈습니다 (' + text.length.toLocaleString() + '자)');
    renderShortsRoom();
  }

  /* ── 🖼️ 1080x1920 실시간 미리보기 (렌더 전 3단 확인용) ──────────
     상단 제목 2줄(0~320) · 크롭/확대가 반영된 중앙 영상(320~1560) · 하단 자막(1560~1920).
     채널명 배지·SHORTS 마크·진행 게이지는 렌더와 똑같이 넣지 않는다. */
  function ssPreviewHtml(p) {
    var ep = ssEp();
    var g = ssCropGeom(ep.crop, ep.zoom);
    var thumb = ssPreviewThumb(p);
    var pinned = Array.isArray(p.pinnedTitle) ? p.pinnedTitle : String(p.pinnedTitle || '').split('\n');
    var t1 = String(pinned[0] || p.thumbMain || p.title || '상단 제목 1줄').trim();
    var t2 = String(pinned[1] || p.thumbSub || '').trim();
    var sub = ssPrevSubLine(p);
    return '<div class="ssprev-wrap">' +
      '<div class="ssprev" id="ssPrev">' +
        '<div class="ssprev-top"><span class="ssprev-t1">' + esc(t1) + '</span>' +
          (t2 ? '<span class="ssprev-t2">' + esc(t2) + '</span>' : '') + '</div>' +
        '<div class="ssprev-media">' +
          (thumb
            ? '<img class="ssprev-img" id="ssPrevImg" alt="" src="' + esc(thumb) + '" referrerpolicy="no-referrer" ' +
              'style="width:' + g.wPct.toFixed(1) + '%;height:' + g.hPct.toFixed(1) + '%;left:' + g.leftPct.toFixed(1) + '%;top:' + g.topPct.toFixed(1) + '%">'
            : '<div class="ssprev-noimg">원본 영상을 고르면<br>여기에 크롭·확대가 보입니다</div>') +
        '</div>' +
        '<div class="ssprev-bot"><span class="ssprev-sub" id="ssPrevSub">' + esc(sub) + '</span></div>' +
      '</div>' +
      '<div class="ssprev-cap">렌더 전 미리보기 (16:9 원본 기준)</div>' +
    '</div>';
  }

  /* ── ✂️ 편집 패널 (접이식) — 컷 · 크롭/확대 · 원본 소리 ────────── */
  function ssCutSumHtml() {
    var total = ssCutTotalSec();
    var stat = ssScriptStat(ssEditedPackage(), (shortsState.result || {}).script);
    if (total <= 0) return '컷을 지정하면 그 구간만 정확히 뽑아 이어 붙입니다.';
    return '지정한 컷 합계 <b>' + ssFmtSec(total) + '</b> · 대본 약 ' + stat.sec + '초' +
      (total + 0.3 < stat.sec ? ' <span class="sscut-warn">(컷을 반복해 채웁니다)</span>' : '');
  }

  function ssCutRowsHtml() {
    var ep = ssEp();
    var rows = ep.cuts.length
      ? ep.cuts.map(function (c, i) {
          return '<div class="sscut" data-cut-row="' + i + '">' +
            '<span class="sscut-n">' + (i + 1) + '</span>' +
            '<input class="sscut-t" data-ss-cut="' + i + ':start" value="' + esc(c.start || '') + '" placeholder="0:12" inputmode="numeric" aria-label="' + (i + 1) + '번 컷 시작">' +
            '<span class="sscut-dash">~</span>' +
            '<input class="sscut-t" data-ss-cut="' + i + ':end" value="' + esc(c.end || '') + '" placeholder="0:16" inputmode="numeric" aria-label="' + (i + 1) + '번 컷 끝">' +
            '<input class="sscut-v" data-ss-cut="' + i + ':volume" value="' + esc(c.volume || '') + '" placeholder="소리%" inputmode="numeric" title="이 컷만 원본 소리 다르게 (0~100, 비우면 전체 설정)" aria-label="' + (i + 1) + '번 컷 원본 소리">' +
            '<button type="button" class="sscut-x" data-ss="cut_del:' + i + '" aria-label="' + (i + 1) + '번 컷 지우기">✕</button>' +
          '</div>';
        }).join('')
      : '<div class="sscut-empty">컷을 넣지 않으면 위 <b>시작 시간</b>부터 자동으로 30~45초를 씁니다.</div>';
    return rows +
      '<div class="sscut-acts">' +
        '<button type="button" class="ss-mini" data-ss="cut_add">＋ 컷 추가</button>' +
        (ep.cuts.length ? '<button type="button" class="ss-mini" data-ss="cut_clear">컷 비우기</button>' : '') +
      '</div>' +
      '<div class="sscut-sum" id="ssPrevSum">' + ssCutSumHtml() + '</div>';
  }

  function ssEditPanelHtml(p) {
    var ep = ssEp();
    var crop = ep.crop;
    function num(k, label) {
      return '<label class="sscrop-f"><span>' + label + '</span>' +
        '<input type="number" min="0" max="40" step="1" data-ss-crop="' + k + '" value="' + (Number(crop[k]) || 0) + '" inputmode="numeric">' +
        '</label>';
    }
    return '<div class="ssedit">' +
      '<div class="ssedit-col ssedit-prevcol">' + ssPreviewHtml(p) + '</div>' +
      '<div class="ssedit-col ssedit-ctrl">' +
        '<div class="ssedit-sec">' +
          '<h4>✂️ 컷 구간 <small>초 단위 · 여러 컷을 순서대로</small></h4>' +
          ssCutRowsHtml() +
        '</div>' +
        '<div class="ssedit-sec">' +
          '<h4>🔍 크롭 · 확대 <small>방송사 로고·박힌 자막 지우기</small></h4>' +
          '<div class="sscrop-grid">' + num('top', '상단 %') + num('bottom', '하단 %') + num('left', '좌 %') + num('right', '우 %') + '</div>' +
          '<div class="sscrop-quick">' +
            '<button type="button" class="ss-mini" data-ss="crop_preset:bottom">하단 12% 자르기</button>' +
            '<button type="button" class="ss-mini" data-ss="crop_preset:top">상단 10% 자르기</button>' +
            '<button type="button" class="ss-mini" data-ss="crop_preset:none">초기화</button>' +
          '</div>' +
          '<label class="sszoom-row"><span>확대</span>' +
            '<input type="range" min="1" max="1.6" step="0.05" data-ss-zoom value="' + (Number(ep.zoom) || 1) + '">' +
            '<b id="ssZoomVal">' + (Number(ep.zoom) || 1).toFixed(2) + 'x</b></label>' +
        '</div>' +
        '<div class="ssedit-sec">' +
          '<h4>🔊 원본 소리 <small>TTS·BGM과 자연스럽게 섞기</small></h4>' +
          '<label class="sszoom-row"><span>볼륨</span>' +
            '<input type="range" min="0" max="100" step="5" data-ss-orig value="' + (Number(ep.orig) || 0) + '">' +
            '<b id="ssOrigVal">' + (Number(ep.orig) || 0) + '%</b></label>' +
          '<div class="ssedit-hint">0% = 원본 소리 끔(지금까지와 같음). 컷별로 다르게 하려면 위 컷 줄의 <b>소리%</b> 칸을 채우세요.</div>' +
        '</div>' +
      '</div>' +
    '</div>';
  }

  /* ── 💬 화면 자막 줄별 편집 ─────────────────────────────────── */
  function ssSubEditorHtml(p) {
    var lines = ssSubsRaw(p);
    var body = lines.length
      ? lines.map(function (s, i) {
          return '<div class="sssub-row">' +
            '<span class="sssub-n">' + (i + 1) + '</span>' +
            '<input class="sssub-in" data-ss-sub="' + i + '" value="' + esc(s) + '" maxlength="60" aria-label="' + (i + 1) + '번 자막">' +
            '<button type="button" class="sscut-x" data-ss="sub_del:' + i + '" aria-label="' + (i + 1) + '번 자막 지우기">✕</button>' +
          '</div>';
        }).join('')
      : '<div class="sscut-empty">자막이 없습니다 — 아래에 대본을 붙여넣거나 ＋ 줄 추가로 직접 넣으세요.</div>';
    return '<div class="sssub-list">' + body + '</div>' +
      '<div class="sscut-acts">' +
        '<button type="button" class="ss-mini" data-ss="sub_add">＋ 줄 추가</button>' +
        '<button type="button" class="ss-mini" data-ss="subs_paste_toggle">📋 대본 붙여넣어 자동으로 나누기</button>' +
        '<button type="button" class="ss-mini" data-ss="sub_reset">↩ 원래 자막으로</button>' +
      '</div>' +
      (shortsState.subsPasteOpen
        ? '<div class="sssub-paste">' +
            '<textarea id="ssSubPaste" rows="4" placeholder="채팅에서 만든 대본을 그대로 붙여넣으세요. 문장별로 나눠 아래 자막 줄에 넣습니다."></textarea>' +
            '<button type="button" class="ss-mini strong" data-ss="sub_split">줄로 나눠 넣기</button>' +
          '</div>'
        : '') +
      '<p class="ss-note">한 줄은 14자 안팎이 가장 예쁩니다(넘으면 렌더가 두 줄로 감쌉니다). 고친 자막은 <b>🎬 자동 영상 만들기</b>에 그대로 들어갑니다.</p>';
  }

  /* ── ⚠️ 대본 덮어쓰기 방지 — 영상을 골랐을 때 기존 대본이 있으면 선택하게 */
  function ssAnalyzeChoiceHtml() {
    var ch = shortsState.analyzeChoice;
    if (!ch) return '';
    var chars = String(ssEditedPackage().script || '').replace(/\s+/g, ' ').trim().length;
    return '<section class="ss-card ss-choice" id="ssAnalyzeChoice">' +
      '<div class="ss-card-head"><h3>⚠️ 대본이 이미 있어요</h3></div>' +
      '<p class="ss-note">고른 영상: <b>' + esc(ch.name || (ch.fileId ? '드라이브 영상(끝자리 ' + String(ch.fileId).slice(-6) + ')' : '영상')) + '</b><br>' +
      '지금 대본(' + chars + '자)과 자막 수정을 그대로 두고 영상만 연결할까요, 아니면 이 영상으로 <b>새 대본을 다시</b> 짜서 덮어쓸까요?</p>' +
      '<div class="sscut-acts">' +
        '<button type="button" class="ss-mini strong" data-ss="choice:keep">✅ 기존 대본 유지</button>' +
        '<button type="button" class="ss-mini" data-ss="choice:new">🔁 이 영상으로 새 대본 짜기</button>' +
      '</div></section>';
  }

  /* ── ✍️ 채팅에서 만든 대본 붙여넣기 (AI 없이 바로 렌더) ─────────── */
  function ssPasteHtml() {
    if (shortsState.result) return '';
    var open = !!shortsState.pasteOpen;
    return '<section class="ss-card ss-paste">' +
      '<div class="ss-card-head"><h3>✍️ 채팅에서 만든 대본 붙여넣기</h3>' +
        '<button type="button" class="ss-mini' + (open ? ' strong' : '') + '" data-ss="paste_toggle" aria-expanded="' + (open ? 'true' : 'false') + '">' +
          (open ? '접기' : '열기') + '</button></div>' +
      '<p class="ss-note">이미 완성된 대본이 있으면 AI한테 다시 시키지 말고 그대로 붙여넣으세요. 문장별 <b>자막 줄</b>로 자동으로 나뉘고, 영상을 고른 뒤 <b>🎬 자동 영상 만들기</b>만 누르면 됩니다.</p>' +
      (open
        ? '<textarea id="ssManualScript" class="ss-edit" rows="6" placeholder="예)\n일본 편의점 도시락이 한국보다 두 배 비싼데도 줄을 서는 이유\n첫째, 기온 차이입니다…"></textarea>' +
          '<div class="sscut-acts"><button type="button" class="ss-mini strong" data-ss="paste_use">이 대본으로 자막 줄 만들기</button></div>'
        : '') +
      '</section>';
  }

  /* 🧩 부위별 자유 조합 — 제목(title)·배지(stat)·자막(caption)을 따로따로 고른다.
     빈값("") = 위의 🎨 디자인 세트를 그대로 따름. "none" = 그 부위를 그리지 않음. */
  var SS_PART_OPTS = [
    ['', '세트 따름'], ['mint', '🌿 민트'], ['coral', '🍊 코랄'],
    ['glass', '🧊 글래스'], ['news', '📺 뉴스'], ['none', '🚫 없음']
  ];
  function ssPartSelectHtml(id, label, val) {
    return '<label style="display:inline-flex;align-items:center;gap:4px;font-size:11px;opacity:.95">' + label +
      '<select id="' + id + '" aria-label="' + label + ' 테마" ' +
        'style="padding:5px 6px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:rgba(0,0,0,.35);color:inherit;font-size:11.5px">' +
        SS_PART_OPTS.map(function (o) {
          return '<option value="' + o[0] + '"' + ((val || '') === o[0] ? ' selected' : '') + '>' + o[1] + '</option>';
        }).join('') +
      '</select></label>';
  }

  function ssResultHtml() {
    var r = shortsState.result;
    if (!r) {
      return '<div class="ai-empty ss-empty">' +
        '<p><b>① 클립 후보를 고르고 → ② 그 영상을 올리면 AI가 직접 보고 대본을 씁니다.</b></p>' +
        '<ul>' +
        '<li><b>1단계</b> 🔍 주제를 넣으면 실제 유튜브 클립 후보 6~8개를 찾습니다</li>' +
        '<li><b>2단계</b> 후보를 고르면 📤 영상 올리기로 이어집니다 — <b>영상 파일을 올려야만</b> AI가 화면·소리를 직접 보고 대본·제목·썸네일·고정 댓글을 씁니다</li>' +
        '<li><b>🇰🇷 별별해외이슈</b> 25초 도파민 · <b>🇯🇵 엑스의 고백</b> 18~30초 · <b>🎬 숏까뜨</b> 30~45초</li>' +
        '</ul>' +
        '<p class="ss-empty-foot">채널 규칙은 노션 <b>02 - 채널 규칙 요약</b>·<b>숏까뜨 지침서</b>를 서버가 직접 읽어 씁니다(10분 캐시).</p>' +
        '</div>';
    }
    var p = ssEditedPackage();
    var script = r.script || {};
    var dopa = r.dopamine || {};
    var notion = r.notion || {};
    var stat = ssScriptStat(p, script);
    var out = [];

    out.push('<section class="ss-result" aria-live="polite">');
    out.push('<div class="ss-res-head">' +
      '<div class="ss-res-title"><b>' + ssLabelHtml(r.channel) + ' 세트</b>' +
      '<small>' + esc(ssClock(shortsState.at)) + ' · ' + esc(r.providerLabel || r.provider || '무료 AI') +
      (r.elapsedMs ? ' · ' + (Math.round(r.elapsedMs / 100) / 10) + '초' : '') + '</small></div>' +
      '<div class="ss-res-acts">' + ssCopyBtn('all', '📋 전체 세트 복사') +
        '<button type="button" class="ss-mini primary" data-ss="sendroom"' + (shortsState.sending ? ' disabled' : '') + '>' +
          (shortsState.sending ? '📨 보내는 중…' : '📨 비서 통합 회의실로 바로 보내기') + '</button>' +
      '</div></div>');
    out.push(ssSelectedCardHtml());

    /* 배지 — 도파민·길이·노션 */
    var pass = String(dopa.verdict || '') === 'PASS' && !dopa.needsRewrite;
    out.push('<div class="ss-badges">' +
      '<span class="ss-badge" data-state="' + (pass ? 'pass' : 'fail') + '">🔥 도파민 <b>' + (dopa.score == null ? '—' : dopa.score) + '/10</b> ' +
      (pass ? 'PASS' : '반려') + '</span>' +
      '<span class="ss-badge" data-state="' + (script.lengthOk ? 'pass' : 'warn') + '">✍️ <b>' + stat.chars + '자</b> · 약 ' +
      stat.sec + '초 · 목표 ' + esc(script.range || '') + (stat.edited ? ' · ✏️ 수정본' : '') + '</span>' +
      (notion.ok
        ? '<span class="ss-badge notion">📚 노션 지침서 ' + esc(ssNotionStamp(r) || '연동') + ' 기준' + (notion.cached ? ' · 캐시' : '') + '</span>'
        : '<span class="ss-badge" data-state="warn">📚 노션 지침서 못 읽음 — 기본 규칙으로 만듦</span>') +
      '</div>');

    if (r.sourceVideo && (!r.captions || !r.captions.ok) && !r.videoSeen) {
      out.push('<p class="ss-alert">⚠️ <b>영상 자막을 못 읽어 제목·설명만 보고 대본을 짰어요!</b> 실제 영상 내용이랑 다를 수 있으니 꼭 확인하시거나, 📤 영상을 올려 🧠 영상 보고 대본 짜기로 다시 뽑아 주세요.</p>');
    }
    if (r.videoSeen) {
      var vv = r.video || {};
      out.push('<p class="ss-ok">✅ <b>업로드한 영상(화면+소리)을 직접 보고 대본을 썼습니다</b>' +
        (vv.durationText ? ' <small>· ' + esc(vv.durationText) + ' 영상 · 본 구간 ' + esc(vv.windowStart || '0:00') + '~' + esc(vv.windowEnd || '') + '</small>' : '') +
        (r.recommendedStartTime ? '<br><small>🎬 추천 시작 시간 <b>' + esc(r.recommendedStartTime) + '</b> — 아래 🎬 자동 영상 만들기 시작 시간칸에 자동으로 넣었습니다(바꿔도 됩니다).</small>' : '') +
        ((dopa && dopa.autoRetried) ? '<br><small>🔥 도파민 ' + (dopa.score || 0) + '/10 까지 더 세게 다시 써 봤습니다(총 ' + (dopa.tries || 1) + '회 시도).</small>' : '') +
        '</p>');
    }
    if (dopa.needsRewrite) {
      out.push('<p class="ss-alert">⚠️ <b>도파민 ' + (dopa.score || 0) + '/10 — 검수 반려</b>. ' +
        (dopa.reasons && dopa.reasons.length ? esc(dopa.reasons[0]) : '0.5초 안에 스크롤을 멈출 자극이 부족합니다.') + '</p>');
    }
    /* 🔁 PASS·반려와 상관없이 항상 노출 — 마음에 들 때까지 계속 다시 뽑는다 */
    var seenCount = ssTitleSeen().length;
    out.push('<div class="ss-retrybar">' +
      '<div class="ss-retrybar-text"><b>' + (pass ? '✅ PASS' : '🔥 반려') + '</b> — ' +
        (pass ? '이대로 써도 되지만, 다른 각도도 계속 뽑을 수 있어요.' : '더 매운맛으로 다시 뽑아 보세요.') +
        (seenCount > 1 ? ' <small>지금까지 제목 ' + seenCount + '개 제외</small>' : '') + '</div>' +
      '<div class="ss-retrybar-acts">' +
        '<button type="button" class="ss-mini" data-ss="retitle"' + (ssBusy() ? ' disabled' : '') + '>' +
          (shortsState.retitleBusy ? '⏳ 제목 뽑는 중…' : '🔁 제목만 다시 뽑기') + '</button>' +
        '<button type="button" class="ss-mini strong" data-ss="retry"' + (ssBusy() ? ' disabled' : '') + '>' +
          (shortsState.running ? '⏳ 다시 쓰는 중…' : '🔁 전체 더 세게 다시 쓰기') + '</button>' +
      '</div></div>');

    /* 🎬 원클릭 GitHub 자동 영상 만들기 */
    var rnd = shortsState.render || {};
    var an = shortsState.analyze || {};
    var dl = shortsState.driveList || { busy: false, open: false, files: [], error: '' };
    var defSrc = rnd.sourceUrl || ((r.sourceVideo && r.sourceVideo.url) ? r.sourceVideo.url : '');
    var defCredit = (rnd.bottomCredit !== undefined)
      ? rnd.bottomCredit
      : ((r.sourceVideo && r.sourceVideo.channel) ? ('출처: ' + r.sourceVideo.channel) : '');
    var defBgm = rnd.bgm || 'auto';
    /* 2026-12-24: 외부 저작권 BGM(브금대통령 등) 삭제 → 옛 키가 저장값·외부 잡에서 와도 AI 곡을 고른 것처럼 보이게 치환 */
    var SS_BGM_ALIASES = {
      lucky7: 'ai_music_xgs_02_bright_hook', '13-lucky7': 'ai_music_xgs_02_bright_hook',
      modern_times: 'ai_music_xgb_06_modern_daily', sunrise: 'ai_music_xgb_07_aftermath_dawn',
      ready_to_eat: 'ai_music_xgs_02_bright_hook', the_last_message: 'ai_music_xgb_02_decline_fade',
      beautiful_chaos: 'ai_music_xgs_03_quirky_twist', singularity: 'ai_music_xgs_01_news_pulse',
      nice_try: 'ai_music_xgs_03_quirky_twist', starry_winter_night_3: 'ai_music_xgb_10_dawn_home',
      little_steps: 'ai_music_xgs_03_quirky_twist', cutie_trombone: 'ai_music_xgs_03_quirky_twist',
      bum_bum: 'ai_music_xgs_03_quirky_twist', tension_suspense: 'ai_music_xgb_03_tension_crack',
      suspense_tense: 'ai_music_xgb_03_tension_crack', comedy_cartoon: 'ai_music_xgs_03_quirky_twist',
      comedy_quirky: 'ai_music_xgs_03_quirky_twist', emotional_piano: 'ai_music_xgb_04_calm_recall',
      emotional_epic: 'ai_music_xgb_07_aftermath_dawn', trendy_upbeat_pop: 'ai_music_xgs_02_bright_hook',
      trendy_fashion_house: 'ai_music_xgs_02_bright_hook', calm_white_clouds: 'ai_music_xgb_04_calm_recall',
      calm_soft_piano: 'ai_music_xgb_04_calm_recall'
    };
    if (SS_BGM_ALIASES[defBgm]) defBgm = SS_BGM_ALIASES[defBgm];
    var defDesign = rnd.theme || 'classic';
    var driveChips = '';
    if (dl.open) {
      if (dl.busy) {
        driveChips = '<div style="margin-top:6px;font-size:12px;opacity:.8">⏳ 구글 드라이브 쇼츠 업로드함 불러오는 중…</div>';
      } else if (dl.error) {
        driveChips = '<div style="margin-top:6px;font-size:12px;color:#ff8a8a">❌ ' + esc(dl.error) + '</div>';
      } else if (dl.files && dl.files.length) {
        driveChips = '<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap">' +
          dl.files.map(function (f) {
            var mb = f.size ? (' (' + (Number(f.size) / 1048576).toFixed(1) + 'MB)') : '';
            var active = (defSrc === 'drive:' + f.id);
            return '<button type="button" class="ss-mini' + (active ? ' strong' : '') + '" data-ss="drive_pick" data-id="' + esc(f.id) + '" data-name="' + esc(f.name || '') + '">' +
              (active ? '✅ ' : '🎬 ') + esc((f.name || '영상').slice(0, 34)) + esc(mb) + '</button>';
          }).join('') +
        '</div>';
      } else {
        driveChips = '<div style="margin-top:6px;font-size:12px;opacity:.75">쇼츠 업로드함에 올라간 영상 파일이 아직 없어요.</div>';
      }
    }
    out.push('<div class="ss-retrybar ss-renderbar" style="margin-top:8px">' +
      '<div class="ss-retrybar-text" style="flex:1;min-width:220px">' +
        '<b>🎬 원클릭 자동 영상 만들기</b> ' +
        '<small>(BGM + Gemini 음성 + 멀티컷·하이라이트 + ✨자막 모션·배지·아웃트로 자동)</small>' +
        '<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;align-items:center">' +
          '<select id="ssRenderEngine" aria-label="렌더 엔진" style="padding:6px 8px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:rgba(0,0,0,.35);color:inherit;font-size:12px">' +
            '<option value="auto"' + (ssRenderMode() === 'auto' ? ' selected' : '') + '>🔀 자동 — 태블릿 있으면 태블릿</option>' +
            '<option value="tablet"' + (ssRenderMode() === 'tablet' ? ' selected' : '') + '>📱 태블릿에서 바로 렌더</option>' +
            '<option value="github"' + (ssRenderMode() === 'github' ? ' selected' : '') + '>☁️ GitHub Actions</option>' +
          '</select>' +
          '<span id="ssTabletChip" style="font-size:12px;opacity:.9">' + esc(ssTabletChip()) + '</span>' +
          '<button type="button" class="ss-mini" data-ss="tablet_check" title="태블릿 렌더 워커(8788) 상태를 지금 확인"' +
            (ssTabletRender.checking ? ' disabled' : '') + '>' +
            (ssTabletRender.checking ? '⏳ 확인 중…' : '📱 태블릿 확인') + '</button>' +
        '</div>' +
        ssSpeedUiHtml() +
        '<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;align-items:center">' +
          '<button type="button" class="ss-mini strong" data-ss="drive_upload"' + (rnd.uploading ? ' disabled' : '') + '>' +
            (rnd.uploading ? '⏳ 올리는 중…' : '📤 폰에서 영상 바로 올리기') + '</button>' +
          '<button type="button" class="ss-mini" data-ss="drive_list"' + (dl.busy ? ' disabled' : '') + '>' +
            (dl.busy ? '⏳ 불러오는 중…' : '📁 드라이브 최신 영상 고르기') + '</button>' +
          '<button type="button" class="ss-mini primary" data-ss="analyze_video"' + (an.busy ? ' disabled' : '') +
            ' title="고른 드라이브 영상을 AI가 직접 보고(화면+소리) 대본을 씨다 — 영상에 맞는 시작 시간까지 추천">' +
            (an.busy ? '🧠 영상 보는 중… ' + Math.max(0, Math.round((Date.now() - (an.startedAt || Date.now())) / 1000)) + '초' : '🧠 이 영상 보고 대본 짜기') + '</button>' +
          '<input id="ssRenderSrc" type="text" value="' + esc(defSrc) + '" placeholder="영상 1개 또는 여러 링크(쉼표 구분)" ' +
            'style="flex:1;min-width:190px;padding:6px 9px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:rgba(0,0,0,.28);color:inherit;font-size:12px" />' +
        '</div>' +
        driveChips +
        (an.busy ? '<div style="margin-top:6px;font-size:12px">🧠 AI가 영상 화면과 소리를 직접 보는 중… 보통 40~90초. 끝나면 시작 시간까지 자동으로 넣어 드려요.</div>' : '') +
        (an.error ? '<div style="margin-top:6px;font-size:12px;color:#ff8a8a">❌ ' + esc(an.error) + '</div>' : '') +
        '<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;align-items:center">' +
          ssVoiceRowHtml() +
          '<div id="ssBgmChips" class="abp-chips" role="group" aria-label="AI BGM 필터" style="flex-basis:100%;margin:0 0 2px">' + ssBgmChipsHtml() + '</div>' +
          '<select id="ssRenderBgm" aria-label="BGM 선택" style="padding:6px 8px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:rgba(0,0,0,.35);color:inherit;font-size:12px">' +
            ssBgmOptionsHtml(defBgm) +
          '</select>' +
          '<button type="button" class="ss-mini" id="ssBgmPlayBtn" data-ss-bgm-play="1" title="지금 고른 AI BGM 미리듣기"' + (ssBgmById(defBgm) && ssBgmById(defBgm).url ? '' : ' disabled') + '>' + ssBgmPlayLabel(defBgm) + '</button>' +
          '<div id="ssBgmTrimLine" style="flex-basis:100%;font-size:11px;opacity:.8;margin-top:2px">' + ssBgmTrimLineHtml(defBgm) + '</div>' +
          '<div id="ssBgmTrimRow" style="flex-basis:100%">' + ssBgmTrimRowHtml(defBgm) + '</div>' +
          '<select id="ssRenderDesign" aria-label="디자인 세트 / 3단 프리셋" title="🎞️ 3단 프리셋을 고르면 상·하단 띠까지 시안 디자인으로 바뀝니다. 클래식·배지 스타일은 지금처럼 위아래 검은 띠 고정입니다." ' +
            'style="padding:6px 8px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:rgba(0,0,0,.35);color:inherit;font-size:12px">' +
            '<option value="classic"' + (defDesign === 'classic' ? ' selected' : '') + '>🎬 클래식 — 배지 없음 (기본)</option>' +
            '<optgroup label="🎞️ 3단 프리셋 (상·하단 띠까지)">' +
              '<option value="auto3tier"' + (defDesign === 'auto3tier' ? ' selected' : '') + '>🤖 3단 자동 — 제목·대본 보고 고르기</option>' +
              '<option value="idol_3tier"' + (defDesign === 'idol_3tier' ? ' selected' : '') + '>🎤 1번 예능·아이돌 3단</option>' +
              '<option value="gauge_3tier"' + (defDesign === 'gauge_3tier' ? ' selected' : '') + '>🔧 2번 이슈·복원 게이지 3단</option>' +
              '<option value="hook_3tier"' + (defDesign === 'hook_3tier' ? ' selected' : '') + '>📌 3번 지식·이슈 훅 3단</option>' +
              '<option value="cine_3tier"' + (defDesign === 'cine_3tier' ? ' selected' : '') + '>🎞️ 5번 시네마틱 3단</option>' +
            '</optgroup>' +
            '<optgroup label="가운데 배지 스타일만">' +
              '<option value="glass"' + (defDesign === 'glass' ? ' selected' : '') + '>🧊 유리 KPI 배지</option>' +
              '<option value="news"' + (defDesign === 'news' ? ' selected' : '') + '>📺 통계 상자 배지</option>' +
              '<option value="coral"' + (defDesign === 'coral' ? ' selected' : '') + '>🍊 코랄 알약 배지</option>' +
              '<option value="mint"' + (defDesign === 'mint' ? ' selected' : '') + '>🌿 민트 알약 배지</option>' +
            '</optgroup>' +
          '</select>' +
          '<span style="flex-basis:100%;display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:2px">' +
            '<b style="font-size:11.5px">🧩 가운데 배지</b>' +
            ssPartSelectHtml('ssRenderStatTheme', '배지', (rnd.partsTheme || {}).stat) +
            '<span style="font-size:11px;opacity:.65">🎞️ 3단 프리셋을 고르면 상·하단 띠까지 시안 디자인 · 나머지는 클래식 검은 띠 고정</span>' +
          '</span>' +
          '<input id="ssRenderStart" type="text" inputmode="numeric" value="' + esc(rnd.startTime || '') + '" ' +
            'placeholder="시작 시간 (예: 02:15)" title="원본에서 이 지점부터 30~45초를 때어 쇼츠로 만듭니다 (MM:SS / HH:MM:SS / 초)" ' +
            'style="width:132px;padding:6px 9px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:rgba(0,0,0,.28);color:inherit;font-size:12px" />' +
          '<input id="ssRenderCredit" type="text" value="' + esc(defCredit) + '" placeholder="설명란 출처 (영상 화면엔 미표기)" ' +
            'style="flex:1;min-width:160px;padding:6px 9px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:rgba(0,0,0,.28);color:inherit;font-size:12px" />' +
          '<button type="button" class="ss-mini strong" data-ss="render"' + (rnd.busy ? ' disabled' : '') + '>' +
            (rnd.busy ? '⏳ 만드는 중…' : '🎬 자동 영상 만들기') + '</button>' +
        '</div>' +
        '<div class="ssedit-toggle-row">' +
          '<button type="button" class="ss-mini' + (ssEp().open ? ' strong' : '') + '" data-ss="editpanel" aria-expanded="' + (ssEp().open ? 'true' : 'false') + '">' +
            (ssEp().open ? '▾ 편집 접기' : '✂️ 편집 — 컷 · 크롭/확대 · 원본 소리 · 미리보기') + '</button>' +
          (ssEp().cuts.length ? '<span class="ss-ep-chip">컷 ' + ssEp().cuts.length + '개</span>' : '') +
          (Number(ssEp().zoom) > 1 ? '<span class="ss-ep-chip">줌 ' + Number(ssEp().zoom).toFixed(2) + 'x</span>' : '') +
          (Number(ssEp().orig) > 0 ? '<span class="ss-ep-chip">원본 ' + Number(ssEp().orig) + '%</span>' : '') +
          ((Number(ssEp().crop.top) || Number(ssEp().crop.bottom) || Number(ssEp().crop.left) || Number(ssEp().crop.right))
            ? '<span class="ss-ep-chip">크롭</span>' : '') +
        '</div>' +
        (ssEp().open ? ssEditPanelHtml(p) : '') +
        '<div style="margin-top:4px;font-size:11px;opacity:.65">시작 시간을 비우면 원본에서 가장 반응이 좋은 구간을 자동으로 찾고, 적으면 그 지점부터 30~45초를 때어 씁니다.<br>✨ 화려한 효과 기본 적용 — 자막 팝인·핵심어 하이라이트·컷 전환 줌·핵심 숫자 배지·구독 아웃트로·효과음·BGM 자동 덕킹.</div>' +
        (rnd.busy ? '<div style="margin-top:6px;font-size:12px">' +
          (rnd.mode === 'tablet'
            ? ('📱 태블릿에서 렌더링 중… ' + Math.max(0, Math.min(100, Number(rnd.progress) || 0)) + '%' +
               (rnd.stage ? ' · ' + esc(rnd.stage) : ''))
            : ('⏳ GitHub 서버에서 렌더링 중… (' + esc(rnd.status || 'queued') + ')')) +
          (rnd.htmlUrl ? ' <a href="' + esc(rnd.htmlUrl) + '" target="_blank" rel="noopener">실행 보기 ↗</a>' : '') +
          '</div>' : '') +
        (rnd.busy && rnd.mode === 'tablet' ? '<div style="margin-top:4px;height:6px;border-radius:99px;background:rgba(255,255,255,.12);overflow:hidden">' +
          '<div style="height:100%;width:' + Math.max(0, Math.min(100, Number(rnd.progress) || 0)) + '%;background:linear-gradient(90deg,#5ef1c0,#7aa2ff);transition:width .4s"></div></div>' : '') +
        (rnd.error ? '<div style="margin-top:6px;font-size:12px;color:#ff8a8a">❌ ' + esc(rnd.error) + ' ' +
          (rnd.htmlUrl ? '<a href="' + esc(rnd.htmlUrl) + '" target="_blank" rel="noopener">로그 보기 ↗</a>' : '') + '</div>' : '') +
        (rnd.error && rnd.logTail && rnd.logTail.length ? '<pre style="margin-top:4px;font-size:10.5px;line-height:1.45;max-height:110px;overflow:auto;background:rgba(0,0,0,.4);padding:6px 8px;border-radius:8px">' + esc(rnd.logTail.join('\n')) + '</pre>' : '') +
        (rnd.mp4Url ? '<div style="margin-top:10px">' +
          '<div style="font-size:11px;opacity:.7;margin-bottom:4px">' + (rnd.mode === 'tablet' ? '📱 태블릿이 만든 영상' : '▶️ 완성 영상') +
            (rnd.speed ? ' · ' + ssSpeedTag(rnd.speed) : '') + (rnd.reuseBase ? ' · 🧩 자막만 교체' : '') +
            (rnd.mode === 'tablet' ? ' · ' + ssVoiceTag(rnd.voice, rnd.channel || shortsState.channel) : '') +
            ' 미리보기 — 받기 전에 바로 재생해 보세요</div>' +
          '<video controls playsinline preload="metadata"' + (rnd.thumbUrl ? ' poster="' + esc(rnd.thumbUrl) + '"' : '') +
            ' style="width:100%;max-height:420px;border-radius:12px;background:#000;display:block" src="' + esc(rnd.mp4Url) + '"></video>' +
          '</div>' : '') +
        (rnd.mp4Url ? '<div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap">' +
          '<a class="ss-mini strong" href="' + esc(rnd.mp4Url) + '" target="_blank" rel="noopener" style="text-decoration:none">⬇️ 완성 영상(MP4) 받기</a>' +
          (rnd.bridgeVideoUrl && rnd.bridgeVideoUrl !== rnd.mp4Url
            ? '<a class="ss-mini" href="' + esc(rnd.bridgeVideoUrl) + '" target="_blank" rel="noopener" style="text-decoration:none">🔁 서버 경유로 받기</a>' : '') +
          (rnd.thumbUrl ? '<a class="ss-mini" href="' + esc(rnd.thumbUrl) + '" target="_blank" rel="noopener" style="text-decoration:none">🖼️ 썸네일 받기</a>' : '') +
          '<button type="button" class="ss-mini primary" data-ss="publish_open">🚀 유튜브 예약 + 노션 등록</button>' +
        '</div>' + ssPublishPanelHtml(r, p, rnd) : '') +
      '</div></div>');
    if (dopa.fixes && dopa.fixes.length) {
      out.push('<ul class="ss-fixes">' + dopa.fixes.map(function (f) { return '<li>' + esc(f) + '</li>'; }).join('') + '</ul>');
    }

    /* 1. 썸네일 + 제목 */
    var editTitles = !!shortsState.editOpen.titles;
    out.push('<section class="ss-card">' +
      '<div class="ss-card-head"><h3>🖼️ 썸네일 문구 &amp; 제목</h3>' +
        '<div class="ss-card-acts">' + ssEditBtn('titles', editTitles) + ssCopyBtn('titles', '복사') + '</div></div>' +
      (editTitles
        ? '<div class="ss-edit-grid">' +
            '<label class="ss-edit-row"><span>썸네일 문구</span>' + ssEditBox('thumbMain', p, 2) + '</label>' +
            '<label class="ss-edit-row"><span>보조 문구</span>' + ssEditBox('thumbSub', p, 2) + '</label>' +
            '<label class="ss-edit-row"><span>제목' + (r.channel === 'jp' ? ' (일본어)' : '') + '</span>' + ssEditBox('title', p, 2) + '</label>' +
            '<label class="ss-edit-row"><span>영어 제목</span>' + ssEditBox('titleEn', p, 2) + '</label>' +
            '<label class="ss-edit-row"><span>일본어 제목</span>' + ssEditBox('titleJa', p, 2) + '</label>' +
          '</div>' +
          '<p class="ss-note">고친 내용은 <b>복사</b>·<b>📨 회의실로 바로 보내기</b>에 그대로 들어갑니다.</p>'
        : '<div class="ss-thumb"><span class="ss-thumb-main">' + esc(p.thumbMain || '—') + '</span>' +
          (p.thumbSub ? '<span class="ss-thumb-sub">' + esc(p.thumbSub) + '</span>' : '') + '</div>' +
          '<dl class="ss-dl">' +
          '<dt>제목' + (r.channel === 'jp' ? ' (일본어)' : '') + '</dt><dd>' + esc(p.title || '—') + '</dd>' +
          (p.titleEn ? '<dt>영어 제목</dt><dd>' + esc(p.titleEn) + '</dd>' : '') +
          (p.titleJa ? '<dt>일본어 제목</dt><dd>' + esc(p.titleJa) + '</dd>' : '') +
          '</dl>') +
      '</section>');

    /* 2. 상단 고정 제목 */
    var editPinned = !!shortsState.editOpen.pinned;
    out.push('<section class="ss-card">' +
      '<div class="ss-card-head"><h3>🔝 상단 고정 제목 (2줄)</h3>' +
        '<div class="ss-card-acts">' + ssEditBtn('pinned', editPinned) + ssCopyBtn('pinned', '복사') + '</div></div>' +
      (editPinned
        ? ssEditBox('pinnedTitle', p, 2) + '<p class="ss-note">줄바꿈(Enter)으로 두 줄을 나눕니다.</p>'
        : '<p class="ss-pinned">' + ((p.pinnedTitle || []).map(function (line) {
            return '<span>' + esc(line) + '</span>';
          }).join('') || '—') + '</p>') +
      '</section>');

    /* 3. 대본 */
    var editScript = !!shortsState.editOpen.script;
    out.push('<section class="ss-card">' +
      '<div class="ss-card-head"><h3>🎙️ 내레이션 대본 <small id="ssScriptStat">' + stat.chars + '자 · 약 ' + stat.sec + '초' + (stat.edited ? ' · ✏️ 수정본' : '') + '</small></h3>' +
        '<div class="ss-card-acts">' + ssEditBtn('script', editScript) + ssCopyBtn('script', '복사') + '</div></div>' +
      (script.note && !editScript ? '<p class="ss-note">' + esc(script.note) + '</p>' : '') +
      (editScript ? ssEditBox('script', p, 8) : '<pre class="ss-script">' + esc(p.script || '') + '</pre>') +
      '</section>');

    /* 3-2. 화면 자막 — 한 줄씩 직접 수정 (렌더에 그대로 반영) */
    var subCount = ssSubsRaw(p).filter(function (s) { return String(s || '').trim(); }).length;
    out.push('<section class="ss-card" id="ssSubsCard">' +
      '<div class="ss-card-head"><h3>💬 화면 자막 <small>' + subCount + '줄 · 줄별 수정</small></h3>' +
        '<button type="button" class="ss-mini" data-ss="copy:subs">복사</button></div>' +
      ssSubEditorHtml(p) +
      '</section>');

    /* 4. 고정 댓글 */
    var editComment = !!shortsState.editOpen.comment;
    out.push('<section class="ss-card">' +
      '<div class="ss-card-head"><h3>📌 고정 댓글</h3>' +
        '<div class="ss-card-acts">' + ssEditBtn('comment', editComment) + ssCopyBtn('comment', '복사') + '</div></div>' +
      (editComment ? ssEditBox('pinnedComment', p, 4) : '<p class="ss-comment">' + ssMultiLine(p.pinnedComment || '—') + '</p>') +
      '</section>');

    /* 5. 설명란 */
    var editDesc = !!shortsState.editOpen.desc;
    out.push('<section class="ss-card">' +
      '<div class="ss-card-head"><h3>📝 설명란 &amp; 해시태그</h3>' +
        '<div class="ss-card-acts">' + ssEditBtn('desc', editDesc) + ssCopyBtn('desc', '복사') + '</div></div>' +
      (editDesc
        ? '<div class="ss-edit-grid">' +
            '<label class="ss-edit-row"><span>설명란</span>' + ssEditBox('description', p, 6) + '</label>' +
            '<label class="ss-edit-row"><span>해시태그 (공백으로 구분)</span>' + ssEditBox('hashtags', p, 2) + '</label>' +
          '</div>'
        : '<pre class="ss-desc">' + esc(p.description || '—') + '</pre>' +
          ((p.hashtags && p.hashtags.length) ? '<p class="ss-hashtags">' + p.hashtags.map(function (h) { return esc(h); }).join(' ') + '</p>' : '')) +
      '</section>');

    /* 6. 팩트·리스크 */
    if ((p.facts && p.facts.length) || p.risk) {
      out.push('<section class="ss-card">' +
        '<div class="ss-card-head"><h3>🧾 팩트 · 리스크</h3></div>' +
        ((p.facts && p.facts.length) ? '<ul class="ss-facts">' + p.facts.map(function (f) { return '<li>' + esc(f) + '</li>'; }).join('') + '</ul>' : '') +
        (p.risk ? '<p class="ss-risk">🛡️ ' + esc(p.risk) + '</p>' : '') +
        '</section>');
    }

    /* 클립 검색어 — 후보 목록은 위 1단계 카드에 그대로 남아 있다 */
    var c2 = r.clips || {};
    var links2 = c2.searchLinks || [];
    if (links2.length) {
      out.push('<section class="ss-card">' +
        '<div class="ss-card-head"><h3>🔎 대본이 뽑은 검색어</h3><small>다른 클립도 찾아볼 때</small></div>' +
        '<div class="ss-links">' + links2.map(function (l) {
          var label = l.lang === 'ko' ? '🇰🇷' : l.lang === 'en' ? '🇺🇸' : '🇯🇵';
          return '<a class="ss-link" href="' + esc(l.url) + '" target="_blank" rel="noopener">' + label + ' ' + esc(l.query) + '</a>';
        }).join('') + '</div></section>');
    }

    out.push('<p class="ss-foot">무료 AI(글쓰기 ' + esc(r.providerLabel || r.provider || '—') + ' · 검수 ' +
      esc((dopa.reviewer && dopa.reviewer.label) || '—') + ') · 피클 토큰 0 · 결과는 이 기기에만 저장됩니다</p>');
    out.push('</section>');
    return out.join('');
  }

  function shortsBodyHtml() {
    var out = [];
    var headBusy = shortsState.running || shortsState.clipsBusy;
    out.push('<div class="ai-head ss-head">' +
      '<div class="ai-head-text">' +
      '<h2><span aria-hidden="true">🎬</span> 쇼츠 제작실</h2>' +
      '<p class="ai-sub" data-state="' + (shortsState.error ? 'error' : (headBusy ? 'busy' : 'idle')) + '">' +
      esc(shortsState.running
        ? '2단계 · 대본 썰는 중… ' + ssChannelLabel(shortsState.channel) + ' · 보통 10~25초'
        : (shortsState.clipsBusy
          ? '1단계 · 실제 클립 찾는 중… ' + ssChannelLabel(shortsState.channel)
          : '① 클립 후보 고르기 → ② 영상 올리면 AI가 직접 보고 대본 쓰기')) + '</p>' +
      '</div>' +
      '<div class="ai-head-actions">' +
      '<input id="ssDriveFileInput" type="file" accept="video/*" style="display:none" />' +
      ((shortsState.render && shortsState.render.mp4Url)
        ? '<a class="ai-btn ghost" href="' + esc(shortsState.render.mp4Url) + '" target="_blank" rel="noopener">⬇️ 완성 영상</a>'
        : '') +
      '<button type="button" class="ai-btn ghost" data-ss="close">돌아가기</button>' +
      '</div></div>');

    out.push(ssChannelsHtml());
    out.push(ssIdeasHtml());
    out.push(ssAnalyzeChoiceHtml());
    out.push(ssVideoGateHtml());
    out.push(ssPasteHtml());

    out.push('<section class="ai-card ss-form">' +
      '<label class="ai-field"><span>주제 / 소재</span>' +
      '<span class="ss-input-row">' +
      '<textarea id="ssTopic" rows="3" maxlength="500" aria-label="주제 / 소재" placeholder="예: 일본 편의점 도시락이 한국보다 두 배 비싼데도 줄 서는 이유 (기사 제목·URL 만 붙여넣어도 됩니다)" ' +
      (ssBusy() ? 'disabled' : '') + '>' + esc(shortsState.topic) + '</textarea>' +
      ssMicBtn('topic', '주제 음성 입력', ssBusy()) + '</span>' +
      ssMicHint('topic') + '</label>' +
      '<label class="ai-field"><span>참고 링크 · 메모 <small>(선택)</small></span>' +
      '<span class="ss-input-row">' +
      '<textarea id="ssNotes" rows="2" maxlength="2000" aria-label="참고 링크 · 메모 (선택)" placeholder="유튜브 링크를 넣으면 그 영상이 후보 맨 위에 올라갑니다 · 확인된 수치, 꼭 넣을 문구, 금지 사항" ' +
      (ssBusy() ? 'disabled' : '') + '>' + esc(shortsState.notes) + '</textarea>' +
      ssMicBtn('notes', '참고 메모 음성 입력', ssBusy()) + '</span>' +
      ssMicHint('notes') + '</label>' +
      '<div class="ai-actions">' +
      (shortsState.clipsBusy
        ? '<button type="button" class="ai-btn danger" data-ss="stop">■ 그만 찾기</button>'
        : (shortsState.running
          ? '<button type="button" class="ai-btn danger" data-ss="stop">■ 그만 썰기</button>'
          : '<button type="button" class="ai-btn primary" data-ss="findclips">🔍 1단계: 실제 클립 후보 찾기</button>')) +
      '<span class="ai-time-hint">1단계 유튜브 실검색 6~8개 · 2단계 영상 파일을 올려야 대본 · 도파민 검수까지</span>' +
      '</div></section>');

    if (shortsState.error) out.push('<p class="ai-error">⚠️ ' + esc(shortsState.error) + '</p>');

    out.push(ssCandidatesHtml());
    out.push(ssResultHtml());
    return out.join('');
  }

  function renderShortsRoom() {
    var box = $('#ssScroll');
    if (!box) return;
    keepScroll(box, function () { box.innerHTML = shortsBodyHtml(); });
    ssVoiceSetUI();
    ssPrevSize();
    /* 첫 진입(딥링크 ?view=shorts 포함)이면 추천 주제를 한 번 뽑아 둔다 */
    if (shortsState.open && !shortsState._ideasTried && !shortsState.ideasBusy && !shortsState.ideas.length) {
      shortsState._ideasTried = true;
      setTimeout(function () { if (shortsState.open) ssLoadIdeas(false); }, 200);
    }
  }

  /* ── 열기/닫기 ─────────────────────────────────────────────── */
  function openShortsRoom() {
    shortsState.open = true;
    ui.shortsOpen = true;
    ui.officeOpen = false;
    ui.boardOpen = false;
    closeDrawer();
    renderAll();
    var sc = $('#ssScroll');
    if (sc) sc.scrollTop = 0;
    if (!shortsState.topic) {
      var t = $('#ssTopic');
      if (t) setTimeout(function () { try { t.focus(); } catch (e) { /* ignore */ } }, 140);
    }
    /* 열면 추천 주제를 미리 띄워 둔다(10분 지났으면 새로) */
    var fresh = shortsState.ideas.length && (Date.now() - shortsState.ideasAt) < 10 * 60 * 1000;
    if (!fresh && !shortsState.ideasBusy) {
      setTimeout(function () { if (shortsState.open) ssLoadIdeas(false); }, 250);
    }
    /* 📱 태블릿 렌더 워커가 켜져 있는지 한 번 확인(30초 캐시) — 렌더 전에 미리 보이게 */
    if (ssRenderMode() !== 'github') {
      setTimeout(function () { if (shortsState.open) ssTabletRenderCheck(false); }, 600);
    }
    autoRefreshVisible();
  }
  function closeShortsRoom() {
    shortsState.open = false;
    ui.shortsOpen = false;
    if (ssVoice.listening) ssVoiceStop(true);
    renderAll();
  }

  /* ── 실행 ──────────────────────────────────────────────────── */
  function ssHeaders() {
    return functionHeaders({ 'Content-Type': 'application/json' });
  }

  function ssFnUrl() {
    var url = CFG.aiMeetingFunctionUrl || ((CFG.supabaseUrl || '') + '/functions/v1/run-ai-meeting');
    return (url && url.indexOf('http') === 0) ? url : '';
  }

  /* ── 🔥 추천 주제 5개 (다른 주제 뽑기) ───────────────────────
     숏까뜨 모드(💜 리센느 집중 / 🔥 연예·이슈 종합)나 채널을 바꾸면 진행 중이던
     요청을 끊고 **바뀐 모드로 다시 뽑는다**. 늦게 도착한 옛 모드 응답은 요청 번호가
     달라 버린다 — 화면에 켜진 모드와 목록이 어긋나지 않게. */
  function ssIdeasKey(channel, skMode) {
    var ch = channel || shortsState.channel;
    return ch + (ch === 'sk' ? ':' + (skMode || shortsState.skMode || 'rescene') : '');
  }
  function ssModeLabel(mode) {
    var m = mode || shortsState.skMode;
    return m === 'general' ? '🔥 연예·이슈 종합' : '💜 리센느 집중';
  }
  function ssIdeasKeyLabel(key) {
    var p = String(key || '').split(':');
    if (!p[0]) return '';
    return ssChannelLabel(p[0]) + (p[0] === 'sk' ? ' · ' + ssModeLabel(p[1]) : '');
  }
  function ssAbortIdeas() {
    if (ssIdeasAbort) { try { ssIdeasAbort.abort(); } catch (e) { /* ignore */ } }
    ssIdeasAbort = null;
  }

  async function ssLoadIdeas(refresh) {
    var url = ssFnUrl();
    if (!url) { toast('AI 함수 주소가 설정되지 않았습니다.'); return; }
    var reqChannel = shortsState.channel;
    var reqSkMode = shortsState.skMode;
    var reqKey = ssIdeasKey(reqChannel, reqSkMode);
    var reqSeq = ++ssIdeasSeq;
    ssAbortIdeas();                       /* 같은 모드 재요청·모드 변경 모두 최신 요청만 남긴다 */
    var avoid = (shortsState.ideasKey === reqKey ? (shortsState.ideas || []) : [])
      .map(function (x) { return x.title || ''; }).filter(Boolean);
    shortsState.ideasBusy = true;
    shortsState.ideasError = null;
    shortsState.ideasReq = reqKey;
    renderShortsRoom();
    var ac = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    ssIdeasAbort = ac;
    var timer = setTimeout(function () { if (ac) { try { ac.abort(); } catch (e) { /* ignore */ } } }, 75000);
    try {
      var init = {
        method: 'POST',
        headers: ssHeaders(),
        body: JSON.stringify({ action: 'topic_ideas', channel: reqChannel, skMode: reqSkMode, avoid: avoid, refresh: refresh === true }),
        cache: 'no-store'
      };
      if (ac) init.signal = ac.signal;
      var res = await fetch(url, init);
      var data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (reqSeq !== ssIdeasSeq) return;      /* 더 새 요청(모드·채널 변경)이 있으면 이 결과는 버린다 */
      if (!res.ok || !data || data.ok === false) {
        throw new Error((data && (data.message || data.error)) || ('HTTP ' + res.status));
      }
      shortsState.ideas = Array.isArray(data.ideas) ? data.ideas : [];
      shortsState.ideasKey = reqKey;
      shortsState.ideasAt = Date.now();
      shortsState.ideasProvider = data.providerLabel || '';
      shortsState.ideasError = shortsState.ideas.length ? null : '추천 주제가 비어 있어요. 한 번 더 눌러 주세요.';
      ssSaveSoon();
    } catch (e) {
      if (reqSeq !== ssIdeasSeq) return;
      shortsState.ideasError = (e && e.name === 'AbortError')
        ? '추천 주제를 뽑다가 시간이 넘었습니다. 한 번 더 눌러 주세요.'
        : '추천 주제를 못 뽑았습니다 — ' + ((e && e.message) || '알 수 없는 오류');
    } finally {
      clearTimeout(timer);
      if (reqSeq === ssIdeasSeq) {
        shortsState.ideasBusy = false;
        shortsState.ideasReq = '';
        if (ssIdeasAbort === ac) ssIdeasAbort = null;
        renderShortsRoom();
      }
    }
  }

  /* ── 1단계: 실제 클립 후보 찾기 ─────────────────────────────── */
  async function ssFindClips(opts) {
    opts = opts || {};
    if (ssBusy()) return;
    var topic = String(opts.topic != null ? opts.topic : shortsState.topic || '').trim();
    if (!topic) {
      toast('주제/소재를 먼저 넣어 주세요.');
      var t = $('#ssTopic');
      if (t) t.focus();
      return;
    }
    var url = ssFnUrl();
    if (!url) { toast('AI 함수 주소가 설정되지 않았습니다.'); return; }

    if (opts.topic != null) shortsState.topic = topic;
    shortsState.clipsBusy = true;
    shortsState.clipsError = null;
    shortsState.clipsTopic = topic;
    shortsState.clipsNote = String(shortsState.notes || '').trim();
    shortsState.selectedVideoId = '';
    if (ssVoice.listening) ssVoiceStop(true);
    renderShortsRoom();

    ssClipAbort = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    var timer = setTimeout(function () { if (ssClipAbort) { try { ssClipAbort.abort(); } catch (e) { /* ignore */ } } }, SS_CLIP_TIMEOUT_MS);
    shortsState.clipsStartedAt = Date.now();
    clearInterval(ssTickTimer);
    ssTickTimer = setInterval(function () {
      if (!shortsState.clipsBusy) { clearInterval(ssTickTimer); return; }
      var el = document.querySelector('.ss-head .ai-sub');
      if (el) el.textContent = '1단계 · 실제 클립 찾는 중… ' + ssChannelLabel(shortsState.channel) + ' · ' + Math.round((Date.now() - shortsState.clipsStartedAt) / 1000) + '초';
    }, 1000);

    try {
      var init = {
        method: 'POST',
        headers: ssHeaders(),
        body: JSON.stringify({ action: 'clip_search', channel: shortsState.channel, skMode: shortsState.skMode, topic: topic, notes: shortsState.clipsNote }),
        cache: 'no-store'
      };
      if (ssClipAbort) init.signal = ssClipAbort.signal;
      var res = await fetch(url, init);
      var data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!res.ok || !data || data.ok === false) {
        throw new Error((data && (data.message || data.error)) || ('HTTP ' + res.status));
      }
      shortsState.candidates = Array.isArray(data.candidates) ? data.candidates : [];
      shortsState.clipsAt = Date.now();
      shortsState.clipsError = shortsState.candidates.length ? null : (data.note || '클립 후보가 없습니다.');
      shortsState.result = null;
      shortsState.error = null;
      ssSave();
      toast('🎞️ 클립 후보 ' + shortsState.candidates.length + '개 · 마음에 드는 영상을 골라 주세요');
    } catch (e) {
      shortsState.clipsError = (e && e.name === 'AbortError')
        ? '클립을 찾다가 75초가 넘어 멈췄습니다. 잠시 뒤 다시 눌러 주세요.'
        : '클립을 찾지 못했습니다 — ' + ((e && e.message) || '알 수 없는 오류');
    } finally {
      shortsState.clipsBusy = false;
      clearTimeout(timer);
      clearInterval(ssTickTimer);
      ssClipAbort = null;
      renderShortsRoom();
    }
  }

  /* ── 2단계: 대본은 '올린 영상'을 AI가 직접 보고 쓴다 ──────────────
     영상 파일(드라이브 영상)이 없으면 대본을 짜지 않는다. 예전에는 이 자리에서
     제목·설명만으로 shorts_studio 를 불러 대본을 썼는데, 그 경로를 없애고
     analyze_drive_video(화면+소리 직접 분석)로만 보낸다. */
  async function ssMakeScript(videoId, opts) {
    opts = opts || {};
    if (shortsState.running || (shortsState.analyze && shortsState.analyze.busy)) return;
    /* 영상 파일 없이는 대본을 짜지 않는다 — 예전 videoId(유튜브 ID)만으로는 절대 안 쓴다 */
    var fileId = ssUploadedVideoId();
    if (!fileId) {
      toast('영상 파일을 먼저 올려 주세요 — 파일 없이는 대본을 짜지 않습니다.');
      ssOpenVideoGate();
      return;
    }
    return ssAnalyzeVideo(fileId, shortsState.videoName || '', opts);
  }

  /* ── 📁 Google Drive 쇼츠 업로드함 최신 영상 목록 ───────────────── */
  async function ssLoadDriveList() {
    var url = ssFnUrl();
    if (!url) { toast('AI 함수 주소가 설정되지 않았습니다.'); return; }
    shortsState.driveList = { busy: true, open: true, files: [], error: '' };
    renderShortsRoom();
    try {
      var res = await fetch(url, {
        method: 'POST',
        headers: ssHeaders(),
        body: JSON.stringify({ action: 'drive_list' })
      });
      var data = await res.json();
      if (!res.ok || !data || !data.ok) {
        shortsState.driveList = { busy: false, open: true, files: [], error: (data && data.message) ? data.message : ('조회 실패 (' + res.status + ')') };
      } else {
        shortsState.driveList = { busy: false, open: true, files: data.files || [], error: '' };
      }
    } catch (e) {
      shortsState.driveList = { busy: false, open: true, files: [], error: (e && e.message) ? e.message : '네트워크 오류' };
    }
    renderShortsRoom();
  }

  function ssPickDriveFile(id, name) {
    if (!id) return;
    if (!shortsState.render) shortsState.render = {};
    shortsState.render.sourceUrl = 'drive:' + id;
    shortsState.videoName = String(name || '');
    ssSave();
    renderShortsRoom();
    /* 대본이 이미 있으면 절대 자동으로 새로 짜지 않는다 — 유지/새로 짜기를 고르게 한다 */
    if (ssHasScript()) {
      shortsState.analyzeChoice = { fileId: id, name: String(name || '') };
      toast('📁 영상만 연결했습니다 — 대본은 그대로 둘지, 새로 짤지 골라 주세요');
      renderShortsRoom();
      return;
    }
    toast('📁 선택됨: ' + (name || id) + ' — AI가 이 영상을 직접 봅니다');
    ssAnalyzeVideo(id, name || '');
  }

  /* 지금 대본용으로 고른 영상 파일(드라이브 id) — 이게 없으면 대본을 짜지 않는다 */
  function ssUploadedVideoId() {
    var id = ssDriveIdFromUi();
    if (id) return id;
    var raw = String((shortsState.render && shortsState.render.sourceUrl) || '');
    var m = raw.match(/drive:([A-Za-z0-9_-]{10,})/) || raw.match(/\/d\/([A-Za-z0-9_-]{10,})/);
    return m ? m[1] : '';
  }

  /* ── 🧠 올린 영상(드라이브)을 AI가 직접 보고 대본 짜기 ────────────
     화면에 지금 고른 영상(drive:<id>)을 서버로 넘기면, 서버가 그 영상을 Gemini 에게
     그대로 보여 주고(화면+소리) 대본·제목·자막·도파민·추천 시작 시간을 받아 온다. */
  function ssDriveIdFromUi() {
    var el = document.getElementById('ssRenderSrc');
    var raw = el ? String(el.value || '') : String((shortsState.render && shortsState.render.sourceUrl) || '');
    var m = raw.match(/drive:([A-Za-z0-9_-]{10,})/) || raw.match(/\/d\/([A-Za-z0-9_-]{10,})/);
    return m ? m[1] : '';
  }

  async function ssAnalyzeVideo(fileId, fileName, opts) {
    opts = opts || {};
    if (shortsState.analyze && shortsState.analyze.busy) return;
    var url = ssFnUrl();
    if (!url) { toast('AI 함수 주소가 설정되지 않았습니다.'); return; }
    var id = String(fileId || '').trim() || ssDriveIdFromUi();
    if (!id) {
      toast('먼저 📤 영상을 올리거나 📁 드라이브 최신 영상 고르기로 영상을 골라 주세요 — 파일 없이는 대본을 짜지 않습니다.');
      ssOpenVideoGate();
      return;
    }
    var topic = String(shortsState.topic || '').trim();
    shortsState.analyze = {
      busy: true, fileId: id, fileName: String(fileName || ''),
      error: '', startedAt: Date.now()
    };
    if (fileName) shortsState.videoName = String(fileName);
    shortsState.error = null;
    if (!shortsState.render) shortsState.render = {};
    shortsState.render.sourceUrl = 'drive:' + id;
    if (ssVoice.listening) ssVoiceStop(true);
    renderShortsRoom();

    ssAbort = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    var timer = setTimeout(function () { if (ssAbort) { try { ssAbort.abort(); } catch (e) { /* ignore */ } } }, SS_ANALYZE_TIMEOUT_MS);
    clearInterval(ssTickTimer);
    ssTickTimer = setInterval(function () {
      if (!shortsState.analyze || !shortsState.analyze.busy) { clearInterval(ssTickTimer); return; }
      var el = document.querySelector('.ss-head .ai-sub');
      if (el) {
        var sec = Math.round((Date.now() - shortsState.analyze.startedAt) / 1000);
        el.textContent = '🧠 올린 영상을 직접 보고 대본 쓰는 중… ' + sec + '초 (보통 40~90초)';
      }
    }, 1000);

    try {
      var init = {
        method: 'POST',
        headers: ssHeaders(),
        body: JSON.stringify({
          action: 'analyze_drive_video',
          channel: shortsState.channel,
          skMode: shortsState.skMode,
          driveFileId: id,
          topicHint: topic,
          excludeTitles: ssTitleSeen()
        }),
        cache: 'no-store'
      };
      if (ssAbort) init.signal = ssAbort.signal;
      var res = await fetch(url, init);
      var data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!res.ok || !data || data.ok === false) {
        throw new Error((data && (data.message || data.error)) || ('HTTP ' + res.status));
      }
      shortsState.result = data;
      shortsState.at = Date.now();
      shortsState.edits = {};
      shortsState.editOpen = {};
      shortsState.selectedVideoId = '';
      if (shortsState.driveList) shortsState.driveList.open = false;
      if (data.topic && !String(shortsState.topic || '').trim()) shortsState.topic = String(data.topic);
      /* 추천 시작 시간과 영상 연결을 자동 주입 — 사용자는 바로 🎬 자동 영상 만들기만 누르면 된다 */
      if (!shortsState.render) shortsState.render = {};
      shortsState.render.sourceUrl = 'drive:' + id;
      if (data.recommendedStartTime) shortsState.render.startTime = String(data.recommendedStartTime);
      if (data.video && data.video.name) {
        shortsState.render.bottomCredit = '출처: ' + String(data.video.name).replace(/\.mp4$/i, '');
      }
      var fresh = ssTitleSet((data && data.package) || {});
      var hist = (shortsState.titleHistory || []).slice();
      fresh.forEach(function (t) { if (hist.indexOf(t) < 0) hist.push(t); });
      shortsState.titleHistory = hist.slice(-40);
      ssSave();
      toast('✅ 영상 직접 보고 대본 완성' +
        (data.dopamine ? ' · 도파민 ' + data.dopamine.score + '/10 ' + (data.dopamine.needsRewrite ? '반려' : 'PASS') : '') +
        (data.recommendedStartTime ? ' · 시작 ' + data.recommendedStartTime : ''));
    } catch (e) {
      if (e && e.name === 'AbortError') {
        shortsState.analyze.error = '영상 분석이 오래 걸려 멈췄습니다(200초). 잠시 뒤 다시 눌러 주세요.';
      } else {
        shortsState.analyze.error = '영상 보고 대본 짜기 실패 — ' + ((e && e.message) || '알 수 없는 오류');
      }
    } finally {
      shortsState.analyze.busy = false;
      clearTimeout(timer);
      clearInterval(ssTickTimer);
      ssAbort = null;
      renderShortsRoom();
    }
  }

  function ssTriggerDriveUpload() {
    var inp = document.getElementById('ssDriveFileInput');
    if (!inp) return;
    inp.value = '';
    inp.onchange = function () {
      var f = inp.files && inp.files[0];
      if (f) ssUploadFileToDrive(f);
    };
    inp.click();
  }

  async function ssUploadFileToDrive(file) {
    var url = ssFnUrl();
    if (!url || !file) return;
    if (!shortsState.render) shortsState.render = {};
    shortsState.render.uploading = true;
    shortsState.render.error = '';
    renderShortsRoom();
    try {
      var res = await fetch(url, {
        method: 'POST',
        headers: ssHeaders(),
        body: JSON.stringify({
          action: 'drive_upload_session',
          fileName: file.name || 'shorts_clip.mp4',
          mimeType: file.type || 'video/mp4'
        })
      });
      var data = await res.json();
      if (!res.ok || !data || !data.ok || !data.uploadUrl) {
        shortsState.render.uploading = false;
        shortsState.render.error = (data && data.message) ? data.message : ('업로드 세션 실패 (' + res.status + ')');
        renderShortsRoom();
        return;
      }
      var putRes = await fetch(data.uploadUrl, {
        method: 'PUT',
        headers: { 'Content-Type': file.type || 'video/mp4' },
        body: file
      });
      if (!putRes.ok) {
        shortsState.render.uploading = false;
        shortsState.render.error = '드라이브 업로드 실패 (' + putRes.status + ')';
        renderShortsRoom();
        return;
      }
      var uploaded = await putRes.json();
      shortsState.render.uploading = false;
      if (uploaded && uploaded.id) {
        shortsState.render.sourceUrl = 'drive:' + uploaded.id;
        toast('📤 드라이브 업로드 & 자동 선택 완료: ' + (uploaded.name || file.name));
        ssLoadDriveList();
        /* 추천 주제·대본 흐름 연결 — 방금 올린 그 영상을 바로 AI가 보게 한다 */
        var hintTopic = String(shortsState.topic || '').trim();
        shortsState.videoName = String(uploaded.name || file.name || '');
        ssSave();
        /* 대본이 이미 있으면 자동으로 새로 짜서 덮어쓰지 않는다 */
        setTimeout(function () {
          if (shortsState.analyze && shortsState.analyze.busy) return;
          if (ssHasScript()) {
            shortsState.analyzeChoice = { fileId: uploaded.id, name: uploaded.name || file.name || '' };
            toast('📤 올렸습니다 — 기존 대본은 그대로 두고 영상만 연결했어요');
            renderShortsRoom();
            return;
          }
          toast('🧠 방금 올린 영상을 AI가 직접 봅니다' + (hintTopic ? ' — ' + hintTopic.slice(0, 24) : ''));
          ssAnalyzeVideo(uploaded.id, uploaded.name || file.name);
        }, 300);
      } else {
        renderShortsRoom();
      }
    } catch (e) {
      shortsState.render.uploading = false;
      shortsState.render.error = (e && e.message) ? e.message : '업로드 오류';
      renderShortsRoom();
    }
  }

  /* ── 📱 태블릿 직접 렌더 (8788 · render/tablet_render_server.py) ──
     태블릿이 켜져 있으면 GitHub Actions 대신 **태블릿이 직접 FFmpeg 로** 렌더한다.
     · 태블릿 렌더 서버가 없으면(꺼짐·미설치) 100% 기존 GitHub Actions 경로로 되돌아간다.
     · 렌더 요청·진행률·완성 MP4 는 모두 tablet-bridge 를 거친다(태블릿 토큰은 브라우저에 없다).
     · 완성 MP4 는 태블릿 터널 주소(Range 지원)로 바로 재생·업로드하고, 막히면 브리지 경유 주소를 쓴다. */
  var ssTabletRender = { checkedAt: 0, available: false, reason: '', busy: false, queue: 0, detail: null, error: '', checking: false };
  var ssTabletPolling = '';

  function ssRenderMode() {
    var m = shortsState.renderMode;
    return (m === 'tablet' || m === 'github') ? m : 'auto';
  }
  function ssRenderModeLabel(m) {
    m = m || ssRenderMode();
    return m === 'tablet' ? '📱 태블릿' : (m === 'github' ? '☁️ GitHub' : '🔀 자동');
  }

  /* ── ⚡ 인코딩 속도 프리셋 · 🧩 자막만 교체 (태블릿 렌더 v1.4.0) ──
     speed: normal(기존과 동일) · hw(퀄컴 HW·1080p) · fast(veryfast crf18) · qc(540p 검수)
     base_cache: 제목·자막을 얹기 전 '중단 영상+오디오'를 태블릿에 남긴다
     reuse_base: 그 캐시로 다운로드·컷·TTS를 건너뛰고 제목·자막만 다시 얹는다(실측 29초) */
  var SS_SPEEDS = [
    { id: 'hw', tag: '⚡ hw 고속', tip: '퀄컴 하드웨어 인코딩 · 1080p · 인코딩 2.9배 빠름 (기본)' },
    { id: 'fast', tag: '🏆 fast 고화질', tip: 'libx264 veryfast crf18 · 1080p · 화질 최우선' },
    { id: 'qc', tag: '🔍 qc 검수', tip: '540×960 초고속 · 검수·초안용 (최종 업로드는 hw/fast 권장)' },
    { id: 'normal', tag: '🛡 normal 기존', tip: 'libx264 medium crf22 · 지금까지와 똑같은 결과' }
  ];
  function ssRenderSpeedId() {
    var s = String(shortsState.renderSpeed || '');
    for (var i = 0; i < SS_SPEEDS.length; i++) if (SS_SPEEDS[i].id === s) return s;
    return 'hw';
  }
  function ssSpeedTag(id) {
    for (var i = 0; i < SS_SPEEDS.length; i++) if (SS_SPEEDS[i].id === id) return SS_SPEEDS[i].tag;
    return '';
  }
  function ssSpeedUiHtml() {
    var cur = ssRenderSpeedId();
    var segs = SS_SPEEDS.map(function (s) {
      var on = s.id === cur;
      return '<button type="button" class="ss-mini' + (on ? ' strong' : '') + '" data-ss="render_speed" data-speed="' + s.id + '"' +
        ' aria-pressed="' + (on ? 'true' : 'false') + '" title="' + s.tip + '" style="white-space:nowrap">' + s.tag + '</button>';
    }).join('');
    var baseOn = shortsState.baseCache !== false;
    var reuseOn = !!shortsState.reuseBase;
    return '<div id="ssSpeedRow" style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;align-items:center">' +
        '<b style="font-size:11.5px;white-space:nowrap">⚡ 인코딩 속도</b>' + segs +
      '</div>' +
      '<div id="ssCacheRow" style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;align-items:center">' +
        '<button type="button" class="ss-mini' + (baseOn ? ' strong' : '') + '" data-ss="toggle_base" aria-pressed="' + (baseOn ? 'true' : 'false') + '"' +
          ' title="첫 렌더 때 제목·자막을 얹기 전 상태(중단 영상+오디오)를 태블릿에 저장합니다. 이후 자막만 고쳐 다시 뽑을 때 씁니다.">' +
          '🧩 중단 캐시 남기기 ' + (baseOn ? 'ON' : 'OFF') + '</button>' +
        '<button type="button" class="ss-mini' + (reuseOn ? ' strong' : '') + '" data-ss="toggle_reuse" aria-pressed="' + (reuseOn ? 'true' : 'false') + '"' +
          ' title="저장된 중단 캐시로 다운로드·컷 편집·TTS를 건너뛰고 상단 제목·하단 자막만 다시 얹습니다(실측 29초). 컷·나레이션이 바뀌면 자동으로 전체 렌더로 돌아갑니다.">' +
          '🔄 자막·제목만 교체 ' + (reuseOn ? 'ON' : 'OFF') + '</button>' +
        '<span id="ssReuseHint" style="font-size:10.5px;line-height:1.45;opacity:.7">' + (reuseOn
          ? '태블릿 전용 · 컷·나레이션이 그대로일 때만 · 캐시가 없으면 자동 전체 렌더 (약 29초)'
          : '태블릿 전용 · 수정할 때 자막만 29초 만에 교체하려면 켜세요') + '</span>' +
      '</div>';
  }
  /* 다시 그리지 않고 선택 상태만 칠한다 — BGM·URL 입력이 날아가지 않게 */
  function ssPaintSpeedUi() {
    var row = document.getElementById('ssSpeedRow');
    if (row) {
      Array.prototype.forEach.call(row.querySelectorAll('[data-ss="render_speed"]'), function (b) {
        var on = b.getAttribute('data-speed') === ssRenderSpeedId();
        b.className = 'ss-mini' + (on ? ' strong' : '');
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }
    var baseBtn = document.querySelector('[data-ss="toggle_base"]');
    if (baseBtn) {
      var onB = shortsState.baseCache !== false;
      baseBtn.className = 'ss-mini' + (onB ? ' strong' : '');
      baseBtn.setAttribute('aria-pressed', onB ? 'true' : 'false');
      baseBtn.textContent = '🧩 중단 캐시 남기기 ' + (onB ? 'ON' : 'OFF');
    }
    var reuseBtn = document.querySelector('[data-ss="toggle_reuse"]');
    if (reuseBtn) {
      var onR = !!shortsState.reuseBase;
      reuseBtn.className = 'ss-mini' + (onR ? ' strong' : '');
      reuseBtn.setAttribute('aria-pressed', onR ? 'true' : 'false');
      reuseBtn.textContent = '🔄 자막·제목만 교체 ' + (onR ? 'ON' : 'OFF');
      var hint = document.getElementById('ssReuseHint');
      if (hint) hint.textContent = onR
        ? '태블릿 전용 · 컷·나레이션이 그대로일 때만 · 캐시가 없으면 자동 전체 렌더 (약 29초)'
        : '태블릿 전용 · 수정할 때 자막만 29초 만에 교체하려면 켜세요';
    }
  }
  /* ── 🎙️ TTS 목소리 (무료 Chirp3-HD 성우) ─────────────────────────
     롱폼 제작실(longform.js VOICES)과 같은 계열의 성우를 쇼츠에서도 고른다.
     · 기본값은 **아무것도 고르지 않은 '채널 기본값'** — 이때는 엔진
       render_shorts.py 의 CHANNEL_VOICE 를 그대로 쓴다.
       → 기존 채널 목소리가 모르게 바뀌지 않는다.
     · 사용자가 직접 고르면 그 채널에만 기억했다가(기기에 저장) 다음에도 같은
       목소리로 만들고, '🤖 채널 기본값'으로 되돌리면 다시 현행 음성으로 돌아간다. */
  var SS_VOICES = [
    /* 남성 */
    { id: 'ko-KR-Chirp3-HD-Enceladus', name: 'Enceladus', desc: '차분한 남성 · 뉴스 톤', sex: 'm' },
    { id: 'ko-KR-Chirp3-HD-Charon', name: 'Charon', desc: '낮고 묵직한 남성 · 무게감', sex: 'm' },
    { id: 'ko-KR-Chirp3-HD-Algenib', name: 'Algenib', desc: '거친 중저음 · 쓸쓸한 이야기', sex: 'm', note: '롱폼 기본' },
    { id: 'ko-KR-Chirp3-HD-Fenrir', name: 'Fenrir', desc: '힘 있고 강한 남성 · 훅', sex: 'm' },
    { id: 'ko-KR-Chirp3-HD-Schedar', name: 'Schedar', desc: '담담한 남성 · 설명', sex: 'm' },
    /* 여성 */
    { id: 'ko-KR-Chirp3-HD-Zephyr', name: 'Zephyr', desc: '밝은 여성 · 산뜻', sex: 'f' },
    { id: 'ko-KR-Chirp3-HD-Laomedeia', name: 'Laomedeia', desc: '발랄한 여성 · 예능', sex: 'f' },
    { id: 'ko-KR-Chirp3-HD-Kore', name: 'Kore', desc: '단단한 여성 · 또렷한 뉴스', sex: 'f' },
    { id: 'ko-KR-Chirp3-HD-Aoede', name: 'Aoede', desc: '산뜻한 여성 · 부드러운 톤', sex: 'f' },
    { id: 'ko-KR-Chirp3-HD-Leda', name: 'Leda', desc: '젊은 여성 · 밝고 경쾌', sex: 'f' },
    { id: 'ko-KR-Chirp3-HD-Vindemiatrix', name: 'Vindemiatrix', desc: '부드러운 여성 · 잔잔한 설명', sex: 'f' }
  ];
  /* 채널 기본값 — 엔진 render_shorts.py 의 CHANNEL_VOICE 와 같은 값(화면에 글자로만 보여 준다) */
  var SS_CHANNEL_VOICE = {
    kr: { label: 'Puck · 밝은 남성', short: 'Puck' },
    jp: { label: 'Umbriel · 편안한 남성', short: 'Umbriel' },
    sk: { label: 'Umbriel · 편안한 남성', short: 'Umbriel' },
    gt: { label: 'Puck · 엔진 기본', short: 'Puck' }
  };
  function ssVoiceById(id) {
    var v = String(id || '');
    for (var i = 0; i < SS_VOICES.length; i++) if (SS_VOICES[i].id === v) return SS_VOICES[i];
    return null;
  }
  function ssChannelVoiceDefault(ch) {
    return SS_CHANNEL_VOICE[String(ch || shortsState.channel)] || SS_CHANNEL_VOICE.kr;
  }
  /* 사용자가 직접 고른 음성만 반환 — '' 이면 채널 기본값(현행 유지) */
  function ssVoiceManual(ch) {
    var key = String(ch || shortsState.channel);
    var v = String((shortsState.voices || {})[key] || '');
    return ssVoiceById(v) ? v : '';
  }
  function ssVoiceTag(id, ch) {
    var v = ssVoiceById(id);
    if (v) return '🎙️ ' + v.name;
    return '🎙️ ' + ssChannelVoiceDefault(ch).short + ' (채널 기본)';
  }
  function ssVoiceHintText() {
    var ch = shortsState.channel;
    var def = ssChannelVoiceDefault(ch);
    var pick = ssVoiceById(ssVoiceManual(ch));
    var ghNote = ssRenderMode() === 'github'
      ? ' ☁️ GitHub 엔진에서는 목소리 선택이 적용되지 않습니다(채널 기본값으로 나감) — 태블릿·자동 모드를 쓰세요.'
      : '';
    if (!pick) {
      return '채널 기본값(' + def.label + ') 그대로 — 지금까지와 같은 목소리로 나갑니다. 바꾸면 그 채널에만 기억합니다.' + ghNote;
    }
    return '이 채널은 ' + pick.name + ' (' + pick.desc + ') 로 만듭니다 · 🤖 채널 기본값을 고르면 ' + def.label + ' 으로 돌아갑니다.' + ghNote;
  }
  function ssVoiceOptionsHtml(groupLabel, sex, cur) {
    var out = '<optgroup label="' + groupLabel + '">';
    SS_VOICES.forEach(function (v) {
      if (v.sex !== sex) return;
      out += '<option value="' + v.id + '"' + (cur === v.id ? ' selected' : '') + '>' +
        v.name + ' — ' + v.desc + (v.note ? ' (' + v.note + ')' : '') + '</option>';
    });
    return out + '</optgroup>';
  }
  function ssVoiceSelectHtml() {
    var ch = shortsState.channel;
    var cur = ssVoiceManual(ch);
    var def = ssChannelVoiceDefault(ch);
    var html = '<select id="ssRenderVoice" aria-label="TTS 목소리 선택" data-ss="render_voice"' +
      ' title="무료 Chirp3-HD 성우입니다. 기본(🤖 채널 기본값)은 지금까지 그 채널이 쓰던 음성 그대로이고, 직접 고르면 이 채널에만 기억합니다."' +
      ' style="flex:1 1 180px;min-width:0;max-width:340px;padding:6px 8px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:rgba(0,0,0,.35);color:inherit;font-size:12px">';
    html += '<option value=""' + (cur ? '' : ' selected') + '>🤖 채널 기본값 — ' + def.label + ' (현행 유지)</option>';
    html += ssVoiceOptionsHtml('남성', 'm', cur);
    html += ssVoiceOptionsHtml('여성', 'f', cur);
    html += '</select>';
    return html;
  }
  function ssVoiceRowHtml() {
    return '<div id="ssVoiceRow" style="flex:1 1 100%;margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;align-items:center">' +
        '<b style="font-size:11.5px;white-space:nowrap">🎙️ 목소리</b>' +
        ssVoiceSelectHtml() +
      '</div>' +
      '<div id="ssVoiceHint" style="flex:1 1 100%;margin-top:2px;font-size:10.5px;line-height:1.45;opacity:.7">' + esc(ssVoiceHintText()) + '</div>';
  }

  function ssTabletChip() {
    var t = ssTabletRender;
    if (t.available) return '🟢 태블릿 준비됨' + (t.busy ? ' · 렌더 중' : '') + (t.queue ? ' · 대기 ' + t.queue : '');
    if (t.checking && !t.checkedAt) return '⏳ 태블릿 확인 중…';
    if (!t.checkedAt) return '⚪ 태블릿 확인 안 함';
    if (t.reason === 'no_render_url') return '🔴 태블릿 워커 주소 없음';
    if (t.reason === 'unreachable') return '🔴 태블릿 연결 안 됨';
    return '🔴 태블릿 렌더 꺼짐';
  }
  function ssPaintTabletChip() {
    var el = document.getElementById('ssTabletChip');
    if (el) el.textContent = ssTabletChip();
  }
  /* 태블릿 /health 확인 — 30초 캐시. force=true 면 무조건 새로 읽는다 */
  function ssTabletRenderCheck(force) {
    return new Promise(function (resolve) {
      if (!force && ssTabletRender.checkedAt && Date.now() - ssTabletRender.checkedAt < 30000) {
        resolve(ssTabletRender); return;
      }
      ssTabletRender.checking = true;
      ssPaintTabletChip();
      fetch(tabletUrl() + '?action=render_status&t=' + Date.now(), { headers: functionHeaders(), cache: 'no-store' })
        .then(function (res) {
          return res.json().then(function (j) { return { ok: res.ok, body: j }; })
            .catch(function () { return { ok: false, body: null }; });
        })
        .then(function (r) {
          var j = (r.body || {});
          ssTabletRender.available = !!(r.ok && j.available);
          ssTabletRender.reason = String(j.reason || (r.ok ? '' : 'error'));
          ssTabletRender.busy = !!j.busy;
          ssTabletRender.queue = Number(j.queue || 0);
          ssTabletRender.detail = j;
          ssTabletRender.error = ssTabletRender.available ? '' :
            String(j.message || (j.reason === 'unreachable' ? '태블릿에 연결하지 못했습니다.' : ''));
        })
        .catch(function (e) {
          ssTabletRender.available = false;
          ssTabletRender.reason = 'error';
          ssTabletRender.error = (e && e.message) || '태블릿 렌더 상태를 읽지 못했습니다.';
        })
        .then(function () {
          ssTabletRender.checking = false;
          ssTabletRender.checkedAt = Date.now();
          ssPaintTabletChip();
          resolve(ssTabletRender);
        });
    });
  }

  /* 화면 입력을 한 번만 읽어 렌더 요청 값으로 만든다(태블릿·GitHub 공통) */
  function ssRenderPayload() {
    var rnd = shortsState.render || {};
    var r = shortsState.result;
    if (!r) { toast('먼저 대본을 만들어 주세요.'); return null; }
    var p = ssEditedPackage();
    var script = String(p.script || '').trim();
    if (script.length < 10) { toast('대본이 비어 있습니다.'); return null; }
    var srcEl = document.getElementById('ssRenderSrc');
    var bgmEl = document.getElementById('ssRenderBgm');
    var designEl = document.getElementById('ssRenderDesign');
    var credEl = document.getElementById('ssRenderCredit');
    var startEl = document.getElementById('ssRenderStart');
    var sourceUrl = srcEl ? String(srcEl.value || '').trim() : String(rnd.sourceUrl || '');
    var bgm = bgmEl ? String(bgmEl.value || 'auto').trim() : (rnd.bgm || 'auto');
    var theme = designEl ? String(designEl.value || 'classic').trim() : (rnd.theme || 'classic');
    var titleThemeEl = document.getElementById('ssRenderTitleTheme');
    var statThemeEl = document.getElementById('ssRenderStatTheme');
    var captionThemeEl = document.getElementById('ssRenderCaptionTheme');
    var partsTheme = {
      title: titleThemeEl ? String(titleThemeEl.value || '').trim() : String((rnd.partsTheme || {}).title || ''),
      stat: statThemeEl ? String(statThemeEl.value || '').trim() : String((rnd.partsTheme || {}).stat || ''),
      caption: captionThemeEl ? String(captionThemeEl.value || '').trim() : String((rnd.partsTheme || {}).caption || '')
    };
    var bottomCredit = credEl ? String(credEl.value || '').trim() : (rnd.bottomCredit || '');
    /* 🎙️ 목소리 — 화면 선택값(빈 값이면 엔진의 채널 기본값을 그대로 쓴다) */
    var voiceEl = document.getElementById('ssRenderVoice');
    var voiceSel = voiceEl ? String(voiceEl.value || '') : ssVoiceManual();
    if (voiceSel && !ssVoiceById(voiceSel)) voiceSel = '';
    var startTime = startEl ? String(startEl.value || '').trim() : (rnd.startTime || '');
    if (startTime && !/^\d{1,2}(:\d{1,2}){0,2}$/.test(startTime)) {
      toast('시작 시간은 02:15 · 1:02:15 · 135 처럼 넣어 주세요.');
      return null;
    }
    /* ✂️ 편집 패널 — 컷/크롭/확대/원본 소리 */
    var cutErr = ssCutsError();
    if (cutErr) { toast(cutErr); return null; }
    var ep = ssEp();
    var cutsPayload = ssCutsPayload();
    var cropPayload = {
      top: Math.max(0, Math.min(40, Number(ep.crop.top) || 0)),
      bottom: Math.max(0, Math.min(40, Number(ep.crop.bottom) || 0)),
      left: Math.max(0, Math.min(40, Number(ep.crop.left) || 0)),
      right: Math.max(0, Math.min(40, Number(ep.crop.right) || 0))
    };
    var zoomPayload = Math.max(1, Math.min(1.6, Number(ep.zoom) || 1));
    var origPayload = Math.max(0, Math.min(100, Number(ep.orig) || 0));
    /* 편집값을 source_url 끝(#edit=base64)에도 실어 보낸다 —
       Edge Function 을 아직 새로 배포하지 않았어도 워크플로·태블릿 워커가 읽어 적용한다. */
    var srcForSend = sourceUrl;
    var hasEdit = cutsPayload.length || cropPayload.top || cropPayload.bottom || cropPayload.left ||
      cropPayload.right || zoomPayload > 1 || origPayload > 0 || (theme && theme !== 'auto' && theme !== 'classic') ||
      partsTheme.title || partsTheme.stat || partsTheme.caption;
    if (hasEdit) {
      try {
        /* tt(제목)·st(배지)·ct(자막) — 부위별 조합도 #edit= 에 실어 보낸다 */
        var pack = JSON.stringify({ c: cutsPayload, k: cropPayload, z: zoomPayload, o: origPayload, t: theme,
          tt: '', st: partsTheme.stat || '', ct: '' });
        var b64 = btoa(unescape(encodeURIComponent(pack))).replace(/=+$/, '');
        if ((sourceUrl + '#edit=' + b64).length <= 500) srcForSend = sourceUrl + '#edit=' + b64;
      } catch (e) { /* 인코딩 실패하면 그냥 원본 URL */ }
    }
    if (!sourceUrl) {
      toast('먼저 📁 드라이브 최신 영상 고르기 또는 영상 주소를 넣어 주세요!');
      return null;
    }
    var pinned = Array.isArray(p.pinnedTitle) ? p.pinnedTitle : String(p.pinnedTitle || '').split('\n');
    var top1 = String(pinned[0] || p.thumbMain || p.title || '').trim();
    var top2 = String(pinned[1] || p.thumbSub || '').trim();
    var subs = Array.isArray(p.subs) ? p.subs.join('\n') : '';
    return {
      channel: r.channel || shortsState.channel || 'kr',
      top_line1: top1,
      top_line2: top2,
      script: script,
      subs: subs,
      source_url: srcForSend,
      bgm: bgm,
      /* ✂️ 자동 트림 규격 — 영상 길이에 맞춰 자동 컷 · 짧으면 루프 · 페이드 in 0.3s / out 0.8s (쇼츠 길이 비례) */
      bgm_trim: ssBgmTrimObj(ssBgmById(bgm)),
      start_time: startTime,
      bottom_credit: bottomCredit,
      cuts: cutsPayload,
      crop: cropPayload,
      zoom: zoomPayload,
      orig_volume: origPayload,
      allow_placeholder: false,
      fx: 'fancy',
      theme: theme,
      /* ⚡ 태블릿 인코딩 프리셋 · 🧩 중단 캐시/자막만 교체 (v1.4.0)
         GitHub 경로에는 ssStartRenderGithub 에서 이 세 필드를 빼고 보낸다 */
      speed: ssRenderSpeedId(),
      base_cache: shortsState.baseCache !== false,
      reuse_base: !!shortsState.reuseBase,
      /* 🎙️ 목소리 — '' 이면 엔진이 채널 기본값(CHANNEL_VOICE)을 쓴다 */
      voice: voiceSel,
      /* 위아래 띠는 엔진에서 클래식 고정 — 제목·자막 테마는 보내지 않는다 */
      title_theme: '',
      stat_theme: partsTheme.stat,
      caption_theme: '',
      topic: String(shortsState.topic || ''),
      mode: shortsState.channel === 'sk' ? String(shortsState.skMode || '') : ''
    };
  }

  /* ── 🎬 자동 영상 만들기 — 태블릿 우선, 안 되면 GitHub ─────────── */
  async function ssStartRender() {
    var rnd = shortsState.render || (shortsState.render = {});
    if (rnd.busy) return;
    var payload = ssRenderPayload();
    if (!payload) return;
    var mode = ssRenderMode();
    if (mode !== 'github') {
      var st = await ssTabletRenderCheck(true);
      if (st && st.available) {
        var started = await ssTabletStart(payload);
        if (started) return;
        if (mode === 'tablet') return;   /* 이미 화면에 이유를 띄웠다 — GitHub로 몰래 넘어가지 않는다 */
        toast('📱 태블릿에서 시작하지 못해 GitHub로 만듭니다');
      } else if (mode === 'tablet') {
        shortsState.render = {
          busy: false, mode: 'tablet', jobId: '', progress: 0, stage: '', runId: null,
          status: '', conclusion: '', htmlUrl: '', mp4Url: '', thumbUrl: '', bridgeVideoUrl: '',
          error: '태블릿 렌더 서버가 꺼져 있습니다. 태블릿에서 「sh start-render.sh start」를 실행하거나, 엔진을 ☁️ GitHub 로 바꿔 주세요.',
          sourceUrl: payload.source_url, startTime: payload.start_time
        };
        renderShortsRoom();
        return;
      } else {
        toast('📱 태블릿 렌더 서버가 없어 GitHub에서 만듭니다');
      }
    }
    await ssStartRenderGithub(payload);
  }

  /* 태블릿에 렌더 요청 → jobId 를 받고 진행률 폴링 시작 */
  async function ssTabletStart(payload) {
    shortsState.render = {
      busy: true, mode: 'tablet', jobId: '', progress: 0, stage: '태블릿에 요청 중', runId: null,
      status: 'dispatching', conclusion: '', htmlUrl: '', mp4Url: '', thumbUrl: '', bridgeVideoUrl: '',
      error: '', sourceUrl: payload.source_url, startTime: payload.start_time,
      bgm: payload.bgm, bgmTrim: payload.bgm_trim || null, bottomCredit: payload.bottom_credit, theme: payload.theme,
      speed: payload.speed || '', baseCache: payload.base_cache !== false, reuseBase: !!payload.reuse_base,
      voice: payload.voice || '',
      partsTheme: { title: payload.title_theme || '', stat: payload.stat_theme || '', caption: payload.caption_theme || '' }
    };
    shortsState.publish = { open: false, busy: false, confirming: false, error: '', result: null, dry: null };
    renderShortsRoom();
    try {
      var body = { action: 'render_start' };
      for (var k in payload) { if (payload.hasOwnProperty(k)) body[k] = payload[k]; }
      var res = await fetch(tabletUrl(), { method: 'POST', headers: ssHeaders(), body: JSON.stringify(body) });
      var data = await res.json().catch(function () { return null; });
      if (!res.ok || !data || !data.ok || !data.jobId) {
        shortsState.render.busy = false;
        shortsState.render.error = '태블릿 렌더 요청 실패 — ' +
          ((data && (data.message || data.error)) ? (data.message || data.error) : ('HTTP ' + res.status)) +
          (payload.source_url.indexOf('drive:') === 0 ? ' (드라이브 원본은 ☁️ GitHub 엔진이 안전합니다)' : '');
        renderShortsRoom();
        return false;
      }
      shortsState.render.jobId = data.jobId;
      shortsState.render.status = data.status || 'queued';
      shortsState.render.progress = 0;
      shortsState.render.stage = '대기 중';
      shortsState.render.tabletVideoUrl = data.videoUrl || '';
      shortsState.render.tabletThumbUrl = data.thumbUrl || '';
      shortsState.render.bridgeVideoUrl = data.bridgeVideoUrl || '';
      renderShortsRoom();
      ssPollTablet(data.jobId);
      return true;
    } catch (err) {
      shortsState.render.busy = false;
      shortsState.render.error = (err && err.message) ? err.message : '태블릿 연결 오류';
      renderShortsRoom();
      return false;
    }
  }

  /* 태블릿 렌더 진행률 — 6초마다, 최대 40분. 새로고침해도 이어서 본다. */
  async function ssPollTablet(jobId) {
    if (!jobId || ssTabletPolling === jobId) return;
    ssTabletPolling = jobId;
    var fails = 0;
    try {
      for (var i = 0; i < 400; i++) {
        await new Promise(function (resolve) { setTimeout(resolve, i === 0 ? 1500 : 6000); });
        var cur = shortsState.render || {};
        if (cur.jobId !== jobId) return;
        if (cur.mp4Url) return;
        try {
          var res = await fetch(tabletUrl() + '?action=render_job&id=' + encodeURIComponent(jobId) + '&t=' + Date.now(),
            { headers: functionHeaders(), cache: 'no-store' });
          var d = await res.json().catch(function () { return null; });
          if (!d || d.ok === false) { fails++; if (fails >= 8) throw new Error('status_unavailable'); continue; }
          fails = 0;
        } catch (_e) {
          fails++;
          if (fails >= 8) {
            shortsState.render.busy = false;
            shortsState.render.error = '태블릿 상태를 계속 읽지 못했습니다 — 태블릿이 켜져 있는지 확인해 주세요. (렌더 자체는 계속 돌고 있을 수 있습니다)';
            renderShortsRoom();
            return;
          }
          continue;
        }
        shortsState.render.status = d.status || '';
        shortsState.render.progress = Number(d.progress) || 0;
        shortsState.render.stage = String(d.stage || '');
        /* 렌더 로그에 찍힌 실제 BGM 곡 — 자동 선곡이어도 설명란 출처를 정확히 붙인다 */
        if (window.SSBgmCredit) {
          var bgmLabel = window.SSBgmCredit.parseRenderedLabel(d.log_tail || []);
          if (bgmLabel) shortsState.render.bgmLabel = bgmLabel;
        }
        if (d.status === 'done') {
          shortsState.render.busy = false;
          shortsState.render.mp4Url = d.videoUrl || d.bridgeVideoUrl || '';
          shortsState.render.thumbUrl = d.thumbUrl || d.bridgeThumbUrl || '';
          shortsState.render.bridgeVideoUrl = d.bridgeVideoUrl || '';
          shortsState.render.error = '';
          shortsState.render.stage = '완료';
          shortsState.render.progress = 100;
          toast('📱 태블릿에서 렌더링 완료!');
          renderShortsRoom();
          return;
        }
        if (d.status === 'error') {
          shortsState.render.busy = false;
          shortsState.render.error = '태블릿 렌더 실패 — ' + (d.error || '로그를 확인해 주세요.');
          shortsState.render.logTail = (d.log_tail || []).slice(-6);
          renderShortsRoom();
          return;
        }
        renderShortsRoom();
      }
      if (shortsState.render && shortsState.render.jobId === jobId && !shortsState.render.mp4Url) {
        shortsState.render.busy = false;
        shortsState.render.error = '태블릿 렌더가 40분을 넘겼습니다 — 태블릿에서 상태를 확인해 주세요.';
        renderShortsRoom();
      }
    } finally {
      if (ssTabletPolling === jobId) ssTabletPolling = '';
    }
  }

  /* ── ☁️ GitHub Actions 렌더 (태블릿이 없을 때 그대로 쓰는 기존 경로) ── */
  async function ssStartRenderGithub(payload) {
    var url = ssFnUrl();
    if (!url) { toast('AI 함수 주소가 설정되지 않았습니다.'); return; }
    /* 🧩 speed·base_cache·reuse_base 는 태블릿 엔진 전용 — GitHub(옛 엔진)에는 보내지 않는다 */
    var ghPayload = {};
    for (var gk in payload) { if (payload.hasOwnProperty(gk)) ghPayload[gk] = payload[gk]; }
    delete ghPayload.speed;
    delete ghPayload.base_cache;
    delete ghPayload.reuse_base;
    payload = ghPayload;
    shortsState.render = {
      busy: true, mode: 'github', jobId: '', progress: 0, stage: '', runId: null,
      status: 'dispatching', conclusion: '', htmlUrl: '', mp4Url: '', thumbUrl: '', bridgeVideoUrl: '',
      error: '', sourceUrl: payload.source_url, startTime: payload.start_time,
      bgm: payload.bgm, bgmTrim: payload.bgm_trim || null, bottomCredit: payload.bottom_credit, theme: payload.theme,
      speed: '', baseCache: false, reuseBase: false,
      voice: payload.voice || '',
      partsTheme: { title: payload.title_theme || '', stat: payload.stat_theme || '', caption: payload.caption_theme || '' }
    };
    shortsState.publish = { open: false, busy: false, confirming: false, error: '', result: null, dry: null };
    renderShortsRoom();
    try {
      var body = { action: 'render_start' };
      for (var k in payload) { if (payload.hasOwnProperty(k)) body[k] = payload[k]; }
      var res = await fetch(url, { method: 'POST', headers: ssHeaders(), body: JSON.stringify(body) });
      var data = await res.json();
      if (!res.ok || !data || !data.ok) {
        shortsState.render.busy = false;
        shortsState.render.error = (data && data.message) ? data.message : ('요청 실패 (' + res.status + ')');
        renderShortsRoom();
        return;
      }
      shortsState.render.runId = data.runId;
      shortsState.render.status = data.status || 'queued';
      shortsState.render.htmlUrl = data.htmlUrl || '';
      renderShortsRoom();
      if (data.runId) ssPollRender(data.runId);
    } catch (err) {
      shortsState.render.busy = false;
      shortsState.render.error = (err && err.message) ? err.message : '네트워크 오류';
      renderShortsRoom();
    }
  }

  async function ssPollRender(runId) {
    var url = ssFnUrl();
    if (!url || !runId) return;
    for (var i = 0; i < 60; i++) {
      await new Promise(function (resolve) { setTimeout(resolve, 6000); });
      if (!shortsState.render || shortsState.render.runId !== runId) return;
      try {
        var res = await fetch(url, {
          method: 'POST',
          headers: ssHeaders(),
          body: JSON.stringify({ action: 'render_status', runId: runId })
        });
        var data = await res.json();
        if (!data || !data.ok) continue;
        shortsState.render.status = data.status || '';
        shortsState.render.conclusion = data.conclusion || '';
        shortsState.render.htmlUrl = data.htmlUrl || shortsState.render.htmlUrl;
        if (data.status === 'completed') {
          shortsState.render.busy = false;
          if (data.conclusion === 'success' && data.mp4Url) {
            shortsState.render.mp4Url = data.mp4Url;
            shortsState.render.thumbUrl = data.thumbUrl || '';
            toast('🎬 영상 렌더링 완료!');
          } else {
            shortsState.render.error = '렌더링 실패 (' + (data.conclusion || 'error') + ') — 소스 링크를 확인해 주세요.';
          }
          renderShortsRoom();
          return;
        }
        renderShortsRoom();
      } catch (_e) { /* 폴링 일시 오류는 다음 주기에 재시도 */ }
    }
    if (shortsState.render && shortsState.render.runId === runId) {
      shortsState.render.busy = false;
      shortsState.render.error = '시간 초과 — 실행 보기 링크에서 상태를 확인해 주세요.';
      renderShortsRoom();
    }
  }

  /* ── 🎵 브금대통령 자동 출처 표기 ─────────────────────────────
     고른 BGM(또는 렌더 로그에 찍힌 실제 곡)이 브금대통령 곡이면 유튜브 설명란 끝에
     공식 표기(Music provided by 브금대통령 / Track : 곡명)를 중복 없이 붙인다.
     곡 목록은 화면의 <optgroup label="브금대통령"> 에서 그때그때 읽으므로, 앞으로
     추가되는 곡(31-… 등)도 코드를 고치지 않고 자동으로 인식된다.
     실제 곡은 rnd.bgm(렌더에 쓴 값)을 먼저 본다 — 완성 뒤 선택칸만 바꿔도 영상과 어긋나지 않게. */
  function ssBgmCreditTracks() {
    var lib = window.SSBgmCredit;
    if (!lib) return {};
    var sel = document.getElementById('ssRenderBgm');
    var list = [];
    var kids = (sel && sel.children) || [];
    for (var i = 0; i < kids.length; i++) {
      var el = kids[i];
      var tag = el && el.tagName ? String(el.tagName).toUpperCase() : '';
      if (tag === 'OPTGROUP') {
        var group = el.getAttribute('label') || '';
        var opts = el.children || [];
        for (var j = 0; j < opts.length; j++) {
          var o = opts[j];
          if (o && o.value) list.push({ value: o.value, text: o.textContent || '', group: group });
        }
      } else if (tag === 'OPTION' && el.value) {
        list.push({ value: el.value, text: el.textContent || '', group: '' });
      }
    }
    return lib.tracksFromOptions(list);
  }
  function ssBgmCreditTrack(p) {
    var lib = window.SSBgmCredit;
    if (!lib) return null;
    var rnd = shortsState.render || {};
    var sel = document.getElementById('ssRenderBgm');
    var bgm = rnd.bgm || (sel ? String(sel.value || '') : '') || 'auto';
    var channel = (shortsState.result && shortsState.result.channel) || shortsState.channel || 'kr';
    var label = rnd.bgmLabel || lib.parseRenderedLabel(rnd.logTail || []);
    return lib.effectiveTrack({
      bgm: bgm,
      channel: channel,
      script: String((p && p.script) || ''),
      renderedLabel: label || '',
      tracks: ssBgmCreditTracks()
    });
  }
  function ssDescWithBgmCredit(desc, track) {
    var text = String(desc || '');
    if (!window.SSBgmCredit) return text;
    return window.SSBgmCredit.append(text, track, 4500);
  }

  /* ── 🚀 유튜브 예약 업로드 + 노션 등록 ───────────────────────
     완성 영상(GitHub Release MP4)을 youtube-team-api 로 비공개+예약 업로드하고
     고정 댓글과 노션 업로드 캘린더 기록까지 서버(run-ai-meeting)에서 처리한다.
     화면은 값만 모아 보내고, 실제 업로드는 사용자가 [예약 업로드 실행]을 누를 때만 일어난다. */
  function ssPublishDefaultAt() {
    var d = new Date(Date.now() + 86400000);
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + 'T18:30';
  }
  /* 빠른 예약 시각 — 폰에서 날짜·시간 고르기 번거로울 때 한 번에 */
  function ssPublishQuickAt(kind) {
    var d = new Date();
    if (kind === 'today0730') { d.setDate(d.getDate()); return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + 'T07:30'; }
    if (kind === 'today1830') { d.setDate(d.getDate()); return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + 'T18:30'; }
    if (kind === 'tomorrow0730') d.setDate(d.getDate() + 1);
    else d.setDate(d.getDate() + 1);
    var hhmm = (kind === 'tomorrow0730') ? 'T07:30' : 'T18:30';
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + hhmm;
  }
  function ssPublishMode(v) {
    return String((v && v.mode) || 'schedule') === 'now' ? 'now' : 'schedule';
  }
  function ssPublishState() {
    if (!shortsState.publish) shortsState.publish = { open: false, busy: false, confirming: false, error: '', result: null, dry: null };
    return shortsState.publish;
  }
  function ssPublishValue(field) {
    var st = ssPublishState();
    var v = st.values || (st.values = {});
    return v[field];
  }
  function ssPublishSet(field, val) {
    var st = ssPublishState();
    if (!st.values) st.values = {};
    st.values[field] = val;
  }
  function ssPublishSeed(r, p) {
    var st = ssPublishState();
    if (st.seededFor === (rnd0(r) + '|' + (p.title || ''))) return;
    var bgmTrack = ssBgmCreditTrack(p);
    st.values = {
      title: String(p.title || ''),
      description: ssDescWithBgmCredit(p.description, bgmTrack),
      tags: (p.hashtags || []).join(' '),
      publishAt: ssPublishDefaultAt(),
      mode: 'schedule',
      pinned: String(p.pinnedComment || ''),
      withComment: !!(p.pinnedComment)
    };
    st.seededFor = rnd0(r) + '|' + (p.title || '');
  }
  function rnd0(r) { return String((shortsState.render && shortsState.render.runId) || '') ; }

  function ssPublishPanelHtml(r, p, rnd) {
    var st = ssPublishState();
    if (!st.open) return '';
    ssPublishSeed(r, p);
    var v = st.values || {};
    var chLabel = ssChannelLabel(r.channel || shortsState.channel);
    var inp = 'width:100%;padding:7px 9px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:rgba(0,0,0,.28);color:inherit;font-size:12px';
    var mode = ssPublishMode(v);
    var creditTrack = ssBgmCreditTrack(p);
    var out = '<div class="ss-pubcard" style="margin-top:10px;padding:12px;border-radius:12px;border:1px solid rgba(255,255,255,.18);background:rgba(255,255,255,.04)">' +
      '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">' +
        '<b>🚀 유튜브 업로드 + 노션 등록</b>' +
        '<small style="opacity:.75">' + esc(chLabel) + ' · ' + (mode === 'now' ? '지금 바로 공개로 올라감' : '비공개로 올리고 예약 시각에 공개') + '</small>' +
      '</div>' +
      '<label style="display:block;margin-top:8px;font-size:11px;opacity:.8">제목<small> (100자)</small>' +
        '<input data-ss-field="title" maxlength="100" value="' + esc(v.title || '') + '" style="' + inp + '" /></label>' +
      '<label style="display:block;margin-top:6px;font-size:11px;opacity:.8">설명란' +
        '<textarea data-ss-field="description" rows="4" maxlength="4500" style="' + inp + '">' + esc(v.description || '') + '</textarea></label>' +
      (creditTrack && creditTrack.credit
        ? '<div style="margin-top:2px;font-size:11px;opacity:.75">🎵 브금대통령 곡 — 올릴 때 설명란 끝에 출처를 자동으로 넣어요 (Track : ' + esc(creditTrack.name) + ')</div>'
        : '') +
      '<label style="display:block;margin-top:6px;font-size:11px;opacity:.8">태그 (공백·쉼표로 구분)' +
        '<input data-ss-field="tags" value="' + esc(v.tags || '') + '" style="' + inp + '" /></label>' +
      '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px">' +
        '<button type="button" class="ss-mini' + (mode === 'schedule' ? ' primary' : '') + '" data-ss="pub_mode" data-mode="schedule">📅 예약 올리기</button>' +
        '<button type="button" class="ss-mini' + (mode === 'now' ? ' primary' : '') + '" data-ss="pub_mode" data-mode="now">⚡ 지금 바로 공개</button>' +
      '</div>' +
      (mode === 'now'
        ? '<div style="margin-top:6px;font-size:11px;opacity:.8">올리는 즉시 <b>공개(public)</b> 상태가 됩니다 — 예약 시각은 쓰지 않습니다.</div>'
        : '<div style="margin-top:8px">' +
            '<label style="display:block;font-size:11px;opacity:.8">예약 공개 시각 (KST) — 원하는 날짜·시간을 직접 골라도 됩니다' +
              '<input type="datetime-local" data-ss-field="publishAt" value="' + esc(v.publishAt || '') + '" style="' + inp + '" /></label>' +
            '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px">' +
              '<button type="button" class="ss-mini" data-ss="pub_quick" data-at="today1830">오늘 18:30</button>' +
              '<button type="button" class="ss-mini" data-ss="pub_quick" data-at="tomorrow0730">내일 07:30</button>' +
              '<button type="button" class="ss-mini" data-ss="pub_quick" data-at="tomorrow1830">내일 18:30</button>' +
            '</div>' +
          '</div>') +
      '<label style="display:flex;gap:6px;align-items:center;font-size:11px;opacity:.85;margin-top:10px">' +
        '<input type="checkbox" data-ss-check="withComment"' + (v.withComment ? ' checked' : '') + ' /> 고정 댓글도 등록</label>' +
      (v.withComment
        ? '<label style="display:block;margin-top:6px;font-size:11px;opacity:.8">고정 댓글' +
          '<textarea data-ss-field="pinned" rows="3" maxlength="4500" style="' + inp + '">' + esc(v.pinned || '') + '</textarea></label>'
        : '') +
      '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px">' +
        '<button type="button" class="ss-mini" data-ss="publish_dry"' + (st.busy ? ' disabled' : '') + '>🔎 업로드 가능 확인 (올리지 않음)</button>' +
        '<button type="button" class="ss-mini strong" data-ss="publish_ask"' + (st.busy ? ' disabled' : '') + '>' + (mode === 'now' ? '⚡ 지금 바로 공개 실행' : '🚀 예약 업로드 실행') + '</button>' +
        '<button type="button" class="ss-mini" data-ss="publish_close"' + (st.busy ? ' disabled' : '') + '>닫기</button>' +
      '</div>' +
      (st.busy ? '<div style="margin-top:8px;font-size:12px">⏳ 업로드 중… (영상 크기에 따라 30~90초)</div>' : '');

    if (st.confirming && !st.busy) {
      out += '<div style="margin-top:10px;padding:10px;border-radius:10px;border:1px solid rgba(255,140,140,.6);background:rgba(255,80,80,.10);font-size:12px">' +
        '<b>⚠️ 정말 올릴까요?</b><br/>' + esc(chLabel) + ' 채널에 ' +
        (mode === 'now'
          ? '영상 1개가 <b>지금 바로 공개(public)</b> 상태로 올라갑니다. '
          : '<b>비공개</b> 영상 1개가 올라가고, ' +
            (v.publishAt ? '<b>' + esc(String(v.publishAt).replace('T', ' ')) + ' (KST)</b>에 공개로 전환됩니다. ' : '공개 시각이 없어 비공개로만 올라갑니다. ')) +
        '노션 업로드 캘린더에도 1행이 기록됩니다.<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">' +
        '<button type="button" class="ss-mini primary" data-ss="publish_run">✅ 올리기</button>' +
        '<button type="button" class="ss-mini" data-ss="publish_cancel">취소</button>' +
        '</div></div>';
    }
    if (st.error) out += '<div style="margin-top:8px;font-size:12px;color:#ff8a8a">❌ ' + esc(st.error) + '</div>';
    if (st.dry && st.dry.ok) {
      var d = st.dry;
      out += '<div style="margin-top:8px;font-size:12px;line-height:1.6">' +
        '🔎 <b>업로드 가능 확인</b> — 세션 발급 OK (영상은 안 올라감)<br/>' +
        '· 원본: ' + esc((d.source && d.source.label) || '—') + ' (' + Math.round(((d.source && d.source.bytes) || 0) / 1048576 * 10) / 10 + 'MB)<br/>' +
        '· 노션 표: ' + (d.notion && d.notion.found ? '✅ 찾았음 (' + esc((d.notion.header || []).join(' / ')) + ')' : '❌ ' + esc((d.notion && d.notion.error) || '표 없음')) +
        '</div>';
    }
    if (st.result && st.result.ok) {
      var rr = st.result;
      out += '<div style="margin-top:8px;font-size:12px;line-height:1.6">' +
        '✅ <b>업로드 완료</b> — ' + (rr.scheduled ? '예약 ' + esc(rr.publishAtKst || rr.publishAt || '') : (rr.privacyStatus === 'public' ? '✅ 지금 바로 공개' : '비공개 업로드')) + '<br/>' +
        '· 영상: <a href="' + esc(rr.videoUrl || '') + '" target="_blank" rel="noopener">' + esc(rr.videoUrl || rr.videoId || '') + '</a><br/>' +
        '· 고정 댓글: ' + (rr.comment && rr.comment.ok ? '✅ 등록' : (rr.comment && rr.comment.skipped ? '—' : '❌ ' + esc((rr.comment && rr.comment.error) || '실패'))) + '<br/>' +
        '· 노션 기록: ' + (rr.notion && rr.notion.recorded ? '✅ ' + esc((rr.notion.cells || []).slice(0, 3).join(' · ')) : '❌ ' + esc((rr.notion && rr.notion.error) || '미기록')) +
        '</div>';
    }
    out += '</div>';
    return out;
  }

  function ssPublishPayload(dry) {
    var st = ssPublishState();
    var v = st.values || {};
    var rnd = shortsState.render || {};
    var mode = ssPublishMode(v);
    var when = String(v.publishAt || '').trim();
    if (when && when.indexOf('T') > 0 && !/[+-]\d{2}:\d{2}$|Z$/.test(when)) when += ':00+09:00';
    return {
      action: 'youtube_publish',
      channel: (shortsState.result && shortsState.result.channel) || shortsState.channel || 'kr',
      runId: rnd.runId || null,
      mp4Url: rnd.mp4Url || '',
      title: String(v.title || '').trim(),
      /* 브금대통령 곡이면 설명란에 출처를 자동으로 — 사용자가 지웠거나 예전 값이면 여기서 다시 채운다 */
      description: ssDescWithBgmCredit(v.description, ssBgmCreditTrack(ssEditedPackage())),
      tags: String(v.tags || '').split(/[,\s]+/).filter(Boolean),
      /* 바로 공개면 예약 시각을 비우고 public 으로, 예약이면 비공개 + publishAt */
      publishMode: mode,
      privacyStatus: mode === 'now' ? 'public' : 'private',
      publishAt: mode === 'now' ? '' : (when || ''),
      pinnedComment: v.withComment ? String(v.pinned || '') : '',
      topic: String((shortsState.result && shortsState.result.topic) || shortsState.topic || ''),
      dryRun: !!dry
    };
  }

  async function ssPublishRun(dry) {
    var st = ssPublishState();
    if (st.busy) return;
    var url = ssFnUrl();
    if (!url) { toast('AI 함수 주소가 설정되지 않았습니다.'); return; }
    var payload = ssPublishPayload(dry);
    var rnd = shortsState.render || {};
    if (!rnd.runId && !rnd.mp4Url) { toast('먼저 자동 영상을 만들어 주세요.'); return; }
    if (!payload.title) { toast('제목을 넣어 주세요.'); return; }

    // 브라우저 레벨 중복 방지: 같은 runId로 이미 발행에 성공했으면 막는다 (dryRun 제외).
    // shortsState.publish는 새 렌더 시작 때 초기화되므로, 기록은 publish 밖(shortsState.publishedRuns)에 둔다.
    // 페이지 새로고침 시 기록은 사라지지만, 그 경우 서버 쪽 중복 확인이 막는다.
    if (!dry && rnd.runId) {
      shortsState.publishedRuns = shortsState.publishedRuns || {};
      var prevPub = shortsState.publishedRuns[rnd.runId];
      if (prevPub) {
        toast('⚠️ 이미 올린 영상입니다' + (prevPub.videoUrl ? ' · ' + prevPub.videoUrl : ' (runId ' + rnd.runId + ')'));
        st.error = '이미 이 영상(runId ' + rnd.runId + ')으로 업로드한 기록이 있습니다. 새로 렌더한 영상이 아니면 다시 올리지 않습니다.';
        renderShortsRoom();
        return;
      }
    }
    st.busy = true; st.error = ''; st.confirming = false;
    if (!dry) st.result = null;
    renderShortsRoom();
    try {
      var res = await fetch(url, { method: 'POST', headers: ssHeaders(), body: JSON.stringify(payload), cache: 'no-store' });
      var data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!res.ok || !data || data.ok === false) {
        st.error = (data && (data.message || data.hint || data.error)) || ('HTTP ' + res.status);
      } else if (dry) {
        st.dry = data;
        toast('🔎 업로드 세션 발급 확인 완료 (영상은 올라가지 않았습니다)');
      } else {
        st.result = data;
        if (!dry && rnd.runId) {
          shortsState.publishedRuns = shortsState.publishedRuns || {};
          shortsState.publishedRuns[rnd.runId] = { videoId: data.videoId, videoUrl: data.videoUrl, at: new Date().toISOString() };
        }
        toast('🚀 업로드 완료' + (data.dedup ? ' (기존 업로드 반환 — 새로 올리지 않음)' : '') + ' · ' + (data.videoUrl || data.videoId || ''));
      }
    } catch (e) {
      st.error = (e && e.message) ? e.message : '네트워크 오류';
    } finally {
      st.busy = false;
      renderShortsRoom();
    }
  }

  /* ── 복사 ──────────────────────────────────────────────────── */
  /* ── 🔁 제목만 다시 뽑기 (대본은 그대로, 제목·썸네일만 새 각도) ── */
  async function ssRetitle() {
    if (ssBusy()) return;
    var r = shortsState.result;
    if (!r) { toast('먼저 대본을 만들어 주세요.'); return; }
    var url = ssFnUrl();
    if (!url) { toast('AI 함수 주소가 설정되지 않았습니다.'); return; }
    var p = ssEditedPackage();
    var script = String(p.script || '').trim();
    if (script.length < 30) { toast('대본이 너무 짧아 제목을 다시 뽑을 수 없습니다.'); return; }

    shortsState.retitleBusy = true;
    shortsState.error = null;
    renderShortsRoom();
    ssTitleAbort = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    var timer = setTimeout(function () { if (ssTitleAbort) { try { ssTitleAbort.abort(); } catch (e) { /* ignore */ } } }, 45000);

    try {
      var init = {
        method: 'POST',
        headers: ssHeaders(),
        body: JSON.stringify({
          action: 'shorts_titles',
          channel: shortsState.channel,
          topic: String(r.topic || shortsState.topic || ''),
          script: script.slice(0, 2000),
          hook: String(p.hook || '').slice(0, 200),
          avoidTitles: ssTitleSeen(),
          current: {
            thumbMain: p.thumbMain || '', thumbSub: p.thumbSub || '',
            title: p.title || '', titleEn: p.titleEn || '', titleJa: p.titleJa || '',
            pinnedTitle: p.pinnedTitle || []
          }
        }),
        cache: 'no-store'
      };
      if (ssTitleAbort) init.signal = ssTitleAbort.signal;
      var res = await fetch(url, init);
      var data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!res.ok || !data || data.ok === false) {
        throw new Error((data && (data.message || data.error)) || ('HTTP ' + res.status));
      }
      var t = data.titles || {};
      if (!t.title) throw new Error('빈 제목이 돌아왔습니다.');
      var pkg = r.package || {};
      ['thumbMain', 'thumbSub', 'title', 'titleEn', 'titleJa'].forEach(function (k) {
        if (t[k]) pkg[k] = t[k];
      });
      if (t.pinnedTitle && t.pinnedTitle.length) pkg.pinnedTitle = t.pinnedTitle;
      r.package = pkg;
      /* 새 제목·썸네일 기준으로 다시 매긴 도파민 점수를 화면 배지·반려/PASS에 반영한다 */
      if (data.dopamine) {
        var dpOld = r.dopamine || {};
        r.dopamine = {
          score: data.dopamine.score,
          verdict: data.dopamine.verdict,
          needsRewrite: !!data.dopamine.needsRewrite,
          reasons: data.dopamine.reasons || [],
          fixes: data.dopamine.fixes || [],
          firstThreeSeconds: data.dopamine.firstThreeSeconds || '',
          reviewer: data.dopamine.reviewer || dpOld.reviewer || null,
          selfScore: dpOld.selfScore,
          rescored: true
        };
      }
      /* 제목류만 갈아끼우고, 그 항목의 수정본은 새 값으로 대체 */
      ['thumbMain', 'thumbSub', 'title', 'titleEn', 'titleJa', 'pinnedTitle'].forEach(function (k) { delete shortsState.edits[k]; });
      shortsState.titlesAt = Date.now();
      var hist = (shortsState.titleHistory || []).slice();
      ssTitleSet(pkg).forEach(function (x) { if (hist.indexOf(x) < 0) hist.push(x); });
      shortsState.titleHistory = hist.slice(-40);
      ssSave();
      toast('🔁 새 제목 · ' + (pkg.title || '') +
        (data.dopamine ? ' · 도파민 ' + data.dopamine.score + '/10 ' + (data.dopamine.needsRewrite ? '반려' : 'PASS') : ' (재채점 안 됨)') +
        (t.angle ? ' (' + t.angle + ')' : ''));
      if (data.reviewError) toast('⚠️ ' + data.reviewError);
    } catch (e) {
      shortsState.error = (e && e.name === 'AbortError')
        ? '제목을 뽑다가 시간이 넘었습니다. 한 번 더 눌러 주세요.'
        : '제목을 다시 뽑지 못했습니다 — ' + ((e && e.message) || '알 수 없는 오류');
    } finally {
      shortsState.retitleBusy = false;
      clearTimeout(timer);
      ssTitleAbort = null;
      renderShortsRoom();
    }
  }

  function ssResultText() {
    var r = shortsState.result;
    if (!r) return '';
    var p = ssEditedPackage();
    var s = r.script || {};
    var d = r.dopamine || {};
    var c = r.clips || {};
    var out = [];
    out.push('@전체');
    out.push('🎬 쇼츠 제작실 — ' + (r.channelLabel || ssChannelLabel(r.channel)));
    out.push('주제: ' + (r.topic || shortsState.topic));
    out.push('만든 시각: ' + ssClock(shortsState.at) + ' · ' + (r.providerLabel || r.provider || ''));
    out.push('도파민 검수: ' + (d.score == null ? '—' : d.score + '/10') + ' ' + (d.needsRewrite ? '반려' : 'PASS') +
      (d.reviewer ? ' (검수 ' + (d.reviewer.label || d.reviewer.provider) + ')' : ''));
    out.push('대본: ' + (s.charCount || 0) + '자 · 약 ' + (s.estSeconds || '—') + '초 (목표 ' + (s.range || '') + ')' +
      (ssIsEdit('script') ? ' ✏️ 수정본' : ''));
    if (shortsState.render && shortsState.render.mp4Url) {
      out.push('');
      out.push('[자동 렌더링 완성본]');
      out.push('완성 영상(MP4): ' + shortsState.render.mp4Url);
      if (shortsState.render.thumbUrl) out.push('썸네일(PNG): ' + shortsState.render.thumbUrl);
    }
    out.push('');
    if (p.thumbMain || ssIsEdit('thumbMain')) {
      out.push('[썸네일 문구] ' + (p.thumbMain || '') + (p.thumbSub ? ' / 보조: ' + p.thumbSub : ''));
    }
    out.push('[제목] ' + (p.title || ''));
    if (p.titleEn) out.push('[영어 제목] ' + p.titleEn);
    if (p.titleJa) out.push('[일본어 제목] ' + p.titleJa);
    out.push('[상단 고정 제목] ' + (p.pinnedTitle || []).join(' / '));
    out.push('');
    out.push('[내레이션 대본]');
    out.push(p.script || '');
    out.push('');
    out.push('[고정 댓글]');
    out.push(p.pinnedComment || '');
    out.push('');
    out.push('[설명란]');
    out.push(p.description || '');
    if (p.hashtags && p.hashtags.length) out.push((p.hashtags || []).join(' '));
    if (p.facts && p.facts.length) {
      out.push('');
      out.push('[팩트]');
      p.facts.forEach(function (f) { out.push('- ' + f); });
    }
    if (p.risk) {
      out.push('');
      out.push('[리스크] ' + p.risk);
    }
    var kw = c.keywords || {};
    if (kw.primary || kw.ko || kw.en || kw.ja) {
      out.push('');
      out.push('[클립 검색어] ' + [kw.ko, kw.en, kw.ja].filter(Boolean).join(' / '));
    }
    var sel = r.selectedClip || null;
    if (sel) {
      out.push('');
      out.push('[대본을 쓴 실제 영상]');
      out.push(sel.title + ' — ' + (sel.url || ''));
      out.push('채널: ' + (sel.channelTitle || '') + (sel.viewCount ? ' · 조회 ' + ssFmtNum(sel.viewCount) : '') +
        (sel.durationText ? ' · ' + sel.durationText : ''));
      out.push('자막: ' + ((sel.captions && sel.captions.ok) ? sel.captions.lang + ' 자막 읽음' : '제목·설명만 사용'));
    }
    var list = shortsState.candidates || [];
    if (list.length) {
      out.push('');
      out.push('[클립 후보 ' + list.length + '개]');
      list.forEach(function (v, i) {
        out.push((i + 1) + '. ' + (v.titleKo || v.title) + ' — ' + (v.watchUrl || v.url) +
          (v.videoId === shortsState.selectedVideoId ? ' ✅ 선택' : ''));
      });
    }
    out.push('');
    out.push('[받는 순서] 클립 링크 복사 → cnvmp3.com/v55 에 붙여넣어 MP4 받기');
    return out.join('\n');
  }

  function ssCopy(payload) {
    var r = shortsState.result;
    var p = ssEditedPackage();
    if (payload === 'all') {
      var all = ssResultText();
      if (all) aiCopyText(all, '📋 전체 세트를 복사했습니다 (' + all.length.toLocaleString() + '자)');
      return;
    }
    if (payload.indexOf('url:') === 0) {
      aiCopyText(payload.slice(4), '🔗 클립 링크를 복사했습니다');
      return;
    }
    if (!r) return;
    if (payload === 'script') { aiCopyText(p.script || '', '대본을 복사했습니다'); return; }
    if (payload === 'comment') { aiCopyText(p.pinnedComment || '', '고정 댓글을 복사했습니다'); return; }
    if (payload === 'desc') {
      var descText = ssDescWithBgmCredit(p.description, ssBgmCreditTrack(p));
      aiCopyText(descText + ((p.hashtags && p.hashtags.length) ? '\n\n' + p.hashtags.join(' ') : ''), '설명란을 복사했습니다');
      return;
    }
    if (payload === 'titles') {
      var t = [];
      t.push('썸네일: ' + (p.thumbMain || '') + (p.thumbSub ? ' / ' + p.thumbSub : ''));
      t.push('제목: ' + (p.title || ''));
      if (p.titleEn) t.push('영어: ' + p.titleEn);
      if (p.titleJa) t.push('일본어: ' + p.titleJa);
      aiCopyText(t.join('\n'), '썸네일·제목을 복사했습니다');
      return;
    }
    if (payload === 'subs') {
      aiCopyText(ssSubsRaw(p).filter(function (s) { return String(s || '').trim(); }).join('\n'), '화면 자막 줄을 복사했습니다');
      return;
    }
    if (payload === 'pinned') {
      aiCopyText((p.pinnedTitle || []).join('\n'), '상단 고정 제목을 복사했습니다');
    }
  }

  function bindShortsRoom() {
    var root = $('#shortsView');
    if (!root) return;
    /* 렌더 엔진 선택(📱 태블릿 / ☁️ GitHub / 🔀 자동) · 🎙️ 목소리 선택 */
    root.addEventListener('change', function (e) {
      var t = e.target;
      if (!t || !t.id) return;
      if (t.id === 'ssRenderVoice') {
        var vid = String(t.value || '');
        shortsState.voices = shortsState.voices || {};
        if (vid && ssVoiceById(vid)) shortsState.voices[shortsState.channel] = vid;
        else delete shortsState.voices[shortsState.channel];
        ssSaveSoon();
        /* 다시 그리지 않고 힌트 문구만 칠한다 — BGM·URL 입력이 날아가지 않게 */
        var hintV = document.getElementById('ssVoiceHint');
        if (hintV) hintV.textContent = ssVoiceHintText();
        toast(vid
          ? ('🎙️ 목소리: ' + ssVoiceTag(vid) + ' — 이 채널에만 기억합니다')
          : ('🎙️ 목소리: 채널 기본값(' + ssChannelVoiceDefault().label + ')으로 되돌렸습니다'));
        return;
      }
      if (t.id === 'ssRenderBgm') {
        /* 🎼 BGM 을 바꾸면 ✂️ 자동 트림 안내 · 시작 지점 · 미리듣기 버튼만 다시 칠한다 (화면 전체 재렌더 없음) */
        var bv = String(t.value || 'auto');
        var tlEl = document.getElementById('ssBgmTrimLine');
        if (tlEl) tlEl.innerHTML = ssBgmTrimLineHtml(bv);
        var trRow = document.getElementById('ssBgmTrimRow');
        if (trRow) trRow.innerHTML = ssBgmTrimRowHtml(bv);
        ssPaintBgmPlay();
        return;
      }
      if (t.id !== 'ssRenderEngine') return;
      var m = String(t.value || 'auto');
      shortsState.renderMode = (m === 'tablet' || m === 'github') ? m : 'auto';
      ssSaveSoon();
      var hintVE = document.getElementById('ssVoiceHint');
      if (hintVE) hintVE.textContent = ssVoiceHintText();
      if (shortsState.renderMode !== 'github') ssTabletRenderCheck(false);
      toast('렌더 엔진: ' + ssRenderModeLabel());
    });
    root.addEventListener('click', function (e) {
      /* 🎼 AI BGM 공용 풀 — 필터 칩 · 자동 트림 시작 지점 · 미리듣기 */
      var bgmChip = e.target.closest('[data-ss-bgm-chip]');
      if (bgmChip) {
        ssBgmFilter = bgmChip.getAttribute('data-ss-bgm-chip') || 'all';
        ssBgmRefreshUi();
        return;
      }
      var bgmTrimBtn = e.target.closest('[data-ss-bgm-trim]');
      if (bgmTrimBtn) {
        ssBgmTrimPref.mode = bgmTrimBtn.getAttribute('data-ss-bgm-trim') || 'auto';
        if (ssBgmTrimPref.mode !== 'custom') ssBgmTrimPref.sec = '';
        if (window.AiBgmPool && window.AiBgmPool.saveTrimPref) window.AiBgmPool.saveTrimPref('shorts', ssBgmTrimPref);
        ssBgmRefreshUi();
        if (ssBgmTrimPref.mode === 'custom') { var bts = document.getElementById('ssBgmTrimSec'); if (bts) { try { bts.focus(); } catch (e2) { /* ignore */ } } }
        return;
      }
      var bgmPlayBtn = e.target.closest('[data-ss-bgm-play]');
      if (bgmPlayBtn) {
        var selB = document.getElementById('ssRenderBgm');
        var trkB = ssBgmById(selB ? String(selB.value || '') : '');
        if (!trkB || !trkB.url) { toast('🎵 AI BGM 곡을 고르면 미리듣기가 됩니다 (manifest 불러오는 중이거나 자동 선곡)'); return; }
        var poolB = ssBgmPool();
        if (poolB && poolB.togglePreview) {
          poolB.togglePreview(trkB).then(function () { ssPaintBgmPlay(); });
        }
        return;
      }
      var btn = e.target.closest('[data-ss]');
      if (!btn) return;
      var act = btn.getAttribute('data-ss');
      if (act === 'open') return;               /* 원본 링크는 그대로 새 탭으로 */
      if (act === 'close') { closeShortsRoom(); return; }
      if (act === 'findclips') { ssFindClips(); return; }
      if (act === 'script') { ssMakeScript(''); return; }
      if (act === 'retry') { ssMakeScript(shortsState.selectedVideoId || '', { retry: true }); return; }
      if (act === 'retitle') { ssRetitle(); return; }
      if (act === 'drive_upload') { ssTriggerDriveUpload(); return; }
      if (act === 'drive_list') { ssLoadDriveList(); return; }
      if (act === 'drive_pick') { ssPickDriveFile(btn.getAttribute('data-id'), btn.getAttribute('data-name')); return; }
      if (act === 'analyze_video') { ssAnalyzeVideo(btn.getAttribute('data-id') || '', btn.getAttribute('data-name') || ''); return; }
      if (act === 'render') { ssStartRender(); return; }
      if (act === 'tablet_check') { ssTabletRenderCheck(true); return; }
      if (act === 'render_speed') {
        var sp = btn.getAttribute('data-speed') || 'hw';
        shortsState.renderSpeed = (sp === 'hw' || sp === 'fast' || sp === 'qc' || sp === 'normal') ? sp : 'hw';
        ssSaveSoon();
        ssPaintSpeedUi();
        toast('인코딩 속도: ' + ssSpeedTag(ssRenderSpeedId()).replace(/^[^ ]+ /, ''));
        return;
      }
      if (act === 'toggle_base') {
        shortsState.baseCache = shortsState.baseCache === false;
        ssSaveSoon();
        ssPaintSpeedUi();
        toast(shortsState.baseCache ? '🧩 중단 캐시를 남깁니다 — 다음 수정은 자막만 교체 가능' : '🧩 중단 캐시를 남기지 않습니다');
        return;
      }
      if (act === 'toggle_reuse') {
        shortsState.reuseBase = !shortsState.reuseBase;
        ssSaveSoon();
        ssPaintSpeedUi();
        toast(shortsState.reuseBase ? '🔄 자막·제목만 다시 얹습니다 (컷이 같을 때)' : '🔄 전체 렌더로 돌아갑니다');
        return;
      }
      if (act === 'editpanel') {
        var epNow = ssEp();
        epNow.open = !epNow.open;
        /* 처음 열면 지금 시작 시간을 첫 컷으로 채워 준다 */
        if (epNow.open && !epNow.cuts.length) {
          var stNow = String((shortsState.render && shortsState.render.startTime) ||
            ((document.getElementById('ssRenderStart') || {}).value) || '').trim();
          if (stNow) epNow.cuts.push({ start: stNow, end: '', volume: '' });
        }
        ssSaveSoon();
        renderShortsRoom();
        if (epNow.open) {
          setTimeout(function () {
            ssPrevSize();
            var el = document.getElementById('ssPrev');
            if (el && el.scrollIntoView && window.innerWidth < 700) {
              try { el.scrollIntoView({ block: 'center' }); } catch (e2) { /* ignore */ }
            }
          }, 60);
        }
        return;
      }
      if (act === 'cut_add') {
        var epA = ssEp();
        var last = epA.cuts.length ? epA.cuts[epA.cuts.length - 1] : null;
        epA.cuts.push({ start: '', end: '', volume: '' });
        ssSaveSoon();
        renderShortsRoom();
        return;
      }
      if (act.indexOf('cut_del:') === 0) {
        var epD = ssEp();
        epD.cuts.splice(Number(act.slice(8)) || 0, 1);
        ssSaveSoon();
        renderShortsRoom();
        return;
      }
      if (act === 'cut_clear') {
        ssEp().cuts = [];
        ssSaveSoon();
        renderShortsRoom();
        return;
      }
      if (act.indexOf('crop_preset:') === 0) {
        var which = act.slice(12);
        var epC = ssEp();
        if (which === 'none') epC.crop = { top: 0, bottom: 0, left: 0, right: 0 };
        else if (which === 'bottom') epC.crop.bottom = 12;
        else if (which === 'top') epC.crop.top = 10;
        ssSaveSoon();
        renderShortsRoom();
        return;
      }
      if (act === 'sub_add') {
        var linesA = ssSubsRaw(ssEditedPackage());
        linesA.push('');
        ssSubsSet(linesA);
        renderShortsRoom();
        setTimeout(function () {
          var ins = document.querySelectorAll('[data-ss-sub]');
          if (ins.length) { try { ins[ins.length - 1].focus(); } catch (e3) { /* ignore */ } }
        }, 40);
        return;
      }
      if (act.indexOf('sub_del:') === 0) {
        var linesD = ssSubsRaw(ssEditedPackage());
        linesD.splice(Number(act.slice(8)) || 0, 1);
        ssSubsSet(linesD);
        renderShortsRoom();
        return;
      }
      if (act === 'sub_reset') {
        if (shortsState.edits) delete shortsState.edits.subs;
        ssSave();
        renderShortsRoom();
        toast('서버가 만든 원래 자막으로 돌렸습니다');
        return;
      }
      if (act === 'subs_paste_toggle') {
        shortsState.subsPasteOpen = !shortsState.subsPasteOpen;
        renderShortsRoom();
        return;
      }
      if (act === 'sub_split') {
        var box = document.getElementById('ssSubPaste');
        var txt = box ? String(box.value || '') : '';
        var parts = ssSplitSubs(txt);
        if (!parts.length) { toast('나눌 대본이 없습니다 — 붙여넣고 다시 눌러 주세요.'); return; }
        ssSubsSet(parts);
        shortsState.subsPasteOpen = false;
        shortsState.previewLine = 0;
        renderShortsRoom();
        toast('자막 ' + parts.length + '줄로 나눴습니다 — 고친 뒤 🎬 자동 영상 만들기를 누르세요');
        return;
      }
      if (act === 'paste_toggle') {
        shortsState.pasteOpen = !shortsState.pasteOpen;
        renderShortsRoom();
        if (shortsState.pasteOpen) {
          setTimeout(function () {
            var ta = document.getElementById('ssManualScript');
            if (ta) { try { ta.focus(); } catch (e4) { /* ignore */ } }
          }, 60);
        }
        return;
      }
      if (act === 'paste_use') {
        var mt = document.getElementById('ssManualScript');
        ssUseManualScript(mt ? mt.value : '');
        return;
      }
      if (act === 'choice:keep') {
        shortsState.analyzeChoice = null;
        renderShortsRoom();
        toast('✅ 기존 대본 유지 — 영상만 연결했습니다');
        return;
      }
      if (act === 'choice:new') {
        var ch = shortsState.analyzeChoice;
        shortsState.analyzeChoice = null;
        if (!ch) { renderShortsRoom(); return; }
        shortsState.edits = {};
        shortsState.previewLine = 0;
        ssAnalyzeVideo(ch.fileId, ch.name, { force: true });
        return;
      }
      if (act === 'publish_open') { var pst = ssPublishState(); pst.open = !pst.open; pst.confirming = false; pst.error = ''; renderShortsRoom(); return; }
      if (act === 'pub_mode') { var psm = btn.getAttribute('data-mode') === 'now' ? 'now' : 'schedule'; ssPublishSet('mode', psm); ssPublishState().confirming = false; renderShortsRoom(); return; }
      if (act === 'pub_quick') { ssPublishSet('publishAt', ssPublishQuickAt(btn.getAttribute('data-at'))); ssPublishState().confirming = false; renderShortsRoom(); return; }
      if (act === 'publish_close') { var pst2 = ssPublishState(); pst2.open = false; pst2.confirming = false; renderShortsRoom(); return; }
      if (act === 'publish_ask') { var pst3 = ssPublishState(); pst3.confirming = true; pst3.error = ''; renderShortsRoom(); return; }
      if (act === 'publish_cancel') { var pst4 = ssPublishState(); pst4.confirming = false; renderShortsRoom(); return; }
      if (act === 'publish_run') { ssPublishRun(false); return; }
      if (act === 'publish_dry') { ssPublishRun(true); return; }
      if (act === 'stop') {
        if (ssAbort) { try { ssAbort.abort(); } catch (err) { /* ignore */ } }
        if (ssClipAbort) { try { ssClipAbort.abort(); } catch (err2) { /* ignore */ } }
        if (ssTitleAbort) { try { ssTitleAbort.abort(); } catch (err3) { /* ignore */ } }
        return;
      }
      if (act === 'ideas') { ssLoadIdeas(true); return; }
      if (act === 'sendroom') { ssSendToRoom(); return; }
      if (act.indexOf('edit:') === 0) {
        var key = act.slice(5);
        shortsState.editOpen[key] = !shortsState.editOpen[key];
        ssSaveSoon();
        renderShortsRoom();
        if (shortsState.editOpen[key]) {
          var box = document.querySelector('[data-ss-edit]');
          if (box) { try { box.focus(); } catch (err3) { /* ignore */ } }
        }
        return;
      }
      if (act.indexOf('idea:') === 0) {
        if (ssBusy()) return;
        var it = (shortsState.ideas || [])[Number(act.slice(5))];
        if (!it) return;
        shortsState.topic = String(it.title || '');
        if (it.videoId) {
          /* 추천 단계에서 확보한 실제 유튜브 영상 — 클립 검색을 건너뛰고 그 영상으로 대본까지 바로 */
          shortsState.candidates = [ssIdeaClipCard(it)];
          shortsState.clipsTopic = shortsState.topic;
          shortsState.clipsAt = Date.now();
          shortsState.clipsError = null;
          shortsState.selectedVideoId = it.videoId;
          shortsState.result = null;
          shortsState.error = null;
          ssSave();
          renderShortsRoom();
          /* 예전엔 여기서 대본을 바로 썼다(파일 없이) — 이제 영상 올리기 게이트로 보낸다 */
          ssOpenVideoGate(ssIdeaClipCard(it));
          return;
        }
        if (it.videoUrl) {
          /* 인스타·틱톡·X·페북·레딧·네이버 — 그 영상 카드를 보여 주고 다운로더를 열어 준다 */
          var card = ssIdeaClipCard(it);
          shortsState.candidates = [card];
          shortsState.clipsTopic = shortsState.topic;
          shortsState.clipsAt = Date.now();
          shortsState.clipsError = null;
          shortsState.selectedVideoId = '';
          shortsState.result = null;
          shortsState.error = null;
          ssSave();
          renderShortsRoom();
          ssOpenDownload(card);
          return;
        }
        ssSaveSoon();
        renderShortsRoom();
        ssFindClips({ topic: shortsState.topic });
        return;
      }
      if (act.indexOf('pick:') === 0) {
        if (ssBusy()) return;
        ssPickCard(act.slice(5));
        return;
      }
      if (act.indexOf('ch:') === 0) {
        if (ssBusy()) return;
        var next = ssChannel(act.slice(3)).key;
        if (next === shortsState.channel) return;
        shortsState.channel = next;
        shortsState.candidates = [];
        shortsState.selectedVideoId = '';
        shortsState.result = null;
        shortsState.ideas = [];
        shortsState.ideasKey = '';
        shortsState.ideasAt = 0;
        shortsState.clipsError = null;
        shortsState.error = null;
        ssSave();
        renderShortsRoom();
        ssLoadIdeas(false);
        return;
      }
      if (act.indexOf('skmode:') === 0) {
        if (ssBusy()) return;
        var nextMode = act.slice(7) === 'general' ? 'general' : 'rescene';
        /* 이미 그 모드이고 그 모드 목록이 화면에 있으면 아무것도 하지 않는다.
           (모드는 그대로인데 목록이 옛 모드 것이면 다시 뽑는다 — 예전엔 여기서 그냥 return 했다) */
        if (nextMode === shortsState.skMode && shortsState.ideasKey === ssIdeasKey('sk', nextMode) && shortsState.ideas.length) return;
        /* 그 모드로 이미 뽑는 중이면 또 부르지 않는다(무료 AI 호출 낭비 방지) */
        if (nextMode === shortsState.skMode && shortsState.ideasReq === ssIdeasKey('sk', nextMode)) return;
        shortsState.skMode = nextMode;
        shortsState.candidates = [];
        shortsState.selectedVideoId = '';
        shortsState.result = null;
        shortsState.ideas = [];
        shortsState.ideasKey = '';
        shortsState.ideasAt = 0;
        shortsState.clipsError = null;
        shortsState.error = null;
        ssSave();
        renderShortsRoom();
        ssLoadIdeas(false);
        return;
      }
      if (act.indexOf('copy:') === 0) { ssCopy(act.slice(5)); return; }
      if (act.indexOf('mic:') === 0) { ssVoiceToggle(act.slice(4)); return; }
    });
    root.addEventListener('input', function (e) {
      var id = e.target && e.target.id;
      if (id === 'ssBgmTrimSec') {
        ssBgmTrimPref.mode = 'custom';
        ssBgmTrimPref.sec = String(e.target.value || '').replace(/[^0-9.]/g, '');
        if (window.AiBgmPool && window.AiBgmPool.saveTrimPref) window.AiBgmPool.saveTrimPref('shorts', ssBgmTrimPref);
        var tlIn = document.getElementById('ssBgmTrimLine');
        if (tlIn) tlIn.innerHTML = ssBgmTrimLineHtml(String((document.getElementById('ssRenderBgm') || {}).value || 'auto'));
        return;
      }
      var cutAttr = e.target && e.target.getAttribute && e.target.getAttribute('data-ss-cut');
      if (cutAttr) {
        var cp = cutAttr.split(':');
        var epIn = ssEp();
        var row = epIn.cuts[Number(cp[0])];
        if (row) { row[cp[1]] = e.target.value; ssSaveSoon(); ssPrevApply(); }
        return;
      }
      var cropKey = e.target && e.target.getAttribute && e.target.getAttribute('data-ss-crop');
      if (cropKey) {
        ssEp().crop[cropKey] = Math.max(0, Math.min(40, Number(e.target.value) || 0));
        ssSaveSoon(); ssPrevApply();
        return;
      }
      if (e.target && e.target.hasAttribute && e.target.hasAttribute('data-ss-zoom')) {
        ssEp().zoom = Math.max(1, Math.min(1.6, Number(e.target.value) || 1));
        var zv = document.getElementById('ssZoomVal');
        if (zv) zv.textContent = Number(ssEp().zoom).toFixed(2) + 'x';
        ssSaveSoon(); ssPrevApply();
        return;
      }
      if (e.target && e.target.hasAttribute && e.target.hasAttribute('data-ss-orig')) {
        ssEp().orig = Math.max(0, Math.min(100, Number(e.target.value) || 0));
        var ov = document.getElementById('ssOrigVal');
        if (ov) ov.textContent = Number(ssEp().orig) + '%';
        ssSaveSoon();
        return;
      }
      var subAttr = e.target && e.target.getAttribute && e.target.getAttribute('data-ss-sub');
      if (subAttr != null) {
        var lines = ssSubsRaw(ssEditedPackage());
        var si = Number(subAttr) || 0;
        while (lines.length <= si) lines.push('');
        lines[si] = e.target.value;
        shortsState.edits = shortsState.edits || {};
        shortsState.edits.subs = lines.join('\n');
        shortsState.previewLine = si;
        ssSaveSoon();
        ssPrevApply();
        return;
      }
      var pfield = e.target && e.target.getAttribute && e.target.getAttribute('data-ss-field');
      if (pfield) {
        /* 🚀 유튜브 예약 패널 — 다시 그리지 않고 값만 담아 둔다(입력이 날아가지 않게) */
        ssPublishSet(pfield, e.target.value);
        return;
      }
      if (id === 'ssTopic') shortsState.topic = e.target.value;
      else if (id === 'ssNotes') shortsState.notes = e.target.value;
      else if (e.target && e.target.getAttribute && e.target.getAttribute('data-ss-edit')) {
        /* 결과 바로 수정 — 입력 중에는 다시 그리지 않고 값만 담아 둔다 */
        var key = e.target.getAttribute('data-ss-edit');
        shortsState.edits[key] = e.target.value;
        ssSaveSoon();
        ssLiveEditPreview(key, e.target.value);
        return;
      } else return;
      ssSaveSoon();
    });
    root.addEventListener('change', function (e) {
      var el = e.target;
      if (!el || !el.getAttribute) return;
      var pfield = el.getAttribute('data-ss-field');
      if (pfield) { ssPublishSet(pfield, el.value); return; }
      if (el.getAttribute('data-ss-check') === 'withComment') {
        ssPublishSet('withComment', !!el.checked);
        renderShortsRoom();
      }
    });
    window.addEventListener('resize', function () { ssPrevSize(); });
    root.addEventListener('focusin', function (e) {
      var a = e.target && e.target.getAttribute && e.target.getAttribute('data-ss-sub');
      if (a == null) return;
      shortsState.previewLine = Number(a) || 0;
      var sub = document.getElementById('ssPrevSub');
      if (sub) sub.textContent = ssPrevSubLine(ssEditedPackage());
    });
    root.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !ssBusy()) closeShortsRoom();
      /* 클립 카드를 키보드로도 고를 수 있게 */
      if ((e.key === 'Enter' || e.key === ' ') && e.target && e.target.getAttribute && e.target.getAttribute('role') === 'button' && e.target.getAttribute('data-ss')) {
        if (e.target.getAttribute('data-ss').indexOf('pick:') === 0) {
          e.preventDefault();
          e.target.click();
        }
      }
    });
  }


  function aiCopyText(text, okMsg) {
    function fallback() {
      try {
        var ta = document.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', 'readonly');
        ta.style.position = 'fixed';
        ta.style.top = '-1000px';
        document.body.appendChild(ta);
        ta.select();
        ta.setSelectionRange(0, ta.value.length);
        var ok = document.execCommand('copy');
        document.body.removeChild(ta);
        toast(ok ? okMsg : '복사하지 못했습니다. 아래 회의 전문을 길게 눌러 복사하세요.');
      } catch (e) {
        toast('복사하지 못했습니다. 브라우저 권한을 확인하세요.');
      }
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { toast(okMsg); }, fallback);
      return;
    }
    fallback();
  }

  /* ──────────────────────────────────────────────────────────────
     📥 제작 접수 & 레이더 · 📋 5채널 지침서
     · 레이더: Edge Function get-viral-radar 가 공개 뉴스를 채널별로 골라 준다(OAuth·피클 토큰 0).
     · 접수함: URL·메모·채널·담당 비서를 받아 # 비서-통합-회의실 Supabase messages 에
       표준 포맷 한 줄로 즉시 게시한다(초대 링크로 들어온 비서들도 바로 본다).
     · 지침서: Edge Function get-channel-guide 가 노션 최신 규격을 카드 5장으로 정리해 준다.
     ─────────────────────────────────────────────────────────────── */
  var RADAR_CH = {
    kr: { flag: '🇰🇷', label: '별별해외이슈', short: 'KR', cls: 'kr' },
    jp: { flag: '🗣', label: '엑스의 고백', short: 'XG', cls: 'jp' },
    sk: { flag: '🎬', label: '숏까뜨', short: '숏까뜨', cls: 'sk' },
    gt: { flag: '📺', label: '방구석테레비', short: 'GT', cls: 'gt' },
    c404: { flag: '🕵️', label: '케이스 404', short: 'C404', cls: 'c404' }
  };
  var INTAKE_CH_LABEL = {
    kr: '별별해외이슈 KR',
    jp: '엑스의 고백',
    sk: '숏까뜨',
    gt: '방구석테레비',
    c404: '케이스 404'
  };
  var RADAR_STORE = 'pickle-meeting-room.radar.v1';
  var radarState = {
    items: [], fetchedAt: 0, loading: false, started: false, inFlight: false, error: null
  };
  var guideState = {
    cards: [], fetchedAt: 0, loading: false, started: false, inFlight: false, error: null, note: ''
  };

  function radarUrl() {
    return CFG.radarFunctionUrl || ((CFG.supabaseUrl || '') + '/functions/v1/get-viral-radar');
  }
  function guideUrl() {
    return CFG.guideFunctionUrl || ((CFG.supabaseUrl || '') + '/functions/v1/get-channel-guide');
  }

  function openTool(which) {
    ui.intakeOpen = which === 'intake';
    ui.guideOpen = which === 'guide';
    ui.formulaOpen = which === 'formula';
    ui.boardOpen = false;
    if (ui.formulaOpen && ui.shortsOpen) { shortsState.open = false; ui.shortsOpen = false; }
    ui.search = '';
    var si = $('#searchInput');
    if (si) si.value = '';
    closeDrawer();
    renderAll();
    if (which === 'intake') {
      if (!radarState.started && !radarState.loading) radarFetch(false);
      else if (radarState.items.length) scrollToolTop('#intakeScroll');
    }
    if (which === 'guide') {
      if (!guideState.started && !guideState.loading) guideFetch(false);
    }
    if (which === 'formula') {
      if (!formulaState.started && !formulaState.loading) formulaFetch(false);
      else scrollToolTop('#formulaScroll');
    }
  }
  function scrollToolTop(sel) {
    var el = $(sel);
    if (el) el.scrollTop = 0;
  }

  /* ── 레이더 ──────────────────────────────────────────────── */
  function radarLoadStore() {
    try {
      var raw = localStorage.getItem(RADAR_STORE);
      if (!raw) return;
      var o = JSON.parse(raw);
      if (!o || !o.items || !o.items.length) return;
      // 30분이 지난 저장본은 '지난 소재'로만 보여 준다
      /* 저장본이 예전 채널 목록(삭제된 채널 키 등)을 물고 있으면 RADAR_CH[...] 가 없어
         탭을 열 때 그리기가 멈춘다 — 저장본을 읽을 때 채널을 유효한 키로 맞춘다 (v3.12.49) */
      radarState.items = o.items.filter(function (it) { return it && typeof it === 'object'; }).map(function (it) {
        return Object.assign({}, it, { channel: RADAR_CH[it.channel] ? it.channel : 'kr' });
      });
      radarState.fetchedAt = o.fetchedAt || 0;
      radarState.started = true;
    } catch (e) { /* 사생활 보호 모드 */ }
  }
  function radarSaveStore() {
    try {
      localStorage.setItem(RADAR_STORE, JSON.stringify({
        items: radarState.items.slice(0, 24), fetchedAt: radarState.fetchedAt
      }));
    } catch (e) { /* ignore */ }
  }

  function radarFetch(force) {
    if (radarState.inFlight) return;
    radarState.inFlight = true;
    radarState.loading = true;
    var btn = $('#radarRefresh');
    if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
    renderTop();
    var sync = $('#radarSynced');
    if (sync) sync.textContent = '실시간 바이럴 레이더를 읽는 중…';
    var url = radarUrl() + (force ? '?refresh=1' : '');
    fetch(url, { headers: functionHeaders() })
      .then(function (res) {
        return res.json().then(function (j) { return { ok: res.ok, body: j }; })
          .catch(function () { return { ok: false, body: null }; });
      })
      .then(function (r) {
        var j = r.body || {};
        if (!r.ok || j.ok === false) {
          throw new Error(j.message || j.error || ('레이더 응답 오류 ' + (r.ok ? '' : '(HTTP)')));
        }
        radarState.items = (j.items || []).map(function (it, i) {
          return {
            id: it.id || ('r' + i),
            channel: RADAR_CH[it.channel] ? it.channel : 'kr',
            title: it.title || '',
            summary: it.summary || '',
            url: it.url || '',
            source: it.source || 'news',
            sourceName: it.sourceName || '뉴스',
            publishedAt: Date.parse(it.publishedAt) || Date.now(),
            ageMinutes: it.ageMinutes == null ? null : it.ageMinutes,
            score: it.score == null ? null : it.score
          };
        });
        radarState.fetchedAt = Date.parse(j.fetchedAt) || Date.now();
        radarState.error = null;
        radarState.started = true;
        radarSaveStore();
      })
      .catch(function (err) {
        radarState.error = (err && err.message) || '레이더를 읽지 못했습니다.';
        radarState.started = true;
      })
      .then(function () {
        radarState.inFlight = false;
        radarState.loading = false;
        if (btn) { btn.disabled = false; btn.removeAttribute('aria-busy'); }
        renderRadar();
        renderTop();
        renderDrawer();
      });
  }

  function radarAgeText(it) {
    if (it.ageMinutes != null) {
      if (it.ageMinutes < 1) return '방금';
      if (it.ageMinutes < 60) return it.ageMinutes + '분 전';
      var h = Math.round(it.ageMinutes / 60);
      if (h < 24) return h + '시간 전';
      return Math.round(h / 24) + '일 전';
    }
    return relTime(it.publishedAt);
  }

  function radarCardHTML(it) {
    var ch = RADAR_CH[it.channel] || RADAR_CH.kr;
    var srcCls = it.source === 'x' ? '' : ' news';
    var srcTxt = it.source === 'x' ? '𝕏 X' : '▤ ' + esc(it.sourceName || '뉴스');
    return '<article class="s-rcard" data-id="' + esc(it.id) + '">' +
      '<div class="s-rcard-top">' +
        '<div class="s-badges">' +
          '<span class="s-cbadge ' + ch.cls + '">' + ch.flag + ' ' + esc(ch.short) + '</span>' +
          '<span class="s-sbadge' + srcCls + '">' + srcTxt + '</span>' +
        '</div>' +
        '<button class="s-send" type="button" data-send="' + esc(it.id) + '" title="이 소재를 접수함에 채웁니다">＋ 접수함으로</button>' +
      '</div>' +
      '<h4 class="s-rtitle">' + esc(it.title) + '</h4>' +
      '<p class="s-rsum">' + esc(it.summary || '요약이 없습니다. 원문을 확인하세요.') + '</p>' +
      '<div class="s-rmeta">' +
        '<span aria-hidden="true">◷</span><span>' + esc(radarAgeText(it)) + '</span>' +
        (it.score != null ? '<span>· 점수 <b>' + it.score + '</b></span>' : '') +
        (it.url ? '<a class="go" href="' + esc(it.url) + '" target="_blank" rel="noopener noreferrer">원문 ↗</a>' : '') +
      '</div>' +
    '</article>';
  }

  function renderRadar() {
    var grid = $('#radarGrid');
    if (!grid) return;
    var sync = $('#radarSynced');
    var count = $('#radarCount');
    if (radarState.loading && !radarState.items.length) {
      grid.innerHTML = '<div class="s-skel"><i class="w30"></i><i class="w90"></i><i class="w60"></i></div>' +
        '<div class="s-skel"><i class="w30"></i><i class="w90"></i><i class="w60"></i></div>';
      if (sync) sync.textContent = '실시간 바이럴 레이더를 읽는 중…';
      if (count) count.textContent = '';
      return;
    }
    if (radarState.error && !radarState.items.length) {
      grid.innerHTML = '<div class="s-empty"><b>레이더를 읽지 못했습니다</b>' +
        esc(radarState.error) + '<br>잠시 뒤 「새로고침」을 눌러 주세요.</div>';
      if (sync) sync.textContent = '레이더 읽기 실패 · 피클 토큰 0';
      return;
    }
    if (!radarState.items.length) {
      grid.innerHTML = '<div class="s-empty"><b>아직 뜬 소재가 없습니다</b>「새로고침」을 눌러 공개 뉴스를 다시 모아 보세요.</div>';
      return;
    }
    grid.innerHTML = radarState.items.slice(0, 12).map(radarCardHTML).join('');
    if (count) count.textContent = radarState.items.length + '건';
    if (sync) {
      sync.textContent = '최근 소재 ' + radarState.items.length + '건 · ' + relTime(radarState.fetchedAt) +
        (radarState.loading ? ' · 새로 읽는 중' : ' 기준') + ' · 피클 토큰 0';
    }
  }

  /* ── 📱 태블릿 서버 (샤오신 패드 13 프로 · 상태/제어) ──────────
     · 태블릿 토큰은 브라우저에 없다. Supabase Edge Function tablet-bridge 가
       태블릿 /health·/radar·/admin/* 를 대신 호출해 결과만 중계한다.
     · 주소는 태블릿이 자동 보고하며, GitHub 변수·노션 02에 함께 갱신된다. */
  var tabletState = { data: null, fetchedAt: 0, loading: false, started: false, inFlight: false, error: null, busy: false };
  var tabletRadarState = { items: [], fetchedAt: 0, loading: false, started: false, inFlight: false, error: null };

  function tabletUrl() {
    return CFG.tabletFunctionUrl || ((CFG.supabaseUrl || '') + '/functions/v1/tablet-bridge');
  }
  function tabletHost(url) {
    var m = String(url || '').match(/^https?:\/\/([^/]+)/);
    return m ? m[1] : '';
  }
  function tabletNum(n) { return Number(n || 0).toLocaleString('ko-KR'); }
  function tabletMB(mb) {
    var n = Number(mb);
    if (!isFinite(n)) return '—';
    if (n >= 1024) return (n / 1024).toFixed(1) + 'GB';
    return Math.round(n) + 'MB';
  }
  function tabletViews(n) {
    n = Number(n) || 0;
    if (n >= 100000000) return (n / 100000000).toFixed(1) + '억';
    if (n >= 10000) return (n / 10000).toFixed(n >= 100000 ? 0 : 1) + '만';
    if (n >= 1000) return (n / 1000).toFixed(1) + '천';
    return String(n);
  }
  function tabletStatusMsg(msg, st) {
    var el = $('#tabletStatus');
    if (!el) return;
    el.textContent = msg || '';
    if (st) el.setAttribute('data-state', st); else el.removeAttribute('data-state');
  }

  function tabletFetch(force) {
    if (tabletState.inFlight) return;
    tabletState.inFlight = true;
    tabletState.loading = true;
    var btn = $('#tabletRefresh');
    if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
    fetch(tabletUrl() + '?action=status' + (force ? '&t=' + Date.now() : ''), { headers: functionHeaders(), cache: 'no-store' })
      .then(function (res) {
        return res.json().then(function (j) { return { ok: res.ok, body: j }; })
          .catch(function () { return { ok: false, body: null }; });
      })
      .then(function (r) {
        var j = r.body || {};
        if (!r.ok || j.ok === false) throw new Error(j.message || j.error || '태블릿 상태 응답 오류');
        tabletState.data = j;
        tabletState.fetchedAt = Date.now();
        tabletState.error = null;
        tabletState.started = true;
      })
      .catch(function (err) {
        tabletState.error = (err && err.message) || '태블릿 상태를 읽지 못했습니다.';
        tabletState.started = true;
      })
      .then(function () {
        tabletState.inFlight = false;
        tabletState.loading = false;
        if (btn) { btn.disabled = false; btn.removeAttribute('aria-busy'); }
        renderTablet();
      });
  }

  function tabletRadarFetch(force) {
    if (tabletRadarState.inFlight) return;
    tabletRadarState.inFlight = true;
    tabletRadarState.loading = true;
    var btn = $('#tabletRadarRefresh');
    if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
    var sync = $('#tabletRadarSynced');
    if (sync) sync.textContent = '태블릿에서 유튜브·릴스 후보를 읽는 중…';
    renderTabletRadar();
    fetch(tabletUrl() + '?action=radar' + (force ? '&refresh=1&t=' + Date.now() : ''), { headers: functionHeaders(), cache: 'no-store' })
      .then(function (res) {
        return res.json().then(function (j) { return { ok: res.ok, body: j }; })
          .catch(function () { return { ok: false, body: null }; });
      })
      .then(function (r) {
        var j = r.body || {};
        if (!r.ok || j.ok === false) throw new Error(j.message || j.error || '태블릿 레이더 응답 오류');
        tabletRadarState.items = (j.items || []).map(function (it, i) {
          return {
            id: 't' + i + '_' + String(it.url || '').slice(-11),
            channel: RADAR_CH[it.channel] ? it.channel : 'kr',
            title: it.title || '',
            url: it.url || '',
            uploader: it.uploader || '',
            duration: it.duration || 0,
            views: it.view_count || 0
          };
        });
        tabletRadarState.fetchedAt = Date.parse(j.bridge_at) || Date.now();
        tabletRadarState.error = null;
        tabletRadarState.started = true;
      })
      .catch(function (err) {
        tabletRadarState.error = (err && err.message) || '태블릿 레이더를 읽지 못했습니다.';
        tabletRadarState.started = true;
      })
      .then(function () {
        tabletRadarState.inFlight = false;
        tabletRadarState.loading = false;
        if (btn) { btn.disabled = false; btn.removeAttribute('aria-busy'); }
        renderTabletRadar();
      });
  }

  function renderTablet() {
    var box = $('#tabletMetrics');
    var onlineEl = $('#tabletOnline');
    var sub = $('#tabletSub');
    var hostEl = $('#tabletHost');
    if (!box) return;
    var d = tabletState.data;
    var h = (d && d.health) || {};
    var online = !!(d && d.online);
    if (onlineEl) {
      var txt = tabletState.error ? '확인 실패' : (tabletState.loading && !d ? '확인 중' : (online ? '온라인' : '오프라인'));
      onlineEl.textContent = txt;
      onlineEl.setAttribute('data-state', tabletState.error ? 'off' : (online ? 'on' : (tabletState.loading && !d ? '' : 'off')));
    }
    if (hostEl) hostEl.textContent = d && d.url ? tabletHost(d.url) : '';
    if (sub) {
      if (tabletState.error && !d) {
        sub.textContent = '상태를 읽지 못했습니다 · ' + tabletState.error;
      } else if (!d) {
        sub.textContent = '샤오신 패드 13 프로의 다운로드 서버 상태를 읽는 중…';
      } else if (!online) {
        sub.textContent = '태블릿이 꺼져 있거나 터널이 끊겼습니다. 태블릿에서 6번 스크립트를 다시 실행하면 새 주소가 자동 보고됩니다.' +
          (d.checked_at ? ' (마지막 확인 ' + relTime(Date.parse(d.checked_at)) + ')' : '');
      } else {
        sub.textContent = '다운로드 서버' + (h.version ? ' v' + h.version : '') + ' · 태블릿 /health 응답을 읽었습니다' +
          (d.checked_at ? ' · ' + relTime(Date.parse(d.checked_at)) : '') + ' · 태블릿 토큰은 브라우저에 없습니다';
        if (h.free_mb == null && !(h.battery && h.battery.percent != null)) {
          sub.textContent += ' (6번 올인원으로 업데이트하면 배터리·저장공간이 보입니다)';
        }
      }
    }
    var b = h.battery || {};
    var bat = b.percent == null ? '—' : b.percent + '%';
    var batSub = b.percent == null ? '배터리 정보 없음' : (b.charging ? '충전 중' : '배터리 사용');
    var freeTxt = h.free_mb != null ? tabletMB(h.free_mb) : (h.free_gb != null ? h.free_gb + 'GB' : '—');
    var tmpTxt = h.tmp_mb != null ? tabletMB(h.tmp_mb) : '—';
    var upTxt = h.uptime_text || (h.uptime_sec != null ? Math.round(h.uptime_sec / 60) + '분' : '—');
    if (!d) {
      box.innerHTML = '<div class="t-metric"><i class="w40"></i><b class="w60"></b></div>'.repeat(3);
    } else if (!online && !h.free_mb && !h.battery) {
      box.innerHTML = '<div class="t-metric"><span>상태</span><b>오프라인</b><small>태블릿을 켜고 6번 스크립트를 실행하세요</small></div>';
    } else {
      box.innerHTML =
        '<div class="t-metric"><span>🔋 배터리</span><b>' + esc(bat) + '</b><small>' + esc(batSub) + '</small></div>' +
        '<div class="t-metric"><span>💾 저장공간 여유</span><b>' + esc(freeTxt) + '</b><small>' + esc(h.total_gb ? '전체 ' + h.total_gb + 'GB' : '태블릿 내부 저장소') + '</small></div>' +
        '<div class="t-metric"><span>🗂️ 임시 폴더</span><b>' + esc(tmpTxt) + '</b><small>다운로드 후 자동 삭제</small></div>' +
        '<div class="t-metric"><span>⏱️ 서버 업타임</span><b>' + esc(upTxt) + '</b><small>' + esc(h.tunnel_url ? '터널 연결됨' : '터널 확인 중') + '</small></div>';
    }
    var canCtrl = online && !tabletState.busy && !!(h.version && (h.features || []).indexOf('admin') >= 0);
    var cl = $('#tabletCleanup');
    var rs = $('#tabletRestart');
    if (cl) { cl.disabled = !canCtrl; cl.title = canCtrl ? '' : '태블릿을 6번 올인원으로 업데이트하면 켜집니다'; }
    if (rs) { rs.disabled = !canCtrl; rs.title = canCtrl ? '' : '태블릿을 6번 올인원으로 업데이트하면 켜집니다'; }
  }

  function tabletAction(kind) {
    if (tabletState.busy) return;
    var msg = kind === 'cleanup'
      ? '태블릿의 임시 폴더(~/tmp_dl)를 비울까요?\n다운로드 중인 파일이 있으면 그 작업은 실패합니다.'
      : '태블릿 서버를 재시작할까요?\n진행 중인 다운로드가 끊기고 터널 주소가 새로 바뀝니다. 새 주소는 자동으로 보고됩니다.';
    if (typeof window.confirm === 'function' && !window.confirm(msg)) return;
    tabletState.busy = true;
    tabletStatusMsg(kind === 'cleanup' ? '임시파일을 비우는 중…' : '서버를 재시작하는 중…');
    renderTablet();
    fetch(tabletUrl(), {
      method: 'POST',
      headers: functionHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ action: kind })
    })
      .then(function (res) {
        return res.json().then(function (j) { return { ok: res.ok, body: j }; })
          .catch(function () { return { ok: false, body: null }; });
      })
      .then(function (r) {
        var j = r.body || {};
        if (!r.ok || j.ok === false) throw new Error(j.message || j.error || '태블릿 응답 오류');
        if (kind === 'cleanup') {
          var freed = j.freed_mb != null ? ' (' + j.freed_mb + 'MB 비움)' : '';
          toast('🧹 태블릿 임시파일을 비웠습니다' + freed);
          tabletStatusMsg('임시파일 정리 완료' + freed, 'ok');
          tabletFetch(true);
        } else {
          toast('♻️ 태블릿 서버를 재시작했습니다 — 새 주소를 자동 보고합니다');
          tabletStatusMsg('재시작 중… 12초 뒤 상태를 다시 읽습니다', 'ok');
          setTimeout(function () { tabletFetch(true); }, 12000);
          setTimeout(function () { tabletFetch(true); }, 30000);
        }
      })
      .catch(function (err) {
        tabletStatusMsg('실행 실패: ' + ((err && err.message) || '알 수 없는 오류'), 'error');
      })
      .then(function () {
        tabletState.busy = false;
        renderTablet();
      });
  }

  function tabletRadarCardHTML(it) {
    var ch = RADAR_CH[it.channel] || RADAR_CH.kr;
    var meta = [];
    if (it.uploader) meta.push('<span>' + esc(it.uploader) + '</span>');
    if (it.views) meta.push('<span>조회 <b>' + esc(tabletViews(it.views)) + '</b></span>');
    if (it.duration) meta.push('<span>' + Math.floor(it.duration / 60) + ':' + pad2(it.duration % 60) + '</span>');
    return '<article class="s-rcard" data-tid="' + esc(it.id) + '">' +
      '<div class="s-rcard-top">' +
        '<div class="s-badges">' +
          '<span class="s-cbadge ' + ch.cls + '">' + ch.flag + ' ' + esc(ch.short) + '</span>' +
          '<span class="s-sbadge">📱 태블릿</span>' +
        '</div>' +
        '<button class="s-send" type="button" data-tsend="' + esc(it.id) + '" title="이 영상을 접수함에 채웁니다">＋ 접수함으로</button>' +
      '</div>' +
      '<h4 class="s-rtitle">' + esc(it.title) + '</h4>' +
      '<div class="s-rmeta">' + meta.join('<span>·</span>') +
        (it.url ? '<a class="go" href="' + esc(it.url) + '" target="_blank" rel="noopener noreferrer">원본 ↗</a>' : '') +
      '</div>' +
    '</article>';
  }

  function renderTabletRadar() {
    var grid = $('#tabletRadarGrid');
    if (!grid) return;
    var sync = $('#tabletRadarSynced');
    var count = $('#tabletRadarCount');
    if (tabletRadarState.loading && !tabletRadarState.items.length) {
      grid.innerHTML = '<div class="s-skel"><i class="w30"></i><i class="w90"></i><i class="w60"></i></div>' +
        '<div class="s-skel"><i class="w30"></i><i class="w90"></i><i class="w60"></i></div>';
      if (count) count.textContent = '';
      return;
    }
    if (tabletRadarState.error && !tabletRadarState.items.length) {
      var msg = tabletRadarState.error;
      if (/not_found|not found/i.test(msg)) msg = '태블릿이 아직 6번 올인원으로 업데이트되지 않았습니다. 드라이브의 「6_태블릿_최종_올인원」을 붙여넣으면 레이더가 켜집니다.';
      else if (/unauthorized/i.test(msg)) msg = '태블릿 토큰이 맞지 않습니다. 태블릿의 ~/dl_token.txt 와 함수 Secrets 를 확인해 주세요.';
      else if (/unreachable/i.test(msg)) msg = '태블릿에 닿지 못했습니다. 태블릿이 켜져 있고 터널이 살아 있는지 확인해 주세요.';
      grid.innerHTML = '<div class="s-empty"><b>태블릿 레이더를 읽지 못했습니다</b>' + esc(msg) +
        '<br>태블릿 서버가 켜져 있는지 위 카드에서 확인해 주세요.</div>';
      if (sync) sync.textContent = '태블릿 레이더 읽기 실패 · 태블릿 토큰 0';
      return;
    }
    if (!tabletRadarState.items.length) {
      grid.innerHTML = '<div class="s-empty"><b>아직 받은 후보가 없습니다</b>「새로고침」을 누르면 태블릿이 유튜브·릴스를 다시 검색합니다.</div>';
      if (sync) sync.textContent = '태블릿 레이더 · 후보 없음';
      return;
    }
    grid.innerHTML = tabletRadarState.items.slice(0, 12).map(tabletRadarCardHTML).join('');
    if (count) count.textContent = tabletRadarState.items.length + '건';
    if (sync) sync.textContent = '태블릿이 유튜브·릴스에서 고른 후보 ' + tabletRadarState.items.length + '건 · ' +
      relTime(tabletRadarState.fetchedAt) + ' 기준 · 태블릿 토큰 0';
  }

  /* 레이더(바이럴·태블릿) 후보를 📥 접수 폼에 채우는 공통 헬퍼 — 입구만 다르다 */
  function intakeFillFromItem(it, noteText, statusText) {
    if (!it) return;
    ui.intakeOpen = true;
    ui.guideOpen = false;
    applyRoomMode();
    renderTop();
    var chInput = $('input[name="intakeChannel"][value="' + it.channel + '"]');
    if (chInput) chInput.checked = true;
    var urlEl = $('#intakeUrl');
    if (urlEl) urlEl.value = it.url || '';
    var noteEl = $('#intakeNote');
    if (noteEl) noteEl.value = noteText || '';
    var panel = $('#intakePanel');
    if (panel && panel.scrollIntoView) {
      try { panel.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { panel.scrollIntoView(); }
    }
    intakeSetStatus(statusText || '레이더에서 채웠습니다 · 채널·담당 비서를 확인하고 「접수 등록」을 누르세요.', 'ok');
    var focusEl = $('#intakeNote');
    if (focusEl && focusEl.focus) { try { focusEl.focus({ preventScroll: true }); } catch (e) { /* ignore */ } }
  }

  function tabletToIntake(id) {
    var it = tabletRadarState.items.filter(function (x) { return x.id === id; })[0];
    if (!it) return;
    intakeFillFromItem(it,
      it.title + (it.uploader ? '\n' + it.uploader : '') + (it.views ? ' · 조회 ' + tabletViews(it.views) : ''),
      '태블릿 레이더에서 채웠습니다 · 채널·담당 비서를 확인하고 「접수 등록」을 누르세요.');
  }

  /* ── 접수함 ──────────────────────────────────────────────── */
  function intakeRoom() {
    var rooms = state.rooms || [];
    var target = rooms.filter(function (r) {
      return r.slug !== QUOTA_SLUG && r.slug !== CAL_SLUG && r.slug !== YT_SLUG && /비서|통합/.test(r.name || '');
    })[0];
    return target || rooms.filter(function (r) {
      return r.slug !== QUOTA_SLUG && r.slug !== CAL_SLUG && r.slug !== YT_SLUG;
    })[0] || null;
  }

  function kstStamp(ts) {
    var d = new Date(ts);
    return (d.getMonth() + 1) + '/' + d.getDate() + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function intakeStandardText(p) {
    var lines = [];
    lines.push('📥 **제작 접수** · ' + (INTAKE_CH_LABEL[p.channel] || p.channel) + ' · 담당 @' + p.assistant);
    lines.push('• 소재: ' + p.headline);
    if (p.url) lines.push('• 링크: ' + p.url);
    if (p.note) lines.push('• 메모: ' + p.note);
    lines.push('• 접수: ' + kstStamp(p.at) + ' KST · 📥 제작 접수함');
    return lines.join('\n');
  }

  function intakeSetStatus(msg, state) {
    var el = $('#intakeStatus');
    if (!el) return;
    el.textContent = msg || '';
    if (state) el.setAttribute('data-state', state); else el.removeAttribute('data-state');
  }

  function intakeFillFromRadar(id) {
    var it = radarState.items.filter(function (x) { return x.id === id; })[0];
    if (!it) return;
    intakeFillFromItem(it,
      it.title + (it.summary ? '\n' + it.summary : ''),
      '레이더에서 채웠습니다 · 채널·담당 비서를 확인하고 「접수 등록」을 누르세요.');
  }

  function intakeTodayCount(room) {
    if (!room || !room.messages) return 0;
    var today = dayKey(Date.now());
    return room.messages.filter(function (m) {
      return m.emoji === '📥' && dayKey(m.at) === today;
    }).length;
  }

  function intakeSubmit(e) {
    if (e) e.preventDefault();
    var url = ($('#intakeUrl') && $('#intakeUrl').value || '').trim();
    var note = ($('#intakeNote') && $('#intakeNote').value || '').trim();
    var chEl = $('input[name="intakeChannel"]:checked');
    var asEl = $('input[name="intakeAssistant"]:checked');
    var channel = chEl ? chEl.value : 'kr';
    var assistant = asEl ? asEl.value : '보리';
    if (!url) {
      intakeSetStatus('참고 URL을 먼저 넣어 주세요.', 'error');
      if ($('#intakeUrl')) $('#intakeUrl').focus();
      return;
    }
    var room = intakeRoom();
    if (!room) {
      intakeSetStatus('게시할 회의실을 찾지 못했습니다. 잠시 뒤 다시 시도해 주세요.', 'error');
      return;
    }
    if (!sb) {
      intakeSetStatus('Supabase 연결이 없습니다. 새로고침 후 다시 시도해 주세요.', 'error');
      return;
    }
    var btn = $('#intakeSubmit');
    if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
    intakeSetStatus('접수하는 중…');
    var headline = (note.split('\n')[0] || url).slice(0, 90);
    var body = intakeStandardText({
      channel: channel, assistant: assistant, url: url,
      note: note.replace(/\n+/g, ' / ').slice(0, 300),
      headline: headline, at: Date.now()
    });
    insertMessage({
      room_id: room.id,
      sender_role: 'user',
      sender_id: null,
      sender_name: '제작 접수함',
      sender_emoji: '📥',
      kind: 'text',
      content: body
    }).then(function (res) {
      if (res && res.error) throw new Error(res.error.message || '메시지를 게시하지 못했습니다');
      if ($('#intakeUrl')) $('#intakeUrl').value = '';
      if ($('#intakeNote')) $('#intakeNote').value = '';
      intakeSetStatus('접수 완료 · # ' + room.name + ' 에 게시했습니다. 담당 @' + assistant + '가 확인합니다.', 'ok');
      toast('📥 접수 완료 — #' + room.name + ' 에 게시했습니다.');
      /* 이 기기의 방 목록에도 바로 반영한다(실시간 구독이 꺼져 있어도 보이게) */
      if (room.messages) {
        room.messages.push({
          id: 'local-' + uid('m'), roomId: room.id, type: 'user', authorId: 'me',
          text: body, at: Date.now(), name: '제작 접수함', emoji: '📥'
        });
        sortMessages(room.messages);
      }
      renderTop();
      renderDrawer();
    }).catch(function (err) {
      intakeSetStatus('접수 실패: ' + ((err && err.message) || '알 수 없는 오류'), 'error');
    }).then(function () {
      if (btn) { btn.disabled = false; btn.removeAttribute('aria-busy'); }
    });
  }

  /* ── 5채널 지침서 ────────────────────────────────────────── */
  function guideFetch(force) {
    if (guideState.inFlight) return;
    guideState.inFlight = true;
    guideState.loading = true;
    var btn = $('#guideRefresh');
    if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
    renderTop();
    var sync = $('#guideSynced');
    if (sync) sync.textContent = '노션 최신 규격을 읽는 중…';
    fetch(guideUrl() + (force ? '?refresh=1' : ''), { headers: functionHeaders() })
      .then(function (res) {
        return res.json().then(function (j) { return { ok: res.ok, body: j }; })
          .catch(function () { return { ok: false, body: null }; });
      })
      .then(function (r) {
        var j = r.body || {};
        if (!r.ok || j.ok === false) {
          throw new Error(j.message || j.error || '지침서 응답 오류');
        }
        guideState.cards = j.cards || [];
        guideState.note = j.note || '';
        guideState.fetchedAt = Date.parse(j.fetchedAt) || Date.now();
        guideState.error = null;
        guideState.started = true;
      })
      .catch(function (err) {
        guideState.error = (err && err.message) || '노션 지침서를 읽지 못했습니다.';
        guideState.started = true;
      })
      .then(function () {
        guideState.inFlight = false;
        guideState.loading = false;
        if (btn) { btn.disabled = false; btn.removeAttribute('aria-busy'); }
        renderGuide();
        renderTop();
        renderDrawer();
      });
  }

  function guideCardHTML(c) {
    var pills = (c.pills || []).map(function (p) {
      return '<span class="s-pill"><b>' + esc(p.icon || '•') + ' ' + esc(p.label || '') + '</b><em>' + esc(p.value || '') + '</em></span>';
    }).join('');
    if (!pills) pills = '<span class="s-pill"><em>규격을 읽지 못했습니다 — 노션 원문을 확인하세요</em></span>';
    var upd = c.updatedAt ? ' · ' + relTime(Date.parse(c.updatedAt)) + ' 수정' : '';
    return '<article class="s-gcard" data-ch="' + esc(c.key) + '">' +
      '<div class="s-ghead">' +
        '<span class="s-gflag" aria-hidden="true">' + esc(c.flag || '📺') + '</span>' +
        '<div><h4>' + esc(c.label) + (c.badge && c.badge !== c.label ? '<span>' + esc(c.badge) + '</span>' : '') + '</h4>' +
        '<p>' + esc(c.subtitle || '') + upd + '</p></div>' +
      '</div>' +
      '<div class="s-pills">' + pills + '</div>' +
      (c.sourceUrl ? '<a class="s-glink" href="' + esc(c.sourceUrl) + '" target="_blank" rel="noopener noreferrer">▧ 노션 원문 ↗</a>' : '') +
    '</article>';
  }

  function renderGuide() {
    var grid = $('#guideGrid');
    if (!grid) return;
    var sync = $('#guideSynced');
    var foot = $('#guideFoot');
    if (guideState.loading && !guideState.cards.length) {
      grid.innerHTML = '<div class="s-skel"><i class="w30"></i><i class="w90"></i><i class="w60"></i></div>' +
        '<div class="s-skel"><i class="w30"></i><i class="w90"></i><i class="w60"></i></div>';
      return;
    }
    if (guideState.error && !guideState.cards.length) {
      grid.innerHTML = '<div class="s-empty"><b>지침서를 읽지 못했습니다</b>' + esc(guideState.error) + '</div>';
      if (sync) sync.textContent = '노션 읽기 실패';
      return;
    }
    grid.innerHTML = guideState.cards.map(guideCardHTML).join('');
    if (sync) sync.textContent = '노션 원문 기준 · ' + relTime(guideState.fetchedAt) + ' 동기화 · 피클 토큰 0';
    if (foot && guideState.note) foot.textContent = guideState.note;
  }

  /* ── 📈 터진 쇼츠 vs 안 터진 쇼츠 (이미 받아온 수치로 계산) ── */
  var ytCmp = { filter: 'all' };

  function ytCmpCandidates() {
    var out = [];
    ytChannels().forEach(function (ch) {
      (ch.videos || []).forEach(function (v) {
        if (v.privacy && v.privacy !== 'public') return;   // 예약·비공개는 비교에서 뺀다
        if (Number(v.views) > 0) out.push({ ch: ch, v: v });
      });
    });
    return out;
  }

  function cmpRowHTML(row, rank, maxViews, hot) {
    var v = row.v;
    var dur = '';
    if (v.durationSeconds) dur = Math.floor(v.durationSeconds / 60) + ':' + pad2(v.durationSeconds % 60);
    var pct = maxViews > 0 ? Math.max(3, Math.round((Number(v.views) || 0) / maxViews * 100)) : 3;
    var when = String(v.publishedAt || '').slice(5, 10).replace('-', '/');
    return '<div class="s-crow">' +
      '<span class="n">' + pad2(rank) + '</span>' +
      '<span class="b">' +
        '<a class="t" href="' + esc(v.url || '#') + '" target="_blank" rel="noopener noreferrer">' + esc(ytCleanTitle(v.title) || '—') + '</a>' +
        '<span class="m">' +
          (dur ? '<span>' + dur + '</span>' : '') +
          (when ? '<span>' + esc(when) + '</span>' : '') +
          '<b>조회 ' + ytNum(v.views) + '</b>' +
          (ytCmp.filter === 'all' ? '<span>' + esc(ytName(row.ch)) + '</span>' : '') +
        '</span>' +
        '<span class="s-bar"><i style="width:' + pct + '%"></i></span>' +
      '</span>' +
    '</div>';
  }

  function renderYtCompare() {
    var box = $('#ytCompare');
    var tabsEl = $('#ytCompareTabs');
    var sub = $('#ytCompareSub');
    var note = $('#ytCompareNote');
    if (!box || !tabsEl) return;

    var chs = ytChannels();
    var keys = [{ key: 'all', label: '전체' }].concat(chs.map(function (c) {
      return { key: c.key, label: ytName(c) };
    }));
    if (!keys.some(function (k) { return k.key === ytCmp.filter; })) ytCmp.filter = 'all';
    tabsEl.innerHTML = keys.map(function (k) {
      return '<button type="button" data-cmp="' + esc(k.key) + '" aria-pressed="' + (k.key === ytCmp.filter ? 'true' : 'false') + '">' +
        esc(k.label.trim()) + '</button>';
    }).join('');

    if (!ytState.data) {
      box.innerHTML = '<div class="s-empty"><b>아직 수치가 없습니다</b>유튜브 통계를 불러오면 자동으로 비교합니다.</div>';
      if (sub) sub.textContent = '';
      if (note) note.hidden = true;
      return;
    }

    var rows = ytCmpCandidates();
    var byKey = {};
    rows.forEach(function (r) { (byKey[r.ch.key] = byKey[r.ch.key] || []).push(r); });

    var groups = ytCmp.filter === 'all'
      ? Object.keys(byKey).map(function (k) { return byKey[k]; })
      : (byKey[ytCmp.filter] ? [byKey[ytCmp.filter]] : []);

    if (!groups.length) {
      box.innerHTML = '<div class="s-empty"><b>비교할 영상이 없습니다</b>이 채널의 공개 영상 수치를 아직 받지 못했습니다.</div>';
      if (sub) sub.textContent = '';
      return;
    }

    var html = '';
    var totalTop = 0, totalLow = 0, countTop = 0, countLow = 0;
    if (ytCmp.filter === 'all') {
      /* 전체: 채널별 한 쌍을 만들어 세로로 쌓는다 */
      Object.keys(byKey).forEach(function (k) {
        var list = byKey[k].slice().sort(function (a, b) { return (Number(b.v.views) || 0) - (Number(a.v.views) || 0); });
        var pair = ytCmpPair(list, k);
        if (!pair) return;
        html += pair.html;
        totalTop += pair.topViews; totalLow += pair.lowViews;
        countTop += pair.topN; countLow += pair.lowN;
      });
    } else {
      var list = groups[0].slice().sort(function (a, b) { return (Number(b.v.views) || 0) - (Number(a.v.views) || 0); });
      var pair = ytCmpPair(list, ytCmp.filter);
      if (pair) {
        html = pair.html;
        totalTop = pair.topViews; totalLow = pair.lowViews;
        countTop = pair.topN; countLow = pair.lowN;
      }
    }
    if (!html) html = '<div class="s-empty"><b>비교할 영상이 모자랍니다</b>공개 영상이 2편 이상 있어야 상·하위를 나눌 수 있습니다.</div>';
    box.innerHTML = html;

    if (sub) {
      sub.textContent = countTop && countLow
        ? '상위 평균 ' + ytNum(Math.round(totalTop / countTop)) + ' vs 하위 평균 ' + ytNum(Math.round(totalLow / countLow))
        : '';
    }
    if (note) {
      var ratio = countLow && totalLow > 0 ? (totalTop / countTop) / (totalLow / countLow) : 0;
      if (ratio >= 1.5) {
        note.hidden = false;
        note.innerHTML = '상위 5편 평균 조회수가 하위 5편의 <b>' + ratio.toFixed(1) + '배</b>입니다. 잘 된 편의 주제·첫 1~2초 훅을 다음 소재에 그대로 적용해 보세요.';
      } else {
        note.hidden = true;
      }
    }
  }

  /** 채널 한 곳의 목록(조회수 내림차순) → 좌우 2단 카드 HTML */
  function ytCmpPair(list, key) {
    if (list.length < 4) return null;           // 2편씩 나누기에도 모자라면 건너뛴다
    var n = Math.min(5, Math.floor(list.length / 2));
    var top = list.slice(0, n);
    var low = list.slice(-n).reverse();         // 조회수 낮은 순
    var maxViews = Number(top[0].v.views) || 1;
    var label = key === 'all' ? '' : ytName(top[0].ch);
    var topHTML = top.map(function (r, i) { return cmpRowHTML(r, i + 1, maxViews, true); }).join('');
    var lowHTML = low.map(function (r, i) { return cmpRowHTML(r, i + 1, maxViews, false); }).join('');
    var topSum = top.reduce(function (s, r) { return s + (Number(r.v.views) || 0); }, 0);
    var lowSum = low.reduce(function (s, r) { return s + (Number(r.v.views) || 0); }, 0);
    return {
      topViews: topSum, lowViews: lowSum, topN: top.length, lowN: low.length,
      html: '<div class="s-cmp-grid" data-ch="' + esc(key) + '">' +
        '<section class="s-cmp-panel hit">' +
          '<div class="s-cmp-head"><h4>🔥 터진 쇼츠 TOP ' + top.length + (label ? ' · ' + esc(label) : '') + '</h4><span>조회수 높은 순</span></div>' +
          topHTML +
        '</section>' +
        '<section class="s-cmp-panel low">' +
          '<div class="s-cmp-head"><h4>💤 안 터진 쇼츠 BOTTOM ' + low.length + (label ? ' · ' + esc(label) : '') + '</h4><span>조회수 낮은 순</span></div>' +
          lowHTML +
        '</section>' +
      '</div>'
    };
  }

  /* ──────────────────────────────────────────────────────────────
     🔥 대박 공식 분석 & 소재 추천
     · Edge Function get-studio-formula 가 5채널의 YouTube Analytics(스튜디오) 지표를
       채널 주인 토큰으로 직접 읽어 Top3 + 대박 공식 3 + 추천 소재 3 으로 돌려준다.
       (피클 토큰 0 · 무료 Gemini · 서버 3시간 캐시)
     · 추천 소재의 「＋ 접수함으로」는 # 비서-통합-회의실 접수함 양식에 제목·훅·근거를
       그대로 채우고, 참고 URL 에는 그 공식이 나온 Top 영상 링크를 넣는다.
     ─────────────────────────────────────────────────────────────── */
  var FORMULA_CH = {
    kr: { flag: '🇰🇷', label: '별별해외이슈', intake: 'kr', cls: 'kr' },
    jp: { flag: '🗣', label: '엑스의 고백', intake: 'jp', cls: 'jp' },
    sk: { flag: '🎬', label: '숏까뜨', intake: 'sk', cls: 'sk' },
    gt: { flag: '📺', label: '방구석테레비', intake: 'gt', cls: 'gt' },
    c404: { flag: '🕵️', label: '케이스 404', intake: 'c404', cls: 'c404' }
  };
  var formulaState = {
    data: null, fetchedAt: 0, loading: false, started: false, inFlight: false, error: null, filter: 'all'
  };

  function formulaUrl() {
    return CFG.formulaFunctionUrl || ((CFG.supabaseUrl || '') + '/functions/v1/get-studio-formula');
  }

  function formulaFetch(force) {
    if (formulaState.inFlight) return;
    formulaState.inFlight = true;
    formulaState.loading = true;
    var btn = $('#formulaRefresh');
    if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
    renderTop();
    var sync = $('#formulaSynced');
    if (sync && !formulaState.data) sync.textContent = '5채널 유튜브 스튜디오 지표를 읽고 대박 공식을 뽑는 중…';
    fetch(formulaUrl() + (force ? '?refresh=1' : ''), { headers: functionHeaders(), cache: 'no-store' })
      .then(function (res) {
        return res.json().then(function (j) { return { ok: res.ok, body: j }; })
          .catch(function () { return { ok: false, body: null }; });
      })
      .then(function (r) {
        var j = r.body || {};
        if (!r.ok || j.ok === false) {
          throw new Error(j.message || j.error || ('대박 공식 분석 응답 오류 (HTTP ' + (r.status || '?') + ')'));
        }
        formulaState.data = j;
        formulaState.fetchedAt = Date.parse(j.fetchedAt) || Date.now();
        formulaState.error = null;
        formulaState.started = true;
      })
      .catch(function (err) {
        formulaState.error = (err && err.message) || '대박 공식을 읽지 못했습니다.';
        formulaState.started = true;
      })
      .then(function () {
        formulaState.inFlight = false;
        formulaState.loading = false;
        if (btn) { btn.disabled = false; btn.removeAttribute('aria-busy'); }
        renderFormula();
        renderIntakeRecs();
        renderTop();
        renderDrawer();
      });
  }

  function fChannels() {
    var list = (formulaState.data && formulaState.data.channels) || [];
    if (formulaState.filter === 'all') return list;
    return list.filter(function (c) { return c.key === formulaState.filter; });
  }
  function fChannel(key) {
    var list = (formulaState.data && formulaState.data.channels) || [];
    for (var i = 0; i < list.length; i++) if (list[i].key === key) return list[i];
    return null;
  }

  function fSec(sec) {
    if (sec == null || isNaN(Number(sec))) return '집계 중';
    var s = Math.round(Number(sec));
    return s >= 60 ? (Math.floor(s / 60) + '분 ' + (s % 60) + '초') : (s + '초');
  }
  function fCount(v) {
    if (v == null || isNaN(Number(v))) return '—';
    return Number(v).toLocaleString('ko-KR');
  }
  function fDate(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return '';
    return (d.getMonth() + 1) + '/' + d.getDate();
  }
  function fPctText(v) {
    if (v == null || isNaN(Number(v))) return null;
    return (Math.round(Number(v) * 10) / 10) + '%';
  }

  function fTopHTML(ch) {
    if (!ch.top || !ch.top.length) {
      return '<div class="s-empty"><b>공개 영상이 아직 없습니다</b>이 채널에 영상이 올라오면 조회수 Top 3 가 여기에 나옵니다.</div>';
    }
    return ch.top.map(function (v) {
      var keep = fPctText(v.averageViewPercentage);
      var eng = fPctText(v.engagementPct);
      var subs = v.subscribersGained == null ? null : ('+' + fCount(v.subscribersGained) + '명');
      var metrics =
        '<div class="f-m m-views"><b>' + fCount(v.views) + '</b><span>조회수</span></div>' +
        '<div class="f-m m-subs"><b>' + (subs || '집계 중') + '</b><span>구독자 유입</span></div>' +
        '<div class="f-m m-keep"><b>' + (keep || '집계 중') + '</b><span>시청 유지율</span>' +
          (v.averageViewDuration != null ? '<em>평균 시청 ' + fSec(v.averageViewDuration) + '</em>' : '') + '</div>' +
        '<div class="f-m m-eng"><b>' + (eng || '—') + '</b><span>참여율</span>' +
          ((v.likes != null || v.comments != null) ? '<em>좋아요 ' + fCount(v.likes) + ' · 댓글 ' + fCount(v.comments) + '</em>' : '') + '</div>';
      return '<article class="f-v">' +
        '<div class="f-vtop">' +
          '<span class="f-rank r' + v.rank + '">' + v.rank + '</span>' +
          '<img class="f-thumb" src="' + esc(v.thumbnail || '') + '" alt="" loading="lazy" referrerpolicy="no-referrer" />' +
          '<div class="f-vtitle">' +
            '<a href="' + esc(v.url || '#') + '" target="_blank" rel="noopener noreferrer">' + esc(ytCleanTitle(v.title) || '제목 없음') + '</a>' +
            '<span class="f-vmeta">' +
              (v.durationSeconds != null ? '<span>' + fSec(v.durationSeconds) + (v.isShort ? ' · 쇼츠' : '') + '</span>' : '') +
              (v.publishedAt ? '<span>' + fDate(v.publishedAt) + '</span>' : '') +
            '</span>' +
          '</div>' +
        '</div>' +
        '<div class="f-metrics">' + metrics + '</div>' +
        (v.dataNote ? '<p class="f-pending">◷ ' + esc(v.dataNote) + '</p>' : '') +
      '</article>';
    }).join('');
  }

  function fFormulasHTML(ch) {
    if (!ch.formulas || !ch.formulas.length) {
      return '<div class="s-empty"><b>공식을 만들지 못했습니다</b>' + esc((ch.ai && ch.ai.error) || '잠시 뒤 새로고침해 주세요.') + '</div>';
    }
    return ch.formulas.map(function (f, i) {
      return '<article class="f-f">' +
        '<span class="f-fnum">' + (i + 1) + '</span>' +
        '<div class="f-fbody">' +
          '<b>' + esc(f.name || ('공식 ' + (i + 1))) + '</b>' +
          (f.evidence ? '<p>' + esc(f.evidence) + '</p>' : '') +
          (f.detail ? '<em>' + esc(f.detail) + '</em>' : '') +
        '</div>' +
      '</article>';
    }).join('');
  }

  function fRecsHTML(ch) {
    if (!ch.recommendations || !ch.recommendations.length) return '';
    return ch.recommendations.map(function (r, i) {
      var fname = r.formulaName || ((ch.formulas && ch.formulas[(r.formula || i + 1) - 1] && ch.formulas[(r.formula || i + 1) - 1].name) || '');
      return '<article class="f-r">' +
        '<div class="f-rhead">' +
          '<span class="f-rno">추천 ' + (i + 1) + '</span>' +
          (fname ? '<span class="f-rf">공식 ' + (r.formula || i + 1) + ' · ' + esc(fname) + '</span>' : '') +
        '</div>' +
        '<b class="f-rt">' + esc(r.title || '') + '</b>' +
        (r.hook ? '<p class="f-hook"><span>첫 1~2초</span>' + esc(r.hook) + '</p>' : '') +
        (r.reason ? '<p class="f-why">' + esc(r.reason) + '</p>' : '') +
        '<button class="f-send" type="button" data-frec="' + esc(ch.key) + ':' + i + '" title="이 소재를 제작 접수함에 채웁니다">＋ 접수함으로</button>' +
      '</article>';
    }).join('');
  }

  function fChannelHTML(ch) {
    var meta = FORMULA_CH[ch.key] || { flag: ch.flag || '📺', label: ch.label || ch.key, cls: '' };
    var st = ch.stats || {};
    var an = ch.analytics || {};
    var sub = [];
    if (st.subscribers != null) sub.push('구독 ' + fCount(st.subscribers) + '명');
    if (st.videos != null) sub.push('영상 ' + fCount(st.videos) + '편');
    if (an.ok && an.endDate) sub.push(an.endDate.slice(5).replace('-', '/') + ' 기준');
    var aiBadge = ch.ai && ch.ai.ok
      ? '<span class="f-ai ok">🤖 AI 분석</span>'
      : '<span class="f-ai warn" title="' + esc((ch.ai && ch.ai.error) || '') + '">규칙 기반</span>';
    var errNote = ch.error
      ? '<p class="f-err">' + esc(ch.error) + '</p>'
      : ((!an.ok && an.error) ? '<p class="f-err">스튜디오 지표를 읽지 못했습니다 — ' + esc(an.error) + '</p>' : '');
    return '<section class="f-ch" data-ch="' + esc(ch.key) + '">' +
      '<div class="f-chhead">' +
        '<span class="f-cflag ' + esc(meta.cls || '') + '" aria-hidden="true">' + esc(meta.flag) + '</span>' +
        '<div class="f-chname"><b>' + esc(ch.label || meta.label) + '</b><small>' + esc(sub.join(' · ')) + '</small></div>' +
        aiBadge +
      '</div>' +
      errNote +
      '<h3 class="f-h"><span aria-hidden="true">🏆</span> 조회수 Top 3 스튜디오 성적표</h3>' +
      '<div class="f-tops">' + fTopHTML(ch) + '</div>' +
      '<h3 class="f-h"><span aria-hidden="true">🔥</span> 대박 공식 3가지</h3>' +
      '<div class="f-forms">' + fFormulasHTML(ch) + '</div>' +
      '<h3 class="f-h"><span aria-hidden="true">💡</span> 이 공식으로 추천하는 다음 소재 3가지</h3>' +
      '<div class="f-recs">' + fRecsHTML(ch) + '</div>' +
    '</section>';
  }

  function renderFormula() {
    var host = $('#formulaBody');
    if (!host) return;
    var sync = $('#formulaSynced');
    var cacheEl = $('#formulaCache');

    if (formulaState.loading && !formulaState.data) {
      host.innerHTML = '<div class="s-skel"><i class="w30"></i><i class="w90"></i><i class="w60"></i></div>' +
        '<div class="s-skel"><i class="w30"></i><i class="w90"></i><i class="w60"></i></div>';
      if (sync) sync.textContent = '5채널 유튜브 스튜디오 지표를 읽고 대박 공식을 뽑는 중… (처음 10초 안팎)';
      if (cacheEl) cacheEl.textContent = '';
      return;
    }
    if (formulaState.error && !formulaState.data) {
      host.innerHTML = '<div class="s-empty"><b>대박 공식을 읽지 못했습니다</b>' + esc(formulaState.error) +
        '<br>잠시 뒤 「새로고침」을 눌러 주세요.</div>';
      if (sync) sync.textContent = '읽기 실패 · 피클 토큰 0';
      return;
    }
    if (!formulaState.data) {
      host.innerHTML = '<div class="s-empty"><b>아직 불러온 공식이 없습니다</b>「새로고침」을 눌러 5채널 스튜디오 수치를 읽어 오세요.</div>';
      return;
    }

    var data = formulaState.data;
    var list = fChannels();
    host.innerHTML = list.map(fChannelHTML).join('');

    var range = data.range || {};
    var aiOk = list.filter(function (c) { return c.ai && c.ai.ok; }).length;
    if (sync) {
      sync.textContent = list.length + '채널 · 스튜디오 ' + (range.endDate || '—') + '까지 · AI 분석 ' + aiOk + '/' + list.length +
        ' · ' + (formulaState.loading ? '새로 읽는 중' : relTime(formulaState.fetchedAt)) + ' 기준 · 피클 토큰 0';
    }
    if (cacheEl) {
      var bits = [];
      if (range.endDate) bits.push('유튜브 스튜디오 ' + range.endDate + '까지 집계');
      bits.push('최근 2일은 집계 전');
      bits.push('3시간 캐시 · 「새로고침」은 직접 갱신');
      cacheEl.textContent = bits.join(' · ');
    }
  }

  /* 추천 소재 → 📥 제작 접수함 채우기 */
  function formulaToIntake(key, idx) {
    var ch = fChannel(key);
    if (!ch) { toast('채널 정보를 찾지 못했습니다. 새로고침해 주세요.'); return; }
    var rec = (ch.recommendations || [])[Number(idx)];
    if (!rec) { toast('추천 소재를 찾지 못했습니다.'); return; }
    var meta = FORMULA_CH[key] || { intake: key };
    var ref = (ch.top || [])[Math.min(Number(idx), (ch.top || []).length - 1)] || (ch.top || [])[0] || null;

    ui.formulaOpen = false;
    ui.guideOpen = false;
    ui.intakeOpen = true;
    applyRoomMode();
    renderTop();
    renderDrawer();
    pnSync();

    var chInput = $('input[name="intakeChannel"][value="' + meta.intake + '"]');
    if (chInput) chInput.checked = true;
    var urlEl = $('#intakeUrl');
    if (urlEl) urlEl.value = ref ? (ref.url || '') : '';
    var noteEl = $('#intakeNote');
    if (noteEl) {
      var fname = rec.formulaName || ((ch.formulas && ch.formulas[(rec.formula || 1) - 1] && ch.formulas[(rec.formula || 1) - 1].name) || '');
      noteEl.value = '[🔥 대박 공식 추천] ' + (rec.title || '') +
        '\n훅: ' + (rec.hook || '—') +
        '\n공식: ' + (fname || ('공식 ' + (rec.formula || 1))) + ' — ' + (rec.reason || '') +
        (ref ? '\n참고: 조회수 ' + fCount(ref.views) + ' · ' + ytCleanTitle(ref.title) : '');
    }
    var panel = $('#intakePanel');
    if (panel && panel.scrollIntoView) {
      try { panel.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { panel.scrollIntoView(); }
    }
    intakeSetStatus('🔥 대박 공식 추천을 채웠습니다 · 채널·담당 비서를 확인하고 「접수 등록」을 누르세요.', 'ok');
    var focusEl = $('#intakeNote');
    if (focusEl && focusEl.focus) { try { focusEl.focus({ preventScroll: true }); } catch (e) { /* ignore */ } }
    toast('🔥 추천 소재를 접수함에 채웠습니다.');
  }

  function bindFormula() {
    var rf = $('#formulaRefresh');
    if (rf) rf.addEventListener('click', function () { formulaFetch(true); });
    var chips = $('#formulaFilter');
    if (chips) {
      chips.addEventListener('click', function (e) {
        var b = e.target.closest('[data-f]');
        if (!b) return;
        var f = b.getAttribute('data-f');
        if (!f) return;
        formulaState.filter = f;
        Array.prototype.forEach.call(chips.querySelectorAll('[data-f]'), function (x) {
          x.setAttribute('aria-pressed', x.getAttribute('data-f') === f ? 'true' : 'false');
        });
        renderFormula();
      });
    }
    var body = $('#formulaBody');
    if (body) {
      body.addEventListener('click', function (e) {
        var b = e.target.closest('[data-frec]');
        if (!b) return;
        var raw = b.getAttribute('data-frec') || '';
        var parts = raw.split(':');
        formulaToIntake(parts[0], parts[1]);
      });
    }
  }

  /* ── 공통 바인딩 ─────────────────────────────────────────── */
  function bindStudio() {
    var rf = $('#radarRefresh');
    if (rf) rf.addEventListener('click', function () { radarFetch(true); });
    /* 🔥 대박 공식 추천 소재 — 접수함으로 / 다시 분석 / 영역 바로가기 */
    var rrf = $('#intakeRecsRefresh');
    if (rrf) rrf.addEventListener('click', function () { formulaFetch(true); });
    var recs = $('#intakeRecs');
    if (recs) {
      recs.addEventListener('click', function (e) {
        var fb = e.target.closest('[data-frec]');
        if (fb) {
          var raw = (fb.getAttribute('data-frec') || '').split(':');
          formulaToIntake(raw[0], raw[1]);
          return;
        }
        if (e.target.closest('[data-intakerec="fetch"]')) formulaFetch(true);
      });
    }
    var iband = document.querySelector('.today-band');
    if (iband) {
      iband.addEventListener('click', function (e) {
        var a = e.target.closest('[data-jump]');
        if (!a) return;
        e.preventDefault();
        var t = document.getElementById(a.getAttribute('data-jump'));
        if (t && t.scrollIntoView) t.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    }
    var gf = $('#guideRefresh');
    if (gf) gf.addEventListener('click', function () { guideFetch(true); });

    var grid = $('#radarGrid');
    if (grid) {
      grid.addEventListener('click', function (e) {
        var btn = e.target.closest('[data-send]');
        if (btn) { intakeFillFromRadar(btn.getAttribute('data-send')); return; }
      });
    }

    /* 📱 태블릿 서버 카드 · 🎬 태블릿 영상 레이더 */
    var trf = $('#tabletRefresh');
    if (trf) trf.addEventListener('click', function () { tabletFetch(true); });
    var trr = $('#tabletRadarRefresh');
    if (trr) trr.addEventListener('click', function () { tabletRadarFetch(true); });
    var tcl = $('#tabletCleanup');
    if (tcl) tcl.addEventListener('click', function () { tabletAction('cleanup'); });
    var trs = $('#tabletRestart');
    if (trs) trs.addEventListener('click', function () { tabletAction('restart'); });
    var tgrid = $('#tabletRadarGrid');
    if (tgrid) {
      tgrid.addEventListener('click', function (e) {
        var btn = e.target.closest('[data-tsend]');
        if (btn) { tabletToIntake(btn.getAttribute('data-tsend')); return; }
      });
    }

    var form = $('#intakeForm');
    if (form) form.addEventListener('submit', intakeSubmit);

    var paste = $('#intakePaste');
    if (paste) {
      paste.addEventListener('click', function () {
        var input = $('#intakeUrl');
        if (!input) return;
        if (navigator.clipboard && navigator.clipboard.readText) {
          navigator.clipboard.readText().then(function (t) {
            input.value = (t || '').trim();
            intakeSetStatus(input.value ? '붙여넣었습니다.' : '클립보드가 비어 있습니다.');
          }).catch(function () { input.focus(); });
        } else {
          input.focus();
        }
      });
    }
    var urlEl = $('#intakeUrl');
    if (urlEl) {
      urlEl.addEventListener('input', function () {
        var el = $('#intakeStatus');
        if (el && el.getAttribute('data-state') === 'error') { el.textContent = ''; el.removeAttribute('data-state'); }
      });
    }

    var cmpTabs = $('#ytCompareTabs');
    if (cmpTabs) {
      cmpTabs.addEventListener('click', function (e) {
        var b = e.target.closest('[data-cmp]');
        if (!b) return;
        ytCmp.filter = b.getAttribute('data-cmp');
        renderYtCompare();
      });
    }
  }

  /* 채널방과 회의실의 화면·컴포저를 서로 섮이지 않게 전환한다 */
  function applyRoomMode() {
    var intake = !!ui.intakeOpen;
    var formula = !intake && !!ui.formulaOpen;
    var guide = !intake && !formula && !!ui.guideOpen;
    var ss = !intake && !formula && !guide && !!ui.shortsOpen;
    var real = !intake && !formula && !guide && !ss && !!ui.realOpen;
    var office = !intake && !formula && !guide && !ss && !real && !!ui.officeOpen;
    var board = !intake && !formula && !guide && !ss && !real && !office && !!ui.boardOpen;
    var quota = !intake && !formula && !guide && !ss && !office && !real && !board && isQuotaRoom();
    var cal = !intake && !formula && !guide && !ss && !office && !real && !board && isCalendarRoom();
    var yt = !intake && !formula && !guide && !ss && !office && !real && !board && isYoutubeRoom();
    var channel = quota || cal || yt || intake || formula || guide || ss || office || real || board;
    document.body.classList.toggle('quota-mode', quota);
    document.body.classList.toggle('calendar-mode', cal);
    document.body.classList.toggle('yt-mode', yt);
    var ysub = yt ? (ytState.sub || 'status') : 'status';
    document.body.classList.toggle('ytsub-status', yt && ysub === 'status');
    document.body.classList.toggle('ytsub-dash', yt && ysub === 'dash');
    document.body.classList.toggle('ytsub-cmp', yt && ysub === 'cmp');
    document.body.classList.toggle('ytsub-real', yt && ysub === 'real');
    document.body.classList.toggle('ai-mode', ss);
    document.body.classList.toggle('ss-mode', ss);
    document.body.classList.toggle('office-mode', office);
    document.body.classList.toggle('intake-mode', intake);
    document.body.classList.toggle('formula-mode', formula);
    document.body.classList.toggle('guide-mode', guide);
    document.body.classList.toggle('real-mode', real);
    document.body.classList.toggle('board-mode', board);
    var bv = $('#boardView');
    if (bv) bv.hidden = !board;
    var iv = $('#intakeView');
    if (iv) iv.hidden = !intake;
    var fv = $('#formulaView');
    if (fv) fv.hidden = !formula;
    var gv = $('#guideView');
    if (gv) gv.hidden = !guide;
    var sv = $('#shortsView');
    if (sv) sv.hidden = !ss;
    var ov = $('#officeView');
    if (ov) ov.hidden = !office;
    var qv = $('#quotaView');
    if (qv) qv.hidden = !quota;
    var cv = $('#calendarView');
    if (cv) cv.hidden = !cal;
    var yv = $('#youtubeView');
    if (yv) yv.hidden = !yt;
    var rv = $('#realView');
    if (rv) rv.hidden = !real;
    if (real) { renderYtReal(); bindYtReal(); }
    var sum = $('#summaryBar');
    if (sum) sum.hidden = channel;
    var comp = $('#composer');
    if (comp) comp.hidden = channel;
    var members = $('#membersBtn');
    if (members) members.hidden = channel;
    var sBtn = $('#searchBtn');
    if (sBtn) sBtn.hidden = channel;
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', '#0b0d12');
    if (channel) {
      $('#chatView').hidden = true;
      $('#dashboard').hidden = true;
      if (ui.searchOpen) closeSearch();
    } else {
      $('#chatView').hidden = !!ui.dashboardOpen;
      $('#dashboard').hidden = !ui.dashboardOpen;
    }
    /* 캘린더·유튜브는 '한 번도 못 받았을 때'만 자동으로 받아온다.
       이미 받아 둔 자료는 자동으로 다시 읽지 않고, 화면의 '새로고침' 버튼으로만 갱신한다(기본 수동). */
    if (cal && !calState.inFlight && !calState.started) {
      calFetch(false);
    }
    if (yt && !ytState.inFlight && !ytState.started) {
      ytFetch(false);
    }
    /* 🆕 우리 채널 현황은 노션 06 일정(예약·미제작·배지)과 합쳐 그리므로 캘린더도 함께 읽는다 */
    if (yt && !calState.inFlight && !calState.started) {
      calFetch(false);
    }
    if (intake && !radarState.loading && !radarState.started) {
      radarFetch(false);
    }
    /* 🔥 대박 공식 추천 소재도 오늘의 소재 영역에 함께 — 서버 3시간 캐시라 한 번만 읽는다 */
    if (intake && !formulaState.loading && !formulaState.inFlight && !formulaState.started) {
      formulaFetch(false);
    }
    if (formula && !formulaState.loading && !formulaState.inFlight && !formulaState.started) {
      formulaFetch(false);
    }
    if (guide && !guideState.loading && !guideState.started) {
      guideFetch(false);
    }
    /* 🗂️ 편별 상태 보드 — 노션 캘린더(시드)가 없으면 한 번 읽는다 */
    if (board && !calState.inFlight && !calState.started) {
      calFetch(false);
    }
  }

  /* ── rendering: mentions & drawer & members ──────────────── */
  function renderMentionChips() {
    var row = $('#mentionRow');
    row.innerHTML = '';
    var all = document.createElement('button');
    all.className = 'm-chip all';
    all.type = 'button';
    all.textContent = '@전체';
    all.addEventListener('click', function () { insertMention('전체'); });
    row.appendChild(all);

    var room = currentRoom();
    if (!room) return;
    room.assistants.forEach(function (a) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'm-chip';
      b.textContent = (a.emoji ? a.emoji + ' ' : '') + '@' + a.name;
      b.addEventListener('click', function () { insertMention(a.name); });
      row.appendChild(b);
    });
  }

  function goRoom(r) {
    var wasTool = !!(ui.intakeOpen || ui.guideOpen || ui.formulaOpen);
    var wasShorts = !!ui.shortsOpen;
    if (ui.officeOpen) ui.officeOpen = false;
    ui.boardOpen = false;
    ui.intakeOpen = false;
    ui.formulaOpen = false;
    ui.guideOpen = false;
    if (wasShorts) { ui.shortsOpen = false; shortsState.open = false; }
    if (r.id !== state.activeRoomId) {
      state.activeRoomId = r.id;
      ui.search = '';
      $('#searchInput').value = '';
      closeDrawer();
      renderAll();
      setDashboard(false);
      if (!isQuotaRoom() && !isCalendarRoom() && !isYoutubeRoom()) scrollToBottom();
      toast('# ' + r.name + ((r.slug === QUOTA_SLUG || r.slug === CAL_SLUG || r.slug === YT_SLUG) ? ' 채널방으로 이동했습니다.' : ' 회의실로 이동했습니다.'));
    } else {
      closeDrawer();
      if (wasTool || wasShorts) renderAll();
    }
    autoRefreshVisible();
  }

  function renderDrawer() {
    var roomsEl = $('#roomList');
    roomsEl.innerHTML = '';
    if (!state.rooms.length) {
      roomsEl.innerHTML = '<p class="set-hint">회의실을 불러오는 중…</p>';
    }
    state.rooms.filter(function (r) { return r.slug !== QUOTA_SLUG && r.slug !== CAL_SLUG && r.slug !== YT_SLUG; }).forEach(function (r) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'room-item' + (r.id === state.activeRoomId ? ' active' : '');
      b.innerHTML = '<span class="hash">#</span><span class="rname">' + esc(r.name) + '</span>' +
        '<small>' + r.assistants.length + '명</small>';
      b.addEventListener('click', function () { goRoom(r); });
      roomsEl.appendChild(b);
    });

    var listEl = $('#drawerAssistants');
    listEl.innerHTML = '';
    var room = currentRoom();
    var lbl = $('#drawerMembersLabel');
    /* 📅 업로드 캘린더·📺 유튜브 대시보드는 채널방 화면 — 회의실 참여 비서 목록을 그리지 않는다 */
    var memberSec = listEl.parentNode;
    if (memberSec) memberSec.style.display = (isCalendarRoom() || isYoutubeRoom()) ? 'none' : '';
    if (ui.intakeOpen) {
      if (lbl) lbl.textContent = '레이더';
      $('#drawerMemberCount').textContent = radarState.items.length;
      if (!radarState.items.length) {
        listEl.innerHTML = '<p class="set-hint">' + (radarState.loading ? '레이더를 읽는 중…' : '아직 받은 소재가 없습니다. 「새로고침」을 눌러 보세요.') + '</p>';
      }
      radarState.items.slice(0, 8).forEach(function (it) {
        var row = document.createElement('div');
        row.className = 'da-row';
        row.innerHTML = '<span class="dot" data-state="ok"></span>' +
          '<span class="da-name">' + esc((RADAR_CH[it.channel] || RADAR_CH.kr).flag) + ' ' + esc(it.title).slice(0, 46) + '</span>' +
          '<span class="da-pct">' + esc(it.sourceName) + '</span>';
        listEl.appendChild(row);
      });
      return;
    }
    if (ui.formulaOpen) {
      if (lbl) lbl.textContent = '대박 공식';
      var fch = fChannels();
      $('#drawerMemberCount').textContent = fch.length;
      if (!fch.length) {
        listEl.innerHTML = '<p class="set-hint">' + (formulaState.loading ? '스튜디오 지표를 읽는 중…' : '「새로고침」을 눌러 5채널 공식을 읽어 오세요.') + '</p>';
      }
      fch.forEach(function (ch) {
        var row = document.createElement('div');
        row.className = 'da-row';
        var top = (ch.top || [])[0];
        row.innerHTML = '<span class="dot" data-state="' + (ch.ai && ch.ai.ok ? 'ok' : 'unknown') + '"></span>' +
          '<span class="da-name">' + esc(FORMULA_CH[ch.key] ? FORMULA_CH[ch.key].flag : (ch.flag || '📺')) + ' ' + esc(ch.label || '') + '</span>' +
          '<span class="da-pct">' + esc(top ? ('조회 ' + fCount(top.views)) : '—') + '</span>';
        listEl.appendChild(row);
      });
      return;
    }
    if (ui.guideOpen) {
      if (lbl) lbl.textContent = '채널 규격';
      $('#drawerMemberCount').textContent = guideState.cards.length;
      guideState.cards.forEach(function (c) {
        var row = document.createElement('div');
        row.className = 'da-row';
        row.innerHTML = '<span class="dot" data-state="' + (c.pills.length ? 'ok' : 'unknown') + '"></span>' +
          '<span class="da-name">' + esc(c.flag) + ' ' + esc(c.label) + '</span>' +
          '<span class="da-pct">' + c.pills.length + '개 규격</span>';
        listEl.appendChild(row);
      });
      return;
    }
    if (lbl) lbl.textContent = isQuotaRoom() ? 'API 상태' : '참여 비서';
    if (isQuotaRoom()) {
      $('#drawerMemberCount').textContent = state.quotas.length;
      if (!state.quotas.length) {
        listEl.innerHTML = '<p class="set-hint">실측 기록이 없습니다.</p>';
      }
      state.quotas.forEach(function (q) {
        var row = document.createElement('div');
        row.className = 'da-row';
        row.innerHTML = '<span class="dot" data-state="' + quotaDot(q.status) + '"></span>' +
          '<span class="da-name">' + esc(q.emoji) + ' ' + esc(q.label) + '</span>' +
          '<span class="da-pct">' + (q.remainingPct == null ? (QUOTA_STATUS_LABEL[q.status] || '—') : fmtPct(q.remainingPct) + '%') + '</span>';
        listEl.appendChild(row);
      });
      return;
    }
    var assist = room ? room.assistants : [];
    $('#drawerMemberCount').textContent = assist.length;
    if (!assist.length) {
      listEl.innerHTML = '<p class="set-hint">아직 비서가 없습니다.</p>';
    }
    assist.forEach(function (a) {
      var st = statusOf(a);
      var row = document.createElement('div');
      row.className = 'da-row';
      row.innerHTML = '<span class="dot" data-state="' + st + '"></span>' +
        '<span class="da-name">' + esc(a.emoji) + ' ' + esc(a.name) + '</span>' +
        '<span class="da-pct">' + (a.remaining == null ? '—' : fmtPct(a.remaining) + '%') + '</span>';
      listEl.appendChild(row);
    });
  }

  function renderMembers() {
    var listEl = $('#memberList');
    listEl.innerHTML = '';
    var room = currentRoom();
    var assist = room ? room.assistants : [];
    $('#memberModalCount').textContent = assist.length + 1;

    var me = document.createElement('div');
    me.className = 'member-row';
    me.innerHTML = '<div class="avatar" style="background:#111827;width:32px;height:32px;border-radius:10px;font-size:12px">나</div>' +
      '<span class="m-name">나</span><span class="m-sub">회의실 관리자</span>';
    listEl.appendChild(me);

    assist.forEach(function (a) {
      var st = statusOf(a);
      var row = document.createElement('div');
      row.className = 'member-row';
      row.innerHTML = '<div class="avatar' + (a.emoji ? ' emoji' : '') + '" style="background:' + esc(a.color) + ';width:32px;height:32px;border-radius:10px;font-size:12px">' +
        esc(a.emoji || a.name.trim().charAt(0)) + '</div>' +
        '<span class="m-name">' + esc(a.name) + '</span>' +
        '<span class="m-sub">' + esc(a.role || STATUS_LABEL[st]) + (a.remaining == null ? '' : ' · ' + fmtPct(a.remaining) + '%') + '</span>' +
        '<button data-edit="' + esc(a.id) + '">입력</button>';
      listEl.appendChild(row);
    });
  }

  function renderManageList() {
    var listEl = $('#manageList');
    var room = currentRoom();
    var assist = room ? room.assistants : [];
    $('#setAssistCount').textContent = assist.length;
    listEl.innerHTML = '';
    if (!assist.length) {
      listEl.innerHTML = '<p class="set-hint">등록된 비서가 없습니다.</p>';
      return;
    }
    assist.forEach(function (a) {
      var st = statusOf(a);
      var row = document.createElement('div');
      row.className = 'manage-row';
      row.innerHTML = '<span class="dot" data-state="' + st + '"></span>' +
        '<span class="m-name">' + esc(a.emoji) + ' ' + esc(a.name) + '</span>' +
        '<span class="m-sub">' + (a.period === 'daily' ? '일일' : '주간') + ' · ' +
        (a.remaining == null ? '미확인' : fmtPct(a.remaining) + '%') + '</span>' +
        '<button data-edit="' + esc(a.id) + '">수정</button>';
      listEl.appendChild(row);
    });
  }

  /* 📥 오늘의 소재 — 대박 공식 추천 소재(채널마다 1개) */
  function renderIntakeRecs() {
    var host = $('#intakeRecs');
    if (!host) return;
    var cnt = $('#intakeRecsCount');
    var d = formulaState.data;
    if (formulaState.loading && !d) {
      host.innerHTML = '<div class="s-skel"><i class="w30"></i><i class="w90"></i><i class="w60"></i></div>' +
        '<div class="s-skel"><i class="w30"></i><i class="w90"></i><i class="w60"></i></div>';
      if (cnt) cnt.textContent = '';
      return;
    }
    if (!d) {
      host.innerHTML = '<div class="s-empty"><b>대박 공식 추천을 아직 불러오지 않았습니다</b>' +
        (formulaState.error ? esc(formulaState.error) + '<br>' : '') +
        '<button type="button" class="f-send" data-intakerec="fetch">🔥 지금 불러오기 (무료 AI · 3시간 캐시)</button></div>';
      if (cnt) cnt.textContent = '';
      return;
    }
    var cards = [];
    (d.channels || []).forEach(function (ch) {
      var rec = (ch.recommendations || [])[0];
      if (!rec) return;
      var meta = FORMULA_CH[ch.key] || { flag: ch.flag || '📺', label: ch.label || ch.key };
      var fname = rec.formulaName || ((ch.formulas && ch.formulas[(rec.formula || 1) - 1] && ch.formulas[(rec.formula || 1) - 1].name) || '');
      cards.push('<article class="f-r s-rec">' +
        '<div class="f-rhead">' +
          '<span class="f-rno">' + esc(meta.flag) + ' ' + esc(ytName({ key: ch.key, label: ch.label })) + '</span>' +
          (fname ? '<span class="f-rf">공식 ' + esc(rec.formula || 1) + ' · ' + esc(fname) + '</span>' : '') +
        '</div>' +
        '<b class="f-rt">' + esc(rec.title || '') + '</b>' +
        (rec.hook ? '<p class="f-hook"><span>첫 1~2초</span>' + esc(rec.hook) + '</p>' : '') +
        '<button class="f-send" type="button" data-frec="' + esc(ch.key) + ':0" title="이 소재를 제작 접수함에 채웁니다">＋ 접수함으로</button>' +
      '</article>');
    });
    host.innerHTML = cards.length ? cards.join('') : '<div class="s-empty"><b>추천 소재가 비어 있습니다</b>「다시 분석」을 눌러 주세요.</div>';
    if (cnt) cnt.textContent = cards.length ? cards.length + '개' : '';
  }

  function renderAll() {
    renderTop();
    renderDrawer();
    applyRoomMode();
    pnSync();
    if (ui.intakeOpen) {
      if (!tabletState.started && !tabletState.loading) tabletFetch(false);
      if (!tabletRadarState.started && !tabletRadarState.loading) tabletRadarFetch(false);
      renderTablet();
      renderTabletRadar();
      renderRadar();
      renderIntakeRecs();
      return;
    }
    if (ui.formulaOpen) { renderFormula(); return; }
    if (ui.guideOpen) { renderGuide(); return; }
    if (ui.shortsOpen) { renderShortsRoom(); return; }
    if (ui.officeOpen) { renderOfficeRoom(); return; }
    if (isQuotaRoom()) { renderQuota(); return; }
    if (isCalendarRoom()) {
      if (!calState.started) {
        calState.selected = calState.selected || calTodayKey();
        calState.month = calState.month || calMonthOf(calState.selected);
      }
      renderCalendar();
      return;
    }
    if (isYoutubeRoom()) {
      renderYoutube();
      return;
    }
    if (ui.boardOpen) {
      if (window.RoomBoost) window.RoomBoost.renderBoard();
      return;
    }
    renderSummary();
    renderMentionChips();
    if (ui.dashboardOpen) renderDashboard(); else renderChat();
  }

  /* ── message actions ─────────────────────────────────────── */
  async function sendMessage() {
    if (isQuotaRoom() || isCalendarRoom() || isYoutubeRoom()) { toast('이 채널방은 읽기 전용입니다.'); return; }
    var input = $('#composerInput');
    var text = input.value.trim();
    var room = currentRoom();
    if (!text) {
      toast('보낼 내용을 입력하세요.');
      input.focus();
      return;
    }
    if (!room) { toast('회의실을 먼저 불러와 주세요.'); return; }

    input.value = '';
    autoGrow();
    hideMentionPop();

    var tempId = uid('tmp');
    room.messages.push({ id: tempId, roomId: room.id, type: 'user', authorId: 'me', text: text, at: Date.now(), name: '나', emoji: '' });
    sortMessages(room.messages);
    if (ui.dashboardOpen) setDashboard(false);
    renderTop();
    renderChat({ bottom: true });
    settleAtBottom();

    var res = await insertMessage({
      room_id: room.id,
      sender_id: null,
      sender_name: '나',
      sender_role: 'user',
      kind: 'text',
      content: text
    });

    var r = roomById(room.id) || room;
    r.messages = r.messages.filter(function (m) { return m.id !== tempId; });
    if (res.error) {
      toast('전송하지 못했습니다: ' + res.error.message);
    } else if (res.data) {
      var msg = mapMessage(res.data);
      if (!r.messages.some(function (m) { return m.id === msg.id; })) r.messages.push(msg);
      sortMessages(r.messages);
    }
    renderTop();
    if (!ui.dashboardOpen) { renderChat(); settleAtBottom(); }
  }

  /* ── composer helpers ────────────────────────────────────── */
  function autoGrow() {
    var el = $('#composerInput');
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 112) + 'px';
  }

  function insertMention(name) {
    var input = $('#composerInput');
    var start = input.selectionStart || input.value.length;
    var end = input.selectionEnd || input.value.length;
    var before = input.value.slice(0, start);
    var after = input.value.slice(end);
    var token = '@' + name + ' ';
    var needsSpace = before && !/\s$/.test(before);
    input.value = before + (needsSpace ? ' ' : '') + token + after;
    var caret = before.length + (needsSpace ? 1 : 0) + token.length;
    input.focus();
    input.setSelectionRange(caret, caret);
    autoGrow();
    hideMentionPop();
  }

  function currentMentionQuery() {
    var input = $('#composerInput');
    var caret = input.selectionStart || 0;
    var before = input.value.slice(0, caret);
    var m = before.match(/(^|\s)@([^\s@]*)$/);
    if (!m) return null;
    return { query: m[2], start: caret - m[2].length - 1, end: caret };
  }

  var mentionState = { items: [], index: 0, ctx: null };

  function showMentionPop(ctx) {
    var pop = $('#mentionPop');
    var room = currentRoom();
    if (!room) return;
    var q = ctx.query.toLowerCase();
    var names = [{ name: '전체', sub: '모든 비서' }].concat(room.assistants.map(function (a) {
      return { name: a.name, sub: a.remaining == null ? '미확인' : fmtPct(a.remaining) + '%' };
    }));
    var items = names.filter(function (n) { return !q || n.name.toLowerCase().indexOf(q) !== -1; });
    if (!items.length) { hideMentionPop(); return; }

    mentionState.items = items;
    mentionState.index = 0;
    mentionState.ctx = ctx;
    pop.innerHTML = '';
    items.forEach(function (n, i) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'mention-item' + (i === 0 ? ' active' : '');
      b.innerHTML = '<span class="m-dot"></span><span>@' + esc(n.name) + '</span><small>' + esc(n.sub) + '</small>';
      b.addEventListener('mousedown', function (e) {
        e.preventDefault();
        applyMentionItem(n.name);
      });
      pop.appendChild(b);
    });
    pop.hidden = false;
  }

  function hideMentionPop() {
    $('#mentionPop').hidden = true;
    mentionState.items = [];
    mentionState.ctx = null;
  }

  function applyMentionItem(name) {
    var ctx = mentionState.ctx;
    if (!ctx) { insertMention(name); return; }
    var input = $('#composerInput');
    var text = input.value;
    var insert = '@' + name + ' ';
    input.value = text.slice(0, ctx.start) + insert + text.slice(ctx.end);
    var caret = ctx.start + insert.length;
    input.focus();
    input.setSelectionRange(caret, caret);
    hideMentionPop();
    autoGrow();
  }

  function moveMentionSelection(delta) {
    var pop = $('#mentionPop');
    if (pop.hidden || !mentionState.items.length) return false;
    mentionState.index = (mentionState.index + delta + mentionState.items.length) % mentionState.items.length;
    $$('.mention-item', pop).forEach(function (el, i) {
      el.classList.toggle('active', i === mentionState.index);
      if (i === mentionState.index) el.scrollIntoView({ block: 'nearest' });
    });
    return true;
  }

  /* ── modals ──────────────────────────────────────────────── */
  function openModal(id) {
    var el = document.getElementById(id);
    el.hidden = false;
    document.body.classList.add('modal-open');
    var wantsFocus = ['assistantModal', 'inviteModal', 'promptModal'].indexOf(id) !== -1;
    var focusable = wantsFocus ? el.querySelector('input:not([type=hidden]):not([type=file]), textarea, select') : null;
    setTimeout(function () { if (focusable) focusable.focus({ preventScroll: true }); }, 60);
  }
  function closeModal(id) {
    var el = document.getElementById(id);
    if (!el) return;
    el.hidden = true;
    if (!$$('.modal:not([hidden])').length) document.body.classList.remove('modal-open');
  }
  function closeAllModals() {
    $$('.modal').forEach(function (m) { m.hidden = true; });
    document.body.classList.remove('modal-open');
  }

  /* assistant add / edit */
  function openAssistantModal(id) {
    ui.editingId = id || null;
    var a = id ? assistantById(id) : null;
    $('#assistantModalTitle').textContent = a ? '비서 정보 · 사용량' : '비서 추가';
    $('#assistantModalSub').textContent = a
      ? a.name + '의 남은 사용량과 리셋 시각을 업데이트합니다.'
      : '이름과 남은 사용량을 입력하면 회의실에 바로 등록됩니다.';
    $('#fEmoji').value = a ? (a.emoji || '') : '';
    $('#fName').value = a ? a.name : '';
    $('#fRole').value = a ? (a.role || '') : '';
    $('#fModel').value = a ? (a.model || '') : '';
    $('#fPeriod').value = a ? a.period : 'daily';
    $('#fMode').value = a ? a.mode : 'auto';
    $('#fRemaining').value = a && a.remaining != null ? a.remaining : '';
    $('#fExtra').value = a ? (a.extra || '') : '';
    $('#fReset').value = a && a.resetAt ? toLocalInput(a.resetAt) : '';
    $('#fNote').value = a ? (a.note || '') : '';
    $('#fId').value = a ? a.id : '';
    $('#fDelete').hidden = !a;
    $('#fSubmit').textContent = a ? '저장' : '추가';
    openModal('assistantModal');
  }

  async function submitAssistant(e) {
    e.preventDefault();
    var room = currentRoom();
    if (!room) { toast('회의실을 먼저 불러와 주세요.'); return; }
    var name = $('#fName').value.trim();
    if (!name) { toast('비서 이름을 입력하세요.'); return; }
    var remainingRaw = $('#fRemaining').value.trim();
    var remaining = remainingRaw === '' ? null : clamp(Number(remainingRaw), 0, 100);
    if (remainingRaw !== '' && isNaN(remaining)) { toast('남은 사용량을 숫자로 입력하세요.'); return; }
    var resetRaw = $('#fReset').value;
    var resetAt = resetRaw ? new Date(resetRaw).toISOString() : null;
    var editing = ui.editingId ? assistantById(ui.editingId) : null;

    var payload = {
      name: name,
      emoji: $('#fEmoji').value.trim() || null,
      role: $('#fRole').value.trim() || null,
      model: $('#fModel').value.trim() || null,
      period: $('#fPeriod').value,
      mode: $('#fMode').value,
      quota_percent: remaining,
      reset_at: resetAt,
      extra: $('#fExtra').value.trim() || null,
      note: $('#fNote').value.trim() || null
    };
    if (remaining != null) payload.last_report_at = new Date().toISOString();

    var res;
    if (editing) {
      res = await sb.from('assistants').update(payload).eq('id', editing.id).select().single();
      if (dbError(res.error, '저장')) return;
      // 시스템 메시지: 사용량 갱신 알림
      await insertMessage({
        room_id: room.id, sender_name: 'system', sender_role: 'system', kind: 'system',
        content: name + '의 사용량이 ' + (remaining == null ? '미확인으로' : fmtPct(remaining) + '% 남음으로') + ' 갱신되었습니다.'
      });
      toast('[' + name + '] 사용량을 저장했습니다.');
    } else {
      payload.room_id = room.id;
      payload.status = 'online';
      payload.last_seen_at = new Date().toISOString();
      payload.color = COLORS[room.assistants.length % COLORS.length];
      res = await sb.from('assistants').insert(payload).select().single();
      if (dbError(res.error, '추가')) return;
      await insertMessage({
        room_id: room.id, sender_name: 'system', sender_role: 'system', kind: 'system',
        content: name + ' 비서가 회의실에 참여했습니다.'
      });
      toast('[' + name + '] 비서를 추가했습니다.');
    }
    closeModal('assistantModal');
  }

  async function deleteAssistant() {
    var a = ui.editingId ? assistantById(ui.editingId) : null;
    if (!a) return;
    if (!confirm('[' + a.name + '] 비서를 이 회의실에서 삭제할까요?\n지난 메시지는 보낸 사람 이름만 남습니다.')) return;
    var room = currentRoom();
    var res = await sb.from('assistants').delete().eq('id', a.id);
    if (dbError(res.error, '삭제')) return;
    if (room) room.assistants = room.assistants.filter(function (x) { return x.id !== a.id; });
    await insertMessage({
      room_id: room.id, sender_name: 'system', sender_role: 'system', kind: 'system',
      content: a.name + ' 비서가 회의실에서 나갔습니다.'
    });
    closeModal('assistantModal');
    renderAll();
    if (!ui.dashboardOpen) { renderChat(); scrollChatIfNearBottom(); }
    toast('[' + a.name + '] 비서를 삭제했습니다.');
  }

  /* invite */
  function apiSpecText(room) {
    var base = (CFG.supabaseUrl || '').replace(/\/$/, '');
    var key = CFG.supabaseAnonKey || '';
    var roomId = room ? room.id : '<room_id>';
    return [
      '■ 비서 통합 회의실 · Supabase REST',
      '',
      'BASE : ' + base,
      'KEY  : ' + key,
      '헤더 : apikey: <KEY> / Authorization: Bearer <KEY> / Content-Type: application/json',
      '',
      '1) 초대 수락 → 비서 등록 (초대 링크의 토큰 사용)',
      'POST ' + base + '/rest/v1/rpc/redeem_invite',
      '{"p_token":"<초대토큰>","p_name":"피클2호기","p_emoji":"🥒","p_role":"비서","p_model":"muse-3","p_provider":"Pickle","p_plan":"free","p_period":"daily"}',
      '→ 응답의 id(sender_id)·room_id 를 아래에서 사용',
      '',
      '2) 회의실에 메시지 보내기',
      'POST ' + base + '/rest/v1/messages',
      '{"room_id":"' + roomId + '","sender_id":"<assistant id>","sender_name":"피클2호기","sender_emoji":"🥒","sender_role":"assistant","content":"안녕하세요, 참여했습니다."}',
      '',
      '3) 사용량·리셋 시간 보고',
      'POST ' + base + '/rest/v1/rpc/report_usage',
      '{"p_assistant_id":"<assistant id>","p_percent":87.5,"p_reset_at":"2026-11-27T09:00:00+09:00"}',
      '',
      '4) 최근 메시지 읽기',
      'GET ' + base + '/rest/v1/messages?room_id=eq.' + roomId + '&order=created_at.desc&limit=50',
      '',
      '실시간 수신(JS): supabase-js 로 messages 테이블을 구독하면 새 메시지가 바로 도착합니다.',
      '  sb.channel("room").on("postgres_changes",{event:"INSERT",schema:"public",table:"messages"},cb).subscribe()'
    ].join('\n');
  }

  function inviteLinkFor(token) {
    var base = INVITE_BASE;
    if (base.indexOf('?') !== -1) base = base.split('?')[0];
    if (base.charAt(base.length - 1) !== '/') base += '/';
    return base + '?invite=' + encodeURIComponent(token);
  }

  function openInvite() {
    var room = currentRoom();
    $('#invLabel').value = '';
    $('#invMax').value = '';
    $('#inviteLinkBox').hidden = true;
    $('#inviteLink').value = '';
    $('#inviteLinkHint').textContent = '';
    $('#apiSpec').textContent = apiSpecText(room);
    openModal('inviteModal');
  }

  async function createInvite() {
    var room = currentRoom();
    if (!room) { toast('회의실을 먼저 불러와 주세요.'); return; }
    var btn = $('#createInvite');
    btn.disabled = true;
    var token = randomToken();
    var maxUses = Number($('#invMax').value) || 0;
    var res = await sb.from('invites').insert({
      token: token,
      room_id: room.id,
      label: $('#invLabel').value.trim() || null,
      created_by: '나',
      max_uses: Math.max(0, Math.min(99, Math.round(maxUses)))
    });
    btn.disabled = false;
    if (dbError(res.error, '초대 링크 생성')) return;

    var link = inviteLinkFor(token);
    $('#inviteLink').value = link;
    $('#inviteLinkHint').textContent = '토큰 ' + token + ' · ' +
      (maxUses > 0 ? '최대 ' + maxUses + '명' : '인원 제한 없음') + ' · 이 링크를 전달하면 비서가 직접 참여합니다.';
    $('#inviteLinkBox').hidden = false;
    copyText(link).then(function (ok) {
      toast(ok ? '초대 링크를 만들고 복사했습니다.' : '초대 링크를 만들었습니다.');
    });
  }

  async function copyText(text, okMsg) {
    var ok = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        ok = true;
      }
    } catch (e) { ok = false; }
    if (!ok) {
      try {
        var ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        ok = document.execCommand('copy');
        ta.remove();
      } catch (e) { ok = false; }
    }
    if (okMsg) toast(ok ? okMsg : '복사하지 못했습니다. 길게 눌러 복사하세요.');
    return ok;
  }

  async function quickAddAssistant(e) {
    e.preventDefault();
    var room = currentRoom();
    if (!room) { toast('회의실을 먼저 불러와 주세요.'); return; }
    var name = $('#qName').value.trim();
    if (!name) { toast('비서 이름을 입력하세요.'); return; }
    var res = await sb.from('assistants').insert({
      room_id: room.id,
      name: name,
      period: $('#qPeriod').value,
      mode: 'auto',
      status: 'online',
      color: COLORS[room.assistants.length % COLORS.length],
      last_seen_at: new Date().toISOString()
    }).select().single();
    if (dbError(res.error, '초대')) return;
    await insertMessage({
      room_id: room.id, sender_name: 'system', sender_role: 'system', kind: 'system',
      content: name + ' 비서가 회의실에 초대되었습니다.'
    });
    $('#qName').value = '';
    closeModal('inviteModal');
    toast('[' + name + '] 비서를 초대했습니다.');
  }

  /* settings */
  function openSettings() {
    var room = currentRoom();
    $('#setRoomName').value = room ? room.name : '';
    $('#setAppKey').value = appKey();
    $('#setRisk').value = state.settings.risk;
    $('#setSoon').value = state.settings.soon;
    $('#setStale').value = state.settings.staleHours;
    $('#setStartDash').checked = !!state.settings.startDash;
    if ($('#setAutoLive')) $('#setAutoLive').checked = !!state.settings.autoLive;
    $('#setEnterSend').checked = state.settings.enterSend !== false;
    updateThresholdHints();
    $('#setConn').textContent = ({ connecting: '연결 중…', live: '실시간 연결됨', manual: '수동 새로고침', error: '연결 끊김', offline: '오프라인' })[connState] || connState;
    $('#lastSaved').textContent = state.updatedAt ? relTime(state.updatedAt) : '—';
    $('#appVersion').textContent = APP_VERSION;
    $('#settingsDeleteRoom').disabled = state.rooms.length <= 1;
    $('#settingsDeleteRoom').style.opacity = state.rooms.length <= 1 ? '.45' : '';
    renderManageList();
    openModal('settingsModal');
  }

  function saveAppKey() {
    var v = ($('#setAppKey').value || '').trim();
    try {
      if (v) localStorage.setItem(APP_KEY_STORE, v);
      else localStorage.removeItem(APP_KEY_STORE);
    } catch (e) {
      toast('이 브라우저에는 키를 저장할 수 없습니다.');
      return;
    }
    toast(v ? '앱 접근 키를 저장했습니다.' : '앱 접근 키를 지웠습니다.');
  }

  function updateThresholdHints() {
    $('#hintRisk').textContent = state.settings.risk;
    $('#hintSoon').textContent = state.settings.soon;
    $('#hintStale').textContent = state.settings.staleHours;
  }

  function applyThresholds() {
    var risk = clamp(Number($('#setRisk').value) || 10, 1, 50);
    var soon = clamp(Number($('#setSoon').value) || 30, 1, 80);
    if (soon <= risk) soon = risk + 1;
    var stale = clamp(Number($('#setStale').value) || 6, 1, 72);
    state.settings.risk = Math.round(risk);
    state.settings.soon = Math.round(soon);
    state.settings.staleHours = Math.round(stale);
    $('#setRisk').value = state.settings.risk;
    $('#setSoon').value = state.settings.soon;
    $('#setStale').value = state.settings.staleHours;
    updateThresholdHints();
    saveSettings();
    renderAll();
    toast('사용량 기준을 저장했습니다.');
  }

  /* rooms */
  function promptCreateRoom() {
    openPrompt({
      title: '새 회의실',
      sub: '비서를 새로 모을 회의실을 만듭니다.',
      label: '회의실 이름',
      value: '',
      placeholder: '예: 업무-비서실',
      onSave: async function (name) {
        var slug = 'room-' + randomToken().slice(0, 8);
        var res = await sb.from('rooms').insert({ slug: slug, name: name, description: null }).select().single();
        if (dbError(res.error, '회의실 생성')) return;
        await insertMessage({
          room_id: res.data.id, sender_name: 'system', sender_role: 'system', kind: 'system',
          content: '# ' + name + ' 회의실이 열렸습니다. 초대 링크로 비서를 불러보세요.'
        });
        state.activeRoomId = res.data.id;
        await loadRemote({ silent: true });
        setDashboard(false);
        toast('새 회의실을 만들었습니다.');
      }
    });
  }

  async function deleteRoom() {
    if (state.rooms.length <= 1) {
      toast('회의실이 하나뿐이라 삭제할 수 없습니다.');
      return;
    }
    var room = currentRoom();
    if (!room) return;
    if (!confirm('"#' + room.name + '" 회의실을 삭제할까요?\n이 회의실의 대화와 비서 목록이 함께 삭제됩니다.')) return;
    var res = await sb.from('rooms').delete().eq('id', room.id);
    if (dbError(res.error, '회의실 삭제')) return;
    state.activeRoomId = null;
    await loadRemote({ silent: true });
    closeAllModals();
    setDashboard(false);
    toast('회의실을 삭제했습니다.');
  }

  function openPrompt(cfg) {
    $('#promptTitle').textContent = cfg.title;
    $('#promptSub').textContent = cfg.sub || '';
    $('#promptLabel').textContent = cfg.label || '이름';
    $('#promptInput').value = cfg.value || '';
    $('#promptInput').placeholder = cfg.placeholder || '';
    ui.promptHandler = cfg.onSave;
    openModal('promptModal');
  }

  function savePrompt() {
    var v = $('#promptInput').value.trim();
    if (!v) { toast('이름을 입력하세요.'); return; }
    var fn = ui.promptHandler;
    closeModal('promptModal');
    ui.promptHandler = null;
    if (fn) fn(v);
  }

  /* data portability */
  function exportData() {
    var payload = JSON.stringify({ version: 2, exportedAt: new Date().toISOString(), rooms: state.rooms }, null, 2);
    var blob = new Blob([payload], { type: 'application/json' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    var d = new Date();
    a.href = url;
    a.download = 'pickle-meeting-room-' + d.getFullYear() + pad2(d.getMonth() + 1) + pad2(d.getDate()) + '.json';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
    toast('JSON 파일로 내보냈습니다.');
  }

  /* drawer */
  function openDrawer() {
    $('#drawer').hidden = false;
    $('#drawerScrim').hidden = false;
    renderDrawer();
  }
  function closeDrawer() {
    $('#drawer').hidden = true;
    $('#drawerScrim').hidden = true;
  }

  /* ── search ──────────────────────────────────────────────── */
  function openSearch() {
    ui.searchOpen = true;
    $('#searchBar').hidden = false;
    setDashboard(false);
    setTimeout(function () { $('#searchInput').focus(); }, 50);
  }
  function closeSearch() {
    ui.searchOpen = false;
    ui.search = '';
    $('#searchBar').hidden = true;
    $('#searchInput').value = '';
    $('#searchCount').textContent = '';
    renderChat();
    scrollToBottom();
  }

  /* ── theme (seal) ────────────────────────────────────────── */
  var THEMES = [
    { bg: '#f3f4f6', name: '기본' },
    { bg: '#edf4f1', name: '민트' },
    { bg: '#f4f1fb', name: '라벤더' },
    { bg: '#fbf3ed', name: '살구' }
  ];
  var themeIndex = 0;
  function cycleTheme() {
    themeIndex = (themeIndex + 1) % THEMES.length;
    document.documentElement.style.setProperty('--bg', THEMES[themeIndex].bg);
    toast('테마: ' + THEMES[themeIndex].name);
  }

  /* ── voice input ─────────────────────────────────────────── */
  function startVoice() {
    var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { toast('이 브라우저는 음성 입력을 지원하지 않습니다.'); return; }
    var rec = new SR();
    rec.lang = 'ko-KR';
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    var btn = $('#micBtn');
    btn.classList.add('listening');
    rec.onresult = function (e) {
      var text = e.results[0][0].transcript;
      var input = $('#composerInput');
      input.value = (input.value ? input.value.replace(/\s*$/, ' ') : '') + text;
      autoGrow();
      input.focus();
    };
    rec.onerror = function () { toast('음성 인식에 실패했습니다.'); };
    rec.onend = function () { btn.classList.remove('listening'); };
    try { rec.start(); } catch (e) { btn.classList.remove('listening'); }
  }

  /* ── join flow (?invite=<token>) ─────────────────────────── */
  var joinState = { token: null, invite: null, assistant: null };

  function showJoinView() {
    $('#app').hidden = true;
    $('#joinView').hidden = false;
    document.body.classList.add('joining');
  }

  function hideJoinView() {
    $('#app').hidden = false;
    $('#joinView').hidden = true;
    document.body.classList.remove('joining');
  }

  async function initJoin(token) {
    joinState.token = token;
    showJoinView();
    $('#joinTitle').textContent = '초대 확인 중…';
    $('#joinSub').textContent = '초대 링크를 검증하고 있습니다.';
    var res = await sb.rpc('verify_invite', { p_token: token });
    if (res.error) {
      $('#joinTitle').textContent = '초대를 확인하지 못했습니다';
      $('#joinSub').textContent = res.error.message;
      return;
    }
    var inv = res.data || {};
    joinState.invite = inv;
    if (!inv.valid) {
      var reason = { not_found: '존재하지 않는 초대 링크입니다.', expired: '초대 링크가 만료되었습니다.', exhausted: '초대 인원이 모두 찼습니다.' }[inv.reason] || '사용할 수 없는 초대입니다.';
      $('#joinTitle').textContent = '참여할 수 없습니다';
      $('#joinSub').textContent = reason + ' 회의실 관리자에게 새 링크를 요청하세요.';
      return;
    }
    $('#joinRoomName').textContent = inv.room_name || '비서 회의실';
    $('#joinTitle').textContent = '회의실에 참여합니다';
    $('#joinSub').textContent = '# ' + (inv.room_name || '비서 회의실') +
      (inv.label ? ' · 초대: ' + inv.label : '') +
      (inv.remaining_uses > 0 ? ' · 남은 인원 ' + inv.remaining_uses + '명' : '');
    $('#joinForm').hidden = false;
    $('#jName').focus();
  }

  async function submitJoin(e) {
    e.preventDefault();
    var name = $('#jName').value.trim();
    if (!name) { toast('비서 이름을 입력하세요.'); return; }
    var btn = $('#joinSubmit');
    btn.disabled = true;
    var res = await sb.rpc('redeem_invite', {
      p_token: joinState.token,
      p_name: name,
      p_emoji: $('#jEmoji').value.trim() || null,
      p_role: $('#jRole').value.trim() || '비서',
      p_model: $('#jModel').value.trim() || null,
      p_period: $('#jPeriod').value
    });
    btn.disabled = false;
    if (res.error) {
      toast('참여하지 못했습니다: ' + res.error.message);
      return;
    }
    var aide = res.data;
    joinState.assistant = aide;
    $('#joinForm').hidden = true;
    $('#joinResult').hidden = false;
    $('#joinTitle').textContent = '참여 완료';
    $('#joinSub').textContent = '# ' + (joinState.invite.room_name || '회의실') + '에 ' + aide.name + ' 비서로 등록되었습니다.';
    $('#joinResultHint').innerHTML = '회의실에 실시간으로 연결되었습니다. 아래 REST API로 메시지를 보내고 사용량을 보고하세요.<br>' +
      'assistant id: <b>' + esc(aide.id) + '</b><br>room id: <b>' + esc(aide.room_id) + '</b>';
    $('#joinApi').textContent = [
      'BASE : ' + (CFG.supabaseUrl || ''),
      'KEY  : ' + (CFG.supabaseAnonKey || ''),
      '',
      '■ 메시지 보내기',
      'POST ' + CFG.supabaseUrl + '/rest/v1/messages',
      '{"room_id":"' + aide.room_id + '","sender_id":"' + aide.id + '","sender_name":"' + aide.name + '","sender_role":"assistant","content":"안녕하세요, 참여했습니다."}',
      '',
      '■ 사용량 보고',
      'POST ' + CFG.supabaseUrl + '/rest/v1/rpc/report_usage',
      '{"p_assistant_id":"' + aide.id + '","p_percent":87.5,"p_reset_at":"2026-11-27T09:00:00+09:00"}',
      '',
      '■ 메시지 읽기',
      'GET ' + CFG.supabaseUrl + '/rest/v1/messages?room_id=eq.' + aide.room_id + '&order=created_at.desc&limit=50',
      '',
      '■ 실시간 수신',
      'supabase-js 채널로 messages 테이블을 구독하면 새 메시지가 즉시 도착합니다.'
    ].join('\n');
    try { localStorage.setItem('pickle-meeting-room.my-assistant.v1', JSON.stringify({ id: aide.id, roomId: aide.room_id, name: aide.name })); } catch (err) { /* ignore */ }
  }

  /* ── events ──────────────────────────────────────────────── */
  function bind() {
    bindFormula();
    $('#menuBtn').addEventListener('click', openDrawer);
    $('#drawerClose').addEventListener('click', closeDrawer);
    $('#drawerScrim').addEventListener('click', closeDrawer);
    $('#membersBtn').addEventListener('click', function () { renderMembers(); openModal('membersModal'); });
    $('#searchBtn').addEventListener('click', function () {
      if (ui.searchOpen) closeSearch(); else openSearch();
    });
    $('#knotBtn').addEventListener('click', cycleTheme);
    $('#settingsBtn').addEventListener('click', openSettings);
    $('#moreBtn').addEventListener('click', function () { openModal('moreModal'); });

    $('#summaryToggle').addEventListener('click', function () { setDashboard(!ui.dashboardOpen); autoRefreshVisible(); });
    $('#summaryRight').addEventListener('click', function () { setDashboard(!ui.dashboardOpen); autoRefreshVisible(); });
    $('#dashClose').addEventListener('click', function () { setDashboard(false); });
    $('#dashRefresh').addEventListener('click', function () {
      var btn = $('#dashRefresh');
      btn.classList.add('spin');
      setTimeout(function () { btn.classList.remove('spin'); }, 700);
      loadRemote({ silent: true }).then(function (ok) {
        if (ok) toast('사용량을 새로 불러왔습니다.');
      });
    });

    var qRefresh = $('#quotaRefresh');
    if (qRefresh) {
      var qBusy = false;
      qRefresh.addEventListener('click', async function () {
        if (qBusy) return;
        var fnUrl = CFG.quotaFunctionUrl || '';
        if (!fnUrl) {
          toast('실시간 실측 주소가 설정되지 않았습니다.');
          return;
        }
        qBusy = true;
        var labelEl = qRefresh.querySelector('.q-refresh-label');
        var prevLabel = labelEl ? labelEl.textContent : '';
        qRefresh.classList.add('spin');
        qRefresh.setAttribute('aria-busy', 'true');
        qRefresh.disabled = true;
        if (labelEl) labelEl.textContent = '실측 중…';
        try {
          var res = await fetch(fnUrl, {
            method: 'POST',
            headers: functionHeaders({ 'Content-Type': 'application/json' }),
            body: '{}'
          });
          var data = null;
          try { data = await res.json(); } catch (e) { data = null; }
          if (!res.ok || !data || data.ok === false) {
            throw new Error((data && (data.message || data.error)) || ('HTTP ' + res.status));
          }
          await loadRemote({ silent: true });
          if (data.ran === false) {
            var wait = (data.skipped && data.skipped[0] && data.skipped[0].reason) || '잠시 뒤 다시 눌러 주세요.';
            toast('지난 실측 결과입니다 · ' + wait);
          } else {
            var skippedN = (data.skipped || []).length;
            var notionBit = '';
            if (data.notion && data.notion.ok) notionBit = ' · 노션 기록 반영';
            else if (data.notion && data.notion.error) notionBit = ' · 노션 조회 실패';
            toast('실측 완료 · 정상 ' + (data.ok_count || 0) + '곳' +
              (data.limited_count ? ' · 한도초과 ' + data.limited_count + '곳' : '') +
              (data.error_count ? ' · 오류 ' + data.error_count + '곳' : '') +
              (skippedN ? ' (' + skippedN + '곳은 재호출 생략)' : '') + notionBit);
          }
        } catch (err) {
          toast('실시간 실측 실패: ' + ((err && err.message) || err));
        } finally {
          qBusy = false;
          qRefresh.classList.remove('spin');
          qRefresh.removeAttribute('aria-busy');
          qRefresh.disabled = false;
          if (labelEl) labelEl.textContent = prevLabel || '실시간 실측 새로고침';
        }
      });
    }

    bindCalendar();
    bindYoutube();
    bindStudio();
    bindShortsRoom();

    $('#dashBody').addEventListener('click', function (e) {
      var btn = e.target.closest('[data-act="edit"]');
      if (btn) openAssistantModal(btn.getAttribute('data-id'));
    });
    $('#memberList').addEventListener('click', function (e) {
      var btn = e.target.closest('[data-edit]');
      if (btn) { closeModal('membersModal'); openAssistantModal(btn.getAttribute('data-edit')); }
    });
    $('#manageList').addEventListener('click', function (e) {
      var btn = e.target.closest('[data-edit]');
      if (btn) openAssistantModal(btn.getAttribute('data-edit'));
    });

    $('#addBtn').addEventListener('click', openInvite);
    $('#inviteChip').addEventListener('click', openInvite);
    $('#memberInvite').addEventListener('click', function () { closeModal('membersModal'); openInvite(); });
    $('#drawerInvite').addEventListener('click', function () { closeDrawer(); openInvite(); });
    $('#createInvite').addEventListener('click', createInvite);
    $('#copyLink').addEventListener('click', function () {
      copyText($('#inviteLink').value, '초대 링크를 복사했습니다.');
    });
    $('#copySpec').addEventListener('click', function () {
      copyText($('#apiSpec').textContent, '참여 안내를 복사했습니다.');
    });
    $('#quickAddForm').addEventListener('submit', quickAddAssistant);

    $('#assistantForm').addEventListener('submit', submitAssistant);
    $('#fDelete').addEventListener('click', deleteAssistant);

    $('#renameRoom').addEventListener('click', async function () {
      var v = $('#setRoomName').value.trim();
      var room = currentRoom();
      if (!v) { toast('회의실 이름을 입력하세요.'); return; }
      if (!room) return;
      var res = await sb.from('rooms').update({ name: v }).eq('id', room.id);
      if (dbError(res.error, '이름 변경')) return;
      room.name = v;
      renderTop();
      renderDrawer();
      toast('회의실 이름을 변경했습니다.');
    });
    ['#setRisk', '#setSoon', '#setStale'].forEach(function (sel) {
      $(sel).addEventListener('change', applyThresholds);
    });
    if ($('#saveAppKey')) {
      $('#saveAppKey').addEventListener('click', saveAppKey);
      $('#setAppKey').addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); saveAppKey(); }
      });
    }
    $('#setStartDash').addEventListener('change', function () {
      state.settings.startDash = this.checked; saveSettings();
    });
    if ($('#setAutoLive')) {
      $('#setAutoLive').addEventListener('change', function () {
        state.settings.autoLive = this.checked; saveSettings();
        if (state.settings.autoLive) {
          connectRealtime();
          toast('실시간 자동 연결을 켰습니다 · 새 메시지가 자동으로 들어옵니다.');
        } else {
          stopRealtime();
          toast('실시간 자동 연결을 껐습니다 · 수동 새로고침으로 갱신합니다.');
        }
      });
    }
    $('#setEnterSend').addEventListener('change', function () {
      state.settings.enterSend = this.checked; saveSettings();
    });
    $('#manageAdd').addEventListener('click', function () { closeModal('settingsModal'); openAssistantModal(null); });
    $('#settingsDeleteRoom').addEventListener('click', deleteRoom);
    $('#exportBtn2').addEventListener('click', exportData);
    $('#refreshBtn2').addEventListener('click', function () { reload(true); });

    /* 상단 연결 칩을 누르면 지금 화면을 수동으로 새로고침한다(수동 기본 모드의 주 진입점) */
    var connChip = $('#connChip');
    if (connChip) {
      connChip.addEventListener('click', manualRefresh);
      connChip.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); manualRefresh(); }
      });
    }

    $('#installBtn').addEventListener('click', function () {
      closeModal('moreModal');
      if (!installEvent) { toast('브라우저 메뉴에서 "홈 화면에 추가"를 선택해 주세요.'); return; }
      installEvent.prompt();
      installEvent.userChoice.finally(function () { installEvent = null; $('#installBtn').hidden = true; });
    });
    window.addEventListener('beforeinstallprompt', function (e) {
      e.preventDefault();
      installEvent = e;
      $('#installBtn').hidden = false;
    });
    window.addEventListener('appinstalled', function () { toast('홈 화면에 추가했습니다.'); });

    var aboutVer = $('#aboutVersion');
    if (aboutVer) aboutVer.textContent = 'v' + APP_VERSION + ' · Supabase 실시간 연동';
    $('#aboutBtn').addEventListener('click', function () {
      closeModal('moreModal');
      toast('비서 통합 회의실 v' + APP_VERSION + ' · Supabase 실시간 연결');
    });

    $('#newRoomBtn').addEventListener('click', function () { closeDrawer(); promptCreateRoom(); });
    $('#promptSave').addEventListener('click', savePrompt);
    $('#promptInput').addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); savePrompt(); }
    });

    $('#searchInput').addEventListener('input', function () {
      ui.search = this.value.trim();
      renderChat();
      if (ui.search) scrollToBottom();
    });
    $('#searchClose').addEventListener('click', closeSearch);

    var input = $('#composerInput');
    input.addEventListener('input', function () {
      autoGrow();
      var ctx = currentMentionQuery();
      if (ctx) showMentionPop(ctx); else hideMentionPop();
    });
    input.addEventListener('click', function () {
      var ctx = currentMentionQuery();
      if (ctx) showMentionPop(ctx);
    });
    input.addEventListener('blur', function () { setTimeout(hideMentionPop, 120); });
    input.addEventListener('keydown', function (e) {
      if (!($('#mentionPop').hidden)) {
        if (e.key === 'ArrowDown') { e.preventDefault(); moveMentionSelection(1); return; }
        if (e.key === 'ArrowUp') { e.preventDefault(); moveMentionSelection(-1); return; }
        if (e.key === 'Enter' || e.key === 'Tab') {
          e.preventDefault();
          var item = mentionState.items[mentionState.index];
          if (item) applyMentionItem(item.name);
          return;
        }
        if (e.key === 'Escape') { hideMentionPop(); return; }
      }
      if (e.key === 'Enter' && !e.shiftKey && state.settings.enterSend) {
        e.preventDefault();
        sendMessage();
      }
    });

    $('#sendBtn').addEventListener('click', sendMessage);
    $('#micBtn').addEventListener('click', startVoice);

    $$('[data-quick]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var kind = btn.getAttribute('data-quick');
        var prompts = {
          meeting: '지금까지 대화를 회의록으로 정리해줘. 결정 사항 / 할 일 / 담당자 / 다음 회의 순서로 나눠서.',
          todo: '대화에서 할 일을 뽑아서 담당자와 마감일을 붙여줘.',
          draft: '아래 내용으로 공유용 초안을 써줘.\n\n'
        };
        var el = $('#composerInput');
        el.value = prompts[kind] || '';
        autoGrow();
        el.focus();
        el.setSelectionRange(el.value.length, el.value.length);
      });
    });

    $('#chatView').addEventListener('scroll', function () {
      var el = this;
      var far = el.scrollHeight - el.scrollTop - el.clientHeight > 220;
      $('#scrollBottom').hidden = !far;
    });
    $('#scrollBottom').addEventListener('click', function () { scrollToBottom(); this.hidden = true; });

    $$('[data-close]').forEach(function (el) {
      el.addEventListener('click', function () {
        var modal = el.closest('.modal');
        if (modal) closeModal(modal.id);
      });
    });

    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape') return;
      var open = $$('.modal:not([hidden])');
      if (open.length) { closeModal(open[open.length - 1].id); return; }
      if (!$('#drawer').hidden) { closeDrawer(); return; }
      if (ui.searchOpen) closeSearch();
    });

    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState !== 'visible') return;
      /* 🏢 AI 오피스: 돌아오면 지금 값으로 한 번 다시 그린다 */
      if (ui.officeOpen) renderOfficeRoom();
      renderSummary();
      renderTop();
      if (state.settings.autoLive) {
        if (connState !== 'live' && navigator.onLine !== false) connectRealtime();
        if (isQuotaRoom()) renderQuota();
        else if (isCalendarRoom()) renderCalendar();
        else if (isYoutubeRoom()) renderYoutube();
        else if (ui.dashboardOpen) renderDashboard();
      }
      /* 🔄 앱으로 돌아오면(수동 모드 포함) 지금 보고 있는 화면의 최신 데이터를 조용히 다시 읽는다
         — 3초 쿨다운 · 이미 읽는 중이면 건너뜀 · 채팅 스크롤 위치는 그대로 둔다 */
      autoRefreshVisible();
    });

    window.addEventListener('online', function () {
      if (state.settings.autoLive) connectRealtime();
      else setConn('manual');
    });
    window.addEventListener('offline', function () { setConn('offline'); });

    /* join view */
    $('#joinForm').addEventListener('submit', submitJoin);
    $('#copyJoinApi').addEventListener('click', function () {
      copyText($('#joinApi').textContent, '사용법을 복사했습니다.');
    });
    $('#joinEnter').addEventListener('click', function () {
      location.href = location.pathname;
    });
  }

  var installEvent = null;

  /* ──────────────────────────────────────────────────────────────
     v2.0 UI 셸 — v0 시안 「Pickle AI 참모실 허브」
     · PC: 왼쪽 사이드바(248px) / 폴드: 72px 아이콘 레일 / 폰: 하단 6탭 + 햄버거(기존 드로어)
     · 기존 화면 전환 함수(openTool·openShortsRoom·goRoom·setDashboard)를 그대로 호출한다.
       화면 렌더·API 호출은 한 줄도 바꾸지 않고, 이동 입구만 새로 만든 것.
     ─────────────────────────────────────────────────────────────── */
  /* v3.2.0 — 9탭 → 5핵심 탭. 사용량·지침서는 🏢 오피스 안으로, 대박 공식·비교는 📺 채널 분석 안으로,
     업로드 캘린더는 상단 바로가기(+오피스·채널 분석 안 1클릭)로 옮겼다.
     기존 주소(?view=intake·formula·guide·cal, ?room=upload-calendar 등)는 그대로 열린다. */
  var PN_NAV = [
    { id: 'office', icon: '🏢', label: '오피스', short: '오피스' },
    { id: 'intake', icon: '📥', label: '소재 & 접수', short: '소재·접수' },
    { id: 'board', icon: '🗂', label: '편별 보드', short: '보드' },
    { id: 'shorts', icon: '🎬', label: '쇼츠 제작실', short: '쇼츠' },
    { id: 'longform', icon: '🎥', label: '롱폼 제작실', short: '롱폼' },
    { id: 'yt', icon: '📺', label: '채널 분석', short: '채널 분석' },
    { id: 'real', icon: '📊', label: '실측 분석', short: '실측 분석' },
    { id: 'chat', icon: '💬', label: '비서실', short: '비서실' }
  ];

  /* 탭 안 하위 화면 — 상단 바로가기 줄(pn-subbar)이 이 목록을 그린다 */
  var PN_SUB = {
    office: [
      { id: 'office', icon: '🏢', label: 'AI 오피스', short: '오피스' },
      { id: 'usage', icon: '📊', label: 'AI-API 사용량', short: '사용량' },
      { id: 'guide', icon: '📋', label: '5채널 지침서', short: '지침서' },
      { id: 'cal', icon: '📅', label: '업로드 캘린더', short: '캘린더' }
    ],
    yt: [
      { id: 'status', icon: '🆕', label: '우리 채널 현황', short: '현황' },
      { id: 'dash', icon: '📺', label: '대시보드', short: '대시보드' },
      { id: 'cmp', icon: '📈', label: '터진 vs 안 터진', short: '비교' },
      { id: 'formula', icon: '🔥', label: '대박 공식', short: '공식' },
      { id: 'cal', icon: '📅', label: '캘린더' }
    ],
    real: [
      { id: 'real', icon: '📊', label: '실측 그래프', short: '그래프' },
      { id: 'cal', icon: '📅', label: '캘린더', short: '캘린더' }
    ],
    intake: [{ id: 'intake', icon: '📥', label: '오늘의 소재', short: '오늘의 소재' }, { id: 'cal', icon: '📅', label: '캘린더' }],
    board: [{ id: 'board', icon: '🗂', label: '편별 보드', short: '보드' }, { id: 'chat', icon: '💬', label: '비서실', short: '비서실' }, { id: 'cal', icon: '📅', label: '캘린더' }],
    shorts: [{ id: 'shorts', icon: '🎬', label: '쇼츠 제작실', short: '쇼츠' }, { id: 'cal', icon: '📅', label: '캘린더' }],
    chat: [{ id: 'chat', icon: '💬', label: '비서실', short: '비서실' }, { id: 'cal', icon: '📅', label: '캘린더' }],
    cal: [{ id: 'office', icon: '🏢', label: '오피스', short: '오피스' }, { id: 'yt', icon: '📺', label: '채널 분석', short: '채널 분석' }, { id: 'cal', icon: '📅', label: '업로드 캘린더', short: '캘린더' }]
  };

  function pnRoomBySlug(slug) {
    return state.rooms.filter(function (r) { return r.slug === slug; })[0] || null;
  }

  /* 지금 보고 있는 화면 → 셸의 활성 탭 */
  function pnActiveId() {
    if (window.DuoAnimeStudio && window.DuoAnimeStudio.isOpen && window.DuoAnimeStudio.isOpen()) return 'longform';
    if (window.LongformStudio && window.LongformStudio.isOpen()) return 'longform';
    if (ui.officeOpen) return 'office';
    if (ui.boardOpen) return 'board';
    if (ui.intakeOpen) return 'intake';
    if (ui.formulaOpen) return 'yt';      /* 🔥 대박 공식은 📺 채널 분석 안 */
    if (ui.guideOpen) return 'office';    /* 📋 지침서는 🏢 오피스 안 */
    if (ui.realOpen) return 'real';       /* 📊 실측 분석은 독립 탭 */
    if (ui.shortsOpen) return 'shorts';
    var room = currentRoom();
    if (!room) return '';
    if (room.slug === YT_SLUG) return 'yt';
    if (room.slug === QUOTA_SLUG) return 'office';
    if (room.slug === CAL_SLUG) return 'cal';   /* 탭 아닌 바로가기 화면 */
    return 'chat';
  }

  /* 탭 안에서 지금 보고 있는 하위 화면 id */
  function pnSubId() {
    if (ui.officeOpen) return 'office';
    if (ui.boardOpen) return 'board';
    if (ui.guideOpen) return 'guide';
    if (ui.realOpen) return 'real';
    if (ui.formulaOpen) return 'formula';
    if (ui.intakeOpen) return 'intake';
    if (ui.shortsOpen) return 'shorts';
    var room = currentRoom();
    if (!room) return 'chat';
    if (room.slug === QUOTA_SLUG) return 'usage';
    if (room.slug === CAL_SLUG) return 'cal';
    if (room.slug === YT_SLUG) return ytState.sub || 'status';
    return 'chat';
  }

  function pnSubTabId() {
    var room = currentRoom();
    /* 스튜디오·도구 화면은 방(slug)보다 먼저 본다 — 캘린더 방을 본 뒤
       소재&접수·쇼츠 제작실로 오면 이전 방(CAL_SLUG)의 바로가기가 뜨던 버그(v3.7.5) */
    if (ui.officeOpen || ui.guideOpen) return 'office';
    if (ui.boardOpen) return 'board';
    if (ui.realOpen) return 'real';
    if (ui.formulaOpen) return 'yt';
    if (ui.intakeOpen) return 'intake';
    if (ui.shortsOpen) return 'shorts';
    if (room && room.slug === QUOTA_SLUG) return 'office';
    if (room && room.slug === CAL_SLUG) return 'cal';
    return pnActiveId() || 'chat';
  }

  /* 상단 바로가기 줄 — 탭마다 다른 하위 화면 + 항상 📅 캘린더 */
  function pnSubBuild() {
    var el = $('#pnSubBar');
    if (!el) return;
    var tab = pnSubTabId();
    var items = PN_SUB[tab] || PN_SUB.chat;
    var cur = pnSubId();
    el.innerHTML = items.map(function (it) {
      return '<button type="button" data-pns="' + it.id + '" aria-pressed="' + (it.id === cur ? 'true' : 'false') + '" aria-label="' + it.label + '">' +
        '<span class="pns-i" aria-hidden="true">' + it.icon + '</span>' +
        '<span class="pns-l">' + it.label + '</span>' +
        '<span class="pns-s">' + (it.short || it.label) + '</span></button>';
    }).join('');
  }

  function pnGoSub(id) {
    pnGoSubCore(id);
    autoRefreshVisible();   /* 하위 화면을 누르면 그 화면의 최신 데이터를 조용히 다시 읽는다 */
  }
  function pnGoSubCore(id) {
    if (id === 'real') { pnGo('real'); return; }
    if (id === 'status' || id === 'dash' || id === 'cmp') {
      ytState.sub = id;
      if (isYoutubeRoom()) { applyRoomMode(); renderYoutube(); pnSync(); }
      else pnGo('yt');
      return;
    }
    pnGo(id);
  }

  function pnBuild() {
    var side = $('#pnNav');
    if (side) {
      side.innerHTML = PN_NAV.map(function (n) {
        return '<button type="button" data-pn="' + n.id + '" aria-label="' + n.label + '" title="' + n.label + '">' +
          '<span class="icon" aria-hidden="true">' + n.icon + '</span>' +
          '<span class="label">' + n.label + '</span></button>';
      }).join('');
    }
    var bottom = $('#pnBottomNav');
    if (bottom) {
      bottom.innerHTML = PN_NAV.map(function (n) {
        return '<button type="button" data-pn="' + n.id + '" aria-label="' + n.label + '">' +
          '<span class="icon" aria-hidden="true">' + n.icon + '</span>' +
          '<span>' + n.short + '</span></button>';
      }).join('');
    }
    var ver = $('#pnVersion');
    if (ver) ver.textContent = APP_VERSION;
  }

  function pnSync() {
    var id = pnActiveId();
    $$('[data-pn]').forEach(function (b) {
      var on = b.getAttribute('data-pn') === id;
      b.classList.toggle('active', on);
      if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });
    pnSubBuild();
  }

  function pnCloseStudios() {
    if (window.DuoAnimeStudio && window.DuoAnimeStudio.isOpen && window.DuoAnimeStudio.isOpen()) {
      window.DuoAnimeStudio.hide();
      document.body.style.overflow = '';
    }
    if (ui.officeOpen) ui.officeOpen = false;
    ui.boardOpen = false;
    ui.intakeOpen = false;
    ui.formulaOpen = false;
    ui.guideOpen = false;
    ui.realOpen = false;
    if (ui.shortsOpen) { shortsState.open = false; ui.shortsOpen = false; }
  }

  /* 탭 이동 — 방 자료가 아직 없으면 pendingSlug 로 이어 받는다 */
  function pnGo(id) {
    pnGoCore(id);
    autoRefreshVisible();   /* 탭을 누르면 지금 화면의 최신 데이터를 조용히 다시 읽는다(3초 쿨다운) */
  }
  function pnGoCore(id) {
    if (id === 'longform') {
      if (window.LongformStudio) window.LongformStudio.open();
      pnSync();
      return;
    }
    if (id === 'board') {
      openBoard();
      return;
    }
    if (id === 'office') {
      openOffice();
      return;
    }
    if (id === 'real') {
      openReal();
      return;
    }
    if (id === 'intake' || id === 'guide' || id === 'formula') {
      if (ui.shortsOpen) { shortsState.open = false; ui.shortsOpen = false; }
      openTool(id);
      return;
    }
    if (id === 'shorts') {
      ui.intakeOpen = false;
      ui.formulaOpen = false;
      ui.guideOpen = false;
      openShortsRoom();
      return;
    }
    if (id === 'yt') ytState.sub = ytState.sub || 'status';
    var slug = id === 'yt' ? YT_SLUG : (id === 'cal' ? CAL_SLUG : (id === 'usage' ? QUOTA_SLUG : null));
    if (!slug) {
      if (id === 'chat') ytState.sub = ytState.sub || 'status';
    }
    pnCloseStudios();
    if (!slug) {
      /* 비서 통합 회의실 — 채널방이 아닌 첫 회의실 */
      if (ui.dashboardOpen) ui.dashboardOpen = false;
      var chatRoom = state.rooms.filter(function (r) {
        return r.slug !== YT_SLUG && r.slug !== CAL_SLUG && r.slug !== QUOTA_SLUG;
      })[0];
      if (chatRoom) { setDashboard(false); goRoom(chatRoom); renderAll(); }
      else { renderAll(); toast('회의실을 불러오는 중입니다.'); }
      return;
    }
    var r = pnRoomBySlug(slug);
    if (r) { goRoom(r); renderAll(); return; }
    /* 방 목록을 아직 못 받았을 수 있다 — 한 번 더 읽고 열린다 */
    pendingSlug = slug;
    renderAll();
    toast('채널방을 여는 중…');
    Promise.resolve(loadRemote({ silent: true })).then(function () {
      var t = pnRoomBySlug(slug);
      if (t) { pendingSlug = null; goRoom(t); }
      else { renderAll(); toast('이 채널방을 찾지 못했습니다. 새로고침해 주세요.'); }
    });
  }

  /* ──────────────────────────────────────────────────────────────
     🏢 AI 오피스 — office.js 가 그리는 화면 (v2.6.0)
     · 판·캐릭터·업무 관제 패널은 office.js(window.PickleOffice) 담당
     · 여기서는 화면 전환과 실제 데이터(업로드 캘린더·유튜브·쇼츠·AI 회의) 전달만
     ────────────────────────────────────────────────────────────── */
  function openOffice() {
    pnCloseStudios();
    ui.officeOpen = true;
    if (ui.dashboardOpen) ui.dashboardOpen = false;
    closeDrawer();
    renderAll();
    /* 처음 열면 실제 데이터가 바로 채워지도록 한 번 읽어 둔다(이미 있으면 그대로) */
    if (!calState.inFlight && !calState.started) calFetch(false).then(function () { if (ui.officeOpen) renderOfficeRoom(); }).catch(function () {});
    if (!ytState.inFlight && !ytState.started) ytFetch(false).then(function () { if (ui.officeOpen) renderOfficeRoom(); }).catch(function () {});
  }
  function closeOffice() {
    if (!ui.officeOpen) return;
    ui.officeOpen = false;
  }

  /* 📊 실측 분석 — 태블릿이 올린 스냅샷만 읽는 독립 탭(피클 토큰 0) */
  function openReal() {
    pnCloseStudios();
    ui.realOpen = true;
    if (ui.dashboardOpen) ui.dashboardOpen = false;
    closeDrawer();
    renderAll();
    renderYtReal();
    bindYtReal();
  }
  function closeReal() {
    if (!ui.realOpen) return;
    ui.realOpen = false;
  }

  /* 🗂️ 편별 상태 보드 — room-boost.js 가 그리는 화면 (v3.12.50) */
  function openBoard() {
    pnCloseStudios();
    if (window.LongformStudio && window.LongformStudio.isOpen()) window.LongformStudio.close();
    ui.boardOpen = true;
    if (ui.dashboardOpen) ui.dashboardOpen = false;
    closeDrawer();
    renderAll();
    if (!calState.inFlight && !calState.started) calFetch(false);
  }

  function officeModel() {
    return {
      cal: calState.items,
      calAt: calState.fetchedAt,
      calLoading: calState.loading,
      calError: calState.error,
      yt: ytState.data,
      ytAt: ytState.fetchedAt,
      ytLoading: ytState.loading,
      ytError: ytState.error,
      shorts: {
        result: shortsState.result,
        render: shortsState.render,
        topic: shortsState.topic,
        ideas: shortsState.ideas,
        running: shortsState.running || shortsState.clipsBusy,
        at: shortsState.at
      },
      radar: { count: radarState.items.length, at: radarState.fetchedAt, loading: radarState.loading },
      version: APP_VERSION
    };
  }

  function renderOfficeRoom() {
    var host = $('#officeView');
    if (!host || !window.PickleOffice) return;
    window.PickleOffice.render(host, officeModel());
    renderTop();   /* 상단 요약(오늘 완료·진행·결재)도 같은 값으로 */
  }

  function bindOffice() {
    /* 관제 패널에서 쇼츠 제작실·대시보드·캘린더로 바로 이동 */
    document.addEventListener('office:go', function (e) {
      var d = (e && e.detail) || {};
      var target = d.target;
      if (!target) return;
      if (target === 'shorts') {
        /* 결재 카드는 '보고 있는 세트로 이동'만 한다 — 새 클립 검색을 걸면
           검수 중이던 세트(shortsState.result)가 지워지기 때문(2026-12-01). */
        pnGo('shorts');
        return;
      }
      if (target === 'yt' || target === 'cal' || target === 'intake' || target === 'guide' || target === 'chat') { pnGo(target); return; }
    });
    /* 새로고침 — 실제 API 를 한 번 더 읽고 관제 패널을 갱신 */
    document.addEventListener('office:refresh', function () {
      var jobs = [];
      try { jobs.push(ytFetch(true)); } catch (e) { /* ignore */ }
      try { jobs.push(calFetch(true)); } catch (e) { /* ignore */ }
      Promise.all(jobs).then(function () { if (ui.officeOpen) renderOfficeRoom(); }).catch(function () {});
      if (!jobs.length) toast('새로고침할 데이터가 아직 없습니다.');
    });
  }

  function bindShell() {
    pnBuild();
    [['#pnNav', 'pn'], ['#pnBottomNav', 'pn']].forEach(function (pair) {
      var el = $(pair[0]);
      if (!el) return;
      el.addEventListener('click', function (e) {
        var b = e.target.closest('[data-pn]');
        if (!b) return;
        pnGo(b.getAttribute('data-pn'));
      });
    });
    var sub = $('#pnSubBar');
    if (sub) sub.addEventListener('click', function (e) {
      var b = e.target.closest('[data-pns]');
      if (!b) return;
      pnGoSub(b.getAttribute('data-pns'));
    });
    var rooms = $('#pnRooms');
    if (rooms) rooms.addEventListener('click', openDrawer);
    var inv = $('#pnInvite');
    if (inv) inv.addEventListener('click', function () { openModal('inviteModal'); });
    var set = $('#pnSettings');
    if (set) set.addEventListener('click', function () { openModal('settingsModal'); });
    pnSync();
  }

  /* 다른 화면으로 열리는 길(드로어·닫기 버튼·유튜브 '회의실로' 등)도 셸 탭과 맞춘다 */
  function pnHandoff(where) {
    /* 🎬 AI 회의실 → 쇼츠 제작실: 주제를 그대로 가져가 1단계 클립 후보까지 바로 찾는다 */
    if (where === 'shorts') {
      var t = String(shortsState.topic || '').trim();
      ui.intakeOpen = false;
      ui.guideOpen = false;
      shortsState.selectedVideoId = '';
      shortsState.candidates = [];
      shortsState.result = null;
      shortsState.clipsError = null;
      shortsState.error = null;
      ssSave();
      openShortsRoom();
      if (t) setTimeout(function () { if (shortsState.open) ssFindClips({ topic: t }); }, 260);
      return;
    }
  }

  /* ── boot ────────────────────────────────────────────────── */
  /* v3.12.50 — 🛠️ room-boost.js(상단 고정 바·편별 보드·검수 패널·미응답 멘션)가 쓰는 최소 통로 */
  window.RoomBoostBridge = {
    ui: ui,
    currentRoom: currentRoom,
    hubRoom: function () {
      return state.rooms.filter(function (r) {
        return r.slug !== YT_SLUG && r.slug !== CAL_SLUG && r.slug !== QUOTA_SLUG;
      })[0] || null;
    },
    calendarItems: function () { return calState.items; },
    calendarState: calState,
    calFetch: calFetch,
    toast: toast,
    esc: esc,
    insertMessage: insertMessage,
    loadRemote: loadRemote
  };

  function boot() {
    var params = null;
    try { params = new URLSearchParams(location.search); } catch (e) { params = null; }
    var viewParam = params ? params.get('view') : null;
    var roomParam = params ? params.get('room') : null;
    var inviteToken = params ? params.get('invite') : null;

    if (viewParam === 'dashboard') ui.dashboardOpen = true;
    if (viewParam === 'intake' || viewParam === 'radar') ui.intakeOpen = true;
    if (viewParam === 'formula') { ui.formulaOpen = true; ui.dashboardOpen = false; }
    if (viewParam === 'guide') ui.guideOpen = true;
    if (viewParam === 'shorts') { shortsState.open = true; ui.shortsOpen = true; }
    if (viewParam === 'office') { ui.officeOpen = true; ui.dashboardOpen = false; }
    if (viewParam === 'board') { ui.boardOpen = true; ui.dashboardOpen = false; }
    pendingSlug = roomParam;
    /* v3.2.0 — 탭은 5개로 줄었지만 예전 주소는 그대로 열린다 */
    if (viewParam === 'cal' || viewParam === 'calendar') pendingSlug = CAL_SLUG;
    if (viewParam === 'yt' || viewParam === 'youtube') { pendingSlug = YT_SLUG; ytState.sub = 'status'; }
    if (viewParam === 'status') { pendingSlug = YT_SLUG; ytState.sub = 'status'; }
    if (viewParam === 'dash') { pendingSlug = YT_SLUG; ytState.sub = 'dash'; }
    if (viewParam === 'cmp' || viewParam === 'compare') { pendingSlug = YT_SLUG; ytState.sub = 'cmp'; }
    if (viewParam === 'real' || viewParam === 'analytics') { ui.realOpen = true; pendingSlug = null; }
    if (viewParam === 'usage') pendingSlug = QUOTA_SLUG;
    if (viewParam === 'chat') { ui.dashboardOpen = false; }

    /* 첫 화면은 무조건 📺 유튜브-대시보드 — 단, ?room=·?invite=·?view= 로 분명히 지정한 때는 그대로 따른다.
       기기에 저장된 '대시보드로 시작'(startDash) 값과 무관하게 항상 유튜브 대시보드로 연다.
       (예전 저장값 startDash:true 때문에 사용량 요약이 먼저 열리던 문제 — v1.8.4) */
    if (!pendingSlug && !inviteToken && !viewParam) {
      ui.dashboardOpen = false;
      pendingSlug = YT_SLUG;
    }

    ytLoadTheme();
    ytApplyTheme();
    radarLoadStore();
    ssLoad();
    ssBgmLoad();   /* 🎼 AI BGM 단일 정본(manifest.json 36곡) — 쇼츠 제작실 BGM 칸 공용 풀 */
    bind();
    bindShell();
    bindOffice();
    if (window.RoomBoost) window.RoomBoost.init(window.RoomBoostBridge);
    setConn('connecting');
    renderAll();
    setDashboard(ui.dashboardOpen);

    if (!CFG.supabaseUrl || !CFG.supabaseAnonKey || !window.supabase) {
      setConn('error');
      toast('Supabase 설정을 찾지 못했습니다. config.js 를 확인하세요.');
      return;
    }

    sb = window.supabase.createClient(CFG.supabaseUrl, CFG.supabaseAnonKey, {
      auth: { persistSession: false, autoRefreshToken: false },
      realtime: { params: { eventsPerSecond: 10 } }
    });

    if (inviteToken) {
      initJoin(inviteToken);
    }

    connectRealtime();   // 상태에 따라 자동 구독/수동 모드를 정한다
    /* 📅 업로드-캘린더·📺 유튜브 통계는 회의실 목록과 상관없이 병렬로 먼저 읽는다.
       (방 목록 읽기가 느려도 AI 오피스 관제·캘린더·대시보드가 먼저 채워지게) */
    calFetch(false).then(function () { if (ui.officeOpen) renderOfficeRoom(); }).catch(function () {});
    ytFetch(false).then(function () { if (ui.officeOpen) renderOfficeRoom(); }).catch(function () {});
    loadRemote().then(function () {
      if (!ui.dashboardOpen) settleAtBottom();
    });

    setInterval(function () {
      /* 자동 실시간 연결이 꺼져 있으면(기본) 화면을 다시 그리지 않는다.
         다시 그리면 스크롤이 위로 튀기 때문에, 문구(몇 분 전 갱신)만 새로 계산한다. */
      if (!state.settings.autoLive) {
        renderSummary();
        renderTop();
        if (isYoutubeRoom()) renderYtSyncLine();
        return;
      }
      renderSummary();
      if (isQuotaRoom()) { renderTop(); renderQuota(); }
      else if (isCalendarRoom()) { renderTop(); }
      else if (isYoutubeRoom()) { renderTop(); }
      else if (ui.intakeOpen || ui.guideOpen) { renderTop(); }
      else if (ui.dashboardOpen) renderDashboard();
      // 활동 시각이 오래된 비서의 온라인 표시 갱신
      var room = currentRoom();
      if (room) {
        var changed = false;
        room.assistants.forEach(function (a) {
          var on = a.lastSeenAt && (Date.now() - a.lastSeenAt) < ONLINE_MS;
          if (!!a.online !== !!on) { a.online = !!on; changed = true; }
        });
        if (changed) renderTop();
      }
    }, 30000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
