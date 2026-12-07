"""설정 파일(JSON) 읽기. 빠진 항목은 기본값으로 채운다."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

from .backup import DEFAULT_BACKUP_EXCLUDES
from .junk import DEFAULT_TEMP_DIR_NAMES, DEFAULT_TEMP_PATTERNS
from .scanner import DEFAULT_EXCLUDE_DIRS

DEFAULTS: dict = {
    "scan_paths": [],
    "exclude_dirs": [],                       # DEFAULT_EXCLUDE_DIRS 에 추가된다
    "report_dir": "./reports",
    "duplicates": {"enabled": True, "min_size_kb": 1, "keep": "oldest"},
    "temp_files": {
        "enabled": True,
        "patterns": DEFAULT_TEMP_PATTERNS,
        "dir_names": DEFAULT_TEMP_DIR_NAMES,
        "min_age_days": 7,
    },
    "stale_files": {"min_size_mb": 100, "stale_days": 365},
    "cleanup": {"quarantine_dir": "~/.diskkeeper_quarantine", "purge_after_days": 30, "auto_apply": False},
    "backup": {
        "dest_dir": "~/DiskKeeperBackups",
        "keep_last": 7,
        "sources": [],
        "excludes": DEFAULT_BACKUP_EXCLUDES,
        "targets": [],
    },
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _resolve(p: str, base_dir: Path) -> str:
    """~ 와 %ENV% / $ENV 를 풀고, 상대 경로는 설정 파일 위치 기준으로 바꾼다."""
    expanded = Path(os.path.expandvars(os.path.expanduser(p)))
    if not expanded.is_absolute():
        expanded = base_dir / expanded
    return str(expanded.resolve())


def load_config(path: str | Path | None) -> dict:
    if path is None:
        cfg = copy.deepcopy(DEFAULTS)
        base_dir = Path.cwd()
    else:
        path = Path(path)
        with open(path, encoding="utf-8-sig") as f:  # 메모장이 붙이는 BOM 허용
            user = json.load(f)
        cfg = _merge(DEFAULTS, user)
        base_dir = path.resolve().parent

    cfg["scan_paths"] = [_resolve(p, base_dir) for p in cfg["scan_paths"]]
    cfg["report_dir"] = _resolve(cfg["report_dir"], base_dir)
    cfg["exclude_dirs"] = list(dict.fromkeys(DEFAULT_EXCLUDE_DIRS + list(cfg["exclude_dirs"])))
    cfg["cleanup"]["quarantine_dir"] = _resolve(cfg["cleanup"]["quarantine_dir"], base_dir)
    b = cfg["backup"]
    b["dest_dir"] = _resolve(b["dest_dir"], base_dir)
    for s in b["sources"]:
        s["path"] = _resolve(s["path"], base_dir)
    for t in b["targets"]:
        if t.get("type", "folder") == "folder":
            t["path"] = _resolve(t["path"], base_dir)
    return cfg
