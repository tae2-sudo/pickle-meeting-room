// ──────────────────────────────────────────────────────────────
//  Supabase Edge Function · studio-watch
//  5채널(별별해외이슈 KR · 엑스의 고백 XG · 숏까뜨 SK · 리센뉴스 · 방구석테레비 GT) 감시.
//
//   ① 방금 공개된 예약 영상 → **계획 댓글(planned comment)을 최우선으로** 채널 주인 명의로 등록
//      · videoId 별 계획 문구가 있으면 그것을 단다(댓글 수와 무관 · 공개 후 72시간까지 재시도).
//      · 계획 댓글이 없을 때만 예전처럼 참여 유도 기본 문구를 단다(공개 90분 이내 · 댓글 0건).
//      · 채널이 이미 같은 댓글을 달아 두었으면(다른 비서가 수동 등록) 새로 달지 않고 그 댓글을 기록한다.
//      · 등록 뒤 회의실(# 비서-통합-회의실)에 「📌 계획 댓글 등록 — 자동 고정 대기」 알림
//   ② 최근 24시간 영상의 조회수 급등(떡상 조짐) → 회의실 알림
//   ③ 최근 24시간 영상의 새 미응답 댓글 → 회의실 알림
//   ④ 계획 댓글이 등록됐는데 40분이 지나도 고정되지 않음 → 회의실 「수동 고정 필요」 알림
//
//  상단 고정(pin)은 YouTube Data API 가 지원하지 않는다.
//  → 이 함수는 고정 **대기열**(action=pin-queue)만 제공하고, 고정은 브라우저 세션이 있는
//    scheduled action(💬-계획-댓글-자동-고정-감시)이 스튜디오에서 누른 뒤 action=pin-done 으로 기록한다.
//
//  · 호출: GET/POST, 인증 헤더 x-watch-key / x-tablet-token / 본문 token
//      값은 STUDIO_WATCH_KEY 또는 TABLET_DL_TOKEN 과 대조.
//      YouTube 업로드 쪽 비서는 x-invite-token(회의실 초대 토큰)으로도 action=plan 을 쓸 수 있다.
//      태블릿 15분 루프(주 드라이버)가 부르고, GitHub Actions cron(curl)은 **예비**다
//      — curl 호출은 파라미터가 없으면 `skipIfRecent=20` 으로 본다(태블릿이 20분 안에 돌았으면 건너뜀).
//  · 상태(중복 방지·조회수 스냅샷): GitHub 저장소 변수 STUDIO_WATCH_STATE (JSON)
//  · 계획 댓글: GitHub 저장소 변수 PLANNED_COMMENTS (JSON, `_shared/plans.ts`)
//  · OAuth 리프레시 토큰·클라이언트는 이 프로젝트의 Edge Function Secrets 에만 있다.
//
//  ── 2026-12-13 · 호출 절감(P2) ─────────────────────────────
//  ① 업로드 재생목록 ID(channels.list)는 24시간에 한 번만 — 5채널 × 96회 → 하루 5유닛 수준
//  ② 댓글 수가 지난 실행과 같으면 commentThreads.list 를 건너뛴다(회당 −5~15유닛)
//     · 새 댓글이 달리면 commentCount 가 늘어나므로 놓치지 않는다(삭제·교체만 있는 경우는 넘어간다)
//  ③ videos.list 는 최근 24시간·계획 댓글 대상만 골라 보낸다(목록 8편 중 보통 2~5편)
//     · videos.list 는 편수와 무관하게 1유닛이지만 응답·지연이 줄고, 계획 감시 호출도 중복되지 않는다
//  ④ 태블릿과 GitHub 가 같은 함수를 이중 호출하던 것을 `skipIfRecent` 로 정리(아래 핸들러)
//
//  · 감시 상태(STUDIO_WATCH_STATE) 저장: 2026-12-09부터 create_422 가 계속 나 상태가 저장되지 않았다.
//    create 전에 존재를 확인(GET)하고 있으면 PATCH, 없으면 POST 로 바꾸고 **실패 응답 본문을 남긴다**.
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any
import { CHANNELS_ORDERED } from "../_shared/channels.ts";
import { DATA_API, ytData, ytPool } from "../_shared/yt-pool.ts";
import {
  githubConfigured,
  loadStore as loadPlanStore,
  pruneStore as prunePlanStore,
  sameComment,
  saveStore as savePlanStore,
  upsertPlan,
  type PlannedComment,
  type PlanStore,
} from "../_shared/plans.ts";

type Dict = Record<string, any>;

const VERSION = "1.2.0";

const SUPABASE_URL = (Deno.env.get("SUPABASE_URL") || "https://fbmgkbspiswuekvlhpth.supabase.co").replace(/\/+$/, "");
const ANON_KEY = (Deno.env.get("SUPABASE_ANON_KEY") || "").trim();
const SERVICE_KEY = (Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") || "").trim();

const WATCH_KEY = (Deno.env.get("STUDIO_WATCH_KEY") || "").trim();
const TABLET_TOKEN = (Deno.env.get("TABLET_DL_TOKEN") || "").trim();
const INVITE_TOKEN = (Deno.env.get("YT_TEAM_INVITE_TOKEN") || "").trim();

const GH_TOKEN = (Deno.env.get("GH_PAT_PICKLE") || Deno.env.get("GH_WORKFLOW_PAT") || "").trim();
const GH_REPO = (Deno.env.get("TABLET_GH_REPO") || "tae2-sudo/pickle-meeting-room").trim();
const STATE_VAR = (Deno.env.get("STUDIO_WATCH_STATE_VAR") || "STUDIO_WATCH_STATE").trim();

const HTTP_TIMEOUT = 20_000;

const HOUR = 3600_000;
const PLAN_WINDOW_MS = 72 * HOUR;   // 공개 후 계획 댓글을 계속 시도하는 창
const PIN_ALERT_MS = 40 * 60_000;   // 등록 후 이만큼 지나도 고정이 안 됐으면 사람에게 알린다

type Channel = {
  key: string; label: string; flag: string; channelId: string;
  tokenEnvs: string[]; clientIdEnv?: string; clientSecretEnv?: string;
  lang: "ko" | "ja";
};

// 2026-12-06 — 채널 이름·깃발·채널 ID·토큰 시크릿 이름은 `_shared/channels.ts` 한 곳에서 온다.
// 화면·템플릿 키는 예전 이름('resc')을 그대로 쓴다.
const CHANNELS: Channel[] = CHANNELS_ORDERED.map((c) => ({
  key: c.key === "rs" ? "resc" : c.key,
  label: c.label,
  flag: c.flag,
  channelId: c.youtubeId,
  tokenEnvs: [c.refreshEnv, ...(c.refreshEnvLegacy || [])],
  ...(c.clientEnv ? { clientIdEnv: c.clientEnv.id, clientSecretEnv: c.clientEnv.secret } : {}),
  lang: "ko" as const,
}));

function channelByKey(key: string): Channel | null {
  const k = String(key || "").trim();
  // 업로드 API 가 쓰는 이름도 받아 준다(shortkkatte → sk, rescenews → resc, rs → resc).
  const alias: Record<string, string> = {
    shortkkatte: "sk", rescenews: "resc", rs: "resc", xg: "jp", roomtv: "gt", 그때시네: "gt",
  };
  const want = alias[k] || k;
  return CHANNELS.find((c) => c.key === want) || null;
}

// ── 댓글 문구(마스터 지침서 톤: 짧은 감사 + 참여 질문) ─────────
const COMMENT_TEMPLATES: Record<string, string[]> = {
  kr: [
    "끝까지 봐주셔서 감사합니다 🙏\n여러분은 이 장면, 어떻게 생각하세요? 댓글로 알려주세요!",
    "오늘도 시원하게 봤다면 좋아요 한 번 부탁드려요 🔥\n여러분 같으면 어떻게 하셨을까요? 댓글에서 만나요!",
    "이거 보고 놀란 분? 👀\n여러분의 생각이 다음 편 소재가 됩니다. 한 줄만 남겨주세요!",
  ],
  jp: [
    "끝까지 봐주셔서 감사합니다 🙏\n여러분은 이 이야기, 어떻게 보셨나요? 댓글로 알려주세요!",
    "오늘도 끝까지 봐주셔서 감사합니다 🔥\n여러분 같으면 어떻게 하셨을까요? 댓글에서 만나요!",
    "이 장면 보고 생각난 분? 👀\n여러분의 한 줄이 다음 편에 큰 힘이 됩니다!",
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
  gt: [
    "끝까지 봐주셔서 감사합니다 🙏\n여러분은 이 장면, 어떻게 생각하세요? 댓글로 알려주세요!",
    "오늘 영상 어떠셨나요? 🔥\n여러분의 한 줄이 다음 편 소재가 됩니다!",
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
    "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type, x-watch-key, x-tablet-token, x-invite-token",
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
  return { v: 1, updatedAt: null, videos: {}, commented: {}, notified: {}, commentsSeen: {}, uploads: {}, lastRun: null };
}

// GitHub Actions 변수 한도는 48KB(value byte). 넘으면 저장이 422 "Value is too large"로 통째로 거부된다
// (2026-12-09~13 계속 상태가 저장되지 않아 commentsSeen·notified 가 매 실행 초기화됐다).
const STATE_MAX_BYTES = 40_000;

function stateBytes(state: Dict): number {
  return new TextEncoder().encode(JSON.stringify(state)).length;
}

/** 한도를 넘으면 오래된 기록부터 버려 크기를 줄인다(댓글 알림 → 기준시각 → 조회 기록 순) */
function shrinkState(state: Dict, maxBytes = STATE_MAX_BYTES): Dict {
  let bytes = stateBytes(state);
  if (bytes <= maxBytes) return state;
  const dropOldest = (obj: Dict): boolean => {
    const keys = Object.keys(obj || {});
    if (!keys.length) return false;
    const timeOf = (k: string) => {
      const v = obj[k];
      return Date.parse(v?.lastAt || v?.at || v || 0) || 0;
    };
    keys.sort((a, b) => timeOf(a) - timeOf(b));
    for (const k of keys.slice(0, Math.max(1, Math.ceil(keys.length * 0.3)))) delete obj[k];
    return true;
  };
  for (const field of ["notified", "commentsSeen", "commented", "videos"]) {
    while (bytes > maxBytes && dropOldest(state[field])) bytes = stateBytes(state);
    if (bytes <= maxBytes) break;
  }
  return state;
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
  shrinkState(state);
  const value = JSON.stringify(state);
  const body = JSON.stringify({ name: STATE_VAR, value });
  const base = `https://api.github.com/repos/${GH_REPO}/actions/variables`;
  const one = `${base}/${encodeURIComponent(STATE_VAR)}`;
  const detailOf = async (r: Response) => (await r.text().catch(() => "")).replace(/\s+/g, " ").slice(0, 300);
  try {
    // ① 먼저 존재 확인 — create 가 422(검증 실패)로 떨어져도 PATCH 로 저장된다
    const cur = await timedFetch(one, { headers: ghHeaders() });
    if (cur.ok) {
      const r = await timedFetch(one, { method: "PATCH", headers: ghHeaders(), body });
      const ok = r.ok || r.status === 204;
      return { ok, error: ok ? undefined : `update_${r.status}`, detail: ok ? undefined : await detailOf(r), bytes: value.length };
    }
    const created = await timedFetch(base, { method: "POST", headers: ghHeaders(), body });
    if (created.status === 201) return { ok: true, created: true, bytes: value.length };
    const bodyText = await detailOf(created);
    // ② 경합으로 이미 생겼거나 이미 있는 변수(409/422)면 한 번 더 PATCH
    if (created.status === 409 || created.status === 422) {
      const r = await timedFetch(one, { method: "PATCH", headers: ghHeaders(), body });
      const ok = r.ok || r.status === 204;
      return {
        ok,
        error: ok ? undefined : `update_${r.status}`,
        detail: ok ? `create_${created.status}→patch` : `${bodyText} / ${await detailOf(r)}`,
        bytes: value.length,
      };
    }
    return { ok: false, error: `create_${created.status}`, detail: bodyText, bytes: value.length };
  } catch (e) {
    return { ok: false, error: String((e as Error)?.message || e).slice(0, 160), bytes: value.length };
  }
}

// ───────────────────────── YouTube ─────────────────────────
// 토큰 교환·쿼터 전환은 공용 풀(_shared/yt-pool.ts)이 한다 — 주력 쿼터가 차면 pool-B~E 로 넘어간다.
async function ytGet(ch: Channel, path: string, params: Dict): Promise<Dict> {
  const res = await ytData(ch.key, `/${path}`, params);
  if (res.status !== 200) {
    const body = res.body;
    throw new Error(`yt_${path}_${res.status}:${JSON.stringify(body?.error?.errors?.[0] || body).slice(0, 180)}`);
  }
  return res.body;
}

async function channelUploads(ch: Channel): Promise<string> {
  const d = await ytGet(ch, "channels", { part: "contentDetails", id: ch.channelId });
  return d?.items?.[0]?.contentDetails?.relatedPlaylists?.uploads || "";
}

/** 이 영상에 채널 계정이 이미 같은(계획) 댓글을 달아 두었는지 — 있으면 그 댓글 ID */
async function findOwnComment(ch: Channel, videoId: string, text: string): Promise<string | null> {
  const ct = await ytGet(ch, "commentThreads", {
    part: "snippet", videoId, maxResults: "50", order: "time", textFormat: "plainText",
  }).catch(() => null);
  for (const th of ct?.items || []) {
    const s = th?.snippet?.topLevelComment?.snippet;
    if (!s) continue;
    if ((s?.authorChannelId?.value || "") !== ch.channelId) continue;
    if (sameComment(s?.textDisplay || s?.textOriginal || "", text)) {
      return th?.snippet?.topLevelComment?.id || null;
    }
  }
  return null;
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
async function run(dryRun: boolean, preloaded?: Dict): Promise<Dict> {
  const state = preloaded || await loadState();
  const plans: PlanStore = await loadPlanStore();
  const now = Date.now();
  const result: Dict = {
    channels: [], commented: [], planned_posted: [], pinned_notice: [], pin_pending: [], surge: [], unanswered: [], errors: [], posted: [], dry_run: dryRun,
  };

  const plannedHits: { ch: Channel; videoId: string; title: string; url: string; publishedAt: string; ageMs: number; plan: PlannedComment }[] = [];
  const uncommentedRecently: Dict[] = [];   // ⓐ 댓글 0건 새 공개
  const surgeHits: Dict[] = [];             // ⓑ 떡상
  const unansweredHits: Dict[] = [];        // ⓒ 미응답 댓글
  const fetched = new Set<string>();         // 이번 실행에서 videos.list 로 상세를 받은 영상
  let commentsSkipped = 0;                   // 댓글 수 변화 없음으로 commentThreads.list 를 건너뛴 영상

  for (const ch of CHANNELS) {
    const row: Dict = { key: ch.key, label: ch.label, ok: false };
    try {
      // 업로드 재생목록 ID 는 하루에 한 번만 확인한다(채널당 channels.list 1유닛 절약).
      let uploads = String(state.uploads[ch.key]?.playlistId || "");
      if (!uploads || now - (Date.parse(state.uploads[ch.key]?.at || 0) || 0) > 24 * HOUR) {
        uploads = await channelUploads(ch);
        if (!uploads) throw new Error("no_uploads_playlist");
        state.uploads[ch.key] = { playlistId: uploads, at: new Date(now).toISOString() };
      }

      const pl = await ytGet(ch, "playlistItems", { part: "snippet,contentDetails", playlistId: uploads, maxResults: "8" });
      const items = (pl.items || []).map((it: Dict) => ({
        videoId: it?.contentDetails?.videoId || it?.snippet?.resourceId?.videoId,
        title: it?.snippet?.title || "",
        publishedAt: it?.contentDetails?.videoPublishedAt || it?.snippet?.publishedAt || "",
      })).filter((x: Dict) => x.videoId && x.publishedAt);

      if (!items.length) { result.channels.push({ ...row, ok: true, videos: 0 }); continue; }

      // 상세(통계)는 필요한 영상만 — 최근 24시간(떡상·새 댓글 판정) · 계획 댓글 대상 · 목록 맨 앞 2편.
      // 목록의 옛 영상(계획도 없고 24시간도 지난 편)은 통계가 필요 없어 건너뛴다.
      const need = new Set<string>();
      items.slice(0, 2).forEach((x: Dict) => need.add(x.videoId));
      for (const x of items) {
        if (now - (Date.parse(x.publishedAt) || 0) <= 24 * HOUR) need.add(x.videoId);
        if (plans.items[x.videoId]) need.add(x.videoId);
      }
      const detailIds = [...need].slice(0, 8);
      for (const id of detailIds) fetched.add(id);
      const vd = detailIds.length
        ? await ytGet(ch, "videos", { part: "snippet,statistics,status", id: detailIds.join(",") })
        : { items: [] };
      const stats = new Map<string, Dict>((vd.items || []).map((v: Dict) => [v.id, v]));
      row.details = detailIds.length;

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
        // 제목·firstSeen 은 다시 쓰지 않아 state 에 남기지 않는다(변수 48KB 한도 — 제목이 한글이라 큼)
        state.videos[it.videoId] = {
          ch: ch.key, publishedAt,
          views, lastViews: views, lastComments: comments, lastAt: new Date(now).toISOString(),
        };

        // ⓐ 계획 댓글 최우선: 공개됐고 아직 이 계획 댓글이 등록되지 않았다
        const plan = plans.items[it.videoId];
        const planChannel = plan ? (channelByKey(plan.channel)?.key || plan.channel) : null;
        if (plan && planChannel !== ch.key) {
          result.errors.push({ channel: ch.key, video: it.videoId, error: `plan_channel_mismatch:${plan.channel}` });
        }
        if (plan && planChannel === ch.key && isPublic && (plan.status === "planned") && ageMs <= PLAN_WINDOW_MS) {
          plannedHits.push({ ch, videoId: it.videoId, title, url, publishedAt, ageMs, plan });
        }

        // ⓑ 공개 직후(90분 이내) + 댓글 0 + 아직 안 달았음 → 계획 댓글이 없을 때만 기본 문구
        const justPublic = ageMs >= -5 * 60_000 && ageMs <= 90 * 60_000;
        if (isPublic && justPublic && comments === 0 && !state.commented[it.videoId] && !plan) {
          uncommentedRecently.push({ ch, videoId: it.videoId, title, url, publishedAt, ageMs, comments, views });
        }

        // ⓒ 떡상 조짐: 24시간 이내 + 이전 스냅샷 대비 급증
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

        // ⓓ 새 미응답 댓글: 24시간 이내 영상만
        if (isPublic && ageMs <= 24 * HOUR && comments > 0) {
          const seen = Date.parse(state.commentsSeen[it.videoId] || 0) || 0;
          // 댓글 수가 지난 실행과 같으면 다시 훑지 않는다 — 새 댓글이 달리면 commentCount 가 는다.
          const unchanged = !!prev && prev.lastComments !== undefined && Number(prev.lastComments) === comments && seen > 0;
          if (unchanged) {
            commentsSkipped++;
          } else {
            const floor = seen || (now - 3 * HOUR);
            const ct = await ytGet(ch, "commentThreads", { part: "snippet", videoId: it.videoId, maxResults: "20", order: "time", textFormat: "plainText" }).catch(() => null);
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
      }
      result.channels.push({ ...row, ok: true, videos: checked });
    } catch (e) {
      result.channels.push({ ...row, ok: false, error: String((e as Error)?.message || e).slice(0, 240) });
      result.errors.push({ channel: ch.key, error: String((e as Error)?.message || e).slice(0, 240) });
    }
  }

  // ⓐ-2 계획 댓글 직접 확인 — 예약 영상은 업로드 재생목록에 늦게 나타날 수 있어
  //      계획에 적힌 videoId 를 바로 조회해 공개됐는지 본다(공개 직후 몇 분 안에 잡힘).
  const swept = Object.values(plans.items)
    .filter((p) => p.status === "planned" && (!p.publish_at || Date.parse(p.publish_at) <= now + 5 * 60_000))
    .filter((p) => !plannedHits.some((h) => h.videoId === p.video_id))
    .slice(0, 12);
  const byChannel = new Map<string, PlannedComment[]>();
  for (const p of swept) {
    const list = byChannel.get(p.channel) || [];
    list.push(p);
    byChannel.set(p.channel, list);
  }
  for (const [chKey, group] of byChannel) {
    const ch = channelByKey(chKey);
    if (!ch) continue;
    // 이번 실행에서 이미 상세를 받은 영상은 다시 부르지 않는다(videos.list 1유닛 절약)
    const needIds = group.map((p) => p.video_id).filter((id) => !fetched.has(id));
    if (!needIds.length) continue;
    for (const id of needIds) fetched.add(id);
    try {
      const ids = needIds.join(",");
      const vd = await ytGet(ch, "videos", { part: "snippet,status,statistics", id: ids });
      for (const v of vd.items || []) {
        if (v?.status?.privacyStatus !== "public") continue;
        const publishedAt = v?.snippet?.publishedAt || "";
        const ageMs = publishedAt ? now - Date.parse(publishedAt) : 0;
        if (ageMs > PLAN_WINDOW_MS) continue;
        const plan = group.find((p) => p.video_id === v.id);
        if (!plan) continue;
        plannedHits.push({
          ch, videoId: v.id, title: v?.snippet?.title || "",
          url: `https://youtube.com/shorts/${v.id}`, publishedAt, ageMs, plan,
        });
      }
    } catch (e) {
      result.errors.push({ channel: chKey, error: String((e as Error)?.message || e).slice(0, 240), stage: "plan_sweep" });
    }
  }

  // ⓐ 계획 댓글 등록 — 기본 문구보다 우선. 실패해도 다음 실행이 다시 시도한다.
  for (const hit of plannedHits) {
    const ch = hit.ch as Channel;
    const plan = hit.plan;
    const url = hit.url;
    const base = {
      ch, videoId: hit.videoId, title: hit.title, url, publishedAt: hit.publishedAt, plan_source: plan.source || null,
    };
    if (dryRun) {
      result.planned_posted.push({ ...base, text: plan.text, dry: true });
      continue;
    }
    try {
      // 다른 비서가 스튜디오에서 직접 달아 두었을 수 있다 — 같은 댓글이 있으면 다시 달지 않는다.
      const existing = await findOwnComment(ch, hit.videoId, plan.text).catch(() => null);
      let commentId = existing || null;
      if (!commentId) {
        const r = await ytPool.rawCall(ch.key, {
          url: `${DATA_API}/commentThreads?part=snippet`,
          buildInit: (token) => ({
            method: "POST",
            headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
            body: JSON.stringify({ snippet: { videoId: hit.videoId, topLevelComment: { snippet: { textOriginal: plan.text } } } }),
          }),
        });
        const d = r.body;
        if (r.status < 200 || r.status >= 300) throw new Error(`comment_${r.status}:${JSON.stringify(d?.error?.errors?.[0] || d).slice(0, 160)}`);
        commentId = d?.id || d?.snippet?.topLevelComment?.id || null;
      }
      const at = new Date(now).toISOString();
      plan.status = "posted";
      plan.comment_id = commentId;
      plan.posted_at = plan.posted_at || at;
      plan.attempts = Number(plan.attempts || 0) + 1;
      plan.last_error = null;
      plan.updated_at = at;
      state.commented[hit.videoId] = at;
      result.planned_posted.push({ ...base, text: plan.text, commentId, matched_existing: !!existing, channel: ch.key });
    } catch (e) {
      const msg = String((e as Error)?.message || e).slice(0, 240);
      plan.attempts = Number(plan.attempts || 0) + 1;
      plan.last_error = msg;
      plan.updated_at = new Date(now).toISOString();
      result.errors.push({ channel: ch.key, video: hit.videoId, error: msg, planned: true });
    }
  }

  // ⓑ 계획 댓글이 없는 영상만 기본 문구
  for (const hit of uncommentedRecently) {
    const ch = hit.ch as Channel;
    const variants = COMMENT_TEMPLATES[ch.key] || COMMENT_TEMPLATES.kr;
    const text = variants[Math.floor(now / HOUR) % variants.length];
    if (dryRun) {
      result.commented.push({ ...hit, text, dry: true });
      continue;
    }
    try {
      const r = await ytPool.rawCall(ch.key, {
        url: `${DATA_API}/commentThreads?part=snippet`,
        buildInit: (token) => ({
          method: "POST",
          headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
          body: JSON.stringify({ snippet: { videoId: hit.videoId, topLevelComment: { snippet: { textOriginal: text } } } }),
        }),
      });
      const d = r.body;
      if (r.status < 200 || r.status >= 300) throw new Error(`comment_${r.status}:${JSON.stringify(d?.error?.errors?.[0] || d).slice(0, 160)}`);
      state.commented[hit.videoId] = new Date(now).toISOString();
      result.commented.push({ ...hit, text, commentId: d?.id || null });
    } catch (e) {
      result.errors.push({ channel: ch.key, video: hit.videoId, error: String((e as Error)?.message || e).slice(0, 240) });
    }
  }

  // 아직 고정되지 않은 계획 댓글 = 고정 대기열
  const pinPending = Object.values(plans.items).filter((p) => p.status === "posted" && !p.pinned_at);
  result.pin_pending = pinPending.map((p) => ({
    videoId: p.video_id, channel: p.channel, commentId: p.comment_id || null,
    postedAt: p.posted_at || null, text: String(p.text || "").slice(0, 60),
    url: `https://youtube.com/shorts/${p.video_id}`,
  }));

  // 회의실 알림 만들기
  const messages: { text: string; meta: Dict }[] = [];

  if (result.planned_posted.length) {
    const lines = result.planned_posted.map((c: Dict) =>
      `• ${c.ch.flag} **${c.ch.label}** 「${c.title}」\n  ${c.url} · 공개 ${kst(c.publishedAt)} KST\n  계획 댓글 ${c.matched_existing ? "(이미 달려 있던 댓글 확인)" : "등록 완료"} · \`${c.commentId || "?"}\`\n  “${String(c.text).split("\n")[0]} …”`);
    messages.push({
      meta: { kind: "pin-queued", videos: result.planned_posted.map((c: Dict) => c.videoId) },
      text: `📌 **계획 댓글 등록 — 자동 고정 대기** ${result.planned_posted.length}건\n${lines.join("\n")}\n\n브라우저 세션이 있는 고정 감시가 5분 안에 스튜디오에서 **상단 고정**을 누릅니다. (담당: 스튜디오 워치)`,
    });
  }
  if (result.commented.length) {
    const lines = result.commented.map((c: Dict) =>
      `• ${c.ch.flag} **${c.ch.label}** 「${c.title}」\n  ${c.url} · 공개 ${kst(c.publishedAt)} KST\n  기본 댓글: “${String(c.text).split("\n")[0]} …”`);
    messages.push({
      meta: { kind: "pin-needed", videos: result.commented.map((c: Dict) => c.videoId) },
      text: `📌 **상단 고정만 필요** — 계획 댓글이 없어 기본 문구 ${result.commented.length}건을 달았습니다\n${lines.join("\n")}\n\n댓글 등록은 끝났습니다. 유튜브 API는 상단 고정을 지원하지 않으니 스튜디오에서 해당 댓글을 **고정**해 주세요. (중복 방지 기록 유지 · 담당: 스튜디오 워치)`,
    });
  }
  // 등록 후 40분이 지나도 고정이 안 된 계획 댓글 — 한 번만 사람에게 알린다
  const stalePins = pinPending.filter((p) => p.posted_at && (now - Date.parse(p.posted_at)) > PIN_ALERT_MS
    && !state.notified[`pinlate:${p.video_id}`]);
  if (stalePins.length) {
    for (const p of stalePins) state.notified[`pinlate:${p.video_id}`] = new Date(now).toISOString();
    const lines = stalePins.map((p) => `• ${p.channel.toUpperCase()} \`${p.video_id}\` · 댓글 \`${p.comment_id || "?"}\` · ${ago(p.posted_at || "")} 등록\n  https://studio.youtube.com/video/${p.video_id}/comments`);
    messages.push({
      meta: { kind: "pin-late", videos: stalePins.map((p) => p.video_id) },
      text: `⚠️ **자동 고정이 늦어지고 있습니다** ${stalePins.length}건\n${lines.join("\n")}\n\n브라우저 로그인 세션이 만료됐거나 감시 작업이 멈춘 상태일 수 있습니다. 위 스튜디오 화면에서 고정을 눌러 주세요. (담당: 스튜디오 워치)`,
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
  prune(state.videos, 2);
  prune(state.notified, 3);
  prune(state.commentsSeen, 2);
  prune(state.commented, 30);

  result.counts = {
    planned_posted: result.planned_posted.length,
    commented: result.commented.length,
    pin_pending: result.pin_pending.length,
    surge: surgeHits.length,
    unanswered: unansweredHits.reduce((n: number, u: Dict) => n + u.totalFresh, 0),
    comments_skipped: commentsSkipped,
    messages: messages.length,
  };
  result.at = new Date(now).toISOString();
  state.updatedAt = result.at;
  state.lastRun = { at: result.at, counts: result.counts, errors: result.errors.length };

  prunePlanStore(plans, now);
  const saved = dryRun ? { ok: true, skipped: true } : await saveState(state);
  result.state_saved = saved;
  result.plans_saved = dryRun ? { ok: true, skipped: true } : await savePlanStore(plans);
  result.plans_configured = githubConfigured();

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
  const invite = (req.headers.get("x-invite-token") || String(body.inviteToken || "") || "").trim();
  const authorized = (WATCH_KEY && eqSafe(got, WATCH_KEY)) || (TABLET_TOKEN && eqSafe(got, TABLET_TOKEN));
  const inviteOk = !!INVITE_TOKEN && eqSafe(invite, INVITE_TOKEN);

  const action = String(body.action || u.searchParams.get("action") || "run");
  if (action !== "ping" && !authorized && !(inviteOk && action === "plan")) {
    return json(req, 401, { ok: false, error: "unauthorized" });
  }

  if (action === "ping") return json(req, 200, { ok: true, version: VERSION, channels: CHANNELS.map((c) => c.key), plans: githubConfigured() });

  // ── 계획 댓글 등록 (업로드한 비서가 videoId 확정 직후 호출) ──
  if (action === "plan") {
    const videoId = String(body.videoId || body.video_id || "").trim();
    const text = String(body.text || body.comment || "").trim();
    const ch = channelByKey(String(body.channel || "kr"));
    if (!ch) return json(req, 400, { ok: false, error: "unknown_channel", channels: CHANNELS.map((c) => c.key) });
    if (!videoId) return json(req, 400, { ok: false, error: "videoId_required" });
    if (!text) return json(req, 400, { ok: false, error: "text_required" });
    const res = await upsertPlan({
      video_id: videoId,
      channel: ch.key,
      text,
      source: String(body.source || "").trim() || null,
      publish_at: body.publishAt || body.publish_at || null,
      replace: body.replace === true,
    });
    if (!res.ok) return json(req, res.error === "already_posted" ? 409 : 500, { ok: false, error: res.error, item: res.item || null });
    return json(req, 200, { ok: true, action: "plan", item: res.item, saved: res.saved });
  }

  // ── 운영용: 이미 지난 영상의 계획 댓글을 직접 넣거나 상태를 맞춘다(감시 키 필요) ──
  if (action === "plan-import") {
    if (!authorized) return json(req, 401, { ok: false, error: "unauthorized" });
    const videoId = String(body.videoId || body.video_id || "").trim();
    const ch = channelByKey(String(body.channel || "kr"));
    if (!videoId) return json(req, 400, { ok: false, error: "videoId_required" });
    if (!ch) return json(req, 400, { ok: false, error: "unknown_channel" });
    const status = String(body.status || "planned");
    if (!["planned", "posted", "pinned", "skipped"].includes(status)) {
      return json(req, 400, { ok: false, error: "bad_status" });
    }
    const store = await loadPlanStore();
    const now = new Date().toISOString();
    const prev = store.items[videoId];
    const item: PlannedComment = {
      video_id: videoId,
      channel: ch.key,
      text: String(body.text || prev?.text || "").slice(0, 8_000),
      status: status as any,
      comment_id: body.commentId ? String(body.commentId) : (prev?.comment_id || null),
      publish_at: body.publishAt || prev?.publish_at || null,
      source: String(body.source || "plan-import"),
      attempts: Number(prev?.attempts || 0),
      last_error: null,
      created_at: prev?.created_at || now,
      updated_at: now,
      posted_at: status === "planned" ? null : String(body.postedAt || prev?.posted_at || now),
      pinned_at: status === "pinned" ? String(body.pinnedAt || now) : null,
    };
    if (!item.text) return json(req, 400, { ok: false, error: "text_required" });
    store.items[videoId] = item;
    const saved = await savePlanStore(store);
    return json(req, saved.ok ? 200 : 500, { ok: !!saved.ok, action: "plan-import", item, saved });
  }

  // ── 계획 댓글 현황 ──
  if (action === "plan-status" || action === "plans") {
    const store = await loadPlanStore();
    const videoId = String(body.videoId || u.searchParams.get("videoId") || "").trim();
    const items = videoId ? (store.items[videoId] ? [store.items[videoId]] : []) : Object.values(store.items);
    return json(req, 200, { ok: true, action: "plan-status", configured: githubConfigured(), updated_at: store.updated_at, items });
  }

  // ── 고정 대기열 (브라우저 감시 작업이 5분마다 확인) ──
  if (action === "pin-queue") {
    const store = await loadPlanStore();
    const limit = Math.max(1, Math.min(20, Number(body.limit || 10)));
    const items = Object.values(store.items)
      .filter((p) => p.status === "posted" && !p.pinned_at)
      .sort((a, b) => String(a.posted_at || "").localeCompare(String(b.posted_at || "")))
      .slice(0, limit)
      .map((p) => ({
        videoId: p.video_id, channel: p.channel, commentId: p.comment_id || null,
        postedAt: p.posted_at || null, text: p.text,
        studioUrl: `https://studio.youtube.com/video/${p.video_id}/comments`,
        watchUrl: `https://www.youtube.com/watch?v=${p.video_id}${p.comment_id ? `&lc=${p.comment_id}` : ""}`,
      }));
    return json(req, 200, { ok: true, action: "pin-queue", configured: githubConfigured(), count: items.length, updated_at: store.updated_at, items });
  }

  // ── 고정 완료 기록 (브라우저 감시 작업이 검증 후 호출) ──
  if (action === "pin-done") {
    const videoId = String(body.videoId || body.video_id || "").trim();
    if (!videoId) return json(req, 400, { ok: false, error: "videoId_required" });
    const store = await loadPlanStore();
    const plan = store.items[videoId];
    if (!plan) return json(req, 404, { ok: false, error: "plan_not_found" });
    const at = new Date().toISOString();
    plan.status = "pinned";
    plan.pinned_at = String(body.pinnedAt || at);
    if (body.commentId) plan.comment_id = String(body.commentId);
    plan.updated_at = at;
    prunePlanStore(store);
    const saved = await savePlanStore(store);
    return json(req, saved.ok ? 200 : 500, { ok: !!saved.ok, action: "pin-done", videoId, pinned_at: plan.pinned_at, saved });
  }

  if (action === "pin-fail") {
    const videoId = String(body.videoId || body.video_id || "").trim();
    if (!videoId) return json(req, 400, { ok: false, error: "videoId_required" });
    const store = await loadPlanStore();
    const plan = store.items[videoId];
    if (!plan) return json(req, 404, { ok: false, error: "plan_not_found" });
    plan.last_error = String(body.error || "pin_failed").slice(0, 240);
    plan.updated_at = new Date().toISOString();
    const saved = await savePlanStore(store);
    return json(req, saved.ok ? 200 : 500, { ok: !!saved.ok, action: "pin-fail", videoId, error: plan.last_error, saved });
  }

  if (action !== "run") {
    return json(req, 400, { ok: false, error: "unknown_action", actions: ["run", "ping", "plan", "plan-status", "pin-queue", "pin-done", "pin-fail"] });
  }

  const dry = body.dry === true || u.searchParams.get("dry") === "1";
  // 예비 드라이버(GitHub Actions cron)용 — 태블릿이 최근에 돌았으면 YouTube 호출 없이 건너뛴다.
  // (태블릿 15분 루프가 주 드라이버, GitHub 은 태블릿이 멈췄을 때만 실제로 돈다)
  const paramRaw = body.skipIfRecentMinutes ?? u.searchParams.get("skipIfRecent");
  // 워크플로(`.github/workflows/studio-watch.yml`)는 GitHub 연결에 workflow 권한이 없어 고칠 수 없어서,
  // curl 로 오는 호출(GitHub Actions)은 파라미터가 없으면 20분 창을 함수 쪽 기본값으로 쓴다.
  // 태블릿(파이썬)·브라우저는 영향 없다 — `skipIfRecent=0` 을 넣으면 예전처럼 항상 실행한다.
  const ua = (req.headers.get("user-agent") || "").toLowerCase();
  const defaultSkip = ua.startsWith("curl/") ? 20 : 0;
  const skipRecentMin = Math.max(0, Math.min(180, Number(paramRaw ?? defaultSkip) || 0));
  try {
    let preloaded: Dict | undefined;
    if (!dry && skipRecentMin > 0) {
      preloaded = await loadState();
      const lastAt = Date.parse(preloaded.lastRun?.at || 0) || 0;
      if (lastAt && Date.now() - lastAt < skipRecentMin * 60_000) {
        return json(req, 200, {
          ok: true, version: VERSION, skipped: "recent_run",
          skip_window_min: skipRecentMin, last_run: preloaded.lastRun,
        });
      }
    }
    const out = await run(dry, preloaded);
    return json(req, 200, { ok: true, version: VERSION, ...out });
  } catch (e) {
    return json(req, 500, { ok: false, error: "internal", detail: String((e as Error)?.message || e).slice(0, 300) });
  }
});
