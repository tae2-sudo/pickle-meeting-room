// ──────────────────────────────────────────────────────────────
//  Supabase Edge Function · studio-watch
//  5채널(별별해외이슈 KR · 엑스의 고백 XG · 숏까뜨 SK · 리센뉴스 · 방구석테레비 GT) 감시.
//
//   ① 방금 공개된 예약 영상 중 댓글 0건 → 채널 주인 명의로 참여 유도 댓글 자동 등록
//      + 회의실(# 비서-통합-회의실)에 「📌 상단 고정만 필요」 알림
//   ② 최근 24시간 영상의 조회수 급등(떡상 조짐) → 회의실 알림
//   ③ 최근 24시간 영상의 새 미응답 댓글 → 회의실 알림
//
//  · 호출: GET/POST, 인증 헤더 x-watch-key / x-tablet-token / 본문 token
//      값은 STUDIO_WATCH_KEY 또는 TABLET_DL_TOKEN 과 대조.
//      GitHub Actions cron(*/15) 또는 태블릿 15분 루프가 부른다.
//  · 상태(중복 방지·조회수 스냅샷): GitHub 저장소 변수 STUDIO_WATCH_STATE (JSON)
//  · OAuth 리프레시 토큰·클라이언트는 이 프로젝트의 Edge Function Secrets 에만 있다.
//  · 댓글 상단 고정(pin)은 YouTube API 가 지원하지 않는다 → 알림만 보낸다.
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any

type Dict = Record<string, any>;

const VERSION = "1.0.0";

const SUPABASE_URL = (Deno.env.get("SUPABASE_URL") || "https://fbmgkbspiswuekvlhpth.supabase.co").replace(/\/+$/, "");
const ANON_KEY = (Deno.env.get("SUPABASE_ANON_KEY") || "").trim();
const SERVICE_KEY = (Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") || "").trim();

const WATCH_KEY = (Deno.env.get("STUDIO_WATCH_KEY") || "").trim();
const TABLET_TOKEN = (Deno.env.get("TABLET_DL_TOKEN") || "").trim();

const GH_TOKEN = (Deno.env.get("GH_PAT_PICKLE") || Deno.env.get("GH_WORKFLOW_PAT") || "").trim();
const GH_REPO = (Deno.env.get("TABLET_GH_REPO") || "tae2-sudo/pickle-meeting-room").trim();
const STATE_VAR = (Deno.env.get("STUDIO_WATCH_STATE_VAR") || "STUDIO_WATCH_STATE").trim();

const DATA_API = "https://www.googleapis.com/youtube/v3";
const TOKEN_URL = "https://oauth2.googleapis.com/token";
const HTTP_TIMEOUT = 20_000;

const HOUR = 3600_000;

type Channel = {
  key: string; label: string; flag: string; channelId: string;
  tokenEnvs: string[]; clientIdEnv?: string; clientSecretEnv?: string;
  lang: "ko" | "ja";
};

const CHANNELS: Channel[] = [
  { key: "kr", label: "별별해외이슈", flag: "🇰🇷", channelId: "UCA0fpRtikPT2CsjmiRgJwOQ", tokenEnvs: ["YT_REFRESH_TOKEN_KR"], lang: "ko" },
  // 2026-12-05 ショッと見て → 엑스의 고백(@xgoback). 2026-12-06부터 한국어 40대 현실 고백 채널.
  { key: "jp", label: "엑스의 고백", flag: "🗣", channelId: "UCQTPE4JD2ER8pSS034VWO-Q", tokenEnvs: ["YT_REFRESH_TOKEN_JP"], lang: "ko" },
  { key: "sk", label: "숏까뜨", flag: "🎬", channelId: "UCfxVHXwRxYGGInnytvCb2FA", tokenEnvs: ["YT_REFRESH_TOKEN_SHORTKKATTE", "YT_REFRESH_TOKEN_SK"], clientIdEnv: "YT_CLIENT_ID_SK", clientSecretEnv: "YT_CLIENT_SECRET_SK", lang: "ko" },
  { key: "resc", label: "리센뉴스", flag: "▣", channelId: "UC9J24L1HvgClSOSLo_oyLIA", tokenEnvs: ["YT_REFRESH_TOKEN_RESCENEWS"], lang: "ko" },
  // 📺 방구석테레비 — 구 그때시네(@room_TV21). 2026-12-05 전용 토큰 발급.
  { key: "gt", label: "방구석테레비", flag: "📺", channelId: "UCWcC6Acggc8xgf17RqcVEHQ", tokenEnvs: ["YT_REFRESH_TOKEN_GT"], lang: "ko" },
];

// ── 댓글 문구(마스터 지침서 톤: 짧은 감사 + 참여 질문) ─────────
const COMMENT_TEMPLATES: Record<string, string[]> = {
  kr: [
    "끝까지 봐주셔서 감사합니다 🙏\n여러분은 이 장면, 어떻게 생각하세요? 댓글로 알려주세요!",
    "오늘도 시원하게 봤다면 좋아요 한 번 부탁드려요 🔥\n여러분 같으면 어떻게 하셨을까요? 댓글에서 만나요!",
    "이거 보고 놀란 분? 👀\n여러분의 생각이 다음 편 소재가 됩니다. 한 줄만 남겨주세요!",
  ],
  jp: [
    "最後まで見てくれてありがとうございます🙏\nみなさんはこの場面、どう思いましたか？コメントで教えてください！",
    "スッキリしたら高評価お願いします🔥\nあなたならどうする？コメントで待ってます！",
    "これ見て驚いた人？👀\nみんなの意見が次の動画のヒントになります。一言お願いします！",
  ],
  sk: [
    "끝까지 봐주셔서 감사합니다 💜\n여러분은 이 장면 어떻게 보셨나요? 댓글로 알려주세요!",
    "리센느 매력 포인트, 여러분은 어디라고 생각하세요? 💬\n한 줄 감상 남겨주시면 다음 편에 힘이 됩니다!",
    "오늘 영상 어땠나요? 🔥\n좋아요와 댓글은 다음 편 제작에 큰 힘이 돼요!",
  ],
  resc: [
    "리센느 새 소식, 끝까지 봐주셔서 감사합니다 💜\n여러분은 어떻게 보셨나요? 댓글로 알려주세요!",
    "이번 소식에서 가장 반가운 부분은 무엇인가요? 💬\n한 줄만 남겨주시면 다음 소식에 반영할게요!",
    "리센느 소식은 계속됩니다 🔥\n궁금한 점은 댓글로 남겨주세요!",
  ],
};

// ───────────────────────── 유틸 ─────────────────────────
const ALLOWED_ORIGINS = ["https://tae2-sudo.github.io"];
const LOCAL_ORIGIN_RE = /^http:\/\/(?:localhost|127\.0\.0\.1)(?::\d{1,5})?$/;

function isAllowedOrigin(origin: string): boolean {
  if (!origin) return true;
  if (LOCAL_ORIGIN_RE.test(origin)) return true;
  if (ALLOWED_ORIGINS.includes(origin)) return true;
  return (Deno.env.get("APP_ALLOWED_ORIGINS") || "").split(",").map((s) => s.trim()).includes(origin);
}

function corsHeaders(origin: string): Dict {
  return {
    "Access-Control-Allow-Origin": origin || "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type, x-watch-key, x-tablet-token",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
}

function json(req: Request, code: number, obj: Dict): Response {
  return new Response(JSON.stringify(obj), {
    status: code,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...corsHeaders(req.headers.get("origin") || "") },
  });
}

function eqSafe(a: string, b: string): boolean {
  if (!a || !b || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

async function timedFetch(url: string, init: Dict = {}, ms = HTTP_TIMEOUT): Promise<Response> {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), ms);
  try { return await fetch(url, { ...init, signal: ctl.signal }); } finally { clearTimeout(t); }
}

function kst(iso: string | number): string {
  const d = new Date(iso);
  const parts = new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
  }).formatToParts(d).reduce((acc: Dict, p) => (acc[p.type] = p.value, acc), {});
  return `${parts.month}/${parts.day} ${parts.hour}:${parts.minute}`;
}

function ago(iso: string): string {
  const ms = Date.now() - Date.parse(iso);
  if (!isFinite(ms)) return "";
  const m = Math.round(ms / 60000);
  if (m < 1) return "방금";
  if (m < 60) return m + "분 전";
  const h = Math.floor(m / 60);
  if (h < 24) return h + "시간 전";
  return Math.floor(h / 24) + "일 전";
}

// ───────────────────────── GitHub 상태 저장소 ─────────────────────────
function ghHeaders(): Dict {
  return {
    Authorization: `Bearer ${GH_TOKEN}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "Content-Type": "application/json",
    "User-Agent": "pickle-studio-watch",
  };
}

function emptyState(): Dict {
  return { v: 1, updatedAt: null, videos: {}, commented: {}, notified: {}, commentsSeen: {}, lastRun: null };
}

async function loadState(): Promise<Dict> {
  if (!GH_TOKEN) return emptyState();
  try {
    const r = await timedFetch(`https://api.github.com/repos/${GH_REPO}/actions/variables/${encodeURIComponent(STATE_VAR)}`, { headers: ghHeaders() });
    if (r.status === 404) return emptyState();
    if (!r.ok) return emptyState();
    const d = await r.json();
    const parsed = JSON.parse(String(d.value || "{}"));
    return { ...emptyState(), ...parsed };
  } catch {
    return emptyState();
  }
}

async function saveState(state: Dict): Promise<Dict> {
  if (!GH_TOKEN) return { ok: false, error: "no_github_token" };
  const value = JSON.stringify(state);
  const body = JSON.stringify({ name: STATE_VAR, value });
  const base = `https://api.github.com/repos/${GH_REPO}/actions/variables`;
  let r = await timedFetch(base, { method: "POST", headers: ghHeaders(), body });
  if (r.status === 201) return { ok: true, created: true, bytes: value.length };
  if (r.status !== 409) return { ok: false, error: `create_${r.status}` };
  r = await timedFetch(`${base}/${encodeURIComponent(STATE_VAR)}`, { method: "PATCH", headers: ghHeaders(), body });
  return { ok: r.status === 204 || r.ok, error: r.ok ? undefined : `update_${r.status}`, bytes: value.length };
}

// ───────────────────────── YouTube ─────────────────────────
const tokenCache: Dict = {};

async function accessToken(ch: Channel): Promise<string> {
  if (tokenCache[ch.key] && tokenCache[ch.key].exp > Date.now() + 60_000) return tokenCache[ch.key].token;
  const refreshToken = ch.tokenEnvs.map((n) => (Deno.env.get(n) || "").trim()).find(Boolean) || "";
  if (!refreshToken) throw new Error(`no_refresh_token:${ch.key}`);
  const clients: Dict[] = [];
  if (ch.clientIdEnv && ch.clientSecretEnv) {
    const id = (Deno.env.get(ch.clientIdEnv) || "").trim();
    const secret = (Deno.env.get(ch.clientSecretEnv) || "").trim();
    if (id && secret) clients.push({ id, secret });
  }
  const gid = (Deno.env.get("YT_CLIENT_ID") || "").trim();
  const gsec = (Deno.env.get("YT_CLIENT_SECRET") || "").trim();
  if (gid && gsec) clients.push({ id: gid, secret: gsec });

  let lastErr = "";
  for (const c of clients) {
    const r = await timedFetch(TOKEN_URL, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ client_id: c.id, client_secret: c.secret, refresh_token: refreshToken, grant_type: "refresh_token" }),
    });
    const d = await r.json().catch(() => ({}));
    if (r.ok && d.access_token) {
      tokenCache[ch.key] = { token: d.access_token, exp: Date.now() + (Number(d.expires_in || 3600) * 1000) };
      return d.access_token;
    }
    lastErr = `${r.status} ${d.error || ""}`.trim();
  }
  throw new Error(`token_refresh_failed:${ch.key}:${lastErr}`);
}

async function ytGet(path: string, params: Dict, token: string): Promise<Dict> {
  const q = new URLSearchParams(params);
  const r = await timedFetch(`${DATA_API}/${path}?${q}`, { headers: { Authorization: `Bearer ${token}`, Accept: "application/json" } });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`yt_${path}_${r.status}:${JSON.stringify(d?.error?.errors?.[0] || d).slice(0, 180)}`);
  return d;
}

async function channelUploads(ch: Channel, token: string): Promise<string> {
  const d = await ytGet("channels", { part: "contentDetails", id: ch.channelId }, token);
  return d?.items?.[0]?.contentDetails?.relatedPlaylists?.uploads || "";
}

// ───────────────────────── 회의실 알림 ─────────────────────────
let roomIdCache = "";

async function hubRoomId(): Promise<string> {
  if (roomIdCache) return roomIdCache;
  const key = ANON_KEY || SERVICE_KEY;
  const r = await timedFetch(`${SUPABASE_URL}/rest/v1/rooms?select=id,slug,name&slug=eq.assistant-hub`, {
    headers: { apikey: key, Authorization: `Bearer ${key}` },
  });
  if (r.ok) {
    const rows = await r.json().catch(() => []);
    if (rows?.[0]?.id) { roomIdCache = rows[0].id; return roomIdCache; }
  }
  const r2 = await timedFetch(`${SUPABASE_URL}/rest/v1/rooms?select=id,name&name=ilike.*${encodeURIComponent("비서")}*`, {
    headers: { apikey: key, Authorization: `Bearer ${key}` },
  });
  const rows2 = await r2.json().catch(() => []);
  roomIdCache = rows2?.[0]?.id || "";
  return roomIdCache;
}

async function postToRoom(text: string, meta: Dict): Promise<boolean> {
  const roomId = await hubRoomId();
  if (!roomId) return false;
  const key = ANON_KEY || SERVICE_KEY;
  const r = await timedFetch(`${SUPABASE_URL}/rest/v1/messages`, {
    method: "POST",
    headers: { apikey: key, Authorization: `Bearer ${key}`, "Content-Type": "application/json", Prefer: "return=minimal" },
    body: JSON.stringify({
      room_id: roomId,
      sender_name: "스튜디오 워치",
      sender_emoji: "🎬",
      sender_role: "system",
      kind: "text",
      content: text,
      metadata: { source: "studio-watch", ...meta },
    }),
  });
  return r.ok;
}

// ───────────────────────── 본체 ─────────────────────────
async function run(dryRun: boolean): Promise<Dict> {
  const state = await loadState();
  const now = Date.now();
  const result: Dict = {
    channels: [], commented: [], pinned_notice: [], surge: [], unanswered: [], errors: [], posted: [], dry_run: dryRun,
  };

  const uncommentedRecently: Dict[] = [];   // ⓐ 댓글 0건 새 공개
  const surgeHits: Dict[] = [];             // ⓑ 떡상
  const unansweredHits: Dict[] = [];        // ⓒ 미응답 댓글

  for (const ch of CHANNELS) {
    const row: Dict = { key: ch.key, label: ch.label, ok: false };
    try {
      const token = await accessToken(ch);
      const uploads = await channelUploads(ch, token);
      if (!uploads) throw new Error("no_uploads_playlist");

      const pl = await ytGet("playlistItems", { part: "snippet,contentDetails", playlistId: uploads, maxResults: "8" }, token);
      const items = (pl.items || []).map((it: Dict) => ({
        videoId: it?.contentDetails?.videoId || it?.snippet?.resourceId?.videoId,
        title: it?.snippet?.title || "",
        publishedAt: it?.contentDetails?.videoPublishedAt || it?.snippet?.publishedAt || "",
      })).filter((x: Dict) => x.videoId && x.publishedAt);

      if (!items.length) { result.channels.push({ ...row, ok: true, videos: 0 }); continue; }

      const ids = items.map((x: Dict) => x.videoId).join(",");
      const vd = await ytGet("videos", { part: "snippet,statistics,status", id: ids }, token);
      const stats = new Map<string, Dict>((vd.items || []).map((v: Dict) => [v.id, v]));

      let checked = 0;
      for (const it of items) {
        const v = stats.get(it.videoId);
        if (!v) continue;
        checked++;
        const publishedAt = v?.snippet?.publishedAt || it.publishedAt;
        const ageMs = now - Date.parse(publishedAt);
        const views = Number(v?.statistics?.viewCount || 0);
        const comments = Number(v?.statistics?.commentCount || 0);
        const likes = Number(v?.statistics?.likeCount || 0);
        const isPublic = v?.status?.privacyStatus === "public";
        const title = v?.snippet?.title || it.title;
        const url = `https://youtube.com/shorts/${it.videoId}`;

        const prev = state.videos[it.videoId] || null;
        state.videos[it.videoId] = {
          ch: ch.key, title, publishedAt,
          views, lastViews: views, lastAt: new Date(now).toISOString(),
          firstSeen: prev?.firstSeen || new Date(now).toISOString(),
        };

        // ⓐ 공개 직후(90분 이내) + 댓글 0 + 아직 안 달았음
        const justPublic = ageMs >= -5 * 60_000 && ageMs <= 90 * 60_000;
        if (isPublic && justPublic && comments === 0 && !state.commented[it.videoId]) {
          uncommentedRecently.push({ ch, videoId: it.videoId, title, url, publishedAt, ageMs, comments, views });
        }

        // ⓑ 떡상 조짐: 24시간 이내 + 이전 스냅샷 대비 급증
        if (isPublic && ageMs <= 24 * HOUR && prev && prev.views != null) {
          const gapMin = (now - Date.parse(prev.lastAt)) / 60000;
          const delta = views - Number(prev.views || 0);
          if (gapMin >= 3 && gapMin <= 90 && delta > 0) {
            const ratio = Number(prev.views) > 0 ? delta / Number(prev.views) : delta;
            const fast = (delta >= 400 && ratio >= 0.35) || (Number(prev.views) < 200 && delta >= 120);
            const nkey = `surge:${it.videoId}`;
            const lastNotified = Date.parse(state.notified[nkey] || 0) || 0;
            if (fast && now - lastNotified > 6 * HOUR) {
              state.notified[nkey] = new Date(now).toISOString();
              surgeHits.push({ ch, videoId: it.videoId, title, url, views, prevViews: Number(prev.views || 0), delta, gapMin, likes, publishedAt });
            }
          }
        }

        // ⓒ 새 미응답 댓글: 24시간 이내 영상만
        if (isPublic && ageMs <= 24 * HOUR && comments > 0) {
          const seen = Date.parse(state.commentsSeen[it.videoId] || 0) || 0;
          const floor = seen || (now - 3 * HOUR);
          const ct = await ytGet("commentThreads", { part: "snippet", videoId: it.videoId, maxResults: "20", order: "time", textFormat: "plainText" }, token).catch(() => null);
          let newest = seen;
          const fresh: Dict[] = [];
          for (const th of ct?.items || []) {
            const s = th?.snippet?.topLevelComment?.snippet;
            if (!s) continue;
            const at = Date.parse(s.publishedAt);
            if (isFinite(at) && at > newest) newest = at;
            const authorChannel = s?.authorChannelId?.value || "";
            const isMine = authorChannel === ch.channelId;
            const replied = Number(th?.snippet?.totalReplyCount || 0) > 0;
            const ckey = `cmt:${th?.id || th?.snippet?.topLevelComment?.id}`;
            if (isMine || replied) continue;
            if (!(at > floor)) continue;
            if (state.notified[ckey]) continue;
            fresh.push({
              id: th?.id, author: s?.authorDisplayName || "시청자",
              text: String(s?.textDisplay || "").replace(/\s+/g, " ").slice(0, 140),
              at: s?.publishedAt, likes: Number(s?.likeCount || 0),
            });
          }
          state.commentsSeen[it.videoId] = new Date(Math.max(newest, floor)).toISOString();
          if (fresh.length) {
            for (const f of fresh) state.notified[`cmt:${f.id}`] = new Date(now).toISOString();
            unansweredHits.push({ ch, videoId: it.videoId, title, url, comments, fresh: fresh.slice(0, 3), totalFresh: fresh.length });
          }
        }
      }
      result.channels.push({ ...row, ok: true, videos: checked });
    } catch (e) {
      result.channels.push({ ...row, ok: false, error: String((e as Error)?.message || e).slice(0, 240) });
      result.errors.push({ channel: ch.key, error: String((e as Error)?.message || e).slice(0, 240) });
    }
  }

  // ⓐ 댓글 등록
  for (const hit of uncommentedRecently) {
    const ch = hit.ch as Channel;
    const variants = COMMENT_TEMPLATES[ch.key] || COMMENT_TEMPLATES.kr;
    const text = variants[Math.floor(now / HOUR) % variants.length];
    if (dryRun) {
      result.commented.push({ ...hit, text, dry: true });
      continue;
    }
    try {
      const token = await accessToken(ch);
      const r = await timedFetch(`${DATA_API}/commentThreads?part=snippet`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ snippet: { videoId: hit.videoId, topLevelComment: { snippet: { textOriginal: text } } } }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(`comment_${r.status}:${JSON.stringify(d?.error?.errors?.[0] || d).slice(0, 160)}`);
      state.commented[hit.videoId] = new Date(now).toISOString();
      result.commented.push({ ...hit, text, commentId: d?.id || null });
    } catch (e) {
      result.errors.push({ channel: ch.key, video: hit.videoId, error: String((e as Error)?.message || e).slice(0, 240) });
    }
  }

  // 회의실 알림 만들기
  const messages: { text: string; meta: Dict }[] = [];

  if (result.commented.length) {
    const lines = result.commented.map((c: Dict) =>
      `• ${c.ch.flag} **${c.ch.label}** 「${c.title}」\n  ${c.url} · 공개 ${kst(c.publishedAt)} KST (감지 ${ago(new Date(now).toISOString())})\n  자동 댓글: “${String(c.text).split("\n")[0]} …”`);
    messages.push({
      meta: { kind: "pin-needed", videos: result.commented.map((c: Dict) => c.videoId) },
      text: `📌 **상단 고정만 필요** — 자동 댓글 ${result.commented.length}건 등록\n${lines.join("\n")}\n\n댓글 등록은 끝났습니다. 유튜브 API는 상단 고정을 지원하지 않으니 스튜디오에서 해당 댓글을 **고정**해 주세요. (중복 방지 기록 유지 · 담당: 스튜디오 워치)`,
    });
  }
  if (surgeHits.length) {
    const lines = surgeHits.map((s: Dict) => {
      const pct = s.prevViews > 0 ? Math.round((s.delta / s.prevViews) * 100) : null;
      return `• ${s.ch.flag} **${s.ch.label}** 「${s.title}」\n  ${s.url} · ${Math.round(s.gapMin)}분 만에 조회수 **+${s.delta.toLocaleString()}** (총 ${s.views.toLocaleString()}${pct != null ? ` · +${pct}%` : ""}) · 좋아요 ${s.likes.toLocaleString()} · 업로드 ${ago(s.publishedAt)}`;
    });
    messages.push({
      meta: { kind: "surge", videos: surgeHits.map((s: Dict) => s.videoId) },
      text: `🚀 **떡상 조짐** — 24시간 내 영상 조회수 급등 ${surgeHits.length}건\n${lines.join("\n")}\n\n쇼츠 제작실에서 이 영상의 훅·자막을 참고해 다음 편에 이어가면 좋습니다. (담당: 스튜디오 워치)`,
    });
  }
  if (unansweredHits.length) {
    const lines = unansweredHits.map((u: Dict) => {
      const cs = u.fresh.map((f: Dict) => `   – ${f.author}: “${f.text}” (${ago(f.at)})`).join("\n");
      return `• ${u.ch.flag} **${u.ch.label}** 「${u.title}」\n  ${u.url} · 새 댓글 ${u.totalFresh}건${u.totalFresh > 3 ? " (최근 3건만 표시)" : ""}\n${cs}`;
    });
    messages.push({
      meta: { kind: "unanswered", videos: unansweredHits.map((u: Dict) => u.videoId) },
      text: `💬 **새 미응답 댓글** — 답글이 없는 새 댓글 ${unansweredHits.reduce((n: number, u: Dict) => n + u.totalFresh, 0)}건\n${lines.join("\n")}\n\n답글은 담당 비서가 직접 확인해 남겨 주세요. (담당: 스튜디오 워치)`,
    });
  }

  if (!dryRun) {
    for (const m of messages) {
      const ok = await postToRoom(m.text, m.meta);
      result.posted.push({ kind: m.meta.kind, ok });
    }
  }

  // 상태 정리(7일 지난 기록 버리기)
  const prune = (obj: Dict, days: number) => {
    const cut = now - days * 24 * HOUR;
    for (const k of Object.keys(obj)) {
      const t = Date.parse(obj[k]?.lastAt || obj[k] || 0) || 0;
      if (t && t < cut) delete obj[k];
    }
  };
  prune(state.videos, 7);
  prune(state.notified, 7);
  prune(state.commented, 30);

  result.counts = {
    commented: result.commented.length,
    surge: surgeHits.length,
    unanswered: unansweredHits.reduce((n: number, u: Dict) => n + u.totalFresh, 0),
    messages: messages.length,
  };
  result.at = new Date(now).toISOString();
  state.updatedAt = result.at;
  state.lastRun = { at: result.at, counts: result.counts, errors: result.errors.length };

  const saved = dryRun ? { ok: true, skipped: true } : await saveState(state);
  result.state_saved = saved;

  return result;
}

Deno.serve(async (req: Request) => {
  const origin = req.headers.get("origin") || "";
  if (req.method === "OPTIONS") {
    if (!isAllowedOrigin(origin)) return new Response("forbidden", { status: 403 });
    return new Response(null, { status: 204, headers: corsHeaders(origin) });
  }
  if (!isAllowedOrigin(origin)) return json(req, 403, { ok: false, error: "origin_not_allowed" });

  const u = new URL(req.url);
  const body: Dict = req.method === "POST" ? await req.json().catch(() => ({})) : {};
  const got = (req.headers.get("x-watch-key") || req.headers.get("x-tablet-token") || String(body.token || "") || u.searchParams.get("token") || "").trim();
  const authorized = (WATCH_KEY && eqSafe(got, WATCH_KEY)) || (TABLET_TOKEN && eqSafe(got, TABLET_TOKEN));
  if (!authorized) return json(req, 401, { ok: false, error: "unauthorized" });

  const action = String(body.action || u.searchParams.get("action") || "run");
  if (action === "ping") return json(req, 200, { ok: true, version: VERSION, channels: CHANNELS.map((c) => c.key) });
  if (action !== "run") return json(req, 400, { ok: false, error: "unknown_action", actions: ["run", "ping"] });

  const dry = body.dry === true || u.searchParams.get("dry") === "1";
  try {
    const out = await run(dry);
    return json(req, 200, { ok: true, version: VERSION, ...out });
  } catch (e) {
    return json(req, 500, { ok: false, error: "internal", detail: String((e as Error)?.message || e).slice(0, 300) });
  }
});
