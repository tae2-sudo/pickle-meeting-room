#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""xgoback_hero_gen.py — 『엑스의 고백』 정통 워잭 주인공 자동 생성 + 화풍 자동 검수(빠꾸) 게이트

2026-12-23 2차 엔진 패치(v1.0.0).

목적
  · 프리셋을 그대로 재탕하지 않고, 대본/메타의 나이·성별·머리 스타일·옷차림·직업에 맞춰
    매 편 새 주인공 1장을 '정통 워잭(마지 원본)' 화풍으로 자동 생성한다.
  · 그림체가 틀리면 본편 진행을 막는다(HERO_STYLE_FAIL · exit 2).

고정 레퍼런스
  · `engine/assets/style_refs/maji_ref_3.jpg` — 마지 원본 3장(maji_ref_3.jpg).
  · **무조건 이 원본 3장만** 이미지 편집 참조로 넣는다. 텍스트 단독 생성·매끈한 v1/v2 참조 금지.

연령 주름 규칙 (태쁘님 확정 2026-12-22)
  · 20~30대: 이마 주름 0줄 (YOUNG_FACE)
  · 40대: 얕은 이마 주름·눈밑 선·약한 팔자주름
  · 50대: 깊은 이마 주름·눈가 주름·팔자주름·새치
  · 60대+: 더 깊은 주름·흰 머리

화풍 자동 검수 (Gemini 비전, check_hero_style_gemini)
  마지 원본(위) + 후보 주인공(아래) 비교 시트를 만들어 Gemini 비전 모델에 대조한다.
  필수 통과 기준(하나라도 어긋나면 FAIL):
    ① 반짝이는 애니·순정만화 눈동자 금지 (평면 워잭 눈/점 동공)
    ② 매끈하고 얇은 웹툰 선·뾰족한 턱 미화 금지 (굵고 투박한 손그림 선)
    ③ 귀 안쪽 선 0개 (민무늬 흰 귀)
    ④ 명암 없는 순백 #FFFFFF 피부
    ⑤ 연령대별 주름 규칙 일치 (20~30대 이마 주름 0줄)
  FAIL 이면 위반 사유를 프롬프트에 보강해 최대 2회 재생성(총 3회 시도) → 그래도 FAIL 이면
  `HERO_STYLE_FAIL`(exit 2) + `hero_style_qa.json`(사유·비교 시트 경로) 저장.

생성 백엔드 (우선순위)
  1) `XGB_HERO_GEN_CMD` 환경변수 훅 — `{prompt}` `{prompt_file}` `{ref}` `{out}` 치환.
     (워크스페이스 전용 `images` CLI 를 태블릿에서 부를 수 없기 때문에 외부 생성기를 붙이는 창구)
  2) `images` CLI 가 PATH 에 있으면 그대로 사용 — 워크스페이스 셸 전용(Pickle 브리지)이라
     태블릿(termux)에는 없다.
  3) Gemini 이미지 REST (같은 GEMINI_TTS_KEY 1~10 풀 · gemini-3.1-flash-image 등)
     ⚠ 2026-12-23 태블릿 실측: 무료 티어 이미지 모델은 10개 키 전부 429(일일 쿼터) —
       지금 태블릿에서는 생성 불가. 훅(1)이나 후보 이미지(`hero_image`)로만 실사용 가능.
  · 후보 이미지를 직접 넘기면(`job["hero_image"]` / `--candidate`) 생성 없이 화풍 검수만 한다.

사용 (태블릿 엔진 폴더)
  python3 xgoback_hero_gen.py check --candidate hero.png --age 32 --gender male
  python3 xgoback_hero_gen.py gen  --age 52 --gender male --hair "short grey crew cut" \
                                     --outfit "navy work vest" --job "building security guard" \
                                     --out hero.png --qa hero_style_qa.json

종료코드: 0 PASS · 2 FAIL(HERO_STYLE_FAIL) · 3 실행 오류
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFont

VERSION = "1.0.0"
HERE = Path(__file__).resolve().parent

# ── 고정 레퍼런스(마지 원본 3장) ────────────────────────────────────────────
STYLE_REF = HERE / "assets" / "style_refs" / "maji_ref_3.jpg"
_STYLE_REF_FALLBACKS = [
    Path.home() / "tablet-render/engine/assets/style_refs/maji_ref_3.jpg",
    Path("/workspace/work/wojak_v3_test/maji_ref_3.jpg"),
    HERE.parent / "work/wojak_v3_test/maji_ref_3.jpg",
]

# ── Gemini 비전(이미지 입력 검증: 2026-12-23 태블릿 실측 OK) ──────────────────
VISION_MODELS = ["gemini-3.5-flash-lite", "gemini-helium", "gemini-4-hydrogen"]
# ── Gemini 이미지 생성(무료 티어 429 실측) ───────────────────────────────────
IMAGE_MODELS = ["gemini-3.1-flash-image", "gemini-2.5-flash-image", "gemini-3-pro-image-preview"]
GEMINI_API = "https://generativelanguage.googleapis.com/v1beta/models"

FONT_CANDIDATES = [
    HERE / "fonts" / "Pretendard-Bold.otf",
    HERE / "fonts" / "Pretendard-Black.otf",
    Path("/workspace/work/engine_p2/src/fonts/Pretendard-Bold.otf"),
]

# ── 프롬프트 문법 (v3 확정 — work/wojak_v3/gen_v3.py) ────────────────────────
STYLE_COMMON = (
    "Draw ONE single NEW character in vertical 3:4 portrait bust, matching the EXACT SAME clumsy "
    "MS-Paint hand-drawn Wojak meme style as the 3 reference panels attached. "
    "Copy the EXACT drawing grammar and imperfections of the 3 reference panels: "
    "(1) thick uneven wobbly flat BLACK mouse-drawn MS Paint outlines (8-12px thick, slightly "
    "jagged/pixely, NOT smooth vector, NOT clean ink); "
    "(2) BLANK WHITE EAR with ZERO inner ear lines — just a plain smooth white bump connected to "
    "the jaw, exactly like the 3 references; "
    "(3) classic goofy Wojak head shape — slightly lumpy wide bald/white-skinned head (#FFFFFF pure "
    "white skin), looking slightly to the right in 3/4 view; "
    "(4) classic crude Wojak eyes — slightly uneven wide almond eyes with thick black outlines and "
    "oversized clumsy solid black blob pupils looking slightly right, NEVER sparkly anime or shojo "
    "eyes, no iris detail, no highlights, no eyelashes; "
    "(5) crude broken crooked bracket nose line and simple flat mouth line; "
    "(6) messy flat unshaded solid colors, hair drawn as a rough flat blob with a few clumsy "
    "scribbled lighter/darker stray strokes; "
    "(7) big oversized head filling the frame, shoulders cut off by bottom edge, plain flat light "
    "gray #E5E9EC background. "
    "Do NOT copy the face/hair of the reference characters literally, make a NEW character using "
    "the EXACT SAME clumsy MS-Paint artist's hand. "
    "ABSOLUTELY NO webtoon style, NO Korean newspaper comic style, NO anime, NO pretty/handsome "
    "face, NO clean smooth lines, NO shading, NO inner ear detail, NO text, NO watermark."
)

YOUNG_FACE = (
    "YOUNG SMOOTH FACE: the forehead is COMPLETELY BLANK PURE WHITE and smooth — ZERO forehead "
    "wrinkle lines, ZERO lines across the forehead, nothing at all between the eyebrows and the "
    "hairline. Only short simple under-eye lines and a few plain cheek/neck marks."
)

AGE_FACE = {
    40: ("Age-appropriate face for a person in their early 40s: two shallow broken forehead wrinkle "
         "lines, light under-eye lines and faint nasolabial folds only — no deep creases, no heavy "
         "sagging."),
    50: ("Age-appropriate face for a person in their mid 50s: deep chunky broken black forehead "
         "wrinkle lines, heavy eye bags and under-eye wrinkles, deep nasolabial folds, loose neck "
         "lines, a few grey strands of hair at the temples."),
    60: ("Age-appropriate face for an elderly person in their 60s: deep chunky forehead wrinkles, "
         "heavy eye bags, deep cheek and neck folds, grey/white hair."),
}

FEMALE = (
    "Crude homely Wojak woman drawn by the same clumsy MS-Paint hand as the reference men — NOT "
    "pretty, NOT beautified, NOT idol-like: same goofy lumpy wide Wojak head shape and proportions, "
    "same crude uneven eyes with big black blob pupils, no makeup, no eyelashes, no glossy lips, no "
    "slender V-line face, no anime eye. Flat unshaded solid clothing colors."
)

GENDER_EN = {"male": "man", "female": "woman"}

# ── hero 프로필 메타 키 ─────────────────────────────────────────────────────
PROFILE_KEYS = (
    "age", "gender", "sex", "hair", "hairstyle", "hair_style", "outfit", "clothes", "clothing",
    "job", "job_title", "occupation", "profession", "character_desc", "description",
)
GEN_TRIGGER_KEYS = ("age", "gender", "sex", "hair", "hairstyle", "hair_style", "outfit",
                    "clothes", "clothing", "job", "job_title", "occupation", "profession")


# ════════════════════════════════════════════════════════════════════════
# 1. 키 · HTTP
# ════════════════════════════════════════════════════════════════════════
def gemini_keys() -> List[str]:
    """GEMINI_TTS_KEY 1~10 풀 (render_shorts.synthesize_tts 와 같은 순서)."""
    keys = [k.strip() for k in (os.environ.get("GEMINI_TTS_KEYS", "") or "").split(",") if k.strip()]
    keys += [
        os.environ.get("GEMINI_TTS_KEY", "").strip(),
        os.environ.get("GEMINI_TTS_KEY_2", "").strip(),
        os.environ.get("GEMINI_TTS_KEY_3", "").strip(),
        os.environ.get("GEMINI_TTS_KEY_4", "").strip(),
        os.environ.get("GEMINI_TTS_KEY_5", "").strip(),
        os.environ.get("GEMINI_TTS_KEY_6", "").strip(),
        os.environ.get("GEMINI_TTS_KEY_7", "").strip(),
        os.environ.get("GEMINI_TTS_KEY_8", "").strip(),
        os.environ.get("GEMINI_TTS_KEY_9", "").strip(),
        os.environ.get("GEMINI_TTS_KEY_10", "").strip(),
    ]
    out: List[str] = []
    for k in keys:
        if k and k not in out:
            out.append(k)
    return out


def style_ref_path() -> Optional[Path]:
    """고정 레퍼런스(마지 원본 3장) 경로."""
    for p in [STYLE_REF] + _STYLE_REF_FALLBACKS:
        try:
            if p.exists() and p.stat().st_size > 2000:
                return p
        except OSError:
            continue
    return None


def _mime_of(path: Path) -> str:
    ext = path.suffix.lower()
    return "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")


def _img_b64(path: Path, max_side: int = 1280, jpeg: bool = True) -> Tuple[str, str]:
    """이미지를 Gemini inline_data 용 (mime, base64) 로 — 큰 그림은 줄여 토큰을 아낀다."""
    try:
        with Image.open(path) as im:
            im = im.convert("RGB")
            w, h = im.size
            scale = min(1.0, float(max_side) / max(w, h))
            if scale < 0.999:
                im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
            import io
            buf = io.BytesIO()
            if jpeg:
                im.save(buf, format="JPEG", quality=86)
                return "image/jpeg", base64.b64encode(buf.getvalue()).decode("ascii")
            im.save(buf, format="PNG")
            return "image/png", base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:  # noqa: BLE001
        raw = path.read_bytes()
        return _mime_of(path), base64.b64encode(raw).decode("ascii")


def _extract_json(text: str) -> Optional[dict]:
    """응답 텍스트에서 첫 JSON 객체를 꺼낸다(```json 펜스 허용)."""
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        obj = json.loads(t[a:b + 1])
        return obj if isinstance(obj, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _gemini_call(model: str, payload: dict, timeout: int = 120,
                 max_keys: int = 10, log=None) -> Tuple[Optional[dict], str, str]:
    """Gemini generateContent — 키 풀을 돌며 429/5xx/401/403 이면 다음 키로.

    반환: (응답dict | None, 오류요약, 사용한 키 라벨). 모든 키 실패 시 (None, last_error, "").
    """
    keys = gemini_keys()
    if not keys:
        return None, "GEMINI_TTS_KEY(1~10) 없음", ""
    last = ""
    for idx, key in enumerate(keys[:max_keys], 1):
        url = f"{GEMINI_API}/{model}:generateContent?key={key}"
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": f"xgoback_hero_gen/{VERSION}"},
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            if log:
                log(f"[hero] {model} OK (key #{idx})")
            return data, "", f"key#{idx}"
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "ignore")[:300]
            except Exception:  # noqa: BLE001
                pass
            kind = ("quota/한도" if e.code == 429 else "과부하" if e.code >= 500
                    else "키 오류" if e.code in (401, 403) else f"HTTP {e.code}")
            last = f"{model} HTTP {e.code} ({kind}) {body[:160]}"
            if log:
                log(f"[hero] {model} key#{idx} 실패: HTTP {e.code} ({kind}) → 다음 키")
            if e.code in (400, 404):       # 모델이 없거나 요청 형식 오류 — 다음 키로 안 넘어감
                return None, last, ""
            continue
        except Exception as e:  # noqa: BLE001
            last = f"{model} {type(e).__name__}: {str(e)[:160]}"
            if log:
                log(f"[hero] {model} key#{idx} 실패: {type(e).__name__}: {str(e)[:120]}")
            continue
    return None, last or "호출 실패", ""


def _response_text(data: dict) -> str:
    return "".join(p.get("text") or "" for c in (data.get("candidates") or [])
                   for p in ((c.get("content") or {}).get("parts") or []))


def _response_image_bytes(data: dict) -> Optional[bytes]:
    for c in (data.get("candidates") or []):
        for p in ((c.get("content") or {}).get("parts") or []):
            inl = p.get("inlineData") or p.get("inline_data") or {}
            b64 = inl.get("data")
            if b64:
                try:
                    return base64.b64decode(b64)
                except Exception:  # noqa: BLE001
                    continue
    return None


# ════════════════════════════════════════════════════════════════════════
# 2. 프로필(나이·성별·머리·옷·직업) 정규화
# ════════════════════════════════════════════════════════════════════════
def _norm_gender(v) -> str:
    s = str(v or "").strip().lower()
    if s in ("male", "m", "man", "boy", "남", "남자", "남성", "아저씨"):
        return "male"
    if s in ("female", "f", "woman", "girl", "여", "여자", "여성", "아주머니"):
        return "female"
    return ""


def _norm_age(v) -> Optional[int]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v) if v > 0 else None
    s = str(v or "").strip()
    if not s:
        return None
    m = re.search(r"(\d{1,2})", s)
    if not m:
        return None
    n = int(m.group(1))
    low = s.lower()
    if ("대" in s or low.endswith("s")) and n < 10:
        n *= 10
    return n if 0 < n < 120 else None


def _character_specs(job: dict) -> List[Tuple[str, dict]]:
    """job 의 캐릭터 스펙 후보 [(id, spec)] — default 먼저."""
    out: List[Tuple[str, dict]] = []
    ch = job.get("character")
    if isinstance(ch, dict) and ch:
        out.append(("default", ch))
    chars = job.get("characters")
    if isinstance(chars, dict):
        for cid, spec in chars.items():
            if isinstance(spec, dict):
                out.append((str(cid), spec))
    elif isinstance(chars, list):
        for spec in chars:
            if isinstance(spec, dict):
                out.append((str(spec.get("id") or "char"), spec))
    return out


def hero_profile(job: dict) -> dict:
    """job 메타에서 주인공 프로필을 뽑아 정규화한다.

    우선순위: job["hero_profile"]/["hero_meta"] > job["hero_gen"] dict > 주인공 표시된 캐릭터
    스펙(`hero:true`/`role:"hero"`) > 첫 캐릭터 스펙(나이 등 메타가 있을 때).
    """
    job = job if isinstance(job, dict) else {}
    raw: dict = {}
    hero_char_id = "default"
    # 1) 캐릭터 스펙에서 메타가 있는 항목 찾기
    cands = _character_specs(job)
    picked: Optional[Tuple[str, dict]] = None
    for cid, spec in cands:
        role = str(spec.get("role") or spec.get("배역") or "").strip().lower()
        if spec.get("hero") is True or role in ("hero", "main", "lead", "주인공", "주연"):
            picked = (cid, spec)
            break
    if picked is None:
        for cid, spec in cands:
            if any(str(spec.get(k) or "").strip() for k in PROFILE_KEYS):
                picked = (cid, spec)
                break
    if picked is not None:
        hero_char_id, spec = picked
        raw.update({k: v for k, v in spec.items() if k in PROFILE_KEYS and v not in (None, "")})
    # 2) job 최상위 명시 메타가 이긴다
    for key in ("hero_profile", "hero_meta", "hero_gen_profile"):
        if isinstance(job.get(key), dict):
            raw.update({k: v for k, v in job[key].items() if k in PROFILE_KEYS and v not in (None, "")})
    hg = job.get("hero_gen")
    if isinstance(hg, dict):
        raw.update({k: v for k, v in hg.items() if k in PROFILE_KEYS and v not in (None, "")})
    hobj = job.get("hero")
    if isinstance(hobj, dict):
        raw.update({k: v for k, v in hobj.items() if k in PROFILE_KEYS and v not in (None, "")})
    prof = {
        "age": _norm_age(raw.get("age") or raw.get("나이")),
        "gender": _norm_gender(raw.get("gender") or raw.get("sex") or raw.get("성별")),
        "hair": str(raw.get("hair") or raw.get("hairstyle") or raw.get("hair_style") or "").strip(),
        "outfit": str(raw.get("outfit") or raw.get("clothes") or raw.get("clothing") or "").strip(),
        "job": str(raw.get("job") or raw.get("job_title") or raw.get("occupation")
                   or raw.get("profession") or "").strip(),
        "description": str(raw.get("character_desc") or raw.get("description") or "").strip(),
        "hero_char_id": hero_char_id,
    }
    return prof


def profile_ready(prof: dict) -> bool:
    return bool(prof.get("age") and (prof.get("gender") or prof.get("hair")
                                     or prof.get("outfit") or prof.get("job")))


def hero_gen_enabled(job: dict) -> bool:
    """이 job 이 주인공 자동 생성/화풍 게이트 대상인가."""
    if not isinstance(job, dict):
        return False
    if job.get("hero_gen") is False:
        return False
    if str(job.get("hero_image") or job.get("hero_candidate") or "").strip():
        return True                       # 후보 이미지를 직접 넘김 → 화풍 검수만
    if isinstance(job.get("hero_gen"), dict):
        hg = job["hero_gen"]
        if hg.get("enabled") is False:
            return False
        if any(k in hg for k in ("image", "candidate", "image_path")) or any(
                str(hg.get(k) or "").strip() for k in GEN_TRIGGER_KEYS):
            return True
    if job.get("hero_gen") is True:
        return True
    hp = job.get("hero_profile")
    if isinstance(hp, dict) and any(str(hp.get(k) or "").strip() for k in GEN_TRIGGER_KEYS):
        return True
    for _cid, spec in _character_specs(job):
        if any(str(spec.get(k) or "").strip() for k in GEN_TRIGGER_KEYS):
            return True
    return False


def provided_candidate(job: dict) -> Optional[Path]:
    """job 이 직접 준 후보 주인공 이미지 경로."""
    cands = []
    for key in ("hero_image", "hero_candidate", "hero_image_path"):
        if str(job.get(key) or "").strip():
            cands.append(str(job[key]))
    for holder in (job.get("hero_gen"), job.get("hero"), job.get("hero_profile")):
        if isinstance(holder, dict):
            for key in ("image", "candidate", "image_path", "path"):
                if str(holder.get(key) or "").strip():
                    cands.append(str(holder[key]))
    for c in cands:
        s = c[7:] if c.startswith("file://") else c
        p = Path(s).expanduser()
        if p.exists() and p.is_file():
            return p
    return None


# ════════════════════════════════════════════════════════════════════════
# 3. 프롬프트
# ════════════════════════════════════════════════════════════════════════
def _age_face_clause(age: Optional[int]) -> str:
    if age is None:
        return YOUNG_FACE
    if age < 40:
        return YOUNG_FACE
    if age < 50:
        return AGE_FACE[40]
    if age < 60:
        return AGE_FACE[50]
    return AGE_FACE[60]


def age_rule_text(age: Optional[int]) -> str:
    """검수 프롬프트에 넣는 연령 주름 규칙 문장."""
    if age is None:
        return "age not specified — judge wrinkles like the references"
    if age < 40:
        return (f"age {age} (20-30s): the forehead MUST have ZERO wrinkle lines — blank smooth pure "
                "white forehead; only short simple under-eye lines allowed")
    if age < 50:
        return (f"age {age} (40s): only TWO SHALLOW broken forehead lines, light under-eye lines "
                "and faint cheek folds; no deep creases")
    if age < 60:
        return (f"age {age} (50s): deep chunky forehead wrinkle lines, heavy eye bags/under-eye "
                "wrinkles, deep nasolabial folds, a few grey strands")
    return (f"age {age} (60+): deep forehead wrinkles, heavy eye bags, deep cheek/neck folds, "
            "grey/white hair")


def build_hero_prompt(prof: dict, feedback: Optional[List[str]] = None) -> str:
    """프로필 → 정통 워잭(마지 원본) 대조 생성 프롬프트."""
    age = prof.get("age")
    gender = prof.get("gender") or "male"
    who = GENDER_EN.get(gender, "man")
    age_txt = f"{age}-year-old Korean {who}" if age else f"Korean {who}"
    hair = prof.get("hair")
    outfit = prof.get("outfit")
    job = prof.get("job")
    desc = prof.get("description")
    parts = [f"Character: a {age_txt}"]
    if hair:
        parts.append(f"with {hair} hairstyle")
    if outfit:
        parts.append(f"wearing {outfit}")
    if job and len(job) > 1 and job not in ("?", "-", "없음", "none"):
        parts.append(f"({job})")
    if desc:
        parts.append(f"— {desc}")
    body = " ".join(parts) + ", deadpan neutral expression."
    clauses = [body]
    if gender == "female":
        clauses.append(FEMALE)
    clauses.append(_age_face_clause(age))
    if feedback:
        fb = "; ".join(str(x) for x in feedback if str(x).strip())[:600]
        clauses.append(
            "CRITICAL — the previous attempt was REJECTED for: " + fb +
            ". You MUST fix every one of these: thick uneven wobbly MS-Paint black lines (not smooth), "
            "flat crude Wojak eyes with plain black blob pupils (no anime/shojo eyes, no iris, no "
            "eyelashes, no highlights), a BLANK WHITE EAR with ZERO inner-ear lines, pure flat "
            "#FFFFFF white skin with NO shading, and the exact age wrinkle rule given above."
        )
    return " ".join(clauses) + " " + STYLE_COMMON


# ════════════════════════════════════════════════════════════════════════
# 4. 생성
# ════════════════════════════════════════════════════════════════════════
def _run_gen_cmd(prompt: str, ref: Path, out: Path, timeout: int = 300) -> Tuple[bool, str]:
    """XGB_HERO_GEN_CMD 훅 — {prompt} {prompt_file} {ref} {out} 치환."""
    hook = os.environ.get("XGB_HERO_GEN_CMD", "").strip()
    if not hook:
        return False, "no hook"
    pfile = out.parent / (out.stem + ".prompt.txt")
    pfile.parent.mkdir(parents=True, exist_ok=True)
    pfile.write_text(prompt, encoding="utf-8")
    cmd = (hook.replace("{prompt_file}", str(pfile)).replace("{ref}", str(ref))
               .replace("{out}", str(out)).replace("{prompt}", prompt.replace('"', "'")))
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        return False, f"hook {type(e).__name__}: {e}"
    if out.exists() and out.stat().st_size > 5000:
        return True, ""
    return False, f"hook rc={r.returncode} {(r.stderr or r.stdout or '')[:200]}"


def _generate_gemini_image(prompt: str, ref: Path, out: Path, timeout: int = 150,
                           log=None) -> Tuple[bool, str, str]:
    """Gemini 이미지 REST — 무료 티어 429 면 모델당 키를 몇 개만 시도하고 빨리 실패한다."""
    try:
        mime, b64 = _img_b64(ref, max_side=1024)
    except Exception as e:  # noqa: BLE001
        return False, f"레퍼런스 읽기 실패: {e}", ""
    payload = {
        "contents": [{"parts": [{"text": prompt},
                                {"inline_data": {"mime_type": mime, "data": b64}}]}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    keys = gemini_keys()
    if not keys:
        return False, "Gemini 키 없음", ""
    last = ""
    n_try = 0
    for model in IMAGE_MODELS:
        quota_hits = 0
        for idx, key in enumerate(keys, 1):
            if n_try >= max(6, len(keys)):
                break
            n_try += 1
            url = f"{GEMINI_API}/{model}:generateContent?key={key}"
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json",
                                                  "User-Agent": f"xgoback_hero_gen/{VERSION}"},
                                         method="POST")
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    data = json.loads(r.read().decode("utf-8", "replace"))
                raw = _response_image_bytes(data)
                if raw and len(raw) > 2000:
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(raw)
                    if log:
                        log(f"[hero] 이미지 생성 성공 — {model} key#{idx}")
                    return True, "", model
                last = f"{model}: 응답에 이미지 없음"
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", "ignore")[:200]
                except Exception:  # noqa: BLE001
                    pass
                last = f"{model} HTTP {e.code} {body[:120]}"
                if e.code == 429:
                    quota_hits += 1
                    if quota_hits >= 3:      # 무료 티어 일일 쿼터 — 키 더 돌려도 같다
                        break
                    continue
                if e.code in (400, 404):
                    break
                continue
            except Exception as e:  # noqa: BLE001
                last = f"{model} {type(e).__name__}: {str(e)[:120]}"
        if log:
            log(f"[hero] 이미지 모델 {model} 실패 — {last}")
    return False, last or "이미지 생성 실패", ""


def generate_hero_image(prompt: str, out: Path, ref: Optional[Path] = None,
                        log=None) -> dict:
    """후보 주인공 1장 생성 — 훅(XGB_HERO_GEN_CMD) → `images` CLI → Gemini 이미지 REST."""
    ref = ref or style_ref_path()
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if ref is None or not ref.exists():
        return {"ok": False, "backend": "", "model": "", "path": str(out),
                "error": "고정 레퍼런스(마지 원본 maji_ref_3.jpg) 없음"}
    # 1) XGB_HERO_GEN_CMD 훅
    if os.environ.get("XGB_HERO_GEN_CMD", "").strip():
        ok, err = _run_gen_cmd(prompt, ref, out)
        if ok:
            if log:
                log(f"[hero] 생성 완료(XGB_HERO_GEN_CMD 훅) → {out}")
            return {"ok": True, "backend": "hook", "model": "", "path": str(out), "error": ""}
        if log:
            log(f"[hero] XGB_HERO_GEN_CMD 훅 실패: {err[:160]}")
    # 2) images CLI (워크스페이스 전용 — 태블릿에는 없음)
    exe = shutil.which("images")
    if exe:
        try:
            r = subprocess.run([exe, prompt, "--edit", str(ref), "--out", str(out)],
                               capture_output=True, text=True, timeout=300)
            if out.exists() and out.stat().st_size > 5000:
                if log:
                    log(f"[hero] 생성 완료(images CLI) → {out}")
                return {"ok": True, "backend": "images", "model": "", "path": str(out), "error": ""}
            if log:
                log(f"[hero] images CLI 실패: {(r.stderr or r.stdout or '')[:160]}")
        except Exception as e:  # noqa: BLE001
            if log:
                log(f"[hero] images CLI 오류: {type(e).__name__}: {e}")
    # 3) Gemini 이미지 REST
    ok, err, model = _generate_gemini_image(prompt, ref, out, log=log)
    if ok:
        return {"ok": True, "backend": "gemini_image", "model": model, "path": str(out), "error": ""}
    return {"ok": False, "backend": "gemini_image", "model": "", "path": str(out),
            "error": f"생성 백엔드 없음/실패 — images CLI 없음·Gemini 이미지 실패({err[:200]})"}


# ════════════════════════════════════════════════════════════════════════
# 5. 화풍 비교 시트 + Gemini 비전 게이트
# ════════════════════════════════════════════════════════════════════════
def _font(size: int):
    for p in FONT_CANDIDATES:
        try:
            if p.exists():
                return ImageFont.truetype(str(p), size)
        except Exception:  # noqa: BLE001
            continue
    try:
        return ImageFont.load_default()
    except Exception:  # noqa: BLE001
        return None


def build_style_sheet(candidate: Path, ref: Optional[Path], out_sheet: Path,
                      prof: Optional[dict] = None) -> Path:
    """마지 원본(위) + 후보 주인공(아래) 비교 시트 — Gemini 비전이 나란히 대조한다."""
    ref = ref or style_ref_path()
    if ref is None:
        raise FileNotFoundError("고정 레퍼런스(마지 원본 maji_ref_3.jpg)가 없습니다")
    W = 1200
    pad = 16
    bar = 46
    with Image.open(ref) as r0:
        r0 = r0.convert("RGB")
        rw = W - pad * 2
        rh = max(1, int(r0.height * rw / max(1, r0.width)))
        r_img = r0.resize((rw, rh), Image.Resampling.LANCZOS)
    with Image.open(candidate) as c0:
        c0 = c0.convert("RGB")
        ch_h = 620
        ch_w = max(1, int(c0.width * ch_h / max(1, c0.height)))
        if ch_w > W - pad * 2:
            ch_w = W - pad * 2
            ch_h = max(1, int(c0.height * ch_w / max(1, c0.width)))
        c_img = c0.resize((ch_w, ch_h), Image.Resampling.LANCZOS)
    H = bar + rh + pad + bar + ch_h + pad
    sheet = Image.new("RGB", (W, H), (245, 245, 245))
    d = ImageDraw.Draw(sheet)
    f = _font(26)
    y = 0
    d.rectangle((0, y, W, y + bar), fill=(20, 20, 20))
    if f:
        d.text((pad, y + 9), "REFERENCE — 3 correct panels (ONLY allowed style)", fill=(255, 255, 255), font=f)
    y += bar
    sheet.paste(r_img, (pad, y))
    y += rh + pad
    d.rectangle((0, y, W, y + bar), fill=(20, 20, 20))
    age = (prof or {}).get("age")
    if f:
        d.text((pad, y + 9), f"CANDIDATE hero to APPROVE or REJECT (age {age if age is not None else '?'})",
               fill=(255, 255, 255), font=f)
    y += bar
    sheet.paste(c_img, ((W - ch_w) // 2, y))
    out_sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_sheet, "JPEG", quality=88)
    return out_sheet


STYLE_RUBRIC_PROMPT = """You are a strict art-style QA gate for a Korean Wojak meme-style longform video series.
The image has TWO sections:
- TOP: 3 REFERENCE panels — the ONLY allowed drawing style (clumsy MS-Paint hand-drawn Wojak meme).
- BOTTOM: ONE CANDIDATE hero image to APPROVE or REJECT.

The candidate MUST match the reference drawing style. REJECT (pass=false) only for a CLEAR violation of one of these:
1. EYES_ANIME — clearly anime/shojo eyes (iris ring, sparkle highlights, big glossy eyes, eyelashes, eye makeup). Must be flat crude Wojak eyes with thick black outlines and plain solid black blob pupils.
2. LINE_WEBTOON — clearly smooth clean digital/vector linework (uniform thin strokes, clean anti-aliased curves), sharp V-line pointy chin, or a handsome/pretty beautified face. Must be thick, uneven, wobbly hand-drawn MS-Paint-like black outlines like the 3 references.
3. EAR_INNER — visible inner-ear lines/detail. The ear must be a blank white bump with ZERO inner lines.
4. SKIN_NOT_WHITE — skin has grey shading, gradients, shadows or blush, or is not flat white. Must be pure flat white #FFFFFF skin.
5. AGE_RULE — wrinkles clearly do not match: {age_rule}.
6. OTHER — text, watermark, extra characters/faces, photorealistic rendering, or an anime character.

Calibration (important): the reference is intentionally crude MS-Paint art. A candidate that uses the same thick wobbly hand-drawn lines, flat white skin, crude Wojak eyes with solid black blob pupils, blank white ear and flat unshaded colors PASSES — even if proportions, hair or outfit differ from the references. Do not fail for minor stylistic differences or for ugliness; only fail a clear style break listed above.
Return ONLY JSON (no markdown):
{{"pass": true|false, "checks": {{"eyes": "pass|fail", "line": "pass|fail", "ear": "pass|fail", "skin": "pass|fail", "age": "pass|fail"}}, "violations": ["EYES_ANIME", "..."], "feedback": "1-2 sentences telling the image generator exactly what to fix; empty if pass"}}"""


def check_hero_style_gemini(candidate: Path, ref: Optional[Path] = None,
                            prof: Optional[dict] = None, out_sheet: Optional[Path] = None,
                            models: Optional[List[str]] = None, log=None) -> dict:
    """마지 원본과 후보 주인공을 나란히 붙여 Gemini 비전으로 화풍을 대조한다.

    반환: {"verdict": "PASS"|"FAIL", "available": bool, "violations": [...], "checks": {...},
           "feedback": str, "model": str, "sheet": str, "candidate": str, "note": str}
    · 어떤 기준이든 어긋나면 FAIL.
    · 비전 API 를 하나도 못 부르면 FAIL(hero_style_unavailable) — 확인 없는 PASS 금지.
    """
    prof = prof or {}
    cand = Path(candidate)
    ref = ref or style_ref_path()
    res: dict = {"verdict": "FAIL", "available": False, "violations": [], "checks": {},
                 "feedback": "", "model": "", "sheet": "", "candidate": str(cand),
                 "note": "", "violation_details": []}
    if not cand.exists():
        res["note"] = f"hero_style_unavailable: 후보 이미지 없음 {cand}"
        return res
    if ref is None or not Path(ref).exists():
        res["note"] = "hero_style_unavailable: 고정 레퍼런스(마지 원본) 없음"
        return res
    sheet = Path(out_sheet) if out_sheet else (cand.parent / (cand.stem + "_style_sheet.jpg"))
    try:
        build_style_sheet(cand, Path(ref), sheet, prof)
        res["sheet"] = str(sheet)
    except Exception as e:  # noqa: BLE001
        res["note"] = f"hero_style_unavailable: 비교 시트 생성 실패 {type(e).__name__}: {e}"
        return res
    try:
        mime, b64 = _img_b64(sheet, max_side=1400)
    except Exception as e:  # noqa: BLE001
        res["note"] = f"hero_style_unavailable: 시트 인코딩 실패 {e}"
        return res
    prompt = STYLE_RUBRIC_PROMPT.format(age_rule=age_rule_text(prof.get("age")))
    payload = {
        "contents": [{"parts": [{"text": prompt},
                                {"inline_data": {"mime_type": mime, "data": b64}}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
    }
    errs = []
    used_model = ""
    got = None
    for model in (models or VISION_MODELS):
        data, err, _kl = _gemini_call(model, payload, timeout=120, max_keys=3, log=log)
        if data is None:
            errs.append(err)
            continue
        txt = _response_text(data)
        obj = _extract_json(txt)
        if obj is None:
            errs.append(f"{model}: JSON 응답 아님 {txt[:100]}")
            continue
        got = obj
        used_model = model
        break
    if got is None:
        res["note"] = "hero_style_unavailable: " + " | ".join(errs[-3:])[:400]
        return res
    checks = got.get("checks") if isinstance(got.get("checks"), dict) else {}
    violations = got.get("violations") if isinstance(got.get("violations"), list) else []
    violations = [str(v) for v in violations if str(v).strip()]
    # 체크 항목 중 하나라도 fail 이면 위반으로 본다(모델이 violations 를 비워도)
    for k, v in checks.items():
        if str(v).strip().lower() in ("fail", "false", "no"):
            if k.upper() not in [x.upper() for x in violations]:
                violations.append(str(k).upper())
    passed = bool(got.get("pass", False)) and not violations
    res.update({
        "verdict": "PASS" if passed else "FAIL",
        "available": True,
        "violations": violations,
        "checks": checks,
        "feedback": str(got.get("feedback") or "").strip(),
        "model": used_model,
        "note": "PASS" if passed else f"FAIL — {', '.join(violations) or 'style mismatch'}",
    })
    if log:
        log(f"[hero] 화풍 검수 {res['verdict']} ({used_model})"
            + (f" 위반={violations}" if violations else "")
            + (f" · {res['feedback'][:120]}" if res["feedback"] else ""))
    return res


# ════════════════════════════════════════════════════════════════════════
# 6. 게이트 실행 · job 반영
# ════════════════════════════════════════════════════════════════════════
def _md5(path: Path) -> str:
    try:
        return hashlib.md5(path.read_bytes()).hexdigest()
    except Exception:  # noqa: BLE001
        return ""


def run_hero_gate(job: dict, out_dir: Path, max_attempts: int = 3,
                  log=None) -> dict:
    """주인공 생성 → 화풍 검수 → FAIL 이면 피드백 재생성(총 max_attempts 회) → 최종 판정.

    · out_dir/hero_style_qa.json 저장 (성공·실패 모두).
    · 성공 시 out_dir/hero_gen/hero.png 에 최종 후보를 복사하고 경로를 반환값에 넣는다.
    · 반환: {"verdict":"PASS"|"FAIL", "reason": ""|"HERO_STYLE_FAIL", "hero_image": str,
             "hero_char_id": str, "profile": {...}, "attempts": [...], "qa_path": str, ...}
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    prof = hero_profile(job)
    qa_path = out_dir / "hero_style_qa.json"
    gen_dir = out_dir / "hero_gen"
    gen_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "tool": "xgoback_hero_gen",
        "version": VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime()),
        "title": job.get("title", ""),
        "profile": prof,
        "ref": str(style_ref_path() or ""),
        "ref_md5": _md5(style_ref_path()) if style_ref_path() else "",
        "attempts": [],
        "verdict": "FAIL",
        "reason": "",
        "hero_image": "",
        "hero_char_id": prof.get("hero_char_id") or "default",
        "qa_path": str(qa_path),
    }
    if not profile_ready(prof):
        report["reason"] = "HERO_STYLE_FAIL"
        report["note"] = ("프로필 메타 부족 — age 와 gender(또는 hair/outfit/job) 중 "
                          "하나 이상이 job/캐릭터 메타에 있어야 자동 생성합니다")
        _write_qa(qa_path, report)
        if log:
            log(f"[hero] ❌ {report['note']}")
        return report

    cand = provided_candidate(job)
    sheet = gen_dir / "hero_style_compare.jpg"
    feedback: List[str] = []
    final_image: Optional[Path] = None
    for attempt in range(1, max_attempts + 1):
        rec: dict = {"attempt": attempt, "started_at": time.strftime("%H:%M:%S")}
        if cand is not None and attempt == 1:
            img_path = cand
            rec["source"] = "provided"
            rec["generate"] = {"ok": True, "backend": "provided", "model": "", "path": str(cand)}
        else:
            prompt = build_hero_prompt(prof, feedback or None)
            img_path = gen_dir / f"hero_attempt{attempt}.png"
            rec["prompt"] = prompt
            rec["source"] = "generated"
            gr = generate_hero_image(prompt, img_path, log=log)
            rec["generate"] = gr
            rec["image_md5"] = _md5(img_path) if gr.get("ok") else ""
            if not gr.get("ok"):
                rec["check"] = {"verdict": "FAIL", "available": False,
                                "note": f"hero_style_unavailable: 생성 실패 — {gr.get('error', '')[:200]}"}
                report["attempts"].append(rec)
                if log:
                    log(f"[hero] 시도 {attempt}/{max_attempts} 생성 실패: {gr.get('error', '')[:200]}")
                # 생성 백엔드가 없으면(무료 티어 이미지 쿼터 429 등) 재시도해도 같다 — 바로 중단
                break
        chk = check_hero_style_gemini(img_path, prof=prof, out_sheet=sheet, log=log)
        rec["check"] = chk
        if img_path.exists():
            rec["image_md5"] = rec.get("image_md5") or _md5(img_path)
        report["attempts"].append(rec)
        if chk.get("verdict") == "PASS":
            final_image = img_path
            break
        # 다음 시도 프롬프트 보강 재료
        fb = list(chk.get("violations") or [])
        if chk.get("feedback"):
            fb.append(chk["feedback"])
        if not fb and chk.get("note"):
            fb.append(chk["note"])
        feedback = fb
        if log:
            log(f"[hero] 시도 {attempt}/{max_attempts} 화풍 FAIL — {', '.join(str(x) for x in fb)[:200]}")
        if cand is not None and attempt == 1:
            # 후보 이미지가 FAIL 이면 재생성 시도로 넘어간다(생성 백엔드가 있을 때만)
            if not (shutil.which("images") or os.environ.get("XGB_HERO_GEN_CMD", "").strip() or gemini_keys()):
                break

    if final_image is not None:
        hero_raw = gen_dir / "hero_raw.png"
        try:
            shutil.copyfile(final_image, hero_raw)
        except Exception:  # noqa: BLE001
            hero_raw = final_image
        # 프리셋 base 와 같은 RGBA 컷아웃(배경 투명) — 실패하면 원본 그대로
        hero_cut = gen_dir / "hero.png"
        hero_use = hero_cut if cutout_hero_rgba(Path(hero_raw), hero_cut, log=log) else Path(hero_raw)
        report.update({
            "verdict": "PASS", "reason": "", "hero_image": str(hero_use),
            "hero_raw": str(hero_raw),
            "hero_image_md5": _md5(hero_use),
            "source_image": str(final_image),
            "sheet": str(sheet) if sheet.exists() else "",
        })
        if log:
            log(f"[hero] ✅ HERO_STYLE PASS — {hero_use}")
    else:
        last_chk = {}
        for _a in reversed(report["attempts"]):
            _c = _a.get("check") or {}
            if _c.get("available"):
                last_chk = _c
                break
        if not last_chk and report["attempts"]:
            last_chk = report["attempts"][-1].get("check") or {}
        report.update({
            "verdict": "FAIL",
            "reason": "HERO_STYLE_FAIL",
            "violations": last_chk.get("violations") or [],
            "feedback": last_chk.get("feedback") or "",
            "note": last_chk.get("note") or "",
            "sheet": str(sheet) if sheet.exists() else "",
        })
        if log:
            log(f"[hero] ❌ HERO_STYLE_FAIL — {report.get('note', '')[:200]}")
    _write_qa(qa_path, report)
    return report


def cutout_hero_rgba(src: Path, dst: Path, size: Tuple[int, int] = (864, 1152),
                     log=None) -> bool:
    """생성 원본(연회색 단색 배경)을 864×1152 RGBA 컷아웃으로 — 프리셋 base 와 같은 규격(배경 투명).

    PIL 만 쓴다(numpy 불필요). 배경색은 네 모서리 평균으로 추정하고, 채널 최대 차이 <= 18 이면
    투명 처리한다. 흰 피부(#FFFFFF)는 배경(#E3E8EC)과 차이 ~41 이라 안전하게 남는다.
    · 배경 추정값이 너무 어둡거나 순백(min>240)이면 — 피부까지 지워질 위험 — 컷아웃을 건너뛴다.
    """
    try:
        with Image.open(src) as im0:
            im = im0.convert("RGB")
        # 이미 알파가 있는 그림은 그대로 복사
        with Image.open(src) as chk:
            if "A" in chk.getbands():
                dst.parent.mkdir(parents=True, exist_ok=True)
                Image.open(src).convert("RGBA").resize(size, Image.Resampling.LANCZOS).save(dst)
                return True
        if im.size != size:
            im = im.resize(size, Image.Resampling.LANCZOS)
        w, h = im.size
        # 배경색 추정 — 네 모서리 대신 가장자리 전체에서 '연회색' 픽셀만 모아 중앙값
        # (어깨·옷이 아래 모서리까지 닿는 구도가 많아 모서리 평균은 옷 색이 섞인다)
        border = [im.getpixel((x, y)) for x in range(0, w, 7) for y in (0, h - 1)]
        border += [im.getpixel((x, y)) for x in (0, w - 1) for y in range(0, h, 7)]
        grays = [q for q in border if min(q) >= 195 and (max(q) - min(q)) <= 14]
        if len(grays) < max(8, int(len(border) * 0.15)):
            if log:
                log("[hero] 컷아웃 생략 — 가장자리에 연회색 단색 배경이 없음(원본 배경 그대로 사용)")
            return False
        bg = tuple(sorted(q[i] for q in grays)[len(grays) // 2] for i in range(3))
        if min(bg) < 170 or min(bg) > 240:
            if log:
                log(f"[hero] 컷아웃 생략 — 배경색 {bg} 이 연회색 단색이 아님(원본 배경 그대로 사용)")
            return False
        diff = ImageChops.difference(im, Image.new("RGB", im.size, bg))
        r, g, b = diff.split()
        mx = ImageChops.lighter(ImageChops.lighter(r, g), b)
        alpha = mx.point(lambda v: 0 if v <= 18 else 255)
        rgba = im.convert("RGBA")
        rgba.putalpha(alpha)
        dst.parent.mkdir(parents=True, exist_ok=True)
        rgba.save(dst)
        try:
            tr = sum(1 for v in alpha.resize((120, 160)).getdata() if v == 0) / float(120 * 160)
        except Exception:  # noqa: BLE001
            tr = 0.0
        if tr > 0.92:
            if log:
                log(f"[hero] ⚠ 컷아웃 배경 비율 {tr:.0%} — 과다 제거 의심, 원본 유지")
            return False
        return dst.exists() and dst.stat().st_size > 5000
    except Exception as e:  # noqa: BLE001
        if log:
            log(f"[hero] 컷아웃 실패: {type(e).__name__}: {e}")
        return False


def _write_qa(qa_path: Path, report: dict) -> None:
    try:
        qa_path.parent.mkdir(parents=True, exist_ok=True)
        qa_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def apply_hero_to_job(job: dict, report: dict) -> dict:
    """PASS 한 주인공 1장을 job 기본 캐릭터의 base 프레임으로 끼운다.

    · 프리셋의 표정·리깅 프레임은 다른 캐릭터 그림이라 쓰지 않는다(새 주인공 단일 1장).
    · 배치(scale/side/x_ratio/bottom_ratio/flip)는 기존 캐릭터 스펙 값을 그대로 물려준다.
    """
    hero = str(report.get("hero_image") or "").strip()
    if not hero:
        return job
    cid = str(report.get("hero_char_id") or "default")
    job = dict(job)
    if cid == "default":
        old = dict(job.get("character") or {}) if isinstance(job.get("character"), dict) else {}
        spec = {k: old[k] for k in ("side", "scale", "x_ratio", "bottom_ratio", "flip")
                if old.get(k) is not None}
        old_preset = str(old.get("preset") or "").strip()
        if old_preset:
            spec["generated_from_preset"] = old_preset
        spec["frames"] = {"base": hero}
        spec["hero_generated"] = True
        job["character"] = spec
    else:
        chars = dict(job.get("characters") or {}) if isinstance(job.get("characters"), dict) else {}
        old = dict(chars.get(cid) or {})
        spec = {k: old[k] for k in ("side", "scale", "x_ratio", "bottom_ratio", "flip")
                if old.get(k) is not None}
        spec["frames"] = {"base": hero}
        spec["hero_generated"] = True
        chars[cid] = spec
        job["characters"] = chars
    return job


# ════════════════════════════════════════════════════════════════════════
# 7. CLI
# ════════════════════════════════════════════════════════════════════════
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="『엑스의 고백』 정통 워잭 주인공 생성 + 화풍 검수 게이트")
    ap.add_argument("--version", action="version", version=f"xgoback_hero_gen {VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="후보 이미지 화풍 검수(Gemini 비전)")
    c.add_argument("--candidate", required=True)
    c.add_argument("--ref", default="")
    c.add_argument("--age", type=str, default="")
    c.add_argument("--gender", default="")
    c.add_argument("--hair", default="")
    c.add_argument("--outfit", default="")
    c.add_argument("--job-title", default="")
    c.add_argument("--sheet", default="")
    c.add_argument("--json-out", default="")

    g = sub.add_parser("gen", help="프로필로 새 주인공 1장 생성 + 화풍 검수")
    g.add_argument("--age", required=True)
    g.add_argument("--gender", default="")
    g.add_argument("--hair", default="")
    g.add_argument("--outfit", default="")
    g.add_argument("--job-title", default="")
    g.add_argument("--out", required=True)
    g.add_argument("--qa", default="")

    a = ap.parse_args(argv)
    if a.cmd == "check":
        prof = {"age": _norm_age(a.age), "gender": _norm_gender(a.gender), "hair": a.hair,
                "outfit": a.outfit, "job": a.job_title}
        cand = Path(a.candidate).expanduser()
        ref = Path(a.ref).expanduser() if a.ref else None
        sheet = Path(a.sheet).expanduser() if a.sheet else (cand.parent / (cand.stem + "_style_sheet.jpg"))
        res = check_hero_style_gemini(cand, ref=ref, prof=prof, out_sheet=sheet,
                                       log=lambda m: print(m, flush=True))
        print(json.dumps(res, ensure_ascii=False, indent=1))
        if a.json_out:
            Path(a.json_out).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if res.get("verdict") == "PASS" else 2

    if a.cmd == "gen":
        prof = {"age": _norm_age(a.age), "gender": _norm_gender(a.gender), "hair": a.hair,
                "outfit": a.outfit, "job": a.job_title, "hero_char_id": "default"}
        out = Path(a.out).expanduser()
        prompt = build_hero_prompt(prof)
        gr = generate_hero_image(prompt, out, log=lambda m: print(m, flush=True))
        if not gr.get("ok"):
            print(json.dumps({"verdict": "FAIL", "reason": "HERO_GEN_UNAVAILABLE",
                              "generate": gr}, ensure_ascii=False))
            return 2
        sheet = out.parent / (out.stem + "_style_sheet.jpg")
        chk = check_hero_style_gemini(out, prof=prof, out_sheet=sheet,
                                      log=lambda m: print(m, flush=True))
        res = {"verdict": chk.get("verdict"), "reason": "" if chk.get("verdict") == "PASS" else "HERO_STYLE_FAIL",
               "profile": prof, "generate": gr, "check": chk}
        print(json.dumps(res, ensure_ascii=False, indent=1))
        if a.qa:
            Path(a.qa).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if chk.get("verdict") == "PASS" else 2
    return 3


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(3)
