#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""쿠팡 퀵플렉스 v4 — 리얼 UI·그래픽 카드 8종 (Pillow · 투명 RGBA PNG · 1280×720 화면 기준).

로컬 전용 모듈(`work/quickflex_v4/ui_cards.py`). 이번 편 값은 하드코딩 호출(태희님 11:02 "편별 하드코딩 해도 돼").
엔진 반영은 유튜브 업로드 완료 후(태희님 11:03 지시).

카드 8종
  1) balance      모바일뱅킹 잔고 카드        → S09
  2) contract     노선 양도 계약서 UI         → S13
  3) app_order    배송앱 정산/단가 알림        → S16
  4) settlement   첫 달 정산 명세서 비교 바    → S23
  5) receipt      정비소 영수증 카드           → S26
  6) groupchat    대리점 단톡방 UI            → S33
  7) call         전화 통화 화면 UI           → S39·S41·S43 + 통화 종료 S44
  8) ledger       최종 손익 정산 그래픽         → S50·S51·S52·S53·S54

실행: python3 work/quickflex_v4/ui_cards.py  → work/quickflex_v4/ui/*.png
"""
from __future__ import annotations
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
OUT = HERE / 'ui'
OUT.mkdir(exist_ok=True)

FONT_DIRS = [Path('/workspace/fonts'), HERE / 'fonts', Path('/workspace/pickle-meeting-room/render/fonts')]
FONT_FILES = {'black': 'Pretendard-Black.otf', 'xbold': 'Pretendard-ExtraBold.otf',
              'bold': 'Pretendard-Bold.otf', 'semi': 'Pretendard-SemiBold.otf'}


def _font_path(weight: str) -> Path:
    for d in FONT_DIRS:
        p = d / FONT_FILES[weight]
        if p.exists():
            return p
    raise FileNotFoundError(f'Pretendard {weight} not found')


_FONT_CACHE: dict = {}


def F(weight: str, size: int):
    key = (weight, size)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(str(_font_path(weight)), size)
    return _FONT_CACHE[key]

# 팔레트 (실제 한국 앱/문서 느낌)
INK = (25, 31, 40, 255)        # #191F28
SUB = (107, 118, 132, 255)     # #6B7684
LINE = (213, 220, 230, 255)    # #D5DCE6
CARD = (248, 250, 252, 255)    # #F8FAFC
CARD2 = (238, 242, 247, 255)   # #EEF2F7
BLUE = (49, 130, 246, 255)     # #3182F6
NAVY = (27, 58, 92, 255)       # #1B3A5C
RED = (224, 66, 58, 255)       # #E0423A
YELLOW = (255, 212, 0, 255)    # #FFD400
GREEN = (18, 184, 134, 255)    # #12B886
DARK = (30, 42, 56, 255)       # #1E2A38
WHITE = (255, 255, 255, 255)
KAKAO = (254, 229, 0, 255)     # #FEE500

SS = 2  # supersample ×2 → LANCZOS 축소


class Canvas:
    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.im = Image.new('RGBA', (w * SS, h * SS), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)

    def rr(self, x, y, w, h, r=0, fill=None, outline=None, width=1):
        box = (x * SS, y * SS, (x + w) * SS, (y + h) * SS)
        if r > 0:
            self.d.rounded_rectangle(box, radius=r * SS, fill=fill, outline=outline, width=max(1, int(width * SS)))
        else:
            self.d.rectangle(box, fill=fill, outline=outline, width=max(1, int(width * SS)))

    def circle(self, cx, cy, r, fill=None, outline=None, width=1):
        box = ((cx - r) * SS, (cy - r) * SS, (cx + r) * SS, (cy + r) * SS)
        self.d.ellipse(box, fill=fill, outline=outline, width=max(1, int(width * SS)))

    def t(self, x, y, s, weight='semi', size=24, fill=INK, anchor='la'):
        self.d.text((x * SS, y * SS), s, font=F(weight, int(size * SS)), fill=fill, anchor=anchor)

    def tw(self, s, weight='semi', size=24) -> float:
        b = self.d.textbbox((0, 0), s, font=F(weight, int(size * SS)))
        return (b[2] - b[0]) / SS

    def line(self, x0, y0, x1, y1, fill=LINE, width=2):
        self.d.line((x0 * SS, y0 * SS, x1 * SS, y1 * SS), fill=fill, width=max(1, int(width * SS)))

    def shadow(self, x, y, w, h, r=18, dy=4, spread=0, alpha=90):
        self.rr(x, y + dy, w, h, r, fill=(0, 0, 0, alpha))

    def save(self, name: str) -> Path:
        p = OUT / f'{name}.png'
        self.im.resize((self.w, self.h), Image.Resampling.LANCZOS).save(p)
        return p


# ── 1) 모바일뱅킹 잔고 카드 (S09) ─────────────────────────────
def balance() -> Path:
    W, H = 430, 318
    c = Canvas(W, H)
    c.shadow(10, 8, W - 20, H - 24, 22)
    c.rr(10, 8, W - 20, H - 24, 22, fill=CARD, outline=LINE, width=1.5)
    # 상단 바
    c.rr(10, 8, W - 20, 62, 22, fill=BLUE)
    c.rr(10, 40, W - 20, 30, 0, fill=BLUE)
    c.circle(46, 39, 14, fill=WHITE)
    c.t(46, 39, '₩', 'black', 17, BLUE, 'mm')
    c.t(70, 39, '모바일뱅킹 · 내 통장', 'bold', 20, WHITE, 'lm')
    c.t(W - 30, 39, '잔액', 'semi', 15, (220, 235, 255, 255), 'rm')
    # 행
    y = 86
    c.t(30, y, '퇴직금', 'semi', 20, SUB, 'lm')
    c.t(W - 30, y, '+4,000만 원', 'bold', 25, INK, 'rm')
    c.line(30, y + 26, W - 30, y + 26, LINE, 1.5)
    y += 48
    c.t(30, y, '적금', 'semi', 20, SUB, 'lm')
    c.t(W - 30, y, '+1,000만 원', 'bold', 25, INK, 'rm')
    c.line(30, y + 26, W - 30, y + 26, LINE, 1.5)
    # 총액 강조
    c.rr(22, 186, W - 44, 88, 14, fill=(255, 240, 168, 255), outline=(224, 178, 0, 255), width=2.5)
    c.t(36, 206, '전 재산', 'bold', 19, NAVY, 'lm')
    c.t(W - 36, 206, '5,000만 원', 'black', 38, INK, 'rm')
    c.t(36, 246, '전부 노선 권리금으로', 'bold', 17, (120, 88, 0, 255), 'lm')
    return c.save('S09_balance')


# ── 2) 노선 양도 계약서 UI (S13) ─────────────────────────────
def contract() -> Path:
    W, H = 470, 372
    c = Canvas(W, H)
    c.shadow(10, 8, W - 20, H - 24, 14)
    c.rr(10, 8, W - 20, H - 24, 14, fill=(250, 250, 247, 255), outline=(196, 202, 210, 255), width=1.5)
    c.t(W // 2, 36, '노선 양도 계약서', 'black', 25, INK, 'mm')
    c.line(28, 58, W - 28, 58, (90, 98, 108, 255), 2)
    rows = [('양도인', '김○○ (형님)'), ('양수인', '이나락')]
    y = 86
    for k, v in rows:
        c.t(34, y, k, 'semi', 18, SUB, 'lm')
        c.t(116, y, v, 'bold', 21, INK, 'lm')
        y += 38
    # 권리금 강조 밴드
    c.rr(26, 142, W - 52, 76, 10, fill=(228, 240, 255, 255), outline=BLUE, width=2.5)
    c.t(44, 165, '권리금', 'bold', 19, NAVY, 'lm')
    c.t(44, 197, '3,000만 원', 'black', 36, INK, 'lm')
    c.t(W - 44, 197, '계약금 일시불', 'semi', 15, SUB, 'rm')
    # 물량 보장 조항 (빨간 강조)
    y = 240
    c.t(34, y, '물량 보장', 'semi', 18, SUB, 'lm')
    c.t(165, y, '없음', 'black', 24, RED, 'mm')
    c.rr(126, y - 17, 78, 34, 6, fill=(253, 234, 232, 255), outline=RED, width=2.5)
    c.t(34, y + 34, '제 7조  ·  구두 약속은 효력 없음', 'semi', 16, SUB, 'lm')
    # 도장 위치 강조
    c.rr(316, 268, 122, 70, 10, fill=(253, 234, 232, 255), outline=RED, width=2.5)
    c.t(377, 286, '도장 위치', 'bold', 15, RED, 'mm')
    c.circle(377, 316, 21, outline=RED, width=3)
    c.t(377, 316, '인', 'black', 20, RED, 'mm')
    return c.save('S13_contract')


# ── 3) 배송앱 정산/단가 알림 카드 (S16) ───────────────────────
def app_order() -> Path:
    W, H = 430, 262
    c = Canvas(W, H)
    c.shadow(10, 8, W - 20, H - 24, 20)
    c.rr(10, 8, W - 20, H - 24, 20, fill=CARD, outline=LINE, width=1.5)
    # 앱 아이콘 + 헤더
    c.rr(28, 26, 44, 44, 12, fill=BLUE)
    c.t(50, 48, '택', 'black', 22, WHITE, 'mm')
    c.t(84, 36, '배송앱 · 오늘 배정 알림', 'bold', 19, INK, 'lm')
    c.t(84, 58, '방금 전', 'semi', 14, SUB, 'lm')
    c.line(28, 82, W - 28, 82, LINE, 1.5)
    # 두 지표
    c.rr(28, 96, 182, 104, 12, fill=CARD2)
    c.t(44, 116, '단가', 'semi', 17, SUB, 'lm')
    c.t(44, 162, '800원', 'black', 40, RED, 'lm')
    c.t(44, 184, '기존 900원 → 800원', 'semi', 14, SUB, 'lm')
    c.rr(W - 210, 96, 182, 104, 12, fill=CARD2)
    c.t(W - 194, 116, '물량', 'semi', 17, SUB, 'lm')
    c.t(W - 194, 162, '190건', 'black', 40, INK, 'lm')
    c.t(W - 194, 184, '약속 300건', 'semi', 14, SUB, 'lm')
    return c.save('S16_app_order')


# ── 4) 첫 달 정산 명세서 비교 바 (S23) ────────────────────────
def settlement() -> Path:
    W, H = 468, 342
    c = Canvas(W, H)
    c.shadow(10, 8, W - 20, H - 24, 18)
    c.rr(10, 8, W - 20, H - 24, 18, fill=CARD, outline=LINE, width=1.5)
    c.t(34, 40, '첫 달 정산 명세서', 'black', 24, INK, 'lm')
    c.t(W - 34, 40, '11월', 'bold', 17, SUB, 'rm')
    c.line(28, 62, W - 28, 62, LINE, 1.5)
    bx0, bw = 34, W - 68
    # 약속 600만
    c.t(bx0, 88, '약속한 수입', 'semi', 18, SUB, 'lm')
    c.t(W - bx0, 88, '600만 원', 'bold', 24, INK, 'rm')
    c.rr(bx0, 104, bw, 30, 8, fill=CARD2)
    c.rr(bx0, 104, bw, 30, 8, fill=BLUE)
    # 실제 196만 (1/3)
    y = 152
    c.t(bx0, y, '실제 순수입', 'semi', 18, SUB, 'lm')
    c.t(W - bx0, y, '196만 원', 'bold', 24, RED, 'rm')
    c.rr(bx0, y + 16, bw, 30, 8, fill=CARD2)
    c.rr(bx0, y + 16, int(bw * 196 / 600), 30, 8, fill=RED)
    c.t(bx0 + int(bw * 196 / 600) + 10, y + 31, '1/3 토막', 'bold', 16, RED, 'lm')
    # 결과 배지
    c.rr(24, 232, W - 48, 68, 12, fill=(253, 234, 232, 255), outline=RED, width=2.5)
    c.t(42, 266, '순수입', 'bold', 20, (180, 40, 34, 255), 'lm')
    c.t(W - 42, 266, '196만 원', 'black', 38, INK, 'rm')
    return c.save('S23_settlement')


# ── 5) 정비소 영수증 카드 (S26) ──────────────────────────────
def receipt() -> Path:
    W, H = 418, 356
    c = Canvas(W, H)
    c.shadow(10, 8, W - 20, H - 24, 12)
    c.rr(10, 8, W - 20, H - 24, 10, fill=(252, 252, 250, 255), outline=(196, 202, 210, 255), width=1.5)
    c.t(W // 2, 36, '정비 영수증', 'black', 24, INK, 'mm')
    c.line(26, 58, W - 26, 58, (120, 128, 138, 255), 2)
    rows = [('변속기 교체', '125만 원'), ('브레이크 패드', '85만 원'), ('타이어 4본', '60만 원')]
    y = 86
    for k, v in rows:
        c.t(30, y, k, 'semi', 20, INK, 'lm')
        c.t(W - 30, y, v, 'bold', 22, INK, 'rm')
        c.line(30, y + 19, W - 30, y + 19, LINE, 1)
        y += 44
    c.line(26, 224, W - 26, 224, (120, 128, 138, 255), 2.5)
    c.t(30, 256, '합계 수리비', 'bold', 20, SUB, 'lm')
    c.t(W - 30, 258, '270만 원', 'black', 40, RED, 'rm')
    c.rr(24, 286, W - 48, 34, 8, fill=(253, 234, 232, 255))
    c.t(W // 2, 303, '한 달 수입의 1.4배', 'bold', 17, (180, 40, 34, 255), 'mm')
    return c.save('S26_receipt')


# ── 6) 대리점 단톡방 UI (S33) ───────────────────────────────
def groupchat() -> Path:
    W, H = 456, 388
    c = Canvas(W, H)
    c.shadow(10, 8, W - 20, H - 24, 20)
    c.rr(10, 8, W - 20, H - 24, 20, fill=(186, 202, 214, 255), outline=LINE, width=1.5)  # 카톡방 배경
    c.rr(10, 8, W - 20, 58, 20, fill=DARK)
    c.rr(10, 40, W - 20, 26, 0, fill=DARK)
    c.t(30, 37, '대리점 단체방', 'bold', 20, WHITE, 'lm')
    c.t(30 + c.tw('대리점 단체방', 'bold', 20) + 8, 37, '12', 'semi', 16, (160, 175, 190, 255), 'lm')
    c.circle(W - 40, 36, 5, fill=GREEN)
    c.t(W - 54, 36, '운영중', 'semi', 13, (180, 230, 210, 255), 'rm')
    # 메시지 1 (김○○)
    y = 82
    c.circle(40, y + 16, 17, fill=(120, 134, 150, 255))
    c.t(40, y + 16, '김', 'bold', 15, WHITE, 'mm')
    c.t(66, y + 2, '김○○', 'bold', 14, (60, 70, 82, 255), 'lm')
    c.rr(66, y + 14, 214, 46, 12, fill=WHITE)
    c.t(80, y + 37, '새 구역 배정 축하합니다 ㅋㅋ', 'semi', 17, INK, 'lm')
    c.t(66, y + 64, '오전 6:12', 'semi', 11, (90, 100, 112, 255), 'lm')
    # 메시지 2 (사진 - 모자이크)
    y = 170
    c.circle(40, y + 16, 17, fill=(90, 106, 122, 255))
    c.t(40, y + 16, '박', 'bold', 15, WHITE, 'mm')
    c.t(66, y + 2, '박○○', 'bold', 14, (60, 70, 82, 255), 'lm')
    c.rr(66, y + 14, 236, 112, 12, fill=WHITE)
    # 모자이크 사진
    cols = [(96, 108, 122), (140, 152, 166), (110, 126, 140), (156, 168, 180), (90, 100, 116), (128, 140, 154)]
    for i in range(6):
        for j in range(3):
            c.rr(78 + i * 36, y + 24 + j * 30, 32, 26, 3, fill=cols[(i + j * 2) % 6] + (255,))
    c.t(78 + 6, y + 98, '사진 1장', 'bold', 13, SUB, 'lm')
    c.t(66, y + 132, '오전 6:15', 'semi', 11, (90, 100, 112, 255), 'lm')
    # 메시지 3 (대리점장 - 구역 통합)
    y = 312
    c.rr(160, y - 8, 270, 46, 12, fill=KAKAO)
    c.t(174, y + 15, '구역 통합 정리 전에 다 정리하세요', 'semi', 17, INK, 'lm')
    c.t(W - 26, y + 2, '안읽음', 'bold', 11, (120, 130, 100, 255), 'rm')
    c.t(W - 26, y + 20, '3', 'bold', 14, (190, 120, 0, 255), 'rm')
    return c.save('S33_groupchat')


# ── 7) 전화 통화 화면 UI (S39·S41·S43 / S44 종료) ────────────
def call(timer: str, label: str, name='형님', number='010-****-3821', end=False, variant='S39') -> Path:
    W, H = 380, 152
    c = Canvas(W, H)
    c.shadow(12, 8, W - 24, H - 22, 26)
    c.rr(12, 8, W - 24, H - 22, 26, fill=(22, 32, 46, 240), outline=(70, 92, 116, 255), width=1.5)
    # 아바타
    c.circle(62, 60, 28, fill=(224, 66, 58, 255) if end else (49, 130, 246, 255))
    c.t(62, 60, '형', 'black', 26, WHITE, 'mm')
    c.t(104, 44, name, 'black', 24, WHITE, 'lm')
    c.t(104, 72, label, 'semi', 17, (170, 195, 220, 255) if not end else (255, 170, 160, 255), 'lm')
    c.t(W - 34, 44, timer, 'black', 24, YELLOW if not end else (255, 120, 110, 255), 'rm')
    c.t(W - 34, 72, number, 'semi', 13, (140, 160, 180, 255), 'rm')
    # 하단 컨트롤
    y = 112
    if end:
        c.rr(34, y - 18, W - 68, 30, 15, fill=(84, 34, 38, 255), outline=RED, width=1.5)
        c.t(W // 2, y - 3, '통화 종료', 'bold', 16, (255, 150, 140, 255), 'mm')
    else:
        for i, col in enumerate([(70, 92, 116, 255), (70, 92, 116, 255), (224, 66, 58, 255)]):
            c.circle(62 + i * 42, y, 15, fill=col)
        c.t(62, y, 'M', 'bold', 13, WHITE, 'mm')
        c.t(146, y, '통화 중', 'semi', 14, (150, 175, 200, 255), 'lm')
    return c.save(f'{variant}_call')


# ── 8) 최종 손익 정산 그래픽 (S50~S54) ──────────────────────
def ledger_s50() -> Path:
    W, H = 436, 300
    c = Canvas(W, H)
    c.shadow(10, 8, W - 20, H - 24, 18)
    c.rr(10, 8, W - 20, H - 24, 18, fill=CARD, outline=LINE, width=1.5)
    c.t(34, 40, '위약금 정산', 'black', 24, INK, 'lm')
    c.rr(W - 132, 24, 100, 32, 16, fill=(253, 234, 232, 255))
    c.t(W - 82, 40, '카드 결제', 'bold', 15, RED, 'mm')
    c.line(28, 62, W - 28, 62, LINE, 1.5)
    rows = [('위약금', '500만 원', INK), ('보증금 반환', '−200만 원', SUB)]
    y = 86
    for k, v, col in rows:
        c.t(34, y, k, 'semi', 20, SUB, 'lm')
        c.t(W - 34, y, v, 'bold', 24, col, 'rm')
        y += 42
    c.line(28, 160, W - 28, 160, LINE, 2)
    c.t(34, 192, '카드로 낸 위약금', 'bold', 19, SUB, 'lm')
    c.t(W - 34, 194, '300만 원', 'black', 38, RED, 'rm')
    c.rr(24, 232, W - 48, 26, 8, fill=(253, 234, 232, 255))
    c.t(W // 2, 245, '현금 0원 · 카드 할부 시작', 'bold', 15, (180, 40, 34, 255), 'mm')
    return c.save('S50_ledger')


def ledger_s51() -> Path:
    W, H = 436, 318
    c = Canvas(W, H)
    c.shadow(10, 8, W - 20, H - 24, 18)
    c.rr(10, 8, W - 20, H - 24, 18, fill=CARD, outline=LINE, width=1.5)
    c.t(34, 40, '탑차 매각 정산', 'black', 24, INK, 'lm')
    c.line(28, 62, W - 28, 62, LINE, 1.5)
    rows = [('탑차 매각가', '1,600만 원', INK), ('할부금 상환', '−1,593만 원', SUB)]
    y = 88
    for k, v, col in rows:
        c.t(34, y, k, 'semi', 20, SUB, 'lm')
        c.t(W - 34, y, v, 'bold', 24, col, 'rm')
        y += 44
    c.line(28, 164, W - 28, 164, LINE, 2)
    c.t(34, 194, '남은 돈', 'bold', 19, SUB, 'lm')
    c.t(W - 34, 196, '7만 원', 'black', 40, BLUE, 'rm')
    c.rr(24, 240, W - 48, 40, 10, fill=(228, 240, 255, 255), outline=BLUE, width=1.5)
    c.t(W // 2, 260, '11개월 · 하루 6천 원꼴', 'bold', 15, NAVY, 'mm')
    return c.save('S51_ledger')


def ledger_s52() -> Path:
    W, H = 436, 304
    c = Canvas(W, H)
    c.shadow(10, 8, W - 20, H - 24, 18)
    c.rr(10, 8, W - 20, H - 24, 18, fill=CARD, outline=LINE, width=1.5)
    c.t(34, 40, '11개월 손익', 'black', 24, INK, 'lm')
    c.line(28, 62, W - 28, 62, LINE, 1.5)
    bx0, bw = 34, W - 68
    c.t(bx0, 84, '매출', 'semi', 18, SUB, 'lm')
    c.t(W - bx0, 84, '3,275만 원', 'bold', 24, INK, 'rm')
    c.rr(bx0, 100, bw, 26, 8, fill=BLUE)
    y = 148
    c.t(bx0, y, '순수입', 'semi', 18, SUB, 'lm')
    c.t(W - bx0, y, '906만 원', 'bold', 24, NAVY, 'rm')
    c.rr(bx0, y + 16, bw, 26, 8, fill=CARD2)
    c.rr(bx0, y + 16, int(bw * 906 / 3275), 26, 8, fill=NAVY)
    c.rr(24, 232, W - 48, 52, 12, fill=(230, 238, 248, 255), outline=NAVY, width=1.5)
    c.t(W // 2, 258, '한 달 평균 순수입 82만 원', 'bold', 19, NAVY, 'mm')
    return c.save('S52_ledger')


def ledger_s53() -> Path:
    W, H = 436, 286
    c = Canvas(W, H)
    c.shadow(10, 8, W - 20, H - 24, 18)
    c.rr(10, 8, W - 20, H - 24, 18, fill=CARD, outline=LINE, width=1.5)
    c.t(34, 40, '생활비', 'black', 24, INK, 'lm')
    c.line(28, 62, W - 28, 62, LINE, 1.5)
    c.t(34, 92, '생활비로 나간 돈', 'semi', 19, SUB, 'lm')
    c.t(W - 34, 92, '2,750만 원', 'bold', 26, INK, 'rm')
    c.t(34, 134, '남아 있던 돈', 'semi', 19, SUB, 'lm')
    c.t(W - 34, 134, '1,250만 원', 'bold', 26, INK, 'rm')
    c.t(34, 162, '              ↓', 'semi', 20, SUB, 'lm')
    c.t(34, 184, '남은 잔액', 'bold', 19, SUB, 'lm')
    c.t(W - 34, 186, '0원', 'black', 44, RED, 'rm')
    c.rr(24, 222, W - 48, 32, 8, fill=(253, 234, 232, 255))
    c.t(W // 2, 238, '저축 계좌까지 전부 소진', 'bold', 15, (180, 40, 34, 255), 'mm')
    return c.save('S53_ledger')


def ledger_s54() -> Path:
    W, H = 480, 356
    c = Canvas(W, H)
    c.shadow(12, 10, W - 24, H - 28, 22)
    c.rr(12, 10, W - 24, H - 28, 22, fill=(34, 22, 26, 250), outline=RED, width=3)
    c.t(W // 2, 44, '최종 정산', 'bold', 20, (255, 150, 140, 255), 'mm')
    c.line(36, 66, W - 36, 66, (120, 70, 70, 255), 2)
    rows = [('카드값', '594만 원'), ('위약금', '300만 원')]
    y = 96
    for k, v in rows:
        c.t(40, y, k, 'semi', 21, (230, 220, 220, 255), 'lm')
        c.t(W - 40, y, v, 'bold', 26, WHITE, 'rm')
        y += 44
    c.line(36, 182, W - 36, 182, (120, 70, 70, 255), 2)
    c.t(40, 208, '11개월 뒤 남은 빚', 'bold', 20, (255, 170, 160, 255), 'lm')
    c.t(W - 40, 250, '894만 원', 'black', 62, YELLOW, 'rm')
    c.rr(36, 296, W - 72, 34, 8, fill=(92, 34, 38, 255))
    c.t(W // 2, 313, '투입 5,000만 원 → 빚 894만 원', 'bold', 17, (255, 190, 180, 255), 'mm')
    return c.save('S54_ledger')


ALL = {
    'S09_balance': balance, 'S13_contract': contract, 'S16_app_order': app_order,
    'S23_settlement': settlement, 'S26_receipt': receipt, 'S33_groupchat': groupchat,
    'S39_call': lambda: call('00:07', '통화 중 · 발신', variant='S39'),
    'S41_call': lambda: call('00:26', '통화 중', variant='S41'),
    'S43_call': lambda: call('00:48', '통화 중 · 마지막 말', variant='S43'),
    'S44_call': lambda: call('00:52', '통화 종료', end=True, variant='S44'),
    'S50_ledger': ledger_s50, 'S51_ledger': ledger_s51, 'S52_ledger': ledger_s52,
    'S53_ledger': ledger_s53, 'S54_ledger': ledger_s54,
}


def main():
    for name, fn in ALL.items():
        p = fn()
        im = Image.open(p)
        print('ui', name, im.size, p.stat().st_size, 'B')


if __name__ == '__main__':
    main()
