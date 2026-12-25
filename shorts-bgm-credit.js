(function(global) {
    'use strict';

    /* 2026-12-24: 외부 저작권 BGM 90곡(브금대통령·YouTube Audio Library·CC0)을 전부 삭제하고
       『엑스의 고백』 전용 AI 생성 오리지널 BGM 29곡 + 케이스 404 7곡만 사용한다.
       · AI 생성 곡은 저작자 표시(브금대통령 출처)를 붙이지 않는다(credit=false).
       · 옛 외부 곡 키가 들어오면 신규 AI 곡 id 로 자동 치환한다(render_shorts.BGM_LEGACY_ALIASES 와 같은 표).
       · groupLabel·siteUrl·creditBlock·parseRenderedLabel 은 예전 편(EP11·EP12 등 이미 만든 영상) 렌더 로그
         호환용으로 남겨 둔다. */
    var groupLabel = '브금대통령';
    var siteUrl = 'https://bgmpresident.com';

    var BGM_DEFAULT_KEY = 'ai_music_xgb_02_decline_fade';

    // 삭제된 외부 저작권 곡(레거시 키·파일명) → 신규 AI BGM id 자동 치환 (render_shorts.py 와 1:1)
    var BANNED_TRACKS = {
        // 브금대통령 11곡
        'modern_times': 'ai_music_xgb_06_modern_daily',
        '14-modern-times': 'ai_music_xgb_06_modern_daily',
        'sunrise': 'ai_music_xgb_07_aftermath_dawn',
        '16-sunrise': 'ai_music_xgb_07_aftermath_dawn',
        'ready_to_eat': 'ai_music_xgs_02_bright_hook',
        '17-ready-to-eat': 'ai_music_xgs_02_bright_hook',
        'the_last_message': 'ai_music_xgb_02_decline_fade',
        '18-the-last-message': 'ai_music_xgb_02_decline_fade',
        'beautiful_chaos': 'ai_music_xgs_03_quirky_twist',
        '19-beautiful-chaos': 'ai_music_xgs_03_quirky_twist',
        'singularity': 'ai_music_xgs_01_news_pulse',
        '20-singularity': 'ai_music_xgs_01_news_pulse',
        'nice_try': 'ai_music_xgs_03_quirky_twist',
        '31-nice-try': 'ai_music_xgs_03_quirky_twist',
        'starry_winter_night_3': 'ai_music_xgb_10_dawn_home',
        '32-starry-winter-night-3': 'ai_music_xgb_10_dawn_home',
        'little_steps': 'ai_music_xgs_03_quirky_twist',
        '33-little-steps': 'ai_music_xgs_03_quirky_twist',
        'cutie_trombone': 'ai_music_xgs_03_quirky_twist',
        '134-cutie-trombone': 'ai_music_xgs_03_quirky_twist',
        'bum_bum': 'ai_music_xgs_03_quirky_twist',
        '135-bum-bum': 'ai_music_xgs_03_quirky_twist',
        // lucky7 (2026-12-23 Content ID 저작권 주장으로 제거)
        'lucky7': 'ai_music_xgs_02_bright_hook',
        '13-lucky7': 'ai_music_xgs_02_bright_hook',
        'lucky 7': 'ai_music_xgs_02_bright_hook',
        '브금대통령 - lucky 7': 'ai_music_xgs_02_bright_hook',
        // 2026-12-21 삭제한 Pixabay 무료 음원 10곡
        'tension_suspense': 'ai_music_xgb_03_tension_crack',
        '21-tension-suspense': 'ai_music_xgb_03_tension_crack',
        'suspense_tense': 'ai_music_xgb_03_tension_crack',
        '22-suspense-tense': 'ai_music_xgb_03_tension_crack',
        'comedy_cartoon': 'ai_music_xgs_03_quirky_twist',
        '23-comedy-cartoon': 'ai_music_xgs_03_quirky_twist',
        'comedy_quirky': 'ai_music_xgs_03_quirky_twist',
        '24-comedy-quirky': 'ai_music_xgs_03_quirky_twist',
        'emotional_piano': 'ai_music_xgb_04_calm_recall',
        '25-emotional-piano': 'ai_music_xgb_04_calm_recall',
        'emotional_epic': 'ai_music_xgb_07_aftermath_dawn',
        '26-emotional-epic': 'ai_music_xgb_07_aftermath_dawn',
        'trendy_upbeat_pop': 'ai_music_xgs_02_bright_hook',
        '27-trendy-upbeat-pop': 'ai_music_xgs_02_bright_hook',
        'trendy_fashion_house': 'ai_music_xgs_02_bright_hook',
        '28-trendy-fashion-house': 'ai_music_xgs_02_bright_hook',
        'calm_white_clouds': 'ai_music_xgb_04_calm_recall',
        '29-calm-white-clouds': 'ai_music_xgb_04_calm_recall',
        'calm_soft_piano': 'ai_music_xgb_04_calm_recall',
        '30-calm-soft-piano': 'ai_music_xgb_04_calm_recall'
    };

    // 유효 트랙 36곡 — 전부 AI 생성 오리지널(저작권 0 · Content ID 0%) → credit:false (설명란 출처 표기 없음)
    var DEFAULT_TRACKS = {
        'ai_music_xgb_01_bright_open': { name: 'Bright Open', credit: false },
        'ai_music_xgb_02_decline_fade': { name: 'Decline Fade', credit: false },
        'ai_music_xgb_03_tension_crack': { name: 'Tension Crack', credit: false },
        'ai_music_xgb_04_calm_recall': { name: 'Calm Recall', credit: false },
        'ai_music_xgb_05_reveal_pulse': { name: 'Reveal Pulse', credit: false },
        'ai_music_xgb_06_modern_daily': { name: 'Modern Daily', credit: false },
        'ai_music_xgb_07_aftermath_dawn': { name: 'Aftermath Dawn', credit: false },
        'ai_music_xgb_08_dark_betrayal': { name: 'Dark Betrayal', credit: false },
        'ai_music_xgb_09_hollow_ruin': { name: 'Hollow Ruin', credit: false },
        'ai_music_xgb_10_dawn_home': { name: 'Dawn Home', credit: false },
        'ai_music_xgb_11_contract_trap': { name: 'Contract Trap', credit: false },
        'ai_music_xgb_12_night_office': { name: 'Night Office', credit: false },
        'ai_music_xgb_13_empty_store': { name: 'Empty Store', credit: false },
        'ai_music_xgb_14_rumor_whisper': { name: 'Rumor Whisper', credit: false },
        'ai_music_xgb_15_debt_call': { name: 'Debt Call', credit: false },
        'ai_music_xgb_16_fake_friend': { name: 'Fake Friend', credit: false },
        'ai_music_xgb_17_rainy_window': { name: 'Rainy Window', credit: false },
        'ai_music_xgb_18_court_verdict': { name: 'Court Verdict', credit: false },
        'ai_music_xgb_19_sudden_twist': { name: 'Sudden Twist', credit: false },
        'ai_music_xgb_20_silent_burnout': { name: 'Silent Burnout', credit: false },
        'ai_music_xgb_21_scheme_exposed': { name: 'Scheme Exposed', credit: false },
        'ai_music_xgb_22_ironic_reveal': { name: 'Ironic Reveal', credit: false },
        'ai_music_xgb_23_tone_flip': { name: 'Tone Flip', credit: false },
        'ai_music_xgb_24_hollow_aftermath': { name: 'Hollow Aftermath', credit: false },
        'ai_music_xgb_25_upbeat_montage': { name: 'Upbeat Montage', credit: false },
        'ai_music_xgb_26_ironic_reality_check': { name: 'Ironic Reality Check', credit: false },
        'ai_music_xgs_01_news_pulse': { name: 'News Pulse', credit: false },
        'ai_music_xgs_02_bright_hook': { name: 'Bright Hook', credit: false },
        'ai_music_xgs_03_quirky_twist': { name: 'Quirky Twist', credit: false },
        'ai_music_case404_epic_suspense': { name: 'Epic Suspense', credit: false },
        'ai_music_case404_trailer_choir': { name: 'Trailer Choir & BRAAAM', credit: false },
        'ai_music_case404_calm_underscore': { name: 'Calm Investigation Underscore', credit: false },
        'ai_music_case404_tension_riser': { name: 'Tension Riser Build', credit: false },
        'ai_music_case404_dark_eerie': { name: 'Dark Eerie Cold Case', credit: false },
        'ai_music_case404_plot_twist': { name: 'Plot Twist Reveal', credit: false },
        'ai_music_case404_ending_piano': { name: 'Ending Memorial Piano', credit: false }
    };

    // render_shorts.py BGM_MOODS 와 같은 목록·순서 (자동 선곡이 엔진과 일치해야 설명란 해석이 어긋나지 않는다)
    var BGM_MOODS = {
        'tension': ['ai_music_xgb_03_tension_crack', 'ai_music_xgb_05_reveal_pulse', 'ai_music_xgb_11_contract_trap'],
        'comic': ['ai_music_xgs_03_quirky_twist', 'ai_music_xgs_02_bright_hook'],
        'emotional': ['ai_music_xgb_02_decline_fade', 'ai_music_xgb_07_aftermath_dawn', 'ai_music_xgb_10_dawn_home'],
        'trendy': ['ai_music_xgs_02_bright_hook', 'ai_music_xgb_01_bright_open'],
        'calm': ['ai_music_xgb_04_calm_recall', 'ai_music_xgb_06_modern_daily', 'ai_music_xgb_12_night_office'],
        'food': ['ai_music_xgb_06_modern_daily', 'ai_music_xgs_03_quirky_twist'],
        'news': ['ai_music_xgs_01_news_pulse', 'ai_music_xgb_05_reveal_pulse'],
        'default': ['ai_music_xgb_02_decline_fade', 'ai_music_xgb_10_dawn_home', 'ai_music_xgb_06_modern_daily']
    };

    function rtrim(str) {
        return String(str || '').replace(/\s+$/, '');
    }

    function ltrimSymbols(s) {
        var str = String(s || '');
        var i = 0;
        while (i < str.length) {
            var c = str.charCodeAt(i);
            var isWord = (c >= 48 && c <= 57) || (c >= 65 && c <= 90) || (c >= 97 && c <= 122) ||
                         (c >= 0x00C0 && c <= 0x024F) || (c >= 0x3040 && c <= 0x30FF) ||
                         (c >= 0x3400 && c <= 0x9FFF) || (c >= 0xAC00 && c <= 0xD7A3);
            if (isWord) break;
            i++;
        }
        return str.slice(i);
    }

    function utf8Bytes(str) {
        var s = String(str || '');
        var bytes = [];
        for (var i = 0; i < s.length; i++) {
            var code = s.charCodeAt(i);
            if (code >= 0xD800 && code <= 0xDBFF && i + 1 < s.length) {
                var next = s.charCodeAt(i + 1);
                if (next >= 0xDC00 && next <= 0xDFFF) {
                    code = 0x10000 + ((code - 0xD800) * 0x400) + (next - 0xDC00);
                    i++;
                }
            }
            if (code < 0x80) {
                bytes.push(code);
            } else if (code < 0x800) {
                bytes.push(0xC0 | (code >> 6));
                bytes.push(0x80 | (code & 0x3F));
            } else if (code < 0x10000) {
                bytes.push(0xE0 | (code >> 12));
                bytes.push(0x80 | ((code >> 6) & 0x3F));
                bytes.push(0x80 | (code & 0x3F));
            } else {
                bytes.push(0xF0 | (code >> 18));
                bytes.push(0x80 | ((code >> 12) & 0x3F));
                bytes.push(0x80 | ((code >> 6) & 0x3F));
                bytes.push(0x80 | (code & 0x3F));
            }
        }
        return bytes;
    }

    function utf8ByteSum(str) {
        var bytes = utf8Bytes(str);
        var sum = 0;
        for (var i = 0; i < bytes.length; i++) {
            sum += bytes[i];
        }
        return sum;
    }

    function isSkChannel(channel) {
        var c = (channel || "").toString().trim().toLowerCase();
        return c === "sk" || c === "shortkkatte";
    }

    function detectMoodKey(channel, script) {
        var txt = script || "";
        if (txt.indexOf("눈물") !== -1 || txt.indexOf("감동") !== -1 || txt.indexOf("구조") !== -1 || txt.indexOf("기적") !== -1 || txt.indexOf("울었") !== -1 || txt.indexOf("어머니") !== -1 || txt.indexOf("강아지") !== -1) {
            return "emotional";
        }
        if (txt.indexOf("음식") !== -1 || txt.indexOf("라면") !== -1 || txt.indexOf("도시락") !== -1 || txt.indexOf("편의점") !== -1 || txt.indexOf("먹") !== -1 || txt.indexOf("맛") !== -1) {
            return "food";
        }
        if (txt.indexOf("황당") !== -1 || txt.indexOf("어이없") !== -1 || txt.indexOf("실수") !== -1 || txt.indexOf("엉뚱") !== -1 || txt.indexOf("코믹") !== -1 || txt.indexOf("웃음") !== -1) {
            return "comic";
        }
        if (isSkChannel(channel) || (channel || "").toString().trim().toLowerCase() === "rescenews" || txt.indexOf("논란") !== -1 || txt.indexOf("충격") !== -1 || txt.indexOf("반전") !== -1 || txt.indexOf("폭로") !== -1 || txt.indexOf("결국") !== -1 || txt.indexOf("실제") !== -1) {
            return "news";
        }
        if (txt.indexOf("긴장") !== -1 || txt.indexOf("위험") !== -1 || txt.indexOf("사고") !== -1 || txt.indexOf("경고") !== -1 || txt.indexOf("수사") !== -1) {
            return "tension";
        }
        return "default";
    }

    function resolveAutoKey(bgmOpt, channel, script) {
        var opt = (bgmOpt || "auto").toString().trim().toLowerCase();
        if (opt === "none" || opt === "off" || opt === "mute") {
            return null;
        }
        // 삭제된 외부 저작권 곡 레거시 키 → 신규 AI 곡 자동 치환
        if (BANNED_TRACKS[opt]) {
            return BANNED_TRACKS[opt];
        }
        if (DEFAULT_TRACKS[opt]) {
            return opt;
        }
        // 파일명·접두어 없는 키 허용: 'xgb_06_modern_daily' · 'xgb_06_modern_daily.mp3' → ai_music_xgb_06_modern_daily
        var cand = opt.replace(/\\/g, '/').split('/').pop().replace(/\.(mp3|wav|m4a|ogg)$/, '');
        if (DEFAULT_TRACKS[cand]) return cand;
        if (DEFAULT_TRACKS['ai_music_' + cand]) return 'ai_music_' + cand;
        if (BANNED_TRACKS[cand]) return BANNED_TRACKS[cand];
        var pool = BGM_MOODS[opt];
        if (!pool) {
            var mood = detectMoodKey(channel, script);
            pool = BGM_MOODS[mood] || BGM_MOODS["default"];
        }
        if (pool && pool.length > 0) {
            var sum = utf8ByteSum(script || "");
            return pool[sum % pool.length];
        }
        return BGM_DEFAULT_KEY;
    }

    function cleanTrackName(rawText) {
        var t = ltrimSymbols(rawText);
        t = rtrim(t);
        t = t.replace(/^브금대통령\s*[-–—]\s*/i, '');
        t = rtrim(t);
        t = t.replace(/\s*\([^)]*\)\s*$/, '');
        return rtrim(t);
    }

    function tracksFromOptions(optionList) {
        var result = {};
        var list = optionList;
        if (!list) return result;
        if (!Array.isArray(list)) {
            list = [list];
        }
        for (var i = 0; i < list.length; i++) {
            var opt = list[i];
            if (!opt) continue;
            var val = (opt.value || "").toString().trim();
            if (!val || val === "auto" || val === "none" || val === "off" || val === "mute") continue;
            if (BGM_MOODS[val]) continue;

            var text = (opt.text || opt.label || "").toString();
            var group = (opt.group || "").toString();
            var isCredit = (group.indexOf('브금대통령') !== -1 || text.indexOf('브금대통령') !== -1);
            var name = cleanTrackName(text);
            if (!name) name = val;

            result[val] = {
                name: name,
                credit: isCredit
            };
        }
        return result;
    }

    function isBgmPresidentLabel(label) {
        var s = (label || "").toString().trim();
        return s.indexOf('브금대통령') !== -1;
    }

    function trackNameFromLabel(label) {
        var s = (label || "").toString().trim();
        var cleaned = s.replace(/^\s*브금대통령\s*[-–—]\s*/i, '');
        cleaned = rtrim(cleaned);
        if (cleaned === s) {
            cleaned = cleanTrackName(s);
        }
        return cleaned;
    }

    function parseRenderedLabel(logLines) {
        if (!logLines) return "";
        var lines = Array.isArray(logLines) ? logLines : [logLines];
        for (var i = 0; i < lines.length; i++) {
            var line = (lines[i] || "").toString();
            var match = line.match(/(?:\[bgm\]\s*selected\s+|\[tl\]\s*bgm\s+)(.+?)\s*\(/i);
            if (match) {
                var candidate = match[1].trim();
                if (candidate.indexOf('브금대통령') !== -1) {
                    return candidate;
                }
            }
        }
        return "";
    }

    function effectiveTrack(opts) {
        if (!opts) opts = {};
        var bgm = opts.bgm;
        var channel = opts.channel;
        var script = opts.script;
        var renderedLabel = opts.renderedLabel;
        var tracks = opts.tracks || {};

        // 예전 편(브금대통령 시절) 렌더 로그가 남아 있는 경우에만 옛 출처 표기를 유지한다(이미 만든 영상 호환).
        if (renderedLabel && isBgmPresidentLabel(renderedLabel)) {
            var name = trackNameFromLabel(renderedLabel);
            return {
                key: 'rendered',
                name: name,
                credit: true
            };
        }

        var bgmOpt = (bgm || "auto").toString().trim().toLowerCase();
        if (bgmOpt === "none" || bgmOpt === "off" || bgmOpt === "mute") {
            return null;
        }

        var mergedTracks = {};
        var k;
        for (k in DEFAULT_TRACKS) {
            if (DEFAULT_TRACKS.hasOwnProperty(k)) {
                mergedTracks[k] = DEFAULT_TRACKS[k];
            }
        }
        for (k in tracks) {
            if (tracks.hasOwnProperty(k)) {
                mergedTracks[k] = tracks[k];
            }
        }

        var normKey = bgmOpt.replace(/\\/g, '/').split('/').pop().replace(/\.(mp3|wav|m4a|ogg)$/, '');
        var aliasKey = BANNED_TRACKS[bgmOpt] || BANNED_TRACKS[normKey] || null;
        if (aliasKey) {
            var subKey = aliasKey;
            var subTrack = mergedTracks[subKey] || DEFAULT_TRACKS[subKey];
            if (subTrack) {
                return {
                    key: subKey,
                    name: subTrack.name,
                    credit: !!subTrack.credit
                };
            }
        }

        if (mergedTracks[bgmOpt]) {
            var t = mergedTracks[bgmOpt];
            return {
                key: bgmOpt,
                name: t.name,
                credit: !!t.credit
            };
        }

        if (bgmOpt === "auto" || BGM_MOODS[bgmOpt]) {
            var resolvedKey = resolveAutoKey(bgmOpt, channel, script);
            if (!resolvedKey) return null;
            var resolvedTrack = mergedTracks[resolvedKey] || DEFAULT_TRACKS[resolvedKey];
            if (resolvedTrack) {
                return {
                    key: resolvedKey,
                    name: resolvedTrack.name,
                    credit: !!resolvedTrack.credit
                };
            }
            return {
                key: resolvedKey,
                name: resolvedKey,
                credit: false
            };
        }

        return null;
    }

    function creditBlock(name) {
        var n = (name || "").toString().trim();
        if (!n) {
            return "🎵 Music provided by 브금대통령\n🎵 Track :\n🎵 " + siteUrl;
        }
        return "🎵 Music provided by 브금대통령\n🎵 Track : " + n + "\n🎵 " + siteUrl;
    }

    function hasCredit(desc) {
        var d = (desc || "").toString();
        return d.indexOf('브금대통령') !== -1;
    }

    function append(desc, track, maxLen) {
        var d = rtrim(desc);
        if (!track || !track.credit || hasCredit(d)) {
            return rtrim(desc);
        }
        var limit = (typeof maxLen === 'number') ? maxLen : 4500;
        var block = creditBlock(track.name);
        var candidate = d ? (d + '\n\n' + block) : block;

        if (candidate.length <= limit) {
            return candidate;
        }

        var allowedLen = limit - block.length - 2;
        if (allowedLen <= 0) {
            return block;
        }

        var shortenedD = d.substring(0, allowedLen);
        var lastNewline = shortenedD.lastIndexOf('\n');
        if (lastNewline !== -1) {
            shortenedD = shortenedD.substring(0, lastNewline);
        } else {
            var lastSpace = shortenedD.lastIndexOf(' ');
            if (lastSpace !== -1) {
                shortenedD = shortenedD.substring(0, lastSpace);
            }
        }
        shortenedD = rtrim(shortenedD);
        return shortenedD + '\n\n' + block;
    }

    var SSBgmCredit = {
        groupLabel: groupLabel,
        siteUrl: siteUrl,
        DEFAULT_TRACKS: DEFAULT_TRACKS,
        BGM_MOODS: BGM_MOODS,
        BANNED_TRACKS: BANNED_TRACKS,
        LEGACY_ALIASES: BANNED_TRACKS,
        BGM_DEFAULT_KEY: BGM_DEFAULT_KEY,
        tracksFromOptions: tracksFromOptions,
        isBgmPresidentLabel: isBgmPresidentLabel,
        trackNameFromLabel: trackNameFromLabel,
        resolveAutoKey: resolveAutoKey,
        effectiveTrack: effectiveTrack,
        creditBlock: creditBlock,
        hasCredit: hasCredit,
        append: append,
        parseRenderedLabel: parseRenderedLabel
    };

    global.SSBgmCredit = SSBgmCredit;

    if (typeof module !== 'undefined' && module.exports) {
        module.exports = SSBgmCredit;
    }

})(typeof window !== 'undefined' ? window : global);
