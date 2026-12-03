/* ══════════════════════════════════════════════════════════════
   🏢 AI 오피스 — office-bg.png 판 위에 9명 캐릭터를 배치하고,
   실제 데이터(업로드 캘린더 · 유튜브 대시보드 · 쇼츠 제작실 · 제작 접수 레이더)를
   오른쪽 「업무 관제」 패널에 그린다. (v2.6.0)

   · app.js 가 window.PickleOffice.render(#officeView, model) 로 부른다.
   · 화면 이동은 document 에 'office:go' 이벤트로 알린다(쇼츠·대시보드·캘린더·제작 접수).
   · 새로고침은 'office:refresh' 이벤트 → app.js 가 실제 API 를 다시 읽는다.
   · 캐릭터 좌표·방 이름표는 모두 판(16:9) 기준 % 좌표다.
   ══════════════════════════════════════════════════════════════ */
(function () {
  'use strict';

  var STORE = 'pickle-meeting-room.office.v1';
  var LEG_MS = 1500;          /* 한 칸(다리) 걷는 시간 — CSS transition 1.6s 와 맞춤 */
  var TICK_MS = 6000;         /* 산책 결정 주기 */
  var MAX_AWAY = 2;           /* 동시에 돌아다니는 인원(1~2명) */

  /* ── 인물: 자기 방 책상 앞 좌표(home) · 방 밖으로 나가는 문(door) ── */
  var TEAM = [
    { id: 'ceo', name: '태희', role: '대표 · 결재', emoji: '👔', av: 'avatar-ceo.png',
      room: 'ceo', home: [13.0, 29.4], door: [19.2, 33.4], say: '결재 서랍 확인 중' },
    { id: 'suji', name: '수지', role: '비서 · 총괄', emoji: '💁', av: 'avatar-suji.png',
      room: 'biseo', home: [23.9, 28.2], door: [24.4, 31.8], say: '캘린더 점검 중' },
    { id: 'bori', name: '보리', role: '업로드 · 댓글', emoji: '🐶', av: 'avatar-bori.png',
      room: 'biseo', home: [27.6, 26.9], door: [27.7, 32.0], say: '댓글 답글 준비 중' },
    { id: 'maji', name: '마지', role: '쇼츠 제작', emoji: '🎬', av: 'avatar-maji.png',
      room: 'biseo', home: [31.3, 28.0], door: [31.0, 31.8], say: '새 세트 집필 중' },
    { id: 'nara', name: '나라', role: '쇼츠 제작 · 업로드', emoji: '🍊', av: 'avatar-nara.png',
      room: 'biseo', home: [34.5, 28.6], door: [34.2, 31.9], say: '업로드 예약 확인 중' },
    { id: 'topic', name: '주제발굴팀', role: '주제 발굴', emoji: '🔎', av: 'avatar-topic.png',
      room: 'topic', home: [11.0, 58.4], door: [11.0, 62.4], say: '주제 후보 고르는 중' },
    { id: 'script', name: '대본팀', role: '대본 · 제목', emoji: '✍️', av: 'avatar-script.png',
      room: 'script', home: [27.8, 58.4], door: [27.8, 62.4], say: '대본 다듬는 중' },
    { id: 'review', name: '도파민 검수팀', role: '검수', emoji: '🔥', av: 'avatar-review.png',
      room: 'review', home: [69.6, 58.4], door: [69.6, 62.4], say: '도파민 재는 중' },
    { id: 'edit', name: '영상 편집팀', role: '렌더 · 편집', emoji: '🎞️', av: 'avatar-edit.png',
      room: 'edit', home: [91.0, 84.0], door: [91.0, 66.6], say: '렌더 상태 확인 중' }
  ];

  /* ── 방 이름표 ── */
  var ROOMS = [
    { id: 'ceo', label: '대표실', short: '대표실', emoji: '👑', x: 13.0, y: 9.2, team: ['ceo'] },
    { id: 'biseo', label: '비서실', short: '비서실', emoji: '💬', x: 27.6, y: 9.6, team: ['suji', 'bori', 'maji', 'nara'] },
    { id: 'meeting', label: '중앙 회의실', short: '회의실', emoji: '🤝', x: 48.4, y: 8.4, team: [] },
    { id: 'lounge', label: '휴게실 · 카페존', short: '휴게실', emoji: '☕', x: 80.4, y: 9.2, team: [] },
    { id: 'topic', label: '주제 발굴팀', short: '주제', emoji: '🔎', x: 11.2, y: 40.6, team: ['topic'] },
    { id: 'script', label: '대본팀', short: '대본', emoji: '✍️', x: 27.8, y: 40.8, team: ['script'] },
    { id: 'review', label: '도파민 검수팀', short: '검수', emoji: '🔥', x: 69.6, y: 42.6, team: ['review'] },
    { id: 'edit', label: '영상 편집팀', short: '편집', emoji: '🎞️', x: 91.0, y: 68.6, team: ['edit'] }
  ];

  var LOBBY = { label: 'PICKLE AI OFFICE', sub: 'AI CONTENT STUDIO', x: 50.4, y: 43.6 };

  /* 회의실 테이블 앞 원호 좌표(9명) */
  var MEET_SPOTS = [
    [34.8, 29.9], [38.3, 31.0], [41.8, 31.9], [45.3, 32.4], [48.9, 32.5],
    [52.4, 32.4], [55.9, 31.9], [59.4, 31.0], [62.9, 29.9]
  ];

  /* ── 산책 코스: 자기 문 → 복도/휴게실/회의실 → (협업) 남의 방 ── */
  var TRIPS = {
    suji: { path: [[24.4, 31.8], [31.0, 35.0], [44.0, 35.4], [62.6, 35.0], [70.6, 30.2]], say: '휴게실에서 잠깐 숨 고르기 ☕', dwell: 8000 },
    bori: { path: [[27.7, 32.0], [40.0, 35.2], [57.0, 35.4], [74.0, 31.6], [89.0, 30.4]], say: '카페에서 커피 내리는 중 ☕', dwell: 9000 },
    maji: { path: [[31.0, 31.8], [40.0, 35.4], [48.4, 35.0], [47.0, 29.6]], say: '회의실에서 제목 후보 비교 중', dwell: 9000 },
    nara: { path: [[34.2, 31.9], [40.0, 35.3], [50.0, 35.2], [56.0, 32.6]], say: '쇼츠 업로드 예약 확인 중 🍊', dwell: 8500 },
    ceo: { path: [[19.2, 33.4], [26.0, 35.0], [27.6, 31.6]], say: '비서실에 업무 지시하러 감', dwell: 7000 },
    topic: { path: [[11.0, 62.4], [17.0, 63.6], [27.8, 62.6], [27.8, 59.4]], say: '대본팀과 주제 맞추는 중 🤝', dwell: 9000 },
    script: { path: [[27.8, 62.4], [36.0, 63.8], [48.0, 60.4], [50.0, 50.0]], say: '로비에서 대본 읽어 보는 중', dwell: 7000 },
    review: { path: [[69.6, 62.4], [76.0, 63.6], [88.0, 63.8], [91.0, 69.0], [91.0, 79.0]], say: '편집팀에 수정 요청 전달 중', dwell: 9000 },
    edit: { path: [[91.0, 66.6], [82.0, 64.0], [70.0, 63.4], [69.6, 60.6]], say: '검수팀과 컷 확인 중 ✂️', dwell: 8000 }
  };

  var state = {
    sim: true,
    meeting: false,
    selected: null,
    model: null,
    host: null,
    away: {},        /* id -> {timers:[]} */
    talkTimer: null,
    tickTimer: null,
    relTimer: null,
    speakerIdx: 0,
    lastPaint: 0
  };

  /* ── 저장(이 기기에만) ───────────────────────────────────── */
  function loadPrefs() {
    try {
      var raw = localStorage.getItem(STORE);
      if (!raw) return;
      var o = JSON.parse(raw);
      if (typeof o.sim === 'boolean') state.sim = o.sim;
    } catch (e) { /* 사생활 보호 모드 */ }
  }
  function savePrefs() {
    try { localStorage.setItem(STORE, JSON.stringify({ sim: state.sim })); } catch (e) { /* ignore */ }
  }

  /* ── 작은 도구들 ─────────────────────────────────────────── */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  function num(v) {
    var n = Number(v);
    if (!isFinite(n)) return '—';
    return n.toLocaleString('ko-KR');
  }
  function shortNum(v) {
    var n = Number(v) || 0;
    if (n >= 100000000) return (Math.round(n / 1000000) / 100) + '억';
    if (n >= 10000) { var m = Math.round(n / 1000) / 10; return (m % 1 === 0 ? String(m) : m.toFixed(1)) + '만'; }
    return num(n);
  }
  function rel(ts) {
    if (!ts) return '';
    var d = Math.max(0, Date.now() - ts);
    var mi = Math.floor(d / 60000);
    if (mi < 1) return '방금';
    if (mi < 60) return mi + '분 전';
    var h = Math.floor(mi / 60);
    if (h < 24) return h + '시간 전';
    return Math.floor(h / 24) + '일 전';
  }
  function todayKey() {
    var d = new Date();
    var p = function (n) { return (n < 10 ? '0' : '') + n; };
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate());
  }
  function clockLabel() {
    var d = new Date();
    var w = ['일', '월', '화', '수', '목', '금', '토'][d.getDay()];
    var p = function (n) { return (n < 10 ? '0' : '') + n; };
    return d.getFullYear() + '. ' + p(d.getMonth() + 1) + '. ' + p(d.getDate()) + '. ' + w + '요일 · ' +
      p(d.getHours()) + ':' + p(d.getMinutes());
  }
  function clip(s, n) {
    s = String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
    return s.length > n ? s.slice(0, n - 1) + '…' : s;
  }
  function tsOf(dateStr, timeStr) {
    if (!dateStr) return 0;
    var t = String(timeStr || '00:00').replace(/[^\d:]/g, '').split(':');
    var d = new Date(dateStr + 'T' + (t[0] || '00').padStart(2, '0') + ':' + (t[1] || '00').padStart(2, '0') + ':00');
    return d.getTime() || 0;
  }

  /* ══════════════════════════════════════════════════════════
     데이터 → 화면 모델 (실데이터만. 값이 없으면 '—' 또는 안내)
     ══════════════════════════════════════════════════════════ */
  function computeModel(raw) {
    raw = raw || {};
    var today = todayKey();
    var cal = Array.isArray(raw.cal) ? raw.cal : [];
    var yt = raw.yt || null;
    var channels = (yt && Array.isArray(yt.channels)) ? yt.channels : [];
    var ys = (yt && yt.summary) || null;
    var shorts = raw.shorts || {};
    var sres = shorts.result || null;
    var sren = shorts.render || null;
    var ideas = Array.isArray(shorts.ideas) ? shorts.ideas : [];

    var calToday = cal.filter(function (i) { return i.date === today; });
    var doneToday = calToday.filter(function (i) { return i.status === 'done'; }).length;
    var pendingToday = calToday.filter(function (i) { return i.status === 'missing' || i.status === 'warn'; });
    var upcoming = cal.filter(function (i) { return i.date > today; })
      .sort(function (a, b) { return (a.date || '').localeCompare(b.date || ''); });

    /* 채널별 영상 */
    var videos = [];
    channels.forEach(function (c) {
      (c.videos || []).forEach(function (v) { v.__ch = c; videos.push(v); });
    });
    var scheduled = videos.filter(function (v) { return v.privacy === 'scheduled'; })
      .sort(function (a, b) { return (a.publishAt || '').localeCompare(b.publishAt || ''); });
    var published = videos.filter(function (v) { return v.privacy === 'public'; })
      .sort(function (a, b) { return String(b.publishedAt || '').localeCompare(String(a.publishedAt || '')); });
    var latestVideo = published[0] || null;

    var unanswered = ys ? (ys.unanswered || 0) : null;
    var subs = ys ? (ys.subscribers || 0) : null;
    var views7d = ys ? (ys.views7d || 0) : null;
    var totalVideos = ys ? (ys.videos || 0) : null;
    var channelCount = channels.length || 0;

    /* ── 결재 대기 ── */
    var wait = [];
    if (unanswered) {
      wait.push({
        key: 'comments', icon: '💬', kind: '댓글 답글', badge: unanswered + '건',
        title: '미응답 새 댓글 ' + unanswered + '건',
        meta: '유튜브 대시보드에서 바로 답글을 달 수 있어요 · 최근 25건 확인 기준',
        cta: '답글 달기', target: 'yt'
      });
    }
    if (scheduled.length) {
      var first = scheduled.filter(function (v) { return !/\[점검\]/.test(v.title || ''); })[0] || scheduled[0];
      wait.push({
        key: 'scheduled', icon: '⏳', kind: '예약 업로드', badge: scheduled.length + '건',
        title: '예약 영상 ' + scheduled.length + '건 확인',
        meta: '가장 가까운 예약 · ' + clip(first.title || '제목 없음', 34) +
          (first.publishAt ? ' · ' + String(first.publishAt).slice(5, 16).replace('T', ' ') + ' UTC' : ''),
        cta: '유튜브에서 보기', target: 'yt'
      });
    }
    if (sres) {
      var dp = (sres.dopamine && sres.dopamine.score != null) ? sres.dopamine.score : null;
      wait.push({
        key: 'shorts', icon: '🔥', kind: '쇼츠 검수', badge: dp != null ? dp + '/10' : '세트',
        title: '쇼츠 세트 검수' + (shorts.topic ? ' — ' + clip(shorts.topic, 24) : ''),
        meta: dp != null
          ? '도파민 ' + dp + '/10 ' + ((sres.dopamine && sres.dopamine.needsRewrite) ? '반려 — 다시 쓰기 필요' : 'PASS — 올려도 좋아요')
          : '제목·대본·고정 댓글 세트가 준비되어 있어요',
        cta: '쇼츠 제작실', target: 'shorts', topic: shorts.topic || ''
      });
    }
    if (pendingToday.length) {
      wait.push({
        key: 'calwarn', icon: '📅', kind: '업로드 캘린더', badge: pendingToday.length + '건',
        title: '오늘 보완 필요 ' + pendingToday.length + '건',
        meta: pendingToday.map(function (i) { return clip(i.title, 26); }).join(' · '),
        cta: '캘린더 열기', target: 'cal'
      });
    }
    if (upcoming.length) {
      wait.push({
        key: 'calnext', icon: '🗓️', kind: '업로드 캘린더', badge: upcoming[0].date.slice(5),
        title: '다음 업로드 · ' + clip(upcoming[0].title || '', 28),
        meta: upcoming[0].date.slice(5) + ' ' + (upcoming[0].time || '') + ' · ' + (upcoming[0].channelLabel || ''),
        cta: '캘린더 열기', target: 'cal'
      });
    }

    /* ── 최근 활동 ── */
    var acts = [];
    cal.filter(function (i) { return i.status === 'done' && i.date; })
      .sort(function (a, b) { return tsOf(b.date, b.time) - tsOf(a.date, a.time); })
      .slice(0, 4)
      .forEach(function (i) {
        acts.push({
          ts: tsOf(i.date, i.time), em: '📅',
          html: '<b>' + esc(i.channelLabel || '업로드') + '</b> · ' + esc(clip(i.title, 30)) + ' 공개 완료',
          small: i.date.slice(5) + ' ' + (i.time || '') + ' · 업로드 캘린더'
        });
      });
    published.slice(0, 3).forEach(function (v) {
      acts.push({
        ts: Date.parse(v.publishedAt) || 0, em: '📺',
        html: '<b>' + esc((v.__ch && v.__ch.label) || '유튜브') + '</b> · ' + esc(clip(v.title, 30)),
        small: '조회 ' + shortNum(v.views) + ' · ' + String(v.publishedAt || '').slice(5, 10).replace('-', '/')
      });
    });
    if (sres && shorts.at) {
      acts.push({
        ts: shorts.at, em: '🎬',
        html: '<b>쇼츠 제작실</b> · ' + esc(clip(shorts.topic || '새 세트', 26)) + ' 세트 완성',
        small: rel(shorts.at) + ' · ' + (dpLabel(sres) || '제작 기록')
      });
    }
    acts = acts.filter(function (a) { return a.ts > 0; })
      .sort(function (a, b) { return b.ts - a.ts; }).slice(0, 5);

    /* ── 진행 중 ── */
    var doing = scheduled.length + (shorts.running ? 1 : 0) + (sren && /queue|progress|in_progress|running/i.test(sren.status || '') ? 1 : 0);

    /* ── 사람별 업무 ── */
    var people = {};
    people.ceo = {
      state: wait.length ? 'wait' : (doneToday ? 'work' : 'idle'),
      task: wait.length ? '결재 대기 ' + wait.length + '건 확인' : '결재 대기 없음 — 오늘 점검',
      meta: '오늘 완료 ' + doneToday + '건 · 진행 중 ' + doing + '건',
      recent: acts[0] ? acts[0].html.replace(/<[^>]+>/g, '') : '아직 기록이 없어요',
      pct: null
    };
    people.suji = {
      state: 'work',
      task: cal.length ? '업로드 캘린더 점검 · 오늘 ' + calToday.length + '건' : '업로드 캘린더 읽는 중',
      meta: raw.calError ? ('노션 읽기 실패 — ' + clip(raw.calError, 40))
        : ('노션 📅 06 - 업로드 캘린더 · ' + (raw.calAt ? rel(raw.calAt) + ' 읽음' : '대기')),
      recent: doneToday ? '오늘 공개 완료 ' + doneToday + '건 확인' : '오늘 예정된 업로드 없음',
      pct: null
    };
    people.bori = {
      state: unanswered ? 'wait' : 'work',
      task: unanswered == null ? '유튜브 대시보드 대기' : ('미응답 댓글 ' + unanswered + '건 · 7일 조회 ' + shortNum(views7d)),
      meta: ys ? ('채널 ' + channelCount + '개 · 구독 ' + shortNum(subs) + ' · 영상 ' + num(totalVideos) + '개') : '유튜브 통계 읽는 중',
      recent: latestVideo ? ('최근 업로드 · ' + clip(latestVideo.title, 28)) : '최근 업로드 없음',
      pct: null
    };
    people.maji = {
      state: sres ? 'wait' : 'work',
      task: sres ? ('세트 검수 대기 · ' + dpLabel(sres)) : '새 세트 기다리는 중',
      meta: shorts.topic ? ('주제 · ' + clip(shorts.topic, 30)) : '주제를 넣으면 한 세트가 나와요',
      recent: shorts.at ? (rel(shorts.at) + ' 세트 완성') : '최근 만든 세트 없음',
      pct: null
    };
    people.nara = {
      state: 'work',
      task: '별별해외이슈 쇼츠 제작·업로드',
      meta: '태희님 팀 비서 · 쇼츠 담당',
      recent: '업로드 기록은 노션 03 - 제작 기록 참고',
      pct: null
    };
    people.topic = {
      state: ideas.length ? 'work' : 'idle',
      task: ideas.length ? ('추천 주제 ' + ideas.length + '개 준비됨') : '추천 주제 뽑기 대기',
      meta: '실제 유튜브 영상에서 뽑은 주제',
      recent: ideas[0] ? clip(ideas[0].title, 30) : '아직 뽑은 주제가 없어요',
      pct: null
    };
    var pkg = (sres && sres.package) || null;
    people.script = {
      state: pkg ? 'work' : 'idle',
      task: pkg ? '대본·제목 세트 완성' : '대본 대기',
      meta: pkg && pkg.titles && pkg.titles[0] ? ('제목 후보 · ' + clip(pkg.titles[0], 26)) : '쇼츠 제작실에서 주제를 넣으면 시작',
      recent: sres ? (rel(shorts.at) + ' 대본 마감') : '진행 중인 대본 없음',
      pct: null
    };
    var dp = (sres && sres.dopamine) || null;
    people.review = {
      state: dp ? (dp.needsRewrite ? 'wait' : 'work') : 'idle',
      task: dp ? ('도파민 ' + dp.score + '/10 ' + (dp.needsRewrite ? '반려' : 'PASS')) : '검수 대기',
      meta: dp && dp.reason ? clip(dp.reason, 60) : '세트가 나오면 자동으로 채점',
      recent: sres ? (rel(shorts.at) + ' 채점 완료') : '최근 채점 없음',
      pct: dp && dp.score != null ? Math.max(4, Math.min(100, dp.score * 10)) : null
    };
    people.edit = {
      state: sren && sren.status ? 'work' : 'idle',
      task: sren && sren.status ? ('렌더 · ' + renderLabel(sren.status)) : '렌더 대기',
      meta: sren && sren.mp4Url ? '완성본(MP4) 있음' : (sren && sren.htmlUrl ? 'Actions 실행 기록 있음' : '자동 렌더는 쇼츠 제작실에서'),
      recent: latestVideo ? ('최근 공개 · ' + clip(latestVideo.title, 26)) : '최근 렌더 없음',
      pct: null
    };

    var nothingYet = !yt && !cal.length && !raw.ytError && !raw.calError;
    return {
      today: today,
      clock: clockLabel(),
      loading: nothingYet,
      stats: { done: doneToday, doing: doing, wait: wait.length },
      wait: wait,
      acts: acts,
      people: people,
      chips: {
        cal: raw.calError ? ('캘린더 읽기 실패') : (cal.length ? ('업로드 캘린더 ' + cal.length + '건') : '업로드 캘린더 대기'),
        yt: ys ? ('7일 조회 ' + shortNum(views7d) + ' · 미응답 ' + num(unanswered)) : (raw.ytError ? '유튜브 읽기 실패' : '유튜브 대기'),
        shorts: sres ? ('쇼츠 세트 · ' + dpLabel(sres)) : '쇼츠 세트 없음'
      },
      calErr: raw.calError || '',
      ytErr: raw.ytError || '',
      reading: !!(raw.calLoading || raw.ytLoading)
    };
  }

  function dpLabel(sres) {
    var d = sres && sres.dopamine;
    if (!d || d.score == null) return '세트';
    return '도파민 ' + d.score + '/10 ' + (d.needsRewrite ? '반려' : 'PASS');
  }
  function renderLabel(s) {
    var k = String(s || '').toLowerCase();
    if (k === 'queued' || k === 'requested' || k === 'waiting') return '대기열';
    if (k === 'in_progress' || k === 'inprogress' || k === 'running') return '진행 중';
    if (k === 'completed' || k === 'success') return '완료';
    if (k === 'failure' || k === 'failed' || k === 'error') return '실패';
    return String(s || '');
  }

  /* ══════════════════════════════════════════════════════════
     장면 만들기
     ══════════════════════════════════════════════════════════ */
  function buildScene(host) {
    host.innerHTML =
      '<div class="o-shell">' +
        '<section class="o-stage" aria-label="AI 오피스 장면">' +
          '<div class="o-toolbar">' +
            '<div class="o-live"><i aria-hidden="true"></i>LIVE OFFICE<span data-o="clock"></span></div>' +
            '<div class="o-tools">' +
              '<button type="button" class="o-btn primary" data-o="meet">🤝 회의 소집</button>' +
              '<button type="button" class="o-btn ghost" data-o="refresh" title="실제 데이터 새로고침" aria-label="새로고침">↻</button>' +
            '</div>' +
          '</div>' +
          '<div class="o-frame">' +
            '<div class="o-scene" id="oScene"></div>' +
          '</div>' +
          '<div class="o-chips" data-o="chips"></div>' +
        '</section>' +
        '<aside class="o-panel" aria-label="업무 관제">' +
          '<div class="o-p-head">' +
            '<div><span class="o-kicker">WORKSPACE / CONTROL</span>' +
            '<h2>업무 관제 <span class="o-livepill">LIVE</span></h2></div>' +
            '<button type="button" class="o-iconbtn" data-o="refresh" title="새로고침" aria-label="새로고침">↻</button>' +
          '</div>' +
          '<div class="o-simrow">' +
            '<div><span class="lab"><i data-o="simdot" aria-hidden="true"></i>시뮬레이션 모드</span>' +
            '<small data-o="simlab">1~2명씩 복도·휴게실을 걷습니다</small></div>' +
            '<button type="button" class="o-switch" role="switch" aria-checked="true" data-o="sim" aria-label="시뮬레이션 모드"><i></i></button>' +
          '</div>' +
          '<div class="o-stats" data-o="stats"></div>' +
          '<section class="o-sec">' +
            '<div class="o-sec-head"><h3>결재 대기 <b data-o="waitcnt">0</b></h3>' +
            '<button type="button" class="more" data-o="more">전체 보기 ›</button></div>' +
            '<div data-o="waitlist" style="display:grid;gap:7px"></div>' +
          '</section>' +
          '<section class="o-sec">' +
            '<div class="o-sec-head"><h3>선택한 업무</h3><span class="more" data-o="picktime"></span></div>' +
            '<div data-o="pick"></div>' +
          '</section>' +
          '<section class="o-sec">' +
            '<div class="o-sec-head"><h3>최근 활동</h3><span class="more" data-o="acttime"></span></div>' +
            '<ul class="o-acts" data-o="acts"></ul>' +
          '</section>' +
          '<p class="o-foot"><b>실데이터</b> 업로드 캘린더(노션) · 유튜브 대시보드(Data·Analytics API) · 쇼츠 제작실. ' +
          '값은 마지막으로 읽은 시각 기준이에요.</p>' +
        '</aside>' +
      '</div>';

    var scene = host.querySelector('#oScene');

    /* 방 이름표 */
    var badges = ROOMS.map(function (r) {
      return '<button type="button" class="o-badge" data-room="' + r.id + '" ' +
        'style="left:' + r.x + '%;top:' + r.y + '%" aria-label="' + esc(r.label) + '">' +
        '<span class="e" aria-hidden="true">' + r.emoji + '</span>' +
        '<span class="full">' + esc(r.label) + '</span>' +
        '<span class="short">' + esc(r.short || r.label) + '</span></button>';
    }).join('') +
      '<div class="o-badge lobby" style="left:' + LOBBY.x + '%;top:' + LOBBY.y + '%">' +
      esc(LOBBY.label) + '<small>' + esc(LOBBY.sub) + '</small></div>';

    /* 캐릭터 */
    var chars = TEAM.map(function (t) {
      var edge = t.home[0] < 17 ? ' data-edge="l"' : (t.home[0] > 84 ? ' data-edge="r"' : '');
      return '<button type="button" class="o-char" data-id="' + t.id + '"' + edge +
        ' style="left:' + t.home[0] + '%;top:' + t.home[1] + '%" ' +
        'aria-label="' + esc(t.name + ' · ' + t.role) + '">' +
        '<span class="o-bubble" data-bubble></span>' +
        '<img src="assets/office/' + t.av + '" alt="" draggable="false" decoding="async" />' +
        '<span class="o-tag">' + esc(t.name) + '</span>' +
        '</button>';
    }).join('');

    scene.innerHTML = badges +
      '<div class="o-chars">' + chars + '</div>' +
      '<div class="o-legend">' +
        '<span><span class="k work"><i></i>업무 중</span><span class="k move"><i></i>이동 중</span></span>' +
        '<span class="hint">캐릭터나 방 이름을 누르면 업무가 보여요</span>' +
      '</div>';

    /* 클릭 */
    scene.addEventListener('click', function (e) {
      var c = e.target.closest('.o-char');
      if (c) { select(c.getAttribute('data-id')); return; }
      var b = e.target.closest('[data-room]');
      if (b) { clickRoom(b.getAttribute('data-room')); return; }
    });

    host.addEventListener('click', function (e) {
      var el = e.target.closest('[data-o]');
      if (!el) return;
      var k = el.getAttribute('data-o');
      if (k === 'meet') toggleMeeting();
      else if (k === 'refresh') refresh(el);
      else if (k === 'sim') toggleSim();
      else if (k === 'more' || k === 'statwait') go('yt');
      else if (k === 'go') { el.getAttribute('data-target') && go(el.getAttribute('data-target'), el.getAttribute('data-topic') || ''); }
    });

    /* 결재 카드 버튼(동적) */
    host.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-goto]');
      if (!btn) return;
      go(btn.getAttribute('data-goto'), btn.getAttribute('data-topic') || '');
    });

    host.__built = true;
    state.host = host;
    syncSim();
    startTimers();
  }

  /* ── 화면 이동·새로고침 알림 ── */
  function go(target, topic) {
    if (!target) return;
    document.dispatchEvent(new CustomEvent('office:go', { detail: { target: target, topic: topic || '' } }));
  }
  function refresh(btn) {
    if (btn && btn.classList.contains('busy')) return;
    if (btn) btn.classList.add('busy');
    document.dispatchEvent(new CustomEvent('office:refresh'));
    setTimeout(function () { if (btn) btn.classList.remove('busy'); paint(); }, 2600);
  }

  /* ══════════════════════════════════════════════════════════
     그리기
     ══════════════════════════════════════════════════════════ */
  function paint() {
    var host = state.host;
    var m = state.model;
    if (!host || !m) return;

    var q = function (sel) { return host.querySelector('[data-o="' + sel + '"]'); };

    var clock = q('clock');
    if (clock) clock.textContent = m.clock;

    /* 숫자 */
    var stats = q('stats');
    if (stats) {
      var cells = [
        { k: 'done', n: m.stats.done, label: '오늘 완료', sub: '업로드 캘린더' },
        { k: 'doing', n: m.stats.doing, label: '진행 중', sub: '예약 업로드' },
        { k: 'wait', n: m.stats.wait, label: '결재 대기', sub: '댓글·검수·예약' }
      ];
      var html = cells.map(function (c) {
        return '<button type="button" class="o-stat' + (c.n ? '' : ' muted') + '" data-k="' + c.k + '" ' +
          (c.k === 'wait' ? 'data-o="statwait"' : '') + '>' +
          '<b>' + (m.loading ? '—' : num(c.n)) + '</b><span>' + c.label + '</span><small>' + c.sub + '</small></button>';
      }).join('');
      if (stats.innerHTML !== html) stats.innerHTML = html;
    }

    /* 결재 대기 */
    var wc = q('waitcnt');
    if (wc) wc.textContent = m.wait.length;
    var wl = q('waitlist');
    if (wl) {
      var whtml = m.loading ? '<div class="o-empty">실데이터를 읽는 중이에요…<br>업로드 캘린더와 유튜브 통계를 불러옵니다.</div>'
        : (m.wait.length ? m.wait.map(function (w) {
        return '<article class="o-wait" data-wait="' + w.key + '">' +
          '<div class="o-wait-top"><span class="ic" aria-hidden="true">' + w.icon + '</span>' +
          '<span class="kind">' + esc(w.kind) + '</span>' +
          '<span class="badge">' + esc(w.badge) + '</span></div>' +
          '<div class="o-wait-title">' + esc(w.title) + '</div>' +
          '<div class="o-wait-meta">' + esc(w.meta) + '</div>' +
          '<div class="o-wait-actions">' +
          '<button type="button" class="o-act-btn go" data-goto="' + w.target + '" data-topic="' + esc(w.topic || '') + '">' +
          '→ ' + esc(w.cta) + '</button></div></article>';
      }).join('') : '<div class="o-empty">결재 대기 없음 👍<br>오늘 올라간 영상과 댓글까지 깔끔합니다.</div>');
      if (wl.innerHTML !== whtml) wl.innerHTML = whtml;
    }

    /* 선택한 업무 */
    var pick = q('pick');
    var pid = state.selected || defaultPick(m);
    var p = m.people[pid] || m.people.ceo;
    var t = TEAM.filter(function (x) { return x.id === pid; })[0] || TEAM[0];
    if (pick) {
      var stLabel = p.state === 'wait' ? '결재 대기' : (p.state === 'work' ? '작업 중' : '대기');
      var ph = '<div class="o-pick">' +
        '<div class="o-pick-top">' +
          '<span class="o-pick-av"><img src="assets/office/' + t.av + '" alt="" /></span>' +
          '<span class="o-pick-who"><b>' + esc(t.name) + '</b><small>' + esc(t.role) + '</small></span>' +
          '<span class="o-pick-state ' + p.state + '">' + stLabel + '</span>' +
        '</div>' +
        '<div class="o-pick-task">' + esc(p.task) + '</div>' +
        '<div class="o-pick-meta">' + esc(p.meta) + '</div>' +
        (p.pct != null ? '<div class="o-bar"><i style="width:' + p.pct + '%"></i></div>' : '') +
        '<div class="o-pick-recent">최근 · <b>' + esc(p.recent) + '</b></div>' +
        '</div>';
      if (pick.innerHTML !== ph) pick.innerHTML = ph;
    }
    var pt = q('picktime');
    if (pt) pt.textContent = '';

    /* 최근 활동 */
    var acts = q('acts');
    if (acts) {
      var ahtml = m.acts.length ? m.acts.map(function (a) {
        return '<li class="o-act"><span class="em" aria-hidden="true">' + a.em + '</span>' +
          '<span>' + a.html + '<small>' + esc(a.small) + '</small></span></li>';
      }).join('') : '<li class="o-act"><span class="em">·</span><span>아직 기록이 없어요<small>데이터를 읽으면 채워집니다</small></span></li>';
      if (acts.innerHTML !== ahtml) acts.innerHTML = ahtml;
    }
    var at = q('acttime');
    if (at) at.textContent = m.reading ? '읽는 중…' : '';

    /* 장면 아래 칩 */
    var chips = q('chips');
    if (chips) {
      var ch = m.loading ? ['<span class="o-chip"><i class="dot"></i>데이터 읽는 중…</span>'] : [
        '<span class="o-chip"><i class="dot"></i>' + esc(m.chips.cal) + '</span>',
        '<span class="o-chip"><i class="dot" style="background:#22d3ee"></i>' + esc(m.chips.yt) + '</span>',
        '<span class="o-chip"><i class="dot" style="background:#fbbf24"></i>' + esc(m.chips.shorts) + '</span>'
      ];
      if (m.calErr) ch.push('<span class="o-chip err">📅 ' + esc(clip(m.calErr, 42)) + '</span>');
      else if (m.ytErr) ch.push('<span class="o-chip err">📺 ' + esc(clip(m.ytErr, 42)) + '</span>');
      var chh = ch.join('');
      if (chips.innerHTML !== chh) chips.innerHTML = chh;
    }

    /* 캐릭터 상태(말풍선 텍스트·선택 표시·이름표) */
    TEAM.forEach(function (t2) {
      var el = state.host && state.host.querySelector('.o-char[data-id="' + t2.id + '"]');
      if (!el) return;
      var pp = m.people[t2.id] || {};
      el.classList.toggle('selected', state.selected === t2.id);
      var b = el.querySelector('[data-bubble]');
      if (b) b.textContent = bubbleText(t2, pp);
      var label = t2.name + ' · ' + t2.role + ' · ' + (pp.task || '');
      el.setAttribute('aria-label', label);
      el.setAttribute('title', clip(label, 60));
    });

    /* 회의 버튼 */
    var mb = host.querySelector('[data-o="meet"]');
    if (mb) mb.textContent = state.meeting ? '🏃 해산' : '🤝 회의 소집';

    paintTalk();
  }

  function defaultPick(m) {
    if (m.stats.wait > 0) return 'ceo';
    if (m.stats.doing > 0) return 'bori';
    return 'suji';
  }
  function bubbleText(t, p) {
    var s = (p && p.task) || t.say;
    return clip(s, 22);
  }

  /* 누가 말하는 중인지 — 한 번에 한 명(회의 중엔 돌아가며) */
  function paintTalk() {
    if (!state.host) return;
    TEAM.forEach(function (t) {
      var el = state.host.querySelector('.o-char[data-id="' + t.id + '"]');
      if (!el) return;
      var talking = false;
      if (state.meeting) talking = (TEAM[state.speakerIdx % TEAM.length].id === t.id);
      else if (state.selected) talking = (state.selected === t.id);
      el.classList.toggle('talking', talking);
    });
    var legend = state.host.querySelector('.o-legend .hint');
    if (legend) {
      legend.textContent = state.meeting
        ? '회의 중 · ' + TEAM.length + '명 참석 · 중앙 회의실'
        : '캐릭터나 방 이름을 누르면 업무가 보여요';
    }
  }

  /* 선택 */
  function select(id) {
    state.selected = (state.selected === id) ? null : id;
    paint();
    if (state.selected && window.innerWidth < 1080) {
      var pick = state.host.querySelector('[data-o="pick"]');
      if (pick) {
        try { pick.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch (e) { /* ignore */ }
      }
    }
  }
  function clickRoom(id) {
    if (id === 'meeting') { startMeeting(); return; }
    var r = ROOMS.filter(function (x) { return x.id === id; })[0];
    if (r && r.team.length) { state.selected = r.team[0]; paint(); }
    else { go('cal'); }
  }

  /* ══════════════════════════════════════════════════════════
     움직임
     ══════════════════════════════════════════════════════════ */
  function charEl(id) {
    return state.host ? state.host.querySelector('.o-char[data-id="' + id + '"]') : null;
  }
  function setPos(id, x, y, walk) {
    var el = charEl(id);
    if (!el) return;
    el.style.left = x + '%';
    el.style.top = y + '%';
    el.classList.toggle('walk', !!walk);
  }
  function homeOf(id) {
    var t = TEAM.filter(function (x) { return x.id === id; })[0];
    return t ? t.home : null;
  }
  function clearTimers(id) {
    var a = state.away[id];
    if (!a) return;
    (a.timers || []).forEach(clearTimeout);
    state.away[id] = null;
  }
  function walkPath(id, pts, cb) {
    var i = 0;
    var timers = [];
    (state.away[id] = state.away[id] || { timers: [] }).timers = timers;
    function step() {
      if (i >= pts.length) {
        var el = charEl(id);
        if (el) el.classList.remove('walk');
        if (cb) cb();
        return;
      }
      var p = pts[i++];
      setPos(id, p[0], p[1], true);
      timers.push(setTimeout(step, LEG_MS));
    }
    step();
  }
  function sendHome(id, instant) {
    clearTimers(id);
    var h = homeOf(id);
    if (!h) return;
    if (instant) {
      var el = charEl(id);
      if (el) el.classList.remove('walk');
      setPos(id, h[0], h[1], false);
    } else {
      setPos(id, h[0], h[1], true);
      var el2 = charEl(id);
      setTimeout(function () { if (el2) el2.classList.remove('walk'); }, LEG_MS + 120);
    }
  }

  function startTrip(t) {
    var trip = TRIPS[t.id];
    if (!trip || state.away[t.id]) return;
    state.away[t.id] = { timers: [] };
    walkPath(t.id, trip.path, function () {
      var el = charEl(t.id);
      if (el) el.classList.remove('walk');
      var a = state.away[t.id];
      if (!a) return;
      a.timers.push(setTimeout(function () {
        /* 집으로 (역순) */
        var back = trip.path.slice(0, -1).reverse().concat([homeOf(t.id)]);
        walkPath(t.id, back, function () {
          var e2 = charEl(t.id);
          if (e2) e2.classList.remove('walk');
          state.away[t.id] = null;
        });
      }, trip.dwell || 8000));
    });
    if (state.selected === t.id) paintTalk();
  }

  function tick() {
    if (!state.host || state.host.hidden) return;
    if (!state.sim || state.meeting) return;
    if (document.hidden) return;
    var away = TEAM.filter(function (t) { return !!state.away[t.id]; }).length;
    if (away >= MAX_AWAY) return;
    /* 가끔(35%)은 그냥 조용히 */
    if (Math.random() < 0.35) return;
    var pool = TEAM.filter(function (t) { return !state.away[t.id] && TRIPS[t.id]; });
    if (!pool.length) return;
    var pick = pool[Math.floor(Math.random() * pool.length)];
    startTrip(pick);
    /* 아무도 안 나가 있으면 한 명 더(최대 2명) */
    if (away === 0 && Math.random() < 0.45) {
      var pool2 = pool.filter(function (t) { return t.id !== pick.id; });
      if (pool2.length) setTimeout(function () { startTrip(pool2[Math.floor(Math.random() * pool2.length)]); }, 900);
    }
  }

  function startMeeting() {
    state.meeting = true;
    state.selected = null;
    var sc = state.host && state.host.querySelector('.o-scene');
    if (sc) sc.classList.add('meeting');
    TEAM.forEach(function (t, i) {
      clearTimers(t.id);
      state.away[t.id] = { timers: [] };
      var el = charEl(t.id);
      if (el) el.classList.add('walk');
      setTimeout(function () {
        setPos(t.id, MEET_SPOTS[i][0], MEET_SPOTS[i][1], true);
        setTimeout(function (e) {
          var c = charEl(t.id);
          if (c) c.classList.remove('walk');
        }, LEG_MS);
      }, i * 90);
    });
    clearInterval(state.talkTimer);
    state.speakerIdx = 0;
    state.talkTimer = setInterval(function () {
      state.speakerIdx++;
      paintTalk();
    }, 4200);
    paint();
  }
  function endMeeting() {
    state.meeting = false;
    var sc0 = state.host && state.host.querySelector('.o-scene');
    if (sc0) sc0.classList.remove('meeting');
    clearInterval(state.talkTimer);
    state.talkTimer = null;
    TEAM.forEach(function (t) {
      state.away[t.id] = null;
      sendHome(t.id, false);
    });
    paint();
  }
  function toggleMeeting() {
    if (state.meeting) endMeeting(); else startMeeting();
  }

  /* 시뮬레이션 토글 */
  function toggleSim() {
    state.sim = !state.sim;
    savePrefs();
    syncSim();
    if (!state.sim) {
      TEAM.forEach(function (t) { if (state.away[t.id]) sendHome(t.id, false); state.away[t.id] = null; });
    }
  }
  function syncSim() {
    if (!state.host) return;
    var btn = state.host.querySelector('[data-o="sim"]');
    if (btn) btn.setAttribute('aria-checked', state.sim ? 'true' : 'false');
    var dot = state.host.querySelector('[data-o="simdot"]');
    if (dot) dot.classList.toggle('on', state.sim);
    var lab = state.host.querySelector('[data-o="simlab"]');
    if (lab) lab.textContent = state.sim ? '1~2명씩 복도·휴게실을 걷습니다' : '꺼짐 — 모두 제자리에 있습니다';
  }

  function startTimers() {
    clearInterval(state.tickTimer);
    state.tickTimer = setInterval(tick, TICK_MS);
    clearInterval(state.relTimer);
    state.relTimer = setInterval(function () {
      if (!state.host || state.host.hidden) return;
      if (state.model) { state.model.clock = clockLabel(); }
      paint();
    }, 30000);
  }

  /* ══════════════════════════════════════════════════════════
     공개 API
     ══════════════════════════════════════════════════════════ */
  function render(host, raw) {
    if (!host) return;
    if (!host.__built || !host.querySelector('.o-scene')) buildScene(host);
    state.host = host;
    state.model = computeModel(raw);
    paint();
    state.lastPaint = Date.now();
  }

  function summaryLine() {
    var m = state.model;
    if (!m) return TEAM.length + '명 · 업무 관제';
    if (m.loading) return '실데이터 읽는 중…';
    return '오늘 완료 ' + m.stats.done + ' · 진행 ' + m.stats.doing + ' · 결재 ' + m.stats.wait;
  }

  loadPrefs();

  window.PickleOffice = {
    render: render,
    summary: summaryLine,
    meeting: function (on) { if (on) startMeeting(); else endMeeting(); },
    isMeeting: function () { return state.meeting; }
  };
})();
