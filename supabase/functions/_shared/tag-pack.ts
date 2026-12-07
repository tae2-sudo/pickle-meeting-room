// ──────────────────────────────────────────────────────────────
//  YouTube 태그 패킹 (snippet.tags) · 2026-12-08
//
//  왜 필요한가
//    · upload/update 시 태그가 30개에서 잘리거나(전화 코드의 slice(0,30))
//      총량 초과로 400 invalidTags → 우리 API 에서는 502 로 보이던 문제를 없앤다.
//    · YouTube 는 태그 **전체 문자수 500** 을 넘으면 요청을 거부한다.
//      (태그 사이 쉼표도 카운터에 포함된다. 한글은 글자당 1로 세는 것을 실측으로 확인 —
//       리센뉴스 KR57~59 는 87개/486자, 90개/461자, 91개/457자가 그대로 저장됐다.)
//    · 그래서 500 에 딱 붙이지 않고 기본 490(안전 상한)까지 채운다.
//      `maxLen` 으로 480~500 사이를 호출 측이 고를 수 있다.
//
//  규칙
//    1) 문자열로 들어와도 된다 — 쉼표·줄바꿈·세미콜론으로 나눈다.
//    2) 정리: 제어문자·`<`·`>`·쉼표 제거, 공백 collapse, 앞쪽 `#` 제거.
//    3) 태그 하나는 최대 100자(YouTube 한도)에서 자른다.
//    4) 중복(대소문자·공백 무시)은 첫 번째만 남긴다.
//    5) 들어온 **순서를 지키며** 예산 안에 들어가는 태그를 채운다.
//       긴 태그가 안 들어가면 그 태그만 버리고 뒤의 짧은 태그로 계속 채운다
//       (많이·길게 채우는 것이 목적. 버린 태그는 dropped 로 돌려준다).
//
//  순수 함수만 둔다 — Deno API·네트워크·env 를 쓰지 않아 단위 테스트가 쉽다.
//  실행: deno test supabase/functions/_shared/tag-pack_test.ts
// ──────────────────────────────────────────────────────────────

/** YouTube 문서상 태그 총 문자수 한도. */
export const YOUTUBE_TAG_TOTAL_LIMIT = 500;
/** 우리가 기본으로 쓰는 안전 상한(쉼표·이모지 카운터 오차 여유). */
export const YOUTUBE_TAG_SAFE_LIMIT = 490;
/** 태그 한 개의 최대 길이. */
export const YOUTUBE_TAG_MAX_LEN = 100;

export type TagPackResult = {
  /** 실제로 보낼 태그(순서 유지). */
  tags: string[];
  /** 예산 초과로 넣지 못한 태그(정리된 값). */
  dropped: string[];
  /** 중복이라 버린 태그(정리된 값). */
  duplicates: string[];
  /** tags 를 YouTube 카운터로 센 값 — 태그 사이 쉼표 포함. */
  charCount: number;
  /** 적용한 상한. */
  limit: number;
  /** 남은 여유(limit - charCount). */
  remaining: number;
};

/**
 * 문자열 하나를 YouTube 카운터로 센다.
 *  · 기본은 코드포인트 1 = 1.
 *  · 이모지(서로게이트 쌍)·딩뱃 계열은 YouTube 가 2로 세는 사례가 있어 2로 잡는다(보수적).
 */
export function tagCost(text: string): number {
  let n = 0;
  for (const ch of text) {
    const cp = ch.codePointAt(0) ?? 0;
    if (cp > 0xffff) n += 2; // 이모지 등 astral plane
    else if (cp >= 0x2600 && cp <= 0x27bf) n += 2; // ☀ ✅ ✨ 같은 기호
    else n += 1;
  }
  return n;
}

/** 태그 목록 전체의 카운터 값(쉼표 포함). 실제 저장된 태그를 검산할 때 쓴다. */
export function tagsCost(tags: readonly string[]): number {
  if (!tags.length) return 0;
  return tags.reduce((sum, t) => sum + tagCost(t), 0) + (tags.length - 1);
}

/** 입력(배열 또는 문자열)을 태그 후보 배열로 편다. */
export function splitTags(input: unknown): string[] {
  if (input === undefined || input === null) return [];
  if (Array.isArray(input)) return input.map((v) => String(v ?? ""));
  const s = String(input);
  if (!s.trim()) return [];
  return s.split(/[,;\n\r]+/);
}

/** 태그 하나를 YouTube 에 넣을 수 있는 형태로 정리한다. */
export function cleanTag(raw: unknown): string {
  let s = String(raw ?? "");
  // 제어문자 → 공백
  s = s.replace(/[\u0000-\u001f\u007f]/g, " ");
  // YouTube 가 거부하는 꺾쇠, 태그 구분자와 충돌하는 쉼표 → 공백
  s = s.replace(/[<>]/g, " ").replace(/,/g, " ");
  // 공백 정리
  s = s.replace(/\s+/g, " ").trim();
  // 앞쪽 # 은 태그 본문이 아니므로 뗀다(#리센느 → 리센느)
  s = s.replace(/^#+\s*/, "").trim();
  // 100자에서 자른다(코드포인트 기준)
  const chars = Array.from(s);
  if (chars.length > YOUTUBE_TAG_MAX_LEN) s = chars.slice(0, YOUTUBE_TAG_MAX_LEN).join("").trim();
  return s;
}

/** maxLen 을 1~500 사이로 보정한다. */
export function clampTagLimit(value: unknown, fallback = YOUTUBE_TAG_SAFE_LIMIT): number {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return fallback;
  return Math.max(1, Math.min(YOUTUBE_TAG_TOTAL_LIMIT, Math.floor(n)));
}

/**
 * 태그 목록을 정리·중복제거하고 `maxLen`(기본 490) 안에 순서대로 채운다.
 *
 * ```ts
 * const p = packTags(["리센느", "리센느", "#엽떡", "고음 라이브"]);
 * p.tags      // ["리센느", "엽떡", "고음 라이브"]
 * p.charCount // 14  (리센느4 + ,1 + 엽떡2 + ,1 + 고음 라이브6)
 * ```
 */
export function packTags(input: unknown, maxLen: number = YOUTUBE_TAG_SAFE_LIMIT): TagPackResult {
  const limit = clampTagLimit(maxLen);
  const seen = new Set<string>();
  const candidates: string[] = [];
  const duplicates: string[] = [];

  for (const raw of splitTags(input)) {
    const tag = cleanTag(raw);
    if (!tag) continue;
    const key = tag.toLowerCase();
    if (seen.has(key)) {
      duplicates.push(tag);
      continue;
    }
    seen.add(key);
    candidates.push(tag);
  }

  const tags: string[] = [];
  const dropped: string[] = [];
  let used = 0;

  for (const tag of candidates) {
    const cost = tagCost(tag);
    const add = tags.length ? cost + 1 : cost; // 앞 태그와의 쉼표
    if (used + add <= limit) {
      tags.push(tag);
      used += add;
    } else {
      dropped.push(tag);
    }
  }

  return { tags, dropped, duplicates, charCount: used, limit, remaining: limit - used };
}

/** 실제 저장된 태그(예: videos.update 응답 snippet.tags)를 요약한다. */
export function tagStats(tags: unknown): { count: number; chars: number; tags: string[] } {
  const list = Array.isArray(tags) ? tags.map((t) => String(t ?? "")) : [];
  return { count: list.length, chars: tagsCost(list), tags: list };
}
