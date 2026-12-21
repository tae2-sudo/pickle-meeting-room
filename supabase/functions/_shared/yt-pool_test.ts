// 유튜브 쿼터 풀 로테이션 단위 테스트 (2026-12-06)
//   실행: deno test --allow-env supabase/functions/_shared/yt-pool_test.ts
//   · 실제 시크릿·네트워크를 쓰지 않는다(env·fetch 주입).
//   · 403 quotaExceeded → 다음 세트 성공, 그 사실을 기억하는지 검증한다.
// deno-lint-ignore-file no-explicit-any
import { YtQuotaPool, credentialSets, resolveChannel } from "./yt-pool.ts";

const ENV = {
  // 이 단위 테스트는 예약 규칙 이전의 "순서"를 본다 — 예약을 끄고 본다(예약 동작은 아래 별도 테스트).
  YT_MAIN_RESERVED_FOR: "",
  YT_CLIENT_ID: "cid-main",
  YT_CLIENT_SECRET: "sec-main",
  YT_REFRESH_TOKEN_KR: "rt-kr-main",
  // 레거시 이름(P2·P3)만 있는 상태 — 실제 배포와 같은 형태
  YT_CLIENT_ID_P2: "cid-p2",
  YT_CLIENT_SECRET_P2: "sec-p2",
  YT_REFRESH_TOKEN_KR_P2: "rt-kr-p2",
  YT_CLIENT_ID_P3: "cid-p3",
  YT_CLIENT_SECRET_P3: "sec-p3",
  YT_REFRESH_TOKEN_KR_P3: "rt-kr-p3",
};

const quotaBody = {
  error: {
    code: 403,
    message: "The request cannot be completed because you have exceeded your quota.",
    errors: [{ reason: "quotaExceeded", domain: "youtube.quota", message: "quota" }],
    status: "PERMISSION_DENIED",
  },
};

function mockFetch(handlers: {
  token?: (refresh: string) => any;
  api?: (url: string, token: string) => { status: number; body: any };
}) {
  const calls: { url: string; token: string }[] = [];
  const f = async (input: any, init: any = {}) => {
    const url = String(input);
    if (url.includes("oauth2.googleapis.com/token")) {
      const form = new URLSearchParams(String(init.body || ""));
      const refresh = form.get("refresh_token") || "";
      const body = handlers.token ? handlers.token(refresh) : { access_token: `tok-${refresh}`, expires_in: 3600 };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }
    const auth = String(init?.headers?.Authorization || "").replace(/^Bearer /, "");
    calls.push({ url, token: auth });
    const res = handlers.api ? handlers.api(url, auth) : { status: 200, body: { items: [] } };
    return new Response(JSON.stringify(res.body), { status: res.status, headers: { "Content-Type": "application/json" } });
  };
  return { f: f as unknown as typeof fetch, calls };
}

function assert(cond: unknown, msg: string) {
  if (!cond) throw new Error(`확인 실패: ${msg}`);
}

Deno.test("채널 해석 — 옛 키(shortkkatte·@xgoback)도 같은 채널", () => {
  assert(resolveChannel("kr")?.key === "kr", "kr");
  assert(resolveChannel("shortkkatte")?.key === "sk", "shortkkatte → sk");
  assert(resolveChannel("rescenews") === null, "삭제된 채널 rescenews → null");
  assert(resolveChannel("@xgoback")?.key === "jp", "@xgoback → jp");
  assert(resolveChannel("UCWcC6Acggc8xgf17RqcVEHQ")?.key === "gt", "채널 ID → gt");
  assert(resolveChannel("c404")?.key === "c404", "c404");
  assert(resolveChannel("case404")?.key === "c404", "case404 → c404");
  assert(resolveChannel("UCIFWbYmOG1zy--elh5_kAcA")?.key === "c404", "케이스 404 채널 ID → c404");
  assert(resolveChannel("@case404kr")?.key === "c404", "@case404kr → c404");
  assert(resolveChannel("없는채널") === null, "모르는 채널은 null");
});

Deno.test("세트 순서 — main → pool-B(레거시 P2) → pool-C", () => {
  const sets = credentialSets("kr", ENV);
  assert(sets.map((s) => s.label).join(",") === "main,pool-B,pool-C", `순서: ${sets.map((s) => s.label)}`);
  assert(sets[1].clientId === "cid-p2" && sets[1].refreshToken === "rt-kr-p2", "레거시 P2 짝");
});

Deno.test("403 quotaExceeded → 다음 세트로 넘어가 200", async () => {
  const { f, calls } = mockFetch({
    api: (_url, token) => (token === "tok-rt-kr-main" ? { status: 403, body: quotaBody } : { status: 200, body: { items: [{ id: "ok" }] } }),
  });
  const pool = new YtQuotaPool({ env: ENV, fetch: f });
  const res = await pool.call("kr", { path: "/videos", query: { part: "status", id: "abc" } });
  assert(res.status === 200, `status=${res.status}`);
  assert(res.label === "pool-B", `label=${res.label}`);
  assert(res.tried.join(">") === "main>pool-B", `tried=${res.tried}`);
  assert(calls.length === 2, `호출 2회: ${calls.length}`);

  // 두 번째 호출: 소진된 main 은 건너뛰고 바로 pool-B(preferred) 로
  const res2 = await pool.call("kr", { path: "/videos" });
  assert(res2.label === "pool-B", `2번째 label=${res2.label}`);
  assert(res2.tried.join(">") === "pool-B", `2번째 tried=${res2.tried}`);
  const snap = pool.snapshot("kr");
  const main = snap.sets.find((s: any) => s.label === "main");
  assert(main && main.skippedUntil && main.reason === "quota", `main 소진 표시: ${JSON.stringify(main)}`);
});

Deno.test("세트가 모두 소진되면 마지막 403 과 이유를 돌려준다", async () => {
  const { f } = mockFetch({ api: () => ({ status: 403, body: quotaBody }) });
  const pool = new YtQuotaPool({ env: ENV, fetch: f });
  const res = await pool.call("kr", { path: "/channels" });
  assert(res.status === 403, `status=${res.status}`);
  assert(/quotaExceeded/.test(res.errorText), `errorText=${res.errorText}`);
  assert(res.tried.join(">") === "main>pool-B>pool-C", `tried=${res.tried}`);
});

Deno.test("Analytics API 도 같은 풀을 탄다(base 가 달라도)", async () => {
  const seen: string[] = [];
  const { f } = mockFetch({
    api: (url, token) => {
      seen.push(url);
      return token === "tok-rt-kr-main" ? { status: 403, body: quotaBody } : { status: 200, body: { rows: [] } };
    },
  });
  const pool = new YtQuotaPool({ env: ENV, fetch: f });
  const res = await pool.call("kr", { base: "https://youtubeanalytics.googleapis.com/v2", path: "/reports", query: { ids: "channel==MINE" } });
  assert(res.status === 200 && res.label === "pool-B", `${res.status}/${res.label}`);
  assert(seen[0].startsWith("https://youtubeanalytics.googleapis.com/v2/reports"), seen[0]);
});

Deno.test("토큰 교환 실패(invalid_grant) 세트는 건너뛰고 다음 세트로", async () => {
  const { f } = mockFetch({
    token: (refresh) => (refresh === "rt-kr-main" ? { error: "invalid_grant" } : { access_token: `tok-${refresh}`, expires_in: 3600 }),
    api: () => ({ status: 200, body: { items: [] } }),
  });
  const pool = new YtQuotaPool({ env: ENV, fetch: f });
  const res = await pool.call("kr", { path: "/channels" });
  assert(res.status === 200 && res.label === "pool-B", `${res.status}/${res.label}`);
  const snap = pool.snapshot("kr");
  assert(snap.sets[0].reason === "auth", `main reason=${snap.sets[0].reason}`);
});

Deno.test("rawCall(업로드·자막 multipart)도 403 이면 다음 세트로", async () => {
  const hits: string[] = [];
  const f = (async (input: any, init: any = {}) => {
    const url = String(input);
    if (url.includes("oauth2.googleapis.com/token")) {
      const refresh = new URLSearchParams(String(init.body || "")).get("refresh_token") || "";
      return new Response(JSON.stringify({ access_token: `tok-${refresh}`, expires_in: 3600 }), { status: 200 });
    }
    const token = String(init?.headers?.Authorization || "").replace(/^Bearer /, "");
    hits.push(token);
    return token === "tok-rt-kr-main"
      ? new Response(JSON.stringify(quotaBody), { status: 403 })
      : new Response(JSON.stringify({ id: "caption-1" }), { status: 200 });
  }) as unknown as typeof fetch;
  const pool = new YtQuotaPool({ env: ENV, fetch: f });
  const res = await pool.rawCall("kr", {
    url: "https://www.googleapis.com/upload/youtube/v3/captions?part=snippet&uploadType=multipart",
    buildInit: (token) => ({ method: "POST", headers: { Authorization: `Bearer ${token}` }, body: "x" }),
  });
  assert(res.status === 200 && res.label === "pool-B", `${res.status}/${res.label}`);
  assert(res.body.id === "caption-1", "응답 본문 유지");
  assert(hits.join(">") === "tok-rt-kr-main>tok-rt-kr-p2", `hits=${hits}`);
});

Deno.test("공개 데이터 빌려 읽기 — 풀 세트는 같은 풀의 토큰 이름을 고른다", () => {
  const env = { ...ENV, YT_REFRESH_TOKEN_KR_P2: "rt-kr-p2", YT_REFRESH_TOKEN_KR_P3: "rt-kr-p3" };
  const pool = new YtQuotaPool({ env, fetch: (async () => new Response("{}")) as unknown as typeof fetch });
  const sets = pool.sets("kr");
  const main = sets.find((s) => s.label === "main")!;
  const pb = sets.find((s) => s.label === "pool-B")!;
  assert(pool.publicEnvFor(main, "YT_REFRESH_TOKEN_KR") === "YT_REFRESH_TOKEN_KR", "main 은 그대로");
  assert(pool.publicEnvFor(pb, "YT_REFRESH_TOKEN_KR") === "YT_REFRESH_TOKEN_KR_P2", `pool-B: ${pool.publicEnvFor(pb, "YT_REFRESH_TOKEN_KR")}`);
});

Deno.test("공용 main 은 예약 채널(기본 gt)만 — 나머지는 pool-B 부터", () => {
  const env = { ...ENV };
  delete (env as any).YT_MAIN_RESERVED_FOR;   // 실제 배포처럼 값이 없는 상태 = 기본 "gt"
  const withGt = { ...env, YT_REFRESH_TOKEN_GT: "rt-gt-main" };
  // 별별해외이슈(kr)는 공용 main 을 건너뛰고 pool-B 부터
  assert(credentialSets("kr", withGt).map((s) => s.label).join(",") === "pool-B,pool-C", `kr: ${credentialSets("kr", withGt).map((s) => s.label)}`);
  // 방구석테레비(gt)는 공용 main 을 혼자 쓴다
  assert(credentialSets("gt", withGt).map((s) => s.label).join(",") === "main", `gt: ${credentialSets("gt", withGt).map((s) => s.label)}`);
  // 예약을 끄면 예전처럼 main 부터
  assert(credentialSets("kr", { ...withGt, YT_MAIN_RESERVED_FOR: "" })[0].label === "main", "예약 없음");
  // 예약을 여러 채널로 넓힐 수도 있다
  assert(credentialSets("kr", { ...withGt, YT_MAIN_RESERVED_FOR: "gt, kr" })[0].label === "main", "kr 예약");
  // 안전장치: 풀 시크릿이 하나도 없으면 main 을 그대로 남긴다(세트 0개 방지)
  const onlyMain = { YT_CLIENT_ID: "cid", YT_CLIENT_SECRET: "sec", YT_REFRESH_TOKEN_KR: "rt" };
  assert(credentialSets("kr", onlyMain).map((s) => s.label).join(",") === "main", "main 유일 → 유지");
});

Deno.test("채널 전용 클라이언트(숏까뜨)의 main 은 공용 예약과 무관하게 남는다", () => {
  const env = {
    ...ENV, YT_MAIN_RESERVED_FOR: "gt",
    YT_CLIENT_ID_SK: "cid-sk", YT_CLIENT_SECRET_SK: "sec-sk", YT_REFRESH_TOKEN_SK: "rt-sk",
  };
  assert(credentialSets("sk", env)[0].label === "main", `sk: ${credentialSets("sk", env).map((s) => s.label)}`);
  assert(credentialSets("sk", env)[0].clientId === "cid-sk", "sk 전용 클라이언트 유지");
});

Deno.test("풀이 없으면 주력만 쓰고, 주력이 없으면 시크릿 없음 오류", async () => {
  const solo = { YT_CLIENT_ID: "cid", YT_CLIENT_SECRET: "sec", YT_REFRESH_TOKEN_KR: "rt" };
  const { f } = mockFetch({ api: () => ({ status: 200, body: { ok: 1 } }) });
  const pool = new YtQuotaPool({ env: solo, fetch: f });
  assert(pool.sets("kr").length === 1, "세트 1개");
  const res = await pool.call("kr", { path: "/channels" });
  assert(res.status === 200 && res.label === "main", `${res.status}/${res.label}`);

  const empty = new YtQuotaPool({ env: {}, fetch: f });
  const none = await empty.call("kr", { path: "/channels" });
  assert(none.status === 0 && none.errorText === "no_credentials", `${none.status}/${none.errorText}`);
});
