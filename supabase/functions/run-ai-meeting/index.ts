// ──────────────────────────────────────────────────────────────
// run-ai-meeting — 비서 통합 회의실 · 🏛️ AI 팀 회의실 (1라운드 = 1요청)
//
//  · 다섯 팀장(기획·대본·팩트·썸네일/제목·리스크)을 무료 AI 로 병렬 호출한다.
//    기획=Gemini(2위·트렌드·팩트 리서치) · 대본=Upstage(1위·한국어 어투) · 팩트=Cohere(3위·수치·정책)
//    · 썸네일/제목=Upstage(1위·매운 제목) · 리스크=Requesty(5위)
//    ※ AI 팀장 실사용 순위 2026-12-03 확정 — 1 Upstage · 2 Gemini(4키) · 3 Cohere · 4 EXAONE
//      · 5 Cloudflare/Requesty · 6 Groq(창작 메인 제외 · Whisper 발음 검수·빠른 보조만) · 7 OpenRouter/Z.AI(예비)
//  · 한 번의 요청이 '한 라운드'만 실행하고 곧바로 JSON 으로 돌려준다.
//    → Edge Function 타임아웃(60~150초)에 걸리지 않고, 화면은 라운드마다 진행 상황을 그린다.
//  · 모델마다 20초 타임아웃. 한 모델이 느리거나 실패해도 나머지로 회의를 계속한다
//    (Promise.allSettled · 실패 사유는 결과 배열에 그대로 담는다).
//  · API 키는 이 함수의 Edge Function Secrets 에만 있고, 코드·응답·브라우저 어디에도 쓰지 않는다.
//      GEMINI_API_KEY · GROQ_API_KEY · COHERE_API_KEY · UPSTAGE_API_KEY · REQUESTY_API_KEY · RAON_API_KEY
//      GOOGLE_DRIVE_CLIENT_ID/SECRET/REFRESH_TOKEN (🧠 영상 직접 분석 · 드라이브 목록/업로드)
//  · analyze_drive_video: 드라이브 영상을 Gemini Files API 로 넘겨 화면·소리를 직접 보고 대본을 쓴다.
//    Files API 는 키(프로젝트) 단위라 업로드에 성공한 키로 끝까지 가고, 기본 키가 402(크레딧 소진)면
//    GEMINI_BACKUP_API_KEY → GEMINI_FREE_3_API_KEY → GEMINI_FREE_4_API_KEY 순서로 자동 폴백한다.
//  · 보안: 허용한 Origin(https://tae2-sudo.github.io · 로컬 개발)에만 CORS 를 열고,
//    Secrets 에 APP_ACCESS_KEY 가 있으면 x-app-key 헤더가 맞아야 응답한다(아래 '보안' 절).
// ──────────────────────────────────────────────────────────────

import { CHANNELS, channelByTeamKey, nextEpisodeText, type ChannelDef } from "../_shared/channels.ts";

type Dict = Record<string, any>;

// ────────────────────────────── 보안: CORS · 앱 접근 키 ──────────────────────────────
// 이 함수는 Secrets 의 키로 유료/무료 한도가 걸린 외부 API 를 대신 호출한다.
// 아무 사이트나 브라우저에서 부를 수 없도록 (1) 허용한 Origin 에만 CORS 를 열고
// (2) Secrets 에 APP_ACCESS_KEY 가 있을 때는 x-app-key 헤더가 맞아야 응답한다.
// · APP_ACCESS_KEY 미설정 → 키 검증 생략(기존 동작 그대로 · 배포 중 장애 방지)
// · APP_ALLOWED_ORIGINS(선택) → 쉼표로 구분해 허용 Origin 을 더 넣을 수 있다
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
  let diff = 0;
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
    return jsonResponse(
      req,
      { ok: false, error: "unauthorized", message: "x-app-key 헤더가 필요합니다." },
      401,
    );
  }
  return null;
}

// ────────────────────────────── 팀장 5명 ──────────────────────────────
const GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta";
const MODEL_TIMEOUT_MS = 20_000; // 모델 1개당 20초
const MAX_TOPIC = 2_000;
const MAX_NOTES = 4_000;
const MAX_RESULT_CHARS = 4_000; // 응답 1건 상한(화면·복사용)
const MAX_HISTORY_CHARS = 2_000; // 라운드 기록에서 팀장 1명당 잘라 넣는 길이
const MAX_HISTORY_TOTAL = 9_000; // 다음 라운드 프롬프트에 넣는 기록 전체 상한

type Leader = {
  id: string;
  name: string;
  emoji: string;
  role: string;
  provider: string;
  secret: string;
  model: string;
  /** 라운드 지시문에 덧붙는 역할 문장 */
  lens: string;
  /** 최종안을 정리하는 헤드(기획) */
  head?: boolean;
};

const LEADERS: Leader[] = [
  {
    id: "plan",
    name: "기획",
    emoji: "🧭",
    role: "트렌드·팩트 리서치 (2위)",
    provider: "gemini",
    secret: "GEMINI_API_KEY",
    model: "gemini-3.5-flash-lite",
    lens:
      "너는 기획 팀장이다. 시청자가 왜 지금 이 영상을 눌러야 하는지(트렌드·검색 의도), 15~35초 쇼츠의 구조(훅→전개→반전→CTA), 시리즈로 이어질 각도를 설계한다.",
    head: true,
  },
  {
    id: "script",
    name: "대본",
    emoji: "✍️",
    role: "한국어 대본·어투 (1위)",
    provider: "upstage",
    secret: "UPSTAGE_API_KEY",
    model: "solar-pro4",
    lens:
      "너는 대본 팀장이다. 한국어 말맛을 가장 중요하게 본다. 첫 3초 훅 문장, 살아 있는 구어체 대본, 자막으로 끊는 호흡을 쓴다. 설명 대신 장면이 그려지는 문장을 쓴다.",
  },
  {
    id: "fact",
    name: "팩트",
    emoji: "🧾",
    role: "팩트·수치·정책 검수 (3위)",
    provider: "cohere",
    secret: "COHERE_API_KEY",
    model: "command-a-03-2025",
    lens:
      "너는 팩트 검수 팀장이다. 수치·단위·고유명사·날짜·인용을 원문과 대조하고, 확인할 수 없는 주장은 '확인 필요'로 표시한다. TTS 가 읽을 한글 발음(숫자·영문·약어)까지 지적한다.",
  },
  {
    id: "thumb",
    name: "썸네일·제목",
    emoji: "🖼️",
    role: "매운 제목·썸네일 문구 (1위)",
    provider: "upstage",
    secret: "UPSTAGE_API_KEY",
    model: "solar-pro4",
    lens:
      "너는 제목·썸네일 팀장이다. 클릭을 부르는 제목 후보와, 썸네일에 크게 박을 2~5단어 문구, 그 문구와 제목의 역할 분담을 만든다. 낚시성 거짓 약속은 쓰지 않는다.",
  },
  {
    id: "risk",
    name: "리스크",
    emoji: "🛡️",
    role: "리스크·반대 논점 (5위)",
    provider: "requesty",
    secret: "REQUESTY_API_KEY",
    model: "google/gemma-4-31b-it",
    lens:
      "너는 리스크 팀장이다. 저작권·초상권·명예훼손·정책 위반·오해 소지·반대 여론을 먼저 본다. '이대로 올리면 무엇이 터지는가'를 구체적으로 쓰고, 안전하게 비틀 방법을 제안한다.",
  },
];

// ────────────────────────────── 라운드 정의 ──────────────────────────────
type Mode = "fast" | "full";

const MODES: Record<Mode, { label: string; totalRounds: number; titles: string[] }> = {
  fast: {
    label: "⚡ 고속 3라운드",
    totalRounds: 3,
    titles: ["개별 제안", "반박·보완 토론", "최종 확정"],
  },
  full: {
    label: "🔥 풀 5라운드",
    totalRounds: 5,
    titles: ["개별 제안", "반박·보완 토론", "대본 3안", "팩트·발음 대조", "최종 확정"],
  },
};

const FINAL_FORMAT = `아래 다섯 제목을 **그대로** 쓰고, 각 제목 아래에 내용을 적어라. 제목을 바꾸거나 더하지 마라.
### 제목
(제목 후보 2~4개, 각 1줄. 가능하면 [별별해외이슈] 채널 톤)
### 훅
(첫 3초에 말할 문장 그대로. 1~2문장)
### 타임라인
(0:00~0:03 형식으로 4~7줄. 각 줄에 화면·자막·효과 지시를 함께)
### TTS
(TTS 가 그대로 읽을 한국어 문장. 숫자·영문은 읽는 소리로 병기 — 예: '3.5 → 삼 점 오')
### 팩트
(검증된 사실 / 확인 필요 항목을 나눠 3~6줄)`;

function roundInstruction(mode: Mode, round: number, leader: Leader): string {
  const fast = mode === "fast";
  if (round === 1) {
    return [
      "[R1 · 개별 제안]",
      "다른 팀장의 답은 아직 없다. 소재를 처음 보는 상태에서 네 역할 관점의 1차 제안을 내라.",
      "- 6~10줄. 결론부터. 실행에 바로 옮길 수 있는 내용만.",
      "- 확인되지 않은 수치·통계·1인칭 체험담은 쓰지 마라. 모르면 '확인 필요'라고 써라.",
      "- 이번 라운드에서 네가 확실히 책임질 1가지를 마지막 줄에 '책임: …' 로 적어라.",
    ].join("\n");
  }
  if (round === 2) {
    return [
      "[R2 · 서로 반박·보완 토론]",
      "아래 '앞선 라운드'에는 다섯 팀장의 R1 제안이 있다. 서로를 검증하는 토론 라운드다.",
      "1) 반박 — 다른 팀장 한 명을 이름으로 지목하고, 그 주장 하나를 왜 틀렸거나 약한지 근거를 들어 반박하라. (1~2줄)",
      "2) 보완 — 다른 팀장의 제안에서 살릴 것 1개와, 네 관점에서 빠졌던 것 1개를 더하라. (1~2줄)",
      "3) 리스크 지적 — 이대로 가면 공개 직후 터질 지점 1개와, 그것을 막는 문장·조건 1개. (1~2줄)",
      "4) 결론 압축 — 토론을 반영해 최종안에 반드시 남아야 하는 한 문장. (1줄, '결론: …')",
      "- 6~10줄. 새 아이디어를 길게 펼치지 말고 판단·검증에 집중하라.",
      "- 이 라운드에서는 최종안 형식(### 제목 …)을 쓰지 마라. 확정은 다음 라운드에서 한다.",
    ].join("\n");
  }
  if (round === 3 && !fast) {
    return [
      "[R3 · 대본 3안]",
      "R2 토론(반박·보완)을 반영해 **서로 다른 방향의 3안**을 만든다(예: 정보형 / 반전형 / 논쟁형).",
      "- 각 안: 훅 1문장 → 본문 2~3문장 → 마무리 1문장, 예상 길이(초) 표기.",
      "- R2에서 지적된 리스크를 안마다 어떻게 막았는지 1줄로 밝혀라.",
      "- 네 역할 관점에서 3안의 차이를 드러내라. 세 안이 비슷하면 실패다.",
    ].join("\n");
  }
  if (round === 4) {
    return [
      "[R4 · 팩트·발음 대조]",
      "아래 '앞선 라운드'의 3안 중 **가장 안전하고 센 안 1개**를 고르고, 그 안을 검증하라.",
      "- 수치·단위·고유명사·날짜·인용을 한 줄씩 대조: '맞음 / 틀림(정정: …) / 확인 필요'.",
      "- TTS 가 잘못 읽을 표기(숫자·영문·약어·외래어)를 읽는 소리로 적어라.",
      "- 네 역할과 무관한 항목은 건너뛰고, 대신 네 관점의 위험 1개를 적어라.",
    ].join("\n");
  }
  // 최종 확정 — fast R3 / full R5
  const common = [
    `[R${round} · 최종 확정]`,
    "지금까지의 라운드(R2 토론의 반박·리스크 지적 포함)를 모두 반영해 회의를 끝낸다.",
  ];
  if (leader.head) {
    common.push(
      "1) 토론에서 나온 반대·리스크를 어떻게 처리했는지 2줄로 밝힌다(무시했다면 무시했다고 쓴다).",
      "2) 헤드로서 **최종안**을 확정한다. 아래 형식만 쓴다.",
      "",
      FINAL_FORMAT,
    );
  } else {
    common.push(
      "1) 최종 검수 — '통과 / 보류 / 반대' 중 하나, 이유 2줄.",
      "2) 이대로 공개했을 때 터질 수 있는 것을 1개, 그것을 막는 문장 수정 1개.",
      "3) 최종안에 반드시 남아야 하는 문구 1개.",
    );
  }
  return common.join("\n");
}

const SYSTEM_BASE = `너는 '별별해외이슈' 유튜브 쇼츠 채널을 만드는 AI 기획팀의 팀장이다.
회의는 한국어로 한다. 짧고 밀도 있게, 실무자가 바로 쓸 수 있는 말로 쓴다.
지켜야 할 선:
- 확인하지 않은 수치·통계·연구 결과를 만들지 않는다. 출처가 없으면 '확인 필요'라고 쓴다.
- 하지 않은 일을 한 것처럼 쓰는 1인칭 체험담을 만들지 않는다.
- 타인·특정 집단을 근거 없이 비하하거나 명예훼손하는 표현을 쓰지 않는다.
- 자기 역할 밖의 일은 짧게만 언급하고, 자기 역할에서 책임질 것을 분명히 한다.`;

function systemPrompt(leader: Leader): string {
  return `${SYSTEM_BASE}\n\n${leader.lens}`;
}

function historyBlock(history: Dict[], mode: Mode): string {
  if (!Array.isArray(history) || !history.length) return "(없음 — 첫 라운드다)";
  const out: string[] = [];
  let total = 0;
  for (const item of history) {
    const n = Number(item && item.round);
    if (!n) continue;
    const title = String((item && item.title) || (MODES[mode].titles[n - 1] || `R${n}`));
    const lines: string[] = [`── R${n} · ${title} ──`];
    const results = Array.isArray(item.results) ? item.results : [];
    for (const r of results) {
      const name = String((r && r.name) || "팀장");
      const text = String((r && r.text) || "").trim();
      const body = r && r.ok === false
        ? `(응답 실패: ${String(r.error || "이유 없음").slice(0, 120)})`
        : (text ? clip(text, MAX_HISTORY_CHARS) : "(응답 없음)");
      const piece = `[${name}] ${body}`;
      if (total + piece.length > MAX_HISTORY_TOTAL) {
        lines.push(`[${name}] (분량 제한으로 생략)`);
        continue;
      }
      total += piece.length;
      lines.push(piece);
    }
    out.push(lines.join("\n"));
  }
  return out.join("\n\n");
}

function userPrompt(opts: {
  mode: Mode;
  round: number;
  leader: Leader;
  topic: string;
  notes: string;
  history: Dict[];
}): string {
  const { mode, round, leader, topic, notes, history } = opts;
  const meta = MODES[mode];
  return [
    `# 회의 안건`,
    `주제/소재: ${topic}`,
    notes ? `참고 링크·메모:\n${notes}` : "참고 링크·메모: (없음)",
    `모드: ${meta.label} · ${round}/${meta.totalRounds} 라운드 — ${meta.titles[round - 1]}`,
    "",
    `# 앞선 라운드 기록`,
    historyBlock(history, mode),
    "",
    `# 이번 라운드에서 네가 할 일 (${leader.emoji} ${leader.name} 팀장)`,
    roundInstruction(mode, round, leader),
    "",
    "답변은 한국어 마크다운으로, 인사말·자기소개 없이 본론만 쓴다.",
  ].join("\n");
}

// ────────────────────────────── 유틸 ──────────────────────────────
function clip(s: string, n: number): string {
  const t = String(s || "").trim();
  return t.length > n ? t.slice(0, n) + "\n…(생략)" : t;
}

function scrubKeys(input: unknown): string {
  return String(input == null ? "" : input)
    .replace(/AIza[0-9A-Za-z\-_]{20,}/g, "***")
    .replace(/gsk_[0-9A-Za-z]{10,}/g, "***")
    .replace(/cohere_[A-Za-z0-9]{8,}/g, "***")
    .replace(/up_[0-9A-Za-z]{10,}/g, "***")
    .replace(/rq_[0-9A-Za-z]{10,}/g, "***")
    .slice(0, 400);
}

function errorNote(json: any, text: string): string {
  const data = json;
  if (data && typeof data === "object") {
    const err = data.error;
    if (err && typeof err === "object" && !Array.isArray(err)) {
      const msg = err.message || err.status || JSON.stringify(err);
      return scrubKeys(msg);
    }
    if (typeof err === "string") return scrubKeys(err);
    if (data.message) return scrubKeys(data.message);
    if (Array.isArray(data.errors) && data.errors[0] && data.errors[0].message) {
      return scrubKeys(data.errors[0].message);
    }
  }
  return scrubKeys((text || "").replace(/\s+/g, " ").slice(0, 240));
}

function jsonResponse(req: Request, data: any, status = 200): Response {
  return new Response(JSON.stringify(data, null, 2), {
    status,
    headers: { ...corsHeaders(req), "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
  });
}

type Probe = { status: number; ok: boolean; text: string; json: any; ms: number };

async function postJson(url: string, headers: Dict, payload: Dict, timeoutMs: number = MODEL_TIMEOUT_MS): Promise<Probe> {
  const t0 = Date.now();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: ctrl.signal,
    });
    let text = "";
    try {
      text = await res.text();
    } catch {
      text = "";
    }
    let parsed: any = null;
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
    return { status: res.status, ok: res.ok, text, json: parsed, ms: Date.now() - t0 };
  } catch (exc) {
    const aborted = (exc as Error)?.name === "AbortError" || ctrl.signal.aborted;
    if (aborted) {
      const e = new Error(`${Math.round(timeoutMs / 1000)}초 응답 없음(타임아웃)`);
      (e as any).timeout = true;
      throw e;
    }
    throw exc;
  } finally {
    clearTimeout(timer);
  }
}

// ────────────────────────────── 제공자별 호출 ──────────────────────────────
type LeaderResult = {
  id: string;
  name: string;
  emoji: string;
  role: string;
  provider: string;
  model: string;
  head?: boolean;
  ok: boolean;
  ms: number | null;
  text: string;
  error?: string;
  errorCode?: string;
  warning?: string;
};

/* 한 팀장 1회 호출 — 제공자별 요청 형식만 담당한다(재시도는 callLeader 가 한다) */
async function postLeader(leader: Leader, key: string, system: string, user: string, maxTokens: number, timeoutMs: number = MODEL_TIMEOUT_MS): Promise<Probe> {
  if (leader.provider === "gemini") {
    return await postJson(
      `${GEMINI_BASE}/models/${encodeURIComponent(leader.model)}:generateContent?key=${encodeURIComponent(key)}`,
      {},
      {
        systemInstruction: { parts: [{ text: system }] },
        contents: [{ role: "user", parts: [{ text: user }] }],
        generationConfig: { temperature: 0.85, topP: 0.95, maxOutputTokens: maxTokens },
      },
      timeoutMs,
    );
  } else if (leader.provider === "cohere") {
    return await postJson(
      "https://api.cohere.com/v2/chat",
      { Authorization: "Bearer " + key },
      {
        model: leader.model,
        messages: [
          { role: "system", content: system },
          { role: "user", content: user },
        ],
        temperature: 0.6,
        max_tokens: maxTokens,
        stream: false,
      },
      timeoutMs,
    );
  } else if (leader.provider === "upstage") {
    return await postJson(
      "https://api.upstage.ai/v1/chat/completions",
      { Authorization: "Bearer " + key },
      {
        model: leader.model,
        messages: [
          { role: "system", content: system },
          { role: "user", content: user },
        ],
        temperature: 0.7,
        max_tokens: maxTokens,
        stream: false,
      },
      timeoutMs,
    );
  } else {
    // groq · requesty · openrouter · raon — OpenAI 호환
    const url = leader.provider === "groq"
      ? "https://api.groq.com/openai/v1/chat/completions"
      : leader.provider === "openrouter"
        ? "https://openrouter.ai/api/v1/chat/completions"
        : leader.provider === "raon"
          ? "https://raon-api.krafton.ai/v1/chat/completions"
          : "https://router.requesty.ai/v1/chat/completions";
    const headers: Dict = { Authorization: "Bearer " + key };
    if (leader.provider === "openrouter") {
      // OpenRouter 는 앱 식별 헤더를 권장한다(없어도 동작하지만 무료 한도가 더 빡빡해진다)
      headers["HTTP-Referer"] = "https://tae2-sudo.github.io";
      headers["X-Title"] = "pickle-meeting-room";
    }
    const payload: Dict = {
      model: leader.model,
      messages: [
        { role: "system", content: system },
        { role: "user", content: user },
      ],
      temperature: 0.7,
      max_tokens: maxTokens,
      stream: false,
    };
    // 라온은 사고(reasoning)가 기본 켜짐(high) — 사고 토큰이 max_tokens 를 먼저 먹어 답이 비므로 끈다
    if (leader.provider === "raon") payload.reasoning_effort = "none";
    return await postJson(url, headers, payload, timeoutMs);
  }
}

/* 재시도 정책: 한도(429)·서버 혼잡(4xx·5xx)·타임아웃·네트워크 오류는 다음 키(또는 다음 제공자)로 넘긴다.
   Gemini 처럼 무료 키가 여러 개면 쉬지 않고 곧바로 다음 키를 쓴다(callLeaderDirect 의 40초 예산 안에서). */
function isRetryableStatus(status: number): boolean {
  return status === 408 || status === 409 || status === 429 || status >= 500;
}
function sleepMs(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

// ────────────────────────────── 🛰️ 태블릿 LiteLLM 게이트웨이 (선택 · 1순위) ──────────────────────────────
// 샤오신 패드(Termux)에서 도는 LiteLLM 프록시를 1순위로 부른다.
//   LITELLM_PROXY_URL + LITELLM_MASTER_KEY 가 **둘 다** 있을 때만 켜진다.
//   없거나, 태블릿이 꺼져 있거나, 응답이 실패하면 아래 기존 제공자 직접 호출로 자연히 이어진다.
//   LITELLM_MODEL(선택) → 모든 팀장을 그 모델 하나로 강제(기본은 역할별 별칭).
const LITELLM_PROXY_URL = (Deno.env.get("LITELLM_PROXY_URL") || "").trim().replace(/\/+$/, "");
const LITELLM_MASTER_KEY = (Deno.env.get("LITELLM_MASTER_KEY") || "").trim();
const LITELLM_MODEL_OVERRIDE = (Deno.env.get("LITELLM_MODEL") || "").trim();
const LITELLM_ENABLED = Boolean(LITELLM_PROXY_URL && LITELLM_MASTER_KEY);
const LITELLM_TIMEOUT_MS = 15_000; // 터널 왕복까지 포함 — 넘으면 미련 없이 직접 호출로

/** 팀장 역할마다 다른 모델 묶음을 쓴다(다섯 팀장이 한 모델로 뭉개지 않게) */
function litellmModelFor(provider: string): string {
  if (LITELLM_MODEL_OVERRIDE) return LITELLM_MODEL_OVERRIDE;
  if (provider === "gemini") return "gemini-flash";
  if (provider === "groq") return "smart-llm";
  return "openrouter-free";
}

async function postLiteLLM(model: string, system: string, user: string, maxTokens: number, timeoutMs: number): Promise<Probe> {
  return await postJson(
    `${LITELLM_PROXY_URL}/v1/chat/completions`,
    { Authorization: "Bearer " + LITELLM_MASTER_KEY },
    {
      model,
      messages: [
        { role: "system", content: system },
        { role: "user", content: user },
      ],
      temperature: 0.7,
      max_tokens: maxTokens,
      stream: false,
    },
    timeoutMs,
  );
}

/* OpenRouter 무료 모델 — 추론(reasoning) 토큰을 먼저 먹으므로 넉넉히 보낸다 */
const OPENROUTER_FREE_MODELS = ["nvidia/nemotron-3.5-lightning:free", "google/gemma-4-31b-it:free"];

async function tryOpenRouter(
  system: string,
  user: string,
  maxTokens: number,
  timeoutMs: number = 15_000,
): Promise<{ probe: Probe | null; model: string; error?: string }> {
  const key = (Deno.env.get("OPENROUTER_API_KEY") || "").trim();
  if (!key) return { probe: null, model: "", error: "OPENROUTER_API_KEY 미설정" };
  const budget = Math.max(maxTokens, 1_600); // 추론 토큰까지 감안
  let last: { probe: Probe | null; model: string; error?: string } = { probe: null, model: "", error: "호출 실패" };
  for (const model of OPENROUTER_FREE_MODELS) {
    try {
      const r = await postJson(
        "https://openrouter.ai/api/v1/chat/completions",
        {
          Authorization: "Bearer " + key,
          "HTTP-Referer": "https://tae2-sudo.github.io",
          "X-Title": "pickle-meeting-room",
        },
        {
          model,
          messages: [
            { role: "system", content: system },
            { role: "user", content: user },
          ],
          temperature: 0.7,
          max_tokens: budget,
          stream: false,
        },
        timeoutMs,
      );
      if (r.ok) {
        const { text } = probeText("openai", r);
        if (text) return { probe: r, model };
        last = { probe: r, model, error: "응답 본문이 비어 있음" };
        continue; // 다음 무료 모델
      }
      const note = errorNote(r.json, r.text);
      last = { probe: r, model, error: `HTTP ${r.status}${note ? " · " + note : ""}` };
      if (isRetryableStatus(r.status)) continue;
      break;
    } catch (exc) {
      const e = exc as Error & { timeout?: boolean };
      last = { probe: null, model, error: e?.timeout ? e.message : scrubKeys(e?.message || "네트워크 오류") };
    }
  }
  return last;
}

/* 이 팀장이 쓸 수 있는 키 목록(첫 번째가 기본). Gemini 는 백업 키까지 이어 쓴다 */
function leaderKeys(leader: Leader): string[] {
  const out: string[] = [];
  const push = (value: string | undefined | null) => {
    const t = (value || "").trim();
    if (t && !out.includes(t)) out.push(t);
  };
  push(Deno.env.get(leader.secret));
  if (leader.provider === "gemini") {
    push(Deno.env.get("GEMINI_BACKUP_API_KEY"));
    push(Deno.env.get("GEMINI_FREE_3_API_KEY"));
    push(Deno.env.get("GEMINI_FREE_4_API_KEY"));
    // 2026-12-05 정식 10개 풀 — 5~10번도 이어 쓴다
    push(Deno.env.get("GEMINI_FREE_5_API_KEY"));
    push(Deno.env.get("GEMINI_FREE_6_API_KEY"));
    push(Deno.env.get("GEMINI_FREE_7_API_KEY"));
    push(Deno.env.get("GEMINI_FREE_8_API_KEY"));
    push(Deno.env.get("GEMINI_FREE_9_API_KEY"));
    push(Deno.env.get("GEMINI_FREE_10_API_KEY"));
  }
  return out;
}

/* 제공자 직접 호출(OpenRouter 폴백 제외) — LiteLLM 이 꺼졌거나 실패했을 때 쓰는 기존 경로 */
async function callLeaderDirect(leader: Leader, system: string, user: string, maxTokens: number): Promise<LeaderResult> {
  const base: LeaderResult = {
    id: leader.id,
    name: leader.name,
    emoji: leader.emoji,
    role: leader.role,
    provider: leader.provider,
    model: leader.model,
    head: !!leader.head,
    ok: false,
    ms: null,
    text: "",
  };
  /* Gemini 는 무료 키를 4개(기본·백업·3호·4호) 돌려 쓴다 — 한도·과부하(429/503)면 다음 키로 재시도 */
  const keys = leaderKeys(leader);
  if (!keys.length) {
    return { ...base, error: `Secret '${leader.secret}' 미설정`, errorCode: "secret_missing" };
  }
  let r: Probe | null = null;
  let lastError: (Error & { timeout?: boolean }) | null = null;
  // Gemini 는 무료 키를 4개(기본·백업·3호·4호) 돌려 쓴다 — 429/503 이면 쉬지 않고 바로 다음 키로.
  // 다만 폴백에 시간을 다 쓰지 않도록 전체 시도 예산을 40초로 제한한다.
  const deadline = Date.now() + 40_000;
  for (const key of keys) {
    const remain = deadline - Date.now();
    if (remain < 3_000) break;
    try {
      r = await postLeader(leader, key, system, user, maxTokens, Math.min(MODEL_TIMEOUT_MS, remain));
      lastError = null;
      if (r.ok || !isRetryableStatus(r.status)) break;   // 성공이거나 다시 불러도 같은 답이면 끝
    } catch (exc) {
      lastError = exc as Error & { timeout?: boolean };
      r = null;
    }
  }
  if (!r) {
    const e = lastError as (Error & { timeout?: boolean }) | null;
    return {
      ...base,
      error: e && e.timeout ? e.message : scrubKeys((e && e.message) || String(e)),
      errorCode: e && e.timeout ? "timeout" : "network",
    };
  }

  base.ms = r.ms;
  if (!r.ok) {
    const note = errorNote(r.json, r.text);
    const code = r.status === 429 || r.status === 402 ? "limited" : (r.status >= 500 ? "server" : "http");
    return {
      ...base,
      error: `HTTP ${r.status}${note ? " · " + note : ""}`,
      errorCode: code,
    };
  }

  let text = "";
  let warning: string | undefined;
  if (leader.provider === "gemini") {
    const d = r.json || {};
    const cand = (d.candidates || [])[0] || {};
    const parts = (cand.content && cand.content.parts) || [];
    text = parts.map((p: Dict) => String(p.text || "")).join("").trim();
    if (!text) {
      const blocked = (d.promptFeedback && d.promptFeedback.blockReason) || cand.finishReason;
      warning = blocked ? `응답 없음 (${blocked})` : "응답 본문이 비어 있음";
    } else if (cand.finishReason === "MAX_TOKENS") {
      warning = "길이 한도로 문장이 잘렸습니다";
    }
  } else if (leader.provider === "cohere") {
    const d = r.json || {};
    const msg = d.message || {};
    if (Array.isArray(msg.content)) {
      text = msg.content.map((c: Dict) => String(c.text || "")).join("").trim();
    } else if (typeof msg.content === "string") {
      text = msg.content.trim();
    }
    if (!text && d.text) text = String(d.text).trim();
    if (!text) warning = "응답 본문이 비어 있음";
    else if (d.finish_reason === "MAX_TOKENS") warning = "길이 한도로 문장이 잘렸습니다";
  } else {
    const d = r.json || {};
    const choice = (d.choices || [])[0] || {};
    const content = (choice.message && choice.message.content) || "";
    text = (typeof content === "string" ? content : "").trim();
    if (!text) warning = "응답 본문이 비어 있음";
    else if (choice.finish_reason === "length") warning = "길이 한도로 문장이 잘렸습니다";
  }

  if (!text) {
    return { ...base, ok: false, error: warning || "응답 본문이 비어 있음", errorCode: "empty" };
  }
  return { ...base, ok: true, text: clip(text, MAX_RESULT_CHARS), warning };
}

/* 회의실 팀장 1명 호출 — ① 태블릿 LiteLLM → ② 제공자 직접 키(4키·백업) → ③ OpenRouter 무료 폴백 */
async function callLeader(leader: Leader, system: string, user: string, maxTokens: number): Promise<LeaderResult> {
  const base: LeaderResult = {
    id: leader.id,
    name: leader.name,
    emoji: leader.emoji,
    role: leader.role,
    provider: leader.provider,
    model: leader.model,
    head: !!leader.head,
    ok: false,
    ms: null,
    text: "",
  };
  let note: string | undefined;

  if (LITELLM_ENABLED) {
    const alias = litellmModelFor(leader.provider);
    try {
      const r = await postLiteLLM(alias, system, user, maxTokens, LITELLM_TIMEOUT_MS);
      if (r.ok) {
        const { text, warning } = probeText("openai", r);
        if (text) {
          return { ...base, provider: `litellm:${alias}`, model: alias, ok: true, ms: r.ms, text: clip(text, MAX_RESULT_CHARS), warning };
        }
        note = `LiteLLM(${alias}) 빈 응답`;
      } else {
        note = `LiteLLM(${alias}) HTTP ${r.status}`;
      }
    } catch (exc) {
      const e = exc as Error & { timeout?: boolean };
      note = `LiteLLM(${alias}) ${e?.timeout ? "타임아웃" : "연결 실패"}`;
    }
  }

  const direct = await callLeaderDirect(leader, system, user, maxTokens);
  if (direct.ok) {
    if (note) direct.warning = [note + " → 직접 호출", direct.warning].filter(Boolean).join(" · ");
    return direct;
  }

  // 마지막 그물: OpenRouter 무료 모델 (이미 openrouter 인 팀장은 위에서 시도했다)
  if (leader.provider !== "openrouter") {
    const or = await tryOpenRouter(system, user, maxTokens, LITELLM_TIMEOUT_MS);
    if (or.probe) {
      const { text, warning } = probeText("openai", or.probe);
      if (text) {
        return {
          ...base,
          provider: `openrouter:${or.model}`,
          model: or.model,
          ok: true,
          ms: or.probe.ms,
          text: clip(text, MAX_RESULT_CHARS),
          warning: [note, `${leader.provider} 직접 호출 실패 → OpenRouter 폴백`, warning]
            .filter(Boolean)
            .join(" · "),
        };
      }
    }
  }

  const reason = [note, direct.error].filter(Boolean).join(" · ");
  return { ...direct, error: reason || direct.error, errorCode: direct.errorCode || "unknown" };
}

// ────────────────────────────── 📺 유튜브 채널 분석 (action: "analyze_youtube") ──────────────────────────────
// 대시보드가 이미 읽어 둔 '실제 최신 수치'(브라우저가 보낸 요약 JSON)만 근거로 분석한다.
// 유튜브 API 를 다시 부르지 않으므로 한도를 쓰지 않고, 없는 수치는 모델이 지어내지 않도록
// 서버에서 한 번 더 다듬은 뒤 무료 AI 여러 곳을 순서대로 폴백한다(한 곳이 실패·타임아웃하면 다음 곳).
const ANALYZE_MAX_INPUT = 60_000;      // 요청 본문(대시보드 요약) 글자 상한
const ANALYZE_TIMEOUT_MS = 14_000;     // 모델 1곳당 응답 상한 — 5~10초 안에 첫 답을 받도록 짧게
const ANALYZE_MAX_OUTPUT = 3_200;      // 화면·복사용 분석문 상한
const ANALYZE_MAX_TOKENS = 1_500;

/**
 * 채널 분석·댓글 초안 폴백 순서 — 2026-12-03 실사용 순위를 따른다.
 * Gemini(2위·리서치) → Upstage(1위·한국어) → Cohere(3위·팩트) → Requesty(5위) → Groq(6위·빠른 보조) → OpenRouter(7위·예비)
 *   → KRAFTON Raon-1 mini(무료 preview) 마지막 그물 — 앞이 전부 막혔을 때만 쓴다.
 */
const ANALYSTS: (Leader & { label: string })[] = [
  {
    id: "analyze-gemini", name: "Gemini", emoji: "🤖", role: "채널 분석",
    provider: "gemini", secret: "GEMINI_API_KEY", model: "gemini-3.5-flash-lite",
    lens: "", label: "Gemini 3.5 Flash Lite",
  },
  {
    id: "analyze-groq", name: "Groq", emoji: "🤖", role: "채널 분석",
    provider: "groq", secret: "GROQ_API_KEY", model: "openai/gpt-oss-120b",
    lens: "", label: "Groq GPT-OSS 120B",
  },
  {
    id: "analyze-upstage", name: "Upstage", emoji: "🤖", role: "채널 분석",
    provider: "upstage", secret: "UPSTAGE_API_KEY", model: "solar-pro4",
    lens: "", label: "Upstage Solar Pro 4",
  },
  {
    id: "analyze-cohere", name: "Cohere", emoji: "🤖", role: "채널 분석",
    provider: "cohere", secret: "COHERE_API_KEY", model: "command-a-03-2025",
    lens: "", label: "Cohere Command A",
  },
  {
    id: "analyze-requesty", name: "Requesty", emoji: "🤖", role: "채널 분석",
    provider: "requesty", secret: "REQUESTY_API_KEY", model: "google/gemma-4-31b-it",
    lens: "", label: "Requesty · Gemma 4 31B",
  },
  // OpenRouter 무료 폴백 — 위 다섯 곳이 전부 막혔을 때의 그물.
  // 두 모델 모두 추론 토큰을 먼저 쓰므로 max_tokens 는 분석 경로에서 1,500 으로 보낸다.
  {
    id: "analyze-openrouter-nemotron", name: "OpenRouter", emoji: "🤖", role: "채널 분석",
    provider: "openrouter", secret: "OPENROUTER_API_KEY", model: "nvidia/nemotron-3.5-lightning:free",
    lens: "", label: "OpenRouter Nemotron 3.5",
  },
  {
    id: "analyze-openrouter-gemma", name: "OpenRouter", emoji: "🤖", role: "채널 분석",
    provider: "openrouter", secret: "OPENROUTER_API_KEY", model: "google/gemma-4-31b-it:free",
    lens: "", label: "OpenRouter Gemma 4 31B",
  },
  // KRAFTON Raon-1 mini — 한시적 무료 preview. 위 제공자가 전부 실패했을 때만 쓰는 마지막 그물.
  // 사고(reasoning)가 기본이라 postLeader 에서 reasoning_effort:"none" 으로 끈다(안 그러면 답이 빔).
  {
    id: "analyze-raon", name: "Raon", emoji: "🤖", role: "채널 분석",
    provider: "raon", secret: "RAON_API_KEY", model: "raon-1-mini",
    lens: "", label: "KRAFTON Raon-1 mini",
  },
];

function txt(v: unknown, n: number): string {
  return String(v == null ? "" : v).replace(/\s+/g, " ").trim().slice(0, n);
}
function numOrNull(v: unknown): number | null {
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}
function arr(v: unknown): any[] {
  return Array.isArray(v) ? v : [];
}

/** 브라우저가 보낸 대시보드 요약을 필요한 필드만 남겨 다듬는다(길이·개수 상한) */
function sanitizeYtData(raw: Dict): Dict {
  const channels = arr(raw.channels).slice(0, 6).map((c: Dict) => ({
    key: txt(c && c.key, 12),
    name: txt(c && (c.name || c.label), 40),
    subscribers: numOrNull(c && c.subscribers),
    views: numOrNull(c && c.views),
    videoCount: numOrNull(c && (c.videoCount ?? (Array.isArray(c.videos) ? null : c.videos))),
    views7d: numOrNull(c && c.views7d),
    prevViews7d: numOrNull(c && c.prevViews7d),
    changePct: numOrNull(c && c.changePct),
    minutesWatched7d: numOrNull(c && c.minutesWatched7d),
    avgViews: numOrNull(c && c.avgViews),
    hotCount: numOrNull(c && c.hotCount),
    unanswered: numOrNull(c && c.unanswered),
    days: arr(c && c.days).slice(-7).map((d: Dict) => ({ date: txt(d && d.date, 10), views: numOrNull(d && d.views) })),
    videosSample: arr(c && c.videos).slice(0, 20).map((v: Dict) => ({
      title: txt(v && v.title, 110),
      publishedAt: txt(v && v.publishedAt, 30),
      views: numOrNull(v && v.views),
      likes: numOrNull(v && v.likes),
      comments: numOrNull(v && v.comments),
      durationSeconds: numOrNull(v && v.durationSeconds),
      isShort: !!(v && v.isShort),
      hot: !!(v && v.hot),
      vsAvg: numOrNull(v && v.vsAvg),
      privacy: txt(v && v.privacy, 12),
    })),
    commentsSample: arr(c && c.comments).slice(0, 6).map((cm: Dict) => ({
      author: txt(cm && cm.author, 40),
      text: txt(cm && cm.text, 160),
      videoTitle: txt(cm && cm.videoTitle, 90),
      publishedAt: txt(cm && cm.publishedAt, 30),
      likes: numOrNull(cm && cm.likes),
    })),
  }));
  return {
    fetchedAt: txt(raw.fetchedAt, 40),
    scope: txt(raw.scope, 20) || "all",
    scopeLabel: txt(raw.scopeLabel, 80) || "전체 채널",
    totals: {
      channels: numOrNull(raw.channelsCount) ?? channels.length,
      subscribers: numOrNull(raw.subscribers),
      views7d: numOrNull(raw.views7d),
      prevViews7d: numOrNull(raw.prevViews7d),
      changePct: numOrNull(raw.changePct),
      hoursWatched7d: numOrNull(raw.hoursWatched7d),
      unanswered: numOrNull(raw.unanswered),
      hot: numOrNull(raw.hot),
    },
    channels,
  };
}

const ANALYZE_SYSTEM = `너는 유튜브 쇼츠 채널을 직접 운영하는 채널 기획자이자 데이터 분석가다.
아래 '실제 채널 데이터'에 들어 있는 숫자만 근거로 분석한다. 지켜야 할 선:
- 데이터에 없는 수치·영상·댓글·사건을 절대 만들지 않는다. 값이 비어 있으면 '데이터 없음'이라고 쓴다.
- 반응을 해석할 때는 근거가 된 숫자(조회수·좋아요·댓글·평균 대비 배수·7일 증감률)를 함께 적는다.
- 영상 제목은 데이터에 있는 제목을 그대로 인용하고, 없으면 인용하지 않는다.
- 지표 이름은 한국어로 쓴다(조회수·좋아요·댓글·최근 7일 조회수·시청시간·평균 대비 배수).
  JSON 키 이름(views7d·commentsSample·hot 등)을 그대로 쓰지 않는다.
- 인사말·자기소개·마무리 인사 없이 본론만, 한국어 마크다운으로 쓴다.
- 썸네일 문구와 제목을 낼 때는 역할을 나눈다: 썸네일은 결과·숫자·인물만 2~5단어로 박은 충격 포인트, 제목은 왜·어떻게·상황을 푼 맥락. 둘이 같은 말을 되풀이하지 않는다.`;

function analyzeUserPrompt(digest: Dict): string {
  return [
    "# 분석 대상",
    `범위: ${digest.scopeLabel}`,
    `데이터 기준 시각: ${digest.fetchedAt || "(표시 없음)"}`,
    "",
    "# 실제 채널 데이터 (JSON · 대시보드가 방금 읽은 값)",
    JSON.stringify(digest, null, 1),
    "",
    "# 이 형식으로만 답한다",
    "### 1. 터진 영상 vs 부진한 영상",
    "- 제목·주제·반응 패턴을 비교해 3~5줄. 각 줄에 근거 숫자(조회·좋아요·평균 대비 배수)를 붙인다.",
    "### 2. 채널별 강점과 당장 손볼 것",
    "- **채널명** — 강점: … / 손볼 것: … (채널마다 1줄)",
    "### 3. 다음 쇼츠 추천",
    "- 소재 2~3개. 소재마다 아래 세 줄을 순서대로 쓴다.",
    "  - 2초 훅: … (영상 첫 문장 1개)",
    "  - 썸네일 문구: … (2~5단어. 결과·숫자·인물만 짧게 박아 정지 상태에서 눈길을 잡는 '충격 포인트') — 설명·서술형 문장 금지",
    "  - 제목: … (왜·어떻게·상황이 무엇인지를 조금 풀어 쓴 '맥락'. 과장 없이, 클릭한 뒤 영상 안에서 납득되는 정보로 연결)",
    "- 썸네일 문구와 제목은 역할을 나눈다. 같은 말을 되풀이하지 말고, 썸네일은 결과·숫자·인물만 박은 충격 포인트, 제목은 그 포인트가 왜·어떻게 생겼는지 푼 맥락으로 쓴다.",
    "  예) 썸네일 '6만 5천 개 팔림' ↔ 제목 '엄마가 싸준 도시락, 하루 6만 5천 개 팔린 이유' / 썸네일 '마마가 상 받은 날' ↔ 제목 '헬스장 마마가 결국 상 타낸 이유'",
    "### 데이터 한계",
    "- 비어 있거나 비교할 수 없는 지표가 있으면 1줄로 밝힌다.",
    "",
    "분량은 600~1,200자. 표는 쓰지 말고 목록으로 쓴다.",
  ].join("\n");
}

/* 모델이 JSON 키 이름을 그대로 쓸 때가 있어, 화면에 보이기 전에 한국어 지표 이름으로 바꾼다 */
const METRIC_LABELS: [RegExp, string][] = [
  [/\bcommentsSample\b/g, "댓글"],
  [/\bvideosSample\b/g, "영상"],
  [/\bviews7d\b/g, "최근 7일 조회수"],
  [/\bprevViews7d\b/g, "직전 7일 조회수"],
  [/\bminutesWatched7d\b/g, "7일 시청시간"],
  [/\bhoursWatched7d\b/g, "7일 시청시간"],
  [/\bchannelsCount\b/g, "채널 수"],
  [/\bchangePct\b/g, "7일 증감률"],
  [/\bvideoCount\b/g, "영상 수"],
  [/\bavgViews\b/g, "평균 조회수"],
  [/\bvsAvg\b/g, "평균 대비 배수"],
  [/\bunanswered\b/g, "미응답 댓글"],
  [/\bhotCount\b/g, "급상승"],
  [/\bsubscribers\b/g, "구독자"],
  [/\bhot\b/g, "급상승"],
  [/\bdays\b/g, "일별 조회수"],
  [/\bprivacy\b/g, "공개 상태"],
];
function humanizeMetrics(text: string): string {
  let out = String(text || "");
  out = out.replace(/\(\s*(?:hot|isShort|privacy)\s*:\s*(?:true|false|\"[a-z]+\")\s*\)/g, "");
  for (const [re, label] of METRIC_LABELS) out = out.replace(re, label);
  out = out.replace(/`([^`\n]{1,24})`/g, "$1"); // 코드 표시(백틱)는 벗긴다
  // '댓글 샘플(댓글)' 처럼 치환 뒤 괄호만 겹친 경우를 정리
  out = out.replace(/\(\s*(?:댓글|영상|최근 7일 조회수|직전 7일 조회수|7일 시청시간|7일 증감률|영상 수|평균 조회수|평균 대비 배수|미응답 댓글|급상승|구독자|일별 조회수|공개 상태)\s*\)/g, "");
  return out;
}

/** 제공자 응답에서 본문 텍스트만 뽑는다(회의실 callLeader 와 같은 규칙) */
function probeText(provider: string, r: Probe): { text: string; warning?: string } {
  let text = "";
  let warning: string | undefined;
  if (provider === "gemini") {
    const d = r.json || {};
    const cand = (d.candidates || [])[0] || {};
    const parts = (cand.content && cand.content.parts) || [];
    text = parts.map((p: Dict) => String(p.text || "")).join("").trim();
    if (!text) {
      const blocked = (d.promptFeedback && d.promptFeedback.blockReason) || cand.finishReason;
      warning = blocked ? `응답 없음 (${blocked})` : "응답 본문이 비어 있음";
    } else if (cand.finishReason === "MAX_TOKENS") {
      warning = "길이 한도로 문장이 잘렸습니다";
    }
  } else if (provider === "cohere") {
    const d = r.json || {};
    const msg = d.message || {};
    if (Array.isArray(msg.content)) {
      text = msg.content.map((c: Dict) => String(c.text || "")).join("").trim();
    } else if (typeof msg.content === "string") {
      text = msg.content.trim();
    }
    if (!text && d.text) text = String(d.text).trim();
    if (!text) warning = "응답 본문이 비어 있음";
    else if (d.finish_reason === "MAX_TOKENS") warning = "길이 한도로 문장이 잘렸습니다";
  } else {
    const d = r.json || {};
    const choice = (d.choices || [])[0] || {};
    const content = (choice.message && choice.message.content) || "";
    text = (typeof content === "string" ? content : "").trim();
    if (!text) warning = "응답 본문이 비어 있음";
    else if (choice.finish_reason === "length") warning = "길이 한도로 문장이 잘렸습니다";
  }
  return { text, warning };
}

type AnalyzeAttempt = {
  provider: string;
  label: string;
  model: string;
  ok: boolean;
  ms: number;
  error?: string;
  errorCode?: string;
};

async function runYoutubeAnalysis(digest: Dict, scope: string): Promise<Dict> {
  const t0 = Date.now();
  const system = ANALYZE_SYSTEM;
  const user = analyzeUserPrompt(digest);
  const attempts: AnalyzeAttempt[] = [];

  // 1순위: 태블릿 LiteLLM (설정돼 있을 때만) — 실패하면 아래 5곳+OpenRouter 로 이어진다
  if (LITELLM_ENABLED) {
    const alias = litellmModelFor("gemini");
    try {
      const r = await postLiteLLM(alias, system, user, ANALYZE_MAX_TOKENS, ANALYZE_TIMEOUT_MS);
      const { text, warning } = r.ok ? probeText("openai", r) : { text: "", warning: undefined };
      if (text) {
        attempts.push({ provider: "litellm", label: `태블릿 LiteLLM ${alias}`, model: alias, ok: true, ms: r.ms });
        return {
          ok: true,
          action: "analyze_youtube",
          scope,
          scopeLabel: digest.scopeLabel,
          dataAt: digest.fetchedAt || null,
          provider: "litellm",
          providerLabel: `태블릿 LiteLLM · ${alias}`,
          model: alias,
          text: clip(humanizeMetrics(text), ANALYZE_MAX_OUTPUT),
          warning: warning || null,
          elapsedMs: Date.now() - t0,
          attempts,
        };
      }
      attempts.push({
        provider: "litellm", label: `태블릿 LiteLLM ${alias}`, model: alias, ok: false, ms: r.ms,
        error: r.ok ? (warning || "응답 본문이 비어 있음") : `HTTP ${r.status}${errorNote(r.json, r.text) ? " · " + errorNote(r.json, r.text) : ""}`,
        errorCode: r.ok ? "empty" : (r.status === 429 || r.status === 402 ? "limited" : (r.status >= 500 ? "server" : "http")),
      });
    } catch (exc) {
      const e = exc as Error & { timeout?: boolean };
      attempts.push({
        provider: "litellm", label: `태블릿 LiteLLM ${alias}`, model: alias, ok: false, ms: 0,
        error: e?.timeout ? e.message : scrubKeys(e?.message || "연결 실패"),
        errorCode: e?.timeout ? "timeout" : "network",
      });
    }
  }

  for (const analyst of ANALYSTS) {
    if (Date.now() - t0 > 45_000) break; // 8곳 폴백에 시간을 다 쓰지 않는다
    const keys = leaderKeys(analyst);
    if (!keys.length) {
      attempts.push({ provider: analyst.provider, label: analyst.label, model: analyst.model, ok: false, ms: 0, error: `Secret '${analyst.secret}' 미설정`, errorCode: "secret_missing" });
      continue;
    }
    // Gemini 는 무료 키를 여러 개 돌려 쓴다 — 한도(429)·과부하(503)면 바로 다음 키로
    for (const key of keys) {
      let r: Probe | null = null;
      let lastError: (Error & { timeout?: boolean }) | null = null;
      try {
        r = await postLeader(analyst, key, system, user, ANALYZE_MAX_TOKENS, ANALYZE_TIMEOUT_MS);
      } catch (exc) {
        lastError = exc as Error & { timeout?: boolean };
        r = null;
      }
      if (!r) {
        attempts.push({
          provider: analyst.provider, label: analyst.label, model: analyst.model, ok: false, ms: 0,
          error: lastError && lastError.timeout ? lastError.message : scrubKeys((lastError && lastError.message) || "네트워크 오류"),
          errorCode: lastError && lastError.timeout ? "timeout" : "network",
        });
        continue;
      }
      if (!r.ok) {
        const note = errorNote(r.json, r.text);
        attempts.push({
          provider: analyst.provider, label: analyst.label, model: analyst.model, ok: false, ms: r.ms,
          error: `HTTP ${r.status}${note ? " · " + note : ""}`,
          errorCode: r.status === 429 || r.status === 402 ? "limited" : (r.status >= 500 ? "server" : "http"),
        });
        if (isRetryableStatus(r.status)) continue; // 다음 키(또는 다음 제공자)
        break;                                     // 다시 불러도 같은 답 → 다음 제공자
      }
      const { text, warning } = probeText(analyst.provider, r);
      if (!text) {
        attempts.push({
          provider: analyst.provider, label: analyst.label, model: analyst.model, ok: false, ms: r.ms,
          error: warning || "응답 본문이 비어 있음", errorCode: "empty",
        });
        continue;
      }
      attempts.push({ provider: analyst.provider, label: analyst.label, model: analyst.model, ok: true, ms: r.ms });
      return {
        ok: true,
        action: "analyze_youtube",
        scope,
        scopeLabel: digest.scopeLabel,
        dataAt: digest.fetchedAt || null,
        provider: analyst.provider,
        providerLabel: analyst.label,
        model: analyst.model,
        text: clip(humanizeMetrics(text), ANALYZE_MAX_OUTPUT),
        warning: warning || null,
        elapsedMs: Date.now() - t0,
        attempts,
      };
    }
  }

  return {
    ok: false,
    action: "analyze_youtube",
    scope,
    scopeLabel: digest.scopeLabel,
    message: "무료 AI가 모두 응답하지 못했습니다. 잠시 뒤 다시 시도해 주세요.",
    elapsedMs: Date.now() - t0,
    attempts,
  };
}

// ────────────────────────────── 💬 댓글 답글 초안 (action: "comment_reply_draft") ──────────────────────────────
// 유튜브 대시보드의 '✨ AI 답글 초안' 버튼 — 미응답 댓글 하나에 달 짧은 답글을 무료 AI 로 쓴다.
// 실제 등록은 get-youtube-dashboard(action:'reply')가 그 채널 토큰으로 하므로 여기서는 글만 만든다.
const REPLY_DRAFT_TIMEOUT_MS = 14_000;
const REPLY_DRAFT_MAX_TOKENS = 400;
const REPLY_DRAFT_MAX_CHARS = 400;

function replyDraftLang(channel: unknown): "ko" | "ja" {
  // 2026-12-05 ショッと見て → 엑스의 고백. 12-06부터 한국어 채널이라 jp 도 한국어로 답한다.
  const k = String(channel == null ? "kr" : channel).trim().toLowerCase();
  return k === "ja" ? "ko" : "ko";
}

const REPLY_DRAFT_SYSTEM = `너는 유튜브 쇼츠 채널 주인을 대신해 시청자 댓글에 다는 짧은 답글을 쓴다.
지켜야 할 것:
- 인사·자기소개·설명 없이 답글 본문만 쓴다. 따옴표·머리말·해설을 붙이지 않는다.
- 1~2문장. 한국어는 90자 이내, 일본어는 70자 이내.
- 댓글에 실제로 적힌 내용에만 반응한다. 영상 내용·사실·약속을 새로 만들어 내지 않는다.
- 한국어는 정중한 '~요'체, 일본어는 です・ます체. 이모지는 0~1개만.
- 광고·링크·구독 강요·개인정보 요청은 쓰지 않는다.`;

function cleanReplyDraft(raw: string): string {
  let t = String(raw || "")
    .replace(/```[a-z]*\s*/gi, "")
    .replace(/```/g, "")
    .replace(/^\s*(답글|답변|reply|コメント|返信)\s*[:：]\s*/i, "")
    .replace(/^["'“”‘’「」]+|["'“”‘’「」]+$/g, "")
    .replace(/\s+/g, " ")
    .trim();
  if (t.length > REPLY_DRAFT_MAX_CHARS) t = t.slice(0, REPLY_DRAFT_MAX_CHARS).trim();
  return t;
}

async function runCommentReplyDraft(input: Dict): Promise<Dict> {
  const t0 = Date.now();
  const lang = replyDraftLang(input.channel);
  const comment = (input.comment && typeof input.comment === "object") ? input.comment : {};
  const author = txt(comment.author, 40);
  const text = txt(comment.text, 600);
  const videoTitle = txt(comment.videoTitle, 120);
  const channelName = txt(input.channelLabel, 40) ||
    (lang === "ja" ? "엑스의 고백" : "별별해외이슈");

  const system = REPLY_DRAFT_SYSTEM;
  const user = [
    "# 답글을 달 댓글",
    `채널: ${channelName}`,
    `답글 언어: ${lang === "ja" ? "일본어" : "한국어"}`,
    `작성자: ${author || "(표시 없음)"}`,
    `댓글: ${text || "(내용 없음)"}`,
    videoTitle ? `영상 제목: ${videoTitle}` : "",
    "",
    lang === "ja"
      ? "이 댓글에 다는 답글 본문만 일본어로 써라."
      : "이 댓글에 다는 답글 본문만 한국어로 써라.",
  ].filter(Boolean).join("\n");

  const attempts: AnalyzeAttempt[] = [];
  for (const analyst of ANALYSTS) {
    if (Date.now() - t0 > 40_000) break; // 답글 초안에 40초를 다 쓰지 않는다
    const keys = leaderKeys(analyst);
    if (!keys.length) {
      attempts.push({ provider: analyst.provider, label: analyst.label, model: analyst.model, ok: false, ms: 0, error: `Secret '${analyst.secret}' 미설정`, errorCode: "secret_missing" });
      continue;
    }
    for (const key of keys) {
      let r: Probe | null = null;
      let lastError: (Error & { timeout?: boolean }) | null = null;
      try {
        r = await postLeader(analyst, key, system, user, REPLY_DRAFT_MAX_TOKENS, REPLY_DRAFT_TIMEOUT_MS);
      } catch (exc) {
        lastError = exc as Error & { timeout?: boolean };
        r = null;
      }
      if (!r) {
        attempts.push({
          provider: analyst.provider, label: analyst.label, model: analyst.model, ok: false, ms: 0,
          error: lastError && lastError.timeout ? lastError.message : scrubKeys((lastError && lastError.message) || "네트워크 오류"),
          errorCode: lastError && lastError.timeout ? "timeout" : "network",
        });
        continue;
      }
      if (!r.ok) {
        attempts.push({
          provider: analyst.provider, label: analyst.label, model: analyst.model, ok: false, ms: r.ms,
          error: `HTTP ${r.status}${errorNote(r.json, r.text) ? " · " + errorNote(r.json, r.text) : ""}`,
          errorCode: r.status === 429 || r.status === 402 ? "limited" : (r.status >= 500 ? "server" : "http"),
        });
        if (isRetryableStatus(r.status)) continue;
        break;
      }
      const { text: rawText } = probeText(analyst.provider, r);
      const draft = cleanReplyDraft(rawText);
      if (!draft) {
        attempts.push({ provider: analyst.provider, label: analyst.label, model: analyst.model, ok: false, ms: r.ms, error: "빈 초안", errorCode: "empty" });
        continue;
      }
      attempts.push({ provider: analyst.provider, label: analyst.label, model: analyst.model, ok: true, ms: r.ms });
      return {
        ok: true,
        action: "comment_reply_draft",
        lang,
        draft,
        commentId: txt(input.commentId, 80) || null,
        provider: analyst.provider,
        providerLabel: analyst.label,
        model: analyst.model,
        elapsedMs: Date.now() - t0,
        attempts,
      };
    }
  }

  return {
    ok: false,
    action: "comment_reply_draft",
    lang,
    message: "무료 AI가 답글 초안을 쓰지 못했습니다. 잠시 뒤 다시 시도해 주세요.",
    elapsedMs: Date.now() - t0,
    attempts,
  };
}

// ────────────────────────────── 🎬 쇼츠 제작실 (action: "shorts_studio") ──────────────────────────────
// 주제만 넣으면 채널별 '노션 최신 지침서'를 실시간으로 읽어
// 썸네일 문구 · 제목 · 상단 고정 제목 · 내레이션 대본 · 고정 댓글 · 설명란을 한 세트로 뽑고,
// 별도 무료 AI 검수자에게 도파민 점수(7/10 미만 = 반려)를 받는다.
// 같은 응답에 유튜브 클립 검색어 · 검색 링크 · (시크릿이 있으면) 실제 영상 후보까지 담는다.
// AI 키 · 노션 키 · 유튜브 토큰은 Edge Function Secrets 에만 있고 브라우저로 오지 않는다.
type ShortsKey = "kr" | "jp" | "sk" | "rescenews" | "gt";

type ShortsChannelSpec = {
  key: ShortsKey;
  flag: string;
  name: string;
  sub: string;
  lang: string;        // 대본 언어
  ytLang: string;      // 유튜브 검색 relevanceLanguage
  target: string;      // 길이 목표(사람이 읽는 문구)
  minChars: number;
  maxChars: number;
  lengthNote: string;
  rules: string;
  skMode?: "rescene" | "general";
};

const SS_MAX_TOPIC = 500;
const SS_MAX_NOTES = 2_000;
const SS_WRITE_TIMEOUT_MS = 16_000;   // 글쓰기 모델 1곳당
const SS_REVIEW_TIMEOUT_MS = 12_000;  // 검수 모델 1곳당
const SS_MAX_TOKENS = 2_600;
const SS_GUIDE_TTL_MS = 10 * 60 * 1000;  // 노션 지침서 캐시 10분
const SS_CLIP_TTL_MS = 10 * 60 * 1000;   // 같은 검색어 캐시 10분
const SS_CNVMP3 = "https://cnvmp3.com/v55";

const SS_GUIDE_PAGES = {
  master: "42184f0c-8f19-81be-98cc-df39e743cb20",   // 02 - 채널 규칙 요약 (마스터 지침서)
  sk: "42684f0c-8f19-812d-81c5-efe87c84c0b0",       // 리센느(숏까뜨) 쇼츠 제작 지침서
};

// 01 - 이미 올린 쇼츠 목록 (중복 금지) — 추천 주제가 이미 올린 소재를 다시 내지 않게 읽는다
const SS_PUBLISHED_PAGE = "42184f0c-8f19-8187-afd8-fd2c0b0a9694";
const SS_IDEA_TTL_MS = 10 * 60 * 1000;
const SS_MAX_CLIPS = 8;

const SS_CHANNEL_ALIAS: Dict = {
  kr: "kr",
  jp: "jp",
  sk: "sk",
  shortkkatte: "sk",
  shortkkat: "sk",
  rescenews: "rescenews",
  rescene: "rescenews",
  rs: "rescenews",
  gt: "gt",
  roomtv: "gt",
  room_tv21: "gt",
  방구석테레비: "gt",
  방구석: "gt",
  그때시네: "gt",
};

/** 채널 키를 정규화한다(별칭 shortkkatte·rs 등 → 내부 키). 숏까뜨는 skMode('rescene'|'general') 지원 */
function ssSpecOf(key: unknown, skModeRaw?: unknown): ShortsChannelSpec {
  const raw = String(key == null ? "" : key).trim();
  const want = SS_CHANNEL_ALIAS[raw.toLowerCase()] || SS_CHANNEL_ALIAS[raw] || raw.toLowerCase();
  const base = SHORTS_CHANNELS.find((c) => c.key === want) || SHORTS_CHANNELS[0];
  if (base.key !== "sk") return base;
  const skMode: "rescene" | "general" = String(skModeRaw || "").toLowerCase() === "general" ? "general" : "rescene";
  if (skMode === "general") {
    return {
      ...base,
      skMode: "general",
      sub: "한국어 · 연예·이슈 종합 30~45초",
      rules: [
        "- 채널 범위: 특정 그룹에 한정하지 않는 한국 연예·아이돌·레전드 예능·이슈 종합 쇼츠. 출연자·당사자의 실제 육성/대사와 현장 클립이 있는 소재를 다룬다(리센느 전용 제한 없음).",
        base.rules.replace(/멤버의 실제 대사/g, "출연자의 실제 대사"),
      ].join("\n"),
    };
  }
  return {
    ...base,
    skMode: "rescene",
    sub: "한국어 · 리센느(RESCENE) 집중 30~45초",
    rules: [
      "- 채널 범위: 걸그룹 리센느(RESCENE — 원이·리브·미나미·메이·제나) 집중 쇼츠. 반드시 리센느 멤버의 실제 무대·예능·라디오·브이로그·비하인드 육성 클립 소재를 다룬다.",
      base.rules,
    ].join("\n"),
  };
}

const SHORTS_CHANNELS: ShortsChannelSpec[] = [
  {
    key: "kr",
    flag: "🇰🇷",
    name: "별별해외이슈",
    sub: "한국어 · 해외 문화차이·이슈 25초 도파민 포맷",
    lang: "한국어",
    ytLang: "ko",
    target: "25초 기본(공백 포함 130~150자) · 내용이 탄탄하면 25~45초(최대 200자)",
    minChars: 110,
    maxChars: 215,
    lengthNote: "25초 기본 · 130~150자가 가장 좋고, 내용이 탄탄하면 45초까지 늘려도 됩니다.",
    rules: [
      "- 구조: 0~4초 충격 투하(인사·배경 설명 없이 가장 자극적인 사실/수치) → 4~11초 갈등·극단적 대비 → 11~19초 팩트·숫자 쐐기(실제 통계·외신 2~3개) → 19~25초 논란 유발 질문 1개. 12~15초에 반전 1회.",
      "- 마지막 2초의 질문은 고정 댓글의 질문과 같은 것이어야 한다.",
      "- 모든 숫자는 한글 독음으로 적는다(1,200원 → 천이백 원, 42% → 사십이 퍼센트). 영어 단어·영문 약자 금지, 고유명사는 한글 발음.",
      "- 사실 근거에 없는 수치를 새로 만들지 않는다. 확인할 수 없으면 수치 없이 사실만 쓴다.",
      "- 🔥 순딩 차단 4대 규칙: (1) 도파민 7/10 미만은 무조건 반려 (2) 중립·양비론 금지 — '어디가 나을까', '장단점이 있다' 같은 순한 마무리 대신 한쪽을 직설적으로 찌르는 대비(요금 폭탄·두 배 차이·반 토막)만 (3) 첫 문장과 썸네일 문구부터 가장 매운 안으로 뽑고 그 안으로 본문을 쓴다 (4) 사실은 100% 원문, 그 사실을 전하는 말투만 200% 맵게.",
      "- 상단 고정 제목: 2줄, 각 12자 안팎(공백 포함 18자 이내 권장). 1줄은 상황, 2줄은 반전·결론.",
      "- 썸네일 문구는 결과·숫자·인물만 2~5단어로 박고(설명·서술 금지), 제목은 왜·어떻게·상황을 푼 맥락을 맡는다. 둘이 같은 말을 반복하지 않는다.",
      "- 고정 댓글: 대본에서 아낀 가장 매운 비하인드 팩트 1줄 + 1️⃣ vs 2️⃣ 양자택일 도발 질문 + 구독 유도 1줄.",
      "- 설명란: 결론 요약 2줄 + 구독 유도 1줄 → 구분선 → 📌 숫자·기사 출처 / 🎬 클립 출처 / 🎵 BGM / #shorts 포함 해시태그 6~8개.",
      "- 영문 제목·설명(현지화용)도 함께 낸다.",
    ].join("\n"),
  },
  {
    key: "jp",
    flag: "🗣",
    name: "엑스의 고백",
    sub: "한국어 · 40대 퇴직·자영업 현실 고백 30~60초",
    lang: "한국어",
    ytLang: "ko",
    target: "30~60초(대본 130~300자)",
    minChars: 110,
    maxChars: 330,
    lengthNote: "엑스의 고백은 40대 사장의 1인칭 고백입니다. 퇴직·창업·폐업·마진 같은 실제 숫자와 경험으로 30~60초를 채웁니다.",
    rules: [
      "- 채널 정체성: 40대 퇴직·자영업·현실 고백 한국어 채널. 퇴직금·창업 실패·폐업·임대료·마진·손익분기점처럼 사장이 직접 겪은 숫자와 장면을 1인칭으로 털어놓는다.",
      "- 구조: 첫 2초 결과·숫자 훅(예: '퇴직금 팔천이백만 원, 여섯 달 만에 0원') → 4~15초 그날의 장면·선택 → 15~35초 숫자로 드러난 진짜 이유 → 마지막 한 줄 자문·질문.",
      "- 대본·자막·제목·고정 댓글·설명란은 모두 한국어. 딱딱한 정보 전달이 아니라 사장이 술자리에서 털어놓는 말투로 쓴다.",
      "- 사실 근거에 없는 수치를 만들지 않는다. 확인할 수 없으면 수치 없이 경험만 쓴다.",
      "- 자영업자를 조롱하거나 실패를 비웃는 표현 금지. 같은 처지의 시청자가 공감하고 댓글로 자기 이야기를 쓰게 만든다.",
      "- 상단 고정 제목: 2줄, 각 12자 안팎. 1줄 상황, 2줄 반전·결론.",
      "- 썸네일 문구는 숫자·결과만 2~5단어, 제목은 맥락을 푼다. 서로 같은 말을 반복하지 않는다.",
      "- 고정 댓글: 공감 유도 1줄 + 1️⃣ vs 2️⃣ 질문 + 구독 유도 1줄.",
      "- 영어 제목·설명도 함께 낸다(현지화용).",
    ].join("\n"),
  },
  {
    key: "gt",
    flag: "📺",
    name: "방구석테레비",
    sub: "한국어 · 추억의 드라마 명장면 30~60초",
    lang: "한국어",
    ytLang: "ko",
    target: "30~60초(대본 120~300자 + 실제 명장면 클립)",
    minChars: 100,
    maxChars: 320,
    lengthNote: "방구석테레비는 옛 드라마 실제 명장면 클립이 주인공입니다. 내레이션은 도입·마무리만 짧게 두고 본편은 실제 장면과 대사로 갑니다.",
    rules: [
      "- 채널 정체성: 추억의 한국 드라마·명장면 채널(구 그때시네). 옛 드라마의 실제 방송 클립을 다시 보게 만드는 회상·감정 소재.",
      "- 구조: 첫 2초 가장 센 명장면 대사·장면 → 인물·상황 설명 → 그 장면이 지금도 회자되는 이유 → 마지막 한 줄 여운.",
      "- 100% 실제 방송 영상 클립으로 만든다. 정지 사진·글씨 카드로만 채우지 않는다.",
      "- 대사는 실제로 들리는 것만 쓴다(대본에는 (자막) 표시). 들리지 않는 대사를 만들지 않는다.",
      "- 출처(방송사·회차·원본 방송일)를 설명란에 적는다. 저작권이 있는 클립은 길이를 짧게 끊어 쓴다.",
      "- 상단 고정 제목: 2줄, 각 12자 안팎. 1줄 장면, 2줄 감정·의미.",
      "- 고정 댓글: 추억 공감 1줄 + 1️⃣ vs 2️⃣ 질문 + 구독 유도 1줄.",
      "- 영어 제목·설명도 함께 낸다(현지화용).",
    ].join("\n"),
  },
  {
    key: "sk",
    flag: "🎬",
    name: "숏까뜨",
    sub: "한국어 · 연예·이슈 30~45초",
    lang: "한국어",
    ytLang: "ko",
    target: "30~45초 권장(최대 50초 엄수 · 내레이션 120~270자 + 실제 클립·자막)",
    minChars: 100,
    maxChars: 320,
    lengthNote: "숏까뜨는 내레이션이 짧습니다(도입·마무리만). 본편은 실제 클립과 자막으로 채워 30~45초를 만듭니다.",
    rules: [
      "- 길이: 30~45초 권장, 50초를 넘기지 않는다. 길이는 대본 글자수로 조절한다.",
      "- 구성: 도입 상황 설명 → 본편(실제 육성·자막 중심) → 마무리 정리·짧은 여운. 도입·마무리만 내레이션, 본편은 실제 대사와 자막으로 간다.",
      "- 멤버의 실제 대사를 요약·추측해 읽지 않는다. 들리지 않는 대사를 만들지 않는다(대본에는 (자막) 표시로 실제 육성 구간을 적는다).",
      "- 100% 실제 현장 영상 클립으로 만드는 채널이다. 정지 사진·글씨 카드로만 만들 수 있는 구성은 쓰지 않는다.",
      "- 확인된 사실만 쓴다. 열애·사건·논란을 루머로 단정하지 않고, 출처가 없으면 '확인 필요'로 남긴다.",
      "- 상단 제목: 2줄, 각 12자 안팎. 1줄 상황, 2줄 반전·결론.",
      "- 유튜브 제목 15~19자, 매운맛·궁금증형. 영어·일본어 제목도 함께 낸다.",
      "- 썸네일 문구는 숫자·결과·인물만 2~5단어, 제목은 맥락. 둘이 같은 말을 반복하지 않는다.",
      "- 고정 댓글: 궁금증 유발 1줄 + 1️⃣ vs 2️⃣ 질문 + 구독 유도 1줄.",
      "- 도파민 7/10 미만은 반려. 팬덤·안티 어느 쪽도 근거 없이 비하하지 않는다.",
    ].join("\n"),
  },
  {
    key: "rescenews",
    flag: "🎤",
    name: "리센뉴스",
    sub: "한국어 · 리센느·K팝 연예 뉴스 25~45초",
    lang: "한국어",
    ytLang: "ko",
    target: "25~45초(내레이션 120~270자 + 실제 클립·자막)",
    minChars: 90,
    maxChars: 300,
    lengthNote: "리센뉴스는 리센느·K팝 연예 뉴스 전용 채널입니다. 숫자·랭킹·반응으로 짧게 끊습니다.",
    rules: [
      "- 채널 성격: 리센느(RESCENE)를 중심으로 K팝·연예 뉴스를 다루는 뉴스형 쇼츠. 근거는 기사·공식 발표·방송 클립이다.",
      "- 구조: 0~4초 숫자·랭킹 훅(예: '브랜드평판 1위, 2위와 두 배 차이') → 4~15초 근거 수치·순위 → 15~25초 반응·해석 → 마지막 한 줄 질문.",
      "- 확인된 기사·발표에 있는 수치와 사실만 쓴다. 루머·미확인 열애설·악플성 추측은 쓰지 않고, 출처가 없으면 수치 없이 사실만 쓴다.",
      "- 100% 실제 클립·화면(방송·무대·기사 캡처)으로 만든다. 정지 사진·글씨 카드만으로 채우지 않는다.",
      "- 팬덤·안티 어느 쪽도 근거 없이 비하하지 않는다. 특정 멤버를 조롱하는 표현 금지.",
      "- 상단 고정 제목: 2줄, 각 12자 안팎. 1줄 사실, 2줄 반전·의미.",
      "- 유튜브 제목 15~22자, 숫자·궁금증형. 영어·일본어 제목도 함께 낸다.",
      "- 썸네일 문구는 숫자·순위·인물만 2~5단어, 제목은 맥락. 둘이 같은 말을 반복하지 않는다.",
      "- 고정 댓글: 궁금증 유발 1줄 + 1️⃣ vs 2️⃣ 질문 + 구독 유도 1줄.",
      "- 도파민 7/10 미만은 반려.",
    ].join("\n"),
  },
];

/* 이 함수(회의실)와 같은 무료 AI 들을 그대로 쓴다 — 글쓰기는 Gemini 부터, 검수는 Groq 부터 */
const SS_WRITERS: (Leader & { label: string })[] = ANALYSTS.slice(0, 5);
const SS_REVIEWERS: (Leader & { label: string })[] = [ANALYSTS[1], ANALYSTS[3], ANALYSTS[2], ANALYSTS[4], ANALYSTS[0]];
const SS_REVIEW_LABEL: Dict = { groq: "Groq", cohere: "Cohere", upstage: "Upstage", requesty: "OpenRouter", gemini: "Gemini" };

const SS_SYSTEM = `너는 유튜브 쇼츠 채널의 콘텐츠 디렉터이자 카피라이터다.
채널 규칙과 사용자가 준 소재만으로 '바로 제작에 들어갈 수 있는' 한 편의 세트를 만든다.
지켜야 할 선:
- 확인되지 않은 수치·통계·인용을 만들지 않는다. 근거가 없으면 수치 없이 사실만 쓴다.
- 하지 않은 일을 한 것처럼 쓰는 1인칭 체험담을 만들지 않는다.
- 타인·특정 집단을 근거 없이 비하하거나 명예훼손하는 표현을 쓰지 않는다.
- 출력은 지정한 JSON 하나뿐이다. 인사·설명·코드블록 표시를 붙이지 않는다.`;

const SS_TITLE_SYSTEM = `너는 유튜브 쇼츠 채널의 제목·썸네일 카피라이터다.
이미 완성된 대본은 절대 고치지 않고, 같은 대본을 '다른 각도'로 다시 포장해서 제목 세트만 새로 낸다.
지켜야 할 선:
- 대본에 없는 수치·사건을 새로 만들지 않는다.
- 이전에 낸 제목·썸네일 문구와 같은 단어 조합·같은 어순·같은 후킹 포인트의 반복은 금지한다.
- 썸네일 문구는 설명형 문장이 아니라 결과·숫자·인물만 2~5단어로 박는다.
- 출력은 지정한 JSON 하나뿐이다. 인사·설명·코드블록 표시를 붙이지 않는다.`;

const SS_REVIEW_SYSTEM = `너는 유튜브 쇼츠 채널의 냉정한 검수 팀장이다. 미사여구 없이 결과만 매긴다.
평가 기준(순딩 차단 4대 규칙):
1) 0.5초 안에 스크롤을 멈출 자극도(도파민)를 1~10으로 매긴다. 7점 미만은 무조건 FAIL.
2) 중립·양비론('어디가 나을까', '장단점이 있다')으로 끝나면 감점한다.
3) 첫 문장이 인사·배경 설명으로 시작하면 감점한다. 사실과 말투는 분리해 평가한다(사실이 틀리면 FAIL).
4) 썸네일 문구가 설명형 문장이거나 제목과 같은 말을 반복하면 감점한다.
출력은 지정한 JSON 하나뿐이다. 인사·설명·코드블록 표시를 붙이지 않는다.`;

function ssText(v: unknown, n: number): string {
  const t = String(v == null ? "" : v)
    .replace(/\r\n/g, "\n")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  return t.length > n ? t.slice(0, n).trim() + "…" : t;
}

function ssList(v: unknown, max: number, chars: number): string[] {
  return arr(v).map((x) => ssText(x, chars)).filter(Boolean).slice(0, max);
}

/** 모델이 코드블록·설명을 섞어도 첫 JSON 객체만 꺼내 파싱한다 */
function ssExtractJson(text: string): Dict | null {
  let t = String(text || "").trim();
  t = t.replace(/^```(?:json)?\s*/i, "").replace(/```\s*$/, "").trim();
  const start = t.indexOf("{");
  const end = t.lastIndexOf("}");
  if (start < 0 || end <= start) return null;
  const body = t.slice(start, end + 1);
  try {
    return JSON.parse(body);
  } catch (_e) {
    try {
      return JSON.parse(body.replace(/,\s*([}\]])/g, "$1"));
    } catch (_e2) {
      return null;
    }
  }
}

/* ── 노션 최신 지침서 (실시간 fetch · 10분 캐시) ───────────────── */
function ssBlockLine(b: Dict): string {
  const type = String(b?.type || "");
  const rich = arr(b?.[type]?.rich_text).map((r: Dict) => String(r?.plain_text || "")).join("");
  const text = rich.trim();
  if (!text) return "";
  const pre: Dict = {
    heading_1: "# ",
    heading_2: "## ",
    heading_3: "### ",
    bulleted_list_item: "- ",
    numbered_list_item: "1. ",
    to_do: "- [ ] ",
    quote: "> ",
    callout: "! ",
    toggle: "▸ ",
  };
  return (pre[type] || "") + text;
}

async function ssNotionPageText(pageId: string, maxPages = 2): Promise<Dict> {
  const key = (Deno.env.get("NOTION_API_KEY") || "").trim();
  if (!key) throw new Error("NOTION_API_KEY 미설정");
  const headers = { Authorization: `Bearer ${key}`, "Notion-Version": "2022-06-28" };
  let title = "";
  let edited = "";
  let url = "";
  try {
    const meta = await fetch(`https://api.notion.com/v1/pages/${pageId}`, { headers, signal: AbortSignal.timeout(12_000) });
    const mb = await meta.json();
    if (meta.ok) {
      title = arr(mb?.properties?.title?.title).map((r: Dict) => String(r?.plain_text || "")).join("") || String(mb?.properties?.title?.title?.[0]?.plain_text || "");
      edited = String(mb?.last_edited_time || "");
      url = String(mb?.url || "");
    }
  } catch (_e) { /* 메타는 없어도 본문은 읽는다 */ }

  const lines: string[] = [];
  let cursor = "";
  for (let page = 0; page < maxPages; page++) {
    const u = new URL(`https://api.notion.com/v1/blocks/${pageId}/children`);
    u.searchParams.set("page_size", "100");
    if (cursor) u.searchParams.set("start_cursor", cursor);
    const res = await fetch(u.toString(), { headers, signal: AbortSignal.timeout(15_000) });
    const body = await res.json();
    if (!res.ok) throw new Error(String(body?.message || `HTTP ${res.status}`).slice(0, 160));
    for (const b of arr(body.results)) {
      const line = ssBlockLine(b);
      if (line) lines.push(line);
    }
    if (!body.has_more) break;
    cursor = String(body.next_cursor || "");
    if (!cursor) break;
  }
  const text = lines.join("\n");
  return { ok: true, id: pageId, title: title || pageId, lastEdited: edited, url, chars: text.length, text };
}

let ssGuideCache: { at: number; data: Dict } | null = null;

async function ssLoadGuides(force: boolean): Promise<Dict> {
  if (!force && ssGuideCache && Date.now() - ssGuideCache.at < SS_GUIDE_TTL_MS) {
    return { ...ssGuideCache.data, cached: true };
  }
  const pages: Dict[] = [];
  const errors: string[] = [];
  for (const [name, id] of Object.entries(SS_GUIDE_PAGES)) {
    try {
      pages.push({ name, ...(await ssNotionPageText(id, name === "sk" ? 2 : 2)) });
    } catch (e) {
      errors.push(`${name}: ${scrubKeys((e as Error)?.message || "읽기 실패")}`);
    }
  }
  const data = {
    ok: pages.length > 0,
    cached: false,
    fetchedAt: new Date().toISOString(),
    pages: pages.map((p) => ({ name: p.name, id: p.id, title: p.title, lastEdited: p.lastEdited, url: p.url, chars: p.chars })),
    texts: pages.map((p) => ({ name: p.name, text: p.text })),
    error: errors.length ? errors.join(" / ") : null,
  };
  if (pages.length) ssGuideCache = { at: Date.now(), data };
  return data;
}

/** 채널에 필요한 절만 골라 프롬프트에 넣는다(전체는 너무 길다) */
function ssGuideDigest(guides: Dict, spec: ShortsChannelSpec): string {
  const keys = spec.key === "sk" && spec.skMode === "general"
    ? ["숏까뜨", "제목", "자막", "고정", "길이", "TTS", "구성"]
    : spec.key === "sk" || spec.key === "rescenews"
    ? ["숏까뜨", "리센느", "제목", "자막", "고정", "길이", "TTS", "구성"]
    : spec.key === "jp"
    ? ["엑스의 고백", "현실", "자영업", "대본", "제목", "썸네일", "고정", "TTS"]
    : spec.key === "gt"
    ? ["방구석테레비", "드라마", "대본", "제목", "썸네일", "고정", "TTS"]
    : ["별별해외이슈", "도파민", "순딩", "25초", "썸네일", "제목", "고정", "대본", "해외 소재"];
  const out: string[] = [];
  let total = 0;
  for (const t of arr(guides.texts)) {
    const sections = String(t?.text || "").split(/\n(?=## )/);
    for (const s of sections) {
      if (total > 3_400) break;
      const head = s.slice(0, 90);
      if (keys.some((k) => head.includes(k))) {
        out.push(s.trim());
        total += s.length;
      }
    }
  }
  const text = out.join("\n\n").trim();
  if (!text) return "";
  const prefix = spec.key === "sk" && spec.skMode === "general"
    ? "[모드 안내: 현재 '연예·이슈 종합' 모드입니다. 아래 지침서에서 '리센느/멤버'로 적힌 규격은 해당 주제의 연예인·출연자로 일반화해서 적용하고, 주제를 리센느로 억지 연결하지 마세요.]\n\n"
    : "";
  return `${prefix}${text}`.slice(0, 4_000);
}

/* ── 프롬프트 ──────────────────────────────────────────────── */
function ssFormatSpec(spec: ShortsChannelSpec): string {
  const langTitle = "한국어 제목";
  return [
    "# 출력 형식 — 아래 JSON 하나만 (키 이름·구조 그대로)",
    "{",
    '  "thumbMain": "썸네일 메인 문구 (2~5단어, 결과·숫자·인물만)",',
    '  "thumbSub": "썸네일 보조 문구 1줄 (12자 내외, 없으면 빈 문자열)",',
    `  "title": "${langTitle} (클릭 유도·과장 없음)",`,
    '  "titleEn": "영어 제목",',
    '  "titleJa": "일본어 제목 (일본어 채널이면 \"title\"과 같아도 됨, 없으면 빈 문자열)",',
    '  "pinnedTitle": ["상단 고정 제목 1줄", "2줄"],',
    '  "hook": "0초에 나갈 첫 문장 그대로",',
    '  "script": "내레이션 대본 전체. 문장마다 줄바꿈\\n. TTS가 그대로 읽을 표기",',
    '  "subs": ["화면 자막 8~10개 (각 8~14자)"],',
    '  "pinnedComment": "업로드 직후 고정할 댓글 전문 (줄바꿈 \\n)",',
    '  "description": "유튜브 설명란 전문",',
    '  "hashtags": ["#shorts", "태그"],',
    '  "clipKeywords": {"primary": "이 소재에 맞는 유튜브 검색어", "ko": "한국어 검색어", "en": "영어 검색어", "ja": "일본어 검색어"},',
    '  "facts": ["대본에 쓴 수치·사실과 출처 (최대 5개)"],',
    '  "dopamine": {"score": 7, "reasons": ["왜 이 점수인지 2~3줄"], "fixes": ["더 세게 만들 1~3가지"]},',
    '  "risk": "이대로 올리면 터질 수 있는 것 1줄 (없으면 빈 문자열)"',
    "}",
    "",
    `- script 는 공백 포함 ${spec.minChars}~${spec.maxChars}자 안으로 맞춘다(${spec.target}). 범위보다 짧으면 장면·반응 묘사를 늘려 채우고, 길면 군더더기를 덜어낸다.`,
    spec.key === "sk"
      ? "- 숏까뜨는 멤버 실제 육성 구간을 script 안에 '(자막) 원이: (표정·반응)' 처럼 적는다. 들리지 않는 대사를 지어내지 않는다."
      : "- 인사·배경 설명으로 시작하지 않는다. 0초에 결론·숫자·장면을 바로 던진다.",
    "- JSON 안에서 줄바꿈은 \\n 으로 쓴다. JSON 밖에 아무 글자도 쓰지 않는다.",
  ].join("\n");
}

function ssWritePrompt(spec: ShortsChannelSpec, topic: string, notes: string, digest: string, sourceBlock?: string, avoidTitles?: string[]): string {
  const out = [
    "# 채널",
    `${spec.flag} ${spec.name} — ${spec.sub}`,
    `대본 언어: ${spec.lang} / 길이: ${spec.target}`,
    "",
    "# 채널 규칙 (반드시 지킬 것)",
    spec.rules,
    digest ? `\n# 노션 최신 지침서 발췌 (이 규칙과 위 요약이 어긋나면 이쪽을 따른다)\n${digest}` : "",
    "",
    "# 이번 소재",
    `주제/소재: ${topic}`,
    notes ? `참고 링크·메모:\n${notes}` : "참고 링크·메모: (없음)",
  ];
  if (avoidTitles && avoidTitles.length) {
    out.push("", "# 이미 낸 제목 — 다시 쓰지 말 것 (전부 다른 각도로)",
      avoidTitles.map((t) => `- ${t}`).join("\n"),
      "", "위 제목들과 같은 단어 조합·같은 후킹 포인트는 금지한다. 제목·썸네일·첫 문장을 완전히 다른 각도로 새로 뽑는다.");
  }
  if (sourceBlock) {
    out.push("", sourceBlock, "", "# 절대 규칙 — 이 영상에 없는 것은 쓰지 않는다", [
      "- 대본·자막·제목·썸네일·고정 댓글에 나오는 사건·인물·수치·인용은 반드시 위 선택된 실제 영상의 제목·설명·자막에 있는 것만 쓴다.",
      "- 영상에 없는 사건·인물·수치·반응을 절대 지어내지 마라. 근거가 부족하면 영상에 있는 사실만으로 각도를 좁혀라.",
      "- 자막이 없거나 일부만 읽혔다면, 들리지 않는 대사를 만들어 인용하지 말고 설명에 적힌 사실만 쓴다.",
      "- 장면·자막 지시는 이 영상의 실제 내용 순서를 따른다. 다른 영상의 장면을 섞지 않는다.",
      "- 팩트 항목에는 위 영상에서 가져온 근거만 적고, 영상에 없는 외부 통계를 새로 넣지 않는다.",
    ].join("\n"));
  }
  out.push("", ssFormatSpec(spec));
  return out.join("\n");
}

function ssTitlePrompt(spec: ShortsChannelSpec, topic: string, script: string, avoid: string[], current?: Dict): string {
  const out = [
    "# 채널",
    `${spec.flag} ${spec.name} — ${spec.sub}`,
    "",
    "# 채널 규칙 (제목·썸네일 관련)",
    spec.rules,
    "",
    "# 소재",
    `주제/소재: ${topic}`,
    "",
    "# 이미 완성된 대본 (고치지 않는다 — 제목을 붙일 대상)",
    script,
    "",
    "# 지금 달려 있는 제목 (이것도 다시 쓰면 안 된다)",
    current
      ? [`썸네일: ${current.thumbMain || ""}${current.thumbSub ? " / " + current.thumbSub : ""}`,
         `제목: ${current.title || ""}`,
         current.titleEn ? `영어: ${current.titleEn}` : "",
         current.titleJa ? `일본어: ${current.titleJa}` : "",
         `상단 고정: ${arr(current.pinnedTitle).join(" / ")}`].filter(Boolean).join("\n")
      : "(없음)",
    "",
    "# 이미 낸 제목 전부 — 다시 내지 말 것",
    avoid.length ? avoid.map((t) => `- ${t}`).join("\n") : "(없음)",
    "",
    "# 요구",
    "- 위 대본을 그대로 두고, 대본에 실제로 들어 있는 사실만으로 제목 세트를 새로 낸다.",
    "- 이전 제목들과 단어·어순·후킹 포인트가 겹치면 실패다. 대본의 다른 장면·다른 숫자·다른 감정선을 골라 각도를 바꾼다.",
    "- 썸네일 문구(2~5단어)와 제목이 같은 말을 반복하지 않는다.",
    "- 한국어 채널도 영어·일본어 제목을 함께 낸다(현지화용).",
    "",
    "# 출력 형식 — 아래 JSON 하나만",
    "{",
    '  "thumbMain": "썸네일 메인 문구 2~5단어",',
    '  "thumbSub": "썸네일 보조 문구 1줄 (없으면 빈 문자열)",',
    `  "title": "한국어 제목",`,
    '  "titleEn": "영어 제목",',
    '  "titleJa": "일본어 제목 (현지화용, 없으면 빈 문자열)",',
    '  "pinnedTitle": ["상단 고정 제목 1줄", "2줄"],',
    '  "angle": "이번에 고른 각도 한 줄 (예: 가격 대비 → 대기 줄)",',
    "}",
  ];
  return out.join("\n");
}

/** 제목만 다시 뽑기 결과를 화면·복사에 쓸 형태로 다듬는다 */
function ssCleanTitles(raw: Dict | null): Dict | null {
  if (!raw) return null;
  const title = ssText(raw?.title, 120);
  if (!title) return null;
  return {
    thumbMain: ssText(raw?.thumbMain, 40),
    thumbSub: ssText(raw?.thumbSub, 40),
    title,
    titleEn: ssText(raw?.titleEn, 140),
    titleJa: ssText(raw?.titleJa, 120),
    pinnedTitle: ssList(raw?.pinnedTitle, 2, 30),
    angle: ssText(raw?.angle, 80),
  };
}

/** 대본은 그대로 두고 제목·썸네일 문구·상단 고정 제목만 새 각도로 다시 뽑고, 도파민 점수도 새 제목 기준으로 다시 채점한다 */
async function ssRetitle(
  spec: ShortsChannelSpec,
  topic: string,
  script: string,
  avoid: string[],
  current: Dict,
  hook = "",
): Promise<Dict> {
  const t0 = Date.now();
  const attempts: SSAttempt[] = [];
  const user = ssTitlePrompt(spec, topic, script, avoid, current);
  const base = {
    action: "shorts_titles",
    channel: spec.key,
    channelLabel: `${spec.flag} ${spec.name}`,
    avoidCount: avoid.length,
    elapsedMs: 0,
  };
  for (const w of SS_WRITERS) {
    const got = await ssCallStructured(w, SS_TITLE_SYSTEM, user, 700, 14_000, "write", attempts);
    const clean = got.json ? ssCleanTitles(got.json) : null;
    if (clean) {
      /* 제목·썸네일이 바뀌었으니 검수팀장이 새 결과물 기준으로 도파민을 다시 채점한다 */
      const reviewPack: Dict = {
        pinnedTitle: clean.pinnedTitle,
        thumbMain: clean.thumbMain,
        thumbSub: clean.thumbSub,
        title: clean.title,
        hook: hook || String(script || "").split("\n")[0] || "",
        script,
      };
      const { review, reviewer } = await ssDopaReview(spec, reviewPack, got.provider, attempts);
      return {
        ok: true,
        ...base,
        titles: clean,
        dopamine: review
          ? {
            score: review.score,
            verdict: review.verdict,
            needsRewrite: review.score < 7 || review.verdict === "FAIL",
            reasons: review.reasons,
            fixes: review.fixes,
            firstThreeSeconds: review.firstThreeSeconds,
            reviewer: reviewer ? { provider: reviewer.provider, label: reviewer.label, model: reviewer.model } : null,
            rescored: true,
          }
          : null,
        reviewError: review ? null : "검수 모델이 응답하지 않아 새 제목의 도파민 점수는 매기지 못했습니다.",
        provider: got.provider,
        providerLabel: got.label,
        model: got.model,
        elapsedMs: Date.now() - t0,
        attempts,
      };
    }
    if (got.json && !clean) {
      attempts.push({ provider: got.provider, label: got.label, model: got.model, stage: "write", ok: false, ms: got.ms, error: "제목이 비어 있음", errorCode: "empty" });
    }
  }
  return {
    ok: false,
    ...base,
    message: "제목을 새로 뽑지 못했습니다. 잠시 뒤 다시 눌러 주세요.",
    elapsedMs: Date.now() - t0,
    attempts,
  };
}

function ssReviewPrompt(spec: ShortsChannelSpec, pack: Dict): string {
  return [
    "# 검수 대상 채널",
    `${spec.flag} ${spec.name} — ${spec.sub} (${spec.target})`,
    "",
    "# 검수할 결과물",
    `상단 고정 제목: ${arr(pack.pinnedTitle).join(" / ")}`,
    `썸네일 문구: ${pack.thumbMain}${pack.thumbSub ? " + " + pack.thumbSub : ""}`,
    `제목: ${pack.title}`,
    `첫 문장: ${pack.hook || String(pack.script || "").split("\n")[0] || ""}`,
    `대본:\n${pack.script}`,
    "",
    "# 출력 형식 — 아래 JSON 하나만",
    "{",
    '  "score": 7,',
    '  "verdict": "PASS 이면 PASS, 7점 미만이면 FAIL",',
    '  "reasons": ["점수 근거 2~3줄"],',
    '  "fixes": ["대본·제목·썸네일에서 바로 고칠 것 1~3가지"],',
    '  "firstThreeSeconds": "첫 3초가 시청자를 붙잡는지 한 줄 평가",',
    '  "lengthOk": true',
    "}",
  ].join("\n");
}

/** 도파민 검수팀장 채점 — 글쓴 제공자와 다른 곳을 우선 쓴다(제목 재추첨도 같은 기준으로 다시 채점) */
async function ssDopaReview(
  spec: ShortsChannelSpec,
  pack: Dict,
  writerProvider: string | null,
  attempts: SSAttempt[],
): Promise<{ review: Dict | null; reviewer: { provider: string; label: string; model: string } | null }> {
  const reviewUser = ssReviewPrompt(spec, pack);
  const take = (got: { json: Dict | null; provider: string; label: string; model: string }): Dict | null => {
    if (!got.json || !Number.isFinite(Number(got.json.score))) return null;
    return {
      score: Math.max(0, Math.min(10, Math.round(Number(got.json.score)))),
      verdict: String(got.json.verdict || "").toUpperCase().indexOf("FAIL") >= 0 ? "FAIL" : "PASS",
      reasons: ssList(got.json.reasons, 3, 200),
      fixes: ssList(got.json.fixes, 3, 200),
      firstThreeSeconds: ssText(got.json.firstThreeSeconds, 200),
      lengthOk: got.json.lengthOk === true,
    };
  };
  for (const rv of SS_REVIEWERS) {
    if (rv.provider === writerProvider && SS_REVIEWERS.length > 1) continue;
    const got = await ssCallStructured(rv, SS_REVIEW_SYSTEM, reviewUser, 700, SS_REVIEW_TIMEOUT_MS, "review", attempts);
    const review = take(got);
    if (review) return { review, reviewer: { provider: got.provider, label: got.label, model: got.model } };
  }
  if (SS_REVIEWERS.length) {
    /* 글쓴 제공자밖에 없을 때는 같은 곳이라도 한 번 더 부른다 */
    const got = await ssCallStructured(SS_REVIEWERS[0], SS_REVIEW_SYSTEM, reviewUser, 700, SS_REVIEW_TIMEOUT_MS, "review", attempts);
    const review = take(got);
    if (review) return { review, reviewer: { provider: got.provider, label: got.label, model: got.model } };
  }
  return { review: null, reviewer: null };
}

/** 모델이 준 JSON 을 화면·복사에 쓸 형태로 다듬는다(없는 키는 빈 값) */
function ssCleanPack(raw: Dict, spec: ShortsChannelSpec): Dict | null {
  const script = ssText(raw?.script, 1_400);
  if (!script || script.length < 40) return null;
  const dopamine = raw?.dopamine && typeof raw.dopamine === "object" ? raw.dopamine : {};
  const clip = raw?.clipKeywords && typeof raw.clipKeywords === "object" ? raw.clipKeywords : {};
  return {
    thumbMain: ssText(raw?.thumbMain, 40),
    thumbSub: ssText(raw?.thumbSub, 40),
    title: ssText(raw?.title, 120),
    titleEn: ssText(raw?.titleEn, 140),
    titleJa: ssText(raw?.titleJa, 120),
    pinnedTitle: ssList(raw?.pinnedTitle, 2, 30),
    hook: ssText(raw?.hook, 120),
    script,
    subs: ssList(raw?.subs, 10, 30),
    pinnedComment: ssText(raw?.pinnedComment, 600),
    description: ssText(raw?.description, 1_600),
    hashtags: ssList(raw?.hashtags, 10, 30),
    clipKeywords: {
      primary: ssText(clip?.primary, 80),
      ko: ssText(clip?.ko, 80),
      en: ssText(clip?.en, 80),
      ja: ssText(clip?.ja, 80),
    },
    facts: ssList(raw?.facts, 5, 120),
    dopamine: {
      score: Math.max(0, Math.min(10, Number(dopamine?.score) || 0)),
      reasons: ssList(dopamine?.reasons, 3, 160),
      fixes: ssList(dopamine?.fixes, 3, 160),
    },
    risk: ssText(raw?.risk, 200),
    channel: spec.key,
  };
}

type SSAttempt = {
  provider: string;
  label: string;
  model: string;
  stage: "write" | "review";
  ok: boolean;
  ms: number;
  error?: string;
  errorCode?: string;
};

/* 한 제공자에 구조화 JSON 1건을 요청한다(실패 사유는 attempts 에 남긴다) */
async function ssCallStructured(
  who: Leader & { label: string },
  system: string,
  user: string,
  maxTokens: number,
  timeout: number,
  stage: "write" | "review",
  attempts: SSAttempt[],
): Promise<{ json: Dict | null; provider: string; label: string; model: string; ms: number }> {
  const keys = leaderKeys(who);
  if (!keys.length) {
    attempts.push({ provider: who.provider, label: who.label, model: who.model, stage, ok: false, ms: 0, error: `Secret '${who.secret}' 미설정`, errorCode: "secret_missing" });
    return { json: null, provider: who.provider, label: who.label, model: who.model, ms: 0 };
  }
  for (const key of keys.slice(0, who.provider === "gemini" ? 2 : 1)) {
    let r: Probe | null = null;
    try {
      r = await postLeader(who, key, system, user, maxTokens, timeout);
    } catch (exc) {
      const e = exc as Error & { timeout?: boolean };
      attempts.push({ provider: who.provider, label: who.label, model: who.model, stage, ok: false, ms: 0, error: e?.timeout ? e.message : scrubKeys(e?.message || "네트워크 오류"), errorCode: e?.timeout ? "timeout" : "network" });
      continue;
    }
    if (!r.ok) {
      const note = errorNote(r.json, r.text);
      attempts.push({ provider: who.provider, label: who.label, model: who.model, stage, ok: false, ms: r.ms, error: `HTTP ${r.status}${note ? " · " + note : ""}`, errorCode: r.status === 429 || r.status === 402 ? "limited" : (r.status >= 500 ? "server" : "http") });
      if (isRetryableStatus(r.status)) continue;
      break;
    }
    const { text, warning } = probeText(who.provider, r);
    const json = ssExtractJson(text);
    if (!json) {
      attempts.push({ provider: who.provider, label: who.label, model: who.model, stage, ok: false, ms: r.ms, error: warning || "JSON 형식이 아님", errorCode: "bad_json" });
      continue;
    }
    attempts.push({ provider: who.provider, label: who.label, model: who.model, stage, ok: true, ms: r.ms });
    return { json, provider: who.provider, label: who.label, model: who.model, ms: r.ms };
  }
  return { json: null, provider: who.provider, label: who.label, model: who.model, ms: 0 };
}

/* ── 유튜브 클립 후보 (시크릿이 없으면 검색 링크만) ───────────── */
const ssTokenCache: Dict = {};
const ssSearchCache: Dict = {};

async function ssYoutubeToken(): Promise<string> {
  const hit = ssTokenCache.kr;
  if (hit && hit.exp > Date.now() + 60_000) return hit.token;
  const rt = (Deno.env.get("YT_REFRESH_TOKEN_KR") || "").trim();
  const cid = (Deno.env.get("YT_CLIENT_ID") || "").trim();
  const csec = (Deno.env.get("YT_CLIENT_SECRET") || "").trim();
  if (!rt || !cid || !csec) throw new Error("유튜브 OAuth 시크릿 미설정");
  const form = new URLSearchParams({ client_id: cid, client_secret: csec, refresh_token: rt, grant_type: "refresh_token" });
  const res = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form.toString(),
    signal: AbortSignal.timeout(12_000),
  });
  const body = await res.json();
  if (!res.ok || !body?.access_token) throw new Error(`유튜브 토큰 발급 실패 (HTTP ${res.status})`);
  ssTokenCache.kr = { token: body.access_token, exp: Date.now() + (Number(body.expires_in) || 3_600) * 1_000 };
  return body.access_token;
}

async function ssYtSearch(query: string, lang: string, token: string, shortOnly: boolean): Promise<Dict[]> {
  const q = new URLSearchParams({
    part: "snippet",
    q: query,
    type: "video",
    maxResults: "6",
    order: "relevance",
    relevanceLanguage: lang,
  });
  if (shortOnly) q.set("videoDuration", "short");
  const res = await fetch(`https://www.googleapis.com/youtube/v3/search?${q.toString()}`, {
    headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
    signal: AbortSignal.timeout(14_000),
  });
  const body = await res.json();
  if (!res.ok) throw new Error(String(body?.error?.message || `HTTP ${res.status}`).slice(0, 180));
  return arr(body.items).map((it: Dict) => {
    const id = String(it?.id?.videoId || "");
    const sn = it?.snippet || {};
    return {
      id,
      title: ssText(sn?.title, 120),
      channel: ssText(sn?.channelTitle, 60),
      publishedAt: String(sn?.publishedAt || ""),
      thumb: String(sn?.thumbnails?.medium?.url || sn?.thumbnails?.default?.url || ""),
      url: id ? `https://www.youtube.com/watch?v=${id}` : "",
    };
  }).filter((v: Dict) => !!v.id);
}

/* 채널 언어 대표 검색어 1개를 실제로 검색한다.
   · 1차: 쇼츠(60초 이하)만 → 결과가 없으면 같은 검색어로 필터 없이 한 번 더(할당량 100 추가)
   · 10분 캐시 · 시크릿이 없으면 오류만 돌려주고 화면은 검색 링크로 안내한다 */
async function ssSearchClips(query: string, lang: string): Promise<Dict> {
  const key = `${lang}|${query.toLowerCase()}`;
  const hit = ssSearchCache[key];
  if (hit && Date.now() - hit.at < SS_CLIP_TTL_MS) return hit.data;
  try {
    const token = await ssYoutubeToken();
    let videos = await ssYtSearch(query, lang, token, false);
    let filter = "원본 영상 우선";
    let note: string | null = null;
    if (!videos.length) {
      videos = await ssYtSearch(query, lang, token, true);
      filter = "짧은 영상";
      note = "일반 영상 검색 결과가 없어 짧은 영상에서 다시 찾았습니다.";
    }
    const data = { ok: true, query, lang, source: "YouTube Data API", filter, videos, note, error: null };
    ssSearchCache[key] = { at: Date.now(), data };
    return data;
  } catch (e) {
    return { ok: false, query, lang, source: null, filter: null, videos: [], note: null, error: scrubKeys((e as Error)?.message || "검색 실패") };
  }
}

function ssSearchLink(lang: string, query: string): Dict | null {
  const q = String(query || "").trim();
  if (!q) return null;
  return {
    lang,
    query: q,
    url: `https://www.youtube.com/results?search_query=${encodeURIComponent(q)}`,
  };
}

/* ── 🔍 1단계: 실제 클립 후보군 ────────────────────────────────
   주제를 유튜브에 실제로 검색해 6~8개 후보를 만들고, videos.list 로
   길이·조회수·설명까지 붙인다. 후보마다 '무슨 내용인지' 한국어 한 줄 요약도 붙인다. */
function ssPad2(n: number): string {
  return (n < 10 ? "0" : "") + n;
}

function ssIsoSeconds(iso: string): number | null {
  const m = String(iso || "").match(/^P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$/);
  if (!m) return null;
  const [, d, h, mi, s] = m;
  const total = (+(d || 0)) * 86400 + (+(h || 0)) * 3600 + (+(mi || 0)) * 60 + (+(s || 0));
  return total > 0 ? total : null;
}

function ssDurText(sec: number | null): string {
  if (sec == null || sec <= 0) return "";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  return h ? `${h}:${ssPad2(m)}:${ssPad2(s)}` : `${m}:${ssPad2(s)}`;
}

/** youtube.com/watch?v=… · youtu.be/… · /shorts/… · 11자 ID 를 모두 videoId 로 만든다 */
function ssVideoIdOf(input: unknown): string {
  const s = String(input == null ? "" : input).trim();
  if (!s) return "";
  if (/^[A-Za-z0-9_-]{11}$/.test(s)) return s;
  const m = s.match(/(?:youtu\.be\/|[?&]v=|\/shorts\/|\/embed\/|\/live\/)([A-Za-z0-9_-]{11})/);
  return m ? m[1] : "";
}

function ssYtUrlsIn(text: string): string[] {
  const out: string[] = [];
  const re = /(https?:\/\/(?:www\.)?(?:youtube\.com|youtu\.be)\/[^\s<>"')\]}]+)/gi;
  let m: RegExpExecArray | null;
  while ((m = re.exec(String(text || ""))) !== null) {
    const url = m[1].replace(/[.,;]+$/, "");
    if (url && !out.includes(url)) out.push(url);
  }
  return out;
}

async function ssYtVideosByIds(ids: string[], token: string): Promise<Dict[]> {
  const keep = ids.map((x) => String(x || "").trim()).filter((x) => /^[A-Za-z0-9_-]{11}$/.test(x));
  if (!keep.length) return [];
  const out: Dict[] = [];
  for (let i = 0; i < keep.length; i += 25) {
    const q = new URLSearchParams({ part: "snippet,contentDetails,statistics", id: keep.slice(i, i + 25).join(",") });
    const res = await fetch(`https://www.googleapis.com/youtube/v3/videos?${q.toString()}`, {
      headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
      signal: AbortSignal.timeout(15_000),
    });
    const body = await res.json();
    if (!res.ok) throw new Error(String(body?.error?.message || `HTTP ${res.status}`).slice(0, 180));
    out.push(...arr(body.items));
  }
  return out;
}

/** 영상 1건을 후보 카드용으로 다듬는다 */
function ssClipCard(v: Dict, extra: Dict = {}): Dict {
  const sn = v?.snippet || {};
  const st = v?.statistics || {};
  const id = String(v?.id || extra.videoId || "");
  const secs = ssIsoSeconds(v?.contentDetails?.duration || "");
  const isShort = secs != null && secs <= 62;
  return {
    videoId: id,
    platform: "youtube",
    platformLabel: "YouTube",
    platformFlag: "▶️",
    url: isShort ? `https://www.youtube.com/shorts/${id}` : `https://www.youtube.com/watch?v=${id}`,
    watchUrl: `https://www.youtube.com/watch?v=${id}`,
    downloader: { name: "cnvmp3", url: "https://cnvmp3.com/v55", name2: "9convert", url2: "https://9convert.org/youtube-to-mp4/" },
    title: ssText(sn.title, 160),
    channelTitle: ssText(sn.channelTitle, 70),
    thumbnail: String(sn?.thumbnails?.mqdefault?.url || `https://i.ytimg.com/vi/${id}/mqdefault.jpg`),
    thumbnailHq: String(sn?.thumbnails?.hqdefault?.url || `https://i.ytimg.com/vi/${id}/hqdefault.jpg`),
    viewCount: Number(st.viewCount || 0),
    likeCount: Number(st.likeCount || 0),
    commentCount: Number(st.commentCount || 0),
    durationSec: secs,
    durationText: ssDurText(secs),
    isShort,
    publishedAt: String(sn.publishedAt || ""),
    description: ssText(sn.description, 320),
    tags: arr(sn.tags).slice(0, 12).map((t: unknown) => String(t || "")).filter(Boolean),
    summaryKo: "",
    titleKo: "",
    ...extra,
  };
}

/* ── 🧼 원본 청정도 점수 (롱폼 + 원본 쇼츠 · 워터마크/방송사/2차 편집 차단) ──────
   예전에는 '60초 이하 = 쇼츠'를 무조건 버려서 롱폼만 추천됐고, 반대로 필터가 느슨해서
   방송사 로고·스톡 워터마크·남의 자막이 박힌 재업로드가 섞여 들어왔다.
   그래서 형식(롱폼/쇼츠)이 아니라 '깨끗한 원본인가'로 점수를 매긴다.
   · 제외(keep=false): 스톡·워터마크 채널, 틱톡/릴스/캡컷 재업로드, 모음·레전드·총정리 같은 2차 짜깁기,
     쇼츠 마커가 과도한 재업로드, 30분 넘는 장시간 방송
   · 강한 감점(살아남되 맨 뒤로): 지상파·종편·외신 뉴스, 뉴스 키워드, 집계·이슈 채널 */
const SS_STOCK_RE = /shutterstock|getty\s*images?|istock|adobe\s*stock|alamy|dreamstime|123rf|depositphotos|pond5|envato|stock\s*(?:footage|video)|스톡\s*(?:영상|푸티지|이미지)|newsflare|storyful|viralhog|caters|jukin/i;
const SS_PLATFORM_RE = /tiktok|틱톡|릴스|reels|capcut|캡컷|워터마크|watermark/i;
/* 방송사·언론사 — 앞쪽 경계만 본다(MBCkpop·SBS뉴스처럼 붙여 쓴 채널명도 잡으려고) */
const SS_BROADCAST_RE = /(?:^|[^a-z0-9])(?:sbs|mbc|kbs|jtbc|ytn|mbn|ocn|tv\s*조선|tvchosun|채널\s*a|channel\s*a|연합뉴스|연합tv|뉴시스|뉴스1|bbc|cnn|reuters|로이터|associated\s*press|ap\s*archive|afp|nhk|fnn|jnn|ann\s*news|니혼\s*tv|후지\s*tv|아사히|요미우리|마이니치|산케이|교도통신)/i;
const SS_NEWS_RE = /뉴스|news|속보|보도|앵커|기자\s*리포트|브리핑|press\s*conference/i;
const SS_REUPLOAD_RE = /레전드|모음|총정리|몰아보기|모아보기|합본|컴필|compilation|랭킹|top\s*\d|best\s*\d|리액션|reaction|패러디|parody|자막\s*(?:버전|달린)|나레이션|다시\s*보기|재업|짤\s*모음/i;
const SS_SHORTS_MARK_RE = /#?쇼츠|shorts|틱톡|tiktok|릴스|reels/gi;
const SS_SOURCE_MARK_RE = /출처\s*[:：]|source\s*[:：]|직역|번역\s*자막|자막\s*제작|subbed\s*by/i;
const SS_CLEAN_GOOD_RE = /직캠|fancam|현장|원본|풀영상|4k|uhd|무편집|no\s*edit|풍경|브이로그|vlog|워킹|walking|투어|tour/i;

function ssIsShortCard(c: Dict): boolean {
  const dur = Number(c?.durationSec || 0);
  return dur > 0 && dur <= 62;
}

/** 영상 1건의 청정도 — keep=false 면 후보에서 아예 뺀다. */
function ssClipClean(c: Dict): { score: number; keep: boolean; why: string } {
  const hay = `${c?.title || ""} ${c?.channelTitle || ""} ${c?.description || ""} ${arr(c?.tags).join(" ")}`;
  const chTitle = `${c?.channelTitle || ""} ${c?.title || ""}`;
  const short = ssIsShortCard(c);
  if (SS_STOCK_RE.test(hay)) return { score: -1000, keep: false, why: "스톡·워터마크" };
  if (SS_PLATFORM_RE.test(hay)) return { score: -1000, keep: false, why: "틱톡·캡컷 재업로드" };
  if (Number(c?.durationSec || 0) > 1_800) return { score: -1000, keep: false, why: "30분 초과 방송" };
  if (SS_REUPLOAD_RE.test(chTitle)) return { score: -1000, keep: false, why: "2차 편집·모음" };
  if (short && (hay.match(SS_SHORTS_MARK_RE) || []).length >= 3) return { score: -1000, keep: false, why: "쇼츠 재업로드 마커 과다" };

  // 롱폼과 원본 쇼츠를 같은 출발선에 둔다 — 쇼츠는 짧아서 소재 밀도가 높으니 조금만 낮게
  let s = short ? 24 : (Number(c?.durationSec || 0) >= 90 ? 30 : 26);
  let why = short ? "원본 쇼츠" : "롱폼 원본";
  if (short && (hay.match(SS_SHORTS_MARK_RE) || []).length === 2) { s -= 8; why += "·쇼츠태그"; }
  if (SS_BROADCAST_RE.test(hay)) { s -= 45; why += "·방송사"; }
  if (SS_NEWS_RE.test(chTitle)) { s -= 18; why += "·뉴스"; }
  if (SS_SOURCE_MARK_RE.test(hay)) { s -= 10; why += "·출처표기"; }
  if (/랭킹|이슈|썰|필름|가십|gossip|연예\s*(?:뉴스|이슈)/i.test(String(c?.channelTitle || ""))) { s -= 14; why += "·집계채널"; }
  // 'OO반응'·'리액션' 같은 재가공·모음 채널은 남의 영상에 자막·나레이션을 입힌 경우가 많다
  if (/반응|리액션|reaction|재업|짤|클립\s*모음/i.test(String(c?.channelTitle || ""))) { s -= 22; why += "·재가공채널"; }
  if (SS_CLEAN_GOOD_RE.test(chTitle)) { s += 6; why += "·현장"; }
  if (Number(c?.viewCount || 0) >= 500_000) s += 2;
  return { score: s, keep: true, why };
}

/** 채널 성격에 맞는 '원본'인지 — kr(해외 반응)은 한국어 제목·채널의 재가공 숏츠를 낮추고 외국어 원본을 살짝 올린다.
   (제목에 한국어 제목·자막을 박아 재업로드한 숏츠가 깨끗한 원본보다 먼저 올라오던 문제) */
function ssLangFit(spec: ShortsChannelSpec, c: Dict): number {
  if (spec.key !== "kr") return 0;
  const title = String(c?.title || "");
  const ch = String(c?.channelTitle || "");
  const hangul = (title.match(/[\uAC00-\uD7A3]/g) || []).length;
  const latin = (title.match(/[A-Za-z]/g) || []).length;
  const titleKo = hangul > 0 && hangul >= latin;
  const chKo = (ch.match(/[\uAC00-\uD7A3]/g) || []).length >= 2;
  if (ssIsShortCard(c)) {
    // 한국어 제목 + 한국어 채널명 숏츠 = 재업로더가 제목·자막을 박은 경우가 대부분(썸네일 확인) → 제외
    if (titleKo && chKo) return -1000;
    return titleKo ? -8 : 8;
  }
  return titleKo && chKo ? -4 : 4;
}

/** 롱폼·쇼츠를 1:1로 번갈아 섞는다(한쪽이 떨어지면 남은 쪽으로 채운다) */
function ssMixForms(longs: Dict[], shorts: Dict[], max: number): Dict[] {
  const out: Dict[] = [];
  let i = 0, j = 0;
  while (out.length < max && (i < longs.length || j < shorts.length)) {
    if (i < longs.length) out.push(longs[i++]);
    if (out.length < max && j < shorts.length) out.push(shorts[j++]);
  }
  return out;
}

/* ── 🌐 전 플랫폼 영상 검색 (유튜브 + 인스타·X·틱톡·페북·레딧·네이버) ──────────
   사용자 지시(2026-12-01): "왜 유튜브만 영상 찾아. 틱톡·페북·네이버·인스타·X 다 찾기로 했는데" · "워터마크는 절대 안 돼".
   유튜브는 공개 검색(0포인트)으로 그대로 두고, 나머지 플랫폼은 Serper(구글 결과 JSON)의 **videos** 결과를 쓴다.
   · 구글 결과 링크가 google.com/goto?url=… 로 감싸 오면 /resolve 로 실제 URL 로 풀어 준다(무료).
   · 플랫폼별 영상 URL 형태(릴스·/video/·/status/·/comments/·tv.naver.com)와 맞지 않는 결과(프로필·목록·해시태그)는 버린다.
   · 워터마크·방송사·스톡·2차 재업로드 표시가 있으면 아예 뺀다(원게시자 원본 우선).
   · Serper 키가 없으면 조용히 유튜브만으로 동작한다(배포 중 장애 방지). */
const SERPER_API_KEY = (Deno.env.get("SERPER_API_KEY") || "").trim();
const PF_TTL_MS = 5 * 60_000;

const PF_META: Dict = {
  youtube: { label: "YouTube", flag: "▶️", host: "youtube.com", dl1: "cnvmp3", dl1Url: "https://cnvmp3.com/v55", dl2: "9convert", dl2Url: "https://9convert.org/youtube-to-mp4/" },
  instagram: { label: "Instagram", flag: "📸", host: "instagram.com", dl1: "snapinsta", dl1Url: "https://snapinsta.app/", dl2: "cobalt", dl2Url: "https://cobalt.tools/" },
  tiktok: { label: "TikTok", flag: "🎵", host: "tiktok.com", dl1: "snaptik", dl1Url: "https://snaptik.app/", dl2: "cobalt", dl2Url: "https://cobalt.tools/" },
  x: { label: "X", flag: "𝕏", host: "x.com", dl1: "cobalt", dl1Url: "https://cobalt.tools/", dl2: "ssstwitter", dl2Url: "https://ssstwitter.com/" },
  facebook: { label: "Facebook", flag: "📘", host: "facebook.com", dl1: "snapsave", dl1Url: "https://snapsave.app/", dl2: "cobalt", dl2Url: "https://cobalt.tools/" },
  reddit: { label: "Reddit", flag: "🟠", host: "reddit.com", dl1: "redditsave", dl1Url: "https://redditsave.com/", dl2: "cobalt", dl2Url: "https://cobalt.tools/" },
  naver: { label: "Naver", flag: "🟢", host: "tv.naver.com", dl1: "cobalt", dl1Url: "https://cobalt.tools/", dl2: "savefrom", dl2Url: "https://ko.savefrom.net/" },
};

/** 검색할 때 쓰는 사이트 필터 — 네이버는 tv.naver.com 클립만 본다 */
const PF_SEARCH_HOSTS: [string, string][] = [
  ["tiktok", "tiktok.com"],
  ["instagram", "instagram.com"],
  ["reddit", "reddit.com"],
  ["x", "x.com"],
  ["facebook", "facebook.com"],
  ["naver", "tv.naver.com"],
];

/** 워터마크·재업로드·방송사·스톡 표시 — 하나라도 걸리면 그 영상은 쓰지 않는다 */
const PF_BAD_RE = /워터마크|watermark|re-?upload|repost|ctto|credit\s*(?:to|:)|via\s*@|not\s*mine|dm\s*(?:us\s*)?for\s*(?:credit|removal)|no\s*copyright|무단\s*(?:전재|배포|사용)|퍼가|재업|재편집|캡컷|capcut|shutterstock|getty\s*images?|istock|adobe\s*stock|alamy|dreamstime|123rf|depositphotos|pond5|envato|stock\s*(?:footage|video)|viralhog|storyful|caters|newsflare|jukin|출처\s*[:：]|source\s*[:：]/i;
const PF_BROADCAST_AUTHOR_RE = /^(?:sbs|mbc|kbs|jtbc|ytn|mbn|ocn|tvn|jtbc\w*|채널a|channela|연합뉴스|연합tv|뉴시스|뉴스1|bbc|cnn|reuters|apnews|afp|nhk|fnn|jnn)/i;
const PF_OTHER_PLATFORM_RE = /tiktok|틱톡|instagram|인스타|reels?|facebook|페북|reddit|레딧|shorts/gi;

function pfPlatformOf(url: string): string | null {
  const u = String(url || "").trim();
  if (!u) return null;
  let host = "";
  let path = "";
  try {
    const p = new URL(u);
    host = p.hostname.toLowerCase().replace(/^www\./, "").replace(/^m\./, "");
    path = p.pathname + p.search;
  } catch (_e) {
    return null;
  }
  if (host === "youtu.be") return /^\/[A-Za-z0-9_-]{6,}/.test(path) ? "youtube" : null;
  if (host.endsWith("youtube.com")) {
    if (/^\/(watch|shorts|live)\b/.test(path) || /^\/embed\//.test(path)) return "youtube";
    return null;
  }
  if (host.endsWith("instagram.com")) return /^\/(reel|reels|p|tv)\//.test(path) ? "instagram" : null;
  if (host.endsWith("tiktok.com")) return /\/video\/\d{8,}/.test(path) || /^\/t\/[A-Za-z0-9]+/.test(path) ? "tiktok" : null;
  if (host.endsWith("facebook.com") || host === "fb.watch" || host.endsWith("fb.com")) {
    return /\/reel\//.test(path) || /\/videos?\//.test(path) || /^\/watch\b/.test(path) || host === "fb.watch" ? "facebook" : null;
  }
  if (host.endsWith("x.com") || host.endsWith("twitter.com")) return /\/status(?:es)?\/\d{5,}/.test(path) ? "x" : null;
  if (host.endsWith("reddit.com") || host.endsWith("redd.it")) {
    return /\/comments\/[a-z0-9]{4,}/i.test(path) || host.endsWith("v.redd.it") || host.endsWith("redd.it") ? "reddit" : null;
  }
  if (host.endsWith("naver.com")) return /\/v\/\d+/.test(path) || /\/clip\//.test(path) ? "naver" : null;
  return null;
}

/** 추적 파라미터를 떼고 플랫폼 표준 주소로 맞춘다 */
function pfCanonical(url: string): string {
  const raw = String(url || "").trim();
  if (!raw) return "";
  try {
    const p = new URL(raw);
    const host = p.hostname.toLowerCase();
    if (host.endsWith("x.com") || host.endsWith("twitter.com")) {
      const m = p.pathname.match(/^\/([^/]+)\/status(?:es)?\/(\d+)/);
      if (m) return `https://x.com/${m[1]}/status/${m[2]}`;
    }
    if (host.endsWith("tiktok.com")) {
      const m = p.pathname.match(/^\/(@[^/]+)\/video\/(\d+)/);
      if (m) return `https://www.tiktok.com/${m[1]}/video/${m[2]}`;
    }
    if (host.endsWith("instagram.com")) {
      const m = p.pathname.match(/^\/(reel|reels|p|tv)\/([A-Za-z0-9_-]+)/);
      if (m) return `https://www.instagram.com/${m[1] === "reels" ? "reel" : m[1]}/${m[2]}/`;
    }
    if (host.endsWith("facebook.com")) {
      const m = p.pathname.match(/^\/reel\/(\d+)/);
      if (m) return `https://www.facebook.com/reel/${m[1]}/`;
    }
    if (host.endsWith("reddit.com")) {
      // 레딧 댓글 주소는 쿼리(?tl=ko 등)를 다 떼고 원문 주소로
      if (/\/comments\//i.test(p.pathname)) return `https://www.reddit.com${p.pathname.replace(/\/$/, "")}/`;
      for (const k of ["utm_source", "utm_medium", "utm_name", "utm_content", "share_id", "rdt"]) p.searchParams.delete(k);
    }
    if (host.endsWith("naver.com")) {
      const m = p.pathname.match(/^\/v\/(\d+)/);
      if (m) return `https://tv.naver.com/v/${m[1]}`;
    }
    p.hash = "";
    return p.toString();
  } catch (_e) {
    return "";
  }
}

/** URL 에서 게시자 핸들(원게시자 판별·표시용) */
function pfAuthorOf(url: string): string {
  try {
    const p = new URL(url);
    const host = p.hostname.toLowerCase();
    const seg = p.pathname.split("/").filter(Boolean);
    if (host.endsWith("tiktok.com") && seg[0]?.startsWith("@")) return seg[0];
    if (host.endsWith("instagram.com")) {
      const code = seg[0] || "";
      if (/^(reel|reels|p|tv)$/.test(code)) return "";
      return code ? "@" + code : "";
    }
    if ((host.endsWith("x.com") || host.endsWith("twitter.com")) && seg[0]) return "@" + seg[0];
    if (host.endsWith("reddit.com") && seg[0] === "r" && seg[1]) return "r/" + seg[1];
    if (host.endsWith("facebook.com") && seg[0]) return seg[0];
    if (host.endsWith("naver.com")) return "tv.naver.com";
  } catch (_e) { /* 무시 */ }
  return "";
}

/** 검색어와 제목이 실제로 같은 이야기인지 — 엉뚱한 글(레딧 잡담·관계없는 클립)을 걸러 낸다.
   토큰이 많은 검색어는 2개 이상, 짧은 검색어는 1개 이상 맞아야 통과. */
function pfRelevant(c: Dict, query: string): boolean {
  const q = String(query || "").toLowerCase();
  const tokens = q.split(/[\s,#|/:]+/).map((t) => t.trim()).filter((t) => t.length >= 2 && !/^(shorts|short|reel|reels|video|영상|쇼츠|틱톡|릴스)$/.test(t));
  if (!tokens.length) return true;
  const hay = `${c?.title || ""} ${c?.description || ""}`.toLowerCase();
  const hit = tokens.filter((t) => hay.includes(t)).length;
  const need = tokens.length >= 3 ? 2 : 1;
  return hit >= need;
}

/** 플랫폼 카드의 청정도 — 워터마크·방송사·스톡·2차 재업로드면 null */
function pfCleanCard(c: Dict): Dict | null {
  const title = String(c?.title || "");
  const author = String(c?.channelTitle || "");
  const hay = `${title} ${author} ${c?.description || ""}`;
  if (PF_BAD_RE.test(hay)) return null;
  if (PF_BROADCAST_AUTHOR_RE.test(author.replace(/^[@\/]/, ""))) return null;
  if (/stock\s*footage|뉴스\s*영상|방송\s*캡처|news\s*clip/i.test(title)) return null;
  // 랭킹·모음·합본은 남의 영상을 짜깁기한 2차 재업로드 — 유튜브 필터와 같은 기준으로 아예 뺀다
  if (/랭킹|모음|합본|총정리|몰아보기|레전드|compilation|best\s*of|top\s*\d+|TOP\s*\d+/i.test(title)) return null;

  let s = 20;
  const why: string[] = ["원본"];
  const secs = Number(c?.durationSec || 0);
  if (secs >= 8 && secs <= 90) { s += 6; why.push("숏폼 길이"); }
  else if (secs > 600) { s -= 8; why.push("장시간"); }
  if (author) { s += 3; why.push("게시자 확인"); }
  // 다른 플랫폼 이름이 제목에 박혀 있으면 타 플랫폼에서 퍼온 2차 재업로드일 가능성 → 감점
  if ((title.match(PF_OTHER_PLATFORM_RE) || []).length >= 1) { s -= 6; why.push("타플랫폼 표기"); }
  if (/모음|합본|레전드|총정리|compilation|best\s*of|top\s*\d/i.test(title)) s -= 10;
  return { score: s, why: why.join("·") };
}

const pfCache: Dict = {};

async function pfSerper(path: string, payload: Dict, timeoutMs = 12_000): Promise<Dict> {
  if (!SERPER_API_KEY) return { ok: false, error: "SERPER_API_KEY 없음" };
  try {
    const res = await fetch(`https://google.serper.dev/${path}`, {
      method: "POST",
      headers: { "X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(timeoutMs),
    });
    const body: any = await res.json().catch(() => null);
    if (!res.ok) return { ok: false, status: res.status, error: String(body?.message || `HTTP ${res.status}`).slice(0, 160) };
    return { ok: true, data: body };
  } catch (e) {
    return { ok: false, error: scrubKeys((e as Error)?.message || "Serper 호출 실패") };
  }
}

/** 구글 결과가 google.com/goto?url=… 로 감싸 오면 실제 주소로 풀어 준다(Serper /resolve, 무료) */
async function pfUnwrap(data: Dict): Promise<Dict> {
  const list = arr(data?.videos || data?.organic);
  const wrapped = list.some((x: Dict) => String(x?.link || "").includes("google.com/goto"));
  if (!wrapped) return data;
  const r = await pfSerper("resolve", data, 12_000);
  return r.ok && r.data ? r.data : data;
}

/** 한 플랫폼에서 영상 후보 찾기 */
async function pfSearchOne(pfKey: string, query: string, lang: string, num = 10): Promise<Dict[]> {
  const q = String(query || "").replace(/\s+/g, " ").trim().slice(0, 90);
  if (!q) return [];
  const host = (PF_SEARCH_HOSTS.find((x) => x[0] === pfKey) || [])[1] || "";
  if (!host) return [];
  const cacheKey = `pf|${pfKey}|${q}`;
  const hit = pfCache[cacheKey];
  if (hit && Date.now() - hit.at < PF_TTL_MS) return hit.items;
  const full = `site:${host} ${q}`;
  const r = await pfSerper("videos", {
    q: full,
    gl: lang === "ja" ? "jp" : lang === "en" ? "us" : "kr",
    hl: lang === "ja" ? "ja" : lang === "en" ? "en" : "ko",
    num,
  });
  if (!r.ok) return [];
  const data = await pfUnwrap(r.data);
  const items: Dict[] = [];
  for (const x of arr(data?.videos || data?.organic)) {
    const url = pfCanonical(String((x as Dict)?.link || ""));
    const p = pfPlatformOf(url);
    if (!url || p !== pfKey) continue;
    const meta = PF_META[p] || PF_META.youtube;
    const durTxt = String((x as Dict)?.duration || "");
    const secs = parseDurationText(durTxt);
    const card: Dict = {
      platform: p,
      platformLabel: meta.label,
      platformFlag: meta.flag,
      videoId: "",
      pfId: url,
      url,
      watchUrl: url,
      title: ssText((x as Dict)?.title || (x as Dict)?.snippet, 160),
      titleKo: "",
      summaryKo: "",
      channelTitle: pfAuthorOf(url),
      thumbnail: String((x as Dict)?.imageUrl || ""),
      thumbnailHq: String((x as Dict)?.imageUrl || ""),
      viewCount: 0,
      likeCount: 0,
      commentCount: 0,
      durationSec: secs || null,
      durationText: durTxt || ssDurText(secs),
      isShort: secs > 0 && secs <= 62,
      publishedAt: String((x as Dict)?.date || ""),
      description: ssText((x as Dict)?.snippet || "", 320),
      tags: [],
      source: "platform",
      downloader: { name: meta.dl1, url: meta.dl1Url, name2: meta.dl2, url2: meta.dl2Url },
    };
    const clean = pfCleanCard(card);
    if (!clean) continue;
    // 글·이미지 글(영상 아님)과 주제가 다른 결과는 버린다
    if (pfKey === "reddit" && !(secs > 0)) continue;
    if (!pfRelevant(card, q)) continue;
    card.cleanWhy = clean.why;
    card.cleanScore = clean.score;
    if (!items.some((it) => it.url === card.url)) items.push(card);
    if (items.length >= num) break;
  }
  items.sort((a, b) => Number(b.cleanScore || 0) - Number(a.cleanScore || 0));
  pfCache[cacheKey] = { at: Date.now(), items };
  if (Object.keys(pfCache).length > 80) {
    for (const k of Object.keys(pfCache).slice(0, 20)) delete pfCache[k];
  }
  return items;
}

/** 여러 플랫폼을 병렬로 찾아 플랫폼이 골고루 섞이게 돌려준다 */
async function pfSearchMany(queries: string[], lang: string, perPlatform = 6): Promise<Dict> {
  if (!SERPER_API_KEY) return { ok: false, items: [], counts: {}, error: "SERPER_API_KEY 없음" };
  const qs = queries.map((q) => String(q || "").replace(/\s+/g, " ").trim()).filter(Boolean).slice(0, 2);
  if (!qs.length) return { ok: false, items: [], counts: {}, error: "검색어 없음" };
  const jobs: Promise<Dict[]>[] = [];
  const tags: string[] = [];
  for (const [pfKey] of PF_SEARCH_HOSTS) {
    for (const q of qs) {
      tags.push(`${pfKey}:${q}`);
      jobs.push(pfSearchOne(pfKey, q, lang, perPlatform).catch(() => []));
    }
  }
  const settled = await Promise.allSettled(jobs);
  const byPlatform: Dict = {};
  const counts: Dict = {};
  settled.forEach((res, i) => {
    if (res.status !== "fulfilled") return;
    const pfKey = tags[i].split(":")[0];
    for (const it of res.value) {
      const arrKey = pfKey;
      byPlatform[arrKey] = byPlatform[arrKey] || [];
      if (!byPlatform[arrKey].some((x: Dict) => x.url === it.url)) byPlatform[arrKey].push(it);
    }
  });
  // 플랫폼 라운드로빈 — 한 플랫폼이 목록을 독차지하지 않게
  const out: Dict[] = [];
  const order = Object.keys(byPlatform).sort((a, b) => (byPlatform[b].length || 0) - (byPlatform[a].length || 0));
  let guard = 0;
  while (out.length < 14 && guard < 60) {
    let added = false;
    for (const p of order) {
      const list = byPlatform[p] || [];
      const next = list.find((x: Dict) => !out.some((o) => o.url === x.url));
      if (next) { out.push(next); added = true; }
      if (out.length >= 14) break;
    }
    if (!added) break;
    guard++;
  }
  for (const p of Object.keys(byPlatform)) counts[p] = byPlatform[p].length;
  return { ok: out.length > 0, items: out, counts, platforms: Object.keys(byPlatform) };
}

/** 채널 성격에 맞는 실제 검색어 2~3개 (첫 번째가 대표) */
function ssClipQueries(spec: ShortsChannelSpec, topic: string, notes: string): string[] {
  const base = String(topic || "").replace(/https?:\/\/\S+/g, " ").replace(/\s+/g, " ").trim().slice(0, 70);
  const out: string[] = [];
  const add = (q: string) => {
    const t = String(q || "").replace(/\s+/g, " ").trim().slice(0, 90);
    if (t && !out.includes(t)) out.push(t);
  };
  add(base);
  if (spec.key === "jp") {
    add(`${base} 자영업`);
    add(`${base} 폐업`);
  } else if (spec.key === "gt") {
    add(`${base} 드라마 명장면`);
    add(`${base} 다시보기`);
  } else if (spec.key === "rescenews") {
    add(`${base} 리센느`);
    add(`${base} 아이돌 뉴스`);
  } else if (spec.key === "sk") {
    if (spec.skMode === "general") {
      add(`${base} 예능`);
      add(`${base} 방송`);
    } else {
      add(`${base} 리센느`);
      add(`${base} RESCENE`);
    }
  } else {
    add(`${base} shorts`);
    add(`${base} 외국인 반응`);
  }
  return out.slice(0, 3);
}

/** 주제 문장에서 실제 유튜브 검색어 2~3개를 뽑는다(긴 문장을 그대로 넣으면 엉뚱한 영상이 나온다) */
async function ssQueryPlan(spec: ShortsChannelSpec, topic: string): Promise<{ queries: string[]; provider: string | null }> {
  const cleaned = String(topic || "").replace(/https?:\/\/\S+/g, " ").replace(/\s+/g, " ").trim().slice(0, 120);
  const fallback = ssClipQueries(spec, cleaned, "");
  const system = [
    "너는 유튜브 검색어를 만드는 사람이다. 주어진 소재 문장에서 유튜브에서 실제 영상을 찾을 수 있는 짧은 검색어를 만든다.",
    "- 검색어는 2~5단어. 문장·질문 형태 금지(예: '일본 편의점 도시락' O / '왜 두 배인데 줄 서는 이유' X).",
    "- 소재의 핵심 대상 + 장소/국가를 넣는다.",
    "- 출력은 JSON 하나뿐. 설명·코드블록을 붙이지 않는다.",
  ].join("\n");
  const user = [
    `# 채널: ${spec.flag} ${spec.name} (${spec.sub})`,
    `# 소재: ${cleaned}`,
    "# 출력 형식",
    '{"ko":"한국어 검색어","en":"영어 검색어","ja":"일본어 검색어"}',
  ].join("\n");
  for (const w of SS_WRITERS.slice(0, 2)) {
    const attempts: SSAttempt[] = [];
    const got = await ssCallStructured(w, system, user, 220, 12_000, "write", attempts);
    const j = got.json;
    if (!j) continue;
    const k = String(j.ko || "").trim().slice(0, 60);
    const e = String(j.en || "").trim().slice(0, 60);
    const ja = String(j.ja || "").trim().slice(0, 60);
    const out: string[] = [];
    const primary = k || e || ja;
    const second = e || ja || k;
    for (const q of [primary, second, ...fallback]) {
      const t = String(q || "").replace(/\s+/g, " ").trim();
      if (t && !out.includes(t)) out.push(t);
    }
    if (out.length) return { queries: out.slice(0, 3), provider: got.label || got.provider || null };
  }
  return { queries: fallback, provider: null };
}

const ssPublicMetaCache: Record<string, Dict> = {};

function parseDurationText(txt: string): number {
  const parts = String(txt || "").trim().split(":").map((x) => Number(x));
  if (parts.some((n) => !Number.isFinite(n))) return 0;
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  return 0;
}

async function ssYtPublicSearchIds(query: string, lang: string, max: number): Promise<string[]> {
  try {
    const hl = lang === "ja" ? "ja" : lang === "en" ? "en" : "ko";
    const gl = lang === "ja" ? "JP" : lang === "en" ? "US" : "KR";
    const u = `https://www.youtube.com/results?search_query=${encodeURIComponent(query)}&hl=${hl}&gl=${gl}`;
    const res = await fetch(u, {
      headers: {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept-Language": `${hl},en;q=0.8`,
      },
      signal: AbortSignal.timeout(10_000),
    });
    if (!res.ok) return [];
    const html = await res.text();
    const m = html.match(/var ytInitialData\s*=\s*(\{.*?\});\s*<\/script>/s);
    const out: string[] = [];
    if (m) {
      const root = JSON.parse(m[1]);
      const walk = (node: unknown) => {
        if (!node || typeof node !== "object" || out.length >= max) return;
        if (Array.isArray(node)) {
          for (const it of node) walk(it);
          return;
        }
        const obj = node as Dict;
        if (obj.videoRenderer && typeof obj.videoRenderer === "object") {
          const vr = obj.videoRenderer as Dict;
          const vid = String(vr.videoId || "");
          if (vid && !out.includes(vid)) {
            out.push(vid);
            const titleRuns = arr((vr.title as Dict)?.runs);
            const title = titleRuns.map((r) => String((r as Dict)?.text || "")).join("") || String((vr.title as Dict)?.simpleText || "");
            const chRuns = arr((vr.ownerText as Dict)?.runs);
            const ch = String((chRuns[0] as Dict)?.text || "");
            const durTxt = String((vr.lengthText as Dict)?.simpleText || "");
            const viewTxt = String((vr.viewCountText as Dict)?.simpleText || "").replace(/[^0-9]/g, "");
            ssPublicMetaCache[vid] = {
              id: vid,
              snippet: {
                title,
                channelTitle: ch,
                description: "",
                publishedAt: "",
                thumbnails: { medium: { url: `https://i.ytimg.com/vi/${vid}/mqdefault.jpg` } },
              },
              contentDetails: { duration: durTxt ? `PT${parseDurationText(durTxt)}S` : "PT0S" },
              statistics: { viewCount: viewTxt || "0" },
              _publicDurationSec: parseDurationText(durTxt),
            };
          }
        }
        /* 쇼츠 선반은 videoRenderer 가 아니라 reelItemRenderer / shortsLockupViewModel 로 온다.
           이걸 안 읽으면 검색 결과에 쇼츠가 있어도 통째로 놓쳐 추천 풀이 롱폼만 찬다. */
        const reel = (obj.reelItemRenderer || null) as Dict | null;
        if (reel && typeof reel === "object") {
          const vid = String(reel.videoId || "");
          if (vid && !out.includes(vid)) {
            out.push(vid);
            const head = String((reel.headline as Dict)?.simpleText || "");
            const viewTxt = String((reel.viewCountText as Dict)?.simpleText || "").replace(/[^0-9]/g, "");
            ssPublicMetaCache[vid] = {
              id: vid,
              snippet: {
                title: head,
                channelTitle: "",
                description: "",
                publishedAt: "",
                thumbnails: { medium: { url: `https://i.ytimg.com/vi/${vid}/mqdefault.jpg` } },
              },
              contentDetails: { duration: "PT45S" },
              statistics: { viewCount: viewTxt || "0" },
              _publicDurationSec: 45,
            };
          }
        }
        const lockup = (obj.shortsLockupViewModel || null) as Dict | null;
        if (lockup && typeof lockup === "object") {
          const vid = String(lockup.videoId || "");
          const ov = (lockup.overlayMetadata || {}) as Dict;
          const head = String((ov.primaryText as Dict)?.content || "");
          const viewTxt = String((ov.secondaryText as Dict)?.content || "").replace(/[^0-9]/g, "");
          if (vid && !out.includes(vid)) {
            out.push(vid);
            ssPublicMetaCache[vid] = {
              id: vid,
              snippet: {
                title: head,
                channelTitle: "",
                description: "",
                publishedAt: "",
                thumbnails: { medium: { url: `https://i.ytimg.com/vi/${vid}/mqdefault.jpg` } },
              },
              contentDetails: { duration: "PT45S" },
              statistics: { viewCount: viewTxt || "0" },
              _publicDurationSec: 45,
            };
          }
        }
        for (const k of Object.keys(obj)) walk(obj[k]);
      };
      walk(root);
    }
    if (!out.length) {
      for (const rm of html.matchAll(/"videoId":"([A-Za-z0-9_-]{11})"/g)) {
        const vid = rm[1];
        if (vid && !out.includes(vid)) {
          out.push(vid);
          if (out.length >= max) break;
        }
      }
    }
    return out;
  } catch (_e) {
    return [];
  }
}

async function ssYtSearchIds(query: string, lang: string, token: string, shortOnly: boolean, max: number): Promise<string[]> {
  // 1순위: 유튜브 공개 검색 (API 할당량 0포인트 소모)
  if (!shortOnly) {
    const pub = await ssYtPublicSearchIds(query, lang, max);
    if (pub.length >= 3) return pub;
  }
  // 2순위(예비): 공개 검색 실패/부족 시 공식 search.list API 사용
  const q = new URLSearchParams({
    part: "snippet",
    q: query,
    type: "video",
    maxResults: String(Math.max(1, Math.min(20, max))),
    order: "relevance",
    relevanceLanguage: lang,
  });
  if (shortOnly) q.set("videoDuration", "short");
  const res = await fetch(`https://www.googleapis.com/youtube/v3/search?${q.toString()}`, {
    headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
    signal: AbortSignal.timeout(15_000),
  });
  const body = await res.json();
  if (!res.ok) throw new Error(String(body?.error?.message || `HTTP ${res.status}`).slice(0, 180));
  return arr(body.items).map((it: Dict) => String(it?.id?.videoId || "")).filter(Boolean);
}

/* 후보들의 제목·설명만 보고 한국어 한 줄 요약을 붙인다(한 번의 무료 AI 호출) */
async function ssSummarizeClips(spec: ShortsChannelSpec, list: Dict[]): Promise<Dict> {
  const items = list.slice(0, SS_MAX_CLIPS).map((c) => ({
    id: c.videoId,
    title: String(c.title || "").slice(0, 120),
    channel: String(c.channelTitle || "").slice(0, 50),
    desc: String(c.description || "").slice(0, 260),
  }));
  if (!items.length) return { ok: false, provider: null };
  const system = [
    "너는 유튜브 쇼츠 제작 보조다. 주어진 영상들의 제목·채널·설명만 보고 '무슨 내용의 영상인지'를 정리한다.",
    "- 설명에 없는 사실·수치·인물을 절대 지어내지 않는다.",
    "- 한국어 한 줄(25~45자, 문장 하나)로 '누가/무엇을/어떻게'가 보이게 쓴다.",
    "- 제목이 외국어면 titleKo 에 자연스러운 한국어 제목을 쓴다.",
    "- 출력은 JSON 하나뿐이다. 인사·설명·코드블록을 붙이지 않는다.",
  ].join("\n");
  const user = [
    `# 채널: ${spec.flag} ${spec.name} — ${spec.sub}`,
    "# 출력 형식",
    '{"items":[{"id":"영상ID","titleKo":"한국어 제목","summary":"한국어 한 줄 요약"}]}',
    "",
    "# 영상 목록",
    ...items.map((it) => `- id: ${it.id}\n  제목: ${it.title}\n  채널: ${it.channel}\n  설명: ${it.desc || "(설명 없음)"}`),
  ].join("\n");
  for (const w of SS_WRITERS.slice(0, 3)) {
    const attempts: SSAttempt[] = [];
    const got = await ssCallStructured(w, system, user, 1_100, 15_000, "write", attempts);
    if (got.json && arr(got.json.items).length) {
      return { ok: true, provider: got.provider, label: got.label, items: arr(got.json.items) };
    }
  }
  return { ok: false, provider: null, label: null, items: [] };
}

const ssClipCache: Dict = {};

/** 1단계 — 주제로 실제 유튜브 클립 후보군 6~8개 (직접 입력한 URL 은 맨 위) */
async function ssClipSearch(spec: ShortsChannelSpec, topic: string, notes: string): Promise<Dict> {
  const t0 = Date.now();
  const key = `${spec.key}|${topic.toLowerCase()}|${notes.slice(0, 200).toLowerCase()}`;
  const hit = ssClipCache[key];
  if (hit && Date.now() - hit.at < SS_CLIP_TTL_MS) {
    return { ...hit.data, cached: true, elapsedMs: Date.now() - t0 };
  }

  let queries = ssClipQueries(spec, topic, notes);
  let queryProvider: string | null = null;
  if (topic) {
    try {
      const plan = await ssQueryPlan(spec, topic);
      if (plan.queries.length) {
        queries = plan.queries;
        queryProvider = plan.provider;
      }
    } catch (_e) { /* 검색어 뽑기 실패 → 기본 검색어로 */ }
  }
  let token = "";
  let tokenError: string | null = null;
  try {
    token = await ssYoutubeToken();
  } catch (e) {
    tokenError = scrubKeys((e as Error)?.message || "유튜브 토큰 발급 실패");
  }
  if (!token) {
    return {
      ok: false,
      action: "clip_search",
      channel: spec.key,
      channelLabel: `${spec.flag} ${spec.name}`,
      topic,
      queries,
      candidates: [],
      source: null,
      note: null,
      error: tokenError || "유튜브 검색을 쓸 수 없습니다.",
      elapsedMs: Date.now() - t0,
    };
  }

  const lang = spec.ytLang || "ko";
  const ids: string[] = [];
  const used: string[] = [];
  let searchError: string | null = null;
  const pushIds = (list: string[]) => {
    for (const id of list) if (id && !ids.includes(id)) ids.push(id);
  };

  try {
    // 1차: 롱폼 + 쇼츠를 함께 받는다(예전엔 검색어에 -shorts 를 붙여 쇼츠를 통째로 빼버려 롱폼만 나왔다)
    for (const q of queries.slice(0, 2)) {
      try {
        pushIds(await ssYtSearchIds(q, lang, token, false, 12));
        used.push(q);
      } catch (e) {
        searchError = scrubKeys((e as Error)?.message || "검색 실패");
      }
      if (ids.length >= 20) break;
    }
    // 1-2차: 쇼츠 후보 보강 — 같은 검색어에 #shorts 를 붙여 한 번 더 찾는다(공개 검색 = 할당량 0)
    if (ids.length < 20 && queries[0]) {
      try {
        const more = await ssYtPublicSearchIds(`${queries[0]} #shorts`, lang, 8);
        if (more.length) {
          pushIds(more);
          used.push(`${queries[0]} #shorts`);
        }
      } catch (_e) { /* 쇼츠 보강 실패는 무시 — 롱폼만으로도 후보는 만든다 */ }
    }
    // 2차: 결과가 너무 적으면 일반 검색어로 보충
    if (ids.length < 6) {
      for (const q of queries.slice(0, 1)) {
        try {
          pushIds(await ssYtSearchIds(q, lang, token, false, 10));
          if (!used.includes(q)) used.push(q);
        } catch (e) {
          searchError = searchError || scrubKeys((e as Error)?.message || "검색 실패");
        }
        if (ids.length >= 16) break;
      }
    }
  } catch (e) {
    searchError = scrubKeys((e as Error)?.message || "검색 실패");
  }

  const wanted = ids.slice(0, 20);
  let details: Dict[] = [];
  try {
    details = await ssYtVideosByIds(wanted, token);
  } catch (e) {
    // 할당량 초과 등 API 실패 시 공개 검색에서 캐시한 메타(0포인트)로 폴백
    details = wanted.map((id) => ssPublicMetaCache[id]).filter((v): v is Dict => !!v);
    if (!details.length) {
      searchError = searchError || scrubKeys((e as Error)?.message || "영상 정보를 읽지 못했습니다.");
    }
  }

  /* 청정도 점수 — 형식이 아니라 '워터마크·방송사 로고·2차 자막이 없는 원본'인지로 줄을 세운다.
     쇼츠도 원본 직캠·현장이면 후보에 들어온다(예전엔 60초 이하를 전부 버렸다).
     주제 해시로 롱폼/쇼츠 우선순위를 조금씩 돌려, 검색할 때마다 양쪽이 골고루 1순위가 되게 한다. */
  const shortBias = (() => {
    let h = 0;
    for (const ch of String(topic || "")) h = (h * 31 + ch.charCodeAt(0)) % 9_973;
    return h % 2 === 0 ? 3 : -3;
  })();
  const clipScore = (c: Dict): number => {
    const clean = ssClipClean(c);
    if (!clean.keep) return -1000;
    const fit = ssLangFit(spec, c);
    if (fit <= -1000) return -1000;
    return clean.score + fit + (ssIsShortCard(c) ? shortBias : -shortBias);
  };

  let allCards: Dict[] = wanted
    .map((id) => details.find((v: Dict) => String(v?.id) === id))
    .filter((v): v is Dict => !!v)
    .map((v: Dict) => ssClipCard(v, { source: "search" }))
    .sort((a: Dict, b: Dict) => clipScore(b) - clipScore(a));

  // 워터마크·2차 편집·스톡은 아예 뺀다 — 남는 원본이 없을 때만 후보 없음으로 안내한다
  const cleanCards = allCards.filter((c) => clipScore(c) > -1000);
  let candidates: Dict[] = (cleanCards.length ? cleanCards : []).slice(0, SS_MAX_CLIPS);

  // 참고 메모에 직접 넣은 유튜브 링크 → 맨 위 '직접 입력한 영상'
  const directIds: string[] = [];
  for (const url of ssYtUrlsIn(notes)) {
    const id = ssVideoIdOf(url);
    if (id && !directIds.includes(id)) directIds.push(id);
  }
  if (directIds.length) {
    try {
      const dv = await ssYtVideosByIds(directIds.slice(0, 3), token);
      const cards = dv.map((v: Dict) => ssClipCard(v, { source: "direct", badge: "직접 입력한 영상" }));
      const directSet = cards.map((c) => c.videoId);
      candidates = cards.concat(candidates.filter((c) => !directSet.includes(c.videoId)));
    } catch (_e) { /* 직접 링크 조회 실패는 무시하고 검색 결과로 간다 */ }
  }

  candidates = candidates.slice(0, directIds.length ? directIds.length : 1);
  const ytCandidates = candidates.slice();

  /* 🌐 전 플랫폼 클립 후보 — 유튜브 "최적 1개" 아래에 인스타·틱톡·X·페북·레딧·네이버 원본을 덧붙인다.
     (대본 자동 제작에 쓰는 후보 1순위는 그대로 유튜브 최적본 → 기존 동작을 깨지 않는다) */
  let pfClips: Dict[] = [];
  let pfInfo: Dict = { ok: false, items: [], counts: {} };
  try {
    pfInfo = await pfSearchMany(queries.length ? queries.slice(0, 2) : [topic], lang, 5);
    pfClips = arr(pfInfo.items).slice(0, 5);
  } catch (_e) { pfClips = []; }
  if (pfClips.length) {
    const seen = new Set(candidates.map((c) => String(c.url || "")));
    for (const c of pfClips) {
      if (!c?.url || seen.has(String(c.url))) continue;
      seen.add(String(c.url));
      candidates.push({ ...c, source: "platform", badge: `${c.platformFlag || ""} ${c.platformLabel || ""}`.trim() });
    }
  }

  // 한국어 한 줄 요약 — 실패해도 후보 목록 자체는 그대로 쓴다(유튜브 카드만 요약)
  let summaryProvider: string | null = null;
  if (ytCandidates.length) {
    const sum = await ssSummarizeClips(spec, ytCandidates);
    if (sum.ok) {
      summaryProvider = sum.label || sum.provider || null;
      const byId: Dict = {};
      for (const it of arr(sum.items)) byId[String(it?.id || "")] = it;
      candidates = candidates.map((c) => {
        const it = c.videoId ? byId[c.videoId] : null;
        return it
          ? { ...c, titleKo: ssText(it.titleKo, 120), summaryKo: ssText(it.summary, 120) }
          : c;
      });
    }
  }

  const data = {
    ok: candidates.length > 0,
    action: "clip_search",
    channel: spec.key,
    channelLabel: `${spec.flag} ${spec.name}`,
    topic,
    queries: used.length ? used : queries.slice(0, 1),
    source: pfClips.length ? "YouTube + 전 플랫폼(인스타·틱톡·X·페북·레딧·네이버)" : "YouTube Data API",
    candidates,
    count: candidates.length,
    directCount: directIds.length,
    platformClips: pfClips.map((c) => ({ platform: c.platform, url: c.url, title: String(c.title || "").slice(0, 80) })),
    platformCounts: pfInfo.counts || {},
    serper: !!SERPER_API_KEY,
    summaryProvider,
    queryProvider,
    note: candidates.length
      ? null
      : "이 주제로는 워터마크·방송사 로고·2차 편집이 없는 원본 영상을 찾지 못했습니다. 주제를 조금 넓히거나 참고 메모에 원본 링크를 넣어 주세요.",
    error: searchError && !candidates.length ? searchError : null,
    elapsedMs: Date.now() - t0,
  };
  if (candidates.length) ssClipCache[key] = { at: Date.now(), data };
  if (Object.keys(ssClipCache).length > 40) {
    for (const k of Object.keys(ssClipCache).slice(0, 10)) delete ssClipCache[k];
  }
  return data;
}

/* ── 🔥 오늘의 추천 주제 (이미 올린 소재는 빼고) ───────────────── */
function ssPubTopics(text: string): string[] {
  const out: string[] = [];
  for (const line of String(text || "").split("\n")) {
    const t = line.trim();
    if (!t.startsWith("|")) continue;
    const cells = t.split("|").map((x) => x.trim());
    if (cells.length < 4) continue;
    const topic = (cells[2] || "").replace(/\\/g, "").replace(/\*\*/g, "").trim();
    if (!topic || /^:?-{2,}:?$/.test(topic) || topic === "소재") continue;
    if (out.includes(topic)) continue;
    out.push(topic.slice(0, 140));
  }
  return out;
}

let ssPubCache: { at: number; data: Dict } | null = null;

async function ssPublishedTopics(): Promise<Dict> {
  if (ssPubCache && Date.now() - ssPubCache.at < SS_IDEA_TTL_MS) {
    return { ...ssPubCache.data, cached: true };
  }
  try {
    const page = await ssNotionPageText(SS_PUBLISHED_PAGE, 2);
    const topics = ssPubTopics(String(page.text || ""));
    const data = { ok: true, topics, count: topics.length, lastEdited: page.lastEdited || "", error: null };
    ssPubCache = { at: Date.now(), data };
    return { ...data, cached: false };
  } catch (e) {
    return { ok: false, topics: [], count: 0, lastEdited: "", error: scrubKeys((e as Error)?.message || "노션 목록을 읽지 못했습니다."), cached: false };
  }
}

const SS_IDEA_STYLE: Dict = {
  kr: "해외(미국·일본·유럽·동남아)와 한국을 비교해 숫자·생활비·제도·문화 차이가 선명한 실제 영상 소재. 역관광·감동·황당 사건도 좋다.",
  jp: "퇴직·창업·폐업·임대료·마진·손익분기점처럼 40대 자영업 사장이 실제 겪은 숫자와 경험. 인터뷰·뉴스·계산 예시가 있는 소재.",
  sk: "걸그룹 리센느(RESCENE — 원이·리브·미나미·메이·제나)의 실제 무대·직캠·예능·라디오·브이로그·비하인드·멤버 육성 케미 클립. 리센느 팬덤과 K팝 대중이 모두 빠져드는 입덕/화제 순간만 낸다(타 연예인·일반 예능 금지).",
  sk_general: "한국 연예·아이돌·레전드 예능·방송 화제·논란. 실제 방송·라이브 클립이 존재하는 대중적 이슈 소재.",
  rescenews: "리센느(RESCENE)·K팝·연예 뉴스. 브랜드평판·차트·컴백·무대·인터뷰처럼 기사·공식 발표로 확인되는 숫자와 순위가 있는 소재.",
  gt: "옛 한국 드라마의 실제 명장면·명대사. 모래시계처럼 다시 회자되는 장면, 배우의 레전드 연기, 지금 봐도 통하는 대사가 있는 소재.",
};

/* 채널별 '실제 영상' 씨앗 검색어 — 추천 주제를 상상으로 짓지 않고, 이 검색으로 실제 존재하는 원본을 먼저 찾는다 */
const SS_IDEA_SEEDS: Dict = {
  kr: ["외국인 한국 반응", "foreigners korea reaction", "한국 vs 해외 비교", "korea travel vlog", "외국인 한국 여행 리액션", "living in korea"],
  jp: ["자영업 폐업 사연", "퇴직금 창업 실패", "소상공인 임대료", "치킨집 창업 후기"],
  sk: ["RESCENE 직캠", "리센느 무대", "리센느 예능"],
  sk_general: ["연예 이슈 화제", "아이돌 직캠 무대"],
  rescenews: ["RESCENE 리센느", "리센느 컴백 무대"],
  gt: ["모래시계 명장면", "옛 드라마 명대사", "드라마 레전드 장면"],
};

/** 채널·모드에 맞는 씨앗 검색어 (유튜브 풀과 전 플랫폼 풀이 같이 쓴다) */
function ssIdeaSeeds(spec: ShortsChannelSpec): string[] {
  const seedKey = spec.key === "sk" && spec.skMode === "general" ? "sk_general" : spec.key;
  const seeds: string[] = arr(SS_IDEA_SEEDS[seedKey]).length ? SS_IDEA_SEEDS[seedKey] : SS_IDEA_SEEDS.kr;
  return seeds.map((s: unknown) => String(s || "")).filter(Boolean);
}
async function ssIdeaSourcePool(spec: ShortsChannelSpec): Promise<Dict> {
  const lang = spec.ytLang || "ko";
  const seeds: string[] = ssIdeaSeeds(spec);
  const ids: string[] = [];
  const queries: string[] = [];
  for (const q of seeds.slice(0, 4)) {
    let found: string[] = [];
    try {
      found = await ssYtPublicSearchIds(q, lang, 8);
    } catch (_e) {
      found = [];
    }
    if (!found.length) continue;
    queries.push(q);
    for (const id of found) if (id && !ids.includes(id)) ids.push(id);
    if (ids.length >= 18) break;
  }
  // 쇼츠 보강 — 같은 씨앗에 #shorts 를 붙여 원본 직캠·현장 쇼츠를 따로 모는다(공개 검색 = 할당량 0).
  // 이 보강이 없으면 추천 풀이 롱폼만 차서 '쇼츠도 함께'가 화면에 드러나지 않는다.
  for (const q of seeds.slice(0, 2)) {
    try {
      const found = await ssYtPublicSearchIds(`${q} #shorts`, lang, 6);
      if (found.length) {
        queries.push(`${q} #shorts`);
        for (const id of found) if (id && !ids.includes(id)) ids.push(id);
      }
    } catch (_e) { /* 쇼츠 보강 실패는 무시 — 롱폼 풀만으로 진행 */ }
  }
  // 공개 검색이 막히거나 결과가 적으면(유튜브가 서버 IP를 잠깐 막는 경우) 공식 API 검색으로 한 번 보충한다
  let tokenForSearch = "";
  if (ids.length < 10) {
    try {
      tokenForSearch = await ssYoutubeToken();
      for (const q of seeds.slice(0, 2)) {
        try {
          const more = await ssYtSearchIds(q, lang, tokenForSearch, false, 10);
          for (const id of more) if (id && !ids.includes(id)) ids.push(id);
        } catch (_e) { /* 보충 실패는 무시 */ }
        if (ids.length >= 14) break;
      }
    } catch (_e) { /* 토큰 발급 실패 — 공개 검색 결과만으로 진행 */ }
  }
  if (!ids.length) {
    return { ok: false, queries, videos: [], error: "유튜브 공개 검색에서 영상을 찾지 못했습니다." };
  }

  // 설명까지 읽어 근거를 넓힌다 — 실패하면 공개 검색 메타(0포인트)만으로 진행
  let details: Dict[] = [];
  let tokenError: string | null = null;
  try {
    const token = tokenForSearch || await ssYoutubeToken();
    details = await ssYtVideosByIds(ids.slice(0, 40), token);
  } catch (e) {
    tokenError = scrubKeys((e as Error)?.message || "영상 정보를 읽지 못했습니다.");
  }
  const byId: Dict = {};
  for (const v of details) byId[String(v?.id || "")] = v;

  const allCards: Dict[] = ids
    .map((id) => {
      const v = byId[id] || ssPublicMetaCache[id];
      return v ? ssClipCard(v, { sourceId: id }) : null;
    })
    .filter((x): x is Dict => !!x && !!x.videoId);
  // 워터마크·스톡·방송사 로고·2차 자막·모음/합본/30분 초과는 빼고, 깨끗한 원본 쇼츠는 살린다
  const cards: Dict[] = allCards.filter((c) => ssClipClean(c).keep && ssLangFit(spec, c) > -1000);
  const allIds = new Set(cards.map((c) => c.videoId));
  const fallback = allCards
    .filter((c) => !allIds.has(c.videoId))
    .filter((c) => ssClipClean(c).keep);

  const score = (c: Dict): number => {
    const clean = ssClipClean(c);
    if (!clean.keep) return -1_000;
    const days = c.publishedAt ? (Date.now() - new Date(c.publishedAt).getTime()) / 86_400_000 : 9_999;
    let s = clean.score + ssLangFit(spec, c) + Math.log10(Math.max(1, Number(c.viewCount || 0))) * 4;
    s += days <= 30 ? 6 : days <= 90 ? 3 : days <= 365 ? 1 : 0;
    return s;
  };
  const ranked = (cards.length >= 6 ? cards : cards.concat(fallback))
    .filter((c) => ssClipClean(c).keep && ssLangFit(spec, c) > -1000)
    .sort((a, b) => score(b) - score(a));
  // 롱폼과 원본 쇼츠를 번갈아 깔아, 추천 5개가 롱폼에만 쏠리지 않게 한다
  const pool = ssMixForms(
    ranked.filter((c) => !ssIsShortCard(c)),
    ranked.filter((c) => ssIsShortCard(c)),
    12,
  );
  return {
    ok: pool.length > 0,
    queries,
    videos: pool,
    forms: {
      long: pool.filter((c) => !ssIsShortCard(c)).length,
      short: pool.filter((c) => ssIsShortCard(c)).length,
      dropped: ids.length - pool.length,
    },
    droppedWhy: allCards.filter((c) => !ssClipClean(c).keep).slice(0, 8).map((c) => ({
      title: String(c.title || "").slice(0, 60),
      channel: String(c.channelTitle || "").slice(0, 30),
      isShort: ssIsShortCard(c),
      why: ssClipClean(c).why,
    })),
    error: pool.length ? null : (tokenError || "쓸 만한 원본 영상을 찾지 못했습니다."),
  };
}

async function ssTopicIdeas(spec: ShortsChannelSpec, avoid: string[], force: boolean): Promise<Dict> {
  const t0 = Date.now();
  const pub = await ssPublishedTopics();
  const avoidSet = new Set(avoid.map((x) => String(x || "").trim()).filter(Boolean));
  const published: string[] = arr(pub.topics).slice(-45).map((x: unknown) => String(x || ""));
  const digest = ssGuideDigest(await ssLoadGuides(force), spec);
  /* 유튜브(공개 검색) + 전 플랫폼(인스타·X·틱톡·페북·레딧·네이버)을 같이 찾는다.
     플랫폼 검색이 실패해도 유튜브만으로 그대로 진행한다. */
  const [poolInfo, pfPool] = await Promise.all([
    ssIdeaSourcePool(spec),
    pfSearchMany(ssIdeaSeeds(spec).slice(0, 2), spec.ytLang || "ko", 5).catch(() => ({ ok: false, items: [], counts: {} })),
  ]);
  const videos: Dict[] = arr(poolInfo.videos).slice(0, 10);
  const pfVideos: Dict[] = arr((pfPool as Dict)?.items).slice(0, 8);
  for (const v of videos) { v.platform = "youtube"; v.platformLabel = "YouTube"; v.platformFlag = "▶️"; }

  // 제목·설명만 보고 한국어 한 줄 요약을 붙여, AI가 '영상에 없는 내용'을 지어낼 틈을 줄인다
  let summaryProvider: string | null = null;
  if (videos.length) {
    const sum = await ssSummarizeClips(spec, videos.slice(0, SS_MAX_CLIPS));
    if (sum.ok) {
      summaryProvider = sum.label || sum.provider || null;
      const byId: Dict = {};
      for (const it of arr(sum.items)) byId[String(it?.id || "")] = it;
      for (const v of videos) {
        const it = byId[v.videoId];
        if (it) {
          v.titleKo = ssText(it.titleKo, 120);
          v.summaryKo = ssText(it.summary, 120);
        }
      }
    }
  }

  const system = [
    "너는 쇼츠 채널의 소재 발굴 담당이다. 소재는 유튜브뿐 아니라 인스타그램 릴스·틱톡·X·페이스북·레딧·네이버 영상에서도 고른다.",
    "- 아래 '실제 영상 후보' 목록에 있는 영상만 소재로 쓴다. 목록에 없는 영상·사건을 상상해서 만들지 않는다.",
    "- 각 소재마다 근거 영상 하나를 고르고, 그 영상의 '근거' 값을 videoId 칸에 그대로 적는다(유튜브는 11자 ID, 다른 플랫폼은 URL).",
    "- 5개 소재의 근거 값은 모두 달라야 한다. 같은 영상을 두 번 쓰지 않는다.",
    "- 워터마크·방송사 로고·남의 자막이 없는 '깨끗한 원게시자 원본'을 최우선으로 고른다.",
    "- 스톡 영상, 지상파·종편·외신 뉴스, 남이 자막·나레이션·로고를 박아 재업로드한 영상은 소재로 쓰지 않는다. 의심되면 그 후보를 버린다.",
    "- 후보에 유튜브가 아닌 플랫폼 영상이 3개 이상 있으면, 5개 중 최소 2개는 그 플랫폼 영상에서 고른다(플랫폼이 골고루 섞이게).",
    "- 롱폼과 짧은 영상을 고르게 섞는다.",
    "- 이미 올린 소재와 같은 소재는 절대 내지 않는다(같은 사건의 다른 각도도 금지).",
    "- 확인할 수 없는 사건·수치·루머는 쓰지 않는다.",
    "- 출력은 JSON 하나뿐이다. 인사·설명·코드블록을 붙이지 않는다.",
  ].join("\n");
  const ideaStyle = spec.key === "sk" && spec.skMode === "general"
    ? SS_IDEA_STYLE.sk_general
    : (SS_IDEA_STYLE[spec.key] || SS_IDEA_STYLE.kr);
  const allCands: Dict[] = videos.concat(pfVideos);
  const videoBlock = allCands.length
    ? allCands.map((v, i) => {
      const isYt = (v.platform || "youtube") === "youtube";
      return [
        `${i + 1}. 플랫폼: ${v.platformLabel || "YouTube"} (${v.platform || "youtube"})`,
        `   근거: ${isYt ? v.videoId : (v.url || v.watchUrl)}`,
        `   제목: ${String(v.title || "").slice(0, 140)}`,
        v.titleKo ? `   한국어 제목: ${v.titleKo}` : "",
        v.summaryKo ? `   요약: ${v.summaryKo}` : "",
        `   게시자: ${String(v.channelTitle || "(미상)").slice(0, 60)} · 길이 ${v.durationText || "?"}${isYt ? ` · 조회 ${Number(v.viewCount || 0).toLocaleString("en-US")}` : ""}${v.publishedAt ? ` · 올린 날 ${String(v.publishedAt).slice(0, 10)}` : ""}`,
        `   형식: ${ssIsShortCard(v) ? "짧은 영상(원본·현장)" : "롱폼"} · 청정도: ${v.cleanWhy || ssClipClean(v).why}`,
        v.description ? `   설명: ${String(v.description).slice(0, 240).replace(/\s+/g, " ")}` : "",
      ].filter(Boolean).join("\n");
    }).join("\n")
    : "(후보 없음)";
  const user = [
    `# 채널\n${spec.flag} ${spec.name} — ${spec.sub}\n길이: ${spec.target}`,
    `# 이 채널이 다루는 소재\n${ideaStyle}`,
    `# 채널 규칙 발췌\n${(digest || spec.rules).slice(0, 1_400)}`,
    `# 이미 올린 소재 (중복 금지)\n${published.length ? published.map((x) => `- ${x.slice(0, 90)}`).join("\n") : "(목록 없음)"}`,
    avoidSet.size ? `# 방금 화면에 보여 준 후보 (다시 내지 말 것)\n${[...avoidSet].map((x) => `- ${x.slice(0, 90)}`).join("\n")}` : "",
    `# 실제 영상 후보 (여기 있는 영상만 소재로 쓴다)\n${videoBlock}`,
    "# 요청",
    "서로 완전히 다른 소재 5개(플랫폼·길이 섞어서). 각 소재마다:",
    "- videoId: 위 후보의 '근거' 값 그대로(유튜브는 11자 ID, 다른 플랫폼은 URL)",
    "- title: 그 영상의 실제 내용을 가리키는 제목형 한 줄(한국어, 18~30자, 숫자나 대비가 보이게)",
    "- keywords: 그 영상을 다시 찾을 검색어 1줄(한국어, 필요하면 영어/일본어 병기)",
    "- angle: 왜 터지는지 1줄(시청자가 멈추는 이유) — 영상에 보이는 장면·사실만",
    "",
    "# 출력 형식",
    '{"ideas":[{"videoId":"","title":"","keywords":"","angle":""}]}',
  ].filter(Boolean).join("\n");

  const byKey: Dict = {};
  for (const v of allCands) {
    if ((v.platform || "youtube") === "youtube" && v.videoId) byKey[String(v.videoId)] = v;
    if (v.url) byKey[String(v.url)] = v;
  }
  const usedIds = new Set<string>();
  const attach = (raw: Dict, i: number): Dict => {
    const want = String(raw?.videoId || "").trim();
    let src = byKey[want] || byKey[pfCanonical(want)] || null;
    if (!src) {
      // 모델이 값을 틀렸거나 비웠으면 남은 후보 중 아직 안 쓴 것을 붙여 실제 영상 없이 내보내지 않는다
      src = allCands.find((v) => !usedIds.has(String(v.url || v.videoId))) || allCands[i] || null;
    }
    if (src) usedIds.add(String(src.url || src.videoId));
    const isYt = ((src?.platform || "youtube") === "youtube");
    return {
      id: `idea-${i + 1}`,
      title: ssText(raw?.title, 80),
      keywords: ssText(raw?.keywords, 90),
      angle: ssText(raw?.angle, 120),
      platform: src ? (src.platform || "youtube") : "",
      platformLabel: src ? (src.platformLabel || "YouTube") : "",
      platformFlag: src ? (src.platformFlag || "▶️") : "",
      videoId: src && isYt ? src.videoId : "",
      videoUrl: src ? (src.watchUrl || src.url) : "",
      videoTitle: src ? src.title : "",
      videoTitleKo: src ? src.titleKo || "" : "",
      videoSummary: src ? src.summaryKo || "" : "",
      channelTitle: src ? src.channelTitle : "",
      thumbnail: src ? src.thumbnail : "",
      durationSec: src ? src.durationSec : null,
      durationText: src ? src.durationText || "" : "",
      downloader: src ? (src.downloader || null) : null,
      isShort: src ? ssIsShortCard(src) : false,
      viewCount: src ? Number(src.viewCount || 0) : 0,
      publishedAt: src ? src.publishedAt : "",
      cleanWhy: src ? (src.cleanWhy || null) : null,
      source: src ? ((src.platform || "youtube") === "youtube" ? "youtube" : "platform") : "ai",
    };
  };

  /* 후보에 유튜브 아닌 플랫폼이 넉넉히 있으면 5개 중 최소 2개를 그쪽에서 고르게 한다 */
  const pfCount = pfVideos.length;
  const needMix = pfCount >= 3;
  for (const w of SS_WRITERS.slice(0, 3)) {
    const attempts: SSAttempt[] = [];
    usedIds.clear();
    const got = await ssCallStructured(w, system, user, 1_500, 18_000, "write", attempts);
    if (!got.json) continue;
    const ideas = arr(got.json.ideas)
      .map((it: Dict, i: number) => attach(it, i))
      .filter((it) => it.title)
      .slice(0, 5);
    if (!ideas.length) continue;
    // 같은 영상을 여러 소재에 돌려 쓰면 카드가 겹친다 — 중복이면 다음 모델로 한 번 더 시도한다
    const uniq = new Set(ideas.map((it) => String(it.videoUrl || it.videoId)).filter(Boolean));
    if (ideas.length >= 3 && uniq.size < ideas.length) {
      attempts.push({ provider: got.provider, label: got.label, model: got.model, stage: "write", ok: false, ms: got.ms, error: "후보 영상 중복", errorCode: "duplicate" });
      continue;
    }
    // 플랫폼이 유튜브에만 쏠리면 한 번 더 시도(다른 모델로)
    if (needMix && ideas.filter((it) => it.platform && it.platform !== "youtube").length < 2) {
      attempts.push({ provider: got.provider, label: got.label, model: got.model, stage: "write", ok: false, ms: got.ms, error: "플랫폼 쏠림(유튜브만)", errorCode: "platform_mix" });
      continue;
    }
    return {
      ok: true,
      action: "topic_ideas",
      channel: spec.key,
      channelLabel: `${spec.flag} ${spec.name}`,
      ideas,
      provider: got.provider,
      providerLabel: got.label,
      sources: {
        queries: poolInfo.queries,
        poolCount: videos.length + pfVideos.length,
        poolForms: poolInfo.forms || null,
        pool: videos.slice(0, 12).map((v) => ({
          videoId: v.videoId,
          title: String(v.title || "").slice(0, 70),
          channel: v.channelTitle,
          durationText: v.durationText,
          isShort: ssIsShortCard(v),
          platform: "youtube",
          why: ssClipClean(v).why,
        })),
        platforms: {
          counts: (pfPool as Dict)?.counts || {},
          pool: pfVideos.map((v) => ({
            platform: v.platform,
            url: v.url,
            title: String(v.title || "").slice(0, 70),
            channel: v.channelTitle,
            durationText: v.durationText,
            why: v.cleanWhy || null,
          })),
          serper: !!SERPER_API_KEY,
        },
        linkedCount: ideas.filter((it) => it.videoUrl || it.videoId).length,
        platformMix: ideas.reduce((acc: Dict, it) => {
          const k = it.platform || "ai";
          acc[k] = (acc[k] || 0) + 1;
          return acc;
        }, {}),
        summaryProvider,
        error: poolInfo.error || null,
      },
      published: { ok: pub.ok, count: publicCount(pub.topics), cached: !!pub.cached, lastEdited: pub.lastEdited, error: pub.error || null },
      elapsedMs: Date.now() - t0,
    };
  }
  return {
    ok: false,
    action: "topic_ideas",
    channel: spec.key,
    channelLabel: `${spec.flag} ${spec.name}`,
    ideas: [],
    message: poolInfo.error
      ? `추천 주제를 만들지 못했습니다 — ${poolInfo.error}`
      : "추천 주제를 만들지 못했습니다. 잠시 뒤 다시 시도해 주세요.",
    sources: { queries: poolInfo.queries, poolCount: videos.length, linkedCount: 0, summaryProvider, error: poolInfo.error || null },
    published: { ok: pub.ok, count: publicCount(pub.topics), cached: !!pub.cached, lastEdited: pub.lastEdited, error: pub.error || null },
    elapsedMs: Date.now() - t0,
  };
}

function publicCount(topics: string[] | undefined): number {
  return Array.isArray(topics) ? topics.length : 0;
}

/* ── 선택한 영상의 실제 내용 읽기 (제목·설명·태그·자막) ───────── */
async function ssVideoSource(videoId: string): Promise<Dict> {
  const token = await ssYoutubeToken();
  const items = await ssYtVideosByIds([videoId], token);
  const v = items[0];
  if (!v) throw new Error("선택한 영상 정보를 찾지 못했습니다(삭제·비공개일 수 있습니다).");
  const sn = v.snippet || {};
  const st = v.statistics || {};
  const secs = ssIsoSeconds(v?.contentDetails?.duration || "");
  return {
    videoId,
    url: `https://www.youtube.com/watch?v=${videoId}`,
    title: ssText(sn.title, 200),
    channelTitle: ssText(sn.channelTitle, 80),
    publishedAt: String(sn.publishedAt || ""),
    viewCount: Number(st.viewCount || 0),
    likeCount: Number(st.likeCount || 0),
    commentCount: Number(st.commentCount || 0),
    durationSec: secs,
    durationText: ssDurText(secs),
    thumbnail: String(sn?.thumbnails?.mqdefault?.url || `https://i.ytimg.com/vi/${videoId}/mqdefault.jpg`),
    thumbnailHq: String(sn?.thumbnails?.hqdefault?.url || `https://i.ytimg.com/vi/${videoId}/hqdefault.jpg`),
    description: ssText(sn.description, 4_000),
    tags: arr(sn.tags).slice(0, 20).map((x: unknown) => String(x || "")).filter(Boolean),
  };
}

/* 화면·복사용 — 선택한 영상의 카드 정보 */
function ssSelectedClipOut(src: Dict, captions: Dict): Dict {
  return {
    videoId: src.videoId,
    url: src.url,
    title: src.title,
    channelTitle: src.channelTitle,
    viewCount: src.viewCount,
    durationSec: src.durationSec,
    durationText: src.durationText,
    publishedAt: src.publishedAt,
    thumbnail: src.thumbnail,
    thumbnailHq: src.thumbnailHq,
    descriptionPreview: ssText(src.description, 400),
    tags: arr(src.tags).slice(0, 10),
    captions: {
      ok: !!captions?.ok,
      lang: captions?.lang || null,
      chars: captions?.ok ? String(captions.text || "").length : 0,
      error: captions?.ok ? null : (captions?.error || null),
    },
  };
}

/** Innertube(player) 응답에서 자막 트랙을 읽는다 — 시청 페이지가 429 일 때의 대체 경로 */
async function ssInnertubeCaptions(videoId: string, langs: string[]): Promise<Dict | null> {
  // 키는 코드에 두지 않고 Supabase Secret(YOUTUBE_INNERTUBE_KEY)에서만 읽는다.
  // 미설정이면 요청을 보내지 않고 바로 실패로 두어 시청 페이지 경로로 넘어간다.
  const innertubeKey = Deno.env.get("YOUTUBE_INNERTUBE_KEY")?.trim();
  if (!innertubeKey) return null;
  try {
    const res = await fetch(`https://www.youtube.com/youtubei/v1/player?key=${encodeURIComponent(innertubeKey)}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "User-Agent": "com.google.android.youtube/19.09.37 (Linux; U; Android 11) gzip",
        "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8,ja;q=0.7",
      },
      body: JSON.stringify({
        videoId,
        context: { client: { clientName: "ANDROID", clientVersion: "19.09.37", androidSdkVersion: 30, hl: "ko", gl: "KR" } },
      }),
      signal: AbortSignal.timeout(12_000),
    });
    if (!res.ok) return null;
    const body = await res.json();
    const tracks: Dict[] = arr(body?.captions?.playerCaptionsTracklistRenderer?.captionTracks);
    if (!tracks.length) return null;
    for (const want of langs) {
      const tr = tracks.find((t: Dict) => String(t?.languageCode || "").toLowerCase().startsWith(want));
      if (!tr) continue;
      const base = String(tr.baseUrl || "").replace(/\\u0026/g, "&");
      if (!base) continue;
      const xmlRes = await fetch(base, { signal: AbortSignal.timeout(12_000) });
      const xml = await xmlRes.text();
      const text = [...xml.matchAll(/<text[^>]*>([\s\S]*?)<\/text>/g)]
        .map((x) => x[1]
          .replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#39;/g, "'")
          .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/<[^>]+>/g, " ")
          .replace(/\s+/g, " ").trim())
        .filter(Boolean)
        .join(" ").trim();
      if (text) return { ok: true, lang: want, text: text.slice(0, 6_000), error: null };
    }
    return null;
  } catch (_e) {
    return null;
  }
}

/** 유튜브 시청 페이지의 자막 트랙을 한 번 시도한다(막히면 실패로 두고 제목·설명으로 진행) */
async function ssYtCaptions(videoId: string, langs: string[]): Promise<Dict> {
  const viaApi = await ssInnertubeCaptions(videoId, langs);
  if (viaApi && viaApi.ok) return viaApi;
  try {
    const res = await fetch(`https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}&hl=ko`, {
      headers: {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8,ja;q=0.7",
      },
      signal: AbortSignal.timeout(12_000),
    });
    if (!res.ok) return { ok: false, lang: null, text: "", error: `시청 페이지 HTTP ${res.status}` };
    const html = await res.text();
    const m = html.match(/"captionTracks":(\[[^\]]*\])/);
    if (!m) return { ok: false, lang: null, text: "", error: "자막 트랙 없음" };
    let tracks: Dict[] = [];
    try {
      tracks = JSON.parse(m[1].replace(/\\u0026/g, "&"));
    } catch (_e) {
      tracks = [];
    }
    for (const want of langs) {
      const tr = tracks.find((t: Dict) => String(t?.languageCode || "").toLowerCase().startsWith(want));
      if (!tr) continue;
      const base = String(tr.baseUrl || "").replace(/\\u0026/g, "&").replace(/&fmt=\w+/, "");
      if (!base) continue;
      const xmlRes = await fetch(base, { signal: AbortSignal.timeout(12_000) });
      const xml = await xmlRes.text();
      const text = [...xml.matchAll(/<text[^>]*>([\s\S]*?)<\/text>/g)]
        .map((x) => x[1]
          .replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#39;/g, "'")
          .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/<[^>]+>/g, " ")
          .replace(/\s+/g, " ").trim())
        .filter(Boolean)
        .join(" ")
        .trim();
      if (text) return { ok: true, lang: want, text: text.slice(0, 6_000), error: null };
    }
    return { ok: false, lang: null, text: "", error: "원하는 언어 자막 없음" };
  } catch (e) {
    return { ok: false, lang: null, text: "", error: scrubKeys((e as Error)?.message || "자막 읽기 실패") };
  }
}

/* ── 실행: 쓰기 → 검수 → 클립 ───────────────────────────────── */
async function runShortsStudio(spec: ShortsChannelSpec, topic: string, notes: string, forceGuide: boolean, selectedVideoId?: string, avoidTitles?: string[]): Promise<Dict> {
  const t0 = Date.now();
  const attempts: SSAttempt[] = [];

  /* 2단계 — 선택한 실제 영상의 제목·설명·태그·자막을 읽는다 */
  let src: Dict | null = null;
  let captions: Dict = { ok: false, lang: null, text: "", error: null };
  let sourceError: string | null = null;
  if (selectedVideoId) {
    try {
      src = await ssVideoSource(selectedVideoId);
      const langs = ["ko", "en", "ja"];
      captions = await ssYtCaptions(selectedVideoId, langs);
    } catch (e) {
      sourceError = scrubKeys((e as Error)?.message || "선택한 영상을 읽지 못했습니다.");
    }
  }

  let sourceBlock = "";
  if (src) {
    const lines = [
      "# 선택한 실제 영상 — 대본의 유일한 사실 근거",
      `영상 제목(원제): ${src.title}`,
      `채널: ${src.channelTitle} · 조회수 ${src.viewCount.toLocaleString("en-US")} · 길이 ${src.durationText || "?"} · 올린 날 ${String(src.publishedAt || "").slice(0, 10)}`,
      `영상 URL: ${src.url}`,
      "",
      "## 영상 설명 전문",
      String(src.description || "(설명 없음)").slice(0, 3_600),
    ];
    if (src.tags && src.tags.length) lines.push("", "## 태그", src.tags.join(", "));
    if (captions.ok && captions.text) lines.push("", `## 자막 발췌(${captions.lang} · 앞부분)`, String(captions.text).slice(0, 5_000));
    else lines.push("", "## 자막", "(이 영상의 자막을 읽지 못했다 — 대사 인용·(자막) 표기 금지. 제목·설명에 적힌 사실과 장면 묘사로만 쓴다)");
    sourceBlock = lines.join("\n");
  }

  const guides = await ssLoadGuides(forceGuide);
  const digest = guides.ok ? ssGuideDigest(guides, spec) : "";
  const user = ssWritePrompt(spec, topic, notes, digest, sourceBlock || undefined, avoidTitles);

  let pack: Dict | null = null;
  let writer: { provider: string; label: string; model: string } | null = null;
  for (const w of SS_WRITERS) {
    const got = await ssCallStructured(w, SS_SYSTEM, user, SS_MAX_TOKENS, SS_WRITE_TIMEOUT_MS, "write", attempts);
    const clean = got.json ? ssCleanPack(got.json, spec) : null;
    if (clean) {
      pack = clean;
      writer = { provider: got.provider, label: got.label, model: got.model };
      break;
    }
    if (got.json && !clean) {
      attempts.push({ provider: got.provider, label: got.label, model: got.model, stage: "write", ok: false, ms: got.ms, error: "대본이 비어 있음", errorCode: "empty" });
    }
  }

  if (!pack || !writer) {
    return {
      ok: false,
      action: "shorts_studio",
      channel: spec.key,
      channelLabel: `${spec.flag} ${spec.name}`,
      message: sourceError
        ? `선택한 영상을 읽지 못했습니다 — ${sourceError}`
        : "무료 AI가 모두 응답하지 못했습니다. 잠시 뒤 다시 시도해 주세요.",
      selectedClip: src ? ssSelectedClipOut(src, captions) : null,
      notion: { ok: guides.ok, cached: guides.cached, pages: guides.pages, error: guides.error },
      elapsedMs: Date.now() - t0,
      attempts,
    };
  }

  /* 도파민 검수 — 글쓴 제공자와 다른 곳을 우선 쓴다 */
  const { review, reviewer } = await ssDopaReview(spec, pack, writer.provider, attempts);

  const charCount = [...pack.script].length;
  const charsPerSec = 5.4;
  const estSeconds = Math.round((charCount / charsPerSec) * 10) / 10;
  const lengthOk = charCount >= spec.minChars && charCount <= spec.maxChars;
  const score = review ? review.score : pack.dopamine.score;
  const verdict = review ? review.verdict : (pack.dopamine.score >= 7 ? "PASS" : "FAIL");

  /* 클립 검색어 — 실제 후보 검색은 1단계(clip_search)에서 끝냈다.
     이 단계는 AI 가 뽑은 검색어와 검색 링크만 정리한다(유튜브 할당량 0). */
  const kw = pack.clipKeywords;
  const searchLang = "ko";
  const primary = kw.primary || kw.ko || topic;

  return {
    ok: true,
    action: "shorts_studio",
    channel: spec.key,
    channelLabel: `${spec.flag} ${spec.name}`,
    channelName: spec.name,
    channelFlag: spec.flag,
    target: spec.target,
    topic,
    package: pack,
    script: {
      text: pack.script,
      charCount,
      estSeconds,
      lengthOk,
      range: `${spec.minChars}~${spec.maxChars}자`,
      note: spec.lengthNote,
    },
    dopamine: {
      score,
      verdict: verdict === "FAIL" ? "FAIL" : "PASS",
      needsRewrite: score < 7,
      reasons: review ? review.reasons : pack.dopamine.reasons,
      fixes: review ? review.fixes : pack.dopamine.fixes,
      reviewer: reviewer ? { provider: reviewer.provider, label: reviewer.label, model: reviewer.model } : null,
      selfScore: pack.dopamine.score,
      firstThreeSeconds: review ? review.firstThreeSeconds : "",
    },
    review: review || null,
    provider: writer.provider,
    providerLabel: writer.label,
    model: writer.model,
    selectedClip: src ? ssSelectedClipOut(src, captions) : null,
    sourceNote: src
      ? (captions.ok
        ? `선택한 영상의 설명과 자막(${captions.lang})을 읽고 대본을 썰습니다.`
        : `선택한 영상의 제목·설명을 읽고 대본을 썼습니다. 자막은 읽지 못했습니다(${captions.error || "자막 없음"}).`)
      : (sourceError ? `선택한 영상을 읽지 못했습니다 — ${sourceError}` : null),
    notion: {
      ok: guides.ok,
      cached: guides.cached,
      fetchedAt: guides.fetchedAt,
      pages: guides.pages,
      digestChars: digest.length,
      error: guides.error,
    },
    clips: {
      keywords: kw,
      primary,
      searchLang,
      searchLinks: [
        ssSearchLink("ko", kw.ko || kw.primary || topic),
        ssSearchLink("en", kw.en || kw.primary || topic),
        ssSearchLink("ja", kw.ja || kw.primary || topic),
      ].filter(Boolean),
      videos: [],
      videoFilter: null,
      videoNote: null,
      videoError: null,
      source: src ? "YouTube Data API" : null,
      converter: SS_CNVMP3,
      driveFolder: "https://drive.google.com/drive/folders/1hrK0h2ZKoFS2iBwsjnesNY4oP519mI08",
    },
    elapsedMs: Date.now() - t0,
    attempts,
  };
}


/* ───────────────────────── 🧠 올린 영상 직접 분석 (Gemini) ─────────────────────────
   사용자가 구글 드라이브 '쇼츠 업로드함'에 올린 영상을 서버가 내려받아 Gemini Files API 로
   그대로 넘기고, 화면(장면·행동·표정·자막)과 소리(내레이션·대사)를 **직접 보고** 대본을 쓴다.
   · Files API 파일은 키(프로젝트) 단위 → 업로드에 성공한 키로 폴링·생성까지 끝낸다.
     기본 GEMINI_API_KEY 가 402(선불 크레딧 소진)를 내면 백업 키로 자동으로 넘어간다.
   · 긴 영상을 통째로 넣으면 느리고 토큰이 터진다 → 2단계로 나눈다.
     ① 0.5fps 로 훑어 하이라이트 시작 시각만 뽑고 ② 그 60초 구간만 2fps 로 정밀 시청.
   · 도파민 7점 미만이면 대본을 더 세게 다시 써서 **최대 3회까지 자동 재시도**한다. */
const ADV_UPLOAD_BASE = "https://generativelanguage.googleapis.com/upload/v1beta";
const ADV_MAX_BYTES = 150 * 1024 * 1024;   // 이보다 크면 안내만 하고 멈춘다(엣지함수 메모리·시간 보호)
const ADV_MAX_POLL_MS = 45_000;            // 업로드 뒤 ACTIVE 대기 상한
const ADV_SCAN_TIMEOUT_MS = 60_000;        // 1단계(하이라이트 훑기)
const ADV_WATCH_TIMEOUT_MS = 100_000;      // 2단계(구간 정밀 시청 + 대본)
const ADV_REWRITE_TIMEOUT_MS = 18_000;     // 재작성 1회
const ADV_MAX_TRIES = 3;                   // 도파민 재작성 포함 전체 시도 횟수
const ADV_GEMINI_SECRETS = ["GEMINI_API_KEY", "GEMINI_BACKUP_API_KEY", "GEMINI_FREE_3_API_KEY", "GEMINI_FREE_4_API_KEY",
  "GEMINI_FREE_5_API_KEY", "GEMINI_FREE_6_API_KEY", "GEMINI_FREE_7_API_KEY", "GEMINI_FREE_8_API_KEY",
  "GEMINI_FREE_9_API_KEY", "GEMINI_FREE_10_API_KEY"];

function advIdOf(v: unknown): string {
  const s = String(v == null ? "" : v).trim();
  if (!s) return "";
  if (/^[A-Za-z0-9_-]{20,}$/.test(s)) return s;
  const m = s.match(/\/d\/([A-Za-z0-9_-]{10,})/) || s.match(/[?&]id=([A-Za-z0-9_-]{10,})/);
  return m ? m[1] : "";
}

function advKeys(): string[] {
  const out: string[] = [];
  for (const name of ADV_GEMINI_SECRETS) {
    const k = (Deno.env.get(name) || "").trim();
    if (k && !out.includes(k)) out.push(k);
  }
  return out;
}

async function advDriveToken(): Promise<{ token: string; error: string | null }> {
  const cid = (Deno.env.get("GOOGLE_DRIVE_CLIENT_ID") || "").trim();
  const csec = (Deno.env.get("GOOGLE_DRIVE_CLIENT_SECRET") || "").trim();
  const ref = (Deno.env.get("GOOGLE_DRIVE_REFRESH_TOKEN") || "").trim();
  if (!cid || !csec || !ref) return { token: "", error: "드라이브 인증 정보가 아직 설정되지 않았습니다." };
  try {
    const res = await fetch("https://oauth2.googleapis.com/token", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ client_id: cid, client_secret: csec, refresh_token: ref, grant_type: "refresh_token" }),
      signal: AbortSignal.timeout(15_000),
    });
    const tok = await res.json();
    if (!res.ok || !tok.access_token) return { token: "", error: "구글 드라이브 토큰 갱신 실패" };
    return { token: String(tok.access_token), error: null };
  } catch (e) {
    return { token: "", error: scrubKeys((e as Error)?.message || "드라이브 토큰 오류") };
  }
}

function advClock(sec: number | null): string {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return h ? `${h}:${ssPad2(m)}:${ssPad2(r)}` : `${m}:${ssPad2(r)}`;
}

/** "00:15" / "1:02:15" / "135" → 초 */
function advSeconds(text: unknown): number | null {
  const s = String(text == null ? "" : text).trim().replace(/s$/, "");
  if (!s) return null;
  if (/^\d+$/.test(s)) return Number(s);
  const parts = s.split(":").map((x) => Number(x));
  if (parts.some((n) => !Number.isFinite(n))) return null;
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  return null;
}

/** 드라이브 파일 → Gemini Files API 업로드(스트리밍) → 파일 이름·URI 반환 */
async function advGeminiUpload(
  driveFileId: string,
  size: number,
  mimeType: string,
  displayName: string,
): Promise<{ ok: boolean; key?: string; name?: string; uri?: string; mimeType?: string; error?: string; code?: string }> {
  const keys = advKeys();
  if (!keys.length) {
    return { ok: false, code: "missing_key", error: "서버에 GEMINI_API_KEY 가 설정되어 있지 않습니다." };
  }
  let lastError = "";
  for (const key of keys) {
    /* 1) 업로드 세션 — 키가 크레딧 소진(402)·권한(403)·한도(429)면 다음 키로 */
    let session: Response;
    try {
      session = await fetch(`${ADV_UPLOAD_BASE}/files?key=${encodeURIComponent(key)}`, {
        method: "POST",
        headers: {
          "X-Goog-Upload-Protocol": "resumable",
          "X-Goog-Upload-Command": "start",
          "X-Goog-Upload-Header-Content-Length": String(size),
          "X-Goog-Upload-Header-Content-Type": mimeType,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ file: { display_name: displayName.slice(0, 80) } }),
        signal: AbortSignal.timeout(20_000),
      });
    } catch (e) {
      lastError = scrubKeys((e as Error)?.message || "업로드 세션 오류");
      continue;
    }
    if (!session.ok) {
      const body = await session.text();
      lastError = `업로드 세션 실패 (${session.status}): ${body.slice(0, 180)}`;
      if ([402, 403, 429, 500, 503].includes(session.status)) continue;
      return { ok: false, code: "upload_session_failed", error: lastError };
    }
    const uploadUrl = session.headers.get("x-goog-upload-url") || session.headers.get("X-Goog-Upload-URL");
    if (!uploadUrl) {
      lastError = "업로드 세션 주소를 받지 못했습니다.";
      continue;
    }

    /* 2) 드라이브 영상을 스트림으로 그대로 흘려 넣는다(메모리에 통째로 올리지 않음) */
    const dt = await advDriveToken();
    if (!dt.token) return { ok: false, code: "drive_token_failed", error: dt.error || "드라이브 토큰 오류" };
    let media: Response;
    try {
      media = await fetch(
        `https://www.googleapis.com/drive/v3/files/${encodeURIComponent(driveFileId)}?alt=media&supportsAllDrives=true`,
        { headers: { Authorization: `Bearer ${dt.token}` }, signal: AbortSignal.timeout(150_000) },
      );
    } catch (e) {
      return { ok: false, code: "drive_read_failed", error: scrubKeys((e as Error)?.message || "드라이브 영상 읽기 실패") };
    }
    if (!media.ok || !media.body) {
      return { ok: false, code: "drive_read_failed", error: `드라이브에서 영상을 읽지 못했습니다 (${media.status}).` };
    }
    let up: Response | null = null;
    try {
      /* 청크로 나눠 올린다 — 파일을 통째로 메모리에 잡으면 엣지 워커 메모리 한도를 넘는다 */
      const reader = media.body.getReader();
      const CHUNK = 8 * 1024 * 1024; // Files API 는 8MB 배수 청크만 받는다(마지막 청크 예외)
      let buf = new Uint8Array(CHUNK);
      let filled = 0;
      let offset = 0;
      let failed = false;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        let src = value as Uint8Array;
        let pos = 0;
        while (pos < src.length) {
          const take = Math.min(CHUNK - filled, src.length - pos);
          buf.set(src.subarray(pos, pos + take), filled);
          filled += take;
          pos += take;
          if (filled === CHUNK) {
            const chunk = buf;
            const isLast = offset + filled >= size;
            up = await fetch(uploadUrl, {
              method: "POST",
              headers: {
                "X-Goog-Upload-Offset": String(offset),
                "X-Goog-Upload-Command": isLast ? "upload, finalize" : "upload",
                "Content-Length": String(chunk.length),
                "Content-Type": mimeType,
              },
              body: chunk as unknown as BodyInit,
              signal: AbortSignal.timeout(120_000),
            });
            if (!up.ok) { failed = true; break; }
            offset += filled;
            buf = new Uint8Array(CHUNK);
            filled = 0;
          }
        }
        if (failed) break;
      }
      if (!failed) {
        const isLastNow = offset + filled >= size;
        up = await fetch(uploadUrl, {
          method: "POST",
          headers: {
            "X-Goog-Upload-Offset": String(offset),
            "X-Goog-Upload-Command": isLastNow ? "upload, finalize" : "upload",
            "Content-Length": String(filled),
            "Content-Type": mimeType,
          },
          body: (filled ? buf.subarray(0, filled) : new Uint8Array(0)) as unknown as BodyInit,
          signal: AbortSignal.timeout(120_000),
        });
      }
    } catch (e) {
      lastError = scrubKeys((e as Error)?.message || "영상 업로드 실패");
      continue;
    }
    if (!up) {
      lastError = "영상 업로드 응답이 없습니다.";
      continue;
    }
    const upText = await up.text();
    if (!up.ok) {
      lastError = `영상 업로드 실패 (${up.status}): ${upText.slice(0, 180)}`;
      if ([402, 403, 429, 500, 503].includes(up.status)) continue;
      return { ok: false, code: "upload_failed", error: lastError };
    }
    let j: Dict = {};
    try {
      j = JSON.parse(upText);
    } catch (_e) {
      j = {};
    }
    const name = String(j?.file?.name || "");
    const uri = String(j?.file?.uri || "");
    if (!name || !uri) {
      lastError = "업로드 응답에 파일 주소가 없습니다.";
      continue;
    }
    return { ok: true, key, name, uri, mimeType: String(j?.file?.mimeType || mimeType) };
  }
  return { ok: false, code: "upload_failed", error: lastError || "Gemini 로 영상을 올리지 못했습니다." };
}

/** 업로드한 파일이 ACTIVE 가 될 때까지 짧게 폴링한다 */
async function advWaitActive(name: string, key: string): Promise<Dict | null> {
  const t0 = Date.now();
  while (Date.now() - t0 < ADV_MAX_POLL_MS) {
    try {
      const res = await fetch(`${GEMINI_BASE}/${name}?key=${encodeURIComponent(key)}`, { signal: AbortSignal.timeout(15_000) });
      const j = await res.json();
      const state = String(j?.state || "");
      if (state === "ACTIVE") return j;
      if (state === "FAILED") return null;
    } catch (_e) { /* 잠깐 실패는 다시 본다 */ }
    await sleepMs(2_000);
  }
  return null;
}

/** 영상 + 프롬프트 1회 호출 */
async function advVision(
  key: string,
  model: string,
  fileUri: string,
  mimeType: string,
  prompt: string,
  maxTokens: number,
  timeoutMs: number,
  videoMetadata?: Dict,
  thinkingBudget?: number,
): Promise<{ ok: boolean; json: Dict | null; text: string; status: number; error?: string }> {
  const part: Dict = { fileData: { mimeType, fileUri } };
  if (videoMetadata) part.videoMetadata = videoMetadata;
  const payload: Dict = {
    contents: [{ role: "user", parts: [part, { text: prompt }] }],
    generationConfig: { temperature: 0.5, maxOutputTokens: maxTokens, responseMimeType: "application/json" },
  };
  if (thinkingBudget != null) payload.generationConfig.thinkingConfig = { thinkingBudget };
  let res: Response | null = null;
  try {
    res = await fetch(`${GEMINI_BASE}/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(key)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (e) {
    return { ok: false, json: null, text: "", status: 0, error: scrubKeys((e as Error)?.message || "영상 분석 요청 실패") };
  }
  const text = await res.text();
  if (!res.ok) {
    return { ok: false, json: null, text: "", status: res.status, error: `HTTP ${res.status}: ${text.slice(0, 200)}` };
  }
  let j: Dict = {};
  try {
    j = JSON.parse(text);
  } catch (_e) {
    return { ok: false, json: null, text: "", status: res.status, error: "응답을 읽지 못했습니다." };
  }
  const cand = arr(j?.candidates)[0] as Dict | undefined;
  const body = arr((cand?.content as Dict)?.parts).map((p) => String((p as Dict)?.text || "")).join("");
  const json = ssExtractJson(body);
  return { ok: !!json, json, text: body, status: res.status, error: json ? undefined : (String(cand?.finishReason || "") || "JSON 없음") };
}

async function advDeleteFile(name: string, key: string): Promise<void> {
  try {
    await fetch(`${GEMINI_BASE}/${name}?key=${encodeURIComponent(key)}`, { method: "DELETE", signal: AbortSignal.timeout(10_000) });
  } catch (_e) { /* 지우지 못해도 48시간 뒤 만료된다 */ }
}

/** 1단계 — 영상 전체를 낮은 fps 로 훑어 '쇼츠로 쓸 가장 강한 구간'의 시작 시각만 뽑는다 */
function advScanPrompt(durationSec: number): string {
  return [
    "이 영상 전체를 직접 보고 판단해라(화면 + 소리). 유튜브 쇼츠로 잘라 쓸 때 가장 강한 60초 구간을 고른다.",
    `영상 길이: ${advClock(durationSec)}`,
    "기준: 실제로 벌어지는 일이 가장 눈에 띄는 장면(사고·반전·웃긴 반응·숫자가 화면에 박히는 순간)이 있고, 그 장면에서 말이 끊기지 않는 구간.",
    "출력은 JSON 하나만: {\"highlight\":\"MM:SS\",\"reason\":\"왜 이 구간인지 한 줄\",\"summary\":\"영상 전체 내용 한 줄(사실만)\"}",
    "highlight 는 반드시 그 장면이 시작되는 시각(영상 전체 기준)이다.",
  ].join("\n");
}

/** 2단계 — 고른 구간을 정밀 시청(2fps)하고 채널 규칙에 맞는 대본 세트를 쓴다 */
function advWatchPrompt(spec: ShortsChannelSpec, digest: string, win: { start: number; end: number }, topicHint: string, scan: Dict | null, avoid: string[]): string {
  const out = [
    "# 너의 일",
    `첨부한 영상 구간(${advClock(win.start)} ~ ${advClock(win.end)}, 영상 전체 기준 시각)을 화면과 소리로 **직접 보고**, 아래 채널 규칙에 맞는 유튜브 쇼츠 한 편 세트를 만든다.`,
    "",
    "# 채널",
    `${spec.flag} ${spec.name} — ${spec.sub}`,
    `대본 언어: ${spec.lang} / 길이: ${spec.target}`,
    "",
    "# 채널 규칙 (반드시 지킬 것)",
    spec.rules,
  ];
  if (digest) out.push("", "# 노션 최신 지침서 발췌 (위 규칙과 어긋나면 이쪽을 따른다)", digest);
  if (topicHint) out.push("", "# 사용자가 고른 소재(참고)", topicHint);
  if (scan && (scan.summary || scan.reason)) {
    out.push("", "# 앞 단계에서 이 영상을 훑은 메모", `${String(scan.summary || "")} ${scan.reason ? `· ${String(scan.reason)}` : ""}`.trim());
  }
  if (avoid.length) {
    out.push("", "# 이미 낸 제목 — 같은 각도 금지", avoid.map((t) => `- ${t}`).join("\n"));
  }
  out.push(
    "",
    "# 절대 규칙 — 영상에 있는 것만 쓴다",
    "- 대본·자막·제목·썸네일의 사건·인물·수치·대사는 이 구간에서 실제로 본 장면과 들린 말에서만 가져온다. 영상에 없는 사건·수치를 지어내지 않는다.",
    "- 들리지 않은 대사를 인용하지 않는다. 화면에 보이는 자막은 그대로 옮겨도 된다.",
    "- 숫자가 화면·음성에 실제로 나온 것만 쓴다(한글 독음 원칙은 채널 규칙을 따른다).",
    "- recommendedStartTime 은 이 대본이 시작될 가장 좋은 지점을 **영상 전체 기준 MM:SS** 로 적는다(방금 본 장면이 시작되는 시각).",
    "",
    "# 출력 형식 — 아래 JSON 하나만",
    "{",
    '  "scenes": [{"t":"00:12","what":"화면에서 실제로 보인 것(인물·행동·표정·자막)"}],',
    '  "spoken": "이 구간에서 실제로 들린 내레이션·대사(요약·인용)",',
    '  "onScreenText": "화면에 박힌 자막·자막 그래픽",',
    '  "recommendedStartTime": "00:12",',
    '  "highlightReason": "이 지점을 시작으로 고른 이유 한 줄",',
    '  "thumbMain": "썸네일 메인 문구 (2~5단어, 결과·숫자·인물만)",',
    '  "thumbSub": "썸네일 보조 문구 1줄 (없으면 빈 문자열)",',
    `  "title": "한국어 제목",`,
    '  "titleEn": "영어 제목",',
    '  "titleJa": "일본어 제목",',
    '  "pinnedTitle": ["상단 고정 제목 1줄", "2줄"],',
    '  "hook": "0초에 나갈 첫 문장 그대로",',
    '  "script": "내레이션 대본 전체(문장마다 \\n). TTS가 그대로 읽을 표기",',
    '  "subs": ["script 각 문장을 8~14자로 끊은 화면 자막 8~10개"],',
    '  "pinnedComment": "업로드 직후 고정할 댓글 전문",',
    '  "description": "유튜브 설명란 전문",',
    '  "hashtags": ["#shorts", "태그"],',
    '  "clipKeywords": {"primary": "검색어", "ko": "한국어", "en": "영어", "ja": "일본어"},',
    '  "facts": ["대본에 쓴 사실과 영상 속 근거 (최대 5개)"],',
    '  "dopamine": {"score": 7, "reasons": ["점수 근거 2~3줄"], "fixes": ["더 세게 만들 1~3가지"]},',
    '  "risk": "이대로 올리면 터질 수 있는 것 1줄 (없으면 빈 문자열)"',
    "}",
    `- script 는 공백 포함 ${spec.minChars}~${spec.maxChars}자 안으로 맞춘다(${spec.target}).`,
    "- script 는 한 줄에 12~20자 짧은 문장으로 끊는다(TTS가 읽기 좋게).",
    "- subs 는 위 script 각 문장을 8~14자로 끊어 만든 **화면 자막**이다. 영상 출처 표기(Cr:·@계정)·해시태그·영문 고지를 자막으로 쓰지 않는다.",
    spec.key === "sk"
      ? "- 숏까뜨는 실제 육성 구간을 script 안에 '(자막) 이름: (표정·반응)' 처럼 적는다."
      : "- 인사·배경 설명으로 시작하지 않는다. 0초에 가장 매운 장면부터 던진다.",
  );
  return out.join("\n");
}

const ADV_REWRITE_SYSTEM = `너는 유튜브 쇼츠 채널의 콘텐츠 디렉터다.
이미 실제 영상을 보고 뽑아 둔 사실 메모가 있고, 그 메모만으로 대본 세트를 더 세게 다시 쓴다.
- 메모에 없는 사건·수치·대사를 새로 만들지 않는다.
- 검수에서 지적된 '고칠 것'을 첫 문장과 12~15초 반전에 먼저 반영한다.
- 출력은 지정한 JSON 하나뿐이다.`;

function advRewritePrompt(spec: ShortsChannelSpec, facts: string, pack: Dict, fixes: string[], avoid: string[]): string {
  return [
    "# 채널",
    `${spec.flag} ${spec.name} — ${spec.sub}`,
    `대본 언어: ${spec.lang} / 길이: ${spec.target} (공백 포함 ${spec.minChars}~${spec.maxChars}자)`,
    "",
    "# 채널 규칙",
    spec.rules,
    "",
    "# 실제 영상에서 확인된 사실 메모 (유일한 근거)",
    facts,
    "",
    "# 방금 쓴 대본 (이걸 더 세게 다시 쓴다)",
    `첫 문장: ${pack.hook || ""}`,
    `대본:\n${pack.script}`,
    `썸네일: ${pack.thumbMain || ""} ${pack.thumbSub || ""}`,
    `제목: ${pack.title || ""}`,
    "",
    "# 검수에서 지적된 것 (반드시 고친다)",
    fixes.length ? fixes.map((f) => `- ${f}`).join("\n") : "- 첫 문장이 약하다. 0초에 가장 센 사실·숫자·장면으로 바꾼다.",
    avoid.length ? `\n# 이미 낸 제목(다시 쓰지 말 것)\n${avoid.map((t) => `- ${t}`).join("\n")}` : "",
    "",
    "# 출력 형식 — 아래 JSON 하나만",
    "{",
    '  "thumbMain": "썸네일 메인 문구 2~5단어",',
    '  "thumbSub": "썸네일 보조 문구 (없으면 빈 문자열)",',
    '  "title": "제목",',
    '  "titleEn": "영어 제목",',
    '  "titleJa": "일본어 제목",',
    '  "pinnedTitle": ["상단 고정 제목 1줄", "2줄"],',
    '  "hook": "0초 첫 문장",',
    '  "script": "대본 전체(문장마다 \\n)",',
    '  "subs": ["화면 자막 8~10개"],',
    '  "pinnedComment": "고정 댓글",',
    '  "description": "설명란",',
    '  "hashtags": ["#shorts"],',
    '  "facts": ["근거"],',
    '  "dopamine": {"score": 8, "reasons": ["근거"], "fixes": ["더 세게"]},',
    '  "risk": "리스크 1줄"',
    "}",
  ].filter(Boolean).join("\n");
}

async function advRewritePack(
  spec: ShortsChannelSpec,
  facts: string,
  pack: Dict,
  fixes: string[],
  avoid: string[],
  attempts: SSAttempt[],
): Promise<{ pack: Dict | null; provider: string | null; label: string | null }> {
  const user = advRewritePrompt(spec, facts, pack, fixes, avoid);
  for (const w of SS_WRITERS) {
    const got = await ssCallStructured(w, ADV_REWRITE_SYSTEM, user, 2_400, ADV_REWRITE_TIMEOUT_MS, "write", attempts);
    if (!got.json) continue;
    const merged: Dict = { ...pack, ...got.json };
    const clean = ssCleanPack(merged, spec);
    if (clean) return { pack: clean, provider: got.provider, label: got.label };
  }
  return { pack: null, provider: null, label: null };
}

/** 파일 1건을 실제로 보고 대본 세트를 만든다 — 도파민 7점 미만이면 최대 3회까지 다시 쓴다 */
async function runAnalyzeDriveVideo(
  spec: ShortsChannelSpec,
  driveFileId: string,
  topicHint: string,
  avoidTitles: string[],
): Promise<Dict> {
  const t0 = Date.now();
  const attempts: SSAttempt[] = [];
  const base: Dict = {
    action: "analyze_drive_video",
    channel: spec.key,
    channelLabel: `${spec.flag} ${spec.name}`,
    channelName: spec.name,
    channelFlag: spec.flag,
    target: spec.target,
    topic: topicHint || "업로드한 영상",
  };
  const fail = (message: string, extra: Dict = {}) => ({
    ok: false,
    ...base,
    elapsedMs: Date.now() - t0,
    attempts,
    message,
    ...extra,
  });

  /* 1) 드라이브 파일 정보 */
  const dt = await advDriveToken();
  if (!dt.token) return fail(dt.error || "드라이브 인증에 실패했습니다.");
  let meta: Dict = {};
  try {
    const r = await fetch(
      `https://www.googleapis.com/drive/v3/files/${encodeURIComponent(driveFileId)}?fields=id,name,size,mimeType,webViewLink,videoMediaMetadata&supportsAllDrives=true`,
      { headers: { Authorization: `Bearer ${dt.token}` }, signal: AbortSignal.timeout(15_000) },
    );
    meta = await r.json();
    if (!r.ok) return fail(`드라이브에서 파일을 찾지 못했습니다 (${r.status}). 목록에서 다시 골라 주세요.`);
  } catch (e) {
    return fail(`드라이브 파일 정보를 읽지 못했습니다 — ${scrubKeys((e as Error)?.message || "네트워크 오류")}`);
  }
  if (!String(meta?.mimeType || "").startsWith("video/")) {
    return fail("영상 파일이 아닙니다. mp4 영상을 골라 주세요.");
  }
  const size = Number(meta?.size || 0);
  const sizeMB = Math.round((size / 1048576) * 10) / 10;
  if (size > ADV_MAX_BYTES) {
    return fail(
      `영상이 너무 큽니다 (${sizeMB}MB). 이 기능은 한 번에 ${Math.round(ADV_MAX_BYTES / 1048576)}MB까지만 직접 볼 수 있습니다. ` +
      "화질을 낮춰(720p) 받거나, 필요한 구간만 잘라 올리면 영상 보고 대본을 쓸 수 있습니다. " +
      "그대로 진행하려면 🎬 자동 영상 만들기에서 시작 시간을 직접 넣어 주세요.",
      { error: "video_too_large", sizeMB },
    );
  }

  /* 2) 노션 지침서(채널 규칙) */
  const guides = await ssLoadGuides(false);
  const digest = guides.ok ? ssGuideDigest(guides, spec) : "";

  /* 3) Gemini 로 영상 업로드 */
  const up = await advGeminiUpload(driveFileId, size, String(meta.mimeType || "video/mp4"), String(meta?.name || "shorts_source.mp4"));
  if (!up.ok || !up.name || !up.uri || !up.key) {
    return fail(`영상을 Gemini 로 올리지 못했습니다 — ${up.error || "알 수 없는 오류"}`, { error: up.code || "upload_failed" });
  }
  const gKey = up.key;
  const file = await advWaitActive(up.name, gKey);
  if (!file) {
    await advDeleteFile(up.name, gKey);
    return fail("Gemini 가 영상을 준비하지 못했습니다(시간 초과). 잠시 뒤 다시 눌러 주세요.", { error: "not_active" });
  }
  const durationSec = Math.round(Number(file?.videoMetadata?.videoDuration ? advSeconds(file.videoMetadata.videoDuration) : 0) ||
    (Number(meta?.videoMediaMetadata?.durationMillis || 0) / 1000) || 0);
  const videoMime = String(up.mimeType || meta.mimeType || "video/mp4");

  try {
    const models = ["gemini-3.5-flash", "gemini-3.5-flash-lite"];
    let model = models[0];

    /* 4) 1단계 — 하이라이트 시각 (긴 영상만) — 503(혼잡)이 잦아 한 번 더, 그것도 안 되면 lite 로 */
    let scan: Dict | null = null;
    if (durationSec > 80) {
      const scanPrompt = advScanPrompt(durationSec);
      for (const m of [model, model, models[1]]) {
        const r = await advVision(gKey, m, up.uri, videoMime, scanPrompt, 600, ADV_SCAN_TIMEOUT_MS, { fps: 0.5 }, 0);
        if (r.ok && r.json) { scan = r.json; break; }
        attempts.push({ provider: "gemini", label: "Gemini", model: m, stage: "review", ok: false, ms: 0, error: r.error || "훑기 실패", errorCode: "scan" });
        if ([429, 500, 503].includes(r.status)) await sleepMs(1_200);
      }
    }

    /* 5) 2단계 — 그 구간만 정밀 시청 */
    const hintSec = Math.max(0, Math.min(durationSec || 0, advSeconds(scan?.highlight) ?? 0));
    let winStart = durationSec && durationSec <= 80 ? 0 : Math.max(0, hintSec - 4);
    let winEnd = durationSec ? Math.min(durationSec, winStart + 62) : 0;
    if (durationSec && winEnd - winStart < 20) {
      winStart = Math.max(0, durationSec - 62);
      winEnd = durationSec;
    }
    const vmeta: Dict = durationSec
      ? (winStart > 0 || winEnd < durationSec
        ? { startOffset: `${winStart}s`, endOffset: `${winEnd}s`, fps: 2 }
        : { fps: 2 })
      : { fps: 2 };
    const prompt = advWatchPrompt(spec, digest, { start: winStart, end: winEnd || (durationSec || 62) }, topicHint, scan, avoidTitles);
    let got = await advVision(gKey, model, up.uri, videoMime, prompt, 3_000, ADV_WATCH_TIMEOUT_MS, vmeta);
    if (!got.ok && [500, 503, 429].includes(got.status)) {
      await sleepMs(1_500);
      got = await advVision(gKey, model, up.uri, videoMime, prompt, 3_000, ADV_WATCH_TIMEOUT_MS, vmeta);
    }
    if (!got.ok && models[1]) {
      model = models[1];
      got = await advVision(gKey, model, up.uri, videoMime, prompt, 3_000, ADV_WATCH_TIMEOUT_MS, vmeta);
    }
    if (!got.ok) {
      attempts.push({ provider: "gemini", label: "Gemini", model, stage: "write", ok: false, ms: Date.now() - t0, error: got.error || "영상 분석 실패", errorCode: "vision" });
      return fail(`영상을 보고 대본을 쓰지 못했습니다 — ${got.error || "Gemini 응답 없음"}`, { error: "vision_failed", video: { fileId: driveFileId, name: meta?.name, sizeMB, durationSec } });
    }
    attempts.push({ provider: "gemini", label: "Gemini", model, stage: "write", ok: true, ms: Date.now() - t0 });

    /* 6) 실제로 본 장면을 사실 메모로 고정 — 재작성은 이 메모만 근거로 한다 */
    const raw = got.json as Dict;
    const factsBlock = [
      `화면 장면: ${arr(raw?.scenes).map((s) => `${String((s as Dict)?.t || "")} ${String((s as Dict)?.what || "")}`).join(" / ").slice(0, 1_400)}`,
      `들린 소리: ${ssText(raw?.spoken, 800)}`,
      `화면 자막: ${ssText(raw?.onScreenText, 400)}`,
      `하이라이트: ${ssText(raw?.recommendedStartTime || scan?.highlight, 12)} (${ssText(raw?.highlightReason, 160)})`,
    ].join("\n");

    let pack = ssCleanPack(raw, spec);
    if (!pack) {
      return fail("영상은 봤지만 대본 형식이 비어 돌아왔습니다. 한 번 더 눌러 주세요.", { error: "empty_pack" });
    }
    const startGuess = advSeconds(raw?.recommendedStartTime) ?? advSeconds(scan?.highlight) ?? winStart;

    /* 7) 도파민 검수 + 자동 재작성 (최대 3회) */
    let tries = 0;
    let best = pack;
    let bestScore = -1;
    let lastReview: Dict | null = null;
    let lastReviewer: { provider: string; label: string; model: string } | null = null;
    let writerLabel: string | null = "Gemini";
    while (tries < ADV_MAX_TRIES) {
      tries++;
      const { review, reviewer } = await ssDopaReview(spec, pack, "gemini", attempts);
      const score = review ? review.score : Number(pack?.dopamine?.score || 0);
      if (review) { lastReview = review; lastReviewer = reviewer; }
      if (score > bestScore) { bestScore = score; best = pack; }
      if (score >= 7) break;
      if (tries >= ADV_MAX_TRIES) break;
      /* 엣지함수 전체 시간 상한 보호 — 이미 오래 걸렸으면 재작성은 건너뛰고 지금 대본을 준다 */
      if (Date.now() - t0 > 110_000) break;
      const fixes = review ? review.fixes : arr(pack?.dopamine?.fixes);
      const rw = await advRewritePack(spec, factsBlock, pack, fixes, avoidTitles, attempts);
      if (!rw.pack) break;
      pack = rw.pack;
      writerLabel = rw.label || writerLabel;
    }
    pack = best;

    const charCount = [...String(pack.script || "")].length;
    const charsPerSec = 5.4;
    const estSeconds = Math.round((charCount / charsPerSec) * 10) / 10;
    const lengthOk = charCount >= spec.minChars && charCount <= spec.maxChars;
    const finalScore = Math.max(0, Math.min(10, lastReview ? lastReview.score : Number(pack?.dopamine?.score || 0)));
    const pass = finalScore >= 7;
    const recommended = advClock(Math.max(0, Math.min(durationSec || startGuess, startGuess)));
    const kw = (pack.clipKeywords as Dict) || {};

    return {
      ok: true,
      ...base,
      videoSeen: true,
      sourceNote: `업로드한 영상(화면+소리)을 직접 보고 썼습니다. 본 구간 ${advClock(winStart)}~${advClock(winEnd || durationSec)}`,
      video: {
        fileId: driveFileId,
        name: String(meta?.name || ""),
        link: String(meta?.webViewLink || `https://drive.google.com/file/d/${driveFileId}/view`),
        sizeMB,
        durationSec,
        durationText: advClock(durationSec),
        model,
        scan: scan ? { highlight: ssText(scan.highlight, 12), summary: ssText(scan.summary, 200), reason: ssText(scan.reason, 200) } : null,
        windowStart: advClock(winStart),
        windowEnd: advClock(winEnd || durationSec),
        scenes: arr(raw?.scenes).slice(0, 12).map((s) => ({ t: ssText((s as Dict)?.t, 12), what: ssText((s as Dict)?.what, 200) })),
        spoken: ssText(raw?.spoken, 800),
        onScreenText: ssText(raw?.onScreenText, 400),
      },
      recommendedStartTime: recommended,
      package: pack,
      script: {
        text: pack.script,
        charCount,
        estSeconds,
        lengthOk,
        range: `${spec.minChars}~${spec.maxChars}자`,
        note: spec.lengthNote,
      },
      dopamine: {
        score: finalScore,
        verdict: pass ? "PASS" : "FAIL",
        needsRewrite: !pass,
        reasons: lastReview ? lastReview.reasons : arr(pack?.dopamine?.reasons),
        fixes: lastReview ? lastReview.fixes : arr(pack?.dopamine?.fixes),
        reviewer: lastReviewer ? { provider: lastReviewer.provider, label: lastReviewer.label, model: lastReviewer.model } : null,
        selfScore: Number(pack?.dopamine?.score || 0),
        firstThreeSeconds: lastReview ? lastReview.firstThreeSeconds : "",
        tries,
        maxTries: ADV_MAX_TRIES,
        autoRetried: tries > 1,
      },
      review: lastReview,
      provider: "gemini",
      providerLabel: writerLabel || "Gemini",
      model,
      selectedClip: {
        videoId: driveFileId,
        url: String(meta?.webViewLink || `https://drive.google.com/file/d/${driveFileId}/view`),
        watchUrl: String(meta?.webViewLink || `https://drive.google.com/file/d/${driveFileId}/view`),
        title: String(meta?.name || ""),
        channelTitle: "📤 드라이브에서 올린 영상",
        durationText: advClock(durationSec),
        thumbnailHq: "",
        captions: { ok: true, lang: "영상 직접 시청", chars: 0, error: null },
      },
      notion: { ok: guides.ok, cached: guides.cached, fetchedAt: guides.fetchedAt, pages: guides.pages, digestChars: digest.length, error: guides.error },
      clips: {
        keywords: kw,
        primary: kw.primary || kw.ko || topicHint || "",
        searchLang: "ko",
        searchLinks: [],
        videos: [],
        driveFolder: "https://drive.google.com/drive/folders/1hrK0h2ZKoFS2iBwsjnesNY4oP519mI08",
        source: "Google Drive 업로드 영상",
        converter: SS_CNVMP3,
      },
      elapsedMs: Date.now() - t0,
      attempts,
    };
  } finally {
    await advDeleteFile(up.name, gKey);
  }
}

/* ────────────────────────────── 🚀 유튜브 예약 업로드 + 노션 기록 ──────────────────────────────
   쇼츠 제작실에서 만든 완성본(GitHub Release MP4 · 드라이브 영상)을
   ① youtube-team-api 로 예약 업로드(비공개 + publishAt) ② 고정 댓글 등록 ③ 노션 업로드 캘린더 표에 행 추가.
   · OAuth 토큰·노션 키는 이 함수의 Secrets 에만 있고 브라우저로 내려가지 않는다.
   · 필요한 Secrets: YT_TEAM_INVITE_TOKEN(회의실 초대 토큰) · NOTION_API_KEY · GH_WORKFLOW_PAT
   · 실제 업로드는 사용자가 화면에서 확인 버튼을 누를 때만 실행된다(dryRun 은 업로드 세션까지만). */
const YT_TEAM_API_URL = (Deno.env.get("YT_TEAM_API_URL") || "https://fbmgkbspiswuekvlhpth.supabase.co/functions/v1/youtube-team-api").replace(/\/+$/, "");
const NOTION_CALENDAR_PAGE_ID = (Deno.env.get("NOTION_UPLOAD_CALENDAR_PAGE") || "42384f0c-8f19-8137-abf1-ea561e37ebcf").trim();
// 🎬 쇼츠 에피소드 DB — 2026-12-04부터 업로드 예약·공개의 단일 기준.
// 2026-12-06: 업로드가 표에만 기록되고 DB에는 안 쌓여 웹앱 캘린더에서 빠지던 문제를 고치기 위해
// 업로드 성공 직후 이 DB에 행을 자동 생성한다(채널·편 번호 자동 채번·제목·URL·상태·공개 일시).
const EPISODE_DB_ID = (Deno.env.get("NOTION_EPISODE_DB") || "42a84f0c-8f19-8105-bc25-ef6514c0c910").trim();
const YT_MAX_UPLOAD_BYTES = 200 * 1024 * 1024;

async function ytTeamCall(action: string, payload: Dict, timeoutMs = 60_000): Promise<Probe> {
  const token = (Deno.env.get("YT_TEAM_INVITE_TOKEN") || "").trim();
  if (!token) {
    throw new Error(
      "YT_TEAM_INVITE_TOKEN 시크릿이 없어 유튜브 자동 업로드를 할 수 없습니다. " +
      "(Supabase → Edge Functions → run-ai-meeting → Secrets 에 회의실 초대 토큰을 넣어 주세요)",
    );
  }
  return await postJson(
    YT_TEAM_API_URL,
    { "Content-Type": "application/json", "x-invite-token": token },
    { action, ...payload },
    timeoutMs,
  );
}

async function notionCall(path: string, init: Dict = {}): Promise<{ ok: boolean; status: number; body: Dict }> {
  const key = (Deno.env.get("NOTION_API_KEY") || "").trim();
  if (!key) throw new Error("NOTION_API_KEY 시크릿이 없어 노션에 기록할 수 없습니다.");
  const res = await fetch(`https://api.notion.com/v1${path}`, {
    method: init.method || "GET",
    headers: {
      Authorization: `Bearer ${key}`,
      "Notion-Version": "2022-06-28",
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    ...(init.body ? { body: JSON.stringify(init.body) } : {}),
    signal: AbortSignal.timeout(20_000),
  });
  const text = await res.text();
  let body: Dict = {};
  try {
    body = text ? JSON.parse(text) : {};
  } catch {
    body = { raw: text.slice(0, 300) };
  }
  return { ok: res.ok, status: res.status, body };
}

function rtCell(content: string, url?: string): Dict[] {
  const text: Dict = { content: String(content || "").slice(0, 1_900) };
  if (url) text.link = { url };
  return [{ type: "text", text }];
}

function cellText(cell: Dict[]): string {
  return arr(cell).map((r: Dict) => String(r?.plain_text || "")).join("").trim();
}

/** 노션 '업로드 캘린더' 페이지에서 시각·채널 머리글을 가진 표를 찾는다(읽기만). */
async function notionFindCalendarTable(): Promise<Dict | null> {
  const top = await notionCall(`/blocks/${NOTION_CALENDAR_PAGE_ID}/children?page_size=100`);
  if (!top.ok) {
    throw new Error(`노션 캘린더 페이지를 읽지 못했습니다 (${top.status}) ${String(top.body?.message || "").slice(0, 160)}`.trim());
  }
  const tables = arr(top.body.results).filter((b: Dict) => b?.type === "table");
  for (const t of tables) {
    const rows = await notionCall(`/blocks/${t.id}/children?page_size=5`);
    if (!rows.ok) continue;
    const first = arr(rows.body?.results)[0];
    const header = arr(first?.table_row?.cells).map((c: Dict[]) => cellText(c));
    const hasTime = header.some((h: string) => /시각|시간/.test(h));
    const hasChannel = header.some((h: string) => /채널/.test(h));
    if (hasTime && hasChannel) {
      return {
        tableId: String(t.id),
        width: Number(t?.table?.table_width || header.length || 0),
        header,
        rowCount: arr(rows.body?.results).length,
      };
    }
  }
  return null;
}

function kstParts(iso: string): Dict | null {
  let s = String(iso || "").trim();
  if (!s) return null;
  // 시간대가 없으면 한국 시간(KST)으로 본다 — youtube-team-api 의 publishAt 해석 규칙과 같다.
  if (!/(Z|[+-]\d{2}:?\d{2})$/i.test(s)) s += "+09:00";
  const t = new Date(s);
  if (!t.getTime() || Number.isNaN(t.getTime())) return null;
  const d = new Date(t.getTime() + 9 * 3600 * 1000);
  const pad = (n: number) => (n < 10 ? "0" : "") + n;
  const dow = ["일", "월", "화", "수", "목", "금", "토"][d.getUTCDay()];
  return {
    year: d.getUTCFullYear(),
    month: d.getUTCMonth() + 1,
    day: d.getUTCDate(),
    hour: d.getUTCHours(),
    minute: d.getUTCMinutes(),
    dow,
    dateText: `${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} (${dow})`,
    timeText: `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`,
    fullText: `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} (KST)`,
  };
}

function ssChannelKorean(teamChannel: string): string {
  // 채널 이름은 _shared/channels.ts 한 곳에서만 가져온다(2026-12-06 단일 소스화).
  return channelByTeamKey(teamChannel)?.notionName || "숏까뜨";
}

/* ── 🎬 쇼츠 에피소드 DB 자동 기록 (2026-12-06) ────────────────────────────
   업로드가 성공한 직후 DB에 행 1개를 만든다. 편 번호는 그 채널의 기존 최대 번호 + 1.
   · 표(06 페이지)는 사람이 읽는 기록, DB는 웹앱 캘린더가 읽는 기준이다.
   · 실패해도 업로드는 성공한 것이므로 응답에 error 만 담고 넘어간다(fail-soft). */
function episodeStatusName(text: string): string {
  const s = String(text || "");
  if (s.includes("⛔")) return "⛔ 미제작";
  if (s.includes("⚠")) return "⚠️ 보완 필요";
  if (s.includes("⏳")) return "⏳ 예약";
  if (s.includes("🔒")) return "🔒 비공개";
  return "✅ 공개 완료";
}

/** 그 채널의 DB 행에서 편 번호 문자열들을 모은다(최대 100행). */
async function episodeNumbersOf(ch: ChannelDef): Promise<string[]> {
  const res = await notionCall(`/databases/${EPISODE_DB_ID}/query`, {
    method: "POST",
    body: {
      page_size: 100,
      filter: { property: "채널", select: { equals: ch.notionName } },
    },
  });
  if (!res.ok) throw new Error(`쇼츠 에피소드 DB 조회 실패 (${res.status}) ${String(res.body?.message || "").slice(0, 160)}`.trim());
  return arr(res.body?.results)
    .map((r: Dict) => arr(r?.properties?.["편"]?.rich_text).map((x: Dict) => String(x?.plain_text || "")).join(""))
    .filter(Boolean);
}

/** DB에 업로드 1행 생성 — 성공하면 만들어진 행 정보를 돌려준다. */
async function notionCreateEpisodeRow(info: Dict): Promise<Dict> {
  const props: Dict = {
    "제목": { title: [{ type: "text", text: { content: String(info.title || "").slice(0, 1_900) } }] },
    "채널": { select: { name: String(info.channelName || "") } },
    "편": { rich_text: [{ type: "text", text: { content: String(info.episode || "") } }] },
    "상태": { select: { name: episodeStatusName(info.statusText) } },
  };
  if (info.videoUrl) props["URL"] = { url: String(info.videoUrl) };
  if (info.publishIso) props["공개 일시"] = { date: { start: String(info.publishIso) } };
  if (info.owner) props["담당"] = { select: { name: String(info.owner) } };
  if (info.note) props["소재"] = { rich_text: [{ type: "text", text: { content: String(info.note).slice(0, 1_900) } }] };
  const res = await notionCall("/pages", {
    method: "POST",
    body: { parent: { database_id: EPISODE_DB_ID }, properties: props },
  });
  if (!res.ok) {
    return { ok: false, error: `쇼츠 에피소드 DB 행 생성 실패 (${res.status}) ${String(res.body?.message || "").slice(0, 200)}`.trim() };
  }
  return { ok: true, pageId: String(res.body?.id || ""), url: String(res.body?.url || ""), episode: info.episode, status: props["상태"].select.name };
}

/** 업로드 결과를 DB에 남긴다 — 편 번호 자동 채번 포함. */
async function recordEpisodeRow(args: {
  teamChannel: string;
  episode?: string;
  title: string;
  videoUrl: string;
  publishIso: string;
  statusText: string;
  note?: string;
}): Promise<Dict> {
  const ch = channelByTeamKey(args.teamChannel);
  if (!ch) return { ok: false, error: `채널을 알 수 없어 DB에 기록하지 못했습니다: ${args.teamChannel}` };
  try {
    let episode = String(args.episode || "").trim();
    let numbered = false;
    if (!episode) {
      const existing = await episodeNumbersOf(ch);
      episode = nextEpisodeText(ch, existing);
      numbered = true;
    }
    const row = await notionCreateEpisodeRow({
      channelName: ch.notionName,
      episode,
      title: args.title,
      videoUrl: args.videoUrl,
      publishIso: args.publishIso,
      statusText: args.statusText,
      note: args.note,
    });
    return { ...row, autoNumbered: numbered };
  } catch (e) {
    return { ok: false, error: scrubKeys((e as Error)?.message || "DB 기록 실패") };
  }
}

/** 노션 표에 예약/공개 기록 1행을 추가한다. */
async function notionRecordUpload(info: Dict, table: Dict, dryRun: boolean): Promise<Dict> {
  const header: string[] = arr(table?.header).map((h: unknown) => String(h || ""));
  const cells: Dict[][] = header.map((h) => {
    if (/날짜/.test(h)) return rtCell(String(info.dateText || ""));
    if (/시각|시간/.test(h)) return rtCell(String(info.timeText || ""));
    if (/채널/.test(h)) return rtCell(String(info.channelText || ""));
    if (/제목|내용/.test(h)) return rtCell(String(info.title || ""), info.videoUrl || undefined);
    const wantsStatus = /상태|결과/.test(h);
    const wantsNote = /비고|메모/.test(h);
    // '상태 · 비고' 처럼 한 칸으로 묶인 표가 많다 — 둘 다면 함께 넣는다
    if (wantsStatus && wantsNote) return rtCell([info.statusText, info.noteText].filter(Boolean).join(" · "));
    if (wantsStatus) return rtCell(String(info.statusText || ""));
    if (wantsNote) return rtCell(String(info.noteText || ""));
    return rtCell("");
  });
  if (dryRun) {
    return { recorded: false, dryRun: true, tableId: table.tableId, header, sample: cells.map((c) => cellText(c)) };
  }
  const res = await notionCall(`/blocks/${table.tableId}/children`, {
    method: "PATCH",
    body: { children: [{ type: "table_row", table_row: { cells } }] },
  });
  if (!res.ok) {
    return { recorded: false, tableId: table.tableId, error: `노션 행 추가 실패 (${res.status}) ${String(res.body?.message || "").slice(0, 200)}`.trim() };
  }
  return { recorded: true, tableId: table.tableId, blockId: String(res.body?.results?.[0]?.id || res.body?.id || ""), cells: cells.map((c) => cellText(c)) };
}

/** 노션 업로드 캘린더 표에서 특정 runId로 이미 업로드된 기록이 있는지 검사한다.
 *  비고란에 `runId:<n>` 표식으로 기록해 둔 행을 찾는다. 행은 뒤에 추가되므로(최신 행이 맨 끝)
 *  끝까지 훑되 최대 5페이지(500행)까지만 본다. 어떤 경우든 실패하면 { duplicate: false }를
 *  반환한다(fail-open: 확인이 안 되면 업로드를 막지 않는다). */
async function notionCheckDuplicateRun(tableId: string, runId: number): Promise<{ duplicate: boolean; videoId?: string; videoUrl?: string }> {
  // runId 뒤에는 숫자가 아닌 문자가 와야 한다 — runId:123이 runId:1234와 겹치지 않게
  const markerRe = new RegExp(`runId:${runId}(?![0-9])`);
  try {
    let cursor: string | undefined = undefined;
    for (let page = 0; page < 5; page++) {
      const path = `/blocks/${tableId}/children?page_size=100` + (cursor ? `&start_cursor=${cursor}` : "");
      const rowsRes = await notionCall(path);
      if (!rowsRes.ok) return { duplicate: false };
      const rows = arr(rowsRes.body?.results);
      for (const r of rows) {
        if (r?.type !== "table_row") continue;
        const cells = arr(r.table_row?.cells);
        const rowText = cells.map((c: Dict[]) => cellText(c)).join(" ");
        if (!markerRe.test(rowText)) continue;
        for (const cell of cells) {
          for (const rt of arr(cell)) {
            const linkUrl = String(rt?.text?.link?.url || "");
            if (linkUrl.includes("youtube.com/shorts/")) {
              const parts = linkUrl.split("/").filter(Boolean);
              return { duplicate: true, videoId: parts[parts.length - 1], videoUrl: linkUrl };
            }
          }
        }
        return { duplicate: true };
      }
      const b = rowsRes.body || {};
      if (!b.has_more || !b.next_cursor) break;
      cursor = String(b.next_cursor);
    }
  } catch {
    // fail-open
  }
  return { duplicate: false };
}

/** 완성본 MP4 위치 확인 — runId(Release 자산) 또는 mp4Url */
async function resolveShortsSource(body: Dict): Promise<{ url: string; label: string }> {
  const ghPat = (Deno.env.get("GH_WORKFLOW_PAT") || "").trim();
  const runId = Number(body.runId || 0);
  let url = String(body.mp4Url || "").trim();
  let label = url ? "직접 주소" : "";
  if (runId) {
    if (!ghPat) throw new Error("GH_WORKFLOW_PAT 시크릿이 없어 GitHub Release 완성본을 찾을 수 없습니다.");
    const rel = await fetch(`https://api.github.com/repos/tae2-sudo/pickle-meeting-room/releases/tags/render-${runId}`, {
      headers: { Authorization: `token ${ghPat}`, Accept: "application/vnd.github+json", "User-Agent": "pickle-meeting-room" },
      signal: AbortSignal.timeout(20_000),
    });
    const rj = await rel.json().catch(() => ({}));
    const asset = arr(rj?.assets).find((a: Dict) => String(a?.name || "") === "shorts_final.mp4");
    if (!asset) {
      throw new Error(`실행 #${runId} 의 완성 영상(shorts_final.mp4)을 Release 에서 찾지 못했습니다. 렌더가 성공했는지 먼저 확인해 주세요.`);
    }
    url = String(asset.browser_download_url || "");
    label = `GitHub Release #${runId}`;
  }
  if (!url) throw new Error("완성 영상 주소가 없습니다. 먼저 '🎬 자동 영상 만들기'로 렌더를 끝내 주세요.");
  return { url, label };
}

async function publishShortsYouTube(body: Dict): Promise<Dict> {
  const channelRaw = String(body.channel || "kr").trim().toLowerCase();
  // 업로드 대상 채널 — _shared/channels.ts 의 코드 키(kr·jp·sk·rs·gt)와
  // youtube-team-api 키(shortkkatte·rescenews)를 모두 받는다.
  const publishChannel = channelByTeamKey(channelRaw);
  const teamChannel = publishChannel && publishChannel.key !== "rs" ? publishChannel.teamKey : "";
  const dryRun = body.dryRun === true || body.dryRun === "true";
  const title = String(body.title || "").trim().slice(0, 100);
  const description = String(body.description || "").slice(0, 4_900);
  const tags = arr(body.tags).map((t: unknown) => String(t || "").trim()).filter(Boolean).slice(0, 30);
  const pinnedComment = String(body.pinnedComment || "").trim().slice(0, 9_000);
  const publishAtInput = String(body.publishAt || "").trim();
  const privacyRaw = String(body.privacyStatus || "").trim();
  const modeRaw = String(body.publishMode || "").trim().toLowerCase();
  // publishMode='now' → 지금 바로 공개(privacyStatus: public · publishAt 없음).
  // 예약(publishAt 포함)과 동시에 올 수 없으므로 예약 시각은 무시한다.
  const publishNow = modeRaw === "now" || modeRaw === "now_public" || body.publishNow === true || body.publishNow === "true" || (privacyRaw === "public" && !publishAtInput);
  const publishAtRaw = publishNow ? "" : publishAtInput;
  const statusText = publishNow ? "✅ 공개(즉시)" : publishAtRaw ? "⏳ 예약" : "🔒 비공개";

  if (!teamChannel) {
    return {
      ok: false,
      error: "channel_not_supported",
      message: `${channelRaw} 채널은 자동 업로드 대상이 아닙니다(자동 업로드: ${CHANNELS.filter((c) => c.key !== "rs").map((c) => c.label).join("·")}). 리센뉴스는 유튜브 스튜디오에서 직접 올려 주세요.`,
    };
  }
  if (!title) {
    return { ok: false, error: "title_required", message: "제목을 입력해 주세요(100자 이내)." };
  }

  const src = await resolveShortsSource(body);

  // 완성본 내려받기(최대 200MB) — 업로드는 메모리에서 한 번에 PUT 한다.
  let bytes: Uint8Array | null = null;
  let size = 0;
  if (dryRun) {
    const head = await fetch(src.url, { method: "HEAD", signal: AbortSignal.timeout(20_000) }).catch(() => null);
    size = Number(head?.headers.get("content-length") || 0);
  } else {
    const dl = await fetch(src.url, { signal: AbortSignal.timeout(120_000) });
    if (!dl.ok) throw new Error(`완성 영상을 내려받지 못했습니다 (${dl.status}) — ${src.label}`);
    const len = Number(dl.headers.get("content-length") || 0);
    if (len > YT_MAX_UPLOAD_BYTES) throw new Error(`완성 영상이 너무 큽니다(${Math.round(len / 1048576)}MB). 200MB 이하로 줄여 주세요.`);
    bytes = new Uint8Array(await dl.arrayBuffer());
    size = bytes.byteLength;
    if (size > YT_MAX_UPLOAD_BYTES) throw new Error(`완성 영상이 너무 큽니다(${Math.round(size / 1048576)}MB).`);
  }

  // 예약(publishAt) 이 있으면 비공개 + 공개 시각, publishMode='now' 면 바로 공개(public), 둘 다 아니면 비공개 업로드.
  const privacyStatus = publishNow
    ? "public"
    : (publishAtRaw ? "private" : (["public", "unlisted", "private"].includes(privacyRaw) ? privacyRaw : "private"));

  // 노션 표 탐색(기록 대상 확인) — 실제 기록은 업로드 뒤에 한다.
  // init-upload보다 먼저 찾아두는 이유: 같은 runId의 중복 업로드면 세션을 열기 전에 막기 위해서.
  let table: Dict | null = null;
  let notionFindError = "";
  try {
    table = await notionFindCalendarTable();
    if (!table) notionFindError = "노션 업로드 캘린더에서 시각·채널 열이 있는 표를 찾지 못했습니다.";
  } catch (e) {
    notionFindError = scrubKeys((e as Error)?.message || "노션 조회 실패");
  }

  // ── 중복 업로드 방지(멱등성): 같은 runId로 이미 올렸으면 새로 올리지 않고 기존 videoId 반환 ──
  // 노션 비고란에 기록해 둔 `runId:<n>` 표식을 찾는다. 확인이 실패하면 그대로 진행(fail-open).
  const runIdNum = Number(body.runId || 0);
  if (!dryRun && runIdNum > 0 && table) {
    try {
      const dup = await notionCheckDuplicateRun(table.tableId, runIdNum);
      if (dup.duplicate && dup.videoId) {
        const dedupWhen = publishAtRaw ? kstParts(publishAtRaw) : null;
        return {
          ok: true,
          dedup: true,
          action: "youtube_publish",
          channel: teamChannel,
          videoId: dup.videoId,
          videoUrl: dup.videoUrl || `https://youtube.com/shorts/${dup.videoId}`,
          privacyStatus,
          publishMode: publishNow ? "now" : "scheduled",
          scheduled: !!publishAtRaw,
          publishAt: publishAtRaw || null,
          publishAtKst: dedupWhen?.fullText || null,
          title,
          comment: { ok: false, skipped: true, dedup: true },
          notion: { recorded: false, dedup: true, error: "이미 기록된 runId — 새 행을 추가하지 않음" },
          source: { label: "dedup — 기존 업로드 반환", bytes: 0 },
          note: "이미 업로드된 runId입니다. 기존 videoId를 반환합니다.",
        };
      }
    } catch {
      // fail-open: 중복 확인 중 예외가 나면 무시하고 업로드 진행
    }
  }

  const init = await ytTeamCall("init-upload", {
    channel: teamChannel,
    title,
    description,
    tags,
    privacyStatus,
    ...(publishAtRaw ? { publishAt: publishAtRaw } : {}),
    size: size || undefined,
    mimeType: "video/mp4",
    madeForKids: false,
    categoryId: "24",
    defaultLanguage: "ko",
  });
  if (!init.ok || !init.json?.uploadUrl) {
    const msg = String(init.json?.message || init.text || "").slice(0, 400);
    return {
      ok: false,
      error: "upload_session_failed",
      message: `유튜브 업로드 세션을 열지 못했습니다 (${init.status}) — ${msg || "원인 미상"}`,
      hint: /quota|quotaExceeded/i.test(msg)
        ? "YouTube API 일일 쿼터가 소진되었습니다. 내일 0시(태평양시) 이후 다시 시도해 주세요."
        : /invalid_grant|unauthorized|401|403/.test(msg)
        ? "채널 OAuth 권한이 만료되었을 수 있습니다. youtube-team-api 의 리프레시 토큰을 다시 발급해 주세요."
        : undefined,
      channel: teamChannel,
    };
  }
  const uploadUrl = String(init.json.uploadUrl);
  const expiresInHours = Number(init.json.expiresInHours || 168);

  if (dryRun) {
    const when = kstParts(publishAtRaw || new Date().toISOString());
    const episode = String(body.episode || "").trim();
    const channelLabel = ssChannelKorean(teamChannel);
    return {
      ok: true,
      action: "youtube_publish",
      dryRun: true,
      channel: teamChannel,
      source: { label: src.label, bytes: size, urlHost: (() => { try { return new URL(src.url).host; } catch { return ""; } })() },
      uploadSession: { issued: true, expiresInHours },
      request: { title, privacyStatus, publishAt: publishAtRaw || null, publishMode: publishNow ? "now" : "scheduled", tags, descriptionChars: description.length },
      notion: table
        ? { found: true, tableId: table.tableId, header: table.header, sampleRow: {
            dateText: when?.dateText || "",
            timeText: when?.timeText || "",
            channelText: episode ? `${channelLabel} · ${episode}` : channelLabel,
            title,
            statusText,
          } }
        : { found: false, error: notionFindError },
      episodeDb: { id: EPISODE_DB_ID, willAutoNumber: !String(body.episode || "").trim() },
      episodePlan: await (async () => {
        try {
          const ch = channelByTeamKey(teamChannel);
          if (!ch) return null;
          const existing = await episodeNumbersOf(ch);
          return { channel: ch.key, nextEpisode: nextEpisodeText(ch, existing), existingCount: existing.length };
        } catch (e) {
          return { error: scrubKeys((e as Error)?.message || "") };
        }
      })(),
      note: "dryRun — 업로드 세션까지만 확인했습니다. 실제 영상은 올라가지 않았습니다.",
    };
  }

  // 실제 업로드(PUT) — 이 시점부터 채널에 영상이 생긴다.
  const put = await fetch(uploadUrl, {
    method: "PUT",
    headers: { "Content-Type": "video/mp4", "Content-Length": String(size) },
    body: bytes as unknown as BodyInit,
    signal: AbortSignal.timeout(180_000),
  });
  const putText = await put.text();
  let pj: Dict = {};
  try {
    pj = putText ? JSON.parse(putText) : {};
  } catch {
    pj = { raw: putText.slice(0, 300) };
  }
  const videoId = String(pj?.id || "");
  if (!put.ok || !videoId) {
    return {
      ok: false,
      error: "upload_failed",
      message: `유튜브 업로드 실패 (${put.status}) — ${String(pj?.error?.message || pj?.raw || "").slice(0, 300)}`,
      channel: teamChannel,
    };
  }
  const videoUrl = `https://youtube.com/shorts/${videoId}`;

  // 고정 댓글
  let comment: Dict = { ok: false, skipped: !pinnedComment };
  if (pinnedComment) {
    try {
      const c = await ytTeamCall("comment", { channel: teamChannel, videoId, text: pinnedComment });
      comment = { ok: c.ok, commentId: c.json?.commentId || null, error: c.ok ? null : String(c.json?.message || "").slice(0, 200) };
    } catch (e) {
      comment = { ok: false, error: scrubKeys((e as Error)?.message || "댓글 실패") };
    }
  }

  // 노션 기록 (1) 🎬 쇼츠 에피소드 DB — 웹앱 캘린더가 읽는 단일 기준. 업로드 직후 자동 생성.
  const when = kstParts(publishAtRaw || new Date().toISOString());
  const publishIso = (() => {
    const raw = String(publishAtRaw || "").trim();
    if (raw) return /(Z|[+-]\d{2}:?\d{2})$/i.test(raw) ? raw : `${raw.replace(" ", "T")}+09:00`;
    return new Date().toISOString();
  })();
  const episodeAfter = await recordEpisodeRow({
    teamChannel,
    episode: String(body.episode || "").trim(),
    title,
    videoUrl,
    publishIso,
    statusText,
    note: `업로드 자동 기록${runIdNum > 0 ? ` · runId:${runIdNum}` : ""} · ${videoId}${body.topic ? " · " + String(body.topic).slice(0, 60) : ""}`,
  });

  // 노션 기록 (2) 06 업로드 캘린더 표 — 사람이 읽는 기록(실패해도 DB 기록은 남는다)
  let notion: Dict = { recorded: false };
  if (table) {
    const channelLabel = ssChannelKorean(teamChannel);
    const episode = String(body.episode || "").trim();
    try {
      notion = await notionRecordUpload({
        dateText: when?.dateText || "",
        timeText: when?.timeText || "",
        channelText: episode ? `${channelLabel} · ${episode}` : channelLabel,
        title,
        videoUrl,
        statusText,
        noteText: `${runIdNum > 0 ? `runId:${runIdNum} · ` : ""}${videoId}${body.topic ? " · " + String(body.topic).slice(0, 40) : ""}`,
      }, table, false);
    } catch (e) {
      notion = { recorded: false, error: scrubKeys((e as Error)?.message || "노션 기록 실패") };
    }
  } else {
    notion = { recorded: false, error: notionFindError || "노션 표를 찾지 못했습니다." };
  }

  return {
    ok: true,
    action: "youtube_publish",
    channel: teamChannel,
    videoId,
    videoUrl,
    privacyStatus,
    publishMode: publishNow ? "now" : "scheduled",
    scheduled: !!publishAtRaw,
    publishAt: publishAtRaw || null,
    publishAtKst: when?.fullText || null,
    title,
    comment,
    notion,
    episode: episodeAfter,
    source: { label: src.label, bytes: size },
  };
}

// ────────────────────────────── 요청 처리 ──────────────────────────────
function rosterPayload() {
  return LEADERS.map((l) => ({
    id: l.id,
    name: l.name,
    emoji: l.emoji,
    role: l.role,
    provider: l.provider,
    model: l.model,
    head: !!l.head,
    secretSet: Boolean((Deno.env.get(l.secret) || "").trim()),
    secret: l.secret,
  }));
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") {
    const blocked = originRejected(req);
    if (blocked) return blocked;
    return new Response("ok", { status: 200, headers: corsHeaders(req) });
  }

  const denied = rejectUnauthorized(req);
  if (denied) return denied;

  // GET: 배포·설정 확인용(외부 API 를 부르지 않으므로 한도를 쓰지 않는다)
  if (req.method === "GET") {
    return jsonResponse(req, {
      ok: true,
      function: "run-ai-meeting",
      modes: MODES,
      leaders: rosterPayload(),
      modelTimeoutMs: MODEL_TIMEOUT_MS,
      litellm: {
        enabled: LITELLM_ENABLED,
        urlSet: Boolean(LITELLM_PROXY_URL),
        keySet: Boolean(LITELLM_MASTER_KEY),
        modelOverride: LITELLM_MODEL_OVERRIDE || null,
        timeoutMs: LITELLM_TIMEOUT_MS,
        note: "LITELLM_PROXY_URL + LITELLM_MASTER_KEY 가 둘 다 있으면 회의실·채널 분석을 1순위로 태블릿 LiteLLM 에 보내고, 실패하면 기존 제공자 직접 호출로 자동 폴백합니다.",
      },
      analytics: {
        action: "analyze_youtube",
        timeoutMs: ANALYZE_TIMEOUT_MS,
        chain: ANALYSTS.map((a) => ({ provider: a.provider, label: a.label, model: a.model, secret: a.secret, set: Boolean((Deno.env.get(a.secret) || "").trim()) })),
        note: "POST { action: 'analyze_youtube', scope, data } 로 대시보드 수치 기반 채널 분석 1건을 실행합니다(실패 시 다음 무료 모델로 자동 폴백).",
      },
      commentReplyDraft: {
        action: "comment_reply_draft",
        timeoutMs: REPLY_DRAFT_TIMEOUT_MS,
        note: "POST { action: 'comment_reply_draft', channel, comment: { author, text, videoTitle } } → 댓글에 달 짧은 답글 초안(한국어/일본어 자동).",
      },
      shortsStudio: {
        action: "shorts_studio",
        channels: SHORTS_CHANNELS.map((c) => ({ key: c.key, flag: c.flag, name: c.name, sub: c.sub, target: c.target, minChars: c.minChars, maxChars: c.maxChars })),
        notion: {
          guides: SS_GUIDE_PAGES,
          keySet: Boolean((Deno.env.get("NOTION_API_KEY") || "").trim()),
          cacheTtlMs: SS_GUIDE_TTL_MS,
        },
        clips: {
          youtubeTokenSet: Boolean((Deno.env.get("YT_REFRESH_TOKEN_KR") || "").trim() && (Deno.env.get("YT_CLIENT_ID") || "").trim()),
          cacheTtlMs: SS_CLIP_TTL_MS,
          converter: SS_CNVMP3,
        },
        writers: SS_WRITERS.map((w) => ({ provider: w.provider, label: w.label, model: w.model })),
        reviewer: SS_REVIEWERS.map((w) => ({ provider: w.provider, label: w.label })),
        publishedPage: SS_PUBLISHED_PAGE,
        maxClips: SS_MAX_CLIPS,
        note: "POST { action: 'clip_search', channel, topic, notes } → 실제 클립 후보(유튜브 최적 1개 + 인스타·틱톡·X·페북·레딧·네이버 원본 · 워터마크/방송사/스톡/2차 재업로드 제외 · 카드마다 platform·downloader) · { action: 'topic_ideas', channel, avoid } → 실제 영상(platform·url)에 연결된 추천 주제 5개(유튜브+전 플랫폼 섞어서) · { action: 'shorts_studio', channel, topic, notes, selectedVideoId, avoidTitles } → 선택 영상 내용 기반 한 편 세트 · { action: 'shorts_titles', channel, topic, script, hook, avoidTitles, current } → 대본은 그대로 두고 제목·썸네일만 새 각도로 + 새 제목 기준 도파민 재채점(dopamine) · { action: 'youtube_publish', channel, runId|mp4Url, title, publishMode: 'scheduled'|'now', publishAt } → 예약(비공개+publishAt) 또는 지금 바로 공개(public).",
      },
      note: "POST { topic, notes, mode: 'fast'|'full', round, history } 로 라운드 1개를 실행합니다.",
    });
  }

  if (req.method !== "POST") {
    return jsonResponse(req, { ok: false, error: "method_not_allowed", message: "POST 로 호출하세요." }, 405);
  }

  let body: Dict = {};
  try {
    const raw = await req.text();
    if (raw.length > 80_000) {
      return jsonResponse(req, { ok: false, error: "too_large", message: "요청이 너무 큽니다." }, 413);
    }
    body = raw ? JSON.parse(raw) : {};
  } catch {
    return jsonResponse(req, { ok: false, error: "bad_json", message: "JSON 본문을 읽지 못했습니다." }, 400);
  }

  // 💬 유튜브 댓글 답글 초안 — 대시보드 '✨ AI 답글 초안' 버튼
  if (body.action === "comment_reply_draft") {
    const comment = (body.comment && typeof body.comment === "object") ? body.comment : {};
    const text = String(comment.text || body.text || "").trim().slice(0, 600);
    if (!text) {
      return jsonResponse(req, { ok: false, error: "comment_required", message: "답글을 달 댓글 내용이 필요합니다." }, 400);
    }
    const result = await runCommentReplyDraft({
      channel: body.channel,
      channelLabel: body.channelLabel,
      commentId: body.commentId,
      comment: { author: comment.author, text, videoTitle: comment.videoTitle, publishedAt: comment.publishedAt },
    });
    return jsonResponse(req, result, result.ok ? 200 : 502);
  }

  // 📺 유튜브 대시보드의 '🤖 AI 채널 분석' — 회의실 경로와 완전히 분리된 가지
  if (body.action === "analyze_youtube") {
    const data = body.data;
    if (!data || typeof data !== "object" || Array.isArray(data)) {
      return jsonResponse(req, { ok: false, error: "data_required", message: "분석할 유튜브 데이터가 없습니다." }, 400);
    }
    const rawLen = JSON.stringify(data).length;
    if (rawLen > ANALYZE_MAX_INPUT) {
      return jsonResponse(req, { ok: false, error: "too_large", message: "분석할 데이터가 너무 큽니다. 새로고침 뒤 다시 시도해 주세요." }, 413);
    }
    const digest = sanitizeYtData(data as Dict);
    if (!digest.channels.length) {
      return jsonResponse(req, { ok: false, error: "channels_required", message: "채널 데이터가 비어 있습니다. 유튜브 통계를 먼저 새로고침해 주세요." }, 400);
    }
    const result = await runYoutubeAnalysis(digest, String(body.scope || digest.scope || "all"));
    return jsonResponse(req, result, result.ok ? 200 : 502);
  }

  // 🔍 1단계 — 주제로 실제 유튜브 클립 후보군(6~8개) 찾기
  if (body.action === "clip_search") {
    const spec = ssSpecOf(body.channel, body.skMode);
    const topic = String(body.topic || body.q || "").trim().slice(0, SS_MAX_TOPIC);
    const notes = String(body.notes || "").trim().slice(0, SS_MAX_NOTES);
    if (!topic && !ssYtUrlsIn(notes).length) {
      return jsonResponse(req, { ok: false, error: "topic_required", message: "주제/소재를 입력하세요." }, 400);
    }
    const result = await ssClipSearch(spec, topic || "참고 링크 영상", notes);
    return jsonResponse(req, result, result.ok ? 200 : 502);
  }

  // 🔥 오늘의 추천 주제 후보 — 이미 올린 소재는 빼고 5개
  if (body.action === "topic_ideas") {
    const spec = ssSpecOf(body.channel, body.skMode);
    const avoid = arr(body.avoid).map((x: unknown) => String(x || "").trim()).filter(Boolean).slice(0, 20);
    const result = await ssTopicIdeas(spec, avoid, body.refresh === true || body.refresh === 1);
    return jsonResponse(req, result, result.ok ? 200 : 502);
  }

  // 📁 Google Drive '쇼츠 업로드함' 최신 영상 목록 조회
  if (body.action === "drive_list") {
    const cid = (Deno.env.get("GOOGLE_DRIVE_CLIENT_ID") || "").trim();
    const csec = (Deno.env.get("GOOGLE_DRIVE_CLIENT_SECRET") || "").trim();
    const ref = (Deno.env.get("GOOGLE_DRIVE_REFRESH_TOKEN") || "").trim();
    const folderId = "1hrK0h2ZKoFS2iBwsjnesNY4oP519mI08";
    if (!cid || !csec || !ref) {
      return jsonResponse(req, { ok: false, error: "missing_drive_oauth", message: "드라이브 인증 정보가 아직 설정되지 않았습니다." }, 500);
    }
    try {
      const tokRes = await fetch("https://oauth2.googleapis.com/token", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({
          client_id: cid,
          client_secret: csec,
          refresh_token: ref,
          grant_type: "refresh_token",
        }),
      });
      const tok = await tokRes.json();
      if (!tokRes.ok || !tok.access_token) {
        return jsonResponse(req, { ok: false, error: "drive_token_failed", message: "구글 드라이브 토큰 갱신 실패" }, 502);
      }
      const q = `'${folderId}' in parents and trashed = false and mimeType contains 'video/'`;
      const dRes = await fetch(
        `https://www.googleapis.com/drive/v3/files?q=${encodeURIComponent(q)}&orderBy=modifiedTime+desc&pageSize=12&fields=files(id,name,size,modifiedTime,webViewLink)`,
        { headers: { Authorization: `Bearer ${tok.access_token}` } },
      );
      const dData = await dRes.json();
      if (!dRes.ok) {
        return jsonResponse(req, { ok: false, error: "drive_list_failed", message: String(dData?.error?.message || "드라이브 목록 조회 실패") }, 502);
      }
      return jsonResponse(req, { ok: true, files: arr(dData.files) });
    } catch (e) {
      return jsonResponse(req, { ok: false, error: "drive_list_error", message: String((e as Error)?.message || "조회 오류") }, 500);
    }
  }

  // 📤 폰/PC에서 구글 드라이브 '쇼츠 업로드함'으로 바로 올리기 위한 Resumable Upload URL 발급
  if (body.action === "drive_upload_session") {
    const cid = (Deno.env.get("GOOGLE_DRIVE_CLIENT_ID") || "").trim();
    const csec = (Deno.env.get("GOOGLE_DRIVE_CLIENT_SECRET") || "").trim();
    const ref = (Deno.env.get("GOOGLE_DRIVE_REFRESH_TOKEN") || "").trim();
    const folderId = "1hrK0h2ZKoFS2iBwsjnesNY4oP519mI08";
    if (!cid || !csec || !ref) {
      return jsonResponse(req, { ok: false, error: "missing_drive_oauth", message: "드라이브 인증 정보가 아직 설정되지 않았습니다." }, 500);
    }
    const fileName = String(body.fileName || "shorts_clip.mp4").trim().slice(0, 140) || "shorts_clip.mp4";
    const mimeType = String(body.mimeType || "video/mp4").trim().slice(0, 80) || "video/mp4";
    const origin = req.headers.get("origin") || "https://tae2-sudo.github.io";
    try {
      const tokRes = await fetch("https://oauth2.googleapis.com/token", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({
          client_id: cid,
          client_secret: csec,
          refresh_token: ref,
          grant_type: "refresh_token",
        }),
      });
      const tok = await tokRes.json();
      if (!tokRes.ok || !tok.access_token) {
        return jsonResponse(req, { ok: false, error: "drive_token_failed", message: "구글 드라이브 토큰 갱신 실패" }, 502);
      }
      const initRes = await fetch(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,name,size,webViewLink",
        {
          method: "POST",
          headers: {
            "Authorization": `Bearer ${tok.access_token}`,
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": mimeType,
            "Origin": origin,
          },
          body: JSON.stringify({
            name: fileName,
            parents: [folderId],
          }),
        },
      );
      const uploadUrl = initRes.headers.get("location");
      if (!initRes.ok || !uploadUrl) {
        const errTxt = await initRes.text();
        return jsonResponse(req, { ok: false, error: "drive_init_failed", message: `업로드 세션 생성 실패 (${initRes.status}): ${errTxt.slice(0, 160)}` }, 502);
      }
      return jsonResponse(req, { ok: true, uploadUrl });
    } catch (e) {
      return jsonResponse(req, { ok: false, error: "drive_init_error", message: String((e as Error)?.message || "세션 오류") }, 500);
    }
  }

  // 🎬 GitHub Actions 원클릭 자동 영상 렌더 시작 / 상태 조회
  if (body.action === "render_start") {
    const ghPat = (Deno.env.get("GH_WORKFLOW_PAT") || "").trim();
    if (!ghPat) {
      return jsonResponse(req, { ok: false, error: "missing_gh_pat", message: "서버에 GH_WORKFLOW_PAT가 설정되지 않았습니다." }, 500);
    }
    const channel = String(body.channel || "kr").trim();
    const top1 = String(body.top_line1 || "").trim().slice(0, 80);
    const top2 = String(body.top_line2 || "").trim().slice(0, 80);
    const script = String(body.script || "").trim().slice(0, 2000);
    const subs = String(body.subs || "").trim().slice(0, 2500);
    const sourceUrl = String(body.source_url || "").trim().slice(0, 500);
    const bgm = String(body.bgm || "auto").trim().slice(0, 40);
    const startTime = String(body.start_time || "").trim().slice(0, 12);
    // ✂️ 컷 구간 · 크롭/확대 · 원본 소리 — 화면(쇼츠 제작실 편집 패널)에서 온 값
    const cutsIn = Array.isArray(body.cuts) ? body.cuts.slice(0, 20) : [];
    const cuts = cutsIn.map((c: any) => {
      const out: { start: string; end?: string; volume?: number } = { start: String(c?.start ?? "").trim().slice(0, 12) };
      const en = String(c?.end ?? "").trim().slice(0, 12);
      if (en) out.end = en;
      if (c?.volume !== undefined && c?.volume !== null && c?.volume !== "") {
        const v = Number(c.volume);
        if (Number.isFinite(v)) out.volume = Math.max(0, Math.min(100, v));
      }
      return out;
    }).filter((c: { start: string }) => !!c.start);
    const cropIn = (body.crop && typeof body.crop === "object") ? body.crop : {};
    const cropNum = (v: any) => Math.max(0, Math.min(40, Number(v) || 0));
    const cropObj: Record<string, number> = {
      top: cropNum(cropIn.top), bottom: cropNum(cropIn.bottom),
      left: cropNum(cropIn.left), right: cropNum(cropIn.right),
    };
    const zoom = Math.max(1, Math.min(1.6, Number(body.zoom) || 1));
    const origVolume = Math.max(0, Math.min(100, Number(body.orig_volume) || 0));
    /* 🎨 디자인 테마 — auto | mint | coral | glass | news | classic (화면 쇼츠 제작실 선택값)
       editJson 보다 먼저 계산해야 한다(TDZ 오류 방지 · 2026-12-06) */
    const designRaw = String(body.theme || body.design || "auto").trim().toLowerCase();
    const designTheme = ["mint", "coral", "glass", "news", "classic"].includes(designRaw) ? designRaw : "auto";
    /* 워크플로 입력은 10개 제한이 있어 편집값은 edit 한 칸에 JSON 으로 담아 보낸다 */
    const editJson = (cuts.length || Object.values(cropObj).some((v) => v > 0) || zoom > 1 || origVolume > 0)
      ? JSON.stringify({ cuts, crop: cropObj, zoom, orig: Math.round(origVolume), theme: designTheme }).slice(0, 1200)
      : "";
    const bottomCredit = String(body.bottom_credit || "").trim().slice(0, 100);
    const allowPlaceholder = body.allow_placeholder === true || body.allow_placeholder === "true" ? "true" : "false";
    const fx = String(body.fx || "fancy").trim().toLowerCase() === "normal" ? "normal" : "fancy";
    if (!script) {
      return jsonResponse(req, { ok: false, error: "script_required", message: "대본이 비어 있습니다." }, 400);
    }
    const ghHeaders = {
      "Authorization": `token ${ghPat}`,
      "Accept": "application/vnd.github+json",
      "Content-Type": "application/json",
      "User-Agent": "pickle-meeting-room",
    };
    const dispRes = await fetch(
      "https://api.github.com/repos/tae2-sudo/pickle-meeting-room/actions/workflows/render-shorts.yml/dispatches",
      {
        method: "POST",
        headers: ghHeaders,
        body: JSON.stringify({
          ref: "main",
          inputs: {
            channel,
            top_line1: top1 || "쇼츠 자동 제작",
            top_line2: top2,
            script,
            subs,
            source_url: sourceUrl,
            bgm,
            start_time: startTime,
            edit: editJson,
            bottom_credit: bottomCredit,
            allow_placeholder: allowPlaceholder,
            fx,
          },
        }),
      },
    );
    if (!dispRes.ok) {
      const errTxt = await dispRes.text();
      return jsonResponse(req, { ok: false, error: "github_dispatch_failed", message: `GitHub 실행 요청 실패 (${dispRes.status}): ${errTxt.slice(0, 200)}` }, 502);
    }
    await new Promise((r) => setTimeout(r, 2500));
    const runsRes = await fetch(
      "https://api.github.com/repos/tae2-sudo/pickle-meeting-room/actions/workflows/render-shorts.yml/runs?per_page=1",
      { headers: ghHeaders },
    );
    let runId: number | null = null;
    let status = "queued";
    let htmlUrl = "https://github.com/tae2-sudo/pickle-meeting-room/actions/workflows/render-shorts.yml";
    if (runsRes.ok) {
      const rj = await runsRes.json();
      const first = Array.isArray(rj?.workflow_runs) ? rj.workflow_runs[0] : null;
      if (first) {
        runId = first.id;
        status = first.status || "queued";
        htmlUrl = first.html_url || htmlUrl;
      }
    }
    return jsonResponse(req, { ok: true, runId, status, htmlUrl });
  }

  if (body.action === "render_status") {
    const ghPat = (Deno.env.get("GH_WORKFLOW_PAT") || "").trim();
    const runId = Number(body.runId);
    if (!ghPat || !runId) {
      return jsonResponse(req, { ok: false, error: "bad_request" }, 400);
    }
    const ghHeaders = {
      "Authorization": `token ${ghPat}`,
      "Accept": "application/vnd.github+json",
      "User-Agent": "pickle-meeting-room",
    };
    const rRes = await fetch(`https://api.github.com/repos/tae2-sudo/pickle-meeting-room/actions/runs/${runId}`, { headers: ghHeaders });
    if (!rRes.ok) {
      return jsonResponse(req, { ok: false, error: "run_fetch_failed", status: rRes.status }, 502);
    }
    const run = await rRes.json();
    let mp4Url: string | null = null;
    let thumbUrl: string | null = null;
    if (run.status === "completed" && run.conclusion === "success") {
      const relRes = await fetch(`https://api.github.com/repos/tae2-sudo/pickle-meeting-room/releases/tags/render-${runId}`, { headers: ghHeaders });
      if (relRes.ok) {
        const rel = await relRes.json();
        for (const a of (rel.assets || [])) {
          if (a.name === "shorts_final.mp4") mp4Url = a.browser_download_url;
          if (a.name === "thumb.png") thumbUrl = a.browser_download_url;
        }
      }
    }
    return jsonResponse(req, {
      ok: true,
      runId,
      status: run.status,
      conclusion: run.conclusion,
      htmlUrl: run.html_url,
      mp4Url,
      thumbUrl,
    });
  }

  // 🚀 원클릭 유튜브 예약 업로드 + 노션 기록 (dryRun 이면 업로드 세션까지만 검증)
  if (body.action === "episode_probe") {
    // 🔎 업로드 없이 '🎬 쇼츠 에피소드' DB 읽기/쓰기 권한과 다음 편 번호만 확인하는 진단용.
    //    쓰기 확인 때 만든 행은 바로 휴지통(in_trash)으로 보낸다 — 캘린더에 남지 않는다.
    const ch = channelByTeamKey(String(body.channel || "kr"));
    if (!ch) return jsonResponse(req, { ok: false, error: "channel_not_supported" }, 400);
    try {
      const existing = await episodeNumbersOf(ch);
      const next = nextEpisodeText(ch, existing);
      const out: Dict = {
        ok: true,
        action: "episode_probe",
        channel: ch.key,
        notionName: ch.notionName,
        existingCount: existing.length,
        lastNumbers: existing.slice(-5),
        nextEpisode: next,
      };
      if (body.writeTest === true) {
        const created = await notionCreateEpisodeRow({
          channelName: ch.notionName,
          episode: "PROBE",
          title: "PROBE — 자동 기록 권한 확인(자동 삭제)",
          statusText: "🔒 비공개",
          publishIso: new Date().toISOString(),
          note: "episode_probe writeTest — 확인 뒤 휴지통으로 보냄",
        });
        out.write = created;
        if (created.ok && created.pageId) {
          const del = await notionCall(`/pages/${created.pageId}`, { method: "PATCH", body: { in_trash: true } });
          out.write = { ...created, archived: del.ok, archiveStatus: del.status };
        }
      }
      return jsonResponse(req, out);
    } catch (e) {
      return jsonResponse(req, { ok: false, error: "episode_probe_failed", message: scrubKeys((e as Error)?.message || "") }, 502);
    }
  }

  if (body.action === "youtube_publish") {
    try {
      const result = await publishShortsYouTube(body);
      return jsonResponse(req, result, result.ok ? 200 : 502);
    } catch (e) {
      return jsonResponse(
        req,
        { ok: false, error: "youtube_publish_failed", message: scrubKeys((e as Error)?.message || "업로드 준비 중 오류") },
        502,
      );
    }
  }

  // 🔁 제목만 다시 뽑기 — 대본은 그대로, 제목·썸네일·상단 고정 제목만 새 각도로(PASS 뒤에도 계속)
  if (body.action === "shorts_titles") {
    const spec = ssSpecOf(body.channel);
    const topic = String(body.topic || "").trim().slice(0, SS_MAX_TOPIC);
    const script = String(body.script || "").trim().slice(0, 2_000);
    if (script.length < 30) {
      return jsonResponse(req, { ok: false, error: "script_required", message: "제목을 다시 뽑으려면 먼저 대본이 있어야 합니다." }, 400);
    }
    const avoid = arr(body.avoidTitles)
      .map((x: unknown) => String(x || "").trim().slice(0, 120))
      .filter(Boolean)
      .slice(-25);
    const current = (body.current && typeof body.current === "object" && !Array.isArray(body.current)) ? body.current as Dict : {};
    const hook = String(body.hook || "").trim().slice(0, 200);
    const result = await ssRetitle(spec, topic || "선택한 영상", script, avoid, current, hook);
    return jsonResponse(req, result, result.ok ? 200 : 502);
  }

  // 🧠 올린 영상(드라이브)을 Gemini 가 직접 보고 대본을 쓴다 — 화면·소리 기반
  if (body.action === "analyze_drive_video") {
    const spec = ssSpecOf(body.channel, body.skMode);
    const driveFileId = advIdOf(body.driveFileId || body.driveUrl || body.fileId);
    if (!driveFileId) {
      return jsonResponse(req, { ok: false, error: "file_required", message: "드라이브 영상을 먼저 고르거나 올려 주세요." }, 400);
    }
    const topicHint = String(body.topicHint || body.topic || "").trim().slice(0, SS_MAX_TOPIC);
    const avoid = arr(body.excludeTitles || body.avoidTitles)
      .map((x: unknown) => String(x || "").trim().slice(0, 120))
      .filter(Boolean)
      .slice(-25);
    try {
      const result = await runAnalyzeDriveVideo(spec, driveFileId, topicHint, avoid);
      return jsonResponse(req, result, result.ok ? 200 : 502);
    } catch (e) {
      return jsonResponse(
        req,
        { ok: false, error: "analyze_drive_video_failed", message: scrubKeys((e as Error)?.message || "영상 분석 중 오류") },
        502,
      );
    }
  }

  // 🎬 쇼츠 제작실 — 선택한 실제 영상의 내용으로 한 편 세트를 만드는 가지
  if (body.action === "shorts_studio") {
    const spec = ssSpecOf(body.channel, body.skMode);
    const topic = String(body.topic || "").trim().slice(0, SS_MAX_TOPIC);
    const notes = String(body.notes || "").trim().slice(0, SS_MAX_NOTES);
    const selectedVideoId = ssVideoIdOf(body.selectedVideoId || body.selectedVideoUrl || "");
    if (!topic && !selectedVideoId) {
      return jsonResponse(req, { ok: false, error: "topic_required", message: "주제/소재를 입력하거나 클립 후보를 먼저 선택하세요." }, 400);
    }
    const avoidFromBody = arr(body.avoidTitles)
      .map((x: unknown) => String(x || "").trim().slice(0, 120))
      .filter(Boolean)
      .slice(-25);
    const result = await runShortsStudio(
      spec,
      topic || "선택한 영상",
      notes,
      body.refresh === true || body.refresh === 1,
      selectedVideoId || undefined,
      avoidFromBody,
    );
    return jsonResponse(req, result, result.ok ? 200 : 502);
  }

  const mode: Mode = body.mode === "full" ? "full" : "fast";
  const meta = MODES[mode];
  const topic = String(body.topic || "").trim().slice(0, MAX_TOPIC);
  const notes = String(body.notes || "").trim().slice(0, MAX_NOTES);
  const round = Math.max(1, Math.min(meta.totalRounds, Number(body.round) || 1));
  const history: Dict[] = Array.isArray(body.history) ? body.history.slice(-(meta.totalRounds - 1)) : [];

  if (!topic) {
    return jsonResponse(req, { ok: false, error: "topic_required", message: "주제/소재를 입력하세요." }, 400);
  }

  const t0 = Date.now();
  const isFinal = round === meta.totalRounds;

  // 병렬 호출 — 한 팀장이 실패·타임아웃해도 전체가 멈추지 않는다
  const settled = await Promise.allSettled(
    LEADERS.map((leader) => {
      const system = systemPrompt(leader);
      const user = userPrompt({ mode, round, leader, topic, notes, history });
      // 마지막 라운드의 헤드는 최종안 형식을 다 써야 하므로 조금 더 준다
      const maxTokens = isFinal ? (leader.head ? 1_600 : 700) : 800;
      return callLeader(leader, system, user, maxTokens);
    }),
  );

  const results: LeaderResult[] = settled.map((s, i) => {
    const leader = LEADERS[i];
    if (s.status === "fulfilled") return s.value;
    return {
      id: leader.id,
      name: leader.name,
      emoji: leader.emoji,
      role: leader.role,
      provider: leader.provider,
      model: leader.model,
      head: !!leader.head,
      ok: false,
      ms: null,
      text: "",
      error: scrubKeys((s.reason && s.reason.message) || s.reason || "알 수 없는 오류"),
      errorCode: "unknown",
    };
  });

  const missing = rosterPayload().filter((l) => !l.secretSet).map((l) => l.secret);
  const okCount = results.filter((r) => r.ok).length;

  // 전부 'Secret 미설정' 으로 실패하면 설정 문제임을 분명히 알린다
  const allMissing = results.every((r) => r.errorCode === "secret_missing");
  if (allMissing) {
    return jsonResponse(
      req,
      {
        ok: false,
        error: "secrets_missing",
        message: `Edge Function Secrets 가 하나도 없습니다: ${missing.join(", ")}`,
        missing,
        results,
      },
      503,
    );
  }

  return jsonResponse(req, {
    ok: okCount > 0,
    mode,
    modeLabel: meta.label,
    round,
    totalRounds: meta.totalRounds,
    roundTitle: meta.titles[round - 1],
    final: isFinal,
    elapsedMs: Date.now() - t0,
    okCount,
    failCount: results.length - okCount,
    missing,
    results,
  });
});
