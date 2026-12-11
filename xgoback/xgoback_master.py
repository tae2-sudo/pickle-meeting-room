#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""xgoback_master.py — 「엑스의 고백」 마스터 파이프라인 (v2.0.0)

태쁘님 2026-12-12 확정 사양 구현:
  ① 스토리·주제 → 주인공 1명 자동 생성(순백 대머리 워잭 + 헤어 파츠)
     → 공용 파츠 템플릿 `assets/characters/{char_id}/` + `index.json` + GitHub 백업 자료로 **무조건 저장**
  ② 분량 3~6분 유연(6분 강제 없음)
  ③ 오열은 2·3·5편 확정 오열 파츠만 (화이트리스트 게이트)
  ④ 조연·소품은 새로 만들거나 공용 저장소에서 불러오기, 새로 만든 것도 저장
  ⑤ 배경·의상은 주제/직업에 맞게, 장면(장소·시간·상황)마다 의상 변경
  ⑥ UI 오버레이 + 컷 효과
  ⑦ 자막은 무조건 8788 밑줄 + 숫자 노랑 + 버건디 화자 칩
  ⑧ 화자별 성우·무음 트림·효과음 금지목록·-14.5 LUFS·QC 게이트
     → 완료 시 확정 오열 썸네일 2종(A/B) + 540p 검수본

사용
  python3 xgoback_master.py char new --id char_ep06 --label "20대 대리" --outfits shirt,casual,suit --hair hair_11_normal
  python3 xgoback_master.py char list
  python3 xgoback_master.py char show --id char_ep06
  python3 xgoback_master.py spec new --out ~/ep06/spec.json --char-id char_ep06 --title "제목"
  python3 xgoback_master.py build --spec ~/ep06/spec.json --out ~/ep06/job.json
  python3 xgoback_master.py gate  --job ~/ep06/job.json
  python3 xgoback_master.py thumbs --job ~/ep06/job.json --outdir ~/ep06/thumbs
  python3 xgoback_master.py run   --spec ~/ep06/spec.json --outdir ~/ep06
  python3 xgoback_master.py selftest

종료코드: 0 PASS · 1 WARN · 2 FAIL · 3 실행오류
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

ENGINE = Path(__file__).resolve().parent
sys.path.insert(0, str(ENGINE))

import xgoback_parts as parts  # noqa: E402

MASTER_TEMPLATE = ENGINE / "templates" / "xgoback_master_template.json"
JOB_TEMPLATE = ENGINE / "templates" / "xgoback_job_template.json"
ACHARS = ENGINE / "assets" / "characters"
INDEX = ACHARS / "index.json"
PRESET_DIR = ENGINE.parent / "presets" / "characters"
HERO = Path(os.path.expanduser("~/ep03_hanwoo/hero"))
HERO_LIP = HERO / "lip"
HAIR_DIR = ENGINE.parent / "assets" / "wojak" / "hair"
THUMB_CRY = ENGINE / "assets" / "thumb_cry_hero.png"
QC = ENGINE / "longform_qc.py"
RENDER = ENGINE / "render_longform.py"

MASTER_VERSION = "2.0.0"
PARTS_VERSION = "1.0.0"

# ── 확정 오열 파츠 화이트리스트 (2·3·5편) ───────────────────────────────
CRY_WHITELIST: Dict[str, str] = {
    "hero/apron_v4_cry": str(HERO / "apron_v4_cry.png"),
    "hero/casual_v4_cry": str(HERO / "casual_v4_cry.png"),
    "hero/jumper_v4_cry": str(HERO / "jumper_v4_cry.png"),
    "hero/shirt_v4_cry": str(HERO / "shirt_v4_cry.png"),
    "hero/suit_v4_cry": str(HERO / "suit_v4_cry.png"),
    "ep02_char/v4_cry": str(Path(os.path.expanduser("~/ep02/assets/char/v4_cry.png"))),
    "ep02_char/v4_cry_waterfall": str(Path(os.path.expanduser("~/ep02/assets/char/v4_cry_waterfall.png"))),
    "thumb_cry_hero": str(THUMB_CRY),
}

# 의상 → 확정 파츠 파일 접두어
OUTFITS: Dict[str, str] = {
    "apron": "apron_v4",
    "casual": "casual_v4",
    "jumper": "jumper_v4",
    "shirt": "shirt_v4",
    "suit": "suit_v4",
}
# 확정 표정 12종 (파일 접미어)
EXPRESSIONS = ["base_smile", "bitter", "cry", "despair", "exhausted", "fluster",
               "insomnia", "nervous", "numb", "rage", "shock", "teary"]
# 엔진 프레임 키 ← 파일 접미어
FRAME_KEY = {"base": "base_smile", "smile": "base_smile", "bitter": "bitter", "cry": "cry",
             "despair": "despair", "exhausted": "exhausted", "fluster": "fluster",
             "insomnia": "insomnia", "nervous": "nervous", "numb": "numb", "rage": "rage",
             "shock": "shock", "teary": "teary"}
RIG_KINDS = ["mouth_open", "mouth_half", "eyes_closed"]

# 효과음 금지 목록 (삐뽀삐뽀·알림음)
SFX_FORBIDDEN = {"alarm_3am", "liquidation_alert", "bank_notify", "kakao_msg",
                 "alarm", "siren", "notification", "kakao"}


# ────────────────────────────── 공통 ──────────────────────────────
def log(msg: str, level: str = "INFO") -> None:
    mark = {"INFO": "·", "WARN": "!", "ERROR": "✗", "STEP": "▶", "OK": "✓"}.get(level, "·")
    stream = sys.stderr if level == "ERROR" else sys.stdout
    print(f"{mark} {msg}", file=stream, flush=True)


def read_json(p: Path) -> dict:
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(p: Path, data: dict, backup: bool = True) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    if backup and p.exists():
        shutil.copy2(p, p.with_suffix(p.suffix + f".bak-{datetime.now():%Y%m%d-%H%M%S}"))
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    tmp.replace(p)


def expand(p) -> Path:
    return Path(os.path.expanduser(str(p)))


def md5_of(p: Path) -> str:
    return parts.md5_of(p)


def run(cmd: List[str], cwd: Optional[Path] = None,
        env: Optional[dict] = None) -> subprocess.CompletedProcess:
    log("$ " + " ".join(str(c) for c in cmd), "INFO")
    e = dict(os.environ)
    if env:
        e.update({k: str(v) for k, v in env.items()})
    return subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None,
                          text=True, capture_output=True, env=e)


# ────────────────────────────── 주인공 파츠 생성 ──────────────────────────────
def _theme_plan(theme: str) -> dict:
    """주제 문자열 → 의상·머리 추천(결정적 규칙표). AI 팀장 없이도 같은 결과."""
    t = (theme or "").lower()
    plan = {"outfits": ["shirt", "casual"], "hair": "hair_11_normal"}
    table = [
        (("코인", "주식", "투자", "롱", "빚", "대출", "금리", "영끌"), ["shirt", "casual", "suit"], "hair_11_normal"),
        (("배달", "대리", "편의점", "알바", "야간"), ["casual", "jumper"], "hair_2_bangs"),
        (("치킨", "식당", "자영업", "가게", "장사"), ["apron", "casual"], "hair_9_leafperm"),
        (("회사", "직장", "승진", "해고", "구조조정"), ["shirt", "suit"], "hair_11_normal"),
        (("아파트", "집", "전세", "월세", "이사"), ["casual", "shirt"], "hair_4_bowl"),
        (("노후", "은퇴", "연금", "부모"), ["casual", "coat"], "hair_7_orig"),
    ]
    for keys, outfits, hair in table:
        if any(k in theme for k in keys):
            plan = {"outfits": outfits, "hair": hair}
            break
    plan["outfits"] = [o for o in plan["outfits"] if o in OUTFITS] or ["shirt", "casual"]
    return plan


def _hair_path(name: str) -> Path:
    p = expand(name)
    if p.exists():
        return p
    cand = HAIR_DIR / f"{name}.png"
    if cand.exists():
        return cand
    cand = HAIR_DIR / name
    if cand.exists():
        return cand
    raise FileNotFoundError(f"머리 파츠를 찾지 못했습니다: {name} ({HAIR_DIR})")


def _preview_sheet(images: List[Tuple[str, Image.Image]], out: Path, pad: int = 8) -> None:
    H = 300
    tiles = []
    for name, im in images:
        t = im.copy()
        t.thumbnail((H * 3, H))
        tiles.append((name, t))
    W = sum(t.width for _, t in tiles) + pad * (len(tiles) + 1)
    sheet = Image.new("RGB", (W, H + 24), (175, 175, 175))
    d = ImageDraw.Draw(sheet)
    x = pad
    for name, t in tiles:
        sheet.paste(t, (x, 22), t)
        d.text((x + 2, 5), name[:26], fill=(0, 0, 0))
        x += t.width + pad
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=86)


PARTS_INDEX = ACHARS / "parts_index.json"


def parts_load() -> dict:
    if PARTS_INDEX.exists():
        try:
            return read_json(PARTS_INDEX)
        except Exception:  # noqa: BLE001
            pass
    return {"meta": {"name": "xgoback_parts_index", "version": "1.0.0", "updated": ""},
            "parts": []}


def parts_upsert(entry: dict) -> None:
    idx = parts_load()
    items = [p for p in idx.get("parts", []) if p.get("id") != entry["id"]]
    items.append(entry)
    idx["parts"] = sorted(items, key=lambda p: (p.get("kind", ""), p.get("id", "")))
    idx["meta"]["updated"] = datetime.now().isoformat(timespec="seconds")
    idx["meta"]["count"] = len(items)
    write_json(PARTS_INDEX, idx, backup=False)


def part_save(args) -> int:
    """조연·소품·배경 파츠를 공용 저장소에 저장한다(새로 만든 것도 재사용)."""
    src = expand(args.file)
    if not src.exists():
        log(f"파일이 없습니다: {src}", "ERROR")
        return 3
    kind = args.kind
    pid = args.id or f"{kind}_{src.stem}"
    if not re.match(r"^[A-Za-z0-9_/-]{2,60}$", pid):
        log(f"part id 형식 오류: {pid}", "ERROR")
        return 3
    dst_dir = ACHARS / "_parts" / kind
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{pid.split('/')[-1]}{src.suffix.lower()}"
    shutil.copy2(src, dst)
    entry = {"id": pid, "kind": kind, "name": args.name or pid, "desc": args.desc or "",
             "path": str(dst), "md5": md5_of(dst), "bytes": dst.stat().st_size,
             "created": datetime.now().isoformat(timespec="seconds"),
             "source": str(src)}
    parts_upsert(entry)
    (dst_dir / f"{pid.split('/')[-1]}.json").write_text(
        json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"파츠 저장: {dst} · id={pid} kind={kind}", "OK")
    print(json.dumps(entry, ensure_ascii=False))
    return 0


def part_list(args) -> int:
    idx = parts_load()
    items = [p for p in idx.get("parts", []) if not args.kind or p.get("kind") == args.kind]
    if not items:
        log("저장된 파츠가 없습니다 — `part save` 로 추가하세요", "WARN")
        return 1
    for p in items:
        print(f"{p.get('kind',''):6s} {p['id']:28s} {p.get('name',''):20s} {p.get('path','')}")
    return 0


def index_load() -> dict:
    if INDEX.exists():
        try:
            return read_json(INDEX)
        except Exception:  # noqa: BLE001
            pass
    return {"meta": {"name": "xgoback_character_index", "version": PARTS_VERSION,
                     "updated": "", "path": str(ACHARS)}, "characters": []}


def index_upsert(entry: dict) -> None:
    idx = index_load()
    items = [c for c in idx.get("characters", []) if c.get("id") != entry["id"]]
    items.append(entry)
    items.sort(key=lambda c: c.get("created", ""))
    idx["characters"] = items
    idx.setdefault("meta", {})["updated"] = datetime.now().isoformat(timespec="seconds")
    idx["meta"]["count"] = len(items)
    write_json(INDEX, idx, backup=False)


def char_new(args) -> int:
    t0 = time.time()
    theme = args.theme or ""
    plan = _theme_plan(theme)
    char_id = args.id or ("char_" + (re.sub(r"[^A-Za-z0-9]+", "_", theme).strip("_")[:16] or "new")
                          + "_" + datetime.now().strftime("%m%d%H%M"))
    if not re.match(r"^[A-Za-z0-9_-]{3,40}$", char_id):
        log(f"char_id 형식이 잘못됐습니다: {char_id}", "ERROR")
        return 3
    cdir = ACHARS / char_id
    if cdir.exists() and not args.force:
        log(f"이미 있는 주인공입니다: {cdir} (덮어쓰려면 --force)", "ERROR")
        return 2

    outfits = [o.strip() for o in (args.outfits.split(",") if args.outfits else plan["outfits"]) if o.strip()]
    bad = [o for o in outfits if o not in OUTFITS]
    if bad:
        log(f"모르는 의상: {bad} (가능: {', '.join(OUTFITS)})", "ERROR")
        return 3
    try:
        hair_path = _hair_path(args.hair or plan["hair"])
    except FileNotFoundError as e:
        log(str(e), "ERROR")
        return 3

    hair = Image.open(hair_path).convert("RGBA")
    label = args.label or theme or char_id
    frames_dir = cdir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    (cdir / "hair").mkdir(parents=True, exist_ok=True)
    shutil.copy2(hair_path, cdir / "hair" / hair_path.name)

    preset: dict = {
        "name": char_id, "label": label, "version": PARTS_VERSION,
        "created": datetime.now().isoformat(timespec="seconds"),
        "theme": theme,
        "base": "순백 대머리 워잭(두개골 윤곽 복원 v2) + 헤어 파츠",
        "hair": {"id": hair_path.stem, "src": f"hair/{hair_path.name}", "md5": md5_of(hair_path),
                 "width_ratio": args.width_ratio, "hairline": args.hairline},
        "scale": 1.19, "side": "right", "bottom_ratio": 1.24,
        "cry_policy": "confirmed_only",
        "outfits": {},
        "cry": {},
        "frames": {},
    }

    previews: List[Tuple[str, Image.Image]] = []
    for outfit in outfits:
        prefix = OUTFITS[outfit]
        src_map: Dict[str, Path] = {}
        for key, suffix in FRAME_KEY.items():
            p = HERO / f"{prefix}_{suffix}.png"
            if p.exists():
                src_map.setdefault(key, p)
        if "base" not in src_map:
            log(f"{outfit}: 확정 파츠가 없습니다 ({prefix}_base_smile.png)", "ERROR")
            return 3
        # 공통 마스크·머리 스펙은 base 프레임에서 한 번만 계산
        base_im = Image.open(src_map["base"]).convert("RGBA")
        metrics = parts.head_metrics(base_im)
        bald0, mask = parts.baldify(base_im, metrics=metrics)
        spec = parts.hair_spec(bald0, hair, width_ratio=args.width_ratio,
                               hairline=args.hairline, metrics=metrics)
        if args.dx or args.dy:
            spec = dict(spec)
            spec["ax"] = round(spec["ax"] + args.dx, 6)
            spec["ay"] = round(spec["ay"] + args.dy, 6)
        hair_md5 = md5_of(hair_path)

        outdir = frames_dir / outfit
        outdir.mkdir(parents=True, exist_ok=True)
        made: Dict[str, str] = {}
        cry_md5 = ""
        for key, src in src_map.items():
            im, _ = parts.baldify(parts.strip_inner_ghost(Image.open(src).convert("RGBA")),
                                  mask=mask, metrics=metrics)
            im = parts.apply_hair(im, hair, spec)
            if args.height and im.height != args.height:
                r = args.height / im.height
                im = im.resize((max(1, int(im.width * r)), args.height), Image.LANCZOS)
            dst = outdir / f"{key}.png"
            im.save(dst, optimize=True)
            made[key] = str(dst)
            if key == "cry":
                cry_md5 = md5_of(dst)
        # 리깅(입·눈) 파츠 — 있으면 함께 굽는다
        for rig in RIG_KINDS:
            src = HERO_LIP / f"{prefix}_base_neutral_{rig}.png"
            if not src.exists():
                continue
            im, _ = parts.baldify(parts.strip_inner_ghost(Image.open(src).convert("RGBA")),
                                  mask=mask, metrics=metrics)
            im = parts.apply_hair(im, hair, spec)
            if args.height and im.height != args.height:
                r = args.height / im.height
                im = im.resize((max(1, int(im.width * r)), args.height), Image.LANCZOS)
            dst = outdir / f"{rig}.png"
            im.save(dst, optimize=True)
            made[rig] = str(dst)

        outfit_files = {k: f"frames/{outfit}/{Path(v).name}" for k, v in made.items()}
        preset["outfits"][outfit] = {
            "label": f"{label} · {outfit}",
            "preset_name": f"{char_id}__{outfit}",
            "frames": outfit_files,
            "source_parts": {k: str(v) for k, v in src_map.items()},
            "hair_spec": {k: spec[k] for k in ("w", "ax", "ay", "rot")},
            "md5": {k: md5_of(Path(v)) for k, v in made.items()},
        }
        cry_src_id = f"hero/{outfit}_v4_cry"
        preset["cry"][outfit] = {"source_id": cry_src_id, "source": str(HERO / f"{prefix}_cry.png"),
                                 "source_md5": md5_of(HERO / f"{prefix}_cry.png"),
                                 "frame_md5": cry_md5}
        preset["frames"].update({f"{outfit}/{k}": v for k, v in outfit_files.items()})
        previews.append((f"{outfit} (base)", Image.open(outdir / "base.png")))
        if (outdir / "cry.png").exists():
            previews.append((f"{outfit} (cry)", Image.open(outdir / "cry.png")))

    # 프리셋 shim — 엔진은 presets/characters/<이름> 만 찾으므로 절대경로 shim 을 만든다
    for outfit, info in preset["outfits"].items():
        name = info["preset_name"]
        shim_dir = PRESET_DIR / name
        shim_dir.mkdir(parents=True, exist_ok=True)
        shim = {
            "name": name, "label": info["label"], "scale": preset["scale"],
            "side": preset["side"], "bottom_ratio": preset["bottom_ratio"],
            "parts_dir": str(cdir), "char_id": char_id, "outfit": outfit,
            "frames": {k: str(cdir / v) for k, v in info["frames"].items()},
        }
        write_json(shim_dir / "preset.json", shim, backup=False)

    _preview_sheet(previews, cdir / "preview.jpg")
    if (cdir / "cry.png").exists() is False and preset["outfits"]:
        pass
    write_json(cdir / "preset.json", preset, backup=False)
    (cdir / "CHAR.md").write_text(
        f"# {label} ({char_id})\n\n"
        f"- 생성: {preset['created']} · 주제: {theme or '-'}\n"
        f"- 베이스: 순백 대머리 워잭(두개골 윤곽 복원 v2) + `{hair_path.name}`\n"
        f"- 의상: {', '.join(preset['outfits'])}\n"
        f"- 오열: 확정 오열 파츠만 (`hero/<outfit>_v4_cry`) — 새 오열 생성 금지\n"
        f"- 엔진 프리셋: " + ", ".join(i['preset_name'] for i in preset['outfits'].values()) + "\n"
        f"- 재사용: `python3 xgoback_master.py char show --id {char_id}` 로 프레임·스펙 확인\n",
        encoding="utf-8")
    (cdir / "backup.json").write_text(json.dumps({
        "char_id": char_id, "preset": preset, "index_entry": {
            "id": char_id, "label": label, "theme": theme,
            "outfits": list(preset["outfits"]), "hair": preset["hair"],
            "cry_sources": {k: v["source_id"] for k, v in preset["cry"].items()},
            "created": preset["created"], "frames": len(preset["frames"]),
            "path": str(cdir),
        }}, ensure_ascii=False, indent=1), encoding="utf-8")

    index_upsert({
        "id": char_id, "label": label, "theme": theme,
        "outfits": list(preset["outfits"]), "hair": preset["hair"],
        "cry_sources": {k: v["source_id"] for k, v in preset["cry"].items()},
        "created": preset["created"], "frames": len(preset["frames"]),
        "frames_dir": str(frames_dir), "preview": str(cdir / "preview.jpg"),
        "presets": [i["preset_name"] for i in preset["outfits"].values()],
        "backup": {"github_path": f"xgoback/assets/characters/{char_id}",
                   "files": ["preset.json", "backup.json", "CHAR.md", "preview.jpg", "hair/"]},
    })
    log(f"주인공 저장: {cdir} · 프레임 {len(preset['frames'])}장 · {time.time() - t0:.0f}s", "OK")
    log(f"프리뷰: {cdir / 'preview.jpg'} · 인덱스: {INDEX}", "OK")
    print(json.dumps({"char_id": char_id, "dir": str(cdir), "outfits": list(preset["outfits"]),
                      "preview": str(cdir / "preview.jpg")}, ensure_ascii=False))
    return 0


def cmd_char_list(args) -> int:
    idx = index_load()
    items = idx.get("characters", [])
    if not items:
        log("저장된 주인공이 없습니다. `char new` 로 만드세요", "WARN")
        return 1
    for c in items:
        print(f"{c['id']:28s} {c.get('label', ''):22s} outfits={','.join(c.get('outfits', []))} "
              f"hair={c.get('hair', {}).get('id', '-')} frames={c.get('frames', 0)} {c.get('created', '')}")
    return 0


def cmd_char_show(args) -> int:
    cdir = ACHARS / args.id
    p = cdir / "preset.json"
    if not p.exists():
        log(f"없는 주인공: {args.id}", "ERROR")
        return 2
    data = read_json(p)
    print(json.dumps(data, ensure_ascii=False, indent=1))
    return 0


# ────────────────────────────── spec/build ──────────────────────────────
def spec_new(args) -> int:
    if not MASTER_TEMPLATE.exists():
        log(f"마스터 템플릿이 없습니다: {MASTER_TEMPLATE}", "ERROR")
        return 3
    spec = read_json(MASTER_TEMPLATE)
    spec.pop("_master", None)
    spec["title"] = args.title or ""
    spec["master"]["theme"] = args.theme or ""
    spec["master"]["protagonist"]["char_id"] = args.char_id or ""
    if args.char_id:
        p = ACHARS / args.char_id / "preset.json"
        if p.exists():
            spec["master"]["protagonist"]["label"] = read_json(p).get("label", "")
    if args.seconds:
        spec["master"]["duration"]["target_s"] = args.seconds
    tmp = {
        "title": spec["title"],
        "voice": spec["voice"], "speed": spec["speed"],
        "scenes": [
            {"id": "S01", "text": "3~6분 분량 대본을 여기에. 숫자는 그대로 씁니다.",
             "tts_text": "", "speaker": "", "seconds": 4.5,
             "image": "ep02_bg/BG07", "outfit": "", "place": "사무실", "time": "낮",
             "expression": "base", "is_cry": False, "kenburns": "in"},
        ],
    }
    for k in ("voice", "speed"):
        spec[k] = tmp[k]
    spec["scenes"] = tmp["scenes"]
    if args.char_id:
        p = ACHARS / args.char_id / "preset.json"
        if p.exists():
            outfits = list(read_json(p).get("outfits", {}))
            if outfits:
                spec["scenes"][0]["outfit"] = outfits[0]
    write_json(expand(args.out), spec, backup=False)
    log(f"스펙 양식: {expand(args.out)} — scenes 를 채우고 build 하세요", "OK")
    return 0


SFX_BANK = ENGINE / "assets" / "xgoback_sfx_bank.json"
SFX_DIRS = [ENGINE / "sfx", ENGINE.parent / "render" / "sfx"]


def _sfx_bank() -> dict:
    try:
        return (read_json(SFX_BANK).get("presets") or {}) if SFX_BANK.exists() else {}
    except Exception:  # noqa: BLE001
        return {}


def _sfx_exists(name: str) -> bool:
    for d in SFX_DIRS:
        for ext in (".mp3", ".wav", ".m4a", ".ogg"):
            p = d / f"{name}{ext}"
            if p.exists() and p.stat().st_size > 500:
                return True
    return False


def _resolve_sfx(spec):
    """장면 sfx 이름 → 엔진이 실제로 찾는 파일명.

    뱅크 프리셋 이름(heartbeat·drum_tension·paper …)을 파일명(heartbeat_tense …)으로 바꾼다.
    원래 이름의 파일이 이미 있으면 그대로 둔다. 둘 다 없으면 경고를 남긴다(조용히 사라지지 않게).
    """
    items = spec if isinstance(spec, list) else [spec]
    out = []
    bank = _sfx_bank()
    for it in items:
        if isinstance(it, dict):
            name = str(it.get("name") or it.get("sfx") or "").strip()
            d = dict(it)
        else:
            name, d = str(it or "").strip(), {"name": str(it or "").strip()}
        if not name:
            continue
        if not _sfx_exists(name):
            alt = (bank.get(name) or {}).get("file")
            if alt and _sfx_exists(str(alt)):
                d["name"] = str(alt)
            else:
                log(f"[sfx] 효과음 '{name}' 파일을 찾지 못했습니다(assets/sfx·engine/sfx) — 버립니다", "WARN")
                continue
        else:
            d["name"] = name
        out.append(d)
    if not out:
        return None
    return out[0] if len(out) == 1 else out


def _job_char_map(job: dict) -> dict:
    return job.get("characters") if isinstance(job.get("characters"), dict) else {}


def build(args) -> int:
    spec_path = expand(args.spec)
    spec = read_json(spec_path)
    master = spec.get("master") or {}
    proto = (master.get("protagonist") or {})
    char_id = (proto.get("char_id") or "").strip()
    issues: List[Tuple[str, str, str]] = []   # (level, rule, msg)

    if not char_id:
        issues.append(("FAIL", "protagonist", "master.protagonist.char_id 가 비었습니다 — `char new` 로 주인공을 만들고 넣으세요"))
    cpreset = None
    if char_id:
        cp = ACHARS / char_id / "preset.json"
        if not cp.exists():
            issues.append(("FAIL", "parts_saved", f"주인공 파츠가 저장돼 있지 않습니다: {cp}"))
        else:
            cpreset = read_json(cp)

    job = copy.deepcopy(read_json(MASTER_TEMPLATE))
    job.pop("_master", None)
    for k in ("title", "voice", "speed", "notice", "bgm", "channel", "tts"):
        if k in spec and spec[k] not in (None, ""):
            job[k] = spec[k]
    job["title"] = (spec.get("title") or "").strip()
    job["master"] = master or job.get("master", {})
    job["characters"] = {}

    # 뱅크 id 해석 (make_xgoback 과 같은 규칙)
    mk = _mk()
    idx = mk.bank_index() if mk else {}

    scenes_out: List[dict] = []
    total = 0.0
    outfits_used: List[str] = []
    cry_scenes: List[str] = []
    for i, s in enumerate(spec.get("scenes") or [], 1):
        sid = str(s.get("id") or f"S{i:02d}")
        text = (s.get("text") or "").strip()
        tts = (s.get("tts_text") or "").strip() or text
        image = mk.resolve_image(s.get("image", ""), idx) if mk else (s.get("image") or "")
        outfit = (s.get("outfit") or "").strip()
        if not outfit and cpreset:
            keys = list((cpreset.get("outfits") or {}))
            outfit = keys[0] if keys else ""
        preset_name = f"{char_id}__{outfit}" if (char_id and outfit) else ""
        expr = (s.get("expression") or "base").strip()
        is_cry = bool(s.get("is_cry")) or expr in ("cry", "오열")
        if is_cry:
            expr = "cry"
            cry_scenes.append(sid)
        sec = s.get("seconds")
        try:
            sec = float(sec) if sec not in (None, "") else None
        except (TypeError, ValueError):
            sec = None
        if not sec or sec <= 0:
            sec = max(2.0, min(8.0, round(len(re.sub(r"\s+", "", tts)) / 4.6 + 0.6, 1)))
        total += sec
        if outfit and outfit not in outfits_used:
            outfits_used.append(outfit)
        sc = {
            "id": sid, "text": text, "tts_text": tts,
            "speaker": s.get("speaker", "") or "",
            "image": image, "seconds": round(sec, 2),
            "kenburns": s.get("kenburns", "in") or "in",
            "char": preset_name or "none",
            "expressions": {preset_name: expr} if preset_name else {},
            "place": s.get("place", ""), "time": s.get("time", ""),
            "outfit": outfit, "master_expr": expr,
        }
        voice = s.get("voice") or (master.get("voices") or {}).get(sc.get("speaker") or "")
        if voice:
            sc["voice"] = voice
        if s.get("speed"):
            sc["speed"] = s["speed"]
        if s.get("char2"):
            sc["char2"] = str(s["char2"])
            sc["side2"] = s.get("side2") or "left"
        ovs = []
        if s.get("overlay"):
            ovs.append(s["overlay"])
        if s.get("fx"):
            fx = str(s["fx"]).strip()
            fmap = {"flash": "fx_flash_white.png", "impact": "fx_impact_lines.png",
                    "impact_dark": "fx_impact_lines_dark.png", "vignette": "fx_vignette.png"}
            fname = fmap.get(fx, fx if fx.endswith(".png") else "")
            if fname:
                ovs.append({"src": str(ENGINE / "assets" / "fx" / fname), "pos": "center",
                            "fit": "cover", "w_ratio": 1.0, "h_ratio": 1.0, "margin": 0.0,
                            "border": 0, "shadow": False, "radius": 0,
                            "start": 0.0, "end": float(s.get("fx_end") or 0.5),
                            "fade": 0.12, "opacity": float(s.get("fx_opacity") or 0.75)})
                sc["fx"] = fx
        if len(ovs) == 1:
            sc["overlay"] = ovs[0]
        elif ovs:
            sc["overlays"] = ovs
        if s.get("sfx"):
            sc["sfx"] = _resolve_sfx(s["sfx"])
        scenes_out.append(sc)

    # 조연·소품: master.side_characters 로 선언한 캐릭터는 job.characters 에 등록
    sides = []
    for sc in (master.get("side_characters") or []):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("id") or "").strip()
        preset_name = str(sc.get("preset") or sid).strip()
        if not sid or not preset_name:
            continue
        sides.append(sid)
        job["characters"][sid] = {"preset": preset_name,
                                  "side": sc.get("side") or "left",
                                  "scale": sc.get("scale") or cpreset and cpreset.get("scale") or 1.19,
                                  "bottom_ratio": sc.get("bottom_ratio") or 1.24}

    if cpreset and char_id:
        for outfit in outfits_used:
            if outfit not in (cpreset.get("outfits") or {}):
                issues.append(("FAIL", "protagonist",
                               f"주인공 {char_id} 에 '{outfit}' 의상 파츠가 없습니다 — `char new --outfits` 로 추가"))
                continue
            pname = f"{char_id}__{outfit}"
            job["characters"][pname] = {"preset": pname, "scale": cpreset.get("scale", 1.19),
                                        "side": cpreset.get("side", "right"),
                                        "bottom_ratio": cpreset.get("bottom_ratio", 1.24)}

    job["scenes"] = scenes_out
    expect = total + float(job.get("scene_gap", 0.45)) * len(scenes_out) + float(job.get("end_tail_s", 2.0))
    dur = (master.get("duration") or {})
    lo, hi = float(dur.get("min_s", 180)), float(dur.get("max_s", 360))
    if expect < lo:
        issues.append(("FAIL", "duration", f"예상 길이 {expect:.0f}초 — {lo:.0f}초(3분) 미만. 컷을 늘리세요"))
    elif expect > hi:
        issues.append(("FAIL", "duration", f"예상 길이 {expect:.0f}초 — {hi:.0f}초(6분) 초과. 컷을 줄이세요"))
    elif expect < 200 or expect > 330:
        issues.append(("WARN", "duration", f"예상 길이 {expect:.0f}초 — 권장 200~330초 밖(허용 180~360)"))

    if len(outfits_used) < 2 and len(scenes_out) >= 8:
        issues.append(("FAIL", "outfit_change",
                       f"의상이 {len(outfits_used)}벌뿐입니다 — 장면(장소·시간)마다 의상이 바뀌어야 합니다"))
    run_outfit, run_len, prev = None, 0, None
    for sc in scenes_out:
        same = prev is not None and prev.get("outfit") == sc.get("outfit")
        run_len = run_len + 1 if same else 1
        run_outfit = sc.get("outfit")
        if prev is not None and sc.get("place") != prev.get("place") and run_len >= 3:
            issues.append(("WARN", "outfit_change",
                           f"{sc['id']}: 장소가 바뀌었는데 '{run_outfit}' 의상이 {run_len}컷째 이어집니다"))
        prev = sc

    job["_build"] = {
        "tool": "xgoback_master.py", "version": MASTER_VERSION,
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "spec": str(spec_path), "char_id": char_id,
        "cuts": len(scenes_out), "seconds_sum": round(total, 1),
        "expected_duration": round(expect, 1), "outfits": outfits_used,
        "cry_scenes": cry_scenes,
    }
    out = expand(args.out)
    write_json(out, job, backup=True)
    log(f"빌드: 컷 {len(scenes_out)} · 예상 {expect:.0f}초({int(expect // 60)}:{int(expect % 60):02d}) "
        f"· 의상 {','.join(outfits_used) or '-'} · 오열 {len(cry_scenes)}컷", "OK")
    fails = [i for i in issues if i[0] == "FAIL"]
    for lvl, rule, msg in issues:
        log(f"[{rule}] {msg}", "ERROR" if lvl == "FAIL" else "WARN")
    return 2 if fails else 0


# ────────────────────────────── 게이트 ──────────────────────────────
def _mk():
    """make_xgoback.py 를 모듈로 로드(빌더 재사용 — 중복 구현 금지)."""
    p = ENGINE / "make_xgoback.py"
    if not p.exists():
        return None
    spec = importlib.util.spec_from_file_location("make_xgoback", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore
    return mod


def _preset_of(preset_name: str) -> Optional[dict]:
    shim = PRESET_DIR / preset_name / "preset.json"
    if not shim.exists():
        return None
    try:
        data = read_json(shim)
    except Exception:  # noqa: BLE001
        return None
    cid = data.get("char_id")
    if cid:
        cp = ACHARS / cid / "preset.json"
        if cp.exists():
            return read_json(cp)
    return data


def _white_ratio(path: Path) -> float:
    """프레임에서 순백(#FFFFFF 근처) 비율(0~1). 규칙 4와 같은 기준."""
    try:
        im = Image.open(path).convert("RGBA")
        im.thumbnail((256, 452))
        px = list(im.getdata())
        if not px:
            return 0.0
        white = sum(1 for r, g, b, a in px if a > 40 and r > 246 and g > 246 and b > 246)
        return white / len(px)
    except Exception:  # noqa: BLE001
        return 0.0


def master_rules(job: dict) -> List[Tuple[str, str, str]]:
    """마스터 규칙 8종 — (level, rule, message)."""
    out: List[Tuple[str, str, str]] = []
    master = job.get("master") or {}
    scenes = job.get("scenes") or []
    char_id = ((master.get("protagonist") or {}).get("char_id") or "").strip()

    # 1) 분량 3~6분
    secs = sum(float(s.get("seconds") or 0) for s in scenes)
    expect = secs + float(job.get("scene_gap", 0.45)) * len(scenes) + float(job.get("end_tail_s", 2.0))
    if expect < 180 or expect > 360:
        out.append(("FAIL", "duration", f"예상 길이 {expect:.0f}초 — 180~360초 밖"))
    elif expect < 200 or expect > 330:
        out.append(("WARN", "duration", f"예상 길이 {expect:.0f}초 — 권장 200~330초 밖"))

    # 2) 주인공 일관성
    if not char_id:
        out.append(("FAIL", "protagonist", "master.protagonist.char_id 없음"))
    else:
        cdir = ACHARS / char_id
        if not (cdir / "preset.json").exists():
            out.append(("FAIL", "parts_saved", f"주인공 파츠 미저장: {cdir}"))
        idx = index_load()
        if char_id not in [c.get("id") for c in idx.get("characters", [])]:
            out.append(("FAIL", "parts_saved", f"index.json 에 {char_id} 없음"))
        declared = set(_job_char_map(job))
        families = set()
        for sc in scenes:
            for key in ("char", "char2"):
                c = str(sc.get(key) or "none")
                if c == "none":
                    continue
                if c.startswith(char_id):
                    families.add(c.split("__")[0])
                elif c in declared:
                    continue          # 선언된 조연 — 허용
                else:
                    out.append(("FAIL", "protagonist",
                                f"{sc.get('id')}: 선언되지 않은 캐릭터 '{c}' (조연은 master.side_characters 에 등록)"))
        if len(families) > 1:
            out.append(("FAIL", "protagonist", f"주인공 계열이 {len(families)}개 섞였습니다: {', '.join(sorted(families))}"))

    # 3) 오열 화이트리스트
    cry_ids = set((master.get("cry_policy") or {}).get("allowed_ids") or CRY_WHITELIST)
    for sc in scenes:
        exprs = sc.get("expressions") or {}
        expr = str(sc.get("master_expr") or next(iter(exprs.values()), "") or "")
        if expr != "cry":
            continue
        cname = str(sc.get("char") or "")
        pre = _preset_of(cname) if cname else None
        outfit = str(sc.get("outfit") or "")
        cry_info = ((pre or {}).get("cry") or {}).get(outfit) if pre else None
        if not cry_info:
            out.append(("FAIL", "cry_whitelist", f"{sc.get('id')}: 오열인데 확정 오열 파츠 정보가 없습니다"))
            continue
        if cry_info.get("source_id") not in cry_ids:
            out.append(("FAIL", "cry_whitelist",
                        f"{sc.get('id')}: 오열 파츠 '{cry_info.get('source_id')}' 는 확정 목록에 없습니다"))
        src = Path(str(cry_info.get("source", "")))
        if src.exists() and cry_info.get("source_md5") and md5_of(src) != cry_info["source_md5"]:
            out.append(("FAIL", "cry_whitelist", f"{sc.get('id')}: 확정 오열 원본이 바뀌었습니다({src.name})"))

    # 4) 의상 변화
    outs = []
    for sc in scenes:
        o = str(sc.get("outfit") or "")
        if o and o not in outs:
            outs.append(o)
    if len(scenes) >= 8 and len(outs) < 2:
        out.append(("FAIL", "outfit_change", f"의상 {len(outs)}벌 — 장면마다 의상이 바뀌어야 합니다"))
    prev, run_len = None, 0
    for sc in scenes:
        same = prev is not None and prev.get("outfit") == sc.get("outfit")
        run_len = run_len + 1 if same else 1
        if prev is not None and sc.get("place") != prev.get("place") and run_len >= 3:
            out.append(("WARN", "outfit_change",
                        f"{sc.get('id')}: 장소 변경에도 '{sc.get('outfit')}' 의상 {run_len}컷째"))
        prev = sc

    # 5) 자막 규칙
    if str(job.get("sub_style") or "") != "underline":
        out.append(("FAIL", "subtitles", f"sub_style='{job.get('sub_style')}' — underline 이어야 합니다"))
    if not job.get("highlight_numbers"):
        out.append(("FAIL", "subtitles", "highlight_numbers 가 꺼져 있습니다(숫자 노란색 규칙)"))
    if str(job.get("number_color") or "").upper() != "#FFD400":
        out.append(("FAIL", "subtitles", f"number_color={job.get('number_color')} — #FFD400 이어야 합니다"))
    if str(job.get("speaker_color") or "").upper() != "#8A3E4A":
        out.append(("FAIL", "subtitles", f"speaker_color={job.get('speaker_color')} — #8A3E4A(버건디) 이어야 합니다"))

    # 6) 오디오 정책
    pol = master.get("audio") or {}
    for sc in scenes:
        sfx = sc.get("sfx")
        items = sfx if isinstance(sfx, list) else ([sfx] if sfx else [])
        if len(items) > int(pol.get("sfx_max_per_scene", 1)):
            out.append(("FAIL", "audio_policy", f"{sc.get('id')}: 효과음 {len(items)}개 — 1개까지"))
        for it in items:
            name = (it.get("name") if isinstance(it, dict) else str(it)) or ""
            vol = float(it.get("volume", 0) or 0) if isinstance(it, dict) else 0.0
            if re.sub(r"[^a-z0-9_]", "", name.lower()) in SFX_FORBIDDEN:
                out.append(("FAIL", "audio_policy", f"{sc.get('id')}: 금지 효과음 '{name}'(삐뽀삐뽀·알림음)"))
            if vol > float(pol.get("sfx_max_volume", 0.10)) + 1e-6:
                out.append(("FAIL", "audio_policy", f"{sc.get('id')}: 효과음 볼륨 {vol} — {pol.get('sfx_max_volume', 0.10)} 이하"))

    # 7) UI 오버레이
    ov = 0
    for sc in scenes:
        if sc.get("overlay") or sc.get("overlays"):
            ov += 1
    if ov < int((master.get("ui") or {}).get("min_overlays", 1)):
        out.append(("WARN", "ui", f"오버레이가 {ov}컷뿐 — 시인성용 UI 카드/컷 효과를 넣으세요"))

    # 7-2) 순백 피부 — 캐릭터를 엔진이 합성하는 job 은 배경이 아니라 주인공 프레임에서 확인
    if char_id:
        cp = ACHARS / char_id / "preset.json"
        if cp.exists():
            pre = read_json(cp)
            checked = 0
            for outfit, info in (pre.get("outfits") or {}).items():
                f = ACHARS / char_id / str(info.get("frames", {}).get("base", ""))
                if not f.exists():
                    continue
                checked += 1
                if _white_ratio(f) < 0.0005:
                    out.append(("FAIL", "skin_white",
                                f"{char_id}/{outfit}: 순백 피부 비율 {_white_ratio(f) * 100:.3f}% — 피부는 #FFFFFF"))
            if checked == 0:
                out.append(("WARN", "skin_white", "주인공 프레임을 찾지 못해 순백 피부 검사 못 함"))

    # 8) 자막이 빈 컷·이미지 없음
    for sc in scenes:
        if not (sc.get("text") or "").strip():
            out.append(("FAIL", "subtitles", f"{sc.get('id')}: 자막(text)이 비었습니다"))
    return out


def gate(args) -> int:
    job_path = expand(args.job)
    job = read_json(job_path)
    issues = master_rules(job)
    rc = 0
    for lvl, rule, msg in issues:
        log(f"[{rule}] {msg}", "ERROR" if lvl == "FAIL" else "WARN")
    if any(i[0] == "FAIL" for i in issues):
        rc = 2
    elif issues:
        rc = 1
    # 엔진 QC(precheck) — 통합 게이트
    if not args.no_qc and QC.exists():
        cmd = [sys.executable, str(QC), "precheck", "--job", str(job_path)]
        composites = bool(job.get("characters"))
        if args.no_images or composites:
            cmd.append("--no-images")
        if args.no_audio:
            cmd.append("--no-audio")
        r = run(cmd)
        tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
        for line in tail[-8:]:
            print("   " + line)
        if r.returncode == 2:
            log("엔진 QC(precheck) FAIL", "ERROR")
            rc = 2
        elif r.returncode == 1 and rc == 0:
            rc = 1
        else:
            log("엔진 QC(precheck) PASS", "OK")
    report = {"tool": "xgoback_master.gate", "version": MASTER_VERSION,
              "job": str(job_path), "at": datetime.now().isoformat(timespec="seconds"),
              "verdict": {0: "PASS", 1: "WARN", 2: "FAIL"}[rc],
              "issues": [{"level": l, "rule": r, "message": m} for l, r, m in issues]}
    if args.out:
        write_json(expand(args.out), report, backup=False)
    log(f"마스터 게이트 {report['verdict']} — FAIL {sum(1 for i in issues if i[0] == 'FAIL')} · "
        f"WARN {sum(1 for i in issues if i[0] == 'WARN')}",
        "OK" if rc == 0 else ("WARN" if rc == 1 else "ERROR"))
    return rc


# ────────────────────────────── 썸네일 ──────────────────────────────
def _cry_hero_for(job: dict) -> Path:
    """확정 오열 파츠로만 썸네일 히어로를 고른다."""
    master = job.get("master") or {}
    char_id = ((master.get("protagonist") or {}).get("char_id") or "").strip()
    if char_id:
        pre_p = ACHARS / char_id / "preset.json"
        if pre_p.exists():
            pre = read_json(pre_p)
            outfits = [s.get("outfit") for s in (job.get("scenes") or []) if s.get("outfit")]
            for o in outfits + list(pre.get("outfits") or {}):
                info = (pre.get("cry") or {}).get(o)
                if not info:
                    continue
                if info.get("source_id") not in CRY_WHITELIST and info.get("source_id") not in set(
                        (master.get("cry_policy") or {}).get("allowed_ids") or []):
                    continue
                f = ACHARS / char_id / "frames" / str(o) / "cry.png"
                if f.exists():
                    return f
    return THUMB_CRY


def thumbs(args) -> int:
    mk = _mk()
    if mk is None:
        log("make_xgoback.py 가 없어 썸네일을 만들 수 없습니다", "ERROR")
        return 3
    job = read_json(expand(args.job))
    outdir = expand(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    hero = _cry_hero_for(job)
    th = (job.get("master") or {}).get("thumbnail") or {}
    lines = th.get("lines") or {}
    line_a = args.line_a or lines.get("a") or ""
    line_b = args.line_b or lines.get("b") or ""
    if not line_a:
        log("썸네일 문구가 없습니다(--line-a) — 제목 기반 임시 문구 사용", "WARN")
        line_a = (job.get("title") or "여기에|썸네일|문구").replace(" ", "|")
    bg = args.bg
    if not bg:
        scenes = job.get("scenes") or []
        if scenes and scenes[0].get("image"):
            bg = scenes[0]["image"]
    # make_xgoback.make_thumbs 재사용 (2편 레이아웃 고정)
    ns = argparse.Namespace(outdir=str(outdir), mp4=None, bg=bg, hero=str(hero),
                            line_a=line_a, line_b=line_b, badge=args.badge or lines.get("badge") or "",
                            hero_h=700, size=104, max_w=760, badge_fs=30)
    try:
        made = mk.make_thumbs(outdir, None, ns)
    except Exception as e:  # noqa: BLE001
        log(f"썸네일 생성 실패: {e}", "ERROR")
        return 3
    # 이름 고정: thumb_A.jpg / thumb_B.jpg
    for i, p in enumerate(made[:2], start=1):
        dst = outdir / f"thumb_{'AB'[i - 1]}.jpg"
        shutil.copy2(p, dst)
    log(f"썸네일 {len(made[:2])}종(확정 오열 {hero.name}): "
        + ", ".join(str(outdir / f"thumb_{'AB'[j]}.jpg") for j in range(len(made[:2]))), "OK")
    return 0 if len(made) >= 2 else 1


# ────────────────────────────── run ──────────────────────────────
def run_all(args) -> int:
    t0 = time.time()
    outdir = expand(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    job_path = outdir / "job.json"
    spec_path = expand(args.spec)

    log("1/6 마스터 스펙 → job.json", "STEP")
    rc = build(argparse.Namespace(spec=str(spec_path), out=str(job_path)))
    if rc == 2 and not args.force:
        log("빌드 검증 FAIL — 멈춥니다(--force 로 강행)", "ERROR")
        return 2
    job = read_json(job_path)

    log("2/6 마스터 게이트 + 엔진 QC", "STEP")
    rc = gate(argparse.Namespace(job=str(job_path), no_qc=False, no_images=False,
                                 no_audio=False, out=str(outdir / "gate_pre.json")))
    if rc == 2 and not args.force:
        log("게이트 FAIL — 렌더하지 않습니다", "ERROR")
        return 2

    if args.dry_run:
        log("드라이런 종료(렌더 생략)", "OK")
        return 0

    log("3/6 끝무음 트림 (말끝 0.18초)", "STEP")
    mk = _mk()
    if mk:
        mk.cmd_trim(argparse.Namespace(job=str(job_path), out_dir=None, keep=0.18, dry_run=False))

    log("4/6 렌더 (태블릿 엔진 · 로컬 ffmpeg 금지)", "STEP")
    # 마스터 게이트가 precheck 를 이미 돌렸으므로 엔진 자체 precheck 는 건너뛴다.
    cmd = [sys.executable, str(RENDER), str(job_path), "--preset", "xgoback", "--skip-qc"]
    r = run(cmd, cwd=ENGINE, env={"OUT_DIR": outdir / "out"})
    if r.returncode != 0:
        log("렌더 실패:", "ERROR")
        print(((r.stdout or "")[-1200:] + "\n" + (r.stderr or "")[-1200:]), file=sys.stderr)
        return r.returncode

    mp4 = None
    for pat in ("out/longform_final.mp4", "**/longform_final.mp4"):
        hits = sorted(outdir.glob(pat), key=lambda p: p.stat().st_mtime, reverse=True)
        if hits:
            mp4 = hits[0]
            break
    if mp4 is None:
        log("MP4 를 찾지 못했습니다", "ERROR")
        return 3
    log(f"MP4: {mp4} ({mp4.stat().st_size / 1048576:.1f}MB)", "OK")

    log("5/6 완성본 검수(postcheck)", "STEP")
    r = run([sys.executable, str(QC), "postcheck", "--mp4", str(mp4), "--job", str(job_path)])
    for line in ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-8:]:
        print("   " + line)
    if r.returncode == 2:
        log("postcheck FAIL — 썸네일·업로드 금지", "ERROR")
        if not args.force:
            return 2
    else:
        log("postcheck PASS", "OK")

    log("6/6 확정 오열 썸네일 2종(A/B)", "STEP")
    thumbs(argparse.Namespace(job=str(job_path), outdir=str(outdir / "thumb"),
                              bg=args.bg, line_a=args.line_a, line_b=args.line_b, badge=args.badge))
    preview = mp4.with_name(mp4.stem + "_preview540.mp4")
    log(f"전체 완료 {time.time() - t0:.0f}s · 검수본: {preview if preview.exists() else '(렌더러가 생성)'}", "OK")
    return 0


# ────────────────────────────── selftest ──────────────────────────────
def selftest(args) -> int:
    ok = True

    def check(cond: bool, label: str, detail: str = "") -> None:
        nonlocal ok
        if cond:
            log(label, "OK")
        else:
            ok = False
            log(f"{label} — {detail}", "ERROR")

    # 1) 템플릿
    check(MASTER_TEMPLATE.exists(), "마스터 템플릿 있음", str(MASTER_TEMPLATE))
    tpl = read_json(MASTER_TEMPLATE)
    for key in ("sub_style", "number_color", "speaker_color", "master", "scenes"):
        check(key in tpl, f"템플릿 키 {key}")
    check(tpl["master"]["duration"]["force_six_minutes"] is False, "6분 강제 없음")
    check(tpl["master"]["duration"]["min_s"] == 180 and tpl["master"]["duration"]["max_s"] == 360,
          "분량 3~6분")
    check(tpl["master"]["thumbnail"]["count"] == 2, "썸네일 2종")
    check(tpl["master"]["thumbnail"]["cry_parts_only"] is True, "썸네일 확정 오열 전용")

    # 2) 확정 오열 파츠 실제 존재
    for cid, p in CRY_WHITELIST.items():
        if cid.startswith("hero/"):
            check(Path(p).exists(), f"확정 오열 파츠 {cid}", p)
    check(len(CRY_WHITELIST) >= 8, f"오열 화이트리스트 {len(CRY_WHITELIST)}종")

    # 3) 규칙 검출 — 결함 주입
    base = copy.deepcopy(tpl)
    base.pop("_master", None)
    base["characters"] = {}
    base["master"]["protagonist"]["char_id"] = ""
    base["title"] = "테스트"
    sc = {"id": "S01", "text": "1,420원", "tts_text": "", "seconds": 10, "image": "x.jpg",
          "char": "none", "outfit": "shirt", "place": "집", "time": "밤",
          "expressions": {}, "master_expr": "base"}
    base["scenes"] = [sc]

    def rules(job):
        return {(l, r) for l, r, _ in master_rules(job)}

    r = rules(base)
    check(("FAIL", "duration") in r, "짧은 분량 FAIL 검출")
    check(("FAIL", "protagonist") in r, "주인공 미지정 FAIL 검출")
    nf = copy.deepcopy(base)
    nf["master"]["protagonist"]["char_id"] = "nonexistent_char"
    check(("FAIL", "parts_saved") in rules(nf), "파츠 미저장 FAIL 검출")
    nf["scenes"][0]["char"] = "other_char"
    check(("FAIL", "protagonist") in rules(nf), "다른 캐릭터 혼입 FAIL 검출")

    good = copy.deepcopy(base)
    good["master"]["protagonist"]["char_id"] = ""
    good["sub_style"] = "box"
    check(("FAIL", "subtitles") in rules(good), "박스 자막 FAIL 검출")
    good["sub_style"] = "underline"
    good["number_color"] = "#FFFFFF"
    check(("FAIL", "subtitles") in rules(good), "숫자 흰색 FAIL 검출")
    good["number_color"] = "#FFD400"
    good["speaker_color"] = "#FFFFFF"
    check(("FAIL", "subtitles") in rules(good), "화자칩 흰색 FAIL 검출")

    sfx_job = copy.deepcopy(base)
    sfx_job["master"]["protagonist"]["char_id"] = ""
    sfx_job["scenes"][0]["sfx"] = {"name": "alarm_3am", "volume": 0.5}
    check(("FAIL", "audio_policy") in rules(sfx_job), "삐뽀삐뽀 효과음 FAIL 검출")

    cry_job = copy.deepcopy(base)
    cry_job["master"]["protagonist"]["char_id"] = ""
    cry_job["scenes"][0]["master_expr"] = "cry"
    cry_job["scenes"][0]["expressions"] = {"x": "cry"}
    check(("FAIL", "cry_whitelist") in rules(cry_job), "확정 아닌 오열 FAIL 검출")

    out_job = copy.deepcopy(base)
    out_job["scenes"] = [dict(sc, id=f"S{i:02d}", seconds=5, outfit="shirt",
                             place="집" if i else "회사", time="밤") for i in range(8)]
    out_job["master"]["protagonist"]["char_id"] = ""
    check(("FAIL", "outfit_change") in rules(out_job), "의상 미변경 FAIL 검출")

    # 4) 부품 합성 — 실제 프레임으로 대머리+머리
    if HERO.exists():
        base_png = HERO / "shirt_v4_base_smile.png"
        if base_png.exists():
            im = Image.open(base_png).convert("RGBA")
            bald, mask = parts.baldify(im)
            hair_p = _hair_path("hair_11_normal") if (HAIR_DIR / "hair_11_normal.png").exists() else None
            if hair_p:
                hair = Image.open(hair_p).convert("RGBA")
                spec = parts.hair_spec(bald, hair)
                done = parts.apply_hair(bald, hair, spec)
                check(done.size == im.size, "합성 크기 유지")
                check(0 < spec["w"] < 2, "hair 스펙 w 범위", str(spec["w"]))
                # 대머리: 머리카락 영역 밝아짐
                dark_before = sum(1 for p in im.convert("L").resize((90, 159)).getdata() if p < 90)
                dark_after = sum(1 for p in bald.convert("L").resize((90, 159)).getdata() if p < 90)
                check(dark_after < dark_before, f"대머리 처리로 검은 픽셀 감소 {dark_before}→{dark_after}")
        else:
            log("확정 파츠 없음(합성 테스트 생략)", "WARN")
    # 5) make_xgoback 로드
    mk = _mk()
    check(mk is not None, "make_xgoback.py 로드")
    log("selftest " + ("통과" if ok else "실패"), "OK" if ok else "ERROR")
    return 0 if ok else 1


# ────────────────────────────── main ──────────────────────────────
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="「엑스의 고백」 마스터 파이프라인")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("char", help="주인공 파츠 생성·조회")
    csub = c.add_subparsers(dest="char_cmd", required=True)
    cn = csub.add_parser("new", help="주인공 생성 + 공용 파츠 자동 저장")
    cn.add_argument("--id", default=None)
    cn.add_argument("--label", default=None)
    cn.add_argument("--theme", default="")
    cn.add_argument("--outfits", default=None, help="shirt,casual,suit …")
    cn.add_argument("--hair", default=None, help="hair_11_normal 등")
    cn.add_argument("--height", type=int, default=1000)
    cn.add_argument("--width-ratio", type=float, default=1.06, dest="width_ratio")
    cn.add_argument("--hairline", type=float, default=0.34)
    cn.add_argument("--dx", type=float, default=0.0)
    cn.add_argument("--dy", type=float, default=0.0)
    cn.add_argument("--force", action="store_true")
    csub.add_parser("list", help="저장된 주인공 목록")
    cs = csub.add_parser("show", help="주인공 파츠 매니페스트")
    cs.add_argument("--id", required=True)

    sp = sub.add_parser("spec", help="마스터 스펙 양식")
    sps = sp.add_subparsers(dest="spec_cmd", required=True)
    spn = sps.add_parser("new")
    spn.add_argument("--out", required=True)
    spn.add_argument("--char-id", default=None)
    spn.add_argument("--title", default="")
    spn.add_argument("--theme", default="")
    spn.add_argument("--seconds", type=float, default=None)

    b = sub.add_parser("build", help="스펙 → job.json")
    b.add_argument("--spec", required=True)
    b.add_argument("--out", required=True)

    g = sub.add_parser("gate", help="마스터 규칙 + 엔진 QC precheck")
    g.add_argument("--job", required=True)
    g.add_argument("--no-qc", action="store_true")
    g.add_argument("--no-images", action="store_true")
    g.add_argument("--no-audio", action="store_true")
    g.add_argument("--out", default=None)

    th = sub.add_parser("thumbs", help="확정 오열 썸네일 2종(A/B)")
    th.add_argument("--job", required=True)
    th.add_argument("--outdir", required=True)
    th.add_argument("--bg", default=None)
    th.add_argument("--line-a", default="")
    th.add_argument("--line-b", default="")
    th.add_argument("--badge", default="")

    pt = sub.add_parser("part", help="조연·소품·배경 파츠 저장·조회")
    ptsub = pt.add_subparsers(dest="part_cmd", required=True)
    ps = ptsub.add_parser("save")
    ps.add_argument("--id", default=None)
    ps.add_argument("--file", required=True)
    ps.add_argument("--kind", default="prop", choices=["side", "prop", "bg", "fx"])
    ps.add_argument("--name", default="")
    ps.add_argument("--desc", default="")
    pl = ptsub.add_parser("list")
    pl.add_argument("--kind", default=None)

    r = sub.add_parser("run", help="build→gate→trim→render→postcheck→thumbs")
    r.add_argument("--spec", required=True)
    r.add_argument("--outdir", required=True)
    r.add_argument("--bg", default=None)
    r.add_argument("--line-a", default="")
    r.add_argument("--line-b", default="")
    r.add_argument("--badge", default="")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--force", action="store_true")

    sub.add_parser("selftest")
    args = ap.parse_args(argv)

    if args.cmd == "char":
        if args.char_cmd == "new":
            return char_new(args)
        if args.char_cmd == "list":
            return cmd_char_list(args)
        if args.char_cmd == "show":
            return cmd_char_show(args)
    if args.cmd == "part":
        if args.part_cmd == "save":
            return part_save(args)
        if args.part_cmd == "list":
            return part_list(args)
    if args.cmd == "spec":
        return spec_new(args)
    if args.cmd == "build":
        return build(args)
    if args.cmd == "gate":
        return gate(args)
    if args.cmd == "thumbs":
        return thumbs(args)
    if args.cmd == "run":
        return run_all(args)
    if args.cmd == "selftest":
        return selftest(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
