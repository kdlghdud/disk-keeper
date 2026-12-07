"""공통 유틸리티: 용량 표기, 해시 계산, 타임스탬프."""
from __future__ import annotations

import hashlib
import time
from datetime import datetime
from pathlib import Path

CHUNK = 1024 * 1024  # 1 MiB


def human_size(num: float) -> str:
    """바이트 수를 사람이 읽기 쉬운 단위로 바꾼다. (예: 1536 -> '1.5 KB')"""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024 or unit == "TB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"  # pragma: no cover


def sha256_file(path: Path, limit: int | None = None) -> str:
    """파일의 SHA-256 해시. limit을 주면 앞부분 limit 바이트만 읽는다."""
    h = hashlib.sha256()
    remaining = limit
    with open(path, "rb") as f:
        while True:
            size = CHUNK if remaining is None else min(CHUNK, remaining)
            if size <= 0:
                break
            block = f.read(size)
            if not block:
                break
            h.update(block)
            if remaining is not None:
                remaining -= len(block)
    return h.hexdigest()


def timestamp() -> str:
    """파일 이름에 쓰기 좋은 현재 시각 문자열 (YYYYmmdd_HHMMSS)."""
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def fmt_time(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M")


def days_since(epoch: float, now: float | None = None) -> float:
    now = time.time() if now is None else now
    return (now - epoch) / 86400.0


def is_relative_to(path: Path, parent: Path) -> bool:
    """Path.is_relative_to 대체 (Python 3.8 호환)."""
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False
