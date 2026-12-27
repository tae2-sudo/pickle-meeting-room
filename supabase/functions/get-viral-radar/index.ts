// ──────────────────────────────────────────────────────────────
//  Supabase Edge Function · get-viral-radar
//  [📥 제작 접수 & 레이더] 방의 상단 '⚡ 실시간 바이럴 레이더'가 호출하는 함수.
//
//  · 구글 뉴스 RSS(공개 뉴스)를 채널별 검색어로 읽어 최근 96시간 안의 기사를 모은다.
//    (X 연동 토큰이 Secrets 에 있으면 X 최근 검색도 함께 시도하고, 없으면 뉴스만 쓴다)
//  · Gemini 무료 키가 있으면 제목·요약을 쇼츠 소재로 쓰기 좋게 1~2줄로 다듬고
//    채널 적합도 점수를 매긴다. 키가 없거나 실패하면 RSS 원문 요약으로 대신한다.
//  · API 키는 이 함수의 Edge Function Secrets 에만 있고 브라우저·저장소에는 없다.
//  · 보안: 허용한 Origin 에만 CORS, APP_ACCESS_KEY 가 있으면 x-app-key 가 맞아야 응답.
//  · 5분 캐시: 버튼 연타·여러 탭이 구글 뉴스를 반복해서 때리지 않게 한다.
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any
import { channelByKey } from "../_shared/channels.ts";

type Dict = Record<string, any>;

const ALLOWED_ORIGINS = ["https://tae2-sudo.github.io"];
const LOCAL_ORIGIN_RE = /^http:\/\/(?:localhost|127\.0\.0\.1)(?::\d{1,5})?$/;
const APP_ACCESS_KEY = (Deno.env.get("APP_ACCESS_KEY") || "").trim();

function isAllowedOrigin(origin: string): boolean {
  if (!origin) return false;
  if (LOCAL_ORIGIN_RE.test(origin)) return true;
  if (ALLOWED_ORIGINS.includes(origin)) return true;
  return (Deno.env.get("APP_ALLOWED_ORIGINS") || "")
    .split(",")
    .map((s) => s.trim().replace(/\/$/, ""))
    .filter(Boolean)
    .includes(origin);
}

function corsHeaders(req: Request): Record<string, string> {
  const headers: Record<string, string> = {
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type, x-app-key",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin, x-app-key",
  };
  const origin = req.headers.get("origin") || "";
  if (isAllowedOrigin(origin)) headers["Access-Control-Allow-Origin"] = origin;
  return headers;
}

function appKeyMatches(got: string): boolean {
  if (!APP_ACCESS_KEY) return true;
  if (got.length !== APP_ACCESS_KEY.length) return false;
  let diff = 0;
  for (let i = 0; i < got.length; i++) diff |= got.charCodeAt(i) ^ APP_ACCESS_KEY.charCodeAt(i);
  return diff === 0;
}

function originRejected(req: Request): Response | null {
  const origin = req.headers.get("origin") || "";
  if (!origin || isAllowedOrigin(origin)) return null;
  return new Response(null, { status: 403, headers: corsHeaders(req) });
}

function rejectUnauthorized(req: Request): Response | null {
  const blocked = originRejected(req);
  if (blocked) return blocked;
  if (!appKeyMatches((req.headers.get("x-app-key") || "").trim())) {
    return json(req, { ok: false, error: "unauthorized", message: "x-app-key 헤더가 필요합니다." }, 401);
  }
  return null;
}

function json(req: Request, body: unknown, status: number, extra: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders(req), "Content-Type": "application/json; charset=utf-8", ...extra },
  });
}

// ────────────────────────────── 채널 정의 ──────────────────────────────
const CHANNELS: Dict = {
  kr: {
    key: "kr", label: "별별해외이슈", short: "KR", flag: "🇰🇷",
    queries: [
      { q: "한국 외국인 반응", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "한국 여행 외국인", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "K-푸드 인기", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "한국 문화 해외", hl: "ko", gl: "KR", ceid: "KR:ko" },
    ],
  },
  jp: {
    key: "jp", label: "엑스의 고백", short: "XG", flag: "🗣",
    // 2026-12-05 ショッと見て → 엑스의 고백. 이제 일본어 채널이 아니라
    // 40대 퇴직·자영업·현실 고백 한국어 채널이다(2026-12-06).
    queries: [
      { q: "자영업 폐업", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "퇴직금 창업 실패", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "소상공인 임대료", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "40대 퇴직 재취업", hl: "ko", gl: "KR", ceid: "KR:ko" },
    ],
  },
  sk: {
    key: "sk", label: "숏까뜨", short: "숏까뜨", flag: "🎬",
    queries: [
      { q: "아이돌 화제", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "연예 논란", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "K팝 신기록", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "방송 화제", hl: "ko", gl: "KR", ceid: "KR:ko" },
    ],
  },
  gt: {
    key: "gt", label: "방구석테레비", short: "GT", flag: "📺",
    // 추억의 드라마·명장면 채널 — 옛 드라마 화제·재조명 기사를 찾는다.
    queries: [
      { q: "옛 드라마 명장면", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "드라마 재조명 화제", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "모래시계 드라마", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "추억의 드라마 명대사", hl: "ko", gl: "KR", ceid: "KR:ko" },
    ],
  },
  c404: {
    key: "c404", label: "케이스 404", short: "C404", flag: "🕵️",
    // 미스터리·미제사건 실화 다큐 롱폼 — 장기 미제·실종·재수사로 다시 회자되는 사건 기사를 찾는다.
    queries: [
      { q: "미제사건", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "장기미제 사건", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "실종 사건 전말", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "일본 미제사건", hl: "ko", gl: "KR", ceid: "KR:ko" },
      { q: "재수사 사건", hl: "ko", gl: "KR", ceid: "KR:ko" },
    ],
    must: ["미제", "미해결", "실종", "용의자", "범인", "재수사"],
  },
};

// 2026-12-06 — 채널 이름·깃발·짧은 코드는 `_shared/channels.ts` 한 곳에서 온다.
// (검색어·필수 키워드는 채널별 편집 내용이라 여기에 둔다.)
for (const [localKey, def] of Object.entries(CHANNELS)) {
  const shared = channelByKey(localKey);
  if (!shared) continue;
  def.label = shared.label;
  def.flag = shared.flag;
  def.short = shared.short;
}

const CACHE_TTL_MS = 5 * 60_000;
const FORCE_MIN_MS = 15_000;
const FRESH_MS = 96 * 3600_000;
const PER_CHANNEL = 6;
const HTTP_TIMEOUT = 12_000;

let cache: { at: number; payload: Dict } | null = null;

// ────────────────────────────── RSS ──────────────────────────────
function decodeEntities(s: string): string {
  return String(s || "")
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replace(/<[^>]+>/g, "")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'").replace(/&apos;/g, "'").replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/\s+/g, " ")
    .trim();
}

function tag(block: string, name: string): string {
  const m = block.match(new RegExp(`<${name}[^>]*>([\\s\\S]*?)</${name}>`, "i"));
  return m ? decodeEntities(m[1]) : "";
}

async function fetchFeed(query: Dict): Promise<Dict[]> {
  const url = `https://news.google.com/rss/search?q=${encodeURIComponent(query.q)}` +
    `&hl=${query.hl}&gl=${query.gl}&ceid=${encodeURIComponent(query.ceid)}`;
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), HTTP_TIMEOUT);
  try {
    const res = await fetch(url, {
      signal: ctl.signal,
      headers: { "User-Agent": "pickle-meeting-room/viral-radar (+https://tae2-sudo.github.io/pickle-meeting-room/)" },
    });
    if (!res.ok) return [];
    const xml = await res.text();
    const out: Dict[] = [];
    const items = xml.match(/<item>[\s\S]*?<\/item>/g) || [];
    for (const item of items) {
      const title = tag(item, "title");
      const link = tag(item, "link") || (item.match(/<link>([\s\S]*?)<\/link>/i) || [])[1] || "";
      const pub = tag(item, "pubDate");
      const desc = tag(item, "description");
      const source = tag(item, "source");
      const publishedAt = pub ? Date.parse(pub) : 0;
      if (!title) continue;
      out.push({
        title: title.replace(/\s+-\s+[^-]{2,40}$/, "").trim(), // 구글뉴스가 붙이는 ' - 언론사' 제거
        url: link,
        sourceName: source || "뉴스",
        source: "news",
        description: desc.replace(new RegExp(escapeRegExp(title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")), "g"), "").slice(0, 300),
        publishedAt: publishedAt || 0,
      });
    }
    return out;
  } catch (_e) {
    return [];
  } finally {
    clearTimeout(timer);
  }
}

function escapeRegExp(s: string): string {
  return String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// ────────────────────────────── Gemini 요약(선택) ──────────────────────────────
function geminiKeys(): string[] {
  return ["GEMINI_API_KEY", "GEMINI_FREE_4_API_KEY", "GEMINI_FREE_3_API_KEY", "GEMINI_BACKUP_API_KEY",
    "GEMINI_FREE_5_API_KEY", "GEMINI_FREE_6_API_KEY", "GEMINI_FREE_7_API_KEY", "GEMINI_FREE_8_API_KEY",
    "GEMINI_FREE_9_API_KEY", "GEMINI_FREE_10_API_KEY"]
    .map((k) => (Deno.env.get(k) || "").trim())
    .filter(Boolean);
}

async function geminiRefine(items: Dict[]): Promise<Dict[]> {
  const keys = geminiKeys();
  if (!keys.length || !items.length) return items;
  const model = Deno.env.get("GEMINI_MODEL") || "gemini-3.5-flash-lite";
  const payload = items.slice(0, 18).map((it, i) => ({
    i,
    ch: it.channelLabel,
    title: it.title,
    desc: String(it.description || it.summary || "").slice(0, 160),
  }));
  const prompt =
    `너는 한국 쇼츠·롱폼 채널 5개(별별해외이슈 KR·엑스의 고백(40대 자영업 현실 고백)·숏까뜨(연예 이슈)·방구석테레비(추억의 드라마 명장면)·케이스 404(미스터리·미제사건 실화 다큐 롱폼))의 소재 편집자다.\n` +
    `아래 뉴스 목록을 쇼츠·롱폼 소재로 쓸 수 있게 정리해라. 각 항목에 대해\n` +
    `- summary: 한국어 1~2문장(최대 90자). 왜 화제인지, 무엇이 놀라운지. 과장·거짓 금지.\n` +
    `- score: 0~100 정수. 0.5초 스크롤 정지력(자극도) 기준.\n` +
    `반드시 JSON 배열만 출력: [{"i":0,"summary":"...","score":72}]\n` +
    `입력: ${JSON.stringify(payload)}`;
  for (const key of keys.slice(0, 3)) {
    try {
      const res = await fetch(
        `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${key}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            contents: [{ role: "user", parts: [{ text: prompt }] }],
            generationConfig: { temperature: 0.4, maxOutputTokens: 2048, responseMimeType: "application/json" },
          }),
        },
      );
      if (!res.ok) continue;
      const data = await res.json();
      const text = data?.candidates?.[0]?.content?.parts?.map((p: Dict) => p.text || "").join("") || "";
      const arr = JSON.parse(text.replace(/^```json\s*|```$/g, "").trim());
      if (!Array.isArray(arr)) continue;
      const byIndex = new Map<number, Dict>();
      for (const row of arr) {
        if (typeof row?.i === "number") byIndex.set(row.i, row);
      }
      return items.map((it, i) => {
        const row = byIndex.get(i);
        if (!row) return it;
        return {
          ...it,
          summary: String(row.summary || it.summary).slice(0, 140),
          score: Number.isFinite(Number(row.score)) ? Math.max(0, Math.min(100, Number(row.score))) : it.score,
          refined: true,
        };
      });
    } catch (_e) {
      // 다음 키로
    }
  }
  return items;
}

// ────────────────────────────── 조립 ──────────────────────────────
function normTitle(t: string): string {
  return String(t).toLowerCase().replace(/[^0-9a-z가-힣ぁ-ゖァ-ヺ一-龥]/g, "");
}

function heatScore(item: Dict): number {
  const ageH = Math.max(0, (Date.now() - (item.publishedAt || Date.now())) / 3600_000);
  const freshness = Math.max(0, 60 - ageH * 1.6);
  const title = item.title || "";
  let spice = 0;
  const SPICY = ["논란", "경악", "충격", "화제", "폭발", "역대", "1위", "첫", "공개", "발표", "매진", "급증", "돌파", "확산", "열풍", "대박", "실화"];
  for (const w of SPICY) if (title.includes(w)) spice += 4;
  const dup = Math.min(12, (item.dupCount || 1) * 3);
  return Math.round(Math.min(100, freshness + Math.min(20, spice) + dup));
}

async function buildPayload(force: boolean): Promise<Dict> {
  const jobs: Promise<Dict[]>[] = [];
  const meta: Dict[] = [];
  for (const ch of Object.values(CHANNELS)) {
    for (const q of ch.queries) {
      jobs.push(fetchFeed(q));
      meta.push(ch);
    }
  }
  const results = await Promise.all(jobs);

  const seen = new Map<string, Dict>();
  for (let j = 0; j < results.length; j++) {
    const ch = meta[j];
    for (const row of results[j]) {
      const age = Date.now() - (row.publishedAt || 0);
      if (!row.publishedAt || age > FRESH_MS || age < -3600_000) continue;
      const key = normTitle(row.title).slice(0, 60);
      if (!key) continue;
      const prev = seen.get(key);
      if (prev) {
        prev.dupCount = (prev.dupCount || 1) + 1;
        // 다른 채널 검색에서도 잡힌 기사는 채널 후보를 함께 적어 둔다
        if (prev.channel !== ch.key) prev.also = Array.from(new Set([...(prev.also || []), ch.key]));
        continue;
      }
      seen.set(key, {
        id: key.slice(0, 16),
        channel: ch.key,
        channelLabel: ch.label,
        channelShort: ch.short,
        channelFlag: ch.flag,
        title: row.title.slice(0, 120),
        summary: (row.description || row.title).slice(0, 140),
        url: row.url,
        source: row.source,
        sourceName: row.sourceName,
        publishedAt: row.publishedAt,
        dupCount: 1,
      });
    }
  }

  const allItems = Array.from(seen.values());
  /* 채널별로 자극도·최신 순 상위 N개를 뽑은 뒤, 한 채널이 목록을 독차지하지 않게 번갈아 섞는다 */
  const buckets: Dict[][] = Object.values(CHANNELS).map((ch) =>
    allItems
      .filter((it) => {
        if (it.channel !== ch.key) return false;
        const must: string[] = ch.must || [];
        if (must.length) {
          const hay = `${it.title} ${it.summary}`;
          if (!must.some((m) => hay.includes(m))) return false;
        }
        return true;
      })
      .map((it): Dict => ({ ...it, score: heatScore(it) }))
      .sort((a, b) => (b.score - a.score) || (b.publishedAt - a.publishedAt))
      .slice(0, PER_CHANNEL)
  );
  const picked: Dict[] = [];
  for (let i = 0; i < PER_CHANNEL; i++) {
    for (const b of buckets) if (b[i]) picked.push(b[i]);
  }

  const refined = await geminiRefine(picked.slice(0, 18));
  const finalItems = refined.map((it) => ({
    id: it.id,
    channel: it.channel,
    title: it.title,
    summary: it.summary,
    url: it.url,
    source: it.source,
    sourceName: it.sourceName,
    publishedAt: new Date(it.publishedAt).toISOString(),
    ageMinutes: Math.max(0, Math.round((Date.now() - it.publishedAt) / 60000)),
    score: it.score,
    also: it.also || [],
  }));

  return {
    ok: true,
    fetchedAt: new Date().toISOString(),
    channels: Object.fromEntries(
      Object.values(CHANNELS).map((c) => [c.key, { key: c.key, label: c.label, short: c.short, flag: c.flag }]),
    ),
    items: finalItems,
    counts: finalItems.reduce((acc: Dict, it) => {
      acc[it.channel] = (acc[it.channel] || 0) + 1;
      return acc;
    }, {}),
    sources: ["뉴스"],
    forced: force,
  };
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") {
    const blocked = originRejected(req);
    if (blocked) return blocked;
    return new Response("ok", { status: 200, headers: corsHeaders(req) });
  }
  const denied = rejectUnauthorized(req);
  if (denied) return denied;
  if (req.method !== "GET" && req.method !== "POST") {
    return json(req, { ok: false, error: "method_not_allowed" }, 405);
  }

  const url = new URL(req.url);
  const force = url.searchParams.get("refresh") === "1" || url.searchParams.get("force") === "1";
  const now = Date.now();
  if (cache) {
    const age = now - cache.at;
    if ((!force && age < CACHE_TTL_MS) || age < FORCE_MIN_MS) {
      return json(req, { ...cache.payload, cached: true, cacheAgeSeconds: Math.round(age / 1000) }, 200, { "X-Cache": "HIT" });
    }
  }

  try {
    const payload = await buildPayload(force);
    cache = { at: Date.now(), payload };
    return json(req, payload, 200, { "Cache-Control": "public, max-age=60", "X-Cache": "MISS" });
  } catch (err) {
    console.error("get-viral-radar failed:", err);
    return json(req, {
      ok: false,
      error: "radar_failed",
      message: String((err as Error)?.message || err),
      stack: String((err as Error)?.stack || "").split("\n").slice(0, 6),
      fetchedAt: new Date().toISOString(),
    }, 502);
  }
});
