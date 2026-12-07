"""디렉터리를 재귀적으로 훑어 파일 목록과 용량 통계를 만든다."""
from __future__ import annotations

import fnmatch
import os
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

# 기본으로 건너뛰는 폴더. 시스템/버전관리 폴더는 정리 대상이 아니다.
DEFAULT_EXCLUDE_DIRS = [
    ".git", ".svn", ".hg", "node_modules", ".venv", "venv",
    "$RECYCLE.BIN", "System Volume Information",
    ".diskkeeper_quarantine",
]


@dataclass
class FileInfo:
    path: Path
    root: Path          # 이 파일을 찾은 스캔 루트
    size: int
    mtime: float
    dev: int = 0
    ino: int = 0

    @property
    def rel(self) -> Path:
        return self.path.relative_to(self.root)


@dataclass
class ScanResult:
    roots: list[Path]
    files: list[FileInfo] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    skipped_dirs: int = 0
    elapsed: float = 0.0

    @property
    def total_size(self) -> int:
        return sum(f.size for f in self.files)

    def largest(self, n: int = 20) -> list[FileInfo]:
        return sorted(self.files, key=lambda f: f.size, reverse=True)[:n]

    def by_extension(self, n: int = 15) -> list[tuple[str, int, int]]:
        """확장자별 (확장자, 개수, 총용량) - 용량 큰 순."""
        acc: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for f in self.files:
            ext = f.path.suffix.lower() or "(없음)"
            acc[ext][0] += 1
            acc[ext][1] += f.size
        rows = [(k, v[0], v[1]) for k, v in acc.items()]
        return sorted(rows, key=lambda r: r[2], reverse=True)[:n]

    def by_top_folder(self, n: int = 15) -> list[tuple[str, int, int]]:
        """스캔 루트 바로 아래 폴더별 (폴더, 개수, 총용량)."""
        acc: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for f in self.files:
            parts = f.rel.parts
            key = f"{f.root.name}/{parts[0]}" if len(parts) > 1 else f"{f.root.name}/(루트 파일)"
            acc[key][0] += 1
            acc[key][1] += f.size
        rows = [(k, v[0], v[1]) for k, v in acc.items()]
        return sorted(rows, key=lambda r: r[2], reverse=True)[:n]


def _excluded(name: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in patterns)


def scan(
    roots: Iterable[str | Path],
    exclude_dirs: Iterable[str] = DEFAULT_EXCLUDE_DIRS,
    exclude_paths: Iterable[str | Path] = (),
) -> ScanResult:
    """roots 아래의 모든 일반 파일을 수집한다.

    - 심볼릭 링크는 따라가지 않는다 (같은 파일을 두 번 세거나 루트 밖으로 나가는 것 방지).
    - 권한 오류 등은 중단하지 않고 errors에 기록한다.
    - exclude_paths(예: 백업 저장 폴더, 격리 폴더)는 통째로 건너뛴다.
    """
    start = time.perf_counter()
    root_paths = [Path(r).expanduser().resolve() for r in roots]
    excl_paths = {Path(p).expanduser().resolve() for p in exclude_paths}
    patterns = list(exclude_dirs)
    result = ScanResult(roots=root_paths)
    seen: set[tuple[int, int]] = set()

    for root in root_paths:
        if not root.is_dir():
            result.errors.append((str(root), "폴더가 아니거나 존재하지 않음"))
            continue
        stack = [root]
        while stack:
            current = stack.pop()
            try:
                it = os.scandir(current)
            except OSError as e:
                result.errors.append((str(current), e.strerror or str(e)))
                continue
            with it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            p = Path(entry.path)
                            if _excluded(entry.name, patterns) or p.resolve() in excl_paths:
                                result.skipped_dirs += 1
                                continue
                            stack.append(p)
                        elif entry.is_file(follow_symlinks=False):
                            st = entry.stat(follow_symlinks=False)
                            key = (st.st_dev, st.st_ino)
                            # 여러 루트가 겹칠 때 같은 파일을 두 번 세지 않도록
                            if st.st_ino and key in seen:
                                continue
                            seen.add(key)
                            result.files.append(FileInfo(
                                path=Path(entry.path), root=root, size=st.st_size,
                                mtime=st.st_mtime, dev=st.st_dev, ino=st.st_ino,
                            ))
                    except OSError as e:
                        result.errors.append((entry.path, e.strerror or str(e)))
    result.elapsed = time.perf_counter() - start
    return result
