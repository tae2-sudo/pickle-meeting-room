#!/usr/bin/env python3
"""비서 통합 회의실 · 🔥 대박 공식 분석(get-studio-formula) 배포 점검

배포한 Edge Function 이 5채널 스튜디오 Top3 · 대박 공식 3 · 추천 소재 3 을
정상으로 돌려주는지 확인합니다. GET 만 쓰고, 기본은 서버 캐시(3시간)를 그대로
읽으므로 유튜브 할당량·Gemini 무료 한도를 거의 쓰지 않습니다(피클 토큰 0).

  python3 tests/studio_formula_check.py            # 캐시 그대로 점검
  python3 tests/studio_formula_check.py --refresh   # 지금 새로 계산해 점검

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
WANT = ('kr', 'jp', 'sk', 'gt', 'c404')


def read_config():
    src = open(CONFIG, encoding='utf-8').read()
    anon = re.search(r"supabaseAnonKey: '([^']+)'", src).group(1)
    url = re.search(r"formulaFunctionUrl: '([^']+)'", src)
    base = re.search(r"supabaseUrl: '([^']+)'", src).group(1)
    return anon, (url.group(1) if url else base + '/functions/v1/get-studio-formula')


def call(url, anon, refresh=False):
    if refresh:
        url += ('&' if '?' in url else '?') + 'refresh=1'
    req = urllib.request.Request(url, headers={
        'apikey': anon,
        'Authorization': 'Bearer ' + anon,
        'Origin': ORIGIN,
    })
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            return res.status, dict(res.headers), json.loads(res.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        raw = e.read().decode('utf-8', 'replace')
        try:
            body = json.loads(raw)
        except Exception:
            body = None
        return e.code, dict(e.headers), body


def main():
    refresh = '--refresh' in sys.argv
    anon, url = read_config()
    status, headers, body = call(url, anon, refresh)

    if headers.get('Access-Control-Allow-Origin') != ORIGIN:
        print('✗ CORS 헤더 없음 (Origin 응답이 %r)' % headers.get('Access-Control-Allow-Origin'))
        return 3
    if status != 200 or not body or not body.get('ok'):
        print('✗ get-studio-formula 응답 이상:', status, (body or {}).get('message'))
        return 1

    channels = body.get('channels') or []
    got = {c.get('key') for c in channels}
    bad = 0
    print('✓ get-studio-formula  HTTP %d · %d채널 · 캐시 %s · %.1fs' % (
        status, len(channels), 'HIT' if body.get('cached') else 'MISS', (body.get('tookMs') or 0) / 1000))
    for key in WANT:
        if key not in got:
            print('✗ 채널 누락:', key)
            bad = 1

    for c in channels:
        top = c.get('top') or []
        forms = c.get('formulas') or []
        recs = c.get('recommendations') or []
        an = c.get('analytics') or {}
        ai = c.get('ai') or {}
        line = '   - %-2s %-10s Top%d · 공식%d · 추천%d · 스튜디오 %s · AI %s' % (
            c.get('key'), c.get('label'), len(top), len(forms), len(recs),
            'OK' if an.get('ok') else '실패', (ai.get('model') or ai.get('provider') or '—'))
        print(line)
        if c.get('error'):
            # 전용 토큰이 아직 없는 채널(케이스 404)은 공개 데이터만·스튜디오 지표 없음이 정상이다
            if c.get('key') == 'c404' and '시크릿' in c['error']:
                print('     · 전용 토큰 없음 — 스튜디오 지표 생략:', c['error'])
                continue
            print('     ✗ 채널 오류:', c['error'])
            bad = 1
            continue
        if len(top) == 0:
            print('     · 공개 영상 없음(신규 채널이면 정상)')
        if len(forms) != 3 or len(recs) != 3:
            print('     ✗ 공식/추천이 3개가 아님')
            bad = 1
        for v in top:
            print('     %d위 %s | 조회 %s · 구독 %s · 유지 %s%% · 참여 %s%%%s' % (
                v.get('rank'), (v.get('title') or '')[:34], v.get('views'),
                v.get('subscribersGained'), v.get('averageViewPercentage'),
                v.get('engagementPct'), ' (집계 중)' if v.get('dataPending') else ''))
        for f in forms:
            print('     🔥', f.get('name'), '—', (f.get('evidence') or '')[:70])
        for r in recs:
            print('     💡', (r.get('title') or '')[:46], '|', (r.get('hook') or '')[:40])

    warnings = body.get('warnings') or []
    if warnings:
        print('   경고:', ' / '.join(warnings)[:400])
    return bad


if __name__ == '__main__':
    sys.exit(main())
