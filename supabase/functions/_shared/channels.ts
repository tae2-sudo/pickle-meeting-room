// ──────────────────────────────────────────────────────────────
//  채널 단일 소스 (2026-12-06)
//
//  5개 채널(별별해외이슈·엑스의 고백·숏까뜨·방구석테레비·케이스 404)의 이름·깃발·편 번호
//  머리·유튜브 채널 ID·토큰 시크릿 이름을 **여기 한 곳**에만 적는다.
//
//  · Edge Function 은 이 파일을 import 한다(get-upload-calendar · get-youtube-dashboard ·
//    get-channel-guide · get-studio-formula · get-viral-radar · studio-watch · run-ai-meeting).
//  · 웹앱(app.js)은 캘린더·대시보드 함수 응답의 `channels` 배열을 그대로 받아 화면
//    채널 목록을 만든다 — 새 채널은 이 파일에만 추가하면 화면까지 따라온다.
//  · 새 채널을 넣을 때: 아래 CHANNELS 에 한 항목 추가 →
//      (1) 노션 '🎬 쇼츠 에피소드' DB 의 '채널' select 에 같은 이름 추가
//      (2) youtube-team-api 의 채널 키/토큰 등록
//    만 하면 나머지(지침서·대박 공식·레이더·캘린더·대시보드)는 자동으로 따라온다.
// ──────────────────────────────────────────────────────────────

export type ChannelKey = "kr" | "jp" | "sk" | "gt" | "c404";

export type ChannelDef = {
  /** 코드 키 — 함수·화면이 쓰는 식별자 */
  key: ChannelKey;
  /** 화면·노션 표시 이름 */
  label: string;
  /** 깃발(이모지) */
  flag: string;
  /** 짧은 코드(KR·XG·SK·RS·GT) */
  short: string;
  /** 편 번호 앞머리 ('KR' → 'KR 51') */
  episodePrefix: string;
  /** 노션 '🎬 쇼츠 에피소드' DB 의 '채널' select 값 */
  notionName: string;
  /** 노션 06 페이지 표에서 채널을 알아볼 때 쓰는 별칭(옛 이름 포함) */
  aliases: string[];
  /** 유튜브 채널 ID */
  youtubeId: string;
  /** 유튜브 핸들 */
  handle: string;
  /** 채널 전용 리프레시 토큰 시크릿 이름 */
  refreshEnv: string;
  /** 레거시 이름(있으면 refreshEnv 가 비었을 때 함께 본다) */
  refreshEnvLegacy?: string[];
  /** 공개 데이터만 읽을 때 빌려 쓰는 토큰 시크릿 이름 */
  publicEnv?: string;
  /** 채널 전용 OAuth 클라이언트 시크릿 이름(전역 클라이언트로 교환되지 않는 채널) */
  clientEnv?: { id: string; secret: string };
  /** youtube-team-api 가 쓰는 채널 키 */
  teamKey: string;
  /** 화면 부제(채널 성격 한 줄) */
  subtitle: string;
  /** 화면 표시 순서 */
  order: number;
};

export const CHANNELS: ChannelDef[] = [
  {
    key: "kr",
    label: "별별해외이슈",
    flag: "🇰🇷",
    short: "KR",
    episodePrefix: "KR",
    notionName: "별별해외이슈",
    aliases: ["별별해외이슈", "별별 해외 이슈", "별별"],
    youtubeId: "UCA0fpRtikPT2CsjmiRgJwOQ",
    handle: "@별별해외이슈",
    refreshEnv: "YT_REFRESH_TOKEN_KR",
    teamKey: "kr",
    subtitle: "해외에서 화제가 된 한국·세계 이슈",
    order: 1,
  },
  {
    // 2026-12-05 채널명 변경: ショッと見て → 엑스의 고백(@xgoback). 채널 ID·토큰은 그대로.
    // 2026-12-06부터 일본어 채널이 아니라 40대 퇴직·자영업·현실 고백 한국어 채널이다.
    key: "jp",
    label: "엑스의 고백",
    flag: "🗣",
    short: "XG",
    episodePrefix: "JP",
    notionName: "엑스의 고백",
    aliases: ["엑스의 고백", "엑스의고백", "ショッと見て", "ショット見て", "xgoback", "JP"],
    youtubeId: "UCQTPE4JD2ER8pSS034VWO-Q",
    handle: "@xgoback",
    refreshEnv: "YT_REFRESH_TOKEN_JP",
    teamKey: "jp",
    subtitle: "40대 퇴직·자영업 현실 고백 (한국어)",
    order: 2,
  },
  {
    key: "sk",
    label: "숏까뜨",
    flag: "🎬",
    short: "SK",
    episodePrefix: "숏까뜨",
    notionName: "숏까뜨",
    aliases: ["숏까뜨", "숏 까뜨", "SK"],
    youtubeId: "UCfxVHXwRxYGGInnytvCb2FA",
    handle: "@숏까뜨",
    refreshEnv: "YT_REFRESH_TOKEN_SK",
    refreshEnvLegacy: ["YT_REFRESH_TOKEN_SHORTKKATTE"],
    // 숏까뜨 토큰은 별도 데스크톱 OAuth 클라이언트로 발급돼 전역 클라이언트로는 교환되지 않는다.
    clientEnv: { id: "YT_CLIENT_ID_SK", secret: "YT_CLIENT_SECRET_SK" },
    teamKey: "shortkkatte",
    subtitle: "연예 핫이슈 · 리센느 시리즈",
    order: 3,
  },
  {
    // 📺 방구석테레비 — 그때시네에서 이름을 바꾼 5번째 채널(@room_TV21).
    key: "gt",
    label: "방구석테레비",
    flag: "📺",
    short: "GT",
    episodePrefix: "회",
    notionName: "방구석테레비",
    aliases: ["방구석테레비", "방구석 테레비", "그때시네", "GT", "room_TV21"],
    youtubeId: "UCWcC6Acggc8xgf17RqcVEHQ",
    handle: "@room_TV21",
    refreshEnv: "YT_REFRESH_TOKEN_GT",
    publicEnv: "YT_REFRESH_TOKEN_KR",
    teamKey: "gt",
    subtitle: "추억의 드라마·명장면",
    order: 4,
  },
  {
    // 🕵️ 케이스 404 — 2026-12-20 개설(@case404kr). 미스터리·미제사건 실화 다큐 롱폼.
    //   대표 목소리 Rasalgethi · 첫 에피소드 EP01 bAfdaoCxr9c(2026-12-21 업로드).
    //   전용 토큰(YT_REFRESH_TOKEN_CASE404)이 Secrets 에 들어오기 전에는 다른 채널 토큰으로
    //   공개 데이터(채널 정보·영상·댓글)만 읽는다(publicEnv = 별별해외이슈 토큰).
    key: "c404",
    label: "케이스 404",
    flag: "🕵️",
    short: "C404",
    episodePrefix: "EP",
    notionName: "케이스 404",
    aliases: ["케이스 404", "케이스404", "CASE 404", "case404", "C404"],
    youtubeId: "UCIFWbYmOG1zy--elh5_kAcA",
    handle: "@case404kr",
    refreshEnv: "YT_REFRESH_TOKEN_CASE404",
    publicEnv: "YT_REFRESH_TOKEN_KR",
    teamKey: "case404",
    subtitle: "미스터리·미제사건 실화 다큐 (롱폼)",
    order: 5,
  },
];

/** 화면·응답에 쓰는 순서(1번부터) */
export const CHANNELS_ORDERED: ChannelDef[] = [...CHANNELS].sort((a, b) => a.order - b.order);

/** key 로 찾기 (모르는 키면 null) */
export function channelByKey(key: string): ChannelDef | null {
  const k = String(key || "").trim().toLowerCase();
  return CHANNELS.find((c) => c.key === k) || null;
}

/** 노션 select 값으로 찾기 */
export function channelByNotionName(name: string): ChannelDef | null {
  const s = String(name || "").trim();
  if (!s) return null;
  return CHANNELS.find((c) => c.notionName === s)
    || CHANNELS.find((c) => c.label === s)
    || CHANNELS.find((c) => c.aliases.some((a) => a.toLowerCase() === s.toLowerCase()))
    || null;
}

/** youtube-team-api 채널 키로 찾기 (shortkkatte 등 옛 키 포함) */
export function channelByTeamKey(key: string): ChannelDef | null {
  const k = String(key || "").trim().toLowerCase();
  if (!k) return null;
  return CHANNELS.find((c) => c.teamKey.toLowerCase() === k)
    || CHANNELS.find((c) => c.key === k)
    || CHANNELS.find((c) => c.handle.replace(/^@/, "").toLowerCase() === k)
    || null;
}

/** 채널의 리프레시 토큰 시크릿 이름 후보(우선순위대로) */
export function refreshEnvNames(ch: ChannelDef): string[] {
  return [ch.refreshEnv, ...(ch.refreshEnvLegacy || [])].filter(Boolean);
}

/** 편 번호 문자열('KR 51'·'숏까뜨 16'·'19회'·'방구석테레비 25회'·'EP01')에서 숫자만 뽑는다 */
export function episodeNumber(text: string): number {
  const s = String(text || "");
  const m = s.match(/(\d{1,4})\s*(?:회|화|편)?\s*$/);
  if (m) return Number(m[1]);
  const any = s.match(/(\d{1,4})/);
  return any ? Number(any[1]) : 0;
}

/** 다음 편 번호 문자열 만들기 — 'KR 52' / '숏까뜨 18' / '방구석테레비 25회' / 'EP01' */
export function nextEpisodeText(ch: ChannelDef, existing: string[]): string {
  const max = existing.reduce((acc, t) => Math.max(acc, episodeNumber(t)), 0);
  const n = max + 1;
  if (ch.key === "gt") return `${n}회`;
  if (ch.key === "c404") return `${ch.episodePrefix}${String(n).padStart(2, "0")}`;
  return `${ch.episodePrefix} ${String(n).padStart(2, "0")}`;
}
