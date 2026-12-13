// ──────────────────────────────────────────────────────────────
//  YouTube OAuth 쿼터 풀 (Supabase Edge Function 공용) — v2 (2026-12-06)
//
//  YouTube Data API·Analytics API 의 일일 쿼터는 "요청에 쓴 OAuth 클라이언트(=GCP 프로젝트)"에
//  과금된다. 그래서 프로젝트별 클라이언트/리프레시 토큰을 여러 벌 두고,
//  403 quotaExceeded / dailyLimitExceeded 를 받으면 **같은 요청을 다음 프로젝트 자격증명으로
//  다시 보낸다**. 이 파일 하나를 모든 Edge Function 이 import 한다.
//
//  · 채널 목록·토큰 시크릿 이름은 `_shared/channels.ts` 한 곳에서 온다.
//  · 순서: main → pool-B → pool-C → pool-D → pool-E (세트가 모두 설정된 것만)
//  · quotaExceeded 를 받은 세트는 그날 쿼터 리셋(17:00 KST = 08:00 UTC)까지 건너뛴다.
//    함수 인스턴스 메모리에만 남는다(다른 함수·다른 인스턴스는 각자 1회씩 확인).
//  · 토큰·시크릿 값은 로그·응답·오류 메시지에 남기지 않는다. label 만 노출.
//
//  ── 2026-12-13 · 공용 main 을 한 채널 전용으로 (P1) ──────────────────────
//  문제: 공용 클라이언트(YT_CLIENT_ID)의 `main` 세트를 5채널이 모두 첫 순서로 쓰고,
//  소진 기억이 인스턴스 메모리에만 있어 새 인스턴스마다 다시 main 을 쳤다. 그래서 main 10,000유닛이
//  오전~정오에 먼저 말라붙고, **main 하나에만 묶여 있던 방구석테레비(gt)** 가 그때부터 17:00 KST
//  리셋까지 조회·댓글 전부 403 이 됐다(12-12 07:38·12:06 gt 댓글 실패).
//  해결: `YT_MAIN_RESERVED_FOR`(기본 "gt")에 적힌 채널만 공용 main 세트를 쓴다. 나머지 채널은
//  pool-B~E 만 돌고, gt 는 다른 채널이 건드리지 않는 10,000유닛을 혼자 쓴다.
//    · 채널 전용 클라이언트가 있는 숏까뜨(YT_CLIENT_ID_SK)의 "main" 은 **공용 프로젝트가 아니므로**
//      예약 대상에서 빼지 않는다 — 대시보드의 `mine=true`·Analytics 가 그 클라이언트에 묶여 있다.
//    · 예약 때문에 그 채널의 세트가 0개가 되면(시크릿이 빠진 경우) main 을 그대로 남긴다(안전장치).
//    · `YT_MAIN_RESERVED_FOR=""` 로 두면 예약 없음(예전처럼 모든 채널이 main 부터).
//
//  환경변수 이름(실제 배포된 시크릿과 맞춘다)
//    공용 main 예약: YT_MAIN_RESERVED_FOR (선택 · 기본 "gt" · 쉼표로 여러 채널 · ""=예약 없음)
//    주력 클라이언트: 채널 전용(YT_CLIENT_ID_SK …) 이 있으면 그것, 없으면 YT_CLIENT_ID
//    주력 토큰:      채널의 refreshEnv / refreshEnvLegacy (channels.ts)
//    풀 클라이언트:  YT_POOL_<B|C|D|E>_CLIENT_ID / _CLIENT_SECRET
//                    (없으면 2026-12-03 레거시 이름 YT_CLIENT_ID_P2~P5 / YT_CLIENT_SECRET_P2~P5)
//    풀 토큰:        YT_POOL_<L>_REFRESH_TOKEN_<KR|JP|SHORTKKATTE|SK|RESCENEWS|RS|GT>
//                    (없으면 레거시 이름 YT_REFRESH_TOKEN_<SUFFIX>_P2~P5)
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any

import { CHANNELS, channelByKey, channelByTeamKey } from "./channels.ts";
import type { ChannelDef, ChannelKey } from "./channels.ts";

export const DATA_API = "https://www.googleapis.com/youtube/v3";
export const ANALYTICS_API = "https://youtubeanalytics.googleapis.com/v2";
export const UPLOAD_API = "https://www.googleapis.com/upload/youtube/v3";
export const TOKEN_URL = "https://oauth2.googleapis.com/token";

export type Dict = Record<string, any>;
export type EnvMap = Record<string, string | undefined>;

/** 풀 한 세트 = 클라이언트 + 그 클라이언트로 발급된 채널 리프레시 토큰 */
export type YtSet = {
  /** "main" | "pool-B" … — 로그·응답에 쓰는 이름(값 아님) */
  label: string;
  channelKey: ChannelKey;
  channelLabel: string;
  channelId: string;
  clientId: string;
  clientSecret: string;
  refreshToken: string;
};

export type YtCallResult = {
  status: number;
  body: Dict;
  headers: Headers;
  /** 실제로 응답한 세트 label (자격증명이 없어 못 보냈으면 null) */
  label: string | null;
  /** 시도한 세트 label 순서 */
  tried: string[];
  /** Google 오류 요약(quotaExceeded: …). 성공이면 빈 문자열 */
  errorText: string;
};

type Deps = {
  env: EnvMap;
  fetch: typeof fetch;
  now: () => number;
};

const POOL_LETTERS = ["B", "C", "D", "E"] as const;
/** 2026-12-03 에 이미 발급된 레거시 시크릿 접미사 */
const LEGACY_SUFFIX: Record<string, string> = { B: "P2", C: "P3", D: "P4", E: "P5" };
/** 채널별 토큰 시크릿 접미사 후보(우선순위) */
const TOKEN_SUFFIXES: Record<ChannelKey, string[]> = {
  kr: ["KR"],
  jp: ["JP"],
  sk: ["SHORTKKATTE", "SK"],
  rs: ["RESCENEWS", "RS"],
  gt: ["GT"],
};
/** 화면·함수가 쓰는 옛 키 */
const CHANNEL_ALIASES: Record<string, ChannelKey> = {
  resc: "rs",
  rescenews: "rs",
  shortkkatte: "sk",
  shortkkatte_channel: "sk",
  korean: "kr",
  xgoback: "jp",
};

const QUOTA_RE = /quotaExceeded|dailyLimitExceeded/i;
const RATE_RE = /rateLimitExceeded|userRateLimitExceeded/i;
const AUTH_RE = /invalid_grant|unauthorized_client|invalid_client|invalidCredentials|authError/i;

/** 세트 하나의 상태(메모리) */
type SetState = {
  /** 이 시각까지는 건너뛴다 */
  until: number;
  /** 마지막으로 실패한 이유 구분 */
  reason?: "quota" | "rate" | "auth";
};

function isQuotaStatus(status: number, body: Dict): boolean {
  if (status !== 403) return false;
  return QUOTA_RE.test(errorTextOf(body)) || /quota/i.test(String(body?.error?.status || ""));
}

function isRateStatus(status: number, body: Dict): boolean {
  if (status === 429) return true;
  return status === 403 && RATE_RE.test(errorTextOf(body));
}

/** Google 오류 본문 → "reason: message" (토큰·키 값은 지운다) */
export function errorTextOf(body: Dict | null | undefined): string {
  const e = body?.error;
  if (!e) {
    if (body?.message) return String(body.message).slice(0, 300);
    return "";
  }
  if (typeof e === "string") return e.slice(0, 300);
  const reason = e?.errors?.[0]?.reason || e?.status || "";
  const message = e?.message || "";
  return scrubSecrets(`${reason}${reason && message ? ": " : ""}${message}`).slice(0, 300);
}

/** 세트를 바꿔 다시 시도할 만한 오류인가(쿼터·토큰·소유자 불일치) */
export function isRotatableError(text: string): boolean {
  return /quotaExceeded|dailyLimitExceeded|rateLimitExceeded|userRateLimitExceeded|invalid_grant|unauthorized_client|invalid_client|invalidCredentials|authError|액세스 토큰|토큰 주인이|리프레시 토큰|시크릿이 없/i
    .test(String(text || ""));
}

/** 혹시 섞일 수 있는 키·토큰 문자열을 응답에서 지운다 */
export function scrubSecrets(text: string): string {
  return String(text || "")
    .replace(/AIza[0-9A-Za-z\-_]{20,}/g, "***")
    .replace(/ya29\.[0-9A-Za-z\-_.]+/g, "***")
    .replace(/1\/\/[0-9A-Za-z\-_.]{20,}/g, "***")
    .replace(/GOCSPX-[0-9A-Za-z\-_]+/g, "***");
}

/** 일일 쿼터 리셋: 태평양시 자정 = 한국 17:00 = UTC 08:00 */
export function nextQuotaResetMs(now = Date.now()): number {
  const d = new Date(now);
  const reset = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 8, 0, 0);
  return reset > now ? reset : reset + 86_400_000;
}

function firstNonEmpty(env: EnvMap, names: string[]): string {
  for (const n of names) {
    const v = (env[n] || "").trim();
    if (v) return v;
  }
  return "";
}

/** 함수·화면이 쓰는 채널 키("kr" · "shortkkatte" · "resc" · "@xgoback" · 채널 ID) 해석 */
export function resolveChannel(input: unknown): ChannelDef | null {
  const raw = String(input ?? "").trim();
  if (!raw) return null;
  const lower = raw.toLowerCase().replace(/^@/, "");
  const alias = CHANNEL_ALIASES[lower];
  if (alias) return channelByKey(alias);
  const byKey = channelByKey(lower);
  if (byKey) return byKey;
  const byTeam = channelByTeamKey(lower);
  if (byTeam) return byTeam;
  return CHANNELS.find((c) => c.youtubeId.toLowerCase() === lower) || null;
}

/** 모든 채널 key 목록("kr · jp · sk · rs · gt") */
export function channelKeysText(): string {
  return CHANNELS.map((c) => c.key).join(" · ");
}

/**
 * 공용 main(YT_CLIENT_ID 프로젝트)을 전용으로 쓰는 채널 목록.
 * 시크릿 `YT_MAIN_RESERVED_FOR` 가 없으면 "gt" — 방구석테레비 몫을 떼어 둔다.
 * (쉼표로 여러 채널, 빈 값이면 예약 없음)
 */
export function mainReservedFor(env: EnvMap): string[] {
  const raw = env["YT_MAIN_RESERVED_FOR"] === undefined ? "gt" : String(env["YT_MAIN_RESERVED_FOR"]);
  return raw.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
}

/** 세트 순서대로 만들기 — 시크릿이 다 있는 것만 */
export function credentialSets(channel: string | ChannelDef, env: EnvMap): YtSet[] {
  const ch = typeof channel === "string" ? resolveChannel(channel) : channel;
  if (!ch) return [];
  const sets: YtSet[] = [];
  const seen = new Set<string>();
  const push = (s: YtSet) => {
    const id = `${s.clientId}|${s.refreshToken}`;
    if (seen.has(id)) return;
    seen.add(id);
    sets.push(s);
  };

  // 주력 — 채널 전용 클라이언트가 있으면 그것(숏까뜨), 없으면 전역 클라이언트
  const ownId = ch.clientEnv ? (env[ch.clientEnv.id] || "").trim() : "";
  const ownSecret = ch.clientEnv ? (env[ch.clientEnv.secret] || "").trim() : "";
  const mainId = ownId || (env["YT_CLIENT_ID"] || "").trim();
  const mainSecret = ownSecret || (env["YT_CLIENT_SECRET"] || "").trim();
  const mainToken = firstNonEmpty(env, [ch.refreshEnv, ...(ch.refreshEnvLegacy || [])]);
  if (mainId && mainSecret && mainToken) {
    push({
      label: "main",
      channelKey: ch.key,
      channelLabel: ch.label,
      channelId: ch.youtubeId,
      clientId: mainId,
      clientSecret: mainSecret,
      refreshToken: mainToken,
    });
  }

  // 여분 풀 B~E (새 이름 → 레거시 이름)
  const suffixes = TOKEN_SUFFIXES[ch.key] || [ch.key.toUpperCase()];
  for (const letter of POOL_LETTERS) {
    const legacy = LEGACY_SUFFIX[letter];
    const clientId = firstNonEmpty(env, [`YT_POOL_${letter}_CLIENT_ID`, `YT_CLIENT_ID_${legacy}`]);
    const clientSecret = firstNonEmpty(env, [`YT_POOL_${letter}_CLIENT_SECRET`, `YT_CLIENT_SECRET_${legacy}`]);
    if (!clientId || !clientSecret) continue;
    const tokenNames: string[] = [];
    for (const s of suffixes) {
      tokenNames.push(`YT_POOL_${letter}_REFRESH_TOKEN_${s}`, `YT_REFRESH_TOKEN_${s}_${legacy}`);
    }
    const refreshToken = firstNonEmpty(env, tokenNames);
    if (!refreshToken) continue;
    push({
      label: `pool-${letter}`,
      channelKey: ch.key,
      channelLabel: ch.label,
      channelId: ch.youtubeId,
      clientId,
      clientSecret,
      refreshToken,
    });
  }

  // 공용 main 은 예약된 채널만 — 다른 채널은 pool-B~E 로만 돈다.
  // 채널 전용 클라이언트(ownId)를 쓰는 채널의 "main" 은 공용 프로젝트가 아니므로 건드리지 않는다.
  const reserved = mainReservedFor(env);
  const mainIsShared = !ownId && !ownSecret;
  if (mainIsShared && reserved.length && !reserved.includes(ch.key)) {
    const withoutMain = sets.filter((s) => s.label !== "main");
    if (withoutMain.length) return withoutMain;   // main 이 유일한 세트면 안전하게 그대로 둔다
  }
  return sets;
}

/** 채널별 풀 구성 상태(값 없이 이름만) — youtube-team-api diag 용 */
export function poolDiag(env: EnvMap): Dict[] {
  return POOL_LETTERS.map((letter) => {
    const legacy = LEGACY_SUFFIX[letter];
    const newClient = (env[`YT_POOL_${letter}_CLIENT_ID`] || "").trim() !== "";
    const oldClient = (env[`YT_CLIENT_ID_${legacy}`] || "").trim() !== "";
    const tokens: string[] = [];
    for (const ch of CHANNELS) {
      const suffixes = TOKEN_SUFFIXES[ch.key] || [];
      const hit = suffixes.some((s) =>
        ((env[`YT_POOL_${letter}_REFRESH_TOKEN_${s}`] || "") + (env[`YT_REFRESH_TOKEN_${s}_${legacy}`] || "")).trim() !== ""
      );
      if (hit) tokens.push(suffixes[0]);
    }
    return {
      pool: letter,
      source: newClient ? `YT_POOL_${letter}` : (oldClient ? `YT_*_${legacy}` : null),
      client: newClient || oldClient,
      tokens,
    };
  });
}

/** 채널 하나에 설정된 세트 수(진단용) */
export function channelSetLabels(channel: string | ChannelDef, env: EnvMap): string[] {
  return credentialSets(channel, env).map((s) => s.label);
}

// ────────────────────────────── 풀 본체 ──────────────────────────────
export class YtQuotaPool {
  private env: EnvMap;
  private doFetch: typeof fetch;
  private now: () => number;
  private state = new Map<string, SetState>();          // "channel|label"
  private tokens = new Map<string, { token: string; exp: number }>();
  private preferred = new Map<string, string>();        // channel → 마지막 성공 label

  constructor(deps: Partial<Deps> = {}) {
    this.env = deps.env || Deno.env.toObject();
    this.doFetch = deps.fetch || ((...args: Parameters<typeof fetch>) => fetch(...args));
    this.now = deps.now || (() => Date.now());
  }

  /** 이 채널의 세트 목록 */
  sets(channel: string | ChannelDef): YtSet[] {
    return credentialSets(channel, this.env);
  }

  /** 마지막 성공 세트 label (없으면 null) */
  preferredLabel(channel: string | ChannelDef): string | null {
    const ch = typeof channel === "string" ? resolveChannel(channel) : channel;
    return ch ? (this.preferred.get(ch.key) || null) : null;
  }

  /** 세트 상태 요약(값 없이) — 진단·검증용 */
  snapshot(channel: string | ChannelDef): Dict {
    const ch = typeof channel === "string" ? resolveChannel(channel) : channel;
    if (!ch) return { channel: null, sets: [] };
    return {
      channel: ch.key,
      preferred: this.preferred.get(ch.key) || null,
      sets: this.sets(ch).map((s) => {
        const st = this.state.get(`${ch.key}|${s.label}`);
        return {
          label: s.label,
          skippedUntil: st && st.until > this.now() ? new Date(st.until).toISOString() : null,
          reason: st?.reason || null,
        };
      }),
    };
  }

  private key(ch: ChannelDef, label: string): string {
    return `${ch.key}|${label}`;
  }

  private skipped(ch: ChannelDef, label: string): boolean {
    const st = this.state.get(this.key(ch, label));
    if (!st) return false;
    if (st.until > this.now()) return true;
    this.state.delete(this.key(ch, label));
    return false;
  }

  /** 다른 함수 코드가 세트를 직접 돌릴 때: 이 세트를 지금 건너뛰어야 하나 */
  isSkipped(channel: string | ChannelDef, label: string): boolean {
    const ch = typeof channel === "string" ? resolveChannel(channel) : channel;
    return ch ? this.skipped(ch, label) : true;
  }

  /** 다른 함수 코드가 세트를 직접 돌릴 때: 성공 표시 */
  markSetOk(channel: string | ChannelDef, label: string): void {
    const ch = typeof channel === "string" ? resolveChannel(channel) : channel;
    if (ch) this.markOk(ch, label);
  }

  /** 다른 함수 코드가 세트를 직접 돌릴 때: 일일 쿼터 소진 표시 */
  markSetQuota(channel: string | ChannelDef, label: string): void {
    const ch = typeof channel === "string" ? resolveChannel(channel) : channel;
    if (ch) this.markQuota(ch, label);
  }

  /** 다른 함수 코드가 세트를 직접 돌릴 때: 인증 실패 표시 */
  markSetAuth(channel: string | ChannelDef, label: string): void {
    const ch = typeof channel === "string" ? resolveChannel(channel) : channel;
    if (ch) this.markAuth(ch, label);
  }

  markOk(ch: ChannelDef, label: string): void {
    this.state.delete(this.key(ch, label));
    this.preferred.set(ch.key, label);
  }

  private markQuota(ch: ChannelDef, label: string): void {
    // 일일 쿼터 소진 — 리셋(17:00 KST)까지 건너뛴다
    this.state.set(this.key(ch, label), { until: nextQuotaResetMs(this.now()), reason: "quota" });
    if (this.preferred.get(ch.key) === label) this.preferred.delete(ch.key);
  }

  private markRate(ch: ChannelDef, label: string): void {
    // 분당 한도·일시 제한 — 5분 뒤 다시 시도
    this.state.set(this.key(ch, label), { until: this.now() + 5 * 60_000, reason: "rate" });
  }

  private markAuth(ch: ChannelDef, label: string): void {
    // 토큰 교환 실패(invalid_grant 등) — 30분 뒤 다시 본다(재승인 전이면 계속 실패)
    this.state.set(this.key(ch, label), { until: this.now() + 30 * 60_000, reason: "auth" });
    if (this.preferred.get(ch.key) === label) this.preferred.delete(ch.key);
  }

  /** 액세스 토큰(만료 60초 전까지 캐시). 실패하면 토큰 값을 담지 않은 오류를 던진다. */
  async accessToken(set: YtSet): Promise<string> {
    const cacheKey = `${set.label}|${set.clientId}|${set.refreshToken.slice(0, 10)}`;
    const hit = this.tokens.get(cacheKey);
    if (hit && hit.exp > this.now() + 60_000) return hit.token;

    const form = new URLSearchParams({
      client_id: set.clientId,
      client_secret: set.clientSecret,
      refresh_token: set.refreshToken,
      grant_type: "refresh_token",
    });
    const res = await this.doFetch(TOKEN_URL, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    });
    const body: Dict = await res.json().catch(() => ({}));
    if (!res.ok || !body?.access_token) {
      const reason = String(body?.error || `HTTP ${res.status}`);
      throw new Error(`${set.channelLabel} [${set.label}] 액세스 토큰 발급 실패 — ${scrubSecrets(reason)}`);
    }
    const ttl = Math.max(60, (Number(body.expires_in) || 3600) - 60);
    this.tokens.set(cacheKey, { token: String(body.access_token), exp: this.now() + ttl * 1000 });
    return String(body.access_token);
  }

  /**
   * 공개 데이터만 빌려 읽을 때 쓸 토큰 시크릿 이름.
   * 주력 세트는 그대로(예: YT_REFRESH_TOKEN_KR), 풀 세트는 같은 풀의 토큰으로 바꾼다
   * (예: pool-B → YT_POOL_B_REFRESH_TOKEN_KR 또는 레거시 YT_REFRESH_TOKEN_KR_P2).
   * 다른 클라이언트로 발급된 토큰을 쓰면 invalid_client 가 나므로 짝을 반드시 맞춘다.
   */
  publicEnvFor(set: YtSet, primaryEnv: string): string | null {
    if (!primaryEnv) return null;
    const m = /^pool-([B-E])$/.exec(set.label);
    // YT_REFRESH_TOKEN_KR → YT_POOL_B_REFRESH_TOKEN_KR / YT_REFRESH_TOKEN_KR_P2
    const bare = primaryEnv.replace(/^YT_/, "");
    const names = m
      ? [`YT_POOL_${m[1]}_${bare}`, `${primaryEnv}_${LEGACY_SUFFIX[m[1]]}`]
      : [primaryEnv];
    for (const n of names) if ((this.env[n] || "").trim()) return n;
    return null;
  }

  /** 공개 데이터 빌려 읽기용 액세스 토큰(없으면 오류) */
  async borrowedAccessToken(set: YtSet, primaryEnv: string, label: string): Promise<string> {
    const envName = this.publicEnvFor(set, primaryEnv);
    if (!envName) throw new Error(`${primaryEnv} 시크릿이 없습니다.`);
    return await this.accessTokenOf({
      clientId: set.clientId,
      clientSecret: set.clientSecret,
      refreshToken: (this.env[envName] || "").trim(),
      label,
    });
  }

  /** 미리 정해둔 자격증명(다른 채널 토큰 빌려 읽기 등)으로 액세스 토큰만 받기 */
  async accessTokenOf(opts: {
    clientId: string;
    clientSecret: string;
    refreshToken: string;
    label?: string;
  }): Promise<string> {
    return await this.accessToken({
      label: opts.label || "borrowed",
      channelKey: "kr",
      channelLabel: opts.label || "borrowed",
      channelId: "",
      clientId: opts.clientId,
      clientSecret: opts.clientSecret,
      refreshToken: opts.refreshToken,
    });
  }

  /**
   * YouTube 호출 1건 — 세트를 순서대로 시도하고 쿼터·인증 오류면 다음 세트로 넘어간다.
   * 마지막 성공 세트를 채널별로 기억해 다음 호출에서 먼저 쓴다.
   */
  async call(channel: string | ChannelDef, opts: {
    path?: string;
    url?: string;
    base?: string;
    method?: string;
    query?: Dict;
    body?: unknown;
    rawBody?: boolean;
    headers?: Dict;
    timeoutMs?: number;
    /** 429·5xx 재시도 횟수(같은 세트) — 기본 1 */
    retryTransient?: number;
  }): Promise<YtCallResult> {
    const ch = typeof channel === "string" ? resolveChannel(channel) : channel;
    const tried: string[] = [];
    const empty = new Headers();
    if (!ch) {
      return { status: 0, body: { error: { message: `알 수 없는 채널: ${String(channel)}` } }, headers: empty, label: null, tried, errorText: "unknown_channel" };
    }
    const sets = this.sets(ch);
    if (!sets.length) {
      return {
        status: 0,
        body: { error: { message: `${ch.label} YouTube OAuth 시크릿이 없습니다.` } },
        headers: empty,
        label: null,
        tried,
        errorText: "no_credentials",
      };
    }

    const preferred = this.preferredLabel(ch);
    const ordered = preferred
      ? [...sets.filter((s) => s.label === preferred), ...sets.filter((s) => s.label !== preferred)]
      : sets;

    let last: YtCallResult | null = null;
    for (const set of ordered) {
      if (this.skipped(ch, set.label)) continue;
      tried.push(set.label);
      let token: string;
      try {
        token = await this.accessToken(set);
      } catch (e) {
        this.markAuth(ch, set.label);
        last = {
          status: 0,
          body: { error: { message: (e as Error).message } },
          headers: empty,
          label: set.label,
          tried,
          errorText: quarantine((e as Error).message),
        };
        continue;
      }

      const retry = opts.retryTransient ?? 1;
      let res: { status: number; body: Dict; headers: Headers; errorText: string } | null = null;
      for (let attempt = 0; attempt <= retry; attempt++) {
        res = await this.once(token, ch, opts);
        if (!(res.status === 429 || res.status >= 500) || attempt === retry) break;
        await sleep(400 * (attempt + 1));
      }
      const out: YtCallResult = { ...(res as NonNullable<typeof res>), label: set.label, tried };

      if (isQuotaStatus(out.status, out.body)) {
        this.markQuota(ch, set.label);
        last = out;
        continue;
      }
      if (isRateStatus(out.status, out.body)) {
        this.markRate(ch, set.label);
        last = out;
        continue;
      }
      if (out.status === 401 || AUTH_RE.test(out.errorText)) {
        // 만료·무효 토큰이면 다음 세트로 (영상 단위 오류는 여기 해당하지 않는다)
        this.markAuth(ch, set.label);
        last = out;
        continue;
      }
      this.markOk(ch, set.label);
      return out;
    }

    if (last) return last;
    return {
      status: 403,
      body: { error: { message: "사용 가능한 인증 세트가 없습니다(모두 소진·실패)." } },
      headers: empty,
      label: null,
      tried,
      errorText: "no_usable_credentials",
    };
  }

  /** 한 세트로 실제 요청 1회 */
  private async once(
    token: string,
    ch: ChannelDef,
    opts: {
      path?: string;
      url?: string;
      base?: string;
      method?: string;
      query?: Dict;
      body?: unknown;
      rawBody?: boolean;
      headers?: Dict;
      timeoutMs?: number;
    },
  ): Promise<{ status: number; body: Dict; headers: Headers; errorText: string }> {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(opts.query || {})) {
      if (v === undefined || v === null || v === "") continue;
      q.set(k, String(v));
    }
    const base = opts.base || DATA_API;
    const url = opts.url || `${base}${opts.path || ""}${q.toString() ? `?${q}` : ""}`;
    const hasBody = opts.body !== undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), opts.timeoutMs ?? 20_000);
    try {
      const res = await this.doFetch(url, {
        method: opts.method || "GET",
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/json",
          ...(hasBody && !opts.rawBody ? { "Content-Type": "application/json; charset=UTF-8" } : {}),
          ...(opts.headers || {}),
        },
        body: hasBody ? (opts.rawBody ? (opts.body as BodyInit) : JSON.stringify(opts.body)) : undefined,
        signal: ctrl.signal,
      });
      const text = await res.text();
      let body: Dict = {};
      try {
        body = text ? JSON.parse(text) : {};
      } catch {
        body = { raw: text.slice(0, 300) };
      }
      return {
        status: res.status,
        body,
        headers: res.headers,
        errorText: res.ok ? "" : errorTextOf(body),
      };
    } catch (e) {
      return {
        status: 0,
        body: { error: { message: (e as Error).message || "network_error" } },
        headers: new Headers(),
        errorText: scrubSecrets((e as Error).message || "network_error"),
      };
    } finally {
      clearTimeout(timer);
    }
  }

  /** upload/captions 처럼 요청 형태(바이너리 본문·헤더)를 직접 만들어야 하는 호출용 */
  async rawCall(
    channel: string | ChannelDef,
    opts: { url: string; buildInit: (token: string) => RequestInit; timeoutMs?: number },
  ): Promise<YtCallResult> {
    const ch = typeof channel === "string" ? resolveChannel(channel) : channel;
    const tried: string[] = [];
    const empty = new Headers();
    if (!ch) {
      return { status: 0, body: { error: { message: `알 수 없는 채널: ${String(channel)}` } }, headers: empty, label: null, tried, errorText: "unknown_channel" };
    }
    const sets = this.sets(ch);
    if (!sets.length) {
      return { status: 0, body: { error: { message: `${ch.label} YouTube OAuth 시크릿이 없습니다.` } }, headers: empty, label: null, tried, errorText: "no_credentials" };
    }
    const preferred = this.preferredLabel(ch);
    const ordered = preferred
      ? [...sets.filter((s) => s.label === preferred), ...sets.filter((s) => s.label !== preferred)]
      : sets;

    let last: YtCallResult | null = null;
    for (const set of ordered) {
      if (this.skipped(ch, set.label)) continue;
      tried.push(set.label);
      let token: string;
      try {
        token = await this.accessToken(set);
      } catch (e) {
        this.markAuth(ch, set.label);
        last = { status: 0, body: { error: { message: (e as Error).message } }, headers: empty, label: set.label, tried, errorText: quarantine((e as Error).message) };
        continue;
      }
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), opts.timeoutMs ?? 45_000);
      try {
        const init = opts.buildInit(token);
        const res = await this.doFetch(opts.url, { ...init, signal: ctrl.signal });
        const text = await res.text();
        let body: Dict = {};
        try {
          body = text ? JSON.parse(text) : {};
        } catch {
          body = { raw: text.slice(0, 300) };
        }
        const out: YtCallResult = { status: res.status, body, headers: res.headers, label: set.label, tried, errorText: res.ok ? "" : errorTextOf(body) };
        if (isQuotaStatus(out.status, out.body)) { this.markQuota(ch, set.label); last = out; continue; }
        if (isRateStatus(out.status, out.body)) { this.markRate(ch, set.label); last = out; continue; }
        if (out.status === 401 || AUTH_RE.test(out.errorText)) { this.markAuth(ch, set.label); last = out; continue; }
        this.markOk(ch, set.label);
        return out;
      } catch (e) {
        last = { status: 0, body: { error: { message: (e as Error).message } }, headers: empty, label: set.label, tried, errorText: scrubSecrets((e as Error).message) };
        continue;
      } finally {
        clearTimeout(timer);
      }
    }
    return last || { status: 403, body: { error: { message: "사용 가능한 인증 세트가 없습니다(모두 소진·실패)." } }, headers: empty, label: null, tried, errorText: "no_usable_credentials" };
  }

}

function quarantine(message: string): string {
  return scrubSecrets(message).slice(0, 300);
}

function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

/** 기본 풀 인스턴스 — 각 Edge Function 이 그대로 import 해 쓴다 */
export const ytPool = new YtQuotaPool();

/** 편의 함수: 풀 기본 인스턴스로 호출 */
export function ytCall(
  channel: string | ChannelDef,
  opts: Parameters<YtQuotaPool["call"]>[1],
): Promise<YtCallResult> {
  return ytPool.call(channel, opts);
}

/** Data API path 호출 */
export function ytData(
  channel: string | ChannelDef,
  path: string,
  query?: Dict,
  extra: Partial<Parameters<YtQuotaPool["call"]>[1]> = {},
): Promise<YtCallResult> {
  return ytPool.call(channel, { ...extra, path, query, base: DATA_API });
}

/** Analytics API path 호출 — 같은 풀을 쓰되 base 만 다르다 */
export function ytAnalytics(
  channel: string | ChannelDef,
  path: string,
  query?: Dict,
  extra: Partial<Parameters<YtQuotaPool["call"]>[1]> = {},
): Promise<YtCallResult> {
  return ytPool.call(channel, { ...extra, path, query, base: ANALYTICS_API });
}

/** 바이너리·multipart 처럼 요청을 직접 만드는 호출(업로드 세션·자막 등록) */
export function ytRaw(
  channel: string | ChannelDef,
  opts: { url: string; buildInit: (token: string) => RequestInit; timeoutMs?: number },
): Promise<YtCallResult> {
  return ytPool.rawCall(channel, opts);
}
