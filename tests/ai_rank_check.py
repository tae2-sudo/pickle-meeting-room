#!/usr/bin/env python3
"""AI 팀장 순위 · 오피스 '나라' 점검.

화면에 순위와 팀원이 제대로 들어갔는지 소스에서 확인한다.

  python3 tests/ai_rank_check.py

검사 항목
- app.js: `AI_RANK` 7개 순위 · provider → 순위 매핑(Upstage 1 · Gemini 4키 2 · Cohere 3 · EXAONE 4 ·
  Cloudflare/Requesty 5 · Groq 6 · OpenRouter/Z.AI 7) · 순위 없는 제공자(Pixabay·Cloud TTS)는 배지 없음
- app.js: `sortQuotas` 가 순위대로 정렬하는지 (Upstage → Gemini → Cohere → … → Pixabay)
- index.html: `#quotaRankBoard` · 제작 접수 '담당 비서'에 @나라
- styles.css · studio.css: 순위 배지·나라 칩 스타일
- office.js: TEAM 9명에 나라(🍊 · avatar-nara.png) · 비서실 team 포함 · MEET_SPOTS 가 인원수만큼 · people.nara
- assets/office/avatar-nara.png 존재(투명 PNG)
- '8명' 로 남은 옛 표기가 없는지
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
fails: list[str] = []


def ok(cond: bool, msg: str) -> None:
    if not cond:
        fails.append(msg)


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def slice_between(src: str, start: str, end: str) -> str:
    i = src.index(start)
    j = src.index(end, i)
    return src[i:j]


def js_eval(js: str):
    """quickjs 로 식 하나를 평가한다. node 는 쓰지 않는다(이 저장소 CI 는 python 만 돈다)."""
    try:
        import quickjs  # type: ignore
    except ImportError:
        print("[skip] quickjs 가 없어 JS 로직 점검을 건너뜁니다 — `pip install quickjs`")
        return None
    ctx = quickjs.Context()
    ctx.set_memory_limit(256 * 1024 * 1024)
    return json.loads(str(ctx.eval(js)))


def main() -> int:
    app = read("app.js")
    office = read("office.js")
    index = read("index.html")
    styles = read("styles.css")
    studio = read("studio.css")

    # ── 1. AI_RANK · aiRankOf · sortQuotas ─────────────────────────
    block = slice_between(app, "/* ── AI 팀장 실사용 순위", "  function quotaRoom() {")
    sort_fn = slice_between(app, "  function sortQuotas() {", "  function quotaCounts() {")
    js = """
var $ = function () { return { innerHTML: '' }; };
function esc(s) { return String(s == null ? '' : s); }
%s
%s
var state = { quotas: [
  { provider: 'pixabay', label: 'Pixabay', sortOrder: 120 },
  { provider: 'gcloud_tts', label: 'Google Cloud TTS', sortOrder: 130 },
  { provider: 'openrouter', label: 'OpenRouter', sortOrder: 10 },
  { provider: 'zai', label: 'Z.AI (GLM)', sortOrder: 80 },
  { provider: 'groq', label: 'Groq', sortOrder: 20 },
  { provider: 'requesty', label: 'Requesty', sortOrder: 100 },
  { provider: 'cloudflare', label: 'Cloudflare Workers AI', sortOrder: 110 },
  { provider: 'exaone', label: 'EXAONE', sortOrder: 90 },
  { provider: 'cohere', label: 'Cohere', sortOrder: 60 },
  { provider: 'upstage', label: 'Upstage', sortOrder: 70 },
  { provider: 'gemini_free_3', label: 'Gemini (3호)', sortOrder: 50 },
  { provider: 'gemini', label: 'Gemini (기본)', sortOrder: 30 }
] };
sortQuotas();
JSON.stringify({
  ranks: {
    upstage: (aiRankOf('upstage') || {}).rank || null,
    gemini: (aiRankOf('gemini') || {}).rank || null,
    gemini_free_4: (aiRankOf('gemini_free_4') || {}).rank || null,
    cohere: (aiRankOf('cohere') || {}).rank || null,
    exaone: (aiRankOf('exaone') || {}).rank || null,
    cloudflare: (aiRankOf('cloudflare') || {}).rank || null,
    requesty: (aiRankOf('requesty') || {}).rank || null,
    groq: (aiRankOf('groq') || {}).rank || null,
    openrouter: (aiRankOf('openrouter') || {}).rank || null,
    zai: (aiRankOf('zai') || {}).rank || null,
    pixabay: (aiRankOf('pixabay') || {}).rank || null,
    gcloud_tts: (aiRankOf('gcloud_tts') || {}).rank || null
  },
  order: state.quotas.map(function (q) { return q.provider; }),
  count: AI_RANK.length
})
""" % (block, sort_fn)
    res = js_eval(js)
    if res:
        want_ranks = {
            "upstage": 1, "gemini": 2, "gemini_free_4": 2, "cohere": 3, "exaone": 4,
            "cloudflare": 5, "requesty": 5, "groq": 6, "openrouter": 7, "zai": 7,
            "pixabay": None, "gcloud_tts": None,
        }
        for k, v in want_ranks.items():
            ok(res["ranks"][k] == v, f"AI_RANK {k} 순위가 {v} 가 아닙니다 ({res['ranks'][k]})")
        ok(res["count"] == 7, f"AI_RANK 는 7순위여야 합니다 ({res['count']})")
        order = res["order"]
        # 순위 1 → 2 → 3 → 4 → 5 → 6 → 7 → 순위 없음
        ok(order[0] == "upstage", f"카드 1번이 Upstage 가 아닙니다 ({order[:3]})")
        ok(order.index("upstage") < order.index("gemini"), "Gemini 가 Upstage 보다 앞에 있습니다")
        ok(order.index("cohere") < order.index("exaone"), "Cohere 가 EXAONE 보다 뒤에 있습니다")
        ok(order.index("exaone") < order.index("requesty"), "EXAONE 이 Cloudflare/Requesty 보다 뒤에 있습니다")
        ok(order.index("requesty") < order.index("groq"), "Groq 이 5위보다 앞에 있습니다")
        ok(order.index("groq") < order.index("openrouter"), "OpenRouter 가 Groq 보다 앞에 있습니다")
        ok(order[-2:] == ["pixabay", "gcloud_tts"], f"순위 없는 제공자는 맨 뒤여야 합니다 ({order[-2:]})")

    # ── 2. HTML · CSS ─────────────────────────────────────────────
    ok('id="quotaRankBoard"' in index, "index.html 에 #quotaRankBoard 가 없습니다")
    ok(re.search(r'name="intakeAssistant" value="나라"', index) is not None,
       "제작 접수 '담당 비서'에 @나라 칩이 없습니다")
    ok(".s-mini.nara" in studio, "studio.css 에 .s-mini.nara 색이 없습니다")
    ok(".q-rank" in styles and ".q-rankboard" in styles, "styles.css 에 순위 배지/순위판 스타일이 없습니다")

    # ── 3. office.js 팀 ──────────────────────────────────────────
    team = slice_between(office, "var TEAM = [", "  /* ── 방 이름표 ── */")
    ids = re.findall(r"id: '([a-z]+)'", team)
    ok(len(ids) == 9, f"TEAM 은 9명이어야 합니다 ({len(ids)}명: {ids})")
    ok("nara" in ids, "TEAM 에 나라가 없습니다")
    ok(re.search(r"id: 'nara'.*?av: 'avatar-nara\.png'", team, re.S) is not None,
       "나라 아바타 파일 참조가 없습니다")
    ok("emoji: '🍊'" in team, "나라 이모지 🍊 가 없습니다")
    ok(re.search(r"id: 'biseo'.*?team: \[[^\]]*'nara'", office, re.S) is not None,
       "비서실(ROOMS) team 에 나라가 없습니다")
    spots = slice_between(office, "var MEET_SPOTS = [", "];")
    ok(spots.count("[") - 1 >= len(ids), f"MEET_SPOTS({spots.count('[') - 1})가 인원수({len(ids)})보다 적습니다")
    ok("people.nara" in office, "업무 관제(people)에 나라 칸이 없습니다")
    ok(re.search(r"TRIPS = \{.*?\bnara:", office, re.S) is not None, "TRIPS 에 nara 산책 코스가 없습니다")
    ok("'8명" not in app and "8명 참석" not in office, "옛 '8명' 표기가 남아 있습니다")

    avatar = ROOT / "assets" / "office" / "avatar-nara.png"
    ok(avatar.exists(), "assets/office/avatar-nara.png 가 없습니다")
    if avatar.exists():
        try:
            from PIL import Image  # type: ignore

            im = Image.open(avatar)
            ok(im.mode == "RGBA", f"나라 아바타가 투명 PNG 가 아닙니다 ({im.mode})")
            ok(im.size[1] > im.size[0], f"나라 아바타가 세로형이 아닙니다 ({im.size})")
        except ImportError:
            pass

    if fails:
        print("\n".join("✗ " + f for f in fails))
        print(f"\n실패 {len(fails)}건")
        return 1
    print("결과: 전부 통과 — AI 팀장 순위 7단계 · 카드 정렬 · 담당 비서 @나라 · 오피스 9명")
    return 0


if __name__ == "__main__":
    sys.exit(main())
