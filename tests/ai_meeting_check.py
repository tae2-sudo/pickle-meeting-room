#!/usr/bin/env python3
""": 비서 통합 회의실 · 🏛️ AI 팀 회의실 배포 점검

배포한 Edge Function `run-ai-meeting` 이 살아 있는지, 다섯 팀장의 API 키(Secrets)가
모두 꽂혔는지 확인합니다. GET 만 쓰므로 **AI 한도를 소모하지 않습니다.**

  python3 tests/ai_meeting_check.py            # 배포·Secret 점검 (한도 0)
  python3 tests/ai_meeting_check.py --round "테스트 소재"
                                               # 실제 R1 1라운드 호출 (팀장 5명 각 1회 = 한도 소모)

종료코드 0 = 모두 정상, 1 = 함수 응답 이상, 2 = Secret 누락, 3 = CORS 차단.
"""
import json
import re
import sys
import urllib.error
import urllib.request

HERE = __file__.rsplit('/', 1)[0] if '/' in __file__ else '.'
FUNCTION_URL = None
ANON_KEY = None
for line in open(HERE + '/../config.js', encoding='utf-8'):
    m = re.search(r"aiMeetingFunctionUrl:\s*'([^']+)'", line)
    if m:
        FUNCTION_URL = m.group(1)
    m = re.search(r"supabaseAnonKey:\s*'([^']+)'", line)
    if m:
        ANON_KEY = m.group(1)

ORIGIN = 'https://tae2-sudo.github.io'
results = []


def check(label, ok, detail=''):
    results.append((label, ok))
    print(('PASS  ' if ok else 'FAIL  ') + label + ('' if ok else ' :: ' + str(detail)))


def call(method='GET', body=None, headers=None):
    h = {'Origin': ORIGIN, 'apikey': ANON_KEY or '', 'Authorization': 'Bearer ' + (ANON_KEY or '')}
    if body is not None:
        h['Content-Type'] = 'application/json'
    if headers:
        h.update(headers)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(FUNCTION_URL, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode()
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = None
            return r.status, parsed, dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = None
        return e.code, parsed, dict(e.headers)
    except Exception as exc:  # noqa: BLE001
        return 0, {'error': str(exc)}, {}


def main():
    if not FUNCTION_URL:
        print('config.js 에서 aiMeetingFunctionUrl 을 찾지 못했습니다.')
        sys.exit(1)
    print('함수:', FUNCTION_URL)

    # 1) OPTIONS 프리플라이트
    status, _, headers = call('OPTIONS')
    acao = (headers.get('Access-Control-Allow-Origin') or headers.get('access-control-allow-origin') or '')
    check('OPTIONS 프리플라이트', status in (200, 204), status)
    check('허용 Origin CORS 헤더', acao in (ORIGIN, '*'), acao or '(없음)')
    if status == 403:
        print('\n403 — 허용되지 않은 Origin 입니다. 함수 Secrets 의 APP_ALLOWED_ORIGINS 를 확인하세요.')
        sys.exit(3)

    # 2) GET 명단
    status, data, _ = call('GET')
    if status == 401:
        print('\n401 — APP_ACCESS_KEY 가 설정돼 있습니다. 화면 설정 → 보안 → 앱 접근 키 값을 넣고')
        print('      이 스크립트의 headers 에 x-app-key 로 넘기거나, 점검용으로는 Secret 을 잠시 비워 두세요.')
        sys.exit(1)
    check('GET /run-ai-meeting 응답', status == 200 and isinstance(data, dict) and data.get('ok'), status)
    if not isinstance(data, dict):
        sys.exit(1)

    leaders = data.get('leaders') or []
    check('팀장 5명 정의', len(leaders) == 5, len(leaders))
    for l in leaders:
        print('  %s %-6s %-9s %-26s %s' % (
            l.get('emoji', ''), l.get('name', ''), l.get('provider', ''), l.get('model', ''),
            '키 있음' if l.get('secretSet') else 'Secret 없음 (' + str(l.get('secret')) + ')'))
    missing = [l.get('secret') for l in leaders if not l.get('secretSet')]
    check('모든 팀장의 Secret 설정', not missing, ', '.join(missing))

    modes = data.get('modes') or {}
    fast_titles = (modes.get('fast') or {}).get('titles') or []
    check('모드 fast=3 / full=5 라운드 · R2 반박·보완 토론 포함',
          (modes.get('fast') or {}).get('totalRounds') == 3 and (modes.get('full') or {}).get('totalRounds') == 5
          and len(fast_titles) > 1 and '반박' in fast_titles[1]
          and '반박' in ((modes.get('full') or {}).get('titles') or ['', ''])[1],
          modes)

    # 3) 🎬 쇼츠 제작실 계약 (GET 만 · 한도 0)
    studio = data.get('shortsStudio') or {}
    chans = studio.get('channels') or []
    check('쇼츠 제작실 채널 4개 (별별·쇼츠 좀 봐·숏까뜨·리센뉴스)',
          [c.get('key') for c in chans] == ['kr', 'jp', 'sk', 'rescenews'], [c.get('key') for c in chans])
    check('쇼츠 제작실 아이콘 (🇰🇷/🇯🇵/🎬/🎤)',
          [c.get('flag') for c in chans] == ['🇰🇷', '🇯🇵', '🎬', '🎤'], [c.get('flag') for c in chans])
    check('노션 지침서 키 설정', bool((studio.get('notion') or {}).get('keySet')), studio.get('notion'))
    check('유튜브 클립 검색 토큰 설정', bool((studio.get('clips') or {}).get('youtubeTokenSet')), studio.get('clips'))
    check('cnvmp3 변환기 주소', (studio.get('clips') or {}).get('converter') == 'https://cnvmp3.com/v55', studio.get('clips'))
    for c in chans:
        print('  %s %-8s %s' % (c.get('flag', ''), c.get('name', ''), c.get('target', '')))

    # 4) 선택: 실제 1라운드 (한도 소모)
    if '--round' in sys.argv:
        topic = sys.argv[sys.argv.index('--round') + 1] if len(sys.argv) > sys.argv.index('--round') + 1 else '배포 점검용 소재'
        print('\n실제 R1 호출 — 팀장 5명 API 를 1회씩 사용합니다:', topic)
        status, data, _ = call('POST', {'topic': topic, 'mode': 'fast', 'round': 1, 'notes': '', 'history': []})
        check('R1 응답', status == 200 and isinstance(data, dict) and data.get('ok'), status)
        if isinstance(data, dict):
            for r in data.get('results') or []:
                state = '완료 %sms' % r.get('ms') if r.get('ok') else '실패: ' + str(r.get('error'))
                print('  %s %-6s %s' % (r.get('emoji', ''), r.get('name', ''), state))
            check('응답 팀장 1명 이상', (data.get('okCount') or 0) > 0, data.get('okCount'))

    # 5) 선택: 실제 쇼츠 스튜디오 1회 (글쓰기 1회 + 검수 1회 + 유튜브 검색 1회 = 한도 소모)
    if '--studio' in sys.argv:
        ch = sys.argv[sys.argv.index('--studio') + 1] if len(sys.argv) > sys.argv.index('--studio') + 1 else 'kr'
        topic = '일본 편의점 도시락이 한국보다 두 배 비싼데도 줄 서는 이유'
        print('\n실제 쇼츠 제작실 호출 — 무료 AI 2회 + 유튜브 검색 1회를 씁니다:', ch, '/', topic)
        vid = sys.argv[sys.argv.index('--video') + 1] if '--video' in sys.argv else ''
        body = {'action': 'shorts_studio', 'channel': ch, 'topic': topic, 'notes': ''}
        if vid:
            body['selectedVideoId'] = vid
        status, data, _ = call('POST', body)
        check('shorts_studio 응답', status == 200 and isinstance(data, dict) and data.get('ok'), status)
        if isinstance(data, dict) and data.get('ok'):
            pack = data.get('package') or {}
            dopa = data.get('dopamine') or {}
            script = data.get('script') or {}
            clips = data.get('clips') or {}
            notion = data.get('notion') or {}
            check('대본 있음', bool(pack.get('script')), pack.get('script'))
            check('썸네일 문구 있음', bool(pack.get('thumbMain')), pack.get('thumbMain'))
            check('제목 있음', bool(pack.get('title')), pack.get('title'))
            check('고정 댓글 있음', bool(pack.get('pinnedComment')), pack.get('pinnedComment'))
            check('도파민 점수 0~10', isinstance(dopa.get('score'), int) and 0 <= dopa.get('score') <= 10, dopa.get('score'))
            check('노션 지침서 읽음', bool(notion.get('ok')), notion.get('error'))
            check('클립 검색 링크 3개', len(clips.get('searchLinks') or []) == 3, len(clips.get('searchLinks') or []))
            if vid:
                check('선택 영상 정보(selectedClip)', bool((data.get('selectedClip') or {}).get('videoId')), data.get('selectedClip'))
                check('선택 영상 근거 표기', bool(data.get('sourceNote')), data.get('sourceNote'))
            print('  도파민 %s/10 %s · %s자/%s초 · 글쓰기 %s · 검수 %s' % (
                dopa.get('score'), dopa.get('verdict'), script.get('charCount'), script.get('estSeconds'),
                data.get('providerLabel'), (dopa.get('reviewer') or {}).get('label')))
            print('  노션: ' + ', \n'.join(
                '  %s %s (수정 %s)' % (p.get('name'), p.get('title'), (p.get('lastEdited') or '')[:16]) for p in (notion.get('pages') or [])))
            for v in (clips.get('videos') or [])[:3]:
                print('  클립: ' + str(v.get('title'))[:60] + ' — ' + str(v.get('url')))

    # 6) 선택: 1단계 클립 후보 + 추천 주제 (유튜브 검색 2회 + 무료 AI 2회 = 한도 소모)
    if '--clips' in sys.argv:
        ch = sys.argv[sys.argv.index('--clips') + 1] if len(sys.argv) > sys.argv.index('--clips') + 1 else 'kr'
        topic = '일본 편의점 도시락이 한국보다 두 배 비싼데도 줄 서는 이유'
        print('\n1단계 clip_search — 유튜브 검색 + 무료 AI 요약:', ch, '/', topic)
        status, data, _ = call('POST', {'action': 'clip_search', 'channel': ch, 'topic': topic, 'notes': ''})
        check('clip_search 응답', status == 200 and isinstance(data, dict) and data.get('ok'), status)
        cands = (data or {}).get('candidates') or []
        check('클립 후보 4개 이상', len(cands) >= 4, len(cands))
        if cands:
            c0 = cands[0]
            check('후보 필드(videoId·url·thumbnail·durationSec·viewCount)',
                  bool(c0.get('videoId') and c0.get('url') and c0.get('thumbnail') and c0.get('durationSec') is not None),
                  {k: c0.get(k) for k in ('videoId', 'url', 'thumbnail', 'durationSec')})
            check('한국어 한 줄 요약', any((x.get('summaryKo') or '').strip() for x in cands), (c0.get('summaryKo') or '')[:60])
            for x in cands[:5]:
                print('  클립: ' + str(x.get('titleKo') or x.get('title'))[:54] + ' — ' + str(x.get('url')))
        print('\n추천 주제 topic_ideas:', ch)
        status, data, _ = call('POST', {'action': 'topic_ideas', 'channel': ch, 'avoid': []})
        check('topic_ideas 응답', status == 200 and isinstance(data, dict) and data.get('ok'), status)
        ideas = (data or {}).get('ideas') or []
        check('추천 주제 4~5개', 4 <= len(ideas) <= 5, len(ideas))
        linked = [x for x in ideas if (x.get('videoUrl') or x.get('videoId'))]
        check('실제 영상 연결 4개 이상', len(linked) >= 4, len(linked))
        for x in linked:
            if x.get('videoId'):
                check('연결 영상 URL 정상: ' + str(x.get('videoId')),
                      str(x.get('videoUrl', '')).find(str(x.get('videoId'))) > 0, x.get('videoUrl'))
            else:
                check('플랫폼 영상 URL 정상: ' + str(x.get('platform')),
                      str(x.get('videoUrl', '')).startswith('http'), x.get('videoUrl'))
        pfk = set(x.get('platform') for x in linked)
        check('플랫폼이 섞임(2종 이상)', len(pfk) >= 2, sorted(pfk))
        for it in ideas:
            print('  주제: ' + str(it.get('title'))[:60] + ' / ' + str(it.get('keywords'))[:40])
            if it.get('videoId'):
                print('    🎞 ' + str(it.get('videoTitleKo') or it.get('videoTitle'))[:54] +
                      ' (' + str(it.get('durationText') or '?') + ', 조회 ' + str(it.get('viewCount')) + ') — ' + str(it.get('videoUrl')))
        print('  영상 풀: ' + str((data or {}).get('sources')))

    # 6-1) 선택: 추천 주제만 단독 점검 (실제 영상 연결 확인)
    if '--ideas' in sys.argv:
        ch = sys.argv[sys.argv.index('--ideas') + 1] if len(sys.argv) > sys.argv.index('--ideas') + 1 else 'kr'
        print('\n추천 주제 topic_ideas (실제 영상 연결):', ch)
        status, data, _ = call('POST', {'action': 'topic_ideas', 'channel': ch, 'avoid': []})
        check('topic_ideas 응답', status == 200 and isinstance(data, dict) and data.get('ok'), status)
        ideas = (data or {}).get('ideas') or []
        check('추천 주제 4~5개', 4 <= len(ideas) <= 5, len(ideas))
        linked = [x for x in ideas if (x.get('videoUrl') or x.get('videoId'))]
        check('실제 영상 연결 4개 이상', len(linked) >= 4, len(linked))
        for it in ideas:
            print('  주제: ' + str(it.get('title'))[:60])
            if it.get('videoId'):
                print('    🎞 ' + str(it.get('videoId')) + ' — ' + str(it.get('videoTitleKo') or it.get('videoTitle'))[:50] +
                      ' (' + str(it.get('durationText') or '?') + ') ' + str(it.get('videoUrl')))
        print('  영상 풀: ' + str((data or {}).get('sources')))

    # 7) 선택: 🔁 제목만 다시 뽑기 (무료 AI 1회 = 한도 소모) — 이전 제목을 다시 내지 않는지
    if '--titles' in sys.argv:
        ch = sys.argv[sys.argv.index('--titles') + 1] if len(sys.argv) > sys.argv.index('--titles') + 1 else 'kr'
        script = ('일본 편의점 도시락 하나가 육백 엔, 우리 돈으로 오천오백 원입니다. 한국은 이천오백 원입니다. '
                  '두 배가 넘는데도 일본 직장인들은 점심마다 이걸 사 먹습니다. 이유는 반찬 여덜 칸과 온도 관리에 있습니다. '
                  '이천 원 더 내고 여덜 가지 반찬을 사는 셈입니다. 그런데 지금 일본에서는 이 도시락 가격이 또 오르고 있습니다.')
        avoid = ['일본 편의점 도시락, 한국의 두 배', '도시락 하나에 육천 엔']
        print('\n제목만 다시 뽑기 호출 — 무료 AI 1회를 씁니다:', ch)
        status, data, _ = call('POST', {'action': 'shorts_titles', 'channel': ch, 'topic': '일본 편의점 도시락 가격이 한국의 두 배인데도 줄이 길다',
                                       'script': script, 'avoidTitles': avoid,
                                       'current': {'title': avoid[0], 'thumbMain': '두 배 가격', 'thumbSub': '줄은 더 길다',
                                                   'pinnedTitle': ['도시락 육천 엔', '한국은 이천오백 원']}})
        check('shorts_titles 응답', status == 200 and isinstance(data, dict) and data.get('ok'), status)
        if isinstance(data, dict) and data.get('ok'):
            t = data.get('titles') or {}
            check('새 제목 있음', bool((t.get('title') or '').strip()), t.get('title'))
            check('상단 고정 제목 2줄', len(t.get('pinnedTitle') or []) == 2, t.get('pinnedTitle'))
            overlap = [x for x in [t.get('title'), t.get('thumbMain'), t.get('thumbSub')] if x and x in avoid]
            check('이전 제목 재사용 없음', not overlap, overlap)
            check('각도 표기(angle)', bool(t.get('angle')), t.get('angle'))
            dop = data.get('dopamine') or {}
            check('도파민 재채점 점수(0~10)', isinstance(dop.get('score'), int) and 0 <= dop.get('score') <= 10, dop)
            check('도파민 판정(PASS/FAIL)', str(dop.get('verdict')) in ('PASS', 'FAIL'), dop.get('verdict'))
            check('반려 여부(needsRewrite) 필드', 'needsRewrite' in dop, dop.keys())
            print('  제목: %s / 썸네일: %s / 각도: %s' % (t.get('title'), t.get('thumbMain'), t.get('angle')))
            print('  도파민: %s/10 %s %s (검수 %s)' % (dop.get('score'), dop.get('verdict'),
                                                    '반려' if dop.get('needsRewrite') else 'PASS',
                                                    (dop.get('reviewer') or {}).get('label') or '-'))

    failed = [r for r in results if not r[1]]
    print('\n%d개 검사 · 통과 %d · 실패 %d' % (len(results), len(results) - len(failed), len(failed)))
    if missing:
        print('→ 위 Secret 을 supabase secrets set 으로 넣고 함수를 다시 배포하세요.')
        sys.exit(2)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
