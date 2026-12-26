/* ──────────────────────────────────────────────────────────────
   duoanime.js — 🎬 『2인 애니』 전용 롱폼 제작소 (?view=duoanime) · v3.12.58 (2026-12-26)
   태블릿 8788 에 배포된 render_duo_anime.py (POST /render-duo-anime · /health feature "duo-anime") 전용 화면.
   ① job.json 붙여넣기 · 파일 불러오기 · 샘플 스키마 원클릭 삽입 + 클라이언트 사이드 스키마 검증
      (scenes[] · sub_cues 병합 거부 경고 · bgm_segments[] · camera/layers/pose_frames/hud/popups 등)
   ② 스키마 요약 가이드 — 카메라 · 2D 트윈 레이어 · 포즈 스왑 · HUD · 팝업 · BGM 크로스페이드 · 대사별 1:1 자막
   ③ 태블릿 8788 duo-anime 라이브 배지 (/health features — tablet-bridge render_status 경유)
   ④ POST /render-duo-anime 실행 — tablet-bridge(duo_anime_start) 중계 또는 직접 터널 토큰(parts.token) 모드
   ⑤ 진행률 폴링(render_job) → 완성 MP4 <video> 미리보기 · 다운로드 · QC/manifest JSON 확인
   · 기존 ?view=longform (엑스의 고백) · ?view=case404 (케이스 404) 는 건드리지 않는다. 상단 채널 탭으로만 서로 오간다.
   ────────────────────────────────────────────────────────────── */
(function () {
  'use strict';

  var CFG = window.PICKLE_ROOM_CONFIG || {};
  var LS_JOB = 'pickle_duoanime_job_v1';
  var LS_MODE = 'pickle_duoanime_mode_v1';
  var LS_LAST = 'pickle_duoanime_last_job_v1';
  var MODES_OK = ['bridge', 'direct'];

  /* ── 샘플 스키마 (형식 예시 — 실제 자산 경로는 태블릿 기준으로 바꿔 넣는다) ── */
  var SAMPLE = {
    version: 1,
    title: 'EP01 2인 애니 파일럿 샘플 (형식 예시)',
    char: 'none',
    loudness: { target_lufs: -14.0, lra: 9, tp_db: -1.0 },
    bgm_duck: { db: -18, attack: 0.15, release: 0.35 },
    bgm_segments: [
      { track: 'xgb_06_modern_daily', start: 0, end: 14, volume_db: -20, fade_in: 0.8, fade_out: 0.8 },
      { track: 'xgb_25_upbeat_montage', start: 13.2, end: 30, volume_db: -20, fade_in: 0.8, fade_out: 0.8 }
    ],
    scenes: [
      {
        id: 'S0-01', speaker: '지훈', text: '야, 방금 집게 힘 셌는데?',
        audio: 'ep01/audio/s0_01.mp3', plate: 'ep01/plates/s0_twoshot.png',
        camera: { keys: [
          { t: 0, z: 1.0, x: 0, y: 0, easing: 'easeOut' },
          { t: 2.2, z: 1.08, x: -14, y: 0, easing: 'linear' }
        ] },
        punch_at: [0.4, 1.8],
        lip_sync: { patch: 'ep01/patches/jihoon_mouth.png', cx: 0.36, cy: 0.42 },
        avoid_boxes: [ { x: 0.05, y: 0.08, w: 0.3, h: 0.34 } ],
        layers: [
          { img: 'ep01/props/coin.png', from: { x: -0.1, y: 0.62 }, to: { x: 0.5, y: 0.56 }, t0: 0.2, dur: 0.45, easing: 'easeOut', bounce: true, bob: 6, exit: { at: 2.4, to: { x: 0.9, y: 0.4 }, dur: 0.3 } }
        ],
        pose_frames: ['ep01/poses/wallet_1.png', 'ep01/poses/wallet_2.png', 'ep01/poses/wallet_3.png'],
        frame_dur: 0.28,
        hud: [ { type: 'countup', label: '총 투입', from: 0, to: 3000, unit: '원', t0: 0.5, t1: 2.0, x: 0.72, y: 0.12 } ],
        popups: [ { type: 'receipt', title: '영수증', t0: 1.4, t1: 2.6, x: 0.64, y: 0.2, w: 0.26 } ]
      },
      {
        id: 'S0-02', speaker: '태우', text: '어… 이거 뭐야, 세 개나 뽑혔어.',
        audio: 'ep01/audio/s0_02.mp3', plate: 'ep01/plates/s0_taewoo.png',
        camera: { keys: [
          { t: 0, z: 1.02, x: 0, y: 0, easing: 'easeInOut' },
          { t: 2.6, z: 1.12, x: 18, y: -4, easing: 'linear' }
        ] },
        punch_at: [1.2],
        lip_sync: { patch: 'ep01/patches/taewoo_mouth.png', cx: 0.64, cy: 0.42 },
        avoid_boxes: [ { x: 0.6, y: 0.06, w: 0.34, h: 0.3 } ],
        pose_frames: ['ep01/poses/surprise_1.png', 'ep01/poses/surprise_2.png'],
        frame_dur: 0.24,
        hud: [ { type: 'counter', label: '리셀가', value: 150000, unit: '원', x: 0.08, y: 0.12 } ],
        popups: [ { type: 'kakao', title: '엄마', text: '뭐 산 거야?', t0: 1.8, t1: 3.2, x: 0.06, y: 0.2, w: 0.28 } ]
      }
    ]
  };

  var HUD_TYPES = ['counter', 'countup', 'countdown', 'slot', 'text'];
  var POPUP_TYPES = ['kakao', 'sms', 'receipt'];

  var root = null;
  var S = {
    mode: 'bridge',        /* bridge | direct */
    renderUrl: '',         /* render_status 가 준 태블릿 8788 터널 주소 */
    tablet: null,          /* 마지막 render_status 응답 */
    job: null,             /* { id, key, video, via, startedAt } */
    polling: null,
    status: null,          /* 마지막 render_job 응답 */
    fileName: '',
    text: ''
  };
  var validateTimer = null;

  /* ── 유틸 ─────────────────────────────────────────────────── */
  function el(id) { return root ? root.querySelector('#' + id) : null; }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function toast(msg) {
    var t = root && root.querySelector('.da-toast');
    if (!t) return;
    t.textContent = msg;
    t.dataset.on = '1';
    clearTimeout(t._t);
    t._t = setTimeout(function () { t.dataset.on = '0'; }, 3200);
  }
  function tryGet(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function trySet(key, val) { try { localStorage.setItem(key, val); } catch (e) { /* ignore */ } }
  function isArr(x) { return Object.prototype.toString.call(x) === '[object Array]'; }
  function isObj(x) { return !!x && typeof x === 'object' && !isArr(x); }
  function fmtDur(sec) {
    var s = Math.max(0, Math.round(Number(sec) || 0));
    return Math.floor(s / 60) + ':' + ('0' + (s % 60)).slice(-2);
  }
  function shortTitle(job) {
    var t = job && (job.title || job.episode || job.id);
    return t ? String(t).slice(0, 60) : '2인 애니';
  }

  /* ── 상태 저장 ────────────────────────────────────────────── */
  function saveJobText() {
    var ta = el('daJobText');
    if (ta) trySet(LS_JOB, ta.value);
  }
  function loadJobText() {
    var raw = tryGet(LS_JOB);
    if (raw) { S.text = raw; return raw; }
    return '';
  }
  function loadMode() {
    var m = tryGet(LS_MODE) || 'bridge';
    S.mode = MODES_OK.indexOf(m) >= 0 ? m : 'bridge';
  }
  function saveMode() { trySet(LS_MODE, S.mode); }

  /* ── 클라이언트 스키마 검증 ───────────────────────────────── */
  function validate(raw) {
    var res = { ok: false, errors: [], warnings: [], stats: {}, job: null, empty: true };
    var text = String(raw == null ? '' : raw).trim();
    if (!text) { res.warnings.push('job.json 이 비어 있습니다. 붙여넣거나 「🧪 샘플 스키마 삽입」을 누르세요.'); return res; }
    res.empty = false;
    var job;
    try { job = JSON.parse(text); }
    catch (e) { res.errors.push('JSON 파싱 실패: ' + (e && e.message ? e.message : e)); return res; }
    if (!isObj(job)) { res.errors.push('최상위는 JSON 객체({ ... })여야 합니다.'); return res; }
    res.job = job;

    var scenes = job.scenes;
    var i, sc;
    var st = { scenes: 0, lines: 0, layers: 0, pose: 0, hud: 0, popups: 0, bgm: 0, cam: 0, lip: 0, avoid: 0 };
    if (!isArr(scenes) || !scenes.length) {
      res.errors.push('scenes[] 가 없거나 비어 있습니다 — 대사별 장면 배열이 필요합니다.');
    } else {
      st.scenes = scenes.length;
      for (i = 0; i < scenes.length; i++) {
        sc = scenes[i];
        var tag = 'scenes[' + i + ']' + (sc && sc.id ? ' (' + sc.id + ')' : '');
        if (!isObj(sc)) { res.errors.push(tag + ': 객체가 아닙니다.'); continue; }
        if (sc.text) st.lines++;
        if (!sc.id) res.warnings.push(tag + ': id 가 없습니다 — 로그에서 장면을 찾기 어려워집니다.');
        if (!sc.text) res.warnings.push(tag + ': text(자막 원문)가 비어 있습니다 — 대사별 1:1 자막이 들어가지 않습니다.');
        if (!sc.audio) res.warnings.push(tag + ': audio(대사별 개별 mp3)가 없습니다 — 대사별 1:1 자막·립싱크가 어긋날 수 있습니다.');
        if (!sc.plate) res.warnings.push(tag + ': plate(배경 플레이트)가 없습니다.');
        if (sc.sub_cues) {
          res.errors.push(tag + ': sub_cues 병합은 렌더러·서버 양쪽에서 거부됩니다 — 대사별 1:1 자막만 허용(장면을 나누세요).');
        }
        if (isObj(sc.camera)) {
          var keys = sc.camera.keys;
          if (isArr(keys) && keys.length) {
            st.cam++;
            for (var k = 0; k < keys.length; k++) {
              var ck = keys[k];
              if (!isObj(ck)) continue;
              if (typeof ck.z !== 'number' && typeof ck.x !== 'number' && typeof ck.y !== 'number') {
                res.warnings.push(tag + ': camera.keys[' + k + '] 에 z/x/y 중 숫자가 없습니다.');
              }
            }
          } else {
            res.warnings.push(tag + ': camera.keys 가 비어 있습니다 (z/x/y/easing 키프레임).');
          }
        }
        if (isObj(sc.lip_sync)) {
          st.lip++;
          if (!sc.lip_sync.patch) res.warnings.push(tag + ': lip_sync.patch(입 패치)가 없습니다.');
          if (typeof sc.lip_sync.cx !== 'number' || typeof sc.lip_sync.cy !== 'number') {
            res.warnings.push(tag + ': lip_sync.cx · cy(패치 중심 좌표)가 숫자가 아닙니다.');
          }
        }
        if (isArr(sc.layers) && sc.layers.length) {
          st.layers += sc.layers.length;
          for (var l = 0; l < sc.layers.length; l++) {
            var ly = sc.layers[l];
            if (!isObj(ly)) continue;
            if (!isObj(ly.from) || !isObj(ly.to)) res.warnings.push(tag + ': layers[' + l + '] 에 from/to 좌표가 없습니다 (2D 트윈 슬라이드).');
            if (typeof ly.dur !== 'number') res.warnings.push(tag + ': layers[' + l + '] 에 dur(초)가 없습니다.');
          }
        }
        var pf = sc.pose_frames || sc.pose_frames_list;
        if (isArr(pf) && pf.length) {
          st.pose++;
          if (pf.length < 2 || pf.length > 3) res.warnings.push(tag + ': pose_frames 는 2~3장 스왑을 권장합니다 (현재 ' + pf.length + '장).');
          var fd = typeof sc.frame_dur === 'number' ? sc.frame_dur : (typeof sc.pose_frame_dur === 'number' ? sc.pose_frame_dur : null);
          if (fd == null) res.warnings.push(tag + ': frame_dur(0.2~0.3초)가 없습니다.');
          else if (fd < 0.15 || fd > 0.4) res.warnings.push(tag + ': frame_dur=' + fd + 's — 0.2~0.3초 권장 범위를 벗어났습니다.');
        }
        if (isArr(sc.hud) && sc.hud.length) {
          st.hud += sc.hud.length;
          for (var h = 0; h < sc.hud.length; h++) {
            var hd = sc.hud[h];
            if (isObj(hd) && hd.type && HUD_TYPES.indexOf(String(hd.type)) < 0) {
              res.warnings.push(tag + ': hud[' + h + '].type "' + String(hd.type).slice(0, 20) + '" — counter/countup/countdown/slot/text 중 하나여야 합니다.');
            }
          }
        }
        if (isArr(sc.popups) && sc.popups.length) {
          st.popups += sc.popups.length;
          for (var p = 0; p < sc.popups.length; p++) {
            var pp = sc.popups[p];
            if (isObj(pp) && pp.type && POPUP_TYPES.indexOf(String(pp.type)) < 0) {
              res.warnings.push(tag + ': popups[' + p + '].type "' + String(pp.type).slice(0, 20) + '" — kakao/sms/receipt 중 하나여야 합니다.');
            }
          }
        }
        if (isArr(sc.avoid_boxes)) st.avoid += sc.avoid_boxes.length;
      }
    }

    if (job.sub_cues) {
      res.errors.push('최상위 sub_cues 병합은 렌더러·서버 양쪽에서 거부됩니다 — 대사별 1:1 자막(scenes[].text)만 쓰세요.');
    }

    var segs = job.bgm_segments;
    if (segs != null) {
      if (!isArr(segs)) {
        res.errors.push('bgm_segments 는 배열([{track,start,end,volume_db,fade_in,fade_out}])이어야 합니다.');
      } else {
        st.bgm = segs.length;
        for (var b = 0; b < segs.length; b++) {
          var sg = segs[b];
          if (!isObj(sg)) { res.warnings.push('bgm_segments[' + b + ']: 객체가 아닙니다.'); continue; }
          if (!sg.track) res.warnings.push('bgm_segments[' + b + ']: track 이 없습니다.');
          if (typeof sg.start !== 'number' || typeof sg.end !== 'number') res.warnings.push('bgm_segments[' + b + ']: start·end(초)가 숫자가 아닙니다.');
          else if (sg.end <= sg.start) res.warnings.push('bgm_segments[' + b + ']: end(' + sg.end + ')가 start(' + sg.start + ')보다 작거나 같습니다.');
        }
        /* 겹치는 구간 = 크로스페이드 — fade 가 없으면 경고 */
        for (var q = 1; q < segs.length; q++) {
          var a = segs[q - 1], c = segs[q];
          if (!isObj(a) || !isObj(c) || typeof a.end !== 'number' || typeof c.start !== 'number') continue;
          if (c.start < a.end - 0.001) {
            if (!(Number(a.fade_out) > 0) || !(Number(c.fade_in) > 0)) {
              res.warnings.push('bgm_segments[' + (q - 1) + '→' + q + '] 구간이 겹치는데 fade_in/fade_out 이 0입니다 — 크로스페이드가 딱 끊길 수 있습니다.');
            }
          }
        }
      }
    }

    if (job.layers != null && isArr(job.layers)) st.layers += job.layers.length;
    if (job.pose_frames != null && isArr(job.pose_frames)) st.pose += job.pose_frames.length;
    if (job.hud != null && isArr(job.hud)) st.hud += job.hud.length;
    if (job.popups != null && isArr(job.popups)) st.popups += job.popups.length;

    if (job.char != null && String(job.char) !== 'none') {
      res.warnings.push('char="' + String(job.char).slice(0, 24) + '" — 플레이트/레이어 방식이면 char는 "none"(기본값)을 권장합니다. 내장 캐릭터가 자동 합성될 수 있습니다.');
    }
    if (job.loudness != null && !isObj(job.loudness)) res.warnings.push('loudness 는 객체({target_lufs, lra, tp_db})여야 합니다.');
    if (job.bgm_duck != null && !isObj(job.bgm_duck)) res.warnings.push('bgm_duck 는 객체여야 합니다.');

    res.stats = st;
    res.ok = res.errors.length === 0;
    return res;
  }

  function renderValidation(res) {
    var box = el('daValidate');
    if (!box) return;
    var state = res.errors.length ? 'err' : (res.warnings.length ? 'warn' : (res.empty ? 'warn' : 'ok'));
    box.dataset.state = state;
    var st = res.stats || {};
    var statsHtml = '';
    if (!res.empty) {
      function chip(label, n) { return '<span class="da-vstat' + (n ? '' : ' zero') + '">' + label + ' <b>' + (n || 0) + '</b></span>'; }
      statsHtml = '<div class="da-vstats">' +
        chip('🎬 scenes', st.scenes) + chip('💬 대사', st.lines) + chip('🎥 camera', st.cam) + chip('🖼 layers', st.layers) +
        chip('🔁 pose', st.pose) + chip('🔢 HUD', st.hud) + chip('💬 popups', st.popups) + chip('🎵 BGM seg', st.bgm) +
        chip('👄 lip', st.lip) + chip('🙈 avoid', st.avoid) + '</div>';
    }
    var items = [];
    res.errors.forEach(function (m) { items.push('<li class="da-vitem err">⛔ ' + esc(m) + '</li>'); });
    res.warnings.forEach(function (m) { items.push('<li class="da-vitem warn">⚠️ ' + esc(m) + '</li>'); });
    var head;
    if (res.empty) head = '<div class="da-vhead warn">⚠️ job.json 을 넣어 주세요</div>';
    else if (res.errors.length) head = '<div class="da-vhead err">⛔ 검증 실패 — 오류 ' + res.errors.length + '건 · 경고 ' + res.warnings.length + '건 (오류를 고쳐야 렌더할 수 있습니다)</div>';
    else if (res.warnings.length) head = '<div class="da-vhead warn">⚠️ 형식은 통과 — 경고 ' + res.warnings.length + '건 (확인 후 렌더하세요)</div>';
    else head = '<div class="da-vhead ok">✅ 스키마 검증 통과 — 오류 0 · 경고 0</div>';
    box.innerHTML = head + statsHtml +
      (items.length ? '<ul class="da-vlist">' + items.join('') + '</ul>' : '') +
      (!res.empty && res.ok && !res.warnings.length ? '<ul class="da-vlist"><li class="da-vitem ok">✅ scenes[] · camera · layers · pose_frames · hud · popups · bgm_segments · 대사별 1:1 자막 조건 모두 확인</li></ul>' : '');
    var ta = el('daJobText');
    if (ta) ta.classList.toggle('bad', !!(res.errors.length));
    var btn = el('daRunBtn');
    if (btn && !S.job) btn.disabled = !res.ok;
  }

  function currentValidation() {
    var ta = el('daJobText');
    var res = validate(ta ? ta.value : '');
    renderValidation(res);
    return res;
  }

  /* ── 화면 마크업 ──────────────────────────────────────────── */
  function guideHtml() {
    var g = [
      ['scenes[]', '장면 = 대사 1줄. <em>id · speaker · text · audio</em>(대사별 개별 mp3, 뒤 0.08s 텀) · <em>plate</em>(배경 플레이트) · <em>camera{keys[{t,z,x,y,easing}]}</em> · <em>punch_at[]</em> · <em>lip_sync{patch,cx,cy}</em> · <em>avoid_boxes[]</em>'],
      ['🎥 camera', '키프레임마다 <em>z</em>(확대) · <em>x/y</em>(이동) · <em>easing</em>. 장면마다 카메라를 걸어 최장 정지 0.5초 이하 리듬을 만든다.'],
      ['🖼 layers[] (2D 트윈)', '<em>from → to</em> 좌표 · <em>dur</em> · <em>easing</em> · <em>bounce</em> · <em>bob</em> · <em>exit</em> — 동전·지갑·카드·휴대폰 슬라이드, 인물 입·퇴장.'],
      ['🔁 pose_frames[]', '2~3장 키프레임 스왑 · <em>frame_dur 0.2~0.3s</em> — 손 들기 · 집게 낙하 · 가리키기 · 당황.'],
      ['🔢 hud[]', '<em>counter</em> / <em>countup</em> / <em>countdown</em> / <em>slot</em> / <em>text</em> — 잔액·누적 금액·뽑기 카운터를 코드로 그린다.'],
      ['💬 popups[]', '<em>kakao</em> / <em>sms</em> / <em>receipt</em> — 얼굴 <em>avoid_boxes</em> 와 HUD 자리·플레이트 에지를 자동 회피.'],
      ['🎵 bgm_segments[]', '<em>track · start · end · volume_db · fade_in · fade_out</em> — 구간이 겹치면 크로스페이드. <em>bgm_duck</em> · <em>loudness</em>(−14 LUFS · TP −1.0 dBTP). AI BGM 36곡 사용.'],
      ['char', '기본값 <em>"none"</em> — 플레이트/레이어 방식일 때 내장 캐릭터 자동 합성 금지.'],
      ['자막 (1:1)', '대사별 1:1 자막만 허용 — <em>sub_cues</em> 병합은 렌더러·서버 양쪽에서 거부. 흰 글씨 + 검정 외곽선 + 하단 14% 암부 그라데이션(underline 화자 태그 없음).']
    ];
    return g.map(function (x) {
      return '<div class="da-gitem"><div class="k">' + x[0] + '</div><div class="v">' + x[1] + '</div></div>';
    }).join('');
  }

  function build() {
    root = document.createElement('div');
    root.className = 'da-shell';
    root.id = 'duoAnimeView';
    root.hidden = true;
    root.innerHTML =
      '<header class="da-top">' +
        '<button type="button" class="da-back" data-da="close">← 나가기</button>' +
        '<span class="da-branddot" aria-hidden="true"></span>' +
        '<h2>🎬 롱폼 제작소 · 2인 애니</h2>' +
        '<span class="da-sub">render_duo_anime.py · POST /render-duo-anime</span>' +
        '<span class="da-spacer"></span>' +
        '<div class="da-badges">' +
          '<span class="da-pill" id="daTablet" data-state="none">● 태블릿 확인 중…</span>' +
          '<span class="da-pill amber">v' + esc(CFG.appVersion || '3.12.58') + '</span>' +
        '</div>' +
      '</header>' +
      '<div class="da-scroll">' +
        '<div class="da-wrap">' +
          '<div class="da-chtabs" role="tablist" aria-label="롱폼 제작소 채널 전환">' +
            '<button type="button" class="da-chtab" role="tab" aria-selected="false" data-da="tabLongform">🗣️ 엑스의 고백 <span class="sub">?view=longform</span></button>' +
            '<button type="button" class="da-chtab" role="tab" aria-selected="false" data-da="tabCase404">🕵️ 케이스 404 <span class="sub">?view=case404</span></button>' +
            '<button type="button" class="da-chtab active" role="tab" aria-selected="true" aria-current="page" data-da="tabDuoAnime">🎬 2인 애니 <span class="sub">?view=duoanime</span></button>' +
            '<span class="da-chtab-note">← 상단 탭으로 채널 전환 (주소 ?view=duoanime 직행 가능)</span>' +
          '</div>' +
          '<div class="da-rulebar">' +
            '<div class="da-rulechips">' +
              '<span class="da-rchip">2인 리미티드 애니 전용 · render_duo_anime.py</span>' +
              '<span class="da-rchip">24fps · 2D 트윈 · 포즈 스왑 · HUD · 팝업</span>' +
              '<span class="da-rchip">AI BGM 36곡 · 크로스페이드</span>' +
              '<span class="da-rchip">대사별 1:1 자막</span>' +
              '<span class="da-rchip ban">sub_cues 병합 거부</span>' +
              '<span class="da-rchip ban">render_longform.py 무수정</span>' +
            '</div>' +
            '<a class="da-rulelink" href="https://tae2-sudo.github.io/pickle-meeting-room/?view=duoanime" target="_blank" rel="noopener">↗ 이 화면 직행 주소</a>' +
          '</div>' +
          '<div class="da-grid">' +
            /* 왼쪽 열 */
            '<div class="da-col">' +
              '<section class="da-card" aria-label="job.json 입력 · 스키마 검증">' +
                '<h2>📥 job.json 넣기 · 스키마 검증 <span class="da-meta">붙여넣기 / 파일 / 샘플 원클릭</span></h2>' +
                '<textarea class="da-jobtext" id="daJobText" spellcheck="false" wrap="off" ' +
                  'placeholder="태블릿 8788 POST /render-duo-anime 에 보낼 job.json 전체를 붙여넣으세요.\\n비어 있으면 「🧪 샘플 스키마 삽입」으로 형식을 먼저 볼 수 있습니다."></textarea>' +
                '<div class="da-row">' +
                  '<button type="button" class="da-btn" data-da="loadFile">📂 파일 불러오기</button>' +
                  '<button type="button" class="da-btn sub" data-da="insertSample">🧪 샘플 스키마 삽입</button>' +
                  '<button type="button" class="da-btn ghost" data-da="formatJson">🧹 정리(포맷)</button>' +
                  '<button type="button" class="da-btn ghost" data-da="clearJob">비우기</button>' +
                  '<span class="da-fileinfo" id="daFileInfo"></span>' +
                '</div>' +
                '<input type="file" id="daFile" accept="application/json,.json" hidden />' +
                '<div class="da-validate" id="daValidate" data-state="warn"></div>' +
                '<p class="da-hint">검증은 브라우저에서 먼저 하는 사전 점검입니다 — 최종 판정은 태블릿 8788 <code>/render-duo-anime</code> 이 합니다. 실제 렌더 전에는 샘플이 아니라 그 편의 진짜 job.json(태블릿 경로 기준)을 넣으세요.</p>' +
              '</section>' +
              '<section class="da-card" aria-label="2인 애니 스키마 요약 가이드">' +
                '<h2>📐 스키마 요약 가이드 <span class="da-meta">render_duo_anime.py v1.x · 필드 이름은 보고 기준</span></h2>' +
                '<div class="da-guide">' + guideHtml() + '</div>' +
              '</section>' +
            '</div>' +
            /* 오른쪽 열 */
            '<div class="da-col">' +
              '<section class="da-card" aria-label="태블릿 8788 render-duo-anime 실행">' +
                '<h2>🚀 태블릿 8788 렌더 · POST /render-duo-anime <span class="da-meta">duo-anime 기능 라이브 확인</span></h2>' +
                '<div class="da-tabletline">' +
                  '<span class="da-pill" id="daTablet2" data-state="none">● 태블릿 확인 중…</span>' +
                  '<span class="da-detail" id="daTabletDetail"></span>' +
                  '<button type="button" class="da-mini" data-da="refreshTablet">↻ 다시 확인</button>' +
                '</div>' +
                '<div class="da-modes" id="daModes">' +
                  '<label class="da-mode"><input type="radio" name="daMode" value="bridge" checked />' +
                    '<span><span class="t">🌉 tablet-bridge 중계 (기본)</span><div class="d">브라우저에 태블릿 토큰 없이 <code>duo_anime_start</code> 로 중계합니다. Edge Function 배포(v1.3.2+)가 필요합니다.</div></span></label>' +
                  '<label class="da-mode"><input type="radio" name="daMode" value="direct" />' +
                    '<span><span class="t">🔑 직접 호출 (태블릿 토큰 모드)</span><div class="d">브라우저에 저장된 <code>parts.token</code> 으로 태블릿 8788 <code>/render-duo-anime</code> 을 바로 부릅니다. <span id="daTokenHint"></span></div></span></label>' +
                '</div>' +
                '<div class="da-btnrow">' +
                  '<button type="button" class="da-btn primary" id="daRunBtn" data-da="run">🎬 태블릿에서 렌더 시작</button>' +
                '</div>' +
                '<div class="da-progress">' +
                  '<div class="da-barwrap"><div class="da-bar" id="daBar"></div></div>' +
                  '<div class="da-stage" id="daStage">job.json 을 넣고 검증을 통과하면 렌더할 수 있습니다.</div>' +
                '</div>' +
                '<div class="da-result" id="daResult" hidden>' +
                  '<video class="da-video" id="daVideo" controls playsinline preload="metadata"></video>' +
                  '<div class="da-resrow">' +
                    '<a class="da-dl" id="daDownload" href="#" download="duo_anime.mp4">⬇️ 완성 MP4 다운로드</a>' +
                    '<button type="button" class="da-btn sub" data-da="metaModal">🔎 QC/manifest JSON 보기</button>' +
                    '<button type="button" class="da-btn ghost" data-da="reloadVideo">↻ 영상 다시 불러오기</button>' +
                  '</div>' +
                  '<div class="da-resmeta" id="daResMeta"></div>' +
                  '<pre class="da-logtail" id="daLogTail"></pre>' +
                '</div>' +
              '</section>' +
              '<section class="da-card" aria-label="사용 순서">' +
                '<h2>🧭 사용 순서 <span class="da-meta">4단계</span></h2>' +
                '<div class="da-guide">' +
                  '<div class="da-gitem"><div class="k">① job.json 넣기</div><div class="v">위 왼쪽 칸에 붙여넣거나 <em>📂 파일 불러오기</em>. 형식은 <em>🧪 샘플 스키마 삽입</em>으로 확인.</div></div>' +
                  '<div class="da-gitem"><div class="k">② 스키마 검증</div><div class="v">오류(⛔)가 0건이어야 실행됩니다. 경고(⚠️)는 확인 후 진행. <em>sub_cues 병합</em>은 오류로 막힙니다.</div></div>' +
                  '<div class="da-gitem"><div class="k">③ 🎬 태블릿에서 렌더 시작</div><div class="v">중계 또는 직접 모드로 <em>POST /render-duo-anime</em> — 진행률은 <em>render_job</em> 폴링.</div></div>' +
                  '<div class="da-gitem"><div class="k">④ 결과 확인</div><div class="v">완성 MP4 <em>&lt;video&gt;</em> 미리보기 · ⬇️ 다운로드 · 🔎 QC/manifest JSON 확인.</div></div>' +
                '</div>' +
              '</section>' +
            '</div>' +
          '</div>' +
        '</div>' +
      '</div>' +
      '<div class="da-modal" id="daModal" hidden role="dialog" aria-modal="true" aria-labelledby="daModalTitle">' +
        '<div class="da-modal-box" id="daModalBox"></div>' +
      '</div>' +
      '<div class="da-toast" id="daToast" role="status" aria-live="polite"></div>';
    document.body.appendChild(root);
    bind();
  }

  /* ── 태블릿 8788 상태 — tablet-bridge render_status ─────────── */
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
    ['daTablet', 'daTablet2'].forEach(function (id) {
      var p = el(id);
      if (!p) return;
      p.dataset.state = state;
      p.textContent = text;
    });
  }
  function tabletDetail() {
    var detail = el('daTabletDetail');
    if (!detail) return;
    var j = S.tablet || {};
    var feats = isArr(j.features) ? j.features : [];
    var hasDuo = feats.indexOf('duo-anime') >= 0;
    var eng = j.engine && j.engine.files ? j.engine.files['render_duo_anime.py'] : null;
    detail.textContent = 'duo-anime ' + (hasDuo ? '✓' : '—') + ' · render_duo_anime.py ' + (eng ? '✓' : '—') +
      ' · 대기 ' + (j.queue || 0) + ' · 누적 완료 ' + ((j.jobs && j.jobs.done) || 0);
  }
  function tabletStatus() {
    setTabletPills('none', '● 태블릿 확인 중…');
    var detail = el('daTabletDetail');
    if (detail) detail.textContent = '';
    return fetch(bridgeUrl() + '?action=render_status', { headers: bridgeHeaders(), cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        j = j || {};
        S.tablet = j;
        S.renderUrl = j.url || '';
        var feats = isArr(j.features) ? j.features : [];
        var hasDuo = feats.indexOf('duo-anime') >= 0;
        if (j.available) {
          var busy = !!j.busy;
          var ver = j.version ? String(j.version).replace(/^v/i, '') : '';
          setTabletPills(busy ? 'busy' : (hasDuo ? 'ok' : 'warn'),
            '● 태블릿 8788 ' + (busy ? '렌더 중' : '온라인') + (ver ? ' · v' + ver : '') + (j.queue ? ' · 대기 ' + j.queue : '') + (hasDuo ? ' · duo-anime ✓' : ' · duo-anime 없음'));
        } else {
          setTabletPills('off', '● 태블릿 8788 오프라인');
          if (detail) detail.textContent = j.reason || j.message || 'render_status: available=false';
        }
        tabletDetail();
        updateTokenHint();
        return j;
      })
      .catch(function () {
        S.tablet = null;
        setTabletPills('off', '● 태블릿 8788 연결 실패');
        if (detail) detail.textContent = 'tablet-bridge render_status 호출 실패';
        updateTokenHint();
        return null;
      });
  }
  function token() { return String(tryGet('parts.token') || '').trim(); }
  function updateTokenHint() {
    var h = el('daTokenHint');
    if (!h) return;
    h.textContent = token() ? '(parts.token 있음 ✓)' : '(parts.token 없음 — 직접 모드 불가)';
  }

  /* ── 진행률·결과 ──────────────────────────────────────────── */
  function setProgress(p, stage, isErr) {
    var bar = el('daBar');
    var st = el('daStage');
    if (bar) bar.style.width = Math.max(0, Math.min(100, Number(p) || 0)) + '%';
    if (st && stage != null) {
      st.textContent = stage;
      st.classList.toggle('err', !!isErr);
    }
  }
  function showResult(status) {
    if (!S.job) return;
    var box = el('daResult');
    var v = el('daVideo');
    var video = S.job.video || (status && (status.bridgeVideoUrl || status.videoUrl)) || '';
    if (box) box.hidden = false;
    if (v && video) {
      if (v.src !== video) { v.src = video; try { v.load(); } catch (e) { /* ignore */ } }
    }
    var dl = el('daDownload');
    if (dl) {
      dl.href = video || '#';
      dl.setAttribute('download', (shortTitle(S.job.job || {}) || 'duo_anime').replace(/[\\/:*?"<>|]/g, '_') + '.mp4');
    }
    var meta = el('daResMeta');
    if (meta) {
      var m = status || {};
      var bits = [];
      bits.push('job <b>' + esc(S.job.id) + '</b>');
      bits.push('경로 ' + esc(S.job.via === 'direct' ? '직접 호출' : 'tablet-bridge 중계'));
      if (m.status) bits.push('상태 ' + esc(m.status));
      if (m.size) bits.push('크기 ' + (Number(m.size) / 1048576).toFixed(1) + ' MB');
      if (m.duration || m.seconds) bits.push('길이 ' + fmtDur(m.duration || m.seconds));
      var took = S.job.startedAt ? Math.max(0, Math.round((Date.now() - S.job.startedAt) / 1000)) : 0;
      if (took) bits.push('경과 ' + fmtDur(took));
      meta.innerHTML = bits.join(' · ');
    }
    var lt = el('daLogTail');
    if (lt) {
      var lines = status && isArr(status.log_tail) ? status.log_tail : [];
      lt.textContent = lines.length ? lines.slice(-12).join('\n') : '로그 요약이 없습니다.';
      lt.style.display = lines.length ? '' : 'none';
    }
  }
  function statusIsDone(j) { return j && j.status === 'done'; }
  function statusIsError(j) { return j && j.status === 'error'; }

  function applyStatus(j, doneVideoUrl) {
    S.status = j || {};
    var st = j.status || 'unknown';
    var p = Number(j.progress) || 3;
    setProgress(p, j.stage || (st === 'done' ? '완료' : '렌더 중…'));
    if (st === 'done') {
      setProgress(100, '완료 — 아래에서 미리보기·다운로드하세요.');
      S.job.video = doneVideoUrl || j.bridgeVideoUrl || j.videoUrl || S.job.video;
      showResult(j);
      enableRun(true);
      tabletStatus();
      return true;
    }
    if (st === 'error') {
      setProgress(p, '오류: ' + (j.error || '렌더 실패'), true);
      var lt = el('daLogTail');
      if (lt && isArr(j.log_tail) && j.log_tail.length) {
        lt.textContent = j.log_tail.slice(-12).join('\n');
        lt.style.display = '';
        var box = el('daResult');
        if (box) box.hidden = false;
      }
      enableRun(true);
      tabletStatus();
      return true;
    }
    return false;
  }

  function poll() {
    if (!S.job) return;
    clearTimeout(S.polling);
    var id = S.job.id;
    if (S.job.via === 'direct') {
      var base = S.renderUrl;
      if (!base) { setProgress(0, '태블릿 주소가 없습니다 — ↻ 다시 확인을 누르세요.', true); enableRun(true); return; }
      fetch(base + '/status/' + encodeURIComponent(id), { headers: { 'X-Tablet-Token': token() }, cache: 'no-store' })
        .then(function (r) { return r.json().then(function (j) { return { status: r.status, j: j }; }); })
        .then(function (x) {
          var j = x.j || {};
          if (x.status === 401 || x.status === 403) { setProgress(0, '오류: 태블릿 토큰 거부 (parts.token)', true); enableRun(true); return; }
          if (!j.ok && j.status === undefined) { S.polling = setTimeout(poll, 4000); return; }
          var vid = base + '/output/' + encodeURIComponent(id) + '.mp4' + (S.job.key ? ('?k=' + encodeURIComponent(S.job.key)) : '');
          if (!applyStatus(j, vid)) S.polling = setTimeout(poll, 3000);
        })
        .catch(function () { S.polling = setTimeout(poll, 5000); });
      return;
    }
    fetch(bridgeUrl() + '?action=render_job&id=' + encodeURIComponent(id), { headers: bridgeHeaders(), cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        j = j || {};
        if (!j.ok && j.status === 'unknown') { S.polling = setTimeout(poll, 4000); return; }
        if (!applyStatus(j, j.bridgeVideoUrl || j.videoUrl)) S.polling = setTimeout(poll, 3000);
      })
      .catch(function () { S.polling = setTimeout(poll, 5000); });
  }

  function enableRun(on) {
    var btn = el('daRunBtn');
    if (btn) btn.disabled = !on;
  }

  /* ── 렌더 시작 ────────────────────────────────────────────── */
  function run() {
    if (S.job) { toast('이미 렌더 중입니다 — 끝나거나 오류가 난 뒤 다시 시작하세요.'); return; }
    var res = currentValidation();
    if (res.empty) { toast('먼저 job.json 을 넣어 주세요.'); return; }
    if (!res.ok) {
      toast('스키마 오류 ' + res.errors.length + '건 — 오류를 고쳐야 렌더할 수 있습니다.');
      var v = el('daValidate'); if (v && v.scrollIntoView) v.scrollIntoView({ block: 'nearest' });
      return;
    }
    if (res.warnings.length && !window.confirm('스키마 경고 ' + res.warnings.length + '건이 있습니다.\n그래도 태블릿 8788 에 렌더를 걸까요?')) return;
    var job = res.job;
    saveJobText();
    S.job = null;
    S.status = null;
    enableRun(false);
    var box = el('daResult'); if (box) box.hidden = true;
    var v = el('daVideo'); if (v) { try { v.pause(); } catch (e) { /* ignore */ } v.removeAttribute('src'); }
    setProgress(2, '태블릿에 작업을 걸고 있습니다…');
    if (String(job.char == null ? 'none' : job.char) === 'none' && !job.char) job.char = 'none';
    if (S.mode === 'direct') startDirect(job); else startBridge(job);
  }

  function onJobStarted(jobId, key, vias, videoUrl) {
    S.job = { id: jobId, key: key || '', via: vias, video: videoUrl || '', startedAt: Date.now(), job: (currentValidation().job || {}) };
    trySet(LS_LAST, JSON.stringify({ id: jobId, key: key || '', via: vias, at: Date.now() }));
    setProgress(5, '렌더 시작 — 장면 조립·자막·BGM 을 처리합니다…');
    poll();
  }

  function startBridge(job) {
    fetch(bridgeUrl() + '?action=duo_anime_start', {
      method: 'POST', headers: bridgeHeaders(),
      body: JSON.stringify({ action: 'duo_anime_start', job: job, origin: 'pickle-meeting-room' })
    })
      .then(function (r) { return r.json().then(function (j) { return { status: r.status, j: j || {} }; }); })
      .then(function (x) {
        var j = x.j;
        if (!j.ok || !j.jobId) {
          enableRun(true);
          if (j.error === 'unknown_action') {
            setProgress(0, '중계 실패: tablet-bridge 에 duo_anime_start 가 아직 배포되지 않았습니다 (Edge Function v1.3.2+ 배포 필요). 직접 호출(태블릿 토큰) 모드로 다시 시도하거나 잠시 후 ↻ 다시 확인을 누르세요.', true);
          } else if (x.status === 401 || j.error === 'unauthorized') {
            setProgress(0, '중계 실패: 앱 접근 키(x-app-key)가 필요합니다 — 설정 → 보안의 접근 키를 확인하세요.', true);
          } else {
            setProgress(0, '렌더를 걸지 못했습니다: ' + (j.message || j.error || ('HTTP ' + x.status)), true);
          }
          toast('태블릿 렌더 실패 — 상태를 확인하세요.');
          return;
        }
        onJobStarted(j.jobId, j.key, 'bridge', j.bridgeVideoUrl || j.videoUrl || '');
      })
      .catch(function (e) {
        enableRun(true);
        setProgress(0, '렌더 요청 실패: ' + (e && e.message ? e.message : e), true);
      });
  }

  function startDirect(job) {
    var tk = token();
    if (!tk) { enableRun(true); setProgress(0, '직접 모드에는 태블릿 토큰(localStorage parts.token)이 필요합니다 — 중계 모드를 쓰거나 토큰을 연결하세요.', true); return; }
    var base = S.renderUrl;
    if (!base) {
      tabletStatus().then(function (j) {
        if (j && j.url) startDirect(job);
        else { enableRun(true); setProgress(0, '태블릿 8788 주소를 받지 못했습니다 — ↻ 다시 확인을 누르세요.', true); }
      });
      return;
    }
    fetch(base + '/render-duo-anime', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Tablet-Token': tk },
      body: JSON.stringify(job)
    })
      .then(function (r) { return r.json().then(function (j) { return { status: r.status, j: j || {} }; }); })
      .then(function (x) {
        var j = x.j;
        if (x.status === 401 || x.status === 403) {
          enableRun(true);
          setProgress(0, '렌더 거절: 태블릿 토큰이 거부됐습니다 (401) — parts.token 을 확인하세요.', true);
          return;
        }
        var jid = j.job_id || j.jobId || j.id;
        if (!j.ok || !jid) {
          enableRun(true);
          setProgress(0, '렌더를 걸지 못했습니다: ' + (j.message || j.error || ('HTTP ' + x.status)), true);
          toast('태블릿 렌더 실패 — 응답 메시지를 확인하세요.');
          return;
        }
        var key = j.key || '';
        var vid = base + '/output/' + encodeURIComponent(jid) + '.mp4' + (key ? ('?k=' + encodeURIComponent(key)) : '');
        onJobStarted(jid, key, 'direct', vid);
      })
      .catch(function (e) {
        enableRun(true);
        setProgress(0, '직접 호출 실패(터널 CORS·오프라인 가능): ' + (e && e.message ? e.message : e), true);
      });
  }

  /* ── 모달 ─────────────────────────────────────────────────── */
  function openModal(html) {
    var m = el('daModal');
    var box = el('daModalBox');
    if (!m || !box) return;
    box.innerHTML = html;
    m.hidden = false;
  }
  function closeModal() {
    var m = el('daModal');
    if (m) m.hidden = true;
  }
  function metaJsonText() {
    if (!S.status) return '아직 렌더 상태 응답이 없습니다.';
    var out = {};
    Object.keys(S.status).forEach(function (k) {
      if (k === 'log_tail') return;
      out[k] = S.status[k];
    });
    if (isArr(S.status.log_tail)) out.log_tail = S.status.log_tail;
    out._job = S.job ? { id: S.job.id, key: S.job.key ? '(있음)' : '', via: S.job.via } : null;
    try { return JSON.stringify(out, null, 2); } catch (e) { return String(S.status); }
  }
  function openMetaModal() {
    openModal(
      '<h3 id="daModalTitle">🔎 QC / manifest JSON — 마지막 렌더 상태 응답 <button type="button" class="da-mini" data-da="modalClose">닫기 ✕</button></h3>' +
      '<pre id="daMetaJson">' + esc(metaJsonText()) + '</pre>' +
      '<p class="da-modal-note">태블릿 8788 <code>/status/{job_id}</code> 응답에 담긴 QC 판정·manifest·출력 정보를 그대로 보여 줍니다. 렌더가 끝나기 전에는 진행 상태만 들어 있습니다.</p>' +
      '<div class="da-modal-foot">' +
        '<button type="button" class="da-btn ghost" data-da="copyMeta">📋 JSON 복사</button>' +
        '<button type="button" class="da-btn sub" data-da="modalClose">닫기</button>' +
      '</div>'
    );
  }
  function copyText(text, okMsg) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { toast(okMsg); }, function () { toast('복사 권한이 없습니다. 직접 선택해 복사하세요.'); });
    } else {
      toast('이 브라우저에서는 자동 복사를 지원하지 않습니다.');
    }
  }

  /* ── job.json 입력 동작 ───────────────────────────────────── */
  function insertSample() {
    var ta = el('daJobText');
    if (!ta) return;
    if (ta.value.trim() && ta.value.trim() !== JSON.stringify(SAMPLE, null, 2).trim()) {
      if (!window.confirm('지금 칸에 있는 job.json 을 샘플로 바꿀까요?')) return;
    }
    ta.value = JSON.stringify(SAMPLE, null, 2);
    S.fileName = '샘플 (형식 예시)';
    var fi = el('daFileInfo'); if (fi) fi.textContent = S.fileName;
    saveJobText();
    currentValidation();
    toast('샘플 스키마를 삽입했습니다 — 형식만 확인용입니다.');
  }
  function formatJson() {
    var ta = el('daJobText');
    if (!ta) return;
    var t = ta.value.trim();
    if (!t) return;
    try {
      ta.value = JSON.stringify(JSON.parse(t), null, 2);
      saveJobText(); currentValidation();
      toast('job.json 을 정리했습니다.');
    } catch (e) { toast('JSON 파싱 실패: ' + (e && e.message ? e.message : e)); }
  }
  function clearJob() {
    var ta = el('daJobText');
    if (!ta) return;
    if (ta.value.trim() && !window.confirm('붙여넣은 job.json 을 비울까요?')) return;
    ta.value = '';
    S.fileName = '';
    var fi = el('daFileInfo'); if (fi) fi.textContent = '';
    saveJobText(); currentValidation();
  }
  function onFilePicked(ev) {
    var f = ev.target && ev.target.files ? ev.target.files[0] : null;
    if (!f) return;
    var rd = new FileReader();
    rd.onload = function () {
      var ta = el('daJobText');
      if (!ta) return;
      ta.value = String(rd.result || '');
      S.fileName = f.name + ' (' + Math.max(1, Math.round(f.size / 1024)) + ' KB)';
      var fi = el('daFileInfo'); if (fi) fi.textContent = S.fileName;
      saveJobText(); currentValidation();
      toast('job.json 파일을 불러왔습니다 — ' + f.name);
    };
    rd.onerror = function () { toast('파일을 읽지 못했습니다.'); };
    rd.readAsText(f, 'utf-8');
    try { ev.target.value = ''; } catch (e) { /* ignore */ }
  }

  /* ── 이벤트 ───────────────────────────────────────────────── */
  function bind() {
    root.addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-da]');
      if (b) {
        var act = b.getAttribute('data-da');
        if (act === 'close') { close(); return; }
        if (act === 'tabLongform') { goLongform(); return; }
        if (act === 'tabCase404') { goCase404(); return; }
        if (act === 'tabDuoAnime') { return; }
        if (act === 'refreshTablet') { tabletStatus().then(function () { toast('태블릿 상태를 다시 확인했습니다.'); }); return; }
        if (act === 'insertSample') { insertSample(); return; }
        if (act === 'formatJson') { formatJson(); return; }
        if (act === 'clearJob') { clearJob(); return; }
        if (act === 'loadFile') { var f = el('daFile'); if (f) f.click(); return; }
        if (act === 'run') { run(); return; }
        if (act === 'metaModal') { openMetaModal(); return; }
        if (act === 'reloadVideo') {
          var v = el('daVideo');
          if (v && S.job && S.job.video) { v.src = S.job.video; try { v.load(); } catch (e) { /* ignore */ } }
          return;
        }
        if (act === 'modalClose') { closeModal(); return; }
        if (act === 'copyMeta') { copyText(metaJsonText(), 'QC/manifest JSON 을 복사했습니다.'); return; }
      }
      if (ev.target && ev.target.id === 'daModal') { closeModal(); return; }
    });

    root.addEventListener('input', function (ev) {
      var t = ev.target;
      if (!t) return;
      if (t.id === 'daJobText') {
        clearTimeout(validateTimer);
        validateTimer = setTimeout(function () { saveJobText(); currentValidation(); }, 400);
      }
    });

    root.addEventListener('change', function (ev) {
      var t = ev.target;
      if (!t) return;
      if (t.id === 'daFile') { onFilePicked(ev); return; }
      if (t.name === 'daMode') {
        S.mode = MODES_OK.indexOf(t.value) >= 0 ? t.value : 'bridge';
        saveMode();
        updateTokenHint();
      }
    });

    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') {
        var m = el('daModal');
        if (m && !m.hidden) closeModal();
      }
    });
  }

  /* ── 열기 / 닫기 / 숨김 ───────────────────────────────────── */
  function hideSiblings() {
    if (window.Case404Studio && window.Case404Studio.hide) window.Case404Studio.hide();
    var lf = document.getElementById('longformView');
    if (lf && !lf.hidden) lf.hidden = true;
  }
  function open() {
    if (!root) build();
    hideSiblings();
    S.job = null;
    clearTimeout(S.polling);
    loadMode();
    var radios = root.querySelectorAll('input[name="daMode"]');
    for (var i = 0; i < radios.length; i++) radios[i].checked = (radios[i].value === S.mode);
    var ta = el('daJobText');
    if (ta && !ta.value) ta.value = loadJobText();
    root.hidden = false;
    document.body.style.overflow = 'hidden';
    try { history.replaceState(null, '', location.pathname + '?view=duoanime'); } catch (e) { /* ignore */ }
    enableRun(true);
    currentValidation();
    updateTokenHint();
    tabletStatus();
    /* 이전에 걸었던 렌더가 아직 살아 있으면 이어서 본다 */
    var lastRaw = tryGet(LS_LAST);
    if (lastRaw) {
      try {
        var last = JSON.parse(lastRaw);
        if (last && last.id && Date.now() - Number(last.at || 0) < 2 * 60 * 60 * 1000) {
          S.job = { id: last.id, key: last.key || '', via: last.via === 'direct' ? 'direct' : 'bridge', video: '', startedAt: last.at, job: {} };
          setProgress(3, '최근 작업 ' + last.id + ' 상태를 확인하는 중…');
          poll();
        }
      } catch (e2) { /* ignore */ }
    }
  }
  function hide() {
    if (!root) return;
    closeModal();
    clearTimeout(S.polling);
    root.hidden = true;
  }
  function close() {
    if (!root) return;
    hide();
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
  function goCase404() {
    hide();
    document.body.style.overflow = '';
    if (window.Case404Studio && window.Case404Studio.open) {
      window.Case404Studio.open();
    } else {
      try { location.href = location.pathname + '?view=case404'; } catch (e) { /* ignore */ }
    }
  }

  loadMode();
  window.DuoAnimeStudio = {
    open: open,
    close: close,
    hide: hide,
    isOpen: function () { return !!root && !root.hidden; },
    validate: validate,
    sample: SAMPLE
  };

  document.addEventListener('DOMContentLoaded', function () {
    var p = null;
    try { p = new URLSearchParams(location.search); } catch (e) { p = null; }
    if (p && p.get('view') === 'duoanime') setTimeout(open, 150);
  });
  try {
    var p2 = new URLSearchParams(location.search);
    if (p2.get('view') === 'duoanime') setTimeout(function () { if (!root || root.hidden) open(); }, 450);
  } catch (e) { /* ignore */ }
})();
