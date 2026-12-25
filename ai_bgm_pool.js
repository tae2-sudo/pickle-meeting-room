/* ──────────────────────────────────────────────────────────────
   ai_bgm_pool.js — 🎼 AI 생성 BGM 단일 정본(SSOT) 공용 헬퍼 · v3.12.53 (2026-12-26)
   · render/bgm/ai_music/manifest.json 하나만 fetch 해서 곡 목록을 만든다.
     (롱폼 ?view=longform · 케이스 404 ?view=case404 · 쇼츠 제작실 ?view=shorts · 회의실 AI BGM 패널 공용)
   · manifest 는 「render/bgm/ai_music/<file>」 경로와 1:1 — 곡이 1개 추가되면 네 화면 전부 자동으로 N+1곡이 된다.
   · Lucky 7 은 id·제목·파일명 어디에 있어도 영구 제외한다.
   · 필터 칩: 전체 · 케이스 404 (7) · 엑스의 고백·쇼츠 (29)
   · 자동 트림(auto-trim) 규격:
       auto_trim: true          영상보다 긴 BGM 은 영상 길이에 맞춰 자동 컷
       loop_if_short: true      영상보다 짧으면 자연스럽게 루프
       fade_in: 0.3s            기본 페이드인
       fade_out: 1.5s           롱폼 기본 페이드아웃 (쇼츠는 0.8s · 영상 길이 비례)
       start_sec: 0 | 추천구간 | 직접입력
   · 공용 미리듣기(단일 <audio> · 화면 이동해도 1개만 재생) · 공용 픽커 모달(회의실 메인 「🎼 AI BGM」).
   ────────────────────────────────────────────────────────────── */
(function (global) {
  'use strict';

  var MANIFEST_PATH = 'render/bgm/ai_music/manifest.json';
  var BGM_DIR = 'render/bgm/ai_music/';
  var CACHE_MS = 5 * 60 * 1000;

  var GROUPS = [
    { key: 'all', icon: '🎼', label: '전체' },
    { key: 'case404', icon: '🕵️', label: '케이스 404' },
    { key: 'xgoback', icon: '🎬', label: '엑스의 고백·쇼츠' }
  ];

  var DEFAULT_TRIM = { auto_trim: true, loop_if_short: true, fade_in: 0.3, fade_out: 1.5 };   /* 롱폼 */
  var SHORTS_TRIM = { auto_trim: true, loop_if_short: true, fade_in: 0.3, fade_out: 0.8 };    /* 쇼츠 */
  var LS_TRIM_PREFIX = 'pickle_ai_bgm_trim_v1:';

  var _tracks = null;        /* 정규화된 전체 곡(36) — Lucky 7 제외 */
  var _fetchedAt = 0;
  var _promise = null;
  var _source = '';          /* manifest | fallback */
  var _error = '';

  /* ── 유틸 ─────────────────────────────────────────────────── */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function fmtDur(sec) {
    var s = Math.max(0, Math.round(Number(sec) || 0));
    return Math.floor(s / 60) + ':' + ('0' + (s % 60)).slice(-2);
  }
  function absUrl(rel) {
    try { return new URL(rel, location.href).href; } catch (e) { return rel; }
  }
  function isLucky7(t) {
    var s = [t && t.id, t && t.title, t && t.file, t && t.label, t && t.name].join(' ');
    return /lucky\s*[-_]?\s*7/i.test(s);
  }
  function groupOf(t) {
    var id = String((t && t.id) || '').toLowerCase();
    var file = String((t && t.file) || '').toLowerCase();
    return (id.indexOf('case404') >= 0 || file.indexOf('case404') === 0) ? 'case404' : 'xgoback';
  }
  function normalize(raw) {
    var file = String((raw && raw.file) || '').trim();
    if (file.indexOf('render/') === 0) file = file.slice(file.lastIndexOf('/') + 1);
    var path = BGM_DIR + file;
    var label = String(raw.label || '');
    var desc = label.replace(/^AI 생성 BGM\s*·\s*/, '');
    var t = {
      id: String(raw.id || ''),
      file: file,
      path: path,
      url: absUrl(path),
      title: String(raw.title || raw.id || ''),
      name: file.replace(/\.mp3$/i, '') || String(raw.id || ''),
      label: label,
      desc: desc || String(raw.title || ''),
      mood: String(raw.mood || ''),
      use: String(raw.use || ''),
      family: String(raw.family || ''),
      slot: String(raw.slot || ''),
      note: String(raw.note || ''),
      createdAt: String(raw.createdAt || ''),
      seconds: Math.max(0, Number(raw.seconds) || 0),
      volume: Number(raw.volume) || 0
    };
    t.group = groupOf(t);
    t.groupLabel = t.group === 'case404' ? '케이스 404' : '엑스의 고백·쇼츠';
    return t;
  }

  /* ── manifest 단일 정본 로드 ─────────────────────────────── */
  function fetchManifest(force) {
    var url = absUrl(MANIFEST_PATH);
    if (force) url += (url.indexOf('?') >= 0 ? '&' : '?') + 't=' + Date.now();
    return fetch(url, { cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (m) {
        var list = (m && Array.isArray(m.tracks)) ? m.tracks : [];
        var out = [];
        list.forEach(function (raw) {
          if (!raw || !raw.id) return;
          var t = normalize(raw);
          if (isLucky7(t)) return;      /* 🚫 Lucky 7 영구 제외 */
          if (!t.file) return;
          out.push(t);
        });
        if (!out.length) throw new Error('AI BGM 0곡');
        return out;
      });
  }

  /* load() — 5분 캐시. force=true 면 다시 fetch. 실패해도 reject 하지 않고 빈 배열 + cached() null 유지 */
  function load(opts) {
    opts = opts || {};
    var now = Date.now();
    if (!opts.force && _tracks && (now - _fetchedAt) < CACHE_MS) return Promise.resolve(_tracks);
    if (_promise && !opts.force) return _promise;
    _promise = fetchManifest(!!opts.force)
      .then(function (list) {
        _tracks = list;
        _fetchedAt = Date.now();
        _source = 'manifest';
        _error = '';
        _promise = null;
        return _tracks;
      })
      .catch(function (err) {
        _error = String((err && err.message) || err || 'manifest fetch 실패');
        _promise = null;
        if (_tracks) return _tracks;
        if (opts.fallback && Array.isArray(opts.fallback) && opts.fallback.length) {
          _tracks = opts.fallback.map(normalize).filter(function (t) { return !isLucky7(t); });
          _fetchedAt = 0;      /* fallback 은 캐시하지 않는다 — 다음 호출에 다시 시도 */
          _source = 'fallback';
          return _tracks;
        }
        return [];
      });
    return _promise;
  }

  function cached() { return (_tracks && _tracks.length) ? _tracks : null; }
  function source() { return _source; }
  function lastError() { return _error; }
  function invalidate() { _tracks = null; _fetchedAt = 0; _promise = null; }

  function filter(tracks, key) {
    var list = tracks || cached() || [];
    if (!key || key === 'all') return list.slice();
    return list.filter(function (t) { return t.group === key; });
  }
  function counts(tracks) {
    var list = tracks || cached() || [];
    var c = { all: list.length, case404: 0, xgoback: 0 };
    list.forEach(function (t) { if (t.group === 'case404') c.case404++; else c.xgoback++; });
    return c;
  }
  function byId(id, tracks) {
    var list = tracks || cached() || [];
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }

  /* ── 필터 칩 HTML ─────────────────────────────────────────── */
  function chipHtml(countsObj, active, attr) {
    var a = attr || 'data-abp-chip';
    var c = countsObj || counts();
    return GROUPS.map(function (g) {
      var on = (active || 'all') === g.key;
      return '<button type="button" class="abp-chip' + (on ? ' on' : '') + '" ' + a + '="' + g.key + '" aria-pressed="' + (on ? 'true' : 'false') + '">' +
        '<span aria-hidden="true">' + g.icon + '</span> ' + esc(g.label) + ' <b>' + c[g.key] + '</b></button>';
    }).join('');
  }

  /* ── ✂️ 자동 트림 규격 ────────────────────────────────────── */
  /* 추천 시작 지점 — 0:00 (인트로부터) / 짧은 곡(<=45s)은 0, 1~2분대는 10%, 3분대는 12%(최대 30초) */
  function recommendedStart(t) {
    var s = Number(t && t.seconds) || 0;
    if (s <= 45) return 0;
    if (s <= 100) return Math.round(s * 0.10);
    return Math.min(30, Math.round(s * 0.12));
  }

  /* computeTrim(track, opts) →
     { auto_trim: true, start_sec, duration_sec: 'auto', loop_if_short: true, fade_in, fade_out }
     opts: { shorts:bool, videoSec:number, mode:'auto'|'recommended'|'custom', startSec:number } */
  function computeTrim(t, opts) {
    opts = opts || {};
    var shortForm = !!opts.shorts || opts.kind === 'shorts';
    var base = shortForm ? SHORTS_TRIM : DEFAULT_TRIM;
    var videoSec = Math.max(0, Number(opts.videoSec) || 0);
    var mode = opts.mode || 'auto';
    var dur = Math.max(0, Number(t && t.seconds) || 0);
    var start = 0;
    if (mode === 'recommended') start = t ? recommendedStart(t) : 0;
    else if (mode === 'custom') start = Math.max(0, Number(opts.startSec) || 0);
    else start = 0;   /* auto — 처음부터. 길면 영상 길이로 컷, 짧으면 루프 */
    if (dur > 0) start = Math.min(start, Math.max(0, dur - 1));
    start = Math.round(start * 10) / 10;

    var fadeOut = base.fade_out;
    if (shortForm && videoSec > 0) {
      /* 쇼츠 — 영상 길이 비례: 0.8초 기준, 짧은 영상(<=16초)은 5%, 최대 25% 로 줄인다 */
      fadeOut = Math.max(0.2, Math.min(fadeOut, Math.round(videoSec * 0.05 * 10) / 10));
    }
    if (videoSec > 0) fadeOut = Math.min(fadeOut, Math.max(0.1, Math.round(videoSec * 0.25 * 10) / 10));
    fadeOut = Math.round(fadeOut * 100) / 100;

    return {
      auto_trim: true,
      start_sec: start,
      duration_sec: 'auto',
      loop_if_short: true,
      fade_in: base.fade_in,
      fade_out: fadeOut
    };
  }

  /* 트림 안내 한 줄 — "1:59 → 영상 길이에 맞춰 자동 컷 · 짧으면 루프 · 페이드 in 0.3s / out 1.5s" */
  function trimText(t, opts) {
    opts = opts || {};
    var tr = computeTrim(t, opts);
    var durTxt = t ? fmtDur(t.seconds) : '—';
    var out = durTxt + ' → 영상 길이에 맞춰 자동 컷';
    if (opts.videoSec > 0) out = durTxt + ' → 영상(' + fmtDur(opts.videoSec) + ') 길이에 맞춰 자동 컷';
    if (opts.videoSec > 0 && t && t.seconds && t.seconds < opts.videoSec) out = durTxt + ' → 짧아서 자동 루프 + 영상 길이 컷';
    out += ' · 짧으면 루프 · 페이드 in ' + tr.fade_in + 's / out ' + tr.fade_out + 's';
    if (tr.start_sec > 0) out += ' · 시작 ' + tr.start_sec + 's';
    return out;
  }

  /* 화면별 트림 시작 설정 — localStorage `pickle_ai_bgm_trim_v1:<scope>` = { mode, sec } */
  function loadTrimPref(scope) {
    var def = { mode: 'auto', sec: '' };
    try {
      var raw = JSON.parse(localStorage.getItem(LS_TRIM_PREFIX + (scope || 'default')) || 'null');
      if (raw && typeof raw === 'object') {
        var m = (raw.mode === 'recommended' || raw.mode === 'custom') ? raw.mode : 'auto';
        return { mode: m, sec: (raw.sec === '' || raw.sec == null) ? '' : String(raw.sec) };
      }
    } catch (e) { /* ignore */ }
    return def;
  }
  function saveTrimPref(scope, pref) {
    try {
      localStorage.setItem(LS_TRIM_PREFIX + (scope || 'default'),
        JSON.stringify({ mode: (pref && pref.mode) || 'auto', sec: (pref && pref.sec != null) ? String(pref.sec) : '' }));
    } catch (e) { /* ignore */ }
  }
  function trimOptsFromPref(pref, extra) {
    var p = pref || { mode: 'auto', sec: '' };
    var o = { mode: p.mode || 'auto', startSec: Number(p.sec) || 0 };
    if (extra) for (var k in extra) if (extra.hasOwnProperty(k)) o[k] = extra[k];
    return o;
  }

  /* ── 공용 미리듣기 (단일 Audio · 한 번에 1곡) ────────────── */
  var _audio = null;
  var _playing = null;     /* { id, track } */
  var _subs = [];
  function _ensureAudio() {
    if (_audio) return _audio;
    try { _audio = new Audio(); _audio.preload = 'none'; } catch (e) { _audio = null; }
    if (_audio) {
      _audio.addEventListener('ended', function () { _playing = null; _emit(); });
      _audio.addEventListener('pause', function () { if (_playing && _audio.ended) { _playing = null; _emit(); } });
      _audio.addEventListener('error', function () { if (_playing) { _playing = null; _emit(); } });
    }
    return _audio;
  }
  function _emit() {
    var state = _playing ? _playing.id : null;
    _subs.forEach(function (fn) { try { fn(state, _playing ? _playing.track : null); } catch (e) { /* ignore */ } });
  }
  function onPreview(fn) { if (typeof fn === 'function') _subs.push(fn); return function () { _subs = _subs.filter(function (f) { return f !== fn; }); }; }
  function playingId() { return _playing ? _playing.id : null; }
  function stopPreview() {
    if (_audio) { try { _audio.pause(); } catch (e) { /* ignore */ } }
    if (_playing) { _playing = null; _emit(); }
  }
  /* togglePreview(track) — 같은 곡이면 정지, 아니면 처음부터 재생. Promise<boolean> */
  function togglePreview(t) {
    var au = _ensureAudio();
    if (!au || !t) return Promise.resolve(false);
    if (_playing && _playing.id === t.id) { stopPreview(); return Promise.resolve(false); }
    stopPreview();
    _playing = { id: t.id, track: t };
    try { au.src = t.url; au.currentTime = 0; } catch (e) { /* ignore */ }
    var pr;
    try { pr = au.play(); } catch (e2) { pr = null; }
    _emit();
    if (pr && pr.then) {
      return pr.then(function () { return true; }).catch(function () {
        _playing = null; _emit(); return false;
      });
    }
    return Promise.resolve(true);
  }

  /* ── 공용 픽커 모달 — 회의실 메인 「🎼 AI BGM」 패널 ─────────
     openPicker({ onPick:function(track){}, note:'' }) — 전체 36곡 · 필터 칩 · 미리듣기 · 자동 트림 안내 */
  var _picker = null;
  var _pickerState = { filter: 'all', pick: null, trim: { mode: 'auto', sec: '' }, scope: 'room' };
  function _pickerEls() {
    if (!_picker) return null;
    return {
      root: _picker,
      body: _picker.querySelector('.abp-modal-body'),
      chips: _picker.querySelector('.abp-modal-chips'),
      list: _picker.querySelector('.abp-modal-list'),
      foot: _picker.querySelector('.abp-modal-foot'),
      title: _picker.querySelector('.abp-modal-title')
    };
  }
  function _renderPicker() {
    var els = _pickerEls();
    if (!els) return;
    var tracks = cached() || [];
    var c = counts(tracks);
    if (els.chips) els.chips.innerHTML = chipHtml(c, _pickerState.filter, 'data-abp-pchip');
    if (els.title) els.title.innerHTML = '🎼 AI 생성 BGM 라이브러리 <span class="abp-modal-count">전체 ' + c.all + '곡 · 케이스 404 ' + c.case404 + ' · 엑스의 고백·쇼츠 ' + c.xgoback + '</span>';
    var list = filter(tracks, _pickerState.filter);
    if (els.list) {
      var playing = playingId();
      els.list.innerHTML = list.map(function (t) {
        var on = _pickerState.pick === t.id;
        return '<div class="abp-item' + (on ? ' on' : '') + '" data-abp-pick="' + esc(t.id) + '" role="button" tabindex="0" aria-pressed="' + (on ? 'true' : 'false') + '" title="' + esc(t.note || t.desc) + '">' +
          '<button type="button" class="abp-play" data-abp-play="' + esc(t.id) + '" aria-label="' + esc(t.title) + ' 미리듣기" title="미리듣기">' + (playing === t.id ? '⏸' : '▶') + '</button>' +
          '<div class="abp-info"><div class="abp-title">' + (t.group === 'case404' ? '🕵️ ' : '🎬 ') + esc(t.title) + ' <span class="abp-tag">' + esc(t.groupLabel) + '</span></div>' +
            '<div class="abp-meta">' + esc(t.desc) + (t.mood ? ' · ' + esc(t.mood) : '') + ' · ' + fmtDur(t.seconds) + ' · AI 생성(저작권 0)</div></div>' +
          '<span class="abp-pick">' + (on ? '✓ 선택' : '선택') + '</span>' +
        '</div>';
      }).join('') || '<div class="abp-empty">이 필터에 곡이 없습니다.</div>';
    }
    if (els.foot) {
      var picked = _pickerState.pick ? byId(_pickerState.pick) : null;
      if (picked) {
        els.foot.innerHTML = '<div class="abp-trimline">✂️ <b>자동 트림</b> — ' + esc(trimText(picked, trimOptsFromPref(_pickerState.trim, { shorts: false }))) + '</div>' +
          '<div class="abp-footnote">선택: <b>' + esc(picked.title) + '</b> (' + esc(picked.id) + ') · ' + esc(picked.groupLabel) + ' · ' + fmtDur(picked.seconds) +
          ' · <button type="button" class="abp-link" data-abp-copyid="' + esc(picked.id) + '">id 복사</button></div>';
      } else {
        els.foot.innerHTML = '<div class="abp-footnote">곡을 누르면 자동 트림 안내가 표시됩니다 · ▶ 로 미리듣기</div>';
      }
    }
  }
  function _pickerClose() {
    if (!_picker) return;
    stopPreview();
    _picker.hidden = true;
  }
  function openPicker(opts) {
    opts = opts || {};
    if (!_picker) {
      _picker = document.createElement('div');
      _picker.className = 'abp-modal';
      _picker.id = 'abpPicker';
      _picker.hidden = true;
      _picker.setAttribute('role', 'dialog');
      _picker.setAttribute('aria-modal', 'true');
      _picker.setAttribute('aria-label', 'AI 생성 BGM 라이브러리');
      _picker.innerHTML =
        '<div class="abp-modal-box">' +
          '<div class="abp-modal-head">' +
            '<h3 class="abp-modal-title">🎼 AI 생성 BGM 라이브러리</h3>' +
            '<button type="button" class="abp-x" data-abp-close="1" aria-label="닫기">닫기 ✕</button>' +
          '</div>' +
          '<div class="abp-modal-chips"></div>' +
          '<div class="abp-modal-list"><div class="abp-empty">🎼 AI BGM manifest 불러오는 중…</div></div>' +
          '<div class="abp-modal-foot"></div>' +
        '</div>';
      document.body.appendChild(_picker);
      _picker.addEventListener('click', function (ev) {
        if (ev.target === _picker || (ev.target.closest && ev.target.closest('[data-abp-close]'))) { _pickerClose(); return; }
        var chip = ev.target.closest('[data-abp-pchip]');
        if (chip) { _pickerState.filter = chip.getAttribute('data-abp-pchip') || 'all'; _renderPicker(); return; }
        var play = ev.target.closest('[data-abp-play]');
        if (play) { var t1 = byId(play.getAttribute('data-abp-play')); if (t1) { togglePreview(t1).then(function () { _renderPicker(); }); } return; }
        var pick = ev.target.closest('[data-abp-pick]');
        if (pick) {
          _pickerState.pick = pick.getAttribute('data-abp-pick');
          _renderPicker();
          if (opts.onPick) { try { opts.onPick(byId(_pickerState.pick)); } catch (e) { /* ignore */ } }
          return;
        }
        var cpy = ev.target.closest('[data-abp-copyid]');
        if (cpy) {
          var idTxt = cpy.getAttribute('data-abp-copyid') || '';
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(idTxt).then(function () { cpy.textContent = '복사됨 ✓'; });
          }
          return;
        }
      });
      document.addEventListener('keydown', function (ev) {
        if (ev.key === 'Escape' && _picker && !_picker.hidden) _pickerClose();
      });
    }
    _pickerState.onPick = opts.onPick || null;
    _picker.hidden = false;
    _pickerState.trim = loadTrimPref('room');
    _renderPicker();
    load().then(function () { _renderPicker(); });
  }
  onPreview(function () { if (_picker && !_picker.hidden) _renderPicker(); });

  /* HP: 우선순위 낮음 */

  global.AiBgmPool = {
    MANIFEST_PATH: MANIFEST_PATH,
    BGM_DIR: BGM_DIR,
    GROUPS: GROUPS,
    DEFAULT_TRIM: DEFAULT_TRIM,
    SHORTS_TRIM: SHORTS_TRIM,
    load: load,
    cached: cached,
    source: source,
    lastError: lastError,
    invalidate: invalidate,
    filter: filter,
    counts: counts,
    byId: byId,
    normalize: normalize,
    isLucky7: isLucky7,
    groupOf: groupOf,
    chipHtml: chipHtml,
    fmtDur: fmtDur,
    esc: esc,
    recommendedStart: recommendedStart,
    computeTrim: computeTrim,
    trimText: trimText,
    loadTrimPref: loadTrimPref,
    saveTrimPref: saveTrimPref,
    trimOptsFromPref: trimOptsFromPref,
    togglePreview: togglePreview,
    stopPreview: stopPreview,
    playingId: playingId,
    onPreview: onPreview,
    openPicker: openPicker,
    closePicker: _pickerClose
  };
})(typeof window !== 'undefined' ? window : this);
