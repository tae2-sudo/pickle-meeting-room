var assert = require('assert');
var credit = require('../shorts-bgm-credit.js');

var assertionsCount = 0;

function test(name, fn) {
    try {
        fn();
        assertionsCount++;
        console.log('ok ' + assertionsCount + ' - ' + name);
    } catch (e) {
        assertionsCount++;
        console.log('not ok ' + assertionsCount + ' - ' + name);
        console.error(e);
        process.exit(1);
    }
}

var LEGACY_EXTERNAL = [
    'lucky7', '13-lucky7', 'modern_times', 'sunrise', 'ready_to_eat', 'the_last_message',
    'beautiful_chaos', 'singularity', 'nice_try', 'starry_winter_night_3', 'little_steps',
    'cutie_trombone', 'bum_bum', 'tension_suspense', 'suspense_tense', 'comedy_cartoon',
    'comedy_quirky', 'emotional_piano', 'emotional_epic', 'trendy_upbeat_pop',
    'trendy_fashion_house', 'calm_white_clouds', 'calm_soft_piano'
];

test('groupLabel and siteUrl constants (legacy API kept)', function() {
    assert.strictEqual(credit.groupLabel, '브금대통령');
    assert.strictEqual(credit.siteUrl, 'https://bgmpresident.com');
});

test('활성 트랙 36곡은 전부 AI 생성 오리지널(credit=false) — 브금대통령 곡 없음', function() {
    var keys = Object.keys(credit.DEFAULT_TRACKS);
    assert.strictEqual(keys.length, 36);
    ['ai_music_xgb_18_court_verdict', 'ai_music_xgb_19_sudden_twist', 'ai_music_xgb_20_silent_burnout',
     'ai_music_xgb_21_scheme_exposed', 'ai_music_xgb_22_ironic_reveal', 'ai_music_xgb_23_tone_flip',
     'ai_music_xgb_24_hollow_aftermath', 'ai_music_xgb_25_upbeat_montage',
     'ai_music_xgb_26_ironic_reality_check'].forEach(function(k) {
        assert.ok(credit.DEFAULT_TRACKS[k], k);
        assert.strictEqual(credit.DEFAULT_TRACKS[k].credit, false, k);
    });
    for (var i = 0; i < keys.length; i++) {
        assert.strictEqual(credit.DEFAULT_TRACKS[keys[i]].credit, false, keys[i]);
        assert.ok(keys[i].indexOf('ai_music_') === 0, keys[i]);
    }
    var ext = 0;
    for (var j = 0; j < LEGACY_EXTERNAL.length; j++) {
        if (credit.DEFAULT_TRACKS[LEGACY_EXTERNAL[j]]) ext++;
    }
    assert.strictEqual(ext, 0);
});

test('외부 저작권 곡은 BGM_MOODS·DEFAULT_TRACKS 어디에도 없다', function() {
    for (var m in credit.BGM_MOODS) {
        if (!credit.BGM_MOODS.hasOwnProperty(m)) continue;
        var pool = credit.BGM_MOODS[m];
        for (var i = 0; i < pool.length; i++) {
            assert.ok(credit.DEFAULT_TRACKS[pool[i]], m + ' → ' + pool[i]);
            assert.ok(pool[i].indexOf('ai_music_') === 0, m + ' → ' + pool[i]);
        }
    }
    assert.strictEqual(credit.DEFAULT_TRACKS['lucky7'], undefined);
    assert.strictEqual(credit.DEFAULT_TRACKS['the_last_message'], undefined);
    assert.strictEqual(credit.DEFAULT_TRACKS['tension_suspense'], undefined);
    assert.strictEqual(credit.DEFAULT_TRACKS['calm_soft_piano'], undefined);
});

test('AI 생성 곡은 설명란에 출처를 붙이지 않는다 (append 무변경)', function() {
    var tr = credit.effectiveTrack({ bgm: 'ai_music_xgb_02_decline_fade' });
    assert.strictEqual(tr.key, 'ai_music_xgb_02_decline_fade');
    assert.strictEqual(tr.name, 'Decline Fade');
    assert.strictEqual(tr.credit, false);
    assert.strictEqual(credit.append('Base desc', tr), 'Base desc');
    assert.strictEqual(credit.hasCredit(credit.append('Base desc', tr)), false);
    var auto = credit.effectiveTrack({ bgm: 'auto', channel: 'sk', script: '충격 반전 논란' });
    assert.strictEqual(auto.key, 'ai_music_xgs_01_news_pulse');
    assert.strictEqual(auto.credit, false);
    assert.strictEqual(credit.append('Base', auto), 'Base');
});

test('옛 외부 곡 키는 신규 AI 곡으로 자동 치환되고 출처를 붙이지 않는다', function() {
    assert.strictEqual(credit.resolveAutoKey('lucky7', 'kr', '아무 대본'), 'ai_music_xgs_02_bright_hook');
    var tr = credit.effectiveTrack({ bgm: 'lucky7' });
    assert.strictEqual(tr.key, 'ai_music_xgs_02_bright_hook');
    assert.strictEqual(tr.credit, false);
    assert.strictEqual(credit.append('Base', tr), 'Base');

    assert.strictEqual(credit.effectiveTrack({ bgm: 'the_last_message' }).key, 'ai_music_xgb_02_decline_fade');
    assert.strictEqual(credit.effectiveTrack({ bgm: 'singularity' }).key, 'ai_music_xgs_01_news_pulse');
    assert.strictEqual(credit.effectiveTrack({ bgm: 'modern_times' }).key, 'ai_music_xgb_06_modern_daily');
    assert.strictEqual(credit.effectiveTrack({ bgm: 'starry_winter_night_3' }).key, 'ai_music_xgb_10_dawn_home');
    assert.strictEqual(credit.effectiveTrack({ bgm: 'tension_suspense' }).key, 'ai_music_xgb_03_tension_crack');
    assert.strictEqual(credit.effectiveTrack({ bgm: 'calm_soft_piano' }).key, 'ai_music_xgb_04_calm_recall');
    assert.strictEqual(credit.effectiveTrack({ bgm: '21-tension-suspense.mp3' }).key, 'ai_music_xgb_03_tension_crack');

    // 모든 레거시 외부 키가 유효한 AI 곡으로 치환된다
    for (var i = 0; i < LEGACY_EXTERNAL.length; i++) {
        var k = LEGACY_EXTERNAL[i];
        var res = credit.resolveAutoKey(k, 'kr', '아무 대본');
        assert.ok(credit.DEFAULT_TRACKS[res], k + ' → ' + res);
        assert.ok(res.indexOf('ai_music_') === 0, k + ' → ' + res);
    }
});

test('파일명·접두어 없는 신규 키도 찾는다 (xgb_06_modern_daily 등)', function() {
    assert.strictEqual(credit.resolveAutoKey('xgb_06_modern_daily', 'kr', 'x'), 'ai_music_xgb_06_modern_daily');
    assert.strictEqual(credit.resolveAutoKey('xgs_02_bright_hook.mp3', 'kr', 'x'), 'ai_music_xgs_02_bright_hook');
    assert.strictEqual(credit.effectiveTrack({ bgm: 'ai_music_xgb_17_rainy_window' }).key, 'ai_music_xgb_17_rainy_window');
});

test('none or off bgm leaves description unchanged', function() {
    var tr = credit.effectiveTrack({ bgm: 'none' });
    assert.strictEqual(tr, null);
    assert.strictEqual(credit.append('Base', tr), 'Base');
    assert.strictEqual(credit.resolveAutoKey('none', 'kr', 'x'), null);
    assert.strictEqual(credit.resolveAutoKey('off', 'kr', 'x'), null);
});

test('설명란에 이미 브금대통령 문구가 있으면 중복으로 넣지 않는다 (legacy idempotent)', function() {
    var t = { key: 'legacy', name: 'Modern Times', credit: true };
    var first = credit.append('Base', t);
    var second = credit.append(first, t);
    assert.strictEqual(first, second);
    assert.strictEqual(credit.hasCredit(first), true);
});

test('옛 렌더 로그(브금대통령 시절)는 parseRenderedLabel 호환을 유지한다', function() {
    // 예전 편(EP11·EP12) 렌더 로그 호환 — 이미 만든 영상의 설명란 출처 표기를 위해 라벨 파싱은 유지
    var l1 = credit.parseRenderedLabel(['[bgm] selected 브금대통령 - Lucky 7 (start=4.0s, vol=0.14)']);
    assert.strictEqual(l1, '브금대통령 - Lucky 7');
    var tr = credit.effectiveTrack({ bgm: 'auto', renderedLabel: l1 });
    assert.strictEqual(tr.credit, true);
    assert.strictEqual(tr.name, 'Lucky 7');

    // 새 AI 생성 곡 렌더 로그는 출처 없음
    var l2 = credit.parseRenderedLabel(['[bgm] selected AI 생성 BGM - Bright Hook (경쾌·어그로 오프닝 팝 · 쇼츠) (start=0.0s, vol=0.12)']);
    assert.strictEqual(l2, '');
    var tr2 = credit.effectiveTrack({ bgm: 'ai_music_xgs_02_bright_hook', renderedLabel: l2 });
    assert.strictEqual(tr2.credit, false);
    assert.strictEqual(credit.append('Base', tr2), 'Base');
});

test('tracksFromOptions — 새 AI optgroup 은 credit=false, 옛 브금대통령 optgroup 은 credit=true', function() {
    var tracks = credit.tracksFromOptions([
        { value: 'ai_music_xgb_01_bright_open', text: '🎵 Bright Open (희망·창업 오프닝)', group: '🎵 AI 생성 BGM (저작권 0)' },
        { value: 'ai_music_xgs_03_quirky_twist', text: '🤪 Quirky Twist (황당·코믹)', group: '🎵 AI 생성 BGM (저작권 0)' }
    ]);
    assert.strictEqual(tracks['ai_music_xgb_01_bright_open'].credit, false);
    assert.strictEqual(tracks['ai_music_xgs_03_quirky_twist'].credit, false);

    var legacy = credit.tracksFromOptions([{ value: '31-new-track', text: '🎵 New Track (신남)', group: '브금대통령' }]);
    assert.strictEqual(legacy['31-new-track'].credit, true);
    assert.strictEqual(legacy['31-new-track'].name, 'New Track');
});

test('resolveAutoKey matches expected Python-computed values strictly', function() {
    assert.strictEqual(credit.resolveAutoKey('auto', 'kr', '라면 먹방 3초 완성'), 'ai_music_xgs_03_quirky_twist');
    assert.strictEqual(credit.resolveAutoKey('auto', 'kr', '눈물의 구조 현장'), 'ai_music_xgb_02_decline_fade');
    assert.strictEqual(credit.resolveAutoKey('auto', 'sk', '충격 반전 논란'), 'ai_music_xgs_01_news_pulse');
    assert.strictEqual(credit.resolveAutoKey('auto', 'jp', '今日はいい天気ですね'), 'ai_music_xgb_02_decline_fade');
    assert.strictEqual(credit.resolveAutoKey('default', 'kr', '평범한 하루'), 'ai_music_xgb_06_modern_daily');
    assert.strictEqual(credit.resolveAutoKey('tension', 'kr', '긴장감 폭발'), 'ai_music_xgb_05_reveal_pulse');
    assert.strictEqual(credit.resolveAutoKey('news', 'kr', '평범한 하루'), 'ai_music_xgs_01_news_pulse');
    assert.strictEqual(credit.resolveAutoKey('comic', 'kr', '황당한 실수'), 'ai_music_xgs_02_bright_hook');
    assert.strictEqual(credit.resolveAutoKey('emotional', 'kr', '평범한 하루'), 'ai_music_xgb_10_dawn_home');
    assert.strictEqual(credit.resolveAutoKey('trendy', 'kr', '평범한 하루'), 'ai_music_xgs_02_bright_hook');
    assert.strictEqual(credit.resolveAutoKey('calm', 'kr', '평범한 하루'), 'ai_music_xgb_12_night_office');
    assert.strictEqual(credit.resolveAutoKey('auto', 'rescenews', '평범한 하루'), 'ai_music_xgs_01_news_pulse');
});

test('어떤 분위기·채널·대본에서도 resolveAutoKey 는 외부 곡·삭제 곡을 반환하지 않는다', function() {
    var moods = ['tension', 'comic', 'emotional', 'trendy', 'calm', 'food', 'news', 'default', 'auto', 'lucky7',
                 'modern_times', 'the_last_message', 'singularity', 'starry_winter_night_3'];
    var channels = ['kr', 'jp', 'sk', 'shortkkatte', 'rescenews'];
    var scripts = ['', '충격 반전 논란', '긴장감 폭발', '연예 이슈', '평범한 하루', '라면 먹방', '눈물의 구조', '황당한 실수', '긴장 위험 사고'];
    for (var i = 0; i < moods.length; i++) {
        for (var j = 0; j < channels.length; j++) {
            for (var k = 0; k < scripts.length; k++) {
                var key = credit.resolveAutoKey(moods[i], channels[j], scripts[k]);
                assert.ok(key && credit.DEFAULT_TRACKS[key], moods[i] + '/' + channels[j] + ' → ' + key);
                for (var x = 0; x < LEGACY_EXTERNAL.length; x++) {
                    assert.notEqual(key, LEGACY_EXTERNAL[x]);
                }
            }
        }
    }
});

test('effectiveTrack with custom track option and unknown track handling', function() {
    var tracks = credit.tracksFromOptions([{ value: 'ai_music_xgb_05_reveal_pulse', text: '🛸 Reveal Pulse', group: '🎵 AI 생성 BGM (저작권 0)' }]);
    var tr = credit.effectiveTrack({ bgm: 'ai_music_xgb_05_reveal_pulse', tracks: tracks });
    assert.strictEqual(tr.credit, false);
    assert.strictEqual(tr.name, 'Reveal Pulse');

    var unknownTr = credit.effectiveTrack({ bgm: '31-unknown' });
    // 모르는 키는 출처를 붙이지 않는다(렌더 엔진은 자동 선곡 풀로 폴백하지만 설명란 해석은 null)
    assert.strictEqual(unknownTr, null);
    assert.strictEqual(credit.append('Base', unknownTr), 'Base');
});

test('append keeps credit block within 4500 for a long description (legacy credit path)', function() {
    var longDesc = '';
    for (var i = 0; i < 4490; i++) longDesc += 'a';
    var t = { key: 'legacy', name: 'Modern Times', credit: true };
    var res = credit.append(longDesc, t, 4500);
    assert.ok(res.length <= 4500);
    assert.strictEqual(credit.hasCredit(res), true);
    var block = credit.creditBlock('Modern Times');
    assert.strictEqual(res.slice(-block.length), block);
});

test('이모지가 붙은 옛 곡 이름 파싱도 깨지지 않는다 (legacy)', function() {
    var tracks = credit.tracksFromOptions([
        { value: 'old-last', text: '🎻 The Last Message (웅장·영화)', group: '브금대통령' },
        { value: 'old-sing', text: '🛸 Singularity (미스터리·다큐)', group: '브금대통령' }
    ]);
    assert.strictEqual(tracks['old-last'].name, 'The Last Message');
    assert.strictEqual(tracks['old-last'].credit, true);
    assert.strictEqual(tracks['old-sing'].name, 'Singularity');
    var desc = credit.append('Base description', tracks['old-last']);
    assert.strictEqual(desc.indexOf('\uFFFD'), -1);
    assert.ok(desc.indexOf('🎵 Track : The Last Message') !== -1);
});
