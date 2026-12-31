#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""롱폼(16:9) 대본·자막 사전체크 + 완성 MP4 오디오 역전사 검수 (longform_qc)

`render_longform.py`(태블릿 8788 롱폼 엔진)를 **건드리지 않는 독립 모듈**이다.
job.json 만 읽고, 완성 MP4 는 오디오만 뽑아 무료 Groq Whisper 로 받아쓴다.
50~60장면짜리 5~10분 롱폼을 전제로 만들어졌다(쇼츠용 `shorts_qc.py` 의 롱폼 판).

사용법
  # 1) 렌더 전 검수 — 숫자 미변환 · 자막↔나레이션 자릿수 불일치 · 자막 2줄/폭 초과
  #    + 화면 자막 한글 숫자(사억·십팔만 원·아흔 대·열 달·천 원 …) 자동 차단(FAIL, v2.2.1)
  python3 longform_qc.py precheck --job longform_job.json
  python3 longform_qc.py precheck --job job.json --fix job.qc.json   # 숫자 변환본 저장
  python3 longform_qc.py precheck --job job.json --json --out report.json
  python3 longform_qc.py precheck --job job.json --allow-hangul-numbers  # 한글 숫자 검사 예외(기본 차단)

  # 2) 렌더 후 검수 — 5~10분 오디오를 청크로 나눠 역전사 → 장면별 대본·핵심 숫자 대조
  python3 longform_qc.py postcheck --mp4 out.mp4 --job longform_job.json
  python3 longform_qc.py postcheck --mp4 out.mp4 --job job.json --chunk-seconds 120
  python3 longform_qc.py postcheck --mp4 out.mp4 --job job.json --backend gemini
  POSTCHECK_BACKEND=groq python3 longform_qc.py postcheck --mp4 out.mp4 --job job.json   # 2.9.0

  # 3) 자체 점검 (60장면 샘플 · 1,500만 vs 천오백 회귀 · 자막 레이아웃 · 대조 로직)
  python3 longform_qc.py selftest

  # 보조: 숫자 → TTS 한글 수사
  python3 longform_qc.py ttsnum "1,500만 원"

설치 위치
  · PC 작업공간 : scripts/longform_qc.py
  · 태블릿      : ~/tablet-render/engine/longform_qc.py
      cd ~/tablet-render/engine && python3 longform_qc.py precheck --job ~/ep02/job_ep02e.json
      cd ~/tablet-render/engine && python3 longform_qc.py postcheck \
          --mp4 ~/ep02/out4/longform_final.mp4 --job ~/ep02/job_ep02e.json
  · Groq 키   : 환경변수 GROQ_API_KEY 또는 ~/.groq_key / downloads/api-backup/keys.json
  · Gemini 폴백: GEMINI_TTS_KEY 또는 keys.json 의 gemini 키
  · 리포트 기본 저장 위치: <longform_qc.py 폴더>/../reports/qc/  (태블릿은 ~/tablet-render/reports/qc)

롱폼 job 구조 (render_longform.py 기준)
  {
    "resolution": "1080p", "fps": 30, "title": "...", "voice": "ko-KR-Chirp3-HD-Algenib",
    "speed": 1.10, "subtitle": true, "sub_scale": 1.0, "font": "Pretendard-Bold.otf",
    "auto_tts_numbers": true,          // false 면 엔진이 숫자를 한글로 안 바꾼다
    "scenes": [
      {"text": "보증금 1,500만 원이나 올리라는데",   // ← 화면 자막(숫자 그대로)
       "tts_text": "보증금 천오백만 원이나 올리라는데",  // ← 음성(있으면 이걸 그대로 합성)
       "voice": "gemini:...:Aoede", "speed": 1.0, "speaker": "아내",
       "image": "...", "seconds": 4.5, "expression": "base", "kenburns": "in"},
      ...
    ]
  }
  · 음성 원문 우선순위: scenes[].tts_text → scenes[].say → scenes[].narration
    → (auto_tts_numbers 가 꺼져 있지 않으면) 엔진 변환(ko_num_to_tts) → scenes[].text
  · 서버(/render-longform·브리지)는 tts_text 칸을 걸러 낸다 → 그 경로로 렌더하면
    엔진이 text 를 스스로 변환한다. `--fix` 로 만든 tts_text 는 render_longform.py 를
    직접 부를 때만 반영되므로, 서버 경로에서는 precheck 결과를 대본(text) 수정에 쓴다.

종료 코드: 0 PASS · 1 WARN · 2 FAIL · 3 실행 오류
"""
from __future__ import annotations

import argparse
import base64
import difflib
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path

VERSION = "2.9.0-track2"
QC_DIR = Path(__file__).resolve().parent

# ── 2.9.0-track2 (2026-12-30) — 통합 마스터 대패치 트랙2 (B3 · E3 · E4) ─────────
#   B3: `_GROQ_COOLDOWN[(key_idx, model)]` — 429 = 300s · 401/403 = 3600s 쿨다운과
#       키/모델별 스킵 로테이션(turbo → large-v3 → Gemini 폴백). Gemini 폴백 루프에도
#       429 = 60~120s(기본 90s) 쿨다운. 전사 입력을 64k MP3 → **16k 모노 WAV** 정식 전환
#       (Groq '507만 원 → 57,000,000원' 류 오인식 방지).
#   E3: `normalize_asr_numbers()` — 천단위 쉼표·배율 앞 공백('4,500 만 원' → '4500만 원')
#       ·붙여쓴 배율('1억2000만 원') 정규화 후 숫자 대조. `POSTCHECK_BACKEND` 명시 옵션
#       (env·job['postcheck_backend']·CLI --backend) 정식 편입(auto|groq|gemini|faster-whisper).
#   E4: 동일 오디오 PCM md5 일치 시 `postcheck_cache/pcm_<md5>.json` 판정 재사용 +
#       청크별 ASR 디스크 캐시 `asr_cache/asr_<sha256>.json`(16k WAV 내용 해시 · 만료 · 무효조건).

# ── 2.8.0 (2026-12-30) — 롱폼 엔진 3대 재발방지 패치 (EP21 실측 기반) ─────────
#   ① `check_audio_edge_clicks` — 파형 경계 클릭 게이트(첫/끝 샘플 점프 · 5ms 급등 · DC).
#      precheck 는 원본 TTS WAV(엔진이 코사인 페이드+순수 0 패드로 보정하므로 WARN),
# ── 2.9.0-track2 안내: 후보정 캐시 기본 위치 `<POSTCHECK_CACHE_DIR or ~/tablet-render/cache/postcheck>`
#      (env `POSTCHECK_CACHE=off` · job `postcheck_cache: false` · CLI `--no-cache` 로 끌 수 있다).
#      ASR 캐시: `asr_cache/asr_<sha256>.json` · 기본 TTL 30일(`ASR_CACHE_TTL_DAYS`) — TTS/대본이
#      바뀌면 16k WAV 내용 해시가 달라져 자동 무효(미스). 판정 캐시 TTL 기본 14일
#      (`POSTCHECK_CACHE_TTL_DAYS`) · 대본(text/tts_text) 서명이 다르면 재사용하지 않는다.
#      postcheck 는 엔진이 조립 직후(narration.wav) 실측한 `_audio_edge_engine` 을 받아
#      보정 뒤 남은 클릭이 있으면 FAIL. `check_cast_loudness` — 화자별 활성 RMS(dBFS) 편차
#      게이트(주인공·내레이션 평균 vs 조연, 기본 ±2.0dB WARN · ±4.0dB FAIL).
#   ② `check_lipsync_gate` — Gate 3: 대사 컷이 char:"none" 통째 AI 컷인데 mouth_open/
#      eyes_closed 패치도 엔진 코드 입·눈도 0건이면 FAIL (job "allow_static_mouth": true 만 WARN).
#      실패 메시지에 정확한 컷 ID 목록과 해결법(parts/mouth_open 패치 추가)을 찍는다.
#   ③ `check_cast_ratio_gate` — 다인(투샷 이상) 컷 / 조연 비율 메타(cast_scale · cast_ratio_ref)
#      검증. 기준 누락 → WARN, 등록 기준(cast_ratio_ref JSON·presets/cast_ratio.json)이나
#      컷 간 비율과 충돌 → WARN(+안내). 별도 헬퍼 xgoback_auto/check_cast_ratio_gate.py 연동.
#
# ── 2.7.0 (2026-12-29) — 5인 피드백 패치: SCENE_LEAD 길이검산 · postcheck 제어/타임아웃 · 치명/경고 분리 \n#    · 요약 JSON · 음성 경계 끝단 RMS·번짐 검사 · scene_gap 기본 0.12 ──

# ── 2.6.0 (2026-12-26) — 8대 통합 패치: precheck 게이트 4종 + Groq 3키 Whisper 로테이션 ──
#   ① `check_tts_korean_gate` — xgoback_auto/tts_korean_gate.py 의 pre_tts_lint 직결
#      (고유어 수사+한자어 단위어 '열한 개월' · sub 개월↔tts 달 불일치 → FAIL · 모듈 없으면 내장 린트)
#   ② `check_bg_similarity` — 배경 돌려막기 차단(16×9 흑백 썸네일 MSE · 0토큰)
#      같은 배경 2~4컷 정상 재사용 허용 · 허용 초과 50%+ 또는 한 배경 50%+ → FAIL
#   ③ `check_style_gate` — xgoback_auto/wojak_style_gate.py 연동(모듈 있고 numpy 있을 때만 · 없으면 SKIP,
#      기본 WARN · strict_style_gate:true 면 FAIL)
#   ④ `check_bgm_policy` — 삭제된 외부 BGM·Lucky 7 지정 즉시 FAIL · AI BGM(ai_music_*) 전용 화이트리스트
#   ⑤ `find_groq_keys` — Groq 3키 풀(groq · groq_4forleaf_1 · groq_fforleaf_1) 자동 로테이션
#      (환경변수·파일 키 없으면 skip/warn · 키 하드코딩 없음) · transcribe_chunk 가 키별 재시도
#
# ── 2.5.0 (2026-12-24) — 오디오 끝부분 치직/클리핑·하드컷 자동 FAIL 게이트 ──────
#   2026-12-24 태희님 지시("신 끝날때 치직 치직 소리 나잖어", "노이즈 검사 엔진에 박아둬 무조건").
#   ① `check_audio_tail_noise` — 씬별 오디오 파일의 마지막 구간을 실측한다(항상 실행).
#      · CRITICAL(무조건 FAIL · exit 2 · Auto-Heal 로도 덮지 않음):
#          마지막 200ms `max|diff|` >= 0.80  OR  마지막 15ms peak >= 0.85  OR  마지막 50ms RMS >= 0.25
#      · HARD CUT(WARN · strict/job strict_tail_cut → FAIL):
#          마지막 2ms 평균|sample| >= 0.08  OR  끝 샘플 |a[-1]| >= 0.08 (페이드아웃 없는 절단)
#      · 전 컷 `qc_report.tail_noise` 에 rows(id·last10ms_pk·rms50·max_jump…) · detected 저장.
#   ② precheck·postcheck 에 연결(precheck 는 audio 플래그와 무관하게 실행 → verdict FAIL → exit 2).
#   ③ `tail_noise_fade_wav` — CRITICAL 이 아닌 하드컷에만 쓰는 18ms 코사인 페이드아웃 사본
#      (render_longform v1.9.9 가 사용 · 치직 노이즈는 페이드로 숨기지 않고 차단한다).
#   ④ CLI `python3 longform_qc.py tailnoise --job job.json | --dir <tts폴더>`.
#
# ── 2.3.0 (2026-12-23) — 2차 엔진 패치: 시각·배경·배역 하드 게이트 ────────────
#   ① `check_background_reuse` — 같은 장소 라벨(location/location_id/bg_group)을 공유하는
#      장면들이 서로 다른 배경 원본 파일(다른 md5/파일명)을 쓰면 WARN, job "strict_bg_reuse":true
#      면 FAIL. 같은 파일의 단순 크롭·줌·패닝(kenburns/camera) 변형은 같은 원본으로 본다.
#      문제 장소명과 서로 다른 파일 목록을 메시지에 남긴다(qc_report.json·qc_summary.html).
#   ② `check_voice_age_match` — 배역 메타(age·gender·role·voice/tts_preset)로 40대 이상
#      중년·노년 남성 배역에 여성·젊은 보이스가 배정된 경우를 잡는다(EP09 박 사장 재발 방지).
#      명백한 성별 역전·40대+에 젊은 보이스는 FAIL, 20~30대에 중후한 보이스 등은 WARN.
#      `blend_baeksutal` 은 주인공 전용 확정값이므로 오탐하지 않는다(기본 목소리 검사 제외).
#      대체 권장 보이스를 함께 출력한다.
#   ③ `visual_qa_gemini` — 렌더된 lipsync_qc.jpg(입 패치 확대 크롭 시트)·대표 컷 그리드를
#      Gemini 비전으로 1차 스크리닝(손·팔 개수 이상, 입 패치 붕뜸/이탈, 얼굴 중복/왜곡,
#      순정만화·웹툰풍 이질감). API 장애는 WARN(visual_qa_unavailable) — 조용한 PASS 금지.
#   ④ `find_gemini_keys` — GEMINI_TTS_KEY 1~30 풀(비전 호출용 · 2026-12-27 10→20 · 2026-12-28 20→30 확장).
#
# ── 2.2.2 (2026-12-23) ────────────────────────────────────────────────────
#   ① 자막 1줄 자동 분할 규칙(실제 화면 폭 기준) — 밑줄 자막은 2줄 스택 대신 1줄 cue 로
#      자동 분할해 순차 표시한다. precheck 는 1줄 cue 각각의 폭·넘침만 검사한다(sub_len 완화).
#   ② sub_cues(순차 1줄 자막 큐)를 화면 자막 검사 대상에 포함 — screen_texts_of·한글 숫자 게이트.
#   ③ 한글 숫자 게이트에 '번·번째·편·컷' 단위 추가('세 번' 미탐 보강).
#   ④ 표정 자동 매핑 검사(check_expressions) — cry→wail/despair 같은 안전 매핑표를 적용하고
#      매핑 후보조차 없으면 precheck FAIL(프리셋 보유 표정 목록 출력).
#   ⑤ postcheck 뒤 Gemini 2차 청취 판정(audio_qa_gemini) — 의심 컷·숫자 컷만 선별 검사.
#      API 한도/네트워크 장애로 못 부르면 조용한 PASS 대신 WARN(gemini_qa_unavailable).
#
# ── 2.2.1 (2026-12-22) ────────────────────────────────────────────────────
#   ① 화면 자막 한글 숫자 자동 차단 — precheck FAIL.
#      화면 자막 텍스트(scenes[].text / subtitle / sub_text)에 `사억`·`십팔만 원`·`오 퍼센트`·
#      `아흔 대`·`열 달`·`천 원` 같은 한글로 풀어 쓴 숫자가 남아 있으면 오류(`hangul_number`)로
#      판정해 렌더를 차단한다. tts_text·say·narration 은 TTS 입력문(한글 독음)이라 검사하지 않는다.
#      아라비아 숫자(4억 8천만 원·18만 원·90대·5%·3할·46살 등)와 일반 단어
#      (사람·만약·원래·오래·천천히·백지·십자가·하나도·팔짱·일부·사정 등)는 오탐하지 않는다.
#      예외: `--allow-hangul-numbers` 또는 job "allow_hangul_numbers": true (기본 차단).
#      같은 검사기가 render_longform.py v1.9.4 에도 들어간다(프리셋 여부와 무관하게 항상 실행).
#
# ── 2.2.0 (2026-12-18) ────────────────────────────────────────────────────
#   ① 무음 컷(대사 없는 연출용 무음 비트)을 `empty` 오류로 막지 않는다.
#      엔진 오토트림도 무음 컷은 건너뛴다(render_longform v1.9.1) — QC 가 반대로 막으면
#      정상 대본이 렌더 중단되는 모순이 생긴다. 일반 발화 컷의 빈 텍스트 검사는 그대로.
#      오디오 검사(끝무음 과다·컷 길이 패딩)도 무음 컷은 제외.
#   ② 입 패치(part) 카메라 정합 검사 `check_patch_camera` 신설 — 카메라 변환이 걸린 프레임
#      기준으로 패치 박스가 화면 밖으로 잘리는지·PNG 실제 크기와 w_ratio/h_ratio 가
#      맞는지·서로 다른 패치의 불투명 영역이 겹치는지(이중 페더 이음매)를 검사한다.
#   ③ `_audio_paths` 가 장면 인덱스를 같이 돌려준다(오디오 없는 장면이 있으면 scenes[i] 가
#      어긋나 엉뚱한 컷의 seconds 와 비교되던 버그 수정).

# ── 노션 `02` 지침서 스냅샷 (2026-12-14 엔진 강제 적용) ───────────────────────
#   ~/tablet-render/engine/NOTION_GUIDE_RULES.md 에 절대 6규칙 + 4편~ 공용 원칙 +
#   v3.0.0 + ⑥ + ⑦ v5 규정집을 박아 두고, precheck/gate 로그에 버전과 검사 항목을 찍는다.
GUIDE_RULES_FILE = QC_DIR / "NOTION_GUIDE_RULES.md"
GUIDE_VERSION_FALLBACK = "2026-12-14 (절대 6규칙 · 4편~ 공용 원칙 · v3.0.0 · ⑥ · ⑦ v5)"
GUIDE_CHECK_ITEMS = (
    "①순백피부", "②오열확정파츠", "③마네킹투샷금지", "④숫자노랑",
    "⑤오버레이시인성", "⑥TTS속도·발음", "v3파츠저장", "v5통째컷·군중",
    "자막2줄이내", "구도다양성",
)

# 자막 숫자 강조 토큰 — 아라비아 + 한글 수 표현(마흔둘·한 달·네 대·삼십 분)
#   엔진(render_longform·underline_subtitles)과 같은 모듈을 쓴다. 없으면 아라비아 전용으로 후퇴.
try:
    import guide_numhl as _NUMHL  # noqa: E402
    NUMHL_YELLOW_HEX = _NUMHL.SUB_NUM_YELLOW_HEX
except Exception:  # noqa: BLE001
    _NUMHL = None
    NUMHL_YELLOW_HEX = "#FFD400"

# ════════════════════════════════════════════════════════════════════════
# 1. 숫자 → 한글 수사 (TTS용 · shorts_qc.py 1.0.0 엔진 이식)
# ════════════════════════════════════════════════════════════════════════
DIGITS = ["영", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"]
DIGIT_VAL = {c: i for i, c in enumerate(DIGITS)}
SMALL_UNITS = [(1000, "천"), (100, "백"), (10, "십")]
BIG_UNITS = [(10 ** 12, "조"), (10 ** 8, "억"), (10 ** 4, "만")]
BIG_VAL = {"조": 10 ** 12, "억": 10 ** 8, "만": 10 ** 4}
SMALL_VAL = {"천": 1000, "백": 100, "십": 10}

NATIVE_ONES = ["", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉"]
NATIVE_TENS = {1: "열", 2: "스무", 3: "서른", 4: "마흔", 5: "쉰",
               6: "예순", 7: "일흔", 8: "여든", 9: "아흔"}
NATIVE_TENS_LINK = {1: "열", 2: "스물", 3: "서른", 4: "마흔", 5: "쉰",
                    6: "예순", 7: "일흔", 8: "여든", 9: "아흔"}
NATIVE_WORDS = {
    "스물": 20, "스무": 20, "서른": 30, "마흔": 40, "쉰": 50,
    "예순": 60, "일흔": 70, "여든": 80, "아흔": 90,
    "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9,
    "하나": 1, "둘": 2, "셋": 3, "넷": 4, "한": 1, "두": 2, "세": 3, "네": 4,
    "열": 10, "한두": 2, "두세": 3, "너덧": 4, "몇": 0,
}


def sino_group(g: int) -> str:
    """1~9999 한자어 읽기. 1000→천, 1200→천이백, 118→백십팔."""
    out = ""
    for base, name in SMALL_UNITS:
        d, g = divmod(g, base)
        if d:
            out += ("" if d == 1 else DIGITS[d]) + name
    if g:
        out += DIGITS[g]
    return out


def sino_int(n: int) -> str:
    """정수를 한자어 수사로. 0→영, 118→백십팔, 1200→천이백, 11800000→천백팔십만."""
    n = int(n)
    if n == 0:
        return "영"
    if n < 0:
        return "마이너스 " + sino_int(-n)
    parts = []
    rest = n
    for base, name in BIG_UNITS:
        if rest >= base:
            g, rest = divmod(rest, base)
            part = sino_group(g)
            if name == "만" and g == 1:
                part = ""          # 1만 → '만' (만 원)
            parts.append(part + name)
    if rest:
        parts.append(sino_group(rest))
    return " ".join(parts)


def native_int(n: int) -> str:
    """1~99 고유어 수사. 1→한, 10→열, 20→스무, 21→스물한, 65→예순다섯."""
    n = int(n)
    if n < 10:
        return NATIVE_ONES[n]
    if n < 100:
        t, r = divmod(n, 10)
        if r == 0:
            return NATIVE_TENS[t]
        return NATIVE_TENS_LINK[t] + NATIVE_ONES[r]
    return sino_int(n)


def read_decimal(s: str) -> str:
    """'3.5' → '삼 점 오', '0.8' → '영 점 팔'."""
    s = s.replace(",", "")
    if "." not in s:
        return sino_int(int(s)) if s.isdigit() else s
    ip, fp = s.split(".", 1)
    head = sino_int(int(ip)) if ip.isdigit() else ip
    tail = " ".join(DIGITS[int(c)] for c in fp if c.isdigit())
    return f"{head} 점 {tail}"


# 단위 사전 — (표기, 버킷, 고유어 수사 모드)
UNIT_TABLE = [
    ("퍼센트", "percent", "native"),
    ("%", "percent", "native"),
    ("달러", "money", "sino"),
    ("원", "money", "sino"),
    ("엔", "money", "sino"),
    ("유로", "money", "sino"),
    ("위안", "money", "sino"),
    ("개월", "time", "sino"),
    ("주일", "time", "sino"),
    ("달", "time", "native99"),
    ("시간", "time", "native99"),
    ("분", "time", "sino"),
    ("초", "time", "sino"),
    ("년", "time", "sino"),
    ("월", "time", "sino"),
    ("일", "time", "sino"),
    ("시", "time", "native99"),
    ("주년", "time", "sino"),
    ("주", "time", "sino"),
    ("명", "count", "native99"),
    ("살", "count", "native99"),
    ("세", "count", "native99"),
    ("개", "count", "native99"),
    ("대", "count", "native9"),
    ("마리", "count", "native99"),
    ("권", "count", "native99"),
    ("장", "count", "native99"),
    ("잔", "count", "native99"),
    ("병", "count", "native99"),
    ("곳", "count", "native99"),
    ("군데", "count", "native99"),
    ("가지", "count", "native99"),
    ("사람", "count", "native99"),
    ("벌", "count", "native99"),
    ("켤레", "count", "native99"),
    ("채", "count", "native99"),
    ("알", "count", "native99"),
    ("송이", "count", "native99"),
    ("조각", "count", "native99"),
    ("봉지", "count", "native99"),
    ("통", "count", "sino"),
    ("상자", "count", "sino"),
    ("배", "times", "sino"),
    ("위", "rank", "sino"),
    ("등", "rank", "sino"),
    ("층", "rank", "sino"),
    ("호", "rank", "sino"),
    ("점", "rank", "sino"),
    ("도", "rank", "sino"),
    ("회", "times", "sino"),
    ("km", "length", "sino"),
    ("kg", "weight", "sino"),
    ("cm", "length", "sino"),
    ("mm", "length", "sino"),
    ("ml", "volume", "sino"),
    ("L", "volume", "sino"),
    ("m", "length", "sino"),
    ("g", "weight", "sino"),
]
UNIT_LOOKUP = {u: (b, mode) for u, b, mode in UNIT_TABLE}
UNIT_ALT = "|".join(re.escape(u) for u, _, _ in sorted(UNIT_TABLE, key=lambda x: -len(x[0])))
UNIT_ALIASES = {"%": "퍼센트", "km": "킬로미터", "kg": "킬로그램", "cm": "센티미터",
                "mm": "밀리미터", "ml": "밀리리터", "L": "리터", "m": "미터", "g": "그램"}

_NUM = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_GROUP_SUFFIX = r"[조억만천백십]*"
# v2.9.0 (E3) — `1억2000만` 처럼 공백 없이 이어 붙인 배율 표기도 한 묶음으로 읽는다.
#   (배율 글자 바로 뒤에는 공백 없이 숫자가 이어질 수 있다 — 일반 숫자끼리는 기존처럼 공백 필요)
_GROUP_RE = re.compile(
    rf"(?<![A-Za-z0-9_])({_NUM}(?:\s*{_GROUP_SUFFIX})?"
    rf"(?:(?:\s+|(?<=[만억조천백십]))(?:{_NUM}(?:\s*{_GROUP_SUFFIX})?|{_GROUP_SUFFIX}))*)(?![A-Za-z0-9_])"
)

# v2.9.0 (E3) — Groq Whisper 전사 숫자 정규화 (천단위 쉼표 · 배율·단위 앞 공백)
#   Groq 이 `4,500 만 원` · `4500 만 원` · `1억 2000 만 원` · `1억2000만 원` 처럼 적어도
#   디스플레이(`4,500만 원`)와 같은 값으로 대조되게 한다.
#   (종전엔 '4,500 만 원' 이 45,010,000원 으로 오파싱되어 number_missing/extra 오탐이 났다.)
_UNIT_WORD_ALT = (
    r"(?:원|달러|엔|유로|위안|퍼센트|개월|시간|마리|가지|사람|켤레|송이|조각|봉지|상자|군데|주년|"
    r"미터|킬로미터|킬로그램|밀리미터|센티미터|밀리리터|리터|그램|톤|평|년|월|일|시|분|초|개|명|"
    r"살|세|대|권|장|잔|병|곳|벌|채|알|통|배|위|등|층|호|점|도|회|번|주|%)"
)
_MAG = r"(?:만|억|조|천|백|십)"


def normalize_asr_numbers(text: str) -> str:
    """ASR/전사 숫자의 표기 흔들림을 정규화한다 (값은 그대로, 표기만 정돈).

    · 천단위 쉼표 제거:               `4,500만 원`  → `4500만 원`
    · 숫자 ↔ 배율(만·억·조·천·백·십) 공백 제거: `4500 만 원` → `4500만 원`
    · 배율 뒤 숫자/배율 공백 제거:     `1억 2000 만 원` → `1억2000만 원`
    단, `만약`·`만들`·`천천히` 처럼 일반 단어의 첫 글자는 건드리지 않는다
    (배율 뒤가 끝·공백·숫자·배율·단위일 때만 붙인다).
    """
    t = str(text or "")
    if not t:
        return t
    t = re.sub(r"(?<=\d),(?=\d)", "", t)
    t = re.sub(
        rf"(?<=\d)\s+(?={_MAG}+(?=$|\s|\d|[만억조천백십]|{_UNIT_WORD_ALT}))", "", t)
    t = re.sub(r"(?<=[만억조천백십])\s+(?=\d)", "", t)
    t = re.sub(
        rf"(?<=[만억조천백십])\s+(?={_MAG}+(?=$|\s|\d|[만억조천백십]|{_UNIT_WORD_ALT}))", "", t)
    return t
# 한 묶음 안의 조각: '5천'(수+단위) 또는 '천만'(단위만, 앞 수를 이어받는다)
_GROUP_TOKEN_RE = re.compile(rf"({_NUM})([{''.join(BIG_VAL)}{''.join(SMALL_VAL)}]*)|([{''.join(BIG_VAL)}{''.join(SMALL_VAL)}]+)")
_GROUP_VAL = {**BIG_VAL, **SMALL_VAL}
_GROUP_BIG_CHARS = set(BIG_VAL)


def _group_value(grp: str) -> Decimal:
    """'593만 7,000' · '1억 2,000만' · '8억 8천만' · '1억 천만' → 값.

    한국어 수사처럼 **작은 단위를 모아 만/억 배율을 곱한다** —
    '1억 5천 50만'(ASR 표기) = 1억 + (5천+50)만 = 150,500,000.
    """
    total = Decimal(0)
    cur = Decimal(0)          # 아직 만/억 배율을 못 만난 값
    for m in _GROUP_TOKEN_RE.finditer(grp):
        if m.group(1):
            v = _num_value(m.group(1))
            units = m.group(2) or ""
        else:
            v = Decimal(1)
            units = m.group(3) or ""
        small = Decimal(1)
        big = Decimal(1)
        for u in units:
            if u in _GROUP_BIG_CHARS:
                big *= _GROUP_VAL[u]
            else:
                small *= _GROUP_VAL[u]
        v = v * small
        if big > 1:
            total += (cur + v) * big
            cur = Decimal(0)
        else:
            cur += v
    return total + cur


_UNIT_HEAD = re.compile(rf"\s*({UNIT_ALT})")
# 단위 뒤에 붙는 조사 — 이게 오면 단위로 인정('4개면'·'1위부터'·'35만원대')
#   2026-12-30 (트랙2 · C1 연동): '으로' 추가 — '3층으로'·'삼층으로' 를 층 수사로 읽는다
_PARTICLE = re.compile(
    r"(?:으로|이|입|예|인|가|은|는|을|를|의|에|도|만|과|와|로|면|까지|부터|씩|보다|밖에|나|이나|정도|가량|짜리|어치|대)")


def _match_unit(text: str, pos: int) -> tuple[str | None, int]:
    """pos 위치의 단위를 찾는다. '개인'·'원래'처럼 단어 일부면 단위가 아니다.

    한 글자 한글 단위(원·개·명·대…)만 뒤 글자를 따진다 — '원래'·'개인'을 거르기 위해서다.
    '%'·'km' 같은 기호/영문 단위와 '퍼센트'·'시간'처럼 두 글자 이상인 단위는
    '2%일 때'·'퍼센트일'처럼 조사가 붙어도 단위로 본다.
    """
    m = _UNIT_HEAD.match(text, pos)
    if not m:
        return None, pos
    end = m.end()
    unit = m.group(1)
    nxt = text[end:end + 4]
    if (len(unit) == 1 and re.match(r"[가-힣]", unit)
            and nxt and re.match(r"[가-힣]", nxt) and not _PARTICLE.match(nxt)):
        return None, pos
    return unit, end


def _num_value(s: str) -> Decimal:
    try:
        return Decimal(s.replace(",", ""))
    except InvalidOperation:
        return Decimal(0)


def _read_number(value: Decimal, unit: str | None) -> str:
    """값 + 단위 → 읽기."""
    mode = UNIT_LOOKUP.get(unit, ("none", "sino"))[1] if unit else "sino"
    is_int = value == value.to_integral_value()
    if not is_int:
        body = read_decimal(str(value))
    elif mode.startswith("native") and 0 < value < 100:
        cap = 99 if mode == "native99" else 9
        body = native_int(int(value)) if value <= cap else sino_int(int(value))
    else:
        body = sino_int(int(value))
    if not unit:
        return body
    word = UNIT_ALIASES.get(unit, unit)
    return f"{body} {word}"


def text_to_tts(text: str) -> str:
    """화면/대본 텍스트의 아라비아 숫자를 TTS용 한글 수사로 바꾼다.

    화면 자막에는 쓰지 말 것(숫자 그대로 유지). TTS 음성 합성 텍스트에만 쓴다.
    일본어(가나 포함) 대본은 한글 수사로 바꾸면 안 되므로 그대로 돌려준다.
    """
    if not text:
        return text or ""
    if re.search(r"[\u3040-\u30ff]", text):
        return text
    out = []
    pos = 0
    for m in _GROUP_RE.finditer(text):
        if m.start() < pos:
            continue
        grp = m.group(1)
        total = _group_value(grp)

        tail_start = m.end()
        unit, tail_start = _match_unit(text, tail_start)

        # 범위: '3,000~6,000' → '삼천에서 육천'
        range_sep = None
        rm = re.match(r"\s*[~∼]\s*", text[tail_start:])
        if rm:
            nm = _GROUP_RE.match(text, tail_start + rm.end())
            if nm:
                grp2 = nm.group(1)
                total2 = _group_value(grp2)
                unit2 = unit
                t2 = nm.end()
                u2, t2b = _match_unit(text, t2)
                if u2:
                    unit2, t2 = u2, t2b
                range_sep = f"{_read_number(total, unit)}에서 {_read_number(total2, unit2)}"
                tail_start = t2

        out.append(text[pos:m.start()])
        if range_sep is not None:
            out.append(range_sep)
        else:
            out.append(_read_number(total, unit))

        # ↑/↓
        arrow = re.match(r"\s*([↑↓])", text[tail_start:])
        if arrow:
            out.append(" 이상" if arrow.group(1) == "↑" else " 이하")
            tail_start += arrow.end()
        pos = tail_start
    out.append(text[pos:])
    return "".join(out)


# ════════════════════════════════════════════════════════════════════════
# 2. 렌더 엔진이 실제로 쓰는 변환 (render_longform.ko_num_to_tts 이식)
#    — 자막 숫자와 '실제로 들릴 나레이션'을 비교하려면 엔진과 같은 변환이 필요하다.
# ════════════════════════════════════════════════════════════════════════
_SINO_DIGIT = ("", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구")
_SINO_SMALL = ("", "십", "백", "천")
_SINO_BIG = ("", "만", "억", "조", "경")
_UNIT_READ = {
    "킬로그램": "킬로그램", "킬로미터": "킬로미터", "센티미터": "센티미터", "페이지": "페이지",
    "퍼센트": "퍼센트", "개월": "개월", "마리": "마리", "프로": "프로",
    "원": "원", "년": "년", "월": "월", "일": "일", "시": "시", "분": "분", "초": "초",
    "개": "개", "명": "명", "대": "대", "곳": "곳", "평": "평", "층": "층", "호": "호",
    "번": "번", "도": "도", "배": "배", "%": "퍼센트", "℃": "도",
    "kg": "킬로그램", "km": "킬로미터", "cm": "센티미터",
}
_ENG_UNIT_ALT = "|".join(sorted((re.escape(k) for k in _UNIT_READ), key=len, reverse=True))
_ENG_NUM = r"\d[\d,]*(?:\.\d+)?"
_ENG_BIG_ALT = "만|억|조"


def _read_group4(g: str) -> str:
    """4자리 이하 한 묶음 → 천/백/십 읽기(앞의 '일'은 생략)."""
    out: list[str] = []
    n = len(g)
    for idx, ch in enumerate(g):
        d = ord(ch) - 48
        if d <= 0 or d > 9:
            continue
        pos = n - 1 - idx
        if d == 1:
            out.append(_SINO_SMALL[pos] if pos > 0 else "일")
        else:
            out.append(_SINO_DIGIT[d] + _SINO_SMALL[pos])
    return "".join(out)


def _sino_int(digits: str) -> str:
    """정수 문자열 → 한자어 읽기(만·억 묶음 사이만 띄어 쓴다)."""
    digits = (digits or "").lstrip("0")
    if not digits:
        return "영"
    groups: list[str] = []
    while digits:
        groups.append(digits[-4:])
        digits = digits[:-4]
    parts: list[str] = []
    for i in range(len(groups) - 1, -1, -1):
        g = groups[i]
        try:
            if int(g) == 0:
                continue
        except ValueError:
            continue
        read = _read_group4(g)
        if not read:
            continue
        big = _SINO_BIG[i] if i < len(_SINO_BIG) else ""
        if big and read == "일":      # 10000 → 만, 100000000 → 억
            read = ""
        parts.append(read + big)
    return " ".join(parts) if parts else "영"


def _sino_number(num: str) -> str:
    """콤마·소수 포함 숫자 하나 → 한글 읽기."""
    num = (num or "").replace(",", "")
    if "." in num:
        ip, _, dp = num.partition(".")
        dec = " ".join(_SINO_DIGIT[int(c)] if c.isdigit() else c for c in dp if c)
        return f"{_sino_int(ip)} 점 {dec}" if dec else _sino_int(ip)
    return _sino_int(num)


def engine_num_to_tts(text: str) -> str:
    """render_longform.ko_num_to_tts 와 같은 변환(엔진이 실제로 합성하는 나레이션).

    엔진은 어떤 경우에도 예외를 던지지 않고 실패하면 원문을 돌려준다 — 여기서도 같게.
    """
    if not text:
        return text
    try:
        s = str(text)
        saved: list[str] = []

        def _keep(m) -> str:
            saved.append(m.group(0))
            return "\x00" + chr(65 + (len(saved) - 1) % 26) + "\x00"

        # 1) 하이픈 숫자(날짜 2026-12-05 · 전화 010-1234-5678)는 보호
        s = re.sub(r"(?<![\d.])\d{1,6}(?:-\d{1,6})+", _keep, s)

        # 2) 범위: 1,000~1,200원 / 1,200원~1,500원 → 천에서 천이백 원
        def _range(m) -> str:
            a, b = m.group(1), m.group(3)
            ua, ub = m.group(2) or "", m.group(4) or ""
            ua = _UNIT_READ.get(ua, ua)
            u = _UNIT_READ.get(ub or ua, ub or ua)
            head = _sino_number(a) + (f" {ua}" if ua else "")
            return f"{head}에서 {_sino_number(b)}" + (f" {u}" if u else "")

        s = re.sub(rf"(?<![\w.])({_ENG_NUM})(?:\s*({_ENG_UNIT_ALT}))?\s*[~∼〜]\s*"
                   rf"({_ENG_NUM})(?:\s*({_ENG_UNIT_ALT}))?", _range, s)

        # 3) 숫자 (+만/억/조) (+단위)
        def _num_unit(m) -> str:
            n, big, u = m.group(1), m.group(2) or "", m.group(3) or ""
            read = _sino_number(n)
            if big:
                read += big                      # 8,200만 → 팔천이백만
            if u:
                read += " " + _UNIT_READ.get(u, u)
            return read

        s = re.sub(rf"(?<![A-Za-z0-9_.])({_ENG_NUM})(?:\s*({_ENG_BIG_ALT}))?(?:\s*({_ENG_UNIT_ALT}))?"
                   rf"(?![A-Za-z0-9_])(?!\.\d)", _num_unit, s)

        # 4) 보호해 둔 하이픈 숫자 복원
        for i, raw in enumerate(saved):
            s = s.replace("\x00" + chr(65 + i % 26) + "\x00", raw)
        return s
    except Exception:  # noqa: BLE001 — 엔진과 같이 조용히 원문 반환
        return text


# ════════════════════════════════════════════════════════════════════════
# 3. 한글 수사 / 숫자 추출 (사후·사전 대조 공용)
# ════════════════════════════════════════════════════════════════════════
_HANGUL_NUM_CHARS = set("영일이삼사오육칠팔구십백천만억조점")
_HANGUL_NATIVE_TOKENS = sorted(NATIVE_WORDS.keys(), key=len, reverse=True)
_TOKEN_RE = re.compile(
    r"(?:[영일이삼사오육칠팔구십백천만억조점]|"
    + "|".join(re.escape(t) for t in _HANGUL_NATIVE_TOKENS)
    + r")+"
)
# '오백구십삼만 칠천'처럼 띄어 쓴 수사 덩어리를 한 번에 잡는다
#   앞 토큰이 만/억/조로 끝날 때만 이어 붙인다 — '건강보험이 칠십'의 '이'를 삼키지 않도록.
_HANGUL_GROUP_RE = re.compile(
    rf"{_TOKEN_RE.pattern}(?:(?<=[만억조])\s+(?=[영일이삼사오육칠팔구십백천만억조점]){_TOKEN_RE.pattern})*"
)


def _parse_sino_words(s: str) -> int | None:
    s = s.replace(" ", "")
    if not s:
        return None
    total = 0
    cur = 0
    pending = None
    seen = False
    for ch in s:
        if ch in DIGIT_VAL:
            pending = (pending or 0) * 10 + DIGIT_VAL[ch]
            seen = True
        elif ch in SMALL_VAL:
            cur += (pending if pending is not None else 1) * SMALL_VAL[ch]
            pending = None
            seen = True
        elif ch in BIG_VAL:
            sub = cur + (pending or 0)
            total += sub * BIG_VAL[ch]
            cur = 0
            pending = None
            seen = True
        elif ch == "점":
            break
        else:
            return None
    if not seen:
        return None
    return total + cur + (pending or 0)


def _parse_native_words(s: str) -> int | None:
    s = s.replace(" ", "")
    total = 0
    i = 0
    matched = False
    while i < len(s):
        for tok in _HANGUL_NATIVE_TOKENS:
            if s.startswith(tok, i):
                total += NATIVE_WORDS[tok]
                i += len(tok)
                matched = True
                break
        else:
            return None
    return total if matched else None


_NATIVE_ONLY = re.compile(
    r"^(?:스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔|다섯|여섯|일곱|여덟|아홉|"
    r"하나|둘|셋|넷|한|두|세|네|열)(?:스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔|"
    r"다섯|여섯|일곱|여덟|아홉|하나|둘|셋|넷|한|두|세|네|열)*$"
)


def parse_korean_number(token: str) -> int | None:
    token = token.strip()
    if not token:
        return None
    if re.fullmatch(r"\d[\d,]*", token):
        try:
            return int(token.replace(",", ""))
        except ValueError:
            return None
    if _NATIVE_ONLY.match(token):
        v = _parse_native_words(token)
        if v is not None:
            return v
    if any(c in _HANGUL_NUM_CHARS for c in token):
        return _parse_sino_words(token)
    return None


_AMBIGUOUS_SINGLE = set("영일이삼사오육칠팔구한두세네열점")

# '이 점 육 퍼센트'처럼 띄어 쓴 소수 — 대출금리·확률은 롱폼에 자주 나온다
_DEC_HANGUL_RE = re.compile(
    r"([영일이삼사오육칠팔구십백천만억조]+)\s*점\s*((?:[영일이삼사오육칠팔구]\s*)+)")
# 달 이름은 수사가 아니라 관용어다 — 시월(10월)·정월(1월)
_MONTH_WORDS = {"정월": 1, "시월": 10, "동짓달": 11, "섣달": 12}
_MONTH_RE = re.compile("|".join(_MONTH_WORDS))
# 날짜 관용어 — '하루'↔'1일', '이틀'↔'2일' 처럼 아라비아 표기와 엇갈리지 않게 값으로 본다
_DAY_WORDS = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "엿새": 6,
              "이레": 7, "여드레": 8, "아흐레": 9, "열흘": 10, "보름": 15}
_DAY_RE = re.compile("|".join(sorted(_DAY_WORDS, key=len, reverse=True)))


def _dec_hangul_value(head: str, tail: str) -> float | None:
    h = parse_korean_number(head)
    if h is None:
        return None
    digits = "".join(str(DIGIT_VAL[c]) for c in tail.replace(" ", "") if c in DIGIT_VAL)
    if not digits:
        return None
    return float(f"{int(h)}.{digits}")


def extract_numbers(text: str) -> list[dict]:
    """텍스트에서 (값, 단위, 버킷, 원문) 목록을 뽑는다. 아라비아/한글 수사 모두."""
    if not text:
        return []
    text = normalize_asr_numbers(text)      # v2.9.0 E3 — 전사 숫자 표기 정규화
    found = []
    for m in _GROUP_RE.finditer(text):
        grp = m.group(1)
        total = _group_value(grp)
        unit, end = _match_unit(text, m.end())
        found.append({"value": float(total), "unit": unit,
                      "bucket": UNIT_LOOKUP.get(unit, ("none", ""))[0] if unit else "none",
                      "raw": text[m.start():end], "start": m.start()})
    # 한글 소수(이 점 육) — 정수 수사보다 먼저 잡아야 '육 퍼센트'로 새지 않는다
    for m in _DEC_HANGUL_RE.finditer(text):
        v = _dec_hangul_value(m.group(1), m.group(2))
        if v is None:
            continue
        unit, end = _match_unit(text, m.end())
        found.append({"value": v, "unit": unit,
                      "bucket": UNIT_LOOKUP.get(unit, ("none", ""))[0] if unit else "none",
                      "raw": text[m.start():end], "start": m.start()})
    # 달 이름 관용어(시월 = 10월)
    for m in _MONTH_RE.finditer(text):
        unit, end = _match_unit(text, m.end())
        found.append({"value": float(_MONTH_WORDS[m.group(0)]), "unit": unit or "월",
                      "bucket": "time", "raw": text[m.start():end], "start": m.start()})
    # 날짜 관용어(하루·이틀·보름) — '1일'과 같은 값으로 본다
    for m in _DAY_RE.finditer(text):
        unit, end = _match_unit(text, m.end())
        found.append({"value": float(_DAY_WORDS[m.group(0)]), "unit": unit or "일",
                      "bucket": "time", "raw": text[m.start():end], "start": m.start()})

    covered = [(f["start"], f["start"] + len(f["raw"])) for f in found]
    for m in _HANGUL_GROUP_RE.finditer(text):
        s, e = m.span()
        if any(a <= s < b for a, b in covered):
            continue
        tok = m.group(0)
        unit, end = _match_unit(text, e)
        if len(tok) == 1 and not unit:
            continue
        if len(tok) == 1 and tok in _AMBIGUOUS_SINGLE and not unit:
            continue
        # '사이'(42)·'오이'(52)·'이사'(24) 같은 일반 단어를 숫자로 오인하지 않도록
        plain = tok.replace(" ", "")
        if (not unit and len(plain) < 3
                and not any(c in plain for c in "십백천만억조")
                and plain not in NATIVE_WORDS):
            continue
        val = parse_korean_number(tok)
        if val is None:
            continue
        found.append({"value": float(val), "unit": unit,
                      "bucket": UNIT_LOOKUP.get(unit, ("none", ""))[0] if unit else "none",
                      "raw": text[s:end], "start": s})
    found.sort(key=lambda x: x["start"])
    out = []
    last_end = -1
    for f in found:
        if f["start"] < last_end:
            continue
        out.append(f)
        last_end = f["start"] + len(f["raw"])
    return out


# ════════════════════════════════════════════════════════════════════════
# 3-2. 화면 자막 한글 숫자 검출 (v2.2.1 · 2026-12-22)
#   · 화면에 그려지는 자막 문자열(scenes[].text / subtitle / sub_text)만 검사한다.
#   · tts_text·say·narration 은 TTS 입력문(한글 독음)이라 정상이므로 검사하지 않는다.
#   · 아라비아 숫자(4억 8천만 원 · 18만 원 · 420만 원 · 90대 · 5% · 3할 · 10달 등)와
#     일반 한국어 단어(사람·만약·원래·오래·천천히·백지·십자가·하나도·팔짱·일부·사정 등)는
#     오탐하지 않는다.
#   ⚠ 이 검사기는 render_longform.py 에도 같은 코드가 들어간다 — 한쪽을 고치면 다른 쪽도 같이 고칠 것.
# ════════════════════════════════════════════════════════════════════════
SCREEN_TEXT_KEYS = ("text", "subtitle", "sub_text")

_HD = "영일이삼사오육칠팔구"
_H_SMALL = rf"(?:[{_HD}]?천)?(?:[{_HD}]?백)?(?:[{_HD}]?십)?[{_HD}]?"
# 한자어 수사 문법(천·백·십·만·억·조 순서를 지키는 정규형)만 인정한다.
_SINO_FULL = re.compile(
    rf"^(?:(?:{_H_SMALL})?조)?(?:(?:{_H_SMALL})?억)?(?:(?:{_H_SMALL})?만)?(?:{_H_SMALL})?$"
)
_NTT = r"(?:스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔|열)"
_NTO = r"(?:하나|다섯|여섯|일곱|여덟|아홉|둘|셋|넷|한|두|세|네)"
_NATIVE_FULL = re.compile(rf"^(?:{_NTT}{_NTO}?|{_NTO})$")
# 2음절 이상이지만 일반 단어와 동형인 수사 — 단위가 붙을 때만 숫자로 본다.
#   이만(이만 가자) · 오만(오만하다) · 천만(천만에요) · 만일(if) · 천사(angel) · 구천(underworld) ·
#   천이(transition) · 구조/백조/사조/일조/이조/육조/십조 (X조 = 조 단위 수사와 충돌)
_WEAK_SINO = {
    "이만", "오만", "천만", "만일", "천사", "구천", "천이",
    "구조", "백조", "사조", "일조", "이조", "육조", "삼조", "오조", "칠조", "팔조", "십조",
    "조사", "조이", "만사",
}
# 수사 문법으로는 걸리지만 실제로는 일반 단어인 토큰 — 통째로 건너뛴다
_HANGUL_NUM_SKIP_PREFIX = ("구조대", "조사대", "백사장")

# 수사 뒤에 붙는 조사·어미 (한글 수사 뒤에서만 허용)
_PARTICLES = [
    "에게서", "에서", "에게", "께서", "까지", "부터", "처럼", "보다", "마다", "조차",
    "마저", "밖에", "만큼", "이나", "이라도", "이나마", "대로", "으로", "이요",
    "이", "가", "은", "는", "을", "를", "에", "께", "로", "과", "와", "도", "만",
    "의", "쯤", "씩", "뿐", "이란", "이야", "야", "아",
]
_ENDINGS = [
    "입니다만", "이었습니다", "이었어요", "이었는데", "이었으면", "이었지만", "이었지요",
    "이었고", "이었다", "이었지", "이에요", "입니다", "입니까", "입니까만", "이지만",
    "이면서", "이겠지만", "이겠지", "이겠지요", "이겠다고", "이겠는걸", "이라고",
    "이라는", "이라도", "이라서", "이라니요", "이라니", "이라면", "이라며", "이라던데",
    "이라니까", "이라는걸", "이라서요", "이랬다", "이래요", "이라요", "이래", "이던",
    "이든지", "이든", "일까요", "일까", "일텐데", "일거다", "일거예요", "일지도", "일지",
    "이네요", "이네", "이군요", "이군", "이죠", "이지요", "이지", "이면", "이고요",
    "이고", "인데요", "인데", "인걸요", "인걸", "인가요", "인가", "인지요", "인지",
    "이요", "이야", "이다", "이란다", "이란걸", "이란", "일세", "일세요", "이었소",
]
# 고유어 수사 뒤에는 짧은 어미도 온다 (하나면·스물이면 등)
_ENDINGS_ONLY_NATIVE = [
    "면", "고", "지", "서", "니", "다", "요", "네", "군", "까", "죠", "야", "거든",
    "거든요", "잖아", "잖아요", "는데", "니까", "더니", "면서", "길래", "다면",
    "다가는", "라도", "라서", "라니", "라면", "라고", "라는", "래요", "래", "거예요",
    "거다", "걸", "텐데",
]
_SUFFIXES_SINO = sorted(set(_PARTICLES + _ENDINGS), key=len, reverse=True)
_SUFFIXES_NATIVE = sorted(set(_PARTICLES + _ENDINGS + _ENDINGS_ONLY_NATIVE), key=len, reverse=True)
_SUFFIX_RE_SINO = re.compile("^(?:" + "|".join(map(re.escape, _SUFFIXES_SINO)) + ")?$")
_SUFFIX_RE_NATIVE = re.compile("^(?:" + "|".join(map(re.escape, _SUFFIXES_NATIVE)) + ")?$")

# 단위 사전 — 긴 것부터
_UNITS = sorted(set([
    "제곱미터", "킬로미터", "킬로그램", "밀리미터", "센티미터", "밀리리터", "평방미터",
    "퍼센트", "개월", "개비", "마리", "사람", "시간", "주년", "켤레", "봉지", "상자",
    "송이", "조각", "그루", "걸음", "발짝", "마디", "방울", "모금", "그릇", "접시",
    "차례", "바퀴", "세트", "박스", "줄기", "군데", "킬로", "리터", "그램", "헥타르",
    "마력", "달러", "유로", "위안", "년째", "달째", "년간", "달간", "개월간", "년도",
    "학년", "년", "달", "월", "일", "주", "시", "분", "초", "명", "개", "대", "석",
    "살", "세", "권", "장", "잔", "병", "번", "번째", "컷", "편", "배", "층", "곳", "가지", "벌", "채",
    "알", "통", "쪽", "줄", "끼", "판", "캔", "팩", "해", "원", "엔", "푼", "평", "할",
    "미터", "톤", "도", "등", "위", "호", "회", "점", "차", "간", "째", "프로",
]), key=len, reverse=True)

_DERIV = ["", "짜리", "뿐", "씩", "쯤", "째", "간", "치", "어치", "가량", "당", "내",
          "씩이나", "이나마", "대로", "이나", "만큼", "밖에"]


def _mk_unit_suffixes(base):
    out = set()
    for d in _DERIV:
        out.add(d)
        for b in base:
            out.add(d + b)
    out.discard("")
    return sorted(out, key=len, reverse=True)


_UNIT_SUFFIX_SINO = _mk_unit_suffixes(_PARTICLES + _ENDINGS)
_UNIT_SUFFIX_NATIVE = _mk_unit_suffixes(_PARTICLES + _ENDINGS + _ENDINGS_ONLY_NATIVE)
_UNIT_SUFFIX_RE_SINO = re.compile("^(?:" + "|".join(map(re.escape, _UNIT_SUFFIX_SINO)) + ")?$")
_UNIT_SUFFIX_RE_NATIVE = re.compile("^(?:" + "|".join(map(re.escape, _UNIT_SUFFIX_NATIVE)) + ")?$")

# 한 음절 수사 뒤에 띄어 쓴 단위가 와야 숫자로 인정하는 단위들
#   (사는·오는·이번·이 분·이 일·세월·세대·사원·구원 같은 단어 오탐 방지)
_SINO_UNITS = {
    "원", "년", "개월", "월", "일", "주", "주년", "분", "초", "시간", "명", "개", "마리",
    "대", "석", "살", "달", "해", "시", "퍼센트", "할", "미터", "킬로", "킬로미터",
    "킬로그램", "리터", "그램", "톤", "평", "도", "배", "등", "위", "호", "층", "회",
    "푼", "제곱미터", "헥타르", "마력", "달러", "엔", "유로", "위안", "프로", "점",
    "번", "번째", "편", "컷",   # 2026-12-23 v2.2.2 — '세 번' 미탐 보강
}
# '이'는 지시관형사(이 분·이 일·이 시간·이 층·이 해)와 겹쳐 단위를 더 좁힌다
_SINO_I_UNITS = {
    "년", "개월", "원", "달러", "엔", "유로", "퍼센트", "할", "미터", "킬로미터",
    "킬로그램", "리터", "그램", "톤", "초", "평", "제곱미터", "헥타르", "마력",
}
_NATIVE_UNITS = {
    "명", "사람", "분", "개", "마리", "대", "석", "살", "달", "해", "시간", "시", "원",
    "푼", "평", "끼", "잔", "병", "권", "장", "바퀴", "켤레", "벌", "봉지", "상자",
    "조각", "알", "송이", "그루", "포기", "채", "척", "걸음", "발짝", "마디", "층",
    "곳", "군데", "세트", "박스", "팩", "통", "캔", "방울", "모금", "차례", "판",
    "접시", "그릇", "줄기", "점",
    "번", "번째", "편", "컷",   # 2026-12-23 v2.2.2 — '세 번' 미탐 보강
}
# 십/백/천/억/조 에 바로 붙는 단위(천원·백년 등). '만원'(만원=full)은 제외.
_SINGLE_MULT_ATTACH_UNITS = {"원", "년", "달러", "엔", "유로", "퍼센트", "할"}
_ALL_UNITS_SET = set(_UNITS)


def _unit_at_start(word: str, unit_set: set, suffix_re) -> str | None:
    for u in _UNITS:
        if u in unit_set and word.startswith(u):
            rest = word[len(u):]
            if suffix_re.fullmatch(rest):
                return u
            return None
    return None


def _next_word_unit(word: str, unit_set: set) -> str | None:
    if unit_set is _NATIVE_UNITS:
        suf = _UNIT_SUFFIX_RE_NATIVE
    else:
        suf = _UNIT_SUFFIX_RE_SINO
    return _unit_at_start(word, unit_set, suf)


def _sino_tail_ok(tail: str) -> bool:
    if not tail:
        return True
    if _SUFFIX_RE_SINO.fullmatch(tail):
        return True
    return bool(_unit_at_start(tail, _ALL_UNITS_SET, _UNIT_SUFFIX_RE_SINO))


def _native_tail_ok(tail: str) -> bool:
    if not tail:
        return True
    if _SUFFIX_RE_NATIVE.fullmatch(tail):
        return True
    return bool(_unit_at_start(tail, _ALL_UNITS_SET, _UNIT_SUFFIX_RE_NATIVE))


def _classify_hangul_num(core: str):
    if not core:
        return None
    if _SINO_FULL.fullmatch(core):
        if len(core) == 1:
            return "sino", "single"
        if core in _WEAK_SINO:
            return "sino", "weak"
        return "sino", "strong"
    if _NATIVE_FULL.fullmatch(core):
        if len(core) == 1:
            return "native", "single"
        return "native", "strong"
    return None


_HANGUL_RUN = re.compile(r"[가-힣]+")


def find_hangul_numbers(text: str) -> list[dict]:
    """화면 자막 텍스트에서 한글로 풀어 쓴 숫자 표현을 찾는다.

    반환: [{"raw","core","tail","kind","unit","start","end","context"}]
      · raw     — 걸린 낱말(예: '십팔만', '마흔여섯에')
      · core    — 수사 부분(예: '십팔만', '마흔여섯')
      · unit    — 이어지는 단위(예: '원', '대', '달', '퍼센트')
    """
    if not text:
        return []
    hits: list[dict] = []
    runs = list(_HANGUL_RUN.finditer(text))
    for idx, rm in enumerate(runs):
        s, e = rm.span()
        word = rm.group(0)
        if word.startswith(_HANGUL_NUM_SKIP_PREFIX):
            continue
        # 아라비아 숫자에 붙은 한글은 숫자 표기의 일부(예: 4억·8천만·18만·90대·46살·22년·5%)
        if s > 0 and text[s - 1].isdigit():
            continue
        before = text[:s].rstrip()
        if before and before[-1].isdigit() and word[0] in "만억천백십조원":
            continue        # '1,000 만 원'처럼 띄어 쓴 아라비아 숫자 + 단위
        prev_word = ""
        if idx > 0 and text[runs[idx - 1].end():s].strip() == "":
            prev_word = runs[idx - 1].group(0)
        next_word = ""
        if idx + 1 < len(runs) and text[e:runs[idx + 1].start()].strip() == "":
            next_word = runs[idx + 1].group(0)

        chosen = None
        # 긴 수사부터 후보로 보고, 꼬리가 조사·어미·단위로 설명되는 첫 후보를 고른다.
        for k in range(len(word), 0, -1):
            core, tail = word[:k], word[k:]
            cls = _classify_hangul_num(core)
            if not cls:
                continue
            kind, strength = cls
            if strength == "single":
                # 한 음절 수사는 뒤에 단위 토큰이 따로 와야 숫자로 본다
                #   (사는·오는·이번·일이·세월·세대·사원·구원·천사·만원 등 오탐 방지)
                if tail:
                    if kind == "sino" and core in ("십", "백", "천", "억", "조"):
                        unit = _unit_at_start(tail, _SINGLE_MULT_ATTACH_UNITS,
                                              _UNIT_SUFFIX_RE_SINO) or ""
                        if unit:
                            chosen = dict(core=core, tail=tail, kind=kind,
                                          strength=strength, unit=unit, raw=word)
                            break
                    continue
                if not next_word:
                    continue
                if kind == "sino":
                    uset = _SINO_I_UNITS if core == "이" else _SINO_UNITS
                    unit = _next_word_unit(next_word, uset)
                else:
                    unit = _next_word_unit(next_word, _NATIVE_UNITS)
                if not unit:
                    continue
                chosen = dict(core=core, tail=tail, kind=kind, strength=strength,
                              unit=unit, raw=word)
                break
            if strength == "weak":
                # 동형어(이만·오만·천만·만일·천사·구천·구조 등) — 단위가 붙을 때만 숫자
                if tail:
                    unit = _unit_at_start(tail, _ALL_UNITS_SET, _UNIT_SUFFIX_RE_SINO) or ""
                    if not unit:
                        continue
                else:
                    unit = (_next_word_unit(next_word, _SINO_UNITS) or "") if next_word else ""
                    if not unit:
                        continue
                chosen = dict(core=core, tail=tail, kind=kind, strength=strength,
                              unit=unit, raw=word)
                break
            # 2음절 이상 수사
            if kind == "sino":
                if not _sino_tail_ok(tail):
                    continue
                unit = ""
                if tail:
                    unit = _unit_at_start(tail, _ALL_UNITS_SET, _UNIT_SUFFIX_RE_SINO) or ""
                elif next_word:
                    unit = _next_word_unit(next_word, _SINO_UNITS) or ""
                chosen = dict(core=core, tail=tail, kind=kind, strength=strength,
                              unit=unit, raw=word)
                break
            else:
                if core == "하나":
                    # 하나도·하나로·하나의·하나씩·하나뿐·하나같이 같은 관용 표현은 오탐 제외
                    if tail not in ("", "면", "이면", "가", "이는", "는", "를", "을", "에",
                                    "이에요", "예요", "입니다", "이었습니다", "이고",
                                    "이지만", "이라고", "이라서", "이라도"):
                        continue
                if not _native_tail_ok(tail):
                    continue
                unit = ""
                if tail:
                    unit = _unit_at_start(tail, _ALL_UNITS_SET, _UNIT_SUFFIX_RE_NATIVE) or ""
                elif next_word:
                    unit = _next_word_unit(next_word, _NATIVE_UNITS) or ""
                chosen = dict(core=core, tail=tail, kind=kind, strength=strength,
                              unit=unit, raw=word)
                break
        if chosen:
            a, b = max(0, s - 12), min(len(text), e + 12)
            hits.append({
                "raw": chosen["raw"], "core": chosen["core"], "tail": chosen["tail"],
                "kind": chosen["kind"], "unit": chosen["unit"],
                "start": s, "end": e, "context": text[a:b],
            })
    return hits


def screen_texts_of(scene: dict) -> list[tuple[str, str]]:
    """장면에서 화면에 그려지는 자막 문자열만 (필드명, 문자열) 목록으로 — tts_text 등 음성은 제외."""
    out: list[tuple[str, str]] = []
    seen = set()
    if not isinstance(scene, dict):
        return out
    for k in SCREEN_TEXT_KEYS:
        v = scene.get(k)
        if isinstance(v, str) and v.strip():
            t = v.strip()
            if t not in seen:
                seen.add(t)
                out.append((k, t))
    # 2026-12-23 v2.2.2 — 순차 1줄 자막 큐 sub_cues 도 화면 자막이다
    sc_cues = scene.get("sub_cues")
    if isinstance(sc_cues, str):
        sc_cues = [sc_cues]
    if isinstance(sc_cues, (list, tuple)):
        for ci, c in enumerate(sc_cues, 1):
            t = str(c or "").strip()
            if t and t not in seen:
                seen.add(t)
                out.append((f"sub_cues[{ci}]", t))
    return out


def hangul_number_issues(job: dict) -> list[dict]:
    """job 장면들의 화면 자막(text·subtitle·sub_text)에서 한글 숫자를 찾아 오류 항목 목록으로 돌려준다."""
    out: list[dict] = []
    scenes = job.get("scenes") or []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        for fld, txt in screen_texts_of(sc):
            for h in find_hangul_numbers(txt):
                out.append({
                    "type": "hangul_number", "field": sid, "text_field": fld,
                    "phrase": h["core"], "raw": h["raw"], "unit": h.get("unit", ""),
                    "context": h.get("context", ""), "subtitle": txt,
                    "message": (f"{i + 1}번 장면 화면 자막({fld})에 한글 숫자 "
                                f"'{h['core']}' — 아라비아 숫자로 표기하세요 "
                                "(tts_text 한글 독음은 그대로 가능)"),
                })
    return out


def _fmt_num(v: float) -> str:
    if v == int(v):
        return f"{int(v):,}"
    return f"{v:,.2f}"


# ════════════════════════════════════════════════════════════════════════
# 5-2. 수사 정규화 — 한글 수사 ↔ 아라비아 숫자 (2026-12-14)
#   postcheck 가 '삼천사백이십 원'과 '3,420원', '한 달'과 '1달', '삼십 분'과 '30분'을
#   같은 것으로 보게 만든다. 표기 차이로 인한 오탐을 없애고, 실제 누락·오독만 남긴다.
# ════════════════════════════════════════════════════════════════════════
# ASR 이 섞어 쓰는 '3천4백20원' 같은 표기를 '3,420원'으로 합친다
_MIX_SMALL_RE = re.compile(r"(?<![A-Za-z0-9])(\d[\d,]*(?:[천백십]\d*)+)(?![A-Za-z0-9])")


def collapse_mixed_numbers(text: str) -> str:
    """'3천4백20' → '3,420' · '3천만' → '3,000만' (숫자+한자 단위가 붙은 표기)."""
    def repl(m: re.Match) -> str:
        grp = m.group(1)
        try:
            return _fmt_num(float(_group_value(grp)))
        except (InvalidOperation, ValueError):
            return grp
    return _MIX_SMALL_RE.sub(repl, text or "")


def to_digit_text(text: str) -> str:
    """문장 안의 모든 수 표현을 '아라비아 숫자+단위' 정규형으로 바꾼다.

    '한 달' → '1달' · '삼십 분' → '30분' · '이억 사천만 원' → '240,000,000원'
    """
    t = normalize_asr_numbers(collapse_mixed_numbers(text or ""))      # v2.9.0 E3
    if not t:
        return t
    try:
        nums = extract_numbers(t)
    except Exception:  # noqa: BLE001
        return t
    if not nums:
        return t
    out: list[str] = []
    pos = 0
    for n in nums:
        s = int(n.get("start") or 0)
        raw = str(n.get("raw") or "")
        e = s + len(raw)
        if s < pos or not raw:
            continue
        out.append(t[pos:s])
        out.append(_fmt_num(float(n["value"])) + str(n.get("unit") or ""))
        pos = e
    out.append(t[pos:])
    return "".join(out)


def numerals_equivalent(a: str, b: str) -> bool:
    """두 표기가 같은 수 표현인가 — 정규화 후에 견준다(검사기·테스트 공통)."""
    return to_digit_text(str(a or "")).replace(" ", "") == to_digit_text(str(b or "")).replace(" ", "")


def num_key(v: float, bucket: str) -> tuple:
    """2.6% 와 2.6% 가 같아지도록 소수를 살려 키를 만든다(2.1 vs 2.6 을 뭉개지 않는다)."""
    return (round(float(v), 3), bucket)


def same_value(a: float, b: float) -> bool:
    """값 비교 — 소수 오차·천 단위 반올림을 허용한다."""
    return abs(float(a) - float(b)) <= max(0.005, abs(float(a)) * 0.0005)


def fmt_ts(sec) -> str:
    """362.4 → '06:02.4'"""
    if not isinstance(sec, (int, float)):
        return "-"
    m, s = divmod(float(sec), 60)
    return f"{int(m):02d}:{s:04.1f}"


# ════════════════════════════════════════════════════════════════════════
# 4. 롱폼 job 읽기
# ════════════════════════════════════════════════════════════════════════
NARRATION_KEYS = ("tts_text", "say", "narration")
TEXT_KEYS = ("text", "subtitle")


def _first_str(obj: dict, keys) -> tuple[str, str]:
    for k in keys:
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip(), k
    return "", ""


def normalize_job(raw: dict) -> dict:
    """서버 job(script=설정 JSON + timeline=장면) 과 직접 job(scenes) 을 모두 받는다."""
    job = dict(raw or {})
    if isinstance(job.get("job"), dict):
        job = {**job["job"], **{k: v for k, v in job.items() if k != "job"}}
    script = job.get("script")
    if isinstance(script, str) and script.strip().startswith("{"):
        try:
            cfg = json.loads(script)
        except Exception:
            cfg = {}
        if isinstance(cfg, dict):
            for k, v in cfg.items():
                job.setdefault(k, v)
    elif isinstance(job.get("config"), dict):
        for k, v in job["config"].items():
            job.setdefault(k, v)
    keys = [k for k in ("scenes", "timeline") if isinstance(job.get(k), list) and job.get(k)]
    job["_scenes_key"] = keys[0] if keys else "scenes"
    scenes = job.get(job["_scenes_key"]) if keys else []
    job["scenes"] = [s if isinstance(s, dict) else {} for s in scenes or []]
    return job


def narration_of(scene: dict, job: dict) -> tuple[str, str]:
    """장면의 음성 원문과 출처. 렌더 엔진의 우선순위와 같다."""
    txt, key = _first_str(scene, NARRATION_KEYS)
    if txt:
        return txt, key
    body, _ = _first_str(scene, TEXT_KEYS)
    if job.get("auto_tts_numbers") is False:
        return body, "text"
    return engine_num_to_tts(body), "engine"


def subtitle_of(scene: dict) -> str:
    return _first_str(scene, TEXT_KEYS)[0]


def sub_cues_of(scene: dict) -> list:
    """장면의 순차 1줄 자막 큐 `sub_cues` (render_longform v1.9.4-subcues · 2026-12-22)."""
    raw = scene.get("sub_cues") if isinstance(scene, dict) else None
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    out = [re.sub(r"\s+", " ", str(c)).strip() for c in raw if str(c).strip()]
    return out if len(out) >= 2 else []


def load_job(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("job.json 은 JSON 객체여야 합니다")
    job = normalize_job(raw)
    if not job["scenes"]:
        raise ValueError("scenes(장면)가 비어 있습니다 — 롱폼 job 인지 확인하세요")
    job["_source"] = str(p)
    return job


# ════════════════════════════════════════════════════════════════════════
# 5. 자막 레이아웃 — render_longform.py 와 같은 규칙으로 미리 그려 본다
#    (sub_chunks 32자 → 80% 폭 줄바꿈 → 자막 박스는 2줄까지가 정상)
# ════════════════════════════════════════════════════════════════════════
SUB_MAX_CHARS = 32          # render_longform.sub_chunks(max_chars=32)
SUB_MAX_LINES = 2           # 박스가 2줄까지 안정적 / 지침서 ⑥: 2줄 초과 절대 금지
SUB_FONT_RATIO = 0.046      # fs = H * 0.046 * sub_scale (box·band)
SUB_SAFE_W_RATIO = 0.80     # max_w = W * 0.80
# underline 자막(8788 『엑스의 고백』 정본)은 글자 크기·안전폭이 다르다 —
#   render_longform.underline_subtitle_layer: px = H * 0.062 * sub_scale · max_w = W * 0.78
SUB_FONT_RATIO_UL = 0.062
SUB_SAFE_W_RATIO_UL = 0.78
SUB_UL_FONT = "Pretendard-Black.otf"

_FONT_DIRS = [
    QC_DIR / "fonts",
    QC_DIR.parent / "pickle-meeting-room/render/fonts",
    Path.home() / "tablet-render/engine/fonts",
]
_FONT_CACHE: dict = {}


def load_font(name: str, px: int):
    key = (name, px)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    font = None
    try:
        from PIL import ImageFont
    except Exception:
        return None
    names = [name, "Pretendard-Bold.otf"]
    for d in _FONT_DIRS:
        for nm in names:
            try:
                p = d / nm
                if p.exists():
                    font = ImageFont.truetype(str(p), px)
                    _FONT_CACHE[key] = font
                    return font
            except Exception:
                continue
    for d in _FONT_DIRS:
        try:
            cands = sorted(d.glob("*.otf")) + sorted(d.glob("*.ttf"))
            if cands:
                font = ImageFont.truetype(str(cands[0]), px)
                _FONT_CACHE[key] = font
                return font
        except Exception:
            continue
    return None


def split_lines(text: str, font, max_w: int, max_lines: int = 2) -> list[str]:
    """render_longform.split_lines 와 동일 (폰트가 없으면 글자수 근사)."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    if font is None:
        # 폰트 없이: 한글 1자 ≈ fs*1.0px 로 근사
        per_line = max(4, int(max_w / 1.0))
        return [text[i:i + per_line] for i in range(0, len(text), per_line)][:max_lines + 1]
    words, lines, cur = text.split(" "), [], ""
    for word in words:
        test = (cur + " " + word).strip()
        if font.getlength(test) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:  # 넘치면 글자 단위로 다시 나눈다
        lines, cur = [], ""
        for ch in text:
            if font.getlength(cur + ch) <= max_w:
                cur += ch
            else:
                lines.append(cur)
                cur = ch
        if cur:
            lines.append(cur)
    return lines


_UNIT_RE = re.compile(r"^(원|만|억|천|년|월|일|개|명|시|분|초|번|개월|시간)(만|도|씩|째|짜리)?$|^%$")


def _balanced_cut(p: str, max_chars: int) -> int:
    """긴 한 줄을 띄어쓰기에서 자른다 — 두 줄이면 가운데, 아니면 max_chars 근처."""
    target = len(p) // 2 if len(p) <= max_chars * 2 else max_chars
    cands = [i for i, ch in enumerate(p) if ch == " " and 6 <= i <= max_chars]
    if not cands:
        return max_chars
    good = []
    for i in cands:
        nxt = p[i + 1:].split(" ", 1)[0]
        if _UNIT_RE.match(nxt):
            continue
        good.append(i)
    pool = good or cands
    return min(pool, key=lambda i: abs(i - target))


def sub_chunks(text: str, max_chars: int = SUB_MAX_CHARS) -> list[str]:
    """render_longform.sub_chunks 와 동일한 자막 조각 나누기."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    parts = re.split(r"(?<=[.!?。？！])\s+|(?<=,)\s+", text)
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        while len(p) > max_chars:
            cut = _balanced_cut(p, max_chars)
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            out.append(p)
    return out or [text]


# ── 2026-12-23 v2.2.2 — 1줄 cue 자동 분할 · 표정 자동 매핑 ────────────────────
_NUMBER_WORD_RE = re.compile(r"^(?:\d[\d,]*(?:\.\d+)?[십백천만억조]*|[영일이삼사오육칠팔구십백천만억조]+)$")
_CUE_UNIT_STARTS = ("퍼센트", "개월", "시간", "마리", "프로", "%", "할", "원", "대", "석", "명", "살",
                    "세", "해", "달", "년", "개", "번", "초", "분", "미터", "배", "층", "곳", "잔", "권")
EXPRESSION_SAFE_MAP = {
    "cry": ["wail", "despair", "sad"], "crying": ["wail", "despair", "sad"],
    "nervous": ["dread", "panic", "exhausted"], "anxious": ["dread", "panic", "nervous"],
    "worried": ["dread", "exhausted", "nervous"], "insomnia": ["exhausted", "hollow", "numb"],
    "sad": ["despair", "bitter", "hollow", "numb"], "depressed": ["despair", "hollow", "numb"],
    "angry": ["rage", "bitter"], "mad": ["rage"], "smile": ["base_smile", "smile"],
    "happy": ["base_smile", "smile"], "shocked": ["shock", "panic"],
    "surprised": ["shock", "panic"], "tired": ["exhausted", "numb"],
    "blank": ["numb", "hollow"], "confused": ["dread", "numb"],
    "scared": ["dread", "panic"], "fear": ["dread", "panic"],
    "hopeless": ["despair", "hollow", "numb"], "shame": ["despair", "bitter", "numb"],
    "ashamed": ["despair", "bitter", "numb"], "calm": ["base_neutral", "numb"],
    "neutral": ["base_neutral"], "serious": ["bitter", "base_neutral"],
    "confident": ["base_smile", "base_neutral"], "resentful": ["bitter", "rage"],
    "gloomy": ["despair", "hollow", "numb"], "helpless": ["despair", "hollow", "numb"],
}
_RIG_KEYS = ("base", "mouth_open", "mouth_half", "eyes_closed")
_EXPR_RIG_SUFFIXES = ("mouth_open", "mouth_half", "eyes_closed")


def _looks_number_word(w: str) -> bool:
    w = re.sub(r"[.,!?\"'()\[\]]", "", w or "")
    return bool(w and _NUMBER_WORD_RE.match(w))


def _bad_cue_break(prev_w: str, next_w: str) -> bool:
    if not prev_w or not next_w:
        return False
    nxt = next_w.lstrip("(['\"")
    if _looks_number_word(prev_w) and any(nxt.startswith(u) for u in _CUE_UNIT_STARTS):
        return True
    if _looks_number_word(prev_w) and _looks_number_word(next_w):
        return True
    return False


def _qc_text_width(text: str, font, max_w: int) -> float:
    if font is not None:
        try:
            return float(font.getlength(text))
        except Exception:  # noqa: BLE001
            pass
    return len(text) * max(8.0, min(80.0, max_w / 22.0))


def _qc_split_oversized(words, font, max_w) -> list[str]:
    out = []
    for w in words:
        if _qc_text_width(w, font, max_w) <= max_w:
            out.append(w)
            continue
        buf = ""
        for ch in w:
            if not buf or _qc_text_width(buf + ch, font, max_w) <= max_w:
                buf += ch
            else:
                out.append(buf)
                buf = ch
        if buf:
            out.append(buf)
    return out


def split_single_line_cues(text: str, font, max_w) -> list[str]:
    """폭을 넘는 문장을 실제 폰트 폭 기준 1줄 cue 여러 개로 나눈다(render_longform 과 같은 DP · 2026-12-23)."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    max_w = float(max_w)
    if _qc_text_width(text, font, max_w) <= max_w:
        return [text]
    words = _qc_split_oversized(text.split(" "), font, max_w)
    n = len(words)
    if n <= 1:
        return words
    Wm = [[0.0] * (n + 1) for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n + 1):
            Wm[i][j] = _qc_text_width(" ".join(words[i:j]), font, max_w)
    k, cur = 1, ""
    for w in words:
        test = (cur + " " + w).strip()
        if not cur or _qc_text_width(test, font, max_w) <= max_w:
            cur = test
        else:
            k += 1
            cur = w
    while k <= n:
        INF = float("inf")
        dp = [[INF] * (k + 1) for _ in range(n + 1)]
        back = [[-1] * (k + 1) for _ in range(n + 1)]
        dp[0][0] = 0.0
        for j in range(1, n + 1):
            for l in range(1, min(k, j) + 1):
                for i in range(l - 1, j):
                    if dp[i][l - 1] == INF:
                        continue
                    wd = Wm[i][j]
                    overflow = 0.0 if (j - i == 1 and wd > max_w) else (0.0 if wd <= max_w else 1e12 + wd)
                    slack = max(0.0, max_w - wd)
                    cost = slack * slack + overflow
                    if j < n and not words[j - 1].endswith((".", "!", "?", "…", ",", "요")):
                        cost += (0.18 * max_w) ** 2
                    if j < n and _bad_cue_break(words[j - 1], words[j]):
                        cost += (0.65 * max_w) ** 2
                    tot = dp[i][l - 1] + cost
                    if tot < dp[j][l]:
                        dp[j][l] = tot
                        back[j][l] = i
        if dp[n][k] < INF:
            cuts = []
            j, l = n, k
            while l > 0:
                i = back[j][l]
                cuts.append((i, j))
                j, l = i, l - 1
            cuts.reverse()
            return [" ".join(words[i:j]) for i, j in cuts]
        k += 1
    return words


def _qc_preset_frames(name: str) -> dict | None:
    """프리셋 폴더의 frames 키 집합 — engine 기준 ../presets/characters/<name>."""
    n = str(name or "").strip()
    if not n or "/" in n or "\\" in n or n.startswith("."):
        return None
    for base in (QC_DIR.parent / "presets" / "characters", QC_DIR / "presets" / "characters"):
        d = base / n
        if d.is_dir():
            man = d / "preset.json"
            if man.exists():
                try:
                    data = json.loads(man.read_text(encoding="utf-8"))
                    fr = data.get("frames")
                    if isinstance(fr, dict) and fr:
                        return fr
                except Exception:  # noqa: BLE001
                    pass
            keys = {}
            for p in sorted(d.iterdir()):
                if p.is_file() and p.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg"):
                    keys[p.stem] = p.name
            return keys or None
    return None


def _expr_keys(frames: dict) -> list:
    return sorted(k for k in frames
                  if k not in _RIG_KEYS and not any(str(k).endswith("_" + r) for r in _EXPR_RIG_SUFFIXES))


def check_expressions(job: dict) -> dict:
    """표정 자동 매핑 검사 — 요청 표정이 프리셋에 없으면 안전 매핑표로 매핑, 후보도 없으면 FAIL."""
    errors, warns, info, mappings = [], [], [], []
    chars = job.get("characters") if isinstance(job.get("characters"), dict) else {}
    preset_of: dict = {}
    for cid, spec in chars.items():
        if isinstance(spec, dict):
            preset_of[str(cid)] = str(spec.get("preset") or "")
        elif isinstance(spec, str):
            preset_of[str(cid)] = spec
    ch0 = job.get("character") if isinstance(job.get("character"), dict) else {}
    if ch0.get("preset"):
        preset_of["default"] = str(ch0.get("preset"))
    cache: dict = {}

    def _keys(cid: str, item: dict):
        pname = str(item.get("preset") or preset_of.get(cid) or "")
        if pname not in cache:
            fr = _qc_preset_frames(pname) if pname else None
            cache[pname] = _expr_keys(fr) if fr else None
        return cache[pname]

    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        raw_list = sc.get("characters")
        items: list = []
        if isinstance(raw_list, list) and raw_list:
            for it in raw_list:
                if isinstance(it, str):
                    items.append({"id": it})
                elif isinstance(it, dict):
                    items.append(dict(it))
        elif sc.get("char") == "none":
            items = []
        elif sc.get("char") or sc.get("char2"):
            items.append({"id": str(sc.get("char") or "default")})
            if sc.get("char2"):
                items.append({"id": str(sc.get("char2"))})
        else:
            items.append({"id": "default"})
        exprs_map = sc.get("expressions") if isinstance(sc.get("expressions"), dict) else {}
        for it in items:
            cid = str(it.get("id") or it.get("char") or it.get("preset") or "default")
            expr = str(it.get("expression") or exprs_map.get(cid) or "")
            if not expr and len(items) == 1:
                expr = str(sc.get("expression") or "base")
            expr = expr or "base"
            keys = _keys(cid, it)
            if keys is None or expr == "base" or expr in keys:
                continue
            cand = next((c for c in EXPRESSION_SAFE_MAP.get(expr.lower(), []) if c in keys), None)
            if cand:
                mappings.append({"scene": i + 1, "id": sid, "char": cid,
                                 "requested": expr, "mapped": cand})
                info.append(f"{sid}: 캐릭터 '{cid}' 표정 '{expr}' 없음 → '{cand}' 자동 매핑")
            else:
                avail = [k for k in keys if k != "base"]
                errors.append({
                    "type": "expression_missing", "field": sid, "char": cid,
                    "requested": expr, "available": avail,
                    "message": (f"{i + 1}번 장면({sid}) 캐릭터 '{cid}' 에 표정 '{expr}' 이 없고 "
                                f"자동 매핑 후보도 없습니다 — 보유 표정: {', '.join(avail) or '없음'}"),
                })
    return {"errors": errors, "warnings": warns, "info": info, "mappings": mappings}


def layout_scene(text: str, W: int, H: int, sub_scale: float, font_name: str,
                 speaker: str = "", style: str = "box") -> dict:
    """장면 자막이 실제 화면에서 몇 줄·어느 폭으로 그려지는지 계산한다.

    style="underline" 이면 8788 밑줄 자막과 **같은 글자 크기·안전폭**으로 잰다.
    (밑줄 자막은 한 컷 = 한 덩어리로 그리고, 폭이 넘치면 글자를 줄여 한 줄에 넣는다)
    """
    ul = norm_style(style) == "underline"
    auto_split = False
    if ul:
        fs = max(24, int(H * SUB_FONT_RATIO_UL * (sub_scale or 1.0)))
        max_w = int(W * SUB_SAFE_W_RATIO_UL)
        font = load_font(SUB_UL_FONT, fs) or load_font(font_name, fs)
        # 2026-12-23 v2.2.2 자막 규칙 — 2줄 스택 대신 실제 폰트 폭 기준 1줄 cue 로 자동 분할
        _one = re.sub(r"\s+", " ", text or "").strip()
        chunks = split_single_line_cues(_one, font, max_w) if _one else []
        auto_split = len(chunks) > 1
    else:
        fs = max(10, int(H * SUB_FONT_RATIO * (sub_scale or 1.0)))
        max_w = int(W * SUB_SAFE_W_RATIO)
        font = load_font(font_name, fs)
        chunks = sub_chunks(text)
    rows = []
    for ch in chunks:
        if ul:
            lines = [ch]            # 1줄 cue — 스택 없음
            n_lines = 1
        else:
            lines = split_lines(ch, font, max_w, SUB_MAX_LINES)
            n_lines = len(lines)
        if font is not None:
            widths = [float(font.getlength(l)) for l in lines] or [0.0]
        else:
            widths = [len(l) * fs * 1.0 for l in lines] or [0.0]
        widest = max(widths)
        rows.append({
            "chunk": ch,
            "lines": lines,
            "n_lines": n_lines,
            "chars": [len(l) for l in lines],
            "width_px": int(round(widest)),
            "width_ratio": round(widest / max_w, 3),
            "overflow_w": widest > max_w * 1.001,
        })
    label_w = int(len(speaker) * fs * 0.62 + fs * 0.8) if speaker else 0
    box_w = max((r["width_px"] for r in rows), default=0) + int(fs * 1.7) + label_w
    # 밑줄 자막은 폭이 넘치면 글자 크기를 줄여 한 줄에 욱여넣는다 → 축소율로 경고
    widest_all = max((r["width_px"] for r in rows), default=0)
    shrink = round(min(1.0, max_w / widest_all), 3) if widest_all > max_w else 1.0
    return {
        "style": "underline" if ul else norm_style(style),
        "font_px": fs,
        "max_w": max_w,
        "chunks": rows,
        "auto_split": auto_split,
        "cues": chunks if ul else [],
        "max_lines": max((r["n_lines"] for r in rows), default=0),
        "max_width_ratio": max((r["width_ratio"] for r in rows), default=0.0),
        "box_width_ratio": round(box_w / W, 3),
        "shrink_est": shrink,
        "font_found": font is not None,
    }


# ════════════════════════════════════════════════════════════════════════
# 6. 렌더 전 검수 (precheck)
# ════════════════════════════════════════════════════════════════════════
def compare_numbers(sub_text: str, narr_text: str) -> list[dict]:
    """화면 자막 숫자 ↔ 나레이션(음성) 숫자 대조 — 자릿수 착오(1,500만 vs 천오백) 검출.

    2026-12-14 — 두 표기를 먼저 정규화한다(한글 수사 ↔ 아라비아).
    '삼천사백이십 원' ↔ '3,420원', '한 달' ↔ '1달', '삼십 분' ↔ '30분'은 같은 값이다.
    """
    issues = []
    if not sub_text.strip() or not narr_text.strip():
        return issues
    sub_text = to_digit_text(sub_text)
    narr_text = to_digit_text(narr_text)
    narr = extract_numbers(narr_text)
    used = set()
    for n in extract_numbers(sub_text):
        key = num_key(n["value"], n["bucket"])
        hit = next((x for x in narr if num_key(x["value"], x["bucket"]) == key and id(x) not in used), None)
        if hit:
            used.add(id(hit))
            continue
        hit = next((x for x in narr if same_value(x["value"], n["value"]) and id(x) not in used), None)
        if hit:                     # 단위만 다른 경우(세/살, 원/달러)는 같은 값으로 본다
            used.add(id(hit))
            continue
        # 자막이 반올림 표기인 경우(자막 593만 ↔ 나레이션 593만 7,000)는 정상
        rnd = [x for x in narr if x["bucket"] == n["bucket"]
               and n["value"] <= x["value"] <= n["value"] * 1.01 and id(x) not in used]
        if rnd:
            used.add(id(rnd[0]))
            continue
        # 만/억 배율이 빠진 자릿수 착오 — '1,500만'(15,000,000) vs '천오백'(1,500)
        scaled = [x for x in narr
                  if same_value(x["value"] * 10 ** 4, n["value"])
                  or same_value(x["value"] * 10 ** 8, n["value"])
                  or same_value(x["value"], n["value"] * 10 ** 4)
                  or same_value(x["value"], n["value"] * 10 ** 8)]
        if scaled and n["bucket"] in ("money", "none", "count"):
            issues.append({
                "value": n["value"], "unit": n["unit"], "raw": n["raw"],
                "narration_value": scaled[0]["value"], "narration_raw": scaled[0]["raw"],
                "severity": "error",
                "why": "자막과 나레이션의 자릿수가 다름(만/억 배율 누락 의심)",
            })
            used.add(id(scaled[0]))
            continue
        same = [x for x in narr if x["bucket"] == n["bucket"] and id(x) not in used]
        if same:
            near = min(same, key=lambda x: abs(x["value"] - n["value"]))
            ratio = max(n["value"], near["value"]) / max(1.0, min(n["value"], near["value"]))
            issues.append({
                "value": n["value"], "unit": n["unit"], "raw": n["raw"],
                "narration_value": near["value"], "narration_raw": near["raw"],
                "severity": "error" if ratio >= 9 else "warn",
                "why": "자막 숫자가 나레이션에 없음" + (" (자릿수 착오 의심)" if ratio >= 9 else ""),
            })
            used.add(id(near))
    return issues


def digits_left(text: str) -> list[dict]:
    """변환 후에도 남은 아라비아 숫자 — TTS가 '삼점오' 대신 '3.5'로 읽을 수 있는 곳."""
    out = []
    for m in re.finditer(r"\d+(?:[.,]\d+)*", text or ""):
        a, b = max(0, m.start() - 14), min(len(text), m.end() + 14)
        out.append({"raw": m.group(0), "context": text[a:b]})
    return out


# ════════════════════════════════════════════════════════════════════════
# 7b. v2.0.0 강제 규칙 — 엑스의 고백 2편 기준 고정 (2026-12-10)
#   ① 자막양식 underline 고정  ② 주인공 이름 '이나락' 고정
#   ③ 컷 간 억지 무음 패딩 금지(말끝 0.18초 트림)  ④ 풀컬러 배경 + 순백 피부
#   ⑤ 이미지 교체 시 캐시 무효화 강제
#   각 규칙은 precheck 에서 FAIL, postcheck 에서도 재확인한다.
# ════════════════════════════════════════════════════════════════════════
RULE_SUB_STYLE = "underline"
RULE_NUMBER_COLOR = "#FFD400"
RULE_SPEAKER_COLOR = "#8A3E4A"
RULE_PROTAGONIST = "이나락"
RULE_BANNED_NAMES = ("김민우", "민우 씨", "민우")
RULE_AUDIO_TAIL_TARGET = 0.18          # 말끝 뒤에 남겨야 하는 무음
RULE_AUDIO_TAIL_MAX = 0.32             # 이보다 길면 패딩본으로 본다
RULE_SCENE_TAIL = 0.12                 # render_longform.SCENE_TAIL(확정 scene_gap 0.12 · v2.7.0 에서 0.45 레거시 정리)
RULE_SCENE_LEAD = 0.04                 # render_longform.SCENE_LEAD — 컷 앞 무음 리드(총 길이 검산에 반영)
RULE_TOTAL_TOL = 0.60                  # 총 길이 검산 허용 오차(초)
# 분량 — 2026-12-13 사용자 확정: 3~7분, 길어도 10분까지
RULE_DURATION_MIN = 180               # 3분 미만이면 WARN(빌더 게이트는 FAIL)
RULE_DURATION_MAX = 420               # 7분 — 넘으면 WARN
RULE_DURATION_HARD_MAX = 600          # 10분 — 넘으면 FAIL
RULE_CACHE_GRACE = 1.0                 # 파일시스템 mtime 오차 여유(초)
RULE_GRAY_PHRASES = ("grayscale", "grey scale", "gray scale", "black and white",
                     "black-and-white", "monochrome", "muted accent color",
                     "muted accent colour", "desaturated", "desaturate",
                     "흑백", "무채색", "저채도")
RULE_TEXT_KEYS = ("text", "tts_text", "say", "narration", "speaker", "voice",
                  "tts_style", "prompt", "image_prompt", "style", "expression",
                  "notice", "title")

# 자막 스타일 이름 정리 — render_longform.norm_sub_style 과 같은 규칙
_STYLE_ALIAS = {"": "box", "box": "box", "band": "band", "underline": "underline",
                "밑줄": "underline", "밑줄자막": "underline", "밑줄_자막": "underline",
                "underlinesubtitle": "underline", "underline자막": "underline"}


def norm_style(name) -> str:
    key = re.sub(r"[\s_-]+", "", str(name or "").strip().lower())
    return _STYLE_ALIAS.get(key, key or "box")


def guide_snapshot() -> dict:
    """노션 `02` 지침서 스냅샷 — 버전·검사 항목을 로그와 리포트에 남긴다."""
    version, md5 = GUIDE_VERSION_FALLBACK, ""
    p = GUIDE_RULES_FILE
    exists = p.exists()
    if exists:
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
            m = re.search(r"가이드 버전\s*[:：]\s*(.+)", txt)
            if m:
                version = m.group(1).strip()
            md5 = hashlib.md5(txt.encode("utf-8")).hexdigest()[:12]
        except Exception:  # noqa: BLE001
            pass
    return {"version": version, "file": str(p), "exists": exists, "md5": md5,
            "items": list(GUIDE_CHECK_ITEMS)}


def guide_banner() -> str:
    g = guide_snapshot()
    return (f"지침서 스냅샷 {g['version']} · {g['file'] if g['exists'] else '(파일 없음 — 내장 기본값)'}"
            f" · 검사 {len(g['items'])}항목: {', '.join(g['items'])}")


def _xp(path) -> Path | None:
    """'~/...' 같은 job 경로를 실제 경로로. data:/http 는 None(원격·인라인)."""
    s = str(path or "").strip()
    if not s or s.startswith(("data:", "http://", "https://")):
        return None
    try:
        return Path(s).expanduser()
    except Exception:  # noqa: BLE001
        return None


def _text_fields(job: dict) -> list[tuple[str, str]]:
    """검사할 (필드명, 문자열) 목록 — 대본·음성·화자·프롬프트 쪽 전부."""
    out: list[tuple[str, str]] = []
    for k in ("title", "notice", "voice", "style", "prompt", "image_style",
              "style_prompt", "sub_style", "image_prompt"):
        v = job.get(k)
        if isinstance(v, str) and v.strip():
            out.append((k, v))
    key = job.get("_scenes_key") or "scenes"
    for i, sc in enumerate(job.get(key) or []):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        for k, v in sc.items():
            if isinstance(v, str) and v.strip() and k in RULE_TEXT_KEYS:
                out.append((f"{sid}.{k}", v))
            elif isinstance(v, dict) and k in ("prompt", "style", "image_prompt"):
                for kk, vv in v.items():
                    if isinstance(vv, str) and vv.strip():
                        out.append((f"{sid}.{k}.{kk}", vv))
    return out


def _img_fp(path) -> str:
    """이미지 내용 지문 — 크기·mtime + 앞부분 sha1. (render_longform.py 와 같은 방식)"""
    p = _xp(path)
    if not p or not p.exists() or not p.is_file():
        return ""
    try:
        st = p.stat()
        h = hashlib.sha1()
        with open(p, "rb") as f:
            h.update(f.read(65536))
        return f"{st.st_size}:{int(st.st_mtime)}:{h.hexdigest()[:16]}"
    except Exception:  # noqa: BLE001
        return ""


def _trailing_silence(path: str, dur: float) -> float | None:
    """파일 끝 무음 길이(초). ffmpeg 없으면 None. 발화가 없으면 dur 전체."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or dur <= 0:
        return None
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", path,
                            "-af", "silencedetect=noise=-40dB:d=0.05", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=90)
    except Exception:  # noqa: BLE001
        return None
    txt = (r.stderr or "") + (r.stdout or "")
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", txt)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", txt)]
    if not starts:
        return 0.0
    if len(starts) > len(ends):                 # 마지막 무음이 파일 끝까지 이어짐
        return max(0.0, dur - starts[-1])
    if ends and abs(ends[-1] - dur) <= 0.06 and starts[-1] <= ends[-1]:
        return max(0.0, dur - starts[-1])
    return 0.0


# ── 무음 컷(연출용 무음 비트) 판정 — 2026-12-18 ─────────────────────────────
SILENT_FLAG_KEYS = ("silent", "is_silent", "silent_cut", "no_tts", "no_voice", "mute")
SCENE_TEXT_KEYS = ("text", "subtitle", "tts_text", "say", "narration", "tts")


def _wav_silent(path: Path, threshold_db: float = -40.0) -> bool:
    """wav 전체가 무음인가 — 16bit PCM 만 판단(못 읽으면 False)."""
    try:
        import array as _arr
        import wave as _wave
        with _wave.open(str(path), "rb") as wf:
            sw = wf.getsampwidth()
            data = wf.readframes(wf.getnframes())
    except Exception:  # noqa: BLE001
        return False
    if sw != 2 or not data:
        return False
    a = _arr.array("h")
    a.frombytes(data)
    if sys.byteorder != "little":
        a.byteswap()
    thr = int(32768 * (10 ** (threshold_db / 20.0)))
    return not any(v > thr or v < -thr for v in a)


def scene_is_silent(sc: dict, wav: Path | str | None = None) -> bool:
    """대사가 없는 **연출용 무음 컷**인가 — `empty` 오류·오디오 트림 검사 예외 대상.

    ① 명시 플래그 `silent`/`is_silent`/`silent_cut`/`no_tts`/`no_voice`/`mute` = true, `audio: false`
    ② 대사·자막·tts_text 가 모두 비고 `seconds` 로 길이만 지정된 컷
       (wav 가 있으면 실측 무음일 때만 — 발화가 들어 있으면 무음 컷이 아니다)
    """
    sc = sc if isinstance(sc, dict) else {}
    for k in SILENT_FLAG_KEYS:
        if sc.get(k) is True:
            return True
    if sc.get("audio") is False:
        return True
    if any(str(sc.get(k) or "").strip() for k in SCENE_TEXT_KEYS):
        return False
    if sc.get("seconds") in (None, ""):
        return False
    p = _xp(wav) if wav not in (None, "") else None
    if p is not None and p.exists():
        return _wav_silent(p)
    return True


def _audio_paths(job: dict) -> list[tuple[int, str, Path]]:
    """장면별 오디오 파일 (장면 인덱스, 장면id, 경로). job['audio'] 리스트 또는 scenes[].audio.

    2026-12-18 — 인덱스를 같이 돌려준다(오디오 없는 장면이 빠지면 scenes[i] 가 어긋나는 버그).
    """
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    lst = job.get("audio") or []
    out: list[tuple[int, str, Path]] = []
    for i, sc in enumerate(scenes):
        raw = lst[i] if i < len(lst) and lst[i] else (sc.get("audio") if isinstance(sc, dict) else None)
        p = _xp(raw)
        if p is not None:
            out.append((i, str((sc or {}).get("id") or f"scene {i + 1}"), p))
    return out


# ── 규칙 1: 자막양식 underline 고정 ────────────────────────────────────────
def check_sub_style(job: dict) -> dict:
    errors, warns, info = [], [], []
    style = job.get("sub_style")
    if style is None or str(style).strip() == "":
        errors.append({"type": "sub_style_missing", "field": "sub_style",
                       "message": "job 최상위에 sub_style 이 없음 — 'underline' 필수"})
    elif norm_style(style) != RULE_SUB_STYLE:
        errors.append({"type": "sub_style_wrong", "field": "sub_style",
                       "message": f"sub_style '{style}' — '{RULE_SUB_STYLE}'(한 줄 밑줄 자막)만 허용"})
    # highlight_numbers 는 check_number_highlight 가 지침서 ④ 위반으로 본다(중복 경고 방지)
    nc = str(job.get("number_color") or "").strip().upper()
    if nc and nc != RULE_NUMBER_COLOR:
        errors.append({"type": "number_color", "field": "number_color",
                       "message": f"number_color '{job.get('number_color')}' — "
                                  f"{RULE_NUMBER_COLOR}(#FFD400)이어야 함(지침서 ④)"})
    elif not nc:
        info.append(f"number_color 미지정 — 엔진 기본 {RULE_NUMBER_COLOR}(#FFD400)")
    sc = str(job.get("speaker_color") or "").upper()
    if sc != RULE_SPEAKER_COLOR:
        warns.append({"type": "speaker_color", "field": "speaker_color",
                      "message": f"speaker_color '{job.get('speaker_color')}' — {RULE_SPEAKER_COLOR} 기준"})
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status}


# ── 규칙 2: 주인공 이름 '이나락' 고정 ──────────────────────────────────────
def _banned_in(text: str) -> str | None:
    if "김민우" in text:
        return "김민우"
    if re.search(r"(?<![가-힣])민우(?![가-힣])", text):
        return "민우"
    return None


def check_name_fixed(job: dict) -> dict:
    errors, warns, info = [], [], []
    hits = 0
    for field, text in _text_fields(job):
        bad = _banned_in(text)
        if not bad:
            continue
        hits += 1
        if len(errors) < 12:
            a, b = max(0, text.find(bad) - 14), text.find(bad) + 18
            errors.append({"type": "old_name", "field": field,
                           "message": f"옛 주인공 이름 '{bad}' 발견 — '{RULE_PROTAGONIST}' 로 고정해야 함",
                           "context": text[a:b]})
    if hits > 12:
        errors.append({"type": "old_name", "field": "job",
                       "message": f"옛 이름 검출 총 {hits}곳(위 12곳만 표시)"})
    found = any(RULE_PROTAGONIST in t for _, t in _text_fields(job))
    if not found:
        info.append(f"'{RULE_PROTAGONIST}' 가 대본 문자열에 없음(이름이 안 나오는 편이면 무시)")
    status = "FAIL" if errors else "PASS"
    return {"errors": errors, "warnings": warns, "info": info, "status": status}


# ── 규칙 3: 컷 간 억지 무음 패딩 금지 ──────────────────────────────────────
def check_audio_trim(job: dict, mp4: str | None = None) -> dict:
    errors, warns, info = [], [], []
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    try:
        gap = float(job.get("scene_gap") if job.get("scene_gap") is not None else RULE_SCENE_TAIL)
    except (TypeError, ValueError):
        gap = RULE_SCENE_TAIL
    try:
        end_tail = float(job.get("end_tail_s", 2.0))
    except (TypeError, ValueError):
        end_tail = 2.0
    try:
        first_pad = max(0.0, min(0.25, float(job.get("first_cut_pad_ms") or 0) / 1000.0))
    except (TypeError, ValueError):
        first_pad = 0.0
    # v2.7.0 (2026-12-29) — 총 길이 검산식에 SCENE_LEAD(0.04s × (씬 수 - 1)) 반영(EP09 v3b 3.48s 오탐).
    lead_total = RULE_SCENE_LEAD * max(0, len(scenes) - 1)

    pairs = _audio_paths(job)
    if not pairs:
        info.append("오디오 파일 목록(job.audio · scenes[].audio)이 없어 오디오 트림 검사를 건너뜀")
        return {"errors": errors, "warnings": warns, "info": info, "status": "SKIP"}

    total = 0.0
    missing = 0
    padded: list[str] = []
    long_tail: list[tuple[str, float]] = []
    silent_ids: list[str] = []
    edge_cuts = 0            # v2.8.0 — 페이드 밖 순수 0 패드(앞 15ms·뒤 30ms)가 붙는 컷 수
    for i, sid, p in pairs:
        sc_i = scenes[i] if i < len(scenes) and isinstance(scenes[i], dict) else {}
        if scene_is_silent(sc_i, p):
            # 무음 컷은 끝무음 과다·컷 길이 패딩 판정에서 빠진다(길이가 의도다 — 2026-12-18)
            silent_ids.append(sid)
            if p.exists():
                total += probe_duration(str(p))
            continue
        if not p.exists():
            missing += 1
            if missing <= 3:
                warns.append({"type": "audio_missing", "field": sid,
                              "message": f"오디오 파일이 로컬에 없어 검사 불가: {p}"})
            continue
        dur = probe_duration(str(p))
        if dur <= 0.2:
            warns.append({"type": "audio_probe", "field": sid,
                          "message": f"오디오 길이를 읽지 못함: {p.name}"})
            continue
        total += dur
        edge_cuts += 1
        tail = _trailing_silence(str(p), dur)
        if tail is None:
            info.append("ffmpeg 없음 — 끝 무음 측정 생략")
        elif tail > RULE_AUDIO_TAIL_MAX:
            long_tail.append((sid, tail))
        scr = sc_i.get("seconds")
        try:
            cut = float(scr) if scr not in (None, "") else 0.0
        except (TypeError, ValueError):
            cut = 0.0
        if cut > 0 and abs(dur - cut) <= 0.03:
            padded.append(sid)
    if silent_ids:
        info.append(f"무음 컷 {len(silent_ids)}개 — 트림·패딩 검사 제외"
                    f"({', '.join(silent_ids[:8])}{'…' if len(silent_ids) > 8 else ''})")
    if missing > 3:
        warns.append({"type": "audio_missing", "field": "job",
                      "message": f"오디오 파일 {missing}개가 로컬에 없음"})

    for sid, tail in long_tail[:12]:
        errors.append({"type": "audio_padded_tail", "field": sid,
                       "message": f"말끝 뒤 무음이 {tail:.2f}초 — 0.18초만 남긴 트림본이어야 함"
                                  f"(억지 패딩본)"})
    if len(long_tail) > 12:
        errors.append({"type": "audio_padded_tail", "field": "job",
                       "message": f"끝 무음 과다 장면 총 {len(long_tail)}개(위 12개만 표시)"})
    for sid in padded[:12]:
        errors.append({"type": "audio_padded_cut", "field": sid,
                       "message": "오디오 길이가 컷 길이와 같음 — 컷에 맞춰 무음을 채운 패딩본"})
    if padded and len(padded) > 12:
        errors.append({"type": "audio_padded_cut", "field": "job",
                       "message": f"컷 길이와 같은 오디오 {len(padded)}개"})

    # v2.8.0 — 엔진이 컷마다 페이드 밖 순수 0 패드(앞 EDGE_PAD_PRE_S·뒤 EDGE_PAD_POST_S)를 붙인다
    edge_total = (EDGE_PAD_PRE_S + EDGE_PAD_POST_S) * edge_cuts
    expected = total + gap * len(scenes) + lead_total + first_pad + end_tail + edge_total
    if mp4 and Path(mp4).exists():
        real = probe_duration(mp4)
        if real > 0 and abs(real - expected) > RULE_TOTAL_TOL:
            errors.append({"type": "total_mismatch", "field": "mp4",
                           "message": f"총 길이 검산 실패 — 오디오 {total:.2f}+gap {gap:.2f}×{len(scenes)}"
                                      f"+lead {lead_total:.2f}+pad {first_pad:.2f}+여운 {end_tail:.2f}"
                                      f"+edge_pad {edge_total:.2f}×{edge_cuts} = {expected:.2f}초, 실제 {real:.2f}초"
                                      f"(차 {real - expected:+.2f})"})
    info.append(f"오디오 {len(pairs)}개 · 합 {total:.2f}초 · 검산 총 길이 {expected:.2f}초 "
                f"(scene_lead_s={RULE_SCENE_LEAD:g} lead×{max(0, len(scenes) - 1)}={lead_total:.2f} "
                f"scene_tail_s={gap:g} first_cut_pad_s={first_pad:g} end_tail_s={end_tail:g} "
                f"edge_pad={EDGE_PAD_PRE_S + EDGE_PAD_POST_S:g}×{edge_cuts}={edge_total:.2f})")
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status,
            "time_constants": {"scene_lead_s": RULE_SCENE_LEAD, "lead_counted_s": round(lead_total, 3),
                               "scene_tail_s": gap, "first_cut_pad_s": first_pad, "end_tail_s": end_tail,
                               "edge_pad_pre_s": EDGE_PAD_PRE_S, "edge_pad_post_s": EDGE_PAD_POST_S,
                               "scene_count": len(scenes)}}


# ════════════════════════════════════════════════════════════════════════
# 5-2b. 오디오 끝부분 치직·클리핑·하드컷 게이트 (v2.5.0 · 2026-12-24)
#   EP16 「나락호프」에서 gemini-3.8-flash-tts 조연 9컷(S02·S09·S10·S13·S33·S35·S41·S50·S56)
#   끝에 풀스케일 화이트노이즈 버스트(치직)가 붙어 나왔다 — 실측 last10ms_pk 0.909~1.000 ·
#   rms50 0.342~0.392 · max_jump(last200ms) 1.805~1.834. 같은 사고를 자동으로 막는다.
#   · CRITICAL(무조건 FAIL): 마지막 200ms max|diff| >= 0.80 OR 마지막 15ms peak >= 0.85
#       OR 마지막 50ms RMS >= 0.25
#   · HARD CUT(WARN · strict → FAIL): 마지막 2ms 평균|sample| >= 0.08 OR |a[-1]| >= 0.08
#   ※ 치직 노이즈는 페이드로 숨기지 않는다(무조건 FAIL). 페이드는 CRITICAL 이 아닌
#     일반 하드컷에만 render_longform v1.9.9 가 18ms 코사인으로 적용한다.
# ══════════════════════════════════════════════════════════════════════
TAIL_NOISE_RULE_VERSION = "1.0"
TAIL_CRIT_WIN_MS = 200
TAIL_CRIT_MAX_JUMP = 0.80
TAIL_CRIT_LAST15_PEAK = 0.85
TAIL_CRIT_RMS50 = 0.25
TAIL_CUT_WIN_MS = 2
TAIL_CUT_MEAN_ABS = 0.08
TAIL_CUT_END_ABS = 0.08
TAIL_NOISE_THRESHOLDS = {
    "max_jump_200ms": TAIL_CRIT_MAX_JUMP,
    "last15ms_peak": TAIL_CRIT_LAST15_PEAK,
    "rms50": TAIL_CRIT_RMS50,
    "mean_abs_2ms": TAIL_CUT_MEAN_ABS,
    "end_abs": TAIL_CUT_END_ABS,
}
TAIL_NOISE_NOTE = (
    "CRITICAL(FAIL): last200ms max|diff|>=0.80 OR last15ms peak>=0.85 OR last50ms RMS>=0.25 · "
    "HARD_CUT(WARN, strict→FAIL): last2ms mean|a|>=0.08 OR |a[-1]|>=0.08"
)


def _tail_read_wav(path) -> tuple | None:
    """16-bit PCM WAV → (channels: list[list[float]], rate). 마지막 400ms 만 읽는다."""
    import array as _array
    import wave as _wave
    try:
        with _wave.open(str(path), "rb") as wf:
            ch = max(1, wf.getnchannels())
            sw = wf.getsampwidth()
            rate = wf.getframerate()
            n = wf.getnframes()
            if sw != 2 or n <= 0 or rate <= 0:
                return None
            take = min(n, max(1, int(rate * 0.4)))
            wf.setpos(n - take)
            raw = wf.readframes(take)
    except Exception:  # noqa: BLE001
        return None
    a = _array.array("h")
    a.frombytes(raw)
    if sys.byteorder != "little":
        a.byteswap()
    frames = len(a) // ch
    if frames <= 0:
        return None
    chans: list[list[float]] = []
    for c in range(ch):
        chans.append([a[i * ch + c] / 32768.0 for i in range(frames)])
    return chans, rate


def tail_noise_metrics(path) -> dict | None:
    """오디오 파일 끝부분 실측 — 치직(FAIL) · 하드컷(WARN) 판정. 읽기 실패는 None.

    반환 키: status(FAIL/WARN/PASS) · last10ms_pk · last15ms_pk · rms50 · max_jump ·
    end_abs · mean_abs_2ms · critical(list) · hard_cut(list) · window_s · rate
    """
    import math as _math
    got = _tail_read_wav(path)
    if got is None:
        return None
    chans, rate = got
    worst = {"l10": 0.0, "l15": 0.0, "r50": 0.0, "jump": 0.0, "end": 0.0, "ma2": 0.0}

    def _k(ms: int, n: int) -> int:
        return max(1, min(n, int(round(rate * ms / 1000.0))))

    for x in chans:
        n = len(x)
        k10, k15, k50 = _k(10, n), _k(15, n), _k(50, n)
        k200, k2 = _k(200, n), _k(2, n)
        l10 = max((abs(v) for v in x[-k10:]), default=0.0)
        l15 = max((abs(v) for v in x[-k15:]), default=0.0)
        seg50 = x[-k50:]
        r50 = _math.sqrt(sum(v * v for v in seg50) / max(1, len(seg50)))
        seg = x[-k200:]
        jump = max((abs(seg[i] - seg[i - 1]) for i in range(1, len(seg))), default=0.0)
        seg2 = x[-k2:]
        ma2 = sum(abs(v) for v in seg2) / max(1, len(seg2))
        end = abs(x[-1])
        worst["l10"] = max(worst["l10"], l10)
        worst["l15"] = max(worst["l15"], l15)
        worst["r50"] = max(worst["r50"], r50)
        worst["jump"] = max(worst["jump"], jump)
        worst["end"] = max(worst["end"], end)
        worst["ma2"] = max(worst["ma2"], ma2)
    critical: list[str] = []
    if worst["jump"] >= TAIL_CRIT_MAX_JUMP:
        critical.append(f"max_jump_200ms {worst['jump']:.3f} >= {TAIL_CRIT_MAX_JUMP:.2f}")
    if worst["l15"] >= TAIL_CRIT_LAST15_PEAK:
        critical.append(f"last15ms_peak {worst['l15']:.3f} >= {TAIL_CRIT_LAST15_PEAK:.2f}")
    if worst["r50"] >= TAIL_CRIT_RMS50:
        critical.append(f"rms50ms {worst['r50']:.3f} >= {TAIL_CRIT_RMS50:.2f}")
    hard_cut: list[str] = []
    if worst["ma2"] >= TAIL_CUT_MEAN_ABS:
        hard_cut.append(f"mean_abs_2ms {worst['ma2']:.3f} >= {TAIL_CUT_MEAN_ABS:.2f}")
    if worst["end"] >= TAIL_CUT_END_ABS:
        hard_cut.append(f"end_abs {worst['end']:.3f} >= {TAIL_CUT_END_ABS:.2f}")
    return {
        "status": "FAIL" if critical else ("WARN" if hard_cut else "PASS"),
        "last10ms_pk": round(worst["l10"], 4),
        "last15ms_pk": round(worst["l15"], 4),
        "rms50": round(worst["r50"], 4),
        "max_jump": round(worst["jump"], 4),
        "end_abs": round(worst["end"], 4),
        "mean_abs_2ms": round(worst["ma2"], 4),
        "critical": critical,
        "hard_cut": hard_cut,
        "window_s": round(len(chans[0]) / float(rate), 3),
        "rate": rate,
    }


def check_audio_tail_noise(job: dict | None = None, paths: list | None = None,
                           strict: bool = False) -> dict:
    """씬별 오디오 끝부분 치직/클리핑·하드컷 게이트 (2026-12-24 v2.5.0).

    job 의 `job.audio` · `scenes[].audio` 또는 `paths=[(index, id, Path) …]` 를 본다.
    CRITICAL(치직/클리핑) → errors → precheck/postcheck FAIL(exit 2). 절대 페이드로 숨기지 않는다.
    HARD CUT(페이드 없는 절단) → warnings(엔진이 18ms 페이드아웃 자동 적용) · strict=True 면 errors.
    """
    errors, warns, info = [], [], []
    job = job or {}
    no_audio_rows: list[dict] = []
    if paths is None:
        pairs = _audio_paths(job)
        _have = {i for i, _, _ in pairs}
        _sc_all = job.get(job.get("_scenes_key") or "scenes") or []
        no_audio_rows = [{"scene": i + 1, "id": str((sc or {}).get("id") or f"scene {i + 1}"),
                          "file": "", "path": "", "status": "SKIP", "note": "no audio"}
                         for i, sc in enumerate(_sc_all) if i not in _have]
    else:
        pairs = []
        for k, it in enumerate(paths or []):
            if isinstance(it, (tuple, list)) and len(it) >= 3:
                pairs.append((int(it[0]), str(it[1]), Path(it[2]).expanduser()))
            elif isinstance(it, (tuple, list)) and len(it) == 2:
                pairs.append((k, str(it[0]), Path(it[1]).expanduser()))
            elif it:
                pairs.append((k, Path(str(it)).stem, Path(str(it)).expanduser()))
    rows: list[dict] = []
    detected: list[dict] = []
    hard_cuts: list[dict] = []
    missing = unreadable = analyzed = 0
    base_ret = {"thresholds": dict(TAIL_NOISE_THRESHOLDS), "rule_version": TAIL_NOISE_RULE_VERSION,
                "note": TAIL_NOISE_NOTE}
    if not pairs:
        info.append("오디오 파일 목록(job.audio · scenes[].audio)이 없어 끝부분 노이즈 검사를 건너뜀")
        return {"status": "SKIP", "errors": [], "warnings": [], "info": info, "rows": [],
                "detected": [], "hard_cuts": [],
                "counts": {"checked": 0, "detected": 0, "hard_cut": 0, "missing": 0, "unreadable": 0},
                **base_ret}
    for i, sid, p in pairs:
        base = {"scene": i + 1, "id": sid, "file": p.name, "path": str(p)}
        if not p.exists():
            missing += 1
            rows.append({**base, "status": "SKIP", "note": "missing"})
            continue
        m = tail_noise_metrics(str(p))
        if m is None:
            unreadable += 1
            rows.append({**base, "status": "SKIP", "note": "unreadable(16bit PCM WAV 아님)"})
            continue
        analyzed += 1
        rows.append({**base, **m})
        if m["status"] == "FAIL":
            item = {"type": "audio_tail_noise", "field": sid, "file": str(p),
                    "last10ms_pk": m["last10ms_pk"], "last15ms_pk": m["last15ms_pk"],
                    "rms50": m["rms50"], "max_jump": m["max_jump"], "end_abs": m["end_abs"],
                    "mean_abs_2ms": m["mean_abs_2ms"], "reasons": m["critical"],
                    "message": (f"{sid} 오디오 끝부분 치직/클리핑 노이즈 — last10ms_pk "
                                f"{m['last10ms_pk']:.3f} · rms50 {m['rms50']:.3f} · max_jump "
                                f"{m['max_jump']:.3f} (" + "; ".join(m["critical"]) + ")")}
            errors.append(item)
            detected.append({k: item[k] for k in ("field", "file", "last10ms_pk", "last15ms_pk",
                                                  "rms50", "max_jump", "end_abs", "mean_abs_2ms",
                                                  "reasons")})
        elif m["status"] == "WARN":
            item = {"type": "audio_tail_cut", "field": sid, "file": str(p),
                    "last10ms_pk": m["last10ms_pk"], "rms50": m["rms50"], "max_jump": m["max_jump"],
                    "end_abs": m["end_abs"], "mean_abs_2ms": m["mean_abs_2ms"], "reasons": m["hard_cut"],
                    "message": (f"{sid} 오디오 끝이 페이드아웃 없이 잘림(하드컷) — |a[-1]| "
                                f"{m['end_abs']:.3f} · last2ms 평균|a| {m['mean_abs_2ms']:.3f} ("
                                + "; ".join(m["hard_cut"]) + ")")}
            (errors if strict else warns).append(item)
            hard_cuts.append({k: item[k] for k in ("field", "file", "last10ms_pk", "rms50", "max_jump",
                                                   "end_abs", "mean_abs_2ms", "reasons")})
    if missing:
        info.append(f"오디오 파일 {missing}개가 로컬에 없어 끝부분 노이즈 검사 제외")
    if unreadable:
        warns.append({"type": "audio_tail_unreadable", "field": "job",
                      "message": f"끝부분 노이즈를 읽지 못한 오디오 {unreadable}개(16bit PCM WAV 아님)"})
    if no_audio_rows:
        rows.extend(no_audio_rows)
        rows.sort(key=lambda r: (r.get("scene") is None, r.get("scene") or 0))
    status = "FAIL" if errors else ("WARN" if warns else ("PASS" if analyzed else "SKIP"))
    if analyzed:
        info.append(f"오디오 끝부분 노이즈 검사 {analyzed}컷 — 치직/클리핑 {len(detected)}컷"
                    + (f" ({', '.join(d['field'] for d in detected[:12])}"
                       f"{'…' if len(detected) > 12 else ''})" if detected else "")
                    + f" · 하드컷 {len(hard_cuts)}컷")
    return {"status": status, "errors": errors, "warnings": warns, "info": info, "rows": rows,
            "detected": detected, "hard_cuts": hard_cuts,
            "counts": {"checked": analyzed, "detected": len(detected), "hard_cut": len(hard_cuts),
                       "missing": missing, "unreadable": unreadable}, **base_ret}


# ══════════════════════════════════════════════════════════════════════
# 5-2c. v2.7.0 (2026-12-29) 음성 경계 끝단 RMS · 다음 컷 번짐 검사
#   · 컷 끝 60ms RMS 가 높으면(페이드 없이 잘림) WARN  · 다음 컷 머리 60ms 가 높고 앞 컷 끝도 높으면 번짐 의심 WARN
#   · 기본 WARN(기존 통과 잡 회귀 없음) · job strict_voice_boundary=true 면 FAIL.
# ══════════════════════════════════════════════════════════════════════
VOICE_BOUNDARY_RULE_VERSION = "1.0.0"
VOICE_BOUNDARY_TAIL_RMS_DB = -32.0     # 이보다 위면 끝단이 안 닫혔다고 본다
VOICE_BOUNDARY_HEAD_RMS_DB = -30.0     # 다음 컷 머리가 이보다 위이고 앞 끝도 높으면 번짐 의심


def _wav_edge_rms(path, head_ms: int = 60, tail_ms: int = 60) -> tuple[float | None, float | None]:
    """WAV 첫 head_ms · 마지막 tail_ms 의 전체 채널 RMS(dBFS) — 16bit PCM 만, 아니면 (None, None)."""
    import array as _array
    import wave as _wave
    try:
        with _wave.open(str(path), "rb") as wf:
            ch = max(1, wf.getnchannels())
            sw = wf.getsampwidth()
            rate = wf.getframerate()
            n = wf.getnframes()
            if sw != 2 or n <= 0 or rate <= 0:
                return None, None
            kh = min(n, max(1, int(round(rate * head_ms / 1000.0))))
            wf.setpos(0)
            raw_h = wf.readframes(kh)
            kt = min(n, max(1, int(round(rate * tail_ms / 1000.0))))
            wf.setpos(n - kt)
            raw_t = wf.readframes(kt)
    except Exception:  # noqa: BLE001
        return None, None

    def _db(raw: bytes) -> float | None:
        a = _array.array("h")
        a.frombytes(raw)
        if sys.byteorder != "little":
            a.byteswap()
        if not a:
            return None
        rms = math.sqrt(sum((v / 32768.0) ** 2 for v in a) / len(a))
        return round(20.0 * math.log10(max(rms, 1e-9)), 2)

    return _db(raw_h), _db(raw_t)


def check_voice_boundary(job: dict | None = None, paths: list | None = None, strict: bool = False) -> dict:
    """음성 경계 게이트 — 전 컷(마지막 포함) 끝단 RMS · 다음 컷 시작부 번짐을 검사한다."""
    errors: list[dict] = []
    warns: list[dict] = []
    info: list[str] = []
    rows: list[dict] = []
    if paths is None:
        pairs = _audio_paths(job or {})
    else:
        pairs = []
        for k, it in enumerate(paths or []):
            if isinstance(it, (tuple, list)) and len(it) >= 3:
                pairs.append((int(it[0]), str(it[1]), Path(it[2]).expanduser()))
            elif it:
                pairs.append((k, Path(str(it)).stem, Path(str(it)).expanduser()))
    if not pairs:
        return {"status": "SKIP", "errors": [], "warnings": [], "info": ["오디오 목록 없음 — 음성 경계 검사 생략"],
                "rows": [], "counts": {"checked": 0, "tail_high": 0, "bleed": 0}, "rule_version": VOICE_BOUNDARY_RULE_VERSION}
    tail_high = 0
    bleed = 0
    checked = 0
    prev_id = None
    prev_tail = None
    for _i, sid, p in pairs:
        if not p.exists():
            rows.append({"id": sid, "status": "SKIP", "note": "missing"})
            prev_id, prev_tail = None, None
            continue
        head_db, tail_db = _wav_edge_rms(p)
        if head_db is None and tail_db is None:
            rows.append({"id": sid, "status": "SKIP", "note": "unreadable"})
            prev_id, prev_tail = None, None
            continue
        checked += 1
        row = {"id": sid, "file": p.name, "head_rms_db": head_db, "tail_rms_db": tail_db,
               "status": "PASS", "flags": []}
        if tail_db is not None and tail_db > VOICE_BOUNDARY_TAIL_RMS_DB:
            tail_high += 1
            row["flags"].append("tail_high")
            item = {"type": "voice_tail_high", "field": sid,
                    "message": f"[{sid}] 컷 끝 60ms RMS {tail_db:.1f}dBFS > {VOICE_BOUNDARY_TAIL_RMS_DB:g} — 페이드 없이 잘렸을 수 있음"}
            (errors if strict else warns).append(item)
        if prev_id is not None and head_db is not None and head_db > VOICE_BOUNDARY_HEAD_RMS_DB and (prev_tail or -99) > -35.0:
            bleed += 1
            row["flags"].append("head_bleed_suspect")
            item = {"type": "voice_bleed", "field": sid,
                    "message": f"[{prev_id}→{sid}] 다음 컷 머리 60ms RMS {head_db:.1f}dBFS · 앞 컷 끝 {prev_tail:.1f}dBFS — 끝음절 번짐 의심"}
            (errors if strict else warns).append(item)
        if row["flags"]:
            row["status"] = "FAIL" if strict else "WARN"
        rows.append(row)
        prev_id, prev_tail = sid, tail_db
    if checked:
        info.append(f"음성 경계 검사 {checked}컷 — 끝단 RMS 높음 {tail_high}컷 · 다음 컷 번짐 의심 {bleed}컷")
    status = "FAIL" if errors else ("WARN" if warns else ("PASS" if checked else "SKIP"))
    return {"status": status, "errors": errors, "warnings": warns, "info": info, "rows": rows,
            "counts": {"checked": checked, "tail_high": tail_high, "bleed": bleed},
            "thresholds": {"tail_rms_db": VOICE_BOUNDARY_TAIL_RMS_DB, "head_rms_db": VOICE_BOUNDARY_HEAD_RMS_DB},
            "rule_version": VOICE_BOUNDARY_RULE_VERSION, "strict": bool(strict)}


def tail_noise_fade_wav(src, dst, fade_ms: float = 18.0) -> dict | None:
    """일반 말끝 하드컷용 18ms 코사인 페이드아웃 **사본** — 치직(CRITICAL)에는 쓰지 않는다.

    원본은 건드리지 않는다. dst 의 마지막 fade_ms 구간을 0.5*(1+cos(πt)) 로 닫아 마지막 샘플이
    정확히 0 이 되게 한다. 반환: {src, dst, fade_ms, before, after}. 실패 시 None.
    """
    import array as _array
    import math as _math
    import wave as _wave
    src, dst = Path(src), Path(dst)
    try:
        with _wave.open(str(src), "rb") as wf:
            ch = max(1, wf.getnchannels())
            sw = wf.getsampwidth()
            rate = wf.getframerate()
            n = wf.getnframes()
            raw = wf.readframes(n)
    except Exception:  # noqa: BLE001
        return None
    if sw != 2 or not raw or rate <= 0:
        return None
    before = tail_noise_metrics(src)
    a = _array.array("h")
    a.frombytes(raw)
    if sys.byteorder != "little":
        a.byteswap()
    frames = len(a) // ch
    nf = min(frames, max(1, int(round(rate * fade_ms / 1000.0))))
    for j in range(nf):
        g = 0.0 if nf <= 1 else 0.5 * (1.0 + _math.cos(_math.pi * j / float(nf - 1)))
        base = (frames - nf + j) * ch
        for c in range(ch):
            a[base + c] = int(a[base + c] * g)
    if sys.byteorder != "little":
        a.byteswap()
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with _wave.open(str(dst), "wb") as wf:
            wf.setnchannels(ch)
            wf.setsampwidth(sw)
            wf.setframerate(rate)
            wf.writeframes(a.tobytes())
    except Exception:  # noqa: BLE001
        return None
    after = tail_noise_metrics(dst)
    return {"src": str(src), "dst": str(dst), "fade_ms": round(nf * 1000.0 / rate, 2),
            "before": before, "after": after}


# ════════════════════════════════════════════════════════════════════════
# 5-3. 입 패치(part) 카메라 정합 검사 (2026-12-18)
#   카메라 변환(중/팬/펀치/아웃·스냅·인서트)이 걸린 프레임 기준으로
#   ① 패치 박스가 화면 밖으로 잘리는가 ② PNG 실제 크기와 w_ratio/h_ratio 선언이 맞는가
#   ③ 서로 다른 패치의 불투명 영역이 겹치는가(이중 페더 이음매) 를 본다.
# ══════════════════════════════════════════════════════════════════════
CAMERA_KNOWN_KEYS = {
    "mode", "from", "to", "zoom", "zoom_from", "zoom_to", "focus_x", "focus_y",
    "settle", "settle_dur", "snap_dur", "overshoot", "ramp", "drift", "direction",
    "at", "whip_dur", "from_offset", "whip_out", "shake_amp", "shake_freq",
    "shake_decay", "shake_at", "shake_axis", "shake_rot", "shutter", "max_blur",
    "ease", "note",
}
_PNG_BOX_CACHE: dict[str, tuple | None] = {}


def _local_media(raw) -> Path | None:
    """job 의 로컬 경로('~/…' · '/data/…' · 'file:///…')를 Path 로. 원격·인라인은 None."""
    s = str(raw or "").strip()
    if not s or s.startswith(("data:", "http://", "https://")):
        return None
    if s.startswith("file://"):
        s = s[7:]
    try:
        return Path(s).expanduser()
    except Exception:  # noqa: BLE001
        return None


def _png_probe(path: Path) -> tuple | None:
    """(폭, 높이, 불투명 bbox) — 알파가 있으면 실제로 그려지는 영역까지. 실패는 None."""
    key = str(path)
    if key in _PNG_BOX_CACHE:
        return _PNG_BOX_CACHE[key]
    out = None
    try:
        from PIL import Image
        im = Image.open(path)
        w, h = im.size
        if "A" not in im.getbands():
            out = (w, h, (0, 0, w, h))
        else:
            a = im.convert("RGBA").getchannel("A")
            bbox = a.point(lambda v: 255 if v > 24 else 0).getbbox()
            out = (w, h, bbox or (0, 0, w, h))
        im.close()
    except Exception:  # noqa: BLE001
        out = None
    _PNG_BOX_CACHE[key] = out
    return out


def _cam_view(t: float, dur: float, mode: str, cam: dict, base_w: float, base_h: float,
              W: int, H: int) -> dict:
    """엔진과 같은 카메라 창 — wattasi_fx 가 있으면 그것을 쓰고, 없으면 단순 대체."""
    try:
        import wattasi_fx as _wf  # 엔진 폴더의 같은 모듈
        if hasattr(_wf, "camera_view"):
            return _wf.camera_view(t, dur, mode, cam, base_w, base_h, W, H)
    except Exception:  # noqa: BLE001
        pass
    z = cam.get("zoom") if cam.get("zoom") is not None else (cam.get("to") or cam.get("zoom_to"))
    try:
        z = max(1.0, float(z if z is not None else 1.0))
    except (TypeError, ValueError):
        z = 1.0
    try:
        fx = float(cam.get("focus_x") if cam.get("focus_x") is not None else 0.5)
        fy = float(cam.get("focus_y") if cam.get("focus_y") is not None else 0.5)
    except (TypeError, ValueError):
        fx = fy = 0.5
    cw, ch = base_w / z, base_h / z
    cx = min(max(fx * base_w - cw / 2, 0.0), max(0.0, base_w - cw))
    cy = min(max(fy * base_h - ch / 2, 0.0), max(0.0, base_h - ch))
    return {"z": z, "cx": cx, "cy": cy, "cw": cw, "ch": ch,
            "kw": W / cw if cw > 0 else 1.0, "kh": H / ch if ch > 0 else 1.0}


def _part_specs(sc: dict) -> list[dict]:
    """장면의 표정 파츠(입 패치) 목록 — 엔진(wattasi_fx.part_specs)과 같은 키."""
    out: list[dict] = []
    for key in ("parts", "face_parts", "expression_parts"):
        raw = sc.get(key)
        if isinstance(raw, dict):
            out.append(raw)
        elif isinstance(raw, list):
            out.extend(x for x in raw if isinstance(x, dict))
    return out


def _base_size(sc: dict, W: int, H: int) -> tuple[float, float]:
    """장면 배경의 기준판(cover-fit) 크기 — 엔진 kenburns 와 같은 규칙. 모르면 프레임 크기."""
    p = _local_media(sc.get("image"))
    if p is not None and p.exists():
        try:
            from PIL import Image
            with Image.open(p) as im:
                iw, ih = im.size
            scl = max(W / iw, H / ih)
            if scl > 0.999:
                return float(max(1, int(iw * scl + 0.5))), float(max(1, int(ih * scl + 0.5)))
            return float(iw), float(ih)
        except Exception:  # noqa: BLE001
            pass
    return float(W), float(H)


def _variant_list(spec: dict) -> list[dict]:
    """파츠 하나의 변형(variants/frames) 목록 — 문자열 하나도 dict 로 감싼다."""
    vraw = spec.get("variants") or spec.get("frames")
    if not isinstance(vraw, list) or not vraw:
        vraw = [{"src": spec.get("src") or spec.get("image")}]
    return [v if isinstance(v, dict) else {"src": v} for v in vraw]


def _patch_alpha_stats(path: Path) -> tuple | None:
    """(폭, 높이, 불투명 bbox, 불투명 픽셀 수) — 알파 없는 그림은 전체를 불투명으로 본다."""
    key = str(path)
    if key in _PNG_BOX_CACHE:
        return _PNG_BOX_CACHE[key]
    out = None
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
            if "A" not in im.getbands():
                out = (w, h, (0, 0, w, h), w * h)
            else:
                a = im.convert("RGBA").getchannel("A")
                mask = a.point(lambda v: 255 if v > 24 else 0)
                bbox = mask.getbbox()
                n_opaque = sum(1 for v in mask.getdata() if v)
                out = (w, h, bbox or (0, 0, w, h), n_opaque)
    except Exception:  # noqa: BLE001
        out = None
    _PNG_BOX_CACHE[key] = out
    return out


def _patch_seam_metrics(patch_path: Path, base: "object", px0: float, py0: float,
                        w_px: float, h_px: float, sx: float, sy: float,
                        max_shift: int = 4) -> tuple | None:
    """패치 **페더 경계**(알파 1~80)가 배경과 얼마나 어긋나는지 — (dx, dy, 평균차, 큰차%).

    패치는 같은 판본의 배경을 그대로 오려 만든 것이라 경계에서는 배경과 거의 같아야 한다.
    - 선언 위치 기준으로 최대 ±max_shift px 밀어 보며 가장 잘 맞는 위치를 찾는다.
      가장 잘 맞는 위치가 2px 넘게 벗어나 있으면 **박스가 어긋나 패치를 잘못 붙이는 것**이다.
    - 그 최적 위치에서도 차이가 크면(다른 판본·순백 보정 불일치) 이음매가 보인다.
    실측(EP11 42장): 정상 패치는 dx=dy=0 · 평균차 0~8 · 큰차 0~5%.
    """
    try:
        import numpy as np
        from PIL import Image
        patch = Image.open(patch_path).convert("RGBA")
        pw, ph = patch.size
        bx0 = int(round(px0 * sx))
        by0 = int(round(py0 * sy))
        bx1 = bx0 + max(1, int(round(w_px * sx)))
        by1 = by0 + max(1, int(round(h_px * sy)))
        bw, bh = base.size
        mx = int(max(0, min(max_shift, bx0, bw - bx1)))
        my = int(max(0, min(max_shift, by0, bh - by1)))
        reg = base.crop((bx0 - mx, by0 - my, bx1 + mx, by1 + my))
        reg = reg.resize((pw + 2 * mx, ph + 2 * my), Image.Resampling.BILINEAR)
        pa = np.asarray(patch, dtype=np.int16)
        rb = np.asarray(reg.convert("RGB"), dtype=np.int16)
        ring = (pa[:, :, 3] > 0) & (pa[:, :, 3] <= 80)
        if not ring.any():
            return None
        d0 = np.abs(rb[my: my + ph, mx: mx + pw] - pa[:, :, :3]).max(axis=2)
        mean0 = float(d0[ring].mean())
        bad0 = float((d0[ring] > 40).mean() * 100.0)
        best = (1e9, 0, 0, 0.0)
        for dy in range(-my, my + 1):
            for dx in range(-mx, mx + 1):
                sub = rb[my + dy: my + dy + ph, mx + dx: mx + dx + pw]
                if sub.shape[:2] != (ph, pw):
                    continue
                d = np.abs(sub - pa[:, :, :3]).max(axis=2)
                mean_d = float(d[ring].mean())
                if mean_d < best[0]:
                    best = (mean_d, dx, dy, float((d[ring] > 40).mean() * 100.0))
        return best[1], best[2], best[0], best[3], mean0, bad0
    except Exception:  # noqa: BLE001
        return None


def check_patch_camera(job: dict) -> dict:
    """입 패치(parts) 카메라 정합 — 패치가 얼굴을 따라가는지·이음매가 생기는지 본다.

    ① `patch_follow` — 카메라가 움직이는 컷(줌·팬·펀치·아웃·스냅·인서트·휘프)에 패치를 붙였는데
       `parts_follow_camera` 가 꺼져 있으면 패치만 제자리에 남아 얼굴에서 떨어진다 → 오류.
    ② `patch_seam` — 패치 페더 경계가 배경과 어긋남(박스 오프셋·다른 판본에서 만든 패치) → 오류.
       ±4px 밀어 보며 가장 잘 맞는 위치를 찾아 2px 초과면 오류, 최적 위치에서도 차이가 크면 오류.
    ③ `patch_size` — PNG 실제 크기와 w_ratio/h_ratio 선언이 다름(늘어나 붙는다) → 오류.
    ④ `patch_overlap` — 서로 다른 패치의 불투명 영역이 겹침(이중 페더 이음매) → 오류.
    ⑤ `patch_clip` — 카메라 확대·이동으로 패치가 화면 밖으로 나감. 화면 밖은 원래 안 보이므로
       오류가 아니라 정보로만 남긴다(입 전체가 화면 밖이면 경고).
    """
    errors, warns, info = [], [], []
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    res = str(job.get("resolution") or "1080p")
    W, H = (1920, 1080) if res.startswith("1080") else (1280, 720)
    n_scenes = n_parts = n_frames = n_seam = 0
    missing = 0
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        specs = _part_specs(sc)
        if not specs:
            continue
        n_scenes += 1
        cam_raw = sc.get("camera")
        if isinstance(cam_raw, dict):
            unknown = [k for k in cam_raw if k not in CAMERA_KNOWN_KEYS]
            if unknown:
                warns.append({"type": "camera_key", "field": sid,
                              "message": f"{i + 1}번 장면 카메라 키 {unknown} 는 엔진이 읽지 않음"
                                         f"(무시되어 기본값으로 렌더된다)"})
            cam = cam_raw
            mode = str(cam.get("mode") or sc.get("kenburns") or "in")
        elif isinstance(cam_raw, str) and cam_raw.strip():
            cam, mode = {"mode": cam_raw.strip()}, cam_raw.strip()
        else:
            cam, mode = {}, str(sc.get("kenburns") or "in")
        follow = bool(sc.get("parts_follow_camera"))
        try:
            dur = float(sc.get("seconds") or 4.5)
        except (TypeError, ValueError):
            dur = 4.5
        bw, bh = _base_size(sc, W, H)
        sx, sy = bw / float(W), bh / float(H)
        bg = None
        if cam or follow:
            try:
                from PIL import Image
                img_p = _local_media(sc.get("image"))
                if img_p is not None and img_p.exists():
                    bg = Image.open(img_p).convert("RGB")
                    if bg.size != (int(bw), int(bh)):
                        bg = bg.resize((int(bw), int(bh)), Image.Resampling.BILINEAR)
            except Exception:  # noqa: BLE001
                bg = None
        # 카메라가 움직이는데 패치가 따라가지 않으면 그 자체가 이탈이다(①)
        zs = []
        if isinstance(cam, dict):
            for k in ("zoom", "to", "zoom_to", "from", "zoom_from"):
                if cam.get(k) not in (None, ""):
                    try:
                        zs.append(float(cam[k]))
                    except (TypeError, ValueError):
                        pass
        if not zs:
            try:
                v_mid = _cam_view(dur * 0.5, dur, mode, cam, bw, bh, W, H)
                zs.append(float(v_mid["z"]))
            except Exception:  # noqa: BLE001
                pass
        moves = bool(zs) and max(zs) > 1.02
        if moves and not follow:
            errors.append({"type": "patch_follow", "field": sid,
                           "message": f"{i + 1}번 장면 카메라 {mode} zoom {max(zs):g} 인데 "
                                      f"'parts_follow_camera' 가 꺼져 있음 — 패치가 얼굴을 안 따라간다"})
        boxes_at: dict[str, list[tuple[float, float, float, float]]] = {}
        for k, spec in enumerate(specs):
            n_parts += 1
            tag = str(spec.get("id") or spec.get("name") or f"part{k + 1}")
            variants = _variant_list(spec)
            # ② 이음매 — 알파가 있는 변형(보통 _open)으로 페더 경계를 본다
            seam_src = next((v.get("src") or v.get("image") for v in variants
                             if "_open" in str(v.get("src") or v.get("image") or "")), None)
            seam_src = seam_src or (variants[0].get("src") or variants[0].get("image"))
            p = _local_media(seam_src)
            if p is None or not p.exists():
                missing += 1
                if missing <= 4:
                    warns.append({"type": "patch_missing", "field": sid,
                                  "message": f"{i + 1}번 장면 '{tag}' 패치 파일을 찾을 수 없음: {seam_src}"
                                             f" — 카메라 정합 검사 불가"})
                continue
            stats = _patch_alpha_stats(p)
            if not stats:
                warns.append({"type": "patch_probe", "field": sid,
                              "message": f"{i + 1}번 장면 '{tag}' 패치를 열 수 없음: {p.name}"})
                continue
            pw, ph, obox, n_opaque = stats
            try:
                xr = float(spec.get("x_ratio") if spec.get("x_ratio") is not None else 0.0)
                yr = float(spec.get("y_ratio") if spec.get("y_ratio") is not None else 0.0)
            except (TypeError, ValueError):
                xr = yr = 0.0
            wr_raw, hr_raw = spec.get("w_ratio"), spec.get("h_ratio")
            # ③ 선언 비율 ↔ PNG 실제 크기
            try:
                if wr_raw not in (None, ""):
                    want_w = float(wr_raw) * W
                    if abs(pw - want_w) > max(2.0, 0.015 * pw):
                        errors.append({"type": "patch_size", "field": sid,
                                       "message": f"{i + 1}번 장면 '{tag}' 패치 폭 {pw}px vs 선언 "
                                                  f"w_ratio {float(wr_raw):.4f}(={want_w:.0f}px) — 패치가 늘어나 붙는다"})
                if hr_raw not in (None, ""):
                    want_h = float(hr_raw) * H
                    if abs(ph - want_h) > max(2.0, 0.015 * ph):
                        errors.append({"type": "patch_size", "field": sid,
                                       "message": f"{i + 1}번 장면 '{tag}' 패치 높이 {ph}px vs 선언 "
                                                  f"h_ratio {float(hr_raw):.4f}(={want_h:.0f}px)"})
            except (TypeError, ValueError):
                pass
            w_px = float(wr_raw) * W if wr_raw not in (None, "") else float(pw)
            h_px = float(hr_raw) * H if hr_raw not in (None, "") else (float(ph) * w_px / max(1.0, float(pw)))
            anchor = str(spec.get("anchor") or "top_left").strip().lower()
            if anchor == "center":
                px0, py0 = xr * W - w_px / 2, yr * H - h_px / 2
            elif anchor == "bottom_center":
                px0, py0 = xr * W - w_px / 2, yr * H - h_px
            else:
                px0, py0 = xr * W, yr * H
            if n_opaque > 0 and bg is not None:
                seam = _patch_seam_metrics(p, bg, px0, py0, w_px, h_px, sx, sy)
                if seam is not None:
                    n_seam += 1
                    dx, dy, mean_best, bad_best, mean0, bad0 = seam
                    # 배경을 그대로 오린 패치인가? (그래야 오프셋·판본 차이를 자동 판정할 수 있다)
                    crop_like = mean0 <= 25.0 and bad0 <= 20.0
                    if crop_like and (abs(dx) > 2 or abs(dy) > 2):
                        errors.append({"type": "patch_seam", "field": sid,
                                       "message": f"{i + 1}번 장면 '{tag}' 패치가 선언 위치에서 "
                                                  f"{dx:+d},{dy:+d}px 어긋남 — 이 위치에 붙으면 입이 밀려 "
                                                  f"이음새가 보인다(박스 좌표 확인)",
                                       "dx": dx, "dy": dy})
                    elif crop_like and (mean0 > 15.0 or bad0 > 12.0):
                        errors.append({"type": "patch_seam", "field": sid,
                                       "message": f"{i + 1}번 장면 '{tag}' 패치 페더 경계가 배경과 어긋남 "
                                                  f"(평균차 {mean0:.1f} · 큰차 {bad0:.1f}%) — "
                                                  f"다른 판본에서 만든 패치(이음새 보임)",
                                       "mean_diff": round(mean0, 1), "bad_pct": round(bad0, 1)})
                    elif crop_like and mean0 > 10.0:
                        warns.append({"type": "patch_seam", "field": sid,
                                      "message": f"{i + 1}번 장면 '{tag}' 패치 경계 차이가 조금 큼 "
                                                 f"(평균차 {mean0:.1f} · 큰차 {bad0:.1f}%) — 박스·판본 재확인"})
                    elif not crop_like:
                        warns.append({"type": "patch_seam", "field": sid,
                                      "message": f"{i + 1}번 장면 '{tag}' 패치 경계가 배경과 크게 다름 "
                                                 f"(평균차 {mean0:.1f} · 큰차 {bad0:.1f}%) — 직접 그린 패치이거나 "
                                                 f"다른 컷의 패치일 수 있음(눈검수)"})
            if spec.get("rotation") not in (None, "", 0, 0.0):
                info.append(f"{i + 1}번 장면 '{tag}' 회전 {spec.get('rotation')}° — 회전으로 커지는 만큼은 검사에 안 넣음")
            if not follow:
                continue
            # ⑤ 카메라 변환 후 위치(프레임 좌표) — 화면 밖은 정보로만
            for frac in (0.05, 0.3, 0.6, 0.9):
                t = dur * frac
                v = _cam_view(t, dur, mode, cam, bw, bh, W, H)
                x0 = (px0 * sx - v["cx"]) * v["kw"]
                y0 = (py0 * sy - v["cy"]) * v["kh"]
                x1 = ((px0 + w_px) * sx - v["cx"]) * v["kw"]
                y1 = ((py0 + h_px) * sy - v["cy"]) * v["kh"]
                n_frames += 1
                # ④ 불투명(입) 영역이 화면에 남아 있는가 — 겹침 계산용 좌표도 같이 만든다
                ox0 = x0 + obox[0] * v["kw"] * sx
                oy0 = y0 + obox[1] * v["kh"] * sy
                ox1 = x0 + obox[2] * v["kw"] * sx
                oy1 = y0 + obox[3] * v["kh"] * sy
                boxes_at.setdefault(tag, []).append((ox0, oy0, ox1, oy1))
                if ox1 < 0 or oy1 < 0 or ox0 > W or oy0 > H:
                    warns.append({"type": "patch_clip", "field": sid,
                                  "message": f"{i + 1}번 장면 '{tag}' — 카메라 {mode} {frac * 100:.0f}% 지점에서 "
                                             f"패치(입)가 화면 밖 (연출 확인)"})
        tags = list(boxes_at)
        for a in range(len(tags)):
            for b in range(a + 1, len(tags)):
                worst = 0.0
                for (ax0, ay0, ax1, ay1), (bx0, by0, bx1, by1) in zip(boxes_at[tags[a]], boxes_at[tags[b]]):
                    ix = min(ax1, bx1) - max(ax0, bx0)
                    iy = min(ay1, by1) - max(ay0, by0)
                    if ix > 0 and iy > 0:
                        worst = max(worst, min(ix, iy))
                if worst > 2.0:
                    errors.append({"type": "patch_overlap", "field": sid,
                                   "message": f"{i + 1}번 장면 패치 '{tags[a]}' ↔ '{tags[b]}' 불투명 영역이 "
                                              f"{worst:.1f}px 겹침 — 페더 경계 이음새가 생긴다(좌표 확인)"})
    if not n_scenes:
        return {"errors": errors, "warnings": warns,
                "info": ["표정 파츠(parts)를 쓰는 장면이 없어 검사 생략"], "status": "SKIP"}
    if missing > 4:
        warns.append({"type": "patch_missing", "field": "job",
                      "message": f"패치 파일 {missing}개를 찾을 수 없음(나머지도 검사 불가)"})
    info.append(f"패치 장면 {n_scenes}개 · 패치 {n_parts}개 · 이음매 검사 {n_seam}장 · "
                f"카메라 프레임 위치 {n_frames}회")
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status}


# ════════════════════════════════════════════════════════════════════════
# 2.3.0 ① 같은 장소 배경 원본 1장 재사용 검사
# ════════════════════════════════════════════════════════════════════════
BG_LOCATION_KEYS = ("location", "location_id", "bg_group", "place", "location_label", "장소")


def _bg_location_label(sc: dict) -> str:
    """장면의 장소 라벨(정규화 소문자). 없으면 빈 문자열."""
    for k in BG_LOCATION_KEYS:
        v = sc.get(k)
        if isinstance(v, str) and v.strip():
            return re.sub(r"\s+", " ", v.strip()).lower()
        if isinstance(v, (int, float)) and str(v).strip():
            return str(v).strip()
    return ""


def _bg_location_raw(sc: dict) -> str:
    for k in BG_LOCATION_KEYS:
        v = sc.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _bg_original_identity(sc: dict):
    """(식별키, 사람이 읽는 파일명) — 배경 원본 1장의 동일성. None 이면 배경 없음.

    · 명시 필드(bg_original/bg_source/…)가 있으면 그 값이 원본이다 — 크롭·줌·패닝 변형을
      같은 원본으로 묶는 용도.
    · 로컬 파일은 내용 md5, 데이터 URL·AI 프롬프트는 해시, 원격 URL 은 파일명.
    · 같은 파일을 kenburns/camera 만 바꿔 쓴 것은 원본이 같으므로 통과한다.
    """
    for k in ("bg_original", "bg_source", "bg_original_file", "source_image", "bg_base"):
        v = sc.get(k)
        if isinstance(v, str) and v.strip():
            s = v.strip()
            return ("src:" + re.sub(r"\s+", " ", s).lower(), Path(s).name or s[:60])
    spec = str(sc.get("image") or "").strip()
    if not spec:
        return None
    if spec.startswith("data:image/"):
        return ("data:" + hashlib.md5(spec.encode("utf-8")).hexdigest(), "data_url")
    if spec.startswith(("ai:", "pollinations:")):
        return ("ai:" + hashlib.md5(spec.encode("utf-8")).hexdigest(), spec[:70])
    p = _local_media(spec)
    if p is not None and p.exists() and p.is_file():
        try:
            md5 = hashlib.md5(p.read_bytes()).hexdigest()
        except OSError:
            md5 = ""
        return (("md5:" + md5) if md5 else ("file:" + str(p)), p.name)
    name = spec.split("?", 1)[0].rstrip("/").split("/")[-1] or spec[:50]
    return ("ref:" + name.lower(), name)


def check_background_reuse(job: dict) -> dict:
    """같은 장소 라벨(location/location_id/bg_group) 장면이 서로 다른 배경 원본을 쓰는지 검사.

    · 같은 장소인데 원본이 2개 이상 → WARN(기본) / job "strict_bg_reuse": true → FAIL.
    · 같은 파일의 단순 크롭·줌·패닝 변형(kenburns·camera 차이)은 같은 원본으로 본다.
    · 메시지에 문제 장소명과 서로 다른 파일 목록을 적는다.
    """
    errors, warns, info = [], [], []
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    groups: dict = {}
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        loc = _bg_location_label(sc)
        if not loc:
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        g = groups.setdefault(loc, {"label": "", "scenes": [], "files": {}, "no_image": []})
        if not g["label"]:
            g["label"] = _bg_location_raw(sc) or loc
        g["scenes"].append(sid)
        ident = _bg_original_identity(sc)
        if ident is None:
            g["no_image"].append(sid)
            continue
        key, label = ident
        f = g["files"].setdefault(key, {"label": label, "scenes": []})
        f["scenes"].append(sid)
    strict = job.get("strict_bg_reuse") is True
    problems = []
    for loc, g in groups.items():
        if len(g["files"]) <= 1:
            continue
        fl = []
        for v in g["files"].values():
            ids = v["scenes"]
            fl.append(f"{v['label']} [{','.join(ids[:4])}{'…' if len(ids) > 4 else ''}]")
        item = {
            "type": "bg_reuse", "field": g["label"], "location": g["label"],
            "files": [v["label"] for v in g["files"].values()],
            "scenes": g["scenes"], "file_count": len(g["files"]),
            "message": (f"같은 장소 '{g['label']}' 장면 {len(g['scenes'])}컷이 서로 다른 배경 원본 "
                        f"{len(g['files'])}개를 씀 — " + " / ".join(fl) +
                        (" (strict_bg_reuse → FAIL)" if strict else " (기본 WARN · strict_bg_reuse 로 FAIL)")),
        }
        (errors if strict else warns).append(item)
        problems.append(item)
    if groups:
        info.append(f"배경 재사용 검사 — 장소 라벨 {len(groups)}곳 · 불일치 {len(problems)}곳"
                    + (" (strict_bg_reuse → FAIL)" if strict else " (기본 WARN)"))
        if problems:
            info.append("같은 장소는 배경 원본 1장을 재사용해야 합니다 — 단순 크롭/줌·패닝 변형은 같은 원본으로 통과")
    else:
        info.append("장소 라벨(location/location_id/bg_group)이 없어 배경 재사용 검사 생략")
    status = "FAIL" if errors else ("WARN" if warns else ("PASS" if groups else "SKIP"))
    return {"errors": errors, "warnings": warns, "info": info, "status": status,
            "locations": len(groups), "problems": len(problems)}


# ════════════════════════════════════════════════════════════════════════
# 2.3.0 ② 배역 나이 ↔ TTS 목소리 일치 검사 (EP09 박 사장 재발 방지)
# ════════════════════════════════════════════════════════════════════════
# Gemini TTS 30 보이스 — 성별 · 연령대(공식 음색 설명 기반 분류)
#   young  : Leda(Youthful) · Aoede(Breezy) · Zephyr(Bright) · Puck(Upbeat, 젊은 남성)
#   mature : Charon/Orus/Rasalgethi/Algenib(중후한 남성) · Kore/Sulafat/Gacrux/Achernar(차분한 여성)
VOICE_GENDER_AGE = {
    "puck": ("male", "young"), "charon": ("male", "mature"), "fenrir": ("male", "adult"),
    "orus": ("male", "mature"), "algenib": ("male", "mature"), "rasalgethi": ("male", "mature"),
    "enceladus": ("male", "adult"), "iapetus": ("male", "adult"), "umbriel": ("male", "adult"),
    # 2026-12-30 (B6) — 사용자 캐스팅 확정: Algieba = 70대 노년 남성 → mature 로 분류
    #   (종전 adult 로 분류돼 60대+ 배역에 "중후한 보이스 권장" WARN 이 났다)
    "algieba": ("male", "mature"), "alnilam": ("male", "adult"), "schedar": ("male", "adult"),
    "achird": ("male", "adult"), "zubenelgenubi": ("male", "adult"), "sadachbia": ("male", "adult"),
    "sadaltager": ("male", "adult"),
    "leda": ("female", "young"), "aoede": ("female", "young"), "zephyr": ("female", "young"),
    "kore": ("female", "mature"), "sulafat": ("female", "mature"), "gacrux": ("female", "mature"),
    "achernar": ("female", "mature"),
    "callirrhoe": ("female", "adult"), "autonoe": ("female", "adult"), "despina": ("female", "adult"),
    "erinome": ("female", "adult"), "laomedeia": ("female", "adult"),
    "pulcherrima": ("female", "adult"), "vindemiatrix": ("female", "adult"),
}

VOICE_SUGGEST = {
    ("male", "mature"): "Orus / Charon / Rasalgethi / Algenib (중후한 남성)",
    ("male", "young"): "Puck / Fenrir (젊은 남성)",
    ("male", "adult"): "Fenrir / Charon / Orus / Algenib",
    ("female", "mature"): "Kore / Sulafat / Gacrux / Achernar (차분한 여성)",
    ("female", "young"): "Aoede / Leda / Zephyr (젊은 여성)",
    ("female", "adult"): "Callirrhoe / Autonoe / Despina / Erinome",
}
VOICE_AGE_KO = {"young": "젊은 톤", "adult": "성인 톤", "mature": "중후한 톤"}
VOICE_GENDER_KO = {"male": "남성", "female": "여성"}


def _voice_gender_norm(v) -> str:
    s = str(v or "").strip().lower()
    if s in ("male", "m", "man", "boy", "남", "남자", "남성"):
        return "male"
    if s in ("female", "f", "woman", "girl", "여", "여자", "여성"):
        return "female"
    return ""


def _voice_age_norm(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v) if 0 < v < 120 else None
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


def _voice_name(raw) -> str:
    """'gemini:gemini-2.5-flash-preview-tts:Aoede' · 'ko-KR-Chirp3-HD-Algenib' · 'Orus' → 소문자 이름."""
    s = str(raw or "").strip()
    if not s:
        return ""
    if ":" in s:
        s = s.split(":")[-1].strip()
    if "-" in s:
        s = s.split("-")[-1].strip()
    return re.sub(r"[^A-Za-z]", "", s).lower()


def _voice_lookup(raw):
    """목소리 이름 → (성별, 연령대). 모르는 이름이면 None."""
    n = _voice_name(raw)
    if not n:
        return None
    if n in VOICE_GENDER_AGE:
        return VOICE_GENDER_AGE[n]
    for k, v in VOICE_GENDER_AGE.items():
        if len(n) >= 4 and (k in n or n in k):
            return v
    return None


def _tts_preset_lookup(name: str) -> dict:
    """tts_presets.json 에서 프리셋 정보를 읽는다(없으면 빈 dict)."""
    nm = str(name or "").strip()
    if not nm:
        return {}
    cands = [
        QC_DIR / "tts_presets.json",
        QC_DIR.parent / "render" / "tts_presets.json",
        QC_DIR.parent / "tts_presets.json",
        Path.home() / "tablet-render/engine/tts_presets.json",
    ]
    aliases = {"main": "xgoback_main", "save": "xgoback_save", "blend": "blend_baeksutal",
               "백수탈": "blend_baeksutal", "blend38": "blend_baeksutal_38",
               "블렌드38": "blend_baeksutal_38", "백수탈38": "blend_baeksutal_38",
               "baeksutal38": "blend_baeksutal_38",
               "case404": "case404_main", "rasalgethi": "case404_main"}
    key = aliases.get(nm.lower(), nm)
    for p in cands:
        try:
            if not p.exists():
                continue
            d = json.loads(p.read_text(encoding="utf-8"))
            pr = (d.get("presets") or {})
            if key in pr:
                info = dict(pr[key] or {})
                info["_name"] = key
                return info
            for k, v in pr.items():
                if k.lower() == key.lower():
                    info = dict(v or {})
                    info["_name"] = k
                    return info
        except Exception:  # noqa: BLE001
            continue
    return {}


def _role_meta_entries(job: dict) -> list:
    """배역 메타 목록 — characters/cast/speakers/장면 메타에서 나이·성별·목소리를 모은다."""
    out: list = []
    seen: set = set()

    def _add(name, meta, source, voice_override=None):
        if not isinstance(meta, dict):
            return
        age = _voice_age_norm(meta.get("age") or meta.get("나이") or meta.get("연령"))
        gender = _voice_gender_norm(meta.get("gender") or meta.get("sex") or meta.get("성별"))
        voice = str(voice_override if voice_override is not None else
                     (meta.get("voice") or meta.get("tts_voice") or "")).strip()
        preset = str(meta.get("tts_preset") or "").strip()
        # 2026-12-23 v2.4.0 버그 수정 — gender ""(빈 문자열)는 '메타 있음'이 아니다
        has_meta = age is not None or bool(gender)
        if not has_meta and not voice and not preset:
            return
        nm = str(name or meta.get("name") or meta.get("label") or meta.get("role") or "").strip()
        key = (nm, age, gender, voice, preset, source)
        if key in seen:
            return
        seen.add(key)
        out.append({"name": nm or "(이름없음)", "age": age, "gender": gender, "voice": voice,
                    "tts_preset": preset, "source": source, "has_meta": has_meta})

    if isinstance(job.get("character"), dict):
        _add("default", job["character"], "character")
    chars = job.get("characters")
    if isinstance(chars, dict):
        for cid, spec in chars.items():
            _add(str(cid), spec, "characters")
            if isinstance(spec, dict) and spec.get("label"):
                _add(str(spec.get("label")), spec, "characters")
    elif isinstance(chars, list):
        for spec in chars:
            if isinstance(spec, dict):
                _add(str(spec.get("id") or spec.get("name") or ""), spec, "characters")
    for key in ("cast", "speakers", "speaker_meta", "voice_cast", "roles", "characters_meta"):
        raw = job.get(key)
        if isinstance(raw, dict):
            for nm, spec in raw.items():
                _add(str(nm), spec, key)
        elif isinstance(raw, list):
            for spec in raw:
                if isinstance(spec, dict):
                    _add(str(spec.get("name") or spec.get("speaker") or spec.get("role") or ""),
                         spec, key)
    return out


def _voice_judge(age, gender, voice_str):
    v = _voice_lookup(voice_str)
    if v is None:
        return None
    vg, va = v
    issues = []
    if gender and vg != gender:
        issues.append({"severity": "error", "type": "voice_gender_mismatch",
                       "detail": f"배역 {VOICE_GENDER_KO.get(gender, gender)} ↔ 목소리 {VOICE_GENDER_KO.get(vg, vg)}"})
    if age is not None:
        if age >= 40 and va == "young":
            issues.append({"severity": "error", "type": "voice_age_mismatch",
                           "detail": f"{age}세 배역에 {VOICE_AGE_KO[va]} — 40대 이상에 젊은 보이스"})
        elif age <= 35 and va == "mature":
            issues.append({"severity": "warning", "type": "voice_age_mismatch",
                           "detail": f"{age}세 배역에 {VOICE_AGE_KO[va]} — 의도한 배역인지 확인"})
        elif age >= 60 and va == "adult":
            issues.append({"severity": "warning", "type": "voice_age_mismatch",
                           "detail": f"{age}세 배역에 {VOICE_AGE_KO[va]} — 중후한 보이스 권장"})
    return {"voice_gender": vg, "voice_age": va, "issues": issues}


def _voice_suggest_for(age, gender) -> str:
    if not gender:
        return ""
    band = "adult"
    if age is not None:
        band = "mature" if age >= 40 else ("young" if age <= 35 else "adult")
    return VOICE_SUGGEST.get((gender, band), "")


def check_voice_age_match(job: dict) -> dict:
    """배역 나이 ↔ TTS 목소리 일치 검사 (v2.3.0 · EP09 박 사장 재발 방지).

    · 명백한 성별 역전(남성 배역 ← 여성 보이스) → FAIL
    · 40대 이상 배역 ← 젊은 보이스(Puck·Aoede·Leda·Zephyr) → FAIL
    · 20~30대 배역 ← 중후한 보이스, 60대+ ← 성인 톤 → WARN
    · `blend_baeksutal`·`blend_baeksutal_38` 은 주인공 전용 확정값 → 기본 목소리 검사에서 제외(오탐 금지)
    · 대체 권장 보이스를 메시지에 같이 출력한다.
    """
    errors, warns, info = [], [], []
    if job.get("allow_voice_age_mismatch") is True:
        return {"errors": [], "warnings": [],
                "info": ["배역 나이↔음성 검사 예외(allow_voice_age_mismatch) — 건너뜀"],
                "status": "SKIP", "checked": 0, "findings": []}
    preset_name = str(job.get("tts_preset") or "").strip()
    preset_info = _tts_preset_lookup(preset_name) if preset_name else {}
    preset_canon = str(preset_info.get("_name") or preset_name).strip().lower()
    blend_exempt = preset_canon in ("blend_baeksutal", "blend_baeksutal_38")
    default_voice = str(job.get("voice") or "").strip()
    if not default_voice and preset_info:
        default_voice = str(preset_info.get("voice") or "").strip()
    entries = _role_meta_entries(job)
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    by_name = {}
    for e in entries:
        if e.get("has_meta") and e.get("name"):
            by_name[e["name"]] = e
    findings = []
    checked = 0
    seen_find = set()

    def _run(where: str, name: str, age, gender, voice: str, via_default: bool) -> None:
        nonlocal checked
        if not voice:
            return
        if via_default and blend_exempt:
            return              # blend_baeksutal·blend_baeksutal_38 — 주인공 전용 확정값이므로 오탐 금지
        res = _voice_judge(age, gender, voice)
        if res is None:
            info.append(f"{where} '{name}' 목소리 '{voice}' — 성별·연령 분류표에 없는 보이스(검사 생략)")
            return
        checked += 1
        if not res["issues"]:
            return
        sug = _voice_suggest_for(age, gender)
        for iss in res["issues"]:
            key = (where, name, age, gender, _voice_name(voice), iss["type"])
            if key in seen_find:
                continue
            seen_find.add(key)
            item = {
                "type": iss["type"], "field": name, "role": name, "where": where,
                "age": age, "gender": gender, "voice": voice,
                "voice_gender": res["voice_gender"], "voice_age": res["voice_age"],
                "suggest": sug,
                "message": (f"{where} '{name}' — {iss['detail']} "
                            f"(voice={voice} · {VOICE_GENDER_KO.get(res['voice_gender'], '?')}/"
                            f"{VOICE_AGE_KO.get(res['voice_age'], '?')})"
                            + (f" · 권장: {sug}" if sug else "")),
            }
            (errors if iss["severity"] == "error" else warns).append(item)
            findings.append(item)

    for e in entries:
        if not e.get("has_meta"):
            continue
        where = f"{e['source']}:{e['name']}"
        if e.get("voice"):
            _run(where, e["name"], e["age"], e["gender"], e["voice"], False)
        else:
            _run(where, e["name"], e["age"], e["gender"], default_voice, True)
    # 장면별: 장면 자체 메타(age/gender) 또는 화자 이름이 배역 메타와 같을 때 장면 voice 를 검사
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        spk = str(sc.get("speaker") or "").strip()
        sc_voice = str(sc.get("voice") or "").strip()
        sc_age = _voice_age_norm(sc.get("age") or sc.get("나이"))
        sc_gender = _voice_gender_norm(sc.get("gender") or sc.get("sex") or sc.get("성별"))
        if sc_age is not None or sc_gender is not None:
            if sc_voice:
                _run(f"scene {sid}", spk or sid, sc_age, sc_gender, sc_voice, False)
        ent = by_name.get(spk) if spk else None
        if ent is not None and sc_voice and sc_voice != ent.get("voice"):
            _run(f"scene {sid}({spk})", spk, ent.get("age"), ent.get("gender"), sc_voice, False)
    if entries:
        info.append(f"배역 나이↔음성 검사 — 배역 메타 {len(entries)}개 · 목소리 판정 {checked}건 · "
                    f"오류 {len(errors)} · 경고 {len(warns)}")
    else:
        info.append("배역 메타(age·gender·voice)가 없어 나이↔음성 검사 생략")
    if blend_exempt:
        info.append(f"tts_preset={preset_canon} — 주인공 전용 확정값이므로 기본 목소리 검사 제외")
    status = "FAIL" if errors else ("WARN" if warns else ("PASS" if entries else "SKIP"))
    return {"errors": errors, "warnings": warns, "info": info, "status": status,
            "checked": checked, "findings": findings}


def check_duration(job: dict) -> dict:
    """분량 규칙 — 권장 180~420초(3~7분), 600초(10분) 초과는 FAIL.

    2026-12-13 사용자 확정: "3분에서 7분 사이. 길어도 10분, 딱 거기까지."
    장면 seconds 가 하나도 없으면 잴 수 없으므로 SKIP(검사 불가를 통과로 치지 않는다).
    """
    errors, warns, info = [], [], []
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    secs: list[float] = []
    for sc in scenes:
        if not isinstance(sc, dict):
            continue
        raw = sc.get("seconds")
        if raw in (None, ""):
            continue
        try:
            secs.append(float(raw))
        except (TypeError, ValueError):
            continue
    if not secs:
        info.append("장면 seconds 가 없어 분량 검사 생략(컷 길이 미정)")
        return {"errors": errors, "warnings": warns, "info": info, "status": "SKIP"}
    try:
        gap = float(job.get("scene_gap") if job.get("scene_gap") is not None else RULE_SCENE_TAIL)
    except (TypeError, ValueError):
        gap = RULE_SCENE_TAIL
    try:
        end_tail = float(job.get("end_tail_s", 2.0))
    except (TypeError, ValueError):
        end_tail = 2.0
    expect = sum(secs) + gap * len(scenes) + end_tail
    info.append(f"예상 분량 {expect:.1f}초({int(expect // 60)}분 {int(expect % 60):02d}초) · "
                f"권장 {RULE_DURATION_MIN}~{RULE_DURATION_MAX}초 · 최대 {RULE_DURATION_HARD_MAX}초")
    if expect > RULE_DURATION_HARD_MAX:
        errors.append({"type": "duration_too_long", "field": "job",
                       "message": f"예상 길이 {expect:.0f}초 — {RULE_DURATION_HARD_MAX}초(10분)를 넘습니다. "
                                  f"컷을 줄이세요(최대 10분)"})
    elif expect > RULE_DURATION_MAX:
        warns.append({"type": "duration", "field": "job",
                      "message": f"예상 길이 {expect:.0f}초 — 권장 {RULE_DURATION_MAX}초(7분)를 넘습니다"
                                 f"(10분까지는 허용)"})
    elif expect < RULE_DURATION_MIN:
        warns.append({"type": "duration", "field": "job",
                      "message": f"예상 길이 {expect:.0f}초 — {RULE_DURATION_MIN}초(3분)에 못 미칩니다"})
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status}


# ── 규칙 4: 풀컬러 배경 + 순백(#FFFFFF) 피부 ───────────────────────────────
def _skin_white_ratios(im) -> tuple[float, float, float]:
    """(평균 채도, 살색 비율, 순백 비율) — 화면 전체 기준(작게 줄여 계산)."""
    import colorsys
    from PIL import ImageStat
    small = im.convert("RGB")
    small.thumbnail((192, 108))
    sat = float(ImageStat.Stat(small.convert("HSV")).mean[1]) / 255.0
    px = small.load()
    w, h = small.size
    n = max(1, w * h)
    skin = white = 0
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y][:3]
            mx, mn = max(r, g, b), min(r, g, b)
            if mx - mn < 10 and (r + g + b) / 3.0 > 244:      # #FFFFFF 근처
                white += 1
                continue
            hh, ll, ss = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
            if 5 <= hh * 360.0 <= 45 and 0.15 <= ss <= 0.75 and 0.35 <= ll <= 0.98 and mx > 60:
                skin += 1                                   # 살색 피부·살색 배경
    return sat, skin / n, white / n


def check_color_skin(job: dict, images: bool = True) -> dict:
    errors, warns, info = [], [], []
    low = " ".join(t for _, t in _text_fields(job)).lower()
    for ph in RULE_GRAY_PHRASES:
        if ph in low:
            errors.append({"type": "gray_keyword", "field": "job",
                           "message": f"흑백·저채도 문구 '{ph}' 발견 — 풀컬러 배경 + 순백 피부 규칙 위반"})
            break
    if not images:
        return {"errors": errors, "warnings": warns, "info": info,
                "status": "FAIL" if errors else "SKIP"}
    try:
        from PIL import Image  # noqa: F401
    except Exception:  # noqa: BLE001
        warns.append({"type": "no_pil", "field": "images",
                      "message": "Pillow 없음 — 이미지 채도·피부 검사 생략"})
        return {"errors": errors, "warnings": warns, "info": info,
                "status": "FAIL" if errors else "WARN"}

    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    checked = 0
    gray_scenes, low_white = [], []
    whites: list[float] = []
    skins: list[float] = []
    for i, sc in enumerate(scenes):
        p = _xp((sc or {}).get("image"))
        if not p or not p.exists():
            continue
        sid = str((sc or {}).get("id") or f"scene {i + 1}")
        try:
            from PIL import Image
            with Image.open(p) as im:
                sat, skin, white = _skin_white_ratios(im)
        except Exception as e:  # noqa: BLE001
            warns.append({"type": "image_open", "field": sid,
                          "message": f"이미지 분석 실패({type(e).__name__})"})
            continue
        checked += 1
        whites.append(white)
        skins.append(skin)
        if sat < 0.06:
            gray_scenes.append((sid, sat))
        elif white < 0.0005:
            low_white.append((sid, white, skin))
    for sid, sat in gray_scenes[:10]:
        errors.append({"type": "gray_cut", "field": sid,
                       "message": f"이미지 평균 채도 {sat:.3f} — 흑백 컷(풀컬러 배경 규칙 위반)"})
    # 편 전체 판정 — 2편(순백 피부) 기준선: 화면 어디에도 #FFFFFF 에 가까운 살색 없는 피부가 없으면
    #   (2편 실측: 순백 비율 중간값 1.0%, 최소 0.08% / 컬러 배경 3편: 최대 0.02%)
    if len(whites) >= 3:
        med_white = sorted(whites)[len(whites) // 2]
        med_skin = sorted(skins)[len(skins) // 2]
        if med_white < 0.0005:
            errors.append({"type": "skin_colored", "field": "job",
                           "message": f"순백(#FFFFFF) 피부 컷이 없음 — 순백 {med_white * 100:.2f}% · "
                                      f"살색 {med_skin * 100:.0f}% (피부는 살색이 아닌 순백으로 그려야 함)"})
        elif med_white < 0.005:
            warns.append({"type": "white_low", "field": "job",
                          "message": f"순백 피부 확인이 적음 — 순백 비율 중간값 {med_white * 100:.2f}%"})
    for sid, white, skin in low_white[:5]:
        warns.append({"type": "white_low", "field": sid,
                      "message": f"순백 피부 확인 안 됨(순백 {white * 100:.2f}% · 살색 {skin * 100:.0f}%) — 컷 확인"})
    if not checked:
        warns.append({"type": "image_none", "field": "images",
                      "message": "장면 이미지 파일이 없어 채도·피부 검사 불가"})
    else:
        info.append(f"이미지 {checked}컷 검사 · 평균 채도 ")
        info[-1] = (f"이미지 {checked}컷 검사 · 흑백 {len(gray_scenes)}컷 · "
                    f"순백 미확인 {len(low_white)}컷 · "
                    f"순백 비율 중간값 {sorted(whites)[len(whites) // 2] * 100:.2f}%")
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status}


# ── 규칙 5: 이미지 교체 시 캐시 무효화 강제 ────────────────────────────────
def check_cache_freshness(job: dict) -> dict:
    errors, warns, info = [], [], []
    raw = str(job.get("cache_dir") or "").strip()
    if not raw:
        info.append("cache_dir 미지정 — 캐시 신선도 검사 생략")
        return {"errors": errors, "warnings": warns, "info": info, "status": "SKIP"}
    croot = Path(raw).expanduser()
    if not croot.exists():
        info.append(f"cache_dir 없음({croot}) — 첫 렌더로 생성됨")
        return {"errors": errors, "warnings": warns, "info": info, "status": "SKIP"}

    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    clips = []
    for meta_p in sorted((croot / "scene").glob("*/meta.json")):
        clip = meta_p.parent / "scene.mp4"
        if not clip.exists():
            continue
        try:
            m = json.loads(meta_p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            m = {}
        try:
            mt = clip.stat().st_mtime
        except OSError:
            continue
        clips.append({"key": meta_p.parent.name, "mtime": mt,
                      "text": str(m.get("text") or "").strip()})
    if not clips:
        info.append("캐시 폴더에 장면 클립이 없음 — 첫 렌더로 생성됨")
        return {"errors": errors, "warnings": warns, "info": info, "status": "SKIP"}

    by_text: dict[str, dict] = {}
    for c in clips:
        if c["text"]:
            by_text.setdefault(c["text"], c)
    newest = max(c["mtime"] for c in clips)
    stale, unknown = [], []
    for i, sc in enumerate(scenes):
        p = _xp((sc or {}).get("image"))
        if not p or not p.exists():
            continue
        sid = str((sc or {}).get("id") or f"scene {i + 1}")
        try:
            imt = p.stat().st_mtime
        except OSError:
            continue
        hit = by_text.get(str((sc or {}).get("text") or "").strip())
        if hit:
            if imt > hit["mtime"] + RULE_CACHE_GRACE:
                stale.append((sid, imt - hit["mtime"]))
        elif imt > newest + RULE_CACHE_GRACE:
            unknown.append(sid)
    for sid, dt in stale[:12]:
        errors.append({"type": "cache_stale", "field": sid,
                       "message": f"이미지가 캐시 클립보다 {dt / 60:.1f}분 최신 — 옛 클립이 재사용된다. 캐시 무효화 필요"})
    if len(stale) > 12:
        errors.append({"type": "cache_stale", "field": "job",
                       "message": f"캐시가 낡은 장면 총 {len(stale)}개"})
    if unknown:
        errors.append({"type": "cache_stale", "field": ",".join(unknown[:8]),
                       "message": f"이미지가 캐시 전체보다 최신인 장면 {len(unknown)}개 — 캐시 키에 안 잡힌 교체 의심"})
    if len(clips) < len(scenes):
        warns.append({"type": "cache_partial", "field": "cache_dir",
                      "message": f"캐시 클립 {len(clips)}개 < 장면 {len(scenes)}개 — 일부는 새로 렌더됨"})
    info.append(f"캐시 클립 {len(clips)}개 검사")
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status}


# ════════════════════════════════════════════════════════════════════════
# 7c. 2026-12-14 지침서 강제 추가 — ① 구도 복붙 차단 ② 한글 수 노랑
#     ③ v5 규정집(통째 컷·군중·action 금지) 기계 검사
# ════════════════════════════════════════════════════════════════════════
RULE_LAYOUT_MIN_SCENES = 8      # 8컷 이상 본편만 대상(1~3컷 샘플은 통과)

# 한글 수 표현 뒤에 오는 단위와 같은 말 — 검사기가 '수사'로 보는 범위
_AMBIG_SINGLE_STEM = set("이그저일사오구영")


def _scene_char_entries(sc: dict) -> list[tuple[str, str]]:
    """장면에 세운 캐릭터 (id, side) 목록 — 통째 컷(char none)은 빈 목록."""
    out: list[tuple[str, str]] = []
    side = str(sc.get("side") or sc.get("side1") or "")
    c = str(sc.get("char") or "").strip()
    if c and c not in ("none", "off", "-"):
        out.append((c.split("__")[0], side))
    c2 = str(sc.get("char2") or "").strip()
    if c2 and c2 not in ("none", "off", "-"):
        out.append((c2.split("__")[0], str(sc.get("side2") or "")))
    chs = sc.get("characters")
    if isinstance(chs, dict):
        for cid, spec in chs.items():
            if str(cid) in ("none", ""):
                continue
            sd = str((spec or {}).get("side") or "") if isinstance(spec, dict) else ""
            if all(str(cid).split("__")[0] != i for i, _ in out):
                out.append((str(cid).split("__")[0], sd))
    elif isinstance(chs, list):
        for it in chs:
            cid = str((it or {}).get("id") or "") if isinstance(it, dict) else str(it or "")
            if not cid or cid in ("none", "-"):
                continue
            sd = str((it or {}).get("side") or "") if isinstance(it, dict) else ""
            if all(cid.split("__")[0] != i for i, _ in out):
                out.append((cid.split("__")[0], sd))
    return out


def check_layout_diversity(job: dict) -> dict:
    """구도 복붙 차단 — 8컷 이상 본편 대상.

    지침서 ③(마네킹 투샷 금지·샷리버스샷) · ⑦ v5(통째 컷 + 카메라 켄번즈만) 를 코드로 잡는다.
    ⚠ v5 규정집의 `char:"none"` 통째 AI 컷은 **정상**이다 — 이미지·카메라가 반복되는
      복붙만 FAIL. 3컷 미만 샘플·프리뷰는 대상이 아니다.
    """
    errors, warns, info = [], [], []
    scenes = [s for s in (job.get(job.get("_scenes_key") or "scenes") or []) if isinstance(s, dict)]
    n = len(scenes)
    if n < RULE_LAYOUT_MIN_SCENES:
        info.append(f"장면 {n}개 — {RULE_LAYOUT_MIN_SCENES}컷 미만(샘플·프리뷰)은 구도 다양성 검사 대상 아님")
        return {"errors": errors, "warnings": warns, "info": info, "status": "SKIP"}
    imgs = [str(s.get("image") or "").strip() for s in scenes]
    known = [i for i in imgs if i]
    if not known:
        info.append("장면 이미지 경로가 없어 구도 검사 생략(job 에 image 가 없음)")
        return {"errors": errors, "warnings": warns, "info": info, "status": "SKIP"}
    unique_imgs = len(set(known))
    kbs = {str(s.get("kenburns") or "") for s in scenes if str(s.get("kenburns") or "")}
    comp_sigs: list[tuple] = []
    dialogue = 0
    whole = 0
    for s in scenes:
        ids = _scene_char_entries(s)
        if not ids:
            whole += 1
        else:
            comp_sigs.append(tuple(sorted(ids)))
        if (len(ids) >= 2 or str(s.get("side2") or "").strip()
                or str(s.get("char2") or "").strip() not in ("", "none")
                or bool(s.get("dialogue"))):
            dialogue += 1
    comp_cuts = len(comp_sigs)
    unique_pos = len(set(comp_sigs))
    info.append(f"구도: 장면 {n} · 그림 {unique_imgs}종 · 켄번즈 {len(kbs)}종 · "
                f"통째컷(char none) {whole} · 캐릭터 합성컷 {comp_cuts}(자리 {unique_pos}종) · "
                f"대화·투샷 {dialogue}컷")

    # ① 같은 그림 한 장이 모든 컷에 반복 — 편 전체 복붙
    if unique_imgs == 1:
        errors.append({"type": "layout_repeat", "field": "job",
                       "message": f"그림이 1종뿐인데 장면이 {n}개 — 같은 컷을 복붙한 편입니다"
                                  f"(장소·시간마다 그림을 바꾸세요)"})
    # ② 배경+단일 캐릭터가 같은 자리·같은 구도로만 반복(투샷·대화 0 · 켄번즈 1)
    copy_hit = False
    if (comp_cuts >= RULE_LAYOUT_MIN_SCENES and dialogue == 0 and unique_pos == 1
            and len(kbs) <= 1 and unique_imgs < max(3, n // 4)):
        copy_hit = True
        errors.append({"type": "layout_copy", "field": "job",
                       "message": f"{comp_cuts}컷이 모두 같은 배경 위 같은 캐릭터를 같은 자리에 세운"
                                  f"복붙 구도입니다 — 대화(마주보기)·샷리버스샷·다른 구도를 넣으세요"})
    # ③ 구도 변화 전무 — 그림 2종 이하 + 켄번즈 1 + 대화컷 0
    if not copy_hit and unique_imgs <= 2 and len(kbs) <= 1 and dialogue == 0:
        errors.append({"type": "layout_copy", "field": "job",
                       "message": f"그림 {unique_imgs}종·켄번즈 {len(kbs)}종·대화컷 0 — "
                                  f"구도 변화가 전혀 없는 복붙 편입니다"})
    # 경고 — 캐릭터 합성편인데 투샷·대화 컷이 하나도 없고 그림 변화도 적다
    if comp_cuts == n and dialogue == 0 and unique_imgs < n // 2:
        warns.append({"type": "layout_dialogue", "field": "job",
                      "message": f"투샷·대화 컷 0개(캐릭터 합성 {comp_cuts}컷) — "
                                 f"지침서 ③ 마주보는 대화·샷리버스샷을 넣으세요"})
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status}


def _number_span_hit(text: str, start: int, end: int) -> bool:
    """그 구간의 글자가 모두 노란 숫자 토큰 안에 있는가.

    '2억 4,000만'처럼 토큰이 두 덩어리로 나뉘어도(공백 사이) 색은 둘 다 노랑이므로
    공백만 건너뛰고 모든 글자가 덮이면 통과로 본다.
    """
    if _NUMHL is None:
        return True                      # 모듈이 없으면 검사 불가 — 막지 않는다
    spans = _NUMHL.number_spans(text)
    for idx in range(start, min(end, len(text))):
        if text[idx].isspace():
            continue
        if not any(s <= idx < e for s, e in spans):
            return False
    return True


def check_number_highlight(job: dict) -> dict:
    """④ 자막 숫자 전부 노랑(#FFD400) — 한글 수 표현(마흔둘·한 달·네 대·삼십 분)까지.

    2026-12-23 v2.2.2 — 화면 자막 text 뿐 아니라 순차 1줄 큐 sub_cues 도 검사한다.
    """
    errors, warns, info = [], [], []
    if job.get("highlight_numbers") is not True:
        errors.append({"type": "highlight_off", "field": "highlight_numbers",
                       "message": "highlight_numbers 가 꺼져 있음 — 지침서 ④(자막 숫자 전부 #FFD400) 위반"})
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    kr_total = ar_total = missed_total = 0
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or f"scene {i + 1}")
        _texts = [subtitle_of(sc)] + list(sub_cues_of(sc))
        for text in _texts:
            if not text.strip():
                continue
            if _NUMHL is not None:
                kr_total += len(_NUMHL.korean_number_spans(text))
                ar_total += len([1 for s, e in _NUMHL.number_spans(text) if re.search(r"\d", text[s:e])])
            missed = _number_hl_missed(text)
            if missed:
                missed_total += len(missed)
                if len(warns) < 12:
                    warns.append({"type": "number_not_yellow", "field": sid,
                                  "message": f"{i + 1}번 장면 수 표현 "
                                             f"{', '.join(repr(m) for m in missed[:3])} — "
                                             f"노란색 강조 토큰에 안 잡혔습니다(#FFD400 누락)",
                                  "subtitle": text})
    if missed_total > 12:
        warns.append({"type": "number_not_yellow", "field": "job",
                      "message": f"노란색 누락 수 표현 총 {missed_total}곳(위 12곳만 표시)"})
    if _NUMHL is None:
        warns.append({"type": "number_highlight_skip", "field": "guide_numhl",
                      "message": "guide_numhl 모듈 없음 — 한글 수 표현 강조 검사 생략"})
    elif kr_total or ar_total:
        info.append(f"자막 숫자 토큰: 아라비아 {ar_total}개 · 한글 수 표현 {kr_total}개 색칠 확인")
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status}


def _number_hl_missed(text: str) -> list:
    """한 줄 텍스트에서 노란 강조 토큰에 안 잡힌 수 표현(guide_numhl 기준) 목록."""
    missed = []
    for hit in extract_numbers(text):
        start = int(hit.get("start") or 0)
        raw = str(hit.get("raw") or "")
        if not raw:
            continue
        if start > 0 and "가" <= text[start - 1] <= "힣":
            continue
        if len(raw) >= 2 and raw[0] in _AMBIG_SINGLE_STEM and raw[1] == " " \
                and hit.get("unit") and len(raw.split(" ")[0]) == 1:
            continue
        if raw[0] in _AMBIG_SINGLE_STEM and len(raw) >= 2 and raw[1] == " " and hit.get("unit"):
            continue
        if not _number_span_hit(text, start, start + len(raw)):
            missed.append(raw)
    return missed


# 엔진 내장 자산 — 2026-12-14 태블릿 실측(소품 106 · 배경 22 · UI 카드 3 · 컷효과 4 · CC0 음원 170)
ENGINE_ASSETS = {
    "props_manifest": QC_DIR.parent / "presets" / "props" / "manifest.json",
    "props_dir": QC_DIR.parent / "presets" / "props",
    "bg_dir": QC_DIR.parent / "presets" / "backgrounds",
    "overlay_dir": QC_DIR / "assets" / "overlay",
    "fx_dir": QC_DIR / "assets" / "fx",
    "sfx_dir": QC_DIR / "sfx",
    "sfx_manifest": QC_DIR / "sfx" / "SOURCES_CC0.json",
    "asset_bank": QC_DIR / "assets" / "xgoback_asset_bank_additions.json",
}
RULE_FX_NAMES = ("flash", "impact", "impact_dark", "vignette")


def _is_xgoback_job(job: dict) -> bool:
    """『엑스의 고백』 편인가 — master/preset/tts_preset 으로 본다(샘플 job 은 제외)."""
    if str(job.get("preset") or "").lower() == "xgoback":
        return True
    if job.get("master") or job.get("xgoback") is True:
        return True
    return str(job.get("tts_preset") or "").lower().startswith("xgoback")


def engine_asset_counts() -> dict:
    """엔진이 들고 있는 공용 자산 개수(있으면 실측, 없으면 0)."""
    out = {"props": 0, "backgrounds": 0, "overlay": 0, "fx": 0, "sfx": 0, "sfx_manifest": 0}
    try:
        p = ENGINE_ASSETS["props_manifest"]
        if p.exists():
            out["props"] = len((json.loads(p.read_text(encoding="utf-8")) or {}).get("props") or {})
        elif ENGINE_ASSETS["props_dir"].exists():
            out["props"] = len(list(ENGINE_ASSETS["props_dir"].glob("prop_*.png")))
    except Exception:  # noqa: BLE001
        pass
    for key, d, pat in (("backgrounds", "bg_dir", "*"), ("overlay", "overlay_dir", "*.png"),
                        ("fx", "fx_dir", "*.png")):
        try:
            if ENGINE_ASSETS[d].exists():
                out[key] = len(list(ENGINE_ASSETS[d].glob(pat)))
        except Exception:  # noqa: BLE001
            pass
    try:
        m = ENGINE_ASSETS["sfx_manifest"]
        if m.exists():
            out["sfx_manifest"] = len((json.loads(m.read_text(encoding="utf-8")) or {}).get("items") or [])
    except Exception:  # noqa: BLE001
        pass
    try:
        if ENGINE_ASSETS["sfx_dir"].exists():
            out["sfx"] = len([x for x in ENGINE_ASSETS["sfx_dir"].iterdir()
                              if x.suffix.lower() in (".wav", ".mp3", ".m4a", ".ogg")])
    except Exception:  # noqa: BLE001
        pass
    return out


def check_engine_assets(job: dict) -> dict:
    """엔진 공용 자산(UI·소품 106 · 배경 22 · 컷효과 4 · CC0 실사운드 170) 활용도.

    2026-12-14 사용자 지시 — "효과음이랑 UI, 엔진에 많이 있으니까 꺼내 써."
    오버레이·컷효과·효과음이 전혀 없으면 WARN 으로 드러낸다(샘플·비 xgoback job 은 리포트만).
    """
    errors, warns, info = [], [], []
    scenes = [s for s in (job.get(job.get("_scenes_key") or "scenes") or []) if isinstance(s, dict)]
    ov_cuts = fx_cuts = sfx_items = 0
    builtin = {"overlay": 0, "prop": 0, "fx": 0, "sfx": 0}
    for sc in scenes:
        ovs = []
        if sc.get("overlay"):
            ovs.append(sc["overlay"])
        if isinstance(sc.get("overlays"), list):
            ovs.extend(sc["overlays"])
        if ovs:
            ov_cuts += 1
            for ov in ovs:
                src = str((ov or {}).get("src") if isinstance(ov, dict) else ov or "")
                if "assets/overlay" in src or src.startswith("ui_"):
                    builtin["overlay"] += 1
                if "presets/props" in src or src.startswith("prop_") or "/props/" in src:
                    builtin["prop"] += 1
        fxs = sc.get("fx")
        if fxs:
            fx_cuts += 1
            names = fxs if isinstance(fxs, list) else [fxs]
            if any(str((x or {}).get("name") if isinstance(x, dict) else x or "").lower() in RULE_FX_NAMES
                   for x in names):
                builtin["fx"] += 1
        sfx = sc.get("sfx")
        names = sfx if isinstance(sfx, list) else ([sfx] if sfx else [])
        sfx_items += len(names)
        for it in names:
            name = str((it or {}).get("name") if isinstance(it, dict) else it or "")
            base = name.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            if base and ((ENGINE_ASSETS["sfx_dir"] / f"{base}.wav").exists()
                         or (ENGINE_ASSETS["sfx_dir"] / f"{base}.mp3").exists()):
                builtin["sfx"] += 1
    cnt = engine_asset_counts()
    bank = (f"보유: 소품 {cnt['props']}종 · 배경 {cnt['backgrounds']}종 · UI 카드 {cnt['overlay']}종 · "
            f"컷효과 {cnt['fx']}종 · CC0 실사운드 {cnt['sfx_manifest'] or cnt['sfx']}종")
    info.append(f"공용 자산 사용: 오버레이 {ov_cuts}컷 · 컷효과 {fx_cuts}건 · 효과음 {sfx_items}건 "
                f"(엔진 내장 참조 overlay {builtin['overlay']} · prop {builtin['prop']} · "
                f"fx {builtin['fx']} · sfx {builtin['sfx']}) | {bank}")
    total_builtin = sum(builtin.values())
    if _is_xgoback_job(job) and len(scenes) >= RULE_LAYOUT_MIN_SCENES:
        if ov_cuts == 0 and fx_cuts == 0 and sfx_items == 0:
            warns.append({"type": "assets_none", "field": "job",
                          "message": "엔진 공용 자산을 하나도 쓰지 않았습니다 — "
                                     "assets/overlay(UI 카드)·presets/props 106종·"
                                     "engine/sfx CC0 170종에서 장면에 맞게 꺼내 쓰세요"})
        elif ov_cuts == 0:
            warns.append({"type": "overlay_none", "field": "job",
                          "message": "오버레이 0컷 — 카톡·잔고·계산표는 엔진 UI 카드로 얹으세요"
                                     "(지침서 ⑤·v3 UI)"})
        elif total_builtin == 0:
            warns.append({"type": "assets_external", "field": "job",
                          "message": "엔진 내장 자산 참조가 0 — 새로 만든 파일만 썼습니다. "
                                     "재사용 가능한 UI·소품·효과음이 있는지 먼저 확인하세요"})
    status = "WARN" if warns else "PASS"
    return {"errors": errors, "warnings": warns, "info": info, "status": status}


def check_guide_v5(job: dict) -> dict:
    """⑦ v5 규정집(2026-12-12~13) 중 기계로 잡을 수 있는 것만."""
    errors, warns, info = [], [], []
    scenes = [s for s in (job.get(job.get("_scenes_key") or "scenes") or []) if isinstance(s, dict)]
    acts = [str(s.get("id") or i + 1) for i, s in enumerate(scenes) if str(s.get("action") or "").strip()]
    if acts:
        warns.append({"type": "v5_action", "field": ",".join(acts[:8]),
                      "message": f"scene.action {len(acts)}컷 — v5 규정집은 켄번즈만 허용(action 금지)"})
    whole = sum(1 for s in scenes if not _scene_char_entries(s))
    if scenes and whole == len(scenes):
        info.append(f"통째 AI 컷 {whole}컷(char none) — v5 규정집 정상 방식")
    crowd = [s for s in scenes if s.get("crowd") not in (None, "")]
    if crowd:
        zero = [str(s.get("id") or "?") for s in crowd
                if str(s.get("crowd")).strip() in ("0", "0명", "none")]
        info.append(f"군중 표시 {len(crowd)}컷(고립 예외 {len(zero)}컷)")
    else:
        info.append("군중(crowd) 표시 없음 — v5 배경 디테일 규칙은 사람 눈검수로 확인")
    status = "WARN" if warns else "PASS"
    return {"errors": errors, "warnings": warns, "info": info, "status": status}


def check_meta_coverage(job: dict) -> dict:
    """v2.4.0 — 다장면(>=4컷) 롱폼 잡의 메타(location·age·gender) 자동 파이프 권장 안내(INFO · 차단 아님).

    · location/location_id/bg_group 라벨이 비어 있으면 `check_background_reuse` 가 자동 생략된다.
    · 배역 age/gender 메타가 비어 있으면 `check_voice_age_match` 가 자동 생략된다.
    → 조용히 PASS 로 넘기지 않고 qc_report.json · qc_summary.html 에 권장(INFO)을 남긴다.
    """
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    n = len(scenes)
    if n < 4:
        return {"errors": [], "warnings": [], "items": [], "status": "SKIP",
                "info": ["장면 4컷 미만 — 메타 커버리지 권장 안내 생략"],
                "location_scenes": 0, "role_meta": 0, "scene_meta": 0, "scenes": n}
    loc_hits = sum(1 for sc in scenes if isinstance(sc, dict) and _bg_location_label(sc))
    items = []
    if loc_hits == 0:
        items.append({"type": "meta_missing", "field": "location",
                      "message": ("장소 라벨(location)이 비어 있음(0/%d컷) — 같은 장소 배경 재사용 자동 검사가 "
                                  "생략됩니다. 권장: 장면에 location(예: \"pc_bang\")을 넣으세요." % n)})
    entries = _role_meta_entries(job)
    role_meta = sum(1 for e in entries if e.get("age") is not None or e.get("gender"))
    scene_meta = sum(1 for sc in scenes if isinstance(sc, dict) and (
        _voice_age_norm(sc.get("age") or sc.get("나이")) is not None or
        _voice_gender_norm(sc.get("gender") or sc.get("sex") or sc.get("성별"))))
    if role_meta == 0 and scene_meta == 0:
        items.append({"type": "meta_missing", "field": "age/gender",
                      "message": ("배역 age/gender 메타가 비어 있음 — 배역 나이↔목소리 자동 검사가 생략됩니다. "
                                  "권장: characters[].age/gender(또는 장면 age/gender)를 넣으세요.")})
    info = ["권장(INFO): " + it["message"] for it in items]
    info.append(f"메타 커버리지 — 장소 라벨 {loc_hits}/{n}컷 · 배역 age/gender "
                f"{max(0, role_meta + scene_meta)}건" + (f" (권장 안내 {len(items)}건)" if items else ""))
    return {"errors": [], "warnings": [], "info": info,
            "status": "INFO" if items else "PASS", "items": items,
            "location_scenes": loc_hits, "role_meta": role_meta, "scene_meta": scene_meta, "scenes": n}


# ════════════════════════════════════════════════════════════════════════════
# v2.6.0 (2026-12-26) — 8대 통합 패치 precheck 게이트 4종 + Groq 3키 Whisper 로테이션
#   ① check_tts_korean_gate  — tts_korean_gate.pre_tts_lint 통합(고유어 수사+한자어 단위어 ·
#                              개월↔달 불일치 → FAIL) · 모듈 없으면 내장 최소 린트
#   ② check_bg_similarity    — 배경 돌려막기 차단(로컬 16×9 썸네일 MSE · 0토큰)
#                              같은 배경 2~4컷은 정상 재사용 허용 · 50%+ 돌려막기 즉시 FAIL
#   ③ check_style_gate       — wojak_style_gate(화풍 게이트) 모듈이 있을 때만 호출(없으면 SKIP)
#   ④ check_bgm_policy       — 외부 BGM·Lucky 7 지정 즉시 FAIL · AI BGM(ai_music_*) 전용 화이트리스트
#   ⑤ find_groq_keys()       — Groq 3키 풀(groq · groq_4forleaf_1 · groq_fforleaf_1) 자동 로테이션
#                              (환경변수/파일 키 없으면 안전하게 skip · 키 하드코딩 없음)
# ════════════════════════════════════════════════════════════════════════════
GATE_MOD_CACHE: dict = {}

_TK_NATIVE_NUM = ("스물다섯", "스물네", "스물세", "스물두", "스물한", "서른한", "마흔한", "쉰한",
                  "열일곱", "열여덟", "열아홉", "열다섯", "열여섯", "열한", "열두", "열세", "열네",
                  "스무", "스물", "서른", "마흔", "예순", "일흔", "여든", "아흔", "열",
                  "다섯", "여섯", "일곱", "여덟", "아홉", "한", "두", "세", "네")
_TK_SINO_UNITS = ("개월", "년", "일", "분", "초", "원", "층", "호", "회", "번지")
_TK_NATIVE_UNIT_RE = re.compile(
    r"(?P<num>" + "|".join(sorted(_TK_NATIVE_NUM, key=len, reverse=True)) + r")\s*(?P<unit>"
    + "|".join(_TK_SINO_UNITS) + r")")

BG_DUP_FAIL_RATIO = 0.50          # 배경 돌려막기 FAIL — 초과 비율 또는 한 배경 비중 50% 이상
BG_DUP_WARN_RATIO = 0.25          # WARN — 초과 비율 25% 이상
BG_REUSE_ALLOW = 4                # 같은 배경 2~4컷은 정상 재사용으로 허용
BG_DUP_MSE_MAX = 0.0025           # 16×9 흑백 썸네일 MSE(0..1) — 이하이면 같은 배경(실측: EP17 서로 다른 컷 최소 0.0035 · 6% 크롭 0.0021)
AI_BGM_TRACK_RE = re.compile(r"^ai_music_[a-z0-9_]+$")
BGM_NONE_VALS = ("", "none", "off", "silent", "mute", "auto", "기본", "default")


def _gate_module(name: str):
    """xgoback_auto 게이트 모듈(tts_korean_gate · wojak_style_gate)을 있으면 불러온다.

    찾는 곳: QC_DIR/xgoback_auto · QC_DIR/../render/xgoback_auto · QC_DIR/../xgoback_auto ·
             QC_DIR/../scripts/xgoback_auto · /workspace/scripts/xgoback_auto.
    없거나 import 실패(numpy 없음 등) → None(SKIP · 렌더를 막지 않는다).
    """
    if name in GATE_MOD_CACHE:
        return GATE_MOD_CACHE[name]
    import importlib.util
    cands = [QC_DIR / "xgoback_auto" / f"{name}.py",
             QC_DIR.parent / "render" / "xgoback_auto" / f"{name}.py",
             QC_DIR.parent / "xgoback_auto" / f"{name}.py",
             QC_DIR.parent / "scripts" / "xgoback_auto" / f"{name}.py",
             Path("/workspace/scripts/xgoback_auto") / f"{name}.py"]
    mod = None
    for p in cands:
        try:
            if not p.exists():
                continue
            spec = importlib.util.spec_from_file_location(f"_xgate_{name}", str(p))
            if spec is None or spec.loader is None:
                continue
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            mod = m
            break
        except Exception:  # noqa: BLE001 — numpy 없음 등 → 다음 후보
            continue
    GATE_MOD_CACHE[name] = mod
    return mod


def _tk_builtin_lint(cut: dict, allow_dal: bool = False) -> list:
    """tts_korean_gate 모듈이 없을 때의 내장 최소 PRE-TTS 린트(같은 규칙)."""
    issues = []
    tts = str(cut.get("tts_text") or "")
    sub = str(cut.get("sub_text") or "")
    for mm in _TK_NATIVE_UNIT_RE.finditer(tts):
        issues.append({"code": "native_plus_sino_unit", "level": "FAIL", "found": mm.group(0),
                       "suggest": f"{mm.group('unit')} 앞 수사를 한자어 수사로",
                       "message": f"고유어 수사 '{mm.group('num')}' + 한자어 단위 '{mm.group('unit')}'"
                                  f" → 한자어 수사로 통일(예: 열한 개월 → 십일 개월)"})
    if "개월" in sub and "달" in tts and "개월" not in tts and not allow_dal:
        issues.append({"code": "sub_tts_month_mismatch", "level": "FAIL", "found": "달", "suggest": "개월",
                       "message": "sub_text 는 '개월' 인데 tts_text 가 '달' 로 바뀜 → '개월' 로 통일"})
    return issues


def check_tts_korean_gate(job: dict) -> dict:
    """v2.6.0 ① — tts_korean_gate.pre_tts_lint 를 precheck 에 직결(고유어 수사+한자어 단위어 FAIL).

    장면의 tts_text(없으면 narration_of/text) 로 검사한다. `allow_dal`(scene 또는 job 목록),
    job `allow_tts_korean: true` · `tts_korean_gate: false` 로 예외.
    """
    errors, warns, info = [], [], []
    rows = []
    if job.get("allow_tts_korean") is True or job.get("tts_korean_gate") is False:
        info.append("tts_korean_gate 검사 예외(allow_tts_korean / tts_korean_gate=false) — 건너뜀")
        return {"errors": [], "warnings": [], "info": info, "status": "SKIP", "rows": [], "failed": 0}
    mod = _gate_module("tts_korean_gate")
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    allow_dal_list = job.get("allow_dal") if isinstance(job.get("allow_dal"), list) else []
    nfail = 0
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or i + 1)
        tts = str(sc.get("tts_text") or "").strip()
        if not tts:
            try:
                narr, _src = narration_of(sc, job)
            except Exception:  # noqa: BLE001
                narr = str(sc.get("text") or "")
            tts = str(narr or sc.get("text") or "").strip()
        sub = subtitle_of(sc) or ""
        cut = {"id": sid, "tts_text": tts, "sub_text": sub,
               "allow_dal": bool(sc.get("allow_dal")) or (sid in allow_dal_list) or ("ALL" in allow_dal_list)}
        try:
            if mod is not None and hasattr(mod, "pre_tts_lint"):
                issues = mod.pre_tts_lint(cut, allow_dal=bool(cut["allow_dal"]))
            else:
                issues = _tk_builtin_lint(cut, allow_dal=bool(cut["allow_dal"]))
        except Exception as e:  # noqa: BLE001
            info.append(f"tts_korean_gate 실행 오류 scene {sid}: {type(e).__name__}: {e}")
            issues = _tk_builtin_lint(cut, allow_dal=bool(cut["allow_dal"]))
        fails = [x for x in issues if str(x.get("level") or "FAIL").upper() == "FAIL"]
        for it in issues:
            item = {"type": "tts_korean_" + str(it.get("code") or "issue"), "field": sid,
                    "found": it.get("found"), "suggest": it.get("suggest"),
                    "message": f"{i + 1}번 장면({sid}) {it.get('message')}",
                    "subtitle": sub, "tts_text": tts}
            if str(it.get("level") or "FAIL").upper() == "FAIL":
                errors.append(item)
            else:
                warns.append(item)
        if fails:
            nfail += 1
            rows.append({"id": sid, "verdict": "FAIL", "issues": issues,
                         "tts_text": tts[:200], "sub_text": sub[:200]})
    info.append(f"tts_korean_gate({getattr(mod, 'VERSION', 'builtin') if mod else 'builtin'}) — "
                f"PRE-TTS 린트 {len(scenes)}컷 · FAIL {nfail}컷")
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status,
            "rows": rows[:60], "failed": nfail, "version": getattr(mod, "VERSION", "builtin") if mod else "builtin"}


def _bg_thumb(path: Path, tw: int = 16, th: int = 9):
    """로컬 이미지 → 16×9 흑백 썸네일 bytes(지각 유사도용 · 0토큰)."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.convert("L").resize((tw, th), Image.Resampling.BILINEAR).tobytes()
    except Exception:  # noqa: BLE001
        return None


def _thumb_mse(a: bytes, b: bytes) -> float:
    s = 0.0
    for x, y in zip(a, b):
        d = (x - y) / 255.0
        s += d * d
    return s / max(1, len(a))


def check_bg_similarity(job: dict) -> dict:
    """v2.6.0 ② — 배경 돌려막기 차단(로컬 지각 유사도 · 0토큰).

    씬 이미지들을 16×9 흑백 썸네일로 줄여 MSE 로 비교 → 비슷한 배경 그룹을 만든다.
      · 같은 배경 2~4컷은 정상 재사용으로 허용(BG_REUSE_ALLOW=4).
      · 그룹이 5컷 이상이면 초과분(s-4)을 '돌려막기'로 센다.
      · 초과 비율 >= 50% 또는 한 배경이 전 컷의 50% 이상 → FAIL
      · 초과 비율 >= 25% 또는 재사용 컷이 전 컷의 50% 이상 → WARN
    job: `bg_dup_fail_ratio` · `bg_dup_warn_ratio` · `bg_dup_allow` 로 조정, `bg_dup: false` 로 끔.
    """
    errors, warns, info = [], [], []
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    n = len(scenes)
    if job.get("bg_dup") is False:
        return {"errors": [], "warnings": [], "info": ["배경 돌려막기 검사 끔(bg_dup=false)"],
                "status": "SKIP", "groups": [], "counts": {}}
    if n < 4:
        return {"errors": [], "warnings": [], "info": ["장면 4컷 미만 — 배경 돌려막기 검사 생략"],
                "status": "SKIP", "groups": [], "counts": {}}
    thumbs = []
    for i, sc in enumerate(scenes):
        th = None
        if isinstance(sc, dict):
            p = _local_media(sc.get("image"))
            if p is not None and p.exists():
                th = _bg_thumb(p)
        thumbs.append(th)
    avail = [i for i in range(n) if thumbs[i] is not None]
    if len(avail) < 4:
        info.append(f"로컬 이미지 {len(avail)}장뿐 — 배경 돌려막기 검사 생략(이미지 없는 장면 {n - len(avail)})")
        return {"errors": [], "warnings": [], "info": info, "status": "SKIP", "groups": [], "counts": {}}
    parent = {i: i for i in avail}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for ai in range(len(avail)):
        for bi in range(ai + 1, len(avail)):
            i, j = avail[ai], avail[bi]
            if _thumb_mse(thumbs[i], thumbs[j]) <= BG_DUP_MSE_MAX:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri
    groups: dict = {}
    for i in avail:
        groups.setdefault(find(i), []).append(i)
    dup_groups = []
    for _root, idxs in groups.items():
        if len(idxs) < 2:
            continue
        dup_groups.append({"size": len(idxs),
                           "ids": [str(scenes[i].get("id") or (i + 1)) for i in idxs]})
    dup_groups.sort(key=lambda g: -g["size"])
    allow = int(job.get("bg_dup_allow") if job.get("bg_dup_allow") is not None else BG_REUSE_ALLOW)
    excess = sum(max(0, g["size"] - allow) for g in dup_groups)
    reused = sum(g["size"] for g in dup_groups)
    biggest = dup_groups[0]["size"] if dup_groups else 0
    ratio_excess = excess / float(n)
    ratio_reused = reused / float(n)
    ratio_biggest = biggest / float(n)
    try:
        fail_ratio = float(job.get("bg_dup_fail_ratio") if job.get("bg_dup_fail_ratio") is not None else BG_DUP_FAIL_RATIO)
        warn_ratio = float(job.get("bg_dup_warn_ratio") if job.get("bg_dup_warn_ratio") is not None else BG_DUP_WARN_RATIO)
    except (TypeError, ValueError):
        fail_ratio, warn_ratio = BG_DUP_FAIL_RATIO, BG_DUP_WARN_RATIO
    detail = " / ".join(f"{g['size']}컷[{','.join(g['ids'][:6])}{'…' if len(g['ids']) > 6 else ''}]"
                        for g in dup_groups[:8])
    counts = {"scenes": n, "with_image": len(avail), "dup_groups": len(dup_groups),
              "reused_scenes": reused, "excess_scenes": excess, "biggest_group": biggest,
              "ratio_excess": round(ratio_excess, 3), "ratio_reused": round(ratio_reused, 3),
              "ratio_biggest": round(ratio_biggest, 3), "fail_ratio": fail_ratio,
              "warn_ratio": warn_ratio, "allow_per_bg": allow}
    msg = (f"비슷한 배경 그룹 {len(dup_groups)}개 · 재사용 {reused}컷({ratio_reused * 100:.0f}%) · "
           f"허용({allow}컷) 초과 {excess}컷({ratio_excess * 100:.0f}%) · 최대 한 배경 {biggest}컷"
           f"({ratio_biggest * 100:.0f}%)" + (f" — {detail}" if detail else ""))
    if dup_groups and (ratio_excess >= fail_ratio or ratio_biggest >= fail_ratio):
        errors.append({"type": "bg_dup", "field": "backgrounds",
                       "message": (f"배경 돌려막기 차단(FAIL) — {msg} · 같은 배경은 {allow}컷까지 허용 · "
                                   f"기준 초과 {fail_ratio * 100:.0f}%"),
                       "groups": dup_groups[:20], "counts": counts})
    elif dup_groups and (ratio_excess >= warn_ratio or ratio_reused >= 0.5):
        warns.append({"type": "bg_dup", "field": "backgrounds",
                      "message": f"배경 재사용 과다 경고(WARN) — {msg}",
                      "groups": dup_groups[:20], "counts": counts})
    info.append("배경 돌려막기 검사 — " + (msg if dup_groups else f"비슷한 배경 그룹 없음(검사 {len(avail)}컷)"))
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status,
            "groups": dup_groups[:20], "counts": counts}


def check_style_gate(job: dict) -> dict:
    """v2.6.0 ③ — wojak_style_gate(화풍 게이트) 연동 — 모듈이 있을 때만 호출(없거나 numpy 없으면 SKIP).

    대상: 『엑스의 고백』 계열(channel jp/xgoback · preset xgoback* · tts_preset xgoback*) 또는 job style_gate=true.
    기본은 WARN(차단 안 함) · job `strict_style_gate: true` 면 FAIL. `style_gate: false` 로 끈다.
    """
    errors, warns, info = [], [], []
    if job.get("style_gate") is False:
        return {"errors": [], "warnings": [], "info": ["화풍 게이트 끔(style_gate=false)"],
                "status": "SKIP", "rows": [], "failed": 0}
    ch = str(job.get("channel") or "").strip().lower()
    is_xgb = (_is_xgoback_job(job) or ch in ("jp", "xgoback")
              or str(job.get("preset") or "").strip().lower() in ("xgoback", "xgoback_wattasi"))
    if not is_xgb and job.get("style_gate") is not True:
        return {"errors": [], "warnings": [], "info": ["『엑스의 고백』 잡이 아님 — 화풍 게이트 생략"],
                "status": "SKIP", "rows": [], "failed": 0}
    mod = _gate_module("wojak_style_gate")
    if mod is None or not hasattr(mod, "evaluate"):
        return {"errors": [], "warnings": [], "info": ["wojak_style_gate 모듈 없음(numpy 미설치 포함) — 화풍 게이트 생략"],
                "status": "SKIP", "rows": [], "failed": 0}
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    strict = job.get("strict_style_gate") is True or str(job.get("style_gate")).lower() == "strict"
    rows, failed = [], []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        p = _local_media(sc.get("image"))
        if p is None or not p.exists():
            continue
        sid = str(sc.get("id") or i + 1)
        try:
            r = mod.evaluate(str(p), mode="scene")
        except Exception as e:  # noqa: BLE001
            rows.append({"id": sid, "verdict": "ERROR", "note": f"{type(e).__name__}: {e}"[:160]})
            continue
        v = r.get("verdict") or "?"
        rows.append({"id": sid, "verdict": v, "failed_checks": r.get("failed_checks") or [],
                     "reasons": (r.get("reasons") or [])[:3]})
        if v != "PASS":
            failed.append({"id": sid, "failed_checks": r.get("failed_checks") or [],
                           "reasons": (r.get("reasons") or [])[:2]})
    if not rows:
        return {"errors": [], "warnings": [], "info": ["로컬 장면 이미지 없음 — 화풍 게이트 생략"],
                "status": "SKIP", "rows": [], "failed": 0}
    if failed:
        msg = (f"화풍 게이트 FAIL {len(failed)}컷/{len(rows)}컷 — "
               + "; ".join(f"{f['id']}:{','.join(str(x) for x in f['failed_checks'])}" for f in failed[:8]))
        item = {"type": "style_gate", "field": "images", "message": msg,
                "failed": failed[:30], "checked": len(rows)}
        (errors if strict else warns).append(item)
    info.append(f"화풍 게이트(wojak_style_gate {getattr(mod, 'VERSION', '?')}) — "
                f"{len(rows) - len(failed)}/{len(rows)} PASS"
                + (" · strict_style_gate → FAIL" if (strict and failed) else ""))
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    return {"errors": errors, "warnings": warns, "info": info, "status": status,
            "rows": rows[:60], "failed": len(failed), "checked": len(rows),
            "version": getattr(mod, "VERSION", "")}


def _job_bgm_tracks(job: dict) -> list:
    out = []
    bg = job.get("bgm")
    if isinstance(bg, dict):
        for k in ("track", "bgm", "bgm_track", "src", "file"):
            v = bg.get(k)
            if isinstance(v, str) and v.strip():
                out.append((f"bgm.{k}", v.strip()))
    elif isinstance(bg, str) and bg.strip():
        out.append(("bgm", bg.strip()))
    for k in ("bgm_track", "bgm_file", "bgm_src"):
        v = job.get(k)
        if isinstance(v, str) and v.strip():
            out.append((k, v.strip()))
    return out


def check_bgm_policy(job: dict) -> dict:
    """v2.6.0 ④ — 외부 BGM·Lucky 7 precheck 차단 — AI BGM(`ai_music_*`)만 허용.

    삭제된 외부 저작권 BGM(13-lucky7 · The Last Message 등)이나 Lucky 7 이 job 에 지정되면
    명확한 메시지로 즉시 FAIL. 허용: none/off/빈 값/auto 또는 `ai_music_*`
    (예: ai_music_xgb_02_decline_fade · ai_music_xgb_25_upbeat_montage).
    """
    errors, warns, info = [], [], []
    tracks = _job_bgm_tracks(job)
    if not tracks:
        return {"errors": [], "warnings": [], "info": ["BGM 지정 없음 — 통과"], "status": "PASS", "track": ""}
    ok_any = False
    for field, tr in tracks:
        low = tr.strip().lower()
        base = Path(low).name
        if low in BGM_NONE_VALS or base in BGM_NONE_VALS:
            continue
        if AI_BGM_TRACK_RE.match(base) or AI_BGM_TRACK_RE.match(low):
            ok_any = True
            continue
        hint = (" — 'Lucky 7' 은 삭제된 외부 BGM 입니다." if "lucky" in low
                else " — 삭제된 외부 저작권 BGM 이거나 AI BGM 화이트리스트에 없는 트랙입니다.")
        errors.append({
            "type": "bgm_policy", "field": field, "track": tr,
            "message": (f"BGM '{tr}'{hint} AI BGM(ai_music_*) 전용 화이트리스트만 허용합니다 "
                        f"(예: ai_music_xgb_02_decline_fade). job 의 bgm.track 을 ai_music_* 로 바꾸세요."),
        })
    if ok_any and not errors:
        info.append("BGM 화이트리스트 OK — AI BGM(ai_music_*)")
    return {"errors": errors, "warnings": warns, "info": info,
            "status": ("FAIL" if errors else "PASS"), "track": ", ".join(t for _, t in tracks)}


# ════════════════════════════════════════════════════════════════════════
# 2026-12-30 v2.8.0 — 3대 재발방지 엔진 게이트
#   ① 파형 경계 클릭 + 화자별 활성 RMS(볼륨) 편차
#   ② Gate 3 립싱크·눈 깜빡임 누락 (char:"none" 통째 AI 컷)
#   ③ 다인(투샷 이상) 컷 · 조연 비율 메타(cast_scale · cast_ratio_ref)
# ════════════════════════════════════════════════════════════════════════
EDGE_CLICK_RULE_VERSION = "1.0.0"
EDGE_WIN_MS = 5.0
EDGE_FAIL_FIRST_JUMP = 0.12      # 첫 5ms 단일샘플 계단 점프(정규화) → 클릭 FAIL
EDGE_FAIL_LAST_JUMP = 0.12       # 끝 5ms 단일샘플 계단 점프 → 클릭 FAIL
EDGE_FAIL_FIRST_ABS = 0.05       # 첫 샘플이 무음에서 바로 튀는 값
EDGE_FAIL_END_ABS = 0.05         # 마지막 샘플이 0 으로 안 닫힘(하드컷)
EDGE_WARN_FIRST5_PEAK = 0.05     # 5ms 안 급등 — 엔진 코사인 페이드가 흡수 · 원본 정리 권장
EDGE_WARN_LAST5_PEAK = 0.05
EDGE_WARN_END_ABS = 0.02
EDGE_WARN_FIRST_JUMP = 0.05
EDGE_WARN_LAST_JUMP = 0.05
EDGE_OK_FIRST5_PEAK = 0.02       # 엔진 보정(페이드 20/40ms + 순수 0 패드 15/30ms) 후 기대 최대치
EDGE_OK_LAST5_PEAK = 0.02
EDGE_PAD_PRE_S = 0.015           # render_longform.EDGE_PAD_PRE_S 와 같은 값 (길이 검산용)
EDGE_PAD_POST_S = 0.030          # render_longform.EDGE_PAD_POST_S 와 같은 값
EDGE_CLICK_THRESHOLDS = {
    "fail_first_jump": EDGE_FAIL_FIRST_JUMP, "fail_last_jump": EDGE_FAIL_LAST_JUMP,
    "fail_first_abs": EDGE_FAIL_FIRST_ABS, "fail_end_abs": EDGE_FAIL_END_ABS,
    "warn_first5_peak": EDGE_WARN_FIRST5_PEAK, "warn_last5_peak": EDGE_WARN_LAST5_PEAK,
    "warn_end_abs": EDGE_WARN_END_ABS, "warn_first_jump": EDGE_WARN_FIRST_JUMP,
    "warn_last_jump": EDGE_WARN_LAST_JUMP, "ok_first5_peak": EDGE_OK_FIRST5_PEAK,
    "ok_last5_peak": EDGE_OK_LAST5_PEAK, "window_ms": EDGE_WIN_MS,
}
EDGE_CLICK_NOTE = (
    "FAIL: first_jump/last_jump>=0.12 OR first_abs/end_abs>=0.05 (경계 계단 클릭) · "
    "WARN: first5ms_peak>=0.05 OR last5ms_peak>=0.05 OR end_abs>=0.02 (원본 경계 급등 — "
    "엔진 보정 후 ok: first_jump<0.01 · end_abs=0)"
)
# 조립 직후(narration PCM) 검증용 — 페이드 인 20ms 를 거친 컷이므로 첫 5ms 피크는 자연히
# 0.146×어택까지 오른다(0.38 어택 → 0.055). 단일샘플 점프·끝 샘플이 핵심 지표다.
EDGE_POST_THRESHOLDS = {
    "fail_first_jump": 0.06, "fail_last_jump": 0.06,
    "fail_first_abs": 0.02, "fail_end_abs": 0.02,
    "warn_first_jump": 0.03, "warn_last_jump": 0.03, "warn_end_abs": 0.01,
    "warn_first5_peak": 0.08, "warn_last5_peak": 0.05, "window_ms": EDGE_WIN_MS,
}
EDGE_POST_NOTE = (
    "조립 후(페이드 20/40ms + 패드 15/30ms): FAIL first_jump/last_jump>=0.06 OR first_abs/end_abs>=0.02 · "
    "WARN first_jump/last_jump>=0.03 OR end_abs>=0.01 OR first5ms_peak>=0.08 · last5ms_peak>=0.05"
)


def classify_edge_metrics(m: dict, th: dict | None = None) -> tuple[str, list[str]]:
    """경계 클릭 지표 → (PASS/WARN/FAIL, 사유 목록). th=임계 표(기본 EDGE_CLICK_THRESHOLDS)."""
    t = th or EDGE_CLICK_THRESHOLDS
    fails: list[str] = []
    warns: list[str] = []
    try:
        if float(m.get("first_abs", 0.0)) >= float(t.get("fail_first_abs", EDGE_FAIL_FIRST_ABS)):
            fails.append(f"first_abs {m['first_abs']:.3f} >= {float(t.get('fail_first_abs', EDGE_FAIL_FIRST_ABS)):.2f}")
        if float(m.get("end_abs", 0.0)) >= float(t.get("fail_end_abs", EDGE_FAIL_END_ABS)):
            fails.append(f"end_abs {m['end_abs']:.3f} >= {float(t.get('fail_end_abs', EDGE_FAIL_END_ABS)):.2f}")
        if float(m.get("first_jump", 0.0)) >= float(t.get("fail_first_jump", EDGE_FAIL_FIRST_JUMP)):
            fails.append(f"first_jump {m['first_jump']:.3f} >= {float(t.get('fail_first_jump', EDGE_FAIL_FIRST_JUMP)):.2f}")
        if float(m.get("last_jump", 0.0)) >= float(t.get("fail_last_jump", EDGE_FAIL_LAST_JUMP)):
            fails.append(f"last_jump {m['last_jump']:.3f} >= {float(t.get('fail_last_jump', EDGE_FAIL_LAST_JUMP)):.2f}")
        if float(m.get("first5_peak", 0.0)) >= float(t.get("warn_first5_peak", EDGE_WARN_FIRST5_PEAK)):
            warns.append(f"first5_peak {m['first5_peak']:.3f} >= {float(t.get('warn_first5_peak', EDGE_WARN_FIRST5_PEAK)):.2f}")
        if float(m.get("last5_peak", 0.0)) >= float(t.get("warn_last5_peak", EDGE_WARN_LAST5_PEAK)):
            warns.append(f"last5_peak {m['last5_peak']:.3f} >= {float(t.get('warn_last5_peak', EDGE_WARN_LAST5_PEAK)):.2f}")
        if float(m.get("end_abs", 0.0)) >= float(t.get("warn_end_abs", EDGE_WARN_END_ABS)):
            warns.append(f"end_abs {m['end_abs']:.3f} >= {float(t.get('warn_end_abs', EDGE_WARN_END_ABS)):.2f}")
        if float(m.get("first_jump", 0.0)) >= float(t.get("warn_first_jump", EDGE_WARN_FIRST_JUMP)):
            warns.append(f"first_jump {m['first_jump']:.3f} >= {float(t.get('warn_first_jump', EDGE_WARN_FIRST_JUMP)):.2f}")
        if float(m.get("last_jump", 0.0)) >= float(t.get("warn_last_jump", EDGE_WARN_LAST_JUMP)):
            warns.append(f"last_jump {m['last_jump']:.3f} >= {float(t.get('warn_last_jump', EDGE_WARN_LAST_JUMP)):.2f}")
    except (TypeError, ValueError):
        pass
    status = "FAIL" if fails else ("WARN" if warns else "PASS")
    return status, (fails + [w for w in warns if w not in fails])


def edge_click_metrics_pcm(samples, ch: int = 1, rate: int = 24000,
                           start: int | None = None, end: int | None = None,
                           ms: float = EDGE_WIN_MS, compute_dc: bool = True,
                           thresholds: dict | None = None) -> dict | None:
    """int16(네이티브 순서) 인터리브 샘플 [start,end) 경계의 클릭 지표.

    · first_abs/first5_peak/first_jump — 컷 첫 샘플·첫 5ms 피크·첫 5ms 단일샘플 점프
      (컷 앞은 무음 0 으로 본다 — 페이드 인이 없으면 첫 샘플 계단이 그대로 잡힌다)
    · end_abs/last5_peak/last_jump — 컷 끝 샘플·끝 5ms 피크·끝 5ms 단일샘플 점프(뒤 무음 0 포함)
    · dc_offset — 컷 평균 절댓값(정규화) — DC 오프셋
    """
    ch = max(1, int(ch))
    try:
        n_total = len(samples) // ch
    except Exception:  # noqa: BLE001
        return None
    if n_total <= 0 or rate <= 0:
        return None
    s = 0 if start is None else max(0, min(n_total, int(start)))
    e = n_total if end is None else max(0, min(n_total, int(end)))
    if e <= s:
        return None
    k = max(1, int(round(rate * float(ms) / 1000.0)))
    b1 = min(e, s + k)
    a0 = max(s, e - k)
    first_abs = first5_peak = first_jump = 0.0
    for c in range(ch):
        v0 = samples[s * ch + c] / 32768.0
        if abs(v0) > first_abs:
            first_abs = abs(v0)
        prev = 0.0                                   # 컷 앞은 무음
        for fr in range(s, b1):
            v = samples[fr * ch + c] / 32768.0
            av = abs(v)
            if av > first5_peak:
                first5_peak = av
            d = abs(v - prev)
            if d > first_jump:
                first_jump = d
            prev = v
    end_abs = last5_peak = last_jump = 0.0
    for c in range(ch):
        prev = samples[a0 * ch + c] / 32768.0 if a0 < e else 0.0
        for fr in range(a0, e):
            v = samples[fr * ch + c] / 32768.0
            av = abs(v)
            if av > last5_peak:
                last5_peak = av
            if fr > a0:
                d = abs(v - prev)
                if d > last_jump:
                    last_jump = d
            prev = v
        va = samples[(e - 1) * ch + c] / 32768.0
        if abs(va) > end_abs:
            end_abs = abs(va)
        if abs(va) > last_jump:                      # 컷 뒤 무음(0)으로 닫히는 계단
            last_jump = abs(va)
    m: dict = {"first_abs": round(first_abs, 4), "first5_peak": round(first5_peak, 4),
               "first_jump": round(first_jump, 4), "end_abs": round(end_abs, 4),
               "last5_peak": round(last5_peak, 4), "last_jump": round(last_jump, 4)}
    if compute_dc:
        worst_dc = 0.0
        for c in range(ch):
            sm = 0
            for fr in range(s, e):
                sm += samples[fr * ch + c]
            worst_dc = max(worst_dc, abs(sm / float(e - s)) / 32768.0)
        m["dc_offset"] = round(worst_dc, 5)
    status, reasons = classify_edge_metrics(m, thresholds)
    m["status"] = status
    m["reasons"] = reasons
    return m


def edge_click_metrics(path, ms: float = EDGE_WIN_MS) -> dict | None:
    """WAV 파일 하나(16bit PCM)를 컷 하나로 보고 첫/끝 5ms 경계 클릭 지표를 잰다."""
    import array as _array
    import wave as _wave
    try:
        with _wave.open(str(path), "rb") as wf:
            ch = max(1, wf.getnchannels())
            sw = wf.getsampwidth()
            rate = wf.getframerate()
            n = wf.getnframes()
            if sw != 2 or n <= 0 or rate <= 0:
                return None
            raw = wf.readframes(n)
    except Exception:  # noqa: BLE001
        return None
    a = _array.array("h")
    a.frombytes(raw)
    if sys.byteorder != "little":
        a.byteswap()
    m = edge_click_metrics_pcm(a, ch, rate, 0, n, ms=ms, compute_dc=True)
    if m is None:
        return None
    m.update({"rate": rate, "channels": ch, "frames": int(n),
              "duration_s": round(n / float(rate), 3)})
    return m


def audio_edge_report_from_pcm(samples, ch: int, rate: int, spans: list,
                               stage: str = "post_concat", meta: dict | None = None) -> dict:
    """엔진이 컷을 이어 붙인 직후(narration PCM) 컷별 경계 클릭을 실측한 리포트를 만든다.

    spans = [(scene_index, scene_id, start_frame, end_frame), …] — 이어 붙인 뒤 각 컷 데이터의 위치.
    """
    rows: list[dict] = []
    detected: list[dict] = []
    mx = {"first_abs": 0.0, "first5_peak": 0.0, "first_jump": 0.0,
          "end_abs": 0.0, "last5_peak": 0.0, "last_jump": 0.0}
    for it in spans or []:
        try:
            idx, sid, st, en = int(it[0]), str(it[1]), int(it[2]), int(it[3])
        except (TypeError, ValueError, IndexError):
            continue
        m = edge_click_metrics_pcm(samples, ch, rate, st, en, compute_dc=False,
                                   thresholds=EDGE_POST_THRESHOLDS)
        if m is None:
            continue
        row = {"scene": idx + 1, "id": sid, **m}
        rows.append(row)
        for k in mx:
            mx[k] = max(mx[k], float(m.get(k) or 0.0))
        if m["status"] == "FAIL":
            detected.append({k: row.get(k) for k in ("scene", "id", "first_abs", "first5_peak",
                                                     "first_jump", "end_abs", "last5_peak",
                                                     "last_jump", "reasons")})
    warn_n = sum(1 for r in rows if r.get("status") == "WARN")
    status = "FAIL" if detected else ("WARN" if warn_n else ("PASS" if rows else "SKIP"))
    counts = {"checked": len(rows), "click": len(detected), "warn": warn_n,
              "max_first_abs": round(mx["first_abs"], 4), "max_first5_peak": round(mx["first5_peak"], 4),
              "max_first_jump": round(mx["first_jump"], 4), "max_end_abs": round(mx["end_abs"], 4),
              "max_last5_peak": round(mx["last5_peak"], 4), "max_last_jump": round(mx["last_jump"], 4)}
    out = {"version": EDGE_CLICK_RULE_VERSION, "stage": stage, "status": status, "counts": counts,
           "rows": rows, "detected": detected, "thresholds": dict(EDGE_POST_THRESHOLDS),
           "note": EDGE_POST_NOTE}
    if isinstance(meta, dict):
        out.update(meta)
    return out


def check_audio_edge_clicks(job: dict | None = None, paths: list | None = None,
                            strict: bool = False, engine: dict | None = None) -> dict:
    """v2.8.0 ①-a 파형 경계 클릭 게이트 — 첫/끝 샘플 점프 · 5ms 급등 · DC.

    · engine=엔진이 조립 직후(narration.wav) 실측한 리포트(audio_edge_report_from_pcm)를 주면 그 결과를 쓴다.
        → 보정 뒤에도 남은 클릭(detected)은 errors(FAIL) · 경고행은 warnings.
    · 없으면 job.audio · scenes[].audio(원본 TTS WAV)를 잰다 → 원본 경계 점프는 warnings
      (엔진이 코사인 페이드 + 순수 0 패드로 보정하므로 렌더를 막지 않는다 · strict → errors).
    """
    errors: list[dict] = []
    warns: list[dict] = []
    info: list[str] = []
    base = {"rule_version": EDGE_CLICK_RULE_VERSION, "thresholds": dict(EDGE_CLICK_THRESHOLDS),
            "note": EDGE_CLICK_NOTE}
    if isinstance(engine, dict) and (engine.get("counts") or {}).get("checked"):
        rows = engine.get("rows") or []
        for d in engine.get("detected") or []:
            errors.append({"type": "audio_edge_click", "field": d.get("id"),
                           "first_abs": d.get("first_abs"), "first5_peak": d.get("first5_peak"),
                           "first_jump": d.get("first_jump"), "end_abs": d.get("end_abs"),
                           "last5_peak": d.get("last5_peak"), "last_jump": d.get("last_jump"),
                           "reasons": d.get("reasons") or [],
                           "message": (f"[{d.get('id')}] 조립 후 경계 클릭 — first_jump {d.get('first_jump')} · "
                                       f"last_jump {d.get('last_jump')} · end_abs {d.get('end_abs')} ("
                                       + "; ".join(str(x) for x in (d.get("reasons") or [])[:3]) + ")")})
        for r in rows:
            if r.get("status") == "WARN":
                item = {"type": "audio_edge_warn", "field": r.get("id"),
                        "message": (f"[{r.get('id')}] 조립 후 경계 파형 경고 — "
                                    + "; ".join(str(x) for x in (r.get("reasons") or [])[:3]))}
                (errors if strict else warns).append(item)
        cnt = dict(engine.get("counts") or {})
        status = "FAIL" if errors else ("WARN" if warns else "PASS")
        return {"status": status, "errors": errors, "warnings": warns,
                "info": [f"엔진 조립 후 경계 실측 {cnt.get('checked', 0)}컷 — 클릭 {cnt.get('click', 0)}컷 · "
                         f"max first_jump {cnt.get('max_first_jump', 0)} · max last_jump {cnt.get('max_last_jump', 0)} · "
                         f"max end_abs {cnt.get('max_end_abs', 0)}"],
                "rows": rows, "detected": engine.get("detected") or [], "counts": cnt,
                "source": "engine", "rule_version": EDGE_CLICK_RULE_VERSION,
                "thresholds": engine.get("thresholds") or dict(EDGE_POST_THRESHOLDS),
                "note": engine.get("note") or EDGE_POST_NOTE}
    # ── 원본 WAV 직접 검사
    if paths is None:
        pairs = _audio_paths(job or {})
    else:
        pairs = []
        for k, it in enumerate(paths or []):
            if isinstance(it, (tuple, list)) and len(it) >= 3:
                pairs.append((int(it[0]), str(it[1]), Path(it[2]).expanduser()))
            elif isinstance(it, (tuple, list)) and len(it) == 2:
                pairs.append((k, str(it[0]), Path(it[1]).expanduser()))
            elif it:
                pairs.append((k, Path(str(it)).stem, Path(str(it)).expanduser()))
    if not pairs:
        info.append("오디오 파일 목록(job.audio · scenes[].audio)이 없어 경계 클릭 검사를 건너뜀")
        return {"status": "SKIP", "errors": errors, "warnings": warns, "info": info, "rows": [],
                "detected": [], "warned": [],
                "counts": {"checked": 0, "click": 0, "warn": 0, "missing": 0, "unreadable": 0}, **base}
    rows: list[dict] = []
    detected: list[dict] = []
    warned: list[dict] = []
    missing = unreadable = 0
    for i, sid, p in pairs:
        r0 = {"scene": i + 1, "id": sid, "file": p.name, "path": str(p)}
        if not p.exists():
            missing += 1
            rows.append({**r0, "status": "SKIP", "note": "missing"})
            continue
        m = edge_click_metrics(p)
        if m is None:
            unreadable += 1
            rows.append({**r0, "status": "SKIP", "note": "unreadable(16bit PCM WAV 아님)"})
            continue
        rows.append({**r0, **m})
        if m["status"] == "FAIL":
            detected.append({"field": sid, "file": p.name, **{k: m.get(k) for k in (
                "first_abs", "first5_peak", "first_jump", "end_abs", "last5_peak", "last_jump",
                "dc_offset", "reasons")}})
        elif m["status"] == "WARN":
            warned.append({"field": sid, "file": p.name, **{k: m.get(k) for k in (
                "first5_peak", "first_jump", "last5_peak", "last_jump", "end_abs",
                "dc_offset", "reasons")}})
    if missing:
        info.append(f"오디오 파일 {missing}개가 로컬에 없어 경계 클릭 검사 제외")
    if unreadable:
        warns.append({"type": "audio_edge_unreadable", "field": "job",
                      "message": f"경계 클릭을 읽지 못한 오디오 {unreadable}개(16bit PCM WAV 아님)"})
    _hit_ids = [str(d["field"]) for d in detected] + [str(d["field"]) for d in warned]
    if _hit_ids:
        _cls = detected + warned
        _worst_f = max(_cls, key=lambda x: max(float(x.get("first_jump") or 0), float(x.get("first5_peak") or 0)))
        _worst_e = max(_cls, key=lambda x: float(x.get("end_abs") or 0))
        msg = (f"원본 TTS 컷 경계 클릭 위험 {len(_hit_ids)}컷/{len(rows) - missing - unreadable}컷 "
               f"(첫 5ms 급등 최대 {float(_worst_f.get('first5_peak') or 0):.3f} · "
               f"끝 비영 최대 {float(_worst_e.get('end_abs') or 0):.3f}) — "
               f"{', '.join(_hit_ids[:16])}{'…' if len(_hit_ids) > 16 else ''} · "
               "엔진이 조립 직전 DC 제거 + 코사인 페이드 인 20ms/아웃 40ms + 순수 0 패드(앞 15ms·뒤 30ms)로 "
               "자동 보정합니다(원본 WAV 정리 권장 · strict_edge_click=true 면 FAIL)")
        item = {"type": "audio_edge_raw", "field": ", ".join(_hit_ids[:8]), "ids": _hit_ids[:200],
                "message": msg}
        (errors if strict else warns).append(item)
    _checked = len(rows) - missing - unreadable
    status = "FAIL" if errors else ("WARN" if warns else ("PASS" if _checked else "SKIP"))
    if _checked:
        info.append(f"원본 컷 경계 클릭 검사 {_checked}컷 — 클릭급 {len(detected)}컷 · 경계 급등 {len(warned)}컷")
    return {"status": status, "errors": errors, "warnings": warns, "info": info, "rows": rows,
            "detected": detected, "warned": warned,
            "counts": {"checked": _checked, "click": len(detected), "warn": len(warned),
                       "missing": missing, "unreadable": unreadable}, **base}


# ── 화자별 활성 RMS(볼륨) 편차 게이트 ─────────────────────────────────────────
CAST_LOUDNESS_RULE_VERSION = "1.0.0"
CAST_LOUDNESS_WARN_DB = 2.0      # 주인공·내레이션 평균 대비 조연 편차 WARN
CAST_LOUDNESS_FAIL_DB = 4.0      # 같은 기준 FAIL
CAST_LOUDNESS_GATE_DBFS = -45.0  # 이보다 큰 20ms 프레임만 '활성 구간'으로 센다
CAST_LOUDNESS_FRAME_MS = 20.0


def active_rms_db(path, frame_ms: float = CAST_LOUDNESS_FRAME_MS,
                  gate_db: float = CAST_LOUDNESS_GATE_DBFS) -> dict | None:
    """컷 WAV 의 활성 구간 RMS(dBFS) — 무음(−45dBFS 이하) 프레임을 뺀 20ms 프레임 평균 전력."""
    import wave as _wave
    try:
        with _wave.open(str(path), "rb") as wf:
            ch = max(1, wf.getnchannels())
            sw = wf.getsampwidth()
            rate = wf.getframerate()
            n = wf.getnframes()
            if sw != 2 or n <= 0 or rate <= 0:
                return None
            raw = wf.readframes(n)
    except Exception:  # noqa: BLE001
        return None
    k = max(1, int(rate * frame_ms / 1000.0))
    gate = 10.0 ** (gate_db / 20.0)
    try:
        import numpy as _np
        x = _np.frombuffer(raw, dtype="<i2").astype(_np.float64) / 32768.0
        if ch > 1:
            x = x[: (len(x) // ch) * ch].reshape(-1, ch)
            x = _np.sqrt((x * x).mean(axis=1))
        m = len(x) // k
        if m <= 0:
            return None
        seg = x[: m * k].reshape(m, k)
        rms = _np.sqrt((seg * seg).mean(axis=1))
        act = rms[rms > gate]
        peak = float(_np.abs(x).max()) if len(x) else 0.0
        active_ratio = float(len(act)) / float(m)
        if len(act) == 0:
            return {"active_db": None, "peak_db": round(20.0 * math.log10(max(peak, 1e-9)), 2),
                    "active_ratio": round(active_ratio, 3), "duration_s": round(n / float(rate), 3)}
        active_db = 20.0 * math.log10(max(float(_np.sqrt((act * act).mean())), 1e-9))
        return {"active_db": round(active_db, 2), "peak_db": round(20.0 * math.log10(max(peak, 1e-9)), 2),
                "active_ratio": round(active_ratio, 3), "duration_s": round(n / float(rate), 3)}
    except ImportError:
        pass
    # numpy 없는 환경 — 순수 파이썬 폴백
    import array as _array
    a = _array.array("h")
    a.frombytes(raw)
    if sys.byteorder != "little":
        a.byteswap()
    frames = len(a) // ch
    m = frames // k
    if m <= 0:
        return None
    act_pow: list[float] = []
    peak = 0.0
    for fi in range(m):
        s2 = 0.0
        base = fi * k * ch
        for j in range(base, base + k * ch):
            v = a[j] / 32768.0
            s2 += v * v
            av = abs(v)
            if av > peak:
                peak = av
        if math.sqrt(s2 / (k * ch)) > gate:
            act_pow.append(s2 / (k * ch))
    if not act_pow:
        return {"active_db": None, "peak_db": round(20.0 * math.log10(max(peak, 1e-9)), 2),
                "active_ratio": 0.0, "duration_s": round(frames / float(rate), 3)}
    active_db = 10.0 * math.log10(sum(act_pow) / len(act_pow))
    return {"active_db": round(active_db, 2), "peak_db": round(20.0 * math.log10(max(peak, 1e-9)), 2),
            "active_ratio": round(len(act_pow) / float(m), 3),
            "duration_s": round(frames / float(rate), 3)}


def _cast_role_of(job: dict, speaker: str, sc: dict | None = None) -> str:
    """화자 라벨 → 'main'(주인공·내레이션) | 'support'."""
    spk = str(speaker or "").strip()
    sc = sc if isinstance(sc, dict) else {}
    role = str(sc.get("sub_role") or sc.get("role") or "").strip().lower()
    if not spk or role == "narration" or spk == RULE_PROTAGONIST:
        return "main"
    for k in ("cast", "speakers", "speaker_meta", "voice_cast", "roles", "characters_meta"):
        raw = job.get(k)
        spec = None
        if isinstance(raw, dict) and isinstance(raw.get(spk), (dict, str)):
            spec = raw.get(spk)
        elif isinstance(raw, list):
            for it in raw:
                if isinstance(it, dict) and str(it.get("name") or it.get("speaker") or "").strip() == spk:
                    spec = it
                    break
        if isinstance(spec, dict):
            rr = str(spec.get("role") or spec.get("cast_role") or "").strip().lower()
            if rr in ("protagonist", "main", "lead", "주인공", "주연", "narration", "내레이션"):
                return "main"
            if rr in ("supporting", "support", "조연", "sub"):
                return "support"
        elif isinstance(spec, str) and spec.strip().lower() in ("protagonist", "main", "lead", "주인공", "주연"):
            return "main"
    return "support"


def check_cast_loudness(job: dict | None = None, paths: list | None = None,
                        engine: dict | None = None) -> dict:
    """v2.8.0 ①-b 화자별 활성 RMS(볼륨) 편차 게이트.

    주인공·내레이션(빈 speaker · sub_role=narration · '이나락' · cast role 주연) 평균 활성 RMS 와
    조연 화자별 평균의 차이가 ±warn_db(기본 2.0) 초과 → WARN · ±fail_db(기본 4.0) 초과 → FAIL.
    job cast_loudness_warn_db / cast_loudness_fail_db 로 조정 · engine=엔진 실측 리포트면 그대로 사용.
    """
    if isinstance(engine, dict) and (engine.get("counts") or {}).get("checked"):
        return engine
    job = job or {}
    try:
        warn_db = float(job.get("cast_loudness_warn_db") if job.get("cast_loudness_warn_db") not in (None, "")
                        else CAST_LOUDNESS_WARN_DB)
        fail_db = float(job.get("cast_loudness_fail_db") if job.get("cast_loudness_fail_db") not in (None, "")
                        else CAST_LOUDNESS_FAIL_DB)
    except (TypeError, ValueError):
        warn_db, fail_db = CAST_LOUDNESS_WARN_DB, CAST_LOUDNESS_FAIL_DB
    if fail_db < warn_db:
        fail_db = warn_db
    errors: list[dict] = []
    warns: list[dict] = []
    info: list[str] = []
    rows: list[dict] = []
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    if paths is None:
        pairs = _audio_paths(job)
    else:
        pairs = []
        for k, it in enumerate(paths or []):
            if isinstance(it, (tuple, list)) and len(it) >= 3:
                pairs.append((int(it[0]), str(it[1]), Path(it[2]).expanduser()))
            elif isinstance(it, (tuple, list)) and len(it) == 2:
                pairs.append((k, str(it[0]), Path(it[1]).expanduser()))
            elif it:
                pairs.append((k, Path(str(it)).stem, Path(str(it)).expanduser()))
    base = {"rule_version": CAST_LOUDNESS_RULE_VERSION,
            "thresholds": {"warn_db": warn_db, "fail_db": fail_db,
                           "gate_dbfs": CAST_LOUDNESS_GATE_DBFS, "frame_ms": CAST_LOUDNESS_FRAME_MS}}
    if not pairs:
        return {"errors": [], "warnings": [], "info": ["오디오 파일 목록이 없어 화자별 볼륨 편차 검사를 건너뜀"],
                "status": "SKIP", "rows": [], "groups": [],
                "counts": {"checked": 0, "groups": 0, "deviations": 0, "fail": 0}, **base}
    per_speaker: dict[str, list[float]] = {}
    per_role: dict[str, str] = {}
    checked = skipped_silent = 0
    for i, sid, p in pairs:
        sc_i = scenes[i] if i < len(scenes) and isinstance(scenes[i], dict) else {}
        if not p.exists():
            rows.append({"id": sid, "status": "SKIP", "note": "missing"})
            continue
        if scene_is_silent(sc_i, p):
            skipped_silent += 1
            rows.append({"id": sid, "status": "SKIP", "note": "silent"})
            continue
        m = active_rms_db(p)
        if m is None or m.get("active_db") is None:
            rows.append({"id": sid, "status": "SKIP", "note": "no_active_or_unreadable"})
            continue
        checked += 1
        spk = str(sc_i.get("speaker") or "").strip() or "내레이션"
        role = _cast_role_of(job, str(sc_i.get("speaker") or ""), sc_i)
        per_role.setdefault(spk, role)
        if role == "main":
            per_role[spk] = "main"
        per_speaker.setdefault(spk, []).append(float(m["active_db"]))
        rows.append({"scene": i + 1, "id": sid, "speaker": spk, "role": role,
                     "active_db": m["active_db"], "peak_db": m["peak_db"],
                     "active_ratio": m["active_ratio"], "status": "OK"})
    groups: list[dict] = []
    for spk, vals in per_speaker.items():
        groups.append({"speaker": spk, "role": per_role.get(spk, "support"), "cuts": len(vals),
                       "active_db": round(sum(vals) / len(vals), 2),
                       "min_db": round(min(vals), 2), "max_db": round(max(vals), 2)})
    main_g = [g for g in groups if g["role"] == "main"]
    sup_g = [g for g in groups if g["role"] != "main"]
    main_vals = [v for spk, vals in per_speaker.items() if per_role.get(spk) == "main" for v in vals]
    if checked == 0:
        return {"errors": errors, "warnings": warns, "info": ["활성 구간이 있는 오디오가 없어 화자별 볼륨 검사 생략"],
                "status": "SKIP", "rows": rows, "groups": groups,
                "counts": {"checked": 0, "groups": 0, "deviations": 0, "fail": 0}, **base}
    if not main_vals or not sup_g:
        info.append(f"화자 그룹이 1종류(주인공·내레이션 {len(main_vals)}컷 · 조연 {sum(g['cuts'] for g in sup_g)}컷) — "
                    "화자별 볼륨 편차 검사 생략")
        return {"errors": errors, "warnings": warns, "info": info, "status": "SKIP", "rows": rows,
                "groups": groups, "counts": {"checked": checked, "groups": len(groups), "deviations": 0, "fail": 0}, **base}
    main_db = sum(main_vals) / len(main_vals)
    for g in groups:
        g["main_db"] = round(main_db, 2)
        if g["role"] == "main":
            g["deviation_db"] = round(g["active_db"] - main_db, 2)
            g["status"] = "MAIN"
            continue
        dev = round(g["active_db"] - main_db, 2)
        g["deviation_db"] = dev
        g["status"] = "OK"
        if abs(dev) >= fail_db:
            g["status"] = "FAIL"
            errors.append({"type": "cast_loudness", "field": g["speaker"], "speaker": g["speaker"],
                           "cuts": g["cuts"], "active_db": g["active_db"], "main_db": round(main_db, 2),
                           "deviation_db": dev,
                           "message": (f"조연 '{g['speaker']}'({g['cuts']}컷) 활성 RMS {g['active_db']:.1f} dBFS 가 "
                                       f"주인공·내레이션 평균 {main_db:.1f} dBFS 보다 {dev:+.1f} dB — "
                                       f"허용 ±{fail_db:g}dB 초과(FAIL). 이 화자 컷의 음량을 맞추세요")})
        elif abs(dev) >= warn_db:
            g["status"] = "WARN"
            warns.append({"type": "cast_loudness_warn", "field": g["speaker"], "speaker": g["speaker"],
                          "cuts": g["cuts"], "active_db": g["active_db"], "main_db": round(main_db, 2),
                          "deviation_db": dev,
                          "message": (f"조연 '{g['speaker']}'({g['cuts']}컷) 활성 RMS {g['active_db']:.1f} dBFS — "
                                      f"주인공·내레이션 평균 {main_db:.1f} dBFS 대비 {dev:+.1f} dB "
                                      f"(허용 ±{warn_db:g}dB 초과 · WARN)")})
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    dev_n = sum(1 for g in sup_g if abs(g.get("deviation_db") or 0.0) >= warn_db)
    info.append(f"화자별 활성 RMS: 주인공·내레이션 {main_db:.1f} dBFS({len(main_g)}그룹·{len(main_vals)}컷) · "
                f"조연 {len(sup_g)}그룹 — 편차 {dev_n}그룹")
    return {"errors": errors, "warnings": warns, "info": info, "status": status, "rows": rows,
            "groups": groups, "counts": {"checked": checked, "groups": len(groups),
                                         "deviations": dev_n, "fail": len(errors),
                                         "main_db": round(main_db, 2), "skipped_silent": skipped_silent}, **base}


# ── ② Gate 3: 립싱크·눈 깜빡임 누락 게이트 ───────────────────────────────────
LIPSYNC_GATE_RULE_VERSION = "1.1.0"   # 2026-12-30: scene_id/scene_index 정확 매칭(off-by-one 제거)


def _scene_patch_kinds(sc: dict) -> tuple[bool, bool]:
    """장면 parts 패치 중 입(mouth_open/mouth_half) 패치·눈(eyes_closed/blink) 패치 존재 여부."""
    mouth = eyes = False
    for sp in _part_specs(sc):
        tag = " ".join(str(sp.get(k) or "") for k in ("id", "name", "tag", "role", "type")).lower()
        if "mouth" in tag or "입" in tag:
            mouth = True
        if "eye" in tag or "blink" in tag or "눈" in tag:
            eyes = True
        if sp.get("closed_patch"):
            eyes = True
        for v in _variant_list(sp):
            src = str(v.get("src") or v.get("image") or "").lower()
            if "mouth_open" in src or "mouth_half" in src:
                mouth = True
            if "eyes_closed" in src or "blink" in src:
                eyes = True
    for k in ("mouth_open", "mouth_patch", "mouth_patches", "mouth_half"):
        if sc.get(k):
            mouth = True
    for k in ("eyes_closed", "eye_patch", "blink", "blink_box"):
        if sc.get(k):
            eyes = True
    return mouth, eyes


def _engine_lipsync_sets(engine: dict | None) -> tuple[set, set, set, set]:
    """엔진 코드 입·눈 리포트(mouth_code · blink_code) → (mouth_id, mouth_idx, eye_id, eye_idx).

    v2.9.1 (2026-12-30) — 장면 id 문자열과 scene_index 숫자를 **분리**해 돌려준다.
    예전엔 한 집합에 섞어 두고 `sid in S or (i+1) in S or i in S` 로 봤는데, `i` 는 0-based 배열
    인덱스이고 엔진 scene_index 는 idx+1(1-based)이라 `i in S` 가 **앞 장면**의 실적과 우연히 일치해
    바로 뒤 컷을 패치된 것처럼 오탐했다(EP21 v4: mouth 59→75 · 누락 18→4 로 과소 집계).
    """
    mouth_ids: set = set()
    mouth_idx: set = set()
    eye_ids: set = set()
    eye_idx: set = set()
    eng = engine if isinstance(engine, dict) else {}
    for key, ids, idx in (("mouth_code", mouth_ids, mouth_idx), ("blink_code", eye_ids, eye_idx)):
        for r in eng.get(key) or []:
            if not isinstance(r, dict):
                continue
            if r.get("scene") not in (None, ""):
                ids.add(str(r.get("scene")))
            if r.get("scene_index") is not None:
                try:
                    idx.add(int(r.get("scene_index")))
                except (TypeError, ValueError):
                    pass
    return mouth_ids, mouth_idx, eye_ids, eye_idx


def check_lipsync_gate(job: dict, engine: dict | None = None) -> dict:
    """v2.8.0 ② Gate 3 립싱크·눈 깜빡임 누락 게이트 (EP21 재발 방지).

    대사 컷(발화 있음 · 무음 아님)이 `char:"none"` 통째 AI 컷이면서
      mouth_open/mouth_half 패치(parts) · eyes_closed/blink 패치 · 엔진 코드 입·눈(mouth_code/blink_code)
    이 job 전체에서 **0건**이면 FAIL 로 렌더를 막는다.
    job `allow_static_mouth: true`(또는 컷 id 목록) 를 명시했을 때만 WARN 으로 강등한다.
    """
    errors: list[dict] = []
    warns: list[dict] = []
    info: list[str] = []
    job = job or {}
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    eng_mouth, eng_mouth_idx, eng_eyes, eng_eyes_idx = _engine_lipsync_sets(engine)
    opt = job.get("allow_static_mouth")
    opt_all = opt is True
    opt_ids = {str(x) for x in opt} if isinstance(opt, (list, tuple, set)) else set()
    dialogue_none: list[dict] = []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        if scene_is_silent(sc):
            continue
        narr, _ = narration_of(sc, job)
        if not (str(narr or "").strip() or subtitle_of(sc).strip()):
            continue
        if str(sc.get("char") or "").strip().lower() != "none":
            continue
        sid = str(sc.get("id") or i + 1)
        if sid in opt_ids:
            continue
        m, e = _scene_patch_kinds(sc)
        # v2.9.1 — 같은 장면만 매칭: 장면 id 문자열 또는 이 장면의 1-based 순번(i+1 == 엔진 scene_index).
        #          0-based 인덱스 i 는 앞 장면의 scene_index 와 겹치므로 쓰지 않는다(off-by-one 제거).
        if (sid in eng_mouth or (i + 1) in eng_mouth_idx) and not m:
            m = True
        if (sid in eng_eyes or (i + 1) in eng_eyes_idx) and not e:
            e = True
        dialogue_none.append({"scene": i + 1, "id": sid, "mouth": m, "eyes": e})
    base = {"rule_version": LIPSYNC_GATE_RULE_VERSION,
            "engine_evidence": {"mouth_code": len(eng_mouth) + len(eng_mouth_idx),
                                "blink_code": len(eng_eyes) + len(eng_eyes_idx)}}
    if not dialogue_none:
        return {"errors": errors, "warnings": warns, "status": "SKIP", "rows": [],
                "info": ["char:\"none\" 대사 컷이 없어 Gate 3 립싱크 게이트 생략"],
                "counts": {"dialogue_none": 0, "missing": 0, "mouth": 0, "eyes": 0}, **base}
    none_ids = [d["id"] for d in dialogue_none]
    mouth_cuts = [d["id"] for d in dialogue_none if d["mouth"]]
    eye_cuts = [d["id"] for d in dialogue_none if d["eyes"]]
    violations = [d["id"] for d in dialogue_none if not d["mouth"] and not d["eyes"]]
    total_cov = len(set(mouth_cuts) | set(eye_cuts))
    fix_msg = ("해결: 각 대사 컷에 parts(mouth_open PNG 패치, 태그 mouth) 또는 eyes_closed/blink 패치를 추가하거나 "
               "char 를 캐릭터 합성 컷으로 바꿔 엔진 코드 입·눈(mouth_open·eyes_closed)을 쓰게 하세요. "
               "정지 입 컷을 명시적으로 허용하려면 job 에 \"allow_static_mouth\": true")
    if total_cov == 0:
        item = {"type": "lipsync_missing", "field": ", ".join(none_ids[:8]), "ids": none_ids[:200],
                "message": (f"Gate 3 FAIL — 대사 컷 {len(none_ids)}컷 전부 char:\"none\" 통째 AI 컷인데 "
                            f"mouth_open/eyes_closed 패치도 엔진 코드 입·눈도 0건(mouth 0 · eyes 0)입니다 "
                            f"— 렌더하면 입·눈이 통째로 멈춥니다. 컷: {', '.join(none_ids[:24])}"
                            f"{'…' if len(none_ids) > 24 else ''} · {fix_msg}")}
        if opt_all:
            item["type"] = "lipsync_static_allowed"
            item["message"] = ("allow_static_mouth=true — 정지 입 컷 허용(WARN). " + item["message"])
            warns.append(item)
        else:
            errors.append(item)
    elif violations:
        warns.append({"type": "lipsync_partial", "field": ", ".join(violations[:8]), "ids": violations[:200],
                      "message": (f"Gate 3 WARN — char:\"none\" 대사 컷 {len(none_ids)}컷 중 {len(violations)}컷에 "
                                  f"입·눈 패치가 없습니다(패치·코드 적용 {total_cov}컷). 빠진 컷: "
                                  f"{', '.join(violations[:24])}{'…' if len(violations) > 24 else ''} · {fix_msg}")})
    if total_cov > 0 and len(mouth_cuts) == 0:
        warns.append({"type": "lipsync_no_mouth", "field": "job", "ids": none_ids[:200],
                      "message": (f"Gate 3 WARN — eyes_closed/blink 패치 {len(eye_cuts)}컷은 있지만 "
                                  "mouth_open(입) 패치는 0컷입니다 — 입이 움직이지 않습니다")})
    elif total_cov > 0 and len(eye_cuts) == 0:
        warns.append({"type": "lipsync_no_eyes", "field": "job", "ids": none_ids[:200],
                      "message": (f"Gate 3 WARN — mouth_open 패치 {len(mouth_cuts)}컷은 있지만 "
                                  "eyes_closed/blink(눈) 패치는 0컷입니다 — 눈 깜빡임이 없습니다")})
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    if status == "PASS":
        info.append(f"Gate 3 립싱크·눈: char:none 대사 컷 {len(none_ids)}컷 — 입 {len(mouth_cuts)}컷 · 눈 {len(eye_cuts)}컷 "
                    f"(패치·코드 적용 {total_cov}컷)")
    rows = []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or i + 1)
        hit = next((d for d in dialogue_none if d["id"] == sid), None)
        if hit:
            rows.append({"scene": hit["scene"], "id": sid, "mouth": hit["mouth"], "eyes": hit["eyes"],
                         "status": "PASS" if (hit["mouth"] or hit["eyes"]) else "MISSING"})
    return {"errors": errors, "warnings": warns, "info": info, "status": status, "rows": rows,
            "counts": {"dialogue_none": len(none_ids), "missing": len(violations),
                       "mouth": len(mouth_cuts), "eyes": len(eye_cuts), "covered": total_cov}, **base}


# ── ③ 다인 컷 / 조연 비율 메타 게이트 ─────────────────────────────────────────
CAST_RATIO_RULE_VERSION = "1.0.0"
CAST_RATIO_TOL = 0.06
CAST_RATIO_CONSISTENCY_TOL = 0.06


def _cast_scale_map(raw) -> dict[str, float]:
    """cast_scale/cast_ratios/cast 메타 → {이름: 배율}. dict 또는 list[{name, scale|height_ratio|head_ratio|ratio}]"""
    out: dict[str, float] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            nm = str(k).strip()
            if not nm:
                continue
            if isinstance(v, dict):
                for kk in ("scale", "height_ratio", "ratio", "head_ratio"):
                    if v.get(kk) not in (None, ""):
                        try:
                            out[nm] = float(v[kk])
                            break
                        except (TypeError, ValueError):
                            pass
            elif v not in (None, ""):
                try:
                    out[nm] = float(v)
                except (TypeError, ValueError):
                    pass
    elif isinstance(raw, (list, tuple)):
        for it in raw:
            if isinstance(it, dict):
                nm = str(it.get("name") or it.get("id") or it.get("char") or "").strip()
                if not nm:
                    continue
                for kk in ("scale", "height_ratio", "ratio", "head_ratio"):
                    if it.get(kk) not in (None, ""):
                        try:
                            out[nm] = float(it[kk])
                            break
                        except (TypeError, ValueError):
                            pass
    return out


def _scene_cast_names(sc: dict) -> list[str]:
    """장면에 나오는 캐릭터 이름 — 합성 캐릭터(char/char2/characters) + cast/cast_scale 메타."""
    names = [cid for cid, _ in _scene_char_entries(sc)]

    def _add(nm) -> None:
        s = str(nm or "").strip()
        if s and s.lower() not in ("none", "off", "-") and s not in names:
            names.append(s)
    raw = sc.get("cast")
    if isinstance(raw, (list, tuple)):
        for it in raw:
            if isinstance(it, str):
                _add(it)
            elif isinstance(it, dict):
                _add(it.get("name") or it.get("id") or it.get("char"))
    elif isinstance(raw, dict):
        for k in raw:
            _add(k)
    for key in ("cast_scale", "cast_ratios"):
        rv = sc.get(key)
        if isinstance(rv, dict):
            for k in rv:
                _add(k)
        elif isinstance(rv, (list, tuple)):
            for it in rv:
                if isinstance(it, dict):
                    _add(it.get("name") or it.get("id") or it.get("char"))
    return names


def _resolve_job_path(job: dict, raw) -> Path | None:
    s = str(raw or "").strip()
    if not s or s.startswith(("data:", "http://", "https://")):
        return None
    p = Path(s).expanduser()
    if p.is_absolute():
        return p
    cands: list[Path] = []
    src = str(job.get("_source") or "").strip()
    if src:
        try:
            cands.append(Path(src).expanduser().resolve().parent / p)
        except Exception:  # noqa: BLE001
            pass
    cands += [Path.cwd() / p, QC_DIR / p, QC_DIR.parent / p]
    for c in cands:
        if c.exists():
            return c
    return cands[0] if cands else p


def _cast_ratio_reference(job: dict) -> tuple[dict | None, str | None, str]:
    """(기준 비율 dict, 기준 파일 경로, 문제 메시지).

    우선순위: job cast_ratio(인라인 dict) → cast_ratio_ref(JSON·이미지) → 엔진 presets/cast_ratio.json.
    """
    for k in ("cast_ratio", "cast_ratio_ref_inline"):
        inline = job.get(k)
        if isinstance(inline, dict) and inline:
            return _cast_scale_map(inline), None, ""
    ref = job.get("cast_ratio_ref")
    if isinstance(ref, str) and ref.strip():
        p = _resolve_job_path(job, ref.strip())
        if p is None or not p.exists():
            return None, (str(p) if p else ref), f"cast_ratio_ref 파일이 없습니다: {ref}"
        if p.suffix.lower() == ".json":
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    for k in ("cast_ratio", "cast_scale", "ratios", "cast"):
                        if isinstance(data.get(k), dict):
                            data = data[k]
                            break
                    mp = _cast_scale_map(data)
                    if mp:
                        return mp, str(p), ""
                return None, str(p), f"cast_ratio_ref JSON 에 비율이 없습니다: {p.name}"
            except Exception as e:  # noqa: BLE001
                return None, str(p), f"cast_ratio_ref JSON 읽기 실패({type(e).__name__}): {p.name}"
        # 이미지·기타 기준 파일 — 존재 확인만(수치 비교는 불가)
        return None, str(p), ""
    for base in (QC_DIR.parent / "presets" / "cast_ratio.json",
                 QC_DIR / "xgoback_auto" / "cast_ratio.json"):
        if base.exists():
            try:
                data = json.loads(base.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    for k in ("cast_ratio", "cast_scale", "ratios", "cast"):
                        if isinstance(data.get(k), dict):
                            data = data[k]
                            break
                    mp = _cast_scale_map(data)
                    if mp:
                        return mp, str(base), ""
            except Exception:  # noqa: BLE001
                pass
    return None, None, ""


def check_cast_ratio_gate(job: dict) -> dict:
    """v2.8.0 ③ 다인(투샷 이상) 컷 / 조연 비율 메타(cast_scale · cast_ratio_ref) 게이트.

    · 다인 컷 판정: 합성 캐릭터 2명 이상 · cast/cast_scale 에 이름 2개 이상 · multi_person=true · cast_count>=2
    · 기준 누락(cast_scale·cast_ratio_ref·컷별 scale 모두 없음) → WARN (다인 컷 ID 목록)
    · 등록 기준(cast_ratio_ref JSON · cast_ratio 인라인 · presets/cast_ratio.json)이나
      컷 간 등신·키 비율과 충돌(±tol 초과) → WARN (값 비교 안내)
    기본 WARN · job strict_cast_ratio=true → FAIL.
    """
    errors: list[dict] = []
    warns: list[dict] = []
    info: list[str] = []
    job = job or {}
    scenes = job.get(job.get("_scenes_key") or "scenes") or []
    strict = job.get("strict_cast_ratio") is True
    job_scale = _cast_scale_map(job.get("cast_scale") or job.get("cast_ratios"))
    ref_map, ref_path, ref_problem = _cast_ratio_reference(job)
    multi: list[tuple[int, str, list[str]]] = []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        names = _scene_cast_names(sc)
        try:
            cnt_meta = int(sc.get("cast_count") or 0)
        except (TypeError, ValueError):
            cnt_meta = 0
        if len(names) >= 2 or sc.get("multi_person") is True or cnt_meta >= 2:
            multi.append((i, str(sc.get("id") or i + 1), names))
    base = {"rule_version": CAST_RATIO_RULE_VERSION,
            "tolerance": CAST_RATIO_TOL, "consistency_tolerance": CAST_RATIO_CONSISTENCY_TOL}
    if not multi:
        return {"errors": errors, "warnings": warns, "status": "SKIP",
                "info": ["다인(투샷 이상) 컷이 없어 캐릭터 비율 검사 생략"],
                "multi_cuts": [], "missing": [], "conflicts": [],
                "counts": {"multi": 0, "missing": 0, "conflicts": 0},
                "reference": {"path": ref_path, "ratios": ref_map or {}, "problem": ref_problem}, **base}
    if ref_problem:
        warns.append({"type": "cast_ratio_ref_missing", "field": "cast_ratio_ref",
                      "message": f"{ref_problem} — 기준 비율·이미지 경로를 확인하세요"})
    if ref_map:
        info.append(f"등록 비율 기준 {ref_path or '인라인'}: {ref_map}")
    elif ref_path and not ref_problem:
        info.append(f"등록 기준 이미지·파일 확인: {ref_path}")
    missing: list[str] = []
    conflicts: list[dict] = []
    consistent: dict[str, list[tuple[str, float]]] = {}
    seen_conflict: set[tuple] = set()
    for i, sid, names in multi:
        sc = scenes[i]
        decl_scene = _cast_scale_map(sc.get("cast_scale") or sc.get("cast_ratios")
                                     or (sc.get("cast") if isinstance(sc.get("cast"), dict) else None))
        # 컷 characters[].scale 도 선언 배율로 인정
        char_scales: dict[str, float] = {}
        raws = sc.get("characters")
        if isinstance(raws, list):
            for it in raws:
                if isinstance(it, dict) and it.get("scale") not in (None, ""):
                    nm = str(it.get("id") or it.get("char") or "").strip()
                    if nm:
                        try:
                            char_scales[nm] = float(it["scale"])
                        except (TypeError, ValueError):
                            pass
        elif isinstance(raws, dict):
            for nm, it in raws.items():
                if isinstance(it, dict) and it.get("scale") not in (None, ""):
                    try:
                        char_scales[str(nm)] = float(it["scale"])
                    except (TypeError, ValueError):
                        pass
        decl = dict(job_scale)
        decl.update(char_scales)
        decl.update(decl_scene)
        has_std = bool(decl_scene) or bool(job_scale) or bool(ref_map) or (bool(ref_path) and not ref_problem)
        if not has_std:
            missing.append(sid)
            continue
        if not decl and ref_map:
            decl = dict(ref_map)
        if not decl:
            continue
        main = names[0] if (names and names[0] in decl) else next(iter(decl))
        base_v = decl.get(main) or 0.0
        if base_v <= 0:
            continue
        norm = {k: v / base_v for k, v in decl.items() if v > 0}
        for nm, val in norm.items():
            consistent.setdefault(nm, []).append((sid, round(val, 3)))
        if ref_map:
            rmain = main if main in ref_map else next(iter(ref_map))
            rb = ref_map.get(rmain) or 0.0
            if rb > 0:
                rnorm = {k: v / rb for k, v in ref_map.items() if v > 0}
                for nm, val in norm.items():
                    if nm not in rnorm:
                        key = (sid, "unknown", nm)
                        if tuple(key) not in seen_conflict:
                            seen_conflict.add(tuple(key))
                            conflicts.append({"id": sid, "name": nm, "kind": "unknown_character",
                                              "declared": round(val, 3), "reference": None})
                            item = {"type": "cast_ratio_unknown", "field": sid, "name": nm,
                                    "message": (f"[{sid}] '{nm}' 은(는) 등록된 기준 비율({ref_path or 'cast_ratio'})에 없습니다 "
                                                "— 기준 이미지·비율에 이 캐릭터의 키/등신 기준을 등록하세요")}
                            (errors if strict else warns).append(item)
                    elif abs(val - rnorm[nm]) > CAST_RATIO_TOL:
                        key = (sid, "conflict", nm)
                        if tuple(key) not in seen_conflict:
                            seen_conflict.add(tuple(key))
                            conflicts.append({"id": sid, "name": nm, "kind": "reference_conflict",
                                              "declared": round(val, 3), "reference": round(rnorm[nm], 3)})
                            item = {"type": "cast_ratio_conflict", "field": sid, "name": nm,
                                    "declared": round(val, 3), "reference": round(rnorm[nm], 3),
                                    "message": (f"[{sid}] '{nm}' 비율 {val:.3f} 이(가) 등록 기준 {rnorm[nm]:.3f} 과 "
                                                f"{val - rnorm[nm]:+.3f} 차이(±{CAST_RATIO_TOL:g} 초과) — 기준 이미지·"
                                                "비율과 어긋납니다. 같은 키/등신 기준으로 다시 잡으세요")}
                            (errors if strict else warns).append(item)
    # 컷 간 비율 일관성
    for nm, items in consistent.items():
        vals = [v for _, v in items]
        if len(items) >= 2 and (max(vals) - min(vals)) > CAST_RATIO_CONSISTENCY_TOL:
            lo = min(items, key=lambda x: x[1])
            hi = max(items, key=lambda x: x[1])
            conflicts.append({"id": f"{lo[0]}~{hi[0]}", "name": nm, "kind": "inconsistent",
                              "declared": [lo[1], hi[1]], "reference": None})
            item = {"type": "cast_ratio_inconsistent", "field": f"{lo[0]},{hi[0]}", "name": nm,
                    "message": (f"컷마다 '{nm}' 비율이 다릅니다 — {lo[0]} {lo[1]:.3f} ↔ {hi[0]} {hi[1]:.3f} "
                                f"(차 {hi[1] - lo[1]:.3f} > ±{CAST_RATIO_CONSISTENCY_TOL:g}) — "
                                "투샷·단체 컷의 주인공·조연 키/등신 비율을 하나로 맞추세요")}
            (errors if strict else warns).append(item)
    if missing:
        item = {"type": "cast_ratio_missing", "field": ", ".join(missing[:8]), "ids": missing[:200],
                "message": (f"다인(투샷 이상) 컷 {len(missing)}개에 캐릭터 키·등신 기준이 없습니다 — "
                            f"컷: {', '.join(missing[:24])}{'…' if len(missing) > 24 else ''} · "
                            "job 또는 장면에 cast_scale({\"이나락\": 1.0, \"강 팀장\": 0.96}) 또는 "
                            "cast_ratio_ref(기준 비율 JSON·기준 이미지 경로)를 넣어 주인공 대비 조연 비율을 고정하세요")}
        (errors if strict else warns).append(item)
    status = "FAIL" if errors else ("WARN" if warns else "PASS")
    if status == "PASS":
        info.append(f"다인 컷 {len(multi)}개 — 캐릭터 비율 기준 OK (기준 {'있음' if (ref_map or ref_path or job_scale) else '없음'})")
    return {"errors": errors, "warnings": warns, "info": info, "status": status,
            "multi_cuts": [{"id": sid, "names": names} for _, sid, names in multi],
            "missing": missing, "conflicts": conflicts,
            "counts": {"multi": len(multi), "missing": len(missing), "conflicts": len(conflicts)},
            "reference": {"path": ref_path, "ratios": ref_map or {}, "problem": ref_problem}, **base}


def enforce_v2(job: dict, images: bool = True, audio: bool = True,
               mp4: str | None = None, patch: bool = True, tail_noise: bool = True) -> dict:
    """v2.0.0 강제 규칙 5개 + 분량 + 2026-12-14 지침서 강제 규칙을 한 번에 검사한다.

    2026-12-18 — `patch` 추가: 입 패치(parts) 카메라 정합 검사(check_patch_camera).
    2026-12-24 v2.5.0 — `tail_noise` 추가: 오디오 끝부분 치직/클리핑·하드컷 게이트
      (precheck/postcheck 는 이 결과를 따로 합치므로 tail_noise=False 로 중복을 막는다).
    """
    res = {
        "sub_style": check_sub_style(job),
        "name_fixed": check_name_fixed(job),
        "audio_trim": check_audio_trim(job, mp4=mp4) if audio else
                      {"errors": [], "warnings": [], "info": [], "status": "SKIP"},
        "duration": check_duration(job),
        "color_skin": check_color_skin(job, images=images),
        "cache_freshness": check_cache_freshness(job),
        # 2026-12-14 — 노션 02 지침서 강제 적용
        "layout_diversity": check_layout_diversity(job),
        "number_highlight": check_number_highlight(job),
        "engine_assets": check_engine_assets(job),
        "guide_v5": check_guide_v5(job),
        # 2026-12-18 — 입 패치 카메라 정합(패치 짤림·크기 불일치·겹침)
        "patch_camera": check_patch_camera(job) if patch else
                        {"errors": [], "warnings": [], "info": [], "status": "SKIP"},
        # 2026-12-23 v2.3.0 — 같은 장소 배경 원본 1장 재사용 · 배역 나이↔TTS 목소리
        "background_reuse": check_background_reuse(job),
        "voice_age": check_voice_age_match(job),
        # 2026-12-23 v2.4.0 — 다장면 롱폼 잡 메타(location·age·gender) 커버리지 권장 안내(INFO · 비차단)
        "meta_coverage": check_meta_coverage(job),
        # 2026-12-24 v2.5.0 — 오디오 끝부분 치직/클리핑·하드컷 게이트
        "tail_noise": check_audio_tail_noise(job) if tail_noise else
                      {"errors": [], "warnings": [], "info": [], "status": "SKIP",
                       "rows": [], "detected": [], "hard_cuts": [], "counts": {}},
    }
    errors = [e for r in res.values() for e in r["errors"]]
    warns = [w for r in res.values() for w in r["warnings"]]
    info = [i for r in res.values() for i in r["info"]]
    return {"errors": errors, "warnings": warns, "info": info,
            "checks": {k: v["status"] for k, v in res.items()},
            "meta_coverage": res["meta_coverage"]}


def selftest_silent_and_patch(check) -> None:
    """2026-12-18 회귀 — 무음 컷 예외(empty·오디오 트림) + 입 패치 카메라 정합."""
    import wave
    import struct
    import math
    from PIL import Image, ImageDraw      # noqa: F401  (③·④에서 쓴다)

    tmpd = Path(tempfile.mkdtemp(prefix="qc_sp_"))

    def mk_wav(path: Path, tone_s: float, silence_s: float) -> None:
        rate = 24000
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(rate)
            frames = b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 240 * i / rate)))
                              for i in range(int(tone_s * rate)))
            frames += b"\x00\x00" * int(silence_s * rate)
            wf.writeframes(frames)

    def base_job(n: int = 10) -> dict:
        return normalize_job({
            "title": f"{RULE_PROTAGONIST}의 고백", "resolution": "720p", "fps": 20,
            "sub_style": "underline", "highlight_numbers": True,
            "speaker_color": RULE_SPEAKER_COLOR, "end_tail_s": 2.0,
            "scenes": [{"id": f"S{i + 1:02d}", "text": f"{i + 1}번째 장면의 대사입니다.",
                        "seconds": 3.0} for i in range(n)],
        })

    # ① 무음 컷 — 대사·자막·tts 가 모두 비어도 empty 오류가 아니다
    j = base_job()
    j["scenes"][2].pop("text", None)
    j["scenes"][2]["seconds"] = 2.5
    r = precheck(j, images=False, audio=False)
    empty_s03 = [e for e in r["errors"] if e["type"] == "empty" and e["field"] == "S03"]
    check(not empty_s03, "무음 컷(대사 없음·seconds 2.5) → empty 오류 아님",
          f"오류 {len(r['errors'])}")
    j2 = base_job()
    j2["scenes"][2].pop("text", None)
    j2["scenes"][2].pop("seconds", None)
    r2 = precheck(j2, images=False, audio=False)
    check(any(e["type"] == "empty" and e["field"] == "S03" for e in r2["errors"]),
          "둘 다 빈 장면(길이도 없음) → empty 오류 유지")

    # ② 무음 컷 wav 는 끝무음 과다·컷 길이 패딩으로 막지 않는다(일반 컷은 그대로 막음)
    if shutil.which("ffmpeg"):
        sil = tmpd / "silent25.wav"
        with wave.open(str(sil), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(b"\x00\x00" * int(2.5 * 24000))
        pad = tmpd / "pad12.wav"
        mk_wav(pad, 1.0, 1.2)
        j3 = base_job(3)
        j3["scenes"][0].update({"text": "말이 있는 첫 장면입니다.", "seconds": 2.2})
        j3["scenes"][1].pop("text", None)
        j3["scenes"][1].update({"seconds": 2.5, "silent": True})
        j3["audio"] = [str(pad), str(sil), ""]
        r3 = check_audio_trim(j3)
        bad = {e["field"] for e in r3["errors"] if e["type"] in ("audio_padded_tail", "audio_padded_cut")}
        check("S01" in bad and "S02" not in bad,
              "일반 컷 패딩 FAIL 유지 · 무음 컷은 제외", f"FAIL 필드={sorted(bad)}")

    # ③ 입 패치 카메라 정합 — 이음매·크기·겹침·추종
    try:
        from PIL import Image, ImageDraw, ImageFilter
        bg = Image.new("RGB", (1280, 720), (30, 40, 60))
        d = ImageDraw.Draw(bg)
        d.ellipse((520, 120, 760, 420), fill=(255, 255, 255))
        for yy in range(0, 720, 24):                       # 경계 검사용 결이 있는 배경
            d.line((0, yy, 1280, yy), fill=(60 + yy % 90, 50, 90))
        import random
        random.seed(7)                                     # 12px 이동도 잡을 불규칙 잡음
        for _ in range(6000):
            d.point((random.randrange(1280), random.randrange(720)),
                    fill=(random.randrange(256), random.randrange(256), random.randrange(256)))
        bg.save(tmpd / "bg.png")
        patch = Image.new("RGBA", (200, 156), (0, 0, 0, 0))
        ImageDraw.Draw(patch).ellipse((40, 40, 160, 116), fill=(120, 40, 40, 255))
        patch.save(tmpd / "patch.png")
        # 페더 알파 패치 — 배경의 같은 박스를 그대로 오려 만든 정상 패치
        box = (384, 252, 584, 408)
        crop = Image.open(tmpd / "bg.png").crop(box).convert("RGBA")
        mask = Image.new("L", crop.size, 0)
        ImageDraw.Draw(mask).ellipse((30, 26, 170, 130), fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(14))
        crop.putalpha(mask)
        crop.save(tmpd / "patch_soft.png")

        def scene(xr: float, cam: dict, wr: float = 200 / 1280.0, sid: str = "S01",
                  src: str = "patch.png", follow: bool = True) -> dict:
            return {"id": sid, "text": "입이 움직이는 장면입니다.", "seconds": 3.0,
                    "image": str(tmpd / "bg.png"),
                    "parts": [{"id": "mouth", "x_ratio": xr, "y_ratio": 0.35, "w_ratio": wr,
                               "variants": [{"src": str(tmpd / src), "from": 0.0}]}],
                    "parts_follow_camera": follow, "camera": cam}

        def run(scs: list[dict]) -> dict:
            jj = normalize_job({"title": "패치 검사", "resolution": "720p", "fps": 20,
                                "sub_style": "underline", "highlight_numbers": True,
                                "speaker_color": RULE_SPEAKER_COLOR,
                                "scenes": scs})
            return check_patch_camera(jj)

        r_ok = run([scene(0.30, {"mode": "hold", "zoom": 1.0})])
        check(not r_ok["errors"], "패치 카메라 — 화면 안(hold) → 통과", f"{r_ok['status']}")
        r_seam_ok = run([scene(0.30, {"mode": "hold", "zoom": 1.0}, src="patch_soft.png")])
        check(not [e for e in r_seam_ok["errors"] if e["type"] == "patch_seam"],
              "이음매 — 배경에서 오린 정상 패치 → 통과", f"{r_seam_ok['status']}")
        r_seam = run([scene(0.30 + 12 / 1280.0, {"mode": "hold", "zoom": 1.0}, src="patch_soft.png")])
        check(any(e["type"] == "patch_seam" for e in r_seam["errors"]),
              "이음매 — 박스 12px 어긋나면 오류")
        r_follow = run([scene(0.30, {"mode": "punch", "zoom": 1.34, "focus_x": 0.48, "focus_y": 0.33},
                              follow=False)])
        check(any(e["type"] == "patch_follow" for e in r_follow["errors"]),
              "추종 — 줌 컷에 따라가지 않으면 오류")
        r_clip = run([scene(0.80, {"mode": "punch", "zoom": 1.34, "focus_x": 0.48, "focus_y": 0.33})])
        check(not [e for e in r_clip["errors"] if e["type"] == "patch_clip"],
              "화면 밖 짤림은 오류 아님(경고만)", f"{r_clip['status']}")
        r_size = run([scene(0.30, {"mode": "hold", "zoom": 1.0}, wr=0.10)])
        check(any(e["type"] == "patch_size" for e in r_size["errors"]),
              "패치 크기 — PNG 200px vs 선언 128px → 오류")
        sc1 = scene(0.30, {"mode": "hold", "zoom": 1.0}, sid="S01")
        sc1["parts"].append({"id": "mouth2", "x_ratio": 0.32, "y_ratio": 0.36, "w_ratio": 200 / 1280.0,
                              "variants": [{"src": str(tmpd / "patch.png"), "from": 0.0}]})
        r_ov = run([sc1])
        check(any(e["type"] == "patch_overlap" for e in r_ov["errors"]),
              "패치 겹침 — 같은 자리 두 패치 → 오류")
    except Exception as e:  # noqa: BLE001
        check(False, "패치 카메라 테스트 실행", f"{type(e).__name__}: {e}")

    # ④ 엔진 변환 — 팬 카메라에서 파츠가 배경을 따라 움직이는가(2026-12-18 수정)
    try:
        import wattasi_fx as _wf
        part = {"variants": [{"img": Image.new("RGBA", (100, 80), (0, 0, 0, 255)),
                              "x": 500, "y": 300, "from": 0.0, "to": None}],
                "start": 0.0, "end": None, "fade": 0.0, "blend": 0.0,
                "opacity": 1.0, "pop": 0.0, "pop_dur": 0.22, "tag": "mouth"}
        cam = {"mode": "left", "zoom": 1.16}
        pos = []
        for frac in (0.1, 0.9):
            v = _wf.camera_view(3.0 * frac, 3.0, "left", cam, 1280, 720, 1280, 720)
            fr = _wf.part_frames_at_cam(part, 3.0 * frac, v["kw"], v["kh"], v["cx"], v["cy"],
                                        sx=1.0, sy=1.0, W=1280, H=720)
            pos.append(fr[0][1] if fr else None)
        moved = (pos[0] is not None and pos[1] is not None and abs(pos[0] - pos[1]) > 50)
        check(moved, "팬(left) 카메라 — 입 패치가 배경과 같이 움직임", f"x {pos}")
        v0 = _wf.camera_view(0.3, 3.0, "hold", {"mode": "hold", "zoom": 1.0}, 1280, 720, 1280, 720)
        check(abs(v0["kw"] - 1.0) < 1e-6 and abs(v0["cx"]) < 1e-6,
              "hold 카메라 — 기존과 같은 창(1배·이동 없음)", f"kw={v0['kw']:.3f}")
        v_a = _wf.camera_view(0.0, 3.0, "push", {"mode": "push", "zoom_from": 1.0, "zoom_to": 1.5},
                              1280, 720, 1280, 720)
        v_b = _wf.camera_view(3.0, 3.0, "push", {"mode": "push", "zoom_from": 1.0, "zoom_to": 1.5},
                              1280, 720, 1280, 720)
        check(abs(v_b["z"] - 1.5) < 1e-6 and abs(v_a["z"] - 1.0) < 1e-6,
              "zoom_from/zoom_to 별칭 인정", f"z {v_a['z']:.2f}→{v_b['z']:.2f}")
    except Exception as e:  # noqa: BLE001
        check(False, "엔진 팬 추종 테스트 실행", f"{type(e).__name__}: {e}")


def selftest_v23(check) -> None:
    """2026-12-23 2차 패치 회귀 — 같은 장소 배경 재사용 · 배역 나이↔TTS 목소리."""
    from PIL import Image
    tmpd = Path(tempfile.mkdtemp(prefix="qc_v23_"))
    a = tmpd / "pc_bang_wide.png"
    b = tmpd / "pc_bang_night.png"
    Image.new("RGB", (320, 180), (120, 30, 30)).save(a)
    Image.new("RGB", (320, 180), (30, 120, 40)).save(b)

    def bg_job(imgs, strict: bool = False, loc: str = "pc_bang") -> dict:
        return normalize_job({
            "title": "배경 재사용 시험", "resolution": "720p", "fps": 20,
            "sub_style": "underline", "highlight_numbers": True,
            "speaker_color": RULE_SPEAKER_COLOR, "strict_bg_reuse": strict,
            "scenes": [{"id": f"S{i + 1:02d}", "text": f"{i + 1}번째 장면 대사입니다.",
                        "seconds": 3.0, "location": loc, "image": str(im),
                        "kenburns": ["in", "right"][i % 2]} for i, im in enumerate(imgs)]})

    r = check_background_reuse(bg_job([str(a), str(b)]))
    bgw = [w for w in r["warnings"] if w["type"] == "bg_reuse"]
    check(bool(bgw) and not r["errors"] and bgw[0]["location"] == "pc_bang"
          and len(bgw[0]["files"]) == 2 and set(bgw[0]["files"]) == {a.name, b.name},
          "같은 location 'pc_bang' 에 다른 이미지 md5 2개 → WARN 적발(장소·파일 목록 명시)",
          f"files={bgw[0]['files'] if bgw else None}")
    r2 = check_background_reuse(bg_job([str(a), str(a)]))
    check(not r2["warnings"] and not r2["errors"],
          "같은 location 'pc_bang' 동일 파일 재사용(켄범즈만 다름) → PASS", f"status={r2['status']}")
    r3 = check_background_reuse(bg_job([str(a), str(b)], strict=True))
    check(any(e["type"] == "bg_reuse" for e in r3["errors"]),
          "strict_bg_reuse=true → 불일치 FAIL 승격")
    pg = precheck(bg_job([str(a), str(b)]), images=False, audio=False)
    check(any(w["type"] == "bg_reuse" for w in pg["warnings"]),
          "precheck 경고 목록에 bg_reuse 포함(qc_report·요약에 장소·파일 목록)")

    def voice_job(spec: dict, preset: str | None = None, job_voice: str = "") -> dict:
        jj = {"title": "배역 나이 시험", "resolution": "720p", "fps": 20,
              "sub_style": "underline", "highlight_numbers": True,
              "speaker_color": RULE_SPEAKER_COLOR, "characters": {"boss": spec},
              "scenes": [{"id": f"S{i + 1:02d}", "text": f"{i + 1}번째 장면 대사입니다.",
                          "seconds": 3.0, "speaker": "박 사장", "char": "boss"} for i in range(3)]}
        if preset:
            jj["tts_preset"] = preset
        if job_voice:
            jj["voice"] = job_voice
        return normalize_job(jj)

    rv = check_voice_age_match(voice_job({"age": 52, "gender": "male", "voice": "Leda"}))
    check(any(e["type"] == "voice_gender_mismatch" for e in rv["errors"]) and rv["status"] == "FAIL",
          "52세 남성 배역 + Leda(여성) → FAIL(성별 역전)", f"status={rv['status']}")
    rv = check_voice_age_match(voice_job({"age": 52, "gender": "male", "voice": "Aoede"}))
    check(any(e["type"] == "voice_gender_mismatch" for e in rv["errors"]),
          "52세 남성 배역 + Aoede(여성) → FAIL")
    for vv in ("Orus", "Charon", "Rasalgethi"):
        rv = check_voice_age_match(voice_job({"age": 52, "gender": "male", "voice": vv}))
        check(not rv["errors"] and not rv["warnings"] and rv["status"] == "PASS",
              f"52세 남성 배역 + {vv}(중후한 남성) → PASS", f"status={rv['status']}")
    rv = check_voice_age_match(voice_job({"age": 52, "gender": "male", "voice": "Puck"}))
    check(any(e["type"] == "voice_age_mismatch" for e in rv["errors"]),
          "52세 남성 배역 + Puck(젊은 남성) → FAIL(나이 불일치)")
    rv = check_voice_age_match(voice_job({"age": 28, "gender": "male"}, preset="blend_baeksutal"))
    check(not rv["errors"] and not rv["warnings"] and rv["status"] == "PASS",
          "tts_preset=blend_baeksutal 기본 목소리 → 오탐 없음(주인공 전용 예외)", f"status={rv['status']}")
    for _bp in ("blend_baeksutal_38", "blend38"):
        rv = check_voice_age_match(voice_job({"age": 52, "gender": "male"}, preset=_bp))
        check(not rv["errors"] and not rv["warnings"] and rv["status"] == "PASS",
              f"tts_preset={_bp} 52세 남성 기본 Puck → 오탐 없음(blend_baeksutal_38 예외)",
              f"status={rv['status']}")
    pv = precheck(voice_job({"age": 52, "gender": "male", "voice": "Leda"}), images=False, audio=False)
    check(any(e["type"] == "voice_gender_mismatch" for e in pv["errors"]),
          "precheck 오류에 voice_gender_mismatch 포함(렌더 차단)")


def selftest_v24(check) -> None:
    """2026-12-23 3차 마감 회귀 — 다장면 메타(location·age·gender) 커버리지 INFO(비차단)."""
    def job_with(n: int = 6, loc: bool = False, meta: bool = False) -> dict:
        jj = {"title": f"{RULE_PROTAGONIST}의 고백", "resolution": "720p", "fps": 24,
              "sub_style": "underline", "highlight_numbers": True,
              "speaker_color": RULE_SPEAKER_COLOR, "end_tail_s": 2.0,
              "scenes": [{"id": f"S{i + 1:02d}", "text": f"{i + 1}번째 장면의 대사입니다.",
                          "seconds": 3.0} for i in range(n)]}
        if loc:
            for i, sc in enumerate(jj["scenes"]):
                sc["location"] = "pc_bang" if i % 2 else "office"
        if meta:
            jj["characters"] = {"hero": {"age": 44, "gender": "male", "voice": "Algenib"}}
        return normalize_job(jj)

    r0 = check_meta_coverage(job_with())
    fld = {it["field"] for it in r0["items"]}
    check(fld == {"location", "age/gender"} and r0["status"] == "INFO",
          "다장면(6컷) location·age/gender 비어 있음 → INFO 2건(차단 아님)", f"fields={sorted(fld)}")
    check(not r0["errors"] and not r0["warnings"],
          "메타 커버리지 INFO 는 errors/warnings 가 아니다(판정 영향 없음)")
    r1 = check_meta_coverage(job_with(loc=True, meta=True))
    check(r1["items"] == [] and r1["status"] == "PASS",
          "location·age/gender 모두 채우면 INFO 없음 PASS", f"items={r1['items']}")
    r2 = check_meta_coverage(job_with(n=3))
    check(r2["status"] == "SKIP" and not r2["items"], "3컷(<4컷) 잡은 권장 안내 생략 SKIP")
    pg = precheck(job_with(), images=False, audio=False)
    check(isinstance(pg.get("meta_coverage"), dict) and len((pg["meta_coverage"] or {}).get("items") or []) == 2,
          "precheck 결과에 meta_coverage 구조 포함(qc_report.json 근거)")
    check(any("권장(INFO)" in str(x) for x in (pg.get("info") or [])),
          "precheck info 에 '권장(INFO)' 안내 문구 포함")
    check("meta_coverage" in (pg.get("rules_v2") or {}),
          "rules_v2 에 meta_coverage 상태 기록", str((pg.get("rules_v2") or {}).get("meta_coverage")))


def selftest_v25(check) -> None:
    """2026-12-24 v2.5.0 회귀 — 오디오 끝부분 치직/클리핑·하드컷 자동 FAIL 게이트."""
    import math
    import random
    import struct
    import wave

    tmpd = Path(tempfile.mkdtemp(prefix="qc_v25_"))
    rate = 24000

    def wr(path: Path, samples) -> None:
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(rate)
            wf.writeframes(b"".join(
                struct.pack("<h", max(-32768, min(32767, int(round(v * 32767)))))
                for v in samples))

    def tone(dur: float, amp: float = 0.2, f: float = 220.0):
        return [amp * math.sin(2 * math.pi * f * i / rate) for i in range(int(dur * rate))]

    rnd = random.Random(20261224)
    # EP16 실사고 모양: 말끝 뒤 무음 40ms 다음에 50ms 풀스케일 화이트노이즈 버스트
    noise_wav = tmpd / "S02_noise.wav"
    wr(noise_wav, tone(0.25) + [0.0] * int(0.04 * rate)
       + [rnd.uniform(-0.95, 0.95) for _ in range(int(0.05 * rate))])
    clean_wav = tmpd / "S01_clean.wav"
    wr(clean_wav, tone(0.30, amp=0.25) + [0.0] * int(0.15 * rate))
    cut_wav = tmpd / "S03_cut.wav"                       # 0.301s → 끝 샘플이 0 이 아니다
    wr(cut_wav, tone(0.301, amp=0.30))

    m = tail_noise_metrics(noise_wav)
    check(bool(m and m["status"] == "FAIL" and m["last15ms_pk"] >= 0.85 and m["rms50"] >= 0.25
               and m["max_jump"] >= 0.80),
          "풀스케일 노이즈 꼬리 → FAIL (last15ms_pk·rms50·max_jump)",
          f"l10={m['last10ms_pk']} rms50={m['rms50']} jump={m['max_jump']}" if m else "None")
    mc = tail_noise_metrics(clean_wav)
    check(bool(mc and mc["status"] == "PASS"), "고요하게 끝나는 정상 컷 → PASS",
          f"l10={mc['last10ms_pk']} rms50={mc['rms50']} jump={mc['max_jump']}" if mc else "None")
    mh = tail_noise_metrics(cut_wav)
    check(bool(mh and mh["status"] == "WARN"
               and (mh["end_abs"] >= 0.08 or mh["mean_abs_2ms"] >= 0.08)),
          "페이드 없는 하드컷 → WARN(치직 아님)",
          f"end={mh['end_abs']} ma2={mh['mean_abs_2ms']}" if mh else "None")

    # 18ms 코사인 페이드는 일반 하드컷만 살린다 — 치직은 페이드 후에도 FAIL 이어야 한다
    f_cut = tail_noise_fade_wav(cut_wav, tmpd / "cut_faded.wav")
    check(bool(f_cut and f_cut["before"] and f_cut["before"]["status"] == "WARN"
               and f_cut["after"] and f_cut["after"]["status"] == "PASS"
               and f_cut["after"]["end_abs"] == 0.0),
          "하드컷 + 18ms 코사인 페이드 사본 → PASS (끝 샘플 0)",
          f"after end={f_cut['after']['end_abs']} status={f_cut['after']['status']}" if f_cut else "None")
    f_noise = tail_noise_fade_wav(noise_wav, tmpd / "noise_faded.wav")
    check(bool(f_noise and f_noise["after"] and f_noise["after"]["status"] == "FAIL"),
          "치직 노이즈는 18ms 페이드로 숨겨지지 않음 → 페이드 후에도 FAIL",
          f"after status={f_noise['after']['status']}" if f_noise else "None")

    def tail_job(audios: list[str], strict: bool = False) -> dict:
        return normalize_job({
            "title": f"{RULE_PROTAGONIST}의 고백", "resolution": "720p", "fps": 24,
            "sub_style": "underline", "highlight_numbers": True,
            "speaker_color": RULE_SPEAKER_COLOR, "end_tail_s": 2.0,
            "strict_tail_cut": strict, "audio": audios,
            "scenes": [{"id": f"S{i + 1:02d}", "text": f"{i + 1}번째 장면의 대사입니다.",
                        "seconds": 3.0} for i in range(3)]})

    jbad = tail_job([str(clean_wav), str(noise_wav), ""])
    rbad = check_audio_tail_noise(jbad)
    det = [d["field"] for d in rbad["detected"]]
    check(rbad["status"] == "FAIL" and det == ["S02"] and len(rbad["rows"]) == 3,
          "job 오디오 S02 치직 → FAIL · detected=[S02] · 전 컷 rows 3개",
          f"status={rbad['status']} detected={det} rows={len(rbad['rows'])}")
    dd = rbad["detected"][0] if rbad["detected"] else {}
    check(all(k in dd for k in ("last10ms_pk", "rms50", "max_jump"))
          and dd.get("last10ms_pk", 0) >= 0.85,
          "detected 항목에 last10ms_pk·rms50·max_jump 수치 포함",
          f"{ {k: dd.get(k) for k in ('last10ms_pk', 'rms50', 'max_jump')} }")
    pg = precheck(jbad, images=False, audio=False)
    pte = [e for e in pg["errors"] if e["type"] == "audio_tail_noise"]
    check(pg["verdict"] == "FAIL" and any(e["field"] == "S02" for e in pte)
          and (pg.get("tail_noise") or {}).get("detected", [{}])[0].get("field") == "S02",
          "precheck(audio=False 여도) → verdict FAIL · S02 audio_tail_noise · tail_noise 요약 포함",
          f"verdict={pg['verdict']} errors={[e['field'] + ':' + e['type'] for e in pte]}")
    check((pg.get("counts") or {}).get("tail_noise") == 1
          and "S02" in ((pg.get("counts") or {}).get("tail_noise_scenes") or []),
          "precheck counts 에 tail_noise=1 · tail_noise_scenes=[S02]")

    jhard = tail_job([str(clean_wav), str(cut_wav), ""])
    rh = check_audio_tail_noise(jhard)
    check(not rh["errors"] and any(w["type"] == "audio_tail_cut" for w in rh["warnings"]),
          "하드컷만 있으면 FAIL 아님 · WARN(audio_tail_cut)", f"status={rh['status']}")
    rh2 = check_audio_tail_noise(jhard, strict=True)
    check(any(e["type"] == "audio_tail_cut" for e in rh2["errors"]) and rh2["status"] == "FAIL",
          "strict=True → 하드컷도 FAIL 승격")
    jgood = tail_job([str(clean_wav), str(clean_wav), ""])
    pgood = precheck(jgood, images=False, audio=False)
    check(pgood["verdict"] != "FAIL" and not any(e["type"] == "audio_tail_noise"
                                                  for e in pgood["errors"]),
          "정상 클린 컷만 있는 job → precheck FAIL 아님", f"verdict={pgood['verdict']}")



def selftest_v2(check) -> None:
    """v2.0.0 규칙 회귀 테스트 — 정상 1개 PASS, 규칙별 결함 FAIL."""
    def norm(**kw) -> dict:
        base = {"title": f"{RULE_PROTAGONIST}의 고백", "resolution": "720p", "fps": 20,
                "sub_style": "underline", "highlight_numbers": True,
                "speaker_color": RULE_SPEAKER_COLOR, "end_tail_s": 2.0,
                "scenes": [{"id": "S01", "text": f"{RULE_PROTAGONIST}은 29살이었습니다."},
                           {"id": "S02", "text": "통장에 남은 건 1,420원이었습니다."}]}
        base.update(kw)
        return normalize_job(base)

    good = norm()
    rep = enforce_v2(good, images=False, audio=False)
    check(not rep["errors"] and rep["checks"]["sub_style"] == "PASS",
          "v2 정상 job 통과", f"checks={rep['checks']}")

    r1 = enforce_v2(norm(sub_style="box"), images=False, audio=False)
    check(any(e["type"] == "sub_style_wrong" for e in r1["errors"]), "규칙1 sub_style=box → FAIL")
    j_nos = norm()
    j_nos.pop("sub_style", None)
    r1b = enforce_v2(j_nos, images=False, audio=False)
    check(any(e["type"] == "sub_style_missing" for e in r1b["errors"]), "규칙1 sub_style 없음 → FAIL")

    j2 = norm()
    j2["scenes"][1]["tts_text"] = "김민우 씨의 통장 잔고"
    r2 = enforce_v2(j2, images=False, audio=False)
    check(any(e["type"] == "old_name" for e in r2["errors"]), "규칙2 '김민우' → FAIL")
    j2b = norm()
    j2b["scenes"][1]["speaker"] = "민우"
    r2b = enforce_v2(j2b, images=False, audio=False)
    check(any(e["type"] == "old_name" for e in r2b["errors"]), "규칙2 화자 '민우' → FAIL")

    r4 = enforce_v2(norm(title="grayscale 톤의 영상"), images=False, audio=False)
    check(any(e["type"] == "gray_keyword" for e in r4["errors"]), "규칙4 흑백 문구 → FAIL")

    # 분량 — 3~7분 권장, 10분 초과 FAIL (2026-12-13)
    def with_dur(total_s: float) -> dict:
        j = norm()
        j["scenes"] = [{"id": f"S{i:02d}", "text": "장면입니다.", "seconds": total_s / 10.0}
                       for i in range(1, 11)]
        return j

    r_d1 = enforce_v2(with_dur(610), images=False, audio=False)
    check(any(e["type"] == "duration_too_long" for e in r_d1["errors"]), "분량 610초 → FAIL")
    r_d2 = enforce_v2(with_dur(500), images=False, audio=False)
    check(any(w["type"] == "duration" for w in r_d2["warnings"]) and not r_d2["errors"],
          "분량 500초 → WARN")
    r_d3 = enforce_v2(with_dur(240), images=False, audio=False)
    check(r_d3["checks"].get("duration") == "PASS", f"분량 240초 → PASS ({r_d3['checks']})")

    # 이미지: 회색 이미지 → 흑백 컷, 살색 얼굴 → 순백 위반, 컬러 배경+흰 얼굴 → 통과
    try:
        from PIL import Image, ImageDraw
        tmpd = Path(tempfile.mkdtemp(prefix="qc_v2_"))
        g = Image.new("RGB", (320, 180), (128, 128, 128))
        g.save(tmpd / "gray.jpg", quality=88)
        sk = Image.new("RGB", (320, 180), (40, 90, 160))
        d = ImageDraw.Draw(sk)
        d.ellipse((120, 40, 200, 120), fill=(224, 172, 138))
        sk.save(tmpd / "skin.jpg", quality=88)
        wt = Image.new("RGB", (320, 180), (40, 90, 160))
        d = ImageDraw.Draw(wt)
        d.ellipse((120, 40, 200, 120), fill=(255, 255, 255))
        wt.save(tmpd / "white.jpg", quality=88)
        j4 = norm()
        j4["scenes"].append({"id": "S03", "text": "세 번째 장면입니다."})

        def with_img(path: str) -> dict:
            j = json.loads(json.dumps(j4, ensure_ascii=False))
            for sc in j["scenes"]:
                sc["image"] = path
            return j

        r4b = enforce_v2(with_img(str(tmpd / "gray.jpg")), images=True, audio=False)
        check(any(e["type"] == "gray_cut" for e in r4b["errors"]), "규칙4 회색 이미지 → 흑백 컷 FAIL")
        r4c = enforce_v2(with_img(str(tmpd / "skin.jpg")), images=True, audio=False)
        check(any(e["type"] == "skin_colored" for e in r4c["errors"]), "규칙4 살색 피부만 있는 편 → FAIL")
        r4d = enforce_v2(with_img(str(tmpd / "white.jpg")), images=True, audio=False)
        check(not [e for e in r4d["errors"] if e["type"] in ("gray_cut", "skin_colored")],
              "규칙4 컬러 배경+순백 얼굴 → 통과")
    except Exception as e:  # noqa: BLE001
        check(False, "규칙4 이미지 테스트 실행", f"{type(e).__name__}: {e}")

    # 오디오: 0.18초 트림본 → 통과, 1.2초 무음 패딩본 → FAIL
    if shutil.which("ffmpeg"):
        try:
            import wave, struct, math
            tmpd = Path(tempfile.mkdtemp(prefix="qc_v2_aud_"))
            rate = 24000

            def make_wav(path: Path, tone_s: float, silence_s: float) -> None:
                with wave.open(str(path), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(rate)
                    frames = b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 240 * i / rate)))
                                      for i in range(int(tone_s * rate)))
                    frames += b"\x00\x00" * int(silence_s * rate)
                    wf.writeframes(frames)

            make_wav(tmpd / "trim.wav", 1.0, RULE_AUDIO_TAIL_TARGET)
            make_wav(tmpd / "pad.wav", 1.0, 1.2)
            jt = norm(audio=[str(tmpd / "trim.wav"), str(tmpd / "pad.wav")])
            rt = enforce_v2(jt, images=False, audio=True)
            bad_fields = {e["field"] for e in rt["errors"] if e["type"] == "audio_padded_tail"}
            check("S02" in bad_fields and "S01" not in bad_fields,
                  "규칙3 0.18초 트림 통과·1.2초 패딩 FAIL", f"FAIL 필드={sorted(bad_fields)}")
        except Exception as e:  # noqa: BLE001
            check(False, "규칙3 오디오 테스트 실행", f"{type(e).__name__}: {e}")
    else:
        print("  · ffmpeg 없음 — 규칙3 오디오 테스트 생략")

    # 캐시: 이미지가 클립보다 최신이면 FAIL
    try:
        tmpd = Path(tempfile.mkdtemp(prefix="qc_v2_cache_"))
        croot = tmpd / "cache"
        sdir = croot / "scene" / "deadbeef"
        sdir.mkdir(parents=True)
        (sdir / "scene.mp4").write_bytes(b"\x00" * 2000)
        (sdir / "meta.json").write_text(json.dumps({"text": "통장에 남은 건 1,420원이었습니다."}),
                                        encoding="utf-8")
        img = tmpd / "S02.jpg"
        img.write_bytes(b"\xff\xd8\xff\xd9")
        old = time.time() - 600
        for f in (sdir / "scene.mp4", sdir / "meta.json"):
            os.utime(f, (old, old))
        jc = norm(cache_dir=str(croot))
        jc["scenes"][1]["image"] = str(img)
        rc = enforce_v2(jc, images=False, audio=False)
        check(any(e["type"] == "cache_stale" for e in rc["errors"]),
              "규칙5 이미지>캐시 클립 → FAIL", f"{rc['checks']['cache_freshness']}")
        os.utime(img, (old - 600, old - 600))
        rc2 = enforce_v2(jc, images=False, audio=False)
        check(not [e for e in rc2["errors"] if e["type"] == "cache_stale"],
              "규칙5 이미지가 더 오래됨 → 통과")
    except Exception as e:  # noqa: BLE001
        check(False, "규칙5 캐시 테스트 실행", f"{type(e).__name__}: {e}")


def precheck(job: dict, strict: bool = False, images: bool = True,
             audio: bool = True, mp4: str | None = None,
             allow_hangul_numbers: bool = False) -> dict:
    errors, warns, info = [], [], []
    scenes = job.get("scenes") or []
    res = str(job.get("resolution") or "1080p")
    W, H = (1920, 1080) if res.startswith("1080") else (1280, 720)
    try:
        fps = int(job.get("fps") or 30)
    except (TypeError, ValueError):
        fps = 30
    sub_scale = float(job.get("sub_scale") or 1.0)
    font_name = str(job.get("font") or "Pretendard-Bold.otf")
    subtitle_on = job.get("subtitle", True) is not False
    auto_num = job.get("auto_tts_numbers") is not False
    job_voice = str(job.get("voice") or "").strip()
    allow_hangul = bool(allow_hangul_numbers or job.get("allow_hangul_numbers") is True)

    rows = []                   # 장면별 검수 결과
    seen_text = {}
    digit_scenes, num_scenes, long_scenes = [], [], []
    hangul_scenes: list[int] = []
    hangul_hits = 0
    two_line_scenes: list[int] = []
    fix_needed = 0

    for i, sc in enumerate(scenes):
        sid = str(sc.get("id") or f"scene {i + 1}")
        text = subtitle_of(sc)
        narr, narr_src = narration_of(sc, job)
        row = {"index": i + 1, "id": sid, "chars": len(text), "narr_chars": len(narr),
               "narr_source": narr_src, "errors": 0, "warnings": 0}

        # 빈 장면 · 중복 대본
        if not text.strip() and not narr.strip():
            if scene_is_silent(sc):
                # 연출용 무음 컷 — 대사·자막이 없는 것이 의도다(엔진도 오토트림에서 제외).
                row["silent"] = True
                info.append(f"{i + 1}번 장면({sid}) — 무음 컷으로 인정(대사·자막 없음 · "
                            f"길이 {sc.get('seconds') or '자동'}초)")
            else:
                errors.append({"type": "empty", "field": sid,
                               "message": f"{i + 1}번 장면 대본이 비어 있음(무음·자막 없음)"})
                row["errors"] += 1
        elif text.strip():
            if text in seen_text:
                warns.append({"type": "duplicate", "field": sid,
                              "message": f"{i + 1}번 장면 대본이 {seen_text[text]}번과 같음"})
                row["warnings"] += 1
            else:
                seen_text[text] = i + 1

        # 서버가 잘라 내는 길이(900자) — 넘으면 음성이 잘린다
        if len(text) > 900:
            errors.append({"type": "too_long", "field": sid,
                           "message": f"{i + 1}번 장면 대본 {len(text)}자 — 렌더 서버가 900자에서 자름"})
            row["errors"] += 1
        elif len(text) > 420:
            warns.append({"type": "too_long", "field": sid,
                          "message": f"{i + 1}번 장면 대본 {len(text)}자 — 한 장면이 너무 김(자막·호흡 확인)"})
            row["warnings"] += 1

        # ── 숫자: 음성에 아라비아 숫자가 남아 있는가
        left = digits_left(narr)
        if left:
            if narr_src in NARRATION_KEYS or narr_src == "text":
                sev_reason = ("tts_text(음성 원문)에 아라비아 숫자가 그대로 — TTS가 숫자로 읽거나 어색하게 읽음"
                              if narr_src in NARRATION_KEYS else
                              ("auto_tts_numbers=false 인데 숫자가 남음" if not auto_num else "숫자 남음"))
                errors.append({"type": "tts_digit", "field": sid, "narration_source": narr_src,
                               "message": f"{i + 1}번 장면 {sev_reason}",
                               "before": narr, "proposal": text_to_tts(text),
                               "left": left[:4]})
                row["errors"] += 1
            else:
                warns.append({"type": "tts_digit", "field": sid, "narration_source": narr_src,
                              "message": f"{i + 1}번 장면 엔진 자동 변환으로도 숫자가 남음: "
                                         + ", ".join(x['raw'] for x in left[:4]),
                              "before": text, "proposal": text_to_tts(text), "left": left[:4]})
                row["warnings"] += 1
            digit_scenes.append(i + 1)

        # ── 자막(숫자) ↔ 나레이션(한글 수사) 자릿수
        for it in compare_numbers(text, narr):
            item = {"type": "num_mismatch", "field": sid, **it,
                    "message": f"자막 '{it['raw']}' ↔ 나레이션 '{it.get('narration_raw', '')}' — {it['why']}",
                    "subtitle": text, "narration": narr}
            (errors if it["severity"] == "error" else warns).append(item)
            row["errors" if it["severity"] == "error" else "warnings"] += 1
        if any(True for it in compare_numbers(text, narr) if it["severity"] == "error"):
            num_scenes.append(i + 1)

        # ── 화면 자막 한글 숫자 (v2.2.1 · 2026-12-22) — FAIL 로 렌더 차단
        #    tts_text(한글 독음)는 정상이므로 보지 않는다. 화면에 그려지는 text·subtitle·sub_text 만.
        if subtitle_on and not allow_hangul:
            for _fld, _stx in screen_texts_of(sc):
                for _hh in find_hangul_numbers(_stx):
                    errors.append({
                        "type": "hangul_number", "field": sid, "text_field": _fld,
                        "phrase": _hh["core"], "raw": _hh["raw"], "unit": _hh.get("unit", ""),
                        "context": _hh.get("context", ""), "subtitle": _stx,
                        "message": (f"{i + 1}번 장면 화면 자막({_fld})에 한글 숫자 '{_hh['core']}'"
                                    " — 아라비아 숫자로 표기하세요 (tts_text 한글 독음은 그대로 가능)"),
                    })
                    row["errors"] += 1
                    hangul_hits += 1
                    hangul_scenes.append(i + 1)

        # ── 자막 줄·폭 (지침서 ⑥: 화면 자막은 무조건 2줄 이내 · 3줄은 FAIL)
        if subtitle_on and text.strip():
            sc_style = norm_style(sc.get("sub_style") or job.get("sub_style") or "box")
            _cues = sub_cues_of(sc)
            if _cues:
                _lays = [layout_scene(c, W, H, sub_scale, font_name,
                                      str(sc.get("speaker") or ""), style=sc_style) for c in _cues]
                lay = dict(_lays[0])
                lay["chunks"] = [r for _l in _lays for r in _l["chunks"]]
                lay["max_lines"] = max((_l["max_lines"] for _l in _lays), default=0)
                lay["max_width_ratio"] = max((_l["max_width_ratio"] for _l in _lays), default=0.0)
                lay["shrink_est"] = min((_l["shrink_est"] for _l in _lays), default=1.0)
                lay["box_width_ratio"] = max((_l["box_width_ratio"] for _l in _lays), default=0.0)
            else:
                lay = layout_scene(text, W, H, sub_scale, font_name,
                                   str(sc.get("speaker") or ""), style=sc_style)
            row["sub_lines"] = lay["max_lines"]
            row["sub_width_ratio"] = lay["max_width_ratio"]
            row["sub_style"] = lay["style"]
            # 2026-12-23 v2.2.2 — 밑줄 자막은 1줄 cue 로 자동 분할되므로 '스택 줄 수'로 막지 않는다.
            #   cue 각각의 폭·넘침만 검사한다(sub_len FAIL 완화).
            if lay.get("auto_split"):
                row["sub_auto_split"] = len(lay.get("chunks") or [])
                info.append(f"{sid}: 자막 1줄 자동 분할 {len(lay.get('chunks') or [])}큐 — "
                            + " / ".join(c["chunk"] for c in lay["chunks"]))
            bad_lines = [c for c in lay["chunks"] if c["n_lines"] > SUB_MAX_LINES]
            bad_w = [c for c in lay["chunks"] if c["overflow_w"]]
            if bad_lines:
                c = bad_lines[0]
                errors.append({"type": "sub_len", "field": sid,
                               "message": f"{i + 1}번 장면 자막이 {c['n_lines']}줄 — "
                                          f"지침서 ⑥ 위반(2줄 초과 절대 금지 · 컷을 나누세요)",
                               "chunk": c["chunk"], "lines": c["lines"],
                               "sub_style": lay["style"], "font_px": lay["font_px"]})
                row["errors"] += 1
                long_scenes.append(i + 1)
            if lay["style"] != "underline" and any(c["n_lines"] == SUB_MAX_LINES for c in lay["chunks"]):
                two_line_scenes.append(i + 1)
            if bad_w:
                c = bad_w[0]
                if lay["style"] == "underline":
                    # 밑줄 자막은 폭이 넘치면 글자를 줄여 한 줄에 넣는다 → 잘리지는 않지만 작아진다
                    warns.append({"type": "sub_shrink", "field": sid,
                                  "message": f"{i + 1}번 장면 자막이 안전폭의 "
                                             f"{c['width_ratio'] * 100:.0f}% — 글자가 "
                                             f"{lay['shrink_est'] * 100:.0f}%로 줄어 작아집니다",
                                  "chunk": c["chunk"]})
                    row["warnings"] += 1
                else:
                    errors.append({"type": "sub_width", "field": sid,
                                   "message": f"{i + 1}번 장면 자막 한 줄이 폭 {c['width_ratio'] * 100:.0f}%"
                                              f" — 줄바꿈이 안 된 긴 단어",
                                   "chunk": c["chunk"]})
                    row["errors"] += 1
            elif lay["max_width_ratio"] > 0.97:
                warns.append({"type": "sub_width", "field": sid,
                              "message": f"{i + 1}번 장면 자막이 폭 {lay['max_width_ratio'] * 100:.0f}%까지 꽉 참"})
                row["warnings"] += 1
            if lay["style"] != "underline" and lay["box_width_ratio"] > 0.98:
                warns.append({"type": "sub_width", "field": sid,
                              "message": f"{i + 1}번 장면 자막 박스가 화면 폭 {lay['box_width_ratio'] * 100:.0f}%"
                                         f"(화자 라벨 포함) — 잘릴 수 있음"})
                row["warnings"] += 1

        # ── 장면별 음성·속도 지정
        sc_voice = str(sc.get("voice") or "").strip()
        if not sc_voice and not job_voice:
            warns.append({"type": "voice", "field": sid,
                          "message": f"{i + 1}번 장면 목소리 미지정 — 엔진 기본값 사용"})
            row["warnings"] += 1
        sp = sc.get("speed")
        if sp not in (None, ""):
            try:
                sv = float(sp)
                if not 0.75 <= sv <= 1.6:
                    warns.append({"type": "speed", "field": sid,
                                  "message": f"{i + 1}번 장면 속도 {sv} — 엔진이 0.75~1.6으로 자름"})
                    row["warnings"] += 1
            except (TypeError, ValueError):
                warns.append({"type": "speed", "field": sid,
                              "message": f"{i + 1}번 장면 속도 '{sp}' 를 숫자로 못 읽음"})
                row["warnings"] += 1
        if len(str(sc.get("tts_style") or "")) > 600:
            warns.append({"type": "style", "field": sid,
                          "message": f"{i + 1}번 장면 tts_style 이 600자 초과 — 서버가 자름"})
            row["warnings"] += 1
        if len(str(sc.get("speaker") or "")) > 16:
            warns.append({"type": "speaker", "field": sid,
                          "message": f"{i + 1}번 장면 화자 라벨이 16자 초과 — 서버가 자름"})
            row["warnings"] += 1

        rows.append(row)

    # ── job 수준
    if not scenes:
        errors.append({"type": "empty_job", "message": "장면(scenes)이 없음"})
    if not str(job.get("title") or "").strip():
        warns.append({"type": "title", "message": "title 이 비어 있음(롱폼 제목)"})
    if len(scenes) < 8:
        warns.append({"type": "scene_count",
                      "message": f"장면 {len(scenes)}개 — 롱폼치고 적음(쇼츠 job 아닌지 확인)"})
    if fps not in (15, 20, 24, 25, 30):
        warns.append({"type": "fps", "message": f"fps {fps} — 엔진이 30으로 대체"})
    if not auto_num:
        info.append("auto_tts_numbers=false — 엔진이 숫자를 한글로 바꾸지 않음(tts_text 로 직접 지정 필요)")
    if allow_hangul:
        info.append("화면 자막 한글 숫자 검사 예외(allow_hangul_numbers / --allow-hangul-numbers) — 건너뜀")
    elif hangul_hits:
        info.append(f"화면 자막 한글 숫자 {hangul_hits}건 ({len(set(hangul_scenes))}컷) — "
                    "아라비아 숫자로 표기해야 합니다(tts_text 는 한글 독음 유지)")

    # ── v2.2.2 — 표정 자동 매핑 검사(매핑 불가 표정은 FAIL · 보유 표정 목록 출력)
    expr_res = check_expressions(job)
    errors.extend(expr_res["errors"])
    warns.extend(expr_res["warnings"])
    info.extend(expr_res["info"])

    # ── v2.5.0 (2026-12-24) 오디오 끝부분 치직/클리핑·하드컷 게이트 — audio 플래그와 무관하게 항상
    #    (자동 트림 모드에서도 원본 wav 의 끝부분을 그대로 실측한다 · 치직은 무조건 FAIL)
    tn = check_audio_tail_noise(job, strict=bool(strict or job.get("strict_tail_cut") is True))
    errors.extend(tn["errors"])
    warns.extend(tn["warnings"])
    info.extend(tn["info"])

    # ── v2.6.0 (2026-12-26) — 8대 통합 패치 precheck 게이트 4종 ────────────────
    #   ① tts_korean_gate(고유어 수사+한자어 단위어 · 개월↔달) ② 배경 돌려막기 차단
    #   ③ 화풍 게이트(wojak_style_gate 모듈 있을 때만) ④ 외부 BGM·Lucky 7 차단
    tk = check_tts_korean_gate(job)
    errors.extend(tk["errors"])
    warns.extend(tk["warnings"])
    info.extend(tk["info"])
    bgsim = check_bg_similarity(job)
    errors.extend(bgsim["errors"])
    warns.extend(bgsim["warnings"])
    info.extend(bgsim["info"])
    sg = check_style_gate(job)
    errors.extend(sg["errors"])
    warns.extend(sg["warnings"])
    info.extend(sg["info"])
    bgp = check_bgm_policy(job)
    errors.extend(bgp["errors"])
    warns.extend(bgp["warnings"])
    info.extend(bgp["info"])

    # ── v2.8.0 (2026-12-30) — 3대 재발방지 엔진 게이트 ──────────────────────
    #   ① 경계 클릭(원본 WAV · 엔진이 보정하므로 WARN) + 화자별 활성 RMS 편차
    #   ② Gate 3 립싱크·눈 깜빡임 누락(char:"none" 대사 컷 0패치 → FAIL)
    #   ③ 다인(투샷 이상) 컷 캐릭터 비율 메타 누락·충돌(WARN)
    ec = check_audio_edge_clicks(job, strict=bool(job.get("strict_edge_click") is True))
    errors.extend(ec["errors"])
    warns.extend(ec["warnings"])
    info.extend(ec["info"])
    cl = check_cast_loudness(job)
    errors.extend(cl["errors"])
    warns.extend(cl["warnings"])
    info.extend(cl["info"])
    ls = check_lipsync_gate(job)
    errors.extend(ls["errors"])
    warns.extend(ls["warnings"])
    info.extend(ls["info"])
    cr = check_cast_ratio_gate(job)
    errors.extend(cr["errors"])
    warns.extend(cr["warnings"])
    info.extend(cr["info"])

    # ── v2.0.0 강제 규칙 5개 (엑스의 고백 2편 기준 고정)
    v2 = enforce_v2(job, images=images, audio=audio, mp4=mp4, tail_noise=False)
    errors.extend(v2["errors"])
    warns.extend(v2["warnings"])
    info.extend(v2["info"])
    v2["checks"]["tail_noise"] = tn["status"]
    v2["checks"]["audio_edge"] = ec["status"]
    v2["checks"]["cast_loudness"] = cl["status"]
    v2["checks"]["lipsync_gate"] = ls["status"]
    v2["checks"]["cast_ratio"] = cr["status"]

    # --fix 대상 장면 수 (음성 쪽에 숫자가 남은 장면)
    for i, sc in enumerate(scenes):
        narr, src = narration_of(sc, job)
        if src not in ("engine",) and digits_left(narr):
            fix_needed += 1

    total_chars = sum(len(subtitle_of(s)) for s in scenes)
    info.append(f"장면 {len(scenes)}개 · 자막 {total_chars}자 · {W}x{H}@{fps} · "
                f"자막 {'ON' if subtitle_on else 'OFF'} · 숫자 자동변환 {'ON' if auto_num else 'OFF'}")
    if scenes:
        info.append(f"장면당 평균 {total_chars / len(scenes):.0f}자 · "
                    f"최대 {max(len(subtitle_of(s)) for s in scenes)}자")
    est_chunks = sum(len(sub_chunks(subtitle_of(s))) for s in scenes)
    info.append(f"자막 조각 {est_chunks}개(장면당 평균 {est_chunks / max(1, len(scenes)):.1f}개)")

    verdict = "FAIL" if errors else ("WARN" if warns or (strict and warns) else "PASS")
    if strict and warns:
        verdict = "FAIL"
    ml = [r.get("sub_lines") for r in rows if r.get("sub_lines")]
    return {
        "tool": "longform_qc",
        "version": VERSION,
        "kind": "precheck",
        "verdict": verdict,
        "source": job.get("_source", ""),
        "allow_hangul_numbers": allow_hangul,
        "guide": guide_snapshot(),
        "job": {"title": job.get("title", ""), "resolution": f"{W}x{H}", "fps": fps,
                "scenes": len(scenes), "subtitle": subtitle_on, "auto_tts_numbers": auto_num,
                "sub_style": norm_style(job.get("sub_style"))},
        "counts": {
            "errors": len(errors), "warnings": len(warns),
            "tts_digits": len([e for e in errors + warns if e["type"] == "tts_digit"]),
            "num_mismatch": len([e for e in errors + warns if e["type"] == "num_mismatch"]),
            "hangul_numbers": hangul_hits,
            "sub_issues": len([e for e in errors + warns if e["type"] in ("sub_len", "sub_width")]),
            "digit_scenes": sorted(set(digit_scenes)),
            "hangul_scenes": sorted(set(hangul_scenes)),
            "num_scenes": sorted(set(num_scenes)),
            "line_scenes": sorted(set(long_scenes)),
            "two_line_scenes": sorted(set(two_line_scenes)),
            "max_sub_lines": max(ml) if ml else 0,
            "fix_scenes": fix_needed,
            "tail_noise": tn["counts"].get("detected", 0),
            "tail_noise_scenes": [d["field"] for d in (tn.get("detected") or [])],
            "tail_cut_scenes": [d["field"] for d in (tn.get("hard_cuts") or [])],
            # v2.8.0 (2026-12-30) — 3대 재발방지 게이트 수치
            "audio_edge_clicks": ec["counts"].get("click", 0),
            "audio_edge_warn": ec["counts"].get("warn", 0),
            "cast_loudness_deviations": cl["counts"].get("deviations", 0),
            "lipsync_missing": ls["counts"].get("missing", 0),
            "cast_ratio_missing": cr["counts"].get("missing", 0),
            "cast_ratio_conflicts": cr["counts"].get("conflicts", 0),
        },
        "tail_noise": {"status": tn["status"], "rule_version": tn.get("rule_version"),
                       "thresholds": tn.get("thresholds"), "note": tn.get("note"),
                       "counts": tn.get("counts") or {},
                       "detected": tn.get("detected") or [],
                       "hard_cuts": tn.get("hard_cuts") or [],
                       "rows": tn.get("rows") or []},
        # v2.6.0 (2026-12-26) — tts_korean_gate · 배경 돌려막기 · 화풍 게이트 · BGM 정책
        "tts_korean": {"status": tk["status"], "failed": tk.get("failed", 0),
                       "version": tk.get("version"), "rows": tk.get("rows") or []},
        "bg_dup": {"status": bgsim["status"], "groups": bgsim.get("groups") or [],
                   "counts": bgsim.get("counts") or {}},
        "style_gate": {"status": sg["status"], "failed": sg.get("failed", 0),
                       "checked": sg.get("checked", 0), "version": sg.get("version", ""),
                       "rows": sg.get("rows") or []},
        "bgm_policy": {"status": bgp["status"], "track": bgp.get("track", "")},
        # v2.8.0 (2026-12-30) — 경계 클릭 · 화자별 활성 RMS 편차 · Gate 3 립싱크 · 다인 비율
        "audio_edge": {k: ec.get(k) for k in ("status", "counts", "detected", "warned",
                                               "thresholds", "rule_version", "note", "source")},
        "cast_loudness": {k: cl.get(k) for k in ("status", "counts", "groups", "thresholds",
                                                 "rule_version", "errors", "warnings")},
        "lipsync_gate": {k: ls.get(k) for k in ("status", "counts", "errors", "warnings",
                                               "rule_version", "engine_evidence")},
        "cast_ratio": {k: cr.get(k) for k in ("status", "counts", "multi_cuts", "missing", "conflicts",
                                              "reference", "rule_version", "errors", "warnings")},
        "rules_v2": v2["checks"],
        "meta_coverage": v2.get("meta_coverage") or {},
        "expression_map": expr_res["mappings"],
        "errors": errors,
        "warnings": warns,
        "info": info,
        "scenes": rows,
    }


def fix_job(job: dict) -> tuple[dict | None, int]:
    """음성 쪽 숫자를 바로잡은 job 사본 — 화면 자막(text)은 그대로 둔다.

    · 음성에 아라비아 숫자가 남았으면 → 그 음성 원문을 한글 수사로 바꿔 넣는다.
      (예: tts_text '보증금 1,500만 원' → '보증금 천오백만 원')
    · 음성은 이미 한글인데 자막 숫자와 자릿수가 다르면 → 자막 숫자를 기준으로 다시 쓴다.
      (예: 자막 '보증금 1,500만 원' ↔ 음성 '천오백 원' → '천오백만 원')
    tts_text 칸이 없던 장면은 새로 만든다(자막은 원본 유지).
    반환: (fixed_job, 바꾼 장면 수)
    """
    fixed = json.loads(json.dumps({k: v for k, v in job.items() if k != "_source"},
                                  ensure_ascii=False))
    key = job.get("_scenes_key") or "scenes"
    changed, notes = 0, []
    for i, sc in enumerate(fixed.get("scenes") or []):
        text = subtitle_of(sc)
        narr, src = narration_of(sc, job)
        if not narr.strip():
            continue
        left = digits_left(narr)
        wrong_num = any(x["severity"] == "error" for x in compare_numbers(text, narr))
        if not left and not wrong_num:
            continue
        if left:
            new = text_to_tts(narr)
            if digits_left(new):          # 그래도 남으면 더 넓은 변환기(shorts_qc 계열)로 한 번 더
                new = text_to_tts(text_to_tts(narr))
        else:
            new = text_to_tts(text) if text.strip() else text_to_tts(narr)
        old_key = src if src in NARRATION_KEYS else None
        if new and new != narr:
            sc[old_key or "tts_text"] = new
            changed += 1
            notes.append({"scene": i + 1, "id": str(sc.get("id") or i + 1),
                          "before": narr[:120], "after": new[:120]})
    if changed:
        # 서버·브리지 형태(timeline)로 들어온 job 은 그 칸에 되돌려 써야 렌더에 반영된다
        if key != "scenes":
            fixed[key] = fixed["scenes"]
            fixed.pop("scenes", None)
        fixed.pop("_scenes_key", None)
        fixed["_qc_note"] = (f"longform_qc {VERSION}: 음성 숫자만 바로잡음 "
                             f"(화면 자막 text 는 원본 유지 · {changed}장면)")
    return (fixed if changed else None), changed


def print_precheck(rep: dict, verbose: bool = True) -> None:
    icon = {"PASS": "✅ PASS", "WARN": "⚠️ WARN", "FAIL": "❌ FAIL"}[rep["verdict"]]
    print(f"[longform precheck] {icon}" + (f" — {rep['source']}" if rep.get("source") else ""))
    g = rep.get("guide") or {}
    if g:
        print(f"  지침서 스냅샷 {g.get('version', '?')} · {g.get('file', '')}"
              f"{' (md5 ' + g['md5'] + ')' if g.get('md5') else ''}")
        print(f"  검사 항목 {len(g.get('items') or [])}개: " + " · ".join(g.get("items") or []))
    c, jb = rep["counts"], rep["job"]
    print(f"  장면 {jb['scenes']}개 · {jb['resolution']}@{jb['fps']} · 자막 {jb.get('sub_style', '?')} · "
          f"오류 {c['errors']}건 · 경고 {c['warnings']}건")
    print(f"  TTS 미변환 숫자 {c['tts_digits']}건 · 자막↔나레이션 숫자 불일치 {c['num_mismatch']}건 · "
          f"화면 자막 한글 숫자 {c.get('hangul_numbers', 0)}건 · "
          f"자막 줄/폭 {c['sub_issues']}건 · 최대 {c.get('max_sub_lines', 0)}줄"
          + (f" · 2줄 {len(c.get('two_line_scenes') or [])}컷" if c.get("two_line_scenes") else ""))
    if c.get("hangul_numbers"):
        _hs = c.get("hangul_scenes") or []
        print(f"  화면 자막 한글 숫자 {c['hangul_numbers']}건 ({len(_hs)}컷: "
              f"{', '.join(str(x) for x in _hs[:20])}{'…' if len(_hs) > 20 else ''}) — FAIL")
    _tnp = rep.get("tail_noise") or {}
    if (_tnp.get("counts") or {}).get("checked"):
        _tn_ids = [str(d.get("field")) for d in (_tnp.get("detected") or [])]
        print(f"  오디오 끝부분 노이즈: 검사 {_tnp['counts']['checked']}컷 · 치직/클리핑 {len(_tn_ids)}컷"
              + (f" ({', '.join(_tn_ids[:12])}{'…' if len(_tn_ids) > 12 else ''})" if _tn_ids else "")
              + f" · 하드컷 {len(_tnp.get('hard_cuts') or [])}컷")
    # v2.8.0 (2026-12-30) — 3대 재발방지 게이트 요약
    _ecp = rep.get("audio_edge") or {}
    if (_ecp.get("counts") or {}).get("checked"):
        print(f"  오디오 경계 클릭: {_ecp.get('status')} — {_ecp['counts'].get('checked', 0)}컷 · "
              f"클릭급 {_ecp['counts'].get('click', 0)}컷 · 경계 급등 {_ecp['counts'].get('warn', 0)}컷")
    _clp = rep.get("cast_loudness") or {}
    if (_clp.get("counts") or {}).get("checked"):
        print(f"  화자별 활성 RMS 편차: {_clp.get('status')} — {_clp['counts'].get('checked', 0)}컷 · "
              f"그룹 {_clp['counts'].get('groups', 0)} · 주인공·내레이션 {_clp['counts'].get('main_db', '?')} dBFS")
    _lsp = rep.get("lipsync_gate") or {}
    if _lsp.get("status") and _lsp.get("status") != "SKIP":
        print(f"  Gate 3 립싱크·눈: {_lsp.get('status')} — char:none 대사 컷 "
              f"{(_lsp.get('counts') or {}).get('dialogue_none', 0)}컷 · 입 {(_lsp.get('counts') or {}).get('mouth', 0)} · "
              f"눈 {(_lsp.get('counts') or {}).get('eyes', 0)} · 누락 {(_lsp.get('counts') or {}).get('missing', 0)}")
    _crp = rep.get("cast_ratio") or {}
    if _crp.get("status") and _crp.get("status") != "SKIP":
        print(f"  다인 컷 캐릭터 비율: {_crp.get('status')} — 다인 컷 "
              f"{(_crp.get('counts') or {}).get('multi', 0)}개 · 누락 {(_crp.get('counts') or {}).get('missing', 0)} · "
              f"충돌 {(_crp.get('counts') or {}).get('conflicts', 0)}")
    rv = rep.get("rules_v2") or {}
    if rv:
        print("  지침서 규칙: " + " · ".join(f"{k}={v}" for k, v in rv.items()))
    shown = 0
    max_show = 60 if any(e.get("type") == "hangul_number" for e in rep["errors"]) else 25
    for e in rep["errors"]:
        if e["type"] == "tts_digit":
            print(f"  ❌ [{e['field']}] {e['message']}")
            if e.get("before"):
                print(f"     지금: {e['before'][:110]}")
            if e.get("proposal"):
                print(f"     제안: {e['proposal'][:110]}")
        elif e["type"] == "num_mismatch":
            print(f"  ❌ [{e['field']}] 자막 '{e['raw']}'({_fmt_num(e['value'])}{e['unit'] or ''}) ↔ "
                  f"나레이션 '{e.get('narration_raw', '')}'({_fmt_num(e.get('narration_value') or 0)}) — {e['why']}")
            print(f"     자막: {e['subtitle'][:100]}")
        elif e["type"] == "hangul_number":
            print(f"  ❌ [{e['field']}] {e['message']}")
            if e.get("context"):
                print(f"     구절: …{e['context']}…")
        else:
            print(f"  ❌ [{e.get('field', '-')}] {e.get('message', '')}")
            if e.get("chunk"):
                print(f"     '{e['chunk']}'")
        shown += 1
        if shown >= max_show:
            print(f"  … 오류 {max(0, len(rep['errors']) - max_show)}건 더 (--json 으로 전체 확인)")
            break
    warn_kinds = {}
    for w in rep["warnings"]:
        warn_kinds.setdefault(w["type"], []).append(w)
    for k, items in warn_kinds.items():
        for w in items[:3]:
            if w["type"] == "num_mismatch":
                print(f"  ⚠️ [{w['field']}] 자막 '{w['raw']}'({_fmt_num(w['value'])}{w['unit'] or ''}) ↔ "
                      f"나레이션 '{w.get('narration_raw', '')}' — {w['why']}")
            else:
                print(f"  ⚠️ [{w.get('field', '-')}] {w.get('message', '')}")
        if len(items) > 3:
            print(f"  ⚠️ … {k} 경고 {len(items) - 3}건 더")
    if verbose:
        for line in rep["info"]:
            print(f"  · {line}")
    print(f"  판정: {rep['verdict']}")


# ════════════════════════════════════════════════════════════════════════
# 7. 오디오 추출 + 청크 분할 + 역전사
# ════════════════════════════════════════════════════════════════════════
def _groq_keys_from_obj(d) -> list:
    """keys.json 류 객체에서 Groq 키를 풀 순서대로 — groq_pool.order(groq · groq_4forleaf_1 · groq_fforleaf_1) 우선."""
    out: list = []
    if not isinstance(d, dict):
        return out
    names: list = []
    pool = d.get("groq_pool")
    if isinstance(pool, dict) and isinstance(pool.get("order"), list):
        names = [str(x) for x in pool["order"] if str(x).strip()]
    for k in d.keys():
        ks = str(k)
        if ks == "groq_pool":
            continue
        if ks == "groq" or ks.startswith("groq_"):
            if ks not in names:
                names.append(ks)
    for nm in names:
        v = d.get(nm)
        k = None
        if isinstance(v, dict):
            k = v.get("api_key") or v.get("key")
        elif isinstance(v, str):
            k = v
        if k and str(k).strip():
            out.append(str(k).strip())
    if not out:
        k = d.get("api_key")
        if k and str(k).strip():
            out.append(str(k).strip())
    return out


def find_groq_keys() -> list:
    """v2.6.0 ⑤ — Groq Whisper 키 풀(자동 로테이션용). 키 하드코딩 없음 · 없으면 빈 리스트.

    순서: 환경변수 GROQ_API_KEY · GROQ_API_KEY_2..4 · GROQ_API_KEYS(쉼표) → ~/.groq_keys.json →
    AI_API_KEYS_JSON 경로 → /workspace/.secrets/ai-api-keys.json → downloads/api-backup/keys.json →
    secrets/groq.json → ~/.groq_key.
    keys.json 은 `groq_pool.order`(groq · groq_4forleaf_1 · groq_fforleaf_1) 순서대로 읽는다.
    """
    keys: list = []

    def add(k) -> None:
        s = str(k or "").strip()
        if s and s not in keys:
            keys.append(s)

    for env in ("GROQ_API_KEY", "GROQ_API_KEY_2", "GROQ_API_KEY_3", "GROQ_API_KEY_4"):
        add(os.environ.get(env, ""))
    for env in ("GROQ_API_KEYS", "GROQ_KEYS"):
        for k in (os.environ.get(env, "") or "").split(","):
            add(k)
    _envjson = os.environ.get("AI_API_KEYS_JSON", "").strip()
    cands = [Path.home() / ".groq_keys.json"]
    if _envjson:
        cands.append(Path(_envjson).expanduser())
    cands += [
        Path("/workspace/.secrets/ai-api-keys.json"),
        QC_DIR.parent / "downloads/api-backup/keys.json",
        Path.cwd() / "downloads/api-backup/keys.json",
        QC_DIR.parent / "secrets/groq.json",
        Path.home() / ".groq_key",
    ]
    for p in cands:
        try:
            if not p.exists():
                continue
            if p.suffix == ".json":
                d = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(d, list):
                    for k in d:
                        if isinstance(k, str):
                            add(k)
                else:
                    for k in _groq_keys_from_obj(d):
                        add(k)
            else:
                add(p.read_text(encoding="utf-8").strip())
        except Exception:
            continue
    return keys


def find_groq_key() -> str | None:
    """첫 번째 Groq 키(하위 호환) — 풀은 find_groq_keys()."""
    ks = find_groq_keys()
    return ks[0] if ks else None


def find_gemini_key() -> str | None:
    if os.environ.get("GEMINI_TTS_KEY"):
        return os.environ["GEMINI_TTS_KEY"].strip()
    for p in (QC_DIR.parent / "downloads/api-backup/keys.json",
              Path.cwd() / "downloads/api-backup/keys.json"):
        try:
            if p.exists():
                d = json.loads(p.read_text(encoding="utf-8"))
                k = (d.get("gemini") or {}).get("api_key")
                if k:
                    return str(k).strip()
        except Exception:
            continue
    return None


def find_gemini_keys() -> list[str]:
    """Gemini 키 풀 — GEMINI_TTS_KEYS + GEMINI_TTS_KEY 1~30 (render_shorts 와 같은 순서 · 중복 제거).

    2026-12-27: 풀 10 → 20 (GEMINI_TTS_KEY_11..20 = fforleaf 1~10).
    2026-12-28: 풀 20 → 30 (GEMINI_TTS_KEY_21..30 = 4forleaf 1~10).
    """
    keys = [k.strip() for k in (os.environ.get("GEMINI_TTS_KEYS", "") or "").split(",") if k.strip()]
    # 2026-12-30: GEMINI_TTS_KEY_31~40 추가 반영 — 환경변수 GEMINI_TTS_KEY* 동적 스캔(인덱스 순)
    _dyn = {}
    for _n, _v in os.environ.items():
        _m = re.match(r"^GEMINI_TTS_KEY(?:_(\d+))?$", str(_n or ""))
        if _m:
            _idx = int(_m.group(1)) if _m.group(1) else 1
            _val = (_v or "").strip()
            if _val:
                _dyn.setdefault(_idx, _val)
    keys += [_dyn[i] for i in sorted(_dyn, reverse=True)]   # 2026-12-30 신규 31~40 먼저(앞 1~30 소진 상태에서 매 컷 30회 429 낭비 방지)
    out: list[str] = []
    for k in keys:
        if k and k not in out:
            out.append(k)
    if not out:
        k = find_gemini_key()
        if k:
            out.append(k)
    return out


def probe_duration(mp4: str) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0.0
    r = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", mp4], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def extract_audio(mp4: str, out_path: str | None = None) -> tuple[str, float]:
    """MP4 → 모노 16kHz **16k WAV**(pcm_s16le) — v2.9.0(B3) 정식 전환.

    종전 64k MP3 는 Groq Whisper 에서 '507만 원 → 57,000,000원' 같은 숫자 오인식을 냈다.
    16k 모노 WAV 는 8분(480s) ≈ 15.4MB 로 Groq 25MB 안쪽이다. (`.mp3` 경로를 주면 기존 호환.)
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg 없음")
    dur = probe_duration(mp4)
    if not out_path:
        out_path = str(Path(tempfile.mkdtemp(prefix="longform_qc_")) / "audio.wav")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    if str(out_path).lower().endswith(".wav"):
        cmd = [ffmpeg, "-v", "error", "-y", "-i", mp4, "-vn", "-ac", "1", "-ar", "16000",
               "-c:a", "pcm_s16le", out_path]
    else:
        cmd = [ffmpeg, "-v", "error", "-y", "-i", mp4, "-vn", "-ac", "1", "-ar", "16000",
               "-c:a", "libmp3lame", "-b:a", "64k", out_path]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not Path(out_path).exists():
        raise RuntimeError(f"ffmpeg 오디오 추출 실패: {r.stderr[-300:]}")
    return out_path, dur


def plan_chunks(dur: float, chunk_seconds: int = 480) -> list[tuple[float, float]]:
    """(시작, 길이) 목록. 기본 8분 — Groq 25MB·긴 오디오 안정 구간."""
    if chunk_seconds <= 0 or dur <= chunk_seconds:
        return [(0.0, float(dur or 0))]
    out, t = [], 0.0
    while t < dur - 0.05:
        out.append((round(t, 3), round(min(float(chunk_seconds), dur - t), 3)))
        t += chunk_seconds
    return out


def split_audio(audio: str, chunks: list[tuple[float, float]], workdir: Path) -> list[str]:
    if len(chunks) <= 1:
        return [audio]
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg 없음")
    paths = []
    _iswav = str(audio).lower().endswith(".wav")
    for i, (start, length) in enumerate(chunks):
        p = workdir / (f"chunk{i + 1:02d}.wav" if _iswav else f"chunk{i + 1:02d}.mp3")
        if _iswav:
            cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
                   "-i", audio, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(p)]
        else:
            cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
                   "-i", audio, "-c", "copy", str(p)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not p.exists() or p.stat().st_size == 0:
            raise RuntimeError(f"오디오 분할 실패(chunk {i + 1}): {r.stderr[-200:]}")
        paths.append(str(p))
    return paths


def _multipart(fields: dict, file_path: str) -> tuple[bytes, str]:
    boundary = "----longformqc" + str(int(time.time() * 1000))
    body = b""
    for k, v in fields.items():
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode()
    _fn = "a.wav" if str(file_path).lower().endswith(".wav") else "a.mp3"
    _ct = "audio/wav" if _fn.endswith(".wav") else "audio/mpeg"
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{_fn}\"\r\n"
             f"Content-Type: {_ct}\r\n\r\n").encode()
    body += Path(file_path).read_bytes()
    body += f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


# ── v2.7.0 (2026-12-29) postcheck 제어 — 모드(fast|full|skip-llm) · LLM 타임아웃 · 단계 상태 ──
_QC_POSTCHECK_MODE = "fast"
_QC_LLM_TIMEOUT_S = 25.0
_QC_STAGE = ""
_QC_TIMINGS: dict = {}


def _qc_stage(msg: str) -> None:
    """postcheck 단계를 로그에 남긴다 — 서버 상태 API 가 이 줄을 읽어 단계를 보여 준다."""
    global _QC_STAGE
    _QC_STAGE = msg
    print(f"[postcheck] 단계: {msg}", flush=True)


def _llm_timeout(default: float = 120.0) -> float:
    """LLM 호출 타임아웃 — fast 모드는 짧은 상한(llm_timeout_s), full 은 지정값."""
    try:
        t = float(_QC_LLM_TIMEOUT_S)
    except (TypeError, ValueError):
        t = 25.0
    if _QC_POSTCHECK_MODE == "full":
        return max(5.0, min(600.0, t))
    return max(5.0, min(float(default), t))


def transcribe_groq(audio_path: str, key: str, model: str = "whisper-large-v3-turbo",
                    lang: str = "ko") -> dict:
    fields = {"model": model, "language": lang, "response_format": "verbose_json",
              "temperature": "0"}
    body, ctype = _multipart(fields, audio_path)
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/audio/transcriptions", data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": ctype,
                 "User-Agent": "curl/8.0"})
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.loads(r.read().decode("utf-8", "replace"))
    d["_backend"] = f"groq:{model}"
    return d


def transcribe_gemini(audio_path: str, key: str, model: str = "gemini-3.5-transcribe",
                      lang: str = "ko") -> dict:
    b64 = base64.b64encode(Path(audio_path).read_bytes()).decode()
    ask = {"ko": "한국어로", "ja": "일본어로", "en": "영어로"}.get(lang, "그 언어 그대로")
    _mime = "audio/wav" if str(audio_path).lower().endswith(".wav") else "audio/mpeg"
    payload = {
        "contents": [{"parts": [
            {"text": f"다음 오디오를 {ask} 정확히 받아쓰기만 해. 설명·요약 없이 들리는 문장 그대로. 숫자는 숫자로."},
            {"inline_data": {"mime_type": _mime, "data": b64}},
        ]}],
        "generationConfig": {"temperature": 0},
    }
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           f"{model}:generateContent?key={key}")
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": f"longform_qc/{VERSION}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.loads(r.read().decode("utf-8", "replace"))
    text = ""
    for c in d.get("candidates") or []:
        for p in (c.get("content") or {}).get("parts") or []:
            text += p.get("text") or ""
    return {"text": text.strip(), "segments": [], "_backend": f"gemini:{model}"}


# ════════════════════════════════════════════════════════════════════════
# 7b. v2.9.0 (2026-12-30 · B3/E4) — Groq/Gemini 쿨다운 회전 · ASR 디스크 캐시 · 16k WAV
# ════════════════════════════════════════════════════════════════════════
# 사용자 확정 스니펫: _GROQ_COOLDOWN[(key_idx, model)] -> cooldown_until_epoch
#   429        -> 300.0s  (RPM/단기 한도)
#   401 / 403  -> 3600.0s (키 무효/권한 — 한 시간 스킵)
# 모델 순서 ("whisper-large-v3-turbo", "whisper-large-v3") — 쿨다운 중인 (키, 모델) 조합은
# 건너뛰며 로테이션하고, 남은 키가 없으면 다음 모델 → Gemini 폴백으로 간다.
# Gemini 폴백 루프에도 429 난 키 60~120s(기본 90s) 쿨다운을 같은 패턴으로 건다.
GROQ_COOLDOWN_429_S = 300.0
GROQ_COOLDOWN_AUTH_S = 3600.0
GEMINI_COOLDOWN_429_MIN_S = 60.0
GEMINI_COOLDOWN_429_MAX_S = 120.0
GEMINI_COOLDOWN_429_S_DEFAULT = 90.0
GEMINI_COOLDOWN_AUTH_S = 3600.0
_GROQ_COOLDOWN: dict[tuple[int, str], float] = {}     # (key_idx, model) -> cooldown_until_epoch
_GEMINI_COOLDOWN: dict[int, float] = {}               # key_idx -> cooldown_until_epoch (키 단위)
_GROQ_MODELS = ("whisper-large-v3-turbo", "whisper-large-v3")
_GEMINI_TRANSCRIBE_MODELS = ("gemini-3.5-transcribe", "gemini-4-hydrogen", "gemini-4-helium", "gemini-3.8-flash")

# ── v2.9.0 (E4) — 청크별 ASR 디스크 캐시 ─────────────────────────────
#   키: 16k WAV 내용 sha256 + lang + 캐시버전  → asr_cache/asr_<sha256>_<lang>.json
#   무효 조건: TTS/대본(text·tts_text)이 변하면 생성되는 16k WAV 가 달라져 해시가 바뀌므로 자동 미스.
#   만료: ASR_CACHE_TTL_DAYS(기본 30일, 0 = 무기한). 끄기: ASR_DISK_CACHE=off.
ASR_CACHE_VERSION = 1
ASR_CACHE_TTL_DAYS_DEFAULT = 30.0
ASR_CACHE_DIRNAME = "asr_cache"


def _env_flag_off(name: str) -> bool:
    return str(os.environ.get(name, "") or "").strip().lower() in ("0", "off", "false", "no", "none")


def _env_float(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name, "") or default)
        return v if v > 0 else default
    except (TypeError, ValueError):
        return default


def gemini_cooldown_429_s() -> float:
    """Gemini 429 쿨다운(초) — 기본 90s · 60~120s 범위로 클램프."""
    v = _env_float("GEMINI_COOLDOWN_429_S", GEMINI_COOLDOWN_429_S_DEFAULT)
    return max(GEMINI_COOLDOWN_429_MIN_S, min(GEMINI_COOLDOWN_429_MAX_S, v))


def postcheck_cache_dir(job: dict | None = None) -> Path:
    """후보정 캐시 폴더 — POSTCHECK_CACHE_DIR > job['postcheck_cache_dir'] > 기본."""
    cands = [os.environ.get("POSTCHECK_CACHE_DIR")]
    if isinstance(job, dict):
        cands.append(job.get("postcheck_cache_dir"))
    for cand in cands:
        if cand is not None and str(cand).strip():
            return Path(str(cand)).expanduser()
    home_tb = Path.home() / "tablet-render"
    if home_tb.is_dir():
        return home_tb / "cache" / "postcheck"
    return QC_DIR / "postcheck_cache"


def asr_cache_dir(job: dict | None = None) -> Path:
    env = str(os.environ.get("ASR_CACHE_DIR", "") or "").strip()
    if env:
        return Path(env).expanduser()
    return postcheck_cache_dir(job) / ASR_CACHE_DIRNAME


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _asr_cache_file(audio_path: str, lang: str, cache_dir: Path) -> Path:
    return Path(cache_dir) / f"asr_{file_sha256(audio_path)}_{lang}.json"


def _asr_cache_load(audio_path: str, lang: str, cache_dir: Path | None = None) -> dict | None:
    if _env_flag_off("ASR_DISK_CACHE"):
        return None
    try:
        d = Path(cache_dir) if cache_dir else asr_cache_dir()
        p = _asr_cache_file(audio_path, lang, d)
        if not p.exists():
            return None
        rec = json.loads(p.read_text(encoding="utf-8"))
        if int(rec.get("v") or 0) != ASR_CACHE_VERSION or rec.get("lang") != lang:
            return None
        if rec.get("sha256") and rec.get("sha256") != file_sha256(audio_path):
            return None
        ttl = _env_float("ASR_CACHE_TTL_DAYS", ASR_CACHE_TTL_DAYS_DEFAULT)
        age_d = (time.time() - float(rec.get("created") or 0)) / 86400.0
        if ttl > 0 and age_d > ttl:
            return None                      # 만료 → 미스(새로 전사)
        res = rec.get("result")
        if not isinstance(res, dict) or not (res.get("text") or res.get("segments")):
            return None
        res = dict(res)
        res["_cached"] = True
        res["_backend"] = str(res.get("_backend") or rec.get("backend_used") or "cache")
        return res
    except Exception:  # noqa: BLE001
        return None


def _asr_cache_store(audio_path: str, lang: str, result: dict, cache_dir: Path | None = None) -> str | None:
    if _env_flag_off("ASR_DISK_CACHE"):
        return None
    try:
        d = Path(cache_dir) if cache_dir else asr_cache_dir()
        d.mkdir(parents=True, exist_ok=True)
        p = _asr_cache_file(audio_path, lang, d)
        rec = {"v": ASR_CACHE_VERSION, "sha256": file_sha256(audio_path),
               "lang": lang, "created": time.time(),
               "backend_used": str((result or {}).get("_backend") or ""),
               "file_bytes": Path(audio_path).stat().st_size,
               "ttl_days": _env_float("ASR_CACHE_TTL_DAYS", ASR_CACHE_TTL_DAYS_DEFAULT),
               "result": {k: v for k, v in (result or {}).items() if k != "_cached"}}
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
        return str(p)
    except Exception:  # noqa: BLE001
        return None


def _http_status(e: Exception) -> int | None:
    """예외에서 HTTP 상태 코드 추출 — HTTPError.code 우선, 메시지의 429/401/403 보조."""
    code = getattr(e, "code", None)
    if isinstance(code, int):
        return code
    msg = str(e)
    mm = re.search(r"\b(429|401|403)\b", msg)
    if mm:
        return int(mm.group(1))
    if "too many" in msg.lower() or "rate limit" in msg.lower():
        return 429
    return None


def _cooldown_remaining(tbl: dict, key, now: float | None = None) -> float:
    now = time.time() if now is None else now
    return max(0.0, float(tbl.get(key, 0.0) or 0.0) - now)


def _transcribe_faster_whisper(audio_path: str, lang: str) -> dict:
    """D4 — 클라우드 백업용 faster-whisper 어댑터(선택적 import)."""
    try:
        import faster_whisper_adapter as _fwa
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"faster-whisper 어댑터 없음({type(e).__name__}: {e}) — 클라우드 러너 전용") from e
    return _fwa.transcribe(audio_path, lang=lang)


_TRANS_RR = 0


def transcribe_chunk(audio_path: str, backend: str = "auto", lang: str = "ko",
                     use_cache: bool = True) -> dict:
    """역전사 1청크 — v2.9.0 (B3): 모델별·키별 쿨다운 스킵 로테이션 + 16k WAV 입력.

    · `_GROQ_COOLDOWN[(key_idx, model)]` — 429 = 300s · 401/403 = 3600s.
      ("whisper-large-v3-turbo", "whisper-large-v3") 순서로 키를 돌고, 모두 쿨다운이면
      다음 모델 → Gemini 폴백으로 넘어간다. 전 키 소진 시 명확한 WARN 후 스킵(무한 반복 금지).
    · Gemini 폴백 루프도 429 난 키를 60~120s(기본 90s) 쿨다운 후 스킵한다.
    · `backend` ∈ {auto, groq, gemini, faster-whisper}. faster-whisper 는 선택적 어댑터(D4).
    · `use_cache` — 청크 ASR 디스크 캐시(`asr_cache/asr_<sha256>_<lang>.json`) 사용.
    """
    errors: list[str] = []
    now = time.time()
    if use_cache:
        _hit = _asr_cache_load(audio_path, lang)
        if _hit is not None:
            print(f"  · ASR 캐시 적중 — {Path(audio_path).name} ({_hit.get('_backend')})", flush=True)
            return _hit

    def _finish(d: dict) -> dict:
        if use_cache:
            _asr_cache_store(audio_path, lang, d)
        return d

    if backend == "faster-whisper":
        return _finish(_transcribe_faster_whisper(audio_path, lang))

    if backend in ("auto", "groq"):
        keys = find_groq_keys()
        if keys:
            _tried = 0
            _cooling = 0
            for model in _GROQ_MODELS:
                for ki, key in enumerate(keys):
                    if _cooldown_remaining(_GROQ_COOLDOWN, (ki, model), now) > 0:
                        _cooling += 1
                        continue
                    _tried += 1
                    try:
                        d = transcribe_groq(audio_path, key, model, lang=lang)
                        d["_key_index"] = ki
                        _GROQ_COOLDOWN.pop((ki, model), None)
                        return _finish(d)
                    except Exception as e:  # noqa: BLE001
                        msg = str(e)
                        code = _http_status(e)
                        errors.append(f"groq[{ki}]:{model} → {msg[:120]}")
                        if code == 429:
                            _GROQ_COOLDOWN[(ki, model)] = now + GROQ_COOLDOWN_429_S
                            print(f"[groq] key[{ki}] {model} cooldown {int(GROQ_COOLDOWN_429_S)}s (429)", flush=True)
                        elif code in (401, 403):
                            _GROQ_COOLDOWN[(ki, model)] = now + GROQ_COOLDOWN_AUTH_S
                            print(f"[groq] key[{ki}] {model} cooldown {int(GROQ_COOLDOWN_AUTH_S)}s ({code})", flush=True)
                        else:
                            print(f"  · Groq 키[{ki}] {model} 오류 — 다음 시도 ({msg[:80]})", flush=True)
                        continue
            if _tried == 0 and _cooling:
                print(f"[groq] 모든 키/모델 쿨다운 중 — 스킵 (키 {len(keys)}개)", flush=True)
                errors.append("groq 전 키/모델 쿨다운(skip)")
            else:
                print(f"  · Groq 키[{len(keys)}] 전부 한도/인증 — 다음 백엔드로", flush=True)
        else:
            errors.append("groq 키 없음(skip)")
    if backend in ("auto", "gemini"):
        _gk = find_gemini_keys()
        if _gk:
            global _TRANS_RR
            _cd_429 = gemini_cooldown_429_s()
            _tried = 0
            for _i in range(len(_gk)):
                _ki = (_TRANS_RR + _i) % len(_gk)
                key = _gk[_ki]
                if _cooldown_remaining(_GEMINI_COOLDOWN, _ki, now) > 0:
                    continue                         # 429 쿨다운 중인 키 — 건너뜀
                for model in _GEMINI_TRANSCRIBE_MODELS:
                    _tried += 1
                    try:
                        _d = transcribe_gemini(audio_path, key, model, lang=lang)
                        _TRANS_RR = (_ki + 1) % len(_gk)
                        _GEMINI_COOLDOWN.pop(_ki, None)
                        return _finish(_d)
                    except Exception as e:  # noqa: BLE001
                        _code = _http_status(e)
                        errors.append(f"gemini[{_ki + 1}]:{model} → {str(e)[:90]}")
                        if _code == 429:
                            _GEMINI_COOLDOWN[_ki] = now + _cd_429
                            print(f"[gemini] key[{_ki + 1}] {model} cooldown {int(_cd_429)}s (429)", flush=True)
                            break                    # 키 단위 쿨다운 — 다음 키로
                        if _code in (401, 403):
                            _GEMINI_COOLDOWN[_ki] = now + GEMINI_COOLDOWN_AUTH_S
                            print(f"[gemini] key[{_ki + 1}] {model} cooldown {int(GEMINI_COOLDOWN_AUTH_S)}s ({_code})", flush=True)
                            break
                        continue
            if _tried == 0:
                errors.append("gemini 전 키/모델 쿨다운(skip)")
        else:
            errors.append("gemini 키 없음")
    raise RuntimeError("역전사 실패 — " + " | ".join(errors))


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    parts = re.split(r"(?<=[.!?。？！])\s+", text)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if len(p) > 90:
            sub = re.split(r"(?<=니다\.)\s*|(?<=죠\.)\s*|(?<=요\.)\s*", p)
            out.extend([x.strip() for x in sub if x.strip()])
        else:
            out.append(p)
    return out


def segments_to_sentences(d: dict) -> list[dict]:
    segs = d.get("segments") or []
    out = []
    if segs:
        for s in segs:
            txt = (s.get("text") or "").strip()
            if not txt:
                continue
            for part in split_sentences(txt) or [txt]:
                out.append({"text": part, "start": float(s.get("start") or 0),
                            "end": float(s.get("end") or 0)})
    else:
        for part in split_sentences(d.get("text") or ""):
            out.append({"text": part, "start": None, "end": None})
    return out


def _norm_for_match(s: str) -> str:
    # 2026-12-14 — 한글 수사와 아라비아 숫자를 같은 정규형으로 맞춘 뒤 엔진 독음으로 통일한다.
    #   '삼십 분' ↔ '30분' · '한 달' ↔ '1달' 이 '문장 미확인'으로 새지 않는다.
    s = engine_num_to_tts(to_digit_text(s or ""))
    s = re.sub(r"[^가-힣a-zA-Z0-9\u3040-\u30ff\u4e00-\u9fff]", "", s)
    return s.lower()


def _ratio(a: str, b: str) -> float:
    if not a and not b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


STOPWORDS = set("""
그리고 그런데 그래서 하지만 근데 진짜 이거 저거 그것 이게 그게 저게 우리 저희 여러분
있습니다 없습니다 합니다 입니다 이다 한다 됩니다 뭐 좀 잘 더 또 다 그 수 것 등 때
""".split())


def align_sentences(exp: list[str], tr: list[str], thresh: float = 0.55,
                    window: int = 45, span: int = 3) -> list[dict]:
    """대본 문장을 역전사 문장에 **순서대로** 붙인다(롱폼은 길어서 전역 최근접은 엉킨다).

    한 역전사 조각이 대본 문장 2~3개를 덮는 경우가 많아 span개 연속 조각을 붙여 비교한다.
    반환: [{'index','ratio','j','span'}] (j = 시작 조각, span = 덮은 조각 수)
    """
    exp_n = [_norm_for_match(s) for s in exp]
    tr_n = [_norm_for_match(s) for s in tr]
    out = []
    cursor = 0
    for i, e in enumerate(exp_n):
        best = (0.0, -1, 1)
        lo = max(0, cursor - 1)
        hi = min(len(tr_n), cursor + window)
        for j in range(lo, hi):
            combo = ""
            for k in range(span):
                if j + k >= len(tr_n):
                    break
                combo += tr_n[j + k]
                r = _ratio(e, combo)
                if r > best[0]:
                    best = (r, j, k + 1)
        r, j, sp = best
        if r < thresh and j >= 0:
            pass
        out.append({"index": i, "ratio": round(r, 3), "j": j, "span": sp})
        if r >= thresh:
            cursor = j + sp
    return out


# ════════════════════════════════════════════════════════════════════════
# 8. 렌더 후 검수 (postcheck)
# ════════════════════════════════════════════════════════════════════════
def compare_numbers_by_scene(exp_by_scene: list[list[dict]], heard_by_scene: list[str],
                             all_heard: list[dict]) -> dict:
    """장면별 숫자 대조 — 장면 안에서 먼저 맞추고, 남은 것만 전역 잔여와 견준다.

    · 장면 안에서 같은 값(단위 무관)이 들렸으면 일치.
    · 그 장면에서 못 찾았지만 다른 장면에서 같은 값이 들렸으면 'shifted'(경계 밀림) — 실패 아님.
    · 그래도 없으면 'missing'(누락·오독) — 실패.
    · 장면 안에서 남은 숫자는 'extra'. 같은 장면의 missing 과 2배 이상 차이면 자릿수 착오 후보.
    """
    global_pool = list(all_heard)
    missing, extra, shifted, off = [], [], [], []
    exp_total = matched = 0
    for si, exp_scene in enumerate(exp_by_scene):
        pool = extract_numbers(heard_by_scene[si] if si < len(heard_by_scene) else "")
        exp_total += len(exp_scene)
        for n in exp_scene:
            hit = next((p for p in pool if num_key(p["value"], p["bucket"]) == num_key(n["value"], n["bucket"])), None)
            if not hit:
                hit = next((p for p in pool if same_value(p["value"], n["value"])), None)
            if not hit:
                hit = next((p for p in pool if p.get("bucket") == n["bucket"]
                            and abs(p["value"] - n["value"]) <= max(1.0, n["value"] * 0.01)), None)
            if hit:
                pool.remove(hit)
                g = next((p for p in global_pool if same_value(p["value"], hit["value"])), None)
                if g:
                    global_pool.remove(g)
                matched += 1
                continue
            g = next((p for p in global_pool if same_value(p["value"], n["value"])), None)
            if g:                                # 다른 장면 구간에서 들림
                global_pool.remove(g)
                shifted.append({**n, "heard": g["raw"]})
                matched += 1
                continue
            # 같은 자릿수에서 한 글자만 다른 경우(6,100만 ↔ 6,200만)는 ASR 오독 후보 —
            # 편 자체를 FAIL 로 몰지 않고 경고로 남겨 사람이 한 번만 확인하게 한다.
            near = next((p for p in pool if p.get("bucket") == n["bucket"]
                         and 1.0 < max(p["value"], n["value"]) / max(1.0, min(p["value"], n["value"])) <= 1.2), None)
            if near:
                pool.remove(near)
                gn = next((p for p in global_pool if same_value(p["value"], near["value"])), None)
                if gn:
                    global_pool.remove(gn)
                off.append({**n, "heard": near["raw"], "heard_value": near["value"]})
                matched += 1
                continue
            missing.append(n)
        scene_no = si + 1
        scene_id = exp_scene[0].get("id") if exp_scene else str(scene_no)
        for p in pool:
            if p.get("unit") is None and p["value"] < 10:      # '한'·'두' 같은 수관형사 잡음
                continue
            cand = None
            for m in missing:                       # 같은 장면에서 사라진 숫자와만 짝을 본다
                if m.get("scene") != scene_no or m["bucket"] != p["bucket"]:
                    continue
                r = max(m["value"], p["value"]) / max(1.0, min(m["value"], p["value"]))
                if r >= 2:
                    cand = (m, r)
                    break
            extra.append({"scene": scene_no, "id": scene_id, "heard": p["raw"],
                          "value": p["value"],
                          "expected_guess": cand[0]["raw"] if cand else None,
                          "ratio": round(cand[1], 1) if cand else None})
    return {"expected": exp_total, "matched": matched, "missing": missing,
            "extra": extra, "shifted": shifted, "off": off}


def _scene_time_windows(scenes: list, matched: list, dur: float) -> list:
    """장면별 대략적 (시작, 끝) 초 — matched 문장의 시작 시각을 앵커로 채운다."""
    n = len(scenes)
    first = [None] * n
    for m in matched or []:
        try:
            i = int(m.get("scene")) - 1
        except (TypeError, ValueError):
            continue
        st = m.get("start")
        if 0 <= i < n and st is not None and (first[i] is None or st < first[i]):
            first[i] = float(st)
    known = [i for i in range(n) if first[i] is not None]
    wins = [0.0] * n
    for i in range(n):
        if first[i] is not None:
            wins[i] = first[i]
            continue
        prev = [k for k in known if k < i]
        nxt = [k for k in known if k > i]
        if prev and nxt:
            a, b = first[prev[-1]], first[nxt[0]]
            wins[i] = a + (b - a) * (i - prev[-1]) / max(1, nxt[0] - prev[-1])
        elif prev:
            wins[i] = first[prev[-1]] + 0.6 * (i - prev[-1])
        elif nxt:
            wins[i] = max(0.0, first[nxt[0]] - 0.6 * (nxt[0] - i))
        else:
            wins[i] = dur * i / max(1, n)
    spans = []
    for i in range(n):
        st = wins[i]
        en = wins[i + 1] if i + 1 < n and wins[i + 1] > st + 0.2 else dur
        spans.append((max(0.0, st - 0.25), min(dur, max(en, st + 0.8))))
    return spans


def _gemini_qa_ask(key: str, model: str, wav_b64: str, expected: str, lang: str = "ko") -> dict:
    """Gemini 오디오 입력으로 한 컷을 청취 판정 → {"ok":bool, "heard":str, "issues":[...]}."""
    prompt = (
        "너는 한국어 TTS 음성 검수자다. 아래 [의도한 대사] 를 TTS가 읽은 실제 오디오를 듣고 판정하라.\n"
        "- 실제 말 더듬음/반복 (예: \"이십이, 이십이, 이십이년\")\n"
        "- 숫자·단위 오독 (예: \"22년\" 을 \"스물두년\" 으로 읽음)\n"
        "- 대사 누락/잘림\n"
        "문제가 없으면 {\"ok\": true, \"heard\": \"들린 대사\", \"issues\": []} 만 JSON 으로 답하라.\n"
        "문제가 있으면 {\"ok\": false, \"heard\": \"들린 대사\", \"issues\": "
        "[{\"type\": \"stutter|misread|omission\", \"detail\": \"내용\"}]} 로 답하라.\n"
        "설명 없이 JSON 만 출력하라.\n\n[의도한 대사]\n" + (expected or "")
    )
    payload = {
        "contents": [{"parts": [
            {"text": prompt},
            {"inline_data": {"mime_type": "audio/wav", "data": wav_b64}},
        ]}],
        "generationConfig": {"temperature": 0},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": f"longform_qc/{VERSION}"})
    with urllib.request.urlopen(req, timeout=_llm_timeout(120.0)) as r:
        d = json.loads(r.read().decode("utf-8", "replace"))
    text = ""
    for c in d.get("candidates") or []:
        for p in (c.get("content") or {}).get("parts") or []:
            text += p.get("text") or ""
    text = text.strip()
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError(f"JSON 응답 아님: {text[:120]}")
    obj = json.loads(text[a:b + 1])
    return {"ok": bool(obj.get("ok", True)), "heard": str(obj.get("heard") or ""),
            "issues": obj.get("issues") if isinstance(obj.get("issues"), list) else []}


def audio_qa_gemini(job: dict, audio_path: str, dur: float, scenes: list, matched: list,
                    missing: list, num_missing: list, num_extra: list,
                    workdir: Path, max_scenes: int = 12) -> dict:
    """Gemini 2차 청취 판정 (2026-12-23 v2.2.2).

    모든 컷을 보내지 않는다 — ① Whisper 1차에서 불일치/미확인(LOW)이 뜬 컷 + ② 아라비아 숫자가
    들어간 컷만 선별해 최대 12컷(합쳐서 전송)까지 Gemini 에 보낸다.
    실패(오디오 오독·더듬음·누락)면 issues 로 돌려주고 postcheck 가 FAIL 을 낸다.
    API 한도/네트워크로 못 부르면 available=False → 호출부가 WARN(gemini_qa_unavailable) 처리.
    """
    out = {"available": False, "status": "WARN", "checked": 0, "issues": [], "note": "", "model": ""}
    n = len(scenes)
    if not n or not Path(audio_path).exists():
        out["note"] = "gemini_qa_unavailable: 오디오 없음"
        return out
    key = find_gemini_key()
    if not key:
        out["note"] = "gemini_qa_unavailable: Gemini 키 없음"
        return out
    # ── 선별: 1) Whisper 미확인 장면 2) 숫자 누락/불일치 장면 3) 숫자 포함 장면(아라비아)
    pri: list = []
    def _add(si):
        if si is not None and 1 <= si <= n and si not in pri:
            pri.append(si)
    for m in missing or []:
        try:
            _add(int(m.get("scene")))
        except (TypeError, ValueError):
            pass
    for m in (num_missing or []) + (num_extra or []):
        try:
            _add(int(m.get("scene")))
        except (TypeError, ValueError):
            pass
    digit_scenes = []
    for i, sc in enumerate(scenes):
        narr, _ = narration_of(sc, job)
        txt = subtitle_of(sc) + " " + narr
        if re.search(r"\d", txt):
            digit_scenes.append(i + 1)
    for si in digit_scenes:
        _add(si)
    picked = pri[:max_scenes]
    out["picked"] = picked
    if not picked:
        out.update({"available": True, "status": "PASS", "note": "의심 컷·숫자 컷 없음 — Gemini 2차 청취 생략"})
        return out
    spans = _scene_time_windows(scenes, matched, dur)
    # 2026-12-28 실측(여름): gemini-4-hydrogen·gemini-4-helium·gemini-3.8-flash 오디오 입력 200
    #   (구 gemini-helium·3.5-flash-lite 제거 · gemini-4-argon 은 404 'no longer available to new users')
    models = ["gemini-4-hydrogen", "gemini-4-helium", "gemini-3.8-flash"]
    if _QC_POSTCHECK_MODE == "fast":
        models = models[:1]          # v2.7.0 — fast 모드: 모델 1개만 시도(짧은 타임아웃·재시도 상한)
    ok_calls, errs = 0, []
    tmp_wav = Path(workdir) / "gemini_qa_scene.wav"
    _qa_start = time.time()
    _qa_budget = max(20.0, _llm_timeout(120.0) * (12 if _QC_POSTCHECK_MODE == "full" else 3))
    for si in picked:
        if ok_calls > 0 and (time.time() - _qa_start) > _qa_budget:
            errs.append(f"timeout_budget: {ok_calls}컷 후 중단({_qa_budget:.0f}s)")
            break
        sc = scenes[si - 1]
        sid = str(sc.get("id") or f"scene {si}")
        narr, _ = narration_of(sc, job)
        expected = narr or subtitle_of(sc)
        st, en = spans[si - 1]
        try:
            r = subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{st:.3f}", "-t", f"{max(0.5, en - st):.3f}",
                 "-i", audio_path, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(tmp_wav)],
                capture_output=True, text=True, timeout=120)
            if r.returncode != 0 or not tmp_wav.exists():
                errs.append(f"{sid}: 오디오 컷 실패")
                continue
            b64 = base64.b64encode(tmp_wav.read_bytes()).decode()
            got = None
            for mdl in models:
                try:
                    got = _gemini_qa_ask(key, mdl, b64, expected)
                    out["model"] = mdl
                    break
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{sid} {mdl}: {type(e).__name__}: {str(e)[:80]}")
            if got is None:
                continue
            ok_calls += 1
            out["checked"] = ok_calls
            if not got["ok"] or got["issues"]:
                for it in (got["issues"] or [{"type": "issue", "detail": ""}]):
                    if isinstance(it, str):
                        it = {"type": "issue", "detail": it}
                    if not isinstance(it, dict):
                        it = {"type": "issue", "detail": str(it)}
                    out["issues"].append({
                        "scene": si, "id": sid,
                        "type": str(it.get("type") or "issue"),
                        "reason": str(it.get("detail") or it.get("type") or "문제"),
                        "expected": expected[:120], "heard": got.get("heard") or "",
                    })
        except Exception as e:  # noqa: BLE001
            errs.append(f"{sid}: {type(e).__name__}: {str(e)[:80]}")
        finally:
            try:
                if tmp_wav.exists():
                    tmp_wav.unlink()
            except OSError:
                pass
    if ok_calls == 0:
        out["note"] = "gemini_qa_unavailable: " + (" | ".join(errs[-3:]) or "호출 실패")
        return out
    out["available"] = True
    out["status"] = "FAIL" if out["issues"] else "PASS"
    out["note"] = f"선별 {len(picked)}컷 중 {ok_calls}컷 청취"
    if errs:
        out["note"] += f" · 일부 호출 실패 {len(errs)}건"
    return out


VISUAL_QA_PROMPT = (
    "너는 『엑스의 고백』(정통 워잭 화풍) 롱폼 영상의 시각 결함 1차 스크리너다.\n"
    "첨부한 이미지는 렌더된 영상의 컷 시트다(입 패치 확대 크롭 · 대표 컷 그리드).\n"
    "아래 4가지 결함만 찾아라. 얼굴이 예쁘지 않은 것은 결함이 아니다 — 워잭 화풍은 투박한 게 정상이다.\n"
    "1) hand_count — 손·팔 개수 이상(팔 3개, 손 3개, 손가락이 붙거나 이상하게 많은 경우)\n"
    "2) mouth_patch — 입 패치가 얼굴에서 붕뜨거나 위치가 어긋남 / 입이 두 개로 보임\n"
    "3) face_dup — 한 컷에 같은 캐릭터 얼굴이 중복되거나 얼굴이 심하게 왜곡됨\n"
    "4) style — 순정만화·애니·매끈한 웹툰풍 이질감(굵고 투박한 워잭 선이 아닌 매끈한 선·반짝이는 눈)\n\n"
    "결함이 없으면 {\"issues\": []} 만 JSON 으로 답하라.\n"
    "결함이 있으면 {\"issues\": [{\"type\": \"hand_count|mouth_patch|face_dup|style\", "
    "\"severity\": \"fail|warn\", \"detail\": \"어느 컷인지 + 무엇이 보이는지\", "
    "\"scene\": \"S12\"}]} 로 답하라.\n"
    "설명 없이 JSON 만 출력하라.\n"
)


def visual_qa_gemini(images, job: dict | None = None, workdir: str | None = None,
                     models: list | None = None, max_images: int = 4,
                     keys: list | None = None, llm_timeout_s: float | None = None,
                     max_attempts: int | None = None) -> dict:
    """시각 결함 Gemini 비전 1차 스크리닝 (v2.3.0).

    images: [{"path": str, "label": "lipsync_qc"}, ...] — 최대 max_images 장(쿼터 보호).
    반환: {"available": bool, "status": "PASS|WARN|FAIL", "issues": [...], "checked": n,
           "model": "", "note": "", "images": [...], "strict": bool}
    · API 장애/키 없음 → status WARN, note "visual_qa_unavailable: ..." (조용한 PASS 금지!)
    · 결함 severity fail → job "strict_visual_qa": true 면 FAIL, 기본 WARN.
    """
    strict = bool(job.get("strict_visual_qa") is True) if isinstance(job, dict) else False
    out = {"available": False, "status": "WARN", "issues": [], "checked": 0, "model": "",
           "note": "", "images": [], "strict": strict, "kind": "visual_qa"}
    imgs = []
    for it in (images or [])[:max_images]:
        raw = it.get("path") if isinstance(it, dict) else it
        lbl = str(it.get("label") if isinstance(it, dict) else "") or "image"
        try:
            p = Path(str(raw or "")).expanduser()
        except Exception:  # noqa: BLE001
            continue
        if str(raw or "").strip() and p.exists() and p.is_file():
            imgs.append((p, lbl))
    out["images"] = [{"label": lbl, "path": str(p)} for p, lbl in imgs]
    if not imgs:
        out["note"] = "visual_qa_unavailable: 시각 QA 시트 없음"
        return out
    klist = keys if keys is not None else find_gemini_keys()
    if not klist:
        out["note"] = "visual_qa_unavailable: Gemini 키 없음"
        return out
    parts = [{"text": VISUAL_QA_PROMPT + "\n이미지 라벨: " + ", ".join(lbl for _, lbl in imgs)}]
    for p, lbl in imgs:
        try:
            b64 = base64.b64encode(p.read_bytes()).decode()
            mime = "image/jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "image/png"
        except Exception as e:  # noqa: BLE001
            out["note"] = f"visual_qa_unavailable: 이미지 읽기 실패 {p.name}: {e}"
            return out
        parts.append({"text": f"[{lbl}]"})
        parts.append({"inline_data": {"mime_type": mime, "data": b64}})
    payload = {"contents": [{"parts": parts}], "generationConfig": {"temperature": 0}}
    mdl_list = models or ["gemini-4-hydrogen", "gemini-4-helium", "gemini-3.8-flash"]
    errs = []
    got = None
    used_model = ""
    _vq_att = 0
    _vq_max_att = max(1, int(max_attempts)) if max_attempts else (2 if _QC_POSTCHECK_MODE == "fast" else 6)
    _vq_to = max(5.0, float(llm_timeout_s)) if llm_timeout_s else _llm_timeout(150.0)
    for model in mdl_list:
        if _vq_att >= _vq_max_att:
            break
        for ki, key in enumerate(klist[:3], 1):
            if _vq_att >= _vq_max_att:
                break
            _vq_att += 1
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json",
                                                  "User-Agent": f"longform_qc/{VERSION}"})
            try:
                with urllib.request.urlopen(req, timeout=_vq_to) as r:
                    d = json.loads(r.read().decode("utf-8", "replace"))
                txt = "".join(pt.get("text") or "" for c in (d.get("candidates") or [])
                              for pt in ((c.get("content") or {}).get("parts") or []))
                a, b = txt.find("{"), txt.rfind("}")
                if a < 0 or b <= a:
                    errs.append(f"{model}: JSON 응답 아님 {txt[:80]}")
                    break
                obj = json.loads(txt[a:b + 1])
                if isinstance(obj, dict):
                    got = obj
                    used_model = model
                break
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", "ignore")[:160]
                except Exception:  # noqa: BLE001
                    pass
                errs.append(f"{model}#{ki} HTTP {e.code} {body[:90]}")
                if e.code in (400, 404):
                    break
                continue
            except Exception as e:  # noqa: BLE001
                errs.append(f"{model}#{ki} {type(e).__name__}: {str(e)[:90]}")
                continue
        if got is not None:
            break
    if got is None:
        out["note"] = "visual_qa_unavailable: " + " | ".join(errs[-3:])[:400]
        return out
    issues = got.get("issues") if isinstance(got.get("issues"), list) else []
    clean = []
    for it in issues:
        if isinstance(it, str):
            it = {"type": "visual", "severity": "warn", "detail": it}
        if not isinstance(it, dict):
            continue
        sev = str(it.get("severity") or "warn").strip().lower()
        if sev in ("error", "critical", "high"):
            sev = "fail"
        if sev not in ("fail", "warn"):
            sev = "warn"
        clean.append({"type": str(it.get("type") or "visual"), "severity": sev,
                      "detail": str(it.get("detail") or ""), "scene": str(it.get("scene") or "")})
    obvious = any(i["severity"] == "fail" for i in clean)
    out.update({
        "available": True, "issues": clean, "checked": len(imgs), "model": used_model,
        "status": "FAIL" if (obvious and strict) else ("WARN" if clean else "PASS"),
        "note": (("시각 결함 " + str(len(clean)) + "건 — "
                  + "; ".join(f"{i['type']}: {i['detail'][:60]}" for i in clean[:4]))
                 if clean else f"이미지 {len(imgs)}장 확인 · 시각 결함 없음"),
    })
    return out


# ════════════════════════════════════════════════════════════════════════
# 8-0. v2.9.0 (E3/E4) — POSTCHECK_BACKEND 정식 옵션 · 오디오 PCM md5 판정 재사용
# ════════════════════════════════════════════════════════════════════════
POSTCHECK_BACKENDS = ("auto", "groq", "gemini", "faster-whisper")
POSTCHECK_CACHE_VERSION = 1
POSTCHECK_CACHE_TTL_DAYS_DEFAULT = 14.0
_PCM_MD5_RATE = 48000
_PCM_MD5_CH = 2


def resolve_postcheck_backend(backend: str | None = None, job: dict | None = None) -> str:
    """전사 백엔드 결정 — 명시 인자(≠auto) > env POSTCHECK_BACKEND > job['postcheck_backend'] > auto."""
    cands: list[str] = []
    b = str(backend or "").strip().lower()
    if b and b != "auto":
        cands.append(b)
    cands.append(str(os.environ.get("POSTCHECK_BACKEND", "") or "").strip().lower())
    if isinstance(job, dict):
        cands.append(str(job.get("postcheck_backend") or "").strip().lower())
    for c in cands:
        if c in POSTCHECK_BACKENDS:
            return c
        if c and c != "auto":
            print(f"  · [postcheck] 알 수 없는 backend '{c}' — auto 로 진행 (가능: {', '.join(POSTCHECK_BACKENDS)})", flush=True)
    return "auto"


def audio_pcm_md5(mp4: str) -> str:
    """MP4 오디오를 s16le 48kHz 스테레오 PCM 으로 디코드한 md5 (스트리밍).

    render_longform v1.15.6 POSTCHECK_REUSE_JSON 의 `audio_pcm_md5` 와 같은 규격(48k stereo s16le).
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg 없음")
    h = hashlib.md5()
    proc = subprocess.Popen(
        [ffmpeg, "-v", "error", "-i", str(mp4), "-map", "0:a:0", "-vn",
         "-f", "s16le", "-ar", str(_PCM_MD5_RATE), "-ac", str(_PCM_MD5_CH), "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        while True:
            buf = proc.stdout.read(1 << 20)
            if not buf:
                break
            h.update(buf)
    finally:
        try:
            proc.stdout.close()
        except Exception:  # noqa: BLE001
            pass
        proc.wait(timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg PCM 디코드 실패(rc={proc.returncode})")
    return h.hexdigest()


def _lipsync_sig_rows(sc: dict) -> dict:
    """v2.9.1 (2026-12-30) — postcheck 캐시 서명용 립싱크 재료(입·눈 패치·캐릭터 플래그).

    오디오 PCM 이 같아도 입 패치(parts)·깜빡임 상자(blink)·char 가 바뀌면 옛 판정
    (lipsync_gate 포함)을 재사용하면 안 된다 — EP21 v3→v4 에서 실제로 v3 판정이 그대로 복사됐다.
    """
    def _n4(x):
        try:
            return round(float(x), 4)
        except (TypeError, ValueError):
            return None
    parts = []
    for sp in _part_specs(sc):
        vs = []
        for v in _variant_list(sp):
            vs.append([str(v.get("src") or v.get("image") or ""),
                       _n4(v.get("from")), _n4(v.get("to"))])
        parts.append({"id": str(sp.get("id") or sp.get("name") or sp.get("tag") or ""),
                      "tag": str(sp.get("tag") or ""),
                      "geom": [sp.get(k) for k in ("x_ratio", "y_ratio", "w_ratio", "h_ratio",
                                                   "x", "y", "w", "h", "anchor")],
                      "closed_patch": sp.get("closed_patch"),
                      "dx": sp.get("dx"), "dy": sp.get("dy"),
                      "variants": vs})
    return {"char": str(sc.get("char") or ""), "char2": str(sc.get("char2") or ""),
            "side2": str(sc.get("side2") or ""),
            "characters": sc.get("characters") or None,
            "parts": parts,
            "blink": sc.get("blink"), "blink_box": sc.get("blink_box"),
            "mouth_open": sc.get("mouth_open"), "mouth_patch": sc.get("mouth_patch"),
            "mouth_patches": sc.get("mouth_patches"), "mouth_half": sc.get("mouth_half"),
            "eyes_closed": sc.get("eyes_closed"), "eye_patch": sc.get("eye_patch"),
            "closed_patch": sc.get("closed_patch")}


def script_signature(job: dict) -> str:
    """대본·립싱크 서명 — scenes 의 id/text/tts_text/voice/speaker 또는 입·눈 패치
    (parts · blink/blink_box · char · allow_static_mouth · 엔진 mouth_code/blink_code 실적)가
    바뀌면 postcheck 판정 재사용 무효 (v2.9.1).
    """
    rows = []
    for i, sc in enumerate((job or {}).get("scenes") or []):
        if not isinstance(sc, dict):
            continue
        rows.append([str(sc.get("id") or i + 1), str(sc.get("text") or ""),
                     str(sc.get("tts_text") or ""), str(sc.get("voice") or ""),
                     str(sc.get("speaker") or ""),
                     _lipsync_sig_rows(sc)])
    jb = job if isinstance(job, dict) else {}
    opt = jb.get("allow_static_mouth")
    eng = jb.get("_engine_lipsync") if isinstance(jb.get("_engine_lipsync"), dict) else {}
    eng_rows = {}
    for k in ("mouth_code", "blink_code", "blink_legacy", "blink_failed"):
        eng_rows[k] = sorted(str(r.get("scene") if isinstance(r, dict) else r)
                             for r in (eng.get(k) or []))
    payload = {"v": 2, "rows": rows,
               "allow_static_mouth": opt if isinstance(opt, (bool, list, tuple, dict)) else str(opt or ""),
               "blink_mode": str(jb.get("blink_mode") or ""),
               "engine_lipsync": eng_rows}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                                     sort_keys=True, default=str).encode("utf-8")).hexdigest()


def postcheck_cache_ttl_days() -> float:
    try:
        v = float(os.environ.get("POSTCHECK_CACHE_TTL_DAYS", "") or POSTCHECK_CACHE_TTL_DAYS_DEFAULT)
        return v if v > 0 else POSTCHECK_CACHE_TTL_DAYS_DEFAULT
    except (TypeError, ValueError):
        return POSTCHECK_CACHE_TTL_DAYS_DEFAULT


def _postcheck_cache_path(md5: str, cache_dir: Path | None = None) -> Path:
    d = Path(cache_dir) if cache_dir else postcheck_cache_dir()
    return d / f"pcm_{md5}.json"


def _postcheck_cache_get(md5: str, sig: str, lang: str, cache_dir: Path | None = None,
                         mode: str | None = None) -> dict | None:
    try:
        p = _postcheck_cache_path(md5, cache_dir)
        if not p.exists():
            return None
        rec = json.loads(p.read_text(encoding="utf-8"))
        if int(rec.get("v") or 0) != POSTCHECK_CACHE_VERSION:
            return None
        if str(rec.get("audio_pcm_md5") or "").strip().lower() != md5:
            return None
        if rec.get("script_sig") != sig or rec.get("lang") != lang:
            return None                      # 대본(text/tts_text)이 바뀌면 재사용 금지
        if mode and str(rec.get("postcheck_mode") or "") != str(mode):
            return None                      # 모드(skip-llm ↔ full)가 다르면 재사용 금지
        age_d = (time.time() - float(rec.get("created") or 0)) / 86400.0
        if age_d > postcheck_cache_ttl_days():
            return None                      # 만료
        rep = rec.get("report")
        return rep if isinstance(rep, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _postcheck_cache_put(md5: str, sig: str, lang: str, mode: str, rep: dict,
                         cache_dir: Path | None = None) -> str | None:
    try:
        d = Path(cache_dir) if cache_dir else postcheck_cache_dir()
        d.mkdir(parents=True, exist_ok=True)
        p = _postcheck_cache_path(md5, d)
        rec = {"v": POSTCHECK_CACHE_VERSION, "audio_pcm_md5": md5, "script_sig": sig,
               "lang": lang, "postcheck_mode": mode, "created": time.time(),
               "ttl_days": postcheck_cache_ttl_days(), "verdict": rep.get("verdict"),
               "backend": rep.get("backend"), "report": rep}
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
        return str(p)
    except Exception:  # noqa: BLE001
        return None


def postcheck(mp4: str, job: dict, backend: str = "auto", lang: str = "ko",
              chunk_seconds: int = 480, keep_audio: str | None = None,
              allow_extra: list[str] | None = None, make_540p: bool = True,
              preview540_name: str | None = None,
              postcheck_mode: str = "fast", llm_timeout_s: float | None = None,
              use_cache: bool = True) -> dict:
    global _QC_POSTCHECK_MODE, _QC_LLM_TIMEOUT_S, _QC_TIMINGS
    if not Path(mp4).exists():
        raise FileNotFoundError(mp4)
    t0 = time.time()
    _QC_POSTCHECK_MODE = str(postcheck_mode or "fast").strip().lower()
    if _QC_POSTCHECK_MODE not in ("fast", "full", "skip-llm"):
        _QC_POSTCHECK_MODE = "fast"
    try:
        _QC_LLM_TIMEOUT_S = float(llm_timeout_s) if llm_timeout_s not in (None, "") else (25.0 if _QC_POSTCHECK_MODE == "fast" else 120.0)
    except (TypeError, ValueError):
        _QC_LLM_TIMEOUT_S = 25.0 if _QC_POSTCHECK_MODE == "fast" else 120.0
    _QC_TIMINGS = {}
    _qc_stage(f"시작 — mode={_QC_POSTCHECK_MODE} · llm_timeout_s={_QC_LLM_TIMEOUT_S:g}")
    # ── v2.9.0 (E3) POSTCHECK_BACKEND 정식 편입 — env · job['postcheck_backend'] · 인자 ──
    backend = resolve_postcheck_backend(backend, job)
    _use_cache = (bool(use_cache)
                  and not _env_flag_off("POSTCHECK_CACHE")
                  and not (isinstance(job, dict) and job.get("postcheck_cache") is False)
                  and str(os.environ.get("POSTCHECK_FORCE_FRESH", "") or "").strip().lower()
                  not in ("1", "true", "yes", "on"))
    _pcm_md5 = ""
    _script_sig = script_signature(job)
    if _use_cache:
        try:
            _pcm_md5 = audio_pcm_md5(mp4)
            _cached = _postcheck_cache_get(_pcm_md5, _script_sig, lang, mode=_QC_POSTCHECK_MODE)
            if isinstance(_cached, dict) and _cached.get("verdict"):
                rep_r = dict(_cached)
                rep_r["file"] = str(mp4)
                rep_r["reuse"] = {"from": str(_postcheck_cache_path(_pcm_md5)),
                                  "audio_pcm_md5": _pcm_md5, "verdict": rep_r.get("verdict"),
                                  "backend": rep_r.get("backend"),
                                  "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
                rep_r["postcheck_backend"] = backend
                rep_r["postcheck_mode"] = _QC_POSTCHECK_MODE
                rep_r["elapsed_s"] = round(time.time() - t0, 2)
                _qc_stage(f"완료 — {rep_r.get('verdict')} (판정 캐시 재사용 · PCM md5 {_pcm_md5[:12]}…)")
                print(f"  · ♻ postcheck 판정 재사용 — 동일 오디오 PCM md5 {_pcm_md5[:12]}… · "
                      f"저장 판정 {rep_r.get('verdict')} ({rep_r.get('backend')})", flush=True)
                return rep_r
        except Exception as _e_pc:  # noqa: BLE001
            print(f"  · postcheck 캐시 조회 생략: {type(_e_pc).__name__}: {_e_pc}", flush=True)
    scenes = job.get("scenes") or []
    if keep_audio:
        kp = Path(keep_audio).expanduser()
        if kp.suffix.lower() in (".mp3", ".wav", ".m4a", ".aac"):
            audio, dur = extract_audio(mp4, str(kp))     # 파일 경로로 지정한 경우
            workdir = kp.parent
        else:                                            # 폴더로 지정한 경우
            kp.mkdir(parents=True, exist_ok=True)
            audio, dur = extract_audio(mp4, str(kp / "audio.wav"))     # v2.9.0: 16k WAV 정식
            workdir = kp
    else:
        audio, dur = extract_audio(mp4, None)
        workdir = Path(tempfile.mkdtemp(prefix="longform_qc_"))
    plan = plan_chunks(dur, chunk_seconds)
    parts = split_audio(audio, plan, workdir)
    _qc_stage(f"전사 중 (ASR) — {len(parts)}청크 · {dur:.1f}초")
    _t_asr = time.time()

    tr_sents: list[dict] = []
    used_backends: list[str] = []
    chunk_rows = []
    for (start, length), path in zip(plan, parts):
        asr = transcribe_chunk(path, backend, lang=lang, use_cache=_use_cache)
        used_backends.append(asr.get("_backend") or "?")
        segs = segments_to_sentences(asr)
        for s in segs:
            if s["start"] is not None:
                s["start"] += start
            if s["end"] is not None:
                s["end"] += start
        tr_sents.extend(segs)
        chunk_rows.append({"start": round(start, 2), "length": round(length, 2),
                           "sentences": len(segs), "backend": asr.get("_backend"),
                           "cached": bool(asr.get("_cached"))})
        if not keep_audio:
            try:
                Path(path).unlink()
            except OSError:
                pass
    tr_text = " ".join(s["text"] for s in tr_sents)
    _QC_TIMINGS["asr_s"] = round(time.time() - _t_asr, 1)
    _qc_stage(f"문장·숫자 대조 중 — 전사 {len(tr_sents)}문장")

    # ── 기대 문장(장면 순서) — 음성 원문 기준
    exp: list[dict] = []
    for i, sc in enumerate(scenes):
        narr, src = narration_of(sc, job)
        for sent in split_sentences(narr):
            exp.append({"scene": i + 1, "id": str(sc.get("id") or i + 1), "text": sent,
                        "source": src})
    exp_texts = [e["text"] for e in exp]
    tr_texts = [s["text"] for s in tr_sents]
    al = align_sentences(exp_texts, tr_texts)

    matched, missing = [], []
    covered: set[int] = set()
    for e, a in zip(exp, al):
        if a["ratio"] >= 0.55 and a["j"] >= 0:
            seg = tr_sents[a["j"]]
            matched.append({**e, "heard": seg["text"], "start": seg["start"], "ratio": a["ratio"]})
            for k in range(a["span"]):
                if a["j"] + k < len(tr_sents):
                    covered.add(a["j"] + k)
        else:
            missing.append({**e, "heard": tr_sents[a["j"]]["text"] if a["j"] >= 0 else "",
                            "start": tr_sents[a["j"]]["start"] if a["j"] >= 0 else None,
                            "ratio": a["ratio"]})

    # ── 장면별 요약
    scene_rows = []
    for i in range(len(scenes)):
        e_idxs = [k for k, e in enumerate(exp) if e["scene"] == i + 1]
        m_idxs = {k for k, m in enumerate(matched) if m["scene"] == i + 1}
        starts = [m["start"] for m in matched if m["scene"] == i + 1 and m["start"] is not None]
        scene_rows.append({
            "index": i + 1,
            "id": str(scenes[i].get("id") or i + 1),
            "sentences": len(e_idxs),
            "matched": len(m_idxs),
            "coverage": round(len(m_idxs) / len(e_idxs), 2) if e_idxs else 1.0,
            "start": min(starts) if starts else None,
            "end": max([m.get("start") or 0 for m in matched if m["scene"] == i + 1], default=None),
        })
    silent_scenes = [r for r in scene_rows if r["sentences"] and r["matched"] == 0]

    # ── 숫자 대조 (핵심) — 장면별로 본다.
    if lang == "ko":
        exp_by_scene = []
        for i, sc in enumerate(scenes):
            narr, _ = narration_of(sc, job)
            sid = str(sc.get("id") or i + 1)
            exp_by_scene.append([{**{k: v for k, v in n.items() if k != "start"},
                                  "scene": i + 1, "id": sid}
                                 for n in extract_numbers(to_digit_text(narr))])
        heard_by_scene = [" ".join(m.get("heard") or "" for m in matched if m["scene"] == i + 1)
                          for i in range(len(scenes))]
        heard_by_scene = [to_digit_text(t) for t in heard_by_scene]
        nres = compare_numbers_by_scene(exp_by_scene, heard_by_scene, extract_numbers(to_digit_text(tr_text)))
        num_missing, num_extra = nres["missing"], nres["extra"]
        num_shifted, num_off = nres["shifted"], nres["off"]
        exp_total, matched_total = nres["expected"], nres["matched"]
    else:
        num_missing, num_extra, num_shifted, num_off = [], [], [], []
        exp_total = matched_total = 0
    digit_mixups = [x for x in num_extra if x["ratio"] and x["ratio"] >= 9]
    # ── 키워드 커버리지
    def kw(t):
        words = re.findall(r"[가-힣]{2,}", t or "")
        return [w for w in words if w not in STOPWORDS]
    exp_kw = kw(" ".join(exp_texts)) if lang == "ko" else []
    tr_join = _norm_for_match(tr_text)
    missing_kw = sorted({w for w in exp_kw if _norm_for_match(w) not in tr_join})
    cov = 1.0 - (len(missing_kw) / len(set(exp_kw))) if exp_kw else 1.0

    # ── 대본에 없는 음성
    allow = [a for a in (allow_extra or []) if (a or "").strip()]
    extra_speech = []
    for j, s in enumerate(tr_sents):
        if j in covered:
            continue
        if any(_norm_for_match(a) in _norm_for_match(s["text"]) for a in allow):
            continue
        best = max((_ratio(_norm_for_match(s["text"]), _norm_for_match(e)) for e in exp_texts), default=0.0)
        if best < 0.5 and len(_norm_for_match(s["text"])) >= 5:
            extra_speech.append({"text": s["text"], "start": s["start"], "ratio": round(best, 3)})

    # ── 판정 (롱폼: 장면 다수 → 비율로 본다) — v2.7.0: 치명 결함만 FAIL, ASR 경미 오인식·짧은 컷 합침은 WARN ──
    failures, warnings = [], []
    issues: list[dict] = []

    def _add_issue(sev: str, typ: str, msg: str, **kw) -> None:
        (failures if sev == "FAIL" else warnings).append(msg)
        issues.append({"severity": sev, "type": typ, "message": msg, **kw})

    def _is_short_merge(m: dict) -> bool:
        """짧은 컷 첫머리 구절이 다음 문장과 합쳐져 비율 미달인지 — 18자 이하이거나 들린 문장에 포함."""
        def _n(s):
            return _norm_for_match(s or "")
        txt = _n(m.get("text"))
        if not txt:
            return False
        heard = _n(m.get("heard"))
        if heard and (txt in heard or heard in txt):
            return True
        if len(txt) <= 18:
            h_all = _n(tr_text)
            hd = txt[: max(4, len(txt) // 2)]
            if hd and hd in h_all:
                return True
        return False

    real_missing, short_merges = [], []
    for m in missing:
        (short_merges if _is_short_merge(m) else real_missing).append(m)
    miss_ratio = len(real_missing) / max(1, len(exp))
    # [FAIL] 자릿수 착오(값이 10배 이상 다르게 들림) — 치명 숫자 오류
    if digit_mixups:
        _add_issue("FAIL", "digit_mixup",
                   f"자릿수 착오 의심 {len(digit_mixups)}건 (예: "
                   + ", ".join(f"'{x['heard']}'↔'{x['expected_guess']}'" for x in digit_mixups[:3]) + ")",
                   items=[{k: x.get(k) for k in ("scene", "id", "heard", "expected_guess")} for x in digit_mixups[:10]])
    # [FAIL] 무음 장면 — 치명
    if silent_scenes:
        _add_issue("FAIL", "silent_scene",
                   f"음성이 확인되지 않은 장면 {len(silent_scenes)}개 "
                   f"(예: {', '.join(str(r['index']) for r in silent_scenes[:6])}번)",
                   ids=[r.get("id") for r in silent_scenes[:12]])
    # 숫자 미확인 — 단일/소수는 ASR 오인식 가능(WARN), 많으면 FAIL
    if num_missing:
        _nm_sev = "FAIL" if (len(num_missing) > 3 and len(num_missing) > 0.02 * max(1, exp_total or 1)) else "WARN"
        _add_issue(_nm_sev, "number_missing",
                   f"핵심 숫자 {len(num_missing)}개" + ("가 음성에서 다르게/누락" if _nm_sev == "FAIL" else " 미확인 — ASR 오인식 가능성"),
                   items=[{k: n.get(k) for k in ("scene", "id", "raw", "value", "unit")} for n in num_missing[:12]])
    if real_missing:
        if miss_ratio > 0.05:
            _add_issue("FAIL", "sentence_missing",
                       f"대본 {len(real_missing)}문장({miss_ratio * 100:.1f}%)이 음성에서 확인되지 않음",
                       items=[{k: m.get(k) for k in ("scene", "id", "text", "heard", "ratio")} for m in real_missing[:15]])
        else:
            _add_issue("WARN", "sentence_missing",
                       f"대본 {len(real_missing)}문장({miss_ratio * 100:.1f}%) 미확인 — 발음·속도 확인",
                       items=[{k: m.get(k) for k in ("scene", "id", "text", "heard", "ratio")} for m in real_missing[:15]])
    if short_merges:
        _add_issue("WARN", "short_merge",
                   f"짧은 컷 첫머리 구절 {len(short_merges)}건 합침 의심 — ASR 경계 오인식(경고)",
                   items=[{k: m.get(k) for k in ("scene", "id", "text", "heard", "ratio")} for m in short_merges[:15]])
    if extra_speech:
        _add_issue("WARN", "extra_speech",
                   f"대본에 없는 음성 {len(extra_speech)}문장(음성 혼입·군말·ASR 오인식 가능)",
                   items=extra_speech[:10])
    if num_extra and not digit_mixups:
        _add_issue("WARN", "number_extra", f"대본에 없는 숫자 {len(num_extra)}개(ASR 오인식일 수 있음)",
                   items=[{k: x.get(k) for k in ("scene", "heard", "expected_guess")} for x in num_extra[:10]])
    if num_shifted:
        _add_issue("WARN", "number_shifted", f"숫자 {len(num_shifted)}개가 다른 장면에서 들림(자막·음성 경계 밀림)")
    if num_off:
        _add_issue("WARN", "number_off",
                   "숫자 " + ", ".join(f"'{x['raw']}'→'{x['heard']}'" for x in num_off[:3])
                   + f" {len(num_off)}건 — 한 글자 차이(ASR 오독 가능성)")

    # ── v2.0.0 강제 규칙 재확인 (렌더 단계에서도 같은 규칙) — 규칙 위반은 FAIL 유지
    v2 = enforce_v2(job, images=False, audio=True, mp4=str(mp4), tail_noise=False)
    for e in v2["errors"]:
        _add_issue("FAIL", "rule_v2", f"[규칙] {e.get('message', '')}", field=e.get("field"))

    # ── v2.5.0 (2026-12-24) 오디오 끝부분 치직/클리핑·하드컷 — 렌더 엔진 리포트가 있으면 우선
    #    (auto_trim 모드에서 qc_job 의 audio 경로를 비워도 엔진이 넘긴 원본 실측을 그대로 쓴다)
    tn = job.get("_tail_noise_engine") if isinstance(job.get("_tail_noise_engine"), dict) else None
    if not tn:
        tn = check_audio_tail_noise(job)
    if tn.get("status") == "FAIL":
        _tn_ids = [str(d.get("field") or d.get("id") or "?") for d in (tn.get("detected") or [])]
        _add_issue("FAIL", "tail_noise", f"오디오 끝부분 치직/클리핑 노이즈 {len(_tn_ids)}컷 "
                   f"({', '.join(_tn_ids[:12])}{'…' if len(_tn_ids) > 12 else ''})", ids=_tn_ids[:24])
    elif tn.get("status") == "WARN":
        _add_issue("WARN", "tail_hard_cut", f"오디오 끝 하드컷 {len(tn.get('hard_cuts') or [])}컷 — 페이드아웃 없는 절단 확인")
    if tn.get("counts", {}).get("checked"):
        print(f"  · 오디오 끝부분 노이즈: 치직/클리핑 {tn['counts'].get('detected', 0)}컷 · "
              f"하드컷 {tn['counts'].get('hard_cut', 0)}컷 / {tn['counts'].get('checked', 0)}컷", flush=True)

    # ── v2.8.0 (2026-12-30) — 3대 재발방지 게이트 (postcheck) ─────────────
    #   ① 경계 클릭(엔진 조립 후 실측 _audio_edge_engine 우선 · 남은 클릭은 FAIL) + 화자별 활성 RMS 편차
    #   ② Gate 3 립싱크·눈 깜빡임 누락 (엔진 mouth_code·blink_code 실적 _engine_lipsync 포함)
    _ae_eng = job.get("_audio_edge_engine") if isinstance(job.get("_audio_edge_engine"), dict) else None
    ae = check_audio_edge_clicks(job, strict=bool(job.get("strict_edge_click") is True), engine=_ae_eng)
    for _e in (ae.get("errors") or []):
        _add_issue("FAIL", _e.get("type") or "audio_edge_click", _e.get("message", ""), field=_e.get("field"))
    for _w in (ae.get("warnings") or []):
        _add_issue("WARN", _w.get("type") or "audio_edge_warn", _w.get("message", ""), field=_w.get("field"))
    if (ae.get("counts") or {}).get("checked"):
        print(f"  · 오디오 경계 클릭: {ae.get('status')} — {ae['counts'].get('checked', 0)}컷 · 클릭 {ae['counts'].get('click', 0)}컷 · "
              f"경고 {ae['counts'].get('warn', 0)}컷 (source={ae.get('source', 'wav')})", flush=True)
    _cl_eng = job.get("_cast_loudness_engine") if isinstance(job.get("_cast_loudness_engine"), dict) else None
    cl = check_cast_loudness(job, engine=_cl_eng)
    for _e in (cl.get("errors") or []):
        _add_issue("FAIL", _e.get("type") or "cast_loudness", _e.get("message", ""), field=_e.get("field"))
    for _w in (cl.get("warnings") or []):
        _add_issue("WARN", _w.get("type") or "cast_loudness_warn", _w.get("message", ""), field=_w.get("field"))
    if (cl.get("counts") or {}).get("checked"):
        print(f"  · 화자별 활성 RMS 편차: {cl.get('status')} — {cl['counts'].get('checked', 0)}컷 · "
              f"편차 {cl['counts'].get('deviations', 0)}그룹 · 주인공·내레이션 {cl['counts'].get('main_db', '?')} dBFS", flush=True)
    _ls_eng = job.get("_engine_lipsync") if isinstance(job.get("_engine_lipsync"), dict) else None
    ls = check_lipsync_gate(job, engine=_ls_eng)
    for _e in (ls.get("errors") or []):
        _add_issue("FAIL", _e.get("type") or "lipsync_missing", _e.get("message", ""),
                   field=_e.get("field"), ids=_e.get("ids"))
    for _w in (ls.get("warnings") or []):
        _add_issue("WARN", _w.get("type") or "lipsync_partial", _w.get("message", ""),
                   field=_w.get("field"), ids=_w.get("ids"))
    if ls.get("status") not in (None, "SKIP"):
        print(f"  · Gate 3 립싱크·눈: {ls.get('status')} — char:none 대사 컷 {ls['counts'].get('dialogue_none', 0)}컷 · "
              f"입 {ls['counts'].get('mouth', 0)} · 눈 {ls['counts'].get('eyes', 0)} · 누락 {ls['counts'].get('missing', 0)}", flush=True)

    # ── v2.7.0 음성 경계 끝단 RMS · 다음 컷 번짐 검사 (기본 WARN · strict_voice_boundary → FAIL)
    _qc_stage("음성 경계·피크·해시 검산 중")
    vb: dict = {"status": "SKIP", "warnings": [], "errors": [], "counts": {}}
    try:
        _vb_strict = job.get("strict_voice_boundary") is True
        vb = check_voice_boundary(job, strict=_vb_strict)
        for _v in (vb.get("errors") or []):
            _add_issue("FAIL", _v.get("type") or "voice_boundary", _v.get("message", ""), field=_v.get("field"))
        for _v in (vb.get("warnings") or []):
            _add_issue("WARN", _v.get("type") or "voice_boundary", _v.get("message", ""), field=_v.get("field"))
        if (vb.get("counts") or {}).get("checked"):
            print(f"  · 음성 경계: {vb['counts'].get('checked', 0)}컷 · 끝단 RMS 높음 {vb['counts'].get('tail_high', 0)} · "
                  f"번짐 의심 {vb['counts'].get('bleed', 0)}", flush=True)
    except Exception as _e_vb:  # noqa: BLE001
        vb = {"status": "SKIP", "warnings": [], "errors": [], "counts": {},
              "note": f"{type(_e_vb).__name__}: {_e_vb}"}

    # ── v2.7.0 치명 결함: 피크(TP) 초과 · 해시 불일치 (엔진 실측 재료)
    _peak_tp = None
    _eld = job.get("_engine_loudness") if isinstance(job.get("_engine_loudness"), dict) else None
    if _eld and _eld.get("input_tp") not in (None, ""):
        try:
            _peak_tp = float(_eld.get("input_tp"))
        except (TypeError, ValueError):
            _peak_tp = None
    if _peak_tp is not None and _peak_tp > -1.0 + 1e-6:
        _add_issue("FAIL", "peak_exceed", f"트루피크 초과 — TP {_peak_tp:.2f} dBTP > -1.0 dBTP (치명)", tp=_peak_tp)
    elif _peak_tp is not None and _peak_tp > -1.5 + 1e-6:
        _add_issue("WARN", "peak_near", f"트루피크 경계값 — TP {_peak_tp:.2f} dBTP (> -1.5 · 기준 ≤ -1.0)", tp=_peak_tp)
    _ehl = job.get("_engine_hash_lock") if isinstance(job.get("_engine_hash_lock"), dict) else None
    if _ehl:
        _hl_errs = list(_ehl.get("errors") or []) + list((_ehl.get("post_synth") or {}).get("errors") or [])
        if _hl_errs:
            _add_issue("FAIL", "hash_mismatch", f"tts_text SHA256 잠금 불일치 {len(_hl_errs)}건 (치명)",
                       items=_hl_errs[:10])

    # 4) report 파일명에 job 이름을 붙여 같은 MP4 이름끼리 덮어쓰지 않게 한다
    if cov < 0.9:
        _add_issue("WARN", "keyword_coverage", f"키워드 커버리지 {cov * 100:.0f}%")

    # ── Gemini 2차 청취 판정 (2026-12-23 v2.2.2) — 의심 컷·숫자 컷만 선별(최대 12컷) ──
    gqa: dict = {"available": False, "status": "WARN", "checked": 0, "issues": [], "note": ""}
    _t_ga = time.time()
    if _QC_POSTCHECK_MODE == "skip-llm":
        gqa = {"available": False, "status": "SKIP", "checked": 0, "issues": [],
               "note": "postcheck_mode=skip-llm — Gemini 2차 청취 생략"}
        print("  · Gemini 2차 청취: SKIP (postcheck_mode=skip-llm)", flush=True)
    else:
        _qc_stage("Gemini 2차 청취 중")
        try:
            # 1청크(짧은 영상)면 Whisper 루프가 audio 파일을 지워 버려서 다시 뽑아서 넘긴다
            if not Path(audio).exists():
                audio, _dur2 = extract_audio(mp4, str(Path(workdir) / "gemini_qa_audio.wav"))
            gqa = audio_qa_gemini(job, audio, dur, scenes, matched, missing,
                                  num_missing, num_extra, workdir)
        except Exception as e:  # noqa: BLE001
            gqa = {"available": False, "status": "WARN", "checked": 0, "issues": [],
                   "note": f"gemini_qa_unavailable: {type(e).__name__}: {str(e)[:120]}"}
        if gqa.get("issues"):
            _gq = gqa["issues"]
            _gq_sev = "FAIL" if (len(_gq) > 2 or job.get("strict_audio_qa") is True) else "WARN"
            _add_issue(_gq_sev, "gemini_audio_qa",
                       f"Gemini 2차 청취 — 말 더듬음/오독/누락 의심 {len(_gq)}건 "
                       f"(예: {_gq[0].get('id')} — {_gq[0].get('reason')})", items=_gq[:12])
        if not gqa.get("available") and gqa.get("status") != "SKIP":
            _add_issue("WARN", "gemini_qa_unavailable",
                       f"gemini_qa_unavailable — Gemini 2차 청취 판정을 못 했습니다 ({gqa.get('note', '')[:160]})")
        elif gqa.get("issues"):
            warnings.append("Gemini 2차 청취가 문제를 들었습니다 — qc_report.json 확인")
        print(f"  · Gemini 2차 청취: {gqa.get('status')} · {gqa.get('note', '')}", flush=True)
    _QC_TIMINGS["gemini_audio_s"] = round(time.time() - _t_ga, 1)
    _QC_TIMINGS["total_s"] = round(time.time() - t0, 1)

    verdict = "FAIL" if failures else ("WARN" if warnings else "PASS")
    _qc_stage(f"완료 — {verdict}")
    # ── 검수용 540p 저용량 MP4 — PASS/WARN 직후에만 만든다(FAIL 이면 전달할 것이 없다)
    prev540 = ""
    if make_540p and job.get("preview540", True) is not False:
        if verdict == "FAIL":
            print("  · 검수용 540p 생략 — postcheck FAIL(완성본으로 내보내지 않는다)", flush=True)
        else:
            prev540 = make_review_540p(str(mp4), preview540_name) or ""
    # v2.7.0 (2026-12-29) — 한눈에 읽는 요약 JSON: 어느 컷·문장·숫자가 어긋났는지 바로 보인다
    _first = next((it for it in issues if it.get("severity") == "FAIL"), issues[0] if issues else None)
    _short_ids = {id(x) for x in short_merges}
    _summary = {
        "verdict": verdict,
        "postcheck_mode": _QC_POSTCHECK_MODE,
        "fatal_count": len(failures), "warn_count": len(warnings),
        "fatal": failures[:20], "warnings": warnings[:30],
        "issues": issues[:60],
        "first_mismatch": _first,
        "mismatch_cuts": [{"id": m.get("id"), "scene": m.get("scene"), "text": m.get("text"),
                           "heard": m.get("heard"), "ratio": m.get("ratio"),
                           "kind": ("short_merge" if id(m) in _short_ids else "missing")}
                          for m in (missing[:20])],
        "number_mismatches": [{"id": x.get("id"), "scene": x.get("scene"), "raw": x.get("raw")}
                              for x in (num_missing[:10] + num_extra[:10])],
        "stage": _QC_STAGE,
        "timings": dict(_QC_TIMINGS),
    }
    try:
        _tc_first_pad = max(0.0, min(0.25, float(job.get("first_cut_pad_ms") or 0) / 1000.0))
    except (TypeError, ValueError):
        _tc_first_pad = 0.0
    _tc_tail = job.get("scene_gap")
    try:
        _tc_tail = float(_tc_tail) if _tc_tail not in (None, "") else RULE_SCENE_TAIL
    except (TypeError, ValueError):
        _tc_tail = RULE_SCENE_TAIL
    _rep_final = {
        "tool": "longform_qc",
        "version": VERSION,
        "kind": "postcheck",
        "verdict": verdict,
        "postcheck_mode": _QC_POSTCHECK_MODE,
        "llm_timeout_s": _QC_LLM_TIMEOUT_S,
        "stage": _QC_STAGE,
        "timings": dict(_QC_TIMINGS),
        "issues": issues,
        "summary": _summary,
        "voice_boundary": vb,
        "time_constants": {"scene_lead_s": RULE_SCENE_LEAD,
                           "lead_counted_s": round(RULE_SCENE_LEAD * max(0, len(scenes) - 1), 3),
                           "scene_tail_s": _tc_tail, "first_cut_pad_s": _tc_first_pad,
                           "end_tail_s": float(job.get("end_tail_s", 2.0) or 2.0) if str(job.get("end_tail_s", 2.0)).replace(".", "", 1).isdigit() else 2.0,
                           "scene_count": len(scenes)},
        "guide": guide_snapshot(),
        "file": str(mp4),
        "preview540": prev540,
        "job": job.get("_source", ""),
        "title": job.get("title", ""),
        "duration": round(dur, 2),
        "chunks": chunk_rows,
        "backend": ", ".join(sorted(set(used_backends))),
        "postcheck_backend": backend,
        "audio_pcm_md5": _pcm_md5,
        "elapsed_s": round(time.time() - t0, 1),
        "scenes": scene_rows,
        "sentences": {"expected": len(exp), "matched": len(matched),
                      "missing_ratio": round(miss_ratio, 3), "missing": missing,
                      "short_merges": short_merges, "real_missing": len(real_missing)},
        "numbers": {"expected": exp_total, "matched": matched_total,
                    "missing": num_missing, "extra": num_extra, "shifted": num_shifted,
                    "off": num_off},
        "keywords": {"coverage": round(cov, 3), "missing": missing_kw[:40]},
        "extra_speech": extra_speech,
        "rules_v2": v2["checks"],
        "rules_v2_errors": v2["errors"],
        "gemini_audio_qa": gqa,
        "tail_noise": tn,
        # v2.8.0 (2026-12-30) — 3대 재발방지 게이트
        "audio_edge": ae,
        "cast_loudness": cl,
        "lipsync_gate": ls,
        "failures": failures,
        "warnings": warnings,
        "transcript": tr_text,
        "matched": matched,
    }
    if _use_cache and _pcm_md5:
        try:
            _cp = _postcheck_cache_put(_pcm_md5, _script_sig, lang, _QC_POSTCHECK_MODE, _rep_final)
            if _cp:
                print(f"  · postcheck 판정 캐시 저장 — {Path(_cp).name}", flush=True)
        except Exception as _e_put:  # noqa: BLE001
            print(f"  · postcheck 캐시 저장 생략: {type(_e_put).__name__}: {_e_put}", flush=True)
    return _rep_final


def make_review_540p(mp4: str, out_name: str | None = None) -> str | None:
    """지침서 5-3 규격 검수용 저용량 MP4 — 960×540 · 48kHz 스테레오 · aac 96k.

    postcheck 가 PASS/WARN 으로 끝난 직후 자동으로 만든다(FAIL 이면 만들지 않는다).
    기본 파일명은 지침서 문구 그대로 `longform_qc_540p.mp4`.
    """
    src = Path(mp4)
    if not src.exists():
        return None
    dst = src.with_name(out_name or "longform_qc_540p.mp4")
    if src.resolve() == dst.resolve():
        return str(dst)
    if not shutil.which("ffmpeg"):
        print("  · ffmpeg 없음 — 검수용 540p 생략", flush=True)
        return None
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src),
           "-vf", "scale=960:540:flags=lanczos", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "26", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-aac_coder", "fast", "-b:a", "96k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", str(dst)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except Exception as e:  # noqa: BLE001
        print(f"  · 검수용 540p 생성 오류: {type(e).__name__}: {e}", flush=True)
        return None
    if r.returncode == 0 and dst.exists() and dst.stat().st_size > 10000:
        print(f"  · 검수용 540p 저용량 MP4 생성 — {dst.name} "
              f"({dst.stat().st_size / 1048576:.1f}MB · 960×540·48kHz 스테레오)", flush=True)
        return str(dst)
    print(f"  · 검수용 540p 생성 실패(rc={r.returncode}): {(r.stderr or '').strip()[-160:]}", flush=True)
    return None


def print_postcheck(rep: dict) -> None:
    icon = {"PASS": "✅ PASS", "WARN": "⚠️ WARN", "FAIL": "❌ FAIL"}[rep["verdict"]]
    print(f"[longform postcheck] {icon} — {Path(rep['file']).name} "
          f"({rep['duration']:.1f}초 · 청크 {len(rep['chunks'])}개 · {rep['backend']} · {rep['elapsed_s']}초)")
    s, n = rep["sentences"], rep["numbers"]
    print(f"  장면 {len(rep['scenes'])}개 · 문장 {s['matched']}/{s['expected']} 일치"
          f"(미확인 {s['missing_ratio'] * 100:.1f}%) · 핵심 숫자 {n['matched']}/{n['expected']} · "
          f"키워드 {rep['keywords']['coverage'] * 100:.0f}%")
    _sum = rep.get("summary") or {}
    if _sum:
        print(f"  요약: FAIL {_sum.get('fatal_count', 0)} · WARN {_sum.get('warn_count', 0)} · "
              f"mode={_sum.get('postcheck_mode', '')} · timings={(rep.get('timings') or {})}")
        _fm = _sum.get("first_mismatch")
        if _fm:
            print(f"  첫 불일치: [{_fm.get('severity')}] {_fm.get('type')} — {str(_fm.get('message', ''))[:160]}")
    for f in rep["failures"]:
        print(f"  ❌ {f}")
    _short_ids = {id(x) for x in (s.get("short_merges") or [])}
    for m in s["missing"][:20]:
        _ico = "⚠️ 합침·오인식 의심" if id(m) in _short_ids else "❌ 문장 미확인"
        print(f"  {_ico} [{m['id']} · {fmt_ts(m.get('start'))}] (유사도 {m['ratio']:.2f})")
        print(f"     대본: {m['text']}")
        print(f"     음성: {m.get('heard', '')}")
    if len(s["missing"]) > 20:
        print(f"  … 미확인 문장 {len(s['missing']) - 20}개 더 (--json 으로 전체 확인)")
    for m in n["missing"][:20]:
        print(f"  ❌ [{m.get('id', '-')}] 숫자 누락/오독: 대본 '{m['raw']}' "
              f"({_fmt_num(m['value'])}{m['unit'] or ''})")
    for e in n["extra"][:12]:
        if e.get("expected_guess"):
            print(f"  ❌ 숫자 불일치 의심: 음성 '{e['heard']}' ↔ 대본 '{e['expected_guess']}' ({e['ratio']}배)")
        else:
            print(f"  ⚠️ 대본에 없는 숫자: 음성 '{e['heard']}'")
    for w in rep["warnings"]:
        print(f"  ⚠️ {w}")
    for x in rep["extra_speech"][:3]:
        print(f"  ⚠️ 음성 혼입 의심 [{fmt_ts(x.get('start'))}] {x['text']}")
    if len(rep["extra_speech"]) > 3:
        print(f"  ⚠️ … 음성 혼입 의심 {len(rep['extra_speech']) - 3}문장 더")
    low = [r for r in rep["scenes"] if r["coverage"] < 0.6 and r["sentences"]]
    if low:
        print(f"  · 대본 대비 음성 확인이 낮은 장면: "
              + ", ".join(f"{r['index']}번({int(r['coverage'] * 100)}%)" for r in low[:10]))


def slug(name: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣._-]+", "_", name)[:80]


def save_report(rep: dict, out: str | None, src: str) -> str:
    if out:
        p = Path(out)
    else:
        d = QC_DIR.parent / "reports/qc"
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"longform-{slug(Path(src).stem if src else 'report')}-{rep['kind']}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(p)


# ════════════════════════════════════════════════════════════════════════
# 9. 자체 점검
# ════════════════════════════════════════════════════════════════════════
TTS_CASES = [
    ("1,500만 원", "천오백만 원"),
    ("1,500만", "천오백만"),
    ("593만 7,000원", "오백구십삼만 칠천 원"),
    ("1억 2,000만 원", "일억 이천만 원"),
    ("2억 4,000만 원", "이억 사천만 원"),
    ("1,200명", "천이백 명"),
    ("65세", "예순다섯 세"),
    ("38세", "서른여덟 세"),
    ("70%", "칠십 퍼센트"),
    ("3,000~6,000달러", "삼천에서 육천 달러"),
    ("1,200만↑", "천이백만 이상"),
    ("12월 6일", "십이 월 육 일"),
]

NUM_CASES = [
    ("1,500만 원", 15000000, "money"),
    ("천오백", 1500, "none"),
    ("이억 사천만 원", 240000000, "money"),
    ("2억 4,000만 원", 240000000, "money"),
    ("1,500만", 15000000, "none"),
    ("이 점 육 퍼센트", 2.6, "percent"),
    ("시월", 10, "time"),
    ("삼 점 오 퍼센트", 3.5, "percent"),
    ("백십팔만 원", 1180000, "money"),
    ("예순다섯 살", 65, "count"),
]

NUM_MIXUP_CASES = [
    # (자막, 나레이션, 기대: 자릿수 착오 검출 여부)
    ("보증금 1,500만 원이나 올랐다", "보증금 천오백 원이나 올랐다", True),
    ("보증금 1,500만 원이나 올랐다", "보증금 천오백만 원이나 올랐다", False),
    ("월 매출 2억 4,000만 원", "월 매출 이억 사천만 원", False),
    ("직원 38명", "직원 서른여덟 명", False),
    ("직원 38명", "직원 삼백팔십 명", True),
]


def sample_job(n: int = 60) -> dict:
    """50~60장면 롱폼 샘플 — 장면마다 숫자·화자·자막 길이가 다른 실제 형태.

    짝수 장면은 사람이 쓴 tts_text(한글 수사), 홀수 장면은 tts_text 없이 엔진 변환을 쓴다.
    """
    scenes = []
    for i in range(n):
        r = i // 10                       # 10장면마다 값이 바뀐다 → 대본 중복 없음
        y = 2019 + r
        m1 = f"{2 + r}억 {(4 + r) * 1000:,}만 원"
        m2 = f"{1500 + r * 100:,}만 원"
        m3 = f"{320 + r * 10:,}만 원"
        m4 = f"{90 + r * 5:,}만 원"
        m5 = f"{2 + r}억 {(1 + r) * 1000:,}만 원"
        pct = f"{3.5 + r * 0.4:.1f}%"
        age = 38 + r
        cnt = 3 + r
        cnt2 = 12 + r
        mon = 1 + r * 2
        day = 15 + r
        tmpl = [
            (f"{y}년 봄, 전세 만기가 다가왔습니다.", ""),
            (f"제게 남은 전 재산은 {m1}뿐이었습니다.", ""),
            (f"집주인이 보증금 {m2}을 더 올리라 했습니다.", "아내"),
            (f"월급 {m3}에서 {m4}씩 모았습니다.", ""),
            (f"은행 금리는 {pct}라고 했습니다.", "은행원"),
            (f"그때 제 나이는 {age}세였습니다.", ""),
            (f"직장 동료 {cnt}명이 모두 집을 샀습니다.", ""),
            (f"계약서에 적힌 숫자는 {m5}였습니다.", ""),
            (f"하루에 {cnt2}통의 전화가 왔습니다.", ""),
            (f"그날 밤 {mon}월 {day}일, 저는 서류를 다시 폈습니다.", ""),
        ][i % 10]
        text, sp = tmpl
        scenes.append({
            "id": f"S{i + 1:02d}",
            "text": text,
            "tts_text": text_to_tts(text) if i % 2 == 0 else None,
            "speaker": sp,
            "voice": "ko-KR-Chirp3-HD-Algenib" if not sp else "gemini:gemini-3.8-flash-tts:Aoede",
            "speed": "1.1",
            "image": f"ai:scene {i + 1}",
            "seconds": 6.0,
            "expression": "base",
            "kenburns": ["in", "right", "out", "left"][i % 4],
        })
        if scenes[-1]["tts_text"] is None:
            scenes[-1].pop("tts_text")
    return {"resolution": "720p", "fps": 20, "title": "1,500만 원 보증금과 2억 4,000만 원의 꿈",
            "voice": "ko-KR-Chirp3-HD-Algenib", "speed": 1.1, "subtitle": True,
            "auto_tts_numbers": True, "sub_style": "underline", "highlight_numbers": True,
            "speaker_color": "#8A3E4A", "end_tail_s": 2.0, "scenes": scenes}


def selftest_v28(check) -> None:
    """2026-12-30 v2.8.0 회귀 — 3대 재발방지 엔진 게이트.

    ① 경계 클릭 게이트 + 엔진 보정(concat_wavs) 후 클릭 0건 · 화자별 활성 RMS 편차
    ② Gate 3 립싱크·눈 누락 FAIL / allow_static_mouth → WARN / 패치·엔진 코드 있으면 PASS
    ③ 다인 컷 비율 메타 누락 WARN / 등록 기준 충돌 WARN / 정합 PASS
    """
    import array as _array
    import struct as _struct
    import wave as _wave

    tmpd = Path(tempfile.mkdtemp(prefix="qc_v28_"))
    rate = 24000

    def wr(path: Path, vals) -> None:
        with _wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(rate)
            wf.writeframes(b"".join(
                _struct.pack("<h", max(-32768, min(32767, int(round(v * 32767)))))
                for v in vals))

    def tone_wav(name: str, amp: float, dur: float = 0.8, f: float = 220.0) -> Path:
        p = tmpd / name
        wr(p, [amp * math.sin(2 * math.pi * f * i / rate) for i in range(int(dur * rate))]
           + [0.0] * int(0.05 * rate))
        return p

    # ── ① 경계 클릭 주입 WAV: 0 → 0.30 계단 시작 + 파형 끝을 0.052 로 뚝 끊음(EP21 모양)
    n = int(0.35 * rate)
    click_vals = [0.0, 0.0, 0.0, 0.30] + [0.30 * math.sin(2 * math.pi * 220.0 * i / rate) for i in range(n)]
    click_vals[-1] = 0.052
    click_wav = tmpd / "S_click.wav"
    wr(click_wav, click_vals)
    m = edge_click_metrics(click_wav)
    check(bool(m and m["status"] == "FAIL" and m["end_abs"] >= 0.05 and m["first_jump"] >= 0.12),
          "① 클릭·하드컷 주입 WAV → 게이트 FAIL 탐지(first_jump·end_abs)",
          f"status={m['status'] if m else None} first_jump={m['first_jump'] if m else '?'} "
          f"end_abs={m['end_abs'] if m else '?'}")
    jclick = normalize_job({"title": "경계 시험", "resolution": "720p", "fps": 24,
                            "sub_style": "underline", "highlight_numbers": True,
                            "speaker_color": RULE_SPEAKER_COLOR, "audio": [str(click_wav)],
                            "scenes": [{"id": "S01", "text": "첫 장면입니다.", "seconds": 0.5}]})
    rcl = check_audio_edge_clicks(jclick)
    check(rcl["status"] == "WARN" and any(w["type"] == "audio_edge_raw" for w in rcl["warnings"])
          and rcl["counts"]["click"] >= 1,
          "① 원본 WAV 경계 클릭 → precheck 게이트 탐지(클릭급 1컷)",
          f"status={rcl['status']} click={rcl['counts']['click']} warn={rcl['counts']['warn']}")
    rcl_s = check_audio_edge_clicks(jclick, strict=True)
    check(rcl_s["status"] == "FAIL" and bool(rcl_s["errors"]),
          "① strict_edge_click → FAIL 승격", f"status={rcl_s['status']}")
    dc_wav = tmpd / "S_dc.wav"
    wr(dc_wav, [0.05 + 0.20 * math.sin(2 * math.pi * 200.0 * i / rate) for i in range(int(0.2 * rate))])
    dm = edge_click_metrics(dc_wav)
    check(bool(dm and dm.get("dc_offset", 0.0) >= 0.04),
          "① DC 0.05 주입 WAV → dc_offset 검출", f"dc_offset={dm.get('dc_offset') if dm else None}")
    try:
        if str(QC_DIR) not in sys.path:
            sys.path.insert(0, str(QC_DIR))
        import render_longform as _rl
        out_wav = tmpd / "narration_test.wav"
        lens = _rl.concat_wavs([click_wav], out_wav, scenes=[{"id": "S01", "seconds": 0.5}], min_scene=0.25)
        er = getattr(_rl, "LAST_CONCAT_EDGE_REPORT", {}) or {}
        check(bool(er) and er.get("status") == "PASS" and int((er.get("counts") or {}).get("click", 1)) == 0,
              "① 엔진 concat_wavs 보정 후 경계 클릭 0건(LAST_CONCAT_EDGE_REPORT PASS)",
              f"status={er.get('status')} counts={er.get('counts')}")
        row = (er.get("rows") or [{}])[0]
        check(float(row.get("first5_peak", 1.0)) < 0.05 and float(row.get("end_abs", 1.0)) == 0.0
              and float(row.get("first_jump", 1.0)) < 0.01 and float(row.get("last5_peak", 1.0)) < 0.02,
              "① 보정 후 첫/끝 5ms 파형이 0 에서 부드럽게 열고 닫힘(first_jump<0.01 · end_abs=0)",
              f"first5_peak={row.get('first5_peak')} last5_peak={row.get('last5_peak')} "
              f"first_jump={row.get('first_jump')} end_abs={row.get('end_abs')}")
        exp_len = _rl.SCENE_LEAD + _rl.EDGE_PAD_PRE_S + len(click_vals) / float(rate) + _rl.EDGE_PAD_POST_S
        check(abs(lens[0] - exp_len) < 0.01,
              "① 컷 길이에 순수 0 패드(앞 15ms·뒤 30ms) 포함", f"lens={lens[0]:.3f} 기대={exp_len:.3f}")
        check(abs(_rl.FADE_IN_S - 0.020) < 1e-6 and abs(_rl.FADE_OUT_S - 0.040) < 1e-6,
              "① 엔진 기본 페이드 인 20ms · 아웃 40ms 강제",
              f"in={_rl.FADE_IN_S} out={_rl.FADE_OUT_S}")
        # DC 제거 — fade_pcm16 이 평균(DC)을 빼는지
        with _wave.open(str(dc_wav), "rb") as wf:
            params = (wf.getnchannels(), wf.getsampwidth(), wf.getframerate())
            raw_dc = wf.readframes(wf.getnframes())
        fixed_dc = _rl.fade_pcm16(raw_dc, params)
        fa = _array.array("h")
        fa.frombytes(fixed_dc)
        if sys.byteorder != "little":
            fa.byteswap()
        mean_after = abs(sum(fa) / float(len(fa))) / 32768.0
        check(mean_after < 0.002, "① fade_pcm16 DC 제거 — 보정 후 평균(DC) ≈ 0",
              f"mean_after={mean_after:.5f}")
        rpost = check_audio_edge_clicks(jclick, engine=er)
        check(rpost["status"] == "PASS" and rpost.get("source") == "engine",
              "① postcheck 경계 게이트 — 엔진 조립 후 리포트 소비 → PASS",
              f"status={rpost['status']}")
    except Exception as e:  # noqa: BLE001
        check(False, "① 엔진 concat_wavs 보정 테스트 실행", f"{type(e).__name__}: {e}")

    # ── ①-b 화자별 활성 RMS 편차: 내레이션 amp 0.5 vs 조연 amp 0.06 (≈ -18dB)
    main_w = tone_wav("S_main.wav", 0.5)
    sup_w = tone_wav("S_sup.wav", 0.06)

    def loud_job(audios, spk2="강 팀장") -> dict:
        return normalize_job({"title": "볼륨 시험", "resolution": "720p", "fps": 24,
                              "sub_style": "underline", "highlight_numbers": True,
                              "speaker_color": RULE_SPEAKER_COLOR, "audio": audios,
                              "scenes": [{"id": "S01", "text": "내레이션 장면입니다.", "speaker": "", "seconds": 1.0},
                                         {"id": "S02", "text": "조연 대사 장면입니다.", "speaker": spk2, "seconds": 1.0}]})

    rloud = check_cast_loudness(loud_job([str(main_w), str(sup_w)]))
    check(rloud["status"] == "FAIL" and any(e["type"] == "cast_loudness" and e.get("speaker") == "강 팀장"
                                             for e in rloud["errors"]),
          "①-b 조연이 주인공·내레이션보다 15dB+ 작으면 → cast_loudness FAIL 검출",
          f"status={rloud['status']} groups={[(g['speaker'], g.get('deviation_db')) for g in rloud['groups']]}")
    rloud_ok = check_cast_loudness(loud_job([str(main_w), str(main_w)]))
    check(rloud_ok["status"] == "PASS" and not rloud_ok["errors"],
          "①-b 같은 음량 → 화자별 활성 RMS 편차 PASS",
          f"groups={[(g['speaker'], g.get('deviation_db')) for g in rloud_ok['groups']]}")
    rloud_1 = check_cast_loudness(loud_job([str(main_w), str(main_w)], spk2=""))
    check(rloud_1["status"] == "SKIP", "①-b 화자 그룹 1종류 → 편차 검사 SKIP", f"status={rloud_1['status']}")

    # ── ② Gate 3 립싱크·눈 깜빡임 누락
    def lsf_job(n: int = 3, **extra) -> dict:
        jj = {"preset": "xgoback", "channel": "jp", "title": "립싱크 시험", "resolution": "720p", "fps": 24,
              "sub_style": "underline", "highlight_numbers": True, "speaker_color": RULE_SPEAKER_COLOR,
              "scenes": [{"id": f"S{i + 1:02d}", "text": f"{i + 1}번째 대사 컷입니다.", "char": "none",
                          "seconds": 2.5} for i in range(n)]}
        jj.update(extra)
        return normalize_job(jj)

    rls = check_lipsync_gate(lsf_job())
    check(rls["status"] == "FAIL" and rls["counts"]["dialogue_none"] == 3 and rls["counts"]["missing"] == 3
          and any(e["type"] == "lipsync_missing" and "S01" in (e.get("ids") or [])
                  and "S03" in (e.get("ids") or []) for e in rls["errors"]),
          "② char:none 대사 컷 3컷 · 패치 0 → Gate 3 FAIL(컷 ID 목록 S01~S03)",
          str([e.get("type") for e in rls["errors"]]))
    _msg = rls["errors"][0].get("message", "") if rls["errors"] else ""
    check("parts" in _msg and "mouth_open" in _msg and "allow_static_mouth" in _msg,
          "② 실패 메시지에 해결법(parts/mouth_open 패치 · allow_static_mouth) 안내 포함")
    pls = precheck(lsf_job(), images=False, audio=False)
    check(pls["verdict"] == "FAIL" and any(e["type"] == "lipsync_missing" for e in pls["errors"])
          and (pls.get("lipsync_gate") or {}).get("status") == "FAIL",
          "② precheck → verdict FAIL · lipsync_gate 요약 포함", f"verdict={pls['verdict']}")
    rls_opt = check_lipsync_gate(lsf_job(allow_static_mouth=True))
    check(rls_opt["status"] == "WARN" and not rls_opt["errors"]
          and any(w["type"] == "lipsync_static_allowed" for w in rls_opt["warnings"]),
          "② allow_static_mouth=true → WARN 강등(차단 안 함)", f"status={rls_opt['status']}")
    jls_p = lsf_job()
    for sc in jls_p["scenes"]:
        sc["parts"] = [{"id": "mouth", "x_ratio": 0.4, "y_ratio": 0.5, "w_ratio": 0.2, "h_ratio": 0.1,
                        "variants": [{"src": "mouth_open_01.png", "from": 0.0}]}]
    rls_p = check_lipsync_gate(jls_p)
    check(rls_p["status"] == "WARN" and not rls_p["errors"]
          and any(w["type"] == "lipsync_no_eyes" for w in rls_p["warnings"]),
          "② parts mouth_open 패치만 있으면 → FAIL 아님(눈 패치 없음 WARN 안내)", f"status={rls_p['status']}")
    for sc in jls_p["scenes"]:
        sc["parts"].append({"id": "blink", "x_ratio": 0.4, "y_ratio": 0.3, "w_ratio": 0.2, "h_ratio": 0.05,
                             "variants": [{"src": "eyes_closed_01.png", "from": 0.0}]})
    rls_p2 = check_lipsync_gate(jls_p)
    check(rls_p2["status"] == "PASS" and not rls_p2["errors"] and not rls_p2["warnings"],
          "② 입·눈 패치가 모든 char:none 대사 컷에 있으면 PASS", f"status={rls_p2['status']}")
    rls_eng = check_lipsync_gate(lsf_job(), engine={"mouth_code": [{"scene": f"S0{i}"} for i in (1, 2, 3)],
                                                     "blink_code": [{"scene": f"S0{i}"} for i in (1, 2, 3)]})
    check(rls_eng["status"] == "PASS" and not rls_eng["errors"],
          "② 엔진 코드 입·눈(mouth_code·blink_code) 3컷 리포트 → PASS", f"status={rls_eng['status']}")
    # v2.9.1 (2026-12-30) — off-by-one 회귀 가드: scene_index 1(S01) 실적이 0-based i=1 인 S02 를 덮지 않는다
    rls_off = check_lipsync_gate(lsf_job(4), engine={"mouth_code": [{"scene": "S01", "scene_index": 1}],
                                                     "blink_code": [{"scene": "S01", "scene_index": 1}]})
    _off_ids = (rls_off["warnings"][0].get("ids") if rls_off["warnings"] else None) or []
    check(rls_off["counts"].get("mouth") == 1 and rls_off["counts"].get("eyes") == 1
          and rls_off["counts"].get("missing") == 3 and "S02" in _off_ids,
          "② 엔진 scene_index 1(S01) 실적이 다음 컷 S02 를 덮지 않음(off-by-one 회귀 가드)",
          f"counts={rls_off['counts']} ids={_off_ids}")
    # v2.9.1 — postcheck 캐시 서명: 같은 대본·오디오라도 입 패치(parts)·blink 가 바뀌면 서명이 달라진다
    _sj1 = lsf_job(2)
    _sj2 = lsf_job(2)
    _sj2["scenes"][0]["parts"] = [{"id": "mouth", "x_ratio": 0.4, "y_ratio": 0.5, "w_ratio": 0.2, "h_ratio": 0.1,
                                    "variants": [{"src": "mouth_open_01.png", "from": 0.0}]}]
    _sj3 = lsf_job(2)
    _sj3["scenes"][0]["blink"] = {"x_ratio": 0.4, "y_ratio": 0.3, "w_ratio": 0.2, "h_ratio": 0.05}
    check(script_signature(_sj1) == script_signature(lsf_job(2))
          and script_signature(_sj1) != script_signature(_sj2)
          and script_signature(_sj1) != script_signature(_sj3),
          "② script_signature — parts(mouth)·blink 변경 시 서명 변경(postcheck 캐시 무효)")

    # ── ③ 다인(투샷 이상) 컷 비율 메타
    def cast_job(**kw) -> dict:
        jj = {"preset": "xgoback", "channel": "jp", "title": "비율 시험", "resolution": "720p", "fps": 24,
              "sub_style": "underline", "highlight_numbers": True, "speaker_color": RULE_SPEAKER_COLOR,
              "scenes": [
                  {"id": "S01", "text": "첫 장면입니다.", "char": "none", "seconds": 2.5,
                   "cast": ["이나락", "강 팀장"]},
                  {"id": "S02", "text": "둘째 장면입니다.", "char": "none", "seconds": 2.5,
                   "cast": ["이나락", "강 팀장"]},
              ]}
        jj.update(kw)
        return normalize_job(jj)

    rcr = check_cast_ratio_gate(cast_job())
    check(rcr["status"] == "WARN" and rcr["counts"]["multi"] == 2 and rcr["missing"] == ["S01", "S02"]
          and any(w["type"] == "cast_ratio_missing" for w in rcr["warnings"]),
          "③ 다인 컷 2개(cast 2명) · 비율 메타 없음 → WARN(누락 컷 ID)",
          f"status={rcr['status']} missing={rcr['missing']}")
    refp = tmpd / "cast_ratio_ref.json"
    refp.write_text(json.dumps({"이나락": {"scale": 1.0}, "강 팀장": {"scale": 0.96}}, ensure_ascii=False),
                    encoding="utf-8")
    jcr_ref = cast_job(cast_ratio_ref=str(refp))
    for sc in jcr_ref["scenes"]:
        sc["cast_scale"] = {"이나락": 1.0, "강 팀장": 0.96}
    rcr_ref = check_cast_ratio_gate(jcr_ref)
    check(rcr_ref["status"] == "PASS" and not rcr_ref["errors"] and not rcr_ref["warnings"],
          "③ cast_ratio_ref 기준(0.96)과 cast_scale(0.96) 일치 → PASS", f"status={rcr_ref['status']}")
    jcr_cf = cast_job(cast_ratio_ref=str(refp))
    for sc in jcr_cf["scenes"]:
        sc["cast_scale"] = {"이나락": 1.0, "강 팀장": 0.70}
    rcr_cf = check_cast_ratio_gate(jcr_cf)
    check(rcr_cf["status"] == "WARN" and any(w["type"] == "cast_ratio_conflict" and w.get("name") == "강 팀장"
                                             for w in rcr_cf["warnings"]),
          "③ 기준 0.96 vs 선언 0.70 충돌 → WARN(값 비교 안내)", f"conflicts={len(rcr_cf['conflicts'])}")
    jcr_inc = cast_job(cast_scale={"이나락": 1.0, "강 팀장": 0.96})
    jcr_inc["scenes"][1]["cast_scale"] = {"이나락": 1.0, "강 팀장": 0.80}
    rcr_inc = check_cast_ratio_gate(jcr_inc)
    check(rcr_inc["status"] == "WARN" and any(w["type"] == "cast_ratio_inconsistent" for w in rcr_inc["warnings"]),
          "③ 컷마다 조연 비율 0.96↔0.80 불일치 → WARN", f"status={rcr_inc['status']}")
    jcr_comp = normalize_job({"title": "합성 투샷", "resolution": "720p", "fps": 24, "sub_style": "underline",
                              "highlight_numbers": True, "speaker_color": RULE_SPEAKER_COLOR,
                              "scenes": [{"id": "S01", "text": "투샷 장면입니다.", "seconds": 2.5,
                                          "characters": ["c0", "c1"]}]})
    rcr_comp = check_cast_ratio_gate(jcr_comp)
    check(rcr_comp["counts"]["multi"] == 1 and rcr_comp["missing"] == ["S01"],
          "③ characters 2명 합성 투샷도 다인 컷으로 탐지 → 비율 메타 누락 WARN",
          f"multi={rcr_comp['counts']['multi']} missing={rcr_comp['missing']}")
    jcr_pre = cast_job()
    for sc in jcr_pre["scenes"]:
        sc["char"] = "c0"        # 합성 캐릭터 컷 → Gate 3 는 SKIP, 비율 게이트만 본다
    pcr = precheck(jcr_pre, images=False, audio=False)
    check((pcr.get("cast_ratio") or {}).get("status") == "WARN",
          "③ precheck 결과에 cast_ratio WARN 포함", f"verdict={pcr['verdict']} "
          f"cast_ratio={(pcr.get('cast_ratio') or {}).get('status')}")


def selftest() -> int:
    bad = 0

    def check(ok: bool, label: str, detail: str = "") -> None:
        nonlocal bad
        bad += 0 if ok else 1
        print(f"  {'✓' if ok else '✗'} {label}" + (f" — {detail}" if detail else ""))

    print("── ttsnum (숫자 → 한글 수사) ──")
    for src_t, want in TTS_CASES:
        got = text_to_tts(src_t)
        check(got == want, f"{src_t!r} → {got!r}", "" if got == want else f"기대 {want!r}")

    print("── 엔진 변환 (render_longform.ko_num_to_tts 이식) ──")
    for src_t, want in [("1,500만 원", "천오백만 원"), ("8,200만 원", "팔천이백만 원"),
                        ("23,000원", "이만 삼천 원"), ("8.4%", "팔 점 사 퍼센트")]:
        got = engine_num_to_tts(src_t)
        check(got == want, f"{src_t!r} → {got!r}", "" if got == want else f"기대 {want!r}")

    print("── extract_numbers (아라비아·한글·소수·관용 월) ──")
    for src_t, val, bucket in NUM_CASES:
        nums = extract_numbers(src_t)
        ok = any(abs(n["value"] - val) < 1e-6 and n["bucket"] == bucket for n in nums)
        check(ok, f"{src_t!r} → " + ", ".join(f"{n['value']:g}/{n['bucket']}/{n['raw']}" for n in nums))

    print("── 자릿수 착오 검출 (1,500만 vs 천오백) ──")
    for sub, narr, want in NUM_MIXUP_CASES:
        issues = compare_numbers(sub, narr)
        got = any(i["severity"] == "error" for i in issues)
        check(got == want, f"자막 {sub!r} ↔ 나레이션 {narr!r} → {'검출' if got else '정상'}",
              "" if got == want else f"기대 {'검출' if want else '정상'}")

    print("── 자막 레이아웃 (32자 규칙 · 2줄/폭) ──")
    lay = layout_scene("보증금 1,500만 원을 더 올리라고 했습니다.", 1280, 720, 1.0, "Pretendard-Bold.otf")
    check(lay["max_lines"] <= 2 and not any(c["overflow_w"] for c in lay["chunks"]),
          f"25자 자막 → {lay['max_lines']}줄, 최대폭 {lay['max_width_ratio'] * 100:.0f}%",
          f"font={'ok' if lay['font_found'] else '없음'}")
    long_word = ("아주긴한단어가계속이어지는자막이라서줄바꿈이되지않습니다정말로"
                 "정말로그렇습니다")                                            # 32자 무공백
    long_word = long_word[:32]
    lay2 = layout_scene(long_word, 1280, 720, 1.6, "Pretendard-Bold.otf")   # 확대 렌더 가드
    over = any(c["overflow_w"] for c in lay2["chunks"])
    check(over, f"{len(long_word)}자 무공백(1.6배) → 폭 {lay2['max_width_ratio'] * 100:.0f}%",
          "안전폭(80%) 초과 검출" if over else "놓침")
    spaced = "보증금을 다시 계산해 보니 생각보다 큰 금액이었습니다"
    lay3 = layout_scene(spaced, 1280, 720, 3.6, "Pretendard-Bold.otf")      # 규칙 변경 가드
    check(lay3["max_lines"] > 2, f"{len(spaced)}자 문장(3.6배) → {lay3['max_lines']}줄",
          "2줄 초과 검출" if lay3["max_lines"] > 2 else "놓침")

    print("── precheck 정상 60장면 ──")
    job = normalize_job(sample_job(60))
    rep = precheck(job, images=False, audio=False)
    check(rep["verdict"] == "PASS" and rep["counts"]["errors"] == 0,
          f"정상 60장면 → {rep['verdict']} (오류 {rep['counts']['errors']} · 경고 {rep['counts']['warnings']})")
    for e in rep["errors"][:5]:
        print(f"      · {e.get('field')}: {e.get('message')}")

    print("── precheck 결함 주입 (숫자·자릿수·폭·중복) ──")
    broken = normalize_job(sample_job(52))
    broken["scenes"][3]["tts_text"] = broken["scenes"][3]["text"]          # 아라비아 숫자 그대로
    broken["scenes"][6]["text"] = "집주인이 보증금 1,500만 원을 더 올리라 했습니다."
    broken["scenes"][6]["tts_text"] = "집주인이 보증금 천오백 원을 더 올리라 했습니다."  # 자릿수 착오
    broken["scenes"][9]["text"] = long_word                                 # 32자 무공백 → 폭 초과
    broken["scenes"][9]["sub_style"] = "box"        # 2026-12-23 새 규칙: 밑줄은 1줄 자동 분할, 박스는 폭 초과 검출
    broken["scenes"][9]["tts_text"] = text_to_tts(long_word)
    broken["sub_scale"] = 1.6                       # 확대 렌더에서 무공백 자막이 안전폭을 넘는다
    broken["scenes"][11]["text"] = broken["scenes"][10]["text"]             # 중복
    rep2 = precheck(broken)
    types = [e["type"] for e in rep2["errors"]]
    check("tts_digit" in types, "tts_text 아라비아 숫자 검출")
    check(rep2["counts"]["num_mismatch"] >= 1, "1,500만 ↔ 천오백 자릿수 검출",
          f"{rep2['counts']['num_mismatch']}건")
    wtypes = [w["type"] for w in rep2["warnings"]]
    check("sub_width" in types or "sub_len" in types or "sub_shrink" in wtypes,
          "자막 폭/줄 초과 검출",
          "" if ("sub_width" in types or "sub_len" in types or "sub_shrink" in wtypes) else str(types))
    check(any(w["type"] == "duplicate" for w in rep2["warnings"]), "중복 대본 경고")
    check(rep2["verdict"] == "FAIL", "결함 job → FAIL")
    for e in rep2["errors"][:6]:
        print(f"      · [{e.get('field')}] {e.get('message')}")

    print("── precheck 자막 1줄 자동 분할 (2026-12-23 새 규칙) ──")
    tall = normalize_job(sample_job(4))
    tall["sub_scale"] = 3.6
    rep_t = precheck(tall)
    check(not any(e["type"] == "sub_len" for e in rep_t["errors"]),
          "sub_scale 3.6 → 밑줄 자막 1줄 cue 자동 분할(sub_len FAIL 없음)",
          f"자동분할 {sum(1 for r in rep_t['scenes'] if r.get('sub_auto_split'))}장면 · "
          f"sub_len {len([e for e in rep_t['errors'] if e['type'] == 'sub_len'])}건")
    check(all((r.get("sub_lines") or 1) <= 1 for r in rep_t["scenes"]),
          "모든 장면 sub_lines ≤ 1 (2줄 스택 0줄)")

    print("── fix_job (음성만 바로잡고 자막은 유지) ──")
    fixed, n_fix = fix_job(broken)
    ok = bool(fixed) and n_fix >= 2
    if ok:
        s3, s6 = fixed["scenes"][3], fixed["scenes"][6]
        ok = (not digits_left(s3["tts_text"])
              and s3["text"] == broken["scenes"][3]["text"]
              and "천오백만" in s6["tts_text"] and "1,500만" in s6["text"])
    check(ok, f"변환 {n_fix}장면 · tts_text 숫자 제거 · 자막 원문 유지 · 자릿수 교정")
    if fixed:
        rep3 = precheck(normalize_job(fixed))
        check(rep3["counts"]["tts_digits"] == 0,
              f"변환본 재검수 → TTS 미변환 숫자 {rep3['counts']['tts_digits']}건")

    print("── 서버·브리지 형태 job (script 설정 + timeline 장면) ──")
    srv = normalize_job({"script": json.dumps({"resolution": "1080p", "fps": 30, "title": "서버형",
                                               "voice": "ko-KR-Chirp3-HD-Algenib"}, ensure_ascii=False),
                         "timeline": [{"text": "보증금 1,500만 원을 더 올리라 했습니다.", "seconds": 5},
                                      {"text": "월급 320만 원입니다.", "seconds": 5}]})
    check(len(srv["scenes"]) == 2 and srv["resolution"] == "1080p", "script 설정·timeline 장면 읽기")
    srv["timeline"][0]["tts_text"] = "보증금 1,500만 원을 더 올리라 했습니다."
    fixed_srv, n_srv = fix_job(normalize_job({k: srv[k] for k in ("script", "timeline")}))
    ok = bool(fixed_srv) and "timeline" in fixed_srv and "scenes" not in fixed_srv \
        and "천오백만" in fixed_srv["timeline"][0]["tts_text"]
    check(ok, "timeline job → 같은 칸(timeline)에 교정", f"{n_srv}장면")

    print("── 역전사 대조 로직 (오프라인 mock) ──")
    job_m = normalize_job(sample_job(10))
    exp = []
    for i, sc in enumerate(job_m["scenes"]):
        narr, _ = narration_of(sc, job_m)
        exp.extend([{"scene": i + 1, "id": str(sc.get("id") or i + 1), "text": t}
                    for t in split_sentences(narr)])
    tr = [{"text": e["text"], "start": float(k * 5), "end": float(k * 5 + 4)}
          for k, e in enumerate(exp)]
    tgt = next((k for k, e in enumerate(exp) if "천오백만" in e["text"]), None)
    if tgt is not None:
        tr[tgt]["text"] = tr[tgt]["text"].replace("천오백만", "천오백")     # 자릿수 오독 주입
    al = align_sentences([e["text"] for e in exp], [t["text"] for t in tr])
    good = sum(1 for a in al if a["ratio"] >= 0.55)
    check(good >= len(exp) - 1, f"순서 정렬 {good}/{len(exp)}문장")
    tr_text = " ".join(t["text"] for t in tr)
    heard, pool, num_missing = extract_numbers(tr_text), [], []
    pool = list(heard)
    for e in exp:
        for n in extract_numbers(e["text"]):
            hit = next((p for p in pool if same_value(p["value"], n["value"])), None)
            if hit:
                pool.remove(hit)
            else:
                num_missing.append(n)
    check(any(n["value"] == 15000000 for n in num_missing) and bool(pool),
          "숫자 오독 검출",
          f"누락 {[m['raw'] for m in num_missing][:3]} · 들린 잉여 {[p['raw'] for p in pool][:3]}")

    print("── 장면별 숫자 대조 (경계 밀림·자릿수 착오) ──")
    exp_by_scene = [
        [{**{k: v for k, v in n.items() if k != "start"}, "scene": 1, "id": "S01"}
         for n in extract_numbers("보증금 1,500만 원과 2억 4,000만 원")],
        [{**{k: v for k, v in n.items() if k != "start"}, "scene": 2, "id": "S02"}
         for n in extract_numbers("월급 320만 원에서 90만 원씩")],
    ]
    r_ok = compare_numbers_by_scene(exp_by_scene,
                                   ["보증금 천오백만 원과 이억 사천만 원", "월급 삼백이십만 원에서 구십만 원씩"],
                                   extract_numbers("보증금 천오백만 원과 이억 사천만 원 월급 삼백이십만 원에서 구십만 원씩"))
    check(r_ok["missing"] == [] and r_ok["shifted"] == [], "정상 장면 → 누락 0",
          f"{r_ok['matched']}/{r_ok['expected']}")
    r_shift = compare_numbers_by_scene(exp_by_scene,
                                      ["보증금 천오백만 원과", "이억 사천만 원 월급 삼백이십만 원에서 구십만 원씩"],
                                      extract_numbers("보증금 천오백만 원과 이억 사천만 원 월급 삼백이십만 원에서 구십만 원씩"))
    check(not r_shift["missing"] and len(r_shift["shifted"]) >= 1,
          "장면 경계 밀림 → 실패 아님(shifted)", f"shifted {[x['raw'] for x in r_shift['shifted']]}")
    r_bad = compare_numbers_by_scene(exp_by_scene,
                                    ["보증금 천오백 원과 이억 사천만 원", "월급 삼백이십만 원에서 구십만 원씩"],
                                    extract_numbers("보증금 천오백 원과 이억 사천만 원 월급 삼백이십만 원에서 구십만 원씩"))
    check(any(m["value"] == 15000000 for m in r_bad["missing"])
          and any(x.get("ratio") for x in r_bad["extra"]),
          "한 장면 안 자릿수 착오 → 누락+짝 검출",
          f"누락 {[m['raw'] for m in r_bad['missing']]} · 잉여 {[x['heard'] for x in r_bad['extra']]}")

    print("── 청크 나누기 ──")
    check(plan_chunks(362.1, 120) == [(0.0, 120.0), (120.0, 120.0), (240.0, 120.0), (360.0, 2.1)],
          f"362초 ÷ 120초 → {plan_chunks(362.1, 120)}")
    check(plan_chunks(362.1, 480) == [(0.0, 362.1)], "362초 ÷ 480초 → 1청크")

    print("── v2.0.0 강제 규칙 회귀 (자막양식·이름·오디오 트림·색/피부·캐시) ──")
    selftest_v2(check)

    print("── 무음 컷 예외 · 입 패치 카메라 정합 (2026-12-18) ──")
    selftest_silent_and_patch(check)

    print("── v2.3.0 배경 재사용 · 배역 나이↔음성 (2026-12-23) ──")
    selftest_v23(check)

    print("── v2.4.0 다장면 메타(location·age·gender) 커버리지 INFO (2026-12-23 3차) ──")
    selftest_v24(check)

    print("── v2.5.0 오디오 끝부분 치직/클리핑·하드컷 자동 FAIL 게이트 (2026-12-24) ──")
    selftest_v25(check)

    print("── v2.8.0 3대 재발방지 게이트 — 경계 클릭·화자 볼륨·Gate 3 립싱크·다인 비율 (2026-12-30) ──")
    selftest_v28(check)

    print("── 지침서 스냅샷 · 한글 수 노랑(지침서 ④) ──")
    g = guide_snapshot()
    check(bool(g["version"]) and len(g["items"]) >= 8,
          f"지침서 스냅샷 {g['version']} · 검사 {len(g['items'])}항목 · "
          f"파일 {'있음' if g['exists'] else '없음'}")
    if _NUMHL is not None:
        for txt, want in (("네 대가 한 달 만에", ["네 대", "한 달"]),
                          ("마흔둘 살에 삼십 분", ["마흔둘 살", "삼십 분"]),
                          ("삼천사백이십 원이 남았다", ["삼천사백이십 원"]),
                          ("일주일 동안 열여섯 달", ["일주일", "열여섯 달"]),
                          ("스물셋 살 두 식구", ["스물셋 살"])):
            pieces = [txt[s:e] for s, e in _NUMHL.number_spans(txt)]
            ok = all(any(w == p for p in pieces) for w in want)
            check(ok, f"한글 수 강조 {txt!r} → {pieces}", "" if ok else f"기대 {want}")
        none = [txt[s:e] for s, e in _NUMHL.number_spans("이 사람은 저 사람과 달랐다")]
        check(not none, f"지시대명사 '이 사람' → 수사 아님 {none}")        # 색이 실제로 #FFD400 인가(지침서 ④)
        check(_NUMHL.SUB_NUM_YELLOW[:3] == (255, 212, 0), f"강조색 {_NUMHL.SUB_NUM_YELLOW_HEX}")
        for word_txt in ("내가 계약한 사람은 거기 없었습니다.", "동시진행 바지사장이라고 부릅니다.",
                         "이자만이 남았습니다."):
            r_nw = check_number_highlight({"highlight_numbers": True,
                                           "scenes": [{"id": "S01", "text": word_txt}]})
            check(not r_nw["warnings"], f"단어 속 한 글자 수사 오탐 없음 {word_txt!r}",
                  str([w["message"][:40] for w in r_nw["warnings"]]))
    else:
        check(False, "guide_numhl 모듈 로드")

    print("── 자막 2줄 초과(지침서 ⑥) — 밑줄 자막 실측 크기로 계산 ──")
    short_l = layout_scene("보증금 1,500만 원을 더 올리라고 했습니다.", 1280, 720, 1.19,
                           "Pretendard-Bold.otf", style="underline")
    check(short_l["max_lines"] <= 2,
          f"30자 자막(밑줄·53px) → {short_l['max_lines']}줄 · 폭 {short_l['max_width_ratio'] * 100:.0f}%",
          f"font={'ok' if short_l['font_found'] else '없음'}")
    long3 = ("보증금을 다시 계산해 보니 생각보다 큰 금액이었고 집주인은 그 자리에서"
             "또 올리라고 했습니다 정말로")
    lay3 = layout_scene(long3, 1280, 720, 1.19, "Pretendard-Bold.otf", style="underline")
    # 2026-12-23 새 자막 규칙 — 2줄/3줄 스택 대신 실제 폰트 폭 기준 1줄 cue 로 자동 분할
    check(lay3.get("auto_split") and len(lay3.get("cues") or []) >= 2
          and lay3["max_lines"] == 1 and not any(c["overflow_w"] for c in lay3["chunks"]),
          f"{len(long3)}자 자막(밑줄) → 1줄 cue {len(lay3.get('cues') or [])}개 자동 분할(스택 0줄)",
          " / ".join(lay3.get("cues") or []))
    jline = normalize_job({
        "resolution": "720p", "fps": 20, "title": "자막 1줄 자동 분할 시험", "sub_style": "underline",
        "highlight_numbers": True, "speaker_color": RULE_SPEAKER_COLOR, "sub_scale": 1.19,
        "scenes": [{"id": f"S{i + 1:02d}", "text": long3 if i == 1 else "보증금 1,500만 원입니다."}
                   for i in range(3)]})
    rep_line = precheck(jline, images=False, audio=False)
    check(not any(e["type"] == "sub_len" for e in rep_line["errors"]),
          "자막 3줄 job(밑줄) → 자동 분할로 sub_len FAIL 없음",
          f"{rep_line['verdict']} · 자동분할 {rep_line['counts'].get('max_sub_lines')}줄")
    # 수동 sub_cues 는 한글 숫자 게이트·숫자 노랑 검사 대상에 포함된다
    jcue = normalize_job({
        "resolution": "720p", "fps": 20, "title": "sub_cues 검사", "sub_style": "underline",
        "highlight_numbers": True, "speaker_color": RULE_SPEAKER_COLOR, "sub_scale": 1.19,
        "scenes": [{"id": "S01", "text": "통장에 남은 건 1,420원이었습니다.",
                    "sub_cues": ["통장에 남은 건", "이천 원이었습니다."]},
                   {"id": "S02", "text": "다음 날이었습니다.", "sub_cues": ["다음 날", "세 번 울렸습니다."]}]})
    rep_cue = precheck(jcue, images=False, audio=False)
    _cue_hits = [e for e in rep_cue["errors"] if e["type"] == "hangul_number"
                 and str(e.get("text_field", "")).startswith("sub_cues")]
    check(bool(_cue_hits), "sub_cues 한글 숫자 검사 대상 포함(이천 원 → FAIL)",
          f"{len(_cue_hits)}건")
    check(any(e.get("phrase") == "세" for e in _cue_hits),
          "한글 숫자 게이트 '세 번' 단위 검출", str([e.get("raw") for e in _cue_hits]))
    for _neg in ("번호", "이번", "번역", "세월", "세대"):
        check(not find_hangul_numbers(f"그 {_neg}은 문제가 없습니다."),
              f"한글 숫자 게이트 오탐 없음 '{_neg}'")

    print("── 구도 복붙 차단(지침서 ③ · v5 통째 컷은 허용) ──")
    def cut_job(n, img_fn, kb, **kw):
        scenes = []
        for i in range(n):
            sc = {"id": f"S{i + 1:02d}", "text": "장면입니다.", "image": img_fn(i), "seconds": 5}
            sc.update(kw)
            scenes.append(sc)
        return normalize_job({"resolution": "720p", "fps": 20, "title": "구도 시험",
                              "sub_style": "underline", "highlight_numbers": True,
                              "scenes": scenes})

    same_img = check_layout_diversity(cut_job(10, lambda i: "~/cut/one.jpg", "in", char="bogle_casual"))
    check(same_img["status"] == "FAIL" and any(e["type"] == "layout_repeat" for e in same_img["errors"]),
          "같은 그림 10컷 → FAIL", f"{same_img['status']}")
    copy_job = check_layout_diversity(cut_job(10, lambda i: f"~/cut/{i % 2}.jpg", "in", char="bogle_casual"))
    check(copy_job["status"] == "FAIL" and any(e["type"] == "layout_copy" for e in copy_job["errors"]),
          "같은 배경+단일 캐릭터 같은 자리 10컷 → FAIL", f"{copy_job['status']}")
    v5_job = check_layout_diversity(cut_job(10, lambda i: f"~/cut/{i}.jpg",
                                            ["in", "out", "left", "right"][0], char="none"))
    check(v5_job["status"] == "PASS",
          "v5 통째 컷(char none) 10컷·그림 10종 → 통과(막지 않음)", f"{v5_job['status']}")
    small = check_layout_diversity(cut_job(3, lambda i: "~/cut/one.jpg", "in", char="bogle_casual"))
    check(small["status"] == "SKIP", "3컷 샘플 → 구도 검사 제외", f"{small['status']}")

    print("── 엔진 공용 자산 활용(지침서 ⑧) ──")
    xg = normalize_job({"preset": "xgoback", "resolution": "720p", "fps": 20, "title": "자산 시험",
                        "sub_style": "underline", "highlight_numbers": True,
                        "scenes": [{"id": f"S{i:02d}", "text": "장면입니다.",
                                    "image": f"~/cut/{i}.jpg", "seconds": 5} for i in range(10)]})
    a_none = check_engine_assets(xg)
    check(any(w["type"] == "assets_none" for w in a_none["warnings"]),
          "자산 0 사용(xgoback 10컷) → WARN", f"{a_none['status']}")
    xg["scenes"][0]["overlay"] = {"src": "assets/overlay/ui_balance_card.png"}
    a_ov = check_engine_assets(xg)
    check(not a_ov["warnings"], "엔진 UI 카드 오버레이 1컷 → 자산 경고 없음", f"{a_ov['status']}")
    print("  · " + (a_ov["info"][0] if a_ov["info"] else ""))

    print("── 수사 정규화 (한글 수사 ↔ 아라비아 · postcheck 오탐 제거) ──")
    for a_txt, b_txt in (("삼천사백이십 원이 남았다", "3,420원이 남았다"),
                         ("한 달 만에", "1달 만에"),
                         ("삼십 분을 기다렸다", "30분을 기다렸다"),
                         ("일주일 뒤", "1주일 뒤"),
                         ("이억 사천만 원", "2억 4,000만 원"),
                         ("하루 뒤", "1일 뒤")):
        got = compare_numbers(a_txt, b_txt)
        check(not got, f"{a_txt!r} ↔ {b_txt!r} → 차이 없음",
              "" if not got else str([(g1["raw"], g1.get("narration_raw")) for g1 in got]))
    check(numerals_equivalent("3천4백20원", "3,420원") and numerals_equivalent("삼천사백이십 원", "3,420원"),
          "섞인 표기 '3천4백20원' 정규화", to_digit_text("3천4백20원이 남았다"))
    still = compare_numbers("보증금 1,500만 원", "보증금 천오백 원")
    check(any(x["severity"] == "error" for x in still),
          "실제 자릿수 착오는 그대로 검출")
    miss = compare_numbers("한 달 만에 3,420원", "한 달 만에 3,420원")
    check(not miss, "같은 문장 정규화 후 차이 0")

    print("── 화면 자막 한글 숫자 차단 (v2.2.1) ──")
    flag_cases = [
        "사억", "팔천만 원", "사백이십만 원", "십팔만 원", "천육백만 원", "이백만 원",
        "삼천오백만 원", "오천만 원", "사천만 원", "천삼백 원", "삼십만 원", "육천만 원",
        "백팔십", "오 퍼센트", "삼 할", "사 할", "오 년", "열 달", "아홉 달", "아흔 대",
        "아흔 석", "오십 미터", "마흔여섯", "스물두 해", "영 원", "팔백 원", "천 원",
        "천오백 원", "천이백 원", "마흔여섯에 스물두 해", "알바 하나면 됩니다", "알바 세 명",
    ]
    for txt_t in flag_cases:
        _hh = find_hangul_numbers(txt_t)
        check(bool(_hh), f"한글 숫자 검출 {txt_t!r}",
              ",".join(h["core"] for h in _hh))
    ok_cases = [
        "사람이 많다", "만약 비가 오면", "원래대로", "오래 걸렸다", "천천히", "백지",
        "십자가", "하나도 없다", "팔짱", "일부", "사정", "4억 8천만 원", "18만 원",
        "420만 원", "90대 모니터", "5%입니다", "3할 비쌌다", "46살에 22년 다닌 회사",
        "10달 전", "9달째", "천사가 웃는다", "천만에요", "만에 셔터를 내렸다",
    ]
    for txt_t in ok_cases:
        _hh = find_hangul_numbers(txt_t)
        check(not _hh, f"한글 숫자 오탐 없음 {txt_t!r}",
              "" if not _hh else str([h["core"] for h in _hh]))
    hj = normalize_job({"resolution": "720p", "fps": 20, "title": "한글 숫자 시험",
                        "sub_style": "underline", "speaker_color": RULE_SPEAKER_COLOR,
                        "highlight_numbers": True,
                        "scenes": [{"id": "S01", "text": "보증금 십팔만 원이었습니다.",
                                    "tts_text": "보증금 십팔만 원이었습니다."},
                                   {"id": "S02", "text": "견적서엔 18만 원이었습니다.",
                                    "tts_text": "견적서엔 십팔만 원이었습니다."}]})
    rep_hj = precheck(hj, images=False, audio=False)
    htypes = [e["type"] for e in rep_hj["errors"]]
    check(rep_hj["verdict"] == "FAIL" and htypes.count("hangul_number") >= 1,
          "화면 자막 한글 숫자 → precheck FAIL",
          f"{rep_hj['counts'].get('hangul_numbers')}건")
    check(not any(e["type"] == "hangul_number" and e["field"] == "S02" for e in rep_hj["errors"]),
          "tts_text 한글 독음은 정상 · 18만 원 자막은 통과")
    rep_hj2 = precheck(hj, images=False, audio=False, allow_hangul_numbers=True)
    check(not any(e["type"] == "hangul_number" for e in rep_hj2["errors"]),
          "allow_hangul_numbers → 한글 숫자 차단 해제")

    print(f"\n{'✅ selftest PASS' if bad == 0 else f'❌ selftest FAIL — {bad}건'}")
    return 0 if bad == 0 else 1


# ════════════════════════════════════════════════════════════════════════
# 10. CLI
# ════════════════════════════════════════════════════════════════════════
def main() -> int:
    ap = argparse.ArgumentParser(description="롱폼 대본·자막 사전체크 + MP4 오디오 역전사 검수")
    ap.add_argument("--version", action="version", version=f"longform_qc {VERSION}")
    sub = ap.add_subparsers(dest="cmd")

    p1 = sub.add_parser("ttsnum", help="숫자를 TTS 한글 수사로 변환")
    p1.add_argument("text", nargs="+")
    p1.add_argument("--engine", action="store_true", help="렌더 엔진과 같은 변환으로")

    p2 = sub.add_parser("precheck", help="렌더 전 숫자·자막·장면 검수")
    p2.add_argument("--job", required=True)
    p2.add_argument("--fix", nargs="?", const="__auto__", default=None,
                    help="음성 숫자 변환본 저장 경로(생략 시 <job>.qc.json)")
    p2.add_argument("--strict", action="store_true", help="경고도 FAIL로")
    p2.add_argument("--allow-hangul-numbers", action="store_true",
                    help="화면 자막 한글 숫자 검사 예외(기본은 FAIL로 차단)")
    p2.add_argument("--no-images", action="store_true", help="이미지 채도·피부 검사 생략")
    p2.add_argument("--no-audio", action="store_true", help="오디오 트림·총 길이 검사 생략")
    p2.add_argument("--mp4", help="렌더된 MP4 — 총 길이 검산에 사용(선택)")
    p2.add_argument("--json", action="store_true")
    p2.add_argument("--out", help="리포트 JSON 저장 경로")

    p3 = sub.add_parser("postcheck", help="완성 MP4 역전사 + 장면별 대본·숫자 대조")
    p3.add_argument("--mp4", required=True)
    p3.add_argument("--job", required=True)
    p3.add_argument("--backend", default="auto", choices=list(POSTCHECK_BACKENDS),
                    help="ASR 백엔드 — auto|groq|gemini|faster-whisper (env POSTCHECK_BACKEND·job postcheck_backend 보다 우선)")
    p3.add_argument("--lang", default="ko", choices=["ko", "ja", "en"])
    p3.add_argument("--chunk-seconds", type=int, default=480,
                    help="역전사 청크 길이(초) — 기본 480(8분)")
    p3.add_argument("--keep-audio", help="오디오·청크를 남길 폴더")
    p3.add_argument("--no-540p", action="store_true",
                    help="검수용 540p 저용량 MP4 자동 생성 생략")
    p3.add_argument("--540p-name", dest="p540_name", default=None,
                    help="검수용 540p 파일명 (기본 longform_qc_540p.mp4)")
    p3.add_argument("--allow-extra", action="append", default=[],
                    help="대본에 없는 음성으로 허용할 문구")
    p3.add_argument("--no-cache", action="store_true",
                    help="v2.9.0: 판정 재사용(postcheck_cache)·청크 ASR 디스크 캐시를 끕니다")
    p3.add_argument("--json", action="store_true")
    p3.add_argument("--out")

    sub.add_parser("selftest", help="숫자·자막·대조 로직 회귀 테스트")

    p5 = sub.add_parser("tailnoise", help="장면 오디오 끝부분 치직/클리핑·하드컷 검사 (v2.5.0)")
    p5.add_argument("--job", help="longform job.json (job.audio · scenes[].audio 검사)")
    p5.add_argument("--dir", help="wav 폴더를 한 번에 검사 (*.wav)")
    p5.add_argument("--strict", action="store_true", help="하드컷도 FAIL 로")
    p5.add_argument("--json", action="store_true")
    p5.add_argument("--out", help="리포트 JSON 저장 경로")

    a = ap.parse_args()
    if not a.cmd:
        ap.print_help()
        return 3

    if a.cmd == "tailnoise":
        if not a.job and not a.dir:
            print("--job 또는 --dir 중 하나가 필요합니다", file=sys.stderr)
            return 3
        if a.job:
            try:
                job = load_job(a.job)
            except Exception as e:  # noqa: BLE001
                print(f"입력 오류: {e}", file=sys.stderr)
                return 3
            trep = check_audio_tail_noise(job, strict=a.strict)
            src_label = a.job
        else:
            d = Path(a.dir).expanduser()
            wavs = sorted(d.glob("*.wav")) if d.is_dir() else []
            trep = check_audio_tail_noise(None, paths=[(k, p.stem, p) for k, p in enumerate(wavs)],
                                          strict=a.strict)
            src_label = str(d)
        if a.json:
            print(json.dumps(trep, ensure_ascii=False, indent=2))
        else:
            icon = {"PASS": "✅ PASS", "WARN": "⚠️ WARN", "FAIL": "❌ FAIL",
                    "SKIP": "– SKIP"}.get(trep["status"], trep["status"])
            cnt = trep.get("counts") or {}
            print(f"[longform tailnoise] {icon} — {src_label} · 검사 {cnt.get('checked', 0)}컷 · "
                  f"치직/클리핑 {cnt.get('detected', 0)}컷 · 하드컷 {cnt.get('hard_cut', 0)}컷")
            for x in trep.get("detected") or []:
                print(f"  ❌ [{x['field']}] {x['file']} last10ms_pk {x['last10ms_pk']:.3f} · "
                      f"rms50 {x['rms50']:.3f} · max_jump {x['max_jump']:.3f} — " + "; ".join(x["reasons"]))
            for x in trep.get("hard_cuts") or []:
                print(f"  ⚠️ [{x['field']}] {x['file']} end_abs {x['end_abs']:.3f} · "
                      f"mean_abs_2ms {x['mean_abs_2ms']:.3f} — " + "; ".join(x["reasons"]))
            for x in trep.get("errors") or []:
                if x.get("type") not in ("audio_tail_noise", "audio_tail_cut"):
                    print("  ❌", x.get("message"))
            for x in trep.get("warnings") or []:
                if x.get("type") != "audio_tail_cut":
                    print("  ⚠️", x.get("message"))
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(json.dumps(trep, ensure_ascii=False, indent=2), encoding="utf-8")
            print("  → 리포트:", a.out)
        return {"PASS": 0, "WARN": 1, "FAIL": 2}.get(trep["status"], 0 if trep["status"] == "SKIP" else 3)

    if a.cmd == "ttsnum":
        text = " ".join(a.text)
        print(engine_num_to_tts(text) if a.engine else text_to_tts(text))
        return 0

    if a.cmd == "selftest":
        return selftest()

    if a.cmd == "precheck":
        try:
            job = load_job(a.job)
        except Exception as e:  # noqa: BLE001
            print(f"입력 오류: {e}", file=sys.stderr)
            return 3
        rep = precheck(job, strict=a.strict, images=not a.no_images,
                       audio=not a.no_audio, mp4=a.mp4,
                       allow_hangul_numbers=a.allow_hangul_numbers)
        if a.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print_precheck(rep)
        if a.fix is not None:
            path = (str(Path(a.job).with_suffix(".qc.json")) if a.fix == "__auto__" else a.fix)
            fixed, n = fix_job(job)
            if fixed:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_text(json.dumps(fixed, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"  → 음성 숫자 변환본 저장: {path} ({n}장면)")
                print("    주의: 8788 렌더 서버 경로는 tts_text 칸을 걸러 낸다. "
                      "서버로 보낼 때는 수정된 대본(text)을 쓰고, "
                      "tts_text 는 render_longform.py 를 직접 부를 때만 반영된다.")
            else:
                print("  → 변환할 숫자가 없습니다(원본 그대로 사용).")
        if a.out:
            print("  → 리포트:", save_report(rep, a.out, a.job))
        return {"PASS": 0, "WARN": 1, "FAIL": 2}[rep["verdict"]]

    if a.cmd == "postcheck":
        try:
            job = load_job(a.job)
        except Exception as e:  # noqa: BLE001
            print(f"입력 오류: {e}", file=sys.stderr)
            return 3
        try:
            rep = postcheck(a.mp4, job, backend=a.backend, lang=a.lang,
                            chunk_seconds=a.chunk_seconds, keep_audio=a.keep_audio,
                            allow_extra=a.allow_extra, make_540p=not a.no_540p,
                            preview540_name=a.p540_name, use_cache=not a.no_cache)
        except Exception as e:  # noqa: BLE001
            print(f"검수 실행 오류: {e}", file=sys.stderr)
            return 3
        if a.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print_postcheck(rep)
        tag = f"{Path(a.mp4).stem}-{Path(a.job).stem}"
        print("  → 리포트:", save_report(rep, a.out, tag))
        return {"PASS": 0, "WARN": 1, "FAIL": 2}[rep["verdict"]]

    return 3


if __name__ == "__main__":
    sys.exit(main())
