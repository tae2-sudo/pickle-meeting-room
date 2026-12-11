# work-qc — 롱폼 강제 검사기 · 2편 기준 고정 템플릿 (v2.0.0)

『엑스의 고백』 롱폼을 **누가 만들어도 2편(EP02)과 같은 결과**가 나오게 만든 표준 도구 모음이다.
2026-12-10 태쁘님 확정. 태블릿 `~/tablet-render/engine/`에 반영되어 있고, 이 폴더는 그 배포본이다.

## 먼저 읽을 것

| 문서 | 내용 |
|---|---|
| [`GUIDE_XGOBACK_LONGFORM_V2.md`](GUIDE_XGOBACK_LONGFORM_V2.md) | **표준 제작 가이드 정본** — 템플릿·검사기·캐시·오디오·썸네일·업로드, 실패 5가지, 회의실 공지문 |
| [`QC_V2_SUMMARY.md`](QC_V2_SUMMARY.md) | v2.0.0 제작·검증 상세 기록(코드 위치·판정 기준·실측치·되돌리기) |

## 파일

| 파일 | md5 | 태블릿 경로 |
|---|---|---|
| `longform_qc.py` (v2.0.0, 130,850 B) | `0a21b6e8b03acd720a565fc7925776be` | `~/tablet-render/engine/longform_qc.py` |
| `templates/xgoback_job_template.json` (2,390 B) | `c6ae6c006b3fe2e2e54a23c5d9a692a9` | `~/tablet-render/engine/templates/xgoback_job_template.json` |
| `patch_render_cache_imgfp.py` (4,318 B) | `8e2679f6921ee9cadf876a878c086cd8` | `~/tablet-render/engine/patch_render_cache_imgfp.py` |

## 3줄 요약

```bash
python3 longform_qc.py precheck  --job job.json              # 렌더 전 — FAIL 0
python3 longform_qc.py postcheck --mp4 out/longform_final.mp4 --job job.json   # 렌더 후 — PASS
python3 patch_render_cache_imgfp.py                          # render_longform.py가 덮어써졌을 때
```

- 5대 강제 규칙: ① `underline` 자막 ② 주인공 이름 `이나락` ③ 무음 패딩 금지(말끝 0.18초) ④ 흑백·살색 금지(피부 순백 `#FFFFFF`) ⑤ 이미지 교체 시 캐시 무효화
- ⚠️ job 최상위 `characters`는 **반드시 객체 `{}`** — 리스트 `[{"id":"none"}]`를 넣으면 `render_longform.py`가 `AttributeError`로 죽는다.
- `render/qc/`가 아니라 이 폴더(`work-qc/`)가 배포 위치다.
