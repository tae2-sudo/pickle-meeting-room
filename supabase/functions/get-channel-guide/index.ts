// ──────────────────────────────────────────────────────────────
//  Supabase Edge Function · get-channel-guide
//  [📋 5채널 지침서] 방이 호출하는 함수.
//
//  · 노션의 최신 제작 규격 문서를 읽어 5개 채널 카드(길이·목소리·자막·예약 시간 등)로 정리해 돌려준다.
//      KR  → '02 - 채널 규칙 요약 (마스터 지침서)' 의 별별해외이슈 절
//      엑스의 고백 → 같은 문서의 엑스의 고백 절 (2026-12-05 ショッと見て → 엑스의 고백)
//      숏까뜨 → '🎬 리센느(숏까뜨) 쇼츠 제작 지침서'
//      방구석테레비 → 같은 문서의 방구석테레비 절 (없으면 카드만 두고 규격은 비워 둔다)
//      케이스 404 → 같은 문서의 케이스 404 절 (없으면 카드만 두고 규격은 비워 둔다 · 대표 목소리 Rasalgethi)
//  · Gemini 무료 키가 있으면 문서 본문에서 규격을 뽑아 카드용 문장으로 다듬고,
//    키가 없거나 실패하면 정규식으로 뽑은 값을 그대로 쓴다.
//  · 노션 키는 이 함수의 Secrets(NOTION_API_KEY) 에만 있다.
//  · 보안: 허용 Origin 에만 CORS, APP_ACCESS_KEY 가 있으면 x-app-key 가 맞아야 응답.
//  · 10분 캐시.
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
    .split(",").map((s) => s.trim().replace(/\/$/, "")).filter(Boolean).includes(origin);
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

const NOTION_BASE = "https://api.notion.com/v1";
const NOTION_VERSION = "2022-06-28";
const PAGE_02 = "42184f0c-8f19-81be-98cc-df39e743cb20";
const PAGE_SK = "42684f0c-8f19-812d-81c5-efe87c84c0b0";

function notionUrl(pageId: string, tag: string): string {
  return `https://app.notion.com/p/${tag}-${pageId.replace(/-/g, "")}`;
}

const CARDS: Dict[] = [
  { key: "kr", label: "별별해외이슈", flag: "🇰🇷", badge: "KR", pageId: PAGE_02, section: "별별해외이슈", tag: "02", subtitle: "해외에서 화제가 된 한국·세계 이슈" },
  { key: "jp", label: "엑스의 고백", flag: "🗣", badge: "XG", pageId: PAGE_02, section: "엑스의 고백", tag: "02", subtitle: "40대 퇴직·자영업 현실 고백 (한국어)", block: /일본|일본어|초단타|18\s*[~∼\-–]\s*30|하루\s*3편|07:30|JST|예약/, static: [{ icon: "🎬", label: "포맷", value: "한국어 · 40대 현실 고백" }, { icon: "📝", label: "규격", value: "노션 정리 중" }] },
  /* 같은 문서(02)를 쓰는 두 채널은 문서 전체를 주고, Gemini 프롬프트에서 채널을 구분한다 */
  { key: "sk", label: "숏까뜨", flag: "🎬", badge: "숏까뜨", pageId: PAGE_SK, section: "", tag: "숏까뜨", subtitle: "연예 핫이슈 · 리센느 시리즈" },
  { key: "gt", label: "방구석테레비", flag: "📺", badge: "GT", pageId: PAGE_02, section: "방구석테레비", tag: "02", subtitle: "추억의 드라마·명장면 (구 그때시네)", static: [{ icon: "📺", label: "포맷", value: "추억의 드라마 명장면" }, { icon: "📝", label: "규격", value: "노션 정리 중" }] },
  { key: "c404", label: "케이스 404", flag: "🕵️", badge: "C404", pageId: PAGE_02, section: "케이스 404", tag: "02", subtitle: "미스터리·미제사건 실화 다큐 (롱폼)", static: [{ icon: "🎬", label: "포맷", value: "미스터리·미제사건 실화 다큐" }, { icon: "🎙", label: "목소리", value: "Rasalgethi" }, { icon: "📝", label: "규격", value: "노션 정리 중" }] },
];

// 2026-12-06 — 채널 이름·깃발·부제는 `_shared/channels.ts` 한 곳에서 온다.
// (문서 페이지·절 위치는 채널별 편집 내용이라 여기에 둔다.)
for (const card of CARDS) {
  const shared = channelByKey(card.key);
  if (!shared) continue;
  card.label = shared.label;
  card.flag = shared.flag;
  card.subtitle = card.subtitle || shared.subtitle;
}

const CACHE_TTL_MS = 10 * 60_000;
let cache: { at: number; payload: Dict } | null = null;

// ────────────────────────────── Notion ──────────────────────────────
class NotionError extends Error {
  status: number;
  constructor(message: string, status = 502) {
    super(message);
    this.status = status;
  }
}

async function notionGet(path: string, key: string): Promise<Dict> {
  let lastErr: unknown = null;
  for (let attempt = 0; attempt < 3; attempt++) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), 20_000);
    try {
      const res = await fetch(`${NOTION_BASE}${path}`, {
        signal: ctl.signal,
        headers: {
          Authorization: `Bearer ${key}`,
          "Notion-Version": NOTION_VERSION,
          "Content-Type": "application/json",
        },
      });
      if (res.ok) return await res.json();
      const body = await res.text();
      lastErr = new NotionError(`Notion ${res.status}: ${body.slice(0, 200)}`, res.status === 429 ? 429 : 502);
      if (res.status !== 429) throw lastErr;
    } catch (err) {
      lastErr = err;
      if (err instanceof NotionError && err.status !== 429) throw err;
    } finally {
      clearTimeout(timer);
    }
    await new Promise((r) => setTimeout(r, 400 * (attempt + 1)));
  }
  throw lastErr instanceof Error ? lastErr : new NotionError(String(lastErr));
}

function richTextToPlain(rich: Dict[] | undefined): string {
  return (rich || []).map((r) => r?.plain_text || r?.text?.content || "").join("");
}

function blockLine(block: Dict): string {
  const type = block?.type;
  const payload = block?.[type] || {};
  const text = richTextToPlain(payload.rich_text);
  if (!text) return "";
  switch (type) {
    case "heading_1": return `\n# ${text}`;
    case "heading_2": return `\n## ${text}`;
    case "heading_3": return `\n### ${text}`;
    case "bulleted_list_item": return `- ${text}`;
    case "numbered_list_item": return `- ${text}`;
    case "to_do": return `- ${payload.checked ? "[x]" : "[ ]"} ${text}`;
    case "quote": return `> ${text}`;
    case "code": return `\`\`\`\n${text}\n\`\`\``;
    default: return text;
  }
}

async function listChildren(blockId: string, key: string, depth = 0, maxDepth = 3): Promise<Dict[]> {
  const out: Dict[] = [];
  let cursor: string | null = null;
  for (let page = 0; page < 12; page++) {
    const q = new URLSearchParams({ page_size: "100" });
    if (cursor) q.set("start_cursor", cursor);
    const data = await notionGet(`/blocks/${blockId}/children?${q.toString()}`, key);
    const results: Dict[] = data?.results || [];
    for (const b of results) {
      out.push(b);
      if (depth < maxDepth && b?.has_children && ["heading_1", "heading_2", "heading_3", "toggle", "paragraph"].includes(b.type)) {
        try {
          const kids = await listChildren(b.id, key, depth + 1, maxDepth);
          out.push(...kids);
        } catch (_e) { /* 깊은 블록은 건너뛴다 */ }
      }
    }
    if (!data?.has_more) break;
    cursor = data.next_cursor;
  }
  return out;
}

function pageText(blocks: Dict[]): string {
  return blocks.map(blockLine).filter(Boolean).join("\n");
}

/** 문서 전체에서 특정 채널 절만 잘라 낸다(절 제목 ~ 다음 상위 제목) */
function sliceSection(text: string, needle: string): string {
  if (!needle) return text;
  const idx = text.indexOf(needle);
  if (idx < 0) return text;
  const after = text.slice(idx);
  const next = after.slice(needle.length).search(/\n#{1,2} /);
  return next < 0 ? after : after.slice(0, needle.length + next);
}

// ────────────────────────────── 규격 뽑기 ──────────────────────────────
function heuristicPills(text: string): Dict[] {
  const t = text.replace(/\s+/g, " ");
  const pills: Dict[] = [];

  const dur = t.match(/(\d{1,3})\s*[~∼\-–]\s*(\d{1,3})\s*초/) || t.match(/(\d{1,3})\s*초(?:\s*기본|\s*내외)/);
  if (dur) {
    pills.push({ icon: "⏱", label: "길이", value: dur[2] ? `${dur[1]}~${dur[2]}초` : `${dur[1]}초` });
  }
  const voice = t.match(/(Puck|Umbriel|Leda|Kore|Charon|Fenrir|Algenib|Rasalgethi)/);
  const tts = t.match(/gemini-[\d.]*(?:-flash)?(?:-preview)?-tts/);
  if (voice || tts) {
    pills.push({ icon: "🎙", label: "목소리", value: [voice ? voice[1] : "", tts ? tts[0].replace("gemini-", "").replace("-preview-tts", "") : ""].filter(Boolean).join(" · ") });
  }
  const capLine = t.split(/(?<=[.!?])\s|·/).find((s) => s.includes("자막"));
  if (capLine) pills.push({ icon: "💬", label: "자막", value: capLine.trim().slice(0, 46) });

  const times = Array.from(new Set((t.match(/\b([01]?\d|2[0-3]):[0-5]\d\b/g) || []))).slice(0, 3);
  if (times.length) pills.push({ icon: "🕒", label: "예약", value: times.join(" · ") + " KST" });

  const res = t.match(/(\d{3,4})\s*[×x]\s*(\d{3,4})/);
  if (res) pills.push({ icon: "🖥", label: "화면", value: `${res[1]}×${res[2]}` });

  return pills.slice(0, 5);
}

function geminiKeys(): string[] {
  return ["GEMINI_API_KEY", "GEMINI_FREE_4_API_KEY", "GEMINI_FREE_3_API_KEY", "GEMINI_BACKUP_API_KEY"]
    .map((k) => (Deno.env.get(k) || "").trim()).filter(Boolean);
}

async function geminiPills(card: Dict, text: string): Promise<Dict[] | null> {
  const keys = geminiKeys();
  if (!keys.length || !text.trim()) return null;
  const model = Deno.env.get("GEMINI_MODEL") || "gemini-3.5-flash-lite";
  const prompt =
    `아래는 한국 유튜브 쇼츠 채널 제작 지침서 원문이다. 이 중 '${card.label}' 채널에 해당하는 규격만 뽑아라.\n` +
    `다른 채널 규격(다른 채널의 길이·목소리·시간대)은 절대 쓰지 마라.\n` +
    `카드 한 장에 한눈에 보여줄 핵심 규격 4개를 골라라. 원문에 있는 값만 쓴다.\n` +
    `형식: {"pills":[{"icon":"⏱","label":"길이","value":"25~45초"},...]}\n` +
    `label 은 반드시 ⏱길이 / 🎙목소리 / 💬자막 / 🕒예약 / 🖥화면 / 🎬포맷 중 하나. value 는 24자 이내의 짧은 값.\n` +
    `채널 ID·구독자 수·설명문 같은 규격이 아닌 값은 넣지 마라.\n` +
    `원문:\n"""${text.slice(0, 14000)}"""`;
  for (const key of keys.slice(0, 3)) {
    try {
      const res = await fetch(
        `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${key}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            contents: [{ role: "user", parts: [{ text: prompt }] }],
            generationConfig: { temperature: 0.2, maxOutputTokens: 1024, responseMimeType: "application/json" },
          }),
        },
      );
      if (!res.ok) continue;
      const data = await res.json();
      const raw = data?.candidates?.[0]?.content?.parts?.map((p: Dict) => p.text || "").join("") || "";
      const parsed = JSON.parse(raw.replace(/^```json\s*|```$/g, "").trim());
      const pills = (parsed?.pills || []).filter((p: Dict) => p?.value);
      if (pills.length >= 2) return pills.slice(0, 5);
    } catch (_e) { /* 다음 키 */ }
  }
  return null;
}

/** 카드에 그대로 못 쓰는 값(채널 ID·구독자 수·긴 설명)을 걸러 낸다 */
function cleanPills(pills: Dict[], block?: RegExp): Dict[] {
  const seen = new Set<string>();
  const out: Dict[] = [];
  for (const p of pills || []) {
    const label = String(p?.label || "").trim();
    const value = String(p?.value || "").trim();
    if (!value || value.length > 26) continue;
    // 옛 일본어 채널 시절 규격(18~30초·일본어 등)은 새 채널 카드에 쓰지 않는다
    if (block && block.test(`${label} ${value}`)) continue;
    if (/채널\s*ID|구독자|조회수|^U[A-Za-z0-9_-]{16,}$/.test(value)) continue;
    if (label === "화면" && !/\d{3,4}\s*[×x]\s*\d{3,4}/.test(value)) continue;
    if (label === "예약" && !/\d{1,2}:\d{2}/.test(value)) continue;      // 시각이 없으면 규격이 아니다
    if (label === "길이" && !/\d/.test(value)) continue;
    if (seen.has(label)) continue;
    seen.add(label);
    const tidy = value.replace(/(\d+)\.(\d+)\s*초/g, (_m, a, b) => `${Math.round(Number(a + "." + b))}초`);
    out.push({ icon: p.icon || "•", label, value: tidy });
  }
  return out.slice(0, 5);
}

// ────────────────────────────── 조립 ──────────────────────────────
async function buildPayload(key: string): Promise<Dict> {
  const needed = Array.from(new Set(CARDS.map((c) => c.pageId)));
  const pages = new Map<string, Dict>();
  await Promise.all(needed.map(async (id) => {
    try {
      const [page, blocks] = await Promise.all([
        notionGet(`/pages/${id}`, key).catch(() => null),
        listChildren(id, key),
      ]);
      pages.set(id, { page, text: pageText(blocks) });
    } catch (e) {
      pages.set(id, { page: null, text: "", error: String((e as Error)?.message || e) });
    }
  }));

  const cards = [] as Dict[];
  for (const cfg of CARDS) {
    const doc = pages.get(cfg.pageId) || { text: "" };
    const full = doc.text || "";
    // 절 이름이 문서에 없으면 다른 채널 규격을 대신 보여 주지 않고 빈 카드로 둔다
    const hasSection = !cfg.section || full.includes(cfg.section);
    const scoped = !cfg.section ? full : (hasSection ? sliceSection(full, cfg.section) : "");
    let pills: Dict[] = [];
    let source = "gemini";
    if (hasSection || !cfg.section) {
      // AI 에는 문서 전문을 준다(절만 주면 규격이 거의 없어 '원문 없음'이 나온다).
      // 채널별 금지어(block)로 다른 채널·옛 규격 값을 걸러 낸다.
      pills = cleanPills((await geminiPills(cfg, full)) || [], cfg.block);
      if (pills.length < 2) { pills = cleanPills(heuristicPills(scoped || full), cfg.block); source = "regex"; }
    } else {
      source = "none";
    }
    if (!pills.length && cfg.static) { pills = cfg.static; source = "static"; }
    cards.push({
      key: cfg.key,
      label: cfg.label,
      flag: cfg.flag,
      badge: cfg.badge,
      subtitle: cfg.subtitle,
      pills,
      source,
      sourceUrl: notionUrl(cfg.pageId, cfg.tag),
      pageTitle: doc?.page?.properties?.title?.title ? richTextToPlain(doc.page.properties.title.title) : "",
      updatedAt: doc?.page?.last_edited_time || null,
      error: doc?.error || null,
    });
  }

  return {
    ok: true,
    fetchedAt: new Date().toISOString(),
    cards,
    note: "규격은 노션 원문에서 자동으로 읽습니다. 값을 바꾸려면 각 카드의 노션 원문을 고치세요.",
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
  const force = url.searchParams.get("refresh") === "1";
  const now = Date.now();
  if (cache && (!force && now - cache.at < CACHE_TTL_MS)) {
    return json(req, { ...cache.payload, cached: true }, 200, { "X-Cache": "HIT" });
  }

  const key = Deno.env.get("NOTION_API_KEY");
  if (!key) {
    return json(req, { ok: false, error: "notion_key_missing", message: "NOTION_API_KEY 시크릿이 없습니다." }, 500);
  }

  try {
    const payload = await buildPayload(key);
    cache = { at: Date.now(), payload };
    return json(req, payload, 200, { "Cache-Control": "public, max-age=120", "X-Cache": "MISS" });
  } catch (err) {
    console.error("get-channel-guide failed:", err);
    return json(req, {
      ok: false,
      error: "guide_failed",
      message: String((err as Error)?.message || err),
      fetchedAt: new Date().toISOString(),
    }, 502);
  }
});
