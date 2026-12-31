#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""look_sheet.py — 렌더 완료 후 자동 `look` 증명 시트 생성 (2026-12-30 · 트랙2 D3 / P17)

통합 마스터 대패치 D3: 기존 `visual_qa_grid.jpg`(10컷 대표 그리드)와 별개로
**인접 프레임 ±1 · 얼굴 크롭 · 입 크롭 · 눈 크롭**을 한 장에 모아 "입·눈이 실제로 변하는지"를
눈으로 증명하는 `out/look_sheet.jpg` 를 만든다.

  · 각 컷 중심 시각 t 에서 프레임 3장(t-1f, t, t+1f)을 ffmpeg 로 뽑아
      - 3프레임 나열(인접 프레임 변화)
      - 얼굴 크롭(2배 확대)
      - 입 크롭(얼굴 ROI 하단 밴드) · 눈 크롭(얼굴 ROI 상단 밴드)
      - 인접 프레임 diff 수치(입 Δ / 눈 Δ / 얼굴 Δ)와 컷 ID·시각 라벨
  · PIL 없거나 ffmpeg 없으면 조용히 `ok=False` 반환(렌더를 막지 않는다).
  · job 이 있으면 컷 중앙 시각(seconds 누적 또는 audio 길이)을 쓰고, 없으면 균등 샘플.

사용법
  python3 look_sheet.py --mp4 out/longform_final.mp4 --job job.json [--out out/look_sheet.jpg]
  python3 look_sheet.py --mp4 out/longform_final.mp4 --times 3.5,12,30.2 --out out/look_sheet.jpg
  # 코드
  import look_sheet
  r = look_sheet.make_look_sheet("out/longform_final.mp4", job=job, out_path="out/look_sheet.jpg")

render_longform 연동(트랙1 배포 시 · qc_postcheck 직후 PASS/WARN 이면):
  try:
      import look_sheet
      look_sheet.make_look_sheet(str(mp4), job=job, out_path=str(out_dir / "look_sheet.jpg"))
  except Exception:
      pass
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

VERSION = "1.0.0"

DEFAULT_FACE_BOX = (0.28, 0.04, 0.72, 0.62)     # (x0, y0, x1, y1) — 화면 비율
DEFAULT_MAX_CUTS = 12
DEFAULT_CELL_W = 300
DEFAULT_FRAMES_PER_CUT = 3


def ffprobe_info(mp4: str) -> dict:
    fp = shutil.which("ffprobe")
    if not fp:
        return {}
    try:
        r = subprocess.run(
            [fp, "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,r_frame_rate,avg_frame_rate,nb_frames:format=duration",
             "-of", "json", str(mp4)], capture_output=True, text=True, timeout=30)
        d = json.loads(r.stdout or "{}")
        st = (d.get("streams") or [{}])[0]
        fmt = d.get("format") or {}
        num, den = (str(st.get("r_frame_rate") or "24/1").split("/") + ["1"])[:2]
        fps = float(num) / max(1.0, float(den))
        return {"width": int(st.get("width") or 0), "height": int(st.get("height") or 0),
                "fps": fps, "duration": float(fmt.get("duration") or 0.0)}
    except Exception:  # noqa: BLE001
        return {}


def _wav_duration(p) -> float:
    try:
        import wave
        with wave.open(str(p), "rb") as wf:
            return wf.getnframes() / float(wf.getframerate() or 1)
    except Exception:  # noqa: BLE001
        return 0.0


def cut_times_from_job(job: dict, duration: float) -> list[dict]:
    """job 컷 중앙 시각 목록 [{'id','t'}] — seconds 누적 우선, 없으면 audio 길이, 아니면 균등."""
    scenes = (job or {}).get("scenes") or []
    auds = (job or {}).get("audio") or []
    out: list[dict] = []
    t = 0.0
    have_audio = isinstance(auds, list) and any(isinstance(a, str) and a.strip() for a in auds)
    if scenes and have_audio:
        for i, sc in enumerate(scenes):
            a = auds[i] if i < len(auds) else ""
            d = _wav_duration(os.path.expanduser(a)) if isinstance(a, str) and a.strip() else 0.0
            if d <= 0:
                d = float(sc.get("seconds") or 0.0) if isinstance(sc, dict) else 0.0
            if d <= 0:
                continue
            out.append({"id": str((sc or {}).get("id") or i + 1) if isinstance(sc, dict) else str(i + 1),
                        "t": round(t + d * 0.5, 3)})
            t += d + 0.12
    elif scenes and all(isinstance(sc, dict) and sc.get("seconds") for sc in scenes):
        for i, sc in enumerate(scenes):
            d = float(sc.get("seconds") or 0.0)
            out.append({"id": str(sc.get("id") or i + 1), "t": round(t + d * 0.5, 3)})
            t += d
    return out


def _evenly_spaced(duration: float, n: int) -> list[dict]:
    n = max(1, int(n))
    if duration <= 0:
        return []
    return [{"id": f"T{i + 1}", "t": round(duration * (i + 0.5) / n, 3)} for i in range(n)]


def extract_frames(mp4: str, t_center: float, fps: float, out_dir: Path,
                   n_frames: int = DEFAULT_FRAMES_PER_CUT, width: int = 640) -> list[Path]:
    """t_center 주변 인접 프레임 n장(기본 3: t-1f, t, t+1f) 추출."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return []
    fps = fps if fps and fps > 0 else 24.0
    step = 1.0 / fps
    start = max(0.0, t_center - step * (n_frames // 2))
    out_dir.mkdir(parents=True, exist_ok=True)
    pat = out_dir / "f_%02d.jpg"
    cmd = [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.4f}", "-i", str(mp4),
           "-frames:v", str(n_frames), "-vf", f"scale={width}:-2", "-q:v", "2", str(pat)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except Exception:  # noqa: BLE001
        return []
    if r.returncode != 0:
        return []
    return sorted(out_dir.glob("f_*.jpg"))[:n_frames]


def _crop_rel(img, box):
    w, h = img.size
    x0, y0, x1, y1 = box
    return img.crop((int(w * x0), int(h * y0), int(w * x1), int(h * y1)))


def _diff_score(a, b) -> float:
    """두 크롭 이미지의 평균 절대차(0~255) — 입/눈/얼굴 변화량 증명용."""
    try:
        from PIL import ImageChops, ImageStat  # type: ignore
        if a.size != b.size:
            b = b.resize(a.size)
        d = ImageChops.difference(a.convert("L"), b.convert("L"))
        st = ImageStat.Stat(d)
        return round(float(st.mean[0]), 2)
    except Exception:  # noqa: BLE001
        return -1.0


def _load_font(size: int = 14):
    """한글 표시 가능한 폰트 우선(태블릿 엔진 fonts/Pretendard → 시스템 Noto → DejaVu → default)."""
    try:
        from PIL import ImageFont  # type: ignore
    except Exception:  # noqa: BLE001
        return None
    cands = [
        str(Path(__file__).resolve().parent / "fonts" / "Pretendard-Bold.otf"),
        str(Path.home() / "tablet-render/engine/fonts/Pretendard-Bold.otf"),
        "/system/fonts/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "DejaVuSans.ttf",
    ]
    for c in cands:
        try:
            if Path(c).exists() or not c.startswith("/"):
                return ImageFont.truetype(c, size)
        except Exception:  # noqa: BLE001
            continue
    try:
        return ImageFont.load_default()
    except Exception:  # noqa: BLE001
        return None


def make_look_sheet(mp4: str, job: dict | None = None, out_path: str | None = None,
                    max_cuts: int = DEFAULT_MAX_CUTS, times: list[float] | None = None,
                    fps: float | None = None, face_box: tuple[float, float, float, float] = DEFAULT_FACE_BOX,
                    cell_w: int = DEFAULT_CELL_W, look_enabled: bool = True) -> dict:
    """인접 프레임·얼굴·입·눈 변화 확대 증명 시트 자동 생성 → out/look_sheet.jpg."""
    t0 = time.time()
    if not look_enabled:
        return {"ok": False, "skipped": True, "note": "look_sheet disabled", "path": None}
    if job and isinstance(job, dict) and job.get("look_sheet") is False:
        return {"ok": False, "skipped": True, "note": "job.look_sheet=false", "path": None}
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"PIL 없음: {e}", "path": None}
    if not shutil.which("ffmpeg"):
        return {"ok": False, "error": "ffmpeg 없음", "path": None}
    src = Path(mp4)
    if not src.exists():
        return {"ok": False, "error": f"mp4 없음: {mp4}", "path": None}
    info = ffprobe_info(str(src))
    dur = float(info.get("duration") or 0.0)
    use_fps = float(fps or info.get("fps") or 24.0)
    if times:
        picks = [{"id": f"T{i + 1}", "t": float(t)} for i, t in enumerate(times)]
    elif job:
        picks = cut_times_from_job(job, dur)
        if not picks:
            picks = _evenly_spaced(dur, min(max_cuts, 8))
    else:
        picks = _evenly_spaced(dur, min(max_cuts, 8))
    picks = picks[:max_cuts] if max_cuts and max_cuts > 0 else picks
    if not picks:
        return {"ok": False, "error": "시각 후보 없음(영상 길이 0?)", "path": None}

    out = Path(out_path).expanduser() if out_path else (src.parent / "look_sheet.jpg")
    work = Path(tempfile.mkdtemp(prefix="look_sheet_"))
    rows = []
    try:
        for idx, pick in enumerate(picks):
            cdir = work / f"c{idx:02d}"
            frames = extract_frames(str(src), pick["t"], use_fps, cdir, width=cell_w * 2)
            if not frames:
                continue
            imgs = [Image.open(p).convert("RGB") for p in frames]
            mid = imgs[len(imgs) // 2]
            fb = (max(0.0, min(1.0, face_box[0])), max(0.0, min(1.0, face_box[1])),
                  max(0.0, min(1.0, face_box[2])), max(0.0, min(1.0, face_box[3])))
            face = _crop_rel(mid, fb)
            fw, fh = face.size
            eyes = face.crop((0, 0, fw, max(1, int(fh * 0.45))))
            mouth = face.crop((int(fw * 0.12), int(fh * 0.50), int(fw * 0.88), fh))
            # 인접 프레임 변화량 (가운데 ↔ 바로 앞/뒤)
            prev_i = max(0, len(imgs) // 2 - 1)
            next_i = min(len(imgs) - 1, len(imgs) // 2 + 1)
            def _roi_delta(box_rel):
                return round(max(_diff_score(_crop_rel(imgs[prev_i], box_rel), _crop_rel(mid, box_rel)),
                                 _diff_score(_crop_rel(mid, box_rel), _crop_rel(imgs[next_i], box_rel))), 2)
            mouth_box = (fb[0], fb[1] + (fb[3] - fb[1]) * 0.50, fb[2], fb[3])
            eyes_box = (fb[0], fb[1], fb[2], fb[1] + (fb[3] - fb[1]) * 0.45)
            rows.append({"id": pick["id"], "t": pick["t"], "frames": [str(p) for p in frames],
                         "imgs": imgs, "face": face, "eyes": eyes, "mouth": mouth,
                         "d_face": _roi_delta(fb), "d_mouth": _roi_delta(mouth_box),
                         "d_eyes": _roi_delta(eyes_box)})

        if not rows:
            return {"ok": False, "error": "프레임 추출 실패", "path": None}

        # ── 시트 조판: 행 1개 = 컷 1개
        pad = 8
        label_h = 26
        cell_h = int(round(cell_w * 9 / 16))            # 프레임 셀(16:9)
        face_h = cell_h
        face_w = int(round(face_h * 0.9))
        mouth_w = int(round(face_w * 0.75))
        eyes_w = mouth_w
        cols = [cell_w] * DEFAULT_FRAMES_PER_CUT + [face_w, mouth_w, eyes_w]
        row_w = sum(cols) + pad * (len(cols) + 1)
        row_h = max(cell_h, face_h) + label_h + pad
        sheet_w = row_w
        sheet_h = pad + row_h * len(rows)
        sheet = Image.new("RGB", (max(50, sheet_w), max(50, sheet_h)), (18, 18, 22))
        draw = ImageDraw.Draw(sheet)
        font = _load_font(14)

        def _fit(im, w, h):
            r = im.copy()
            r.thumbnail((w, h))
            return r

        y = pad
        for r in rows:
            x = pad
            for im in r["imgs"][:DEFAULT_FRAMES_PER_CUT]:
                sheet.paste(_fit(im, cell_w, cell_h), (x, y))
                x += cell_w + pad
            for im, w in ((r["face"], face_w), (r["mouth"], mouth_w), (r["eyes"], eyes_w)):
                sheet.paste(_fit(im, w, face_h), (x, y))
                x += w + pad
            label = (f"{r['id']} · t={r['t']:.2f}s · 입Δ {r['d_mouth']:.1f} · 눈Δ {r['d_eyes']:.1f} · 얼굴Δ {r['d_face']:.1f}"
                     "   [인접 ±1f | 얼굴 | 입 | 눈]")
            if font:
                draw.text((pad + 2, y + cell_h + 4), label, fill=(235, 235, 235), font=font)
            y += row_h
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(str(out), "JPEG", quality=88)
        meta = {"tool": "look_sheet", "version": VERSION, "ok": True, "path": str(out),
                "mp4": str(src), "fps": use_fps, "duration": dur,
                "cuts": [{"id": r["id"], "t": r["t"], "d_face": r["d_face"],
                          "d_mouth": r["d_mouth"], "d_eyes": r["d_eyes"]} for r in rows],
                "elapsed_s": round(time.time() - t0, 2)}
        return meta
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "path": None}
    finally:
        try:
            shutil.rmtree(work, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=f"look_sheet v{VERSION} — 인접 프레임·얼굴·입·눈 증명 시트")
    ap.add_argument("--mp4", required=True)
    ap.add_argument("--job", help="longform job.json (컷 시각 계산)")
    ap.add_argument("--out", help="출력 jpg (기본 <mp4 폴더>/look_sheet.jpg)")
    ap.add_argument("--times", help="쉼표 구분 시각(초)")
    ap.add_argument("--max-cuts", type=int, default=DEFAULT_MAX_CUTS)
    ap.add_argument("--fps", type=float, default=None)
    ap.add_argument("--cell-w", type=int, default=DEFAULT_CELL_W)
    ap.add_argument("--face-box", default=",".join(str(x) for x in DEFAULT_FACE_BOX),
                    help="얼굴 ROI 비율 x0,y0,x1,y1 (기본 0.28,0.04,0.72,0.62)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    job = json.loads(Path(os.path.expanduser(a.job)).read_text(encoding="utf-8")) if a.job else None
    times = [float(x) for x in a.times.split(",") if x.strip()] if a.times else None
    fb = tuple(float(x) for x in a.face_box.split(","))
    rep = make_look_sheet(a.mp4, job=job, out_path=a.out, max_cuts=a.max_cuts, times=times,
                          fps=a.fps, face_box=fb if len(fb) == 4 else DEFAULT_FACE_BOX, cell_w=a.cell_w)
    print(json.dumps(rep, ensure_ascii=False, indent=2) if a.json else
          (f"[look_sheet] {'✅' if rep.get('ok') else '❌'} {rep.get('path') or rep.get('error')} "
           f"({len(rep.get('cuts') or [])}컷 · {rep.get('elapsed_s', 0)}s)"))
    if rep.get("ok"):
        for c in rep.get("cuts") or []:
            print(f"  {c['id']} t={c['t']:.2f}s 입Δ {c['d_mouth']:.1f} · 눈Δ {c['d_eyes']:.1f} · 얼굴Δ {c['d_face']:.1f}")
    return 0 if rep.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
