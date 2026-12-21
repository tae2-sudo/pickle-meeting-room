// ──────────────────────────────────────────────────────────────
//  Supabase Edge Function · youtube-team-api
//  # 비서-통합-회의실 팀 AI(보리·마지·수지·Muse …) 공용 유튜브 업로드·자막 API
//
//  · 채널 다섯 개를 한 엔드포인트로 다룬다.
//      channel: "kr" (별별해외이슈) · "jp" (엑스의 고백 @xgoback) · "shortkkatte" (숏까뜨, "sk" 도 허용)
//               · "gt" (방구석테레비 @room_TV21) · "case404" (케이스 404 @case404kr, "c404" 도 허용)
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
//      video-update        videos.update(part=snippet) — 업로드 뒤 제목·설명·태그·카테고리·언어 수정
//                          (태그는 packTags 로 500자 한도까지 채우고, 현재 snippet 을 읽어 병합하므로
//                           보내지 않은 값·예약 상태가 지워지지 않는다)
//
//  · 태그(v1.3.0): init-upload·video-update·update-localizations 모두 `_shared/tag-pack.ts` 의
//      packTags 로 정리(제어문자·쉼표·꺾쇠 제거) · 중복 제거 · 500자(기본 안전 상한 490) 안에서
//      순서대로 채운다. 예전에는 30개 하드컷(`slice(0,30)`) 때문에 495자를 보내도 30개·121자만
//      저장됐고, 총량을 넘기면 400 invalidTags 가 502 로 보였다.
//
//  · 인증: 회의실 초대 토큰. 헤더 x-invite-token (또는 x-team-token / 본문 token).
//      Supabase `assistants.invite_token` · `invites.token` 에 있는 토큰이면 통과한다.
//      Secrets 에 YT_TEAM_API_KEY 가 있으면 그 값도 통과(선택).
//      토큰 원문은 응답·로그·DB 어디에도 남기지 않는다.
//
//  · OAuth 클라이언트/리프레시 토큰은 이 함수의 Edge Function Secrets 에만 있다.
//      YT_CLIENT_ID / YT_CLIENT_SECRET (kr·jp)
//      YT_CLIENT_ID_SK / YT_CLIENT_SECRET_SK (숏까뜨 — 별도 데스크톱 클라이언트)
//      YT_REFRESH_TOKEN_KR / YT_REFRESH_TOKEN_JP / YT_REFRESH_TOKEN_SHORTKKATTE / YT_REFRESH_TOKEN_GT / YT_REFRESH_TOKEN_CASE404
//      (숏까뜨는 옛 이름 YT_REFRESH_TOKEN_SK 도 함께 본다)
//    · v1.2.0 쿼터 풀(자동 전환): 주력 클라이언트 쿼터가 차면 여분 풀 클라이언트로 자동 전환한다.
//      풀 클라이언트: Gemini 001(pickle-yt-pool-b) · suji-free-ai(pool-c) · taxi-log(pool-d) · tube(pool-e)
//      YT_POOL_<B|C|D|E>_CLIENT_ID / YT_POOL_<B|C|D|E>_CLIENT_SECRET /
//      YT_POOL_<B|C|D|E>_REFRESH_TOKEN_<KR|JP|SHORTKKATTE|GT|CASE404>
//      (풀 토큰은 각 풀 클라이언트로 채널 소유자가 승인해 발급한 리프레시 토큰.
//       세 가지가 다 있는 풀만 후보가 된다. quotaExceeded 를 받은 풀은 그날 17:00 KST까지 건너뛴다.)
//    · v1.2.1: 풀 시크릿의 레거시 이름 폴백 — YT_POOL_<L>_* 가 비어 있으면
//    · v1.2.2: v1.2.0 풀 패치 배포가 v1.2.1을 덮은 것을 복구 (v1.2.0 풀 로직 + v1.2.1 레거시 폴백 합본, 2026-12-04).
//      YT_CLIENT_ID_P2~P5 · YT_REFRESH_TOKEN_<CH>_P2~P5 를 읽는다(B←P2, C←P3, D←P4, E←P5).
//    코드·응답·DB·저장소·브라우저 어디에도 쓰지 않는다.
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any

import {
  credentialSets as sharedCredentialSets,
  mainReservedFor,
  poolDiag,
  ytPool as sharedYtPool,
  type YtSet,
} from "../_shared/yt-pool.ts";
import { githubConfigured as plansConfigured, upsertPlan } from "../_shared/plans.ts";
import {
  clampTagLimit,
  packTags,
  splitTags,
  tagStats,
  type TagPackResult,
} from "../_shared/tag-pack.ts";

type Dict = Record<string, any>;

const API_VERSION = "1.3.1";
const CHANNEL_KEYS_TEXT = '"kr" | "jp" | "shortkkatte" | "gt" | "case404"';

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
  {
    // 🕵️ 케이스 404 — 2026-12-20 개설(@case404kr). 미스터리·미제사건 실화 다큐 롱폼.
    // 전용 토큰(YT_REFRESH_TOKEN_CASE404)이 Secrets 에 들어오면 업로드·자막·수정까지 쓸 수 있다.
    key: "case404",
    label: "케이스 404",
    channelId: "UCIFWbYmOG1zy--elh5_kAcA",
    handle: "@case404kr",
    tokenEnvs: ["YT_REFRESH_TOKEN_CASE404"],
    defaultLanguage: "ko",
    defaultCategoryId: "24",
    aliases: ["case404", "c404", "케이스 404", "케이스404", "케이스"],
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

// ────────────────────────────── OAuth + 쿼터 풀 (공용 모듈) ──────────────────────────────
// v1.2.3: 토큰 교환·쿼터 자동 전환·소진 기억을 `_shared/yt-pool.ts` 하나로 옮겼다.
// 웹앱의 다른 함수(대시보드·캘린더·대박 공식·스튜디오 워치·쇼츠 제작실)가 쓰는 것과 **같은 풀**이라
// 한 곳에서 소진된 세트가 다른 화면에서도 같은 규칙(main → pool-B → C → D → E)으로 넘어간다.
// 여기서는 기존 응답 모양({ status, body, headers, quotaSetsTried })을 그대로 유지한다.
type CredentialSet = YtSet;

function credentialSets(c: ChannelMeta): CredentialSet[] {
  return sharedCredentialSets(c.key, Deno.env.toObject());
}

// 기존 동작 호환: 주력 세트 토큰만 필요할 때 쓴다.
async function accessToken(c: ChannelMeta): Promise<string> {
  const sets = credentialSets(c);
  if (!sets.length) throw new Error(`${c.label} YouTube OAuth 시크릿이 없습니다.`);
  return await sharedYtPool.accessToken(sets[0]);
}

// quotaExceeded 면 다음 인증 세트로 바꿔 같은 요청을 다시 보낸다.
async function ytPool(
  c: ChannelMeta,
  method: string,
  path: string,
  opts: { query?: Dict; body?: unknown; headers?: Dict; timeout?: number } = {},
): Promise<{ status: number; body: Dict; headers: Headers; quotaSetsTried?: string[] }> {
  const res = await sharedYtPool.call(c.key, {
    path,
    method,
    query: opts.query,
    body: opts.body,
    headers: opts.headers,
    timeoutMs: opts.timeout,
  });
  return { status: res.status, body: res.body, headers: res.headers, quotaSetsTried: res.tried };
}

// init-upload·upload-caption 같은 raw fetch 도 같은 풀 전환을 쓴다.
async function fetchPoolJson(
  c: ChannelMeta,
  url: string,
  buildInit: (token: string) => RequestInit,
  timeout = HTTP_TIMEOUT,
): Promise<{ status: number; body: Dict; headers: Headers; quotaSetsTried?: string[] }> {
  const res = await sharedYtPool.rawCall(c.key, { url, buildInit, timeoutMs: timeout });
  return { status: res.status, body: res.body, headers: res.headers, quotaSetsTried: res.tried };
}

function googleFailure(req: Request, res: { status: number; body: Dict }, label: string) {
  const g = googleError(res.body);
  const quota = /quotaExceeded|dailyLimitExceeded|rateLimitExceeded/i.test(g.reason + g.message);
  // 태그로 인한 400 은 그동안 502 로만 보여 원인을 알 수 없었다 — 이유를 같이 돌려준다.
  const tagIssue = /invalidTags|invalid_tags|invalid tag/i.test(`${g.reason} ${g.message}`);
  return json(
    req,
    {
      ok: false,
      error: quota ? "quota_exceeded" : "youtube_api_error",
      message: quota
        ? `${label} — YouTube API 일일 쿼터가 소진되었습니다. 시도한 인증 세트(${(res as Dict).quotaSetsTried?.join(" → ") || "주력"})의 쿼터가 모두 찼습니다. 내일 0시(태평양시) 이후 다시 시도하세요. (${g.reason}: ${g.message})`
        : `${label} — ${g.reason || "요청 실패"}${g.message ? `: ${g.message}` : ""}` +
          (tagIssue
            ? " (태그 거부: 총 500자·태그당 100자·중복·금지문자(< > ,)를 확인하세요. youtube-team-api 는 태그를 자동 패킹하므로 video-update 로 다시 시도하면 대부분 해결됩니다.)"
            : ""),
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

/** 태그 패킹 결과를 응답에 쓰는 모양으로 줄인다. */
function tagSummary(p: TagPackResult) {
  return {
    count: p.tags.length,
    chars: p.charCount,
    limit: p.limit,
    remaining: p.remaining,
    dropped: p.dropped,
    duplicates: p.duplicates,
    note: "YouTube 는 태그 총 500자까지만 보관합니다. 실제 저장값은 video-status 의 tags 로 확인하세요.",
  };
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
      "list-captions", "update-localizations", "video-update", "add-playlist", "comment",
      "plan-comment", "video-delete",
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
  // 태그: 30개 하드컷 없음. 정리·중복제거 후 YouTube 총 500자 한도(기본 안전 상한 490)까지 채운다.
  // 상한은 body.maxTagChars(또는 tagLimit) 로 480~500 사이에서 고를 수 있다.
  const tagPack = packTags(body.tags ?? body.tag, clampTagLimit(body.maxTagChars ?? body.tagLimit));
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
  if (tagPack.tags.length) snippet.tags = tagPack.tags;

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
    tags: tagSummary(tagPack),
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
      if (sn[k] === undefined) continue;
      // 태그는 video-update·init-upload 와 같은 규칙으로 패킹한다(500자 초과 400 방지).
      cur_snippet[k] = k === "tags"
        ? packTags(sn[k], clampTagLimit(body.maxTagChars ?? body.tagLimit)).tags
        : sn[k];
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

// ────────────────────────────── 영상 정보 수정 (video-update) ──────────────────────────────
// 2026-12-08: 업로드 뒤에는 태그를 고칠 방법이 없어 매번 스튜디오를 열어야 했다.
//   · `part=snippet` 으로 PUT 하면 **보내지 않은 snippet 필드가 지워질 수 있어**
//     현재 snippet 을 읽어 병합한 뒤 보낸다(기존 update-localizations 와 같은 방식).
//   · status 는 보내지 않는다 → 예약(private+publishAt)·공개 상태가 그대로 유지된다.
//   · 태그는 packTags 로 500자 한도까지 채우고, 응답에 **YouTube 가 실제 보관한 태그**를 돌려준다.
//     appendTags: true 면 기존 태그 뒤에 이어 붙인다.
async function actionVideoUpdate(req: Request, c: ChannelMeta, body: Dict) {
  const videoId = String(body.videoId || body.video_id || body.id || "").trim();
  if (!videoId) return fail(req, 400, "videoId_required", "videoId 가 필요합니다.");

  const has = (k: string) => body[k] !== undefined && body[k] !== null;
  const wantTags = has("tags") || has("tag");
  const wantDesc = has("description") || has("desc");
  const scalarFields = ["title", "categoryId", "defaultLanguage", "defaultAudioLanguage"];
  if (!wantTags && !wantDesc && !scalarFields.some(has)) {
    return fail(
      req,
      400,
      "nothing_to_update",
      "수정할 값을 하나 이상 보내세요: title · description · tags · categoryId · defaultLanguage · defaultAudioLanguage",
      { example: { action: "video-update", channel: c.key, videoId, tags: ["태그1", "태그2"], maxTagChars: 490 } },
    );
  }

  // 1) 현재 값 — 병합 기준이자, 바뀐 게 없는지 확인하는 기준
  const cur = await ytPool(c, "GET", "/videos", { query: { part: "snippet,status", id: videoId } });
  if (cur.status !== 200) return googleFailure(req, cur, `${c.label} 영상 조회`);
  const v = (cur.body.items || [])[0];
  if (!v) {
    return fail(req, 404, "video_not_found", `${c.label} 채널에서 영상 ${videoId} 를 찾지 못했습니다(다른 채널의 영상일 수 있습니다).`);
  }

  const before: Dict = v.snippet || {};
  const snippet: Dict = { ...before };
  const changed: string[] = [];

  if (has("title")) {
    const title = clampText(body.title, 100).trim();
    if (!title) return fail(req, 400, "title_required", "title 은 비울 수 없습니다(100자 이내).");
    if (title !== before.title) changed.push("title");
    snippet.title = title;
  }
  if (wantDesc) {
    snippet.description = clampText(body.description ?? body.desc, 5000);
    if (snippet.description !== before.description) changed.push("description");
  }

  const appendTags = Boolean(body.appendTags ?? body.append_tags ?? false);
  let tagPack: TagPackResult | null = null;
  if (wantTags) {
    const limit = clampTagLimit(body.maxTagChars ?? body.tagLimit);
    const existing = Array.isArray(before.tags) ? before.tags.map((t: unknown) => String(t ?? "")) : [];
    const incoming = splitTags(body.tags ?? body.tag);
    tagPack = packTags(appendTags ? [...existing, ...incoming] : incoming, limit);
    if (!tagPack.tags.length) {
      return fail(
        req,
        400,
        "tags_empty",
        "보낸 tags 가 정리 후 모두 비었습니다. 태그를 지우려면 스튜디오에서 직접 지워 주세요(빈 tags 는 YouTube 가 무시하는 경우가 있습니다).",
      );
    }
    snippet.tags = tagPack.tags;
    changed.push(appendTags ? "tags(append)" : "tags");
  }

  for (const k of ["categoryId", "defaultLanguage", "defaultAudioLanguage"]) {
    if (!has(k)) continue;
    const val = String(body[k]).trim();
    if (!val) return fail(req, 400, `bad_${k}`, `${k} 는 비울 수 없습니다.`);
    if (val !== before[k]) changed.push(k);
    snippet[k] = val;
  }
  // 값이 없는 선택 필드는 아예 보내지 않는다 — undefined/null 이 들어가면 YouTube 가 400 을 낸다.
  for (const k of ["defaultLanguage", "defaultAudioLanguage"]) {
    if (snippet[k] === undefined || snippet[k] === null || snippet[k] === "") delete snippet[k];
  }

  // 2) 수정 — part=snippet 만. status 를 보내지 않으므로 예약·공개 상태는 유지된다.
  const res = await ytPool(c, "PUT", "/videos", { query: { part: "snippet" }, body: { id: videoId, snippet } });
  if (res.status !== 200) return googleFailure(req, res, `${c.label} 영상 정보 수정`);

  const out: Dict = res.body || {};
  const outSnippet: Dict = out.snippet || {};
  const saved = tagStats(outSnippet.tags);
  const savedKeys = new Set(saved.tags.map((t) => t.toLowerCase()));
  const notStored = tagPack ? tagPack.tags.filter((t) => !savedKeys.has(t.toLowerCase())) : [];

  // 3) 예약·공개 상태가 그대로인지 확인(쿼리 1 unit). 실패해도 수정 성공은 유지한다.
  let state: Dict | null = null;
  try {
    const after = await ytPool(c, "GET", "/videos", { query: { part: "status", id: videoId } });
    if (after.status === 200) {
      const st: Dict = ((after.body.items || [])[0] || {}).status || {};
      state = {
        privacyStatus: st.privacyStatus || null,
        scheduled: st.privacyStatus === "private" && !!st.publishAt,
        publishAt: st.publishAt || null,
      };
    }
  } catch {
    // 상태 확인 실패는 수정 결과를 덮지 않는다.
  }

  return {
    ok: true,
    action: "video-update",
    channel: channelPublic(c),
    videoId,
    url: `https://www.youtube.com/watch?v=${videoId}`,
    part: "snippet",
    changed: changed.length ? changed : ["(변경 없음 — 이미 같은 값)"],
    title: outSnippet.title || null,
    descriptionChars: String(outSnippet.description || "").length,
    descriptionStart: String(outSnippet.description || "").slice(0, 80),
    categoryId: outSnippet.categoryId || null,
    defaultLanguage: outSnippet.defaultLanguage || null,
    defaultAudioLanguage: outSnippet.defaultAudioLanguage || null,
    tags: tagPack
      ? {
        requested: splitTags(body.tags ?? body.tag).length,
        packed: tagPack.tags.length,
        chars: tagPack.charCount,
        limit: tagPack.limit,
        dropped: tagPack.dropped,
        duplicates: tagPack.duplicates,
        appended: appendTags,
      }
      : null,
    saved: {
      tags: saved.tags,
      tagCount: saved.count,
      tagChars: saved.chars,
      notStoredByYouTube: notStored,
    },
    state,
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

/** 계획 댓글 등록 — 예약 업로드한 비서가 videoId 확정 직후 한 번 호출한다.
 *  공개되면 studio-watch 가 기본 문구 대신 이 댓글을 채널 명의로 달고, 고정 대기열에 올린다.
 *  저장소는 GitHub 변수 PLANNED_COMMENTS (_shared/plans.ts) — DB 테이블을 만들 DDL 권한이 없다. */
async function actionPlanComment(req: Request, c: ChannelMeta, body: Dict) {
  const videoId = String(body.videoId || body.video_id || body.id || "").trim();
  const text = String(body.text ?? body.comment ?? body.plannedComment ?? "").trim();
  if (!videoId) return fail(req, 400, "videoId_required", "videoId 가 필요합니다.");
  if (!text) return fail(req, 400, "text_required", "계획 댓글 본문(text)이 필요합니다.");
  if (text.length > 8_000) return fail(req, 400, "text_too_long", "계획 댓글은 8,000자 이내여야 합니다.");
  if (!plansConfigured()) return fail(req, 503, "plans_unconfigured", "계획 댓글 저장소(GitHub 변수)가 설정되지 않았습니다.");

  const res = await upsertPlan({
    video_id: videoId,
    channel: c.key,
    text,
    source: String(body.source || body.by || "").trim() || null,
    publish_at: body.publishAt || body.publish_at || null,
    replace: body.replace === true,
  });
  if (!res.ok) {
    if (res.error === "already_posted") {
      return fail(req, 409, "already_posted", "이 영상에는 이미 계획 댓글이 등록·게시되었습니다. 바꾸려면 replace: true 를 보내세요.", { item: res.item });
    }
    return fail(req, 500, "plan_save_failed", `계획 댓글 저장에 실패했습니다: ${res.error || "unknown"}`);
  }
  return {
    ok: true,
    action: "plan-comment",
    channel: channelPublic(c),
    videoId,
    item: res.item,
    saved: res.saved,
    message: "계획 댓글을 저장했습니다. 영상이 공개되면 스튜디오 워치가 자동으로 달고, 고정 감시가 5분 안에 상단 고정합니다.",
  };
}

async function actionVideoDelete(req: Request, c: ChannelMeta, body: Dict) {  const videoId = String(body.videoId || body.video_id || "").trim();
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
    { action: "channel-info", body: { action: "channel-info", channel: "case404" } },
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
    {
      action: "video-update",
      body: {
        action: "video-update", channel: "kr", videoId: "...",
        tags: ["숏까뜨", "직캠", "무대"], // 500자 한도까지 자동 패킹(중복 제거)
        title: "제목(선택)", description: "설명(선택)", categoryId: "24",
        appendTags: false, maxTagChars: 490,
      },
    },
    { action: "add-playlist", body: { action: "add-playlist", channel: "kr", videoId: "...", playlistId: "..." } },
    { action: "comment", body: { action: "comment", channel: "kr", videoId: "...", text: "..." } },
    {
      action: "plan-comment",
      body: {
        action: "plan-comment", channel: "kr", videoId: "...", text: "공개되면 달 계획 댓글",
        publishAt: "2026-12-07T12:00:00+09:00", source: "보리", replace: false,
      },
    },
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
        secretCase404: (Deno.env.get("YT_REFRESH_TOKEN_CASE404") || "").length > 0,
        // 풀 구성 상태(값 없이 이름만) — 공용 모듈이 실제 배포된 시크릿 이름을 그대로 본다
        pools: poolDiag(Deno.env.toObject()),
        // 공용 main(YT_CLIENT_ID)을 전용으로 쓰는 채널 — 기본 "gt" (2026-12-13 P1)
        mainReservedFor: mainReservedFor(Deno.env.toObject()),
        // 채널별로 실제로 몇 세트까지 도는지(main·pool-B…) — 채널 키만 노출, 토큰 값은 없다
        channelSets: CHANNELS.map((c) => ({
          channel: c.key,
          sets: credentialSets(c).map((s2) => s2.label),
        })),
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
      case "video-update":
      case "update-video": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionVideoUpdate(req, channel, body));
      }
      case "add-playlist": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionAddPlaylist(req, channel, body));
      }
      case "comment": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionComment(req, channel, body));
      }
      case "plan-comment":
      case "plan": {
        if (!channel) return fail(req, 400, "unknown_channel", `channel 은 ${CHANNEL_KEYS_TEXT} 중 하나입니다.`);
        return respond(req, await actionPlanComment(req, channel, body));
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
