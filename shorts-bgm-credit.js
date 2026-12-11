(function(global) {
    'use strict';

    var groupLabel = '브금대통령';
    var siteUrl = 'https://bgmpresident.com';

    var DEFAULT_TRACKS = {
        "lucky7": { name: "Lucky 7", credit: true },
        "modern_times": { name: "Modern Times", credit: true },
        "sunrise": { name: "Sunrise", credit: true },
        "ready_to_eat": { name: "Ready To Eat", credit: true },
        "the_last_message": { name: "The Last Message", credit: true },
        "beautiful_chaos": { name: "Beautiful Chaos", credit: true },
        "singularity": { name: "Singularity", credit: true },
        "tension_suspense": { name: "Tension Suspense", credit: false },
        "suspense_tense": { name: "Suspenseful Tense", credit: false },
        "comedy_cartoon": { name: "Comedy Cartoon", credit: false },
        "comedy_quirky": { name: "Comedy Quirky", credit: false },
        "emotional_piano": { name: "Emotional Piano", credit: false },
        "emotional_epic": { name: "Emotional Epic", credit: false },
        "trendy_upbeat_pop": { name: "Trendy Upbeat Pop", credit: false },
        "trendy_fashion_house": { name: "Trendy Fashion House", credit: false },
        "calm_white_clouds": { name: "White Clouds", credit: false },
        "calm_soft_piano": { name: "Soft Piano", credit: false }
    };

    var BGM_MOODS = {
        "tension": ["tension_suspense", "suspense_tense", "singularity", "lucky7"],
        "comic": ["beautiful_chaos", "comedy_cartoon", "comedy_quirky"],
        "emotional": ["emotional_piano", "emotional_epic", "the_last_message", "sunrise"],
        "trendy": ["trendy_upbeat_pop", "trendy_fashion_house", "lucky7"],
        "calm": ["calm_white_clouds", "calm_soft_piano", "modern_times"],
        "food": ["ready_to_eat", "trendy_upbeat_pop"],
        "news": ["singularity", "lucky7", "tension_suspense", "modern_times"],
        "default": ["modern_times", "trendy_upbeat_pop", "calm_soft_piano"]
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
        if (isSkChannel(channel) || channel === "rescenews" || txt.indexOf("논란") !== -1 || txt.indexOf("충격") !== -1 || txt.indexOf("반전") !== -1 || txt.indexOf("폭로") !== -1 || txt.indexOf("결국") !== -1 || txt.indexOf("실제") !== -1) {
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
        if (DEFAULT_TRACKS[opt]) {
            return opt;
        }
        var pool = BGM_MOODS[opt];
        if (!pool) {
            var mood = detectMoodKey(channel, script);
            pool = BGM_MOODS[mood] || BGM_MOODS["default"];
        }
        if (pool && pool.length > 0) {
            var sum = utf8ByteSum(script || "");
            return pool[sum % pool.length];
        }
        return "modern_times";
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
