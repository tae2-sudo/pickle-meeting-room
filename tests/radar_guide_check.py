#!/usr/bin/env python3
"""비서 통합 회의실 · 📥 제작 접수 & 레이더 · 📋 4채널 지침서 배포 점검

배포한 Edge Function 두 개가 살아 있는지 확인합니다. GET 만 쓰므로
Gemini/노션 한도를 거의 소모하지 않고 피클 토큰도 쓰지 않습니다.

  python3 tests/radar_guide_check.py            # 두 함수 점검
  python3 tests/radar_guide_check.py --refresh   # 캐시를 건너뛰고 새로 읽기

종료코드 0 = 모두 정상, 1 = 응답 이상, 3 = CORS 차단.
"""
import json
import re
import sys
import urllib.error
import urllib.request

HERE = __file__.rsplit('/', 1)[0] if '/' in __file__ else '.'
CONFIG = HERE + '/../config.js'
ORIGIN = 'https://tae2-sudo.github.io'


def read_config():
    src = open(CONFIG, encoding='utf-8').read()
    anon = re.search(r"supabaseAnonKey: '([^']+)'", src).group(1)
    radar = re.search(r"radarFunctionUrl: '([^']+)'", src)
    guide = re.search(r"guideFunctionUrl: '([^']+)'", src)
    base = re.search(r"supabaseUrl: '([^']+)'", src).group(1)
    return anon, (radar.group(1) if radar else base + '/functions/v1/get-viral-radar'), \
        (guide.group(1) if guide else base + '/functions/v1/get-channel-guide')


def call(url, anon, refresh=False):
    if refresh:
        url += ('&' if '?' in url else '?') + 'refresh=1'
    req = urllib.request.Request(url, headers={
        'apikey': anon,
        'Authorization': 'Bearer ' + anon,
        'Origin': ORIGIN,
    })
    try:
        with urllib.request.urlopen(req, timeout=90) as res:
            return res.status, dict(res.headers), json.loads(res.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), None


def main():
    refresh = '--refresh' in sys.argv
    anon, radar_url, guide_url = read_config()
    bad = 0

    status, headers, body = call(radar_url, anon, refresh)
    if headers.get('Access-Control-Allow-Origin') != ORIGIN:
        print('✗ 레이더 CORS 헤더 없음 (Origin 응답이 %r)' % headers.get('Access-Control-Allow-Origin'))
        return 3
    if status != 200 or not body or not body.get('ok'):
        print('✗ 레이더 응답 이상:', status, (body or {}).get('message'))
        bad = 1
    else:
        counts = body.get('counts') or {}
        print('✓ get-viral-radar  HTTP %d · %d건 %s' % (status, len(body.get('items') or []), counts))
        for it in (body.get('items') or [])[:4]:
            print('   -', it['channel'], '|', it['title'][:44], '|', it['sourceName'])

    status, headers, body = call(guide_url, anon, refresh)
    if headers.get('Access-Control-Allow-Origin') != ORIGIN:
        print('✗ 지침서 CORS 헤더 없음')
        return 3
    if status != 200 or not body or not body.get('ok'):
        print('✗ 지침서 응답 이상:', status, (body or {}).get('message'))
        bad = 1
    else:
        cards = body.get('cards') or []
        print('✓ get-channel-guide  HTTP %d · 카드 %d장' % (status, len(cards)))
        for c in cards:
            values = ' · '.join('%s %s' % (p.get('label'), p.get('value')) for p in c.get('pills') or [])
            print('   -', c['label'], '(%s)' % c.get('source'), values[:100])

    return bad


if __name__ == '__main__':
    sys.exit(main())
