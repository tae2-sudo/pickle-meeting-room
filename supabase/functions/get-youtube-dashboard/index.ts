// ──────────────────────────────────────────────────────────────
//  Supabase Edge Function · get-youtube-dashboard
//  # 📺 유튜브-대시보드 채널방이 호출하는 함수.
//
//  · 별별해외이슈(kr) · 엑스의 고백(jp · 구 ショッと見て) · 숏까뜨(sk) · 리센뉴스(rs) · 방구석테레비(gt) 채널의 YouTube Data API v3 /
//    YouTube Analytics API v2 통계를 한 번에 모아 JSON 으로 돌려준다.
//  · OAuth 클라이언트 ID/Secret 과 세 채널의 리프레시 토큰은 이 함수의
//    Edge Function Secrets (YT_CLIENT_ID / YT_CLIENT_SECRET /
//    YT_REFRESH_TOKEN_KR / YT_REFRESH_TOKEN_JP / YT_REFRESH_TOKEN_SK) 에만 있다.
//  · v1.2.0 쿼터 풀: 주력 프로젝트 쿼터가 차면 여분 풀 클라이언트로 자동 전환한다.
//    풀 Secrets: YT_POOL_<B|C|D|E>_CLIENT_ID / _CLIENT_SECRET /
//    YT_POOL_<B|C|D|E>_REFRESH_TOKEN_<KR|JP|SK|RESCENEWS|GT>
//    (풀 토큰은 각 풀 클라이언트로 채널 소유자가 승인해 발급한 리프레시 토큰)
//    코드·응답·DB·저장소·브라우저 어디에도 쓰지 않는다(피클 토큰도 쓰지 않음).
//  · 전용 토큰이 아직 없는 채널은 다른 채널의 토큰으로 '공개 데이터'(채널 정보·영상·댓글)만 읽는다.
//    7일 분석(Analytics)은 채널 주인 토큰이 있어야 해서 그동안은 '—'로 둔다.
//  · 60초 캐시: 60초 안의 재요청은 유튜브를 다시 부르지 않고 직전 결과를 돌려준다.
//    ?refresh=1 은 캐시를 건너뛴다(단 5초 안의 연타는 캐시 — 버튼 연타·여러 탭 보호).
//  · Analytics(7일 조회수)가 실패해도 Data API 결과만으로 정상 응답한다.
//  · 보안: 허용한 Origin(https://tae2-sudo.github.io · 로컬 개발)에만 CORS 를 열고,
//    Secrets 에 APP_ACCESS_KEY 가 있으면 x-app-key 헤더가 맞아야 응답한다(아래 '보안' 절).
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any

type Dict = Record<string, any>;

// ────────────────────────────── 보안: CORS · 앱 접근 키 ──────────────────────────────
// 이 함수는 Secrets 의 OAuth 토큰으로 두 채널의 유튜브 통계를 대신 읽는다.
// 아무 사이트나 브라우저에서 부를 수 없도록 (1) 허용한 Origin 에만 CORS 를 열고
// (2) Secrets 에 APP_ACCESS_KEY 가 있을 때는 x-app-key 헤더가 맞아야 응답한다.
// · APP_ACCESS_KEY 미설정 → 키 검증 생략(기존 동작 그대로 · 배포 중 장애 방지)
// · APP_ALLOWED_ORIGINS(선택) → 쉼표로 구분해 허용 Origin 을 더 넣을 수 있다
//   (예: 'https://example.com,https://foo.github.io')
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
    // Origin·앱 키에 따라 응답이 달라지므로 중간 캐시가 섞이지 않게 한다
    Vary: "Origin, x-app-key",
  };
  const origin = req.headers.get("origin") || "";
  if (isAllowedOrigin(origin)) headers["Access-Control-Allow-Origin"] = origin;
  return headers;
}

function appKeyMatches(got: string): boolean {
  if (!APP_ACCESS_KEY) return true; // 미설정 = 기존 동작 유지
  if (got.length !== APP_ACCESS_KEY.length) return false;
  let diff = 0; // 길이를 먼저 맞춘 뒤 시간 차이를 줄이는 비교
  for (let i = 0; i < got.length; i++) diff |= got.charCodeAt(i) ^ APP_ACCESS_KEY.charCodeAt(i);
  return diff === 0;
}

// 허용하지 않은 Origin 이면 403 (본문 없음 · CORS 헤더도 주지 않는다)
function originRejected(req: Request): Response | null {
  const origin = req.headers.get("origin") || "";
  if (!origin || isAllowedOrigin(origin)) return null;
  return new Response(null, { status: 403, headers: corsHeaders(req) });
}

// Origin 검사 → 앱 키 검사. 통과하면 null.
function rejectUnauthorized(req: Request): Response | null {
  const blocked = originRejected(req);
  if (blocked) return blocked;
  if (!appKeyMatches((req.headers.get("x-app-key") || "").trim())) {
    return new Response(
      JSON.stringify({ ok: false, error: "unauthorized", message: "x-app-key 헤더가 필요합니다." }),
      { status: 401, headers: { ...corsHeaders(req), "Content-Type": "application/json; charset=utf-8" } },
    );
  }
  return null;
}

const DATA_API = "https://www.googleapis.com/youtube/v3";
const ANALYTICS_API = "https://youtubeanalytics.googleapis.com/v2";
const TOKEN_URL = "https://oauth2.googleapis.com/token";

// ────────────────────────────── ✍️ 댓글 답글 등록 (POST action:'reply') ──────────────────────────────
// 대시보드의 '✅ 답글 달기' 버튼만 이 가지를 부른다 — 채널 주인 계정 명의의 공개 답글이므로
// 사용자가 버튼을 누를 때만 실행된다.
// · 그 채널의 전용 토큰으로만 단다. 공개 데이터를 빌려 읽는 토큰(다른 채널 계정)으로 달면
//   엉뚱한 채널 명의로 답글이 나가므로, 토큰 주인이 이 채널인지 channels?mine=true 로 확인한다.
// · YouTube Data API comments.insert (parentId = 답글을 달 원 댓글 ID)
const REPLY_MAX_CHARS = 10_000;

async function handleReply(req: Request, body: Dict): Promise<Response> {
  const raw = String(body.channel ?? body.ch ?? "kr").trim().toLowerCase();
  const meta = CHANNELS.find((c) => c.key === raw || c.channelId === raw) || null;
  if (!meta) {
    return json(req, { ok: false, error: "unknown_channel", message: "channel 은 kr | jp | sk | rs | gt 중 하나입니다." }, 400);
  }
  const commentId = String(body.commentId ?? body.comment_id ?? "").trim();
  const text = String(body.text ?? body.reply ?? "").trim();
  const videoId = String(body.videoId ?? body.video_id ?? "").trim();
  if (!commentId) return json(req, { ok: false, error: "commentId_required", message: "commentId 가 필요합니다." }, 400);
  if (!text) return json(req, { ok: false, error: "text_required", message: "답글 본문(text)이 필요합니다." }, 400);
  if (text.length > REPLY_MAX_CHARS) {
    return json(req, { ok: false, error: "text_too_long", message: `답글은 ${REPLY_MAX_CHARS}자 이내여야 합니다.` }, 400);
  }

  const sets = poolSetsFor(meta);
  if (!sets.length) {
    return json(req, {
      ok: false,
      error: "channel_token_missing",
      message: `${meta.label} 채널의 전용 토큰(${meta.env})이 없어 이 채널 명의로는 답글을 달 수 없습니다.`,
    }, 409);
  }

  // 쿼터가 찬 세트는 다음 풀로 넘어간다 (업로드 API 와 같은 풀 구조)
  let lastQuota: { status: number; reason: string } | null = null;
  for (const set of sets) {
    const key = `${meta.key}:${set.label}`;
    if ((poolExhaustedUntil.get(key) || 0) > Date.now()) continue;
    try {
      const token = await accessToken(set.refreshToken, meta.key + `:reply-${set.label}`, set.clientEnv);
      // 토큰 주인이 이 채널인지 확인 — 아니면 답글이 다른 채널 명의로 나간다
      const who = await apiGet(token, `${DATA_API}/channels`, { part: "id", mine: "true" });
      const ownerId = who.items?.[0]?.id || "";
      if (ownerId !== meta.channelId) {
        return json(req, {
          ok: false,
          error: "channel_token_mismatch",
          message: `${meta.label} 채널 계정이 아닌 토큰이라 답글을 달지 않았습니다(다른 채널 명의로 나갈 수 있음).`,
        }, 409);
      }

      const res = await fetchJson(`${DATA_API}/comments?part=snippet`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json; charset=UTF-8" },
        body: JSON.stringify({ snippet: { parentId: commentId, textOriginal: text } }),
      });
      if (res.status !== 200) {
        const reason = googleError(res.body);
        if (QUOTA_RE.test(reason)) {
          poolExhaustedUntil.set(key, nextQuotaResetMs());
          lastQuota = { status: res.status, reason };
          continue;
        }
        const perm = /forbidden|insufficient|commentsDisabled|accessNotConfigured/i.test(reason) || res.status === 403;
        return json(req, {
          ok: false,
          error: perm ? "reply_forbidden" : "youtube_api_error",
          message: perm
            ? `${meta.label} 답글 — 이 채널 토큰에 댓글 쓰기 권한(youtube.force-ssl)이 없거나 답글이 막혀 있습니다. (${reason || res.status})`
            : `${meta.label} 답글 — ${reason || "요청 실패"}`,
          httpStatus: res.status,
        }, 502);
      }

      const replyId = res.body.id || null;
      cache = null;   // 다음 새로고침이 미응답 목록을 새로 계산하게
      return json(req, {
        ok: true,
        action: "reply",
        channel: { key: meta.key, label: meta.label, channelId: meta.channelId },
        commentId,
        replyId,
        videoId: videoId || null,
        url: replyId
          ? `https://www.youtube.com/${videoId ? `watch?v=${videoId}&` : ""}lc=${replyId}`
          : null,
        text: res.body.snippet?.textDisplay || text,
        publishedAt: res.body.snippet?.publishedAt || null,
      }, 200);
    } catch (err) {
      const msg = (err as Error).message || "";
      if (QUOTA_RE.test(msg) || /invalid_grant|unauthorized_client|액세스 토큰 발급 실패/i.test(msg)) {
        poolExhaustedUntil.set(key, nextQuotaResetMs());
        lastQuota = { status: 403, reason: msg };
        continue;
      }
      return json(req, { ok: false, error: "internal_error", message: msg || "알 수 없는 오류" }, 500);
    }
  }
  if (lastQuota) {
    return json(req, {
      ok: false,
      error: "quota_exceeded",
      message: `${meta.label} 답글 — YouTube API 일일 쿼터가 소진되었습니다. 모든 인증 세트의 쿼터가 찼습니다. 내일 0시(태평양시) 이후 다시 시도하세요.`,
      httpStatus: lastQuota.status,
    }, 502);
  }
  return json(req, { ok: false, error: "internal_error", message: "답글을 달 수 있는 인증 세트가 없습니다." }, 500);
}

const CACHE_TTL_MS = 60_000;
const FORCE_MIN_MS = 5_000;
const HTTP_TIMEOUT = 20_000;
const VIDEO_LIMIT = 20;          // 최근 영상 몇 건까지 (15~20)
const COMMENT_LIMIT = 25;        // 최근 댓글 스레드 몇 건까지
const REPLY_RECHECK_MAX = 8;     // 답글 전체를 다시 확인할 스레드 상한(Data API 절약)
const HOT_CAP = 2;               // 채널당 🔥 급상승 최대 개수
const KST_MS = 9 * 3600 * 1000;

const CHANNELS: Dict[] = [
  {
    key: "kr",
    label: "별별해외이슈",
    flag: "🇰🇷",
    channelId: "UCA0fpRtikPT2CsjmiRgJwOQ",
    env: "YT_REFRESH_TOKEN_KR",
  },
  {
    // 2026-12-05 채널명 변경: ショッと見て → 엑스의 고백(@xgoback). 채널 ID·토큰은 그대로.
    // 2026-12-06부터 40대 퇴직·자영업·현실 고백 한국어 채널(일본어 아님).
    key: "jp",
    label: "엑스의 고백",
    flag: "🗣",
    channelId: "UCQTPE4JD2ER8pSS034VWO-Q",
    env: "YT_REFRESH_TOKEN_JP",
    url: "https://www.youtube.com/@xgoback",
  },
  {
    // 한국 연예·핫이슈 쇼츠 채널 — 전용 토큰(YT_REFRESH_TOKEN_SK)이 생기면 분석까지 채워진다
    key: "sk",
    label: "숏까뜨",
    flag: "🎬",
    channelId: "UCfxVHXwRxYGGInnytvCb2FA",
    env: "YT_REFRESH_TOKEN_SK",
    // 숏까뜨 토큰은 별도 데스크톱 OAuth 클라이언트(google-oauth-desktop)로 발급돼
    // 전역 클라이언트로는 교환되지 않는다(401 unauthorized_client). 전용 클라이언트를 쓴다.
    clientEnv: { id: "YT_CLIENT_ID_SK", secret: "YT_CLIENT_SECRET_SK" },
    publicEnv: "YT_REFRESH_TOKEN_KR",   // 공개 데이터만 읽을 때 빌려 쓰는 토큰
    url: "https://www.youtube.com/@숏까뜨",
  },
  {
    // 🎤 리센뉴스 — 리센느·K팝 연예 뉴스 채널. 전용 토큰(YT_REFRESH_TOKEN_RESCENEWS)으로
    // 스튜디오 분석(7일 조회수)까지 읽는다. Secret 실제 이름이 RESCENEWS 라서
    // 예전 YT_REFRESH_TOKEN_RS 로는 항상 '공개 통계만'으로 떨어졌다(2026-12-02 수정).
    key: "rs",
    label: "리센뉴스",
    flag: "🎤",
    channelId: "UC9J24L1HvgClSOSLo_oyLIA",
    env: "YT_REFRESH_TOKEN_RESCENEWS",
    publicEnv: "YT_REFRESH_TOKEN_KR",   // 공개 데이터(구독·영상·댓글)를 읽을 때 빌려 쓰는 토큰
    url: "https://www.youtube.com/@리센뉴스",
  },
  {
    // 📺 방구석테레비 — 그때시네에서 이름을 바꾼 5번째 채널(@room_TV21).
    // 2026-12-05 에 채널 전용 토큰(YT_REFRESH_TOKEN_GT)을 발급해 실측 통계·분석까지 읽는다.
    // 토큰이 비면 kr 토큰으로 '공개 정보'만 읽어 카드가 비지 않는다.
    key: "gt",
    label: "방구석테레비",
    flag: "📺",
    channelId: "UCWcC6Acggc8xgf17RqcVEHQ",
    env: "YT_REFRESH_TOKEN_GT",
    publicEnv: "YT_REFRESH_TOKEN_KR",
    url: "https://www.youtube.com/@room_TV21",
  },
];

// 채널별 마지막 성공 영상 목록 — 쿼터(quotaExceeded)·일시 오류 때 저장본을 대신 돌려준다.
// (Edge Function 인스턴스가 살아 있는 동안 유지 · 프론트의 localStorage 저장본과 2중 방어)
const staleByChannel: Dict = {};

let cache: { at: number; payload: Dict } | null = null;
const tokenCache: Dict = {}; // key → { token, exp }

// ────────────────────────────── 쿼터 풀 (자동 전환) ──────────────────────────────
// 주력 프로젝트 쿼터가 차면 여분 풀 클라이언트(pickle-yt-pool-B/C/D/E)로 자동 전환한다.
// 풀 토큰은 각 풀 클라이언트로 채널 소유자가 승인해 발급한 리프레시 토큰이어야 한다.
const POOL_ORDER = ["B", "C", "D", "E"] as const;
const POOL_TOKEN_SUFFIX: Record<string, string> = { kr: "KR", jp: "JP", sk: "SK", rs: "RESCENEWS", gt: "GT" };
// v1.2.2: v1.2.0 풀 패치 배포가 v1.2.1을 덮은 것을 복구 (합본, 2026-12-04).
// v1.2.1 레거시 폴백: 2026-12-03 에 이미 발급된 풀 시크릿은 YT_CLIENT_ID_P2~P5 /
// YT_REFRESH_TOKEN_<CH>_P2~P5 이름으로 들어 있다(숏까뜨는 SHORTKKATTE 로 발급됨).
// Supabase 가 시크릿 값을 digest 로만 보여줘 이름 변경이 불가능해, 새 이름이 비면 이 이름을 읽는다.
const POOL_LEGACY: Record<string, string> = { B: "P2", C: "P3", D: "P4", E: "P5" };
const POOL_LEGACY_SUFFIX: Record<string, string> = { kr: "KR", jp: "JP", sk: "SHORTKKATTE", rs: "RESCENEWS", gt: "GT" };
const QUOTA_RE = /quotaExceeded|dailyLimitExceeded|rateLimitExceeded/i;
const poolExhaustedUntil = new Map<string, number>(); // "channel:label" → 다음 17:00 KST 리셋 시각(ms)

function nextQuotaResetMs(now = Date.now()): number {
  // 일일 쿼터 리셋: 태평양시 자정 = 한국 17:00 = UTC 08:00
  const d = new Date(now);
  const reset = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 8, 0, 0);
  return reset > now ? reset : reset + 86_400_000;
}

type PoolSet = {
  label: string; // "main" | "pool-B" ...
  refreshToken: string;
  clientEnv: { id: string; secret: string };
  publicTokenEnv: string;
};

function poolSetsFor(meta: Dict): PoolSet[] {
  const sets: PoolSet[] = [];
  const mainRt = (Deno.env.get(meta.env) || "").trim();
  if (mainRt) {
    sets.push({
      label: "main",
      refreshToken: mainRt,
      clientEnv: meta.clientEnv || { id: "YT_CLIENT_ID", secret: "YT_CLIENT_SECRET" },
      publicTokenEnv: meta.publicEnv || "YT_REFRESH_TOKEN_KR",
    });
  }
  const suffix = POOL_TOKEN_SUFFIX[meta.key] || meta.key.toUpperCase();
  const legacySuffix = POOL_LEGACY_SUFFIX[meta.key] || suffix;
  for (const letter of POOL_ORDER) {
    const legacy = POOL_LEGACY[letter];
    const newRt = (Deno.env.get(`YT_POOL_${letter}_REFRESH_TOKEN_${suffix}`) || "").trim();
    const oldRt = (Deno.env.get(`YT_REFRESH_TOKEN_${legacySuffix}_${legacy}`) || "").trim();
    const newId = (Deno.env.get(`YT_POOL_${letter}_CLIENT_ID`) || "").trim();
    const oldId = (Deno.env.get(`YT_CLIENT_ID_${legacy}`) || "").trim();
    const newSecret = (Deno.env.get(`YT_POOL_${letter}_CLIENT_SECRET`) || "").trim();
    const oldSecret = (Deno.env.get(`YT_CLIENT_SECRET_${legacy}`) || "").trim();
    const rt = newRt || oldRt;
    const id = newId || oldId;
    const secret = newSecret || oldSecret;
    if (rt && id && secret) {
      const useLegacy = !(newRt && newId && newSecret);
      sets.push({
        label: `pool-${letter}`,
        refreshToken: rt,
        clientEnv: useLegacy
          ? { id: `YT_CLIENT_ID_${legacy}`, secret: `YT_CLIENT_SECRET_${legacy}` }
          : { id: `YT_POOL_${letter}_CLIENT_ID`, secret: `YT_POOL_${letter}_CLIENT_SECRET` },
        publicTokenEnv: useLegacy ? `YT_REFRESH_TOKEN_KR_${legacy}` : `YT_POOL_${letter}_REFRESH_TOKEN_KR`,
      });
    }
  }
  return sets;
}

// 채널 하나를 주력→풀 순서로 시도한다. 쿼터·인증 실패면 다음 세트로 넘어간다.
async function buildChannelWithPool(meta: Dict, debug: boolean): Promise<Dict> {
  const sets = poolSetsFor(meta);
  let last: Dict | null = null;
  for (const set of sets) {
    const key = `${meta.key}:${set.label}`;
    if ((poolExhaustedUntil.get(key) || 0) > Date.now()) continue;
    let out: Dict;
    try {
      out = await buildChannel(meta, set.refreshToken, debug, set);
    } catch (err) {
      out = {
        key: meta.key, label: meta.label, flag: meta.flag, channelId: meta.channelId,
        url: `https://www.youtube.com/channel/${meta.channelId}`,
        stats: { subscribers: null, views: null, videos: null, hiddenSubscribers: false },
        videos: [], avgViews: 0, hotCount: 0,
        comments: { ok: false, scanned: 0, unanswered: 0, items: [], error: (err as Error).message },
        analytics: { ok: false, days: [], views7d: null, prevViews7d: null, changePct: null, minutesWatched7d: null, error: (err as Error).message },
        error: (err as Error).message,
      };
    }
    const errText = [out.error, out.videosError, out.comments?.error, out.analytics?.error].filter(Boolean).join(" ");
    const isQuota = QUOTA_RE.test(errText);
    const isAuthFail = /액세스 토큰|리프레시 토큰|invalid_grant|unauthorized_client|invalid_client/i.test(errText);
    if (out.error && (isQuota || isAuthFail)) {
      if (isQuota) poolExhaustedUntil.set(key, nextQuotaResetMs());
      last = out;
      continue;
    }
    return { ...out, quotaPool: set.label };
  }
  return last || {
    key: meta.key, label: meta.label, flag: meta.flag, channelId: meta.channelId,
    url: `https://www.youtube.com/channel/${meta.channelId}`,
    stats: { subscribers: null, views: null, videos: null, hiddenSubscribers: false },
    videos: [], avgViews: 0, hotCount: 0,
    comments: { ok: false, scanned: 0, unanswered: 0, items: [], error: `${meta.env} 시크릿이 없습니다.` },
    analytics: { ok: false, days: [], views7d: null, prevViews7d: null, changePct: null, minutesWatched7d: null, error: `${meta.env} 시크릿이 없습니다.` },
    error: `${meta.env} 시크릿이 없습니다.`,
  };
}

// ────────────────────────────── 공통 도우미 ──────────────────────────────
function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

async function fetchJson(url: string, init: RequestInit = {}, timeout = HTTP_TIMEOUT): Promise<{ status: number; body: Dict }> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  try {
    const res = await fetch(url, { ...init, signal: ctrl.signal });
    const text = await res.text();
    let body: Dict = {};
    try {
      body = text ? JSON.parse(text) : {};
    } catch {
      body = { raw: text.slice(0, 400) };
    }
    return { status: res.status, body };
  } finally {
    clearTimeout(timer);
  }
}

function googleError(body: Dict): string {
  const e = body?.error;
  if (!e) return "";
  const reason = e?.errors?.[0]?.reason || e?.status || "";
  const message = e?.message || "";
  return `${reason}${reason && message ? ": " : ""}${message}`.slice(0, 300);
}

// ────────────────────────────── OAuth ──────────────────────────────
async function accessToken(refreshToken: string, cacheKey: string, clientEnv?: Dict): Promise<string> {
  const hit = tokenCache[cacheKey];
  if (hit && hit.exp > Date.now() + 90_000) return hit.token;

  // 채널별 OAuth 클라이언트 override (예: 숏까뜨는 별도 데스크톱 클라이언트로 발급한 토큰)
  // 지정된 시크릿이 없으면 기존 전역 YT_CLIENT_ID / YT_CLIENT_SECRET 를 쓴다.
  const clientId = (clientEnv?.id ? Deno.env.get(clientEnv.id) : "") || Deno.env.get("YT_CLIENT_ID");
  const clientSecret = (clientEnv?.secret ? Deno.env.get(clientEnv.secret) : "") || Deno.env.get("YT_CLIENT_SECRET");
  if (!clientId || !clientSecret) throw new Error("YouTube OAuth 클라이언트 시크릿이 없습니다.");
  if (!refreshToken) throw new Error("리프레시 토큰이 없습니다.");

  const form = new URLSearchParams({
    client_id: clientId,
    client_secret: clientSecret,
    refresh_token: refreshToken,
    grant_type: "refresh_token",
  });

  let last = "";
  for (let attempt = 0; attempt < 3; attempt++) {
    const { status, body } = await fetchJson(TOKEN_URL, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    });
    if (status === 200 && body.access_token) {
      const ttl = Math.max(60, (Number(body.expires_in) || 3600) - 60);
      tokenCache[cacheKey] = { token: body.access_token, exp: Date.now() + ttl * 1000 };
      return body.access_token;
    }
    last = googleError(body) || `HTTP ${status}`;
    if (body?.error === "invalid_grant") throw new Error("invalid_grant: 리프레시 토큰이 만료되었습니다(재승인 필요)");
    await sleep(350 * (attempt + 1));
  }
  throw new Error(`액세스 토큰 발급 실패 — ${last}`);
}

async function apiGet(token: string, url: string, params: Dict): Promise<Dict> {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    q.set(k, String(v));
  }
  let lastBody: Dict = {};
  for (let attempt = 0; attempt < 3; attempt++) {
    const { status, body } = await fetchJson(`${url}?${q.toString()}`, {
      headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
    });
    if (status === 200) return body;
    lastBody = body;
    if (status === 429 || status >= 500) {
      await sleep(500 * (attempt + 1) + 200 * Math.random());
      continue;
    }
    break; // 400/403 등은 재시도해도 같다
  }
  throw new Error(googleError(lastBody) || "YouTube API 요청 실패");
}

// ────────────────────────────── 데이터 가공 ──────────────────────────────
const pad2 = (n: number) => (n < 10 ? "0" : "") + n;

function kstToday(): { iso: string; weekAgo: string; prevWeekAgo: string; prevWeekEnd: string } {
  const now = new Date(Date.now() + KST_MS);
  const y = now.getUTCFullYear();
  const m = now.getUTCMonth();
  const d = now.getUTCDate();
  const day = 86400000;
  const iso = (ms: number) => {
    const t = new Date(ms);
    return `${t.getUTCFullYear()}-${pad2(t.getUTCMonth() + 1)}-${pad2(t.getUTCDate())}`;
  };
  const todayMs = Date.UTC(y, m, d);
  return {
    iso: iso(todayMs),
    weekAgo: iso(todayMs - 6 * day),
    prevWeekAgo: iso(todayMs - 13 * day),
    prevWeekEnd: iso(todayMs - 7 * day),
  };
}

const PRIVACY_LABEL: Dict = {
  public: { key: "public", label: "공개", icon: "🔵" },
  unlisted: { key: "unlisted", label: "미공개", icon: "🟡" },
  private: { key: "private", label: "비공개", icon: "⚪" },
};

function durationSeconds(iso: string): number | null {
  const m = String(iso || "").match(/^P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$/);
  if (!m) return null;
  const [, d, h, mi, s] = m;
  return (+(d || 0)) * 86400 + (+(h || 0)) * 3600 + (+(mi || 0)) * 60 + (+(s || 0));
}

function median(nums: number[]): number {
  if (!nums.length) return 0;
  const a = nums.slice().sort((x, y) => x - y);
  const mid = Math.floor(a.length / 2);
  return a.length % 2 ? a[mid] : (a[mid - 1] + a[mid]) / 2;
}

// ────────────────────────────── 채널 하나 ──────────────────────────────
async function buildChannel(meta: Dict, refreshToken: string, debug: boolean, pool?: { label: string; clientEnv: Dict; publicTokenEnv: string }): Promise<Dict> {
  const out: Dict = {
    key: meta.key,
    label: meta.label,
    flag: meta.flag,
    channelId: meta.channelId,
    url: meta.url || `https://www.youtube.com/channel/${meta.channelId}`,
    avatar: null,
    publicOnly: false,
    handle: null,
    stats: { subscribers: null, views: null, videos: null, hiddenSubscribers: false },
    videos: [],
    avgViews: 0,
    hotCount: 0,
    comments: { ok: false, scanned: 0, unanswered: 0, items: [], error: null },
    analytics: { ok: false, days: [], views7d: null, prevViews7d: null, changePct: null, minutesWatched7d: null, error: null },
    error: null,
    timing: debug ? {} : undefined,
  };

  let token: string;
  let owns = true;   // 이 채널의 전용 토큰으로 읽었는지(분석 API 사용 가능)
  const cacheSuffix = pool ? `:pool-${pool.label}` : "";
  try {
    token = await accessToken(refreshToken, meta.key + cacheSuffix, pool?.clientEnv || meta.clientEnv);
  } catch (err) {
    // 전용 토큰이 없으면 다른 채널의 토큰으로 '공개 데이터'만 읽는다 —
    // 새 채널을 추가하고 시크릿을 아직 넣지 않아도 카드·최근 영상·댓글이 채워진다.
    const pub = (Deno.env.get(pool?.publicTokenEnv || meta.publicEnv || "YT_REFRESH_TOKEN_KR") || "").trim();
    if (!pub) {
      out.error = (err as Error).message;
      out.comments.error = out.error;
      out.analytics.error = out.error;
      return out;
    }
    try {
      token = await accessToken(pub, "public-read" + cacheSuffix, pool?.clientEnv);
      owns = false;
      out.publicOnly = true;
    } catch (err2) {
      out.error = (err as Error).message || (err2 as Error).message;
      out.comments.error = out.error;
      out.analytics.error = out.error;
      return out;
    }
  }

  // 1) 채널 기본 정보 (공개 조회일 때는 채널 ID 로 직접 읽는다)
  let channel: Dict | null = null;
  try {
    const res = await apiGet(token, `${DATA_API}/channels`, owns
      ? { part: "snippet,statistics,contentDetails,status", mine: "true" }
      : { part: "snippet,statistics,contentDetails", id: meta.channelId });
    channel = (res.items || [])[0] || null;
    if (!channel) throw new Error("채널 정보를 받지 못했습니다.");
    out.handle = channel.snippet?.customUrl || null;
    out.avatar = channel.snippet?.thumbnails?.default?.url || channel.snippet?.thumbnails?.medium?.url || null;
    out.stats = {
      subscribers: channel.statistics?.hiddenSubscriberCount ? null : Number(channel.statistics?.subscriberCount ?? 0),
      views: Number(channel.statistics?.viewCount ?? 0),
      videos: Number(channel.statistics?.videoCount ?? 0),
      hiddenSubscribers: !!channel.statistics?.hiddenSubscriberCount,
    };
  } catch (err) {
    out.error = (err as Error).message;
    out.comments.error = out.error;
    out.analytics.error = out.error;
    return out;
  }

  const uploads = channel?.contentDetails?.relatedPlaylists?.uploads;
  const videoTitles: Dict = {};

  // 2) 최근 업로드 영상 + 통계
  try {
    if (!uploads) throw new Error("업로드 재생목록을 찾지 못했습니다.");
    const pl = await apiGet(token, `${DATA_API}/playlistItems`, {
      // status 는 채널 주인에게만 돌려준다 — 공개 조회에서는 뺐다
      part: owns ? "snippet,contentDetails,status" : "snippet,contentDetails",
      playlistId: uploads,
      maxResults: VIDEO_LIMIT,
    });
    const ids: string[] = (pl.items || [])
      .map((i: Dict) => i.contentDetails?.videoId)
      .filter(Boolean)
      .slice(0, VIDEO_LIMIT);

    if (ids.length) {
      const vids = await apiGet(token, `${DATA_API}/videos`, {
        part: owns ? "snippet,statistics,status,contentDetails" : "snippet,statistics,contentDetails",
        id: ids.join(","),
      });
      const byId: Dict = {};
      for (const v of vids.items || []) byId[v.id] = v;

      const rows: Dict[] = ids.map((id) => byId[id]).filter(Boolean).map((v: Dict) => {
        const st = v.statistics || {};
        const status = v.status || {};
        const snippet = v.snippet || {};
        const secs = durationSeconds(v.contentDetails?.duration || "");
        let privacyKey = status.privacyStatus || "public";
        let scheduleAt: string | null = null;
        if (privacyKey === "private" && status.publishAt) {
          privacyKey = "scheduled";
          scheduleAt = status.publishAt;
        }
        const privacy = privacyKey === "scheduled"
          ? { key: "scheduled", label: "예약", icon: "⏳" }
          : (PRIVACY_LABEL[privacyKey] || { key: privacyKey, label: privacyKey, icon: "•" });
        const isShort = (secs !== null && secs > 0 && secs <= 62) || /#shorts?/i.test(snippet.title || "");
        return {
          videoId: v.id,
          title: String(snippet.title || "").replace(/\s*#shorts?\b/gi, "").trim() || snippet.title || "",
          thumbnail: snippet.thumbnails?.medium?.url || snippet.thumbnails?.default?.url || `https://i.ytimg.com/vi/${v.id}/mqdefault.jpg`,
          publishedAt: snippet.publishedAt || null,
          scheduleAt,
          privacy: privacy.key,
          privacyLabel: privacy.label,
          privacyIcon: privacy.icon,
          views: Number(st.viewCount ?? 0),
          likes: Number(st.likeCount ?? 0),
          comments: Number(st.commentCount ?? 0),
          durationSeconds: secs,
          isShort,
          url: isShort ? `https://www.youtube.com/shorts/${v.id}` : `https://www.youtube.com/watch?v=${v.id}`,
          hot: false,
          vsAvg: null,
        };
      });

      // 평균 대비 조회수가 높은 영상 → 🔥 급상승 (공개 + 조회수 있는 영상 기준)
      const publics = rows.filter((r) => r.privacy === "public" && r.views > 0).map((r) => r.views);
      const avg = publics.length ? publics.reduce((a, b) => a + b, 0) / publics.length : 0;
      const med = median(publics);
      const threshold = Math.max(avg * 1.5, med * 2);
      rows.forEach((r) => { r.vsAvg = avg > 0 ? Math.round((r.views / avg) * 100) / 100 : null; });
      rows
        .filter((r) => r.privacy === "public" && r.views > 0 && r.views >= threshold)
        .sort((a, b) => (b.vsAvg || 0) - (a.vsAvg || 0))
        .slice(0, HOT_CAP)
        .forEach((r) => { r.hot = true; });

      out.videos = rows;
      staleByChannel[meta.key] = { at: Date.now(), videos: rows };
      out.avgViews = Math.round(avg);
      out.hotCount = rows.filter((r) => r.hot).length;
      rows.forEach((r) => { videoTitles[r.videoId] = r.title; });
    }
  } catch (err) {
    out.videosError = (err as Error).message;
    const old = staleByChannel[meta.key];
    if (old && old.videos && old.videos.length) {
      out.videos = old.videos;
      out.videosFromCache = old.at;
      out.videosError = `${out.videosError} · 직전 성공 목록으로 대체`;
    }
  }

  // 3) 최근 댓글 25건 → 채널 주인 답글이 없는 미응답 댓글
  //    전용 토큰에 댓글 스코프가 없을 수 있어(숏까뜨), 공개 댓글은 공개 토큰으로 읽는다.
  let commentToken = token;
  const pubEnvName = pool?.publicTokenEnv || meta.publicEnv || "";
  const pubEnv = pubEnvName ? (Deno.env.get(pubEnvName) || "").trim() : "";
  if (owns && pubEnv) {
    try { commentToken = await accessToken(pubEnv, "public-read" + cacheSuffix, pool?.clientEnv); } catch { /* 실패하면 전용 토큰으로 시도 */ }
  }
  try {
    const ct = await apiGet(commentToken, `${DATA_API}/commentThreads`, {
      part: "snippet,replies",
      allThreadsRelatedToChannelId: meta.channelId,
      maxResults: COMMENT_LIMIT,
      order: "time",
      textFormat: "plainText",
    });
    const threads: Dict[] = ct.items || [];
    out.comments.scanned = threads.length;

    const unanswered: Dict[] = [];
    let rechecks = 0;
    for (const t of threads) {
      const s = t.snippet || {};
      const tl = s.topLevelComment || {};
      const cs = tl.snippet || {};
      const authorChannel = cs.authorChannelId?.value || "";
      if (authorChannel === meta.channelId) continue; // 채널 주인이 직접 쓴 댓글(고정 댓글 등)

      const embedded: Dict[] = t.replies?.comments || [];
      let ownerReplied = embedded.some((r) => r.snippet?.authorChannelId?.value === meta.channelId);
      const totalReplies = Number(s.totalReplyCount ?? 0);
      if (!ownerReplied && totalReplies > embedded.length && rechecks < REPLY_RECHECK_MAX) {
        rechecks++;
        try {
          const rep = await apiGet(commentToken, `${DATA_API}/comments`, {
            part: "snippet",
            parentId: tl.id,
            maxResults: 100,
            textFormat: "plainText",
          });
          ownerReplied = (rep.items || []).some((r: Dict) => r.snippet?.authorChannelId?.value === meta.channelId);
        } catch { /* 답글 확인 실패는 미응답 후보로 둔다 */ }
      }
      if (ownerReplied) continue;

      unanswered.push({
        threadId: t.id,
        commentId: tl.id,
        videoId: s.videoId,
        videoTitle: videoTitles[s.videoId] || "",
        author: cs.authorDisplayName || "익명",
        authorThumb: cs.authorProfileImageUrl || null,
        authorChannel: authorChannel || null,
        text: String(cs.textDisplay || "").replace(/\s+/g, " ").trim(),
        publishedAt: cs.publishedAt || null,
        likes: Number(cs.likeCount ?? 0),
        replyCount: totalReplies,
        url: `https://www.youtube.com/watch?v=${s.videoId}&lc=${tl.id}`,
      });
    }
    out.comments.items = unanswered;
    out.comments.unanswered = unanswered.length;
    out.comments.ok = true;
    out.comments.rechecked = rechecks;
  } catch (err) {
    const msg = (err as Error).message;
    out.comments.error = /commentsDisabled/i.test(msg) ? "댓글이 꺼져 있는 영상이 있습니다." : msg;
  }

  // 4) 최근 7일 일별 조회수 (Analytics) — 실패해도 Data API 결과는 그대로
  try {
    if (!owns) throw new Error(`${meta.env} 시크릿이 없어 공개 통계만 표시합니다.`);
    const range = kstToday();
    const get = async (start: string, end: string, metrics: string) =>
      await apiGet(token, `${ANALYTICS_API}/reports`, {
        ids: "channel==MINE",
        startDate: start,
        endDate: end,
        metrics,
        dimensions: "day",
        sort: "day",
      });

    let rep: Dict;
    try {
      rep = await get(range.weekAgo, range.iso, "views,estimatedMinutesWatched");
    } catch {
      rep = await get(range.weekAgo, range.iso, "views");
    }
    const headers: string[] = (rep.columnHeaders || []).map((h: Dict) => h.name);
    const rows: any[][] = rep.rows || [];
    const iDay = headers.indexOf("day");
    const iViews = headers.indexOf("views");
    const iMin = headers.indexOf("estimatedMinutesWatched");

    const dayMap: Dict = {};
    let views7d = 0;
    let minutes = 0;
    for (const r of rows) {
      const day = iDay >= 0 ? String(r[iDay]) : "";
      const v = iViews >= 0 ? Number(r[iViews] || 0) : 0;
      dayMap[day] = (dayMap[day] || 0) + v;
      views7d += v;
      if (iMin >= 0) minutes += Number(r[iMin] || 0);
    }
    // 7일을 빈 날(0)까지 채운다 — 차트가 끊기지 않게
    const days: Dict[] = [];
    const base = new Date(`${range.iso}T00:00:00Z`).getTime();
    for (let i = 6; i >= 0; i--) {
      const d = new Date(base - i * 86400000);
      const key = `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())}`;
      days.push({ date: key, views: dayMap[key] || 0 });
    }

    let prevViews: number | null = null;
    try {
      const prev = await get(range.prevWeekAgo, range.prevWeekEnd, "views");
      const ph: string[] = (prev.columnHeaders || []).map((h: Dict) => h.name);
      const pi = ph.indexOf("views");
      prevViews = (prev.rows || []).reduce((a: number, r: any[]) => a + Number(r[pi] || 0), 0);
    } catch { /* 이전 주 비교는 없어도 된다 */ }

    out.analytics = {
      ok: true,
      days,
      views7d,
      prevViews7d: prevViews,
      // 이전 7일 표본이 너무 작으면(채널 초기) %가 의미 없어 생략한다
      changePct: prevViews && prevViews >= 100 ? Math.round(((views7d - prevViews) / prevViews) * 1000) / 10 : null,
      minutesWatched7d: iMin >= 0 ? minutes : null,
      error: null,
    };
  } catch (err) {
    out.analytics = { ...out.analytics, ok: false, error: (err as Error).message };
  }

  return out;
}

// ────────────────────────────── handler ──────────────────────────────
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

  // ✍️ 답글 등록 — POST 본문에 action:'reply' 가 있을 때만 (읽기와 완전히 분리 · 캐시 없음)
  if (req.method === "POST") {
    let body: Dict = {};
    try {
      const raw = await req.text();
      if (raw.trim()) body = JSON.parse(raw);
    } catch {
      return json(req, { ok: false, error: "bad_json", message: "본문은 JSON 객체여야 합니다." }, 400);
    }
    const action = String(body.action || body.type || "").trim().toLowerCase();
    if (action === "reply" || action === "comment-reply" || action === "comment_reply") {
      return await handleReply(req, body && typeof body === "object" && !Array.isArray(body) ? body : {});
    }
    if (action) {
      return json(req, { ok: false, error: "unknown_action", message: `이 함수는 action:'reply' 만 받습니다: ${action}` }, 400);
    }
  }

  const url = new URL(req.url);
  const force = url.searchParams.get("refresh") === "1" || url.searchParams.get("force") === "1";
  const debug = url.searchParams.get("debug") === "1";
  const now = Date.now();

  if (cache && !debug) {
    const age = now - cache.at;
    if ((!force && age < CACHE_TTL_MS) || age < FORCE_MIN_MS) {
      return json(req, { ...cache.payload, cached: true, cacheAgeSeconds: Math.round(age / 1000) }, 200, {
        "X-Cache": "HIT",
      });
    }
  }

  const clientId = Deno.env.get("YT_CLIENT_ID");
  const clientSecret = Deno.env.get("YT_CLIENT_SECRET");
  if (!clientId || !clientSecret) {
    return json(req, {
      ok: false,
      error: "youtube_secrets_missing",
      message: "YT_CLIENT_ID / YT_CLIENT_SECRET 시크릿이 없습니다.",
    }, 500);
  }

  const started = Date.now();
  const results = await Promise.all(
    CHANNELS.map((meta) => {
      return buildChannelWithPool(meta, debug).catch((err) => ({
        key: meta.key,
        label: meta.label,
        flag: meta.flag,
        channelId: meta.channelId,
        url: `https://www.youtube.com/channel/${meta.channelId}`,
        stats: { subscribers: null, views: null, videos: null, hiddenSubscribers: false },
        videos: [],
        avgViews: 0,
        hotCount: 0,
        comments: { ok: false, scanned: 0, unanswered: 0, items: [], error: (err as Error).message },
        analytics: { ok: false, days: [], views7d: null, prevViews7d: null, changePct: null, minutesWatched7d: null, error: (err as Error).message },
        error: (err as Error).message,
      } as Dict));
    }),
  );

  const warnings: string[] = [];
  const optionalKeys = new Set(CHANNELS.filter((c) => c.optional).map((c) => c.key));
  for (const ch of results) {
    if (optionalKeys.has(ch.key)) continue;   // 테스트 중인 5번째 채널은 조용히 넘어간다
    if (ch.error) warnings.push(`${ch.label}: ${ch.error}`);
    else {
      if (ch.videosError) warnings.push(`${ch.label} 영상 목록: ${ch.videosError}`);
      if (ch.comments.error) warnings.push(`${ch.label} 댓글: ${ch.comments.error}`);
      if (ch.analytics && !ch.analytics.ok && !ch.publicOnly) warnings.push(`${ch.label} 분석: ${ch.analytics.error}`);
    }
  }

  const number = (v: any) => (typeof v === "number" && isFinite(v) ? v : 0);
  // 채널이 늘어도 합계가 맞도록 전체 채널을 더한다(읽기 실패 채널은 0)
  const total = (pick: (c: Dict) => any) => results.reduce((n, c) => n + number(pick(c)), 0);

  const payload: Dict = {
    ok: results.some((c) => !c.error),
    fetchedAt: new Date().toISOString(),
    cached: false,
    source: {
      dataApi: "YouTube Data API v3",
      analyticsApi: "YouTube Analytics API v2",
      channels: CHANNELS.map((c) => c.channelId),
      videoLimit: VIDEO_LIMIT,
      commentLimit: COMMENT_LIMIT,
    },
    channels: results,
    summary: {
      channels: results.length,
      subscribers: total((c) => c.stats?.subscribers),
      views: total((c) => c.stats?.views),
      videos: total((c) => c.stats?.videos),
      views7d: total((c) => c.analytics?.views7d),
      unanswered: total((c) => c.comments?.unanswered),
      hot: total((c) => c.hotCount),
    },
    warnings,
    tookMs: Date.now() - started,
  };

  if (!debug) cache = { at: Date.now(), payload };
  return json(req, payload, payload.ok ? 200 : 502, {
    "Cache-Control": "public, max-age=45",
    "X-Cache": "MISS",
  });
});

function json(req: Request, body: unknown, status: number, extra: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      ...corsHeaders(req),
      "Content-Type": "application/json; charset=utf-8",
      ...extra,
    },
  });
}
