// ──────────────────────────────────────────────────────────────
//  Supabase Edge Function · tablet-bridge
//  태희님 샤오신 패드 13 프로의 Termux 다운로드 서버를 회의실 웹페이지에서
//  안전하게 조회·제어하고, 태블릿이 새 Cloudflare 터널 주소를 보고하면
//  GitHub Actions 값과 노션 02 지침서 주소를 자동으로 갱신한다.
//
//  · 태블릿 → 서버 (인증: TABLET_DL_TOKEN, 헤더 x-tablet-token 또는 본문 token)
//      POST { tunnel_url, token }        새 터널 주소 보고 → GitHub + 노션 갱신
//      POST { action:"heartbeat", ... }  살아 있음 보고(선택)
//
//  · 웹페이지 → 서버 (태블릿 토큰은 절대 브라우저로 나가지 않는다)
//      GET  ?action=status               온라인·배터리·저장공간·업타임 중계
//      GET  ?action=radar&refresh=1      태블릿 /radar 중계
//      POST { action:"cleanup" }         태블릿 /admin/cleanup 대신 호출
//      POST { action:"restart" }         태블릿 /admin/restart 대신 호출
//
//  · 태블릿 렌더 워커(8788 · render/tablet_render_server.py) 중계
//      GET  ?action=render_status        렌더 서버 /health (features 에 render 가 있으면 사용 가능)
//      POST { action:"render_start", ... } 쇼츠·롱폼 렌더 요청 → { jobId, videoUrl, thumbUrl }
//        v1.3.1 (2026-12-24) — 롱폼(mode=longform)은 bgm 을 객체로 그대로 바꿔 넘기고
//        (태블릿 build_longform_job 이 script 설정의 bgm dict 를 문자열로 덮어쓰던 문제 방지),
//        script 설정에 tts_preset 이 없으면 최상위 tts_preset(≤40자)을 채워 넘긴다.
//        → blend_baeksutal_38(별칭 blend38) 같은 확정 TTS 프리셋·BGM 기본 꺼짐이 웹 경로에서도 동작.
//      GET  ?action=render_job&id=...    /status/{id} (진행률·로그 요약)
//        v1.3.3 (2026-12-27) — 태블릿이 완료 응답에 nosub_url·preview540_url 을 주면
//        bridgeNosubUrl / bridgePreview540Url 을 함께 노출한다(무자막 마스터·검수용 540p).
//        → render_video?id=<jobId>_nosub&k=<key> · render_video?id=<jobId>_preview540&k=<key> 로 그대로 중계.
//      GET  ?action=render_video&id=..&k=..  완성 MP4 (Range 그대로 넘김)
//      GET  ?action=render_thumb&id=..&k=..  썸네일 PNG
//      POST { action:"duo_anime_start", job:{…} }  🎬 2인 애니(render_duo_anime.py) 렌더 → 태블릿 8788 POST /render-duo-anime
//        v1.3.2 (2026-12-26) — job(scenes[]·layers[]·pose_frames[]·hud[]·popups[]·bgm_segments[] …)을 필드 손실 없이 그대로 넘긴다.
//        금지 규칙 sub_cues 병합은 이 중계에서도 400 으로 거절. 진행 상태·MP4·썸네일은 render_job/render_video/render_thumb 재사용.
//      POST { tunnel_url, token, service:"render" }  렌더 워커가 새 터널 주소 보고
//
//  · 웹: 캐릭터 프리셋(8788) 중계 — 브라우저에 태블릿 토큰 없이도 동작한다
//      GET  ?action=presets_list              태블릿 GET /presets 중계
//      POST { action:"presets_delete", names:[…] }  태블릿 POST /presets/delete 중계
//      GET  ?action=preset_thumb&name=…       태블릿 /preset-thumb/<name>.png 중계
//      POST { action:"presets_save", name,label,frames,… }  태블릿 POST /presets 중계
//      GET  ?action=admin_file&path=…         다운로드 서버(8787) /admin/file 중계 (preset.json)
//
//  · 저장소: GitHub 저장소 변수 TABLET_DL_URL (평문·워크플로가 읽는다)
//      + 가능하면 GitHub Secret TABLET_DL_URL 도 갱신(libsodium sealed box)
//      + 노션 02 페이지의 trycloudflare 주소 문자열 갱신
//    DB 테이블을 새로 만들 권한이 없는 PAT 라서 저장은 GitHub 변수를 쓴다.
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any

type Dict = Record<string, any>;

const VERSION = "1.3.3";

const SUPABASE_URL = (Deno.env.get("SUPABASE_URL") || "https://fbmgkbspiswuekvlhpth.supabase.co").replace(/\/+$/, "");
const ANON_KEY = (Deno.env.get("SUPABASE_ANON_KEY") || "").trim();
const SERVICE_KEY = (Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") || "").trim();

const TABLET_TOKEN = (Deno.env.get("TABLET_DL_TOKEN") || "").trim();
const ADMIN_KEY = (Deno.env.get("TABLET_ADMIN_KEY") || "").trim();

const GH_TOKEN = (Deno.env.get("GH_PAT_PICKLE") || Deno.env.get("GH_WORKFLOW_PAT") || "").trim();
const GH_REPO = (Deno.env.get("TABLET_GH_REPO") || "tae2-sudo/pickle-meeting-room").trim();
const URL_VAR = (Deno.env.get("TABLET_URL_VAR") || "TABLET_DL_URL").trim();
// 렌더 워커(8788)는 다운로드 서버(8787)와 다른 터널 주소를 쓸 수 있다 — 따로 저장한다.
const RENDER_URL_VAR = (Deno.env.get("TABLET_RENDER_URL_VAR") || "TABLET_RENDER_URL").trim();
// GitHub 변수를 못 쓰는 상황(토큰 없음)에서는 시크릿 TABLET_RENDER_URL 만으로도 동작한다.
const RENDER_URL_ENV = cleanUrl(Deno.env.get("TABLET_RENDER_URL") || "");

const NOTION_TOKEN = (Deno.env.get("NOTION_TOKEN") || Deno.env.get("NOTION_API_KEY") || "").trim();
const NOTION_PAGE = (Deno.env.get("TABLET_NOTION_PAGE_ID") || "42184f0c-8f19-81be-98cc-df39e743cb20").trim();

const HTTP_TIMEOUT = 8_000;

// ── 응답 캐시(웜 인스턴스에서만) ──────────────────────────────
const MEM: Dict = {
  url: "", savedAt: "", health: null, healthAt: 0, radar: null, radarAt: 0,
  renderUrl: "", renderSavedAt: "", rhealth: null, rhealthAt: 0,
};

const ALLOWED_ORIGINS = ["https://tae2-sudo.github.io"];
const LOCAL_ORIGIN_RE = /^http:\/\/(?:localhost|127\.0\.0\.1)(?::\d{1,5})?$/;

function isAllowedOrigin(origin: string): boolean {
  if (!origin) return true;
  if (LOCAL_ORIGIN_RE.test(origin)) return true;
  if (ALLOWED_ORIGINS.includes(origin)) return true;
  return (Deno.env.get("APP_ALLOWED_ORIGINS") || "")
    .split(",").map((s) => s.trim().replace(/\/+$/, "")).filter(Boolean).includes(origin);
}

function corsHeaders(origin: string): Record<string, string> {
  return {
    "Access-Control-Allow-Origin": origin || "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type, x-app-key, x-tablet-token, range",
    "Access-Control-Expose-Headers": "content-length, content-range, accept-ranges",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
}

function json(req: Request, code: number, obj: Dict, cache = "no-store"): Response {
  const origin = req.headers.get("origin") || "";
  return new Response(JSON.stringify(obj), {
    status: code,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": cache,
      ...corsHeaders(origin),
    },
  });
}

function eqSafe(a: string, b: string): boolean {
  if (!a || !b || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function cleanUrl(raw: string): string {
  const s = String(raw || "").trim().replace(/\/+$/, "");
  if (/^https:\/\/[a-z0-9.-]+$/i.test(s)) return s.length > 200 ? "" : s;
  // 로컬 시험용(터널 대신 127.0.0.1)
  if (/^http:\/\/(?:localhost|127\.0\.0\.1)(?::\d{1,5})?$/i.test(s)) return s;
  return "";
}

function appKeyOk(req: Request): boolean {
  if (!ADMIN_KEY) return true; // 미설정이면 기존 함수들과 같은 동작(공개)
  return eqSafe((req.headers.get("x-app-key") || "").trim(), ADMIN_KEY);
}

async function timedFetch(url: string, init: Dict = {}, ms = HTTP_TIMEOUT): Promise<Response> {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), ms);
  try {
    return await fetch(url, { ...init, signal: ctl.signal });
  } finally {
    clearTimeout(t);
  }
}

// ───────────────────────── GitHub ─────────────────────────
function ghHeaders(): Dict {
  return {
    Authorization: `Bearer ${GH_TOKEN}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "Content-Type": "application/json",
    "User-Agent": "pickle-tablet-bridge",
  };
}

async function ghGetVariable(name: string): Promise<{ ok: boolean; value?: string; status: number }> {
  if (!GH_TOKEN) return { ok: false, status: 0 };
  const r = await timedFetch(
    `https://api.github.com/repos/${GH_REPO}/actions/variables/${encodeURIComponent(name)}`,
    { headers: ghHeaders() },
  );
  if (r.status === 404) return { ok: false, status: 404 };
  if (!r.ok) return { ok: false, status: r.status };
  const d = await r.json().catch(() => ({}));
  return { ok: true, value: String(d.value || ""), status: 200 };
}

async function ghSetVariable(name: string, value: string): Promise<Dict> {
  if (!GH_TOKEN) return { ok: false, error: "no_github_token" };
  const body = JSON.stringify({ name, value });
  const url = `https://api.github.com/repos/${GH_REPO}/actions/variables`;
  // create → 201, already exists → 409. update → PATCH 204
  let r = await timedFetch(url, { method: "POST", headers: ghHeaders(), body });
  if (r.status === 201) return { ok: true, created: true };
  if (r.status !== 409) {
    const t = await r.text().catch(() => "");
    return { ok: false, error: `create_${r.status}`, detail: t.slice(0, 200) };
  }
  r = await timedFetch(`${url}/${encodeURIComponent(name)}`, { method: "PATCH", headers: ghHeaders(), body });
  if (r.status === 204 || r.ok) return { ok: true, created: false };
  const t = await r.text().catch(() => "");
  return { ok: false, error: `update_${r.status}`, detail: t.slice(0, 200) };
}

/** GitHub Secret 도 갱신 시도(libsodium sealed box). npm import 가 막히면 조용히 실패. */
async function ghSetSecret(name: string, value: string): Promise<Dict> {
  if (!GH_TOKEN) return { ok: false, error: "no_github_token" };
  try {
    const pk = await timedFetch(`https://api.github.com/repos/${GH_REPO}/actions/secrets/public-key`, { headers: ghHeaders() });
    if (!pk.ok) return { ok: false, error: `pubkey_${pk.status}` };
    const { key, key_id } = await pk.json();
    const mod: any = await import("npm:libsodium-wrappers@0.7.15");
    const sodium: any = mod.default || mod;
    await sodium.ready;
    const binKey = sodium.from_base64(key, sodium.base64_variants.ORIGINAL);
    const enc = sodium.crypto_box_seal(sodium.from_string(value), binKey);
    const encrypted_value = sodium.to_base64(enc, sodium.base64_variants.ORIGINAL);
    const r = await timedFetch(`https://api.github.com/repos/${GH_REPO}/actions/secrets/${encodeURIComponent(name)}`, {
      method: "PUT",
      headers: ghHeaders(),
      body: JSON.stringify({ encrypted_value, key_id }),
    });
    if (r.status === 201 || r.status === 204 || r.ok) return { ok: true };
    return { ok: false, error: `put_${r.status}` };
  } catch (e) {
    return { ok: false, error: String((e as Error)?.message || e).slice(0, 160) };
  }
}

// ───────────────────────── 노션 ─────────────────────────
function nHeaders(): Dict {
  return {
    Authorization: `Bearer ${NOTION_TOKEN}`,
    "Notion-Version": "2022-06-28",
    "Content-Type": "application/json",
  };
}

function richTextOf(block: Dict): string {
  const type = block?.type;
  const rt = (type && block[type]?.rich_text) || [];
  return rt.map((x: Dict) => x?.plain_text || "").join("");
}

function replaceHostInRichText(rt: Dict[], newUrl: string): { changed: boolean; rt: Dict[] } {
  let changed = false;
  const out = rt.map((seg) => {
    const content = String(seg?.text?.content ?? seg?.plain_text ?? "");
    if (!content) return seg;
    const next = content.replace(/https:\/\/[a-z0-9-]+\.trycloudflare\.com/gi, newUrl);
    if (next === content) return seg;
    changed = true;
    const href = seg?.text?.link?.url || seg?.href || "";
    let nextHref = href;
    if (href && /trycloudflare\.com/i.test(href)) nextHref = href.replace(/https:\/\/[a-z0-9-]+\.trycloudflare\.com/gi, newUrl);
    return {
      ...seg,
      type: "text",
      text: { content: next, link: nextHref ? { url: nextHref } : null },
      plain_text: next,
      href: nextHref || null,
    };
  });
  return { changed, rt: out };
}

async function notionUpdateUrl(newUrl: string): Promise<Dict> {
  if (!NOTION_TOKEN) return { ok: false, error: "no_notion_token" };
  const updated: string[] = [];
  let cursor = "";
  for (let page = 0; page < 3; page++) {
    const q = new URLSearchParams({ page_size: "100" });
    if (cursor) q.set("start_cursor", cursor);
    const r = await timedFetch(`https://api.notion.com/v1/blocks/${NOTION_PAGE}/children?${q}`, { headers: nHeaders() });
    if (!r.ok) return { ok: false, error: `list_${r.status}`, updated };
    const d = await r.json();
    for (const b of d.results || []) {
      const text = richTextOf(b);
      if (!/trycloudflare\.com/i.test(text) || !b?.type) continue;
      const type = b.type;
      const rt = b[type]?.rich_text || [];
      const { changed, rt: next } = replaceHostInRichText(rt, newUrl);
      if (!changed) continue;
      const body: Dict = {};
      body[type] = { rich_text: next };
      const pr = await timedFetch(`https://api.notion.com/v1/blocks/${b.id}`, {
        method: "PATCH", headers: nHeaders(), body: JSON.stringify(body),
      });
      if (pr.ok) updated.push(b.id);
    }
    if (!d.has_more) break;
    cursor = d.next_cursor || "";
  }
  return { ok: updated.length > 0, updated };
}

// ───────────────────────── 태블릿 호출 ─────────────────────────
async function tabletUrl(): Promise<{ url: string; savedAt: string; source: string }> {
  if (MEM.url) return { url: MEM.url, savedAt: MEM.savedAt, source: "memory" };
  const v = await ghGetVariable(URL_VAR);
  if (v.ok && v.value) {
    MEM.url = cleanUrl(v.value);
    if (MEM.url) return { url: MEM.url, savedAt: "", source: "github_variable" };
  }
  return { url: "", savedAt: "", source: "none" };
}

async function tabletHealth(url: string): Promise<Dict> {
  const now = (Date.now() / 1000);
  if (MEM.health && now - MEM.healthAt < 5) return { ...MEM.health, cached: true };
  const out = await probeHealth(url);
  MEM.health = out;
  MEM.healthAt = now;
  return out;
}

async function probeHealth(url: string, ms = 6000): Promise<Dict> {
  try {
    const r = await timedFetch(`${url}/health`, { headers: { "Accept": "application/json" } }, ms);
    const text = await r.text();
    let d: Dict = {};
    try { d = JSON.parse(text); } catch { d = {}; }
    return { ok: r.ok && d.ok !== false, http: r.status, at: new Date().toISOString(), ...d };
  } catch (e) {
    return { ok: false, error: "unreachable", detail: String((e as Error)?.message || e).slice(0, 160), at: new Date().toISOString() };
  }
}

// ───────────────────── 태블릿 렌더 워커(8788) ─────────────────────
async function tabletRenderUrl(): Promise<{ url: string; source: string }> {
  if (MEM.renderUrl) return { url: MEM.renderUrl, source: "memory" };
  if (RENDER_URL_ENV) {
    MEM.renderUrl = RENDER_URL_ENV;
    return { url: RENDER_URL_ENV, source: "env" };
  }
  const v = await ghGetVariable(RENDER_URL_VAR);
  if (v.ok && v.value) {
    const clean = cleanUrl(v.value);
    if (clean) {
      MEM.renderUrl = clean;
      return { url: clean, source: "github_variable" };
    }
  }
  return { url: "", source: "none" };
}

async function renderHealth(url: string): Promise<Dict> {
  const now = Date.now() / 1000;
  if (MEM.rhealth && now - MEM.rhealthAt < 10) return { ...MEM.rhealth, cached: true };
  const out = await probeHealth(url);
  MEM.rhealth = out;
  MEM.rhealthAt = now;
  return out;
}

function renderJobId(raw: unknown): string {
  const s = String(raw || "").trim();
  return /^[A-Za-z0-9_-]{6,64}$/.test(s) ? s : "";
}

function renderPublicUrl(base: string, kind: "output" | "thumb", id: string, key: string): string {
  const file = kind === "output" ? `/output/${id}.mp4` : `/thumb/${id}.png`;
  return key ? `${base}${file}?k=${encodeURIComponent(key)}` : `${base}${file}`;
}

/* v1.3.3 — 브리지 공개 주소. Edge Runtime 의 req.url 은 내부 주소(http://<ref>.supabase.co/tablet-bridge)라
   /functions/v1 경로가 빠져 bridge*Url 이 404 났다. 로컬 시험(localhost·127.0.0.1)이나 이미 /functions/v1/
   경로가 들어오면 그대로, 아니면 공개 주소 `${SUPABASE_URL}/functions/v1/tablet-bridge` 로 만든다. */
function publicBridgeBase(req: Request): string {
  const self = new URL(req.url);
  if (LOCAL_ORIGIN_RE.test(self.origin) || self.pathname.startsWith("/functions/v1/")) {
    return `${self.origin}${self.pathname}`;
  }
  return `${SUPABASE_URL}/functions/v1/tablet-bridge`;
}

async function tabletAdmin(url: string, action: "cleanup" | "restart"): Promise<Dict> {
  if (!TABLET_TOKEN) return { ok: false, error: "no_tablet_token" };
  try {
    const r = await timedFetch(`${url}/admin/${action}?token=${encodeURIComponent(TABLET_TOKEN)}`, {
      method: "POST",
      headers: { "x-tablet-token": TABLET_TOKEN },
    }, action === "restart" ? 6000 : 15000);
    const text = await r.text();
    let d: Dict = {};
    try { d = JSON.parse(text); } catch { d = { raw: text.slice(0, 200) }; }
    return { ok: r.ok && d.ok !== false, http: r.status, result: d };
  } catch (e) {
    // 재시작은 응답 전에 프로세스가 끊길 수 있다 → 끊김도 '요청 전달됨'으로 본다
    if (action === "restart") return { ok: true, relayed: true, note: "재시작으로 연결이 끊겼습니다(정상일 수 있음)." };
    return { ok: false, error: "unreachable", detail: String((e as Error)?.message || e).slice(0, 160) };
  }
}

// 제어 남용 방지: 같은 동작 20초에 1회
const LAST_CTRL: Dict = {};
function ctrlGate(action: string): boolean {
  const now = Date.now();
  if (LAST_CTRL[action] && now - LAST_CTRL[action] < 20_000) return false;
  LAST_CTRL[action] = now;
  return true;
}

// ───────────────────────── 핸들러 ─────────────────────────
Deno.serve(async (req: Request) => {
  const origin = req.headers.get("origin") || "";
  if (req.method === "OPTIONS") {
    if (!isAllowedOrigin(origin)) return new Response("forbidden", { status: 403 });
    return new Response(null, { status: 204, headers: corsHeaders(origin) });
  }
  if (!isAllowedOrigin(origin)) return json(req, 403, { ok: false, error: "origin_not_allowed" });

  const u = new URL(req.url);
  let body: Dict = {};
  if (req.method === "POST") {
    body = await req.json().catch(() => ({}));
  }
  const action = String(body.action || u.searchParams.get("action") || "").trim();
  const tabletToken = (req.headers.get("x-tablet-token") || String(body.token || "") || u.searchParams.get("token") || "").trim();
  const isTablet = !!TABLET_TOKEN && eqSafe(tabletToken, TABLET_TOKEN);

  try {
    // ── 1) 태블릿: 새 터널 주소 보고 ─────────────────────────
    if (req.method === "POST" && (body.tunnel_url || action === "tunnel")) {
      if (!isTablet) return json(req, 401, { ok: false, error: "unauthorized" });
      const newUrl = cleanUrl(String(body.tunnel_url || ""));
      if (!newUrl) return json(req, 400, { ok: false, error: "invalid_tunnel_url" });

      const prev = await tabletUrl();
      const same = prev.url === newUrl;
      const now = new Date().toISOString();

      // 렌더 워커(8788)는 다운로드 서버와 별도 주소 — 변수만 갱신하고 노션·시크릿은 건드리지 않는다.
      const service = String(body.service || "").trim().toLowerCase();
      if (service === "render") {
        const prevRender = await tabletRenderUrl();
        const sameRender = prevRender.url === newUrl;
        const variable = await ghSetVariable(RENDER_URL_VAR, newUrl);
        if (variable.ok || sameRender) {
          MEM.renderUrl = newUrl;
          MEM.renderSavedAt = now;
          MEM.rhealth = null;
          MEM.rhealthAt = 0;
        }
        return json(req, 200, {
          ok: !!(variable.ok || sameRender),
          version: VERSION,
          service: "render",
          url: newUrl,
          previous_url: prevRender.url || null,
          changed: !sameRender,
          saved_at: now,
          github: { repo: GH_REPO, variable: RENDER_URL_VAR, saved: variable.ok, error: variable.error || null },
        });
      }

      const [variable, secret, notion] = await Promise.all([
        ghSetVariable(URL_VAR, newUrl),
        ghSetSecret(URL_VAR, newUrl),
        notionUpdateUrl(newUrl),
      ]);

      if (variable.ok || secret.ok || notion.ok || same) {
        MEM.url = newUrl;
        MEM.savedAt = now;
        MEM.health = null;
        MEM.healthAt = 0;
      }
      return json(req, 200, {
        ok: !!(variable.ok || secret.ok || same),
        version: VERSION,
        url: newUrl,
        previous_url: prev.url || null,
        changed: !same,
        saved_at: now,
        github: { repo: GH_REPO, variable: variable.ok, secret: secret.ok, variable_error: variable.error || null, secret_error: secret.error || null },
        notion: { ok: notion.ok, updated_blocks: (notion.updated || []).length, error: notion.error || null },
      });
    }

    // ── 2) 웹: 상태 ────────────────────────────────────────
    if (action === "status" || action === "") {
      const prev = await tabletUrl();
      if (!prev.url) {
        return json(req, 200, {
          ok: true, version: VERSION, online: false, url: null,
          message: "아직 태블릿이 주소를 보고하지 않았습니다. 태블릿에서 6번 스크립트를 실행해 주세요.",
        }, "public, max-age=5");
      }
      const health = await tabletHealth(prev.url);
      return json(req, 200, {
        ok: true,
        version: VERSION,
        online: !!health.ok,
        url: prev.url,
        saved_at: prev.savedAt || null,
        source: prev.source,
        checked_at: new Date().toISOString(),
        health,
      }, "public, max-age=5");
    }

    // ── 3) 웹: 태블릿 레이더 중계 ───────────────────────────
    if (action === "radar") {
      const prev = await tabletUrl();
      if (!prev.url) return json(req, 200, { ok: false, error: "no_tablet_url", items: [] });
      const now = Date.now();
      const refresh = u.searchParams.get("refresh") === "1" || body.refresh === true;
      if (!refresh && MEM.radar && now - MEM.radarAt < 60_000) {
        return json(req, 200, { ...MEM.radar, cached: true, source: "bridge" }, "public, max-age=30");
      }
      try {
        const sep = prev.url.includes("?") ? "&" : "?";
        const r = await timedFetch(`${prev.url}/radar${sep}token=${encodeURIComponent(TABLET_TOKEN)}${refresh ? "&refresh=1" : ""}`, {}, 75_000);
        const d = await r.json().catch(() => ({}));
        const out = { ...d, source: "tablet", bridge_at: new Date().toISOString() };
        if (r.ok && d.ok !== false) { MEM.radar = out; MEM.radarAt = now; }
        // 브라우저 콘솔에 4xx/5xx 가 찍히지 않도록 실패도 200 + ok:false 로 돌려준다
        return json(req, 200, { ...out, ok: r.ok && d.ok !== false }, "public, max-age=30");
      } catch (e) {
        return json(req, 200, { ok: false, error: "tablet_unreachable", detail: String((e as Error)?.message || e).slice(0, 160), items: [] });
      }
    }

    // ── 4) 웹: 태블릿 렌더 워커 상태 ─────────────────────────
    if (action === "render_status") {
      const prev = await tabletRenderUrl();
      if (!prev.url) {
        return json(req, 200, {
          ok: true, available: false, reason: "no_render_url", source: prev.source,
          message: "태블릿 렌더 서버 주소가 아직 없습니다. 태블릿에서 start-render.sh start 를 실행해 주세요.",
        }, "public, max-age=5");
      }
      const h = await renderHealth(prev.url);
      const features = Array.isArray(h.features) ? h.features.map((x: unknown) => String(x)) : [];
      const available = !!h.ok && features.includes("render");
      return json(req, 200, {
        ok: true,
        available,
        reason: available ? "ready" : (h.ok ? "no_render_feature" : "unreachable"),
        url: prev.url,
        version: h.version || null,
        service: h.service || null,
        features,
        busy: !!h.busy,
        queue: Number(h.queue || 0),
        jobs: h.jobs || null,
        engine: h.engine || null,
        duo_anime: features.includes("duo-anime"),
        tts_keys: Number(h.tts_keys || 0),
        token_set: !!h.token_set,
        disk_free: h.disk_free || null,
        checked_at: new Date().toISOString(),
      }, "public, max-age=5");
    }

    // ── 5) 웹: 태블릿에서 바로 렌더 시작 ───────────────────
    if (req.method === "POST" && action === "render_start") {
      if (!appKeyOk(req)) return json(req, 401, { ok: false, error: "unauthorized" });
      const prev = await tabletRenderUrl();
      if (!prev.url) {
        return json(req, 200, { ok: false, error: "render_unavailable", reason: "no_render_url", mode: "tablet" });
      }
      if (!TABLET_TOKEN) {
        return json(req, 200, { ok: false, error: "no_tablet_token", mode: "tablet",
          message: "서버에 TABLET_DL_TOKEN 이 없습니다." });
      }
      const script = String(body.script || "");
      if (!script.trim()) return json(req, 400, { ok: false, error: "script_required", message: "대본이 비어 있습니다." });
      const isLongform = String(body.mode || body.skMode || "").trim().toLowerCase() === "longform";

      const payload: Dict = {
        channel: String(body.channel || "kr").slice(0, 20),
        top_line1: String(body.top_line1 || "").slice(0, 200),
        top_line2: String(body.top_line2 || "").slice(0, 200),
        script,
        subs: String(body.subs || "").slice(0, 4000),
        source_url: String(body.source_url || "").slice(0, 2000),
        bgm: isLongform
          // 롱폼은 bgm 설정이 script JSON 안의 dict({track,volume,duck})에 있다 — 문자열로 덮어쓰지 않는다.
          ? (body.bgm && typeof body.bgm === "object"
              ? body.bgm
              : { track: String(body.bgm || "auto").slice(0, 40) })
          : String(body.bgm || "auto").slice(0, 40),
        start_time: String(body.start_time || "").slice(0, 12),
        bottom_credit: String(body.bottom_credit || "").slice(0, 100),
        cuts: Array.isArray(body.cuts) ? body.cuts.slice(0, 20) : [],
        crop: body.crop && typeof body.crop === "object" ? body.crop : {},
        zoom: body.zoom ?? 1,
        orig_volume: body.orig_volume ?? 0,
        allow_placeholder: body.allow_placeholder === true || body.allow_placeholder === "true",
        fx: String(body.fx || "fancy") === "normal" ? "normal" : "fancy",
        theme: String(body.theme || body.design || "").slice(0, 20),
        stat: String(body.stat || "").slice(0, 24),
        stat_label: String(body.stat_label || "").slice(0, 24),
        tag: String(body.tag || "").slice(0, 12),
        hl: String(body.hl || "").slice(0, 24),
        mode: String(body.mode || body.skMode || "").slice(0, 30),
        topic: String(body.topic || "").slice(0, 200),
        voice: String(body.voice || "").slice(0, 40),
        /* ⚡ 인코딩 프리셋 · 🧩 캐시/자막만 교체 (태블릿 렌더 v1.4.0)
           쇼츠는 speed, 롱폼은 TTS 속도(speed)와 겹치지 않게 encode_speed 를 따로 쓴다. */
        speed: String(body.speed || "").slice(0, 12),
        encode_speed: String(body.encode_speed || "").slice(0, 12),
        base_cache: body.base_cache === true || body.base_cache === "true",
        reuse_base: body.reuse_base === true || body.reuse_base === "true",
        origin: "pickle-meeting-room",
      };
      if (Array.isArray(body.timeline)) payload.timeline = body.timeline;
      if (isLongform && body.tts_preset) {
        // script 설정에 tts_preset 이 있으면 그 값이 우선 — 없을 때만 최상위 값을 채운다.
        let hasPreset = false;
        try {
          const cfg = JSON.parse(script);
          hasPreset = !!(cfg && typeof cfg === "object" && cfg.tts_preset);
        } catch { /* script 가 JSON 이 아니면 최상위 값을 쓴다 */ }
        if (!hasPreset) payload.tts_preset = String(body.tts_preset).slice(0, 40);
      }

      try {
        const r = await timedFetch(`${prev.url}/render`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "x-tablet-token": TABLET_TOKEN },
          body: JSON.stringify(payload),
        }, 25_000);
        const d = await r.json().catch(() => ({}));
        if (!r.ok || !d || !d.job_id) {
          return json(req, 200, {
            ok: false, error: "tablet_render_rejected", mode: "tablet", http: r.status,
            message: String(d?.message || d?.error || `태블릿 렌더 거절 (${r.status})`).slice(0, 200),
          });
        }
        const id = renderJobId(d.job_id);
        const key = String(d.key || "");
        const bridgeBase = publicBridgeBase(req);
        return json(req, 200, {
          ok: true,
          mode: "tablet",
          engine: "tablet",
          jobId: id,
          key,
          status: d.status || "queued",
          queue: d.queue ?? null,
          videoUrl: renderPublicUrl(prev.url, "output", id, key),
          thumbUrl: renderPublicUrl(prev.url, "thumb", id, key),
          bridgeVideoUrl: `${bridgeBase}?action=render_video&id=${encodeURIComponent(id)}&k=${encodeURIComponent(key)}`,
          bridgeThumbUrl: `${bridgeBase}?action=render_thumb&id=${encodeURIComponent(id)}&k=${encodeURIComponent(key)}`,
          version: VERSION,
        });
      } catch (e) {
        return json(req, 200, {
          ok: false, error: "tablet_unreachable", mode: "tablet",
          message: String((e as Error)?.message || e).slice(0, 200),
        });
      }
    }

    // ── 5-1) 웹: 🎬 2인 애니(render_duo_anime.py) 렌더 시작 ──
    //   POST { action:"duo_anime_start", job:{…} }  →  태블릿 8788 POST /render-duo-anime
    //   duo 전용 job.json(scenes[]·layers[]·pose_frames[]·hud[]·popups[]·bgm_segments[] …)을 필드 손실 없이 그대로 넘긴다.
    //   진행 상태·MP4·썸네일은 기존 render_job / render_video / render_thumb 를 그대로 쓴다.
    if (req.method === "POST" && action === "duo_anime_start") {
      if (!appKeyOk(req)) return json(req, 401, { ok: false, error: "unauthorized" });
      const prev = await tabletRenderUrl();
      if (!prev.url) {
        return json(req, 200, { ok: false, error: "render_unavailable", reason: "no_render_url", mode: "tablet" });
      }
      if (!TABLET_TOKEN) {
        return json(req, 200, { ok: false, error: "no_tablet_token", mode: "tablet",
          message: "서버에 TABLET_DL_TOKEN 이 없습니다." });
      }
      /* job 은 객체 또는 JSON 문자열로 온다 */
      let job: Dict = {};
      if (body.job && typeof body.job === "object" && !Array.isArray(body.job)) {
        job = body.job;
      } else {
        const rawJob = typeof body.job === "string" ? body.job : (typeof body.job_json === "string" ? body.job_json : "");
        if (rawJob.trim()) {
          try {
            const p = JSON.parse(rawJob);
            if (p && typeof p === "object" && !Array.isArray(p)) job = p;
          } catch {
            return json(req, 400, { ok: false, error: "bad_job_json", message: "job JSON 을 읽지 못했습니다." });
          }
        }
      }
      if (!Array.isArray(job.scenes) || !job.scenes.length) {
        return json(req, 400, { ok: false, error: "scenes_required", message: "job.scenes[] 가 비어 있습니다 — 대사별 장면이 필요합니다." });
      }
      if (job.sub_cues) {
        return json(req, 400, { ok: false, error: "sub_cues_rejected", message: "sub_cues 병합은 이 렌더러에서 거부됩니다 — 대사별 1:1 자막만 쓰세요." });
      }
      job.origin = "pickle-meeting-room";
      try {
        const r = await timedFetch(`${prev.url}/render-duo-anime`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "x-tablet-token": TABLET_TOKEN },
          body: JSON.stringify(job),
        }, 30_000);
        const d = await r.json().catch(() => ({}));
        const id = renderJobId(d?.job_id || d?.jobId || d?.id);
        if (!r.ok || !d || !id) {
          return json(req, 200, {
            ok: false, error: "tablet_render_rejected", mode: "tablet", http: r.status,
            message: String(d?.message || d?.error || `태블릿 렌더 거절 (${r.status})`).slice(0, 240),
          });
        }
        const key = String(d.key || "");
        const bridgeBase = publicBridgeBase(req);
        return json(req, 200, {
          ok: true,
          mode: "tablet",
          engine: "duo-anime",
          jobId: id,
          key,
          status: d.status || "queued",
          queue: d.queue ?? null,
          videoUrl: renderPublicUrl(prev.url, "output", id, key),
          thumbUrl: renderPublicUrl(prev.url, "thumb", id, key),
          bridgeVideoUrl: `${bridgeBase}?action=render_video&id=${encodeURIComponent(id)}&k=${encodeURIComponent(key)}`,
          bridgeThumbUrl: `${bridgeBase}?action=render_thumb&id=${encodeURIComponent(id)}&k=${encodeURIComponent(key)}`,
          version: VERSION,
        });
      } catch (e) {
        return json(req, 200, {
          ok: false, error: "tablet_unreachable", mode: "tablet",
          message: String((e as Error)?.message || e).slice(0, 200),
        });
      }
    }

    // ── 6) 웹: 렌더 진행 상태 ────────────────────────────────
    if (action === "render_job") {
      const id = renderJobId(u.searchParams.get("id") || body.id || body.jobId);
      if (!id) return json(req, 400, { ok: false, error: "bad_job_id" });
      const prev = await tabletRenderUrl();
      if (!prev.url) return json(req, 200, { ok: false, error: "no_render_url", status: "unknown" });
      try {
        const r = await timedFetch(`${prev.url}/status/${id}`, {
          headers: { "x-tablet-token": TABLET_TOKEN },
        }, 15_000);
        const d = await r.json().catch(() => ({}));
        if (!r.ok || d.ok === false) {
          return json(req, 200, { ok: false, status: "unknown", http: r.status,
            error: String(d?.error || `status ${r.status}`) });
        }
        const key = String(d.key || "");
        const bridgeBase = publicBridgeBase(req);
        /* v1.3.3 — 무자막본(nosub)·검수용 540p 중계 URL. 태블릿이 nosub_url/preview540_url 을 준 완료 잡에서만 노출.
           render_video 는 id 의 _nosub/_preview540 접미사를 그대로 파일 경로(/output/<id>_nosub.mp4)로 넘김다. */
        const hasNosub = !!d.nosub_url;
        const hasPreview540 = !!d.preview540_url;
        return json(req, 200, {
          ...d,
          ok: true,
          mode: "tablet",
          videoUrl: key ? renderPublicUrl(prev.url, "output", id, key) : "",
          thumbUrl: key ? renderPublicUrl(prev.url, "thumb", id, key) : "",
          bridgeVideoUrl: key ? `${bridgeBase}?action=render_video&id=${encodeURIComponent(id)}&k=${encodeURIComponent(key)}` : "",
          bridgeThumbUrl: key ? `${bridgeBase}?action=render_thumb&id=${encodeURIComponent(id)}&k=${encodeURIComponent(key)}` : "",
          bridgeNosubUrl: (key && hasNosub) ? `${bridgeBase}?action=render_video&id=${encodeURIComponent(id + "_nosub")}&k=${encodeURIComponent(key)}` : "",
          bridgePreview540Url: (key && hasPreview540) ? `${bridgeBase}?action=render_video&id=${encodeURIComponent(id + "_preview540")}&k=${encodeURIComponent(key)}` : "",
        });
      } catch (e) {
        return json(req, 200, { ok: false, status: "unknown", error: "tablet_unreachable",
          detail: String((e as Error)?.message || e).slice(0, 160) });
      }
    }

    // ── 7) 웹: 완성 MP4 / 썸네일 — Range 그대로 넘긴다 ────────
    //   v1.3.3 — id 에 _nosub / _preview540 접미사가 붙으면 같은 경로로 태블릿의
    //   /output/<jobId>_nosub.mp4 · /output/<jobId>_preview540.mp4 를 중계한다(renderJobId 가 _ 를 허용).
    if (action === "render_video" || action === "render_thumb") {
      const id = renderJobId(u.searchParams.get("id") || body.id);
      if (!id) return json(req, 400, { ok: false, error: "bad_job_id" });
      const prev = await tabletRenderUrl();
      if (!prev.url) return json(req, 409, { ok: false, error: "no_render_url" });
      const k = String(u.searchParams.get("k") || "").trim();
      const file = action === "render_video" ? `/output/${id}.mp4` : `/thumb/${id}.png`;
      const qs = k ? `?k=${encodeURIComponent(k)}` : `?token=${encodeURIComponent(TABLET_TOKEN)}`;
      const headers: Dict = {};
      const range = req.headers.get("range");
      if (range) headers["Range"] = range;
      if (!k) headers["x-tablet-token"] = TABLET_TOKEN;
      try {
        const r = await timedFetch(`${prev.url}${file}${qs}`, { headers }, 30_000);
        if (!r.ok || !r.body) {
          // 태블릿은 key 가 틀리면 401, 아직 파일이 없으면 404 — 브라우저에는 "없음(404)"으로 알린다
          const code = (r.status === 401 || r.status === 404) ? 404 : 502;
          return json(req, code, { ok: false, error: "render_file_unavailable", http: r.status });
        }
        const out = new Headers(corsHeaders(origin));
        out.set("Content-Type", r.headers.get("content-type") || (action === "render_video" ? "video/mp4" : "image/png"));
        for (const h of ["content-length", "content-range", "accept-ranges", "etag", "last-modified"]) {
          const v = r.headers.get(h);
          if (v) out.set(h, v);
        }
        out.set("Cache-Control", "private, max-age=0");
        return new Response(r.body, { status: r.status, headers: out });
      } catch (e) {
        return json(req, 502, { ok: false, error: "tablet_unreachable",
          detail: String((e as Error)?.message || e).slice(0, 160) });
      }
    }

    // ── 8) 웹: 임시파일 비우기 / 서버 재시작 ─────────────────
    if (action === "cleanup" || action === "restart") {
      if (!appKeyOk(req)) return json(req, 401, { ok: false, error: "unauthorized" });
      if (!ctrlGate(action)) return json(req, 429, { ok: false, error: "too_frequent", message: "20초에 한 번만 실행할 수 있습니다." });
      const prev = await tabletUrl();
      if (!prev.url) return json(req, 409, { ok: false, error: "no_tablet_url" });
      if (action === "cleanup") {
        const res = await tabletAdmin(prev.url, "cleanup");
        MEM.health = null; MEM.healthAt = 0;
        return json(req, 200, { ok: res.ok, action, at: new Date().toISOString(), ...res });
      }
      const res = await tabletAdmin(prev.url, "restart");
      MEM.health = null; MEM.healthAt = 0;
      return json(req, 200, { ok: true, action, at: new Date().toISOString(), ...res });
    }

    // ── 9) 태블릿: 하트비트 ────────────────────────────────
    if (action === "heartbeat") {
      if (!isTablet) return json(req, 401, { ok: false, error: "unauthorized" });
      return json(req, 200, { ok: true, version: VERSION, at: new Date().toISOString() });
    }

    // ── 10) 웹: 캐릭터 프리셋 목록 (8788 · 태블릿 토큰은 서버에서만 쓴다) ──
    if (action === "presets_list") {
      const prev = await tabletRenderUrl();
      if (!prev.url) return json(req, 200, { ok: false, error: "no_render_url", presets: [] });
      if (!TABLET_TOKEN) return json(req, 200, { ok: false, error: "no_tablet_token", presets: [] });
      try {
        const r = await timedFetch(`${prev.url}/presets`, { headers: { "x-tablet-token": TABLET_TOKEN } }, 15_000);
        const d = await r.json().catch(() => ({}));
        if (!r.ok || d.ok === false) {
          return json(req, 200, { ok: false, error: String(d.error || `http_${r.status}`), presets: [] });
        }
        const presets = Array.isArray(d.presets) ? d.presets : [];
        return json(req, 200, { ok: true, source: "bridge", version: VERSION, count: presets.length, presets });
      } catch (e) {
        return json(req, 200, { ok: false, error: "tablet_unreachable",
          detail: String((e as Error)?.message || e).slice(0, 160), presets: [] });
      }
    }

    // ── 11) 웹: 캐릭터 프리셋 삭제 ─────────────────────────────
    if (req.method === "POST" && action === "presets_delete") {
      if (!appKeyOk(req)) return json(req, 401, { ok: false, error: "unauthorized" });
      const names = Array.isArray(body.names)
        ? body.names.map((x: unknown) => String(x || "").trim()).filter(Boolean).slice(0, 200)
        : [];
      if (!names.length) return json(req, 400, { ok: false, error: "names_required" });
      if (!TABLET_TOKEN) return json(req, 200, { ok: false, error: "no_tablet_token" });
      const prev = await tabletRenderUrl();
      if (!prev.url) return json(req, 200, { ok: false, error: "no_render_url" });
      try {
        const r = await timedFetch(`${prev.url}/presets/delete`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "x-tablet-token": TABLET_TOKEN },
          body: JSON.stringify({ names }),
        }, 20_000);
        const d = await r.json().catch(() => ({}));
        if (!r.ok || d.ok === false) {
          return json(req, 200, { ok: false, error: String(d.error || `http_${r.status}`), message: String(d.message || "").slice(0, 200) });
        }
        return json(req, 200, { ok: true, deleted: d.deleted || [], not_found: d.not_found || [], failed: d.failed || [] });
      } catch (e) {
        return json(req, 200, { ok: false, error: "tablet_unreachable",
          detail: String((e as Error)?.message || e).slice(0, 160) });
      }
    }

    // ── 12) 웹: 캐릭터 프리셋 썸네일 ───────────────────────────
    if (action === "preset_thumb") {
      const name = String(u.searchParams.get("name") || body.name || "").trim();
      if (!/^[A-Za-z0-9가-힣][A-Za-z0-9_.가-힣-]{0,63}$/.test(name)) return json(req, 400, { ok: false, error: "bad_name" });
      if (!TABLET_TOKEN) return json(req, 502, { ok: false, error: "no_tablet_token" });
      const prev = await tabletRenderUrl();
      if (!prev.url) return json(req, 409, { ok: false, error: "no_render_url" });
      try {
        const r = await timedFetch(`${prev.url}/preset-thumb/${encodeURIComponent(name)}.png`,
          { headers: { "x-tablet-token": TABLET_TOKEN } }, 30_000);
        if (!r.ok || !r.body) return json(req, 404, { ok: false, error: "thumb_unavailable", http: r.status });
        const out = new Headers(corsHeaders(origin));
        out.set("Content-Type", r.headers.get("content-type") || "image/png");
        const len = r.headers.get("content-length");
        if (len) out.set("Content-Length", len);
        out.set("Cache-Control", "private, max-age=60");
        return new Response(r.body, { status: 200, headers: out });
      } catch (e) {
        return json(req, 502, { ok: false, error: "tablet_unreachable",
          detail: String((e as Error)?.message || e).slice(0, 160) });
      }
    }

    // ── 13) 웹: 캐릭터 프리셋 저장 (파츠 PNG 업로드) ────────────
    if (req.method === "POST" && action === "presets_save") {
      if (!appKeyOk(req)) return json(req, 401, { ok: false, error: "unauthorized" });
      if (!TABLET_TOKEN) return json(req, 200, { ok: false, error: "no_tablet_token" });
      const prev = await tabletRenderUrl();
      if (!prev.url) return json(req, 200, { ok: false, error: "no_render_url" });
      const payload: Dict = {
        name: String(body.name || "").trim().slice(0, 60),
        label: String(body.label || body.name || "").trim().slice(0, 80),
        scale: body.scale ?? null,
        side: String(body.side || "right").slice(0, 12),
        bottom_ratio: body.bottom_ratio ?? null,
        frames: body.frames && typeof body.frames === "object" ? body.frames : {},
      };
      try {
        const r = await timedFetch(`${prev.url}/presets`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "x-tablet-token": TABLET_TOKEN },
          body: JSON.stringify(payload),
        }, 60_000);
        const d = await r.json().catch(() => ({}));
        if (!r.ok || d.ok === false) {
          return json(req, 200, { ok: false, error: String(d.error || `http_${r.status}`), message: String(d.message || "").slice(0, 200) });
        }
        return json(req, 200, { ok: true, ...d });
      } catch (e) {
        return json(req, 200, { ok: false, error: "tablet_unreachable",
          detail: String((e as Error)?.message || e).slice(0, 160) });
      }
    }

    // ── 14) 웹: 기존 preset.json 읽기 (8787 관리 서버 중계) ─────
    if (action === "admin_file") {
      const path = String(u.searchParams.get("path") || body.path || "").trim();
      if (!path || path.length > 240 || path.includes("..") || !/^[A-Za-z0-9_./가-힣-]+$/.test(path)
        || !/(^|\/)preset\.json$/.test(path)) {
        return json(req, 400, { ok: false, error: "bad_path" });
      }
      if (!TABLET_TOKEN) return json(req, 200, { ok: false, error: "no_tablet_token" });
      const prev = await tabletUrl();
      if (!prev.url) return json(req, 200, { ok: false, error: "no_tablet_url" });
      try {
        const r = await timedFetch(`${prev.url}/admin/file?path=${encodeURIComponent(path)}&token=${encodeURIComponent(TABLET_TOKEN)}`,
          { headers: { "x-tablet-token": TABLET_TOKEN } }, 15_000);
        const d = await r.json().catch(() => ({}));
        return json(req, 200, { ...d, ok: r.ok && d.ok !== false });
      } catch (e) {
        return json(req, 200, { ok: false, error: "tablet_unreachable",
          detail: String((e as Error)?.message || e).slice(0, 160) });
      }
    }

    return json(req, 400, { ok: false, error: "unknown_action", actions: ["status", "radar", "cleanup", "restart", "tunnel", "render_status", "render_start", "duo_anime_start", "render_job", "render_video", "render_thumb", "presets_list", "presets_delete", "preset_thumb", "presets_save", "admin_file"] });
  } catch (e) {
    return json(req, 500, { ok: false, error: "internal", detail: String((e as Error)?.message || e).slice(0, 300) });
  }
});
