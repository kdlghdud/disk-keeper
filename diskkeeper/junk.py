"""임시 파일 / 캐시 파일 / 오래된 대용량 파일 분류."""
from __future__ import annotations

import fnmatch
import time
from dataclasses import dataclass
from typing import Iterable

from .scanner import FileInfo
from .utils import days_since

DEFAULT_TEMP_PATTERNS = [
    "*.tmp", "*.temp", "*.bak", "*.old", "*.swp", "*.dmp", "*.chk",
    "~$*", "~*.tmp", "Thumbs.db", ".DS_Store", "*.crdownload", "*.part",
]
DEFAULT_TEMP_DIR_NAMES = ["__pycache__", ".pytest_cache", ".ipynb_checkpoints", "Temp", "tmp"]


@dataclass
class JunkItem:
    file: FileInfo
    reason: str


def find_temp_files(
    files: Iterable[FileInfo],
    patterns: Iterable[str] = DEFAULT_TEMP_PATTERNS,
    dir_names: Iterable[str] = DEFAULT_TEMP_DIR_NAMES,
    min_age_days: float = 7,
    now: float | None = None,
) -> list[JunkItem]:
    """이름 패턴이나 상위 폴더 이름으로 임시 파일을 찾는다.

    min_age_days보다 최근에 수정된 파일은 '지금 쓰는 중'일 수 있어 제외한다.
    (예: 열려 있는 Office 문서의 ~$잠금 파일)
    """
    now = time.time() if now is None else now
    patterns = [p.lower() for p in patterns]
    dir_set = {d.lower() for d in dir_names}
    items: list[JunkItem] = []
    for f in files:
        if days_since(f.mtime, now) < min_age_days:
            continue
        name = f.path.name.lower()
        hit = next((p for p in patterns if fnmatch.fnmatchcase(name, p)), None)
        if hit:
            items.append(JunkItem(f, f"임시파일 패턴 {hit}"))
            continue
        parent_parts = [p.lower() for p in f.rel.parts[:-1]]
        hit_dir = next((d for d in parent_parts if d in dir_set), None)
        if hit_dir:
            items.append(JunkItem(f, f"캐시/임시 폴더 {hit_dir}/"))
    return sorted(items, key=lambda j: j.file.size, reverse=True)


def find_stale_large(
    files: Iterable[FileInfo],
    min_size: int = 100 * 1024 * 1024,
    stale_days: float = 365,
    now: float | None = None,
) -> list[FileInfo]:
    """오랫동안 수정되지 않은 대용량 파일. 자동 삭제하지 않고 '보관/이동 후보'로만 보고한다."""
    now = time.time() if now is None else now
    out = [f for f in files if f.size >= min_size and days_since(f.mtime, now) >= stale_days]
    return sorted(out, key=lambda f: f.size, reverse=True)
