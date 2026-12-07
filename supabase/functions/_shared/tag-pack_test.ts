// 유튜브 태그 패킹 단위 테스트 (2026-12-08)
//   실행: deno test supabase/functions/_shared/tag-pack_test.ts
//   · 네트워크·env 를 쓰지 않는다(순수 함수).
//   · 실측 사례(리센뉴스 21편 495자 92개 → 30개 121자, KR57~59 87~91개/457~486자)를
//     그대로 재현해 500자 안에서 최대한 채우는지 검증한다.
import {
  YOUTUBE_TAG_MAX_LEN,
  YOUTUBE_TAG_SAFE_LIMIT,
  YOUTUBE_TAG_TOTAL_LIMIT,
  cleanTag,
  packTags,
  splitTags,
  tagCost,
  tagStats,
} from "./tag-pack.ts";

const assert = (cond: boolean, msg: string) => {
  if (!cond) throw new Error(msg);
};
const eq = (actual: unknown, expected: unknown) => {
  const a = JSON.stringify(actual);
  const b = JSON.stringify(expected);
  if (a !== b) throw new Error(`기대 ${b} · 실제 ${a}`);
};

Deno.test("tagCost: 한글·영문·공백은 글자당 1", () => {
  eq(tagCost("리센느"), 3);
  eq(tagCost("고음 라이브"), 6);
  eq(tagCost("shorts"), 6);
  eq(tagCost(""), 0);
});

Deno.test("tagCost: 이모지·기호는 2 (보수적 카운터)", () => {
  eq(tagCost("🔥"), 2); // astral
  eq(tagCost("✅"), 2); // 딩뱃
  eq(tagCost("a🔥b"), 4);
});

Deno.test("cleanTag: #·쉼표·꺾쇠·제어문자 정리", () => {
  eq(cleanTag("#리센느"), "리센느");
  eq(cleanTag("  고음   라이브 "), "고음 라이브");
  eq(cleanTag("a,b"), "a b");
  eq(cleanTag("<script>"), "script");
  eq(cleanTag("탭\t문자\n줄바꿈"), "탭 문자 줄바꿈");
  eq(cleanTag("###"), "");
});

Deno.test("cleanTag: 100자에서 자른다", () => {
  const long = "가".repeat(150);
  const out = cleanTag(long);
  eq(Array.from(out).length, YOUTUBE_TAG_MAX_LEN);
});

Deno.test("splitTags: 배열·쉼표·줄바꿈 문자열 모두 받는다", () => {
  eq(splitTags(["a", "b"]), ["a", "b"]);
  eq(splitTags("a,b;c\n d"), ["a", "b", "c", " d"]);
  eq(splitTags(""), []);
  eq(splitTags(null), []);
});

Deno.test("packTags: 중복은 첫 번째만 남긴다(대소문자 무시)", () => {
  const p = packTags(["리센느", "리센느", "Shorts", "shorts", "엽떡"]);
  eq(p.tags, ["리센느", "Shorts", "엽떡"]);
  eq(p.duplicates, ["리센느", "shorts"]);
});

Deno.test("packTags: charCount 는 쉼표를 포함한다", () => {
  const p = packTags(["리센느", "엽떡", "고음 라이브"]);
  // 리센느3 + ,1 + 엽떡2 + ,1 + 고음 라이브6 = 13
  eq(p.charCount, 13);
  eq(p.remaining, YOUTUBE_TAG_SAFE_LIMIT - 13);
});

Deno.test("packTags: 기본 상한은 490 이고 빈 태그는 버린다", () => {
  eq(YOUTUBE_TAG_SAFE_LIMIT, 490);
  const p = packTags(["", "  ", "#", "리센느"]);
  eq(p.tags, ["리센느"]);
});

// 실측 사례 1 — 21편: 92개/495자를 보냈지만 코드가 30개로 잘라 121자만 저장됐다.
Deno.test("packTags: 92개 495자 입력을 500자 안에서 최대한 담는다(30개 하드컷 없음)", () => {
  const source: string[] = [];
  for (let i = 0; i < 92; i++) source.push(`태그${i}번`);
  const rawLen = source.join(",").length; // 495자 근처
  assert(rawLen >= 400, `입력 길이 확인용: ${rawLen}`);

  const p = packTags(source, YOUTUBE_TAG_TOTAL_LIMIT);
  assert(p.tags.length > 30, `30개에서 잘리면 안 된다: ${p.tags.length}`);
  assert(p.charCount <= YOUTUBE_TAG_TOTAL_LIMIT, `500자를 넘으면 안 된다: ${p.charCount}`);
  assert(p.dropped.length > 0, "500자를 넘는 만큼은 dropped 로 보고해야 한다");
  // 순서 유지
  eq(p.tags[0], "태그0번");
  eq(p.tags[p.tags.length - 1], p.dropped.length ? p.tags[p.tags.length - 1] : "");
  // 버린 태그가 섞여 들어가지 않았는지
  for (const d of p.dropped) assert(!p.tags.includes(d), `dropped 태그가 포함됨: ${d}`);
});

// 실측 사례 2 — 28개/457자에서 400(invalidTags) → 502 가 났다.
Deno.test("packTags: 긴 태그 28개도 490 안에서 순서대로 채운다", () => {
  const source = Array.from({ length: 28 }, (_, i) => `연관검색어${i}${"가".repeat(6)}`);
  const p = packTags(source);
  assert(p.charCount <= YOUTUBE_TAG_SAFE_LIMIT, `490 초과: ${p.charCount}`);
  assert(p.tags.length >= 20, `너무 적게 담김: ${p.tags.length}`);
  eq([...p.tags, ...p.dropped].length, 28); // 하나도 사라지지 않는다
});

Deno.test("packTags: 긴 태그가 안 들어가면 그 태그만 버리고 짧은 태그로 계속 채운다", () => {
  const long = "가".repeat(80);
  const p = packTags(["짧은태그", long, "보리", "수지"], 30);
  eq(p.tags, ["짧은태그", "보리", "수지"]);
  eq(p.dropped, [long]);
  assert(p.charCount <= 30, `상한 초과: ${p.charCount}`);
});

Deno.test("packTags: 상한을 480~500 사이에서 고를 수 있고 밖의 값은 보정된다", () => {
  const many = Array.from({ length: 200 }, (_, i) => `t${i}`);
  eq(packTags(many, 480).limit, 480);
  eq(packTags(many, 500).limit, 500);
  eq(packTags(many, 9999).limit, YOUTUBE_TAG_TOTAL_LIMIT);
  eq(packTags(many, 0).limit, YOUTUBE_TAG_SAFE_LIMIT);
  assert(packTags(many, 480).charCount <= 480, "480 상한 초과");
});

Deno.test("packTags: 한 글자 태그만 있어도 500자를 넘지 않는다", () => {
  const p = packTags(Array.from({ length: 400 }, (_, i) => String.fromCharCode(0xac00 + i)));
  assert(p.charCount <= YOUTUBE_TAG_SAFE_LIMIT, `490 초과: ${p.charCount}`);
  assert(p.tags.length > 200, `너무 적게 담김: ${p.tags.length}`);
});

Deno.test("packTags: 이모지 태그도 2로 세어 상한을 지킨다", () => {
  // 🔥(2) + 한글 1 = 3자 태그. 3n + (n-1) <= 100 → 25개.
  const src = Array.from({ length: 400 }, (_, i) => `🔥${String.fromCharCode(0xac00 + i)}`);
  const p = packTags(src, 100);
  assert(p.charCount <= 100, `상한 초과: ${p.charCount}`);
  eq(p.tags.length, 25);
  assert(tagCost(p.tags[0]) === 3, `이모지 태그 카운터: ${tagCost(p.tags[0])}`);
});

Deno.test("packTags: 문자열 입력도 배열과 같게 처리한다", () => {
  const a = packTags("리센느, 엽떡 , 리센느\n고음 라이브");
  const b = packTags(["리센느", " 엽떡 ", "리센느", "고음 라이브"]);
  eq(a.tags, b.tags);
  eq(a.charCount, b.charCount);
  eq(a.tags, ["리센느", "엽떡", "고음 라이브"]);
});

Deno.test("tagStats: 저장된 태그의 개수·글자수를 검산한다", () => {
  eq(tagStats(["리센느", "엽떡"]), { count: 2, chars: 6, tags: ["리센느", "엽떡"] });
  eq(tagStats(undefined), { count: 0, chars: 0, tags: [] });
  eq(tagStats([]), { count: 0, chars: 0, tags: [] });
});

Deno.test("packTags: YouTube 가 거부하던 문자(쉼표·꺾쇠·제어문자)가 결과에 남지 않는다", () => {
  const p = packTags(["a<b>c", "d,e", "f\u0007g"]);
  for (const t of p.tags) {
    assert(!/[,<>\u0000-\u001f]/.test(t), `정리 안 된 문자: ${JSON.stringify(t)}`);
  }
  eq(p.tags, ["a b c", "d e", "f g"]);
});
