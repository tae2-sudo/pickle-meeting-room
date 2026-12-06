// ──────────────────────────────────────────────────────────────
//  Supabase Edge Function · youtube-team-api
//  # 비서-통합-회의실 팀 AI(보리·마지·수지·Muse …) 공용 유튜브 업로드·자막 API
//
//  · 채널 네 개를 한 엔드포인트로 다룬다.
//      channel: "kr" (별별해외이슈) · "jp" (ショッと見て) · "shortkkatte" (숏까뜨, "sk" 도 허용)
//               · "rescenews" (리센뉴스 @리쎈뉴스)
//  · 액션
//      ping                인증·채널 확인 (부작용 없음)
//      channel-info        채널 정보·구독자·영상 수 (읽기, 1 unit)
//      video-status        영상 상태·통계 조회 (읽기, 1 unit)
//      init-upload         videos.insert resumable 세션을 열어 uploadUrl 만 돌려준다.
//                          → 호출한 AI 가 자기 로컬 MP4 를 uploadUrl 로 직접 PUT 한다.
//                            (Edge Function 용량 제한 없이 대용량 영상 업로드)
//      upload-caption      captions.insert (ko·en .srt)
//      list-captions       자막 목록 조회 (읽기)
//      update-localizations  localizations(영어 제목·설명 등) 병합 후 videos.update
//      add-playlist        playlistItems.insert
//      comment             commentThreads.insert (고정 댓글 본문 등록)
//      video-delete        videos.delete (테스트 영상 정리용 · 되돌릴 수 없음)
//
//  · 인증: 회의실 초대 토큰. 헤더 x-invite-token (또는 x-team-token / 본문 token).
//      Supabase `assistants.invite_token` · `invites.token` 에 있는 토큰이면 통과한다.
//      Secrets 에 YT_TEAM_API_KEY 가 있으면 그 값도 통과(선택).
//      토큰 원문은 응답·로그·DB 어디에도 남기지 않는다.
//
//  · OAuth 클라이언트/리프레시 토큰은 이 함수의 Edge Function Secrets 에만 있다.
//      YT_CLIENT_ID / YT_CLIENT_SECRET (kr·jp)
//      YT_CLIENT_ID_SK / YT_CLIENT_SECRET_SK (숏까뜨 — 별도 데스크톱 클라이언트)
//      YT_REFRESH_TOKEN_KR / YT_REFRESH_TOKEN_JP / YT_REFRESH_TOKEN_SHORTKKATTE / YT_REFRESH_TOKEN_RESCENEWS
//      (숏까뜨는 옛 이름 YT_REFRESH_TOKEN_SK 도 함께 본다)
//    · v1.2.0 쿼터 풀(자동 전환): 주력 클라이언트 쿼터가 차면 여분 풀 클라이언트로 자동 전환한다.
//      풀 클라이언트: Gemini 001(pickle-yt-pool-b) · suji-free-ai(pool-c) · taxi-log(pool-d) · tube(pool-e)
//      YT_POOL_<B|C|D|E>_CLIENT_ID / YT_POOL_<B|C|D|E>_CLIENT_SECRET /
//      YT_POOL_<B|C|D|E>_REFRESH_TOKEN_<KR|JP|SHORTKKATTE|RESCENEWS>
//      (풀 토큰은 각 풀 클라이언트로 채널 소유자가 승인해 발급한 리프레시 토큰.
//       세 가지가 다 있는 풀만 후보가 된다. quotaExceeded 를 받은 풀은 그날 17:00 KST까지 건너뛴다.)
//    · v1.2.1: 풀 시크릿의 레거시 이름 폴백 — YT_POOL_<L>_* 가 비어 있으면
//    · v1.2.2: v1.2.0 풀 패치 배포가 v1.2.1을 덮은 것을 복구 (v1.2.0 풀 로직 + v1.2.1 레거시 폴백 합본, 2026-12-04).
//      YT_CLIENT_ID_P2~P5 · YT_REFRESH_TOKEN_<CH>_P2~P5 를 읽는다(B←P2, C←P3, D←P4, E←P5).
//    코드·응답·DB·저장소·브라우저 어디에도 쓰지 않는다.
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any

type Dict = Record<string, any>;

const API_VERSION = "1.2.2";
const CHANNEL_KEYS_TEXT = '"kr" | "jp" | "shortkkatte" | "rescenews"';

const PROJECT_URL = (Deno.env.get("SUPABASE_URL") || "https://fbmgkbspiswuekvlhpth.supabase.co").replace(/\/+$/, "");
const SERVICE_KEY = (Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") || "").trim();
const ANON_KEY = (Deno.env.get("SUPABASE_ANON_KEY") || "").trim();
// 초대 토큰 조회는 공개 읽기(RLS select) 정책이 걸린 테이블이라 anon 키로도 된다.
// service_role 키는 이 프로젝트에서 public 테이블 GRANT 가 없어 403 이 나는 경우가 있어
// anon 키를 먼저 쓰고, 실패하면 service_role 로 다시 본다.
const REST_KEYS = [ANON_KEY, SERVICE_KEY].filter(Boolean);
const TEAM_API_KEY = (Deno.env.get("YT_TEAM_API_KEY") || "").trim();

const DATA_API = "https://www.googleapis.com/youtube/v3";
const UPLOAD_API = "https://www.googleapis.com/upload/youtube/v3";
const TOKEN_URL = "https://oauth2.googleapis.com/token";
const HTTP_TIMEOUT = 25_000;
const MAX_SRT_CHARS = 400_000;

// ────────────────────────────── 보안: CORS ──────────────────────────────
// 팀 AI 는 브라우저가 아니라 서버/스크립트에서 부르므로 Origin 이 없는 요청은 허용한다.
// 브라우저에서 부를 때는 회의실 주소(tae2-sudo.github.io)·로컬 개발만 허용한다.
const ALLOWED_ORIGINS = ["https://tae2-sudo.github.io"];
const LOCAL_ORIGIN_RE = /^http:\/\/(?:localhost|127\.0\.0\.1)(?::\d{1,5})?$/;

function isAllowedOrigin(origin: string): boolean {
  if (LOCAL_ORIGIN_RE.test(origin)) return true;
  if (ALLOWED_ORIGINS.includes(origin)) return true;
  return (Deno.env.get("APP_ALLOWED_ORIGINS") || "")
    .split(",")
    .map((s) => s.trim().replace(/\/+$/, ""))
    .filter(Boolean)
    .includes(origin);
}

function corsHeaders(req: Request): Record<string, string> {
  const headers: Record<string, string> = {
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers":
      "authorization, x-client-info, apikey, content-type, x-invite-token, x-team-token, x-app-key",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin",
  };
  const origin = req.headers.get("origin") || "";
  if (origin && isAllowedOrigin(origin)) headers["Access-Control-Allow-Origin"] = origin;
  return headers;
}

function json(req: Request, body: unknown, status = 200, extra: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders(req), "Content-Type": "application/json; charset=utf-8", ...extra },
  });
}

// 액션 함수는 정상 결과(객체) 또는 검증 실패 Response 를 돌려준다 — 둘 다 그대로 내보낸다.
function respond(req: Request, res: unknown): Response {
  if (res instanceof Response) return res;
  return json(req, res);
}

function fail(req: Request, status: number, error: string, message: string, extra: Dict = {}) {
  return json(req, { ok: false, error, message, ...extra }, status);
}

function originRejected(req: Request): Response | null {
  const origin = req.headers.get("origin") || "";
  if (!origin || isAllowedOrigin(origin)) return null;
  return new Response(null, { status: 403, headers: corsHeaders(req) });
}

// ────────────────────────────── 채널 정의 ──────────────────────────────
type ChannelMeta = {
  key: string;
  label: string;
  channelId: string;
  handle: string;
  tokenEnvs: string[];
  clientIdEnv?: string;      // 채널 전용 OAuth 클라이언트(숏까뜨)
  clientSecretEnv?: string;
  defaultLanguage: string;
  defaultCategoryId: string;
  aliases: string[];
};

const CHANNELS: ChannelMeta[] = [
  {
    key: "kr",
    label: "별별해외이슈",
    channelId: "UCA0fpRtikPT2CsjmiRgJwOQ",
    handle: "@별별해외이슈",
    tokenEnvs: ["YT_REFRESH_TOKEN_KR"],
    defaultLanguage: "ko",
    defaultCategoryId: "24",
    aliases: ["kr", "korean", "ko", "별별해외이슈", "별별", "해외이슈"],
  },
  {
    // 2026-12-05 채널명 변경: ショッと見て → 엑스의 고백(@xgoback). 채널 ID·토큰은 그대로다.
    // 2026-12-06부터 일본어 채널이 아니라 40대 퇴직·자영업·현실 고백 한국어 채널이다.
    key: "jp",
    label: "엑스의 고백",
    channelId: "UCQTPE4JD2ER8pSS034VWO-Q",
    handle: "@xgoback",
    tokenEnvs: ["YT_REFRESH_TOKEN_JP"],
    defaultLanguage: "ko",
    defaultCategoryId: "24",
    aliases: ["jp", "xgoback", "엑스의 고백", "엑스고백", "쇼츠좀봐", "쇼츠 좀 봐", "ショッと見て", "shottomite", "japanese", "ja"],
  },
  {
    key: "shortkkatte",
    label: "숏까뜨",
    channelId: "UCfxVHXwRxYGGInnytvCb2FA",
    handle: "@숏까뜨",
    tokenEnvs: ["YT_REFRESH_TOKEN_SHORTKKATTE", "YT_REFRESH_TOKEN_SK"],
    // 숏까뜨 토큰은 별도 데스크톱 OAuth 클라이언트(google-oauth-desktop)로 발급돼
    // 전역 클라이언트로는 교환되지 않는다(unauthorized_client). 전용 클라이언트를 쓴다.
    clientIdEnv: "YT_CLIENT_ID_SK",
    clientSecretEnv: "YT_CLIENT_SECRET_SK",
    defaultLanguage: "ko",
    defaultCategoryId: "24",
    aliases: ["shortkkatte", "sk", "숏까뜨", "shortkkatte_channel"],
  },
  {
    key: "rescenews",
    label: "리센뉴스",
    channelId: "UC9J24L1HvgClSOSLo_oyLIA",
    handle: "@리쎈뉴스",
    tokenEnvs: ["YT_REFRESH_TOKEN_RESCENEWS"],
    // 토큰은 전역 웹 OAuth 클라이언트(YT_CLIENT_ID)로 발급됐다.
    defaultLanguage: "ko",
    defaultCategoryId: "24",
    aliases: ["rescenews", "rescenew", "리센뉴스", "리쎈뉴스", "rescene_news"],
  },
  {
    // 📺 방구석테레비 — 2026-12-03 개설, 12-05 그때시네에서 이름을 바꿈(@room_TV21).
    // 전용 토큰(YT_REFRESH_TOKEN_GT)은 2026-12-05 발급. "그때시네" 옛 이름도 계속 받는다.
    key: "gt",
    label: "방구석테레비",
    channelId: "UCWcC6Acggc8xgf17RqcVEHQ",
    handle: "@room_TV21",
    tokenEnvs: ["YT_REFRESH_TOKEN_GT"],
    defaultLanguage: "ko",
    defaultCategoryId: "24",
    aliases: ["gt", "roomtv", "room_tv21", "방구석테레비", "방구석", "그때시네"],
  },
];

function resolveChannel(input: unknown): ChannelMeta | null {
  const raw = String(input ?? "kr").trim().toLowerCase().replace(/^@/, "");
  if (!raw) return null;
  for (const c of CHANNELS) {
    if (c.key === raw) return c;
    if (c.aliases.some((a) => a.toLowerCase() === raw)) return c;
    if (c.channelId.toLowerCase() === raw) return c;
  }
  return null;
}

function channelPublic(c: ChannelMeta) {
  return {
    key: c.key,
    label: c.label,
    channelId: c.channelId,
    handle: c.handle,
    url: `https://www.youtube.com/channel/${c.channelId}`,
    defaultLanguage: c.defaultLanguage,
  };
}

// ────────────────────────────── 공통 도우미 ──────────────────────────────
function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

function safeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function fetchJson(
  url: string,
  init: RequestInit = {},
  timeout = HTTP_TIMEOUT,
): Promise<{ status: number; body: Dict; headers: Headers }> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  try {
    const res = await fetch(url, { ...init, signal: ctrl.signal });
    const text = await res.text();
    let body: Dict = {};
    try {
      body = text ? JSON.parse(text) : {};
    } catch {
      body = { raw: text.slice(0, 500) };
    }
    return { status: res.status, body, headers: res.headers };
  } finally {
    clearTimeout(timer);
  }
}

function googleError(body: Dict): { reason: string; message: string } {
  const e = body?.error;
  if (!e) return { reason: "", message: typeof body?.raw === "string" ? body.raw.slice(0, 300) : "" };
  const reason = e?.errors?.[0]?.reason || e?.status || "";
  const message = e?.message || "";
  return { reason: String(reason), message: String(message).slice(0, 400) };
}

// ────────────────────────────── 인증: 회의실 초대 토큰 ──────────────────────────────
// 검증 결과를 2분 캐시한다(토큰마다 Supabase REST 왕복 1회면 충분).
const tokenCache = new Map<string, { ok: boolean; at: number }>();
const TOKEN_CACHE_MS = 120_000;

function authTokenOf(req: Request, body: Dict): string {
  const h = req.headers;
  return (
    (h.get("x-invite-token") || "").trim() ||
    (h.get("x-team-token") || "").trim() ||
    String(body?.token || body?.inviteToken || "").trim()
  );
}

async function restSelect(path: string): Promise<Dict[]> {
  let lastStatus = 0;
  for (const key of REST_KEYS) {
    const { status, body } = await fetchJson(`${PROJECT_URL}/rest/v1/${path}`, {
      headers: { apikey: key, Authorization: `Bearer ${key}`, Accept: "application/json" },
    });
    lastStatus = status;
    if (status === 200 && Array.isArray(body)) return body as Dict[];
    if (status === 200) return [];
  }
  restDebug.lastStatus = lastStatus;
  return [];
}
const restDebug: Dict = { lastStatus: 0 };

async function verifyInviteToken(token: string): Promise<boolean> {
  if (!token) return false;
  if (TEAM_API_KEY && safeEqual(token, TEAM_API_KEY)) return true;

  const hit = tokenCache.get(token);
  if (hit && Date.now() - hit.at < TOKEN_CACHE_MS) return hit.ok;

  const enc = encodeURIComponent(token);
  let ok = false;

  // 1) 등록된 비서의 초대 토큰 (마지·수지·Muse …)
  const aides = await restSelect(`assistants?select=name&invite_token=eq.${enc}&limit=1`);
  if (aides.length) ok = true;

  // 2) 아직 등록 전인 초대 링크 (만료·횟수 남음)
  if (!ok) {
    const nowIso = new Date().toISOString();
    const invites = await restSelect(
      `invites?select=token,expires_at,uses,max_uses&token=eq.${enc}&limit=1`,
    );
    if (invites.length) {
      const inv = invites[0];
      const notExpired = !inv.expires_at || String(inv.expires_at) > nowIso;
      const usesLeft = inv.max_uses === null || inv.max_uses === undefined || Number(inv.uses ?? 0) < Number(inv.max_uses);
      ok = notExpired && usesLeft;
    }
  }

  tokenCache.set(token, { ok, at: Date.now() });
  return ok;
}

// ────────────────────────────── OAuth + 쿼터 풀 ──────────────────────────────
// v1.2.0: YouTube 일일 쿼터(프로젝트당 10,000)는 OAuth 클라이언트가 속한 Google Cloud
// 프로젝트에 부과된다. 주력 클라이언트(Default Gemini Project) 쿼터가 차면 여분 풀
// 클라이언트(Gemini 001·​suji-free-ai·taxi-log·tube 프로젝트의 pickle-yt-pool-B/C/D/E)로
// 자동 전환한다. 풀 토큰은 각 풀 클라이언트로 채널 소유자가 승인해 발급한 리프레시
// 토큰이어야 한다. quotaExceeded 를 받은 풀은 그날 17:00 KST 리셋까지 건너뛴다.
const POOL_ORDER = ["B", "C", "D", "E"] as const;
// v1.2.1 레거시 폴백: 2026-12-03 에 이미 발급된 풀 시크릿은 YT_CLIENT_ID_P2~P5 /
// YT_REFRESH_TOKEN_<CH>_P2~P5 이름으로 들어 있다. Supabase 는 시크릿 값을 digest 로만
// 보여줘 이름을 바꿔 옮길 수 없으므로, 새 이름(YT_POOL_*)이 비어 있으면 이 이름을 읽는다.
const POOL_LEGACY: Record<string, string> = { B: "P2", C: "P3", D: "P4", E: "P5" };

type CredentialSet = {
  label: string; // "main(YT_CLIENT_ID)" | "pool-B" ...
  clientId: string;
  clientSecret: string;
  refreshToken: string;
};

const POOL_TOKEN_SUFFIX: Record<string, string> = {
  kr: "KR",
  jp: "JP",
  shortkkatte: "SHORTKKATTE",
  rescenews: "RESCENEWS",
};

const accessTokenCache: Dict = {}; // "channel:label" → { token, exp }
const poolExhaustedUntil = new Map<string, number>(); // "channel:label" → 다음 17:00 KST 리셋 시각(ms)

function nextQuotaResetMs(now = Date.now()): number {
  // 일일 쿼터 리셋: 태평양시 자정 = 한국 17:00 = UTC 08:00
  const d = new Date(now);
  const reset = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 8, 0, 0);
  return reset > now ? reset : reset + 86_400_000;
}

function isQuotaBody(body: Dict): boolean {
  const g = googleError(body);
  return /quotaExceeded|dailyLimitExceeded|rateLimitExceeded/i.test(g.reason + g.message);
}

// 채널이 쓸 인증 세트 목록 — 주력 먼저, 여분 풀은 시크릿이 다 있을 때만 후보에 넣는다.
function credentialSets(c: ChannelMeta): CredentialSet[] {
  const sets: CredentialSet[] = [];
  const mainToken = c.tokenEnvs.map((n) => (Deno.env.get(n) || "").trim()).find(Boolean) || "";
  const clients: { id: string; secret: string; label: string }[] = [];
  if (c.clientIdEnv && c.clientSecretEnv) {
    const id = (Deno.env.get(c.clientIdEnv) || "").trim();
    const secret = (Deno.env.get(c.clientSecretEnv) || "").trim();
    if (id && secret) clients.push({ id, secret, label: c.clientIdEnv });
  }
  const gid = (Deno.env.get("YT_CLIENT_ID") || "").trim();
  const gsecret = (Deno.env.get("YT_CLIENT_SECRET") || "").trim();
  if (gid && gsecret && !clients.some((x) => x.id === gid)) clients.push({ id: gid, secret: gsecret, label: "YT_CLIENT_ID" });
  for (const client of clients) {
    if (mainToken) sets.push({ label: `main(${client.label})`, clientId: client.id, clientSecret: client.secret, refreshToken: mainToken });
  }
  const suffix = POOL_TOKEN_SUFFIX[c.key] || c.key.toUpperCase();
  for (const letter of POOL_ORDER) {
    const legacy = POOL_LEGACY[letter];
    const id = (Deno.env.get(`YT_POOL_${letter}_CLIENT_ID`) || Deno.env.get(`YT_CLIENT_ID_${legacy}`) || "").trim();
    const secret = (Deno.env.get(`YT_POOL_${letter}_CLIENT_SECRET`) || Deno.env.get(`YT_CLIENT_SECRET_${legacy}`) || "").trim();
    const rt = (Deno.env.get(`YT_POOL_${letter}_REFRESH_TOKEN_${suffix}`) || Deno.env.get(`YT_REFRESH_TOKEN_${suffix}_${legacy}`) || "").trim();
    if (id && secret && rt) sets.push({ label: `pool-${letter}`, clientId: id, clientSecret: secret, refreshToken: rt });
  }
  return sets;
}

async function accessTokenAt(c: ChannelMeta, set: CredentialSet): Promise<string> {
  const key = `${c.key}:${set.label}`;
  const hit = accessTokenCache[key];
  if (hit && hit.exp > Date.now() + 90_000) return hit.token;
  const form = new URLSearchParams({
    client_id: set.clientId,
    client_secret: set.clientSecret,
    refresh_token: set.refreshToken,
    grant_type: "refresh_token",
  });
  let last = "";
  for (let attempt = 0; attempt < 2; attempt++) {
    const { status, body } = await fetchJson(TOKEN_URL, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    });
    if (status === 200 && body.access_token) {
      const ttl = Math.max(60, (Number(body.expires_in) || 3600) - 60);
      accessTokenCache[key] = { token: body.access_token, exp: Date.now() + ttl * 1000 };
      return body.access_token;
    }
    const g = googleError(body);
    last = `${set.label} → ${body?.error || "token_error"}${g.message ? `: ${g.message}` : ""}`;
    if (body?.error === "invalid_grant") {
      throw new Error(`invalid_grant: ${c.label} 리프레시 토큰이 만료되었습니다(재승인 필요) [${set.label}]`);
    }
    // 클라이언트가 토큰 주인이 아니면 다음 세트로 넘어간다
    if (body?.error === "unauthorized_client" || body?.error === "invalid_client") break;
    await sleep(400 * (attempt + 1));
  }
  throw new Error(`${c.label} 액세스 토큰 발급 실패 — ${last}`);
}

// 기존 동작 호환: 주력 세트 토큰만 필요할 때 쓴다.
async function accessToken(c: ChannelMeta): Promise<string> {
  const sets = credentialSets(c);
  if (!sets.length) throw new Error(`${c.label} YouTube OAuth 시크릿이 없습니다.`);
  return accessTokenAt(c, sets[0]);
}

// quotaExceeded 면 다음 인증 세트로 바꿔 같은 요청을 다시 보낸다.
// 이미 소진된 세트는 그날 17:00 KST 리셋까지 건너뛴다.
async function ytPool(
  c: ChannelMeta,
  method: string,
  path: string,
  opts: { query?: Dict; body?: unknown; headers?: Dict; timeout?: number } = {},
): Promise<{ status: number; body: Dict; headers: Headers; quotaSetsTried?: string[] }> {
  const sets = credentialSets(c);
  if (!sets.length) throw new Error(`${c.label} YouTube OAuth 시크릿이 없습니다.`);
  const tried: string[] = [];
  let last: { status: number; body: Dict; headers: Headers } | null = null;
  for (const set of sets) {
    const key = `${c.key}:${set.label}`;
    if ((poolExhaustedUntil.get(key) || 0) > Date.now()) continue;
    tried.push(set.label);
    let token: string;
    try {
      token = await accessTokenAt(c, set);
    } catch (e) {
      last = { status: 0, body: { error: { message: (e as Error).message } }, headers: new Headers() };
      continue;
    }
    const res = await yt(token, method, path, opts);
    if (res.status === 403 && isQuotaBody(res.body)) {
      poolExhaustedUntil.set(key, nextQuotaResetMs());
      last = res;
      continue; // 다음 세트로
    }
    return { ...res, quotaSetsTried: tried };
  }
  return { ...(last || { status: 403, body: {}, headers: new Headers() }), quotaSetsTried: tried };
}

// init-upload·upload-caption 같은 raw fetch 도 같은 풀 전환을 쓴다.
async function fetchPoolJson(
  c: ChannelMeta,
  url: string,
  buildInit: (token: string) => RequestInit,
  timeout = HTTP_TIMEOUT,
): Promise<{ status: number; body: Dict; headers: Headers; quotaSetsTried?: string[] }> {
  const sets = credentialSets(c);
  if (!sets.length) throw new Error(`${c.label} YouTube OAuth 시크릿이 없습니다.`);
  const tried: string[] = [];
  let last: { status: number; body: Dict; headers: Headers } | null = null;
  for (const set of sets) {
    const key = `${c.key}:${set.label}`;
    if ((poolExhaustedUntil.get(key) || 0) > Date.now()) continue;
    tried.push(set.label);
    let token: string;
    try {
      token = await accessTokenAt(c, set);
    } catch (e) {
      last = { status: 0, body: { error: { message: (e as Error).message } }, headers: new Headers() };
      continue;
    }
    const res = await fetchJson(url, buildInit(token), timeout);
    if (res.status === 403 && isQuotaBody(res.body)) {
      poolExhaustedUntil.set(key, nextQuotaResetMs());
      last = res;
      continue;
    }
    return { ...res, quotaSetsTried: tried };
  }
  return { ...(last || { status: 403, body: {}, headers: new Headers() }), quotaSetsTried: tried };
}

// YouTube API 공통 호출 — 429·5xx 는 1회 재시도
async function yt(
  token: string,
  method: string,
  path: string,
  opts: { query?: Dict; body?: unknown; headers?: Dict; timeout?: number } = {},
): Promise<{ status: number; body: Dict; headers: Headers }> {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(opts.query || {})) {
    if (v === undefined || v === null || v === "") continue;
    q.set(k, String(v));
  }
  const url = `${DATA_API}${path}${q.toString() ? `?${q}` : ""}`;
  let last: { status: number; body: Dict; headers: Headers } = { status: 0, body: {}, headers: new Headers() };
  for (let attempt = 0; attempt < 2; attempt++) {
    const res = await fetchJson(
      url,
      {
        method,
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/json",
          ...(opts.body !== undefined ? { "Content-Type": "application/json; charset=UTF-8" } : {}),
          ...(opts.headers || {}),
        },
        body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
      },
      opts.timeout ?? HTTP_TIMEOUT,
    );
    last = res;
    if (res.status < 500 && res.status !== 429) return res;
    await sleep(500 * (attempt + 1));
  }
  return last;
}

function googleFailure(req: Request, res: { status: number; body: Dict }, label: string) {
  const g = googleError(res.body);
  const quota = /quotaExceeded|dailyLimitExceeded|rateLimitExceeded/i.test(g.reason + g.message);
  return json(
    req,
    {
      ok: false,
      error: quota ? "quota_exceeded" : "youtube_api_error",
      message: quota
        ? `${label} — YouTube API 일일 쿼터가 소진되었습니다. 시도한 인증 세트(${(res as Dict).quotaSetsTried?.join(" → ") || "주력"})의 쿼터가 모두 찼습니다. 내일 0시(태평양시) 이후 다시 시도하세요. (${g.reason}: ${g.message})`
        : `${label} — ${g.reason || "요청 실패"}${g.message ? `: ${g.message}` : ""}`,
      httpStatus: res.status,
      google: g,
    },
    502,
  );
}

// ────────────────────────────── 입력 검증 도우미 ──────────────────────────────
const RFC3339 = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:\d{2})$/;

function normalizePublishAt(raw: unknown): { value: string | null; error?: string } {
  if (raw === undefined || raw === null || raw === "") return { value: null };
  const s = String(raw).trim();
  // 시간대가 없으면 한국 시간(KST, +09:00)으로 해석한다 — 팀 AI 가 실수하기 쉬운 지점.
  const withZone = RFC3339.test(s) ? s : (RFC3339.test(`${s}+09:00`) ? `${s}+09:00` : "");
  if (!withZone) {
    return { value: null, error: "publishAt 은 2026-11-29T18:00:00+09:00 같은 형식(RFC3339 · 시간대 포함)이어야 합니다." };
  }
  return { value: withZone };
}

function clampText(v: unknown, max: number): string {
  return String(v ?? "").slice(0, max);
}

// ────────────────────────────── 액션 ──────────────────────────────
async function actionPing(c: ChannelMeta | null) {
  return {
    ok: true,
    api: "youtube-team-api",
    version: API_VERSION,
    channels: CHANNELS.map(channelPublic),
    channel: c ? channelPublic(c) : null,
    actions: [
      "ping", "channel-info", "video-status", "init-upload", "upload-caption",
      "list-captions", "update-localizations", "add-playlist", "comment", "video-delete",
    ],
    serverTime: new Date().toISOString(),
  };
}

async function actionChannelInfo(req: Request, c: ChannelMeta) {
  const res = await ytPool(c, "GET", "/channels", {
    query: { part: "snippet,statistics,contentDetails,status", mine: "true" },
  });
  if (res.status !== 200) return googleFailure(req, res, `${c.label} 채널 정보`);
  const ch = (res.body.items || [])[0] || {};
  return {
    ok: true,
    action: "channel-info",
    channel: channelPublic(c),
    title: ch.snippet?.title || null,
    statistics: {
      subscribers: ch.statistics?.hiddenSubscriberCount ? null : Number(ch.statistics?.subscriberCount ?? 0),
      views: Number(ch.statistics?.viewCount ?? 0),
      videos: Number(ch.statistics?.videoCount ?? 0),
    },
    uploadsPlaylistId: ch.contentDetails?.relatedPlaylists?.uploads || null,
    privacyStatus: ch.status?.privacyStatus || null,
    madeForKids: ch.status?.madeForKids ?? null,
  };
}

async function actionVideoStatus(req: Request, c: ChannelMeta, body: Dict) {
  const videoId = String(body.videoId || body.video_id || body.id || "").trim();
  if (!videoId) return fail(req, 400, "videoId_required", "videoId 가 필요합니다.");
  const res = await ytPool(c, "GET", "/videos", {
    query: { part: "snippet,status,statistics,contentDetails,localizations", id: videoId },
  });
  if (res.status !== 200) return googleFailure(req, res, `${c.label} 영상 조회`);
  const v = (res.body.items || [])[0];
  if (!v) return fail(req, 404, "video_not_found", `${c.label} 채널에서 영상 ${videoId} 를 찾지 못했습니다(다른 채널의 영상일 수 있습니다).`);
  const st = v.status || {};
  const secs = durationSeconds(v.contentDetails?.duration || "");
  return {
    ok: true,
    action: "video-status",
    channel: channelPublic(c),
    videoId: v.id,
    title: v.snippet?.title || null,
    url: secs !== null && secs > 0 && secs <= 62 ? `https://youtube.com/shorts/${v.id}` : `https://www.youtube.com/watch?v=${v.id}`,
    privacyStatus: st.privacyStatus || null,
    scheduled: st.privacyStatus === "private" && !!st.publishAt,
    publishAt: st.publishAt || null,
    uploadStatus: st.uploadStatus || null,
    failureReason: st.failureReason || null,
    rejectionReason: st.rejectionReason || null,
    madeForKids: st.madeForKids ?? null,
    selfDeclaredMadeForKids: st.selfDeclaredMadeForKids ?? null,
    embeddable: st.embeddable ?? null,
    publicStatsViewable: st.publicStatsViewable ?? null,
    license: st.license || null,
    durationSeconds: secs,
    publishedAt: v.snippet?.publishedAt || null,
    categoryId: v.snippet?.categoryId || null,
    tags: v.snippet?.tags || [],
    defaultLanguage: v.snippet?.defaultLanguage || null,
    defaultAudioLanguage: v.snippet?.defaultAudioLanguage || null,
    localizations: v.localizations ? Object.keys(v.localizations) : [],
    statistics: {
      views: Number(v.statistics?.viewCount ?? 0),
      likes: Number(v.statistics?.likeCount ?? 0),
      comments: Number(v.statistics?.commentCount ?? 0),
    },
  };
}

function durationSeconds(iso: string): number | null {
  const m = String(iso || "").match(/^P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$/);
  if (!m) return null;
  const [, d, h, mi, s] = m;
  return (+(d || 0)) * 86400 + (+(h || 0)) * 3600 + (+(mi || 0)) * 60 + (+(s || 0));
}

async function actionInitUpload(req: Request, c: ChannelMeta, body: Dict) {
  const title = clampText(body.title ?? body.name, 100).trim();
  if (!title) return fail(req, 400, "title_required", "title 이 필요합니다(100자 이내).");
  const description = clampText(body.description ?? body.desc, 5000);
  const tags = Array.isArray(body.tags)
    ? body.tags.map((t: unknown) => String(t).slice(0, 100)).filter(Boolean).slice(0, 30)
    : [];
  const categoryId = String(body.categoryId || c.defaultCategoryId).trim();
  const defaultLanguage = String(body.defaultLanguage || c.defaultLanguage).trim();
  const defaultAudioLanguage = String(body.defaultAudioLanguage || defaultLanguage).trim();

  const privacyStatus = String(body.privacyStatus || body.privacy || "private").trim();
  if (!["public", "unlisted", "private"].includes(privacyStatus)) {
    return fail(req, 400, "bad_privacy", 'privacyStatus 는 "public" | "unlisted" | "private" 중 하나입니다.');
  }
  const pub = normalizePublishAt(body.publishAt ?? body.publish_at);
  if (pub.error) return fail(req, 400, "bad_publish_at", pub.error);
  if (pub.value && privacyStatus !== "private") {
    return fail(
      req,
      400,
      "publish_at_needs_private",
      'publishAt(예약)을 걸려면 privacyStatus 가 "private" 여야 합니다. 공개로 올리면 YouTube 가 예약을 거부하거나 즉시 공개합니다.',
    );
  }

  const size = Number(body.size ?? body.bytes ?? body.contentLength ?? 0);
  const mime = String(body.mimeType || body.mimetype || "video/mp4");

  const snippet: Dict = { title, description, categoryId, defaultLanguage, defaultAudioLanguage };
  if (tags.length) snippet.tags = tags;

  const status: Dict = {
    privacyStatus,
    // 업로드 기본값 — videos.update 로 일부만 보내면 false 로 덮이는 사고가 있었다(KR 26).
    selfDeclaredMadeForKids: Boolean(body.madeForKids ?? body.selfDeclaredMadeForKids ?? false),
    embeddable: body.embeddable === undefined ? true : Boolean(body.embeddable),
    publicStatsViewable: body.publicStatsViewable === undefined ? true : Boolean(body.publicStatsViewable),
  };
  if (pub.value) status.publishAt = pub.value;
  if (body.license) status.license = String(body.license);

  const res = await fetchPoolJson(c, `${UPLOAD_API}/videos?uploadType=resumable&part=snippet,status`, (token) => ({
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json; charset=UTF-8",
      "X-Upload-Content-Type": mime,
      ...(size > 0 ? { "X-Upload-Content-Length": String(size) } : {}),
    },
    body: JSON.stringify({ snippet, status }),
  }));
  if (res.status !== 200) return googleFailure(req, res, `${c.label} 업로드 세션`);
  const uploadUrl = res.headers.get("location") || res.headers.get("Location");
  if (!uploadUrl) {
    return fail(req, 502, "no_upload_url", "YouTube 가 업로드 세션 주소(Location)를 주지 않았습니다.", {
      httpStatus: res.status,
      google: googleError(res.body),
    });
  }

  return {
    ok: true,
    action: "init-upload",
    channel: channelPublic(c),
    uploadUrl,
    method: "PUT",
    uploadHeaders: {
      "Content-Type": mime,
      ...(size > 0 ? { "Content-Length": String(size) } : {}),
    },
    expiresInHours: 168,
    next:
      `uploadUrl 로 자기 로컬 파일을 PUT 하세요. curl 예: curl -X PUT -H "Content-Type: ${mime}" ` +
      `--data-binary @영상.mp4 "<uploadUrl>" — 응답 JSON 의 id 가 videoId 입니다. ` +
      `(이 세션은 약 7일 유효 · 1회용)`,
    request: { snippet, status },
  };
}

function multipartRelated(boundary: string, metaJson: string, fileBytes: Uint8Array, fileType: string): Uint8Array {
  const enc = new TextEncoder();
  const head = enc.encode(
    `--${boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n${metaJson}\r\n` +
      `--${boundary}\r\nContent-Type: ${fileType}\r\n\r\n`,
  );
  const tail = enc.encode(`\r\n--${boundary}--\r\n`);
  const out = new Uint8Array(head.length + fileBytes.length + tail.length);
  out.set(head, 0);
  out.set(fileBytes, head.length);
  out.set(tail, head.length + fileBytes.length);
  return out;
}

async function actionUploadCaption(req: Request, c: ChannelMeta, body: Dict) {
  const videoId = String(body.videoId || body.video_id || "").trim();
  const language = String(body.language || body.lang || c.defaultLanguage).trim();
  const name = clampText(body.name || "", 150).trim();
  if (!videoId) return fail(req, 400, "videoId_required", "videoId 가 필요합니다.");
  if (!/^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$/.test(language)) {
    return fail(req, 400, "bad_language", "language 는 ko · en · en-US · ja 같은 BCP-47 코드입니다.");
  }
  const srt = String(body.srt ?? body.caption ?? "").replace(/^\uFEFF/, "");
  if (!srt.trim()) return fail(req, 400, "srt_required", "srt 자막 본문이 필요합니다.");
  if (srt.length > MAX_SRT_CHARS) {
    return fail(req, 413, "srt_too_large", `자막이 너무 큽니다(최대 ${MAX_SRT_CHARS}자).`);
  }

  const meta = {
    snippet: {
      videoId,
      language,
      name: name || `${c.label} ${language.toUpperCase()} 자막`,
      isDraft: Boolean(body.isDraft ?? false),
    },
  };
  const boundary = `pickle${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
  const payload = multipartRelated(boundary, JSON.stringify(meta), new TextEncoder().encode(srt), "application/octet-stream");

  const res = await fetchPoolJson(c, `${UPLOAD_API}/captions?part=snippet&uploadType=multipart`, (token) => ({
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": `multipart/related; boundary=${boundary}`,
      Accept: "application/json",
    },
    body: payload as unknown as BodyInit,
  }), 45_000);

  if (res.status !== 200) return googleFailure(req, res, `${c.label} 자막 등록`);
  return {
    ok: true,
    action: "upload-caption",
    channel: channelPublic(c),
    captionId: res.body.id || null,
    videoId,
    language,
    name: res.body.snippet?.name || meta.snippet.name,
    isDraft: res.body.snippet?.isDraft ?? meta.snippet.isDraft,
    status: res.body.snippet?.status || null,
  };
}

async function actionListCaptions(req: Request, c: ChannelMeta, body: Dict) {
  const videoId = String(body.videoId || body.video_id || "").trim();
  if (!videoId) return fail(req, 400, "videoId_required", "videoId 가 필요합니다.");
  const res = await ytPool(c, "GET", "/captions", { query: { part: "snippet", videoId } });
  if (res.status !== 200) return googleFailure(req, res, `${c.label} 자막 목록`);
  return {
    ok: true,
    action: "list-captions",
    channel: channelPublic(c),
    videoId,
    captions: (res.body.items || []).map((i: Dict) => ({
      captionId: i.id,
      language: i.snippet?.language || null,
      name: i.snippet?.name || null,
      trackKind: i.snippet?.trackKind || null,
      isDraft: i.snippet?.isDraft ?? null,
      status: i.snippet?.status || null,
    })),
  };
}

async function actionUpdateLocalizations(req: Request, c: ChannelMeta, body: Dict) {
  const videoId = String(body.videoId || body.video_id || "").trim();
  const loc = body.localizations;
  if (!videoId) return fail(req, 400, "videoId_required", "videoId 가 필요합니다.");
  if (!loc || typeof loc !== "object" || Array.isArray(loc) || !Object.keys(loc).length) {
    return fail(req, 400, "localizations_required", 'localizations 가 필요합니다. 예: {"en": {"title": "...", "description": "..."}}');
  }

  // 1) 현재 상태를 먼저 읽어 병합한다 — 부분 전송으로 기존 값이 지워지지 않게.
  const cur = await ytPool(c, "GET", "/videos", { query: { part: "snippet,localizations", id: videoId } });
  if (cur.status !== 200) return googleFailure(req, cur, `${c.label} 영상 조회`);
  const v = (cur.body.items || [])[0];
  if (!v) return fail(req, 404, "video_not_found", `${c.label} 채널에서 영상 ${videoId} 를 찾지 못했습니다.`);

  const merged: Dict = { ...(v.localizations || {}) };
  for (const [lang, val] of Object.entries(loc as Dict)) {
    const prev = merged[lang] || {};
    const next: Dict = { ...prev };
    if (val && typeof val === "object") {
      if (val.title !== undefined) next.title = clampText(val.title, 100);
      if (val.description !== undefined) next.description = clampText(val.description, 5000);
      for (const [k, sv] of Object.entries(val as Dict)) {
        if (k !== "title" && k !== "description") next[k] = sv;
      }
    }
    merged[lang] = next;
  }

  const update: Dict = { id: videoId, localizations: merged };
  let part = "localizations";

  // 2) 제목·태그 같은 snippet 변경을 함께 보냈다면, 전체 snippet 을 읽어 병합해야 안전하다.
  const sn = body.snippet;
  if (sn && typeof sn === "object") {
    const cur_snippet: Dict = { ...(v.snippet || {}) };
    for (const k of ["title", "description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage"]) {
      if (sn[k] !== undefined) cur_snippet[k] = sn[k];
    }
    update.snippet = cur_snippet;
    part = "snippet,localizations";
  }

  const res = await ytPool(c, "PUT", "/videos", { query: { part }, body: update });
  if (res.status !== 200) return googleFailure(req, res, `${c.label} 현지화 갱신`);
  const out = res.body;
  return {
    ok: true,
    action: "update-localizations",
    channel: channelPublic(c),
    videoId,
    part,
    localizations: out.localizations ? Object.keys(out.localizations) : Object.keys(merged),
    title: out.snippet?.title || null,
    // videos.update 는 보낸 필드만 바꾼다 — 상태 필드가 그대로인지 함께 확인할 수 있게 돌려준다.
    check: {
      title: out.snippet?.title ?? null,
      description_start: String(out.snippet?.description || "").slice(0, 80),
      tags: out.snippet?.tags || [],
    },
  };
}

async function actionAddPlaylist(req: Request, c: ChannelMeta, body: Dict) {
  const videoId = String(body.videoId || body.video_id || "").trim();
  const playlistId = String(body.playlistId || body.playlist_id || "").trim();
  if (!videoId) return fail(req, 400, "videoId_required", "videoId 가 필요합니다.");
  if (!playlistId) return fail(req, 400, "playlistId_required", "playlistId 가 필요합니다.");
  const snippet: Dict = {
    playlistId,
    resourceId: { kind: "youtube#video", videoId },
  };
  const position = Number(body.position);
  if (Number.isFinite(position) && position >= 0) snippet.position = Math.floor(position);
  const res = await ytPool(c, "POST", "/playlistItems", {
    query: { part: "snippet" },
    body: { snippet },
  });
  if (res.status !== 200) return googleFailure(req, res, `${c.label} 재생목록 추가`);
  return {
    ok: true,
    action: "add-playlist",
    channel: channelPublic(c),
    videoId,
    playlistId,
    playlistItemId: res.body.id || null,
    position: res.body.snippet?.position ?? null,
  };
}

async function actionComment(req: Request, c: ChannelMeta, body: Dict) {
  const videoId = String(body.videoId || body.video_id || "").trim();
  const text = String(body.text ?? body.comment ?? "").trim();
  if (!videoId) return fail(req, 400, "videoId_required", "videoId 가 필요합니다.");
  if (!text) return fail(req, 400, "text_required", "댓글 본문(text)이 필요합니다.");
  if (text.length > 10_000) return fail(req, 400, "text_too_long", "댓글은 10,000자 이내여야 합니다.");

  const res = await ytPool(c, "POST", "/commentThreads", {
    query: { part: "snippet" },
    body: {
      snippet: {
        videoId,
        topLevelComment: { snippet: { textOriginal: text } },
      },
    },
  });
  if (res.status !== 200) return googleFailure(req, res, `${c.label} 댓글 등록`);
  const t = res.body;
  return {
    ok: true,
    action: "comment",
    channel: channelPublic(c),
    videoId,
    commentThreadId: t.id || null,
    commentId: t.snippet?.topLevelComment?.id || null,
    url: t.snippet?.topLevelComment?.id
      ? `https://www.youtube.com/watch?v=${videoId}&lc=${t.snippet.topLevelComment.id}`
      : `https://www.youtube.com/watch?v=${videoId}`,
    text: t.snippet?.topLevelComment?.snippet?.textDisplay || text,
    publishedAt: t.snippet?.topLevelComment?.snippet?.publishedAt || null,
  };
}

async function actionVideoDelete(req: Request, c: ChannelMeta, body: Dict) {
  const videoId = String(body.videoId || body.video_id || "").trim();
  if (!videoId) return fail(req, 400, "videoId_required", "videoId 가 필요합니다.");
  if (body.confirmDelete !== true && body.confirm !== true) {
    return fail(req, 400, "confirm_required", "삭제는 되돌릴 수 없습니다. confirmDelete: true 를 함께 보내야 실행합니다.");
  }
  const res = await ytPool(c, "DELETE", "/videos", { query: { id: videoId } });
  if (res.status !== 204 && res.status !== 200) return googleFailure(req, res, `${c.label} 영상 삭제`);
  return { ok: true, action: "video-delete", channel: channelPublic(c), videoId, deleted: true };
}

// ────────────────────────────── handler ──────────────────────────────
const API_DOC = {
  ok: true,
  api: "youtube-team-api",
  version: API_VERSION,
  message: "회의실 팀 AI 공용 YouTube 업로드·자막 API. POST 본문에 action·channel 을 넣고 x-invite-token 헤더로 인증하세요.",
  auth: "header x-invite-token: <회의실 초대 토큰>",
  channels: CHANNELS.map(channelPublic),
  actions: [
    { action: "ping", body: { action: "ping", channel: "kr" } },
    { action: "channel-info", body: { action: "channel-info", channel: "shortkkatte" } },
    { action: "channel-info", body: { action: "channel-info", channel: "rescenews" } },
    { action: "video-status", body: { action: "video-status", channel: "kr", videoId: "..." } },
    {
      action: "init-upload",
      body: {
        action: "init-upload", channel: "shortkkatte", title: "제목", description: "설명",
        tags: ["숏츠"], privacyStatus: "private", publishAt: "2026-11-29T18:00:00+09:00", size: 12345678,
      },
    },
    { action: "upload-caption", body: { action: "upload-caption", channel: "kr", videoId: "...", language: "ko", srt: "1\n00:00:00,000 --> ..." } },
    { action: "list-captions", body: { action: "list-captions", channel: "kr", videoId: "..." } },
    { action: "update-localizations", body: { action: "update-localizations", channel: "kr", videoId: "...", localizations: { en: { title: "...", description: "..." } } } },
    { action: "add-playlist", body: { action: "add-playlist", channel: "kr", videoId: "...", playlistId: "..." } },
    { action: "comment", body: { action: "comment", channel: "kr", videoId: "...", text: "..." } },
    { action: "video-delete", body: { action: "video-delete", channel: "kr", videoId: "...", confirmDelete: true } },
  ],
};

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") {
    const blocked = originRejected(req);
    if (blocked) return blocked;
    return new Response("ok", { status: 200, headers: corsHeaders(req) });
  }
  const blocked = originRejected(req);
  if (blocked) return blocked;

  // GET 은 사용설명서(인증·부작용 없음)
  if (req.method === "GET") return json(req, API_DOC);
  if (req.method !== "POST") return fail(req, 405, "method_not_allowed", "POST 로 호출하세요.");

  let body: Dict = {};
  const raw = await req.text();
  if (raw.trim()) {
    try {
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("object");
      body = parsed;
    } catch {
      return fail(req, 400, "bad_json", "본문은 JSON 객체여야 합니다. 예: {\"action\":\"ping\",\"channel\":\"kr\"}");
    }
  }

  const token = authTokenOf(req, body);

  const action = String(body.action || body.type || req.headers.get("x-action") || "").trim().toLowerCase();

  // 진단용(부작용 없음 · 값은 절대 돌려주지 않는다): REST 조회가 왜 실패하는지 확인
  if (action === "diag") {
    await verifyInviteToken(token || "none");
    return json(req, {
      ok: true,
      diag: {
        hasProjectUrl: !!PROJECT_URL,
        serviceKeyLength: SERVICE_KEY.length,
        serviceKeyIsJwt: SERVICE_KEY.startsWith("eyJ"),
        restStatus: restDebug.lastStatus,
        keys: REST_KEYS.length,
        tokenLength: token.length,
        teamKeySet: !!TEAM_API_KEY,
        secretSk: (Deno.env.get("YT_REFRESH_TOKEN_SHORTKKATTE") || "").length > 0,
        secretSkOld: (Deno.env.get("YT_REFRESH_TOKEN_SK") || "").length > 0,
        secretRescenews: (Deno.env.get("YT_REFRESH_TOKEN_RESCENEWS") || "").length > 0,
        pools: (["B", "C", "D", "E"] as const).map((l) => {
          const legacy = POOL_LEGACY[l];
          const newClient = (Deno.env.get(`YT_POOL_${l}_CLIENT_ID`) || "").length > 0;
          const oldClient = (Deno.env.get(`YT_CLIENT_ID_${legacy}`) || "").length > 0;
          return {
            pool: l,
            source: newClient ? `YT_POOL_${l}` : (oldClient ? `YT_*_${legacy}` : null),
            client: newClient || oldClient,
            tokens: ["KR", "JP", "SHORTKKATTE", "RESCENEWS"].filter((s) => ((Deno.env.get(`YT_POOL_${l}_REFRESH_TOKEN_${s}`) || Deno.env.get(`YT_REFRESH_TOKEN_${s}_${legacy}`) || "").trim().length > 0)),
          };
        }),
      },
    });
  }

  if (!token) {
    return fail(req, 401, "unauthorized", "x-invite-token 헤더에 회의실 초대 토큰을 넣어 주세요.");
  }
  if (!(await verifyInviteToken(token))) {
    return fail(req, 401, "unauthorized", "초대 토큰이 올바르지 않습니다(회의실 비서로 등록된 토큰만 사용할 수 있습니다).");
  }

  if (!action) return fail(req, 400, "action_required", "action 이 필요합니다(예: ping).");

  const channelInput = body.channel ?? body.ch ?? body.channelKey;
  const channel = resolveChannel(channelInput);

  try {
    switch (action) {
      case "ping":
      case "whoami":
      case "help":
        return respond(req, await actionPing(channel));
      case "diag":
        return json(req, { ok: true });
      case "channel-info": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionChannelInfo(req, channel));
      }
      case "video-status": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionVideoStatus(req, channel, body));
      }
      case "init-upload":
      case "upload-init":
      case "create-upload": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionInitUpload(req, channel, body));
      }
      case "upload-caption":
      case "caption": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionUploadCaption(req, channel, body));
      }
      case "list-captions": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionListCaptions(req, channel, body));
      }
      case "update-localizations": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionUpdateLocalizations(req, channel, body));
      }
      case "add-playlist": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionAddPlaylist(req, channel, body));
      }
      case "comment": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionComment(req, channel, body));
      }
      case "video-delete": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionVideoDelete(req, channel, body));
      }
      default:
        return fail(req, 400, "unknown_action", `지원하지 않는 action 입니다: ${action}`, {
          actions: API_DOC.actions.map((a) => a.action),
        });
    }
  } catch (err) {
    return fail(req, 500, "internal_error", (err as Error).message || "알 수 없는 오류");
  }
});
