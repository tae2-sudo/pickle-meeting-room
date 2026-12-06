// ──────────────────────────────────────────────────────────────
//  Supabase Edge Function · get-studio-formula
//  🔥 대박 공식 분석 & 소재 추천 (사이드바 전용 화면 ?view=formula)
//
//  · 5채널(별별해외이슈 kr · 엑스의 고백 jp · 숏까뜨 sk · 리센뉴스 rs · 방구석테레비 gt)의
//    YouTube Analytics API v2 '스튜디오 지표'를 채널 주인 토큰으로 직접 읽는다.
//      - 조회수(views) · 구독자 유입(subscribersGained)
//      - 평균 시청 시간(averageViewDuration, 초) · 시청 유지율(averageViewPercentage, %)
//      - 좋아요·댓글·공유(likes/comments/shares) → 참여율 = (좋아요+댓글+공유)/조회수
//      - 영상 길이(Data API contentDetails.duration)
//  · 채널마다 조회수 Top 3 영상을 뽑고, 그 3편의 실제 수치만 무료 Gemini 키에 넘겨
//    「🔥 대박 공식 3가지」와 「💡 다음 소재 3가지」를 JSON 으로 받는다.
//    AI 가 모두 실패해도 수치에서 계산한 규칙 기반 공식으로 화면이 비지 않는다.
//  · 비용 0: 피클 토큰 0 · YouTube Data/Analytics API(무료 할당량) · Gemini 무료 키만 사용.
//  · OAuth 클라이언트 ID/Secret 과 5채널 리프레시 토큰은 Edge Function Secrets 에만 있다.
//    코드·응답·DB·저장소·브라우저 어디에도 쓰지 않는다.
//  · 3시간 캐시: 같은 결과를 다시 계산하지 않는다(무료 한도 보호). ?refresh=1 로 수동 갱신
//    (단 10초 안의 연타는 캐시 — 새로고침 버튼 연타 보호).
//  · 채널 하나가 실패해도 나머지 채널은 그대로 돌려준다(부분 실패 격리).
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any

type Dict = Record<string, any>;

// ────────────────────────────── 보안: CORS · 앱 접근 키 ──────────────────────────────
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
  if (!APP_ACCESS_KEY) return true; // 미설정 = 기존 동작 유지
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

const DATA_API = "https://www.googleapis.com/youtube/v3";
const ANALYTICS_API = "https://youtubeanalytics.googleapis.com/v2";
const TOKEN_URL = "https://oauth2.googleapis.com/token";
const GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta";

const CACHE_TTL_MS = 3 * 3600 * 1000;   // 3시간 — 무료 한도 보호
const FORCE_MIN_MS = 10_000;            // 새로고침 연타 보호
const HTTP_TIMEOUT = 25_000;
const WINDOW_DAYS = 365;                // 조회수 Top 3 를 뽑는 기간(채널이 1년보다 짧으면 사실상 전체)
const LAG_DAYS = 2;                     // Analytics 집계 지연(최근 1~2일은 아직 비어 있다)
const TOP_N = 3;
const RECENT_UPLOADS = 50;              // Data API 로 함께 보는 최근 업로드 수(집계 지연 영상 보완)
const FORMULA_VERSION = "1.1.0";   // 2026-12-06 · 방구석테레비(gt) 추가

const CHANNELS: Dict[] = [
  {
    key: "kr",
    label: "별별해외이슈",
    nameKo: "별별해외이슈",
    flag: "🇰🇷",
    cls: "kr",
    channelId: "UCA0fpRtikPT2CsjmiRgJwOQ",
    env: "YT_REFRESH_TOKEN_KR",
    url: "https://www.youtube.com/@별별해외이슈",
  },
  {
    key: "jp",
    label: "엑스의 고백",
    nameKo: "엑스의 고백",
    flag: "🗣",
    cls: "jp",
    channelId: "UCQTPE4JD2ER8pSS034VWO-Q",
    env: "YT_REFRESH_TOKEN_JP",
    url: "https://www.youtube.com/@xgoback",
  },
  {
    key: "sk",
    label: "숏까뜨",
    nameKo: "숏까뜨",
    flag: "🎬",
    cls: "sk",
    channelId: "UCfxVHXwRxYGGInnytvCb2FA",
    env: "YT_REFRESH_TOKEN_SK",
    // 숏까뜨 토큰은 별도 데스크톱 OAuth 클라이언트로 발급돼 전역 클라이언트로는 교환되지 않는다.
    clientEnv: { id: "YT_CLIENT_ID_SK", secret: "YT_CLIENT_SECRET_SK" },
    url: "https://www.youtube.com/@숏까뜨",
  },
  {
    // 📺 방구석테레비 — 추억의 드라마·명장면 채널(구 그때시네, @room_TV21).
    key: "gt",
    label: "방구석테레비",
    nameKo: "방구석테레비",
    flag: "📺",
    cls: "gt",
    channelId: "UCWcC6Acggc8xgf17RqcVEHQ",
    env: "YT_REFRESH_TOKEN_GT",
    url: "https://www.youtube.com/@room_TV21",
  },
  {
    key: "rs",
    label: "리센뉴스",
    nameKo: "리센뉴스",
    flag: "🎤",
    cls: "resc",
    channelId: "UC9J24L1HvgClSOSLo_oyLIA",
    // Secret 이름은 YT_REFRESH_TOKEN_RESCENEWS 다(YT_REFRESH_TOKEN_RS 아님 — 2026-12-02 확인)
    env: "YT_REFRESH_TOKEN_RESCENEWS",
    url: "https://www.youtube.com/@리센뉴스",
  },
];

let cache: { at: number; payload: Dict } | null = null;
const tokenCache: Dict = {}; // key → { token, exp }
const aiModelCache: Dict = { ok: {}, bad: {} };

// ────────────────────────────── 공통 도우미 ──────────────────────────────
function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

function scrub(text: string): string {
  // 혹시 섞일 수 있는 키·토큰 문자열을 응답에서 지운다
  return String(text || "")
    .replace(/AIza[0-9A-Za-z\-_]{20,}/g, "***")
    .replace(/ya29\.[0-9A-Za-z\-_.]+/g, "***")
    .replace(/1\/\/[0-9A-Za-z\-_.]{20,}/g, "***")
    .replace(/GOCSPX-[0-9A-Za-z\-_]+/g, "***")
    .slice(0, 400);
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
  return scrub(`${reason}${reason && message ? ": " : ""}${message}`).slice(0, 300);
}

// ────────────────────────────── OAuth ──────────────────────────────
async function accessToken(refreshToken: string, cacheKey: string, clientEnv?: Dict): Promise<string> {
  const hit = tokenCache[cacheKey];
  if (hit && hit.exp > Date.now() + 90_000) return hit.token;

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
    break;
  }
  throw new Error(googleError(lastBody) || "YouTube API 요청 실패");
}

// ────────────────────────────── 날짜·수치 도우미 ──────────────────────────────
const pad2 = (n: number) => (n < 10 ? "0" : "") + n;

function ymd(ms: number): string {
  const t = new Date(ms);
  return `${t.getUTCFullYear()}-${pad2(t.getUTCMonth() + 1)}-${pad2(t.getUTCDate())}`;
}

/** 스튜디오 집계 기준일(한국 시간 today - 2일)과 조회 구간을 만든다 */
function analyticsRange(): { startDate: string; endDate: string; days: number } {
  const now = Date.now() + 9 * 3600 * 1000;
  const t = new Date(now);
  const todayMs = Date.UTC(t.getUTCFullYear(), t.getUTCMonth(), t.getUTCDate());
  const endMs = todayMs - LAG_DAYS * 86400000;
  const startMs = endMs - WINDOW_DAYS * 86400000;
  return { startDate: ymd(startMs), endDate: ymd(endMs), days: WINDOW_DAYS };
}

function durationSeconds(iso: string): number | null {
  const m = String(iso || "").match(/^P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$/);
  if (!m) return null;
  const [, d, h, mi, s] = m;
  const total = (+(d || 0)) * 86400 + (+(h || 0)) * 3600 + (+(mi || 0)) * 60 + (+(s || 0));
  return Number.isFinite(total) ? total : null;
}

function median(nums: number[]): number | null {
  const a = nums.filter((n) => typeof n === "number" && isFinite(n)).slice().sort((x, y) => x - y);
  if (!a.length) return null;
  const mid = Math.floor(a.length / 2);
  return a.length % 2 ? a[mid] : (a[mid - 1] + a[mid]) / 2;
}

function avg(nums: number[]): number | null {
  const a = nums.filter((n) => typeof n === "number" && isFinite(n));
  if (!a.length) return null;
  return a.reduce((x, y) => x + y, 0) / a.length;
}

const round = (n: number | null, d = 1): number | null => {
  if (n == null || !isFinite(n)) return null;
  const p = Math.pow(10, d);
  return Math.round(n * p) / p;
};

const num = (v: any): number | null => {
  if (v == null || v === "") return null;
  const n = Number(v);
  return isFinite(n) ? n : null;
};

// ────────────────────────────── 채널 하나 ──────────────────────────────
async function buildChannel(meta: Dict, range: Dict): Promise<Dict> {
  const out: Dict = {
    key: meta.key,
    label: meta.label,
    nameKo: meta.nameKo || meta.label,
    flag: meta.flag,
    cls: meta.cls,
    channelId: meta.channelId,
    url: meta.url || `https://www.youtube.com/channel/${meta.channelId}`,
    avatar: null,
    stats: { subscribers: null, views: null, videos: null, hiddenSubscribers: false },
    analytics: {
      ok: false,
      error: null,
      startDate: range.startDate,
      endDate: range.endDate,
      days: range.days,
      windowViews: null,
      videosMeasured: 0,
    },
    top: [],
    pattern: null,
    formulas: [],
    recommendations: [],
    ai: { ok: false, provider: null, model: null, error: null },
    error: null,
  };

  const rt = (Deno.env.get(meta.env) || "").trim();
  if (!rt) {
    out.error = `${meta.env} 시크릿이 없습니다.`;
    out.analytics.error = out.error;
    return out;
  }

  let token: string;
  try {
    token = await accessToken(rt, meta.key, meta.clientEnv);
  } catch (err) {
    out.error = scrub((err as Error).message || "토큰 발급 실패");
    out.analytics.error = out.error;
    return out;
  }

  // 1) 채널 기본 정보 + 소유 확인(토큰 주인이 이 채널이어야 스튜디오 지표가 맞다)
  let uploads = "";
  try {
    const res = await apiGet(token, `${DATA_API}/channels`, {
      part: "snippet,statistics,contentDetails",
      mine: "true",
    });
    const channel = (res.items || [])[0] || null;
    if (!channel) throw new Error("채널 정보를 받지 못했습니다.");
    if (channel.id !== meta.channelId) {
      throw new Error(`토큰 주인이 ${meta.label} 채널이 아닙니다(${channel.id}).`);
    }
    out.avatar = channel.snippet?.thumbnails?.default?.url || channel.snippet?.thumbnails?.medium?.url || null;
    out.stats = {
      subscribers: channel.statistics?.hiddenSubscriberCount ? null : num(channel.statistics?.subscriberCount),
      views: num(channel.statistics?.viewCount),
      videos: num(channel.statistics?.videoCount),
      hiddenSubscribers: !!channel.statistics?.hiddenSubscriberCount,
    };
    uploads = channel.contentDetails?.relatedPlaylists?.uploads || "";
  } catch (err) {
    out.error = scrub((err as Error).message);
    out.analytics.error = out.error;
    return out;
  }

  // 2) 최근 업로드 50편 (제목·길이·공개 조회수 — Analytics 가 아직 비어 있는 최신 영상 보완용)
  const recent: Dict = {}; // videoId → { title, durationSeconds, views, likes, comments, publishedAt, privacy }
  try {
    if (uploads) {
      const pl = await apiGet(token, `${DATA_API}/playlistItems`, {
        part: "snippet,contentDetails,status",
        playlistId: uploads,
        maxResults: RECENT_UPLOADS,
      });
      const ids: string[] = (pl.items || [])
        .map((i: Dict) => i.contentDetails?.videoId)
        .filter(Boolean)
        .slice(0, RECENT_UPLOADS);
      if (ids.length) {
        const vids = await apiGet(token, `${DATA_API}/videos`, {
          part: "snippet,statistics,status,contentDetails",
          id: ids.join(","),
        });
        for (const v of vids.items || []) {
          const st = v.statistics || {};
          recent[v.id] = {
            title: String(v.snippet?.title || "").replace(/\s*#shorts?\b/gi, "").trim() || String(v.snippet?.title || ""),
            durationSeconds: durationSeconds(v.contentDetails?.duration || ""),
            views: num(st.viewCount),
            likes: num(st.likeCount),
            comments: num(st.commentCount),
            publishedAt: v.snippet?.publishedAt || null,
            privacy: v.status?.privacyStatus || "public",
            thumbnail: v.snippet?.thumbnails?.medium?.url || `https://i.ytimg.com/vi/${v.id}/mqdefault.jpg`,
          };
        }
      }
    }
  } catch (err) {
    out.videosError = scrub((err as Error).message);
  }

  // 3) Analytics: 영상별 스튜디오 지표(조회수·구독자 유입·평균 시청·유지율·좋아요·댓글·공유)
  const metricsByVideo: Dict = {};
  const metricNames = [
    "views",
    "estimatedMinutesWatched",
    "averageViewDuration",
    "averageViewPercentage",
    "subscribersGained",
    "likes",
    "comments",
    "shares",
  ];
  try {
    const rep = await apiGet(token, `${ANALYTICS_API}/reports`, {
      ids: "channel==MINE",
      startDate: range.startDate,
      endDate: range.endDate,
      metrics: metricNames.join(","),
      dimensions: "video",
      sort: "-views",
      maxResults: 200,
    });
    const headers: string[] = (rep.columnHeaders || []).map((h: Dict) => h.name);
    const idx: Dict = {};
    headers.forEach((h, i) => { idx[h] = i; });
    let windowViews = 0;
    for (const row of rep.rows || []) {
      const id = String(row[idx.video] ?? "");
      if (!id) continue;
      const get = (name: string) => (idx[name] == null ? null : num(row[idx[name]]));
      const views = get("views");
      if (views) windowViews += views;
      metricsByVideo[id] = {
        views,
        minutesWatched: get("estimatedMinutesWatched"),
        averageViewDuration: get("averageViewDuration"),
        averageViewPercentage: get("averageViewPercentage"),
        subscribersGained: get("subscribersGained"),
        likes: get("likes"),
        comments: get("comments"),
        shares: get("shares"),
      };
    }
    out.analytics.ok = true;
    out.analytics.windowViews = windowViews || null;
    out.analytics.videosMeasured = Object.keys(metricsByVideo).length;
  } catch (err) {
    out.analytics.error = scrub((err as Error).message);
  }

  // 4) 후보 합치기 — Analytics 에 잡힌 영상 + 최근 업로드 중 아직 집계 전인 영상
  const candidates: Dict[] = [];
  const seen: Dict = {};
  for (const [id, m] of Object.entries(metricsByVideo)) {
    seen[id] = true;
    const r = recent[id] || {};
    candidates.push({
      videoId: id,
      title: r.title || `영상 ${id}`,
      thumbnail: r.thumbnail || `https://i.ytimg.com/vi/${id}/mqdefault.jpg`,
      publishedAt: r.publishedAt || null,
      durationSeconds: r.durationSeconds ?? null,
      privacy: r.privacy || "public",
      views: m.views ?? null,
      rankBy: m.views ?? 0,
      subscribersGained: m.subscribersGained,
      averageViewDuration: m.averageViewDuration,
      averageViewPercentage: m.averageViewPercentage,
      likes: m.likes ?? r.likes ?? null,
      comments: m.comments ?? r.comments ?? null,
      shares: m.shares,
      dataPending: false,
    });
  }
  for (const [id, r] of Object.entries(recent)) {
    if (seen[id]) continue;
    if (r.privacy !== "public") continue;
    candidates.push({
      videoId: id,
      title: r.title || `영상 ${id}`,
      thumbnail: r.thumbnail || `https://i.ytimg.com/vi/${id}/mqdefault.jpg`,
      publishedAt: r.publishedAt || null,
      durationSeconds: r.durationSeconds ?? null,
      privacy: r.privacy,
      views: r.views ?? null,
      rankBy: r.views ?? 0,             // 아직 스튜디오 집계 전 → 공개 조회수로 순위만
      subscribersGained: null,
      averageViewDuration: null,
      averageViewPercentage: null,
      likes: r.likes ?? null,
      comments: r.comments ?? null,
      shares: null,
      dataPending: true,
    });
  }

  candidates.sort((a, b) => (b.rankBy || 0) - (a.rankBy || 0));

  const top = candidates.slice(0, TOP_N).map((c, i) => {
    const views = c.views ?? 0;
    const likes = c.likes ?? 0;
    const comments = c.comments ?? 0;
    const shares = c.shares ?? 0;
    const engagement = views > 0 ? ((likes + comments + shares) / views) * 100 : null;
    const isShort = (c.durationSeconds != null && c.durationSeconds > 0 && c.durationSeconds <= 62) ||
      false;
    return {
      rank: i + 1,
      videoId: c.videoId,
      title: c.title,
      thumbnail: c.thumbnail,
      url: isShort ? `https://www.youtube.com/shorts/${c.videoId}` : `https://www.youtube.com/watch?v=${c.videoId}`,
      publishedAt: c.publishedAt,
      durationSeconds: c.durationSeconds,
      isShort,
      views: c.views,
      subscribersGained: c.subscribersGained,
      averageViewDuration: c.averageViewDuration,
      averageViewPercentage: c.averageViewPercentage,
      likes: c.likes,
      comments: c.comments,
      shares: c.shares,
      engagementPct: round(engagement, 2),
      dataPending: !!c.dataPending,
      dataNote: c.dataPending ? "스튜디오 집계 중(최근 1~2일은 아직 반영 전) — 공개 조회수로 순위" : null,
    };
  });
  out.top = top;

  // 5) 패턴 수치 (AI 프롬프트·규칙 기반 공식의 근거)
  const measured = candidates.filter((c) => !c.dataPending);
  const allViews = measured.map((c) => c.views).filter((v) => v != null) as number[];
  const allDurations = measured.map((c) => c.durationSeconds).filter((v) => v != null) as number[];
  const topViews = top.map((t) => t.views).filter((v) => v != null) as number[];
  const pattern = {
    videosMeasured: measured.length,
    medianViews: median(allViews),
    medianDurationSeconds: median(allDurations),
    topAvgViews: round(avg(topViews as number[]), 0),
    topAvgDurationSeconds: round(avg(top.map((t) => t.durationSeconds).filter((v) => v != null) as number[]), 0),
    topAvgViewPct: round(avg(top.map((t) => t.averageViewPercentage).filter((v) => v != null) as number[]), 1),
    topAvgViewDuration: round(avg(top.map((t) => t.averageViewDuration).filter((v) => v != null) as number[]), 0),
    topAvgEngagementPct: round(avg(top.map((t) => t.engagementPct).filter((v) => v != null) as number[]), 2),
    topSubscribersGained: top.reduce((n, t) => n + (t.subscribersGained || 0), 0),
    topShortsCount: top.filter((t) => t.isShort).length,
    // 1위 영상이 채널 전체 조회수에서 차지하는 비중(%) — 1위가 아직 집계 전이면 계산하지 않는다
    topSharePct: (() => {
      const w = out.analytics.windowViews || 0;
      const first = top[0];
      const v = first && !first.dataPending ? (first.views || 0) : 0;
      return w > 0 && v > 0 ? round((v / w) * 100, 1) : null;
    })(),
  };
  out.pattern = pattern;

  return out;
}

// ────────────────────────────── 무료 Gemini ──────────────────────────────
const GEMINI_MODELS = ["gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-2.0-flash"];

function geminiKeys(): string[] {
  const out: string[] = [];
  for (const name of ["GEMINI_API_KEY", "GEMINI_BACKUP_API_KEY", "GEMINI_FREE_3_API_KEY", "GEMINI_FREE_4_API_KEY"]) {
    const k = (Deno.env.get(name) || "").trim();
    if (k && !out.includes(k)) out.push(k);
  }
  return out;
}

function parseJsonLoose(text: string): Dict | null {
  let s = String(text || "").trim();
  s = s.replace(/^```(?:json)?\s*/i, "").replace(/```\s*$/i, "").trim();
  const first = s.indexOf("{");
  const last = s.lastIndexOf("}");
  if (first < 0 || last <= first) return null;
  s = s.slice(first, last + 1);
  try {
    const o = JSON.parse(s);
    return o && typeof o === "object" && !Array.isArray(o) ? o : null;
  } catch {
    return null;
  }
}

/** 모델 × 키를 순서대로 시도해 JSON 하나를 받는다. 실패하면 error 를 돌려준다. */
async function geminiJson(prompt: string): Promise<{ ok: boolean; data?: Dict; model?: string; error?: string }> {
  const keys = geminiKeys();
  if (!keys.length) return { ok: false, error: "서버에 Gemini 키가 없습니다." };
  let lastError = "";

  const models = GEMINI_MODELS.filter((m) => !aiModelCache.bad[m]);
  for (const model of models) {
    for (const key of keys) {
      let res: { status: number; body: Dict };
      try {
        res = await fetchJson(`${GEMINI_BASE}/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(key)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            contents: [{ role: "user", parts: [{ text: prompt }] }],
            generationConfig: {
              temperature: 0.45,
              topP: 0.9,
              maxOutputTokens: 2400,
              responseMimeType: "application/json",
            },
          }),
        }, 40_000);
      } catch (err) {
        lastError = scrub((err as Error).message || "Gemini 요청 실패");
        continue;
      }
      if (res.status === 200) {
        const cand = res.body?.candidates?.[0];
        const text = (cand?.content?.parts || []).map((p: Dict) => p.text || "").join("");
        const data = parseJsonLoose(text);
        if (data) {
          aiModelCache.ok[model] = true;
          return { ok: true, data, model };
        }
        lastError = "Gemini 응답을 JSON 으로 읽지 못했습니다.";
        continue;
      }
      const msg = scrub(res.body?.error?.message || `HTTP ${res.status}`);
      lastError = `${model} · ${msg}`;
      if (res.status === 404) {
        aiModelCache.bad[model] = true;  // 이 모델은 이 API 버전에 없다 → 다음 모델로
        break;
      }
      if (res.status === 400 && /API key not valid|API_KEY_INVALID/i.test(msg)) {
        continue; // 다음 키
      }
      // 429·402·403(한도·크레딧) → 다음 키
    }
    if (aiModelCache.ok[model]) break;
  }
  return { ok: false, error: lastError || "사용 가능한 무료 Gemini 모델이 없습니다." };
}

function secText(sec: number | null): string {
  if (sec == null) return "집계 중";
  const s = Math.round(sec);
  return s >= 60 ? `${Math.floor(s / 60)}분 ${s % 60}초` : `${s}초`;
}

function formulaPrompt(ch: Dict): string {
  const t = ch.top || [];
  const p = ch.pattern || {};
  const lines: string[] = [];
  lines.push(`채널: ${ch.label}(${ch.nameKo}) · 구독자 ${ch.stats?.subscribers ?? "?"}명 · 전체 영상 ${ch.stats?.videos ?? "?"}편`);
  lines.push(`스튜디오 집계 구간: ${ch.analytics?.startDate} ~ ${ch.analytics?.endDate} (최근 ${LAG_DAYS}일은 집계 전)`);
  lines.push(`측정된 영상 ${p.videosMeasured ?? 0}편 · 영상 조회수 중앙값 ${p.medianViews ?? "?"} · 길이 중앙값 ${p.medianDurationSeconds ?? "?"}초`);
  lines.push(`Top3 평균: 조회수 ${p.topAvgViews ?? "?"} · 길이 ${p.topAvgDurationSeconds ?? "?"}초 · 평균 시청 ${p.topAvgViewDuration ?? "?"}초 · 유지율 ${p.topAvgViewPct ?? "?"}% · 참여율 ${p.topAvgEngagementPct ?? "?"}% · 구독자 유입 합 ${p.topSubscribersGained ?? 0}명`);
  if (p.topSharePct != null) lines.push(`1위 영상이 채널 전체 조회수의 ${p.topSharePct}%`);
  lines.push("");
  lines.push("조회수 Top 3 영상(실제 스튜디오 수치):");
  for (const v of t) {
    const dur = secText(v.durationSeconds);
    const avgView = secText(v.averageViewDuration);
    lines.push([
      `${v.rank}위 "${v.title}"`,
      `조회수 ${v.views ?? "?"} · 길이 ${dur}${v.isShort ? "(쇼츠)" : ""}`,
      `구독자 유입 ${v.subscribersGained == null ? "집계 중" : "+" + v.subscribersGained + "명"}`,
      `평균 시청 ${avgView} · 유지율 ${v.averageViewPercentage == null ? "집계 중" : v.averageViewPercentage + "%"}`,
      `좋아요 ${v.likes ?? 0} · 댓글 ${v.comments ?? 0} · 공유 ${v.shares ?? 0} · 참여율 ${v.engagementPct == null ? "?" : v.engagementPct + "%"}`,
    ].join(" · "));
  }
  lines.push("");
  lines.push(`위 실제 수치만 근거로 "${ch.label}" 채널이 다음에 대박 날 방법을 분석해라.`);
  lines.push("규칙:");
  lines.push("- 숫자를 반드시 인용한다(예: 43초, 유지율 104%, 참여율 1.2%, 구독자 +18명). 추측·일반론 금지.");
  lines.push("- 공식은 이 채널의 Top3에서 실제로 반복되는 패턴 3개. 서로 겹치지 않게: ①첫 1~2초 훅/구성 ②길이·호흡 ③주제·참여(댓글·공유) 중에서 고른다.");
  lines.push("- 추천 소재는 각 공식을 하나씩 적용한 '다음 영상' 3개. 실제로 만들 수 있는 구체적 주제여야 한다.");
  lines.push("- 쇼츠 채널이다. title 은 영상 제목(25자 내외, 클릭하고 싶게), hook 은 첫 1~2초에 말할 한 문장(20자 내외).");
  if (ch.key === "jp") {
    lines.push("- 이 채널은 40대 퇴직·자영업·현실 고백을 다루는 한국어 채널이다. title 과 hook 은 한국어로, 사장의 1인칭 고백체로 쓴다(일본어 금지).");
  } else {
    lines.push("- 모든 문장은 한국어. 딱딱한 보고서 말투 대신 짧고 선명하게.");
  }
  lines.push("");
  lines.push("아래 JSON 만 출력해라(설명·마크다운 없이):");
  lines.push(`{"formulas":[{"name":"공식 이름(12자 내외)","evidence":"Top3 실제 수치를 인용한 근거 한 문장","detail":"다음 영상에 적용할 구체 행동 한 문장"}],"recommendations":[{"title":"추천 영상 제목","hook":"첫 1~2초 훅 문장","reason":"왜 이 채널에서 먹히는지(수치 근거)","formula":1}]}`);
  return lines.join("\n");
}

/** AI 없이 수치만으로 만드는 공식 3개 — AI 실패 시에도 화면이 비지 않게 */
function ruleFormulas(ch: Dict): { formulas: Dict[]; recommendations: Dict[] } {
  const p = ch.pattern || {};
  const t = ch.top || [];
  const d = p.topAvgDurationSeconds ?? p.medianDurationSeconds;
  const pct = p.topAvgViewPct;
  const eng = p.topAvgEngagementPct;
  const sub = p.topSubscribersGained || 0;
  const first = t[0];
  const formulas = [
    {
      name: "짧은 호흡",
      evidence: d != null
        ? `Top3 평균 길이 ${Math.round(d)}초 · 채널 영상 길이 중앙값 ${p.medianDurationSeconds ?? "?"}초`
        : "Top3 영상 길이를 아직 집계 중입니다.",
      detail: d != null
        ? `${Math.round(d)}초 안에서 결론까지 가는 구성으로 자른다(늘리지 않는다).`
        : "영상 길이를 40~50초로 고정해 본다.",
    },
    {
      name: "끝까지 보게 하는 훅",
      evidence: pct != null
        ? `Top3 평균 시청 유지율 ${pct}% · 평균 시청 ${secText(p.topAvgViewDuration)}`
        : "유지율을 아직 집계 중입니다.",
      detail: pct != null && pct >= 90
        ? "첫 2초에 결과를 먼저 보여 주고 과정을 뒤에 붙이는 지금 방식을 유지한다."
        : "첫 2초에 가장 센 장면을 먼저 던지고 자막으로 결론을 예고한다.",
    },
    {
      name: "반응을 부르는 주제",
      evidence: eng != null
        ? `Top3 평균 참여율 ${eng}% · 구독자 유입 +${sub}명`
        : "참여율을 아직 집계 중입니다.",
      detail: "댓글로 의견이 갈리는 질문을 영상 끝에 한 줄 남긴다.",
    },
  ];
  const recommendations = t.slice(0, TOP_N).map((v, i) => ({
    title: `${ch.label} · ${v.title} 후속편`,
    hook: i === 0 ? "이게 진짜라고? 지금 바로 보여드립니다." : "아직도 이걸 모르는 사람이 많습니다.",
    reason: `조회수 ${v.views ?? "?"}를 낸 "${v.title}"의 패턴을 그대로 이어받는 후속 소재입니다.`,
    formula: i + 1,
  }));
  return { formulas, recommendations };
}

async function analyzeChannel(ch: Dict): Promise<void> {
  const fallback = ruleFormulas(ch);
  ch.formulas = fallback.formulas;
  ch.recommendations = fallback.recommendations.map((r) => ({ ...r, source: "rules" }));
  ch.formulaSource = "rules";

  if (!ch.top.length) {
    ch.ai = { ok: false, provider: "rules", model: null, error: "Top3 영상이 없어 규칙 기반 공식도 비었습니다." };
    return;
  }
  const r = await geminiJson(formulaPrompt(ch));
  if (!r.ok || !r.data) {
    ch.ai = { ok: false, provider: "rules", model: null, error: r.error || "AI 분석 실패" };
    return;
  }
  const formulas = Array.isArray(r.data.formulas) ? r.data.formulas.filter((f: Dict) => f && f.name) : [];
  const recs = Array.isArray(r.data.recommendations) ? r.data.recommendations.filter((f: Dict) => f && f.title) : [];
  if (formulas.length < 3 || recs.length < 3) {
    ch.ai = { ok: false, provider: "rules", model: null, error: "AI 응답이 3개씩 채워지지 않아 규칙 기반으로 표시합니다." };
    return;
  }
  ch.formulas = formulas.slice(0, 3).map((f: Dict, i: number) => ({
    name: String(f.name || `공식 ${i + 1}`).slice(0, 40),
    evidence: String(f.evidence || "").slice(0, 300),
    detail: String(f.detail || "").slice(0, 300),
  }));
  ch.recommendations = recs.slice(0, 3).map((f: Dict, i: number) => {
    const fi = Number(f.formula) || i + 1;
    const target = ch.formulas[Math.min(Math.max(fi, 1), 3) - 1];
    return {
      title: String(f.title || "").slice(0, 120),
      hook: String(f.hook || "").slice(0, 200),
      reason: String(f.reason || "").slice(0, 400),
      formula: Math.min(Math.max(fi, 1), 3),
      formulaName: target?.name || "",
      source: "ai",
    };
  });
  ch.formulaSource = "ai";
  ch.ai = { ok: true, provider: "gemini", model: r.model || null, error: null };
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

  const url = new URL(req.url);
  const force = url.searchParams.get("refresh") === "1" || url.searchParams.get("force") === "1";
  const debug = url.searchParams.get("debug") === "1";
  const only = String(url.searchParams.get("channel") || "all").trim().toLowerCase();
  const now = Date.now();

  if (cache && !debug) {
    const age = now - cache.at;
    if ((!force && age < CACHE_TTL_MS) || age < FORCE_MIN_MS) {
      return json(req, { ...filterPayload(cache.payload, only), cached: true, cacheAgeSeconds: Math.round(age / 1000) }, 200, {
        "X-Cache": "HIT",
      });
    }
  }

  const range = analyticsRange();
  const started = Date.now();
  const results = await Promise.all(
    CHANNELS.map((meta) =>
      buildChannel(meta, range).catch((err) => {
        const msg = scrub((err as Error).message);
        return {
          key: meta.key,
          label: meta.label,
          nameKo: meta.nameKo,
          flag: meta.flag,
          cls: meta.cls,
          channelId: meta.channelId,
          url: meta.url,
          stats: { subscribers: null, views: null, videos: null, hiddenSubscribers: false },
          analytics: { ok: false, error: msg, startDate: range.startDate, endDate: range.endDate, days: range.days, windowViews: null, videosMeasured: 0 },
          top: [],
          pattern: null,
          formulas: [],
          recommendations: [],
          ai: { ok: false, provider: null, model: null, error: msg },
          error: msg,
        } as Dict;
      })
    ),
  );

  // AI 분석은 채널별로 병렬 — 한 채널이 실패해도 나머지는 그대로
  await Promise.all(results.map((ch) => analyzeChannel(ch).catch((err) => {
    const msg = scrub((err as Error).message);
    const fb = ruleFormulas(ch);
    ch.formulas = fb.formulas;
    ch.recommendations = fb.recommendations.map((r) => ({ ...r, source: "rules" }));
    ch.formulaSource = "rules";
    ch.ai = { ok: false, provider: "rules", model: null, error: msg };
  })));

  const warnings: string[] = [];
  for (const ch of results) {
    if (ch.error) warnings.push(`${ch.label}: ${ch.error}`);
    else {
      if (ch.videosError) warnings.push(`${ch.label} 영상 목록: ${ch.videosError}`);
      if (!ch.analytics?.ok) warnings.push(`${ch.label} 스튜디오 지표: ${ch.analytics?.error || "읽지 못했습니다"}`);
      if (!ch.ai?.ok) warnings.push(`${ch.label} AI: ${ch.ai?.error || "규칙 기반으로 표시"}`);
      if (!ch.top.length) warnings.push(`${ch.label}: 공개 영상이 아직 없습니다.`);
    }
  }

  const payload: Dict = {
    ok: results.some((c) => c.top && c.top.length),
    fetchedAt: new Date().toISOString(),
    formulaVersion: FORMULA_VERSION,
    cached: false,
    range: { ...range, timezone: "Asia/Seoul", note: `최근 ${LAG_DAYS}일은 유튜브 스튜디오 집계 전` },
    source: {
      dataApi: "YouTube Data API v3",
      analyticsApi: "YouTube Analytics API v2",
      ai: "Gemini 무료 API",
      channels: CHANNELS.map((c) => c.channelId),
      topN: TOP_N,
      windowDays: WINDOW_DAYS,
      cacheHours: CACHE_TTL_MS / 3600000,
    },
    channels: results,
    warnings,
    tookMs: Date.now() - started,
  };

  if (!debug) cache = { at: Date.now(), payload };
  return json(req, filterPayload(payload, only), payload.ok ? 200 : 502, {
    "Cache-Control": "public, max-age=300",
    "X-Cache": "MISS",
  });
});

function filterPayload(payload: Dict, only: string): Dict {
  if (!only || only === "all") return payload;
  const found = (payload.channels || []).filter((c: Dict) => c.key === only || c.channelId === only);
  return { ...payload, channels: found, filtered: only };
}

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
