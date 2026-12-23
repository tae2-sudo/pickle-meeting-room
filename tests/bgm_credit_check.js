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

test('groupLabel and siteUrl constants', function() {
    assert.strictEqual(credit.groupLabel, '브금대통령');
    assert.strictEqual(credit.siteUrl, 'https://bgmpresident.com');
});

test('6 브금대통령 tracks append exact 3-line block with right name', function() {
    var keys = ['modern_times', 'sunrise', 'ready_to_eat', 'the_last_message', 'beautiful_chaos', 'singularity'];
    for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        var t = credit.DEFAULT_TRACKS[k];
        var tr = { key: k, name: t.name, credit: t.credit };
        var res = credit.append('Base desc', tr);
        var expectedBlock = credit.creditBlock(t.name);
        assert.strictEqual(res, 'Base desc\n\n' + expectedBlock);
        assert.strictEqual(credit.hasCredit(res), true);
    }
});

test('NEW 브금대통령 track via tracksFromOptions is credited without hardcoding', function() {
    var customOpt = { value: '31-new-track', text: '🎵 New Track (신남)', group: '브금대통령' };
    var tracks = credit.tracksFromOptions([customOpt]);
    assert.strictEqual(tracks['31-new-track'].credit, true);
    assert.strictEqual(tracks['31-new-track'].name, 'New Track');

    var tr = { key: '31-new-track', name: tracks['31-new-track'].name, credit: tracks['31-new-track'].credit };
    var res = credit.append('Hello', tr);
    assert.strictEqual(credit.hasCredit(res), true);
    assert.ok(res.indexOf('New Track') !== -1);
});

test('삭제된 Pixabay 곡은 목록에 없고 출처도 붙지 않는다', function() {
    assert.strictEqual(credit.DEFAULT_TRACKS['tension_suspense'], undefined);
    assert.strictEqual(credit.DEFAULT_TRACKS['calm_soft_piano'], undefined);
    var unknown = credit.effectiveTrack({ bgm: 'tension_suspense' });
    assert.strictEqual(unknown, null);
    assert.strictEqual(credit.append('Base', unknown), 'Base');

    var resolved = credit.effectiveTrack({ bgm: 'auto', channel: 'sk', script: '충격 반전 논란' });
    assert.strictEqual(resolved.key, 'singularity');
    assert.strictEqual(resolved.credit, true);
    var res2 = credit.append('Base', resolved);
    assert.ok(res2 !== 'Base');
});

test('lucky7 은 활성 풀에서 제거되고 요청 시 modern_times 로 치환된다', function() {
    assert.strictEqual(credit.DEFAULT_TRACKS['lucky7'], undefined);
    for (var m in credit.BGM_MOODS) {
        if (credit.BGM_MOODS.hasOwnProperty(m)) {
            assert.strictEqual(credit.BGM_MOODS[m].indexOf('lucky7'), -1, m);
        }
    }
    assert.strictEqual(credit.resolveAutoKey('lucky7', 'kr', '아무 대본'), 'modern_times');
    var tr = credit.effectiveTrack({ bgm: 'lucky7' });
    assert.strictEqual(tr.key, 'modern_times');
    assert.strictEqual(tr.name, 'Modern Times');
    assert.strictEqual(tr.credit, true);
});

test('none or off bgm leaves description unchanged', function() {
    var tr = credit.effectiveTrack({ bgm: 'none' });
    assert.strictEqual(tr, null);
    var res = credit.append('Base', tr);
    assert.strictEqual(res, 'Base');
});

test('description already containing 브금대통령 is unchanged (idempotent/no duplicate)', function() {
    var t = { key: 'modern_times', name: 'Modern Times', credit: true };
    var first = credit.append('Base', t);
    var second = credit.append(first, t);
    assert.strictEqual(first, second);
});

test('effectiveTrack with renderedLabel wins over selected track', function() {
    var tr = credit.effectiveTrack({
        bgm: 'modern_times',
        renderedLabel: '브금대통령 - Ready To Eat'
    });
    assert.strictEqual(tr.credit, true);
    assert.strictEqual(tr.name, 'Ready To Eat');
});

test('resolveAutoKey matches expected Python-computed values strictly', function() {
    assert.strictEqual(credit.resolveAutoKey('auto', 'kr', '라면 먹방 3초 완성'), 'little_steps');
    assert.strictEqual(credit.resolveAutoKey('auto', 'kr', '눈물의 구조 현장'), 'the_last_message');
    assert.strictEqual(credit.resolveAutoKey('auto', 'sk', '충격 반전 논란'), 'singularity');
    assert.strictEqual(credit.resolveAutoKey('default', 'kr', '평범한 하루'), 'the_last_message');
    assert.strictEqual(credit.resolveAutoKey('tension', 'kr', '긴장감 폭발'), 'singularity');
    assert.strictEqual(credit.resolveAutoKey('auto', 'jp', '今日はいい天気ですね'), 'modern_times');
    assert.strictEqual(credit.resolveAutoKey('auto', 'kr', '황당한 실수'), 'nice_try');
});

test('어떤 분위기·채널·대본에서도 resolveAutoKey 는 lucky7 을 반환하지 않는다', function() {
    var moods = ['tension', 'comic', 'emotional', 'trendy', 'calm', 'food', 'news', 'default', 'auto', 'lucky7'];
    var channels = ['kr', 'jp', 'sk', 'shortkkatte', 'rescenews'];
    var scripts = ['', '충격 반전 논란', '긴장감 폭발', '연예 이슈', '평범한 하루', '라면 먹방', '눈물의 구조', '황당한 실수', '긴장 위험 사고']; 
    for (var i = 0; i < moods.length; i++) {
        for (var j = 0; j < channels.length; j++) {
            for (var k = 0; k < scripts.length; k++) {
                assert.notEqual(credit.resolveAutoKey(moods[i], channels[j], scripts[k]), 'lucky7');
            }
        }
    }
});

test('effectiveTrack with custom track option and unknown track handling', function() {
    var tracks = credit.tracksFromOptions([{ value: '31-new-track', text: '🎵 New Track (신남)', group: '브금대통령' }]);
    var tr = credit.effectiveTrack({ bgm: '31-new-track', tracks: tracks });
    assert.strictEqual(tr.credit, true);
    assert.strictEqual(tr.name, 'New Track');

    var unknownTr = credit.effectiveTrack({ bgm: '31-unknown' });
    assert.strictEqual(unknownTr, null);
});

test('parseRenderedLabel correctly extracts valid log lines or returns empty string', function() {
    // 예전 편(EP11·EP12) 렌더 로그 호환 — 이미 만든 영상의 설명란 출처 표기를 위해 라벨 파싱은 유지
    var l1 = credit.parseRenderedLabel(['[bgm] selected 브금대통령 - Lucky 7 (start=4.0s, vol=0.14)']);
    assert.strictEqual(l1, '브금대통령 - Lucky 7');
    var l1b = credit.parseRenderedLabel(['[bgm] selected 브금대통령 - Modern Times (start=4.0s, vol=0.14)']);
    assert.strictEqual(l1b, '브금대통령 - Modern Times');

    var l2 = credit.parseRenderedLabel(['[tl] bgm Pixabay - White Clouds (start=0.0s)']);
    assert.strictEqual(l2, '');
});

test('append keeps total length <= 4500 for a 4490-char description and still ends with credit', function() {
    var longDesc = '';
    for (var i = 0; i < 4490; i++) {
        longDesc += 'a';
    }
    var t = { key: 'modern_times', name: 'Modern Times', credit: true };
    var res = credit.append(longDesc, t, 4500);
    assert.ok(res.length <= 4500);
    assert.strictEqual(credit.hasCredit(res), true);
    var block = credit.creditBlock('Modern Times');
    assert.strictEqual(res.slice(-block.length), block);
});

test('이모지가 붙은 곡 이름도 깨지지 않는다 (🎻/🛸/🕊️)', function() {
    var tracks = credit.tracksFromOptions([
        { value: 'the_last_message', text: '🎻 The Last Message (웅장·영화)', group: '브금대통령' },
        { value: 'singularity', text: '🛸 Singularity (미스터리·다큐)', group: '브금대통령' },
        { value: '31-new-track', text: '🎵 New Track (신남)', group: '브금대통령' }
    ]);
    assert.strictEqual(tracks['the_last_message'].name, 'The Last Message');
    assert.strictEqual(tracks['the_last_message'].credit, true);
    assert.strictEqual(tracks['singularity'].name, 'Singularity');
    assert.strictEqual(tracks['31-new-track'].name, 'New Track');
    var desc = credit.append('Base description', tracks['the_last_message']);
    assert.strictEqual(desc.indexOf('\uFFFD'), -1);
    assert.ok(desc.indexOf('🎵 Track : The Last Message') !== -1);
});

test('append is idempotent when called twice', function() {
    var t = { key: 'modern_times', name: 'Modern Times', credit: true };
    var r1 = credit.append('My awesome video', t);
    var r2 = credit.append(r1, t);
    assert.strictEqual(r1, r2);
});
