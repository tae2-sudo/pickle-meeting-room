// ──────────────────────────────────────────────────────────────
//  YouTube OAuth 쿼터 풀 (Supabase Edge Function 공용)
//
//  YouTube Data API 쿼터는 "요청에 쓴 OAuth 클라이언트(=GCP 프로젝트)"에 과금된다.
//  그래서 프로젝트별 클라이언트/리프레시 토큰을 여러 벌 두고,
//  403 quotaExceeded / 429 가 나면 다음 프로젝트 자격증명으로 넘겨 재시도한다.
//
//  환경변수 규칙
//    풀1: YT_CLIENT_ID / YT_CLIENT_SECRET
//    풀2~5: YT_CLIENT_ID_P2 / YT_CLIENT_SECRET_P2 … YT_CLIENT_ID_P5 / YT_CLIENT_SECRET_P5
//    토큰:  YT_REFRESH_TOKEN_JP, YT_REFRESH_TOKEN_JP_P2, … (풀 접미사로만 짝을 맞춘다)
//    채널 전용 클라이언트(숏까뜨 등): ChannelSpec.clientIdEnv/clientSecretEnv
//
//  · 토큰/시크릿은 로그·응답에 남기지 않는다. label 만 노출.
//  · 풀이 하나도 없으면 어떤 env 가 필요한지 담아 던진다.
//  (2026-12-03 · 초안은 무료 AI(Gemini/OpenRouter) 팀장 생성본, 수지 검수·수정)
// ──────────────────────────────────────────────────────────────
// deno-lint-ignore-file no-explicit-any

export type PoolEnv = Record<string, string | undefined>;

export type ChannelSpec = {
  key: string;
  tokenEnvs: string[];
  clientIdEnv?: string;
  clientSecretEnv?: string;
};

export type Credential = {
  label: string;
  clientId: string;
  clientSecret: string;
  refreshToken: string;
};

const POOL_SUFFIX = ["", "_P2", "_P3", "_P4", "_P5"] as const;
const TOKEN_URL = "https://oauth2.googleapis.com/token";
const QUOTA_TTL_MS = 30 * 60 * 1000; // 쿼터 소진 표시는 30분 뒤 스스로 풀린다

export class MissingEnvError extends Error {
  missing: string[];
  constructor(missing: string[]) {
    super(`YouTube OAuth 환경변수가 없습니다: ${missing.join(", ")}`);
    this.name = "MissingEnvError";
    this.missing = missing;
  }
}

/** 403 quotaExceeded / 429 류인지 */
export function isQuotaError(status: number, body: any): boolean {
  if (status === 429) return true;
  if (status !== 403) return false;
  const err = body?.error;
  const reasons: string[] = [];
  if (Array.isArray(err?.errors)) for (const e of err.errors) if (e?.reason) reasons.push(String(e.reason));
  if (err?.status) reasons.push(String(err.status));
  if (err?.message) reasons.push(String(err.message));
  return /quotaExceeded|dailyLimitExceeded|rateLimitExceeded|userRateLimitExceeded/i.test(reasons.join(" "));
}

type ChannelState = {
  creds: Credential[];
  cursor: number;
  preferred: string | null;
  quotaUntil: Map<string, number>;
};

function firstNonEmpty(env: PoolEnv, names: string[]): string {
  for (const n of names) {
    const v = (env[n] || "").trim();
    if (v) return v;
  }
  return "";
}

export class YtCredentialPool {
  private env: PoolEnv;
  private channels = new Map<string, ChannelState>();
  private tokens = new Map<string, { token: string; exp: number }>();

  constructor(channels: ChannelSpec[], env: PoolEnv = Deno.env.toObject()) {
    this.env = env;
    const missing: string[] = [];
    for (const ch of channels) {
      const state = this.build(ch, missing);
      this.channels.set(ch.key, state);
    }
    if (missing.length && [...this.channels.values()].every((s) => s.creds.length === 0)) {
      throw new MissingEnvError(missing);
    }
  }

  private build(ch: ChannelSpec, missing: string[]): ChannelState {
    const creds: Credential[] = [];
    const seen = new Set<string>();

    const push = (c: Credential) => {
      const id = `${c.clientId}|${c.refreshToken}`;
      if (seen.has(id)) return;
      seen.add(id);
      creds.push(c);
    };

    // 1) 채널 전용 클라이언트(예: 숏까뜨 google-oauth-desktop) — 맨 앞
    if (ch.clientIdEnv && ch.clientSecretEnv) {
      const cid = (this.env[ch.clientIdEnv] || "").trim();
      const csec = (this.env[ch.clientSecretEnv] || "").trim();
      if (cid && csec) {
        const rt = firstNonEmpty(this.env, ch.tokenEnvs);
        if (rt) push({ label: `OWN:${ch.clientIdEnv}`, clientId: cid, clientSecret: csec, refreshToken: rt });
        else missing.push(ch.tokenEnvs[0]);
      } else {
        if ((this.env[ch.clientIdEnv] || "").trim() === "") missing.push(ch.clientIdEnv);
        if ((this.env[ch.clientSecretEnv] || "").trim() === "") missing.push(ch.clientSecretEnv);
      }
    }

    // 2) 공용 풀 1~5 — 같은 접미사끼리만 짝을 맞춘다(다른 클라이언트로 만든 토큰은 invalid_grant).
    for (let i = 0; i < POOL_SUFFIX.length; i++) {
      const suffix = POOL_SUFFIX[i];
      const idEnv = `YT_CLIENT_ID${suffix}`;
      const secEnv = `YT_CLIENT_SECRET${suffix}`;
      const cid = (this.env[idEnv] || "").trim();
      const csec = (this.env[secEnv] || "").trim();
      if (!cid || !csec) continue;
      const tokenEnvs = ch.tokenEnvs.map((n) => `${n}${suffix}`);
      const rt = firstNonEmpty(this.env, tokenEnvs);
      if (!rt) {
        // 이 풀에는 이 채널 토큰이 아직 없다 — 정상적인 미구성 상태
        continue;
      }
      push({ label: `P${i + 1}:${idEnv}`, clientId: cid, clientSecret: csec, refreshToken: rt });
    }

    return { creds, cursor: 0, preferred: null, quotaUntil: new Map() };
  }

  private state(key: string): ChannelState {
    const s = this.channels.get(key);
    if (!s) throw new Error(`알 수 없는 채널 키: ${key}`);
    return s;
  }

  private expired(state: ChannelState, label: string): boolean {
    const until = state.quotaUntil.get(label);
    if (!until) return false;
    if (until > Date.now()) return true;
    state.quotaUntil.delete(label);
    return false;
  }

  /** 이 채널이 실제로 쓸 수 있는 자격증명 목록(설정된 것만) */
  list(key: string): Credential[] {
    return [...this.state(key).creds];
  }

  /** 다음 자격증명. 마지막 성공(preserved) → 커서 순서. 전부 소진이면 표시를 풀고 처음부터. */
  next(key: string): Credential | null {
    const s = this.state(key);
    if (!s.creds.length) return null;
    const usable = s.creds.filter((c) => !this.expired(s, c.label));
    if (!usable.length) {
      s.quotaUntil.clear();
      s.cursor = 0;
      return s.creds[0];
    }
    if (s.preferred) {
      const p = usable.find((c) => c.label === s.preferred);
      if (p) return p;
    }
    for (let i = 0; i < s.creds.length; i++) {
      const idx = (s.cursor + i) % s.creds.length;
      const c = s.creds[idx];
      if (!usable.includes(c)) continue;
      s.cursor = idx;
      return c;
    }
    return usable[0];
  }

  markOk(key: string, label: string): void {
    const s = this.state(key);
    s.quotaUntil.delete(label);
    s.preferred = label;
    const idx = s.creds.findIndex((c) => c.label === label);
    if (idx >= 0) s.cursor = idx;
  }

  markQuota(key: string, label: string): void {
    const s = this.state(key);
    s.quotaUntil.set(label, Date.now() + QUOTA_TTL_MS);
    if (s.preferred === label) s.preferred = null;
    const idx = s.creds.findIndex((c) => c.label === label);
    if (idx >= 0) s.cursor = (idx + 1) % Math.max(1, s.creds.length);
  }

  /** 액세스 토큰(캐시: 만료 60초 전까지 재사용) */
  async accessToken(cred: Credential): Promise<string> {
    const cacheKey = `${cred.label}|${cred.refreshToken.slice(0, 12)}`;
    const hit = this.tokens.get(cacheKey);
    if (hit && hit.exp > Date.now() + 60_000) return hit.token;

    const form = new URLSearchParams({
      client_id: cred.clientId,
      client_secret: cred.clientSecret,
      refresh_token: cred.refreshToken,
      grant_type: "refresh_token",
    });
    const res = await fetch(TOKEN_URL, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    });
    const body = await res.json().catch(() => ({} as any));
    if (!res.ok || !body?.access_token) {
      const reason = body?.error || `HTTP ${res.status}`;
      throw new Error(`${cred.label} 액세스 토큰 발급 실패 — ${reason}`);
    }
    const ttl = Math.max(60, (Number(body.expires_in) || 3600) - 60);
    this.tokens.set(cacheKey, { token: body.access_token, exp: Date.now() + ttl * 1000 });
    return body.access_token;
  }

  /** 채널 자격증명을 하나씩 돌며 fn 실행. 쿼터 오류면 다음 후보로. */
  async run<T extends { status: number; body: any }>(
    key: string,
    fn: (token: string, label: string) => Promise<T>,
  ): Promise<{ result: T | null; label: string | null; tried: string[]; error?: unknown }> {
    const tried: string[] = [];
    let last: T | null = null;
    let lastLabel: string | null = null;
    for (let attempt = 0; attempt < 6; attempt++) {
      const cred = this.next(key);
      if (!cred) break;
      if (tried.includes(cred.label)) break;
      tried.push(cred.label);
      let token: string;
      try {
        token = await this.accessToken(cred);
      } catch (e) {
        // 토큰 발급 실패(invalid_grant 등)는 그 풀만 건너뛴다
        this.markQuota(key, cred.label);
        continue;
      }
      const res = await fn(token, cred.label);
      if (!isQuotaError(res.status, res.body)) {
        this.markOk(key, cred.label);
        return { result: res, label: cred.label, tried };
      }
      this.markQuota(key, cred.label);
      last = res;
      lastLabel = cred.label;
    }
    return { result: last, label: lastLabel, tried, error: tried.length ? undefined : new Error("자격증명 없음") };
  }
}
