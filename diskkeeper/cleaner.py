"""정리 실행: 바로 지우지 않고 '격리 폴더'로 옮긴 뒤, 일정 기간 후 영구 삭제한다.

안전 장치
  - 기본은 dry-run(미리보기). --apply 를 줘야 실제로 옮긴다.
  - 옮기기 직전에 파일 크기/수정시각이 스캔 때와 같은지 다시 확인한다.
  - 중복 파일은 옮기기 직전에 원본(keep)과 해시가 여전히 같은지 다시 확인한다.
  - 모든 이동은 manifest.json에 기록되어 restore 명령으로 되돌릴 수 있다.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .duplicates import DuplicateGroup
from .junk import JunkItem
from .scanner import FileInfo
from .utils import sha256_file, timestamp

MANIFEST = "manifest.json"


@dataclass
class Action:
    file: FileInfo
    reason: str
    verify_against: FileInfo | None = None  # 중복 파일이면 원본
    digest: str | None = None


@dataclass
class CleanResult:
    session_dir: Path | None
    moved: list[dict]
    skipped: list[tuple[str, str]]
    dry_run: bool

    @property
    def freed(self) -> int:
        return sum(m["size"] for m in self.moved)


def plan_cleanup(dups: Iterable[DuplicateGroup], junk: Iterable[JunkItem]) -> list[Action]:
    actions: list[Action] = []
    seen: set[str] = set()
    for g in dups:
        for f in g.extras:
            actions.append(Action(f, f"중복 (원본: {g.keep.path})", g.keep, g.digest))
            seen.add(str(f.path))
    for j in junk:
        if str(j.file.path) not in seen:  # 중복이면서 임시파일인 경우 한 번만
            actions.append(Action(j.file, j.reason))
            seen.add(str(j.file.path))
    return actions


def _unchanged(f: FileInfo) -> bool:
    try:
        st = f.path.stat()
    except OSError:
        return False
    return st.st_size == f.size and abs(st.st_mtime - f.mtime) < 1e-3


def _safe_dest(session: Path, f: FileInfo, roots: list[Path]) -> Path:
    idx = roots.index(f.root) if f.root in roots else 0
    return session / f"root{idx}_{f.root.name or 'drive'}" / f.rel


def execute(
    actions: list[Action],
    quarantine_root: Path,
    apply: bool = False,
    verify_hash: bool = True,
) -> CleanResult:
    quarantine_root = Path(quarantine_root).expanduser().resolve()
    roots = sorted({a.file.root for a in actions}, key=str)
    session = quarantine_root / timestamp()
    moved: list[dict] = []
    skipped: list[tuple[str, str]] = []

    for a in actions:
        f = a.file
        if not _unchanged(f):
            skipped.append((str(f.path), "스캔 이후 변경되었거나 사라짐"))
            continue
        if a.verify_against is not None and verify_hash:
            keep = a.verify_against
            try:
                if not keep.path.exists():
                    skipped.append((str(f.path), "원본 파일이 사라져 보존"))
                    continue
                if sha256_file(f.path) != a.digest or sha256_file(keep.path) != a.digest:
                    skipped.append((str(f.path), "원본과 내용이 달라져 보존"))
                    continue
            except OSError as e:
                skipped.append((str(f.path), f"해시 확인 실패: {e.strerror or e}"))
                continue
        dest = _safe_dest(session, f, roots)
        record = {"original": str(f.path), "quarantined": str(dest), "size": f.size, "reason": a.reason}
        if apply:
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f.path), str(dest))
            except OSError as e:
                skipped.append((str(f.path), f"이동 실패: {e.strerror or e}"))
                continue
        moved.append(record)

    if apply and moved:
        session.mkdir(parents=True, exist_ok=True)
        (session / MANIFEST).write_text(
            json.dumps({"created": time.time(), "items": moved}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        _remove_empty_dirs({Path(m["original"]).parent for m in moved}, roots)
    return CleanResult(session if (apply and moved) else None, moved, skipped, dry_run=not apply)


def _remove_empty_dirs(dirs: Iterable[Path], roots: list[Path]) -> None:
    """정리로 비게 된 폴더(예: __pycache__)를 루트 바로 아래까지만 거슬러 올라가며 지운다."""
    root_set = set(roots)
    for d in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        while d not in root_set and any(r in d.parents for r in root_set):
            try:
                d.rmdir()  # 비어 있을 때만 성공
            except OSError:
                break
            d = d.parent


def restore(session_dir: Path, overwrite: bool = False) -> tuple[int, list[tuple[str, str]]]:
    """격리된 파일을 원래 위치로 되돌린다."""
    session_dir = Path(session_dir)
    data = json.loads((session_dir / MANIFEST).read_text(encoding="utf-8"))
    restored, problems = 0, []
    remaining = []
    for item in data["items"]:
        src, dst = Path(item["quarantined"]), Path(item["original"])
        if not src.exists():
            problems.append((str(src), "격리 폴더에 파일이 없음"))
            continue
        if dst.exists() and not overwrite:
            problems.append((str(dst), "원래 위치에 같은 이름의 파일이 있음 (--overwrite 필요)"))
            remaining.append(item)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        restored += 1
    if remaining:
        data["items"] = remaining
        (session_dir / MANIFEST).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        shutil.rmtree(session_dir, ignore_errors=True)
    return restored, problems


def list_sessions(quarantine_root: Path) -> list[tuple[Path, int, int, float]]:
    """(세션 폴더, 파일 수, 총 용량, 생성 시각) 목록."""
    out = []
    root = Path(quarantine_root).expanduser()
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        m = d / MANIFEST
        if d.is_dir() and m.exists():
            data = json.loads(m.read_text(encoding="utf-8"))
            out.append((d, len(data["items"]), sum(i["size"] for i in data["items"]), data["created"]))
    return out


def purge(quarantine_root: Path, older_than_days: float, apply: bool = False) -> list[tuple[Path, int]]:
    """격리된 지 older_than_days 일이 지난 세션을 영구 삭제한다."""
    now = time.time()
    targets = [(d, size) for d, _, size, created in list_sessions(quarantine_root)
               if (now - created) / 86400 >= older_than_days]
    if apply:
        for d, _ in targets:
            if sys.version_info >= (3, 12):
                shutil.rmtree(d, onexc=_force_remove)
            else:  # pragma: no cover
                shutil.rmtree(d, onerror=_force_remove)
    return targets


def _force_remove(func, path, _exc):  # 읽기 전용 파일(Windows) 대응
    os.chmod(path, 0o700)
    func(path)
