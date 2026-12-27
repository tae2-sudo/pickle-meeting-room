#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_xgoback.py — 「엑스의 고백」(@xgoback) 롱폼 원클릭 빌더

역할
  1) 대본 스펙(JSON) → 2편 고정 템플릿 기반 job.json 자동 조립 (preset=xgoback)
  2) 컷 오디오 끝 무음 트림(기본 0.18초) + 실측 갱신
  3) longform_qc precheck → render_longform --preset xgoback → postcheck
  4) 2편·3편과 같은 고정 오열 썸네일 1280×720 자동 생성 (좌상단 붉은 배지 + 좌하단 2~3줄, 숫자 노랑)

사용
  python3 make_xgoback.py build  --spec ep06_spec.json --out ~/ep06/job.json
  python3 make_xgoback.py trim   --job ~/ep06/job.json --keep 0.18
  python3 make_xgoback.py run    --spec ep06_spec.json --outdir ~/ep06 [--dry-run] [--skip-render]
  python3 make_xgoback.py thumbs --outdir ~/ep06 --bg bg.jpg --line-a "…|…|…" --line-b "…|…"
  python3 make_xgoback.py spec   --out ep06_spec.json   (빈 스펙 양식 만들기)
  python3 make_xgoback.py selftest

의존: 파이썬 3.11+, Pillow, ffmpeg/ffprobe. numpy 는 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
except ImportError:  # pragma: no cover
    print("[오류] Pillow 가 필요합니다: pip install Pillow", file=sys.stderr)
    raise SystemExit(3)

ENGINE = Path(__file__).resolve().parent
TEMPLATE = ENGINE / "templates" / "xgoback_job_template.json"
BANK = ENGINE / "assets" / "xgoback_asset_bank.json"
FONTS = ENGINE / "fonts"
RENDER = ENGINE / "render_longform.py"
QC = ENGINE / "longform_qc.py"
THUMB_HERO = ENGINE / "assets" / "thumb_cry_hero.png"
# 편별 주인공 자동 선택 — xgoback_master._cry_hero_for() 이식 (2026-12-27)
ACHARS = ENGINE / "assets" / "characters"
HERO = Path(os.path.expanduser("~/ep03_hanwoo/hero"))
# 확정 오열 파츠 화이트리스트 (2·3·5편) — xgoback_master.CRY_WHITELIST 와 같은 목록
CRY_WHITELIST: dict[str, str] = {
    "hero/apron_v4_cry": str(HERO / "apron_v4_cry.png"),
    "hero/casual_v4_cry": str(HERO / "casual_v4_cry.png"),
    "hero/jumper_v4_cry": str(HERO / "jumper_v4_cry.png"),
    "hero/shirt_v4_cry": str(HERO / "shirt_v4_cry.png"),
    "hero/suit_v4_cry": str(HERO / "suit_v4_cry.png"),
    "ep02_char/v4_cry": str(Path(os.path.expanduser("~/ep02/assets/char/v4_cry.png"))),
    "ep02_char/v4_cry_waterfall": str(Path(os.path.expanduser("~/ep02/assets/char/v4_cry_waterfall.png"))),
    "thumb_cry_hero": str(THUMB_HERO),
}

PRESET = "xgoback"
TAIL_KEEP = 0.18          # 말끝에 남길 무음(초)
TAIL_FAIL = 0.32          # 이보다 길면 패딩본으로 본다
SCENE_GAP = 0.12          # render_longform SCENE_TAIL (--preset xgoback 기본값 · 2026-12-27 0.45→0.12 통일)
END_TAIL = 2.0
CHARS_PER_SEC = 4.6       # 컷 길이 추정치(음성 실측 전)

YELLOW = (255, 212, 0)
WHITE = (255, 255, 255)
BADGE_BG = (198, 16, 46)
TW, TH = 1280, 720


# ────────────────────────────── 공통 ──────────────────────────────
def log(msg: str, level: str = "INFO", verbose: bool = True) -> None:
    mark = {"INFO": "·", "WARN": "!", "ERROR": "✗", "STEP": "▶", "OK": "✓"}.get(level, "·")
    stream = sys.stderr if level == "ERROR" else sys.stdout
    if level == "INFO" and not verbose:
        return
    print(f"{mark} {msg}", file=stream, flush=True)


def read_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data: dict, backup: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        bak = path.with_suffix(path.suffix + f".bak-{datetime.now():%Y%m%d-%H%M%S}")
        shutil.copy2(path, bak)
        log(f"백업: {bak.name}", "INFO")
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    tmp.replace(path)
    log(f"저장: {path} ({path.stat().st_size:,}B)", "OK")


def expand(p: str) -> Path:
    return Path(os.path.expanduser(str(p)))


def which(cmd: str) -> str | None:
    return shutil.which(cmd)


def run_cmd(cmd: list[str], cwd: Path | None = None, dry: bool = False) -> subprocess.CompletedProcess | None:
    log("$ " + " ".join(str(c) for c in cmd), "INFO")
    if dry:
        return None
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, text=True, capture_output=True)


# ────────────────────────────── 자산 뱅크 ──────────────────────────────
def bank_index() -> dict[str, str]:
    """{ 'ep02_bg/BG07': '/abs/path.jpg', ... } — 뱅크 id → 실제 경로."""
    idx: dict[str, str] = {}
    if not BANK.exists():
        return idx
    try:
        bank = read_json(BANK)
    except Exception as e:
        log(f"자산 뱅크 읽기 실패({e}) — 뱅크 id 해석 없이 진행", "WARN")
        return idx
    groups = ["backgrounds", "twoshot", "cry_frames", "ep02_final_cuts", "ep05_final_cuts", "chicken_bg"]
    for g in groups:
        for it in bank.get(g, []):
            if isinstance(it, dict) and it.get("id") and it.get("path"):
                idx[it["id"]] = it["path"]
    for sub in ("parts", "expressions", "side"):
        for it in (bank.get("characters") or {}).get(sub, []):
            if isinstance(it, dict) and it.get("id") and it.get("path"):
                idx[it["id"]] = it["path"]
    return idx


def resolve_image(value: str, idx: dict[str, str]) -> str:
    """뱅크 id 면 실제 경로로, 이미 경로면 그대로."""
    v = (value or "").strip()
    if not v:
        return ""
    if v in idx:
        return idx[v]
    if v.startswith("~") or v.startswith("/"):
        return v
    # 'ep02_bg/BG07.jpg' 처럼 확장자가 붙은 뱅크 id 보정
    for ext in (".jpg", ".png"):
        if v.endswith(ext) and v[: -len(ext)] in idx:
            return idx[v[: -len(ext)]]
    return v


# ────────────────────────────── build ──────────────────────────────
def estimate_seconds(text: str) -> float:
    n = len(re.sub(r"\s+", "", text or ""))
    return max(2.0, min(8.0, round(n / CHARS_PER_SEC + 0.6, 1)))


def cmd_build(args) -> dict:
    t0 = time.time()
    spec = read_json(expand(args.spec))
    if not TEMPLATE.exists():
        log(f"템플릿이 없습니다: {TEMPLATE}", "ERROR")
        raise SystemExit(3)
    job = copy.deepcopy(read_json(TEMPLATE))
    job.pop("_template", None)
    job["preset"] = PRESET
    # 2026-12-27 scene_gap 0.12 통일 — v1 템플릿(xgoback_job_template.json)에 0.45 가 남아 있으면 job 에
    # 명시값으로 새어 나가 render_longform 이 그 값(0.45)을 존중하므로, 빌더가 항상 SCENE_GAP 값을 박는다.
    job["scene_gap"] = SCENE_GAP

    if not isinstance(job.get("characters"), dict):
        log("템플릿 characters 가 객체가 아님 → {} 로 교체", "WARN")
        job["characters"] = {}

    title = (spec.get("title") or "").strip()
    if not title:
        log("spec.title 이 비었습니다", "WARN")
    job["title"] = title
    for key in ("voice", "speed", "notice", "bgm", "channel", "cache_dir", "preset_note"):
        if key in spec and spec[key] not in (None, ""):
            job[key] = spec[key]

    idx = bank_index()
    scenes_in = spec.get("scenes") or []
    if not scenes_in:
        log("spec.scenes 가 비었습니다", "ERROR")
        raise SystemExit(2)

    scenes, total, missing_img, empty_text = [], 0.0, [], []
    for i, s in enumerate(scenes_in, 1):
        sid = str(s.get("id") or f"S{i:02d}")
        text = (s.get("text") or "").strip()
        tts = (s.get("tts_text") or "").strip() or text
        image = resolve_image(s.get("image", ""), idx)
        if not text:
            empty_text.append(sid)
        if not image:
            missing_img.append(sid)
        elif not expand(image).exists():
            missing_img.append(f"{sid}({image})")
        sec = s.get("seconds")
        try:
            sec = float(sec) if sec not in (None, "") else None
        except (TypeError, ValueError):
            sec = None
        if not sec or sec <= 0:
            sec = estimate_seconds(tts)
            log(f"{sid}: seconds 자동 추정 {sec}s (음성 {len(tts)}자)", "INFO", getattr(args, "verbose", False))
        total += sec
        scene = {
            "id": sid,
            "text": text,
            "tts_text": tts,
            "speaker": s.get("speaker", "") or "",
            "image": image,
            "char": s.get("char", "none") if s.get("char", "none") in ("none", "") else s.get("char"),
            "kenburns": s.get("kenburns", "in") or "in",
            "seconds": round(sec, 2),
        }
        if s.get("voice"):
            scene["voice"] = s["voice"]
        if s.get("speed"):
            scene["speed"] = s["speed"]
        scenes.append(scene)

    job["scenes"] = scenes

    audio_dir = spec.get("audio_dir")
    if audio_dir:
        adir = expand(audio_dir)
        audio, absent = [], []
        for sc in scenes:
            cand = [adir / f"{sc['id']}{ext}" for ext in (".wav", ".mp3", ".m4a")]
            hit = next((c for c in cand if c.exists()), None)
            if hit:
                audio.append(str(hit))
            else:
                absent.append(sc["id"])
                audio.append("")
        if any(audio):
            job["audio"] = audio
            job["tts"] = False
            if absent[:3] and len(absent) == len(scenes):
                log(f"audio_dir 에서 오디오를 못 찾음: {adir}", "WARN")
            elif absent:
                log(f"오디오 없는 컷 {len(absent)}개: {', '.join(absent[:8])}{' …' if len(absent) > 8 else ''}", "WARN")

    expect = total + SCENE_GAP * len(scenes) + float(job.get("end_tail_s", END_TAIL))
    log(f"컷 {len(scenes)}개 · Σseconds {total:.1f}s · 예상 길이 {expect:.1f}s ({int(expect // 60)}:{int(expect % 60):02d})", "OK")
    # 2026-12-12 태쁘님 확정 — 6분 강제 폐지, 3~6분(180~360초)
    if expect < 180:
        log(f"3분(180초)에 못 미칩니다. 긴 나레이션 컷으로 +{int(180 - expect)}초 필요", "WARN")
    elif expect > 360:
        log("6분(360초)을 넘습니다. 컷을 줄이거나 seconds를 줄이세요", "WARN")
    elif expect < 200 or expect > 330:
        log(f"권장 200~330초 밖입니다(허용 180~360초, 현재 {expect:.0f}초)", "WARN")
    if empty_text:
        log(f"자막이 빈 컷: {', '.join(empty_text[:8])}", "WARN")
    if missing_img:
        log(f"이미지가 없거나 못 찾은 컷 {len(missing_img)}개: {', '.join(missing_img[:6])}", "WARN")

    job["_build"] = {
        "tool": "make_xgoback.py",
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "spec": str(expand(args.spec)),
        "cuts": len(scenes),
        "seconds_sum": round(total, 1),
        "expected_duration": round(expect, 1),
    }
    write_json(expand(args.out), job)
    log(f"build 완료 ({time.time() - t0:.1f}s)", "OK")
    return job


# ────────────────────────────── 오디오 트림 ──────────────────────────────
def probe_duration(path: Path) -> float:
    if not which("ffprobe"):
        return 0.0
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(path)], text=True, capture_output=True)
    try:
        return float((r.stdout or "").strip())
    except ValueError:
        return 0.0


def tail_silence(path: Path) -> float:
    """끝 무음 길이(초). -40dB, 최소 0.05초."""
    dur = probe_duration(path)
    if dur <= 0:
        return 0.0
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af",
                        "silencedetect=noise=-40dB:d=0.05", "-f", "null", "-"],
                       text=True, capture_output=True)
    err = (r.stderr or "")
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*(-?[\d.]+)", err)]
    if not starts:
        return 0.0
    last_start = starts[-1]
    if len(ends) >= len(starts) and ends[-1] > last_start + 0.01:
        return 0.0  # 마지막 무음이 끝나고 소리가 이어짐 → 꼬리 무음 아님
    return max(0.0, dur - last_start)


def cmd_trim(args) -> int:
    job_path = expand(args.job)
    job = read_json(job_path)
    scenes = job.get("scenes") or []
    audio = list(job.get("audio") or [])
    if not audio:
        log("job.audio 가 없습니다 (tts:true 이면 엔진이 합성합니다) — 트림 생략", "WARN")
        return 0
    outdir = expand(args.out_dir) if args.out_dir else job_path.parent / "audio_trim"
    outdir.mkdir(parents=True, exist_ok=True)
    keep = float(args.keep)
    changed, padded, absent = 0, [], []
    for i, a in enumerate(audio):
        if not a:
            continue
        p = expand(a)
        if not p.exists():
            absent.append(p.name)
            continue
        dur = probe_duration(p)
        tail = tail_silence(p)
        if tail > TAIL_FAIL:
            padded.append((p.name, round(tail, 2)))
        if tail <= keep + 0.02:
            continue
        cut_to = dur - (tail - keep)
        if cut_to <= 0.3:
            log(f"{p.name}: 트림 후 길이가 너무 짧아 건너뜀 (무음 {tail:.2f}s)", "WARN")
            continue
        dst = outdir / (p.stem + p.suffix)
        cmd = ["ffmpeg", "-hide_banner", "-y", "-i", str(p), "-t", f"{cut_to:.3f}"]
        if p.suffix.lower() != ".wav":
            cmd += ["-ar", "48000", "-ac", "2", str(dst)]
        else:
            cmd += ["-c:a", "pcm_s16le", str(dst)]
        r = run_cmd(cmd, dry=args.dry_run)
        if r is not None and r.returncode != 0:
            log(f"{p.name} 트림 실패: {(r.stderr or '')[-200:]}", "ERROR")
            continue
        if args.dry_run:
            continue
        audio[i] = str(dst)
        changed += 1
        log(f"{p.name}: 끝 무음 {tail:.2f}s → {keep:.2f}s (길이 {dur:.2f}→{probe_duration(dst):.2f}s)", "INFO")

    if args.dry_run:
        log(f"드라이런: 트림 대상 {sum(1 for a in audio if a)}개 검사", "OK")
        if padded:
            log("끝 무음 과다(>%.2fs): " % TAIL_FAIL + ", ".join(f"{n}({t}s)" for n, t in padded[:10]), "WARN")
        return 0
    if changed:
        job["audio"] = audio
        write_json(job_path, job)
    log(f"트림 {changed}개 · 끝 무음 과다(>{TAIL_FAIL}s) {len(padded)}개 · 파일 없음 {len(absent)}개", "OK")
    if padded:
        log("끝 무음 과다: " + ", ".join(f"{n}({t}s)" for n, t in padded[:10]), "WARN")
    if absent:
        log(f"오디오 파일 없음: {', '.join(absent[:10])}", "WARN")
    return 0


# ────────────────────────────── QC · 렌더 ──────────────────────────────
def engine_supports_preset() -> bool:
    if not RENDER.exists():
        return False
    r = subprocess.run([sys.executable, str(RENDER), "--help"], text=True, capture_output=True)
    return "--preset" in (r.stdout or "") + (r.stderr or "")


def cmd_qc(mode: str, job: Path, mp4: Path | None = None) -> int:
    if not QC.exists():
        log(f"longform_qc.py 가 없습니다: {QC}", "WARN")
        return 0
    cmd = [sys.executable, str(QC), mode]
    if mode == "precheck":
        cmd += ["--job", str(job)]
    else:
        cmd += ["--mp4", str(mp4), "--job", str(job)]
    r = subprocess.run(cmd, text=True, capture_output=True)
    out = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
    for line in out[-12:]:
        print("   " + line)
    label = {"precheck": "렌더 전 검사(precheck)", "postcheck": "완성본 검수(postcheck)"}[mode]
    code = r.returncode
    if code == 0:
        log(f"{label} 통과", "OK")
    elif code == 1:
        log(f"{label} 경고 있음 (진행 가능)", "WARN")
    elif code == 2:
        log(f"{label} 실패 — 위 항목 수정 필요", "ERROR")
    else:
        log(f"{label} 실행 오류(rc={code})", "ERROR")
    return code


def find_mp4(outdir: Path, given: str | None) -> Path | None:
    if given:
        p = expand(given)
        return p if p.exists() else None
    for pat in ("out/longform_final.mp4", "**/longform_final.mp4", "**/*720p*.mp4", "**/*.mp4"):
        hits = sorted(outdir.glob(pat), key=lambda x: x.stat().st_mtime, reverse=True)
        if hits:
            return hits[0]
    return None


def cmd_run(args) -> int:
    t_all = time.time()
    outdir = expand(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    job_path = outdir / "job.json"

    log("1/5 job.json 조립", "STEP")
    ns = argparse.Namespace(spec=args.spec, out=str(job_path), verbose=True)
    cmd_build(ns)

    if args.skip_render and not args.dry_run:
        log("2/5 트림 생략(--skip-render)", "STEP")
    else:
        log("2/5 컷 오디오 끝 무음 트림", "STEP")
        cmd_trim(argparse.Namespace(job=str(job_path), out_dir=None, keep=args.keep,
                                    dry_run=args.dry_run))

    log("3/5 렌더 전 검사", "STEP")
    if args.dry_run:
        log("드라이런: precheck 생략", "INFO")
    else:
        code = cmd_qc("precheck", job_path)
        if code == 2 and not args.force:
            log("precheck 실패 — 멈춥니다. 고친 뒤 다시 실행하거나 --force", "ERROR")
            return 2

    log("4/5 렌더 (render_longform --preset xgoback)", "STEP")
    render_cmd = [sys.executable, str(RENDER), str(job_path)]
    if engine_supports_preset():
        render_cmd += ["--preset", PRESET]
    else:
        log("엔진에 --preset 옵션이 아직 없습니다 — 기본 CLI로 렌더(규격은 job.json 값 사용)", "WARN")
    if args.no_preview:
        render_cmd.append("--no-preview")
    r = run_cmd(render_cmd, cwd=ENGINE, dry=args.dry_run)
    if args.dry_run:
        log("드라이런 종료", "OK")
        return 0
    if r.returncode != 0:
        log("렌더 실패:", "ERROR")
        print((r.stderr or "")[-1200:], file=sys.stderr)
        return r.returncode

    log("5/5 완성본 검수", "STEP")
    mp4 = find_mp4(outdir, None)
    if mp4:
        log(f"MP4: {mp4} ({mp4.stat().st_size / 1048576:.1f}MB)", "OK")
        cmd_qc("postcheck", job_path, mp4)
    else:
        log("MP4 를 찾지 못했습니다. 출력 폴더를 확인하세요", "WARN")

    if not args.skip_thumbs:
        log("썸네일 2종 생성", "STEP")
        try:
            make_thumbs(outdir, str(mp4) if mp4 else None, args)
        except Exception as e:
            log(f"썸네일 생성 실패: {e}", "WARN")
    log(f"전체 완료 ({time.time() - t_all:.0f}s)", "OK")
    return 0


# ────────────────────────────── 썸네일 ──────────────────────────────
NUM_RE = re.compile(r"(\d[\d,\.]*\s*(?:%|퍼센트|만\s*원|억\s*원|천\s*원|원|년|개월|달|배|초|분|명|살|주|회)?)")


def split_segments(line: str) -> list[tuple[str, bool]]:
    """한 줄을 (텍스트, 숫자인지) 조각으로. [[7,800만 원]] 처럼 대괄호로 감싸면 강제 노랑."""
    segs: list[tuple[str, bool]] = []
    pos = 0
    for m in re.finditer(r"\[\[(.+?)\]\]", line):
        if m.start() > pos:
            segs.extend((t, False) for t in [line[pos:m.start()]] if t)
        segs.append((m.group(1), True))
        pos = m.end()
    rest = line[pos:]
    if rest:
        p = 0
        for m in NUM_RE.finditer(rest):
            if m.start() > p:
                segs.append((rest[p:m.start()], False))
            segs.append((m.group(1), True))
            p = m.end()
        if p < len(rest):
            segs.append((rest[p:], False))
    return [s for s in segs if s[0]]


def _font(size: int, black: bool = True) -> ImageFont.FreeTypeFont:
    cands = [FONTS / ("Pretendard-Black.otf" if black else "Pretendard-Bold.otf"),
             FONTS / "Pretendard-ExtraBold.otf", FONTS / "Pretendard-Bold.otf",
             FONTS / "GmarketSansBold.otf"]
    for c in cands:
        if c.exists():
            return ImageFont.truetype(str(c), size)
    return ImageFont.load_default()


def _cover(im: Image.Image, zoom: float = 1.0, cx: float = 0.5, cy: float = 0.5) -> Image.Image:
    iw, ih = im.size
    s = max(TW / iw, TH / ih) * zoom
    im = im.resize((max(1, int(iw * s)), max(1, int(ih * s))), Image.LANCZOS)
    x = max(0, min(int((im.width - TW) * cx), im.width - TW))
    y = max(0, min(int((im.height - TH) * cy), im.height - TH))
    return im.crop((x, y, x + TW, y + TH))


def _gradient_mask(horizontal: bool, strength: int, invert: bool = False) -> Image.Image:
    g = Image.linear_gradient("L").resize((TW, TH))
    if horizontal:
        g = g.rotate(-90, expand=True).resize((TW, TH))
    if invert:
        g = ImageChops.invert(g)
    return g.point(lambda v: int(v * strength / 255))


def _shade(img: Image.Image, strength: int = 135) -> Image.Image:
    """좌→우·위→아래로 어두워지는 그라데이션."""
    gx = _gradient_mask(True, strength, invert=True)
    gy = _gradient_mask(False, strength)
    m = ImageChops.multiply(gx, gy).filter(ImageFilter.GaussianBlur(24))
    black = Image.new("RGB", (TW, TH), (0, 0, 0))
    return Image.composite(img, black, m) if False else Image.composite(black, img, m)


def _vignette(img: Image.Image, amount: int = 95) -> Image.Image:
    mask = Image.new("L", (TW, TH), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse([-int(TW * 0.25), -int(TH * 0.35), int(TW * 1.25), int(TH * 1.35)], fill=255)
    mask = ImageChops.invert(mask).filter(ImageFilter.GaussianBlur(90))
    mask = mask.point(lambda v: int(v * amount / 255))
    black = Image.new("RGB", (TW, TH), (0, 0, 0))
    return Image.composite(black, img, mask)


def _text_width(draw: ImageDraw.ImageDraw, segs, font) -> int:
    return sum(int(draw.textlength(t, font=font)) for t, _ in segs)


def draw_lines(canvas: Image.Image, lines: list[list[tuple[str, bool]]], x0: int = 48, bottom: int = 40,
               max_w: int = 760, size_start: int = 104, min_size: int = 46) -> int:
    draw = ImageDraw.Draw(canvas)
    size = size_start
    while size > min_size:
        f = _font(size)
        if all(_text_width(draw, line, f) <= max_w for line in lines):
            break
        size -= 2
    f = _font(size)
    stroke = max(6, int(size * 0.085))
    line_h = size + int(size * 0.18)
    y = TH - bottom - line_h * len(lines) + int(size * 0.10)
    for line in lines:
        x = x0
        for t, hot in line:  # 그림자
            draw.text((x + 4, y + 6), t, font=f, fill=(0, 0, 0), stroke_width=stroke, stroke_fill=(0, 0, 0))
            x += int(draw.textlength(t, font=f))
        x = x0
        for t, hot in line:
            draw.text((x, y), t, font=f, fill=(YELLOW if hot else WHITE),
                      stroke_width=stroke, stroke_fill=(0, 0, 0))
            x += int(draw.textlength(t, font=f))
        y += line_h
    return size


def draw_badge(canvas: Image.Image, text: str, x: int = 44, y: int = 44, fs: int = 30) -> None:
    if not text:
        return
    draw = ImageDraw.Draw(canvas)
    f = _font(fs, black=False)
    w = int(draw.textlength(text, font=f))
    pad_x, pad_y = 20, 12
    draw.rounded_rectangle([x, y, x + w + pad_x * 2, y + fs + pad_y * 2], radius=9, fill=BADGE_BG)
    draw.text((x + pad_x, y + pad_y - 2), text, font=f, fill=WHITE)


def _strip_white_bg(im: Image.Image, tol: int = 30) -> Image.Image:
    """바깥에서 이어진 흰 배경만 투명으로 딴다(얼굴 안 순백 피부는 테두리에 둘러싸여 남는다).

    2026-12-11 사용자 지시 — 흰 배경 주인공 PNG 를 그대로 붙여 흰 사각형이 남던 문제.
    이미 알파가 있는 PNG 는 그대로 쓴다.
    """
    rgba = im.convert("RGBA")
    alpha = rgba.split()[-1]
    lo, _hi = alpha.getextrema()
    if lo < 250:                      # 이미 누끼된 파일
        bbox = alpha.getbbox()
        return rgba.crop(bbox) if bbox else rgba

    rgb = rgba.convert("RGB")
    w, h = rgb.size
    # 흰색에 가까운 픽셀 = 255, 나머지 = 0
    thr = 255 - tol
    r, g, b = rgb.split()
    near = ImageChops.multiply(
        r.point(lambda v: 255 if v > thr else 0),
        ImageChops.multiply(g.point(lambda v: 255 if v > thr else 0),
                            b.point(lambda v: 255 if v > thr else 0)))
    # 테두리에서 이어진 흰 영역만 128 로 채운다
    for x in range(0, w, max(1, w // 24)):
        for y in (0, h - 1):
            if near.getpixel((x, y)) == 255:
                ImageDraw.floodfill(near, (x, y), 128, thresh=0)
    for y in range(0, h, max(1, h // 24)):
        for x in (0, w - 1):
            if near.getpixel((x, y)) == 255:
                ImageDraw.floodfill(near, (x, y), 128, thresh=0)
    cut = near.point(lambda v: 0 if v == 128 else 255)
    cut = cut.filter(ImageFilter.GaussianBlur(0.8))
    out = rgba.copy()
    out.putalpha(ImageChops.multiply(alpha, cut))
    bbox = out.split()[-1].getbbox()
    return out.crop(bbox) if bbox else out


def place_hero(canvas: Image.Image, hero_path: Path, height: int = 700, right_margin: int = 6,
               overflow: int = 8, mirror: bool = False) -> None:
    hero = _strip_white_bg(Image.open(hero_path))
    if mirror:
        hero = hero.transpose(Image.FLIP_LEFT_RIGHT)
    s = height / hero.height
    hero = hero.resize((max(1, int(hero.width * s)), height), Image.LANCZOS)
    x = TW - hero.width - right_margin
    y = TH - hero.height + overflow
    # 그림자
    sh = Image.new("RGBA", (TW, TH), (0, 0, 0, 0))
    alpha = hero.split()[-1].point(lambda v: int(v * 0.55))
    sh.paste((0, 0, 0, 255), (x + 12, y + 12), alpha)
    canvas.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14)))
    # 밝은 테두리(어두운 배경에서 검은 옷이 묻히지 않게)
    edge = hero.split()[-1].filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(2))
    rim = Image.new("RGBA", hero.size, (228, 234, 242, 85))
    layer = Image.new("RGBA", (TW, TH), (0, 0, 0, 0))
    layer.paste(rim, (x, y), edge)
    canvas.alpha_composite(layer)
    canvas.alpha_composite(hero, (x, y))


def _cry_hero_for_job(job: dict | None) -> Path | None:
    """편별 job 의 master.protagonist.char_id 로 확정 오열 파츠를 고른다 (xgoback_master._cry_hero_for 이식).

    · 확정 오열 화이트리스트(CRY_WHITELIST) 또는 master.cry_policy.allowed_ids 에 있는 source_id 만
    · char_id·preset.json·frames/{outfit}/cry.png 가 모두 있을 때만 그 파일을 돌려준다
    · 없으면 None — 부르는 쪽에서 THUMB_HERO 로 폴백한다
    """
    if not isinstance(job, dict):
        return None
    master = job.get("master") or {}
    char_id = str(((master.get("protagonist") or {}).get("char_id") or "")).strip()
    if not char_id:
        return None
    pre_p = ACHARS / char_id / "preset.json"
    if not pre_p.exists():
        return None
    try:
        pre = read_json(pre_p)
    except Exception:  # noqa: BLE001
        return None
    outfits = [s.get("outfit") for s in (job.get("scenes") or []) if isinstance(s, dict) and s.get("outfit")]
    allowed = set((master.get("cry_policy") or {}).get("allowed_ids") or [])
    for o in outfits + list(pre.get("outfits") or {}):
        info = (pre.get("cry") or {}).get(o)
        if not info:
            continue
        if info.get("source_id") not in CRY_WHITELIST and info.get("source_id") not in allowed:
            continue
        f = ACHARS / char_id / "frames" / str(o) / "cry.png"
        if f.exists():
            return f
    return None


def _hero_for_thumbs(outdir: Path, args) -> Path:
    """--hero 우선 · 없으면 그 편 job.json 의 확정 오열 파츠 자동 선택 · 없으면 THUMB_HERO 폴백."""
    if getattr(args, "hero", None):
        return expand(args.hero)
    jp = expand(args.job) if getattr(args, "job", None) else (outdir / "job.json")
    auto = None
    if jp.exists():
        try:
            job = read_json(jp)
            auto = _cry_hero_for_job(job)
        except Exception as e:  # noqa: BLE001
            log(f"job.json 을 읽지 못해 고정 오열 파츠로 진행: {e}", "WARN")
    if auto is not None:
        log(f"편별 확정 오열 파츠 자동 선택: {auto}", "INFO")
        return auto
    return THUMB_HERO


def make_thumbs(outdir: Path, mp4: str | None, args) -> list[Path]:
    hero = _hero_for_thumbs(outdir, args)
    if not hero.exists():
        raise FileNotFoundError(f"오열 파츠가 없습니다: {hero} (--hero 또는 assets/thumb_cry_hero.png)")
    bg = expand(args.bg) if getattr(args, "bg", None) else None
    if bg is None and mp4:
        cand = sorted(Path(mp4).parent.glob("**/S*.jpg"))
        bg = cand[0] if cand else None
    if bg is None or not bg.exists():
        raise FileNotFoundError("배경 이미지가 필요합니다: --bg <이미지>")

    lines_a = parse_lines(getattr(args, "line_a", "") or "여기에|첫째 줄|둘째 줄")
    lines_b = parse_lines(getattr(args, "line_b", "") or "")

    outdir.mkdir(parents=True, exist_ok=True)
    made = []
    # 2026-12-11 사용자 지시 — A·B 모두 주인공이 왼쪽(텍스트 방향)을 본다
    # 기본은 좌우 반전(mirror)으로 주인공이 왼쪽(텍스트 방향)을 보게 한다.
    # --no-mirror 는 기준 이미지가 이미 왼쪽을 볼 때(EP06 오열 파츠 등) 쓴다.
    mirror = True if not getattr(args, "no_mirror", False) else False
    specs = [("thumb_1", bg, lines_a, getattr(args, "badge", "") or "", mirror)]
    if lines_b:
        specs.append(("thumb_2", bg, lines_b, getattr(args, "badge", "") or "", mirror))

    for name, bgp, lines, badge, mirror in specs:
        base = Image.open(bgp).convert("RGB")
        base = _cover(base, zoom=1.0, cx=0.5, cy=0.5)
        base = _shade(base, 140)
        base = _vignette(base, 95)
        canvas = base.convert("RGBA")
        place_hero(canvas, hero, height=int(getattr(args, "hero_h", 720)), mirror=mirror)
        canvas = canvas.convert("RGB")
        draw_badge(canvas, badge, fs=int(getattr(args, "badge_fs", 32)))
        canvas = canvas.convert("RGBA")
        size = draw_lines(canvas, lines, size_start=int(getattr(args, "size", 116)),
                          max_w=int(getattr(args, "max_w", 790)))
        out = outdir / f"{name}.jpg"
        canvas.convert("RGB").save(out, quality=95)
        log(f"썸네일: {out} (글자 {size}px, {len(lines)}줄)", "OK")
        made.append(out)
    return made


def parse_lines(raw: str) -> list[list[tuple[str, bool]]]:
    if not raw:
        return []
    out = []
    for line in [x for x in raw.split("|") if x.strip()]:
        out.append(split_segments(line.strip()))
    return out


def cmd_thumbs(args) -> int:
    make_thumbs(expand(args.outdir), args.mp4, args)
    return 0


# ────────────────────────────── spec 양식 · selftest ──────────────────────────────
def cmd_spec(args) -> int:
    sample = {
        "title": "새 편 제목",
        "voice": "ko-KR-Chirp3-HD-Algenib",
        "speed": 1.1,
        "audio_dir": "",
        "scenes": [
            {"id": "S01", "text": "29살, 제 통장에 남은 건 1,420원이었습니다.",
             "tts_text": "스물아홉 살, 제 통장에 남은 건 천사백이십 원이었습니다.",
             "speaker": "", "seconds": 4.5, "image": "ep02_bg/BG07", "char": "none", "kenburns": "in"},
            {"id": "S02", "text": "청년적금 1,500만 원, 잔고 500만 원. 딱 2,000만 원이었습니다.",
             "tts_text": "청년적금 천오백만 원, 잔고 오백만 원. 딱 이천만 원이었습니다.",
             "speaker": "", "seconds": 5.0, "image": "ep02_bg/BG05", "char": "none", "kenburns": "right"},
        ],
    }
    write_json(expand(args.out), sample, backup=False)
    log("스펙 양식 생성 완료 — scenes 를 채워 build/run 하세요", "OK")
    return 0


def cmd_selftest(args) -> int:
    ok = True
    # 1) 숫자 강조 분해
    segs = split_segments("적금·마통 7,800만 원 코인 10배")
    hot = [t for t, h in segs if h]
    if "7,800만 원" not in hot or "10배" not in hot:
        log(f"split_segments 실패: {segs}", "ERROR"); ok = False
    else:
        log("split_segments 숫자 분해 정상", "OK")
    # 2) 강제 표기
    segs = split_segments("남은 건 [[5,800만 원]] 뿐")
    if ("5,800만 원", True) not in segs:
        log(f"강제 [[ ]] 실패: {segs}", "ERROR"); ok = False
    else:
        log("강제 노랑 표기 정상", "OK")
    # 3) 컷 길이 추정
    s = estimate_seconds("스물아홉 살, 제 통장에 남은 건 천사백이십 원이었습니다.")
    if not (2.0 <= s <= 8.0):
        log(f"estimate_seconds 범위 오류: {s}", "ERROR"); ok = False
    else:
        log(f"컷 길이 추정 {s}s", "OK")
    # 4) 뱅크·템플릿·오열 파츠
    for p, name in ((TEMPLATE, "템플릿"), (BANK, "자산 뱅크"), (THUMB_HERO, "고정 오열 파츠")):
        if p.exists():
            log(f"{name} 있음: {p}", "OK")
        else:
            log(f"{name} 없음: {p}", "WARN")
    # 5) 뱅크 id 해석
    idx = bank_index()
    if idx and "ep02_bg/BG07" in idx:
        log(f"뱅크 id 해석 정상 (항목 {len(idx)}개)", "OK")
    else:
        log("뱅크 id 해석 불가", "WARN")
    # 6) 엔진 --preset 지원 여부
    log(f"엔진 --preset 지원: {engine_supports_preset()}", "INFO")
    log("selftest " + ("통과" if ok else "실패"), "OK" if ok else "ERROR")
    return 0 if ok else 1


# ────────────────────────────── main ──────────────────────────────
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="「엑스의 고백」 원클릭 빌더")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="스펙 → job.json")
    b.add_argument("--spec", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--verbose", action="store_true")

    t = sub.add_parser("trim", help="컷 오디오 끝 무음 트림")
    t.add_argument("--job", required=True)
    t.add_argument("--out-dir", default=None)
    t.add_argument("--keep", type=float, default=TAIL_KEEP)
    t.add_argument("--dry-run", action="store_true")

    r = sub.add_parser("run", help="build→trim→precheck→render→postcheck→thumbs")
    r.add_argument("--spec", required=True)
    r.add_argument("--outdir", required=True)
    r.add_argument("--keep", type=float, default=TAIL_KEEP)
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--skip-render", action="store_true")
    r.add_argument("--skip-thumbs", action="store_true")
    r.add_argument("--force", action="store_true", help="precheck FAIL 이어도 강행")
    r.add_argument("--no-preview", action="store_true")
    r.add_argument("--bg", default=None)
    r.add_argument("--hero", default=None)
    r.add_argument("--line-a", default=None)
    r.add_argument("--line-b", default=None)
    r.add_argument("--badge", default=None)

    th = sub.add_parser("thumbs", help="고정 오열 썸네일 2종")
    th.add_argument("--outdir", required=True)
    th.add_argument("--job", default=None, help="편별 job.json (기본: <outdir>/job.json — 있으면 주인공 오열 자동 선택)")
    th.add_argument("--bg", default=None, help="배경 이미지")
    th.add_argument("--mp4", default=None)
    th.add_argument("--hero", default=None, help="직접 지정 · 없으면 job.json 의 확정 오열 파츠 → assets/thumb_cry_hero.png 폴백")
    th.add_argument("--line-a", default="", help="A안 문구, 줄은 | 로 구분. 숫자는 자동 노랑")
    th.add_argument("--line-b", default="", help="B안 문구(비우면 A안만)")
    th.add_argument("--badge", default="")
    th.add_argument("--hero-h", type=int, default=700)
    th.add_argument("--size", type=int, default=116)
    th.add_argument("--max-w", type=int, default=790)
    th.add_argument("--no-mirror", action="store_true",
                    help="기준 이미지가 이미 왼쪽을 볼 때 반전을 끈다")
    th.add_argument("--badge-fs", type=int, default=30)

    sp = sub.add_parser("spec", help="빈 스펙 양식")
    sp.add_argument("--out", required=True)

    sub.add_parser("selftest")

    args = ap.parse_args(argv)
    if args.cmd == "build":
        cmd_build(args); return 0
    if args.cmd == "trim":
        return cmd_trim(args)
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "thumbs":
        return cmd_thumbs(args)
    if args.cmd == "spec":
        return cmd_spec(args)
    if args.cmd == "selftest":
        return cmd_selftest(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
