// ──────────────────────────────────────────────────────────────
//  계획 댓글(planned comment) 저장소 — 2026-12-07
//
//  예약 업로드된 영상의 videoId 별로 "공개되면 채널 명의로 달 우리 댓글"을
//  미리 저장해 두고, studio-watch 가 공개를 감지하면 기본 문구 대신 그것을 단다.
//
//  · 저장 위치: GitHub Actions 변수 `PLANNED_COMMENTS` (JSON)
//      Supabase 테이블을 새로 만들려면 DDL 권한이 필요한데, 이 프로젝트의
//      배포용 PAT(sbp_…)는 Edge Functions·Secrets 범위만 있어 SQL 을 실행할 수 없다.
//      그래서 studio-watch 가 이미 쓰던 GitHub Actions 변수 저장 방식을 그대로 쓴다.
//      (변수 하나 48KB · 여기 항목은 14일만 남겨 크게 여유가 있다.)
//  · 쓰는 곳: studio-watch(등록·등록완료·고정완료 기록), youtube-team-api(업로드한 비서가 등록)
//  · 값은 JSON 한 덩어리라 동시 쓰기에는 약하다. 항목 수가 적고 호출이 드물어
//    읽고-고쳐-쓰기(read-modify-write)로 충분하다. 실패하면 다음 실행이 다시 시도한다.
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any

export type Dict = Record<string, any>;

const GH_TOKEN = (Deno.env.get("GH_PAT_PICKLE") || Deno.env.get("GH_WORKFLOW_PAT") || "").trim();
const GH_REPO = (Deno.env.get("TABLET_GH_REPO") || "tae2-sudo/pickle-meeting-room").trim();
const VAR_NAME = (Deno.env.get("PLANNED_COMMENTS_VAR") || "PLANNED_COMMENTS").trim();

const HTTP_TIMEOUT = 20_000;
const HOUR = 3600_000;
const KEEP_DAYS = 14;

export type PlanStatus = "planned" | "posted" | "pinned" | "skipped";

export type PlannedComment = {
  video_id: string;
  channel: string;
  text: string;
  status: PlanStatus;
  comment_id?: string | null;
  publish_at?: string | null;
  source?: string | null;
  attempts?: number;
  last_error?: string | null;
  created_at: string;
  updated_at: string;
  posted_at?: string | null;
  pinned_at?: string | null;
};

export type PlanStore = {
  v: number;
  updated_at: string | null;
  items: Record<string, PlannedComment>;
};

export function githubConfigured(): boolean {
  return !!GH_TOKEN;
}

function ghHeaders(): Dict {
  return {
    Authorization: `Bearer ${GH_TOKEN}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "Content-Type": "application/json",
    "User-Agent": "pickle-planned-comments",
  };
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

export function emptyStore(): PlanStore {
  return { v: 1, updated_at: null, items: {} };
}

function isPlan(x: any): x is PlannedComment {
  return !!x && typeof x === "object" && typeof x.video_id === "string" && typeof x.text === "string";
}

export async function loadStore(): Promise<PlanStore> {
  if (!GH_TOKEN) return emptyStore();
  try {
    const r = await timedFetch(
      `https://api.github.com/repos/${GH_REPO}/actions/variables/${encodeURIComponent(VAR_NAME)}`,
      { headers: ghHeaders() },
    );
    if (r.status === 404) return emptyStore();
    if (!r.ok) return emptyStore();
    const d = await r.json();
    const parsed = JSON.parse(String(d.value || "{}"));
    const items: Record<string, PlannedComment> = {};
    for (const [k, v] of Object.entries(parsed?.items || {})) {
      if (isPlan(v)) items[k] = v as PlannedComment;
    }
    return { v: 1, updated_at: parsed?.updated_at || null, items };
  } catch {
    return emptyStore();
  }
}

export async function saveStore(store: PlanStore): Promise<Dict> {
  if (!GH_TOKEN) return { ok: false, error: "no_github_token" };
  store.updated_at = new Date().toISOString();
  const value = JSON.stringify(store);
  const body = JSON.stringify({ name: VAR_NAME, value });
  const base = `https://api.github.com/repos/${GH_REPO}/actions/variables`;
  try {
    let r = await timedFetch(base, { method: "POST", headers: ghHeaders(), body });
    if (r.status === 201) return { ok: true, created: true, bytes: value.length };
    if (r.status !== 409) return { ok: false, error: `create_${r.status}`, bytes: value.length };
    r = await timedFetch(`${base}/${encodeURIComponent(VAR_NAME)}`, { method: "PATCH", headers: ghHeaders(), body });
    return { ok: r.ok || r.status === 204, error: r.ok ? undefined : `update_${r.status}`, bytes: value.length };
  } catch (e) {
    return { ok: false, error: String((e as Error)?.message || e).slice(0, 160) };
  }
}

/** 댓글 본문 비교용 정규화 — 공백·문장부호·이모지를 걷어낸다 */
export function normalizeText(s: unknown): string {
  return String(s ?? "")
    .replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}]/gu, "")
    .replace(/[^\p{L}\p{N} ]+/gu, " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

/** 같은 댓글인가 — 앞 40자를 견준다(뒤에 링크·말미를 덧붙여도 같은 댓글로 본다) */
export function sameComment(a: unknown, b: unknown): boolean {
  const na = normalizeText(a);
  const nb = normalizeText(b);
  if (!na || !nb) return false;
  const n = Math.min(40, na.length, nb.length);
  if (n < 12) return na === nb;
  return na.slice(0, n) === nb.slice(0, n);
}

/** 오래된 항목 정리 — 고정까지 끝났거나 14일 지난 것은 버린다 */
export function pruneStore(store: PlanStore, now = Date.now(), keepDays = KEEP_DAYS): string[] {
  const removed: string[] = [];
  const cut = now - keepDays * 24 * HOUR;
  for (const [k, p] of Object.entries(store.items)) {
    const t = Date.parse(p.updated_at || p.created_at || "") || 0;
    const old = t && t < cut;
    const done = p.status === "pinned" && t && t < now - 3 * 24 * HOUR;
    const skipped = p.status === "skipped" && t && t < now - 3 * 24 * HOUR;
    if (old || done || skipped) {
      delete store.items[k];
      removed.push(k);
    }
  }
  return removed;
}

/** 항목 하나를 등록/갱신하고 저장한다 (읽고-고쳐-쓰기) */
export async function upsertPlan(input: {
  video_id: string;
  channel: string;
  text: string;
  source?: string | null;
  publish_at?: string | null;
  status?: PlanStatus;
  replace?: boolean;
}): Promise<{ ok: boolean; item?: PlannedComment; store?: PlanStore; error?: string; saved?: Dict }> {
  const videoId = String(input.video_id || "").trim();
  const text = String(input.text || "").trim();
  const channel = String(input.channel || "").trim() || "kr";
  if (!videoId) return { ok: false, error: "video_id_required" };
  if (!text) return { ok: false, error: "text_required" };
  const store = await loadStore();
  const now = new Date().toISOString();
  const prev = store.items[videoId];
  if (prev && (prev.status === "posted" || prev.status === "pinned") && !input.replace) {
    return { ok: false, error: "already_posted", item: prev, store };
  }
  const item: PlannedComment = {
    video_id: videoId,
    channel,
    text: text.slice(0, 8_000),
    status: input.status || "planned",
    comment_id: null,
    publish_at: input.publish_at || null,
    source: input.source || null,
    attempts: 0,
    last_error: null,
    created_at: prev?.created_at || now,
    updated_at: now,
    posted_at: null,
    pinned_at: null,
  };
  store.items[videoId] = item;
  pruneStore(store);
  const saved = await saveStore(store);
  return { ok: !!saved.ok, item, store, error: saved.ok ? undefined : String(saved.error || "save_failed"), saved };
}
