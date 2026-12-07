"""분석 결과를 Markdown 요약 + CSV(엑셀용)로 저장한다."""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from .duplicates import DuplicateGroup
from .junk import JunkItem
from .scanner import FileInfo, ScanResult
from .utils import fmt_time, human_size, timestamp


def _csv(path: Path, header: list[str], rows: list[list]) -> None:
    # utf-8-sig: 엑셀에서 한글 경로가 깨지지 않도록 BOM을 붙인다
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def write_reports(
    out_dir: Path,
    scan: ScanResult,
    dups: list[DuplicateGroup],
    temps: list[JunkItem],
    stale: list[FileInfo],
    top: int = 20,
) -> dict[str, Path]:
    out = Path(out_dir) / f"report_{timestamp()}"
    out.mkdir(parents=True, exist_ok=True)
    paths = {
        "summary": out / "summary.md",
        "duplicates": out / "duplicates.csv",
        "temp_files": out / "temp_files.csv",
        "large_files": out / "large_files.csv",
        "stale_files": out / "stale_files.csv",
    }

    _csv(paths["duplicates"], ["group", "action", "path", "size_bytes", "modified", "sha256"], [
        [i, "keep" if f is g.keep else "remove", str(f.path), f.size, fmt_time(f.mtime), g.digest]
        for i, g in enumerate(dups, 1) for f in [g.keep, *g.extras]
    ])
    _csv(paths["temp_files"], ["path", "size_bytes", "modified", "reason"], [
        [str(j.file.path), j.file.size, fmt_time(j.file.mtime), j.reason] for j in temps
    ])
    _csv(paths["large_files"], ["rank", "path", "size_bytes", "size", "modified"], [
        [i, str(f.path), f.size, human_size(f.size), fmt_time(f.mtime)]
        for i, f in enumerate(scan.largest(top), 1)
    ])
    _csv(paths["stale_files"], ["path", "size_bytes", "modified"], [
        [str(f.path), f.size, fmt_time(f.mtime)] for f in stale
    ])

    dup_waste = sum(g.wasted for g in dups)
    temp_size = sum(j.file.size for j in temps)
    stale_size = sum(f.size for f in stale)
    L = [
        "# DiskKeeper 디스크 분석 리포트",
        "",
        f"- 생성 시각: {datetime.now():%Y-%m-%d %H:%M:%S}",
        f"- 스캔 경로: {', '.join(str(r) for r in scan.roots)}",
        f"- 파일 수: {len(scan.files):,}개 / 총 용량: {human_size(scan.total_size)}",
        f"- 스캔 시간: {scan.elapsed:.2f}초 / 접근 오류: {len(scan.errors)}건",
        "",
        "## 확보 가능 용량 요약",
        "",
        "| 항목 | 건수 | 용량 | 처리 |",
        "|---|---:|---:|---|",
        f"| 중복 파일 (원본 제외) | {sum(len(g.extras) for g in dups)} | {human_size(dup_waste)} | 격리 후 삭제 |",
        f"| 임시/캐시 파일 | {len(temps)} | {human_size(temp_size)} | 격리 후 삭제 |",
        f"| **즉시 확보 가능 합계** | | **{human_size(dup_waste + temp_size)}** | |",
        f"| 오래된 대용량 파일 | {len(stale)} | {human_size(stale_size)} | 보관 검토 (자동 삭제 안 함) |",
        "",
        f"## 용량 상위 {top}개 파일",
        "",
        "| # | 크기 | 수정일 | 경로 |",
        "|---:|---:|---|---|",
    ]
    L += [f"| {i} | {human_size(f.size)} | {fmt_time(f.mtime)} | `{f.path}` |"
          for i, f in enumerate(scan.largest(top), 1)]
    L += ["", "## 폴더별 용량", "", "| 폴더 | 파일 수 | 용량 |", "|---|---:|---:|"]
    L += [f"| {k} | {n:,} | {human_size(s)} |" for k, n, s in scan.by_top_folder()]
    L += ["", "## 확장자별 용량", "", "| 확장자 | 파일 수 | 용량 |", "|---|---:|---:|"]
    L += [f"| {k} | {n:,} | {human_size(s)} |" for k, n, s in scan.by_extension()]
    L += ["", "## 중복 파일 그룹 (낭비 용량 큰 순, 상위 10)", ""]
    for i, g in enumerate(dups[:10], 1):
        L.append(f"**그룹 {i}** — {human_size(g.size)} × {len(g.extras) + 1}개, 낭비 {human_size(g.wasted)}")
        L.append(f"- 보존: `{g.keep.path}`")
        L += [f"- 정리: `{f.path}`" for f in g.extras]
        L.append("")
    if scan.errors:
        L += ["## 접근 오류", ""] + [f"- `{p}`: {m}" for p, m in scan.errors[:20]]
    paths["summary"].write_text("\n".join(L) + "\n", encoding="utf-8")
    return paths
