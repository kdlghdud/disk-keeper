"""중복 파일 탐지.

3단계 필터로 불필요한 해시 계산을 줄인다.
  1) 파일 크기가 같은 것끼리 묶기          (I/O 없음)
  2) 앞 64 KB 해시가 같은 것끼리 묶기       (빠름)
  3) 전체 SHA-256 해시가 같은 것만 중복 확정 (정확)
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Iterable

from .scanner import FileInfo
from .utils import sha256_file

PARTIAL_BYTES = 64 * 1024


@dataclass
class DuplicateGroup:
    digest: str
    size: int
    keep: FileInfo            # 남겨둘 원본
    extras: list[FileInfo]    # 정리 후보

    @property
    def wasted(self) -> int:
        return self.size * len(self.extras)


def _choose_keep(files: list[FileInfo], keep: str) -> FileInfo:
    if keep == "newest":
        return max(files, key=lambda f: (f.mtime, str(f.path)))
    if keep == "shortest-path":
        return min(files, key=lambda f: (len(str(f.path)), str(f.path)))
    # 기본값 oldest: 가장 먼저 만들어진(수정된) 파일을 원본으로 본다
    return min(files, key=lambda f: (f.mtime, str(f.path)))


def _group_by(files: Iterable[FileInfo], keyfunc, errors) -> list[tuple[object, list[FileInfo]]]:
    """keyfunc 값이 같은 파일끼리 묶고, 2개 이상인 묶음만 (키, 묶음)으로 돌려준다."""
    buckets: dict[object, list[FileInfo]] = defaultdict(list)
    for f in files:
        try:
            buckets[keyfunc(f)].append(f)
        except OSError as e:  # 스캔 이후 삭제되었거나 잠긴 파일
            errors.append((str(f.path), e.strerror or str(e)))
    return [(k, g) for k, g in buckets.items() if len(g) > 1]


def find_duplicates(
    files: Iterable[FileInfo],
    min_size: int = 1,
    keep: str = "oldest",
    errors: list | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> list[DuplicateGroup]:
    errors = [] if errors is None else errors
    candidates = [f for f in files if f.size >= min_size]

    # 같은 inode(하드 링크)는 실제로 공간을 더 차지하지 않으므로 하나만 남긴다
    uniq: dict[tuple[int, int], FileInfo] = {}
    for f in candidates:
        key = (f.dev, f.ino) if f.ino else (id(f), 0)
        uniq.setdefault(key, f)
    candidates = list(uniq.values())

    size_groups = _group_by(candidates, lambda f: f.size, errors)

    groups: list[DuplicateGroup] = []
    total = len(size_groups)
    for i, (size, same_size) in enumerate(size_groups, 1):
        partial = _group_by(same_size, lambda f: sha256_file(f.path, PARTIAL_BYTES), errors)
        for p_digest, p_group in partial:
            if size <= PARTIAL_BYTES:
                full_groups = [(p_digest, p_group)]  # 앞부분 해시 = 파일 전체 해시
            else:
                full_groups = _group_by(p_group, lambda f: sha256_file(f.path), errors)
            for digest, g in full_groups:
                keeper = _choose_keep(g, keep)
                extras = sorted((f for f in g if f is not keeper), key=lambda f: str(f.path))
                groups.append(DuplicateGroup(str(digest), size, keeper, extras))
        if progress:
            progress(i, total)

    return sorted(groups, key=lambda g: g.wasted, reverse=True)
